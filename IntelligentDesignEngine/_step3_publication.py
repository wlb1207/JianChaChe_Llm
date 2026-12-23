"""Publication from immutable outcomes. Matplotlib is imported only when rendering."""
from __future__ import annotations

import io
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

from .step3_stats import SIX, LEVELS
from .live_llm_provider import ROOT, IntegrityError

QA = ROOT/"quality"
NAMES = ("B0", "B1", "B2", "B3")
FIG1 = "fig_wave5_step3_online_baselines"
FIG2 = "fig_wave5_step3_self_evolution"
TEXT = "#142F3C"
MUTED = "#465F70"
PALE = "#DBE4E9"
COLD = "#416B95"
WARM = "#B4522A"
DEEP = "#066A65"
METRICS = dict(schema="完整提案", geometry="可建模", direct1="原案 @1", direct3="原案 @3",
               system1="系统 @1", system3="系统 @3")
FONT = "Microsoft YaHei"


def pct(value, precision=1):
    return f"{value*100:.{precision}f}%"


def _n(rate):
    return f"{rate['k']}/{rate['n']}" if rate else "—"


def _stats(d):
    return d["statistics"]["arms"]


def _physical(d):
    return [(name, d["ansys_batches"][d["representatives"][name]["skeleton_sha256"]])
            for name in d["protocol"]["order"]]


