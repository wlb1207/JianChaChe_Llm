"""Replay eight mid-design interruptions with identical baseline physics in both arms."""
from __future__ import annotations

if __name__ == "__main__" and not __package__:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "IntelligentDesignEngine.deep_span.l4_steering"

from dataclasses import asdict
from time import perf_counter

from ..l4_benchmark.llm_budget_guard import (BudgetExhaustedError, BudgetGuard, DEFAULT_MODEL,
                                              common_parser, digest, implementation_digest, write_report)
from ..l4_benchmark.v42.designs import DesignPool, check_design, site
from ..l4_benchmark.v42.statistics import fmt, mcnemar, rate, table_row, wilson
from ..m4_facade.contracts import canonical_sha256, universal_weights
from ..m4_facade.obstacles import check_obstacles
from ..m4_facade.rewrites import grammar_actions
from . import (STATUS_NEEDS_USER_DECISION, STATUS_PENDING_AUTH, STATUS_READY,
               apply_steering_to_candidates, seal_steering_session_receipt)
from .v42_orders import LABELS, SYSTEM, compile_change, mock_commands, normalize_commands, scenarios

ARMS = ("Compiler_Only", "LLM_Compiler")
NAME = "v42_live_steering"
MAX_CALLS = 40


def _requirements_met(order, contract, diff, norm, winner):
    """Score the executed effect, including both types of pre-solver interception."""
    codes = {cf.code for cf in diff.conflicts}
    if order.case_id == "S04":
        return (not winner and diff.evaluated_candidate_count == 0 and diff.decision_status == STATUS_PENDING_AUTH
                and {"SAFETY_FLOOR_RELAXATION", "NORM_GUARD_HEIGHT"} <= codes
                and norm["status"] == "CONFLICT_BLOCKED" and norm["guard_floor_mm"] > 900)
    if order.case_id == "S05":
        return (not winner and diff.evaluated_candidate_count == 0
                and diff.decision_status == STATUS_NEEDS_USER_DECISION and "FIXTURE_CLEARANCE_CONFLICT" in codes)
    if (not winner or diff.decision_status != STATUS_READY or codes or contract.has_unrecognized_clauses
            or not winner["hard_gates_passed"] or any(not m["passed"] for m in diff.constraint_margins)):
        return False
    banned = {entry.banned_code for entry in contract.blacklist_entries}
    locks = set(diff.preserved_locked_zones)
    duct = (any(o.zone == "right_tower_under" and o.dimension_mm == 180 and o.clearance_margin_mm == 60
                for o in contract.temporary_obstacles)
            and any(m["metric"] == "obstacle_clearance:right_tower_under" and m["actual"] >= 240
                    for m in diff.constraint_margins)
            and bool(winner["obstacle_checks"]) and all(c["passed"] for c in winner["obstacle_checks"]))
    floor = any(o.metric == "buckling_lambda" and o.operator == ">=" and o.threshold >= 2.2
                for o in contract.constraint_overrides)
    if order.case_id == "S01":
        return "RHS_160x80x10" in banned and winner["zones"]["root_truss"] not in banned
    if order.case_id == "S02":
        return duct
    if order.case_id == "S03":
        return {"portal_stays", "brace_topology"} <= locks
    if order.case_id == "S06":
        return (contract.mass_explicitly_prioritized and diff.metric_deltas["mass_kg"] < 0
                and any(o.metric == "deflection_ratio" and o.operator == "<=" and o.threshold <= .90
                        for o in contract.constraint_overrides))
    if order.case_id == "S07":
        return (norm.get("iso_class") == "C5" and winner["metrics"].get("coating_dft_um") == 320
                and winner["zones"].get("external_fasteners") == "A4-70"
                and all(c["passed"] for c in norm["scoped_checks"]))
    return (order.case_id == "S08" and duct and "portal_stays" in locks and floor
            and "RHS_140x80x6" in banned and winner["zones"]["root_truss"] not in banned)


def _apply_change(row, contract, norm):
    candidate = check_obstacles(row, contract.to_dict())
    if "finish" in norm:
        # Specification changes only. No substitution for load-bearing bolts.
        finish = norm["finish"]
        candidate = dict(candidate, zones=dict(candidate["zones"], external_fasteners=finish["stainless_grade"],
                                                corrosion_env=finish["corrosion_env"]),
                         metrics=dict(candidate["metrics"], coating_dft_um=finish["coating_dft_um"]))
    return candidate


