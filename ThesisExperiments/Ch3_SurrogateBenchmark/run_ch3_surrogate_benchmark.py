# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "matplotlib>=3.9",
#     "numpy>=1.26",
#     "pandas>=2.2",
#     "scikit-learn>=1.5",
#     "scipy>=1.13",
# ]
# ///
"""
Thesis Chapter 3.5 Core Algorithm Pillar (1):
Physics-Informed Gray-Box Universal Kriging Gaussian Process Residual Surrogate (PI-GP)
+ Chance-Constrained Confidence Bounds + 5-Model Stratified 5-Fold CV Benchmark
+ Small-Sample Learning Curve + Out-of-Distribution Material Extrapolation.

Mathematical Formulation (Rasmussen & Williams Eq. 2.41-2.45):
  r(x) = ln(y(x) / y_phys(x)) ~ GP(0, k_PI(z, z') + sn^2 * delta_ij)
  k_PI(z, z') = s0^2 + tau^2 * (z^T z') + sf^2 * k_Matern52_ARD(z, z'; ell)
where z in R^11 are standardized dimensionless Steiner-truss & loading ratios.
Zero data leakage: all scalers, GP hyperparameters (exact MLL L-BFGS-B), RF trees,
and IDW neighbor pools are fitted STRICTLY inside each training fold.
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.linalg import cho_factor, cho_solve
from scipy.optimize import minimize
from scipy.stats import wilcoxon
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import StratifiedKFold, StratifiedShuffleSplit
import matplotlib.pyplot as plt

BENCH_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_SurrogateBenchmark")
DATA_CSV = BENCH_DIR / "golden_65_with_physics_prior.csv"

df = pd.read_csv(DATA_CSV, encoding="utf-8-sig")
N = len(df)
print(f"[DATA] Loaded N={N} pure 4D verified ANSYS 18.0 samples.")

# ---------------------------------------------------------------------------
# 1. 11-D Dimensionless Steiner-Truss Physics Features (identical in C# PI-GP)
# ---------------------------------------------------------------------------
FEATURE_NAMES = [
    "ln_r_area_up",
    "ln_r_area_lo",
    "ln_r_ix_up",
    "ln_r_ix_lo",
    "ln_r_iy",
    "ln_r_e",
    "ln_r_web",
    "ln_r_tower",
    "ln_r_plate_areal",
    "ln_r_live",
    "ln_r_wind",
]
FEATURE_LABELS_ZH = [
    "上弦截面积比 (移轴)",
    "下弦截面积比 (移轴)",
    "上弦局部抗弯惯性矩",
    "下弦局部抗弯惯性矩",
    "主弦弱轴侧向惯性矩",
    "桁架弹性模量比",
    "50系腹杆壁厚比",
    "端塔立柱壁厚比",
    "走道板面密度比",
    "额定活载比",
    "横向风压比",
]


def build_features(frame: pd.DataFrame) -> np.ndarray:
    cols = [
        np.log(np.clip(frame["r_area_up"].to_numpy(float), 0.20, 10.0)),
        np.log(np.clip(frame["r_area_lo"].to_numpy(float), 0.20, 10.0)),
        np.log(np.clip(frame["r_ix_up"].to_numpy(float), 0.15, 20.0)),
        np.log(np.clip(frame["r_ix_lo"].to_numpy(float), 0.15, 20.0)),
        np.log(np.clip(frame["r_iy"].to_numpy(float), 0.15, 20.0)),
        np.log(np.clip(frame["r_e"].to_numpy(float), 0.15, 5.0)),
        np.log(np.clip(frame["r_web"].to_numpy(float), 0.30, 3.0)),
        np.log(np.clip(frame["r_tower"].to_numpy(float), 0.30, 3.0)),
        np.log(np.clip(frame["r_plate_areal"].to_numpy(float), 0.10, 5.0)),
        np.log(np.clip(frame["r_live"].to_numpy(float), 0.25, 5.0)),
        np.log(np.clip(frame["r_wind"].to_numpy(float), 0.40, 5.0)),
    ]
    return np.column_stack(cols)


X_raw = build_features(df)
D = X_raw.shape[1]

# Compute exact Steiner Spatial-Truss Mechanics Prior (first-principles equilibrium anchored to BASE_Q355B_4D;
# identical closed-form equations deployed into C# FiveDomainSurrogateModelService)
_r_a = 0.5 * (df["r_area_up"].to_numpy(float) + df["r_area_lo"].to_numpy(float))
_r_ix = 0.5 * (df["r_ix_up"].to_numpy(float) + df["r_ix_lo"].to_numpy(float))
_r_iy = df["r_iy"].to_numpy(float)
_r_e = df["r_e"].to_numpy(float)
_r_web = df["r_web"].to_numpy(float)
_r_tower = df["r_tower"].to_numpy(float)
_r_live = df["r_live"].to_numpy(float)
_r_wind = df["r_wind"].to_numpy(float)
_r_wx_up = df["ix_up_cm4"].to_numpy(float) / np.maximum(2.0, df["upper_h"].to_numpy(float) / 20.0) / 24.961
_r_wx_lo = df["ix_lo_cm4"].to_numpy(float) / np.maximum(2.0, df["lower_h"].to_numpy(float) / 20.0) / 24.961
_r_wx = 0.5 * (_r_wx_up + _r_wx_lo)
_rho_ratio = np.where(df["truss_mat"].str.startswith(("6061", "6082")), 2700.0 / 7850.0, 1.0)
_m_phys = df["phys_mass_kg"].to_numpy(float)
_m_plate_approx = 1113.93 * df["r_plate_areal"].to_numpy(float)
_m_tower_approx = 805.42 * _r_tower * _rho_ratio
_m_dead = 0.35 * np.maximum(200.0, _m_phys - _m_plate_approx - _m_tower_approx) / 3668.28 + 0.40 * (_m_tower_approx / 805.42) + 0.25 * (_m_plate_approx / 1113.93)

_k_vert_st = _r_e * (_r_a ** 0.72) * (_r_ix ** 0.12) * ((0.72 + 0.28 * _r_web) ** 0.40)
_k_lat_st = _r_e * (_r_a ** 0.60) * (_r_iy ** 0.20) * ((0.68 + 0.32 * _r_web) ** 0.35)
_s_eff_st = (_r_a ** 0.42) * (_r_wx ** 0.15) * (_r_web ** 0.43)

df["steiner_mass_kg"] = _m_phys
df["steiner_lc2_stress_mpa"] = (60.9 * _m_dead + 32.0 * _r_live + 18.6 * _r_wind) / _s_eff_st
df["steiner_lc2_defl_mm"] = (8.077 * _m_dead + 6.222 * _r_live) / _k_vert_st + 0.900 * _r_wind / np.sqrt(_k_vert_st * _k_lat_st)
df["steiner_lc5_defl_mm"] = 2.343 * _r_live / _k_vert_st
df["steiner_f1_hz"] = df["phys_f1_hz_anchored"].to_numpy(float)

# Targets: (key, zh_name, unit, legacy_phys_col, steiner_phys_col, actual_col, min_log_noise_floor)
# Legacy M1/M2 use legacy_phys_col (true pre-Step-2 system); M5 PI-GP uses steiner_phys_col!
TARGETS = [
    ("mass", "悬吊结构总质量", "kg", "phys_mass_kg", "steiner_mass_kg", "actual_mass_kg", 0.0025),
    ("lc2_stress", "LC2 主梁峰值应力", "MPa", "phys_lc2_stress_mpa", "steiner_lc2_stress_mpa", "actual_lc2_stress_mpa", 0.0080),
    ("lc2_defl", "LC2 悬臂端竖向挠度", "mm", "phys_lc2_defl_mm", "steiner_lc2_defl_mm", "actual_lc2_defl_mm", 0.0080),
    ("modal_f1", "预应力一阶频率 f1", "Hz", "phys_f1_hz_anchored", "steiner_f1_hz", "actual_f1_hz", 0.0060),
    ("lc5_defl", "LC5 纯活载悬臂挠度", "mm", "phys_lc5_defl_mm", "steiner_lc5_defl_mm", "actual_lc5_defl_mm", 0.0080),
]

is_al = df["truss_mat"].str.startswith(("6061", "6082")).astype(int).to_numpy()
comp = df["compliance_passed"].astype(int).to_numpy()
# Stratify by aluminum vs steel (17 vs 48) cleanly so every fold has >= 3 aluminum + 9 steel samples (zero warning)
strat_y = is_al * 2 + comp
# Collapse rare steel-fail (n=3) into steel group for clean 5-fold stratification without sklearn warning
strat_cv = np.where(is_al == 1, 2 + comp, 0)


# ---------------------------------------------------------------------------
# 2. Pure NumPy/SciPy Exact Cholesky Composite Universal Kriging GP Engine
# ---------------------------------------------------------------------------
def base_station_kernel(Z1: np.ndarray, Z2: np.ndarray, log_sf: float, log_ell: np.ndarray, kind: str = "matern52") -> np.ndarray:
    sf2 = np.exp(2.0 * log_sf)
    ell = np.exp(log_ell)
    diff = (Z1[:, None, :] - Z2[None, :, :]) / ell[None, None, :]
    r2 = np.sum(diff * diff, axis=-1)
    if kind == "rbf":
        return sf2 * np.exp(-0.5 * r2)
    r = np.sqrt(np.maximum(r2, 1e-18))
    if kind == "matern32":
        s3 = np.sqrt(3.0) * r
        return sf2 * (1.0 + s3) * np.exp(-s3)
    s5 = np.sqrt(5.0) * r
    return sf2 * (1.0 + s5 + (5.0 / 3.0) * r2) * np.exp(-s5)


def composite_kernel(
    Z1: np.ndarray,
    Z2: np.ndarray,
    log_sf: float,
    log_ell: np.ndarray,
    log_tau: float | None,
    s0: float,
    kind: str = "matern52",
) -> np.ndarray:
    K = base_station_kernel(Z1, Z2, log_sf, log_ell, kind)
    if log_tau is not None:
        tau2 = np.exp(2.0 * log_tau)
        K = K + (s0 * s0) + tau2 * (Z1 @ Z2.T)
    return K


class ExactCompositeGP:
    """
    Exact Cholesky GP supporting both:
      - Standard stationary ARD GP (use_linear_drift=False, for BlackBox-GP)
      - Composite Semi-Parametric Universal Kriging GP (use_linear_drift=True, for PI-GP):
        k(z, z') = s0^2 + tau^2 * (z . z') + sf^2 * k_Matern52_ARD(z, z'; ell)
    Exact 1-to-1 mathematical mirror of C# PhysicsInformedGaussianProcessService.
    """
    def __init__(
        self,
        kernel_kind: str = "matern52",
        isotropic: bool = False,
        use_linear_drift: bool = True,
        min_noise_floor: float = 0.005,
        n_restarts: int = 8,
        seed: int = 42,
    ):
        self.kernel_kind = kernel_kind
        self.isotropic = isotropic
        self.use_linear_drift = use_linear_drift
        self.min_noise_floor = min_noise_floor
        self.n_restarts = n_restarts
        self.seed = seed

    def fit(self, X: np.ndarray, y: np.ndarray):
        self.mu_x = X.mean(axis=0)
        raw_sd = X.std(axis=0)
        # Zero-variance dimensions (e.g. ln_r_e in steel-only OOD) stay 0 in training & do not pollute linear drift
        self.active_mask = raw_sd > 1e-8
        self.sd_x = np.where(self.active_mask, raw_sd, 1.0)
        Z = (X - self.mu_x) / self.sd_x
        self.Z_train = Z
        self.m0 = float(np.mean(y))
        y_c = y - self.m0
        y_std = max(float(np.std(y_c)), 1e-5)
        self.s0 = max(0.05 * y_std, 1e-4) if self.use_linear_drift else 0.0
        n, d = Z.shape

        n_ell = 1 if self.isotropic else d
        sn_lo = max(self.min_noise_floor, y_std * 0.015)
        sn_hi = max(sn_lo * 20.0, y_std * 1.2)
        bounds = [
            (np.log(max(y_std * 0.03, 1e-4)), np.log(max(y_std * 6.0, 0.5))),  # log_sf
            (np.log(sn_lo), np.log(sn_hi)),                                     # log_sn
        ]
        if self.use_linear_drift:
            bounds.append((np.log(max(y_std * 0.01, 1e-4)), np.log(max(y_std * 3.0, 0.5))))  # log_tau
        bounds += [(np.log(0.45), np.log(35.0))] * n_ell

        def unpack(theta):
            log_sf = theta[0]
            log_sn = theta[1]
            if self.use_linear_drift:
                log_tau = theta[2]
                ell_part = theta[3:]
            else:
                log_tau = None
                ell_part = theta[2:]
            log_ell = np.full(d, ell_part[0]) if self.isotropic else ell_part
            return log_sf, log_sn, log_tau, log_ell

        def neg_mll(theta):
            log_sf, log_sn, log_tau, log_ell = unpack(theta)
            K = composite_kernel(Z, Z, log_sf, log_ell, log_tau, self.s0, self.kernel_kind)
            sn2 = np.exp(2.0 * log_sn)
            K[np.diag_indices(n)] += sn2 + 1e-9
            try:
                L, lower = cho_factor(K, lower=True, check_finite=False)
            except np.linalg.LinAlgError:
                return 1e12
            alpha = cho_solve((L, lower), y_c, check_finite=False)
            logdet = 2.0 * np.sum(np.log(np.diag(L)))
            nll = 0.5 * float(y_c @ alpha) + 0.5 * logdet + 0.5 * n * np.log(2.0 * np.pi)
            # Mild MAP prior on ARD lengthscales to prevent overfitting on N ~ 50
            reg = 0.02 * float(np.sum((log_ell - np.log(3.0)) ** 2))
            return nll + reg

        rng = np.random.default_rng(self.seed)
        init_list = []
        for sf_m, sn_m, ell_0 in [(0.6, 0.08, 3.0), (0.3, 0.12, 2.0), (1.0, 0.05, 5.0)]:
            v = [np.log(max(y_std * sf_m, 2e-4)), np.log(max(sn_lo * 1.3, y_std * sn_m))]
            if self.use_linear_drift:
                v.append(np.log(max(y_std * 0.35, 2e-4)))
            v.extend([np.log(ell_0)] * n_ell)
            init_list.append(np.array(v))
        for _ in range(max(0, self.n_restarts - len(init_list))):
            init_list.append(np.array([rng.uniform(lo, hi) for (lo, hi) in bounds]))

        best_res = None
        for x0 in init_list:
            x0_clip = np.clip(x0, [b[0] for b in bounds], [b[1] for b in bounds])
            res = minimize(neg_mll, x0_clip, method="L-BFGS-B", bounds=bounds, options={"maxiter": 250})
            if best_res is None or res.fun < best_res.fun:
                best_res = res

        self.log_sf, self.log_sn, self.log_tau, self.log_ell = unpack(best_res.x)
        K = composite_kernel(Z, Z, self.log_sf, self.log_ell, self.log_tau, self.s0, self.kernel_kind)
        sn2 = np.exp(2.0 * self.log_sn)
        K[np.diag_indices(n)] += sn2 + 1e-9
        self.L, self.lower = cho_factor(K, lower=True, check_finite=False)
        self.alpha = cho_solve((self.L, self.lower), y_c, check_finite=False)
        self.mll = -float(best_res.fun)
        return self

    def predict(self, X_new: np.ndarray, include_noise: bool = True):
        Z_new = (X_new - self.mu_x) / self.sd_x
        K_s = composite_kernel(Z_new, self.Z_train, self.log_sf, self.log_ell, self.log_tau, self.s0, self.kernel_kind)
        mean = self.m0 + K_s @ self.alpha
        V = cho_solve((self.L, self.lower), K_s.T, check_finite=False)
        k_ss = np.exp(2.0 * self.log_sf)
        if self.log_tau is not None:
            k_ss = k_ss + (self.s0 * self.s0) + np.exp(2.0 * self.log_tau) * np.sum(Z_new * Z_new, axis=1)
        var_epistemic = np.maximum(1e-12, k_ss - np.sum(K_s * V.T, axis=1))
        var_total = var_epistemic + (np.exp(2.0 * self.log_sn) if include_noise else 0.0)
        return mean, np.sqrt(var_total), np.sqrt(var_epistemic)


# ---------------------------------------------------------------------------
# 3. Exact Out-of-Fold Current C# Physics+IDW Baseline
# ---------------------------------------------------------------------------
def predict_idw_oof(df_train: pd.DataFrame, df_test: pd.DataFrame, phys_col: str, actual_col: str) -> np.ndarray:
    preds = np.zeros(len(df_test))
    tr_rix = 0.5 * (df_train["r_ix_up"].to_numpy(float) + df_train["r_ix_lo"].to_numpy(float))
    tr_web = df_train["web_t"].to_numpy(float)
    tr_load = df_train["live_load_kg"].to_numpy(float)
    tr_wind = df_train["wind_pa"].to_numpy(float)
    tr_mat = df_train["truss_mat"].astype(str).to_numpy()
    tr_phys = df_train[phys_col].to_numpy(float)
    tr_act = df_train[actual_col].to_numpy(float)
    tr_ratio = np.clip(tr_act / np.maximum(tr_phys, 1e-6), 0.72, 1.38)

    te_rix = 0.5 * (df_test["r_ix_up"].to_numpy(float) + df_test["r_ix_lo"].to_numpy(float))
    te_web = df_test["web_t"].to_numpy(float)
    te_load = df_test["live_load_kg"].to_numpy(float)
    te_wind = df_test["wind_pa"].to_numpy(float)
    te_mat = df_test["truss_mat"].astype(str).to_numpy()
    te_phys = df_test[phys_col].to_numpy(float)

    for i in range(len(df_test)):
        d_ix = np.log(np.maximum(0.2, tr_rix) / np.maximum(0.2, te_rix[i]))
        d_web = (tr_web - te_web[i]) / 2.0
        d_load = (tr_load - te_load[i]) / 1000.0
        d_wind = (tr_wind - te_wind[i]) / 120.0
        d_mat = np.where(tr_mat == te_mat[i], 0.0, 0.7)
        dist_sq = 2.5 * d_ix**2 + 1.8 * d_web**2 + 1.4 * d_load**2 + 1.4 * d_wind**2 + 1.5 * d_mat**2
        mask = dist_sq <= 4.0
        if np.any(mask):
            idx = np.where(mask)[0]
            order = idx[np.argsort(dist_sq[idx])[:5]]
            w = 1.0 / (dist_sq[order] + 0.04)
            sum_w = float(np.sum(w))
            conf = sum_w / (sum_w + 0.35)
            bias = 1.0 + conf * (float(np.sum(w * tr_ratio[order])) / sum_w - 1.0)
            preds[i] = te_phys[i] * bias
        else:
            preds[i] = te_phys[i]
    return preds


def eval_metrics(y_true: np.ndarray, y_pred: np.ndarray, lo95=None, hi95=None, nll=None):
    err = y_pred - y_true
    ape = np.abs(err) / np.maximum(np.abs(y_true), 1e-9) * 100.0
    rmse = float(np.sqrt(np.mean(err ** 2)))
    mae = float(np.mean(np.abs(err)))
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    r2 = 1.0 - ss_res / max(ss_tot, 1e-12)
    out = dict(r2=r2, mape=float(np.mean(ape)), maxape=float(np.max(ape)), rmse=rmse, mae=mae, ape_arr=ape)
    if lo95 is not None and hi95 is not None:
        out["picp95"] = float(np.mean((y_true >= lo95) & (y_true <= hi95)) * 100.0)
        out["mpiw"] = float(np.mean(hi95 - lo95))
    else:
        out["picp95"] = np.nan
        out["mpiw"] = np.nan
    out["nll"] = float(nll) if nll is not None else np.nan
    return out


# ---------------------------------------------------------------------------
# 4. EXPERIMENT A: Stratified 5-Fold CV Across 5 Models x 5 Responses
# ---------------------------------------------------------------------------
skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=20261203)
folds = list(skf.split(X_raw, strat_cv))

MODELS = ["Physics-Only", "Physics+IDW", "BlackBox-RF", "BlackBox-GP", "PI-GP"]
oof_preds = {t[0]: {m: np.zeros(N) for m in MODELS} for t in TARGETS}
oof_std = {t[0]: {"BlackBox-GP": np.zeros(N), "PI-GP": np.zeros(N)} for t in TARGETS}
oof_lo95 = {t[0]: {"BlackBox-GP": np.zeros(N), "PI-GP": np.zeros(N)} for t in TARGETS}
oof_hi95 = {t[0]: {"BlackBox-GP": np.zeros(N), "PI-GP": np.zeros(N)} for t in TARGETS}
oof_ucb95 = {t[0]: {"BlackBox-GP": np.zeros(N), "PI-GP": np.zeros(N)} for t in TARGETS}
oof_lcb95 = {t[0]: {"BlackBox-GP": np.zeros(N), "PI-GP": np.zeros(N)} for t in TARGETS}
oof_nll = {t[0]: {"BlackBox-GP": [], "PI-GP": []} for t in TARGETS}

# Ablation inside PI-GP: Constant-Mean vs Composite Universal Kriging & Kernel Families
ABLATIONS = [
    ("Constant-Mean ARD Matérn-5/2", "matern52", False, False),
    ("UK + Isotropic RBF", "rbf", True, True),
    ("UK + ARD RBF", "rbf", False, True),
    ("UK + ARD Matérn-3/2", "matern32", False, True),
    ("UK + ARD Matérn-5/2 (PI-GP Ours)", "matern52", False, True),
]
ablation_oof = {t[0]: {a[0]: np.zeros(N) for a in ABLATIONS} for t in TARGETS}

print("\n[EXP-A] Running Stratified 5-Fold Cross-Validation (5 Models x 5 Responses + Kernel/Mean Ablation)...")
for t_key, t_zh, t_unit, leg_phys_col, st_phys_col, act_col, sn_floor in TARGETS:
    y_all = df[act_col].to_numpy(float)
    p_leg = df[leg_phys_col].to_numpy(float)
    p_st = df[st_phys_col].to_numpy(float)
    r_log_all = np.log(y_all / np.maximum(p_st, 1e-9))

    oof_preds[t_key]["Physics-Only"] = p_leg.copy()

    for f_idx, (tr, te) in enumerate(folds):
        # M2: Legacy Physics+IDW (exact pre-Step-2 system)
        oof_preds[t_key]["Physics+IDW"][te] = predict_idw_oof(df.iloc[tr], df.iloc[te], leg_phys_col, act_col)

        # M3: BlackBox-RF (same 11-D Steiner features)
        rf = RandomForestRegressor(n_estimators=300, min_samples_leaf=2, random_state=2026 + f_idx)
        rf.fit(X_raw[tr], y_all[tr])
        oof_preds[t_key]["BlackBox-RF"][te] = rf.predict(X_raw[te])

        # M4: BlackBox-GP (same 11-D Steiner features, standard stationary ARD Matérn-5/2 directly on y)
        bg = ExactCompositeGP("matern52", isotropic=False, use_linear_drift=False, min_noise_floor=float(np.std(y_all[tr]) * 0.008), n_restarts=8, seed=100 + f_idx)
        bg.fit(X_raw[tr], y_all[tr])
        b_mu, b_sd, _ = bg.predict(X_raw[te], include_noise=True)
        oof_preds[t_key]["BlackBox-GP"][te] = b_mu
        oof_std[t_key]["BlackBox-GP"][te] = b_sd
        oof_lo95[t_key]["BlackBox-GP"][te] = b_mu - 1.96 * b_sd
        oof_hi95[t_key]["BlackBox-GP"][te] = b_mu + 1.96 * b_sd
        oof_ucb95[t_key]["BlackBox-GP"][te] = b_mu + 1.64485 * b_sd
        oof_lcb95[t_key]["BlackBox-GP"][te] = b_mu - 1.64485 * b_sd
        oof_nll[t_key]["BlackBox-GP"].extend(
            (0.5 * np.log(2.0 * np.pi * b_sd**2) + 0.5 * ((y_all[te] - b_mu) / b_sd) ** 2).tolist()
        )

        # M5: PI-GP (Steiner Mechanics Prior + Composite Universal Kriging Log-Residual ARD Matérn-5/2)
        pg = ExactCompositeGP("matern52", isotropic=False, use_linear_drift=True, min_noise_floor=sn_floor, n_restarts=10, seed=200 + f_idx)
        pg.fit(X_raw[tr], r_log_all[tr])
        r_mu, r_sd, _ = pg.predict(X_raw[te], include_noise=True)
        y_hat = p_st[te] * np.exp(r_mu)
        lo95 = p_st[te] * np.exp(r_mu - 1.96 * r_sd)
        hi95 = p_st[te] * np.exp(r_mu + 1.96 * r_sd)
        ucb95 = p_st[te] * np.exp(r_mu + 1.64485 * r_sd)
        lcb95 = p_st[te] * np.exp(r_mu - 1.64485 * r_sd)
        y_sd = y_hat * np.sqrt(np.exp(r_sd**2) - 1.0)
        oof_preds[t_key]["PI-GP"][te] = y_hat
        oof_std[t_key]["PI-GP"][te] = y_sd
        oof_lo95[t_key]["PI-GP"][te] = lo95
        oof_hi95[t_key]["PI-GP"][te] = hi95
        oof_ucb95[t_key]["PI-GP"][te] = ucb95
        oof_lcb95[t_key]["PI-GP"][te] = lcb95
        nll_vals = 0.5 * np.log(2.0 * np.pi * r_sd**2) + 0.5 * ((r_log_all[te] - r_mu) / r_sd) ** 2 + np.log(y_all[te])
        oof_nll[t_key]["PI-GP"].extend(nll_vals.tolist())
        ablation_oof[t_key]["UK + ARD Matérn-5/2 (PI-GP Ours)"][te] = y_hat

        # Ablation variants
        for a_name, k_kind, k_iso, u_lin in ABLATIONS[:-1]:
            ag = ExactCompositeGP(k_kind, isotropic=k_iso, use_linear_drift=u_lin, min_noise_floor=sn_floor, n_restarts=6, seed=300 + f_idx)
            ag.fit(X_raw[tr], r_log_all[tr])
            ar_mu, _, _ = ag.predict(X_raw[te], include_noise=True)
            ablation_oof[t_key][a_name][te] = p_st[te] * np.exp(ar_mu)

# Collect CV Summary Table + Paired Wilcoxon Tests
cv_rows = []
wilcoxon_rows = []
for t_key, t_zh, t_unit, _, _, act_col, _ in TARGETS:
    y_true = df[act_col].to_numpy(float)
    ape_by_m = {}
    for m in MODELS:
        lo = oof_lo95[t_key][m] if m in oof_lo95[t_key] else None
        hi = oof_hi95[t_key][m] if m in oof_hi95[t_key] else None
        nll_val = float(np.mean(oof_nll[t_key][m])) if m in oof_nll[t_key] else None
        met = eval_metrics(y_true, oof_preds[t_key][m], lo, hi, nll_val)
        ape_by_m[m] = met["ape_arr"]
        cv_rows.append(dict(
            target=t_key, target_zh=t_zh, unit=t_unit, model=m,
            r2=met["r2"], mape=met["mape"], maxape=met["maxape"],
            rmse=met["rmse"], mae=met["mae"], picp95=met["picp95"],
            mpiw=met["mpiw"], nll=met["nll"]
        ))
    for comp_m in ["Physics-Only", "Physics+IDW", "BlackBox-RF", "BlackBox-GP"]:
        diff = ape_by_m[comp_m] - ape_by_m["PI-GP"]
        stat, pval = wilcoxon(diff, alternative="greater") if np.any(np.abs(diff) > 1e-12) else (0.0, 1.0)
        wilcoxon_rows.append(dict(
            target=t_key, target_zh=t_zh, baseline=comp_m,
            baseline_mape=float(np.mean(ape_by_m[comp_m])),
            pigr_mape=float(np.mean(ape_by_m["PI-GP"])),
            rel_reduction_pct=(float(np.mean(ape_by_m[comp_m])) - float(np.mean(ape_by_m["PI-GP"]))) / max(float(np.mean(ape_by_m[comp_m])), 1e-9) * 100.0,
            p_value=float(pval),
        ))

cv_df = pd.DataFrame(cv_rows)
wil_df = pd.DataFrame(wilcoxon_rows)
cv_df.to_csv(BENCH_DIR / "cv5_model_comparison.csv", index=False, encoding="utf-8-sig")
wil_df.to_csv(BENCH_DIR / "cv5_wilcoxon_tests.csv", index=False, encoding="utf-8-sig")

print("\n=== 5-FOLD CV SUMMARY (ALL 5 RESPONSES) ===")
print(cv_df[["target", "model", "r2", "mape", "maxape", "rmse", "picp95", "nll"]].to_string(index=False))

# ---------------------------------------------------------------------------
# 5. EXPERIMENT B: Small-Sample Learning Curve (N_train = 12, 20, 30, 40, 52)
# ---------------------------------------------------------------------------
print("\n[EXP-B] Running Small-Sample Learning Curve (5 repeated stratified splits)...")
train_sizes = [12, 20, 30, 40, 52]
lc_rows = []
for n_tr in train_sizes:
    sss = StratifiedShuffleSplit(n_splits=5, train_size=n_tr, test_size=N - n_tr, random_state=2026 + n_tr)
    for t_key in ["lc2_stress", "lc2_defl", "modal_f1"]:
        _, _, _, leg_phys_col, st_phys_col, act_col, sn_floor = [t for t in TARGETS if t[0] == t_key][0]
        y_all = df[act_col].to_numpy(float)
        p_st = df[st_phys_col].to_numpy(float)
        r_log = np.log(y_all / np.maximum(p_st, 1e-9))
        scores = {m: [] for m in ["Physics+IDW", "BlackBox-RF", "BlackBox-GP", "PI-GP"]}
        for s_idx, (tr, te) in enumerate(sss.split(X_raw, strat_cv)):
            pr = predict_idw_oof(df.iloc[tr], df.iloc[te], leg_phys_col, act_col)
            scores["Physics+IDW"].append(float(np.mean(np.abs(pr - y_all[te]) / y_all[te] * 100.0)))
            rf = RandomForestRegressor(n_estimators=200, min_samples_leaf=2, random_state=500 + s_idx)
            rf.fit(X_raw[tr], y_all[tr])
            pr = rf.predict(X_raw[te])
            scores["BlackBox-RF"].append(float(np.mean(np.abs(pr - y_all[te]) / y_all[te] * 100.0)))
            bg = ExactCompositeGP("matern52", False, False, float(np.std(y_all[tr]) * 0.008), n_restarts=5, seed=600 + s_idx).fit(X_raw[tr], y_all[tr])
            pr, _, _ = bg.predict(X_raw[te])
            scores["BlackBox-GP"].append(float(np.mean(np.abs(pr - y_all[te]) / y_all[te] * 100.0)))
            pg = ExactCompositeGP("matern52", False, True, sn_floor, n_restarts=6, seed=700 + s_idx).fit(X_raw[tr], r_log[tr])
            rmu, _, _ = pg.predict(X_raw[te])
            pr = p_st[te] * np.exp(rmu)
            scores["PI-GP"].append(float(np.mean(np.abs(pr - y_all[te]) / y_all[te] * 100.0)))
        for m, vals in scores.items():
            lc_rows.append(dict(n_train=n_tr, target=t_key, model=m, mape_mean=float(np.mean(vals)), mape_std=float(np.std(vals))))

lc_df = pd.DataFrame(lc_rows)
lc_df.to_csv(BENCH_DIR / "learning_curve_results.csv", index=False, encoding="utf-8-sig")

# ---------------------------------------------------------------------------
# 6. EXPERIMENT C: Out-of-Distribution Material-Family Extrapolation Stress Test
# ---------------------------------------------------------------------------
print("\n[EXP-C] Running Out-of-Distribution Material-Family Extrapolation Stress Test...")
extrap_scenarios = [
    ("钢系训练 → 零样本外推全铝桁架 (6061/6082)", df["truss_mat"].str.startswith(("6061", "6082")).to_numpy()),
    ("留一材质外推: 零样本预测 6082-T6", (df["truss_mat"] == "6082-T6").to_numpy()),
    ("留一材质外推: 零样本预测 Q390B高强钢", (df["truss_mat"] == "Q390B").to_numpy()),
]
extrap_rows = []
for sc_name, te_mask in extrap_scenarios:
    tr = np.where(~te_mask)[0]
    te = np.where(te_mask)[0]
    for t_key in ["mass", "lc2_stress", "lc2_defl", "modal_f1"]:
        _, _, _, leg_phys_col, st_phys_col, act_col, sn_floor = [t for t in TARGETS if t[0] == t_key][0]
        y_all = df[act_col].to_numpy(float)
        p_leg = df[leg_phys_col].to_numpy(float)
        p_st = df[st_phys_col].to_numpy(float)
        r_log = np.log(y_all / np.maximum(p_st, 1e-9))

        rf = RandomForestRegressor(n_estimators=300, min_samples_leaf=2, random_state=900).fit(X_raw[tr], y_all[tr])
        rf_p = rf.predict(X_raw[te])
        bg = ExactCompositeGP("matern52", False, False, float(np.std(y_all[tr]) * 0.008), n_restarts=8, seed=901).fit(X_raw[tr], y_all[tr])
        bg_p, bg_sd, _ = bg.predict(X_raw[te])
        pg = ExactCompositeGP("matern52", False, True, sn_floor, n_restarts=10, seed=902).fit(X_raw[tr], r_log[tr])
        rmu, rsd, _ = pg.predict(X_raw[te])
        pg_p = p_st[te] * np.exp(rmu)
        pg_lo = p_st[te] * np.exp(rmu - 1.96 * rsd)
        pg_hi = p_st[te] * np.exp(rmu + 1.96 * rsd)

        for m, pred, cov in [
            ("Physics-Only", p_leg[te], np.nan),
            ("BlackBox-RF", rf_p, np.nan),
            ("BlackBox-GP", bg_p, float(np.mean((y_all[te] >= bg_p - 1.96 * bg_sd) & (y_all[te] <= bg_p + 1.96 * bg_sd)) * 100.0)),
            ("PI-GP", pg_p, float(np.mean((y_all[te] >= pg_lo) & (y_all[te] <= pg_hi)) * 100.0)),
        ]:
            mape = float(np.mean(np.abs(pred - y_all[te]) / y_all[te] * 100.0))
            extrap_rows.append(dict(scenario=sc_name, n_test=len(te), target=t_key, model=m, mape=mape, picp95=cov))

extrap_df = pd.DataFrame(extrap_rows)
extrap_df.to_csv(BENCH_DIR / "ood_material_extrapolation.csv", index=False, encoding="utf-8-sig")

# ---------------------------------------------------------------------------
# 7. EXPERIMENT D: Chance-Constrained Compliance Screening Audit (OOF N=65)
#    Reconciled 100% with Ch. 3.4 whole-vehicle ground truth (47 PASS / 18 FAIL):
#    15 main-truss deflection/stress failures + 3 deterministic 3003 Al plate LC7 failures.
# ---------------------------------------------------------------------------
allow_s = df["allow_b_mpa"].to_numpy(float)
allow_u = df["allow_defl_mm"].to_numpy(float)
walkway_ok = df["walkway_pred_passed"].to_numpy(int) == 1
true_safe = df["compliance_passed"].to_numpy(int) == 1

def screen_audit(name: str, pred_safe: np.ndarray):
    n_true_unsafe = int(np.sum(~true_safe))
    n_true_safe = int(np.sum(true_safe))
    false_safe = int(np.sum(pred_safe & (~true_safe)))
    false_alarm = int(np.sum((~pred_safe) & true_safe))
    acc = float(np.mean(pred_safe == true_safe) * 100.0)
    fsr = false_safe / max(n_true_unsafe, 1) * 100.0
    recall_safe = int(np.sum(pred_safe & true_safe)) / max(n_true_safe, 1) * 100.0
    return dict(strategy=name, acc_pct=acc, false_safe_cnt=false_safe, false_safe_rate_pct=fsr, false_alarm_cnt=false_alarm, safe_recall_pct=recall_safe)

cc_rows = [
    screen_audit("M1 纯解析名义初筛 (+LC7走道板判据)", (oof_preds["lc2_stress"]["Physics-Only"] <= allow_s) & (oof_preds["lc2_defl"]["Physics-Only"] <= allow_u) & walkway_ok),
    screen_audit("M2 现行 IDW 名义初筛 (+LC7走道板判据)", (oof_preds["lc2_stress"]["Physics+IDW"] <= allow_s) & (oof_preds["lc2_defl"]["Physics+IDW"] <= allow_u) & walkway_ok),
    screen_audit("M2 现行 IDW + 固定91%/94%裕度 (+LC7)", (oof_preds["lc2_stress"]["Physics+IDW"] <= 0.94 * allow_s) & (oof_preds["lc2_defl"]["Physics+IDW"] <= 0.91 * allow_u) & walkway_ok),
    screen_audit("M4 BlackBox-GP 95% UCB (+LC7)", (oof_ucb95["lc2_stress"]["BlackBox-GP"] <= allow_s) & (oof_ucb95["lc2_defl"]["BlackBox-GP"] <= allow_u) & walkway_ok),
    screen_audit("M5 PI-GP 名义均值初筛 (+LC7走道板判据)", (oof_preds["lc2_stress"]["PI-GP"] <= allow_s) & (oof_preds["lc2_defl"]["PI-GP"] <= allow_u) & walkway_ok),
    screen_audit("M5 PI-GP 95% 机会约束上界 (UCB + LC7)", (oof_ucb95["lc2_stress"]["PI-GP"] <= allow_s) & (oof_ucb95["lc2_defl"]["PI-GP"] <= allow_u) & walkway_ok),
]
cc_df = pd.DataFrame(cc_rows)
cc_df.to_csv(BENCH_DIR / "chance_constrained_audit.csv", index=False, encoding="utf-8-sig")
print("\n=== CHANCE-CONSTRAINED COMPLIANCE AUDIT (OOF N=65) ===")
print(cc_df.to_string(index=False))

# ---------------------------------------------------------------------------
# 8. FIT FINAL FULL-DATASET (N=65) PI-GP HYPERPARAMETERS FOR C# PRODUCTION
# ---------------------------------------------------------------------------
print("\n[DEPLOY] Fitting final N=65 PI-GP hyperparameters for native C# deployment...")
hyper_payload = {
    "version": "2.0",
    "model_type": "PhysicsInformedCompositeUniversalKrigingArdMatern52GP",
    "trained_sample_count": int(N),
    "feature_names": FEATURE_NAMES,
    "z_95_one_sided": 1.6448536269514722,
    "z_95_two_sided": 1.959963984540054,
    "targets": {},
}

ref_parity = pd.DataFrame({"id": df["id"], "case_label": df["case_label"]})
ard_weights = {}

for t_key, t_zh, t_unit, _, st_phys_col, act_col, sn_floor in TARGETS:
    y_all = df[act_col].to_numpy(float)
    p_all = df[st_phys_col].to_numpy(float)
    r_log = np.log(y_all / np.maximum(p_all, 1e-9))

    gp_full = ExactCompositeGP("matern52", isotropic=False, use_linear_drift=True, min_noise_floor=sn_floor, n_restarts=14, seed=20261203).fit(X_raw, r_log)
    r_mu, r_sd, _ = gp_full.predict(X_raw, include_noise=True)
    y_hat = p_all * np.exp(r_mu)
    y_ucb95 = p_all * np.exp(r_mu + 1.6448536269514722 * r_sd)

    ref_parity[f"{t_key}_pred"] = y_hat
    ref_parity[f"{t_key}_r_sd"] = r_sd
    ref_parity[f"{t_key}_ucb95"] = y_ucb95

    ell = np.exp(gp_full.log_ell)
    inv_ell = 1.0 / ell
    ard_weights[t_key] = inv_ell / np.sum(inv_ell) * 100.0

    # Analytic GP Leave-One-Out CV check
    K_inv = cho_solve((gp_full.L, gp_full.lower), np.eye(N), check_finite=False)
    loo_r_mu = r_log - gp_full.alpha / np.diag(K_inv)
    loo_r_sd = np.sqrt(1.0 / np.diag(K_inv))
    loo_y_hat = p_all * np.exp(loo_r_mu)
    loo_mape = float(np.mean(np.abs(loo_y_hat - y_all) / y_all * 100.0))
    loo_picp = float(np.mean((r_log >= loo_r_mu - 1.96 * loo_r_sd) & (r_log <= loo_r_mu + 1.96 * loo_r_sd)) * 100.0)

    hyper_payload["targets"][t_key] = {
        "m0": float(gp_full.m0),
        "bias_std": float(gp_full.s0),
        "linear_drift_std": float(np.exp(gp_full.log_tau)),
        "signal_std": float(np.exp(gp_full.log_sf)),
        "noise_std": float(np.exp(gp_full.log_sn)),
        "lengthscales": [float(v) for v in ell],
        "feature_mean": [float(v) for v in gp_full.mu_x],
        "feature_std": [float(v) for v in gp_full.sd_x],
        "mll": float(gp_full.mll),
        "loo_mape_pct": loo_mape,
        "loo_picp95_pct": loo_picp,
    }
    print(f"  [{t_key:10s}] tau={np.exp(gp_full.log_tau):.4f}, sf={np.exp(gp_full.log_sf):.4f}, sn={np.exp(gp_full.log_sn):.4f}, LOO-MAPE={loo_mape:.2f}%, LOO-PICP95={loo_picp:.1f}%")

(BENCH_DIR / "pigr_surrogate_hyperparams.json").write_text(
    json.dumps(hyper_payload, indent=2, ensure_ascii=False), encoding="utf-8"
)
ref_parity.to_csv(BENCH_DIR / "pigr_reference_65_parity.csv", index=False, encoding="utf-8-sig")

# ---------------------------------------------------------------------------
# 9. WRITE COMPREHENSIVE SECTION 3.5 MARKDOWN REPORT
# ---------------------------------------------------------------------------
md = [
    "# 第 3.5 节：物理引导灰箱泛克里金高斯过程残差代理模型（PI-GP）与机会约束基准评测报告",
    "",
    f"- **基准数据集**：`golden_4d_fea_samples.csv`（$N = {N}$ 组 100% 同模板 ANSYS 18.0 四维实算真值，分层 5 折交叉验证，零数据泄漏）",
    "- **灰箱建模公式（Rasmussen & Williams 复合泛克里金）**：基于空间桁架平行移轴定理构建 11 维无量纲物理特征 $\\mathbf{z}$（含上下弦杆截面积比、局部强/弱轴惯性矩比、弹性模量比、腹杆/端塔/走道板与活载风压比），对对数物理残差 $r(\\mathbf{x}) = \\ln(y/y_{\\mathrm{phys}})$ 施加半参数复合核 $k_{\\mathrm{PI}}(\\mathbf{z},\\mathbf{z}') = \\sigma_0^2 + \\tau^2\\mathbf{z}^T\\mathbf{z}' + \\sigma_f^2 k_{\\mathrm{Mat\\acute{e}rn\\text{-}5/2}}^{\\mathrm{ARD}}(\\mathbf{z},\\mathbf{z}') + \\sigma_n^2\\delta_{ij}$，以线性物理漂移核吸收力学公式系统性标度偏差，以 ARD Matérn-5/2 核捕捉三维梁-壳局部非线性交互，并同步输出 95% 机会约束置信上界 $\\hat{y}_{\\mathrm{UCB},95\\%} = y_{\\mathrm{phys}}\\exp(\\mu_r + 1.645\\,\\sigma_r)$。",
    "",
    "## 1. 五模型 5 折交叉验证精度与不确定度量化对比（统一 11 维物理特征，公平对照）",
    "",
    "| 力学响应 | 模型 | $R^2$ | MAPE (%) | MaxAPE (%) | RMSE | PICP-95% | NLL |",
    "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
]
for _, r in cv_df.iterrows():
    picp_s = f"{r['picp95']:.1f}%" if pd.notna(r["picp95"]) else "—"
    nll_s = f"{r['nll']:.3f}" if pd.notna(r["nll"]) else "—"
    bold = "**" if r["model"] == "PI-GP" else ""
    md.append(
        f"| {r['target_zh']} ({r['unit']}) | {bold}{r['model']}{bold} | {bold}{r['r2']:.4f}{bold} | "
        f"{bold}{r['mape']:.2f}%{bold} | {r['maxape']:.2f}% | {r['rmse']:.3f} | {picp_s} | {nll_s} |"
    )

md += [
    "",
    "## 2. 配对 Wilcoxon 符号秩检验（PI-GP vs 各对比基线，单侧 $H_1: \\mathrm{APE}_{\\mathrm{base}} > \\mathrm{APE}_{\\mathrm{PI\\text{-}GP}}$）",
    "",
    "| 力学响应 | 对比基线 | 基线 MAPE | PI-GP MAPE | 误差相对降幅 | Wilcoxon $p$-value | 显著性 |",
    "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
]
for _, r in wil_df.iterrows():
    sig = "*** (p<0.001)" if r["p_value"] < 0.001 else ("** (p<0.01)" if r["p_value"] < 0.01 else ("* (p<0.05)" if r["p_value"] < 0.05 else "n.s."))
    md.append(
        f"| {r['target_zh']} | {r['baseline']} | {r['baseline_mape']:.2f}% | **{r['pigr_mape']:.2f}%** | {r['rel_reduction_pct']:+.1f}% | {r['p_value']:.4e} | {sig} |"
    )

md += [
    "",
    "## 3. 均值漂移核与核函数消融实验（5 折交叉验证 MAPE %）",
    "",
    "| 消融配置 | 悬吊质量 | LC2 应力 | LC2 挠度 | 预应力 $f_1$ | LC5 活载挠度 | 平均 MAPE |",
    "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
]
for a_name, _, _, _ in ABLATIONS:
    vals = []
    for t_key, _, _, _, _, act_col, _ in TARGETS:
        yt = df[act_col].to_numpy(float)
        yp = ablation_oof[t_key][a_name]
        vals.append(float(np.mean(np.abs(yp - yt) / yt * 100.0)))
    md.append(f"| {a_name} | {vals[0]:.2f}% | {vals[1]:.2f}% | {vals[2]:.2f}% | {vals[3]:.2f}% | {vals[4]:.2f}% | **{np.mean(vals):.2f}%** |")

md += [
    "",
    "## 4. 跨材质域外外推压力测试（验证物理先验对未知材料体系的零样本泛化优势）",
    "",
    "| 域外外推场景 ($N_{\\mathrm{test}}$) | 响应 | Physics-Only | BlackBox-RF | BlackBox-GP (PICP-95%) | **PI-GP (PICP-95%)** |",
    "| :--- | :---: | :---: | :---: | :---: | :---: |",
]
for sc_name, _ in extrap_scenarios:
    sub = extrap_df[extrap_df["scenario"] == sc_name]
    nt = int(sub["n_test"].iloc[0])
    for tk in ["lc2_stress", "lc2_defl", "modal_f1"]:
        s2 = sub[sub["target"] == tk].set_index("model")
        md.append(
            f"| {sc_name} ({nt}) | `{tk}` | {s2.loc['Physics-Only','mape']:.2f}% | {s2.loc['BlackBox-RF','mape']:.2f}% | "
            f"{s2.loc['BlackBox-GP','mape']:.2f}% ({s2.loc['BlackBox-GP','picp95']:.0f}%) | "
            f"**{s2.loc['PI-GP','mape']:.2f}% ({s2.loc['PI-GP','picp95']:.0f}%)** |"
        )

md += [
    "",
    "## 5. 机会约束合规初筛可靠性审计（5 折折外 $N = 65$，全车 47 合规 / 18 越界口径与第 3.4 节严格一致）",
    "",
    "| 决策筛查策略 | 总判定准确率 | 危险漏报越界数 (False-Safe) | 漏报率 (%) | 过度保守误杀数 | 真可行域召回率 (%) |",
    "| :--- | :---: | :---: | :---: | :---: | :---: |",
]
for _, r in cc_df.iterrows():
    md.append(
        f"| {r['strategy']} | {r['acc_pct']:.1f}% | **{int(r['false_safe_cnt'])}** | {r['false_safe_rate_pct']:.1f}% | {int(r['false_alarm_cnt'])} | {r['safe_recall_pct']:.1f}% |"
    )
md += [
    "",
    "> 注：本表真值采用与第 3.4 节完全一致的全车规范合规真值（`47` 合规 / `18` 越界：含 `15` 组主桁架挠度/应力越界与 `3` 组 `3003` 铝走道板 LC7 踩踏应力越界）；所有筛查策略均同步联动零耗时确定性走道板踩踏校核（`WalkwayPlateMechanicsService`），该判据精确拦截全部 `3/3` 组 `3003` 铝板越界样本，表内差异完全反映主桁架代理模型的越界漏报与误杀性能。",
]

(BENCH_DIR / "ch3_5_surrogate_benchmark_report.md").write_text("\n".join(md), encoding="utf-8-sig")

# ---------------------------------------------------------------------------
# 10. PUBLICATION-GRADE FIGURES (300 DPI PNG + Vector SVG)
# ---------------------------------------------------------------------------
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["axes.edgecolor"] = "#334155"
plt.rcParams["axes.linewidth"] = 0.9

C_BLUE = "#0F4C81"
C_TEAL = "#0E7490"
C_AMBER = "#B45309"
C_RED = "#DC2626"
C_GREEN = "#15803D"

# === FIGURE 3-6: 2x2 Out-of-Fold Parity Plots with 95% Predictive Error Bars ===
fig, axes = plt.subplots(2, 2, figsize=(11.8, 9.6), dpi=300)
fig.patch.set_facecolor("white")
core4 = TARGETS[:4]
panel_tags = ["(a)", "(b)", "(c)", "(d)"]

for ax, (t_key, t_zh, t_unit, _, _, act_col, _), ptag in zip(axes.flat, core4, panel_tags):
    yt = df[act_col].to_numpy(float)
    yp_phys = oof_preds[t_key]["Physics-Only"]
    yp_gp = oof_preds[t_key]["PI-GP"]
    lo = oof_lo95[t_key]["PI-GP"]
    hi = oof_hi95[t_key]["PI-GP"]

    vmin = min(yt.min(), yp_phys.min(), yp_gp.min()) * 0.93
    vmax = max(yt.max(), yp_phys.max(), yp_gp.max()) * 1.06
    grid = np.linspace(vmin, vmax, 100)

    ax.fill_between(grid, grid * 0.95, grid * 1.05, color="#EFF6FF", alpha=0.90, zorder=0, label="±5% 误差带")
    ax.plot(grid, grid, "--", color="#334155", linewidth=1.1, zorder=1, label="理想对角线 y = x")
    ax.scatter(yt, yp_phys, s=28, marker="^", facecolors="none", edgecolors="#94A3B8", linewidths=0.95, alpha=0.85, zorder=2, label="纯物理先验 (Physics-Only)")
    yerr_lo = np.maximum(0.0, yp_gp - lo)
    yerr_hi = np.maximum(0.0, hi - yp_gp)
    ax.errorbar(
        yt, yp_gp, yerr=[yerr_lo, yerr_hi], fmt="o", markersize=4.6,
        color=C_BLUE, ecolor="#93C5FD", elinewidth=1.0, capsize=2.0, alpha=0.92, zorder=3,
        label="PI-GP 5折预测 ± 95% CI"
    )

    row_gp = cv_df[(cv_df["target"] == t_key) & (cv_df["model"] == "PI-GP")].iloc[0]
    row_ph = cv_df[(cv_df["target"] == t_key) & (cv_df["model"] == "Physics-Only")].iloc[0]
    info_txt = (
        f"PI-GP (5折折外):\n"
        f"R² = {row_gp['r2']:.4f}\n"
        f"MAPE = {row_gp['mape']:.2f}% (先验 {row_ph['mape']:.2f}%)\n"
        f"PICP-95% = {row_gp['picp95']:.1f}%"
    )
    ax.text(
        0.04, 0.95, info_txt, transform=ax.transAxes, va="top", ha="left", fontsize=8.3, color="#0F172A",
        bbox=dict(boxstyle="round,pad=0.38", facecolor="white", edgecolor="#93C5FD", alpha=0.94, lw=0.95)
    )
    ax.set_xlim(vmin, vmax)
    ax.set_ylim(vmin, vmax)
    ax.set_xlabel(f"ANSYS 18.0 真实值 ({t_unit})", fontsize=9.5, fontweight="bold", color="#0F172A")
    ax.set_ylabel(f"代理模型折外预测值 ({t_unit})", fontsize=9.5, fontweight="bold", color="#0F172A")
    ax.set_title(f"{ptag} {t_zh}", fontsize=10.6, fontweight="bold", color="#0F172A", pad=8)
    ax.grid(True, linestyle=":", alpha=0.55, color="#CBD5E1")
    ax.legend(loc="lower right", fontsize=7.8, frameon=True, facecolor="white", edgecolor="#E2E8F0")

plt.tight_layout(pad=1.5)
fig.savefig(BENCH_DIR / "fig3_6_surrogate_5fold_parity.png", dpi=300, bbox_inches="tight")
fig.savefig(BENCH_DIR / "fig3_6_surrogate_5fold_parity.svg", bbox_inches="tight")
plt.close(fig)

# === FIGURE 3-7: (a) 5-Model CV MAPE Grouped Bar Chart & (b) Small-Sample Learning Curve ===
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.0, 5.0), dpi=300, gridspec_kw={"width_ratios": [1.18, 1.0]})
fig.patch.set_facecolor("white")

resp_keys = ["mass", "lc2_stress", "lc2_defl", "modal_f1"]
resp_labels = ["悬吊质量\nMass", "LC2 主梁应力\nStress", "LC2 悬臂挠度\nDeflection", "一阶频率\nModal f1"]
x = np.arange(len(resp_keys))
w = 0.155
m_colors = ["#94A3B8", "#64748B", "#D97706", "#0E7490", "#0F4C81"]
m_edges = ["#475569", "#334155", "#92400E", "#164E63", "#082F49"]

for idx, m in enumerate(MODELS):
    vals = [cv_df[(cv_df["target"] == rk) & (cv_df["model"] == m)]["mape"].iloc[0] for rk in resp_keys]
    offset = (idx - 2.0) * w
    bars = ax1.bar(x + offset, vals, width=w * 0.92, color=m_colors[idx], edgecolor=m_edges[idx], lw=0.7, alpha=0.92, label=m, zorder=2)
    if m == "PI-GP":
        for b, v in zip(bars, vals):
            ax1.text(b.get_x() + 0.01, v + 0.20, f"{v:.2f}%", ha="left", va="bottom", fontsize=7.8, color="#0F4C81", fontweight="bold")

ax1.set_xticks(x)
ax1.set_xticklabels(resp_labels, fontsize=9.0, color="#0F172A", fontweight="bold")
ax1.set_xlim(-0.55, 3.68)
ax1.set_ylabel("5 折交叉验证 MAPE (%)", fontsize=9.8, fontweight="bold", color="#0F172A")
ax1.set_ylim(0, max(cv_df[cv_df["target"].isin(resp_keys)]["mape"]) * 1.24)
ax1.grid(True, axis="y", linestyle=":", alpha=0.55, color="#CBD5E1")
ax1.set_title("(a) 五类代理模型 5 折交叉验证误差对比（越低越优）", fontsize=10.5, fontweight="bold", color="#0F172A", pad=10)
ax1.legend(loc="upper left", fontsize=8.0, frameon=True, facecolor="white", edgecolor="#E2E8F0", ncol=2)

# Panel (b): Small-Sample Learning Curve on LC2 Deflection
lc_sub = lc_df[lc_df["target"] == "lc2_defl"]
lc_styles = [
    ("Physics+IDW", "-^", "#64748B"),
    ("BlackBox-RF", "-s", "#D97706"),
    ("BlackBox-GP", "-D", "#0E7490"),
    ("PI-GP", "-o", "#0F4C81"),
]
for m, fmt, col in lc_styles:
    s = lc_sub[lc_sub["model"] == m].sort_values("n_train")
    lw = 2.4 if m == "PI-GP" else 1.7
    ax2.plot(s["n_train"], s["mape_mean"], fmt, color=col, linewidth=lw, markersize=6.0, label=m, zorder=4 if m == "PI-GP" else 3)
    ax2.fill_between(s["n_train"], np.maximum(0.0, s["mape_mean"] - s["mape_std"]), s["mape_mean"] + s["mape_std"], color=col, alpha=0.12, zorder=2)

pg_12 = lc_sub[(lc_sub["model"] == "PI-GP") & (lc_sub["n_train"] == 12)]["mape_mean"].iloc[0]
pg_52 = lc_sub[(lc_sub["model"] == "PI-GP") & (lc_sub["n_train"] == 52)]["mape_mean"].iloc[0]
ax2.annotate(f"PI-GP: {pg_12:.2f}%", (12, pg_12), xytext=(6, -18), textcoords="offset points", fontsize=8.2, color="#0F4C81", fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="none", alpha=0.82))
ax2.annotate(f"PI-GP: {pg_52:.2f}%", (52, pg_52), xytext=(-76, 15), textcoords="offset points", fontsize=8.2, color="#0F4C81", fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="none", alpha=0.85),
             arrowprops=dict(arrowstyle="->", color="#0F4C81", lw=0.85))

ax2.set_xticks(train_sizes)
ax2.set_xlabel("训练样本规模 $N_{\\mathrm{train}}$ (组真实 ANSYS 样本)", fontsize=9.6, fontweight="bold", color="#0F172A")
ax2.set_ylabel("LC2 悬臂挠度折外测试 MAPE (%)", fontsize=9.6, fontweight="bold", color="#0F172A")
ax2.set_ylim(0, max(lc_sub["mape_mean"] + lc_sub["mape_std"]) * 1.15)
ax2.grid(True, linestyle=":", alpha=0.55, color="#CBD5E1")
ax2.set_title("(b) 小样本学习曲线（均值 ± 1σ，5次重复分层抽样）", fontsize=10.5, fontweight="bold", color="#0F172A", pad=10)
ax2.legend(loc="upper right", fontsize=8.2, frameon=True, facecolor="white", edgecolor="#E2E8F0")

plt.tight_layout(pad=1.5)
fig.savefig(BENCH_DIR / "fig3_7_model_comparison_and_learning_curve.png", dpi=300, bbox_inches="tight")
fig.savefig(BENCH_DIR / "fig3_7_model_comparison_and_learning_curve.svg", bbox_inches="tight")
plt.close(fig)

# === FIGURE 3-8: (a) Sorted OOF Deflection with 95% UCB & Redlines, (b) ARD Feature Relevance ===
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.2), dpi=300, gridspec_kw={"width_ratios": [1.22, 1.0]})
fig.patch.set_facecolor("white")

yt_u = df["actual_lc2_defl_mm"].to_numpy(float)
yp_u = oof_preds["lc2_defl"]["PI-GP"]
lo_u = oof_lo95["lc2_defl"]["PI-GP"]
hi_u = oof_hi95["lc2_defl"]["PI-GP"]
ucb_u = oof_ucb95["lc2_defl"]["PI-GP"]
st_idx = np.where(is_al == 0)[0]
al_idx = np.where(is_al == 1)[0]
order = np.concatenate([st_idx[np.argsort(yt_u[st_idx])], al_idx[np.argsort(yt_u[al_idx])]])
n_st = len(st_idx)
ix = np.arange(N)

ax1.fill_between(ix, lo_u[order], hi_u[order], color="#BFDBFE", alpha=0.62, zorder=1, label="PI-GP 95% 置信区间")
ax1.plot(ix, yp_u[order], "-", color=C_BLUE, linewidth=1.4, zorder=2, label="PI-GP 折外均值预测")
ax1.scatter(ix, yt_u[order], s=22, color="#0F172A", zorder=4, label="ANSYS 18.0 实算真值")
ax1.plot(ix, ucb_u[order], ":", color=C_RED, linewidth=1.25, zorder=3, label="95% 机会约束上界 (UCB)")

ax1.axvline(n_st - 0.5, color="#64748B", linestyle="-.", linewidth=1.0, zorder=1)
ax1.plot([0, n_st - 1], [21.0, 21.0], "--", color=C_RED, linewidth=1.3, zorder=2)
ax1.text(2.0, 21.8, "钢桁架红线 21.0 mm", fontsize=8.0, color="#991B1B", fontweight="bold")
ax1.plot([n_st, N - 1], [29.4, 29.4], "--", color=C_AMBER, linewidth=1.3, zorder=2)
ax1.text(N - 0.8, 28.4, "铝桁架红线 29.4 mm", ha="right", va="top", fontsize=8.0, color="#92400E", fontweight="bold")

ax1.set_xlabel("样本排序编号（左：钢桁架 48 组 | 右：铝桁架 17 组）", fontsize=9.4, fontweight="bold", color="#0F172A")
ax1.set_ylabel("工况 II 悬臂端竖向挠度 (mm)", fontsize=9.6, fontweight="bold", color="#0F172A")
ax1.set_xlim(-1, N)
ax1.set_ylim(9.0, 46.0)
ax1.grid(True, linestyle=":", alpha=0.55, color="#CBD5E1")
ax1.set_title("(a) 65 组折外预测 95% 置信带与机会约束越界拦截", fontsize=10.5, fontweight="bold", color="#0F172A", pad=10)
ax1.legend(loc="upper left", fontsize=7.8, frameon=True, facecolor="white", edgecolor="#E2E8F0")

w_s = ard_weights["lc2_stress"]
w_u = ard_weights["lc2_defl"]
w_f = ard_weights["modal_f1"]
avg_w = (w_s + w_u + w_f) / 3.0
f_ord = np.argsort(avg_w)
fy = np.arange(D)
bh = 0.26

ax2.barh(fy + bh, w_s[f_ord], height=bh, color=C_AMBER, alpha=0.88, label="LC2 应力残差")
ax2.barh(fy, w_u[f_ord], height=bh, color=C_BLUE, alpha=0.88, label="LC2 挠度残差")
ax2.barh(fy - bh, w_f[f_ord], height=bh, color=C_GREEN, alpha=0.86, label="一阶频率 f1 残差")

ax2.set_yticks(fy)
ax2.set_yticklabels([FEATURE_LABELS_ZH[i] for i in f_ord], fontsize=8.4, color="#0F172A", fontweight="bold")
ax2.set_xlabel("ARD 核逆特征长度归一化权重 (%)", fontsize=9.5, fontweight="bold", color="#0F172A")
ax2.set_xlim(0, max(w_s.max(), w_u.max(), w_f.max()) * 1.18)
ax2.grid(True, axis="x", linestyle=":", alpha=0.55, color="#CBD5E1")
ax2.set_title("(b) PI-GP 自动相关确定性 (ARD) 物理残差归因", fontsize=10.5, fontweight="bold", color="#0F172A", pad=10)
ax2.legend(loc="lower right", fontsize=8.0, frameon=True, facecolor="white", edgecolor="#E2E8F0")

plt.tight_layout(pad=1.5)
fig.savefig(BENCH_DIR / "fig3_8_chance_constrained_uq_audit.png", dpi=300, bbox_inches="tight")
fig.savefig(BENCH_DIR / "fig3_8_chance_constrained_uq_audit.svg", bbox_inches="tight")
plt.close(fig)

print(f"\n[DONE] Composite Universal Kriging PI-GP benchmark complete -> {BENCH_DIR}")
