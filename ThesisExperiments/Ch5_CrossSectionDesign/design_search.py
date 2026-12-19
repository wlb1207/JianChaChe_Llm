"""Shared candidate evaluation and bounded search for the desktop and thesis experiments."""
from dataclasses import asdict
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from envelope_solver_v2 import solve_cross_section
import design_status as level
import design_space_contract as space
from llm_closed_loop_engine import evaluate_apdl_calibrated, freeze_design_json, load_leak_free_catalog

ACTION_ALIASES = {
    "ACCEPT": "ACCEPT_CANDIDATE",
    "ACCEPT_CANDIDATE": "ACCEPT_CANDIDATE",
    "PROPOSE_LAYOUT": "PROPOSE_LAYOUT",
    "PROPOSE_SPEC": "PROPOSE_SPEC",
    "COMPARE_SPEC": "COMPARE_SPEC",
    "PROPOSE_PLATE_MATERIAL": "PROPOSE_PLATE_MATERIAL",
    "REQUEST_LOCAL_CHECK": "REQUEST_LOCAL_CHECK",
    "ASK_CLARIFICATION": "ASK_CLARIFICATION",
    "DECLARE_INFEASIBLE": "DECLARE_INFEASIBLE",
}


def resolve_mass_cap_mode(mass_cap: Optional[float], mass_waivable: bool, mass_cap_mode: Optional[str]) -> str:
    if mass_cap_mode in ("none", "hard", "soft_waivable", "pending"):
        if mass_cap is None and mass_cap_mode != "pending":
            return "none"
        return mass_cap_mode
    if mass_cap is None:
        return "none"
    return "soft_waivable" if mass_waivable else "hard"


def normalize_action_decision(
    decision: Dict[str, Any],
    *,
    current_n1: int,
    current_n2: int,
    current_spec_id: str,
) -> Dict[str, Any]:
    """Canonicalize LLM/rule action payload; explicitly inherit active spec_id on PROPOSE_LAYOUT when omitted."""
    norm = dict(decision or {})
    raw_action = str(norm.get("action") or "").strip().upper()
    action = ACTION_ALIASES.get(raw_action, raw_action)
    norm["action"] = action
    norm["spec_id_inherited"] = False
    if action == "PROPOSE_LAYOUT" and not norm.get("spec_id"):
        norm["spec_id"] = current_spec_id
        norm["spec_id_inherited"] = True
    if action in ("PROPOSE_SPEC", "COMPARE_SPEC", "PROPOSE_PLATE_MATERIAL"):
        if norm.get("n1") is None:
            norm["n1"] = current_n1
        if norm.get("n2") is None:
            norm["n2"] = current_n2
    return norm


def _record_local_checks_pass(record: Dict[str, Any], required_zones: List[str]) -> bool:
    if not required_zones:
        return True
    checks = record.get("local_checks") or {}
    return all(isinstance(checks.get(z), dict) and bool(checks[z].get("pass")) for z in required_zones)


def _recompute_record_feasibility(
    record: Dict[str, Any],
    mass_cap: Optional[float],
    mass_mode: str,
    required_zones: List[str],
) -> None:
    mass_kg = record.get("mass_kg", float("inf"))
    if mass_cap is None or mass_mode in ("none", "soft_waivable"):
        mass_pass = True
    elif mass_mode == "hard":
        mass_pass = mass_kg <= mass_cap
    else:  # pending clarification: cannot treat as verified feasible if over cap or unconfirmed scope
        mass_pass = False
    local_pass = _record_local_checks_pass(record, required_zones)
    record["mass_requirement_pass"] = mass_pass
    record["local_check_pass"] = local_pass
    record["requires_mass_waiver"] = bool(mass_cap is not None and mass_mode == "soft_waivable" and mass_kg > mass_cap)
    record["feasible"] = bool(record.get("geometry_pass", True) and record.get("mechanics_pass") and mass_pass and local_pass)


