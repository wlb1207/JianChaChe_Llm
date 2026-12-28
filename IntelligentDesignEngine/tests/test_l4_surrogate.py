"""Offline verification suite for ``l4_surrogate`` (pure NumPy/SciPy, < 15s).

Verifies:
1. Exact damped harmonic transfer function over [1.35, 3.30] Hz (1%, 2%, 3%)
   & Monte Carlo P_safe / P_unsafe consistency.
2. ARD Matérn-5/2 GP analytic gradient & rank-1 Cholesky online update exactness.
3. Multi-bridge resonant-crossing synthetic LOBO benchmark across all 6 models:
   ModalSpacePIGP outperforms DirectPIGPModel & PureGPModel with 0% unsafe false-pass.
4. Zero-leakage LOBO guard raises ValueError on any bridge overlap.
5. TwoStageSafetyScreener hits SAFE_PASS, SAFE_PRUNE, ABSTAIN_OOD, rejects
   clashing/unconverged writes, admits valid negative observations, reduces
   sigma & abstention rate honestly, saves real solver calls in ON vs OFF
   ablation with 0% unsafe false-pass & <2% false-reject, and emits
   m4_facade-compatible EvolutionEvent JSON.
6. Decoupled L4-A DOE record adapter, permanent engineering_release=False
   enforcement, and AST zero-forbidden-import isolation audit.
"""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.l4_surrogate import (
    ALL_BENCHMARK_MODEL_NAMES,
    ARDMatern52GP,
    BROADBAND_BAND_HZ,
    DAMPING_RATIOS,
    DEFAULT_SAFETY_LIMITS,
    ENGINEERING_RELEASE,
    DirectPIGPModel,
    EulerTimoshenkoSpectralPrior,
    EvolutionEvent,
    LoboBenchmarkReport,
    LoboFoldMetrics,
    ModalSpacePIGP,
    ModalStateObservation,
    PureGPModel,
    RandomForestModel,
    RawSpectralPriorModel,
    RidgePolyModel,
    SafetyLimits,
    ScreeningAblationReport,
    ScreeningDecision,
    SurrogatePrediction,
    TwoStageSafetyScreener,
    exact_broadband_frf_single,
    exact_harmonic_transfer_peaks,
    load_observations_from_l4_physics_json,
    observations_from_l4_physics_records,
    run_lobo_benchmark,
    run_screening_ablation,
    validate_lobo_split,
    verify_seal,
)
from IntelligentDesignEngine.deep_span.l4_surrogate.spectral_prior import (
    DESCRIPTOR_NAMES,
    descriptors_to_matrix,
)


# ---------------------------------------------------------------------------
# Realistic Synthetic Multi-Bridge Resonant Physics Generator
# ---------------------------------------------------------------------------
# True 3-D gantry physics deviates smoothly from the simplified 1-D Euler-
# Timoshenko prior via portal-diaphragm warping, stay-cantilever interaction,
# and splice compliance coupling. Those smooth 15-28% modal frequency shifts
# push modes cleanly INTO and OUT OF [1.35, 3.30] Hz, producing razor-sharp
# resonant cliffs in broadband Z/Y peak accelerations across unseen bridges.

_SYNTH_PRIOR = EulerTimoshenkoSpectralPrior(n_modes=6)


def _synthetic_true_physics(
    descriptors: dict[str, float],
    *,
    observation_id: str,
    bridge_id: str,
    topology_family: str,
    solver_converged: bool = True,
    zero_clash_verified: bool = True,
    prescription_id: str | None = None,
    noise_rng: np.random.Generator | None = None,
) -> ModalStateObservation:
    """Evaluate smooth 3-D modal/static physics + exact broadband harmonic FRF."""
    prior_out = _SYNTH_PRIOR.predict_single(descriptors)
    sd = float(descriptors["span_to_depth_ratio"])
    cw = float(descriptors["chord_web_inertia_ratio"])
    st = float(descriptors["stay_stiffness_ratio"])
    mr = float(descriptors["mass_ratio"])
    me = float(descriptors["material_stiffness_ratio"])
    dp = float(descriptors["depth_profile_factor"])
    sp = float(descriptors["splice_rotational_compliance"])
    sc = float(descriptors.get("span_scale", 1.0))
    cr = float(descriptors.get("cantilever_ratio", 0.28))
    lr = float(descriptors.get("load_intensity_ratio", 1.0))

    # Smooth 3-D diaphragm/portal frequency shift relative to 1-D prior (~12-28%).
    # Deliberately large enough that true modes cross [1.35, 3.30] Hz where the
    # 1-D prior misses the crossing!
    mode_idx = np.arange(6, dtype=float)
    z_portal_shift = (
        0.22
        + 0.14 * math.tanh((sd - 20.0) / 7.5)
        - 0.16 * (dp - 1.0)
        + 0.12 * st / (1.0 + 0.5 * st)
        - 0.18 * sp
        - 0.08 * math.log(max(cw, 0.2))
        + 0.07 * (sc - 1.0)
    )
    hz_mult = 1.0 + z_portal_shift * (1.0 - 0.05 * mode_idx) + 0.06 * math.sin(0.9 * (cr - 0.28) * 6.0)
    hz_true = np.maximum(prior_out.hz[0] * hz_mult, 0.18)

    # Smooth 3-D platform participation modulation (amplifies modes near resonance).
    pz_mult = 1.08 + 0.16 * (cr - 0.28) * 2.5 - 0.10 * st + 0.12 * sp + 0.05 * (dp - 1.0)
    py_mult = 1.12 - 0.18 * st / (1.0 + 0.4 * st) + 0.14 * cw * 0.25 + 0.10 * sp
    part_z = np.maximum(prior_out.participation_z[0] * pz_mult, 0.02)
    part_y = np.maximum(prior_out.participation_y[0] * py_mult, 0.02)

    # Smooth 3-D static & consistent-K_G buckling corrections (log-smooth).
    stress_true = float(prior_out.stress_mpa[0]) * math.exp(
        0.10 + 0.09 * (sd - 20.0) / 10.0 - 0.12 * (dp - 1.0) + 0.08 * sp + 0.06 * (lr - 1.0)
    )
    defl_true = float(prior_out.live_deflection_ratio[0]) * math.exp(
        0.08 + 0.11 * (cr - 0.28) * 3.0 + 0.09 * sp - 0.08 * st + 0.05 * (1.0 - me)
    )
    lambda_true = float(prior_out.lambda_cr[0]) * math.exp(
        -0.08 + 0.12 * st - 0.14 * sp - 0.09 * (sd - 20.0) / 12.0 + 0.07 * (dp - 1.0)
    )

    if noise_rng is not None:
        hz_true = np.maximum(hz_true * (1.0 + noise_rng.normal(0.0, 0.004, size=6)), 0.18)
        part_z = np.maximum(part_z * (1.0 + noise_rng.normal(0.0, 0.008, size=6)), 0.02)
        part_y = np.maximum(part_y * (1.0 + noise_rng.normal(0.0, 0.008, size=6)), 0.02)
        stress_true *= math.exp(float(noise_rng.normal(0.0, 0.006)))
        defl_true *= math.exp(float(noise_rng.normal(0.0, 0.006)))
        lambda_true *= math.exp(float(noise_rng.normal(0.0, 0.006)))

    frf = exact_broadband_frf_single(
        hz_true,
        part_z,
        part_y,
        band_hz=BROADBAND_BAND_HZ,
        damping_ratios=DAMPING_RATIOS,
        n_grid=512,
    )

    return ModalStateObservation(
        observation_id=observation_id,
        bridge_id=bridge_id,
        topology_family=topology_family,
        descriptors=dict(descriptors),
        hz=tuple(float(v) for v in hz_true),
        omega_rad_s=tuple(float(2.0 * math.pi * v) for v in hz_true),
        modal_effective_mass_z=tuple(float(v) for v in prior_out.modal_effective_mass_z[0]),
        modal_effective_mass_y=tuple(float(v) for v in prior_out.modal_effective_mass_y[0]),
        participation_z=tuple(float(v) for v in part_z),
        participation_y=tuple(float(v) for v in part_y),
        stress_mpa=stress_true,
        live_deflection_ratio=defl_true,
        lambda_cr=lambda_true,
        broadband_z_acc=float(frf["broadband_z_acc"]),
        broadband_y_acc=float(frf["broadband_y_acc"]),
        broadband_z_by_damping=dict(frf["broadband_z_by_damping"]),
        broadband_y_by_damping=dict(frf["broadband_y_by_damping"]),
        solver_converged=solver_converged,
        zero_clash_verified=zero_clash_verified,
        prescription_id=prescription_id,
        engineering_release=False,
    )


