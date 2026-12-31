"""Development-only causal graph and modal prior, frozen before the first proposal."""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import hypot, sqrt

from ... import l4_causal as causal
from ...l4_surrogate import ModalSpacePIGP, ModalStateObservation, TwoStageSafetyScreener
from ..causal_adapter import SubgraphActionGrammar, to_bridge_fingerprint
from ..llm_budget_guard import checked_json, count_tokens, digest
from ..measurements import diagnosis
from . import DEV_IDS, SEED
from .actions import ACTIONS, ANCHOR, RECIPES
from .cohort import assert_disjoint
from .physics import verify

CHANNELS = ("mass_kg", "acc_z", "acc_y", "f1_walk_hz", "rail_kn", "seat_kn",
            "stress_mpa", "live_arm_ratio", "violation")


def fingerprint(case):
    # The generic polyline label alone loses the distinction between the three
    # non-box surveys. No relaxation of retrieval bounds or similarity cutoffs.
    return replace(to_bridge_fingerprint(case.spec, case.envelope), section_kind=case.mesh["stratum"])


def _graph_digest(graph, evidence):
    return causal.sha256_canonical((graph.cards, graph.breaker.list_boundaries(), evidence))


@dataclass(frozen=True)
class Prior:
    graph: causal.CausalSkillGraph
    screener: TwoStageSafetyScreener
    evidence: dict
    bank_sha256: str
    graph_sha256: str

    @classmethod
    def fit(cls, directory, development, held_out, measurements):
        assert_disjoint(development, held_out)
        if tuple(c.spec.name for c in development) != DEV_IDS or set(measurements) != set(DEV_IDS):
            raise causal.PrefixLeakageError("Training must contain only the development fold")
        store = causal.PersistentExperienceStore(directory, blind_isolation=True)
        graph, previous = store.load_session()
        if previous is not None or graph.ingested_bridge_ids or not store.blind_isolation:
            raise causal.PrefixLeakageError("Nonempty blind session")
        observations, evidence = [], {}
        for arrival, case in enumerate(development):
            fp = fingerprint(case)
            rows = measurements[fp.bridge_id]
            if set(rows) != set(RECIPES):
                raise ValueError("Incomplete development measurements")
            before = verify(case, ANCHOR, rows[ANCHOR])
            if before["hard_gates_passed"]:
                raise ValueError("Development anchor must fail")
            initial = diagnosis(before)
            for key in RECIPES:
                row = verify(case, key, rows[key])
                if "observation" in row:
                    obs = ModalStateObservation(**row["observation"])
                    if not obs.is_admissible_for_training() or obs.bridge_id != fp.bridge_id:
                        raise causal.PrefixLeakageError("Inadmissible training observation")
                    observations.append(obs)
                if key == ANCHOR:
                    continue
                passed = row["hard_gates_passed"]
                delta = {k: row[k] - before[k] for k in CHANNELS}
                source = row["physics_sha256"]
                item = graph.ingest_completed_bridge(
                    fp.bridge_id, arrival, regime_fingerprint=fp, failure_diagnosis=initial,
                    operator_sequence=SubgraphActionGrammar.encode_recipe(case.spec, RECIPES[key]),
                    mechanism_action_class=ACTIONS[key].mechanism, expected_delta_vector=delta,
                    verified_zero_clash=row["zero_clash"], source_physics_sha256=source,
                    before_violation=before["violation"], after_violation=row["violation"],
                    source_passed=passed, solver_converged=row["flags"]["full_kg"],
                    mechanism_signature=dict(source_pass=passed, before=before["physics_sha256"]))
                expected = causal.CausalSkillCard if passed else causal.AntiPatternBoundary
                if not isinstance(item, expected) or source in evidence:
                    raise ValueError("Invalid promotion or duplicate evidence")
                evidence[source] = dict(source_id=fp.bridge_id, before=before["physics_sha256"],
                                        action_id=key, source_passed=passed, effects=delta)
        if (graph.ingested_bridge_ids != DEV_IDS or not graph.cards or not graph.breaker.list_boundaries()
                or {obs.bridge_id for obs in observations} != set(DEV_IDS)):
            raise causal.PrefixLeakageError("Incomplete development prefix")
        screen = TwoStageSafetyScreener(
            ModalSpacePIGP(n_modes=18, mc_seed=SEED, n_mc_samples=64, max_lbfgs_iter=10),
            trial_id="v43_development")
        if screen.seed_bank(observations) != len(observations):
            raise causal.PrefixLeakageError("Duplicate development observation")
        if store.save_session(graph, screen) is not None:
            raise causal.PrefixLeakageError("Unexpected blind persistence")
        return cls(graph, screen, evidence, digest(screen.surrogate.observation_index),
                   _graph_digest(graph, evidence))

    def audit(self):
        index = self.screener.surrogate.observation_index
        if (self.bank_sha256 != digest(index) or self.graph.ingested_bridge_ids != DEV_IDS
                or self.graph_sha256 != _graph_digest(self.graph, self.evidence)):
            raise causal.PrefixLeakageError("Frozen development bank changed")
        return dict(source_ids=list(DEV_IDS), positive_count=len(self.graph.cards),
                    boundary_count=len(self.graph.breaker.list_boundaries()), bank_size=len(index),
                    bank_sha256=self.bank_sha256, graph_sha256=self.graph_sha256,
                    observation_index=index, evidence=self.evidence,
                    blind_isolation=True, persisted=False, engineering_release=False)

    def screen(self, descriptors):
        """Screen optional repairs from pre-solve features. The baseline is mandatory."""
        if set(descriptors) != set(ACTIONS):
            raise ValueError("Expected the complete repair menu")
        predictions = self.screener.surrogate.predict_batch(
            [descriptors[key] for key in ACTIONS], include_damping_sensitivity=False)
        screens = {}
        for key, pred in zip(ACTIONS, predictions, strict=True):
            action, reasons = self.screener.classify_prediction(pred)
            # Withhold extrapolated probabilities. Every selected action, even a
            # predicted pass or prune, needs the complete measured hard verdict.
            screens[key] = dict(action=action, reasons=list(reasons), prediction_sha256=pred.payload_sha256,
                                normalized_sigma=float(pred.normalized_sigma),
                                p_safe=None if action == "ABSTAIN_OOD" else float(pred.p_safe),
                                full_physics_required=True, observation_admitted=False,
                                engineering_release=False)
        return screens

    def deck(self, case, anchor):
        """Match the shared failure once. The deck cannot depend on diverging repairs."""
        fp = fingerprint(case)
        if anchor["bridge_id"] != fp.bridge_id or anchor["action_id"] != ANCHOR or fp.bridge_id in DEV_IDS:
            raise causal.PrefixLeakageError("Foreign retrieval query")
        verify(case, ANCHOR, anchor)
        initial = diagnosis(anchor)
        recs = self.graph.retrieve(
            query_regime=fp, query_diagnosis=initial, current_arrival_index=len(DEV_IDS),
            exclude_bridge_id=fp.bridge_id, strict_prefix=True, top_k=len(self.graph.cards))
        ranks = {r.skill_id: r.rank for r in recs}
        positives = sorted(self.graph.cards, key=lambda c: (ranks.get(c.skill_id, 10**6), c.skill_id))
        boundaries = self.graph.breaker.list_boundaries()
        # Match the graph's own exclusion radii and joint metric. A distant
        # failed intervention is context, never an automatic rejection.
        precision = self.graph._precision_diag()

        def distance(b):
            return hypot(causal.compute_regime_distance(fp, b.center_regime, precision),
                         sqrt(.35) * causal.compute_diagnosis_distance(initial, b.center_diagnosis))

        warnings = sorted(boundaries, key=lambda b: (b.target_regime != initial.dominant_failure_mode,
                                                      distance(b), b.boundary_id))
        cards, sources, order = [], [], []

        def render(item, passed, use):
            regime = item.regime_fingerprint if passed else item.center_regime
            source = item.source_physics_sha256
            data = self.evidence[source]
            if (data["source_id"] != DEV_IDS[item.arrival_index] or data["source_passed"] != passed
                    or item.source_bridge_id != data["source_id"]):
                raise causal.PrefixLeakageError("Foreign card or failed source promoted")
            condition = dict(mode=item.target_regime, use=use, source_passed=passed,
                             rails=regime.rail_count, slenderness=round(regime.span_to_depth_ratio, 3))
            treatment = dict(mechanism=item.mechanism_action_class,
                             delta={k: round(v, 4) for k, v in data["effects"].items()})
            sources.append(source)
            cards.append(dict(condition=condition, intervention=treatment))

        def pairs(items, passed, eligible, tag):
            # Disjoint transpositions within evidence type. A donor must have a
            # different failure mode AND a different physical intervention.
            chosen = [x for x in items if eligible(x)]
            active = {x.mechanism_action_class for x in chosen}
            used = set()
            for host in chosen or items:
                if host.mechanism_action_class in used:
                    continue
                donors = [x for x in items if x.target_regime != host.target_regime
                          and x.source_bridge_id != host.source_bridge_id
                          and x.mechanism_action_class not in used | {host.mechanism_action_class}]
                if not donors:
                    continue
                donor = min(donors, key=lambda x: (x.mechanism_action_class in active,
                            digest([SEED, fp.bridge_id, x.source_physics_sha256])))
                n = len(cards)
                render(host, passed, tag if chosen else "context")
                render(donor, passed, "context")
                order.extend((n + 1, n))
                used.update((host.mechanism_action_class, donor.mechanism_action_class))
                if len(used) >= 4 or not chosen:
                    break
            if not used:
                raise ValueError("No distinct matched control for this evidence type")

        pairs(positives, True, lambda c: c.skill_id in ranks, "consider")
        pairs(warnings, False, lambda b: b.target_regime == initial.dominant_failure_mode
              and distance(b) <= b.exclusion_radius, "avoid")
        shuffled = [dict(condition=c["condition"], intervention=cards[j]["intervention"])
                    for c, j in zip(cards, order, strict=True)]
        tokens = count_tokens(checked_json(cards))
        if (tokens != count_tokens(checked_json(shuffled))
                or len(checked_json(cards).encode()) != len(checked_json(shuffled).encode())):
            raise ValueError("Unmatched placebo length")
        audit = dict(card_count=len(cards), tokens=tokens, bytes=len(checked_json(cards).encode()),
                     positive_count=sum(c["condition"]["source_passed"] for c in cards),
                     avoidance_count=sum(not c["condition"]["source_passed"] for c in cards),
                     source_ids=sorted({self.evidence[s]["source_id"] for s in sources}),
                     permutation=order,
                     source_physics_sha256=sources, eligible=len(recs),
                     displayed_positive=sum(c["condition"]["use"] == "consider" for c in cards),
                     avoidance_warnings=sum(c["condition"]["use"] == "avoid" for c in cards),
                     blind_isolation=True, persisted=False, engineering_release=False)
        return cards, shuffled, audit
