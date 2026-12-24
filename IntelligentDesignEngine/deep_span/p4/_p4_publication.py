"""P4 publication. Explicit case keys bind each measurement to its design."""
from pathlib import Path
import sys
import tempfile
import numpy as np
from .._p1_publication import _grid,_key,STYLE,BLUE,TEAL,AMBER,INK,SOFT,mpl,plt
from ..ansys_compiler import DOCS,read,put,require
from .causal_ablation import ARMS,IDS,ROOT
from .regime_gated_extrapolation import MODES
from .flagship_e2e import NOMINAL,MPP
from .submodel_p4 import BASE,REINFORCED
from .run_p4_verify import FIGS,REPORT,MASTER

COLORS = (BLUE,TEAL,AMBER,"#875698")
WIDE = {"DS_24_WIND_CHS":24,"H_WIDE_28":28,"DS_32_STAYED_VAR":32,
        "DS_36_BOX_TRUSS":36,"H_WIDE_38":38,"DS_44_MULTIRAIL":44}
HELD = {"H_26_COASTAL_OBS":26,"H_WIDE_28":28,"H_34_ASYM_SKEW":34,
        "H_WIDE_38":38,"H_42_HEAVY_BOX":42,"H_WIDE_46":46}
WIDTHS = {"DS_16_MOTHER":16.41,**WIDE,NOMINAL:34,"H_WIDE_46":46}
PREFS = ("经济快交","高刚度高安全","低轮压护桥","均衡膝点")


def earlier(i):
    return read(DOCS/f"deep_span_p{i}_evidence.json")


def spectrum(data):
    p,q = earlier(2),earlier(3)
    active = {r["label"]:r for r in p["batches"]}
    transfer = {r["name"]:r["winner"] for r in q["transfer"]}
    evolved = {r["name"]:r for r in q["batches"]}
    result = {}
    for name in sorted(WIDTHS,key=WIDTHS.get):
        if name in p["search"]:
            row = p["search"][name]["knee"]
            factor = active["KNEE_"+name]["lambda_cr"][0]
        else:
            row = transfer[name] if name in transfer else data["flagship"]["chosen"]
            batch = evolved[name] if name in evolved else data["native"]["batches"][name]
            factor = batch["anchor"]["ansys"]["lambda_cr_1"]
        result[name] = [*row["axes"][:3],factor]
    return result


def ledger(data):
    p,q,r = earlier(1),earlier(2),earlier(3)
    groups = {1:[v["cad"] for v in p["cases"]],2:list(q["steps"].values()),
              3:[r["step"]],4:[data["native"]["step"]]}
    require(all(s["common_mm3"]==0 for g in groups.values() for s in g),"clash ledger")
    archive = {1:sum(len(x["archive"]["files"]) for x in p["cases"]),
               2:q["archived"],3:r["archived"],4:data["archived"]}
    batches = {1:len(p["cases"]),2:len(q["batches"]),3:len(r["batches"]),4:4}
    tests = {1:15,2:11,3:13,4:10}
    return {i:[batches[i],len(groups[i]),sum(s["solids"] for s in groups[i]),archive[i],tests[i]]
            for i in (1,2,3,4)}


def grouped(ax,rows,cases,labels):
    x = np.arange(len(cases))
    w = .84/len(labels)
    for j,(key,label) in enumerate(labels.items()):
        ax.bar(x+w*(j-(len(labels)-1)/2),[rows[n][key]["hv"] for n in cases],
               width=.9*w,label=label,color=COLORS[j])
    ax.set_xticks(x,[str(cases[n]) for n in cases])
    ax.set_xlabel("桥面总宽（m）")
    ax.set_ylabel("归一化超体积 HV")
    ax.set_ylim(0,.44)
    _key(ax,len(labels))