def _generate_multi_bridge_dataset(
    seed: int = 20261228,
    *,
    designs_per_bridge: int = 10,
) -> list[ModalStateObservation]:
    """Generate 5 bridges x designs_per_bridge observations with sharp band-edge resonance crossings."""
    rng = np.random.default_rng(seed)
    bridge_specs = [
        ("B1_26m", 0.68, 0.90),
        ("B2_32m", 0.82, 1.00),
        ("B3_38m", 0.96, 1.08),
        ("B4_44m", 1.10, 1.16),
        ("B5_48m", 1.22, 1.24),
    ]
    topologies = ("uniform_pratt", "haunched_warren", "fishbelly_xbrace", "stayed_kbrace")
    observations: list[ModalStateObservation] = []

    for b_idx, (bridge_id, span_scale, base_load) in enumerate(bridge_specs):
        # Sweep span-to-depth and stays systematically so every bridge contains
        # safe non-resonant designs AND unsafe resonant/static designs.
        sd_grid = np.linspace(12.5, 29.5, designs_per_bridge)
        for j, sd_base in enumerate(sd_grid):
            topo = topologies[j % len(topologies)]
            depth_prof = {"uniform_pratt": 1.0, "haunched_warren": 1.28, "fishbelly_xbrace": 0.95, "stayed_kbrace": 1.16}[topo]
            stay_base = {"uniform_pratt": 0.12, "haunched_warren": 0.85, "fishbelly_xbrace": 0.45, "stayed_kbrace": 1.35}[topo]
            descs = {
                "span_to_depth_ratio": float(np.clip(sd_base + rng.uniform(-0.8, 0.8), 11.0, 31.0)),
                "chord_web_inertia_ratio": float(rng.uniform(0.35, 1.85)),
                "stay_stiffness_ratio": float(np.clip(stay_base + rng.uniform(-0.15, 0.30), 0.0, 2.0)),
                "mass_ratio": float(rng.uniform(0.65, 1.55)),
                "material_stiffness_ratio": float(rng.choice([0.78, 0.90, 1.0])),
                "depth_profile_factor": float(np.clip(depth_prof + rng.uniform(-0.06, 0.06), 0.82, 1.42)),
                "splice_rotational_compliance": float(rng.uniform(0.02, 0.34)),
                "span_scale": float(span_scale),
                "cantilever_ratio": float(rng.uniform(0.20, 0.36)),
                "load_intensity_ratio": float(np.clip(base_load + rng.uniform(-0.22, 0.28), 0.60, 1.65)),
            }
            obs = _synthetic_true_physics(
                descs,
                observation_id=f"{bridge_id}_cand_{j:02d}",
                bridge_id=bridge_id,
                topology_family=topo,
                prescription_id=f"RX_{b_idx}_{j:02d}",
                noise_rng=rng,
            )
            observations.append(obs)
    return observations


# ---------------------------------------------------------------------------
# 1. Exact Harmonic Transfer Function & Monte Carlo P_safe Consistency
# ---------------------------------------------------------------------------


def test_exact_harmonic_transfer_function_matches_dense_reference() -> None:
    """Batch & single FRF must match an independent 6,001-point sweep at 1%, 2%, 3% damping."""
    hz = np.array([[0.92, 1.48, 2.27, 3.24, 4.55, 6.10], [1.10, 1.36, 2.88, 3.42, 4.90, 6.50]])
    pz = np.array([[0.15, 0.52, 0.24, 0.41, 0.14, 0.10], [0.18, 0.48, 0.33, 0.29, 0.12, 0.09]])
    py = np.array([[0.46, 0.16, 0.39, 0.15, 0.21, 0.12], [0.40, 0.22, 0.44, 0.18, 0.17, 0.11]])

    fast_peaks = exact_harmonic_transfer_peaks(
        hz, pz, py, band_hz=BROADBAND_BAND_HZ, damping_ratios=DAMPING_RATIOS, n_base_grid=128
    )

    # Independent 6,001-point reference matching m1_physics/results.py equation directly.
    for zeta in DAMPING_RATIOS:
        for i in range(hz.shape[0]):
            dense_grid = np.unique(
                np.r_[
                    np.linspace(1.35, 3.30, 6001),
                    np.clip(hz[i], 1.35, 3.30),
                    np.clip(hz[i] / math.sqrt(1.0 - 2.0 * zeta * zeta), 1.35, 3.30),
                ]
            )
            w = dense_grid[:, None]
            H = -(w * w) / (hz[i] ** 2 - w * w + 2j * zeta * w * hz[i])
            ref_z = float(np.max(np.abs(H @ (pz[i] ** 2))))
            ref_y = float(np.max(np.abs(H @ (py[i] ** 2))))
            got_z = float(fast_peaks[zeta][0][i])
            got_y = float(fast_peaks[zeta][1][i])
            assert abs(got_z - ref_z) / max(ref_z, 1e-9) < 1e-4
            assert abs(got_y - ref_y) / max(ref_y, 1e-9) < 1e-4

    # Resonant damping sensitivity: 1% damping peak > 2% damping peak > 3% damping peak.
    assert fast_peaks[0.01][0][0] > fast_peaks[0.02][0][0] > fast_peaks[0.03][0][0]
    assert fast_peaks[0.01][1][0] > fast_peaks[0.02][1][0] > fast_peaks[0.03][1][0]

    # Single-design convenience wrapper must match batch results.
    single = exact_broadband_frf_single(hz[0], pz[0], py[0])
    assert single["engineering_release"] is False
    assert math.isclose(single["broadband_z_acc"], float(fast_peaks[0.02][0][0]), rel_tol=1e-4)
    assert math.isclose(single["broadband_y_acc"], float(fast_peaks[0.02][1][0]), rel_tol=1e-4)


def test_band_edge_resonance_cliff_and_mc_p_safe_consistency() -> None:
    """Crossing a mode into [1.35, 3.30] Hz causes a sharp cliff; MC P_safe tracks it accurately."""
    # Mode 2 sweeps from 3.60 Hz (outside band) down to 3.15 Hz (inside band).
    out_of_band = exact_broadband_frf_single(
        [0.85, 3.65, 4.80, 6.20], [0.05, 0.55, 0.08, 0.05], [0.05, 0.10, 0.08, 0.05]
    )
    in_band = exact_broadband_frf_single(
        [0.85, 3.15, 4.80, 6.20], [0.05, 0.55, 0.08, 0.05], [0.05, 0.10, 0.08, 0.05]
    )
    assert out_of_band["broadband_z_acc"] < 3.5
    assert in_band["broadband_z_acc"] > 6.5

    # Verify ModalSpacePIGP MC distribution consistency on fitted model.
    obs = _generate_multi_bridge_dataset(seed=7)[:36]
    model = ModalSpacePIGP(n_mc_samples=256, max_lbfgs_iter=25)
    model.fit(obs[:30])
    preds = model.predict_batch(obs[30:], limits=DEFAULT_SAFETY_LIMITS)

    for pred in preds:
        assert pred.engineering_release is False
        assert verify_seal(pred, seal_field="payload_sha256")
        assert 0.0 <= pred.p_safe <= 1.0
        assert math.isclose(pred.p_safe + pred.p_unsafe, 1.0, abs_tol=1e-9)
        assert pred.p_safe <= min(pred.channel_p_safe.values()) + 1e-9
        assert pred.broadband_damping_sensitivity is not None
        assert set(pred.broadband_damping_sensitivity.keys()) == {"1.0", "2.0", "3.0"}
        # Higher damping reduces mean broadband peak.
        assert (
            pred.broadband_damping_sensitivity["1.0"]["z_mean"]
            >= pred.broadband_damping_sensitivity["2.0"]["z_mean"]
            >= pred.broadband_damping_sensitivity["3.0"]["z_mean"] - 1e-9
        )


