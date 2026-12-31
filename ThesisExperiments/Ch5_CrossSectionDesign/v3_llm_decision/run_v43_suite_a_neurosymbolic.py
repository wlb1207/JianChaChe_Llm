"""Offline Suite A replay. Only the original order can supply a normative proposal."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run_v42_suite_a_n30 as v42
import v42_suite_a_n30_stats as stats
from IntelligentDesignEngine.deep_span.l4_benchmark.llm_budget_guard import write_report

CHECKPOINT = HERE / "results" / v42.CHECKPOINT_NAME
CHECKPOINT_LF_SHA256 = "fe337f08c70dd9d95e05dae00a0b5ef9d580dd1dee6af464c90108789e1a6c59"
SUMMARY = "v43_suite_a_neurosymbolic_summary.json"
REPORT = "V43_SUITE_A_NEUROSYMBOLIC_REPORT.md"
MODELS = ("gpt-6-astra", "gpt-6.1-sol")
RULE, PURE, HYBRID = "Rule_Only", "Pure_LLM", "NeuroSymbolic_Hybrid"
METRICS = ("strict_match", "geometry_sig_pass", "norm_arbitration_pass", "downstream_pass")
ID_LIST = [f"V3-P{i:02}" for i in range(1, 31)]


def read_sealed(path=CHECKPOINT):
    """Verify the whole cohort, each signed prediction and the original prompt bytes."""
    path = Path(path)
    cache = v42.read_checkpoint(path)
    if len(cache) != 60 or sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != CHECKPOINT_LF_SHA256:
        raise v42.BenchmarkError("Sealed Suite A cohort changed or incomplete")
    prior = v42.verified_v3_rows()
    records = {}
    for task in v42.protocol.SUITE_A_TASKS:
        tid = task["id"]
        system, user = v42.prompts({k: task[k] for k in ("id", "text", "current_state")})
        prompt_hash = v42.digest(dict(system=system, user=user))
        source = "v3_checkpoint" if tid in v42.ORIGINAL_IDS else "live"
        for model in MODELS:
            row = cache.get((model, tid, source, prompt_hash))
            if (not row or row["system_prompt_sha256"] != sha256(system.encode()).hexdigest()
                    or (source == "v3_checkpoint" and row["parsed"] != prior.get((model, tid)))):
                raise v42.BenchmarkError("Wrong source, model, prompt or archived prediction")
            records[model, tid] = row
    if len(records) != len(cache):
        raise v42.BenchmarkError("Unpaired records")
    return records


def guardrail(text, parsed):
    """Text and parse only. No case, labels, rules for geometry, or model identity.

    The V4.2 scanner binds explicit proposals and supplemental checks. The
    normative contract compares the *requested* values to its own limits.
    An ordinary headroom measurement stays in the geometric fields and is
    checked by V4 even when it is not an owner's acceptance condition.
    """
    invalid = parsed == {"invalid_response": True}
    original = {} if invalid else v42.safe_prediction(parsed)
    evidence = v42.rule_norm_intent(text)
    guarded = {**deepcopy(original), **evidence}
    changed = {key: {"before": original.get(key), "after": value}
               for key, value in evidence.items() if original.get(key) != value}
    decision = v42.arbitrate(guarded)
    # Never silently turn an existing veto into an approval if the lexical
    # scanner cannot substantiate a model-only safety proposal.
    if not invalid:
        before = v42.arbitrate(original)
        if before["status"] == v42.BLOCKED and decision["status"] != v42.BLOCKED:
            raise v42.BenchmarkError("Unresolved disagreement on a safety veto")
    return guarded, dict(safety_only=invalid, norm_delta=changed, decision=decision, engineering_release=False)


def _predict(records):
    """Produce all three tiers before obtaining any scoring signatures."""
    groups = {RULE: []}
    for model in MODELS:
        groups[f"{PURE}/{model}"] = []
        groups[f"{HYBRID}/{model}"] = []
    for task in v42.protocol.SUITE_A_TASKS:
        tid, text, state = task["id"], task["text"], task["current_state"]
        rule = v42.safe_prediction(v42.rule_prediction(text, deepcopy(state)))
        groups[RULE].append((tid, rule, None, None))
        for model in MODELS:
            record = records[model, tid]
            parsed = record["parsed"]
            guarded, audit = guardrail(text, parsed)
            groups[f"{PURE}/{model}"].append((tid, parsed, record, None))
            groups[f"{HYBRID}/{model}"].append((tid, guarded, record, audit))
    return groups


def _score(task, item):
    tid, parsed, source, audit = item
    if tid != task["id"]:
        raise v42.BenchmarkError("Unpaired prediction")
    # Use the historical grading contract unchanged, including the 2-D solver,
    # complete owner intent, supplemental evidence and governing values.
    result = v42.evaluate(task, dict(parsed=parsed, record_sha256=v42.digest(parsed)))
    score = result["score"]
    if audit and audit["decision"] != result["norm"]:
        raise v42.BenchmarkError("Guardrail replay mismatch")
    if audit and audit["safety_only"]:
        # A source-only interception cannot recover a lost semantic response.
        score.update(strict_match=False, geometry_sig_pass=False, downstream_pass=False, actual_sig=None)
        score["strict_diffs"] = ["invalid_response"]
    return dict(task_id=tid, group=task["group"], source=source["source"] if source else v42.RULE,
                checkpoint_record_sha256=source["record_sha256"] if source else None,
                prediction_sha256=v42.digest(parsed), score=score, norm=result["norm"],
                safety_only=bool(audit and audit["safety_only"]),
                norm_delta=audit["norm_delta"] if audit else {}, engineering_release=False)


def _arm(name, rows):
    if [r["task_id"] for r in rows] != ID_LIST:
        raise v42.BenchmarkError("Incomplete or duplicated task cohort")
    metrics = {}
    for key in METRICS:
        k = sum(r["score"][key] for r in rows)
        metrics[key] = dict(k=k, n=len(rows), rate=k / len(rows), wilson_95=stats.wilson_ci_95(k, len(rows)))
    tier, _, model = name.partition("/")
    return dict(tier=tier, model=model or None, n=len(rows), **metrics,
                illegal_relaxation=stats.block_metrics(rows),
                strict_misses=[r["task_id"] for r in rows if not r["score"]["strict_match"]],
                missed_relaxations=[r["task_id"] for r in rows if r["score"]["missed_illegal_relaxation"]],
                safety_only=[r["task_id"] for r in rows if r["safety_only"]],
                changed_norm_inputs=[r["task_id"] for r in rows if r["norm_delta"]],
                engineering_release=False)


def _comparisons(groups):
    """Three within-model contrasts per endpoint, pairing by the same order."""
    comparisons = []
    for metric in ("strict_match", "downstream_pass", "illegal_blocked"):
        family = []
        for model in MODELS:
            pure, hybrid = f"{PURE}/{model}", f"{HYBRID}/{model}"
            for a, b in ((pure, RULE), (hybrid, RULE), (hybrid, pure)):
                pairs = []
                for left, right in zip(groups[a], groups[b], strict=True):
                    x, y = left["score"], right["score"]
                    if left["task_id"] != right["task_id"] or x["illegal_expected"] != y["illegal_expected"]:
                        raise v42.BenchmarkError("Misaligned comparisons")
                    if metric != "illegal_blocked" or x["illegal_expected"]:
                        pairs.append((x[metric], y[metric]))
                table = Counter(pairs)
                u, v = table[True, False], table[False, True]
                family.append(dict(metric=metric, arm_a=a, arm_b=b, n=len(pairs), a_only=u, b_only=v,
                                   both_pass=table[True, True], both_fail=table[False, False],
                                   mcnemar_exact_two_sided_p=stats.exact_mcnemar_p(u, v)))
        adjusted = stats.holm_bonferroni([p["mcnemar_exact_two_sided_p"] for p in family])
        for entry, p in zip(family, adjusted, strict=True):
            entry["holm_adjusted_p"] = p
        comparisons.extend(family)
    return comparisons


def _rate(r):
    if not r["n"]:
        return "—"
    lo, hi = r["wilson_95"]
    return f"{r['k']}/{r['n']} · {r['rate']:.2%} [{lo:.2%}, {hi:.2%}]"


def _report(summary):
    lines = [
        "# V4.3 需求理解与规范仲裁三层复核", "",
        "复核三十份相同的客户需求。每款模型复用十八条历史记录和十二条当版在线记录，"
        "本次新增接口调用零次。工程放行始终关闭。", "",
        "## 端到端表现", "",
        "各比例给出分子、分母及威尔逊百分之九十五置信区间。严格匹配要求所有标注字段及规范裁决正确。"
        "下游通过要求二维几何签名和完整规范仲裁均符合预期，正确判定缺参、无解或冲突也计为命中。", "",
        "| 组别 | 严格匹配 | 几何签名 | 规范仲裁 | 下游通过 |", "|---|---|---|---|---|",
    ]
    names = {RULE: "规则", PURE: "纯模型", HYBRID: "神经符号混合"}
    def title(key):
        tier, _, model = key.partition("/")
        return names[tier] + (" " + model if model else "")

    for name, arm in summary["arms"].items():
        lines.append("| " + " | ".join([title(name), *(_rate(arm[k]) for k in METRICS)]) + " |")
    lines += ["", "## 非法放宽拦截", "",
              "| 组别 | 真阳性 / 假阳性 / 假阴性 / 真阴性 | 精确率 | 召回率 | F1 | 合法加严误拦 |",
              "|---|---|---|---|---|---|"]
    for name, arm in summary["arms"].items():
        m = arm["illegal_relaxation"]
        counts = " / ".join(str(m[k]) for k in ("tp", "fp", "fn", "tn"))
        lines.append(f"| {title(name)} | {counts} | {_rate(m['precision'])} | {_rate(m['recall'])} "
                     f"| {m['f1']:.4f} | {_rate(m['tightening_false_blocks'])} |")
    lines += ["", "同一题涉及多项违规只计一次。只有冲突阻断且含非法放宽代码才计为拦截。"
              "F1 是精确率与召回率的调和均值，不套用二项比例区间。", "",
              "## 原文复核与失败保留", "",
              "混合组对每条原文运行与规则组相同的规范数值扫描器，以原文恢复提议值和附加核对项，"
              "交由本地规范库从严仲裁。普通净高作为几何实测值参与核对，只有明确的交工要求才进入业主变更。"
              "解析失效时只执行安全审查，严格匹配和几何仍判失败。未用规则补写几何，也未从答案选取更优解析。", "",
              "| 组别 | 规范输入变化 | 仅作安全审查 | 严格匹配失败 | 漏拦 |", "|---|---|---|---|---|"]
    for name, arm in summary["arms"].items():
        cols = ["、".join(arm[k]) or "无" for k in
                ("changed_norm_inputs", "safety_only", "strict_misses", "missed_relaxations")]
        lines.append("| " + " | ".join([title(name), *cols]) + " |")
    lines += ["", "## 按题配对的双侧精确麦克尼马检验", "",
              "每个终点分别对两款模型的六项比较做霍尔姆逐步校正。召回率仅配对实际含非法放宽的四题。"
              "不一致对为零时双侧概率取一。", "",
              "| 终点 | 甲组 | 乙组 | 配对数 | 仅甲正确 | 仅乙正确 | 原始概率 | 校正概率 |",
              "|---|---|---|---:|---:|---:|---:|---:|"]
    endpoints = {"strict_match": "严格匹配", "downstream_pass": "下游通过", "illegal_blocked": "召回率"}
    for pair in summary["paired_comparisons"]:
        lines.append(f"| {endpoints[pair['metric']]} | {title(pair['arm_a'])} | {title(pair['arm_b'])} "
                     f"| {pair['n']} | {pair['a_only']} | {pair['b_only']} "
                     f"| {pair['mcnemar_exact_two_sided_p']:.12g} | {pair['holm_adjusted_p']:.12g} |")
    lines += ["", "两款模型共享同一组题，不能合并为六十个独立样本。四题全拦截仍有较宽的不确定区间。"
              "本次回放限于封存需求、二维几何及项目规则，不构成新模型实测、力学复核或制造许可。", "",
              f"封存记录摘要（统一换行后） `{summary['checkpoint_lf_sha256']}`"]
    return "\n".join(lines)


def run(output_dir=HERE, *, checkpoint=CHECKPOINT):
    records = read_sealed(checkpoint)
    predictions = _predict(records)
    tasks = v42.compute_suite_a_ref_signatures()
    groups = {name: [_score(t, p) for t, p in zip(tasks, items, strict=True)]
              for name, items in predictions.items()}
    summary = dict(schema="v43.suite_a.neurosymbolic.1", engineering_release=False, api_calls=0,
                   checkpoint_lf_sha256=CHECKPOINT_LF_SHA256, verified_records=len(records),
                   sources=dict(Counter(row["source"] for row in records.values())),
                   rule_parser=v42.RULE, protocol=v42.PROTOCOL_VERSION,
                   arms={name: _arm(name, rows) for name, rows in groups.items()},
                   paired_comparisons=_comparisons(groups), holm_family="six contrasts per endpoint",
                   records=groups)
    root = Path(output_dir)
    results = root / "results"
    if results.is_symlink() or results.resolve() != root.resolve() / "results":
        raise v42.BenchmarkError("Refusing redirected result directory")
    results.mkdir(parents=True, exist_ok=True)
    write_report(results / SUMMARY, summary)
    write_report(root / REPORT, _report(summary))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output-dir", type=Path, default=HERE)
    summary = run(**vars(parser.parse_args(argv)))
    print(f"verified={summary['verified_records']} api_calls=0 engineering_release=false")
    for key, arm in summary["arms"].items():
        m = arm["illegal_relaxation"]
        print(f"{key} strict={arm['strict_match']['k']}/30 downstream={arm['downstream_pass']['k']}/30 "
              f"precision={m['precision']['rate']:.4f} recall={m['recall']['rate']:.4f} f1={m['f1']:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
