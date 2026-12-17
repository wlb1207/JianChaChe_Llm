#!/usr/bin/env python3
"""Generate clean, understated academic journal figures for v3 held-out LLM benchmark."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results"

# Academic understated palette (charcoal / slate / muted steel-blue / dark sage)
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["axes.edgecolor"] = "#334155"
plt.rcParams["axes.linewidth"] = 0.8

COLORS = {
    "rule": "#64748B",       # slate gray
    "oracle": "#94A3B8",     # light slate
    "sol": "#0F172A",        # deep ink
    "astra": "#334155",      # dark slate
    "terra": "#475569",      # medium slate
    "accent": "#1E3A5F",     # muted academic navy
    "pass_bg": "#E2E8F0",    # light cool gray pass
    "fail_bg": "#FCA5A5",    # muted rose fail
}


def plot_suite_a(summary: dict, rows: list[dict]) -> Path:
    arms = list(summary["suite_a"].keys())
    arm_labels = {
        "rule_v3_upgraded": "确定性规则\n(v3 增强)",
        "gpt-6.1-sol": "gpt-6.1-sol",
        "gpt-6-astra": "gpt-6-astra",
        "gpt-5.6-terra": "gpt-5.6-terra",
    }

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.2), gridspec_kw={"width_ratios": [1.05, 1.35]})
    fig.patch.set_facecolor("white")

    # Panel (a): 3 metrics with Wilson 95% CI
    x = np.arange(len(arms))
    w = 0.25
    metrics = [
        ("operational_pass", "operational_ci95", "核心参数正确率", "#94A3B8", "///"),
        ("semantic_contract_pass", "semantic_ci95", "完整语义契约正确率", "#1E293B", ""),
        ("geometry_sig_pass", "geometry_ci95", "下游二维几何一致率", "#475569", "..."),
    ]
    for idx, (m_key, ci_key, label, color, hatch) in enumerate(metrics):
        vals = [summary["suite_a"][a][m_key] / summary["suite_a"][a]["n"] * 100.0 for a in arms]
        yerr_lo = [max(0.0, vals[i] - summary["suite_a"][a][ci_key][0] * 100.0) for i, a in enumerate(arms)]
        yerr_hi = [max(0.0, summary["suite_a"][a][ci_key][1] * 100.0 - vals[i]) for i, a in enumerate(arms)]
        bars = ax1.bar(
            x + (idx - 1) * w, vals, width=w, label=label,
            color=color, edgecolor="#0F172A", linewidth=0.7, hatch=hatch,
            yerr=[yerr_lo, yerr_hi], capsize=2.5, error_kw={"elinewidth": 0.85, "ecolor": "#0F172A"},
        )
        for i_bar, (b, a) in enumerate(zip(bars, arms)):
            k = summary["suite_a"][a][m_key]
            n = summary["suite_a"][a]["n"]
            top_y = summary["suite_a"][a][ci_key][1] * 100.0 + (6.8 if idx == 1 else 1.8)
            ax1.text(b.get_x() + b.get_width() / 2.0, top_y, f"{k}/{n}",
                     ha="center", va="bottom", fontsize=7.0, color="#0F172A", fontweight="bold")

    ax1.set_xticks(x)
    ax1.set_xticklabels([arm_labels.get(a, a) for a in arms], fontsize=9)
    ax1.set_ylim(0, 126)
    ax1.set_ylabel("通过率 (%) ± Wilson 95% CI", fontsize=9.5, color="#0F172A")
    ax1.set_title("(a) 独立盲测需求理解（N=18，含风嘴保真与三态质量）", fontsize=10, fontweight="bold", pad=10)
    ax1.grid(axis="y", linestyle="--", alpha=0.35, color="#94A3B8")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(frameon=True, facecolor="white", edgecolor="#CBD5E1", fontsize=8, loc="lower right")

    # Panel (b): 18-task x 4-arm binary semantic contract audit matrix
    task_ids = []
    for r in rows:
        if r["task_id"] not in task_ids:
            task_ids.append(r["task_id"])
    lookup = {(r["arm"], r["task_id"]): int(r["semantic_contract_pass"]) for r in rows}
    mat = np.zeros((len(task_ids), len(arms)), dtype=float)
    for i, tid in enumerate(task_ids):
        for j, a in enumerate(arms):
            mat[i, j] = lookup.get((a, tid), 0)

    cmap = matplotlib.colors.ListedColormap(["#E11D48", "#CBD5E1"])
    ax2.imshow(mat, aspect="auto", cmap=cmap, vmin=0, vmax=1, alpha=0.72)
    for i in range(len(task_ids)):
        for j in range(len(arms)):
            ok = mat[i, j] >= 0.5
            ax2.text(j, i, "PASS" if ok else "FAIL", ha="center", va="center",
                     fontsize=7.2, fontweight="bold", color="#0F172A" if ok else "white")
    ax2.set_xticks(range(len(arms)))
    ax2.set_xticklabels([arm_labels.get(a, a).replace("\n", " ") for a in arms], fontsize=8.5)
    ax2.set_yticks(range(len(task_ids)))
    ax2.set_yticklabels(task_ids, fontsize=8)
    # Group dividers (3 tasks per group A1..A6)
    for boundary in (2.5, 5.5, 8.5, 11.5, 14.5):
        ax2.axhline(boundary, color="#0F172A", linewidth=1.0)
    group_labels = ["A1\n混单/否定", "A2\n多轮撤回", "A3\n风嘴保真", "A4\n三态质量", "A5\n锁与P16", "A6\n缺项越界"]
    for gi, gl in enumerate(group_labels):
        ax2.text(len(arms) - 0.42, gi * 3 + 1.0, gl, ha="left", va="center", fontsize=7.5, color="#334155")
    ax2.set_xlim(-0.5, len(arms) + 0.55)
    ax2.set_title("(b) 逐题完整语义契约通过矩阵（A1–A6 六类独立新题）", fontsize=10, fontweight="bold", pad=10)
    for sp in ax2.spines.values():
        sp.set_visible(False)

    plt.tight_layout()
    out_png = RESULTS_DIR / "fig_v3_suite_a_understanding.png"
    fig.savefig(out_png, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return out_png


def plot_suite_b(summary: dict, rows: list[dict]) -> Path:
    arms = list(summary["suite_b"].keys())
    short_names = {
        "rule_v3_text_driven": "规则基线\n(文本驱动)",
        "rule_v3_structured_oracle": "规则基线\n(结构化上界)",
        "gpt-6.1-sol": "gpt-6.1-sol",
        "gpt-6-astra": "gpt-6-astra",
        "gpt-5.6-terra": "gpt-5.6-terra",
    }

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.6, 5.1), gridspec_kw={"width_ratios": [1.45, 1.0]})
    fig.patch.set_facecolor("white")

    # Panel (a): 12-task x 5-arm decision matrix with eval count annotations
    task_ids = []
    for r in rows:
        if r["task_id"] not in task_ids:
            task_ids.append(r["task_id"])
    lookup = {(r["arm"], r["task_id"]): r for r in rows}
    mat = np.zeros((len(task_ids), len(arms)), dtype=float)
    for i, tid in enumerate(task_ids):
        for j, a in enumerate(arms):
            mat[i, j] = int(lookup[(a, tid)]["verified_pass"])

    cmap = matplotlib.colors.ListedColormap(["#E11D48", "#CBD5E1"])
    ax1.imshow(mat, aspect="auto", cmap=cmap, vmin=0, vmax=1, alpha=0.72)
    for i, tid in enumerate(task_ids):
        for j, a in enumerate(arms):
            rec = lookup[(a, tid)]
            ok = int(rec["verified_pass"]) == 1
            ev = rec["evaluations"]
            hv = int(rec["hard_violations"])
            txt = f"PASS ({ev}次)" if ok else f"FAIL ({ev}次)"
            if hv > 0:
                txt += f"\n!{hv}违规"
            ax1.text(j, i, txt, ha="center", va="center", fontsize=7.0,
                     fontweight="bold", color="#0F172A" if ok else "white")
    ax1.set_xticks(range(len(arms)))
    ax1.set_xticklabels([short_names.get(a, a) for a in arms], fontsize=8.3)
    ax1.set_yticks(range(len(task_ids)))
    ax1.set_yticklabels(task_ids, fontsize=8.2)
    for b in (2.5, 5.5, 8.5):
        ax1.axhline(b, color="#0F172A", linewidth=1.0)
    axis_labels = ["B1\n布置+截面", "B2\n板材悖论", "B3\n局部踩踏", "B4\n澄清/预算"]
    for gi, gl in enumerate(axis_labels):
        ax1.text(len(arms) - 0.42, gi * 3 + 1.0, gl, ha="left", va="center", fontsize=7.6, color="#334155")
    ax1.set_xlim(-0.5, len(arms) + 0.65)
    ax1.set_title("(a) 12 项独立多物理场闭环决策逐题结果（含评价次数与硬约束违规）", fontsize=9.8, fontweight="bold", pad=10)
    for sp in ax1.spines.values():
        sp.set_visible(False)

    # Panel (b): Pass rate & hard-constraint violations summary
    x = np.arange(len(arms))
    pass_pct = [summary["suite_b"][a]["verified_pass"] / summary["suite_b"][a]["n"] * 100.0 for a in arms]
    ci_lo = [max(0.0, pass_pct[i] - summary["suite_b"][a]["verified_ci95"][0] * 100.0) for i, a in enumerate(arms)]
    ci_hi = [max(0.0, summary["suite_b"][a]["verified_ci95"][1] * 100.0 - pass_pct[i]) for i, a in enumerate(arms)]
    viols = [summary["suite_b"][a]["total_hard_violations"] for a in arms]
    evals = [summary["suite_b"][a]["avg_evaluations"] for a in arms]

    bars = ax2.bar(
        x, pass_pct, width=0.52, color=["#64748B", "#94A3B8", "#0F172A", "#334155", "#475569"],
        edgecolor="#0F172A", linewidth=0.8,
        yerr=[ci_lo, ci_hi], capsize=3.0, error_kw={"elinewidth": 0.9, "ecolor": "#0F172A"},
    )
    for i_bar, (b, a, v, ev) in enumerate(zip(bars, arms, viols, evals)):
        k = summary["suite_b"][a]["verified_pass"]
        n = summary["suite_b"][a]["n"]
        top_y = summary["suite_b"][a]["verified_ci95"][1] * 100.0 + 2.4
        ax2.text(b.get_x() + b.get_width() / 2.0, top_y,
                 f"{k}/{n}\n均值{ev:.2f}次\n违规{v}", ha="center", va="bottom", fontsize=7.6, color="#0F172A", fontweight="bold")

    ax2.set_xticks(x)
    ax2.set_xticklabels([short_names.get(a, a) for a in arms], fontsize=8.2)
    ax2.set_ylim(0, 132)
    ax2.set_ylabel("任务完整验收通过率 (%) ± Wilson 95% CI", fontsize=9.2, color="#0F172A")
    ax2.set_title("(b) 多物理场闭环决策通过率、平均评价次数与硬违规统计", fontsize=9.8, fontweight="bold", pad=10)
    ax2.grid(axis="y", linestyle="--", alpha=0.35, color="#94A3B8")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    plt.tight_layout()
    out_png = RESULTS_DIR / "fig_v3_suite_b_decision.png"
    fig.savefig(out_png, dpi=300, bbox_inches="tight")
    plt.close(fig)
    return out_png


def main() -> None:
    summary = json.loads((RESULTS_DIR / "v3_benchmark_summary.json").read_text(encoding="utf-8"))
    with (RESULTS_DIR / "v3_suite_a_records.csv").open("r", encoding="utf-8-sig") as f:
        rows_a = list(csv.DictReader(f))
    with (RESULTS_DIR / "v3_suite_b_records.csv").open("r", encoding="utf-8-sig") as f:
        rows_b = list(csv.DictReader(f))
    p1 = plot_suite_a(summary, rows_a)
    p2 = plot_suite_b(summary, rows_b)
    print("Generated:", p1)
    print("Generated:", p2)


if __name__ == "__main__":
    main()
