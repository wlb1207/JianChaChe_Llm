"""Fold-local mechanism transfer and a length-matched counterfactual."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from ... import l4_causal as causal
from ...l4_surrogate import ModalSpacePIGP, ModalStateObservation, TwoStageSafetyScreener
from ...m4_facade.diagnosis import fingerprint
from ..causal_adapter import SubgraphActionGrammar, normalize_mse, to_bridge_fingerprint
from ..llm_budget_guard import canonical, count_tokens, digest
from ..measurements import diagnosis
from .designs import DesignPool, site

# Independent development bridges. Only the named interventions and measured
# responses can populate the training fold. Never import an archived winner.
SUPPORT = (
    (31.6, 3, 0, {2: "reduce_root_inertia", 3: "retune_root_and_web",
                  1: "redistribute_web_stiffness", 5: "increase_root_inertia"}),
    (28.6, 2, 4, {2: "restore_transverse_bracing", 0: "reinforce_braced_root"}),
)


def _diagnose(row):
    m = row["metrics"]
    if not m["buckling_lambda"]:
        raise ValueError("Missing signed support measurement")
    mode = ("broadband_z" if m["broadband_z_acc_2pct"] > 6 else
            "broadband_y" if m["broadband_y_acc_2pct"] > 6 else
            next(iter(row["failures"]), "feasible"))
    return causal.FailureDiagnosisVector(
        dominant_failure_mode=mode, broadband_z_ratio=m["broadband_z_acc_2pct"]/6,
        broadband_y_ratio=m["broadband_y_acc_2pct"]/6, governing_freq_hz=m["governing_freq_hz"],
        stress_ratio=max(m["max_stress_mpa"]/250, m["strength_util"]/.9),
        buckling_ratio=2.2/m["buckling_lambda"], deflection_ratio=m["deflection_ratio"],
        mse_subsystem_weights=normalize_mse(row["mse_subsystem_weights"]))


def _violations(row):
    # Both support bridges are below 40 m. Include the walking-frequency
    # violation, which is not a channel of FailureDiagnosisVector.
    m = row["metrics"]
    floor = .38 if row["vehicle_spec"]["bridge"]["span"] >= 30000 else .55
    return _diagnose(row).governing_violation_score() + max(0., floor/m["first_natural_freq_hz"] - 1)


@dataclass(frozen=True)
class Training:
    groups: tuple
    observations: tuple

    @classmethod
    def measure(cls, guard, cases):
        groups, observations = [], []
        heldout = {c.spec.bridge.span for c in cases}
        for span, rails, baseline, treatments in SUPPORT:
            if span*1000 in heldout:
                raise causal.PrefixLeakageError("Training and evaluation spans overlap")
            pool = DesignPool(guard, site(span, rails))
            fp = fingerprint(pool.request, pool.envelope)
            rows = {i: pool.get(i) for i in (baseline, *treatments)}
            for row in rows.values():
                obs = ModalStateObservation(**row["modal_observation"])
                if (obs.physics_sha256 != row["physics_sha256"] or obs.bridge_id != fp.bridge_id
                        or not obs.is_admissible_for_training()):
                    raise ValueError("Invalid development observation")
                observations.append(obs)
            groups.append((fp, rows[baseline], [(a, rows[i]) for i, a in treatments.items()]))
        return cls(tuple(groups), tuple(observations))

    def populate(self, graph):
        evidence = {}
        for i, (fp, before, treatments) in enumerate(self.groups):
            initial = _diagnose(before)
            for action, after in treatments:
                passed = after["hard_gates_passed"]
                if passed and _violations(before) <= _violations(after) + 1e-9:
                    continue
                effects = {k: after["metrics"][k] - before["metrics"][k]
                           for k in ("mass_kg", "broadband_z_acc_2pct", "deflection_ratio")}
                # Use the same measured channels for failures and successes. A
                # different payload format would reveal the shuffled boundary.
                evidence[after["physics_sha256"]] = dict(before=before["physics_sha256"],
                                                         effects=effects, source_passed=passed)
                graph.ingest_completed_bridge(
                    fp.bridge_id, i, regime_fingerprint=fp, failure_diagnosis=initial,
                    operator_sequence=("mechanism:" + action,), mechanism_action_class=action,
                    before_violation=_violations(before), after_violation=_violations(after),
                    verified_zero_clash=after["hard_gates"]["zero_clash"],
                    source_physics_sha256=after["physics_sha256"], source_passed=passed,
                    solver_converged=after["hard_gates"]["solver_converged"],
                    mechanism_signature=dict(before=before["physics_sha256"], source_pass=passed),
                    expected_delta_vector=effects)
        if len(graph.cards) < 2 or not graph.breaker.list_boundaries():
            raise ValueError("Insufficient verified support for the permutation control")
        return evidence


def _separate_conditions(hosts, permutation):
    """Different card IDs alone do not break a link if both conditions coincide."""
    keys = [canonical(host) for host in hosts]
    n = len(keys)
    if sorted(permutation) != list(range(n)):
        raise ValueError("Incomplete permutation")
    if all(keys[i] != keys[j] for i, j in enumerate(permutation)):
        return permutation
    # Preserve the seeded placebo order inside ties. A rotation by the
    # largest group size moves each treatment out of its original group.
    offset = max(Counter(keys).values())
    if 2 * offset > n:
        raise ValueError("Cannot separate all condition groups")
    indices = sorted(permutation, key=keys.__getitem__)
    order = [None] * n
    for i, host in enumerate(indices):
        order[host] = indices[(i + offset) % n]
    if any(keys[i] == keys[j] for i, j in enumerate(order)):
        raise ValueError("Unchanged treatment condition")
    return order


def matched_memory(graph, fp, initial, arrival, seed, evidence):
    """Permute complete remedies and signed effects, keeping host conditions fixed.

    Every supported card is shown with an applicability tag. Only strict
    retrievals are recommended. Context-only examples are never auto-applied.
    """
    recommendations = graph.retrieve(
        query_regime=fp, query_diagnosis=initial, current_arrival_index=arrival,
        exclude_bridge_id=fp.bridge_id, strict_prefix=True, top_k=len(graph.cards))
    eligible = {r.skill_id for r in recommendations}
    placebo = causal.build_shuffled_placebo_graph(graph, seed=seed)
    hosts, treatments, sources = [], [], []
    for card in graph.cards:
        sources.append(card.source_physics_sha256)
        hosts.append(dict(mode=card.target_regime, use="consider" if card.skill_id in eligible else "context",
                          source_passed=True,
                          rails=card.regime_fingerprint.rail_count,
                          slenderness=round(card.regime_fingerprint.span_to_depth_ratio, 3)))
        treatments.append(dict(action=card.mechanism_action_class,
                               delta={k: round(v, 4) for k, v in card.expected_delta_vector.items()}))
    permutation = [next(i for i, c in enumerate(graph.cards) if c.skill_id == p.placebo_source_skill_id)
                   for p in placebo.cards]
    # Include avoidance evidence in the same permutation. Insert a negative
    # into each cycle without dropping or duplicating a single field.
    for boundary in graph.breaker.list_boundaries():
        sources.append(boundary.source_physics_sha256)
        # A failed intervention is a warning for its failure regime, never
        # permission to reject a proposal without physical evaluation.
        same_mode = initial.dominant_failure_mode == boundary.target_regime
        hosts.append(dict(mode=boundary.target_regime, use="avoid" if same_mode else "context",
                          source_passed=False,
                          rails=boundary.center_regime.rail_count,
                          slenderness=round(boundary.center_regime.span_to_depth_ratio, 3)))
        effects = evidence[boundary.source_physics_sha256]["effects"]
        treatments.append(dict(action=boundary.mechanism_action_class,
                               delta={k: round(v, 4) for k, v in effects.items()}))
        index = seed % len(permutation)
        permutation.append(permutation[index])
        permutation[index] = len(permutation) - 1
    permutation = _separate_conditions(hosts, permutation)

    def render(order):
        return [dict(condition=h, intervention=treatments[j]) for h, j in zip(hosts, order, strict=True)]
    real = render(range(len(hosts)))
    shuffled = render(permutation)
    a, b = canonical(real), canonical(shuffled)
    if a == b or len(a) != len(b) or count_tokens(a) != count_tokens(b):
        raise ValueError("Invalid placebo length or unchanged control")
    return real, shuffled, dict(card_count=len(hosts), tokens=count_tokens(a), bytes=len(a.encode()),
                                permutation=permutation, eligible=len(eligible),
                                source_physics_sha256=sources, evidence=evidence,
                                avoidance_warnings=sum(h["use"] == "avoid" for h in hosts),
                                positive_count=len(graph.cards), avoidance_count=len(hosts)-len(graph.cards),
                                engineering_release=False)


class Fold:
    def __init__(self, directory, training, case, arm, seed):
        self.store = causal.PersistentExperienceStore(directory, blind_isolation=True)
        self.graph, previous = self.store.load_session()
        if previous is not None or self.graph.cards:
            raise causal.PrefixLeakageError("Nonempty blind session")
        self.case, self.arm, self.seed = case, arm, seed
        self.arrival = len(training.groups)
        self.fp = to_bridge_fingerprint(case.spec, case.envelope)
        self.evidence = training.populate(self.graph)
        self.screener = TwoStageSafetyScreener(
            ModalSpacePIGP(n_modes=18, mc_seed=seed, n_mc_samples=64, max_lbfgs_iter=10, refit_every=100),
            trial_id=case.spec.name)
        if self.screener.seed_bank(training.observations) != len(training.observations):
            raise causal.PrefixLeakageError("Duplicate training physical identities")
        spans = [o.descriptors["span_scale"] for o in training.observations]
        self.span_range = min(spans), max(spans)
        self.initial_size = len(spans)
        self.memory, self.audit = None, None

    def screen(self, descriptors):
        pred = self.screener.surrogate.predict(descriptors)
        action, reasons = self.screener.classify_prediction(pred)
        return dict(action=action, reasons=list(reasons), normalized_sigma=float(pred.normalized_sigma),
                    reference_ood=not self.span_range[0] <= descriptors["span_scale"] <= self.span_range[1],
                    full_physics_required=True, engineering_release=False)

    def observe(self, screening, row):
        if row["bridge_id"] != self.fp.bridge_id:
            raise causal.PrefixLeakageError("Cross-fold observation")
        if self.memory is None:
            real, shuffled, audit = matched_memory(self.graph, self.fp, diagnosis(row), self.arrival,
                                                    self.seed, self.evidence)
            self.memory = real if self.arm == "M_Causal" else shuffled
            self.audit = dict(audit, memory_sha256=digest(self.memory), blind_isolation=True,
                              initial_bank=self.initial_size, source_ids=sorted({c.source_bridge_id
                                                                              for c in self.graph.cards}))
        # The surrogate never gets a vote in the hard verdict. Admit only
        # a measured abstention to this arm's private posterior after scoring.
        screening.update(measured_feasible=row["verified"], observation_admitted=False)
        if screening["action"] == "ABSTAIN_OOD" and "observation" in row:
            obs = ModalStateObservation(**row["observation"])
            if obs.physics_sha256 != row["physics_sha256"]:
                raise ValueError("Unmatched online measurement")
            self.screener.update_online(obs)
            screening["observation_admitted"] = True

    def finish(self, rows):
        before = rows[0].row
        child = min(rows[1:], key=lambda c: c.rank())
        after = child.row
        recorded = None
        if self.arm == "M_Causal" and (not after["verified"] or before["violation"] > after["violation"]+1e-9):
            item = self.graph.ingest_completed_bridge(
                self.fp.bridge_id, self.arrival, regime_fingerprint=self.fp, failure_diagnosis=diagnosis(before),
                operator_sequence=SubgraphActionGrammar.encode_recipe(self.case.spec, child.recipe),
                expected_delta_vector={k: after[k]-before[k] for k in ("mass_kg", "acc_z", "acc_y", "violation")},
                before_violation=before["violation"], after_violation=after["violation"],
                verified_zero_clash=after["zero_clash"], source_passed=after["verified"],
                solver_converged=True, source_physics_sha256=after["physics_sha256"])
            recorded = type(item).__name__
        if self.store.save_session(self.graph, self.screener) is not None:
            raise causal.PrefixLeakageError("Blind store must not persist")
        return dict(self.audit, final_bank=self.screener.surrogate.bank_size, session_update=recorded,
                    cards=self.memory, persisted=False)
