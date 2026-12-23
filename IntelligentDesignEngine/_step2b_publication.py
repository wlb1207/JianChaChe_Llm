"""Publication from measured Step 2B values only. Deterministic SVG and 300 dpi PNG."""
from __future__ import annotations

import io
import itertools
import sys
from pathlib import Path
from xml.etree import ElementTree

from .skeleton_model import GROUP_NAMES as NAMES

INK,GRAY,LINE = "#112F43","#4C6374","#CCD9DE"
TEAL,BLUE,ORANGE = "#00786D","#355D94","#B44A1B"
DPI=300
TITLE="桥梁检查车的力学诊断与约束重平衡"
DESC="Step 2B | engineering_release: false"


def _text(ax,x,y,s,size=7.2,color=INK,align="left",bold=False):
    ax.text(x,y,s,fontsize=size,ha=align,va="center",color=color,
            fontweight="bold" if bold else "normal",clip_on=False)


def _box(ax,x,y,w,h,c):
    from matplotlib.patches import Rectangle
    ax.add_patch(Rectangle((x,y),w,h,fc=c,ec="none",lw=0))


def _title(ax,key,title):
    _text(ax,0,98,key,10.8,TEAL,bold=True)
    _text(ax,6.5,98,title,9.3,bold=True)
    _box(ax,0,93.7,100,.45,LINE)


def _last(data,k):
    return data["question_ledgers"][k]["versions"][-1]


def _panel_a(ax,data):
    _title(ax,"a","L4_01 自动终选的应变能与利用率")
    diag = _last(data,"L4_01")["diagnostics"]
    energy = diag["cases"]["LC2"]["strain_energy_share_pct"]
    stress = {v["group"]:100*v["utilization"] for v in diag["stress_hotspots"]}
    buckling = {v["group"]:100*v["utilization"] for v in diag["buckling_critical_groups"]}
    order = sorted(energy,key=lambda g:-energy[g])
    _text(ax,0,88.5,"构件组",7.1,GRAY)
    starts = (17,45.5,74)
    for x,title in zip(starts,("应变能占比","应力利用率","稳定利用率")):
        _text(ax,x+12.5,88.5,title,7.1,GRAY,"center")
    for i,g in enumerate(order):
        y = 81.5-i*(67.5/(len(order)-1))
        _text(ax,0,y,NAMES[g],7.3,TEAL if energy[g]>50 else INK,bold=energy[g]>50)
        for x,vals,c in zip(starts,(energy,stress,buckling),(TEAL,BLUE,ORANGE)):
            if g in vals:
                v = vals[g]
                _box(ax,x,y-1.35,16.6,2.7,"#E5ECEF")
                _box(ax,x,y-1.35,16.6*v/100,2.7,c)
                _text(ax,x+25.5,y,f"{v:.1f}",6.9,INK,"right")
            else:
                _text(ax,x+25.5,y,"—",7.,GRAY,"right")
    _text(ax,0,4.3,"单位为 %。能量取 LC2，利用率取 11 工况包络。",6.7,GRAY)


