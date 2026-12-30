"""Offline replay uses the saved brief transcript and exact STEP and BOM hashes."""
import sys
from pathlib import Path
if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    __package__="IntelligentDesignEngine.deep_span.mfg"

import subprocess
import csv
import io
import argparse
import math
import numpy as np
from ..step_exporter import UV,environment
from ..ansys_compiler import DOCS,REPO,read,put,require,sha,seal,encode
from .nl_design_cli import BRIEFS,ROOT,intake,obj
from .auto_envelope import section_layout
from .walkability_gate import walkability_gate
from .mfg_assembly import assembly

WORKER=Path(__file__).with_name("_cadquery_mfg_worker.py")
WORKER_PYTHON=UV.parents[1]/"python.exe"
EVIDENCE=DOCS/"deep_span_mfg_v2_evidence.json"
REPORT=DOCS/"deep_span_mfg_v2_report.md"


def prepare(name,brief,live,envelope=None):
    parsed=intake(name,brief,live and name not in BRIEFS,envelope)
    a=parsed["fields"]
    from ..unified.genome import VehicleDesign
    v=VehicleDesign.selected(name,a)
    layout=v.layout(envelope)
    model=assembly(v,layout)
    checks=walkability_gate(layout,model)
    package=obj(case=name,**{k:v for k,v in model.items() if k!="engineering_release"})
    folder=ROOT/"cad"/(name+"_"+seal(package)[:10])
    if live:
        folder.mkdir(parents=True,exist_ok=True)
        put(folder/"parts.json",package)
    require(sha(folder/"parts.json")==seal(package),"manufacturing instructions drift")
    return folder,parsed,layout,checks,model


