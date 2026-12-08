# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "matplotlib>=3.9",
#     "numpy>=1.26",
#     "pandas>=2.2",
#     "pymupdf>=1.24",
# ]
# ///
"""
Figure 3-A: Paired Decoupling of Walkway Deck Material vs Thickness (B1, N=20 real ANSYS 18.0 runs).
Style: Mechanical engineering top-journal standard — full 4-sided closed box frame, inward ticks on
all 4 sides, SimSun + Times New Roman typography, zero arrows, zero in-plot explanatory callouts.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import matplotlib.transforms as mtransforms
import pandas as pd

SKILL_SCRIPTS = Path(r"C:\Users\12556\.gemini\config\skills\nature-figure\scripts")
sys.path.insert(0, str(SKILL_SCRIPTS))
from audit_panel_alignment import require_matplotlib_panel_alignment  # noqa: E402

EXP_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ConstraintTransition")
CSV_PATH = EXP_DIR / "deck_paired_results.csv"

# Mechanical engineering top-journal typography & closed-box frame settings
mpl.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["SimSun", "Times New Roman", "Arial", "DejaVu Sans"],
        "mathtext.fontset": "stix",
        "axes.unicode_minus": False,
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "font.size": 7.5,
        "axes.labelsize": 7.5,
        "axes.titlesize": 7.5,
        "xtick.labelsize": 6.8,
        "ytick.labelsize": 6.8,
        "legend.fontsize": 6.5,
        # Strictly closed 4-sided box with inward ticks on all sides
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
        "xtick.major.size": 3.0,
        "ytick.major.size": 3.0,
        "legend.frameon": False,
    }
)

MAT_STYLE = {
    "Q355B": {"label": "Q355B", "color": "#0F4D92", "marker": "s", "ls": "-", "lw": 1.35, "zorder": 4},
    "5052-H32": {"label": "5052-H32", "color": "#2A8C82", "marker": "o", "ls": "-", "lw": 1.40, "zorder": 5},
    "5083-H116": {"label": "5083-H116", "color": "#8E44AD", "marker": "^", "ls": "--", "lw": 1.15, "zorder": 3},
    "3003": {"label": "3003", "color": "#555555", "marker": "D", "ls": ":", "lw": 1.15, "zorder": 2},
}


def add_panel_label_pt(fig: plt.Figure, ax: plt.Axes, letter: str, dx_pt: float = -22.0, dy_pt: float = 6.0) -> None:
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


def apply_times_ticks(ax: plt.Axes) -> None:
    for lbl in ax.get_xticklabels() + ax.get_yticklabels():
        lbl.set_fontfamily("Times New Roman")


def plot_series(ax: plt.Axes, sub: pd.DataFrame, xcol: str, ycol: str, st: dict) -> None:
    sub = sub.sort_values("plate_t_mm")
    ax.plot(
        sub[xcol],
        sub[ycol],
        color=st["color"],
        linestyle=st["ls"],
        linewidth=st["lw"],
        zorder=st["zorder"],
        label=st["label"],
    )
    feas = sub[sub["full_pass"] == 1]
    infeas = sub[sub["full_pass"] == 0]
    if not feas.empty:
        ax.scatter(
            feas[xcol],
            feas[ycol],
            s=22,
            marker=st["marker"],
            facecolor=st["color"],
            edgecolor=st["color"],
            linewidth=0.6,
            zorder=st["zorder"] + 2,
        )
    if not infeas.empty:
        ax.scatter(
            infeas[xcol],
            infeas[ycol],
            s=22,
            marker=st["marker"],
            facecolor="#FFFFFF",
            edgecolor=st["color"],
            linewidth=0.95,
            zorder=st["zorder"] + 2,
        )


def main() -> None:
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    assert len(df) == 20, f"Expected all 20 B1 observations, got {len(df)}"
    assert (df["ansys_err_count"] == 0).all(), "Non-zero ANSYS errors detected"

    base_pt = df[(df["plate_mat"] == "Q355B") & (df["plate_t_mm"] == 4.0)].iloc[0]

    # Double-column 183 mm = 7.20 in, clean white enclosed 1x3 grid
    fig, axes = plt.subplots(
        1,
        3,
        figsize=(7.20, 2.75),
        dpi=300,
        gridspec_kw={"wspace": 0.34, "left": 0.088, "right": 0.985, "bottom": 0.175, "top": 0.79},
    )
    fig.patch.set_facecolor("white")
    ax_a, ax_b, ax_c = axes

    # ── Panel a: Suspended mass vs deck thickness (zero arrows, zero text) ────
    for mat, st in MAT_STYLE.items():
        plot_series(ax_a, df[df["plate_mat"] == mat], "plate_t_mm", "mass_total_kg", st)
    ax_a.set_xlabel("走道板厚度 t / mm")
    ax_a.set_ylabel("悬吊主体质量 M / kg")
    ax_a.set_xlim(2.0, 8.5)
    ax_a.set_ylim(4700, 6300)
    ax_a.set_xticks([2.5, 4.0, 5.0, 6.0, 7.0, 8.0])
    ax_a.set_yticks([4800, 5100, 5400, 5700, 6000, 6300])

    # ── Panel b: Local LC7 stress utilization vs deck thickness ───────────────
    ax_b.axhline(1.0, color="#B64342", linestyle="--", linewidth=0.9, zorder=1)
    for mat, st in MAT_STYLE.items():
        plot_series(ax_b, df[df["plate_mat"] == mat], "plate_t_mm", "eta_lc7_stress", st)
    ax_b.set_xlabel("走道板厚度 t / mm")
    ax_b.set_ylabel("局部踩踏应力利用率 ησ")
    ax_b.set_xlim(2.0, 8.5)
    ax_b.set_ylim(0.15, 2.35)
    ax_b.set_xticks([2.5, 4.0, 5.0, 6.0, 7.0, 8.0])
    ax_b.set_yticks([0.2, 0.6, 1.0, 1.4, 1.8, 2.2])

    # ── Panel c: Global LC2 cantilever deflection vs local standing w_rel ─────
    ax_c.axhline(10.0, color="#B64342", linestyle="--", linewidth=0.9, zorder=1)
    ax_c.axvline(base_pt["lc2_defl_mm"], color="#0F4D92", linestyle=":", linewidth=0.85, zorder=1)
    for mat, st in MAT_STYLE.items():
        plot_series(ax_c, df[df["plate_mat"] == mat], "lc2_defl_mm", "lc7_wrel_max_mm", st)
    ax_c.set_xlabel("工况II悬臂挠度 uy / mm")
    ax_c.set_ylabel("35#板局部相对挠度 wrel / mm")
    ax_c.set_xlim(14.1, 16.05)
    ax_c.set_ylim(0.0, 36.0)
    ax_c.set_xticks([14.2, 14.6, 15.0, 15.4, 15.8])
    ax_c.set_yticks([0, 6, 12, 18, 24, 30, 36])

    for ax, letter in zip(axes, ["a", "b", "c"]):
        apply_times_ticks(ax)
        add_panel_label_pt(fig, ax, letter, dx_pt=-22.0, dy_pt=6.0)

    # Compact unified top legend (materials + pass/fail marker + reference line styles)
    handles, labels = ax_a.get_legend_handles_labels()
    h_pass = mpl.lines.Line2D([], [], marker="o", linestyle="None", markersize=4.5, markerfacecolor="#222222", markeredgecolor="#222222", label="实心: 合格")
    h_fail = mpl.lines.Line2D([], [], marker="o", linestyle="None", markersize=4.5, markerfacecolor="#FFFFFF", markeredgecolor="#222222", markeredgewidth=0.9, label="空心: 越界")
    h_lim = mpl.lines.Line2D([], [], color="#B64342", linestyle="--", linewidth=0.9, label="规范限值 (ησ=1.0 / wrel=10 mm)")
    h_ref = mpl.lines.Line2D([], [], color="#0F4D92", linestyle=":", linewidth=0.85, label="母型基准 (uy=15.20 mm)")
    fig.legend(
        handles + [h_pass, h_fail, h_lim, h_ref],
        labels + ["实心: 合格", "空心: 越界", "规范限值", "母型基准"],
        loc="upper center",
        bbox_to_anchor=(0.53, 0.995),
        ncol=4,
        columnspacing=1.2,
        handlelength=1.8,
        handletextpad=0.45,
        fontsize=6.3,
        frameon=False,
    )

    out_base = EXP_DIR / "fig3_x_deck_paired_decoupling"
    require_matplotlib_panel_alignment(
        fig,
        axes=[ax_a, ax_b, ax_c],
        panel_ids=["a", "b", "c"],
        row_groups=[["a", "b", "c"]],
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
    print(f"SAVED -> {out_base}.svg / .pdf / .png (600 DPI)")
    plt.close(fig)


if __name__ == "__main__":
    main()
