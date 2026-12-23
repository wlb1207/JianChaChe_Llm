"""Ch. 5 PI-GP v4. No writes, solver, material fitting or online learning.

The design prior describes the proposed steel subassemblies. The observation
model describes which domains actually receive MAT1/MAT2 in 0A-3A. Keep the
two inventories separate, including for a completely unseen material split.
"""
from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from scipy.linalg import cho_factor, cho_solve

import clean_pigp_v3 as v3
from cross_layout_pigp import compute_cross_layout_physics_and_features as cross_layout
from wave3a_evidence import _structure_fingerprint

HERE = Path(__file__).resolve().parent
DATASET = HERE / "wave4c_clean_dataset.csv"
TARGETS = tuple(v3.TARGETS)
CONSTRAINTS = dict(v3.CONSTRAINTS)
MATERIALS = ("6061-T6", "Q460C", "Q355B")
OOD = "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY"
BASE_ANGLE = v3.BASE_ANGLE_DEG
COUNTS = ("n1", "n2", "n2_left", "n2_right")
FLAGS = ("half_bay_left", "half_bay_right", "measured_web_override")
NUMERIC = ("inner_delta_mm arm_delta_mm upper_b upper_h upper_t lower_b lower_h lower_t "
           "web_t col70_t tower_t t_plate_mid t_plate_inc t_plate_kick plate_mat_ratio "
           "live_total_n wind_q_pa arm_angle_deg portal7_offset_mm").split()
INPUTS = (*COUNTS, *FLAGS, *NUMERIC, "brace_topology", "material")
FEATURE_NAMES = (*v3.FEATURE_NAMES, "half_left", "half_right", "rotated_arm",
                 "frxfr", "k_brace", "x_brace", "side_controlled_frame")
# Dimensionless engineering scales, set independently of all observations.
# Duplicate/constant encodings are retained for v3 interoperability only.
LENGTHS = np.array([.5, .5, 1.5, 1.5, 1.5, 2., .4, .4, 1., .25, .25, .4, .7,
                    .5, 1., .2, 1., np.inf, .5, np.inf, 1., 2., 2., 1., 1., 1., 1., 1.])
VOLUME_LENGTHS = LENGTHS.copy()
VOLUME_LENGTHS[-1] = np.inf  # rotation changes the volume approximation
RESPONSE_LENGTHS = LENGTHS.copy()
RESPONSE_LENGTHS[FEATURE_NAMES.index("rotated_arm")] = np.inf  # joint regime, not nominal angle
NOISE = .04
Row = dict[str, Any]


def flag(value: Any) -> float:
    """Binary CSV/native input. Never interpret a nonempty string by truthiness."""
    if isinstance(value, str):
        value = value.strip().casefold()
        if value in ("", "false"):
            return 0.
        if value == "true":
            return 1.
    if isinstance(value, (bool, int, float, str, np.number, np.bool_)):
        v = float(value)
        if v in (0., 1.):
            return 1. if v == 1. else 0.
    raise ValueError(f"Expected an explicit binary field, got {value!r}")


def project(row: Row) -> Row:
    """Whitelist input fields; no ID, registration, solution or audit statistic."""
    return {k: row[k] for k in (*INPUTS, "material_profile") if k in row}


def native(row: Row) -> Row:
    x = project(row)
    profile = x.get("material_profile", {})
    if not isinstance(profile, dict):
        raise ValueError("Expected a material profile mapping")
    grade = v3._grade(x)
    # In the 3A aluminium card the guard switches too. Do not silently
    # interpret an arbitrary zone combination as this measured population.
    expected_guard = grade if grade == "6061-T6" else "Q355B"
    if (grade not in MATERIALS or str(x.get("material", grade)).strip().upper() != grade
            or any(str(profile.get(zone, expected)).strip().upper() != expected
                   for zone, expected in (("portal", "Q355B"), ("plate", "Q355B"), ("guard", expected_guard)))):
        raise ValueError("Uncalibrated material or zone combination")
    if "plate_mm" in profile:
        for k, value in zip(("t_plate_mid", "t_plate_inc", "t_plate_kick"), profile["plate_mm"], strict=True):
            if float(x.setdefault(k, value)) != float(value):
                raise ValueError("Inconsistent plate thickness")
    x.setdefault("n1", 4)
    x.setdefault("n2", 5)
    for key in COUNTS:
        value = float(x.get(key, x["n2"]))
        if not value.is_integer() or value < 1:
            raise ValueError(key)
        x[key] = int(value)
    for key in FLAGS:
        x[key] = bool(flag(x.get(key, key == "measured_web_override")))
    defaults = dict(inner_delta_mm=0., arm_delta_mm=0., upper_b=70., upper_h=70.,
                    upper_t=5., web_t=5., col70_t=5., tower_t=5., t_plate_mid=4.,
                    t_plate_inc=4., t_plate_kick=4., plate_mat_ratio=1., live_total_n=20000.,
                    wind_q_pa=125., arm_angle_deg=BASE_ANGLE, portal7_offset_mm=0.)
    for key in NUMERIC:
        x[key] = float(x.get(key, x.get(key.replace("lower_", "upper_"), defaults.get(key))))
        if not math.isfinite(x[key]):
            raise ValueError(f"Non-finite {key}")
    x.setdefault("brace_topology", "standard")
    if x["brace_topology"] not in v3.TOPOLOGY_CODE:
        raise ValueError("Unknown brace topology")
    x["material"] = grade
    for zone in ("upper", "lower"):
        if not 0. < 2 * x[zone + "_t"] < min(x[zone + "_b"], x[zone + "_h"]):
            raise ValueError("Invalid chord")
    if not (0 < x["web_t"] < 25 and 0 < x["tower_t"] < 25 and 0 < x["col70_t"] < 35):
        raise ValueError("Invalid wall thickness")
    return x


