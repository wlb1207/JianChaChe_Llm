"""Dimensionless Euler-Timoshenko spectral physics prior & exact harmonic FRF.

Maps structural and topological descriptors to smooth physical baseline modal
and static states:
- lowest ``m`` natural frequencies ``hz_k`` (and ``omega_rad_s``),
- modal effective mass fractions & platform Z/Y participation amplitudes,
- nominal static stress (MPa),
- live deflection ratio (normalized to ``L_arm / 250``),
- consistent-``K_G`` Euler-Timoshenko buckling factor ``lambda_cr``.

Also implements the exact damped harmonic transfer function over
``[1.35, 3.30] Hz`` at ``1.0%``, ``2.0%`` (nominal), and ``3.0%`` modal damping
with exact resonant-peak frequency injection so both single-point and batched
Monte Carlo uncertainty propagation capture sharp band-edge cliffs accurately.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
from typing import Any

import numpy as np

from .schema import (
    BROADBAND_BAND_HZ,
    DAMPING_RATIOS,
    ENGINEERING_RELEASE,
    NOMINAL_DAMPING_RATIO,
    canonical_json,
    require,
    to_plain,
)


CORE_DESCRIPTOR_NAMES: tuple[str, ...] = (
    "span_to_depth_ratio",
    "chord_web_inertia_ratio",
    "stay_stiffness_ratio",
    "mass_ratio",
    "material_stiffness_ratio",
    "depth_profile_factor",
    "splice_rotational_compliance",
)

AUX_DESCRIPTOR_DEFAULTS: dict[str, float] = {
    "span_scale": 1.0,
    "cantilever_ratio": 0.28,
    "load_intensity_ratio": 1.0,
    "rail_count": 2.0,
    "gauge_ratio": 0.5,
    "arm_asymmetry": 0.0,
    "seat_flexibility": 0.0,
    "lateral_brace_ratio": 0.0,
    "leg_inertia_ratio": 1.0,
    "web_shear_ratio": 1.0,
    "root_area_ratio": 1.0,
    "outer_area_ratio": 1.0,
    "tower_height_ratio": 1.0,
    "wind_load_ratio": 0.0,
}

DESCRIPTOR_NAMES: tuple[str, ...] = CORE_DESCRIPTOR_NAMES + tuple(AUX_DESCRIPTOR_DEFAULTS.keys())
DEFAULT_N_MODES: int = 6

# Reference template at 40 m. The M2 graph uses Y vertical and Z lateral.
_REF_MODE_HZ_BASE = np.array([0.86, 1.58, 2.38, 3.22, 4.35, 5.75, 7.25, 8.95, 10.8, 12.8, 15.0, 17.4], dtype=float)
_REF_WAVENUMBER = np.array([1.875, 2.75, 3.65, 4.694, 5.85, 7.10, 8.35, 9.65, 11.0, 12.4, 13.8, 15.2], dtype=float)
_REF_SPLICE_SENS = np.array([0.52, 0.44, 0.36, 0.30, 0.24, 0.20, 0.17, 0.15, 0.13, 0.12, 0.11, 0.10], dtype=float)
_REF_STAY_WEIGHT = np.array([0.48, 0.26, 0.38, 0.22, 0.28, 0.18, 0.16, 0.14, 0.12, 0.11, 0.10, 0.09], dtype=float)
_REF_EFF_MASS_Z = np.array([0.08, 0.42, 0.12, 0.20, 0.06, 0.05, 0.02, 0.015, 0.01, 0.008, 0.006, 0.005], dtype=float)
_REF_EFF_MASS_Y = np.array([0.44, 0.07, 0.24, 0.06, 0.08, 0.04, 0.02, 0.015, 0.01, 0.008, 0.006, 0.005], dtype=float)


def _mode_template(n_modes: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return reference mode vectors of arbitrary length ``n_modes >= 2``."""
    require(isinstance(n_modes, int) and n_modes >= 2, f"n_modes must be int >= 2, got {n_modes!r}")
    if n_modes <= len(_REF_MODE_HZ_BASE):
        s = slice(0, n_modes)
        return (
            _REF_MODE_HZ_BASE[s],
            _REF_WAVENUMBER[s],
            _REF_SPLICE_SENS[s],
            _REF_STAY_WEIGHT[s],
            _REF_EFF_MASS_Z[s],
            _REF_EFF_MASS_Y[s],
        )
    extra = n_modes - len(_REF_MODE_HZ_BASE)
    k_ext = np.arange(1, extra + 1, dtype=float)
    hz = np.concatenate([_REF_MODE_HZ_BASE, _REF_MODE_HZ_BASE[-1] + 2.6 * k_ext])
    beta = np.concatenate([_REF_WAVENUMBER, _REF_WAVENUMBER[-1] + 1.45 * k_ext])
    sp = np.concatenate([_REF_SPLICE_SENS, np.full(extra, 0.09)])
    st = np.concatenate([_REF_STAY_WEIGHT, np.full(extra, 0.08)])
    mz = np.concatenate([_REF_EFF_MASS_Z, 0.004 / (1.0 + 0.5 * k_ext)])
    my = np.concatenate([_REF_EFF_MASS_Y, 0.004 / (1.0 + 0.5 * k_ext)])
    return hz, beta, sp, st, mz, my


