"""Stateless Chinese brief intake. All supplied dimensions are millimetres after intake."""
from pathlib import Path
import sys
import re
if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    __package__="IntelligentDesignEngine.deep_span.mfg"
import argparse
from ..p3.semantic_contract import Session,NUM,BOOL,TEXT,schema,enum,obj,Contract,verify_units,PREF
from ..ansys_compiler import seal,require,encode

from ..unified.genome import ROOT
BRIEFS = {
 "mfg_16_4m_mother":"设计一台用于 16.41 m 常规单箱梁桥的单层不伸缩轨道检查车，底板宽 6.8 m，梁高 3.2 m，轨距 4.2 m，只准 Q355B，单轮轮压上限 35 kN，优先经济快交，必须满足人行安全上下与施工检修。",
 "mfg_23_5m_coastal":"沿海 23.5 m 宽斜腹板箱梁桥，底板宽 8.6 m，梁高 3.8 m，轨距 5.8 m，作业风压 310 Pa、风暴 800 Pa，单轮轮压上限 30 kN，优先抗风轻量化，保证桥底与翼缘全覆盖检修。",
 "mfg_34_0m_flagship":"34.0 m 宽非对称偏心斜腹板箱梁桥（底板宽 19.0 m、梁高 4.2 m、向右偏心 0.7 m、仅右侧桥面设 2.2 m 高声屏障，左侧无声屏障），轨距 13.2 m，作业风压 310 Pa、横坡 2%、额定载荷 22 kN，单轮轮压上限 33 kN，优先刚度与安全检修可达。",
 "mfg_42_6m_multirail":"42.6 m 超宽双向八车道扁平箱梁桥，底板宽 30.8 m，梁高 4.6 m，允许布设三轨连续支承（轨距 28.4 m），横坡 2%，额定载荷 22 kN，单轮轮压上限 32 kN，须按运输限界分段栓接。"}
RULE = schema(**{k:NUM for k in ("span_mm","bottom_mm","height_mm","gauge_mm","offset_mm",
    "left_barrier_mm","right_barrier_mm","wind_pa","storm_pa","payload_kn","wheel_kn","slope_pct",
    "rails","web_top_mm")},q355_only=BOOL,preference=enum(*PREF),constraints=TEXT,
    deck=enum("grating","checkered"),scope=enum("single","unsupported"))
PROMPT = ("Extract the engineering brief. Convert m to mm. span is overall deck width. Right offset positive. "
 "Track gauge is outermost separation. Use permitted rail count. Missing numbers are zero except rails=2. "
 "Use grating unless explicitly specified checkered. Match preference to nearest listed goal. "
 "List special restrictions in Chinese. Folding/telescoping/double deck unsupported.")


def intake(name,brief,live,bridge=None):
    session = Session(name,live,ROOT)
    a = session.ask("mfg",PROMPT,obj(brief=brief),RULE)
    require(a["scope"]=="single","unsupported vehicle")
    if bridge:
        for k,v in (("span_mm",bridge.deck_total_width_mm),("bottom_mm",bridge.bottom_width_mm),
                    ("height_mm",bridge.girder_height_mm),("gauge_mm",bridge.rail_gauge_mm)):
            require(not a[k] or abs(a[k]-v)<.01,"envelope disagrees with owner")
            a[k] = v
    defaults = dict(wind_pa=150,storm_pa=800,payload_kn=15,wheel_kn=35)
    assumed = {k:v for k,v in defaults.items() if not a[k]}
    a.update(assumed)
    require(a["rails"] in (2,3,4) and min(a["bottom_mm"],a["height_mm"],a["wheel_kn"])>0,
            "incomplete dimensions")
    c = Contract(a["span_mm"],a["gauge_mm"],a["wind_pa"],a["payload_kn"],a["wheel_kn"],
                 a["slope_pct"],int(a["rails"]),q355_only=a["q355_only"],preference=a["preference"],
                 clearance_mm=180)
    verify_units(brief,c)
    for key in ("span_mm","bottom_mm","height_mm","gauge_mm"):
        if bridge is None:
            dims=[float(q)*(1 if unit in ("mm","毫米") else 1000) for q,unit in
                  re.findall(r"(\d+(?:\.\d+)?)\s*(mm|毫米|m|米)",brief.lower())]
            require(any(abs(a[key]-v)<.01 for v in dims),"dimension absent in brief")
    require(not re.search(r"(?<!不)(?<!非)伸缩|折叠|双层|上平面交叉撑",brief),"unsupported brief")
    if re.search(r"(?:采用|使用|选用|要求)\s*(铝合金|6061-T6)(?:踏板|花纹板|铺板)",brief,re.I):
        require(not a["q355_only"],"material conflict")
        a["deck"]="aluminum_checkered"
    if re.search(r"[Aa][型形]门架|A.frame",brief):
        a["portal"]="a_frame"
    m=re.search(r"(RHS|CHS|BOX|I)\s*(?:主弦|弦杆)",brief,re.I)
    if m:
        a["chord_family"]=m[1].upper()
    return obj(fields=a,defaults=assumed,norm=c.lock().status,receipts=session.receipts,brief_hash=seal(brief))


def design_from_brief(brief_text,bridge_envelope=None,live=True,*,historical=False):
    from .run_mfg_v2_showcase import run_case, replay_published_case
    name = "mfg_"+seal([brief_text,str(bridge_envelope)])[:16]
    if bridge_envelope is None:
        name=next((k for k,v in BRIEFS.items() if brief_text==v),name)
    if historical:
        require(not live and bridge_envelope is None and name in BRIEFS,"only published offline briefs")
        return replay_published_case(name,brief_text)
    return run_case(name,brief_text,live,bridge_envelope)


def preview_from_brief(brief_text,live=True):
    """Run intake, section, preliminary sizing and geometry gates without publishing CAD."""
    from .auto_envelope import section_layout
    from .mfg_assembly import assembly
    from .walkability_gate import walkability_gate
    name="mfg_"+seal([brief_text,str(None)])[:16]
    name=next((k for k,v in BRIEFS.items() if brief_text==v),name)
    parsed=intake(name,brief_text,live)
    layout=section_layout(parsed["fields"])
    model=assembly(parsed["fields"],layout)
    return obj(case=name,gate=walkability_gate(layout,model),stock=model["stock"],
               mode="layout only",receipts=parsed["receipts"])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("brief")
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--layout-only",action="store_true")
    args=parser.parse_args()
    run=preview_from_brief if args.layout_only else design_from_brief
    print(encode(run(args.brief,live=not args.offline)).decode())

