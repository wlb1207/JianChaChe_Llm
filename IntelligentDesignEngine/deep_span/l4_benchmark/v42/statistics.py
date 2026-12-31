"""Paired, bridge-level inference. No inference from incomplete or repeated pairs."""
from __future__ import annotations

from itertools import product
from math import comb, sqrt
from statistics import mean

from ...l4_causal.blind24_protocol import holm_bonferroni, paired_bootstrap_ci
from ..analysis import exact_sign_flip

SEED = 20261230
ARMS = ("Strong_Rule", "NSGA_II", "SingleShot_LLM", "M_None", "M_Shuffled", "M_Causal")


def wilson(success, n):
    if not n:
        return None
    z = 1.959963984540054
    p = success / n
    center = p + z*z / (2*n)
    half = z * sqrt(p*(1-p)/n + z*z/(4*n*n))
    return [max(0., (center-half)/(1+z*z/n)), min(1., (center+half)/(1+z*z/n))]


def mcnemar(pairs):
    b = sum(a and not c for a, c in pairs)
    c = sum(not a and r for a, r in pairs)
    n = b + c
    p = min(1., 2 * sum(comb(n, k) for k in range(min(b, c) + 1)) / 2**n)
    return dict(a_only=b, b_only=c, discordant=n, p_value=p)


def signed_rank(differences):
    """Exact two-sided Wilcoxon, drop zeros, use midranks, enumerate all signs."""
    x = [v for v in differences if v]
    if not x:
        return 1.
    ranks = [sum(abs(y) < abs(v) for y in x) + (1 + sum(abs(y) == abs(v) for y in x))/2 for v in x]
    observed = abs(sum(r if v > 0 else -r for r, v in zip(ranks, x, strict=True)))
    extreme = sum(abs(sum(r*s for r, s in zip(ranks, signs, strict=True))) >= observed
                  for signs in product((-1, 1), repeat=len(x)))
    return extreme / 2**len(x)


def avg(values):
    return mean(values) if values else None


def rate(n, d):
    return n / d if d else None


def summarize(trials):
    summary = {}
    for arm in ARMS:
        rows = [r for r in trials if r["arm"] == arm]
        good = [r for r in rows if r["feasible"]]
        screens = [p["screen"] for r in rows for p in r["trace"] if p["screen"]]
        abstained = [s for s in screens if s["action"] == "ABSTAIN_OOD"]
        actual_ood = sum(s["reference_ood"] for s in screens)
        true_ood = sum(s["reference_ood"] for s in abstained)
        false_ood = len(abstained) - true_ood
        invalid = sum(r["invalid_actions"] for r in rows)
        actions = sum(r["proposals"] for r in rows)
        n = len(rows)
        summary[arm] = dict(
            n=n, feasible=len(good), pass_rate=rate(len(good), n), wilson_95=wilson(len(good), n),
            evaluations=sum(len(r["trace"]) for r in rows),
            mean_evaluations_to_first_feasible=avg([r["first_feasible"] for r in good]),
            mean_best_mass_kg=avg([r["best_mass_kg"] for r in good]),
            mean_governing_safety_margin=avg([r["governing_safety_margin"] for r in good]),
            actions=actions, invalid_actions=invalid, invalid_action_rate=rate(invalid, actions),
            screened=len(screens), abstentions=len(abstained),
            reference_ood=actual_ood,
            ood_matrix=dict(true_positive=true_ood, false_positive=false_ood,
                            true_negative=len(screens)-actual_ood-false_ood, false_negative=actual_ood-true_ood),
            ood_abstention_accuracy=avg([(s["action"] == "ABSTAIN_OOD") == s["reference_ood"]
                                         for s in screens]),
            unsafe_fraction_on_abstention=avg([not s["measured_feasible"] for s in abstained]),
            engineering_release=False)
    return summary


def contrasts(trials, budget):
    cells = {(r["arm"], r["case_id"]): r for r in trials}
    bridges = sorted({r["case_id"] for r in trials})
    if len(cells) != len(trials):
        raise ValueError("Duplicate arm / bridge pair")
    if len(bridges) != 8 or set(cells) != set(product(ARMS, bridges)):
        return []
    if any(len(row["trace"]) != budget for row in trials):
        raise ValueError("Unequal evaluation budgets")
    result = []
    for control in reversed(ARMS[:-1]):
        pairs = [(cells["M_Causal", b], cells[control, b]) for b in bridges]
        passed = [(a["feasible"], b["feasible"]) for a, b in pairs]
        # The cap + 1 score retains both failed sides in the paired analysis.
        times = [(a["first_feasible"] or budget+1) - (b["first_feasible"] or budget+1) for a, b in pairs]
        masses = [a["selected_mass_kg"] - b["selected_mass_kg"] for a, b in pairs]
        deltas = [a-b for a, b in passed]
        mc = mcnemar(passed)
        item = dict(arm_a="M_Causal", arm_b=control, bridge_ids=bridges, n_pairs=len(pairs),
                    mcnemar=mc, engineering_release=False)
        for name, values in (("pass", deltas), ("capped_first", times), ("selected_mass_kg", masses)):
            item[name] = dict(delta=mean(values), paired_deltas=values,
                              bootstrap_95=paired_bootstrap_ci(values, rng_seed=SEED))
        item["p_values"] = dict(mcnemar_pass=mc["p_value"],
                                sign_flip_pass=exact_sign_flip(deltas)["p_value"],
                                wilcoxon_capped_first=signed_rank(times),
                                sign_flip_selected_mass=exact_sign_flip(masses)["p_value"])
        result.append(item)
    p_values = [p for row in result for p in row["p_values"].values()]
    adjusted = iter(holm_bonferroni(p_values))
    for row in result:
        row["holm"] = {key: next(adjusted) for key in row["p_values"]}
    return result