def descriptor_mapping_to_vector(descriptors: Mapping[str, float]) -> np.ndarray:
    """Convert a descriptor mapping to the canonical float vector."""
    missing = [name for name in CORE_DESCRIPTOR_NAMES if name not in descriptors]
    require(not missing, f"missing required structural descriptors: {missing}")
    vec = np.empty(len(DESCRIPTOR_NAMES), dtype=float)
    for idx, name in enumerate(DESCRIPTOR_NAMES):
        if name in descriptors:
            val = float(descriptors[name])
        else:
            val = float(AUX_DESCRIPTOR_DEFAULTS[name])
        if not math.isfinite(val):
            raise ValueError(f"descriptor {name!r} must be finite, got {val!r}")
        vec[idx] = val
    return vec


def descriptors_to_matrix(
    items: Sequence[Mapping[str, float]] | np.ndarray,
) -> np.ndarray:
    """Convert a sequence of descriptor dicts or a 2-D array into shape ``(N, D)``."""
    if isinstance(items, np.ndarray):
        arr = np.atleast_2d(np.asarray(items, dtype=float))
        require(
            arr.ndim == 2 and arr.shape[1] == len(DESCRIPTOR_NAMES),
            f"descriptor matrix must have shape (N, {len(DESCRIPTOR_NAMES)}), got {arr.shape}",
        )
        require(np.isfinite(arr).all(), "descriptor matrix contains non-finite values")
        return arr
    if isinstance(items, Mapping):
        return descriptor_mapping_to_vector(items)[None, :]
    rows = [descriptor_mapping_to_vector(item) for item in items]
    require(len(rows) > 0, "descriptor sequence must be non-empty")
    return np.vstack(rows)


def vector_to_descriptor_dict(vec: Sequence[float] | np.ndarray) -> dict[str, float]:
    """Convert a canonical descriptor vector back to a named dictionary."""
    arr = np.asarray(vec, dtype=float).reshape(-1)
    require(arr.size == len(DESCRIPTOR_NAMES), f"expected {len(DESCRIPTOR_NAMES)} descriptors, got {arr.size}")
    return {name: float(arr[idx]) for idx, name in enumerate(DESCRIPTOR_NAMES)}


