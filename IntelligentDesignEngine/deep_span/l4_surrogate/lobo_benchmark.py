"""Strictly bridge-grouped Leave-One-Bridge-Out (LOBO) benchmark & L4-A adapter.

Guarantees zero bridge-group leakage:
- Every scaler, ARD lengthscale, ridge penalty, tree ensemble, and uncertainty
  calibration multiplier is fitted strictly inside the training bridges of each
  fold (never touching held-out bridge observations).
- ``validate_lobo_split`` raises ``ValueError`` immediately on any bridge-group
  or observation overlap between train and test partitions.
- Evaluates all 6 surrogates (``ModalSpacePIGP``, ``DirectPIGPModel``,
  ``PureGPModel``, ``RidgePolyModel``, ``RandomForestModel``,
  ``RawSpectralPriorModel``) across per-channel and pooled ``MAE / RMSE / R^2 /
  PICP_95 / unsafe_false_pass_rate``.

Also provides ``observations_from_l4_physics_records`` as a clean, completely
decoupled plain-dict adapter ready to ingest real ``L4-A`` 120-180 DOE records
without importing ``l4_physics``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from time import perf_counter
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from .baselines import (
    DirectPIGPModel,
    PureGPModel,
    RandomForestModel,
    RawSpectralPriorModel,
    RidgePolyModel,
)
from .modal_pigp import ModalSpacePIGP
from .schema import (
    BASE_RESPONSE_CHANNELS,
    BROADBAND_BAND_HZ,
    DAMPING_RATIOS,
    DEFAULT_SAFETY_LIMITS,
    ENGINEERING_RELEASE,
    NOMINAL_DAMPING_RATIO,
    RESPONSE_CHANNELS,
    LoboBenchmarkReport,
    LoboFoldMetrics,
    ModalStateObservation,
    SafetyLimits,
    SurrogatePrediction,
    canonical_sha256,
    channel_passes,
    gate_sigma,
    overturning_margin,
    require,
)
from .spectral_prior import (
    AUX_DESCRIPTOR_DEFAULTS,
    CORE_DESCRIPTOR_NAMES,
    DEFAULT_N_MODES,
    DESCRIPTOR_NAMES,
    EulerTimoshenkoSpectralPrior,
    descriptors_to_matrix,
    exact_broadband_frf_single,
)

ALL_BENCHMARK_MODEL_NAMES: tuple[str, ...] = (
    "ModalSpacePIGP",
    "DirectPIGPModel",
    "PureGPModel",
    "RidgePolyModel",
    "RandomForestModel",
    "RawSpectralPriorModel",
)


def validate_lobo_split(
    train_observations: Sequence[ModalStateObservation],
    test_observations: Sequence[ModalStateObservation],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Enforce zero bridge-group or observation leakage across a LOBO split.

    Raises ``ValueError`` if any ``bridge_id``, ``observation_id``, or
    ``physics_sha256`` appears in both ``train_observations`` and
    ``test_observations``, or if either split is empty.
    """
    require(len(train_observations) > 0, "LOBO training split cannot be empty")
    require(len(test_observations) > 0, "LOBO test split cannot be empty")

    train_bridges = {obs.bridge_id for obs in train_observations}
    test_bridges = {obs.bridge_id for obs in test_observations}
    overlap_bridges = sorted(train_bridges & test_bridges)
    if overlap_bridges:
        raise ValueError(
            f"bridge-group leakage detected in LOBO split: overlapping bridge_ids={overlap_bridges}"
        )

    train_obs_ids = {obs.observation_id for obs in train_observations}
    test_obs_ids = {obs.observation_id for obs in test_observations}
    overlap_ids = sorted(train_obs_ids & test_obs_ids)
    if overlap_ids:
        raise ValueError(f"observation_id leakage detected in LOBO split: {overlap_ids}")

    train_shas = {obs.physics_sha256 for obs in train_observations}
    test_shas = {obs.physics_sha256 for obs in test_observations}
    overlap_shas = sorted(train_shas & test_shas)
    if overlap_shas:
        raise ValueError(f"physics_sha256 leakage detected in LOBO split: {overlap_shas}")

    return tuple(sorted(train_bridges)), tuple(sorted(test_bridges))


def _default_model_factories(
    *,
    n_modes: int,
    n_mc_samples: int,
    max_lbfgs_iter: int,
    rf_estimators: int,
    seed: int,
    modal_damping_ratios: tuple[float, ...] = DAMPING_RATIOS,
    modal_frf_base_grid: int = 64,
    calibrate_prior: bool = False,
) -> dict[str, Callable[[], Any]]:
    return {
        "ModalSpacePIGP": lambda: ModalSpacePIGP(
            n_modes=n_modes,
            damping_ratios=modal_damping_ratios,
            n_mc_samples=n_mc_samples,
            frf_base_grid=modal_frf_base_grid,
            max_lbfgs_iter=max_lbfgs_iter,
            mc_seed=seed,
            calibrate_prior=calibrate_prior,
        ),
        "DirectPIGPModel": lambda: DirectPIGPModel(
            n_modes=n_modes,
            max_lbfgs_iter=max_lbfgs_iter,
            calibrate_prior=calibrate_prior,
        ),
        "PureGPModel": lambda: PureGPModel(
            max_lbfgs_iter=max_lbfgs_iter,
        ),
        "RidgePolyModel": lambda: RidgePolyModel(),
        "RandomForestModel": lambda: RandomForestModel(
            n_estimators=rf_estimators,
            seed=seed,
        ),
        "RawSpectralPriorModel": lambda: RawSpectralPriorModel(
            n_modes=n_modes,
        ),
    }


def predict_designs(model, observations, limits, **kwargs):
    """Expose only pre-solve features and prescribed limits at prediction time."""
    by_limit = {}
    for i, obs in enumerate(observations):
        by_limit.setdefault(obs.stress_limit_mpa, []).append(i)
    result = [None] * len(observations)
    for stress_limit, ids in by_limit.items():
        descriptors = [observations[i].descriptors for i in ids]
        predictions = model.predict_batch(
            descriptors, limits=replace(limits, max_stress_mpa=stress_limit), **kwargs)
        for i, pred in zip(ids, predictions, strict=True):
            obs = observations[i]
            if isinstance(model, ModalSpacePIGP):
                pred = pred.with_unobserved(obs.unobserved_channels)
            result[i] = replace(pred, observation_id=obs.observation_id, bridge_id=obs.bridge_id,
                                topology_family=obs.topology_family, payload_sha256="")
    return result


def training_signature(observations):
    """Ordered physical identities, independent of labels and test-set ordering."""
    return canonical_sha256([(o.bridge_id, o.observation_id, o.physics_sha256) for o in observations])


def training_receipt(model, train):
    """Check the actual input of every scaler and GP, including inner calibration fits."""
    X = descriptors_to_matrix([o.descriptors for o in train])
    require(model.bank_size == len(train) and np.array_equal(model._X_train, X), "foreign training matrix")
    gps = list(model.state_gps if isinstance(model, ModalSpacePIGP) else getattr(model, "_gps", []))
    require(all(np.array_equal(gp._X_raw, X) and np.array_equal(gp._x_mean, model._x_mean)
                and np.array_equal(gp._x_std, model._x_std) for gp in gps), "foreign GP scaler or input")
    return dict(input_sha256=training_signature(train), feature_names=list(DESCRIPTOR_NAMES),
                feature_mean=model._x_mean.tolist(), feature_scale=model._x_std.tolist(),
                n_train=len(train), n_ard=len(gps), engineering_release=False)