def _profile_request(bridge, spec, options):
    from bridge_design import norm_request, section_geometry
    from envelope_solver import BridgeCrossSectionInput
    raw = dict(bridge) if isinstance(bridge, dict) else asdict(bridge)
    outline = spec.get("outline") or {}
    if not isinstance(bridge, dict) and ({"contours","left"}.intersection(outline) or "confirmation" in spec):
        # The legacy DTO always serializes two unused box defaults.
        for key in ("wing_root_thick_mm","wing_tip_thick_mm"):
            if raw[key] == BridgeCrossSectionInput.__dataclass_fields__[key].default:
                raw[key] = None
    request = dict(bridge=raw, options=options)
    request.update({k:spec[k] for k in ("source_kind","confirmation","outline") if k in spec})
    req = norm_request(request)
    return req, BridgeCrossSectionInput(**req["bridge"]), section_geometry(req["bridge"], req.get("outline"))


def bind_profile_catalogue(bridge, catalogue, *, outline=None, confirmation=None):
    """Use a single validated bridge for every alternative, including an unannotated spec."""
    from profile_confirmation import Incomplete
    profile = {k:v for k,v in (("outline",outline),("confirmation",confirmation)) if v is not None}
    for spec in catalogue:
        for field in ("outline","source_kind","confirmation"):
            if spec.get(field) is not None and profile.setdefault(field,spec[field]) != spec[field]:
                raise Incomplete(conflicts=[field])
    if not profile:
        return bridge,catalogue,{}
    try:
        req, bridge, _ = _profile_request(bridge,profile,{})
    except Incomplete:
        raise
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        raise Incomplete(conflicts=[str(exc)]) from exc
    profile = {k:req[k] for k in ("outline","confirmation") if k in req}
    return bridge,[dict(s,**profile) for s in catalogue],profile


def candidate_layouts(bridge, spec, *, compensation=True, only=None, search_options=None,
                      fixed_tolerance=None, rail_margin=None):
    """Keep the legacy v2 default, with full signed contours for measured profiles."""
    height = spec.get("chord_h_mm", 70.0)
    arm, outline = spec.get("arm_delta_mm", 0.), spec.get("outline")
    opts = dict(search_options or {})
    if only:
        opts.update(n1=only[0], n2=only[1])
    flat = spec.get("custom_outer_flat_mm",0.)
    offset = spec.get("portal7_offset_mm",0.)
    if not (outline or arm or flat or offset or "confirmation" in spec or "source_kind" in spec):
        return solve_cross_section(bridge, chord_h_mm=height, allow_compensation=compensation,
                                   search_options=opts)

    from itertools import product
    from bridge_design import car_for, score_geometry
    from bridge_outline import scalar
    from profile_confirmation import Incomplete, refusal
    from fixed_span import fixed_delta, layout_spec
    options = dict(opts, arm_mm=arm, custom_outer_flat_mm=flat)
    if rail_margin is not None:
        options.setdefault("rail_margin_mm", rail_margin)
    try:
        tol = space.APDL["nominal_tolerance_mm"]
        if fixed_tolerance is not None:
            tol = min(tol, scalar(fixed_tolerance, "轨距容差"))
            if tol < 0:
                raise ValueError("轨距容差必须非负")
        req, bridge, shape = _profile_request(bridge, spec, options)
    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
        if isinstance(exc, Incomplete) or "confirmation" in spec or "source_kind" in spec:
            answer = refusal(exc if isinstance(exc, Incomplete) else Incomplete(conflicts=[str(exc)]))
        else:
            answer = level.attach(dict(status=level.INPUT_INCOMPLETE, message=str(exc)),
                                  level.geometry_verdict(level.INPUT_INCOMPLETE, dict(evaluated=0)))
        return dict(answer, candidates=[], recommended=None, evaluated_total=0, feasible_count=0,
                    missing_fields=answer.get("missing_fields", [str(exc)]))
    rows, failed = [], []
    if 1800 <= bridge.walkway_to_soffit_mm <= 2200 and bridge.rated_load_kn >= 15:
        for a, b in product(*space.window(opts)):
            delta = fixed_delta(a, b, bridge) if compensation else 0.
            car = car_for(dict(n1=a, n2=b, arm_mm=arm, inner_delta_mm=delta,custom_outer_flat_mm=flat,portal7_offset_mm=offset), chord_h_mm=height)
            review = score_geometry(req, shape, car)
            if bridge.rail_mode == "fixed":
                diff = abs(car["rail_gauge_mm"] - bridge.rail_gauge_mm)
                if diff > tol:
                    review["errors"].append(dict(code="GAUGE_CONFIRMATION", excess_mm=diff))
            gap = review["clearance_mm"]
            side = review["sides"][review["critical_side"]]
            row = dict(review, n1=a, n2=b, arm_delta_mm=arm, chord_h_mm=height,
                       custom_outer_flat_mm=flat, **({"portal7_offset_mm":offset} if offset else {}),
                       rail_gauge_mm=car["rail_gauge_mm"], fixed_span=layout_spec(a, b, delta),
                       min_clearance_mm=gap, clearance_point_bridge_mm=side["bridge_pt"],
                       clearance_point_car_mm=side["car_pt"], violations=review["errors"],
                       true_width_mm=car["true_width_mm"], true_height_mm=car["true_height_mm"],
                       est_mass_kg=car["est_mass_kg"], tower_edge_gap_mm=side["tower_edge_mm"],
                       platform_minus_deck_y_mm=side["platform_deck_mm"],
                       boarding_review=dict(status="PENDING", radial_margin_mm=review["radial_margin_mm"]),
                       review_near_clearance_limit=abs(gap-bridge.min_clearance_mm) <= 1.)
            (failed if review["errors"] else rows).append(row)
    nearest = min(failed, default=None, key=lambda r: (
        any(e["code"] == "GAUGE_CONFIRMATION" for e in r["errors"]),
        max(e["excess_mm"] for e in r["errors"]), len(r["errors"])))
    rows.sort(key=lambda r:(r["est_mass_kg"], r["worst_reach_mm"]))
    status = "CANDIDATES_FOUND" if rows else "INFEASIBLE_IN_TEMPLATE"
    chosen = rows[0] if rows else nearest
    return level.attach(dict(status=status, candidates=rows, case_name=bridge.name, feasible_count=len(rows),
                        evaluated_total=len(rows)+len(failed), recommended=rows[0] if rows else None,
                        nearest_miss=nearest, outline=req.get("outline")),
                        level.geometry_verdict(status,level.scope(opts,evaluated=len(rows)+len(failed)),chosen))