@dataclass(frozen=True)
class SpectralPriorOutput:
    """Smooth Euler-Timoshenko physics prior predictions for ``N`` designs."""

    hz: np.ndarray  # (N, m)
    omega_rad_s: np.ndarray  # (N, m)
    modal_effective_mass_z: np.ndarray  # (N, m)
    modal_effective_mass_y: np.ndarray  # (N, m)
    participation_z: np.ndarray  # (N, m)
    participation_y: np.ndarray  # (N, m)
    stress_mpa: np.ndarray  # (N,)
    live_deflection_ratio: np.ndarray  # (N,)
    lambda_cr: np.ndarray  # (N,)
    engineering_release: bool = ENGINEERING_RELEASE

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")

    def to_single_dict(self, index: int = 0) -> dict[str, Any]:
        """Serialize one row to a JSON-compatible dictionary."""
        return to_plain(
            {
                "hz": self.hz[index].tolist(),
                "omega_rad_s": self.omega_rad_s[index].tolist(),
                "modal_effective_mass_z": self.modal_effective_mass_z[index].tolist(),
                "modal_effective_mass_y": self.modal_effective_mass_y[index].tolist(),
                "participation_z": self.participation_z[index].tolist(),
                "participation_y": self.participation_y[index].tolist(),
                "stress_mpa": float(self.stress_mpa[index]),
                "live_deflection_ratio": float(self.live_deflection_ratio[index]),
                "lambda_cr": float(self.lambda_cr[index]),
                "engineering_release": False,
            }
        )

    def to_json(self, index: int = 0) -> str:
        return canonical_json(self.to_single_dict(index))


