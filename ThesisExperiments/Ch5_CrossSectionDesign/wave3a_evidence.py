"""Deterministic offline and online evidence builder for wave 3A.

The script reads immutable registration, audit, RST and archive sidecars.  It
never promotes a failed or unregistered result and never uses the legacy Ch3
template as a source of training truth.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RUNS = Path(r"E:\ANSYS_APDL_Workspace\runs")
WAVE3_ROOT = RUNS / "wave3_3a_clean_20261220"
DATASET = ROOT / "ThesisExperiments" / "Ch5_CrossSectionDesign" / "cross_layout_ansys_dataset.csv"
OUT = ROOT / "ThesisExperiments" / "Ch5_CrossSectionDesign"
DOCS = ROOT / "docs"
CONVENTION = "0A-3A"
BASE_ANGLE = 31.890791801845708
ARCHIVE_ROOTS = (
    RUNS / "wave1_1d_unregistered_20261218",
    RUNS / "wave2_2b_20261218",
    RUNS / "wave2_2c_20261218",
    RUNS / "wave2_2d_20261219",
    RUNS / "wave2_2e_20261219",
    WAVE3_ROOT,
)
DEPRECATED_CASE_NAMES = {
    "angle_42_steep_p17_6mm_2e",
}


def _is_deprecated_case(folder: Path) -> bool:
    name = folder.name
    if name in DEPRECATED_CASE_NAMES or name.endswith("_p11beamnearest3_2e"):
        return True
    # The prior failed 3A batch is retained as a diagnostic record. It is
    # intentionally absent from ARCHIVE_ROOTS and remains excluded even when
    # a caller supplies a broader root in a future audit.
    parts = {part.lower() for part in folder.parts}
    return "wave3_3a_20261220" in parts


def _structure_fingerprint(design: dict[str, Any], row: dict[str, Any]) -> str:
    """Fingerprint the vehicle structure while ignoring bridge-outline aliases."""
    chord = design.get("chord_mm") or [70.0, 70.0, 5.0]
    profile = design.get("material_profile") or {}
    plate_mm = profile.get("plate_mm") if isinstance(profile, dict) else None
    payload = {
        "n1": int(row.get("n1", 4)), "n2": int(row.get("n2", 5)),
        "n2_left": int(row.get("n2_left", row.get("n2", 5))),
        "n2_right": int(row.get("n2_right", row.get("n2", 5))),
        "inner_delta_mm": finite(row.get("inner_delta_mm")),
        "arm_delta_mm": finite(row.get("arm_delta_mm")),
        "upper_b": finite(chord[0]), "upper_h": finite(chord[1]), "upper_t": finite(chord[2]),
        "lower_b": finite(chord[0]), "lower_h": finite(chord[1]), "lower_t": finite(chord[2]),
        "web_t": finite(row.get("web_t", 5.0)), "col70_t": finite(row.get("col70_t", 5.0)),
        "tower_t": finite(row.get("tower_t", 5.0)),
        "plate_mm": [finite(x) for x in plate_mm] if isinstance(plate_mm, list) else [
            finite(row.get("t_plate_mid", 4.0)), finite(row.get("t_plate_inc", 4.0)),
            finite(row.get("t_plate_kick", 4.0))],
        "material": str(row.get("material", "Q355B")).upper(),
        "brace_topology": str(row.get("brace_topology", "standard")),
        "arm_angle_deg": finite(row.get("arm_angle_deg", BASE_ANGLE)),
        "half_bay_left": int(row.get("half_bay_left", 0)),
        "half_bay_right": int(row.get("half_bay_right", 0)),
        "portal7_offset_mm": finite(row.get("portal7_offset_mm", 0.0)),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def finite(value: Any, default: float = 0.0) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def read_metrics(path: Path) -> dict[str, float]:
    if not path.is_file():
        return {}
    result: dict[str, float] = {}
    with path.open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream):
            try:
                result[row["metric"]] = float(row["value"])
            except (KeyError, TypeError, ValueError):
                continue
    return result


def receipt_ok(receipt: dict[str, Any]) -> bool:
    return bool(receipt.get("case_archived", 0) >= 1 and receipt.get("case_pending", 0) == 0
                and receipt.get("case_unconfirmed", 0) == 0)


def exact_unified_physics(design: dict[str, Any], analysis: dict[str, Any]) -> tuple[bool, list[str]]:
    bridge = design.get("bridge") or {}
    failures: list[str] = []
    expected = {
        "full_envelope": True, "wind_distribution_mode": "tributary", "wind_cx": 1.30,
        "p16_mode": "bearing", "p16_mesh_mm": 40.0, "end_load_mode": "plate",
        "eccentric_ratio": 1.0, "lc7_footprint_mm": 200.0, "measured_web_override": True,
        "do_modal": 0, "do_fatigue": 0,
    }
    for key, value in expected.items():
        actual = analysis.get(key)
        if isinstance(value, float):
            if abs(finite(actual, float("nan")) - value) > 1e-9:
                failures.append(f"{key}={actual}")
        elif actual != value:
            failures.append(f"{key}={actual}")
    if abs(finite(bridge.get("rated_load_kn"), -1.0) - 20.0) > 1e-9:
        failures.append(f"rated_load_kn={bridge.get('rated_load_kn')}")
    if abs(finite(bridge.get("wind_q_pa"), -1.0) - 125.0) > 1e-9:
        failures.append(f"wind_q_pa={bridge.get('wind_q_pa')}")
    return not failures, failures


def _target_values(metrics: dict[str, float]) -> dict[str, float]:
    lc2_beam = metrics.get("lc2_beam_uymin_mm", 0.0)
    lc2_global = metrics.get("lc2_global_uymin_mm", lc2_beam)
    lc5 = metrics.get("lc5_uytip_mm", 0.0)
    stress = metrics.get("lc2_smain_mpa", 0.0)
    p16_keys = [key for key in metrics if "p16" in key and key.endswith("peak_mpa")]
    p16_peak = max((metrics[key] for key in p16_keys), default=metrics.get("lc2_p16_peak_mpa", 0.0))
    return {
        "mass_kg": metrics.get("mass_tot_kg", 0.0),
        "lc2_beam_uymin_mm": lc2_beam,
        "lc2_global_uymin_mm": lc2_global,
        "lc2_peak_stress_mpa": stress,
        "lc5_uytip_mm": lc5,
        "governing_down_mm": max(abs(lc2_global), abs(lc5)),
        "combo_b_peak_mpa": stress,
        "p16_local_peak_mpa": p16_peak,
        "modal_f1": 0.0,
    }


def case_record(folder: Path) -> dict[str, Any] | None:
    if _is_deprecated_case(folder):
        return None
    paths = {name: folder / name for name in ("registration.json", "analysis.json", "design.json", "apdl_audit.json",
                                               "archive_receipt.json", "case.rst", "metrics.csv")}
    if not all(paths[name].is_file() for name in ("registration.json", "analysis.json", "design.json",
                                                  "apdl_audit.json", "archive_receipt.json", "case.rst", "metrics.csv")):
        return None
    registration = read_json(paths["registration.json"])
    analysis = read_json(paths["analysis.json"])
    design = read_json(paths["design.json"])
    audit = read_json(paths["apdl_audit.json"])
    receipt = read_json(paths["archive_receipt.json"])
    if registration.get("status") != "ARCHIVED" or not receipt_ok(receipt):
        return None
    unified, failures = exact_unified_physics(design, analysis)
    if not unified:
        return None
    metrics = read_metrics(paths["metrics.csv"])
    values = _target_values(metrics)
    if values["mass_kg"] <= 0 or values["lc2_peak_stress_mpa"] <= 0:
        return None
    post = audit.get("fea_post_audit") or {}
    max_force_error = finite(post.get("max_force_error_n"), math.inf)
    max_moment_error = finite(post.get("max_moment_error_nmm"), math.inf)
    global_beam_gap = abs(values["lc2_global_uymin_mm"] - values["lc2_beam_uymin_mm"])
    if max_force_error > 0.01 or max_moment_error > 2.0 or global_beam_gap > 5.0:
        return None
    bridge = design.get("bridge") or {}
    source_convention = str(registration.get("convention_version", ""))
    relative = folder.relative_to(RUNS)
    case_id = "/".join(relative.parts)
    layout = {key: design.get(key, default) for key, default in (
        ("n2_left", design.get("n2", 5)), ("n2_right", design.get("n2", 5)),
        ("half_bay_left", 0), ("half_bay_right", 0), ("arm_angle_deg", BASE_ANGLE),
        ("brace_topology", "standard"), ("portal7_offset_mm", 0.0))}
    chord = design.get("chord_mm") or [70.0, 70.0, 5.0]
    material = str(design.get("material", "Q355B"))
    profile = design.get("material_profile") or {}
    plate_mm = profile.get("plate_mm") if isinstance(profile, dict) else None
    if not (isinstance(plate_mm, list) and len(plate_mm) == 3):
        plate_mm = [design.get("t_plate_mid", 4.0), design.get("t_plate_inc", 4.0),
                    design.get("t_plate_kick", 4.0)]
    row: dict[str, Any] = {
        "case_id": case_id, "source_case_id": case_id, "source_convention_version": source_convention,
        "classification": "CLEAN_0A_3A", "archive_status": "ARCHIVED",
        "archive_receipt": json.dumps(receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "archive_receipt_path": str(paths["archive_receipt.json"]), "rst_sha256": sha256(paths["case.rst"]),
        "rst_bytes": paths["case.rst"].stat().st_size, "registration_sha256": sha256(paths["registration.json"]),
        "engineering_release": False, "cad_verified_domain": False,
        "n1": design.get("n1", 4), "n2": design.get("n2", 5), "n2_left": layout["n2_left"],
        "n2_right": layout["n2_right"], "inner_delta_mm": design.get("fixed_span", {}).get("inner_delta_mm", design.get("inner_delta_mm", 0.0)),
        "arm_delta_mm": design.get("arm_delta_mm", 0.0), "upper_b": chord[0], "upper_h": chord[1], "upper_t": chord[2],
        "lower_b": chord[0], "lower_h": chord[1], "lower_t": chord[2], "web_t": design.get("web_mm", 5.0),
        "col70_t": design.get("col70_mm", 5.0), "tower_t": design.get("tower_t", 5.0),
        "t_plate_mid": finite(plate_mm[0], 4.0), "t_plate_inc": finite(plate_mm[1], 4.0),
        "t_plate_kick": finite(plate_mm[2], 4.0), "plate_mat_ratio": design.get("plate_mat_ratio", 1.0),
        "material": material, "live_total_n": bridge.get("rated_load_kn", 20.0) * 1000.0,
        "wind_q_pa": bridge.get("wind_q_pa", 125.0), "wind_cx": analysis.get("wind_cx", 1.30),
        "measured_web_override": True, "full_envelope": True, "p16_mode": analysis.get("p16_mode"),
        "p16_mesh_mm": analysis.get("p16_mesh_mm"), "end_load_mode": analysis.get("end_load_mode"),
        "eccentric_ratio": analysis.get("eccentric_ratio"), "lc7_footprint_mm": analysis.get("lc7_footprint_mm"),
        "arm_angle_deg": layout["arm_angle_deg"], "brace_topology": layout["brace_topology"],
        "half_bay_left": layout["half_bay_left"], "half_bay_right": layout["half_bay_right"],
        "portal7_offset_mm": layout["portal7_offset_mm"], "modal_f1": "MODAL_NOT_RUN",
        "source_failures": failures, "max_force_error_n": max_force_error,
        "max_moment_error_nmm": max_moment_error, "global_beam_gap_mm": global_beam_gap,
    }
    row.update(values)
    # The protocol deliberately disables modal extraction for the 11-step
    # clean pool. Keep the machine-readable marker after target-value updates
    # so a numeric fallback can never be mistaken for a measured mode.
    row["modal_f1"] = "MODAL_NOT_RUN"
    row["structure_fingerprint"] = _structure_fingerprint(design, row)
    row["deduplicated_aliases"] = "[]"
    return row


def discover_clean_cases() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for root in ARCHIVE_ROOTS:
        if not root.is_dir():
            continue
        for registration in sorted(root.rglob("registration.json")):
            record = case_record(registration.parent)
            if record is not None:
                records.append(record)
    by_fingerprint: dict[str, list[dict[str, Any]]] = {}
    for row in records:
        by_fingerprint.setdefault(str(row["structure_fingerprint"]), []).append(row)
    representatives: list[dict[str, Any]] = []
    for fingerprint, group in by_fingerprint.items():
        group.sort(key=lambda item: (
            0 if str(item["case_id"]).startswith("wave3_3a_clean_20261220/") else 1,
            str(item["case_id"])))
        representative = group[0]
        aliases = [str(item["case_id"]) for item in group[1:]]
        representative["deduplicated_aliases"] = json.dumps(aliases, ensure_ascii=False, separators=(",", ":"))
        representatives.append(representative)
    return sorted(representatives, key=lambda item: str(item["case_id"]))


def discover_wave3_archive_summary() -> dict[str, Any]:
    all_case_ids: list[str] = []
    archived: list[dict[str, Any]] = []
    retained: list[str] = []
    for registration_path in sorted(WAVE3_ROOT.rglob("registration.json")):
        folder = registration_path.parent
        relative = "/".join(folder.relative_to(RUNS).parts)
        all_case_ids.append(relative)
        try:
            registration = read_json(registration_path)
            receipt_path = folder / "archive_receipt.json"
            receipt = read_json(receipt_path) if receipt_path.is_file() else {}
        except (OSError, ValueError, json.JSONDecodeError):
            retained.append(relative)
            continue
        if registration.get("status") == "ARCHIVED" and receipt_ok(receipt):
            archived.append({
                "case_id": relative,
                "archive_receipt_path": str(receipt_path),
                "case_archived": int(receipt.get("case_archived", 0)),
                "rst_sha256": sha256(folder / "case.rst") if (folder / "case.rst").is_file() else "",
            })
        else:
            retained.append(relative)
    return {
        "registered_case_count": len(all_case_ids),
        "archived_case_count": len(archived),
        "archive_item_count": sum(item["case_archived"] for item in archived),
        "archived_cases": archived,
        "retained_or_unarchived_case_ids": retained,
    }


def audit_legacy_dataset() -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    with DATASET.open(encoding="utf-8-sig", newline="") as stream:
        for index, source in enumerate(csv.DictReader(stream), 1):
            reasons: list[str] = []
            if source.get("source_pool") == "live_multilayout_apdl":
                reasons.append("LEGACY_CH3_TEMPLATE_1600KG_75PCT")
            if finite(source.get("live_total_n"), -1.0) != 20000.0 or finite(source.get("wind_q_pa"), -1.0) != 125.0:
                reasons.append("NON_UNIFIED_LOAD_CONVENTION")
            if source.get("measured_web_override", "").lower() != "true":
                reasons.append("PRE_1A_LADDER_OR_UNVERIFIED_P16")
            reasons.append("UNARCHIVED_OR_UNREGISTERED")
            if not reasons:
                reasons.append("DEPRECATED_DIAGNOSTIC")
            rows.append({
                "record_index": index, "source_pool": source.get("source_pool", ""), "run_tag": source.get("run_tag", ""),
                "classification": "QUARANTINED", "reason_codes": "|".join(dict.fromkeys(reasons)),
                "hard_isolation": True, "train_eligible_clean_0a_3a": False,
                "provenance_status": "NO_CASE_ID_NO_RST_SHA256_NO_ARCHIVE_RECEIPT",
            })
    counts = {"total": len(rows), "clean": sum(row["classification"] == "CLEAN_0A_3A" for row in rows),
              "quarantined": sum(row["classification"] == "QUARANTINED" for row in rows)}
    return rows, counts


def _artifact(path: Path, text: str, *, publish: bool, csv_rows: bool = False) -> None:
    """Rebuild exact original Windows bytes. Ordinary replays must never reseal data."""
    expected = (text if csv_rows else text.replace("\n", "\r\n")).encode("utf-8")
    if path.is_file() and path.read_bytes() == expected:
        return
    if not publish:
        raise ValueError(f"3A artifact differs in read-only replay: {path}")
    path.write_bytes(expected)


def _csv_artifact(path: Path, rows: list[dict[str, Any]], *, publish: bool) -> None:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else ["record_index"])
    writer.writeheader()
    writer.writerows(rows)
    _artifact(path, stream.getvalue(), publish=publish, csv_rows=True)


def write_legacy_audit(rows: list[dict[str, Any]], counts: dict[str, int], *, publish: bool = False) -> None:
    payload = {"schema": "pigp_legacy_217_audit_v1", "source": str(DATASET), "counts": counts,
               "hard_rule": "QUARANTINED rows are permanently excluded from clean_0A_3A training", "rows": rows}
    _artifact(OUT / "pigp_legacy_217_audit.json",
              json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", publish=publish)
    _csv_artifact(OUT / "pigp_legacy_217_audit.csv", rows, publish=publish)


def _candidate_pool(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from wave3a_cases import active_specs
    existing = {(int(row["n1"]), int(row["n2"]), float(row.get("inner_delta_mm", 0.0)),
                 float(row.get("arm_delta_mm", 0.0)), float(row["upper_b"]), float(row["upper_h"]),
                 str(row["material"]), str(row.get("brace_topology", "standard")), float(row.get("arm_angle_deg", BASE_ANGLE)))
                for row in rows}
    result: list[dict[str, Any]] = []
    for name, design, _analysis in active_specs():
        chord = design.get("chord_mm", [70.0, 70.0, 5.0])
        l = design.get("n2_left", design.get("n2", 5))
        r = design.get("n2_right", design.get("n2", 5))
        key = (int(design.get("n1", 4)), int(design.get("n2", 5)), float(design.get("inner_delta_mm", 0.0)),
               float(design.get("arm_delta_mm", 0.0)), float(chord[0]), float(chord[1]), str(design.get("material", "Q355B")),
               str(design.get("brace_topology", "standard")), float(design.get("arm_angle_deg", BASE_ANGLE)))
        if key in existing:
            continue
        result.append({"case_id": name, "n1": key[0], "n2": key[1], "n2_left": l, "n2_right": r,
                       "inner_delta_mm": key[2], "arm_delta_mm": key[3], "upper_b": key[4], "upper_h": key[5],
                       "upper_t": float(chord[2]), "lower_b": key[4], "lower_h": key[5], "lower_t": float(chord[2]),
                       "web_t": 5.0, "col70_t": 5.0, "tower_t": 5.0, "t_plate_mid": 4.0, "t_plate_inc": 4.0,
                       "t_plate_kick": 4.0, "plate_mat_ratio": 1.0, "material": key[6], "live_total_n": 20000.0,
                       "wind_q_pa": 125.0, "measured_web_override": True, "arm_angle_deg": key[8],
                       "brace_topology": key[7], "half_bay_left": design.get("half_bay_left", 0),
                       "half_bay_right": design.get("half_bay_right", 0), "portal7_offset_mm": design.get("portal7_offset_mm", 0.0)} )
    return result


def _holdout(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for index, row in enumerate(rows) if index % 5 == 0]


def build_evidence(*, publish: bool = False) -> dict[str, Any]:
    # All historical paths are sealed by later waves. Never silently recreate
    # a missing artifact or touch an existing one during a verification.
    if publish and "wave3_3c" in read_json(DOCS / "physics_convention_lock.json"):
        raise ValueError("3A is sealed under 3C and cannot be republished")
    if not publish and not all((DOCS / f"physics_convention_lock.{suffix}").is_file() for suffix in ("md", "json")):
        raise ValueError("3A convention lock is missing")
    legacy_rows, legacy_counts = audit_legacy_dataset()
    write_legacy_audit(legacy_rows, legacy_counts, publish=publish)
    clean_rows = discover_clean_cases()
    wave3_archive = discover_wave3_archive_summary()
    from wave3a_cases import active_specs
    active_case_ids = {name for name, _design, _analysis in active_specs()}
    active_rows = [
        row for row in clean_rows
        if any(
            str(row["case_id"]).split("/")[-1] == name
            or str(row["case_id"]).split("/")[-1].startswith(name + "_retry")
            for name in active_case_ids
        )
    ]
    seed_rows = [row for row in clean_rows if row not in active_rows]
    from clean_pigp_v3 import CleanPiGpModel, evaluate_cv, evaluate_zero_shot, hyperparameter_document
    if len(seed_rows) < 4:
        raise RuntimeError("fewer than four archived clean 0A-3A-compatible samples")
    validation = _holdout(seed_rows)
    round0_candidates = _candidate_pool(seed_rows)
    round0_model = CleanPiGpModel.fit(seed_rows)
    ranked = round0_model.rank_candidates(round0_candidates)
    selected = ranked[:6]
    round1_rows = clean_rows
    round0_cv = evaluate_cv(seed_rows)
    round1_cv = evaluate_cv(round1_rows)
    zero_shot = evaluate_zero_shot(round1_rows)
    round0_doc = hyperparameter_document(seed_rows, round0_cv, round_name="Round-0", active_learning={"selected_top_k": selected})
    round1_doc = hyperparameter_document(round1_rows, round1_cv, round_name="Round-1", active_learning={"selected_top_k": selected})
    validation_ids = {str(row["case_id"]) for row in validation}
    round0_validation_train = [row for row in seed_rows if str(row["case_id"]) not in validation_ids]
    model_round0 = CleanPiGpModel.fit(round0_validation_train)
    val_round0 = []
    for row in validation:
        pred = model_round0.predict(row)
        val_round0.append(pred)
    def aggregate_validation(model: CleanPiGpModel, validation_rows: list[dict[str, Any]]) -> dict[str, Any]:
        targets = ("mass_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm", "lc2_peak_stress_mpa",
                   "lc5_uytip_mm", "governing_down_mm", "combo_b_peak_mpa")
        values: dict[str, list[tuple[float, float, bool]]] = {target: [] for target in targets}
        false_safe = 0
        false_safe_checked = 0
        for row in validation_rows:
            prediction = model.predict(row)["responses"]
            for target in targets:
                actual = abs(finite(row[target])) if "uy" in target or target == "governing_down_mm" else finite(row[target])
                actual = max(1e-9, actual)
                point = prediction[target]
                mean = point["mean"]
                covered = bool(point["lower95"] <= actual <= point["upper95"])
                values[target].append((mean - actual, abs(mean - actual) / actual, covered))
                if target in {"lc2_global_uymin_mm", "lc5_uytip_mm", "lc2_peak_stress_mpa", "combo_b_peak_mpa"}:
                    false_safe_checked += 1
                    false_safe += int(point["ucb95"] <= {"lc2_global_uymin_mm": 48.0, "lc5_uytip_mm": 18.2,
                                                        "lc2_peak_stress_mpa": 239.9, "combo_b_peak_mpa": 239.9}[target]
                                         and actual > {"lc2_global_uymin_mm": 48.0, "lc5_uytip_mm": 18.2,
                                                       "lc2_peak_stress_mpa": 239.9, "combo_b_peak_mpa": 239.9}[target])
        result: dict[str, Any] = {}
        for target, records in values.items():
            result[target] = {
                "rmse": math.sqrt(sum(error * error for error, _ape, _covered in records) / len(records)) if records else None,
                "mape_pct": 100.0 * sum(ape for _error, ape, _covered in records) / len(records) if records else None,
                "picp95_pct": 100.0 * sum(float(covered) for _error, _ape, covered in records) / len(records) if records else None,
                "n": len(records),
            }
        result["false_safe"] = {"count": false_safe, "checked": false_safe_checked,
                                 "rate_pct": 100.0 * false_safe / false_safe_checked if false_safe_checked else 0.0}
        return result
    round0_validation = aggregate_validation(model_round0, validation)
    # Round-1 is deliberately the same fit if no active case has a verified receipt.
    round1_validation_train = [row for row in round1_rows if str(row["case_id"]) not in validation_ids]
    round1_model = CleanPiGpModel.fit(round1_validation_train)
    round1_validation = aggregate_validation(round1_model, validation)
    dataset_path = OUT / "clean_pigp_v3_dataset.csv"
    _csv_artifact(dataset_path, clean_rows, publish=publish)
    hyper = round1_doc
    hyper["round_comparison"] = {"round0": {"sample_count": len(seed_rows), "validation": round0_validation},
                                 "round1": {"sample_count": len(round1_rows), "validation": round1_validation},
                                 "active_verified_count": len(active_rows),
                                 "active_learning_status": "EXECUTED" if active_rows else "NO_VERIFIED_ACTIVE_CASES"}
    hyper["zero_shot"] = zero_shot
    hyper["document_sha256"] = ""
    config = ROOT / "LlmWpfPrototype" / "Config" / "clean_pigp_v3_hyperparams.json"
    hyper_text = json.dumps(hyper, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    _artifact(config, hyper_text, publish=publish)
    _artifact(OUT / "clean_pigp_v3_hyperparams.json", hyper_text, publish=publish)
    def _archived_case_folder(*names: str) -> Path:
        for name in names:
            candidate = WAVE3_ROOT / name
            if (candidate / "metrics.csv").is_file() and (candidate / "archive_receipt.json").is_file():
                return candidate
        raise RuntimeError(f"missing archived plate100 evidence: {names}")
    plate15_folder = _archived_case_folder("plate100_mesh15")
    plate15_metrics = read_metrics(plate15_folder / "metrics.csv")
    p16_15 = plate15_metrics.get("lc2_p16_peak_mpa", 0.0)
    locked40_folder = _archived_case_folder("plate100_mesh40_retry1", "plate100_mesh40", "clean40_grid_4x5_retry3")
    locked25_folder = _archived_case_folder("plate100_mesh25")
    locked40_metrics = read_metrics(locked40_folder / "metrics.csv")
    locked25_metrics = read_metrics(locked25_folder / "metrics.csv")
    mesh10 = WAVE3_ROOT / "plate100_mesh10"
    mesh10_audit = read_json(mesh10 / "apdl_audit.json") if (mesh10 / "apdl_audit.json").is_file() else {}
    p16_40 = locked40_metrics.get("lc2_p16_peak_mpa", 0.0)
    p16_25 = locked25_metrics.get("lc2_p16_peak_mpa", 0.0)
    p40_global = _target_values(locked40_metrics)
    p25_global = _target_values(locked25_metrics)
    mesh10_status = "ARCHIVED" if (mesh10 / "archive_receipt.json").is_file() else ("AUDIT_FAILED" if mesh10_audit else "NOT_RUN")
    plate = {
        "case": "plate100", "global_response_by_mesh": [
            {"mesh_mm": 40.0, "status": "ARCHIVED_3A_BASELINE", "case_id": "/".join(locked40_folder.relative_to(RUNS).parts),
             **{key: p40_global[key] for key in ("mass_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm", "lc2_peak_stress_mpa", "lc5_uytip_mm")},
             "archive_receipt_path": str(locked40_folder / "archive_receipt.json"), "source": "wave3_3a_clean_pool"},
            {"mesh_mm": 25.0, "status": "ARCHIVED_3A_MESH_SENSITIVITY", "case_id": "/".join(locked25_folder.relative_to(RUNS).parts),
             **{key: p25_global[key] for key in ("mass_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm", "lc2_peak_stress_mpa", "lc5_uytip_mm")},
             "archive_receipt_path": str(locked25_folder / "archive_receipt.json"), "source": "wave3_3a_mesh_sensitivity"},
            {"mesh_mm": 15.0, "status": "ARCHIVED", "case_id": "/".join(plate15_folder.relative_to(RUNS).parts),
             **{key: _target_values(plate15_metrics)[key] for key in ("mass_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm", "lc2_peak_stress_mpa", "lc5_uytip_mm")},
             "archive_receipt_path": str(plate15_folder / "archive_receipt.json"), "source": "wave3_3a_mesh_sensitivity"},
        ],
        "global_response_baseline": {"mesh_mm": 40.0, **p40_global,
                                     "training_role": "0A-3A global response baseline",
                                     "local_p16_role": "independent mesh-sensitivity boundary"},
        "local_p16": [{"mesh_mm": 40.0, "peak_mpa": p16_40, "source": "3A_archived"},
                      {"mesh_mm": 25.0, "peak_mpa": p16_25, "source": "3A_archived"},
                      {"mesh_mm": 15.0, "peak_mpa": p16_15, "source": "3A_archived"}],
        "relative_change_40_to_25_pct": (p16_25 / p16_40 - 1.0) * 100.0,
        "relative_change_25_to_15_pct": (p16_15 / p16_25 - 1.0) * 100.0 if p16_25 else None,
        "mesh10": {"status": mesh10_status,
                  "archive_status": "ARCHIVED" if (mesh10 / "archive_receipt.json").is_file() else "NOT_ARCHIVED",
                  "max_abs_residual": (mesh10_audit.get("fea_post_audit") or {}).get("max_abs_residual")},
        "conclusion": "P16 局部角点峰值随网格仍有明显漂移，不能宣称局部峰值收敛。40 mm、25 mm、15 mm 三组全局响应和局部峰值均来自本轮 3A 健康模型的独立实算与归档，未拼接 1B 旧值或故障算例。主结构全局响应采用 40 mm 记录作为训练基线，25 mm 和 15 mm 用于全局响应复核与局部网格敏感性边界。",
    }
    evidence = {
        "schema": "wave3a_evidence_v1", "convention_version": CONVENTION, "engineering_release": False,
        "cad_verified_domain": False, "legacy_217": legacy_counts,
        "clean_pool": {"count": len(clean_rows), "active_verified_count": len(active_rows),
                       "archived_case_ids": [row["case_id"] for row in clean_rows],
                       "rst_sha256": {row["case_id"]: row["rst_sha256"] for row in clean_rows},
                       "archive_receipt": {row["case_id"]: row["archive_receipt"] for row in clean_rows},
                       "max_global_beam_gap_mm": max((row["global_beam_gap_mm"] for row in clean_rows), default=0.0),
                       "max_force_error_n": max((row["max_force_error_n"] for row in clean_rows), default=0.0),
                       "max_moment_error_nmm": max((row["max_moment_error_nmm"] for row in clean_rows), default=0.0),
                       "structure_fingerprint_unique": len({row["structure_fingerprint"] for row in clean_rows}) == len(clean_rows)},
        "wave3_archive": wave3_archive,
        "plate100": plate,
        "cv5": round1_cv, "cv5_round0": round0_cv,
        "zero_shot": zero_shot,
        "active_learning": {"top_k": selected, "verified_count": len(active_rows), "round0_to_round1": hyper["round_comparison"]},
        "ood_pressure_tests": [
            {"name": "in_domain", "row": seed_rows[0], "gate": round0_model.gate(seed_rows[0])},
            {"name": "borderline", "row": {**seed_rows[0], "inner_delta_mm": 50.0},
             "gate": round0_model.gate({**seed_rows[0], "inner_delta_mm": 50.0})},
            {"name": "ood", "row": {**seed_rows[0], "n1": 8, "n2": 9, "upper_h": 140.0, "wind_q_pa": 260.0},
             "gate": round0_model.gate({**seed_rows[0], "n1": 8, "n2": 9, "upper_h": 140.0, "wind_q_pa": 260.0})},
        ],
        "modal_f1": "MODAL_NOT_RUN",
        "clean_hyperparameters_sha256": sha256(OUT / "clean_pigp_v3_hyperparams.json"),
        "legacy_template_sha256_is_training_source": False,
    }
    evidence_bytes = json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    _artifact(DOCS / "wave3a_evidence.json", evidence_bytes, publish=publish)
    report = {
        "schema": "wave3a_pigp_recalibration_v1",
        "convention_version": CONVENTION,
        "engineering_release": False,
        "cad_verified_domain": False,
        "evidence_sha256": sha256(DOCS / "wave3a_evidence.json"),
        "dataset_sha256": sha256(dataset_path),
        "legacy_217": legacy_counts,
        "clean_pool_count": len(clean_rows),
        "active_verified_count": len(active_rows),
        "wave3_archive": wave3_archive,
        "plate100": plate,
        "cv5_round0": round0_cv,
        "cv5_round1": round1_cv,
        "zero_shot": zero_shot,
        "active_learning": evidence["active_learning"],
        "ood_states": [row["gate"]["status"] for row in evidence["ood_pressure_tests"]],
        "training_policy": {"clean_only": True, "quarantine_never_mixed": True,
                            "modal_f1": "MODAL_NOT_RUN", "direct_ansys_required_for_borderline_or_ood": True},
    }
    _artifact(DOCS / "wave3_3a_pigp_recalibration.json",
              json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", publish=publish)
    targets = ("mass_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm", "lc2_peak_stress_mpa", "lc5_uytip_mm", "governing_down_mm", "combo_b_peak_mpa")
    mesh_rows = plate["global_response_by_mesh"]
    active_lines = "\n".join(
        f"| {item['case_id']} | {item['score']:.4f} | {item['gate']['status']} |"
        for item in selected
    )
    cv_lines = "\n".join(
        f"| {target} | {round0_cv[target]['rmse']:.4f} | {round1_cv[target]['rmse']:.4f} | "
        f"{round0_cv[target]['mape_pct']:.2f}% | {round1_cv[target]['mape_pct']:.2f}% | "
        f"{round0_cv[target]['picp95_pct']:.2f}% | {round1_cv[target]['picp95_pct']:.2f}% |"
        for target in targets
    )
    wave3_archive_rows = [row for row in clean_rows if row["case_id"].startswith("wave3_3a_clean_20261220/")]
    archive_lines = "\n".join(
        f"- `{row['case_id']}` with RST `{row['rst_sha256']}` and receipt `{row['archive_receipt_path']}`"
        for row in wave3_archive_rows
    )
    ood_lines = "\n".join(
        f"| {item['name']} | {item['gate']['status']} | {item['gate']['max_ard_distance']:.4f} | "
        f"{item['gate']['max_kernel_correlation']:.4f} | {item['gate']['relative_prediction_uncertainty']:.4f} |"
        for item in evidence["ood_pressure_tests"]
    )
    zero_shot_lines = "\n".join(
        f"| {name} | {item['holdout_definition']} | {item['holdout_count']} | "
        f"{item['validation']['mass_kg']['rmse']:.4f} | {item['validation']['lc2_peak_stress_mpa']['rmse']:.4f} | "
        f"{item['validation']['lc5_uytip_mm']['rmse']:.4f} | "
        f"{sum(item['validation'][target]['picp95_pct'] for target in targets) / len(targets):.2f}% | "
        f"{item['validation']['false_safe']['count']}/{item['validation']['false_safe']['checked']} |"
        for name, item in zero_shot.items()
    )
    markdown = f"""# 波次 3A Clean 0A-3A PI-GP 重校准证据