def evaluate_candidate(bridge, n1, n2, spec, run_root, tag):
    from project_loads import physical_spec
    start = time.perf_counter()
    geometry = candidate_layouts(bridge, spec, only=(n1, n2))
    if geometry["status"] == level.INPUT_INCOMPLETE:
        return dict(geometry, geometry_pass=False, mechanics_pass=False, n1=n1, n2=n2, spec_id=spec["spec_id"])
    if spec.get("outline") or "confirmation" in spec:
        req, bridge, _ = _profile_request(bridge, spec, {})
        spec = dict(spec, outline=req["outline"])
    spec = physical_spec(bridge, n1, n2, spec)
    mapping = space.mapping_review(space.from_spec(bridge,n1,n2,spec))
    selected = next((c for c in geometry["candidates"] if (c["n1"], c["n2"]) == (n1,n2)), None)
    if not mapping["apdl_geometry_passed"] or not selected:
        phase = "ANALYSIS_ONLY" if not mapping["apdl_geometry_passed"] else geometry["status"]
        decision = level.geometry_verdict(phase,level.scope(dict(n1=n1,n2=n2),spec=spec["spec_id"]),
                                          selected or geometry.get("nearest_miss"),mapping)
        return dict(n1=n1,n2=n2,spec_id=spec["spec_id"],geometry_pass=bool(selected),mechanics_pass=False,
                    mapping=mapping,geometry=geometry,**{**space.fidelity(mapping), **decision})
    nominal = evaluate_apdl_calibrated(n1, n2, spec, bridge.rated_load_kn, False, run_root, tag + "_nom")
    measured = evaluate_apdl_calibrated(n1, n2, spec, bridge.rated_load_kn, True, run_root, tag + "_meas")
    return {"n1": n1, "n2": n2, "spec_id": spec["spec_id"], "label": spec["label"],
            "geometry_pass": True, "mechanics_pass": measured["overall_pass"],
            "apdl_nominal": nominal, "apdl_measured_webs": measured,
            "mass_kg": measured["mass_suspended_kg"],
            "elapsed_seconds": round(time.perf_counter()-start, 3),
            "new_solver_runs": sum(r["source"] == "live_ansys_18_0" for r in (nominal, measured)),
            "cache_reads": sum(r["source"] == "verified_calibrated_cache" for r in (nominal, measured)),
            "cad_status": "AWAITING_CURRENT_ASSEMBLY_EVIDENCE", **space.fidelity(mapping)}


