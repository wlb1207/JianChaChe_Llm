"""Translate explicit scope declarations into the autonomous decision space."""
import re
from joint_candidates import plate_choices,profile_for
from section_materials import resolve_profile


def search_controls(request,design):
    text=request.get("customer_text") or ""
    locks={str(v).lower() for v in request.get("hard_locks") or ()}
    if re.search(r'锁定布置|布置(?:固定|锁定|不变)|不得(?:调整|改变)布置',text):locks.add("layout")
    if re.search(r'锁定板厚|板厚(?:不变|锁定|固定)|不得(?:改变|调整)板厚',text):locks.add("plate_thickness")
    if re.search(r'禁止换材|不得换材|板材(?:不变|锁定|固定)',text):locks.add("plate_material")
    if re.search(r'锁定弦杆|弦杆截面(?:不变|锁定|固定)',text):locks.add("chord_section")
    # Never expand material permissions from an arbitrary mention or model reply.
    allowed=list(request.get("allowed_plate_materials") or [])
    match=re.search(r'(?:^|[\n；;。])\s*板材备选\s*[=：:]\s*([A-Za-z0-9,\-，、 ]+)(?:$|[\n；;。])',text)
    if match:
        allowed+=re.split(r'[,，、\s]+',match.group(1).strip())
    if "plate_material" in locks:allowed=[]
    goal=request.get("goal")
    if goal is None:
        goal="lighten" if re.search(r'(?:^|[\n；;。])\s*目标\s*[=：:]\s*(?:轻量化|减重)\s*(?:$|[\n；;。])',text) else "repair"
    profile=design.get("material_profile")
    if allowed and not profile:raise ValueError("Changing material requires a complete project material profile")
    options=plate_choices(profile)
    base=options[0]
    # The sloping stair and fixed P16 can need different thickness corrections.
    # Keep the explicit platform independent when revising the stair.
    if profile and "plate_thickness" not in locks:
        mid,inc,kick=base["plate_mm"]
        minimum=resolve_profile(profile)["plate"]["minWalkwayPlateMm"]
        options=[p for p in options if p is base or
                 min(p["plate_mm"][1],p.get("p16_mm",p["plate_mm"][1]))>=minimum]
        for slope in (4.,5.,6.):
            for deck in (4.,5.,6.):
                if slope==inc or deck<slope or min(deck,slope)<minimum:
                    continue
                if any(p["plate_mm"][1]==slope and p.get("p16_mm",slope)==deck for p in options):
                    continue
                options.append(dict(plate_id=f"INC{int(slope)}P{int(deck)}",material=base["material"],
                    plate_mm=[mid,slope,kick],p16_mm=deck,thickness_mm=slope))
    for i,code in enumerate(dict.fromkeys(allowed)):
        if not code or code.casefold()==base['material'].casefold():continue
        card=resolve_profile(dict(profile,plate=code))["plate"]
        mid,inc,kick=base['plate_mm']
        minimum=card["minWalkwayPlateMm"]
        sizes=[max(mid,minimum),max(inc,minimum),kick]
        tower=max(base['p16_mm'],minimum)
        if "plate_thickness" in locks and (sizes!=base["plate_mm"] or tower!=base["p16_mm"]):
            continue
        for step in ([0] if "plate_thickness" in locks else [0,1]):
            item=dict(plate_id=f"MAT{i}P{step}",material=card["code"],plate_mm=sizes,
                      p16_mm=tower+step,thickness_mm=sizes[1])
            profile_for({"material_profile":profile},item)
            options.append(item)
    return dict(goal=goal,hard_locks=sorted(locks),plate_options=options,
        objective=request.get("objective","mass"), fixed_min_mm=request.get("fixed_min_mm"),
        landing_required=request.get("landing_required") is True)


def summarize_decisions(result):
    summary=[]
    for d in result.get("decisions",[]):
        raw=d.get("raw_decision")
        if not isinstance(raw,dict):continue
        note=raw.get("basis")
        if isinstance(note,str):
            summary.append(f"{raw.get('action','?')} · {' '.join(note.split())[:120]}")
    result["decision_summary"]=summary
    result["evaluation_breakdown"]=dict(global_candidates=len(result.get("evaluations",[])),
        recalled_candidates=result.get("design_memory",{}).get("restored",0),
        independent_batches=result.get("local_check_batches",0),
        global_live_runs=result.get("new_solver_runs",0),
        global_cache_reads=result.get("cache_reads",0))
    return result


def with_plate_estimates(view):
    """Only extrapolate measured stress across thickness at fixed material and geometry.
    Estimates annotate the prompt, never filter an option or serve as verification.
    """
    if not view.get("history"):return view
    last=view["history"][-1]
    ref=view["plates"][last["plate"]]
    estimates={}
    for oid,(x,y,s,p) in view["options"].items():
        proposed=view["plates"][p]
        if ((x,y,s)!=(last["n1"],last["n2"],last["spec"])
                or ref["material"]!=proposed["material"]):continue
        for zone,obs in last["direct_load"].items():
            prop={"P11":"T_inc","P18":"T_inc","P16":"T_P16"}.get(zone)
            if not prop or obs.get("evidence_valid") is not True:continue
            ratio=ref[prop]/proposed[prop]
            stress=obs["peak_mpa"]*ratio**2
            estimates.setdefault(oid,{})[zone]=dict(estimated_mpa=round(stress,2),
                reference_limit_mpa=proposed["limit_mpa"],estimated_ratio=round(stress/proposed["limit_mpa"],3))
    if not estimates:return view
    return dict(view,thickness_sensitivity=dict(source=last["candidate_id"],
        note="同布置、同杆件和同材料下，用当前实测工况应力乘以（原厚度/新厚度）的平方，近似比较局部弯曲风险。比值大于1提示可能超限。忽略边界及重分配的变化，仅供排序，所有选择仍须经过工具复核。",
        by_option=estimates))