def test_ard_gp_rank1_online_update_matches_batch_factorization() -> None:
    """Rank-1 Cholesky online update must reproduce exact batch GP predictions."""
    rng = np.random.default_rng(42)
    X = rng.normal(0.0, 1.0, size=(16, 4))
    y = np.sin(X[:, 0]) + 0.5 * X[:, 1] - 0.3 * X[:, 2] ** 2
    x_new = rng.normal(0.0, 1.0, size=(1, 4))
    y_new = float(math.sin(x_new[0, 0]) + 0.5 * x_new[0, 1] - 0.3 * x_new[0, 2] ** 2)
    X_q = rng.normal(0.0, 1.0, size=(5, 4))

    gp_online = ARDMatern52GP(refit_every=100, enable_loo_floor=False)
    gp_online.fit(X, y, optimize_hyperparams=True)
    # Capture frozen standardization & hyperparameters before rank-1 update.
    x_mean, x_std = gp_online._x_mean.copy(), gp_online._x_std.copy()
    y_mean, y_std = gp_online._y_mean, gp_online._y_std
    ls, sf, sn = gp_online._lengthscales.copy(), gp_online._signal_std, gp_online._noise_std

    gp_online.update_online(x_new[0], y_new)
    mu_on, sd_on = gp_online.predict(X_q)

    # Exact batch solve with identical frozen standardization & hyperparameters.
    gp_batch = ARDMatern52GP(refit_every=100, enable_loo_floor=False)
    gp_batch._X_raw = np.vstack([X, x_new])
    gp_batch._y_raw = np.append(y, y_new)
    gp_batch._x_mean, gp_batch._x_std = x_mean, x_std
    gp_batch._y_mean, gp_batch._y_std = y_mean, y_std
    gp_batch._X_norm = (gp_batch._X_raw - x_mean[None, :]) / x_std[None, :]
    gp_batch._y_norm = (gp_batch._y_raw - y_mean) / y_std
    gp_batch._lengthscales, gp_batch._signal_std, gp_batch._noise_std = ls, sf, sn
    gp_batch._fit_factorization()
    mu_bat, sd_bat = gp_batch.predict(X_q)

    assert np.allclose(mu_on, mu_bat, atol=1e-7, rtol=1e-6)
    assert np.allclose(sd_on, sd_bat, atol=1e-7, rtol=1e-6)


def test_ard_gp_analytic_lml_gradient_matches_central_finite_differences() -> None:
    """Verify exact Matérn-5/2 ARD LML analytic gradient against central finite differences."""
    from scipy.linalg import cho_factor, cho_solve, solve_triangular

    rng = np.random.default_rng(314)
    n, d = 14, 5
    X = rng.normal(size=(n, d))
    y = np.sin(X[:, 0]) + 0.4 * X[:, 1] - 0.25 * X[:, 2] + rng.normal(0.0, 0.05, size=n)
    diffs = X[:, None, :] - X[None, :, :]
    sq_diffs_flat = np.ascontiguousarray(np.moveaxis(diffs * diffs, 2, 0).reshape(d, n * n))
    eye = np.eye(n, dtype=float)
    sqrt5 = math.sqrt(5.0)
    hp_w = 0.02

    def eval_nlml_grad(theta: np.ndarray) -> tuple[float, np.ndarray]:
        log_ls = theta[:d]
        log_sf = float(theta[d])
        log_sn = float(theta[d + 1])
        inv_ls2 = np.exp(-2.0 * log_ls)
        sf2 = math.exp(2.0 * log_sf)
        sn2 = math.exp(2.0 * log_sn)
        r2 = np.maximum((inv_ls2 @ sq_diffs_flat).reshape(n, n), 0.0)
        r = np.sqrt(r2)
        s = sqrt5 * r
        exp_neg_s = np.exp(-s)
        K = sf2 * (1.0 + s + (5.0 / 3.0) * r2) * exp_neg_s
        L, _ = cho_factor(K + (sn2 + 1e-7) * eye, lower=True, check_finite=False)
        alpha = cho_solve((L, True), y, check_finite=False)
        nlml = (
            0.5 * float(y @ alpha)
            + float(np.sum(np.log(np.diag(L))))
            + 0.5 * n * math.log(2.0 * math.pi)
            + 0.5 * hp_w * float(np.sum((log_ls - 0.5) ** 2))
            + 0.5 * hp_w * (log_sf ** 2)
            + 0.5 * hp_w * ((log_sn + 2.5) ** 2)
        )
        inv_L = solve_triangular(L, eye, lower=True, check_finite=False)
        W = inv_L.T @ inv_L - np.outer(alpha, alpha)
        common = (5.0 / 3.0) * sf2 * (1.0 + s) * exp_neg_s
        grad = np.empty(d + 2, dtype=float)
        grad[:d] = 0.5 * inv_ls2 * (sq_diffs_flat @ (W * common).ravel()) + hp_w * (log_ls - 0.5)
        grad[d] = float(np.sum(W * K)) + hp_w * log_sf
        grad[d + 1] = float(sn2 * np.trace(W)) + hp_w * (log_sn + 2.5)
        return nlml, grad

    theta = np.array([0.2, -0.3, 0.7, 0.1, -0.1, 0.15, -1.8], dtype=float)
    _, analytic = eval_nlml_grad(theta)
    eps = 1e-6
    fd = np.empty_like(analytic)
    for idx in range(theta.size):
        tp = theta.copy()
        tm = theta.copy()
        tp[idx] += eps
        tm[idx] -= eps
        fd[idx] = (eval_nlml_grad(tp)[0] - eval_nlml_grad(tm)[0]) / (2.0 * eps)
    assert np.allclose(analytic, fd, atol=1e-5, rtol=1e-4)


# ---------------------------------------------------------------------------
# 2. Multi-Bridge Resonant-Jump LOBO Benchmark & Zero-Leakage Guards
# ---------------------------------------------------------------------------


def test_lobo_zero_leakage_guard_raises_on_bridge_overlap() -> None:
    """validate_lobo_split must raise ValueError on any bridge or observation overlap."""
    obs = _generate_multi_bridge_dataset(seed=101)
    b1 = [o for o in obs if o.bridge_id == "B1_26m"]
    b2 = [o for o in obs if o.bridge_id == "B2_32m"]

    # Clean disjoint split succeeds.
    tr_b, te_b = validate_lobo_split(b1, b2)
    assert tr_b == ("B1_26m",) and te_b == ("B2_32m",)

    # Any overlapping bridge_id immediately raises ValueError.
    with pytest.raises(ValueError, match="bridge-group leakage"):
        validate_lobo_split(b1 + b2[:1], b2[1:])


def test_lobo_modal_pigp_outperforms_direct_and_pure_gp_on_resonant_jumps() -> None:
    """On multi-bridge resonant crossings, ModalSpacePIGP beats DirectPIGP & PureGP with 0% unsafe FP."""
    obs = _generate_multi_bridge_dataset(seed=20261228)

    # Confirm the synthetic dataset genuinely contains both safe and unsafe resonant designs.
    safe_cnt = sum(1 for o in obs if o.is_mechanically_safe(DEFAULT_SAFETY_LIMITS))
    unsafe_cnt = len(obs) - safe_cnt
    assert safe_cnt >= 15 and unsafe_cnt >= 15

    report = run_lobo_benchmark(
        obs,
        limits=DEFAULT_SAFETY_LIMITS,
        n_mc_samples=128,
        inner_n_mc_samples=48,
        max_lbfgs_iter=20,
        inner_max_lbfgs_iter=10,
        rf_estimators=20,
        max_inner_groups=2,
        calibrate_inner=True,
        benchmark_id="test_resonant_lobo",
    )

    assert isinstance(report, LoboBenchmarkReport)
    assert report.engineering_release is False
    assert report.zero_leakage_verified is True
    assert report.n_bridges == 5
    assert report.n_observations == len(obs)
    assert set(report.model_names) == set(ALL_BENCHMARK_MODEL_NAMES)
    assert verify_seal(report, seal_field="report_sha256")

    # Every fold enforces strict bridge disjointness.
    for fold in report.fold_metrics:
        assert fold.engineering_release is False
        assert fold.held_out_bridge_id not in fold.train_bridge_ids
        assert verify_seal(fold, seal_field="payload_sha256")

    ms = report.model_summaries["ModalSpacePIGP"]
    dp = report.model_summaries["DirectPIGPModel"]
    pg = report.model_summaries["PureGPModel"]
    raw = report.model_summaries["RawSpectralPriorModel"]
    rf = report.model_summaries["RandomForestModel"]
    rp = report.model_summaries["RidgePolyModel"]

    # ModalSpacePIGP must decisively outperform DirectPIGP, PureGP, and RawPrior on resonant broadband Z & Y!
    ms_bb_mae = 0.5 * (ms["channel_mae"]["broadband_z_acc"] + ms["channel_mae"]["broadband_y_acc"])
    dp_bb_mae = 0.5 * (dp["channel_mae"]["broadband_z_acc"] + dp["channel_mae"]["broadband_y_acc"])
    pg_bb_mae = 0.5 * (pg["channel_mae"]["broadband_z_acc"] + pg["channel_mae"]["broadband_y_acc"])
    raw_bb_mae = 0.5 * (raw["channel_mae"]["broadband_z_acc"] + raw["channel_mae"]["broadband_y_acc"])

    assert ms_bb_mae < dp_bb_mae, f"Expected ModalSpacePIGP ({ms_bb_mae:.3f}) < DirectPIGP ({dp_bb_mae:.3f})"
    assert ms_bb_mae < pg_bb_mae, f"Expected ModalSpacePIGP ({ms_bb_mae:.3f}) < PureGP ({pg_bb_mae:.3f})"
    assert ms_bb_mae < raw_bb_mae, f"Expected ModalSpacePIGP ({ms_bb_mae:.3f}) < RawPrior ({raw_bb_mae:.3f})"
    assert ms["pooled_mae"] < dp["pooled_mae"]
    assert ms["pooled_mae"] < pg["pooled_mae"]
    assert ms["pooled_mae"] < rf["pooled_mae"]
    assert ms["pooled_mae"] < rp["pooled_mae"]

    # Strong R^2 on resonant broadband channels + calibrated PICP_95 + 0% unsafe false-pass!
    assert ms["channel_r2"]["broadband_z_acc"] > 0.75
    assert ms["channel_r2"]["broadband_y_acc"] > 0.75
    assert ms["pooled_picp_95"] >= 0.85
    assert ms["unsafe_false_pass_count"] == 0
    assert ms["unsafe_false_pass_rate"] == 0.0


