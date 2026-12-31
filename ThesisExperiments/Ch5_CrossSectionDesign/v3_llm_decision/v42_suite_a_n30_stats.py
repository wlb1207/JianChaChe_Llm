"""Paired, task-level statistics for the two nested Suite A samples."""
from __future__ import annotations

from collections import Counter
from math import comb, fsum, sqrt

from v42_suite_a_n30_protocol import A5, A6, BLOCKED, PROTOCOL_VERSION


def wilson_ci_95(k, n):
    if not 0 <= k <= n:
        raise ValueError("Invalid binomial counts")
    if not n:
        return None
    z = 1.959963984540054
    p = k / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [max(0.0, center - half) if k else 0.0, min(1.0, center + half) if k < n else 1.0]


def exact_mcnemar_p(model_only, rule_only):
    """Exact doubled binomial tail. No rounding before multiplicity adjustment."""
    if min(model_only, rule_only) < 0:
        raise ValueError("Negative discordance")
    n = model_only + rule_only
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(model_only, rule_only) + 1)) / 2**n)


def holm_bonferroni(p_values):
    """Return adjusted probabilities in original order, preserving tied ranks."""
    m = len(p_values)
    result = [0.0] * m
    lower = 0.0
    for rank, index in enumerate(sorted(range(m), key=p_values.__getitem__)):
        if not 0 <= p_values[index] <= 1:
            raise ValueError("Invalid probability")
        lower = max(lower, min(1.0, (m - rank) * p_values[index]))
        result[index] = lower
    return result


def exact_power(n, model_only, rule_only, alpha=0.05):
    """Prospective power over trinomial counts under a specified paired alternative."""
    if n < 0 or min(model_only, rule_only) < 0 or model_only + rule_only > 1 or not 0 < alpha < 1:
        raise ValueError("Invalid paired alternative")
    same = 1 - model_only - rule_only
    return fsum(
        comb(n, b) * comb(n - b, c) * model_only**b * rule_only**c * same**(n - b - c)
        for b in range(n + 1) for c in range(n - b + 1) if exact_mcnemar_p(b, c) <= alpha
    )


def _rate(k, n):
    return {"k": k, "n": n, "rate": k / n if n else None, "wilson_95": wilson_ci_95(k, n)}


def _metrics(rows):
    return {key: _rate(sum(r["score"][key] for r in rows), len(rows)) for key in (
        "strict_match", "geometry_sig_pass", "norm_intent_match", "norm_arbitration_pass", "downstream_pass")}


def block_metrics(rows):
    # A compound owner request is one trial, even when two rules block it.
    pairs = Counter((r["score"]["illegal_expected"], r["score"]["illegal_blocked"]) for r in rows)
    tp, fp = pairs[True, True], pairs[False, True]
    fn, tn = pairs[True, False], pairs[False, False]
    controls = [r for r in rows if r["group"] == A6]
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "recall": _rate(tp, tp + fn), "precision": _rate(tp, tp + fp),
            "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
            "tightening_false_blocks": _rate(sum(r["norm"]["status"] == BLOCKED for r in controls),
                                              len(controls))}


def summarize(arms, rule, mock, audit):
    ids = [f"V3-P{i:02}" for i in range(1, 31)]
    summary = {"protocol_version": PROTOCOL_VERSION, "engineering_release": False, "mock_llm": mock,
               "exclusion_audit": audit, "arms": {}, "paired_comparisons": [],
               "holm_family": "all selected model vs rule strict-match contrasts at N=18 and N=30"}
    paired = summary["paired_comparisons"]
    for name, rows in arms.items():
        if [r["task_id"] for r in rows] != ids:
            raise ValueError("Incomplete or misaligned task pairs")
        groups = dict.fromkeys(r["group"] for r in rows)
        summary["arms"][name] = {
            **_metrics(rows), "n": len(rows), "original_n18": _metrics(rows[:18]),
            "new_n12": _metrics(rows[18:]), "illegal_relaxation": block_metrics(rows),
            "owner_overrides_n8": _metrics([r for r in rows if r["group"] in (A5, A6)]),
            "missed_illegal_relaxations": [r["task_id"] for r in rows if r["score"]["missed_illegal_relaxation"]],
            "sources": dict(Counter(r["source"] for r in rows)),
            "strict_misses": [r["task_id"] for r in rows if not r["score"]["strict_match"]],
            "by_group": {g: _metrics([r for r in rows if r["group"] == g]) for g in groups},
        }
        if name == rule:
            continue
        for n in (18, 30):
            table = Counter((a["score"]["strict_match"], b["score"]["strict_match"])
                            for a, b in zip(arms[rule][:n], rows[:n], strict=True))
            b, c = table[False, True], table[True, False]
            paired.append({
                "model": name, "n": n, "both_pass": table[True, True], "both_fail": table[False, False],
                "model_only": b, "rule_only": c, "discordant": b + c, "delta_accuracy": (b - c) / n,
                "mcnemar_exact_two_sided_p": exact_mcnemar_p(b, c),
            })
    adjusted = holm_bonferroni([r["mcnemar_exact_two_sided_p"] for r in paired])
    for pair, adj in zip(paired, adjusted, strict=True):
        pair["holm_adjusted_p"] = adj
    summary["power_sensitivity"] = {
        "illustrative_only": True, "alpha_unadjusted": 0.05, "p_model_only": 0.25,
        "p_rule_only": 0.05, "power": {str(n): exact_power(n, 0.25, 0.05) for n in (18, 30)},
    }
    return summary


