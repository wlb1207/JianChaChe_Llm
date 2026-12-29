"""Serial local v180 batch runner, binary readback and verified parametric archival."""

from __future__ import annotations

import gc
import hashlib
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ... import ROOT as REPO
from ... import _step2b_fem as fem
from ... import step3_benchmark_runner as prior
from . import rst_audit
from .schema import DEFAULT_ANSYS_RUNS_DIR, DEFAULT_ANSYS_TMP_DIR, canonical_bytes
from .shell181_compiler import lint_apdl_script
from .shell_geometry import ShellGeometry

RUNS = Path(DEFAULT_ANSYS_RUNS_DIR)
TMP = Path(DEFAULT_ANSYS_TMP_DIR)
PYTHON = RUNS.parent / ".venv/Scripts/python.exe"
EXE = fem.EXE
STORAGE = REPO / "LlmWpfPrototype/Research/Storage/archive_results.py"
SCRATCH_KEYS = ("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_SCRATCH")
FOOTER = re.compile(
    r"NUMBER OF (?:WARNING|ERROR)\s+MESSAGES ENCOUNTERED|ANSYS RUN COMPLETED|"
    r"Number of (?:processes|threads per process) requested|Elapsed Time \(sec\)"
    r"|LOAD STEP\s+\d+\s+SUBSTEP\s+\d+\s+COMPLETED",
    re.I,
)


