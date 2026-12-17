#!/usr/bin/env python3
"""Plot Step 5 6-category multi-task verification: 3 unseen holdout bridge envelopes + mechanics summary."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

BASE_DIR = Path(__file__).resolve().parent
ARTIFACT_DIR = Path(r"C:\Users\12556\.gemini\antigravity\brain\a68c4b0c-8fb7-4e91-8bf9-dcca0a0f7ec8")
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from envelope_solver import BridgeCrossSectionInput, build_bridge_half_polygon, build_car_half_geometry  # noqa: E402


def _mirror_poly(pts):
    left = [(-s, y) for s, y in reversed(pts)]
    return left + list(pts)


def _draw_envelope(ax, bridge_inp: BridgeCrossSectionInput, n1: int, n2: int, title: str, badge: str, badge_col: str, extra_car=None):
    b_half, _ = build_bridge_half_polygon(bridge_inp)
    b_full = _mirror_poly(b_half)
    bx = [p[0] / 1000.0 for p in b_full] + [b_full[0][0] / 1000.0]
    by = [p[1] / 1000.0 for p in b_full] + [b_full[0][1] / 1000.0]
    ax.fill(bx, by, fc="#CBD5E1", ec="#475569", lw=1.4, alpha=0.75, label="桥梁断面")

    car = build_car_half_geometry(n1, n2)
    in_full = _mirror_poly(car["inner_steel_polyline"])
    out_full = _mirror_poly(car["outer_steel_polyline"])
    ax.plot([p[0] / 1000.0 for p in in_full], [p[1] / 1000.0 for p in in_full], "-", color="#0F4C81", lw=2.2, label=f"中选车体 ({n1},{n2})")
    ax.plot([p[0] / 1000.0 for p in out_full], [p[1] / 1000.0 for p in out_full], "-", color="#2563EB", lw=1.1, alpha=0.55)
    # Rails
    rs = car["rail_s_mm"] / 1000.0
    h = bridge_inp.walkway_to_soffit_mm / 1000.0
    ax.scatter([-rs, rs], [h, h], s=42, c="#DC2626", marker="s", zorder=6)

    if extra_car is not None:
        en1, en2 = extra_car
        ec = build_car_half_geometry(en1, en2)
        ef = _mirror_poly(ec["inner_steel_polyline"])
        ax.plot([p[0] / 1000.0 for p in ef], [p[1] / 1000.0 for p in ef], "--", color="#DC2626", lw=1.6, alpha=0.85, label=f"初始失配 ({en1},{en2})")

    ax.text(
        0.03, 0.94, badge, transform=ax.transAxes, va="top", ha="left",
        fontsize=8.0, fontweight="bold", color=badge_col,
        bbox=dict(boxstyle="round,pad=0.28", fc="white", ec=badge_col, alpha=0.92),
    )
    ax.set_title(title, fontsize=9.8, fontweight="bold", pad=6)
    ax.set_xlabel("横桥向坐标 s (m)", fontsize=8.8)
    ax.set_ylabel("竖向 y (m)", fontsize=8.8)
    ax.set_aspect("equal", adjustable="datalim")
    ax.grid(True, ls=":", alpha=0.4)
    ax.legend(loc="lower right", fontsize=7.5, framealpha=0.9)


def main() -> None:
    data = json.loads((BASE_DIR / "step5_multitask_results.json").read_text(encoding="utf-8"))
    by_id = {t["task_id"]: t for t in data["tasks"]}

    fig = plt.figure(figsize=(15.2, 9.6), dpi=300)
    fig.patch.set_facecolor("white")
    gs = fig.add_gridspec(2, 3, height_ratios=[1.0, 1.08], hspace=0.38, wspace=0.26)

    # Top row: 3 Brand-New Unseen Holdout Bridges (H1, H2, H3)
    h1 = BridgeCrossSectionInput(name="H1", bottom_width_mm=5800, web_top_width_mm=8000, deck_total_width_mm=12600, girder_height_mm=2200, rail_mode="free", walkway_to_soffit_mm=2000, rated_load_kn=15.0, inspection_targets=["soffit", "web", "wing_soffit"])
    t1_m = by_id["T1_ROUTINE_UNSEEN_COMPACT"]["mechanics_loop"]["final_candidate"]["apdl_nominal"]
    _draw_envelope(
        fig.add_subplot(gs[0, 0]), h1, 3, 4,
        "(a) T1 留出未见断面 H1 (12.6m 常规)",
        f"自动缩型 (3,4) G=3.15m\n净距+302mm | {t1_m['mass_suspended_kg']:.0f}kg\nUY={t1_m['lc2_uytip_mm']:.2f}/{t1_m['lim_cant_brep_mm']:.2f}mm PASS",
        "#15803D",
    )

    h2 = BridgeCrossSectionInput(name="H2", bottom_width_mm=8000, web_top_width_mm=11200, deck_total_width_mm=18200, girder_height_mm=3300, wing_root_thick_mm=450, wing_tip_thick_mm=250, rail_mode="fixed", rail_gauge_mm=5250, walkway_to_soffit_mm=2000, rated_load_kn=18.0, inspection_targets=["soffit"])
    t3a_fc = by_id["T3_SCOPE_CHANGE_UNSEEN"]["phase_a_soffit_only"]["mechanics_loop"]["final_candidate"]
    t3a_m = t3a_fc["apdl_measured_webs"] or t3a_fc["apdl_nominal"]
    _draw_envelope(
        fig.add_subplot(gs[0, 1]), h2, 5, 6,
        "(b) T3 留出未见断面 H2 (18.2m 范围变更)",
        f"A仅梁底: (5,6)+{t3a_fc['spec_id']} PASS\n实测UY={t3a_m['lc2_uytip_mm']:.2f}/{t3a_m['lim_cant_brep_mm']:.2f}mm\nB加腹板: 固定5.25m轨→无解拒判",
        "#B45309",
    )

    h3 = BridgeCrossSectionInput(name="H3", bottom_width_mm=6400, web_top_width_mm=8600, deck_total_width_mm=13800, girder_height_mm=2400, rail_mode="free", walkway_to_soffit_mm=1900, rated_load_kn=15.70, inspection_targets=["soffit", "web", "wing_soffit"])
    t5_fc = by_id["T5_MISSING_INPUT_UNSEEN"]["mechanics_loop"]["final_candidate"]
    t5_m = t5_fc["apdl_nominal"]
    _draw_envelope(
        fig.add_subplot(gs[0, 2]), h3, 4, 4,
        "(c) T5 留出未见断面 H3 (13.8m 3项缺项追问)",
        f"追问补全(1.6吨=15.70kN)\n选 (4,4)+{t5_fc['spec_id']} | {t5_m['mass_suspended_kg']:.0f}kg\nUY={t5_m['lc2_uytip_mm']:.2f}/{t5_m['lim_cant_brep_mm']:.2f}mm PASS",
        "#15803D",
    )

    # Bottom-left: T4 Dual-Layer Repair (5,6) -> (4,6)
    b4 = BridgeCrossSectionInput(name="T4", bottom_width_mm=7400, web_top_width_mm=11000, deck_total_width_mm=17600, girder_height_mm=3400, wing_root_thick_mm=450, wing_tip_thick_mm=250, rail_mode="free", walkway_to_soffit_mm=2000, rated_load_kn=20.0, inspection_targets=["soffit", "web", "wing_soffit"])
    t4_fc = by_id["T4_DUAL_LAYER_COVERAGE_AND_LOAD"]["layer2_mechanics_repair"]["final_candidate"]
    t4_m = t4_fc["apdl_measured_webs"] or t4_fc["apdl_nominal"]
    _draw_envelope(
        fig.add_subplot(gs[1, 0]), b4, 4, 6,
        "(d) T4 跨双层修正: (5,6)覆盖超限 → (4,6)+截面",
        f"层1: N1 5→4 (覆盖3466→3188mm)\n层2: 20kN升级至 {t4_fc['spec_id']} PASS\nUY={t4_m['lc2_uytip_mm']:.2f}/{t4_m['lim_cant_brep_mm']:.2f}mm",
        "#0F4C81",
        extra_car=(5, 6),
    )

    # Bottom-middle & right: Unified Mechanics Utilization & Mass Bar Chart across all feasible tasks (T1..T5)
    ax_bar = fig.add_subplot(gs[1, 1:])
    t2_s3 = json.loads((BASE_DIR / "step3_goal_search_trace.json").read_text(encoding="utf-8"))
    t2_cands = t2_s3["stage3_live_llm_repair_loop"]["evaluated_candidates"]
    t2_init = t2_cands[0]["apdl_nominal"]
    t2_fin = t2_cands[-1]["apdl_measured_webs"]

    t4_hist = by_id["T4_DUAL_LAYER_COVERAGE_AND_LOAD"]["layer2_mechanics_repair"]["evaluated_candidates"]
    t4_init = t4_hist[0]["apdl_nominal"]
    t4_fin = t4_fc["apdl_measured_webs"] or t4_fc["apdl_nominal"]

    t3a_hist = by_id["T3_SCOPE_CHANGE_UNSEEN"]["phase_a_soffit_only"]["mechanics_loop"]["evaluated_candidates"]
    t3a_init = t3a_hist[0]["apdl_nominal"]
    t3a_fin = t3a_fc["apdl_measured_webs"] or t3a_fc["apdl_nominal"]

    task_names = [
        "T1 (未见H1)\n(3,4) 15kN\nS0 一次通过",
        "T2 (第3步重载)\n(4,6) 25kN\nS0→S4 实体稳健",
        f"T3-A (未见H2)\n(5,6) 18kN 梁底\nS0→{t3a_fc['spec_id']}",
        f"T4 (跨双层)\n(5,6)→(4,6) 20kN\nS0→{t4_fc['spec_id']}",
        "T5 (未见H3)\n(4,4) 15.69kN\n3缺项追问→S0",
    ]
    init_util = [
        t1_m["cant_util_pct"],
        t2_init["cant_util_pct"],
        t3a_init["cant_util_pct"],
        t4_init["cant_util_pct"],
        t5_m["cant_util_pct"],
    ]
    fin_util = [
        t1_m["cant_util_pct"],
        t2_fin["cant_util_pct"],
        t3a_fin["cant_util_pct"],
        t4_fin["cant_util_pct"],
        t5_m["cant_util_pct"],
    ]
    fin_mass = [
        t1_m["mass_suspended_kg"],
        t2_cands[-1]["apdl_nominal"]["mass_suspended_kg"],
        t3a_fc["apdl_nominal"]["mass_suspended_kg"],
        t4_fc["apdl_nominal"]["mass_suspended_kg"],
        t5_m["mass_suspended_kg"],
    ]

    xi = np.arange(len(task_names))
    bw = 0.34
    b_init = ax_bar.bar(xi - bw / 2, init_util, width=bw, color="#94A3B8", alpha=0.82, label="初始基准 S0 悬臂挠度利用率 (%)")
    b_fin = ax_bar.bar(xi + bw / 2, fin_util, width=bw, color="#16A34A", alpha=0.90, label="最终验收方案悬臂挠度利用率 (%)")
    ax_bar.axhline(100.0, color="#DC2626", ls="--", lw=1.7, label="JT/T 1430 严格 B-Rep 红线 (100%)")

    for r, v in zip(b_init, init_util):
        if 94.0 <= v <= 100.0:
            ax_bar.text(r.get_x() + r.get_width() / 2, v - 3.0, f"{v:.1f}%", ha="center", va="top", fontsize=8.1, fontweight="bold", color="white")
        else:
            col = "#B91C1C" if v > 100 else "#334155"
            ax_bar.text(r.get_x() + r.get_width() / 2, v + 1.8, f"{v:.1f}%", ha="center", va="bottom", fontsize=8.2, fontweight="bold" if v > 100 else "normal", color=col)
    for r, v, m_kg in zip(b_fin, fin_util, fin_mass):
        y_txt = max(v + 1.8, 102.2) if v >= 95.0 else v + 1.8
        ax_bar.text(r.get_x() + r.get_width() / 2, y_txt, f"{v:.1f}%\n({m_kg/1000:.2f}t)", ha="center", va="bottom", fontsize=8.0, fontweight="bold", color="#14532D")

    ax_bar.set_xticks(xi)
    ax_bar.set_xticklabels(task_names, fontsize=8.6)
    ax_bar.set_ylabel("悬臂端刚度利用率 |UY_tip| / (L'/400) (%)", fontsize=10.0)
    ax_bar.set_ylim(0, 142)
    ax_bar.grid(True, axis="y", ls=":", alpha=0.45)
    ax_bar.legend(loc="upper right", fontsize=8.3, framealpha=0.94)
    ax_bar.set_title("(e) 全部可落地任务（T1–T5）初始 vs 最终闭环刚度利用率与整车质量（T6 28m 扁平梁 30/30 正确拒判）", fontsize=10.2, fontweight="bold", pad=6)

    fig.suptitle("第 5 步多任务泛化验证：6 类工程场景（含 3 个全新未见桥梁断面）真实 gpt-6.1-sol × ANSYS 18.0 全闭环实测",
                 fontsize=12.6, fontweight="bold", y=0.985)
    plt.tight_layout(rect=[0, 0, 1, 0.955])

    out_ws = BASE_DIR / "step5_multitask_verification.png"
    out_art = ARTIFACT_DIR / "step5_multitask_verification.png"
    fig.savefig(out_ws, dpi=300)
    shutil.copy2(out_ws, out_art)
    print(f"SAVED: {out_ws}")
    print(f"SAVED: {out_art}")


if __name__ == "__main__":
    main()
