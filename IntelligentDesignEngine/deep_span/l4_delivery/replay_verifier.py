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
from .factory_checks import run_factory_checks, validate_factory_checks
from .manufacturing import (MANIFEST, check_pack_source, collect_pack, inventory, missing_pack, pack_summary,
                            read_json)
from .norm_bridge import contract_for_bundle, validate_contract
from .schema import (
    DeliveryInputBundle,
    DeliveryPackageReceipt,
    REPLAY_DISCLOSURE_NOTICE,
    REPLAY_MODE,
    REPLAY_SCHEMA,
    ReplayArchiveManifest,
    ReplayFileEntry,
    ReplayVerificationResult,
    canonical_bytes,
    compute_provenance_chain_sha256,
    enforce_non_release,
    enforce_research_tree,
    extract_dfm_weld_angle_deg,
    extract_submodel_metrics,
    require,
    safe_relative_path,
    seal_payload,
    sha256_file,
    validate_sha256,
    verify_payload_seal,
)


DEFAULT_REPLAY_TIMESTAMP_UTC: str = "2026-01-01T00:00:00Z"
REVIEW_FILES = {"norm_contract": "norm_contract.json", "factory_checks": "factory_checks.json"}


def write_review_files(root, contract, checks):
    """One canonical, relocatable byte image per receipt. The file hash also covers the LF."""
    validate_contract(contract)
    validate_factory_checks(checks, contract)
    files = {}
    for key, data in (("norm_contract", contract), ("factory_checks", checks)):
        path = Path(root) / REVIEW_FILES[key]
        with path.open("xb") as stream:
            stream.write(canonical_bytes(data) + b"\n")
        files[key + "_json"] = path
    return files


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
    norm_contract: Mapping | None = None,
    factory_checks: Mapping | None = None,
    manufacturing_pack: Mapping | None = None,
) -> tuple[ReplayArchiveManifest, Path]:
    """Seal an existing directory of solved/verified artifacts into an ``L4-REPLAY-1`` manifest."""
    enforce_non_release(bundle.engineering_release, "seal_replay_archive")
    archive_root = Path(out_dir).resolve()
    archive_root.mkdir(parents=True, exist_ok=True)
    require(Path(safe_relative_path(manifest_filename)).name == manifest_filename, "unsafe manifest filename")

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
        require(resolved == path_obj.absolute(), "linked replay artifact")
        if not resolved.is_file():
            raise FileNotFoundError(f"Artifact file missing when sealing replay archive: {resolved}")
        try:
            rel = resolved.relative_to(archive_root).as_posix()
        except ValueError as exc:
            raise ValueError(
                f"Replay archive artifact {resolved} must reside inside archive root {archive_root}"
            ) from exc
        require(rel != manifest_filename and rel not in seen_rel, f"Duplicate archive file entry: {rel}")
        seen_rel.add(rel)

        # Guard: if any sealed JSON file declares engineering_release=True, refuse to seal!
        if resolved.suffix.lower() == ".json":
            parsed = read_json(resolved)
            enforce_research_tree(parsed, f"artifact:{rel}")

        entries.append(
            ReplayFileEntry(
                relative_path=rel,
                role=role,
                size_bytes=resolved.stat().st_size,
                sha256=sha256_file(resolved),
                engineering_release=False,
            )
        )

    if (norm_contract is not None or factory_checks is not None or manufacturing_pack is not None or
            set(REVIEW_FILES.values()).intersection(seen_rel) or any(k.startswith("manufacturing/") for k in seen_rel)):
        require(set(REVIEW_FILES.values()) <= seen_rel, "missing V4 receipt files")
        if norm_contract is None:
            norm_contract = read_json(archive_root / REVIEW_FILES["norm_contract"])
        if factory_checks is None:
            factory_checks = read_json(archive_root / REVIEW_FILES["factory_checks"])
        contract_for_bundle(bundle, norm_contract)
        validate_factory_checks(factory_checks, norm_contract)
        if manufacturing_pack is None:
            if "manufacturing/" + MANIFEST in seen_rel:
                folder = archive_root / "manufacturing"
                meta, _ = inventory(folder)
                manufacturing_pack = pack_summary(meta, folder / MANIFEST)
            else:
                manufacturing_pack = missing_pack()
        check_pack_source(manufacturing_pack, bundle)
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
        norm_contract=norm_contract,
        factory_checks=factory_checks,
        manufacturing_pack=manufacturing_pack,
        schema=REPLAY_SCHEMA,
        mode=REPLAY_MODE,
        live_compute_claimed=False,
        replay_disclosure=REPLAY_DISCLOSURE_NOTICE,
        vendor_neutral=True,
        engineering_release=False,
    )

    manifest_path = archive_root / manifest_filename
    require(manifest_path.resolve() == manifest_path, "linked replay manifest")
    if norm_contract is not None:
        _verify_v4(manifest.to_dict(), archive_root, check_receipt=False)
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


