"""Two quantitative grids. (1) Numerical closure does not imply fidelity
agreement. (2) Changes in stiffness and inertia compete at different locations.
Every plotted result comes from the graph, FD ledger or audited native fields.
"""
from dataclasses import replace
from pathlib import Path
import sys
import tempfile

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np

from .ansys_compiler import ROOT,DOCS,put,require
from .graph_builder import build_graph
from .profiles import Profile
from .loads_and_cost import inventory

BLUE = "#22507B"
TEAL = "#00877F"
AMBER = "#C45F25"
INK = "#183244"
SOFT = "#557080"
WIDTHS = ("16.41","24","32","36","44")
X = np.arange(5)
STYLE = {"font.family":["Microsoft YaHei","sans-serif"],"svg.fonttype":"none","pdf.fonttype":42,
         "font.size":7.4,"text.color":INK,"axes.labelcolor":INK,"axes.edgecolor":"#A7B9C3",
         "xtick.color":INK,"ytick.color":INK,"axes.spines.right":False,"axes.spines.top":False,
         "axes.linewidth":.6,"legend.frameon":False,"axes.unicode_minus":False,
         "svg.hashsalt":"P1-deep-span","xtick.major.size":2,"ytick.major.size":2,
         "xtick.minor.visible":False,"ytick.minor.visible":False}


def _grid(titles):
    fig,axes = plt.subplots(2,2,figsize=(8.6,6),dpi=300)
    fig.subplots_adjust(left=.101,right=.975,bottom=.101,top=.855,wspace=.295,hspace=.70)
    for letter,ax,(title,note) in zip("abcd",axes.flat,titles):
        ax.text(-.17,1.345,letter,transform=ax.transAxes,weight="bold",fontsize=11,va="top",color=BLUE)
        ax.text(-.066,1.345,title,transform=ax.transAxes,weight="bold",fontsize=9.3,va="top")
        ax.text(-.066,1.198,note,transform=ax.transAxes,fontsize=6.9,color=SOFT,va="top")
        ax.set_axisbelow(True)
        ax.grid(axis="y",lw=.45,color="#DAE4EA")
    return fig,axes.flat


def _key(ax,entries):
    ax.legend(ncols=entries,loc="lower left",bbox_to_anchor=(-.01,1.006),borderaxespad=0,
              handlelength=1.35,columnspacing=1.15,handletextpad=.4,fontsize=6.6)


def _width(ax):
    ax.set_xticks(X,WIDTHS)
    ax.set_xlabel("桥面总宽（m）")


