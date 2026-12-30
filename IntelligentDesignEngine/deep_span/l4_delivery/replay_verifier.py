"""Defense-demo lossless archive replay packager and tamper-evident verifier.

Seals verified L4 delivery/evidence bundles under ``schema="L4-REPLAY-1"`` with
explicit ``mode="ARCHIVED_VERIFIED_REPLAY"`` (NEVER pretending to be live compute)
and permanent ``engineering_release=False``. Any missing file, file byte tamper,
JSON provenance drift, metric tamper, or ``engineering_release`` flip is rejected.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
from pathlib import Path
from typing import Any

from .bom_and_drawing import (
    generate_2d_general_arrangement,
    generate_bom_and_cost,
    safe_file_stem,
)
from .calc_book import generate_calculation_book
from .schema import (
    DeliveryInputBundle,
    DeliveryPackageReceipt,
    REPLAY_DISCLOSURE_NOTICE,
    REPLAY_MODE,
    REPLAY_SCHEMA,
    ReplayArchiveManifest,
    ReplayFileEntry,
    ReplayVerificationResult,
    compute_provenance_chain_sha256,
    enforce_non_release,
    extract_dfm_weld_angle_deg,
    extract_submodel_metrics,
    require,
    seal_payload,
    sha256_file,
    to_plain,
    validate_sha256,
)


DEFAULT_REPLAY_TIMESTAMP_UTC: str = "2026-01-01T00:00:00Z"


def _infer_role(path: Path) -> str:
    name = path.name.lower()
    if name.endswith("_bom.csv"):
        return "bom_csv"
    if name.endswith("_bom.json"):
        return "bom_json"
    if name.endswith(".svg"):
        return "drawing_svg"
    if name.endswith(".dxf"):
        return "drawing_dxf"
    if name.endswith("_calc_book.md"):
        return "calc_book_md"
    if name.endswith(".docx"):
        return "calc_book_docx"
    if "bundle" in name and name.endswith(".json"):
        return "bundle_json"
    if name.endswith(".json"):
        return "evidence_json"
    return f"artifact_{path.suffix.lstrip('.') or 'bin'}"


def _build_metrics_snapshot(bundle: DeliveryInputBundle) -> dict[str, Any]:
    """Extract canonical headline metrics bound into the replay manifest seal."""
    phy = bundle.physics_216_summary
    uq = bundle.uq_100_summary
    dfm = bundle.dfm_audit
    snapshot: dict[str, Any] = {
        "span_mm": float(bundle.span_mm),
        "rail_gauge_mm": float(bundle.rail_gauge_mm),
        "clear_headroom_mm": float(bundle.clear_headroom_mm),
        "framing_mode": bundle.framing_mode,
        "web_topology": bundle.web_topology,
        "portal_stays": bundle.portal_stays,
        "segment_lengths_mm": [float(s) for s in bundle.segment_lengths_mm],
        "physics_total_cases": int(phy.get("total_cases", 216)),
        "physics_passed_cases": int(phy.get("passed_cases", 0)),
        "max_stress_mpa": float(phy.get("max_stress_mpa", 0.0)),
        "min_buckling_lambda_cr": float(phy.get("min_buckling_lambda_cr", 0.0)),
        "broadband_z_acc_2pct": float(phy.get("broadband_z_acc_2pct", 0.0)),
        "broadband_y_acc_2pct": float(phy.get("broadband_y_acc_2pct", 0.0)),
        "broadband_z_acc_1pct": (
            float(phy["broadband_z_acc_1pct"]) if phy.get("broadband_z_acc_1pct") is not None else None
        ),
        "broadband_y_acc_1pct": (
            float(phy["broadband_y_acc_1pct"]) if phy.get("broadband_y_acc_1pct") is not None else None
        ),
        "zero_clash_verified": bool(phy.get("zero_clash_verified", False)),
        "uq_sample_count": int(uq.get("sample_count", 100)),
        "uq_survival_count": int(uq.get("survival_count", 0)),
        "uq_survival_rate": float(uq.get("survival_rate", 0.0)),
        "dfm_passed": bool(dfm.get("passed", False)),
        "dfm_min_weld_angle_deg": extract_dfm_weld_angle_deg(dfm),
        "engineering_release": False,
    }
    if bundle.local_submodel_summary is not None:
        sub_metrics = extract_submodel_metrics(bundle.local_submodel_summary) or {}
        hs_val = sub_metrics.get("hotspot_stress_mpa")
        nf_val = sub_metrics.get("goodman_safety_factor")
        snapshot["submodel_hotspot_stress_mpa"] = float(hs_val) if hs_val is not None else None
        snapshot["submodel_goodman_safety_factor"] = float(nf_val) if nf_val is not None else None
    return snapshot


def seal_replay_archive(
    bundle: DeliveryInputBundle,
    artifact_paths: Mapping[str, str | Path] | Sequence[str | Path],
    out_dir: str | Path,
    *,
    manifest_filename: str = "replay_manifest.json",
    created_utc: str = DEFAULT_REPLAY_TIMESTAMP_UTC,
) -> tuple[ReplayArchiveManifest, Path]:
    """Seal an existing directory of solved/verified artifacts into an ``L4-REPLAY-1`` manifest."""
    enforce_non_release(bundle.engineering_release, "seal_replay_archive")
    archive_root = Path(out_dir).resolve()
    archive_root.mkdir(parents=True, exist_ok=True)

    pairs: list[tuple[str, Path]] = []
    if isinstance(artifact_paths, Mapping):
        for role, raw_p in artifact_paths.items():
            pairs.append((str(role), Path(raw_p)))
    else:
        for raw_p in artifact_paths:
            p = Path(raw_p)
            pairs.append((_infer_role(p), p))

    require(len(pairs) >= 1, "seal_replay_archive requires at least one artifact file")

    entries: list[ReplayFileEntry] = []
    seen_rel: set[str] = set()
    for role, path_obj in pairs:
        resolved = path_obj.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Artifact file missing when sealing replay archive: {resolved}")
        try:
            rel = resolved.relative_to(archive_root).as_posix()
        except ValueError as exc:
            raise ValueError(
                f"Replay archive artifact {resolved} must reside inside archive root {archive_root}"
            ) from exc
        require(rel not in seen_rel, f"Duplicate archive file entry: {rel}")
        seen_rel.add(rel)

        # Guard: if any sealed JSON file declares engineering_release=True, refuse to seal!
        if resolved.suffix.lower() == ".json":
            parsed = json.loads(resolved.read_text(encoding="utf-8"))
            if isinstance(parsed, Mapping) and "engineering_release" in parsed:
                enforce_non_release(parsed["engineering_release"], f"artifact:{rel}")

        entries.append(
            ReplayFileEntry(
                relative_path=rel,
                role=role,
                size_bytes=resolved.stat().st_size,
                sha256=sha256_file(resolved),
                engineering_release=False,
            )
        )

    manifest = ReplayArchiveManifest(
        design_id=bundle.design_id,
        structural_graph_sha256=bundle.structural_graph_sha256,
        geometry_sha256=bundle.geometry_sha256,
        physics_sha256=bundle.physics_sha256,
        evidence_sha256=bundle.evidence_sha256,
        provenance_sha256=bundle.provenance_sha256,
        files=tuple(entries),
        key_metrics_snapshot=_build_metrics_snapshot(bundle),
        created_utc=created_utc,
        schema=REPLAY_SCHEMA,
        mode=REPLAY_MODE,
        live_compute_claimed=False,
        replay_disclosure=REPLAY_DISCLOSURE_NOTICE,
        vendor_neutral=True,
        engineering_release=False,
    )

    manifest_path = archive_root / manifest_filename
    manifest_path.write_text(
        json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest, manifest_path


def _check_bundle_snapshot_consistency(
    bundle_json: Mapping[str, Any],
    snapshot: Mapping[str, Any],
) -> list[str]:
    """Detect mismatches between the manifest headline metrics and archived bundle JSON."""
    mismatches: list[str] = []
    phy = bundle_json.get("physics_216_summary")
    uq = bundle_json.get("uq_100_summary")
    dfm = bundle_json.get("dfm_audit")
    if isinstance(phy, Mapping):
        for snap_key, phy_key in (
            ("max_stress_mpa", "max_stress_mpa"),
            ("min_buckling_lambda_cr", "min_buckling_lambda_cr"),
            ("broadband_z_acc_2pct", "broadband_z_acc_2pct"),
            ("broadband_y_acc_2pct", "broadband_y_acc_2pct"),
            ("physics_passed_cases", "passed_cases"),
        ):
            if snap_key in snapshot and phy_key in phy:
                if float(snapshot[snap_key]) != float(phy[phy_key]):
                    mismatches.append(f"key_metrics_snapshot.{snap_key}")
    if isinstance(uq, Mapping):
        for snap_key, uq_key in (
            ("uq_survival_count", "survival_count"),
            ("uq_survival_rate", "survival_rate"),
        ):
            if snap_key in snapshot and uq_key in uq:
                if float(snapshot[snap_key]) != float(uq[uq_key]):
                    mismatches.append(f"key_metrics_snapshot.{snap_key}")
    if isinstance(dfm, Mapping):
        if "dfm_passed" in snapshot and "passed" in dfm:
            if bool(snapshot["dfm_passed"]) != bool(dfm["passed"]):
                mismatches.append("key_metrics_snapshot.dfm_passed")
        if "dfm_min_weld_angle_deg" in snapshot:
            actual_angle = extract_dfm_weld_angle_deg(dfm)
            snap_angle = snapshot.get("dfm_min_weld_angle_deg")
            if (actual_angle is None) != (snap_angle is None) or (
                actual_angle is not None and float(snap_angle) != float(actual_angle)
            ):
                mismatches.append("key_metrics_snapshot.dfm_min_weld_angle_deg")
    sub = bundle_json.get("local_submodel_summary")
    if isinstance(sub, Mapping):
        sub_metrics = extract_submodel_metrics(sub) or {}
        for snap_key, sub_key in (
            ("submodel_hotspot_stress_mpa", "hotspot_stress_mpa"),
            ("submodel_goodman_safety_factor", "goodman_safety_factor"),
        ):
            if snap_key in snapshot:
                actual_val = sub_metrics.get(sub_key)
                snap_val = snapshot.get(snap_key)
                if (actual_val is None) != (snap_val is None) or (
                    actual_val is not None and float(snap_val) != float(actual_val)
                ):
                    mismatches.append(f"key_metrics_snapshot.{snap_key}")
    return mismatches


def verify_replay_archive(
    manifest_path: str | Path,
    *,
    expected_provenance: Mapping[str, str] | None = None,
) -> ReplayVerificationResult:
    """Strictly verify a sealed ``L4-REPLAY-1`` manifest and every archived file on disk."""
    mpath = Path(manifest_path)
    errors: list[str] = []
    missing_files: list[str] = []
    hash_mismatches: list[str] = []
    tampered_fields: list[str] = []

    if not mpath.is_file():
        return ReplayVerificationResult(
            verified=False,
            manifest_path=str(mpath),
            design_id="",
            provenance_chain_valid=False,
            manifest_seal_valid=False,
            non_release_valid=False,
            mode_disclosure_valid=False,
            files_checked=0,
            files_valid=0,
            missing_files=(mpath.name,),
            errors=(f"Replay manifest not found: {mpath}",),
            engineering_release=False,
        )

    try:
        raw = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return ReplayVerificationResult(
            verified=False,
            manifest_path=str(mpath),
            design_id="",
            provenance_chain_valid=False,
            manifest_seal_valid=False,
            non_release_valid=False,
            mode_disclosure_valid=False,
            files_checked=0,
            files_valid=0,
            tampered_fields=("manifest_json",),
            errors=(f"Failed to parse replay manifest JSON: {exc}",),
            engineering_release=False,
        )

    if not isinstance(raw, Mapping):
        return ReplayVerificationResult(
            verified=False,
            manifest_path=str(mpath),
            design_id="",
            provenance_chain_valid=False,
            manifest_seal_valid=False,
            non_release_valid=False,
            mode_disclosure_valid=False,
            files_checked=0,
            files_valid=0,
            tampered_fields=("manifest_root",),
            errors=("Replay manifest root must be a JSON object",),
            engineering_release=False,
        )

    design_id = str(raw.get("design_id", ""))

    # 1) Schema & mode disclosure checks (must NEVER claim live compute)
    mode_valid = True
    if raw.get("schema") != REPLAY_SCHEMA:
        mode_valid = False
        tampered_fields.append("schema")
        errors.append(f"Invalid replay schema: expected {REPLAY_SCHEMA!r}, got {raw.get('schema')!r}")
    if raw.get("mode") != REPLAY_MODE:
        mode_valid = False
        tampered_fields.append("mode")
        errors.append(f"Invalid replay mode: expected {REPLAY_MODE!r}, got {raw.get('mode')!r}")
    if raw.get("live_compute_claimed") is not False:
        mode_valid = False
        tampered_fields.append("live_compute_claimed")
        errors.append("live_compute_claimed must be False")

    # 2) Permanent engineering_release == False check
    non_release_valid = True
    if raw.get("engineering_release") is not False:
        non_release_valid = False
        tampered_fields.append("engineering_release")
        errors.append(f"engineering_release must be False in manifest, got {raw.get('engineering_release')!r}")
    snap = raw.get("key_metrics_snapshot")
    if isinstance(snap, Mapping) and snap.get("engineering_release") is not False:
        non_release_valid = False
        tampered_fields.append("key_metrics_snapshot.engineering_release")
        errors.append("key_metrics_snapshot.engineering_release must be False")

    # 3) Provenance chain check (design_id + 4 identity hashes -> provenance_sha256)
    provenance_valid = True
    prov_keys = (
        "structural_graph_sha256",
        "geometry_sha256",
        "physics_sha256",
        "evidence_sha256",
        "provenance_sha256",
    )
    try:
        if not design_id.strip():
            raise ValueError("design_id is empty")
        validated_hashes = {k: validate_sha256(raw.get(k), k) for k in prov_keys}
        recomputed_prov = compute_provenance_chain_sha256(
            design_id,
            validated_hashes["structural_graph_sha256"],
            validated_hashes["geometry_sha256"],
            validated_hashes["physics_sha256"],
            validated_hashes["evidence_sha256"],
        )
        if validated_hashes["provenance_sha256"] != recomputed_prov:
            provenance_valid = False
            tampered_fields.append("provenance_sha256")
            errors.append("provenance_sha256 does not match design_id + 4 identity hashes")
    except ValueError as exc:
        provenance_valid = False
        tampered_fields.append("provenance_chain")
        errors.append(f"Invalid provenance chain: {exc}")

    if expected_provenance is not None:
        for key, expected_val in expected_provenance.items():
            if str(raw.get(key, "")) != str(expected_val):
                provenance_valid = False
                tampered_fields.append(f"expected.{key}")
                errors.append(f"Provenance anchor mismatch for {key}: expected {expected_val!r}, got {raw.get(key)!r}")

    # 4) Canonical manifest SHA-256 seal check (catches ANY tampered field or metric)
    manifest_seal_valid = False
    declared_seal = raw.get("manifest_sha256")
    try:
        validate_sha256(declared_seal, "manifest_sha256")
        recomputed_seal = seal_payload(raw, exclude_keys=("manifest_sha256",))
        if declared_seal == recomputed_seal:
            manifest_seal_valid = True
        else:
            tampered_fields.append("manifest_sha256")
            errors.append("Manifest canonical SHA-256 seal mismatch (manifest content tampered)")
    except (TypeError, ValueError) as exc:
        tampered_fields.append("manifest_sha256")
        errors.append(f"Invalid manifest_sha256 seal: {exc}")

    # 5) Verify every archived file on disk + JSON provenance & release consistency
    archive_root = mpath.resolve().parent
    raw_files = raw.get("files")
    files_checked = 0
    files_valid = 0

    if not isinstance(raw_files, list) or len(raw_files) == 0:
        tampered_fields.append("files")
        errors.append("Replay manifest contains no archived file entries")
    else:
        for idx, entry in enumerate(raw_files):
            files_checked += 1
            if not isinstance(entry, Mapping):
                tampered_fields.append(f"files[{idx}]")
                errors.append(f"Malformed file entry at index {idx}")
                continue
            rel = str(entry.get("relative_path", ""))
            expected_sha = str(entry.get("sha256", ""))
            expected_size = entry.get("size_bytes")
            if entry.get("engineering_release") is not False:
                non_release_valid = False
                tampered_fields.append(f"files[{idx}].engineering_release")
                errors.append(f"File entry {rel!r} has engineering_release != False")

            rel_path_obj = Path(rel)
            if not rel or rel_path_obj.is_absolute() or ".." in rel_path_obj.parts:
                tampered_fields.append(f"files[{idx}].relative_path")
                errors.append(f"Unsafe path in manifest: {rel!r}")
                continue

            target = (archive_root / rel_path_obj).resolve()
            try:
                target.relative_to(archive_root)
            except ValueError:
                tampered_fields.append(f"files[{idx}].relative_path")
                errors.append(f"Path escapes archive root: {rel!r}")
                continue

            if not target.is_file():
                missing_files.append(rel)
                errors.append(f"Archived file missing: {rel}")
                continue

            actual_size = target.stat().st_size
            actual_sha = sha256_file(target)
            file_ok = True
            if expected_size != actual_size:
                hash_mismatches.append(f"{rel} (size {actual_size} != {expected_size})")
                errors.append(f"File size mismatch for {rel}: actual={actual_size}, manifest={expected_size}")
                file_ok = False
            if actual_sha != expected_sha:
                hash_mismatches.append(rel)
                errors.append(f"File SHA-256 mismatch for {rel}")
                file_ok = False

            # Deep check on JSON artifacts: non-release + provenance + metrics consistency
            if target.suffix.lower() == ".json":
                try:
                    parsed_art = json.loads(target.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    tampered_fields.append(f"{rel}:json")
                    errors.append(f"Corrupted JSON artifact {rel}: {exc}")
                    file_ok = False
                    parsed_art = None
                if isinstance(parsed_art, Mapping):
                    if "engineering_release" in parsed_art and parsed_art["engineering_release"] is not False:
                        non_release_valid = False
                        tampered_fields.append(f"{rel}:engineering_release")
                        errors.append(f"JSON artifact {rel} has engineering_release != False")
                        file_ok = False
                    for pk in ("design_id", "structural_graph_sha256", "geometry_sha256", "physics_sha256", "evidence_sha256"):
                        if pk in parsed_art and str(parsed_art[pk]) != str(raw.get(pk, "")):
                            provenance_valid = False
                            tampered_fields.append(f"{rel}:{pk}")
                            errors.append(f"JSON artifact {rel} provenance mismatch on {pk}")
                            file_ok = False
                    if isinstance(snap, Mapping) and "physics_216_summary" in parsed_art:
                        snap_diffs = _check_bundle_snapshot_consistency(parsed_art, snap)
                        for diff_field in snap_diffs:
                            tampered_fields.append(diff_field)
                            errors.append(f"Metric mismatch between manifest and {rel}: {diff_field}")
                            file_ok = False

            if file_ok:
                files_valid += 1

    verified = bool(
        provenance_valid
        and manifest_seal_valid
        and non_release_valid
        and mode_valid
        and files_checked > 0
        and files_valid == files_checked
        and not missing_files
        and not hash_mismatches
        and not tampered_fields
        and not errors
    )

    return ReplayVerificationResult(
        verified=verified,
        manifest_path=str(mpath),
        design_id=design_id,
        provenance_chain_valid=provenance_valid,
        manifest_seal_valid=manifest_seal_valid,
        non_release_valid=non_release_valid,
        mode_disclosure_valid=mode_valid,
        files_checked=files_checked,
        files_valid=files_valid,
        missing_files=tuple(missing_files),
        hash_mismatches=tuple(hash_mismatches),
        tampered_fields=tuple(tampered_fields),
        errors=tuple(errors),
        schema=REPLAY_SCHEMA,
        mode=REPLAY_MODE,
        engineering_release=False,
    )


def build_full_delivery_package(
    bundle: DeliveryInputBundle,
    out_dir: str | Path,
    *,
    extra_evidence_files: Mapping[str, str | Path] | None = None,
    created_utc: str = DEFAULT_REPLAY_TIMESTAMP_UTC,
) -> DeliveryPackageReceipt:
    """Orchestrate full L4 delivery generation (BOM, 2D SVG+DXF, Calc Book MD+DOCX, Replay Seal & Verify)."""
    enforce_non_release(bundle.engineering_release, "build_full_delivery_package")
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    stem = safe_file_stem(bundle.design_id)

    # 1) Persist canonical input bundle snapshot
    bundle_path = out_path / f"{stem}_bundle.json"
    bundle_path.write_text(
        json.dumps(bundle.to_dict(), indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # 2) Generate BOM CSV+JSON, 2D SVG+DXF, and Calculation Book MD+DOCX
    bom_summary = generate_bom_and_cost(bundle, out_path)
    drawing_2d = generate_2d_general_arrangement(bundle, out_path)
    calc_book = generate_calculation_book(bundle, bom_summary, out_path)

    # 3) Seal and immediately verify replay archive
    archive_files: dict[str, Path] = {
        "bundle_json": bundle_path,
        "bom_csv": Path(bom_summary.csv_path),
        "bom_json": Path(bom_summary.json_path),
        "drawing_svg": Path(drawing_2d.svg_path),
        "drawing_dxf": Path(drawing_2d.dxf_path),
        "calc_book_md": Path(calc_book.markdown_path),
        "calc_book_docx": Path(calc_book.docx_path),
    }
    if extra_evidence_files:
        for role, p in extra_evidence_files.items():
            archive_files[str(role)] = Path(p)

    replay_manifest, manifest_path = seal_replay_archive(
        bundle,
        archive_files,
        out_path,
        manifest_filename=f"{stem}_replay_manifest.json",
        created_utc=created_utc,
    )
    replay_verification = verify_replay_archive(
        manifest_path,
        expected_provenance={
            "design_id": bundle.design_id,
            "structural_graph_sha256": bundle.structural_graph_sha256,
            "geometry_sha256": bundle.geometry_sha256,
            "physics_sha256": bundle.physics_sha256,
            "evidence_sha256": bundle.evidence_sha256,
            "provenance_sha256": bundle.provenance_sha256,
        },
    )
    require(replay_verification.verified, f"Self-verification failed: {replay_verification.errors}")

    receipt = DeliveryPackageReceipt(
        design_id=bundle.design_id,
        structural_graph_sha256=bundle.structural_graph_sha256,
        geometry_sha256=bundle.geometry_sha256,
        physics_sha256=bundle.physics_sha256,
        evidence_sha256=bundle.evidence_sha256,
        provenance_sha256=bundle.provenance_sha256,
        bom_summary=bom_summary,
        drawing_2d=drawing_2d,
        calc_book=calc_book,
        output_dir=str(out_path),
        replay_manifest=replay_manifest,
        replay_verification=replay_verification,
        vendor_neutral=True,
        engineering_release=False,
    )
    # The caller needs local paths. A transferable artifact must not disclose a
    # workstation, account, project or vendor name from its parent folders.
    from dataclasses import replace
    portable = replace(
        receipt, output_dir=".", receipt_sha256="",
        bom_summary=replace(bom_summary, csv_path=Path(bom_summary.csv_path).name,
                            json_path=Path(bom_summary.json_path).name, summary_sha256=""),
        drawing_2d=replace(drawing_2d, svg_path=Path(drawing_2d.svg_path).name,
                           dxf_path=Path(drawing_2d.dxf_path).name, artifact_sha256=""),
        calc_book=replace(calc_book, markdown_path=Path(calc_book.markdown_path).name,
                          docx_path=Path(calc_book.docx_path).name, artifact_sha256=""),
        replay_verification=replace(replay_verification, manifest_path=Path(manifest_path).name, result_sha256=""))
    receipt_path = out_path / f"{stem}_delivery_receipt.json"
    receipt_path.write_text(
        json.dumps(portable.to_dict(), indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return receipt
