"""Fair, deterministic NumPy/SciPy comparator models for LOBO benchmarking.

Implements all five baseline surrogates against the identical response target
space and descriptor schema as ``ModalSpacePIGP``:
1. ``RawSpectralPriorModel``: Unfitted Euler-Timoshenko spectral prior + exact FRF.
2. ``DirectPIGPModel``: ARD Matérn-5/2 residual GP directly on jagged broadband
   and static response targets (analogous to T3-R1).
3. ``PureGPModel``: Zero-mean ARD Matérn-5/2 GP directly on response targets.
4. ``RidgePolyModel``: Standardized degree-2 polynomial ridge regression with
   training-only GCV regularization and leverage predictive uncertainty.
5. ``RandomForestModel``: Genuine bagged CART decision-tree ensemble with
   random feature subspaces and bootstrap tree-ensemble variance (NOT k-NN).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
from typing import Any

import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.special import ndtr

from .modal_pigp import ARDMatern52GP, _RESPONSE_FLOOR
from .schema import (
    BROADBAND_BAND_HZ,
    DEFAULT_SAFETY_LIMITS,
    ENGINEERING_RELEASE,
    NOMINAL_DAMPING_RATIO,
    BASE_RESPONSE_CHANNELS as RESPONSE_CHANNELS,
    ModalStateObservation,
    SafetyLimits,
    SurrogatePrediction,
    gate_sigma,
    require,
)
from .spectral_prior import (
    DEFAULT_N_MODES,
    DESCRIPTOR_NAMES,
    EulerTimoshenkoSpectralPrior,
    PriorScale,
    descriptors_to_matrix,
    prior_response_matrix,
)


def _targets_matrix(observations: Sequence[ModalStateObservation]) -> np.ndarray:
    rows = [
        [
            float(obs.stress_mpa),
            float(obs.live_deflection_ratio),
            float(obs.broadband_z_acc),
            float(obs.broadband_y_acc),
            float(obs.lambda_cr),
        ]
        for obs in observations
    ]
    return np.asarray(rows, dtype=float)


def _unpack_query_items(
    items: Sequence[ModalStateObservation | Mapping[str, float]] | np.ndarray,
) -> tuple[np.ndarray, list[tuple[str | None, str | None, str | None, float | None]]]:
    if isinstance(items, np.ndarray):
        X = descriptors_to_matrix(items)
        return X, [(None, None, None, None) for _ in range(X.shape[0])]
    if isinstance(items, ModalStateObservation):
        return descriptors_to_matrix([items.descriptors]), [
            (items.observation_id, items.bridge_id, items.topology_family, items.stress_limit_mpa)
        ]
    if isinstance(items, Mapping):
        return descriptors_to_matrix([items]), [(None, None, None, None)]
    seq = list(items)
    require(len(seq) > 0, "prediction batch cannot be empty")
    descs = []
    meta = []
    for item in seq:
        if isinstance(item, ModalStateObservation):
            descs.append(item.descriptors)
            meta.append((item.observation_id, item.bridge_id, item.topology_family, item.stress_limit_mpa))
        else:
            descs.append(item)
            meta.append((None, None, None, None))
    return descriptors_to_matrix(descs), meta


def _build_gaussian_predictions(
    model_name: str,
    mu_mat: np.ndarray,
    sd_mat: np.ndarray,
    meta_list: Sequence[tuple[str | None, str | None, str | None, float | None]],
    cal_mults: Mapping[str, float],
    limits: SafetyLimits,
    support_dists: np.ndarray | None,
    bank_size: int,
) -> list[SurrogatePrediction]:
    """Assemble ``SurrogatePrediction`` objects from Gaussian ``(mu, sd)`` matrices."""
    preds: list[SurrogatePrediction] = []
    for idx in range(mu_mat.shape[0]):
        obs_id, bridge_id, topo_fam, stress_override = meta_list[idx]
        ch_limits = limits.as_channel_dict(stress_limit_override=stress_override)

        mean_dict: dict[str, float] = {}
        std_dict: dict[str, float] = {}
        q025_dict: dict[str, float] = {}
        q975_dict: dict[str, float] = {}
        ch_p_safe: dict[str, float] = {}

        joint_p = 1.0
        for c_idx, ch in enumerate(RESPONSE_CHANNELS):
            mu = float(mu_mat[idx, c_idx])
            sd = max(float(sd_mat[idx, c_idx]) * float(cal_mults[ch]), _RESPONSE_FLOOR[ch])
            mean_dict[ch] = mu
            std_dict[ch] = sd
            q025_dict[ch] = mu - 1.96 * sd
            q975_dict[ch] = mu + 1.96 * sd

            if ch == "lambda_cr":
                z = (mu - ch_limits[ch]) / max(sd, 1e-12)
            else:
                z = (ch_limits[ch] - mu) / max(sd, 1e-12)
            p_c = float(ndtr(z))
            ch_p_safe[ch] = p_c
            joint_p *= p_c

        p_safe = float(np.clip(joint_p, 0.0, 1.0))
        p_unsafe = float(1.0 - p_safe)
        norm_sigma = max(gate_sigma(ch, mean_dict[ch], std_dict[ch], ch_limits[ch])
                         for ch in RESPONSE_CHANNELS)
        sup_dist = None if support_dists is None else float(support_dists[idx])

        ood_flags: list[str] = []
        if bank_size == 0 and model_name != "RawSpectralPriorModel":
            ood_flags.append("empty_bank")
        if sup_dist is not None and sup_dist > 1.85:
            ood_flags.append("support_distance_ood")

        preds.append(
            SurrogatePrediction(
                model_name=model_name,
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
                support_distance=sup_dist,
                ood_flags=tuple(ood_flags),
                engineering_release=ENGINEERING_RELEASE,
            )
        )
    return preds


class _BaseResponseModel:
    """Shared base class for response-space comparator surrogates."""

    model_name: str = "BaseResponseModel"

    def __init__(self) -> None:
        self._X_train: np.ndarray = np.empty((0, len(DESCRIPTOR_NAMES)), dtype=float)
        self._x_mean: np.ndarray | None = None
        self._x_std: np.ndarray | None = None
        self._cal_mults: dict[str, float] = {ch: 1.0 for ch in RESPONSE_CHANNELS}

    @property
    def bank_size(self) -> int:
        return int(self._X_train.shape[0])

    @property
    def calibration_multipliers(self) -> dict[str, float]:
        return dict(self._cal_mults)

    def set_calibration_multipliers(self, multipliers: Mapping[str, float]) -> None:
        for ch in RESPONSE_CHANNELS:
            if ch in multipliers:
                val = float(multipliers[ch])
                require(math.isfinite(val) and val > 0.0, f"invalid multiplier for {ch}: {val}")
                self._cal_mults[ch] = max(val, 1.0)

    def _record_training_support(self, X: np.ndarray) -> None:
        self._X_train = X.copy()
        self._x_mean = np.mean(X, axis=0)
        sd = np.std(X, axis=0)
        self._x_std = np.where(sd > 1e-9, sd, 1.0)

    def _support_distances(self, X_query: np.ndarray) -> np.ndarray | None:
        if self._X_train.shape[0] == 0 or self._x_mean is None or self._x_std is None:
            return None
        tr = (self._X_train - self._x_mean[None, :]) / self._x_std[None, :]
        qr = (X_query - self._x_mean[None, :]) / self._x_std[None, :]
        diff = qr[:, None, :] - tr[None, :, :]
        active = max(1, np.count_nonzero(np.std(self._X_train, axis=0) > 1e-9))
        return np.sqrt(np.min(np.sum(diff * diff, axis=2) / active, axis=1))

    def _predict_arrays(self, X_query: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError

    def predict_batch(
        self,
        items: Sequence[ModalStateObservation | Mapping[str, float]] | np.ndarray,
        *,
        limits: SafetyLimits | None = None,
    ) -> list[SurrogatePrediction]:
        lim = DEFAULT_SAFETY_LIMITS if limits is None else limits
        X, meta = _unpack_query_items(items)
        mu, sd = self._predict_arrays(X)
        return _build_gaussian_predictions(
            self.model_name,
            mu,
            sd,
            meta,
            self._cal_mults,
            lim,
            self._support_distances(X),
            self.bank_size,
        )

    def predict(
        self,
        item: ModalStateObservation | Mapping[str, float] | np.ndarray,
        *,
        limits: SafetyLimits | None = None,
    ) -> SurrogatePrediction:
        return self.predict_batch(item, limits=limits)[0]


class RawSpectralPriorModel(_BaseResponseModel):
    """Unfitted dimensionless Euler-Timoshenko spectral prior + exact harmonic FRF."""

    model_name = "RawSpectralPriorModel"

    def __init__(
        self,
        *,
        n_modes: int = DEFAULT_N_MODES,
        band_hz: tuple[float, float] = BROADBAND_BAND_HZ,
        damping_ratio: float = NOMINAL_DAMPING_RATIO,
    ) -> None:
        super().__init__()
        self.prior = EulerTimoshenkoSpectralPrior(n_modes=n_modes)
        self.band_hz = band_hz
        self.damping_ratio = float(damping_ratio)
        self._residual_rmse: np.ndarray | None = None

    def fit(self, observations: Sequence[ModalStateObservation]) -> RawSpectralPriorModel:
        """Record training-fold residual scale ONLY; prior mean itself remains unfitted."""
        obs_list = list(observations)
        require(len(obs_list) > 0, "observations cannot be empty")
        X = descriptors_to_matrix([o.descriptors for o in obs_list])
        Y = _targets_matrix(obs_list)
        prior_Y = prior_response_matrix(
            self.prior, X, band_hz=self.band_hz, damping_ratio=self.damping_ratio
        )
        self._residual_rmse = np.sqrt(np.mean((Y - prior_Y) ** 2, axis=0))
        self._record_training_support(X)
        return self

    def _predict_arrays(self, X_query: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        mu = prior_response_matrix(
            self.prior, X_query, band_hz=self.band_hz, damping_ratio=self.damping_ratio
        )
        if self._residual_rmse is not None:
            sd = np.broadcast_to(self._residual_rmse[None, :], mu.shape).copy()
        else:
            sd = np.maximum(0.30 * np.abs(mu), np.array([_RESPONSE_FLOOR[ch] for ch in RESPONSE_CHANNELS]))
        return mu, sd


class DirectPIGPModel(_BaseResponseModel):
    """Direct response-space residual PI-GP (T3-R1 comparator).

    Directly regresses jagged broadband Z/Y peak residuals over the spectral
    prior in response space instead of learning smooth modal-space residuals.
    """

    model_name = "DirectPIGPModel"

    def __init__(
        self,
        *,
        n_modes: int = DEFAULT_N_MODES,
        band_hz: tuple[float, float] = BROADBAND_BAND_HZ,
        damping_ratio: float = NOMINAL_DAMPING_RATIO,
        max_lbfgs_iter: int = 35,
        calibrate_prior: bool = False,
    ) -> None:
        super().__init__()
        self.prior = EulerTimoshenkoSpectralPrior(n_modes=n_modes)
        self.band_hz = band_hz
        self.damping_ratio = float(damping_ratio)
        self.prior_scale = PriorScale(calibrate_prior)
        self._gps = [
            ARDMatern52GP(prior_std=1.0, min_y_std=1e-3, max_lbfgs_iter=max_lbfgs_iter)
            for _ in RESPONSE_CHANNELS
        ]

    def fit(self, observations: Sequence[ModalStateObservation]) -> DirectPIGPModel:
        obs_list = list(observations)
        require(len(obs_list) > 0, "observations cannot be empty")
        X = descriptors_to_matrix([o.descriptors for o in obs_list])
        Y = _targets_matrix(obs_list)
        prior_Y = prior_response_matrix(
            self.prior, X, band_hz=self.band_hz, damping_ratio=self.damping_ratio
        )
        resid = Y - self.prior_scale.fit(prior_Y, Y)
        for j in range(len(RESPONSE_CHANNELS)):
            self._gps[j].fit(X, resid[:, j])
        self._record_training_support(X)
        return self

    def _predict_arrays(self, X_query: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        prior_Y = prior_response_matrix(
            self.prior, X_query, band_hz=self.band_hz, damping_ratio=self.damping_ratio
        )
        prior_Y = self.prior_scale(prior_Y)
        mu = np.empty_like(prior_Y)
        sd = np.empty_like(prior_Y)
        for j in range(len(RESPONSE_CHANNELS)):
            r_mu, r_sd = self._gps[j].predict(X_query)
            mu[:, j] = prior_Y[:, j] + r_mu
            sd[:, j] = r_sd
        return mu, sd


class PureGPModel(_BaseResponseModel):
    """Zero-mean ARD Matérn-5/2 GP directly on the 5 response targets."""

    model_name = "PureGPModel"

    def __init__(self, *, max_lbfgs_iter: int = 35) -> None:
        super().__init__()
        self._gps = [
            ARDMatern52GP(prior_std=1.0, min_y_std=1e-3, max_lbfgs_iter=max_lbfgs_iter)
            for _ in RESPONSE_CHANNELS
        ]

    def fit(self, observations: Sequence[ModalStateObservation]) -> PureGPModel:
        obs_list = list(observations)
        require(len(obs_list) > 0, "observations cannot be empty")
        X = descriptors_to_matrix([o.descriptors for o in obs_list])
        Y = _targets_matrix(obs_list)
        for j in range(len(RESPONSE_CHANNELS)):
            self._gps[j].fit(X, Y[:, j])
        self._record_training_support(X)
        return self

    def _predict_arrays(self, X_query: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = X_query.shape[0]
        mu = np.empty((n, len(RESPONSE_CHANNELS)), dtype=float)
        sd = np.empty((n, len(RESPONSE_CHANNELS)), dtype=float)
        for j in range(len(RESPONSE_CHANNELS)):
            mu[:, j], sd[:, j] = self._gps[j].predict(X_query)
        return mu, sd


class RidgePolyModel(_BaseResponseModel):
    """Standardized degree-2 polynomial ridge regression with training-only GCV."""

    model_name = "RidgePolyModel"

    def __init__(self, *, alpha_grid: tuple[float, ...] = (0.05, 0.25, 1.0, 4.0, 16.0, 64.0)) -> None:
        super().__init__()
        self.alpha_grid = tuple(float(a) for a in alpha_grid)
        self._poly_mean: np.ndarray | None = None
        self._poly_std: np.ndarray | None = None
        self._y_mean: np.ndarray | None = None
        self._weights: np.ndarray | None = None  # (P, C)
        self._cov_inv: np.ndarray | None = None  # (P, P)
        self._loo_sd: np.ndarray | None = None  # (C,)
        self.selected_alpha: float = 1.0

    @staticmethod
    def _poly_features(Z: np.ndarray) -> np.ndarray:
        i, j = np.triu_indices(Z.shape[1])
        return np.column_stack((Z, Z[:, i] * Z[:, j]))

    def fit(self, observations: Sequence[ModalStateObservation]) -> RidgePolyModel:
        obs_list = list(observations)
        require(len(obs_list) > 0, "observations cannot be empty")
        X = descriptors_to_matrix([o.descriptors for o in obs_list])
        Y = _targets_matrix(obs_list)
        self._record_training_support(X)
        assert self._x_mean is not None and self._x_std is not None

        Z = (X - self._x_mean[None, :]) / self._x_std[None, :]
        P_raw = self._poly_features(Z)
        self._poly_mean = np.mean(P_raw, axis=0)
        p_sd = np.std(P_raw, axis=0)
        self._poly_std = np.where(p_sd > 1e-9, p_sd, 1.0)
        Phi = (P_raw - self._poly_mean[None, :]) / self._poly_std[None, :]

        n, p = Phi.shape
        y_mean = np.mean(Y, axis=0)
        Yc = Y - y_mean[None, :]
        y_scale = np.maximum(np.std(Yc, axis=0), 1e-6)
        Ys = Yc / y_scale[None, :]

        # Select ridge penalty via analytic leave-one-out GCV strictly on training set.
        best_alpha = self.alpha_grid[0]
        best_score = float("inf")
        best_tuple: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
        eye_p = np.eye(p, dtype=float)
        Gram = Phi.T @ Phi

        for alpha in self.alpha_grid:
            A = Gram + alpha * eye_p
            cf = cho_factor(A, lower=True, check_finite=False)
            W = cho_solve(cf, Phi.T @ Yc, check_finite=False)
            A_inv = cho_solve(cf, eye_p, check_finite=False)
            hat_diag = np.sum((Phi @ A_inv) * Phi, axis=1) + (1.0 / n)
            resid = Yc - (Phi @ W)
            loo = resid / np.maximum(1.0 - hat_diag, 0.05)[:, None]
            score = float(np.mean((loo / y_scale[None, :]) ** 2))
            if score < best_score:
                best_score = score
                best_alpha = alpha
                best_tuple = (W, A_inv, np.sqrt(np.mean(loo * loo, axis=0)))

        assert best_tuple is not None
        self.selected_alpha = best_alpha
        self._y_mean = y_mean
        self._weights, self._cov_inv, self._loo_sd = best_tuple
        return self

    def _predict_arrays(self, X_query: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        assert (
            self._x_mean is not None
            and self._x_std is not None
            and self._poly_mean is not None
            and self._poly_std is not None
            and self._y_mean is not None
            and self._weights is not None
            and self._cov_inv is not None
            and self._loo_sd is not None
        )
        Z = (X_query - self._x_mean[None, :]) / self._x_std[None, :]
        P_raw = self._poly_features(Z)
        Phi = (P_raw - self._poly_mean[None, :]) / self._poly_std[None, :]
        mu = self._y_mean[None, :] + Phi @ self._weights
        lev = np.maximum(np.sum((Phi @ self._cov_inv) * Phi, axis=1), 0.0)
        n = max(self.bank_size, 1)
        scale = np.sqrt(1.0 + (1.0 / n) + lev)[:, None]
        sd = scale * self._loo_sd[None, :]
        return mu, sd


class _CartNode:
    """Compact deterministic CART regression tree node (multi-output squared error)."""

    __slots__ = ("feature", "threshold", "left", "right", "value")

    def __init__(
        self,
        *,
        feature: int = -1,
        threshold: float = 0.0,
        left: _CartNode | None = None,
        right: _CartNode | None = None,
        value: np.ndarray | None = None,
    ) -> None:
        self.feature = feature
        self.threshold = threshold
        self.left = left
        self.right = right
        self.value = value


class RandomForestModel(_BaseResponseModel):
    """Genuine bagged CART decision-tree ensemble with bootstrap tree variance.

    Uses bootstrap resampling, random feature subspaces at every internal node,
    exact MSE impurity-reduction CART splitting, and out-of-bag residual
    calibration (pure NumPy, deterministic seed, NOT k-NN).
    """

    model_name = "RandomForestModel"

    def __init__(
        self,
        *,
        n_estimators: int = 48,
        max_features_frac: float = 0.65,
        min_samples_leaf: int = 2,
        max_depth: int = 8,
        seed: int = 20261228,
    ) -> None:
        super().__init__()
        self.n_estimators = int(n_estimators)
        self.max_features_frac = float(max_features_frac)
        self.min_samples_leaf = int(min_samples_leaf)
        self.max_depth = int(max_depth)
        self.seed = int(seed)

        self._trees: list[_CartNode] = []
        self._y_mean: np.ndarray | None = None
        self._y_std: np.ndarray | None = None
        self._oob_sd: np.ndarray | None = None

    def _build_tree(
        self,
        X: np.ndarray,
        Y_std: np.ndarray,
        indices: np.ndarray,
        rng: np.random.Generator,
        depth: int,
    ) -> _CartNode:
        n_sub = indices.size
        vals = Y_std[indices]
        leaf_val = np.mean(vals, axis=0)
        min_leaf = self.min_samples_leaf
        if depth >= self.max_depth or n_sub < 2 * min_leaf or float(np.max(np.ptp(vals, axis=0))) <= 1e-12:
            return _CartNode(value=leaf_val)

        n_feat = X.shape[1]
        k_feat = max(1, min(n_feat, int(round(self.max_features_frac * n_feat))))
        feat_subset = rng.choice(n_feat, size=k_feat, replace=False)

        best_gain = -1.0
        best_feat = -1
        best_thr = 0.0
        best_left_idx: np.ndarray | None = None
        best_right_idx: np.ndarray | None = None

        total_sum = np.sum(vals, axis=0)
        parent_score = float(np.sum(total_sum * total_sum)) / n_sub

        for f_idx in feat_subset:
            col = X[indices, f_idx]
            order = np.argsort(col, kind="mergesort")
            col_sorted = col[order]
            if col_sorted[0] == col_sorted[-1]:
                continue
            y_sorted = vals[order]
            cumsum = np.cumsum(y_sorted, axis=0)

            # Candidate splits leaving >= min_leaf samples on both sides.
            split_slice = slice(min_leaf - 1, n_sub - min_leaf)
            valid_mask = col_sorted[min_leaf - 1 : n_sub - min_leaf] < col_sorted[min_leaf : n_sub - min_leaf + 1]
            if not np.any(valid_mask):
                continue

            left_sum = cumsum[split_slice]
            right_sum = total_sum[None, :] - left_sum
            left_cnt = np.arange(min_leaf, n_sub - min_leaf + 1, dtype=float)[:, None]
            right_cnt = float(n_sub) - left_cnt

            scores = (np.sum(left_sum * left_sum, axis=1) / left_cnt[:, 0]) + (
                np.sum(right_sum * right_sum, axis=1) / right_cnt[:, 0]
            )
            scores = np.where(valid_mask, scores, -np.inf)
            j_rel = int(np.argmax(scores))
            gain = float(scores[j_rel]) - parent_score
            if gain > best_gain and math.isfinite(gain):
                split_pos = j_rel + min_leaf
                best_gain = gain
                best_feat = int(f_idx)
                best_thr = 0.5 * float(col_sorted[split_pos - 1] + col_sorted[split_pos])
                best_left_idx = indices[order[:split_pos]]
                best_right_idx = indices[order[split_pos:]]

        if best_feat < 0 or best_left_idx is None or best_right_idx is None or best_gain <= 1e-12:
            return _CartNode(value=leaf_val)

        left_node = self._build_tree(X, Y_std, best_left_idx, rng, depth + 1)
        right_node = self._build_tree(X, Y_std, best_right_idx, rng, depth + 1)
        return _CartNode(feature=best_feat, threshold=best_thr, left=left_node, right=right_node)

    @staticmethod
    def _predict_tree_batch(tree: _CartNode, X: np.ndarray) -> np.ndarray:
        n = X.shape[0]
        # Iterative DFS partition for vectorized batch inference.
        if tree.value is not None:
            return np.broadcast_to(tree.value[None, :], (n, tree.value.size)).copy()

        # Infer output width from leftmost leaf.
        probe = tree
        while probe.value is None:
            assert probe.left is not None
            probe = probe.left
        out = np.empty((n, probe.value.size), dtype=float)

        stack: list[tuple[_CartNode, np.ndarray]] = [(tree, np.arange(n, dtype=int))]
        while stack:
            node, idx = stack.pop()
            if idx.size == 0:
                continue
            if node.value is not None:
                out[idx] = node.value
                continue
            mask = X[idx, node.feature] <= node.threshold
            assert node.left is not None and node.right is not None
            stack.append((node.left, idx[mask]))
            stack.append((node.right, idx[~mask]))
        return out

    def fit(self, observations: Sequence[ModalStateObservation]) -> RandomForestModel:
        obs_list = list(observations)
        require(len(obs_list) > 0, "observations cannot be empty")
        X = descriptors_to_matrix([o.descriptors for o in obs_list])
        Y = _targets_matrix(obs_list)
        self._record_training_support(X)

        n = X.shape[0]
        self._y_mean = np.mean(Y, axis=0)
        y_sd = np.std(Y, axis=0)
        self._y_std = np.where(y_sd > 1e-9, y_sd, 1.0)
        Y_std = (Y - self._y_mean[None, :]) / self._y_std[None, :]

        rng = np.random.default_rng(self.seed)
        self._trees = []
        oob_sum = np.zeros_like(Y)
        oob_cnt = np.zeros(n, dtype=int)

        for _ in range(self.n_estimators):
            bag = rng.integers(0, n, size=n)
            tree = self._build_tree(X, Y_std, bag, rng, depth=0)
            self._trees.append(tree)

            in_bag = np.zeros(n, dtype=bool)
            in_bag[bag] = True
            oob_idx = np.flatnonzero(~in_bag)
            if oob_idx.size > 0:
                pred_oob = self._predict_tree_batch(tree, X[oob_idx]) * self._y_std[None, :] + self._y_mean[None, :]
                oob_sum[oob_idx] += pred_oob
                oob_cnt[oob_idx] += 1

        valid_oob = oob_cnt > 0
        if np.any(valid_oob):
            oob_pred = oob_sum[valid_oob] / oob_cnt[valid_oob, None]
            oob_err = Y[valid_oob] - oob_pred
            # Moderate OOB residual variance floor complements bootstrap tree variance.
            self._oob_sd = np.sqrt(np.mean(oob_err * oob_err, axis=0)) * 0.5
        else:
            self._oob_sd = np.array([_RESPONSE_FLOOR[ch] for ch in RESPONSE_CHANNELS], dtype=float)
        return self

    def _predict_arrays(self, X_query: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        require(len(self._trees) > 0, "RandomForestModel must be fitted before predict")
        assert self._y_mean is not None and self._y_std is not None and self._oob_sd is not None
        tree_preds = np.stack(
            [self._predict_tree_batch(tree, X_query) * self._y_std[None, :] + self._y_mean[None, :] for tree in self._trees],
            axis=0,
        )  # (T, M, C)
        mu = np.mean(tree_preds, axis=0)
        tree_var = np.var(tree_preds, axis=0)
        sd = np.sqrt(tree_var + (self._oob_sd[None, :] ** 2))
        return mu, sd