def _panel_b(ax,data):
    _title(ax,"b","L4_01 三轮评估的约束余量")
    cards = data["question_ledgers"]["L4_01"]["versions"]
    series = [("frequency","避频",ORANGE,"o"), ("adhesion","黏着",TEAL,"s"),
              ("wheel","轮压",BLUE,"^"), ("clearance","净空","#6E5277","D")]
    xs = [17,55,93]
    for i,(_,name,c,marker) in enumerate(series):
        ax.plot(17+i*21,87.2,marker=marker,c=c,ms=4.3,ls="none")
        _text(ax,20+i*21,87.2,name,7.1)
    _text(ax,0,87.2,"余量 %",6.9,GRAY)
    vals = [[100*c["margins"][k] for c in cards] for k,*_ in series]
    lo = min(-50,25*(min(map(min,vals))//25))
    hi = max(50,25*(-(-max(map(max,vals))//25)))
    def yy(v):
        return 19+(v-lo)*59/(hi-lo)
    for y in range(int(lo),int(hi)+1,25):
        _text(ax,10.5,yy(y),str(y),6.8,GRAY,"right")
        ax.plot([13,97],[yy(y)]*2,color=GRAY if y==0 else LINE,
                lw=.8 if y==0 else .45,ls=(0,(3,2)) if y==0 else "-",zorder=0)
    for (_,name,c,marker),values in zip(series,vals):
        ax.plot(xs,[yy(x) for x in values],lw=1.45,marker=marker,ms=3.7,mec="white",mew=.42,c=c)
    for x,card in zip(xs,cards,strict=True):
        _text(ax,x,11.8,card["version"],7.8,INK,"center",True)
        _text(ax,x,4.3,"实算" if card["badge"]=="ANSYS_VERIFIED" else "快筛",6.8,GRAY,"center")


def _panel_c(ax,data):
    _title(ax,"c","六题自动终选的整机安全余量")
    keys = ("kq","wheel","frequency","buckling","joint")
    xs = [28.6+15.75*i for i in range(len(keys))]
    _text(ax,0,88,"题号",7.1,GRAY)
    for x,s in zip(xs,("抗倾覆","轮压","避频","屈曲","节点")):
        _text(ax,x,88,s,7.1,GRAY,"center")
    for i,key in enumerate(data["benchmark"]):
        row = _last(data,key)
        y = 79-i*10.35
        _text(ax,0,y,key,7.2,INK,bold=row["badge"]=="ANSYS_VERIFIED")
        _text(ax,18.6,y,"实" if row["badge"]=="ANSYS_VERIFIED" else "估",6.65,
              TEAL if row["badge"]=="ANSYS_VERIFIED" else GRAY,"right")
        for x,k in zip(xs,keys):
            value = 100*row["margins"][k]
            color = "#F9DECA" if value<5 else "#E6F0F0" if value<20 else "#AED8D1" if value<50 else "#438378"
            _box(ax,x-7.52,y-4.72,15.04,9.44,color)
            _text(ax,x,y,f"{value:.1f}",7.5,("white" if value>=50 else INK),"center")
    for x,text,c in ((0,"< 5", "#F9DECA"),(24,"5–20","#E6F0F0"),(48,"20–50","#AED8D1"),(75,"≥ 50%","#438378")):
        _box(ax,x,13.5,5.5,3.8,c)
        _text(ax,x+7,15.4,text,6.7,GRAY)
    _text(ax,0,4.3,"实表示有实算响应，估表示结构快筛。正值表示有余量。",6.55,GRAY)


def _panel_d(ax,data):
    _title(ax,"d","上弦锁定后的重平衡与跨题迁移")
    comp = data["lock_and_resolve"]["comparison"]
    before, after = comp["before"],comp["after"]
    _text(ax,0,87.7,"L4_01 实算",7.3,bold=True)
    for x,text in zip((54,76,99),(before["version"],"锁定后","差值")):
        _text(ax,x,87.7,text,7.1,GRAY,"right")
    for i,(k,name,prec) in enumerate((("mass_kg","整机质量 / kg",1),("wheel_kn","单轮轮压 / kN",2),
                                      ("f1_hz","一阶频率 / Hz",4),("max_usum_mm","最大位移 / mm",2))):
        y = 79.2-8.15*i
        if i%2==0:
            _box(ax,0,y-3.85,100,7.7,"#EEF4F5")
        _text(ax,1.5,y,name,7.15)
        for x,row in ((54,before),(76,after)):
            _text(ax,x,y,f"{row[k]:.{prec}f}",7.,INK,"right")
        _text(ax,99,y,f"{comp['delta'][k]:+.{prec}f}",7.,BLUE,"right")
    cfg = data["lock_and_resolve"]["versions"][-1]["design"]
    _text(ax,0,45,f"上弦锁定为 100 × 100 × 6 mm，重算选用 {cfg['wheel_count']} 轮。",6.7,GRAY)
    _box(ax,0,39.7,100,.45,LINE)
    _text(ax,0,33.6,"迁移题",7.25,bold=True)
    _text(ax,49,33.6,"轮数",7.1,GRAY,"center")
    _text(ax,83,33.6,"候选评估次数",7.1,GRAY,"center")
    hits = [r for r in data["memory_comparison"] if r["source"]]
    for i,row in enumerate(hits):
        y = 24.6-9.3*i
        _text(ax,0,y,row["source"]+" → "+row["case_id"],7.)
        for x,key in ((49,"rounds"),(83,"evaluations")):
            _text(ax,x-4.6,y,str(row["cold_"+key]),7.5,BLUE,"right",True)
            _text(ax,x,y,"→",7.,GRAY,"center")
            _text(ax,x+4.6,y,str(row["warm_"+key]),7.5,TEAL,bold=True)
    _text(ax,0,4.3,"冷启动 → 记忆热启动。仅统计候选评估，不计求解器耗时。",6.55,GRAY)


def _layout(fig,qa):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    boxes = [(t,t.get_window_extent(renderer)) for ax in fig.axes for t in ax.texts]
    overlaps = [(s.get_text(),t.get_text()) for (s,a),(t,b) in itertools.combinations(boxes,2) if a.overlaps(b)]
    clipped = [t.get_text() for t,b in boxes if not all(fig.bbox.contains(*v) for v in b.get_points())]
    bounds = [[v*72/fig.dpi for v in ax.get_window_extent(renderer).bounds] for ax in fig.axes]
    if (overlaps or clipped or any(abs(a[j]-b[j])>1.5 for a,b in itertools.combinations(bounds,2)
                                  for j in (2,3)) or any(abs(bounds[i][j]-bounds[k][j])>1.5
                                  for i,k,j in ((0,1,1),(2,3,1),(0,2,0),(1,3,0)))):
        raise ValueError(f"figure preflight failed {overlaps} {clipped}")
    if qa:
        scripts = Path.home()/".codex/skills/nature-figure/scripts"
        if scripts.is_dir():
            sys.path.insert(0,str(scripts))
            try:
                from audit_panel_alignment import require_matplotlib_panel_alignment
                require_matplotlib_panel_alignment(fig,json_out=qa/"figure.alignment.json",
                    overlay_svg=qa/"figure.alignment.svg",tolerance_pt=1.5,gutter_tolerance_pt=1.5,strict=True)
            finally:
                sys.path.remove(str(scripts))
    return len(boxes)


def render(data,*,qa=None):
    import matplotlib as mpl
    from matplotlib import font_manager
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from PIL import Image
    fonts = {f.name for f in font_manager.fontManager.ttflist}
    family = next((name for name in ("Microsoft YaHei","Noto Sans CJK SC","Source Han Sans SC") if name in fonts),None)
    if not family:
        raise RuntimeError("missing Chinese sans-serif font")
    svg,png = io.BytesIO(),io.BytesIO()
    with mpl.rc_context({"font.family":"sans-serif","font.sans-serif":[family,"DejaVu Sans"],
                         "font.size":7.2,"svg.fonttype":"none","pdf.fonttype":42,"svg.hashsalt":"Step2B-20261223",
                         "text.usetex":False,"axes.unicode_minus":False,"savefig.facecolor":"white","figure.facecolor":"white"}):
        fig = Figure(figsize=(220/25.4,168/25.4),dpi=DPI)
        FigureCanvasAgg(fig)
        axes = fig.subplots(2,2)
        fig.subplots_adjust(left=.028,right=.973,bottom=.022,top=.967,wspace=.10,hspace=.105)
        for ax, draw in zip(axes.flat,(_panel_a,_panel_b,_panel_c,_panel_d),strict=True):
            ax.set(xlim=(0,100),ylim=(0,100))
            ax.set_axis_off()
            draw(ax,data)
        count = _layout(fig,qa)
        fig.savefig(svg,format="svg",metadata={"Title":TITLE,"Description":DESC,"Date":None})
        fig.savefig(png,format="png",dpi=DPI,metadata={"Title":TITLE,"Description":DESC})
        if qa:
            fig.savefig(qa/"figure.pdf",format="pdf",metadata={"Title":TITLE,"Subject":DESC,"CreationDate":None})
        fig.clear()
    doc = ElementTree.fromstring(svg.getvalue())
    if len(doc.findall(".//{*}text"))!=count or doc.findall(".//{*}image"):
        raise ValueError("expected editable text and vectors")
    with Image.open(png) as img:
        if img.format!="PNG" or min(img.size)<1800 or max(abs(d-DPI) for d in img.info["dpi"])>.02:
            raise ValueError("expected a .png raster at the specified resolution")
        data["figure_audit"]=dict(text_count=count,overlap=0,clipped=0,font=family,dpi=DPI,
                                  dimensions_px=list(img.size),engineering_release=False)
    return svg.getvalue(),png.getvalue()


def _runs(d):
    cards = d["question_ledgers"]["L4_01"]["versions"]
    return {"L1_01 终选":_last(d,"L1_01")["diagnostics"],"L4_01 初案":cards[0]["diagnostics"],
            "L4_01 自动终选":cards[-1]["diagnostics"],
            "L4_01 局部锁定":d["lock_and_resolve"]["versions"][-1]["diagnostics"]}


def _tube(v):
    return "×".join(f"{x:g}" for x in v)


def _peak(row):
    g,v = max(row["strain_energy_share_pct"].items(),key=lambda p:p[1])
    return f"{NAMES[g]} {v:.1f}%"


def _vehicle_table(d):
    rows = [
        "",
        "### 整机分项校核与未决条件",
        "",
        "表中的分项稳定系数均为恢复矩与相应分项倾覆矩之比，判据为大于 1。"
        "制动力列给出工作态需求与黏着上限。驻车列给出剩余抗滑阻力需求，须由另设夹轨器或锚固装置承担。",
        "",
        "| 题号 | 工况Ⅰ | 工况Ⅱ | 驻车风暴 | 工作需用 / 可用 kN | 驻车另需 kN | 配重 kg | 净距 mm |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for key in (*d["benchmark"],"V_lock"):
        v = d["lock_and_resolve"]["versions"][-1] if key=="V_lock" else _last(d,key)
        w = v["diagnostics"]["whole_vehicle"]
        rows.append(f"| {key} | {w['kq_case1']:.3f} | {w['kq_case2']:.3f} | {w['kq_park']:.3f} | "
                    f"{w['required_brake_kn']:.2f} / {w['adhesion_kn']:.2f} | {w['required_park_clamp_kn']:.2f} | "
                    f"{v['design']['counterweight']['mass_kg']:.0f} | {w['clearance_mm']:.1f} |")
    rows.extend(["",
        "六题均以双侧驱动制动为前提。驻车抗倾覆通过后，仍须核实额定抗滑能力。"
        "另四题仍需三维实算。高障碍物方案采用铝合金端塔与护栏，钢铝界面的绝缘、连接及疲劳需要专门复核。",
        "",
        "图中 Kq 和净空余量取实际值除以下限再减 1，轮压、屈曲和节点余量为 1 减需求与承载力之比。"
        "带外频率余量取距最近边界的距离除以该边界频率，带内取负的最近距离除以带宽。"
        "黏着余量取可用力与需求力之差除以二者的较大值。不同列的百分数各有基准，不能相加。"])
    return rows


def _screen_table(d):
    rows = ["","### 终选前后的同骨架复核","",
        "下表采用送算前保存的快筛值和同一骨架的实算结果。位移为 11 工况合位移包络，"
        "两种模型的网格、板弯曲表示和 LC10 横坡假设有差异。频率为快筛无预应力值与实算预应力值。"
        "应力列为包络利用率，各项按快筛在前、实算在后排列。","",
        "| 方案 | 一阶频率 Hz | 最大合位移 mm | 应力利用率 | 压杆利用率 |",
        "|---|---:|---:|---:|---:|"]
    for label,v in (("L1_01 V1",_last(d,"L1_01")),("L4_01 V2",_last(d,"L4_01")),
                    ("L4_01 V_lock",d["lock_and_resolve"]["versions"][-1])):
        s = v["prior_screen"]
        rows.append(f"| {label} | {s['f1_hz']:.4f} / {v['f1_hz']:.4f} | "
                    f"{s['max_usum_mm']:.3f} / {v['max_usum_mm']:.3f} | "
                    f"{s['stress_utilization']:.1%} / {v['stress_utilization']:.1%} | "
                    f"{s['buckling_utilization']:.1%} / {v['buckling_utilization']:.1%} |")
    v = _last(d,"L4_01")
    delta = v["prior_screen"]["stress_utilization"]-v["stress_utilization"]
    fast = v["prior_screen"]["stress_hotspot"]
    solved = v["diagnostics"]["stress_hotspots"][0]
    rows.extend(["",f"L4_01 V2 的快筛峰值应力利用率比实算高 {100*delta:.1f} 个百分点。"
                 f"快筛由 {fast['case']} 的{NAMES[fast['group']]}控制，实算由 {solved['case']} 的{NAMES[solved['group']]}控制。"
                 "简化模型对局部踏载采用简支板弯曲与平面内应力的范数相加。"
                 "端点集中力在简化模型中按简支横肋估算弯矩，三维壳梁模型可以通过相邻板和横肋重分配。"
                 "三个已选案例不能代表独立测试集，尚不能据此校准快筛偏差。"])
    return rows


def _selection_table(d):
    keys = ("mass","stiffness","overturning_safety","wheel_pressure","obstacle_reach","cost","stock_lead_time")
    ledgers = list(d["question_ledgers"].values())+[d["lock_and_resolve"]]
    rows = [
        "","### 七项目标的排序依据","",
        "对合同允许的候选集 $\\mathcal C$，先排除违反硬锁或校核条件的方案。"
        "总师的提案通过时结束该轮，进入数值微调时对同轮可行候选按下式择优。",
        "",
        "$$J(s)=\\sum_{i=1}^{7} w_i g_i(s),\\qquad w_i\\geq 0,\\quad \\sum_i w_i=1,"
        "\\qquad s^*=\\arg\\min_{s\\in\\mathcal C,\\,c_j(s)\\leq 0}J(s).$$",
        "",
        "七项依次为质量、刚度、抗倾覆、轮压、越障、造价与现货交期。"
        "质量除以合同目标值，缺省按 6000 kg 归一。刚度项取弦端和跨中挠度利用率与 3 Hz 除以基频三者的最大值。"
        "抗倾覆和越障分别取下限与实值之比，轮压取实值与上限之比。"
        "造价按材料、加工、轮组和配重估值除以 7.5 万元。交期用钢种、轮数、附加支撑、制动及构型的离散罚值表示。"
        "后两项均为研究代理量，尚无供应商报价或交货承诺。",
        "",
        "| 任务 | 相对权重（按上列顺序） | 末轮可行数 / 参评数 | 入选时 J | 复核后 J |",
        "|---|---|---:|---:|---:|"]
    for ledger in ledgers:
        last = ledger["versions"][-1]
        key = ledger["case_id"]
        weights = d["contracts"][key]["objective_weights"]
        scale = min(v for v in weights.values() if v>0)
        score = "、".join(f"{weights[k]/scale:g}" for k in keys)
        trials = [r for r in ledger["attempts"] if r["version"]==last["version"]]
        feasible = [r for r in trials if r["status"]=="CRITIC_ACCEPTED"]
        chosen = min(feasible,key=lambda r:(r["score"],r["skeleton_sha256"]))
        if chosen["skeleton_sha256"]!=last["skeleton_sha256"]:
            raise ValueError("inconsistent objective ranking")
        actual = f"{last['objective_score']:.4f}" if last["prior_screen"] else "—"
        rows.append(f"| {key} {last['version']} | {score} | {len(feasible)} / {len(trials)} | "
                    f"{chosen['score']:.4f} | {actual} |")
    rows.extend(["","复核后 J 用同一骨架的实算响应重新计算。破折号表示未实算。"
                 "每题只对本轮实评候选作比较，不能据此声称连续设计空间的全局最优。"])
    return rows


def _dimensions(k,g):
    l = g["layout"]
    return (f"| {k} | {l['lower_y_mm']:g} / {l['walkway_y_mm']:g} / {l['upper_y_mm']:g} | "
            f"{l['waist_y_mm'][0]:g} / {l['waist_y_mm'][1]:g} | {l['portal_headroom_mm']:g} | "
            f"{l['tower_top_mm']:.2f} | {l['tower_guard_height_mm']:g} | {g['outer_z_mm'][0]:g} 至 {g['outer_z_mm'][1]:g} |")


def _clearance_line(k,r):
    w = r["whole_vehicle"]
    z = w["directional_clearance"]["zones"]
    ctrl = min(z,key=lambda v:v["closest_mm"])
    return (f"| {k} | {min(v['initial_mm'] for v in z):.3f} | {w['clearance_mm']:.3f} | "
            f"{w['isotropic_clearance_mm']:.3f} | {ctrl['zone']} |")


def write_report(d):
    runs = _runs(d)
    a,b,c,lock = runs.values()
    m0 = b["modal"]["modes"][0]
    x,y,z = d["question_ledgers"]["L4_01"]["versions"]
    cards = d["lock_and_resolve"]
    change = cards["comparison"]["delta"]
    zones = c["cases"]["LC2"]["groups"]["lower_chord"]["energy_by_zone_pct_of_total"]
    ref = c["whole_vehicle"]["original_split_reference"]
    ucb = d["question_ledgers"]["L1_02"]["versions"][0]["diagnostics"]["surrogate"]["ucb95"]
    lines = [
        "# 桥梁检查车的三维力学诊断与约束重平衡",
        "",
        "论文第 3.4、5.3 与 5.4.3 节研究材料　｜　Step 2B　｜　`engineering_release: false`",
        "",
        f"六道合同完备题均在三轮内取得满足本研究约束的候选。两道代表题共核验四个三维模型、44 个静力结果集与 24 个预应力模态。"
        f"L4_01 初案的一阶频率为 {b['modal']['f1_hz']:.3f} Hz，处在人行激励避让带内。"
        f"修正后升至 {c['modal']['f1_hz']:.3f} Hz，锁定上弦后为 {lock['modal']['f1_hz']:.3f} Hz。"
        "另四道题仅有快筛证据。所有试验使用离线确定性策略，未评测在线模型。"
        "六题均需另核驻车抗滑装置，结果不用于工程放行。",
        "",
        "![三维诊断、修正轨迹、整机余量与迁移对照](fig_wave5_step2b_diagnostics_and_loop.svg)",
        "",
        "**图注**　a 为 L4_01 自动终选的 LC2 静态应变能分解和全谱峰值，横条统一取 0–100%，横线表示未出现受压或不适用。"
        "b 为同一题的候选演进，V1 为快筛，阈值线为零。c 汇总六题自动终选，橙色标出小于 5% 的余量。"
        "d 比较局部锁定前后的真算结果及两个不同合同的顺序迁移。各点为确定性单次评估，不表示重复试验均值。",
        "",
        "## 3.4 同源骨架与三维诊断",
        "",
        "### 3.4.1 几何、支承与载荷",
        "",
        "以轨道中点为 x 原点，梁底 y = 0，z 沿桥纵向。只读母型 build_spliced_wireframe(4,5) 的中跨下弦、走道支承、"
        "两层腰杆、上弦相对标高分别为 0、454、844.78、1204.78、1599.78 mm。下表采用任务指定的名义尺寸。"
        "以外轮廓控制 1350 mm 限宽，走道板宽 1200 mm，主桁轴线与吊点位于 z = ±600 mm。",
        "",
        "| 交付骨架 | 下弦 / 板面 / 上弦 y mm | 腰杆 y mm | 门架净高 mm | P16 板面 y mm | 顶护栏高 mm | 外廓 z mm |",
        "|---|---|---|---:|---:|---:|---|",
        *[_dimensions(k,g) for k,g in d["geometry"].items()],
        "",
        "下承式 U 形主桁深 1600 mm。板面距下弦 450 mm，上弦轴线高出板面 1150 mm，终选上弦顶缘兼作主护栏。"
        "四柱端塔的外包为 950 × 1350 mm，60 × 60 × 5 mm 主柱轴距为 890 × 1290 mm。"
        "两块 4 mm 钢制 P16 落在顶框上，板边四侧各悬出 30 mm，顶面至框梁轴线 34 mm。"
        "顶部护栏两道闭合，作业入口、安全门与登塔通路需另行设计。花纹、防滑层及连接细节未计入板厚。",
        "",
        "轨道吊挂接口区包含吊耳、箱形横梁和短立柱。吊耳在 y = 0 接触轨道基准，150 mm 箱梁中心距轨面 110 mm，"
        "梁顶距梁底 35 mm。立柱贯通上、下弦，角隅与肩部平联收在车宽内，中部按 700 mm 宽的连续通行带检查净高。"
        "桁架与端塔越障区独立按 150 mm 下限检查。静态实体距离及接口接触由 [Step 2C](wave5_step2c_delivery_report.md) 给出。",
        "",
        "对沿 z 挤出的桥界，逐工况将上弦、端塔节点的平移投影至各自的分离面法向，逐区扣除向桥侧最大接近量。"
        "保留初始最小间距减去全车任意方向最大合位移的球形估计作对照。该估计把远处的下挠和沿桥侧摆也当作接近桥界。"
        "分区投影用于小位移筛查，未包含截面转角、制作误差或行走扫掠。",
        "",
        "| 模型 | 初始最小 mm | 法向扣减后 mm | 整车球形估计 mm | 控制分区 |",
        "|---|---:|---:|---:|---|",
        *[_clearance_line(k,r) for k,r in runs.items()],
        "",
        "Tier 1 沿用母型节间与伸展规则，Tier 2 分别生成左右节间。K 撑膝点落在分段竖杆上，X 撑交点共用节点。"
        "FRXFR 中跨两端留框，内部布置交叉撑。L4_02 按独立支承边保留 80 mm 高差。",
        "",
        "按无端部释放的焊接空间刚架检查连通性、截面、板边闭合及支承矩阵。每个连通分量的零能运动仅剩六个刚体运动。"
        "四个支承点均限制竖向与制动方向位移，左轨同时限制横向位移，右轨允许横向浮动。六个刚体运动的约束秩须为 6。"
        "下弦水平横联、平面斜撑与板下横框共同传力。中心线与理想板面未计全部节点偏心、开孔及制造间隙。",
        "",
        "采用 BEAM188 二次插值空心 HREC 截面和 SHELL181 铺板，截面按 H、B 和四个壁厚输入。"
        "采用 `SECOFFSET,TOP` 标定踏面。用 `CERIG` 逐点连接肋轴与板面，在 RST 内逐对核实转角和偏心位移。外力矩计入板质心相对顶面的半厚法向偏置。"
        "先按体积与材料密度求质量、重心，按每轮 40 kg 计行走机构质量。配重按实际 x 坐标线性分配至相邻节点。"
        "质量未计全部附件、焊缝及驱动电气系统，不能作为采购重量。",
        "",
        "| 工况 | 施加载荷及评价口径 |",
        "|---|---|",
        "| LC1 | 杆、板、轮组及配重的重力，取 9.80665 m/s² |",
        "| LC2 | 自重加额载的 50% 在跨中、50% 由长臂侧 P16 的四个顶框支点均分，等长时取右端 |",
        "| LC3 | 自重加跨中 50%、左右端各 25% 的对称满载 |",
        "| LC4 | 满载在两片桁架间按 20% 与 80% 偏置 |",
        "| LC5 | 不含自重的悬臂端横肋中点单力，取额载的 50%，用于刚度增量 |",
        "| LC6 | 自重与对称满载叠加制动，研究减速度 0.30 m/s²，结构动力系数 1.5 |",
        "| LC7 | 自重加 3.5 kN 集中踏载，在跨中板 100×100 mm 区域作一致节点分配 |",
        "| LC8、LC9 | LC2 分别叠加正、反 x 向工作风 |",
        "| LC10 | 偏载、最不利向工作风与横坡。四批统一取不小于 3% 的侧倾敏感性值 |",
        "| LC11 | 空载自重、合同横坡与驻车风暴 |",
        "",
        "代表题合同横坡均为 0%。四批实算的 LC10 统一附加 3% 横坡敏感性，11 组外载合力与合矩各异。"
        "风荷载按杆件投影面积分配，双片遮挡按单片 0.65、体型系数按 1.30 建模，均为研究假设。"
        "11 个独立静力工况关闭预应力更新，依次执行 LC1、LC3 至 LC11、LC2。另起分析用同一 LC2 向量建立预载，"
        f"与静力 LC2 的全节点平移最大差为 {max(v['modal']['preload_max_diff_mm'] for v in runs.values()):.3e} mm。"
        "独立预加载和模态均启用 `PSTRES,ON`，Block Lanczos 提取前六阶。人员活载提供预载，未附加人员振动质量。",
        "",
        "### 3.4.2 数值验收与响应来源",
        "",
        "外力台账与二进制支反力以同一全局原点求和。逐工况检查三个力分量与三个力矩分量，"
        "绝对残差上限分别为 0.01 N 和 2 N·mm。全节点合位移峰值必须小于 500 mm。"
        "该值只用于排除刚体漂移。工作挠度按 LC2、LC3 减 LC1 及 LC5 纯活载，在相同弦杆测点分别与 L/800、L′/400 或更严合同值比较。",
        "",
        "| 实算模型 | 梁 / 壳单元 | 耦合对 | ERROR / 警告 | 最大力残差 N | 最大力矩残差 N·mm | 合位移 mm | 一阶 Hz | LC2 主导组 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for label,diag in runs.items():
        r = diag["receipt"]
        lines.append(f"| {label} | {r['element_count']['beam188']} / {r['element_count']['shell181']} | "
                     f"{r['coupled_node_pairs']} | {r['error_count']} / {r['warning_count']} | {r['max_force_residual_n']:.3e} | "
                     f"{r['max_moment_residual_nmm']:.4f} | {r['max_usum_mm']:.3f} | {r['f1_hz']:.4f} | {_peak(diag['cases']['LC2'])} |")
    neg=max(cas["negative_energy_fraction"] for v in runs.values() for cas in v["cases"].values())
    diff=max(cas["max_sene_difference_nmm"] for v in runs.values() for cas in v["cases"].values())
    lines.extend(["",
        "四份作业均未报告求解器警告。每个 MASS21 等向质量使用单个实常数。所有走道板和 P16 的支承线均检查偏心约束，未发现 P35 刚体漂移。",
        "",
        "每个静力结果集逐单元导出 `ETABLE,estore,SENE`，与 `.rst` 内 ENG 第二项逐值核对。"
        f"最大绝对差为 {diff:.3e} N·mm。按带符号原值求和，负值绝对和占净能量的最不利比例为 {100*neg:.5f}%，"
        "研究验收上限为 0.01%。能量份额是本工况柔度敏感性的线索，单独使用不能证明构件可以删除。"
        "空心梁正应力取两端轴向及双向弯曲角点包络，壳应力为两面四角点 von Mises 峰值。未将壳板作为轴压杆。",
        "",
        "| 模型 | 前六阶频率 / Hz | 一阶主方向 | 最大模态应变能组 | 静力主控 | 该工况最大能量组 |",
        "|---|---|---|---|---|---|"])
    for label,diag in runs.items():
        freqs = "、".join(f"{v:.3f}" for v in diag["modal"]["frequencies_hz"])
        mode = diag["modal"]["modes"][0]
        lines.append(f"| {label} | {freqs} | {mode['dominant_axis']} | {_peak(mode)} | "
                     f"{diag['governing_load_case']} | {_peak(diag)} |")
    lines.extend(["","### 3.4.3 自动终选的全谱病历","",
        "下表给出 L4_01 自动终选的 11 工况。静力主控工况取应力、轴压稳定或增量挠度利用率最大者。"
        "整机主控约束另按全部约束的最小归一化余量确定。",
        "",
        "| 工况 | 载荷 | 合位移 mm | 主导应变能组 | 应力利用率 | 稳定利用率 | 最大力残差 N | 最大力矩残差 N·mm |",
        "|---|---|---:|---|---:|---:|---:|---:|"])
    for i in range(1,12):
        v = c["cases"][f"LC{i}"]
        res = v["residual_n_nmm"]
        lines.append(f"| LC{i} | {v['title']} | {v['max_usum_mm']:.3f} | {_peak(v)} | {v['stress_utilization']:.1%} | "
                     f"{v['buckling_utilization']:.1%} | {max(map(abs,res[:3])):.3e} | {max(map(abs,res[3:])):.4f} |")
    lines.extend(["","**LC5 单点加载的测点分解**","",
        "LC5 直接提取端横肋加载节点的竖向位移，用两侧相邻弦端的平均竖向位移分离横肋局部弯曲。"
        "表中按向下的绝对值列示，柔度为加载点位移与集中力之比。研究中对加载点另按悬臂挠度限值核对。",
        "","| 实算方案 | 集中力 kN | 弦端均值 mm | 肋局部弯曲 mm | 加载点 mm | 柔度 mm/kN | 限值利用率 |",
        "|---|---:|---:|---:|---:|---:|---:|"])
    for label,diag in runs.items():
        v = diag["cases"]["LC5"]
        p = v["point_compliance"]
        lines.append(f"| {label} | {v['live_n']/1000:.3f} | {abs(sum(p['end_displacements_mm']))/2:.3f} | "
                     f"{abs(p['local_rib_bending_mm']):.3f} | {abs(p['vertical_displacement_mm']):.3f} | "
                     f"{p['compliance_mm_per_kn']:.4f} | {p['utilization']:.1%} |")
    lines.extend(["","**L4_01 自动终选的构件包络**","",
                  "| 构件组 | 热点工况 / 编号 | 峰值 MPa | 应力利用率 | 稳定工况 | λ | φ | 屈曲利用率 |",
                  "|---|---|---:|---:|---|---:|---:|---:|"])
    cols = c["whole_vehicle"]["columns"]
    for row in c["stress_hotspots"]:
        g = row["group"]
        col = cols.get(g)
        tail = (f"{col['case']} | {col['slenderness']:.1f} | {col['phi']:.3f} | {col['utilization']:.1%}"
                if col else "— | — | — | —")
        lines.append(f"| {NAMES[g]} | {row['case']} / {row['member_or_plate_id']} | {row['stress_mpa']:.2f} | "
                     f"{row['utilization']:.1%} | {tail} |")
    spare = "、".join(NAMES[g] for g in c["redundant_low_util_groups"]) or "无"
    j = c["whole_vehicle"]["joints"]
    lines.extend(["",
        f"全谱应力与稳定利用率均小于 25% 的杆件组为{spare}。"
        "其中静态应变能或模态能量占比较高的组仍须保留。"
        f"按全车 LC2 能量计，左臂、中跨和右臂的下弦分别占 {zones['left']:.1f}%、{zones['mid']:.1f}% 和 {zones['right']:.1f}%。"
        "右臂下弦是改善全局弯曲刚度时优先复核的区域。LC5 应力峰值则落在端部横联，宜先核实单点载荷扩散宽度及横肋连接。",
        "",
        f"自动终选在 {j['unique_nodes']} 个节点核查 {j['checked']} 对弦杆与支管，"
        f"支主管宽比 β 为 {j['beta_range'][0]:.3f}–{j['beta_range'][1]:.3f}，半宽厚比 γ 为 {j['gamma_range'][0]:.2f}–{j['gamma_range'][1]:.2f}。"
        f"主管面塑化与冲剪利用率上包络分别为 {j['peak_by_mode']['face_plastification']:.2%} 和 {j['peak_by_mode']['punching']:.2%}。",
        "",
        "### 3.4.4 整机耦合与规则边界",
        "",
        "设侧别 $s=-1,+1$ 分别为左、右侧，$B$ 为轨距，$G$ 为自重，$x_G$ 为质心横坐标，"
        "$Q$ 为额载，$a_s$ 为从轨道至同侧 P16 最外缘的保守力臂。跨中和不利端各布置半额载，"
        "工作风、横坡与惯性产生的附加倾覆矩分别记为 $M_w,M_g,M_d$。"
        "在同一侧倾覆轴下，工作态采用",
        "",
        "$$M_{R,s}=G(B/2-sx_G)+QB/4,\\qquad M_{Q,s}=Qa_s/2,"
        "\\qquad K_{q,s}=\\frac{M_{R,s}}{M_{Q,s}+M_w+M_g+M_d}.$$",
        "",
        "驻车时去掉两项活载矩并改用驻车风，合同 Kq 取两侧工作与驻车的最小值。"
        "总竖向载荷 $W$ 和关于轨道中点的侧倾矩 $M$ 给出两轨反力 $W/2\\pm M/B$。"
        "计入制动转移后，按每侧车轮数及均载修正系数换算单轮压力。"
        "四支承点实算时再取最不利轮组反力折算值与解析值的较大者。",
        "",
        "应变能比例按工况逐项计算。式中 $e$ 为梁或板单元，$g$ 为构件组，$U_e$ 为单元应变能，"
        "$N_-$ 为两端最大轴压绝对值，$A$ 为截面面积，$f$ 为本工况限值。",
        "",
        "$$p_g=100\\%\\frac{\\sum_{e\\in g}U_e}{\\sum_e U_e},\\qquad "
        "\\lambda=\\frac{\\mu L}{\\sqrt{I_{\\min}/A}},\\qquad "
        "\\bar\\lambda=\\frac{\\lambda}{\\pi}\\sqrt{\\frac{f_y}{E}},\\qquad "
        "\\eta_b=\\frac{N_-}{\\varphi(\\bar\\lambda)Af}.$$",
        "",
        "1. 两侧分别取倾覆轴。以整机重心和跨中活载计算恢复矩，端部活载乘 P16 最外缘力臂得到倾覆矩。"
        "分项力矩按 GB/T 3811—2008 表 54 的工况Ⅰ、Ⅱ、Ⅲ分别计入 1.5 倍端载、1.3 倍端载加工作风与惯性、1.2 倍驻车风，"
        "动态工况另计横坡。分项比须大于 1，合同另约束未放大的工作与驻车比值 Kq 不低于 1.5。"
        "原服务 25% 端载口径留作对照，闭环按 50% 端载核算。",
        "2. 由总重、质心偏距和倾覆转移求轻载侧轨道反力，实算时与支承读回取不利包络。LC5 仅为增量，不单列防抬轮工况。"
        "四、六、八轮分别假设 1.10、1.15、1.20 的均载修正系数。解析风力臂保留 2.6 m 下限。"
        "工作防滑按式（142）计风、惯性和滚动阻力，沿轨纵坡取零，滚阻与制动黏着系数分别取 0.006 和 0.14。"
        "单侧驱动按半车重和轻载侧反力的较小值计算黏着力。双侧驱动只计自重，未将活载计作额外黏着储备。",
        "3. 钢方管按指定 c 类和 GB 50017—2017 附录 D.0.5，铝管按 GB 50429—2007 第 5.1.2 节 a、b 类曲线。"
        "取弱轴回转半径，弦杆与腹杆计算长度系数分别取 0.9、0.8，辅助构件取 1.0。利用率按受压轴力除以 φAf 求得。"
        "组合 A、B、C 分别覆盖 LC1–7、LC8–10、LC11，强度取材料库与焊接折减的较小值。"
        "角点强度、压杆稳定与局部节点承载力分开评估。",
        "4. 弦腹杆以表 13.4.1 检查 β、γ、壁厚、支管长宽比和夹角。多支管按间隙 K/N 理想化，"
        "轴力包络按 13.4.2 比较主管面塑化、冲剪、支管有效宽度和主管剪切。条文范围外的冲剪比仅为附加筛查。"
        "焊缝喉厚、实际间隙、搭接方式、混材隔离和 GB 50661 检验记录均需制造详图补证。",
        "",
        f"以 L4_01 自动终选为例，按原 [WPF 整机服务](../LlmWpfPrototype/Services/Design/WholeVehicleSafetyAuditService.cs) "
        f"的固定迎风面积、四轮和 25% 端载假设，工况Ⅰ、Ⅱ的分项比分别为 {ref['k1']:.3f}、{ref['k2']:.3f}，"
        f"轻载侧反力为 {ref['light_rail_kn']:.2f} kN。按本题两侧臂长、重心、风载及 50% 端载复核，"
        f"相应结果为 {c['whole_vehicle']['kq_case1']:.3f}、{c['whole_vehicle']['kq_case2']:.3f} 和 "
        f"{c['whole_vehicle']['r_min_kn']:.2f} kN。分项比与未放大的合同 Kq 分列。",
        ""])
    lines.extend(["## 5.3 三角色闭环与局部重平衡","",
        "总师经 Step 2A 适配器读取合同、病历和相似任务回执，给出封闭模式的结构化提案。红队绑定 272 条知识记录构成的六库，"
        "逐项核对裁决回执、硬锁和整机指标。数值微调器只在允许范围内枚举，优先满足约束，再按质量、刚度、抗倾覆、轮压、"
        "越障、造价和现货交期七项合同权重比较。车轮数变化属于待确认的方案建议，不回写原合同。该机制保证有限终止，任意外部硬锁不保证存在可行解。",
        "",
        "快筛用空间梁单元、板膜刚度和集中质量估计全局刚度与一阶频率，局部踏载按简支矩形板级数估算。"
        f"Step 1 的 CalibratedPiGp 由 {d['calibration_n']} 个样本重建。只有母型特征投影通过高置信门控时，才将单侧 UCB95 纳入质量、应力和位移的不利包络。"
        "新增肩部框架、非标断面、域外载荷及未覆盖的材料组合回到结构解析估算。"
        f"六题冷启动中，L1_02 初版通过投影门控，质量、LC2 峰值应力及 LC5 端挠度上界分别为 "
        f"{ucb['mass_kg']:.1f} kg、{ucb['lc2_peak_stress_mpa']:.2f} MPa 和 {ucb['lc5_uytip_mm']:.3f} mm。"
        "频率与接头没有相应的共形上界。新增肩部框架后，L1_02 终选回到解析快筛。",
        "",
        "| 题号 | 迭代轮次 / 候选数 | 质量 kg | 车轮数 | Kq | 轻侧反力 kN | 单轮 / 限值 kN | 一阶 Hz | 压杆 / 节点 | 响应来源 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"])
    for key in d["benchmark"]:
        l = d["question_ledgers"][key]
        v = l["versions"][-1]
        a1 = v["diagnostics"]["whole_vehicle"]
        lines.append(f"| {key} | {l['rounds']} / {l['evaluations']} | {v['mass_kg']:.1f} | {a1['wheel_count']} | "
                     f"{a1['kq']:.3f} | {a1['r_min_kn']:.2f} | {v['wheel_kn']:.2f} / {a1['wheel_limit_kn']:g} | {v['f1_hz']:.3f} | "
                     f"{v['buckling_utilization']:.1%} / {v['joint_utilization']:.1%} | {v['badge']} |")
    lines.extend(_vehicle_table(d))
    lines.extend(_selection_table(d))
    lines.extend(_screen_table(d))
    lines.extend(["","### L4_01 的修正依据","",
        f"不对称悬臂分别为 8.75 m 与 10.05 m，倾角 35°，中跨采用 K 撑。初案 LC2 能量主导组为{_peak(b['cases']['LC2'])}。"
        f"一阶振型沿 {m0['dominant_axis']} 方向，门架承担 {m0['strain_energy_share_pct']['portal_frame']:.1f}% 的模态应变能。"
        f"初案工作制动力还缺 {x['diagnostics']['whole_vehicle']['required_brake_kn']-x['diagnostics']['whole_vehicle']['adhesion_kn']:.2f} kN，红队据此驳回。"
        f"V1 加强门架内角隅与短肩框架并采用双侧制动，快筛频率为 {y['f1_hz']:.3f} Hz，避频仍未通过。V2 将肩部角撑落到横肋内侧，补足板下纵横向剪力传递，重新匹配门架、弦杆与轮组。"
        f"实算一阶频率为 {z['f1_hz']:.3f} Hz，LC2 能量主导组为{_peak(c['cases']['LC2'])}。"
        "各版有多项联动变化，现有对照不能把改善全部归因于某一根杆件。",
        "",
        "| 版本 | 上弦 / 下弦 mm | 车轮数 | 质量 kg | 轮压 kN | 一阶 Hz | 弦端活载挠度 mm | 诊断 |",
        "|---|---|---:|---:|---:|---:|---:|---|"])
    for v in (x,y,z,cards["versions"][-1]):
        cfg = v["design"]
        tips = v["diagnostics"]["whole_vehicle"]["tip_mm"]
        lines.append(f"| {v['version']} | {_tube(cfg['sections']['upper_chord'])} / {_tube(cfg['sections']['lower_chord'])} | "
                     f"{cfg['wheel_count']} | {v['mass_kg']:.1f} | {v['wheel_kn']:.2f} | {v['f1_hz']:.3f} | {max(tips.values()):.3f} | {v['status']} |")
    lines.extend(["",
        f"锁定上弦 100×100×6 mm 后，微调器复核 {cards['evaluations']} 个候选，"
        f"轮数从 {z['design']['wheel_count']} 轮变为 {cards['versions'][-1]['design']['wheel_count']} 轮，"
        f"护栏选用 {_tube(cards['versions'][-1]['design']['sections']['guardrail'])} mm。"
        f"相对 V2，质量改变 {change['mass_kg']:+.1f} kg，轮压改变 {change['wheel_kn']:+.2f} kN，"
        f"一阶频率改变 {change['f1_hz']:+.4f} Hz，最大合位移改变 {change['max_usum_mm']:+.3f} mm。"
        "对近似相等的频率，当前网格精度不足以宣称锁定方案有动力学优势。",
        "",
        "## 5.4.3 跨任务反思经验","",
        "仅在审计通过后重新读取静力及模态结果、核验回执并复核硬锁，才保存有效处方。检索使用轨距、梁高、底板宽度、左右臂差、障碍物高度和轨面高差与桥宽的比值。"
        "限定同适用层级、不同合同，欧氏距离不大于 0.16。相似题仅继承支撑、板厚与驱动等建议，仍须按新桥重新计算。",
        "",
        "| 经验源 → 新题 | 特征距离 | 冷 / 热轮数 | 冷 / 热候选评估 | 冷 / 热加权目标值 |",
        "|---|---:|---:|---:|---:|"])
    for row in d["memory_comparison"]:
        if row["source"]:
            lines.append(f"| {row['source']} → {row['case_id']} | {row['distance']:.4f} | {row['cold_rounds']} / {row['warm_rounds']} | "
                         f"{row['cold_evaluations']} / {row['warm_evaluations']} | {row['cold_score']:.4f} / {row['warm_score']:.4f} |")
    lines.extend(["",
        "候选评估数含微调器在同一轮内实际评估的不同规格。热启动对照只覆盖上述两个顺序配对，新题未接受 ANSYS 终验。"
        "样本量不足以推断其他桥型的加速倍数、最优性或现场可靠性。",
        "",
        "## 证据索引与适用范围","",
        "`ANSYS_VERIFIED` 仅指同骨架、同工况、静力、预载及模态结果文件及数值门禁通过。整机规则的来源仍为 `NORM_DIRECT`，"
        "该标记也用于注明假设的结构解析快筛。`CALIBRATED_SURROGATE` 仅覆盖有共形上界的投影响应。"
        "工程评审还需验证实际荷载谱、车轮均载与防滑装置、轨道局部承载、板网格收敛、疲劳、实车模态及三维动态净空。",
        "",
        "四份批次位于 `E:\\ANSYS_APDL_Workspace\\runs\\wave5_step2b_diag_v2_20261223`。原始静力、独立预载及模态文件分别为 `static11.rst`、`preload.rst`、`frame.rst`，以 `audit.json` 为本次回执。按任务边界仅保留本地副本，未提交归档。",
        "",
        "| 批次 | 静力结果 SHA-256 | 模态结果 SHA-256 |","|---|---|---|"])
    for label,v in runs.items():
        r=v["receipt"]
        lines.append(f"| {r['case_id']} | `{r['rst_sha256']}` | `{r['modal_rst_sha256']}` |")
    lines.extend(["","[完整证据](wave5_step2b_closed_loop_evidence.json)中 `question_ledgers` 保存各轮病历、拒绝原因、SourceId 与数值缺口，"
                  "`lock_and_resolve` 保存局部锁定前后差值，`jobs` 绑定命令流、求解日志和三个结果文件的 SHA-256。",
                  "",
                  "Step 2C 默认取 [L1_01 终选](skeleton_L1_01_final.json) 和 [L4_01 锁定终选](skeleton_L4_01_final.json)。"
                  "未锁定的 L4_01 自动终选骨架随其批次保留。读入方可调用 `StructureSkeleton.from_dict` 校验后建模，"
                  "`skeleton_sha256` 排除自身字段，对排序后的紧凑 UTF-8 JSON 计算，独立于文件排版。三维实体与局部疲劳结果另见 Step 2C。",
                  "",
                  "**依据**　起重机分项力矩与防滑按本地 GB/T 3811—2008 第 8 章原页复核，悬挂式检查车挠度与载荷按 JT/T 1430—2022 第 5.1 节。"
                  "钢管节点与稳定计算参照[钢结构设计标准第 13 章及附录 D](https://pro5323b5d3-pic11.ysjianzhan.cn/upload/2_7GB50017-2017GJGSJBZ.pdf)，"
                  "铝构件参照[铝合金结构设计规范第 5.1 节](https://www.yuanlin8.com/guifan/jiegou/4471f2a562.html)。"
                  "预应力分析顺序参考 [MAPDL 结构分析指南](https://ansyshelp.ansys.com/public/Views/Secured/corp/v251/en/ans_str/Hlp_G_STR3_OtherModal.html)，实际版本与结果以本机 18.0 日志及二进制为准。",""])
    return "\n".join(lines)
