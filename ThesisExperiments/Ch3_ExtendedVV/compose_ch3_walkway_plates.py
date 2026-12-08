# -*- coding: utf-8 -*-
"""
Compose 4 publication-grade 600 DPI ANSYS 18.0 contour plates explicitly showcasing
ALL 29 SHELL181 walkway & stair deck plates (smart white-margin cropping + SimSun/Times captions).
"""
from __future__ import annotations

from pathlib import Path
import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

RAW_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV\m2_walkway_contours")
SOLID_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch4_CadSubmodelAndAgent\solid186_contours")
OUT_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV\figures")

mpl.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["SimSun", "Times New Roman", "DejaVu Sans"],
    "axes.unicode_minus": False,
})


def load_clean_ansys(path: Path, trim_bottom_title_frac: float = 0.048,
                     pad_px: int = 12) -> np.ndarray:
    """Trim noisy raw English ANSYS bottom title bar & outer blank whitespace cleanly."""
    im = Image.open(path).convert("RGB")
    arr = np.asarray(im)
    h, w, _ = arr.shape
    # Trim bottom ANSYS English title strip if present
    if trim_bottom_title_frac > 0:
        arr = arr[:int(h * (1.0 - trim_bottom_title_frac)), :, :]
    # Auto-tight-crop outer white background (preserve colorbar on right!)
    mask = np.any(arr < 246, axis=2)
    ys, xs = np.where(mask)
    if len(ys) > 0 and len(xs) > 0:
        y0 = max(0, int(ys.min()) - pad_px)
        y1 = min(arr.shape[0], int(ys.max()) + pad_px)
        x0 = max(0, int(xs.min()) - pad_px)
        x1 = min(arr.shape[1], int(xs.max()) + pad_px)
        arr = arr[y0:y1, x0:x1, :]
    return arr


def draw_panel(ax, img_arr: np.ndarray, cap: str, badge: str = "") -> None:
    ax.imshow(img_arr)
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(True)
        sp.set_linewidth(0.65)
        sp.set_color("#CBD5E1")
    ax.set_xlabel(cap, fontsize=7.6, labelpad=3.5, color="#111111")
    if badge:
        ax.text(
            0.018, 0.965, badge,
            transform=ax.transAxes,
            ha="left", va="top",
            fontsize=6.5,
            color="#0F172A",
            bbox=dict(boxstyle="square,pad=0.22", facecolor="white", edgecolor="#94A3B8", lw=0.55, alpha=0.92),
        )


def build_fig3_1_hybrid_model() -> Path:
    """1+2 Asymmetric plate: Top full-width 3D hybrid model (uniform cyan BEAM188 + 29 SHELL181 plates);
    Bottom-left P35+P18+P17+P11 zoom; Bottom-right P16 630x630mm hatch cutout zoom."""
    fig = plt.figure(figsize=(7.20, 5.20), dpi=300)
    fig.patch.set_facecolor("white")

    ax_a = fig.add_axes([0.03, 0.515, 0.94, 0.460])
    ax_b = fig.add_axes([0.03, 0.048, 0.455, 0.405])
    ax_c = fig.add_axes([0.515, 0.048, 0.455, 0.405])

    draw_panel(
        ax_a,
        load_clean_ansys(RAW_DIR / "M2_BASE_00.png", pad_px=20),
        "(a) 整车 BEAM188 空间桁架与 29 块显式 SHELL181 防滑走道铺板混合有限元模型",
        badge="BEAM188 主桁架: 4,758 梁单元\nSHELL181 走道板: 29 块 / 7,021 壳单元",
    )
    draw_panel(
        ax_b,
        load_clean_ansys(RAW_DIR / "M2_BASE_01.png", pad_px=24),
        "(b) 中跨走道板（P35）、起步板（P18）及斜梯网格放大",
    )
    draw_panel(
        ax_c,
        load_clean_ansys(RAW_DIR / "M2_BASE_02.png", pad_px=28),
        "(c) 端塔顶 P16 检修口平台（630×630 mm 开口）放大",
    )

    out_p = OUT_DIR / "fig3_1_beam_shell_model_plates.png"
    fig.savefig(out_p, dpi=600)
    plt.close(fig)
    print(f"SAVED -> {out_p.name}")
    return out_p


