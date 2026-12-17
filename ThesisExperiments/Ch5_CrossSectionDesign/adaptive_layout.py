"""Geometry first. No language model, FE labels or prior answers enter this ranking."""
from dataclasses import asdict, fields
from math import isfinite
from collections import Counter
from design_contract import normalize_design, design_hash
from envelope_solver import BridgeCrossSectionInput, build_bridge_half_polygon
from envelope_solver_v2 import solve_cross_section, build_car_half_geometry_v2
from llm_closed_loop_engine import load_leak_free_catalog
from fixed_span import fixed_delta

VERSION = "section-adaptive-1.0"
LABELS = {
    "bottom_width_mm": "箱梁底宽", "web_top_width_mm": "腹板顶宽",
    "deck_total_width_mm": "桥面总宽", "girder_height_mm": "梁高",
    "wing_root_thick_mm": "翼缘根部厚度", "wing_tip_thick_mm": "翼缘端部厚度",
    "nose_tip_height_mm": "风嘴外尖距梁底高度", "rail_mode": "固定轨道或自由布轨",
    "rail_gauge_mm": "固定轨距", "walkway_to_soffit_mm": "踏板到梁底净高",
    "rated_load_kn": "额定载荷", "inspection_targets": "检修区域",
    "min_clearance_mm": "最小净距", "max_reach_mm": "最大检修距离",
}
SPEC_KEYS = ("chord_b_mm", "chord_h_mm", "chord_t_mm", "web_t_mm", "col70_t_mm")
CAD_REASONS = {
    "GAUGE_CONFIRMATION": "指定轨距与模板名义中心距不相等，须核对安装方式，不能按公差自动改值",
    "NONSTANDARD_BAYS": "超出连续内跨补偿原生建模范围（支持中跨 3～5 节且单侧内跨补偿 |ΔL| ≤ 262.5 mm）",
    "TOPOLOGY_OUTSIDE_DESKTOP": "超出桌面端原生变型范围（中跨 3～5 节、斜臂 4～6 节）",
    "PLATE_NOT_MAPPED": "当前中跨、斜梯、踢脚板仅支持 4/4/4 mm，端平台 P16 支持 4、5、6 mm",
    "REFERENCE_PORTAL_CONFLICT": "原门架配置下已实测固定侧门架 7 与下弦 34 干涉",
    "REFERENCE_PORTAL_OVERLAP": "固定侧门架投影余量为负，需单独验证该连接",
    "OUTLINE_NOT_VERIFIED": "断面超出投影核验范围或检修部位不明确，请核对轮廓与目标",
    "UNCHECKED_HEIGHT": "弦高超过当前自动生成范围，需核查门架与连接件",
}


def cad_limits(n1, n2, dims, profile=None, delta=0, fixed_gauge=None):
    """A capability check for automatic research copies. It is never an assembly pass."""
    reasons = []
    if fixed_gauge is not None and abs(fixed_gauge-(1050*n1+2*delta)) > 1e-6:
        reasons.append("GAUGE_CONFIRMATION")
    if delta and (not (3 <= n1 <= 5) or abs(delta) > 262.5 + 1e-6):
        reasons.append("NONSTANDARD_BAYS")
    if not (3 <= n1 <= 5 and 4 <= n2 <= 6):
        reasons.append("TOPOLOGY_OUTSIDE_DESKTOP")
    p = profile or {}
    if (list(p.get("plate_mm", [4,4,4])) != [4,4,4] or p.get("p16_mm") not in (None,4,5,6)):
        reasons.append("PLATE_NOT_MAPPED")
    if dims[1] > 85:
        if (n1,n2,delta)==(4,5,0) and tuple(dims)==(80,100,6,6,6):
            reasons.append("REFERENCE_PORTAL_CONFLICT")
        elif (n1,n2,delta)==(4,5,0) and dims[1]==100:
            reasons.append("REFERENCE_PORTAL_OVERLAP")
        else:
            reasons.append("UNCHECKED_HEIGHT")
    return reasons