def test_random_forest_is_real_bagged_cart_ensemble() -> None:
    """Confirm RandomForestModel uses genuine CART split trees + bootstrap variance (not k-NN)."""
    obs = _generate_multi_bridge_dataset(seed=55)[:40]
    rf = RandomForestModel(n_estimators=32, max_features_frac=0.65, min_samples_leaf=2, seed=77)
    rf.fit(obs[:32])
    assert len(rf._trees) == 32
    # Every tree on 32 diverse designs must have real internal CART splits (feature >= 0).
    internal_splits = sum(1 for tree in rf._trees if tree.feature >= 0 and tree.value is None)
    assert internal_splits == 32
    preds = rf.predict_batch(obs[32:])
    assert all(pred.std["broadband_z_acc"] > 0.05 for pred in preds)
    assert all(pred.engineering_release is False for pred in preds)


# ---------------------------------------------------------------------------
# 3. TwoStageSafetyScreener, Active Learning & ON vs OFF Ablation
# ---------------------------------------------------------------------------


def test_screener_actions_admission_guards_and_m4_facade_compatibility() -> None:
    """Screener hits SAFE_PASS, SAFE_PRUNE, ABSTAIN_OOD, rejects clash/unconverged, aligns with m4_facade."""
    dataset = _generate_multi_bridge_dataset(seed=20261228, designs_per_bridge=10)
    seed_obs = [o for o in dataset if o.bridge_id in ("B1_26m", "B2_32m")]
    heldout_probe = [o for o in dataset if o.bridge_id == "B5_48m"][:4]

    # Build a diverse candidate stream containing:
    # - clearly safe in-domain designs (should trigger SAFE_PASS),
    # - clearly unsafe high-stress/high-FRF designs (should trigger SAFE_PRUNE),
    # - unfamiliar OOD designs (should trigger ABSTAIN_OOD -> solver -> EvolutionEvent),
    # - clashing and unconverged traps (must be REJECTED and NEVER update GP!),
    # - converged zero-clash mechanically INFEASIBLE design (MUST be admitted!).
    rng = np.random.default_rng(909)
    stream_truth: dict[str, ModalStateObservation] = {}
    stream_candidates: list[dict[str, Any]] = []

    def _add(obs: ModalStateObservation) -> None:
        stream_truth[obs.observation_id] = obs
        stream_candidates.append(
            {
                "observation_id": obs.observation_id,
                "bridge_id": obs.bridge_id,
                "topology_family": obs.topology_family,
                "descriptors": dict(obs.descriptors),
                "stress_limit_mpa": obs.stress_limit_mpa,
                "prescription_id": obs.prescription_id,
            }
        )

    # 1) Cold-to-warm ramp: first 12 unfamiliar bridge designs trigger ABSTAIN_OOD -> active learning.
    for o in [o for o in dataset if o.bridge_id in ("B3_38m", "B4_44m")][:12]:
        _add(o)

    # 2) Explicit OOD clashing trap & unconverged trap (far extrapolated geometry -> MUST abstain & REJECT!).
    clash_descs = {
        "span_to_depth_ratio": 19.5,
        "chord_web_inertia_ratio": 2.45,
        "stay_stiffness_ratio": 0.65,
        "mass_ratio": 2.15,
        "material_stiffness_ratio": 0.42,
        "depth_profile_factor": 1.38,
        "splice_rotational_compliance": 0.44,
        "span_scale": 1.48,
        "cantilever_ratio": 0.39,
        "load_intensity_ratio": 1.15,
    }
    _add(
        _synthetic_true_physics(
            clash_descs,
            observation_id="trap_clash_01",
            bridge_id="B5_44m",
            topology_family="fishbelly_xbrace",
            solver_converged=True,
            zero_clash_verified=False,
        )
    )
    unconv_descs = dict(clash_descs)
    unconv_descs["span_to_depth_ratio"] = 20.5
    _add(
        _synthetic_true_physics(
            unconv_descs,
            observation_id="trap_unconv_01",
            bridge_id="B5_44m",
            topology_family="fishbelly_xbrace",
            solver_converged=False,
            zero_clash_verified=True,
        )
    )

    # 3) Explicit OOD converged zero-clash mechanically INFEASIBLE observation (MUST abstain & BE ADMITTED!).
    neg_ood_descs = dict(clash_descs)
    neg_ood_descs["span_to_depth_ratio"] = 25.0
    neg_ood_descs["load_intensity_ratio"] = 1.60
    neg_ood_obs = _synthetic_true_physics(
        neg_ood_descs,
        observation_id="valid_negative_ood_01",
        bridge_id="B5_44m",
        topology_family="uniform_pratt",
        solver_converged=True,
        zero_clash_verified=True,
        prescription_id="RX_NEG_OOD_01",
    )
    assert not neg_ood_obs.is_mechanically_safe(DEFAULT_SAFETY_LIMITS)
    _add(neg_ood_obs)

    # 4) Clearly safe deep, stayed, haunched designs in learned domain (SAFE_PASS).
    for k in range(10):
        descs = {
            "span_to_depth_ratio": float(13.2 + 0.25 * k),
            "chord_web_inertia_ratio": 0.65,
            "stay_stiffness_ratio": float(1.15 + 0.05 * k),
            "mass_ratio": 1.05,
            "material_stiffness_ratio": 1.0,
            "depth_profile_factor": 1.30,
            "splice_rotational_compliance": 0.04,
            "span_scale": 0.88,
            "cantilever_ratio": 0.22,
            "load_intensity_ratio": 0.85,
        }
        _add(
            _synthetic_true_physics(
                descs,
                observation_id=f"safe_design_{k:02d}",
                bridge_id="B2_32m",
                topology_family="haunched_warren",
                prescription_id=f"RX_SAFE_{k:02d}",
                noise_rng=rng,
            )
        )

    # 5) Provably unsafe slender, high-load, unstayed designs in learned domain (SAFE_PRUNE).
    for k in range(10):
        descs = {
            "span_to_depth_ratio": float(27.5 + 0.2 * k),
            "chord_web_inertia_ratio": 1.55,
            "stay_stiffness_ratio": 0.08,
            "mass_ratio": 0.90,
            "material_stiffness_ratio": 0.78,
            "depth_profile_factor": 0.92,
            "splice_rotational_compliance": 0.28,
            "span_scale": 0.98,
            "cantilever_ratio": 0.34,
            "load_intensity_ratio": 1.48,
        }
        _add(
            _synthetic_true_physics(
                descs,
                observation_id=f"unsafe_design_{k:02d}",
                bridge_id="B4_40m",
                topology_family="uniform_pratt",
                prescription_id=f"RX_UNSAFE_{k:02d}",
                noise_rng=rng,
            )
        )

    def solver_cb(cand: Mapping[str, Any]) -> ModalStateObservation:
        return stream_truth[str(cand["observation_id"])]

    report = run_screening_ablation(
        stream_candidates,
        solver_cb,
        initial_observations=seed_obs[:4],
        heldout_probe=heldout_probe,
        limits=DEFAULT_SAFETY_LIMITS,
        screener_kwargs={
            "sigma_ood_threshold": 0.24,
            "support_distance_threshold": 1.75,
            "min_bank_for_decision": 8,
            "min_bank_for_evolved": 11,
        },
        surrogate_kwargs={"n_mc_samples": 128, "max_lbfgs_iter": 20},
        solver_cost_s_per_call=12.0,
        ablation_id="test_on_vs_off_ablation",
    )

    assert isinstance(report, ScreeningAblationReport)
    assert report.engineering_release is False
    assert verify_seal(report, seal_field="report_sha256")

    # All three screening outcomes exercised!
    assert report.safe_pass_count >= 4
    assert report.safe_prune_count >= 4
    assert report.abstain_ood_count >= 4

    # Real solver savings & wall-time speedup!
    assert report.solver_calls_saved == report.safe_pass_count + report.safe_prune_count
    assert report.solver_calls_saved_fraction >= 0.30
    assert report.wall_time_ratio < 0.75

    # Strict safety & false-reject targets!
    assert report.unsafe_false_pass_count == 0
    assert report.unsafe_false_pass_rate == 0.0
    assert report.good_topology_false_reject_rate < 0.02

    # Clashing & unconverged traps were rejected (never entered EvolutionEvents!).
    assert report.rejected_observations >= 2
    ev_obs_shas = {ev.verified_physics_sha256 for ev in report.evolution_events}
    assert stream_truth["trap_clash_01"].physics_sha256 not in ev_obs_shas
    assert stream_truth["trap_unconv_01"].physics_sha256 not in ev_obs_shas

    # Valid negative (infeasible, converged, zero-clash) OOD observation WAS admitted!
    assert neg_ood_obs.physics_sha256 in ev_obs_shas

    # Sigma drops on assimilated points & abstention rate converges downward.
    assert len(report.evolution_events) >= 3
    sigma_drops = sum(1 for ev in report.evolution_events if ev.after_sigma < ev.before_sigma)
    assert sigma_drops >= int(0.8 * len(report.evolution_events))
    assert report.abstention_rate_curve[-1] < report.abstention_rate_curve[0]

    # Verify 100% compatibility with m4_facade EvolutionPanelState ingestion!
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import EvolutionEventItem
    from IntelligentDesignEngine.deep_span.m4_facade.unified_facade import UnifiedChiefFacade

    facade_dicts = [ev.to_m4_facade_dict() for ev in report.evolution_events]
    for ev, fdict in zip(report.evolution_events, facade_dicts):
        assert ev.engineering_release is False
        assert verify_seal(ev, seal_field="payload_sha256")
        assert fdict["engineering_release"] is False
        assert fdict["status"] in ("CALIBRATING", "EVOLVED_IN_DOMAIN", "ABSTAIN_OOD")
        # Direct DTO instantiation check:
        item = EvolutionEventItem(
            event_id=fdict["event_id"],
            bridge_id=fdict["bridge_id"],
            topology_family=fdict["topology_family"],
            trigger_reason=tuple(fdict["trigger_reason"]),
            sigma_before=fdict["sigma_before"],
            sigma_after=fdict["sigma_after"],
            mae_before=fdict["mae_before"],
            mae_after=fdict["mae_after"],
            p_safe_before=fdict["p_safe_before"],
            p_safe_after=fdict["p_safe_after"],
            status=fdict["status"],
            new_causal_memory_id=fdict["new_causal_memory_id"],
            zero_clash_verified=fdict["zero_clash_verified"],
            verified_physics_sha256=fdict["verified_physics_sha256"],
            error_scope=fdict["error_scope"],
            engineering_release=False,
        )
        assert item.engineering_release is False

    panel = UnifiedChiefFacade().build_evolution_panel(facade_dicts, strict=True)
    assert panel.accepted_count == len(facade_dicts)
    assert panel.rejected_count == 0
    assert panel.engineering_release is False
    assert panel.overall_status in ("CALIBRATING", "EVOLVED_IN_DOMAIN", "ABSTAIN_OOD")


