"""Shared helpers for v3 Python MAPDL runs. Never overwrite an existing case."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

import archive_results as queue
import ntfs_archive as nt

PYTHON = queue.WORKSPACE / ".venv/Scripts/python.exe"
SCRIPT = Path(__file__).resolve().with_name("archive_results.py")


def batch_path(root: Path, name: str) -> Path:
    """Validate the parent before creating anything. The old case can be read for cache hits."""
    nt.check_volume("E:\\", nt.SOURCE)
    nt.require(root == queue.RUNS or queue.RUNS in root.parents, "Use the local E: runs directory")
    nt.require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,80}", name) and not Path(name).is_reserved(),
               "Invalid case name")
    nt.real_directory(root, create=True)
    return root / name


def new_batch_directory(root: Path, name: str) -> Path:
    path = batch_path(root, name)
    try:
        path.mkdir()
    except FileExistsError:
        # Covers previous, partial, locked and disconnected cases alike.
        path = root / (name + "_" + uuid.uuid4().hex[:12])
        path.mkdir()
    nt.real_directory(path)
    return path


def solver_environment(folder: Path) -> dict[str, str]:
    nt.require(queue.RUNS in folder.parents, "Unexpected solver directory")
    nt.real_directory(folder)
    scratch = folder / "_tmp"
    scratch.mkdir()
    env = {key: value for key, value in os.environ.items()
           if not key.upper().endswith(("_API_KEY", "_TOKEN", "_PASSWORD", "_SECRET"))}
    for key in ("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_TMP_DIR", "ANSYS_SCRATCH"):
        env[key] = str(scratch)
    return env


def archive_completed_results(folder: Path, job: str, kind: str) -> dict:
    """Submit only after reading the metrics. A storage issue must never retry a solve."""
    try:
        nt.require(any(root in folder.parents for root in queue.ROOTS), "Unregistered run root")
        nt.real_directory(folder)
        report = subprocess.run(
            [str(PYTHON), "-I", "-B", "-S", "-X", "utf8", str(SCRIPT), "--submit", str(folder), job, kind],
            cwd=folder, capture_output=True, text=True, encoding="utf-8",
            env={"SystemRoot": os.environ["SystemRoot"], "TEMP": str(folder), "TMP": str(folder)},
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        data = json.loads(report.stdout)
        counts = ("case_registered", "case_archived", "case_pending", "case_unconfirmed")
        if (not isinstance(data, dict)
                or any(type(data.get(k)) is not int or data[k] < 0 for k in counts)
                or data["case_unconfirmed"] != 0
                or data["case_registered"] != data["case_pending"] + data["case_archived"]):
            raise ValueError("No confirmed registration")
        if data["case_pending"]:
            print(f"WLB pending: {data['case_pending']} file(s) in {folder}. Use archive retry.", file=sys.stderr)
        elif report.returncode or data.get("errors"):
            print("Check the WLB queue for other pending items.", file=sys.stderr)
        return data
    except (OSError, KeyError, ValueError, TypeError, nt.UnsafeFile) as exc:
        print(f"WLB registration not confirmed ({type(exc).__name__}). Preserve and check {folder}.", file=sys.stderr)
        return {"reason": "unconfirmed"}