def ablation(data):
    fig,(a,b,c,d) = _grid([
        ("四组等预算对照","每桥 3 个种子，每次 240 个方案。固定型仅 32 m 有解"),
        ("跨桥迁移与相似度门控","各桥使用同一种子。相对冷启动的负迁移由 3 例降至 1 例"),
        ("21 个锚点的一阶频率留一预测","竖线为标称 95% 区间，实际覆盖 20/21 个锚点"),
        ("不同桥宽下的候选方案指标","以 16.41 m 膝点为基准。工况与约束不同，仅比较样本")])
    grouped(a,data["ablation"]["rows"],WIDE,{ARMS[0]:"固定型",ARMS[1]:"随机",
                                            ARMS[2]:"敏度",ARMS[3]:"模型与敏度"})
    grouped(b,data["transfer"]["rows"],HELD,{MODES[0]:"冷启动",MODES[1]:"直接迁移",MODES[2]:"门控迁移"})
    rows = data["parity"]
    names = sorted(rows)
    native,pred,lo,hi = [np.array([rows[n][k][0] for n in names])
                        for k in ("ansys","prediction","lower","upper")]
    c.errorbar(native,pred,yerr=[pred-lo,hi-pred],fmt="o",ms=3,c=BLUE,ecolor="#8CAFCB",lw=.9,label="留一预测")
    lim = (min(lo.min(),native.min())-.2,max(hi.max(),native.max())+.2)
    c.plot(lim,lim,ls="--",c=SOFT,lw=.9,label="一致线")
    c.set(xlim=lim,ylim=lim,xlabel="ANSYS 一阶频率（Hz）",ylabel="预测一阶频率（Hz）")
    _key(c,2)
    series = spectrum(data)
    for i,label in enumerate(("质量","成本","轮压","屈曲因子")):
        d.plot([WIDTHS[n] for n in series],[series[n][i]/series["DS_16_MOTHER"][i] for n in series],
               marker="os^D"[i],lw=1.1,ms=3,color=COLORS[i],label=label)
    d.set_ylim(0, 5.7)
    d.set_xticks([16.41,24,30,36,42,46],["16.41","24","30","36","42","46"])
    d.set(xlabel="桥面总宽（m）",ylabel="相对基准值（倍）")
    _key(d,4)
    return fig


def flagship(data):
    f,s = data["flagship"],data["submodel"]
    fig,(a,b,c,d) = _grid([
        ("34 m 协商后的前沿与工程锁定","四种偏好选中同一点。锁定后重算，HV 变化量为 %+.4f"%f["delta_hv"]),
        ("名义与公差组合的原生复核","标注为名义值 → MPP 值，单位依次为 Hz、无量纲、kN、mm"),
        ("肩部焊趾的表面结构应力","各自峰值路径。零点由 0.4t 和 1.0t 外推，t 为局部壁厚"),
        ("各阶段累计复核数量","纵轴为对数刻度。实体数按无碰撞 STEP 总装累计")])
    def dots(rows,label,color,marker,size):
        a.scatter([r["axes"][0]/1000 for r in rows],[r["axes"][1]/1e4 for r in rows],
                  s=size,c=color,label=label,marker=marker,zorder=size)
    dots(f["front"],"协商后",BLUE,"o",21)
    dots(f["locked"],"锁定后",TEAL,"s",15)
    picks = {f["preferences"][p]["id"]:f["preferences"][p] for p in PREFS}
    require(len(picks)==1,"preference annotation")
    dots(picks.values(),"四偏好",AMBER,"*",58)
    dots([f["chosen"]],"复核点",COLORS[3],"D",28)
    a.set(xlabel="整车质量（t）",ylabel="估算成本（万元）",ylim=(21,32.5))
    _key(a,4)
    def metrics(name):
        r = data["native"]["batches"][name]["anchor"]["ansys"]
        return np.array([r["frequencies_hz"][0],r["lambda_cr_1"],r["wheel_n"]/1000,r["tip_mm"]])
    b.grid(False)
    nominal,corner = metrics(NOMINAL),metrics(MPP)
    change = 100*(corner/nominal-1)
    b.bar(np.arange(4),change,width=.54,color=[BLUE if v<0 else TEAL for v in change])
    b.axhline(0,color=INK,lw=.85,zorder=3)
    for i,v in enumerate(change):
        sign = 1 if v>0 else -1
        b.annotate(f"{v:+.2f}%\n{nominal[i]:.3f} → {corner[i]:.3f}",(i,v),
                   xytext=(0,sign*3),textcoords="offset points",ha="center",
                   va="bottom" if v>0 else "top",fontsize=6.3,linespacing=1.25)
    b.set_xticks(np.arange(4),["一阶频率","屈曲因子","最大轮压","臂端位移"])
    b.set(xlim=(-.55,3.55),ylim=(-10,7.5),ylabel="相对名义值变化（%）")
    for j,name in enumerate((BASE,REINFORCED)):
        row = s["rows"][name]
        peak = row["paths"][row["peak"]]
        sf = row["paths"][row["worst"]]["fatigue"]["Z14"]["safety_factor"]
        c.plot([0,*row["stations"]],[peak["peak_mpa"],*abs(np.array(peak["profile"]))],
               marker="os"[j],ms=3,lw=1.25,color=COLORS[j],
               label=("原壁" if j==0 else "补强")+f"  Z14 安全系数 {sf:.2f}")
    c.set(xlabel="距焊趾的距离与壁厚之比",ylabel="轴向应力绝对值（MPa）")
    _key(c,2)
    counts = ledger(data)
    for i,label in {0:"原生批次",2:"实体",3:"归档文件",4:"单元测试"}.items():
        j = [0,2,3,4].index(i)
        d.plot(range(1,5),np.cumsum([counts[k][i] for k in range(1,5)]),
               marker="oDs^"[j],lw=1,ms=3.3,c=COLORS[j],label=label)
    d.set_yscale("log")
    d.minorticks_off()
    d.set_xticks(range(1,5),["P1","P2","P3","P4"])
    d.set(ylim=(3,14000),ylabel="累计数量",xlabel="验证阶段")
    _key(d,4)
    return fig