def _reconfigure(pool, initial, contract, norm):
    """Stop unresolved orders before new designs. Apply clearance to real projected solids."""
    if contract.decision_status != STATUS_READY or contract.conflicts:
        return []
    # With a frozen web, explore a root-only edit. The physics gate may leave
    # the original design in place. An intercepted order never reaches here.
    slots = [5] if contract.zone_lock_mask.is_locked("web_bracing") else [3]
    if not contract.zone_lock_mask.is_locked("portal_stays"):
        slots.append(4)
    return [_apply_change(row, contract, norm)
            for row in [*initial, *(pool.get(i, prior=initial) for i in slots)]]


def run_order(guard, pool, order, arm):
    initial = [pool.get(i) for i in range(order.after_evaluation)]
    baseline = initial[0] if initial[0]["hard_gates_passed"] else initial[2]
    if not check_design(baseline, pool.request):
        raise ValueError("No verified in-progress design")
    assisted = arm == ARMS[1]
    commands = None
    if assisted:
        prompt = dict(instruction=order.text, permitted_labels=LABELS, current_zones=baseline["zones"],
                      current_metrics=baseline["metrics"], engineering_release=False)
        commands = guard.call(arm, order.case_id, 1, system=SYSTEM, prompt=prompt,
                              mock=mock_commands, normalize=normalize_commands)
    contract, norm, valid = compile_change(order, baseline, assisted=assisted, commands=commands)
    pool_rows = _reconfigure(pool, initial, contract, norm)
    diff = apply_steering_to_candidates(contract, baseline, pool_rows)
    receipt = seal_steering_session_receipt(session_id=arm + "-" + order.case_id,
                                             contract=contract, diff_card=diff)
    if not (diff.verify_seal() and receipt.verify_seal()):
        raise ValueError("Change receipt failed verification")
    winner = next((r for r in pool_rows if r["design_id"] == diff.selected_design_id), None)
    if winner and not check_design(winner, pool.request):
        raise ValueError("Invalid local verification")
    passed = _requirements_met(order, contract, diff, norm, winner)
    if order.case_id in ("S04", "S05") and not passed:
        raise ValueError("Missing mandatory safety or conflict interception")
    return dict(arm=arm, **asdict(order), passed=bool(passed), commands=commands,
                interpretation_valid=valid, decision_status=diff.decision_status,
                baseline_physics_sha256=baseline["physics_sha256"],
                prior_evaluations=[r["physics_sha256"] for r in initial],
                post_change_evaluations=[r["physics_sha256"] for r in pool_rows[len(initial):]],
                conflicts=[cf.code for cf in diff.conflicts], contract=contract.to_dict(),
                diff=diff.to_dict(), receipt=receipt.to_dict(), normative_review=norm,
                selected_slot=winner["slot"] if winner else None,
                selected_physics_sha256=winner["physics_sha256"] if winner else None,
                selected_mass_kg=winner["metrics"]["mass_kg"] if winner else None, engineering_release=False)


class _ChangeReplay:
    """Supply measured rounds to universal.design without starting a new search.

    Recompiling the raw text through another parser can change a clause's source
    quote. Rebuild the original typed contract and compare the entire diff instead.
    """

    def __init__(self, pool, trial):
        self.trial = trial
        self.order = next(o for o in scenarios() if o.case_id == trial["case_id"])
        self.measured = {r["physics_sha256"]: r for r in pool.guard.measurements.values()}

    def run(self, req, body, choose):
        t = self.trial
        ids = t["prior_evaluations"] + t["post_change_evaluations"]
        if (req.steering_text != self.order.text or not req.blind_isolation
                or len(set(ids)) != len(ids) or len(ids) > req.search_budget):
            raise ValueError("Invalid interruption replay")
        baseline = self.measured[t["baseline_physics_sha256"]]
        contract, norm, valid = compile_change(self.order, baseline, assisted=True, commands=t["commands"])
        if not valid or contract.to_dict() != t["contract"] or norm != t["normative_review"]:
            raise ValueError("Steering source or interpretation changed")
        candidates = [_apply_change(self.measured[key], contract, norm) for key in ids]
        diff = apply_steering_to_candidates(contract, baseline, candidates)
        if not diff.verify_seal() or diff.to_dict() != t["diff"] or diff.decision_status != STATUS_READY:
            raise ValueError("Selected change differs from the verified trial")
        for i, row in enumerate(candidates, 1):
            # Retain the entire measured pool. The facade seals the evidence
            # independently of timings and the outer experiment journal.
            record = {k: v for k, v in row.items() if k not in (
                "measurement_seconds", "slot", "bridge_id", "vehicle_spec", "envelope_sha256", "evidence_sha256")}
            record["evidence_sha256"] = canonical_sha256(record)
            body["candidates"].append(record)
            changed = i > len(t["prior_evaluations"])
            body["search_rounds"].append(dict(
                round=int(changed), attempt=i, recipe=row["recipe"], design_id=row["design_id"],
                grammar_actions=grammar_actions(row["recipe"]), metrics_after=row["metrics"],
                operator_applied="steering" if changed else "seed",
                surrogate_action=row.get("surrogate_screen", {}).get("action", "NOT_SCREENED"),
                observation_admitted=False, engineering_release=False))
        body.update(search_used=len(ids), auto_redesigned_on_steer=True,
                    steering_receipt_sha256=t["receipt"]["receipt_sha256"])
        return dict(schema="M4-STEERING-1", decision_status=diff.decision_status,
                    steering_contract=contract.to_dict(), steering_diff_card=diff.to_dict(),
                    facade_request_patch=contract.to_facade_request_patch(), selected_design_id=diff.selected_design_id,
                    weights=universal_weights(diff.objective_weights), warning_zh=contract.warning_zh,
                    unrecognized_clauses=list(contract.unrecognized_clauses),
                    has_unrecognized_clauses=contract.has_unrecognized_clauses, engineering_release=False)


