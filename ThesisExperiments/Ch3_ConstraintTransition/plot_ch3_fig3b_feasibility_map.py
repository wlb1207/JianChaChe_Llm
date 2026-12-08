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
Figure 3-B: 2D Active-Constraint-Switching Feasibility Map (B2, N=60 real ANSYS 18.0 runs).
Style: Mechanical engineering top-journal standard — full 4-sided closed box frame, seamless cell
matrix, SimSun + Times New Roman typography, pure numeric mass values (kg) inside cells, zero
arrows and zero explanatory words inside the plot.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib as mpl
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import matplotlib.transforms as mtransforms
import pandas as pd

SKILL_SCRIPTS = Path(r"C:\Users\12556\.gemini\config\skills\nature-figure\scripts")
sys.path.insert(0, str(SKILL_SCRIPTS))
from audit_panel_alignment import require_matplotlib_panel_alignment  # noqa: E402

EXP_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ConstraintTransition")
CSV_PATH = EXP_DIR / "feasibility_map_2d_results.csv"

mpl.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["SimSun", "Times New Roman", "Arial", "DejaVu Sans"],
        "axes.unicode_minus": False,
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "font.size": 7.2,
        "axes.labelsize": 7.4,
        "axes.titlesize": 7.2,
        "xtick.labelsize": 6.8,
        "ytick.labelsize": 6.8,
        "legend.fontsize": 6.3,
        # Strictly closed 4-sided outer box
        "axes.spines.top": True,
        "axes.spines.right": True,
        "axes.spines.bottom": True,
        "axes.spines.left": True,
        "axes.linewidth": 0.85,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "xtick.major.width": 0.7,
        "ytick.major.width": 0.7,
        "xtick.major.size": 2.6,
        "ytick.major.size": 2.6,
        "legend.frameon": False,
    }
)

CHORD_ORDER = [
    "60x60x3.5",
    "60x60x4.0",
    "60x60x5.0",
    "70x70x4.0",
    "70x70x5.0",
    "70x80x5.0",
]
CHORD_LABELS = [
    "60×60×3.5",
    "60×60×4.0",
    "60×60×5.0",
    "70×70×4.0",
    "70×70×5.0",
    "70×80×5.0",
]

REGIME_STYLE = {
    "FEASIBLE": {"fill": "#D4EED6", "text": "#1B4D24", "legend": "完全可行域"},
    "COMFORT_SOFT_ONLY": {"fill": "#F7E5C4", "text": "#6B4200", "legend": "局部脚感越界"},
    "LOCAL_LC7_STRESS": {"fill": "#F5C6C2", "text": "#7E1F1D", "legend": "局部强度越界"},
    "GLOBAL_LC2_DEFL": {"fill": "#C7DCF0", "text": "#0E3C6B", "legend": "全局挠度越界"},
    "DUAL_GLOBAL_AND_LOCAL": {"fill": "#D7D2E5", "text": "#433463", "legend": "全局与局部双越界"},
}


def add_panel_label_pt(fig: plt.Figure, ax: plt.Axes, letter: str, dx_pt: float = -38.0, dy_pt: float = 6.0) -> None:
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


