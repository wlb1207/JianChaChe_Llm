"""Explain a mapping boundary without labelling an untried design infeasible."""

from pathlib import Path

from preview_checks import require, sig

from project_loads import wind_pa

import math

MAP_PROFILES=((80.,80.,5.),(70.,70.,5.))

FAMILIES={(4,5):721,(4,4):703,(4,6):735,(5,5):729}

def family(plan):return plan.get("n1"),plan.get("n2")

def section_choices(n1,n2):
    return MAP_PROFILES if (n1,n2)==(4,5) else MAP_PROFILES[:1] if (n1,n2) in FAMILIES else ()

def outline_review(plan):
    """An asymmetric bridge can surround a symmetric vehicle. Never reflect the bridge across the tracks."""
    outline=plan.get("outline")
    if not (family(plan)==(4,5) and isinstance(outline,dict) and {"left","right"}<=set(outline)
            and (plan.get("bridge")or{}).get("rail_mode")=="fixed"
            and tuple(plan.get("chord_mm",())) in MAP_PROFILES):
        return None
    from bridge_design import solve
    result=solve(dict(bridge=plan["bridge"],outline=outline,options=dict(
        spec="S0" if plan["chord_mm"][0]==70 else "S1",n1=4,n2=5,
        arm_mm=plan.get("arm_delta_mm",0.),require_corner=True,allow_arm=True)))
    if result.get("status")!="GEOMETRY_CANDIDATE":return None
    return dict(mode="symmetric_vehicle_independent_bridge_sides",sides=result["selected"]["sides"],
                landing_source="corner_proxy",independent_arm_lengths=False)

def review(plan):
    flags=[]; suggested=[]; checks=[]
    def add(code,message,work):
        flags.append(code)
        suggested.append(message)
        checks.extend(work)
    b=plan.get("bridge") or {}
    if (plan.get("outline") and not outline_review(plan)) or b.get("is_streamlined_box"):
        add("OUTLINE","保留实际轮廓，先比较左右净距、安装高度和登临。若对称车体无法覆盖，再考虑独立臂架。",
            ["按两侧断面分别核对净空与覆盖范围","核查偏心风载与扭转工况"])
    # The additional families have only been registered on fixed rails of regular box sections.
    if family(plan) not in FAMILIES or (family(plan)!=(4,5) and
            (plan.get("outline") or b.get("is_streamlined_box") or b.get("rail_mode")!="fixed")):
        add("LAYOUT","可比较其他节数组合，或新增分段桁架母型。先复核连接节点和支承。",
            ["重建杆件拓扑和支承节点","核对踏步、端塔及平台位置"])
    if tuple(plan.get("chord_mm") or ()) not in section_choices(*family(plan)) or (plan.get("web_mm"),plan.get("col70_mm"))!=(5.,5.):
        add("SECTION","保留目标截面，扩展截面映射。矩形管还要区分强弱轴。",
            ["核查外宽、外高、内腔、壁厚与联系管补偿","核对截面方向、连接偏心和质量"])
    if plan.get("material")!="Q355B" or plan.get("material_profile"):
        add("MATERIAL","可采用分区材料方案，须增加独立材料与板厚回读。",
            ["核对实物材料、板厚、密度和连接方式"])
    if b.get("rail_mode")!="fixed":
        add("RAIL_LAYOUT","新布轨方案先确定可安装轨位，再建立对应支承。",
            ["核查桥梁上的安装空间及轨道支承条件"])
    elif (type(b.get("rail_gauge_mm")) not in (int,float) or
          type(plan.get("n1")) is not int or not -525.<b["rail_gauge_mm"]-1050.*plan["n1"]<=525.
          or 0.<abs(b["rail_gauge_mm"]-1050.*plan["n1"])<=1.):
        add("GAUGE","保留既有轨距，重新比较内跨节数和跨中分段方案。",
            ["核实固定轨位、拼接位置和支点反力"])
    arm=plan.get("arm_delta_mm",0.)
    if type(arm) not in (int,float) or not -100<=arm<=100 or arm and family(plan)!=(4,5):
        add("ARM","考虑更换伸臂节数或开展新的臂架设计。",["更换臂架后重新校核全行程净空、端塔与风载"])
    return dict(state="MAPPING_REVIEW_REQUIRED" if flags else "READY_FOR_NATIVE_CHECK",
                issues=flags,alternatives=suggested,checks=list(dict.fromkeys(checks)),
                engineering_release=False,physical_infeasibility_proved=False)

def validate_loads(kn,pa):
    wind_pa(pa,required=True)
    require(type(kn) in (int,float) and math.isfinite(kn) and kn>0 and
            abs(kn*250000-round(kn*250000))<1e-7,
            "请填写明确的正额定载荷（kN），并满足分区载荷 0.001 N 的命令流精度。")