def build_2x2_plate(out_name: str, items: list[tuple[Path, str, str, float]]) -> Path:
    fig = plt.figure(figsize=(7.20, 5.15), dpi=300)
    fig.patch.set_facecolor("white")
    positions = [
        [0.025, 0.535, 0.462, 0.440],
        [0.513, 0.535, 0.462, 0.440],
        [0.025, 0.048, 0.462, 0.440],
        [0.513, 0.048, 0.462, 0.440],
    ]
    for (img_p, cap, badge, trim_f), pos in zip(items, positions):
        ax = fig.add_axes(pos)
        draw_panel(ax, load_clean_ansys(img_p, trim_bottom_title_frac=trim_f), cap, badge=badge)
    out_p = OUT_DIR / out_name
    fig.savefig(out_p, dpi=600)
    plt.close(fig)
    print(f"SAVED -> {out_p.name}")
    return out_p


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Plate 1: Fig 3-1 Hybrid Model + 29 Explicit SHELL181 Walkway Plates
    build_fig3_1_hybrid_model()

    # Plate 2: Fig 3-4 M2 Static + Explicit Walkway Stepping + SOLID186 Submodel
    build_2x2_plate(
        "fig3_4_static_walkway_solid186_contours.png",
        [
            (RAW_DIR / "M2_BASE_03.png", "(a) 工况II整车合位移云图（含 29 块走道铺板）", "合位移 DMX = 25.45 mm (uy = 15.20 mm)", 0.048),
            (RAW_DIR / "M2_BASE_04.png", "(b) 工况II主桁架与 29 块走道板组合应力云图", "单元峰值 111.46 MPa (节点外推 115.10)", 0.048),
            (RAW_DIR / "M2_BASE_06.png", "(c) 工况VII 3.5 kN 踩踏 P35/P17 走道铺板凹坑云图", "P17 162.56 / P35 157.94 MPa (外推 174.01)", 0.048),
            (SOLID_DIR / "solid186_weldtoe_zoom_seqv.png", "(d) 折线焊接节点 SOLID186 焊趾热点局部云图", "IIW 外推拉侧热点 173.38 MPa (Khs = 3.30)", 0.0),
        ],
    )

    # Plate 3: Fig 3-10 P16 Hatch-Cutout Corner LC8 Before vs After Sub-Beam Reinforcement
    build_2x2_plate(
        "fig3_10_p16_lc8_contours.png",
        [
            (RAW_DIR / "M2_P16_ORIG_00.png", "(a) 原构造（无次梁）P16 开口角点等效应力云图", "形心 302.24 MPa (外推 379.37 MPa · 超限)", 0.048),
            (RAW_DIR / "M2_P16_REINF_00.png", "(b) 增设 50×50×4 次梁后 P16 等效应力云图", "形心 68.74 MPa (-77.3% · 次梁清晰可见)", 0.048),
            (RAW_DIR / "M2_P16_ORIG_01.png", "(c) 原构造 P16 悬挑角点竖向变形云图（放大 8×）", "相对角点下沉 wrel = 31.03 mm (严重翘曲)", 0.048),
            (RAW_DIR / "M2_P16_REINF_01.png", "(d) 增设次梁后 P16 平台竖向变形云图（放大 8×）", "相对角点下沉 wrel = 0.56 mm (-98.2%)", 0.048),
        ],
    )

    # Plate 4: Fig 3-11 Prestressed Modes 1-3 + LC1 Stress (ALL with 29 Walkway Plates!)
    build_2x2_plate(
        "fig3_11_modal_fatigue_29plates_contours.png",
        [
            (RAW_DIR / "M2_BASE_08.png", "(a) 一阶预应力振型（含 29 块走道板，f1 = 1.271 Hz）", "f1 = 1.271 Hz (整体横向摆动)", 0.048),
            (RAW_DIR / "M2_BASE_09.png", "(b) 二阶预应力振型（含 29 块走道板，f2 = 1.381 Hz）", "f2 = 1.381 Hz (弯扭耦合模态)", 0.048),
            (RAW_DIR / "M2_BASE_10.png", "(c) 三阶预应力振型（含 29 块走道板，f3 = 2.238 Hz）", "f3 = 2.238 Hz (主跨竖向弯曲)", 0.048),
            (RAW_DIR / "M2_BASE_07.png", "(d) 工况I满载主桁架与走道铺板应力云图（疲劳上限）", "LC1 单元峰值 85.37 MPa (节点外推 86.40)", 0.048),
        ],
    )


if __name__ == "__main__":
    main()