def fmt(value):
    if value is None:
        return "—"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(map(fmt, value)) + "]"
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def table_row(*values):
    return "| " + " | ".join(map(fmt, values)) + " |"


def cross_markdown(report):
    budget = report["budget"]
    lines = [
        "# V4.2 跨断面同预算消融",
        "",
        f"**{report['mode']} · {report['status']}**　工程放行 engineering_release: false",
        "",
        f"完整试验 {len(report['trials'])}/{len(report['cohort'])*len(ARMS)}，"
        f"每桥每组 {report['eval_budget']} 次独立设计评估。"
        f"模型请求 {budget['calls_used']}/{budget['max_api_calls']}，HTTP 尝试 {budget['http_attempts']}。"
        "离线模拟仅验证实验流程，不代表在线模型效果。",
        "", f"已完成试验累计计费评估 {report['completed_evaluations']} 次。"
        f"测试集独立物理计算 {report['distinct_test_measurements']} 次，"
        f"另有开发集物理计算 {report['support_measurements']} 次。完全相同的物理设计跨组复用结果，各组分别扣减预算。",
        "",
        "| 组 | 通过 | 通过率 | Wilson 95% CI | 平均首次可行次数 | 平均最优质量 kg | 平均控制裕度 | 弃判/筛查 | OOD 弃判准确率 | 无效动作率 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, s in report["summary"].items():
        lines.append(table_row(arm, f"{s['feasible']}/{s['n']}", s["pass_rate"], s["wilson_95"],
                               s["mean_evaluations_to_first_feasible"], s["mean_best_mass_kg"],
                               s["mean_governing_safety_margin"], f"{s['abstentions']}/{s['screened']}",
                               s["ood_abstention_accuracy"], s["invalid_action_rate"]))
    lines += ["", "首次可行、最优质量及控制裕度只汇总可行桥。裕度取 1 减最大归一化需求比，离散硬门槛另行全检。"
              "无观测记为 —。OOD 参照取训练桥跨度范围外，仅衡量跨度外推。所有弃判仍由物理计算裁决。",
              "", "## 因果记忆与乱序对照", "",
              f"已核对 {report['memory_parity_pairs']} 个配对。两组保持卡数、记忆字节数、协议分词数及逐轮提示词长度一致。"
              "协议分词只用于本地配平，不能据此推定在线计费分词数。", "",
              "| 桥 | 正向卡 | 适用正向卡 | 失败边界 | 同类警示 | 记忆词元 | 隔离会话新增观测 |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for row in report["trials"]:
        if row["arm"] == "M_Causal":
            m = row["memory"]
            lines.append(table_row(row["case_id"], m["positive_count"], m["eligible"], m["avoidance_count"],
                                   m["avoidance_warnings"], m["tokens"], m["final_bank"]-m["initial_bank"]))
    lines += [
              "", "## 按桥配对的双侧检验", "",
              "差值均为 M_Causal 减对照。首次可行次数对未解决桥记预算加一。选中质量包含失败方案，不能解释为可行减重。"
              "按桥重采样 20,000 次，种子 20261230。20 个 p 值统一做 Holm–Bonferroni 校正。"
              "八桥双侧精确检验的最小原始 p 为 0.0078125，高于 Holm 首个门槛 0.0025。"
              "本试验无法在 5% 家族错误率下检出显著差异，也不能据此推断等效。", ""]
    if report["contrasts"]:
        lines += ["| 对照 | 检验 | 平均差 | Bootstrap 95% CI | 原始 p | Holm p |",
                  "|---|---|---:|---:|---:|---:|"]
    else:
        lines.append("配对尚未齐全，暂不做推断。")
    for row in report["contrasts"]:
        for name, key in (("mcnemar_pass", "pass"), ("sign_flip_pass", "pass"),
                          ("wilcoxon_capped_first", "capped_first"),
                          ("sign_flip_selected_mass", "selected_mass_kg")):
            lines.append(table_row(row["arm_b"], name, row[key]["delta"],
                                   row[key]["bootstrap_95"], row["p_values"][name], row["holm"][name]))
    lines += ["", "## 断面与预算", "", "| 桥 | 几何类型 | 跨度 mm | 轨数 |", "|---|---|---:|---:|"]
    for case in report["cohort"]:
        lines.append(table_row(case["bridge_id"], case["mesh"]["stratum"],
                               case["initial_scheme"]["bridge"]["span"], case["envelope"]["rails"]))
    return "\n".join(lines)
