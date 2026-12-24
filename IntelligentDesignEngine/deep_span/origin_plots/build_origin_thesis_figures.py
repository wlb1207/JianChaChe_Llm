"""Build the six thesis graphs with native Origin COM only."""
import json
import shutil
import subprocess

from .data_prep import (ARCHIVE, LIMIT, MASTER, OUT, REV, ROOT, SHA, STEMS,
                        digest, emit, prepare, require)
from .origin_com import (AMBER, CORAL, GRAY, INK, NAVY, PLUM, RULE, SAGE,
                         Graph, origin, staging)


def bars(g, groups, colors, name):
    """Use true X positions for a gap between groups and a fixed within-group pitch."""
    pitch = len(colors)+1
    # Origin derives a single column width from mean X spacing, including gaps.
    spacing = {2: 1.22, 3: 1.10, 4: 1.04}[len(colors)]
    x = [(j+.5)*pitch + (i-(len(colors)-1)/2)*spacing
         for j in range(len(groups)) for i in range(len(colors))]
    g.series(name, x, [v for row in groups for v in row], colors[0], 203, colors=colors*len(groups))
    return [g.px((j+.5)*pitch) for j in range(len(groups))]


TOP, BOTTOM = 32, 464
HEIGHT = BOTTOM-TOP
MID = (TOP+BOTTOM)/2


def fig1(g, data, s):
    rows = data["Fig1a"][1:]
    rect = (107, TOP, 428, HEIGHT)
    x = (.5, 6.5, 1)
    g.panel(rect, x, (0, 320, 40), custom=True)
    g.series("Peak MPa", range(1, 7), [r[1] for r in rows], NAVY, 203)
    g.line("Limit MPa", LIMIT, CORAL)
    g.axes()
    g.text(31, MID, "等效应力峰值 / MPa", 9.5, angle=90)
    for i, (span, _, _, name) in enumerate(rows, 1):
        g.xtick(g.px(i))
        g.text(g.px(i), 485, str(span), 8.2)
        g.text(g.px(i), 511, name, 7.1)
    g.caption(321, "(a) 多构型整车应力与悬臂挠度比", "桥面宽度 / m")
    g.panel(rect, x, (0, 1.2, .2), right=True)
    g.series("Cantilever ratio", range(1, 7), [r[2] for r in rows], AMBER, size=5.8, width=2)
    g.axes()
    g.text(611, MID, r"\text{悬臂挠度比 }\delta/\delta_{\mathrm{lim}}", 9.5, angle=90, math=True)
    g.legend((123, 43, 232, 92), [
        [(36, "等效应力峰值", NAVY, "bar")],
        [(31, "悬臂挠度比", AMBER, "line●")],
        [(31, f"限值 {LIMIT} MPa", CORAL, "rule")]], 7.8)

    base, improved = data["Fig1b"][1:]
    g.panel((748, TOP, 488, HEIGHT), (0, 9, 1), (0, 2.4, .4), custom=True)
    centers = bars(g, list(zip(base[1:4], improved[1:4])), [NAVY, CORAL], "Fatigue factor")
    g.line("Fatigue threshold", 1)
    g.axes()
    g.text(674, MID, "疲劳安全系数", 9.5, angle=90)
    for cx, k in zip(centers, ["K3", "K4", "Z14"]):
        g.xtick(cx)
        g.text(cx, 490, k, 9)
    g.caption(992, "(b) 34 m 门架根部疲劳安全系数", "疲劳验算类别")
    g.legend((1038, 51, 183, 107), [
        [(35, "无加强基线", NAVY, "bar")], [(35, "补强方案", CORAL, "bar")],
        [(30, "限值 1.0", RULE, "rule")]])