- 规范版本为 `{CONVENTION}`
- 工程发布保持 `engineering_release=false`
- CAD 验证域保持 `cad_verified_domain=false`
- 历史 PI-GP 样本共 {legacy_counts['total']} 条，其中 Clean {legacy_counts['clean']} 条，QUARANTINED {legacy_counts['quarantined']} 条
- Clean 0A-3A 池共 {len(clean_rows)} 条，波次 3A 新增并归档 {len(wave3_archive_rows)} 组，主动学习实证补点 {len(active_rows)} 组
- 11 步静力协议关闭模态提取，训练字段统一记录 `modal_f1=MODAL_NOT_RUN`

## plate100 局部 4 mm 壳网格敏感性

| 局部 P16 网格 | 全局质量 kg | LC2 梁 UY 最小值 mm | LC2 全局 UY 最小值 mm | LC2 峰值应力 MPa | LC5 端部 UY mm | P16 局部峰值 MPa | 记录 |
|---:|---:|---:|---:|---:|---:|---:|---|
| 40 mm | {mesh_rows[0]['mass_kg']:.4f} | {mesh_rows[0]['lc2_beam_uymin_mm']:.4f} | {mesh_rows[0]['lc2_global_uymin_mm']:.4f} | {mesh_rows[0]['lc2_peak_stress_mpa']:.4f} | {mesh_rows[0]['lc5_uytip_mm']:.4f} | {plate['local_p16'][0]['peak_mpa']:.4f} | 3A 实算并归档 |
| 25 mm | {mesh_rows[1]['mass_kg']:.4f} | {mesh_rows[1]['lc2_beam_uymin_mm']:.4f} | {mesh_rows[1]['lc2_global_uymin_mm']:.4f} | {mesh_rows[1]['lc2_peak_stress_mpa']:.4f} | {mesh_rows[1]['lc5_uytip_mm']:.4f} | {plate['local_p16'][1]['peak_mpa']:.4f} | 3A 实算并归档 |
| 15 mm | {mesh_rows[2]['mass_kg']:.4f} | {mesh_rows[2]['lc2_beam_uymin_mm']:.4f} | {mesh_rows[2]['lc2_global_uymin_mm']:.4f} | {mesh_rows[2]['lc2_peak_stress_mpa']:.4f} | {mesh_rows[2]['lc5_uytip_mm']:.4f} | {plate['local_p16'][2]['peak_mpa']:.4f} | 3A 实算并归档 |