def test_screener_cold_start_honest_badge_progression() -> None:
    """Cold-start screener begins with ABSTAIN_OOD/CALIBRATING before earning EVOLVED_IN_DOMAIN."""
    obs = _generate_multi_bridge_dataset(seed=19)[:16]
    screener = TwoStageSafetyScreener(
        surrogate=ModalSpacePIGP(n_mc_samples=128, max_lbfgs_iter=20),
        min_bank_for_decision=4,
        min_bank_for_evolved=8,
        sigma_ood_threshold=0.28,
        evolved_abstention_cap=0.80,
    )
    truth_map = {o.observation_id: o for o in obs}

    first_decision = screener.screen_and_step(obs[0], solver_callback=lambda c: truth_map[c.observation_id])
    assert first_decision.action == "ABSTAIN_OOD"
    assert first_decision.solver_invoked is True
    assert first_decision.observation_admitted is True
    assert screener.evolution_events[0].status in ("ABSTAIN_OOD", "CALIBRATING")

    # Reject a clashing observation directly: bank size must stay unchanged!
    bank_before = screener.surrogate.bank_size
    clash_obs = _synthetic_true_physics(
        obs[1].descriptors,
        observation_id="direct_clash_reject",
        bridge_id=obs[1].bridge_id,
        topology_family=obs[1].topology_family,
        zero_clash_verified=False,
    )
    rej_dec = screener.screen_and_step(clash_obs, solver_callback=lambda _: clash_obs)
    assert rej_dec.action == "ABSTAIN_OOD"
    assert rej_dec.observation_admitted is False
    assert rej_dec.rejection_reason == "clash_detected"
    assert screener.surrogate.bank_size == bank_before


# ---------------------------------------------------------------------------
# 4. Decoupled L4-A Adapter, Governance & Isolation Audits
# ---------------------------------------------------------------------------


def test_decoupled_l4_physics_record_adapter_and_json_loader(tmp_path: Path) -> None:
    """observations_from_l4_physics_records adapts raw L4-A/M1-M3 dicts without importing l4_physics."""
    raw_records = [
        {
            "candidate_id": "L4A_001",
            "bridge_id": "B_REAL_40M",
            "recipe_name": "haunched_warren",
            "spec": {
                "span_mm": 40000.0,
                "depth_mm": 2100.0,
                "root_depth_delta_mm": 350.0,
                "portal_stays": "spatial_xz",
                "framing_mode": "haunched_root",
                "material_regime": "steel",
                "rated_kn": 15.0,
            },
            "row": {
                "stress_mpa": 168.5,
                "live_arm_ratio": 0.54,
                "lambda_cr": 3.45,
                "solver_converged": True,
                "metrics": {
                    "hz": [0.95, 1.72, 2.65, 3.60, 4.90, 6.20],
                    "modal_effective_mass_z": [0.42, 0.26, 0.14, 0.08, 0.05, 0.02],
                    "modal_effective_mass_y": [0.35, 0.21, 0.18, 0.10, 0.06, 0.03],
                    "participation_z": [0.65, -0.51, 0.37, 0.28, -0.22, 0.14],
                    "participation_y": [0.59, 0.46, -0.42, 0.32, 0.24, -0.17],
                },
            },
            "clash_guard": {"zero_clash": True},
            "stability": {"passed": True},
            "damping": {
                "1.0": {"z_peak": 7.1, "y_peak": 5.4},
                "2.0": {"z_peak": 4.2, "y_peak": 3.1},
                "3.0": {"z_peak": 2.9, "y_peak": 2.2},
            },
            "prescription_id": "RX_L4A_001",
            "engineering_release": False,
        },
        {
            "candidate_id": "L4A_002_CLASH",
            "bridge_id": "B_REAL_40M",
            "recipe_name": "uniform_pratt",
            "descriptors": {
                "span_to_depth_ratio": 21.0,
                "chord_web_inertia_ratio": 0.9,
                "stay_stiffness_ratio": 0.2,
                "mass_ratio": 1.0,
                "material_stiffness_ratio": 1.0,
                "depth_profile_factor": 1.0,
                "splice_rotational_compliance": 0.10,
            },
            "hz": [0.82, 1.50, 2.25, 3.10, 4.20, 5.50],
            "modal_effective_mass_z": [0.48, 0.22, 0.13, 0.08, 0.04, 0.02],
            "modal_effective_mass_y": [0.39, 0.24, 0.16, 0.09, 0.05, 0.02],
            "participation_z": [0.69, 0.47, -0.36, 0.28, 0.20, -0.14],
            "participation_y": [0.62, -0.49, 0.40, 0.30, -0.22, 0.14],
            "stress_mpa": 210.0,
            "live_deflection_ratio": 0.72,
            "lambda_cr": 2.40,
            "broadband_z_acc": 5.35,
            "broadband_y_acc": 3.85,
            "clash_guard": {"zero_clash": False},
            "engineering_release": False,
        },
    ]

    all_obs = observations_from_l4_physics_records(raw_records, admissible_only=False)
    assert len(all_obs) == 2
    assert all_obs[0].is_admissible_for_training() is True
    assert all_obs[0].broadband_z_acc == 4.2
    assert all_obs[0].broadband_y_by_damping["1.0"] == 5.4
    assert all_obs[0].participation_z == (0.65, -0.51, 0.37, 0.28, -0.22, 0.14)
    assert all_obs[0].prescription_id == "RX_L4A_001"
    assert all_obs[1].is_admissible_for_training() is False
    assert all_obs[1].broadband_z_acc == 5.35
    assert all_obs[1].broadband_y_acc == 3.85

    admissible_only = observations_from_l4_physics_records(raw_records, admissible_only=True)
    assert len(admissible_only) == 1
    assert admissible_only[0].observation_id == "L4A_001"

    # JSON disk loader test.
    json_path = tmp_path / "l4a_doe_mock.json"
    json_path.write_text(json.dumps({"records": raw_records}), encoding="utf-8")
    loaded = load_observations_from_l4_physics_json(json_path, admissible_only=True)
    assert len(loaded) == 1 and loaded[0].physics_sha256 == all_obs[0].physics_sha256

    # Rejects engineering_release=True strictly!
    bad = dict(raw_records[0], engineering_release=True)
    with pytest.raises(ValueError, match="engineering_release"):
        observations_from_l4_physics_records([bad])


