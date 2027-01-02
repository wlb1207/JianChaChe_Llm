"""Offline V5.2 input generator. No solver, CAD kernel, network or Git calls.

Run from the repository root with -B -m and the full module name. No files
are written unless --report or --export-dir is supplied. Each exported
deck belongs in a separate fresh run directory at the native stage.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import re

import numpy as np

from ..ansys_compiler import seal
from ..l4_delivery.schema import find_vendor_markers, require
from ..m1_physics import native, signed_audit
from ..m2_core import mechanics
from ..m4_cad_sw.compiler import compile_level3_graph_to_sw_ir
from ..m4_submodel import global_frames, shell181_compiler as shell, shell_geometry, transfer
from ..m4_submodel.r2_readback import checked_bytes
from . import cohort15, deformed_obstacle as loaded, grammar, negotiation
from .obstacle_reconfig import ObstacleBox3D

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs/v5_unified"
SELECTION = DOCS / "stage3_native_selection_v51.json"
EVOLUTION = DOCS / "evolution15_v51/v5_evolution_results.json"
CAE = DOCS / "native_cae"
SHELLS = CAE / "m1_submodel_10of10"
V4 = ROOT / "docs/v4_flagships/submodel_v4"
UNITS = "mm-N-MPa-tonne-s"
ARM = "V5_OnlineCausal_DualLoop"
HISTORICAL = ("P01065", "P01083", "P01101")
NEW = ("P00759", "P00795", "P00777", "P00813", "P00975", "P01011", "P01047")
SCENARIOS = ("working", "proof105")
PRELOAD_N = 155000.
RUNS = Path(r"E:\ANSYS_APDL_Workspace\runs")
STAGE3 = RUNS / "v52_native_cae"


def _read(path):
    result = json.loads(path.read_bytes())
    require(result.get("engineering_release") is False, "expected unreleased record: " + path.name)
    return result


def _lf_hash(path):
    return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _unique(values, reason):
    rows = list(values)
    require(len(rows) == 1, reason)
    return rows[0]


@dataclass(frozen=True)
class Design:
    case_id: str
    graph: loaded.Level3Graph
    boxes: tuple[ObstacleBox3D, ...]
    data: tuple
    metrics: dict
    provenance: dict
    contract: dict
    engineering_release: bool = False

    def clearance(self):
        row = dict(self.metrics, case_id=self.case_id, level3_graph=asdict(self.graph))
        return loaded._evaluate_prepared(self.graph, self.boxes, self.data, row)


def _evolved(case_id):
    """Follow parent_slot, never infer the design from rationale or the bridge stratum."""
    book = _read(EVOLUTION)
    require(book["mock_llm"] is False and book["grammar"] == "grammar", "invalid V5.1 cohort")
    survey = _unique((s for s in book["surveys"] if s["bridge_id"] == case_id), "survey missing")
    index, run = _unique(((i, t) for i, t in enumerate(book["trials"])
                          if (t["case_id"], t["arm"]) == (case_id, ARM)), "arm missing")
    require(run["feasible"] and run["engineering_release"] is False and
            survey["engineering_release"] is False, "unverified evolution result")
    slots = {e["slot"]: e for e in run["trace"]}
    require(len(slots) == len(run["trace"]), "duplicate slot")
    chain = []
    slot = run["selected_slot"]
    while slot is not None:
        require(slot in slots and slot not in chain, "broken parent lineage")
        chain.append(slot)
        slot = slots[slot]["parent_slot"]
    chain.reverse()
    require(chain[0] == 1 and slots[1]["loop_mode"] == "BASELINE", "no baseline")
    graph = negotiation.restore_level3_graph(survey["initial_scheme"])
    boxes = tuple(ObstacleBox3D(**b) for b in survey["obstacles_3d"])
    case = cohort15.survey(next(s for s in cohort15.TEST if s.name == case_id))
    require(graph == case.spec and tuple(survey["section_edge_zones"]) == case.zones
            and boxes == case.obstacles and survey["envelope"]["envelope_sha256"] == case.envelope.envelope_sha256,
            "changed polygon, initial scheme or 3D survey")
    lineage = []
    for k in chain:
        step = slots[k]
        metrics = step["metrics_after"]
        require(step["evaluated"] and step["status"] == "measured" and
                step["engineering_release"] is metrics["engineering_release"] is False, "unmeasured slot")
        if k != 1:
            program = grammar.GraphEditProgram([grammar.GraphEditOp(**op) for op in step["requested_ops"]])
            require(grammar.program_canonical_id(program) == step["program_sha256"] and step["cad_preflight_ok"],
                    "edit program mismatch")
        for op in step["applied_ops"]:
            graph = grammar._apply_edit(graph, grammar.GraphEditOp(**op), boxes)
        require(metrics["bridge_id"] == case_id and seal(asdict(graph)) == metrics["structural_graph_sha256"]
                and metrics["envelope_sha256"] == case.envelope.envelope_sha256, "slot identity mismatch")
        lineage.append(dict(slot=k, parent_slot=step["parent_slot"], loop=step["loop_mode"],
                            program_sha256=step.get("program_sha256"),
                            edits={op["field"]: op["value"] for op in step["applied_ops"]},
                            structural_graph_sha256=metrics["structural_graph_sha256"]))
    require(metrics["hard_gates_passed"] and metrics["v4_verified"] and not metrics["failures"]
            and metrics["mass_kg"] == run["selected_mass_kg"] == run["best_feasible_mass_kg"],
            "selected design is not a verified minimum")
    graph = negotiation.restore_level3_graph(json.loads(json.dumps(asdict(graph))))
    if case_id == "V5-B08":
        require(graph.framing_mode == "fish_belly" and not boxes and
                any(s["edits"].get("framing_mode") == "fish_belly" for s in lineage), "fish belly absent")
    else:
        require(graph.framing_mode == "uniform" and graph.web_topology == ("warren", "x_brace", "warren")
                and len(boxes) == 1 and boxes[0].zone == "right_tower_under", "wrong mixed-web survey")
    provenance = dict(path=EVOLUTION.relative_to(ROOT).as_posix(), sha256_lf=_lf_hash(EVOLUTION),
                      trial_index_zero_based=index, selected_slot=run["selected_slot"], arm=run["arm"],
                      lineage=lineage, cohort_status=book["status"], mock_llm=False,
                      survey_sha256=survey["geometry_sha256"], section_edge_zones=list(case.zones),
                      engineering_release=False)
    request = dict(span_m=graph.bridge.span / 1000, rail_count=len(graph.rails.positions))
    return graph, boxes, metrics, provenance, request, step["norm_screen"]["contract_sha256"]


def _selected(case_id):
    book = _read(SELECTION)
    require(book["version"] == "V5.1", "wrong native selection")
    row = _unique((c for c in book["candidates"] if c["case_id"] == case_id), "selection missing")
    require(row["engineering_release"] is False and row["hard_gates_passed"] and
            row["level3_graph"] == row["vehicle_spec"] and
            negotiation.digest({k: v for k, v in row.items() if k != "selection_sha256"}) == row["selection_sha256"],
            "invalid native handoff")
    graph = negotiation.restore_level3_graph(row["level3_graph"])
    metrics = dict(row["predicted_metrics"])
    for key in ("structural_graph_sha256", "physics_sha256", "analysis_input_sha256", "apdl_sha256"):
        require(metrics.get(key, row[key]) == row[key], "inconsistent selection: " + key)
        metrics[key] = row[key]
    boxes = tuple(ObstacleBox3D(**b) for b in row["obstacles"])
    if case_id == "V5-B12":
        case = cohort15.survey(next(s for s in cohort15.TEST if s.name == case_id))
        require(case.obstacles == boxes and case.zones == tuple(row["section_edge_zones"]),
                "changed C1 survey")
    source = dict(path=SELECTION.relative_to(ROOT).as_posix(), sha256_lf=_lf_hash(SELECTION),
                  candidate_id=row["candidate_id"], arm=row["arm"], selection_sha256=row["selection_sha256"],
                  selected=row.get("selected_slot", row.get("selected_id")), engineering_release=False)
    return graph, boxes, metrics, source, row["norm"]["request"], row["norm"]["contract_sha256"]


def load_design(case_id: str) -> Design:
    """Deserialize and bind a V5.1 design without replaying any online controller."""
    require(case_id in ("V5-B12", "V5-N05", "V5-B08", "V5-B07"), "unknown design")
    read = _selected if case_id in ("V5-B12", "V5-N05") else _evolved
    graph, boxes, metrics, source, request, norm_hash = read(case_id)
    require(seal(asdict(graph)) == metrics["structural_graph_sha256"], "structural graph hash mismatch")
    contract = negotiation.adjudicate_normative_contract(request).to_dict()
    require(contract["contract_sha256"] == norm_hash and contract["status"] == "PASS"
            and contract["engineering_release"] is False, "norm binding mismatch")
    data = loaded._prepare(graph, contract)
    analysis = negotiation._analysis_input_sha256(data)
    require(data[4] == metrics["physics_sha256"] and analysis == metrics.get("analysis_input_sha256", analysis)
            and len(native.states(data[3])) == metrics["states"]
            and math.isclose(data[3]["kg"], metrics["mass_kg"], rel_tol=1.e-10),
            "physical model, load book or mass mismatch")
    return Design(case_id, graph, boxes, data, dict(metrics, analysis_input_sha256=analysis), source, contract)


def _boundary_set(model):
    """The same free-body cut as V5.1, including both ends of rigid and splice links."""
    nodes = set(model["supports"]) | set(native.anchors(model)) | set(native.seat_midpoints(model).values())
    pairs = [*model["rigid"], *((s["i"], s["j"]) for s in model["splices"])]
    while True:
        count = len(nodes)
        for i, j in pairs:
            if i in nodes or j in nodes:
                nodes.update((i, j))
        if count == len(nodes):
            return sorted(nodes)


def _replace_once(raw, token, replacement):
    require(raw.count(token) == 1, "missing or ambiguous command anchor")
    return raw.replace(token, replacement)


def _historical_frame(model, graph):
    """Pure equivalent of frame_input. The historical executable module also changes TEMP."""
    raw = native.deck(model, graph)
    for count in (36, 12):
        raw = _replace_once(raw, f"MODOPT,LANB,{count}\nMXPAND,{count},,,YES".encode(),
                            b"MODOPT,LANB,120\nMXPAND,120,,,NO")
    n = len(native.states(model))
    lines = ["*CFOPEN,fsum,txt", f"*DO,KAUD,1,{n}", "ALLSEL,ALL", "SET,KAUD,LAST",
             "RSYS,0", "NSEL,NONE", *(f"NSEL,A,NODE,,{i}" for i in _boundary_set(model)), "FSUM"]
    lines.extend(f"*GET,A{p},FSUM,0,ITEM,{p}" for p in ("FX", "FY", "FZ", "MX", "MY", "MZ"))
    lines.extend(["*VWRITE,KAUD,AFX,AFY,AFZ", "(4E25.16)", "*VWRITE,KAUD,AMX,AMY,AMZ",
                  "(4E25.16)", "ALLSEL,ALL", "*ENDDO", "*CFCLOS"])
    return _replace_once(raw, b"*CFCLOS\nFINISH", ("*CFCLOS\n" + "\n".join(lines) + "\nFINISH").encode())


def _steel(raw, nu):
    """Only PRXY can change between the two archived-material experiments."""
    cards = re.findall(rb"(?m)^MP,PRXY,(\d+),([^\n]+)$", raw)
    ex = re.findall(rb"(?m)^MP,EX,(\d+),([^\n]+)$", raw)
    require(nu in (.28, .30) and cards and [m for m, _ in cards] == [m for m, _ in ex]
            and all(float(v) == .28 for _, v in cards) and all(float(v) == 206000 for _, v in ex),
            "unexpected steel material basis")
    return re.sub(rb"(?m)^MP,PRXY,(\d+),[^\n]+$", lambda m: b"MP,PRXY," + m[1] + f",{nu:.2f}".encode(), raw)


def _shear_cards(raw):
    """Match the measured evaluator's k=0.5 HREC shear stiffness in both planes."""
    from ..unified.fast_solver import section

    def add(match):
        hrec = ("HREC", *map(float, match[1].split(b",")))
        kga = .5 * section(hrec)[0] * 206000. / (2 * (1 + .28))
        require(math.isfinite(kga) and kga > 0, "invalid shear stiffness")
        return match[0] + f"\nSECCONTROL,{kga:.14E},,{kga:.14E}".encode()

    result, count = re.subn(rb"(?m)^SECTYPE,\d+,BEAM,HREC\nSECDATA,([^\n]+)$", add, raw)
    require(count == raw.count(b",BEAM,HREC\n") > 0, "incomplete HREC shear match")
    return result