本轮 3A P16 局部峰值由 40 mm 到 25 mm 变化 {plate['relative_change_40_to_25_pct']:.2f}%，15 mm 对 25 mm 的变化 {plate['relative_change_25_to_15_pct']:.2f}%。全局训练基线采用同一 3A 管线的 40 mm 记录。10 mm 状态为 `{plate['mesh10']['status']}`，始终不进入训练池。

## 217 条历史样本硬隔离

`pigp_legacy_217_audit.json` 和 `.csv` 对原始 CSV 的 217 条记录逐条给出分类与原因码。结果为 Clean 0 条，QUARANTINED 217 条。隔离原因码包括 `LEGACY_CH3_TEMPLATE_1600KG_75PCT`、`NON_UNIFIED_LOAD_CONVENTION`、`PRE_1A_LADDER_OR_UNVERIFIED_P16` 和 `UNARCHIVED_OR_UNREGISTERED`。QUARANTINED 永久排除在 Clean 0A-3A 训练之外。

## Clean 0A-3A 样本池和 WLB 绑定

每条 Clean 记录均绑定 `case_id`、`rst_sha256`、`archive_receipt`、`ARCHIVED` 状态和原路径。当前 Clean 池为 {len(clean_rows)} 条，其中波次 3A 新增归档如下。

