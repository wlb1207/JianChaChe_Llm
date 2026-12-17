"""Explicit parser endpoints and answer-independent recorded repair verdicts."""
import math
import re

NUMERIC_FIELDS = ("bottom_width_mm", "web_top_width_mm", "deck_total_width_mm",
                  "girder_height_mm", "rail_gauge_mm", "walkway_to_soffit_mm",
                  "rated_load_kn", "nose_tip_height_mm", "soft_mass_cap_kg")
SEMANTIC_FIELDS = ("rail_mode", "is_streamlined_box", "inspection_targets", "hard_locks", "soft_mass_waivable")
SCORING_VERSION = "2.1.0-posthoc-replay"


def _numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def compare_fields(actual, expected):
    differences = []
    for field in NUMERIC_FIELDS + SEMANTIC_FIELDS:
        got, exp = actual.get(field), expected.get(field)
        equal = field in actual
        if field in NUMERIC_FIELDS:
            tolerance = .001 if field == "rated_load_kn" else 1.0
            equal &= ((got is None and exp is None) or (_numeric(got) and _numeric(exp) and abs(got-exp) <= tolerance))
        elif field in ("inspection_targets", "hard_locks"):
            equal &= isinstance(got, list) and all(isinstance(v, str) for v in got) and set(got) == set(exp or [])
        elif field in ("is_streamlined_box", "soft_mass_waivable"):
            equal &= type(got) is bool and got is exp
        else:
            equal &= got == exp
        if not equal:
            differences.append({"field": field, "expected": exp, "actual": got, "present": field in actual})
    return {"all_fields_match": not differences,
            "operational_fields_match": not any(d["field"] != "hard_locks" for d in differences),
            "field_differences": differences,
            "invented_numeric_fields": [d["field"] for d in differences if d["field"] in NUMERIC_FIELDS and d["expected"] is None and d["actual"] is not None]}


def score_parser(raw, normalized_audit, reference, geometry_signature, reference_signature):
    raw_score = compare_fields(raw, reference)
    normalized_score = compare_fields(normalized_audit["requirement"], reference)
    geometry_match = geometry_signature == reference_signature
    return {"raw_fields": raw_score, "normalized_fields": normalized_score,
            "geometry_signature_match": geometry_match,
            "geometry_signature": geometry_signature, "reference_geometry_signature": reference_signature,
            "strict_parser_geometry_acceptance": normalized_score["all_fields_match"] and geometry_match and not normalized_audit["blocking_issues"],
            "operational_parser_geometry_acceptance": normalized_score["operational_fields_match"] and geometry_match and not normalized_audit["blocking_issues"],
            "end_to_end_cad_cae_acceptance": "NOT_EVALUATED"}


def recorded_repair_verdict(bridge, geometry_result, recorded, mass_cap, mass_waivable):
    """Derive an operational verdict WITHOUT any expected label argument.

    Trace-only regrading verifies existing reported feedback, not new FEA/CAD.
    A claim of mass infeasibility without a complete independently checked search
    certificate is explicitly unproven. Budget exhaustion is never a proof.
    """
    status = geometry_result["status"]
    if status == "INPUT_INCOMPLETE":
        return {"operational_status": "INPUT_INCOMPLETE", "proof": "geometry_input_check"}
    if status == "INFEASIBLE_IN_TEMPLATE":
        return {"operational_status": "INFEASIBLE_IN_TEMPLATE", "proof": "frozen_v2_geometry_domain_only"}
    decisions = recorded.get("decisions", [])
    last = decisions[-1]["decision"] if decisions else {}
    accepted = re.fullmatch(r"\((\d+),(\d+)\)\+(S\d+)", recorded.get("accepted_design") or "")
    if last.get("action") == "ACCEPT" and accepted:
        n1, n2, spec = int(accepted[1]), int(accepted[2]), accepted[3]
        history = [h for h in recorded.get("apdl_history", []) if (h["n1"], h["n2"], h["spec_id"]) == (n1, n2, spec)]
        valid_layouts = {(c["n1"], c["n2"]) for c in geometry_result.get("feasible_candidates", [])}
        # The frozen v2 solver returns only feasible candidates in this list.
        if not valid_layouts:
            valid_layouts = {(c["n1"], c["n2"]) for c in geometry_result.get("candidates", [])} if status == "CANDIDATES_FOUND" else set()
        rail_ok = bridge.rail_mode != "fixed" or abs(4200+1050*(n1-4)-bridge.rail_gauge_mm) <= 1
        selection_matches = (last.get("n1"), last.get("n2"), last.get("spec_id")) == (n1, n2, spec)
        for h in history:
            mass = h.get("mass_kg")
            mass_ok = _numeric(mass) and (mass_cap is None or mass <= mass_cap or mass_waivable is True and last.get("waive_soft_mass_cap") is True)
            if (h.get("measured_pass") is True and mass_ok and rail_ok and selection_matches
                    and (n1, n2) in valid_layouts and not recorded.get("hard_lock_violations")
                    and not recorded.get("protocol_violations")):
                return {"operational_status": "FEASIBLE", "proof": "recorded_measured_feedback_and_geometry_only", "cad_verified": False}
        return {"operational_status": "ACCEPTANCE_NOT_SUPPORTED", "proof": "accepted_candidate_failed_trace_checks"}
    return {"operational_status": "NO_SOLUTION_FOUND_IN_RECORDED_SEARCH",
            "proof": "no_complete_mass_infeasibility_certificate",
            "declared_infeasible": last.get("action") == "DECLARE_INFEASIBLE"}


def grade_repair_verdict(verdict, expected_outcome):
    """Only this separate grading function can see the answer label."""
    actual = verdict["operational_status"]
    return {"matches_expected_with_evidence": actual == expected_outcome,
            "evidence_insufficient": actual in ("NO_SOLUTION_FOUND_IN_RECORDED_SEARCH", "ACCEPTANCE_NOT_SUPPORTED"),
            "unproven_infeasibility": expected_outcome == "NO_FEASIBLE_UNDER_HARD_MASS_CAP" and actual == "NO_SOLUTION_FOUND_IN_RECORDED_SEARCH",
            "known_feasible_not_solved": expected_outcome == "FEASIBLE" and actual != "FEASIBLE"}
