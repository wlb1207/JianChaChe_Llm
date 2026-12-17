"""Geometry first. No language model, FE labels or prior answers enter this ranking."""

from dataclasses import asdict, fields

from math import isfinite

from collections import Counter

from design_contract import normalize_design, design_hash

from envelope_solver import BridgeCrossSectionInput, build_bridge_half_polygon

from envelope_solver_v2 import solve_cross_section, build_car_half_geometry_v2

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
    from project_loads import wind_pa
    try:
        wind_pa(bridge.get("wind_q_pa"))
    except ValueError as exc:
        return None, [("wind_q_pa", str(exc))]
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