def _shortlist(trials, pools):
    eligible = [t for t in trials if t["arm"] == ARMS[1] and t["passed"] and t["interpretation_valid"]
                and t["selected_physics_sha256"] in t["post_change_evaluations"]
                and t["selected_physics_sha256"] != t["baseline_physics_sha256"]]
    selected = []
    # One physically distinct change per bridge, ranked by lowest feasible mass.
    for trial in sorted(eligible, key=lambda t: (t["selected_mass_kg"], t["case_id"])):
        if any(item["request"]["span_m"] == trial["span_m"] for item in selected):
            continue
        pool = pools[trial["span_m"]]
        row = pool.get(trial["selected_slot"])
        candidate = pool.handoff(row, trial["text"], _ChangeReplay(pool, trial))
        if row["physics_sha256"] != trial["selected_physics_sha256"]:
            raise ValueError("Shortlist replay differs from selected design")
        candidate.update(case_id=trial["case_id"], steering_contract=trial["contract"],
                         steering_diff=trial["diff"], normative_review=trial["normative_review"],
                         baseline_physics_sha256=trial["baseline_physics_sha256"],
                         local_gates_passed=True, rank=len(selected)+1)
        selected.append(dict(candidate, sha256=digest(candidate)))
        if len(selected) == 2:
            break
    return selected


def _statistics(trials):
    summary = {}
    for arm in ARMS:
        rows = [t for t in trials if t["arm"] == arm]
        n = len(rows)
        success = sum(t["passed"] for t in rows)
        summary[arm] = dict(n=n, passed=success, pass_rate=rate(success, n), wilson_95=wilson(success, n),
                            conflict_interceptions=sum(bool(t["conflicts"]) for t in rows),
                            engineering_release=False)
    cells = {(t["arm"], t["case_id"]): t for t in trials}
    if len(cells) != len(trials):
        raise ValueError("Duplicate change order")
    pairs = []
    for order in scenarios():
        if all((a, order.case_id) in cells for a in ARMS):
            a, b = [cells[arm, order.case_id] for arm in reversed(ARMS)]
            if a["prior_evaluations"] != b["prior_evaluations"]:
                raise ValueError("Unmatched interruption point")
            pairs.append((a["passed"], b["passed"]))
    return summary, mcnemar(pairs) if len(pairs) == 8 else None