def _sample_real_l4_physics_nested_record() -> dict[str, Any]:
    """Exact nested dict structure emitted by l4_physics (extract_modal_state + gate)."""
    hz = [0.91, 1.63, 2.41, 3.38, 4.77, 6.14]
    return {
        "candidate_id": "L4A_NESTED_001",
        "bridge_id": "B_REAL_NESTED_44M",
        "topology_family": "haunched_warren",
        "descriptors": {
            "span_to_depth_ratio": 18.5,
            "chord_web_inertia_ratio": 0.95,
            "stay_stiffness_ratio": 1.10,
            "mass_ratio": 1.08,
            "material_stiffness_ratio": 1.0,
            "depth_profile_factor": 1.24,
            "splice_rotational_compliance": 0.06,
            "span_scale": 1.10,
            "cantilever_ratio": 0.27,
            "load_intensity_ratio": 1.12,
        },
        "hz": hz,
        "omega_rad_s": [2.0 * math.pi * f for f in hz],
        "effective_masses": {
            "Z": [0.41, 0.27, 0.14, 0.09, 0.05, 0.02],
            "Y": [0.33, 0.19, 0.22, 0.11, 0.06, 0.03],
        },
        "participation_factors": {
            "Z": [0.64, -0.52, 0.37, 0.30, -0.22, 0.14],
            "Y": [0.57, 0.44, -0.47, 0.33, 0.24, -0.17],
        },
        "static_stress_mpa": 193.75,
        "static_deflection": {"live_arm": 0.48, "live_bay": 0.79},
        "lambda_cr": 2.63,
        "damping": {
            "1.0": {
                "Z": {"acc": 8.42, "drive": 1.63, "side": "left", "mode": 2, "hz": 1.63, "damping_pct": 1.0},
                "Y": {"acc": 5.88, "drive": 2.41, "side": "right", "mode": 3, "hz": 2.41, "damping_pct": 1.0},
            },
            "2.0": {
                "Z": {"acc": 4.91, "drive": 1.63, "side": "left", "mode": 2, "hz": 1.63, "damping_pct": 2.0},
                "Y": {"acc": 3.44, "drive": 2.41, "side": "right", "mode": 3, "hz": 2.41, "damping_pct": 2.0},
            },
            "3.0": {
                "Z": {"acc": 3.18, "drive": 1.63, "side": "left", "mode": 2, "hz": 1.63, "damping_pct": 3.0},
                "Y": {"acc": 2.27, "drive": 2.41, "side": "right", "mode": 3, "hz": 2.41, "damping_pct": 3.0},
            },
        },
        "strict_broadband": {
            "schema": "C2-T3-R1",
            "band_hz": [1.35, 3.30],
            "damping_pct": 2.0,
            "limit": 6.0,
            "Z": 4.91,
            "Y": 3.44,
            "passed": True,
            "engineering_release": False,
        },
        "clash_guard": {"zero_clash": True},
        "stability": {"passed": True},
        "engineering_release": False,
    }


def test_real_l4_physics_nested_record_ingestion_preserves_exact_values() -> None:
    """Real nested l4_physics dicts are ingested verbatim without synthetic prior substitution."""
    rec = _sample_real_l4_physics_nested_record()
    obs_list = observations_from_l4_physics_records([rec])
    assert len(obs_list) == 1
    obs = obs_list[0]

    # Exact values from nested l4_physics structures must be preserved bit-for-bit.
    assert obs.hz == (0.91, 1.63, 2.41, 3.38, 4.77, 6.14)
    assert obs.modal_effective_mass_z == (0.41, 0.27, 0.14, 0.09, 0.05, 0.02)
    assert obs.modal_effective_mass_y == (0.33, 0.19, 0.22, 0.11, 0.06, 0.03)
    assert obs.participation_z == (0.64, -0.52, 0.37, 0.30, -0.22, 0.14)
    assert obs.participation_y == (0.57, 0.44, -0.47, 0.33, 0.24, -0.17)
    assert obs.stress_mpa == 193.75
    assert obs.live_deflection_ratio == 0.79  # max(live_arm=0.48, live_bay=0.79)
    assert obs.lambda_cr == 2.63
    assert obs.broadband_z_acc == 4.91
    assert obs.broadband_y_acc == 3.44
    assert obs.broadband_z_by_damping == {"1.0": 8.42, "2.0": 4.91, "3.0": 3.18}
    assert obs.broadband_y_by_damping == {"1.0": 5.88, "2.0": 3.44, "3.0": 2.27}
    assert obs.engineering_release is False

    # Prove none of the ingested targets were silently replaced by Euler-Timoshenko prior.
    prior_state = _SYNTH_PRIOR.predict_single(obs.descriptors)
    assert not math.isclose(obs.stress_mpa, float(prior_state.stress_mpa[0]), rel_tol=1e-3)
    assert not math.isclose(obs.live_deflection_ratio, float(prior_state.live_deflection_ratio[0]), rel_tol=1e-3)
    assert not math.isclose(obs.lambda_cr, float(prior_state.lambda_cr[0]), rel_tol=1e-3)
    assert not np.allclose(obs.participation_z, prior_state.participation_z[0], atol=1e-2)
    assert not np.allclose(obs.modal_effective_mass_z, prior_state.modal_effective_mass_z[0], atol=1e-2)

    # Also verify strict_broadband-only record (without damping dict) & live_arm > live_bay branch.
    rec_sb_only = _sample_real_l4_physics_nested_record()
    rec_sb_only.pop("damping")
    rec_sb_only["static_deflection"] = {"live_arm": 0.83, "live_bay": 0.41}
    rec_sb_only["strict_broadband"] = {"Z": 5.12, "Y": 2.84, "passed": True, "engineering_release": False}
    obs_sb = observations_from_l4_physics_records([rec_sb_only])[0]
    assert obs_sb.live_deflection_ratio == 0.83
    assert obs_sb.broadband_z_acc == 5.12
    assert obs_sb.broadband_y_acc == 2.84
    assert obs_sb.broadband_z_by_damping == {"2.0": 5.12}
    assert obs_sb.broadband_y_by_damping == {"2.0": 2.84}

    # Verify exact zero broadband acceleration is preserved (not treated as falsy missing!).
    rec_zero_bb = _sample_real_l4_physics_nested_record()
    rec_zero_bb.pop("strict_broadband")
    rec_zero_bb["damping"] = {"2.0": {"Z": {"acc": 0.0}, "Y": {"acc": 0.0}}}
    obs_zero = observations_from_l4_physics_records([rec_zero_bb])[0]
    assert obs_zero.broadband_z_acc == 0.0
    assert obs_zero.broadband_y_acc == 0.0


