"""Preregister, run and audit a prospective, budget-matched, paired study.

This namespace has its own code manifest. No historic trial, response cache,
preregistration or continuation is changed or consumed as a training example.
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from statistics import mean

from ... import l4_causal as causal
from .. import blind24_generator as gen
from ..analysis import exact_sign_flip
from ..causal_adapter import SubgraphActionGrammar as Grammar
from ..continuation import ORIGINAL
from ..deterministic_baselines import STARTS
from ..evaluation_book import seal, unseal, utc
from . import ARMS, BUDGETS
from .trial import run_trial

VERSION = "L4-MULTI-BUDGET-1"


def _manifest():
    files = gen.code_files()
    for path in Path(__file__).parent.glob("*.py"):
        files["l4_benchmark/multi_budget/" + path.name] = path
    return {name: causal.sha256_file(file) for name, file in files.items()}


def _cohort(cohort):
    cases = {c.spec.name: c for c in cohort}
    if not (1 <= len(cases) == len(cohort) <= 24):
        raise ValueError("Expected 1 to 24 distinct bridge cases")
    return {name: causal.sha256_canonical([case.envelope.record(), asdict(case.spec)])
            for name, case in sorted(cases.items())}


def _budgets(budgets):
    values = tuple(budgets)
    if (not values or any(type(v) is not int or v not in BUDGETS for v in values)
            or len(set(values)) != len(values)):
        raise ValueError("Expected distinct budgets from 6, 12, 24, 48")
    return values


def _hypotheses(budget):
    return [dict(contrast_id=f"B{budget}_{arm}_{metric}", arm_a=ARMS[-1], arm_b=arm,
                 metric=metric, family_group=family, direction="two_sided")
            for family, metric in (("primary", "solved"), ("secondary", "mass_kg"))
            for arm in ARMS[:-1]]


def _build(inputs, sealed_utc):
    hashes = _manifest()
    protocol = dict(inputs, historic_parent=ORIGINAL, starts=STARTS, arms=ARMS,
                    comparisons="LLM vs each baseline", endpoints=["solved", "selected mass including failures"],
                    inference="paired equal-order means within bridge, exact two-sided, Holm over entire sweep",
                    budget_unit="one proposal slot including invalid suggestions, duplicates and refusals",
                    engineering_release=False)
    orders = causal.generate_counterbalanced_orders(sorted(inputs["cases"]), seed=gen.ORDER_SEED)
    specs = {}
    for budget in _budgets(inputs["budgets"]):
        specs[str(budget)] = causal.seal_preregistration(
            spec_id=f"{VERSION}-{budget}", protocol_version=VERSION, arrival_orders=orders, arms=ARMS,
            hypothesis_family=_hypotheses(budget), budget_cap_per_bridge=budget,
            total_budget_cap=len(inputs["cases"]) * budget, code_hashes=hashes,
            action_grammar=Grammar.to_dict(), bridge_generator_spec=protocol,
            sealed_utc=sealed_utc, alpha_fwer=.05).to_dict()
    return seal(dict(schema=VERSION, inputs=inputs, specs=specs, sealed_utc=sealed_utc,
                     engineering_release=False))


def preregister_sweep(cohort, *, budgets=BUDGETS, adapter_sha256=None, sealed_utc=None):
    """Bind the public cohort, arms, adapter version, budgets, policy and endpoints before evaluation.

    For live work supply the SHA-256 of the external adapters and their public
    configuration (prompt, model version and decoding policy, never credentials).
    Absence is recorded as an unversioned offline study.
    """
    if adapter_sha256 is not None and (not isinstance(adapter_sha256, str) or len(adapter_sha256) != 64
                                       or any(c not in "0123456789abcdef" for c in adapter_sha256)):
        raise ValueError("Invalid adapter commitment")
    inputs = dict(cases=_cohort(tuple(cohort)), budgets=list(_budgets(budgets)),
                  adapter_sha256=adapter_sha256, offline_only=adapter_sha256 is None)
    return _build(inputs, sealed_utc or utc())


def verify_sweep(plan, *, cohort=None):
    """Regenerate the commitments and require the complete original family."""
    body = unseal(plan)
    inputs = body["inputs"]
    if cohort is not None and inputs["cases"] != _cohort(tuple(cohort)):
        raise causal.PreregistrationIntegrityError("Bridge or initial design drift")
    if _build(inputs, body["sealed_utc"]) != plan:
        raise causal.PreregistrationIntegrityError("Study, code, grammar or budget drift")
    return {int(b): causal.PreregistrationSpec(**s) for b, s in body["specs"].items()}


def _scheduler(spec):
    return causal.PrefixStreamScheduler(spec.arrival_orders, allowed_arms=ARMS)


def _prefix(scheduler, arm, order, name, index):
    prior = scheduler.completed_records(arm, order)
    digest = scheduler.assert_prefix_isolation(arm_id=arm, order_id=order, target_bridge_id=name,
                                                arrival_index=index, observed_records=prior)
    return scheduler.allowed_prefix(arm, order, index), digest


def _record(budget, arm, order, name, index, prefix, digest, chosen):
    row = chosen.row
    return causal.TrialOutcomeRecord(
        trial_id=f"{budget}/{arm}/{order}/{name}", bridge_id=name, order_id=order,
        arrival_index=index, arm_id=arm, backbone_id="default", seed=0,
        observed_prefix_bridge_ids=prefix, prefix_digest_sha256=digest, solved=row["verified"],
        primary_metric=float(row["verified"]), metrics={k: row[k] for k in
            ("mass_kg", "violation", "lambda_cr", "margin_1pct")}, budget_used=budget,
        verified_zero_clash=row["zero_clash"])


def run_budget_sweep(cohort, evaluator, *, llm_proposer, budgets=BUDGETS, plan=None, adapter_sha256=None):
    """Only the injected callbacks can propose LLM moves or evaluate a design.

    evaluator(case, recipe) returns a measurement or None for a geometry refusal.
    llm_proposer(context) returns an operator sequence or a mapping with
    operators and optional parent_index. Each call is independent and stateless.
    """
    if not callable(llm_proposer) or not callable(evaluator):
        raise TypeError("Supply explicit llm_proposer and evaluator callables")
    cohort, budgets = tuple(cohort), _budgets(budgets)
    if plan is None:
        plan = preregister_sweep(cohort, budgets=budgets, adapter_sha256=adapter_sha256)
    specs = verify_sweep(plan, cohort=cohort)
    if (tuple(plan["inputs"]["budgets"]) != budgets or adapter_sha256 != plan["inputs"]["adapter_sha256"]):
        raise causal.PreregistrationIntegrityError("Budget or adapter differs from sealed plan")
    cases = {c.spec.name: c for c in cohort}
    trials = []
    for budget in budgets:
        spec = specs[budget]
        scheduler = _scheduler(spec)
        for order in spec.arrival_orders:
            for arm in ARMS:
                # Independent memories, even for the same arm at a different budget.
                graph = (causal.CausalSkillGraph(breaker=causal.NegativeTransferBreaker())
                         if arm in ARMS[2:] else None)
                while (target := scheduler.next_bridge(arm, order)) is not None:
                    index, name = target
                    prefix, digest = _prefix(scheduler, arm, order, name, index)
                    if graph is not None and any(card.arrival_index >= index or
                            prefix[card.arrival_index] != card.source_bridge_id for card in graph.cards):
                        raise causal.PrefixLeakageError("Foreign recommendation")
                    case = cases[name]
                    chosen, trace, finish = run_trial(case, budget, arm, index, graph, evaluator, llm_proposer)
                    record = _record(budget, arm, order, name, index, prefix, digest, chosen)
                    scheduler.record_completion(record)
                    # A bridge may be promoted only *after* its completion was accepted.
                    trials.append(seal(dict(trial=record.to_dict(), candidates=trace, selected=chosen.index,
                                            memory=finish(), engineering_release=False)))
    if _cohort(cohort) != plan["inputs"]["cases"]:
        raise causal.PreregistrationIntegrityError("Evaluator mutated a bridge")
    stats = analyze_sweep(plan, trials)
    return seal(dict(schema=VERSION, plan=plan, trials=trials, analysis=stats, engineering_release=False))


def _audit_trial(log, records, spec):
    from ..deterministic_baselines import Candidate, combine

    body = unseal(log)
    r = causal.TrialOutcomeRecord(**body["trial"])
    trace = body["candidates"]
    key = r.arm_id, r.order_id, r.bridge_id
    if key in records:
        raise causal.PseudoreplicationError("Repeated trial for the same bridge, arm and order")
    if (r.seed != 0 or r.backbone_id != "default" or r.budget_used != spec.budget_cap_per_bridge
            or len(trace) != r.budget_used or r.trial_id != f"{r.budget_used}/" + "/".join(key)):
        raise ValueError("Unmatched budget or trial identity")
    measured = []
    for slot, item in enumerate(trace):
        if (item["slot"] != slot or item["proposer_called"] is not (r.arm_id == ARMS[-1] and slot >= len(STARTS))
                or any(p not in range(slot) or "outcome" not in trace[p] for p in item["parents"])):
            raise causal.PrefixLeakageError("Unobserved parent or invalid slot")
        if slot < len(STARTS) and (item["kind"] != "fixed_start" or
                                   item["recipe"] != list(combine(STARTS[slot]))):
            raise ValueError("Unmatched initial recipe")
        if item["status"] == "measured":
            if not item["evaluator_called"] or "outcome" not in item:
                raise ValueError("Missing measurement")
            measured.append(Candidate(slot, tuple(item["recipe"]), item["outcome"]))
        elif ("outcome" in item or item["status"] not in
                {"geometry_refusal", "duplicate_physics", "adapter_error", "invalid_proposal", "duplicate_proposal"}):
            raise ValueError("Invalid refusal")
    if not measured or len({m.row["physics_sha256"] for m in measured}) != len(measured):
        raise ValueError("Missing or duplicate design evidence")
    best = min(measured, key=Candidate.rank)
    if (body["selected"] != best.index or r != _record(r.budget_used, *key, r.arrival_index,
            r.observed_prefix_bridge_ids, r.prefix_digest_sha256, best)):
        raise ValueError("Unverified selection or mismatched endpoint")
    records[key] = r


def analyze_sweep(plan, trials):
    """One sign per *bridge*. Repeated orders and budgets do not inflate N."""
    specs = verify_sweep(plan)
    groups = {b: {} for b in specs}
    for log in trials:
        b = log["trial"]["budget_used"]
        if b not in specs:
            raise causal.PreregistrationIntegrityError("Unregistered budget")
        _audit_trial(log, groups[b], specs[b])
    ids = sorted(plan["inputs"]["cases"])
    contrasts = []
    for budget in plan["inputs"]["budgets"]:
        spec, stream = specs[budget], groups[budget]
        orders = spec.arrival_orders
        if set(stream) != {(a, o, x) for a in ARMS for o in orders for x in ids}:
            raise causal.PseudoreplicationError("Incomplete bridge by arm by order pairs")
        causal.verify_preregistration_integrity(spec, trials=list(stream.values()))
        scheduler = _scheduler(spec)
        for order, sites in orders.items():
            for arm in ARMS:
                for i, name in enumerate(sites):
                    row = stream[arm, order, name]
                    if _prefix(scheduler, arm, order, name, i) != (row.observed_prefix_bridge_ids,
                                                                    row.prefix_digest_sha256):
                        raise causal.PrefixLeakageError("Recorded prefix differs from the completed stream")
                    scheduler.record_completion(row)
        for h in spec.hypothesis_family:
            metric = h["metric"]
            deltas = [mean(stream[h["arm_a"], o, x].metrics[metric] -
                           stream[h["arm_b"], o, x].metrics[metric] for o in orders) for x in ids]
            test = exact_sign_flip(deltas)
            contrasts.append(dict(h, budget=budget, bridge_ids=ids, bridge_deltas=deltas,
                                  n_independent_bridges=len(ids), n_raw_trial_pairs=len(ids)*len(orders),
                                  mean_delta=mean(deltas), p_value_raw=test["p_value"],
                                  permutation_method=test["method"], n_permutations=test["n_permutations"],
                                  extreme_count=test["extreme_count"], engineering_release=False))
    adjusted = causal.holm_bonferroni([c["p_value_raw"] for c in contrasts])
    for c, p in zip(contrasts, adjusted, strict=True):
        c.update(p_value_holm=p, significant_holm=p <= .05)
    return dict(contrasts=contrasts, n_orders=3, n_independent_bridges=len(ids), n_trials=len(trials),
                alpha_fwer=.05, holm_scope="all budgets, baselines and endpoints jointly",
                pseudoreplication_guard_verified=True, engineering_release=False)
