"""Modal-Space Physics-Informed Gaussian Process (``ModalSpacePIGP``).

Fits per-channel standardized ARD Matérn-5/2 residual Gaussian Processes over
smooth physical modal & static state variables (``hz_k``, platform Y/Z
participation factors, ``log(stress_mpa)``, ``log(live_deflection_ratio)``,
``log(lambda_cr)``) relative to the dimensionless Euler-Timoshenko spectral
physics prior, then propagates predictive modal distributions through the
EXACT damped harmonic transfer function over ``[1.35, 3.30] Hz`` (at ``2.0%``
nominal damping plus ``1.0%`` and ``3.0%`` sensitivity) via deterministic
Monte Carlo uncertainty propagation.

Pure NumPy/SciPy implementation with Cholesky + jitter stability, exact
analytic LML gradients for L-BFGS-B fitting, and fast rank-1 Cholesky online
posterior updates (``update_online``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy.linalg import cho_factor, cho_solve, solve_triangular
from scipy.optimize import minimize

from .modal_tracking import ModalBranchTracker
from .schema import (
    BROADBAND_BAND_HZ,
    DAMPING_RATIOS,
    DEFAULT_SAFETY_LIMITS,
    ENGINEERING_RELEASE,
    NOMINAL_DAMPING_RATIO,
    RESPONSE_CHANNELS,
    SUPPORT_CHANNELS,
    ModalStateObservation,
    SafetyLimits,
    SurrogatePrediction,
    canonical_sha256,
    channel_passes,
    gate_sigma,
    require,
)
from .spectral_prior import (
    DEFAULT_N_MODES,
    DESCRIPTOR_NAMES,
    EulerTimoshenkoSpectralPrior,
    PriorScale,
    descriptors_to_matrix,
    exact_harmonic_transfer_peaks,
)

_SQRT5 = math.sqrt(5.0)
_JITTER_LADDER = (1e-8, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2)
_RESPONSE_FLOOR = {
    "stress_mpa": 1.0,
    "live_deflection_ratio": 0.008,
    "broadband_z_acc": 0.05,
    "broadband_y_acc": 0.05,
    "lambda_cr": 0.05,
    "min_rail_kn": 0.01,
    "min_seat_kn": 0.01,
    "min_overturning_margin": 0.001,
}


def _cholesky_with_jitter(K: np.ndarray) -> tuple[np.ndarray, float]:
    """Compute lower Cholesky factor ``L`` with an adaptive diagonal jitter ladder."""
    n = K.shape[0]
    eye = np.eye(n, dtype=float)
    K_sym = 0.5 * (K + K.T)
    for jitter in _JITTER_LADDER:
        try:
            L, _ = cho_factor(K_sym + jitter * eye, lower=True, check_finite=False)
            return L, jitter
        except np.linalg.LinAlgError:
            continue
    # Last-resort eigenvalue floor to guarantee SPD.
    eigvals, eigvecs = np.linalg.eigh(K_sym)
    floor = max(1e-2, float(np.max(eigvals)) * 1e-4)
    K_spd = (eigvecs * np.maximum(eigvals, floor)) @ eigvecs.T
    L, _ = cho_factor(0.5 * (K_spd + K_spd.T), lower=True, check_finite=False)
    return L, floor


def _matern52_ard_kernel(
    X1: np.ndarray,
    X2: np.ndarray,
    lengthscales: np.ndarray,
    signal_std: float,
) -> np.ndarray:
    """Evaluate ARD Matérn-5/2 covariance matrix between ``X1 (n1, d)`` and ``X2 (n2, d)``."""
    Z1 = X1 / lengthscales[None, :]
    Z2 = X2 / lengthscales[None, :]
    sq_dist = (
        np.sum(Z1 * Z1, axis=1, keepdims=True)
        + np.sum(Z2 * Z2, axis=1, keepdims=True).T
        - 2.0 * (Z1 @ Z2.T)
    )
    np.maximum(sq_dist, 0.0, out=sq_dist)
    r = np.sqrt(sq_dist)
    s = _SQRT5 * r
    return (signal_std * signal_std) * (1.0 + s + (5.0 / 3.0) * sq_dist) * np.exp(-s)


class ARDMatern52GP:
    """Single-output standardized ARD Matérn-5/2 Gaussian Process (pure NumPy/SciPy).

    Features:
    - Training-only input/output standardization (zero test leakage).
    - Exact analytic negative log marginal likelihood gradient for L-BFGS-B.
    - Cholesky + adaptive jitter stability.
    - Fast rank-1 Cholesky incremental posterior updates via ``update_online``.
    """

    def __init__(
        self,
        *,
        prior_std: float = 0.30,
        min_y_std: float = 1e-4,
        max_lbfgs_iter: int = 40,
        refit_every: int = 10,
        hyperprior_weight: float = 0.02,
        enable_loo_floor: bool = True,
    ) -> None:
        self.prior_std = float(prior_std)
        self.min_y_std = float(min_y_std)
        self.max_lbfgs_iter = int(max_lbfgs_iter)
        self.refit_every = int(refit_every)
        self.hyperprior_weight = float(hyperprior_weight)
        self.enable_loo_floor = bool(enable_loo_floor)

        self._n_dim: int | None = None
        self._X_raw: np.ndarray | None = None
        self._y_raw: np.ndarray | None = None
        self._x_mean: np.ndarray | None = None
        self._x_std: np.ndarray | None = None
        self._y_mean: float = 0.0
        self._y_std: float = float(prior_std)
        self._X_norm: np.ndarray | None = None
        self._y_norm: np.ndarray | None = None

        self._lengthscales: np.ndarray | None = None
        self._signal_std: float = 1.0
        self._noise_std: float = 0.05
        self._jitter: float = 1e-6
        self._L: np.ndarray | None = None
        self._alpha: np.ndarray | None = None
        self._loo_scale: float = 1.0
        self._updates_since_refit: int = 0

    @property
    def n_train(self) -> int:
        return 0 if self._X_raw is None else int(self._X_raw.shape[0])

    @property
    def lengthscales(self) -> np.ndarray | None:
        return None if self._lengthscales is None else self._lengthscales.copy()

    def _standardize_x(self, X: np.ndarray) -> np.ndarray:
        assert self._x_mean is not None and self._x_std is not None
        return (X - self._x_mean[None, :]) / self._x_std[None, :]

    def _fit_factorization(self) -> None:
        """Assemble Cholesky factor and analytic LOO scale for current hyperparameters."""
        assert self._X_norm is not None and self._y_norm is not None
        assert self._lengthscales is not None
        n = self._X_norm.shape[0]
        K = _matern52_ard_kernel(self._X_norm, self._X_norm, self._lengthscales, self._signal_std)
        K_noisy = K + (self._noise_std * self._noise_std) * np.eye(n, dtype=float)
        L, jitter = _cholesky_with_jitter(K_noisy)
        alpha = cho_solve((L, True), self._y_norm, check_finite=False)
        # cho_factor leaves unrelated data above the diagonal.
        self._L = np.tril(L)
        self._jitter = jitter
        self._alpha = alpha

        if self.enable_loo_floor and n >= 6:
            inv_L = solve_triangular(L, np.eye(n, dtype=float), lower=True, check_finite=False)
            k_inv_diag = np.maximum(np.sum(inv_L * inv_L, axis=0), 1e-12)
            z_loo = alpha / np.sqrt(k_inv_diag)
            rms = float(np.sqrt(np.mean(z_loo * z_loo)))
            self._loo_scale = float(np.clip(rms, 1.0, 1.85))
        else:
            self._loo_scale = 1.0

    def fit(self, X: np.ndarray, y: np.ndarray, *, optimize_hyperparams: bool = True) -> ARDMatern52GP:
        """Fit standardized ARD Matérn-5/2 GP strictly on ``(X, y)``."""
        X_arr = np.atleast_2d(np.asarray(X, dtype=float))
        y_arr = np.asarray(y, dtype=float).reshape(-1)
        require(X_arr.shape[0] == y_arr.shape[0], "X and y sample counts must match")
        require(np.isfinite(X_arr).all() and np.isfinite(y_arr).all(), "X and y must be finite")

        n, d = X_arr.shape
        self._n_dim = d
        self._X_raw = X_arr.copy()
        self._y_raw = y_arr.copy()
        self._updates_since_refit = 0

        if n == 0:
            self._L = None
            self._alpha = None
            return self

        self._x_mean = np.mean(X_arr, axis=0)
        raw_x_std = np.std(X_arr, axis=0)
        self._x_std = np.where(raw_x_std > 1e-9, raw_x_std, 1.0)
        self._X_norm = self._standardize_x(X_arr)

        self._y_mean = float(np.mean(y_arr))
        raw_y_std = float(np.std(y_arr))
        self._y_std = max(raw_y_std, self.min_y_std)
        self._y_norm = (y_arr - self._y_mean) / self._y_std

        if self._lengthscales is None or self._lengthscales.size != d:
            init_ls = np.full(d, 1.6, dtype=float)
            init_sf = 0.95
            init_sn = 0.08
        else:
            init_ls = np.clip(self._lengthscales, 0.2, 12.0)
            init_sf = float(np.clip(self._signal_std, 0.1, 3.0))
            init_sn = float(np.clip(self._noise_std, 5e-3, 0.6))

        if n < 5 or raw_y_std <= self.min_y_std or not optimize_hyperparams:
            self._lengthscales = init_ls
            self._signal_std = init_sf if raw_y_std > self.min_y_std else 0.25
            self._noise_std = init_sn if n >= 3 else 0.15
            self._fit_factorization()
            return self

        # Precompute flattened squared coordinate diffs (d, n*n) for BLAS-accelerated analytic gradient.
        diffs = self._X_norm[:, None, :] - self._X_norm[None, :, :]  # (n, n, d)
        sq_diffs_flat = np.ascontiguousarray(np.moveaxis(diffs * diffs, 2, 0).reshape(d, n * n))
        eye = np.eye(n, dtype=float)
        y_n = self._y_norm
        hp_w = self.hyperprior_weight

        def nlml_and_grad(theta: np.ndarray) -> tuple[float, np.ndarray]:
            log_ls = theta[:d]
            log_sf = float(theta[d])
            log_sn = float(theta[d + 1])

            inv_ls2 = np.exp(-2.0 * log_ls)
            sf2 = math.exp(2.0 * log_sf)
            sn2 = math.exp(2.0 * log_sn)

            r2 = (inv_ls2 @ sq_diffs_flat).reshape(n, n)
            np.maximum(r2, 0.0, out=r2)
            r = np.sqrt(r2)
            s = _SQRT5 * r
            exp_neg_s = np.exp(-s)

            K = sf2 * (1.0 + s + (5.0 / 3.0) * r2) * exp_neg_s
            K_noisy = K + sn2 * eye

            try:
                L, _ = cho_factor(K_noisy + 1e-7 * eye, lower=True, check_finite=False)
            except np.linalg.LinAlgError:
                return 1e8, np.zeros_like(theta)

            alpha = cho_solve((L, True), y_n, check_finite=False)
            log_det = float(np.sum(np.log(np.maximum(np.diag(L), 1e-18))))
            nlml = 0.5 * float(y_n @ alpha) + log_det + 0.5 * n * math.log(2.0 * math.pi)

            # Weak log-normal hyperprior stabilizes small-sample ARD fits without biasing large-N fits.
            reg = (
                0.5 * hp_w * float(np.sum((log_ls - 0.5) ** 2))
                + 0.5 * hp_w * (log_sf ** 2)
                + 0.5 * hp_w * ((log_sn + 2.5) ** 2)
            )
            nlml += reg

            inv_L = solve_triangular(L, eye, lower=True, check_finite=False)
            K_inv = inv_L.T @ inv_L
            W = K_inv - np.outer(alpha, alpha)

            # dK / d(log_ls_j) = (5/3) * sf2 * (1 + sqrt(5)*r) * exp(-sqrt(5)*r) * sq_diffs[j] * inv_ls2[j]
            common = (5.0 / 3.0) * sf2 * (1.0 + s) * exp_neg_s
            w_common_flat = (W * common).ravel()
            grad_ls = 0.5 * inv_ls2 * (sq_diffs_flat @ w_common_flat) + hp_w * (log_ls - 0.5)
            grad_sf = float(np.sum(W * K)) + hp_w * log_sf
            grad_sn = float(sn2 * np.trace(W)) + hp_w * (log_sn + 2.5)

            grad = np.empty(d + 2, dtype=float)
            grad[:d] = grad_ls
            grad[d] = grad_sf
            grad[d + 1] = grad_sn
            if not (math.isfinite(nlml) and np.isfinite(grad).all()):
                return 1e8, np.zeros_like(theta)
            return nlml, grad

        theta0 = np.concatenate([np.log(init_ls), [math.log(init_sf), math.log(init_sn)]])
        bounds = (
            [(math.log(0.15), math.log(25.0))] * d
            + [(math.log(0.05), math.log(4.0)), (math.log(1e-3), math.log(1.2))]
        )

        res = minimize(
            nlml_and_grad,
            theta0,
            method="L-BFGS-B",
            jac=True,
            bounds=bounds,
            options={"maxiter": self.max_lbfgs_iter, "ftol": 1e-6},
        )
        best = res.x if (res.x is not None and np.isfinite(res.x).all()) else theta0
        self._lengthscales = np.exp(best[:d])
        self._signal_std = float(math.exp(best[d]))
        self._noise_std = float(math.exp(best[d + 1]))
        self._fit_factorization()
        return self

    def update_online(self, x_new: np.ndarray, y_new: float) -> ARDMatern52GP:
        """Incrementally assimilate one observation using rank-1 Cholesky update."""
        x_vec = np.asarray(x_new, dtype=float).reshape(1, -1)
        y_val = float(y_new)
        require(np.isfinite(x_vec).all() and math.isfinite(y_val), "online observation must be finite")

        if self._X_raw is None or self.n_train < 5:
            if self._X_raw is None:
                X_comb = x_vec
                y_comb = np.array([y_val], dtype=float)
            else:
                X_comb = np.vstack([self._X_raw, x_vec])
                y_comb = np.append(self._y_raw, y_val)
            return self.fit(X_comb, y_comb, optimize_hyperparams=(len(y_comb) >= 5))

        self._X_raw = np.vstack([self._X_raw, x_vec])
        self._y_raw = np.append(self._y_raw, y_val)
        self._updates_since_refit += 1

        if self._updates_since_refit >= self.refit_every:
            return self.fit(self._X_raw, self._y_raw, optimize_hyperparams=True)

        assert self._X_norm is not None and self._y_norm is not None
        assert self._L is not None and self._lengthscales is not None

        x_n = self._standardize_x(x_vec)  # (1, d)
        y_n = (y_val - self._y_mean) / self._y_std

        k_vec = _matern52_ard_kernel(self._X_norm, x_n, self._lengthscales, self._signal_std).reshape(-1)
        k_self = (self._signal_std * self._signal_std) + (self._noise_std * self._noise_std) + self._jitter

        v = solve_triangular(self._L, k_vec, lower=True, check_finite=False)
        schur = k_self - float(v @ v)
        if schur <= 1e-10:
            # Numerical fallback: clean refactorization on updated training set.
            self._X_norm = np.vstack([self._X_norm, x_n])
            self._y_norm = np.append(self._y_norm, y_n)
            self._fit_factorization()
            return self

        n_old = self._L.shape[0]
        L_new = np.zeros((n_old + 1, n_old + 1), dtype=float)
        L_new[:n_old, :n_old] = self._L
        L_new[n_old, :n_old] = v
        L_new[n_old, n_old] = math.sqrt(schur)

        self._X_norm = np.vstack([self._X_norm, x_n])
        self._y_norm = np.append(self._y_norm, y_n)
        self._L = L_new
        self._alpha = cho_solve((L_new, True), self._y_norm, check_finite=False)
        return self

    def predict(self, X_query: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return predictive ``(mean, std)`` for ``X_query (M, d)``."""
        Xq = np.atleast_2d(np.asarray(X_query, dtype=float))
        m = Xq.shape[0]
        if self.n_train == 0 or self._L is None or self._alpha is None:
            return np.zeros(m, dtype=float), np.full(m, self.prior_std, dtype=float)

        assert self._X_norm is not None and self._lengthscales is not None
        Xq_norm = self._standardize_x(Xq)
        K_star = _matern52_ard_kernel(self._X_norm, Xq_norm, self._lengthscales, self._signal_std)  # (n, m)
        mu_norm = K_star.T @ self._alpha

        v = solve_triangular(self._L, K_star, lower=True, check_finite=False)
        k_diag = (self._signal_std * self._signal_std) + (self._noise_std * self._noise_std)
        var_norm = np.maximum(k_diag - np.sum(v * v, axis=0), self._noise_std * self._noise_std)

        mean = self._y_mean + self._y_std * mu_norm
        std = self._y_std * np.sqrt(var_norm) * self._loo_scale
        return mean, np.maximum(std, self.min_y_std)


