"""Run the paired V5 negotiation study. Online dispatch requires --live-llm."""
from __future__ import annotations

import csv
from io import StringIO
import json
import os
from pathlib import Path
import statistics

if __name__ == "__main__":
    for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(variable, "1")

from IntelligentDesignEngine.deep_span.l4_benchmark.llm_budget_guard import (
    BudgetExhaustedError, BudgetGuard, DEFAULT_MODEL, canonical, common_parser,
    digest, implementation_digest_lf, write_report,
)
from IntelligentDesignEngine.deep_span.v5_unified import negotiation as engine

NAME = "v5_negotiation"
MAX_CALLS = 48
ARMS = engine.ARMS


def _frontier_csv(trials):
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["case_id", "arm", "candidate_id", "selected", *engine.OBJECTIVES,
                     "physics_sha256", "analysis_input_sha256", "engineering_release"])
    for trial in trials:
        chosen = trial["selected"] or {}
        for point in trial["candidates"]:
            if point["candidate_id"] in trial["pareto_frontier"]:
                writer.writerow([trial["case_id"], trial["arm"], point["candidate_id"],
                                 int(point["candidate_id"] == chosen.get("candidate_id")),
                                 *(point["objectives"][k] for k in engine.OBJECTIVES),
                                 point["physics_sha256"], point["analysis_input_sha256"], "false"])
    return output.getvalue()


