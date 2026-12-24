"""Render paired optimizer results, observed transfer and held-out diagnostics."""
import sys
import tempfile
from pathlib import Path
import numpy as np
from matplotlib.colors import ListedColormap
from matplotlib.patches import Patch
from .._p1_publication import _grid, _key, _width, STYLE, BLUE, AMBER, TEAL, INK, SOFT, X, mpl, plt
from ..ansys_compiler import DOCS, put

COLORS = (BLUE,TEAL,AMBER,"#805E9F")


def groups(data):
    rows = data["rows"]
    return [rows[:1]]+[rows[j:j+2] for j in (1,3,5,7)]


def comparison(data):
    fig,(a,b,c,d) = _grid([
        ("等预算前沿与可行率","柱为平均 HV，圆点为可行率。16.41 m 单独检查母型收敛"),
        ("拓扑调整前后的合并前沿","虚线为决策时点。每条线为两个种子的分段终点均值"),
        ("需业主批准的可行协商方案","空心圆为可行备选，实心菱形为模型推荐，原约束均未找到解"),
        ("未见桥与协商膝点的原生复核","浅色为避让带。38 m 第三阶在带内，最大参与率为 6.61%")])
    for j,(mode,color,text) in enumerate((("plain",BLUE,"无模型"),("agent",TEAL,"分层智能体"))):
        x = X+(j-.5)*.34
        a.bar(x,[np.mean([q[mode+"_hv"] for q in rows]) for rows in groups(data)],
              color=color,width=.31,label=text)
        a.scatter(x,[np.mean([q[mode+"_count"]/240 for q in rows]) for rows in groups(data)],
                  s=18,edgecolors=color,facecolors="white",zorder=4,lw=1.2,label="可行率" if not j else None)
    a.set_ylabel("归一化 HV 或可行率")
    a.set_ylim(0,.72)
    _width(a)
    _key(a,3)
    for rows,color in zip(groups(data)[1:],COLORS):
        # Step values at common checkpoints, no interpolation of evaluations.
        xs = sorted({t[0] for q in rows for t in q["trace"]})
        ys = [np.mean([max(t[1] for t in q["trace"] if t[0]<=x) for q in rows]) for x in xs]
        b.step(xs,ys,where="post",marker="o",ms=3,lw=1.2,color=color,label=rows[0]["name"][3:5]+" m")
    b.axvline(120,c=SOFT,lw=.85,ls="--")
    b.set(xlabel="累计评估数",ylabel="合并前沿 HV",xticks=[0,60,120,180,240],ylim=(-.02,.405))
    _key(b,4)
    for color,(name,r),label in zip(COLORS,data["negotiation"].items(),("窄轨","极限宽桥","沿海")):
        pts = [q["envelope"]["knee_summary"] for q in r["options"] if q["winner"]]
        x = np.asarray(pts)
        c.scatter(x[:,1]/10000,x[:,2],edgecolors=color,facecolors="none",s=26,label=label)
        y = r["options"][r["selected"]]["winner"]["axes"]
        c.scatter(y[1]/10000,y[2],color=color,marker="D",s=30)
    c.set(xlabel="膝点造价（万元）",ylabel="最大轮压（kN）",ylim=(10,20),xlim=(13,33))
    _key(c,3)
    native = [row["anchor"]["ansys"] for row in data["batches"]]
    d.axhspan(1.5,3,color="#F9E3CE")
    d.plot([q["frequencies_hz"][0] for q in native],"o-",c=TEAL,ms=4,label="一阶频率")
    d.plot([q["lambda_cr_1"]/4 for q in native],"s-",c=BLUE,ms=4,label="屈曲因子 / 4")
    d.set_yscale("log")
    d.set_ylim(.85,32)
    d.set_yticks([1,1.5,3,6,12,24],["1","1.5","3","6","12","24"])
    d.set_xticks(range(4),["28 m","38 m","46 m","协商 38 m"])
    d.set_ylabel("频率（Hz）或因子比")
    _key(d,2)
    return fig