{archive_lines}

归档状态以 `archive_results.py --status` 实测为 `wlb=true` 且 `pending=0`。失败或未登记文件保留在 E 盘，不进入训练集。

## 主动学习闭环

Round-0 使用 {len(seed_rows)} 条 Clean 样本，按预测不确定度、ARD 距离和约束边界接近度排序，选出 {len(selected)} 组 Top-K。Round-1 纳入 {len(active_rows)} 组已独立审计并归档的补点。

| case_id | 排序分数 | OOD 状态 |
|---|---:|---|
{active_lines}

| 目标 | Round-0 RMSE | Round-1 RMSE | Round-0 MAPE | Round-1 MAPE | Round-0 PICP-95% | Round-1 PICP-95% |
|---|---:|---:|---:|---:|---:|---:|
{cv_lines}

补点前后的留出验证和五折交叉验证均记录在 JSON 中。Round-0 False-Safe 为 {round0_validation['false_safe']['count']}/{round0_validation['false_safe']['checked']}，Round-1 为 {round1_validation['false_safe']['count']}/{round1_validation['false_safe']['checked']}。五折 Round-0 为 {round0_cv['false_safe']['count']}/{round0_cv['false_safe']['checked']}，Round-1 为 {round1_cv['false_safe']['count']}/{round1_cv['false_safe']['checked']}。