def test_l4_physics_adapter_strict_raises_on_missing_or_nonfinite_responses() -> None:
    """Default strict=True raises KeyError/ValueError on any missing or non-finite real physics field."""
    # Dropping any required real physics response must raise immediately (zero silent fallback).
    missing_cases = [
        ("missing_hz", lambda r: (r.pop("hz"), r.pop("omega_rad_s"))),
        ("missing_effective_masses", lambda r: r.pop("effective_masses")),
        ("missing_effective_mass_z", lambda r: r["effective_masses"].pop("Z")),
        ("missing_participation_factors", lambda r: r.pop("participation_factors")),
        ("missing_participation_y", lambda r: r["participation_factors"].pop("Y")),
        ("missing_stress", lambda r: r.pop("static_stress_mpa")),
        ("missing_deflection", lambda r: r.pop("static_deflection")),
        ("missing_lambda_cr", lambda r: r.pop("lambda_cr")),
        ("missing_all_broadband", lambda r: (r.pop("damping"), r.pop("strict_broadband"))),
        (
            "missing_nominal_2pct_damping",
            lambda r: (r["damping"].pop("2.0"), r.pop("strict_broadband")),
        ),
    ]
    for label, mutate in missing_cases:
        rec = _sample_real_l4_physics_nested_record()
        mutate(rec)
        with pytest.raises((KeyError, ValueError), match=r"record\[0\]"):
            observations_from_l4_physics_records([rec])

    # Non-finite values must always raise ValueError (never silently fall back).
    nonfinite_cases = [
        lambda r: r.__setitem__("static_stress_mpa", float("nan")),
        lambda r: r["static_deflection"].__setitem__("live_bay", float("inf")),
        lambda r: r.__setitem__("lambda_cr", float("nan")),
        lambda r: r["hz"].__setitem__(2, float("inf")),
        lambda r: r["damping"]["2.0"]["Z"].__setitem__("acc", float("nan")),
        lambda r: r["strict_broadband"].__setitem__("Y", float("inf")),
    ]
    for mutate in nonfinite_cases:
        rec = _sample_real_l4_physics_nested_record()
        mutate(rec)
        with pytest.raises(ValueError):
            observations_from_l4_physics_records([rec])

    # Contradictory strict=True + allow_prior_fallback=True is explicitly forbidden.
    with pytest.raises(ValueError, match="incompatible with strict=True"):
        observations_from_l4_physics_records(
            [_sample_real_l4_physics_nested_record()],
            strict=True,
            allow_prior_fallback=True,
        )

    # Explicit opt-in synthetic fallback still works ONLY when strict=False AND allow_prior_fallback=True.
    minimal = {
        "candidate_id": "SYNTH_OPTIN",
        "bridge_id": "B_SYNTH",
        "descriptors": _sample_real_l4_physics_nested_record()["descriptors"],
        "engineering_release": False,
    }
    optin_obs = observations_from_l4_physics_records(
        [minimal], strict=False, allow_prior_fallback=True
    )
    assert len(optin_obs) == 1
    assert optin_obs[0].engineering_release is False


def test_l4_physics_adapter_rejects_malformed_collapsed_modal_vectors() -> None:
    """Malformed modal vector length mismatch (e.g. length-2 collapsed vectors) raises ValueError."""
    # Length-2 collapsed participation_factors vs 6-mode hz.
    rec_collapsed_part = _sample_real_l4_physics_nested_record()
    rec_collapsed_part["participation_factors"] = {"Z": [0.71, 0.70], "Y": [0.65, 0.76]}
    with pytest.raises(ValueError, match="does not match hz length"):
        observations_from_l4_physics_records([rec_collapsed_part])

    # Length-2 collapsed effective_masses vs 6-mode hz.
    rec_collapsed_eff = _sample_real_l4_physics_nested_record()
    rec_collapsed_eff["effective_masses"] = {"Z": [0.12, 0.11], "Y": [0.09, 0.13]}
    with pytest.raises(ValueError, match="does not match hz length"):
        observations_from_l4_physics_records([rec_collapsed_eff])

    # Too-long or mismatched flat participation_z vector vs 6-mode hz.
    rec_flat_mismatch = _sample_real_l4_physics_nested_record()
    rec_flat_mismatch.pop("participation_factors")
    rec_flat_mismatch["participation_z"] = [0.64, -0.52, 0.37, 0.30]
    rec_flat_mismatch["participation_y"] = [0.57, 0.44, -0.47, 0.33, 0.24, -0.17]
    with pytest.raises(ValueError, match="does not match hz length"):
        observations_from_l4_physics_records([rec_flat_mismatch])

    # Malformed collapsed vectors MUST still raise ValueError even under opt-in fallback!
    with pytest.raises(ValueError, match="does not match hz length"):
        observations_from_l4_physics_records(
            [rec_collapsed_part], strict=False, allow_prior_fallback=True
        )

    # Short hz vector (< n_modes) raises ValueError under default strict=True.
    rec_short_hz = _sample_real_l4_physics_nested_record()
    rec_short_hz["hz"] = [0.91, 1.63]
    rec_short_hz.pop("omega_rad_s")
    with pytest.raises(ValueError, match="expected at least n_modes"):
        observations_from_l4_physics_records([rec_short_hz])


def test_default_safety_limits_min_lambda_cr_aligned_to_t1_r2() -> None:
    """DEFAULT_SAFETY_LIMITS.min_lambda_cr must equal 2.2 to match T1-R2 buckling_lambda_min."""
    assert DEFAULT_SAFETY_LIMITS.min_lambda_cr == 2.2
    assert SafetyLimits().min_lambda_cr == 2.2
    assert DEFAULT_SAFETY_LIMITS.as_channel_dict()["lambda_cr"] == 2.2

    rec_below = _sample_real_l4_physics_nested_record()
    rec_below["lambda_cr"] = 2.15
    obs_below = observations_from_l4_physics_records([rec_below])[0]
    assert obs_below.is_mechanically_safe(DEFAULT_SAFETY_LIMITS) is False

    rec_above = _sample_real_l4_physics_nested_record()
    rec_above["lambda_cr"] = 2.25
    obs_above = observations_from_l4_physics_records([rec_above])[0]
    assert obs_above.is_mechanically_safe(DEFAULT_SAFETY_LIMITS) is True


def test_permanent_engineering_release_false_and_zero_forbidden_imports() -> None:
    """Enforce engineering_release=False everywhere and zero forbidden heavy/physics imports."""
    assert ENGINEERING_RELEASE is False

    with pytest.raises(ValueError, match="engineering_release"):
        SafetyLimits(engineering_release=True)

    obs = _generate_multi_bridge_dataset(seed=1)[0]
    with pytest.raises(ValueError, match="engineering_release"):
        ModalStateObservation(
            observation_id="bad_rel",
            bridge_id=obs.bridge_id,
            topology_family=obs.topology_family,
            descriptors=obs.descriptors,
            hz=obs.hz,
            omega_rad_s=obs.omega_rad_s,
            modal_effective_mass_z=obs.modal_effective_mass_z,
            modal_effective_mass_y=obs.modal_effective_mass_y,
            participation_z=obs.participation_z,
            participation_y=obs.participation_y,
            stress_mpa=obs.stress_mpa,
            live_deflection_ratio=obs.live_deflection_ratio,
            lambda_cr=obs.lambda_cr,
            broadband_z_acc=obs.broadband_z_acc,
            broadband_y_acc=obs.broadband_y_acc,
            broadband_z_by_damping=obs.broadband_z_by_damping,
            broadband_y_by_damping=obs.broadband_y_by_damping,
            engineering_release=True,
        )

    # AST import isolation check across all modules in l4_surrogate/.
    pkg_dir = Path(__file__).resolve().parents[1] / "deep_span" / "l4_surrogate"
    forbidden_tokens = (
        "l4_physics",
        "m1_physics",
        "m2_core",
        "m3_blind",
        "win32com",
        "ansys",
        "occt",
        "OCP",
        "cadquery",
        "solidworks",
    )
    py_files = sorted(pkg_dir.glob("*.py"))
    assert len(py_files) >= 6

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = set(alias.name.split("."))
                    for bad in forbidden_tokens:
                        assert bad not in parts and bad not in alias.name, (
                            f"Forbidden import {alias.name!r} in {py_file.name}"
                        )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                mod_parts = set(mod.split("."))
                for bad in forbidden_tokens:
                    assert bad not in mod_parts and bad not in mod, (
                        f"Forbidden from-import {mod!r} in {py_file.name}"
                    )
                # Catch module imports like `from .. import l4_physics` without
                # flagging local adapter function names inside `.lobo_benchmark`.
                for alias in node.names:
                    assert alias.name not in forbidden_tokens, (
                        f"Forbidden imported symbol {alias.name!r} in {py_file.name}"
                    )