def _check_frame_materials(model, prep, nu):
    """Bind BEAM188 assignments and MP cards to the stock and cut-length ledger."""
    mats, beam_ids = native.beam_materials(model)
    assigned = [int(mid) for mid in re.findall(rb"(?m)^MAT,(\d+)$", prep)]
    require(assigned == beam_ids, "frame beam material assignments changed")
    cards = {}
    for prop, mid, value in re.findall(rb"(?m)^MP,([^,\n]+),(\d+),([^\n]+)$", prep):
        key = (prop, int(mid))
        require(key not in cards, "duplicate frame material property")
        cards[key] = float(value)
    for (grade, scale), mid in mats.items():
        # native.deck omits nonstructural equipment from MP. Its lumped mass
        # belongs to MASS21 and may never provide stiffness to a beam.
        if grade == "EPDM":
            require(mid not in beam_ids, "nonstructural frame grade used by a beam")
            continue
        require(grade == "Q355B", "unverified frame grade")
        for prop, value in ((b"EX", 206000.), (b"PRXY", nu), (b"DENS", 7.85e-9 * scale)):
            actual = cards.pop((prop, mid), None)
            require(actual is not None and math.isclose(actual, value, rel_tol=1.e-12),
                    f"frame material or units mismatch: {prop.decode()}")
    require(not cards and beam_ids, "unexpected frame material cards or missing beams")


