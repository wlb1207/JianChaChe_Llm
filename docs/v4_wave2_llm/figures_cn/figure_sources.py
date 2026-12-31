"""六幅论文图的数据读取、分母复核和长表导出。只读仓库输入。"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import itertools
import json
import math
from pathlib import Path
import re
from statistics import mean, NormalDist
import subprocess
import sys

from replay_manufacturing import BENCH, INDEX, SPECS

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT))
STEMS = (
    "fig01_norm_rag_arbitration", "fig02_suite_a_neurosymbolic",
    "fig03_cross10_causal_ablation", "fig04_steering16_hot_reconfig",
    "fig05_multifidelity_flange_submodel", "fig06_3way_2d_drawing_benchmark",
)
NORM = "docs/v4_norms/v4_rag_benchmark_results.json"
NORM_CATALOG = "docs/v4_norms/v4_18_standards_catalog.json"
COAT = "IntelligentDesignEngine/deep_span/v4_norms/kb_v4/V4_COATING_TOLERANCE_JTT_722_1804_19804.json"
SUITE = "ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v43_suite_a_neurosymbolic_summary.json"
CROSS = "docs/v4_wave2_llm/v43_cross10/v43_cross10_results.json"
STEER = "docs/v4_wave2_llm/v43_steering16/v43_steering16_results.json"
FACT = "docs/v4_flagships/submodel_v4/v41_multi_fidelity_factory_checks.json"
SPLICE = "docs/v4_flagships/submodel_v4/tensile_splice/m1_tensile_splice_evidence.json"
LIMIT_NOTE = str(Path(SPLICE).with_name("m1_tensile_splice_report.md").as_posix())
INPUTS = ((NORM, COAT, NORM_CATALOG), (SUITE,), (CROSS,), (STEER,), (FACT, SPLICE), (BENCH, INDEX, *SPECS))
COLUMNS = ("面板", "对象", "组别或工况", "指标", "数值", "单位", "分子", "分母",
           "95%区间下限", "95%区间上限", "来源", "字段或计算依据", "说明")


def check(condition, what):
    if not condition:
        raise ValueError(what)


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def read(rel):
    data = json.loads((ROOT / rel).read_text("utf-8-sig"))
    check(data["engineering_release"] is False, f"研究标记不符 {rel}")
    return data


def fmt(x, places=4):
    """Decimal half-up for displayed values only. CSVs retain source precision."""
    return format(Decimal(str(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), "f")


def near(a, b, why, tol=1e-8):
    check(math.isclose(a, b, rel_tol=0, abs_tol=tol), why)


def wilson(k, n):
    check(0 <= k <= n and n > 0, "无效二项计数")
    z = NormalDist().inv_cdf(0.975)
    p = k / n
    f = 1 + z*z/n
    mid = (p + z*z/(2*n)) / f
    half = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / f
    return (max(0., mid-half) if k else 0., min(1., mid+half) if k < n else 1.)


def signed_rank_p(deltas):
    """双侧精确符号秩检验，去除零差，等绝对差取平均秩。"""
    active = sorted((abs(d), d > 0) for d in deltas if d)
    ranks, observed = [], 0
    for _, g in itertools.groupby(active, key=lambda item: item[0]):
        signs = [pos for _, pos in g]
        twice_rank = 2 * len(ranks) + len(signs) + 1
        observed += twice_rank * sum(1 if pos else -1 for pos in signs)
        ranks.extend([twice_rank] * len(signs))
    check(len(ranks) < 22, "精确枚举样本数过大")
    totals = [0]
    for r in ranks:
        totals = [v+delta for v in totals for delta in (-r, r)]
    return sum(abs(v) >= abs(observed) for v in totals) / len(totals)


def mcnemar_p(wins, losses):
    n = wins + losses
    return min(1., 2 * sum(math.comb(n, k) for k in range(min(wins, losses)+1)) / 2**n)


def verify_holm(pairs):
    last = 0.
    for i, (p, adjusted) in enumerate(sorted(pairs)):
        last = min(1., max(last, (len(pairs)-i)*p))
        near(adjusted, last, "多重比较校正不符")


@dataclass
class Source:
    index: int
    rows: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)

    def add(self, panel, item, group, metric, value, unit, pointer, *, numerator="", denominator="",
            interval=("", ""), source=None, note=""):
        source = source or INPUTS[self.index-1][0]
        if isinstance(value, (float, int)):
            check(math.isfinite(value), "不得导出非有限数")
        self.rows.append((panel, item, group, metric, value, unit, numerator, denominator,
                          *interval, source, pointer, note))

    def rate(self, panel, item, group, metric, k, n, pointer, *, ci=None, published=None, note=""):
        calculated = wilson(k, n)
        if ci is not None:
            for x, y in zip(ci, calculated, strict=True):
                near(x, y, "威尔逊区间不符", 5e-7)
        if published is not None:
            near(k/n, published, "通过率与计数不符", 5e-7)
        lo, hi = ci if ci is not None else calculated
        self.add(panel, item, group, metric, k/n, "比例", pointer, numerator=k, denominator=n,
                 interval=(lo, hi), note=note or "威尔逊区间")
        return dict(k=k, n=n, p=k/n, lo=lo, hi=hi)

    def save(self):
        stem = STEMS[self.index-1]
        file = OUT / (stem + ".source-data.csv")
        check({r[0] for r in self.rows} == set("abc"), "面板数据不完整")
        with file.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(COLUMNS)
            writer.writerows(self.rows)
        with file.open("r", newline="", encoding="utf-8-sig") as stream:
            contents = list(csv.reader(stream))
        check(tuple(contents[0]) == COLUMNS and
              contents[1:] == [list(map(str, r)) for r in self.rows], "源数据读回失败")
        self.evidence["csv_rows"] = dict(Counter(r[0] for r in self.rows))


PACK_NAMES = {
    "GB_4053_2_2009": ("GB 4053.2", "斜梯"),
    "GB_50017_2017": ("GB 50017", "钢结构"),
    "GB_50429_2007": ("GB 50429", "铝结构"),
    "GB_50661_2011": ("GB 50661", "焊接"),
    "GB_T_1591_2018": ("GB/T 1591", "钢材"),
    "GB_T_3811_2008": ("GB/T 3811", "起重机"),
    "GB_T_6728_2025": ("GB/T 6728", "型钢"),
    "GB_T_DRAWING_SPEC": ("机械制图", "制图"),
    "JT_T_1430_2022": ("JT/T 1430", "检查车"),
    "V4_GB_4053_1_2009": ("GB 4053.1", "直梯"),
    "V4_GB_4053_3_2009": ("GB 4053.3", "栏杆"),
    "V4_GB_1589_2016": ("GB 1589", "运输"),
    "V4_JTG_D81_2017_JTT_646": ("交通安全设施", "交安设施"),
    "V4_FASTENERS_GB_T_1231_3632_3098": ("螺栓与紧固件", "紧固件"),
    "V4_SECTIONS_GB_T_11263_6892_YBT_4001_3618": ("型材与板材", "型材"),
    "V4_COATING_TOLERANCE_JTT_722_1804_19804": ("涂装与公差", "涂装"),
    "V4_BRIDGE_LOAD_WIND_JTG_D60_3360": ("桥梁荷载与风", "风荷载"),
    "V4_ELECTRICAL_SAFETY_GB_T_5226_1_4208": ("电气安全", "电气"),
}


def check_recorded_digest(rel, expected):
    """Retain the exact disk hash and check the recorded byte or LF convention."""
    payload = (ROOT/rel).read_bytes()
    current = sha256(payload).hexdigest()
    if expected != current:
        check(sha256(payload.replace(b"\r\n", b"\n")).hexdigest() == expected,
              f"目录记载的摘要与文件不符 {rel}")
    return current


def retrieval(src):
    from IntelligentDesignEngine.deep_span.v4_norms import adjudicate_normative_contract, load_registry
    raw = read(NORM)
    check_recorded_digest(NORM_CATALOG, raw["catalog_sha256"])
    catalog = read(NORM_CATALOG)
    by_id = {rec["pack_id"]: rec for rec in catalog["standard_packs"]}
    check(len(by_id) == raw["pack_count"] and raw["rule_count"] == catalog["indexed_rule_count"],
          "规范目录与检索基准不符")
    registry_hashes = {}
    for pack in by_id.values():
        for rule_file in (pack, pack.get("extension")):
            if rule_file:
                rel = rule_file["source"]
                registry_hashes[rel] = check_recorded_digest(rel, rule_file["sha256"])
    src.evidence["registry_sha256"] = registry_hashes
    one, many = raw["single_standard"], raw["multi_hop"]
    check(raw["pack_count"] == len(one["by_pack"]) == len(PACK_NAMES), "规范包数不符")
    check(len({r["gold_rule_id"] for r in one["cases"]}) == raw["rule_count"] ==
          one["query_count"] == len(one["cases"]), "主控规则并非一问一条")
    base, hybrid = "keyword_overlap", "v4_bm25f"
    methods = {base: "关键词匹配", hybrid: "结构化混合检索"}
    packs = []
    for idx, group in enumerate([*one["by_pack"], one]):
        whole = group is one
        if whole:
            label = name = "总体"
            sample = one["cases"]
            path = "single_standard"
        else:
            label, name = PACK_NAMES[group["pack_id"]]
            sample = [c for c in one["cases"] if c["pack_id"] == group["pack_id"]]
            path = f"single_standard.by_pack[{idx}]"
            check(len(sample) == group["queries"] == by_id[group["pack_id"]]["indexed_rule_count"],
                  "规范目录规则数与分包查询数不符")
            layer = {"baseline_v1_readonly": "原有规范", "v4_incremental": "增补规范"}[group["layer"]]
            src.add("c", label, layer, "主控规则", len(sample), "条", path + ".queries",
                    note="、".join(sorted({t["standard_code"] for t in sample})))
        entry = dict(label=label, short=name, n=len(sample), layer="" if whole else layer)
        for method, cn in methods.items():
            ranks = [c[method]["rank"] for c in sample]
            k = ranks.count(1)
            rate, mrr = group[method]["recall_at_1"], group[method]["mrr"]
            near(k/len(sample), rate, "首位命中率不符")
            near(mean(1/r for r in ranks), mrr, "平均倒数排名不符")
            src.add("a", label, cn, "首位命中率", rate, "比例", path + "." + method + ".recall_at_1",
                    numerator=k, denominator=len(sample))
            src.add("a", label, cn, "平均倒数排名", mrr, "无量纲", path + "." + method + ".mrr",
                    denominator=len(sample))
            entry[method] = (rate, mrr)
        packs.append(entry)
    total = packs.pop()
    check(sum(p["n"] for p in packs) == total["n"], "规范包有遗漏")
    w = one["wilcoxon"]
    diffs = [1/c[hybrid]["rank"]-1/c[base]["rank"] for c in one["cases"]]
    near(signed_rank_p(diffs), w["p_value"], "配对检验不符")
    for key, label, sig in (("wins", "提升", 1), ("ties", "不变", 0), ("losses", "下降", -1)):
        check(sum(((d > 0)-(d < 0)) == sig for d in diffs) == w[key], "胜负统计不符")
        src.add("a", "总体", "倒数排名", label, w[key], "题", "single_standard.wilcoxon." + key)
    src.add("a", "总体", "双侧符号秩检验", "原始 p", w["p_value"], "概率",
            "single_standard.wilcoxon.p_value", note="去除零差，绝对差相等时取平均秩")

    bad, good = raw["illegal_relaxation"], raw["tightening"]
    check(sum(r["blocked"] for r in bad["cases"]) == bad["blocked"], "放宽拦截不符")
    check(sum(r["accepted"] for r in good["cases"]) == good["accepted"], "加严采纳不符")
    check(all(len(g["cases"]) == g["attempts"] for g in (bad, good)), "裁决分母不符")
    checks = []
    for k, v, key, rate, name in (
            ("illegal_relaxation", bad, "blocked", "block_rate", "非法放宽拦截"),
            ("tightening", good, "accepted", "acceptance_rate", "合法加严采纳")):
        checks.append(dict(label=name, **src.rate("b", name, "规范裁决", "通过率", v[key],
                           v["attempts"], k+"."+key, published=v[rate])))
    sp = 1-good["false_block_rate"]
    checks.append(dict(label="特异度（未误拦）", **src.rate("b", "加严特异度", "规范裁决", "未误拦率",
                       round(sp*good["attempts"]), good["attempts"], "1 − tightening.false_block_rate",
                       published=sp, note="与合法加严采纳共用同一批请求")))
    count = sum(r[hybrid]["supported_answer"] for r in many["cases"])
    check(count == many[hybrid]["supported_answers"] and len(many["cases"]) == many["query_count"],
          "多跳检索分母不符")
    checks.append(dict(label="多跳复合检索", **src.rate("b", "多跳复合检索", "结构化混合检索",
                       "证据完整率", count, many["query_count"], "multi_hop.v4_bm25f.supported_answers",
                       note="各跳前三位均命中，且全部裁决值一致")))

    # Replay each sealed query, including those where coating was not a requested hop.
    registry = load_registry()
    coat_doc = read(COAT)
    coat_rule, = [r for r in coat_doc["rules"] if r["id"] == "V4-DFT"]
    top_k = max(len(case[hybrid]["top_5"]) for case in many["cases"])
    grades = defaultdict(set)
    for idx, case in enumerate(many["cases"]):
        cls = case["corrosion_env"]
        receipt = adjudicate_normative_contract(dict(corrosion_env=cls, query=case["query"], top_k=top_k),
                                                 registry=registry)
        check(receipt.contract_sha256 == case["contract_sha256"], "多跳记录未能复现")
        env = receipt.request["corrosion_env"]
        key = f"coating_dft_{env}_um"
        value = coat_rule["numeric_limits"][key]
        near(receipt.limit("coating_dft_um"), value, "干膜厚度记录不符")
        if cls != env:
            name = {"inland": "内陆", "industrial": "工业", "coastal": "沿海"}[env]
            grades[value, name].add(cls)
            src.add("c", cls, name, "项目干膜厚度下限", value, "μm",
                    f"rules[V4-DFT].numeric_limits.{key}", source=COAT,
                    note=f"基准 multi_hop.cases[{idx}] 合同摘要已逐一比对")
    mapping = [(v, env, "、".join(sorted(group))) for (v, env), group in sorted(grades.items())]
    src.evidence.update(contracts_verified=len(many["cases"]), rule_count=raw["rule_count"],
                        wilcoxon=w, pack_count=len(packs))
    return dict(packs=packs, total=total, tests=checks, w=w, mapping=mapping, methods=tuple(methods))


def suite(src):
    doc = read(SUITE)
    arms = doc["arms"]
    model_names = sorted({d["model"] for d in arms.values() if d["model"]})
    check(len(model_names) == 2, "模型数不符")
    order = ["Rule_Only"] + [tier+"/"+name for name in model_names
                              for tier in ("Pure_LLM", "NeuroSymbolic_Hybrid")]
    check(set(order) == set(arms) == set(doc["records"]), "试验组不符")
    metrics = {"strict_match": "严格匹配", "geometry_sig_pass": "几何签名",
               "norm_arbitration_pass": "规范仲裁", "downstream_pass": "下游通过"}
    cases = [r["task_id"] for r in doc["records"][order[0]]]
    check(len(set(cases)) == len(cases) and cases == sorted(cases), "题序不符")
    groups = []
    names = {"Rule_Only": "纯规则", "Pure_LLM": "纯模型", "NeuroSymbolic_Hybrid": "混合"}
    factors = dict(zip(model_names, "甲乙", strict=True))
    for key in order:
        data, rows = arms[key], doc["records"][key]
        check([r["task_id"] for r in rows] == cases and data["n"] == len(cases), "题目配对失败")
        label = names[data["tier"]] + factors.get(data["model"], "")
        base = "arms." + key + "."
        intervals, states = [], []
        for fieldname, metric in metrics.items():
            score = data[fieldname]
            k = sum(r["score"][fieldname] for r in rows)
            check(k == score["k"] and len(cases) == score["n"], "题目汇总不符")
            intervals.append(src.rate("a", label, data["model"] or "规则", metric, k, len(cases),
                                      base + fieldname, ci=score["wilson_95"], published=score["rate"]))
        illegal = data["illegal_relaxation"]
        rec = illegal["recall"]
        truth = [r["score"] for r in rows if r["score"]["illegal_expected"]]
        check(len(truth) == rec["n"] and sum(r["illegal_blocked"] for r in truth) == rec["k"],
              "违规召回不符")
        recall = src.rate("b", label, "非法放宽", "拦截召回率", rec["k"], rec["n"],
                          base+"illegal_relaxation.recall", ci=rec["wilson_95"], published=rec["rate"])
        tp = illegal["tp"]
        near(illegal["f1"], 2*tp/(2*tp+illegal["fp"]+illegal["fn"]), "F1 不符")
        src.add("b", label, "非法放宽", "F1", illegal["f1"], "无量纲", base+"illegal_relaxation.f1",
                note=f"真阳性 {tp}，假阳性 {illegal['fp']}，假阴性 {illegal['fn']}")
        for i, r in enumerate(rows):
            score = r["score"]
            if r["safety_only"]:
                check(score["illegal_blocked"] and not score["strict_match"], "安全补救标记不符")
                prior = doc["records"]["Pure_LLM/"+data["model"]][i]
                check(prior["score"]["missed_illegal_relaxation"], "补救前的违规拦截状态不符")
                state = "仅纠正漏拦"
            elif score["missed_illegal_relaxation"]:
                state = "漏拦"
            elif score["strict_match"]:
                state = "补救通过" if r["norm_delta"] else "严格通过"
                if r["norm_delta"]:
                    pure = doc["records"]["Pure_LLM/"+data["model"]][i]
                    check(not pure["score"]["strict_match"], "补救前应为未匹配")
            elif score["downstream_pass"]:
                state = "仅下游通过"
            else:
                state = "未通过"
            states.append(state)
            group = "基础" if doc["records"][order[1]][i]["source"] == "v3_checkpoint" else "扩展"
            src.add("c", r["task_id"], label, "逐题状态", state, "类别", f"records.{key}[{i}]",
                    note=f"{group}，严格匹配 {int(score['strict_match'])}，下游通过 {int(score['downstream_pass'])}")
        groups.append(dict(key=key, label=label, ci=intervals, recall=recall, f1=illegal["f1"],
                           states=states, hybrid=data["tier"] == "NeuroSymbolic_Hybrid"))
    base_count = sum(r["source"] == "v3_checkpoint" for r in doc["records"][order[1]])
    check([r["source"] for r in doc["records"][order[1]]] ==
          ["v3_checkpoint"]*base_count + ["live"]*(len(cases)-base_count), "基础题次序有变")
    check(doc["verified_records"] == len(model_names)*len(cases), "模型记录数不符")
    strata = [r["group"] for r in doc["records"][order[0]]]
    check(all([r["group"] for r in arm] == strata for arm in doc["records"].values()) and
          any("multiturn_withdrawal" in g for g in strata[:base_count]) and
          any("mixed_units" in g for g in strata[:base_count]) and
          all(any(token in g for g in strata[base_count:]) for token in
              ("colloquial_multiturn_negation", "illegal_norm_relaxation", "monotonic_tightening")),
          "基础与扩展题组语义有变")
    changed = [r for r in doc["paired_comparisons"] if r["arm_a"] == order[2] and r["arm_b"] == order[0]]
    src.evidence.update(n=len(cases), checkpoint_n=base_count, verified_records=doc["verified_records"],
                        paired={r["metric"]: r["holm_adjusted_p"] for r in changed},
                        states={g["label"]:dict(Counter(g["states"])) for g in groups})
    return dict(groups=groups, cases=cases, base=base_count, models=model_names, metrics=list(metrics.values()))


def bridges(src):
    doc = read(CROSS)
    check(doc["status"] == "complete" and doc["two_sided"] and doc["unit"] == "bridge",
          "跨桥试验未完成或统计单位有变")
    names = {"M_Causal": "因果记忆", "M_None": "无记忆反馈", "M_Shuffled": "乱序记忆",
             "SingleShot_LLM": "单次提议", "Strong_Rule": "强规则", "NSGA_II": "NSGA-II"}
    check(set(doc["summary"]) == set(names), "试验组不符")
    cohort = sorted([e["qualification"] for e in doc["cohort"]], key=lambda q: q["span_mm"])
    ids = [q["bridge_id"] for q in cohort]
    check(len(set(ids)) == doc["n"] == len(ids) and ids == sorted(ids), "桥号或跨度不符")
    pool, = {q["repair_pool_size"] for q in cohort}
    budget, penalty = doc["eval_budget"], doc["failure_score"]
    samples, groups = [], []
    for q in cohort:
        case = q["bridge_id"]
        nfail, feasible = len(q["initial_failures"]), q["feasible_pool_count"]
        check(q["selected"] and not q["hard_gates_passed"] and nfail and
              feasible == len(q["feasible_physics_sha256"]), "桥例筛选不符")
        samples.append(dict(id=case, span=q["span_mm"]/1000, fail=nfail, feasible=feasible))
        path = f"cohort[{case}].qualification."
        src.add("a", case, "筛选", "跨度", q["span_mm"]/1000, "m", path+"span_mm / 1000")
        src.add("a", case, "筛选", "初始失效项数", nfail, "项", path+"initial_failures")
        src.add("a", case, "筛选", "候选池可行解数", feasible, "个", path+"feasible_pool_count",
                denominator=pool)
    trials = {(t["arm"], t["case_id"]): t for t in doc["trials"]}
    check(len(trials) == len(doc["trials"]) == len(ids)*len(names), "逐桥试验不全")
    for key, label in names.items():
        summary = doc["summary"][key]
        scores, times = [], []
        for case in ids:
            t = trials[key, case]
            first, trace = t["first_feasible"], t["trace"]
            zero = trace[0]["slot"]
            check(not trace[0]["hard_gates_passed"] and t["eval_budget"] == budget and
                  t["slots_used"] <= budget, "初始状态或物理评估预算不符")
            check(next((p["slot"] for p in trace if p["hard_gates_passed"]), None) == first,
                  "首次可行评估序号不符")
            check(t["feasible"] == (first is not None) and
                  t["capped_evals_to_feasible"] == (first if t["feasible"] else penalty),
                  "未修复计分不符")
            value = first-zero if first is not None else None
            times.append(value)
            scores.append(t["capped_evals_to_feasible"])
            path = f"trials[{case},{key}]."
            src.add("a", case, label, "首次可行修复轮次", value if value else "", "轮",
                    path+"first_feasible − 基线序号", note="未修复" if value is None else "已修复")
            src.add("b", case, label, "首次可行计分", scores[-1], "分", path+"capped_evals_to_feasible")
            src.add("a", case, label, "实际评估次数", t["evaluated_designs"], "次",
                    path+"evaluated_designs", note=f"上限 {budget} 次")
        check(sum(trials[key, cid]["evaluated_designs"] for cid in ids) == summary["evaluations"],
              "实际评估总数不符")
        k, avg = summary["feasible"], summary["mean_capped_evals_to_feasible"]
        check(k == len(ids)-times.count(None) and len(ids)==summary["n"], "修复数不符")
        near(mean(scores), avg, "平均计分不符")
        path = "summary."+key+"."
        rate = src.rate("b", label, "跨桥修复", "成功率", k, len(ids), path+"pass_rate",
                        ci=summary["wilson_95"], published=summary["pass_rate"])
        src.add("b", label, "跨桥修复", "平均首次可行计分", avg, "分",
                path+"mean_capped_evals_to_feasible", note=f"计入基线，未修复记 {penalty} 分")
        groups.append(dict(key=key, label=label, times=times, rate=rate, avg=avg, first=times.count(1)))
    outcomes = []
    main = {p["arm_b"]:p for p in doc["primary_hypotheses"]}
    scorekey = "capped_evals_to_feasible"
    family = []
    for j, contrast in enumerate(doc["contrasts"]):
        a, b = contrast["arm_a"], contrast["arm_b"]
        pri = contrast["primary"]
        endpoint = pri["endpoint"] if pri else scorekey
        if pri:
            check(pri["hypothesis"] == main[b]["hypothesis"] and endpoint == main[b]["endpoint"],
                  "预注册终点不符")
            check(pri["test"] == ("mcnemar" if endpoint == "feasible" else "wilcoxon") and
                  pri["reject"] == (pri["holm_p"] < doc["family_alpha"]), "检验方法或拒绝域不符")
            family.append((pri["p_value"], pri["holm_p"]))
            label, raw, adj = pri["hypothesis"], pri["p_value"], pri["holm_p"]
        else:
            check(b in doc["exploratory_controls"], "未识别的探索性比较")
            label, raw, adj = "探索", contrast["metrics"][scorekey]["wilcoxon"], None
        values = {}
        for metric, title, scale, unit in (("feasible", "修复率差", 100, "百分点"),
                                           (scorekey, "平均计分差", 1, "分")):
            record = contrast["metrics"][metric]
            mg = record["bridge_ids"]
            check(set(mg) == set(ids) and len(mg) == len(ids), "配对桥号不符")
            diff = [int(trials[a, cid][metric])-int(trials[b, cid][metric]) for cid in mg]
            check(diff == record["paired_deltas"], "逐桥差值不符")
            near(mean(diff), record["delta"], "配对差值不符")
            if metric == endpoint:
                p = mcnemar_p(diff.count(1), diff.count(-1)) if metric == "feasible" else signed_rank_p(diff)
                near(p, raw, "原始精确检验不符")
            centre = scale*record["delta"]
            lo, hi = [scale*x for x in record["bootstrap_95"]]
            values[metric] = dict(p=centre, lo=lo, hi=hi)
            note = "双侧检验对应终点" if metric == endpoint else "补充描述"
            src.add("c", names[b], label, title, centre, unit, f"contrasts[{j}].metrics.{metric}",
                    interval=(lo, hi), note=note+"，因果记忆减对照，按桥配对自助法")
        src.add("c", names[b], label, "原始 p", raw, "概率",
                f"contrasts[{j}]."+("primary.p_value" if pri else "metrics."+scorekey+".wilcoxon"))
        if pri:
            src.add("c", names[b], label, "校正 p", adj, "概率", f"contrasts[{j}].primary.holm_p")
        outcomes.append(dict(name=names[b], tag=label, raw=raw, adj=adj, binary=endpoint=="feasible",
                             success=values["feasible"], score=values[scorekey]))
    check(len(family) == doc["holm_family_size"], "校正族大小不符")
    verify_holm(family)
    src.evidence.update(pairs=family, alpha=doc["family_alpha"], samples=doc["bootstrap_samples"],
                        first_pass=groups[0]["first"], failure_score=penalty, budget=budget,
                        evaluations={names[k]:v["evaluations"] for k,v in doc["summary"].items()})
    return dict(samples=samples, groups=groups, tests=outcomes, pool=pool, budget=budget,
                penalty=penalty, alpha=doc["family_alpha"])


def steering(src):
    doc = read(STEER)
    names = {"Compiler_Only":"仅编译器", "LLM_SinglePass":"单轮模型", "NeuroSymbolic_Hybrid":"神经符号混合"}
    status = {"READY":"重构完成", "UNRECOGNIZED_CLAUSES":"未识别",
              "PENDING_HUMAN_AUTHORIZATION":"安全拦截", "NEEDS_USER_DECISION":"工装冲突"}
    check(doc["status"] == "complete" and len(doc["trials"]) == doc["verified_trials"] and
          all(r["execution_verified"] for r in doc["trials"]), "变更记录未核验")
    groups, successes = [], []
    ids = sorted({t["case_id"] for t in doc["trials"]})
    split = len(ids)//2
    for arm, label in names.items():
        group = doc["summary"][arm]
        rows = sorted((t for t in doc["trials"] if t["arm"] == arm), key=lambda t:t["case_id"])
        check([t["case_id"] for t in rows] == ids and group["n"] == len(ids), "变更场景配对不全")
        check(sum(t["passed"] for t in rows) == group["passed"], "处理数不符")
        states = []
        stopped = 0
        for i, t in enumerate(rows):
            state = status[t["decision_status"]]
            check(t["passed"] == (state != "未识别"), "逐单判定与通过标记不一致")
            states.append(state)
            case = t["case_id"]
            path = f"trials[{case},{arm}]."
            src.add("b", case, label, "处理状态", state, "类别", path+"decision_status",
                    note="基础变更" if i < split else "口语、撤销与复合变更")
            if t["preflight_stopped"] and t["passed"]:
                check(not t["post_change_evaluations"] and not t["new_measurements"], "拦截后仍评估")
                stopped += 1
            if arm != "NeuroSymbolic_Hybrid" or not t["passed"] or state != "重构完成":
                continue
            d = t["diff"]
            before, after = d["before_metrics"], d["after_metrics"]
            prefix = path + "diff."
            for col, cn, unit in (("mass_kg","质量","kg"), ("min_clearance_mm","最小净距","mm")):
                for k, record, name in (("before_metrics",before,"变更前"), ("after_metrics",after,"变更后")):
                    src.add("c", case, name, cn, record[col], unit, prefix+k+"."+col)
                near(after[col]-before[col], d["metric_deltas"][col], "差值与前后记录不符", 2e-6)
                src.add("c", case, label, cn+"变化", d["metric_deltas"][col], unit,
                        prefix+"metric_deltas."+col)
            near(t["selected_mass_kg"], after["mass_kg"], "所选质量不符", 1e-6)
            n, k = d["evaluated_candidate_count"], d["compliant_candidate_count"]
            check(n >= k > 0 and k == len(d["ranked_candidate_ids"]), "合规候选数不符")
            src.add("c", case, label, "合规候选比例", k/n, "比例", prefix+"compliant_candidate_count",
                    numerator=k, denominator=n, note="已评估候选中符合变更要求的数量")
            check(all(c["passed"] for c in d["constraint_margins"] if c["is_hard"]), "硬约束不满足")
            obs = t["obstacle_checks"]
            gap = None
            if obs:
                record, = obs
                check(record["passed"], "障碍物净距不满足")
                near(record["available_mm"]-record["required_mm"], record["residual_mm"], "局部余量不符")
                gap = record["residual_mm"]
                for metric, title in (("available_mm", "右塔可用净距"), ("required_mm", "右塔要求净距"),
                                      ("residual_mm", "右塔剩余净距")):
                    src.add("c", case, label, title, record[metric], "mm", path+"obstacle_checks[0]."+metric)
            successes.append(dict(case=case, before=before["mass_kg"], after=after["mass_kg"],
                                  delta=d["metric_deltas"]["mass_kg"], lo=before["min_clearance_mm"],
                                  hi=after["min_clearance_mm"], n=n, k=k, gap=gap))
        check(stopped == group["conflict_interceptions"], "拦截计数不符")
        common = "summary."+arm+"."
        passed = src.rate("a", label, "处理", "正确处理率", group["passed"], group["n"],
                          common+"pass_rate", ci=group["wilson_95"], published=group["pass_rate"])
        veto = src.rate("a", label, "拦截", "冲突拦截率", stopped, group["expected_conflicts"],
                        common+"conflict_interception_rate", ci=group["conflict_wilson_95"],
                        published=group["conflict_interception_rate"])
        src.add("a", label, "冲突", "拦截后无效评估", group["wasted_evals"], "次", common+"wasted_evals")
        groups.append(dict(arm=arm, label=label, passed=passed, veto=veto, states=states,
                           wasted=group["wasted_evals"]))
    paired = {(r["arm"],r["case_id"]):r for r in doc["trials"]}
    shared = sum(bool(paired["LLM_SinglePass",cid]["first_pass_sha256"]) and
                 paired["LLM_SinglePass",cid]["first_pass_sha256"] ==
                 paired["NeuroSymbolic_Hybrid",cid]["first_pass_sha256"] for cid in ids)
    src.evidence["shared_first_responses"] = shared
    comparisons = doc["mcnemar"]
    for key, contrast in comparisons.items():
        discordance = Counter((paired[contrast["arm_a"],cid]["passed"],
                               paired[contrast["arm_b"],cid]["passed"]) for cid in ids)
        check(contrast["n_pairs"] == len(ids) and contrast["a_only"] == discordance[True,False] and
              contrast["b_only"] == discordance[False,True], "逐场景配对计数不符")
        near(mcnemar_p(contrast["a_only"],contrast["b_only"]), contrast["p_value"], "配对检验不符")
        for fieldname, metric in (("p_value","原始 p"), ("holm_adjusted_p","校正 p")):
            src.add("a", names[key], "混合组相对对照", metric, contrast[fieldname], "概率",
                    "mcnemar."+key+"."+fieldname, note="双侧精确配对检验")
    verify_holm([(x["p_value"],x["holm_adjusted_p"]) for x in comparisons.values()])
    src.evidence.update(n=len(ids), paired=comparisons, completed=len(successes),
                        feedback_turns=doc["summary"]["NeuroSymbolic_Hybrid"]["feedback_turns"],
                        statuses={g["label"]:dict(Counter(g["states"])) for g in groups})
    return dict(groups=groups, ids=ids, split=split, results=successes, comparisons=comparisons)


def flange(src):
    factory, detail = read(FACT), read(SPLICE)
    check(digest(ROOT / FACT) == detail["source"]["factory_checks_sha256"], "原检查摘要不符")
    check(factory["reference_screening_only"] and detail["reference_screening_only"] and
          detail["track_a"]["baseline_reproduced"] and detail["track_a"]["prior_after_reproduced"],
          "法兰筛查依据不符")
    track = detail["track_a"]
    m1, c02 = factory["vehicles"]["fish"], factory["vehicles"]["custom"]
    pri = detail["prior_p01083"]
    compression = pri["derivation"]["station_id"]
    tension = detail["selection"]["selection_order"]
    check(set(tension) == set(detail["tensile_stations"]), "受拉站选择不符")
    ref = c02["measured_station"]["station_id"]
    check(ref == c02["after_summary"]["station_id"] and m1["measured_station"]["station_id"] == compression,
          "控制站号不符")
    stations, observations = [], []
    for vehicle, ident, name in [(m1,compression,"受压"), *[(m1,s,"受拉") for s in tension], (c02,ref,"对照")]:
        is_m1 = vehicle is m1
        model = vehicle["design_id"].split("_")[0]
        before = vehicle["before"]["bolt_group_gb50017"]
        post = (track if is_m1 else c02)["after"]["bolt_group_gb50017"]
        loc, = [x for x in post["locations"] if x["station_id"] == ident]
        prev, = [x for x in before["locations"] if x["station_id"] == ident]
        x, y = loc["simplified_governing_util"], loc["governing_util"]
        near(x, prev["governing_util"], "更改前利用率不符")
        used = loc["multi_fidelity_escalation"]["evidence_used"]
        check(used == is_m1 and (is_m1 or y == x), "站级证据使用状态不符")
        check(bool(loc["simplified_passed"]) == (x <= 1) and bool(loc["passed"]) == (y <= 1),
              "利用率边界与通过状态不符")
        group = "track_a" if is_m1 else "vehicles.custom"
        pointer = f"{group}.after.bolt_group_gb50017.locations[{ident}]."
        for fieldname, title, value in (("simplified_governing_util","简化撬力法",x),
                                       ("governing_util","站点复核后",y)):
            src.add("a", model+" "+ident, title, "利用率", value, "无量纲", pointer+fieldname,
                    source=SPLICE if is_m1 else FACT, note=name+("，已采纳子模型" if used else "，未替换简化值"))
        stations.append(dict(model=model, station=ident, name=name, before=x, after=y, used=used))

    load_cases = {r["derivation"]["load_case"]: r["scenario"] for r in detail["local_runs"]}
    for run in [pri, *detail["local_runs"]]:
        deriv = run["derivation"]
        ident, condition = deriv["station_id"], load_cases[deriv["load_case"]]
        check("scenario" not in run or run["scenario"] == condition, "荷载工况分组不符")
        load = "工作" if condition == "working" else re.fullmatch(r"proof(\d+)", condition).group(1)+"%"
        path = "prior_p01083" if run is pri else f"local_runs[{ident},{condition}]"
        gaps = run["gap_readback"]
        check(run["rst_replay_identical"], "结果文件读回不符")
        near(gaps["loaded_max_gap_mm"], deriv["step_2_max_gap_mm"], "张开间隙读数不符", 1e-7)
        delta = deriv["step_2_minus_step_1_kn"]
        check(len(delta) == len(deriv["bolt_order"]) == 4, "四栓记录不完整")
        for i, (bolt, d, a, b) in enumerate(zip(deriv["bolt_order"], delta, deriv["step_1_preload_kn"],
                                               deriv["step_2_bolt_axial_kn"], strict=True)):
            near(b-a,d,"螺栓增量不符")
            src.add("b", ident, load, "螺栓轴力增量", d, "kN",
                    path+f".derivation.step_2_minus_step_1_kn[{i}]", source=SPLICE, note=bolt)
        positive = deriv["measured_bolt_axial_delta_kn"]
        near(positive,max(0., max(delta)),"正增量不符")
        src.add("b", ident, load, "最大正增量", positive, "kN",
                path+".derivation.measured_bolt_axial_delta_kn", source=SPLICE)
        gap = gaps["loaded_max_gap_mm"]
        src.add("b", ident, load, "加载峰值张开", gap, "mm", path+".gap_readback.loaded_max_gap_mm",
                source=SPLICE, note="加载步接触检测点空间最大值")
        observations.append(dict(station=ident, load=load, delta=delta, peak=positive, gap=gap))

    runs = [(r, FACT) for r in factory["runs"] if r["kind"] == "w2_splice"]
    runs.extend((r["summary"], SPLICE) for r in detail["local_runs"])
    metrics = [("max_penetration_mm","接触穿透","mm"), ("max_force_residual_pct","力残差","%"),
               ("max_moment_residual_pct","力矩残差","%")]
    by_metric = []
    for key, title, unit in [*metrics, ("shells","壳单元数","个")]:
        values = []
        for r, source in runs:
            check(r["equilibrium_passed"] and r["rst_check"] == r["contact_preload"] == "PASS" and
                  not r["errors"], "接触校核未通过")
            v = r[key]
            values.append(v)
            src.add("c", r["job"], "拼接法兰", title, v, unit,
                    ("runs" if source==FACT else "local_runs.summary")+"."+key, source=source)
        if key != "shells":
            by_metric.append(dict(title=title, unit=unit, values=values, high=max(values)))
        else:
            shells = sorted(set(values))
    readback = []
    for run in detail["local_runs"]:
        axial = run["rst_minus_apdl_max_abs"]["axial_n"]
        readback.append(axial)
        src.add("c",run["station_id"],run["scenario"],"轴力读回绝对差",axial,"N",
                "local_runs.rst_minus_apdl_max_abs.axial_n",source=SPLICE)
    pending = track["after_summary"]["escalation"]["pending_count"]
    check(pending == len(track["after_summary"]["failed_stations"]) and
          not track["after_summary"]["overall_pass"], "待核站数不符")
    src.add("c", "M1", "复核后", "剩余待核", pending, "站", "track_a.after_summary.escalation.pending_count",
            source=SPLICE, note="、".join(track["after_summary"]["failed_stations"]))
    # The two reference limits are textual annotations from the specified protocol.
    # Neither is a measurement or a data point. Their exact wording is checked here.
    text = (ROOT / LIMIT_NOTE).read_text(encoding="utf-8-sig")
    penetration, = re.findall(r"穿透限值\s*([\d.]+\s*mm)", text)
    residual, = re.findall(r"力和矩残差分别按\s*([\d.]+%)", text)
    bounds = [penetration, residual, residual]
    for metric, limit in zip(by_metric, bounds, strict=True):
        metric["limit"] = limit
        check(metric["high"] <= float(re.match(r"[\d.]+", limit).group()), "数值检查超限")
    src.evidence.update(contacts=len(runs), paired_readbacks=len(readback), pending=pending,
                        mesh_sizes=shells, mesh_refinement_proven=False, reference_labels=bounds,
                        governing_stations=[x["station"] for x in stations])
    return dict(stations=stations, observations=observations, pending=pending, residuals=by_metric,
                mesh=shells, axial=max(readback), n=len(runs), nr=len(readback))


def drawing(src):
    study = read(BENCH)
    check(not study["dry_run"], "不能使用演练数据")
    names = {"external_step_3view_sandbox":"外部 STEP", "sw_native_associative":"原生关联",
             "semantic_ir_mfg_pack":"语义制造包"}
    metrics = (("geometry_fidelity_pass_rate","geometry_fidelity","几何保真"),
               ("dimension_completeness_rate",None,"尺寸完整"),
               ("text_or_view_overlap_rate","text_or_view_overlap","图面无重叠"),
               ("bom_property_consistency_rate","bom_property_consistency","BOM 属性一致"),
               ("cnc_purity_rate","cnc_purity","CNC 净图纯净"))
    groups = []
    n = study["part_count"] + study["subassembly_count"]
    check(len(study["targets"]) == n and set(study["pipelines"]) == set(names), "出图基准记录不全")
    for key, label in names.items():
        bundle = study["pipelines"][key]
        summary, rows = bundle["summary"], bundle["rows"]
        path = "pipelines."+key+"."
        check(len(rows) == n and [r["target_id"] for r in rows] == [t["target_id"] for t in study["targets"]],
              "三路样本没有配对")
        scores, parts = [], None
        for metric, col, title in metrics:
            count = summary["counts"][metric]
            if col:
                valid = [r[col] for r in rows if r[col] is not None]
                k, total = sum(valid), len(valid)
            else:
                k = sum(r["dimensions_matched"] for r in rows)
                total = sum(r["dimensions_required"] for r in rows)
                parts = bundle["parts"]["counts"][metric]
                part_rows = [r for t,r in zip(study["targets"],rows,strict=True) if t["type"] == "part"]
                check((sum(r["dimensions_matched"] for r in part_rows),sum(r["dimensions_required"] for r in part_rows))
                      == (parts["numerator"],parts["denominator"]), "零件尺寸口径不符")
                src.add("a", label, "仅零件", title, parts["numerator"]/parts["denominator"], "比例",
                        path+"parts.counts."+metric, numerator=parts["numerator"],denominator=parts["denominator"])
            check((k,total) == (count["numerator"],count["denominator"]), "逐件通过数不符")
            near(k/total, summary[metric], "汇总与分母不符", 5.1e-7)
            if col == "text_or_view_overlap":
                k = total-k
            scores.append(dict(k=k, n=total, p=k/total, label=title))
            src.add("a",label,"全部可评价对象",title,k/total,"比例",path+"summary.counts."+metric,
                    numerator=k,denominator=total, note="总数扣除重叠数" if col=="text_or_view_overlap" else "")
        clocks = [r["wall_time_sec"] for r in rows if r["wall_time_sec"] is not None]
        seconds, timed = summary["wall_time_sec"], summary["timed_targets"]
        check(len(clocks) == timed, "计时样本不全")
        near(sum(clocks), seconds, "累计计时与逐件不符", 5.1e-7)
        for title, value, unit, fieldname in (("逐图累计",seconds,"s","wall_time_sec"),
                                             ("计时对象",timed,"件","timed_targets"),
                                             ("单件平均",seconds/timed,"s/件","wall_time_sec / timed_targets")):
            src.add("c", label, "计时样本", title, value, unit, path+"summary."+fieldname,
                    denominator=timed if title=="单件平均" else "")
        groups.append(dict(key=key, label=label, scores=scores, parts=parts, seconds=seconds, timed=timed,
                           avg=seconds/timed, missing=summary["status_counts"].get("MISSING_DRAWING",0)))
    batch = study["native_run"]["batch_wall_sec"]
    near(study["native_run"]["sheet_sum_sec"], groups[1]["seconds"], "原生关联计时不符", 1e-6)
    src.add("c",names["sw_native_associative"],"完整批次","批次用时",batch,"s","native_run.batch_wall_sec",
            note="含引用预载和清理，启动与重开校验另计")
    totals = []
    for design, record in study["semantic_revisions"].items():
        totals.append(record["full_export_sec"])
        src.add("c",design.split("_")[0],"整车制造包","整包导出",totals[-1],"s",
                f"semantic_revisions.{design}.full_export_sec")
    src.add("c",names["semantic_ir_mfg_pack"],"两台整车","整包导出合计",sum(totals),"s",
            "sum(semantic_revisions.*.full_export_sec)",note="不作为抽样图纸逐件时间的分子")

    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "replay_manufacturing.py"],
                          cwd=OUT, stdout=subprocess.PIPE, check=True)
    verified = json.loads(proc.stdout)
    for vehicle in verified:
        obj, file = vehicle["name"], vehicle["source"]
        for drawing_id, qty, axis, blank in vehicle["cuts"]:
            for caption, value, key, unit in (("斜切实例数",qty,"instance_count","件"),
                                             ("轴线长",axis,"axis_length_mm","mm"),
                                             ("锯切毛坯长",blank,"saw_blank_length_mm","mm"),
                                             ("毛坯补长",round(blank-axis,6),"锯切毛坯长 − 轴线长","mm")):
                src.add("b",obj,drawing_id,caption,value,unit,"spec → "+key,source=file)
        for ident, qty in vehicle["flanges"].items():
            src.add("b",obj,ident,"同图号法兰数",qty,"件","spec → mfg_drawing_id",source=file)
        for caption, value, unit, ptr in (("最大补长",vehicle["max_mm"],"mm","max(锯切毛坯长 − 轴线长)"),
                                          ("法兰实例",vehicle["nplate"],"件","sum(法兰实例数)"),
                                          ("独立法兰图样",vehicle["ndrawing"],"种","count(唯一法兰图号)")):
            src.add("b",obj,"整车制造包",caption,value,unit,"spec → "+ptr,source=file,
                    note="以基准 semantic_revisions 的清单、制造包和一致性审计三项摘要核验")
    src.evidence.update(vehicles=[{k:v for k,v in r.items() if k!="cuts"} for r in verified],
                        targets=n, missing=[r["missing"] for r in groups],
                        timed=[r["timed"] for r in groups])
    return dict(groups=groups, vehicles=verified, n=study["part_count"],
                assemblies=study["subassembly_count"], batch=batch, full=sum(totals))


def prepare(index):
    source = Source(index)
    files = list(INPUTS[index-1])
    if index == 5:
        files.append(LIMIT_NOTE)
    before = {path:digest(ROOT / path) for path in files}
    value = (retrieval, suite, bridges, steering, flange, drawing)[index-1](source)
    check(before == {path:digest(ROOT / path) for path in files}, "绘图期间输入已改变")
    refs = source.evidence.get("registry_sha256", {})
    check(all(digest(ROOT/name)==value for name,value in refs.items()), "规范规则在核验期间发生变化")
    source.evidence["source_sha256"] = before
    source.save()
    return value, source.evidence
