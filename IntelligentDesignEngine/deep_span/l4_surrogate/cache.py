"""Versioned posterior snapshots. No pickle, optimizer, solver or implicit disk I/O."""
from __future__ import annotations

import base64
import math
from pathlib import Path

import numpy as np

from ._sealed import read_sealed, write_sealed
from .modal_pigp import ARDMatern52GP, ModalSpacePIGP
from .modal_tracking import ModalBranchTracker
from .schema import (RESPONSE_CHANNELS, SUPPORT_CHANNELS, EvolutionEvent, SafetyLimits,
                     ScreeningDecision, SurrogatePrediction, canonical_sha256,
                     require, validate_sha256, verify_seal)
from .screening_active import TwoStageSafetyScreener
from .spectral_prior import DESCRIPTOR_NAMES

_MODEL_SCHEMA = "ModalSpacePIGP-1"
_SCREENER_SCHEMA = "TwoStageSafetyScreener-1"
_POLICY = ("p_safe_pass_threshold", "p_unsafe_prune_threshold", "sigma_ood_threshold",
           "prune_sigma_multiplier", "support_distance_threshold", "min_bank_for_decision",
           "min_bank_for_evolved", "evolved_abstention_cap", "abstention_window", "trial_id")


def validate_index(index: list, digest: str) -> None:
    """Shared contract between a posterior snapshot and the experience index."""
    validate_sha256(digest, "training_bank_sha256")
    require(isinstance(index, list) and canonical_sha256(index) == digest, "training bank SHA-256 mismatch")
    for row in index:
        require(isinstance(row, dict) and set(row) == {
            "engineering_release", "solver_converged", "zero_clash_verified", "bridge_id", "observation_id",
            "topology_family", "physics_sha256", "descriptors_sha256", "observation_sha256", "unobserved_channels"
        }, "invalid training index schema")
        require(row["engineering_release"] is False and row["solver_converged"] is True
                and row["zero_clash_verified"] is True, "unverified training index")
        for key in ("bridge_id", "observation_id", "topology_family"):
            require(isinstance(row[key], str) and row[key].strip(), "invalid training identity")
        for key in ("physics_sha256", "descriptors_sha256", "observation_sha256"):
            validate_sha256(row[key], key)
        missing = row["unobserved_channels"]
        require(isinstance(missing, list) and missing == [k for k in SUPPORT_CHANNELS if k in missing],
                "invalid missing channels")


def _encode(a: np.ndarray) -> str:
    require(np.isfinite(a).all(), "nonfinite posterior state")
    return base64.b64encode(np.ascontiguousarray(a, dtype="<f8")).decode("ascii")


