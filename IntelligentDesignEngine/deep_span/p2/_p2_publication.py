"""中文定量图和基于审计记录的验证报告。"""
from pathlib import Path
import sys
import tempfile
import numpy as np
from .._p1_publication import (_grid, _key, _width, STYLE, BLUE, TEAL, AMBER,
                               INK, SOFT, X, mpl, plt)
from ..ansys_compiler import DOCS, put
from .pareto_engine import PREF
from .residual_gp import TARGETS

COLORS = (SOFT,AMBER,TEAL)
NAMES = ("固定模板","无引导","敏度引导")
FIGS = ("fig_deep_span_p2_pareto_and_ablation","fig_deep_span_p2_residual_gp_and_robustness")
REPORT = DOCS/"deep_span_p2_report.md"


def pareto(data):
    summary = list(data["search"].values())
    fig,(a,b,c,d) = _grid([
        ("宽桥非支配解的二维投影","圆点为 32 m，三角为 44 m。固定模板在 44 m 未找到可行解"),
        ("超体积与可行率增量","柱为三种子的合并前沿，菱形为敏度引导相对无引导的可行率差"),
        ("32 m 桥的偏好投影","按前沿极差归一化，越低越优。低轮压与均衡选择重合"),
        ("工程约束锁定后的前沿变化","以各自独立搜索的膝点为基准，负值表示锁定后下降")])
    for i,(name,color) in enumerate(zip(NAMES,COLORS)):
        for j,marker in ((2,"o"),(4,"^")):
            p = np.asarray(summary[j]["methods"][i]["points"])
            if len(p):
                a.scatter(p[:,0]/1000,p[:,3],s=9,marker=marker,c=color,alpha=.72,lw=0,
                          label=name if j==2 else None)
        b.bar(X+.225*(i-1),[item["methods"][i]["pooled_hv"] for item in summary],
              .21,label=name,color=color)
    a.set_xlabel("整车质量（t）")
    a.set_ylabel("柔度与舒适性损失")
    a.set_yscale("log")
    a.set_yticks([.4,.6,1,2,3],["0.4","0.6","1","2","3"])
    a.minorticks_off()
    _key(a,3)
    def rate(item,i):
        runs = item["methods"][i]["samples"]
        return np.mean([r["feasible"]/r["budget"] for r in runs])
    b.plot(X,[rate(s,2)-rate(s,1) for s in summary],"D",color=INK,ms=4,label="可行率差")
    b.axhline(0,color=INK,lw=.6)
    b.set_ylabel("归一化超体积或比例差")
    b.set_ylim(-.05,.43)
    _width(b)
    _key(b,4)
    z = np.array(summary[2]["methods"][2]["points"])
    for name,marker,color in zip(PREF,("o","^","s","x"),(AMBER,TEAL,BLUE,INK)):
        pick = summary[2]["preferences"][name]
        y = (np.array(pick["axes"])-z.min(0))/np.maximum(np.ptp(z,axis=0),1.e-12)
        c.plot(y,marker=marker,ls="--" if marker=="x" else "-",color=color,lw=1,
               ms=4,mfc="white",label=name)
    c.set_xticks(range(7),["质量","造价","轮压","损失","工艺","利用率","频带"])
    c.set_ylabel("相对损失")
    c.set_ylim(-.05,1.05)
    _key(c,4)
    for i,(name,lock) in enumerate(data["locks"].items()):
        vals = [100*lock["delta_hv"]/lock["hv_unlocked"],*lock["shift_pct"]]
        d.bar(np.arange(5)+(i-.5)*.36,vals,.34,color=(BLUE,TEAL)[i],
              label=name[3:5]+" m  ΔHV = "+format(lock["delta_hv"],".4f"))
    d.axhline(0,lw=.7,color=INK)
    d.set_ylabel("相对变化（%）")
    d.set_xticks(range(5),["超体积","质量","造价","轮压","频带裕量"])
    _key(d,2)
    return fig


