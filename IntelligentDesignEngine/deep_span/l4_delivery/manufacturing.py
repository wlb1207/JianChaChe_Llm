"""Read and bind a portable Track 2 fabrication inventory. No CAD engine is involved."""
from __future__ import annotations

from collections.abc import Mapping
import csv
import json
from pathlib import Path
import re

from .schema import (canonical_bytes, canonical_sha256, enforce_non_release, enforce_research_tree,
                     find_vendor_markers, require, require_non_negative, safe_relative_path, sha256_file, validate_sha256,
                     verify_payload_seal)

MANIFEST = "manufacturing_pack_manifest.json"
CSV_FILES = ("cut_list.csv", "purchased_bom.csv")
SCHEMA = "V4-MFG-PACK-1"


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, "duplicate JSON field")
        obj[key] = value
    return obj


def read_json(path):
    return json.loads(Path(path).read_text("utf-8-sig"), object_pairs_hook=_unique)


def _safe(root, rel):
    path = root / safe_relative_path(rel)
    require(path.resolve() == path and path.is_file(), "missing or linked manufacturing file: " + rel)
    return path


def _relative(root, name):
    path = Path(name)
    if path.is_absolute():
        name = path.relative_to(root).as_posix()
    key = safe_relative_path(str(name))
    return key.removeprefix("manufacturing/")


def inventory(folder):
    """Reject missing, unexpected and linked DXFs, even when a manifest was re-sealed."""
    root = Path(folder).absolute()
    require(root.resolve() == root and root.is_dir(), "missing or linked manufacturing directory")
    plates = root / "plates_fab"
    require(plates.resolve() == plates and plates.is_dir(), "missing or linked plates_fab")
    drawings = sorted(p.relative_to(root).as_posix() for p in plates.iterdir() if p.suffix.lower() == ".dxf")
    require(bool(drawings), "missing plates_fab/*.dxf")
    extras = {p.name for p in root.iterdir()} - {*CSV_FILES, MANIFEST, "plates_fab"}
    extras.update(p.relative_to(root).as_posix() for p in plates.iterdir() if p.suffix.lower() != ".dxf")
    require(not extras, "unsealed manufacturing files: " + ", ".join(sorted(extras)))
    names = [*CSV_FILES, *drawings]
    path = _safe(root, MANIFEST)
    manifest = read_json(path)
    require(isinstance(manifest, Mapping) and manifest.get("schema") == SCHEMA, "invalid " + MANIFEST)
    enforce_non_release(manifest.get("engineering_release"), MANIFEST)
    enforce_research_tree(manifest, MANIFEST)
    for name in ("manifest_sha256", "physics_sha256"):
        if name in manifest:
            validate_sha256(manifest[name], name)
    modules = manifest.get("safety_modules_summary", {})
    require(isinstance(modules, Mapping) and not find_vendor_markers(str(modules)), "invalid safety modules")
    for key, module in modules.items():
        require(isinstance(module, Mapping) and type(module.get("count")) is int and module["count"] >= 0,
                "invalid safety module count: " + key)
        if "mass_kg" in module:
            require_non_negative(module["mass_kg"], key + ".mass_kg")
    for field, file in zip(("cut_list_csv", "purchased_bom_csv", "plates_fab_dir"), (*CSV_FILES, "plates_fab")):
        if field in manifest:
            require(_relative(root, manifest[field]) == file, "invalid manufacturing path: " + field)
    if "plates_fab_dxf_files" in manifest:
        declared = [_relative(root, x) for x in manifest["plates_fab_dxf_files"]]
        declared = [key if "/" in key else "plates_fab/" + key for key in declared]
        require(sorted(declared) == drawings, "manufacturing DXF inventory mismatch: " +
                ", ".join(sorted(set(declared) ^ set(drawings))))
    hashes = {}
    for name in names:
        source = _safe(root, name)
        require(source.stat().st_size > 0, "empty manufacturing file: " + name)
        content = source.read_bytes()
        try:
            body = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            if name in CSV_FILES:
                raise
            body = content.decode("gb18030")
        require(not find_vendor_markers(name + "\n" + body), "non-neutral manufacturing file")
        hashes[name] = sha256_file(source)
    ledger = manifest.get("file_sha256", {})
    require(isinstance(ledger, Mapping), "invalid manufacturing file_sha256")
    declared_files = set()
    for name, digest in ledger.items():
        key = _relative(root, name)
        if "/" not in key and key.lower().endswith(".dxf"):
            key = "plates_fab/" + key
        require(key not in declared_files, "duplicate manufacturing path: " + key)
        declared_files.add(key)
        require(hashes.get(key) == validate_sha256(digest, key), "manufacturing SHA-256 mismatch: " + key)
    require(not ledger or declared_files == set(names), "incomplete manufacturing file_sha256")
    if "pack_sha256" in manifest:
        require(verify_payload_seal(manifest, "pack_sha256"), "invalid manufacturing pack_sha256")
    return manifest, hashes


