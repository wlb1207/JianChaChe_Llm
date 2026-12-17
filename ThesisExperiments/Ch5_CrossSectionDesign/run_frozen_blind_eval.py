"""Run frozen envelope_solver.py on Dev-1 + unsealed held-out Test-1A, Test-1B, Test-2
and render a 3-panel 2D cross-section envelope & conflict diagnostic figure.
"""
import hashlib
import json
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches

from envelope_solver import (
    BridgeCrossSectionInput,
    build_bridge_half_polygon,
    build_car_half_geometry,
    solve_cross_section,
)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

OUT_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch5_CrossSectionDesign"
ART_PNG = r"C:\Users\12556\.gemini\antigravity\brain\a68c4b0c-8fb7-4e91-8bf9-dcca0a0f7ec8\envelope_3bridges_frozen.png"
OUT_JSON = os.path.join(OUT_DIR, "frozen_blind_eval_results.json")

CASES = [
    BridgeCrossSectionInput(
        name="Dev-1_StandardBox_15m",
        bottom_width_mm=6800, web_top_width_mm=9000, deck_total_width_mm=15000,
        girder_height_mm=2600, wing_root_thick_mm=400, wing_tip_thick_mm=220,
        rail_mode="fixed", rail_gauge_mm=4200, walkway_to_soffit_mm=2000,
        rated_load_kn=15.0, inspection_targets=["soffit", "web", "wing_soffit"],
    ),
    BridgeCrossSectionInput(
        name="Test-1A_WideBox_17p6m_FixedRail",
        bottom_width_mm=7400, web_top_width_mm=11000, deck_total_width_mm=17600,
        girder_height_mm=3400, wing_root_thick_mm=450, wing_tip_thick_mm=250,
        rail_mode="fixed", rail_gauge_mm=4200, walkway_to_soffit_mm=2000,
        rated_load_kn=15.0, inspection_targets=["soffit", "web", "wing_soffit"],
    ),
    BridgeCrossSectionInput(
        name="Test-1B_WideBox_17p6m_FreeRail_25kN",
        bottom_width_mm=7400, web_top_width_mm=11000, deck_total_width_mm=17600,
        girder_height_mm=3400, wing_root_thick_mm=450, wing_tip_thick_mm=250,
        rail_mode="free", rail_gauge_mm=None, walkway_to_soffit_mm=2000,
        rated_load_kn=25.0, inspection_targets=["soffit", "web", "wing_soffit"],
    ),
    BridgeCrossSectionInput(
        name="Test-2A_FlatSteelBox_28m_FixedRail",
        bottom_width_mm=18000, web_top_width_mm=None, deck_total_width_mm=28000,
        girder_height_mm=3000, is_streamlined_box=True, nose_tip_height_mm=2400,
        rail_mode="fixed", rail_gauge_mm=4200, walkway_to_soffit_mm=2000,
        rated_load_kn=15.0, inspection_targets=["soffit", "web", "wing_soffit"],
    ),
    BridgeCrossSectionInput(
        name="Test-2B_FlatSteelBox_28m_FreeRail",
        bottom_width_mm=18000, web_top_width_mm=None, deck_total_width_mm=28000,
        girder_height_mm=3000, is_streamlined_box=True, nose_tip_height_mm=2400,
        rail_mode="free", rail_gauge_mm=None, walkway_to_soffit_mm=2000,
        rated_load_kn=15.0, inspection_targets=["soffit", "web", "wing_soffit"],
    ),
]


def mirror_poly(pts):
    """Build full symmetric closed polygon from right-half points starting/ending on s=0."""
    right = list(pts)
    left = [(-x, y) for x, y in reversed(pts[1:-1])]
    return right + left


def mirror_line(pts):
    return [(-x, y) for x, y in reversed(pts)] + list(pts)