def residual(data,anchors):
    stages = data["loo"]
    final = stages[-1]
    fig,(a,b,c,d) = _grid([
        ("留一预测与原生计算","纵线为学生化经验区间。频率除以 3 Hz，位移除以 10 mm"),
        ("随锚点扩充的留一验证","频率和位移误差采用左图尺度，覆盖率为五项响应的均值"),
        ("五个膝点的原生复核","浅色带为 1.5 至 3 Hz，屈曲指标为首阶载荷因子与限值之比"),
        ("制造与荷载联合扰动","柱高为原生值，分别除以 3 Hz、轮压限值及屈曲限值 4")])
    native = np.array([p["ansys"] for p in anchors])
    for k,divisor,color,marker,label in ((0,3,BLUE,"o","一阶频率"),(2,10,TEAL,"s","臂端位移")):
        x = native[:,k]/divisor
        y = np.asarray(final["pred"])[:,k]/divisor
        lo,hi = [np.asarray(final[t])[:,k]/divisor for t in ("lower","upper")]
        a.errorbar(x,y,yerr=[y-lo,hi-y],fmt=marker,color=color,ms=3,elinewidth=.65,
                   capsize=1.4,alpha=.83,label=label)
    bound = max(a.get_xlim()[1],a.get_ylim()[1])
    a.plot([0,bound],[0,bound],ls="--",c=SOFT,lw=.8,label="等值线")
    a.set(xlim=(0,bound),ylim=(0,bound),xlabel="ANSYS 归一化响应",ylabel="留一预测")
    _key(a,3)
    n = np.array([s["n"] for s in stages])
    for k,divisor,color,marker,label in ((0,3,BLUE,"o","频率误差"),(2,10,TEAL,"s","位移误差")):
        b.plot(n,[s["rmse"][k]/divisor for s in stages],marker=marker,lw=1.3,ms=4,c=color,label=label)
    b.plot(n,[np.mean(s["picp95"]) for s in stages],"^-",color=AMBER,ms=4,label="覆盖率")
    b.axhline(.95,ls="--",lw=.7,c=SOFT,label="名义 95%")
    b.set(ylim=(-.04,1.04),xticks=n,xlabel="原生锚点数",ylabel="归一化均方根误差或覆盖率")
    _key(b,4)
    rows = data["batches"]
    c.axhspan(1.5,3,color="#F9E3CE")
    c.plot(X,[r["frequencies_hz"][0] for r in rows[:5]],"o-",color=TEAL,ms=4,label="一阶频率")
    c.plot(X,[r["lambda_cr"][0]/4 for r in rows[:5]],"s-",color=BLUE,ms=4,label="屈曲指标")
    c.set_yscale("log")
    c.set_ylim(1,65)
    c.set_yticks([1,1.5,3,5,10,20,50],["1","1.5","3","5","10","20","50"])
    c.set_ylabel("频率（Hz）或屈曲指标")
    _width(c)
    _key(c,2)
    for j,(idx,color,label) in enumerate(zip((2,-2,4,-1),(BLUE,"#8BA9C4",TEAL,"#83C0B4"),
                                             ("32 m","32 m 扰动","44 m","44 m 扰动"))):
        r = rows[idx]
        d.bar(np.arange(3)+(j-1.5)*.19,[r["frequencies_hz"][0]/3,r["wheel_n"]/33000,
                                       r["lambda_cr"][0]/4],.18,color=color,label=label)
    d.axhline(1,ls="--",color=INK,lw=.7)
    d.set_yscale("log")
    d.set_ylim(.32,17)
    d.set_yticks([.5,1,2,4,8,16],["0.5","1","2","4","8","16"])
    d.set_xticks(range(3),["一阶频率","最大轮压","屈曲因子"])
    d.set_ylabel("原生值与参考值之比")
    _key(d,4)
    return fig


def render(root,data,anchors):
    scripts = Path.home()/".codex/skills/nature-figure/scripts"
    sys.path.insert(0,str(scripts))
    try:
        from audit_panel_alignment import require_matplotlib_panel_alignment
    finally:
        sys.path.pop(0)
    folder = Path(tempfile.mkdtemp(dir=root,prefix="publication_"))
    with mpl.rc_context({**STYLE,"font.family":["Microsoft YaHei","sans-serif"],
                         "font.size":7.4,"pdf.fonttype":42,"svg.fonttype":"none",
                         "svg.hashsalt":"deep_span_p2"}):
        for title,fig in zip(FIGS,(pareto(data),residual(data,anchors))):
            fig.canvas.draw()
            require_matplotlib_panel_alignment(fig,json_out=folder/(title+".alignment.json"))
            fig.savefig(folder/(title+".svg"),metadata={"Date":None})
            fig.savefig(folder/(title+".png"),dpi=300)
            fig.savefig(folder/(title+".pdf"))
            plt.close(fig)
    return folder


