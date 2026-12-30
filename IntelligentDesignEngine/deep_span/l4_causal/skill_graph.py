"""Structured Physics-Failure-Mode CausalSkillGraph with Automatic Negative-Transfer Protection.

Provides:
- Dimensionless physical regime & Timoshenko MSE failure diagnosis vectorization.
- Weighted physical-similarity Top-K retrieval (normalized diagnosis cosine + regularized
  Mahalanobis/Euclidean regime distance + mechanism alignment).
- Bayesian Beta credibility tracking per ``(skill_id, regime_cluster)`` and
  ``NegativeTransferBreaker`` recording explicit ``AntiPatternBoundary`` exclusions and
  tripping ``circuit_open = True`` in failing regimes without corrupting valid regimes.
- Strict prefix-only causal ingestion (rejecting out-of-order, duplicate, or clashing promotions).
- Deterministic length-matched mechanism-mismatched placebo builder (``build_shuffled_placebo_graph``).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
import random
from typing import Any, Mapping, Sequence

import numpy as np
from scipy.special import betaincinv
from scipy.stats import beta as beta_dist

from .schema import (
    AntiPatternBoundary,
    BridgeRegimeFingerprint,
    CausalSkillCard,
    FailureDiagnosisVector,
    RetrievalRecommendation,
    _action_name,
    _require_digest,
    canonical_json,
    sha256_canonical,
)

BROADBAND_BAND_HZ: tuple[float, float] = (1.35, 3.30)

DEFAULT_MSE_SUBSYSTEMS: tuple[str, ...] = (
    "main_girder",
    "portal_frame",
    "web_diaphragm",
    "deck_walkway",
    "bracing_stays",
    "splice_joint",
    "foundation_pier",
)

MATERIAL_REGIME_COORDS: Mapping[str, tuple[float, float]] = {
    "steel": (0.0, 0.0),
    "hybrid": (0.6, 0.2),
    "custom_hybrid": (0.8, 0.6),
    "aluminum_deck": (1.0, 0.0),
    "composite": (0.5, 0.9),
}


class CausalLeakageError(ValueError):
    """Raised when causal ingestion or retrieval violates strict prefix isolation."""


def _mechanism(mode: str, operators: tuple[str, ...]) -> str:
    """Translate legacy diagnostic labels and levers into size-free physical intent."""
    label = mode.lower()
    moves = " ".join(operators).lower()
    if "dfm" in label or "elbow" in label or "weld_angle" in label:
        return "widen_elbow_bay_pitch"
    if any(word in label for word in ("rail", "seat", "reaction", "overturn")):
        return "rebalance_support_reactions"
    if "clash" in label or "clearance" in label:
        return "increase_clearance"
    if "buckl" in label:
        return "increase_buckling_resistance"
    if "fragility" in label:
        return "increase_splice_robustness"
    # A complete bill of materials can mention both stays and depth, including
    # disabled options. The governing mode takes precedence over those tokens.
    if any(word in label for word in ("lateral", "sway", "broadband_y", "y_broadband")):
        return "increase_lateral_portal_stiffness"
    if "stress" in label or "deflect" in label:
        return "add_haunch_depth"
    if "broadband" in label or "resonance" in label:
        if "haunch" in moves or "depth" in moves:
            return "add_haunch_depth"
        return "shift_resonance_out_of_band"
    if "elbow" in moves:
        return "widen_elbow_bay_pitch"
    if "web_stiffener" in moves:
        return "increase_buckling_resistance"
    if "haunch" in moves or "depth" in moves:
        return "add_haunch_depth"
    if "spatial_xz" in moves or "spatial_stay" in moves:
        return "increase_lateral_portal_stiffness"
    return "review_load_path"


def _template_operators(action: str) -> tuple[str, ...]:
    """Project portable topology edits into the existing grammar where possible.

    Never expose a source member name, alloy, dimension or catalogue entry as
    a command. Other mechanisms require target-side parameter resolution.
    """
    token = {
        "add_haunch_depth": "subgraph:haunch_delta",
        "increase_lateral_portal_stiffness": "portal_stays:spatial_xz",
        "increase_buckling_resistance": "subgraph:zonal_web_swap",
    }.get(action, "mechanism:" + action)
    return (token,)


def encode_regime_continuous(fp: BridgeRegimeFingerprint) -> np.ndarray:
    """Encode dimensionless continuous physical regime coordinates on O(1) physical scales."""
    mat_c0, mat_c1 = MATERIAL_REGIME_COORDS.get(fp.material_regime.lower(), (0.5, 0.5))
    return np.asarray(
        [
            math.log(fp.span_to_depth_ratio / 10.0) / 0.45,
            (float(fp.rail_count) - 2.0) / 1.5,
            fp.asymmetry_ratio / 0.15,
            fp.barrier_height_ratio / 0.40,
            fp.slope_pct / 2.5,
            fp.wind_exposure_ratio / 1.0,
            mat_c0,
            mat_c1,
        ],
        dtype=np.float64,
    )


def regime_categorical_mismatch(a: BridgeRegimeFingerprint, b: BridgeRegimeFingerprint) -> float:
    """Deterministic physical categorical mismatch distance for material_regime & section_kind."""
    dist_sq = 0.0
    if a.material_regime.lower() != b.material_regime.lower():
        dist_sq += 0.65 * 0.65
    if a.section_kind.lower() != b.section_kind.lower():
        dist_sq += 0.75 * 0.75
    return math.sqrt(dist_sq)


def compute_regime_distance(
    a: BridgeRegimeFingerprint,
    b: BridgeRegimeFingerprint,
    precision_diag: np.ndarray | None = None,
) -> float:
    """Compute regularized Mahalanobis (or Euclidean when precision_diag is None) regime distance."""
    va = encode_regime_continuous(a)
    vb = encode_regime_continuous(b)
    diff = va - vb
    if precision_diag is None:
        cont_sq = float(np.dot(diff, diff))
    else:
        cont_sq = float(np.sum(precision_diag * diff * diff))
    cat = regime_categorical_mismatch(a, b)
    return math.sqrt(max(0.0, cont_sq + cat * cat))


def _band_proximity(freq_hz: float) -> float:
    lo, hi = BROADBAND_BAND_HZ
    center = 0.5 * (lo + hi)
    half_width = 0.5 * (hi - lo)
    if lo <= freq_hz <= hi:
        return 1.0
    gap = min(abs(freq_hz - lo), abs(freq_hz - hi))
    return math.exp(-((gap / max(half_width, 1e-6)) ** 2))


def encode_diagnosis_vector(
    diag: FailureDiagnosisVector,
    subsystem_vocab: Sequence[str] = DEFAULT_MSE_SUBSYSTEMS,
) -> np.ndarray:
    """Encode Timoshenko MSE + violation profile into a non-negative feature vector for cosine similarity."""
    subsystems = list(subsystem_vocab)
    for k in sorted(diag.mse_subsystem_weights.keys()):
        if k not in subsystems:
            subsystems.append(k)
    mse_vec = [float(diag.mse_subsystem_weights.get(s, 0.0)) * 1.6 for s in subsystems]
    ratios = [
        diag.broadband_z_ratio,
        diag.broadband_y_ratio,
        diag.buckling_ratio,
        diag.uq_fragility * 1.5,
        diag.stress_ratio,
        diag.deflection_ratio,
        _band_proximity(diag.governing_freq_hz),
        1.2 if diag.has_clash else 0.0,
    ]
    return np.asarray(ratios + mse_vec, dtype=np.float64)


def compute_diagnosis_cosine(a: FailureDiagnosisVector, b: FailureDiagnosisVector) -> float:
    """Normalized cosine similarity over union MSE subsystem vocabulary and violation ratios."""
    vocab = sorted(set(DEFAULT_MSE_SUBSYSTEMS) | set(a.mse_subsystem_weights.keys()) | set(b.mse_subsystem_weights.keys()))
    va = encode_diagnosis_vector(a, vocab)
    vb = encode_diagnosis_vector(b, vocab)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    cos = float(np.dot(va, vb) / (na * nb))
    return max(-1.0, min(1.0, cos))


def compute_diagnosis_distance(a: FailureDiagnosisVector, b: FailureDiagnosisVector) -> float:
    """Euclidean distance between normalized diagnosis signatures + frequency log-ratio."""
    vocab = sorted(set(DEFAULT_MSE_SUBSYSTEMS) | set(a.mse_subsystem_weights.keys()) | set(b.mse_subsystem_weights.keys()))
    va = encode_diagnosis_vector(a, vocab)
    vb = encode_diagnosis_vector(b, vocab)
    freq_gap = abs(math.log(a.governing_freq_hz / b.governing_freq_hz)) / 0.35
    mode_gap = 0.0 if a.dominant_failure_mode == b.dominant_failure_mode else 1.0
    return math.sqrt(float(np.sum((va - vb) ** 2)) + freq_gap * freq_gap + mode_gap * mode_gap)


@dataclass
class _BetaCredibilityState:
    alpha: float
    beta: float
    positive_events: int = 0
    negative_events: int = 0
    clash_events: int = 0
    circuit_open: bool = False
    last_reason: str = ""

    @property
    def posterior_mean(self) -> float:
        return float(self.alpha / (self.alpha + self.beta))

    @property
    def prob_unreliable(self) -> float:
        """Posterior probability P(theta < 0.5 | alpha, beta) via exact Beta CDF."""
        return float(beta_dist.cdf(0.5, self.alpha, self.beta))


class NegativeTransferBreaker:
    """Bayesian Beta credibility tracker & automatic negative-transfer circuit breaker.

    Tracks ``(alpha, beta)`` independently per ``(skill_id, regime_cluster)`` so negative
    transfer in a failing regime narrows the skill's applicable envelope via explicit
    ``AntiPatternBoundary`` exclusions and trips ``circuit_open = True`` in that failing
    regime WITHOUT corrupting credibility in other valid regimes.
    """

    def __init__(
        self,
        *,
        prior_alpha: float = 2.0,
        prior_beta: float = 1.0,
        credibility_trip_threshold: float = 0.36,
        prob_unreliable_trip: float = 0.85,
        max_negative_events: int = 2,
        trip_on_clash: bool = True,
        default_exclusion_radius: float = 1.35,
        default_penalty_radius: float = 2.40,
        regression_tolerance: float = 1e-6,
    ) -> None:
        if prior_alpha <= 0.0 or prior_beta <= 0.0:
            raise ValueError("Beta prior parameters must be > 0.")
        if default_penalty_radius < default_exclusion_radius or default_exclusion_radius <= 0.0:
            raise ValueError("Invalid exclusion/penalty radii.")
        self.prior_alpha = float(prior_alpha)
        self.prior_beta = float(prior_beta)
        self.credibility_trip_threshold = float(credibility_trip_threshold)
        self.prob_unreliable_trip = float(prob_unreliable_trip)
        self.max_negative_events = int(max_negative_events)
        self.trip_on_clash = bool(trip_on_clash)
        self.default_exclusion_radius = float(default_exclusion_radius)
        self.default_penalty_radius = float(default_penalty_radius)
        self.regression_tolerance = float(regression_tolerance)

        self._states: dict[tuple[str, str], _BetaCredibilityState] = {}
        self._boundaries: list[AntiPatternBoundary] = []
        self._feedback: set[tuple[int, str]] = set()

    def _get_or_create(self, skill_id: str, regime_cluster: str) -> _BetaCredibilityState:
        key = (skill_id, regime_cluster)
        if key not in self._states:
            self._states[key] = _BetaCredibilityState(alpha=self.prior_alpha, beta=self.prior_beta)
        return self._states[key]

    def get_credibility(self, skill_id: str, regime_cluster: str) -> dict[str, Any]:
        """Return Bayesian Beta credibility and circuit-breaker status for (skill_id, regime_cluster)."""
        st = self._states.get((skill_id, regime_cluster))
        if st is None:
            st = _BetaCredibilityState(alpha=self.prior_alpha, beta=self.prior_beta)
        return {
            "skill_id": skill_id,
            "regime_cluster": regime_cluster,
            "alpha": st.alpha,
            "beta": st.beta,
            "posterior_credibility": st.posterior_mean,
            "credible_interval_95": tuple(float(v) for v in betaincinv(st.alpha, st.beta, [0.025, 0.975])),
            "prob_unreliable": st.prob_unreliable,
            "positive_events": st.positive_events,
            "negative_events": st.negative_events,
            "clash_events": st.clash_events,
            "circuit_open": st.circuit_open,
            "last_reason": st.last_reason,
            "engineering_release": False,
        }

    def list_boundaries(self, skill_id: str | None = None) -> tuple[AntiPatternBoundary, ...]:
        if skill_id is None:
            return tuple(self._boundaries)
        return tuple(b for b in self._boundaries if b.skill_id == skill_id)

    def record_failed_source(
        self, *, bridge_id: str, arrival_index: int, regime: BridgeRegimeFingerprint,
        diagnosis: FailureDiagnosisVector, action: str, target_regime: str,
        physics_sha256: str, operators_sha256: str, delta: float, reason: str,
        clashing: bool,
    ) -> AntiPatternBoundary:
        """Exclude the mechanism near this failed source, including future same-class cards."""
        key = sha256_canonical([bridge_id, arrival_index, action, physics_sha256, operators_sha256])
        boundary = AntiPatternBoundary(
            boundary_id="AP_" + key[:16], skill_id="NEG_" + key[:16],
            regime_cluster=regime.regime_cluster_id(), center_regime=regime,
            center_diagnosis=diagnosis, exclusion_radius=self.default_exclusion_radius,
            penalty_radius=self.default_penalty_radius, failure_reason=reason,
            observed_violation_delta=delta, induced_clash=clashing, source_bridge_id=bridge_id,
            arrival_index=arrival_index, severity=1. if clashing else min(1., max(.25, abs(delta))),
            mechanism_action_class=action, target_regime=target_regime,
            source_physics_sha256=physics_sha256, source_operators_sha256=operators_sha256)
        self._boundaries.append(boundary)
        return boundary

    def record_outcome(
        self,
        *,
        skill_id: str,
        target_bridge_id: str,
        arrival_index: int,
        target_regime: BridgeRegimeFingerprint,
        before_diagnosis: FailureDiagnosisVector,
        after_diagnosis: FailureDiagnosisVector,
        exclusion_radius: float | None = None,
        penalty_radius: float | None = None,
        target_passed: bool | None = None,
    ) -> dict[str, Any]:
        """Update Beta credibility and record an AntiPatternBoundary on negative transfer."""
        if type(arrival_index) is not int or arrival_index < 0 or not target_bridge_id:
            raise ValueError("invalid transfer identity")
        if target_passed is not None and type(target_passed) is not bool:
            raise ValueError("target_passed must be bool")
        cluster = target_regime.regime_cluster_id()
        st = self._get_or_create(skill_id, cluster)

        before_score = before_diagnosis.governing_violation_score()
        after_score = after_diagnosis.governing_violation_score()
        violation_delta = float(after_score - before_score)

        induced_clash = after_diagnosis.has_clash and (not before_diagnosis.has_clash or after_diagnosis.clash_pair != before_diagnosis.clash_pair)
        buckling_worsened = (after_diagnosis.buckling_ratio - before_diagnosis.buckling_ratio) > 0.10 and after_diagnosis.buckling_ratio > 1.0
        broadband_y_worsened = (after_diagnosis.broadband_y_ratio - before_diagnosis.broadband_y_ratio) > 0.12 and after_diagnosis.broadband_y_ratio > 1.0
        broadband_z_worsened = (after_diagnosis.broadband_z_ratio - before_diagnosis.broadband_z_ratio) > 0.12 and after_diagnosis.broadband_z_ratio > 1.0
        violation_worsened = violation_delta > self.regression_tolerance

        failed = (target_passed is False or after_diagnosis.has_clash
                  or (getattr(after_diagnosis, "support_or_dfm_violation", None) or 0.) > 0.
                  or max(after_diagnosis.broadband_y_ratio, after_diagnosis.broadband_z_ratio,
                         after_diagnosis.stress_ratio, after_diagnosis.deflection_ratio,
                         after_diagnosis.buckling_ratio) > 1.)
        is_negative_transfer = bool(failed or violation_worsened or buckling_worsened
                                    or broadband_y_worsened or broadband_z_worsened)

        boundary: AntiPatternBoundary | None = None
        if is_negative_transfer:
            if induced_clash:
                reason = "induced_geometric_clash"
            elif buckling_worsened:
                reason = "buckling_regression"
            elif broadband_y_worsened:
                reason = "broadband_y_regression"
            elif broadband_z_worsened:
                reason = "broadband_z_regression"
            elif failed and not violation_worsened:
                reason = "hard_gate_still_failed"
            else:
                reason = "worsened_governing_violation"

            severity = min(1.0, max(0.25, abs(violation_delta) + (0.60 if induced_clash else 0.0)))
            beta_increment = (3.5 if induced_clash else 2.2) * (0.75 + 0.50 * severity)
            excl = self.default_exclusion_radius if exclusion_radius is None else float(exclusion_radius)
            pen = self.default_penalty_radius if penalty_radius is None else float(penalty_radius)
            if pen < excl:
                pen = excl * 1.5

            boundary_id = "AP_" + sha256_canonical(
                {
                    "skill_id": skill_id,
                    "bridge_id": target_bridge_id,
                    "arrival_index": arrival_index,
                    "cluster": cluster,
                    "reason": reason,
                    "n_existing": len(self._boundaries),
                }
            )[:16]
            boundary = AntiPatternBoundary(
                boundary_id=boundary_id,
                skill_id=skill_id,
                regime_cluster=cluster,
                center_regime=target_regime,
                center_diagnosis=before_diagnosis,
                exclusion_radius=excl,
                penalty_radius=pen,
                failure_reason=reason,
                observed_violation_delta=violation_delta,
                induced_clash=induced_clash,
                source_bridge_id=target_bridge_id,
                arrival_index=arrival_index,
                severity=severity,
                engineering_release=False,
            )
            st.beta += beta_increment
            st.negative_events += 1
            if induced_clash:
                st.clash_events += 1
            st.last_reason = reason
            self._boundaries.append(boundary)

            should_trip = (
                (self.trip_on_clash and induced_clash)
                or (st.negative_events >= self.max_negative_events)
                or (st.posterior_mean < self.credibility_trip_threshold)
                or (st.prob_unreliable >= self.prob_unreliable_trip)
            )
            if should_trip:
                st.circuit_open = True
        else:
            improvement = max(0.0, before_score - after_score)
            alpha_increment = 1.0 + min(1.5, improvement)
            st.alpha += alpha_increment
            st.positive_events += 1
            st.last_reason = "verified_positive_transfer"

        self._feedback.add((arrival_index, target_bridge_id))
        return {
            "skill_id": skill_id,
            "regime_cluster": cluster,
            "is_negative_transfer": is_negative_transfer,
            "violation_delta": violation_delta,
            "induced_clash": induced_clash,
            "boundary_recorded": boundary.to_dict() if boundary is not None else None,
            "credibility": self.get_credibility(skill_id, cluster),
            "engineering_release": False,
        }

    def evaluate_suppression(
        self,
        *,
        skill_id: str,
        query_regime: BridgeRegimeFingerprint,
        query_diagnosis: FailureDiagnosisVector,
        precision_diag: np.ndarray | None = None,
        mechanism_action_class: str = "",
        target_regime: str = "",
    ) -> dict[str, Any]:
        """Evaluate circuit-breaker state and distance-based AntiPatternBoundary penalty."""
        cluster = query_regime.regime_cluster_id()
        cred = self.get_credibility(skill_id, cluster)
        if cred["circuit_open"]:
            return {
                "suppressed": True,
                "circuit_open": True,
                "negative_transfer_penalty": 0.0,
                "triggered_boundary_ids": [
                    b.boundary_id for b in self._boundaries if b.skill_id == skill_id and b.regime_cluster == cluster
                ],
                "credibility": cred,
                "engineering_release": False,
            }

        penalty_multiplier = 1.0
        triggered: list[str] = []
        suppressed = False
        for boundary in self._boundaries:
            same_mechanism = (boundary.mechanism_action_class
                              and boundary.mechanism_action_class == mechanism_action_class
                              and boundary.target_regime == target_regime)
            if boundary.skill_id != skill_id and not same_mechanism:
                continue
            r_dist = compute_regime_distance(query_regime, boundary.center_regime, precision_diag)
            d_dist = compute_diagnosis_distance(query_diagnosis, boundary.center_diagnosis)
            joint_dist = math.sqrt(r_dist * r_dist + 0.35 * d_dist * d_dist)
            if joint_dist <= boundary.exclusion_radius:
                suppressed = True
                penalty_multiplier = 0.0
                triggered.append(boundary.boundary_id)
                break
            if joint_dist < boundary.penalty_radius:
                span = max(1e-9, boundary.penalty_radius - boundary.exclusion_radius)
                frac = (joint_dist - boundary.exclusion_radius) / span
                local_pen = max(0.05, min(1.0, frac * (1.0 - 0.5 * boundary.severity)))
                if local_pen < penalty_multiplier:
                    penalty_multiplier = local_pen
                    triggered.append(boundary.boundary_id)

        return {
            "suppressed": suppressed,
            "circuit_open": False,
            "negative_transfer_penalty": float(penalty_multiplier),
            "triggered_boundary_ids": triggered,
            "credibility": cred,
            "engineering_release": False,
        }


class CausalSkillGraph:
    """Structured physics-failure-mode causal skill library with prefix-only ingestion and NT protection."""

    def __init__(
        self,
        *,
        breaker: NegativeTransferBreaker | None = None,
        regime_weight: float = 0.42,
        diagnosis_weight: float = 0.58,
        regime_scale: float = 2.1,
        use_mahalanobis: bool = True,
    ) -> None:
        if regime_weight < 0.0 or diagnosis_weight < 0.0 or (regime_weight + diagnosis_weight) <= 0.0:
            raise ValueError("Similarity weights must be non-negative and sum to > 0.")
        total_w = regime_weight + diagnosis_weight
        self.regime_weight = float(regime_weight / total_w)
        self.diagnosis_weight = float(diagnosis_weight / total_w)
        self.regime_scale = float(regime_scale)
        self.use_mahalanobis = bool(use_mahalanobis)
        self.breaker = breaker if breaker is not None else NegativeTransferBreaker()

        self._cards: list[CausalSkillCard] = []
        self._cards_by_id: dict[str, CausalSkillCard] = {}
        self._bridge_arrival: dict[str, int] = {}
        self._arrival_bridge: dict[int, str] = {}
        self._seen_bridge_ops: set[tuple[str, str]] = set()
        self._max_arrival_index: int = -1

    @property
    def cards(self) -> tuple[CausalSkillCard, ...]:
        return tuple(self._cards)

    @property
    def ingested_bridge_ids(self) -> tuple[str, ...]:
        return tuple(self._arrival_bridge[idx] for idx in sorted(self._arrival_bridge.keys()))

    def _precision_diag(self) -> np.ndarray | None:
        if not self.use_mahalanobis or len(self._cards) < 3:
            return None
        mat = np.vstack([encode_regime_continuous(c.regime_fingerprint) for c in self._cards])
        emp_var = np.var(mat, axis=0)
        # Regularized shrinkage toward unit physical scale so precision stays bounded and stable.
        reg_var = 0.50 * emp_var + 0.50 * np.ones_like(emp_var)
        reg_var = np.maximum(reg_var, 0.25)
        return 1.0 / reg_var

    def _default_regime_bounds(self, fp: BridgeRegimeFingerprint) -> dict[str, tuple[float, float]]:
        return {
            "span_to_depth_ratio": (fp.span_to_depth_ratio * 0.65, fp.span_to_depth_ratio * 1.45),
            "rail_count": (max(1.0, float(fp.rail_count) - 1.0), float(fp.rail_count) + 1.0),
            "asymmetry_ratio": (fp.asymmetry_ratio - 0.20, fp.asymmetry_ratio + 0.20),
            "barrier_height_ratio": (max(0.0, fp.barrier_height_ratio - 0.35), fp.barrier_height_ratio + 0.35),
            "slope_pct": (fp.slope_pct - 2.5, fp.slope_pct + 2.5),
            "wind_exposure_ratio": (max(0., fp.wind_exposure_ratio-1.), fp.wind_exposure_ratio+1.),
        }

    def ingest_completed_bridge(
        self,
        bridge_id: str,
        arrival_index: int,
        *,
        regime_fingerprint: BridgeRegimeFingerprint,
        failure_diagnosis: FailureDiagnosisVector,
        operator_sequence: Sequence[str],
        expected_delta_vector: Mapping[str, float],
        verified_zero_clash: bool,
        source_physics_sha256: str,
        mechanism_signature: Mapping[str, Any] | None = None,
        before_violation: float | None = None,
        after_violation: float | None = None,
        skill_id: str | None = None,
        source_passed: bool = True,
        solver_converged: bool = True,
        target_regime: str | None = None,
        mechanism_action_class: str | None = None,
        applicable_regime_bounds: Mapping[str, tuple[float, float]] | None = None,
        parameter_ratios: Mapping[str, float] | None = None,
    ) -> CausalSkillCard | AntiPatternBoundary:
        """Ingest a completed result. A failed source can only produce a boundary.

        Older callers attest to a passed source implicitly. An explicit failure
        in either the old mechanism signature or the new flag always wins.
        """
        if not isinstance(bridge_id, str) or not bridge_id.strip():
            raise ValueError("bridge_id must be a non-empty string.")
        if not isinstance(arrival_index, int) or isinstance(arrival_index, bool) or arrival_index < 0:
            raise ValueError(f"arrival_index must be an int >= 0, got {arrival_index!r}.")
        _require_digest(source_physics_sha256)
        if solver_converged is not True:
            raise ValueError("unconverged source cannot be ingested")
        if type(source_passed) is not bool or type(verified_zero_clash) is not bool:
            raise ValueError("source_passed and verified_zero_clash must be bool")
        signature = dict(mechanism_signature or {})
        if signature.get("engineering_release", False) is not False:
            raise ValueError("engineering_release must be false")
        if signature.get("solver_converged", True) is not True:
            raise ValueError("unconverged source cannot be ingested")
        if signature.get("verified_zero_clash", True) is not True:
            verified_zero_clash = False
        for key in ("source_pass", "source_passed"):
            if key in signature:
                if type(signature[key]) is not bool:
                    raise ValueError(f"{key} must be bool")
                source_passed = source_passed and signature[key]
        reported_after = signature.get("after_violation")
        for value in (before_violation, after_violation, reported_after):
            if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
                raise ValueError("violation must be finite")
        if reported_after is not None:
            after_violation = reported_after if after_violation is None else max(after_violation, reported_after)
        if not verified_zero_clash and source_passed:
            raise ValueError(
                f"Rejected promotion for bridge {bridge_id!r}: verified_zero_clash must be True."
            )
        if source_passed and before_violation is not None and after_violation is not None:
            if float(after_violation) >= float(before_violation) - 1e-9:
                raise ValueError(
                    f"Rejected non-improving skill promotion for {bridge_id!r}: "
                    f"after_violation ({after_violation}) >= before_violation ({before_violation})."
                )

        # Prefix monotonicity & bridge/index bijection checks.
        if arrival_index < self._max_arrival_index:
            raise CausalLeakageError(
                f"Out-of-order ingestion rejected: arrival_index={arrival_index} < "
                f"last_ingested={self._max_arrival_index} for bridge {bridge_id!r}."
            )
        if arrival_index in self._arrival_bridge and self._arrival_bridge[arrival_index] != bridge_id:
            raise CausalLeakageError(
                f"Arrival index collision at {arrival_index}: already occupied by "
                f"{self._arrival_bridge[arrival_index]!r}, cannot ingest {bridge_id!r}."
            )
        if bridge_id in self._bridge_arrival and self._bridge_arrival[bridge_id] != arrival_index:
            raise CausalLeakageError(
                f"Duplicate bridge ingestion rejected: {bridge_id!r} already ingested at "
                f"arrival_index={self._bridge_arrival[bridge_id]}."
            )

        ops_tuple = tuple(str(op).strip() for op in operator_sequence if str(op).strip())
        if not ops_tuple:
            raise ValueError("operator_sequence must be non-empty.")
        ops_hash = sha256_canonical(ops_tuple)
        if (bridge_id, ops_hash) in self._seen_bridge_ops:
            raise ValueError(f"Duplicate causal skill rejected for bridge={bridge_id!r}, ops={ops_tuple!r}.")

        cluster = regime_fingerprint.regime_cluster_id()
        action = _action_name(mechanism_action_class or signature.get("mechanism_action_class")
                              or _mechanism(failure_diagnosis.dominant_failure_mode, ops_tuple))
        target = target_regime or signature.get("target_regime") or failure_diagnosis.dominant_failure_mode
        if not source_passed or (after_violation is not None and after_violation > 0):
            before = failure_diagnosis.governing_violation_score() if before_violation is None else before_violation
            boundary = self.breaker.record_failed_source(
                bridge_id=bridge_id, arrival_index=arrival_index, regime=regime_fingerprint,
                diagnosis=failure_diagnosis, action=action, target_regime=target,
                physics_sha256=source_physics_sha256, operators_sha256=ops_hash,
                delta=after_violation-before if after_violation is not None else 0.,
                reason="source_hard_gate_failed" if not source_passed else "residual_violation",
                clashing=not verified_zero_clash)
            self._register_source(bridge_id, arrival_index, ops_hash)
            return boundary

        mech = signature or {
            "target_failure_mode": failure_diagnosis.dominant_failure_mode,
            "dominant_mse_subsystem": failure_diagnosis.dominant_mse_subsystem,
            "operator_count": len(ops_tuple),
            "levers": [op.split(":", 1)[0] for op in ops_tuple],
        }
        computed_id = skill_id or (
            "SK_"
            + sha256_canonical(
                {
                    "bridge_id": bridge_id,
                    "arrival_index": arrival_index,
                    "mode": failure_diagnosis.dominant_failure_mode,
                    "ops": list(ops_tuple),
                    "physics": source_physics_sha256,
                }
            )[:16]
        )
        if computed_id in self._cards_by_id:
            raise ValueError(f"Duplicate skill_id rejected: {computed_id!r}.")

        card = CausalSkillCard(
            skill_id=computed_id,
            source_bridge_id=bridge_id,
            arrival_index=arrival_index,
            regime_fingerprint=regime_fingerprint,
            regime_cluster=cluster,
            failure_diagnosis=failure_diagnosis,
            operator_sequence=ops_tuple,
            expected_delta_vector=expected_delta_vector,
            mechanism_signature=mech,
            verified_zero_clash=True,
            source_physics_sha256=source_physics_sha256,
            is_placebo=False,
            placebo_source_skill_id="",
            applicable_regime_bounds={**self._default_regime_bounds(regime_fingerprint),
                                      **dict(applicable_regime_bounds or {})},
            source_passed=source_passed, solver_converged=solver_converged, after_violation=after_violation,
            mechanism_action_class=action, target_regime=target,
            parameter_ratios=parameter_ratios if parameter_ratios is not None else signature.get("parameter_ratios", {}),
            engineering_release=False,
        )

        self._cards.append(card)
        self._cards_by_id[card.skill_id] = card
        self._register_source(bridge_id, arrival_index, ops_hash)
        return card

    def _register_source(self, bridge_id: str, arrival_index: int, ops_hash: str) -> None:
        self._bridge_arrival[bridge_id] = arrival_index
        self._arrival_bridge[arrival_index] = bridge_id
        self._seen_bridge_ops.add((bridge_id, ops_hash))
        self._max_arrival_index = max(self._max_arrival_index, arrival_index)

    def _narrow_card_bounds(self, skill_id: str, boundary: AntiPatternBoundary) -> None:
        """Narrow a skill card's documented applicable_regime_bounds away from a failing bridge."""
        card = self._cards_by_id.get(skill_id)
        if card is None:
            return
        src = card.regime_fingerprint
        fail = boundary.center_regime
        # A failure already outside the admissible box gets its own tapered
        # exclusion. Do not also shrink unrelated dimensions of a valid box.
        if not card.applies_to(fail):
            return
        new_bounds = {k: tuple(v) for k, v in card.applicable_regime_bounds.items()}
        for attr in ("span_to_depth_ratio", "asymmetry_ratio", "barrier_height_ratio", "slope_pct"):
            s_val = float(getattr(src, attr))
            f_val = float(getattr(fail, attr))
            if attr not in new_bounds:
                continue
            lo, hi = new_bounds[attr]
            mid = 0.5 * (s_val + f_val)
            if f_val > s_val and mid < hi:
                hi = max(s_val, mid)
            elif f_val < s_val and mid > lo:
                lo = min(s_val, mid)
            if lo <= hi:
                new_bounds[attr] = (lo, hi)

        updated = replace(card, applicable_regime_bounds=new_bounds)
        self._cards_by_id[skill_id] = updated
        for idx, existing in enumerate(self._cards):
            if existing.skill_id == skill_id:
                self._cards[idx] = updated
                break

    def record_transfer_outcome(
        self,
        *,
        skill_id: str,
        target_bridge_id: str,
        arrival_index: int,
        target_regime: BridgeRegimeFingerprint,
        before_diagnosis: FailureDiagnosisVector,
        after_diagnosis: FailureDiagnosisVector,
        exclusion_radius: float | None = None,
        penalty_radius: float | None = None,
        target_passed: bool | None = None,
    ) -> dict[str, Any]:
        """Record online transfer outcome, updating Bayesian credibility and narrowing bounds on failure."""
        if skill_id not in self._cards_by_id:
            raise KeyError(f"Unknown skill_id: {skill_id!r}.")
        result = self.breaker.record_outcome(
            skill_id=skill_id,
            target_bridge_id=target_bridge_id,
            arrival_index=arrival_index,
            target_regime=target_regime,
            before_diagnosis=before_diagnosis,
            after_diagnosis=after_diagnosis,
            exclusion_radius=exclusion_radius,
            penalty_radius=penalty_radius,
            target_passed=target_passed,
        )
        if result["is_negative_transfer"]:
            boundaries = self.breaker.list_boundaries(skill_id)
            if boundaries:
                self._narrow_card_bounds(skill_id, boundaries[-1])
        return result

    def retrieve(
        self,
        *,
        query_regime: BridgeRegimeFingerprint,
        query_diagnosis: FailureDiagnosisVector,
        top_k: int = 3,
        current_arrival_index: int | None = None,
        exclude_bridge_id: str | None = None,
        strict_prefix: bool = True,
        target_regime: str | None = None,
    ) -> tuple[RetrievalRecommendation, ...]:
        """Retrieve ranked Top-K structured causal skills weighted by physical similarity and credibility."""
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k!r}.")
        if strict_prefix and current_arrival_index is not None:
            leaking = [c.skill_id for c in self._cards if c.arrival_index >= current_arrival_index]
            leaking.extend(b.boundary_id for b in self.breaker.list_boundaries()
                           if b.arrival_index >= current_arrival_index)
            leaking.extend(bridge for idx, bridge in self.breaker._feedback if idx >= current_arrival_index)
            if leaking:
                raise CausalLeakageError(
                    f"Prefix leakage detected at current_arrival_index={current_arrival_index}: "
                    f"graph contains future/same-step skills {leaking}."
                )
        if strict_prefix and exclude_bridge_id:
            if exclude_bridge_id in self._bridge_arrival or any(
                    bridge == exclude_bridge_id for _, bridge in self.breaker._feedback):
                raise CausalLeakageError(
                    f"Same-bridge leakage detected: target bridge {exclude_bridge_id!r} already in graph."
                )

        precision = self._precision_diag()
        scored: list[tuple[float, dict[str, Any]]] = []
        targets = {target_regime} if target_regime else {
            query_diagnosis.dominant_failure_mode, query_regime.regime_cluster_id(),
            getattr(query_diagnosis, "failure_regime", None)}

        for card in self._cards:
            if exclude_bridge_id and card.source_bridge_id == exclude_bridge_id:
                continue
            if current_arrival_index is not None and card.arrival_index >= current_arrival_index:
                continue
            if card.target_regime not in targets or not card.applies_to(query_regime):
                continue

            nt = self.breaker.evaluate_suppression(
                skill_id=card.skill_id,
                query_regime=query_regime,
                query_diagnosis=query_diagnosis,
                precision_diag=precision,
                mechanism_action_class=card.mechanism_action_class,
                target_regime=card.target_regime,
            )
            if nt["suppressed"] or nt["circuit_open"]:
                continue

            r_dist = compute_regime_distance(query_regime, card.regime_fingerprint, precision)
            r_sim = math.exp(-r_dist / max(self.regime_scale, 1e-6))
            d_cos = compute_diagnosis_cosine(query_diagnosis, card.failure_diagnosis)
            d_dist = compute_diagnosis_distance(query_diagnosis, card.failure_diagnosis)

            mode_match = card.failure_diagnosis.dominant_failure_mode == query_diagnosis.dominant_failure_mode
            mse_match = card.failure_diagnosis.dominant_mse_subsystem == query_diagnosis.dominant_mse_subsystem
            mode_factor = 1.0 if mode_match else 0.30
            mse_bonus = 0.08 if mse_match else 0.0

            phys_sim = min(
                1.0,
                max(0.0, self.diagnosis_weight * max(0.0, d_cos) * mode_factor + self.regime_weight * r_sim + mse_bonus),
            )
            cred = nt["credibility"]
            post_cred = float(cred["posterior_credibility"])
            nt_pen = float(nt["negative_transfer_penalty"])
            # A broad posterior should not outrank a well-supported mechanism
            # solely because its posterior mean is high.
            lower, upper = cred["credible_interval_95"]
            eff_score = float(phys_sim * (post_cred + lower) / 2. * nt_pen)

            matched_mechanism = {
                "failure_mode_match": mode_match,
                "query_failure_mode": query_diagnosis.dominant_failure_mode,
                "card_failure_mode": card.failure_diagnosis.dominant_failure_mode,
                "dominant_mse_subsystem_match": mse_match,
                "query_dominant_mse_subsystem": query_diagnosis.dominant_mse_subsystem,
                "card_dominant_mse_subsystem": card.failure_diagnosis.dominant_mse_subsystem,
                "regime_distance": round(r_dist, 6),
                "diagnosis_distance": round(d_dist, 6),
                "diagnosis_cosine": round(d_cos, 6),
                "negative_transfer_penalty": round(nt_pen, 6),
                "triggered_boundary_ids": list(nt["triggered_boundary_ids"]),
                "matched_levers": [card.mechanism_action_class],
                "target_regime": card.target_regime,
                "mechanism_action_class": card.mechanism_action_class,
                "credible_interval_95": [lower, upper],
                "requires_target_verification": True,
            }
            scored.append(
                (
                    eff_score,
                    {
                        "card": card,
                        "phys_sim": phys_sim,
                        "r_dist": r_dist,
                        "d_cos": d_cos,
                        "cred": cred,
                        "nt_pen": nt_pen,
                        "eff_score": eff_score,
                        "matched_mechanism": matched_mechanism,
                    },
                )
            )

        scored.sort(key=lambda item: (-item[0], item[1]["r_dist"], item[1]["card"].skill_id))
        recs: list[RetrievalRecommendation] = []
        for rank_idx, (_, info) in enumerate(scored[:top_k], start=1):
            card = info["card"]
            cred = info["cred"]
            recs.append(
                RetrievalRecommendation(
                    rank=rank_idx,
                    skill_id=card.skill_id,
                    source_bridge_id=card.source_bridge_id,
                    regime_cluster=card.regime_cluster,
                    dominant_failure_mode=card.failure_diagnosis.dominant_failure_mode,
                    operator_sequence=_template_operators(card.mechanism_action_class),
                    target_regime=card.target_regime,
                    mechanism_action_class=card.mechanism_action_class,
                    applicable_regime_bounds=card.applicable_regime_bounds,
                    parameter_ratios=card.parameter_ratios,
                    credible_interval_95=cred["credible_interval_95"],
                    expected_delta_vector=card.expected_delta_vector,
                    matched_mechanism=info["matched_mechanism"],
                    physical_similarity=info["phys_sim"],
                    regime_distance=info["r_dist"],
                    diagnosis_cosine=info["d_cos"],
                    posterior_credibility=float(cred["posterior_credibility"]),
                    credibility_alpha=float(cred["alpha"]),
                    credibility_beta=float(cred["beta"]),
                    negative_transfer_penalty=info["nt_pen"],
                    effective_score=info["eff_score"],
                    circuit_open=False,
                    is_placebo=card.is_placebo,
                    advisory_only=True,
                    engineering_release=False,
                )
            )
        return tuple(recs)

    def payload_token_summary(self) -> dict[str, Any]:
        """Compute structural card count & serialized payload size for length-matching audits."""
        op_counts = [len(c.operator_sequence) for c in self._cards]
        delta_counts = [len(c.expected_delta_vector) for c in self._cards]
        core_payloads = [
            canonical_json(
                {
                    "regime": c.regime_fingerprint.to_dict(),
                    "diagnosis": c.failure_diagnosis.to_dict(),
                    "operator_sequence": list(c.operator_sequence),
                    "expected_delta_vector": dict(c.expected_delta_vector),
                }
            )
            for c in self._cards
        ]
        return {
            "card_count": len(self._cards),
            "total_operators": sum(op_counts),
            "total_delta_entries": sum(delta_counts),
            "total_core_payload_chars": sum(len(p) for p in core_payloads),
            "engineering_release": False,
        }