def validation(records,measurements):
    fig,(a,b,c,d) = _grid([
        ("同构型两种模型的响应偏差","以 Python 结果为基准，正值表示 ANSYS 结果较大"),
        ("解析敏度与中心差分核对","364 个参数 × 10 项响应，虚线为误差限值"),
        ("整体屈曲与静力平衡","首阶正荷载因子除以 4，残差分别除以对应限值"),
        ("单方案计算耗时","Python 全工况、六阶模态与解析敏度，每例重复 8 次")])
    anchors = [r["anchor"] for r in records]
    def delta(q,k):
        def value(m):
            return m["frequencies_hz"][0] if k=="f1" else m[k]
        return 100*(value(q["ansys"])/value(q["python"])-1)
    for idx,(key,text,color) in enumerate(zip(("f1","tip_mm","mid_mm","wheel_n"),
            ("一阶频率","臂端位移","跨中位移","轮压"),(BLUE,TEAL,AMBER,"#9278AB"))):
        a.bar(X+(idx-1.5)*.185,[delta(q,key) for q in anchors],.17,color=color,label=text)
    a.axhline(0,lw=.65,color=INK)
    a.set_ylabel("相对偏差（%）")
    _width(a)
    _key(a,4)
    a.set_ylim(-29,31)
    for j,v in enumerate(measurements):
        arr = np.asarray(v["errors"])
        require(arr.min()>0,"log chart needs strictly positive observed errors")
        loc = np.linspace(j-.40,j+.40,arr.shape[1])
        for slice_,color,label in ((slice(6),BLUE,"六阶频率"),(slice(6,10),TEAL,"静力响应与质量")):
            block = arr[slice_]
            b.scatter(np.tile(loc,len(block)),block.flatten(),s=1.9,alpha=.5,c=color,
                      edgecolors="none",label=label if j==0 else None)
    b.axhline(1.e-5,ls="--",color=AMBER,lw=1,label="限值 0.00001")
    b.set_yscale("log")
    b.set_ylim(1.e-13,4.e-5)
    b.set_ylabel("敏度误差（对数刻度）")
    _width(b)
    _key(b,3)
    curves = [([q["ansys"]["lambda_cr_1"]/4 for q in anchors],"屈曲因子比",BLUE,"o"),
              ([r["max_force_n"]/.01 for r in records],"力残差比",TEAL,"s"),
              ([r["max_moment_nmm"]/2 for r in records],"力矩残差比",AMBER,"^")]
    for vals,label,color,marker in curves:
        c.plot(X,vals,color=color,marker=marker,label=label,ms=3.8,lw=1.2)
    c.axhline(1,ls="--",color=SOFT,lw=.7)
    c.set_yscale("log")
    c.minorticks_off()
    c.set_ylim(2.e-6,60)
    c.set_ylabel("实测值 / 限值")
    _width(c)
    _key(c,3)
    ms = [v["mean_ms"] for v in measurements]
    d.bar(X,ms,width=.57,color=BLUE)
    d.axhline(80,ls="--",color=AMBER,lw=1,label="目标上限 80 ms")
    d.axhline(np.mean(ms),color=TEAL,lw=1.2,label=f"总均值 {np.mean(ms):.2f} ms")
    d.set_ylim(0,90)
    d.set_ylabel("平均耗时（ms）")
    _width(d)
    _key(d,2)
    return fig


def _alternatives(g):
    s = g.spec
    return [inventory(build_graph(g.bridge,config)) for config in (
        s,replace(s,wheel_count=6,rail_positions_mm=(-2100.,0.,2100.)),
        replace(s,sections={"mid.upper_chord":Profile("BOX",100,150,tw=6,tf=8)}))]


def _rail(records):
    data = {x["case"]:np.array(x["support_n"]).reshape(3,2).sum(axis=1)/1000 for x in records[-1]["cases"]}
    return [data[n] for n in ("ADJACENT_1","SETTLE_+-+","SETTLE_-+-")]


