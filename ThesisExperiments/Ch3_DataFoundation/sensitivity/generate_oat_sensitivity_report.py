# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "matplotlib>=3.9",
#     "numpy>=1.26",
#     "pandas>=2.2",
# ]
# ///
"""
Thesis Section 3.4: Multi-Domain One-At-A-Time (OAT) Structural Sensitivity Analysis.
Reads ThesisExperiments/Ch3_DataFoundation/sensitivity/step1_plus_20runs.csv
and generates:
  1. oat_sensitivity_report.md (exact paired sensitivity table & engineering takeaways)
  2. fig3_4_oat_sensitivity_tornado.png (300 DPI) & .svg
"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

EXP_ROOT = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_DataFoundation")
SENS_DIR = EXP_ROOT / "sensitivity"
df = pd.read_csv(SENS_DIR / "step1_plus_20runs.csv", encoding="utf-8-sig")

base = df[df["group"] == "BASE"].iloc[0]
oat = df[df["group"] == "OAT"].copy()

def pct(val, ref):
    return (val - ref) / ref * 100.0 if abs(ref) > 1e-9 else 0.0

oat["d_mass_pct"] = oat["mass_total_kg"].apply(lambda v: pct(v, base["mass_total_kg"]))
oat["d_mass_kg"] = oat["mass_total_kg"] - base["mass_total_kg"]
oat["d_lc2_s_pct"] = oat["lc2_stress_mpa"].apply(lambda v: pct(v, base["lc2_stress_mpa"]))
oat["d_lc2_u_pct"] = oat["lc2_defl_mm"].apply(lambda v: pct(v, base["lc2_defl_mm"]))
oat["d_p35_u_pct"] = oat["p35_wrel_mm"].apply(lambda v: pct(v, base["p35_wrel_mm"]))
oat["d_f1_pct"] = oat["f1_hz"].apply(lambda v: pct(v, base["f1_hz"]))
oat["max_abs_impact"] = oat[["d_mass_pct", "d_lc2_s_pct", "d_lc2_u_pct", "d_f1_pct"]].abs().max(axis=1)

# Sort OAT rows by absolute LC2 deflection + mass combined impact for clean visual hierarchy
oat_sorted = oat.sort_values("max_abs_impact", ascending=True).reset_index(drop=True)

# 1. Write Section 3.4 Markdown Report
md = [
    "# 第 3.4 节：多域结构参数单因素灵敏度分析报告（真实 ANSYS 18.0 梁-壳-模态耦合实算）",
    "",
    f"- **基准母型（`BASE_Q355B_4D`）**：全钢 Q355B（主弦 `70×70×5`、腹杆/端塔 `50×50×5`、门架 `H150×150×10×7`、走道板 `4.0 mm`、活载 `1600 kg`、6 级风 `125 Pa`）",
    f"  - 悬吊总重 **`{base['mass_total_kg']:.2f} kg`**（含门架整车重 `{base['mass_vehicle_kg']:.2f} kg`）",
    f"  - LC1 满载：`{base['lc1_stress_mpa']:.2f} MPa` / `{base['lc1_defl_mm']:.3f} mm`；LC2 偏载+横风：**`{base['lc2_stress_mpa']:.2f} MPa`** / **`{base['lc2_defl_mm']:.3f} mm`**（侧摆 `{base['lc2_sway_mm']:.2f} mm`）",
    f"  - LC4 1.5×静载：`{base['lc4_stress_mpa']:.2f} MPa`；LC5 纯活载挠度：`{base['lc5_defl_mm']:.3f} mm`",
    f"  - LC7 壳板踩踏：35# 主平台 `{base['p35_stress_mpa']:.1f} MPa` / `{base['p35_wrel_mm']:.2f} mm`，17# 斜梯 `{base['p17_stress_mpa']:.1f} MPa` / `{base['p17_wrel_mm']:.2f} mm`",
    f"  - 预应力模态：`f1 = {base['f1_hz']:.3f} Hz`, `f2 = {base['f2_hz']:.3f} Hz`, `f3 = {base['f3_hz']:.3f} Hz`；E4 疲劳：`K3 = {base['fatigue_k3']:.2f}`, `K4 = {base['fatigue_k4']:.2f}`, `Δσ = {base['fatigue_ds_mpa']:.2f} MPa`",
    "",
    "## 1. 13 组单因素扰动（OAT）五维响应灵敏度三线表",
    "",
    "| 扰动因子与工况 | 悬吊质量 (kg / Δ%) | LC2 主梁应力 (MPa / Δ%) | LC2 悬臂挠度 (mm / Δ%) | 35# 壳板相对挠度 (mm / Δ%) | 预应力 $f_1$ (Hz / Δ%) | 合规 |",
    "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
]

for _, r in oat.iloc[::-1].iloc[::-1].iterrows():
    verdict = "PASS" if int(r["compliance_passed"]) == 1 else "FAIL"
    md.append(
        f"| **{r['domain_tag']}**（{r['label']}） | "
        f"{r['mass_total_kg']:.1f} ({r['d_mass_pct']:+.2f}%) | "
        f"{r['lc2_stress_mpa']:.2f} ({r['d_lc2_s_pct']:+.2f}%) | "
        f"{r['lc2_defl_mm']:.3f} ({r['d_lc2_u_pct']:+.2f}%) | "
        f"{r['p35_wrel_mm']:.2f} ({r['d_p35_u_pct']:+.2f}%) | "
        f"{r['f1_hz']:.3f} ({r['d_f1_pct']:+.2f}%) | {verdict} |"
    )

# Dynamic engineering insights
top_mass = oat.loc[oat["d_mass_pct"].abs().idxmax()]
top_stress = oat.loc[oat["d_lc2_s_pct"].abs().idxmax()]
top_defl = oat.loc[oat["d_lc2_u_pct"].abs().idxmax()]
top_f1 = oat.loc[oat["d_f1_pct"].abs().idxmax()]
p_al = oat[oat["case_id"] == "OAT_07_PLATE_AL5052"].iloc[0]
up_c = oat[oat["case_id"] == "OAT_01_UP_80x100x5"].iloc[0]
lo_c = oat[oat["case_id"] == "OAT_02_LO_80x100x5"].iloc[0]
web_c = oat[oat["case_id"] == "OAT_04_WEB_T4"].iloc[0]

md += [
    "",
    "## 2. 主控因子识别与多域解耦工程结论（可直接用于论文第 3.4 节）",
    f"1. **全局主控因子排序**：质量最敏感因子为 **{top_mass['domain_tag']}**（`{top_mass['d_mass_pct']:+.2f}%` / `{top_mass['d_mass_kg']:+.1f} kg`）；LC2 应力最敏感因子为 **{top_stress['domain_tag']}**（`{top_stress['d_lc2_s_pct']:+.2f}%`）；LC2 挠度最敏感因子为 **{top_defl['domain_tag']}**（`{top_defl['d_lc2_u_pct']:+.2f}%`）；一阶频率最敏感因子为 **{top_f1['domain_tag']}**（`{top_f1['d_f1_pct']:+.2f}%`）。",
    f"2. **钢-铝走道板换材展现极高“轻量化-刚度”性价比**：仅将 4 mm 钢花纹板替换为 5 mm `5052-H32` 铝板（`OAT_07`），即可单域减重 **`{-p_al['d_mass_kg']:.1f} kg`（`{p_al['d_mass_pct']:+.2f}%`）**，同时因自重下降反使 LC2 主梁应力变化 `{p_al['d_lc2_s_pct']:+.2f}%`、悬臂挠度变化 `{p_al['d_lc2_u_pct']:+.2f}%`、一阶频率提升 **`{p_al['d_f1_pct']:+.2f}%`**。",
    f"3. **主桁架矩形弦杆提刚度与腹杆薄壁减重协同**：上/下弦杆升档至 `80×100×5` 矩形管分别降低 LC2 挠度 `{up_c['d_lc2_u_pct']:+.2f}%` / `{lo_c['d_lc2_u_pct']:+.2f}%` 并显著提升一阶基频（`{up_c['d_f1_pct']:+.2f}%` / `{lo_c['d_f1_pct']:+.2f}%`）；而 50 系腹杆壁厚由 `5→4 mm`（`OAT_04`）在减重 `{-web_c['d_mass_kg']:.1f} kg`（`{web_c['d_mass_pct']:+.2f}%`）的同时仅引起 LC2 挠度 `{web_c['d_lc2_u_pct']:+.2f}%` 微幅变化，直接支撑了后续多域协同降重寻优的物理合理性。",
    "4. **非核心二次域的低耦合特征**：安全护栏（G7）与轨道门架（G5）局部调整对主桁架悬臂端挠度及应力扰动均在极低量级，证明 8 域参数化空间存在清晰的主次分层，适合在第 3.5 节构建低维物理特征引导的灰箱高斯过程代理模型。",
]
(SENS_DIR / "oat_sensitivity_report.md").write_text("\n".join(md), encoding="utf-8-sig")

# 2. Publication-Grade Dual-Panel Tornado Chart (Structural Design Domains vs External/Material Drivers)
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["axes.edgecolor"] = "#334155"
plt.rcParams["axes.linewidth"] = 0.9

# Separate aluminum full-truss outlier (massive -56% mass / +47% defl) or show all cleanly on two coordinated panels:
# Panel (a): Mass & Fundamental Frequency f1 sensitivity (%)
# Panel (b): LC2 Stress & LC2 Cantilever Deflection sensitivity (%)
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.0, 5.8), dpi=300, sharey=True)
fig.patch.set_facecolor("white")

y = np.arange(len(oat_sorted))
h = 0.36

b1 = ax1.barh(y + h / 2, oat_sorted["d_mass_pct"], height=h, color="#0F4C81", alpha=0.88, edgecolor="#0B3860", lw=0.6, label="悬吊总质量 ΔMass (%)")
b2 = ax1.barh(y - h / 2, oat_sorted["d_f1_pct"], height=h, color="#15803D", alpha=0.84, edgecolor="#14532D", lw=0.6, label="预应力一阶频率 Δf1 (%)")
ax1.axvline(0.0, color="#334155", linewidth=1.0)

for yi, dm, df1 in zip(y, oat_sorted["d_mass_pct"], oat_sorted["d_f1_pct"]):
    if abs(dm) >= 0.4:
        off = 1.2 if dm >= 0 else -1.2
        ha = "left" if dm >= 0 else "right"
        ax1.text(dm + off, yi + h / 2, f"{dm:+.1f}%", va="center", ha=ha, fontsize=7.6, color="#0F4C81", fontweight="bold")
    if abs(df1) >= 0.4:
        off = 1.2 if df1 >= 0 else -1.2
        ha = "left" if df1 >= 0 else "right"
        ax1.text(df1 + off, yi - h / 2, f"{df1:+.1f}%", va="center", ha=ha, fontsize=7.6, color="#15803D", fontweight="bold")

ax1.set_yticks(y)
ax1.set_yticklabels(oat_sorted["domain_tag"], fontsize=8.8, color="#0F172A", fontweight="bold")
ax1.set_xlabel("相对母型基准的变化率 (%)", fontsize=9.8, fontweight="bold", color="#0F172A")
m_min = min(oat_sorted["d_mass_pct"].min(), oat_sorted["d_f1_pct"].min())
m_max = max(oat_sorted["d_mass_pct"].max(), oat_sorted["d_f1_pct"].max())
ax1.set_xlim(m_min - 14.0, m_max + 12.0)
ax1.grid(True, axis="x", linestyle=":", alpha=0.55, color="#CBD5E1")
ax1.set_title("(a) 各设计域对整车质量与一阶基频灵敏度", fontsize=10.6, fontweight="bold", color="#0F172A", pad=10)
ax1.legend(loc="lower left", fontsize=8.2, frameon=True, facecolor="white", edgecolor="#E2E8F0")

b3 = ax2.barh(y + h / 2, oat_sorted["d_lc2_s_pct"], height=h, color="#B45309", alpha=0.86, edgecolor="#78350F", lw=0.6, label="LC2 主梁峰值应力 Δσ (%)")
b4 = ax2.barh(y - h / 2, oat_sorted["d_lc2_u_pct"], height=h, color="#0E7490", alpha=0.86, edgecolor="#164E63", lw=0.6, label="LC2 悬臂端挠度 Δu (%)")
ax2.axvline(0.0, color="#334155", linewidth=1.0)

for yi, ds, du in zip(y, oat_sorted["d_lc2_s_pct"], oat_sorted["d_lc2_u_pct"]):
    if abs(ds) >= 0.4:
        off = 1.4 if ds >= 0 else -1.4
        ha = "left" if ds >= 0 else "right"
        ax2.text(ds + off, yi + h / 2, f"{ds:+.1f}%", va="center", ha=ha, fontsize=7.6, color="#92400E", fontweight="bold")
    if abs(du) >= 0.4:
        off = 1.4 if du >= 0 else -1.4
        ha = "left" if du >= 0 else "right"
        ax2.text(du + off, yi - h / 2, f"{du:+.1f}%", va="center", ha=ha, fontsize=7.6, color="#0E7490", fontweight="bold")

ax2.set_xlabel("相对母型基准的变化率 (%)", fontsize=9.8, fontweight="bold", color="#0F172A")
s_min = min(oat_sorted["d_lc2_s_pct"].min(), oat_sorted["d_lc2_u_pct"].min())
s_max = max(oat_sorted["d_lc2_s_pct"].max(), oat_sorted["d_lc2_u_pct"].max())
ax2.set_xlim(s_min - 15.0, s_max + 15.0)
ax2.grid(True, axis="x", linestyle=":", alpha=0.55, color="#CBD5E1")
ax2.set_title("(b) 各设计域对工况 II 主梁应力与悬臂挠度灵敏度", fontsize=10.6, fontweight="bold", color="#0F172A", pad=10)
ax2.legend(loc="lower right", fontsize=8.2, frameon=True, facecolor="white", edgecolor="#E2E8F0")

plt.tight_layout(pad=1.4)
png_path = SENS_DIR / "fig3_4_oat_sensitivity_tornado.png"
svg_path = SENS_DIR / "fig3_4_oat_sensitivity_tornado.svg"
fig.savefig(png_path, dpi=300, bbox_inches="tight")
fig.savefig(svg_path, bbox_inches="tight")
plt.close(fig)

print(f"OK -> {SENS_DIR / 'oat_sensitivity_report.md'}")
print(f"OK -> {png_path}")
print(f"OK -> {svg_path}")
