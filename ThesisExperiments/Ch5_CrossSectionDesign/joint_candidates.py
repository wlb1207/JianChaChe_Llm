"""Enumerate geometry separately for each section height. No FE labels in proposal context."""
from dataclasses import asdict
import json
from pathlib import Path

from fixed_span import fixed_delta
import design_space_contract as space
import design_status as level
from section_materials import normalize_profile
from llm_closed_loop_engine import freeze_design_json


def attach_desktop_geometry_reviews(view, layouts, evaluated):
    """Only numerical evidence from checked layouts. No CAD paths or FE labels."""
    by_layout = {(c["n1"], c["n2"]): c["by_height"] for c in layouts}
    def compact(info):
        boarding = info.get("boarding_review", {})
        return dict(landing_proxy=boarding.get("proxy_state", "UNKNOWN"),
                    radial_margin_mm=boarding.get("radial_margin_mm"),
                    inspect_distance_mm=round(info["worst_reach_mm"], 4) if "worst_reach_mm" in info else None,
                    near_clearance_limit=info.get("review_near_clearance_limit"),
                    review_codes=[x["code"] for x in info.get("advisories", [])])
    for layout in view.get("layout_information", []):
        data = by_layout[(layout["n1"], layout["n2"])]
        for height, geometry in layout["margins_by_height"].items():
            geometry.update(compact(data[height]))
            if ((layout["n1"],layout["n2"],layout.get("gauge")) == (4,5,4200)
                    and float(height) in (70.,80.,85.,100.)):
                geometry["reference_portal_projection_mm"] = dict(
                    fixed=space.PORTAL_Y-float(height), moving=space.PORTAL_Y+20.-float(height),
                    basis="unmodified portal 7 and chord 34; signed vertical gap only; zero needs review")
    # CAD evidence on the standard (4,5) research copy only. Do not classify
    # different widths, gauges or altered portal joints by extrapolation.
    examples = []
    scope = {(r["n1"],r["n2"],r["rail_gauge_mm"]) for r in layouts}
    if (4,5,4200) in scope:
        for key, spec in view.get("sections", {}).items():
            dims = tuple(spec.get(k) for k in ("chord_b_mm","chord_h_mm","chord_t_mm","web_t_mm","col70_t_mm"))
            if dims == (80,100,6,6,6) and not spec.get("portal7_offset_mm"):
                examples.append(dict(n1=4, n2=5, gauge_mm=4200, spec=key,
                    state="REFERENCE_PORTAL_CONFLICT", pairs=4, vertical_envelope_overlap_mm=15,
                    components="fixed portal 7 / lower chord 34",
                    scope="unchanged reference joint only; check actual CAD before any release"))
    if examples:
        view["reference_assembly_conflicts"] = examples
    from portal_interface import projected_gaps
    for spec in view.get("sections",{}).values():
        if offset:=spec.get("portal7_offset_mm"):
            fixed,moving=projected_gaps(spec["chord_h_mm"],offset)
            spec["linked_portal_projection_mm"]=dict(fixed=fixed,moving=moving,
                scope="section envelope only, verify saved faces and seat before acceptance")
    view["boarding_review"] = dict(
        status="PENDING", target="DECK_OUTER_CORNER_PROXY", whole_vehicle_verified=False,
        basis="Reference hinge and P16 geometry. Actual landing, sweep, bearing and lock unknown.",
        evaluated=[dict(candidate_id=r["candidate_id"], n1=r["n1"], n2=r["n2"], spec=r["spec_id"],
                        **compact(r["geometry_review"])) for r in evaluated if "geometry_review" in r])


def geometry_matrix(bridge, catalog, *, compensation=True, seed_only=False, search_options=None):
    from design_search import bind_profile_catalogue
    from profile_confirmation import Incomplete, refusal
    try:
        bridge,catalog,profile = bind_profile_catalogue(bridge, catalog)
    except Incomplete as exc:
        return dict(refusal(exc),candidates=[],evaluated_total=0,geometry_pair_count=0)
    return _geometry_matrix(bridge,catalog,profile,compensation,seed_only,search_options)


def _geometry_matrix(bridge, catalog, profile, compensation, seed_only, search_options):
    from design_search import candidate_layouts
    heights = {}
    nearest = []
    layouts = {}
    seed = None
    if seed_only:
        base = candidate_layouts(bridge,dict(profile,chord_h_mm=70.),
                                 compensation=compensation,search_options=search_options)
        if base["status"]=="INPUT_INCOMPLETE":
            return base
        seed = {(r["n1"],r["n2"]) for r in base["candidates"]}
    for spec in catalog:
        h = spec["chord_h_mm"]
        key = (h, spec.get("arm_delta_mm", 0.), spec.get("custom_outer_flat_mm", 0.),
               spec.get("portal7_offset_mm",0.))
        if key not in heights:
            heights[key] = candidate_layouts(bridge, spec, compensation=compensation, search_options=search_options)
            if heights[key].get("nearest_miss"):
                nearest.append(dict(heights[key]["nearest_miss"], spec_id=spec["spec_id"]))
        result = heights[key]
        if result["status"] == "INPUT_INCOMPLETE":
            return result
        for c in result["candidates"]:
            key = c["n1"],c["n2"]
            if seed is not None and key not in seed:
                continue
            row = layouts.setdefault(key,dict(n1=key[0],n2=key[1],rail_gauge_mm=c["rail_gauge_mm"],
                compatible_specs=[],by_height={},by_spec={},fixed_span=c["fixed_span"]))
            row["compatible_specs"].append(spec["spec_id"])
            row["by_spec"][spec["spec_id"]] = {k:v for k,v in c.items() if k in
                ("min_clearance_mm","clearance_point_bridge_mm","critical_side","arm_delta_mm","custom_outer_flat_mm",
                 "portal7_offset_mm","tower_edge_gap_mm","platform_minus_deck_y_mm","advisories",
                 "boarding_review","review_near_clearance_limit","worst_reach_mm","sides")}
            row["by_height"].setdefault(str(float(h)),row["by_spec"][spec["spec_id"]])
    return dict(status="CANDIDATES_FOUND" if layouts else "INFEASIBLE_IN_TEMPLATE",
                nearest_miss=min(nearest, key=level.miss_key, default=None),
                candidates=list(layouts.values()),heights_mm=list(dict.fromkeys(k[0] for k in heights)),
                geometry_pair_count=sum(len(c["compatible_specs"]) for c in layouts.values()),
                scope="analytical screening only; verify assembly, access and FE independently")