def check_native_outline(bridge):
    # Keep the design selector and downstream native collision check on
    # the same contour. Never widen, flip or round an unsupported input.
    from section_body_audit import bridge_cells
    try:
        bridge_cells(build_bridge_half_polygon(bridge)[0])
    except (ValueError,TypeError,OverflowError):
        return ("OUT_OF_SCOPE","section_outline","该断面含内收腹板、重叠边或退化轮廓，当前投影核验不支持，请提供实际断面复核。")
    if not bridge.is_streamlined_box and bridge.web_top_width_mm==bridge.deck_total_width_mm:
        if bridge.wing_root_thick_mm!=bridge.wing_tip_thick_mm:
            return ("INPUT_INCOMPLETE","wing_tip_thick_mm","翼缘悬出宽度为零，请核对根端和外端厚度。")
        if "wing_soffit" in bridge.inspection_targets:
            return ("INPUT_INCOMPLETE","inspection_targets","断面没有悬出翼缘，请核实翼缘底面检修目标。")
    if bridge.is_streamlined_box and bridge.bottom_width_mm==bridge.deck_total_width_mm:
        return ("INPUT_INCOMPLETE","deck_total_width_mm","风嘴水平投影长度为零，请确认断面类型与桥面、梁底宽度。")
    return None


def cad_blockers(design):
    d = normalize_design(design)
    if d.get("outline"):
        from bridge_outline import projection_source
        from section_body_audit import bridge_cells
        bridge_cells(projection_source(d["bridge"],d["outline"]))
    elif check_native_outline(BridgeCrossSectionInput(**d["bridge"])):
        return ["OUTLINE_NOT_VERIFIED"]
    return cad_limits(d["n1"],d["n2"],[*d["chord_mm"],d["web_mm"],d["col70_mm"]],
                      d.get("material_profile"),d.get("fixed_span",{}).get("inner_delta_mm",0),
                      d["bridge"]["rail_gauge_mm"] if d["bridge"]["rail_mode"]=="fixed" else None)


def strict_bridge(raw, assumed=()):
    """Accept snake_case / WPF properties. Never substitute absent flange or nose geometry."""
    if not isinstance(raw,dict):
        return None, [("bridge","请提供桥梁断面参数")]
    bridge = {}
    issues = []
    known = set()
    for field in fields(BridgeCrossSectionInput):
        k = field.name
        p = "".join(x.capitalize() for x in k.split("_"))
        known.update((k,p))
        if k in raw and p in raw and raw[k]!=raw[p]:
            issues.append((k,"同一参数出现两个不同的值，请核对"+LABELS.get(k,k)))
        if k in raw or p in raw:
            bridge[k] = raw.get(k,raw.get(p))
    if set(raw)-known:
        issues.append(("bridge","有未识别的断面字段，请核对单位、类型及坐标基准："+", ".join(sorted(set(raw)-known))))
    stream = bridge.get("is_streamlined_box",False)
    if type(stream) is not bool:
        issues.append(("is_streamlined_box","请明确普通箱梁或流线型箱梁"))
    required = ["bottom_width_mm","deck_total_width_mm","girder_height_mm",
                "walkway_to_soffit_mm","rated_load_kn","rail_mode","inspection_targets"]
    if stream:
        required.append("nose_tip_height_mm")
        if bridge.get("web_top_width_mm") is not None:
            issues.append(("web_top_width_mm","流线型模型不使用腹板顶宽，请核实断面类型和风嘴尺寸"))
    else:
        required.extend(("web_top_width_mm","wing_root_thick_mm","wing_tip_thick_mm"))
        if bridge.get("nose_tip_height_mm") is not None:
            issues.append(("nose_tip_height_mm","普通箱梁与风嘴高度同时给出，请核对断面类型"))
    if bridge.get("rail_mode")=="fixed":
        required.append("rail_gauge_mm")
    elif bridge.get("rail_mode")=="free" and bridge.get("rail_gauge_mm") is not None:
        issues.append(("rail_mode","自由布轨同时指定了轨距，请确认是否为固定轨道"))
    for k in required:
        if bridge.get(k) is None or bridge[k]==[] or k in assumed:
            issues.append((k,"请补充"+LABELS[k]+("（mm）" if k.endswith("_mm") else "（kN）" if k.endswith("_kn") else "")))
    targets = bridge.get("inspection_targets")
    if targets is not None and (not isinstance(targets,list) or not all(isinstance(t,str) for t in targets)):
        issues.append(("inspection_targets","请逐项列出检修区域"))
    if issues:
        return None, issues
    bridge.setdefault("name","Section")
    b = BridgeCrossSectionInput(**bridge)
    return b, []


