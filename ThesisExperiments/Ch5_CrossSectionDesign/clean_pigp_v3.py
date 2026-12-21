"""Clean 0A-3A cross-layout PI-GP with explicit calibration and OOD gates.

The module consumes only rows carrying a verified 11-step ANSYS registration or a
seed record whose old registration is independently rechecked against the 0A-3A
load convention.  It never reads the legacy Ch3 template as a fallback source.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

CONVENTION_VERSION = "0A-3A"
BASE_ANGLE_DEG = math.degrees(math.atan2(28.0, 45.0))
Z95 = 1.959963984540054
Z95_ONE_SIDED = 1.6448536269514722
LOCAL_NEIGHBOR_COUNT = 2
LOCAL_KERNEL_LENGTHSCALE_MULTIPLIER = 10.0
CONFORMAL_MIN_SCALE = 1.15

FEATURE_NAMES = [
    "ln_r_area_up", "ln_r_area_lo", "ln_r_ix_up", "ln_r_ix_lo", "ln_r_iy",
    "ln_r_e", "ln_r_web", "ln_r_tower", "ln_r_plate_areal", "ln_r_live",
    "ln_r_wind", "ln_r_cant", "ln_r_span", "rel_inner_delta", "is_measured_web",
    "sin_angle_delta", "cos_angle_delta", "topology_code", "n2_asymmetry",
    "half_section_flag", "portal7_offset_ratio",
]
TARGETS = [
    "mass_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm",
    "lc2_peak_stress_mpa", "lc5_uytip_mm", "governing_down_mm", "combo_b_peak_mpa",
]
CONSTRAINTS = {
    "lc2_global_uymin_mm": 48.0,
    "lc5_uytip_mm": 18.2,
    "lc2_peak_stress_mpa": 239.9,
    "combo_b_peak_mpa": 239.9,
}
TOPOLOGY_CODE = {"standard": 0.0, "FRXFR": 1.0, "K_BRACE": 2.0, "X_BRACE": 3.0}
DOMAIN = {
    "n1": (2.0, 7.0), "n2": (3.0, 7.0), "inner_delta_mm": (-250.0, 250.0),
    "arm_delta_mm": (-200.0, 250.0), "upper_b": (60.0, 120.0),
    "upper_h": (60.0, 120.0), "upper_t": (5.0, 6.0), "wind_q_pa": (125.0, 125.0),
    "live_total_n": (20000.0, 20000.0), "angle_deg": (30.0, 42.0),
}


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _target_value(row: dict[str, Any], target: str) -> float:
    """Return a positive response magnitude while preserving signed raw fields."""
    value = _finite(row.get(target), 0.0)
    if target in {"lc2_beam_uymin_mm", "lc2_global_uymin_mm", "lc5_uytip_mm", "governing_down_mm"}:
        value = abs(value)
    return max(1e-9, value)


def validate_clean_rows(rows: Sequence[dict[str, Any]]) -> None:
    """Reject rows that do not carry the 0A-3A provenance contract."""
    required = ("case_id", "rst_sha256", "archive_receipt", "archive_status", "structure_fingerprint")
    fingerprints: set[str] = set()
    for index, row in enumerate(rows):
        if row.get("classification", "CLEAN_0A_3A") != "CLEAN_0A_3A":
            raise ValueError(f"row {index} is not classified CLEAN_0A_3A")
        if any(not str(row.get(key, "")).strip() for key in required):
            raise ValueError(f"row {index} is missing clean provenance")
        if str(row.get("archive_status", "")).upper() != "ARCHIVED":
            raise ValueError(f"row {index} is not ARCHIVED")
        if str(row.get("archive_receipt", "")).lower() in {"", "none", "null"}:
            raise ValueError(f"row {index} has no archive receipt")
        if float(row.get("max_force_error_n", 1.0)) > 0.01:
            raise ValueError(f"row {index} exceeds force equilibrium gate")
        if float(row.get("max_moment_error_nmm", 2.0)) > 2.0:
            raise ValueError(f"row {index} exceeds moment equilibrium gate")
        if float(row.get("global_beam_gap_mm", 1e9)) > 5.0:
            raise ValueError(f"row {index} exceeds global-beam health gate")
        fingerprint = str(row["structure_fingerprint"])
        if fingerprint in fingerprints:
            raise ValueError(f"duplicate structure fingerprint at row {index}")
        fingerprints.add(fingerprint)


# Preserve the original 0A-3A feature calculation for every training row.
_TRAINING_MATERIALS = {"Q355B", "Q460C", "6061-T6"}


def _grade(sample):
    return str((sample.get("material_profile") or {}).get("truss", sample.get("material", "Q355B"))).strip().upper()


def _unseen_material(sample):
    profile = sample.get("material_profile") or {}
    return (_grade(sample) not in _TRAINING_MATERIALS or
            str(sample.get("material", _grade(sample))).strip().upper() != _grade(sample) or
            any(str(profile.get(zone, "Q355B")).strip().upper() != "Q355B" for zone in ("portal", "plate", "guard")))


def _base_prior(sample: dict[str, Any]) -> tuple[dict[str, float], np.ndarray]:
    """Use the sealed cross-layout mechanics prior and extend its feature vector."""
    from cross_layout_pigp import compute_cross_layout_physics_and_features

    material = _grade(sample)
    card = None
    if material in _TRAINING_MATERIALS:
        base, old_features = compute_cross_layout_physics_and_features(dict(sample, material="Q355B"))
        e_ratio, rho_ratio = ((69000.0 / 206000.0, 2700.0 / 7850.0) if material == "6061-T6" else (1.0, 1.0))
    else:
        from section_materials import material_cards
        card = material_cards().get(material)
        if card is None:
            raise ValueError("Unknown or rejected material card")
        # E and rho enter the stiffness and self-weight model once. Yield governs
        # utilization, not elastic stress at a fixed load.
        props = (card["elasticModulusMpa"], card["densityKgPerM3"], card["allowableComboBMpa"],
                 card["family"] == "Aluminum")
        base, old_features = compute_cross_layout_physics_and_features(sample, material_properties=props)
        e_ratio = rho_ratio = 1.0
    n2_left = _finite(sample.get("n2_left", sample.get("n2", 5)), 5.0)
    n2_right = _finite(sample.get("n2_right", sample.get("n2", 5)), 5.0)
    angle = _finite(sample.get("arm_angle_deg", BASE_ANGLE_DEG), BASE_ANGLE_DEG)
    angle_factor = 1.0 + 0.0025 * abs(angle - BASE_ANGLE_DEG)
    topology = str(sample.get("brace_topology", "standard"))
    stiff_factor = {"standard": 1.0, "FRXFR": 0.99, "K_BRACE": 1.03, "X_BRACE": 0.97}.get(topology, 1.0)
    layout_factor = angle_factor * (1.0 + 0.012 * abs(n2_left - n2_right))
    mass = base["mass"] * rho_ratio * (1.0 + 0.008 * TOPOLOGY_CODE.get(topology, 0.0))
    lc2_defl = base["lc2_defl"] * (1.0 / max(0.25, e_ratio)) * layout_factor / stiff_factor
    lc5_defl = base["lc5_defl"] * (1.0 / max(0.25, e_ratio)) * layout_factor / stiff_factor
    stress = base["lc2_stress"] * (1.0 + 0.01 * abs(n2_left - n2_right)) / max(0.75, stiff_factor)
    f1 = base["modal_f1"] * math.sqrt(max(0.25, e_ratio / max(0.25, rho_ratio)))
    prior = {
        "mass_kg": mass, "lc2_beam_uymin_mm": lc2_defl, "lc2_global_uymin_mm": lc2_defl * 1.03,
        "lc2_peak_stress_mpa": stress, "lc5_uytip_mm": lc5_defl,
        "governing_down_mm": max(lc2_defl * 1.03, lc5_defl), "combo_b_peak_mpa": stress * 1.05,
        "modal_f1": f1,
    }
    if card:
        prior.update(elastic_modulus_mpa=card["elasticModulusMpa"], density_kg_m3=card["densityKgPerM3"],
                     yield_strength_mpa=card["yieldStrengthMpa"], yield_utilization=stress / card["yieldStrengthMpa"])
    extra = np.array([
        math.sin(math.radians(angle - BASE_ANGLE_DEG)),
        math.cos(math.radians(angle - BASE_ANGLE_DEG)),
        TOPOLOGY_CODE.get(topology, 0.0) / 3.0,
        (n2_right - n2_left) / 4.0,
        float(bool(sample.get("half_bay_left", 0) or sample.get("half_bay_right", 0))),
        _finite(sample.get("portal7_offset_mm", 0.0)) / 100.0,
    ])
    return prior, np.r_[old_features, extra]


def physics_prior(sample: dict[str, Any]) -> dict[str, Any]:
    prior, features = _base_prior(sample)
    return {"responses": prior, "features": features.tolist(), "feature_names": FEATURE_NAMES}


def _kernel(a: np.ndarray, b: np.ndarray, lengthscales: np.ndarray) -> np.ndarray:
    d = (a[:, None, :] - b[None, :, :]) / np.maximum(lengthscales, 1e-8)
    r = np.sqrt(np.sum(d * d, axis=2))
    s = math.sqrt(5.0) * r
    return (1.0 + s + 5.0 * r * r / 3.0) * np.exp(-s)


@dataclass
class CleanPiGpModel:
    features: np.ndarray
    targets: dict[str, np.ndarray]
    feature_mean: np.ndarray
    feature_std: np.ndarray
    lengthscales: np.ndarray
    noise: float = 0.04
    conformal_scales: dict[str, float] | None = None

    @classmethod
    def fit(cls, rows: Sequence[dict[str, Any]], *, noise: float = 0.04) -> "CleanPiGpModel":
        if len(rows) < 4:
            raise ValueError("0A-3A clean PI-GP needs at least four verified rows")
        validate_clean_rows(rows)
        x = np.asarray([physics_prior(r)["features"] for r in rows], dtype=float)
        mean, std = x.mean(axis=0), x.std(axis=0)
        std[std < 1e-8] = 1.0
        z = (x - mean) / std
        y = {}
        for target in TARGETS:
            values = []
            for row in rows:
                actual = _target_value(row, target)
                physical = max(1e-9, physics_prior(row)["responses"].get(target, actual))
                values.append(math.log(max(1e-9, actual) / physical))
            y[target] = np.asarray(values, dtype=float)
        conformal = {
            target: float(max(CONFORMAL_MIN_SCALE, np.quantile(np.abs(values), 0.95) / Z95))
            for target, values in y.items()
        }
        ell = np.sqrt(np.maximum(0.25, np.mean((z[:, None, :] - z[None, :, :]) ** 2, axis=(0, 1))))
        ell[ell < 0.15] = 0.75
        return cls(x, y, mean, std, ell, noise, conformal)

    def _fit_target(self, target: str, train_idx: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        z = (self.features[train_idx] - self.feature_mean) / self.feature_std
        k = _kernel(z, z, self.lengthscales)
        k.flat[:: len(train_idx) + 1] += self.noise * self.noise + 1e-8
        chol = np.linalg.cholesky(k)
        alpha = np.linalg.solve(chol.T, np.linalg.solve(chol, self.targets[target][train_idx]))
        return z, chol, alpha

    def predict(self, row: dict[str, Any]) -> dict[str, Any]:
        if _unseen_material(row):
            raise ValueError("Uncalibrated material: direct ANSYS only")
        physics = physics_prior(row)
        x = np.asarray(physics["features"], dtype=float)
        znew = (x - self.feature_mean) / self.feature_std
        prior = physics["responses"]
        out = {"features": x.tolist(), "responses": {}, "relative_uncertainty": 0.0}
        all_z = (self.features - self.feature_mean) / self.feature_std
        distances = np.sqrt(np.sum((all_z - znew) ** 2, axis=1))
        local_count = min(LOCAL_NEIGHBOR_COUNT, len(self.features))
        idx = np.argsort(distances)[:local_count]
        local_lengthscales = self.lengthscales * LOCAL_KERNEL_LENGTHSCALE_MULTIPLIER
        for target in TARGETS:
            z = all_z[idx]
            k = _kernel(z, z, local_lengthscales)
            k.flat[:: local_count + 1] += self.noise * self.noise + 1e-8
            chol = np.linalg.cholesky(k)
            alpha = np.linalg.solve(chol.T, np.linalg.solve(chol, self.targets[target][idx]))
            ks = _kernel(z, znew[None, :], local_lengthscales)[:, 0]
            residual = float(ks @ alpha)
            v = np.linalg.solve(chol, ks)
            variance = max(1e-8, 1.0 - float(v @ v))
            sigma = math.sqrt(variance + self.noise * self.noise)
            interval_scale = (self.conformal_scales or {}).get(target, 1.0)
            sigma_interval = sigma * max(1.0, interval_scale)
            value = max(1e-9, prior.get(target, 1.0) * math.exp(residual))
            out["responses"][target] = {
                "mean": value, "std": value * math.sqrt(max(1e-9, math.exp(sigma_interval * sigma_interval) - 1.0)),
                "lower95": prior.get(target, 1.0) * math.exp(residual - Z95 * sigma_interval),
                "upper95": prior.get(target, 1.0) * math.exp(residual + Z95 * sigma_interval),
                "ucb95": prior.get(target, 1.0) * math.exp(residual + Z95_ONE_SIDED * sigma_interval),
                "conformal_scale": max(1.0, interval_scale),
            }
            out["relative_uncertainty"] = max(out["relative_uncertainty"], sigma_interval)
        # Use the full-pool posterior variance for the routing gate. The local
        # posterior improves point calibration, while the full-pool variance
        # keeps sparse or boundary queries from being treated as high-confidence.
        full_k = _kernel(all_z, all_z, self.lengthscales)
        full_k.flat[:: len(self.features) + 1] += self.noise * self.noise + 1e-8
        full_chol = np.linalg.cholesky(full_k)
        global_ks = _kernel(all_z, znew[None, :], self.lengthscales)[:, 0]
        global_v = np.linalg.solve(full_chol, global_ks)
        global_variance = max(1e-8, 1.0 - float(global_v @ global_v))
        for target in TARGETS:
            scale = max(1.0, (self.conformal_scales or {}).get(target, 1.0))
            out["relative_uncertainty"] = max(
                out["relative_uncertainty"],
                math.sqrt(global_variance + self.noise * self.noise) * scale,
            )
        return out

    def gate(self, row: dict[str, Any]) -> dict[str, Any]:
        if _unseen_material(row):
            try:
                prior = physics_prior(row)
            except (ValueError, ArithmeticError, TypeError, KeyError):
                prior = None
            return dict(status="OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY", allow_surrogate_decision=False,
                        requires_direct_ansys=True, max_ard_distance=None, max_kernel_correlation=None,
                        relative_prediction_uncertainty=None, prediction=None, physics_prior=prior,
                        reason="UNCALIBRATED_MATERIAL" if prior else "MISSING_MATERIAL_OR_INPUT")
        pred = self.predict(row)
        z = (np.asarray(pred["features"]) - self.feature_mean) / self.feature_std
        train_z = (self.features - self.feature_mean) / self.feature_std
        ard = np.sqrt(np.sum(((train_z - z) / np.maximum(self.lengthscales, 1e-8)) ** 2, axis=1))
        max_corr = float(np.max(_kernel(train_z, z[None, :], self.lengthscales)))
        domain_ok = True
        for key, (lo, hi) in DOMAIN.items():
            value = row.get(key, row.get("arm_angle_deg" if key == "angle_deg" else key, (lo + hi) / 2))
            if value is None:
                continue
            value = _finite(value, (lo + hi) / 2)
            if value < lo - 1e-9 or value > hi + 1e-9:
                domain_ok = False
        max_ard = float(np.min(ard))
        rel_unc = float(pred["relative_uncertainty"])
        if not domain_ok or max_corr < 0.12 or max_ard > 6.0:
            status = "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY"
        elif rel_unc > 0.55 or max_corr < 0.35 or max_ard > 3.5:
            status = "BORDERLINE_ACTIVE_VERIFY_REQUIRED"
        else:
            status = "IN_DOMAIN_HIGH_CONFIDENCE"
        return {
            "status": status, "max_ard_distance": max_ard, "max_kernel_correlation": max_corr,
            "relative_prediction_uncertainty": rel_unc,
            "allow_surrogate_decision": status == "IN_DOMAIN_HIGH_CONFIDENCE",
            "requires_direct_ansys": status != "IN_DOMAIN_HIGH_CONFIDENCE",
            "prediction": pred,
        }

    def rank_candidates(self, candidates: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        ranked = []
        for row in candidates:
            gate = self.gate(row)
            if gate["prediction"] is None:
                continue  # No surrogate ranking for a new grade.
            proximity = 0.0
            for target, limit in CONSTRAINTS.items():
                p = gate["prediction"]["responses"].get(target)
                if p:
                    proximity = max(proximity, 1.0 - abs(p["mean"] - limit) / max(limit, 1.0))
            score = (gate["relative_prediction_uncertainty"] + gate["max_ard_distance"] / 6.0
                     + max(0.0, proximity))
            ranked.append({"case_id": row.get("case_id", ""), "score": score, "gate": gate, "row": row})
        return sorted(ranked, key=lambda x: (-x["score"], x["case_id"]))


def stratified_folds(rows: Sequence[dict[str, Any]], n_splits: int = 5) -> list[list[int]]:
    groups: dict[str, list[int]] = {}
    for i, row in enumerate(rows):
        # The discovery stage has already collapsed aliases. Keeping the same
        # fingerprint together here prevents a repeated structural run from
        # crossing a CV boundary if a caller supplies a hand-built pool.
        key = str(row.get("structure_fingerprint", ""))
        if not key:
            key = "|".join(str(row.get(k, "")) for k in
                           ("n1", "n2", "material", "brace_topology", "arm_angle_deg",
                            "inner_delta_mm", "arm_delta_mm", "upper_b", "upper_h", "upper_t"))
        groups.setdefault(key, []).append(i)
    folds = [[] for _ in range(n_splits)]
    for j, group in enumerate(sorted(groups.values(), key=lambda x: x[0])):
        folds[j % n_splits].extend(group)
    return folds


def evaluate_cv(rows: Sequence[dict[str, Any]], n_splits: int = 5) -> dict[str, Any]:
    folds = stratified_folds(rows, n_splits)
    scores: dict[str, list[float]] = {t: [] for t in TARGETS}
    false_safe = 0
    checked = 0
    for fold in folds:
        train = [row for i, row in enumerate(rows) if i not in fold]
        if len(train) < 4 or not fold:
            continue
        model = CleanPiGpModel.fit(train)
        for i in fold:
            row = rows[i]
            pred = model.predict(row)["responses"]
            for target in TARGETS:
                actual = _target_value(row, target)
                mean = pred[target]["mean"]
                scores[target].append((mean - actual) ** 2)
                scores[target].append(abs(mean - actual) / max(abs(actual), 1e-9))
                scores[target].append(float(actual >= pred[target]["lower95"] and actual <= pred[target]["upper95"]))
                if target in CONSTRAINTS:
                    checked += 1
                    false_safe += int(pred[target]["ucb95"] <= CONSTRAINTS[target] and actual > CONSTRAINTS[target])
    result = {}
    for target, values in scores.items():
        arr = np.asarray(values, dtype=float).reshape((-1, 3)) if values else np.zeros((0, 3))
        result[target] = {
            "rmse": float(math.sqrt(np.mean(arr[:, 0]))) if len(arr) else None,
            "mape_pct": float(np.mean(arr[:, 1]) * 100.0) if len(arr) else None,
            "picp95_pct": float(np.mean(arr[:, 2]) * 100.0) if len(arr) else None,
            "n": int(len(arr)),
        }
    result["false_safe"] = {"count": false_safe, "checked": checked, "rate_pct": 100.0 * false_safe / checked if checked else 0.0}
    return result


def _evaluate_holdout(train: Sequence[dict[str, Any]], holdout: Sequence[dict[str, Any]]) -> dict[str, Any]:
    model = CleanPiGpModel.fit(train)
    records: dict[str, list[tuple[float, float, bool]]] = {target: [] for target in TARGETS}
    false_safe = 0
    checked = 0
    for row in holdout:
        prediction = model.predict(row)["responses"]
        for target in TARGETS:
            actual = _target_value(row, target)
            point = prediction[target]
            records[target].append((point["mean"] - actual,
                                    abs(point["mean"] - actual) / max(actual, 1e-9),
                                    point["lower95"] <= actual <= point["upper95"]))
            if target in CONSTRAINTS:
                checked += 1
                false_safe += int(point["ucb95"] <= CONSTRAINTS[target] and actual > CONSTRAINTS[target])
    result: dict[str, Any] = {}
    for target, values in records.items():
        result[target] = {
            "rmse": float(math.sqrt(np.mean([value[0] ** 2 for value in values]))) if values else None,
            "mape_pct": float(np.mean([value[1] for value in values]) * 100.0) if values else None,
            "picp95_pct": float(np.mean([value[2] for value in values]) * 100.0) if values else None,
            "n": len(values),
        }
    result["false_safe"] = {"count": false_safe, "checked": checked,
                             "rate_pct": 100.0 * false_safe / checked if checked else 0.0}
    return result


def evaluate_zero_shot(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate deterministic leave-one-domain-out extrapolation slices."""
    if len(rows) < 8:
        raise ValueError("zero-shot evaluation needs at least eight clean rows")
    selectors = {
        "leave_one_configuration": ("n1=7,n2=5", lambda row: str(row.get("n1")) == "7" and str(row.get("n2")) == "5"),
        "leave_one_material": ("material=6061-T6", lambda row: str(row.get("material", "")).upper() == "6061-T6"),
        "leave_one_topology": ("brace_topology=K_BRACE", lambda row: str(row.get("brace_topology", "")) == "K_BRACE"),
    }
    result: dict[str, Any] = {}
    for name, (label, predicate) in selectors.items():
        holdout = [row for row in rows if predicate(row)]
        if not holdout:
            raise ValueError(f"zero-shot slice has no rows: {label}")
        train = [row for row in rows if not predicate(row)]
        result[name] = {
            "holdout_definition": label,
            "holdout_count": len(holdout),
            "holdout_case_ids": [str(row.get("case_id", "")) for row in holdout],
            "validation": _evaluate_holdout(train, holdout),
        }
    return result


