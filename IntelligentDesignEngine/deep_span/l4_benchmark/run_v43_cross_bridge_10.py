"""V4.3 ten-bridge repair benchmark with pre-registered, bridge-paired inference."""
from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from time import perf_counter

if __name__ in ("__main__", "__mp_main__"):
    import sys
    sys.dont_write_bytecode = True
    for variable in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ[variable] = "1"
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        __package__ = "IntelligentDesignEngine.deep_span.l4_benchmark"

from ..l4_causal import canonical_normalize
from .llm_budget_guard import (BudgetExhaustedError, BudgetGuard, DEFAULT_MODEL, LedgerError,
                               common_parser, digest, implementation_digest, write_report)
from .v43 import ARMS, EVAL_BUDGET, MAX_CALLS, SEED, TEST_IDS
from .v43.actions import ACTIONS, ANCHOR, RECIPES, menu
from .v43.cohort import BASELINE
from .v43.proposal import FEEDBACK_TOKENS, SYSTEM
from .v43.qualification import case_record, qualify
from .v43.report import markdown
from .v43.statistics import contrasts, registration, summarize, wilson
from .v43.trials import CALLS_PER_CASE, TRACE_FIELDS, check_parity, run_trial

NAME = "v43_cross10"


def protocol_for(study):
    planned = {arm: n * len(TEST_IDS) for arm, n in CALLS_PER_CASE.items()}
    if sum(planned.values()) != MAX_CALLS:
        raise ValueError("Changed call plan")
    prior = study.prior.audit()
    treatments = {}
    for s in study.sites:
        real, placebo, audit = s.deck
        treatments[s.case.spec.name] = dict(
            real_sha256=digest(real), shuffled_sha256=digest(placebo), audit_sha256=digest(audit),
            screening_sha256=digest({key: s.screens[key]["action"] for key in ACTIONS}),
            card_count=audit["card_count"], local_memory_tokens=audit["tokens"])
    return canonical_normalize(dict(
        schema="v43.cross10.plan.1", **registration(), arms=ARMS, seed=SEED,
        eval_budget=EVAL_BUDGET, planned_calls=planned, max_api_calls=MAX_CALLS,
        baseline=BASELINE, actions=menu(), recipes=RECIPES, system=SYSTEM,
        selection="failing_anchor_then_2_to_6_preferred_then_failure_count_then_closest_to_4",
        invalid_action="consume_slot_without_evaluation", single_shot_repair_turns=1,
        blind_isolation=True, development_ids=[c.spec.name for c in study.development],
        cohort=[case_record(s.case) for s in study.sites], bank_sha256=prior["bank_sha256"],
        graph_sha256=prior["graph_sha256"], treatments=treatments, feedback_token_allowances=FEEDBACK_TOKENS,
        qualification_sha256=study.grid_digest, implementation_sha256=implementation_digest()))


def _screening_audit(study):
    """Count each optional design once, regardless of whether a controller proposed it."""
    by_bridge = {s.case.spec.name: s.screens for s in study.sites}
    predictions = [p for screens in by_bridge.values() for p in screens.values()]
    abstained = [p for p in predictions if p["action"] == "ABSTAIN_OOD"]
    if (len(predictions) != len(ACTIONS) * len(TEST_IDS)
            or any(p["p_safe"] is not None for p in abstained)
            or any(p["observation_admitted"] or not p["full_physics_required"] for p in predictions)):
        raise LedgerError("Invalid blind screening")
    return dict(by_bridge=by_bridge, total=len(predictions), abstentions=len(abstained),
                actions=dict(Counter(p["action"] for p in predictions)),
                abstention_reasons=dict(Counter(reason for p in abstained for reason in p["reasons"])),
                engineering_release=False)