def mechanics(records,graphs,results):
    fig,(a,b,c,d) = _grid([
        ("壁厚变化对基频的影响","32 m 构型，Fox–Kapoor 刚度与惯性项按相对变化归一化"),
        ("各构型预应力模态频率","ANSYS 按频率升序排列，浅色区为 1.5 至 3.0 Hz"),
        ("构件应变能占比（%）","ANSYS 控制工况与一阶模态，两列为一组"),
        ("轨道高差与增轨代价","上表为 44 m 支反力（kN），下表为 16.41 m 方案")])
    s = results[2].sensitivity
    keys = ("outer.tower.t","outer.lower_chord.t","root.upper_chord.t","root.portal_frame.t")
    ids = [s.parameters.index(k) for k in keys]
    x = np.arange(4)
    for term,color,label in ((s.stiffness_term,TEAL,"刚度贡献"),(s.mass_term,AMBER,"质量贡献")):
        a.bar(x,term[0,ids]*s.values[ids]/results[2].f1_hz,.52,color=color,label=label)
    a.scatter(x,s.total[0,ids]*s.values[ids]/results[2].f1_hz,s=20,marker="D",c=INK,
              label="净敏度",zorder=4,edgecolors="white",linewidth=.55)
    a.axhline(0,color=SOFT,lw=.6)
    a.set_ylim(-.206,.125)
    a.set_xticks(x,("端塔","外段下弦","根部上弦","门架"))
    a.set_ylabel("基频对壁厚的对数导数")
    _key(a,3)
    freq = np.array([r["anchor"]["ansys"]["frequencies_hz"] for r in records])
    b.axhspan(1.5,3.,color="#F8E5D4",zorder=0)
    for k,color in enumerate((BLUE,TEAL,AMBER,"#8D71AC","#4F839B","#937044")):
        b.scatter(X+(k-2.5)*.13,freq[:,k],s=16,marker="os^Dpv"[k],color=color,label=f"{k+1} 阶")
    b.set_ylabel("频率（Hz）")
    b.set_ylim(0,8)
    _width(b)
    _key(b,6)
    bands = [("upper_chord","lower_chord"),("vertical_web","diag_web"),("portal_frame","header"),
             ("tower",),("deck",),("plan","transverse_tie","guardrail","stay")]
    energy = []
    for rec in records:
        q = rec["anchor"]
        for row in (q["ansys"]["static_sene"],q["ansys"]["modal_sene"][0]):
            energy.append([100*sum(v for name,v in zip(q["groups"],row) if name in group) for group in bands])
    data = np.array(energy).T
    require(np.allclose(data.sum(0),100),"energy grouping")
    c.grid(False)
    c.imshow(data,aspect="auto",cmap=LinearSegmentedColormap.from_list("sene",
             ["#F0F6FA","#8ACFC6","#30728D","#133C67"]),vmin=0,vmax=75)
    for (i,j),v in np.ndenumerate(data):
        c.text(j,i,f"{v:.1f}",ha="center",va="center",fontsize=6.3,color="white" if v>=40 else INK)
    for j,label in enumerate(WIDTHS):
        c.text((j+.5)/5,1.035,label+" m",transform=c.transAxes,ha="center",fontsize=6.8,color=BLUE)
        if j:
            c.axvline(2*j-.5,color="white",lw=2)
    c.set_xticks(range(10),["静力","模态"]*5,fontsize=6.1)
    c.set_yticks(range(6),("弦杆","腹杆","门架","端塔","铺面","其余"))
    c.tick_params(length=0)
    d.set_axis_off()
    def table(y,headers,labels,values,accent):
        cols = (.025,.49,.69,.89)
        d.add_patch(plt.Rectangle((0,y-.052),1,.112,transform=d.transAxes,color=accent,clip_on=False))
        for j,(pos,t) in enumerate(zip(cols,headers)):
            d.text(pos,y,t,transform=d.transAxes,va="center",ha="center" if j else "left",
                   color="white",fontsize=6.9)
        for i,(label,row) in enumerate(zip(labels,values),1):
            h = y-i*.11
            for j,(pos,t) in enumerate(zip(cols,[label,*row])):
                d.text(pos,h,t,transform=d.transAxes,va="center",ha="center" if j else "left",
                       color=INK,fontsize=6.8)
            d.plot([0,1],[h-.052]*2,transform=d.transAxes,color="#CCDDE4",lw=.5,clip_on=False)
    table(.98,("轨面位移（mm）","左轨","中轨","右轨"),("0 / 0 / 0","+4 / -4 / +4","-4 / +4 / -4"),
          [[f"{v:.2f}" for v in row] for row in _rail(records)],BLUE)
    table(.435,("结构方案","总价 / 万元","土建 / 万元","DFM"),("双轨方管母型","新增中轨","跨中箱形上弦"),
          [(f"{v.cost_rmb/1.e4:.2f}",f"{dict(v.costs)['bridge_modification']/1.e4:.2f}",f"{v.dfm:.1f}")
           for v in _alternatives(graphs[0])],TEAL)
    return fig


