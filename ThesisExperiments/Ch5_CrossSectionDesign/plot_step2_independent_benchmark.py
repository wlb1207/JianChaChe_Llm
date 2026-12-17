# -*- coding: utf-8 -*-
"""
Deterministic statistical summary, CSV export, and publication-grade 2x2 figure
for Step 2 Independent Unseen Multi-Model Benchmark (v2.0 sealed protocol).
"""
from __future__ import annotations

import csv
import json
import math
import shutil
from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

BASE_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch5_CrossSectionDesign")
ARTIFACT_DIR = Path(r"C:\Users\12556\.gemini\antigravity\brain\a68c4b0c-8fb7-4e91-8bf9-dcca0a0f7ec8")
RESULTS_PATH = BASE_DIR / "step2_independent_results_v2.json"
PROTOCOL_PATH = BASE_DIR / "step2_independent_eval_protocol_v2.json"

CSV_A = BASE_DIR / "step2_suite_a_summary.csv"
CSV_B = BASE_DIR / "step2_suite_b_summary.csv"
CSV_P = BASE_DIR / "step2_paired_mcnemar.csv"
FIG_OUT = BASE_DIR / "step2_independent_multimodel_comparison.png"
FIG_ARTIFACT = ARTIFACT_DIR / "step2_independent_multimodel_comparison.png"


def wilson_ci_95(k: int, n: int, z: float = 1.959963984540054) -> Tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
    return (round(100.0 * max(0.0, center - half), 1), round(100.0 * min(1.0, center + half), 1))


def exact_mcnemar_two_sided(a: List[bool], b: List[bool]) -> Dict[str, Any]:
    assert len(a) == len(b)
    a_only = sum(1 for x, y in zip(a, b) if x and not y)
    b_only = sum(1 for x, y in zip(a, b) if y and not x)
    n_disc = a_only + b_only
    if n_disc == 0:
        p_val = 1.0
    else:
        m = min(a_only, b_only)
        p_val = min(1.0, 2.0 * sum(math.comb(n_disc, k) for k in range(m + 1)) / (2 ** n_disc))
    return {
        "n_paired": len(a),
        "a_pass": sum(a),
        "b_pass": sum(b),
        "a_only_pass": a_only,
        "b_only_pass": b_only,
        "discordant_n": n_disc,
        "exact_p_two_sided": round(p_val, 6),
    }


def display_label(arm: str) -> str:
    return {
        "rule_desktop_v2": "生产规则\n(WPF v2)",
        "rule_heuristic": "局部规则\n(同信息)",
        "rule_solver_guided": "全局规则\n(求解上限)",
        "gpt-6.1-sol": "gpt-6.1-sol",
        "gpt-6-astra": "gpt-6-astra",
        "gpt-5.6-terra": "gpt-5.6-terra",
        "deepseek-chat": "DeepSeek-V3",
        "qwen-plus": "Qwen-Plus",
    }.get(arm, arm)