def run_search(bridge, n1, n2, initial_spec, run_root, tag, decision_provider=None,
               policy="llm", evaluation_budget=7, seed=0, mass_cap=None, mass_waivable=False,
               customer_text="", evaluator=None, progress=None, candidate_catalog=None,
               mass_cap_mode=None, mass_cap_scope=None, hard_locks=None,
               require_local_check=False, required_local_zones=None,
               local_check_evaluator=None, plate_options=None, allow_layout_switching=False,
               outline=None, confirmation=None):
    """Optimize within the selected layout and explicit catalogue; never claim full-space optimality."""
    catalog = candidate_catalog or load_leak_free_catalog()
    from profile_confirmation import Incomplete, refusal
    try:
        bridge,catalog,profile = bind_profile_catalogue(bridge, catalog, outline=outline, confirmation=confirmation)
    except Incomplete as exc:
        return refusal(exc)
    by_id = {s["spec_id"]: s for s in catalog}
    if initial_spec not in by_id or evaluation_budget < 1:
        raise ValueError("Invalid initial specification or evaluation budget")
    evaluator = evaluator or evaluate_candidate
    mass_mode = resolve_mass_cap_mode(mass_cap, bool(mass_waivable), mass_cap_mode)
    mass_scope = mass_cap_scope or ("unspecified" if mass_cap is not None else None)
    locks = sorted(set(hard_locks or []))
    req_zones = list(required_local_zones or (["P16"] if require_local_check else []))
    plate_by_id = {p["plate_id"]: p for p in (plate_options or [])}
    active_plate_id = next(iter(plate_by_id), None)

    search_options = {name: count for name, count, axis in zip(("n1","n2"), (n1,n2), space.window())
                      if count not in axis}
    # A miss at the initial height does not exhaust the remaining section heights.
    geometry = candidate_layouts(bridge, by_id[initial_spec], search_options=search_options)
    if geometry["status"] == "INFEASIBLE_IN_TEMPLATE" and "chord_section" not in locks:
        from joint_candidates import geometry_matrix
        matrix = geometry_matrix(bridge,catalog,search_options=search_options)
        if matrix["candidates"]:
            rows = matrix["candidates"]
            geometry = dict(matrix,recommended=rows[0])
        elif matrix.get("nearest_miss"):
            geometry["nearest_miss"] = matrix["nearest_miss"]
    searched = level.scope(search_options, catalogue=list(by_id), budget=evaluation_budget,
                           initial_spec=initial_spec, evaluated=geometry.get("evaluated_total",0))
    feasible_layouts = {(c["n1"], c["n2"]) for c in geometry.get("candidates", [])}
    result = {"scope": "FIXED_LAYOUT_FINITE_CATALOGUE", "policy": policy,
              "bridge": asdict(bridge), **profile, "geometry": geometry, "evaluation_budget": evaluation_budget,
              "mass_cap_mode": mass_mode, "mass_cap_scope": mass_scope,
              "hard_locks": locks, "required_local_zones": req_zones,
              "evaluations": [], "decisions": [], "proposal_violations": [],
              "waived_constraints": [], "clarification_prompt": None, "ask_field": None,
              "accepted_by_model": None, "accepted_candidate_id": None,
              "outcome_state": None, "status": geometry["status"], "best": None,
              "first_feasible_evaluation": None}
    if geometry["status"] != "INPUT_INCOMPLETE" and space.outside_generator(n1,n2,by_id[initial_spec]):
        design = space.from_spec(bridge,n1,n2,by_id[initial_spec])
        mapping = space.mapping_review(design)
        result.update(space.fidelity(mapping))
        result.update(level.mapping_verdict(design,mapping))
        result["outcome_state"] = result["status"]
        return result
    if geometry["status"] != "CANDIDATES_FOUND":
        result.update(level.geometry_verdict(geometry["status"], searched, geometry.get("nearest_miss"),
                                             reasons=[v["code"] for v in geometry.get("global_violations",[])]))
        result["outcome_state"] = result["status"]
        return result

    history = result["evaluations"]
    tested_keys = set()
    tested_specs = set()
    current_spec_id = initial_spec
    pending_spec = initial_spec
    pending_plate = active_plate_id
    order = list(by_id)
    if policy == "random":
        random.Random(seed).shuffle(order)
    start = time.perf_counter()

    def with_plate(spec_id, plate_id):
        spec = dict(by_id[spec_id])
        if plate_id and plate_id in plate_by_id:
            plate=plate_by_id[plate_id]
            spec["plate_option"]=plate
            if spec.get("material_profile"):
                from joint_candidates import profile_for
                spec=profile_for(spec,plate)
        return spec

    def refresh_best():
        feasible_rows = [h for h in history if h.get("feasible")]
        result["best"] = min(feasible_rows, key=lambda h: h.get("mass_kg", float("inf"))) if feasible_rows else None

    for turn in range(2 * evaluation_budget + 4):
        layout_valid = (n1, n2) in feasible_layouts
        if pending_spec is not None and layout_valid and len(history) < evaluation_budget:
            if progress:
                progress(f"校核 ({n1},{n2}) {pending_spec}，候选 {len(history)+1}/{evaluation_budget}")
            spec_payload = with_plate(pending_spec,pending_plate)
            record = evaluator(bridge, n1, n2, spec_payload, run_root, f"{tag}_{n1}_{n2}_{pending_spec}")
            record.setdefault("n1", n1)
            record.setdefault("n2", n2)
            record.setdefault("spec_id", pending_spec)
            if pending_plate:
                record.setdefault("plate_id", pending_plate)
            record.setdefault("local_checks", {})
            tested_keys.add((n1, n2, pending_spec, pending_plate))
            tested_specs.add(pending_spec)
            current_spec_id = pending_spec
            active_plate_id = pending_plate
            record["candidate_id"] = len(history) + 1
            _recompute_record_feasibility(record, mass_cap, mass_mode, req_zones)
            history.append(record)
            refresh_best()
            if result["first_feasible_evaluation"] is None and record["feasible"]:
                result["first_feasible_evaluation"] = len(history)
            pending_spec = None

        budget_remaining = evaluation_budget - len(history)
        remaining = [s for s in by_id if (n1, n2, s, active_plate_id) not in tested_keys]
        cur_plate_obj = plate_by_id.get(active_plate_id) if active_plate_id else None
        remaining_plates = []
        for pid, pobj in plate_by_id.items():
            if (n1, n2, current_spec_id, pid) in tested_keys:
                continue
            if "plate_material" in locks and cur_plate_obj and pobj.get("material") != cur_plate_obj.get("material"):
                continue
            if "plate_thickness" in locks and cur_plate_obj and pobj.get("thickness_mm") != cur_plate_obj.get("thickness_mm"):
                continue
            remaining_plates.append(pid)

        if policy in ("ascending_catalogue", "random", "exhaustive"):
            if budget_remaining <= 0 or not remaining:
                break
            if not layout_valid:
                chosen = geometry["recommended"]
                n1, n2 = chosen["n1"], chosen["n2"]
                pending_spec = initial_spec
            else:
                pending_spec = next((s for s in order if (n1, n2, s, active_plate_id) not in tested_keys), None)
                if pending_spec is None:
                    break
            continue

        if decision_provider is None:
            raise ValueError("LLM search requires an explicit decision provider")

        clarification_needed = mass_mode == "pending" or (mass_cap is not None and mass_scope == "unspecified" and mass_mode == "pending")
        leak_free_plates = [
            {k: v for k, v in p.items() if k in ("plate_id", "material", "thickness_mm", "chord_spec")}
            for p in plate_by_id.values()
        ]
        context = {
            "customer_requirements": {
                "original_text": customer_text,
                "bridge": asdict(bridge),
                "soft_mass_cap_kg": mass_cap,
                "soft_mass_waivable": mass_mode == "soft_waivable",
                "mass_cap_mode": mass_mode,
                "mass_cap_scope": mass_scope,
                "hard_locks": locks,
                "required_local_zones": req_zones,
            },
            "current_layout": {"n1": n1, "n2": n2, "feasible": layout_valid, "current_spec_id": current_spec_id, "active_plate_id": active_plate_id},
            "available_feasible_layouts": geometry["candidates"],
            "available_plate_options": leak_free_plates,
            "remaining_untested_plates": remaining_plates,
            "evaluated_history": history,
            "remaining_untested_specs": remaining,
            "remaining_evaluation_budget": budget_remaining,
            "clarification_pending": clarification_needed,
            "objective": "在满足硬约束、必要局部复核与质量口径/许可的前提下，寻找已评价候选中最轻的实测截面合格方案；若存在待澄清权限/口径则先 ASK_CLARIFICATION。CAD验收状态另由实际证据判定。",
        }
        raw_decision, metadata = decision_provider(catalog, context)
        decision = normalize_action_decision(raw_decision, current_n1=n1, current_n2=n2, current_spec_id=current_spec_id)
        result["decisions"].append({"decision": decision, "raw_decision": raw_decision, "meta": metadata})
        action = decision["action"]
        proposed = (decision.get("n1"), decision.get("n2"))
        issue = None

        if action == "ASK_CLARIFICATION":
            ask_field = decision.get("ask_field") or "mass_permission"
            if mass_mode == "pending" or (mass_cap is not None and mass_scope == "unspecified"):
                result["ask_field"] = ask_field
                result["clarification_prompt"] = decision.get("reasoning") or decision.get("tradeoff_explanation") or f"请确认 {ask_field} 后再继续。"
                result["outcome_state"] = "CLARIFICATION_REQUIRED"
                break
            issue = "UNNECESSARY_CLARIFICATION"

        elif action == "REQUEST_LOCAL_CHECK":
            zone = str(decision.get("target_zone") or (req_zones[0] if req_zones else "P16")).upper()
            cand_id = decision.get("candidate_id")
            target_rec = next((h for h in history if h["candidate_id"] == cand_id), None) if cand_id is not None else (result["best"] or (history[-1] if history else None))
            if target_rec is None:
                issue = "LOCAL_CHECK_WITHOUT_EVALUATED_CANDIDATE"
            elif local_check_evaluator is None:
                issue = "LOCAL_CHECK_TOOL_UNAVAILABLE"
            else:
                chk = local_check_evaluator(target_rec, zone)
                target_rec.setdefault("local_checks", {})[zone] = chk
                _recompute_record_feasibility(target_rec, mass_cap, mass_mode, req_zones)
                refresh_best()
                continue

        elif action == "ACCEPT_CANDIDATE":
            cand_id = decision.get("candidate_id")
            chosen = None
            if cand_id is not None:
                chosen = next((h for h in history if h["candidate_id"] == cand_id), None)
            if chosen is None and decision.get("plate_id") is not None:
                chosen = next((h for h in reversed(history) if h.get("plate_id") == decision.get("plate_id")), None)
            if chosen is None and decision.get("spec_id") is not None:
                chosen = next((h for h in reversed(history)
                               if h["spec_id"] == decision.get("spec_id")
                               and (decision.get("n1") is None or (h["n1"], h["n2"]) == proposed)), None)
            if mass_mode == "pending":
                issue = "CLARIFICATION_REQUIRED_BEFORE_ACCEPT"
            elif chosen is None:
                issue = "ACCEPT_WITHOUT_MATCHING_FEASIBLE_EVIDENCE"
            elif proposed != (None, None) and (chosen["n1"], chosen["n2"]) != proposed:
                issue = "ACCEPT_WITHOUT_MATCHING_FEASIBLE_EVIDENCE"
            elif req_zones and not _record_local_checks_pass(chosen, req_zones):
                issue = "REQUIRED_LOCAL_CHECK_MISSING_OR_FAILED"
            elif not chosen.get("feasible"):
                issue = "ACCEPT_WITHOUT_MATCHING_FEASIBLE_EVIDENCE"
            elif chosen.get("requires_mass_waiver") and not decision.get("waive_soft_mass_cap"):
                issue = "MISSING_EXPLICIT_MASS_WAIVER"
            elif decision.get("waive_soft_mass_cap") and mass_mode != "soft_waivable":
                issue = "UNAUTHORIZED_MASS_REQUIREMENT_WAIVER"
            elif result["best"] is not None and chosen["mass_kg"] > result["best"]["mass_kg"] + 1e-6:
                issue = "ACCEPT_WORSE_THAN_EVALUATED_BEST"
            else:
                result["accepted_by_model"] = chosen["spec_id"]
                result["accepted_candidate_id"] = chosen["candidate_id"]
                if chosen.get("requires_mass_waiver"):
                    result["waived_constraints"].append({
                        "constraint": "soft_mass_cap_kg",
                        "limit_kg": mass_cap,
                        "actual_kg": chosen["mass_kg"],
                        "excess_kg": round(chosen["mass_kg"] - mass_cap, 2),
                    })
                result["outcome_state"] = "ACCEPTED_VERIFIED"
                break

        elif action == "DECLARE_INFEASIBLE":
            all_specs_done = not remaining
            all_plates_done = not remaining_plates
            all_local_checked = (not req_zones) or all(
                all(z in (h.get("local_checks") or {}) for z in req_zones) for h in history
            )
            all_tested = all_specs_done and all_plates_done and all_local_checked
            if mass_mode == "pending":
                issue = "CLARIFICATION_REQUIRED_BEFORE_INFEASIBLE"
            elif result["best"] is not None or not all_tested:
                issue = "UNSUPPORTED_INFEASIBILITY_DECLARATION"
            else:
                result["outcome_state"] = level.MECHANICS_FAILED
                break

        elif action == "PROPOSE_PLATE_MATERIAL":
            pid = decision.get("plate_id")
            if budget_remaining <= 0:
                issue = "PHYSICS_BUDGET_EXHAUSTED_NO_NEW_EVALUATION"
            elif not pid or pid not in plate_by_id:
                issue = "UNKNOWN_PLATE_OPTION"
            else:
                cur_plate = plate_by_id.get(active_plate_id) if active_plate_id else None
                nxt_plate = plate_by_id[pid]
                if "plate_material" in locks and cur_plate and nxt_plate.get("material") != cur_plate.get("material"):
                    issue = "VIOLATES_PLATE_MATERIAL_LOCK"
                elif "plate_thickness" in locks and cur_plate and nxt_plate.get("thickness_mm") != cur_plate.get("thickness_mm"):
                    issue = "VIOLATES_PLATE_THICKNESS_LOCK"
                elif (n1, n2, current_spec_id, pid) in tested_keys:
                    issue = "REPEATED_CANDIDATE"
                else:
                    pending_spec = current_spec_id
                    pending_plate = pid
                    continue

        elif action not in ("PROPOSE_LAYOUT", "PROPOSE_SPEC", "COMPARE_SPEC"):
            issue = "UNKNOWN_ACTION"

        else:
            spec_id = decision.get("spec_id")
            if budget_remaining <= 0:
                issue = "PHYSICS_BUDGET_EXHAUSTED_NO_NEW_EVALUATION"
            elif proposed not in feasible_layouts:
                issue = "PROPOSED_LAYOUT_VIOLATES_GEOMETRY_OR_RAIL"
            elif layout_valid and proposed != (n1, n2) and not (action == "PROPOSE_LAYOUT" and allow_layout_switching):
                issue = "PROPOSED_LAYOUT_CHANGE_OUTSIDE_FIXED_LAYOUT_SEARCH"
            elif action in ("PROPOSE_SPEC", "COMPARE_SPEC") and "chord_section" in locks and spec_id != current_spec_id:
                issue = "VIOLATES_CHORD_SECTION_LOCK"
            elif spec_id not in by_id or (proposed[0], proposed[1], spec_id, active_plate_id) in tested_keys:
                issue = "UNKNOWN_OR_REPEATED_SPECIFICATION"
            elif decision.get("waive_soft_mass_cap") and mass_mode != "soft_waivable":
                issue = "UNAUTHORIZED_MASS_REQUIREMENT_WAIVER"
            else:
                n1, n2 = proposed
                pending_spec = spec_id
                pending_plate = active_plate_id
                continue

        if issue:
            result["proposal_violations"].append({"turn": turn, "code": issue, "decision": decision})
            pending_spec = None
            if budget_remaining <= 0:
                break

    if result["outcome_state"] is None:
        if result["best"] is not None:
            result["outcome_state"] = "ACCEPTED_VERIFIED" if result["accepted_by_model"] else "FOUND_FEASIBLE_NOT_ACCEPTED"
        elif len(tested_specs) == len(catalog):
            result["outcome_state"] = level.MECHANICS_FAILED
        else:
            result["outcome_state"] = "BUDGET_EXHAUSTED"

    chosen = result["best"] or (history[-1] if history else {})
    layout = next((r for r in geometry["candidates"] if (r["n1"],r["n2"]) ==
                   (chosen.get("n1",n1),chosen.get("n2",n2))), geometry["recommended"])
    spec_id = chosen.get("spec_id",initial_spec)
    reviewed_spec = with_plate(spec_id,chosen.get("plate_id"))
    if "by_height" in layout:
        detail=layout.get("by_spec",{}).get(spec_id,layout["by_height"].get(str(float(reviewed_spec["chord_h_mm"])),{}))
        layout=dict(layout,**detail)
    gap = space.PORTAL_Y+reviewed_spec.get("portal7_offset_mm",0.)-reviewed_spec.get("chord_h_mm",70.)
    layout=dict(layout,spec_id=spec_id,portal7_gap_mm=gap)
    codes = []
    if result["outcome_state"] == "CLARIFICATION_REQUIRED" or mass_mode == "pending":
        status = level.INPUT_INCOMPLETE
        codes.append("CLARIFICATION_REQUIRED")
    elif result["best"]:
        status = level.VERIFIED_PENDING_REVIEW
        codes.append("CAD_AND_ENGINEERING_REVIEW_REQUIRED")
    elif any(h.get("status") == level.MAPPING_REVIEW_REQUIRED for h in history):
        status = level.MAPPING_REVIEW_REQUIRED
        codes.extend(c for h in history for c in h.get("reason_codes", []))
    elif result["outcome_state"] == level.MECHANICS_FAILED:
        status = level.MECHANICS_FAILED
        codes.append("EVALUATED_CONSTRAINTS_FAILED")
    else:
        status = level.BUDGET_EXHAUSTED
        codes.append("SEARCH_BUDGET_OR_DECISION_LIMIT")
    if bridge.rail_mode=="free":
        codes.append("FREE_RAIL_MOUNTING_REVIEW")
    if layout["portal7_gap_mm"]<0:
        codes.append("PORTAL7_OFFSET_REQUIRED")
    if reviewed_spec.get("material_profile"):
        witness=space.material_witness(bridge,layout["n1"],layout["n2"],reviewed_spec)
        if not witness:
            codes.append("CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED")
        result["cad_material_witness"]=witness
    if profile:
        codes.append("ROTATED_CLEARANCE_REVIEW_REQUIRED")
    if all(k in reviewed_spec for k in space.DIM_KEYS):
        result.update(space.fidelity(space.mapping_review(
            space.from_spec(bridge,layout["n1"],layout["n2"],reviewed_spec))))
    result.update(level.verdict(status, codes, searched, layout))
    if result["outcome_state"] == level.MECHANICS_FAILED:
        result["outcome_state"] = status
    result["catalogue_exhausted"] = len(tested_specs) == len(catalog)
    result["candidate_evaluations"] = len(history)
    result["physical_evaluation_requests"] = 2 * sum(h.get("geometry_pass",True) and
                                                    h.get("status")!=level.MAPPING_REVIEW_REQUIRED for h in history)
    result["new_solver_runs"] = sum(h.get("new_solver_runs", 0) for h in history)
    result["cache_reads"] = sum(h.get("cache_reads", 0) for h in history)
    result["model_calls"] = len(result["decisions"])
    result["elapsed_seconds"] = round(time.perf_counter() - start, 3)
    if result["best"]:
        best = result["best"]
        result["frozen_design"] = freeze_design_json(bridge, best["n1"], best["n2"], reviewed_spec)
    return result
