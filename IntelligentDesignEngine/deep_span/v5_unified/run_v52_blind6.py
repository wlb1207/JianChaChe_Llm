"""V5.2 blind comparison. Defaults to offline proposals. Use --live to enable HTTP."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
import sys

from ..l4_benchmark.llm_budget_guard import (
    BudgetExhaustedError, BudgetGuard, DEFAULT_MODEL, checked_json, common_parser,
    digest, implementation_digest_lf, write_report,
)
from . import blind6, cohort15, dual_loop as loop, run_v5_evolution as evolution
from .objectives_intent import INTENT_CONTRACT, intent_utility, resolve_intent

INTENTS = ("lightweight", "economy_efficiency", "high_wind_reserve", "balanced")
ARMS = (evolution.RULE, evolution.COLLAB)
BLIND_API_HARD_CAP = 210


def _protocol(cases, representatives):
    return dict(schema=INTENT_CONTRACT, arms=ARMS, representatives=list(representatives),
                surveys=[digest(c.record()) for c in cases],
                profiles=[asdict(resolve_intent(name)) for name in INTENTS],
                evaluator=cohort15.evaluator_digest(), implementation=implementation_digest_lf(),
                source_materials=digest(sorted((k, repr(v)) for k, v in cases[0].spec.registry().items())),
                eval_budget=loop.EVAL_BUDGET, call_cap=evolution.V52_CALL_CAP[evolution.COLLAB],
                transfer="four development pairs only, reset before each held-out trial",
                engineering_release=False)


def _run_trial(case, intent, guard, cache, pairs, include_rule):
    # No optimizer, deck or GP is carried over from a different intent or test site.
    anchor = loop.metrics(case, case.spec, cache.read(case, case.spec))
    if anchor["hard_floor_passed"]:
        raise ValueError("Expected an initially deficient survey")
    profile = resolve_intent(intent)
    memory, gps = evolution._seed(pairs, intent=profile, arms=(evolution.COLLAB,), test_ids=(case.spec.name,))
    adaptive = evolution._Trial(evolution.COLLAB, case, anchor, guard, gp=gps[evolution.COLLAB],
                                deck=memory.view(anchor["failures"]), intent=profile, protocol="v52")
    sessions = [adaptive]
    if include_rule:
        # One fixed policy and one fixed choice, rescored without new probes under the other profiles.
        sessions.insert(0, evolution._Trial(evolution.RULE, case, anchor, guard,
                                           intent="balanced", protocol="v52"))
    evolution._drive(case, sessions, cache)
    # Counterfactuals cannot alter this decision or seed another held-out bridge.
    evolution._learn_after_trial(adaptive, memory, cache, budget=1)
    return evolution._persist_trials(guard, sessions)


def _qualify(directory, cases, baselines, workers):
    """Copy only the unmodified survey observations out to the isolated witness check."""
    with blind6.BlindPhysicsCache(directory, workers=workers, purpose="qualification") as verification:
        for case, baseline in zip(cases, baselines, strict=True):
            key = cohort15.identity(case, case.spec)
            cohort15.verify(case, case.spec, baseline)
            if key not in verification.guard.measurements:
                verification.guard.save_measurement(key, baseline)
            elif (cohort15.numerical_sha256(verification.read(case, case.spec))
                  != cohort15.numerical_sha256(baseline)):
                raise ValueError("Conflicting survey measurements in independent journals")
        return blind6.qualification(verification, cases)


def _compare(case_id, trials):
    group = [t for t in trials if t["case_id"] == case_id]
    by_intent = {t["intent"]["name"]: t for t in group if t["arm"] == evolution.COLLAB}
    fixed, = [t for t in group if t["arm"] == evolution.RULE]
    if (len(group) != 5 or set(by_intent) != set(INTENTS)
            or len({t["trace"][0]["metrics_after"]["physics_sha256"] for t in group}) != 1):
        raise ValueError("Unpaired one-bridge comparison")
    baseline = fixed["trace"][0]["metrics_after"]
    selected = {k: by_intent[k]["selected_metrics"] for k in INTENTS}
    selected[evolution.RULE] = fixed["selected_metrics"]
    valid = {k: m for k, m in selected.items() if m is not None and m["hard_floor_passed"]}
    matrix, comparisons = {}, {}
    for name in INTENTS:
        profile = resolve_intent(name)
        losses = {k: intent_utility(m, baseline, profile) for k, m in valid.items()}
        matrix[name] = losses
        own = losses.get(name)
        others = [v for k, v in losses.items() if k != name and k in INTENTS]
        rule = losses.get(evolution.RULE)
        comparisons[name] = dict(
            utility=own, rule_utility=rule,
            beats_fixed=own is not None and rule is not None and own < rule - 1.e-10,
            best_for_own_intent=own is not None and len(others) == 3 and own < min(others) - 1.e-10,
            delta_to_rule=None if own is None or rule is None else own-rule,
            engineering_release=False)
    distinct = len({valid[k]["physics_sha256"] for k in INTENTS if k in valid})
    axes = {}
    if all(k in valid for k in INTENTS):
        for name, axis, direction in (("lightweight", "mass_kg", 1),
                                      ("economy_efficiency", "cost_rmb", 1),
                                      ("economy_efficiency", "fab_hours", 1),
                                      ("high_wind_reserve", "safety_reserve", -1)):
            own = direction*valid[name][axis]
            axes[axis] = all(own < direction*valid[k][axis] - 1.e-9 for k in INTENTS if k != name)
        axes["balanced"] = comparisons["balanced"]["best_for_own_intent"]
    return dict(case_id=case_id, same_physics_baseline=baseline["physics_sha256"],
                hard_floor_count=sum(k in valid for k in INTENTS), distinct_physical_designs=distinct,
                fixed_rule_feasible=evolution.RULE in valid, utilities=matrix, by_intent=comparisons,
                strict_axis_advantage=axes, all_intents_distinct_and_feasible=distinct == 4,
                all_strictly_preferred=all(r["best_for_own_intent"] for r in comparisons.values()),
                all_beat_fixed=all(r["beats_fixed"] for r in comparisons.values()),
                engineering_release=False)


def _verify_selected_clearance(cases, trials):
    """Rebuild displacement fields only after all decisions and rankings are frozen."""
    from . import deformed_obstacle, negotiation

    sites = {case.spec.name: case for case in cases}
    records = []
    for trial in trials:
        if not trial["feasible"]:
            continue
        case = sites[trial["case_id"]]
        graph = negotiation.restore_level3_graph(trial["selected_graph"])
        metrics = trial["selected_metrics"]
        if (graph.name != case.spec.name or metrics["envelope_sha256"] != case.envelope.envelope_sha256
                or not metrics["hard_floor_passed"] or metrics["engineering_release"] is not False):
            raise ValueError("Unbound selection in post-trial clearance check")
        audit = deformed_obstacle.evaluate_loaded_3d_obstacles(graph, case.obstacles, physics_row=metrics)
        if (not audit["all_static_design_cases_covered"] or audit["states"] != metrics["states"]
                or len(audit["per_obstacle"]) != len(case.obstacles)):
            raise ValueError("Incomplete post-trial clearance check")
        records.append(dict(case_id=trial["case_id"], arm=trial["arm"], intent=trial["intent"]["name"],
                            selected_slot=trial["selected_slot"], audit=audit, engineering_release=False))
    return records


def _report(result):
    source = "离线模拟" if result["mock_llm"] else "在线模型"
    lines = [f"# V5.2 六桥盲测与同桥四意图比较（{source}）", "",
             f"mode: {result['mode']} · mock_llm: {str(result['mock_llm']).lower()} · model: {result['model']}  ",
             f"calls_used: {result['calls_used']} / {result['max_api_calls']} · http_attempts: {result['http_attempts']}  ",
             f"ledger_sha256: {result['ledger_sha256']}（按意图名汇总四份决策账本链尾）", "",
             "六座桥与原十五桥、四座开发桥分别按桥号、跨度、包络和去名几何校验。"
             "每次独立重建四座开发桥的先验，资格解与搜索使用不同物理账本。"
             "固定规则每桥运行一次，同桥不同权重仅重新计分。", "",
             f"协同组外环使用{source}提案。各有效观测来自本地物理计算。"
             "18 套规范按可核验项目裁决，缺证条款保留未核验，CAD 仅检查编译及装配中间表示。"
             "全部决策冻结后另行复算入选方案在给定车位的各静力工况受载净距，未做行走扫掠。"
             "全部结果保持 engineering_release=false。", "",
             "|桥号|算法|意图|硬门槛|质量 kg|费用 元|工时 h|安全储备|净空余量 mm|综合效用|",
             "|---|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for trial in result["trials"]:
        row = trial["selected_metrics"]
        line = f"|{trial['case_id']}|{trial['arm']}|{trial['intent']['name']}|"
        if row is None:
            lines.append(line + "未通过|—|—|—|—|—|—|")
            continue
        lines.append(line + f"通过|{row['mass_kg']:.2f}|{row['cost_rmb']:.2f}|{row['fab_hours']:.2f}|"
                     f"{row['safety_reserve']:.5f}|{row['clearance_reserve_mm']:.2f}|{row['intent_utility']:.6f}|")
    lines += ["", "## 入选方案受载净距复核", "",
              "|桥号|算法|意图|静力工况数|障碍数|最小受载净距下界 mm|结论|",
              "|---|---|---|---:|---:|---:|---|"]
    for record in result["selected_clearance"]:
        audit = record["audit"]
        gap = f"{audit['min_loaded_clearance_mm']:.2f}" if audit["evaluated"] else "—"
        verdict = ("通过" if audit["all_clear"] else "未通过") if audit["evaluated"] else "无障碍物"
        lines.append(f"|{record['case_id']}|{record['arm']}|{record['intent']}|{audit['states']}|"
                     f"{len(audit['per_obstacle'])}|{gap}|{verdict}|")
    for item in result["one_bridge_four_intents"]:
        lines += ["", f"## {item['case_id']} 的交叉计分", "",
                  "每行使用同一权重重新评价各列的实测结果，综合效用越低越好。缺测不计胜出。", "",
                  "|权重|" + "|".join((*INTENTS, evolution.RULE)) + "|", "|---|" + "---:|"*5]
        for name, row in item["utilities"].items():
            values = [f"{row[k]:.6f}" if k in row else "—" for k in (*INTENTS, evolution.RULE)]
            lines.append("|" + name + "|" + "|".join(values) + "|")
    return "\n".join(lines)


def _decision_guards(stack, root, plan, protocol, mock_llm, model, max_api_calls):
    # Lock and replay every journal before dispatch. Later intents may already
    # have charged calls, including failed or interrupted reservations.
    guards = {name: stack.enter_context(BudgetGuard(
        root / name, study="v52_blind6", model=model, mock_llm=mock_llm,
        max_api_calls=len(sites)*protocol["call_cap"], protocol=dict(protocol, intent=name)))
        for name, sites in plan.items()}
    if sum(g.calls_used for g in guards.values()) > max_api_calls:
        raise BudgetExhaustedError("Existing blind calls exceed requested total")
    for name, guard in guards.items():
        other_calls = sum(g.calls_used for g in guards.values() if g is not guard)
        guard.max_api_calls = min(guard.max_api_calls, max_api_calls - other_calls)
        yield name, guard


def run(output_dir, *, workers=2, mock_llm=True, model=None, max_api_calls=BLIND_API_HARD_CAP,
        representatives=blind6.REPRESENTATIVES):
    if type(mock_llm) is not bool or type(max_api_calls) is not int or not 0 <= max_api_calls <= BLIND_API_HARD_CAP:
        raise ValueError("Invalid mode or blind API hard cap exceeded")
    if model is None:
        model = "offline" if mock_llm else DEFAULT_MODEL
    directory = Path(output_dir)
    cases = blind6.cohort()
    representatives = tuple(representatives)
    if not 1 <= len(set(representatives)) == len(representatives) <= 2 or not set(representatives) <= set(blind6.BLIND_IDS):
        raise ValueError("Choose one or two distinct registered blind bridges")
    protocol = _protocol(cases, representatives)
    write_root = directory / "decisions"
    dev, _ = cohort15.cohort()
    with cohort15.PhysicsCache(directory / "development", workers=workers) as training:
        pairs = cohort15.development_pairs(training, dev)
    trials, budgets = [], {}
    plan = {name: [c for c in cases if name == "balanced" or c.spec.name in representatives]
            for name in ("balanced", *INTENTS[:-1])}
    with blind6.BlindPhysicsCache(directory / "search", workers=workers) as cache, ExitStack() as stack:
        # Batch the six public starting designs. No witness row ever enters the search journal.
        baselines = cache.measure_many((case, case.spec) for case in cases)
        receipts = _qualify(directory / "qualification", cases, baselines, workers)
        for name, guard in _decision_guards(stack, write_root, plan, protocol, mock_llm, model, max_api_calls):
            for case in plan[name]:
                trials.extend(_run_trial(case, name, guard, cache, pairs, name == "balanced"))
                print(f"{case.spec.name} {name} calls={guard.calls_used} measurements={cache.computed}", flush=True)
            budgets[name] = guard.summary()
        physics = dict(computed_this_run=cache.computed, cache_hits_this_run=cache.hits,
                       shared_baselines=len(baselines),
                       cache_rows=len(cache.guard.measurements), numerical_sha256=digest(cache.accessed),
                       journal_sha256=cache.guard.summary()["ledger_sha256"], engineering_release=False)
    if len(trials) != 2*len(cases) + 3*len(representatives):
        raise ValueError("Incomplete blind decision matrix")
    comparisons = [_compare(bid, trials) for bid in representatives]
    clearance = _verify_selected_clearance(cases, trials)
    result = dict(status="complete", mode="mock" if mock_llm else "live", mock_llm=mock_llm, model=model,
                  max_api_calls=max_api_calls, calls_used=sum(b["calls_used"] for b in budgets.values()),
                  ledger_sha256=digest({name: b["ledger_sha256"] for name, b in budgets.items()}),
                  registration=protocol, qualification=receipts,
                  surveys=[case.record() for case in cases], development_ids=cohort15.DEV_IDS,
                  trials=trials, one_bridge_four_intents=comparisons, selected_clearance=clearance,
                  budgets=budgets, physics=physics,
                  summary=evolution.summarize(trials, ARMS), http_attempts=sum(b["http_attempts"] for b in budgets.values()),
                  engineering_release=False)
    write_report(directory / "v52_blind6_results.json", result)
    write_report(directory / "v52_blind6_report.md", _report(result))
    return result


def main(argv=None):
    parser = common_parser(__doc__, BLIND_API_HARD_CAP)
    parser.set_defaults(model=None)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    args = ["--live-llm" if arg == "--live" else arg for arg in (sys.argv[1:] if argv is None else argv)]
    if not {"--live-llm", "--mock-llm"}.intersection(args):
        args.append("--mock-llm")
    options = parser.parse_args(args)
    if not 0 <= options.max_api_calls <= BLIND_API_HARD_CAP:
        parser.error("Invalid call budget")
    result = run(**vars(options))
    print(checked_json(dict(summary=result["summary"], comparisons=result["one_bridge_four_intents"],
                            http_attempts=result["http_attempts"], engineering_release=False)))
    complete = len(result["selected_clearance"]) == len(result["trials"])
    clear = all(r["audit"]["all_clear"] is (True if r["audit"]["evaluated"] else None)
                for r in result["selected_clearance"])
    preferred = all(item["all_intents_distinct_and_feasible"] and item["all_strictly_preferred"]
                    and item["all_beat_fixed"] and all(item["strict_axis_advantage"].values())
                    for item in result["one_bridge_four_intents"])
    return 0 if complete and clear and preferred else 2


if __name__ == "__main__":
    raise SystemExit(main())
