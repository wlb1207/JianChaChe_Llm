"""Wave 3B deterministic repair and review-revise demonstration.

The solver path is E-drive only.  Every real case is created by
``dynamic_case_registry.register_case`` with ``dry_run=False``.  The registry
owns the serial MAPDL lock and the WLB submission.  This script adds an
independent rotational RST reread and writes evidence below the case folder.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import subprocess
import sys
import json
import re
import os
from pathlib import Path
from typing import Any

from closed_loop_protocol import (
    BudgetLedger, MappedEvidence, RevisionInputError, bounded_repair, clean_route, design_hash, record_hash,
    final_acceptance_gate, _final_acceptance_gate, review_revise,
)
from dynamic_case_registry import _inputs, register_case, sha256, verify_registration
from solver_execution_lock import solver_execution_lock
from wave3a_cases import design as base_design


ROOT = Path(__file__).resolve().parents[2]
RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs")
STUDY = "wave3_3b_20261220"
SUPPORT = "adaptive_body_extremes.tsv"
ARCHIVER = ROOT / "LlmWpfPrototype/Research/Storage/archive_results.py"
LOCKS = dict(rail_gauge=4200., n1=4, n2=5, truss_material="Q355B",
             chord_h_max=100., min_clearance_mm=150.)
CANDIDATES = ((70, 70, 6), (80, 85, 5), (80, 100, 6))
LOADS = ROOT / "docs" / "wave1_1c_loads_audit.json"
PROFILES = ROOT / "docs" / "wave2_2d_complex_profiles.json"
CAD_ROOT = Path(r"E:\SolidWorks_CAD_Workspace\models\wave2_2e_20261219")


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_inputs() -> dict[str, Any]:
    loads = read_json(LOADS)
    profiles = read_json(PROFILES)
    cases = {row["case_id"][:2]: row for row in loads["cases"]
             if row.get("case_id", "").startswith(("c2", "c3"))}
    for key, q, cx, patch, split in (("c2", 125., 1.30, 200., "legacy_scaled"),
                                     ("c3", 150., 1.70, 100., "jtt1430_split")):
        case, baseline = cases[key], profiles["comparison"][key]
        params = case["params"]
        expected = dict(n1=4, n2=5, upper_b=70., upper_h=70., upper_t=5., lower_b=70., lower_h=70.,
                        lower_t=5., material="Q355B", live_total_n=20000., wind_q_pa=q, wind_cx=cx,
                        p16_mode="bearing", p16_mesh_mm=40., end_load_mode="plate", eccentric_ratio=1.,
                        test_load_split=split, lc7_footprint_mm=patch)
        if (any(params[k] != v for k, v in expected.items()) or case["case_id"] !=
                f"{key}_20kn_plate100_{int(q)}pa_cx{round(cx * 100)}" or baseline["element"] != 2163
                or baseline["step"] != "LC9" or baseline["rotated_mm"] >= 150.):
            raise ValueError(f"Sealed 1C/2D case changed: {key}")
    return {"loads": loads, "profiles": profiles, "cases": cases,
            "comparison": profiles["comparison"]}


def bridge_from_source(loads: dict[str, Any]) -> dict[str, Any]:
    bridge = dict(loads["cad"]["bridge_geometry_source"])
    if (bridge["rail_mode"] != "fixed" or bridge["rail_gauge_mm"] != 4200.
            or bridge["rated_load_kn"] != 20. or bridge["deck_total_width_mm"] != 16410.):
        raise ValueError("1C bridge geometry changed")
    return bridge


def candidate_design(bridge: dict[str, Any], b: float, h: float, t: float) -> dict[str, Any]:
    result = base_design(n1=4, n2=5, b=b, h=h, t=t, bridge=bridge)
    result["web_mm"] = 5.0
    result["col70_mm"] = 5.0
    result["material"] = "Q355B"
    result["bridge"] = dict(bridge)
    return result


def candidate_analysis(case: dict[str, Any]) -> dict[str, Any]:
    params = case["params"]
    return dict(
        full_envelope=True,
        wind_distribution_mode="tributary",
        wind_cx=float(params["wind_cx"]),
        p16_mode="bearing",
        p16_mesh_mm=40.0,
        p16_extremes_tsv=params["p16_extremes_tsv"],
        end_load_mode="plate",
        eccentric_ratio=float(params["eccentric_ratio"]),
        lc7_footprint_mm=float(params["lc7_footprint_mm"]),
        test_load_split=params["test_load_split"],
        task_limit_mm=48.0,
        measured_web_override=True,
        do_modal=0,
        do_fatigue=0,
        do_png=0,
        linear_solver="pcg4",
        keypoint_decimals=9,
        convention_version="0A-3A",
        equilibrium_moment_tol_nmm=2.0,
    )


def metrics(path: Path) -> dict[str, float]:
    result: dict[str, float] = {}
    with path.open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream):
            try:
                result[row["metric"]] = float(row["value"])
            except (KeyError, TypeError, ValueError):
                pass
    return result


def rotational_rst_audit(folder: Path, design: dict[str, Any]) -> dict[str, Any]:
    """Re-read the just-created RST through the independent 3D rotation audit."""
    from build_parametric_apdl import ApdlDesignParams
    from fea_post_audit import audit_rst

    source = read_json(folder / "apdl_audit.json")
    params = ApdlDesignParams(**source["params"])
    result = audit_rst(folder / "case.rst", source["meta"],
                      metrics(folder / "metrics.csv"), params,
                      bridge=dict(design["bridge"], outline=design.get("outline")), rotational=True)
    return result


def archive_status() -> dict:
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ARCHIVER), "--status"],
                            cwd=ROOT, capture_output=True, check=True)
    state = json.loads(result.stdout)
    if state["wlb"] is not True or state["pending"] != 0 or Path(state["runs"]) != RUNS_ROOT:
        raise ValueError("WLB or E-drive run root not ready")
    return state


def mechanics(folder: Path, rotation: dict) -> dict:
    source = read_json(folder / "apdl_audit.json")
    audit = source["audit"]
    m = metrics(folder / "metrics.csv")
    steps = rotation["steps"]
    from build_parametric_apdl import ApdlDesignParams, evaluate_apdl_metrics
    computed = evaluate_apdl_metrics(m, ApdlDesignParams(**source["params"]))
    if any(audit[k] != computed[k] for k in ("static_stiffness", "stress_combinations")):
        raise ValueError("Static audit and frozen metrics disagree")
    if ({k: v["index"] for k, v in steps.items()} != source["meta"]["step_map"]
            or any(len(s["supports"]) != 4 for s in steps.values())):
        raise ValueError("RST load-step or support map changed")
    envelope = rotation["clearance_3d"]
    if (set(envelope["by_step"]) != set(steps) or envelope["minimum"] !=
            min((x["minimum"] for x in envelope["by_step"].values()), key=lambda x: x["clearance_mm"])):
        raise ValueError("Incomplete 3D clearance envelope")
    for combination in audit["stress_combinations"].values():
        peak = max(steps[name]["ems"]["peak_mpa"] for name in combination["steps"])
        if abs(peak - combination["peak_mpa"]) > .001 or (peak > combination["limit_mpa"] and combination["ok"]):
            raise ValueError("Independent RST stress combination mismatch")
    lc5 = steps["LC5"]["points"]
    for k, locations in (("mid", ("midspan",)), ("cant", ("left_cantilever_tip", "right_cantilever_tip"))):
        measured = max(abs(lc5[name]["uy_mm"]) for name in locations)
        stiffness = audit["static_stiffness"]
        if (abs(measured - stiffness[k + "_mm"]) > .001
                or measured > stiffness[k + "_limit_mm"] and stiffness["ok"]):
            raise ValueError("Independent RST stiffness mismatch")
    nodes = sorted(x["node"] for x in steps["LC2"]["supports"])
    reactions = [{x["node"]: x["reactions"][1] for x in step["supports"]} for step in steps.values()]
    if len(set(nodes)) != 4 or any(sorted(r) != nodes for r in reactions):
        raise ValueError("Incomplete support reactions")
    return dict(
        apdl_verified=source["ok"] is True and source["returncode"] == 0,
        rst_independent_audit=rotation["ok"] is True and not rotation["failures"],
        ansys_errors=source["ansys_errors"], ansys_warnings=source["ansys_warnings"], ansys_steps=len(steps),
        max_force_error_n=rotation["max_force_error_n"], max_moment_error_nmm=rotation["max_moment_error_nmm"],
        global_uymin_mm=m["lc2_global_uymin_mm"], beam_uymin_mm=m["lc2_beam_uymin_mm"],
        stress_combinations=audit["stress_combinations"], lc5_static_stiffness=audit["static_stiffness"],
        support_reactions_positive=[min(r[n] for r in reactions) for n in nodes],
        clearance_3d_mm=rotation["clearance_3d"]["minimum"]["clearance_mm"])


def prepare(case_id: str, design: dict, analysis: dict) -> dict:
    content, normalized, settings, tsv = _inputs(design, dict(analysis))
    return dict(case_id=case_id, design=normalized, analysis=analysis,
                design_sha256=hashlib.sha256(content).hexdigest(), settings=settings,
                cad_extremes_sha256=sha256(tsv), ood=clean_route(normalized, analysis))


def audit_case(plan: dict, *, submit=False, reread=False) -> dict:
    """No cached pass. Bind a registered macro, its input files and a rotational RST audit."""
    folder = RUNS_ROOT / STUDY / plan["case_id"]
    if (folder.parent != RUNS_ROOT / STUDY or not str(folder).isascii()
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,80}", plan["case_id"])
            or folder.resolve().parent != RUNS_ROOT / STUDY):
        raise ValueError("Expected a single ASCII case folder")
    fresh = submit and not folder.exists()
    if fresh:
        archive_status()
        print("MAPDL", plan["case_id"], plan["ood"]["status"], flush=True, file=sys.stderr)
        # register_case holds solver_execution_lock(ap.DEFAULT_RUNS) for the entire solve and archive.
        folder = register_case(plan["design"], STUDY, folder.name, runs_root=RUNS_ROOT,
                               dry_run=False, research_concept=False, **plan["analysis"])
    reg = verify_registration(folder)
    receipt = reg["archive_receipt"]
    if (reg["status"] != "ARCHIVED" or reg["convention_version"] != "0A-3A"
            or receipt["pending"] or receipt["case_pending"]
            or receipt["case_unconfirmed"] or receipt["case_archived"] != 1 or receipt["errors"]
            or reg["design_sha256"] != plan["design_sha256"]
            or reg["cad_extremes_sha256"] != plan["cad_extremes_sha256"]
            or read_json(folder / "analysis.json") != plan["settings"]):
        raise ValueError(f"Stale design, load, CAD support or receipt for {folder.name}")
    from dynamic_case_registry import _params, ap
    generated, meta = ap.render_apdl_macro(_params(plan["design"], plan["settings"], folder))
    expected = generated.replace("\n", os.linesep).encode("ascii")
    if (hashlib.sha256(expected).hexdigest() != reg["macro_sha256"] or meta["step_map"] != reg["step_map"]
            or meta["p16_roof"]["tsv_sha256"] != plan["cad_extremes_sha256"]):
        raise ValueError("Re-rendered macro is not the registered design")
    macro = (folder / "case.mac").read_text(encoding="ascii")
    if not all(f"SECDATA,{zone}_H,{zone}_B,{zone}_T" in macro for zone in ("UPPER", "LOWER")):
        raise ValueError("Rectangular section ordering")
    saved = folder / "wave3b_rotational_audit.json"
    if fresh or reread or submit and not saved.is_file():
        with solver_execution_lock(RUNS_ROOT, read_only=not submit):
            rotation = rotational_rst_audit(folder, plan["design"])
        if saved.is_file():
            if record_hash(read_json(saved)) != record_hash(json.loads(json.dumps(rotation, allow_nan=False))):
                raise ValueError(f"Independent RST reread differs for {folder.name}")
        elif submit:
            with saved.open("x", encoding="utf8") as f:
                json.dump(rotation, f, ensure_ascii=False, indent=2, allow_nan=False)
        else:
            raise ValueError(f"Missing sealed rotation audit for {folder.name}")
    else:
        rotation = read_json(saved)
    values = mechanics(folder, rotation)
    from fea_post_audit import contour_records
    envelope = rotation["clearance_3d"]
    outline = dict(plan["design"]["bridge"], outline=plan["design"].get("outline"))
    if (envelope["contours"] != contour_records(outline, envelope["walkway_top_y_mm"])
            or envelope["required_mm"] != outline["min_clearance_mm"] or envelope["engineering_release"]
            or envelope["whole_vehicle_verified"]):
        raise ValueError("Wrong bridge contour or clearance standard")
    gate = final_acceptance_gate(cad_mapped=False, **values,
                                 min_clearance_mm=plan["design"]["bridge"]["min_clearance_mm"])
    minimum = rotation["clearance_3d"]["minimum"]
    if (not gate["rst_independent_audit"] or gate["ansys_errors"] or gate["ansys_warnings"]
            or gate["ansys_steps"] != 11 or gate["max_force_error_n"] > .01
            or gate["max_moment_error_nmm"] > 2 or not gate["global_beam_within_5mm"]):
        raise ValueError(f"Failed static audit for {folder.name}")
    if fresh:
        archive_status()
        print("AUDIT", folder.name, minimum["step"], minimum["clearance_mm"], gate["status"],
              flush=True, file=sys.stderr)
    return dict(case_id=folder.name, folder=str(folder), section=plan["design"]["chord_mm"],
                material=plan["design"]["material"], n1=plan["design"]["n1"], n2=plan["design"]["n2"],
                design_hash=design_hash(plan["design"]), registration_sha256=sha256(folder/"registration.json"),
                design_sha256=reg["design_sha256"], analysis_sha256=reg["analysis_sha256"],
                macro_sha256=reg["macro_sha256"], cad_extremes_sha256=reg["cad_extremes_sha256"],
                rst_sha256=reg["files_sha256"]["case.rst"], rotational_audit_sha256=sha256(saved),
                archive_receipt=receipt, gate=gate, metrics=values, ood=plan["ood"],
                rst_recheck=dict(max_ems_error_mpa=rotation["max_ems_error_mpa"],
                                 max_u_error_mm=max(step["max_u_error_mm"] for step in rotation["steps"].values()),
                                 lc2_global_uymin_mm=rotation["steps"]["LC2"]["points"]["global_worst"]["uy_mm"],
                                 lc5_fixed_mm={k: rotation["steps"]["LC5"]["points"][k]["uy_mm"]
                                               for k in ("midspan", "left_cantilever_tip", "right_cantilever_tip")},
                                 step_ems_mpa={k: v["ems"]["peak_mpa"] for k, v in rotation["steps"].items()},
                                 step_clearance_mm={k: v["minimum"]["clearance_mm"] for k, v in envelope["by_step"].items()},
                                 support_rfy_n={k: [x["reactions"][1] for x in sorted(v["supports"], key=lambda r:r["node"])]
                                                for k,v in rotation["steps"].items()}),
                step_map=reg["step_map"], minimum=minimum,
                lc9=rotation["clearance_3d"]["by_step"]["LC9"]["minimum"],
                macro_reproduced=True, apdl_ascii=True, native_cad_parameter_witness=reg.get("cad_parameter_witness"),
                project=dict(rail_gauge_mm=plan["design"]["bridge"]["rail_gauge_mm"],
                             min_clearance_mm=plan["design"]["bridge"]["min_clearance_mm"],
                             rated_load_kn=plan["design"]["bridge"]["rated_load_kn"],
                             wind_q_pa=plan["design"]["bridge"]["wind_q_pa"], **plan["settings"]))


def repair_plans(source: dict, key: str) -> list[dict]:
    case = source["cases"][key]
    bridge = dict(bridge_from_source(source["loads"]), wind_q_pa=case["params"]["wind_q_pa"])
    settings = candidate_analysis(case)
    if sha256(Path(settings["p16_extremes_tsv"])) != source["loads"]["cad"]["tsv_sha256"]:
        raise ValueError("1C support survey hash mismatch")
    plans = [prepare(f"sealed_{key}_{b}x{h}x{t}", candidate_design(bridge, b, h, t), settings)
             for b, h, t in CANDIDATES]
    # Preserve OOD slots. Among trusted candidates prefer the least changed geometry, then lowest mass.
    trusted = sorted((p for p in plans if p["ood"]["allow_surrogate_sort"]),
                     key=lambda p: (sum(abs(c - b) for c, b in zip(p["design"]["chord_mm"], (70, 70, 5))),
                                    p["ood"]["ranking_mass_kg"]))
    ordered = iter(trusted)
    return [next(ordered) if p["ood"]["allow_surrogate_sort"] else p for p in plans]


def run_repairs(*, submit=False, reread=False) -> dict:
    source = load_inputs()
    repairs = {}
    for key in ("c2", "c3"):
        plans = repair_plans(source, key)
        ledger = BudgetLedger(decision_budget=3, evaluation_budget=3, revision_budget=2)
        repairs[key] = bounded_repair(plans, ledger, LOCKS,
                                      lambda p: audit_case(p, submit=submit, reread=reread))
    return repairs


def control_plans(key: str, q: float, cx: float) -> list[dict]:
    source = load_inputs()
    bridge = dict(bridge_from_source(source["loads"]), wind_q_pa=q)
    analysis = dict(candidate_analysis(source["cases"]["c3"]), lc7_footprint_mm=200., wind_cx=cx)
    return [prepare(f"{key}_{b}x{h}x{t}", candidate_design(bridge, b, h, t), analysis)
            for b, h, t in ((70, 70, 5), (80, 85, 5))]


def run_controls(*, submit=False, reread=False) -> dict:
    """Separate 200 mm comparisons. Keep the c3 JTT split; never relabel c3 as 125 Pa."""
    results = {}
    for key, q, cx in (("c3_200", 150., 1.70), ("c3_200_matched", 125., 1.30)):
        plans = control_plans(key, q, cx)
        results[key] = bounded_repair(plans, BudgetLedger(2, 2, 1), LOCKS,
                                      lambda p: audit_case(p, submit=submit, reread=reread))
    return results


def _sealed_native(ir: dict, snapshot: dict, *, original=False) -> Path:
    """Authenticate the saved native IR against the 2E digest, files and opened-copy capture."""
    copies = read_json(ROOT / "docs/wave2_2e_asymmetric_topology_angle.json")["solidworks"]["copies"]
    tag, = [name for name, row in copies.items() if row.get("ir_sha256") == ir["ir_sha256"]]
    folder = CAD_ROOT / tag
    ev = folder / "placement_evidence"
    capture = ir["evidence"]
    if (read_json(ev / "capture.json") != capture or capture["source"] != "oem_native"
            or not capture["revision"].startswith("26.") or not capture["read_only"]
            or sha256(folder / "design.json") != capture["design_sha256"]
            or read_json(folder / "design.json") != snapshot
            or sha256(ev / "reopened_scan.json") != capture["scan_sha256"]
            or sha256(ev / SUPPORT) != read_json(ev / "mass_one/cad_mass.json")["extremes_sha256"]
            or capture["assembly_sha256"] not in capture["files"].values()):
        raise ValueError("Unbound SW 2018 saved readback or support measurement")
    for name, digest in capture["files"].items():
        file = folder / name
        if not file.resolve().is_relative_to(folder.resolve()) or sha256(file) != digest:
            raise ValueError("Native assembly component changed")
    if not original:
        edit = read_json(ev / "intervention.json")
        if not edit["closed"] or edit["pid"] == capture["pid"] or edit["pre_design_sha256"] != capture["design_sha256"]:
            raise ValueError("No closed-copy reopen")
    return ev


def verify_revision(snapshot, candidate, before, after, baseline_case, revised_case, *,
                    execute_solver, ledger):
    """Bind a revision to the exact saved inputs. Caller verdicts never enter this path."""
    if not baseline_case:
        baseline_case = f"{STUDY}/review_base45"
    if not re.fullmatch(r"(?:wave2_2e_20261219|wave3_3b_20261220)/[a-zA-Z0-9_-]{1,81}", baseline_case):
        raise RevisionInputError("Unregistered baseline study")
    base = RUNS_ROOT / baseline_case
    if not (base / "design.json").is_file() or read_json(base / "design.json") != snapshot:
        raise RevisionInputError("Snapshot does not match baseline")
    old = verify_registration(base)
    if old["status"] != "ARCHIVED" or old["archive_receipt"]["case_pending"]:
        raise ValueError("Baseline receipt not confirmed")
    source = base / SUPPORT
    if after is not None:
        old_ev = _sealed_native(before, snapshot, original=True)
        ev = _sealed_native(after, snapshot)
        if (sha256(old_ev / SUPPORT) != old["cad_extremes_sha256"]
                or read_json(ev / "measurement_basis.json") != candidate
                or read_json(ev / "remapped_design.json") != candidate):
            raise ValueError("Native edit and requested design differ")
        source = ev / SUPPORT
    elif any(candidate.get(k) != snapshot.get(k) for k in ("n1", "n2", "fixed_span", "arm_delta_mm",
                                                            "arm_angle_deg", "outline", "portal7_offset_mm")):
        raise ValueError("Layout change requires a new measured support table")
    settings = dict(read_json(base / "analysis.json"), p16_extremes_tsv=str(source),
                    convention_version="0A-3A", equilibrium_moment_tol_nmm=2.,
                    keypoint_decimals=9, linear_solver="pcg4")
    if not revised_case:
        revised_case = "revision_" + record_hash([baseline_case, candidate, sha256(source)])[:20]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,80}", revised_case):
        raise ValueError("Unsafe case id")
    plan = prepare(revised_case, candidate, settings)
    if plan["design"] != candidate or plan["design_sha256"] == old["design_sha256"]:
        raise ValueError("Stale revision")
    folder = RUNS_ROOT / STUDY / revised_case
    fresh = execute_solver and not folder.exists()
    if not fresh:
        # Reject an inapplicable receipt before reading even a single RST field.
        registered = read_json(folder / "registration.json")
        if (registered["design_sha256"] != plan["design_sha256"]
                or registered["cad_extremes_sha256"] != plan["cad_extremes_sha256"]
                or read_json(folder / "analysis.json") != plan["settings"]):
            raise ValueError("Revised case is not bound to mapped geometry, supports and loads")
    # First exclude stale revised cases. Then verify the baseline from its own binary, never a caller verdict.
    with solver_execution_lock(RUNS_ROOT, read_only=not execute_solver):
        rotation = rotational_rst_audit(base, snapshot)
    if base.parent.name == STUDY and record_hash(read_json(base / "wave3b_rotational_audit.json")) != record_hash(
            json.loads(json.dumps(rotation, allow_nan=False))):
        raise ValueError("Independent baseline RST reread changed")
    previous = final_acceptance_gate(cad_mapped=False, **mechanics(base, rotation),
                                     min_clearance_mm=snapshot["bridge"]["min_clearance_mm"])
    if not previous["mechanics_pass"]:
        raise RevisionInputError("Baseline did not meet static gates")
    if not ledger.spend("evaluation"):
        raise ValueError("No evaluation budget")
    row = audit_case(plan, submit=execute_solver, reread=True)
    if row["rst_sha256"] == old["files_sha256"]["case.rst"] or row["macro_sha256"] == old["macro_sha256"]:
        raise ValueError("An unchanged macro or RST cannot accept a revision")
    proof = None
    if after is not None:
        proof = MappedEvidence(after["ir_sha256"], row["design_sha256"], row["macro_sha256"],
                               row["rst_sha256"], row["cad_extremes_sha256"], row["rotational_audit_sha256"])
    final = _final_acceptance_gate(cad_mapped=proof is not None, binding=proof, require_cad=after is not None,
                                 min_clearance_mm=candidate["bridge"]["min_clearance_mm"], **row["metrics"])
    native = None if after is None else dict(
        source=after["evidence"]["source"], revision=after["evidence"]["revision"], read_only=after["evidence"]["read_only"],
        before_ir_sha256=before["ir_sha256"], after_ir_sha256=after["ir_sha256"],
        assembly_sha256=after["evidence"]["assembly_sha256"], scan_sha256=after["evidence"]["scan_sha256"],
        instances=len(after["instances"]), verified_files=len(after["evidence"]["files"]),
        cad_total_kg=after["mass_kg"]["cad_total_kg"], cad_suspended_kg=after["mass_kg"]["suspended_net_kg"])
    return dict(baseline_case=baseline_case, baseline_registration_sha256=sha256(base / "registration.json"),
                native_readback=native,
                baseline_rst_sha256=old["files_sha256"]["case.rst"], baseline_design_sha256=old["design_sha256"],
                baseline_gate=previous, case_id=revised_case, new_solver_runs=int(fresh), analysis=row,
                final_gate=final, independent_audit=True)


def saved_request(tag="Wall6") -> dict:
    return dict(design_snapshot=read_json(CAD_ROOT / "Base45/design.json"), user_instruction="",
                before_ir=str(CAD_ROOT / "Base45/placement_evidence/structure_ir.json"),
                after_ir=str(CAD_ROOT / tag / "placement_evidence/structure_ir.json"),
                hard_locks=dict(LOCKS), revision_budget=1, decision_budget=1, evaluation_budget=1,
                require_cad=True, baseline_case=f"{STUDY}/review_base45", revised_case="review_wall6")


def review_baseline(*, submit=False, reread=False):
    from sw_interactive_readback import load_saved_ir
    request = saved_request()
    snapshot = request["design_snapshot"]
    ev = _sealed_native(load_saved_ir(request["before_ir"]), snapshot, original=True)
    previous = RUNS_ROOT / "wave2_2e_20261219" / "standard_45"
    legacy = read_json(previous / "registration.json")
    if (sha256(previous / "registration.json") != (previous / "registration.sha256").read_text(encoding="ascii").strip()
            or legacy["design_sha256"] != sha256(ev.parent / "design.json")
            or legacy["cad_extremes_sha256"] != sha256(ev / SUPPORT)
            or legacy["files_sha256"]["analysis.json"] != sha256(previous / "analysis.json")):
        raise ValueError("The saved Base45 inputs differ from the historical registration")
    # The 2E registration predates mandatory equilibrium and convention fields. Re-solve it under 3A.
    settings = dict(read_json(previous / "analysis.json"), p16_extremes_tsv=str(ev / SUPPORT),
                    convention_version="0A-3A", equilibrium_moment_tol_nmm=2.)
    plan = prepare("review_base45", snapshot, settings)
    result = bounded_repair([plan], BudgetLedger(1, 1, 0), LOCKS,
                            lambda p: audit_case(p, submit=submit, reread=reread))
    if result["status"] != "APDL_CONCEPT_VERIFIED_PENDING_CAD":
        raise ValueError("Base45 static baseline is not verified")
    return result["attempts"][0]


def run_native(*, submit=False) -> dict:
    review_baseline(submit=submit)
    return review_revise(**saved_request(), execute_solver=submit)


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--offline", action="store_true")
    group.add_argument("--run", action="store_true")
    group.add_argument("--review", action="store_true")
    group.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    if args.controls:
        controls = run_controls(submit=True)
        print({k: v["status"] for k, v in controls.items()})
        return int(any(v["status"] != "APDL_CONCEPT_VERIFIED_PENDING_CAD" for v in controls.values()))
    if args.review:
        result = run_native(submit=True)
        print(json.dumps({k: result.get(k) for k in ("status", "reason", "case_id", "final_gate")}, ensure_ascii=False))
        return int(result["status"] != "CAD_READBACK_MAPPED_ANSYS_VERIFIED")
    if args.run:
        repairs = run_repairs(submit=True)
        controls = run_controls(submit=True)
        statuses = {k: v["status"] for k, v in {**repairs, **controls}.items()}
        print(json.dumps(statuses))
        return int(any(v != "APDL_CONCEPT_VERIFIED_PENDING_CAD" for v in statuses.values()))
    source = load_inputs()
    for key in ("c2", "c3"):
        print(key, source["comparison"][key]["rotated_mm"],
              [(p["case_id"], p["ood"]["status"]) for p in repair_plans(source, key)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
