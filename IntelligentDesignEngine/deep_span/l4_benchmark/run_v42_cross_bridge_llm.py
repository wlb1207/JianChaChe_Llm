"""Six-arm V4.2 pilot with matched local physics budgets and offline replay."""
from __future__ import annotations

if __name__ == "__main__" and not __package__:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "IntelligentDesignEngine.deep_span.l4_benchmark"

import random
from time import perf_counter

from ..l4_causal import canonical_normalize
from ..m2_core.active_mf_agent import T3_ACTIONS
from . import deterministic_baselines as baselines
from .llm_budget_guard import (BudgetExhaustedError, BudgetGuard, DEFAULT_MODEL, common_parser,
                               count_tokens, checked_json, implementation_digest, write_report)
from .v42.memory import Fold, SUPPORT, Training
from .v42.physics import PhysicsBook, cohort
from .v42.statistics import ARMS, SEED, contrasts, cross_markdown, summarize

NAME = "v42_cross_bridge_ablation"
MAX_CALLS = 160
SYSTEM = (
    "为单层轨行式桥梁检查车提出设计。只返回 JSON 对象，唯一字段 recipes 是指定数量的数组，"
    "每项是从原始设计出发的完整操作名数组。同一部位每项至多一个操作，不重复已测方案。"
    "净空、承载、稳定、界面、振动和制造性硬约束均不能放宽。先满足全部硬约束，再减重。"
    "记忆只提供同类机制。consider 可参考，avoid 为同失效模式的历史失败警示，context 是超出适用范围的历史信息。"
    "ABSTAIN_OOD 时不能凭外推判断安全，每个方案都必须重新进行物理校核。"
)

# An offline proposer and the blind replacement queue use the same legal vocabulary.
# No hidden score, case-specific solution, history of another arm or held-out label.
BRACE = ("web_topology_x_brace", "portal_stays_transverse_x", "stay_section_40x40x4",
         "sway_zones_all", "bottom_zones_all", "bottom_all", "sway_12")
LIGHT = ("root_140", "mid_100_4", "leg_100", "tie_80", "outer_120", "web_4")
QUEUE = (
    (*BRACE, *LIGHT),
    (*BRACE, *LIGHT, "framing_haunched_root", "root_depth_delta_180", "seat_10"),
    ("framing_fish_belly", "root_depth_delta_180", "web_topology_x_brace",
     "portal_stays_spatial_xz", "stay_section_40x40x4", "web_4", "root_140_5", "mid_140", "seat_25"),
    ("web_topology_k_brace", "root_140", "web_4", "leg_120", "seat_10", "tie_80"),
    ("root_180", "mid_140", "web_8", "leg_140", "seat_25"),
    *baselines.STARTS[1:], *baselines._fallbacks(),
)


def _mock(prompt):
    """A deterministic offline stub that can only read the same public prompt."""
    options = [list(baselines.combine(r)) for r in QUEUE]
    if "diagnosis" in prompt:
        context = prompt["diagnosis"]
        if {"rail", "seat"} & set(context["failures"]):
            options[0], options[1] = options[1], options[0]
        elif context["verified"]:
            options[0], options[2] = options[2], options[0]
        for card in reversed(prompt.get("memory", [])):
            if card["condition"]["use"] == "consider":
                action = card["intervention"]["action"]
                preferred = {"reduce_root_inertia": "root_140", "retune_root_and_web": "root_140_5",
                             "redistribute_web_stiffness": "web_topology_k_brace",
                             "restore_transverse_bracing": "portal_stays_transverse_x"}.get(action)
                if preferred:
                    options.sort(key=lambda r: preferred not in r)
        for card in prompt.get("memory", []):
            if card["condition"]["use"] == "avoid":
                action = card["intervention"]["action"]
                blocked = {"increase_root_inertia": "root_180", "reduce_root_inertia": "root_140",
                           "retune_root_and_web": "root_140_5", "redistribute_web_stiffness": "web_topology_k_brace",
                           "restore_transverse_bracing": "portal_stays_transverse_x"}.get(action)
                if blocked:
                    options.sort(key=lambda r: blocked in r)
    return dict(recipes=[r for r in options if r not in prompt.get("tested", [])][:prompt["count"]])


def _normalize(reply, count):
    if (type(reply) is not dict or set(reply) != {"recipes"}
            or not isinstance(reply["recipes"], list) or len(reply["recipes"]) != count):
        return None
    recipes = []
    for recipe in reply["recipes"]:
        if (not isinstance(recipe, list) or not 1 <= len(recipe) <= len(T3_ACTIONS)
                or any(type(k) is not str or k not in T3_ACTIONS for k in recipe)
                or len(baselines.combine(recipe)) != len(recipe)):
            recipes.append(None)
        else:
            recipes.append(list(baselines.combine(recipe)))
    return recipes if any(recipes) else None


