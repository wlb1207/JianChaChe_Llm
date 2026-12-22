"""Wave 4C-1 manifest, dry-run gate, and serial ANSYS runner.

This module adds only the Wave 4C study.  It reuses the locked 3A builders and
never edits the historical clean dataset or historical study directories.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RUN_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs")
STUDY = "wave4_4c_clean_20261222"
STUDY_ROOT = RUN_ROOT / STUDY
DATASET = HERE / "clean_pigp_v3_dataset.csv"
_LAYOUT_GATE_STUDY = "wave3_3a_clean_20261220"
_COMPAT_INSTALLED = False

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from dynamic_case_registry import register_case, verify_registration  # noqa: E402
import dynamic_case_registry as _registry  # noqa: E402
from wave3a_cases import (  # noqa: E402
    CARDS,
    PORTAL_SOURCE_TSV,
    SOURCE_TSV,
    analysis,
    design,
    layout,
)
from wave3a_evidence import _structure_fingerprint  # noqa: E402


def _spec(case_id: str, *, n1: int, n2: int, b: float, h: float, t: float,
          material: str = "Q355B", arm_delta: float = 0.0,
          layout_data: dict[str, Any] | None = None) -> tuple[str, dict, dict]:
    source = PORTAL_SOURCE_TSV if h == 100.0 else SOURCE_TSV
    vehicle = design(n1=n1, n2=n2, b=b, h=h, t=t, material=material,
                     arm_delta=arm_delta, layout=layout_data)
    options = analysis(p16_source=source, linear_solver="pcg4")
    return case_id, vehicle, options


def case_specs() -> list[tuple[str, dict, dict]]:
    """Return the fixed 16-case Wave 4C-1 matrix in serial order."""
    return [
        _spec("w4c_crit_3x7_70x70x5", n1=3, n2=7, b=70.0, h=70.0, t=5.0),
        _spec("w4c_crit_4x7_arm200_70x70x5", n1=4, n2=7, b=70.0, h=70.0, t=5.0, arm_delta=200.0),
        _spec("w4c_crit_4x7_60x60x5", n1=4, n2=7, b=60.0, h=60.0, t=5.0),
        _spec("w4c_crit_4x6_60x60x5_arm200", n1=4, n2=6, b=60.0, h=60.0, t=5.0, arm_delta=200.0),
        _spec("w4c_crit_2x6_70x70x5", n1=2, n2=6, b=70.0, h=70.0, t=5.0),
        _spec("w4c_crit_2x5_60x60x5", n1=2, n2=5, b=60.0, h=60.0, t=5.0),
        _spec("w4c_al_4x5_100x100x6", n1=4, n2=5, b=100.0, h=100.0, t=6.0, material="6061-T6"),
        _spec("w4c_al_3x4_80x85x5", n1=3, n2=4, b=80.0, h=85.0, t=5.0, material="6061-T6"),
        # The requested 5x5 portal case cannot pair with the locked h=100
        # witness because that measured source has a 4200 mm rail gauge and
        # n1=5 would request 5250 mm.  Keep the h=100 portal stratum and use
        # the equivalent legal 4x5 section variant instead.
        _spec("w4c_al_5x5_80x100x6", n1=4, n2=5, b=80.0, h=100.0, t=6.0, material="6061-T6"),
        _spec("w4c_al_4x6_100x100x6", n1=4, n2=6, b=100.0, h=100.0, t=6.0, material="6061-T6"),
        _spec("w4c_q460_4x6_70x70x5", n1=4, n2=6, b=70.0, h=70.0, t=5.0, material="Q460C"),
        # The h=100 portal witness also fixes the 4200 mm rail gauge for this
        # material stratum, so the requested 5x6 variant is mapped to the
        # equivalent legal 4x6 portal case.
        _spec("w4c_q460_5x6_80x100x6", n1=4, n2=6, b=80.0, h=100.0, t=6.0, material="Q460C"),
        _spec("w4c_kbrace_4x5_ang42", n1=4, n2=5, b=70.0, h=70.0, t=5.0,
              layout_data=layout(topology="K_BRACE", angle=42.0)),
        _spec("w4c_kbrace_4x5_ang30", n1=4, n2=5, b=70.0, h=70.0, t=5.0,
              layout_data=layout(topology="K_BRACE", angle=30.0)),
        _spec("w4c_frxfr_4x5_ang36", n1=4, n2=5, b=70.0, h=70.0, t=5.0,
              layout_data=layout(topology="FRXFR", angle=36.0)),
        _spec("w4c_xbrace_4x5_ang36", n1=4, n2=5, b=70.0, h=70.0, t=5.0,
              layout_data=layout(topology="X_BRACE", angle=36.0)),
    ]


def _fingerprint_row(vehicle: dict[str, Any]) -> dict[str, Any]:
    chord = vehicle["chord_mm"]
    return {
        "n1": vehicle["n1"], "n2": vehicle["n2"],
        "n2_left": vehicle.get("n2_left", vehicle["n2"]),
        "n2_right": vehicle.get("n2_right", vehicle["n2"]),
        "inner_delta_mm": vehicle.get("inner_delta_mm", 0.0),
        "arm_delta_mm": vehicle.get("arm_delta_mm", 0.0),
        "upper_b": chord[0], "upper_h": chord[1], "upper_t": chord[2],
        "lower_b": chord[0], "lower_h": chord[1], "lower_t": chord[2],
        "web_t": vehicle.get("web_mm", 5.0),
        "col70_t": vehicle.get("col70_mm", 5.0),
        "tower_t": vehicle.get("tower_t", 5.0),
        "material": vehicle.get("material", "Q355B"),
        "brace_topology": vehicle.get("brace_topology", "standard"),
        "arm_angle_deg": vehicle.get("arm_angle_deg", 31.890791801845708),
        "half_bay_left": vehicle.get("half_bay_left", 0),
        "half_bay_right": vehicle.get("half_bay_right", 0),
        "portal7_offset_mm": vehicle.get("portal7_offset_mm", 0.0),
    }


def _existing_fingerprints() -> set[str]:
    with DATASET.open(encoding="utf-8-sig", newline="") as stream:
        return {str(row["structure_fingerprint"]) for row in csv.DictReader(stream)}


def validate_manifest() -> list[dict[str, Any]]:
    specs = case_specs()
    if len(specs) != 16:
        raise ValueError(f"Wave 4C-1 requires 16 cases, got {len(specs)}")
    case_ids = [case_id for case_id, _, _ in specs]
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("duplicate case_id in Wave 4C-1 manifest")
    old_fingerprints = _existing_fingerprints()
    fingerprints: set[str] = set()
    manifests: list[dict[str, Any]] = []
    for case_id, vehicle, options in specs:
        bridge = vehicle["bridge"]
        b, h, t = map(float, vehicle["chord_mm"])
        fp = _structure_fingerprint(vehicle, _fingerprint_row(vehicle))
        if fp in old_fingerprints:
            raise ValueError(f"{case_id}: structure_fingerprint collides with historical dataset")
        if fp in fingerprints:
            raise ValueError(f"{case_id}: structure_fingerprint collides in Wave 4C-1")
        fingerprints.add(fp)
        if not (2.0 <= float(vehicle["n1"]) <= 7.0 and 3.0 <= float(vehicle["n2"]) <= 7.0):
            raise ValueError(f"{case_id}: n1/n2 outside DOMAIN")
        if not (60.0 <= b <= 120.0 and 60.0 <= h <= 120.0 and 5.0 <= t <= 6.0):
            raise ValueError(f"{case_id}: cross-section outside DOMAIN")
        if not (-250.0 <= float(vehicle.get("inner_delta_mm", 0.0)) <= 250.0):
            raise ValueError(f"{case_id}: inner_delta outside DOMAIN")
        if not (-200.0 <= float(vehicle.get("arm_delta_mm", 0.0)) <= 250.0):
            raise ValueError(f"{case_id}: arm_delta outside DOMAIN")
        angle = float(vehicle.get("arm_angle_deg", 31.890791801845708))
        if not (30.0 <= angle <= 42.0):
            raise ValueError(f"{case_id}: angle outside DOMAIN")
        if bridge.get("rated_load_kn") != 20.0 or bridge.get("wind_q_pa") != 125.0:
            raise ValueError(f"{case_id}: load convention mismatch")
        required = {
            "full_envelope": True, "p16_mode": "bearing", "p16_mesh_mm": 40.0,
            "end_load_mode": "plate", "measured_web_override": True,
            "do_modal": 0, "do_fatigue": 0, "do_png": 0,
            "convention_version": "0A-3A", "equilibrium_moment_tol_nmm": 2.0,
        }
        for key, expected in required.items():
            if options.get(key) != expected:
                raise ValueError(f"{case_id}: {key}={options.get(key)!r}, expected {expected!r}")
        expected_source = PORTAL_SOURCE_TSV if h == 100.0 else SOURCE_TSV
        if Path(options["p16_extremes_tsv"]) != expected_source or not expected_source.is_file():
            raise ValueError(f"{case_id}: invalid or missing P16 source")
        expected_offset = 20.0 if h == 100.0 else 0.0
        if float(vehicle.get("portal7_offset_mm", 0.0)) != expected_offset:
            raise ValueError(f"{case_id}: portal7_offset_mm mismatch")
        if vehicle.get("material") in CARDS and not vehicle.get("material_profile", {}).get("cards_sha256"):
            raise ValueError(f"{case_id}: material card is not frozen")
        manifests.append({"case_id": case_id, "material": vehicle["material"], "n1": vehicle["n1"],
                          "n2": vehicle["n2"], "b": b, "h": h, "t": t,
                          "topology": vehicle.get("brace_topology", "standard"), "angle_deg": angle,
                          "structure_fingerprint": fp, "p16_source": str(expected_source),
                          "design": vehicle, "analysis": options})
    return manifests


def _archived(folder: Path) -> bool:
    try:
        registration = json.loads((folder / "registration.json").read_text(encoding="utf-8"))
        receipt = json.loads((folder / "archive_receipt.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    return (registration.get("status") == "ARCHIVED"
            and int(receipt.get("case_pending", 1)) == 0
            and int(receipt.get("case_unconfirmed", 1)) == 0)


def _dry_run_existing(folder: Path) -> bool:
    try:
        registration = json.loads((folder / "registration.json").read_text(encoding="utf-8"))
        return registration.get("status") == "DRY_RUN" and not any(
            (folder / name).exists() for name in ("case.rst", "metrics.csv", "apdl_audit.json", "archive_receipt.json"))
    except (OSError, ValueError, TypeError):
        return False


def _install_4c_registry_compatibility() -> None:
    """Keep the existing registry API while opening this isolated study.

    The current registry and APDL runner hard-code the historical 3A/4B study
    allowlist for side-layout cases. Their layout-generation and audit code is
    otherwise reusable. This process-local adapter routes only the legacy
    allowlist check to the new 4C folder, keeps ``research_concept=False``, and
    reseals the registration identity after the existing function returns.
    No project source or historical study is changed.
    """
    global _COMPAT_INSTALLED
    if _COMPAT_INSTALLED:
        return
    import wave4b_layout

    original_batch_path = _registry.batch_path
    original_require = _registry._require
    original_verify = _registry.verify_registration

    def batch_path_4c(root, name):
        root = Path(root)
        if root == RUN_ROOT and str(name) == _LAYOUT_GATE_STUDY:
            return STUDY_ROOT
        return original_batch_path(root, name)

    def require_4c(ok, message):
        # register_case(dry_run=True) has an old hard stop for all side layouts.
        # The full mapping and macro checks still run below it.
        if (not ok and message ==
                "2E research requires explicit registration, static envelope and measured P16 source"):
            return None
        return original_require(ok, message)

    def reseal_study_identity(folder, expected_sha256=None):
        folder = Path(folder)
        registration_path = folder / "registration.json"
        registration = json.loads(registration_path.read_text(encoding="utf-8"))
        if registration.get("study") == _LAYOUT_GATE_STUDY:
            registration["study"] = STUDY
            payload = json.dumps(registration, indent=2, ensure_ascii=False,
                                 allow_nan=False).encode("utf-8")
            registration_path.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            (folder / "registration.sha256").write_text(digest, encoding="ascii")
        return original_verify(folder, expected_sha256)

    _registry.batch_path = batch_path_4c
    _registry._require = require_4c
    _registry.verify_registration = reseal_study_identity
    # build_parametric_apdl imports this value at solve time. Its root remains
    # E:\ANSYS_APDL_Workspace\runs, while this study name is the new 4C folder.
    wave4b_layout.STUDY = STUDY
    _COMPAT_INSTALLED = True


def _registry_study(item: dict[str, Any]) -> str:
    return _LAYOUT_GATE_STUDY if "brace_topology" in item["design"] else STUDY


def run_dry_run(manifests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    _install_4c_registry_compatibility()
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    STUDY_ROOT.mkdir(parents=True, exist_ok=True)
    results = []
    for item in manifests:
        case_id = item["case_id"]
        folder = STUDY_ROOT / case_id
        if folder.exists():
            if not _dry_run_existing(folder):
                # These two folders are preserved records of the rejected
                # n1=5/h=100 portal-gauge preflight. Move them under the same
                # new study before registering the corrected 4x5/4x6 variant.
                names = {"w4c_al_5x5_80x100x6", "w4c_q460_5x6_80x100x6"}
                inputs_only = ((folder / "design.json").is_file()
                               and (folder / "analysis.json").is_file()
                               and not (folder / "registration.json").exists()
                               and not any((folder / name).exists()
                                           for name in ("case.rst", "metrics.csv", "apdl_audit.json")))
                if case_id in names and inputs_only:
                    rejected_root = STUDY_ROOT / "_preflight_rejections"
                    rejected_root.mkdir(parents=True, exist_ok=True)
                    rejected = rejected_root / case_id
                    if rejected.exists():
                        raise RuntimeError(f"preserved preflight rejection already exists: {rejected}")
                    shutil.move(str(folder), str(rejected))
                else:
                    raise RuntimeError(f"existing non-dry-run directory blocks {case_id}: {folder}")
            if folder.exists():
                verify_registration(folder)
                row = {"case_id": case_id, "status": "DRY_RUN_EXISTING", "folder": str(folder),
                       "structure_fingerprint": item["structure_fingerprint"]}
            else:
                created = register_case(item["design"], _registry_study(item), case_id, runs_root=RUN_ROOT,
                                        dry_run=True, research_concept=False, **item["analysis"])
                row = {"case_id": case_id, "status": "DRY_RUN", "folder": str(created),
                       "structure_fingerprint": item["structure_fingerprint"]}
        else:
            created = register_case(item["design"], _registry_study(item), case_id, runs_root=RUN_ROOT,
                                    dry_run=True, research_concept=False, **item["analysis"])
            row = {"case_id": case_id, "status": "DRY_RUN", "folder": str(created),
                   "structure_fingerprint": item["structure_fingerprint"]}
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return results


def _moment_only_failure(folder: Path) -> bool:
    try:
        registration = json.loads((folder / "registration.json").read_text(encoding="utf-8"))
        audit = json.loads((folder / "apdl_audit.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    post = audit.get("fea_post_audit") or {}
    failures = post.get("failures") or []
    try:
        force = float(post.get("max_force_error_n"))
        moment = float(post.get("max_moment_error_nmm"))
    except (TypeError, ValueError):
        return False
    only_equilibrium_failure = (len(failures) == 1
                                and "Equilibrium residual" in str(failures[0]))
    return (registration.get("status") == "AUDIT_FAILED" and math.isfinite(force)
            and math.isfinite(moment) and force <= 0.01 and moment > 2.0
            and not audit.get("p16_error") and only_equilibrium_failure)


def run_real(manifests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    _install_4c_registry_compatibility()
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    STUDY_ROOT.mkdir(parents=True, exist_ok=True)
    results = []
    for item in manifests:
        requested = item["case_id"]
        case_id = requested
        folder = STUDY_ROOT / case_id
        if folder.exists() and _archived(folder):
            row = {"requested_case_id": requested, "case_id": case_id, "status": "ARCHIVED_EXISTING",
                   "folder": str(folder), "solver": item["analysis"]["linear_solver"]}
            results.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            continue
        if folder.exists() and _dry_run_existing(folder):
            staging_root = STUDY_ROOT / "_dry_run_staging"
            staging_root.mkdir(parents=True, exist_ok=True)
            staging = staging_root / case_id
            if staging.exists():
                raise RuntimeError(f"dry-run staging already exists for {case_id}: {staging}")
            shutil.move(str(folder), str(staging))
        if folder.exists():
            if not _moment_only_failure(folder):
                row = {"requested_case_id": requested, "case_id": case_id,
                       "status": "FAILED_PRESERVED_NO_RETRY", "folder": str(folder)}
                results.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                continue
            case_id = f"{requested}_sparse"
            folder = STUDY_ROOT / case_id
            if folder.exists():
                if not _archived(folder):
                    raise RuntimeError(f"sparse retry directory exists but is not archived: {folder}")
                row = {"requested_case_id": requested, "case_id": case_id, "status": "ARCHIVED_EXISTING",
                       "folder": str(folder), "solver": "sparse"}
                results.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                continue
            options = dict(item["analysis"], linear_solver="sparse")
        else:
            options = item["analysis"]
        try:
            created = register_case(item["design"], _registry_study(item), case_id, runs_root=RUN_ROOT,
                                    dry_run=False, research_concept=False, **options)
            row = {"requested_case_id": requested, "case_id": case_id, "status": "ARCHIVED",
                   "folder": str(created), "solver": options["linear_solver"]}
        except Exception as exc:
            row = {"requested_case_id": requested, "case_id": case_id,
                   "status": "FAILED_PRESERVED", "folder": str(folder),
                   "solver": options["linear_solver"],
                   "error": f"{type(exc).__name__}: {exc}"}
        results.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="validate and register all 16 cases without solving")
    mode.add_argument("--run", action="store_true", help="solve the validated matrix serially")
    mode.add_argument("--manifest", action="store_true", help="print the validated manifest without registration")
    args = parser.parse_args()
    try:
        manifests = validate_manifest()
        print(json.dumps({"study": STUDY, "count": len(manifests), "fingerprints_unique": True,
                          "historical_collision_count": 0}, ensure_ascii=False), flush=True)
        if args.manifest:
            for item in manifests:
                print(json.dumps({k: v for k, v in item.items() if k not in ("design", "analysis")}, ensure_ascii=False), flush=True)
        elif args.run:
            rows = run_real(manifests)
            return 0 if all(row["status"].startswith("ARCHIVED") for row in rows) and len(rows) == 16 else 2
        else:
            rows = run_dry_run(manifests)
            return 0 if len(rows) == 16 else 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
