"""Figures and technical report derived only from replayed records."""
import numpy as np
import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from .stage_a_experiments import ARMS,IDS
from .run_stage_a_verify import FIGS,REPORT,DOCS,ROOT,read,mfg

INK="#183248"
BLUE="#3064A0"
JADE="#007B73"
RUST="#BC4B2D"
GRAY="#7990A0"
GOLD="#B17A15"
COLORS=(GRAY,BLUE,JADE,RUST)
NAMES=("固定模板","无引导搜索","灵敏度搜索","总工代理")
PREF=("经济快交","高刚度高安全","低轮压护桥","均衡膝点")
SHORT=("24","28","32","36","38","44")


def page(i,title,note):
    fig=plt.figure(figsize=(12.8,8.2))
    fig.text(.056,.942,title,fontsize=18,weight="bold",color=INK)
    fig.text(.057,.901,note,fontsize=10,color="#446075")
    fig.text(.958,.945,f"STAGE-A / 0{i}",ha="right",fontsize=12,weight="bold",color=JADE)
    fig.add_artist(Rectangle((.056,.875),.902,.002,transform=fig.transFigure,fc=INK))
    return fig


def panel(fig,pos,title):
    a=fig.add_axes(pos)
    a.set_title(title,loc="left",pad=12,weight="bold",size=11)
    a.set_axisbelow(True)
    a.grid(axis="y",color="#DCE6EA",lw=.6)
    a.spines[["top","right"]].set_visible(False)
    a.spines[["left","bottom"]].set_color("#9AADB7")
    a.tick_params(length=0,pad=5)
    return a


def write(fig,i):
    for ext in ("png","svg"):
        fig.savefig(DOCS/(FIGS[i]+"."+ext),dpi=300,metadata={"Date":None} if ext=="svg" else {})
    plt.close(fig)


def first(s):
    fig=page(1,"六桥配对消融与跨径相图","每组 3 个种子，每次 240 个不同设计。相图每格独立搜索 144 次，格内数字为可行设计数。")
    a=panel(fig,[.064,.555,.51,.235],"A    各桥平均归一化超体积 HV")
    b=panel(fig,[.658,.555,.295,.235],"B    可行评价占比（%）")
    for j,k in enumerate(ARMS):
        x=s["arms"][k]
        a.bar(np.arange(6)+(j-1.5)*.205,[x["bybridge"][n]["hv"] for n in IDS],
              width=.19,color=COLORS[j],label=NAMES[j])
        b.bar(j,x["rate"]*100,color=COLORS[j],width=.65)
        b.text(j,x["rate"]*100+1.3,f'{100*x["rate"]:.1f}',ha="center")
    a.set(xticks=np.arange(6),xticklabels=SHORT,ylim=(0,.45))
    a.set_xlabel("桥宽（m）")
    a.legend(frameon=False,ncol=4,loc="upper left",fontsize=8)
    b.set(xticks=np.arange(4),xticklabels=NAMES,ylim=(0,52))
    t=s["tests"][2]
    p=t["paired"]
    fig.text(.062,.44,f"总工代理相对灵敏度搜索     胜 / 平 / 负   {' / '.join(map(str,t['wtl']))}       "
             f"平均差 {p['mean']:+.5f}       双侧精确置换 p = {p['permutation']:.5f}       Wilcoxon p = {p['wilcoxon']:.5f}",
             size=10,color=RUST)
    c=panel(fig,[.064,.135,.51,.216],"C    均衡解主弦类型与外伸比")
    fam={"rhs":("#D6E5F7","矩形"),"mixed":("#9AD9CE","混合"),"i_section":("#F6D594","工形"),None:("#F6D4CD","未找到")}
    for i,r in enumerate(s["phase"]):
        x,y=i//3,i%3
        color,name=fam[r["recipe"]["family"] if r["recipe"] else None]
        c.add_patch(Rectangle((x-.5,y-.5),1,1,facecolor=color,edgecolor="white",lw=1.8))
        c.text(x,y,name+"\n"+str(r["count"]),ha="center",va="center",fontsize=8.3)
    c.grid(False)
    c.set(xlim=(-.5,8.5),ylim=(2.5,-.5),yticks=range(3),yticklabels=["0.18","0.26","0.34"],
          xticks=range(9),xticklabels=list(range(14,47,4)),xlabel="桥宽（m）")
    d=panel(fig,[.658,.135,.295,.216],"D    六桥记忆迁移 HV（种子 17）")
    for row,color,name in zip(s["transfer"],(GRAY,BLUE,RUST),("冷启动","无门控","分区门控")):
        d.plot(SHORT,row["values"],marker="o",ms=4,label=name,color=color)
    d.set(ylim=(0,.45),xlabel="桥宽（m）")
    d.legend(ncol=3,frameon=False,fontsize=8,loc="upper left",columnspacing=1)
    fig.text(.058,.026,"相图采用统一变高度初始样本。未找到表示本次预算内无可行点。配对检验按桥梁和种子配对，未作多重校正。",color=INK)
    write(fig,0)