def fig2(g, data, s):
    a, b = data["Fig2a"][1:], data["Fig2b"][1:]
    # Offset the nearly coincident means on the page only. Keep exact X values.
    styles = [(GRAY, 5, 3, 1.6), (AMBER, 3, 1, 1.8), (NAVY, 1, 0, 1.8), (CORAL, 2, 0, 2.2)]
    for i, (color, shape, dash, width) in zip((4, 3, 2, 1), styles):
        dx = {4: 0, 3: 16, 2: 0, 1: -16}[i]
        g.panel((108+dx, TOP, 486, HEIGHT), (6, 102, 12), (0, .36, .06), custom=True, hidden=i != 4)
        g.series(data["Fig2a"][0][i], [r[0] for r in a], [r[i] for r in a], color,
                 marker=shape, size=4, width=width, dash=dash, error=[r[i+4] for r in a])
        g.axes()
        if i == 4:
            g.legend((385, 211, 188, 148), [
                [(32, "本文协同法", CORAL, "line●")], [(32, "灵敏度法", NAVY, "line■")],
                [(32, "无引导法", AMBER, "dash▲")], [(32, "固定母型", GRAY, "dash◆")]])
            g.text(26, MID, "归一化超体积 HV", 9.5, angle=90)
            for r in a:
                g.xtick(g.px(r[0]))
                g.text(g.px(r[0]), 491, str(r[0]), 8.5)
            g.caption(351, "(a) 16 桥平均超体积收敛曲线", "评估次数")
    g.panel((747, TOP, 506, HEIGHT), (-1, 65, 4), (0, .44, .08), custom=True)
    centers = bars(g, [r[1:] for r in b], [CORAL, NAVY, GRAY], "Bridge HV96")
    g.axes()
    g.legend((805, 46, 434, 46), [[(22, "本文协同法", CORAL, "bar"),
             (176, "灵敏度法", NAVY, "bar"), (309, "固定母型", GRAY, "bar")]], 7.8)
    g.text(667, MID, "最终超体积 HV", 9.5, angle=90)
    for cx, r in zip(centers, b):
        g.xtick(cx)
        g.text(cx, 495, r[0], 7.15, angle=45)
    g.caption(1000, "(b) 逐桥最终超体积对比", "桥梁算例编号")


def fig3(g, data, s):
    a, b, c = (data["Fig3"+x][1:] for x in "abc")
    g.panel((108, TOP, 490, HEIGHT), (0, 16, 1), (0, .4, .08), custom=True)
    centers = bars(g, [r[1:4] for r in a], [CORAL, AMBER, NAVY], "Stage HV36")
    g.axes()
    g.legend((123, 44, 214, 102), [
        [(23, "贝叶斯演化记忆", CORAL, "bar")], [(23, "平铺经验记忆", AMBER, "bar")],
        [(23, "无记忆冷启动", NAVY, "bar")]], 8)
    g.text(26, MID, "早期超体积 HV@36", 9.5, angle=90)
    for p, r in zip(centers, a):
        g.xtick(p)
        g.text(p, 490, r[0].replace("-", "–"), 8.5)
    g.caption(353, "(a) 20 桥四阶段早期超体积对比", "桥梁到达阶段")

    g.panel((763, 251, 471, BOTTOM-251), (0, 20, 5), (0, 26, 5))
    for i, (k, col, marker, dash) in enumerate((("Failures", AMBER, 3, 1),
                                               ("Active", NAVY, 2, 0), ("Core", SAGE, 1, 3))):
        g.series(k, [r[0] for r in b], [r[(3, 1, 2)[i]] for r in b], col,
                 marker=marker, size=4, dash=dash)
    g.axes()
    g.legend((781, 263, 171, 93), [
        [(31, "反例库", AMBER, "dash▲")], [(31, "活跃规则", NAVY, "line●")],
        [(31, "核心规则", SAGE, "dash■")]], 7.8)
    g.text(678, 357, "规则数量 / 条", 9.5, angle=90)
    g.caption(998, "(b) 三层记忆演进与污染规则降权", r"\text{桥梁到达次序 }k", math=True)
    g.panel((763, TOP, 471, 158), (-.2, 2.2, 1), (.2, .65, .1), custom=True)
    g.line("Archive p", ARCHIVE)
    g.series("Polluted rule", [r[0] for r in c], [r[1] for r in c], CORAL, width=2.2)
    g.axes()
    g.legend((1023, 42, 198, 66), [
        [(31, "污染规则", CORAL, "line●")], [(31, f"归档线 {ARCHIVE}", RULE, "rule")]], 7.8)
    g.text(678, 111, r"\text{置信度 }p", 9.5, angle=90, math=True)
    for i, _ in c:
        g.xtick(g.px(i))
        g.text(g.px(i), 214, ("初始", "反例 1", "反例 2")[i], 7.8)