def calibration_split(bridges, max_inner_groups):
    ordered = sorted(bridges)
    k = min(len(ordered), max(2, int(max_inner_groups)))
    return [ordered[i::k] for i in range(k)]


def _calibration_channels(model, train_obs):
    """Only calibrate measured outputs available on every inner validation row."""
    return (RESPONSE_CHANNELS if isinstance(model, ModalSpacePIGP)
            and all(not o.unobserved_channels for o in train_obs) else BASE_RESPONSE_CHANNELS)


def _compute_inner_calibration_multipliers(
    model_factory: Callable[[], Any],
    train_obs: Sequence[ModalStateObservation],
    *,
    held_out_bridge_id: str,
    limits: SafetyLimits,
    max_inner_groups: int = 4,
    max_multiplier: float = 3.5,
    audit: list | None = None,
) -> dict[str, float]:
    """Fit per-channel 95% coverage calibration strictly on training bridges.

    Groups training bridges into ``K <= max_inner_groups`` disjoint bridge folds
    (exact inner LOBO whenever ``n_train_bridges <= max_inner_groups``). The
    outer held-out bridge is explicitly asserted absent from every inner fold.
    """
    train_bridges = sorted({obs.bridge_id for obs in train_obs})
    require(held_out_bridge_id not in train_bridges, "held-out bridge leaked into inner calibration")
    inner_model = model_factory()
    channels = _calibration_channels(inner_model, train_obs)
    if len(train_bridges) < 2:
        return {ch: 1.0 for ch in channels}

    bridge_groups = calibration_split(train_bridges, max_inner_groups)

    # Baseline comparators have no support outputs. Never impute missing
    # validation targets or use outer-test labels to choose a calibration.
    z_by_channel: dict[str, list[float]] = {ch: [] for ch in channels}

    for i, val_set in enumerate(bridge_groups):
        inner_train = [o for o in train_obs if o.bridge_id not in val_set]
        inner_val = [o for o in train_obs if o.bridge_id in val_set]
        if not inner_train or not inner_val:
            continue
        validate_lobo_split(inner_train, inner_val)
        if i:
            inner_model = model_factory()
        inner_model.fit(inner_train)
        preds = predict_designs(inner_model, inner_val, limits)
        if audit is not None:
            audit.append(dict(fit_sha256=training_signature(inner_train),
                              scaler=training_receipt(inner_model, inner_train),
                              validation_sha256=training_signature(inner_val),
                              fit_bridges=sorted({o.bridge_id for o in inner_train}),
                              validation_bridges=sorted(val_set),
                              validation_mean=[[p.mean[ch] for ch in channels] for p in preds],
                              validation_std=[[p.std[ch] for ch in channels] for p in preds],
                              residual_z=[], engineering_release=False))
        for pred, obs in zip(preds, inner_val):
            truth = obs.response_dict()
            for ch in channels:
                err = abs(truth[ch] - pred.mean[ch])
                sd = max(pred.std[ch], 1e-9)
                z_by_channel[ch].append(err / sd)
            if audit is not None:
                audit[-1]["residual_z"].append([z_by_channel[ch][-1] for ch in channels])

    multipliers: dict[str, float] = {}
    for ch in channels:
        ratios = z_by_channel[ch]
        if not ratios:
            multipliers[ch] = 1.0
            continue
        q95 = float(np.quantile(np.asarray(ratios, dtype=float), 0.95, method="higher"))
        mult = max(1.0, min(max_multiplier, q95 / 1.96))
        multipliers[ch] = mult
    return multipliers


def _evaluate_predictions(
    observations: Sequence[ModalStateObservation],
    predictions: Sequence[SurrogatePrediction],
    *,
    limits: SafetyLimits,
    p_safe_threshold: float,
    sigma_ood_threshold: float,
    historical_five: bool = False,
) -> dict[str, Any]:
    """Compute per-channel and pooled MAE / RMSE / R^2 / PICP_95 / unsafe false-pass metrics."""
    require(len(observations) == len(predictions) and len(observations) > 0, "aligned non-empty predictions required")

    ch_mae: dict[str, float] = {}
    ch_rmse: dict[str, float] = {}
    ch_r2: dict[str, float | None] = {}
    ch_picp: dict[str, float] = {}
    ch_safety = {}

    norm_abs_errs: list[float] = []
    norm_sq_errs: list[float] = []
    all_covered: list[bool] = []
    ch_r2_vals: list[float] = []

    complete = all(not o.unobserved_channels for o in observations) and all(
        not p.unobserved_channels for p in predictions)
    channels = RESPONSE_CHANNELS if complete else BASE_RESPONSE_CHANNELS
    for ch in channels:
        y_true = np.array([obs.response_dict()[ch] for obs in observations], dtype=float)
        y_pred = np.array([pred.mean[ch] for pred in predictions], dtype=float)
        q_lo = np.array([pred.q025[ch] for pred in predictions], dtype=float)
        q_hi = np.array([pred.q975[ch] for pred in predictions], dtype=float)
        scales = np.array(
            [limits.as_channel_dict(stress_limit_override=obs.stress_limit_mpa)[ch] for obs in observations],
            dtype=float,
        )

        err = y_pred - y_true
        mae = float(np.mean(np.abs(err)))
        rmse = float(np.sqrt(np.mean(err * err)))
        ss_res = float(np.sum(err * err))
        ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
        r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else None
        covered = (y_true >= q_lo) & (y_true <= q_hi)
        picp = float(np.mean(covered))

        ch_mae[ch] = mae
        ch_rmse[ch] = rmse
        ch_r2[ch] = r2
        ch_picp[ch] = picp
        unsafe = ~channel_passes(ch, y_true, scales)
        passed = np.array([
            not p.ood_flags and p.channel_p_safe[ch] >= p_safe_threshold
            and gate_sigma(ch, p.mean[ch], p.std[ch], limit) <= sigma_ood_threshold
            for p, limit in zip(predictions, scales, strict=True)])
        n_unsafe, n_fp = int(unsafe.sum()), int((passed & unsafe).sum())
        ch_safety[ch] = dict(unsafe_count=n_unsafe, safe_pass_count=int(passed.sum()),
                             unsafe_false_pass_count=n_fp,
                             unsafe_false_pass_rate=n_fp/n_unsafe if n_unsafe else None)

        # Compare all six regressors over the same five response targets.
        # Support scores remain visible separately and gate every live pass.
        if ch not in BASE_RESPONSE_CHANNELS:
            continue
        if r2 is not None:
            ch_r2_vals.append(r2)
        norm_err = err / scales
        norm_abs_errs.extend(np.abs(norm_err).tolist())
        norm_sq_errs.extend((norm_err * norm_err).tolist())
        all_covered.extend(covered.tolist())

    unsafe_cnt = 0
    safe_pass_cnt = 0
    unsafe_fp_cnt = 0

    for obs, pred in zip(observations, predictions):
        if historical_five:
            # Only the immutable Wave 1B replay uses its original definition.
            truth_limits = limits.as_channel_dict(obs.stress_limit_mpa)
            truly_safe = obs.is_admissible_for_training() and all(
                channel_passes(ch, getattr(obs, ch), truth_limits[ch]) for ch in BASE_RESPONSE_CHANNELS)
        else:
            truly_safe = obs.is_admissible_for_training() and obs.is_mechanically_safe(limits)
        predicted_safe_pass = (
            (historical_five or not pred.unobserved_channels) and not pred.ood_flags
            and pred.p_safe >= p_safe_threshold and pred.normalized_sigma <= sigma_ood_threshold
        )
        if not truly_safe:
            unsafe_cnt += 1
        if predicted_safe_pass:
            safe_pass_cnt += 1
            if not truly_safe:
                unsafe_fp_cnt += 1

    unsafe_fp_rate = float(unsafe_fp_cnt / unsafe_cnt) if unsafe_cnt > 0 else 0.0
    pooled_mae = float(np.mean(norm_abs_errs))
    pooled_rmse = float(np.sqrt(np.mean(norm_sq_errs)))
    pooled_r2 = float(np.mean(ch_r2_vals)) if ch_r2_vals else None
    pooled_picp = float(np.mean(all_covered))

    return {
        "channel_mae": ch_mae,
        "channel_rmse": ch_rmse,
        "channel_r2": ch_r2,
        "channel_picp_95": ch_picp,
        "channel_safety": ch_safety,
        "pooled_mae": pooled_mae,
        "pooled_rmse": pooled_rmse,
        "pooled_r2": pooled_r2,
        "pooled_picp_95": pooled_picp,
        "unsafe_count": unsafe_cnt,
        "safe_pass_count": safe_pass_cnt,
        "unsafe_false_pass_count": unsafe_fp_cnt,
        "unsafe_false_pass_rate": unsafe_fp_rate,
    }