def second(d):
    f=d["flagship"]
    fig=page(2,"34 m 检查车的方案权衡与截面锁定","条件方案采用双轨、33 kN 轮压上限及开放拓扑。每次搜索 960 次，业主变更尚未批准。")
    a=panel(fig,[.072,.42,.466,.37],"A    质量与造价投影")
    b=panel(fig,[.615,.42,.335,.37],"B    轮压与综合性能损失投影")
    for ax,ix,iy,sx,sy in ((a,0,1,1000,10000),(b,2,3,1,1)):
        for name,rows,col,m in (("开放",f["front"],BLUE,"o"),("锁定",f["locked"],RUST,"^")):
            v=np.array([p["axes"] for p in rows])
            ax.scatter(v[:,ix]/sx,v[:,iy]/sy,s=19,c=col,marker=m,alpha=.7,label=name+f"  {len(rows)}")
        for i,k in enumerate(PREF):
            r=f["preferences"][k]["axes"]
            ax.scatter(r[ix]/sx,r[iy]/sy,s=150,marker="o",color=INK,edgecolor="white")
            ax.text(r[ix]/sx,r[iy]/sy,str(i+1),color="white",ha="center",va="center",size=7,weight="bold")
        ax.margins(.10)
    a.set(xlabel="整车质量（t）",ylabel="造价（万元）")
    b.set(xlabel="轮压（kN）",ylabel="综合损失（越小越好）")
    a.legend(loc="upper left",frameon=False)
    c=panel(fig,[.072,.097,.466,.205],"C    连续精英档案的 HV")
    for i,line in enumerate(f["trajectories"]):
        x,y,_=np.asarray(line).T
        c.step(x,y,where="post",lw=1.9,color=(BLUE,RUST)[i])
    c.set(xlim=(0,960),ylim=(0,.41),xticks=[0,80,160,320,480,640,800,960],xlabel="累计评价次数")
    for x in (80,160):
        c.axvline(x,color=GRAY,lw=.7,ls="--")
    fig.text(.613,.315,"D    业主偏好与开放解",size=11,weight="bold")
    for i,k in enumerate(PREF):
        x,y,z=f["preferences"][k]["axes"][:3]
        fig.text(.616,.262-i*.04,f"{i+1}    {k}")
        fig.text(.944,.262-i*.04,f"{x/1000:.2f} t      {y/10000:.2f} 万元      {z:.2f} kN",ha="right")
    fig.text(.616,.086,f"锁定前 HV  {f['hv_before']:.5f}      锁定后  {f['hv_after']:.5f}",color=RUST,weight="bold")
    fig.text(.072,.021,"四目标非支配点在二维投影上可相互遮挡。虚线为 80、160 次评价后的调度时点。",color=INK)
    write(fig,1)