def fig4(g, data, s):
    a, b = data["Fig4a"][1:], data["Fig4b"][1:]
    picks = {r[2]: r[:2] for r in a if r[2]}
    g.panel((108, TOP, 493, HEIGHT), (10, 16.5, 1), (.95, 1.78, .15))
    g.series("B04 locked", [r[0] for r in a], [r[1] for r in a], NAVY, 201, size=4.6)
    styles = {"economy": ("经济型", CORAL, 5), "light": ("轻量化", AMBER, 3),
              "wheel": ("低轮压", PLUM, 1), "stiff": ("高刚度", SAGE, 4)}
    # Show the three nearly coincident picks in the inset at their true positions.
    _, color, marker = styles["stiff"]
    x, y = picks["stiff"]
    g.series("stiff", [x], [y], color, 201, marker, 8)
    g.axes()
    g.legend((403, 48, 180, 166), [
        [(23, "非支配前沿", NAVY, "●")],
        *[[(23, styles[k][0], styles[k][1], shape)]
          for k, shape in zip(("economy", "wheel", "light", "stiff"), "◆■▲▼")]])
    g.text(26, MID, "综合结构损失", 9.5, angle=90)
    g.caption(354, "(a) 34 m 冲突桥锁定 Pareto 前沿", "整车质量 / t")
    # Pad the three coincident marker centers by one symbol radius.
    cluster = [picks[k] for k in ("economy", "wheel", "light")]
    xs, ys = zip(*[(g.px(x), g.py(y)) for x, y in cluster])
    left, right = min(xs)-11, max(xs)+10
    top, bottom = min(ys)-11, max(ys)+9
    # Fit exactly three dashes on each edge, including the corners.
    for start in (0, .4, .8):
        for y in (top, bottom):
            g.segment(left+start*(right-left), y, left+(start+.2)*(right-left), y, width=.6)
        for x in (left, right):
            g.segment(x, top+start*(bottom-top), x, top+(start+.2)*(bottom-top), width=.6)
    g.segment(right+6, top-6, 408, 245, RULE, .55, dash=1)
    g.panel((412, 250, 163, 117), (10.39, 10.43, .02), (1.684, 1.696, .006), inset=True)
    for k in ("economy", "wheel", "light"):
        x, y = picks[k]
        _, color, marker = styles[k]
        g.series(k+" zoom", [x], [y], color, 201, marker, 7)
    g.axes()
    g.run("layer.x.label.pt=7;layer.y.label.pt=7;layer.tickl=2;")

    g.panel((754, TOP, 488, HEIGHT), (1, 2.2, .2), (11.5, 17, 1))
    for i, col in enumerate((CORAL, NAVY)):
        rows = b[i*3:i*3+3]
        g.series(rows[0][0], [r[1] for r in rows], [r[2] for r in rows], col,
                 marker=2-i, width=2.2-.4*i, dash=i, size=6)
    g.axes()
    g.legend((1013, 50, 211, 80), [
        [(31, "B04 轮压放宽", CORAL, "line●")], [(31, "B05 质量放宽", NAVY, "dash■")]])
    g.text(670, MID, "估算造价 / 万元", 9.5, angle=90)
    g.caption(998, "(b) 冲突约束最小代价松弛权衡", "综合损失上限")


