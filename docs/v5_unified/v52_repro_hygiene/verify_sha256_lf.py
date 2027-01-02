"""Offline LF manifest for docs/v5_unified. Default: verify disk and git show HEAD.

Paths are relative to docs/v5_unified. The digest list excludes itself and
the interpreter's local bytecode for this verifier. Old manifests are
ordinary, immutable input files. Every HEAD path must be accounted for.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

HERE = Path(__file__).resolve().parent
DOCS = HERE.parent
ROOT = DOCS.parents[1]
PREFIX = DOCS.relative_to(ROOT).as_posix() + "/"
MANIFEST = HERE / "SHA256SUMS_LF"
SELF = MANIFEST.relative_to(DOCS).as_posix()
BINARY = frozenset((".pdf", ".png", ".xlsx", ".opju", ".zip", ".jpg", ".jpeg",
                    ".gif", ".webp", ".docx", ".pptx", ".bin", ".rst", ".npz"))
TEXT = frozenset((".json", ".jsonl", ".head", ".lock", ".csv", ".svg", ".py", ".md",
                  ".mac", ".err", ".txt", ".inp", ".out", ".xml", ".yml", ".yaml"))


def is_text(path, raw):
    """Protect even ASCII-only binary fixtures. Never drop BOMs or final LF."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in BINARY or b"\0" in raw:
        return False
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        if suffix in TEXT:
            raise ValueError(f"non-UTF-8 text: {path}") from None
        return False
    return not any(byte < 32 and byte not in (9, 10, 12, 13) for byte in set(raw))


def normalized_bytes(path, raw):
    return raw.replace(b"\r\n", b"\n") if is_text(path, raw) else raw


def sha256_lf(path, raw=None):
    if raw is None:
        raw = Path(path).read_bytes()
    return hashlib.sha256(normalized_bytes(path, raw)).hexdigest()


def _git(*args):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
               GIT_TERMINAL_PROMPT="0")
    return subprocess.check_output(["git", "--no-optional-locks", "--no-pager", *args],
                                   cwd=ROOT, env=env, stdin=subprocess.DEVNULL, timeout=120)


def _files():
    files = {}
    for path in DOCS.rglob("*"):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("unexpected linked path under docs/v5_unified")
        if path.is_file():
            # Importing the verifier during collection can create this file.
            # Its timestamp and embedded absolute source path are local only.
            if (path.parent == HERE / "__pycache__"
                    and path.match("verify_sha256_lf.*.pyc")):
                continue
            name = path.relative_to(DOCS).as_posix()
            if "\n" in name or "\r" in name or "\\" in name:
                raise ValueError("unrepresentable filename")
            files[name] = path
    return files


def _parse(raw):
    result = {}
    for line in raw.decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match or match[2] in result:
            raise ValueError("invalid or duplicate manifest entry")
        name = match[2]
        if (name.startswith("/") or "\\" in name or ":" in name or
                any(part in ("", ".", "..") for part in name.split("/"))):
            raise ValueError("unsafe manifest path")
        result[name] = match[1]
    return result


def _legacy(files):
    """Identify the CRLF-anchored solver files independently of checkout EOL."""
    old = _parse(files["native_cae/SHA256SUMS"].read_bytes())
    crlf = []
    for relative, digest in old.items():
        name = "native_cae/" + relative
        raw = files[name].read_bytes()
        lf = normalized_bytes(name, raw)
        if hashlib.sha256(lf).hexdigest() == digest:
            continue
        if not is_text(name, raw) or hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest() != digest:
            raise ValueError(f"historical CAE digest mismatch: {name}")
        crlf.append(name)
    if (len(crlf) != 34 or sum(p.endswith(".err") for p in crlf) != 17
            or sum(p.endswith("/results_summary.txt") for p in crlf) != 17):
        raise ValueError("unexpected V5.1 historical CRLF inventory")
    return sorted(crlf)


def _compare_head(files, historical):
    # Read blob bytes directly. PowerShell redirection and text-mode pipes
    # would change the very line endings under examination.
    head = _git("rev-parse", "HEAD").decode("ascii").strip()
    # ls-tree -l supplies byte counts for concatenated git show blobs. Read
    # a repeated object only once, still compare every pathname separately.
    objects = {}
    tracked = set()
    for entry in _git("ls-tree", "-rzl", "HEAD", "--", PREFIX).split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        name = path.decode("utf-8").removeprefix(PREFIX)
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ValueError(f"unexpected tracked object: {name}")
        tracked.add(name)
        objects.setdefault((oid, int(size)), []).append(name)
    if not tracked or tracked - files.keys():
        raise ValueError(f"missing tracked files: {sorted(tracked - files.keys())}")

    changed = []
    groups = list(objects.items())
    for start in range(0, len(groups), 32):
        batch = groups[start:start + 32]
        data = _git("show", "--no-textconv", *("HEAD:" + PREFIX + names[0] for _, names in batch))
        pos = 0
        for (oid, size), names in batch:
            blob = data[pos:pos + size]
            pos += size
            git_id = hashlib.new("sha1" if len(oid) == 40 else "sha256",
                                 f"blob {size}\0".encode() + blob).hexdigest().encode()
            if git_id != oid:
                raise ValueError(f"unexpected git show bytes for {names[0]}")
            for name in names:
                disk = files[name].read_bytes()
                if normalized_bytes(name, disk) != normalized_bytes(name, blob):
                    raise ValueError(f"disk differs from HEAD after LF normalization: {name}")
                if disk != blob:
                    changed.append(name)
        if pos != len(data):
            raise ValueError("unexpected extra git show output")
    if _git("rev-parse", "HEAD").decode("ascii").strip() != head:
        raise ValueError("HEAD changed during verification")
    if not set(historical) <= tracked:
        raise ValueError("missing historical CAE blob")
    return dict(head=head, head_files=len(tracked), head_lf_matches=len(tracked),
                raw_byte_differences=len(changed), legacy_crlf_raw_differences=len(set(changed) & set(historical)),
                disk_only=sorted(files.keys() - tracked))


def verify(*, write=False, check_head=True):
    files = _files()
    historical = _legacy(files)
    git = _compare_head(files, historical) if check_head else {}
    files.pop(SELF, None)
    actual = {}
    text_count = 0
    for name in sorted(files):
        raw = files[name].read_bytes()
        text_count += int(is_text(name, raw))
        actual[name] = sha256_lf(name, raw)
    content = "".join(f"{value}  {name}\n" for name, value in actual.items()).encode("utf-8")
    if write:
        MANIFEST.write_bytes(content)
    raw = MANIFEST.read_bytes()
    expected = _parse(raw)
    if expected != actual or raw.replace(b"\r\n", b"\n") != content:
        delta = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
        raise ValueError(f"manifest coverage, order or hash changed: {delta}")
    return dict(status="PASS", engineering_release=False, manifest_files=len(actual),
                text_files=text_count, binary_files=len(actual) - text_count,
                historical_crlf_files=len(historical), legacy_crlf_paths=historical,
                head_checked=check_head, **git)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate only SHA256SUMS_LF")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--no-git", action="store_true", help="manifest-only verification on an exported tree")
    group.add_argument("--check-head", action="store_true", help="compare git show HEAD bytes (default)")
    parser.add_argument("--list-legacy", action="store_true", help="also list the 34 legacy CRLF records")
    args = parser.parse_args()
    result = verify(write=args.write, check_head=not args.no_git)
    if not args.list_legacy:
        result.pop("legacy_crlf_paths")
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