def component_schedule(d):
    """Formula targets in mm, not dimensions read back from native CAD."""
    from build_parametric_apdl import StairMapping, BASE_CANT_BREP_MM, DX_ARM
    from fixed_span import layout_spec
    d=normalize_design(d)
    a,b=d["n1"],d["n2"]
    w,h,t=d["chord_mm"]
    delta=fixed_delta(a,b,d["bridge"])
    bays=layout_spec(a,b,delta)
    arm=d.get("arm_delta_mm",0.)
    stair=StairMapping(a,b,(w,h,w,h),delta,arm_delta_mm=arm)
    car=build_car_half_geometry_v2(a,b,h,delta,arm)
    profile=d.get("material_profile",{})
    plates=profile.get("plate_mm",[4.,4.,4.])
    # Keep the installation target separate from the template's nominal pin positions.
    return dict(basis="TARGET_ONLY",design_sha256=design_hash(d),length_unit="mm",n1=a,n2=b,
        inner_delta_mm=delta,arm_delta_mm=arm,
        rail_target_mm=d["bridge"]["rail_gauge_mm"],rail_centers_s_mm=[-car["rail_s_mm"],car["rail_s_mm"]],
        rail_generated_mm=bays["gauge_mm"],rail_bays_mm=bays["bays_mm"],pin_x_apdl_mm=bays["pin_x_mm"],
        reference_pin_y_mm=car["portal_hole_y_mm"],
        apdl_cantilever_mm=BASE_CANT_BREP_MM+(b-5)*DX_ARM+arm*45/53,
        legacy_pi_gp_scope=("REFERENCE_ONLY" if (a,b,delta,arm)==(4,5,0,0) and
                            (d["bridge"]["rail_mode"]=="free" or abs(d["bridge"]["rail_gauge_mm"]-4200.)<1e-6)
                            and not profile.get("p16_mm") else "OUTSIDE_FIXED_TEMPLATE"),
        final_checks_require_apdl=True,
        center_extension_mm=bays["gauge_mm"]-4200.,arm_extension_each_mm=(b-5)*1220.+arm,
        truss1_adjusted_parts=[34,4,35,13,26,24,25] if (a!=4 or delta) else [],
        truss1_inner_diagonals=["7-central-bay.SLDPRT","21-central-bay.SLDPRT"] if delta else [],
        truss2_adjusted_parts=[5,10,12,15,16,8,9] if b!=5 or arm else [],
        midspan_assembly_mate_mm=(4050.+(a-4)*1050.) if not delta else None,
        stair_intervals=10+stair.extra,stair_pitch_mm=stair.pitch,
        stair_run_mm=stair.adjusted_tread[0],stair_rise_mm=stair.adjusted_tread[1],
        contact_reference=stair.upper_contact,
        chord_width_height_wall_mm=[w,h,t],web_wall_mm=d["web_mm"],col70_wall_mm=d["col70_mm"],
        floor_thickness_mm=dict(mid=plates[0],stair=plates[1],kick=plates[2],P16=profile.get("p16_mm",plates[1])),
        width_mm=car["true_width_mm"],height_mm=car["true_height_mm"],
        # The moving portal's #7 beam is 20 mm below the fixed side. Its
        # bottom edge moves with chord height, unlike the historical envelope.
        estimated_overall_height_mm=car["end_tower_components_mm"]["tower_top_y"]-(car["portal_bot_y_mm"]-20.),
        dimensions_basis="width is envelope only; compare reopened solid extrema before use",
        platform_y_reference_mm=car["standing_segments"][2][0][1],
        tower_inner_s_mm=car["inner_steel_polyline"][-1][0],
        reference_only=bool(cad_blockers(d)),native_blockers=cad_blockers(d))


