"""Local, constrained redesign of a bridge inspection vehicle. No network calls.
All design decisions can be replayed. A layout result is neither a solver result
nor a certification of the vehicle or a recommendation for site operation.
"""

import json

import math

from pathlib import Path

from adaptive_layout import component_schedule, cad_blockers

from bridge_design import solve, rank, present, OBJECTIVES, SPECS

from preview_checks import require, sig

from design_contract import design_hash, normalize_design

from scope_review import validate_loads, review

FIELDS={
    "rail_gauge_mm":"支承轨距", "deck_total_width_mm":"桥面全宽",
    "bottom_width_mm":"梁底宽", "web_top_width_mm":"腹板顶宽",
    "girder_height_mm":"梁高", "walkway_to_soffit_mm":"梁底至走道高度",
    "wing_root_thick_mm":"翼缘根部厚度", "wing_tip_thick_mm":"翼缘端部厚度",
    "max_reach_mm":"最大检修距离", "min_clearance_mm":"最小净距"
}

FLAGS={"gauge":"rail_gauge_mm","width":"deck_total_width_mm","bottom":"bottom_width_mm",
       "web-top":"web_top_width_mm","height":"girder_height_mm","walkway":"walkway_to_soffit_mm",
       "wing-root":"wing_root_thick_mm","wing-tip":"wing_tip_thick_mm",
       "reach":"max_reach_mm","clearance":"min_clearance_mm"}

def bridge_context(plan):
    """The bridge constraints, excluding name and applied P/q which have their own checks."""
    b={k:v for k,v in plan["bridge"].items() if k not in ("name","rated_load_kn","wind_q_pa")}
    return sig([b,plan.get("outline")])

def control_key(plan):
    return sig([bridge_context(plan),plan["n1"],plan["n2"],plan.get("arm_delta_mm",0.),
                plan["material"],plan.get("material_profile"),plan["web_mm"],plan["col70_mm"]])

def actual_layout(plan,geo):
    return dict(bridge_width_mm=plan["bridge"]["deck_total_width_mm"],n1=plan["n1"],n2=plan["n2"],
                has_outline=bool(plan.get("outline")),
                bridge_dimensions={k:plan["bridge"].get(k) for k in FIELDS},
                arm_delta_mm=plan.get("arm_delta_mm",0.),overall_width_mm=geo.get("overall_width_mm"),
                bridge_context=bridge_context(plan),control_key=control_key(plan))

def dimensions(row):
    return {k:row[k] for k in ("n1","n2","arm_mm","inner_delta_mm","rail_mm","width_mm",
             "clearance_mm","worst_reach_mm","radial_margin_mm")}