def evolution(data,anchors):
    fig,(a,b,c,d) = _grid([
        ("独立会话的跨桥迁移","柱为 HV，圆点为首次可行评估序号除以 240。各桥只比较一次"),
        ("污染注入与效用更新","以相同初始规格作对照，连续两次劣化后归档错误策略"),
        ("有限搜索下的弦杆截面分区","每格 3 次搜索，每次 48 个方案。空缺表示预算内未找到可行解"),
        ("十九个原生锚点的一阶频率","纵线为留一经验区间。RMSE 为 0.198 Hz，覆盖率为 94.74%")])
    for j,(key,color,label) in enumerate((("cold",BLUE,"冷启动"),("evolved",TEAL,"记忆启动"))):
        x = np.arange(3)+.31*(j-.5)
        a.bar(x,[r[key+"_hv"] for r in data["transfer"]],.29,color=color,label=label)
        a.scatter(x,[r[key+"_first"]/240 for r in data["transfer"]],facecolors="white",
                  edgecolors=INK,s=16,zorder=4,label="首次可行占比" if not j else None)
    a.set_xticks(range(3),["28 m","38 m","46 m"])
    a.set_ylim(-.02,.40)
    a.set_ylabel("HV 或预算占比")
    _key(a,3)
    for key,color,label in (("poison",AMBER,"污染策略"),("verified",TEAL,"经验证策略")):
        b.plot(data["immunity"][key]["posterior"],"o-",color=color,ms=4,label=label)
    b.axhline(.25,color=SOFT,ls="--",lw=.8,label="归档阈值")
    b.set(xlabel="已反馈次数",ylabel="胜率后验均值",xticks=[0,1,2,3],ylim=(.1,.9))
    _key(b,3)
    legend = {"-":("空缺","#E3EAED"),"rhs":("RHS",BLUE),"mixed":("混合",TEAL),
              "i_section":("工字",AMBER),"box":("箱形",COLORS[3])}
    arr = np.array([list(legend).index(r["design"]["family"] if r["design"] else "-")
                    for r in data["phase"]]).reshape(9,3).T
    c.grid(False)
    c.pcolormesh(np.arange(10)-.5,np.arange(4)-.5,arr,cmap=ListedColormap([v[1] for v in legend.values()]),
                 edgecolors="white",lw=1,vmin=-.5,vmax=4.5)
    c.set_xticks(range(9),range(14,47,4))
    c.set_yticks(range(3),["0.18","0.26","0.34"])
    c.set(xlabel="桥面宽度（m）",ylabel="单侧悬臂比")
    c.legend(handles=[Patch(facecolor=h,label=t) for t,h in legend.values()],ncols=5,loc="lower left",
             bbox_to_anchor=(-.01,1.006),borderaxespad=0,fontsize=6.6,handlelength=1,columnspacing=1)
    final = data["gp"]["final"]
    x = np.array([r["ansys"][0] for r in anchors])
    y,lo,hi = [np.asarray(final[k])[:,0] for k in ("pred","lower","upper")]
    for sl,color,text in ((slice(0,15),BLUE,"原有锚点"),(slice(15,None),AMBER,"新增锚点")):
        d.errorbar(x[sl],y[sl],yerr=[(y-lo)[sl],(hi-y)[sl]],color=color,
                   fmt="o",ms=3.2,elinewidth=.75,capsize=1.5,label=text)
    bound = max(d.get_xlim()[1],d.get_ylim()[1])
    d.plot([0,bound],[0,bound],ls="--",lw=.8,c=SOFT,label="等值线")
    d.set(xlim=(0,bound),ylim=(0,bound),xlabel="ANSYS 一阶频率（Hz）",ylabel="留一预测（Hz）")
    _key(d,3)
    return fig


