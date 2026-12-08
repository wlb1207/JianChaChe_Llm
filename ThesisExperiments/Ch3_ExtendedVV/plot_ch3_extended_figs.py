# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "matplotlib>=3.9",
#     "numpy>=1.26",
#     "pandas>=2.2",
#     "pillow>=10.3",
#     "pymupdf>=1.24",
# ]
# ///
"""
Chapter 3 Publication-Grade Figures (Mechanical Engineering Top-Journal Minimalist Closed-Box Edition):
  - fig3_1_model_and_mesh        : (a) 3D BEAM188+29-SHELL181 FEA view + (b) 3-Tier mesh convergence
  - fig3_2_vv_sensitivity_scf    : (a) Model fidelity sensitivity (MASS21/BC2/Full-weld skin) + (b) SOLID186 IIW hotspot convergence
  - fig3_3_static_solid_contours : Clean 2x2 ANSYS contour plate (LC2 disp, LC2 stress, SOLID186 iso, SOLID186 weld-toe zoom)
  - fig3_4_wind_dyn_nl_buckle    : (a) Wind(6~8级) x Dynamic impact envelope + (b) NLGEOM deviation & positive buckling factor
  - fig3_5_oat_tornado_minimal   : Minimalist closed-box 8-domain OAT sensitivity (Mass, LC2 Stress, LC2 Deflection, f1)
  - fig3_8_p16_hatch_reinf       : (a) P16 LC8 peak stress Orig vs +50x50x4 Reinf + (b) P16 local corner sag w_rel (log scale)
  - fig3_9_modal_fatigue_contours: Clean 2x2 ANSYS contour plate (Modes 1~3 + cyclic fatigue hotspots)
  - fig3_10_modal_avoid_fatigue  : (a) f1~f6 excitation avoidance map + (b) Nominal vs SOLID186 SCF-corrected fatigue safety factor

All analytical figures obey strict 4-sided closed black box, inward ticks, SimSun + Times New Roman/STIX,
ZERO arrows, ZERO interior callout boxes, >= 5.0 pt PDF glyph floor, and strict panel alignment gate.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import matplotlib.transforms as mtransforms
import numpy as np
import pandas as pd
from PIL import Image

SKILL_SCRIPTS = Path(r"C:\Users\12556\.gemini\config\skills\nature-figure\scripts")
sys.path.insert(0, str(SKILL_SCRIPTS))
from audit_panel_alignment import require_matplotlib_panel_alignment  # noqa: E402

EXP_ROOT = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments")
VV_CSV = EXP_ROOT / "Ch3_ExtendedVV" / "ch3_extended_vv_results.csv"
MESH_CSV = EXP_ROOT / "Ch3_DataFoundation" / "mesh_convergence" / "mesh_convergence_table.csv"
OAT_CSV = EXP_ROOT / "Ch3_DataFoundation" / "sensitivity" / "step1_plus_20runs.csv"
CONTOUR_DIR = EXP_ROOT / "Ch3_DataFoundation" / "baseline_contours"
SOLID_DIR = EXP_ROOT / "Ch4_CadSubmodelAndAgent" / "solid186_contours"

OUT_DIR = EXP_ROOT / "Ch3_ExtendedVV" / "figures"
QA_DIR = EXP_ROOT / "Ch3_ExtendedVV" / "qa_logs"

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
        "legend.fontsize": 6.6,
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
    }
)


def set_times_ticks(ax: plt.Axes) -> None:
    for lbl in ax.get_xticklabels() + ax.get_yticklabels():
        txt = lbl.get_text()
        if txt and not any("\u4e00" <= ch <= "\u9fff" for ch in txt):
            lbl.set_fontfamily("Times New Roman")
        else:
            lbl.set_fontfamily("SimSun")


def add_panel_tag(fig: plt.Figure, ax: plt.Axes, letter: str, dx_pt: float = -24.0, dy_pt: float = 12.0) -> None:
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


def save_qa_figure(
    fig: plt.Figure,
    stem: str,
    axes: list[plt.Axes],
    panel_ids: list[str],
    row_groups: list[list[str]],
    exclude_axes: list[plt.Axes] | None = None,
) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    QA_DIR.mkdir(parents=True, exist_ok=True)
    out_base = OUT_DIR / stem
    require_matplotlib_panel_alignment(
        fig,
        axes=axes,
        panel_ids=panel_ids,
        row_groups=row_groups,
        exclude_axes=exclude_axes or [],
        json_out=str(QA_DIR / f"{stem}.alignment.json"),
        overlay_svg=str(QA_DIR / f"{stem}.alignment.svg"),
        tolerance_pt=1.5,
        gutter_tolerance_pt=1.5,
        require_panel_labels=True,
        strict=True,
    )
    fig.savefig(f"{out_base}.svg")
    fig.savefig(f"{out_base}.pdf")
    fig.savefig(f"{out_base}.png", dpi=600)
    plt.close(fig)
    print(f"SAVED {stem} -> .png/.pdf/.svg")
    return Path(f"{out_base}.pdf")


def build_fig3_1_mesh(mesh_df: pd.DataFrame) -> Path:
    """Fig 3-1: (a) 3-Tier Mesh Convergence (LC2 stress & uy); (b) SHELL181 LC7 convergence & solve cost."""
    fig = plt.figure(figsize=(7.20, 2.80), dpi=300)
    fig.patch.set_facecolor("white")
    ax_a = fig.add_axes([0.085, 0.210, 0.355, 0.630])
    ax_ar = ax_a.twinx()
    ax_b = fig.add_axes([0.565, 0.210, 0.355, 0.630])
    ax_br = ax_b.twinx()

    tiers = ["粗网格\n(5458)", "中网格基准\n(12257)", "细网格\n(30942)"]
    x = np.arange(3)
    s_lc2 = mesh_df["lc2_stress_mpa"].to_numpy(dtype=float)
    u_lc2 = mesh_df["lc2_uy_mm"].to_numpy(dtype=float)
    f1 = mesh_df["f1_hz"].to_numpy(dtype=float)
    p35_w = mesh_df["p35_wrel_mm"].to_numpy(dtype=float)
    elapsed = mesh_df["elapsed_sec"].to_numpy(dtype=float)

    l1, = ax_a.plot(x, s_lc2, color="#0F4D92", marker="o", ms=4.5, mfc="#0F4D92", mec="#FFFFFF", mew=0.4, lw=1.4, label="主梁应力 (左轴)")
    l2, = ax_ar.plot(x, u_lc2, color="#B64342", ls="--", marker="s", ms=4.3, mfc="#FFFFFF", mec="#B64342", mew=0.95, lw=1.35, label="悬臂挠度 (右轴)")

    ax_a.set_xlim(-0.35, 2.35)
    ax_a.set_ylim(100.0, 118.0)
    ax_a.set_yticks([100, 106, 112, 118])
    ax_a.set_xticks(x)
    ax_a.set_xticklabels(tiers, fontsize=6.5)
    ax_a.set_ylabel("工况II主梁峰值应力 (MPa)")
    ax_a.tick_params(axis="y", right=False)

    ax_ar.set_ylim(14.5, 16.0)
    ax_ar.set_yticks([14.5, 15.0, 15.5, 16.0])
    ax_ar.set_ylabel("工况II悬臂挠度 (mm)", color="#B64342")
    ax_ar.tick_params(axis="y", direction="in", colors="#B64342", labelsize=6.8, width=0.7, length=2.8)
    ax_ar.spines["right"].set_color("#B64342")
    for sp in ("top", "left", "bottom"):
        ax_ar.spines[sp].set_visible(False)

    set_times_ticks(ax_a)
    set_times_ticks(ax_ar)
    ax_a.legend(handles=[l1, l2], loc="lower center", bbox_to_anchor=(0.50, 1.03), ncol=2, frameon=False, fontsize=6.6, handlelength=1.45, columnspacing=0.9)

    b_t = ax_b.bar(x, elapsed, width=0.42, color="#A9C8E2", edgecolor="#1E3A5F", lw=0.7, label="求解耗时 (左轴)", zorder=2)
    l_w, = ax_br.plot(x, p35_w, color="#2A8C82", marker="^", ms=4.8, mfc="#2A8C82", mec="#FFFFFF", mew=0.4, lw=1.4, label="35#板相对挠度 (右轴)", zorder=5)
    l_f, = ax_br.plot(x, f1 * 6.0, color="#7C3AED", ls=":", marker="D", ms=3.8, mfc="#FFFFFF", mec="#7C3AED", mew=0.85, lw=1.2, label="基频×6 (右轴)", zorder=4)

    ax_b.set_xlim(-0.45, 2.45)
    ax_b.set_ylim(0, 160.0)
    ax_b.set_yticks([0, 40, 80, 120, 160])
    ax_b.set_xticks(x)
    ax_b.set_xticklabels(tiers, fontsize=6.5)
    ax_b.set_ylabel("单次全工况求解耗时 (s)")
    ax_b.tick_params(axis="y", right=False)

    ax_br.set_ylim(6.0, 10.0)
    ax_br.set_yticks([6.0, 7.0, 8.0, 9.0, 10.0])
    ax_br.set_ylabel("板挠度 (mm) / 6×基频 (Hz)", color="#2A8C82")
    ax_br.tick_params(axis="y", direction="in", colors="#2A8C82", labelsize=6.8, width=0.7, length=2.8)
    ax_br.spines["right"].set_color("#2A8C82")
    for sp in ("top", "left", "bottom"):
        ax_br.spines[sp].set_visible(False)

    set_times_ticks(ax_b)
    set_times_ticks(ax_br)
    ax_b.legend(handles=[b_t, l_w, l_f], loc="lower center", bbox_to_anchor=(0.50, 1.03), ncol=3, frameon=False, fontsize=6.1, handlelength=1.2, columnspacing=0.55)

    add_panel_tag(fig, ax_a, "a", dx_pt=-28.0, dy_pt=12.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-28.0, dy_pt=12.0)
    return save_qa_figure(fig, "fig3_1_mesh_convergence_minimal", [ax_a, ax_b], ["a", "b"], [["a", "b"]], exclude_axes=[ax_ar, ax_br])


def build_fig3_2_vv_and_scf(df: pd.DataFrame) -> Path:
    """Fig 3-2: (a) Model fidelity sensitivity (% delta vs baseline A1); (b) BEAM188 vs 3-tier SOLID186 IIW hotspot."""
    fig = plt.figure(figsize=(7.20, 2.86), dpi=300)
    fig.patch.set_facecolor("white")
    ax_a = fig.add_axes([0.085, 0.215, 0.390, 0.615])
    ax_b = fig.add_axes([0.575, 0.215, 0.390, 0.615])

    a1 = df[df["case_id"] == "A1_BASE_REF"].iloc[0]
    cases_a = [
        ("A2_MASS21_P261", "附件\n+262 kg"),
        ("A3_MASS21_P353", "全口径差\n+353 kg"),
        ("A4_BC2_FOURPIN", "四铰支承\nBC2"),
        ("A5_SKIN_FULLWELD", "全焊蒙皮\n耦合"),
    ]
    labels_a, d_s, d_u, d_f = [], [], [], []
    for cid, lbl in cases_a:
        r = df[df["case_id"] == cid].iloc[0]
        labels_a.append(lbl)
        d_s.append((r["lc2_smain"] - a1["lc2_smain"]) / a1["lc2_smain"] * 100.0)
        d_u.append((r["lc2_uytip"] - a1["lc2_uytip"]) / a1["lc2_uytip"] * 100.0)
        d_f.append((r["f_mode1"] - a1["f_mode1"]) / a1["f_mode1"] * 100.0)

    x = np.arange(len(labels_a))
    w = 0.25
    b1 = ax_a.bar(x - w, d_s, width=w, color="#B64342", edgecolor="#5C1D1C", lw=0.65, label="LC2应力")
    b2 = ax_a.bar(x, d_u, width=w, color="#0F4D92", edgecolor="#0A2F5A", lw=0.65, label="LC2挠度")
    b3 = ax_a.bar(x + w, d_f, width=w, color="#2A8C82", edgecolor="#164E49", lw=0.65, label="一阶频率")
    ax_a.axhline(0.0, color="#111111", lw=0.75)

    ax_a.set_xlim(-0.55, 3.55)
    ax_a.set_ylim(-10.0, 10.0)
    ax_a.set_yticks([-10, -5, 0, 5, 10])
    ax_a.set_xticks(x)
    ax_a.set_xticklabels(labels_a, fontsize=6.4)
    ax_a.set_ylabel("相对母型基准变化率 (%)")
    set_times_ticks(ax_a)
    ax_a.legend(handles=[b1, b2, b3], loc="lower center", bbox_to_anchor=(0.50, 1.03), ncol=3, frameon=False, fontsize=6.6, handlelength=1.25, columnspacing=0.8)

    # Panel b: BEAM188 vs 3-tier SOLID186 (exact solid186_submodel_comparison.csv values)
    tiers_b = ["BEAM188\n名义解", "SOLID中网\n(5.2万)", "SOLID细网\n(17.8万)", "SOLID超细\n(33.3万)"]
    xb = np.arange(4)
    far_s = [64.00, 63.52, 63.52, 63.51]
    hs_t = [52.61, 202.60, 175.25, 173.38]
    hs_c = [56.25, 217.23, 203.51, 222.16]
    sing = [np.nan, 289.02, 349.90, 384.58]

    p1, = ax_b.plot(xb, far_s, color="#0F4D92", marker="o", ms=4.2, lw=1.35, label="远场名义应力")
    p2, = ax_b.plot(xb, hs_t, color="#2A8C82", marker="s", ms=4.2, lw=1.35, label="IIW拉侧热点")
    p3, = ax_b.plot(xb, hs_c, color="#B64342", marker="^", ms=4.4, lw=1.35, label="IIW压侧热点")
    p4, = ax_b.plot(xb[1:], sing[1:], color="#666666", ls="--", marker="x", ms=4.5, lw=1.15, label="135°奇异峰值")
    ax_b.axhline(266.9, color="#7F1D1D", ls=":", lw=0.9)

    ax_b.set_xlim(-0.35, 3.35)
    ax_b.set_ylim(0.0, 420.0)
    ax_b.set_yticks([0, 100, 200, 300, 400])
    ax_b.set_xticks(xb)
    ax_b.set_xticklabels(tiers_b, fontsize=6.3)
    ax_b.set_ylabel("节点区域特征应力 (MPa)")
    set_times_ticks(ax_b)
    ax_b.legend(handles=[p1, p2, p3, p4], loc="lower center", bbox_to_anchor=(0.50, 1.02), ncol=2, frameon=False, fontsize=6.3, handlelength=1.35, columnspacing=0.7, labelspacing=0.18)

    add_panel_tag(fig, ax_a, "a", dx_pt=-28.0, dy_pt=14.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-28.0, dy_pt=14.0)
    return save_qa_figure(fig, "fig3_2_vv_sensitivity_and_scf", [ax_a, ax_b], ["a", "b"], [["a", "b"]])


def build_fig3_4_wind_nl_buckle(df: pd.DataFrame) -> Path:
    """Fig 3-4: (a) Wind (6~8级) x Dynamic Impact Envelope; (b) NLGEOM deviation & Positive Buckling Factor."""
    fig = plt.figure(figsize=(7.20, 2.86), dpi=300)
    fig.patch.set_facecolor("white")
    ax_a = fig.add_axes([0.085, 0.215, 0.365, 0.615])
    ax_ar = ax_a.twinx()
    ax_b = fig.add_axes([0.565, 0.215, 0.355, 0.615])
    ax_br = ax_b.twinx()

    # Panel a: Wind x Dynamic Impact on Baseline Steel 70x70x5
    winds = [125.0, 195.0, 280.0]
    wd_df = df[(df["case_id"] == "A1_BASE_REF") | (df["package"] == "B_WD")].copy()
    curves = [
        (1.00, "静载基准 (1.00)", "#0F4D92", "-", "o"),
        (1.05, "轻动载 (1.05/1.10)", "#2A8C82", "--", "s"),
        (1.10, "重动载 (1.10/1.15)", "#B64342", "-", "^"),
    ]
    handles_a = []
    for phid, lbl, col, ls, mk in curves:
        sub = wd_df[np.isclose(wd_df["phi_dead"], phid)].sort_values("wind_pa")
        l_s, = ax_a.plot(sub["wind_pa"], sub["lc2_smain"], color=col, ls=ls, marker=mk, ms=4.2, lw=1.35, label=lbl)
        handles_a.append(l_s)
    # Right axis: lateral sway UZ (at phi=1.10) & vertical tip uy (at phi=1.10)
    sub_hi = wd_df[np.isclose(wd_df["phi_dead"], 1.10)].sort_values("wind_pa")
    l_uz, = ax_ar.plot(sub_hi["wind_pa"], sub_hi["lc2_uzmax"], color="#555555", ls=":", marker="D", ms=3.8, mfc="#FFFFFF", mec="#555555", mew=0.85, lw=1.2, label="侧摆位移 (右轴)")
    handles_a.append(l_uz)

    ax_a.set_xlim(110.0, 295.0)
    ax_a.set_xticks(winds)
    ax_a.set_xticklabels(["125\n(6级)", "195\n(7级)", "280\n(8级)"], fontsize=6.5)
    ax_a.set_ylim(100.0, 160.0)
    ax_a.set_yticks([100, 115, 130, 145, 160])
    ax_a.set_xlabel("横桥向计算风压 (Pa)")
    ax_a.set_ylabel("工况II主梁峰值应力 (MPa)")
    ax_a.tick_params(axis="y", right=False)

    ax_ar.set_ylim(10.0, 38.0)
    ax_ar.set_yticks([10, 17, 24, 31, 38])
    ax_ar.set_ylabel("横风侧摆位移 (mm)", color="#555555")
    ax_ar.tick_params(axis="y", direction="in", colors="#555555", labelsize=6.8, width=0.7, length=2.8)
    ax_ar.spines["right"].set_color("#555555")
    for sp in ("top", "left", "bottom"):
        ax_ar.spines[sp].set_visible(False)

    set_times_ticks(ax_a)
    set_times_ticks(ax_ar)
    ax_a.legend(handles=handles_a, loc="lower center", bbox_to_anchor=(0.52, 1.02), ncol=2, frameon=False, fontsize=6.1, handlelength=1.3, columnspacing=0.65, labelspacing=0.18)

    # Panel b: 5 Core Schemes — Positive Buckling Factor (bars, left) & NLGEOM uy % deviation (line, right)
    order_b = [
        ("A1_BASE_REF", "钢母型\n70×5"),
        ("B2_STEEL_80x4", "扩廓钢\n80×4"),
        ("B3_HYBRID_70x4_AL6", "钢铝优解\n70×4+Al6"),
        ("B4_AL6061_100x6", "全铝方管\n100×6"),
        ("B5_AL6061_90x100x6_W195", "全铝矩形\n90×100"),
    ]
    lbls_b, blf_pos, nl_err_u, nl_err_s = [], [], [], []
    for cid, lbl in order_b:
        r = df[df["case_id"] == cid].iloc[0]
        lbls_b.append(lbl)
        # Smallest strictly positive buckling load factor from blf_lc2_1..6
        pos_vals = [float(r[f"blf_lc2_{k}"]) for k in range(1, 7) if float(r[f"blf_lc2_{k}"]) > 0.1]
        blf_pos.append(min(pos_vals))
        nl_err_u.append((r["nl_lc2_uytip_mm"] - r["lc2_uytip"]) / r["lc2_uytip"] * 100.0)
        nl_err_s.append((r["nl_lc2_smain_mpa"] - r["lc2_smain"]) / r["lc2_smain"] * 100.0)

    xb = np.arange(len(lbls_b))
    b_blf = ax_b.bar(xb, blf_pos, width=0.46, color="#6B93B8", edgecolor="#1E3A5F", lw=0.7, label="正屈曲因子 (左轴)", zorder=2)
    ax_b.axhline(4.0, color="#7F1D1D", ls=":", lw=0.9, zorder=1)
    l_nlu, = ax_br.plot(xb, nl_err_u, color="#B64342", marker="o", ms=4.2, lw=1.35, label="挠度非线性差 (右轴)", zorder=5)
    l_nls, = ax_br.plot(xb, nl_err_s, color="#2A8C82", ls="--", marker="s", ms=4.0, mfc="#FFFFFF", mec="#2A8C82", mew=0.9, lw=1.25, label="应力非线性差 (右轴)", zorder=4)

    ax_b.set_xlim(-0.55, 4.55)
    ax_b.set_ylim(0.0, 36.0)
    ax_b.set_yticks([0, 9, 18, 27, 36])
    ax_b.set_xticks(xb)
    ax_b.set_xticklabels(lbls_b, fontsize=6.1)
    ax_b.set_ylabel("最低正特征值屈曲因子")
    ax_b.tick_params(axis="y", right=False)

    ax_br.set_ylim(0.0, 1.6)
    ax_br.set_yticks([0.0, 0.4, 0.8, 1.2, 1.6])
    ax_br.set_ylabel("大变形相对线性偏差 (%)", color="#B64342")
    ax_br.tick_params(axis="y", direction="in", colors="#B64342", labelsize=6.8, width=0.7, length=2.8)
    ax_br.spines["right"].set_color("#B64342")
    for sp in ("top", "left", "bottom"):
        ax_br.spines[sp].set_visible(False)

    set_times_ticks(ax_b)
    set_times_ticks(ax_br)
    ax_b.legend(handles=[b_blf, l_nlu, l_nls], loc="lower center", bbox_to_anchor=(0.50, 1.02), ncol=2, frameon=False, fontsize=6.0, handlelength=1.25, columnspacing=0.6, labelspacing=0.18)

    add_panel_tag(fig, ax_a, "a", dx_pt=-28.0, dy_pt=14.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-28.0, dy_pt=14.0)
    return save_qa_figure(fig, "fig3_4_wind_dyn_nl_buckle", [ax_a, ax_b], ["a", "b"], [["a", "b"]], exclude_axes=[ax_ar, ax_br])


def build_fig3_5_oat_minimal(oat_df: pd.DataFrame) -> Path:
    """Fig 3-5: Clean closed-box horizontal OAT tornado (Mass & LC2 Deflection / Stress % change)."""
    fig = plt.figure(figsize=(7.20, 3.05), dpi=300)
    fig.patch.set_facecolor("white")
    ax_a = fig.add_axes([0.215, 0.175, 0.345, 0.680])
    ax_b = fig.add_axes([0.610, 0.175, 0.355, 0.680])

    base = oat_df[oat_df["case_id"] == "BASE_Q355B_4D"].iloc[0]
    pick = [
        ("OAT_08_TRUSS_AL6061", "主桁换6061铝(100×6)"),
        ("OAT_07_PLATE_AL5052", "走道换5052铝(5mm)"),
        ("OAT_06_PLATE_6MM", "钢走道加厚(4→6mm)"),
        ("OAT_13_SEVERE_T6", "重腐蚀全域加厚(6mm)"),
        ("OAT_03_CHORD_T4", "主弦壁厚减薄(5→4mm)"),
        ("OAT_04_WEB_T4", "腹杆壁厚减薄(5→4mm)"),
        ("OAT_01_UP_80x100x5", "上弦扩强轴(80×100)"),
        ("OAT_02_LO_80x100x5", "下弦扩强轴(80×100)"),
        ("OAT_05_TOWER_T4", "端塔壁厚减薄(5→4mm)"),
        ("OAT_11_LIVE_2400KG", "额定活载增至2400kg"),
        ("OAT_12_WIND_280PA", "横风升至8级(280Pa)"),
    ]
    lbls, dm, ds, du = [], [], [], []
    for cid, lbl in pick:
        r = oat_df[oat_df["case_id"] == cid].iloc[0]
        lbls.append(lbl)
        dm.append((r["mass_total_kg"] - base["mass_total_kg"]) / base["mass_total_kg"] * 100.0)
        ds.append((r["lc2_stress_mpa"] - base["lc2_stress_mpa"]) / base["lc2_stress_mpa"] * 100.0)
        du.append((r["lc2_defl_mm"] - base["lc2_defl_mm"]) / base["lc2_defl_mm"] * 100.0)

    y = np.arange(len(lbls))[::-1]
    colors_m = ["#2A8C82" if v <= 0 else "#B64342" for v in dm]
    ax_a.barh(y, dm, height=0.58, color=colors_m, edgecolor="#222222", lw=0.55)
    ax_a.axvline(0.0, color="#111111", lw=0.75)
    ax_a.set_xlim(-65.0, 20.0)
    ax_a.set_xticks([-60, -40, -20, 0, 20])
    ax_a.set_yticks(y)
    ax_a.set_yticklabels(lbls, fontsize=6.4)
    ax_a.set_xlabel("悬吊主体质量相对变化 (%)")
    for lbl in ax_a.get_xticklabels():
        lbl.set_fontfamily("Times New Roman")

    h = 0.34
    b_s = ax_b.barh(y + h / 2, ds, height=h, color="#0F4D92", edgecolor="#0A2F5A", lw=0.5, label="LC2主梁应力")
    b_u = ax_b.barh(y - h / 2, du, height=h, color="#D97706", edgecolor="#78350F", lw=0.5, label="LC2悬臂挠度")
    ax_b.axvline(0.0, color="#111111", lw=0.75)
    ax_b.set_xlim(-65.0, 65.0)
    ax_b.set_xticks([-60, -30, 0, 30, 60])
    ax_b.set_yticks(y)
    ax_b.set_yticklabels([])
    ax_b.set_xlabel("工况II力学响应相对变化 (%)")
    for lbl in ax_b.get_xticklabels():
        lbl.set_fontfamily("Times New Roman")
    ax_b.legend(handles=[b_s, b_u], loc="lower center", bbox_to_anchor=(0.50, 1.03), ncol=2, frameon=False, fontsize=6.6, handlelength=1.3, columnspacing=1.0)

    add_panel_tag(fig, ax_a, "a", dx_pt=-14.0, dy_pt=10.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-14.0, dy_pt=10.0)
    return save_qa_figure(fig, "fig3_5_oat_sensitivity_minimal", [ax_a, ax_b], ["a", "b"], [["a", "b"]])


def build_fig3_8_p16_reinf(df: pd.DataFrame) -> Path:
    """Fig 3-8: P16 Notched Hatch Corner (LC8) Unreinforced vs +50x50x4 Sub-Frame Beam Reinforcement."""
    fig = plt.figure(figsize=(7.20, 2.82), dpi=300)
    fig.patch.set_facecolor("white")
    ax_a = fig.add_axes([0.085, 0.215, 0.385, 0.625])
    ax_b = fig.add_axes([0.575, 0.215, 0.385, 0.625])

    pairs = [
        ("C1_STEEL4_ORIG", "C2_STEEL4_REINF", "Q355B\n4.0 mm"),
        ("C3_STEEL3_ORIG", "C4_STEEL3_REINF", "Q355B\n3.0 mm"),
        ("C5_AL5_ORIG", "C6_AL5_REINF", "5052铝\n5.0 mm"),
        ("C7_AL6_ORIG", "C8_AL6_REINF", "5052铝\n6.0 mm"),
    ]
    lbls, s_orig, s_reinf, w_orig, w_reinf = [], [], [], [], []
    for c_o, c_r, lbl in pairs:
        ro = df[df["case_id"] == c_o].iloc[0]
        rr = df[df["case_id"] == c_r].iloc[0]
        lbls.append(lbl)
        s_orig.append(float(ro["p16_lc8_stress_mpa"]))
        s_reinf.append(float(rr["p16_lc8_stress_mpa"]))
        w_orig.append(max(float(ro["p16_lc8_wrel_mm"]), 1e-3))
        w_reinf.append(max(float(rr["p16_lc8_wrel_mm"]), 1e-3))

    x = np.arange(4)
    bw = 0.34
    b1 = ax_a.bar(x - bw / 2, s_orig, width=bw, color="#C96A63", edgecolor="#7F1D1D", lw=0.7, label="原构型 (无次梁)")
    b2 = ax_a.bar(x + bw / 2, s_reinf, width=bw, color="#2A8C82", edgecolor="#134E4A", lw=0.7, label="补强构型 (+50×50×4)")
    # Allowable stress steps: Q355B 239.9 on [0,1], 5052-H32 108.1 on [2,3]
    l_alw, = ax_a.plot([-0.45, 1.48, 1.52, 3.45], [239.9, 239.9, 108.1, 108.1], color="#111111", ls="--", lw=1.1, label="许用应力限值")

    ax_a.set_xlim(-0.52, 3.52)
    ax_a.set_ylim(0.0, 580.0)
    ax_a.set_yticks([0, 140, 280, 420, 560])
    ax_a.set_xticks(x)
    ax_a.set_xticklabels(lbls, fontsize=6.5)
    ax_a.set_ylabel("P16检修口角点峰值应力 (MPa)")
    set_times_ticks(ax_a)
    ax_a.legend(handles=[b1, b2, l_alw], loc="lower center", bbox_to_anchor=(0.50, 1.03), ncol=3, frameon=False, fontsize=6.0, handlelength=1.15, columnspacing=0.55)

    y_floor = 0.2
    b3 = ax_b.bar(x - bw / 2, [v - y_floor for v in w_orig], bottom=y_floor, width=bw, color="#C96A63", edgecolor="#7F1D1D", lw=0.7, label="原构型 (无次梁)")
    b4 = ax_b.bar(x + bw / 2, [v - y_floor for v in w_reinf], bottom=y_floor, width=bw, color="#2A8C82", edgecolor="#134E4A", lw=0.7, label="补强构型 (+50×50×4)")
    l_lim, = ax_b.plot([-0.5, 3.5], [10.0, 10.0], color="#111111", ls="--", lw=1.1, label="脚感挠度限值 (10 mm)")

    ax_b.set_yscale("log")
    ax_b.set_xlim(-0.52, 3.52)
    ax_b.set_ylim(0.2, 200.0)
    ax_b.set_yticks([1e0, 1e1, 1e2])
    ax_b.set_xticks(x)
    ax_b.set_xticklabels(lbls, fontsize=6.5)
    ax_b.set_ylabel("P16角点相对挠度 (mm)")
    ax_b.tick_params(axis="y", which="both", direction="in", labelsize=7.3, width=0.7)
    set_times_ticks(ax_b)
    ax_b.legend(handles=[b3, b4, l_lim], loc="lower center", bbox_to_anchor=(0.50, 1.03), ncol=3, frameon=False, fontsize=5.9, handlelength=1.1, columnspacing=0.45)

    add_panel_tag(fig, ax_a, "a", dx_pt=-28.0, dy_pt=12.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-28.0, dy_pt=12.0)
    return save_qa_figure(fig, "fig3_8_p16_hatch_reinforcement", [ax_a, ax_b], ["a", "b"], [["a", "b"]])


def build_fig3_10_modal_fatigue(df: pd.DataFrame) -> Path:
    """Fig 3-10: (a) f1~f6 Modal Frequencies & Excitation Avoidance; (b) Nominal vs SOLID186 SCF Fatigue Safety."""
    fig = plt.figure(figsize=(7.20, 2.86), dpi=300)
    fig.patch.set_facecolor("white")
    ax_a = fig.add_axes([0.085, 0.215, 0.375, 0.615])
    ax_b = fig.add_axes([0.565, 0.215, 0.355, 0.615])
    ax_br = ax_b.twinx()

    order = [
        ("A1_BASE_REF", "钢母型 70×5", "#0F4D92", "-", "o"),
        ("B2_STEEL_80x4", "扩廓钢 80×4", "#2A8C82", "--", "s"),
        ("B3_HYBRID_70x4_AL6", "钢铝优解", "#D97706", "-.", "^"),
        ("B4_AL6061_100x6", "全铝 100×6", "#B64342", "-", "D"),
    ]
    modes = np.arange(1, 7)
    # Shaded low-frequency travel excitation band [0, 0.30 Hz] and JT/T 1430 forbidden zone [0, 0.80 Hz]
    ax_a.axhspan(0.0, 0.30, color="#E2E8F0", alpha=0.85, zorder=0)
    ax_a.axhline(0.80, color="#7F1D1D", ls=":", lw=1.0, zorder=1)

    h_a = []
    for cid, lbl, col, ls, mk in order:
        r = df[df["case_id"] == cid].iloc[0]
        fs = [float(r[f"f_mode{k}"]) for k in range(1, 7)]
        ln, = ax_a.plot(modes, fs, color=col, ls=ls, marker=mk, ms=4.0, lw=1.3, label=lbl, zorder=4)
        h_a.append(ln)

    ax_a.set_xlim(0.7, 6.3)
    ax_a.set_xticks(modes)
    ax_a.set_ylim(0.0, 6.5)
    ax_a.set_yticks([0, 1, 2, 3, 4, 5, 6])
    ax_a.set_xlabel("结构模态阶次")
    ax_a.set_ylabel("预应力固有频率 (Hz)")
    set_times_ticks(ax_a)
    ax_a.legend(handles=h_a, loc="lower center", bbox_to_anchor=(0.50, 1.02), ncol=2, frameon=False, fontsize=6.2, handlelength=1.35, columnspacing=0.7, labelspacing=0.18)

    # Panel b: 5 Schemes Fatigue — Nominal K4 Safety Factor (bars, left) & IIW Hotspot Utilization (line, right)
    order_f = [
        ("A1_BASE_REF", "钢母型\n70×5", 90.0),
        ("B2_STEEL_80x4", "扩廓钢\n80×4", 90.0),
        ("B3_HYBRID_70x4_AL6", "钢铝优解\n2.4t", 90.0),
        ("B4_AL6061_100x6", "全铝\n100×6", 40.0),
        ("B5_AL6061_90x100x6_W195", "全铝矩形\n90×100", 40.0),
    ]
    lbls_f, nf_k3, nf_k4, hs_util = [], [], [], []
    k_hs = 3.30  # verified SOLID186 IIW 0.4t/1.0t tensile hotspot SCF
    for cid, lbl, fat_cls in order_f:
        r = df[df["case_id"] == cid].iloc[0]
        lbls_f.append(lbl)
        nf_k3.append(float(r["fat_min_nf_k3"]))
        nf_k4.append(float(r["fat_min_nf_k4"]))
        # Main chord hotspot stress range = k_hs * max(fat_g1_ds, fat_g2_ds) vs IIW FAT (90 steel / 40 Al)
        ds_chord = max(float(r["fat_g1_ds"]), float(r["fat_g2_ds"]))
        hs_util.append((k_hs * ds_chord) / fat_cls * 100.0)

    xf = np.arange(len(lbls_f))
    bw = 0.34
    bk3 = ax_b.bar(xf - bw / 2, nf_k3, width=bw, color="#2B5B84", edgecolor="#1A3650", lw=0.65, label="K3安全系数 (左轴)")
    bk4 = ax_b.bar(xf + bw / 2, nf_k4, width=bw, color="#A9C8E2", edgecolor="#2B5B84", lw=0.65, label="K4安全系数 (左轴)")
    ax_b.axhline(1.0, color="#555555", ls=":", lw=0.8)

    l_hu, = ax_br.plot(xf, hs_util, color="#B64342", marker="D", ms=4.3, mfc="#B64342", mec="#FFFFFF", mew=0.4, lw=1.35, label="IIW热点利用率 (右轴)")

    ax_b.set_xlim(-0.55, 4.55)
    ax_b.set_ylim(0.0, 4.5)
    ax_b.set_yticks([0, 1, 2, 3, 4])
    ax_b.set_xticks(xf)
    ax_b.set_xticklabels(lbls_f, fontsize=6.1)
    ax_b.set_ylabel("循环疲劳安全系数")
    ax_b.tick_params(axis="y", right=False)

    ax_br.set_ylim(0.0, 110.0)
    ax_br.set_yticks([0, 25, 50, 75, 100])
    ax_br.set_ylabel("焊趾热点疲劳利用率 (%)", color="#B64342")
    ax_br.tick_params(axis="y", direction="in", colors="#B64342", labelsize=6.8, width=0.7, length=2.8)
    ax_br.spines["right"].set_color("#B64342")
    for sp in ("top", "left", "bottom"):
        ax_br.spines[sp].set_visible(False)

    set_times_ticks(ax_b)
    set_times_ticks(ax_br)
    ax_b.legend(handles=[bk3, bk4, l_hu], loc="lower center", bbox_to_anchor=(0.50, 1.02), ncol=2, frameon=False, fontsize=6.0, handlelength=1.2, columnspacing=0.6, labelspacing=0.18)

    add_panel_tag(fig, ax_a, "a", dx_pt=-28.0, dy_pt=14.0)
    add_panel_tag(fig, ax_b, "b", dx_pt=-28.0, dy_pt=14.0)
    return save_qa_figure(fig, "fig3_10_modal_avoidance_and_fatigue", [ax_a, ax_b], ["a", "b"], [["a", "b"]], exclude_axes=[ax_br])


def build_2x2_contour_plate(out_stem: str, items: list[tuple[Path, str]]) -> None:
    """Clean 2x2 academic ANSYS contour composite plate with SimSun captions & hairline borders."""
    fig = plt.figure(figsize=(7.20, 5.10), dpi=300)
    fig.patch.set_facecolor("white")
    positions = [
        [0.03, 0.535, 0.455, 0.435],
        [0.515, 0.535, 0.455, 0.435],
        [0.03, 0.045, 0.455, 0.435],
        [0.515, 0.045, 0.455, 0.435],
    ]
    for (img_p, cap), pos in zip(items, positions):
        ax = fig.add_axes(pos)
        im = np.asarray(Image.open(img_p).convert("RGB"))
        ax.imshow(im)
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_visible(True)
            sp.set_linewidth(0.6)
            sp.set_color("#CBD5E1")
        ax.set_xlabel(cap, fontsize=7.6, labelpad=3.5, color="#111111")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_DIR / f"{out_stem}.png", dpi=600)
    plt.close(fig)
    print(f"SAVED CONTOUR PLATE -> {out_stem}.png")


def main() -> None:
    df = pd.read_csv(VV_CSV, encoding="utf-8-sig")
    mesh_df = pd.read_csv(MESH_CSV, encoding="utf-8-sig")
    oat_df = pd.read_csv(OAT_CSV, encoding="utf-8-sig")

    build_fig3_1_mesh(mesh_df)
    build_fig3_2_vv_and_scf(df)
    build_fig3_4_wind_nl_buckle(df)
    build_fig3_5_oat_minimal(oat_df)
    build_fig3_8_p16_reinf(df)
    build_fig3_10_modal_fatigue(df)

    # Clean 2x2 ANSYS contour plates
    build_2x2_contour_plate(
        "fig3_3_static_and_solid186_contours",
        [
            (CONTOUR_DIR / "01_lc2_displacement.png", "(a) 工况II整车悬臂竖向位移云图 (mm)"),
            (CONTOUR_DIR / "02_lc2_vonmises_stress.png", "(b) 工况II主桁架组合应力云图 (MPa)"),
            (SOLID_DIR / "solid186_iso_seqv.png", "(c) 法兰转折节点SOLID186整体应力云图 (MPa)"),
            (SOLID_DIR / "solid186_weldtoe_zoom_seqv.png", "(d) 焊趾0.4t/1.0t热点应力局部放大云图 (MPa)"),
        ],
    )
    build_2x2_contour_plate(
        "fig3_9_modal_and_fatigue_contours",
        [
            (CONTOUR_DIR / "05_modal_mode1.png", "(a) 一阶固有振型 (f1 = 1.271 Hz)"),
            (CONTOUR_DIR / "06_modal_mode2.png", "(b) 二阶固有振型 (f2 = 1.381 Hz)"),
            (CONTOUR_DIR / "07_modal_mode3.png", "(c) 三阶固有振型 (f3 = 2.238 Hz)"),
            (CONTOUR_DIR / "08_fatigue_hotspots.png", "(d) 循环疲劳应力幅热点分布云图 (MPa)"),
        ],
    )


if __name__ == "__main__":
    main()