def _find_mode_mismatched_permutation(cards: Sequence[CausalSkillCard], seed: int) -> list[int]:
    """Deterministically build a permutation maximizing physical failure-mode mismatch."""
    n = len(cards)
    if n <= 1:
        return list(range(n))

    rng = random.Random(seed)
    indices = list(range(n))
    modes = [c.failure_diagnosis.dominant_failure_mode for c in cards]
    ops = [c.operator_sequence for c in cards]

    # Greedy deterministic assignment preferring different failure mode AND different operator sequence,
    # followed by deterministic 2-opt swaps to eliminate any remaining self/same-mode matches.
    remaining = list(indices)
    rng.shuffle(remaining)
    perm = [-1] * n
    order = list(indices)
    rng.shuffle(order)

    for i in order:
        candidates = [j for j in remaining if j != i and modes[j] != modes[i] and ops[j] != ops[i]]
        if not candidates:
            candidates = [j for j in remaining if j != i and modes[j] != modes[i]]
        if not candidates:
            candidates = [j for j in remaining if j != i]
        if not candidates:
            candidates = list(remaining)
        chosen = candidates[0]
        perm[i] = chosen
        remaining.remove(chosen)

    # Local 2-opt refinement to maximize (mode mismatch, operator mismatch, non-identity).
    def pair_score(i: int, j: int) -> tuple[int, int, int]:
        return (int(modes[j] != modes[i]), int(ops[j] != ops[i]), int(j != i))

    for _ in range(4 * n):
        improved = False
        for i in range(n):
            for k in range(i + 1, n):
                cur = (
                    pair_score(i, perm[i])[0] + pair_score(k, perm[k])[0],
                    pair_score(i, perm[i])[1] + pair_score(k, perm[k])[1],
                    pair_score(i, perm[i])[2] + pair_score(k, perm[k])[2],
                )
                swp = (
                    pair_score(i, perm[k])[0] + pair_score(k, perm[i])[0],
                    pair_score(i, perm[k])[1] + pair_score(k, perm[i])[1],
                    pair_score(i, perm[k])[2] + pair_score(k, perm[i])[2],
                )
                if swp > cur:
                    perm[i], perm[k] = perm[k], perm[i]
                    improved = True
        if not improved:
            break
    return perm