def _compact_candidate(c):
    return {k:c[k] for k in ("n1","n2","chord_h_mm","rail_gauge_mm","fixed_span","min_clearance_mm",
            "clearance_point_car_mm","clearance_point_bridge_mm","review_near_clearance_limit",
            "worst_reach_mm","worst_reach_zone","worst_reach_point_mm","per_zone_reach_mm",
            "boarding_review","true_width_mm","true_height_mm","cantilever_len_mm",
            "tower_edge_gap_mm","platform_minus_deck_y_mm","violations","advisories") if k in c}


def _finite(x):
    return type(x) in (int,float) and isfinite(x)


def _specs(seed):
    catalog = {s["spec_id"]:tuple(s[k] for k in SPEC_KEYS) for s in load_leak_free_catalog()}
    dims = (*seed["chord_mm"],seed["web_mm"],seed["col70_mm"])
    if dims not in catalog.values():
        catalog["CURRENT"] = dims
    return catalog, dims


def adaptive_layout(request):
    """Pure deterministic generation of an initial model. No on-disk model mutation."""
    result = dict(version=VERSION,status="INPUT_INCOMPLETE",message="",questions=[],selected=None,
                  design=None,design_sha256=None,whole_vehicle_verified=False,geometry_pairs=0,
                  layout_count=0,admissible_pairs=0,auto_pairs=0,candidates=[],excluded={},by_height=[])
    def end(status,message,issues=()):
        result.update(status=status,message=message,questions=[dict(field=k,prompt=t) for k,t in issues])
        return result
    if not isinstance(request,dict) or not isinstance(request.get("design",{}),dict):
        return end("INPUT_INCOMPLETE","请提供参数对象和断面数据。")
    if request.get("section_type","symmetric_box") not in ("symmetric_box","streamlined_box"):
        return end("OUT_OF_SCOPE","此断面尚未建模，请提供实际轮廓和轨道安装基准，不能用对称箱梁代替。")
    seed = request.get("design") or {}
    raw = request.get("bridge",seed.get("bridge"))
    if "bridge" in request and "bridge" in seed and raw!=seed["bridge"]:
        return end("INPUT_INCOMPLETE","断面与设计快照不一致，请刷新输入。")
    bridge,issues = strict_bridge(raw, request.get("assumed_fields") or ())
    if issues:
        return end("INPUT_INCOMPLETE","、".join(dict.fromkeys(t for _,t in issues)),issues)
    if "section_type" in request and bridge.is_streamlined_box != (request["section_type"]=="streamlined_box"):
        return end("INPUT_INCOMPLETE","输入的断面类型和几何模型不一致。")
    first = solve_cross_section(bridge,70.)
    if first["status"]=="INPUT_INCOMPLETE":
        issues=[(q["field"],q["prompt"]) for q in first["missing_fields"]]
        return end("INPUT_INCOMPLETE","、".join(t for _,t in issues),issues)
    result["bridge_input"]=asdict(bridge)
    result["bridge_half_mm"]=build_bridge_half_polygon(bridge)[0]
    result["solver_version"]=first["solver_version"]
    outline_issue=check_native_outline(bridge)
    if outline_issue:
        status,key,message=outline_issue
        return end(status,message,[(key,message)])
    result["global_violations"]=first.get("global_violations",[])
    if result["global_violations"]:
        return end("INFEASIBLE_IN_TEMPLATE","；".join(x["detail"] for x in result["global_violations"]))
    if bridge.rail_mode=="fixed" and bridge.rail_gauge_mm>bridge.bottom_width_mm:
        return end("INPUT_INCOMPLETE","轨距大于底宽，需提供挑梁或外置轨道的安装依据。",[("rail_gauge_mm","请核实轨道安装方式")])
    if request.get("landing_required"):
        return end("CLARIFICATION_REQUIRED","实际登临待核，请提供驻车落点、开度、支承与障碍物资料。",[("landing","桥面角点仅为参考")])
    minimum=request.get("fixed_min_mm")
    if request.get("pending_portal") or (minimum is not None and (not _finite(minimum) or minimum<0)):
        return end("CLARIFICATION_REQUIRED","请明确固定侧门架最小安装余量（mm）。",[("fixed_min_mm","缺固定侧门架安装余量")])
    if request.get("mass_cap_mode")=="pending" or (request.get("mass_cap") is not None and
            (request.get("mass_cap_scope")!="suspended_model" or not _finite(request["mass_cap"]) or request["mass_cap"]<=0)):
        return end("CLARIFICATION_REQUIRED","请确认限重数值和计重范围，有限元结构质量不能代表整机总重。")
    if not isinstance(request.get("hard_locks",[]),(list,tuple)) or any(not isinstance(v,str) for v in request.get("hard_locks",[])):
        return end("INPUT_INCOMPLETE","请逐项列出已锁定的设计参数。")
    locks = {x.lower() for x in request.get("hard_locks",())}
    explicit_n1=request.get("locked_n1")
    explicit_n2=request.get("locked_n2")
    if not seed:
        need_seed={"layout","n1","n2","chord_section","plate_material","plate_thickness","web","col70","section"}
        if bridge.rail_mode=="free":
            need_seed.add("rail_gauge")
        if locks.intersection(need_seed):
            return end("CLARIFICATION_REQUIRED","锁定设计参数时请提供原方案。")
        seed=dict(schema=1,n1=4,n2=5,chord_mm=[70,70,5],web_mm=5,col70_mm=5,material="Q355B")
    try:
        seed=normalize_design(dict(seed,bridge=asdict(bridge)))
        if request.get("locked_original_plate") and seed.get("material_profile",{}).get("plate")!=request["locked_original_plate"]:
            return end("LOCK_CONFLICT","当前板材与已锁定的原板材不一致。")
    except (KeyError,ValueError,TypeError) as ex:
        return end("INPUT_INCOMPLETE","请核对当前截面、材料与板厚："+str(ex))
    if explicit_n1 is None and ({"layout","n1"} & locks or "rail_gauge" in locks and bridge.rail_mode=="free"):
        explicit_n1=seed["n1"]
    if explicit_n2 is None and {"layout","n2"} & locks:
        explicit_n2=seed["n2"]
    if any(x is not None and type(x) is not int for x in (explicit_n1,explicit_n2)):
        return end("INPUT_INCOMPLETE","锁定节数必须是整数。")
    catalog,original=_specs(seed)
    objective=request.get("objective","mass")
    if not isinstance(objective,str) or objective not in ("mass","edits","clearance"):
        return end("INPUT_INCOMPLETE","请指定初选偏好（质量、少改动或净距）。")
    result.update(objective=objective,locked_n1=explicit_n1,locked_n2=explicit_n2,hard_locks=sorted(locks),
        initial_design=seed,ranking_basis=["CAD scope","landing corner reference","near clearance / portal",
            "measured stair geometry","layout and section preference","deterministic tie break"],
        mass_review="FE_REQUIRED" if request.get("mass_cap") is not None else "NOT_EVALUATED")
    filtered=Counter()
    layouts=set()
    options=[]
    nearest=[]
    for h in sorted(set(d[1] for d in catalog.values())):
        solved=first if h==70 else solve_cross_section(bridge,h)
        compatible=[(s,d) for s,d in catalog.items() if d[1]==h]
        result["by_height"].append(dict(h=h,specs=[s for s,d in compatible],
            layouts=[[c["n1"],c["n2"]] for c in solved["candidates"]],
            tested_layouts=solved.get("evaluated_total",0)))
        if solved.get("nearest_miss"):
            nearest.append(_compact_candidate(solved["nearest_miss"]))
        for c in solved["candidates"]:
            a,b=c["n1"],c["n2"]
            layouts.add((a,b))
            known=(a,b,c["rail_gauge_mm"])==(4,5,4200) and h in (70,80,85,100)
            for key,d in compatible:
                result["geometry_pairs"]+=1
                if (explicit_n1 is not None and a!=explicit_n1) or (explicit_n2 is not None and b!=explicit_n2):
                    filtered["LOCK_LAYOUT"]+=1
                    continue
                if (({"chord_section","section"}&locks and d!=original)
                        or "web" in locks and d[3]!=original[3] or "col70" in locks and d[4]!=original[4]):
                    filtered["LOCK_SECTION"]+=1
                    continue
                if minimum is not None and (not known or 85-h < minimum):
                    filtered["UNKNOWN_PORTAL" if not known else "PORTAL_LIMIT"]+=1
                    continue
                reasons=cad_limits(a,b,d,seed.get("material_profile"),fixed_delta(a,b,bridge),
                                   bridge.rail_gauge_mm if bridge.rail_mode=="fixed" else None)
                for code in reasons:
                    filtered[code]+=1
                rad=c["boarding_review"]["radial_margin_mm"]
                from build_parametric_apdl import StairMapping
                calibrated=StairMapping(a,b,d[:2]*2,fixed_delta(a,b,bridge)).upper_contact
                area=d[0]*h-(d[0]-2*d[2])*(h-2*d[2])
                span_mm=1050*a+2440*b
                preference={"mass": (span_mm*area,span_mm,d[3],d[4]),
                            "edits": ((a!=seed["n1"])+(b!=seed["n2"])+sum(x!=y for x,y in zip(d,original)),span_mm),
                            "clearance": (-c["min_clearance_mm"],c["worst_reach_mm"])}[objective]
                rank=(bool(reasons),rad<0,c["review_near_clearance_limit"],known and h>=85,
                      not calibrated,*preference,-c["min_clearance_mm"],a,b,key)
                row=dict(_compact_candidate(c),spec_id=key,chord_mm=list(d[:3]),web_mm=d[3],col70_mm=d[4],
                    upper_contact_reference=calibrated,portal_reference_gap_mm=85-h if known else None,
                    cad_blockers=reasons,can_generate_copy=not reasons,chord_size_proxy_mm3=area*span_mm,
                    clearance_margin_mm=c["min_clearance_mm"]-bridge.min_clearance_mm,
                    reach_margin_mm=bridge.max_reach_mm-c["worst_reach_mm"])
                options.append((rank,row))
    result.update(excluded=dict(filtered),layout_count=len(layouts),admissible_pairs=len(options),
                  auto_pairs=sum(not v["cad_blockers"] for _,v in options),
                  tested_layout_heights=sum(t["tested_layouts"] for t in result["by_height"]))
    if not layouts:
        result["nearest_misses"]=nearest
        codes=[v for x in nearest[:1] for v in x["violations"]]
        return end("INFEASIBLE_IN_TEMPLATE","当前对称模板无几何解。"+("；".join(v["detail"] for v in codes) or "请核实断面、轨道与覆盖要求。"))
    if not options:
        if filtered["UNKNOWN_PORTAL"]:
            return end("CLARIFICATION_REQUIRED","当前候选缺少该门架余量的实测依据，需补充安装尺寸。")
        return end("LOCK_CONFLICT","存在几何方案，但没有组合满足当前锁定条件或门架余量，请复核限制。")
    rows=[r for k,r in sorted(options,key=lambda it:it[0])]
    result["candidates"]=rows
    selected=rows[0]
    a,b,h=selected["n1"],selected["n2"],selected["chord_h_mm"]
    design={k:v for k,v in seed.items() if k!="fixed_span"}
    design.update({k:selected[k] for k in ("n1","n2","chord_mm","web_mm","col70_mm")})
    d=normalize_design(design)
    car=build_car_half_geometry_v2(a,b,h,fixed_delta(a,b,bridge))
    result.update(selected=selected,design=d,design_sha256=design_hash(d),component_schedule=component_schedule(d),
                  vehicle_half_mm={k:car[k] for k in ("inner_steel_polyline","outer_steel_polyline","standing_segments",
                    "portal_half_rect_mm","rail_s_mm","portal_hole_y_mm","end_tower_components_mm")})
    summary=(f"({a},{b}) · {selected['spec_id']} · 轨距 {selected['rail_gauge_mm']:g} mm · "
             f"净距 {selected['min_clearance_mm']:.2f} mm · 最远检修距离 {selected['worst_reach_mm']:.1f} mm")
    if selected["cad_blockers"]:
        return end("ANALYSIS_ONLY",summary+"。当前只作分析。"+"，".join(CAD_REASONS[c] for c in selected["cad_blockers"]))
    if selected["boarding_review"]["radial_margin_mm"]<0:
        summary+="。桥面角点超出翻板参考半径，须核实实际驻车落点。"
    else:
        summary+="。实际登临、三维干涉和力学性能待复核。"
    if not selected["upper_contact_reference"]:
        summary+="斜梯末端支承待实测。"
    return end("MODEL_CANDIDATE",summary)