def _frame(fig, x, y, label, title):
    ax = fig.add_axes([.055 + x*.486, .565 - y*.485, .409, .34])
    ax.set(xlim=(0, 100), ylim=(0, 100), xticks=[], yticks=[])
    ax.patch.set_visible(False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    _text(ax, -3, 113, label, size=10, bold=True)
    _text(ax, 5, 113, title, size=8.7, bold=True)
    return ax


def _text(ax, x, y, label, *, align="left", size=7, color=TEXT, bold=False):
    return ax.text(x, y, label, ha=align, va="center", fontsize=size,
                   fontweight="bold" if bold else "normal", color=color,
                   clip_on=False, zorder=5)


def _line(ax, x1, x2, y, color=PALE, width=.55):
    ax.plot([x1, x2], [y, y], color=color, lw=width, solid_capstyle="butt", zorder=0)


def _matrix(ax, col_labels, labels, data, *, first, fmt, top=84, bottom=9, shaded=True):
    from matplotlib.patches import Rectangle
    n = len(labels)
    width = (103-first)/(len(col_labels)-.5)
    gap = (top-bottom)/n
    xs = [first+i*width for i in range(len(col_labels))]
    for x, name in zip(xs, col_labels, strict=True):
        _text(ax, x, top+7, name, align="center", bold=True)
    _line(ax, -2, 103, top)
    for j, (label, rows) in enumerate(zip(labels, data, strict=True)):
        y = top-(j+.5)*gap
        _text(ax, -1.5, y, label, size=6.8)
        for x, r in zip(xs, rows, strict=True):
            ink = TEXT
            if shaded and r is not None:
                p = r["p"]
                shade = ("#EEF3F6" if p == 0 else "#D0E9E6" if p < .34 else
                         "#9ED3CE" if p < .56 else "#468C8A" if p < .8 else DEEP)
                if p >= .56:
                    ink = "white"
                ax.add_patch(Rectangle((x-width*.48, y-gap*.46), width*.96, gap*.92,
                                       facecolor=shade, edgecolor="none", zorder=1))
            _text(ax, x, y, fmt(r) if r else "—", size=6.8, align="center", color=ink)
        if not shaded:
            _line(ax, -2, 103, y-gap*.5)
    _line(ax, -2, 103, bottom)


def _intervals(ax, data):
    for x, marker, color, name in [(4, "o", COLD, "首轮"), (30, "D", DEEP, "三轮内")]:
        ax.plot(x, 94, marker=marker, ms=4, color=color)
        _text(ax, x+4, 94, name, size=6.8)
    _text(ax, 102, 94, "Wilson 95% CI", align="right", size=6.6, color=MUTED)
    for tick in (0, 25, 50, 75, 100):
        pos = 15 + tick*.67
        ax.plot([pos, pos], [12, 85], lw=.48, color=PALE, zorder=0)
        _text(ax, pos, 5, str(tick), align="center", size=6.6, color=MUTED)
    _text(ax, 97, 5, "%", align="center", color=MUTED)
    for j, arm in enumerate(NAMES):
        y = 76-j*18
        _text(ax, -1.5, y, arm, bold=True)
        for delta, metric, marker, color in ((3.5, "system1", "o", COLD), (-3.5, "system3", "D", DEEP)):
            r = data[arm]["rates"][metric]
            lo, hi = r["ci95"]
            x = 15+67*r["p"]
            ax.errorbar(x, y+delta, xerr=[[67*(r["p"]-lo)], [67*(hi-r["p"])]],
                        marker=marker, color=color, ms=3.6, lw=.95, capsize=1.7, capthick=.85)
            _text(ax, 103, y+delta, _n(r), size=6.1, color=color, align="right")


def _baseline(fig, d):
    data = _stats(d)
    a = _frame(fig, 0, 0, "a", "各难度等级的任务完成率（三轮内）")
    _matrix(a, LEVELS, NAMES,
            [[data[arm]["by_level"][level]["graded3"] for level in LEVELS] for arm in NAMES],
            first=23, fmt=_n)
    _text(a, -2, -3, "每级 2 题 × 3 次。L3 按有依据的协商计分。", color=MUTED, size=6.4)
    b = _frame(fig, 1, 0, "b", "可设计任务的系统通过率")
    _intervals(b, data)
    _text(b, -2, -3, "每组 6 题 × 3 次，区间按 18 次观察计算。", color=MUTED, size=6.4)
    c = _frame(fig, 0, 1, "c", "从完整提案到结构校核")
    _matrix(c, NAMES, list(METRICS.values()),
            [[data[arm]["rates"][key] for arm in NAMES] for key in SIX], first=34,
            fmt=lambda r: pct(r["p"], 0))
    b3 = data["B3"]["rates"]
    _text(c, -2, -2, "B0 原案来自规则，B1–B3 原案由模型提交。", size=6.4, color=MUTED)
    _text(c, -2, -11, f"B3 三轮内通过 {b3['system3']['k']} 次，模型原案占 {b3['direct3']['k']} 次。",
          size=6.4, color=MUTED)
    a4 = _frame(fig, 1, 1, "d", "需求解析、分流与冲突协商")
    keys = ("exact_parse", "raw_routing", "routing", "probe", "iis", "negotiated")
    fields = [data[arm]["fields"] for arm in NAMES]
    rows = [[data[arm]["rates"][key] if arm != "B0" or key in ("routing", "probe") else None
             for arm in NAMES] for key in keys]
    _matrix(a4, NAMES, ["逐字段正确", "整题全对", "模型分流", "系统分流", "诊断探针",
                        "不可约冲突集", "协商通过"],
            [fields, *rows], first=35, fmt=_n, shaded=False)
    rates = "　".join(f"{arm} {pct(r['p'])}" for arm, r in zip(NAMES, fields, strict=True) if r)
    _text(a4, -2, 0, f"逐字段正确率　{rates}", size=6.4, color=MUTED)
    _text(a4, -2, -8, "分流与解析含两个探针。横线表示未配置该能力。", size=6.4, color=MUTED)
    _text(a4, -2, -16, "协商须同时满足冲突集、缺口、备选与审批条件。", size=6.4, color=MUTED)


def _trajectory(ax, d, key, low, high, ticks, *, scale=1., legend=False):
    """Plot the mean and observed extrema of the three repeats on a bounded scale."""
    from statistics import mean

    def project(value):
        if not low <= value <= high:
            raise IntegrityError(f"{key} outside its protocol bounds")
        return 12 + 69 * (value - low) / (high - low)

    data = _stats(d)
    order = d["protocol"]["order"]
    for tick in ticks:
        y = project(tick)
        _line(ax, 9, 103, y)
        _text(ax, 6, y, f"{tick:g}", color=MUTED, size=6.4, align="right")
    for pos, arm, name, color, marker, offset in (
            (15, "B3", "冷启动", COLD, "o", -1.5), (53, "Warm", "热启动", WARM, "D", 1.5)):
        style = "-" if arm == "B3" else (0, (3.5, 2.2))
        if legend:
            ax.plot([pos-4, pos+4], [95]*2, color=color, lw=.9, linestyle=style)
            ax.plot(pos, 95, color=color, marker=marker, ms=3.5)
            _text(ax, pos+7, 95, name, size=6.7)
        xs, ys = [], []
        for i, case in enumerate(order):
            record = data[arm]["by_task"][case][key]
            samples = record["by_repeat"]
            if len(samples) != 3 or mean(samples) != record["mean"]:
                raise IntegrityError(f"inconsistent repeats for {arm} {case} {key}")
            x = 15 + 16*i + offset
            xs.append(x)
            ys.append(project(record["mean"] * scale))
            y_min, y_max = project(min(samples) * scale), project(max(samples) * scale)
            # A constant observation has no vertical extent. Do not draw a spurious cap.
            if y_min != y_max:
                ax.vlines(x, y_min, y_max, colors=color, lw=.85, zorder=1,
                          gid=f"range-{key}-{arm}-{case}")
                ax.hlines([y_min, y_max], x-1.1, x+1.1, colors=color, lw=.85, zorder=2.5,
                          gid=f"caps-{key}-{arm}-{case}")
        ax.plot(xs, ys, color=color, lw=1., linestyle=style, zorder=2,
                gid=f"means-{key}-{arm}")
        ax.plot(xs, ys, color=color, marker=marker, ms=3.8, linestyle="none",
                mec="white", mew=.65, zorder=3)
    for j, case in enumerate(order):
        _text(ax, 15+16*j, 3, case, size=6.3, align="center")


def _evolution(fig, d):
    a = _frame(fig, 0, 0, "a", "模型首轮通过率（%）")
    _trajectory(a, d, "direct1", 0, 100, [0, 25, 50, 75, 100], scale=100, legend=True)
    b = _frame(fig, 1, 0, "b", "结构设计轮次")
    _trajectory(b, d, "rounds", 1, 3, [1, 2, 3])
    c = _frame(fig, 0, 1, "c", "在线设计调用次数")
    _trajectory(c, d, "design_calls", 1, 2, [1, 1.5, 2])
    _text(c, -2, -7, "a–c 点线为三次重复的均值，竖线为实测范围 [min, max]。", size=6.4, color=MUTED)
    _text(c, -2, -16, "在线调用不含共享解析、人工锁定复解和数值搜索。", size=6.4, color=MUTED)
    d4 = _frame(fig, 1, 1, "d", "ANSYS 18.0 代表方案核验")
    xs = [2, 40, 69, 98]
    for j, title in enumerate(["任务", "一阶 / Hz", "位移 / mm", "最小裕度"]):
        _text(d4, xs[j], 93, title, align="right" if j else "left", bold=True, size=6.8)
    _line(d4, -2, 104, 85, color=COLD, width=.9)
    for i, (name, record) in enumerate(_physical(d)):
        y = 78-i*12.6
        r = record["receipt"]
        for j, value in enumerate((name, f"{r['f1_hz']:.3f}", f"{r['max_usum_mm']:.2f}",
                                   pct(min(record["margins"].values()), 2))):
            _text(d4, xs[j], y, value, align="right" if j else "left", size=6.8,
                  color=TEXT if j < 3 else DEEP if record["passed"] else WARM)
        _line(d4, -2, 104, y-6.3)
    _text(d4, -2, -7, "位移取 11 个静力工况的最大合位移。", size=6.4, color=MUTED)
    _text(d4, -2, -16, "最小裕度取整车审查各归一化裕度的最小值。", size=6.4, color=MUTED)



def _check_text(fig):
    """All labels, including the table cells, have measurable nonoverlapping extents."""
    from matplotlib.text import Text
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    seen = []
    for text in fig.findobj(Text):
        if not text.get_visible() or not text.get_text().strip():
            continue
        bbox = text.get_window_extent(renderer)
        if (text.get_fontsize() < 5 or bbox.x0 < 0 or bbox.x1 > fig.bbox.x1
                or bbox.y0 < 0 or bbox.y1 > fig.bbox.y1):
            raise IntegrityError("figure clipping: "+text.get_text())
        for other, prior in seen:
            if bbox.overlaps(prior):
                raise IntegrityError("figure label collision: "+other+" / "+text.get_text())
        seen.append((text.get_text(), bbox))
    return len(seen)


def figures(d, *, qa=False):
    import matplotlib as mpl
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from PIL import Image
    assets = {}
    if qa:
        QA.mkdir(exist_ok=True, parents=True)
        skill = Path.home()/".codex"/"skills"/"nature-figure"/"scripts"
        sys.path.insert(0, str(skill))
        try:
            from audit_panel_alignment import require_matplotlib_panel_alignment
        finally:
            sys.path.pop(0)
    with mpl.rc_context({"font.family": "sans-serif", "font.sans-serif": [FONT, "DejaVu Sans"],
                         "font.size": 7., "svg.fonttype": "none", "pdf.fonttype": 42,
                         "svg.hashsalt": "Step3-20261223", "axes.unicode_minus": False,
                         "axes.linewidth": .8, "legend.frameon": False, "text.usetex": False}):
        for draw, stem, title in ((_baseline, FIG1, "在线设计基线的逐级完成率与模型贡献"),
                                  (_evolution, FIG2, "跨任务记忆与六个代表方案的物理复核")):
            fig = Figure(figsize=(7.4, 6.6), dpi=300, facecolor="white")
            FigureCanvasAgg(fig)
            draw(fig, d)
            tokens = _check_text(fig)
            if qa:
                require_matplotlib_panel_alignment(fig, json_out=QA/(stem+".alignment.json"),
                                                   overlay_svg=QA/(stem+".alignment.svg"),
                                                   panel_ids=list("abcd"), row_groups=[["a","b"], ["c","d"]],
                                                   column_groups=[["a","c"], ["b","d"]],
                                                   tolerance_pt=1.5, gutter_tolerance_pt=1.5, strict=True)
                fig.savefig(QA/(stem+".pdf"), format="pdf", metadata={"Title": title, "CreationDate": None})
            svg, png = io.BytesIO(), io.BytesIO()
            fig.savefig(svg, format="svg", metadata={"Title": title, "Date": None})
            fig.savefig(png, format="png", dpi=300, metadata={"Title": title})
            count = len(ElementTree.fromstring(svg.getvalue()).findall(".//{*}text"))
            if count < tokens:
                raise IntegrityError("rasterized SVG text")
            with Image.open(io.BytesIO(png.getvalue())) as img:
                if img.size != (2220, 1980) or not all(abs(x-300) < .01 for x in img.info["dpi"]):
                    raise IntegrityError("physical dimensions mismatch")
            assets[stem+".svg"] = svg.getvalue()
            assets[stem+".png"] = png.getvalue()
            fig.clear()
    return assets


def _num(p):
    return f"{p:.6g}"


def _test(pair):
    return f"{_num(pair['fisher'])} / {_num(pair['mcnemar'])}"


def _ci(r):
    return f"{_n(r)}（{pct(r['p'])}，{pct(r['ci95'][0])}–{pct(r['ci95'][1])}）"


def _pm(s, scale=1., unit=""):
    return f"{s['mean']*scale:.2f} ± {s['sd']*scale:.2f}{unit}"


def _table(lines, header, rows):
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|"*len(header))
    for row in rows:
        if len(row) != len(header):
            raise ValueError("uneven table")
        lines.append("| " + " | ".join(str(col) for col in row) + " |")
    lines.append("")


def _failure_counts(d, arm):
    rows = [r for r in d["observations"] if r["arm"] == arm and r["system3"] is not None]
    return Counter(p.get("failure", "ok") for row in rows for p in row["direct"])


def _bias_examples(d, arm):
    fields = _stats(d)[arm]["field_detail"]
    summary = sorted(((n["n"]-n["k"], k) for k, n in fields.items() if n["n"] > n["k"]), reverse=True)
    return "、".join(f"\x60{k}\x60（{n} 次）" for n, k in summary)



def _parse_diagnostic(d, rows):
    name = "obstacle_height_mm"
    zero = Counter()
    for r in rows:
        task = d["tasks"][r["case"]]
        if r["observed"] and task["fields"][name] is None and r["observed"][name] == 0:
            if task["geometry"] and task["geometry"][name] == 0:
                zero[r["case"]] += 1
    clarify = sum(x["raw_route"] == "CLARIFICATION_REQUIRED" for x in rows if x["system3"] is not None)
    examples = "、".join(f"{k}（{v} 次）" for k, v in sorted(zero.items()))
    details = (f"原文未说明该高度时，模型有 {sum(zero.values())} 处填入了 0，涉及 {examples}。"
               "对应断面附件也给出了零高度，因而这些偏差影响原文抽取的准确率，"
               "却没有改变本次设计采用的断面边界。") if zero else ""
    return (f"B3 逐字段差错涉及 {_bias_examples(d,'B3') or '无'}。" + details +
            f"在 18 次可设计任务中，模型直接建议澄清 {clarify} 次。"
            "编译器利用附件完整性和原文中的额定载荷作出后续分流。")


def report(d):
    a = _stats(d)
    rates = {k: v["rates"] for k, v in a.items()}
    r3 = rates["B3"]
    p = d["statistics"]["paired"]
    t = d["telemetry"]
    rows = d["observations"]
    b3 = [x for x in rows if x["arm"] == "B3" and x["system3"] is not None]
    warm = [x for x in rows if x["arm"] == "Warm"]
    verified = _physical(d)
    b1 = _failure_counts(d, "B1")
    actors = Counter(x["final"]["actor"] for x in b3 if x["system3"])
    lines = [
        "# BridgeCar-Bench 在线对照、跨任务记忆与整车复核",
        "",
        "## 实验范围与结果摘要",
        "",
        "- 基线版本为 \x607cef70c\x60，研究数据标记为 \x60engineering_release: false\x60。",
        "- 研究对象为单层不伸缩桥梁检查车。题库包含 8 道计分题与 2 个诊断探针。"
        "每种方法重复 3 次，主对照中的 B3 采用空记忆。探针不计入结构通过率。",
        "",
        f"在 6 道可设计题的 18 次试验中，B3 的模型原案通过 {_n(r3['direct3'])}，"
        f"完整系统通过 {_n(r3['system3'])}。其中 {actors['DeterministicFallbackTuner']} 次通过"
        f"来自有限数值搜索，{actors['LocalSeed']} 次来自本地初始方案。"
        f"对每题选取一个冷启动终案复算，{sum(batch['passed'] for _,batch in verified)} 个方案"
        "同时通过了 ANSYS 二进制结果检查和整车复核。结构试验的统计单位为题目与重复序号组成的观测对，"
        "物理复核的单位为独立骨架。两者的分母不同。",
        "",
        f"在线服务返回的模型名为 \x60{d['model']}\x60。一次冒烟请求确认端点接受温度 0.2 和流式传输。"
        f"共记录 {t['completed']} 个完整响应，含冒烟与锁定复解。"
        f"另有 {t['retries']} 次可重试的传输失败，合计 {t['attempts']} 次 HTTP 尝试。"
        f"其中 {t['with_usage']} 个完整响应附带用量记录，合计 "
        f"{t['token_totals'].get('total_tokens', 0):,} 个词元。"
        f"以一个完整响应为单位，耗时为 {t['mean_ms']/1000:.3f} ± {t['sd_ms']/1000:.3f} s，"
        f"中位数 {t['p50_ms']/1000:.3f} s，第 95 百分位数 {t['p95_ms']/1000:.3f} s。"
        "计时包含对应的等待与重试，分位数采用最近秩法。不同请求可以并行，耗时之和不等于实验历时。"
        f"端点未提供可核验的采样种子。按原始响应文本计算共 {t['unique_responses']} 个不同指纹，"
        f"其中 {t['varying_requests']} 种请求载荷对应多个不同响应。"
        "各次重复使用独立请求编号，不能据此认定服务端采样过程相互独立。",
        "",
        "## 4.4 需求解析与约束协商",
        "",
        "### 4.4.1 试验条件",
        "",
        "B0 采用固定母型、32° 倾角、Q355B 目录和两档弦杆及轮组配置。"
        "额定载荷不超过 16 kN 且两侧最大臂长不超过 7 m 时使用四轮配置，其余域内任务采用六轮配置。"
        "两道常规箱梁题均用统一判据检查。B0 不输出自然语言意图字段或协商方案。"
        "三次重复使用相同的确定性规则，未增加独立的工程样本。",
        "",
        "B1 在一次请求中接收任务原文与桥梁断面摘要，同时提交分流结果、结构化字段和可设计时的完整方案。"
        "不提供规范裁决、冲突证据或修复提示。B2 与 B3 分别调用在线模型解析题意，"
        "再由同一 Step 2A 编译器提取数值、校核边界并裁决规范。"
        "裁决所依据的知识库有 272 条记录，单次判定只引用适用的控制项。"
        "各组的结构提案部分使用同一封闭模式，响应在本地按 Draft 2020-12 校验。答案标签不进入提示。",
        "",
        "### 4.4.2 结构化字段与分流",
        "",
        "评分标签依据任务原文单独转录。20 个字段包括 5 个意图字段和 15 个量值字段。"
        "仅在断面附件中出现的数值不计作原文已给出，缺项须为空。额载质量按 9.80665 m/s² 换算，"
        "偏好轴按无序集合匹配，重复项会扣分。完整响应未通过模式校验时，该题的 20 个字段均计为未通过。"
        "逐字段与整题正确率分别反映局部偏差与整份结构化记录的可用性。",
        "",
    ]
    _table(lines, ["组别", "逐字段", "整题全对", "模型分流", "系统分流", "澄清与拒识", "检出冲突", "冲突集", "协商通过"],
           [[k, _n(a[k]["fields"]), *[(_n(rates[k][key]) if k != "B0" or key in ("routing", "probe") else "—")
              for key in ("exact_parse", "raw_routing", "routing", "probe", "detected", "iis", "negotiated")]]
            for k in NAMES])
    lines.extend([
        f"B3 模型直接提出的分流与题库一致 {_n(r3['raw_routing'])}，编译后为 {_n(r3['routing'])}。"
        "系统分流包括确定性的缺项检查、构型域识别和锁定域搜索。"
        + _parse_diagnostic(d, [x for x in rows if x["arm"] == "B3"]),
        "",
        "缺项探针要求系统询问轨距、踏板至梁底净高和额定载荷。域外探针要求系统识别必须折叠伸缩的构型。"
        "B0 对两个探针均发出澄清请求，因而只完成前一项。同一探针重复三次只能检验重复性。",
        "",
    ])
    _table(lines, ["探针", *NAMES], [[label, *[
        f"{sum(x['probe'] for x in rows if x['case'] == task and x['arm'] == k)}/3" for k in NAMES]]
        for task, label in (("PROBE_INCOMPLETE_MISSING_BOUNDARY", "缺项澄清"),
                            ("PROBE_TIER3_OOD_TELESCOPIC", "域外拒识"))])
    lines.extend([
        "",
        "### 4.4.3 矛盾定位与待批备选",
        "",
        "冲突限于 Step 2A 的有限目录与允许变更集合。对每个冲突集逐项核对原集合无通过项、"
        "移除任一项后出现通过项的删除见证。协商通过还要求模型准确报告一个见证缺口，"
        "误差不超过 0.005 个相应单位，并匹配一项实际筛选过的材料、轨距、轮数、弦杆组合及变更项。"
        "变更须保留工程师审批，未写回原契约。",
        "",
    ])
    axis = dict(mass="自重", material_lock="现货材料锁", wheel="轮压", wheel_count="轮数",
                factored_moment="分工况抗倾覆力矩", rail_gauge="轨距", kq="抗倾覆系数")
    _table(lines, ["题目", "不可约冲突集", "按左列顺序分别移除一项后的可行候选数"],
           [[name, "、".join(axis[k] for k in core["keys"]),
             "、".join(str(core["feasible_count_if_removed"][k]) for k in core["keys"])]
            for name in ("L3_01", "L3_02") for core in d["tasks"][name]["conflicts"]])
    for name in ("L3_01", "L3_02"):
        case = d["tasks"][name]
        gaps = "、".join(f"{g['label']}缺口为 {g['gap']:.3f}" + (f" {g['unit']}" if g['unit'] != '1' else "")
                        for g in case["gaps"] if "gap" in g)
        decisions = [x for x in rows if x["case"] == name and x["arm"] == "B3" and x["negotiated"]]
        picks = Counter((q["material"], q["gauge_mm"], q["wheels"], tuple(q["chord_mm"]),
                         tuple(sorted(q["changed_keys"]))) for x in decisions for q in [x["compromise"]])
        choices = "、".join(f"{grade}，轨距 {gauge:g} mm，{wheels} 轮，弦杆 "
                           f"{' × '.join(map(str, chord))} mm，拟变更{'与'.join(axis[k] for k in changes)}（{n} 次）"
                           for (grade, gauge, wheels, chord, changes), n in sorted(picks.items()))
        lines.append(f"**{name}** 共识别 {len(case['conflicts'])} 个不可约冲突集。按原锁定条件下的见证方案，{gaps}。"
                     f"B3 通过核对的待批方案为 {choices}。")
        lines.append("")
    lines.extend([
        "## 5.4 结构方案生成与跨任务比较",
        "",
        "### 5.4.1 对照条件与裁决",
        "",
        "B2 与 B3 从各自编译契约的初筛参考点开始。B2 最多提交三次在线提案，仅接收整车标量与是否通过。"
        "B3 每轮读取 11 个荷载工况的三维快速筛查结果，包括分组应变能占比、应力与压杆稳定利用率、"
        "主振方向、控制项及红队缺口。上述诊断由快速空间杆系模型产生。独立的 ANSYS 实算见后文。"
        "原三角色闭环允许两次总师提案，仍未通过时将最后一轮用于有限邻域搜索。"
        "如第一邻域无解，同轮再从契约初筛点检查带门架支撑、双侧驱动和均载轮组的备选邻域。"
        "每次实际审查的候选都计入评估次数，原约束保持不变。"
        "有限搜索保证程序终止，任意外加硬锁下仍可能无解。",
        "",
        "计分前用 Step 2A 的确定性规则单独编译题面参考契约。除去提供方标识，将偏好轴按集合排序后，"
        "逐题比对断面、硬锁、规范来源及回执、七项目标权重与允许变更项。"
        "6 道可设计题中，B2、B3 各自三次在线解析形成的 36 份契约，均与对应参考契约一致。"
        "规则编译结果仅用于建立判据。完整提案经 `build_skeleton` 构造空间骨架，"
        "再由 `audit_whole_vehicle` 和 `RedTeamCritic` 对同一指标、规范来源和边界作出判定。"
        "模型无权给出校核结论。几何不合法、结构化输出无效或主动追问均保留在分母内。"
        "没有可构造骨架时，记录具体失败阶段。原案指 B0 的规则输出或 B1–B3 在数值修正前直接提交的方案。"
        "Pass@1 与 Pass@3 分别表示首轮和至多三轮内通过，每次重复均从独立请求开始，"
        "不跨重复择优。对单轮方法两个值相同。L3 以首次有依据的协商完成计分。",
        "",
        f"![在线基线与结构设计贡献]({FIG1}.svg)",
        "",
        "**图 5.4-1　在线对照结果。** a 为分级计分，b 为各方法在 18 次可设计任务上的系统通过率及 Wilson 95% 区间，"
        "c 区分直接提案和完整系统，d 列示解析、分流与协商。色块表示各单元的通过比例。",
        "",
    ])
    def progression(r):
        return _n(r["graded1"]) + " → " + _n(r["graded3"])
    lines.extend(["下表各等级与合计栏依次列示首轮及三轮内的完成次数。"
                  "后四列只计可设计题，L3 另按协商规则评价。", ""])
    _table(lines, ["方法", *LEVELS, "计分题合计", "原案 @1", "原案 @3", "系统 @1", "系统 @3"],
           [[k, *[progression(a[k]["by_level"][level]) for level in LEVELS],
             progression(rates[k]), *[_n(rates[k][key]) for key in ("direct1", "direct3", "system1", "system3")]]
            for k in NAMES])
    _table(lines, ["指标（次数、比例及 Wilson 95% 区间）", *NAMES],
           [[METRICS[key], *[_ci(rates[k][key]) for k in NAMES]] for key in SIX])
    _table(lines, ["三次重复的均值 ± 样本标准差 / %", *NAMES],
           [[METRICS[key], *[_pm(rates[k][key]["repeat_stats"], 100.) for k in NAMES]] for key in SIX])
    lines.extend([
        "完整提案指至少一次给出满足分流要求与输出模式的候选。可建模指至少一次完成几何构造。"
        "这两项均在数值修正前统计，因此由数值搜索补足的终案可能使系统通过数超过原案可建模数。"
        "后续通过率均保留该组全部 18 次试验作为分母。B0 的原案指传统规则直接产生的方案，"
        "未计入模型贡献。均值和标准差按每遍 6 道题的结果计算。",
        "",
        f"B1 在 18 次可设计任务中有 {b1['no_proposal']} 次未提交方案，另有 {b1['schema']} 次未通过封闭模式校验。"
        "单轮提示要求将原文抽取与附件信息分开，模型多次选择澄清。该组结果衡量完整协议下的任务完成能力，"
        "无法据此估计在强制给出候选条件下的力学合格率。"
        "B0 在 L1 任务中达到 6/6。高声屏障仍在母型几何域内，但固定目录方案的一阶频率落入避让带。"
        "T 梁和两道 L4 题超出传统模板范围。",
        "",
        "下表按实际提交的模型响应逐次归类。每次原案仅归入一个阶段。同一题多轮提案会增加该表分母。",
        "",
    ])
    _table(lines, ["组别", "无提案", "模式失败", "静态干涉", "其他几何失败", "红队拒绝", "原案通过"],
           [[k, *[counts[x] for x in ("no_proposal", "schema", "interference", "geometry", "critic", "ok")]]
            for k in ("B1", "B2", "B3", "Warm") for counts in [_failure_counts(d, k)]])
    lines.extend([
        "### 5.4.2 人工锁定与统计检验",
        "",
        "以冷启动终案为起点，对上、下弦施加相同的人工规格锁，再调用在线总师和原闭环。"
        "锁定复解是独立的快速审查试验，不重复计入主表。",
        "",
    ])
    locks = [x for x in b3 if x.get("lock")]
    _table(lines, ["题目", "B × H × t / mm", "首轮系统", "模型直接通过", "系统通过", "模型调用", "审查候选"],
           [[case, " × ".join(map(str, subset[0]["lock_specs"]["chord_mm"])),
             *[f"{sum(x[k] for x in subset)}/3" for k in ("lock1", "lock_direct3", "lock3")],
             sum(len(x["lock_calls"]) for x in subset), sum(x["lock"]["evaluations"] for x in subset)]
            for case in ("L4_01", "L4_02") for subset in [[x for x in locks if x["case"] == case]]])
    lock_actors = Counter(x["lock"]["final"]["actor"] for x in locks if x["lock3"])
    lines.extend([
        f"锁定后的通过方案中，{lock_actors['LLM']} 次为模型原案，{lock_actors['LocalSeed']} 次来自"
        f"施加硬锁后的本地初始方案，{lock_actors['DeterministicFallbackTuner']} 次使用数值搜索。"
        "L4_02 第一次重复的模型提案存在静态干涉，闭环保留施加硬锁后的初始方案并重新校核。"
        "该次计入系统首轮通过，不计入模型通过。",
        "",
        "六项二元指标均按题号与重复序号配对。下表每格依次为双侧 Fisher 精确概率与双侧 McNemar 精确概率。"
        "前者采用边际列联表，后者使用不一致对，配对比较以后者为主。完整分数、每个方向的不一致对及分级结果保存在数据文件中。",
        "",
    ])
    pairs = ("B3_vs_B0", "B3_vs_B1", "B3_vs_B2", "Warm_vs_B3")
    _table(lines, ["指标", "B3 与 B0", "B3 与 B1", "B3 与 B2", "热启动与冷启动"],
           [[METRICS[key], *[_test(p[pair][key]) for pair in pairs]] for key in SIX])
    _table(lines, ["认知指标", "B3 与 B0", "B3 与 B1", "B3 与 B2"],
           [[name, *[("—" if j == 0 and key not in ("probe", "routing") else _test(p[pair][key]))
                     for j, pair in enumerate(pairs[:3])]]
            for key, name in (("exact_parse", "整题全对"), ("routing", "系统分流"), ("probe", "探针"),
                              ("iis", "不可约冲突集"), ("negotiated", "协商通过"))])
    lines.extend([
        "重复测量共享题面和确定性筛查，18 个观测对只有 6 个独立任务来源。"
        "将同题三次中至少两次通过记为任务通过后，系统 Pass@3 的 McNemar 精确概率按上述四组比较顺序分别为 "
        + "、".join(_num(p[pair]["system3"]["task_majority"]["mcnemar"]) for pair in pairs) + "。"
        "另一项敏感性分析在任务内整体交换组别，穷举所有符号组合。上述检验均未校正多重比较，"
        "区间和概率仅作固定题库的探索性描述。B2 与 B3 的模型调用预算及数值搜索条件也不同，"
        "系统差异不能单独归因于诊断信息。",
        "",
    ])
    equal = d["statistics"]["sensitivity"]["b3_vs_b2_model_budget"]
    n_initial = sum(q["b2_cold_same_input"] for q in d["input_comparison"])
    lines.extend([
        f"为区分诊断信息和数值搜索的贡献，另按相同的模型调用上限截取原案。"
        f"B2 与 B3 的首轮输入中有 {n_initial}/18 对在移除诊断与空记忆后完全一致，"
        "核对范围包括模型设置、输出模式、契约、初始结构、硬锁及标量。"
        "下表排除本地初始方案与数值搜索。B3 同时获得三维诊断与红队建议，"
        "该比较只能考察两类信息合用时的表现。",
        "",
    ])
    _table(lines, ["模型提案上限", "B3 通过", "B2 通过", "仅 B3", "仅 B2", "Fisher / McNemar"],
           [[n, f"{q['left']}/{q['n']}", f"{q['right']}/{q['n']}", q["left_only"], q["right_only"], _test(q)]
            for n in ("1", "2") for q in [equal[n]]])
    raw = p["B3_vs_B2"]["direct3"]
    system = p["B3_vs_B2"]["system3"]
    lines.extend([
        f"按各自完整预算，B3 原案与 B2 原案仅前者通过的有 {raw['left_only']} 对，"
        f"仅后者通过的有 {raw['right_only']} 对，配对检验 p = {_num(raw['mcnemar'])}。"
        f"纳入数值搜索后，B3 相对 B2 的系统净增通过次数为 {system['left']-system['right']}，"
        f"其中 {actors['DeterministicFallbackTuner']} 次来自数值搜索。"
        "本次题库上系统完成率的提高主要依赖数值搜索。原案比较不足以确认模型独立设计能力提高。",
        "",
    ])
    _memory_section(lines, d, warm)
    _physical_section(lines, d)
    return "\n".join(lines).rstrip()+"\n"



def _memory_section(lines, d, warm):
    data = _stats(d)
    c, w = (data[k]["performance"] for k in ("B3", "Warm"))
    relative = d["statistics"]["relative_reduction"]
    def reduction(name):
        if name not in relative:
            return "—"
        return pct(relative[name]["aggregate"])
    lines.extend([
        "### 5.4.3 跨任务反思记忆",
        "",
        "每次重复分别建立空库，按 L1_01、L1_02、L2_01、L2_02、L4_01、L4_02 的固定顺序完成试验。"
        "冷启动在题间清空上下文。热启动仅从本次重复已完成且同时通过二进制核验和红队复核的终案中，"
        "提取控制项、截面相对初值的比值、支撑与驱动方式、轮组变化和无量纲裕度。"
        "模型不接收历史任务编号、整套尺寸或后续目标。历史组合与性能同时记录，不能据此识别某一项措施的独立效应。",
        "",
        f"热启动的 18 次试验中，{sum(x['ansys_accepted'] for x in warm)} 次通过独立物理复核。"
        f"各次重复形成的记忆数依次为 {'、'.join(str(len(d['reflective_memory'][str(i)])) for i in (1,2,3))}。"
        "每次先对 6 道题求均值或比例，再对 3 次重复报告均值 ± 样本标准差。"
        "结构设计耗时取在线响应时间之和，不含共享的认知解析、锁定复解、整车计算和归档。"
        "相对减少量等于冷、热两组均值之差除以冷启动均值，负值表示增加。",
        "",
    ])
    keys = [("direct1", "模型 Pass@1 / %", 100.), ("system1", "系统 Pass@1 / %", 100.),
            ("direct3", "模型 Pass@3 / %", 100.), ("system3", "系统 Pass@3 / %", 100.),
            ("rounds", "设计轮次 / 题", 1.), ("evaluations", "审查候选 / 题", 1.),
            ("design_calls", "模型调用 / 题", 1.), ("wire_attempts", "HTTP 尝试 / 题", 1.),
            ("design_latency_ms", "在线设计耗时 / s·题⁻¹", .001),
            ("total_calls", "含共享解析的调用 / 题", 1.),
            ("total_latency_ms", "含共享解析的耗时 / s·题⁻¹", .001)]
    _table(lines, ["指标", "冷启动", "热启动", "相对减少量"],
           [[label, _pm(c[key], scale), _pm(w[key], scale), reduction(key)] for key, label, scale in keys])
    x = d["statistics"]["paired"]["Warm_vs_B3"]
    clean = d["statistics"]["retry_free_pairs"]
    if clean["n"]:
        lines.extend([f"为考察传输重试对计时的影响，另对两组均未重试的 {clean['n']} 对观测比较。"
                      f"冷、热启动的平均在线设计耗时分别为 {clean['cold_ms']/1000:.2f} s 和 "
                      f"{clean['warm_ms']/1000:.2f} s，相对减少量为 {pct(clean['reduction'])}。"
                      "该敏感性比较不改变主表的全样本结果。", ""])
    lines.extend([
        "热启动的首轮通过集中在 L2_01，三次均由模型首次提案通过。"
        "L4_01 的表现方向相反，冷启动有一次首轮通过，热启动三次均需数值搜索。"
        f"两组各审查 {sum(r['evaluations'] for r in warm)} 个候选，在线设计调用"
        f"由 {d['per_phase']['B3_Cold']['completed']} 次减至 {d['per_phase']['B3_Warm']['completed']} 次，"
        f"总轮次由 {round(c['rounds']['mean']*len(warm))} 轮减至 {sum(r['rounds'] for r in warm)} 轮。"
        "调用次数减少未带来全样本响应时间的缩短，现有数据不足以证明跨任务记忆能稳定改善设计效率。",
        "",
        f"热启动与冷启动相比，首轮模型通过率相差 {(w['direct1']['mean']-c['direct1']['mean'])*100:+.2f} 个百分点。"
        f"配对后仅热启动通过 {x['direct1']['left_only']} 次，仅冷启动通过 {x['direct1']['right_only']} 次，"
        f"双侧 McNemar 精确概率为 {_num(x['direct1']['mcnemar'])}。"
        "调用次数按逻辑请求计，候选数按闭环实际进入力学审查的记录计。"
        "同一轮的多个数值候选分别计数，初始诊断与离线重放不重复计数。"
        "对模型未通过结构模式、硬锁或几何审查的轮次保留调用与轮次，避免只对获准建模的提案求均值。",
        "",
        f"![跨任务记忆的逐题表现与真实复核]({FIG2}.svg)",
        "",
        "**图 5.4-2　固定任务顺序下的表现及整车复核。** a–c 的点线表示每题三次重复的均值，横轴按任务顺序排列。"
        "竖线表示三次观测的范围 [min, max]，上下端分别对应最大值和最小值。三次结果相同时省略竖线。"
        "d 为冷启动代表终案的独立实算。第一题两组均为空库，"
        "相同输入下仍可能产生不同响应。题序、难度和端点负载未随机化，不能将耗时波动直接解释为学习效应。",
        "",
    ])
    _table(lines, ["题目", "首轮模型通过率 / %（冷／热）", "设计轮次（冷／热）", "审查候选（冷／热）", "在线调用（冷／热）"],
           [[name, *[" ／ ".join(_pm(data[arm]["by_task"][name][key], scale)
                                  for arm in ("B3", "Warm"))
                     for key, scale in (("direct1", 100.), ("rounds", 1.), ("evaluations", 1.),
                                        ("design_calls", 1.))]] for name in d["protocol"]["order"]])
    later = d["statistics"]["sensitivity"]["warm_vs_cold_positions_2_to_6"]["direct1"]
    same = sum(q["cold_warm_same_input"] for q in d["input_comparison"])
    lines.append(f"逐对比对首轮请求，去除记忆后，冷、热两组有 {same}/18 对完全相同。"
                 f"剔除每次重复的首道空库对照后，热启动首轮模型通过 {later['left']}/{later['n']}，"
                 f"冷启动通过 {later['right']}/{later['n']}，双侧 McNemar 精确概率为 "
                 f"{_num(later['mcnemar'])}。该比较用于考察具备历史可供检索的任务。")
    lines.append("")


def _physical_section(lines, d):
    verified = _physical(d)
    count = sum(len(v["archive"]["files"]) for v in d["ansys_batches"].values())
    pending = sum(v["archive"].get("pending", 0) for v in d["ansys_batches"].values())
    names = dict(kq="抗倾覆", frequency="避频", adhesion="黏着", wheel="轮压", joint="连接",
                 tip="悬臂挠度", stress="应力", buckling="压杆稳定", midspan="跨中挠度",
                 bogie_uplift="轮组离轨", tip_load_point="加载点挠度")
    lines.extend([
        "### 5.4.4 六个代表方案的独立物理复核",
        "",
        "按重复编号依次检查冷启动终案，保留所有已复核记录，取首个同时通过快速审查和独立复核的方案。"
        "本次六题均取第一次重复的终案，六案均经数值搜索选定。"
        "L1_01 与 L4_01 的完整骨架指纹均与 Step 2B 封存方案不同，"
        "两者均另行求解。每个批次均使用 ANSYS 18.0 的 BEAM188、SHELL181 和 MASS21 单元，"
        "按原载荷定义执行 11 个线性静力工况，另以独立 LC2 预载提取 6 阶预应力模态。"
        "逐单元比对 ETABLE 导出的 SENE 与二进制 ENG，复核材料、截面强轴、单元拓扑、"
        "偏置约束、支座反力、预载位移与模态频率。对旧版多材料记录按每条 159 个字的实际表长读取，"
        "分别核对弹性模量、泊松比和密度。该读回修正未改变原始输入或求解结果。",
        "",
        "下表残差取 11 个静力工况中三个分量绝对值的最大值。验收条件为错误数与警告数均为零，"
        "力、力矩残差分别小于 0.01 N 与 2 N·mm，最大合位移小于 500 mm。"
        "归一化裕度采用整车审查的各项定义，例如抗倾覆为实算系数除以限值再减 1，"
        "轮压为 1 减实算值与上限的比值。对避让带以上的首阶频率，裕度为频率与上界之比减 1。",
        "",
    ])
    _table(lines, ["题目", "错误/警告", "力 / N", "力矩 / N·mm", "合位移 / mm", "一阶 / Hz",
                   "控制项", "最小裕度", "复核"],
           [[case, f"{r['error_count']}/{r['warning_count']}", f"{r['max_force_residual_n']:.6g}",
             f"{r['max_moment_residual_nmm']:.6g}", f"{r['max_usum_mm']:.3f}", f"{r['f1_hz']:.4f}",
             names.get(v["critical"], v["critical"]), pct(min(v["margins"].values()), 2),
             "通过" if v["passed"] else "未通过"] for case, v in verified for r in [v["receipt"]]])
    _table(lines, ["题目", "质量 / kg", "Kq", "最大轮压 / kN", "应力利用率", "稳定利用率",
                   "前六阶频率 / Hz"],
           [[case, f"{v['mass_kg']:.1f}", f"{v['kq']:.3f}", f"{v['wheel_kn']:.2f}",
             f"{v['stress_utilization']:.3f}", f"{v['buckling_utilization']:.3f}",
             "、".join(f"{f:.3f}" for f in v["modal"]["frequencies_hz"])] for case, v in verified])
    delta = [v["fast_f1_hz"]/v["receipt"]["f1_hz"]-1 for _, v in verified]
    lines.extend([
        f"以预应力模态实算值为分母，六个代表方案的快速筛查一阶频率相对偏差介于 "
        f"{pct(min(delta), 2)} 与 {pct(max(delta), 2)} 之间。六案的快速筛查均低估了一阶频率。"
        "这种同向偏差值得在新增断面上进一步检查。",
        "",
        "六个代表方案中，L2_01 的作业黏着裕度最小，应重点复核驱动轮载荷分配和摩擦条件。"
        "L4_01 的合位移最大。上述复核只覆盖所列断面、材料、载荷和结构模型，"
        "未将六个代表方案的实算结论扩展至其余快速筛查候选。",
        "",
        "## 证据索引与复现",
        "",
        f"共核验 {len(d['ansys_batches'])} 个不同的终案骨架，其中 {d['native_batch_count']} 个在本阶段实算。"
        f"归档模块登记 {count} 个大型结果文件，待归档 {pending} 个。"
        "同骨架、同契约才复用物理结果。每个回执均标注 ANSYS_VERIFIED。"
        "下表列出静力与模态结果的完整 SHA-256，预载、逐工况 SENE 和其余文件的指纹见"
        "[结构化证据](wave5_step3_benchmark_evidence.json)。",
        "",
    ])
    _table(lines, ["题目", "静力 static11.rst", "模态 frame.rst"],
           [[case, "\x60"+v["receipt"]["rst_sha256"]+"\x60", "\x60"+v["receipt"]["modal_rst_sha256"]+"\x60"]
            for case, v in verified])
    _table(lines, ["阶段", "完整响应", "传输重试", "均值 / s", "中位数 / s", "P95 / s"],
           [[name, t["completed"], t["retries"], f"{t['mean_ms']/1000:.3f}", f"{t['p50_ms']/1000:.3f}",
             f"{t['p95_ms']/1000:.3f}"] for name, t in sorted(d["per_phase"].items())])
    lines.extend([
        "从基线根目录使用项目 Python 运行 \x60IntelligentDesignEngine/run_step3_benchmark.py --offline\x60 "
        "可重建分流、每轮候选、配对检验、记忆前缀、二进制回执及图表。该过程只读已保存的响应和本地结果，"
        "无须联网或启动求解器。回放需要原实验目录和已归档二进制文件所在的 WLB 卷。",
    ])