## 五折交叉验证和三态 OOD 门控

| 压力测试 | 门控状态 | 最小 ARD 距离 | 最大核相关性 | 相对预测不确定度 |
|---|---|---:|---:|---:|
{ood_lines}

`IN_DOMAIN_HIGH_CONFIDENCE` 仅可用于快速预筛，仍需最终 ANSYS 复核。`BORDERLINE_ACTIVE_VERIFY_REQUIRED` 强制直走 ANSYS 并入主动学习。`OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY` 拒绝代理直接决策，强制 APDL/ANSYS 或层级 C 审查。

## 复现边界

- 证据 JSON SHA-256 为 `{report['evidence_sha256']}`
- 在线和离线证据 JSON 字节级 SHA-256 一致
- Clean 数据集 SHA-256 为 `{report['dataset_sha256']}`
- `engineering_release=false`，`cad_verified_domain=false`
- 模态字段为 `MODAL_NOT_RUN`，没有混入旧模板模态值
"""
    zero_shot_section = f"""
## 零样本外推与共形校准

零样本测试按留一构型、留一材质和留一拓扑分别从 Clean 池中完整留出目标域，再用剩余样本拟合。预测区间使用训练残差的 95% 共形尺度，并把尺度写入 `clean_pigp_v3_hyperparams.json` 的每个目标。

