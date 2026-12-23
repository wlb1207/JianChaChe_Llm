"""Two-panel quantitative figure. Both panels are computed from the same receipts."""
from __future__ import annotations

import hashlib
import itertools
import math
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import matplotlib as mpl
from matplotlib import font_manager
from matplotlib.axes import Axes
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from PIL import Image

from .normative_hierarchy import Tier
from .section_geometry_parser import TIER_1

Json = dict[str, Any]
INK = "#142E40"
MUTED = "#425C70"
TEAL = "#007A72"
AMBER = "#B44216"
GRAY = "#E7EDF0"
PAPER = "#FFFFFF"
SWATCH = ("#E6F1F4", "#A6D2D8", "#317684", "#BE4A20")
TITLE = "规范优先级与桥梁检查车结构设计冲突"
DPI = 300


def _label(ax: Axes, x: float, y: float, s: str, size: float = 7.0, *,
           color: str = INK, align: str = "left", bold: bool = False) -> None:
    ax.text(x, y, s, ha=align, va="center", fontsize=size, color=color,
            fontweight="bold" if bold else "normal", clip_on=False)


def _block(ax: Axes, x: float, y: float, w: float, h: float, color: str) -> None:
    ax.add_patch(Rectangle((x, y), w, h, facecolor=color, edgecolor="none", linewidth=0))


def _governance(ax: Axes, data: Json) -> None:
    _label(ax, 0, 116, "a", 10, bold=True)
    _label(ax, 7, 116, "条款裁决与冲突协商", 9.1, bold=True)
    _label(ax, 0, 107, "悬臂静挠度限值", 7.5, bold=True)
    _label(ax, 99, 107, "分母越大，限值越严", 6.6, color=MUTED, align="right")
    levels = data["hierarchy_demo"]["clauses_by_tier"]
    titles = ("业主合同", "企业内控", "国家／行业", "历史案例")
    for i, (tier, desc) in enumerate(zip(Tier, titles, strict=True)):
        y = 98-i*8.7
        v = levels[tier.value]
        color = (TEAL, "#76A9B5", "#9CB5C4", AMBER)[i]
        _label(ax, 0, y, f"T{i+1}", 6.8, color=MUTED, bold=True)
        _label(ax, 10, y, desc, 6.9)
        _block(ax, 31, y-1.75, 34*v/500, 3.5, color)
        _label(ax, 68, y, f"L′/{v:g}", 7, color=INK)
        _label(ax, 99, y, ("主控", "被覆盖", "底线", "拒绝")[i], 6.9, align="right",
               color=(TEAL, MUTED, MUTED, AMBER)[i], bold=i in (0, 3))
    _block(ax, 0, 65.8, 99, .35, "#CAD8DE")
    _label(ax, 0, 60, "L3 首选提案", 7.5, bold=True)
    for x, color, text in ((50, AMBER, "原约束"), (75, TEAL, "待审批")):
        ax.plot(x, 60, marker="o", markersize=4.5, color=color, lw=0)
        _label(ax, x+4, 60, text, 6.6, color=MUTED)
    # Same scale for four ratios. The vertical line is the pass boundary.
    def sx(ratio: float) -> float:
        return 42+(ratio-.6)/1.1*55

    for tick in (.6, 1., 1.4, 1.7):
        x = sx(tick)
        ax.plot([x, x], [13, 51], color="#617D8E" if tick == 1 else GRAY,
                lw=.7 if tick == 1 else .45, linestyle="--" if tick == 1 else "-", zorder=0)
        _label(ax, x, 9.7, f"{tick*100:.0f}", 6.1, color=MUTED, align="center")
    for i, (case_id, key, desc) in enumerate((
        ("L3_01", "mass", "自重"), ("L3_01", "wheel", "轮压"),
        ("L3_02", "kq", "抗倾覆"), ("L3_02", "wheel", "轮压"))):
        case = data["benchmarks"][case_id]
        before = case["screen"]["reference"]["utilization"][key]
        after = case["compromise_options"][0]["candidate"]["utilization"][key]
        if not .6 <= after <= 1 < before <= 1.7:
            raise ValueError("tightness graph needs a new scale")
        y = 47-i*9.7
        _label(ax, 0, y, case_id, 6.9, bold=True)
        _label(ax, 19, y, desc, 6.7)
        _label(ax, sx(after)-2.7, y, f"{100*after:.1f}", 6.3, color=TEAL, align="right", bold=True)
        ax.plot([sx(after), sx(before)], [y, y], lw=1.2, color="#95AAB6", zorder=1)
        ax.scatter([sx(after), sx(before)], [y, y], s=26, c=[TEAL, AMBER], lw=.6, edgecolor=PAPER, zorder=2)
    _label(ax, 0, 2.6, "紧度（%）", 6.6, bold=True)
    _label(ax, 99, 2.6, "虚线为限值，超过 100% 表示失守", 6.4, color=MUTED, align="right")