def render(data):
    sys.path.insert(0,str(Path.home()/".codex/skills/nature-figure/scripts"))
    try:
        from audit_panel_alignment import require_matplotlib_panel_alignment
    finally:
        sys.path.pop(0)
    folder = Path(tempfile.mkdtemp(dir=ROOT,prefix="publication_"))
    with mpl.rc_context({**STYLE,"font.family":["Microsoft YaHei","sans-serif"],"svg.fonttype":"none",
                         "pdf.fonttype":42,"svg.hashsalt":"deep_span_p4"}):
        for name,builder in {FIGS[0]:ablation,FIGS[1]:flagship}.items():
            fig = builder(data)
            fig.canvas.draw()
            require_matplotlib_panel_alignment(fig,json_out=folder/(name+".alignment.json"))
            fig.savefig(folder/(name+".svg"),metadata={"Date":None})
            fig.savefig(folder/(name+".png"),dpi=300)
            fig.savefig(folder/(name+".pdf"))
            plt.close(fig)
    return folder


def report(data):
    a,t = data["ablation"],data["transfer"]["rows"]
    f,g,s = data["flagship"],data["native"],data["submodel"]
    live = data["sse"]
    lines = ["# 宽跨检查车的受控比较、迁移与肩部局部复核","",
        "研究用途，engineering_release = false。全部数值及输入摘要见[复核记录](deep_span_p4_evidence.json)。","",
        "## 等预算四组比较","",
        "每桥每组使用种子 0、1、2，各评价 240 个不同方案，共 17 280 次。表中为平均归一化 HV。"
        "组 1 为固定型，组 2 为开放随机搜索，组 3 加入解析敏度，组 4 再引入语言模型分配与拓扑调整。"
        "每桥共用一份规划，调整指令依据种子 0 的中期结果生成，其余两次复用。中性诊断不计入候选评价。","",
        "|桥宽 / m|1 固定|2 随机|3 敏度|4 分层|","|---|---:|---:|---:|---:|"]
    for n in WIDE:
        lines.append(f"|{WIDE[n]}|"+"|".join(f"{a['rows'][n][k]['hv']:.6f}" for k in ARMS)+"|")
    lines += ["","双侧精确检验以 HV 差值为对象。运行层枚举 262 144 组符号，桥级先取种子均值再枚举 64 组。"
              "秩检验剔除零差，等绝对值取平均秩。下表为未校正的 p 值。","",
              "|组差|平均差|运行置换|运行符号秩|桥级置换|桥级符号秩|","|---|---:|---:|---:|---:|---:|"]
    for k in ("4-1","4-2","4-3","3-2"):
        r = a["tests"][k]
        lines.append(f"|{k}|{r['run']['mean']:+.7f}|"+"|".join(f"{r[u][v]:.9g}"
            for u in ("run","bridge") for v in ("permutation","wilcoxon"))+"|")
    lines += ["","分层组优于固定型。相对于单用敏度，分层组在 18 对中仅赢 5 对，运行层符号秩差异在桥级未达显著。"
              "共享指令使同桥运行相关，且分层同时改变种群拆分与预算分配，无法据此断言模型本身提高了 HV。","",
              "## 跨会话迁移","",
              "仅用 16.41、20、24 m 的已复算技能。固定种子 17，每次 240 个方案，不调用语言模型。"
              "按悬臂比、风压、障碍比、轨数乘轮压限值与载荷之比计算欧氏距离，尺度依次为 0.07、90 Pa、0.055、0.80，阈值 1.5。"
              "六桥均未参与技能训练，28、38、46 m 曾用于 P3。34 m 偏斜采用横向偏心代理，未建纵向斜交。"
              "表中依次列 HV、可行数、首次可行序号。","",
              "|桥宽 / m|冷启动|直接迁移|门控迁移|","|---|---|---|---|"]
    for n in HELD:
        lines.append(f"|{HELD[n]}|"+"|".join(f"{t[n][k]['hv']:.6f} / {t[n][k]['feasible']} / {t[n][k]['first']}"
                                         for k in MODES)+"|")
    lines += ["","门控将负迁移从 3 例减至 1 例，28 m 仍下降。38 m 直接迁移本次有益，门控回退到冷启动并放弃该收益。"
              "单种子结果不能证明已消除负迁移。","",f"![受控比较与留一预测]({FIGS[0]}.png)","",
              "## 34 m 条件方案","",
              "偏心箱梁的声屏障高 2.2 m，作业风压 310 Pa，横坡 2%，载荷 22 kN。原限值为 11 kN 且限定 RHS，"
              "有界探查未找到可行解。协商建议开放拓扑并将轮压限值调至 33 kN，仍需业主批准。"
              "四种偏好无逆序且选中同一点，无法证明偏好区分能力。工程师锁定根弦、门架、塔架截面及钢格栅等条件，"
              f"独立重算 HV 由 {f['hv_before']:.6f} 变为 {f['hv_after']:.6f}。有限预算下的增量不代表可行域扩大。"
              f"锁定后有 {f['clear_count']} 个方案通过频率筛查。按 19 锚点预测，所选方案一阶频率区间为 "
              f"{f['gate']['low'][0]:.3f} 至 {f['gate']['high'][0]:.3f} Hz。","",
              "|状态|一阶频率 / Hz|端部 / mm|轮压 / kN|首阶屈曲因子|","|---|---:|---:|---:|---:|"]
    for n,label in {NOMINAL:"名义",MPP:"壁厚减 0.3 mm，活载和踏板质量增 5%"}.items():
        v = g["batches"][n]["anchor"]["ansys"]
        lines.append(f"|{label}|{v['frequencies_hz'][0]:.5f}|{v['tip_mm']:.5f}|{v['wheel_n']/1000:.5f}|{v['lambda_cr_1']:.5f}|")
    lines += ["",f"整车 13 个静力工况、六阶预应力模态和四阶屈曲均已读回。名义 STEP 共 {g['step']['solids']} 个实体，"
          f"车桥交体积为零，排除支承接触后的最小间距为 {g['step']['min_clearance_mm']:.1f} mm。","",
          "## 肩部子模型","",
          f"按整车最大压缩工况 {s['parent']['governing']} 的弦杆名义应力选择节点 {s['parent']['node']}。"
          "从二进制 ENF 读取各相连杆端六分量，右切口和立柱按周长分配，其他杆件和节点荷载等效到内侧壁。"
          "左切口固支并反查六分量平衡。采用 35 484 个 SHELL181 单元，在柱外表面投影线两侧沿弦杆轴向取顶面应力，"
          "按 1.67σ(0.4t) − 0.67σ(1.0t) 外推。原壁厚 12 mm，内贴板按完全结合的偏置等效壁厚 20 mm 建模。"
          "比较 LC1、LC2、LC1+LC5、LC8、LC9。疲劳按同一路径的有符号应力范围筛查，各方案分别搜索最不利路径。","",
          "|状态|峰值 / MPa|最大应力范围 / MPa|K3|K4|Z14|","|---|---:|---:|---:|---:|---:|"]
    for n,label in {BASE:"原壁",REINFORCED:"补强"}.items():
        row = s["rows"][n]
        fat = row["paths"][row["worst"]]["fatigue"]
        lines.append(f"|{label}|{row['paths'][row['peak']]['peak_mpa']:.4f}|{fat['delta_mpa']:.4f}|"+
                     "|".join(f"{fat[k]['safety_factor']:.4f}" for k in ("K3","K4","Z14"))+"|")
    lines += ["",f"局部增重 {s['rows'][REINFORCED]['added_kg']:.4f} kg，峰值降低 {s['reduction_pct']:.3f}%，"
          f"Z14 安全系数提高 {s['gain_pct']:.3f}%。沿用 P16 的 GB/T 3811 情景与 Z14 筛查，两组均达到一亿次下界，无法估计寿命增幅。"
          "模型未显式模拟焊趾缺口、残余应力或补板边缘焊缝，未做网格收敛验证。补强仅作局部比较，未回写整车或 STEP。","",
          f"![整车与子模型]({FIGS[1]}.png)","",
          "## 复核边界","",
          "增至 21 个锚点后，按一、二阶频率（Hz）、端部和跨中位移（mm）、轮压（N）的顺序，留一 RMSE 为 "
          +"、".join(f"{x:.6g}" for x in g["loo"]["rmse"])+"。各响应的标称 95% 区间均覆盖 20/21，同源方案相关。","",
          f"实时 SSE 共 {live['count']} 次，接受 {live['accepted']} 次，共 {live['tokens']} 个 token。"
          "首次子模型试算因 v180 不支持 VENG 被排除，原件保留。改用 ESOL 的两次子模型与两次整车计算均零错误、零警告。"
          f"WLB 归档读回 {data['archived']} 个文件，待办为零。"]
    return "\n".join(lines)+"\n"