def _verify_v4(raw, root, *, check_receipt):
    """Bind redundant receipts and the full manufacturing inventory to the outer seal."""
    indexed = {entry["relative_path"]: entry["sha256"] for entry in raw["files"]}
    if not (any(k in raw for k in (*REVIEW_FILES, "manufacturing_pack"))
            or set(REVIEW_FILES.values()) & indexed.keys()
            or (root / "manufacturing").exists()
            or any((root / f).is_file() for f in REVIEW_FILES.values())):
        if "design.json" in indexed and (root / "receipt.json").is_file():
            receipt = read_json(root / "receipt.json")
            require(not any(k in receipt for k in REVIEW_FILES), "V4 receipts omitted from replay_manifest.json")
        return
    contract = validate_contract(raw.get("norm_contract"))
    validate_factory_checks(raw["factory_checks"], contract)
    for key, rel in REVIEW_FILES.items():
        require(rel in indexed, "unsealed receipt: " + rel)
        require((root / rel).read_bytes() == canonical_bytes(raw[key]) + b"\n",
                "receipt bytes differ from replay manifest: " + rel)
    # Recompute only the pure-stdlib checks from the sealed response values.
    # Never re-import a provider or start a solver while replaying an archive.
    bundles = [e["relative_path"] for e in raw["files"] if e["role"] == "bundle_json"]
    if "design.json" in indexed or "bundle.json" in indexed:
        require(bundles == ["bundle.json"], "missing V4 bundle.json")
    bundle = None
    if bundles:
        require(len(bundles) == 1, "duplicate bundle_json")
        bundle = DeliveryInputBundle.from_dict(read_json(root / bundles[0]))
        expected = run_factory_checks(bundle, contract)
        if "multi_fidelity_escalation_summary" not in raw["factory_checks"]:
            # Historical V4 archives predate the second-stage receipt. Match their
            # exact original schema and digest only when no submodel was used.
            summary = expected.pop("multi_fidelity_escalation_summary")
            require(not (summary["resolved_count"] or summary["still_failed_count"]),
                    "factory_checks.json omits submodel evidence")
            group = expected["bolt_group_gb50017"]
            for row in (group, *group.get("locations", ())):
                for key in ("multi_fidelity_escalation", "simplified_prying_factor", "simplified_passed",
                            "simplified_governing_util", "governing_util"):
                    row.pop(key, None)
            expected["factory_checks_sha256"] = seal_payload(expected, exclude_keys=("factory_checks_sha256",))
        require(expected == raw["factory_checks"],
                "factory_checks.json does not match " + bundles[0])
    pack = raw["manufacturing_pack"]
    enforce_non_release(pack.get("engineering_release"), "manufacturing_pack")
    sealed = {k.removeprefix("manufacturing/"): v for k, v in indexed.items() if k.startswith("manufacturing/")}
    if pack["status"] == "INCLUDED":
        folder = root / "manufacturing"
        meta, hashes = inventory(folder)
        expected = pack_summary(meta, folder / MANIFEST)
        require(pack == expected, "manufacturing_pack differs from " + MANIFEST)
        if bundle is not None:
            check_pack_source(pack, bundle)
        if "design.json" in indexed and "manifest_sha256" in meta:
            cad = read_json(root / "design.json")["selected"]["cad_summary"]
            require(meta["manifest_sha256"] == cad["manifest_sha256"],
                    MANIFEST + " does not match the sealed design CAD manifest")
        require(meta.get("file_sha256") == hashes, "incomplete manufacturing file_sha256")
        for key, digest in {**hashes, MANIFEST: expected["manifest_file_sha256"]}.items():
            require(sealed.get(key) == digest, "missing or altered sealed file: manufacturing/" + key)
        require(set(sealed) == set(hashes) | {MANIFEST}, "inconsistent manufacturing inventory")
    else:
        require(pack["status"] == "NOT_PROVIDED" and not sealed and not (root / "manufacturing").exists(),
                "unsealed manufacturing files or invalid status")
    # A desktop receipt refers back to the completed manifest. It cannot be
    # listed as a child without a hash cycle. Verify its own seal and anchors.
    if check_receipt and "design.json" in indexed:
        path = root / "receipt.json"
        require(path.is_file() and path.resolve() == path, "missing receipt.json")
        try:
            receipt = read_json(path)
        except (OSError, ValueError) as exc:
            raise ValueError("corrupt receipt.json") from exc
        require(isinstance(receipt, Mapping), "invalid receipt.json object")
        enforce_research_tree(receipt, "receipt.json")
        # A self-consistent hash on a rewritten receipt is insufficient.
        # Reconstruct the successful verdict and paths from the verified archive.
        roles = {entry["role"]: entry["relative_path"] for entry in raw["files"]}
        require(len(roles) == len(indexed) and "bom_json" in roles, "invalid receipt.json file roles")
        roles.update(manifest_json="replay_manifest.json", receipt_json="receipt.json")
        proof = ReplayVerificationResult(
            verified=True, manifest_path=roles["manifest_json"], design_id=raw["design_id"],
            provenance_chain_valid=True, manifest_seal_valid=True, non_release_valid=True,
            mode_disclosure_valid=True, files_checked=len(indexed), files_valid=len(indexed)).to_dict()
        provenance = {k: raw[k] for k in ("structural_graph_sha256", "geometry_sha256", "physics_sha256",
                                          "evidence_sha256", "engineering_release")}
        require(verify_payload_seal(receipt, "receipt_sha256") and
                path.read_bytes() == canonical_bytes(receipt) + b"\n" and
                receipt.get("schema") == "M4-DELIVERY-1" and receipt.get("design_id") == raw["design_id"] and
                receipt.get("engineering_release") is False and receipt.get("replay") == proof and
                receipt.get("provenance") == provenance and receipt.get("paths") == roles and
                receipt.get("uq_summary") == bundle.to_dict()["uq_100_summary"] and
                receipt.get("bom_lines") == read_json(root / roles["bom_json"])["total_line_count"] and
                receipt.get("manifest_sha256") == raw["manifest_sha256"] and
                all(receipt.get(k) == raw[k] for k in (*REVIEW_FILES, "manufacturing_pack")),
                "invalid or mismatched receipt.json")


