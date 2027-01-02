"""Prefix-only intervention learning and matched association controls.

A joint before/after observation identifies the *joint* change, not all of its
leave-one-out effects. Prefer within-trial measured counterfactuals. Otherwise
condition independent effect priors on the observed sum and explicitly mark
the atomic estimates. No uncharged solver queries or future outcomes.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, is_dataclass
from math import isfinite
import random

import numpy as np
from scipy.optimize import linear_sum_assignment

from ..l4_benchmark.llm_budget_guard import canonical, checked_json, count_tokens, digest
from .cohort15 import DEV_IDS, TEST_IDS
from .objectives_intent import INTENT_AXES, intent_utility, resolve_intent

# Each signed delta is after minus before, in the solver's original units.
CHANNELS = {
    "FRF_Z": "acc_z", "FRF_Y": "acc_y", "f_walk": "f1_walk_hz", "rail_min": "rail_kn",
    "seat_min": "seat_kn", "deflection": "live_arm_ratio", "bay": "live_bay_ratio",
    "strength": "peak_util", "stress": "stress_mpa", "lambda_cr": "lambda_cr",
    "mass_kg": "mass_kg", "obstacle_margin": "obstacle_margin_mm", "wheel": "wheel_kn",
    "cost_rmb": "cost_rmb", "fab_hours": "fab_hours", "safety_reserve": "safety_reserve",
    "clearance_reserve": "clearance_reserve_mm",
}
TARGET = dict(walking_floor="f_walk", rail="rail_min", seat="seat_min", arm="deflection",
              buckling="lambda_cr", obstacle_clash="obstacle_margin")
LARGER_BETTER = {"f_walk", "rail_min", "seat_min", "lambda_cr", "obstacle_margin",
                 "safety_reserve", "clearance_reserve"}


def _context(row):
    span = row["span_mm"]
    return dict(span_band="lt30" if span < 30000 else "30to40" if span < 40000 else "ge40",
                rail_count=row.get("rail_count"))


def _gain(channel, delta):
    return delta if channel in LARGER_BETTER else -delta


def attribution_summary(events):
    counts = {}
    for event in events:
        for part in event["atomic_attributions"]:
            method = part["method"]
            counts[method] = counts.get(method, 0) + 1
    total = sum(counts.values())
    direct = sum(n for k, n in counts.items() if k in (
        "measured_single", "measured_leave_one_out", "measured_single_control"))
    return dict(attribution_counts=counts, direct_counterfactual_count=direct,
                attribution_count=total, direct_counterfactual_share=direct/total if total else None)


def measured_controls(case, parent, treatment, ops, history, cache, *, budget):
    """Run a bounded intervention study after all decisions for this bridge.

    A control is either the whole edit minus one assignment or just that
    assignment on the original parent. It never becomes a competitor or a
    GP observation. Budget is charged per submitted graph, even for cache hits.
    """
    from . import dual_loop as loop

    if type(budget) is not int or not 0 <= budget <= 8:
        raise ValueError("Invalid counterfactual budget")
    g, before = parent
    changed, after = treatment
    refs = loop._measured_counterfactuals(g, changed, ops, history) if len(ops) > 1 else {}
    singles, comparisons = {}, {}
    candidates = {}
    if len(ops) > 1:
        for op in ops:
            if op.field in refs:
                continue
            others = tuple(a for a in ops if a.field != op.field)
            for method, actions in (("leave_one_out", others), ("single", (op,))):
                candidates.setdefault(tuple(actions), []).append((method, op.field))

    # A two-edit treatment needs only two solves to observe both directions.
    # Try leave-one-out first, prioritizing the context of the measured repair.
    observed = dict(history)
    submitted, requested = [], set()
    for actions, labels in sorted(candidates.items(), key=lambda entry: -len(entry[0])):
        if len(submitted) >= budget:
            break
        if not any(field not in requested for _, field in labels):
            continue
        checked = loop.preflight(g, loop.GraphEditProgram(actions), case.obstacles,
                                 corrosion_env=getattr(case, "corrosion_env", "inland"))
        if checked is None or checked.graph in (g, changed):
            continue
        control = checked.graph
        if control in observed:
            comparisons[control] = (labels, observed[control])
        else:
            submitted.append((control, labels))
        requested.update(field for _, field in labels)
    if submitted:
        raw = cache.measure_many(((case, graph) for graph, _ in submitted), allow_rejected=True)
        for (graph, labels), measurement in zip(submitted, raw, strict=True):
            if isinstance(measurement, dict):
                comparisons[graph] = (labels, loop.metrics(case, graph, measurement))
    receipts = []
    for graph, (labels, row) in comparisons.items():
        if row["physics_sha256"] in (before["physics_sha256"], after["physics_sha256"]):
            continue
        for method, field in labels:
            (refs if method == "leave_one_out" else singles)[field] = row
        receipts.append(dict(comparisons=labels, metrics=row, cached_in_trial=graph in observed,
                             engineering_release=False))
    return refs, singles, dict(submitted=len(submitted), budget=budget, controls=receipts,
                               engineering_release=False)


def _card_delta(values):
    return {k: round(v, 6) for k, v in values.items()}


def _responses(row):
    values = {k: float(row[f]) if f != "obstacle_margin_mm" or row.get(f) is not None else 0.
              for k, f in CHANNELS.items()}
    if not all(map(isfinite, values.values())):
        raise ValueError("Non-finite response")
    return values


def metric_delta(before, after):
    a, b = _responses(before), _responses(after)
    return {key: b[key]-a[key] for key in CHANNELS}


def atom(op):
    data = asdict(op) if is_dataclass(op) else op
    return {k: data[k] for k in ("layer", "field", "value")}


def cluster(op):
    return f"{op['layer']}.{op['field']}={canonical(op['value'])}"


@dataclass(frozen=True)
class CardDeck:
    cards: tuple
    permutation: tuple
    engineering_release: bool = False

    def __post_init__(self):
        if self.engineering_release is not False:
            raise ValueError("Memory is research evidence only")

    @property
    def card_count(self):
        return len(self.cards)

    @property
    def tokens(self):
        return count_tokens(checked_json(self.cards))

    @property
    def byte_count(self):
        return len(checked_json(self.cards).encode())

    def shuffled_view(self, seed):
        """Break associations within card type. Never turn a warning into a recommendation."""
        n = len(self.cards)
        if n < 2:
            return self
        rng = random.Random(seed)
        cost = np.empty((n, n))
        # Section tuples become arrays on JSON readback. Compare the same
        # representation we use for clustering and ledger signatures.
        operations = [canonical(c["intervention"]["op"]) for c in self.cards]
        for i, host in enumerate(self.cards):
            for j, donor in enumerate(self.cards):
                same_mode = host["condition"]["failure"] == donor["condition"]["failure"]
                same_op = operations[i] == operations[j]
                same_use = host["condition"]["use"] == donor["condition"]["use"]
                # First move the intervention to another failure, then
                # maximize different operators among those assignments.
                cost[i, j] = ((i == j)*(n+1)**3 + (n+1)*same_mode + same_op + rng.random()/(n+1)
                              if same_use else np.inf)
        _, indexes = linear_sum_assignment(cost)
        order = tuple(map(int, indexes))
        cards = tuple(dict(condition=host["condition"], intervention=self.cards[j]["intervention"])
                      for host, j in zip(self.cards, order, strict=True))
        view = CardDeck(deepcopy(cards), order)
        if (view.tokens, view.byte_count) != (self.tokens, self.byte_count):
            raise ValueError("Placebo length mismatch")
        return view


def _balanced(cards, size):
    """Reserve at least half the deck for other conditions when possible.

    A list of only one failure label cannot support a meaningful placebo.
    Preserve the confidence ordering within each failure and fall back to
    the available history if the development prefix is too sparse.
    """
    cap = max(1, size//2)
    chosen, modes, operators = [], {}, {}
    for constrain_op, constrain_mode in ((True, True), (False, True), (False, False)):
        for i, card in enumerate(cards):
            if len(chosen) >= size:
                break
            mode = card["condition"]["failure"]
            operator = canonical(card["intervention"]["op"])
            if (i in chosen or constrain_op and operators.get(operator, 0) >= cap
                    or constrain_mode and modes.get(mode, 0) >= cap):
                continue
            chosen.append(i)
            modes[mode] = modes.get(mode, 0)+1
            operators[operator] = operators.get(operator, 0)+1
    return [cards[i] for i in sorted(chosen)]


class OnlineCausalEvolutionEngine:
    """Beta evidence on failure → atomic assignment, with a signed EMA effect vector."""

    def __init__(self, *, intent=None, test_ids=TEST_IDS):
        self.intent = resolve_intent(intent)
        self.test_ids = tuple(test_ids)
        if len(set(self.test_ids)) != len(self.test_ids) or set(self.test_ids).intersection(DEV_IDS):
            raise ValueError("Overlapping development and transfer sets")
        self.edges = {}
        self.anti_patterns = []
        self.effects = {}
        self.transitions = []
        self.learning_curve = []
        self.source_ids = []
        self._seen = set()

    @property
    def active_causal_edges(self):
        return sum(e["positive_support"] > 0 for e in self.edges.values())

    @property
    def anti_pattern_count(self):
        return len(self.anti_patterns)

    @property
    def direct_counterfactual_share(self):
        return attribution_summary(self.transitions)["direct_counterfactual_share"]

    def _attribute(self, before, after, ops, counterfactuals, single_controls):
        total = metric_delta(before, after)
        items, unknown = [], []
        for op in ops:
            reference = before if len(ops) == 1 else counterfactuals.get(op["field"])
            single = single_controls.get(op["field"]) if reference is None else None
            key = cluster(op)
            if reference is not None or single is not None:
                control = reference if reference is not None else single
                if (control["bridge_id"] != before["bridge_id"]
                        or control["physics_sha256"] == after["physics_sha256"]
                        or len(ops) > 1 and control["physics_sha256"] == before["physics_sha256"]
                        or control.get("envelope_sha256") != before.get("envelope_sha256")
                        or control.get("engineering_release", False) is not False):
                    raise ValueError("Foreign counterfactual")
                start, end = (before, single) if single is not None else (reference, after)
                method = ("measured_single" if len(ops) == 1 else
                          "measured_single_control" if single is not None else "measured_leave_one_out")
                item = dict(op=op, method=method, reference_sha256=control["physics_sha256"],
                            evidence=1., without_op=_responses(start), delta=metric_delta(start, end),
                            comparison_before_sha256=start["physics_sha256"],
                            comparison_after_sha256=end["physics_sha256"])
            else:
                prior = self.effects.get(key, {})
                item = dict(op=op, method="conditional_additive_estimate", reference_sha256=None,
                            evidence=1/len(ops), delta=prior.get("mean", {}).copy())
                unknown.append((item, 1/(1+prior.get("weight", 0))))
            items.append(item)
        # For independent normal priors conditional on their sum, the residual
        # is shared in proportion to prior variance. Measured effects are fixed.
        for channel, measured in total.items():
            residual = measured - sum(part["delta"].get(channel, 0.) for part in items)
            variance = sum(v for _, v in unknown)
            for part, v in unknown:
                part["delta"][channel] = part["delta"].get(channel, 0.) + v/variance*residual
        observed = _responses(after)
        for part, _ in unknown:
            part["without_op"] = {k: observed[k]-v for k, v in part["delta"].items()}
        return total, items

    def update(self, before_metrics, after_metrics, applied_ops, *, counterfactuals=None,
               single_controls=None, intent=None):
        before, after = before_metrics, after_metrics
        bid = before["bridge_id"]
        ops = [atom(op) for op in applied_ops]
        key = (bid, before["physics_sha256"], after["physics_sha256"])
        if (not ops or after["bridge_id"] != bid or key[1] == key[2] or key in self._seen
                or before.get("envelope_sha256") != after.get("envelope_sha256")
                or len({op["field"] for op in ops}) != len(ops)
                or any(m.get("engineering_release", False) is not False for m in (before, after))):
            raise ValueError("Repeated, foreign or invalid intervention")
        if bid in self.test_ids:
            idx = self.test_ids.index(bid)
            if idx != len(self.learning_curve):
                raise ValueError("Test bridge arrived outside its prefix")
        elif bid not in DEV_IDS or self.learning_curve or any(i in self.test_ids for i in self.source_ids):
            raise ValueError("Only development bridges may warm-start learning")
        references, singles = counterfactuals or {}, single_controls or {}
        total, parts = self._attribute(before, after, ops, references, singles)
        profile = self.intent if intent is None else resolve_intent(intent)
        baseline = before.get("intent_baseline", before)
        loss = intent_utility(after, baseline, profile) - intent_utility(before, baseline, profile)
        for part in parts:
            projection = {CHANNELS[k]: baseline[CHANNELS[k]] + part["delta"][k] for k in INTENT_AXES}
            part["intent_utility_delta"] = intent_utility(projection, baseline, profile)
        failures, remaining = set(before["failures"]), set(after["failures"])
        targets = sorted(failures) if failures else ["intent_utility"]
        new_failures = remaining - failures
        # The second layer is comparable only inside the admissible space.
        regressions = set(new_failures)
        if not failures and not remaining and loss > 1.e-8:
            regressions.add("intent_utility")
        boundaries = []
        context = _context(before)
        for mode in sorted(regressions):
            warning = "secondary_failure" if mode in new_failures else mode + "_regression"
            boundary = dict(bridge_id=bid, failure=mode, warnings=[warning], ops=ops, delta=total,
                            context=context, before_failures=sorted(failures), introduced=sorted(new_failures),
                            intent=profile.name, intent_utility_delta=loss,
                            physics_sha256=key[2], engineering_release=False)
            self.anti_patterns.append(boundary)
            boundaries.append(boundary)
        for target in targets:
            fixed = (not remaining and loss < -1.e-8) if target == "intent_utility" else target not in remaining
            channel = TARGET.get(target, target)
            for part in parts:
                op, evidence = part["op"], part["evidence"]
                edge_key = (target, cluster(op))
                edge = self.edges.setdefault(edge_key, dict(
                    failure=target, op=op, support=0, positive_support=0, direct_support=0,
                    alpha=1., beta=1., ema_delta=0., sources=[]))
                change = (part["intent_utility_delta"] if target == "intent_utility"
                          else part["delta"].get(channel, 0.))
                gain = _gain(channel, change)
                helpful = (gain > 1e-9 and _gain(channel, total[channel]) > 1e-9
                           if channel in total else fixed)
                if target == "intent_utility":
                    helpful = fixed and change < -1.e-8
                positive = helpful and target not in regressions
                edge["support"] += 1
                edge["positive_support"] += int(positive)
                edge["direct_support"] += int(evidence == 1.)
                edge["alpha" if positive else "beta"] += evidence * (1. if fixed or not positive else .5)
                edge["confidence"] = edge["alpha"] / (edge["alpha"] + edge["beta"])
                edge["ema_delta"] += (1. if edge["support"] == 1 else .35)*(change-edge["ema_delta"])
                edge["weight"] = edge["confidence"] * edge["positive_support"]/edge["support"]
                if positive:
                    # Show an actual, coherent before/after vector. A joint
                    # observation never becomes a measured atomic effect.
                    direct = part["reference_sha256"] is not None
                    if direct or "example" not in edge or edge["example"]["method"] == "measured_joint":
                        reference = references[op["field"]] if part["method"] == "measured_leave_one_out" else before
                        outcome = singles[op["field"]] if part["method"] == "measured_single_control" else after
                        sample = dict(method=part["method"] if direct else "measured_joint",
                                      delta=_card_delta(part["delta"] if direct else total),
                                      intent_utility_delta=part["intent_utility_delta"] if direct else loss,
                                      context=_context(reference),
                                      introduced=sorted(set(outcome["failures"]) - set(reference["failures"])))
                        if not direct:
                            sample.update(joint_fields=[item["field"] for item in ops],
                                          estimated_delta=_card_delta(part["delta"]))
                        edge["example"] = sample
                if bid not in edge["sources"]:
                    edge["sources"].append(bid)
        for part in parts:
            prior = self.effects.setdefault(cluster(part["op"]), dict(weight=0., mean={}))
            weight = part["evidence"]
            rate = weight/(weight + prior["weight"])
            for k, v in part["delta"].items():
                old = prior["mean"].get(k, 0.)
                prior["mean"][k] = old + rate*(v-old)
            prior["weight"] += weight
        # Measured leave-one-out effects can overlap in the presence of
        # interaction. Retain the residual instead of silently rescaling them.
        residual = {k: v-sum(p["delta"][k] for p in parts) for k, v in total.items()}
        event = dict(bridge_id=bid, before_sha256=key[1], after_sha256=key[2],
                     interaction_residual=residual, obstacle_present=before.get("obstacle_margin_mm") is not None,
                     delta=total, atomic_attributions=parts, targets=targets, boundaries=boundaries,
                     intent=asdict(profile), intent_utility_delta=loss,
                     engineering_release=False)
        event.update(attribution_summary((event,)))
        self._seen.add(key)
        if bid not in self.source_ids:
            self.source_ids.append(bid)
        self.transitions.append(event)
        return event

    def view(self, failures=(), *, limit=8):
        """Reserve warning space, then rank by applicability, confidence and support."""
        if type(limit) is not int or limit < 0:
            raise ValueError("Card limit must be a nonnegative integer")
        positives, warnings = [], []
        for key, edge in sorted(self.edges.items()):
            if edge["positive_support"]:
                positives.append(dict(
                    condition=dict(failure=key[0], channel=TARGET.get(key[0], key[0]),
                                   weight=round(edge["weight"], 5), confidence=round(edge["confidence"], 5),
                                   support=edge["support"], direct=edge["direct_support"], use="consider"),
                    intervention=dict(op=edge["op"], **edge["example"])))
        for item in reversed(self.anti_patterns):
            warnings.append(dict(
                condition=dict(failure=item["failure"], use="avoid", warnings=item["warnings"],
                               before_failures=item["before_failures"], context=item["context"]),
                intervention=dict(op=item["ops"], delta=_card_delta(item["delta"]))))
        positives.sort(key=lambda c: (c["condition"]["failure"] not in failures,
                                      -c["condition"]["weight"], -c["condition"]["support"]))
        warnings.sort(key=lambda c: c["condition"]["failure"] not in failures)
        count = min(len(warnings), max(min(len(warnings), 2, limit//2), limit-len(positives)))
        cards = deepcopy(_balanced(positives, min(limit-count, len(positives))) + _balanced(warnings, count))
        return CardDeck(tuple(cards), tuple(range(len(cards))))

    def shuffled_view(self, seed, failures=(), *, limit=8):
        return self.view(failures, limit=limit).shuffled_view(seed)

    def snapshot(self, bridge_idx, *, steps_to_feasible, best_feasible_mass_kg,
                 inner_loop_triggers, outer_loop_triggers):
        if bridge_idx != len(self.learning_curve)+1 or not 1 <= bridge_idx <= len(self.test_ids):
            raise ValueError("Snapshots must follow the fixed test order")
        row = dict(bridge_idx=bridge_idx, bridge_id=self.test_ids[bridge_idx-1],
                   active_causal_edges=self.active_causal_edges, anti_pattern_count=self.anti_pattern_count,
                   steps_to_feasible=steps_to_feasible, best_feasible_mass_kg=best_feasible_mass_kg,
                   inner_loop_triggers=inner_loop_triggers, outer_loop_triggers=outer_loop_triggers,
                   transitions=len(self.transitions), engineering_release=False)
        self.learning_curve.append(row)
        return row

    def export(self):
        data = dict(edges=[v for _, v in sorted(self.edges.items())], anti_patterns=self.anti_patterns,
                    **attribution_summary(self.transitions),
                    source_ids=self.source_ids, transitions=self.transitions, learning_curve=self.learning_curve,
                    engineering_release=False)
        return dict(deepcopy(data), sha256=digest(data))
