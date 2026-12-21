"""Cross-Layout & Continuous-Gauge Physics-Informed Universal Kriging GP Surrogate (Thesis Ch 5.1–5.2).

Extends the fixed-(4,5) 11-D Steiner PI-GP to arbitrary discrete bays (n1, n2), continuous
midspan rail-gauge compensation (inner_delta_mm), continuous inclined-arm tuning (arm_delta_mm),
multi-material frames (Q355B/Q390B/6061-T6/6082-T6), and oblique B-Rep web calibration.

Mathematical formulation:
    r(x) = ln(y(x) / y_phys^CL(x)) ~ GP(0, k_PI(z, z') + sn^2 * delta_ij)
    k_PI(z, z') = s0^2 + tau^2 * (z^T z') + sf^2 * k_Matern52_ARD(z, z'; ell)
    y_UCB,95%(x) = y_phys^CL(x) * exp(mu_r(x) + 1.6448536 * sigma_r(x))
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.optimize import minimize
from scipy.special import erf

Z95_ONE_SIDED = 1.6448536269514722
Z95_TWO_SIDED = 1.959963984540054

# Baseline mother car (4,5) 4200 mm, 70x70x5 Q355B, 15.69 kN, 125 Pa
BASE_SPAN_MM = 4200.0
BASE_CANT_BREP_MM = 7258.6
BASE_LEN_MM = 18886.7
BASE_MID_LEN_MM = 7940.0
BASE_ARM_LEN_MM = 6375.0
DX_MID_MM = 1050.0
DX_ARM_MM = 1035.85
COS_32 = math.cos(math.radians(32.0))
BASE_AREA_70X5_CM2 = 12.23
BASE_AREA_50X5_CM2 = 8.23
BASE_IX_70X5_CM4 = 87.363
BASE_WX_70X5_CM3 = 24.961
BASE_LIVE_N = 15690.0
BASE_WIND_PA = 125.0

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
    "ln_r_cant",
    "ln_r_span",
    "rel_inner_delta",
    "is_measured_web",
]

LEGACY_11D_INDICES = list(range(11))

MATERIAL_PROPS = {
    "Q355B": (206000.0, 7850.0, 239.9, False),
    "Q355C": (206000.0, 7850.0, 239.9, False),
    "Q355D": (206000.0, 7850.0, 239.9, False),
    "Q390B": (206000.0, 7850.0, 263.5, False),
    "6061-T6": (69000.0, 2700.0, 120.0, True),
    "6082-T6": (70000.0, 2700.0, 120.0, True),
}


def box_section_props_cm(b_mm: float, h_mm: float, t_mm: float) -> Tuple[float, float, float, float]:
    """GB/T 6728-2025 approximate rounded cold-formed hollow box section properties (cm2, Ix cm4, Iy cm4, Wx cm3)."""
    b = max(20.0, float(b_mm))
    h = max(20.0, float(h_mm))
    t = max(2.0, min(float(t_mm), 0.4 * min(b, h)))
    ro = 2.0 * t
    ri = max(0.5, ro - t)
    # Exact rounded rectangle area & second moments
    a_mm2 = (b * h - (b - 2.0 * t) * (h - 2.0 * t)) - (4.0 - math.pi) * (ro * ro - ri * ri)
    bi, hi = b - 2.0 * t, h - 2.0 * t
    # Rounded corner subtraction correction (~0.94 factor vs sharp box)
    ix_sharp = (b * (h ** 3) - bi * (hi ** 3)) / 12.0
    iy_sharp = (h * (b ** 3) - hi * (bi ** 3)) / 12.0
    corr = max(0.88, a_mm2 / max(1.0, b * h - bi * hi))
    ix_cm4 = (ix_sharp * corr) / 1e4
    iy_cm4 = (iy_sharp * corr) / 1e4
    wx_cm3 = ix_cm4 / max(1.0, h / 20.0)
    return max(1.5, a_mm2 / 100.0), max(5.0, ix_cm4), max(5.0, iy_cm4), max(2.0, wx_cm3)


def compute_cross_layout_physics_and_features(sample: Dict[str, Any], *,
        material_properties: Optional[Tuple[float, float, float, bool]] = None) -> Tuple[Dict[str, float], np.ndarray]:
    """First-principles Steiner + Euler-Bernoulli cantilever mechanics prior & 15-D dimensionless features."""
    n1 = int(sample.get("n1", 4))
    n2 = int(sample.get("n2", 5))
    inner_delta = float(sample.get("inner_delta_mm", 0.0))
    arm_delta = float(sample.get("arm_delta_mm", 0.0))

    ub = float(sample.get("upper_b", 70.0))
    uh = float(sample.get("upper_h", 70.0))
    ut = float(sample.get("upper_t", 5.0))
    lb = float(sample.get("lower_b", ub))
    lh = float(sample.get("lower_h", uh))
    lt = float(sample.get("lower_t", ut))
    web_t = float(sample.get("web_t", 5.0))
    col70_t = float(sample.get("col70_t", 5.0))
    tower_t = float(sample.get("tower_t", 5.0))
    plate_mid_t = float(sample.get("t_plate_mid", 4.0))
    plate_inc_t = float(sample.get("t_plate_inc", 4.0))
    plate_kick_t = float(sample.get("t_plate_kick", 4.0))
    plate_mat_ratio = float(sample.get("plate_mat_ratio", 1.0))
    live_n = float(sample.get("live_total_n", BASE_LIVE_N))
    wind_pa = float(sample.get("wind_q_pa", BASE_WIND_PA))
    mat_code = str(sample.get("material", "Q355B")).upper()
    measured_web = 1.0 if bool(sample.get("measured_web_override", False)) else 0.0

    e_mpa, rho_kgm3, s_allow, is_al = material_properties or MATERIAL_PROPS.get(mat_code, MATERIAL_PROPS["Q355B"])
    r_e = e_mpa / 206000.0
    r_rho = rho_kgm3 / 7850.0

    # Exact parametric geometry matching build_parametric_apdl.py
    dn1 = n1 - 4
    dn2 = n2 - 5
    arm_x = arm_delta * COS_32
    l_span = BASE_SPAN_MM + DX_MID_MM * dn1 + 2.0 * inner_delta
    l_cant = BASE_CANT_BREP_MM + DX_ARM_MM * dn2 + arm_x
    veh_len = BASE_LEN_MM + DX_MID_MM * dn1 + 2.0 * inner_delta + 2.0 * (DX_ARM_MM * dn2 + arm_x)
    l_mid = BASE_MID_LEN_MM + DX_MID_MM * dn1 + 2.0 * inner_delta
    l_arm = BASE_ARM_LEN_MM + 1220.0 * dn2 + arm_delta

    r_span = max(0.45, l_span / BASE_SPAN_MM)
    r_cant = max(0.50, l_cant / BASE_CANT_BREP_MM)
    r_mid = max(0.50, l_mid / BASE_MID_LEN_MM)
    r_arm = max(0.50, l_arm / BASE_ARM_LEN_MM)
    r_wind_area = max(0.50, veh_len / BASE_LEN_MM)
    rel_inner_delta = (2.0 * inner_delta) / max(1000.0, l_span)

    # Section ratios
    a_up, ix_up, iy_up, wx_up = box_section_props_cm(ub, uh, ut)
    a_lo, ix_lo, iy_lo, wx_lo = box_section_props_cm(lb, lh, lt)
    a_col, _, _, _ = box_section_props_cm(70.0, 70.0, col70_t)
    a_web, _, _, _ = box_section_props_cm(50.0, 50.0, web_t)
    a_tow, _, _, _ = box_section_props_cm(50.0, 50.0, tower_t)

    r_area_up = a_up / BASE_AREA_70X5_CM2
    r_area_lo = a_lo / BASE_AREA_70X5_CM2
    r_ix_up = ix_up / BASE_IX_70X5_CM4
    r_ix_lo = ix_lo / BASE_IX_70X5_CM4
    r_iy = 0.5 * (iy_up + iy_lo) / BASE_IX_70X5_CM4
    r_wx = 0.5 * (wx_up + wx_lo) / BASE_WX_70X5_CM3
    r_web = a_web / BASE_AREA_50X5_CM2
    r_col = a_col / BASE_AREA_70X5_CM2
    r_tower = a_tow / BASE_AREA_50X5_CM2
    r_plate_mid = (plate_mid_t / 4.0) * plate_mat_ratio
    r_plate_inc = (plate_inc_t / 4.0) * plate_mat_ratio
    r_plate_kick = (plate_kick_t / 4.0) * plate_mat_ratio
    r_plate_areal = 0.30 * r_plate_mid + 0.61 * r_plate_inc + 0.09 * r_plate_kick
    r_live = max(0.20, live_n / BASE_LIVE_N)
    r_wind = max(0.40, wind_pa / BASE_WIND_PA)

    # 1. Domain-segmented cross-layout suspended mass conservation (anchored to BASE_Q355B_4D = 5587.65 kg)
    # Real repeating bay increments in APDL: ~201 kg per midspan bay (n1), ~395 kg per inclined arm bay (n2)
    m_mid_repeat = (920.0 * r_area_up * 0.28 + 920.0 * r_area_lo * 0.26 + 920.0 * r_web * 0.30 + 920.0 * 0.16) * r_rho + 316.63 * r_plate_mid
    m_arm_repeat = (1650.0 * r_area_up * 0.25 + 1650.0 * r_area_lo * 0.24 + 1650.0 * r_web * 0.36 + 1650.0 * 0.15) * r_rho + 460.0 * r_plate_inc
    m_g1_fixed = 577.10 * r_area_up * r_rho - (920.0 * 0.28 * r_area_up + 1650.0 * 0.25 * r_area_up) * r_rho
    m_g2_fixed = 543.53 * r_area_lo * r_rho - (920.0 * 0.26 * r_area_lo + 1650.0 * 0.24 * r_area_lo) * r_rho
    m_g2c = 182.82 * r_col * r_rho
    m_g3_fixed = 1277.57 * r_web * r_rho - (920.0 * 0.30 * r_web + 1650.0 * 0.36 * r_web) * r_rho
    m_g4 = 805.42 * r_tower * r_rho
    m_misc_fixed = (198.88 + 888.38 - 920.0 * 0.16 - 1650.0 * 0.15) * r_rho
    m_plt_fixed = 215.86 * r_plate_inc + 95.44 * r_plate_kick + 26.03
    m_mass_phys = (
        m_mid_repeat * r_mid + m_arm_repeat * r_arm
        + m_g1_fixed + m_g2_fixed + m_g2c + m_g3_fixed + m_g4 + m_misc_fixed + m_plt_fixed
    )
    # Measured oblique web slight mass reduction (~12.5 kg for 7-1748 27deg + 5-1603 12deg)
    m_mass_phys -= 12.5 * measured_web * r_rho

    # Cantilever dead-load ratio MUST include ONLY overhanging arm + end-tower weight (NEVER midspan n1 weight,
    # which sits between the two hangers and counter-balances the cantilever upward!)
    m_arm_total = m_arm_repeat * r_arm + m_g1_fixed + m_g2_fixed + m_g3_fixed + m_misc_fixed + m_plt_fixed
    m_arm_base = (1650.0 + 460.0) + (577.10 - 920.0 * 0.28 - 1650.0 * 0.25) + (543.53 - 920.0 * 0.26 - 1650.0 * 0.24) + (1277.57 - 920.0 * 0.30 - 1650.0 * 0.36) + (198.88 + 888.38 - 920.0 * 0.16 - 1650.0 * 0.15) + (215.86 + 95.44 + 26.03)
    m_dead_cant = 0.62 * (m_arm_total / m_arm_base) + 0.38 * (m_g4 / 805.42)

    # 2. Castigliano series-compliance spatial-truss stiffness & section modulus factors
    # Decomposes 3D truss tip flexibility into chord axial/bending (58%), web shear (26%), and tower/support frame (16%)
    r_a = 0.5 * (r_area_up + r_area_lo)
    r_ix = 0.5 * (r_ix_up + r_ix_lo)
    c_vert = (0.58 / ((r_a ** 0.80) * (r_ix ** 0.10)) + 0.26 / (r_web ** 0.85) + 0.16 / (r_tower ** 0.30)) / r_e
    c_lat = (0.52 / ((r_a ** 0.65) * (r_iy ** 0.18)) + 0.30 / (r_web ** 0.80) + 0.18 / (r_tower ** 0.30)) / r_e
    k_vert = 1.0 / max(0.10, c_vert)
    k_lat = 1.0 / max(0.10, c_lat)
    s_eff = (r_a ** 0.36) * (r_wx ** 0.12) * (r_web ** 0.48)

    # First-principles Timoshenko spatial-truss scaling (bending + web shear + midspan counterweight rotation):
    f_sup = r_span ** (-0.20)
    f_web_defl = 1.0 + 0.014 * measured_web

    lc2_defl_phys = f_web_defl * f_sup * (
        (8.077 * m_dead_cant * (r_cant ** 1.98) + 6.222 * r_live * (r_cant ** 1.92)) / k_vert
        + (0.900 * r_wind * r_wind_area * (r_cant ** 1.95)) / math.sqrt(k_vert * k_lat)
    )
    lc5_defl_phys = f_web_defl * f_sup * (2.343 * r_live * (r_cant ** 1.92)) / k_vert
    lc2_stress_phys = (
        60.9 * m_dead_cant * (r_cant ** 0.78)
        + 32.0 * r_live * (r_cant ** 0.62)
        + 18.6 * r_wind * r_wind_area * (r_cant ** 0.82)
    ) / s_eff
    m_modal_ratio = max(0.25, (m_arm_total + m_g4 + 0.45 * live_n / 9.81) / (m_arm_base + 805.42 + 0.45 * BASE_LIVE_N / 9.81))
    f1_phys = 1.270 * math.sqrt(k_vert / (m_modal_ratio * (r_cant ** 1.98))) * (r_span ** 0.02) * (1.0 - 0.003 * measured_web)

    lim_cant_mm = l_cant / (250.0 if is_al else 400.0)
    prior = {
        "mass": m_mass_phys,
        "lc2_stress": lc2_stress_phys,
        "lc2_defl": lc2_defl_phys,
        "lc5_defl": lc5_defl_phys,
        "modal_f1": f1_phys,
        "l_span_mm": l_span,
        "l_cant_mm": l_cant,
        "lim_cant_mm": lim_cant_mm,
        "s_allow_lc2_mpa": s_allow,
    }
    feat = np.array([
        math.log(max(0.20, min(10.0, r_area_up))),
        math.log(max(0.20, min(10.0, r_area_lo))),
        math.log(max(0.15, min(20.0, r_ix_up))),
        math.log(max(0.15, min(20.0, r_ix_lo))),
        math.log(max(0.15, min(20.0, r_iy))),
        math.log(max(0.15, min(5.0, r_e))),
        math.log(max(0.30, min(3.0, r_web))),
        math.log(max(0.30, min(3.0, r_tower))),
        math.log(max(0.10, min(5.0, r_plate_areal))),
        math.log(max(0.25, min(5.0, r_live))),
        math.log(max(0.40, min(5.0, r_wind))),
        math.log(max(0.45, min(2.5, r_cant))),
        math.log(max(0.45, min(2.5, r_span))),
        rel_inner_delta,
        measured_web,
    ], dtype=float)
    return prior, feat


def _matern52_ard(Z1: np.ndarray, Z2: np.ndarray, log_sf: float, log_ell: np.ndarray) -> np.ndarray:
    sf2 = math.exp(2.0 * log_sf)
    ell = np.exp(log_ell)
    diff = (Z1[:, None, :] - Z2[None, :, :]) / ell[None, None, :]
    r2 = np.sum(diff * diff, axis=-1)
    r = np.sqrt(np.maximum(r2, 1e-18))
    s5 = math.sqrt(5.0) * r
    return sf2 * (1.0 + s5 + (5.0 / 3.0) * r2) * np.exp(-s5)


def _composite_kernel(
    Z1: np.ndarray,
    Z2: np.ndarray,
    log_sf: float,
    log_ell: np.ndarray,
    log_tau: Optional[float],
    s0: float,
) -> np.ndarray:
    K = _matern52_ard(Z1, Z2, log_sf, log_ell)
    if log_tau is not None:
        tau2 = math.exp(2.0 * log_tau)
        K = K + (s0 * s0) + tau2 * (Z1 @ Z2.T)
    return K


class ExactCompositeGP:
    """Exact Cholesky Universal Kriging GP: k_PI(z, z') = s0^2 + tau^2 (z^T z') + sf^2 k_Matern52_ARD."""

    def __init__(
        self,
        use_linear_drift: bool = False,
        min_noise_floor: float = 0.004,
        n_restarts: int = 5,
        seed: int = 42,
    ):
        self.use_linear_drift = use_linear_drift
        self.min_noise_floor = min_noise_floor
        self.n_restarts = n_restarts
        self.seed = seed
        self.s0 = 1.0
        self.mu_x: Optional[np.ndarray] = None
        self.sd_x: Optional[np.ndarray] = None
        self.Z_train: Optional[np.ndarray] = None
        self.y_mean: float = 0.0
        self.L_and_lower: Any = None
        self.alpha: Optional[np.ndarray] = None
        self.params_: Dict[str, Any] = {}

    def _standardize(self, X: np.ndarray) -> np.ndarray:
        return (X - self.mu_x) / self.sd_x

    def fit(self, X: np.ndarray, y: np.ndarray) -> "ExactCompositeGP":
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        n, d = X.shape
        self.mu_x = X.mean(axis=0)
        raw_sd = X.std(axis=0)
        self.sd_x = np.where(raw_sd > 1e-6, raw_sd, 1.0)
        Z = self._standardize(X)
        self.Z_train = Z
        self.y_mean = float(np.mean(y))
        yc = y - self.y_mean
        y_sd = max(float(np.std(yc)), self.min_noise_floor * 2.0)
        self.s0 = min(0.5, y_sd)

        min_log_sn = math.log(self.min_noise_floor)
        max_log_sn = math.log(max(0.25, y_sd * 1.5))

        # Parameter vector: [log_sf, log_sn, (log_tau if linear), log_ell_0..d-1]
        def unpack(theta: np.ndarray):
            log_sf = float(theta[0])
            log_sn = float(theta[1])
            if self.use_linear_drift:
                log_tau = float(theta[2])
                log_ell = theta[3:]
            else:
                log_tau = None
                log_ell = theta[2:]
            return log_sf, log_sn, log_tau, log_ell

        ZZt = Z @ Z.T
        diff_sq = (Z[:, None, :] - Z[None, :, :]) ** 2  # (n, n, d)
        eye_n = np.eye(n, dtype=float)

        def neg_mll_and_grad(theta: np.ndarray) -> Tuple[float, np.ndarray]:
            log_sf, log_sn, log_tau, log_ell = unpack(theta)
            inv_ell2 = np.exp(-2.0 * log_ell)
            r2 = np.tensordot(diff_sq, inv_ell2, axes=([2], [0]))
            r = np.sqrt(np.maximum(r2, 1e-18))
            s5 = math.sqrt(5.0) * r
            exp_s5 = np.exp(-s5)
            sf2 = math.exp(2.0 * log_sf)
            K_m52 = sf2 * (1.0 + s5 + (5.0 / 3.0) * r2) * exp_s5
            K = K_m52.copy()
            if log_tau is not None:
                tau2 = math.exp(2.0 * log_tau)
                K += (self.s0 * self.s0) + tau2 * ZZt
            sn2 = math.exp(2.0 * log_sn)
            K[np.diag_indices(n)] += sn2 + 1e-8
            try:
                c, low = cho_factor(K, lower=True, check_finite=False)
            except np.linalg.LinAlgError:
                return 1e12, np.zeros_like(theta)
            alpha = cho_solve((c, low), yc, check_finite=False)
            logdet = 2.0 * float(np.sum(np.log(np.diag(c))))
            nll = 0.5 * float(yc @ alpha) + 0.5 * logdet + 0.5 * n * math.log(2.0 * math.pi)
            reg = 0.01 * float(np.sum((log_ell - 1.0) ** 2))
            if log_tau is not None:
                reg += 0.005 * ((log_tau + 1.5) ** 2)

            # Exact analytical gradient: dNLL/dtheta = -0.5 * sum(W * dK/dtheta), W = alpha*alpha^T - K^{-1}
            K_inv = cho_solve((c, low), eye_n, check_finite=False)
            W = np.outer(alpha, alpha) - K_inv
            grad = np.zeros_like(theta)
            grad[0] = -float(np.sum(W * K_m52))  # -0.5 * sum(W * 2*K_m52)
            grad[1] = -sn2 * float(np.trace(W))  # -0.5 * sum(diag(W) * 2*sn2)
            ell_start = 2
            if log_tau is not None:
                grad[2] = -tau2 * float(np.sum(W * ZZt)) + 0.01 * (log_tau + 1.5)
                ell_start = 3
            # dK/d(log_ell_d) = sf2 * (5/3) * (1 + s5) * exp(-s5) * diff_sq[:,:,d] * inv_ell2[d]
            coeff = sf2 * (5.0 / 3.0) * (1.0 + s5) * exp_s5
            WC = W * coeff
            grad_ell = -0.5 * np.tensordot(WC, diff_sq, axes=([0, 1], [0, 1])) * inv_ell2 + 0.02 * (log_ell - 1.0)
            grad[ell_start:] = grad_ell
            return nll + reg, grad

        bounds = [
            (math.log(max(0.015, y_sd * 0.15)), math.log(max(1.5, y_sd * 5.0))),
            (min_log_sn, max_log_sn),
        ]
        if self.use_linear_drift:
            bounds.append((math.log(1e-4), math.log(max(0.8, y_sd * 3.0))))
        # Lengthscale floor 0.85 on standardized z prevents isolated Dirac islands across discrete bay counts (n1, n2)
        bounds.extend([(math.log(0.85), math.log(60.0)) for _ in range(d)])

        rng = np.random.default_rng(self.seed)
        best_theta = None
        best_val = 1e18
        n_restarts = min(self.n_restarts, 3)
        for r in range(n_restarts):
            if r == 0:
                init = [math.log(max(0.02, y_sd)), math.log(max(self.min_noise_floor * 1.5, y_sd * 0.1))]
                if self.use_linear_drift:
                    init.append(math.log(max(0.01, y_sd * 0.3)))
                init.extend([math.log(3.0)] * d)
                x0 = np.array(init, dtype=float)
            else:
                x0 = np.array([rng.uniform(lo + 0.1 * (hi - lo), hi - 0.1 * (hi - lo)) for lo, hi in bounds])
            x0 = np.clip(x0, [b[0] for b in bounds], [b[1] for b in bounds])
            res = minimize(neg_mll_and_grad, x0, jac=True, method="L-BFGS-B", bounds=bounds, options={"maxiter": 85})
            if res.fun < best_val:
                best_val = float(res.fun)
                best_theta = res.x.copy()

        log_sf, log_sn, log_tau, log_ell = unpack(best_theta)
        K = _composite_kernel(Z, Z, log_sf, log_ell, log_tau, self.s0)
        sn2 = math.exp(2.0 * log_sn) + 1e-8
        K[np.diag_indices(n)] += sn2
        self.L_and_lower = cho_factor(K, lower=True, check_finite=False)
        self.alpha = cho_solve(self.L_and_lower, yc, check_finite=False)
        self.params_ = {
            "log_sf": log_sf,
            "log_sn": log_sn,
            "log_tau": log_tau,
            "log_ell": [float(v) for v in log_ell],
            "s0": self.s0,
            "y_mean": self.y_mean,
            "neg_mll": best_val,
        }
        return self

    def predict(self, X_new: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        Z_new = self._standardize(np.asarray(X_new, dtype=float))
        log_sf = self.params_["log_sf"]
        log_sn = self.params_["log_sn"]
        log_tau = self.params_["log_tau"]
        log_ell = np.asarray(self.params_["log_ell"], dtype=float)

        K_star = _composite_kernel(Z_new, self.Z_train, log_sf, log_ell, log_tau, self.s0)
        mu = self.y_mean + K_star @ self.alpha
        v = cho_solve(self.L_and_lower, K_star.T, check_finite=False)
        sf2 = math.exp(2.0 * log_sf)
        k_diag = np.full(len(Z_new), sf2, dtype=float)
        if log_tau is not None:
            k_diag += self.s0 * self.s0 + math.exp(2.0 * log_tau) * np.sum(Z_new * Z_new, axis=1)
        epistemic_var = np.maximum(1e-10, k_diag - np.sum(K_star.T * v, axis=0))
        total_std = np.sqrt(epistemic_var + math.exp(2.0 * log_sn))
        return mu, total_std

    def to_dict(self) -> Dict[str, Any]:
        return {
            "use_linear_drift": self.use_linear_drift,
            "min_noise_floor": self.min_noise_floor,
            "mu_x": self.mu_x.tolist(),
            "sd_x": self.sd_x.tolist(),
            "Z_train": self.Z_train.tolist(),
            "alpha": self.alpha.tolist(),
            "params": self.params_,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExactCompositeGP":
        obj = cls(use_linear_drift=bool(data["use_linear_drift"]), min_noise_floor=float(data["min_noise_floor"]))
        obj.mu_x = np.asarray(data["mu_x"], dtype=float)
        obj.sd_x = np.asarray(data["sd_x"], dtype=float)
        obj.Z_train = np.asarray(data["Z_train"], dtype=float)
        obj.alpha = np.asarray(data["alpha"], dtype=float)
        obj.params_ = dict(data["params"])
        obj.s0 = float(obj.params_["s0"])
        obj.y_mean = float(obj.params_["y_mean"])
        n = len(obj.Z_train)
        K = _composite_kernel(
            obj.Z_train, obj.Z_train,
            obj.params_["log_sf"], np.asarray(obj.params_["log_ell"], dtype=float),
            obj.params_["log_tau"], obj.s0,
        )
        K[np.diag_indices(n)] += math.exp(2.0 * obj.params_["log_sn"]) + 1e-8
        obj.L_and_lower = cho_factor(K, lower=True, check_finite=False)
        return obj


def normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + erf(x / math.sqrt(2.0)))


class CrossLayoutPiGpEnsemble:
    """Multi-response online predictor + 95% chance-constrained feasibility gate."""

    TARGETS = ("mass", "lc2_stress", "lc2_defl", "lc5_defl", "modal_f1")

    def __init__(self, models: Dict[str, ExactCompositeGP], meta: Optional[Dict[str, Any]] = None):
        self.models = models
        self.meta = meta or {}

    def predict(self, sample: Dict[str, Any]) -> Dict[str, Any]:
        prior, feat = compute_cross_layout_physics_and_features(sample)
        X = feat[None, :]
        out: Dict[str, Any] = {"prior": prior, "responses": {}}
        for key in self.TARGETS:
            mu_r, sd_r = self.models[key].predict(X)
            mr, sr = float(mu_r[0]), float(sd_r[0])
            yp = float(prior[key])
            mean_val = yp * math.exp(mr)
            ucb95 = yp * math.exp(mr + Z95_ONE_SIDED * sr)
            lcb95 = yp * math.exp(mr - Z95_ONE_SIDED * sr)
            out["responses"][key] = {
                "prior": round(yp, 4),
                "mean": round(mean_val, 4),
                "ucb95": round(ucb95, 4),
                "lcb95": round(lcb95, 4),
                "log_std": round(sr, 5),
            }
        # Analytical chance-constrained probabilities
        d_lim = prior["lim_cant_mm"]
        s_lim = prior["s_allow_lc2_mpa"]
        r_d = out["responses"]["lc2_defl"]
        r_s = out["responses"]["lc2_stress"]
        p_defl = normal_cdf((math.log(d_lim / prior["lc2_defl"]) - math.log(r_d["mean"] / prior["lc2_defl"])) / max(1e-6, r_d["log_std"]))
        p_stress = normal_cdf((math.log(s_lim / prior["lc2_stress"]) - math.log(r_s["mean"] / prior["lc2_stress"])) / max(1e-6, r_s["log_std"]))
        out["limits"] = {"lim_cant_mm": round(d_lim, 3), "s_allow_lc2_mpa": round(s_lim, 2)}
        out["chance_constrained"] = {
            "p_defl_pass": round(p_defl, 4),
            "p_stress_pass": round(p_stress, 4),
            "ucb95_defl_pass": r_d["ucb95"] <= d_lim,
            "ucb95_stress_pass": r_s["ucb95"] <= s_lim,
            "ucb95_all_pass": (r_d["ucb95"] <= d_lim) and (r_s["ucb95"] <= s_lim),
        }
        return out

    def save(self, path: Path) -> None:
        payload = {
            "schema": "CROSS_LAYOUT_PIGP_V2",
            "feature_names": FEATURE_NAMES,
            "meta": self.meta,
            "models": {k: m.to_dict() for k, m in self.models.items()},
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "CrossLayoutPiGpEnsemble":
        data = json.loads(path.read_text(encoding="utf-8"))
        models = {k: ExactCompositeGP.from_dict(v) for k, v in data["models"].items()}
        return cls(models=models, meta=data.get("meta", {}))