def render(records,graphs,results,measurements):
    from .run_p1_verify import FIGS
    scripts = Path.home()/".codex/skills/nature-figure/scripts"
    sys.path.insert(0,str(scripts))
    try:
        from audit_panel_alignment import require_matplotlib_panel_alignment
    finally:
        sys.path.pop(0)
    folder = Path(tempfile.mkdtemp(dir=ROOT,prefix="publication_"))
    with mpl.rc_context(STYLE):
        for title,fig in zip(FIGS,(validation(records,measurements),mechanics(records,graphs,results))):
            fig.canvas.draw()
            require_matplotlib_panel_alignment(fig,json_out=folder/(title+".alignment.json"))
            fig.savefig(folder/(title+".svg"),metadata={"Date":None})
            fig.savefig(folder/(title+".png"),dpi=300)
            fig.savefig(folder/(title+".pdf"))
            plt.close(fig)
    return folder


def report_text(records,graphs,results,measurements):
    n = sum(len(r["cases"]) for r in records)
    peak = max(np.max(x["errors"]) for x in measurements)
    mean = np.mean([x["mean_ms"] for x in measurements])
    rows = [
        "# 宽跨度桥梁检查车的双模型验证与解析敏度",
        "",
        f"五种构型共完成 {n} 组静力计算。各构型均采用同一结构图和同一组节点荷载。"
        "ANSYS 18.0 的首阶正屈曲因子均超过 4，但静力平衡和敏度校验通过并不意味着两种模型的动力响应一致。"
        if all(r["buckling_pass"] for r in records) else "存在首阶正屈曲因子低于 4 的构型，未通过屈曲筛查。",
        "",
        "## 1　响应对照",
        "",
        "各单元格按 Python / ANSYS 排列。位移取全部工况下的最大绝对竖向位移，轮压按相同的台车分配系数换算。偏差以 Python 为分母。",
        "",
        "|桥宽 / m|质量 / kg|基频 / Hz|基频偏差|臂端 / mm|跨中 / mm|轮压 / kN|",
        "|---:|---:|---:|---:|---:|---:|---:|"]
    for width,item in zip(WIDTHS,records):
        q = item["anchor"]
        p,h = q["python"],q["ansys"]
        def pair(key,scale=1.):
            return f"{p[key]/scale:.3f} / {h[key]/scale:.3f}"
        f,g = p["frequencies_hz"][0],h["frequencies_hz"][0]
        rows.append(f"|{width}|{pair('mass_kg')}|{f:.4f} / {g:.4f}|{100*(g/f-1):+.2f}%|"
                    f"{pair('tip_mm')}|{pair('mid_mm')}|{pair('wheel_n',1000)}|")
    rows += ["",
        "44 m 构型的基频偏差最大。24 m 构型的跨中位移由约 0.79 mm 降至 0.60 mm，"
        "百分比偏差较大，绝对差约 0.19 mm。双轨构型的轮压接近受整体平衡约束，不能单独作为构件刚度准确的证据。",
        "",
        "Python 采用集中平动质量、梁与双线性膜单元。原生模型采用二次 BEAM188、顶面偏置 SHELL181 和 MASS21，"
        "以刚性约束连接铺面和支承点，保留分布质量与预应力。两种模型均直接施加包含自重的节点力，避免重复计重。"
        "模态按频率排序，未作振型相关性配对。近重频和振型交换可能影响逐阶偏差，后续拟合残差前应复核。",
        "",
        f"![双模型响应、敏度误差、屈曲与平衡、耗时](fig_deep_span_p1_validation_and_sensitivity.png)",
        "",
        "## 2　控制工况与原生计算核验",
        "",
        "以各静力工况中弦杆最大轴向压力选择预应力状态。分别重算模态与屈曲初始应力，"
        "提取六阶模态及四个正屈曲荷载因子。屈曲因子只对应选定工况，未对所有工况逐一进行屈曲分析。",
        "",
        "|桥宽 / m|控制工况|正屈曲因子 1 至 4|最大力残差 / N|最大力矩残差 / (N·mm)|SENE 相对 L1 误差|",
        "|---:|---|---|---:|---:|---:|"]
    for width,item in zip(WIDTHS,records):
        q = item["anchor"]
        factors = "、".join(f"{v:.3f}" for v in q["ansys"]["lambda_cr"])
        rows.append(f"|{width}|{q['governing']}|{factors}|{item['max_force_n']:.3e}|"
                    f"{item['max_moment_nmm']:.3e}|{item['max_sene_relative_l1']:.3e}|")
    rows += ["",
        "最终五批日志均为 0 错误、0 警告。逐工况、逐阶比较 ETABLE 与二进制 ENG 的单元应变能，保留预应力下的有符号项。"
        "32 m 构型在 LC5 中移除两根松弛拉杆的刚度并保留质量，另两根拉杆承受拉力。"
        "44 m 构型在台车质量节点施加轨道高差，特征值分析对受力平衡态施加齐次增量约束。",
        "",
        "## 3　敏度与构型选择",
        "",
        f"相对步长为 10⁻⁶。五种构型共 364 个连续参数，每个参数核对六阶频率、臂端与跨中位移、轮压及质量，"
        f"共 3 640 项。误差按无量纲对数导数计算，分母下限为 10⁻⁴，最大误差为 {peak:.4e}。"
        f"结构图建立后，各构型重复计算 8 次，平均耗时 {mean:.2f} ms。敏度只适用于当前拓扑、控制响应和拉杆受力状态。",
        "",
        "32 m 构型的端塔与外段下弦增厚时，惯性项的负贡献超过刚度收益。局部减薄有望同时降低质量并提高基频。"
        "门架及根部上弦的增厚方向相反，需结合屈曲、应力与疲劳限制复核。五种构型均有原生频率落入 1.5 至 3.0 Hz 区间，"
        "仍需结合振型参与率、行走荷载与阻尼评估舒适性。",
        "",
        "44 m 构型的中轨反力在两组相反高差下约为 11.09 和 95.57 kN。"
        "16.41 m 算例的增轨费用按 1 000 m 桥长估算，造价及制造复杂度仅供同一假设下比较。",
        "",
        "![刚度与惯性贡献、模态、应变能与轨道反力](fig_deep_span_p1_span_mechanics_and_stiffness_mass.png)",
        "",
        "## 4　实体净距与证据范围",
        "",
        "|构型|回读实体数（含桥体）|最小净距 / mm|车桥交体积 / mm³|归档文件数|",
        "|---|---:|---:|---:|---:|"]
    for item in records:
        cad = item["cad"]
        rows.append(f"|[{item['case']}](cad_step/deep_span_p1_{item['case']}.step)|{cad['solids']}|"
                    f"{cad['min_clearance_mm']:.3f}|{cad['common_mm3']:.1f}|{len(item['archive']['files'])}|")
    rows += ["",
        "STEP 装配体按原始位置逐体回读并核对颜色、实体数、体积和包围盒。净距核验包含门架钢构，"
        "未建立轮轨接触副。结果限于未变形车体与桥体，不包含焊接接头内部相交、制造公差和运行动态净空。"
        "24 m 算例距 150 mm 下限仅余约 0.81 mm，应优先复核。",
        "",
        "本次验证用于数值方法研究和跨模型残差建模。五个样本不足以证明跨桥型外推精度，"
        "也不构成施工图、产品定型或工程放行依据。",""]
    return "\n".join(rows)


def publish(records,graphs,results,measurements):
    from .run_p1_verify import FIGS,REPORT
    folder = render(records,graphs,results,measurements)
    for name in FIGS:
        for ext in (".png",".svg"):
            file = name+ext
            put(DOCS/file,(folder/file).read_bytes())
    put(REPORT,report_text(records,graphs,results,measurements).encode("utf8"))
    print("Publication QA",folder.name,flush=True)

