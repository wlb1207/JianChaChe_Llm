"""Session-local, two-stage screening with measured online responses only."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
import hashlib
import json

from ..l4_surrogate import ModalSpacePIGP, ModalStateObservation, TwoStageSafetyScreener
from ..l4_surrogate.experiments.doe import describe
from ..l4_surrogate.protocol import ONLINE, policy, stream_split
from ..l4_surrogate.study_data import DOE_NAME, verify_doe
from .contracts import _to_plain, canonical_sha256
from .envelopes import WAVE1


@lru_cache(maxsize=1)
def _seed(digest):
    raw = (WAVE1 / DOE_NAME).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("observation bank changed during initialization")
    source = json.loads(raw)
    verified, _ = verify_doe(source, transfer=False)
    # Reserve the same two untouched probe points throughout a session. The
    # entire probe bridge is excluded from fitting and from causal retrieval.
    train, _, probes = stream_split(verified, verified[-1].bridge_id)
    model = TwoStageSafetyScreener(ModalSpacePIGP(**ONLINE), **policy(len(train)))
    if model.seed_bank(train) != len(train):
        raise ValueError("incomplete screening bank")
    references = [(obs, r["spec"]["bridge"], r["recipe"]) for obs, r in zip(verified, source["records"])
                  if obs.bridge_id != probes[0].bridge_id]
    return model, probes, references


def modal_observation(metadata, row, state):
    m = row["metrics"]
    if state["physics_sha256"] != row["physics_sha256"]:
        raise ValueError("foreign modal response")
    payload = dict(metadata, physics_sha256=row["physics_sha256"],
                   hz=state["hz"], omega_rad_s=state["omega_rad_s"],
                   stress_mpa=m["max_stress_mpa"], live_deflection_ratio=m["deflection_ratio"],
                   lambda_cr=m["buckling_lambda"], solver_converged=row["hard_gates"]["solver_converged"],
                   zero_clash_verified=row["hard_gates"]["zero_clash"], engineering_release=False)
    for axis in "zy":
        payload["modal_effective_mass_" + axis] = state["effective_masses"][axis.upper()]
        payload["participation_" + axis] = state["participation_factors"][axis.upper()]
        payload["side_participation_" + axis] = state["side_participation_factors"][axis.upper()]
        payload[f"broadband_{axis}_acc"] = m[f"broadband_{axis}_acc_2pct"]
        payload[f"broadband_{axis}_by_damping"] = {
            str(p): m[f"broadband_{axis}_acc_{p}pct"] for p in (1, 2, 3)}
    return ModalStateObservation(**payload).to_dict()


class _NotAdmissible(Exception):
    """The hard-gate ledger is usable, but not as a modal training sample."""


class OnlineEvaluator:
    """The cached prior is never mutated. Only this design's own posterior is continued."""

    def __init__(self, candidates=(), actions=()):
        self.digest = hashlib.sha256((WAVE1 / DOE_NAME).read_bytes()).hexdigest()
        model, self.probes, self.references = _seed(self.digest)
        self.model = deepcopy(model)
        self.events = []
        self.seen = set()
        # Continue the rolling abstention window, including prunes which have
        # no measured candidate. Resetting it changes the badge on a new CLI call.
        if any(a not in ("ABSTAIN_OOD", "SAFE_PASS", "SAFE_PRUNE") for a in actions):
            raise ValueError("Invalid screening history")
        self.model._abstain_history.extend(a == "ABSTAIN_OOD" for a in actions)
        self.model._step_counter = len(actions)
        for c in candidates:
            self.seen.add(c["physics_sha256"])
            screen = c.get("surrogate_screen", {})
            if not screen.get("observation_admitted"):
                continue
            observation = ModalStateObservation(**c["modal_observation"])
            if (self.digest != screen["bank_sha256"] or observation.physics_sha256 != c["physics_sha256"]
                    or not observation.is_admissible_for_training() or not c["hard_gates"]["zero_clash"]
                    or not c["hard_gates"]["solver_converged"] or screen["action"] != "ABSTAIN_OOD"):
                raise ValueError("inconsistent posterior history")
            if observation.physics_sha256 in self.model._ingested_hashes:
                raise ValueError("Duplicate training observation")
            self.model.surrogate.update_online(observation)
            self.model._ingested_hashes.add(observation.physics_sha256)

    def __call__(self, facade, req, env, recipe):
        from .analysis import evaluate
        from .compilation import compile_scheme
        prepared = compile_scheme(facade, req, env, recipe)
        spec, data, _, _ = prepared
        key = data[-1]
        if key in self.seen:
            raise ValueError("duplicate physical design")
        self.seen.add(key)
        meta = dict(observation_id="M4-" + key[:24], bridge_id=spec.name,
                    topology_family="/".join((spec.framing_mode, spec.portal_stays, "+".join(spec.web_topology))),
                    descriptors=describe(spec, data), prescription_id=canonical_sha256(recipe))
        row = None
        bank_size = self.model.surrogate.bank_size

        def solve(_):
            nonlocal row
            row = evaluate(facade, req, env, recipe, prepared=prepared, observation=meta)
            if "modal_observation" not in row:
                raise _NotAdmissible
            return ModalStateObservation(**row["modal_observation"])

        try:
            decision = self.model.screen_and_step(meta, solver_callback=solve, heldout_probe=self.probes)
            pred = decision.prediction
            action, reasons = decision.action, decision.reasons
            admitted = decision.observation_admitted
            rejection = decision.rejection_reason
        except _NotAdmissible:
            # The model has not changed. Preserve the real failure and withhold training.
            pred = self.model.surrogate.predict(meta["descriptors"])
            action, reasons = self.model.classify_prediction(pred)
            admitted, rejection = False, "incomplete_or_clashing_physics"
        screen = dict(model="ModalSpacePIGP", bank_sha256=self.digest, bank_size=bank_size,
                      action=action, reasons=reasons, p_safe=pred.p_safe,
                      normalized_sigma=pred.normalized_sigma, support_distance=pred.support_distance,
                      ood_flags=pred.ood_flags, prediction_sha256=pred.payload_sha256,
                      full_physics_required=True, evaluator_invoked=action != "SAFE_PRUNE",
                      observation_admitted=admitted, rejection_reason=rejection, engineering_release=False)
        if action == "SAFE_PRUNE":
            # Never put a surrogate-only prediction in the selectable candidate set.
            return _to_plain(dict(recipe=recipe, physics_sha256=key, surrogate_screen=screen,
                                  predicted_metrics=pred.mean, engineering_release=False))
        if action == "SAFE_PASS":
            row = evaluate(facade, req, env, recipe, prepared=prepared)
        if admitted:
            update = self.model.evolution_events[-1]
            # Do not display a gain if either local uncertainty or the
            # untouched probe error got worse. Retain the original readings.
            if (update.status == "EVOLVED_IN_DOMAIN" and
                    (update.after_sigma >= update.before_sigma or
                     update.heldout_mae_after >= update.heldout_mae_before)):
                update = replace(update, status="CALIBRATING", payload_sha256="")
            event = update.to_m4_facade_dict()
            event["badge"] = ("EVOLVED_IN_DOMAIN" if event["status"] == "EVOLVED_IN_DOMAIN"
                              else "CALIBRATING")
            self.events.append(event)
            screen["evolution_event_id"] = event["event_id"]
        row["surrogate_screen"] = _to_plain(screen)
        row.pop("evidence_sha256", None)
        row["evidence_sha256"] = canonical_sha256(row)
        return row