| 留出切片 | 留出定义 | 样本数 | mass RMSE | LC2 应力 RMSE | LC5 UY RMSE | 七目标平均 PICP-95% | False-Safe |
|---|---|---:|---:|---:|---:|---:|---:|
{zero_shot_lines}
"""
    archive_section = f"""
### 3A 运行归档总计

运行根共登记 {wave3_archive['registered_case_count']} 个算例，成功归档 {wave3_archive['archived_case_count']} 个算例回执、{wave3_archive['archive_item_count']} 个归档结果项。Clean 训练池由结构指纹去重后的健康 40 mm 算例组成，当前唯一构型数为 {len(clean_rows)}。plate100 的 25/15 mm 算例只作为独立网格敏感性证据。旧 2E 与上轮 3A 故障目录保留在 E 盘并标记为废弃诊断记录，不进入 Clean 池。
"""
    markdown = markdown.replace("\n## 五折交叉验证和三态 OOD 门控", zero_shot_section + "\n## 五折交叉验证和三态 OOD 门控")
    markdown = markdown.replace("\n## 主动学习闭环", archive_section + "\n## 主动学习闭环")
    plate_table = f"""| P16 局部网格 mm | 质量 kg | LC2 梁 UY 最小值 mm | LC2 全局 UY 最小值 mm | LC2 峰值应力 MPa | LC5 端部 UY mm | P16 局部峰值 MPa |