def fingerprint(row: Row) -> str:
    x = native(row)
    return _structure_fingerprint({"chord_mm": [x["upper_" + k] for k in "bht"]}, x)


def _validate_training(rows):
    v3.validate_clean_rows(rows)
    if len({r["case_id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate case ID")
    for row in rows:
        receipt = json.loads(row["archive_receipt"])
        if (not re.fullmatch("[0-9a-f]{64}", row["rst_sha256"])
                or receipt["case_archived"] < 1 or receipt["case_unconfirmed"] or receipt["case_pending"]
                or fingerprint(row) != row["structure_fingerprint"]
                or not all(math.isfinite(float(row[k])) and float(row[k]) >= 0 for k in
                           ("max_force_error_n", "max_moment_error_nmm", "global_beam_gap_mm"))):
            raise ValueError("Invalid clean row: " + row["case_id"])
        observations(row)


def load_rows() -> list[Row]:
    with DATASET.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 56:
        raise ValueError("Expected 56 Wave 4C cases")
    _validate_training(rows)
    return rows


# Steel kg = sum(length_mm * section_area_mm2) * 7.85e-6, before FE analysis.
# Reference and single-bay differences from build_spliced_wireframe, checked
# directly in the tests. 21/22 use the measured oblique HREC projections.
BEAM_GROUPS = ("upper", "lower", "web", "col70", "web_fixed", "tower", "guard", "flanges")
REFERENCE = np.array([577.099984, 543.533705, 1262.254884, 182.821226, 465.579647,
                      805.420815, 208.340965, 249.722862])
MID_BAY = np.array([21.4305, 21.4305, 98.186108, 0., 4.5216, 0., 10.68228, 0.])
ARM_PAIR = np.array([49.800426, 49.800426, 133.787698, 0., 42.416018, 0., 24.823597, 0.])
ARM_PER_MM = np.array([.04082, .04082, 0., 0., .02826, 0., .0203472, 0.])
STEEL_KG_MM3 = 7.85e-6


def _area(b, h, t):
    return b * h - (b - 2*t) * (h - 2*t)


def mass_components(sample: Row) -> Row:
    """Linearized volume takeoff. No access to any historical SOLVE or response."""
    x = native(sample)
    mid = x["n1"] - 4
    arm = (x["n2_left"] + x["n2_right"] + .5*(x["half_bay_left"] + x["half_bay_right"])) / 2
    delta, da = x["inner_delta_mm"], x["arm_delta_mm"]
    kg = REFERENCE + mid * MID_BAY + (arm - 5) * ARM_PAIR + da * ARM_PER_MM
    # Two continuous inner spans extend horizontal members. Uprights do not stretch.
    kg[[0, 1, 6]] += 2 * delta / 1050 * MID_BAY[[0, 1, 6]]
    for i, zone in enumerate(("upper", "lower")):
        kg[i] *= _area(*(x[zone + "_" + k] for k in "bht")) / 1300.
    kg[2] *= _area(50, 50, x["web_t"]) / 900.
    kg[3] *= _area(70, 70, x["col70_t"]) / 1300.
    kg[5] *= _area(50, 50, x["tower_t"]) / 900.
    parts = dict(zip(BEAM_GROUPS, kg.tolist(), strict=True))
    # P35: exact plan width. P17/P11/P16/P18: the sealed cross-layout
    # reference split. Kick plates and end covers follow MASS21 R22..R25.
    parts["mid_plate"] = (7940 + 1050*mid + 2*delta) * 1270 * x["t_plate_mid"] * STEEL_KG_MM3
    parts["stair_platform"] = (460 * (1 + (1220*(arm-5)+da)/6375) + 215.86) * x["t_plate_inc"]/4
    parts["kick"] = 2000 * round(.04772 * (arm + da/1220) / 5, 5) * x["t_plate_kick"]/4
    parts["end_covers"] = 26.03
    parts["portal_seat"] = 4 * (120*180 - 2*(22*18 + math.pi*11**2)) * x["portal7_offset_mm"] * STEEL_KG_MM3
    switched = math.fsum(parts[k] for k in BEAM_GROUPS[:5])
    fixed = math.fsum(v for k, v in parts.items() if k not in BEAM_GROUPS[:5])
    ratio = 2700 / 7850 if x["material"] == "6061-T6" else 1.
    prior = switched * ratio + fixed
    # Measurement equation only. In the locked APDL, SEC14/16/17 and R26
    # actually use MAT1/truss_rho, SEC15 uses the switching guard card.
    # Do not misrepresent this as the mass of the fixed-steel design.
    extra = math.fsum(parts[k] for k in ("tower", "flanges", "guard", "portal_seat"))
    observed = prior + (ratio - 1) * extra
    return dict(steel_components_kg=parts, m_switched_truss=switched, m_fixed_steel=fixed,
                rho_ratio=ratio, m_prior=prior, apdl_extra_switched_steel_kg=extra,
                apdl_log_offset=math.log(observed / prior))


def physics_prior(sample: Row) -> Row:
    x = native(sample)
    mass = mass_components(x)
    base, f = cross_layout(dict(x, material="Q355B"))
    e = 69000/206000 if x["material"] == "6061-T6" else 1.
    f[5] = math.log(e)
    angle = math.radians(x["arm_angle_deg"] - BASE_ANGLE)
    topo = x["brace_topology"]
    asym = x["n2_right"] - x["n2_left"]
    left, right = x["half_bay_left"], x["half_bay_right"]
    features = [*f.tolist(), math.sin(angle), math.cos(angle), v3.TOPOLOGY_CODE[topo]/3.,
                asym/4., float(left or right), x["portal7_offset_mm"]/100.,
                float(left), float(right), float(abs(angle) > 1e-9),
                *(float(topo == k) for k in ("FRXFR", "K_BRACE", "X_BRACE")),
                float(abs(angle) > 1e-9 or topo != "standard" or asym != 0 or left or right)]
    # Treat one overhang as a uniform beam plus a loaded tip. Relative to
    # the same resultant at the tip, UDL coefficients are 3/8 for compliance
    # and 1/2 for root moment. Do not rescale the LC5 live increment.
    span, cant = base["l_span_mm"], base["l_cant_mm"]
    g, live = 9.80665, x["live_total_n"]
    parts = mass["steel_components_kg"]
    ends = parts["tower"] + parts["end_covers"]
    frac = cant / (span + 2*cant)
    switched = g * frac * mass["m_switched_truss"]
    fixed = g * frac * (mass["m_fixed_steel"] - ends)
    point = .5 * (live + g * ends)

    def load_ratio(c):
        return (point + c*(fixed + mass["rho_ratio"]*switched)) / (point + c*(fixed + switched))

    def loaded_reaction(length):
        # Symmetric dead load, half live at midspan and half at one tip.
        return .5*(g*mass["m_prior"] + live) + .5*live*(.5 + cant/length)

    defl = base["lc2_defl"] * load_ratio(3/8) / e
    stress = base["lc2_stress"] * load_ratio(.5) * loaded_reaction(span)/loaded_reaction(4200.)
    tip = base["lc5_defl"] / e
    priors = [mass["m_prior"], defl, defl, stress, tip, max(defl, tip), stress]
    return dict(features=features, feature_names=list(FEATURE_NAMES), mass=mass,
                responses=dict(zip(TARGETS, priors, strict=True)))


def observations(row: Row) -> np.ndarray:
    values = np.array([v3._target_value(row, t) for t in TARGETS])
    if not all(math.isfinite(float(row[t])) and abs(float(row[t])) == v
               for t, v in zip(TARGETS, values, strict=True)):
        raise ValueError("Non-positive or invalid response")
    return values


def _inputs(row: Row):
    p = physics_prior(project(row))
    return (np.array(p["features"]), np.array([p["responses"][t] for t in TARGETS]),
            np.array([p["mass"]["apdl_log_offset"]] + [0.] * (len(TARGETS)-1)))


def _kernel(x, z):
    return np.stack([1. + v3._kernel(x, z, ell) for ell in (VOLUME_LENGTHS, RESPONSE_LENGTHS)])


def rank95(n: int) -> int:
    """Integer ceiling, never interpolated or silently clipped to n."""
    return (95 * (n + 1) + 99) // 100


def _order(a: np.ndarray, k: int) -> np.ndarray:
    if k > len(a):
        return np.full(a.shape[1:], np.inf)
    return np.partition(a, k - 1, axis=0)[k - 1]


@dataclass
class _Posterior:
    precision: np.ndarray
    alpha: np.ndarray
    scale: np.ndarray

    @classmethod
    def fit(cls, kernel, y):
        n = len(y)
        factors = [cho_factor(gram + np.eye(n) * NOISE**2, lower=True) for gram in kernel]
        precision = np.stack([cho_solve(factor, np.eye(n)) for factor in factors])
        alpha = np.column_stack((cho_solve(factors[0], y[:, :1]), cho_solve(factors[1], y[:, 1:])))
        scale = np.sqrt(np.maximum(1e-12, (y * alpha).mean(axis=0)))
        return cls(precision, alpha, scale)

    def predict(self, k):
        sd = [math.sqrt(max(NOISE**2, 2 + NOISE**2 - v @ inv @ v))
              for v, inv in zip(k, self.precision, strict=True)]
        mean = np.empty_like(self.scale)
        mean[0] = k[0] @ self.alpha[:, 0]
        mean[1:] = k[1] @ self.alpha[:, 1:]
        return mean, np.repeat(sd, [1, len(TARGETS)-1]) * self.scale


@dataclass
class CalibratedPiGp:
    features: np.ndarray
    fingerprints: tuple[str, ...]
    posterior: _Posterior
    inner: list[_Posterior]
    loo_mean: np.ndarray
    loo_sigma: np.ndarray
    signed: np.ndarray

    @classmethod
    def fit(cls, rows: Sequence[Row]) -> "CalibratedPiGp":
        _validate_training(rows)
        if len(rows) < 4:
            raise ValueError("At least four independent examples required")
        x, prior, offset = map(np.stack, zip(*(_inputs(r) for r in rows)))
        residual = np.log(np.stack([observations(r) for r in rows]) / prior)
        centered = residual - offset
        gram = _kernel(x, x)
        inner, mu, sigma = [], [], []
        for i in range(len(x)):
            keep = np.arange(len(x)) != i
            # True refits: neither a target scale nor a feature normalizer is
            # learned on the omitted example. Only deterministic k(x,x') is shared.
            fold = _Posterior.fit(gram[:, keep][:, :, keep], centered[keep])
            m, s = fold.predict(gram[:, i, keep])
            inner.append(fold)
            mu.append(offset[i] + m)
            sigma.append(s)
        mu, sigma = np.stack(mu), np.stack(sigma)
        return cls(x, tuple(r["structure_fingerprint"] for r in rows),
                   _Posterior.fit(gram, centered), inner, mu, sigma, (residual - mu) / sigma)

    def predict(self, sample: Row) -> Row:
        x, prior, offset = _inputs(sample)
        k = _kernel(self.features, x[None, :])[:, :, 0]
        center, sd = self.posterior.predict(k)
        n = len(self.features)
        # Take order statistics of endpoints at THIS x, including the variation
        # of both location and scale across leave-one-out fits (Jackknife+).
        m, s = map(np.stack, zip(*(fit.predict(np.delete(k, i, axis=1))
                                   for i, fit in enumerate(self.inner))))
        q = rank95(n)
        radii = s * np.abs(self.signed)
        lower = -_order(-m + radii, q)
        upper = _order(m + radii, q)
        ucb = _order(m + s * self.signed, q)
        points = prior * np.exp(offset + np.stack([center, lower, upper, ucb]))
        responses = {t: dict(mean=float(a), lower95=float(b), upper95=float(c),
                             ucb95=float(d), sigma_log=float(sd[j]))
                     for j, (t, (a, b, c, d)) in enumerate(zip(TARGETS, points.T, strict=True))}
        return dict(features=x.tolist(), responses=responses,
                    relative_uncertainty=float(max(sd)))

    def gate(self, sample: Row) -> Row:
        reject = dict(status=OOD, allow_surrogate_decision=False, requires_direct_ansys=True,
                      prediction=None)
        try:
            x = native(sample)
        except (ValueError, ArithmeticError, TypeError, KeyError):
            return dict(reject, reason="UNCALIBRATED_MATERIAL_OR_INVALID_INPUT")
        domain = {**v3.DOMAIN, "lower_b": (60, 120), "lower_h": (60, 120), "lower_t": (5, 6),
                  "web_t": (5, 6), "n2_left": (3, 7), "n2_right": (3, 7),
                  "col70_t": (5, 5), "tower_t": (5, 5), "plate_mat_ratio": (1, 1),
                  "t_plate_mid": (4, 6), "t_plate_inc": (4, 6), "t_plate_kick": (4, 6),
                  "portal7_offset_mm": (0, 20)}
        for key, (lo, hi) in domain.items():
            if not lo <= x["arm_angle_deg" if key == "angle_deg" else key] <= hi:
                return dict(reject, reason="OUTSIDE_" + key.upper())
        if (not x["measured_web_override"] or (x["n1"] < 3 and x["inner_delta_mm"] != 0)
                or any(x["upper_"+k] != x["lower_"+k] for k in "bht")):
            return dict(reject, reason="UNSUPPORTED_3A_CONFIGURATION")
        if rank95(len(self.features)) > len(self.features):
            return dict(reject, reason="INSUFFICIENT_FINITE_CALIBRATION_RANK")
        pred = self.predict(x)
        scale = self.features.std(axis=0)
        z = (self.features - pred["features"]) / np.where(scale < 1e-8, 1., scale)
        nearest = float(np.linalg.norm(z / math.sqrt(2), axis=1).min())
        r = math.sqrt(5.) * nearest
        corr = (1 + r + r*r/3) * math.exp(-r)
        if corr < .12 or nearest > 6.:
            return dict(reject, reason="SPARSE_SUPPORT", max_kernel_correlation=corr)
        ok = corr >= .35 and nearest <= 3.5 and pred["relative_uncertainty"] <= .55
        return dict(status="IN_DOMAIN_HIGH_CONFIDENCE" if ok else "BORDERLINE_ACTIVE_VERIFY_REQUIRED",
                    allow_surrogate_decision=ok, requires_direct_ansys=not ok,
                    max_kernel_correlation=corr, prediction=pred)


# Boxes are design scenarios, not random-variable distributions. Select on
# the worst normalized one-sided margin, not on an FE label or a GP mean.
BOXES = (
    ("D_4x7", 4, 7, 70., (-25., 25.), "lc2_global_uymin_mm"),
    ("S_2x5", 2, 5, 60., (0.,), "lc2_peak_stress_mpa"),
)


def search_mpp(model: CalibratedPiGp, rows: Sequence[Row]) -> list[Row]:
    from itertools import product
    original = {r["structure_fingerprint"] for r in rows}
    if set(model.fingerprints) != original:
        raise ValueError("Search must use the specified clean training pool")
    seen = set(original)
    searches = []
    for name, n1, n2, side, inner, target in BOXES:
        nominal = native(dict(n1=n1, n2=n2, upper_b=side, upper_h=side, upper_t=6.))
        if fingerprint(nominal) in seen:
            raise ValueError("Nominal structure already in the pool")
        corners = []
        for t, a, delta in product((5.7, 6.), (-50., 50.), inner):
            x = dict(nominal, upper_t=t, lower_t=t, arm_delta_mm=a, inner_delta_mm=delta)
            fp = fingerprint(x)
            if fp in seen:
                raise ValueError("Duplicate MPP structure")
            seen.add(fp)
            gate = model.gate(x)
            if gate["status"] == OOD:
                raise ValueError(f"Unsupported search corner: {fp}")
            pred = gate.pop("prediction")["responses"]
            g = {k: 1 - pred[k]["ucb95"]/limit for k, limit in CONSTRAINTS.items()}
            control = min(g, key=g.get)
            corners.append(dict(inputs=x, structure_fingerprint=fp, gate=gate, responses=pred,
                                margins=g, control=control, min_margin=g[control]))
        corners.sort(key=lambda c: (c["min_margin"], c["structure_fingerprint"]))
        if corners[0]["control"] != target:
            raise ValueError("The two intended governing mechanisms were not recovered")
        searches.append(dict(case_id=name, nominal=nominal, nominal_fingerprint=fingerprint(nominal),
                             target=target, box=dict(coupled_chord_t_mm=[5.7, 6.],
                             arm_delta_mm=[-50., 50.], inner_delta_mm=list(inner)),
                             corners=corners, selected_fingerprint=corners[0]["structure_fingerprint"]))
    return searches