def fig5(g, data, s):
    a, b = data["Fig5a"][1:], data["Fig5b"][1:]
    g.panel((120, TOP, HEIGHT, HEIGHT), (0, 350, 50), (0, 350, 50))
    g.series("Identity", [0, 350], [0, 350], RULE, 200, dash=1, width=1.2)
    for case, col, marker in (("PASS", NAVY, 2), ("FAIL", CORAL, 5)):
        rows = [r for r in a if r[3] == case]
        g.series(case, [r[1] for r in rows], [r[2] for r in rows], col, 201,
                 marker=marker, size=5 if case == "PASS" else 8)
    g.axes()
    g.legend((140, 50, 186, 110), [
        [(35, "通过方案", NAVY, "●")], [(35, "修补前方案", CORAL, "◆")],
        [(30, "y = x", RULE, "rule")]])
    g.text(32, MID, "原生 ANSYS 峰值应力 / MPa", 9.5, angle=90)
    g.caption(336, "(a) 快速求解器与原生 ANSYS 应力对标", "快速求解器峰值应力 / MPa")
    # Six anchors within 24 MPa are indistinguishable on the full parity axis.
    zoom = [r for r in a if 110 < r[1] < 140]
    g.panel((380, 283, 138, 138), (110, 140, 10), (110, 140, 10), inset=True)
    g.series("Zoom identity", [110, 140], [110, 140], RULE, 200, dash=1, width=1)
    g.series("Zoom anchors", [r[1] for r in zoom], [r[2] for r in zoom], NAVY, 201, size=4.1)
    g.axes()
    g.run("layer.x.label.pt=7;layer.y.label.pt=7;layer.tickl=2;")
    rect = (739, TOP, 404, HEIGHT)
    xx = (4.7, 9.3, 1)
    for right in (False, True):
        g.panel(rect, xx, (0, .015, .003) if right else (0, .16, .04), right=right, custom=True)
        for i in (0, 1):
            j = 1+2*right+i
            g.series(data["Fig5b"][0][j], [r[0] for r in b], [r[j] for r in b],
                     (NAVY, CORAL, AMBER, SAGE)[j-1], marker=(1, 2, 3, 5)[j-1],
                     size=5.5, width=2.2 if j == 2 else 1.8, dash=(0, 0, 1, 3)[j-1])
        g.axes()
        if not right:
            g.legend((753, 40, 379, 64), [
                [(29, "应力 (左)", NAVY, "line■"), (215, "悬臂挠度 (左)", CORAL, "line●")],
                [(29, "一阶频率 (右)", AMBER, "dash▲"), (215, "二阶频率 (右)", SAGE, "dash◆")]], 7.4)
            g.text(649, MID, "LOO RMSE (MPa 或 mm)", 9.2, angle=90)
            g.caption(941, "(b) 在线残差 GP 留一误差演化", r"\text{原生锚点数 }n", math=True)
            for r in b:
                g.xtick(g.px(r[0]))
                g.text(g.px(r[0]), 490, str(r[0]), 8.6)
        else:
            g.text(1251, MID, "LOO RMSE / Hz", 9.2, angle=90)