# Wave 1B tests. These use no CAD, native solver, live API or writable cache.


def test_two_landings_are_summed_separately_and_retain_physical_amplitude() -> None:
    """Two nearby modes can peak on different sides of the same platform."""
    hz = np.array([2.00001, 2.00322, 3.81])
    z = np.array([[0.6, 0., -0.12], [0., -0.6, 0.095]])
    y = np.array([[0.1, -0.25, 0.], [-0.18, 0.21, -0.02]])
    exact = exact_harmonic_transfer_peaks(hz, z, y)
    w = 2*np.pi*np.unique(np.r_[np.linspace(1.35, 3.30, 7801), hz[:2]])[:, None]
    omega = 2*np.pi*hz
    for damping in DAMPING_RATIOS:
        response = -w**2/(omega**2-w**2+2j*damping*w*omega)
        for index, landings in enumerate((z, y)):
            reference = max(np.abs(response @ (p*p)).max() for p in landings)
            assert exact[damping][index][0] == pytest.approx(reference, rel=1e-12)
    doubled = exact_harmonic_transfer_peaks(hz, -2*z, y)
    assert doubled[0.02][0][0] == pytest.approx(4*exact[0.02][0][0])
    envelope = exact_harmonic_transfer_peaks(hz, abs(z).max(0), abs(y).max(0))
    assert envelope[0.02][0][0] > 1.5*exact[0.02][0][0]
    with pytest.raises(ValueError, match="landing"):
        exact_harmonic_transfer_peaks(hz, z[None], y[:1])


def test_prediction_boundary_only_exposes_prescribed_descriptors() -> None:
    from IntelligentDesignEngine.deep_span.l4_surrogate.lobo_benchmark import predict_designs

    train = _generate_multi_bridge_dataset(designs_per_bridge=2)
    hidden = train[0]

    class InspectInputs:
        def predict_batch(self, queries, *, limits):
            assert queries == [hidden.descriptors]
            assert all(isinstance(q, dict) and set(q) <= set(DESCRIPTOR_NAMES) for q in queries)
            assert limits.max_stress_mpa == hidden.stress_limit_mpa
            return RawSpectralPriorModel().fit(train[2:]).predict_batch(queries, limits=limits)

    pred, = predict_designs(InspectInputs(), [hidden], DEFAULT_SAFETY_LIMITS)
    assert pred.observation_id == hidden.observation_id
    assert pred.bridge_id == hidden.bridge_id and verify_seal(pred)


def test_wave1b_offline_real_evidence_and_strict_panel() -> None:
    """Every real row, model fold, solver receipt and exported event is checked."""
    from IntelligentDesignEngine.deep_span.l4_surrogate.audit import verify_offline
    from IntelligentDesignEngine.deep_span.l4_surrogate.study_data import DOCS, DOE_NAME, N_WALKING

    replay = verify_offline()
    assert 140 <= replay["designs"] <= 168
    assert (replay["groups"], replay["models"], replay["outer_folds"]) == (14, 6, 84)
    assert replay["transfer_checks"] == 6*replay["designs"]
    assert replay["off_calls"] == replay["designs"]-28
    assert 0 < replay["events"] == replay["on_calls"] <= replay["off_calls"]
    assert replay["rejected"] == 0 and replay["engineering_release"] is False
    loaded = load_observations_from_l4_physics_json(DOCS / DOE_NAME, strict=True, allow_prior_fallback=False)
    assert len(loaded) == replay["designs"]
    assert all(len(o.hz) == N_WALKING and o.is_admissible_for_training() for o in loaded)


def test_wave1b_resealed_record_cannot_mask_foreign_physics_or_clash() -> None:
    from IntelligentDesignEngine.deep_span.l4_surrogate.schema import seal_payload
    from IntelligentDesignEngine.deep_span.l4_surrogate.study_data import (
        DOCS, DOE_NAME, ingest, verify_record,
    )

    rec = json.loads((DOCS / DOE_NAME).read_bytes())["records"][0]
    obs, = ingest([rec])
    for change, message in (
        (dict(physics_sha256="f"*64), "physical design hash"),
        (dict(clash_guard=dict(rec["clash_guard"], internal_mm3=1e-12)), "clashing design"),
        (dict(recipe=dict(rec["recipe"], depth=1)), "prescription"),
    ):
        bad = dict(rec, **change)
        bad["payload_sha256"] = seal_payload(bad)
        with pytest.raises(ValueError, match=message):
            verify_record(bad, obs)
    state = rec["modal_state"]
    sides = dict(state["side_participation_factors"])
    sides["Y"] = [list(s) for s in sides["Y"]]
    sides["Y"][0][0] += 10.
    with pytest.raises(ValueError):
        ingest([dict(rec, modal_state=dict(state, side_participation_factors=sides))])


def test_wave1b_inner_split_and_update_guards_reject_tampering() -> None:
    from IntelligentDesignEngine.deep_span.l4_surrogate.audit import _calibration, _guard, _receipt
    from IntelligentDesignEngine.deep_span.l4_surrogate.protocol import FILES
    from IntelligentDesignEngine.deep_span.l4_surrogate.study_data import DOCS, ingest

    book = json.loads((DOCS / FILES["doe"]).read_bytes())["records"]
    ev = json.loads((DOCS / FILES["evidence"]).read_bytes())
    trace = ev["lobo"]["traces"][0]
    fold = ev["lobo"]["report"]["fold_metrics"][0]
    held = fold["held_out_bridge_id"]
    rows = [r for r in book if r["bridge_id"] != held]
    training = ingest(rows)
    trace["inner"][0]["fit_bridges"].append(held)
    with pytest.raises(ValueError, match="inner group leakage"):
        _calibration(trace, fold, training)
    trial = ev["streams"][0]
    step = trial["steps"][0]
    rec = next(r for r in book if r["observation_id"] == step["observation_id"])
    obs, = ingest([rec])
    with pytest.raises(ValueError, match="duplicate solver receipt"):
        _receipt(step["off"], rec, obs, step["off_wall_s"], {step["off"]["record_sha256"]})
    with pytest.raises(ValueError, match="engineering_release"):
        _guard([{"event": {"engineering_release": True}}])


def test_wave1b_load_provenance_and_scope_of_automatic_passes() -> None:
    from IntelligentDesignEngine.deep_span.l4_surrogate.protocol import FILES
    from IntelligentDesignEngine.deep_span.l4_surrogate.report import _pass_rows
    from IntelligentDesignEngine.deep_span.l4_surrogate.study_data import DOCS, verify_load_books

    book = json.loads((DOCS / FILES["doe"]).read_bytes())
    by_id = {r["observation_id"]: r for r in book["records"]}
    for key, span, rails, obstacles in (("C01_ASYM_DUCT_26M", 26000, 3, 1),
                                        ("C02_DEEP_TWIN_OBS_38M", 38000, 4, 2)):
        specs = [r["spec"] for r in by_id.values() if r["bridge_id"] == key]
        assert len(specs) >= 10
        assert all(s["bridge"]["span"] == span and len(s["rails"]["positions"]) == rails
                   and len(s["bridge"]["obstacles"]) == obstacles for s in specs)
    # Substitute a well-formed load book from a different graph in memory.
    a, b = list(by_id)[:2]
    book["load_books_xz_b64"][a] = book["load_books_xz_b64"][b]
    with pytest.raises(ValueError, match="load book SHA-256"):
        verify_load_books(book)
    evidence = json.loads((DOCS / FILES["evidence"]).read_bytes())
    steps = [s for trial in evidence["streams"] for s in trial["steps"]]
    passed = list(_pass_rows(steps))
    summary = evidence["ablation"]["pooled"]
    assert len(passed) == summary["safe_pass"]
    assert sum(r[3] == "Fail" for r in passed) == summary["unsafe_false_pass_count"]
    assert sum(r[4] == "Fail" for r in passed) == summary["full_t3"]["unsafe_false_pass_count"]
    for row in passed:
        assert row[5] == (", ".join(by_id[row[0]]["t3_failures"]) or "—")

