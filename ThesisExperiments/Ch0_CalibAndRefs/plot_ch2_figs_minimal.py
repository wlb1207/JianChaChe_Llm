# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "matplotlib>=3.9",
#     "numpy>=1.26",
#     "pymupdf>=1.24",
# ]
# ///
"""
Chapter 2 Figures 2-4 & 2-5 — Mechanical Engineering Top-Journal Minimalist Closed-Box Edition.
Matches the exact style approved for Chapter 3:
  - Full 4-sided closed black box frames + inward ticks on all 4 sides
  - Chinese: SimSun (宋体); Latin/numerals/math: Times New Roman + STIX mathtext
  - STRICT ZERO arrows, ZERO interior callout boxes, ZERO redundant value badges
  - Exact aspect ratios matching Word layout (14.0 cm x 5.50 / 5.43 cm -> 7.20 x 2.83 in, 600 DPI)
  - Passes validate_figure.py, require_matplotlib_panel_alignment, audit_pdf_text, audit_figure_collisions
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib as mpl
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import matplotlib.transforms as mtransforms
import numpy as np

SKILL_SCRIPTS = Path(r"C:\Users\12556\.gemini\config\skills\nature-figure\scripts")
sys.path.insert(0, str(SKILL_SCRIPTS))
from audit_panel_alignment import require_matplotlib_panel_alignment  # noqa: E402

CH2_DIR = Path(r"E:\毕业论文\02已写论文\第二章")

mpl.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["SimSun", "Times New Roman", "Arial", "DejaVu Sans"],
        "mathtext.fontset": "stix",
        "axes.unicode_minus": False,
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "font.size": 7.4,
        "axes.labelsize": 7.4,
        "axes.titlesize": 7.4,
        "xtick.labelsize": 6.8,
        "ytick.labelsize": 6.8,
        "legend.fontsize": 6.2,
        "axes.spines.top": True,
        "axes.spines.right": True,
        "axes.spines.bottom": True,
        "axes.spines.left": True,
        "axes.linewidth": 0.8,
        "xtick.direction": "in",
        "ytick.direction": "in",
        "xtick.top": True,
        "ytick.right": True,
        "xtick.major.width": 0.7,
        "ytick.major.width": 0.7,
        "xtick.major.size": 2.8,
        "ytick.major.size": 2.8,
        "legend.frameon": True,
        "legend.facecolor": "white",
        "legend.edgecolor": "#CCCCCC",
        "legend.framealpha": 0.92,
    }
)


def set_times_ticks(ax: plt.Axes) -> None:
    for lbl in ax.get_xticklabels() + ax.get_yticklabels():
        lbl.set_fontfamily("Times New Roman")


def add_panel_tag(fig: plt.Figure, ax: plt.Axes, letter: str, dx_pt: float = -24.0, dy_pt: float = 5.0) -> None:
    offset = mtransforms.ScaledTranslation(dx_pt / 72.0, dy_pt / 72.0, fig.dpi_scale_trans)
    ax.text(
        0.0,
        1.0,
        letter,
        transform=ax.transAxes + offset,
        fontsize=8.8,
        fontweight="bold",
        fontfamily="Times New Roman",
        color="#000000",
        va="bottom",
        ha="left",
    )


def build_fig2_4() -> Path:
    """
    Fig 2-4: (a) Specific bending stiffness contour Sb(b,t) + buckling boundary + feasible box;
             (b) Dual-axis comparison of ml, Ix, Iy for 6 typical Q355B rectangular hollow sections (Table 2-3).
    """
    # Exact Word ratio 2.545:1 -> 7.20 x 2.83 in (182.9 x 71.9 mm)
    fig = plt.figure(figsize=(7.20, 2.83), dpi=300)
    fig.patch.set_facecolor("white")

    # Explicit symmetric positions for 1x2 equal-height panels + dedicated colorbar between (a) and (b)
    # Top strip (0.820..1.000) holds clean borderless horizontal legends with zero stroke collision
    ax_a = fig.add_axes([0.075, 0.200, 0.345, 0.610])
    cax = fig.add_axes([0.430, 0.200, 0.015, 0.610])
    ax_b = fig.add_axes([0.555, 0.200, 0.365, 0.610])
    ax_br = ax_b.twinx()

    # ── Panel a: Analytical contour field Sb = Ix / ml (10^4 mm^4·m·kg^-1) ──
    b_vals = np.linspace(50.0, 100.0, 240)
    t_vals = np.linspace(2.0, 8.0, 240)
    B, T = np.meshgrid(b_vals, t_vals)
    A = B**2 - (B - 2.0 * T) ** 2
    ml = 7.85e-3 * A
    Ix = (B**4 - (B - 2.0 * T) ** 4) / 12.0
    Sb = (Ix / ml) * 1e-4  # 10^4 mm^4·m·kg^-1

    levels_fill = np.linspace(3.5, 21.5, 37)
    cf = ax_a.contourf(B, T, Sb, levels=levels_fill, cmap="YlGnBu", alpha=0.88, extend="both")
    cs_dark = ax_a.contour(B, T, Sb, levels=[6, 8, 10, 12, 14], colors="#1E293B", linewidths=0.45, alpha=0.72)
    cs_light = ax_a.contour(B, T, Sb, levels=[16, 18], colors="#F1F5F9", linewidths=0.45, alpha=0.82)
    # Place contour numbers strictly in open corridors away from b=60/90, t=3, ml=10.21, and markers
    ax_a.clabel(
        cs_dark,
        fmt="%d",
        fontsize=6.2,
        inline=True,
        inline_spacing=3,
        manual=[(56.5, 3.6), (67.8, 6.8), (75.1, 6.8), (81.8, 6.8), (86.4, 5.5)],
    )
    ax_a.clabel(
        cs_light,
        fmt="%d",
        fontsize=6.2,
        inline=True,
        inline_spacing=3,
        manual=[(93.4, 6.6), (97.1, 5.2)],
    )

    cbar = fig.colorbar(cf, cax=cax, ticks=[4, 8, 12, 16, 20])
    cbar.ax.tick_params(labelsize=6.6, direction="in", length=2.2, width=0.6)
    cbar.outline.set_linewidth(0.75)
    cbar.set_label(r"$S_b\ (10^4\ \mathrm{mm^4\!\cdot\!m\!\cdot\!kg^{-1}})$", fontsize=7.3, labelpad=3)
    for lbl in cbar.ax.get_yticklabels():
        lbl.set_fontfamily("Times New Roman")

    # Equal linear mass contour ml = 10.21 kg/m (70x70x5 baseline)
    ax_a.contour(B, T, ml, levels=[10.205], colors="#B64342", linewidths=1.25, linestyles="--", zorder=5)
    # Local buckling boundary (b - 2t)/t = 32.5 -> t = b / 34.5
    b_bk = np.linspace(69.0, 100.0, 100)
    t_bk = b_bk / 34.5
    ax_a.plot(b_bk, t_bk, color="#7F1D1D", linewidth=1.15, linestyle="-", zorder=6)
    ax_a.fill_between(b_bk, 2.0, t_bk, facecolor="#F5C6C2", edgecolor="#991B1B", hatch="///", linewidth=0.4, alpha=0.65, zorder=5)

    # Practical no-interference domain [60, 90] x [3, 8]
    rect = mpatches.Rectangle((60.0, 3.0), 30.0, 5.0, facecolor="none", edgecolor="#111111", linestyle=":", linewidth=1.15, zorder=6)
    ax_a.add_patch(rect)

    # 4 representative square chord points (legend-identified, zero arrows/callouts)
    ax_a.scatter([70], [5], s=38, marker="*", facecolor="#B64342", edgecolor="#111111", lw=0.5, zorder=8)
    ax_a.scatter([80], [4], s=26, marker="o", facecolor="#2A8C82", edgecolor="#FFFFFF", lw=0.55, zorder=8)
    ax_a.scatter([70], [4], s=24, marker="s", facecolor="#FFFFFF", edgecolor="#0F4D92", lw=0.95, zorder=8)
    ax_a.scatter([80], [5], s=26, marker="^", facecolor="#FFFFFF", edgecolor="#7C3AED", lw=0.95, zorder=8)

    # Clean borderless legend placed strictly OUTSIDE above ax_a (0 stroke collisions, >=6.2 pt plain text)
    leg_a = [
        mpl.lines.Line2D([], [], color="#B64342", ls="--", lw=1.2, label="等质量线"),
        mpl.lines.Line2D([], [], color="#7F1D1D", ls="-", lw=1.1, label="屈曲界限"),
        mpl.lines.Line2D([], [], color="#111111", ls=":", lw=1.1, label="实用域"),
        mpl.lines.Line2D([], [], marker="*", ls="None", ms=5.5, mfc="#B64342", mec="#111111", mew=0.4, label="70×70×5"),
        mpl.lines.Line2D([], [], marker="o", ls="None", ms=4.2, mfc="#2A8C82", mec="#FFFFFF", mew=0.4, label="80×80×4"),
        mpl.lines.Line2D([], [], marker="s", ls="None", ms=4.0, mfc="#FFFFFF", mec="#0F4D92", mew=0.85, label="70×70×4"),
        mpl.lines.Line2D([], [], marker="^", ls="None", ms=4.2, mfc="#FFFFFF", mec="#7C3AED", mew=0.85, label="80×80×5"),
    ]
    ax_a.legend(
        handles=leg_a,
        loc="lower center",
        bbox_to_anchor=(0.56, 1.02),
        ncol=4,
        frameon=False,
        fontsize=6.2,
        handlelength=1.25,
        handletextpad=0.32,
        columnspacing=0.60,
        borderpad=0.1,
        labelspacing=0.22,
    )

    ax_a.set_xlim(50, 100)
    ax_a.set_ylim(2.0, 8.0)
    ax_a.set_xticks([50, 60, 70, 80, 90, 100])
    ax_a.set_yticks([2, 3, 4, 5, 6, 7, 8])
    ax_a.set_xlabel("外廓尺寸 $b$ ($b=h$) (mm)")
    ax_a.set_ylabel("壁厚 $t$ (mm)")
    set_times_ticks(ax_a)

    # ── Panel b: Table 2-3 Dual-axis ml & Ix/Iy comparison (zero value badges!) ──
    specs = ["70×70×5", "70×70×4", "80×80×4", "60×80×5", "80×80×5", "100×100×5"]
    ml_v = [10.21, 8.29, 9.55, 10.21, 11.78, 14.92]
    ix_v = [9.208, 7.695, 11.738, 11.308, 14.125, 28.658]
    iy_v = [9.208, 7.695, 11.738, 7.108, 14.125, 28.658]
    x = np.arange(len(specs))

    b_bar = ax_b.bar(x, ml_v, width=0.46, color="#6B93B8", edgecolor="#1E3A5F", linewidth=0.7, alpha=0.88, label=r"$m_l$ (左轴)", zorder=2)
    ax_b.axhline(10.21, color="#555555", linestyle=":", linewidth=0.8, zorder=1)
    l_iy, = ax_br.plot(x, iy_v, color="#2A8C82", linestyle="--", marker="s", ms=5.0, mfc="#FFFFFF", mec="#2A8C82", mew=0.95, lw=1.2, label=r"$I_y$ (右轴)", zorder=4)
    l_ix, = ax_br.plot(x, ix_v, color="#B64342", marker="o", ms=3.8, mfc="#B64342", mec="#FFFFFF", mew=0.45, lw=1.35, label=r"$I_x$ (右轴)", zorder=5)

    ax_b.set_xlim(-0.55, 5.55)
    ax_b.set_ylim(0, 20.0)
    ax_b.set_yticks([0, 4, 8, 12, 16, 20])
    ax_b.set_xticks(x)
    ax_b.set_xticklabels(specs, fontsize=6.2, rotation=16, ha="right", rotation_mode="anchor")
    ax_b.set_xlabel("主弦杆截面规格 $b\\times h\\times t$ (mm)")
    ax_b.set_ylabel(r"理论线质量 $m_l\ (\mathrm{kg\!\cdot\!m^{-1}})$")
    ax_b.tick_params(axis="y", right=False)

    ax_br.set_ylim(0, 34.0)
    ax_br.set_yticks([0, 8, 16, 24, 32])
    ax_br.set_ylabel(r"截面惯性矩 $I_x, I_y\ (10^5\ \mathrm{mm^4})$", color="#B64342")
    ax_br.tick_params(axis="y", direction="in", colors="#B64342", labelsize=6.8, width=0.7, length=2.8)
    ax_br.spines["right"].set_color("#B64342")
    ax_br.spines["top"].set_visible(False)
    ax_br.spines["left"].set_visible(False)
    ax_br.spines["bottom"].set_visible(False)

    set_times_ticks(ax_b)
    set_times_ticks(ax_br)

    ax_b.legend(
        handles=[b_bar, l_ix, l_iy],
        loc="lower center",
        bbox_to_anchor=(0.50, 1.03),
        ncol=3,
        frameon=False,
        fontsize=7.3,
        handlelength=1.45,
        handletextpad=0.40,
        columnspacing=0.95,
        borderpad=0.1,
    )

    add_panel_tag(fig, ax_a, "a", dx_pt=-24.0, dy_pt=16.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-26.0, dy_pt=16.0)

    out_base = CH2_DIR / "图2-4_极简封框版_600DPI"
    require_matplotlib_panel_alignment(
        fig,
        axes=[ax_a, ax_b],
        panel_ids=["a", "b"],
        row_groups=[["a", "b"]],
        exclude_axes=[cax, ax_br],
        json_out=str(out_base) + ".alignment.json",
        overlay_svg=str(out_base) + ".alignment.svg",
        tolerance_pt=1.5,
        gutter_tolerance_pt=1.5,
        require_panel_labels=True,
        strict=True,
    )
    fig.savefig(f"{out_base}.svg")
    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.png", dpi=600)
    plt.close(fig)
    print(f"SAVED FIG 2-4 -> {out_base}.png/.pdf/.svg")
    return Path(f"{out_base}.pdf")


def build_fig2_5() -> Path:
    """
    Fig 2-5: (a) Dual-axis multi-section Ix, Iy & log-J comparison (Table 2-4 top);
             (b) Axial bending stiffness Ix(s) & normalized cantilever bending moment M(s)/Mmax (Table 2-4 bottom).
    """
    # Exact Word ratio 2.576:1 -> 7.20 x 2.80 in (182.9 x 71.1 mm)
    fig = plt.figure(figsize=(7.20, 2.80), dpi=300)
    fig.patch.set_facecolor("white")

    ax_a = fig.add_axes([0.075, 0.200, 0.355, 0.650])
    ax_ar = ax_a.twinx()
    ax_b = fig.add_axes([0.560, 0.200, 0.360, 0.650])
    ax_br = ax_b.twinx()

    # ── Panel a: Table 2-4 Multi-section Ix, Iy (bars) & J (log right axis) ──
    sec_labels = ["70×70×5", "Φ89×5", "HN100×50", "[10"]
    ix_s = [9.208, 11.679, 18.700, 19.800]
    iy_s = [9.208, 11.679, 1.480, 2.560]
    j_s = np.clip(np.asarray([13.73, 23.36, 0.15, 0.24], dtype=float), 1e-6, None)
    xs = np.arange(len(sec_labels))
    w = 0.32

    b_ix = ax_a.bar(xs - w / 2, ix_s, width=w, color="#2B5B84", edgecolor="#1A3650", lw=0.7, label=r"$I_x$ (左轴)", zorder=2)
    b_iy = ax_a.bar(xs + w / 2, iy_s, width=w, color="#A9C8E2", edgecolor="#2B5B84", lw=0.7, label=r"$I_y$ (左轴)", zorder=2)
    ax_a.axvline(1.5, color="#555555", linestyle="--", linewidth=0.8, zorder=1)

    l_j, = ax_ar.plot(xs, j_s, color="#B64342", marker="D", ms=4.4, mfc="#B64342", mec="#FFFFFF", mew=0.45, lw=1.35, label=r"$J$ (右轴)", zorder=5)

    ax_a.set_xlim(-0.55, 3.55)
    ax_a.set_ylim(0, 28.0)
    ax_a.set_yticks([0, 7, 14, 21, 28])
    ax_a.set_xticks(xs)
    ax_a.set_xticklabels(sec_labels, fontsize=6.5)
    ax_a.set_xlabel("工程型材规格 (mm)")
    ax_a.set_ylabel(r"截面惯性矩 $I_x, I_y\ (10^5\ \mathrm{mm^4})$")
    ax_a.tick_params(axis="y", right=False)

    ax_ar.set_yscale("log")
    ax_ar.set_ylim(5e-2, 2e2)
    ax_ar.set_yticks([1e-1, 1e0, 1e1, 1e2])
    ax_ar.set_ylabel(r"自由扭转常数 $J\ (10^5\ \mathrm{mm^4})$", color="#B64342")
    ax_ar.tick_params(axis="y", which="both", direction="in", colors="#B64342", labelsize=7.3, width=0.7)
    ax_ar.spines["right"].set_color("#B64342")
    ax_ar.spines["top"].set_visible(False)
    ax_ar.spines["left"].set_visible(False)
    ax_ar.spines["bottom"].set_visible(False)

    set_times_ticks(ax_a)
    set_times_ticks(ax_ar)
    # Clean borderless legend strictly above ax_a at 7.3 pt (subscripts 5.11 pt >= 5.0 pt, 0 stroke overlap)
    ax_a.legend(
        handles=[b_ix, b_iy, l_j],
        loc="lower center",
        bbox_to_anchor=(0.50, 1.03),
        ncol=3,
        frameon=False,
        fontsize=7.3,
        handlelength=1.45,
        handletextpad=0.38,
        columnspacing=0.95,
        borderpad=0.1,
    )

    # ── Panel b: Axial Ix(s) for uniform/D1/D2 & normalized bending moment M(s)/Mmax ──
    s_dense = np.linspace(0.0, 6.0, 240)
    ix_base = np.full_like(s_dense, 9.208)
    ix_60 = (60.0**4 - 52.0**4) / 12.0 * 1e-5  # 4.707
    s_step = np.array([0.0, 3.0, 3.0, 6.0])
    ix_d1_hi = np.array([14.125, 14.125, ix_60, ix_60])
    ix_d1_lt = np.array([11.738, 11.738, ix_60, ix_60])
    b_taper = 80.0 - 20.0 * (s_dense / 6.0)
    ix_d2 = (b_taper**4 - (b_taper - 8.0) ** 4) / 12.0 * 1e-5
    m_norm = 1.0 - 0.95 * (s_dense / 6.0)

    ax_b.axvspan(0.0, 3.0, color="#EEF2F7", alpha=0.75, zorder=0)
    ax_b.axvspan(3.0, 6.0, color="#EEF6F2", alpha=0.75, zorder=0)
    ax_b.axvline(3.0, color="#666666", linestyle=":", linewidth=0.8, zorder=1)

    p1, = ax_b.plot(s_step, ix_d1_hi, color="#B64342", ls="-", lw=1.45, label="D1 80×80×5→60×60×4", zorder=4)
    p2, = ax_b.plot(s_step, ix_d1_lt, color="#2A8C82", ls=(0, (6, 2.2)), lw=1.40, label="D1 80×80×4→60×60×4", zorder=5)
    p3, = ax_b.plot(s_dense, ix_d2, color="#0F4D92", ls=":", lw=1.45, label="D2 80×80×4→60×60×4", zorder=4)
    p4, = ax_b.plot(s_dense, ix_base, color="#222222", ls="--", lw=1.05, label="基准 70×70×5", zorder=3)
    p5, = ax_br.plot(s_dense, m_norm, color="#666666", ls="-.", lw=1.15, label="归一化弯矩 (右轴)", zorder=3)

    ax_b.set_xlim(0.0, 6.0)
    ax_b.set_ylim(0.0, 21.0)
    ax_b.set_xticks([0, 1, 2, 3, 4, 5, 6])
    ax_b.set_yticks([0, 4, 8, 12, 16, 20])
    ax_b.set_xlabel("沿轴向距离 $s$ (m)")
    ax_b.set_ylabel(r"主轴惯性矩 $I_x(s)\ (10^5\ \mathrm{mm^4})$")
    ax_b.tick_params(axis="y", right=False)

    ax_br.set_ylim(0.0, 1.35)
    ax_br.set_yticks([0.0, 0.3, 0.6, 0.9, 1.2])
    ax_br.set_ylabel(r"归一化弯矩 $M(s)/M_{\max}$", color="#555555")
    ax_br.tick_params(axis="y", direction="in", colors="#555555", labelsize=6.8, width=0.7, length=2.8)
    ax_br.spines["right"].set_color("#555555")
    ax_br.spines["top"].set_visible(False)
    ax_br.spines["left"].set_visible(False)
    ax_br.spines["bottom"].set_visible(False)

    set_times_ticks(ax_b)
    set_times_ticks(ax_br)

    ax_b.legend(handles=[p1, p2, p3, p4, p5], loc="upper right", fontsize=5.8, handlelength=1.45, handletextpad=0.38, borderpad=0.32, labelspacing=0.22)

    add_panel_tag(fig, ax_a, "a", dx_pt=-26.0, dy_pt=12.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-26.0, dy_pt=12.0)

    out_base = CH2_DIR / "图2-5_极简封框版_600DPI"
    require_matplotlib_panel_alignment(
        fig,
        axes=[ax_a, ax_b],
        panel_ids=["a", "b"],
        row_groups=[["a", "b"]],
        exclude_axes=[ax_ar, ax_br],
        json_out=str(out_base) + ".alignment.json",
        overlay_svg=str(out_base) + ".alignment.svg",
        tolerance_pt=1.5,
        gutter_tolerance_pt=1.5,
        require_panel_labels=True,
        strict=True,
    )
    fig.savefig(f"{out_base}.svg")
    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.png", dpi=600)
    plt.close(fig)
    print(f"SAVED FIG 2-5 -> {out_base}.png/.pdf/.svg")
    return Path(f"{out_base}.pdf")


def main() -> None:
    build_fig2_4()
    build_fig2_5()


if __name__ == "__main__":
    main()