def build_shuffled_placebo_graph(
    source_graph: CausalSkillGraph,
    *,
    seed: int = 20261228,
) -> CausalSkillGraph:
    """Create a deterministic length-matched, mechanism-mismatched placebo CausalSkillGraph.

    Preserves exact card count, arrival indices, regime/diagnosis keys, operator multiset,
    and structural payload length while deterministically permuting operator remedies and
    expected delta vectors across mismatched physical failure modes.
    """
    cards = source_graph.cards
    placebo_breaker = NegativeTransferBreaker(
        prior_alpha=source_graph.breaker.prior_alpha,
        prior_beta=source_graph.breaker.prior_beta,
        credibility_trip_threshold=source_graph.breaker.credibility_trip_threshold,
        prob_unreliable_trip=source_graph.breaker.prob_unreliable_trip,
        max_negative_events=source_graph.breaker.max_negative_events,
        trip_on_clash=source_graph.breaker.trip_on_clash,
        default_exclusion_radius=source_graph.breaker.default_exclusion_radius,
        default_penalty_radius=source_graph.breaker.default_penalty_radius,
        regression_tolerance=source_graph.breaker.regression_tolerance,
    )
    placebo = CausalSkillGraph(
        breaker=placebo_breaker,
        regime_weight=source_graph.regime_weight,
        diagnosis_weight=source_graph.diagnosis_weight,
        regime_scale=source_graph.regime_scale,
        use_mahalanobis=source_graph.use_mahalanobis,
    )
    if not cards:
        return placebo

    perm = _find_mode_mismatched_permutation(cards, seed=seed)
    for host_idx, donor_idx in enumerate(perm):
        host = cards[host_idx]
        donor = cards[donor_idx]
        placebo_id = "PL_" + sha256_canonical(
            {"host": host.skill_id, "donor": donor.skill_id, "seed": seed}
        )[:16]
        mech = {
            "target_failure_mode": host.failure_diagnosis.dominant_failure_mode,
            "dominant_mse_subsystem": host.failure_diagnosis.dominant_mse_subsystem,
            "donor_failure_mode": donor.failure_diagnosis.dominant_failure_mode,
            "operator_count": len(donor.operator_sequence),
            "levers": [op.split(":", 1)[0] for op in donor.operator_sequence],
            "mechanism_mismatched_placebo": True,
        }
        placebo_card = CausalSkillCard(
            skill_id=placebo_id,
            source_bridge_id=host.source_bridge_id,
            arrival_index=host.arrival_index,
            regime_fingerprint=host.regime_fingerprint,
            regime_cluster=host.regime_cluster,
            failure_diagnosis=host.failure_diagnosis,
            operator_sequence=donor.operator_sequence,
            expected_delta_vector=donor.expected_delta_vector,
            mechanism_signature=mech,
            verified_zero_clash=host.verified_zero_clash,
            source_physics_sha256=host.source_physics_sha256,
            is_placebo=True,
            placebo_source_skill_id=donor.skill_id,
            applicable_regime_bounds=dict(host.applicable_regime_bounds),
            target_regime=host.target_regime,
            mechanism_action_class=donor.mechanism_action_class,
            parameter_ratios=donor.parameter_ratios,
            engineering_release=False,
        )
        placebo._cards.append(placebo_card)
        placebo._cards_by_id[placebo_card.skill_id] = placebo_card
        placebo._register_source(host.source_bridge_id, host.arrival_index, sha256_canonical(donor.operator_sequence))

    return placebo