def _matrix(ax: Axes, data: Json) -> None:
    _label(ax, 0, 116, "b", 10, bold=True)
    _label(ax, 7, 116, "BridgeCar-Bench 约束紧度", 9.1, bold=True)
    _label(ax, 0, 107, "原锁定条件下的代表构型", 6.7, color=MUTED)
    _label(ax, 100, 107, "核数为最小冲突集数量", 6.3, color=MUTED, align="right")
    labels = ("适用域", "自重", "挠度", "抗倾覆", "轮压", "净空", "核数")
    centers = (23.5, 36.5, 48., 59.5, 71., 82.5, 94.)
    _label(ax, 0, 98, "题号", 6.8, bold=True)
    for x, label in zip(centers, labels, strict=True):
        _label(ax, x, 98, label, 6.6, bold=True, align="center")
    for i, (case_id, case) in enumerate(sorted(data["benchmarks"].items())):
        y = 89.5 - 8.55*i - (i//2)*1.9
        _label(ax, 0, y, case_id, 6.7, bold=True)
        mother = case["applicability_tier"] == TIER_1
        _label(ax, centers[0], y, "母型" if mother else "非标", 6.6, color=TEAL if mother else MUTED, align="center")
        u = case["screen"]["reference"]["utilization"]
        values = (u.get("mass"), max(u["cantilever"], u["midspan"]), u["kq"], u["wheel"], u["clearance"])
        for x, val in zip(centers[1:-1], values, strict=True):
            if val is None:
                _block(ax, x-5.35, y-3.87, 10.7, 7.74, "#F3F5F6")
                _label(ax, x, y, "—", 6.4, color=MUTED, align="center")
                continue
            level = sum(val > threshold for threshold in (.60, .85, 1.0))
            _block(ax, x-5.35, y-3.87, 10.7, 7.74, SWATCH[level])
            if val >= .95:
                _label(ax, x, y, f"{val*100:.0f}", 6.4, color=PAPER, align="center", bold=True)
        n = len(case["conflicting_constraints"])
        _label(ax, centers[-1], y, str(n), 7.4, align="center", color=AMBER if n else MUTED, bold=bool(n))
    for i, s in enumerate(("≤60", "60–85", "85–100", ">100")):
        x = (0, 22, 46, 72)[i]
        _block(ax, x, 14.8, 6, 3.9, SWATCH[i])
        _label(ax, x+8, 16.75, s, 6.5)
    _label(ax, 100, 16.75, "%", 6.5, align="right")
    _label(ax, 0, 9.7, "数字标出紧度 ≥95% 的条目，横线表示未设限。", 6.45, color=MUTED)
    _label(ax, 0, 2.6, "抗倾覆和净空均按下限除以估算值计算。", 6.45, color=MUTED)


def _verify_axes(fig: Figure) -> Json:
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    texts = [(t, t.get_window_extent(renderer)) for a in fig.axes for t in a.texts]
    clashes = [(s.get_text(), t.get_text()) for (s, a), (t, b) in itertools.combinations(texts, 2)
               if a.overlaps(b)]
    clipped = [t.get_text() for t, b in texts
               if not all(fig.bbox.contains(*p) for p in b.get_points())]
    boxes = [[round(float(x)*72/fig.dpi, 3) for x in a.get_window_extent(renderer).bounds] for a in fig.axes]
    if clashes or clipped or any(abs(boxes[0][i]-boxes[1][i]) > 1.5 for i in (1, 2, 3)):
        raise ValueError(f"figure layout rejected: {clashes}, {clipped}, {boxes}")
    return {"text_boxes": len(texts), "overlapping_boxes": len(clashes), "clipped_boxes": len(clipped),
            "axes_bounds_pt": boxes, "min_font_pt": min(t.get_fontsize() for t, _ in texts)}


def render_figure(data: Json, svg: Path, png: Path, *, qa_pdf: Path | None = None) -> Json:
    """Run the native Agg layout gate before publishing editable and raster formats."""
    if svg.suffix != ".svg" or png.suffix != ".png" or (qa_pdf and qa_pdf.suffix != ".pdf"):
        raise ValueError("expected SVG, PNG and optional PDF output paths")
    available = {f.name for f in font_manager.fontManager.ttflist}
    fonts = ("Noto Sans SC", "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC")
    family = next((name for name in fonts if name in available), None)
    if not family:
        raise RuntimeError("缺少可显示中文的黑体字体")
    with mpl.rc_context({
        "font.family": "sans-serif", "font.sans-serif": [family, "DejaVu Sans"],
        "font.size": 7, "svg.fonttype": "none", "pdf.fonttype": 42,
        "svg.hashsalt": "BridgeCar-Step2A", "axes.unicode_minus": False, "text.usetex": False,
        "savefig.facecolor": "white", "figure.facecolor": "white", "savefig.dpi": DPI,
    }):
        fig = Figure(figsize=(183/25.4, 121/25.4), dpi=DPI)
        FigureCanvasAgg(fig)
        left, right = fig.subplots(1, 2)
        fig.subplots_adjust(left=.025, right=.975, bottom=.038, top=.968, wspace=.115)
        for ax in (left, right):
            ax.set_xlim(0, 100)
            ax.set_ylim(0, 120)
            ax.set_axis_off()
        _governance(left, data)
        _matrix(right, data)
        audit = _verify_axes(fig)
        if qa_pdf is not None:
            # Optional external publication QA, isolated from the normal offline demo.
            from audit_panel_alignment import require_matplotlib_panel_alignment
            require_matplotlib_panel_alignment(
                fig, json_out=str(qa_pdf.with_suffix(".alignment.json")),
                overlay_svg=str(qa_pdf.with_suffix(".alignment.svg")),
                tolerance_pt=1.5, gutter_tolerance_pt=1.5, strict=True)
        desc = "Step 2A · engineering_release: false"
        fig.savefig(svg, format="svg", metadata={"Title": TITLE, "Date": None, "Description": desc})
        fig.savefig(png, format="png", dpi=300, metadata={"Title": TITLE, "Description": desc})
        if qa_pdf is not None:
            fig.savefig(qa_pdf, format="pdf", metadata={"Title": TITLE, "Subject": desc, "CreationDate": None})
        fig.clear()
    root = ElementTree.parse(svg).getroot()
    svg_count = len(root.findall(".//{*}text"))
    images = len(root.findall(".//{*}image"))
    with Image.open(png) as image:
        if (svg_count != audit["text_boxes"] or images != 0 or min(image.size) < 1200 or
                not all(math.isclose(d, DPI, abs_tol=.02) for d in image.info["dpi"])):
            raise ValueError("导出图的文本、分辨率或嵌图检查未通过")
        return {**audit, "font": family, "svg_text_count": svg_count, "svg_image_count": images,
                "width_px": image.width, "height_px": image.height, "dpi": DPI, "engineering_release": False,
                "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (svg, png)}}