def draw_panel(ax: plt.Axes, sub: pd.DataFrame, plate_ts: list[float], title: str) -> None:
    feas = sub[sub["governing_regime"] == "FEASIBLE"]
    opt_cid = feas.loc[feas["mass_total_kg"].idxmin(), "case_id"] if not feas.empty else None
    lookup = {(r["chord_spec"], round(float(r["plate_t_mm"]), 2)): r for _, r in sub.iterrows()}

    n_rows = len(CHORD_ORDER)
    n_cols = len(plate_ts)
    feas_grid = [[False] * n_cols for _ in range(n_rows)]

    for ri, cspec in enumerate(CHORD_ORDER):
        for ci, tp in enumerate(plate_ts):
            r = lookup[(cspec, round(tp, 2))]
            reg = r["governing_regime"]
            st = REGIME_STYLE[reg]
            is_opt = r["case_id"] == opt_cid
            if reg == "FEASIBLE":
                feas_grid[ri][ci] = True

            ax.add_patch(
                mpatches.Rectangle(
                    (ci, ri),
                    1.0,
                    1.0,
                    facecolor=st["fill"],
                    edgecolor="#FFFFFF",
                    linewidth=0.9,
                    zorder=1,
                )
            )

            # Pure numeric suspended mass (kg) only — zero words, zero prefixes, zero clutter
            mass_str = f"{int(round(r['mass_total_kg']))}"
            ax.text(
                ci + 0.5,
                ri + 0.5,
                mass_str,
                ha="center",
                va="center",
                fontsize=6.5,
                fontfamily="Times New Roman",
                fontweight="bold" if (is_opt or reg == "FEASIBLE") else "normal",
                color=st["text"],
                zorder=3,
            )

            if is_opt:
                ax.add_patch(
                    mpatches.Rectangle(
                        (ci + 0.03, ri + 0.03),
                        0.94,
                        0.94,
                        facecolor="none",
                        edgecolor="#0F4D92",
                        linewidth=1.5,
                        zorder=5,
                    )
                )

    # Clean solid corridor frontier strictly along cell edges
    for ri in range(n_rows):
        for ci in range(n_cols):
            if not feas_grid[ri][ci]:
                continue
            if ri == 0 or not feas_grid[ri - 1][ci]:
                ax.plot([ci, ci + 1], [ri, ri], color="#1B5E20", lw=1.35, zorder=4)
            if ri == n_rows - 1 or not feas_grid[ri + 1][ci]:
                ax.plot([ci, ci + 1], [ri + 1, ri + 1], color="#1B5E20", lw=1.35, zorder=4)
            if ci == 0 or not feas_grid[ri][ci - 1]:
                ax.plot([ci, ci], [ri, ri + 1], color="#1B5E20", lw=1.35, zorder=4)
            if ci == n_cols - 1 or not feas_grid[ri][ci + 1]:
                ax.plot([ci + 1, ci + 1], [ri, ri + 1], color="#1B5E20", lw=1.35, zorder=4)

    ax.set_xlim(0, n_cols)
    ax.set_ylim(0, n_rows)
    ax.set_xticks([i + 0.5 for i in range(n_cols)])
    ax.set_xticklabels([f"{t:.1f}" for t in plate_ts], fontfamily="Times New Roman")
    ax.set_yticks([i + 0.5 for i in range(n_rows)])
    ax.set_yticklabels(CHORD_LABELS, fontfamily="Times New Roman")
    ax.set_xlabel("走道板厚度 t / mm")
    ax.set_title(title, fontsize=7.2, fontweight="bold", color="#000000", pad=6)


def main() -> None:
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    assert len(df) == 60, f"Expected all 60 B2 observations, got {len(df)}"
    assert (df["ansys_err_count"] == 0).all(), "Non-zero ANSYS errors detected"

    fig, axes = plt.subplots(
        1,
        2,
        figsize=(7.20, 3.10),
        dpi=300,
        gridspec_kw={"wspace": 0.12, "left": 0.135, "right": 0.985, "bottom": 0.145, "top": 0.78},
    )
    fig.patch.set_facecolor("white")
    ax_a, ax_b = axes

    draw_panel(ax_a, df[df["plate_mat"] == "Q355B"], [2.5, 3.0, 3.5, 4.0, 5.0], "Q355B 钢走道板")
    draw_panel(ax_b, df[df["plate_mat"] == "5052-H32"], [4.0, 4.5, 5.0, 6.0, 7.0], "5052-H32 铝走道板")

    ax_a.set_ylabel("主弦杆规格 / mm")
    ax_b.set_yticklabels([])

    add_panel_label_pt(fig, ax_a, "a", dx_pt=-42.0, dy_pt=6.0)
    add_panel_label_pt(fig, ax_b, "b", dx_pt=-10.0, dy_pt=6.0)

    handles = [
        mpatches.Patch(facecolor=st["fill"], edgecolor="#555555", linewidth=0.5, label=st["legend"])
        for st in REGIME_STYLE.values()
    ]
    opt_patch = mpatches.Patch(facecolor="#D4EED6", edgecolor="#0F4D92", linewidth=1.4, label="最轻可行解 (格内为质量/kg)")
    fig.legend(
        handles=handles + [opt_patch],
        loc="upper center",
        bbox_to_anchor=(0.55, 0.99),
        ncol=3,
        columnspacing=1.1,
        handlelength=1.25,
        handletextpad=0.45,
        fontsize=6.3,
        frameon=False,
    )

    out_base = EXP_DIR / "fig3_x_feasibility_constraint_map"
    require_matplotlib_panel_alignment(
        fig,
        axes=[ax_a, ax_b],
        panel_ids=["a", "b"],
        row_groups=[["a", "b"]],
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