def _frame_check(model, raw, *, nu, order=2, shear=False):
    """Replay loads in all static, modal-prestress and buckling-prestress blocks."""
    history = native.states(model)
    n = len(history)
    require(raw.isascii() and raw.startswith(b"/BATCH\n") and raw.endswith(b"\n/EXIT,NOSAVE\n")
            and raw.count(b"\nSOLVE\n") == 3 * n + 4 and raw.count(b"ANTYPE,BUCKLE,NEW\n") == n
            and raw.count(b"BUCOPT,LANB,2,0,1E5,RANGE\n") == n and raw.count(b"PSTRES,ON\n") == n + 4
            and raw.count(b"ANTYPE,STATIC,NEW\n") == n + 3 and raw.count(b"ANTYPE,MODAL,NEW\n") == 2
            and b"NLGEOM,ON" not in raw, "frame analysis sequence mismatch")
    prep = raw.split(b"\n/SOLU\n", 1)[0]
    require(b"ET,1,BEAM188\n" in prep and f"KEYOPT,1,3,{order}\n".encode() in prep
            and b"ET,2,MASS21\n" in prep and b"ET,3,COMBIN14\nKEYOPT,3,2,2\n" in prep,
            "invalid frame elements")
    seg = model.get("seat_segments", 1)
    k = model["spring"]
    require(seg in (1, 2) and k > 0 and prep.count(f"R,9000,{k * seg}\n".encode()) == 1,
            "wrong seat spring stiffness")
    midpoints = native.seat_midpoints(model)
    for i, j in zip(model["supports"], native.anchors(model), strict=True):
        chain = [i, midpoints[j], j] if seg == 2 else [i, j]
        for a, b in zip(chain, chain[1:]):
            require(prep.count(f"TYPE,3\nREAL,9000\nE,{a},{b}\n".encode()) == 1, "seat chain mismatch")
        require(f"D,{i},UX,0\nD,{j},UY,0\n".encode() in prep, "seat boundary mismatch")
    require(prep.count(b"TYPE,3\nREAL,9000\nE,") == seg * len(model["supports"]), "extra seat link")
    _check_frame_materials(model, prep, nu)
    sections = list(dict.fromkeys(tuple(b["section"]) for b in model["beams"]))
    require(prep.count(b",BEAM,HREC\n") == len(sections)
            and prep.count(b"\nSECCONTROL,") == (len(sections) if shear else 0),
            "unexpected beam sections or shear overrides")
    for i, key in enumerate(sections, 1):
        token = f"SECTYPE,{i},BEAM,HREC\nSECDATA," + ",".join(map(str, key[1:]))
        require(key[0] == "HREC" and (token + "\n").encode() in prep, "tube axes or wall thickness changed")
    signed = [dict(state=f"{d}/{tag}", force_sha256=signed_audit.force_digest(model["cases"][tag]))
              for d, tag in history]
    return signed_audit.deck_loads(model, raw, signed)


def _write_deck(directory, name, filename, raw):
    """Never overwrite a previous input or use its folder to run another job."""
    if directory is None:
        return
    root = Path(directory).resolve()
    require(root.drive.upper() == "E:", "stage inputs must stay on E")
    target = root / name
    target.mkdir(parents=True, exist_ok=False)
    with (target / filename).open("xb") as handle:
        handle.write(raw)
    require((target / filename).read_bytes() == raw, "input readback mismatch")


def _frame_info(case, model, raw, checks):
    return dict(case_id=case.case_id, structural_graph_sha256=case.metrics["structural_graph_sha256"],
                physics_sha256=case.data[4], analysis_input_sha256=case.metrics["analysis_input_sha256"],
                units=UNITS, nodes=len(model["nodes"]), beam_elements=len(model["beams"]),
                states=len(native.states(model)), apdl_sha256=sha256(raw).hexdigest(), bytes=len(raw),
                solve_statements=raw.count(b"\nSOLVE\n"), loads=checks, jobname="frame",
                executed=False, native_fea_verified=False, engineering_release=False)