def render(root,data,anchors):
    from .run_p3_verify import FIGS
    sys.path.insert(0,str(Path.home()/".codex/skills/nature-figure/scripts"))
    try:
        from audit_panel_alignment import require_matplotlib_panel_alignment
    finally:
        sys.path.pop(0)
    folder = Path(tempfile.mkdtemp(dir=root,prefix="publication_"))
    with mpl.rc_context({**STYLE,"font.family":["Microsoft YaHei","sans-serif"],"font.size":7.4,
                        "svg.fonttype":"none","pdf.fonttype":42,"svg.hashsalt":"deep_span_p3"}):
        for name,fig in zip(FIGS,(comparison(data),evolution(data,anchors))):
            fig.canvas.draw()
            require_matplotlib_panel_alignment(fig,json_out=folder/(name+".alignment.json"))
            fig.savefig(folder/(name+".svg"),metadata={"Date":None})
            fig.savefig(folder/(name+".png"),dpi=300)
            fig.savefig(folder/(name+".pdf"))
            plt.close(fig)
    return folder


def report(data):
    from .run_p3_verify import FIGS
    s = data["sse"]
    lines = ["# 宽跨检查车的分层搜索、跨桥迁移与边界协商","",
      "本阶段用于方案筛查，工程放行标志为 engineering_release = false。冻结输入后核对业主条件、"
      "量纲与 272 条知识记录，按业主、企业、国家、经验四级裁决。上级偏好不能削弱安全底线。",
      f'共接受 {s["accepted"]} 项结构化决策。{s["streams"]} 份完整 SSE 回执中有 '
      f'{s["streams"]-s["accepted"]} 份未通过格式或内容核对。服务端合计报告 {s["tokens"]} 个词元。'
      "另有一次流中断，无完整回执，不计入词元统计。","",
      "## 等预算比较","",
      "每个算法每次评估 240 个互异规格。无语言模型组采用开放空间随机交叉与变异，分层组同时使用解析敏度、"
      "多假设预算分配和中途拓扑调整。两组共享参数域和物理约束。中性构型与中途诊断另计，"
      "预算衡量候选规格数。结果反映组合方法的差异，无法单独识别语言模型的因果效应。"
      "HV 采用 P2 的四目标和固定参考点。增量为后半程合并前沿相对第 120 次评估的变化。",
      "","|桥宽/m|种子|基线 HV|分层 HV|基线可行数|分层可行数|后半程增量|",
      "|---:|---:|---:|---:|---:|---:|---:|"]
    for r in data["rows"]:
        lines.append(f'|{r["name"][3:5]}|{r["seed"]}|{r["plain_hv"]:.6f}|{r["agent_hv"]:.6f}|'
                     f'{r["plain_count"]}|{r["agent_count"]}|{r["gain"]:.6f}|')
    lines += ["",f'24 至 44 m 的八个配对平均 HV 差为 {data["paired"]["mean"]:+.6f}，'
              f'双侧精确符号翻转检验 p = {data["paired"]["p"]:.6f}，'
              f'按桥聚合后 p = {data["clustered"]["p"]:.3f}。差异未达到 0.05 显著水平，'
              "分层组的可行率较低。16.41 m 膝点采用双轨与矩形管弦杆，桁高 2100 mm，"
              "与母型的 1600 mm 桁高有别。","",
              "![等预算比较与协商]("+FIGS[0]+".png)","","## 磁盘记忆与未见桥","",
              "冷启动与记忆启动均无历史对话，使用相同的 P2 十五锚点先验。记忆组额外读取仅源自 "
              "16.41 与 24 m 的两条正向策略和两条失败记录。训练增益针对首个假设的前沿计算。"
              "每座未见桥只做一次配对，不能据此推断迁移的普遍收益。","",
              "|桥宽/m|冷启动 HV|记忆 HV|首次可行评估序号（冷/记忆）|可行数（冷/记忆）|",
              "|---:|---:|---:|---:|---:|"]
    for r in data["transfer"]:
        lines.append(f'|{r["name"][-2:]}|{r["cold_hv"]:.6f}|{r["evolved_hv"]:.6f}|'
                     f'{r["cold_first"]}/{r["evolved_first"]}|{r["cold_count"]}/{r["evolved_count"]}|')
    lines += ["","污染实验在独立沙箱内注入错误操作。两次劣化后后验均值降至 0.25，自动归档。"
              "正向操作三次改善后升至 0.80。相图在各点采用三个种子，各搜索 48 次。"
              "27 个点中 22 个找到解，未找到解不构成物理不可行证明。","",
              "![跨桥迁移与相图]("+FIGS[1]+".png)","","## 边界协商","",
              "原边界三次探测各 48 个候选，均未找到可行解。下列方案只供业主审批，未变更原合同。"
              "每个条件组合单独搜索，各项最小值可能来自不同方案，表中四项均对应同一膝点。","",
              "|案例|轮次|建议变更|质量/kg|造价/元|轮压/kN|HV|","|---|---:|---|---:|---:|---:|---:|"]
    labels = ("轨距增至 6.8 m，质量上限增至 12.4 t","轨距增至 19.5 m，允许拓扑升级",
              "解除矩形管限制，造价上限提高至 22.5 万元")
    for (n,r),text in zip(data["negotiation"].items(),labels):
        e = r["options"][r["selected"]]["envelope"]
        mass,cost,wheel,_ = e["knee_summary"]
        lines.append(f'|{n}|{r["rounds"]}|{text}|{mass:.1f}|{cost:.0f}|{wheel:.3f}|{e["best_hv"]:.6f}|')
    lines += ["","## 原生求解与跨模型误差","",
              "|案例|Python 与 ANSYS 一阶频率/Hz|原生轮压/kN|首阶屈曲因子|最大力残差/N|最大力矩残差/N·mm|",
              "|---|---:|---:|---:|---:|---:|"]
    for r in data["batches"]:
        a = r["anchor"]
        h = a["ansys"]
        lines.append(f'|{r["name"]}|{a["python"]["frequencies_hz"][0]:.5f} / {h["frequencies_hz"][0]:.5f}|'
                     f'{h["wheel_n"]/1000:.3f}|{h["lambda_cr_1"]:.3f}|{r["max_force_n"]:.3g}|'
                     f'{r["max_moment_nmm"]:.3g}|')
    lines += ["","四次 ANSYS 18.0 求解均无错误与警告。未见 38 m 膝点触发代理复核，"
              "原生第二阶为 1.357 Hz，第三阶为 2.358 Hz，第三阶最大参与率 6.61%，低于主导模态阈值 10%。"
              "该判据不能排除局部共振。","",
              "|响应|15 点留一 RMSE|19 点留一 RMSE|19 点覆盖率|原 15 点模型对新增 4 点的 RMSE|外推覆盖率|",
              "|---|---:|---:|---:|---:|---:|"]
    g = data["gp"]
    for i,k in enumerate(("一阶/Hz","二阶/Hz","臂端/mm","跨中/mm","轮压/N")):
        lines.append(f'|{k}|{g["initial"]["rmse"][i]:.6f}|{g["final"]["rmse"][i]:.6f}|'
                     f'{100*g["final"]["picp95"][i]:.2f}%|{g["holdout_rmse"][i]:.6f}|'
                     f'{100*g["holdout_picp"][i]:.1f}%|')
    lines += ["","频率留一误差有所增加。经验区间采用学生化留一残差并在小样本时截于最大值，"
              "覆盖率仅代表本批样本。","",
              f'38 m STEP 读回 {data["step"]["solids"]} 个实体，交叠体积 {data["step"]["common_mm3"]:.1f} mm³，'
              f'最小净距 {data["step"]["min_clearance_mm"]:.1f} mm。WLB 已核验 {data["archived"]} 个文件，待归档数为零。']
    return "\n".join(lines)+"\n"


def publish(root,data,anchors):
    from .run_p3_verify import FIGS, REPORT
    folder = render(root,data,anchors)
    for name in FIGS:
        for ext in ("png","svg"):
            f = folder/(name+"."+ext)
            put(DOCS/f.name,f.read_bytes())
    put(REPORT,report(data).encode("utf8"))

