"""Level C verdicts. Geometry, mapping readiness and solver evidence are separate."""
from design_space_contract import SEARCH, window

INPUT_INCOMPLETE = "INPUT_INCOMPLETE"
GEOMETRY_INFEASIBLE_WITHIN_SCOPE = "GEOMETRY_INFEASIBLE_WITHIN_SCOPE"
MAPPING_REVIEW_REQUIRED = "MAPPING_REVIEW_REQUIRED"
MECHANICS_FAILED = "MECHANICS_FAILED"
BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
VERIFIED_PENDING_REVIEW = "VERIFIED_PENDING_REVIEW"
STATES = (INPUT_INCOMPLETE, GEOMETRY_INFEASIBLE_WITHIN_SCOPE, MAPPING_REVIEW_REQUIRED,
          MECHANICS_FAILED, BUDGET_EXHAUSTED, VERIFIED_PENDING_REVIEW)


def scope(options=None, **extra):
    opts = options or {}
    a, b = window(opts)
    return dict(n1=[a.start, a.stop-1], n2=[b.start, b.stop-1],
                family=opts.get("topology_tag", SEARCH["topology_tags"][0]),
                **extra)


def witness(row):
    if not row:
        return None
    side = row.get("critical_side", "right")
    local = row.get("sides", {}).get(side, {})
    point = local.get("bridge_pt", row.get("clearance_point_bridge_mm"))
    if point is not None:
        point = [(-1 if side == "left" else 1)*point[0], point[1]]
    return dict(n1=row["n1"], n2=row["n2"], spec=row.get("spec", row.get("spec_id")),
                **({"custom_outer_flat_mm":row["custom_outer_flat_mm"],"topology_tag":"custom_outer_flat"}
                   if row.get("custom_outer_flat_mm") else {}),
                arm_delta_mm=row.get("arm_mm", row.get("arm_delta_mm", 0.)),
                rail_gauge_mm=row.get("rail_mm", row.get("rail_gauge_mm")),
                min_clearance_mm=row.get("clearance_mm", row.get("min_clearance_mm")),
                critical_side=side, critical_bridge_xy_mm=point,
                critical_object=local.get("critical", "gap"),
                **{k:local[k] for k in ("contour","contour_id","component","rail_support") if k in local},
                axis="hanger_midpoint_P35_top_mm", worst_reach_mm=row.get("worst_reach_mm"),
                errors=row.get("errors", row.get("violations", [])))


def suggestions(row, codes):
    actions = []
    for issue in (row or {}).get("errors", (row or {}).get("violations", [])):
        code = issue["code"]
        side = issue.get("side")
        amount = issue.get("excess_mm", issue.get("violation_mm"))
        if amount is None:
            continue
        action = dict(constraint=code, side=side, deficit_mm=amount)
        if code == "tower":
            outward = row["sides"][side]["tower_edge_mm"] < 0
            action.update(action="CUSTOM_OUTER_FLAT" if outward else "SHORTEN_OUTER_PROJECTION",
                          horizontal_change_mm=amount if outward else -amount)
        elif code == "height":
            action.update(action="REVIEW_TOWER_BASE_OR_CHANGE_FAMILY", minimum_vertical_change_mm=amount)
        elif code == "reach":
            action.update(action="ADD_ACCESS_OR_CHANGE_FAMILY", extra_coverage_mm=amount)
        elif code in ("gap", "obstacle"):
            action.update(action="REPOSITION_AND_RECHECK_CLEARANCE", minimum_gain_mm=amount)
        elif code == "rail":
            mount = row.get("sides",{}).get(side,{}).get("rail_support")
            if mount:
                left,right=mount["edge_distances_mm"]
                action.update(action="CHECK_DECLARED_RAIL_FACE",support=mount,
                              delta_x_mm=amount if left<right else -amount)
            else:
                action.update(action="CHECK_INBOARD_MOUNT", inward_mm=amount)
        else:
            action.update(action="REVIEW_CONSTRAINT")
        actions.append(action)
    if "FREE_RAIL_MOUNTING_REVIEW" in codes:
        actions.append(dict(action="VERIFY_HANGER_AND_STIFFENER", gauge_mm=(row or {}).get("rail_mm",
                            (row or {}).get("rail_gauge_mm")), required_edge_margin_mm=SEARCH["rail_margin_mm"]))
    if "PORTAL7_OFFSET_REQUIRED" in codes and row and "portal7_gap_mm" in row:
        from portal_interface import offset_for
        from design_space_contract import PORTAL_Y
        needed=max(0.,-row["portal7_gap_mm"])
        actions.append(dict(action="OFFSET_PORTAL7", minimum_offset_mm=needed,
                            design_offset_mm=offset_for(PORTAL_Y+row.get("portal7_offset_mm",0.)+needed)))
    if "LANDING_RADIUS_REVIEW" in codes and row:
        actions.append(dict(action="VERIFY_LANDING_TARGET",
                            minimum_radial_gain_mm=-row["radial_margin_mm"]))
    if "GAUGE_CONFIRMATION" in codes and row:
        actions.append(dict(action="CONFIRM_EXACT_GAUGE", model_gauge_mm=row.get("rail_mm", row.get("rail_gauge_mm"))))
    if row and not actions:
        actions.append(dict(action="CHECK_MAPPING_AND_EVIDENCE", n1=row["n1"], n2=row["n2"],
                            arm_delta_mm=row.get("arm_mm", row.get("arm_delta_mm", 0.))))
    return actions