def _non_uniform(case, export_dir):
    graph, data = case.graph, case.data
    ir = compile_level3_graph_to_sw_ir(graph, layout=data[0], parts=data[1]["parts"],
                                      physics_sha256=data[4], norm_contract=case.contract)
    require(ir.engineering_release is False and ir.structural_graph_sha256 == seal(asdict(graph))
            and ir.physics_sha256 == data[4] and ir.preflight_summary["connected_components"] == 1
            and math.isclose(ir.expected_mass_kg, data[3]["kg"], rel_tol=1.e-9, abs_tol=.001),
            "unbound CAD IR")
    model = native.solver_graph(data[3])
    raw = native.deck(model, graph)
    checks = _frame_check(model, raw, nu=.28)
    _write_deck(export_dir, case.case_id, "frame.inp", raw)
    return dict(_frame_info(case, model, raw, checks), provenance=case.provenance,
                framing_mode=graph.framing_mode, web_topology=list(graph.web_topology),
                level3_graph=asdict(graph), obstacles=[asdict(b) for b in case.boxes],
                norm_contract_sha256=case.contract["contract_sha256"], native_cad_verified=False,
                native_occt_verified=False, sw_ir=dict(status="PASS", errors=[], unique_parts=len(ir.parts),
                    instances=len(ir.instances), mass_kg=ir.expected_mass_kg, manifest_sha256=ir.manifest_sha256,
                    cut_list_sha256=ir.cut_list_sha256, engineering_release=False))


def build_non_uniform_stage3_manifest(*, export_dir=None):
    """The fish-belly and mixed-web designs are different topology tests."""
    return dict(candidates=[_non_uniform(load_design(key), export_dir) for key in ("V5-B08", "V5-B07")],
                units=UNITS, engineering_release=False)


# The ordered contrast is linear -> shear -> A_direct -> A -> B. B_direct
# provides a second estimate of the seat effect and the nu x seat interaction.
VARIANTS = {
    "A": (.28, 2, False, 2),
    "B": (.30, 2, False, 2),
    "A_direct": (.28, 1, False, 2),
    "B_direct": (.30, 1, False, 2),
    "shear": (.28, 1, True, 2),
    "linear": (.28, 1, True, 0),
}


def _roots_post(raw, count):
    """Export the positive first two buckling factors for every prestress case."""
    lines = ["/POST1", "*CFOPEN,roots,txt"]
    for i in range(1, count + 1):
        lines.extend([f"FILE,static{i},rst", "SET,1,1", "*GET,LAM1,ACTIVE,0,SET,TIME",
                      "SET,1,2", "*GET,LAM2,ACTIVE,0,SET,TIME",
                      f"*VWRITE,{i},LAM1,LAM2", "(3E25.16)"])
    lines.extend(["*CFCLOS", "FINISH", "/EXIT,NOSAVE", ""])
    return _replace_once(raw, b"/EXIT,NOSAVE\n", "\n".join(lines).encode("ascii"))


def _frame_header(raw):
    return _replace_once(raw, b"/BATCH\n", b"/BATCH\n! mm-N-MPa-tonne-s | engineering_release: false\n")


def buckling_decks(case):
    """Yield (job ID, ready input bytes, audit) serially to bound peak memory."""
    require(case.case_id in ("V5-B12", "V5-N05"), "expected a historical vehicle")
    vehicle = case.case_id.lower().replace("-", "_")
    binding = _read(CAE / vehicle / "binding.json")
    original = native.solver_graph(case.data[3])
    require(binding["seat_segments"] == 2 and binding["seat_n_mm"] == original["spring"] and
            binding["structural_graph_sha256"] == case.metrics["structural_graph_sha256"] and
            binding["analysis_input_sha256"] == case.metrics["analysis_input_sha256"] and
            binding["apdl_sha256"] == case.metrics["apdl_sha256"] ==
            sha256(native.deck(original, case.graph)).hexdigest(), "historical frame binding drift")
    for segments in (2, 1):
        model = dict(original, seat_segments=2) if segments == 2 else original
        raw = _historical_frame(model, case.graph)
        n = len(native.states(model))
        for name, (nu, seg, shear, order) in VARIANTS.items():
            if seg != segments:
                continue
            deck = _steel(raw, nu)
            if name == "B":
                require(sha256(deck).hexdigest() == binding["executed_sha256"],
                        "B failed to reproduce the historical executable input")
            if shear:
                deck = _shear_cards(deck)
            if order != 2:
                deck = _replace_once(deck, b"KEYOPT,1,3,2\n", f"KEYOPT,1,3,{order}\n".encode())
            core_hash = sha256(deck).hexdigest()
            deck = _frame_header(_roots_post(deck, n))
            checks = _frame_check(model, deck, nu=nu, order=order, shear=shear)
            require(deck.count(b"SET,1,2\n*GET,LAM2,ACTIVE,0,SET,TIME\n") == n, "missing roots")
            job = vehicle + "_" + name
            info = _frame_info(case, model, deck, checks)
            info.update(variant=name, job=job, steel_nu=nu, beam188_keyopt_3=order,
                        seat_segments=segments, equivalent_seat_n_mm=model["spring"],
                        segment_n_mm=segments * model["spring"], shear_k=0.5 if shear else "native",
                        historical_core_sha256=core_hash, matches_archived_core=name == "B",
                        result_file="roots.txt", lambda_cr=None)
            yield job, deck, info


def _paired(case_id):
    folder = CAE / case_id.lower().replace("-", "_")
    with (folder / "paired_cases.csv").open(encoding="utf-8-sig", newline="") as src:
        rows = list(csv.DictReader(src))
    require(rows and all(r["case_id"] == case_id and int(r["set"]) == i and
                         r["engineering_release"].lower() == "false" for i, r in enumerate(rows, 1)),
            "foreign paired rows")
    return rows


def _buckling(case, export_dir):
    jobs = []
    for job, raw, info in buckling_decks(case):
        _write_deck(export_dir, job, "frame.inp", raw)
        jobs.append(info)
    paired = _paired(case.case_id)
    labels = loaded._labels(native.states(case.data[3]))
    require(labels == [r["load_state"] for r in paired], "case order changed")
    v5 = min(float(r["v5_lambda_cr"]) for r in paired)
    prior = min(float(r["native_lambda_cr"]) for r in paired)
    require(math.isclose(v5, case.metrics["lambda_cr"], rel_tol=1.e-8), "changed research reference")
    return dict(case_id=case.case_id, provenance=case.provenance, case_ids=labels, jobs=jobs,
                reference_lambda=v5, archived_native_lambda=prior,
                archived_signed_error_pct=100 * (prior / v5 - 1), decomposition=None,
                engineering_release=False)