def verify_replay_archive(
    manifest_path: str | Path,
    *,
    expected_provenance: Mapping[str, str] | None = None,
    expected_manifest_sha256: str | None = None,
) -> ReplayVerificationResult:
    """Strictly verify a sealed ``L4-REPLAY-1`` manifest and every archived file on disk."""
    return _verify_archive(manifest_path, expected_provenance, expected_manifest_sha256, check_receipt=True)


verify_replay_manifest = verify_replay_archive


def _verify_archive(manifest_path, expected_provenance, expected_manifest_sha256=None, *, check_receipt):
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
        raw = read_json(mpath)
    except (OSError, ValueError) as exc:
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
        if expected_manifest_sha256 is not None and declared_seal != expected_manifest_sha256:
            tampered_fields.append("manifest_sha256")
            errors.append("Manifest differs from the trusted manifest_sha256")
        elif declared_seal == recomputed_seal:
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
    seen = set()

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

            try:
                rel_path_obj = Path(safe_relative_path(rel))
                key = rel_path_obj.as_posix().casefold()
                require(key not in seen, "duplicate archive path")
                seen.add(key)
                target = (archive_root / rel_path_obj).resolve()
                require(target == archive_root / rel_path_obj, "linked archive file")
            except (OSError, RuntimeError, ValueError):
                tampered_fields.append(f"files[{idx}].relative_path")
                errors.append(f"Unsafe path in manifest: {rel!r}")
                continue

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

            try:
                actual_size = target.stat().st_size
                actual_sha = sha256_file(target)
            except OSError:
                errors.append(f"Cannot read archived file: {rel}")
                continue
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
                    parsed_art = read_json(target)
                except (OSError, ValueError) as exc:
                    tampered_fields.append(f"{rel}:json")
                    errors.append(f"Corrupted JSON artifact {rel}: {exc}")
                    file_ok = False
                    parsed_art = None
                try:
                    enforce_research_tree(parsed_art, rel)
                except ValueError:
                    non_release_valid = False
                    tampered_fields.append(f"{rel}:engineering_release")
                    errors.append(f"JSON artifact {rel} has engineering_release != False")
                    file_ok = False
                if isinstance(parsed_art, Mapping):
                    for pk in ("design_id", "structural_graph_sha256", "geometry_sha256", "physics_sha256", "evidence_sha256"):
                        if pk == "design_id" and rel == "manufacturing/" + MANIFEST:
                            # The sealed bundle separately records the CAD assembly identity.
                            continue
                        if pk in parsed_art and str(parsed_art[pk]) != str(raw.get(pk, "")):
                            provenance_valid = False
                            tampered_fields.append(f"{rel}:{pk}")
                            errors.append(f"JSON artifact {rel} provenance mismatch on {pk}")
                            file_ok = False
                    if isinstance(snap, Mapping) and "physics_216_summary" in parsed_art:
                        try:
                            snap_diffs = _check_bundle_snapshot_consistency(parsed_art, snap)
                        except (ValueError, TypeError, OverflowError):
                            snap_diffs = ["key_metrics_snapshot"]
                        for diff_field in snap_diffs:
                            tampered_fields.append(diff_field)
                            errors.append(f"Metric mismatch between manifest and {rel}: {diff_field}")
                            file_ok = False

            if file_ok:
                files_valid += 1

        try:
            enforce_research_tree(raw, "replay_manifest")
        except ValueError:
            non_release_valid = False
            errors.append("Nested engineering_release must be false")
        if not errors:
            try:
                _verify_v4(raw, archive_root, check_receipt=check_receipt)
            except (KeyError, AttributeError, OSError, TypeError, ValueError, RuntimeError, ArithmeticError) as exc:
                errors.append(f"V4 replay verification failed: {exc}")
                tampered_fields.append("v4_receipts")
                if "receipt.json" in str(exc):
                    (hash_mismatches if (archive_root / "receipt.json").is_file() else missing_files).append("receipt.json")
                    if "engineering_release" in str(exc):
                        non_release_valid = False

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
    norm_contract: Mapping | None = None,
    norm_request: Mapping | None = None,
    manufacturing_dir: str | Path | None = None,
    factory_inputs: Mapping | None = None,
) -> DeliveryPackageReceipt:
    """Orchestrate full L4 delivery generation (BOM, 2D SVG+DXF, Calc Book MD+DOCX, Replay Seal & Verify)."""
    enforce_non_release(bundle.engineering_release, "build_full_delivery_package")
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    stem = safe_file_stem(bundle.design_id)
    # Legacy seven-file archives stay readable. Explicit V4 inputs opt the
    # standalone L4 builder into the same sidecar inventory as export-delivery.
    review = {}
    sidecars = {}
    if any(x is not None for x in (norm_contract, norm_request, manufacturing_dir, factory_inputs)):
        from dataclasses import replace
        if factory_inputs is not None:
            bundle = replace(bundle, odd_summary=dict(bundle.odd_summary, factory_inputs=factory_inputs))
        contract = contract_for_bundle(bundle, norm_contract, **(norm_request or {}))
        checks = run_factory_checks(bundle, contract)
        pack, pack_files = (collect_pack(manufacturing_dir, out_path) if manufacturing_dir is not None
                            else (missing_pack(), {}))
        check_pack_source(pack, bundle)
        review = dict(norm_contract=contract, factory_checks=checks, manufacturing_pack=pack)
        sidecars = {**write_review_files(out_path, contract, checks), **pack_files}

    # 1) Persist canonical input bundle snapshot
    bundle_path = out_path / f"{stem}_bundle.json"
    bundle_path.write_text(
        json.dumps(bundle.to_dict(), indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # 2) Generate BOM CSV+JSON, 2D SVG+DXF, and Calculation Book MD+DOCX
    bom_summary = generate_bom_and_cost(bundle, out_path)
    drawing_2d = generate_2d_general_arrangement(bundle, out_path)
    calc_book = generate_calculation_book(bundle, bom_summary, out_path, **review)

    # 3) Seal and immediately verify replay archive
    archive_files: dict[str, Path] = {
        "bundle_json": bundle_path,
        "bom_csv": Path(bom_summary.csv_path),
        "bom_json": Path(bom_summary.json_path),
        "drawing_svg": Path(drawing_2d.svg_path),
        "drawing_dxf": Path(drawing_2d.dxf_path),
        "calc_book_md": Path(calc_book.markdown_path),
        "calc_book_docx": Path(calc_book.docx_path),
        **sidecars,
    }
    if extra_evidence_files:
        for role, p in extra_evidence_files.items():
            require(str(role) not in archive_files, "duplicate evidence role")
            archive_files[str(role)] = Path(p)

    replay_manifest, manifest_path = seal_replay_archive(
        bundle,
        archive_files,
        out_path,
        manifest_filename=f"{stem}_replay_manifest.json",
        created_utc=created_utc,
        **review,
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
