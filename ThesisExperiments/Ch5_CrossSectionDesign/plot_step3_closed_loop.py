#!/usr/bin/env python3
"""Plot Step 3 LIVE gpt-6.1-sol zero-leakage closed-loop trajectory & CAD-CAE robustness gate proof."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

BASE_DIR = Path(__file__).resolve().parent
ARTIFACT_DIR = Path(r"C:\Users\12556\.gemini\antigravity\brain\a68c4b0c-8fb7-4e91-8bf9-dcca0a0f7ec8")


def main() -> None:
    tr = json.loads((BASE_DIR / "step3_goal_search_trace.json").read_text(encoding="utf-8"))
    cands = tr["stage3_live_llm_repair_loop"]["evaluated_candidates"]
    lim = cands[0]["apdl_nominal"]["lim_cant_brep_mm"]
    soft_cap = float(tr["stage1_live_llm_requirement_parsing"]["turn1_llm_parsed"]["soft_mass_cap_kg"])

    # Also load live-verified S5 reserve reference from Step 3 ANSYS runs for trade-off context
    s5_nom_p = Path(r"E:\ANSYS_APDL_Workspace\runs\step2_param_study\swC_46_25kN_S5\apdl_audit.json")
    s5_meas_p = Path(r"E:\ANSYS_APDL_Workspace\runs\step3_goal_search\iter3_46_S5_measured_webs\apdl_audit.json")
    s5_nom = json.loads(s5_nom_p.read_text(encoding="utf-8"))["audit"]["key_responses"]
    s5_meas = json.loads(s5_meas_p.read_text(encoding="utf-8"))["audit"]["key_responses"]

    labels = [
        "R0\nS0 70×70×5\n(初始基准)",
        "R1\nS1 80×80×5\n(LLM首改)",
        "R2\nS2 80×80×6\n(w5 弦厚)",
        "R3\nS3 80×80×6\n(w6 门控拦)",
        "R4 ★\nS4 80×85×6\n(LLM接受)",
    ]
    x = np.arange(len(cands))
    uy_nom = [c["apdl_nominal"]["lc2_uytip_mm"] for c in cands]
    uy_meas = [c["apdl_measured_webs"]["lc2_uytip_mm"] if c["apdl_measured_webs"] else np.nan for c in cands]
    mass_nom = [c["apdl_nominal"]["mass_suspended_kg"] for c in cands]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.8, 6.0), dpi=300)
    fig.patch.set_facecolor("white")

    # ---------------- Panel (a): Live gpt-6.1-sol R0..R4 Deflection Progression ----------------
    w = 0.36
    bar_cols = ["#DC2626", "#F97316", "#F59E0B", "#3B82F6", "#16A34A"]
    bars_nom = ax1.bar(x - w / 2, uy_nom, width=w, color=bar_cols, alpha=0.88)
    meas_x = [xi + w / 2 for xi, v in zip(x, uy_meas) if not np.isnan(v)]
    meas_v = [v for v in uy_meas if not np.isnan(v)]
    meas_cols = ["#DC2626" if v > lim else "#15803D" for v in meas_v]
    bars_meas = ax1.bar(meas_x, meas_v, width=w, color=meas_cols, alpha=0.92, hatch="//", edgecolor="white")

    ax1.axhline(lim, color="#DC2626", ls="--", lw=1.8)
    ax1.axhspan(lim, 26.8, color="#FEE2E2", alpha=0.24)

    for idx_b, (rect, v) in enumerate(zip(bars_nom, uy_nom)):
        if idx_b == 4:
            ax1.text(rect.get_x() + rect.get_width() / 2, v - 0.35, f"{v:.2f}", ha="center", va="top",
                     fontsize=8.6, fontweight="bold", color="white")
        elif idx_b == 3:
            ax1.text(rect.get_x() + rect.get_width() / 2, lim + 0.22, f"{v:.2f}", ha="center", va="bottom",
                     fontsize=8.6, fontweight="bold", color="#1D4ED8")
        else:
            ax1.text(rect.get_x() + rect.get_width() / 2, v + 0.22, f"{v:.2f}", ha="center", va="bottom",
                     fontsize=8.6, fontweight="bold", color="#1E293B")
    for idx_m, (rect, v) in enumerate(zip(bars_meas, meas_v)):
        col = "#B91C1C" if v > lim else "#14532D"
        y_pos = max(v + 0.22, lim + 0.22)
        ax1.text(rect.get_x() + rect.get_width() / 2, y_pos, f"{v:.2f}", ha="center", va="bottom",
                 fontsize=8.6, fontweight="bold", color=col)

    ax1.annotate(
        "CAD–CAE 实体门控拦截 S3！\n名义仅余 +0.04 mm\n斜拉实测升至 21.00 mm (FAIL)",
        xy=(3 + w / 2, uy_meas[3] + 0.25),
        xytext=(2.15, 24.05),
        arrowprops=dict(arrowstyle="->", color="#B91C1C", lw=1.5),
        fontsize=8.1, fontweight="bold", color="#991B1B",
        bbox=dict(boxstyle="round,pad=0.33", fc="#FEF2F2", ec="#FCA5A5"),
    )

    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.6)
    ax1.set_ylabel("LC2 悬臂端竖向挠度 $|U_{Y,\\mathrm{tip}}|$ (mm)", fontsize=10.5)
    ax1.set_ylim(15.0, 26.8)
    ax1.grid(True, axis="y", ls=":", alpha=0.45)
    leg_handles = [
        Line2D([0], [0], color="#DC2626", ls="--", lw=1.8, label=f"JT/T 1430 严格 B-Rep 红线 L'/400 = {lim:.2f} mm"),
        Patch(facecolor="#3B82F6", alpha=0.88, label="名义截面实算（实心柱）"),
        Patch(facecolor="#15803D", alpha=0.92, hatch="//", edgecolor="white", label="实测斜拉 B-Rep 复算（斜纹柱；红=失守，绿=稳健通过）"),
    ]
    ax1.legend(handles=leg_handles, loc="lower left", fontsize=7.9, framealpha=0.95)
    ax1.set_title("(a) 真实 gpt-6.1-sol（零泄题）逐轮修正与斜拉门控实录", fontsize=10.8, fontweight="bold", pad=8)

    # ---------------- Panel (b): Search Trajectory in Mass vs Governing Deflection Space ----------------
    ax2.axvline(soft_cap, color="#D97706", ls="-.", lw=1.6, label=f"轻量化软目标线 ({soft_cap:.0f} kg)")
    ax2.axhline(lim, color="#DC2626", ls="--", lw=1.7, label=f"严格挠度红线 ({lim:.2f} mm)")
    ax2.axhspan(lim, 26.3, color="#FEE2E2", alpha=0.22)
    ax2.axvspan(5720, soft_cap, ymin=0.0, ymax=(lim - 18.0) / (26.3 - 18.0), color="#DCFCE7", alpha=0.28)

    gov_uy = [uy_meas[i] if not np.isnan(uy_meas[i]) else uy_nom[i] for i in range(len(cands))]
    for i in range(len(cands) - 1):
        ax2.annotate(
            "",
            xy=(mass_nom[i + 1], gov_uy[i + 1]),
            xytext=(mass_nom[i], gov_uy[i]),
            arrowprops=dict(arrowstyle="->", color="#475569", lw=1.5, shrinkA=6, shrinkB=7),
        )

    pt_specs = [
        ("X", "#DC2626", 110, (12, 4), "R0: S0 (5864kg, 24.90mm)"),
        ("X", "#EA580C", 110, (14, 6), "R1: S1 (6052kg, 22.96mm)"),
        ("X", "#D97706", 110, (14, 10), "R2: S2 (6344kg, 21.49mm)"),
        ("X", "#B91C1C", 125, (28, 34), "R3: S3 (6588kg, 实测 21.00mm)\n名义过线但斜拉门控 REJECT"),
        ("*", "#15803D", 280, (-192, -30), "R4 ★: S4 (6644kg, 实测 20.52mm)\nLLM 最终 ACCEPT（守住 6.7t + SW零冲突）"),
    ]
    for i, (mk, col, sz, (ox, oy), txt) in enumerate(pt_specs):
        ax2.scatter([mass_nom[i]], [gov_uy[i]], marker=mk, c=col, s=sz, edgecolors="white", lw=0.9, zorder=6)
        ax2.annotate(
            txt,
            (mass_nom[i], gov_uy[i]),
            xytext=(ox, oy),
            textcoords="offset points",
            fontsize=7.9,
            fontweight="bold" if i in (3, 4) else "normal",
            color="#14532D" if i == 4 else "#991B1B",
            arrowprops=dict(arrowstyle="-", color="#64748B", lw=0.9, shrinkA=2, shrinkB=5) if i >= 3 else None,
        )

    # Plot S5 reserve reference (mentioned by LLM as future reserve alternative)
    ax2.scatter([s5_nom["mass_tot_kg"]], [s5_meas["lc2_uytip_mm"]], marker="o", c="#0F766E", s=105, edgecolors="white", lw=0.9, zorder=5)
    ax2.annotate(
        f"储备备选 S5 ({s5_nom['mass_tot_kg']:.0f}kg, 实测 {s5_meas['lc2_uytip_mm']:.2f}mm)\nLLM 注明超 6.7t 且需核 H=100 门架",
        (s5_nom["mass_tot_kg"], s5_meas["lc2_uytip_mm"]),
        xytext=(-218, -22),
        textcoords="offset points",
        fontsize=7.7, color="#115E59",
        arrowprops=dict(arrowstyle="-", color="#64748B", lw=0.9, shrinkA=2, shrinkB=5),
    )

    ax2.text(
        5770, 18.45,
        "可行且守住 6.7 t 软目标区\n（唯一稳健解：S4）",
        fontsize=8.2, fontweight="bold", color="#15803D",
        bbox=dict(boxstyle="round,pad=0.3", fc="#DCFCE7", ec="#86EFAC", alpha=0.92),
    )

    ax2.set_xlabel("有限元悬挂主体质量 (kg)", fontsize=10.5)
    ax2.set_ylabel("裁决悬臂挠度（实测斜拉优先，mm）", fontsize=10.5)
    ax2.set_xlim(5720, 7060)
    ax2.set_ylim(18.0, 26.3)
    ax2.grid(True, ls=":", alpha=0.45)
    ax2.legend(loc="upper right", fontsize=8.2, framealpha=0.94)
    ax2.set_title("(b) 最小质量受约束搜索收敛轨迹与工程取舍", fontsize=10.8, fontweight="bold", pad=8)

    fig.suptitle("第 3 步真 LLM 闭环实录：gpt-6.1-sol（零泄题）× 冻结 2D × ANSYS 18.0（含斜拉 B-Rep 门控）联合验收",
                 fontsize=12.1, fontweight="bold", y=0.99)
    plt.tight_layout(rect=[0, 0, 1, 0.94])

    out_ws = BASE_DIR / "step3_closed_loop_trajectory.png"
    out_art = ARTIFACT_DIR / "step3_closed_loop_trajectory.png"
    fig.savefig(out_ws, dpi=300)
    shutil.copy2(out_ws, out_art)
    print(f"SAVED: {out_ws}")
    print(f"SAVED: {out_art}")


if __name__ == "__main__":
    main()
