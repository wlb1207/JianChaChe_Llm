"""Publication-grade civil bridge cross-section conflict drawings for Stage T2."""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Rectangle, FancyBboxPatch
import numpy as np

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "DejaVu Sans"]
plt.rcParams["font.family"] = "Microsoft YaHei"
plt.rcParams["axes.unicode_minus"] = False

ENGINEERING_RELEASE = False


@dataclass(frozen=True)
class DrawingScenario:
    code: str
    title: str
    bridge_type: str
    width_truth_mm: float
    depth_truth_mm: float
    gauge_truth_mm: float
    slope_pct: float
    offset_mm: float
    sound_barrier_mm: float
    brief_width: str
    brief_depth: str
    brief_gauge: str
    brief_slope: str
    brief_offset: str
    brief_sound_barrier: str
    brief_centering: str
    left_web_slope: float = 0.0
    right_web_slope: float = 0.0


SCENARIOS: tuple[DrawingScenario, ...] = (
    DrawingScenario("D01_CONSISTENT_SINGLEBOX", "Consistent single box", "single-cell box girder",
                    23500, 3800, 5800, 0.0, 0.0, 0.0,
                    "23500 mm", "3800 mm", "5800 mm", "0 %", "0 mm",
                    "no sound barrier", "box girder centered on CL"),
    DrawingScenario("D02_CONFLICT_RAIL_GAUGE", "Rail-gauge conflict", "deep single-cell box girder",
                    23500, 4200, 5800, 0.0, 0.0, 0.0,
                    "23500 mm", "4200 mm", "4200 mm", "0 %", "0 mm",
                    "no sound barrier", "box girder centered on CL"),
    DrawingScenario("D03_CONFLICT_HIDDEN_BARRIER", "Hidden sound-barrier conflict", "wide single-cell box girder",
                    28000, 4000, 9800, 0.0, 0.0, 2200.0,
                    "28000 mm", "4000 mm", "9800 mm", "0 %", "0 mm",
                    "not specified", "box girder centered on CL"),
    DrawingScenario("D04_CONFIRMED_ZERO_VS_UNSPECIFIED", "Confirmed zero versus unspecified", "wide single-cell box girder",
                    28000, 4000, 9800, 0.0, 0.0, 0.0,
                    "28000 mm", "4000 mm", "9800 mm", "0 %", "0 mm",
                    "not specified", "box girder centered on CL"),
    DrawingScenario("D05_UNIT_TRAP_MM_M", "Millimetre / metre unit check", "wide sloped box girder",
                    34000, 4300, 13200, 2.0, 0.0, 0.0,
                    "34 m", "4300 mm", "13200 mm", "+2.0 %", "0 mm",
                    "no sound barrier", "box girder centered on CL"),
    DrawingScenario("D06_SLOPED_ASYM_CONFLICT", "Sloped asymmetric conflict", "wide eccentric box girder",
                    34000, 4300, 13200, -2.5, 700.0, 0.0,
                    "34000 mm", "4300 mm", "13200 mm", "+2.0 %", "0 mm",
                    "no sound barrier", "symmetric box girder centered on CL",
                    left_web_slope=-0.035, right_web_slope=0.055),
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _halo(ax: Any, x: float, y: float, text: str, **kwargs: Any):
    defaults = dict(facecolor="white", edgecolor="#A8B0B8", linewidth=0.6,
                    boxstyle="round,pad=0.22", alpha=0.98)
    defaults.update(kwargs.pop("bbox", {}))
    kwargs.setdefault("fontfamily", "Microsoft YaHei")
    artist = ax.text(x, y, text, bbox=defaults, **kwargs)
    callouts = getattr(ax, "_m2_callout_texts", None)
    if callouts is None:
        callouts = []
        ax._m2_callout_texts = callouts
    callouts.append(artist)
    return artist


def _assert_callout_bboxes_do_not_overlap(fig: Any, ax: Any, *, padding_px: float = 4.0) -> None:
    """Reject collisions against pills, the CAD frame, dimensions, and rails."""
    renderer = fig.canvas.get_renderer()
    raw_boxes = []
    for artist in getattr(ax, "_m2_callout_texts", []):
        patch = artist.get_bbox_patch()
        bbox = (patch.get_window_extent(renderer=renderer)
                if patch is not None else artist.get_window_extent(renderer=renderer))
        raw_boxes.append((float(bbox.x0), float(bbox.y0), float(bbox.x1), float(bbox.y1),
                          artist.get_text()))
    boxes = [(left[0] - padding_px, left[1] - padding_px,
              left[2] + padding_px, left[3] + padding_px, left[4])
             for left in raw_boxes]
    for index, left in enumerate(boxes):
        for right in boxes[index + 1:]:
            if (left[0] < right[2] and left[2] > right[0] and
                    left[1] < right[3] and left[3] > right[1]):
                raise AssertionError(
                    f"callout bbox overlap in drawing: {left[4]!r} vs {right[4]!r}")

    def screen_rect(data_rect: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = data_rect
        p0 = ax.transData.transform((x0, y0))
        p1 = ax.transData.transform((x1, y1))
        return (min(float(p0[0]), float(p1[0])), min(float(p0[1]), float(p1[1])),
                max(float(p0[0]), float(p1[0])), max(float(p0[1]), float(p1[1])))

    frame = screen_rect(getattr(ax, "_m2_frame_data"))
    for box in raw_boxes:
        if (box[0] < frame[0] + 8.0 or box[1] < frame[1] + 8.0 or
                box[2] > frame[2] - 8.0 or box[3] > frame[3] - 8.0):
            raise AssertionError(f"callout outside CAD frame: {box[4]!r}")

    width_x0, width_x1, width_y = getattr(ax, "_m2_width_dimension")
    width_left = float(ax.transData.transform((width_x0, width_y))[0])
    width_right = float(ax.transData.transform((width_x1, width_y))[0])
    width_y_px = float(ax.transData.transform((0.0, width_y))[1])
    width_min, width_max = min(width_left, width_right), max(width_left, width_right)
    width_label = None
    for box in raw_boxes:
        if "\u6865\u9762\u5bbd\u5ea6" in box[4]:
            width_label = box
            if box[1] < width_y_px + 6.0:
                raise AssertionError("width label is not clear above the width shaft")
            continue
        if (box[0] - 6.0 < width_max and box[2] + 6.0 > width_min and
                box[1] - 6.0 <= width_y_px <= box[3] + 6.0):
            raise AssertionError(f"callout intersects width shaft: {box[4]!r}")
    if width_label is None:
        raise AssertionError("missing bridge width callout")

    barrier_top = getattr(ax, "_m2_sound_barrier_top", None)
    if barrier_top is not None:
        barrier_y_px = float(ax.transData.transform((0.0, barrier_top))[1])
        if width_y_px < barrier_y_px + 10.0:
            raise AssertionError("width shaft is not above the sound barrier")

    for rail in getattr(ax, "_m2_rail_boxes", []):
        rail_box = screen_rect(rail)
        for box in raw_boxes:
            if (box[0] < rail_box[2] + 8.0 and box[2] > rail_box[0] - 8.0 and
                    box[1] < rail_box[3] + 8.0 and box[3] > rail_box[1] - 8.0):
                raise AssertionError(f"callout intersects HN200 rail envelope: {box[4]!r}")

    for x, y, name in getattr(ax, "_m2_dimension_arrow_points", []):
        sx, sy = ax.transData.transform((x, y))
        for box in raw_boxes:
            if (box[0] - 6.0 <= sx <= box[2] + 6.0 and
                    box[1] - 6.0 <= sy <= box[3] + 6.0):
                raise AssertionError(
                    f"callout bbox covers dimension arrowhead {name!r}: {box[4]!r}")


def _dim_horizontal(ax: Any, x1: float, x2: float, y: float, label: str, *, ref_y1: float, ref_y2: float,
                    label_offset: float = 240.0):
    color = "#253746"
    ax.plot([x1, x1], [ref_y1, y], color=color, lw=.8)
    ax.plot([x2, x2], [ref_y2, y], color=color, lw=.8)
    ax.annotate("", xy=(x2, y), xytext=(x1, y),
                arrowprops=dict(arrowstyle="<->", color=color, lw=1.0))
    _halo(ax, (x1 + x2) / 2, y + label_offset, label, ha="center", va="bottom", fontsize=8.1, color=color)


def _dim_vertical(ax: Any, x: float, y1: float, y2: float, label: str):
    color = "#253746"
    ax.annotate("", xy=(x, y1), xytext=(x, y2),
                arrowprops=dict(arrowstyle="<->", color=color, lw=1.0))
    _halo(ax, x + 340, (y1 + y2) / 2, label, ha="center", va="center", fontsize=7.5, color=color)


def _draw_rail(ax: Any, x: float, soffit_y: float, label: str):
    """Draw an HN200 rail whose sole-plate top is exactly on the soffit."""
    sole_top = float(soffit_y)
    sole = Rectangle((x - 210, sole_top - 70), 420, 70,
                     facecolor="#9AA8B5", edgecolor="#26343F", zorder=8)
    top_flange = Rectangle((x - 170, sole_top - 145), 340, 72,
                           facecolor="#3A4652", edgecolor="#111A22", zorder=8)
    stem = Rectangle((x - 42, sole_top - 555), 84, 415,
                     facecolor="#3A4652", edgecolor="#111A22", zorder=8)
    bot_flange = Rectangle((x - 170, sole_top - 625), 340, 72,
                           facecolor="#3A4652", edgecolor="#111A22", zorder=8)
    for patch in (sole, top_flange, stem, bot_flange):
        ax.add_patch(patch)
    # Brown anchor shanks visibly embed upward into the concrete bottom slab.
    for bolt_x in (x - 125, x + 125):
        ax.add_patch(Rectangle((bolt_x - 15, sole_top - 10), 30, 210,
                               facecolor="#6B3E1E", edgecolor="#3E2412", zorder=9))
    _halo(ax, x, sole_top - 900, label, ha="center", va="top", fontsize=7.0, zorder=30)


def _box_section(ax: Any, s: DrawingScenario, W: float, deck_left: float, deck_right: float):
    center = float(s.offset_mm)
    half = W * .72
    t_web = 480.0
    # Exterior web endpoints are defined first.  The slope parameters move the
    # top and bottom endpoints, while the inner endpoints are offset inward by
    # a fixed positive wall thickness.  This prevents D06 from inverting its
    # webs when the asymmetric slopes are applied.
    outer_left_bottom = center - half
    outer_right_top = center + half
    outer_left_top = outer_left_bottom + s.left_web_slope * s.depth_truth_mm
    outer_right_bottom = outer_right_top + s.right_web_slope * s.depth_truth_mm
    top_left = deck_left - 170
    top_right = deck_right - 170
    bottom_left = top_left - s.depth_truth_mm
    bottom_right = top_right - s.depth_truth_mm
    inner_left_top = outer_left_top + t_web
    inner_left_bottom = outer_left_bottom + t_web
    inner_right_top = outer_right_top - t_web
    inner_right_bottom = outer_right_bottom - t_web
    wall_thicknesses = (
        inner_left_top - outer_left_top,
        inner_left_bottom - outer_left_bottom,
        outer_right_top - inner_right_top,
        outer_right_bottom - inner_right_bottom,
    )
    if min(wall_thicknesses) < 350.0:
        raise AssertionError(f"negative or thin web wall in {s.code}: {wall_thicknesses}")
    if not (inner_left_top < inner_right_top and inner_left_bottom < inner_right_bottom):
        raise AssertionError(f"collapsed box-girder void in {s.code}")
    left, right = outer_left_bottom, outer_right_top
    inner_left, inner_right = inner_left_bottom, inner_right_top
    inner_top_left = top_left - 360
    inner_top_right = top_right - 360
    inner_bottom_left = bottom_left + 360
    inner_bottom_right = bottom_right + 360
    wall_kw = dict(facecolor="#D5D9DE", edgecolor="#53616C", linewidth=1.2,
                   hatch="////", joinstyle="miter", zorder=2)
    # Top slab, bottom slab, and both exterior webs use intact quadrilaterals.
    ax.add_patch(Polygon([(outer_left_top, top_left), (outer_right_top, top_right),
                          (inner_right_top, inner_top_right), (inner_left_top, inner_top_left)], **wall_kw))
    ax.add_patch(Polygon([(inner_left_bottom, inner_bottom_left), (inner_right_bottom, inner_bottom_right),
                          (outer_right_bottom, bottom_right), (outer_left_bottom, bottom_left)], **wall_kw))
    ax.add_patch(Polygon([(outer_left_top, top_left), (inner_left_top, inner_top_left),
                          (inner_left_bottom, inner_bottom_left), (outer_left_bottom, bottom_left)], **wall_kw))
    ax.add_patch(Polygon([(inner_right_top, inner_top_right), (outer_right_top, top_right),
                          (outer_right_bottom, bottom_right), (inner_right_bottom, inner_bottom_right)], **wall_kw))
    # Inner top and bottom chamfered haunches.
    ax.add_patch(Polygon([(inner_left, inner_top_left), (inner_left + 520, inner_top_left),
                          (inner_left + 520, inner_top_left - 220)],
                         facecolor="#B7C0C8", edgecolor="#53616C", linewidth=1, zorder=3))
    ax.add_patch(Polygon([(inner_right - 520, inner_top_right), (inner_right, inner_top_right),
                          (inner_right - 520, inner_top_right - 220)],
                         facecolor="#B7C0C8", edgecolor="#53616C", linewidth=1, zorder=3))
    ax.add_patch(Polygon([(inner_left, inner_bottom_left), (inner_left + 520, inner_bottom_left),
                          (inner_left + 520, inner_bottom_left + 220)],
                         facecolor="#B7C0C8", edgecolor="#53616C", linewidth=1, zorder=3))
    ax.add_patch(Polygon([(inner_right - 520, inner_bottom_right), (inner_right, inner_bottom_right),
                          (inner_right - 520, inner_bottom_right + 220)],
                         facecolor="#B7C0C8", edgecolor="#53616C", linewidth=1, zorder=3))
    ax.add_patch(Polygon([(left, top_left), (right, top_right), (right, top_right + 85),
                          (left, top_left + 85)], facecolor="#30363B", edgecolor="#151A1D", zorder=5))
    return dict(left=left, right=right, outer_left_top=outer_left_top,
                outer_left_bottom=outer_left_bottom, outer_right_top=outer_right_top,
                outer_right_bottom=outer_right_bottom, top_left=top_left, top_right=top_right,
                bottom_left=bottom_left, bottom_right=bottom_right,
                inner_left=inner_left, inner_right=inner_right,
                inner_left_top=inner_left_top, inner_left_bottom=inner_left_bottom,
                inner_right_top=inner_right_top, inner_right_bottom=inner_right_bottom,
                inner_top_left=inner_top_left, inner_top_right=inner_top_right,
                inner_bottom_left=inner_bottom_left, inner_bottom_right=inner_bottom_right,
                web_thickness=min(wall_thicknesses))


def _draw_edge_curb(ax: Any, x: float, deck_y: float, side: str, *, label: bool = True):
    width = 360
    height = 650
    ax.add_patch(Rectangle((x - width / 2, deck_y + 85), width, height,
                           facecolor="#C4CBD1", edgecolor="#53616C", linewidth=1.1,
                           hatch="\\", zorder=6))
    if label:
        # Pull the long bilingual callout well inside the sheet.  The physical
        # curb remains at the deck edge.
        label_x = x - 1700 if side == "right" else x + 1700
        _halo(ax, label_x, deck_y + height + 190,
              "\u6807\u51c6 NJ \u8fb9\u7f18\u77ee\u5899 / low curb",
              ha="center", fontsize=6.8, zorder=31)


def _draw_sound_barrier(ax: Any, s: DrawingScenario, W: float, deck_y: float):
    x0 = W - 1450
    x1 = W - 260
    h = s.sound_barrier_mm
    # Steel H-posts and a hatched acoustic infill panel.
    for x in (x0, x1):
        ax.add_patch(Rectangle((x - 28, deck_y + 70), 56, h + 140,
                               facecolor="#465A66", edgecolor="#1D2A33", zorder=12))
    ax.add_patch(Rectangle((x0, deck_y + 70), x1 - x0, h,
                           facecolor="#D4B37A", edgecolor="#6C5230", linewidth=1.1,
                           hatch="xx", zorder=11))
    _halo(ax, (x0 + x1) / 2 - 1300, deck_y + h + 360,
          "\u53f3\u4fa7\u58f0\u5c4f\u969c / acoustic sound barrier", ha="center", fontsize=7.0, zorder=35)
    _dim_vertical(ax, W + 2200, deck_y + h + 70, deck_y + 70,
                  f"\u53f3\u4fa7\u58f0\u5c4f\u969c {h:,.0f} mm")


def draw_scenario(scenario: DrawingScenario, path: Path) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 4.4), dpi=300)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("#F8FAFC")
    W = scenario.width_truth_mm / 2
    slope = scenario.slope_pct / 100.0
    deck_left = slope * (-W)
    deck_right = slope * W
    section = _box_section(ax, scenario, W, deck_left, deck_right)
    # Cantilevered deck wing slabs and asphalt wearing layer.
    wing_y_left = deck_left + 85
    wing_y_right = deck_right + 85
    ax.add_patch(Polygon([(-W, deck_left), (section["left"], section["top_left"]),
                          (section["left"], section["top_left"] + 120), (-W, deck_left + 120)],
                         facecolor="#D5D9DE", edgecolor="#53616C", hatch="////", zorder=3))
    ax.add_patch(Polygon([(section["right"], section["top_right"]), (W, deck_right),
                          (W, deck_right + 120), (section["right"], section["top_right"] + 120)],
                         facecolor="#D5D9DE", edgecolor="#53616C", hatch="////", zorder=3))
    ax.plot([-W, W], [wing_y_left, wing_y_right], color="#202A31", lw=10, zorder=9)
    _draw_edge_curb(ax, -W + 230, deck_left, "left", label=True)
    _draw_edge_curb(ax, W - 230, deck_right, "right", label=scenario.sound_barrier_mm <= 0)
    if scenario.sound_barrier_mm > 0:
        _draw_sound_barrier(ax, scenario, W, deck_right)
    else:
        note = ("\u4e24\u4fa7\u65e0\u58f0\u5c4f\u969c (0 mm)" if scenario.code.startswith("D04")
                else "\u65e0\u58f0\u5c4f\u969c / no sound barrier")
        note_x = -W * .37
        note_y = max(deck_left, deck_right) + 1300
        _halo(ax, note_x, note_y,
              note, ha="center", fontsize=6.8, color="#315A75", zorder=35)
    # Centerline and soffit datum.
    ax.plot([0, 0], [min(section["bottom_left"], section["bottom_right"]) - 1200,
                    max(deck_left, deck_right) + 700], color="#B22E2E", ls=(0, (6, 4)), lw=.8, zorder=15)
    _halo(ax, 0, max(deck_left, deck_right) + 520, "\u6865\u9762\u4e2d\u5fc3\u7ebf CL", ha="center", va="bottom",
          fontsize=8, color="#8B2424", zorder=35)
    ax.plot([section["left"] - 250, section["right"] + 250],
            [section["bottom_left"], section["bottom_right"]], color="#315A75", ls=(0, (5, 3)), lw=.8, zorder=15)
    right_rail_x = scenario.gauge_truth_mm / 2.0
    depth_x = max(W + 2500.0, right_rail_x + 6800.0)
    datum_left = right_rail_x + 2800.0
    datum_right = depth_x - 2400.0
    if datum_left >= datum_right:
        raise AssertionError(f"no clear datum bay between rail and depth dimension in {scenario.code}")
    datum_x = (datum_left + datum_right) / 2.0
    datum_y = section["bottom_right"] + 350 if scenario.code == "D06_SLOPED_ASYM_CONFLICT" else section["bottom_right"] - 250
    _halo(ax, datum_x, datum_y,
          "\u7bb1\u6881\u5e95\u9762\u6807\u9ad8 \u00b10 / soffit datum", ha="center", fontsize=7.4, color="#315A75", zorder=35)
    _halo(ax, scenario.offset_mm + 200, (section["inner_top_left"] + section["inner_top_right"]) / 2 - 70,
          "\u7bb1\u6881\u5185\u8154 / box-girder void", ha="center", va="top", fontsize=7.5, color="#53616C", zorder=35)
    _halo(ax, section["inner_left"] + 1000, section["inner_top_left"] - 270,
          "\u5012\u89d2 / haunch", fontsize=7, color="#3B4A55", zorder=35)
    if scenario.code in {"D05_UNIT_TRAP_MM_M", "D06_SLOPED_ASYM_CONFLICT"}:
        asphalt_x = -W * .36 if scenario.code == "D05_UNIT_TRAP_MM_M" else -W * .34
        asphalt_y = slope * asphalt_x + (350 if scenario.code == "D06_SLOPED_ASYM_CONFLICT" else 210)
    else:
        asphalt_x = section["left"] + (4500 if scenario.code in {
            "D03_CONFLICT_HIDDEN_BARRIER", "D04_CONFIRMED_ZERO_VS_UNSPECIFIED"} else 3500)
        asphalt_y = max(deck_left, deck_right) + 150
    _halo(ax, asphalt_x, asphalt_y, "\u6ca5\u9752\u94fa\u88c5 / asphalt",
          ha="center", va="bottom", fontsize=7.0, zorder=35)
    # HN200 rails are mounted flush to the linearly sloped soffit.
    def soffit_at(x: float) -> float:
        x0, x1 = section["outer_left_bottom"], section["outer_right_bottom"]
        ratio = (float(x) - x0) / (x1 - x0)
        ratio = max(0.0, min(1.0, ratio))
        return section["bottom_left"] + ratio * (section["bottom_right"] - section["bottom_left"])

    rail_xs = (-scenario.gauge_truth_mm / 2, scenario.gauge_truth_mm / 2)
    rail_soffits = [soffit_at(x) for x in rail_xs]
    for x, rail_soffit in zip(rail_xs, rail_soffits):
        _draw_rail(ax, x, rail_soffit, "HN200 \u540a\u8f68 / hanging rail")
    ax._m2_rail_boxes = [
        (x - 210.0, soffit - 625.0, x + 210.0, soffit + 200.0)
        for x, soffit in zip(rail_xs, rail_soffits)
    ]
    # Keep the gauge dimension on its own lower drafting band.  The rail
    # callout halos end near ``soffit - 760`` and the dimension text now has
    # well over 80 px of clear white space below them on the 2400 px sheet.
    gauge_band_drop = (2500 if scenario.code in {
        "D01_CONSISTENT_SINGLEBOX", "D02_CONFLICT_RAIL_GAUGE"}
        else 2800 if scenario.code in {"D05_UNIT_TRAP_MM_M", "D06_SLOPED_ASYM_CONFLICT"}
        else 2600)
    gauge_y = min(rail_soffits) - gauge_band_drop
    gauge_label_offset = 240.0 if scenario.code in {
        "D01_CONSISTENT_SINGLEBOX", "D02_CONFLICT_RAIL_GAUGE"} else 40.0
    _dim_horizontal(ax, -scenario.gauge_truth_mm / 2, scenario.gauge_truth_mm / 2, gauge_y,
                    f"\u8f68\u8ddd / gauge {scenario.gauge_truth_mm:,.0f} mm",
                    ref_y1=min(rail_soffits) - 760, ref_y2=min(rail_soffits) - 760,
                    label_offset=gauge_label_offset)
    width_y = (max(deck_left, deck_right) + scenario.sound_barrier_mm + 1150
               if scenario.sound_barrier_mm > 0 else max(deck_left, deck_right) + 1950)
    _dim_horizontal(ax, -W, W, width_y, f"\u6865\u9762\u5bbd\u5ea6 / width {scenario.width_truth_mm:,.0f} mm",
                    ref_y1=max(deck_left, deck_right) + 120, ref_y2=max(deck_left, deck_right) + 120,
                    label_offset=260.0)
    _dim_vertical(ax, depth_x, section["top_right"], section["bottom_right"],
                  f"\u6881\u9ad8 / depth {scenario.depth_truth_mm:,.0f} mm")
    ax._m2_dimension_arrow_points = [
        (-W, width_y, "width left"),
        (W, width_y, "width right"),
        (depth_x, section["top_right"], "depth top"),
        (depth_x, section["bottom_right"], "depth bottom"),
        (-scenario.gauge_truth_mm / 2, gauge_y, "gauge left"),
        (scenario.gauge_truth_mm / 2, gauge_y, "gauge right"),
    ]
    if scenario.sound_barrier_mm > 0:
        barrier_dim_x = W + 2200.0
        ax._m2_dimension_arrow_points.extend([
            (barrier_dim_x, deck_right + scenario.sound_barrier_mm + 70.0, "barrier top"),
            (barrier_dim_x, deck_right + 70.0, "barrier bottom"),
        ])
    if abs(scenario.slope_pct) > 1e-9:
        x0, x1 = W * .25, W * .70
        y0, y1 = slope * x0 + 520, slope * x1 + 520
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="->", color="#8B2424", lw=1.4))
        _halo(ax, (x0 + x1) / 2, max(y0, y1) + 300,
              f"\u6a2a\u5761 / crossfall {scenario.slope_pct:+.1f}%", ha="center", fontsize=7.8, color="#8B2424", zorder=36)
    if abs(scenario.offset_mm) > 1e-9:
        offset_y = gauge_y - 500
        ax.annotate("", xy=(scenario.offset_mm, offset_y),
                     xytext=(0, offset_y),
                    arrowprops=dict(arrowstyle="<->", color="#8B2424", lw=1.0))
        _halo(ax, scenario.offset_mm / 2, offset_y - 430,
              f"\u504f\u5fc3 {scenario.offset_mm:+.0f} mm", ha="center", fontsize=7.8, color="#8B2424", zorder=36)
    # Intact four-border title block with transparent text inside every cell.
    title_id = "BRG-" + scenario.code.split("_", 1)[0]
    block_x = W - 7600
    block_y = gauge_y - 900
    block_w, block_h = 10500, 820
    ax.add_patch(Rectangle((block_x, block_y), block_w, block_h,
                           facecolor="white", edgecolor="#1D2A33", linewidth=1.3, zorder=60))
    for x in (block_x + 4000, block_x + 7000):
        ax.plot([x, x], [block_y, block_y + block_h], color="#1D2A33", lw=.8, zorder=61)
    ax.plot([block_x, block_x + block_w], [block_y + 360, block_y + 360], color="#1D2A33", lw=.8, zorder=61)
    # Keep the type cell single-line so its glyphs cannot cross the title-block
    # divider.  The full eccentricity is carried by the adjacent OFFSET cell.
    type_text = "BOX GIRDER"
    title_kw = dict(ha="center", va="center", color="#101820", fontfamily="Microsoft YaHei", zorder=62)
    ax.text(block_x + 2000, block_y + 540, title_id, fontsize=5.2, **title_kw)
    ax.text(block_x + 2000, block_y + 170, type_text, fontsize=4.8, **title_kw)
    ax.text(block_x + 5500, block_y + 540, "SCALE 1:100", fontsize=5.2, **title_kw)
    ax.text(block_x + 5500, block_y + 170, "UNITS mm", fontsize=5.2, **title_kw)
    ax.text(block_x + 8750, block_y + 540, f"SLOPE {scenario.slope_pct:+.1f}%", fontsize=5.2, **title_kw)
    ax.text(block_x + 8750, block_y + 170, f"OFFSET {scenario.offset_mm:+.0f} mm", fontsize=4.8, **title_kw)
    frame_x = -W - 3000
    barrier_top = (deck_right + 70 + scenario.sound_barrier_mm + 140
                   if scenario.sound_barrier_mm > 0 else -np.inf)
    frame_top = width_y + 1250.0
    min_label_y = min(
        min(rail_soffits) - 900.0,
        gauge_y + gauge_label_offset,
        block_y,
    )
    if abs(scenario.offset_mm) > 1e-9:
        min_label_y = min(min_label_y, offset_y - 430.0)
    frame_bottom = min(block_y, min_label_y) - 700.0
    frame_right = max(depth_x + 4600.0, W + 6800.0)
    frame_y = frame_bottom
    frame_w, frame_h = frame_right - frame_x, frame_top - frame_y
    ax.add_patch(Rectangle((frame_x, frame_y), frame_w, frame_h, fill=False,
                           edgecolor="#1D2A33", linewidth=1.1, zorder=55))
    ax.set_xlim(frame_x, frame_right)
    ax.set_ylim(frame_y, frame_top)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")
    fig.subplots_adjust(left=0, right=1, bottom=0, top=1)
    fig.canvas.draw()
    ax._m2_frame_data = (frame_x, frame_y, frame_right, frame_top)
    ax._m2_width_dimension = (-W, W, width_y)
    ax._m2_sound_barrier_top = barrier_top if scenario.sound_barrier_mm > 0 else None
    _assert_callout_bboxes_do_not_overlap(fig, ax, padding_px=4.0)
    fig.savefig(path, dpi=300, facecolor="white")
    plt.close(fig)
    return {"code": scenario.code, "title_id": title_id, "path": str(path),
            "sha256": _sha(path), "width_px": 2400, "height_px": 1320,
            "engineering_release": False}


def generate_drawings(output_dir: Path | str) -> list[dict[str, Any]]:
    out = Path(output_dir)
    rows = [draw_scenario(s, out / f"{s.code}.png") for s in SCENARIOS]
    digests = [r["sha256"] for r in rows]
    if len(set(digests)) != len(digests):
        raise AssertionError("drawing PNG SHA-256 digests are not unique")
    if rows[0]["sha256"] == rows[1]["sha256"]:
        raise AssertionError("D01 and D02 are identical")
    return rows


def write_drawing_audit(path: Path | str, rows: list[dict[str, Any]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["code", "title_id", "path", "sha256", "width_px", "height_px", "verdict",
              "source_extraction", "conflict_detected", "clarification_questions", "engineering_release"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\r\n",
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


__all__ = ["ENGINEERING_RELEASE", "SCENARIOS", "DrawingScenario", "draw_scenario", "generate_drawings",
           "write_drawing_audit"]