def buckling_calibration():
    """Observed two-design envelope, not a population safety factor."""
    ratios = {}
    for case_id in ("V5-B12", "V5-N05"):
        rows = _paired(case_id)
        ratios[case_id] = (min(float(r["native_lambda_cr"]) for r in rows) /
                           min(float(r["v5_lambda_cr"]) for r in rows))
    factor = min(1., *ratios.values())
    return dict(ratios=ratios, observed_lower_ratio=factor, rounded_down_factor=math.floor(1000*factor)/1000,
                formula="lambda_screen = floor(1000 * min(1, min_i(min_s native_i,s / min_s V5_i,s)))"
                        " / 1000 * lambda_V5",
                scope="Two historical design minima only. No population bound or design approval.",
                engineering_release=False)


def build_buckling_audit(*, export_dir=None):
    return dict(vehicles=[_buckling(load_design(key), export_dir) for key in ("V5-B12", "V5-N05")],
                calibration=buckling_calibration(), engineering_release=False)


def decompose_buckling(reference, values):
    """Exact additive differences in percentage points of the research value.

    This is an ordered path. The residual includes any remaining differences
    in element matrices, stress recovery, signed Kg and numerical extraction.
    """
    require(set(values) == set(VARIANTS) and
            all(np.isfinite(x) and x > 0 for x in [reference, *values.values()]),
            "missing or invalid buckling factor")
    path = [reference, *(values[k] for k in ("linear", "shear", "A_direct", "A", "B"))]
    codes = ("unresolved", "beam_interpolation", "shear_default", "seat_discretization", "poisson")
    terms = {code: 100 * (b - a) / reference for code, a, b in zip(codes, path, path[1:])}
    total = 100 * (values["B"] / reference - 1)
    require(abs(math.fsum(terms.values()) - total) < 1.e-9, "unclosed contrast")
    direct = 100 * (values["B_direct"] - values["A_direct"]) / reference
    return dict(percentage_points=terms, total_pct=total, direct_poisson_pp=direct,
                interaction_pp=terms["poisson"] - direct, engineering_release=False)


def reduce_buckling_results(case_id, directory):
    """Read six completed roots.txt exports. Match by load-set ID before subtraction."""
    require(case_id in ("V5-B12", "V5-N05"), "unknown native comparison")
    paired = _paired(case_id)
    n = len(paired)
    results = {}
    for code in VARIANTS:
        name = case_id.lower().replace("-", "_") + "_" + code
        roots = np.loadtxt(Path(directory) / name / "roots.txt")
        require(roots.shape == (n, 3) and np.isfinite(roots).all()
                and np.array_equal(roots[:, 0], np.arange(1, n+1))
                and np.all((roots[:, 1] > 0) & (roots[:, 1] <= roots[:, 2])),
                f"missing or invalid roots for {name}")
        results[code] = roots[:, 1]
    ref = np.array([float(r["v5_lambda_cr"]) for r in paired])
    controls = {key: paired[int(np.argmin(arr))]["load_state"] for key, arr in dict(results, V5=ref).items()}
    detail = [dict(case_id=r["load_state"], **decompose_buckling(float(ref[i]),
                   {k: float(v[i]) for k, v in results.items()})) for i, r in enumerate(paired)]
    envelope = decompose_buckling(float(ref.min()), {k: float(v.min()) for k, v in results.items()})
    archive = np.array([float(r["native_lambda_cr"]) for r in paired])
    return dict(case_id=case_id, controlling_states=controls, by_state=detail, envelope=envelope,
                max_abs_B_vs_archive=float(abs(results["B"] - archive).max()), engineering_release=False)


def _m1_source():
    """Reconstruct the sealed compliant V4 shop offline, without reading an RST."""
    hashes = {
        "v41_multi_fidelity_factory_checks.json": "3b3d4d75684d9670d43a2d259e3366d7bcee371937018e05bc6cf662a4ec21a3",
        "m4_submodel_evidence.json": "22f4e3b8ab977c73222be2a6f04d520738c4a5f9c76069ebd282df11420ac3ac",
        "tensile_splice/m1_tensile_splice_evidence.json": "826dc613a9e50a2df8863a2f813483e1276019c56b5e21cbbfff31b4603b0ee2",
    }
    factory, prior, tensile = [json.loads(checked_bytes(V4 / name, h)) for name, h in hashes.items()]
    require(all(r["engineering_release"] is False for r in (factory, prior, tensile)) and
            set(tensile["track_a"]["used_station_evidence"]) == set(HISTORICAL) and
            set(tensile["track_a"]["after_summary"]["failed_stations"]) == set(NEW),
            "legacy station identification drift")
    selection = _read(SHELLS / "selection.json")
    spec, data, ref, archive, _ = global_frames.v4_inputs("fish")
    require(selection["global_rst_sha256"] == archive["files_sha256"]["static0.rst"] and
            selection["original_3_station_batch_sha256"] == hashes["tensile_splice/m1_tensile_splice_evidence.json"]
            and spec.name == tensile["design_id"], "M1 archive binding mismatch")
    model = data[3]
    _, fields, _ = mechanics.analyze(spec, model)
    return spec, data, ref, selection, fields


