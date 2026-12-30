"""Canonical, non-executable, atomic JSON for the local research stores."""
from __future__ import annotations

from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
from typing import Any

from .schema import canonical_bytes, require, validate_sha256


def checked_path(path: str | Path, *, e_only: bool = False) -> Path:
    """Check both the requested drive and the resolved parent/file (junctions included)."""
    raw = Path(path)
    _check_drive(raw, e_only)
    resolved = raw.resolve()
    _check_drive(resolved, e_only)
    require(raw.name and not raw.is_symlink(), "invalid or linked persistence file")
    return resolved


def _check_drive(path: Path, e_only: bool) -> None:
    win = PureWindowsPath(path)
    drive = win.drive.upper()
    require(drive != "C:", "C: persistence is forbidden")
    require(not drive or (len(drive) == 2 and drive[1] == ":" and win.is_absolute()),
            "device, UNC and drive-relative paths are forbidden")
    require(not any(":" in p for p in win.parts[1 if drive else 0:]), "alternate data stream forbidden")
    if e_only:
        require(drive == "E:" and path.is_absolute(), "experience store requires an absolute E: path")


def _non_release(value: Any) -> None:
    if isinstance(value, dict):
        if "engineering_release" in value:
            require(value["engineering_release"] is False, "engineering_release must be false")
        for child in value.values():
            _non_release(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _non_release(child)


def write_sealed(path: str | Path, schema: str, payload: dict, *, e_only: bool = False) -> str:
    """Write in the destination directory so replacement cannot cross volumes."""
    target = checked_path(path, e_only=e_only)
    document = dict(payload, schema=schema, engineering_release=False)
    _non_release(document)
    seal = sha256(canonical_bytes(document)).hexdigest()
    data = canonical_bytes(dict(document, payload_sha256=seal))
    target.parent.mkdir(parents=True, exist_ok=True)
    require(checked_path(path, e_only=e_only) == target, "persistence target changed")
    fd, name = tempfile.mkstemp(dir=target.parent, prefix="." + target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return seal


def read_sealed(path: str | Path, schema: str, *, e_only: bool = False,
                expected_payload_sha256: str | None = None) -> dict:
    """Reject noncanonical encodings (including duplicate keys) and unknown formats."""
    raw = checked_path(path, e_only=e_only).read_bytes()
    try:
        document = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("invalid JSON or SHA-256 integrity failure") from exc
    require(type(document) is dict and raw == canonical_bytes(document), "noncanonical JSON or SHA-256 mismatch")
    seal = document.pop("payload_sha256", None)
    validate_sha256(seal, "payload_sha256")
    require(compare_digest(seal, sha256(canonical_bytes(document)).hexdigest()), "SHA-256 mismatch")
    if expected_payload_sha256 is not None:
        # An independently retained receipt also detects a different, validly
        # sealed snapshot from the same training bank.
        validate_sha256(expected_payload_sha256, "expected_payload_sha256")
        require(compare_digest(seal, expected_payload_sha256), "unexpected payload SHA-256")
    require(document.get("schema") == schema and document.get("engineering_release") is False,
            "wrong schema or engineering_release")
    _non_release(document)
    return document