def _validate_trials(study, guard):
    """Check model attribution against individual normalized ledger responses on replay too."""
    sites = {s.case.spec.name: s for s in study.sites}
    for (arm, name), trial in guard.trials.items():
        if (name != trial["case_id"] or arm != trial["arm"] or arm not in ARMS or name not in sites
                or trial["engineering_release"] is not False):
            raise LedgerError("Foreign trial")
        trace = trial["trace"]
        slots = 2 if arm == "SingleShot_LLM" else EVAL_BUDGET
        if (len(trace) != slots or trace[0]["action_id"] != ANCHOR or not trace[0]["evaluated"]
                or trace[0]["hard_gates_passed"] or trial["eval_budget"] != EVAL_BUDGET
                or trial["slots_used"] != slots or trial["proposals"] != slots - 1):
            raise LedgerError("Invalid trial baseline or slot budget")
        seen = set()
        for turn, entry in enumerate(trace):
            key = entry["action_id"]
            if entry["slot"] != turn + 1 or entry["engineering_release"] is not False:
                raise LedgerError("Invalid proposal order or release flag")
            if turn and arm in ARMS[2:]:
                event = guard.calls[arm, name, turn]
                decision = event["output"]
                if (decision != key or entry["invalid_action"] != (decision is None)
                        or entry["evaluated"] != (decision is not None)
                        or (decision is None and entry["source"] != event["status"])
                        or (decision is not None and entry["source"] != "direct_model")):
                    raise LedgerError("Unattributed model credit")
            if entry["evaluated"]:
                if key in seen or (turn and key not in ACTIONS):
                    raise LedgerError("Repeated or unknown design")
                seen.add(key)
                row = sites[name].read(key)
                if (any(entry[k] != row[k] for k in TRACE_FIELDS)
                        or entry["recipe"] != list(RECIPES[key])):
                    raise LedgerError("Unbound physics result")
            elif (arm in ARMS[:2] or entry["mass_kg"] is not None or entry["hard_gates_passed"] is not None
                  or "physics_sha256" in entry):
                raise LedgerError("Unmeasured proposal has outcomes")
        repairs = [e for e in trace[1:] if e["evaluated"]]
        valid = [e for e in repairs if e["hard_gates_passed"]]
        selected = trial["selected_slot"]
        pool = valid or repairs
        best = next((e for e in pool if e["slot"] == selected), None)
        first = valid[0]["slot"] if valid else None
        if (not pool and selected is not None) or (pool and best is None):
            raise LedgerError("Selected a non-proposal or a failed design over a feasible one")
        if best and (best["violation"], best["mass_kg"]) != min((e["violation"], e["mass_kg"]) for e in pool):
            raise LedgerError("Selection did not come from the best submitted design")
        expected = dict(evaluated_designs=len(seen), direct_proposals=len(repairs),
                        direct_proposal_rate=len(repairs) / (slots - 1), invalid_actions=slots - len(seen),
                        feasible=bool(valid), first_feasible=first, capped_evals_to_feasible=first or EVAL_BUDGET + 1,
                        selected_mass_kg=best["mass_kg"] if best else None,
                        feasible_mass_kg=min((e["mass_kg"] for e in valid), default=None),
                        violation_reduction=trace[0]["violation"] - best["violation"] if best else 0.)
        if any(trial[k] != v for k, v in expected.items()):
            raise LedgerError("Outcome was not derived from submitted actions")