class EulerTimoshenkoSpectralPrior:
    """Dimensionless Euler-Timoshenko spectral physics prior for deep-span gantries.

    Every output is smooth (``C^inf``) in the structural/topological descriptors,
    making residual GP learning in modal/log-static space well-conditioned even
    when the downstream broadband harmonic FRF exhibits cliff-like resonance jumps.
    """

    def __init__(self, n_modes: int = DEFAULT_N_MODES) -> None:
        require(isinstance(n_modes, int) and n_modes >= 2, "n_modes must be int >= 2")
        self.n_modes = n_modes
        (
            self._ref_hz,
            self._beta,
            self._splice_sens,
            self._stay_weight,
            self._eff_mass_z,
            self._eff_mass_y,
        ) = _mode_template(n_modes)

    def predict_batch(self, descriptors: Sequence[Mapping[str, float]] | np.ndarray) -> SpectralPriorOutput:
        """Evaluate smooth modal & static baseline states for ``N`` descriptor vectors."""
        X = descriptors_to_matrix(descriptors)

        # Positive physical clamping to guard against non-physical query inputs while remaining smooth.
        span_depth = np.maximum(X[:, 0], 4.0)  # L / H_eff
        chord_web = np.maximum(X[:, 1], 0.05)  # I_chord / I_web (shear flexibility proxy)
        stay_ratio = np.maximum(X[:, 2], 0.0)  # Wave 1B uses k_stay / k_leg
        mass_ratio = np.maximum(X[:, 3], 0.10)  # m_eff / m_ref
        mat_E_ratio = np.maximum(X[:, 4], 0.15)  # E_eff / E_steel
        depth_prof = np.maximum(X[:, 5], 0.50)  # depth profile factor (haunched > 1)
        splice_comp = np.maximum(X[:, 6], 0.0)  # E*I / (k_theta * L)
        span_scale = np.maximum(X[:, 7], 0.20)  # L / 40 m
        cant_ratio = np.maximum(X[:, 8], 0.08)  # L_arm / L
        load_ratio = np.maximum(X[:, 9], 0.15)  # Q / Q_ref

        # 1. Euler-Timoshenko modal frequencies:
        # Flexural stiffness scales with E_ratio * depth_prof^1.1 / ((L/H)^2 * L_scale^1.6).
        flex_base = (
            mat_E_ratio[:, None]
            * (depth_prof[:, None] ** 1.05)
            / (((span_depth[:, None] / 20.0) ** 1.75) * (span_scale[:, None] ** 1.45))
        )
        # Splice rotational compliance softens lower bending modes more strongly.
        splice_factor = 1.0 + self._splice_sens[None, :] * splice_comp[:, None]
        # Timoshenko shear parameter Phi_k = c_s * beta_k^2 * rho_cw / (L/H)^2.
        phi_shear = 0.85 * (self._beta[None, :] ** 2) * chord_web[:, None] / (span_depth[:, None] ** 2)
        # Cantilever overhang lowers tip-governed bending eigenvalues smoothly.
        cant_soften = 1.0 + 0.65 * (cant_ratio[:, None] - 0.28)
        cant_soften = np.maximum(cant_soften, 0.55)

        k_flex_timoshenko = flex_base / (splice_factor * (1.0 + phi_shear) * cant_soften)

        # Stay / portal bracing Rayleigh-Ritz additive stiffness term.
        k_stay = (
            self._stay_weight[None, :]
            * stay_ratio[:, None]
            * mat_E_ratio[:, None]
            / (span_scale[:, None] ** 1.15)
        )

        # Normalized stiffness-to-mass ratio (equals ~1.0 at reference nominal geometry).
        ref_norm = 1.0 + self._stay_weight[None, :] * 0.40
        stiff_over_mass = np.maximum((k_flex_timoshenko + k_stay) / (ref_norm * mass_ratio[:, None]), 1e-4)
        hz = self._ref_hz[None, :] * np.sqrt(stiff_over_mass)
        omega = 2.0 * math.pi * hz

        # 2. Modal effective mass fractions (normalized to stay <= 0.96).
        # Stays redistribute participation gently away from the lowest sway/bending mode.
        stay_shift = np.exp(-0.18 * stay_ratio[:, None] * np.linspace(1.0, 0.25, self.n_modes)[None, :])
        shear_shift = 1.0 + 0.08 * np.log1p(chord_web[:, None]) * np.linspace(0.0, 1.0, self.n_modes)[None, :]
        raw_mz = self._eff_mass_z[None, :] * stay_shift * shear_shift
        raw_my = self._eff_mass_y[None, :] * stay_shift * shear_shift
        eff_mz = 0.94 * raw_mz / np.maximum(raw_mz.sum(axis=1, keepdims=True), 1e-8)
        eff_my = 0.94 * raw_my / np.maximum(raw_my.sum(axis=1, keepdims=True), 1e-8)

        # 3. Platform collocated modal participation amplitudes p_{k,axis} (so p^2 * |H| = acc).
        # Scales with 1/sqrt(total_mass), amplified by cantilever overhang, reduced by stays & haunching.
        mass_inv_sqrt = 1.0 / np.sqrt(mass_ratio[:, None] * span_scale[:, None])
        tip_amp = (
            ((cant_ratio[:, None] / 0.28) ** 0.55)
            * (depth_prof[:, None] ** -0.28)
            * ((1.0 + 0.22 * splice_comp[:, None]) ** 0.5)
        )
        stay_amp_z = (1.0 + 0.32 * stay_ratio[:, None]) ** -0.5
        stay_amp_y = (1.0 + 0.55 * stay_ratio[:, None]) ** -0.5
        part_z = 0.72 * np.sqrt(eff_mz) * mass_inv_sqrt * tip_amp * stay_amp_z
        part_y = 0.74 * np.sqrt(eff_my) * mass_inv_sqrt * tip_amp * stay_amp_y

        # 4. Nominal static stress (MPa): cantilever+span bending moment / section modulus.
        stress_mpa = (
            142.0
            * load_ratio
            * (span_scale ** 0.78)
            * ((span_depth / 20.0) ** 1.08)
            * ((cant_ratio / 0.28) ** 1.22)
            * (depth_prof ** -0.78)
            * (1.0 + 0.20 * splice_comp)
            * ((1.0 + 0.14 * stay_ratio) ** -1.0)
            * (0.82 + 0.18 * mass_ratio)
        )

        # 5. Live deflection ratio (normalized by L_arm / 250), bending + Timoshenko shear + splice.
        bending_term = (span_depth / 20.0) ** 2.05
        shear_term = 0.22 * chord_web * (span_depth / 20.0)
        live_defl_ratio = (
            0.44
            * load_ratio
            * (span_scale ** 0.65)
            * ((cant_ratio / 0.28) ** 1.65)
            * (bending_term + shear_term)
            * (1.0 + 0.48 * splice_comp)
            / (mat_E_ratio * (depth_prof ** 1.05) * (1.0 + 0.34 * stay_ratio))
        )

        # 6. Consistent-K_G Euler-Timoshenko buckling factor lambda_cr.
        # P_cr / P_applied with Engesser shear softening and splice flexibility reduction.
        engesser_shear = 1.0 + 0.18 * chord_web
        splice_buckling_penalty = 1.0 + 0.58 * splice_comp
        applied_load_factor = (
            load_ratio
            * (span_scale ** 0.72)
            * ((span_depth / 20.0) ** 1.55)
            * ((cant_ratio / 0.28) ** 1.12)
            * (0.80 + 0.20 * mass_ratio)
        )
        lambda_cr = (
            3.35
            * mat_E_ratio
            * (depth_prof ** 0.85)
            * (1.0 + 0.44 * stay_ratio)
            / (applied_load_factor * engesser_shear * splice_buckling_penalty)
        )

        return SpectralPriorOutput(
            hz=hz,
            omega_rad_s=omega,
            modal_effective_mass_z=eff_mz,
            modal_effective_mass_y=eff_my,
            participation_z=part_z,
            participation_y=part_y,
            stress_mpa=stress_mpa,
            live_deflection_ratio=live_defl_ratio,
            lambda_cr=lambda_cr,
            engineering_release=False,
        )

    def predict_single(self, descriptors: Mapping[str, float] | np.ndarray) -> SpectralPriorOutput:
        """Convenience wrapper evaluating one design."""
        return self.predict_batch(descriptors)