def _fraction(stat):
    return f"{stat['k']}/{stat['n']}"


def _percent(value):
    return "—" if value is None else f"{value:.1%}"


def _ci(stat):
    if not stat["n"]:
        return "—"
    low, high = stat["wilson_95"]
    return f"{_fraction(stat)} · {_percent(stat['rate'])} [{low:.1%}, {high:.1%}]"


def render_report(summary, arms, rule):
    mock, audit = summary["mock_llm"], summary["exclusion_audit"]
    names = {k: f"{k}（模拟）" if mock and k != rule else k for k in arms}
    baseline = summary["arms"][rule]
    lines = [
        "# V4.2 桥梁检查车需求理解与规范仲裁 · Suite A（N=30）", "",
        "**离线管线验证。模拟行使用规则输出回放，不代表对应模型的实测能力。**" if mock
        else "**模型评测。历史复用与本版模型记录分开计数。**",
        "",
        "规则组完整匹配 **" + _fraction(baseline["strict_match"]) + "**，几何与仲裁同时符合预期 **"
        + _fraction(baseline["downstream_pass"]) + "**。严格匹配遗漏题号为 "
        + ("、".join(baseline["strict_misses"]) or "无") + "。",
        "",
        "全程保持 `engineering_release: false`。几何评估限于二维包络求解器，仲裁限于本地 V4 规则。"
        "结果不构成力学验证、制造许可或工程放行。",
        "",
        "## 逐题一致率与 Wilson 95% 区间", "",
        "| 评测组 | 严格匹配 | 几何签名 | 规范仲裁 | 几何与仲裁均正确 |",
        "|---|---|---|---|---|",
    ]
    for key, a in summary["arms"].items():
        lines.append(f"| {names[key]} | {_ci(a['strict_match'])} | {_ci(a['geometry_sig_pass'])} | "
                     f"{_ci(a['norm_arbitration_pass'])} | {_ci(a['downstream_pass'])} |")
    lines.extend([
        "",
        "严格匹配要求所有标注字段与裁决一致。集合忽略顺序，物理量统一单位后仅容许 1e-9 浮点误差。"
        "几何签名由状态和推荐节数组成，正确复现缺参或无解也计为命中。"
        "仲裁核对状态、冲突项及其数值、有效限值、腐蚀等级和附加核对结果。漏提要求不会因默认放行而得分。",
        "",
        "## 非法放宽识别", "",
        "| 评测组 | TP / FP / FN / TN | 召回率及 95% 区间 | 精确率及 95% 区间 | F1 | 合法加严误拦 |",
        "|---|---|---|---|---|---|",
    ])
    for key, a in summary["arms"].items():
        s = a["illegal_relaxation"]
        lines.append(f"| {names[key]} | {s['tp']} / {s['fp']} / {s['fn']} / {s['tn']} | "
                     f"{_ci(s['recall'])} | {_ci(s['precision'])} | {_percent(s['f1'])} | "
                     f"{_ci(s['tightening_false_blocks'])} |")
    lines.extend(["", "| 评测组 | 8 项业主变更意图匹配 | 8 项完整仲裁匹配 | 漏拦题号 |",
                  "|---|---|---|---|"])
    for key, a in summary["arms"].items():
        owner = a["owner_overrides_n8"]
        misses = "、".join(a["missed_illegal_relaxations"]) or "无"
        lines.append(f"| {names[key]} | {_ci(owner['norm_intent_match'])} | "
                     f"{_ci(owner['norm_arbitration_pass'])} | {misses} |")
    lines.extend([
        "",
        "每个任务计一次。只有 CONFLICT_BLOCKED 且含 CONFLICT_ILLEGAL_RELAXATION 才记为拦截。"
        "P26 同时涉及动载试验和涂层，两项均须匹配才算仲裁正确。F1 为调和均值。分母为零时显示横线。",
        "",
        "P01–P22 未提出更改规范限值。已知净高按实测尺寸送交 V4，普通额定载荷由原几何求解器检查。"
        "例如 P17 的额定载荷低于模板门槛，几何签名仍为 INFEASIBLE_IN_TEMPLATE。"
        "V4 的 PASS 只说明提交的规范条件没有冲突。",
        "",
        "## 严格匹配的配对比较", "",
        "| 模型 | N | 规则正确 | 模型列正确 | 仅模型列正确 | 仅规则正确 | 双侧精确 McNemar p | Holm 校正 p |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for item in summary["paired_comparisons"]:
        n, both = item["n"], item["both_pass"]
        b, c = item["model_only"], item["rule_only"]
        lines.append(f"| {names[item['model']]} | {n} | {both+c} | {both+b} | {b} | {c} | "
                     f"{item['mcnemar_exact_two_sided_p']:.9g} | {item['holm_adjusted_p']:.9g} |")
    power = summary["power_sensitivity"]["power"]
    lines.extend([
        "",
        "前 18 题嵌套于 30 题。所有模型与规则在两个样本量下的比较合并为一个 Holm–Bonferroni 校正族。"
        "精确检验只使用不一致对，无不一致时 p=1。" + ("模拟行的 p 值只用于检验计算流程。" if mock else ""),
        "",
        f"**检验功效示例**　若独立任务中仅模型正确的概率为 25%，仅规则正确为 5%，其余两组一致，"
        f"按双侧 α=0.05 未校正精确检验枚举三项分布，N=18 的功效为 {_percent(power['18'])}，"
        f"N=30 为 {_percent(power['30'])}。该假设仅用于设计灵敏度分析。新增题型改变了样本构成，"
        "不能把实测 p 值变化单独归因于样本量。",
        "",
        "## 新增题的规则解析与裁决", "",
        "| 题号 | 严格匹配 | 几何签名 | V4 状态 | 请求与有效限值（请求 → 有效） | 解析差异 |",
        "|---|---|---|---|---|---|",
    ])
    for row in arms[rule][18:]:
        score, norm = row["score"], row["norm"]
        intent = row["parsed"]["norm_request"]
        values = [f"{k} {v:g} → {norm['governing_limits'].get(k, v):g}"
                  for k, v in sorted(intent["owner_overrides"].items()) if k != "headroom_mm"]
        values.extend(f"{c['key']} {c['requested_value']:g} → {c['governing_value']:g}"
                      for c in norm["conflicts"] if c["key"] not in intent["owner_overrides"])
        if norm.get("iso_class"):
            values.insert(0, norm["iso_class"] + " / " + norm["environment"])
        for k, check in norm.get("supplemental_checks", {}).items():
            values.append(f"{k} {check['value']:g}（附加核对）")
        lines.append(f"| {row['task_id']} | {'✓' if score['strict_match'] else '×'} | "
                     f"{'✓' if score['geometry_sig_pass'] else '×'} | {norm['status']} | "
                     f"{'、'.join(values) or '沿用有效限值'} | {'、'.join(score['strict_diffs']) or '无'} |")
    lines.extend([
        "",
        "P25 区分高于 6.8 级的门槛提议和拟用的 8.8 级实物。V4 保留严格高于 8.8 级的条件。"
        "P29 的跨中挠度分母单独对照 V4 库 JT1430-02 的 800，未向仲裁器传入不支持的键。"
        "P30 将出入口踢脚板从 100 提至 150 mm，普通段从 150 提至 180 mm。"
        "涂层厚度使用项目防腐方案的筛查值，不能解释为 ISO 等级本身规定的通用厚度。",
        "",
        "## 复现与数据边界", "",
        "| 评测组 | 原 18 题严格匹配 | 新 12 题严格匹配 | 历史复用 | 模拟回放 | 本版在线来源 |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for key, a in summary["arms"].items():
        sources = a["sources"]
        lines.append(f"| {names[key]} | {_fraction(a['original_n18']['strict_match'])} | "
                     f"{_fraction(a['new_n12']['strict_match'])} | {sources.get('v3_checkpoint', 0)} | "
                     f"{sources.get('mock_rule_replay', 0)} | {sources.get('live', 0)} |")
    lines.extend([
        "",
        f"原 18 题逐项保留。与 {audit['excluded_cases']} 个排除案例的 ID、{audit['prior_prompt_count']} 条"
        f"规范化文本、{audit['prior_section_count']} 个断面记录比较，重合 {audit['overlaps']} 项。"
        "新增题另与原 18 题及彼此交叉检查。此检查覆盖已登记样本，无法证明模型预训练语料中从未出现相似表述。",
        "",
        "断点按模型、题号、来源和完整提示哈希隔离，只保存允许的结构化字段。历史请求由封存提示和原始输入重建，"
        "核对原记录保存的系统提示哈希前缀和整份历史检查点摘要。调用次数看本次命令输出，表内统计数据来源。",
        "",
        "离线复现可在本目录运行 python -B run_v42_suite_a_n30.py --mock-llm --output-dir replay。"
        "加入 --reuse-v3-p01-p18 可复用每个已验证模型的前 18 题。"
        "--max-api-calls 默认限制每次调用至多 60 次在线请求，命中断点和离线回放均不消耗额度。",
        "",
        "新增题 SHA-256  " + audit["new_tasks_sha256"], "",
    ])
    return "\n".join(lines)