def require(flag, msg):
    if not flag:
        raise ValueError(msg)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _environment():
    env = prior.isolated_env(TMP)
    env.update({k: str(TMP) for k in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME")})
    env.update(HOMEDRIVE=TMP.drive, HOMEPATH=str(TMP)[2:], OMP_NUM_THREADS="2")
    return env


def storage(*args):
    cmd = [str(PYTHON), "-I", "-B", "-S", "-X", "utf8", str(STORAGE), *args]
    proc = subprocess.run(
        cmd, cwd=REPO, env=_environment(), capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW
    )
    reply = json.loads(proc.stdout)
    require(not proc.returncode, f"storage {args[0]} failed: {reply}")
    return reply


def preflight():
    require(
        Path(sys.executable) == PYTHON and EXE.is_file() and EXE.drive == "E:" and EXE.name == "ANSYS180.exe",
        "requires project Python and local v180",
    )
    for path in (RUNS.parent, RUNS, TMP):
        require(
            path.is_dir() and path.resolve() == path and not path.is_junction() and not path.is_symlink(),
            f"unsafe storage path {path}",
        )
    status = storage("--status")
    require(
        status["wlb"] and not status["pending"] and Path(status["runs"]) == RUNS,
        "WLB or E-drive queue not ready",
    )
    return status


def command(folder, job):
    return [
        str(EXE),
        "-b",
        "-p",
        "ansys",
        "-np",
        "2",
        "-smp",
        "-s",
        "noread",
        "-m",
        "1600",
        "-db",
        "384",
        "-dir",
        str(folder),
        "-j",
        job,
        "-i",
        str(folder / f"{job}.mac"),
        "-o",
        str(folder / f"{job}.out"),
    ]


def launch(folder, job, deck):
    import psutil

    require(
        folder.parent.parent == RUNS
        and folder.parent.name.startswith("wave2_submodel_")
        and folder.parent.resolve() == folder.parent
        and folder.name in (job, job + "_retry"),
        "invalid campaign folder",
    )
    require(lint_apdl_script(deck, jobname=job, require_cycle=True).passed, "APDL lint")
    folder.mkdir(exist_ok=False)
    macro = deck.encode("ascii")
    fem._create(folder / f"{job}.mac", macro)
    cmd = command(folder, job)
    env = _environment()
    # The established lock is shared with other bridge solver entry points.
    # Never terminate a process or open a second MAPDL job.
    with fem._lock():
        busy = [
            p.pid
            for p in psutil.process_iter(["name"])
            if re.fullmatch(r"(?:ansys|mapdl)\d*\.exe", p.info["name"] or "", re.I)
        ]
        require(not busy, f"another native solve is running: {busy}")
        started = datetime.now(timezone.utc).isoformat()
        start = time.perf_counter()
        print(f"Solving {folder} (1 process, 2 threads, 2 steps)", flush=True)
        proc = subprocess.run(
            cmd,
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        elapsed = time.perf_counter() - start
        finished = datetime.now(timezone.utc).isoformat()
    receipt = dict(
        command=cmd,
        exit_code=proc.returncode,
        started_utc=started,
        finished_utc=finished,
        wall_time_s=round(elapsed, 6),
        workdir=str(folder),
        exe_sha256=fem.file_sha(EXE),
        input_sha256=sha(macro),
        scratch={k: env[k] for k in SCRATCH_KEYS},
        engineering_release=False,
    )
    fem._create(folder / "launch.json", canonical_bytes(receipt))
    print(f"{job} exit {proc.returncode}, {elapsed:.3f} s", flush=True)
    return receipt


def audit_log(err, output, code):
    """Inspect the entire error file and all output, not just the tail."""
    require(code == 0, f"solver exit {code}")
    require(re.search(r"RELEASE\s+(?:Release\s+)?18\.0\b", err, re.I), "missing v180 error log")
    counts = {}
    for kind in ("WARNING", "ERROR"):
        found = re.findall(rf"NUMBER OF {kind}\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)", output, re.I)
        in_err = re.findall(rf"\b{kind}S?\b", err, re.I)
        in_out = re.findall(rf"\*{{3}}\s*{kind}\s*\*{{3}}", output, re.I)
        require(
            found == ["0"] and not in_err and not in_out,
            f"{kind} totals={found}, .err hits={len(in_err)}, output hits={len(in_out)}",
        )
        counts[kind.lower() + "_count"] = int(found[0])
    require(
        "ANSYS RUN COMPLETED" in output
        and not re.search(r"\bFATAL\b", err, re.I)
        and not re.search(r"\*{3}\s*FATAL", output, re.I),
        "incomplete solver run",
    )
    completed = re.findall(r"LOAD STEP\s+(\d+)\s+SUBSTEP\s+(\d+)\s+COMPLETED", output, re.I)
    require(completed == [("1", "1"), ("2", "1")], "expected exactly two completed load steps")
    for name, value in (("processes", 1), ("threads per process", 2)):
        require(
            re.findall(rf"Number of {name} requested\s*:\s*(\d+)", output) == [str(value)], f"invalid {name}"
        )
    return counts


def read_job(folder, job, deck):
    receipt = json.loads((folder / "launch.json").read_bytes())
    require(
        receipt["command"] == command(folder, job)
        and receipt["workdir"] == str(folder)
        and not (folder / f"{job}.lock").exists(),
        "job or solver lock mismatch",
    )
    require(
        receipt["input_sha256"] == sha(deck.encode("ascii")) == fem.file_sha(folder / f"{job}.mac"),
        "run input differs from replay",
    )
    err = (folder / f"{job}.err").read_bytes()
    out = (folder / f"{job}.out").read_bytes()
    text = out.decode("ascii", errors="replace")
    counts = audit_log(err.decode("ascii"), text, receipt["exit_code"])
    proof = "\n".join(line for line in text.splitlines() if FOOTER.search(line)) + "\n"
    require(audit_log(err.decode("ascii"), proof, receipt["exit_code"]) == counts, "proof mismatch")
    raw = (folder / "results_summary.txt").read_bytes()
    return (
        dict(receipt, **counts, output_sha256=sha(out), summary_sha256=sha(raw), err_sha256=sha(err)),
        err,
        proof,
        raw,
    )


def _check_normals(mesh, model):
    ids = np.array([e[10:14] for e in mesh.elem])
    require(ids.shape == (model.element_count, 4), "unexpected topology")
    order = np.argsort(mesh.nnum)
    indices = order[np.searchsorted(mesh.nnum[order], ids)]
    require(np.array_equal(mesh.nnum[indices], ids), "missing shell nodes")
    xyz = mesh.nodes[indices]
    normal = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 3] - xyz[:, 0])
    centers = xyz.mean(axis=1)
    edges = np.linalg.norm(np.roll(xyz, -1, axis=1) - xyz, axis=2)
    require(edges.min() > 0, "degenerate quad")
    checked = np.zeros(len(ids), dtype=int)
    # The collar side walls contain coplanar trapezoids with overlapping
    # bounding boxes. Test all four inward half-planes in the patch plane.
    for patch in model.quads:
        p = np.asarray(patch.corners)
        n = np.cross(p[1] - p[0], p[3] - p[0])
        n /= np.linalg.norm(n)
        inside = np.flatnonzero(((centers >= p.min(0) - 1e-5) & (centers <= p.max(0) + 1e-5)).all(1))
        selected = inside[np.abs((centers[inside] - p[0]) @ n) < 1e-5]
        for a, b in zip(p, np.roll(p, -1, axis=0)):
            inward = np.cross(n, b - a)
            selected = selected[(centers[selected] - a) @ inward >= -1e-7]
        require(
            len(selected) and np.all(normal[selected] @ patch.outward > 0),
            f"missing or reversed {patch.region} quad",
        )
        checked[selected] += 1
    require(np.all(checked == 1), f"binary patch coverage {Counter(checked)}")
    return dict(
        outward_quads=len(ids),
        min_edge_mm=float(edges.min()),
        max_edge_mm=float(edges.max()),
        max_edge_ratio=float((edges.max(1) / edges.min(1)).max()),
    )


def check_binary(path, joint, transfers, parsed):
    from ansys.mapdl import reader

    result = reader.read_binary(str(path))
    mesh = result.mesh
    model = ShellGeometry(joint)
    require(
        np.array_equal(result.time_values, [1.0, 2.0])
        and len(mesh.nnum) == parsed["mesh"]["nodes"]
        and set(dict(mesh.ekey).values()) == {181},
        "unexpected local element type or step count",
    )
    require(
        Counter(mesh.section) == {int(sec): int(n) for _, n, sec in parsed["mesh"]["sections"].values()},
        "section count in RST differs from APDL",
    )
    summary = _check_normals(mesh, model)
    bolt_errors = []
    errors = []
    independent = []
    for i, transfer in enumerate(transfers):
        independent.append(rst_audit.read_set(result, i, model))
        nodes, field = result.nodal_solution(i)
        require(
            np.array_equal(nodes, mesh.nnum) and field.shape == (len(nodes), 6) and np.isfinite(field).all(),
            "missing shell DOF",
        )
        require(
            np.isclose(
                np.linalg.norm(field[:, :3], axis=1).max(), parsed["steps"][i]["max_usum_mm"], rtol=2e-6
            ),
            "USUM readback mismatch",
        )
        for group, (y, z) in enumerate(model.bolts, 1):
            delta = mesh.nodes - (-model.anchor, y, z)
            centers = np.flatnonzero(np.linalg.norm(delta, axis=1) < 1e-5)
            require(len(centers) == 1, "missing bolt centre")
            origin = field[centers[0]]
            footprint = (np.abs(mesh.nodes[:, 0]) <= model.anchor + 1e-5) & (
                np.abs(delta[:, 1:]).max(axis=1) <= 0.75 * joint.bolt_diameter_mm + 1e-5
            )
            require(
                footprint.sum() == 1 + parsed["mesh"]["bolts"][f"BOLT_{group}"][1]
                and np.any(mesh.nodes[footprint, 0] > 0),
                "unpaired bolt region",
            )
            u = origin[:3] + np.cross(origin[3:], delta[footprint])
            bolt_errors.append(
                (np.abs(field[footprint, :3] - u).max(), np.abs(field[footprint, 3:] - origin[3:]).max())
            )
        for station, cut in zip(transfer.stations, model.cuts, strict=True):
            offset = mesh.nodes - station.center_mm
            mask = rst_audit.cut_mask(mesh.nodes, model, cut)
            require(mask.sum() == parsed["component_counts"][station.station_name], "binary cut inventory")
            rotation = np.array([station.rotx_rad, station.roty_rad, station.rotz_rad])
            expected = [station.ux_mm, station.uy_mm, station.uz_mm] + np.cross(rotation, offset[mask])
            errors.append(
                (np.abs(field[mask, :3] - expected).max(), np.abs(field[mask, 3:] - rotation).max())
            )
    du, dr = map(float, np.max(errors, axis=0))
    require(du < 1e-5 and dr < 1e-7, f"6-DOF readback mismatch {du} {dr}")
    if bolt_errors:
        db, rb = map(float, np.max(bolt_errors, axis=0))
        require(db < 1e-5 and rb < 1e-7, "bolt kinematics mismatch")
        summary.update(bolt_groups=len(model.bolts), max_bolt_du_mm=db, max_bolt_drot_rad=rb)
    diff = rst_audit.compare(independent, parsed)
    result_hash = fem.file_sha(path)
    binary = dict(
        summary,
        sets=2,
        max_cut_du_mm=du,
        max_cut_drot_rad=dr,
        rst_sha256=result_hash,
        engineering_release=False,
    )
    return binary, dict(sets=independent, differences=diff, rst_sha256=result_hash, engineering_release=False)


def archive(folder, job, launch_record, parsed, binary):
    """Create real parametric metrics before submitting the verified shell job."""
    gc.collect()
    data = "step,usum_mm,peak_seqv_mpa,force_pct,moment_pct\n" + "".join(
        ",".join(
            str(row[key])
            for key in ("step", "max_usum_mm", "peak_seqv_mpa", "force_residual_pct", "moment_residual_pct")
        )
        + "\n"
        for row in parsed["steps"]
    )
    audit = dict(
        kind="parametric",
        job=job,
        ansys_errors=launch_record["error_count"],
        ansys_warnings=launch_record["warning_count"],
        receipt_sha256=sha(canonical_bytes(launch_record)),
        metrics_sha256=sha(data.encode()),
        binary=binary,
        ok=True,
        engineering_release=False,
    )
    for name, raw in (("metrics.csv", data.encode()), ("apdl_audit.json", canonical_bytes(audit))):
        p = folder / name
        if not p.exists():
            fem._create(p, raw)
        require(p.read_bytes() == raw, f"{name} has changed")
    status = storage("--status")
    files = [folder / (job + suffix) for suffix in status["formats"]]
    eligible = [p for p in files if p.exists() and p.stat().st_size >= status["minimum_mib"] * 1024**2]
    receipt = folder / "archive.json"
    if not receipt.exists():
        local = [p for p in eligible if not p.is_symlink()]
        reply = storage("--submit", str(folder), job, "parametric")
        require(
            reply["case_registered"] == len(local)
            and not reply["case_pending"]
            and not reply["case_unconfirmed"]
            and reply["case_archived"] == len(local),
            f"storage submission incomplete {reply}",
        )
        fem._create(receipt, canonical_bytes(dict(reply, engineering_release=False)))
    records = [prior._archive_record(p) for p in eligible]
    require(all(x["readback"] for x in records), "missing path readback")
    for rec in records:
        if rec["file"] == job + ".rst":
            require(rec["sha256"] == binary["rst_sha256"], "archived RST hash mismatch")
        rec["original_path"] = str(folder / rec["file"])
        rec["archive_path"] = str(prior.storage()._slot_path(rec["slot"], Path(rec["file"]).suffix))
    return dict(receipt=json.loads(receipt.read_bytes()), files=records, engineering_release=False)
