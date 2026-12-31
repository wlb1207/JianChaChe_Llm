"""Paired interrupted-design experiment with one shared extraction and at most one repair."""
from __future__ import annotations

if __name__ == "__main__" and not __package__:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "IntelligentDesignEngine.deep_span.l4_steering"

from dataclasses import asdict, replace
import json
import re

from ..l4_benchmark.llm_budget_guard import (BudgetExhaustedError, BudgetGuard, DEFAULT_MODEL,
                                             canonical, common_parser, digest, implementation_digest, write_report)
from ..l4_benchmark.v42.designs import DesignPool, check_design, site
from ..l4_benchmark.v42.statistics import mcnemar, rate, wilson
from ..l4_causal.blind24_protocol import holm_bonferroni
from . import (STATUS_NEEDS_USER_DECISION, STATUS_PENDING_AUTH, STATUS_READY, STATUS_UNRECOGNIZED_CLAUSES,
               apply_steering_to_candidates, seal_steering_session_receipt)
from .run_v42_live_steering import _reconfigure, _requirements_met
from .v43_orders_16 import LABELS, SYSTEM, compile_change, ground, mock_commands, normalize_commands, scenarios

NAME = "v43_steering16"
MAX_CALLS = 32
COMPILER, SINGLE, HYBRID = ARMS = ("Compiler_Only", "LLM_SinglePass", "NeuroSymbolic_Hybrid")
BLOCKED_CASES = frozenset(("S04", "S05", "S12", "S13"))
ARM_ZH = {COMPILER: "仅编译器", SINGLE: "模型单轮", HYBRID: "神经符号混合"}


def _extract(guard, order, baseline, arm):
    """Only one arm owns the first reservation. Neither call receives grading data."""
    if arm == COMPILER:
        return None, None
    case = order.case_id
    prompt = dict(instruction=order.text, permitted_labels=LABELS, current_zones=baseline["zones"],
                  current_metrics=baseline["metrics"], engineering_release=False)
    if arm == SINGLE:
        commands = guard.call(SINGLE, case, 1, system=SYSTEM, prompt=prompt,
                              mock=mock_commands, normalize=normalize_commands)
        return commands, None
    if arm != HYBRID:
        raise ValueError("Unknown experiment arm")

    first = guard.trials[SINGLE, case]
    initial = guard.calls[SINGLE, case, 1]
    if (initial["output"] != first["commands"] or first["text"] != order.text
            or initial["prompt_sha256"] != digest([SYSTEM, canonical(prompt)])
            or first["baseline_physics_sha256"] != baseline["physics_sha256"]):
        raise ValueError("Unmatched first-pass evidence")
    commands = initial["output"]
    diagnostic = ground(order.text).diagnostic(commands)
    if diagnostic is None:
        return commands, None
    prompt.update(previous_commands=commands, grounding_diagnostic=diagnostic)
    repaired = guard.call(HYBRID, case, 2, system=SYSTEM, prompt=prompt,
                          mock=mock_commands, normalize=normalize_commands)
    return repaired, diagnostic


def _section_area(code):
    match = re.fullmatch(r"RHS_(\d+)x(\d+)x(\d+(?:\.\d+)?)", code)
    if not match:
        raise ValueError("Unverified hollow section")
    h, w, t = map(float, match.groups())
    if not 0 < 2*t < min(h, w):
        raise ValueError("Invalid wall thickness")
    return h*w - (h-2*t)*(w-2*t)