def calibration(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    residuals = {t: [] for t in TARGETS}
    for row in rows:
        prior = physics_prior(row)["responses"]
        for target in TARGETS:
            residuals[target].append(math.log(_target_value(row, target) / max(1e-9, prior[target])))
    return {target: {"residual_mean": float(np.mean(v)), "residual_std": float(np.std(v, ddof=1)) if len(v) > 1 else 0.0,
                     "conformal_scale": float(max(1.0, np.quantile(np.abs(v), 0.95) / 1.959963984540054))}
            for target, v in residuals.items()}


def hyperparameter_document(rows: Sequence[dict[str, Any]], cv: dict[str, Any], *, round_name: str,
                            active_learning: dict[str, Any] | None = None) -> dict[str, Any]:
    model = CleanPiGpModel.fit(rows)
    targets = {}
    for target in TARGETS:
        values = model.targets[target]
        targets[target] = {
            "m0": float(np.mean(values)), "bias_std": 0.0, "linear_drift_std": 0.0,
            "signal_std": float(np.std(values)), "noise_std": model.noise,
            "conformal_scale": float((model.conformal_scales or {}).get(target, 1.0)),
            "lengthscales": model.lengthscales.tolist(), "feature_mean": model.feature_mean.tolist(),
            "feature_std": model.feature_std.tolist(), "loo_mape_pct": cv.get(target, {}).get("mape_pct") or 0.0,
            "loo_picp95_pct": cv.get(target, {}).get("picp95_pct") or 0.0,
        }
    return {
        "version": "clean-pigp-v3",
        "convention_version": CONVENTION_VERSION,
        "model_type": "clean_0A_3A_physics_informed_local_ARD_Matern52",
        "kernel_policy": {"kind": "local_matern52_physics_residual",
                          "neighbor_count": LOCAL_NEIGHBOR_COUNT,
                          "lengthscale_multiplier": LOCAL_KERNEL_LENGTHSCALE_MULTIPLIER,
                          "conformal_min_scale": CONFORMAL_MIN_SCALE},
        "round": round_name, "trained_sample_count": len(rows),
        "feature_names": FEATURE_NAMES, "targets": targets,
        "physics_prior": {"oem_arm_angle_deg": BASE_ANGLE_DEG, "bearing_mm": 40.0, "live_total_n": 20000.0,
                          "wind_q_pa": 125.0, "wind_cx": 1.30, "end_load_mode": "plate", "eccentric_ratio": 1.0,
                          "full_envelope": True, "measured_web_override": True, "modal_f1": "MODAL_NOT_RUN"},
        "calibration": calibration(rows), "cv5": cv,
        "ood": {"states": ["IN_DOMAIN_HIGH_CONFIDENCE", "BORDERLINE_ACTIVE_VERIFY_REQUIRED",
                            "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY"], "max_ard_distance": 6.0,
                "min_kernel_correlation": 0.12, "relative_uncertainty_borderline": 0.55},
        "training_policy": {"clean_only": True, "quarantine_never_mixed": True, "engineering_release": False,
                            "cad_verified_domain": False, "archive_required": True},
        "active_learning": active_learning or {},
    }


def document_sha256(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