def profile_for(spec, plate):
    item = dict(spec)
    if plate and plate["plate_id"] != "CURRENT":
        profile = dict(item["material_profile"])
        profile.pop("cards_sha256",None)
        profile.update(plate=plate["material"],plate_mm=plate["plate_mm"],p16_mm=plate.get("p16_mm"))
        item["material_profile"]=normalize_profile(profile)
    return item


def plate_choices(profile, alternatives=()):
    original=profile or {"plate":"Q355B","plate_mm":[4.,4.,4.]}
    def row(key,m,sizes):
        return dict(plate_id=key,material=m,plate_mm=sizes,thickness_mm=sizes[1])
    result=[row("CURRENT",original["plate"],original["plate_mm"])]
    result[0]["p16_mm"]=original.get("p16_mm",original["plate_mm"][1])
    if profile:
        mid,inc,kick=profile["plate_mm"]
        for value in (4.,5.,6.):
            if value!=inc:
                result.append(row(f"INC{int(value)}",profile["plate"],[mid,value,kick]))
            if value!=result[0]["p16_mm"] and value>=inc:
                result.append(dict(row(f"P16T{int(value)}",profile["plate"],[mid,inc,kick]),p16_mm=value))
        for i,code in enumerate(alternatives):
            if code!=profile["plate"]:
                opt=dict(row(f"MAT{i}",code,[mid,inc,kick]),p16_mm=result[0]["p16_mm"])
                profile_for(dict(material_profile=profile),opt)
                result.append(opt)
    return result


def make_checker(workdir,tag):
    cache={}
    def check(rec,zone):
        from build_parametric_apdl import ApdlDesignParams
        from joint_footprint import run_footprint
        key=rec["candidate_id"]
        if key not in cache:
            data=json.loads(Path(rec["apdl_measured_webs"]["audit_path"]).read_bytes())
            params=ApdlDesignParams(**data["params"])
            if not params.measured_web_override or (params.n1,params.n2)!=(rec["n1"],rec["n2"]):
                raise ValueError("Unmatched local FE record")
            cache[key]=run_footprint(params,workdir/f"{tag}_patch_{key}")
        return cache[key][zone]
    return check


