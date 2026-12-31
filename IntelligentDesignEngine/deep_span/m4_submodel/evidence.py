"""Portable offline replay and an optional read-only native RST and WLB audit."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np

from ..ansys_compiler import seal
from . import rst_audit, solver
from .r2_readback import checked_bytes as _checked_bytes
from .global_frames import (
    CASES, DOCS, FIELD_COLUMNS, FLAGSHIPS, LOAD_CASES, MAX_FRAME_DROT_RAD, MAX_FRAME_DU_MM,
)
from .weld_fatigue import assess_path_spectrum
from .goodman_fatigue import assess_cycle, parse_results_summary
from .schema import (
    PROVENANCE_SCREENING_NOTICE,
    BoundaryDisplacementTransfer,
    CutBoundaryNodeDOF,
    FabricatedPlate, FabricatedTube, MaterialElasticProps,
    SubmodelJointSpec,
    canonical_json,
    canonical_sha256,
)
from .shell181_compiler import compile_shell181_apdl, lint_apdl_script
from .shell_geometry import geometry_for
from ..l4_delivery.schema import find_vendor_markers
from .solver import require, sha
from .transfer import interpolate_beam

BUNDLE = "m4_submodel_evidence.json"
CSV = "m4_submodel_summary.csv"
REPORT = "m4_submodel_report.md"
SEAL = "m4_submodel.sha256"
FIELDS = "global_fields.csv"


def _restore(obj):
    if isinstance(obj, dict):
        return {k: _restore(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return tuple(map(_restore, obj))
    return obj


def joint_from_dict(data):
    obj = _restore(data)
    obj["material_props"] = MaterialElasticProps(**obj["material_props"])
    obj["detail_materials"] = tuple(MaterialElasticProps(**p) for p in obj["detail_materials"])
    for k in ("chords", "stays"):
        obj[k] = tuple(FabricatedTube(**p) for p in obj[k])
    if obj["leg"]:
        obj["leg"] = FabricatedTube(**obj["leg"])
    obj["plates"] = tuple(FabricatedPlate(**p) for p in obj["plates"])
    return SubmodelJointSpec(**obj)


def transfer_from_dict(data):
    obj = _restore(data)
    obj["stations"] = tuple(CutBoundaryNodeDOF(**s) for s in obj["stations"])
    return BoundaryDisplacementTransfer(**obj)


def _read_fields(data, source):
    table = csv.reader(io.StringIO(data.decode("ascii")))
    require(tuple(next(table)) == (*FIELD_COLUMNS, "engineering_release"), "bad field header")
    matrix = []
    for row in table:
        require(len(row) == len(FIELD_COLUMNS) + 1 and row[-1] == "False", "incomplete field row")
        matrix.append(row[:-1])
    values = np.array(matrix, dtype=float)
    require(
        values.shape == (source["graph_nodes"], len(FIELD_COLUMNS)) and np.isfinite(values).all(),
        "incomplete global data",
    )
    xyz = values[:, :3]
    require(
        seal(xyz) == source["nodes_sha256"] and len(np.unique(xyz, axis=0)) > 0,
        "changed global coordinates",
    )
    return xyz, np.split(values[:, 3:], 2, axis=1)


def _check_source(joint, source, parsed, data):
    require(
        source["structural_graph_sha256"] == joint.structural_graph_sha256
        and source["design_id"] == joint.design_id,
        "wrong frame origin",
    )
    cad = source["cad_readback"]
    tubes = (*joint.chords, *joint.stays) + ((joint.leg,) if joint.leg else ())
    part_ids = {p.part for p in (*tubes, *joint.plates)} | set(joint.bolt_parts)
    files = cad["files_sha256"]
    key = source["key"]
    if cad["stage"] == "V4-PROD":
        expected = solver.RUNS / "v4_flagships" / (joint.design_id + "_" + source["input_sha256"][:12])
        require(source.get("run_id") == "v4prod" and source.get("guard_revision") == "V4.0"
                and source["origin"] == f"docs/v4_flagships/{key}_m2.json"
                and source["global_folder"] == str(expected)
                and source["manifest_sha256"] == cad["manifest_sha256"]
                and re.fullmatch("[0-9a-f]{64}", source["manifest_sha256"]), "wrong V4 global source")
    require(
        cad["stage"] in ("R2-R2", "R2-R3", "V4-PROD") and cad["engineering_release"] is False
        and cad["part_ids"] == sorted(part_ids) and cad["measured_planes"] == 2 * len(tubes)
        and 0 <= cad["max_plane_offset_mm"] < .01 and 0 <= cad["max_extent_error_mm"] <= .05
        and 0 <= cad["max_volume_relative_error"] <= 1e-4
        and (not joint.bolt_count or (0 <= cad["max_seat_error_mm"] < .01
                                      and 0 <= cad["max_bore_offset_mm"] < .01))
        and files[f"{key}_m2.json"] == source["origin_sha256"]
        and set(files) == {f"{joint.design_id}_occurrences.csv", f"{joint.design_id}_mates_gaps.json",
                         f"{key}_m2.json", f"{key}_integrated.json", f"{key}_occt.json"}
        and all(re.fullmatch("[a-f0-9]{64}", v) for v in files.values()),
        "R2 assembly evidence mismatch",
    )
    peak, tare = source["states"]
    cases = source["envelope_mpa"]
    a, b = peak["conditions"], tare["conditions"]
    order = source["native_order"]
    require(
        source["native_rst_verified"] is True and source["fabrication_sha256"] == joint.fabrication_sha256
        and len(cases) == len(order) and set(order) == set(cases)
        and all(math.isfinite(x) and x >= 0 for x in cases.values())
        and cases[source["absolute_governing_case"]] == max(cases.values())
        and peak["source_case_id"] in cases and tare["load_case_id"] in cases
        and not a["proof"] and not b["proof"]
        and peak["settlement_mm"] == tare["settlement_mm"]
        and a["baseline"] == tare["load_case_id"].split("/", 1)[1]
        and a["live_kn"] > 0
        and b["live_kn"] == 0
        and all(a[k] == b[k] for k in ("wind_n", "slope_rad", "brake_g", "drive_g", "boundary")),
        "peak and matched tare required",
    )
    require(
        peak["field_sha256"] != tare["field_sha256"]
        and peak["native_field_sha256"] != tare["native_field_sha256"],
        "duplicate fields",
    )
    xyz, fields = _read_fields(data, source)
    geometry = geometry_for(joint)
    tag, scale = LOAD_CASES[source["case"]]
    require(source["live_increment_factor"] == scale
            and (peak["source_case_id"] == source["working_governing_case"] if tag is None
                 else peak["source_case_id"] == f"0/{tag}")
            and peak["load_case_id"] == peak["source_case_id"] + ("_HALF" if scale == .5 else "")
            and source["dfm"]["passed"] is joint.dfm_screen_passed
            and source["dfm"]["engineering_release"] is False, "working cycle or DFM mismatch")
    transfers = []
    for state, step, field in zip(source["states"], parsed["steps"], fields, strict=True):
        m2, native = np.split(field, 2, axis=1)
        require(
            seal(m2) == state["field_sha256"]
            and seal(native) == state["native_field_sha256"]
            and order.index(state["source_case_id"]) + 1 == state["source_set"]
            and np.max(np.abs(m2[:, :3] - native[:, :3])) == state["max_abs_field_difference_mm"]
            and np.max(np.abs(m2[:, 3:] - native[:, 3:])) == state["max_abs_field_difference_rad"]
            and state["max_abs_field_difference_mm"] <= MAX_FRAME_DU_MM
            and state["max_abs_field_difference_rad"] <= MAX_FRAME_DROT_RAD,
            "global displacement data mismatch",
        )
        transfer = transfer_from_dict(state["transfer"])
        require(
            transfer.load_case_id == state["load_case_id"]
            and transfer.global_model_source == "m2_core.mechanics Timoshenko",
            "untraceable cut",
        )
        transfers.append(transfer)
        for trace, station, cut, other in zip(
            state["end_fields"],
            transfer.stations,
            geometry.cuts,
            state["archived_beam188_stations"],
            strict=True,
        ):
            if "end_node_indices" in trace:
                raw_idx = trace["end_node_indices"]
                require(
                    isinstance(raw_idx, list)
                    and len(raw_idx) == 2
                    and all(type(i) is int and 0 <= i < len(xyz) for i in raw_idx)
                    and raw_idx[0] != raw_idx[1]
                    and np.array_equal(xyz[raw_idx], trace["ends_global_mm"]),
                    "global beam endpoints",
                )
                indices = np.array(raw_idx, dtype=int)
            else:
                ends = [np.flatnonzero((xyz == np.array(pt)).all(1)) for pt in trace["ends_global_mm"]]
                require(len(ends) == 2 and all(len(v) >= 1 for v in ends), "global beam endpoints")
                resolved = []
                for cand, dof in zip(ends, trace["end_dof"], strict=True):
                    if len(cand) == 1:
                        resolved.append(int(cand[0]))
                    else:
                        hits = [int(idx) for idx in cand if np.array_equal(m2[idx], dof)]
                        require(len(hits) == 1, "global beam endpoints")
                        resolved.append(hits[0])
                indices = np.array(resolved, dtype=int)
            require(
                trace["part"] == cut.part
                and trace["kind"].endswith(cut.kind)
                and np.array_equal(m2[indices], trace["end_dof"]),
                "cut reconstruction endpoint mismatch",
            )
            beam188 = interpolate_beam({**trace, "end_dof": native[indices]})
            archived = [other[key] for key in ("ux_mm", "uy_mm", "uz_mm", "rotx_rad", "roty_rad", "rotz_rad")]
            require(
                other["station_name"] == cut.name and np.allclose(archived, beam188, rtol=1e-10, atol=1e-12),
                "native BEAM188 transfer mismatch",
            )
            expected = interpolate_beam(trace)
            q = [
                station.ux_mm,
                station.uy_mm,
                station.uz_mm,
                station.rotx_rad,
                station.roty_rad,
                station.rotz_rad,
            ]
            require(
                trace["component"] == station.station_name
                and np.allclose(
                    trace["target_global_mm"],
                    np.add(joint.joint_origin_global_mm, station.center_mm),
                    rtol=0,
                    atol=1e-6,
                )
                and np.allclose(q, expected, rtol=1e-10, atol=1e-12),
                "cut reconstruction mismatch",
            )
            measured = step["boundary_readback"][station.station_name]
            u = q[:3] + np.cross(q[3:], np.subtract(measured["XYZ"], station.center_mm))
            require(
                np.allclose(measured["U"], u, rtol=0, atol=1e-5)
                and np.allclose(measured["ROT"], q[3:], rtol=0, atol=1e-8),
                "prescribed displacement readback mismatch",
            )
    return transfers


def _check_artifacts(base, record):
    joint = joint_from_dict(record["joint"])
    kind = joint.joint_kind
    job = record["job"]
    source = record["source"]
    require(job == job_name(kind, source["key"], source["case"])
            and joint.design_id == FLAGSHIPS[source["key"]], "invalid job identity")
    receipt = record["launch"]
    folder = Path(receipt["workdir"])
    _check_launch(receipt, folder, job)
    require(folder.name == job and folder.parent.parent == solver.RUNS
            and folder.parent.name.startswith(("wave2_submodel_r2r3_", solver.V4_PREFIX)), "launch mismatch")
    sub = base / job
    macro = _checked_bytes(sub / f"{job}.mac", receipt["input_sha256"])
    err = _checked_bytes(sub / f"{job}.err", receipt["err_sha256"])
    raw = _checked_bytes(sub / "results_summary.txt", receipt["summary_sha256"])
    proof = (sub / "solver_proof.txt").read_text("ascii")
    nsets = 2 + int(bool(joint.bolt_count))
    counts = solver.audit_log(err.decode("ascii"), proof, receipt["exit_code"], steps=nsets)
    require(all(receipt[k] == v for k, v in counts.items()), "inconsistent diagnostic counts")
    lint = lint_apdl_script(macro.decode("ascii"), jobname=job, require_cycle=True)
    require(lint.passed, str(lint.errors))
    parsed = parse_results_summary(raw.decode("ascii"), joint)
    transfers = _check_source(joint, record["source"], parsed, (sub / FIELDS).read_bytes())
    rebuilt = compile_shell181_apdl(
        joint, transfers[0], min_boundary_transfer=transfers[1], jobname=job, workdir=folder
    )
    require(macro == rebuilt.encode("ascii"), "APDL differs from reconstructed model")
    binary = record["binary"]
    independent = record["independent"]
    rst_audit.compare_clamp(independent["clamp"], parsed)
    require(
        independent["rst_sha256"] == binary["rst_sha256"]
        and rst_audit.compare(independent["sets"], parsed) == independent["differences"],
        "independent RST comparison mismatch",
    )
    require(
        binary["sets"] == nsets
        and binary["rst_bytes"] > 0 and re.fullmatch(r"[a-f0-9]{64}", binary["rst_sha256"])
        and binary["outward_quads"] == parsed["mesh"]["elements"]
        and 0 <= binary["max_cut_du_mm"] < 1e-5
        and 0 <= binary["max_cut_drot_rad"] < 1e-7
        and 0 < binary["min_edge_mm"] <= binary["max_edge_mm"]
        and 1 <= binary["max_edge_ratio"] < 12,
        "invalid RST proof",
    )
    if parsed["mesh"]["bolts"]:
        require(
            binary["bolt_groups"] == len(parsed["mesh"]["bolts"])
            and binary["washer_surfaces"] == 8 and len(set(binary["pretension_nodes"])) == 4,
            "unverified bolt assembly",
        )
    ticket = record["archive"]
    ack = ticket["receipt"]
    linked = ack["previously_linked"]
    require(
        ack["case_registered"] == ack["case_archived"] == len(ticket["files"]) - len(linked)
        and len(linked) == len(set(linked))
        and set(linked).issubset(p["file"] for p in ticket["files"])
        and not (ack["case_unconfirmed"] or ack["case_pending"] or ack["pending"] or ack["errors"])
        and len({p["file"] for p in ticket["files"]}) == len(ticket["files"])
        and all(
            p["readback"] is True
            and p["original_path"] == str(folder / p["file"])
            and Path(p["archive_path"]).stem == p["slot"]
            and p["bytes"] >= 16 * 1024**2
            and re.fullmatch("[a-f0-9]{64}", p["sha256"])
            for p in ticket["files"]
        )
        and all(p["sha256"] == binary["rst_sha256"] and p["bytes"] == binary["rst_bytes"]
                for p in ticket["files"] if p["file"] == job + ".rst")
        and (binary["rst_bytes"] < 16 * 1024**2 or any(p["file"] == job + ".rst" for p in ticket["files"])),
        "archive readback missing",
    )
    report, path, paths = assess_cycle(parsed, joint, **record["fatigue_options"])
    require(report.reaction_equilibrium.equilibrium_ok and report.welded_fatigue.damage > 0,
            "invalid paired assessment")
    return json.loads(canonical_json(dict(
        parsed=parsed, assessment=report, governing_path=path, paths=paths,
        lint=lint, engineering_release=False,
    )))


def job_name(kind, key, case):
    if key not in FLAGSHIPS or case not in LOAD_CASES:
        raise ValueError("invalid submodel job key or cycle")
    return f"{CASES[kind]}_{key[0]}_{case}"


def _raw_names(job):
    return [f"{job}.mac", f"{job}.err", "results_summary.txt", "solver_proof.txt", FIELDS]


def _check_launch(receipt, folder, job):
    full = solver.command(folder, job)
    require(
        receipt["workdir"] == str(folder)
        and receipt["command"] == [solver.EXE.name, *full[1:]]
        and receipt["command_sha256"] == canonical_sha256(full)
        and re.fullmatch("[a-f0-9]{64}", receipt["exe_sha256"])
        and receipt["wall_time_s"] > 0
        and receipt["scratch"] == {k: str(solver.TMP) for k in solver.SCRATCH_KEYS},
        "unexpected solver invocation",
    )


def _check_release(obj):
    if isinstance(obj, dict):
        if "engineering_release" in obj:
            require(obj["engineering_release"] is False, "engineering release forbidden")
        for v in obj.values():
            _check_release(v)
    if isinstance(obj, (list, tuple)):
        for v in obj:
            _check_release(v)


SEALED = DOCS / "l4_wave2/submodel"
HISTORICAL = DOCS / "l4_wave2/submodel_r2r3"
OUTPUT = DOCS / "v4_flagships/submodel_v4"
FORMAT = "R2-R3-SHELL181-IIW-2"
V4_FORMAT = "V4-PROD-SHELL181-IIW-1"


def output_location(path):
    """Keep historical global and local campaigns read-only, including redirected paths."""
    target = Path(path).expanduser().absolute()
    real = target.resolve()
    if (real.is_relative_to(SEALED.parent.resolve()) or real != target
            or real.drive.upper() != "E:" or real == Path(real.anchor)):
        raise ValueError("use a fresh E-drive evidence directory outside the sealed submodel")
    return real


def _bundle(base):
    seal = (base / SEAL).read_text("ascii")
    require(re.fullmatch(r"[0-9a-f]{64}  m4_submodel_evidence\.json\n", seal), "invalid bundle seal")
    doc = json.loads(_checked_bytes(base / BUNDLE, seal[:64]))
    _check_release(doc)
    digest = doc.pop("evidence_sha256")
    require(canonical_sha256(doc) == digest and doc["engineering_release"] is False
            and doc["reference_screening_only"] is True, "invalid evidence seal")
    for name, digest in doc["files_sha256"].items():
        path = base / name
        require(path.resolve().is_relative_to(base.resolve()) and not path.is_symlink(),
                "invalid artifact path")
        _checked_bytes(path, digest)
    return doc


def verify_sealed_archive(base=SEALED):
    """Integrity and historical diagnostics only. Never reconstruct or promote a v1 joint."""
    base = Path(base)
    doc = _bundle(base)
    require(doc["schema"] == "Wave2.1-SHELL181-1" and len(doc["runs"]) == 3, "unknown sealed archive")
    expected = {CSV, REPORT}
    for record, kind in zip(doc["runs"], CASES, strict=True):
        job = CASES[kind]
        require(record["joint"]["joint_kind"] == kind, "historical joint identity")
        expected.update(kind + "/" + f for f in _raw_names(job))
        err = (base / kind / (job + ".err")).read_text("ascii")
        proof = (base / kind / "solver_proof.txt").read_text("ascii")
        solver.audit_log(err, proof, record["launch"]["exit_code"])
    require(set(doc["files_sha256"]) == expected, "missing sealed evidence")
    return doc


def aggregate(runs):
    """Use one FAT curve and one path inventory throughout each vehicle/joint spectrum."""
    grouped = {}
    for r in runs:
        key = (r["source"]["key"], r["joint"]["joint_kind"])
        grouped.setdefault(key, []).append(r)
    results = []
    for (vehicle, kind), records in grouped.items():
        first = records[0]
        opts = first["fatigue_options"]
        assumption = opts["spectrum_assumption"]
        fat = opts["fat_class_mpa"]
        thickness = {k: v["peak"]["plate_thickness_mm"] for k, v in first["paths"].items()}
        pairs, counts, clamps = {}, {}, {}
        for r in records:
            options = r["fatigue_options"]
            name = options["case_name"]
            require(name not in pairs and name == r["source"]["case"] and options["fat_class_mpa"] == fat
                    and options["spectrum_assumption"] == assumption and r["joint"] == first["joint"],
                    "mixed detail, curve or duplicate spectrum case")
            pairs[name] = {k: tuple(v[state]["governing_sigma_hs_mpa"] for state in ("peak", "tare"))
                           for k, v in r["paths"].items()}
            counts[name] = options["cycles"]
            if r["joint"]["bolt_parts"]:
                parsed = r["parsed"]
                states = [parsed["preload"], *(row["bolt_response"] for row in parsed["steps"])]
                readings = r["independent"]["clamp"]
                rst_audit.compare_clamp(readings, parsed)
                clamps[name] = [
                    dict(row, max_reported_slide_mm=reading["max_reported_slide_mm"])
                    for row, reading in zip(states, readings, strict=True)
                ]
        governing, by_path = assess_path_spectrum(pairs, counts, thickness, fat_class_mpa=fat,
                                                  spectrum_assumption=assumption)
        results.append(dict(vehicle=FLAGSHIPS[vehicle], joint_kind=kind, governing_path=governing,
                            welded_fatigue=by_path[governing].to_dict(),
                            path_damage={name: value.damage for name, value in by_path.items()}, clamps=clamps,
                            dfm_screen_passed=first["joint"]["dfm_screen_passed"],
                            reference_screening_only=True, engineering_release=False))
    return json.loads(canonical_json(results))


def _reports(results, *, v4=False):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("vehicle", "joint_kind", "path", "FAT_MPa", "t_mm", "cycles", "range_eq_MPa",
                     "D", "dfm_screen_passed", "reference_screening_only", "engineering_release"))
    lines = [
        "# " + ("V4-PROD" if v4 else "R2-R3") + " welded hot-spot screening", "", PROVENANCE_SCREENING_NOTICE, "",
        "reference_screening_only=True  engineering_release=False", "",
        results[0]["welded_fatigue"]["spectrum_assumption"], "",
        results[0]["welded_fatigue"]["basis"], "",
        "Each row gives the largest damage at a fixed physical surface path. "
        "Ranges are peak minus matched tare in absolute value. "
        "The equivalent range gives the same damage over the listed count.", "",
        "| Vehicle | Joint | Path | FAT | Wall (mm) | Cycles | Equivalent range (MPa) | D | DFM |",
        "|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for result in results:
        f = result["welded_fatigue"]
        row = (result["vehicle"], CASES[result["joint_kind"]], result["governing_path"],
               f["curve"]["fat_class_mpa"], f["curve"]["thickness_mm"], f["total_cycles"],
               f["equivalent_range_mpa"], f["damage"], result["dfm_screen_passed"])
        writer.writerow((*row, True, False))
        lines.append("| " + " | ".join(f"{v:.7g}" if isinstance(v, float) else str(v) for v in row) + " |")
    lines.extend(["", "## Counted cycles at the governing path", "",
        "Signed hot-spot stresses are in MPa. The full absolute difference drives each Miner term. "
        "A zero range contributes no damage and has no finite curve life.", "",
        "| Vehicle | Joint | Path | Case | n | Loaded | Tare | Range | m | N | n/N |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|"])
    for result in results:
        for term in result["welded_fatigue"]["spectrum"]:
            cycle = term["cycle"]
            row = (result["vehicle"], CASES[result["joint_kind"]], result["governing_path"],
                   cycle["name"], cycle["cycles"], cycle["peak_mpa"], cycle["tare_mpa"],
                   term["stress_range_mpa"], term["slope"], term["cycles_to_failure"] or "—", term["damage"])
            lines.append("| "+" | ".join(f"{v:.7g}" if isinstance(v, float) else str(v) for v in row)+" |")
    if any(r["clamps"] for r in results):
        lines.extend(["", "## Splice response", "",
            "Each force vector follows the bolt order in the joint record. Changes include "
            "direct tension and possible prying. Contact maxima are at the detection points.", "",
            "| Vehicle | Case | State | Pressure (MPa) | Penetration (mm) | Opening (mm) | "
            "Slide (mm) | Bolt forces (N) | Change from preload (N) |",
            "|---|---|---|---:|---:|---:|---:|---|---|"])
        for result in results:
            for case, states in result["clamps"].items():
                for label, state in zip(("preload", "loaded", "tare"), states, strict=True):
                    axial = ", ".join(f"{v:.7g}" for v in state["axial_n"])
                    change = ", ".join(f"{v:.7g}" for v in state.get("axial_change_from_preload_n", ()))
                    lines.append(
                        f"| {result['vehicle']} | {case} | {label} | {state['max_pressure_mpa']:.7g} "
                        f"| {state['max_penetration_mm']:.7g} | {state['max_reported_gap_mm']:.7g} "
                        f"| {state['max_reported_slide_mm']:.7g} | {axial} | {change or '—'} |"
                    )
    lines.extend(["", "## Review limits", "",
        "R1 plate and stay stock control the geometry. The two " + ("V4" if v4 else "R2") + " flagships have no portal "
        "diaphragm or doubler. A tapered reinforcement is included only when present in the shop.",
        "The weld ramps and washer load footprints are shell idealisations. Bolt preload, "
        "the thickness exponent, FAT class and duty counts need project confirmation.",
        "The fixed pretension direction limits large bolt rotations. Review clamp force, slip, "
        "penetration, local mesh convergence and both signs of the cut reactions.",
        ("Fabrication screens passed weld access for all included details. "
         if all(r.get("dfm_screen_passed") is True for r in results)
         else "Fabrication screens flag weld access on at least one detail. ")
        + "No weld-root, bolt-thread, multiaxial, low-cycle or final code acceptance is implied.", ""])
    return {CSV: stream.getvalue().encode(), REPORT: "\n".join(lines).encode()}


def _write_bundle(base, runs):
    files = {}
    for record in runs:
        job = record["job"]
        receipt = record["launch"]
        command = receipt["command"]
        receipt["command_sha256"] = canonical_sha256(command)
        receipt["command"] = [Path(command[0]).name, *command[1:]]
        folder = Path(receipt["workdir"])
        target = base / job
        target.mkdir()
        for name in _raw_names(job):
            if name == "solver_proof.txt":
                data = record.pop("proof").encode("ascii")
            elif name == FIELDS:
                data = record.pop("field_table").encode("ascii")
            else:
                data = (folder / name).read_bytes()
            (target / name).write_bytes(data)
            files[job + "/" + name] = sha(data)
        record.update(_check_artifacts(base, record))
    results = aggregate(runs)
    for name, data in _reports(results, v4=True).items():
        (base / name).write_bytes(data)
        files[name] = sha(data)
    doc = dict(schema=V4_FORMAT, units="mm-N-MPa-tonne-s", runs=runs, results=results,
               reference_screening_only=True, engineering_release=False,
               provenance_notice=PROVENANCE_SCREENING_NOTICE, files_sha256=files)
    _check_release(doc)
    doc["evidence_sha256"] = canonical_sha256(doc)
    raw = (json.dumps(doc, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    require(not find_vendor_markers(raw.decode()), "vendor marker in evidence")
    (base / BUNDLE).write_bytes(raw)
    (base / SEAL).write_bytes(f"{sha(raw)}  {BUNDLE}\n".encode())


def verify(base, *, verbose=True):
    base = Path(base)
    doc = _bundle(base)
    if doc["schema"] == "Wave2.1-SHELL181-1":
        return verify_sealed_archive(base)
    v4 = doc["schema"] == V4_FORMAT
    require(doc["schema"] in (FORMAT, V4_FORMAT) and doc["units"] == "mm-N-MPa-tonne-s"
            and doc["provenance_notice"] == PROVENANCE_SCREENING_NOTICE, "unexpected evidence format")
    runs = doc["runs"]
    expected = {CSV, REPORT}
    intervals = []
    jobs = set()
    assumptions = {}
    for record in runs:
        source = record["source"]
        folder = Path(record["launch"]["workdir"])
        require((source["cad_readback"]["stage"] == "V4-PROD") == v4
                and folder.parent.name.startswith(solver.V4_PREFIX if v4 else "wave2_submodel_r2r3_"),
                "mixed evidence generations")
        if v4:
            require(source["manifest_sha256"] == runs[0]["source"]["manifest_sha256"]
                    and folder.parent == Path(runs[0]["launch"]["workdir"]).parent,
                    "mixed V4 campaigns")
            if record["joint"]["bolt_parts"]:
                audit = record["independent"]
                cuts = audit.get("preload_reactions", {})
                loaded = audit["sets"][0]["reactions"]
                require(cuts.keys() == loaded.keys() == {"CM_CUT_CHORD_L", "CM_CUT_CHORD_R"}
                        and all(cut["count"] == loaded[name]["count"] > 0
                                and all(len(cut[field]) == 3 and all(map(math.isfinite, cut[field]))
                                        for field in ("force_n", "moment_nmm"))
                                for name, cut in cuts.items()), "missing V4 preload reactions")
        job = record["job"]
        require(job not in jobs and re.fullmatch(r"[a-z0-9_]{1,32}", job), "duplicate or invalid job")
        jobs.add(job)
        case = record["source"]["case"]
        options = record["fatigue_options"]
        require(options == assumptions.setdefault(case, options), "different assumptions for one load case")
        expected.update(job + "/" + f for f in _raw_names(job))
        replay = _check_artifacts(base, record)
        for k, v in replay.items():
            require(canonical_sha256(record[k]) == canonical_sha256(v), f"replay mismatch {k}")
        info = record["launch"]
        intervals.append((datetime.fromisoformat(info["started_utc"]), datetime.fromisoformat(info["finished_utc"])))
    require(set(doc["files_sha256"]) == expected, "artifact inventory mismatch")
    required = {job_name(kind, key, case) for key in {r["source"]["key"] for r in runs}
                for case in {r["source"]["case"] for r in runs} for kind in CASES}
    require(jobs and required == jobs, "missing case or joint")
    require("working_peak" not in assumptions or len(assumptions) == 1, "double-counted envelope case")
    intervals.sort()
    require(all(a < b for a, b in intervals) and all(a[1] <= b[0] for a, b in zip(intervals, intervals[1:])),
            "overlapping solver jobs")
    results = aggregate(runs)
    require(doc["results"] == results, "spectrum replay mismatch")
    for name, content in _reports(results, v4=v4).items():
        require(sha(content) == doc["files_sha256"][name], "summary replay mismatch")
    if verbose:
        print(f"PASS {len(jobs)} serial analyses, {len(results)} spectra, engineering_release=False")
    return doc


def verify_native(base):
    """Read only. Re-open the six-DOF RSTs through the original paths and recheck WLB tickets."""
    base = Path(base)
    doc = verify(base, verbose=False)
    require(doc["schema"] == V4_FORMAT, "native reread is limited to the V4 bundle")
    solver.require_idle()
    storage = solver.storage("--status")
    require(storage["wlb"] and not storage["pending"], "WLB unavailable or pending")
    total = 0
    for record in doc["runs"]:
        name = record["job"]
        folder = Path(record["launch"]["workdir"])
        require(folder.resolve(strict=True) == folder, "redirected native campaign")
        deck = _checked_bytes(base / name / f"{name}.mac", record["launch"]["input_sha256"])
        launch, _, _, raw = solver.read_job(folder, name, deck.decode("ascii"))
        launch["command_sha256"] = canonical_sha256(launch["command"])
        launch["command"][0] = solver.EXE.name
        require(launch == record["launch"], "native execution log drift")
        joint = joint_from_dict(record["joint"])
        transfers = [transfer_from_dict(s["transfer"]) for s in record["source"]["states"]]
        parsed = parse_results_summary(raw.decode("ascii"), joint)
        binary, independent = solver.check_binary(folder / f"{name}.rst", joint, transfers, parsed)
        require(binary == record["binary"] and canonical_sha256(independent) == canonical_sha256(record["independent"]),
                "native binary readback has changed")
        files = record["archive"]["files"]
        require(json.loads((folder / "archive.json").read_bytes()) == record["archive"]["receipt"],
                "archive acknowledgement drift")
        for row in files:
            file = row["file"]
            suffix = Path(file).suffix
            require(suffix in storage["formats"] and file == name + suffix, "unexpected archived filename")
            ticket = solver.prior._archive_record(folder / file)
            target = solver.prior.storage()._slot_path(ticket["slot"], suffix)
            require(dict(ticket, original_path=str(folder / file), archive_path=str(target)) == row,
                    "native ticket changed")
        total += len(files)
        print(f"PASS {name} | {binary['sets']} RST sets | {len(files)} verified WLB files", flush=True)
    solver.require_idle()
    print(f"PASS {len(doc['runs'])} native rereads, {total} WLB files, no solver launched")
    return doc


def publish(base, runs):
    """Stage and verify all artifacts, then publish a new directory without replacing old evidence."""
    base = output_location(base)
    if os.path.lexists(base):
        raise FileExistsError(f"choose a fresh campaign directory: {base}")
    base.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base.parent, prefix=".v4_submodel_") as tmp:
        stage = Path(tmp) / "ready"
        stage.mkdir()
        _write_bundle(stage, runs)
        verify(stage, verbose=False)
        stage.rename(base)
    return verify(base)