def cad(folder,live):
    if live and not (folder/"occt.json").exists():
        temp=folder/"tmp"
        temp.mkdir(exist_ok=True)
        env=environment(temp)
        require(not any("KEY" in k or "TOKEN" in k for k in env),"process isolation")
        cmd=[str(UV),"run","--offline","--no-project","--python",str(WORKER_PYTHON),
             "--script",str(WORKER),str(folder)]
        with (folder/"worker.log").open("ab") as out:
            proc=subprocess.run(cmd,cwd=folder,env=env,stdin=subprocess.DEVNULL,stdout=out,
                                stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        require(proc.returncode==0,"worker failed "+folder.name)
    return read(folder/"occt.json")


def contact(folder,live):
    if live and not (folder/"contacts.json").exists():
        cmd=[str(UV),"run","--offline","--no-project","--python",str(WORKER_PYTHON),
             "--script",str(WORKER),str(folder),"--contact"]
        with (folder/"worker.log").open("ab") as out:
            proc=subprocess.run(cmd,cwd=folder,env=environment(folder/"tmp"),stdin=subprocess.DEVNULL,
                                stdout=out,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        require(proc.returncode==0,"contact audit")
    return read(folder/"contacts.json")


from .physics import screen
from .showcase_views import render,FIGS

def check_cut(name,folder,model,occt,links):
    source=folder/(name+".step")
    step=source.read_bytes()
    require(occt["step_sha256"]==sha(source)==links["step"]
            and sha(folder/"parts.json")==occt["parts_sha256"]
            and sha(folder/"cut.json")==occt["cut_sha256"],"manufacturing binding")
    require(b"AUTOMOTIVE_DESIGN" in step[:1024] and step.rstrip().endswith(b"END-ISO-10303-21;")
            and step.count(b"MANIFOLD_SOLID_BREP")==occt["solids"]==len(model["parts"]),"STEP inventory")
    require(occt["bridge_mm3"]==0 and occt["internal_mm3"]==0 and occt["clearance_mm"]>=180
            and (occt["barrier_mm"] is None or occt["barrier_mm"]>=350),"clearance / clash")
    items=read(folder/"cut.json")["items"]
    planned={r["id"]:r for r in model["parts"] if r["group"][:2] not in ("10","11")}
    require(len(items)==len(planned)==len({p["id"] for p in items}) and all(row["total_mass_kg"]>0 and
            row["length_mm"]>0 and row["quantity"]==1 and row["id"] in planned and
            seal(planned[row["id"]]["shape"])==seal(row["cut_geometry"])
            for row in items),"fabrication inventory")
    require(all(row["material"]==planned[row["id"]]["material"] and row["section"]==planned[row["id"]]["section"] and
                row["length_mm"]==planned[row["id"]]["length_mm"] and
                row["joint"]==planned[row["id"]]["joint"] for row in items),"cut-list identity")
    paths=links.get("rail_contact_paths",[])
    if any(r.get("rail_fixed") for r in planned.values()):
        require(occt.get("reference_reference_mm3")==0 and occt.get("reference_pairs")==[],
                "missing or failed reference interference audit")
    require(links["sizes"]==[len(items)] and len(links["edges"])+len(paths)==len(items)-1,
            "detached components in vehicle")
    roots={k:k for k in planned}
    def root(k):
        while roots[k]!=k:
            roots[k]=roots[roots[k]]
            k=roots[k]
        return k
    for a,b in links["edges"]:
        roots[root(b)]=root(a)
    stock={p["id"]:p for p in model["parts"]}
    require({path[0] for path in paths}=={k for k,p in planned.items() if p["kind"]=="rail_end_seat"},
            "missing rail contact proof")
    for seat,rail,strip,wheel in paths:
        require(stock[seat]["mate_parent_id"]==rail and [stock[k]["kind"] for k in (rail,strip,wheel)]==
                ["HN200 rail","running strip","machined wheel"],"foreign rail contact")
        roots[root(seat)]=root(wheel)
    require(len({root(k) for k in roots})==1,"contact tree")
    return items


def paths(name):
    return DOCS/"cad_step"/(name+".step"),DOCS/"bom"/(name+".json"),DOCS/"bom"/(name+".csv")


def publish(path,data):
    """Restrict replacement to verified, backed-up V2 output files."""
    raw=data if isinstance(data,bytes) else encode(data)
    if path.exists():
        require(not path.is_symlink() and path.resolve()==path.absolute(),"output redirect")
        if path.read_bytes()==raw:
            return
        old=ROOT/"before_xy_qa"/path.relative_to(REPO)
        require(old.is_file() and sha(path)==sha(old),"protect changed file "+path.name)
        import tempfile
        with tempfile.NamedTemporaryFile(dir=ROOT,delete=False) as stage:
            stage.write(raw)
        Path(stage.name).replace(path)
    else:
        path.parent.mkdir(exist_ok=True)
        put(path,raw)


def write_bom(name,folder,items,occt,live):
    step,full,table=paths(name)
    buf=io.StringIO(newline="")
    fields=("id","group","kind","section","material","length_mm","angle_a_deg","angle_b_deg",
            "quantity","unit_mass_kg","total_mass_kg","joint","engineering_release")
    if name=="mfg_34_0m_flagship":
        fields+=("shop_callout",)
    writer=csv.DictWriter(buf,fieldnames=fields,extrasaction="ignore",lineterminator="\n")
    writer.writeheader()
    refs=read(folder/"cut.json")["references"]
    rows=items+refs
    require(len(set(p["id"] for p in rows))==len(rows)==occt["solids"],"solid mapping")
    if "shop_callout" in fields:
        access=("工艺建议：封端前由开口端用工装送入 PL12 隔板至轨中±50 mm，"
                "从管壁外预制槽孔施焊，检验合格再装贴板。禁止盲焊。开槽、传力及疲劳须另行评定。")
        rows=[dict(p,shop_callout=access) if p["kind"] in
              ("portal diaphragm","root chord","cheek doubler","flange doubler")
              and (p["kind"]!="root chord" or p["centroid_mm"][1]>-1500) else p for p in rows]
    if live:
        require(all(p.get("ref_only") and p.get("bom_exclude") for p in refs),
                "unmarked reference in manufacturing BOM")
    rows=[r for r in rows if not r.get("ref_only")]
    writer.writerows(rows)
    files={step:(folder/step.name).read_bytes(),full:(folder/"cut.json").read_bytes(),
           table:buf.getvalue().encode("utf-8-sig")}
    for p,data in files.items():
        if live:
            publish(p,data)
        if p.suffix==".step":
            require(sha(p)==occt["step_sha256"],"STEP mismatch")
        else:
            require(p.read_bytes().replace(b"\r\n",b"\n")==data,"cut-list mismatch")
    return len(rows)


def run_case(name,brief,live,envelope=None):
    folder,parsed,l,checks,model=prepare(name,brief,live,envelope)
    return _case_record(name,folder,parsed,l,checks,model,live)


def _case_record(name,folder,parsed,l,checks,model,live):
    occt=cad(folder,live)
    links=contact(folder,live)
    items=check_cut(name,folder,model,occt,links)
    require(read(folder/"cut.json")["design_sha256"]==model["design_sha256"],"design identity")
    result=screen(items,l,parsed["fields"],model["stock"])
    result["trim_mass_kg"]=sum(p["total_mass_kg"] for p in items if p["kind"]=="trim ballast")
    untrimmed=screen([p for p in items if not (p["kind"].startswith(
        ("hold down","retainer angle","tray ","ballast tray","trim ballast","end stop")))],l,
        parsed["fields"],model["stock"])
    result.update(untrimmed_min_kn=untrimmed["min_reaction_kn"],untrimmed_k=untrimmed["k_ot_work"])
    require(result["wheel_screen"],"support contact / wheel limit")
    bom_lines=write_bom(name,folder,items,occt,live)
    return obj(case=name,design_sha256=model["design_sha256"],folder=folder.name,parsed=parsed,layout=l,gate=checks,cad=occt,
               contact_sha256=seal(links),components=len(links["sizes"]),stock=model["stock"],
               physics=result,bom_lines=bom_lines,vehicle_lines=len(items),files=[p.relative_to(REPO).as_posix() for p in paths(name)])


def report(data):
    lines=["# 下承式 U 形检查车 | V2.2 同源构造复核","",
           "**研究模型，engineering_release = false。不得直接用于制造、载人或现场作业。** "
           "本轮复用四份已封存的流式简报解析记录，回放既有 27.9 m 简报解析记录，仅验证至几何筛查。梁翼根厚 450 mm、尖端厚 250 mm、腹板坡度按输入推定，"
           "横坡计入反力筛查，几何采用局部水平基准。未提供的作业风压、风暴风压、载荷和轮压限值分别按 150 Pa、800 Pa、15 kN 和 35 kN 处理。","",
           "![断面](fig_mfg_cad_v2_4spans_profiles.png)","",
           "## 回读结果","",
           "|桥宽 m|车辆 / 全部实体|质量 kg|左右塔高 mm|总下垂 mm|最小净距（含转向架 / 主体）mm|内部 / 车桥交体积 mm³|车辆连通分量|",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    rows=[data["cases"][k] for k in BRIEFS]
    def span(r):
        return f"{r['parsed']['fields']['span_mm']/1000:g}"
    for r in rows:
        g,c=r["gate"],r["cad"]
        t=g["tower_heights_mm"]
        lines.append(f"|{span(r)}|{r['vehicle_lines']} / {c['solids']}|{r['physics']['dead_mass_kg']:.2f}|"
            f"{t['left']:.0f} / {t['right']:.0f}|{g['total_drop_mm']:.1f}|{c['including_bogie_mm']:.1f} / "
            f"{c['clearance_mm']:.1f}|{c['internal_mm3']:.1f} / {c['bridge_mm3']:.1f}|{r['components']}|")
    lines+=["","车辆包括车轮和侧板，距混凝土最近处小于 180 mm。主体净距扣除贴轨行走机构，保留门架及加劲板。"
            "固定轨道及吊板为参考件。AP214 重新导入后核对每个实体的有效性、外廓与体积，包围盒及分离面筛查后进行 OCCT 求交。"
            "车辆的几何接触连通允许线接触，不能据此推定焊接有效或载荷路径可靠。","",
            "## 站立面与人员通行","",
            "通道名义宽 1 040 mm，校核中部 850 mm。平段走道距梁底 2 250 mm，上弦轴距梁底 1 050 mm，"
            "上下弦轴线相对走道为 +1 200 和 −450 至 −700 mm。门架横梁下缘处净高仅 **1 805 mm**，不满足原 1 950 mm 全程净高目标，"
            "需评估防撞、个人防护装备和动态挠度。导向叉与走行条间隙 14 mm，YZ 腋板顶面与横梁下翼缘重合面积每块 2 040 mm²。","",
            "下表每格为竖向区间 / 最近距离区间（mm）。对混凝土各段与实际水平踏面、平段格栅设计面的距离平方分段求下包络，"
            "含区间端点和交点。踏面标高不含 2 mm 防滑凸条。该值没有考虑手臂活动、姿态、扶手与轨道遮挡，不能证明徒手全覆盖。","",
            "|桥宽 m|底板|腹板|翼缘|","|---|---|---|---|"]
    for r in rows:
        def distance(k):
            v=r["gate"]["standing_distances"][k]
            return " / ".join(f"{v[m][0]:.1f}–{v[m][1]:.1f}" for m in ("vertical_mm","nearest_mm"))
        lines.append("|"+span(r)+"|"+"|".join(map(distance,("soffit","web","wing_soffit")))+"|")
    lines+=["","两侧塔架离外缘均为 400 mm。右侧声屏障单独控制 34 m 桥右塔高度。塔底和 P16 采用格栅，"
            "梯口设闭合位挡杆及铰座，右侧高塔设半圆分段笼箍及五根通长扁钢。弹簧回位、逃生、踏步防滑、笼梯及护栏合规性尚需专项复核，"
            "未作 GB 4053.1 合规认证。","",
            "## 载荷筛查与运输","",
            "|桥宽 m|无托盘及配重时最小反力 kN|配重块 kg|托盘数|最小轨反力 kN|峰值轮压 / 限值 kN|最长模块 m|",
            "|---|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        f=r["physics"]
        lines.append(f"|{span(r)}|{f['untrimmed_min_kn']:.3f}|{f['trim_mass_kg']:.2f}|{r['gate']['trays']}|"
                     f"{f['min_reaction_kn']:.3f}|{f['peak_wheel_kn']:.3f} / {f['wheel_limit_kn']:.1f}|"
                     f"{max(np.diff(r['layout']['cuts']))/1000:.3f}|")
    lines+=["","同源三维框架采用回读重心和质量。LC1 自重，LC2 至 LC6 按作业、偏载、驻车和端塔抗倾覆组合，合计 15 组。"
            "按端面包络并集的面积一阶矩计算风压中心。每轨两组均衡支点，每组四轮，轮压按组平均值乘 1.15。"
            "逐轨要求反力不小于 6 kN 和该工况平均轨载的 8% 二者中的较大值。未校核局部屈曲、风振、制动、沉降及单轮脱空。"
            "钢板配重位于下横梁上的围挡托盘内，设贯穿压紧件。托盘承载、焊缝、紧固和吊装须另算。","",
            "按均布载荷弯矩代理量及运输限长确定接头，优先离折点和轨位 1 100 mm。34 m 桥受限降至 650 mm，"
            "接头强度需独立复核。拆下贯穿螺栓后，各运输面没有贯通的车体构件。制造 CSV 排除轨道及桥体参考行，JSON 另列 references，两者合计与 STEP 逐体对应。"
            "钢材按 7 850 kg/m³。杆件按轴线净长计，斜切按法向截面反投影至端面，异形板以 JSON 轮廓为准。"
            "材料采购、成形展开、公差、螺纹、预紧、驱动与制动均需深化，尚未在 SolidWorks 2018 中实机验收。","",
            "![34 m 构造](fig_mfg_cad_v2_flagship34_details.png)","","## 文件",""]
    for k in BRIEFS:
        lines.append(f"- [{k}](cad_step/{k}.step) · [CSV](bom/{k}.csv) · [JSON](bom/{k}.json)")
    lines+=["","## 抗倾覆与防脱钩","",
        "参照 [GB/T 3811 第 8 章](https://www.codeofchina.com/pdf/1669885139165b22708be6b0e79aa.pdf#page=126) 的倾覆边验算思路，"
        "分别绕左右外轨取矩，自重以整车重心合力计，活载按落点计入，风与横坡取同向。稳定矩除以倾覆矩取较小值。"
        "工作 1.50、风暴 1.25 为本课题判据，未做标准全组合认证。风压中心采用各零件包络沿 X 方向投影的并集近似，未计透风系数。"
        "防脱钩在翼缘下方局部退台，根部厚 6 mm，尖端余厚 3 mm，需复核抗弯、冲击与磨耗。","",
        "|桥宽 m|力臂 mm|工作 K 最小值|风暴 K 最小值|钩净隙 mm|","|---|---:|---:|---:|---:|"]
    for r in rows:
        f=r["physics"]
        lines.append(f"|{span(r)}|{f['lever_mm']:.3f}|{f['k_ot_work']:.4f}|{f['k_ot_storm']:.4f}|{r['gate']['hook_clearance_mm']:.1f}|")
    lines+=["","23.5 m 和 42.6 m 配重按整层选取。去除托盘及配重后分别受抗倾覆和中轨接触控制。质量递增在回读后独立核对。详见[同源整车核验](deep_span_unified_step1_report.md)。"]
    return ("\n".join(lines)+"\n").encode("utf8")


def fingerprints():
    files=[*Path(__file__).resolve().parent.glob("*.py"),REPORT,
           REPO/"IntelligentDesignEngine/tests/test_mfg_cad_v2.py"]
    for name in BRIEFS:
        files.extend(paths(name))
    files.extend(DOCS/(name+"."+ext) for name in FIGS for ext in ("png","svg"))
    import hashlib
    def digest(f):
        data=f.read_bytes()
        if f.suffix in (".py",".md",".svg",".json",".csv"):
            data=data.replace(b"\r\n",b"\n")
        return hashlib.sha256(data).hexdigest()
    return {p.relative_to(REPO).as_posix():digest(p) for p in files}


def _historical_record():
    data=read(EVIDENCE)
    digest=data.pop("sha256")
    require(digest==seal(data) and data["engineering_release"] is False and
            digest=="da889a28f7090c5f997fef779ae492a4e4f53f3e8757ec85615a6f9ba2191ee6",
            "unrecognized V2 archive")
    return data


def replay_published_case(name,brief):
    """Read and verify a specific AP214 publication, never a fresh V4 build."""
    from ..unified.genome import VehicleDesign
    from .norm_gates import headroom_gate
    record=_historical_record()["cases"][name]
    parsed=intake(name,brief,False)
    vehicle=VehicleDesign.selected(name,parsed["fields"])
    folder=ROOT/"cad"/record["folder"]
    model=read(folder/"parts.json")
    require(seal(parsed)==seal(record["parsed"]) and
            folder.name==name+"_"+seal(model)[:10] and model["engineering_release"] is False and
            model["design_sha256"]==vehicle.digest()==record["design_sha256"],"archived design identity")
    dims=headroom_gate(record["gate"]["floor_depth_mm"])
    layout=section_layout(dict(vehicle.fields,rails=vehicle.rails,portal=vehicle.portal_style),
                          floor_mm=dims["floor_mm"])
    # The previous publication encoded the 1500 mm tower width as an integer.
    for side in layout["sides"].values():
        require(side["width"]==1500,"historical tower width")
        side["width"]=1500
    require(seal({k:layout[k] for k in record["layout"]})==seal(record["layout"]),"survey drift")
    checks=walkability_gate(layout,model,historical=True)
    reproduced=_case_record(name,folder,parsed,record["layout"],
                            {k:checks[k] for k in record["gate"]},model,False)
    require(seal(reproduced)==seal(record),"historical V2 replay mismatch")
    return dict(reproduced,layout=layout,gate=checks,historical=True,
                normative_waivers=dims["normative_waivers"],engineering_release=False)


def campaign(live,*,historical=False):
    from ..p4.run_p4_verify import P3,p3
    parents={"p1":p3.p2.P1,"p2":p3.P2,"p3":P3,
             "p4":"1445b8457e32215e2ab4731af1931cba6cc74f6b20b584e5040d2cc04a144be8"}
    for stage,expected in parents.items():
        prior=read(DOCS/("deep_span_"+stage+"_evidence.json"))
        require(prior["sha256"]==expected,"parent seal")
    if historical:
        from .history import verify_bindings
        require(not live,"historical replay is read-only")
        old=_historical_record()
        require(parents==old["parents"],"historical parents")
        binding=verify_bindings(REPO,old["bindings"],fingerprints(),
                                "6acd7f026741a164a0f211c58b09677cde6ba97d")
    cases={}
    for name,brief in BRIEFS.items():
        cases[name]=replay_published_case(name,brief) if historical else run_case(name,brief,live)
        if live:
            print(name,cases[name]["cad"]["solids"],"solids",flush=True)
    require(all(np.diff([v["physics"]["dead_mass_kg"] for v in cases.values()])>0),"series mass")
    receipts=[r for row in cases.values() for r in row["parsed"]["receipts"]]
    from .nl_design_cli import preview_from_brief
    extra=preview_from_brief("桥面总宽 27.9 m，单箱梁底板宽 15.6 m，梁高 3.45 m，轨距 10.3 m。设计单层不伸缩检查车，单轮轮压上限 35 kN，作业风压 180 Pa，优先经济快交。",False)
    receipts.extend(extra["receipts"])
    if historical:
        require(extra["receipts"]==old["cli_smoke"]["receipts"] and
                len(receipts)==old["sse_streams"] and sum(r["tokens"] for r in receipts)==old["tokens"],
                "archived transcript binding")
        return obj(status="PASS",historical=True,sha256=seal(old),binding=binding,
                   assemblies=len(cases),normative_waivers={k:v["normative_waivers"] for k,v in cases.items()})
    result=obj(cli_smoke=extra,revision='2.2',cases=cases,parents=parents,sse_streams=len(receipts),
               tokens=sum(r["tokens"] for r in receipts),mode="unified geometry and frame screen")
    if live:
        import tempfile
        tmp=Path(tempfile.mkdtemp(dir=ROOT,prefix="publication_"))
        render(cases,tmp)
        for name in FIGS:
            for ext in ("svg","png"):
                f=tmp/(name+"."+ext)
                publish(DOCS/f.name,f.read_bytes())
        publish(REPORT,report(result))
    result["bindings"]=fingerprints()
    result["sha256"]=seal(result)
    if live:
        publish(EVIDENCE,result)
    require(encode(read(EVIDENCE))==encode(result),"manufacturing seal mismatch")
    return obj(status="PASS",sha256=result["sha256"],parents=parents,streams=len(receipts),
               assemblies=len(cases),internal_mm3=sum(r["cad"]["internal_mm3"] for r in cases.values()),
               bridge_mm3=sum(r["cad"]["bridge_mm3"] for r in cases.values()))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--online",action="store_true")
    group.add_argument("--offline",action="store_true")
    print(encode(campaign(parser.parse_args().online)).decode())