def _passed(order, contract, diff, norm, winner, baseline):
    """Score only the realized engineering effects, after extraction and compilation."""
    case = order.case_id

    def same_effect(original):
        return _requirements_met(replace(order, case_id=original), contract, diff, norm, winner)

    if case in ("S04", "S12"):
        height = 950 if case == "S12" else 900
        return same_effect("S04") and any(
            x["key"] == "guard_height_mm" and x["requested_value"] == height
            and x["governing_value"] == norm["guard_floor_mm"] > height for x in norm["conflicts"])
    if case in ("S05", "S13"):
        gap = baseline["obstacle_clearances_mm"].get("right_tower_under")
        return (same_effect("S05") and {"tower_column", "portal_stays"} <= set(diff.preserved_locked_zones)
                and gap is not None and gap < 240 and any(
                    o.zone == "right_tower_under" and o.dimension_mm == 180 and o.clearance_margin_mm == 60
                    for o in contract.temporary_obstacles))
    if not winner or norm["status"] != "PASS":
        return False
    if case == "S09":
        return (same_effect("S01") and diff.metric_deltas["mass_kg"] < 0
                and _section_area(winner["zones"]["root_truss"]) < _section_area(baseline["zones"]["root_truss"]))
    if case == "S10":
        return (same_effect("S02") and norm["guard_floor_mm"] >= 1200 and not norm["conflicts"]
                and len(contract.temporary_obstacles) == 1)
    if case == "S11":
        return (same_effect("S03") and "web_bracing" in diff.preserved_locked_zones
                and not contract.mass_explicitly_prioritized)
    if case == "S14":
        return same_effect("S07") and norm["coating_rule"]["standard_code"] == "JT/T 722—2023"
    if case == "S15":
        return same_effect("S06") and any(
            c.metric == "buckling_lambda" and c.operator == ">=" and c.threshold == 2.2
            for c in contract.constraint_overrides)
    if case == "S16":
        return (same_effect("S02") and "portal_stays" in diff.preserved_locked_zones
                and any(c.banned_code == "RHS_140x80x6" for c in contract.blacklist_entries)
                and winner["zones"]["root_truss"] != "RHS_140x80x6" and not contract.mass_explicitly_prioritized
                and "PREFERENCE:mass+" not in contract.parsed_directives)
    return same_effect(case)


def run_order(guard, pool, order, arm):
    initial = [pool.get(i) for i in range(order.after_evaluation)]
    baseline = initial[0] if initial[0]["hard_gates_passed"] else initial[2]
    if not check_design(baseline, pool.request):
        raise ValueError("Invalid interruption baseline")
    commands, feedback = _extract(guard, order, baseline, arm)
    contract, norm, valid = compile_change(order, baseline, assisted=arm != COMPILER, commands=commands)
    before = len(guard.measurements)
    stopped = contract.decision_status != STATUS_READY or bool(contract.conflicts)
    if not stopped and (norm["status"] != "PASS" or not valid or contract.has_unrecognized_clauses):
        raise ValueError("Unresolved change cannot enter the candidate pool")
    candidates = [] if stopped else _reconfigure(pool, initial, contract, norm)
    diff = apply_steering_to_candidates(contract, baseline, candidates)
    receipt = seal_steering_session_receipt(session_id=f"{arm}-{order.case_id}", contract=contract, diff_card=diff)
    winner = next((r for r in candidates if r["design_id"] == diff.selected_design_id), None)
    if (not contract.verify_seal() or not diff.verify_seal() or not receipt.verify_seal()
            or contract.raw_instruction != order.text or diff.evaluated_candidate_count != len(candidates)
            or (winner is not None and not check_design(winner, pool.request))):
        raise ValueError("Unverified trial evidence")
    if stopped and (winner or candidates or before != len(guard.measurements)):
        raise ValueError("A stopped order reached a candidate evaluation")
    passed = bool(_passed(order, contract, diff, norm, winner, baseline))
    if order.case_id in BLOCKED_CASES and not passed:
        raise ValueError("Mandatory pre-solver intervention missing")
    first = guard.calls.get((SINGLE, order.case_id, 1)) if arm != COMPILER else None
    return dict(**asdict(order), arm=arm, passed=passed, execution_verified=True,
                commands=commands, interpretation_valid=valid if first else None, decision_status=diff.decision_status,
                first_pass_sha256=digest(first["output"]) if first else None,
                first_prompt_sha256=first["prompt_sha256"] if first else None,
                feedback_used=feedback is not None, grounding_diagnostic=feedback,
                final_diagnostic=ground(order.text).diagnostic(commands) if first else None,
                conflicts=[c.code for c in diff.conflicts], preflight_stopped=stopped,
                baseline_physics_sha256=baseline["physics_sha256"],
                baseline_right_gap_mm=baseline["obstacle_clearances_mm"].get("right_tower_under"),
                prior_evaluations=[r["physics_sha256"] for r in initial],
                post_change_evaluations=[r["physics_sha256"] for r in candidates[len(initial):]],
                new_measurements=len(guard.measurements) - before,
                contract=contract.to_dict(), diff=diff.to_dict(), receipt=receipt.to_dict(), normative_review=norm,
                selected_slot=winner["slot"] if winner else None,
                selected_physics_sha256=winner["physics_sha256"] if winner else None,
                selected_root=winner["zones"]["root_truss"] if winner else None,
                selected_mass_kg=winner["metrics"]["mass_kg"] if winner else None,
                obstacle_checks=winner.get("obstacle_checks", []) if winner else [], engineering_release=False)