class PriorScale:
    """Nonnegative per-output affine calibration, fitted only on a model's training set.

    A 40 m mode template need not have unit gain on the actual fleet. Both
    residual PI-GPs may estimate that gain. A raw spectral prior never does.
    """

    def __init__(self, enabled=False):
        self.enabled = enabled
        self.offset = 0.
        self.gain = 1.

    def fit(self, prior, targets):
        if self.enabled:
            x = prior - prior.mean(0)
            y = targets - targets.mean(0)
            self.gain = np.maximum(0., np.sum(x*y, axis=0) / np.maximum(np.sum(x*x, axis=0), 1e-12))
            self.offset = targets.mean(0) - self.gain * prior.mean(0)
        return self(prior)

    def __call__(self, prior):
        return self.offset + self.gain * prior


def exact_harmonic_transfer_peaks(
    hz: np.ndarray,
    participation_z: np.ndarray,
    participation_y: np.ndarray,
    *,
    band_hz: tuple[float, float] = BROADBAND_BAND_HZ,
    damping_ratios: tuple[float, ...] = DAMPING_RATIOS,
    n_base_grid: int = 64,
    reference_grid: bool = True,
) -> dict[float, tuple[np.ndarray, np.ndarray]]:
    """Evaluate the EXACT damped harmonic transfer function over ``[f_lo, f_hi]``.

    For each sample ``s`` and damping ratio ``zeta``:
        ``H_k(f; zeta) = -f^2 / (f_k^2 - f^2 + 2j * zeta * f_k * f)``
        ``A_axis(f; zeta) = sum_k H_k(f; zeta) * participation_axis_k^2``
        ``peak_axis = max_{f in [f_lo, f_hi]} |A_axis(f; zeta)|``

    For archived landing coordinates of shape (N, 2, m) or a single (2, m),
    reproduce the reference 7801-point grid plus in-band eigenfrequencies.
    Set reference_grid=False to run both landings through the MC stencil.
    Only take the landing maximum AFTER summing the complex modal residues.
    Using Hz everywhere cancels (2*pi)^2. For a single set of coordinates
    per sample, use a resonant stencil for Monte Carlo propagation.
    """
    hz_arr = np.atleast_2d(np.asarray(hz, dtype=float))
    pz_arr = np.atleast_2d(np.asarray(participation_z, dtype=float))
    py_arr = np.atleast_2d(np.asarray(participation_y, dtype=float))
    f_lo, f_hi = float(band_hz[0]), float(band_hz[1])
    require(0.0 < f_lo < f_hi, f"invalid frequency band: {band_hz!r}")
    if hz_arr.shape[0] == 1 and pz_arr.shape == py_arr.shape == (2, hz_arr.shape[1]):
        pz_arr, py_arr = pz_arr[None], py_arr[None]
    if pz_arr.ndim == 3 or py_arr.ndim == 3:
        require(hz_arr.ndim == 2 and pz_arr.shape == py_arr.shape == (len(hz_arr), 2, hz_arr.shape[1]),
                "two landing coordinates are required for every mode on both axes")
        require(np.isfinite(hz_arr).all() and (hz_arr > 0).all()
                and np.isfinite(pz_arr).all() and np.isfinite(py_arr).all(), "invalid walking spectrum")
        if not reference_grid:
            # Bound temporary arrays even for a large Monte Carlo ensemble.
            pairs = [exact_harmonic_transfer_peaks(
                np.repeat(hz_arr[j:j+64], 2, axis=0),
                pz_arr[j:j+64].reshape(-1, hz_arr.shape[1]),
                py_arr[j:j+64].reshape(-1, hz_arr.shape[1]),
                band_hz=band_hz, damping_ratios=damping_ratios, n_base_grid=n_base_grid)
                for j in range(0, len(hz_arr), 64)]
            return {float(d): tuple(np.concatenate([p[d][a] for p in pairs]).reshape(-1, 2).max(1)
                                    for a in range(2)) for d in damping_ratios}
        result = {float(z): (np.empty(len(hz_arr)), np.empty(len(hz_arr))) for z in damping_ratios}
        base = np.linspace(f_lo, f_hi, 7801)
        for i, f in enumerate(hz_arr):
            w = np.unique(np.r_[base, f[(f >= f_lo) & (f <= f_hi)]])[:, None]
            residues = np.vstack((pz_arr[i], py_arr[i])) ** 2
            for zeta, (z, y) in result.items():
                require(0.0 < zeta < 0.7, "invalid damping ratio")
                transfer = -w*w / (f*f - w*w + 2j*zeta*w*f)
                amplitudes = np.abs(transfer @ residues.T)
                z[i], y[i] = amplitudes[:, :2].max(), amplitudes[:, 2:].max()
        return result
    require(
        hz_arr.shape == pz_arr.shape == py_arr.shape and hz_arr.ndim == 2,
        f"hz, participation_z, participation_y must share 2-D shape, got {hz_arr.shape}, {pz_arr.shape}, {py_arr.shape}",
    )
    n_samples = hz_arr.shape[0]
    hz_safe = np.maximum(hz_arr, 1e-3)
    rz = pz_arr * pz_arr  # (N, m) non-negative collocated modal accelerance residues
    ry = py_arr * py_arr

    base_grid = np.linspace(f_lo, f_hi, int(n_base_grid), dtype=float)
    base_tile = np.broadcast_to(base_grid[None, :], (n_samples, base_grid.size))

    hz2 = hz_safe * hz_safe  # (N, m)
    out: dict[float, tuple[np.ndarray, np.ndarray]] = {}

    def _eval_mag2(freq_mat: np.ndarray, zeta: float) -> tuple[np.ndarray, np.ndarray]:
        f = freq_mat[:, :, None]  # (N, G, 1)
        f2 = f * f
        # Real-arithmetic complex division: -f^2 / (df + i*im) = (-f^2 / (df^2 + im^2)) * (df - i*im)
        df = hz2[:, None, :] - f2
        im = (2.0 * zeta) * (f * hz_safe[:, None, :])
        inv_d2 = -f2 / (df * df + im * im)
        H_re = inv_d2 * df
        H_im = -inv_d2 * im
        re_z = np.sum(H_re * rz[:, None, :], axis=2)
        im_z = np.sum(H_im * rz[:, None, :], axis=2)
        re_y = np.sum(H_re * ry[:, None, :], axis=2)
        im_y = np.sum(H_im * ry[:, None, :], axis=2)
        return re_z * re_z + im_z * im_z, re_y * re_y + im_y * im_y

    rows = np.arange(n_samples, dtype=int)
    refine_offsets = np.array([-0.12, -0.05, -0.015, 0.0, 0.015, 0.05, 0.12], dtype=float)

    for zeta_raw in damping_ratios:
        zeta = float(zeta_raw)
        require(0.0 < zeta < 0.7, f"damping ratio must be in (0, 0.7), got {zeta}")
        peak_scale = 1.0 / math.sqrt(1.0 - 2.0 * zeta * zeta)
        hz_peak = hz_safe * peak_scale
        # Inject exact single-mode resonance peak + tight Lorentzian-dome offsets.
        injected = np.concatenate(
            [
                base_tile,
                np.clip(hz_peak, f_lo, f_hi),
                np.clip(hz_peak * (1.0 - 0.06 * zeta), f_lo, f_hi),
                np.clip(hz_peak * (1.0 + 0.06 * zeta), f_lo, f_hi),
                np.clip(hz_peak * (1.0 - 0.25 * zeta), f_lo, f_hi),
                np.clip(hz_peak * (1.0 + 0.25 * zeta), f_lo, f_hi),
            ],
            axis=1,
        )  # (N, G)

        mag2_z, mag2_y = _eval_mag2(injected, zeta)
        idx_z = np.argmax(mag2_z, axis=1)
        idx_y = np.argmax(mag2_y, axis=1)
        best_z2 = mag2_z[rows, idx_z]
        best_y2 = mag2_y[rows, idx_y]

        # Vectorized local stencil + parabolic vertex refinement around winning peaks (~20 us).
        f0_z = injected[rows, idx_z]
        f0_y = injected[rows, idx_y]
        f_ref_z = np.clip(f0_z[:, None] * (1.0 + zeta * refine_offsets[None, :]), f_lo, f_hi)
        f_ref_y = np.clip(f0_y[:, None] * (1.0 + zeta * refine_offsets[None, :]), f_lo, f_hi)

        rz_ref, _ = _eval_mag2(f_ref_z, zeta)
        _, ry_ref = _eval_mag2(f_ref_y, zeta)

        # Quadratic interpolation through best interior stencil triplet for continuous peak accuracy.
        def _parabolic_peak(f_grid: np.ndarray, y_grid: np.ndarray, floor_max: np.ndarray, axis_is_z: bool) -> np.ndarray:
            k = np.argmax(y_grid, axis=1)
            peak_val = np.maximum(floor_max, y_grid[rows, k])
            k_mid = np.clip(k, 1, f_grid.shape[1] - 2)
            x1 = f_grid[rows, k_mid - 1]
            x2 = f_grid[rows, k_mid]
            x3 = f_grid[rows, k_mid + 1]
            y1 = y_grid[rows, k_mid - 1]
            y2 = y_grid[rows, k_mid]
            y3 = y_grid[rows, k_mid + 1]
            denom = (x1 - x2) * (x1 - x3) * (x2 - x3)
            # Lagrange quadratic vertex x_v; guard degenerate/flat stencils cleanly.
            num_a = x3 * (y2 - y1) + x2 * (y1 - y3) + x1 * (y3 - y2)
            num_b = x3 * x3 * (y1 - y2) + x2 * x2 * (y3 - y1) + x1 * x1 * (y2 - y3)
            valid = (np.abs(denom) > 1e-18) & (np.abs(num_a) > 1e-18)
            xv = np.where(valid, -num_b / np.where(valid, 2.0 * num_a, 1.0), x2)
            xv = np.clip(xv, np.minimum(x1, x3), np.maximum(x1, x3))
            xv_clipped = np.clip(xv, f_lo, f_hi)[:, None]
            z_v, y_v = _eval_mag2(xv_clipped, zeta)
            val_v = z_v[:, 0] if axis_is_z else y_v[:, 0]
            return np.sqrt(np.maximum(peak_val, val_v))

        peak_z = _parabolic_peak(f_ref_z, rz_ref, best_z2, True)
        peak_y = _parabolic_peak(f_ref_y, ry_ref, best_y2, False)
        out[zeta] = (peak_z, peak_y)

    return out