def verdict(status, codes, searched_scope, row=None, actions=None):
    if status not in STATES:
        raise ValueError("Unknown level C state")
    reasons = list(dict.fromkeys(codes))
    if actions is None:
        actions = suggestions(row, reasons)
        if status == BUDGET_EXHAUSTED and searched_scope.get("budget"):
            actions.append(dict(action="INCREASE_OR_PARTITION_BUDGET", next_budget=searched_scope["budget"]+1))
        if not actions:
            actions.append(dict(action="CHECK_INPUT_AND_SEARCH_SCOPE"))
    return dict(status=status, reason_codes=reasons, physical_infeasibility_proved=False,
                searched_scope=searched_scope, nearest_candidate=witness(row),
                relaxation_suggestions=actions, engineering_release=False)


def geometry_verdict(phase, searched_scope, row=None, mapping=None, reasons=()):
    codes = list(reasons)
    if phase in ("INPUT_INCOMPLETE", "INPUT_REQUIRED", "CLARIFICATION_REQUIRED", "LOCK_CONFLICT"):
        return verdict(INPUT_INCOMPLETE, codes or [phase], searched_scope, row,
                       [dict(action="COMPLETE_OR_RESOLVE_INPUTS", fields=codes)])
    if phase == BUDGET_EXHAUSTED:
        return verdict(BUDGET_EXHAUSTED, codes or ["SEARCH_WINDOW_BUDGET"], searched_scope, row,
                       [dict(action="PARTITION_SEARCH_WINDOW", budget=searched_scope.get("budget"))])
    if phase in ("NO_LAYOUT", "INFEASIBLE_IN_TEMPLATE"):
        codes += [e["code"].upper() for e in (row or {}).get("errors", (row or {}).get("violations", []))]
        return verdict(GEOMETRY_INFEASIBLE_WITHIN_SCOPE, codes or ["NO_MATCH_IN_WINDOW"], searched_scope, row)
    if mapping:
        codes += mapping["reason_codes"]
        if row:
            row = dict(row, portal7_gap_mm=mapping["portal7_gap_mm"])
    if phase == "LAYOUT_REVIEW":
        codes.append("LANDING_RADIUS_REVIEW")
    if phase == "OUT_OF_SCOPE":
        codes.append("TEMPLATE_SCOPE_REVIEW")
    return verdict(MAPPING_REVIEW_REQUIRED, codes or ["NATIVE_AND_MECHANICS_EVIDENCE_REQUIRED"], searched_scope, row)


def loaded_verdict(envelope, structural_ok):
    """Decide only for the frozen layout and load set, never a release."""
    point = envelope["minimum"]
    scope = dict(evaluated=1, steps=list(envelope["by_step"]), phase="loaded_3d")
    if envelope["required_mm"] is None:
        state, reason, action = INPUT_INCOMPLETE, "CLEARANCE_LIMIT_REQUIRED", "SPECIFY_CLEARANCE"
    elif envelope["deficit_mm"] > 0:
        state, reason = GEOMETRY_INFEASIBLE_WITHIN_SCOPE, "LOADED_CLEARANCE_DEFICIT"
        action = "REVIEW_OBSTACLE_OR_REDESIGN_LAYOUT"
    elif not envelope["ok"]:
        state, reason, action = MAPPING_REVIEW_REQUIRED, "TRACE_TOLERANCE", "REFINE_CLEARANCE"
    elif not structural_ok:
        state, reason, action = MECHANICS_FAILED, "STATIC_CHECK_FAILED", "REVIEW_STATIC_CHECKS"
    else:
        state, reason, action = VERIFIED_PENDING_REVIEW, "STATIC_SCOPE_ONLY", "REVIEW_CONNECTIONS_AND_ACCESS"
    decision = verdict(state, [reason], scope, actions=[dict(action=action)])
    return dict(decision, control=point, required_mm=envelope["required_mm"],
                signed_clearance_mm=point["clearance_mm"], signed_margin_mm=envelope["signed_margin_mm"],
                deficit_mm=envelope["deficit_mm"], whole_vehicle_verified=False)