def fig6(g, data, s):
    a, b = data["Fig6a"][1:], data["Fig6b"][1:]
    g.panel((100, TOP, 510, HEIGHT), (0, 12, 1), (0, 1.65, .3), custom=True)
    centers = bars(g, list(zip(a[0][1:], a[1][1:])), [NAVY, CORAL], "B02 before after")
    g.line("Ratio limit", 1, CORAL)
    g.axes()
    g.legend((419, 50, 172, 104), [
        [(35, "修补前", NAVY, "bar")], [(35, "修补后", CORAL, "bar")],
        [(30, "限值 1.0", CORAL, "rule")]])
    g.text(27, MID, "归一化指标值", 9.5, angle=90)
    for cx, name in zip(centers, ("应力比", "悬臂挠度比", "跨间挠度比", "禁带主模态")):
        g.xtick(cx)
        g.text(cx, 492, name, 7.8)
    g.caption(355, "(a) B02 因果修补前后归一化指标", "验算指标")

    g.panel((742, TOP, 509, HEIGHT), (0, 15, 1), (0, 1.4, .2), custom=True)
    centers = bars(g, [r[1:5] for r in b], [NAVY, CORAL, AMBER, SAGE], "Blind bridge ratios")
    g.line("Safety threshold", 1, CORAL)
    g.axes()
    g.legend((757, 49, 479, 80), [
        [(21, "应力比", NAVY, "bar"), (149, "悬臂挠度比", CORAL, "bar"),
         (314, "单轮轮压比", AMBER, "bar")],
        [(87, "跨间挠度比", SAGE, "bar"), (283, "限值 1.0", CORAL, "rule")]], 7.8)
    g.text(670, MID, "安全利用率", 9.5, angle=90)
    for cx, r in zip(centers, b):
        g.xtick(cx)
        g.text(cx, 492, f"{r[0]} ({r[-1]} m)", 7.9)
    g.caption(996, "(b) 盲测桥原生 ANSYS 安全利用率", "桥梁算例编号")


FIGURES = (fig1, fig2, fig3, fig4, fig5, fig6)


def readback(g):
    """Read every plotted cell and every source sheet back after native reload."""
    g.run(f"win -a {g.name};")
    require(g.app.LTStr("%H") == g.name and g.axis_check(), g.name+" axes")
    counts = [g.app.FindGraphLayer(f"[{g.name}]{j+1}").DataPlots.Count for j in range(g.layer)]
    cells = 0

    def check(sheet, col, rows):
        nonlocal cells
        actual = g.app.GetWorksheet(sheet, 0, col-1, len(rows)-1, col+len(rows[0])-2)
        for n, (row, expected) in enumerate(zip(actual, rows, strict=True)):
            require(list(row) == expected, f"{sheet} readback row {n+1}, col {col}")
            cells += len(row)

    for name, col, rows in g.datasets:
        check(g.sheet, col, rows)
    for key, table in g.tables.items():
        check(f"[{g.book}]{key}", 1, table[1:])
    return dict(book=g.book, plots=counts, cells=cells, sheets=list(g.tables),
                plotted_sha256=digest(json.dumps(g.datasets, allow_nan=False).encode()))


def save_and_check(app, path, graphs):
    require(app.Save(str(path)), "Origin Save "+path.name)
    require(app.NewProject() and app.Load(str(path)), "Origin reopen "+path.name)
    import numpy as np
    from .verify_origin_figures import pixels
    results = {}
    for g in graphs:
        record = readback(g)
        g.run("page.active=1;")
        replay = "Replay"+path.stem[:6]+g.name
        g.raster(path.parent, replay)
        original = path.parent / (STEMS[int(g.name[3:])-1]+".png")
        reference = pixels(original, 3840, 1920)
        actual = pixels(path.parent / (replay+".png"), 3840, 1920)
        diff = int(np.count_nonzero(actual != reference))
        require(diff == 0, f"{path.name} {g.name} changed {diff} pixels")
        record.update(pixel_difference=diff, panels=g.panels, boxes=[s["box"] for s in g.legends])
        results[g.name] = record
    return results


def render(app, stage, tables, numbers):
    from .verify_origin_figures import check_clearance, emf_stats, png_stats
    checks, clearance = {}, {}
    for i, (draw, stem) in enumerate(zip(FIGURES, STEMS), 1):
        require(app.NewProject(), "new project")
        g = Graph(app, i)
        draw(g, tables, numbers)
        g.finish(tables, stage)
        clearance[g.name] = check_clearance(stage / (g.name+"_bare.png"), i)
        g.export(stage, stem, preview=True)
        png_stats(stage / (stem+".png"))
        emf_stats((stage / (stem+".emf")).read_bytes())
        name = stem+".opju"
        checks[name] = save_and_check(app, stage / name, [g])
        print("Origin export and reload", stem, flush=True)

    require(app.NewProject(), "master")
    graphs = []
    for i, draw in enumerate(FIGURES, 1):
        g = Graph(app, i)
        draw(g, tables, numbers)
        g.finish(tables)
        graphs.append(g)
    checks[MASTER] = save_and_check(app, stage / MASTER, graphs)
    for i, stem in enumerate(STEMS, 1):
        key = f"Fig{i}"
        require(checks[MASTER][key] == checks[stem+".opju"][key], "master "+key)
    return checks, clearance