def run_study(study, directory, *, mock_llm=True, model=None, max_api_calls=MAX_CALLS):
    protocol = protocol_for(study)
    screening = _screening_audit(study)
    with BudgetGuard(directory, max_api_calls=min(MAX_CALLS, max_api_calls), mock_llm=mock_llm,
                     model=model or ("offline" if mock_llm else DEFAULT_MODEL),
                     study=NAME, protocol=protocol) as guard:
        plan = guard.directory / (NAME + "_preregistration.json")
        if plan.exists():
            if digest(json.loads(plan.read_bytes())) != guard.config["protocol_sha256"]:
                raise LedgerError("Changed pre-registration")
        else:
            write_report(plan, protocol)
        initial_calls = guard.calls_used
        pending = None
        try:
            for site in study.sites:
                name = site.case.spec.name
                for arm in ARMS:
                    if (arm, name) in guard.trials:
                        continue
                    treatment = dict(deck=site.deck, screens=site.screens) if arm in ARMS[-2:] else {}
                    result = run_trial(site.case, arm, site.read, guard, **treatment)
                    guard.complete(arm, name, result)
                    print(f"{name} {arm}  {guard.calls_used}/{guard.max_api_calls}", flush=True)
        except BudgetExhaustedError:
            pending = dict(case_id=name, arm=arm, calls=guard.prompt_counts(arm, name),
                           engineering_release=False)

        _validate_trials(study, guard)
        trials = list(guard.trials.values())
        pairs, turns = check_parity(trials)
        calls = {arm: sum(k[0] == arm for k in guard.calls) for arm in ARMS}
        if pending is None and (len(trials) != 60 or calls != protocol["planned_calls"]
                                or pairs != 10 or turns != 30):
            raise LedgerError("Incomplete experiment or unequal treatments")
        model_trials = [t for t in trials if t["arm"] in ARMS[2:]]
        proposals = sum(t["proposals"] for t in model_trials)
        direct = sum(t["direct_proposals"] for t in model_trials)
        distinct = {s["physics_sha256"] for t in trials for s in t["trace"] if s["evaluated"]}
        summary = guard.summary()
        summary.update(calls_this_run=guard.calls_used - initial_calls, calls_by_arm=calls)
        # The separate, transport-disabled numerical journal is not a trial.
        summary.pop("physical_measurements")
        report = canonical_normalize(dict(
            schema="v43.cross10.results.1", mode="mock" if mock_llm else "live",
            status="budget_exhausted" if pending else "complete", pending=pending,
            seed=SEED, eval_budget=EVAL_BUDGET, **registration(), budget=summary,
            implementation_sha256=protocol["implementation_sha256"], blind_isolation=True,
            completed_evaluations=sum(t["evaluated_designs"] for t in trials),
            distinct_test_measurements=len(distinct),
            screening_measurements=len(study.screening) * len(RECIPES),
            support_measurements=len(study.development) * len(RECIPES),
            qualification_sha256=study.grid_digest, screening=study.screening,
            cohort=[dict(case_record(s.case), qualification=s.receipt) for s in study.sites],
            development=[case_record(c) for c in study.development], prior=study.prior.audit(),
            prior_screening=screening,
            applicable_causal_card_hits=study.hits, applicable_causal_card_hit_rate=study.hits / len(TEST_IDS),
            applicable_causal_card_wilson_95=wilson(study.hits, len(TEST_IDS)),
            memory_parity_pairs=pairs, memory_parity_turns=turns,
            direct_proposals=direct, model_proposals=proposals,
            direct_proposal_rate=direct / proposals if proposals else None,
            summary=summarize(trials), contrasts=contrasts(trials), trials=trials))
        write_report(guard.directory / (NAME + "_results.json"), report)
        write_report(guard.directory / (NAME + "_report.md"), markdown(report))
        return report


def run(output_dir, *, max_api_calls=MAX_CALLS, mock_llm=True, model=None, workers=2,
        eval_budget=EVAL_BUDGET, seed=SEED):
    if (type(max_api_calls) is not int or max_api_calls < 0 or type(mock_llm) is not bool
            or type(workers) is not int or not 1 <= workers <= 4
            or type(eval_budget) is not int or eval_budget != EVAL_BUDGET
            or type(seed) is not int or seed != SEED):
        raise ValueError("Invalid budget, mode, worker count or pre-registered parameters")
    study = qualify(Path(output_dir), workers=workers)
    return run_study(study, output_dir, max_api_calls=max_api_calls, mock_llm=mock_llm, model=model)


def main(argv=None):
    parser = common_parser(__doc__, MAX_CALLS)
    parser.set_defaults(model=None)
    parser.add_argument("--eval-budget", type=int, choices=[EVAL_BUDGET], default=EVAL_BUDGET)
    parser.add_argument("--seed", type=int, choices=[SEED], default=SEED)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    started = perf_counter()
    report = run(**vars(parser.parse_args(argv)))
    budget = report["budget"]
    print(f"{report['status']} trials={len(report['trials'])} calls={budget['calls_used']} "
          f"new_calls={budget['calls_this_run']} http_attempts={budget['http_attempts']} "
          f"elapsed_s={perf_counter()-started:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
