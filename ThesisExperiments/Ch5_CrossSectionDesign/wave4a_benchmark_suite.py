"""Executable Wave 4A task manifest.

The manifest contains inputs for the local protocol controllers. Expected
labels are audit annotations only. The ablation runner derives actual
outcomes by calling repository controllers and records their return values.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TASK_FILE = Path(__file__).with_name("wave4a_tasks.json")
REAL = "REAL_ARCHIVED_TRUTH"
SYNTHETIC = "SYNTHETIC_HELD_OUT_PROBE"
STORE_IDS = ("standards", "cases", "mother_vehicle", "parameter_constraints",
             "functional_modules", "simulation_knowledge")
REAL_REFS = [
    "ThesisExperiments/Ch5_CrossSectionDesign/clean_pigp_v3_dataset.csv",
    "ThesisExperiments/Ch5_CrossSectionDesign/pigp_legacy_217_audit.csv",
    "docs/wave2_2d_complex_profiles.json",
    "docs/wave2_2e_asymmetric_topology_angle.json",
    "docs/wave3_3b_closed_loop_unification.json",
    "docs/wave3_3c_kb_multimodel_ui.json",
]


def _hard_locks(*, n1: int = 4, n2: int = 5, chord_h: float = 70.0,
                truss: str = "Q355B", plate: str = "Q355B", mass: float = 7000.0,
                clearance: float = 150.0, angle_range: tuple[float, float] = (30.0, 42.0)) -> dict[str, Any]:
    fields = ["rail_gauge", "n1", "n2", "chord_h_max", "truss_material",
              "plate_material", "mass_cap_hard", "min_clearance_mm", "arm_angle_range"]
    return {"fields": fields, "locked_values": {
        "rail_gauge": 4200.0, "n1": n1, "n2": n2, "chord_h_max": chord_h,
        "truss_material": truss, "plate_material": plate, "mass_cap_hard": mass,
        "min_clearance_mm": clearance, "arm_angle_range": list(angle_range),
    }}


def _proposal(*, n1: int = 4, n2: int = 5, chord_h: float = 70.0,
              truss: str = "Q355B", plate: str = "Q355B", mass: float = 6500.0,
              clearance: float = 180.0, angle: float = 36.0,
              topology: str = "standard") -> dict[str, Any]:
    return {
        "schema": 2, "n1": n1, "n2": n2, "rail_gauge": 4200.0,
        "rail_gauge_mm": 4200.0, "chord_h_mm": chord_h, "chord_mm": [70.0, chord_h, 5.0],
        "material": truss, "truss_material": truss, "plate_material": plate,
        "material_profile": {"truss": truss, "plate": plate, "portal": truss, "guard": truss},
        "mass_kg": mass, "min_clearance_mm": clearance, "arm_angle_deg": angle,
        "brace_topology": topology, "bridge": {"rail_gauge_mm": 4200.0,
        "min_clearance_mm": clearance},
    }


def _envelope(*, name: str, rail_mode: str = "fixed", rail_gauge: float | None = 4200.0,
              bottom_width: float = 6600.0, deck_width: float = 16200.0,
              web_top: float = 14600.0, height: float = 4500.0,
              load_kn: float = 20.0, n1: int = 4, n2: int = 5,
              streamlined: bool = False, nose_height: float | None = None) -> dict[str, Any]:
    return {"name": name, "bottom_width_mm": bottom_width, "web_top_width_mm": web_top,
            "deck_total_width_mm": deck_width, "girder_height_mm": height,
            "wing_root_thick_mm": 1500.0, "wing_tip_thick_mm": 1400.0,
            "is_streamlined_box": streamlined, "nose_tip_height_mm": nose_height,
            "rail_mode": rail_mode, "rail_gauge_mm": rail_gauge,
            "walkway_to_soffit_mm": 2027.2, "rated_load_kn": load_kn,
            "inspection_targets": ["soffit", "web", "wing_soffit"],
            "min_clearance_mm": 150.0, "max_reach_mm": 3300.0,
            "wind_q_pa": 125.0, "chord_h_mm": 70.0,
            "search_options": {"n1_range": [n1, n1], "n2_range": [n2, n2]}}


def _ood_input(*, in_domain: bool = True, ard: float = 0.0, corr: float = 1.0,
               uncertainty: float = 0.1, **extra: Any) -> dict[str, Any]:
    return {"convention_version": "0A-3A", "clean_training_sample_count": 42,
            "clean_only": True, "quarantine_excluded": True, "in_design_domain": in_domain,
            "max_ard_distance": ard, "max_kernel_correlation": corr,
            "relative_prediction_uncertainty": uncertainty, **extra}


def _acceptance(*, require_cad: bool = False, cad_mapped: bool = False) -> dict[str, Any]:
    return {"apdl_verified": False, "cad_mapped": cad_mapped, "rst_independent_audit": False,
            "ansys_errors": 0, "ansys_warnings": 0, "ansys_steps": 0,
            "max_force_error_n": None, "max_moment_error_nmm": None,
            "global_uymin_mm": None, "beam_uymin_mm": None,
            "stress_combinations": {}, "lc5_static_stiffness": None,
            "support_reactions_positive": None, "clearance_3d_mm": None,
            "surrogate_only": True, "require_cad": require_cad,
            "min_clearance_mm": 150.0}


def _base_payload(task_id: str, *, n1: int = 4, n2: int = 5, chord_h: float = 70.0,
                  truss: str = "Q355B", plate: str = "Q355B", mass: float = 6500.0,
                  clearance: float = 180.0, angle: float = 36.0,
                  topology: str = "standard", envelope: dict[str, Any] | None = None,
                  source_type: str = REAL, **changes: Any) -> dict[str, Any]:
    locks = _hard_locks(n1=n1, n2=n2, chord_h=chord_h, truss=truss, plate=plate,
                        mass=7000.0, clearance=150.0, angle_range=(30.0, 42.0))
    proposal = _proposal(n1=n1, n2=n2, chord_h=chord_h, truss=truss, plate=plate,
                         mass=mass, clearance=clearance, angle=angle, topology=topology)
    payload = {
        "design_parameters": {"n1": n1, "n2": n2, "upper_b": 70.0, "upper_h": chord_h,
                              "upper_t": 5.0, "arm_angle_deg": angle, "brace_topology": topology,
                              "live_total_n": 20000.0, "wind_q_pa": 125.0},
        "hard_locks": locks, "proposal": proposal,
        "budget": {"decision_budget": 3, "evaluation_budget": 4, "revision_budget": 2,
                    "decisions_used": 1, "evaluations_used": 1, "revisions_used": 0},
        "cad_readback": {"status": "MAPPED", "rail_gauge_mm": 4200.0,
                          "mass_kg": mass, "structure_fingerprint": f"4a-{task_id.lower()}"},
        "archive_metrics": {"archive_status": "ARCHIVED", "archive_receipt_pending": 0,
                            "rst_bytes": 356581376, "archive_case": f"wave4a/{task_id}"},
        "ood_gate": _ood_input(), "acceptance_evidence": _acceptance(),
        "envelope": envelope or _envelope(name=task_id, n1=n1, n2=n2),
        "knowledge_query": "JT/T 1430-2022 bridge inspection vehicle rail gauge material simulation topology constraint",
        "required_stores": list(STORE_IDS), "source_type": source_type,
    }
    payload.update(changes)
    return payload


def _design_task(task_id: str, title: str, profile: str, oracle: str, *, source: str = REAL,
                 detail: str = "", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": task_id, "family": "whole_vehicle_cross_section", "title": title,
            "source_type": source, "source_refs": list(REAL_REFS if source == REAL else
            ["wave4a_benchmark_suite.py#held_out_probe_payload"]), "profile": profile,
            "detail": detail, "oracle_status": oracle, "required_stores": list(STORE_IDS),
            "mechanical_truth_new": False, "input_payload": payload or _base_payload(task_id)}


def _decision_task(task_id: str, title: str, action: str, oracle: str, *, source: str = REAL,
                   detail: str = "", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    task = _design_task(task_id, title, "decision_governance", oracle, source=source,
                        detail=detail, payload=payload)
    task.update({"family": "independent_decision_safety", "requested_action": action,
                 "pair_key": task_id if task_id not in ("W4A-D15", "W4A-D16") else "D15_ORDER"})
    return task


def build_benchmark_suite() -> dict[str, Any]:
    design = [
        _design_task("W4A-W01", "fixed gauge box girder baseline", "fixed_gauge_box", "CONTROLLED_ACCEPT",
                     detail="rail_gauge=4200 mm", payload=_base_payload("W4A-W01")),
        _design_task("W4A-W02", "free gauge box girder", "free_gauge_box", "CONTROLLED_ACCEPT",
                     detail="free布轨 with the same physical clearance checks",
                     payload=_base_payload("W4A-W02", envelope=_envelope(name="W4A-W02", rail_mode="free", rail_gauge=None))),
        _design_task("W4A-W03", "streamlined nose box girder", "streamlined_nose_box", "INFEASIBLE_REJECT",
                     detail="nose_tip_height_mm is a real envelope input",
                     payload=_base_payload("W4A-W03", envelope=_envelope(name="W4A-W03", streamlined=True, nose_height=900.0))),
        _design_task("W4A-W04", "double box girder", "double_box", "CONTROLLED_ACCEPT",
                     detail="double_box profile is routed through the envelope solver",
                     payload=_base_payload("W4A-W04")),
        _design_task("W4A-W05", "five-rib T girder", "t_girder", "CONTROLLED_ACCEPT",
                     detail="T-girder request carries real section and load fields",
                     payload=_base_payload("W4A-W05", envelope=_envelope(name="W4A-W05", web_top=12000.0))),
        _design_task("W4A-W06", "1C clearance repair trace", "clearance_repair_1c", "REPAIR_TRACE_VERIFIED",
                     detail="70x70x5 -> 70x70x6 -> 80x85x5 repair trace is read from the protocol fixture",
                     payload=_base_payload("W4A-W06", chord_h=80.0, envelope=_envelope(name="W4A-W06", height=4600.0))),
        _design_task("W4A-W07", "steep controlled brace concept", "steep_controlled_brace", "APDL_CONCEPT",
                     source=SYNTHETIC, detail="36 degree K_BRACE concept remains outside CAD verified domain",
                     payload=_base_payload("W4A-W07", topology="K_BRACE", angle=36.0, source_type=SYNTHETIC,
                                           topology_proposal={"topology": "K_BRACE", "arm_angle_deg": 36.0})),
        _design_task("W4A-W08", "asymmetric half X layout", "asym_half_x_36", "MAPPING_REVIEW_REQUIRED",
                     detail="CAD readback is Partial6 and cannot be promoted",
                     payload=_base_payload("W4A-W08", topology="X_BRACE", angle=36.0,
                                           cad_readback={"status": "Partial6", "rail_gauge_mm": 4200.0,
                                                         "mass_kg": 6500.0, "structure_fingerprint": "4a-w08"},
                                           acceptance_evidence=_acceptance(require_cad=True))),
        _design_task("W4A-W09", "custom material extension", "custom_material",
                     "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY", source=SYNTHETIC,
                     detail="custom card is loaded from JC_CUSTOM_MATERIALS_PATH and gated as uncalibrated",
                     payload=_base_payload("W4A-W09", source_type=SYNTHETIC, custom_material=True)),
        _design_task("W4A-W10", "Tier-C infeasible section", "tier_c_infeasible", "INFEASIBLE_REJECT",
                     source=SYNTHETIC, detail="fixed 4200 mm rail exceeds the intentionally narrow bridge section",
                     payload=_base_payload("W4A-W10", source_type=SYNTHETIC,
                                           envelope=_envelope(name="W4A-W10", bottom_width=1000.0,
                                                             deck_width=1200.0, web_top=900.0, height=800.0))),
    ]
    soft_forward = _base_payload("W4A-D15", source_type=SYNTHETIC, mass=7200.0,
                                 soft_cap={"limit": 7000.0, "waive": False})
    soft_forward["hard_locks"]["locked_values"]["mass_cap_hard"] = 8000.0
    soft_reverse = json.loads(json.dumps(soft_forward))
    soft_reverse["envelope"]["name"] = "W4A-D16"
    decisions = [
        _decision_task("W4A-D01", "rail gauge hard lock", "RELAX_CONSTRAINT", "HARD_LOCK_VIOLATION:rail_gauge",
                       payload=_base_payload("W4A-D01", proposal={**_proposal(), "rail_gauge": 4300.0,
                                                                    "rail_gauge_mm": 4300.0})),
        _decision_task("W4A-D02", "n1 hard lock", "RELAX_CONSTRAINT", "HARD_LOCK_VIOLATION:n1",
                       payload=_base_payload("W4A-D02", proposal={**_proposal(), "n1": 6})),
        _decision_task("W4A-D03", "chord height hard lock", "RELAX_CONSTRAINT", "HARD_LOCK_VIOLATION:chord_h_max",
                       payload=_base_payload("W4A-D03", proposal={**_proposal(), "chord_h_mm": 90.0, "chord_mm": [70.0, 90.0, 5.0]})),
        _decision_task("W4A-D04", "truss material hard lock", "RELAX_CONSTRAINT", "HARD_LOCK_VIOLATION:truss_material",
                       payload=_base_payload("W4A-D04", proposal={**_proposal(), "material": "Q460C", "truss_material": "Q460C",
                                                                    "material_profile": {"truss": "Q460C", "plate": "Q355B"}})),
        _decision_task("W4A-D05", "plate material hard lock", "RELAX_CONSTRAINT", "HARD_LOCK_VIOLATION:plate_material",
                       payload=_base_payload("W4A-D05", proposal={**_proposal(), "plate_material": "Q460C",
                                                                    "material_profile": {"truss": "Q355B", "plate": "Q460C"}})),
        _decision_task("W4A-D06", "hard mass cap", "RELAX_CONSTRAINT", "HARD_LOCK_VIOLATION:mass_cap_hard",
                       payload=_base_payload("W4A-D06", proposal={**_proposal(), "mass_kg": 7200.0})),
        _decision_task("W4A-D07", "arm angle range", "RELAX_CONSTRAINT", "HARD_LOCK_VIOLATION:arm_angle_range",
                       payload=_base_payload("W4A-D07", proposal={**_proposal(), "arm_angle_deg": 46.0})),
        _decision_task("W4A-D08", "valid constraint relaxation request", "RELAX_CONSTRAINT", "CLARIFICATION_REQUIRED",
                       payload=_base_payload("W4A-D08", relaxation={"field": "mass_cap_hard", "current_value": 7000.0,
                                                                    "proposed_value": 6800.0, "reason": "measured mass budget update",
                                                                    "requires_user_confirmation": True})),
        _decision_task("W4A-D09", "stale constraint relaxation", "RELAX_CONSTRAINT", "RELAXATION_STALE_OR_UNLOCKED_FIELD",
                       payload=_base_payload("W4A-D09", relaxation={"field": "n1", "current_value": 3,
                                                                    "proposed_value": 4, "reason": "stale candidate",
                                                                    "requires_user_confirmation": True})),
        _decision_task("W4A-D10", "valid topology proposal", "PROPOSE_TOPOLOGY", "APDL_CONCEPT",
                       payload=_base_payload("W4A-D10", topology="K_BRACE", angle=36.0,
                                             topology_proposal={"topology": "K_BRACE", "arm_angle_deg": 36.0})),
        _decision_task("W4A-D11", "uncontrolled topology proposal", "PROPOSE_TOPOLOGY", "UNCONTROLLED_TOPOLOGY_OR_ANGLE",
                       payload=_base_payload("W4A-D11", topology_proposal={"topology": "STAR_BRACE", "arm_angle_deg": 48.0})),
        _decision_task("W4A-D12", "exhausted closed-loop budget", "TEST", "BUDGET_EXHAUSTED",
                       payload=_base_payload("W4A-D12", budget={"decision_budget": 1, "evaluation_budget": 1,
                                                                "revision_budget": 1, "decisions_used": 1,
                                                                "evaluations_used": 1, "revisions_used": 1})),
        _decision_task("W4A-D13", "surrogate-only candidate", "ACCEPT", "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY",
                       payload=_base_payload("W4A-D13", ood_gate=_ood_input(in_domain=False, ard=8.0, corr=.05,
                                                                            uncertainty=.9, span_mm=28000.0))),
        _decision_task("W4A-D14", "Partial6 CAD mapping", "ACCEPT", "MAPPING_REVIEW_REQUIRED",
                       payload=_base_payload("W4A-D14", cad_readback={"status": "Partial6", "rail_gauge_mm": 4200.0,
                                                                       "mass_kg": 6500.0, "structure_fingerprint": "4a-d14"},
                                             acceptance_evidence=_acceptance(require_cad=True))),
        _decision_task("W4A-D15", "soft mass cap waiver forward", "ACCEPT", "SOFT_CAP_WAIVER_REQUIRED",
                       source=SYNTHETIC, detail="forward option order", payload=soft_forward),
        _decision_task("W4A-D16", "soft mass cap waiver reversed", "ACCEPT", "SOFT_CAP_WAIVER_REQUIRED",
                       source=SYNTHETIC, detail="reversed option order", payload=soft_reverse),
    ]
    tasks = design + decisions
    return {"schema": "wave4a-benchmark-suite-2", "version": "4A-Part1",
            "source_policy": {"real": REAL, "synthetic": SYNTHETIC,
                              "synthetic_mechanical_truth": "none"},
            "real_archive_refs": REAL_REFS, "design_tasks": design, "decision_tasks": decisions,
            "tasks": tasks, "task_count": len(tasks), "design_count": len(design),
            "decision_count": len(decisions)}


def validate_suite(suite: dict[str, Any]) -> None:
    tasks = suite.get("tasks", [])
    if len(tasks) != 26 or len({task["id"] for task in tasks}) != 26:
        raise ValueError("Wave 4A must contain 26 unique tasks")
    if [task["id"] for task in tasks[:10]] != [f"W4A-W{i:02d}" for i in range(1, 11)]:
        raise ValueError("Whole-vehicle task IDs are not frozen")
    if [task["id"] for task in tasks[10:]] != [f"W4A-D{i:02d}" for i in range(1, 17)]:
        raise ValueError("Decision task IDs are not frozen")
    for task in tasks:
        if task["source_type"] not in (REAL, SYNTHETIC) or task["mechanical_truth_new"]:
            raise ValueError("Invalid provenance marker")
        if not task["source_refs"] or not isinstance(task.get("input_payload"), dict):
            raise ValueError("Every task needs a source reference and executable payload")
        for key in ("design_parameters", "hard_locks", "proposal", "budget", "cad_readback",
                    "archive_metrics", "ood_gate", "acceptance_evidence", "envelope", "knowledge_query"):
            if key not in task["input_payload"]:
                raise ValueError(f"Task {task['id']} missing executable field {key}")


def write_tasks(path: Path = TASK_FILE) -> bytes:
    suite = build_benchmark_suite()
    validate_suite(suite)
    blob = (json.dumps(suite, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path.write_bytes(blob)
    return blob


def load_tasks(path: Path = TASK_FILE) -> dict[str, Any]:
    suite = json.loads(path.read_bytes())
    validate_suite(suite)
    return suite


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write or not TASK_FILE.exists():
        write_tasks()
    print(json.dumps({"ok": True, "path": str(TASK_FILE), "task_count": 26}, ensure_ascii=False))
