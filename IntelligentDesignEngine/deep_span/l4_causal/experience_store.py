"""Explicit, opt-in cross-session storage. Blind runs never probe the filesystem."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from pathlib import Path
from typing import Any, NamedTuple

from ..l4_surrogate._sealed import checked_path, read_sealed, write_sealed
from ..l4_surrogate.cache import restore_screener, screener_state, validate_index
from ..l4_surrogate.modal_pigp import ModalSpacePIGP
from ..l4_surrogate.screening_active import TwoStageSafetyScreener
from .schema import (AntiPatternBoundary, BridgeRegimeFingerprint, CausalSkillCard,
                     FailureDiagnosisVector, sha256_canonical)
from .skill_graph import CausalSkillGraph, NegativeTransferBreaker, _BetaCredibilityState

_SCHEMA = "PersistentExperienceStore-1"
_BREAKER_FIELDS = ("prior_alpha", "prior_beta", "credibility_trip_threshold", "prob_unreliable_trip",
                   "max_negative_events", "trip_on_clash", "default_exclusion_radius",
                   "default_penalty_radius", "regression_tolerance")
_GRAPH_FIELDS = ("regime_weight", "diagnosis_weight", "regime_scale", "use_mahalanobis")


class ExperienceSnapshot(NamedTuple):
    graph: CausalSkillGraph
    observation_index: tuple[dict[str, Any], ...]

    @property
    def training_bank_sha256(self) -> str:
        """Pass this digest to load_cache to reject unrelated posteriors."""
        return sha256_canonical(self.observation_index)


def _fingerprint(data: dict) -> BridgeRegimeFingerprint:
    values = dict(data)
    cluster = values.pop("regime_cluster")
    result = BridgeRegimeFingerprint(**values)
    if result.regime_cluster_id() != cluster:
        raise ValueError("inconsistent regime cluster")
    return result


def _diagnosis_state(diagnosis: FailureDiagnosisVector) -> dict:
    # Preserve the two extensions used by the benchmark and facade without
    # importing their code or allowing arbitrary classes to be deserialized.
    data = FailureDiagnosisVector.to_dict(diagnosis)
    for name in ("failure_regime", "support_or_dfm_violation"):
        value = getattr(diagnosis, name, None)
        if value is not None:
            data[name] = value
    return data


@dataclass(frozen=True)
class _ExtendedDiagnosis(FailureDiagnosisVector):
    failure_regime: str | None = None
    support_or_dfm_violation: float | None = None

    def governing_violation_score(self) -> float:
        return super().governing_violation_score() + (self.support_or_dfm_violation or 0.)

    def to_dict(self) -> dict:
        return _diagnosis_state(self)


def _diagnosis(data: dict) -> FailureDiagnosisVector:
    if "support_or_dfm_violation" not in data and "failure_regime" not in data:
        return FailureDiagnosisVector(**data)
    label = data.get("failure_regime")
    extra = data.get("support_or_dfm_violation", 0.)
    if ((label is not None and (not isinstance(label, str) or not label.strip()))
            or type(extra) not in (int, float) or not math.isfinite(extra) or extra < 0.):
        raise ValueError("invalid diagnosis extensions")
    return _ExtendedDiagnosis(**data)


def _graph_state(graph: CausalSkillGraph) -> dict:
    if any(c.is_placebo or c.source_passed is not True or c.verified_zero_clash is not True
           or c.solver_converged is not True for c in graph.cards):
        raise ValueError("unverified or placebo cards cannot enter persistent experience")
    breaker = graph.breaker
    return dict(config={k: getattr(graph, k) for k in _GRAPH_FIELDS},
                breaker={k: getattr(breaker, k) for k in _BREAKER_FIELDS},
                cards=[dict(c.to_dict(), failure_diagnosis=_diagnosis_state(c.failure_diagnosis))
                       for c in graph.cards],
                boundaries=[dict(b.to_dict(), center_diagnosis=_diagnosis_state(b.center_diagnosis))
                            for b in breaker.list_boundaries()],
                feedback=sorted(breaker._feedback),
                credibility=[dict(skill_id=key[0], cluster=key[1], state=asdict(value))
                             for key, value in sorted(breaker._states.items())],
                engineering_release=False)


def _restore_graph(data: dict) -> CausalSkillGraph:
    if data["engineering_release"] is not False:
        raise ValueError("engineering_release must be false")
    breaker = NegativeTransferBreaker(**data["breaker"])
    graph = CausalSkillGraph(breaker=breaker, **data["config"])
    sources = []
    for item in data["cards"]:
        card = CausalSkillCard(**dict(item, regime_fingerprint=_fingerprint(item["regime_fingerprint"]),
                                     failure_diagnosis=_diagnosis(item["failure_diagnosis"])))
        if (card.is_placebo or card.skill_id in graph._cards_by_id
                or card.regime_cluster != card.regime_fingerprint.regime_cluster_id()):
            raise ValueError("invalid persistent card")
        graph._cards.append(card)
        graph._cards_by_id[card.skill_id] = card
        sources.append((card.arrival_index, card.source_bridge_id, sha256_canonical(card.operator_sequence)))

    ids = set()
    for item in data["boundaries"]:
        boundary = AntiPatternBoundary(**dict(item, center_regime=_fingerprint(item["center_regime"]),
                                             center_diagnosis=_diagnosis(item["center_diagnosis"])))
        if (boundary.boundary_id in ids
                or boundary.regime_cluster != boundary.center_regime.regime_cluster_id()):
            raise ValueError("inconsistent anti-pattern boundary")
        ids.add(boundary.boundary_id)
        if boundary.mechanism_action_class:
            sources.append((boundary.arrival_index, boundary.source_bridge_id, boundary.source_operators_sha256))
        elif boundary.skill_id not in graph._cards_by_id:
            raise ValueError("orphan transfer boundary")
        breaker._boundaries.append(boundary)

    for index, bridge, digest in sorted(sources):
        if (graph._arrival_bridge.get(index, bridge) != bridge or graph._bridge_arrival.get(bridge, index) != index
                or (bridge, digest) in graph._seen_bridge_ops):
            raise ValueError("duplicate or inconsistent source prefix")
        graph._register_source(bridge, index, digest)
    for index, bridge in data["feedback"]:
        if type(index) is not int or index < 0 or not isinstance(bridge, str) or not bridge:
            raise ValueError("invalid transfer prefix")
        breaker._feedback.add((index, bridge))
    for item in data["credibility"]:
        key = item["skill_id"], item["cluster"]
        state = _BetaCredibilityState(**item["state"])
        if (key in breaker._states or key[0] not in graph._cards_by_id or not key[1]
                or not all(math.isfinite(v) and v > 0 for v in (state.alpha, state.beta))
                or not all(type(v) is int and v >= 0 for v in
                           (state.positive_events, state.negative_events, state.clash_events))
                or state.clash_events > state.negative_events or type(state.circuit_open) is not bool):
            raise ValueError("invalid posterior credibility")
        breaker._states[key] = state
    return graph


class PersistentExperienceStore:
    """Snapshot verified experience on E:. No implicit startup load or background writer.

    The index links to an independent posterior or to a screener in the same
    atomic snapshot. Blind isolation bypasses both the graph and the cache.
    """

    def __init__(self, directory: str | Path, *, blind_isolation: bool = False) -> None:
        if type(blind_isolation) is not bool:
            raise ValueError("blind_isolation must be bool")
        self._blind = blind_isolation
        self.path = Path(directory) / "experience_store.json"
        if not self._blind:
            checked_path(self.path, e_only=True)

    @property
    def blind_isolation(self) -> bool:
        return self._blind

    def save(self, graph: CausalSkillGraph, surrogate: ModalSpacePIGP | None = None,
             *, observation_index: tuple[dict[str, Any], ...] | None = None) -> str | None:
        """Commit one consistent graph/index pair. A blind save is a no-op."""
        if self._blind:
            return None
        if surrogate is not None and observation_index is not None:
            raise ValueError("supply either a surrogate or an observation index")
        if surrogate is None and observation_index is None:
            # A graph-only write must not silently discard the previous bank.
            old = self._read(None)
            if old is not None:
                return self._commit(graph, old["observation_index"], old["training_bank_sha256"],
                                    old.get("screener"))
        index = list(surrogate.observation_index if surrogate is not None else observation_index or ())
        digest = surrogate.training_bank_sha256 if surrogate is not None else sha256_canonical(index)
        return self._commit(graph, index, digest, None)

    def save_session(self, graph: CausalSkillGraph, screener: TwoStageSafetyScreener) -> str | None:
        """Atomically save a resumable graph and posterior with one isolation guard."""
        if self._blind:
            return None
        state = screener_state(screener)
        model = state["surrogate"]
        index = list(model.pop("observation_index"))
        return self._commit(graph, index, model["training_bank_sha256"], state)

    def _commit(self, graph: CausalSkillGraph, index: list, digest: str, session: dict | None) -> str:
        validate_index(index, digest)
        state = _graph_state(graph)
        # Refuse to replace a valid file with a graph that cannot be restored.
        _restore_graph(state)
        payload = dict(graph=state, graph_sha256=sha256_canonical(state),
                       observation_index=index, training_bank_sha256=digest, screener=session)
        return write_sealed(self.path, _SCHEMA, payload, e_only=True)

    def _read(self, expected_bank_sha256: str | None, expected_payload_sha256: str | None = None) -> dict | None:
        if self._blind:
            return None
        try:
            data = read_sealed(self.path, _SCHEMA, e_only=True, expected_payload_sha256=expected_payload_sha256)
        except FileNotFoundError:
            if expected_bank_sha256 is not None or expected_payload_sha256 is not None:
                raise
            return None
        if sha256_canonical(data["graph"]) != data["graph_sha256"]:
            raise ValueError("experience graph SHA-256 mismatch")
        digest, index = data["training_bank_sha256"], data["observation_index"]
        validate_index(index, digest)
        if expected_bank_sha256 is not None and digest != expected_bank_sha256:
            raise ValueError("unexpected training bank SHA-256")
        if data["screener"] is not None and data["screener"]["surrogate"]["training_bank_sha256"] != digest:
            raise ValueError("screener and experience index refer to different banks")
        return data

    def load(self, *, expected_bank_sha256: str | None = None,
             expected_payload_sha256: str | None = None) -> ExperienceSnapshot:
        """Restore the graph and lightweight index without decoding GP arrays."""
        data = self._read(expected_bank_sha256, expected_payload_sha256)
        if data is None:
            return ExperienceSnapshot(CausalSkillGraph(), ())
        return ExperienceSnapshot(_restore_graph(data["graph"]), tuple(data["observation_index"]))

    def load_session(self, *, expected_bank_sha256: str | None = None, expected_payload_sha256: str | None = None
                     ) -> tuple[CausalSkillGraph, TwoStageSafetyScreener | None]:
        """A missing, index-only or blind snapshot has no resumable screener."""
        data = self._read(expected_bank_sha256, expected_payload_sha256)
        if data is None:
            return CausalSkillGraph(), None
        graph = _restore_graph(data["graph"])
        state = data["screener"]
        if state is None:
            return graph, None
        state["surrogate"]["observation_index"] = data["observation_index"]
        return graph, restore_screener(state, data["training_bank_sha256"])