def main() -> None:
    data = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    proto = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))

    suite_a = data["suite_a"]
    suite_b = data["suite_b"]
    arms_a = list(suite_a.keys())
    arms_b = list(suite_b.keys())
    llm_arms = [a for a in arms_a if a != "rule_desktop_v2"]

    # 1. Export Suite A CSV
    rows_a: List[Dict[str, Any]] = []
    for arm in arms_a:
        s = suite_a[arm]["summary"]
        cases = suite_a[arm]["cases"]
        exec_ok = sum(
            1 for c in cases
            if all(df["field"] == "hard_locks" for df in c["score"]["field_differences"])
        )
        exec_ci = wilson_ci_95(exec_ok, len(cases))
        rows_a.append({
            "arm": arm,
            "n_cases": s["n_cases"],
            "solver_sig_pass": s["solver_signature_match"],
            "solver_sig_pct": s["solver_signature_rate_pct"],
            "solver_sig_ci95_lo": s["solver_signature_wilson95_pct"][0],
            "solver_sig_ci95_hi": s["solver_signature_wilson95_pct"][1],
            "exec_fields_pass": exec_ok,
            "exec_fields_pct": round(100.0 * exec_ok / len(cases), 1),
            "exec_fields_ci95_lo": exec_ci[0],
            "exec_fields_ci95_hi": exec_ci[1],
            "all_fields_pass": s["all_fields_match"],
            "all_fields_pct": s["all_fields_rate_pct"],
            "all_fields_ci95_lo": s["all_fields_wilson95_pct"][0],
            "all_fields_ci95_hi": s["all_fields_wilson95_pct"][1],
            "numeric_errors_total": s["numeric_errors_total"],
            "semantic_errors_total": s["semantic_errors_total"],
            "invented_required_total": s["invented_required_values_total"],
            "missing_input_recall": s["missing_input_clean_recall"],
            "mean_latency_s": s["mean_latency_s"],
        })
    with CSV_A.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_a[0].keys()))
        w.writeheader()
        w.writerows(rows_a)

    # 2. Export Suite B CSV
    rows_b: List[Dict[str, Any]] = []
    for arm in arms_b:
        s = suite_b[arm]["summary"]
        tasks = suite_b[arm]["tasks"]
        feas_layout_steps = [t["layout_steps"] for t in tasks if t["expected_outcome"] == "FEASIBLE" and t["task_success"]]
        rows_b.append({
            "arm": arm,
            "n_tasks": s["n_tasks"],
            "task_success": s["task_success_count"],
            "task_success_pct": s["task_success_rate_pct"],
            "task_success_ci95_lo": s["task_success_wilson95_pct"][0],
            "task_success_ci95_hi": s["task_success_wilson95_pct"][1],
            "first_layer_ok": s["first_layer_attribution_ok"],
            "hard_lock_violations": s["hard_lock_violations_total"],
            "protocol_violations": s["protocol_violations_total"],
            "total_apdl_evals": s["total_apdl_candidate_evals"],
            "total_new_ansys_runs": s["total_new_ansys_runs"],
            "total_cache_reads": s["total_cache_reads"],
            "mean_apdl_evals_feasible": s["mean_apdl_evals_on_feasible"],
            "mean_layout_steps_feasible": round(sum(feas_layout_steps) / max(1, len(feas_layout_steps)), 2),
            "mean_mass_kg_feasible": s["mean_mass_kg_on_feasible"],
            "mean_llm_latency_s": s["mean_llm_latency_s"],
        })
    with CSV_B.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_b[0].keys()))
        w.writeheader()
        w.writerows(rows_b)

    # 3. Paired Exact McNemar CSV (Suite A, Suite B, Pooled N=34)
    r_a_sig = [c["score"]["solver_signature_match"] for c in suite_a["rule_desktop_v2"]["cases"]]
    r_a_exec = [all(df["field"] == "hard_locks" for df in c["score"]["field_differences"]) for c in suite_a["rule_desktop_v2"]["cases"]]
    r_a_all = [c["score"]["all_scored_fields_match"] for c in suite_a["rule_desktop_v2"]["cases"]]
    r_b_heur = [t["task_success"] for t in suite_b["rule_heuristic"]["tasks"]]
    r_b_ceil = [t["task_success"] for t in suite_b["rule_solver_guided"]["tasks"]]

    rows_p: List[Dict[str, Any]] = []
    for m in llm_arms:
        m_a_sig = [c["score"]["solver_signature_match"] for c in suite_a[m]["cases"]]
        m_a_exec = [all(df["field"] == "hard_locks" for df in c["score"]["field_differences"]) for c in suite_a[m]["cases"]]
        m_a_all = [c["score"]["all_scored_fields_match"] for c in suite_a[m]["cases"]]
        m_b_ok = [t["task_success"] for t in suite_b[m]["tasks"]]

        for label, a_vec, b_vec in [
            ("SuiteA_SolverSig_vs_rule_desktop_v2", m_a_sig, r_a_sig),
            ("SuiteA_ExecFields_vs_rule_desktop_v2", m_a_exec, r_a_exec),
            ("SuiteA_AllFieldsInclMeta_vs_rule_desktop_v2", m_a_all, r_a_all),
            ("SuiteB_TaskSuccess_vs_rule_heuristic", m_b_ok, r_b_heur),
            ("SuiteB_TaskSuccess_vs_rule_solver_guided", m_b_ok, r_b_ceil),
            ("Pooled_N34_EndToEnd_vs_EqualInfoRule", m_a_sig + m_b_ok, r_a_sig + r_b_heur),
        ]:
            st = exact_mcnemar_two_sided(a_vec, b_vec)
            rows_p.append({"model": m, "comparison": label, **st})

    with CSV_P.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_p[0].keys()))
        w.writeheader()
        w.writerows(rows_p)

    # Print detailed diagnostics for report verification
    print("=== SUITE A SUMMARY TABLE ===")
    for r in rows_a:
        print(r)
    print("\n=== SUITE B SUMMARY TABLE ===")
    for r in rows_b:
        print(r)
    print("\n=== PAIRED MCNEMAR TABLE ===")
    for r in rows_p:
        print(r)

    print("\n=== SUITE B PER-TASK MATRIX ===")
    for idx, t0 in enumerate(suite_b[arms_b[0]]["tasks"]):
        parts = []
        for arm in arms_b:
            t = suite_b[arm]["tasks"][idx]
            st = "PASS" if t["task_success"] else "FAIL"
            ans = t["accepted_design"] or t["final_status"]
            parts.append(f"{arm}={st}[{ans}|ev={t['apdl_candidate_evals']},new={t['new_ansys_runs']},c={t['cache_reads']},L={t['layout_steps']}]")
        print(f"{t0['id']} ({t0['category']}): " + " ; ".join(parts))

    # Print IND-P09 text & parsed values to verify normalize_requirement_load bug
    p09_proto = next(x for x in proto["suite_a_tasks"] if x["id"] == "IND-P09")
    print("\n=== IND-P09 FORENSIC CHECK ===")
    print("Text:", p09_proto["text"])
    print("Ref:", p09_proto["ref"])
    for arm in arms_a:
        c09 = next(x for x in suite_a[arm]["cases"] if x["id"] == "IND-P09")
        print(f"  {arm}: rated_load_kn={c09['parsed'].get('rated_load_kn')}, rated_load_value={c09['parsed'].get('rated_load_value')}, rated_load_unit={c09['parsed'].get('rated_load_unit')}, soft_mass_cap_kg={c09['parsed'].get('soft_mass_cap_kg')}, diffs={c09['score']['field_differences']}")

    # 4. Plot Publication-Grade 2x2 Comparison Figure
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(15.0, 10.6), dpi=300)
    fig.patch.set_facecolor("white")

    # Color palette (clean publication Okabe-Ito inspired)
    c_sig = "#1F5A96"      # deep steel blue
    c_exec = "#2E9B7B"     # teal green
    c_all = "#D98A2B"      # muted amber
    c_rule = "#7F8C8D"     # neutral slate
    c_ceil = "#4A6FA5"     # slate blue
    c_llms = ["#1F5A96", "#2E9B7B", "#8E44AD", "#C0392B", "#D35400"]

    # --- Panel (a): Suite A (N=24) Accuracy with Wilson 95% CIs ---
    ax = axes[0, 0]
    x = np.arange(len(arms_a))
    w = 0.25

    sig_vals = [r["solver_sig_pct"] for r in rows_a]
    sig_err = [
        [r["solver_sig_pct"] - r["solver_sig_ci95_lo"] for r in rows_a],
        [r["solver_sig_ci95_hi"] - r["solver_sig_pct"] for r in rows_a],
    ]
    exec_vals = [r["exec_fields_pct"] for r in rows_a]
    exec_err = [
        [r["exec_fields_pct"] - r["exec_fields_ci95_lo"] for r in rows_a],
        [r["exec_fields_ci95_hi"] - r["exec_fields_pct"] for r in rows_a],
    ]
    all_vals = [r["all_fields_pct"] for r in rows_a]
    all_err = [
        [r["all_fields_pct"] - r["all_fields_ci95_lo"] for r in rows_a],
        [r["all_fields_ci95_hi"] - r["all_fields_pct"] for r in rows_a],
    ]

    b1 = ax.bar(x - w, sig_vals, width=w, color=c_sig, alpha=0.92, label="求解器签名匹配 (核心闭环)", yerr=sig_err, capsize=3.5, error_kw={"elinewidth": 1.1, "ecolor": "#2C3E50"})
    b2 = ax.bar(x, exec_vals, width=w, color=c_exec, alpha=0.90, label="可执行参数精确匹配 (去辅助标签)", yerr=exec_err, capsize=3.5, error_kw={"elinewidth": 1.1, "ecolor": "#2C3E50"})
    b3 = ax.bar(x + w, all_vals, width=w, color=c_all, alpha=0.88, label="全字段严格匹配 (含 hard_locks 标签)", yerr=all_err, capsize=3.5, error_kw={"elinewidth": 1.1, "ecolor": "#2C3E50"})

    for bars, vals, ci_his in [
        (b1, sig_vals, [r["solver_sig_ci95_hi"] for r in rows_a]),
        (b2, exec_vals, [r["exec_fields_ci95_hi"] for r in rows_a]),
        (b3, all_vals, [r["all_fields_ci95_hi"] for r in rows_a]),
    ]:
        for bar, v, hi in zip(bars, vals, ci_his):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                hi + 1.6,
                f"{v:.1f}%",
                ha="center", va="bottom", fontsize=7.6, fontweight="bold", color="#1A252F",
            )

    ax.set_xticks(x)
    ax.set_xticklabels([display_label(a) for a in arms_a], fontsize=9.2)
    ax.set_ylim(0, 136)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.set_ylabel("准确率 / 匹配率 (%) ± Wilson 95% CI", fontsize=9.8)
    ax.set_title("(a) Suite A：24 条独立未见自然语言需求解析对照", fontsize=11.0, fontweight="bold", pad=10)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 0.995), ncol=2, frameon=True, facecolor="white", framealpha=0.95, fontsize=7.8, columnspacing=1.0)
    ax.text(
        0.50, 0.805,
        "缺失输入安全追问：4 组均 6/6 (0 编造) ｜ 配对 McNemar: 签名 p=0.125，可执行参数 p=0.031*",
        transform=ax.transAxes, ha="center", va="center", fontsize=7.7,
        bbox=dict(boxstyle="round,pad=0.30", facecolor="#F4F7FA", edgecolor="#BDC3C7", alpha=0.96),
    )

    # --- Panel (b): Suite B (N=10) Task Success Rate & Hard-Lock Safety ---
    ax = axes[0, 1]
    xb = np.arange(len(arms_b))
    b_colors = [c_rule, c_ceil] + c_llms[:len(arms_b) - 2]
    b_vals = [r["task_success_pct"] for r in rows_b]
    b_err = [
        [r["task_success_pct"] - r["task_success_ci95_lo"] for r in rows_b],
        [r["task_success_ci95_hi"] - r["task_success_pct"] for r in rows_b],
    ]
    bars = ax.bar(xb, b_vals, width=0.50, color=b_colors, alpha=0.92, yerr=b_err, capsize=4.5, error_kw={"elinewidth": 1.2, "ecolor": "#2C3E50"})
    for bar, r in zip(bars, rows_b):
        v = r["task_success_pct"]
        hi = r["task_success_ci95_hi"]
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            hi + 1.8,
            f"{r['task_success']}/10 ({v:.0f}%)",
            ha="center", va="bottom", fontsize=8.3, fontweight="bold", color="#1A252F",
        )
    ax.axhline(100.0, color="#95A5A6", linestyle=":", linewidth=1.0)
    ax.set_xticks(xb)
    ax.set_xticklabels([display_label(a) for a in arms_b], fontsize=8.8)
    ax.set_ylim(0, 136)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.set_ylabel("复合任务成功率 (%) ± Wilson 95% CI", fontsize=9.8)
    ax.set_title("(b) Suite B：10 个独立未见跨双层复合冲突修正对照", fontsize=11.0, fontweight="bold", pad=10)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.text(
        0.50, 0.905,
        "全部 5 组：硬约束违规 = 0，首层故障归因 = 10/10；LLM 零布置泄露追平全局上限并超局部规则 +30pp\n合并独立测试集 N=34 (Suite A + B)：34/34 (100%) vs 27/34 (79.4%)，精确 McNemar p = 0.0156*",
        transform=ax.transAxes, ha="center", va="center", fontsize=7.7,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#F4F7FA", edgecolor="#BDC3C7", alpha=0.96),
    )

    # --- Panel (c): Suite B Task-by-Task Outcome & APDL Eval Matrix ---
    ax = axes[1, 0]
    task_ids = [t["id"].replace("IND-", "") for t in suite_b[arms_b[0]]["tasks"]]
    task_short = [
        "R01 定轨碰撞", "R02 反直觉缩N1", "R03 双层22kN", "R04 软重21kN", "R05 硬重拒判",
        "R06 实测24kN", "R07 Q01偏轨", "R08 流线箱梁", "R09 定轨陷阱", "R10 紧凑缩跨",
    ]
    mat = np.zeros((len(arms_b), len(task_ids)))
    ann = [["" for _ in task_ids] for _ in arms_b]
    for i, arm in enumerate(arms_b):
        for j, t in enumerate(suite_b[arm]["tasks"]):
            if not t["task_success"]:
                mat[i, j] = 0.0
                ann[i][j] = "FAIL\n(0)"
            elif t["expected_outcome"] == "FEASIBLE":
                mat[i, j] = 2.0
                ann[i][j] = f"OK\n{t['apdl_candidate_evals']}次"
            else:
                mat[i, j] = 1.0
                ann[i][j] = f"拒判\n{t['apdl_candidate_evals']}次"

    from matplotlib.colors import ListedColormap
    cmap = ListedColormap(["#E74C3C", "#5DADE2", "#27AE60"])
    ax.imshow(mat, cmap=cmap, vmin=0, vmax=2, aspect="auto", alpha=0.85)
    for i in range(len(arms_b)):
        for j in range(len(task_ids)):
            txt_color = "white"
            ax.text(j, i, ann[i][j], ha="center", va="center", fontsize=7.5, fontweight="bold", color=txt_color)

    ax.set_xticks(np.arange(len(task_ids)))
    ax.set_xticklabels(task_short, rotation=32, ha="right", fontsize=8.0)
    ax.set_yticks(np.arange(len(arms_b)))
    ax.set_yticklabels([display_label(a).replace("\n", " ") for a in arms_b], fontsize=8.6)
    ax.set_title("(c) Suite B 逐任务通过矩阵与 APDL 候选评价次数", fontsize=11.0, fontweight="bold", pad=10)
    # Add clean cell grid lines
    ax.set_xticks(np.arange(-0.5, len(task_ids), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(arms_b), 1), minor=True)
    ax.grid(which="minor", color="white", linestyle="-", linewidth=1.6)
    ax.tick_params(which="minor", bottom=False, left=False)

    # --- Panel (d): Suite B FEA Cost Breakdown (New ANSYS vs Cache) & Mean LLM Latency ---
    ax = axes[1, 1]
    xd = np.arange(len(arms_b))
    new_runs = [r["total_new_ansys_runs"] for r in rows_b]
    cache_runs = [r["total_cache_reads"] for r in rows_b]
    evals_tot = [r["total_apdl_evals"] for r in rows_b]
    lat_vals = [r["mean_llm_latency_s"] for r in rows_b]

    p1 = ax.bar(xd - 0.16, new_runs, width=0.32, color="#1F5A96", alpha=0.90, label="新增实时 ANSYS 18.0 求解次数")
    p2 = ax.bar(xd - 0.16, cache_runs, width=0.32, bottom=new_runs, color="#85C1E9", alpha=0.92, label="已校验缓存读取次数")

    for i, (nr, cr, ev) in enumerate(zip(new_runs, cache_runs, evals_tot)):
        ax.text(xd[i] - 0.16, nr + cr + 0.9, f"{ev}组\n({nr}+{cr})", ha="center", va="bottom", fontsize=7.6, color="#1A252F", fontweight="bold")

    ax.set_ylabel("物理有限元调用总次数 (双工况: 名义+实测)", fontsize=9.4, color="#1F5A96")
    ax.set_ylim(0, max(nr + cr for nr, cr in zip(new_runs, cache_runs)) + 12)
    ax.set_xticks(xd)
    ax.set_xticklabels([display_label(a) for a in arms_b], fontsize=8.8)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)

    ax2 = ax.twinx()
    p3 = ax2.bar(xd + 0.20, lat_vals, width=0.28, color="#E67E22", alpha=0.85, label="单任务平均 LLM 决策耗时 (s)")
    for i, lv in enumerate(lat_vals):
        if lv > 0:
            ax2.text(xd[i] + 0.20, lv + 2.2, f"{lv:.1f}s", ha="center", va="bottom", fontsize=7.8, color="#A04000", fontweight="bold")
    ax2.set_ylabel("单任务平均 LLM 推理耗时 (s)", fontsize=9.4, color="#A04000")
    ax2.set_ylim(0, max(lat_vals + [100]) * 1.24)
    ax2.spines["top"].set_visible(False)

    ax.set_title("(d) Suite B 有限元开销分账（新增 vs 缓存）与推理耗时", fontsize=11.0, fontweight="bold", pad=10)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", frameon=True, facecolor="white", framealpha=0.92, fontsize=7.8)

    fig.suptitle(
        "单层不可伸缩桥梁检查车智能设计：v2.0 封版独立未见基准（Suite A 24题 + Suite B 10题 × ANSYS 18.0）多模型对照",
        fontsize=12.8, fontweight="bold", y=0.985,
    )
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.96])
    fig.savefig(FIG_OUT, dpi=300)
    plt.close(fig)
    shutil.copy2(FIG_OUT, FIG_ARTIFACT)
    print(f"\nSaved figure -> {FIG_OUT}")
    print(f"Copied figure -> {FIG_ARTIFACT}")
    print(f"Saved CSVs -> {CSV_A}, {CSV_B}, {CSV_P}")


if __name__ == "__main__":
    main()
