"""Shared 3B closed-loop governance for the Python controller.

This module is deliberately deterministic.  It owns budget accounting, hard-lock
preflight, the 0A-3A surrogate routing decision, the review-revise boundary and
the final CAD/APDL/ANSYS acceptance gate.  It does not start a solver and it does
not make an engineering-release claim.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, asdict
from pathlib import Path
from functools import lru_cache
from typing import Any, Callable

from design_contract import design_hash


IN_DOMAIN_HIGH_CONFIDENCE = "IN_DOMAIN_HIGH_CONFIDENCE"
BORDERLINE_ACTIVE_VERIFY_REQUIRED = "BORDERLINE_ACTIVE_VERIFY_REQUIRED"
OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY = "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY"
INPUT_INCOMPLETE = "INPUT_INCOMPLETE"
MAPPING_REVIEW_REQUIRED = "MAPPING_REVIEW_REQUIRED"
HARD_LOCK_VIOLATION = "HARD_LOCK_VIOLATION"
BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
APDL_CONCEPT_VERIFIED_PENDING_CAD = "APDL_CONCEPT_VERIFIED_PENDING_CAD"
CAD_READBACK_MAPPED_ANSYS_VERIFIED = "CAD_READBACK_MAPPED_ANSYS_VERIFIED"
CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"

HARD_LOCK_FIELDS = (
    "rail_gauge", "n1", "n2", "chord_h_max", "truss_material",
    "plate_material", "mass_cap_hard", "min_clearance_mm", "arm_angle_range",
)

CONTROLLED_TOPOLOGIES = ("standard", "FRXFR", "K_BRACE", "X_BRACE")


def validate_topology_proposal(proposal, hard_locks=None, *, candidate=None, ledger=None,
                               decision_charged=False):
    """Build an unverified concept from the controller's candidate, never the model's design."""
    if not isinstance(proposal, dict) or candidate is not None and not isinstance(candidate, dict):
        return {"ok": False, "error_code": INPUT_INCOMPLETE}
    topology, angle = proposal.get("topology"), proposal.get("arm_angle_deg")
    if topology not in CONTROLLED_TOPOLOGIES or not _finite(angle) or not 30.0 <= angle <= 45.0:
        return {"ok": False, "error_code": "UNCONTROLLED_TOPOLOGY_OR_ANGLE"}
    if ledger is not None:
        if not isinstance(ledger, BudgetLedger):
            return {"ok": False, "error_code": INPUT_INCOMPLETE}
        # In joint search the decision has just been charged. A preview only checks
        # capacity and must never consume a revision or an evaluation.
        no_turn = ledger.decisions_used < 1 if decision_charged else ledger.exhausted("decision")
        if no_turn or ledger.exhausted("evaluation") or ledger.exhausted("revision"):
            return {"ok": False, "error_code": BUDGET_EXHAUSTED, "budget": ledger.snapshot()}
    design = dict(candidate or {}, brace_topology=topology, arm_angle_deg=float(angle))
    if "n2" in design:
        from wave2e_geometry import normalize_layout
        for side in ("left", "right"):
            design.setdefault("n2_" + side, design["n2"])
            design.setdefault("arm_delta_" + side + "_mm", design.get("arm_delta_mm", 0.))
        try:
            design.update(normalize_layout(design))
        except (KeyError, TypeError, ValueError):
            return dict(ok=False, error_code=INPUT_INCOMPLETE)
    lock = validate_hard_locks(design, {} if hard_locks is None else hard_locks)
    if not lock["ok"]:
        return {"ok": False, "error_code": lock["error_code"], "hard_lock": lock}
    # Do not carry across a previous design's digest, CAD witness or FE verdict.
    keep = ("schema", "n1", "n2", "n2_left", "n2_right", "half_bay_left", "half_bay_right",
            "arm_delta_mm", "arm_delta_left_mm", "arm_delta_right_mm", "bridge", "outline",
            "fixed_span", "chord_mm", "web_mm", "col70_mm", "material",
            "material_profile", "portal7_offset_mm", "arm_angle_deg", "brace_topology")
    return dict(ok=True, error_code="", topology=topology, arm_angle_deg=float(angle),
                concept_scope="APDL_CONCEPT", cad_verified_domain=False, engineering_release=False,
                solver_started=False, hard_lock=lock, budget_guard=ledger is not None,
                requires_hard_lock_validation=candidate is None or ledger is None,
                design={k: design[k] for k in keep if k in design})


def validate_constraint_relaxation(proposal, hard_locks=None):
    """Validate a request to the user. Neither a solver call nor a lock edit is permitted."""
    reject = dict(ok=False, error_code="RELAXATION_REQUIRES_USER_CONFIRMATION")
    if not isinstance(proposal, dict):
        return reject
    field, reason = proposal.get("field"), proposal.get("reason")
    current, proposed = proposal.get("current_value"), proposal.get("proposed_value")
    if (field not in HARD_LOCK_FIELDS or not isinstance(reason, str) or not reason.strip()
            or proposal.get("requires_user_confirmation") is not True or current == proposed):
        return reject

    def valid(value):
        if field == "arm_angle_range":
            return (isinstance(value, (tuple, list)) and len(value) == 2 and all(map(_finite, value))
                    and 30 <= value[0] <= value[1] <= 45)
        if field in ("truss_material", "plate_material"):
            return isinstance(value, str) and bool(value.strip())
        return (_finite(value) and (value >= 0 if field == "min_clearance_mm" else value > 0)
                and (field not in ("n1", "n2") or int(value) == value))

    if not valid(current) or not valid(proposed):
        return reject
    if hard_locks is not None:
        if not isinstance(hard_locks, dict):
            return reject
        limits = hard_locks.get("locked_values", hard_locks)
        if (not isinstance(limits, dict) or not valid(limits.get(field)) or limits[field] != current
                or "locked_values" in hard_locks and set(hard_locks) - {"fields", "locked_values"}):
            return dict(ok=False, error_code="RELAXATION_STALE_OR_UNLOCKED_FIELD")
    return dict(ok=True, status=CLARIFICATION_REQUIRED, controller_status=CLARIFICATION_REQUIRED,
                field=field, current_value=current, proposed_value=proposed, reason=reason.strip(),
                requires_user_confirmation=True, solver_started=False, hard_locks_modified=False,
                engineering_release=False)


def _finite(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def record_hash(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _same(a: Any, b: Any) -> bool:
    if _finite(a) and _finite(b):
        return abs(float(a) - float(b)) <= 1e-9
    return type(a) is str and type(b) is str and a == b


def lock_inputs(proposal: dict, field: str) -> list:
    """Collect all representations, so a stale field cannot hide a changed nested value."""
    aliases = {
        "rail_gauge": ("rail_gauge", "rail_gauge_mm"),
        "n2": ("n2", "n2_left", "n2_right"),
        "truss_material": ("truss_material", "material"),
        "mass_cap_hard": ("mass_kg", "mass_total_kg", "mass_cap_hard"),
        "min_clearance_mm": ("min_clearance_mm", "clearance_3d_mm", "clearance_mm"),
        "chord_h_max": ("chord_h_mm", "chord_h", "chord_h_max"),
        "arm_angle_range": ("arm_angle_deg", "arm_angle"),
        "inspection_coverage": ("inspection_targets",),
    }.get(field, (field,))
    values = [source[key] for source in (proposal, proposal.get("bridge"))
              if isinstance(source, dict) for key in aliases if key in source]
    if field == "chord_h_max" and "chord_mm" in proposal:
        chord = proposal["chord_mm"]
        values.append(chord[1] if isinstance(chord, (list, tuple)) and len(chord) == 3 else None)
    profile = proposal.get("material_profile")
    if field in ("plate_material", "truss_material") and isinstance(profile, dict):
        key = field.split("_")[0]
        if key in profile:
            values.append(profile[key])
    if not values and proposal.get("schema") == 2 and "chord_mm" in proposal:
        # The schema-2 APDL defaults are explicit in ApdlDesignParams and material_limits.
        if field == "arm_angle_range":
            values.append(math.degrees(math.atan2(28., 45.)))
        if field == "plate_material" and profile is None and proposal.get("material") == "Q355B":
            values.append("Q355B")
    return values


def validate_hard_locks(proposal: dict | None, hard_locks: Any) -> dict:
    """Check project locks against the actual candidate before spending a solve."""
    missing, violations = [], []
    invalid = dict(ok=False, error_code=INPUT_INCOMPLETE, missing_fields=missing)
    if not isinstance(proposal, dict) or not isinstance(hard_locks, dict):
        missing.append("proposal_or_hard_locks")
        return invalid
    limits = hard_locks.get("locked_values", hard_locks)
    if not isinstance(limits, dict):
        missing.append("locked_values")
        return invalid
    if not all(isinstance(k, str) and k.strip() for k in limits):
        missing.append("locked_values")
        return invalid
    names = hard_locks.get("fields", list(limits))
    if not isinstance(names, (tuple, list)) or not all(isinstance(k, str) for k in names):
        missing.append("fields")
        return invalid
    if "locked_values" in hard_locks and set(hard_locks) - {"fields", "locked_values"}:
        missing.append("conflicting_lock_sources")
        return invalid
    order = list(HARD_LOCK_FIELDS)
    fields = set(names) | set(limits)
    for field in [k for k in order if k in fields] + sorted(fields.difference(order)):
        expected = limits.get(field)
        actual = lock_inputs(proposal, field)
        if field == "arm_angle_range":
            valid = (isinstance(expected, (list, tuple)) and len(expected) == 2
                     and all(map(_finite, expected)) and expected[0] <= expected[1])
            matches = valid and all(_finite(v) and expected[0] <= v <= expected[1] for v in actual)
        elif field in ("chord_h_max", "mass_cap_hard", "min_clearance_mm"):
            valid = _finite(expected) and expected >= 0
            matches = valid and all(_finite(v) and (v >= expected if field == "min_clearance_mm"
                                                     else 0 < v <= expected) for v in actual)
        elif field == "inspection_coverage":
            valid = isinstance(expected, list) and all(isinstance(k, str) for k in expected)
            matches = valid and all(isinstance(v, list) and all(isinstance(k, str) for k in v)
                                    and sorted(v) == sorted(expected) for v in actual)
        else:
            valid = (_finite(expected) or isinstance(expected, str) and bool(expected.strip()))
            if field in ("n1", "n2", "rail_gauge"):
                valid = _finite(expected) and expected > 0 and (field == "rail_gauge" or int(expected) == expected)
            elif field in ("truss_material", "plate_material"):
                valid = isinstance(expected, str) and bool(expected.strip())
            matches = valid and all(_same(v, expected) for v in actual)
        if not valid or not actual or any(x is None for x in actual):
            missing.append(field)
        elif not matches:
            violations.append(dict(field=field, expected=expected, actual=actual))
    if missing:
        return dict(invalid, violations=violations)
    if violations:
        return dict(ok=False, error_code=HARD_LOCK_VIOLATION + ":" + violations[0]["field"],
                    violations=violations)
    return dict(ok=True, error_code="", violations=[])


@dataclass
class BudgetLedger:
    decision_budget: int
    evaluation_budget: int
    revision_budget: int
    decisions_used: int = 0
    evaluations_used: int = 0
    revisions_used: int = 0

    def __post_init__(self) -> None:
        for name in ("decision_budget", "evaluation_budget", "revision_budget"):
            value = getattr(self, name)
            if type(value) is not int or value < 0 or value > (204 if name == "decision_budget" else 100):
                raise ValueError(f"Invalid {name}")

            spent = getattr(self, name.replace("_budget", "s_used"))
            if type(spent) is not int or not 0 <= spent <= value:
                raise ValueError(f"Invalid current expenditure for {name}")

    def spend(self, kind: str) -> bool:
        field = {"decision": "decisions_used", "evaluation": "evaluations_used",
                 "revision": "revisions_used"}.get(kind)
        if field is None:
            raise ValueError(f"Unknown budget kind {kind}")
        limit = getattr(self, kind + "_budget")
        used = getattr(self, field)
        if used >= limit:
            return False
        setattr(self, field, used + 1)
        return True

    def exhausted(self, kind: str) -> bool:
        return getattr(self, kind + "s_used") >= getattr(self, kind + "_budget")

    def snapshot(self, *, best_in_flight: Any = None, remaining_candidates: int | None = None) -> dict[str, Any]:
        return dict(decision_budget=self.decision_budget, evaluation_budget=self.evaluation_budget,
                    revision_budget=self.revision_budget, decisions_used=self.decisions_used,
                    evaluations_used=self.evaluations_used, revisions_used=self.revisions_used,
                    remaining_decisions=self.decision_budget-self.decisions_used,
                    remaining_evaluations=self.evaluation_budget-self.evaluations_used,
                    remaining_revisions=self.revision_budget-self.revisions_used,
                    remaining_candidates=remaining_candidates, best_in_flight=best_in_flight)


def budget_exhausted(ledger: BudgetLedger, *, remaining_candidates: int,
                     best_in_flight: Any = None, layer: str = "C") -> dict[str, Any]:
    return {"status": BUDGET_EXHAUSTED, "layer": layer, "level_c": BUDGET_EXHAUSTED,
            "cad_verified_domain": False, "engineering_release": False, "error_code": BUDGET_EXHAUSTED,
            "budget": ledger.snapshot(best_in_flight=best_in_flight,
                                       remaining_candidates=remaining_candidates),
            "evaluated_count": ledger.evaluations_used}


def evaluate_ood_gate(gate_input: dict[str, Any]) -> dict[str, Any]:
    """Mirror the 3A Clean PI-GP routing thresholds without a surrogate claim."""
    convention = str(gate_input.get("convention_version", "")).upper() == "0A-3A"
    count = gate_input.get("clean_training_sample_count")
    pool = (type(count) is int and count >= 4 and gate_input.get("clean_only") is True
            and gate_input.get("quarantine_excluded") is True)
    in_domain = gate_input.get("in_design_domain") is True
    ard = gate_input.get("max_ard_distance")
    corr = gate_input.get("max_kernel_correlation")
    uncertainty = gate_input.get("relative_prediction_uncertainty")
    if (not convention or not pool or not in_domain or not all(map(_finite, (ard, corr, uncertainty)))
            or not 0 <= ard <= 6.0 or not .12 <= corr <= 1 or uncertainty < 0):
        status = OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY
    elif uncertainty > .55 or ard > 3.5 or corr < .35:
        status = BORDERLINE_ACTIVE_VERIFY_REQUIRED
    else:
        status = IN_DOMAIN_HIGH_CONFIDENCE
    return dict(convention_version="0A-3A", status=status,
                allow_surrogate_sort=status == IN_DOMAIN_HIGH_CONFIDENCE,
                direct_ansys_required=status != IN_DOMAIN_HIGH_CONFIDENCE,
                mapping_review_required=status != IN_DOMAIN_HIGH_CONFIDENCE,
                max_ard_distance=ard if _finite(ard) else None, max_kernel_correlation=corr if _finite(corr) else None,
                relative_prediction_uncertainty=uncertainty if _finite(uncertainty) else None, clean_pool_accepted=pool)


@lru_cache(maxsize=1)
def clean_model():
    """Train only on the exact 3A archived, de-duplicated pool. No legacy fallback."""
    import csv
    from clean_pigp_v3 import CleanPiGpModel
    directory = Path(__file__).resolve().parent
    lock = json.loads((directory.parents[1] / "docs/physics_convention_lock.json").read_bytes())["wave3_3a"]
    dataset = directory / "clean_pigp_v3_dataset.csv"
    if hashlib.sha256(dataset.read_bytes()).hexdigest() != lock["dataset_sha256"]:
        raise ValueError("Clean PI-GP dataset hash mismatch")

    def parse(value):
        if value in ("True", "False"):
            return value == "True"
        try:
            return float(value)
        except ValueError:
            return value

    with dataset.open(encoding="utf-8-sig", newline="") as f:
        rows = [{k: parse(v) for k, v in row.items()} for row in csv.DictReader(f)]
    pool = lock["clean_pool"]
    if (len(rows) != pool["count"] or {r["case_id"]: r["rst_sha256"] for r in rows} != pool["rst_sha256"]
            or any(r["archive_receipt"] != pool["archive_receipt"][r["case_id"]]
                   or r["classification"] != "CLEAN_0A_3A" for r in rows)):
        raise ValueError("Unsealed clean pool")
    return CleanPiGpModel.fit(rows)


def clean_route(design: dict, analysis: dict | None = None) -> dict:
    """PI-GP never supplies a feasibility verdict. Unseen loading goes to MAPDL."""
    bridge = design["bridge"]
    analysis = analysis or {}
    profile = design.get("material_profile") or {}
    row = dict(design, **{a + "_" + k: v for a in ("upper", "lower")
                         for k, v in zip("bht", design["chord_mm"])})
    row.update(web_t=design["web_mm"], col70_t=design["col70_mm"],
               wind_q_pa=bridge.get("wind_q_pa"), live_total_n=bridge["rated_load_kn"] * 1000,
               measured_web_override=True, material=profile.get("truss", design.get("material", "Q355B")),
               inner_delta_mm=design.get("fixed_span", {}).get("inner_delta_mm", 0.0))
    if "plate_mm" in profile and isinstance(profile["plate_mm"], (list, tuple)):
        row.update(dict(zip(("t_plate_mid", "t_plate_inc", "t_plate_kick"), profile["plate_mm"])))
    try:
        model = clean_model()
        gate = model.gate(row)
    except (ValueError, ArithmeticError, KeyError, TypeError, OSError, ImportError) as exc:
        return dict(status=OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY, allow_surrogate_sort=False,
                    direct_ansys_required=True, final_ansys_required=True, reason=type(exc).__name__, ranking_mass_kg=None)
    status = gate["status"]
    if gate.get("prediction") is None and status == OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY:
        return dict(status=status, allow_surrogate_sort=False, direct_ansys_required=True,
                    final_ansys_required=True, ranking_mass_kg=None, reason=gate.get("reason"),
                    in_design_domain=False, physics_prior=gate.get("physics_prior"))
    if (analysis.get("convention_version", "0A-3A") != "0A-3A"
            or analysis.get("full_envelope", True) is not True or analysis.get("p16_mode", "bearing") != "bearing"
            or analysis.get("p16_mesh_mm", 40.) != 40. or analysis.get("wind_distribution_mode", "tributary") != "tributary"
            or analysis.get("end_load_mode", "plate") != "plate" or analysis.get("eccentric_ratio", 1.) != 1.
            or analysis.get("measured_web_override", True) is not True
            or analysis.get("wind_cx", 1.30) != 1.30 or analysis.get("test_load_split", "legacy_scaled") != "legacy_scaled"
            or analysis.get("lc7_footprint_mm", 200.) != 200. or profile.get("portal", "Q355B") != "Q355B"
            or row["material"] not in ("Q355B", "Q460C", "6061-T6")
            or not _finite(row["wind_q_pa"]) or profile.get("plate", "Q355B") != "Q355B"
            or profile.get("p16_mm", 4.) != 4. or profile.get("guard", "Q355B") != "Q355B"):
        status = OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY
    signals = {k: gate[k] for k in ("max_ard_distance", "max_kernel_correlation", "relative_prediction_uncertainty")}
    domain = status != OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY
    route = evaluate_ood_gate(dict(convention_version="0A-3A", clean_training_sample_count=len(model.features),
                                   clean_only=True, quarantine_excluded=True, in_design_domain=domain, **signals))
    # Never allow the protocol adapter to upgrade the 3A predictor's decision.
    if gate["status"] != IN_DOMAIN_HIGH_CONFIDENCE and route["allow_surrogate_sort"]:
        route.update(status=gate["status"], allow_surrogate_sort=False, direct_ansys_required=True)
    return dict(route, clean_training_sample_count=len(model.features), in_design_domain=domain,
                clean_only=True, quarantine_excluded=True,
                final_ansys_required=True,
                ranking_mass_kg=gate["prediction"]["responses"]["mass_kg"]["mean"]
                if route["allow_surrogate_sort"] else None)


def bounded_repair(plans: list[dict], ledger: BudgetLedger, locks: dict, evaluate: Callable,
                   *, target_clearance_mm: float = 150.) -> dict:
    """One decision and one evaluation per candidate. Each replacement costs one revision."""
    if not _finite(target_clearance_mm) or target_clearance_mm < 150.:
        return refusal(INPUT_INCOMPLETE, reason="Invalid loaded clearance target")
    best, history = None, []
    for i, plan in enumerate(plans):
        remaining = len(plans) - i
        if ledger.exhausted("decision") or ledger.exhausted("evaluation") or (i and ledger.exhausted("revision")):
            return dict(budget_exhausted(ledger, remaining_candidates=remaining, best_in_flight=best),
                        attempts=history)
        ledger.spend("decision")
        if i:
            ledger.spend("revision")
        lock = validate_hard_locks(plan["design"], locks)
        if not lock["ok"]:
            return dict(status=lock["error_code"], error_code=lock["error_code"], layer="C",
                        lock=lock, attempts=history, engineering_release=False,
                        budget=ledger.snapshot(remaining_candidates=remaining, best_in_flight=best))
        ledger.spend("evaluation")
        row = evaluate(plan)
        if (not isinstance(row, dict) or row.get("case_id") != plan["case_id"] or row.get("surrogate_only")
                or row.get("source_kind") in ("surrogate", "prediction") or not isinstance(row.get("metrics"), dict)):
            return refusal(MAPPING_REVIEW_REQUIRED, reason="No bound mechanics for candidate", attempts=history,
                           budget=ledger.snapshot(remaining_candidates=remaining - 1, best_in_flight=best))
        # A policy or evaluator cannot promote a ranking score to a final gate.
        gate = final_acceptance_gate(cad_mapped=False, min_clearance_mm=plan["design"]["bridge"]["min_clearance_mm"],
                                     **row["metrics"])
        if (row.get("gate") != gate or row.get("design_sha256") != plan["design_sha256"] or not row.get("rst_sha256")
                or not row.get("macro_reproduced") or not row.get("apdl_ascii") or not _finite(gate["clearance_3d_mm"])):
            return refusal(MAPPING_REVIEW_REQUIRED, reason="Unbound solver evidence", attempts=history,
                           budget=ledger.snapshot(remaining_candidates=remaining - 1, best_in_flight=best))
        row = dict(row, ood=plan["ood"], target_met=gate["clearance_3d_mm"] >= target_clearance_mm)
        history.append(row)
        if best is None or gate["clearance_3d_mm"] > best["clearance_3d_mm"]:
            best = dict(case_id=row["case_id"], clearance_3d_mm=gate["clearance_3d_mm"],
                        status=gate["status"])
        if row["target_met"] and gate["status"] in (APDL_CONCEPT_VERIFIED_PENDING_CAD, CAD_READBACK_MAPPED_ANSYS_VERIFIED):
            return dict(status=gate["status"], layer="C", attempts=history, engineering_release=False,
                        budget=ledger.snapshot(remaining_candidates=remaining - 1, best_in_flight=best))
    if any(ledger.exhausted(k) for k in ("decision", "evaluation", "revision")):
        return dict(budget_exhausted(ledger, remaining_candidates=0, best_in_flight=best), attempts=history)
    return dict(status=MAPPING_REVIEW_REQUIRED, attempts=history, engineering_release=False,
                budget=ledger.snapshot(remaining_candidates=0, best_in_flight=best))


@dataclass(frozen=True)
class MappedEvidence:
    """Constructed only after readback, design, support table, macro and RST identity checks."""
    ir_sha256: str
    design_sha256: str
    macro_sha256: str
    rst_sha256: str
    support_sha256: str
    audit_sha256: str

    def complete(self) -> bool:
        import re
        return all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h) for h in asdict(self).values())


def final_acceptance_gate(**evidence) -> dict:
    """Public scalar checks can establish a concept only. A digest supplied by a caller has no authority."""
    if evidence.get("binding") is not None or evidence.get("cad_mapped") is not False:
        evidence.update(require_cad=True, binding=None)
    return _final_acceptance_gate(**evidence)


def _final_acceptance_gate(*, apdl_verified: bool = False, cad_mapped: bool = False, rst_independent_audit: bool = False,
                          ansys_errors: int = 0, ansys_warnings: int = 0, ansys_steps: int = 0,
                          max_force_error_n: float | None = None, max_moment_error_nmm: float | None = None,
                          global_uymin_mm: float | None = None, beam_uymin_mm: float | None = None,
                          stress_combinations: dict | None = None, lc5_static_stiffness: Any = None,
                          support_reactions_positive: Any = None, clearance_3d_mm: float | None = None,
                          surrogate_only=False, binding: MappedEvidence | None = None,
                          require_cad=False, min_clearance_mm=150.) -> dict:
    """A request for CAD acceptance cannot fall back to a concept on failed mapping."""
    stress = stress_combinations if isinstance(stress_combinations, dict) else {}
    stress_ok = all(isinstance(stress.get(k), dict) and stress[k].get("ok") is True
                    and _finite(stress[k].get("peak_mpa")) and _finite(stress[k].get("limit_mpa"))
                    and 0 <= stress[k]["peak_mpa"] <= stress[k]["limit_mpa"] for k in "ABC")
    lc5 = lc5_static_stiffness
    lc5_ok = (isinstance(lc5, dict) and lc5.get("ok") is True and lc5.get("step") == "LC5"
              and all(_finite(lc5.get(k + "_mm")) and _finite(lc5.get(k + "_limit_mm"))
                      and abs(lc5[k + "_mm"]) <= lc5[k + "_limit_mm"] for k in ("mid", "cant")))
    supports = support_reactions_positive
    reactions_ok = (isinstance(supports, (list, tuple)) and len(supports) == 4
                    and all(_finite(x) and x > 0 for x in supports))
    gap_ok = (_finite(global_uymin_mm) and _finite(beam_uymin_mm)
              and abs(global_uymin_mm - beam_uymin_mm) <= 5.)
    clearance = (_finite(clearance_3d_mm) and _finite(min_clearance_mm)
                 and clearance_3d_mm >= max(150., min_clearance_mm))
    mechanics = (not surrogate_only and apdl_verified is True and rst_independent_audit is True
                 and all(type(x) is int for x in (ansys_errors, ansys_warnings, ansys_steps))
                 and (ansys_errors, ansys_warnings, ansys_steps) == (0, 0, 11)
                 and _finite(max_force_error_n) and 0 <= max_force_error_n <= .01
                 and _finite(max_moment_error_nmm) and 0 <= max_moment_error_nmm <= 2.
                 and gap_ok and stress_ok and lc5_ok and reactions_ok and clearance)
    mapped = mechanics and cad_mapped is True and isinstance(binding, MappedEvidence) and binding.complete()
    status = MAPPING_REVIEW_REQUIRED
    if mapped:
        status = CAD_READBACK_MAPPED_ANSYS_VERIFIED
    elif mechanics and not (require_cad or cad_mapped):
        status = APDL_CONCEPT_VERIFIED_PENDING_CAD
    return dict(status=status, layer="C", level_c="VERIFIED_PENDING_REVIEW" if mapped else status,
                cad_verified_domain=mapped, engineering_release=False, whole_vehicle_verified=False,
                apdl_verified=apdl_verified, rst_independent_audit=rst_independent_audit,
                ansys_errors=ansys_errors, ansys_warnings=ansys_warnings, ansys_steps=ansys_steps,
                max_force_error_n=max_force_error_n, max_moment_error_nmm=max_moment_error_nmm,
                global_beam_within_5mm=gap_ok, stress_ABC=stress_ok, lc5_static_stiffness=lc5_ok,
                four_support_reactions_positive=reactions_ok, clearance_3d_pass=clearance,
                clearance_3d_mm=clearance_3d_mm, mechanics_pass=mechanics,
                binding=asdict(binding) if mapped else None)


class RevisionInputError(ValueError):
    """The supplied accepted snapshot conflicts with its registration."""


def refusal(code: str, **detail) -> dict:
    return dict(status=code, error_code=code, layer="C", level_c=code, cad_verified_domain=False,
                engineering_release=False, new_solver_runs=detail.pop("new_solver_runs", 0), **detail)


def _readback(value):
    from sw_interactive_readback import load_saved_ir, validate_ir
    if isinstance(value, (Path, str)):
        return load_saved_ir(value)
    return validate_ir(value)


def _map_native(snapshot: dict, before: dict, after: dict) -> dict:
    from sw_interactive_readback import validate_interactive_edit
    # Take linkage from the two actual instance sets. No caller-supplied "linked=True".
    linked = set()
    for key in before["instances"].keys() & after["instances"].keys():
        original, edited = before["instances"][key], after["instances"][key]
        file = edited["file"]
        if file != original["file"] or math.dist(before["nodes"][key], after["nodes"][key]) > .05:
            continue
        if file.startswith("桁架2/") and file.split("/")[1].split("-")[0] in {"13", "17", "18"}:
            linked.add("P" + file.split("/")[1].split("-")[0])
        if file.startswith("门架图/固定门架/7-"):
            linked.add("portal7")
    compared = validate_interactive_edit(before_design=snapshot, before_ir=before, after_ir=after,
                                         linked_components=sorted(linked))
    issues = list(compared["diagnostics"])
    for ir in (before, after):
        evidence = ir["evidence"]
        if (evidence.get("source") != "oem_native" or not str(evidence.get("revision", "")).startswith("26.")
                or evidence.get("read_only") is not True or not evidence.get("files")
                or evidence.get("stations", {}).get("issues") != [] or ir.get("source_kind") or evidence.get("fixture")):
            issues.append(dict(reason="NATIVE_SW2018_EVIDENCE_REQUIRED"))
    result = dict(compared, diagnostics=issues, linked_components=sorted(linked),
                  validate_interactive_edit=compared["status"])
    if issues or compared["status"] != "MAPPED":
        result.update(status=MAPPING_REVIEW_REQUIRED, remapped_design=None, silent_mapping=False)
    return result


def _parse_patch(instruction: str) -> dict:
    """Only explicit field assignments are executable without a supplied structured patch."""
    import re
    match = re.fullmatch(r"(rail_gauge(?:_mm)?|轨距|n1|n2|mass_kg|min_clearance_mm|arm_angle_deg)"
                         r"\s*(?:=|改为|调整为)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:mm|kg|毫米)?", instruction.strip())
    if match:
        k, number = match.groups()
        v = int(number) if number.isdigit() else float(number)
        if k in ("rail_gauge", "rail_gauge_mm", "轨距", "min_clearance_mm"):
            return {"bridge": {k if k == "min_clearance_mm" else "rail_gauge_mm": v}}
        return {k: v}
    match = re.fullmatch(r"(?:chord_mm|主弦)\s*(?:=|改为|调整为)\s*(\d+)\s*[x×*]\s*(\d+)\s*[x×*]\s*(\d+)", instruction.strip())
    return {"chord_mm": list(map(float, match.groups()))} if match else {}


def review_revise(*, design_snapshot: Any, user_instruction: str = "", hard_locks: Any,
                  revision_budget: int, decision_budget=1, evaluation_budget=1, revisions_used=0,
                  before_ir: Any = None, after_ir: Any = None, proposed_design: dict | None = None,
                  verification: dict | None = None, baseline_case: str | None = None,
                  revised_case: str | None = None, execute_solver=True, require_cad=False) -> dict:
    """Map an actual change, then submit or independently replay only the revised registration."""
    from design_contract import normalize_design
    try:
        ledger = BudgetLedger(decision_budget, evaluation_budget, revision_budget, revisions_used=revisions_used)
        if not isinstance(hard_locks, dict) or type(execute_solver) is not bool or type(require_cad) is not bool:
            return refusal(INPUT_INCOMPLETE)
        if not isinstance(user_instruction, str) or (before_ir is None) != (after_ir is None):
            return refusal(INPUT_INCOMPLETE, reason="Incomplete readback pair or instruction")
        raw = design_snapshot
        if (not isinstance(raw, dict) or not {"n1", "n2", "chord_mm", "bridge", "material", "web_mm", "col70_mm"} <= raw.keys()
                or not isinstance(raw["bridge"], dict) or not {"rated_load_kn", "wind_q_pa", "rail_mode",
                    "rail_gauge_mm", "min_clearance_mm"} <= raw["bridge"].keys()
                or not raw["bridge"]["rated_load_kn"] or proposed_design is not None and not isinstance(proposed_design, dict)):
            return refusal(INPUT_INCOMPLETE, reason="Complete accepted snapshot required")
        snapshot = normalize_design(raw)
        parsed = _parse_patch(user_instruction)
        if user_instruction.strip() and not parsed:
            return refusal(INPUT_INCOMPLETE, reason="Ambiguous instruction. Supply explicit field assignments.")
        patch = proposed_design or parsed
        if after_ir is None and not patch:
            return refusal(INPUT_INCOMPLETE, reason="No executable revision")
        if proposed_design and parsed:
            for key, value in parsed.items():
                actual = proposed_design.get(key)
                if isinstance(value, dict) and isinstance(actual, dict):
                    if all(actual.get(k) == v for k, v in value.items()):
                        continue
                if actual != value:
                    return refusal(INPUT_INCOMPLETE, reason="Conflicting revision instructions")
        if "bridge" in patch and not isinstance(patch["bridge"], dict):
            return refusal(INPUT_INCOMPLETE)
        candidate = dict(snapshot, **patch)
        candidate["bridge"] = {**snapshot["bridge"], **patch.get("bridge", {})}
        if after_ir is None and candidate == snapshot:
            return refusal(INPUT_INCOMPLETE, reason="No design change")
        if verification is not None:
            return refusal(MAPPING_REVIEW_REQUIRED, reason="Caller approval and surrogate predictions are not evidence")
        # Do not let a claimed CAD edit mask a change to the fixed gauge or a locked scalar.
        if after_ir is not None:
            initial = validate_hard_locks(candidate, hard_locks)
            if not initial["ok"] and (initial.get("missing_fields", []) != ["mass_cap_hard"]
                                      or initial.get("violations")):
                if initial.get("violations"):
                    return refusal(HARD_LOCK_VIOLATION + ":" + initial["violations"][0]["field"], lock=initial)
                return refusal(initial["error_code"], lock=initial)
        # Mass of a native edit comes from the saved measurement, never an old estimate.
        before = after = None
        proposal = dict(candidate)
        if after_ir is not None:
            try:
                before, after = _readback(before_ir), _readback(after_ir)
            except (OSError, TypeError, ValueError, KeyError, AttributeError):
                return refusal(MAPPING_REVIEW_REQUIRED, reason="INCOMPLETE_READBACK")
            proposal["rail_gauge"] = after["key_dimensions_mm"]["rail_gauge"]
            if "mass_kg" not in proposal:
                proposal["mass_kg"] = after["mass_kg"]["cad_total_kg"]
        lock = validate_hard_locks(proposal, hard_locks)
        if not lock["ok"]:
            return refusal(lock["error_code"], lock=lock)
        if any(ledger.exhausted(k) for k in ("revision", "decision", "evaluation")):
            return budget_exhausted(ledger, remaining_candidates=1)
        ledger.spend("revision")
        ledger.spend("decision")
        mapping = None
        if after is not None:
            mapping = _map_native(snapshot, before, after)
            if mapping["status"] != "MAPPED":
                return refusal(MAPPING_REVIEW_REQUIRED, mapping=mapping, budget=ledger.snapshot(remaining_candidates=0))
            remapped = mapping["remapped_design"]
            if any(candidate[k] != remapped.get(k) for k in patch):
                return refusal(INPUT_INCOMPLETE, reason="CAD and user proposal disagree")
            candidate = remapped
            check = validate_hard_locks(dict(candidate, mass_kg=after["mass_kg"]["cad_total_kg"]), hard_locks)
            if not check["ok"]:
                return refusal(check["error_code"], lock=check)
        elif require_cad:
            return refusal(MAPPING_REVIEW_REQUIRED, reason="Missing structure-readback-1")
        if not set(patch) <= set(snapshot) | {"arm_angle_deg", "arm_delta_mm", "material_profile", "portal7_offset_mm"}:
            return refusal(INPUT_INCOMPLETE, reason="Unsupported proposal fields")
        if set(patch.get("bridge", {})) - set(snapshot["bridge"]):
            return refusal(INPUT_INCOMPLETE, reason="Unsupported bridge fields")
        candidate = normalize_design(candidate)
        # Normalization may resolve the opposite arm, a material card or a derived fixed span.
        normalized = dict(candidate)
        if after is not None:
            normalized["mass_kg"] = after["mass_kg"]["cad_total_kg"]
        lock = validate_hard_locks(normalized, hard_locks)
        if not lock["ok"]:
            return refusal(lock["error_code"], lock=lock)
        diff = {k: {"before": snapshot.get(k), "after": candidate.get(k)}
                for k in sorted(snapshot.keys() | candidate.keys()) if snapshot.get(k) != candidate.get(k)}
        if not diff:
            return refusal(INPUT_INCOMPLETE, reason="No design change")
        change = dict(revision_diff=diff, revision_count=ledger.revisions_used,
                      design_hash_before=design_hash(snapshot), design_hash_after=design_hash(candidate),
                      mapping=mapping, requires_fresh_ansys=True)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        return refusal(INPUT_INCOMPLETE, reason=str(exc))
    from wave3b_closed_loop import verify_revision
    try:
        outcome = verify_revision(snapshot, candidate, before, after, baseline_case, revised_case,
                                  execute_solver=execute_solver, ledger=ledger)
    except RevisionInputError as exc:
        return refusal(INPUT_INCOMPLETE, reason=str(exc), **change)
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, RuntimeError) as exc:
        return refusal(MAPPING_REVIEW_REQUIRED, reason=str(exc), **change,
                       budget=ledger.snapshot(remaining_candidates=1 - ledger.evaluations_used))
    final = outcome["final_gate"]
    change.update(outcome, status=final["status"], level_c=final["level_c"], layer="C",
                  engineering_release=False, cad_verified_domain=final["cad_verified_domain"],
                  requires_fresh_ansys=not final["mechanics_pass"], budget=ledger.snapshot(remaining_candidates=0),
                  error_code=final["status"] if final["status"] == MAPPING_REVIEW_REQUIRED else "")
    return change


def run_review_revise_request(request: dict[str, Any]) -> dict:
    if not isinstance(request, dict):
        return refusal(INPUT_INCOMPLETE)
    allowed = {"design_snapshot", "user_instruction", "hard_locks", "revision_budget", "before_ir",
               "after_ir", "proposed_design", "verification", "baseline_case", "revised_case", "execute_solver",
               "decision_budget", "evaluation_budget", "revisions_used", "require_cad"}
    if (request.keys() - allowed or not {"design_snapshot", "hard_locks", "revision_budget"} <= request.keys()):
        return refusal(INPUT_INCOMPLETE)
    return review_revise(**request)