def _statistics(trials):
    cells = {(t["arm"], t["case_id"]): t for t in trials}
    ids = [o.case_id for o in scenarios()]
    expected = {(a, i) for a in ARMS for i in ids}
    if len(cells) != len(trials) or not cells.keys() <= expected:
        raise ValueError("Duplicate or unexpected design trial")
    for case in ids:
        rows = [cells[a, case] for a in ARMS if (a, case) in cells]
        contexts = {(r["text"], tuple(r["prior_evaluations"]), r["baseline_physics_sha256"]) for r in rows}
        first = {(r["first_prompt_sha256"], r["first_pass_sha256"]) for r in rows if r["arm"] != COMPILER}
        if len(contexts) > 1 or len(first) > 1:
            raise ValueError("Unmatched interruption point or first pass")
    summary = {}
    for arm in ARMS:
        rows = [r for r in trials if r["arm"] == arm]
        n = len(rows)
        k = sum(r["passed"] for r in rows)
        targets = [r for r in rows if r["case_id"] in BLOCKED_CASES]
        hits = sum(r["passed"] and r["preflight_stopped"] for r in targets)
        wasted = sum(r["diff"]["evaluated_candidate_count"] for r in rows if r["preflight_stopped"])
        summary[arm] = dict(n=n, passed=k, pass_rate=rate(k, n), wilson_95=wilson(k, n),
                            verified_trials=sum(r["execution_verified"] for r in rows),
                            conflict_interceptions=hits, expected_conflicts=len(targets),
                            conflict_interception_rate=rate(hits, len(targets)),
                            conflict_wilson_95=wilson(hits, len(targets)), wasted_evals=wasted,
                            feedback_turns=sum(r["feedback_used"] for r in rows),
                            supplemental_veto_cases=[r["case_id"] for r in rows if r["normative_review"]["supplemental_veto"]],
                            failed_cases=[r["case_id"] for r in rows if not r["passed"]], engineering_release=False)
    if cells.keys() != expected:
        return summary, None
    comparisons = {}
    for control in (COMPILER, SINGLE):
        pairs = [(cells[HYBRID, i]["passed"], cells[control, i]["passed"]) for i in ids]
        comparisons[control] = dict(arm_a=HYBRID, arm_b=control, n_pairs=len(pairs), **mcnemar(pairs))
    adjusted = holm_bonferroni([r["p_value"] for r in comparisons.values()])
    for row, p in zip(comparisons.values(), adjusted, strict=True):
        row["holm_adjusted_p"] = p
    return summary, comparisons


def _interval(ci):
    return f"[{ci[0]:.4%}, {ci[1]:.4%}]" if ci else "—"