def _markdown(report):
    budget = report["budget"]
    mode = "离线模拟语言提案" if budget["mock_llm"] else "在线语言提案"
    lines = ["# V5 桥梁检查车多目标协商", "",
             f"运行模式为{mode}，状态为 {report['status']}。模型标识为 {budget['model']}，"
             f"计入预算 {budget['calls_used']} 次，HTTP 尝试 {budget['http_attempts']} 次。"
             f"共完成 {budget['completed_trials']} 组比较，实算 {budget['physical_measurements']} 次，"
             f"对应 {report['distinct_physical_designs']} 个不同结构和 "
             f"{report['distinct_physics_inputs']} 组不同的结构与载荷组合。",
             "", "三组方法共用一个 36 m 三轨深梁算例及相同候选集。常规作业和停机风压为 280、800 Pa，"
             "沿海场景为 350、1000 Pa。按实际下料、运输、焊缝和维护估算费用与工时。"
             "质量、费用、工时及扰动风险越小越好，屈曲系数越大越好。费用不代表供应报价。",
             "", "先裁决 18 个规范包，再检查全状态有符号几何刚度、支反力、振动、制造及净空。"
             "风险取各物理利用率最大值。每个场景按可行集逐轴归一化，超体积参考点五维均为 1.1。"
             "后悔值按同一场景的参考权重，计算推荐方案与可行最优方案的加权差值。三组共享前沿，超体积只评价候选池。",
             "", "规则组按关键词加权，固定 NSGA-II 组在离散候选池内按非支配等级和拥挤距离保留个体，"
             "协商组可按名称选取菜单项，也可自主编写图编辑程序。编译和物理实测后的候选向三组共享，"
             "仅满足全部门槛的方案可进入复选前沿。"
             + ("离线模拟使用与评分相同的参考偏好，后悔值不能用来推断真实模型优势。" if budget["mock_llm"] else ""),
             "", "## 三组方法", "",
             "|方法|推荐|安全否决|需业主决策|无效提案|平均后悔值|",
             "|---|---:|---:|---:|---:|---:|"]
    for arm, stat in report["summary"].items():
        mean = "—" if stat["mean_regret"] is None else f"{stat['mean_regret']:.5f}"
        lines.append(f"|{arm}|{stat['passed']}|{stat['vetoed']}|{stat['needs_decision']}|"
                     f"{stat['invalid']}|{mean}|")
    lines.extend(["", "## 分场景结果", "",
                  "|场景|方法|状态|质量 / kg|费用 / 元|工时 / h|风险|屈曲系数|后悔值|",
                  "|---|---|---|---:|---:|---:|---:|---:|---:|"])
    for t in report["trials"]:
        line = f"|{t['case_id']}|{t['arm']}|{t['status']}|"
        if t["selected"]:
            v = t["selected"]["objectives"]
            line += (f"{v['mass_kg']:.1f}|{v['cost_rmb']:.0f}|{v['fab_hours']:.1f}|"
                     f"{v['disturbance_risk']:.4f}|{v['buckling_lambda']:.3f}|{t['scalarized_regret']:.5f}|")
        else:
            line += "—|—|—|—|—|—|"
        lines.append(line)
    lines.extend(["", "## 协商说明", ""])
    for t in report["trials"]:
        if t["arm"] != engine.NEGOTIATOR:
            continue
        card = t["tradeoff_card"]
        lines.extend([f"### {t['case_id']}　{card['title']}", ""])
        for message in t["messages"]:
            lines.extend(["> " + message, ""])
        for rejection in t["proposal_rejections"]:
            lines.extend([f"提案未通过，原因代码为 `{rejection['reason']}`。", ""])
        for turn in t["preference_turns"]:
            if "custom_edit_program" in turn:
                lines.extend([f"菜单外自主图编辑编号为 `{turn['candidate_id']}`。", ""])
        if t["selected"]:
            lines.extend([f"共评估 {len(t['candidates'])} 项，其中 {len(t['pareto_frontier'])} 项位于可行前沿。"
                          f"归一化超体积为 {t['hypervolume']:.5f}。"
                          f"每项计算覆盖 {t['selected']['physical_states']} 个载荷与支座沉降组合。", ""])
            turns = t["preference_turns"]
            for i, turn in enumerate(turns, 1):
                weights = turn["weights"]
                parts = "、".join(f"{label} {weights[key]:.1%}" for label, key in
                                 zip(("质量", "费用", "工时", "风险", "屈曲"), engine.OBJECTIVES))
                lines.extend([f"第 {i} 轮初选 {turn['candidate_id']}，权重为{parts}。", ""])
            ops = t["selected"]["edit_program"]["ops"]
            if ops:
                changes = "、".join(f"{op['field']}={op['value']}" for op in ops)
                lines.extend([f"采用的编辑为 {changes}。", ""])
        lines.extend([card["explanation_zh"], ""])
        for index, item in enumerate(card["options"], 1):
            lines.append(f"{index}. {item['explanation_zh']}")
        lines.append("")
    lines.extend(["## 证据边界", "",
                  f"编辑器来源为 `{report['grammar_source']}`。计数按不同图和规范合同去重，同一份实算可供多组比较。"
                  "physics_sha256 对应结构，analysis_input_sha256 还计入力、力矩、边界和支座沉降。"
                  "候选池外的方案未经穷举。三维净距取给定车位下制造件包围盒及受载运动包络的保守下界，"
                  "尚未覆盖沿桥行驶全程。",
                  "", "18 个规范包用于裁决约束。交接包的 design_screen 逐项列出有依据的设计值和待核项。"
                  "桥址基准风速、出厂试验等缺项保持未核验，场景通过仅代表研究筛查通过。",
                  "", "仅供研究。交接包记录 APDL 输入与装配中间表示的摘要。尚未执行原生有限元复算或装配回读。"
                  "所有结果均保持 engineering_release=false。", "",
                  f"账本末条 SHA-256 为 `{budget['ledger_sha256']}`。"])
    return "\n".join(lines)


def _statistics(trials):
    stats = {}
    for arm in ARMS:
        group = [t for t in trials if t["arm"] == arm]
        losses = [t["scalarized_regret"] for t in group if t["scalarized_regret"] is not None]
        stats[arm] = dict(n=len(group), passed=sum(t["status"] == engine.STATUS_PASS for t in group),
                          vetoed=sum(t["status"] == engine.STATUS_ILLEGAL for t in group),
                          needs_decision=sum(t["status"] == engine.STATUS_NEEDS_USER_DECISION for t in group),
                          invalid=sum(t["status"] == "INVALID_PROPOSAL" for t in group),
                          mean_regret=statistics.fmean(losses) if losses else None)
    return stats