def _array(text: str, *shape: int) -> np.ndarray:
    require(isinstance(text, str) and len(text) == 4 * ((8*math.prod(shape)+2)//3),
            "invalid posterior array length")
    result = np.frombuffer(base64.b64decode(text, validate=True), dtype="<f8").reshape(shape)
    require(np.isfinite(result).all(), "nonfinite posterior array")
    return result.copy()


def _gp_state(gp: ARDMatern52GP, triangle: tuple) -> dict:
    return dict(x_mean=_encode(gp._x_mean), x_std=_encode(gp._x_std),
                y_mean=gp._y_mean, y_std=gp._y_std, y_raw=_encode(gp._y_raw),
                lengthscales=_encode(gp._lengthscales), signal_std=gp._signal_std,
                noise_std=gp._noise_std, jitter=gp._jitter, loo_scale=gp._loo_scale,
                updates_since_refit=gp._updates_since_refit, alpha=_encode(gp._alpha),
                cholesky_lower=_encode(gp._L[triangle]), prior_std=gp.prior_std,
                min_y_std=gp.min_y_std, hyperprior_weight=gp.hyperprior_weight,
                enable_loo_floor=gp.enable_loo_floor)


def _restore_gp(gp: ARDMatern52GP, data: dict, X: np.ndarray, triangle: tuple) -> None:
    n, d = X.shape
    gp._n_dim = d
    gp._X_raw = X
    gp._x_mean, gp._x_std = _array(data["x_mean"], d), _array(data["x_std"], d)
    gp._lengthscales = _array(data["lengthscales"], d)
    require(np.all(gp._x_std > 0) and np.all(gp._lengthscales > 0), "invalid GP scaling")
    gp._X_norm = gp._standardize_x(X)
    gp._y_raw = _array(data["y_raw"], n)
    gp._y_mean = data["y_mean"]
    gp._y_std = data["y_std"]
    gp._signal_std, gp._noise_std = data["signal_std"], data["noise_std"]
    gp._jitter, gp._loo_scale = data["jitter"], data["loo_scale"]
    gp.prior_std, gp.min_y_std = data["prior_std"], data["min_y_std"]
    gp.enable_loo_floor = data["enable_loo_floor"]
    gp.hyperprior_weight = data["hyperprior_weight"]
    gp._updates_since_refit = data["updates_since_refit"]
    require(min(gp._y_std, gp._signal_std, gp._noise_std, gp._jitter, gp.min_y_std, gp.prior_std) > 0
            and 1 <= gp._loo_scale <= 1.85 and 0 <= gp._updates_since_refit < gp.refit_every,
            "invalid GP hyperparameters")
    gp._y_norm = (gp._y_raw - gp._y_mean) / gp._y_std
    gp._alpha = _array(data["alpha"], n)
    gp._L = np.zeros((n, n))
    gp._L[triangle] = _array(data["cholesky_lower"], n*(n+1)//2)
    # Check the posterior solve in O(n²) without factoring the kernel anew.
    require(np.all(gp._L.diagonal() > 0) and np.allclose(
        gp._L @ (gp._L.T @ gp._alpha), gp._y_norm, rtol=1e-6, atol=1e-7),
        "inconsistent Cholesky factor or GP coefficients")


def _model_state(model: ModalSpacePIGP) -> dict:
    n = model.bank_size
    require(n > 0 and all(gp.n_train == n for gp in model.state_gps), "fitted GP bank required")
    triangle = np.tril_indices(n)
    config = model._configuration()
    prior = (dict(gain=_encode(model.prior_scale.gain), offset=_encode(model.prior_scale.offset))
             if model.prior_scale.enabled else None)
    tracker = model.tracker
    reference = (dict(log_frequency=_encode(tracker.log_frequency), shapes=_encode(tracker.shapes))
                 if tracker is not None else None)
    return dict(config=config, descriptor_names=list(DESCRIPTOR_NAMES), paired=bool(model._contrast_gps),
                prior_scale=prior, mac_reference=reference, state_std_scale=model._state_std_scale,
                training_bank_sha256=model.training_bank_sha256, observation_index=model.observation_index,
                calibration_multipliers=model.calibration_multipliers, X_train=_encode(model._X_train),
                gps=[_gp_state(gp, triangle) for gp in model.state_gps], engineering_release=False)


def _restore_model(data: dict, expected_bank_sha256: str | None) -> ModalSpacePIGP:
    digest, index = data["training_bank_sha256"], data["observation_index"]
    validate_index(index, digest)
    require(expected_bank_sha256 is None or digest == expected_bank_sha256, "unexpected training bank SHA-256")
    require(data["engineering_release"] is False and data["descriptor_names"] == list(DESCRIPTOR_NAMES)
            and index, "incompatible model snapshot")
    cfg, paired = data["config"], data["paired"]
    missing = {ch for row in index for ch in row["unobserved_channels"]}
    observed = [ch for ch in SUPPORT_CHANNELS if ch not in missing]
    m, n = cfg["n_modes"], len(index)
    require(type(paired) is bool and len(data["gps"]) == (5 if paired else 3)*m + 3 + len(observed),
            "invalid GP inventory")
    model = ModalSpacePIGP(**cfg)
    model._configure_outputs(paired, observed)
    model._X_train = _array(data["X_train"], n, len(DESCRIPTOR_NAMES))
    require(all(canonical_sha256(x) == row["descriptors_sha256"]
                for x, row in zip(model._X_train, index, strict=True)), "training descriptor SHA-256 mismatch")
    model._observation_index = index
    model._refresh_support_stats()
    prior = data["prior_scale"]
    require((prior is not None) == model.prior_scale.enabled, "missing prior scale")
    if prior is not None:
        k = len(model._modal_gps)
        model.prior_scale.gain = _array(prior["gain"], k)
        model.prior_scale.offset = _array(prior["offset"], k)
    ref = data["mac_reference"]
    require((ref is not None) == (model.mode_tracking == "mac"), "inconsistent MAC state")
    if ref is not None:
        model.tracker = ModalBranchTracker(_array(ref["log_frequency"], m),
                                           _array(ref["shapes"], m, 4 if paired else 2))
    multipliers = data["calibration_multipliers"]
    require(set(multipliers) == set(RESPONSE_CHANNELS) and min(multipliers.values()) >= 1.,
            "invalid calibration multipliers")
    model.set_calibration_multipliers(multipliers, state_std_scale=data["state_std_scale"])
    triangle = np.tril_indices(n)
    for gp, item in zip(model.state_gps, data["gps"], strict=True):
        _restore_gp(gp, item, model._X_train, triangle)
    return model


def save_model(model: ModalSpacePIGP, path: str | Path) -> str:
    return write_sealed(path, _MODEL_SCHEMA, _model_state(model))


def load_model(path: str | Path, expected_bank_sha256: str | None,
               expected_payload_sha256: str | None) -> ModalSpacePIGP:
    data = read_sealed(path, _MODEL_SCHEMA, expected_payload_sha256=expected_payload_sha256)
    return _restore_model(data, expected_bank_sha256)


def screener_state(screener: TwoStageSafetyScreener) -> dict:
    return dict(surrogate=_model_state(screener.surrogate), limits=screener.limits.to_dict(),
                policy={k: getattr(screener, k) for k in _POLICY}, engineering_release=False,
                step_counter=screener._step_counter, abstain_history=screener._abstain_history,
                decisions=[item.to_dict() for item in screener.decisions],
                evolution_events=[event.to_dict() for event in screener.evolution_events],
                rejected_observations=screener.rejected_observations)


def save_screener(screener: TwoStageSafetyScreener, path: str | Path) -> str:
    return write_sealed(path, _SCREENER_SCHEMA, screener_state(screener))


def load_screener(path: str | Path, expected_bank_sha256: str | None,
                  expected_payload_sha256: str | None) -> TwoStageSafetyScreener:
    data = read_sealed(path, _SCREENER_SCHEMA, expected_payload_sha256=expected_payload_sha256)
    return restore_screener(data, expected_bank_sha256)


def restore_screener(data: dict, expected_bank_sha256: str | None) -> TwoStageSafetyScreener:
    require(data["engineering_release"] is False, "engineering_release must be false")
    model = _restore_model(data["surrogate"], expected_bank_sha256)
    obj = TwoStageSafetyScreener(model, limits=SafetyLimits(**data["limits"]), **data["policy"])
    obj._step_counter = data["step_counter"]
    obj._abstain_history = data["abstain_history"]
    require(len(obj._abstain_history) == obj._step_counter and all(type(v) is bool for v in obj._abstain_history),
            "invalid abstention history")
    for item in data["decisions"]:
        require(verify_seal(item) and verify_seal(item["prediction"]), "invalid screening decision seal")
        pred = item["prediction"]
        for key in ("modal_hz_mean", "modal_hz_std", "ood_flags"):
            if pred[key] is not None:
                pred[key] = tuple(pred[key])
        obj.decisions.append(ScreeningDecision(**dict(item, reasons=tuple(item["reasons"]),
                                                      prediction=SurrogatePrediction(**pred))))
    for event in data["evolution_events"]:
        require(verify_seal(event) and event["verified_physics_sha256"] in obj._ingested_hashes,
                "unverified evolution event")
        obj.evolution_events.append(EvolutionEvent(**dict(event, trigger_reason=tuple(event["trigger_reason"]))))
    obj.rejected_observations = data["rejected_observations"]
    return obj