def _m1_transfer(source, station, scenario):
    spec, data, ref, selection, fields = source
    require(station in HISTORICAL + NEW and scenario in SCENARIOS, "invalid M1 job")
    joint = global_frames.extract_innovative_joints(
        spec, parts=data[1]["parts"], dfm=ref["dfm"], include_splice=True,
        bolt_preload_n=PRELOAD_N, splice_station_id=station)[-1]
    require(len(joint.bolt_parts) == 4 and len(joint.ribs) == 4 and joint.bolt_material == "Q355B"
            and any(p.part == station for p in joint.plates), "wrong M1 station")
    model = data[3]
    history = native.states(model)
    pick = selection["stations"][station]
    work, proof, tare = (pick[k] for k in ("working", "proof105", "tare"))
    transfer.check_pair(model, history[work], history[tare])
    wp, pp, tp = (model["info"][history[i][1]] for i in (work, proof, tare))
    require(history[work][0] == history[proof][0] == history[tare][0] == -.4 and
            history[proof][1] == "105" + history[work][1] and pp["proof"]
            and pp["baseline"] == history[tare][1] and math.isclose(pp["live_kn"], 1.05 * wp["live_kn"])
            and all(pp[k] == tp[k] for k in ("wind_n", "slope_rad", "brake_g", "drive_g", "boundary")),
            "unmatched proof pair")
    states = []
    for kind in (scenario, "tare"):
        index = pick[kind]
        label = "%s/%s" % history[index]
        require(len(pick["forces"][kind]) == 2 and
                all(r["set"] == index + 1 and r["state"] == label and r["station_id"] == station
                    for r in pick["forces"][kind]), "unmatched archived BEAM188 ends")
        bc, _ = transfer.recover_transfer(joint, model, fields[index], label)
        states.append(bc)
    archive = SHELLS / station.lower() / scenario / "evidence.json"
    replay = (station, scenario) != ("P01083", "proof105")
    if replay:
        record = _read(archive)
        old = record["paired_global_states"] if station in HISTORICAL else record["source"]["states"]
        require(record["station"] == station and record["scenario"] == scenario
                and record["NLGEOM"] == ("OFF" if station in HISTORICAL else "ON")
                and np.allclose(joint.joint_origin_global_mm, record["origin_mm"], atol=1.e-6, rtol=0),
                "wrong station archive")
        for previous, recovered, idx in zip(old, states, (pick[scenario], tare), strict=True):
            require(previous["source_set"] == idx + 1 and previous["load_case_id"] == recovered.load_case_id
                    and previous["transfer"] == recovered.to_dict(), "six-DOF transfer drift")
    provenance = dict(load_set=pick[scenario]+1, tare_set=tare+1, load_case_id=states[0].load_case_id,
                      matched_tare_id=states[1].load_case_id, historical_transfer_reproduced=replay,
                      boundary_source="V4 offline Timoshenko field", native_rst_opened=False,
                      global_rst_sha256=selection["global_rst_sha256"],
                      transfer_sha256=seal([t.to_dict() for t in states]), engineering_release=False)
    return joint, states, provenance


def m1_geometry(joint, refinement=1.):
    """Private mesh binding. Never mutate the shared cached geometry or compiler."""
    if refinement == 1.:
        return shell_geometry.geometry_for(joint)
    require(refinement == 1.5, "unsupported mesh ratio")
    from copy import copy
    from ..m4_submodel import splice_mesh

    # The stock mesh_size_mm controls only toe_grid. Also scale the spacing
    # used on both chord walls and both flange O-grid boundaries. Retain all
    # physical knots, weld sample positions and concentric washer radii.
    def finer_grid(knots, size):
        return shell_geometry.grid(knots, size / refinement)

    plate = native.h.bind(splice_mesh._perforated_plate, grid=finer_grid)
    splice = native.h.bind(splice_mesh.splice, grid=finer_grid, _perforated_plate=plate)
    base = shell_geometry.geometry_for(joint)
    mesh = copy(base)
    mesh.spec = replace(joint, mesh_size_mm=joint.mesh_size_mm / refinement)
    mesh.pitch = mesh.spec.mesh_size_mm
    mesh.sharp_edges, mesh.paths, mesh.panels, mesh.cuts = [], [], [], []
    splice(mesh)
    mesh._assemble()
    require(mesh.element_count > base.element_count and mesh.cuts == base.cuts
            and mesh.paths == base.paths and mesh.bolts == base.bolts
            and mesh.sections == base.sections, "refinement changed physical stations")
    return mesh


def _original_coordinate_post():
    """Write original-arm RF next to V5's existing FSUM and displaced-arm RF file."""
    lines = ["*CFOPEN,cut_original,txt"]
    for step in (1, 2, 3):
        lines.extend([f"SET,{step},LAST", "RSYS,0", "ALLSEL,ALL"])
        for side, component in enumerate(("CM_CUT_ALL", "CM_CUT_CHORD_L", "CM_CUT_CHORD_R")):
            lines.append("CMSEL,S," + component)
            block = "\n".join(shell._deformed_reactions(component))
            for axis in "XYZ":
                arm = f"Q_{axis}=N{axis}(CUR_N)"
                block = _replace_once(block, arm + f"+U{axis}(CUR_N)", arm)
            lines.append(block)
            for values in ("R_X,R_Y,R_Z", "R_MX,R_MY,R_MZ"):
                lines.extend([f"*VWRITE,{step},{side},{values}", "(5E23.14)"])
            lines.append("ALLSEL,ALL")
    return "\n".join([*lines, "*CFCLOS", ""])


@lru_cache(maxsize=1)
def _seven_station_reference():
    """Read only the sealed text. Importing run_v5_native_cae would change TEMP."""
    hashes = {path: h for h, path in (line.split(maxsplit=1) for line in
                                     (CAE / "SHA256SUMS").read_text("utf-8-sig").splitlines())}
    reference = None
    for station in NEW:
        for scenario in SCENARIOS:
            filename = f"v5_{station.lower()}_{scenario}.mac"
            path = SHELLS / station.lower() / scenario / filename
            raw = checked_bytes(path, hashes[path.relative_to(CAE).as_posix()]).decode("ascii")
            require(raw.count("NLGEOM,ON\n") == 1 and raw.count("\nSOLVE\n") == 3,
                    "unexpected seven-station baseline")
            # Identical contact settings from target definition up to the
            # pilots. Keep variable diameters/coordinates in the geometry.
            contact = raw[raw.index("ET,2,TARGE170\n"):raw.index("! M20 1 ")]
            controls = raw[raw.index("/SOLU\n"):raw.index("TIME,1\n")]
            cut = raw[raw.index("*CFOPEN,cut_check,txt\n"):].removesuffix("FINISH\n/EXIT,NOSAVE\n")
            current = contact, controls, cut
            require(reference is None or reference == current, "seven-station controls disagree")
            reference = current
    return reference