def third(q):
    fig=page(3,"制造构型的原生有限元复核与门架根部细化","ANSYS 18.0    /    每车 12 组静力工况，服役态预应力模态及特征屈曲。34* 为壁厚负偏差及增载角点。")
    labels=("16.41","23.5","34","34*","42.6")
    v=q["vehicles"]
    def bar(i,title,vals):
        col=i%3
        ax=panel(fig,[.064+.31*col,.606-.259*(i//3),.258,.183],title)
        ax.bar(range(5),vals,width=.61,color=[BLUE,BLUE,JADE,RUST,BLUE])
        ax.set(xticks=range(5),xticklabels=labels,ylim=(0,1.27*max(vals)))
        for j,x in enumerate(vals):
            ax.text(j,x+.035*max(vals),f"{x:.2f}" if x<10 else f"{x:.1f}",ha="center",size=8)
        return ax
    a=bar(0,"A    梁端名义应力（MPa）",[p["stress_mpa"] for p in v])
    a.axhline(355,color=RUST,ls="--",lw=1)
    bar(1,"B    最大竖向位移 / 桥宽（‰）",[p["deflection_per_mille"] for p in v])
    a=bar(2,"C    一阶频率与避频带（Hz）",[p["frequencies_hz"][0] for p in v])
    a.set_ylim(0,3.1)
    a.axhspan(1.5,3,color="#FBE4D9",zorder=-1)
    a.text(2,2.2,"1.5–3.0 Hz",ha="center",color=RUST)
    bar(3,"D    首阶正屈曲载荷系数",[p["lambda_cr"][0] for p in v])
    a=bar(4,"E    单轮峰值与限值（kN）",[p["wheel_n"]/1000 for p in v])
    a.set_ylim(0,40)
    a.scatter(range(5),[p["wheel_limit_kn"] for p in v],marker="_",c=RUST,s=260)
    a=panel(fig,[.684,.347,.258,.183],"F    细网格热点等效应力（MPa）")
    for j,row in enumerate(q["shell"][2:]):
        a.bar(j,row["hotspot_mpa"],width=.55,color=(RUST,JADE)[j])
        a.text(j,row["hotspot_mpa"]+20,f'{row["hotspot_mpa"]:.1f}',ha="center",size=8)
    a.set(xticks=[0,1],xticklabels=["原板 5 mm","局部增厚至 10 mm"],ylim=(0,690))
    g=q["gp"]
    ax=panel(fig,[.064,.082,.258,.184],"G    留一预测与实算（对数坐标）")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.plot([.1,1e5],[.1,1e5],ls="--",lw=1,color=GRAY)
    for j,c in enumerate([BLUE,JADE,GOLD,RUST,INK]):
        ax.scatter(np.array(g["actual"])[:,j],np.array(g["loo"]["pred"])[:,j],s=9,color=c)
    ax.set(xlabel="ANSYS 实算值",ylabel="留一预测")
    fig.text(.372,.279,"H    残差高斯过程与局部疲劳筛查",weight="bold",size=11)
    for j,(k,x,y,u) in enumerate(zip(["一阶","二阶","端部","跨中","轮压"],g["loo"]["rmse"],g["loo"]["picp95"],["Hz","Hz","mm","mm","N"])):
        fig.text(.373,.235-.037*j,k,color=[BLUE,JADE,GOLD,RUST,INK][j])
        fig.text(.427,.235-.037*j,f"RMSE   {x:.4f} {u}")
        fig.text(.606,.235-.037*j,f"覆盖 {y:.1%}",ha="right")
    fa,fb=[r["fatigue"]["Z14"]["safety_factor"] for r in q["shell"][2:]]
    fig.text(.674,.232,f"热点降低 {q['reduction_pct']:.2f}%     增重 {q['added_kg']:.3f} kg")
    fig.text(.674,.179,f"Z14 安全系数    {fa:.3f} → {fb:.3f}",color=RUST,weight="bold")
    fig.text(.674,.126,"两方案均未达到 1.0。")
    fig.text(.674,.073,"红色虚线为 355 MPa 参考值，短横线为轮压限值。",size=8.2)
    write(fig,2)


def figures(data):
    with mpl.rc_context({"font.family":"Microsoft YaHei","axes.unicode_minus":False,
              "font.size":9,"text.color":INK,"axes.labelcolor":INK,"axes.titlecolor":INK,
              "xtick.color":INK,"ytick.color":INK,"svg.hashsalt":"A-1224","svg.fonttype":"path"}):
        first(data["study"])
        second(data)
        third(data["qualification"])


def report(d):
    s,f,q=d["study"],d["flagship"],d["qualification"]
    m=read(mfg.EVIDENCE)["cases"]
    lines=["# 单层不伸缩桥梁检查车研究 | Stage A","",
        "**engineering_release: false**　仅用于比较和研究，不得据此投产、载人或现场作业。","",
        "## 结论","",
        "四车的静力接触筛查通过。16.41 m 和 42.6 m 的下横梁名义应力超过 355 MPa 参考值，"
        "34 m 的局部增厚降低了热点应力，但疲劳筛查未通过。五组整车模型均有高阶频率落在 1.5–3.0 Hz 内。"
        "下一步应先复核托盘传力、下横梁及门架节点，再用实测支承刚度、模态和工况谱验证。","",
        "总工代理优于固定模板，未稳定优于两种开放搜索。门控减少了负迁移桥数，也丢失了正迁移。"
        "本次比较不能支持大模型带来普遍搜索增益的结论。","",
        "## 1　同预算搜索","",
        "![配对消融与相图]("+FIGS[0]+".png)","",
        "六座桥依次为 "+"、".join(IDS)+"。各臂按桥和种子 0、1、2 配对。每次 240 个不同规格，"
        "共 17 280 个评价名额。无效设计也扣除名额。可行率分母为每臂 4 320 次评价，另列至少命中一个可行点的运行次数。"
        "固定模板保留原双轨固定构型，开放搜索采用同一业主约束和通道检查。严禁上平面交叉撑。"
        "原有频带规则检查一阶和有效参与比不小于 0.10 的其余模态。HV 采用 P2 的质量、造价、轮压和综合损失四目标与逐桥固定参考点，按参考盒体积归一化。","",
        "每代 16 个个体。首个有效力学样本计入预算，随后模型读取频率、约束、Fox–Kapoor 刚度项和质量项、静力伴随导数及门控记忆。"
        "第 80 和 160 次评价后读取当前前沿及代表点导数。定向变异将四项优先级转为响应权重，对同族目录截面及高度改变量排序，实际求解后才计入前沿。"
        "保留跨代非支配档案，生存选择仍受种群容量限制。36 次配对调度中 35 次细化、1 次跳转。"
        "配对实验使用 "+str(s["streams"])+" 次 gpt-6.1-sol 流式请求，记录 "+str(s["tokens"])+" 个令牌。"
        "总工臂同时改变了概念、记忆与调度，因此不能把差值单独归因于语言模型。",""]
    def table(head,rows):
        lines.extend(["|"+"|".join(head)+"|","|"+"|".join(["---"]*len(head))+"|"])
        lines.extend("|"+"|".join(map(str,r))+"|" for r in rows)
        lines.append("")
    table(["臂","HV 均值","可行评价","可行率","命中运行 / 18","无效评价"],
          [(name,f"{r['hv']:.8f}",r["count"],f"{r['rate']:.3%}",r["successes"],r["invalid"])
           for name,r in ((k,s["arms"][k]) for k in ARMS)])
    table(["桥宽 m",*NAMES,"总工对灵敏度 胜/平/负"],
        [[n,*[f"{s['arms'][k]['bybridge'][key]['hv']:.6f}" for k in ARMS],
          "/".join(map(str,s["tests"][2]["bybridge"][key]))] for n,key in zip(SHORT,IDS)])
    lines+=["下表为双侧精确检验。置换检验枚举 2¹⁸ 个符号组合，Wilcoxon 去掉零差后按绝对差并列取平均秩。"
        "同桥种子相关，另对六个逐桥平均差做 2⁶ 次符号翻转。均未作多重比较校正。"
        "总工对灵敏度搜索的负差在按桥汇总后未达到 0.05 显著性水平。",""]
    table(["前者减后者","HV 差","胜/平/负","置换 p","符号秩 p","逐桥置换 p","逐桥符号秩 p"],
        [[NAMES[t["a"]]+" − "+NAMES[t["b"]],f"{t['paired']['mean']:+.8f}","/".join(map(str,t["wtl"])),
            *[f"{t[u][k]:.10g}" for u in ("paired","bridge_paired") for k in ("permutation","wilcoxon")]] for t in s["tests"]])
    lines+=["### 迁移与相图","",
        "迁移审计只改变磁盘记忆，用同一灵敏度引擎、种子 17 和 240 次预算，关闭在线决策。剔除同名源桥，按悬臂比、风压、障碍比和轮压容量分区。"
        "P4 历史技能中的上方交叉撑映射为底部交叉撑，迁移的构型需重新评价。门控相对冷启动在 28 和 32 m 退化，四桥持平。",""]
    table(["策略","均值","相对冷启动","胜/平/负",*SHORT],[[r["policy"],f"{r['mean']:.7f}",f"{r['delta']:+.7f}",
           "/".join(map(str,r["wtl"])),*[f"{v:.5f}" for v in r["values"]]] for r in s["transfer"]])
    lines+=["相图每格使用种子 17。初版 27 格中有 "+str(sum(not r["count"] for r in s["pilot"]))+" 格无可行点。"
        "诊断频带与通道冲突后做了探索性单点试算，并在全部 27 格重新统一运行。每格 144 次，初代一半来自原采样器，另一半按肩高 2 800、端高 1 750 mm 与多档截面分层，含侧面交叉腹杆。"
        "两版未合并前沿，未按格择优。第二版属探索性改进，不是独立盲测。14–26 m 的 12 个格点均命中。30 m、外伸比 0.34 未命中，不推断物理不可行。"
        "离散构型间存在回跳，不能据此认定光滑的唯一临界跨度。",""]
    table(["桥宽 m","0.18","0.26","0.34"],[[14+i*4,*[
        f"{p['count']} → {r['count']} / "+(r["recipe"]["family"] if r["recipe"] else "未找到")
        for p,r in zip(s["pilot"][3*i:3*i+3],s["phase"][3*i:3*i+3])]] for i in range(9)])
    lines+=["## 2　34 m 业主条件与锁定复算","",
        "![旗舰权衡]("+FIGS[1]+".png)","",
        "自然语言解析与 P4 原业主约束交叉核对。双轨、仅矩形管、11 kN 轮压上限下 144 次未找到可行点，"
        "仅开放拓扑仍为 0。仅放宽到 33 kN 命中 61 次，两项同时放宽命中 68 次。模型建议仅放宽轮压。"
        "为研究开放构型，另取两项同时放宽的假设条件，未取得业主变更批准。","",
        f"两次独立搜索各 960 次，种子 17。开放解 {len(f['front'])} 个，锁定后 {len(f['locked'])} 个。"
        f"实测 HV 从 {f['hv_before']:.9f} 降至 {f['hv_after']:.9f}。"
        "锁定根部下弦 RHS 200×200×12、门架 RHS 160×240×12、塔柱 RHS 140×160×8、直门架及钢格栅。"
        "直接比较两次档案，没有合并、截断或强制修正 HV。有限预算搜索不保证任意种子均有同样顺序。",""]
    table(["偏好","设计编号前 12 位","质量 kg","造价 元","轮压 kN","综合损失"],
          [[k,f["preferences"][k]["id"][:12],*[f"{x:.4f}" for x in f["preferences"][k]["axes"][:4]]] for k in PREF])
    lines+=["[34 m STEP](cad_step/mfg_34_0m_flagship.step) · [逐件 BOM](bom/mfg_34_0m_flagship.csv) · [几何明细](bom/mfg_34_0m_flagship.json)","",
        "上述搜索采用概念梁系，走道下距 3 000 mm。制造复核采用作者审阅过的 U 形布置，走道下距 2 250 mm。"
        "两者共享桥宽、轨距、荷载等条件，截面和构件编号不相同。以下实算仅验证制造模型的力学理想化，不作为任一搜索解的实算证明。","",
        "## 3　四车同源计算","",
        "![制造复核]("+FIGS[2]+".png)","",
        "[制造与通行详表](deep_span_mfg_v2_report.md)记录 6 mm 钩净隙、400 mm 塔距、1 805 mm 门架净高、运输界面和回读交体积。"
        "四车各有一个车辆接触连通分量。钩尖退台后余厚 3 mm，防脱碰撞强度未校核。"
        "配重取满足工作 K≥1.50、风暴 K≥1.25、逐轨反力≥max(6 kN, 0.08 倍平均轨载)和系列质量递增的对称整层方案。"
        "16.41 m 车满载作用于最外缘时倾覆力矩较大，仍需约 3 t 配重块。23.5 m 车因系列排序额外增重 611.49 kg。",""]
    table(["桥宽 m","STEP 质量 kg","配重块 kg","重心力臂 mm","工作 K","风暴 K","最小轨载 kN"],
        [[r["parsed"]["fields"]["span_mm"]/1000,*[f"{r['physics'][k]:.4f}" for k in
          ("dead_mass_kg","trim_mass_kg","lever_mm","k_ot_work","k_ot_storm","min_reaction_kn")]] for r in m.values()])
    lines+=["由回读 BOM 逐件取坐标、体积与层厚。BEAM188 保留弦杆、腹杆、下横梁、底部交叉撑、门架及端塔等轴线，"
        "采用刚臂连接切口与构件轴线。YZ 三角腋板按等体积斜杆、拼接面按刚接处理。格栅、踏步、护栏与配重等附属质量按距离平方倒数分配到四个邻近主节点，用 MASS21 表示。"
        "每件自重按重心折算节点力与偏心矩。未建实体焊缝、螺栓滑移、局部接触、轮轨间隙及传动系统。","",
        "每轨两个均衡支点，约束竖向及横桥向位移，首点另约束顺桥向。每支点四轮均分再乘 1.15，未直接求解逐轮非线性接触。"
        "均布作业、左右塔中心、左右最外缘、空载风暴各取正反向。横坡与端面风合力按重心高度换算力偶。"
        "重心高度不能代替实测风压中心，尤其应复核 34 m 风暴力臂。服务正向工况用于预应力模态和正屈曲特征值。"
        "MPP 沿用 P2 的组合角点定义，管壁和 H 型钢板厚减 0.3 mm，铺面组、踏步与格栅质量及活载增加 5%。未求概率意义的最可能失效点，也未证明它在所有响应中最不利。",""]
    v=q["vehicles"]
    table(["批次","梁 / 集中质量","质量 kg","名义应力 MPa","竖向位移 mm","最小轨反力 kN","峰值轮压 / 限值 kN"],
        [[r["batch"],f"{r['beam188']} / {r['mass21']}",*[f"{r[k]:.4f}" for k in
        ("mass_kg","stress_mpa","uy_mm","min_rail_kn")],f"{r['wheel_n']/1000:.4f} / {r['wheel_limit_kn']}"] for r in v])
    table(["批次","预应力频率 f1–f6（Hz）","正屈曲系数 λ1–λ4"],
        [[r["batch"],*[", ".join(f"{x:.5f}" for x in r[k]) for k in ("frequencies_hz","lambda_cr")]] for r in v])
    lines+=[f"四个名义模型最大质量相对差 {max(abs(r['delta_pct']) for r in v if not r['batch'].endswith('MPP')):.3g}%。"
        f"MPP 相对名义 STEP 为 {v[3]['delta_pct']:.4f}%。60 个静力工况最大不平衡力 {max(r['max_force_n'] for r in v):.6f} N，"
        f"最大不平衡矩 {max(r['max_moment_nmm'] for r in v):.4f} N·mm。两侧支点均保持正反力。"
        "名义应力为梁端轴向与双向弯曲组合的最大绝对值。355 MPa 仅作材料参考，不能代替设计许用值。"
        "细化前需复核配重质量的实际分担，尤其是下横梁弯矩对载荷分配的敏感性。","",
        "## 4　门架根部位移子模型","",
        "34 m 右端最外缘载荷负向组合控制，梁单元 160 的节点 168 位于 (6600, −1050, −650) mm。"
        "沿弦杆左右切面和立柱上切面提取同一全局 RST 的三平移三转角，以 u + θ × r 映射到壳切边，逐工况读回核对。"
        "右切面距交点较远，刚截面约束与忽略局部体力会影响结果。"
        "上壁板局部 240×75 mm 范围由 5 加厚到 10 mm，未将增重及局部刚度反馈到整车。"
        "按同一基板厚 5 mm 在距侧壁中面 2、5 mm 处取双面应力分量，线性外推后计算等效应力。"
        "工作态疲劳采用同一位置同一表面的有符号纵向应力范围，排除风暴。",""]
    table(["批次","单元数","热点 MPa","原始峰值 MPa","应力范围 MPa","K3","K4","Z14"],
        [[r["batch"],r["shell181"],f"{r['hotspot_mpa']:.3f}",f"{r['raw_peak_mpa']:.3f}",f"{r['fatigue']['delta_mpa']:.3f}",
         *[f"{r['fatigue'][k]['safety_factor']:.5f}" for k in ("K3","K4","Z14")]] for r in q["shell"]])
    lines+=[f"网格从 5 mm 加密到 3.5 mm，原板和增厚板热点变化分别为 {q['mesh_change_pct'][0]:+.3f}% 和 {q['mesh_change_pct'][1]:+.3f}%。"
        f"细网格热点降低 {q['reduction_pct']:.3f}%，增加 {q['added_kg']:.4f} kg。"
        f"K3、K4 和 Z14 安全系数分别增加 "+ "、".join(f"{q['gains_pct'][k]:.3f}%" for k in ("K3","K4","Z14"))+"。"
        "沿用项目 p16_submodel_verify 的 GB/T 3811 正应力 K3、K4 场景和独立 Z14 参考范围 36 MPa，按 200 万次筛查。"
        "这些类别未经焊缝细节确认。线弹性原始峰值已超屈服，未做弹塑性分析和实测谱寿命验证。","",
        "## 5　多保真残差校准","",
        "以 P4 延续的 21 个锚点和本次 5 个锚点拟合对数残差。新增低保真模型采用相同轴线与刚臂，"
        "以欧拉梁刚度和集中质量求解，不计预应力。原生 BEAM188 为高保真端。"
        "采用固定尺度 Matérn 3/2 核，逐点删除并在训练子集内重新校准区间。频率按阶次配对，没有振型跟踪。",""]
    gp=q["gp"]
    loo=gp["loo"]
    table(["响应","原始 RMSE","校正 RMSE","95% 区间实测覆盖"],[[k,f"{u:.8f}",f"{x:.8f}",f"{y:.6%}"]
        for k,u,x,y in zip(gp["targets"],loo["raw_rmse"],loo["rmse"],loo["picp95"])])
    lines+=["跨中位移校正后误差增大。原模型有 1 次将带内频率预测到带外，校准区间覆盖该风险。各响应覆盖均为 25/26。同一桥的名义与角点有相关性，"
        "逐点留一不等同于按桥留一，不能推出新桥有 95% 覆盖保证。","",
        "## 6　可复核记录","",
        f"运行目录为 `{ROOT}`。`search` 保存逐次编号、目标和约束，`events` 保存 NDJSON，`transcripts` 保存 {d['streams']} 份模型回执。"
        "归档前核对退出码、反力、日志及结果哈希。五个整车批次和四个正式子模型批次各为零错误、零警告。"
        "另一次试算 MFG_34_0M_FLAGSHIP_SHELL_50_PL5 因 VENG 输出标签无效有一条警告，独立保留并排除。"
        "32 m 初次搜索因整数与浮点坐标摘要不一致中断，统一表示后按原种子重做中断运行。"
        "离线验证重建命令流、校验回执和结果文件，复算统计与低保真模型，不再调用付费接口或重新求解。","",
        "[封印证据](deep_span_stage_a_evidence.json) · [制造模型证据](deep_span_mfg_v2_evidence.json)",""]
    return "\n".join(lines)


def publish_all(data):
    figures(data)
    REPORT.write_text(report(data),encoding="utf8",newline="\n")