def master(data):
    counts = ledger(data)
    lines = ["# 宽跨单层检查车研究证据总账","",
        "仅供方案筛查及论文复算，engineering_release = false。累计通过 23 批原生 ANSYS 18.0 复核，"
        "含 21 个整车锚点和 2 个局部子模型。9 个 STEP 车桥交体积均为零。8 幅图均提供 300 dpi PNG 和可编辑 SVG。","",
        "|阶段与封印|原生批次|STEP|实体|WLB 文件|单测|报告|","|---|---:|---:|---:|---:|---:|---|"]
    for i in range(1,5):
        label = data[f"p{i}_sha256"][:12] if i<4 else "完整封印见 sha256 字段"
        lines.append(f"|[P{i} · {label}](deep_span_p{i}_evidence.json)|"+
                     "|".join(map(str,counts[i]))+f"|[报告](deep_span_p{i}_report.md)|")
    lines += ["|合计|"+"|".join(map(str,np.sum(list(counts.values()),axis=0)))+"| |","",
              "P4 数值结果摘要为 "+data["results_sha256"]+"。总账纳入最终封印，完整值保存在证据文件中。","",
              "## 按论文章节索引","",
              "- 第 2 章　统一节点、梁、板与轨道支承的几何输入，核对同源模型及车桥净空。碰撞检查只覆盖指定装配状态。",
              "- 第 3 章　P1 以五个构型对照稀疏梁板模型与原生求解器，核查 3 640 项解析导数。P4 将整车六分量传至肩部。",
              "- 第 4 章　P2 比较约束多目标搜索与工程锁定。P4 的敏度组平均 HV 高于随机组，桥级差异未达显著。",
              "- 第 5 章　P3 引入语义约束、方案协商与跨会话记忆。P4 分层组优于固定型，未显示相对单用敏度的稳定优势。门控仍有一例负迁移。",
              "- 第 6 章　34 m 协商条件下的名义与公差组合通过整体复核，局部补强使焊趾结构应力峰值降低 "
              +f"{data['submodel']['reduction_pct']:.2f}%。该结果不构成疲劳寿命认证或业主批准。","",
              "## 图件和总装",""]
    for i in range(1,5):
        titles = sorted(p.stem for p in DOCS.glob(f"fig_deep_span_p{i}_*.png")) if i<4 else FIGS
        require(len(titles)==2,"figure count")
        for title in titles:
            lines.append(f"- [{title}]({title}.png) · [SVG]({title}.svg)")
    for step in sorted((DOCS/"cad_step").glob("deep_span_p[1-4]_*.step")):
        lines.append(f"- [{step.stem}](cad_step/{step.name})")
    return "\n".join(lines)+"\n"


def publish(data):
    folder = render(data)
    for title in FIGS:
        for ext in ("png","svg"):
            p = folder/(title+"."+ext)
            put(DOCS/p.name,p.read_bytes())
    put(REPORT,report(data).encode())
    put(MASTER,master(data).encode())

