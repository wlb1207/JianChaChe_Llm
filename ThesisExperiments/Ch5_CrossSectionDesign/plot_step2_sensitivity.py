#!/usr/bin/env python3
"""Generate publication-grade 2x2 parameter sensitivity & Pareto spec-catalog figure for Step 2."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

BASE_DIR = Path(__file__).resolve().parent
ARTIFACT_DIR = Path(r"C:\Users\12556\.gemini\antigravity\brain\a68c4b0c-8fb7-4e91-8bf9-dcca0a0f7ec8")


def main() -> None:
    study = json.loads((BASE_DIR / "step2_param_study_results.json").read_text(encoding="utf-8"))
    catalog = json.loads((BASE_DIR / "step2_candidate_spec_catalog.json").read_text(encoding="utf-8"))
    rows = study["apdl_orthogonal_sweeps"]

    sw_a = sorted([r for r in rows if r["sweep"] == "SweepA_N1"], key=lambda r: r["n1"])
    sw_b = sorted(
        [r for r in rows if r["n1"] == 4 and r["spec_id"] == "S0" and abs(r["live_kn"] - 15.69) < 0.1],
        key=lambda r: r["n2"],
    )
    sw_b_res = [r for r in rows if r["sweep"] == "SweepB_N2_Rescue"]
    sw_c = [r for r in rows if r["sweep"] == "SweepC_Section"]

    fig, axes = plt.subplots(2, 2, figsize=(14.5, 10.2), dpi=300)
    fig.patch.set_facecolor("white")
    ((ax1, ax2), (ax3, ax4)) = axes

    # ---------------- Panel (a): 2D Geometric Sensitivity on Test-1A (17.6m wide box) ----------------
    t1a_n2 = study["geometry_2d_study"]["test1a_n2_sweep_fixed_n1_4"]
    n2_g = [x["n2"] for x in t1a_n2]
    clr_g = [x["min_clearance_mm"] for x in t1a_n2]
    rch_g = [x["worst_reach_mm"] for x in t1a_n2]

    ax1.axhline(150.0, color="#DC2626", ls="--", lw=1.3, alpha=0.85, label="防撞净距红线 (150 mm)")
    ax1.fill_between([2.7, 7.3], -2800, 150, color="#FEE2E2", alpha=0.35)
    ax1.plot(n2_g, clr_g, "o-", color="#0F4C81", lw=2.3, ms=7.5, label="桥-车最小净距 (mm)")
    clr_offs = {3: (24, -10), 4: (-24, 10), 5: (-18, 8), 6: (0, 10), 7: (0, 10)}
    for x, y in zip(n2_g, clr_g):
        ox, oy = clr_offs.get(x, (0, 8))
        ax1.annotate(f"{y:+.0f}", (x, y), xytext=(ox, oy), textcoords="offset points",
                     ha="center", fontsize=8.8, fontweight="bold", color="#0F4C81")
    ax1.set_xlabel("斜臂节数 $N_2$（固定中跨 $N_1=4$, 轨距 $G=4.20\\,\\mathrm{m}$）", fontsize=10.5)
    ax1.set_ylabel("桥-车最小防撞净距 (mm)", fontsize=10.5, color="#0F4C81")
    ax1.set_xticks(n2_g)
    ax1.set_xlim(2.7, 7.3)
    ax1.set_ylim(-2800, 1450)
    ax1.grid(True, ls=":", alpha=0.45)

    ax1r = ax1.twinx()
    ax1r.axhline(3300.0, color="#D97706", ls="-.", lw=1.3, alpha=0.85, label="可达覆盖上限 (3300 mm)")
    ax1r.plot(n2_g, rch_g, "s--", color="#15803D", lw=2.0, ms=6.8, label="最远检修覆盖距 (mm)")
    rch_offs = {3: (22, 13), 4: (24, -12), 5: (0, -14), 6: (0, -14), 7: (0, -14)}
    for x, y in zip(n2_g, rch_g):
        ox, oy = rch_offs.get(x, (0, 7))
        ax1r.annotate(f"{y:.0f}", (x, y), xytext=(ox, oy), textcoords="offset points",
                      ha="center", fontsize=8.5, color="#15803D")
    ax1r.set_ylabel("全断面最远检修距离 (mm)", fontsize=10.5, color="#15803D")
    ax1r.set_ylim(2000, 4150)

    # Highlight minimum-mass feasible point (4,6) and secondary 2D-feasible point (4,7)
    ax1.scatter([6], [clr_g[n2_g.index(6)]], s=190, facecolors="none", edgecolors="#16A34A", lw=2.5, zorder=6)
    ax1.scatter([7], [clr_g[n2_g.index(7)]], s=170, facecolors="none", edgecolors="#16A34A", lw=1.5, ls="--", zorder=6)
    ax1.annotate("最轻几何可行解 (4,6)\n（(4,7)亦可行但重+441 kg且挠度超限）", xy=(6, clr_g[n2_g.index(6)]), xytext=(3.15, 760),
                 arrowprops=dict(arrowstyle="->", color="#16A34A", lw=1.4),
                 fontsize=8.6, fontweight="bold", color="#15803D",
                 bbox=dict(boxstyle="round,pad=0.32", fc="#DCFCE7", ec="#86EFAC"))
    lines_1, labels_1 = ax1.get_legend_handles_labels()
    lines_1r, labels_1r = ax1r.get_legend_handles_labels()
    ax1.legend(lines_1 + lines_1r, labels_1 + labels_1r, loc="lower right", fontsize=8.2, framealpha=0.92)
    ax1.set_title("(a) 固定轨距 4.20 m 下 $N_2$ 对防撞净距与覆盖距的解耦规律 (Test-1A)", fontsize=11.2, fontweight="bold", pad=8)

    # ---------------- Panel (b): Sweep B (N2 Mechanics & Bottleneck at Fixed G=4.20m) ----------------
    n2_b = [r["n2"] for r in sw_b]
    uy_b = [r["lc2_uytip_mm"] for r in sw_b]
    lim_b = [r["lim_cant_brep_mm"] for r in sw_b]
    f1_b = [r["f_mode1_hz"] for r in sw_b]

    ax2.plot(n2_b, lim_b, "--", color="#DC2626", lw=1.8, label="JT/T 1430 严格 B-Rep 限值 $L'/400$")
    ax2.plot(n2_b, uy_b, "o-", color="#0F4C81", lw=2.4, ms=7.5, label="S0 (70×70×5) LC2 悬臂挠度 $|U_{Y,\\mathrm{tip}}|$")
    uy_offs = {3: (0, -14), 4: (0, -14), 5: (0, -14), 6: (-16, 8), 7: (0, 8)}
    for x, y, l_v in zip(n2_b, uy_b, lim_b):
        clr_txt = "#DC2626" if y > l_v else "#0F4C81"
        ox, oy = uy_offs.get(x, (0, -14))
        ax2.annotate(f"{y:.2f}", (x, y), xytext=(ox, oy), textcoords="offset points",
                     ha="center", fontsize=8.8, fontweight="bold", color=clr_txt)
    if sw_b_res:
        rr = sw_b_res[0]
        ax2.scatter([rr["n2"]], [rr["lc2_uytip_mm"]], marker="*", s=220, color="#16A34A", zorder=7,
                    label=f"S5 (80×100×6+w6) 截面补强挽救 ({rr['lc2_uytip_mm']:.2f} mm)")
        ax2.annotate(f"S5补强: {rr['lc2_uytip_mm']:.2f} mm\n(F1→{rr['f_mode1_hz']:.2f} Hz)", xy=(rr["n2"], rr["lc2_uytip_mm"]),
                     xytext=(5.55, 13.7),
                     arrowprops=dict(arrowstyle="->", color="#16A34A", lw=1.3),
                     fontsize=8.4, fontweight="bold", color="#15803D",
                     bbox=dict(boxstyle="round,pad=0.26", fc="#DCFCE7", ec="#86EFAC"))
    ax2.set_xlabel("斜臂节数 $N_2$（固定 $N_1=4$, $G=4.20\\,\\mathrm{m}$, 载荷 $15.69\\,\\mathrm{kN}$）", fontsize=10.5)
    ax2.set_ylabel("LC2 悬臂端竖向挠度 (mm)", fontsize=10.5, color="#0F4C81")
    ax2.set_xticks(n2_b)
    ax2.set_xlim(2.7, 7.3)
    ax2.set_ylim(4.0, max(max(uy_b), max(lim_b)) + 5.8)
    ax2.grid(True, ls=":", alpha=0.45)

    ax2r = ax2.twinx()
    ax2r.plot(n2_b, f1_b, "^:", color="#7C3AED", lw=1.9, ms=6.8, label="满载预应力一阶频率 $F_1$ (Hz)")
    f1_offs = {3: (20, 6), 4: (20, 6), 5: (0, -14), 6: (18, 6), 7: (-8, 9)}
    for x, y in zip(n2_b, f1_b):
        ox, oy = f1_offs.get(x, (0, 7))
        ax2r.annotate(f"{y:.2f}Hz", (x, y), xytext=(ox, oy), textcoords="offset points",
                      ha="center", fontsize=8.3, color="#7C3AED")
    ax2r.axhline(1.0, color="#7C3AED", ls=":", lw=1.2, alpha=0.65)
    ax2r.text(3.75, 0.915, "一阶频率下限 1.0 Hz", fontsize=8.0, color="#7C3AED", alpha=0.90)
    ax2r.set_ylabel("一阶自振频率 $F_1$ (Hz, PSTRES ON)", fontsize=10.5, color="#7C3AED")
    ax2r.set_ylim(0.85, max(f1_b) + 0.50)

    l2a, lb2a = ax2.get_legend_handles_labels()
    l2b, lb2b = ax2r.get_legend_handles_labels()
    ax2.legend(l2a + l2b, lb2a + lb2b, loc="upper left", fontsize=8.1, framealpha=0.92)
    ax2.set_title("(b) 斜臂节数 $N_2$ 对悬臂挠度与一阶模态的影响（刚度最先触顶）", fontsize=11.2, fontweight="bold", pad=8)

    # ---------------- Panel (c): Sweep A (Pure N1 Sensitivity at Fixed N2=5) ----------------
    n1_a = [r["n1"] for r in sw_a]
    uy_tip_a = [r["lc2_uytip_mm"] for r in sw_a]
    uy_mid_a = [r["lc2_uymid_mm"] for r in sw_a]
    mass_a = [r["mass_suspended_kg"] for r in sw_a]
    gauges_a = [r["l_span_mm"] / 1000.0 for r in sw_a]

    x_idx = np.arange(len(n1_a))
    w = 0.34
    b1 = ax3.bar(x_idx - w / 2, uy_tip_a, width=w, color="#2563EB", alpha=0.88, label="LC2 悬臂挠度 $|U_{Y,\\mathrm{tip}}|$ (mm)")
    b2 = ax3.bar(x_idx + w / 2, [m * 10.0 for m in uy_mid_a], width=w, color="#0D9488", alpha=0.85, label="LC2 跨中挠度 ×10 (mm)")
    ax3.axhline(sw_a[0]["lim_cant_brep_mm"], color="#DC2626", ls="--", lw=1.5, label=f"悬臂限值 $L'/400={sw_a[0]['lim_cant_brep_mm']:.2f}$ mm")
    for rect, val in zip(b1, uy_tip_a):
        ax3.text(rect.get_x() + rect.get_width() / 2, val + 0.35, f"{val:.2f}", ha="center", va="bottom", fontsize=8.5, fontweight="bold", color="#1D4ED8")
    for rect, val in zip(b2, uy_mid_a):
        ax3.text(rect.get_x() + rect.get_width() / 2, val * 10.0 + 0.35, f"{val:.2f}", ha="center", va="bottom", fontsize=8.3, color="#0F766E")

    ax3.set_xticks(x_idx)
    ax3.set_xticklabels([f"$N_1={n}$\n(G={g:.2f}m)" for n, g in zip(n1_a, gauges_a)], fontsize=9.2)
    ax3.set_ylabel("挠度响应 (mm；跨中柱按 ×10 放大便于对比)", fontsize=10.0)
    ax3.set_ylim(0, 23.5)
    ax3.grid(True, axis="y", ls=":", alpha=0.45)

    ax3r = ax3.twinx()
    ax3r.plot(x_idx, mass_a, "D-", color="#EA580C", lw=2.2, ms=6.8, label="有限元悬挂主体质量 (kg)")
    mass_offs = [(24, -4), (24, -10), (26, -12), (0, 9)]
    for xi, mv, (ox, oy) in zip(x_idx, mass_a, mass_offs):
        ax3r.annotate(f"{mv:.0f} kg", (xi, mv), xytext=(ox, oy), textcoords="offset points",
                      ha="center", fontsize=8.6, fontweight="bold", color="#C2410C")
    ax3r.set_ylabel("有限元悬挂主体质量 (kg)", fontsize=10.3, color="#C2410C")
    ax3r.set_ylim(4650, 6180)

    l3a, lb3a = ax3.get_legend_handles_labels()
    l3b, lb3b = ax3r.get_legend_handles_labels()
    ax3.legend(l3a + l3b, lb3a + lb3b, loc="upper left", fontsize=8.1, framealpha=0.92)
    ax3.set_title("(c) 固定斜臂 $N_2=5$ 下中跨节数 $N_1$ 的力学灵敏度（主要控轨距与自重）", fontsize=11.2, fontweight="bold", pad=8)

    # ---------------- Panel (d): Sweep C Member-Section Pareto Frontier (4,6) @ 25 kN ----------------
    masses_c = [r["mass_suspended_kg"] for r in sw_c]
    uys_c = [r["lc2_uytip_mm"] for r in sw_c]
    sids_c = [r["spec_id"] for r in sw_c]
    pass_c = [r["overall_pass"] for r in sw_c]
    lim_46 = sw_c[0]["lim_cant_brep_mm"]

    ax4.axhline(lim_46, color="#DC2626", ls="--", lw=1.7, label=f"严格 B-Rep 挠度红线 $L'/400={lim_46:.2f}$ mm")
    ax4.axhspan(lim_46, max(uys_c) + 1.5, color="#FEE2E2", alpha=0.30)
    ax4.axhspan(min(uys_c) - 1.2, lim_46, color="#DCFCE7", alpha=0.28)
    ax4.plot(masses_c, uys_c, "-", color="#94A3B8", lw=1.4, zorder=2)

    offsets = {
        "S0": (12, 3),
        "S1": (12, 5),
        "S2": (18, 22),
        "S3": (36, 26),
        "S4": (-168, -20),
        "S5": (-165, -20),
        "S6": (10, 18),
    }
    short_lbl = {
        "S0": "S0 70×70×5",
        "S1": "S1 80×80×5",
        "S2": "S2 80×80×6(w5)",
        "S3": "S3 80×80×6(w6)",
        "S4": "S4 80×85×6★(SW零冲突)",
        "S5": "S5 80×100×6",
        "S6": "S6 100×100×6",
    }
    for m, u, sid, ok in zip(masses_c, uys_c, sids_c, pass_c):
        col = "#15803D" if ok else "#DC2626"
        mk = "*" if sid == "S4" else ("o" if ok else "X")
        sz = 230 if sid == "S4" else 95
        ax4.scatter([m], [u], c=col, marker=mk, s=sz, edgecolors="white", lw=0.8, zorder=5)
        ox, oy = offsets.get(sid, (6, 6))
        need_arrow = sid in ("S2", "S3", "S4", "S5", "S6")
        ax4.annotate(
            f"{short_lbl[sid]}\n({m:.0f}kg, {u:.2f}mm)",
            (m, u),
            xytext=(ox, oy),
            textcoords="offset points",
            fontsize=8.0,
            fontweight="bold" if sid in ("S4", "S5") else "normal",
            color="#14532D" if ok else "#991B1B",
            arrowprops=dict(arrowstyle="-", color="#64748B", lw=0.9, shrinkA=2, shrinkB=4) if need_arrow else None,
        )

    # Annotate S2 -> S3 pure web_t effect
    r_s2 = next(r for r in sw_c if r["spec_id"] == "S2")
    r_s3 = next(r for r in sw_c if r["spec_id"] == "S3")
    ax4.annotate("", xy=(r_s3["mass_suspended_kg"], r_s3["lc2_uytip_mm"]),
                 xytext=(r_s2["mass_suspended_kg"], r_s2["lc2_uytip_mm"]),
                 arrowprops=dict(arrowstyle="->", color="#2563EB", lw=1.7))

    ax4.text(
        6635, 23.25,
        "局部比刚度效率对比：\n• 腹杆 5→6mm (S2→S3): -0.79 mm (+244 kg)\n• 强轴增高 H (S3→S5): 0.73–0.83 mm/100kg\n• 弦杆增宽 B (S5→S6): 0.38 mm/100kg (效率减半)",
        fontsize=7.7, color="#1E3A8A",
        bbox=dict(boxstyle="round,pad=0.35", fc="#EFF6FF", ec="#93C5FD", alpha=0.95),
    )

    ax4.set_xlabel("有限元悬挂主体质量 (kg)", fontsize=10.5)
    ax4.set_ylabel("LC2 悬臂端竖向挠度 (mm)", fontsize=10.5)
    ax4.set_xlim(min(masses_c) - 120, max(masses_c) + 410)
    ax4.set_ylim(min(uys_c) - 1.15, max(uys_c) + 1.45)
    ax4.grid(True, ls=":", alpha=0.45)
    ax4.legend(loc="upper right", fontsize=8.5, framealpha=0.92)
    ax4.set_title("(d) GB/T 6728 候选规格库质量–挠度前沿 ((4,6) @ 25 kN，强轴高度效率显著优于增宽)", fontsize=11.0, fontweight="bold", pad=8)

    fig.suptitle("JC-GD-NG 单层不可伸缩检查车参数影响规律、主导约束瓶颈与候选规格库（16 组全口径 ANSYS 18.0 实算）",
                 fontsize=13.2, fontweight="bold", y=0.985)
    plt.tight_layout(rect=[0, 0, 1, 0.96])

    out_ws = BASE_DIR / "step2_param_sensitivity_laws.png"
    out_art = ARTIFACT_DIR / "step2_param_sensitivity_laws.png"
    fig.savefig(out_ws, dpi=300)
    shutil.copy2(out_ws, out_art)
    print(f"SAVED: {out_ws}")
    print(f"SAVED: {out_art}")


if __name__ == "__main__":
    main()