def plot_panel(ax, inp, res, title_cn, accent_color):
    poly_r, _ = build_bridge_half_polygon(inp)
    full_br = mirror_poly(poly_r)
    xs = [p[0] / 1000.0 for p in full_br]
    ys = [p[1] / 1000.0 for p in full_br]
    ax.fill(xs, ys, facecolor="#cbd5e1", edgecolor="#334155", linewidth=1.6, label="桥梁断面", zorder=2)

    if res["status"] == "CANDIDATES_FOUND":
        cand = res["recommended"]
        status_tag = f"初筛通过: 推荐 (N1={cand['n1']}, N2={cand['n2']})\n共 {res['feasible_count']} 个可行解 | 估重 {cand['est_mass_kg']:.0f} kg"
        car_color = accent_color
    else:
        cand = res["nearest_misses"][0]
        status_tag = f"模板无解 (INFEASIBLE_IN_TEMPLATE)\n最近落选 (N1={cand['n1']}, N2={cand['n2']}): {cand['violations'][0]['code']}"
        car_color = "#dc2626"

    car = build_car_half_geometry(cand["n1"], cand["n2"])
    # Draw car truss shell (inner & outer envelopes)
    in_full = mirror_line(car["inner_steel_polyline"])
    out_full = mirror_line(car["outer_steel_polyline"])
    ax.plot([p[0] / 1000.0 for p in in_full], [p[1] / 1000.0 for p in in_full],
            color=car_color, linewidth=2.0, label="检查车内防撞轮廓", zorder=4)
    ax.plot([p[0] / 1000.0 for p in out_full], [p[1] / 1000.0 for p in out_full],
            color=car_color, linewidth=1.2, linestyle="--", alpha=0.8, label="检查车外轮廓", zorder=3)

    # Standing walkway / stair lines
    for (ax0, ay0), (bx0, by0) in car["standing_segments"]:
        for sign in (-1.0, 1.0):
            ax.plot([sign * ax0 / 1000.0, sign * bx0 / 1000.0], [ay0 / 1000.0, by0 / 1000.0],
                    color="#0f766e", linewidth=2.2, alpha=0.85, zorder=5)

    # Rail hanger points
    rs = car["rail_s_mm"] / 1000.0
    ax.scatter([-rs, rs], [inp.walkway_to_soffit_mm / 1000.0] * 2,
               color="#1d4ed8", marker="v", s=65, zorder=6, label=f"轨道中心 (轨距 {car['rail_gauge_mm']/1000:.2f} m)")

    # Highlight clearance or conflict point (clean non-overlapping boxed callouts!)
    if res["status"] == "CANDIDATES_FOUND":
        cp = cand["clearance_point_bridge_mm"]
        ax.scatter([cp[0] / 1000.0], [cp[1] / 1000.0], color="#16a34a", s=70, zorder=7)
        ax.annotate(f"最小净距 {cand['min_clearance_mm']:.0f} mm",
                    xy=(cp[0] / 1000.0, cp[1] / 1000.0),
                    xytext=(cp[0] / 1000.0 - 6.8, cp[1] / 1000.0 + 2.3),
                    fontsize=9, fontweight="bold", color="#15803d",
                    bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#16a34a", alpha=0.92),
                    arrowprops=dict(arrowstyle="->", color="#16a34a", lw=1.3))
    else:
        offsets = [(-9.5, 3.3), (-11.2, 1.5)]
        for idx, v in enumerate(cand["violations"][:2]):
            if "conflict_point_mm" in v:
                cp = v["conflict_point_mm"]
                dx, dy = offsets[idx]
                ax.scatter([cp[0] / 1000.0], [cp[1] / 1000.0], color="#dc2626", marker="X", s=110, zorder=8)
                ax.annotate(f"{v['code']} (违约 {v['violation_mm']:.0f} mm)",
                            xy=(cp[0] / 1000.0, cp[1] / 1000.0),
                            xytext=(cp[0] / 1000.0 + dx, cp[1] / 1000.0 + dy),
                            fontsize=8.3, fontweight="bold", color="#b91c1c",
                            bbox=dict(boxstyle="round,pad=0.22", fc="#fff1f2", ec="#dc2626", alpha=0.94),
                            arrowprops=dict(arrowstyle="->", color="#dc2626", lw=1.3))

    ax.set_title(f"{title_cn}\n{status_tag}", fontsize=10.5, fontweight="bold", pad=8)
    ax.set_xlabel("横桥向 s (m)", fontsize=9.5)
    ax.set_ylabel("相对踏面高程 y (m)", fontsize=9.5)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(-15.5, 15.5)
    ax.set_ylim(-1.2, 10.5)
    ax.grid(True, linestyle=":", alpha=0.5)
    ax.legend(loc="lower center", fontsize=7.5, framealpha=0.9, ncol=2)


def main():
    solver_path = os.path.join(OUT_DIR, "envelope_solver.py")
    sha = hashlib.sha256(open(solver_path, "rb").read()).hexdigest().upper()
    results = {"frozen_solver_sha256": sha, "cases": {}}
    for inp in CASES:
        res = solve_cross_section(inp)
        results["cases"][inp.name] = res
        print(f"\n=== {inp.name} -> {res['status']} (feasible={res.get('feasible_count', 0)}) ===")
        if res["status"] == "CANDIDATES_FOUND":
            for c in res["candidates"]:
                print(f"  PASS (N1={c['n1']}, N2={c['n2']}): gauge={c['rail_gauge_mm']}, W={c['true_width_mm']}, "
                      f"clr={c['min_clearance_mm']} mm, reach={c['worst_reach_mm']} mm ({c['worst_reach_zone']}), mass={c['est_mass_kg']} kg")
        else:
            for nm in res.get("nearest_misses", [])[:2]:
                print(f"  MISS (N1={nm['n1']}, N2={nm['n2']}): {[v['detail'] for v in nm['violations']]}")

    with open(OUT_JSON, "w", encoding="utf-8") as fp:
        json.dump(results, fp, ensure_ascii=False, indent=2)

    # Render 3-panel comparison: Dev-1 | Test-1A (blind fixed rail) | Test-2A (blind infeasible)
    fig, axes = plt.subplots(1, 3, figsize=(19.5, 6.2), dpi=180)
    plot_panel(axes[0], CASES[0], results["cases"][CASES[0].name],
               "Dev-1 (开发断面: 15.0 m 标准箱梁, 轨距4.2 m)", "#2563eb")
    plot_panel(axes[1], CASES[1], results["cases"][CASES[1].name],
               "Test-1A (留出盲测: 17.6 m 宽深箱梁, 轨距4.2 m)", "#0f766e")
    plot_panel(axes[2], CASES[3], results["cases"][CASES[3].name],
               "Test-2A (留出越界: 28.0 m 扁平钢箱梁, 轨距4.2 m)", "#dc2626")
    fig.suptitle(f"冻结二维断面选型与冲突诊断器实测图（Solver SHA-256: {sha[:12]}… | 32° 对称单层检查车真实物理包络）",
                 fontsize=13, fontweight="bold", y=0.99)
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(ART_PNG, dpi=180)
    fig.savefig(os.path.join(OUT_DIR, "envelope_3bridges_frozen.png"), dpi=180)
    print(f"\nSAVED JSON: {OUT_JSON}\nSAVED PNG:  {ART_PNG}")


if __name__ == "__main__":
    main()