def report(e):
    s = e["numbers"]
    lines = [
        "# 学位论文插图核验记录 · 方案二",
        "",
        f"制图目录为 \u0060{ROOT}\u0060，工作树 HEAD 为 \u0060{e['head']}\u0060。",
        f"数据版本为 \u0060{REV}\u0060。优先校验本地文件，缺失时只读该版本的 Git 对象。"
        "七项 SHA-256 和两个上游证据封印见同名证据 JSON。",
        "",
        "Origin 2024 SR1 通过 pywin32 312 调用。用 ASCII 临时目录暂存，"
        "以 COM 数组写入工作簿，以 LabTalk 绘制并导出。每个项目保存后重新加载，"
        "逐格核对绘图数据与汇总表，并比较独立项目和总项目的图层、绘图数量与数据摘要。",
        "画布为 16.256 cm × 8.128 cm。PNG 为 3840 × 1920，标记 23622 像素/米（600 dpi）。"
        "EMF 检查记录边界、矢量指令、中文文本、宋体和 Times New Roman 字体记录。",
        "",
        "| 文件名（各含 opju、png、emf） | 深蓝像素 | 珊瑚红像素 | PNG SHA-256 |",
        "|---|---:|---:|---|",
    ]
    for stem in STEMS:
        a = e["artifacts"][stem+".png"]
        lines.append(f"| {stem} | {a['navy']} | {a['coral']} | {a['sha256']} |")
    lines.extend([
        "", "## 第三章图式与重开核验", "",
        "六幅图采用左、下轴线，图 1(a) 和图 5(b) 另设右轴。两处局部放大图保留细框。"
        "分图题置于横轴下方。图内仅保留坐标、数据、图例和放大区域的指示线。"
        "图例由 Origin 的可编辑符号、线段、文字和 0.75 pt 白底深色矩形组成。",
        "",
        "添加图例前先用 Origin 导出同分辨率 PNG，检查图例区域及四周各 9 像素留白。"
        "成图复核四边框线、主图纵轴端点与底部图题。每个独立工程和总工程重开后分别导出 PNG，"
        "逐像素与发布图比较。下表记录每个图例覆盖范围内的非白像素数及重开差异像素数。",
        "",
        "| 图号 | 图例区域含留白 | 纵轴起止行 | 独立工程 | 总工程 |",
        "|---|---|---|---:|---:|",
    ])
    for i, stem in enumerate(STEMS, 1):
        key = f"Fig{i}"
        a = e["reopened"][stem+".opju"][key]
        b = e["reopened"][MASTER][key]
        y0, y1 = e["artifacts"][stem+".png"]["layout"]["frame_y_px"][0]
        guard = " / ".join(map(str, e["legend_guard_nonwhite_pixels"][key]))
        lines.append(f"| {key} | {guard} | {y0}–{y1} | {a['pixel_difference']} | {b['pixel_difference']} |")
    lines.extend([
        "", "## 数据口径", "",
        "1. 图 1 采用 34 m 名义工况。热点应力取两组最细网格，基线 59,032 个单元，加强后 62,872 个。"
        "热点应力由 83.52 MPa 降至 59.39 MPa。金色折线读右轴。235 MPa 为指定参考线。",
        "2. 图 2 每个预算点按 16 桥 × 3 种子计算均值和样本标准误。三个相近系列仅在版面上左右错开，"
        f"工作表保留真实预算。逐桥按三种子平均。协同法对灵敏度法胜 {s['wins']} 桥，桥级配对置换检验 p = {s['p']:.4f}。",
        f"3. 图 3 按到达顺序每五桥分组，第二阶段相对冷启动的增益为 {s['gain']:.1f}%。初始空库记为零。"
        "污染试验独立计次，第一次反例更新前的先验由后验 beta 减 1 还原，0.35 为指定归档线。",
        "4. 图 4 仅取锁定后前沿，局部图沿用相同坐标单位。横坐标上限取自谈判选项的 loss_ceiling。"
        "每档限值及增量保存在 Fig4b.csv。",
        f"5. 图 5 包含前五个原生锚点及四个新增锚点。以原生值为分母，最大绝对相对误差为 "
        f"{s['max_error_pct']:.6f}%。按恒等线计算 1 − SSE/SST，R² 为 {s['r2']:.9f}。"
        "小图放大 110 至 140 MPa 区间的六个锚点。右图为 GP 留一交叉验证误差，左轴读应力和挠度，右轴读两阶频率。",
        "6. 图 6 应力按 235 MPa 归一化，轮压按各桥任务书限值归一化。禁带内主模态数量应为零。"
        f"B02 修补后应力比和悬臂挠度比分别降低 {s['drops'][0]:.1f}% 和 {s['drops'][1]:.1f}%。右图取修补后的终态，另两桥为首次通过。",
        "", "## 复核边界", "",
        "普通文本对象在本机出现上划线，采用 Origin 可编辑公式文本排版。坐标刻度使用 Times New Roman，"
        "中文由宋体呈现。公式内拉丁字符可能使用内置数学字形并转为矢量轮廓，无法逐字证明字体。"
        "近重合的真实数据点保留原值。离线核验检查文件摘要和结构，原生重开记录来自制图过程。"
        "本次复用研究证据，未重新求解，也不构成工程放行。", "",
    ])
    return "\n".join(lines)