def _diagnostic_card(candidate):
    row = candidate.row
    return dict(recipe=list(candidate.recipe), diagnosis=row["diagnosis"],
                **{k: row[k] for k in ("verified", "mass_kg", "failures", "ratios", "lambda_cr",
                                       "structure_min_mm", "truck_min_mm", "stress_mpa",
                                       "acc_y", "acc_z", "rail_kn", "seat_kn", "weld_angle_deg")})


def propose(guard, arm, case, turn, count, rows=(), fold=None, screen=None):
    spec = case.spec
    prompt = dict(geometry=dict(polyline=case.envelope.polyline, obstacles=case.envelope.obstacles,
                                rails_mm=spec.rails.positions, span_mm=spec.bridge.span),
                  rated_kn=spec.rated_capacity_kn, wind_pa=spec.bridge.work_pa, park_pa=spec.bridge.park_pa,
                  wheel_limit_kn=spec.bridge.wheel_kn, slope_pct=spec.bridge.slope,
                  initial=case.record()["initial_scheme"], count=count, allowed=sorted(T3_ACTIONS),
                  engineering_release=False)
    if rows:
        prompt.update(diagnosis=_diagnostic_card(rows[-1]), incumbent=_diagnostic_card(
                      min(rows, key=baselines.Candidate.rank)), tested=[list(c.recipe) for c in rows])
    if fold:
        prompt.update(memory=fold.memory, uncertainty_gate=screen["action"])
        # Length-match the complete feedback prompt too, even after paths diverge.
        # This tokenizer is public and deterministic. API usage is reported independently.
        target = 4096 + 128 * turn
        prompt["padding"] = ""
        missing = target - count_tokens(checked_json(prompt))
        if missing < 0:
            raise ValueError("Feedback exceeds the predeclared matched prompt size")
        prompt["padding"] = " ." * missing
        if count_tokens(checked_json(prompt)) != target:
            raise ValueError("Prompt length parity lost")
    return guard.call(arm, case.spec.name, turn, system=SYSTEM, prompt=prompt, mock=_mock,
                      normalize=lambda r: _normalize(r, count))


def _options(arm, rows, population, rng, slot):
    if slot < len(baselines.STARTS):
        yield baselines.STARTS[slot], "fixed_start"
    elif arm == "NSGA_II":
        for _ in range(60):
            recipe, _ = baselines._offspring(population, rng)
            yield recipe, "crossover_mutation"
    else:
        parent = min(rows, key=baselines.Candidate.rank)
        for edits in baselines._rule_moves(parent, slot - len(baselines.STARTS)):
            yield baselines.combine(parent.recipe, edits), "engineering_rule"


def run_trial(case, arm, budget, seed, guard, book, training):
    name = case.spec.name
    fold = Fold(guard.directory, training, case, arm, seed) if arm in ARMS[-2:] else None
    rng = random.Random(f"{seed}|{name}|{arm}")
    trace, rows, population = [], [], []
    seen, tried = set(), set()
    invalid = proposals = 0
    batch = None
    if arm == "SingleShot_LLM":
        # Commit the entire batch before even the common starting measurement.
        batch = propose(guard, arm, case, 0, budget-1)
    for slot in range(budget):
        def evaluate(recipe, source):
            if not recipe and slot:
                return None
            keys = baselines.combine(recipe)
            if keys in tried:
                return None
            tried.add(keys)
            result = book.evaluate(case, keys, seen, fold)
            if not result:
                return None
            row, screen = result
            seen.add(row["physics_sha256"])
            candidate = baselines.Candidate(slot, keys, row)
            trace.append(dict(slot=slot+1, source=source, recipe=list(keys), screen=screen,
                              **{k: row[k] for k in ("physics_sha256", "structural_graph_sha256", "states",
                                                     "verified", "failures", "mass_kg", "violation", "ratios",
                                                     "flags", "diagnosis", "engineering_release")}))
            return candidate

        child = None
        if not slot:
            child = evaluate((), "common_anchor")
        elif arm in ARMS[:2]:
            for recipe, source in _options(arm, rows, population, rng, slot):
                proposals += 1
                child = evaluate(recipe, source)
                if child:
                    break
                invalid += 1
        else:
            proposals += 1
            if arm == "SingleShot_LLM":
                recipe = batch[slot-1] if batch else None
            else:
                reply = propose(guard, arm, case, slot, 1, rows, fold, trace[-1]["screen"])
                recipe = reply[0] if reply else None
            child = evaluate(recipe, "proposal") if recipe else None
            if child is None:
                invalid += 1
        if child is None:
            # Rejected or duplicate proposals are accounted, and never grant a
            # bonus query. Use a precommitted queue independent of all outcomes.
            for alternative in QUEUE:
                child = evaluate(alternative, "blind_replacement")
                if child:
                    break
        if child is None:
            raise ValueError("Cannot fill the matched physical evaluation budget")
        rows.append(child)
        if arm == "NSGA_II":
            population = baselines._survive([*population, child])
    if len(seen) != budget:
        raise ValueError("Missing or duplicated physical evaluation")
    best = min(rows, key=baselines.Candidate.rank)
    selected = best.row
    first = next((r.index+1 for r in rows if r.row["verified"]), None)
    return canonical_normalize(dict(
        arm=arm, case_id=name, eval_budget=budget, feasible=selected["verified"], first_feasible=first,
        selected_slot=best.index+1, selected_mass_kg=selected["mass_kg"],
        best_mass_kg=selected["mass_kg"] if first else None,
        governing_safety_margin=1-max(selected["ratios"].values()) if first else None,
        governing_gate=max(selected["ratios"], key=selected["ratios"].get),
        proposals=proposals, invalid_actions=invalid, trace=trace,
        prompt_counts=guard.prompt_counts(arm, name),
        memory=fold.finish(rows) if fold else None, engineering_release=False))


