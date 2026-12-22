"""Read-only predictions for the desktop and for ordering physical tests.

The routing authority remains closed_loop_protocol. This module never creates
a study, reads a solver result, writes a cache, or decides candidate acceptance.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from pathlib import Path

from closed_loop_protocol import (BORDERLINE_ACTIVE_VERIFY_REQUIRED as BORDERLINE,
                                  IN_DOMAIN_HIGH_CONFIDENCE as INSIDE,
                                  OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY as OOD)

LAB = Path(__file__).resolve().parent
EXPANDED = LAB / "wave4c_clean_dataset.csv"
EXPANDED_SHA256 = "1c7a5a99debc02eb15f4c3d4efd4c392dfc727b6aa2f27ae7b8c309bcdcf8e15"
METRICS = ("max_ard_distance", "max_kernel_correlation", "relative_prediction_uncertainty")
TARGETS = ("mass_kg", "lc2_global_uymin_mm", "combo_b_peak_mpa")
ADVISORY = "仅供预筛排序参考，未替代 ANSYS 实算"
REJECTION = "域外样本 · 代理拒判，须直算 ANSYS"


def _number(value):
    if value in ("True", "False"):
        return value == "True"
    try:
        return float(value)
    except ValueError:
        return value


def load_model():
    """Only absence permits fallback. A changed or partial CSV fails closed."""
    from clean_pigp_v3 import CleanPiGpModel
    from closed_loop_protocol import clean_model

    try:
        data = EXPANDED.read_bytes()
    except FileNotFoundError:
        return clean_model(), "clean_pigp_v3_dataset.csv"
    if hashlib.sha256(data).hexdigest() != EXPANDED_SHA256:
        raise ValueError("The published Wave 4C Clean pool has changed")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    rows = [{key: _number(value) for key, value in row.items()} for row in reader]
    if len(rows) != 56 or len({r["case_id"] for r in rows}) != 56:
        raise ValueError("Unexpected Clean pool size")
    for row in rows:
        receipt = json.loads(row["archive_receipt"])
        if receipt["case_pending"] or receipt["case_unconfirmed"] or row["engineering_release"]:
            raise ValueError("Unconfirmed Clean case")
    return CleanPiGpModel.fit(rows), EXPANDED.name


def model_row(design):
    """Project a normalized WPF design or a controller-owned checked design."""
    from project_loads import bridge_wind

    bridge = design["bridge"]
    profile = design.get("material_profile") or {}
    row = {key: design[key] for key in (
        "n1", "n2", "n2_left", "n2_right", "arm_angle_deg", "brace_topology",
        "arm_delta_mm", "half_bay_left", "half_bay_right", "portal7_offset_mm") if key in design}
    for prefix in ("upper_", "lower_"):
        row.update(zip((prefix + k for k in "bht"), design["chord_mm"]))
    row.update(web_t=design["web_mm"], col70_t=design["col70_mm"],
               wind_q_pa=bridge_wind(bridge), live_total_n=bridge["rated_load_kn"] * 1000,
               measured_web_override=True, material=profile.get("truss", design.get("material", "Q355B")),
               material_profile=profile, inner_delta_mm=design.get("fixed_span", {}).get("inner_delta_mm", 0.))
    if profile.get("plate_mm"):
        row.update(zip(("t_plate_mid", "t_plate_inc", "t_plate_kick"), profile["plate_mm"]))
    return row


def _input(candidate):
    if not isinstance(candidate, dict):
        raise ValueError("Invalid candidate")
    assumptions = {"convention_version": "0A-3A", "full_envelope": True, "p16_mode": "bearing",
                   "p16_mesh_mm": 40., "wind_distribution_mode": "tributary", "end_load_mode": "plate",
                   "eccentric_ratio": 1., "measured_web_override": True, "wind_cx": 1.30,
                   "test_load_split": "legacy_scaled", "lc7_footprint_mm": 200.}
    analysis = candidate.get("analysis", {})
    if not isinstance(analysis, dict):
        raise ValueError("Uncalibrated analysis assumptions")
    for source in (candidate, analysis):
        for key, expected in assumptions.items():
            value = source.get(key, expected)
            if isinstance(value, str) and not isinstance(expected, str):
                value = _number(value)  # allow a CSV feature row without accepting arbitrary truthy flags
            if value != expected or isinstance(value, bool) != isinstance(expected, bool):
                raise ValueError("Uncalibrated analysis assumptions")
    if "bridge" in candidate:
        from design_contract import normalize_design
        design = normalize_design({"schema": 2, **candidate})
        return model_row(design)
    # Analytic input rows (e.g. the audited 4C features). Never use measured
    # target values or the caller's own gate/verification flags as evidence.
    if not all(k in candidate for k in ("n1", "n2", "upper_b", "upper_h", "upper_t",
                                        "live_total_n", "wind_q_pa", "material")):
        raise ValueError("Missing design and load features")
    row = dict(candidate)
    for k, v in row.items():
        if isinstance(v, str) and k not in ("material", "brace_topology"):
            row[k] = _number(v)
    return row


def _prediction(model, candidate):
    from clean_pigp_v3 import TOPOLOGY_CODE
    row = _input(candidate)
    if row.get("brace_topology", "standard") not in TOPOLOGY_CODE:
        raise ValueError("Unregistered topology")
    for key in ("n1", "n2", "upper_b", "upper_h", "upper_t", "live_total_n", "wind_q_pa",
                "inner_delta_mm", "arm_delta_mm", "arm_angle_deg", "angle_deg", "web_t", "col70_t",
                "t_plate_mid", "t_plate_inc", "t_plate_kick", "tower_t", "lower_b", "lower_h", "lower_t",
                "n2_left", "n2_right", "portal7_offset_mm"):
        if key in row and (isinstance(row[key], bool) or not math.isfinite(float(row[key]))):
            raise ValueError("Non-finite candidate feature")
    if any(float(row[k]) != int(float(row[k])) for k in ("n1", "n2")):
        raise ValueError("Bay counts must be integers")
    if any(float(row["upper_" + key]) <= 2 * float(row["upper_t"]) for key in "bh"):
        raise ValueError("Invalid chord geometry")
    if any(float(row[key]) <= 0 for key in ("upper_t", "web_t", "col70_t", "t_plate_mid", "t_plate_inc",
                                             "t_plate_kick", "lower_t", "lower_b", "lower_h") if key in row):
        raise ValueError("Non-positive member size")
    gate = model.gate(row)
    status = gate["status"]
    # Respect the same material and P16 restrictions as the 3A controller.
    profile = row.get("material_profile") or {}
    if (profile.get("p16_mm", row.get("p16_mm", 4.)) != 4. or float(row.get("plate_mat_ratio", 1.)) != 1.
            or row.get("measured_web_override", True) is False):
        status = OOD
    result = {key: gate.get(key) for key in METRICS}
    if status not in (INSIDE, BORDERLINE):
        return dict(result, ood_status=OOD, surrogate_rejected=True, prediction=None,
                    surrogate_advisory=REJECTION)
    responses = gate["prediction"]["responses"]
    prediction = {target: {k: float(responses[target][k]) for k in ("mean", "std", "ucb95")}
                  for target in TARGETS}
    if any(not math.isfinite(v) or v < 0 for fields in prediction.values() for v in fields.values()):
        raise ValueError("Invalid prediction")
    intervals = {target: [float(responses[target][k]) for k in ("lower95", "upper95")]
                 for target in TARGETS}
    if any(not math.isfinite(x) for bounds in intervals.values() for x in bounds):
        raise ValueError("Invalid uncertainty bounds")
    return dict(result, ood_status=status, surrogate_rejected=False, prediction=prediction,
                intervals95=intervals, surrogate_advisory=ADVISORY)


def screen_candidates(candidates):
    """Fit once per batch, preserving order and the caller's candidate IDs."""
    if isinstance(candidates, dict):
        candidates = candidates.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("Expected a JSON array of candidates")
    model, source = load_model()
    pool = dict(training_pool_size=len(model.features), training_pool_source=source)
    items = []
    for candidate in candidates:
        try:
            item = _prediction(model, candidate)
        except (KeyError, ValueError, ArithmeticError, TypeError, AttributeError, IndexError):
            # A malformed option must neither authorize a decision nor prevent
            # valid neighbours from being screened.
            item = dict.fromkeys(METRICS)
            item.update(ood_status=OOD, surrogate_rejected=True, prediction=None,
                        surrogate_advisory=REJECTION, screening_error="INVALID_CANDIDATE")
        if isinstance(candidate, dict):
            for key in ("candidate_id", "id"):
                if type(candidate.get(key)) in (int, str):
                    item[key] = candidate[key]
                    break
        items.append({**pool, **item})
    return dict(pool, candidates=items)