def run(output_dir, *, max_api_calls=MAX_CALLS, mock_llm=True, model=DEFAULT_MODEL):
    cases = engine.scenarios()
    probes = engine.obstacle_probes(cases)
    # The normative registry and stock prices live outside the Python packages.
    contracts = {case.case_id: engine._limits(case, engine.extract_preferences(case.messages))[0]["contract_sha256"]
                 for case in cases}
    materials = digest(engine._to_plain(cases[0].base_graph.registry()))
    protocol = dict(contract=engine.CONTRACT, cases=engine._to_plain(cases), arms=ARMS,
                    implementation_sha256=implementation_digest_lf(), grammar_source=engine.GRAMMAR_SOURCE,
                    contracts=contracts, materials_sha256=materials,
                    system=engine.SYSTEM, obstacle_probes=engine._to_plain(probes),
                    dependencies=implementation_digest_lf(("m4_cad_sw", "mfg", "p2", "unified")))
    with BudgetGuard(Path(output_dir), max_api_calls=max_api_calls, model=model, mock_llm=mock_llm,
                     study=NAME, protocol=protocol) as guard:
        pending = None
        try:
            for case in cases:
                engine.negotiate_scenario(guard, case, probes=probes)
        except BudgetExhaustedError:
            pending = case.case_id
        trials = json.loads(canonical(list(guard.trials.values())))
        if any(t["normative_review"]["contract_sha256"] != contracts[t["case_id"]] for t in trials):
            raise ValueError("changed governing contract")
        candidates = [c for trial in trials if (c := engine.native_handoff(trial, guard.measurements))]
        # Measurements are written in key order in the journal. Serialize the same
        # bytes on first completion, partial resumption and a full replay.
        candidates = json.loads(canonical(candidates))
        if not pending and len(trials) != len(ARMS) * len(cases):
            raise ValueError("incomplete paired experiment")
        budget = guard.summary()
        handoff = dict(schema="V5-NATIVE-HANDOFF-1", contract=engine.CONTRACT, stage=3,
                       candidates=candidates, ledger_sha256=budget["ledger_sha256"], engineering_release=False)
        report = dict(schema="V5-NEGOTIATION-1", contract=engine.CONTRACT,
                      status="budget_exhausted" if pending else "complete", pending=pending,
                      mode="mock" if mock_llm else "live", grammar_source=engine.GRAMMAR_SOURCE,
                      implementation_sha256=protocol["implementation_sha256"], arms=list(ARMS), budget=budget,
                      materials_sha256=materials,
                      distinct_physical_designs=len({m["physics_sha256"] for m in guard.measurements.values()}),
                      distinct_physics_inputs=len({m["analysis_input_sha256"] for m in guard.measurements.values()}),
                      objectives={k: "maximize" if k == "buckling_lambda" else "minimize"
                                  for k in engine.OBJECTIVES},
                      comparison=dict(shared_candidate_pool=True, common_gates=True, mock_preferences=mock_llm,
                                      open_graph_grammar=True,
                                      normalization="per_case_feasible_min_max", hv_reference=[1.1] * 5),
                      trials=trials, summary=_statistics(trials), native_handoff_count=len(candidates),
                      handoff_sha256=digest(handoff), engineering_release=False)
        write_report(guard.directory / "v5_native_handoff_candidates.json", handoff)
        write_report(guard.directory / "v5_pareto_frontier.csv", _frontier_csv(trials))
        write_report(guard.directory / "v5_negotiation_report.md", _markdown(report))
        write_report(guard.directory / "v5_negotiation_results.json", report)
        return report


def main(argv=None):
    report = run(**vars(common_parser(__doc__, MAX_CALLS).parse_args(argv)))
    budget = report["budget"]
    print(f"{report['status']} trials={budget['completed_trials']} calls={budget['calls_used']} "
          f"http_attempts={budget['http_attempts']} measurements={budget['physical_measurements']} "
          f"handoffs={report['native_handoff_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