def missing_pack(reason="未提供制造下料包，安全机构数量与图纸待核。"):
    return dict(schema=SCHEMA, status="NOT_PROVIDED", reason=reason, file_sha256={},
                safety_modules_summary={}, engineering_release=False)


def pack_summary(manifest, path):
    # Track 2's manifest_sha256 identifies the source CAD assembly. The byte
    # digest of manufacturing_pack_manifest.json has a separate name.
    # Read declarations directly from the checked manufacturing files, not
    # from the owner's target or presumed defaults. Measurements remain separate.
    declared = {}
    with (path.parent / CSV_FILES[0]).open(encoding="utf-8-sig", newline="") as stream:
        coating = [row.get("coating_spec") for row in csv.DictReader(stream)]
    specs = {value for value in coating if value and value != "N/A"}
    values = [re.search(r"(?:^\s*|\bDFT\s+)([0-9]+(?:\.[0-9]+)?)\s*(?:um|μm|µm)", s, re.I) for s in specs]
    if values and all(values) and all(coating):
        declared["coating_dft_um"] = min(float(match[1]) for match in values)
    with (path.parent / CSV_FILES[1]).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for key, label in (("control_cabinet_ip", "控制柜"), ("button_box_ip", "按钮盒"), ("motor_ip", "驱动减速电机")):
        ip = {row.get("grade_or_rating") for row in rows if row.get("name") == label}
        if len(ip) == 1 and re.fullmatch(r"IP[0-6]\d", next(iter(ip)) or ""):
            declared[key] = ip.pop()
    for key, count in (("cut_rows", len(coating)), ("purchased_rows", len(rows))):
        if key in manifest:
            require(type(manifest[key]) is int and manifest[key] == count, "manufacturing row count mismatch: " + key)
    return dict(manifest, status="INCLUDED", manifest_file_sha256=sha256_file(path),
                cut_rows=len(coating), purchased_rows=len(rows), declared_values=declared)


def check_pack_source(pack, bundle):
    """Reject a valid shop inventory belonging to a different physical design."""
    if pack["status"] != "INCLUDED":
        return
    cad = bundle.odd_summary
    expected = {"design_id": cad.get("cad_design_id", bundle.design_id),
                "physics_sha256": bundle.physics_sha256, "manifest_sha256": cad.get("cad_manifest_sha256")}
    for key, value in expected.items():
        if key in pack and value is not None:
            require(pack[key] == value, f"{MANIFEST} does not match source {key}")


def collect_pack(source, destination):
    """Copy original CSV/DXF bytes and rebase only nonportable references to the imported files."""
    root = Path(source).absolute()
    if root.name == MANIFEST:
        root = root.parent
    elif not (root / MANIFEST).is_file() and (root / "manufacturing" / MANIFEST).is_file():
        root = root / "manufacturing"
    manifest, hashes = inventory(root)
    dest = Path(destination).absolute() / "manufacturing"
    require(dest.resolve() == dest, "linked manufacturing destination")
    if root != dest:
        dest.mkdir(parents=True, exist_ok=False)
        (dest / "plates_fab").mkdir()
        for name, digest in hashes.items():
            with (dest / name).open("xb") as stream:
                stream.write((root / name).read_bytes())
            require(sha256_file(dest / name) == digest, "manufacturing copy changed: " + name)
    portable = dict(manifest, cut_list_csv=CSV_FILES[0], purchased_bom_csv=CSV_FILES[1],
                    plates_fab_dir="plates_fab", plates_fab_dxf_files=sorted(set(hashes) - set(CSV_FILES)),
                    file_sha256=hashes)
    portable.pop("pack_sha256", None)
    portable["pack_sha256"] = canonical_sha256(portable)
    require(not find_vendor_markers(str(portable)), "non-neutral manufacturing manifest")
    if portable != manifest:
        (dest / MANIFEST).write_bytes(canonical_bytes(portable) + b"\n")
    elif root != dest:
        (dest / MANIFEST).write_bytes((root / MANIFEST).read_bytes())
    files = {"cut_list_csv": dest / CSV_FILES[0], "purchased_bom_csv": dest / CSV_FILES[1],
             "manufacturing_pack_manifest_json": dest / MANIFEST}
    for i, name in enumerate(portable["plates_fab_dxf_files"], 1):
        files[f"plate_dxf_{i:03d}"] = dest / name
    return pack_summary(portable, dest / MANIFEST), files