def run_lobo_benchmark(
    observations: Sequence[ModalStateObservation],
    *,
    model_names: Sequence[str] | None = None,
    limits: SafetyLimits = DEFAULT_SAFETY_LIMITS,
    p_safe_threshold: float = 0.95,
    sigma_ood_threshold: float = 0.30,
    n_mc_samples: int = 256,
    inner_n_mc_samples: int = 128,
    max_lbfgs_iter: int = 35,
    inner_max_lbfgs_iter: int = 20,
    rf_estimators: int = 48,
    max_inner_groups: int = 4,
    calibrate_inner: bool = True,
    calibrate_prior: bool = False,
    fold_recorder: Callable | None = None,
    seed: int = 20261228,
    benchmark_id: str = "l4_lobo_benchmark",
) -> LoboBenchmarkReport:
    """Run strictly bridge-grouped Leave-One-Bridge-Out cross-validation across all 6 models."""
    obs_list = [o for o in observations]
    require(len(obs_list) >= 6, "at least 6 observations required for LOBO benchmark")
    for obs in obs_list:
        require(obs.engineering_release is False, "engineering_release must be False")
        require(
            obs.is_admissible_for_training(),
            f"LOBO benchmark requires converged zero-clash observations, got invalid {obs.observation_id!r}",
        )

    require(len({o.observation_id for o in obs_list}) == len(obs_list), "duplicate observation_id")
    require(len({o.physics_sha256 for o in obs_list}) == len(obs_list), "duplicate physics_sha256")
    n_modes = len(obs_list[0].hz)
    require(all(len(o.hz) == n_modes for o in obs_list), "LOBO requires a fixed spectrum length")
    bridge_ids = tuple(sorted({obs.bridge_id for obs in obs_list}))
    require(len(bridge_ids) >= 3, f"LOBO requires >= 3 unique bridges, got {len(bridge_ids)}")

    selected = tuple(ALL_BENCHMARK_MODEL_NAMES if model_names is None else model_names)
    outer_factories = _default_model_factories(
        n_modes=n_modes,
        n_mc_samples=n_mc_samples,
        max_lbfgs_iter=max_lbfgs_iter,
        rf_estimators=rf_estimators,
        seed=seed,
        calibrate_prior=calibrate_prior,
    )
    inner_factories = _default_model_factories(
        n_modes=n_modes,
        n_mc_samples=inner_n_mc_samples,
        max_lbfgs_iter=inner_max_lbfgs_iter,
        rf_estimators=max(20, rf_estimators // 2),
        seed=seed + 17,
        modal_damping_ratios=(NOMINAL_DAMPING_RATIO,),
        modal_frf_base_grid=40,
        calibrate_prior=calibrate_prior,
    )
    unknown = [name for name in selected if name not in outer_factories]
    require(not unknown, f"unknown benchmark model(s): {unknown}")

    fold_metrics_list: list[LoboFoldMetrics] = []
    pooled_obs_by_model: dict[str, list[ModalStateObservation]] = {m: [] for m in selected}
    pooled_preds_by_model: dict[str, list[SurrogatePrediction]] = {m: [] for m in selected}

    for held_bridge in bridge_ids:
        train_obs = [o for o in obs_list if o.bridge_id != held_bridge]
        test_obs = [o for o in obs_list if o.bridge_id == held_bridge]
        train_b_tuple, test_b_tuple = validate_lobo_split(train_obs, test_obs)
        require(test_b_tuple == (held_bridge,), "single held-out bridge invariant failed")

        for m_name in selected:
            inner = [] if fold_recorder is not None else None
            model = outer_factories[m_name]()
            started = perf_counter()
            if calibrate_inner:
                cal_mults = _compute_inner_calibration_multipliers(
                    inner_factories[m_name],
                    train_obs,
                    held_out_bridge_id=held_bridge,
                    limits=limits,
                    max_inner_groups=max_inner_groups,
                    audit=inner,
                )
            else:
                cal_mults = {ch: 1.0 for ch in _calibration_channels(model, train_obs)}

            # Fresh unfitted model strictly on training bridges.
            calibration_s = perf_counter() - started
            model.fit(train_obs)
            model.set_calibration_multipliers(cal_mults)
            preds = predict_designs(model, test_obs, limits)

            ev = _evaluate_predictions(
                test_obs,
                preds,
                limits=limits,
                p_safe_threshold=p_safe_threshold,
                sigma_ood_threshold=sigma_ood_threshold,
            )
            fold_metrics_list.append(
                LoboFoldMetrics(
                    model_name=m_name,
                    held_out_bridge_id=held_bridge,
                    train_bridge_ids=train_b_tuple,
                    n_train=len(train_obs),
                    n_test=len(test_obs),
                    channel_mae=ev["channel_mae"],
                    channel_rmse=ev["channel_rmse"],
                    channel_r2=ev["channel_r2"],
                    channel_picp_95=ev["channel_picp_95"],
                    pooled_mae=ev["pooled_mae"],
                    pooled_rmse=ev["pooled_rmse"],
                    pooled_r2=ev["pooled_r2"],
                    pooled_picp_95=ev["pooled_picp_95"],
                    unsafe_count=ev["unsafe_count"],
                    safe_pass_count=ev["safe_pass_count"],
                    unsafe_false_pass_count=ev["unsafe_false_pass_count"],
                    unsafe_false_pass_rate=ev["unsafe_false_pass_rate"],
                    calibration_multipliers=cal_mults,
                    engineering_release=False,
                )
            )
            pooled_obs_by_model[m_name].extend(test_obs)
            pooled_preds_by_model[m_name].extend(preds)
            if fold_recorder is not None:
                fold_recorder(fold_metrics_list[-1], model, train_obs, preds, inner, ev, calibration_s)

    model_summaries: dict[str, dict[str, Any]] = {}
    for m_name in selected:
        ev = _evaluate_predictions(
            pooled_obs_by_model[m_name],
            pooled_preds_by_model[m_name],
            limits=limits,
            p_safe_threshold=p_safe_threshold,
            sigma_ood_threshold=sigma_ood_threshold,
        )
        model_summaries[m_name] = {
            **ev,
            "n_observations": len(pooled_obs_by_model[m_name]),
            "n_folds": len(bridge_ids),
            "engineering_release": False,
        }

    dataset_sha256 = canonical_sha256([obs.physics_sha256 for obs in obs_list])
    return LoboBenchmarkReport(
        benchmark_id=benchmark_id,
        bridge_ids=bridge_ids,
        n_observations=len(obs_list),
        n_bridges=len(bridge_ids),
        model_names=selected,
        model_summaries=model_summaries,
        fold_metrics=tuple(fold_metrics_list),
        zero_leakage_verified=True,
        dataset_sha256=dataset_sha256,
        engineering_release=ENGINEERING_RELEASE,
    )


def _derive_descriptors_from_record(record: Mapping[str, Any]) -> dict[str, float]:
    """Derive canonical descriptors from either explicit dicts or raw L4-A fields."""
    raw_desc = record.get("descriptors")
    if isinstance(raw_desc, Mapping) and all(k in raw_desc for k in CORE_DESCRIPTOR_NAMES):
        out = {k: float(raw_desc[k]) for k in CORE_DESCRIPTOR_NAMES}
        for k, default in AUX_DESCRIPTOR_DEFAULTS.items():
            out[k] = float(raw_desc.get(k, default))
        return out

    spec = record.get("spec") if isinstance(record.get("spec"), Mapping) else {}
    row = record.get("row") if isinstance(record.get("row"), Mapping) else {}
    metrics = row.get("metrics") if isinstance(row.get("metrics"), Mapping) else (
        record.get("metrics") if isinstance(record.get("metrics"), Mapping) else {}
    )

    def _pick(*keys: str, default: float) -> float:
        for src in (record, row, metrics, spec):
            for k in keys:
                if k in src and src[k] is not None:
                    return float(src[k])
        return float(default)

    span_mm = _pick("span_mm", "span", default=40000.0)
    depth_mm = _pick("truss_depth_mm", "depth_mm", "depth", default=2000.0)
    root_delta_mm = _pick("root_depth_delta_mm", default=0.0)
    eff_depth_mm = max(depth_mm + 0.5 * root_delta_mm, 400.0)
    span_to_depth = _pick("span_to_depth_ratio", default=span_mm / eff_depth_mm)

    root_area = _pick("root_area_mm2", default=12000.0)
    web_area = _pick("web_area_mm2", default=6500.0)
    chord_web = _pick("chord_web_inertia_ratio", default=max(root_area / max(web_area, 100.0), 0.15) * 0.45)

    stays_raw = record.get("portal_stays") or spec.get("portal_stays") or "none"
    stay_map = {"none": 0.0, "transverse_x": 0.45, "longitudinal_z": 0.65, "spatial_xz": 1.15}
    stay_ratio = _pick("stay_stiffness_ratio", default=stay_map.get(str(stays_raw), 0.35))

    kg = _pick("kg", "mass_kg", default=-1.0)
    mass_t = _pick("mass_t", default=(kg / 1000.0 if kg > 0 else 28.0))
    mass_ratio = _pick("mass_ratio", default=max(mass_t / 28.0, 0.2))

    mat_raw = str(record.get("material_regime") or spec.get("material_regime") or "steel").lower()
    mat_map = {"aluminum": 0.34, "hybrid": 0.78, "custom_hybrid": 0.85, "steel": 1.0}
    mat_ratio = _pick("material_stiffness_ratio", default=mat_map.get(mat_raw, 1.0))

    framing = str(record.get("framing_mode") or spec.get("framing_mode") or "uniform").lower()
    framing_map = {"uniform": 1.0, "haunched_root": 1.0 + max(root_delta_mm, 200.0) / max(depth_mm, 800.0), "fish_belly": 0.94}
    depth_profile = _pick("depth_profile_factor", default=framing_map.get(framing, 1.0))

    splice_comp = _pick("splice_rotational_compliance", "splice_compliance", default=0.08)
    span_scale = _pick("span_scale", default=span_mm / 40000.0)
    cant_ratio = _pick("cantilever_ratio", default=0.28)
    rated_kn = _pick("rated_kn", "rated_capacity_kn", default=15.0)
    load_ratio = _pick("load_intensity_ratio", default=max(rated_kn / 15.0, 0.3))

    return {
        "span_to_depth_ratio": span_to_depth,
        "chord_web_inertia_ratio": chord_web,
        "stay_stiffness_ratio": stay_ratio,
        "mass_ratio": mass_ratio,
        "material_stiffness_ratio": mat_ratio,
        "depth_profile_factor": depth_profile,
        "splice_rotational_compliance": splice_comp,
        "span_scale": span_scale,
        "cantilever_ratio": cant_ratio,
        "load_intensity_ratio": load_ratio,
    }


def _coerce_finite_float(
    val: Any,
    label: str,
    *,
    min_value: float | None = None,
    strictly_positive: bool = False,
) -> float:
    """Validate and convert a scalar numeric value without silently coercing bool/NaN/Inf."""
    if isinstance(val, (bool, np.bool_)) or not isinstance(val, (int, float, np.number)):
        raise ValueError(f"{label} must be a finite real number, got {val!r}")
    out = float(val)
    if not math.isfinite(out):
        raise ValueError(f"{label} must be finite, got {val!r}")
    if strictly_positive and out <= 0.0:
        raise ValueError(f"{label} must be > 0, got {out!r}")
    if min_value is not None and out < min_value:
        raise ValueError(f"{label} must be >= {min_value}, got {out!r}")
    return out


def _coerce_float_vector(
    raw: Any,
    label: str,
    *,
    min_value: float | None = None,
    strictly_positive: bool = False,
) -> list[float]:
    """Validate and convert a 1-D real numeric sequence into a list of finite floats."""
    if isinstance(raw, (str, bytes, bytearray, Mapping)):
        raise ValueError(f"{label} must be a 1-D numeric sequence, got {type(raw).__name__}")
    if isinstance(raw, np.ndarray):
        if raw.ndim != 1:
            raise ValueError(f"{label} must be 1-D, got shape {raw.shape}")
        items = raw.tolist()
    elif isinstance(raw, Iterable):
        items = list(raw)
    else:
        raise ValueError(f"{label} must be a 1-D numeric sequence, got {type(raw).__name__}")
    if len(items) == 0:
        raise ValueError(f"{label} must be non-empty")
    return [
        _coerce_finite_float(
            item,
            f"{label}[{i}]",
            min_value=min_value,
            strictly_positive=strictly_positive,
        )
        for i, item in enumerate(items)
    ]


def _extract_axis_acc_from_mapping(
    sub: Mapping[str, Any],
    axis: str,
    label: str,
) -> float | None:
    """Extract broadband acceleration for axis ``'Z'`` or ``'Y'`` from nested or flat dicts.

    Supports real ``l4_physics`` / ``m3_blind`` shapes:
    - ``{"Z": {"acc": ...}, "Y": {"acc": ...}}`` (from ``screen.widened`` / ``damping``)
    - ``{"Z": 4.2, "Y": 3.1}`` (from ``strict_broadband``)
    - ``{"z_peak": 4.2, "y_peak": 3.1}`` / ``{"broadband_z_acc": ..., "broadband_y_acc": ...}``
    """
    ax_upper = axis.upper()
    ax_lower = axis.lower()

    for ax_key in (ax_upper, ax_lower):
        if ax_key in sub and sub[ax_key] is not None:
            val = sub[ax_key]
            if isinstance(val, Mapping):
                for acc_key in ("acc", "peak_acc", "peak"):
                    if acc_key in val and val[acc_key] is not None:
                        return _coerce_finite_float(
                            val[acc_key],
                            f"{label}[{ax_key!r}][{acc_key!r}]",
                            min_value=0.0,
                        )
                raise ValueError(
                    f"{label}[{ax_key!r}] mapping is missing a finite 'acc' peak value"
                )
            return _coerce_finite_float(val, f"{label}[{ax_key!r}]", min_value=0.0)

    flat_keys = (
        ("z_peak", "broadband_z_acc", "broadband_frf_z")
        if ax_upper == "Z"
        else ("y_peak", "broadband_y_acc", "broadband_frf_y")
    )
    for k in flat_keys:
        if k in sub and sub[k] is not None:
            return _coerce_finite_float(sub[k], f"{label}[{k!r}]", min_value=0.0)
    return None


def _support_targets(sources: Sequence[Mapping[str, Any]]) -> dict[str, float | None]:
    """Read signed reactions and a complete stability envelope from the same record.

    Lossy utilization ratios (in particular a capped rail ratio) are not readings.
    Reject contradictory aliases rather than choosing a favorable result.
    """
    for src in sources:
        require(isinstance(src, Mapping) and src.get("engineering_release", False) is False,
                "support metrics must be a mapping with engineering_release=False")

    def scalar(*names: str) -> float | None:
        values = [_coerce_finite_float(src[k], k) for src in sources for k in names
                  if src.get(k) is not None]
        if not values:
            return None
        require(all(math.isclose(v, values[0], rel_tol=1e-12) for v in values),
                f"conflicting {names[0]} readings")
        return min(values)

    margin = scalar("min_overturning_margin")
    factors = tuple(scalar(name) for name in ("k_nom", "k_105", "k_park"))
    if all(k is not None for k in factors):
        derived = overturning_margin(*factors)
        require(margin is None or math.isclose(margin, derived, rel_tol=1e-12),
                "conflicting min_overturning_margin")
        margin = derived if margin is None else min(margin, derived)
    elif margin is not None:
        # A direct envelope may accompany partial raw factors. A supplied
        # minimum can never exceed any of the individual normalized margins.
        for k, required in zip(factors, (1.50, 1.50, 1.25), strict=True):
            if k is not None:
                bound = k / required
                require(margin <= bound or math.isclose(margin, bound, rel_tol=1e-12),
                        "conflicting min_overturning_margin")
                margin = min(margin, bound)
    return dict(min_rail_kn=scalar("min_rail_kn", "rail_kn"),
                min_seat_kn=scalar("min_seat_kn", "seat_kn"),
                min_overturning_margin=margin)


def support_targets_from_metrics(metrics: Mapping[str, Any]) -> dict[str, float | None]:
    """Return the three ModalStateObservation kwargs for a facade metrics block."""
    return _support_targets((metrics,))


def observations_from_l4_physics_records(
    records: Iterable[Mapping[str, Any]],
    *,
    n_modes: int = DEFAULT_N_MODES,
    admissible_only: bool = False,
    strict: bool = True,
    allow_prior_fallback: bool = False,
) -> list[ModalStateObservation]:
    """Decoupled plain-dict adapter ingesting real ``L4-A`` DOE records without importing ``l4_physics``.

    Accepts both flat ``l4_surrogate`` observation dicts and raw nested
    ``l4_physics`` / M1-M3 dicts (including ``extract_modal_state`` fields
    ``effective_masses``, ``participation_factors``, ``static_stress_mpa``,
    ``static_deflection``, plus ``generative_grammar.gate`` fields ``damping``,
    ``strict_broadband``, ``row``, ``metrics``, ``clash_guard``, ``stability``).

    When ``strict=True`` (the default), missing or non-finite required real
    physics responses (``hz``, modal effective masses/participation vectors,
    ``stress``, ``deflection``, ``lambda_cr``, and ``broadband_z/y``) raise
    ``KeyError`` / ``ValueError`` immediately instead of silently substituting
    the synthetic Euler-Timoshenko prior. Opt-in synthetic fallback requires
    passing BOTH ``strict=False`` and ``allow_prior_fallback=True``.

    Malformed modal vectors whose length disagrees with ``hz`` ALWAYS raise
    ``ValueError`` (never silently padded or truncated).
    """
    require(n_modes >= 2, f"n_modes must be >= 2, got {n_modes}")
    if strict and allow_prior_fallback:
        raise ValueError(
            "allow_prior_fallback=True is incompatible with strict=True; "
            "pass strict=False, allow_prior_fallback=True explicitly for opt-in synthetic fallback"
        )
    use_prior_fallback = (not strict) and bool(allow_prior_fallback)
    prior = EulerTimoshenkoSpectralPrior(n_modes=n_modes) if use_prior_fallback else None
    observations: list[ModalStateObservation] = []

    for idx, rec in enumerate(records):
        require(isinstance(rec, Mapping), f"record[{idx}] must be a mapping")

        result_block = rec.get("result") if isinstance(rec.get("result"), Mapping) else {}
        row = (
            rec.get("row")
            if isinstance(rec.get("row"), Mapping)
            else (result_block.get("row") if isinstance(result_block.get("row"), Mapping) else {})
        )
        modal_state = (
            rec.get("modal_state")
            if isinstance(rec.get("modal_state"), Mapping)
            else (
                result_block.get("modal_state")
                if isinstance(result_block.get("modal_state"), Mapping)
                else {}
            )
        )
        metrics = (
            row.get("metrics")
            if isinstance(row.get("metrics"), Mapping)
            else (
                rec.get("metrics")
                if isinstance(rec.get("metrics"), Mapping)
                else (
                    result_block.get("metrics")
                    if isinstance(result_block.get("metrics"), Mapping)
                    else {}
                )
            )
        )
        clash = (
            rec.get("clash_guard")
            if isinstance(rec.get("clash_guard"), Mapping)
            else (
                result_block.get("clash_guard")
                if isinstance(result_block.get("clash_guard"), Mapping)
                else {}
            )
        )
        stability = (
            rec.get("stability")
            if isinstance(rec.get("stability"), Mapping)
            else (
                result_block.get("stability")
                if isinstance(result_block.get("stability"), Mapping)
                else {}
            )
        )

        for block_name, block in (
            ("record", rec),
            ("modal_state", modal_state),
            ("row", row),
            ("metrics", metrics),
            ("result", result_block),
        ):
            if "engineering_release" in block:
                require(
                    block["engineering_release"] is False,
                    f"record[{idx}].{block_name} violates engineering_release=False",
                )

        sources: tuple[Mapping[str, Any], ...] = (rec, modal_state, row, metrics, result_block)
        extra_metrics = [block["metrics"] for block in (rec, row, result_block)
                         if isinstance(block.get("metrics"), Mapping) and block["metrics"] is not metrics]
        support_targets = _support_targets((*sources, *extra_metrics))

        obs_id = str(
            rec.get("observation_id")
            or rec.get("candidate_id")
            or row.get("id")
            or f"l4a_rec_{idx:04d}"
        )
        bridge_id = str(rec.get("bridge_id") or row.get("bridge_id") or "l4a_bridge_unknown")
        topo = str(
            rec.get("topology_family")
            or row.get("topology_family")
            or rec.get("recipe_name")
            or "l4a_topology"
        )
        descriptors = _derive_descriptors_from_record(rec)
        prior_state = prior.predict_single(descriptors) if prior is not None else None

        # 1. Modal frequencies (Hz) & angular frequencies (rad/s).
        raw_hz: Any = None
        for src in sources:
            if "hz" in src and src["hz"] is not None:
                raw_hz = src["hz"]
                break

        if raw_hz is not None:
            hz_raw = _coerce_float_vector(raw_hz, f"record[{idx}].hz", strictly_positive=True)
            raw_hz_len = len(hz_raw)
            if raw_hz_len < n_modes:
                if use_prior_fallback and prior_state is not None:
                    pad_scale = hz_raw[-1] / max(float(prior_state.hz[0, raw_hz_len - 1]), 1e-6)
                    hz_list = list(hz_raw) + (prior_state.hz[0, raw_hz_len:] * pad_scale).tolist()
                else:
                    raise ValueError(
                        f"record[{idx}] hz has length {raw_hz_len}, expected at least n_modes={n_modes}"
                    )
            else:
                hz_list = hz_raw[:n_modes]
        elif use_prior_fallback and prior_state is not None:
            f1_raw: Any = None
            for src in sources:
                if "f1_walk_hz" in src and src["f1_walk_hz"] is not None:
                    f1_raw = src["f1_walk_hz"]
                    break
            f1 = (
                _coerce_finite_float(f1_raw, f"record[{idx}].f1_walk_hz", strictly_positive=True)
                if f1_raw is not None
                else float(prior_state.hz[0, 0])
            )
            scale = f1 / max(float(prior_state.hz[0, 0]), 1e-6)
            hz_list = (prior_state.hz[0] * scale).tolist()[:n_modes]
            raw_hz_len = len(hz_list)
        else:
            raise KeyError(
                f"record[{idx}] missing required real physics response 'hz' "
                "(pass strict=False, allow_prior_fallback=True for opt-in synthetic fallback)"
            )

        hz_tuple = tuple(float(v) for v in hz_list[:n_modes])

        raw_omega: Any = None
        for src in sources:
            if "omega_rad_s" in src and src["omega_rad_s"] is not None:
                raw_omega = src["omega_rad_s"]
                break
        if raw_omega is not None:
            omega_raw = _coerce_float_vector(
                raw_omega, f"record[{idx}].omega_rad_s", strictly_positive=True
            )
            if len(omega_raw) != raw_hz_len:
                raise ValueError(
                    f"record[{idx}] omega_rad_s length ({len(omega_raw)}) does not match "
                    f"hz length ({raw_hz_len})"
                )
            omega_tuple = tuple(float(v) for v in omega_raw[:n_modes])
        else:
            omega_tuple = tuple(2.0 * math.pi * f for f in hz_tuple)

        # 2. Modal effective masses & platform participation amplitudes.
        # Supports BOTH flat keys (modal_effective_mass_z/y, participation_z/y) AND
        # nested real l4_physics keys (effective_masses={"Z": [...], "Y": [...]},
        # participation_factors={"Z": [...], "Y": [...]}).
        def _extract_modal_vector(
            flat_key: str,
            nested_key: str,
            axis: str,
            *,
            min_value: float | None,
            fallback_arr: np.ndarray | None,
        ) -> tuple[float, ...]:
            vec: list[float] | None = None
            source_label = flat_key
            for src in sources:
                if flat_key in src and src[flat_key] is not None:
                    source_label = flat_key
                    vec = _coerce_float_vector(
                        src[flat_key], f"record[{idx}].{flat_key}", min_value=min_value
                    )
                    break
                if nested_key in src and src[nested_key] is not None:
                    nested = src[nested_key]
                    if not isinstance(nested, Mapping):
                        raise ValueError(
                            f"record[{idx}].{nested_key} must be a mapping with 'Z'/'Y' keys, "
                            f"got {type(nested).__name__}"
                        )
                    for ax_key in (axis.upper(), axis.lower()):
                        if ax_key in nested and nested[ax_key] is not None:
                            source_label = f"{nested_key}[{ax_key!r}]"
                            vec = _coerce_float_vector(
                                nested[ax_key],
                                f"record[{idx}].{nested_key}[{ax_key!r}]",
                                min_value=min_value,
                            )
                            break
                    if vec is not None:
                        break

            if vec is not None:
                if len(vec) != raw_hz_len:
                    raise ValueError(
                        f"record[{idx}] modal vector '{source_label}' length ({len(vec)}) "
                        f"does not match hz length ({raw_hz_len}); refusing to silently "
                        "pad or truncate malformed modal vector"
                    )
                if len(vec) < n_modes:
                    raise ValueError(
                        f"record[{idx}] modal vector '{source_label}' length ({len(vec)}) "
                        f"is smaller than n_modes={n_modes}"
                    )
                return tuple(float(v) for v in vec[:n_modes])

            if use_prior_fallback and fallback_arr is not None:
                return tuple(float(v) for v in fallback_arr[:n_modes])
            raise KeyError(
                f"record[{idx}] missing required real physics modal vector "
                f"'{flat_key}' / '{nested_key}[{axis.upper()!r}]'"
            )

        eff_mz = _extract_modal_vector(
            "modal_effective_mass_z",
            "effective_masses",
            "Z",
            min_value=0.0,
            fallback_arr=None if prior_state is None else prior_state.modal_effective_mass_z[0],
        )
        eff_my = _extract_modal_vector(
            "modal_effective_mass_y",
            "effective_masses",
            "Y",
            min_value=0.0,
            fallback_arr=None if prior_state is None else prior_state.modal_effective_mass_y[0],
        )
        part_z = _extract_modal_vector(
            "participation_z",
            "participation_factors",
            "Z",
            min_value=None,
            fallback_arr=None if prior_state is None else prior_state.participation_z[0],
        )
        part_y = _extract_modal_vector(
            "participation_y",
            "participation_factors",
            "Y",
            min_value=None,
            fallback_arr=None if prior_state is None else prior_state.participation_y[0],
        )

        # 3. Static stress, static deflection (max(live_arm, live_bay)), and buckling factor.
        def _pick_scalar_response(
            keys: Sequence[str],
            *,
            field_name: str,
            fallback: float | None,
            strictly_positive: bool = True,
            min_value: float | None = None,
        ) -> float:
            for src in sources:
                for k in keys:
                    if k in src and src[k] is not None:
                        return _coerce_finite_float(
                            src[k],
                            f"record[{idx}].{k}",
                            min_value=min_value,
                            strictly_positive=strictly_positive,
                        )
            if fallback is not None:
                return float(fallback)
            raise KeyError(
                f"record[{idx}] missing required real physics response '{field_name}' "
                f"(checked keys={tuple(keys)})"
            )

        stress_mpa = _pick_scalar_response(
            ("static_stress_mpa", "stress_mpa", "peak_stress_mpa"),
            field_name="stress_mpa",
            fallback=None if prior_state is None else float(prior_state.stress_mpa[0]),
            strictly_positive=True,
        )

        # Static deflection: native support for nested static_deflection={"live_arm", "live_bay"}
        # (taking max(live_arm, live_bay)) alongside flat ratio keys and row live_arm/live_bay ratios.
        defl_ratio: float | None = None
        for src in sources:
            for direct_key in ("live_deflection_ratio", "deflection_ratio"):
                if direct_key in src and src[direct_key] is not None:
                    defl_ratio = _coerce_finite_float(
                        src[direct_key], f"record[{idx}].{direct_key}", strictly_positive=True
                    )
                    break
            if defl_ratio is not None:
                break

            if "static_deflection" in src and src["static_deflection"] is not None:
                sd_map = src["static_deflection"]
                if not isinstance(sd_map, Mapping):
                    raise ValueError(
                        f"record[{idx}].static_deflection must be a mapping with 'live_arm'/'live_bay', "
                        f"got {type(sd_map).__name__}"
                    )
                if (
                    "live_arm" not in sd_map
                    or sd_map["live_arm"] is None
                    or "live_bay" not in sd_map
                    or sd_map["live_bay"] is None
                ):
                    raise KeyError(
                        f"record[{idx}].static_deflection must provide both 'live_arm' and 'live_bay'"
                    )
                arm_val = _coerce_finite_float(
                    sd_map["live_arm"], f"record[{idx}].static_deflection['live_arm']", min_value=0.0
                )
                bay_val = _coerce_finite_float(
                    sd_map["live_bay"], f"record[{idx}].static_deflection['live_bay']", min_value=0.0
                )
                defl_ratio = max(arm_val, bay_val)
                if defl_ratio <= 0.0:
                    raise ValueError(
                        f"record[{idx}].static_deflection max(live_arm, live_bay) must be > 0, got {defl_ratio!r}"
                    )
                break

            ratio_pair_vals: list[float] = []
            for pair_key in ("live_arm_ratio", "live_bay_ratio"):
                if pair_key in src and src[pair_key] is not None:
                    ratio_pair_vals.append(
                        _coerce_finite_float(src[pair_key], f"record[{idx}].{pair_key}", min_value=0.0)
                    )
            if ratio_pair_vals:
                defl_ratio = max(ratio_pair_vals)
                if defl_ratio <= 0.0:
                    raise ValueError(
                        f"record[{idx}] max(live_arm_ratio, live_bay_ratio) must be > 0, got {defl_ratio!r}"
                    )
                break

            raw_pair_vals: list[float] = []
            for pair_key in ("live_arm", "live_bay"):
                if pair_key in src and src[pair_key] is not None:
                    raw_pair_vals.append(
                        _coerce_finite_float(src[pair_key], f"record[{idx}].{pair_key}", min_value=0.0)
                    )
            if raw_pair_vals:
                defl_ratio = max(raw_pair_vals)
                if defl_ratio <= 0.0:
                    raise ValueError(
                        f"record[{idx}] max(live_arm, live_bay) must be > 0, got {defl_ratio!r}"
                    )
                break

        if defl_ratio is None:
            if use_prior_fallback and prior_state is not None:
                defl_ratio = float(prior_state.live_deflection_ratio[0])
            else:
                raise KeyError(
                    f"record[{idx}] missing required real physics response "
                    "'live_deflection_ratio' / 'static_deflection' / 'live_arm_ratio'"
                )

        lambda_cr = _pick_scalar_response(
            ("lambda_cr", "consistent_lambda_cr", "buckling_factor"),
            field_name="lambda_cr",
            fallback=None if prior_state is None else float(prior_state.lambda_cr[0]),
            strictly_positive=True,
        )
        stress_limit = _pick_scalar_response(
            ("stress_limit_mpa", "grade_limit_mpa"),
            field_name="stress_limit_mpa",
            fallback=250.0,
            strictly_positive=True,
        )

        # 4. Broadband FRF peaks across 1.0%, 2.0%, 3.0% damping.
        # Natively parses:
        # - broadband_z_by_damping / broadband_y_by_damping
        # - damping={"1.0": {"Z": {"acc": ...}, "Y": {"acc": ...}}, "2.0": ..., "3.0": ...}
        #   (and flat {"z_peak": ..., "y_peak": ...} per damping level)
        # - strict_broadband={"Z": ..., "Y": ...}
        # - metrics["frf"] / metrics["wide"] = {"Z": {"acc": ...}, "Y": {"acc": ...}}
        # - flat broadband_z_acc / broadband_frf_z and broadband_y_acc / broadband_frf_y
        nom_key = f"{NOMINAL_DAMPING_RATIO * 100.0:.1f}"
        z_by_d: dict[str, float] = {}
        y_by_d: dict[str, float] = {}

        raw_zb: Any = None
        raw_yb: Any = None
        for src in sources:
            if raw_zb is None and "broadband_z_by_damping" in src and src["broadband_z_by_damping"] is not None:
                raw_zb = src["broadband_z_by_damping"]
            if raw_yb is None and "broadband_y_by_damping" in src and src["broadband_y_by_damping"] is not None:
                raw_yb = src["broadband_y_by_damping"]

        if raw_zb is not None:
            if not isinstance(raw_zb, Mapping):
                raise ValueError(f"record[{idx}].broadband_z_by_damping must be a mapping")
            for k, v in raw_zb.items():
                z_by_d[str(k)] = _coerce_finite_float(
                    v, f"record[{idx}].broadband_z_by_damping[{k!r}]", min_value=0.0
                )
        if raw_yb is not None:
            if not isinstance(raw_yb, Mapping):
                raise ValueError(f"record[{idx}].broadband_y_by_damping must be a mapping")
            for k, v in raw_yb.items():
                y_by_d[str(k)] = _coerce_finite_float(
                    v, f"record[{idx}].broadband_y_by_damping[{k!r}]", min_value=0.0
                )

        damping_block: Mapping[str, Any] | None = None
        for src in sources:
            if "damping" in src and src["damping"] is not None:
                if not isinstance(src["damping"], Mapping):
                    raise ValueError(f"record[{idx}].damping must be a mapping")
                damping_block = src["damping"]
                break

        if damping_block is not None:
            for pct_key in ("1.0", "2.0", "3.0"):
                pct_int = int(float(pct_key))
                sub: Any = None
                for cand_key in (pct_key, str(pct_int), float(pct_key), pct_int):
                    if cand_key in damping_block and damping_block[cand_key] is not None:
                        sub = damping_block[cand_key]
                        break
                if sub is None:
                    continue
                if not isinstance(sub, Mapping):
                    raise ValueError(f"record[{idx}].damping[{pct_key!r}] must be a mapping")
                z_val = _extract_axis_acc_from_mapping(sub, "Z", f"record[{idx}].damping[{pct_key!r}]")
                y_val = _extract_axis_acc_from_mapping(sub, "Y", f"record[{idx}].damping[{pct_key!r}]")
                if (z_val is None or y_val is None) and not use_prior_fallback:
                    raise ValueError(
                        f"record[{idx}].damping[{pct_key!r}] missing valid Z/Y acceleration peaks"
                    )
                if z_val is not None and pct_key not in z_by_d:
                    z_by_d[pct_key] = z_val
                if y_val is not None and pct_key not in y_by_d:
                    y_by_d[pct_key] = y_val

        def _pick_nominal_broadband(axis: str) -> float | None:
            ax_upper = axis.upper()
            flat_keys = (
                ("broadband_z_acc", "broadband_frf_z")
                if ax_upper == "Z"
                else ("broadband_y_acc", "broadband_frf_y")
            )
            for src in sources:
                for k in flat_keys:
                    if k in src and src[k] is not None:
                        return _coerce_finite_float(src[k], f"record[{idx}].{k}", min_value=0.0)

                if "strict_broadband" in src and src["strict_broadband"] is not None:
                    sb = src["strict_broadband"]
                    if not isinstance(sb, Mapping):
                        raise ValueError(f"record[{idx}].strict_broadband must be a mapping")
                    if "engineering_release" in sb:
                        require(
                            sb["engineering_release"] is False,
                            f"record[{idx}].strict_broadband violates engineering_release=False",
                        )
                    sb_val = _extract_axis_acc_from_mapping(
                        sb, ax_upper, f"record[{idx}].strict_broadband"
                    )
                    if sb_val is not None:
                        return sb_val

                for frf_key in ("frf", "wide"):
                    if frf_key in src and isinstance(src[frf_key], Mapping):
                        frf_val = _extract_axis_acc_from_mapping(
                            src[frf_key], ax_upper, f"record[{idx}].{frf_key}"
                        )
                        if frf_val is not None:
                            return frf_val

            by_d = z_by_d if ax_upper == "Z" else y_by_d
            if nom_key in by_d:
                return by_d[nom_key]
            return None

        bb_z = _pick_nominal_broadband("Z")
        bb_y = _pick_nominal_broadband("Y")

        if bb_z is None or bb_y is None:
            if use_prior_fallback:
                computed_frf = exact_broadband_frf_single(
                    hz_tuple, part_z, part_y, band_hz=BROADBAND_BAND_HZ, damping_ratios=DAMPING_RATIOS
                )
                for pct_key in ("1.0", "2.0", "3.0"):
                    z_by_d.setdefault(pct_key, float(computed_frf["broadband_z_by_damping"][pct_key]))
                    y_by_d.setdefault(pct_key, float(computed_frf["broadband_y_by_damping"][pct_key]))
                if bb_z is None:
                    bb_z = float(z_by_d.get(nom_key, computed_frf["broadband_z_acc"]))
                if bb_y is None:
                    bb_y = float(y_by_d.get(nom_key, computed_frf["broadband_y_acc"]))
            else:
                missing_bb = [
                    name
                    for name, val in (("broadband_z_acc", bb_z), ("broadband_y_acc", bb_y))
                    if val is None
                ]
                raise KeyError(
                    f"record[{idx}] missing required real physics broadband response {missing_bb} "
                    f"(checked flat keys, 'strict_broadband', 'frf'/'wide', and 'damping[{nom_key!r}]')"
                )
        elif use_prior_fallback:
            missing_levels = [
                pct_key for pct_key in ("1.0", "2.0", "3.0") if pct_key not in z_by_d or pct_key not in y_by_d
            ]
            if missing_levels:
                computed_frf = exact_broadband_frf_single(
                    hz_tuple, part_z, part_y, band_hz=BROADBAND_BAND_HZ, damping_ratios=DAMPING_RATIOS
                )
                for pct_key in missing_levels:
                    z_by_d.setdefault(pct_key, float(computed_frf["broadband_z_by_damping"][pct_key]))
                    y_by_d.setdefault(pct_key, float(computed_frf["broadband_y_by_damping"][pct_key]))

        z_by_d[nom_key] = float(bb_z)
        y_by_d[nom_key] = float(bb_y)

        # Gate flags.
        if "solver_converged" in rec:
            converged = bool(rec["solver_converged"])
        elif "solver_converged" in row:
            converged = bool(row["solver_converged"])
        elif "passed" in stability:
            converged = bool(stability["passed"])
        else:
            converged = True

        if "zero_clash_verified" in rec:
            zero_clash = bool(rec["zero_clash_verified"])
        elif "zero_clash" in clash:
            zero_clash = bool(clash["zero_clash"])
        else:
            zero_clash = True

        physics_sha = str(
            rec.get("physics_sha256")
            or modal_state.get("physics_sha256")
            or row.get("physics_sha256")
            or result_block.get("physics_sha256")
            or ""
        )
        prescription_id = rec.get("prescription_id")
        presc = None if prescription_id is None else str(prescription_id)

        sides = rec.get("side_participation_factors", modal_state.get("side_participation_factors"))
        def side_vectors(axis: str):
            raw = rec.get("side_participation_" + axis.lower())
            if sides is not None:
                raw = sides[axis]
            if raw is None:
                return None
            values = np.asarray(raw, dtype=float)
            require(values.shape == (2, raw_hz_len) and np.isfinite(values).all(),
                    f"record[{idx}] invalid landing coordinates for {axis}")
            return tuple(tuple(row) for row in values[:, :n_modes].tolist())

        obs = ModalStateObservation(
            observation_id=obs_id,
            bridge_id=bridge_id,
            topology_family=topo,
            descriptors=descriptors,
            hz=hz_tuple,
            omega_rad_s=omega_tuple,
            modal_effective_mass_z=eff_mz,
            modal_effective_mass_y=eff_my,
            participation_z=part_z,
            participation_y=part_y,
            side_participation_z=side_vectors("Z"),
            side_participation_y=side_vectors("Y"),
            **support_targets,
            stress_mpa=stress_mpa,
            live_deflection_ratio=defl_ratio,
            lambda_cr=lambda_cr,
            broadband_z_acc=bb_z,
            broadband_y_acc=bb_y,
            broadband_z_by_damping=z_by_d,
            broadband_y_by_damping=y_by_d,
            solver_converged=converged,
            zero_clash_verified=zero_clash,
            stress_limit_mpa=stress_limit,
            physics_sha256=physics_sha,
            prescription_id=presc,
            engineering_release=False,
        )
        if admissible_only and not obs.is_admissible_for_training():
            continue
        observations.append(obs)

    return observations


def load_observations_from_l4_physics_json(
    path: str | Path,
    *,
    n_modes: int | None = None,
    admissible_only: bool = False,
    strict: bool = True,
    allow_prior_fallback: bool = False,
) -> list[ModalStateObservation]:
    """Load L4 records, retaining the complete Wave 1B transfer spectrum by default."""
    src = Path(path)
    raw = json.loads(src.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        records = raw
    elif isinstance(raw, Mapping) and isinstance(raw.get("records"), list):
        records = raw["records"]
    elif isinstance(raw, Mapping) and isinstance(raw.get("observations"), list):
        records = raw["observations"]
    else:
        raise ValueError(f"Expected JSON list or object with 'records'/'observations' in {src}")
    if n_modes is None:
        n_modes = DEFAULT_N_MODES
        if isinstance(raw, Mapping) and raw.get("schema") == "L4-B-DOE-1" and records:
            counts = {len(r["modal_state"]["hz"]) for r in records}
            require(len(counts) == 1, "inconsistent Wave 1B spectra")
            n_modes = counts.pop()
    return observations_from_l4_physics_records(
        records,
        n_modes=n_modes,
        admissible_only=admissible_only,
        strict=strict,
        allow_prior_fallback=allow_prior_fallback,
    )
