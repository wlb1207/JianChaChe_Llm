"""Two-stage safety screening & verified online active-learning loop.

Implements ``TwoStageSafetyScreener``:
- ``SAFE_PASS``: ``P_safe >= 0.95`` AND predictive ``sigma <= sigma_ood_threshold``
  (plus in-domain local support); zero solver call.
- ``SAFE_PRUNE``: ``P_unsafe >= 0.99`` (provably unsafe pruning audited for
  ``< 2%`` false-reject of truly feasible designs); zero solver call.
- ``ABSTAIN_OOD``: invokes real solver callback, admits ONLY converged and
  zero-clash observations (accepting both feasible and mechanically infeasible
  negative observations while strictly rejecting clashing or unconverged runs),
  performs incremental online posterior update on ``ModalSpacePIGP``, and logs
  schema-validated ``EvolutionEvent`` entries aligned with ``m4_facade`` WPF
  badges (``CALIBRATING | EVOLVED_IN_DOMAIN | ABSTAIN_OOD``).

Also provides ``run_screening_ablation`` for budget-matched ON vs OFF audits.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
import math
from pathlib import Path
import time
from typing import Any

from .modal_pigp import ModalSpacePIGP
from .lobo_benchmark import predict_designs
from .schema import (
    DEFAULT_SAFETY_LIMITS,
    ENGINEERING_RELEASE,
    RESPONSE_CHANNELS,
    SUPPORT_CHANNELS,
    EvolutionEvent,
    ModalStateObservation,
    SafetyLimits,
    ScreeningAblationReport,
    ScreeningDecision,
    SurrogatePrediction,
    canonical_sha256,
    require,
)


def _extract_candidate_meta(
    candidate: ModalStateObservation | Mapping[str, Any],
    index: int,
) -> tuple[str, str, str, dict[str, float], float | None, str | None]:
    """Extract only pre-solve metadata & descriptors (never peeking at true responses)."""
    if isinstance(candidate, ModalStateObservation):
        return (
            candidate.observation_id,
            candidate.bridge_id,
            candidate.topology_family,
            dict(candidate.descriptors),
            float(candidate.stress_limit_mpa),
            candidate.prescription_id,
        )
    require(isinstance(candidate, Mapping), f"unsupported candidate type: {type(candidate).__name__}")
    require(candidate.get("engineering_release", False) is False, "engineering_release must be False")
    obs_id = str(candidate.get("observation_id") or f"cand_{index:04d}")
    bridge_id = str(candidate.get("bridge_id") or "bridge_unknown")
    topo = str(candidate.get("topology_family") or "unspecified_topology")
    descs = candidate.get("descriptors")
    require(isinstance(descs, Mapping) and len(descs) > 0, f"candidate {obs_id!r} missing descriptors mapping")
    stress_lim = candidate.get("stress_limit_mpa")
    stress_override = None if stress_lim is None else float(stress_lim)
    prescription_id = candidate.get("prescription_id")
    presc = None if prescription_id is None else str(prescription_id)
    return obs_id, bridge_id, topo, {str(k): float(v) for k, v in descs.items()}, stress_override, presc


def _missing_query_channels(candidate: ModalStateObservation | Mapping[str, Any]) -> tuple[str, ...]:
    """Use availability only. A legacy DOE mapping can predate the optional keys entirely."""
    if isinstance(candidate, ModalStateObservation):
        return candidate.unobserved_channels
    explicit = candidate.get("unobserved_channels", ())
    status = candidate.get("channel_status", {})
    missing = {k for k in SUPPORT_CHANNELS if k in explicit or status.get(k) == "UNOBSERVED"
               or (k in candidate and candidate[k] is None)}
    if any(k in candidate for k in ("modal_state", "hz", "participation_z", "mechanically_safe", "t3_failures")):
        blocks = [candidate]
        for key in ("modal_state", "row", "result", "metrics"):
            blocks.extend(b[key] for b in tuple(blocks) if isinstance(b.get(key), Mapping))

        def present(key):
            return any(block.get(key) is not None for block in blocks)

        if not (present("min_rail_kn") or present("rail_kn")):
            missing.add("min_rail_kn")
        if not (present("min_seat_kn") or present("seat_kn")):
            missing.add("min_seat_kn")
        if not (present("min_overturning_margin") or all(present(k) for k in ("k_nom", "k_105", "k_park"))):
            missing.add("min_overturning_margin")
    return tuple(k for k in SUPPORT_CHANNELS if k in missing)


def _normalized_error(
    prediction: SurrogatePrediction,
    observation: ModalStateObservation,
    limits: SafetyLimits,
) -> float:
    """Dimensionless mean absolute error normalized by per-channel safety limits."""
    ch_limits = limits.as_channel_dict(stress_limit_override=observation.stress_limit_mpa)
    truth = observation.response_dict()
    errs = [abs(prediction.mean[ch] - truth[ch]) / (ch_limits[ch] or 1.)
            for ch in RESPONSE_CHANNELS if ch in truth and ch in prediction.mean]
    return float(sum(errs) / len(errs))


def _evaluate_probe_mae(
    surrogate: ModalSpacePIGP,
    probe: Sequence[ModalStateObservation],
    limits: SafetyLimits,
    trace: dict | None = None,
    key: str = "",
) -> float:
    """Evaluate mean normalized MAE on an untouched held-out probe set."""
    preds = predict_designs(surrogate, probe, limits, include_damping_sensitivity=False)
    if trace is not None:
        trace[key] = {p.observation_id: p.mean for p in preds}
    errs = [_normalized_error(pred, obs, limits) for pred, obs in zip(preds, probe)]
    return float(sum(errs) / len(errs))


class TwoStageSafetyScreener:
    """Conservative two-stage safety screener with verified online GP evolution."""

    def __init__(
        self,
        surrogate: ModalSpacePIGP | None = None,
        *,
        limits: SafetyLimits = DEFAULT_SAFETY_LIMITS,
        p_safe_pass_threshold: float = 0.95,
        p_unsafe_prune_threshold: float = 0.99,
        sigma_ood_threshold: float = 0.25,
        prune_sigma_multiplier: float = 2.25,
        support_distance_threshold: float = 2.10,
        min_bank_for_decision: int = 5,
        min_bank_for_evolved: int = 8,
        evolved_abstention_cap: float = 0.65,
        abstention_window: int = 12,
        trial_id: str = "l4_screening",
    ) -> None:
        require(0.5 < p_safe_pass_threshold <= 1.0, "p_safe_pass_threshold must be in (0.5, 1]")
        require(0.5 < p_unsafe_prune_threshold <= 1.0, "p_unsafe_prune_threshold must be in (0.5, 1]")
        require(sigma_ood_threshold > 0.0, "sigma_ood_threshold must be > 0")
        require(prune_sigma_multiplier >= 1.0, "prune_sigma_multiplier must be >= 1.0")
        require(min_bank_for_decision >= 2, "min_bank_for_decision must be >= 2")
        require(min_bank_for_evolved >= min_bank_for_decision, "min_bank_for_evolved must be >= min_bank_for_decision")
        require(abstention_window >= 1, "abstention_window must be >= 1")

        self.surrogate = ModalSpacePIGP() if surrogate is None else surrogate
        self.limits = limits
        self.p_safe_pass_threshold = float(p_safe_pass_threshold)
        self.p_unsafe_prune_threshold = float(p_unsafe_prune_threshold)
        self.sigma_ood_threshold = float(sigma_ood_threshold)
        self.prune_sigma_multiplier = float(prune_sigma_multiplier)
        self.support_distance_threshold = float(support_distance_threshold)
        self.min_bank_for_decision = int(min_bank_for_decision)
        self.min_bank_for_evolved = int(min_bank_for_evolved)
        self.evolved_abstention_cap = float(evolved_abstention_cap)
        self.abstention_window = int(abstention_window)
        self.trial_id = str(trial_id)

        self._step_counter: int = 0
        self._abstain_history: list[bool] = []
        self._ingested_hashes = {r["physics_sha256"] for r in self.surrogate.observation_index}
        self.decisions: list[ScreeningDecision] = []
        self.evolution_events: list[EvolutionEvent] = []
        self.rejected_observations: list[dict[str, Any]] = []

    def save_cache(self, path: str | Path) -> str:
        """Save policy, admission history, events and fitted GP state together."""
        from .cache import save_screener
        return save_screener(self, path)

    @classmethod
    def load_cache(cls, path: str | Path, *, expected_bank_sha256: str | None = None,
                   expected_payload_sha256: str | None = None) -> TwoStageSafetyScreener:
        from .cache import load_screener
        return load_screener(path, expected_bank_sha256, expected_payload_sha256)

    def update_online(self, observation: ModalStateObservation) -> TwoStageSafetyScreener:
        """Admit a verified result or replay it once, without fabricating a decision or event."""
        require(observation.is_admissible_for_training(), "unconverged or clashing observation")
        require(observation.physics_sha256 not in self._ingested_hashes, "duplicate_physics_sha256")
        self.surrogate.update_online(observation)
        self._ingested_hashes.add(observation.physics_sha256)
        return self

    def seed_bank(self, initial_observations: Sequence[ModalStateObservation]) -> int:
        """Fit initial surrogate strictly on converged, zero-clash seed observations."""
        admissible: list[ModalStateObservation] = []
        known = {r["physics_sha256"]: r["observation_sha256"]
                 for r in self.surrogate.observation_index}
        for obs in initial_observations:
            if obs.engineering_release is not False:
                raise ValueError("engineering_release must be False")
            if not obs.is_admissible_for_training():
                self.rejected_observations.append(
                    {
                        "observation_id": obs.observation_id,
                        "bridge_id": obs.bridge_id,
                        "reason": "seed_not_converged_or_clash",
                        "engineering_release": False,
                    }
                )
                continue
            if obs.physics_sha256 in known:
                require(known[obs.physics_sha256] == canonical_sha256(obs),
                        "stale training bank: changed result for existing physics SHA-256, refit required")
                continue
            known[obs.physics_sha256] = canonical_sha256(obs)
            admissible.append(obs)
        if admissible and not self.surrogate.bank_size:
            self.surrogate.fit(admissible)
            self._ingested_hashes = set(known)
        else:
            for obs in admissible:
                self.update_online(obs)
        return len(admissible)

    @property
    def current_abstention_rate(self) -> float:
        """Sliding-window abstention rate over the most recent screening decisions."""
        if not self._abstain_history:
            return 1.0
        window = self._abstain_history[-self.abstention_window :]
        return float(sum(1 for flag in window if flag) / len(window))

    def _effective_limits(self, stress_override: float | None) -> SafetyLimits:
        if stress_override is None or math.isclose(stress_override, self.limits.max_stress_mpa):
            return self.limits
        return replace(self.limits, max_stress_mpa=stress_override)

    def classify_prediction(self, pred: SurrogatePrediction) -> tuple[str, tuple[str, ...]]:
        """Classify a ``SurrogatePrediction`` into ``SAFE_PASS | SAFE_PRUNE | ABSTAIN_OOD``."""
        missing = set(pred.unobserved_channels) | set(self.surrogate.unobserved_channels)
        missing.update(flag.removeprefix("UNOBSERVED:") for flag in pred.ood_flags
                       if flag.startswith("UNOBSERVED:"))
        if missing:
            return "ABSTAIN_OOD", tuple(f"UNOBSERVED:{ch}" for ch in RESPONSE_CHANNELS if ch in missing)
        bank_ready = self.surrogate.bank_size >= self.min_bank_for_decision
        sigma_ok = pred.normalized_sigma <= self.sigma_ood_threshold
        sup_ok = (
            pred.support_distance is not None
            and pred.support_distance <= self.support_distance_threshold
        )

        if bank_ready and pred.p_safe >= self.p_safe_pass_threshold and sigma_ok and sup_ok:
            return "SAFE_PASS", ("p_safe_ge_threshold", "sigma_within_ood_bound", "in_domain_support")

        prune_sigma_ok = pred.normalized_sigma <= self.prune_sigma_multiplier * self.sigma_ood_threshold
        prune_sup_ok = (
            pred.support_distance is not None
            and pred.support_distance <= 1.5 * self.support_distance_threshold
        )
        if bank_ready and pred.p_unsafe >= self.p_unsafe_prune_threshold and prune_sigma_ok and prune_sup_ok:
            return "SAFE_PRUNE", ("p_unsafe_ge_prune_threshold", "probabilistic_screen")

        reasons: list[str] = []
        if not bank_ready:
            reasons.append("insufficient_bank_size")
        if not sigma_ok:
            reasons.append("predictive_sigma_above_ood_threshold")
        if not sup_ok:
            reasons.append("support_distance_ood")
        if pred.p_safe < self.p_safe_pass_threshold and pred.p_unsafe < self.p_unsafe_prune_threshold:
            reasons.append("ambiguous_safety_probability")
        if not reasons:
            reasons.append("conservative_abstention_fallback")
        return "ABSTAIN_OOD", tuple(reasons)

    def screen_and_step(
        self,
        candidate: ModalStateObservation | Mapping[str, Any],
        *,
        solver_callback: Callable[[Any], ModalStateObservation],
        heldout_probe: Sequence[ModalStateObservation] | None = None,
        trace: dict | None = None,
    ) -> ScreeningDecision:
        """Screen one candidate; on ``ABSTAIN_OOD``, call solver and update online if valid."""
        obs_id, bridge_id, topo, descs, stress_override, cand_presc = _extract_candidate_meta(
            candidate, self._step_counter + 1
        )
        eff_limits = self._effective_limits(stress_override)

        # Predict strictly from pre-solve descriptors (zero response peeking).
        raw_pred = self.surrogate.predict(descs, limits=eff_limits)
        pred = SurrogatePrediction(
            model_name=raw_pred.model_name,
            mean=raw_pred.mean,
            std=raw_pred.std,
            q025=raw_pred.q025,
            q975=raw_pred.q975,
            channel_p_safe=raw_pred.channel_p_safe,
            p_safe=raw_pred.p_safe,
            p_unsafe=raw_pred.p_unsafe,
            normalized_sigma=raw_pred.normalized_sigma,
            observation_id=obs_id,
            bridge_id=bridge_id,
            topology_family=topo,
            modal_hz_mean=raw_pred.modal_hz_mean,
            modal_hz_std=raw_pred.modal_hz_std,
            broadband_damping_sensitivity=raw_pred.broadband_damping_sensitivity,
            support_distance=raw_pred.support_distance,
            ood_flags=raw_pred.ood_flags,
            engineering_release=False,
        )

        # Historical records may be incomplete even when the bank is complete.
        # Keep pre-solve descriptor-only requests distinct from an explicit null.
        pred = pred.with_unobserved(_missing_query_channels(candidate))
        action, reasons = self.classify_prediction(pred)
        if action == "SAFE_PASS" and isinstance(candidate, Mapping) and candidate.get("over_mass_cap"):
            # The bill of materials is available before analysis. A model of
            # the mechanical channels cannot certify a known mass-cap violation.
            action, reasons = "ABSTAIN_OOD", ("presolve_mass_cap_exceeded",)
        self._step_counter += 1
        self._abstain_history.append(action == "ABSTAIN_OOD")
        decision_key = canonical_sha256([self.trial_id, self._step_counter, obs_id, action])[:16]
        decision_id = f"DEC_{decision_key}"

        if action in ("SAFE_PASS", "SAFE_PRUNE"):
            decision = ScreeningDecision(
                decision_id=decision_id,
                observation_id=obs_id,
                bridge_id=bridge_id,
                topology_family=topo,
                action=action,
                p_safe=pred.p_safe,
                p_unsafe=pred.p_unsafe,
                predictive_sigma=pred.normalized_sigma,
                sigma_ood_threshold=self.sigma_ood_threshold,
                reasons=reasons,
                solver_invoked=False,
                observation_admitted=False,
                prediction=pred,
                rejection_reason=None,
                evolution_event_id=None,
                engineering_release=False,
            )
            self.decisions.append(decision)
            return decision

        # ABSTAIN_OOD -> invoke real solver callback.
        solved_obs = solver_callback(candidate)
        require(isinstance(solved_obs, ModalStateObservation), "solver_callback must return ModalStateObservation")
        require(solved_obs.engineering_release is False, "solver observation must have engineering_release=False")

        # Strict admission gate: converged AND zero-clash only (infeasible physics IS allowed).
        rejection_reason: str | None = None
        if (solved_obs.observation_id != obs_id or solved_obs.bridge_id != bridge_id
                or solved_obs.topology_family != topo or solved_obs.descriptors != descs):
            rejection_reason = "foreign_solver_result"
        elif solved_obs.physics_sha256 in self._ingested_hashes:
            rejection_reason = "duplicate_physics_sha256"
        elif not solved_obs.solver_converged and not solved_obs.zero_clash_verified:
            rejection_reason = "solver_unconverged_and_clash_detected"
        elif not solved_obs.solver_converged:
            rejection_reason = "solver_unconverged"
        elif not solved_obs.zero_clash_verified:
            rejection_reason = "clash_detected"

        if rejection_reason is not None:
            self.rejected_observations.append(
                {
                    "decision_id": decision_id,
                    "observation_id": solved_obs.observation_id,
                    "bridge_id": solved_obs.bridge_id,
                    "topology_family": solved_obs.topology_family,
                    "physics_sha256": solved_obs.physics_sha256,
                    "solver_converged": solved_obs.solver_converged,
                    "zero_clash_verified": solved_obs.zero_clash_verified,
                    "rejection_reason": rejection_reason,
                    "engineering_release": False,
                }
            )
            decision = ScreeningDecision(
                decision_id=decision_id,
                observation_id=solved_obs.observation_id,
                bridge_id=solved_obs.bridge_id,
                topology_family=solved_obs.topology_family,
                action="ABSTAIN_OOD",
                p_safe=pred.p_safe,
                p_unsafe=pred.p_unsafe,
                predictive_sigma=pred.normalized_sigma,
                sigma_ood_threshold=self.sigma_ood_threshold,
                reasons=reasons,
                solver_invoked=True,
                observation_admitted=False,
                prediction=pred,
                rejection_reason=rejection_reason,
                evolution_event_id=None,
                engineering_release=False,
            )
            self.decisions.append(decision)
            return decision

        # Measure pre-update errors honestly.
        obs_limits = self._effective_limits(solved_obs.stress_limit_mpa)
        before_sigma = float(pred.normalized_sigma)
        assimilated_mae_before = _normalized_error(pred, solved_obs, obs_limits)
        if heldout_probe:
            heldout_mae_before = _evaluate_probe_mae(
                self.surrogate, heldout_probe, self.limits, trace, "probe_before")
            error_scope = "heldout_probe_mae"
        else:
            heldout_mae_before = assimilated_mae_before
            error_scope = "assimilated point, not out-of-fold"

        # Online posterior update.
        self.update_online(solved_obs)

        # Post-update telemetry.
        after_pred = self.surrogate.predict(solved_obs.descriptors, limits=obs_limits)
        if trace is not None:
            trace["posterior"] = after_pred.to_dict()
        after_sigma = float(after_pred.normalized_sigma)
        assimilated_mae_after = _normalized_error(after_pred, solved_obs, obs_limits)
        if heldout_probe:
            heldout_mae_after = _evaluate_probe_mae(
                self.surrogate, heldout_probe, self.limits, trace, "probe_after")
        else:
            heldout_mae_after = assimilated_mae_after

        abst_rate = self.current_abstention_rate
        if after_pred.unobserved_channels or after_sigma > self.sigma_ood_threshold:
            badge = "ABSTAIN_OOD"
        elif self.surrogate.bank_size < self.min_bank_for_evolved or abst_rate > self.evolved_abstention_cap:
            badge = "CALIBRATING"
        else:
            badge = "EVOLVED_IN_DOMAIN"

        ev_key = canonical_sha256([self.trial_id, solved_obs.physics_sha256, self.surrogate.bank_size])[:16]
        event = EvolutionEvent(
            event_id=f"EV_{ev_key}",
            bridge_id=solved_obs.bridge_id,
            topology_family=solved_obs.topology_family,
            trigger_reason=reasons,
            before_sigma=before_sigma,
            after_sigma=after_sigma,
            heldout_mae_before=heldout_mae_before,
            heldout_mae_after=heldout_mae_after,
            assimilated_mae_before=assimilated_mae_before,
            assimilated_mae_after=assimilated_mae_after,
            p_safe_before=pred.p_safe,
            p_safe_after=after_pred.p_safe,
            abstention_rate=abst_rate,
            status=badge,
            new_causal_memory_id=f"CM_{ev_key}",
            zero_clash_verified=True,
            solver_converged=True,
            verified_physics_sha256=solved_obs.physics_sha256,
            bank_size_after=self.surrogate.bank_size,
            prescription_id=solved_obs.prescription_id or cand_presc,
            error_scope=error_scope,
            engineering_release=False,
        )
        self.evolution_events.append(event)

        decision = ScreeningDecision(
            decision_id=decision_id,
            observation_id=solved_obs.observation_id,
            bridge_id=solved_obs.bridge_id,
            topology_family=solved_obs.topology_family,
            action="ABSTAIN_OOD",
            p_safe=pred.p_safe,
            p_unsafe=pred.p_unsafe,
            predictive_sigma=pred.normalized_sigma,
            sigma_ood_threshold=self.sigma_ood_threshold,
            reasons=reasons,
            solver_invoked=True,
            observation_admitted=True,
            prediction=pred,
            rejection_reason=None,
            evolution_event_id=event.event_id,
            engineering_release=False,
        )
        self.decisions.append(decision)
        return decision

    def export_m4_facade_events(self) -> list[dict[str, Any]]:
        """Export all verified evolution events as ``m4_facade``-compatible JSON dicts."""
        return [ev.to_m4_facade_dict() for ev in self.evolution_events]


def run_screening_ablation(
    candidates: Sequence[ModalStateObservation | Mapping[str, Any]],
    solver_callback: Callable[[Any], ModalStateObservation],
    *,
    initial_observations: Sequence[ModalStateObservation] = (),
    heldout_probe: Sequence[ModalStateObservation] | None = None,
    limits: SafetyLimits = DEFAULT_SAFETY_LIMITS,
    screener_kwargs: Mapping[str, Any] | None = None,
    surrogate_kwargs: Mapping[str, Any] | None = None,
    solver_cost_s_per_call: float | None = None,
    ablation_id: str = "l4_screening_ablation",
) -> ScreeningAblationReport:
    """Run strict budget-matched ON vs OFF ablation over identical candidates.

    - OFF arm invokes ``solver_callback`` on 100% of candidates (ground truth).
    - ON arm runs ``TwoStageSafetyScreener`` (only invoking ``solver_callback``
      on ``ABSTAIN_OOD``) and audits every ``SAFE_PASS`` for unsafe false-pass
      rate (target ``0%``) and every ``SAFE_PRUNE`` for good-topology
      false-reject rate (target ``< 2%``).
    """
    cand_list = list(candidates)
    require(len(cand_list) > 0, "candidates sequence must be non-empty")

    # 1. OFF arm (full solver budget baseline).
    t0_off = time.perf_counter()
    truth_obs: list[ModalStateObservation] = []
    for cand in cand_list:
        obs = solver_callback(cand)
        require(isinstance(obs, ModalStateObservation), "solver_callback must return ModalStateObservation")
        require(obs.engineering_release is False, "engineering_release must be False")
        truth_obs.append(obs)
    measured_off_s = max(time.perf_counter() - t0_off, 1e-9)

    # 2. ON arm (two-stage safety screening + online GP evolution).
    surrogate = ModalSpacePIGP(**dict(surrogate_kwargs or {}))
    screener = TwoStageSafetyScreener(
        surrogate=surrogate,
        limits=limits,
        trial_id=ablation_id,
        **dict(screener_kwargs or {}),
    )
    if initial_observations:
        screener.seed_bank(initial_observations)

    on_solver_calls = 0

    def counted_solver(cand: Any) -> ModalStateObservation:
        nonlocal on_solver_calls
        on_solver_calls += 1
        return solver_callback(cand)

    t0_on = time.perf_counter()
    abstention_curve: list[float] = []
    for cand in cand_list:
        screener.screen_and_step(cand, solver_callback=counted_solver, heldout_probe=heldout_probe)
        abstention_curve.append(screener.current_abstention_rate)
    measured_on_s = max(time.perf_counter() - t0_on, 1e-9)

    # 3. Strict audit against OFF ground truth.
    feasible_total = 0
    infeasible_total = 0
    clash_unconv_total = 0
    safe_pass_cnt = 0
    safe_prune_cnt = 0
    abstain_cnt = 0
    unsafe_false_pass_cnt = 0
    good_false_reject_cnt = 0

    for decision, truth in zip(screener.decisions, truth_obs):
        is_valid = truth.is_admissible_for_training()
        is_good = bool(is_valid and truth.is_mechanically_safe(limits))
        if not is_valid:
            clash_unconv_total += 1
        if is_good:
            feasible_total += 1
        else:
            infeasible_total += 1

        if decision.action == "SAFE_PASS":
            safe_pass_cnt += 1
            if not is_good:
                unsafe_false_pass_cnt += 1
        elif decision.action == "SAFE_PRUNE":
            safe_prune_cnt += 1
            if is_good:
                good_false_reject_cnt += 1
        else:
            abstain_cnt += 1

    off_calls = len(cand_list)
    calls_saved = off_calls - on_solver_calls
    saved_frac = float(calls_saved / off_calls)

    if solver_cost_s_per_call is not None:
        require(solver_cost_s_per_call >= 0.0, "solver_cost_s_per_call must be >= 0")
        off_wall = measured_off_s + off_calls * float(solver_cost_s_per_call)
        on_wall = measured_on_s + on_solver_calls * float(solver_cost_s_per_call)
    else:
        off_wall = measured_off_s
        on_wall = measured_on_s
    wall_ratio = float(on_wall / max(off_wall, 1e-9))

    unsafe_fp_rate = float(unsafe_false_pass_cnt / infeasible_total) if infeasible_total > 0 else 0.0
    good_fr_rate = float(good_false_reject_cnt / feasible_total) if feasible_total > 0 else 0.0

    sigma_traj = tuple(float(ev.after_sigma) for ev in screener.evolution_events)
    mae_traj = tuple(float(ev.heldout_mae_after) for ev in screener.evolution_events)

    return ScreeningAblationReport(
        ablation_id=ablation_id,
        total_candidates=len(cand_list),
        feasible_candidates=feasible_total,
        infeasible_candidates=infeasible_total,
        clashing_or_unconverged_candidates=clash_unconv_total,
        baseline_off_solver_calls=off_calls,
        screening_on_solver_calls=on_solver_calls,
        solver_calls_saved=calls_saved,
        solver_calls_saved_fraction=saved_frac,
        baseline_off_wall_s=float(off_wall),
        screening_on_wall_s=float(on_wall),
        wall_time_ratio=wall_ratio,
        safe_pass_count=safe_pass_cnt,
        safe_prune_count=safe_prune_cnt,
        abstain_ood_count=abstain_cnt,
        unsafe_false_pass_count=unsafe_false_pass_cnt,
        unsafe_false_pass_rate=unsafe_fp_rate,
        good_topology_false_reject_count=good_false_reject_cnt,
        good_topology_false_reject_rate=good_fr_rate,
        admitted_observations=len(screener.evolution_events),
        rejected_observations=len(screener.rejected_observations),
        abstention_rate_curve=tuple(abstention_curve),
        sigma_trajectory=sigma_traj,
        heldout_mae_trajectory=mae_traj,
        evolution_events=tuple(screener.evolution_events),
        engineering_release=ENGINEERING_RELEASE,
    )