def _check_parity(trials):
    cells = {(r["case_id"], r["arm"]): r for r in trials}
    pairs = 0
    for (case_id, arm), item in cells.items():
        if arm != "M_Causal":
            continue
        placebo = cells[case_id, "M_Shuffled"]
        real, control = item["memory"], placebo["memory"]
        if (any(real[key] != control[key] for key in ("card_count", "tokens", "bytes", "source_ids",
                                                       "source_physics_sha256", "permutation"))
                or real["memory_sha256"] == control["memory_sha256"]):
            raise ValueError("Unmatched causal memory")
        for trial in (item, placebo):
            expected = [(i, count_tokens(SYSTEM) + 4096 + 128*i) for i in range(1, trial["eval_budget"])]
            actual = [(p["turn"], p["protocol_tokens"]) for p in trial["prompt_counts"]]
            if expected != actual:
                raise ValueError("Unmatched feedback prompt")
        for i, j in enumerate(real["permutation"]):
            host = real["cards"][i]["condition"]
            source = real["cards"][j]
            if (host == source["condition"] or host != control["cards"][i]["condition"]
                    or source["intervention"] != control["cards"][i]["intervention"]):
                raise ValueError("Invalid control pairing")
        pairs += 1
    return pairs


def protocol_for(cases, seed, eval_budget):
    return dict(seed=seed, eval_budget=eval_budget, arms=ARMS,
                cohort=canonical_normalize([case.record() for case in cases]),
                system=SYSTEM, queue=QUEUE, support=SUPPORT, implementation_sha256=implementation_digest())


def run(output_dir, *, max_api_calls=MAX_CALLS, mock_llm=True, model=DEFAULT_MODEL, eval_budget=6, seed=SEED):
    if type(eval_budget) is not int or not 2 <= eval_budget <= 12 or seed < 0:
        raise ValueError("Expected 2–12 physical evaluations and a nonnegative seed")
    started = perf_counter()
    cases = cohort(seed)
    protocol = protocol_for(cases, seed, eval_budget)
    with BudgetGuard(output_dir, max_api_calls=min(MAX_CALLS, max_api_calls), model=model,
                     mock_llm=mock_llm, study=NAME, protocol=protocol) as guard:
        # The immutable calibration pool is separate from the 8 x 6 test cells.
        training = None
        book = PhysicsBook(guard)
        status = "complete"
        pending = None
        try:
            for case in cases:
                for arm in ARMS:
                    if (arm, case.spec.name) in guard.trials:
                        continue
                    if arm in ARMS[-2:] and training is None:
                        training = Training.measure(guard, cases)
                    result = run_trial(case, arm, eval_budget, seed, guard, book, training)
                    guard.complete(arm, case.spec.name, result)
                    print(f"{case.spec.name} {arm}: {eval_budget} evaluations, "
                          f"{guard.calls_used} cumulative calls", flush=True)
        except BudgetExhaustedError:
            status = "budget_exhausted"
            pending = dict(arm=arm, case_id=case.spec.name, calls=guard.prompt_counts(arm, case.spec.name),
                           engineering_release=False)
        trials = list(guard.trials.values())
        report = dict(schema="v42.cross_bridge.1", mode="mock" if mock_llm else "live",
                      status=status, pending=pending, seed=seed, eval_budget=eval_budget, cohort=protocol["cohort"],
                      implementation_sha256=protocol["implementation_sha256"],
                      budget=guard.summary(), completed_evaluations=sum(len(t["trace"]) for t in trials),
                      distinct_test_measurements=len(book.index), support_measurements=len(guard.measurements)-len(book.index),
                      memory_parity_pairs=_check_parity(trials), summary=summarize(trials),
                      bootstrap_seed=SEED, bootstrap_samples=20000, holm_family_size=20,
                      contrasts=contrasts(trials, eval_budget), trials=trials,
                      elapsed_s=round(perf_counter()-started, 3), engineering_release=False)
        write_report(guard.directory / (NAME + "_results.json"), report)
        write_report(guard.directory / (NAME + "_report.md"), cross_markdown(report))
        return report


def main(argv=None):
    parser = common_parser(__doc__, MAX_CALLS)
    parser.add_argument("--eval-budget", type=int, default=6)
    parser.add_argument("--seed", type=int, default=SEED)
    report = run(**vars(parser.parse_args(argv)))
    print(f"{report['status']} trials={len(report['trials'])} elapsed_s={report['elapsed_s']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
