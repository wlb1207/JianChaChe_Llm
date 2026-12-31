"""Budgeted controller protocol. A rejected model action has no physics or mass."""
from __future__ import annotations

import random

from ... import l4_causal as causal
from .. import deterministic_baselines as baselines
from ..llm_budget_guard import checked_json, count_tokens, digest
from . import ARMS, EVAL_BUDGET, SEED
from .actions import ACTIONS, ANCHOR, RECIPES, normalize
from .proposal import SYSTEM, evolutionary, mock_proposal, prompt_for, strong_rule

CALLS_PER_CASE = dict(zip(ARMS, (0, 0, 1, 3, 3, 3), strict=True))
TRACE_FIELDS = ("action_id", "physics_sha256", "structural_graph_sha256", "states", "verified",
                "hard_gates_passed", "failures", "mass_kg", "violation", "ratios", "flags",
                "diagnosis", "engineering_release")


def run_trial(case, arm, read, guard, *, deck=None, screens=None):
    """The lookup is invoked only after the controller commits an unused action ID."""
    if (arm not in ARMS or (deck is None) != (screens is None)
            or (arm in ARMS[-2:]) != (deck is not None)):
        raise ValueError("Invalid experimental treatment")
    name = case.spec.name
    rng = random.Random(f"{SEED}|{name}|{arm}")
    memory = None
    if deck is not None:
        real, control, audit = deck
        cards = real if arm == "M_Causal" else control
        memory = dict(audit, cards=cards, memory_sha256=digest(cards))
    trace, history, candidates, population = [], [], [], []
    seen = set()
    legal = list(ACTIONS)
    slots = 2 if arm == "SingleShot_LLM" else EVAL_BUDGET
    for slot in range(1, slots + 1):
        parents = []
        if slot == 1:
            key, source = ANCHOR, "shared_baseline"
        elif arm == "Strong_Rule":
            key, source = strong_rule(candidates, legal), "engineering_rule"
        elif arm == "NSGA_II":
            key, parents = evolutionary(population, legal, rng)
            source = "crossover_mutation" if parents else "random_seed"
        else:
            turn = slot - 1
            prompt = prompt_for(case, candidates[-1].row, history, legal,
                                memory=memory["cards"] if memory else None, screens=screens)
            key = guard.call(arm, name, turn, system=SYSTEM, prompt=prompt,
                             mock=mock_proposal, normalize=lambda obj: normalize(obj, legal))
            if key is None:
                status = guard.calls[arm, name, turn]["status"]
                trace.append(dict(slot=slot, source=status, invalid_action=True, action_id=None,
                                  evaluated=False, mass_kg=None, hard_gates_passed=None,
                                  engineering_release=False))
                history.append(dict(slot=slot, invalid_action=True))
                continue
            source = "direct_model"
        if slot > 1:
            legal.remove(key)
        row = read(key)
        if (row["action_id"] != key or row["bridge_id"] != name or row["physics_sha256"] in seen
                or row["engineering_release"] is not False or row["verified"] is not row["hard_gates_passed"]
                or (slot == 1 and row["verified"])):
            raise causal.PrefixLeakageError("Foreign, repeated or ineligible response")
        seen.add(row["physics_sha256"])
        child = baselines.Candidate(slot, RECIPES[key], row)
        candidates.append(child)
        if arm == "NSGA_II":
            population = baselines._survive([*population, child])
        screen = dict(screens[key], measured_feasible=row["verified"]) if screens and slot > 1 else None
        trace.append(dict(slot=slot, source=source, invalid_action=False, evaluated=True,
                          parents=parents, recipe=RECIPES[key], screen=screen,
                          **{k: row[k] for k in TRACE_FIELDS}))
        history.append(dict(slot=slot, action_id=key, failures=row["failures"], mass_kg=row["mass_kg"],
                            violation=row["violation"], hard_gates_passed=row["hard_gates_passed"]))

    # A baseline can never be selected on behalf of a model. Even if all
    # direct proposals worsened the violation, preserve their signed effect.
    repairs = candidates[1:]
    best = min(repairs, key=baselines.Candidate.rank, default=None)
    first = next((c.index for c in repairs if c.row["hard_gates_passed"]), None)
    mass = best.row["mass_kg"] if best else None
    reduction = candidates[0].row["violation"] - best.row["violation"] if best else 0.
    counts = guard.prompt_counts(arm, name)
    if len(counts) != CALLS_PER_CASE[arm]:
        raise ValueError("Unexpected calls in trial")
    if memory:
        counts = [dict(p, card_count=memory["card_count"], memory_tokens=memory["tokens"]) for p in counts]
    return causal.canonical_normalize(dict(
        arm=arm, case_id=name, eval_budget=EVAL_BUDGET, slots_used=slots,
        evaluated_designs=len(candidates), proposals=slots - 1, direct_proposals=len(repairs),
        invalid_actions=slots - len(candidates), direct_proposal_rate=len(repairs) / (slots - 1),
        feasible=first is not None, first_feasible=first, capped_evals_to_feasible=first or EVAL_BUDGET + 1,
        selected_slot=best.index if best else None, selected_mass_kg=mass,
        feasible_mass_kg=mass if first else None, violation_reduction=reduction, trace=trace,
        prompt_counts=counts, memory=memory, engineering_release=False))


def check_parity(trials):
    pairs = turns = 0
    shuffled = {t["case_id"]: t for t in trials if t["arm"] == "M_Shuffled"}
    for trial in trials:
        if trial["arm"] != "M_Causal":
            continue
        control = shuffled[trial["case_id"]]
        a, b = trial["memory"], control["memory"]
        if any(a[k] != b[k] for k in ("source_ids", "source_physics_sha256", "card_count", "tokens",
                                       "bytes", "positive_count", "avoidance_count", "permutation",
                                       "eligible", "displayed_positive", "avoidance_warnings")):
            raise ValueError("Unmatched memory evidence")
        n = a["card_count"]
        if (not n or sorted(a["permutation"]) != list(range(n))
                or a["memory_sha256"] == b["memory_sha256"]):
            raise ValueError("Missing or unchanged permutation")
        for item in (a, b):
            if (len(item["cards"]) != n or item["blind_isolation"] is not True or item["persisted"]
                    or len(checked_json(item["cards"]).encode()) != a["bytes"]
                    or count_tokens(checked_json(item["cards"])) != a["tokens"]
                    or digest(item["cards"]) != item["memory_sha256"]):
                raise ValueError("Unsealed or mismatched card deck")
        for i, j in enumerate(a["permutation"]):
            host, donor, placebo = a["cards"][i], a["cards"][j], b["cards"][i]
            if (host["condition"] != placebo["condition"]
                    or host["condition"]["mode"] == donor["condition"]["mode"]
                    or host["intervention"]["mechanism"] == donor["intervention"]["mechanism"]
                    or donor["intervention"] != placebo["intervention"]):
                raise ValueError("Unbroken causal linkage")
        if len(trial["prompt_counts"]) != EVAL_BUDGET - 1:
            raise ValueError("Missing matched turns")
        for i, (p, q) in enumerate(zip(trial["prompt_counts"], control["prompt_counts"], strict=True), 1):
            if (p["turn"] != i or q["turn"] != i or p["protocol_tokens"] != q["protocol_tokens"]
                    or p["card_count"] != n or q["card_count"] != n
                    or p["memory_tokens"] != a["tokens"] or q["memory_tokens"] != b["tokens"]):
                raise ValueError("Unmatched prompt turn")
            turns += 1
        pairs += 1
    return pairs, turns