def exact_broadband_frf_single(
    hz: Sequence[float] | np.ndarray,
    participation_z: Sequence[float] | np.ndarray,
    participation_y: Sequence[float] | np.ndarray,
    *,
    band_hz: tuple[float, float] = BROADBAND_BAND_HZ,
    damping_ratios: tuple[float, ...] = DAMPING_RATIOS,
    n_grid: int = 1201,
) -> dict[str, Any]:
    """Evaluate exact broadband FRF peaks and governing frequencies for one design."""
    hz_1d = np.asarray(hz, dtype=float).reshape(1, -1)
    pz_1d = np.atleast_2d(np.asarray(participation_z, dtype=float))
    py_1d = np.atleast_2d(np.asarray(participation_y, dtype=float))
    peaks = exact_harmonic_transfer_peaks(
        hz_1d,
        pz_1d,
        py_1d,
        band_hz=band_hz,
        damping_ratios=damping_ratios,
        n_base_grid=n_grid,
    )
    z_by_damping: dict[str, float] = {}
    y_by_damping: dict[str, float] = {}
    for zeta, (pz_pk, py_pk) in peaks.items():
        key = f"{zeta * 100.0:.1f}"
        z_by_damping[key] = float(pz_pk[0])
        y_by_damping[key] = float(py_pk[0])
    nom_key = f"{NOMINAL_DAMPING_RATIO * 100.0:.1f}"
    return {
        "band_hz": [float(band_hz[0]), float(band_hz[1])],
        "broadband_z_acc": z_by_damping.get(nom_key, float(next(iter(z_by_damping.values())))),
        "broadband_y_acc": y_by_damping.get(nom_key, float(next(iter(y_by_damping.values())))),
        "broadband_z_by_damping": z_by_damping,
        "broadband_y_by_damping": y_by_damping,
        "engineering_release": False,
    }


def prior_response_matrix(
    prior: EulerTimoshenkoSpectralPrior,
    descriptors: Sequence[Mapping[str, float]] | np.ndarray,
    *,
    band_hz: tuple[float, float] = BROADBAND_BAND_HZ,
    damping_ratio: float = NOMINAL_DAMPING_RATIO,
    n_base_grid: int = 128,
) -> np.ndarray:
    """Compute baseline 5-channel response matrix from the unfitted spectral prior.

    Columns follow ``RESPONSE_CHANNELS``:
    ``(stress_mpa, live_deflection_ratio, broadband_z_acc, broadband_y_acc, lambda_cr)``.
    """
    state = prior.predict_batch(descriptors)
    frf = exact_harmonic_transfer_peaks(
        state.hz,
        state.participation_z,
        state.participation_y,
        band_hz=band_hz,
        damping_ratios=(damping_ratio,),
        n_base_grid=n_base_grid,
    )
    peak_z, peak_y = frf[float(damping_ratio)]
    return np.column_stack(
        (
            state.stress_mpa,
            state.live_deflection_ratio,
            peak_z,
            peak_y,
            state.lambda_cr,
        )
    )