def _antithetic_normals(n_samples: int, n_cols: int, seed: int) -> np.ndarray:
    """Deterministic antithetic standard normal matrix of shape ``(n_samples, n_cols)``."""
    require(n_samples >= 8 and n_samples % 2 == 0, "n_mc_samples must be even integer >= 8")
    rng = np.random.default_rng(seed)
    half = rng.standard_normal((n_samples // 2, n_cols))
    return np.vstack([half, -half])


def _index_entry(obs: ModalStateObservation) -> dict[str, Any]:
    """Bind the full measured payload, not just the physical design identity."""
    require(obs.is_admissible_for_training(), "refusing to index clashing/unconverged observation")
    return dict(observation_id=obs.observation_id, bridge_id=obs.bridge_id,
                topology_family=obs.topology_family, physics_sha256=obs.physics_sha256,
                observation_sha256=canonical_sha256(obs),
                descriptors_sha256=canonical_sha256(descriptors_to_matrix([obs.descriptors])[0]),
                unobserved_channels=list(obs.unobserved_channels),
                solver_converged=True, zero_clash_verified=True, engineering_release=False)


class ModalSpacePIGP:
    """Modal-space Physics-Informed GP with exact damped harmonic MC propagation.

    Learns smooth ARD Matérn-5/2 GP residuals over Euler-Timoshenko modal and
    log-static state variables:
        - ``hz_0 .. hz_{m-1}``
        - ``participation_z_0 .. participation_z_{m-1}``
        - ``participation_y_0 .. participation_y_{m-1}``
        - ``log(stress_mpa)``
        - ``log(live_deflection_ratio)``
        - ``log(lambda_cr)``
    and analytically propagates sampled modal states through the exact damped
    harmonic transfer function over ``[1.35, 3.30] Hz`` at ``2.0%`` damping
    (plus ``1.0%`` and ``3.0%`` sensitivity).
    """

    model_name: str = "ModalSpacePIGP"

    def __init__(
        self,
        *,
        n_modes: int = DEFAULT_N_MODES,
        band_hz: tuple[float, float] = BROADBAND_BAND_HZ,
        damping_ratios: tuple[float, ...] = DAMPING_RATIOS,
        n_mc_samples: int = 256,
        frf_base_grid: int = 64,
        mc_seed: int = 20261228,
        max_lbfgs_iter: int = 35,
        refit_every: int = 10,
        calibrate_prior: bool = False,
        mode_tracking: str = "mac",
    ) -> None:
        self.n_modes = int(n_modes)
        self.band_hz = (float(band_hz[0]), float(band_hz[1]))
        self.damping_ratios = tuple(float(z) for z in damping_ratios)
        require(NOMINAL_DAMPING_RATIO in self.damping_ratios, "damping_ratios must include nominal 0.02")
        self.n_mc_samples = int(n_mc_samples)
        self.frf_base_grid = int(frf_base_grid)
        self.mc_seed = int(mc_seed)
        self.max_lbfgs_iter = int(max_lbfgs_iter)
        self.refit_every = int(refit_every)
        require(self.refit_every >= 1, "refit_every must be >= 1")
        require(mode_tracking in ("mac", "index"), "mode_tracking must be 'mac' or 'index'")
        self.mode_tracking = mode_tracking
        self.tracker: ModalBranchTracker | None = None
        self._observation_index: list[dict[str, Any]] = []
        self._support_gps: dict[str, ARDMatern52GP] = {}

        self.prior = EulerTimoshenkoSpectralPrior(n_modes=self.n_modes)
        self.prior_scale = PriorScale(calibrate_prior)
        self._contrast_gps: list[ARDMatern52GP] = []

        self._hz_gps: list[ARDMatern52GP] = [
            ARDMatern52GP(prior_std=0.45, min_y_std=1e-3, max_lbfgs_iter=self.max_lbfgs_iter, refit_every=self.refit_every)
            for _ in range(self.n_modes)
        ]
        self._pz_gps: list[ARDMatern52GP] = [
            ARDMatern52GP(prior_std=0.14, min_y_std=1e-3, max_lbfgs_iter=self.max_lbfgs_iter, refit_every=self.refit_every)
            for _ in range(self.n_modes)
        ]
        self._py_gps: list[ARDMatern52GP] = [
            ARDMatern52GP(prior_std=0.14, min_y_std=1e-3, max_lbfgs_iter=self.max_lbfgs_iter, refit_every=self.refit_every)
            for _ in range(self.n_modes)
        ]
        self._log_stress_gp = ARDMatern52GP(
            prior_std=0.35, min_y_std=1e-3, max_lbfgs_iter=self.max_lbfgs_iter, refit_every=self.refit_every
        )
        self._log_defl_gp = ARDMatern52GP(
            prior_std=0.35, min_y_std=1e-3, max_lbfgs_iter=self.max_lbfgs_iter, refit_every=self.refit_every
        )
        self._log_lambda_gp = ARDMatern52GP(
            prior_std=0.35, min_y_std=1e-3, max_lbfgs_iter=self.max_lbfgs_iter, refit_every=self.refit_every
        )

        self._X_train: np.ndarray = np.empty((0, len(DESCRIPTOR_NAMES)), dtype=float)
        self._x_mean: np.ndarray | None = None
        self._x_std: np.ndarray | None = None
        self._state_std_scale: float = 1.0
        self._response_cal: dict[str, float] = {ch: 1.0 for ch in RESPONSE_CHANNELS}
        self._mc_Z = _antithetic_normals(self.n_mc_samples, 3 * self.n_modes + 3, self.mc_seed)
        # Independent draws keep the original FRF ensemble fixed if a reaction
        # channel is added or withdrawn. Rows still represent joint MC draws.
        self._support_Z = _antithetic_normals(self.n_mc_samples, len(SUPPORT_CHANNELS), self.mc_seed + 1)

    @property
    def bank_size(self) -> int:
        return int(self._X_train.shape[0])

    @property
    def observation_index(self) -> tuple[dict[str, Any], ...]:
        return tuple(deepcopy(self._observation_index))

    @staticmethod
    def training_hash(observations: Sequence[ModalStateObservation]) -> str:
        """Calculate the expected cache key without fitting any GP."""
        return canonical_sha256([_index_entry(obs) for obs in observations])

    @property
    def training_bank_sha256(self) -> str:
        return canonical_sha256(self._observation_index)

    @property
    def unobserved_channels(self) -> tuple[str, ...]:
        return tuple(ch for ch in SUPPORT_CHANNELS if ch not in self._support_gps)

    @property
    def channel_status(self) -> dict[str, str]:
        return {ch: "TRAINED" if self.bank_size and ch not in self.unobserved_channels else "UNOBSERVED"
                for ch in RESPONSE_CHANNELS}

    def _configuration(self) -> dict[str, Any]:
        return dict(n_modes=self.n_modes, band_hz=self.band_hz, damping_ratios=self.damping_ratios,
                    n_mc_samples=self.n_mc_samples, frf_base_grid=self.frf_base_grid, mc_seed=self.mc_seed,
                    max_lbfgs_iter=self.max_lbfgs_iter, refit_every=self.refit_every,
                    calibrate_prior=self.prior_scale.enabled, mode_tracking=self.mode_tracking)

    def save_cache(self, path: str | Path) -> str:
        """Atomically persist the fitted posterior. Return its SHA-256 seal."""
        from .cache import save_model
        return save_model(self, path)

    @classmethod
    def load_cache(cls, path: str | Path, *, expected_bank_sha256: str | None = None,
                   expected_payload_sha256: str | None = None) -> ModalSpacePIGP:
        """Restore without optimizing, optionally pinning a bank and/or save_cache receipt."""
        from .cache import load_model
        return load_model(path, expected_bank_sha256, expected_payload_sha256)

    @property
    def calibration_multipliers(self) -> dict[str, float]:
        return dict(self._response_cal)

    def set_calibration_multipliers(
        self,
        multipliers: Mapping[str, float],
        *,
        state_std_scale: float | None = None,
    ) -> None:
        """Apply training-only calibration multipliers without altering predictive means."""
        for ch in RESPONSE_CHANNELS:
            if ch in multipliers:
                val = float(multipliers[ch])
                require(math.isfinite(val) and val > 0.0, f"invalid calibration multiplier for {ch}: {val}")
                self._response_cal[ch] = max(val, 1.0)
        if state_std_scale is not None:
            require(math.isfinite(state_std_scale) and state_std_scale >= 1.0, "state_std_scale must be >= 1.0")
            self._state_std_scale = float(state_std_scale)

    def _refresh_support_stats(self) -> None:
        if self._X_train.shape[0] == 0:
            self._x_mean = None
            self._x_std = None
            return
        self._x_mean = np.mean(self._X_train, axis=0)
        sd = np.std(self._X_train, axis=0)
        self._x_std = np.where(sd > 1e-9, sd, 1.0)

    def _support_distances(self, X_query: np.ndarray) -> np.ndarray | None:
        if self._X_train.shape[0] == 0 or self._x_mean is None or self._x_std is None:
            return None
        tr = (self._X_train - self._x_mean[None, :]) / self._x_std[None, :]
        qr = (X_query - self._x_mean[None, :]) / self._x_std[None, :]
        # Constant auxiliary descriptors must not dilute distance to support.
        # Keep deviations in unseen dimensions in the numerator.
        diff = qr[:, None, :] - tr[None, :, :]
        active = max(1, np.count_nonzero(np.std(self._X_train, axis=0) > 1e-9))
        d2 = np.sum(diff * diff, axis=2) / active
        return np.sqrt(np.min(d2, axis=1))

    @property
    def _modal_gps(self):
        return (*self._hz_gps, *self._pz_gps, *self._py_gps, self._log_stress_gp,
                self._log_defl_gp, self._log_lambda_gp, *self._contrast_gps)

    @property
    def state_gps(self) -> tuple[ARDMatern52GP, ...]:
        return (*self._modal_gps, *self._support_gps.values())

    def _configure_outputs(self, paired: bool, observed: Sequence[str]) -> None:
        self._contrast_gps = [
            ARDMatern52GP(prior_std=0.14, min_y_std=1e-3, max_lbfgs_iter=self.max_lbfgs_iter,
                          refit_every=self.refit_every) for _ in range(2*self.n_modes if paired else 0)]
        self._support_gps = {
            ch: ARDMatern52GP(min_y_std=_RESPONSE_FLOOR[ch], max_lbfgs_iter=self.max_lbfgs_iter,
                              refit_every=self.refit_every) for ch in SUPPORT_CHANNELS if ch in observed
        }
        self._mc_Z = _antithetic_normals(self.n_mc_samples, len(self._modal_gps), self.mc_seed)

    def _prior_matrix(self, X):
        prior = self.prior.predict_batch(X)
        frequencies = np.log(prior.hz) if self.prior_scale.enabled else prior.hz
        # The template has symmetric landings. Its side contrast is zero.
        return np.column_stack((frequencies, prior.participation_z, prior.participation_y,
                                np.log(prior.stress_mpa), np.log(prior.live_deflection_ratio),
                                np.log(prior.lambda_cr), np.zeros((len(X), len(self._contrast_gps)))))

    def _extract_state_targets(self, observations):
        """Separate the symmetric amplitude and the signed difference of magnitudes.

        A mode's arbitrary overall sign cannot affect a collocated residue.
        Common +/- contrast recovers each landing magnitude without splicing
        modes from mutually incompatible forcing / observation locations.
        """
        X = descriptors_to_matrix([o.descriptors for o in observations])
        m = self.n_modes
        targets = []
        for o in observations:
            require(o.is_admissible_for_training(), "refusing to train on clashing/unconverged observation")
            require(len(o.hz) >= m, "insufficient observed modes")
            require(bool(self._contrast_gps) == (o.side_participation_z is not None),
                    "mixed single and paired landing coordinates")
            if self.tracker is None:
                hz, z, y = (np.asarray(a)[..., :m] for a in o.transfer_coordinates())
            else:
                hz, z, y = self.tracker.align(o)
            common, contrast = [], []
            for vector in (z, y):
                if self._contrast_gps:
                    a, b = np.abs(vector)
                    common.extend((a+b)/2)
                    contrast.extend((a-b)/2)
                else:
                    common.extend(np.abs(vector))
            frequencies = np.log(hz) if self.prior_scale.enabled else hz
            targets.append([*frequencies, *common, math.log(o.stress_mpa),
                            math.log(o.live_deflection_ratio), math.log(o.lambda_cr), *contrast])
        return X, np.asarray(targets)

    def fit(self, observations: Sequence[ModalStateObservation]) -> ModalSpacePIGP:
        """Cold fit a new fold. Only update_online may reuse a previous fold's state."""
        if self.bank_size:
            # Do not carry over optimized scales, a MAC reference, or fitted
            # response calibration when the same instance starts a new fold.
            fresh = ModalSpacePIGP(**self._configuration()).fit(observations)
            vars(self).update(vars(fresh))
            return self
        obs_list = list(observations)
        require(len(obs_list) > 0, "cannot fit ModalSpacePIGP on empty observation sequence")
        paired = obs_list[0].side_participation_z is not None
        index = [_index_entry(o) for o in obs_list]
        require(all((o.side_participation_z is not None) == paired for o in obs_list),
                "mixed single and paired landing coordinates")
        require(all(len(o.hz) >= self.n_modes for o in obs_list), "insufficient observed modes")
        # A mixed historical bank is still missing safety evidence. Refit on
        # a fully measured bank to enable that channel, never fill in a prior.
        observed = [ch for ch in SUPPORT_CHANNELS if all(getattr(o, ch) is not None for o in obs_list)]
        self._configure_outputs(paired, observed)
        self.tracker = (ModalBranchTracker.fit(obs_list, self.n_modes) if self.mode_tracking == "mac" else None)
        X, targets = self._extract_state_targets(obs_list)
        residuals = targets - self.prior_scale.fit(self._prior_matrix(X), targets)
        for gp, col in zip(self._modal_gps, residuals.T, strict=True):
            gp.fit(X, col)
        for ch, gp in self._support_gps.items():
            gp.fit(X, np.array([getattr(o, ch) for o in obs_list]))
        self._observation_index = index
        self._X_train = X.copy()
        self._refresh_support_stats()
        return self

    def update_online(self, observation: ModalStateObservation) -> ModalSpacePIGP:
        """Update from one verified result, retaining the seed-bank prior calibration."""
        if not self.bank_size:
            return self.fit([observation])
        entry = _index_entry(observation)
        X, targets = self._extract_state_targets([observation])
        residuals = targets - self.prior_scale(self._prior_matrix(X))
        support = {ch: gp for ch, gp in self._support_gps.items() if getattr(observation, ch) is not None}
        # Online GP updates allocate new arrays. Keep the old references until
        # all rank-one steps (or periodic warm L-BFGS-B refits) have succeeded.
        states = [(gp, vars(gp).copy()) for gp in self.state_gps]
        try:
            for gp, val in zip(self._modal_gps, residuals[0], strict=True):
                gp.update_online(X[0], float(val))
            for ch, gp in support.items():
                gp.update_online(X[0], getattr(observation, ch))
        except Exception:
            for gp, state in states:
                vars(gp).update(state)
            raise
        self._support_gps = support
        self._observation_index.append(entry)
        self._X_train = np.vstack((self._X_train, X))
        self._refresh_support_stats()
        return self

    def predict_batch(
        self,
        items: Sequence[ModalStateObservation | Mapping[str, float]] | np.ndarray,
        *,
        limits: SafetyLimits | None = None,
        include_damping_sensitivity: bool = True,
    ) -> list[SurrogatePrediction]:
        """Predict full calibrated distributions & Monte Carlo safety probabilities."""
        lim = DEFAULT_SAFETY_LIMITS if limits is None else limits
        missing_by_row: dict[int, tuple[str, ...]] = {}

        if isinstance(items, np.ndarray):
            X = descriptors_to_matrix(items)
            meta_list: list[tuple[str | None, str | None, str | None, float | None]] = [
                (None, None, None, None) for _ in range(X.shape[0])
            ]
        elif isinstance(items, ModalStateObservation):
            X = descriptors_to_matrix([items.descriptors])
            missing_by_row[0] = items.unobserved_channels
            meta_list = [(items.observation_id, items.bridge_id, items.topology_family, items.stress_limit_mpa)]
        elif isinstance(items, Mapping):
            X = descriptors_to_matrix([items])
            meta_list = [(None, None, None, None)]
        else:
            seq = list(items)
            require(len(seq) > 0, "prediction batch cannot be empty")
            descs = []
            meta_list = []
            for item in seq:
                if isinstance(item, ModalStateObservation):
                    missing_by_row[len(descs)] = item.unobserved_channels
                    descs.append(item.descriptors)
                    meta_list.append((item.observation_id, item.bridge_id, item.topology_family, item.stress_limit_mpa))
                else:
                    descs.append(item)
                    meta_list.append((None, None, None, None))
            X = descriptors_to_matrix(descs)

        n_q = X.shape[0]
        m = self.n_modes
        support_dists = self._support_distances(X)
        posterior = [gp.predict(X) for gp in self._modal_gps]
        support = {ch: gp.predict(X) for ch, gp in self._support_gps.items()}
        mu = self.prior_scale(self._prior_matrix(X)) + np.column_stack([v[0] for v in posterior])
        sd = np.column_stack([v[1] for v in posterior]) * self._state_std_scale
        mu_hz, sd_hz = mu[:, :m], sd[:, :m]
        if self.prior_scale.enabled:
            # Log frequency respects positivity and the multiplicative E I / mass scaling.
            log_var = sd_hz**2
            mu_hz = np.exp(np.clip(mu_hz + log_var/2, -8., 12.))
            sd_hz = mu_hz * np.sqrt(np.expm1(np.minimum(log_var, 16.)))
        else:
            mu_hz = np.maximum(mu_hz, 0.05)

        predictions: list[SurrogatePrediction] = []
        for idx in range(n_q):
            obs_id, bridge_id, topo_fam, stress_override = meta_list[idx]
            ch_limits = lim.as_channel_dict(stress_limit_override=stress_override)
            draws = mu[idx] + sd[idx] * self._mc_Z
            hz_mc = draws[:, :m]
            hz_mc = (np.exp(np.clip(hz_mc, -8., 12.)) if self.prior_scale.enabled
                     else np.maximum(hz_mc, 0.05))
            pz_mc = draws[:, m:2*m]
            py_mc = draws[:, 2*m:3*m]
            if self._contrast_gps:
                dz, dy = np.split(draws[:, 3*m+3:], 2, axis=1)
                pz_mc = np.stack((pz_mc + dz, pz_mc - dz), axis=1)
                py_mc = np.stack((py_mc + dy, py_mc - dy), axis=1)
            active_dampings = self.damping_ratios if include_damping_sensitivity else (NOMINAL_DAMPING_RATIO,)
            frf_mc = exact_harmonic_transfer_peaks(
                hz_mc, pz_mc, py_mc, band_hz=self.band_hz, damping_ratios=active_dampings,
                n_base_grid=self.frf_base_grid, reference_grid=False)


            z_nom_raw, y_nom_raw = frf_mc[NOMINAL_DAMPING_RATIO]
            stress_raw = np.exp(np.clip(draws[:, 3*m], -10.0, 11.0))
            defl_raw = np.exp(np.clip(draws[:, 3*m+1], -10.0, 8.0))
            lam_raw = np.exp(np.clip(draws[:, 3*m+2], -10.0, 8.0))

            raw_samples = {
                "stress_mpa": stress_raw,
                "live_deflection_ratio": defl_raw,
                "broadband_z_acc": z_nom_raw,
                "broadband_y_acc": y_nom_raw,
                "lambda_cr": lam_raw,
            }

            for j, ch in enumerate(SUPPORT_CHANNELS):
                if ch in support:
                    means, stds = support[ch]
                    raw_samples[ch] = means[idx] + stds[idx] * self._state_std_scale * self._support_Z[:, j]

            joint_safe = np.ones(self.n_mc_samples, dtype=bool)
            mean_dict: dict[str, float] = {}
            std_dict: dict[str, float] = {}
            q025_dict: dict[str, float] = {}
            q975_dict: dict[str, float] = {}
            ch_p_safe: dict[str, float] = {}

            for ch, arr in raw_samples.items():
                mu_val = float(np.mean(arr))
                c_mult = float(self._response_cal[ch])
                adj = mu_val + c_mult * (arr - mu_val) if c_mult > 1.0 else arr
                if ch not in SUPPORT_CHANNELS:
                    adj = np.maximum(adj, 0.0)
                # Coverage calibration widens intervals without shifting point estimates.
                mean_dict[ch] = mu_val
                sd_val = max(float(np.std(adj)), _RESPONSE_FLOOR[ch])
                std_dict[ch] = sd_val
                lo_q, hi_q = np.quantile(adj, [0.025, 0.975])
                q025_dict[ch] = float(min(lo_q, mean_dict[ch] - 1.96 * _RESPONSE_FLOOR[ch]))
                q975_dict[ch] = float(max(hi_q, mean_dict[ch] + 1.96 * _RESPONSE_FLOOR[ch]))

                passed = channel_passes(ch, adj, ch_limits[ch])
                ch_p_safe[ch] = float(np.mean(passed))
                joint_safe &= passed

            # Zero is a conservative lower bound when the joint event is
            # unobserved. The screener must abstain before either decision.
            p_safe = 0.0 if self.unobserved_channels else float(np.mean(joint_safe))
            p_unsafe = float(1.0 - p_safe)

            # Damping sensitivity telemetry across 1.0%, 2.0%, 3.0%.
            damping_sens: dict[str, dict[str, float]] = {}
            for zeta, (z_arr, y_arr) in frf_mc.items():
                key = f"{zeta * 100.0:.1f}"
                damping_sens[key] = {
                    "z_mean": float(np.mean(z_arr)),
                    "z_std": float(np.std(z_arr)),
                    "z_q95": float(np.quantile(z_arr, 0.95)),
                    "y_mean": float(np.mean(y_arr)),
                    "y_std": float(np.std(y_arr)),
                    "y_q95": float(np.quantile(y_arr, 0.95)),
                }

            norm_sigma = max(gate_sigma(ch, mean_dict[ch], std_dict[ch], ch_limits[ch])
                             for ch in raw_samples)
            sup_dist = None if support_dists is None else float(support_dists[idx])

            ood_flags = [f"UNOBSERVED:{ch}" for ch in self.unobserved_channels]
            if self.bank_size == 0:
                ood_flags.append("empty_bank")
            elif self.bank_size < 4:
                ood_flags.append("insufficient_bank_size")
            if sup_dist is not None and sup_dist > 1.85:
                ood_flags.append("support_distance_ood")

            predictions.append(
                SurrogatePrediction(
                    model_name=self.model_name,
                    mean=mean_dict,
                    std=std_dict,
                    q025=q025_dict,
                    q975=q975_dict,
                    channel_p_safe=ch_p_safe,
                    p_safe=p_safe,
                    p_unsafe=p_unsafe,
                    normalized_sigma=norm_sigma,
                    observation_id=obs_id,
                    bridge_id=bridge_id,
                    topology_family=topo_fam,
                    modal_hz_mean=tuple(float(v) for v in mu_hz[idx]),
                    modal_hz_std=tuple(float(v) for v in sd_hz[idx]),
                    broadband_damping_sensitivity=damping_sens,
                    support_distance=sup_dist,
                    ood_flags=tuple(ood_flags),
                    engineering_release=ENGINEERING_RELEASE,
                ).with_unobserved(missing_by_row.get(idx, ()))
            )
        return predictions

    def predict(
        self,
        item: ModalStateObservation | Mapping[str, float] | np.ndarray,
        *,
        limits: SafetyLimits | None = None,
    ) -> SurrogatePrediction:
        """Predict calibrated response distribution for a single design."""
        return self.predict_batch(item, limits=limits)[0]