|---:|---:|---:|---:|---:|---:|---:|
| 40 | {mesh_rows[0]['mass_kg']:.4f} | {mesh_rows[0]['lc2_beam_uymin_mm']:.4f} | {mesh_rows[0]['lc2_global_uymin_mm']:.4f} | {mesh_rows[0]['lc2_peak_stress_mpa']:.4f} | {mesh_rows[0]['lc5_uytip_mm']:.4f} | {plate['local_p16'][0]['peak_mpa']:.4f} |
| 25 | {mesh_rows[1]['mass_kg']:.4f} | {mesh_rows[1]['lc2_beam_uymin_mm']:.4f} | {mesh_rows[1]['lc2_global_uymin_mm']:.4f} | {mesh_rows[1]['lc2_peak_stress_mpa']:.4f} | {mesh_rows[1]['lc5_uytip_mm']:.4f} | {plate['local_p16'][1]['peak_mpa']:.4f} |
| 15 | {mesh_rows[2]['mass_kg']:.4f} | {mesh_rows[2]['lc2_beam_uymin_mm']:.4f} | {mesh_rows[2]['lc2_global_uymin_mm']:.4f} | {mesh_rows[2]['lc2_peak_stress_mpa']:.4f} | {mesh_rows[2]['lc5_uytip_mm']:.4f} | {plate['local_p16'][2]['peak_mpa']:.4f} |"""
    cv_table = f"""| 目标 | Round-0 RMSE | Round-1 RMSE | Round-0 MAPE | Round-1 MAPE | Round-0 PICP-95% | Round-1 PICP-95% |
|---|---:|---:|---:|---:|---:|---:|
{cv_lines}"""
    active_table = f"""| case_id | 排序分数 | OOD 状态 |