def report_text(data):
    lines = [
        "# 宽跨检查车的约束多目标搜索与跨模型复核",
        "",
        "研究验证用，工程放行标志为 engineering_release = false。算例编号沿用 P1。"
        "固定模板采用两外轨、等高 1600 mm 和统一矩形管弦杆。开放搜索保留各桥的支承、轮廓及荷载环境。",
        "",
        "## 受控比较",
        "",
        "各组采用种子 17、41、83，每次评估 240 个互异规格，种群为 16，几何拒绝计入预算。"
        "按可行性、非支配层级和拥挤度选择。四目标为质量、造价、最大轮压及柔度与舒适性损失。"
        "损失由两处位移和（mm）除以桥宽（m）、竖向与侧向加速度分别除以 0.5 和 0.2 m/s² "
        "以及 0.2/(0.1+频带裕量) 相加得到。按桥宽 B（m）取参考点 (1000B kg, 45000B 元, 40 kN, 10)。"
        "HV 为参考点内支配区域的精确体积除以参考长方体体积。",
        "",
        "|桥宽/m|算法|合并 HV|种子 HV 均值 ± 样本标准差|可行数/720|首次可行代|均耗时/s|",
        "|---:|---|---:|---:|---:|---|---:|"]
    for item in data["search"].values():
        for method,label in zip(item["methods"],NAMES):
            runs = method["samples"]
            h = [s["hv"] for s in runs]
            first = "/".join(str(s["first"] or "无") for s in runs)
            lines.append(f'|{item["reference"][0]/1000:g}|{label}|{method["pooled_hv"]:.6f}|'
                         f'{np.mean(h):.5f} ± {np.std(h,ddof=1):.5f}|{sum(s["feasible"] for s in runs)}|'
                         f'{first}|{np.mean([s["seconds"] for s in runs]):.2f}|')
    lines += ["","与无引导搜索相比，敏度引导在四座桥上提高了可行率，仅在 44 m 桥上提高了合并 HV。"
              "两种开放搜索均在首代找到可行解。耗时来自并行作业的实测墙钟时间，三次重复不足以证明普遍优势。",
              "","![搜索、偏好与锁定比较]("+FIGS[0]+".png)","","## 偏好与锁定","",
              "七轴另含工艺复杂度、最大利用率及频带损失。将各轴极差归一化，最小化基础和加偏好损失的正倍数。"
              "经济、刚度安全和轮压采用正权重线性损失，均衡采用加权欧氏距离及线性增广。"
              "设偏好强度 t₂ > t₁，相加两次最优性不等式可得 (t₂−t₁)(L₂−L₁) ≤ 0。"
              "五桥四类偏好各七次增量共 140 次均无反转，允许相邻最优方案相同。"
              "锁定后以相同预算重新搜索，分别选取前后膝点。24 m 限全钢矩形管并保留钢格栅，"
              "32 m 将中段和根部上下弦锁定为 140 × 180 × 8 mm 矩形管并禁用铝塔。",
              "","|桥宽/m|ΔHV|质量/%|造价/%|轮压/%|频带裕量/%|","|---:|---:|---:|---:|---:|---:|"]
    for k,v in data["locks"].items():
        lines.append(f'|{k[3:5]}|{v["delta_hv"]:+.6f}|'+
                     "|".join(f"{x:+.2f}" for x in v["shift_pct"])+"|")
    lines += ["","## 跨模型残差与原生复核","",
              "先加入五个膝点，再按预测不确定度、频带边界及净距与轮压裕量选取三个不同桥宽的方案，"
              "同时复核两个联合扰动点。高斯过程拟合原生值与 Python 值的对数比，采用固定尺度 Matérn 3/2 核。"
              "每次留一均在其余样本上重新计算学生化留一残差的经验分位数。样本少于 19，"
              "分位数截于样本最大值，名义 95% 区间没有有限样本覆盖保证。相同桥型的近邻可能使误差偏小。",
              "","|锚点数|响应|留一 RMSE|经验覆盖率/%|","|---:|---|---:|---:|"]
    for s in data["loo"]:
        for k,err,cov in zip(TARGETS,s["rmse"],s["picp95"]):
            lines.append(f'|{s["n"]}|{k}|{err:.5f}|{100*cov:.2f}|')
    lines += ["","按前两阶次序频率逐项统计，低保真预测在带外而原生值在带内的样本中，区间与禁带相交者计为拦截。"
              +"，".join(f'{s["n"]} 个锚点时'+(f'拦截 {s["intercepted"]}/{s["false_safe"]}'
                       if s["false_safe"] else "无误放样本，拦截率未定义") for s in data["loo"])+"。",
              "","![留一验证与联合扰动]("+FIGS[1]+".png)","",
              "|批次|Python / 原生一阶频率 Hz|原生轮压 kN|首阶屈曲因子|最小接触 N|原生筛查|",
              "|---|---:|---:|---:|---:|---|"]
    for r in data["batches"]:
        lines.append(f'|{r["label"]}|{r["python"]["py"][0]:.4f} / {r["frequencies_hz"][0]:.4f}|'
                     f'{r["wheel_n"]/1000:.3f}|{r["lambda_cr"][0]:.3f}|{r["native"]["min_contact_n"]:.1f}|'
                     f'{"通过" if r["native"]["pass"] else "未通过"}|')
    lines += ["","MPP 为指定联合角点，管壁及翼缘腹板减薄 0.3 mm，活载与踏板质量增加 5%，"
              "三轨沉降幅值增至 5 mm。原生复核按梁端内力、截面应力、支反力和模态参与率应用 P1 判据。"
              "单个角点不能证明全域可靠性，线性屈曲因子不能替代缺陷与非线性稳定分析。",
              f'十个完成批次均为零错误、零警告。WLB 回读 {data["archived"]} 个大文件，待归档数为零。'
              "一次许可证启动失败发生于求解前，保留原日志并在新目录重试。",""]
    for name,step in data["steps"].items():
        lines.append(f'- {name[3:5]} m 膝点有 {step["solids"]} 个实体，'
                     f'车辆与桥梁交叠体积为 {step["common_mm3"]:.1f} mm³，最小净距为 {step["min_clearance_mm"]:.1f} mm。')
    return "\n".join(lines)+"\n"


def publish(root,data,anchors):
    folder = render(root,data,anchors)
    for title in FIGS:
        for ext in ("svg","png"):
            path = folder/(title+"."+ext)
            put(DOCS/path.name,path.read_bytes())
    put(REPORT,report_text(data).encode("utf8"))