def main():
    from .verify_origin_figures import EVIDENCE, REPORT, inventory, seal, verify
    tables, numbers = prepare()
    stage = staging()
    print("ASCII staging", stage, flush=True)
    emit(stage / "csv", tables)
    info = {}
    with origin(info) as app:
        reopened, clearance = render(app, stage, tables, numbers)
    artifacts = inventory(stage, tables)
    e = dict(revision=REV, head=subprocess.check_output(["git", "rev-parse", "HEAD"],
             cwd=ROOT, text=True).strip(), inputs=SHA, numbers=numbers, origin=info,
             reopened=reopened, legend_guard_nonwhite_pixels=clearance, artifacts=artifacts, engineering_release=False)
    md = report(e).encode("utf-8")
    e["report"] = digest(md)
    e["sha256"] = seal(e)
    (stage / REPORT.name).write_bytes(md)
    (stage / EVIDENCE.name).write_text(json.dumps(e, ensure_ascii=False, indent=2), encoding="utf-8")
    targets = [(stage / key, OUT / key) for key in artifacts]
    targets.extend((stage / f.name, f) for f in (REPORT, EVIDENCE))
    # Only previous verified outputs may be refreshed by a subsequent run.
    if any(dst.exists() for _, dst in targets):
        prior = json.loads(EVIDENCE.read_bytes())
        claimed = prior.pop("sha256")
        require(seal(prior) == claimed and prior["inputs"] == SHA, "previous seal")
        require(digest(REPORT.read_bytes()) == prior["report"], "previous report changed")
        for key in artifacts:
            require(prior["artifacts"][key]["sha256"] == digest((OUT / key).read_bytes()),
                    "previous output changed "+key)
    for src, dst in targets:
        dst.parent.mkdir(exist_ok=True, parents=True)
        if dst.exists() and dst.read_bytes() == src.read_bytes():
            continue
        shutil.copyfile(src, dst)
        require(dst.read_bytes() == src.read_bytes(), "copy "+dst.name)
    print(json.dumps(verify()))


if __name__ == "__main__":
    main()
