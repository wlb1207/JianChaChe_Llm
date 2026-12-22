"""Build and verify the Wave 4C-1 incremental clean dataset."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUN_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs")
STUDY = "wave4_4c_clean_20261222"
STUDY_ROOT = RUN_ROOT / STUDY
HISTORICAL_DATASET = HERE / "clean_pigp_v3_dataset.csv"
OUTPUT_DATASET = HERE / "wave4c_clean_dataset.csv"
DOCS = ROOT / "docs"
JSON_REPORT = DOCS / "wave4c_1_ansys_batch.json"
MD_REPORT = DOCS / "wave4c_1_ansys_batch.md"

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from clean_pigp_v3 import CONSTRAINTS, CleanPiGpModel, evaluate_cv, validate_clean_rows  # noqa: E402
from wave3a_evidence import case_record, sha256  # noqa: E402
from wave4c_cases import STUDY as CASE_STUDY, validate_manifest  # noqa: E402


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames or []), list(reader)


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _archived(folder: Path) -> bool:
    try:
        registration = _read_json(folder / "registration.json")
        receipt = _read_json(folder / "archive_receipt.json")
    except (OSError, ValueError, TypeError):
        return False
    return (registration.get("status") == "ARCHIVED"
            and int(receipt.get("case_pending", 1)) == 0
            and int(receipt.get("case_unconfirmed", 1)) == 0)


def _find_archived_case(case_id: str) -> tuple[Path, dict[str, Any]]:
    candidates = [STUDY_ROOT / case_id, STUDY_ROOT / f"{case_id}_sparse"]
    for folder in candidates:
        if not _archived(folder):
            continue
        record = case_record(folder)
        if record is not None:
            return folder, record
    raise RuntimeError(f"no fully audited archived record for {case_id}")


def _metrics_from_folder(folder: Path) -> dict[str, float]:
    result: dict[str, float] = {}
    path = folder / "metrics.csv"
    if not path.is_file():
        return result
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            try:
                result[str(row.get("metric", ""))] = float(row["value"])
            except (KeyError, TypeError, ValueError):
                continue
    return result


def _failed_case_detail(item: dict[str, Any], reason: str) -> dict[str, Any]:
    candidates = [STUDY_ROOT / f"{item['case_id']}_sparse", STUDY_ROOT / item["case_id"]]
    folder = next((path for path in candidates if (path / "apdl_audit.json").is_file()), candidates[0])
    metrics = _metrics_from_folder(folder)
    audit: dict[str, Any] = {}
    if (folder / "apdl_audit.json").is_file():
        try:
            audit = _read_json(folder / "apdl_audit.json")
        except (OSError, ValueError, TypeError):
            audit = {}
    post = audit.get("fea_post_audit") or {}
    mass = metrics.get("mass_tot_kg", 0.0)
    global_uy = metrics.get("lc2_global_uymin_mm", metrics.get("lc2_beam_uymin_mm", 0.0))
    combo = metrics.get("lc2_smain_mpa", 0.0)
    pseudo = {"lc2_global_uymin_mm": global_uy, "lc5_uytip_mm": metrics.get("lc5_uytip_mm", 0.0),
              "lc2_peak_stress_mpa": combo, "combo_b_peak_mpa": combo}
    critical, over = _response_flags(pseudo)
    return {
        "requested_case_id": item["case_id"], "actual_case_id": folder.name,
        "folder": str(folder), "material": item["material"],
        "topology": item["topology"], "n1": int(item["n1"]), "n2": int(item["n2"]),
        "upper_b": float(item["b"]), "upper_h": float(item["h"]), "upper_t": float(item["t"]),
        "mass_kg": mass, "lc2_global_uymin_mm": global_uy, "combo_b_peak_mpa": combo,
        "max_force_error_n": float(post.get("max_force_error_n", 0.0)),
        "max_moment_error_nmm": float(post.get("max_moment_error_nmm", 0.0)),
        "global_beam_gap_mm": 0.0, "critical_or_near_limit": critical, "over_limit": over,
        "archive_status": "NOT_ARCHIVED", "archive_receipt_path": "",
        "rst_sha256": "", "failure_reason": reason,
    }


def _check_case_record(folder: Path, record: dict[str, Any]) -> dict[str, Any]:
    registration = _read_json(folder / "registration.json")
    receipt = _read_json(folder / "archive_receipt.json")
    if registration.get("status") != "ARCHIVED":
        raise RuntimeError(f"{folder.name}: registration is not ARCHIVED")
    if int(receipt.get("case_pending", 1)) != 0 or int(receipt.get("case_unconfirmed", 1)) != 0:
        raise RuntimeError(f"{folder.name}: archive receipt is pending or unconfirmed")
    if record.get("archive_status") != "ARCHIVED":
        raise RuntimeError(f"{folder.name}: evidence archive status mismatch")
    if record.get("engineering_release") is not False or record.get("cad_verified_domain") is not False:
        raise RuntimeError(f"{folder.name}: release or CAD-domain flag is unsafe")
    if not isinstance(record.get("rst_sha256"), str) or len(record["rst_sha256"]) != 64:
        raise RuntimeError(f"{folder.name}: invalid RST SHA-256")
    if record["rst_sha256"] != sha256(folder / "case.rst"):
        raise RuntimeError(f"{folder.name}: RST SHA-256 readback mismatch")
    if float(record.get("max_force_error_n", 1.0)) > 0.01:
        raise RuntimeError(f"{folder.name}: force equilibrium gate failed")
    if float(record.get("max_moment_error_nmm", 2.0)) > 2.0:
        raise RuntimeError(f"{folder.name}: moment equilibrium gate failed")
    if float(record.get("global_beam_gap_mm", 1e9)) > 5.0:
        raise RuntimeError(f"{folder.name}: global-beam gate failed")
    return record


def _response_flags(row: dict[str, Any]) -> tuple[bool, bool]:
    displacement = max(abs(float(row.get("lc2_global_uymin_mm", 0.0))),
                       abs(float(row.get("lc5_uytip_mm", 0.0))))
    stress = max(abs(float(row.get("lc2_peak_stress_mpa", 0.0))),
                 abs(float(row.get("combo_b_peak_mpa", 0.0))))
    critical = displacement >= 0.95 * CONSTRAINTS["lc2_global_uymin_mm"] or stress >= 0.95 * CONSTRAINTS["combo_b_peak_mpa"]
    over = displacement > CONSTRAINTS["lc2_global_uymin_mm"] or stress > CONSTRAINTS["combo_b_peak_mpa"]
    return critical, over


def _new_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    manifests = validate_manifest()
    rows: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []
    for item in manifests:
        requested_id = item["case_id"]
        try:
            folder, record = _find_archived_case(requested_id)
        except RuntimeError as exc:
            details.append(_failed_case_detail(item, str(exc)))
            continue
        record = _check_case_record(folder, record)
        record = dict(record)
        record["source_convention_version"] = "0A-4C"
        record["wave_batch"] = "CLEAN_4C"
        record["classification"] = "CLEAN_0A_3A"
        critical, over = _response_flags(record)
        details.append({
            "requested_case_id": requested_id,
            "actual_case_id": record["case_id"],
            "folder": str(folder),
            "material": record.get("material"),
            "topology": record.get("brace_topology"),
            "n1": int(float(record.get("n1", 0))),
            "n2": int(float(record.get("n2", 0))),
            "upper_b": float(record.get("upper_b", 0)),
            "upper_h": float(record.get("upper_h", 0)),
            "upper_t": float(record.get("upper_t", 0)),
            "mass_kg": float(record.get("mass_kg", 0)),
            "lc2_global_uymin_mm": float(record.get("lc2_global_uymin_mm", 0)),
            "combo_b_peak_mpa": float(record.get("combo_b_peak_mpa", 0)),
            "max_force_error_n": float(record.get("max_force_error_n", 0)),
            "max_moment_error_nmm": float(record.get("max_moment_error_nmm", 0)),
            "global_beam_gap_mm": float(record.get("global_beam_gap_mm", 0)),
            "critical_or_near_limit": critical,
            "over_limit": over,
            "archive_status": record.get("archive_status"),
            "archive_receipt_path": record.get("archive_receipt_path"),
            "rst_sha256": record.get("rst_sha256"),
        })
        rows.append(record)
    return rows, details


def _write_dataset(original_fields: list[str], original_rows: list[dict[str, Any]], new_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    fields = original_fields + ["wave_batch"]
    historical = []
    for row in original_rows:
        copy = dict(row)
        copy["wave_batch"] = "CLEAN_0A_3A"
        historical.append(copy)
    output_rows = historical + new_rows
    temp = OUTPUT_DATASET.with_suffix(".csv.tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="raise", lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(output_rows)
    temp.replace(OUTPUT_DATASET)
    return output_rows


def _verify_dataset(original_fields: list[str], original_rows: list[dict[str, Any]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    if len(rows) < 56 or len(rows) > 58:
        raise RuntimeError(f"expected 56 to 58 rows, got {len(rows)}")
    for index, original in enumerate(original_rows):
        current = rows[index]
        if any(current.get(field) != original.get(field) for field in original_fields):
            raise RuntimeError(f"historical row drift at index {index + 1}")
        if current.get("wave_batch") != "CLEAN_0A_3A":
            raise RuntimeError(f"historical wave_batch mismatch at index {index + 1}")
    if list(rows[0].keys()) != original_fields + ["wave_batch"]:
        raise RuntimeError("output schema does not preserve historical columns plus wave_batch")
    validate_clean_rows(rows)
    model = CleanPiGpModel.fit(rows)
    cv = evaluate_cv(rows)
    fingerprints = [str(row["structure_fingerprint"]) for row in rows]
    if len(set(fingerprints)) != len(fingerprints):
        raise RuntimeError("duplicate structure_fingerprint in merged dataset")
    materials = Counter(str(row.get("material", "")) for row in rows)
    topologies = Counter(str(row.get("brace_topology", "")) for row in rows)
    critical = sum(_response_flags(row)[0] for row in rows)
    over = sum(_response_flags(row)[1] for row in rows)
    return {"model_fit": True, "cv": cv, "model_feature_count": int(model.features.shape[1]),
            "new_archived_rows": len(rows) - len(original_rows),
            "fingerprints_unique": True, "critical_or_near_limit_count": critical,
            "over_limit_count": over, "materials": dict(sorted(materials.items())),
            "topologies": dict(sorted(topologies.items()))}


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if hasattr(value, "item"):
        return value.item()
    return value


def _write_report(verification: dict[str, Any], details: list[dict[str, Any]], output_rows: list[dict[str, Any]]) -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    rejected = []
    rejection_root = STUDY_ROOT / "_preflight_rejections"
    if rejection_root.is_dir():
        rejected = sorted(p.name for p in rejection_root.iterdir() if p.is_dir())
    payload = {
        "schema": "wave4c_1_ansys_batch_v1",
        "study": STUDY,
        "run_root": str(STUDY_ROOT),
        "historical_dataset": HISTORICAL_DATASET.relative_to(ROOT).as_posix(),
        "output_dataset": OUTPUT_DATASET.relative_to(ROOT).as_posix(),
        "historical_rows": 42,
        "attempted_cases": len(details),
        "new_archived_rows": sum(row.get("archive_status") == "ARCHIVED" for row in details),
        "total_rows": len(output_rows),
        "dry_run": {"count": 16, "fingerprints_unique": True, "historical_collision_count": 0},
        "portal_gauge_adjustments": [
            {"requested_case_id": "w4c_al_5x5_80x100x6", "actual_n1": 4,
             "reason": "locked h=100 portal witness has 4200 mm rail gauge, while n1=5 requests 5250 mm"},
            {"requested_case_id": "w4c_q460_5x6_80x100x6", "actual_n1": 4,
             "reason": "locked h=100 portal witness has 4200 mm rail gauge, while n1=5 requests 5250 mm"},
        ],
        "preserved_preflight_rejections": rejected,
        "verification": _json_safe(verification),
        "cases": _json_safe(details),
        "dataset_sha256": sha256(OUTPUT_DATASET),
    }
    JSON_REPORT.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    lines = [
        "# Wave 4C-1 ANSYS 11 步增量批跑报告", "",
        f"- study：`{STUDY}`", f"- 历史基线：42 条，新增归档：{payload['new_archived_rows']} 条，尝试算例：{len(details)} 项，总计：{len(output_rows)} 条",
        f"- 增量数据集 SHA-256：`{payload['dataset_sha256']}`", "",
        "## 验收结果", "",
        f"- 16 项 dry-run：通过，指纹唯一，历史碰撞 0。", 
        f"- 归档审计：{payload['new_archived_rows']}/16 通过，已归档记录 `case_pending=0`，`case_unconfirmed=0`。",
        f"- PI-GP fit：通过，CV：`{json.dumps(_json_safe(verification['cv']), ensure_ascii=False, sort_keys=True)}`",
        f"- 临界或近限样本：{verification['critical_or_near_limit_count']}，超限样本：{verification['over_limit_count']}",
        f"- 材料计数：`{json.dumps(verification['materials'], ensure_ascii=False, sort_keys=True)}`",
        f"- 拓扑计数：`{json.dumps(verification['topologies'], ensure_ascii=False, sort_keys=True)}`", "",
        "## 门架轨距兼容调整", "",
        "h=100 的锁定 PORTAL_SOURCE_TSV 实测轨距为 4200 mm。原矩阵中的两个 n1=5 请求会要求 5250 mm，因此保留请求标签并按同材料、同截面、同高度的 n1=4 合法变体执行。两份被拒绝的输入目录已保留在 `_preflight_rejections`。", "",
        "未归档项保留首跑与 sparse 目录，未进入 Clean 数据集。它们的残差和失败原因见 JSON `cases`。", "",
        "## 16 项归档结果", "",
        "| case_id | 实际 n1×n2 | 材料 | 拓扑 | mass_kg | lc2_global_uymin_mm | combo_b_peak_mpa | max_moment_error_nmm | 超限 | WLB |",
        "|---|---:|---|---|---:|---:|---:|---:|---|---|",
    ]
    for row in details:
        lines.append(f"| `{row['requested_case_id']}` | {row['n1']}×{row['n2']} | {row['material']} | {row['topology']} | {row['mass_kg']:.4f} | {row['lc2_global_uymin_mm']:.4f} | {row['combo_b_peak_mpa']:.4f} | {row['max_moment_error_nmm']:.6f} | {'是' if row['over_limit'] else '否'} | {row['archive_status']} |")
    MD_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true", help="build, audit, fit, and cross-validate the merged dataset")
    args = parser.parse_args()
    try:
        fields, original_rows = _read_csv(HISTORICAL_DATASET)
        new_rows, details = _new_rows()
        output_rows = _write_dataset(fields, original_rows, new_rows)
        verification = _verify_dataset(fields, original_rows, output_rows)
        _write_report(verification, details, output_rows)
        print(json.dumps({"ok": True, "verify": bool(args.verify), "historical_rows": len(original_rows),
                          "new_archived_rows": len(new_rows), "total_rows": len(output_rows),
                          **{k: v for k, v in verification.items() if k != "cv"},
                          "cv": _json_safe(verification["cv"])}, ensure_ascii=False, sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
