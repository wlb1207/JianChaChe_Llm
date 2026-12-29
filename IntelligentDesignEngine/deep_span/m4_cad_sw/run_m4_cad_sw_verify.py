"""R2. Compile on the graph interpreter, then run one guarded 2018 worker at a time."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DOCS = ROOT / "docs/l4_wave2/r2_flagships"
GRAPH_PYTHON = Path(r"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe")
if __package__ in ("", None):
    # Direct invocation works from either environment. Never import graph dependencies
    # into the COM interpreter or let the scientific interpreter drive the application.
    if __name__ == "__main__" and Path(sys.executable).resolve() != GRAPH_PYTHON.resolve():
        tmp = r"E:\SolidWorks_CAD_Workspace\tmp"
        os.environ.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp, PYTHONDONTWRITEBYTECODE="1")
        raise SystemExit(subprocess.call([str(GRAPH_PYTHON), "-B", "-X", "utf8",
                                          str(Path(__file__).resolve()), *sys.argv[1:]]))
    sys.path.insert(0, str(ROOT))

from IntelligentDesignEngine.deep_span.m4_cad_sw import (
    SwAssemblyManifest, serialize_manifest,
)
from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import (
    smoke_manifest,
)
from IntelligentDesignEngine.deep_span.m4_cad_sw.schema import (
    SW_PYTHON, DEFAULT_EXPORTS_DIR, cad_path,
)
from IntelligentDesignEngine.deep_span.m4_cad_sw.session import (
    check_idle, close_owned, exclusive_session, lock_temp, modal_windows, process_state, wait_stopped,
)


def _run_id():
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S_")+uuid.uuid4().hex[:6]


def _verify_round_trip(manifest):
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
    raw = manifest.to_json()
    if find_vendor_markers(raw):
        raise ValueError("Refusing a manufacturer-specific manifest")
    other = SwAssemblyManifest.from_json(raw)
    if raw != other.to_json() or not other.physics_sha256 or other.engineering_release is not False:
        raise ValueError("Manifest round trip failed")
    return other


def offline():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_campaign import offline as replay
    return replay()


def _events(folder):
    path = folder/"events.jsonl"
    events = []
    if path.is_file():
        # On a timeout the worker may still be writing the final line. Retain the
        # launch event for PID-verified cleanup and fail the damaged trace explicitly.
        for index, raw in enumerate(path.read_bytes().splitlines(), 1):
            try:
                entry = json.loads(raw)
                if not isinstance(entry, dict) or "event" not in entry:
                    raise ValueError("Missing event name")
            except (UnicodeError, ValueError) as exc:
                entry = dict(event="invalid_log", line=index, error=str(exc))
            events.append(entry)
    return events


def _preflight():
    import psutil
    state = check_idle()
    for p in psutil.process_iter(["pid", "name"]):
        if not (p.info["name"] or "").lower().startswith("python"):
            continue
        try:
            args = p.cmdline()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if any(any(needle in arg.lower() for needle in ("_occt.py", "_cadquery_step_worker", "cadquery-ocp"))
               for arg in args):
            raise RuntimeError(f"Concurrent CAD kernel detected, PID={p.pid}")
    return state


def live_case(manifest, timeout):
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_worker import serialized_gate
    serialized_gate()
    _verify_round_trip(manifest)
    initial = _preflight()
    folder = cad_path(Path(manifest.step_export_file).parent, DEFAULT_EXPORTS_DIR)
    folder.mkdir(parents=True, exist_ok=False)
    manifest_path, _ = serialize_manifest(manifest, folder)
    print(f"LIVE {manifest.design_id} [{timeout}s] {folder}", flush=True)
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    started = time.monotonic()
    worker = subprocess.Popen([SW_PYTHON, "-I", "-B", "-u", "-X", "utf8", str(HERE/"worker.py"),
                               str(manifest_path)], env=env, cwd=folder, creationflags=subprocess.CREATE_NO_WINDOW)
    timed_out = False
    windows = []
    try:
        worker.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        events = _events(folder)
        launch = next((ev for ev in events if ev["event"] == "launch"), None)
        remaining = max(0., timeout-(time.monotonic()-started))
        if launch and not timed_out and wait_stopped(launch["pid"], min(60., remaining)):
            cleanup = "ExitApp"
        elif launch:
            windows = modal_windows(launch["pid"])
            cleanup = close_owned(launch["pid"], launch["parent_pid"])
        else:
            cleanup = "not launched"
        if worker.poll() is None:
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.terminate()
                worker.wait(timeout=10)
    result_file = folder/"readback.json"
    result = json.loads(result_file.read_text("utf-8")) if result_file.exists() else {}
    broken = [entry for entry in events if entry["event"] == "invalid_log"]
    if broken:
        result.update(error=f"Truncated or invalid CAD trace: {broken}")
    if timed_out:
        result.update(error="Hard timeout exceeded", timed_out=True)
    if (not result.get("audit") or worker.returncode != 0) and not result.get("error"):
        result.update(error=f"Worker exited with {worker.returncode} without a successful completion")
    if "audit" in result and not result.get("error"):
        from IntelligentDesignEngine.deep_span.m4_cad_sw.evidence import verify_views
        try:
            result["captures"] = verify_views(result["audit"]["observations"]["views"])
        except (OSError, KeyError, ValueError) as exc:
            result["error"] = f"Viewport verification failed: {exc}"
    if cleanup != "ExitApp" and not result.get("error"):
        result["error"] = f"Unclean shutdown: {cleanup}"
    result.update(wall_seconds=round(time.monotonic()-started, 4), preexisting=initial,
                  postflight=process_state(), timeout_s=timeout, cleanup=cleanup, windows=windows,
                  last_event=events[-1] if events else None, folder=str(folder),
                  engineering_release=False, design_id=manifest.design_id, returncode=worker.returncode)
    if any(p["active"] for p in result["postflight"]):
        raise RuntimeError("Live session still running, aborting serial verification")
    (folder/"supervisor.json").write_text(json.dumps(result, ensure_ascii=False, indent=2,
                                                     allow_nan=False), encoding="utf-8")
    print(f"{manifest.design_id} {result.get('error') or result['audit']['checks']} "
          f"{result['wall_seconds']} s", flush=True)
    return result


def _failure_report(attempts):
    DOCS.mkdir(parents=True, exist_ok=True)
    lines = ["# SolidWorks 2018 startup or modal blocker", "", "engineering_release: false", ""]
    for index, row in enumerate(attempts, 1):
        details = {key: row.get(key) for key in ("design_id", "error", "folder", "wall_seconds", "timeout_s",
                                               "windows", "cleanup", "postflight", "last_event")}
        lines.extend([f"## Attempt {index}", "", "\x60\x60\x60json",
                      json.dumps(details, ensure_ascii=False, indent=2), "\x60\x60\x60", ""])
    (DOCS/"blocker_report.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    lock_temp()
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    for flag in ("smoke", "run", "offline"):
        options.add_argument("--"+flag, action="store_true")
    parser.add_argument("--car-timeout", type=int, default=5400)
    args = parser.parse_args(argv)
    if args.offline:
        return offline()
    if args.car_timeout <= 0:
        parser.error("--car-timeout must be positive")
    if args.run:
        from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_campaign import run
        return run()
    with exclusive_session():
        attempts = []
        for _ in range(2):
            smoke = smoke_manifest(run_id=_run_id())
            result = live_case(smoke, 180)
            attempts.append(result)
            if not result.get("timed_out"):
                break
        if result.get("timed_out"):
            _failure_report(attempts)
            return 2
        if result.get("error") or not result["audit"]["passed"]:
            return 1
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