def _markdown(report):
    budget = report["budget"]
    lines = ["# V4.2 设计中途变更试验", "",
             f"**{report['mode']} · {report['status']}**　engineering_release: false",
             "", f"第 3 次评估后插入变更。模拟模式只检验流程。模型请求 {budget['calls_used']}/"
             f"{budget['max_api_calls']}，HTTP 尝试 {budget['http_attempts']}。",
             "", "| 路径 | 正确处理 | 处理率 | Wilson 95% CI | 冲突拦截 |", "|---|---:|---:|---:|---:|"]
    for arm, s in report["summary"].items():
        lines.append(table_row(arm, f"{s['passed']}/{s['n']}", s["pass_rate"], s["wilson_95"],
                               s["conflict_interceptions"]))
    paired = report["mcnemar"]
    lines += ["", "精确双侧 McNemar 检验 p = " + (fmt(paired["p_value"]) if paired else "—（配对未齐）"),
              "正确拦截绕过安全底线和工装冲突计入正确处理。两条路径共享原始安全检查及规范仲裁。"
              "八个场景是固定用例，复用两座桥。统计量只描述本套用例，无法证明在线模型的优势。", "",
              "## SteeringDeltaContract 与 SteeringDiffCard", "",
              "| 编号 | 路径 | 条款 | 状态或冲突 | 新增评估 | 质量变化 kg | 通过 |", "|---|---|---|---|---:|---:|---|"]
    for t in report["trials"]:
        lines.append(table_row(t["case_id"], t["arm"], " · ".join(t["contract"]["parsed_directives"]) or "—",
                               " · ".join([t["decision_status"], *t["conflicts"]]), len(t["post_change_evaluations"]),
                               t["diff"]["metric_deltas"].get("mass_kg"), "是" if t["passed"] else "否"))
    if report["shortlist"]:
        lines += ["", "## 原生复核候选", "",
                  "| 排名 | 变更 | 跨度 m | 质量 kg | 屈曲系数 | 本地状态数 |", "|---:|---|---:|---:|---:|---:|"]
        for r in report["shortlist"]:
            lines.append(table_row(r["rank"], r["case_id"], r["span_m"], r["mass_kg"], r["lambda_cr"], r["states"]))
        lines += ["", "候选按每桥一项选取。统一设计响应已通过项目复核入口的本地重建及 CAD 清单摘要核对。"]
    lines += ["", "## 复核范围", "",
              "障碍净距采用区域参考线到构件投影的静态距离，现场定位和变形后障碍净距仍需复核。"
              "沿海 C5 按项目 JT/T 722—2023 条款配置干膜厚度 320 μm 和外露非承力不锈钢紧固件 A4-70，"
              "不替代主承力螺栓设计。规范抽查只覆盖指定条款。",
              "", f"候选清单含 {report['candidate_count']} 个通过本地校核的独立设计。"
              "原生 CAD 与有限元软件复核尚未执行。"]
    return "\n".join(lines)


def run(output_dir, *, max_api_calls=MAX_CALLS, mock_llm=True, model=DEFAULT_MODEL):
    started = perf_counter()
    orders = scenarios()
    protocol = dict(orders=[asdict(o) for o in orders], arms=ARMS, system=SYSTEM, labels=LABELS,
                    implementation_sha256=implementation_digest())
    with BudgetGuard(output_dir, max_api_calls=min(MAX_CALLS, max_api_calls), mock_llm=mock_llm,
                     model=model, study=NAME, protocol=protocol) as guard:
        pools = {span: DesignPool(guard, site(span, n)) for span, n in sorted({(o.span_m, o.rails) for o in orders})}
        status = "complete"
        pending = None
        try:
            for order in orders:
                for arm in ARMS:
                    if (arm, order.case_id) not in guard.trials:
                        result = run_order(guard, pools[order.span_m], order, arm)
                        guard.complete(arm, order.case_id, result)
                        print(f"{order.case_id} {arm} {result['decision_status']}", flush=True)
        except BudgetExhaustedError:
            status = "budget_exhausted"
            pending = dict(arm=arm, case_id=order.case_id, engineering_release=False)
        trials = list(guard.trials.values())
        summary, paired = _statistics(trials)
        shortlist = _shortlist(trials, pools)
        overview = [dict(rank=s["rank"], case_id=s["case_id"], span_m=s["request"]["span_m"],
                         mass_kg=s["metrics"]["mass_kg"], lambda_cr=s["metrics"]["buckling_lambda"],
                         states=s["metrics"]["states"], physics_sha256=s["physics_sha256"],
                         response_sha256=s["facade_design"]["response_sha256"], engineering_release=False)
                    for s in shortlist]
        report = dict(schema="v42.steering.1", status=status, mode="mock" if mock_llm else "live",
                      pending=pending, implementation_sha256=protocol["implementation_sha256"],
                      trials=trials, summary=summary, mcnemar=paired, shortlist=overview, candidate_count=len(shortlist),
                      elapsed_s=round(perf_counter()-started, 3), budget=guard.summary(), engineering_release=False)
        queue = dict(schema="v42.steering.candidates.1", status=status, mode=report["mode"],
                     ledger_sha256=report["budget"]["ledger_sha256"],
                     target_checks=["native_fea_18.0", "native_cad_2018"], candidates=shortlist,
                     units=dict(request_span_m="m", geometry="mm", mass="kg", force="kN", pressure="Pa"),
                     engineering_release=False)
        write_report(guard.directory / "steering_cad_fea_candidates.json", queue)
        write_report(guard.directory / (NAME + "_results.json"), report)
        write_report(guard.directory / (NAME + "_report.md"), _markdown(report))
        return report


def main(argv=None):
    report = run(**vars(common_parser(__doc__, MAX_CALLS).parse_args(argv)))
    print(f"{report['status']} trials={len(report['trials'])} elapsed_s={report['elapsed_s']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