def propose(base,edits,kn,pa,*,objective="compact",allow_arm=False,require_corner=False,outline=None,walkway_range=None,arm_bays=None,arm_mm=None):
    """Keep the actual section and application limits. Recompute all segment counts and lengths."""
    validate_loads(kn,pa)
    require(isinstance(edits,dict) and not set(edits)-set(FIELDS),"桥梁尺寸中含未识别项目。")
    require(all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in edits.values()),
            "桥梁尺寸须为正数，单位为 mm。")
    require(not base.get("material_profile") and base["material"]=="Q355B","分区材料需另行映射。")
    require(base["bridge"]["rail_mode"]=="fixed","本入口保留固定轨位。自由布轨请从断面设计开始。")
    if outline is None:outline=base.get("outline")
    if outline:
        require(not set(edits)&{"web_top_width_mm","wing_root_thick_mm","wing_tip_thick_mm"},
                "折线轮廓已包含翼缘和腹板，请勿同时指定普通箱梁尺寸。")
    key=tuple(base["chord_mm"]+[base["web_mm"],base["col70_mm"]])
    spec=next((s for s,t in SPECS.items() if t==key),None)
    require(spec is not None,"当前截面组合不在选型目录中。")
    b=dict(base["bridge"],**{k:float(v) for k,v in edits.items()})
    b.update(rated_load_kn=float(kn),wind_q_pa=float(pa),name="换桥研究 · 固定轨距 %g · 桥面 %g" %
             (b["rail_gauge_mm"],b["deck_total_width_mm"]))
    req=dict(bridge=b,options=dict(spec=spec,objective=objective,allow_arm=allow_arm,
                                  require_corner=require_corner,step_mm=10))
    if arm_bays is not None:
        require(type(arm_bays)==int and arm_bays in (4,5,6),"指定每侧斜臂节数须为 4、5 或 6。")
        req["options"]["n2"]=arm_bays
    if arm_mm is not None:
        require(type(arm_mm) in (int,float) and math.isfinite(arm_mm) and -100<=arm_mm<=100 and
                arm_mm*1000==round(arm_mm*1000) and (allow_arm or arm_mm==0.),
                "每侧臂长调整须在 ±100 mm 内，最多三位小数。非零时需勾选允许臂长微调。")
        req["options"]["arm_mm"]=float(arm_mm)
    if outline is not None:
        require(isinstance(outline,dict) and "left" in outline and "right" in outline,
                "请提供左右两侧的实际折线。")
        from bridge_outline import outline_data, custom_bridge
        clean=outline_data(outline,b)
        b.update(web_top_width_mm=None,wing_root_thick_mm=None,wing_tip_thick_mm=None,nose_tip_height_mm=None,
                 is_streamlined_box=False)
        for key in ("bottom_width_mm","deck_total_width_mm"):
            if key not in edits:b[key]=None
        req["bridge"]=custom_bridge(b,clean)
        req["outline"]=clean
    if walkway_range is not None:
        req["options"]["walkway_range_mm"]=walkway_range
    reply=solve(req,trace=True)
    result=dict(schema=1,status=reply["status"],can_execute=False,engineering_release=False,
                source_design=design_hash(base),request=reply.get("request",req),
                message=reply["message"],tried=reply.get("tried",0),feasible=reply.get("feasible",0),
                rejection_counts=reply.get("rejection_counts",{}),objective=objective,
                goal=OBJECTIVES.get(objective),alternatives=[],evaluation=reply.get("trace",[]))
    if not reply.get("selected"):
        if "nearest" in reply:
            result["nearest"]=dict(dimensions(reply["nearest"]),errors=reply["nearest"]["errors"])
        if result["status"]=="NO_LAYOUT":
            result["message"]+=" 已保留指定轨距和荷载。"
            if arm_mm is not None or arm_bays is not None:
                result["message"]+=" 可清空指定节数或臂长，重新比较其他组合。"
            elif not allow_arm:
                result["message"]+=" 可启用臂长微调后重试。"
            else:
                result["message"]+=" 可在允许范围内调整安装高度，或另建适合该断面的臂架。"
        if result["status"]=="OUT_OF_SCOPE":
            result["message"]+="。保留输入，须扩展母型或工况适用范围。"
        return result
    chosen=reply["selected"]
    # Keep the geometry winner visible. Prefer a buildable design satisfying the same explicit constraints.
    choices=sorted((x for x in reply["trace"] if not x["errors"]),key=lambda x:rank(x,reply["request"]["options"]))
    registered=[];outside=[];seen=set()
    for row in choices:
        key=(row["n1"],row["n2"],row["arm_mm"],row["installation_mm"])
        if key in seen:continue
        seen.add(key)
        item=present(reply["request"],row)
        issues=review(item["design"])["issues"]
        blockers=cad_blockers(item["design"])
        entry=dict(dimensions(row),installation_mm=row["installation_mm"],issues=issues,
                   buildable=not issues and not blockers)
        if not entry["buildable"]:
            if len(outside)<6:outside.append(entry)
        else:
            registered.append(entry)
            if len(registered)==1 and item["design_sha256"]!=chosen["design_sha256"]:
                from bridge_design import score_geometry,car_for
                from bridge_outline import section_geometry
                details=score_geometry(reply["request"],section_geometry(item["design"]["bridge"],item["design"].get("outline")),car_for(row))
                require(not details["errors"],"备选方案与初筛不一致。")
                item.update(details)
                result["unmapped_first_choice"]=dimensions(chosen)
                chosen=item
                result["status"]="LAYOUT_REVIEW" if chosen["radial_margin_mm"]<0 else "GEOMETRY_CANDIDATE"
                result["message"]=(f"几何首选需扩展映射。保留原约束，改选已登记方案，中跨 {row['n1']} 节、"
                     f"每侧斜臂 {row['n2']} 节，沿臂调整 {row['arm_mm']:+g} mm，走道高度 {row['installation_mm']:g} mm。")
            if len(registered)==6:break
    result["alternatives"]=(registered+outside)[:6]
    plan=chosen["design"]
    require(plan["chord_mm"]==base["chord_mm"] and plan["bridge"]["rated_load_kn"]==kn and
            plan["bridge"]["wind_q_pa"]==pa and all(plan["bridge"].get(k)==v or
                (k=="walkway_to_soffit_mm" and walkway_range and walkway_range[0]<=plan["bridge"][k]<=walkway_range[1])
                for k,v in edits.items()),
            "轮廓、载荷或截面与传入的约束不一致。请核对左右实际尺寸。")
    assessment=review(plan)
    blockers=cad_blockers(plan)
    diff={k:dict(label=FIELDS[k],before=base["bridge"].get(k),after=plan["bridge"].get(k))
          for k in FIELDS if base["bridge"].get(k)!=plan["bridge"].get(k)}
    affected=[]
    if base["n1"]!=plan["n1"]:affected.append("中跨节数")
    if plan["bridge"]["rail_gauge_mm"]!=base["bridge"]["rail_gauge_mm"]:affected.append("支承坐标及中跨分格")
    if base["n2"]!=plan["n2"]:affected.append("两侧伸臂节数及踏步")
    if base.get("arm_delta_mm",0.)!=plan.get("arm_delta_mm",0.):affected.append("两侧斜臂长度")
    same=control_key(plan)==control_key(base)
    result.update(design=plan,design_sha256=design_hash(plan),changed_inputs=diff,affected=affected,
                  layout=dimensions(chosen),sides=chosen["sides"],schedule=chosen["plan"],
                  scope=assessment,cad_blockers=blockers,landing_review=chosen["radial_margin_mm"]<0,
                  can_execute=not assessment["issues"] and not blockers and not same)
    if not result["can_execute"]:
        if assessment["issues"] or blockers:
            result["message"]+=" 暂仅提供选型。"+" ".join(assessment["alternatives"])
            if blockers:result["message"]+=" 需补充三维建模规则。"
        else:result["message"]+=" 桥梁和构型均未变化，变载请使用工况复算。"
    elif not affected:
        result["message"]+=" 原车体能覆盖新断面，保留节数和杆长，独立复核新净距。"
    result["message"]+=(" 左右按各自实际轮廓核查。" if outline else "")
    return result