def run_joint_search(bridge,n1,n2,initial_spec,run_root,tag,decision_provider,
                     *,candidate_catalog,evaluation_budget=7,mass_cap=None,mass_cap_mode=None,
                     mass_cap_scope=None,hard_locks=(),mass_waivable=False,customer_text="",progress=None,
                     require_local_check=False,required_local_zones=None,plate_options=None,evaluator=None,
                     local_check_evaluator=None,freeze=freeze_design_json,autonomous=False,
                     decision_budget=None,eligible_tuples=None,goal="repair",desktop_guard=False,
                     evidence_store=None,objective="mass",fixed_min_mm=None,landing_required=False,replay_only=False,
                     require_cad_copy=False,revision_budget=None,hard_lock_values=None,knowledge_stores=(),
                     surrogate_hints=None):
    from design_memory import (ZONES, choose, recheck, annotate_view, check_memory_action, numeric)
    guarded = autonomous and desktop_guard
    if evidence_store is not None and not guarded:
        raise ValueError("Evidence memory requires desktop guards")
    if objective not in ("mass","edits","clearance"):
        raise ValueError("Unknown preference")
    if fixed_min_mm is not None and (not numeric(fixed_min_mm) or fixed_min_mm < 0):
        raise ValueError("Invalid fixed portal clearance")
    from decision_v4 import build_view, interpret, decision_effect, checked_relaxation
    if goal not in ("lighten","repair"):raise ValueError("Unsupported objective")
    from closed_loop_protocol import (BudgetLedger, budget_exhausted, clean_route, validate_hard_locks,
                                      validate_topology_proposal,
                                      HARD_LOCK_FIELDS, INPUT_INCOMPLETE, BUDGET_EXHAUSTED)
    if type(evaluation_budget) is not int:
        raise ValueError("Invalid candidate budget")
    turns=2*evaluation_budget+4 if decision_budget is None else decision_budget
    if revision_budget is None:
        revision_budget=max(0, evaluation_budget-1)
    ledger=BudgetLedger(turns,evaluation_budget,revision_budget)
    from design_search import (bind_profile_catalogue,evaluate_candidate,resolve_mass_cap_mode,
                               _recompute_record_feasibility,normalize_action_decision)
    from profile_confirmation import Incomplete, refusal
    try:
        bridge,candidate_catalog,profile=bind_profile_catalogue(bridge,candidate_catalog)
    except Incomplete as exc:
        return dict(refusal(exc),evaluations=[],candidate_evaluations=0,model_calls=0,new_solver_runs=0)
    specs={s["spec_id"]:s for s in candidate_catalog}
    initial=specs[initial_spec]
    locks=set(str(k).lower() for k in hard_locks or ())
    explicit=hard_lock_values if hard_lock_values is not None else (hard_locks if isinstance(hard_locks,dict) else {})
    if (not isinstance(explicit,dict) or not isinstance(explicit.get("locked_values",{}),dict)
            or not isinstance(explicit.get("fields",[]),(list,tuple))
            or not all(isinstance(x,str) for x in explicit.get("fields",[]))
            or "locked_values" in explicit and set(explicit)-{"fields","locked_values"}):
        return dict(status=INPUT_INCOMPLETE,outcome_state=INPUT_INCOMPLETE,error_code=INPUT_INCOMPLETE,
                    layer="C",engineering_release=False,evaluations=[],candidate_evaluations=0,model_calls=0,new_solver_runs=0)
    limits=dict(explicit.get("locked_values",explicit))
    if "locked_values" in explicit and not set(explicit.get("fields",[])) <= limits.keys():
        return dict(status=INPUT_INCOMPLETE,outcome_state=INPUT_INCOMPLETE,error_code=INPUT_INCOMPLETE,
                    layer="C",engineering_release=False,evaluations=[],candidate_evaluations=0,model_calls=0,new_solver_runs=0)
    profile0=initial.get("material_profile") or {}
    inferred=dict(n1=n1,n2=n2,rail_gauge=bridge.rail_gauge_mm if bridge.rail_mode=="fixed" else 1050*n1,
                  truss_material=profile0.get("truss","Q355B"),plate_material=profile0.get("plate","Q355B"),
                  min_clearance_mm=bridge.min_clearance_mm,mass_cap_hard=mass_cap)
    for field in set(HARD_LOCK_FIELDS) & (locks | set(explicit.get("fields",()))):
        limits.setdefault(field,inferred.get(field))
    if bridge.rail_mode=="fixed":
        limits.setdefault("rail_gauge",bridge.rail_gauge_mm)
    def checked_design(a,b,item):
        d=space.from_spec(bridge,a,b,item)
        material=item.get("material_profile") or {}
        d.update(rail_gauge=1050*a+2*d["fixed_span"]["inner_delta_mm"],
                 truss_material=material.get("truss","Q355B"),plate_material=material.get("plate","Q355B"),
                 arm_angle_deg=item.get("arm_angle_deg",31.890791801845708))
        if bridge.rail_mode!="fixed":
            d["bridge"]["rail_gauge_mm"]=d["rail_gauge"]
        if "mass_kg" in item:
            d["mass_kg"]=item["mass_kg"]
        return d
    def lock_error(checked):
        code=checked["error_code"]
        return dict(status=code,outcome_state=code,layer="C",error_code=code,hard_lock=checked,
                    level_c=dict(status=code,engineering_release=False),
                    evaluations=[],candidate_evaluations=0,model_calls=0,new_solver_runs=0,
                    budget=ledger.snapshot(remaining_candidates=0),engineering_release=False)
    initial_check=validate_hard_locks(checked_design(n1,n2,initial),limits)
    if not initial_check["ok"]:
        return lock_error(initial_check)
    mode=resolve_mass_cap_mode(mass_cap,mass_waivable,mass_cap_mode)
    zones=list(dict.fromkeys(required_local_zones or (["P11","P16","P18"] if require_local_check else [])))
    if evidence_store is not None:
        zones=list(ZONES)
    if set(zones)-{"P11","P16","P18"}:raise ValueError("Unsupported footprint")
    if mass_cap is not None:
        import math
        if type(mass_cap) not in (float,int) or not math.isfinite(mass_cap) or mass_cap<=0:
            raise ValueError("Invalid mass limit")
    search_options = {k:x for k,x,axis in zip(("n1","n2"),(n1,n2),space.window()) if x not in axis}
    geom=_geometry_matrix(bridge,candidate_catalog,profile,True,False,search_options)
    searched=level.scope(search_options,catalogue=list(specs),budget=evaluation_budget,hard_locks=sorted(locks))
    rows=[]; errors=[]; decisions=[]
    keys=[]; tested=set(); rejected_locks={}
    def in_flight():
        if not rows:
            return None
        return result["best"] or min(rows,key=lambda r:(not r.get("mechanics_pass",False),
                                                        len(r.get("review_issues",[])),r.get("mass_kg",float("inf"))))
    def exhausted():
        data=budget_exhausted(ledger,remaining_candidates=len(keys)-len(tested),best_in_flight=in_flight())
        return end(BUDGET_EXHAUSTED,layer="C",error_code=BUDGET_EXHAUSTED,
                   evaluated_count=data["evaluated_count"],budget=data["budget"])
    result=dict(scope="JOINT_RESEARCH_SCREENING",geometry=geom,evaluations=rows,decisions=decisions,
                mass_cap_mode=mode,mass_cap_scope=mass_cap_scope,hard_locks=sorted(locks),
                required_local_zones=zones,proposal_violations=errors,waived_constraints=[],
                best=None,accepted_candidate_id=None,accepted_by_model=None,first_feasible_evaluation=None,
                 evaluation_budget=evaluation_budget,whole_vehicle_verified=False,decision_budget=turns,
                 revision_budget=revision_budget,goal=goal,effects=[],autonomous=autonomous)
    result["design_memory"]=dict(restored=0, discarded=0, objective=objective,
                                 fixed_min_mm=fixed_min_mm,landing_required=landing_required)
    def end(state,**kw):
        result["design_memory"].update(
            restored=sum(bool(r.get("memory_reused")) for r in rows),
            discarded=evidence_store.discarded if evidence_store else 0,
            newly_evaluated=sum(not r.get("memory_reused") for r in rows),
            states=[dict(id=r["candidate_id"],eligible=r["feasible"],issues=r.get("review_issues",[]),
                         from_memory=bool(r.get("memory_reused"))) for r in rows])
        result.update(outcome_state=state,status=state,model_calls=len(decisions),candidate_evaluations=len(rows),
            new_solver_runs=sum(r.get("new_solver_runs",0) for r in rows),
            cache_reads=sum(r.get("cache_reads",0) for r in rows),
            local_check_batches=sum(bool(r["local_checks"]) and not r.get("memory_reused") for r in rows),**kw)
        record=result["best"] or next(reversed(rows),None)
        if state in ("APDL_CONCEPT_PROPOSAL", "CLARIFICATION_REQUIRED") and (
                "concept_result" in result or "constraint_relaxation_proposal" in result):
            result.update(cad_verified=False, cad_verified_domain=False, engineering_release=False,
                          best=None, accepted_candidate_id=None, accepted_by_model=None)
        elif record and "cad_backend" in record:
            result.update({k:record[k] for k in ("cad_backend","fidelity_tier","cad_verified","cad_parameter_witness")})
        result.setdefault("budget",ledger.snapshot(remaining_candidates=len(keys)-len(tested),best_in_flight=in_flight()))
        decision=level.joint_verdict(result,searched,specs,bridge)
        if (state in (BUDGET_EXHAUSTED,INPUT_INCOMPLETE,"APDL_CONCEPT_PROPOSAL")
                or "constraint_relaxation_proposal" in result or state.startswith("HARD_LOCK_VIOLATION:")):
            decision.update(status=state,reason_codes=[state],engineering_release=False)
        return level.attach(result,decision)
    if geom["status"]=="INPUT_INCOMPLETE":
        prompt=geom.get("message") or "；".join(m["prompt"] for m in geom["missing_fields"])
        return end("CLARIFICATION_REQUIRED",clarification_prompt=prompt)
    if space.outside_generator(n1,n2,initial):
        # The evidence cache resolves APDL parameters. Reject unmapped inputs before lookup.
        design=space.from_spec(bridge,n1,n2,initial)
        decision=level.mapping_verdict(design,space.mapping_review(design))
        return level.attach(end(level.MAPPING_REVIEW_REQUIRED),decision)
    if mode=="pending" or mass_cap is not None and (mass_cap_scope!="suspended_model" or mode=="none"
            or mode=="soft_waivable" and not mass_waivable):
        return end("CLARIFICATION_REQUIRED",ask_field="mass_scope_or_permission",
                   clarification_prompt="当前仅有悬挂结构质量。请明确该口径的限值及让步权限，整机限重须补充行走机构等质量证据。")
    if landing_required:
        return end("CLARIFICATION_REQUIRED",ask_field="landing",
                   clarification_prompt="已要求确认实际登临。需要现场驻车落点、翻板开度和支承记录，参考投影不能代替实测。")
    plates=plate_options or plate_choices(initial.get("material_profile"))
    base=plates[0]
    allowed={p["plate_id"]:p for p in plates
        if ("plate_material" not in locks or p["material"]==base["material"])
        and ("plate_thickness" not in locks or (p["plate_mm"]==base["plate_mm"] and p.get("p16_mm")==base.get("p16_mm")))}
    from section_library import section_screen
    from collections import Counter
    excluded_sections=Counter()
    screened_sections={}
    unknown_portal=False
    for c in geom["candidates"]:
        a,b=c["n1"],c["n2"]
        if (("layout" in locks or "n1" in locks) and n1!=a or
            ("layout" in locks or "n2" in locks) and n2!=b or
            "rail_gauge" in locks and bridge.rail_mode=="free" and n1!=a):continue
        for s in c["compatible_specs"]:
            if "chord_section" in locks and s!=initial_spec:continue
            for p,plate in allowed.items():
                if specs[s].get("require_section_screen"):
                    if (s,p) not in screened_sections:
                        item=profile_for(specs[s],plate)
                        screened_sections[s,p]=section_screen(tuple(item[k] for k in space.DIM_KEYS),
                                   item.get("material_profile"),offset_mm=item.get("portal7_offset_mm",0.))
                    issues=screened_sections[s,p]["search_blockers"]
                    if issues:
                        excluded_sections.update(issues)
                        continue
                if guarded and fixed_min_mm is not None:
                    item=profile_for(specs[s],plate)
                    height=item["chord_h_mm"]
                    offset=item.get("portal7_offset_mm",0.)
                    known=(a,b,c["rail_gauge_mm"])==(4,5,4200) and height in (70,80,85,100)
                    if offset:
                        known=bool(space.cad_record(a,b,fixed_delta(a,b,bridge),item.get("arm_delta_mm",0.),
                            tuple(item[k] for k in space.DIM_KEYS),item.get("material_profile"),
                            item.get("topology_tag",space.DEFAULT_TAG),offset))
                    if not known:
                        unknown_portal=True
                        continue
                    if space.PORTAL_Y+offset-height < fixed_min_mm:
                        continue
                proposal=checked_design(a,b,profile_for(specs[s],plate))
                checked=validate_hard_locks(proposal,limits)
                if not checked["ok"]:
                    rejected_locks[a,b,s,p]=checked
                    excluded_sections.update([checked["error_code"]])
                    continue
                keys.append((a,b,s,p))
    if screened_sections:
        result["section_screen"]=dict(exclusions=dict(excluded_sections),
            profiles=[dict(spec_id=s,plate_id=p,**review) for (s,p),review in screened_sections.items()])
    if require_cad_copy and keys:
        from adaptive_layout import SPEC_KEYS, cad_limits
        screened=[]; limitations=Counter()
        for a,b,s,p in keys:
            item=profile_for(specs[s],allowed[p])
            blockers=cad_limits(a,b,tuple(item[k] for k in SPEC_KEYS), item.get("material_profile"),fixed_delta(a,b,bridge),
                                bridge.rail_gauge_mm if bridge.rail_mode=="fixed" else None,
                                 item.get("arm_delta_mm",0.),item.get("topology_tag",space.DEFAULT_TAG),
                                 item.get("portal7_offset_mm",0.))
            if blockers:
                limitations.update(blockers)
            else:
                screened.append((a,b,s,p))
        result["cad_screen"]=dict(checked=len(keys),retained=len(screened),exclusions=dict(limitations))
        if not screened:
            return end("CLARIFICATION_REQUIRED",ask_field="cad_scope",
                       clarification_prompt="几何有解，但当前自动建模范围没有可用组合。请核实板厚、节数与门架连接，或单独开展仿真。")
        keys=screened
    if eligible_tuples is not None:
        subset={tuple(k) for k in eligible_tuples}
        keys=[k for k in keys if k in subset]
    if len(keys)!=len(set(keys)):raise ValueError("Duplicate candidate")
    if unknown_portal:
        result["design_memory"]["unmeasured_portal_excluded"]=True
        if not keys:
            return end("CLARIFICATION_REQUIRED",ask_field="portal",clarification_prompt="当前布置缺少对应固定侧门架的实测间隙，请先核实接口。")
    original=(n1,n2,initial_spec,base["plate_id"])
    known_rows={}
    if evidence_store is not None:
        # Match by physical input, never by a transient option name or candidate number.
        distinct={}
        for key in sorted(keys,key=lambda k:k!=original):
            x,y,s,p=key
            item=profile_for(specs[s],allowed[p])
            identity=evidence_store.identity(x,y,item)
            if identity in distinct:
                continue
            distinct[identity]=key
            found=evidence_store.recall(x,y,item,identity)
            if found is not None:
                known_rows[key]=found
        keys=list(distinct.values())
    result["eligible_count"]=len(keys)
    if not keys and rejected_locks:
        checked=next(iter(rejected_locks.values()))
        return end(checked["error_code"],error_code=checked["error_code"],hard_lock=checked,layer="C")
    if not keys:return end("NO_GEOMETRY_WITHIN_LOCKS")
    current=n1,n2,initial_spec,base["plate_id"]
    pending=None
    fresh_count=0
    check=local_check_evaluator or make_checker(run_root,tag)
    def refresh():
        if evidence_store is not None:
            for r in rows:
                recheck(r,mass_cap,mode,zones)
            result["best"]=choose(rows,goal,objective)
        else:
            result["best"]=min((r for r in rows if r["feasible"]),key=lambda r:r["mass_kg"],default=None)
        if result["best"] is not None and result["first_feasible_evaluation"] is None:
            result["first_feasible_evaluation"]=len(rows)
    def bind(row,key):
        a,b,s,p=key
        layout=next(c for c in geom["candidates"] if (c["n1"],c["n2"])==(a,b))
        row["geometry_review"]=layout.get("by_spec",{}).get(s,layout["by_height"][str(float(specs[s]["chord_h_mm"]))])
        item=profile_for(specs[s],allowed[p])
        if profile:
            row.update(space.fidelity(space.mapping_review(space.from_spec(bridge,a,b,item))))
        if item.get("material_profile"):
            row["cad_material_witness"]=space.material_witness(bridge,a,b,item)
        def fields(x,y,sid,pid):
            plate=allowed[pid]
            return [x,y,*[specs[sid][k] for k in ("chord_b_mm","chord_h_mm","chord_t_mm","web_t_mm","col70_t_mm")],
                    plate["material"],*plate["plate_mm"],plate.get("p16_mm") or plate["plate_mm"][1]]
        row.update(n1=a,n2=b,spec_id=s,plate_id=p,candidate_id=len(rows)+1,baseline=key==original,
                   edit_count=sum(v!=w for v,w in zip(fields(*key),fields(*original))),inner_delta_mm=fixed_delta(a,b,bridge))
        row.setdefault("local_checks",{})
    for key,row in known_rows.items():
        bind(row,key)
        tested.add(key)
        rows.append(row)
        current=key
        refresh()
    if known_rows and progress:
        progress(f"已按当前约束重审 {len(known_rows)} 份历史试算，保留 {sum(r['feasible'] for r in rows)} 个可行方案。")
    if original in keys and original not in tested:
        pending=original
    elif evidence_store is not None and goal=="lighten" and original not in keys:
        return end("CLARIFICATION_REQUIRED",clarification_prompt="基准方案已不符合当前几何或锁定条件，无法建立减重参照。请先修复基准。")
    def violation(code):
        errors.append(dict(turn=len(decisions),code=code))
    if not turns or not evaluation_budget:
        return exhausted()
    knowledge = []
    if knowledge_stores is None or knowledge_stores:
        from knowledge_layer import decision_context
        knowledge = decision_context(customer_text or "桥梁断面 拓扑 倾角 材料 仿真", knowledge_stores)
    # Desktop only by default. The ablation/benchmark callers keep their
    # original views. Fit once and reuse option-bound hints within this run.
    screening = surrogate_hints is True or (surrogate_hints is None and guarded and evidence_store is not None)
    # Proposal values are not feasibility observations. In particular an unknown
    # mass must never be replaced by either the ceiling or the GP prediction.
    proposal_values = dict(limits)
    if guarded and mass_cap is not None and mode in ("hard", "soft_waivable"):
        key = "mass_cap_hard" if mode == "hard" else "soft_mass_cap_kg"
        proposal_values.setdefault(key, mass_cap)
    if guarded and bridge.min_clearance_mm > 150:
        proposal_values.setdefault("min_clearance_mm", bridge.min_clearance_mm)
    if guarded and "layout" in locks:
        proposal_values.setdefault("n1", n1)
        proposal_values.setdefault("n2", n2)
    screening_cache = {}
    screening_model = None

    def option_hints(remaining):
        nonlocal screening_model, screening
        from decision_v4 import option_id
        from wave4d_screening import load_model, model_row, _prediction
        try:
            if screening_model is None:
                screening_model, _ = load_model()
            # Avoid unbounded numerical work and prompt growth on large menus.
            # Unannotated options remain eligible for real tests.
            subset = remaining[:64]
            for key in subset:
                oid = option_id(key)
                if oid in screening_cache:
                    continue
                x, y, spec_id, plate_id = key
                candidate = checked_design(x, y, profile_for(specs[spec_id], allowed[plate_id]))
                preview = _prediction(screening_model, model_row(candidate))
                screening_cache[oid] = dict(preview, training_pool_size=len(screening_model.features))
            return {option_id(k): screening_cache[option_id(k)] for k in subset}
        except (OSError, ValueError, ArithmeticError, ImportError, TypeError, KeyError):
            screening = False
            if progress:
                progress("预筛不可用，按原实算护栏继续。")
            return {}

    for _ in range(turns+1):
        if len(errors)>=4:break
        if pending:
            if replay_only:
                return end("EVIDENCE_INCOMPLETE",evidence_error="NO_EXACT_REPLAY_EVIDENCE")
            current=pending
            a,b,s,p=current
            item=profile_for(specs[s],allowed[p])
            proposal=checked_design(a,b,item)
            lock=validate_hard_locks(proposal,limits)
            if not lock["ok"]:
                return end(lock["error_code"],error_code=lock["error_code"],hard_lock=lock,layer="C")
            revision=current!=original
            if ledger.exhausted("evaluation") or (revision and ledger.exhausted("revision")):
                return exhausted()
            if revision:
                ledger.spend("revision")
            ledger.spend("evaluation")
            fresh_count=ledger.evaluations_used
            route=clean_route(proposal)
            if progress:progress(f"联合校核 ({a},{b}) {s} {p}，{fresh_count}/{evaluation_budget}")
            row=(evaluator or evaluate_candidate)(bridge,a,b,item,run_root,f"{tag}_{a}_{b}_{s}_{p}")
            row["ood_gate"]=route
            if row.get("surrogate_only") or row.get("source_kind") in ("surrogate","prediction"):
                return end(level.MAPPING_REVIEW_REQUIRED, error_code=level.MAPPING_REVIEW_REQUIRED, layer="C")
            if "mass_cap_hard" in limits and row.get("status")!=level.MAPPING_REVIEW_REQUIRED:
                final_lock=validate_hard_locks(dict(proposal,mass_kg=row.get("mass_kg")),limits)
                if not final_lock["ok"]:
                    return end(final_lock["error_code"],error_code=final_lock["error_code"],hard_lock=final_lock,layer="C")
            if row.get("status")==level.MAPPING_REVIEW_REQUIRED:
                decision={k:row[k] for k in ("status","reason_codes","searched_scope","nearest_candidate",
                                             "physical_infeasibility_proved","relaxation_suggestions","engineering_release")}
                return level.attach(end(level.MAPPING_REVIEW_REQUIRED),decision)
            bind(row,current)
            row["local_checks"]={}
            if autonomous:
                import math
                if (row.get("geometry_pass") is not True or type(row.get("mass_kg")) not in (float,int)
                        or not math.isfinite(row["mass_kg"]) or row["mass_kg"]<=0
                        or type(row.get("mechanics_pass"))!=bool):
                    return end("EVIDENCE_INCOMPLETE")
                for zone in zones:
                    data=check(row,zone)
                    if not isinstance(data,dict) or data.get("evidence_valid") is not True:
                        return end("EVIDENCE_INCOMPLETE")
                    if (not all(type(data.get(n)) in (int,float) and math.isfinite(data[n]) and data[n]>0
                                for n in ("peak_mpa","screen_limit_mpa"))
                            or data.get("pass") is not (data["peak_mpa"]<=data["screen_limit_mpa"])):
                        return end("EVIDENCE_INCOMPLETE")
                    row["local_checks"][zone]=data
            if evidence_store is not None:
                try:
                    evidence_store.remember(a,b,item,row)
                except (KeyError,ValueError,OSError,TypeError,ArithmeticError,AttributeError) as ex:
                    return end("EVIDENCE_INCOMPLETE",evidence_error=type(ex).__name__)
                recheck(row,mass_cap,mode,zones)
            else:
                _recompute_record_feasibility(row,mass_cap,mode,zones)
            if autonomous and decisions:
                effect=decision_effect(rows[-1] if rows else None,row,decisions[-1]["decision"])
                result["effects"].append(effect)
                if progress:progress(f"复核 {effect['target']}，新出现的问题 {effect['introduced']}，待处理 {effect['remaining']}")
            tested.add(current);rows.append(row);refresh();pending=None
        if len(decisions)>=turns:break
        a,b,s,p=current
        remaining=[k for k in keys if k not in tested]
        result["fresh_evaluations"]=fresh_count
        needs_local=not autonomous and zones and any(not row["local_checks"] for row in rows)
        if not result["best"] and not needs_local and (ledger.exhausted("evaluation") or
                                    (remaining and fresh_count and ledger.exhausted("revision"))):
            return exhausted()
        if guarded and not remaining and result["best"] is None:
            return end("EXHAUSTED_FINITE_CATALOGUE",controller_stop="ALL_ALLOWED_CHECKED")
        context=dict(customer_requirements=dict(original_text=customer_text,bridge=asdict(bridge),
            mass_cap_kg=mass_cap,mass_cap_mode=mode,mass_cap_scope=mass_cap_scope,hard_locks=sorted(locks),
            required_local_zones=zones),current_layout=dict(n1=a,n2=b,current_spec_id=s,active_plate_id=p,
            feasible=current in keys),available_feasible_layouts=geom["candidates"],
            remaining_tuples_n1_n2_spec_plate=remaining,available_plate_options=list(allowed.values()),
            evaluated_history=rows,remaining_evaluation_budget=evaluation_budget-fresh_count,
            rejected_actions=errors,objective="在已评价且符合硬约束的方案中最小化悬挂结构质量。")
        context["locked_values"] = proposal_values
        if knowledge:
            context["engineering_knowledge"] = knowledge
        if autonomous and remaining and screening:
            context["surrogate_hints"] = option_hints(remaining)
        elif autonomous and isinstance(surrogate_hints, (dict, list)):
            from decision_v4 import option_id, _screening_hints
            context["surrogate_hints"] = _screening_hints({option_id(k): k for k in remaining}, surrogate_hints)
        # Keep local file paths in the audit, outside the LLM prompt.
        prompt=json.loads(json.dumps(context,allow_nan=False),object_hook=lambda obj:
            {key:value for key,value in obj.items() if key not in ("audit_path","report","mac_path")})
        if autonomous:
            prompt.update(goal=goal,turns_left=turns-len(decisions),
                          last_effect=result["effects"][-1] if result["effects"] else None)
            view=build_view(candidate_catalog,prompt)
            if guarded:
                attach_desktop_geometry_reviews(view, geom["candidates"], rows)
                actions=["STOP","ASK"]
                if proposal_values:
                    actions.append("RELAX_CONSTRAINT")
                if not replay_only and not ledger.exhausted("evaluation") and not ledger.exhausted("revision"):
                    actions.append("PROPOSE_TOPOLOGY")
                best=result["best"]
                can_accept=best is not None and (evidence_store is not None or goal!="lighten" or best["mass_kg"]<rows[0]["mass_kg"]-1e-6)
                if can_accept:actions.append("ACCEPT")
                if replay_only and remaining and not can_accept:
                    return end("EVIDENCE_INCOMPLETE",evidence_error="NO_EXACT_REPLAY_EVIDENCE")
                if (not replay_only and remaining and fresh_count<evaluation_budget and not ledger.exhausted("revision")
                        and view["turns_left"]>1 and not (can_accept and goal=="repair")):
                    actions.append("TEST")
                if not can_accept and "TEST" not in actions:
                    return end("STOPPED_WITHOUT_ACCEPTANCE",controller_stop="INSUFFICIENT_BUDGET_OR_NO_IMPROVEMENT")
                view["permitted_actions"]=actions
                view["remaining_option_count"]=len(remaining)
                if "TEST" not in actions:
                    view["options"]={}
                    view.pop("surrogate_hints", None)
                if evidence_store is not None:
                    view["constraints"].update(fixed_min_mm=fixed_min_mm,landing_required=landing_required)
                    annotate_view(view,rows,best,objective)
            if not ledger.spend("decision"):
                return exhausted()
            raw,meta=decision_provider(candidate_catalog,json.loads(json.dumps(view,allow_nan=False)))
            fault=check_memory_action(raw,view) if evidence_store is not None else None
            d=dict(action="INVALID_RESPONSE",issue=fault) if fault else interpret(raw,view)
            decisions.append(dict(decision=d,raw_decision=raw,meta=meta,view=view))
            if d["action"]=="INVALID_RESPONSE":
                violation(d["issue"])
                if progress and evidence_store is not None:
                    progress(f"已拦截不一致的设计动作 {d['issue']}，仅允许按本轮已核验的编号和约束重新决策。")
                continue
            if d["action"]=="STOP":return end("STOPPED_WITHOUT_ACCEPTANCE")
        else:
            if not ledger.spend("decision"):
                return exhausted()
            raw,meta=decision_provider(candidate_catalog,prompt)
            d=normalize_action_decision(raw,current_n1=a,current_n2=b,current_spec_id=s)
            decisions.append(dict(decision=d,raw_decision=raw,meta=meta))
        action=d["action"]
        if action=="ASK_CLARIFICATION":
            return end("CLARIFICATION_REQUIRED",clarification_prompt=d.get("reasoning") or "请明确设计约束。")
        if action=="PROPOSE_TOPOLOGY":
            candidate=checked_design(a,b,profile_for(specs[s],allowed[p]))
            proposal=validate_topology_proposal(d,limits,candidate=candidate,ledger=ledger,decision_charged=True)
            if not proposal["ok"]:
                code=proposal["error_code"]
                if code==BUDGET_EXHAUSTED:
                    return exhausted()
                if "hard_lock" in proposal:
                    return end(code,error_code=code,layer="C",hard_lock=proposal["hard_lock"])
                violation(code);continue
            proposal["ood_gate"]=clean_route(proposal["design"])
            return end("APDL_CONCEPT_PROPOSAL",concept_result=proposal,concept_scope="APDL_CONCEPT",
                       cad_verified_domain=False,engineering_release=False,solver_started=False,
                       controller_stop="TOPOLOGY_PROPOSAL_ONLY")
        if action=="RELAX_CONSTRAINT":
            proposal=checked_relaxation(d,proposal_values)
            if not proposal["ok"]:
                violation(proposal["error_code"]);continue
            return end("CLARIFICATION_REQUIRED",controller_status="CLARIFICATION_REQUIRED",
                       clarification_prompt=(f"请确认是否将 {proposal['field']} 从 {proposal['current_value']} "
                                             f"调整为 {proposal['proposed_value']}。{proposal['reason']}"),
                       constraint_relaxation_proposal={k: proposal[k] for k in
                                                       ("field", "current_value", "proposed_value", "reason",
                                                        "requires_user_confirmation")},
                       requires_user_confirmation=True, solver_started=False, hard_locks_modified=False,
                       engineering_release=False, controller_stop="WAITING_USER_CONFIRMATION")
        if action=="DECLARE_INFEASIBLE":
            if remaining or result["best"] or any(r["mechanics_pass"] and r["mass_requirement_pass"]
                    and not all(r["local_checks"].get(z,{}).get("evidence_valid") for z in zones) for r in rows):
                violation("UNSUPPORTED_INFEASIBILITY_DECLARATION");continue
            return end("EXHAUSTED_FINITE_CATALOGUE")
        if action in ("ACCEPT_CANDIDATE","REQUEST_LOCAL_CHECK"):
            cid=d.get("candidate_id")
            if type(cid)!=int or not 1<=cid<=len(rows):
                violation("UNKNOWN_CANDIDATE");continue
            r=rows[cid-1]
            if any(d.get(k) is not None and d[k]!=r[k] for k in ("n1","n2","spec_id","plate_id")):
                violation("MISMATCHED_CANDIDATE");continue
            if action=="REQUEST_LOCAL_CHECK":
                z=d.get("target_zone")
                if z not in ("P11","P16","P18") or r["local_checks"]:
                    violation("INVALID_OR_REPEATED_CHECK");continue
                for zone in ("P11","P16","P18"):
                    r["local_checks"][zone]=check(r,zone)
                _recompute_record_feasibility(r,mass_cap,mode,list(r["local_checks"]))
                refresh();continue
            if evidence_store is not None:
                # A long model call may overlap with evidence changes. Verify the selected
                # artifacts one more time before freezing anything.
                item=profile_for(specs[r["spec_id"]],allowed[r["plate_id"]])
                verified=evidence_store.recall(r["n1"],r["n2"],item,r["evidence_id"])
                if (verified is None or verified["mass_kg"]!=r["mass_kg"]
                        or verified["local_checks"]!=r["local_checks"]
                        or verified["mechanics_pass"]!=r["mechanics_pass"]):
                    return end("EVIDENCE_INCOMPLETE",evidence_error="EVIDENCE_CHANGED_DURING_DECISION")
                refresh()
                if result["best"] is not r:
                    violation("RECHECK_CURRENT_BEST_AND_EXCLUSIONS");continue
            elif goal=="lighten" and r["mass_kg"]>=rows[0]["mass_kg"]-1e-6:
                violation("NO_MASS_REDUCTION");continue
            if not r["feasible"] or (evidence_store is None and r["mass_kg"]>result["best"]["mass_kg"]+1e-6):
                violation("ACCEPT_WITHOUT_BEST_FEASIBLE_EVIDENCE");continue
            if bool(d.get("waive_soft_mass_cap"))!=r["requires_mass_waiver"] or (
                    r["requires_mass_waiver"] and d.get("waive_soft_mass_cap") is not True):
                violation("INVALID_MASS_WAIVER");continue
            if r["requires_mass_waiver"]:result["waived_constraints"].append(dict(limit_kg=mass_cap,actual_kg=r["mass_kg"]))
            item=profile_for(specs[r["spec_id"]],allowed[r["plate_id"]])
            return end("ACCEPTED_VERIFIED",best=r,accepted_candidate_id=cid,accepted_by_model=r["spec_id"],
                frozen_design=freeze(bridge,r["n1"],r["n2"],item),cad_status="PENDING",catalogue_exhausted=not remaining)
        if action not in ("PROPOSE_LAYOUT","PROPOSE_SPEC","COMPARE_SPEC","PROPOSE_PLATE_MATERIAL"):
            violation("UNKNOWN_ACTION");continue
        x,y=d.get("n1"),d.get("n2")
        sid=d.get("spec_id") or s
        pid=d.get("plate_id") or p
        if (limits and type(x)==int and type(y)==int and type(sid)==str and type(pid)==str
                and sid in specs and (x,y,sid,pid) not in keys):
            changed={"n1":x,"n2":y}
            for field in ("n1","n2"):
                if field in limits and limits[field]!=changed[field]:
                    code="HARD_LOCK_VIOLATION:"+field
                    return end(code,error_code=code,layer="C")
            plate=next((option for option in plates if option["plate_id"]==pid),None)
            if plate and any(c["n1"]==x and c["n2"]==y for c in geom["candidates"]):
                checked=validate_hard_locks(checked_design(x,y,profile_for(specs[sid],plate)),limits)
                if not checked["ok"]:
                    return end(checked["error_code"],error_code=checked["error_code"],hard_lock=checked,layer="C")
        if type(x)!=int or type(y)!=int or type(sid)!=str or type(pid)!=str or (x,y,sid,pid) not in keys:
            violation("OUTSIDE_GEOMETRY_CATALOGUE_OR_LOCKS");continue
        if (x,y)!=(a,b) and action!="PROPOSE_LAYOUT":
            violation("LAYOUT_ACTION_REQUIRED");continue
        if (x,y,sid,pid) in tested:violation("REPEATED_CANDIDATE");continue
        if fresh_count>=evaluation_budget:violation("BUDGET_EXHAUSTED");continue
        pending=x,y,sid,pid
    if not result["best"] and (ledger.exhausted("decision") or ledger.exhausted("evaluation")
                               or fresh_count and ledger.exhausted("revision")):
        return exhausted()
    return end("FOUND_FEASIBLE_NOT_ACCEPTED" if result["best"] else "SEARCH_LIMIT_REACHED")