def check_m1_deck(deck, job, mesh, states):
    contact, controls, cut = _seven_station_reference()
    cycle = "".join(line + "\n" for i, state in enumerate([None, *states], 1)
                    for line in shell._solution(state, i, True))
    fixed = ("! SHELL181 | mm - N - MPa - tonne - s | engineering_release: false",
             f"/FILNAME,{job},0", "ENG_REL=0", "ET,1,SHELL181", "MP,EX,1,206000",
             "MP,PRXY,1,0.30", "MP,DENS,1,7.85E-09", "NLGEOM,ON", "NROPT,UNSYM",
             "MP,MU,90,0.30", "RMODIF,1,3,10", "RMODIF,1,4,0.001",
             "CNVTOL,F,,0.0005,2,1.0", "CNVTOL,M,,0.0005,2,1.0",
             f"PRE_N={shell._fmt(mesh.spec.bolt_preload_n)}")
    lines = deck.splitlines()
    require(deck.isascii() and max(map(len, lines)) <= 640 and all(lines.count(t) == 1 for t in fixed)
            and "NLGEOM,OFF" not in deck and lines.count("SOLVE") == 3 and lines.count("FSUM") == 15
            and deck.count("PSMESH,") == deck.count("SLOAD,") == 4
            and all(f"SLOAD,{i},PL01,TINY,FORC,PRE_N,1,2" in lines for i in range(101, 105))
            and deck.count(contact) == 1 and deck.count(controls + cycle + "FINISH\n/POST1\n") == 1
            and deck.endswith(cut + _original_coordinate_post() + "FINISH\n/EXIT,NOSAVE\n")
            and all(len(line) <= 80 for line in lines if line.startswith(("*VWRITE", "(")))
            and lines.count("*ENDDO") == deck.count("*DO,") and lines.count("*CFCLOS") == 3,
            "M1 nonlinear deck, transfer, unit or postprocessing mismatch")
    require(deck.count("\nMP,PRXY,") == 1 and deck.count("\nNLGEOM,") == 1 and
            ("\n".join(shell._mesh(mesh)) + "\n") in deck, "M1 physical mesh or material changed")
    return dict(status="PASS", contact_sha256=sha256(contact.encode()).hexdigest(),
                controls_sha256=sha256(controls.encode()).hexdigest(), step_sha256=sha256(cycle.encode()).hexdigest(),
                cut_check_sha256=sha256(cut.encode()).hexdigest(), engineering_release=False)


def _shell_deck(joint, states, job, refinement, preload):
    require(preload in (.9, 1., 1.1), "unsupported preload")
    mesh = m1_geometry(replace(joint, bolt_preload_n=round(PRELOAD_N * preload, 6)), refinement)
    compile_deck = native.h.bind(shell.compile_shell181_apdl, geometry_for=lambda spec: mesh)
    preview = RUNS / "wave2_submodel_preview" / job
    original = compile_deck(mesh.spec, states[0], min_boundary_transfer=states[1], jobname=job,
                            workdir=preview, tmpdir=shell.DEFAULT_ANSYS_TMP_DIR)
    legacy = shell.lint_apdl_script(original, jobname=job, require_cycle=True)
    require(legacy.passed, "legacy input failed before NLGEOM conversion")
    deck = _steel(original.encode("ascii"), .30).decode("ascii")
    deck = _replace_once(deck, str(preview), str(STAGE3 / job))
    deck = _replace_once(deck, "NLGEOM,OFF\n", "NLGEOM,ON\n")
    for comp in ("F", "M"):
        deck = _replace_once(deck, f"CNVTOL,{comp},,0.005,", f"CNVTOL,{comp},,0.0005,")
    suffix = "FINISH\n/EXIT,NOSAVE\n"
    require(deck.endswith(suffix), "unexpected shell exit")
    deck = deck.removesuffix(suffix) + _seven_station_reference()[2] + _original_coordinate_post() + suffix
    audit = check_m1_deck(deck, job, mesh, states)
    return deck, mesh, audit


def m1_decks():
    """Six nominal pairs of load and tare. A single one-factor sensitivity series
    uses the measured worst preload ratio of the 14 new historical jobs.
    """
    source = _m1_source()
    jobs = [(s, sc, "base", 1., 1.) for s in HISTORICAL for sc in SCENARIOS]
    jobs.extend(("P01047", "proof105", variant, ratio, p) for variant, ratio, p in (
        ("base", 1., 1.), ("fine", 1.5, 1.), ("minus10", 1., .9), ("plus10", 1., 1.1)))
    for station, scenario, variant, refinement, preload in jobs:
        job = f"v52_{station.lower()}_{scenario}_{variant}"
        joint, states, provenance = _m1_transfer(source, station, scenario)
        deck, mesh, audit = _shell_deck(joint, states, job, refinement, preload)
        raw = deck.encode("ascii")
        row = dict(job=job, station_id=station, scenario=scenario, variant=variant, units=UNITS,
                   provenance=provenance, deck_checks=audit, apdl_sha256=sha256(raw).hexdigest(),
                   mesh_refinement=refinement, mesh_size_mm=mesh.pitch, shell_elements=mesh.element_count,
                   shell_nodes=len(mesh.nodes), max_aspect_ratio=mesh.max_aspect_ratio,
                   min_corner_angle_deg=mesh.min_corner_angle_deg, preload_n=mesh.spec.bolt_preload_n,
                   fabrication_sha256=joint.fabrication_sha256, NLGEOM="ON", steel_nu=.30,
                   contact_mu=.30, fkn=10., ftoln=.001, load_steps=3, executed=False,
                   engineering_release=False)
        yield job, raw, row


def _balance(cuts):
    """Max absolute component of the sum, divided by the strongest single cut."""
    require(cuts.shape == (3, 6) and np.isfinite(cuts).all(), "invalid cut records")
    scale = np.abs(cuts[1:].reshape(2, 2, 3)).max((0, 2))
    require(np.all(scale > 0), "undefined cut normalization")
    require(np.allclose(cuts[0], cuts[1:].sum(0), rtol=1.e-6, atol=.001),
            "left and right cut records do not sum to the total")
    absolute = np.abs(cuts[0].reshape(2, 3)).max(1)
    return dict(max_force_imbalance_n=float(absolute[0]), reference_force_n=float(scale[0]),
                max_moment_imbalance_nmm=float(absolute[1]), reference_moment_nmm=float(scale[1]),
                relative_force=float(absolute[0] / scale[0]), relative_moment=float(absolute[1] / scale[1]))


def _diagnosis(step, fsum, original, moved):
    # All three arrays are in the internal-force convention. For the archived
    # binary audits this requires reversing the sign of both RST RF arrays.
    a, b, c = map(_balance, (fsum, original, moved))
    require(np.allclose(original[:, :3], moved[:, :3], rtol=1.e-8, atol=1.e-4),
            "lever-arm change altered forces")
    return dict(step=step, fsum=a, rf_x=b, rf_x_plus_u=c,
                peak_cut_arm_effect_nmm=float(abs(moved[1:, 3:] - original[1:, 3:]).max()),
                net_arm_effect_nmm=float(abs(moved[0, 3:] - original[0, 3:]).max()),
                fsum_minus_rf_x_nmm=float(abs(fsum[0, 3:] - original[0, 3:]).max()),
                exceeds_1e_minus4=a["relative_moment"] > 1.e-4, engineering_release=False)