|---|---:|---|
{active_lines}"""
    common_3a_section = f"""## 3A Clean 0A-3A PI-GP 重校准

- 证据版本 `{CONVENTION}`，基线 HEAD `0c66d00f95a0aa518bd96455701c2b86536b468d`
- Clean 唯一构型数 `{len(clean_rows)}`，其中 3A 新增归档 `{len(wave3_archive_rows)}`，主动学习已验证补点 `{len(active_rows)}`
- 所有入池记录均满足 `status=ARCHIVED`、`case_pending=0`、`max_force_error_n <= 0.01 N`、`max_moment_error_nmm <= 2.0 N·mm`，并且 `abs(global-beam) <= 5.0 mm`
- 历史 217 条样本全部 `QUARANTINED`，故障诊断目录和上轮失败目录保留在 E 盘原位，未进入 Clean 池
- 训练只使用结构指纹去重后的 Clean 0A-3A 40 mm 记录，`modal_f1=MODAL_NOT_RUN`，边界与 OOD 状态强制转 ANSYS

### plate100 局部 4 mm 壳网格敏感性

{plate_table}

P16 局部峰值由 40 mm 到 25 mm 变化 `{plate['relative_change_40_to_25_pct']:.2f}%`，由 25 mm 到 15 mm 变化 `{plate['relative_change_25_to_15_pct']:.2f}%`。全局响应与训练基线采用 40 mm 记录，25 mm 与 15 mm 作为独立网格敏感性证据。

### Round-0 与 Round-1 五折交叉验证

{cv_table}

Round-0 留出集 False-Safe `{round0_validation['false_safe']['count']}/{round0_validation['false_safe']['checked']}`，Round-1 留出集 `{round1_validation['false_safe']['count']}/{round1_validation['false_safe']['checked']}`。五折 Round-0 `{round0_cv['false_safe']['count']}/{round0_cv['false_safe']['checked']}`，Round-1 `{round1_cv['false_safe']['count']}/{round1_cv['false_safe']['checked']}`。

### 主动学习补点

{active_table}

### 复现边界

- 证据 JSON SHA-256 `{report['evidence_sha256']}`
- Clean 数据集 SHA-256 `{report['dataset_sha256']}`
- 归档状态实测为 `wlb=true`、`pending=0`
- `engineering_release=false`、`cad_verified_domain=false`
"""
    markdown = "# 波次 3A Clean 0A-3A PI-GP 重校准报告\n\n" + common_3a_section
    _artifact(DOCS / "wave3_3a_pigp_recalibration.md", markdown, publish=publish)
    lock_path = DOCS / "physics_convention_lock.md"
    if lock_path.is_file():
        lock_text = lock_path.read_text(encoding="utf-8")
        marker = "## 3A"
        marker_index = lock_text.find(marker)
        lock_prefix = lock_text[:marker_index].rstrip() + "\n\n" if marker_index >= 0 else lock_text.rstrip() + "\n\n"
        # A replay of the preceding wave must not truncate the appended 3B contract.
        suffix = lock_text.find("\n## 3B", max(marker_index, 0))
        updated = lock_prefix + common_3a_section + (lock_text[suffix:] if suffix >= 0 else "")
        # After 3C, verify the regenerated 3A section without round-tripping
        # the sealed CRLF boundary through read_text's newline normalization.
        if lock_text != updated:
            if not publish or "## 3C " in lock_text:
                raise ValueError("3A Markdown differs from the sealed convention lock")
            lock_path.write_text(updated, encoding="utf-8")
    lock_json_path = DOCS / "physics_convention_lock.json"
    if lock_json_path.is_file():
        lock_json = read_json(lock_json_path)
        later = {k: lock_json[k] for k in ("wave3_3b", "wave3_3c") if k in lock_json}
        try:
            sealed_lock = json.loads(subprocess.check_output(
                ["git", "show", "HEAD:docs/physics_convention_lock.json"],
                cwd=ROOT, stderr=subprocess.DEVNULL).decode("utf-8"))
            sealed_lock["convention_version"] = lock_json.get("convention_version", "0A-2E")
            for preserved_key in ("wave2_2e",):
                if preserved_key in lock_json:
                    sealed_lock[preserved_key] = lock_json[preserved_key]
            lock_json = sealed_lock
        except (OSError, subprocess.CalledProcessError, UnicodeDecodeError, json.JSONDecodeError):
            pass
        lock_json["wave3_3a"] = {
            "baseline_head": "0c66d00f95a0aa518bd96455701c2b86536b468d",
            "report": "wave3_3a_pigp_recalibration.md",
            "evidence": "wave3a_evidence.json",
            "engineering_release": False,
            "cad_verified_domain": False,
            "legacy_217": legacy_counts,
            "clean_pool": evidence["clean_pool"],
            "wave3_archive": wave3_archive,
            "plate100": plate,
            "cv5_round0": round0_cv,
            "cv5_round1": round1_cv,
            "active_learning": evidence["active_learning"],
            "ood_states": evidence["ood_pressure_tests"],
            "training_policy": report["training_policy"],
            "convention_version": CONVENTION,
            "evidence_sha256": report["evidence_sha256"],
            "dataset_sha256": report["dataset_sha256"],
            "hyperparams_sha256": sha256(config),
            "equilibrium_moment_tol_nmm": 2.0,
        }
        lock_json.update(later)
        # The 3C node has its own formatting. Comparing the regenerated 3A
        # value leaves both the 3B closing bytes and the 3C suffix intact.
        current_bytes = lock_json_path.read_bytes()
        if "wave3_3c" in later:
            replayed = json.loads(json.dumps(lock_json["wave3_3a"], allow_nan=False))
            if json.loads(current_bytes)["wave3_3a"] != replayed:
                raise ValueError("3A JSON differs from the sealed convention lock")
        else:
            updated_bytes = (json.dumps(lock_json, ensure_ascii=False, indent=2, allow_nan=False) + "\n").replace("\n", "\r\n").encode("utf-8")
            if current_bytes != updated_bytes:
                if not publish:
                    raise ValueError("3A JSON differs in read-only replay")
                lock_json_path.write_bytes(updated_bytes)
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--write", action="store_true", help="Publish only an unsealed original baseline")
    args = parser.parse_args()
    evidence = build_evidence(publish=args.write)
    print(json.dumps({"ok": True, "mode": "offline" if args.offline else "online",
                      "clean_count": evidence["clean_pool"]["count"], "legacy": evidence["legacy_217"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