def attach(result, decision):
    """Keep desktop phase tokens for old controllers while exposing one Level C contract."""
    result["level_c"] = decision
    result.update({k: v for k, v in decision.items() if k != "status"})
    return result


def mapping_verdict(design, mapping):
    """Return a structured refusal even for a single locked command-line request."""
    from bridge_design import car_for, norm_request, score_geometry, section_geometry
    a, b = design["n1"], design["n2"]
    arm = design.get("arm_delta_mm", 0.)
    delta = design.get("fixed_span", {}).get("inner_delta_mm", 0.)
    row = dict(n1=a, n2=b, arm_mm=arm, inner_delta_mm=delta, rail_mm=1050*a+2*delta,
               **{k:design[k] for k in ("custom_outer_flat_mm","portal7_offset_mm") if k in design})
    try:
        req = norm_request(dict(bridge=design["bridge"], outline=design.get("outline")))
        car = car_for(row, chord_h_mm=design["chord_mm"][1])
        row.update(score_geometry(req, section_geometry(req["bridge"], req.get("outline")), car))
    except (ValueError, TypeError, KeyError, ArithmeticError):
        # Dry registration permits a partial bridge. Never invent a clearance for it.
        row.update(clearance_mm=None, critical_side=None)
    searched = scope(design, arm_delta_mm=arm, chord_mm=design["chord_mm"], evaluated=int("sides" in row))
    return geometry_verdict("ANALYSIS_ONLY", searched, row, mapping)


class MappingRequired(ValueError):
    def __init__(self, design, mapping):
        import json
        self.decision = mapping_verdict(design, mapping)
        super().__init__(json.dumps(self.decision, ensure_ascii=False, allow_nan=False))


def miss_key(row):
    errors = row.get("errors", row.get("violations", []))
    return (any(e["code"].startswith(("RAIL_GAUGE", "GAUGE_")) for e in errors),
            max((e.get("excess_mm", e.get("violation_mm", 0.)) for e in errors), default=0.),
            len(errors))


def joint_verdict(result, searched, specs, bridge):
    from design_space_contract import PORTAL_Y
    geom, state = result["geometry"], result["outcome_state"]
    if not geom.get("candidates"):
        return geometry_verdict(geom["status"], searched, geom.get("nearest_miss"))
    record = result["best"] or next(reversed(result["evaluations"]), None)
    if record:
        nearest = dict(record["geometry_review"], n1=record["n1"], n2=record["n2"],
                       spec_id=record["spec_id"], rail_gauge_mm=1050*record["n1"]+2*record["inner_delta_mm"])
    else:
        c = geom["candidates"][0]
        nearest = dict(next(iter(c["by_height"].values())), n1=c["n1"], n2=c["n2"], rail_gauge_mm=c["rail_gauge_mm"])
    codes = [state]
    if state == "CLARIFICATION_REQUIRED" and result.get("ask_field") not in ("cad_scope","portal"):
        status = INPUT_INCOMPLETE
    elif state in ("ACCEPTED_VERIFIED","FOUND_FEASIBLE_NOT_ACCEPTED"):
        status = VERIFIED_PENDING_REVIEW
    elif state == "EXHAUSTED_FINITE_CATALOGUE" and record:
        status = MECHANICS_FAILED
    elif state in ("SEARCH_LIMIT_REACHED","STOPPED_WITHOUT_ACCEPTANCE"):
        status = BUDGET_EXHAUSTED
    else:
        status = MAPPING_REVIEW_REQUIRED
    if record:
        item = specs[record["spec_id"]]
        nearest["portal7_gap_mm"] = PORTAL_Y+item.get("portal7_offset_mm",0.)-item["chord_h_mm"]
        if nearest["portal7_gap_mm"] < 0:
            codes.append("PORTAL7_OFFSET_REQUIRED")
        if item.get("material_profile") and not record.get("cad_material_witness"):
            codes.append("CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED")
    if bridge.rail_mode == "free":
        codes.append("FREE_RAIL_MOUNTING_REVIEW")
    return verdict(status, codes, searched, nearest)
