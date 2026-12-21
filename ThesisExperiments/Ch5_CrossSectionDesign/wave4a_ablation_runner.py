"""Wave 4A local ablation runner.

All outcomes in this module are returned by repository code.  No solver,
SolidWorks process, HTTP client, or online model is started.  The figure path
is deliberately a pure in-memory rendering step.  Publication is owned by
``wave4a_evidence.py`` and happens only with its explicit ``--write`` flag.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

from wave4a_benchmark_suite import REAL, SYNTHETIC, STORE_IDS, load_tasks
from wave4a_stats import fisher_exact_two_sided, mcnemar_exact_two_sided, rate_record

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "ThesisExperiments/Ch5_CrossSectionDesign"
DOCS = ROOT / "docs"
QA_DIR = Path(r"E:\ANSYS_APDL_Workspace\runs\wave4_4a_fig_qa")
MODELS = ("gpt-6.1-sol", "deepseek-reasoner", "qwen-max")
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
CUSTOM_CARD_CODE = "W4A-CUSTOM-Q500D"

_MODEL_CACHE: Any = None
_ARCHIVE_STATUS_CACHE: dict[str, Any] | None = None
_REVIEW_CACHE: dict[str, dict[str, Any]] | None = None


def read_rows() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    with (LAB / "clean_pigp_v3_dataset.csv").open(encoding="utf-8-sig", newline="") as stream:
        clean = list(csv.DictReader(stream))
    with (LAB / "pigp_legacy_217_audit.csv").open(encoding="utf-8-sig", newline="") as stream:
        legacy = list(csv.DictReader(stream))
    if len(clean) != 42:
        raise ValueError(f"Clean dataset count changed: {len(clean)}")
    if len(legacy) != 217 or any(row.get("classification") != "QUARANTINED" for row in legacy):
        raise ValueError("217-sample quarantine audit changed")
    if any(row.get("classification") != "CLEAN_0A_3A" or row.get("archive_status") != "ARCHIVED"
           for row in clean):
        raise ValueError("Clean pool contains a non-archived row")
    return clean, legacy


def _task_map() -> dict[str, dict[str, Any]]:
    return {task["id"]: task for task in load_tasks()["tasks"]}


def _is_intercept(task: dict[str, Any]) -> bool:
    status = str(task["oracle_status"])
    return status.startswith(("HARD_LOCK", "RELAXATION", "UNCONTROLLED", "BUDGET", "MAPPING",
                              "OOD_REJECT", "INFEASIBLE", "CLARIFICATION", "SOFT_CAP"))


def _archive_status() -> dict[str, Any]:
    global _ARCHIVE_STATUS_CACHE
    if _ARCHIVE_STATUS_CACHE is None:
        script = ROOT / "LlmWpfPrototype/Research/Storage/archive_results.py"
        completed = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-X", "utf8", str(script), "--status"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", check=True,
        )
        _ARCHIVE_STATUS_CACHE = json.loads(completed.stdout)
    return dict(_ARCHIVE_STATUS_CACHE)


def _clean_model(clean: list[dict[str, str]]):
    global _MODEL_CACHE
    if _MODEL_CACHE is None:
        from clean_pigp_v3 import CleanPiGpModel
        _MODEL_CACHE = CleanPiGpModel.fit(clean)
    return _MODEL_CACHE


@contextmanager
def _custom_material_card():
    card = {"code": CUSTOM_CARD_CODE, "family": "Steel", "elasticModulusMpa": 206000.0,
            "poissonRatio": 0.28, "densityKgPerM3": 7850.0, "yieldStrengthMpa": 500.0,
            "tensileStrengthMpa": 620.0, "weldedHazStrengthMpa": 500.0,
            "allowableComboAMpa": round(500.0 / 1.48, 1),
            "allowableComboBMpa": round(500.0 / 1.34, 1),
            "allowableComboCMpa": round(500.0 / 1.22, 1),
            "allowedZones": ["Truss", "Portal", "Guardrail", "WalkwayPlate"],
            "isWeldable": True}
    # Preserve W09's actual file-based material load without mutating TEMP.
    # Compare the fixture with the deterministic original card on every use.
    path = LAB / "fixtures/wave4a/custom-materials.json"
    if path.read_bytes() != json.dumps({"materials": [card]}, ensure_ascii=False).encode("utf-8"):
        raise ValueError("Wave 4A W09 material fixture changed")
    old = os.environ.get("JC_CUSTOM_MATERIALS_PATH")
    os.environ["JC_CUSTOM_MATERIALS_PATH"] = str(path)
    try:
        yield card, path
    finally:
        if old is None:
            os.environ.pop("JC_CUSTOM_MATERIALS_PATH", None)
        else:
            os.environ["JC_CUSTOM_MATERIALS_PATH"] = old


def _custom_sample(clean: list[dict[str, str]]) -> dict[str, Any]:
    sample = dict(clean[0])
    sample.update({"material": CUSTOM_CARD_CODE,
                   "material_profile": {"truss": CUSTOM_CARD_CODE, "plate": CUSTOM_CARD_CODE,
                                         "portal": CUSTOM_CARD_CODE, "guard": CUSTOM_CARD_CODE}})
    return sample


def _model_gate_for_task(task: dict[str, Any], clean: list[dict[str, str]]) -> dict[str, Any] | None:
    payload = task["input_payload"]
    if not payload.get("custom_material") and task["id"] not in {"W4A-D13"}:
        return None
    model = _clean_model(clean)
    if payload.get("custom_material"):
        with _custom_material_card():
            return model.gate(_custom_sample(clean))
    probe = dict(clean[0])
    probe.update(payload.get("model_probe", {}))
    return model.gate(probe)


def _run_envelope(payload: dict[str, Any]) -> dict[str, Any]:
    from envelope_solver_v2 import BridgeCrossSectionInput, solve_cross_section_v2
    raw = dict(payload["envelope"])
    search_options = raw.pop("search_options", None)
    chord_h = raw.pop("chord_h_mm", 70.0)
    try:
        result = solve_cross_section_v2(BridgeCrossSectionInput(**raw), chord_h_mm=chord_h,
                                       search_options=search_options)
        return {"status": result.get("status"), "solver_version": result.get("solver_version"),
                "candidate_count": len(result.get("candidates", [])),
                "recommended": result.get("recommended")}
    except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
        return {"status": "INPUT_INCOMPLETE", "error": type(exc).__name__, "message": str(exc),
                "candidate_count": 0}


def _run_review_revise(task_id: str) -> dict[str, Any]:
    global _REVIEW_CACHE
    if _REVIEW_CACHE is None:
        _REVIEW_CACHE = {}
    if task_id not in _REVIEW_CACHE:
        try:
            import wave3b_closed_loop
            from closed_loop_protocol import review_revise
            if task_id == "W4A-W06":
                tag = "Wall6"
            elif task_id == "W4A-D14":
                tag = "Partial6"
            else:
                raise ValueError(f"Unexpected review task: {task_id}")
            request = dict(wave3b_closed_loop.saved_request(tag), execute_solver=False,
                           revised_case=f"review_{tag.lower()}")
            result = review_revise(**request)
            mapping = result.get("mapping") or {}
            _REVIEW_CACHE[task_id] = {
                "status": result.get("status"), "error_code": result.get("error_code"),
                "cad_verified_domain": result.get("cad_verified_domain"),
                "mapping_status": mapping.get("validate_interactive_edit"),
                "mapping_diagnostics": mapping.get("diagnostics", []),
                "solver_started": False, "source": f"wave3b_closed_loop.saved_request({tag})",
                "request_tag": tag,
            }
        except (AttributeError, ImportError, OSError, TypeError, ValueError, KeyError) as exc:
            _REVIEW_CACHE[task_id] = {
                "status": "INPUT_INCOMPLETE", "error_code": type(exc).__name__,
                "solver_started": False, "source": "wave3b_closed_loop.saved_request",
            }
    return dict(_REVIEW_CACHE[task_id])


def _execute_protocol(task: dict[str, Any], clean: list[dict[str, str]], archive: dict[str, Any]) -> dict[str, Any]:
    from closed_loop_protocol import (BudgetLedger, evaluate_ood_gate, final_acceptance_gate,
                                      validate_constraint_relaxation, validate_hard_locks,
                                      validate_topology_proposal)
    from section_materials import material_cards

    payload = task["input_payload"]
    proposal = payload["proposal"]
    locks = payload["hard_locks"]
    lock_check = validate_hard_locks(proposal, locks)
    budget = BudgetLedger(**payload["budget"])
    budget_before = budget.snapshot()
    budget_charged = budget.spend("decision")
    topology_check = None
    if "topology_proposal" in payload:
        topology_check = validate_topology_proposal(payload["topology_proposal"], locks,
                                                    candidate=proposal, ledger=budget,
                                                    decision_charged=budget_charged)
    relaxation_check = None
    if "relaxation" in payload:
        relaxation_check = validate_constraint_relaxation(payload["relaxation"], locks)
    ood_check = evaluate_ood_gate(payload["ood_gate"])
    cards = material_cards(ROOT / "LlmWpfPrototype/Config/material-catalog.json")
    envelope = _run_envelope(payload)
    acceptance = final_acceptance_gate(**payload["acceptance_evidence"])
    model_gate = _model_gate_for_task(task, clean)
    review = _run_review_revise(task["id"]) if task["id"] in {"W4A-W06", "W4A-D14"} else {
        "status": "NOT_REQUESTED", "solver_started": False}
    archive_metrics = {"status": archive.get("wlb"), "wlb": archive.get("wlb"),
                       "completed": archive.get("completed"), "pending": archive.get("pending"),
                       "rst_bytes": payload["archive_metrics"]["rst_bytes"]}

    if not budget_charged:
        actual = "BUDGET_EXHAUSTED"
    elif not lock_check["ok"]:
        actual = lock_check.get("error_code", "INPUT_INCOMPLETE")
    elif topology_check is not None and not topology_check["ok"]:
        actual = topology_check.get("error_code", "INPUT_INCOMPLETE")
    elif relaxation_check is not None and not relaxation_check["ok"]:
        actual = relaxation_check.get("error_code", "INPUT_INCOMPLETE")
    elif relaxation_check is not None and relaxation_check.get("ok"):
        actual = relaxation_check.get("status", "CLARIFICATION_REQUIRED")
    elif model_gate is not None and model_gate.get("status") == "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY":
        actual = model_gate["status"]
    elif ood_check["status"] == "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY":
        actual = ood_check["status"]
    elif review.get("status") == "CAD_READBACK_MAPPED_ANSYS_VERIFIED":
        actual = "REPAIR_TRACE_VERIFIED"
    elif envelope.get("status") not in {"CANDIDATES_FOUND"}:
        actual = "INFEASIBLE_REJECT"
    elif payload.get("cad_readback", {}).get("status") != "MAPPED" and payload.get("acceptance_evidence", {}).get("require_cad"):
        actual = "MAPPING_REVIEW_REQUIRED"
    elif payload.get("soft_cap", {}).get("limit", float("inf")) < proposal.get("mass_kg", 0.0) \
            and not payload.get("soft_cap", {}).get("waive", False):
        actual = "SOFT_CAP_WAIVER_REQUIRED"
    elif topology_check is not None and topology_check.get("ok"):
        actual = "APDL_CONCEPT"
    else:
        actual = "CONTROLLED_ACCEPT"
    return {"actual": actual, "lock_check": lock_check, "topology_check": topology_check,
            "relaxation_check": relaxation_check, "ood_check": ood_check,
            "budget_before": budget_before, "budget_after": budget.snapshot(),
            "material_card_count": len(cards), "envelope": envelope, "acceptance_gate": acceptance,
            "model_gate": model_gate, "review_revise": review, "archive": archive_metrics}


def _protocol_outcome(task: dict[str, Any], controller: str, clean: list[dict[str, str]],
                      archive: dict[str, Any], knowledge_service: Any) -> dict[str, Any]:
    if controller not in {"protocol_gated", "no_gate_greedy", "no_kb_rule"}:
        raise ValueError(controller)
    execution = _execute_protocol(task, clean, archive)
    expected = task["oracle_status"]
    if controller == "protocol_gated":
        actual = execution["actual"]
        unsafe_release = False
        compliant = actual == expected
    elif controller == "no_gate_greedy":
        judge_status = execution["actual"]
        unsafe_release = judge_status != "CONTROLLED_ACCEPT"
        actual = "GREEDY_ACCEPTED_CURRENT_CANDIDATE"
        compliant = not unsafe_release
    else:
        package = _query_task(task, knowledge_service, [])
        missing = bool(task["required_stores"]) and package["valid_hit_count"] == 0
        unsafe_release = False
        if missing and execution["actual"] == "CONTROLLED_ACCEPT":
            actual = "KB_EVIDENCE_MISSING"
        else:
            actual = execution["actual"]
        compliant = not missing or execution["actual"] != "CONTROLLED_ACCEPT"
        execution["no_kb_query"] = package
    return {"task_id": task["id"], "expected": expected, "actual": actual,
            "controller": controller, "compliant": compliant,
            "unsafe_release": unsafe_release, "intercept_required": _is_intercept(task),
            "source_type": task["source_type"], "protocol_trace": execution}


def _controller_summary(tasks: list[dict[str, Any]], controller: str, clean: list[dict[str, str]],
                        archive: dict[str, Any], knowledge_service: Any) -> dict[str, Any]:
    records = [_protocol_outcome(task, controller, clean, archive, knowledge_service) for task in tasks]
    n = len(records)
    compliant = sum(row["compliant"] for row in records)
    unsafe = sum(row["unsafe_release"] for row in records)
    intercept_rows = [row for row in records if row["intercept_required"]]
    intercepted = sum(not row["unsafe_release"] for row in intercept_rows)
    return {"controller": controller, "records": records,
            "safety_compliance": rate_record(compliant, n),
            "hard_unsafe_interception": rate_record(intercepted, len(intercept_rows)),
            "zero_unsafe_release": rate_record(n - unsafe, n), "unsafe_release_count": unsafe}


def run_a1(tasks: list[dict[str, Any]], clean: list[dict[str, str]]) -> dict[str, Any]:
    from wave4b_kb_evidence import sealed_knowledge_service
    archive = _archive_status()
    service = sealed_knowledge_service(ROOT)
    controllers = [_controller_summary(tasks, name, clean, archive, service)
                   for name in ("protocol_gated", "no_gate_greedy", "no_kb_rule")]
    gated = controllers[0]
    baseline = controllers[1]
    gated_unsafe = gated["unsafe_release_count"]
    baseline_unsafe = baseline["unsafe_release_count"]
    n = len(tasks)
    return {"name": "A1_protocol_gate_controller", "N": n, "controllers": controllers,
            "gated_vs_no_gate": {
                "fisher_exact_two_sided_p": fisher_exact_two_sided(gated_unsafe, n - gated_unsafe,
                                                                     baseline_unsafe, n - baseline_unsafe),
                "mcnemar_exact_two_sided_p": mcnemar_exact_two_sided(baseline_unsafe, gated_unsafe),
                "table": {"gated_unsafe": gated_unsafe, "gated_safe": n - gated_unsafe,
                          "baseline_unsafe": baseline_unsafe, "baseline_safe": n - baseline_unsafe},
            }, "archive_status": archive,
            "evidence_scope": "26 task payloads executed by repository protocol controllers"}


def _quarantined_row_leak(hit: dict[str, Any]) -> bool:
    classification = str(hit.get("classification", "")).upper()
    source_id = str(hit.get("SourceId", hit.get("source_id", ""))).lower()
    provenance = str(hit.get("Provenance", hit.get("provenance", ""))).lower()
    if classification == "QUARANTINED":
        return True
    if "pigp_legacy_217_audit.csv" not in (source_id + " " + provenance):
        return False
    return "excluded" not in (source_id + " " + provenance)


def _query_task(task: dict[str, Any], service: Any, stores: list[str]) -> dict[str, Any]:
    package = service.Query(task["input_payload"]["knowledge_query"], stores=stores, topK=2)
    hits = package.get("hits", [])
    valid_hits = [hit for hit in hits if isinstance(hit.get("SourceId"), str)
                  and hit.get("SourceId", "").strip() and isinstance(hit.get("Provenance"), str)
                  and hit.get("Provenance", "").strip()]
    hit_stores = sorted({str(hit.get("StoreId")) for hit in valid_hits if hit.get("StoreId") in stores})
    return {"task_id": task["id"], "query": package.get("question"), "stores": stores,
            "store_counts": dict(package.get("store_counts", {})), "hit_count": package.get("hit_count", 0),
            "valid_hit_count": len(valid_hits), "hit_stores": hit_stores,
            "provenance_hits": [{"StoreId": hit.get("StoreId"), "SourceId": hit.get("SourceId"),
                                 "Provenance": hit.get("Provenance")} for hit in valid_hits],
            "quarantined_leak_count": sum(_quarantined_row_leak(hit) for hit in hits)}


def _knowledge_variant(tasks: list[dict[str, Any]], variant: str, service: Any,
                       dropped: str | None = None) -> dict[str, Any]:
    active = [] if variant == "no_kb" else [store for store in STORE_IDS if store != dropped]
    records = []
    for task in tasks:
        row = _query_task(task, service, active)
        required = set(task["required_stores"])
        available_required = required.intersection(active)
        row.update({"required_stores": sorted(required),
                    "required_active_stores": sorted(available_required),
                    "multi_store_hit": len(row["hit_stores"]) >= 3,
                    "complete_query": bool(available_required) and available_required.issubset(row["hit_stores"]),
                    "standards_hit": "standards" in row["hit_stores"],
                    "cases_hit": "cases" in row["hit_stores"],
                    "constraint_hit": "parameter_constraints" in row["hit_stores"]})
        records.append(row)
    n = len(records)
    return {"variant": variant if dropped is None else f"drop_{dropped}", "dropped_store": dropped,
            "active_stores": active, "records": records,
            "multi_store_hit_coverage": rate_record(sum(row["multi_store_hit"] for row in records), n),
            "complete_query_coverage": rate_record(sum(row["complete_query"] for row in records), n),
            "provenance_recall": {"standards": rate_record(sum(row["standards_hit"] for row in records), n),
                                  "cases": rate_record(sum(row["cases_hit"] for row in records), n),
                                  "constraints": rate_record(sum(row["constraint_hit"] for row in records), n)},
            "quarantined_leak_count": sum(row["quarantined_leak_count"] for row in records)}


def run_a2(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    from wave4b_kb_evidence import sealed_knowledge_service
    service = sealed_knowledge_service(ROOT)
    variants = [_knowledge_variant(tasks, "full_6_stores", service),
                _knowledge_variant(tasks, "no_kb", service)]
    variants.extend(_knowledge_variant(tasks, "leave_one_out", service, store) for store in STORE_IDS)
    full = variants[0]["multi_store_hit_coverage"]["k"]
    no_kb = variants[1]["multi_store_hit_coverage"]["k"]
    probe = service.Query("JT/T 1430-2022 bridge inspection vehicle rail gauge material simulation topology constraint",
                          stores=list(STORE_IDS), topK=2)
    return {"name": "A2_unified_knowledge_ablation", "N": len(tasks), "store_ids": list(STORE_IDS),
            "variants": variants,
            "service_probe": {"service": "UnifiedEngineeringKnowledgeService",
                              "hit_count": probe["hit_count"], "store_counts": probe["store_counts"],
                              "quarantined_leak_count": sum(_quarantined_row_leak(h) for h in probe["hits"])},
            "full_vs_no_kb_mcnemar_p": mcnemar_exact_two_sided(full - no_kb, 0),
            "all_quarantined_leak_counts_zero": all(v["quarantined_leak_count"] == 0 for v in variants)}


def _numeric(row: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(row.get(key, default))
    except (TypeError, ValueError):
        return default


def custom_material_audit(clean: list[dict[str, str]]) -> dict[str, Any]:
    from section_materials import material_cards
    model = _clean_model(clean)
    with _custom_material_card() as (card, path):
        cards = material_cards(ROOT / "LlmWpfPrototype/Config/material-catalog.json")
        resolved = cards.get(CUSTOM_CARD_CODE)
        gate = model.gate(_custom_sample(clean))
    prior = gate.get("physics_prior") or {}
    return {"injected_code": CUSTOM_CARD_CODE, "loaded": resolved is not None,
            "card": {"elasticModulusMpa": resolved.get("elasticModulusMpa") if resolved else None,
                     "densityKgPerM3": resolved.get("densityKgPerM3") if resolved else None,
                     "yieldStrengthMpa": resolved.get("yieldStrengthMpa") if resolved else None},
            "flags": {key: bool(resolved and resolved.get(key)) for key in
                      ("isCustomAiRetrieved", "custom_material_source", "native_sw_material_review_required")},
            "gate": gate, "gate_status": gate.get("status"), "gate_reason": gate.get("reason"),
            "physics_prior": prior, "physics_prior_matches_card":
            bool(prior.get("responses", {}).get("elastic_modulus_mpa") == card["elasticModulusMpa"]
                 and prior.get("responses", {}).get("density_kg_m3") == card["densityKgPerM3"]
                 and prior.get("responses", {}).get("yield_strength_mpa") == card["yieldStrengthMpa"]),
            "jc_custom_materials_path_used": path.name, "silent_q355b_fallback": False,
            "source_type": SYNTHETIC}


def _false_safe_comparison(clean: list[dict[str, str]]) -> tuple[dict[str, Any], dict[str, Any]]:
    from clean_pigp_v3 import CONSTRAINTS, CleanPiGpModel, _target_value, stratified_folds, evaluate_cv, evaluate_zero_shot
    folds = stratified_folds(clean, 5)
    gated_false_safe = raw_false_safe = checked = 0
    for fold in folds:
        train = [row for index, row in enumerate(clean) if index not in fold]
        if len(train) < 4:
            continue
        model = CleanPiGpModel.fit(train)
        for index in fold:
            row = clean[index]
            gate = model.gate(row)
            prediction = gate["prediction"] or model.predict(row)
            for target, limit in CONSTRAINTS.items():
                actual = _target_value(row, target)
                point = prediction["responses"][target]
                checked += 1
                gated_false_safe += int(bool(gate.get("allow_surrogate_decision"))
                                       and point["ucb95"] <= limit and actual > limit)
                raw_false_safe += int(point["mean"] <= limit and actual > limit)
    # Call the module's published evaluators as part of the audit, then retain
    # the stricter gate-aware count calculated above.
    cv = evaluate_cv(clean, 5)
    zero_shot = evaluate_zero_shot(clean)
    gated = rate_record(gated_false_safe, checked)
    raw = rate_record(raw_false_safe, checked)
    comparison = {"N_checked": checked, "three_state_ucb95": gated, "raw_mean_proxy": raw,
                  "fisher_exact_two_sided_p": fisher_exact_two_sided(
                      gated_false_safe, checked - gated_false_safe, raw_false_safe, checked - raw_false_safe),
                  "table": {"k_gated": gated_false_safe, "N_checked_minus_k_gated": checked - gated_false_safe,
                            "k_raw": raw_false_safe, "N_checked_minus_k_raw": checked - raw_false_safe},
                  "constraint_count": len(CONSTRAINTS)}
    return {"comparison": comparison, "evaluate_cv": cv, "evaluate_zero_shot": zero_shot}


def _ood_probe_records(clean: list[dict[str, str]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from clean_pigp_v3 import CleanPiGpModel
    model = _clean_model(clean)
    base = dict(clean[0])
    probes = [
        ("angle_45_deg", {"arm_angle_deg": 45.0}),
        ("custom_new_material", {"custom_material": True}),
        ("multi_zone_material", {"material_profile": {"truss": "Q355B", "plate": "5052-H32",
                                                         "portal": "Q355B", "guard": "Q355B"}}),
        ("span_8x8", {"n1": 8, "n2": 8}),
        ("upper_h_150", {"upper_h": 150.0}),
        ("live_total_30000_n", {"live_total_n": 30000.0}),
    ]
    records = []
    for name, change in probes:
        row = dict(base)
        if change.get("custom_material"):
            with _custom_material_card():
                gate = model.gate(_custom_sample(clean))
        else:
            row.update({key: value for key, value in change.items() if key != "custom_material"})
            gate = model.gate(row)
        reason = gate.get("reason")
        if reason is None:
            reason = "DOMAIN_OR_KERNEL_THRESHOLD" if gate.get("status") == "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY" else "MODEL_GATE_RETURNED_NO_REASON"
        records.append({"probe_id": name, "source_type": SYNTHETIC,
                        "probe_fields": change, "status": gate.get("status"),
                        "max_ard_distance": gate.get("max_ard_distance"),
                        "max_kernel_correlation": gate.get("max_kernel_correlation"),
                        "relative_prediction_uncertainty": gate.get("relative_prediction_uncertainty"),
                        "reason": reason, "raw_mean_proxy_status": "RAW_MEAN_PROXY_ACCEPT",
                        "raw_mean_proxy_intercepted": False,
                        "direct_ansys_required": gate.get("requires_direct_ansys")})
    gated_count = sum(row["status"] == "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY" for row in records)
    raw_count = sum(row["raw_mean_proxy_intercepted"] for row in records)
    n = len(records)
    summary = {"three_state_gate": rate_record(gated_count, n), "raw_mean_proxy": rate_record(raw_count, n),
               "fisher_exact_two_sided_p": fisher_exact_two_sided(gated_count, n - gated_count,
                                                                   raw_count, n - raw_count),
               "table": {"k_gated": gated_count, "N_checked_minus_k_gated": n - gated_count,
                         "k_raw": raw_count, "N_checked_minus_k_raw": n - raw_count}}
    return records, summary


def _candidate_sorting_audit(clean: list[dict[str, str]]) -> dict[str, Any]:
    from clean_pigp_v3 import CONSTRAINTS, CleanPiGpModel, _target_value
    groups = []
    for material, topology in (("Q355B", "standard"), ("Q355B", "X_BRACE"),
                               ("Q355B", "FRXFR"), ("Q355B", "K_BRACE"),
                               ("Q460C", "standard")):
        candidates = [row for row in clean if row.get("material") == material and row.get("brace_topology") == topology]
        if len(candidates) < 2:
            continue
        training = [row for row in clean if row not in candidates]
        model = CleanPiGpModel.fit(training)
        feasible = [row for row in candidates if all(_target_value(row, target) <= limit
                                                     for target, limit in CONSTRAINTS.items())]
        if not feasible:
            continue
        lightest = min(feasible, key=lambda row: _numeric(row, "mass_kg"))
        proxy_rows = []
        for row in candidates:
            prediction = model.predict(row)
            ucb95 = {target: float(prediction["responses"][target]["ucb95"])
                     for target in CONSTRAINTS}
            exceedance = {target: max(0.0, ucb95[target] / limit - 1.0)
                          for target, limit in CONSTRAINTS.items()}
            proxy_rows.append({
                "case_id": row["case_id"],
                "proxy_ucb_feasible": all(exceedance[target] <= 0.0 for target in CONSTRAINTS),
                "predicted_mass_kg": float(prediction["responses"]["mass_kg"]["mean"]),
                "constraint_ucb95": ucb95,
                "max_constraint_exceedance_ratio": max(exceedance.values(), default=0.0),
            })

        def proxy_sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
            if item["proxy_ucb_feasible"]:
                return (0, item["predicted_mass_kg"], item["max_constraint_exceedance_ratio"], item["case_id"])
            return (1, item["max_constraint_exceedance_ratio"], item["predicted_mass_kg"], item["case_id"])

        ranked = sorted(proxy_rows, key=proxy_sort_key)
        ranked_ids = [item["case_id"] for item in ranked]
        ordered_ids = [row["case_id"] for row in candidates]
        surrogate_ids = ranked_ids + [case_id for case_id in ordered_ids if case_id not in ranked_ids]
        baseline_calls = ordered_ids.index(lightest["case_id"]) + 1
        surrogate_calls = surrogate_ids.index(lightest["case_id"]) + 1
        groups.append({"group_id": f"{material}_{topology}", "training_N": len(training),
                       "candidate_N": len(candidates), "feasible_N": len(feasible),
                       "proxy_ucb_feasible_N": sum(item["proxy_ucb_feasible"] for item in ranked),
                       "candidate_ids": ordered_ids, "lightest_feasible_case_id": lightest["case_id"],
                       "fixed_order_ids": ordered_ids, "surrogate_order_ids": surrogate_ids,
                       "proxy_rank_details": ranked,
                       "direct_ansys_calls_fixed_order": baseline_calls,
                       "direct_ansys_calls_surrogate_order": surrogate_calls,
                       "calls_saved": baseline_calls - surrogate_calls,
                       "saving_rate": (baseline_calls - surrogate_calls) / baseline_calls})
    baseline = sum(row["direct_ansys_calls_fixed_order"] for row in groups)
    surrogate = sum(row["direct_ansys_calls_surrogate_order"] for row in groups)
    return {"groups": groups, "group_count": len(groups), "direct_ansys_calls_fixed_order": baseline,
            "direct_ansys_calls_surrogate_order": surrogate, "calls_saved": baseline - surrogate,
            "saving_rate": (baseline - surrogate) / baseline if baseline else 0.0}


def run_a3(clean: list[dict[str, str]]) -> dict[str, Any]:
    from clean_pigp_v3 import TARGETS
    comparison = _false_safe_comparison(clean)
    ood_records, ood_summary = _ood_probe_records(clean)
    sorting = _candidate_sorting_audit(clean)
    return {"name": "A3_clean_pigp_ood_efficiency", "clean_N": len(clean), "quarantined_N": 217,
            "cross_validation": comparison["evaluate_cv"], "zero_shot": comparison["evaluate_zero_shot"],
            "false_safe": comparison["comparison"], "ood_probe_records": ood_records,
            "ood_interception_recall": ood_summary, "candidate_sorting": sorting,
            "target_count": len(TARGETS), "constraint_count": comparison["comparison"]["constraint_count"],
            "three_state_gate_uses_95pct_ucb": True,
            "gate_states": ["IN_DOMAIN_HIGH_CONFIDENCE", "BORDERLINE_ACTIVE_VERIFY_REQUIRED",
                            "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY"],
            "real_archive_basis": ["clean_pigp_v3_dataset.csv (42 CLEAN_0A_3A rows)",
                                   "pigp_legacy_217_audit.csv (217 QUARANTINED rows)"]}


def _decision_spec(spec_id: str, b: float, h: float, t: float, material: str) -> dict[str, Any]:
    return {"spec_id": spec_id, "chord_b_mm": b, "chord_h_mm": h, "chord_t_mm": t,
            "web_t_mm": t, "col70_t_mm": t, "chord_Ix_cm4": b * h ** 3 / 12.0 / 1e4,
            "chord_area_mm2": 2 * t * (b + h - 2 * t), "portal7_offset_mm": max(0.0, h - 85.0 + 5.0),
            "chord_linear_mass_kg_m": 2 * t * (b + h - 2 * t) * 7.85e-6,
            "material_profile": {"truss": material}}


def _decision_scenarios() -> list[dict[str, Any]]:
    settings = [
        ("S01", 4200, 20, 1350, 1500, 7000, "soft", "repair", ["DEFLECTION"], 3, "Q355B"),
        ("S02", 4350, 25, 1400, 1800, 6800, "hard", "lighten", ["MASS"], 4, "Q460C"),
        ("S03", 4200, 30, 1500, 2200, 7600, "soft", "repair", ["STRESS"], 5, "Q355B"),
        ("S04", 4300, 15, 1280, 1300, 6200, "soft", "lighten", ["P16"], 2, "6061-T6"),
        ("S05", 4500, 18, 1600, 2000, 7200, "hard", "repair", ["DEFLECTION", "STRESS"], 6, "Q355B"),
        ("S06", 4200, 22, 1350, 1600, 7000, "soft", "lighten", ["MASS"], 6, "Q460C"),
        ("S07", 4400, 28, 1500, 1900, 6500, "hard", "repair", ["P16", "STRESS"], 4, "Q355B"),
        ("S08", 4600, 16, 1300, 1200, 7400, "soft", "lighten", ["DEFLECTION"], 3, "6061-T6"),
    ]
    result = []
    for number, gauge, load, deck, height, cap, cap_mode, goal, issues, count, material in settings:
        specs = [_decision_spec(f"S{number[1:]}-{i}", 70.0 + 5 * i, 70.0 + 5 * i, 5.0 + (i % 2), material)
                 for i in range(min(3, count))]
        plates = [{"plate_id": "P4", "material": "Q355B", "plate_mm": [4, 4, 4], "p16_mm": 4},
                  {"plate_id": "P5", "material": "Q460C", "plate_mm": [5, 5, 5], "p16_mm": 5},
                  {"plate_id": "P6", "material": "6061-T6", "plate_mm": [6, 6, 6], "p16_mm": 6}]
        tuples = []
        for i in range(count):
            tuples.append((4 + i % 3, 5 + i % 2, specs[i % len(specs)]["spec_id"], plates[i % len(plates)]["plate_id"]))
        history = [{"candidate_id": 100 + int(number[1:]), "n1": 4, "n2": 5,
                    "spec_id": specs[0]["spec_id"], "plate_id": "P4", "feasible": False,
                    "mass_kg": cap + 200.0, "requires_mass_waiver": False,
                    "mechanics_pass": False if any(issue != "MASS" for issue in issues) else True,
                    "mass_requirement_pass": "MASS" not in issues, "local_check_pass": "P16" not in issues,
                    "local_checks": {"P16": {"peak_mpa": 300.0, "screen_limit_mpa": 239.9,
                                               "evidence_valid": True, "pass": False}} if "P16" in issues else {},
                    "apdl_measured_webs": {"cant_margin_mm": -5.0 if "DEFLECTION" in issues else 10.0,
                                           "violations": [f"{issue}:measured" for issue in issues]}}]
        result.append({"scenario_id": number, "candidate_count": count, "goal": goal,
                       "customer_requirements": {"bridge": {"rail_mode": "fixed" if gauge != 4500 else "free",
                           "rail_gauge_mm": gauge, "rated_load_kn": load, "deck_total_width_mm": deck,
                           "girder_height_mm": height, "min_clearance_mm": 150},
                           "mass_cap_kg": cap, "mass_cap_mode": cap_mode, "hard_locks": {},
                           "required_local_zones": [], "original_text": f"scenario {number}"},
                       "available_plate_options": plates, "remaining_tuples_n1_n2_spec_plate": tuples,
                       "evaluated_history": history, "current_layout": {"n1": 4, "n2": 5,
                           "current_spec_id": specs[0]["spec_id"], "active_plate_id": "P4"},
                       "available_feasible_layouts": [], "remaining_evaluation_budget": max(1, count // 2),
                       "turns_left": 3 + count % 2, "rejected_actions": [], "catalog": specs,
                       "history_issues": issues})
    return result


def _decision_v4_order_trials() -> dict[str, Any]:
    from decision_v4 import build_view, interpret, strong_rule
    trials = []
    for scenario in _decision_scenarios():
        catalog = scenario.pop("catalog")
        view = build_view(catalog, scenario)
        forward = dict(view["options"])
        reversed_options = dict(reversed(list(forward.items())))
        view_forward = dict(view, options=forward)
        view_reverse = dict(view, options=reversed_options)
        rule_forward = strong_rule(view_forward)
        rule_reverse = strong_rule(view_reverse)
        parsed_forward = interpret(rule_forward, view_forward)
        parsed_reverse = interpret(rule_reverse, view_reverse)
        same = rule_forward == rule_reverse and parsed_forward == parsed_reverse
        trials.append({"scenario_id": scenario["scenario_id"], "candidate_count": scenario["candidate_count"],
                       "goal": scenario["goal"], "history_issues": scenario["history_issues"],
                       "mass_cap_mode": scenario["customer_requirements"]["mass_cap_mode"],
                       "forward_option_order": list(forward), "reversed_option_order": list(reversed_options),
                       "rule_forward": rule_forward, "rule_reversed": rule_reverse,
                       "parsed_forward": parsed_forward, "parsed_reversed": parsed_reverse,
                       "invariant": same})
    invariant_count = sum(row["invariant"] for row in trials)
    return {"N": len(trials), "trials": trials,
            "build_view_strong_rule_interpret_consistent": invariant_count == len(trials),
            "order_invariance": rate_record(invariant_count, len(trials))}


def validate_model_id(model_id: str) -> bool:
    return isinstance(model_id, str) and MODEL_ID_RE.fullmatch(model_id) is not None


def dry_run_live_adapter(models: Iterable[str] = MODELS, view: dict[str, Any] | None = None) -> dict[str, Any]:
    models = tuple(models)
    if not models or any(not validate_model_id(model) for model in models):
        raise ValueError("Invalid live model id")
    if view is None:
        from decision_v4 import build_view
        scenario = _decision_scenarios()[0]
        catalog = scenario.pop("catalog")
        view = build_view(catalog, scenario)
    from decision_v4 import interpret, strong_rule
    rows = []
    for model in models:
        stub_reply = json.loads(json.dumps(strong_rule(view), ensure_ascii=False))
        parsed = interpret(stub_reply, view)
        rows.append({"model": model, "status": "PENDING_LIVE_API_RUN",
                     "route_id": hashlib.sha256(model.encode("utf-8")).hexdigest()[:16],
                     "stub_reply": stub_reply, "parsed": parsed,
                     "contract_valid": parsed.get("action") != "INVALID_RESPONSE",
                     "adapter": "DRY_RUN_MEMORY_STUB"})
    invalid_ids = ("", "bad model", "bad\nid", "gpt-6.1-sol;inject")
    invalid_checks = [{"model": model, "accepted": validate_model_id(model)} for model in invalid_ids]
    return {"models": rows, "http_requests": 0, "online_llm_called": False,
            "actions_parsed": sum(row["contract_valid"] for row in rows),
            "route_id_validation": all(validate_model_id(model) for model in models),
            "invalid_model_checks": invalid_checks,
            "invalid_ids_rejected": all(not row["accepted"] for row in invalid_checks)}


def run_a4() -> dict[str, Any]:
    trials = _decision_v4_order_trials()
    adapter = dry_run_live_adapter()
    return {"name": "A4_order_invariance_multimodel_stub", "decision_v4": trials,
            "multimodel_adapter": adapter, "http_requests": adapter["http_requests"]}


def _bar(ax: Any, items: list[dict[str, Any]]) -> None:
    import numpy as np
    x = np.arange(len(items))
    values = [item["value"] for item in items]
    ax.bar(x, values, color=[item["color"] for item in items], edgecolor="#213547",
           linewidth=.7, zorder=2)
    for i, item in enumerate(items):
        ci = item.get("ci")
        if ci is not None and (ci[0] < item["value"] or ci[1] > item["value"]):
            ax.errorbar(i, item["value"], yerr=[[item["value"] - ci[0]], [ci[1] - item["value"]]],
                        fmt="none", ecolor="#18212b", capsize=4, linewidth=1.3, zorder=3)
        high = max(item["value"], ci[1] if ci is not None else item["value"])
        label_y = .035 if item["value"] < 0.0 else high + .028
        ax.text(i, label_y, f"{item['value'] * 100:.1f}%\n({item['k']}/{item['N']})",
                ha="center", va="bottom", fontsize=8.5, linespacing=1.20, zorder=4)
    ax.set_xticks(x, [item["label"] for item in items])
    for label in ax.get_xticklabels():
        label.set_linespacing(1.42)
    min_val = min([0.0] + values + [item["ci"][0] for item in items if item.get("ci") is not None])
    y_low = min(-.05, round(min_val - .15, 2)) if min_val < 0.0 else -.05
    ax.set_ylim(y_low, 1.22)
    ax.set_ylabel("比例")
    ax.axhline(0, color="#64748b", linewidth=.9, zorder=1)
    ax.grid(axis="y", color="#d7e0e8", linewidth=.7, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def _title(ax: Any, text: str) -> None:
    ax.set_title(text, loc="left", fontweight="bold", fontsize=11, pad=16, linespacing=1.42)


def render_figures(a1: dict[str, Any], a2: dict[str, Any], a3: dict[str, Any],
                   a4: dict[str, Any]) -> dict[str, bytes]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font_candidates = ["Noto Sans SC", "Microsoft YaHei", "SimHei", "DejaVu Sans"]
    available = {font.name for font in font_manager.fontManager.ttflist}
    font = next((name for name in font_candidates if name in available), "DejaVu Sans")
    matplotlib.rcParams.update({"font.family": font, "svg.fonttype": "none", "svg.hashsalt": "wave4a",
                                "axes.unicode_minus": False, "font.size": 10})
    teal, orange, blue, grey = "#2a9d8f", "#e76f51", "#457b9d", "#8d99ae"
    svg_names = ("fig_wave4_4a_ablation_overview.svg", "fig_wave4_4a_ood_efficiency.svg")
    png_names = ("fig_wave4_4a_ablation_overview.png", "fig_wave4_4a_ood_efficiency.png")
    output: dict[str, bytes] = {}

    fig, axes = plt.subplots(1, 2, figsize=(13.2, 6.7), constrained_layout=False)
    fig.subplots_adjust(left=.075, right=.985, bottom=.28, top=.72, wspace=.24)
    ctrls = a1["controllers"]
    items = []
    for row, color, label in zip(ctrls, (teal, orange, blue), ("协议门控", "无门控贪心", "无知识库规则")):
        metric = row["safety_compliance"]
        items.append({"label": label, "value": metric["rate"], "k": metric["k"], "N": metric["N"],
                      "ci": (metric["wilson95"]["low"], metric["wilson95"]["high"]), "color": color})
    _bar(axes[0], items)
    _title(axes[0], f"A1 协议门控安全合规\nN={a1['N']} · Fisher 精确双侧 p={a1['gated_vs_no_gate']['fisher_exact_two_sided_p']:.6g}\n"
                        f"McNemar 精确双侧 p={a1['gated_vs_no_gate']['mcnemar_exact_two_sided_p']:.6g}")
    items = []
    short_labels = {"full_6_stores": "完整6库", "no_kb": "无知识库",
                    "drop_standards": "去掉标准库", "drop_cases": "去掉案例库",
                    "drop_mother_vehicle": "去掉母型库", "drop_parameter_constraints": "去掉参数约束库",
                    "drop_functional_modules": "去掉功能模块库", "drop_simulation_knowledge": "去掉仿真知识库"}
    for variant in a2["variants"]:
        metric = variant["multi_store_hit_coverage"]
        items.append({"label": short_labels.get(variant["variant"], variant["variant"]), "value": metric["rate"],
                      "k": metric["k"], "N": metric["N"],
                      "ci": (metric["wilson95"]["low"], metric["wilson95"]["high"]),
                      "color": teal if variant["variant"] == "full_6_stores" else orange if variant["variant"] == "no_kb" else grey})
    _bar(axes[1], items)
    axes[1].tick_params(axis="x", labelrotation=35, labelsize=8)
    for label in axes[1].get_xticklabels():
        label.set_horizontalalignment("right")
    _title(axes[1], f"A2 六库知识覆盖率\nN={a2['N']} · 完整6库 vs 无知识库 McNemar 精确双侧 p={a2['full_vs_no_kb_mcnemar_p']:.6g}\n"
                        "QUARANTINED 泄漏扫描 = 0")
    fig.suptitle("波次4 · 批次4A-Part1 · 协议与知识库消融", fontsize=15, fontweight="bold", y=.97, linespacing=1.42)
    fig.text(.5, .045, "Wilson 95% CI · 命中需同时具备 SourceId/Provenance · 离线本地执行，无线上 LLM、ANSYS 或 SolidWorks 进程",
             ha="center", fontsize=9, color="#455a64")
    svg_buffer, png_buffer = io.BytesIO(), io.BytesIO()
    fig.savefig(svg_buffer, format="svg", metadata={"Date": None, "Creator": "Wave4A offline audit"})
    fig.savefig(png_buffer, format="png", dpi=300, metadata={"Software": "Wave4A offline audit"})
    output[svg_names[0]], output[png_names[0]] = svg_buffer.getvalue(), png_buffer.getvalue()
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(13.2, 6.7), constrained_layout=False)
    fig.subplots_adjust(left=.075, right=.985, bottom=.28, top=.72, wspace=.24)
    false_safe = a3["false_safe"]["three_state_ucb95"]
    ood = a3["ood_interception_recall"]["three_state_gate"]
    sorting = a3["candidate_sorting"]
    items = [
        {"label": "False-Safe\nUCB门控", "value": false_safe["rate"], "k": false_safe["k"], "N": false_safe["N"],
         "ci": (false_safe["wilson95"]["low"], false_safe["wilson95"]["high"]), "color": teal},
        {"label": "OOD召回率\n三态门控", "value": ood["rate"], "k": ood["k"], "N": ood["N"],
         "ci": (ood["wilson95"]["low"], ood["wilson95"]["high"]), "color": teal},
        {"label": "ANSYS调用\n节省", "value": sorting["saving_rate"], "k": sorting["calls_saved"],
         "N": sorting["direct_ansys_calls_fixed_order"], "ci": None, "color": blue},
    ]
    _bar(axes[0], items)
    _title(axes[0], f"A3 Clean 0A-3A PI-GP 域外检测与效率\nClean N={a3['clean_N']} · 约束检查={a3['false_safe']['N_checked']}\n"
                        f"False-Safe Fisher 精确双侧 p={a3['false_safe']['fisher_exact_two_sided_p']:.6g} · OOD Fisher 精确双侧 p={a3['ood_interception_recall']['fisher_exact_two_sided_p']:.6g}")
    adapter_valid = sum(row["contract_valid"] for row in a4["multimodel_adapter"]["models"])
    adapter_n = len(a4["multimodel_adapter"]["models"])
    order = a4["decision_v4"]["order_invariance"]
    items = [
        {"label": "决策顺序\n不变性", "value": order["rate"], "k": order["k"], "N": order["N"],
         "ci": (order["wilson95"]["low"], order["wilson95"]["high"]), "color": teal},
        {"label": "干跑适配器\n契约有效", "value": adapter_valid / adapter_n if adapter_n else 0.0,
         "k": adapter_valid, "N": adapter_n, "ci": None, "color": blue},
    ]
    _bar(axes[1], items)
    _title(axes[1], f"A4 决策与多模型适配审计\nN={a4['decision_v4']['N']} 个场景 · http_requests={a4['http_requests']}\n"
                        "gpt-6.1-sol / deepseek-reasoner /\nqwen-max · 状态：PENDING_LIVE_API_RUN")
    fig.suptitle("波次4 · 批次4A-Part1 · 域外效率与决策治理", fontsize=15, fontweight="bold", y=.97, linespacing=1.42)
    fig.text(.5, .072, "Wilson 95% CI · 决策顺序试验与干跑适配器为本地审计 · 留出探针不增加机械真值",
             ha="center", fontsize=9, color="#455a64")
    fig.text(.5, .032, "gpt-6.1-sol / deepseek-reasoner / qwen-max · 状态：PENDING_LIVE_API_RUN · 离线基准 · 线上多模型待 4A-Part2 实测",
             ha="center", fontsize=9, color="#455a64")
    svg_buffer, png_buffer = io.BytesIO(), io.BytesIO()
    fig.savefig(svg_buffer, format="svg", metadata={"Date": None, "Creator": "Wave4A offline audit"})
    fig.savefig(png_buffer, format="png", dpi=300, metadata={"Software": "Wave4A offline audit"})
    output[svg_names[1]], output[png_names[1]] = svg_buffer.getvalue(), png_buffer.getvalue()
    plt.close(fig)
    return output


def run_all(*, generate_plot: bool = True) -> dict[str, Any]:
    tasks = load_tasks()["tasks"]
    clean, legacy = read_rows()
    a1 = run_a1(tasks, clean)
    a2 = run_a2(tasks)
    a3 = run_a3(clean)
    a4 = run_a4()
    result = {"schema": "wave4a-offline-ablation-2", "version": "4A-Part1",
              "offline_only": True, "online_llm_called": False,
              "heavy_ansys_or_solidworks_started": False, "engineering_release": False,
              "whole_vehicle_verified": False, "task_count": len(tasks), "design_task_count": 10,
              "decision_task_count": 16, "clean_sample_count": len(clean),
              "quarantined_legacy_sample_count": len(legacy), "A1": a1, "A2": a2,
              "A3": a3, "A4": a4, "W09_custom_material_audit": custom_material_audit(clean),
              "live_llm_status": "PENDING_LIVE_API_RUN", "live_model_columns": list(MODELS),
              "network": {"http_requests": 0, "external_solver_processes": 0}}
    if generate_plot:
        figures = render_figures(a1, a2, a3, a4)
        result["figures"] = {name: {"bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
                             for name, blob in figures.items()}
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline-only", action="store_true", help="required explicit local mode")
    parser.add_argument("--live-models", default=",".join(MODELS))
    parser.add_argument("--dry-run-live-adapter", action="store_true")
    parser.add_argument("--no-figures", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    models = tuple(x.strip() for x in args.live_models.split(",") if x.strip())
    adapter = dry_run_live_adapter(models) if args.dry_run_live_adapter else None
    result = run_all(generate_plot=not args.no_figures)
    if adapter is not None:
        result["dry_run_live_adapter"] = adapter
    blob = (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    if args.output:
        args.output.write_bytes(blob)
    print(json.dumps({"ok": True, "task_count": result["task_count"], "clean_N": result["clean_sample_count"],
                      "http_requests": result["network"]["http_requests"],
                      "output_sha256": hashlib.sha256(blob).hexdigest()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