def diagnose_moment_exports(folder):
    """Reduce the two POST1 exports with exact step/side validation."""
    def read(name, count):
        raw = np.loadtxt(Path(folder) / name)
        require(raw.shape == (9*count, 5) and np.isfinite(raw).all()
                and np.array_equal(raw[:, 0], np.repeat([1, 2, 3], 3*count))
                and np.array_equal(raw[:, 1], np.tile(np.repeat([0, 1, 2], count), 3)),
                "incomplete or reordered cut records")
        return raw[:, 2:].reshape(3, 3, 3 * count)
    both, original = read("cut_check.txt", 4), read("cut_original.txt", 2)
    return dict(steps=[_diagnosis(i+1, both[i, :, :6], original[i], both[i, :, 6:])
                       for i in range(3)], engineering_release=False)


def archived_moment_diagnostics():
    """Recompute all 42 rows from archived vectors, independently of the report ratios."""
    rows = []
    for station in NEW:
        for scenario in SCENARIOS:
            record = _read(SHELLS / station.lower() / scenario / "evidence.json")
            cuts = record["results"]["cuts"]
            require([r["step"] for r in cuts] == [1, 2, 3], "missing cut step")
            for cut in cuts:
                fixed = cut["rst_original_about_origin"]
                sides = [fixed["CM_CUT_CHORD_" + k] for k in "LR"]
                original = -np.array([side["force_n"] + side["moment_nmm"] for side in sides])
                moved = -np.asarray(cut["rst_deformed_about_origin"])
                fsum = np.vstack([cut["fsum_total"], cut["fsum_cuts"]])
                entry = _diagnosis(cut["step"], fsum, np.vstack([original.sum(0), original]),
                                   np.vstack([moved.sum(0), moved]))
                require(math.isclose(entry["fsum"]["relative_moment"], cut["fsum_relative_moment"])
                        and math.isclose(entry["rf_x_plus_u"]["relative_moment"], cut["rf_relative_moment"]),
                        "stored moment metric mismatch")
                rows.append(dict(entry, station_id=station, scenario=scenario, job=record["job"]))
    preload = [r for r in rows if r["step"] == 1]
    exceed = [r for r in preload if r["exceeds_1e_minus4"]]
    worst = max(preload, key=lambda r: r["fsum"]["relative_moment"])
    return dict(steps=rows, preload_jobs=len(preload), preload_exceedances=len(exceed),
                load_or_tare_exceedances=sum(r["exceeds_1e_minus4"] for r in rows if r["step"] != 1),
                worst_preload_job=worst["job"], max_preload_ratio=worst["fsum"]["relative_moment"],
                max_abs_preload_residual_nmm=max(r["fsum"]["max_moment_imbalance_nmm"] for r in preload),
                max_preload_arm_effect_nmm=max(r["peak_cut_arm_effect_nmm"] for r in preload),
                max_preload_fsum_rf_net_difference_nmm=max(r["fsum_minus_rf_x_nmm"] for r in preload),
                explanation="Preload fixes both cuts. Compare x and x+u directly. Small reference moments "
                            "amplify the residual ratio. Solver/contact and mesh effects require controlled reruns.",
                engineering_release=False)


def build_m1_audit(*, export_dir=None):
    archive = archived_moment_diagnostics()
    require(archive["worst_preload_job"] == "v5_p01047_proof105", "review sensitivity selection")
    jobs = []
    for job, raw, row in m1_decks():
        _write_deck(export_dir, job, job + ".mac", raw)
        jobs.append(row)
    return dict(jobs=jobs, historical_stations=list(HISTORICAL), sensitivity_reference="P01047/proof105",
                historical_balance=archive, native_solver_started=False, engineering_release=False)


def offline_preflight(*, export_dir=None):
    """One compilation per vehicle. All checks are byte and field checks only."""
    result = dict(schema="V5.2-TRACK3-1", units=UNITS, engineering_release=False,
                  native_solver_started=False, native_cad_started=False, dynamic_travel_sweep_covered=False,
                  clearance={}, non_uniform=[], buckling=[], calibration=buckling_calibration())
    for key in ("V5-B12", "V5-N05", "V5-B08", "V5-B07"):
        case = load_design(key)
        result["clearance"][key] = case.clearance()
        if key in ("V5-B12", "V5-N05"):
            result["buckling"].append(_buckling(case, export_dir))
        else:
            result["non_uniform"].append(_non_uniform(case, export_dir))
    result["m1"] = build_m1_audit(export_dir=export_dir)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=("all", "buckling", "m1", "non-uniform", "clearance"), default="all")
    parser.add_argument("--export-dir", type=Path, help="new E-drive input folders, no solver launch")
    parser.add_argument("--report", type=Path, help="new JSON output, default stdout")
    reductions = parser.add_mutually_exclusive_group()
    reductions.add_argument("--reduce-moments", type=Path, metavar="JOB_DIR")
    reductions.add_argument("--reduce-roots", nargs=2, metavar=("CASE_ID", "RESULT_DIR"))
    args = parser.parse_args()
    if args.reduce_moments:
        result = diagnose_moment_exports(args.reduce_moments)
    elif args.reduce_roots:
        result = reduce_buckling_results(*args.reduce_roots)
    elif args.group == "clearance":
        result = dict(engineering_release=False, clearance={
            key: load_design(key).clearance() for key in ("V5-B12", "V5-N05", "V5-B08", "V5-B07")})
    else:
        build = {"all": offline_preflight, "m1": build_m1_audit, "buckling": build_buckling_audit,
                 "non-uniform": build_non_uniform_stage3_manifest}[args.group]
        result = build(export_dir=args.export_dir)
    text = json.dumps(result, allow_nan=False, ensure_ascii=False, indent=2) + "\n"
    require(not find_vendor_markers(text), "unexpected vendor marker")
    if args.report:
        with args.report.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