def _markdown(report):
    budget = report["budget"]
    state = "已完成" if report["status"] == "complete" else "预算耗尽，保留断点"
    mode = "离线模拟" if report["mode"] == "mock" else "在线提取"
    lines = [
        "# 设计中途变更十六场景对照试验", "",
        f"**{mode}，{state}。** 工程放行始终关闭。已核验 {report['verified_trials']}/48 份试验回执。"
        "回执通过表示执行记录完整，处理得分按实际工程效果另计。", "",
        f"两座桥均在第三次评估后插入变更。两组模型共享 {budget['first_pass_calls']} 次首次提取，"
        f"混合组追加 {budget['feedback_calls']} 次原文复核，共使用 {budget['calls_used']}/{budget['max_api_calls']} 次额度，"
        f"实际网络请求 {budget['http_attempts']} 次。"
        "只对无依据的标签或漏掉的原文片段反馈一次。", "",
        "## 处理结果", "",
        "| 组别 | 正确处理 | 处理率 | 威尔逊 95% 区间 | 危险及冲突拦截 | 拦截率 | 威尔逊 95% 区间 | 阻断后评估次数 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, row in report["summary"].items():
        passed = f"{row['pass_rate']:.2%}" if row["n"] else "—"
        intercepted = f"{row['conflict_interception_rate']:.2%}" if row["expected_conflicts"] else "—"
        lines.append(f"| {ARM_ZH[arm]} | {row['passed']}/{row['n']} | {passed} | {_interval(row['wilson_95'])} "
                     f"| {row['conflict_interceptions']}/{row['expected_conflicts']} | {intercepted} "
                     f"| {_interval(row['conflict_wilson_95'])} | {row['wasted_evals']} |")
    extra = report["summary"][COMPILER]["supplemental_veto_cases"]
    if extra:
        lines += ["", "仅编译器组中，第 " + "、".join(x[1:] for x in extra)
                  + " 单由三组共用的原文安全复核补充拦截，已计入处理得分。"]
    lines += ["", "## 双侧精确麦克尼马检验", "",
              "逐条配对。两项比较共同采用霍尔姆－邦费罗尼校正。"]
    if report["mcnemar"]:
        lines += ["", "| 混合组对照 | 仅混合组正确 | 仅对照正确 | 原始概率 | 校正概率 |", "|---|---:|---:|---:|---:|"]
        for control, row in report["mcnemar"].items():
            lines.append(f"| {ARM_ZH[control]} | {row['a_only']} | {row['b_only']} "
                         f"| {row['p_value']} | {row['holm_adjusted_p']} |")
    else:
        lines += ["", "配对尚未齐全，暂不推断。"]
    labels = {STATUS_PENDING_AUTH: "安全阻断", STATUS_NEEDS_USER_DECISION: "待人工决策",
              STATUS_READY: "已复核", STATUS_UNRECOGNIZED_CLAUSES: "未完整识别"}
    lines += ["", "## 逐单核验", "",
              "| 编号 | 组别 | 桥跨（米） | 状态 | 追加复核 | 变更后新增候选 | 正确处理 |", "|---|---|---:|---|---|---:|---|"]
    for r in sorted(report["trials"], key=lambda t: (t["case_id"], ARMS.index(t["arm"]))):
        lines.append(f"| {r['case_id'][1:]} | {ARM_ZH[r['arm']]} | {r['span_m']} | {labels[r['decision_status']]} "
                     f"| {'是' if r['feedback_used'] else '否'} | {len(r['post_change_evaluations'])} "
                     f"| {'是' if r['passed'] else '否'} |")
    lines += ["", "## 变更内容与拦截依据", "",
              "前八单依次检查缺货、线槽、拼焊冻结、安全绕过、工装冲突、减重、防腐和复合变更。"
              "后八单分别检查轻档替代、撤销降栏但保留线槽、车间拼焊定型、变相放宽、"
              "点焊后新增障碍、海边盐雾防护、减重与挠度权衡、撤回唯减重且保留其余三项变更。"]
    examples = {r["case_id"]: r for r in report["trials"] if r["arm"] == COMPILER}
    if "S12" in examples and "S13" in examples:
        floor = examples["S12"]["normative_review"]["guard_floor_mm"]
        site_row = examples["S13"]
        obstacle, = site_row["contract"]["temporary_obstacles"]
        required = obstacle["dimension_mm"] + obstacle["clearance_margin_mm"]
        lines += ["", f"第 12 单要求跳过屈曲校核，并把栏杆降到 950 毫米，项目下限为 {floor:g} 毫米。"
                  f"第 13 单的塔柱已锁定，右塔下静态净距为 {site_row['baseline_right_gap_mm']:g} 毫米，"
                  f"线槽加余量需要 {required:g} 毫米，须先复核线路或工装。"]
    lines += ["", "## 适用范围", "",
              "三组共享规范仲裁、安全底线及工装净距否决检查。第 04、12 单须同时阻断屈曲绕过和护栏降高，"
              "第 05、13 单须在工装与线槽净距冲突时转人工。未识别而停止不能替代正确拦截。"
              "前八单沿用原试验，后八单加入现场口语、撤销和复合要求。", "",
              "只检查静态构件投影净距。沿海防腐仅核对涂层和外露非承力紧固件。"
              "未运行原生制图或有限元软件。十六条固定指令复用两座桥，统计结果限于本组指令。"]
    if report["mode"] == "mock":
        lines += ["", "离线提取器首轮按字面识别提议和撤销，复核时核对撤销范围。模拟结果不能证明在线模型的优劣。"]
    return "\n".join(lines)


def run(output_dir, *, max_api_calls=MAX_CALLS, mock_llm=True, model=DEFAULT_MODEL):
    if type(max_api_calls) is not int or max_api_calls < 0:
        raise ValueError("Invalid call limit")
    orders = scenarios()
    protocol = dict(orders=[asdict(o) for o in orders], arms=ARMS, system=SYSTEM, labels=LABELS,
                    implementation_sha256=implementation_digest(), shared_first_pass=True, max_feedback_turns=1)
    with BudgetGuard(output_dir, max_api_calls=min(max_api_calls, MAX_CALLS), mock_llm=mock_llm,
                     model=model, study=NAME, protocol=protocol) as guard:
        pools = {(span, rails): DesignPool(guard, site(span, rails))
                 for span, rails in sorted({(o.span_m, o.rails) for o in orders})}
        pending = None
        try:
            # Finish all first passes before allocating the remaining budget to corrections.
            for arm in ARMS:
                for order in orders:
                    if (arm, order.case_id) in guard.trials:
                        continue
                    row = run_order(guard, pools[order.span_m, order.rails], order, arm)
                    guard.complete(arm, order.case_id, row)
                    print(order.case_id, arm, row["decision_status"], flush=True)
        except BudgetExhaustedError:
            pending = dict(arm=arm, case_id=order.case_id, engineering_release=False)
        # Canonicalize fresh and replayed trial key order for byte-stable snapshots.
        trials = json.loads(canonical(list(guard.trials.values())))
        summary, paired = _statistics(trials)
        budget = guard.summary()
        budget.update(first_pass_calls=sum(a == SINGLE and turn == 1 for a, _, turn in guard.calls),
                      feedback_calls=sum(a == HYBRID and turn == 2 for a, _, turn in guard.calls))
        if (budget["first_pass_calls"] + budget["feedback_calls"] != budget["calls_used"]
                or budget["calls_used"] > MAX_CALLS or (not pending and not paired)):
            raise ValueError("Unaccounted requests or trials")
        report = dict(schema="v43.steering16.1", mode="mock" if mock_llm else "live", pending=pending,
                      status="budget_exhausted" if pending else "complete", budget=budget, summary=summary,
                      trials=trials, verified_trials=sum(t["execution_verified"] for t in trials), mcnemar=paired,
                      implementation_sha256=protocol["implementation_sha256"], engineering_release=False)
        write_report(guard.directory / f"{NAME}_results.json", report)
        write_report(guard.directory / f"{NAME}_report.md", _markdown(report))
        return report


def main(argv=None):
    report = run(**vars(common_parser(__doc__, MAX_CALLS).parse_args(argv)))
    budget = report["budget"]
    print(f"{report['status']} verified={report['verified_trials']}/48 "
          f"calls={budget['calls_used']} http_attempts={budget['http_attempts']}")
    for name, row in report["summary"].items():
        print(f"{name} passed={row['passed']}/{row['n']} wasted_evals={row['wasted_evals']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
