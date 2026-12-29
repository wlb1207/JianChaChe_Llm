"""Wave 2.1 | run three real two-step jobs, or verify the evidence without a solver."""

from __future__ import annotations

import argparse
import gc
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from . import solver
from .global_frames import CASES, DOCS, solve_frame
from .goodman_fatigue import assess_cycle, parse_results_summary
from .schema import canonical_bytes
from .shell181_compiler import compile_shell181_apdl, lint_apdl_script

OUTPUT = DOCS / "l4_wave2" / "submodel"


def _campaign(resume):
    solver.preflight()
    if resume:
        path = Path(resume).resolve(strict=True)
        solver.require(
            path.parent == solver.RUNS and path.name.startswith("wave2_submodel_") and path.is_dir(),
            "invalid resume path",
        )
        return path
    path = solver.RUNS / datetime.now(timezone.utc).strftime("wave2_submodel_%Y%m%dT%H%M%S%fZ")
    path.mkdir()
    return path


def run(resume=None):
    """Recheck existing jobs. Only a diagnosed rejected deck can get a fresh retry."""
    root = _campaign(resume)
    print(f"Campaign {root}", flush=True)
    runs = []
    for kind, (name, job) in CASES.items():
        folder = root / job
        print(f"{name} | verifying native archive and computing the global envelope", flush=True)
        joint, transfers, source, field_table = solve_frame(kind)
        gc.collect()
        rejected = []
        if resume and (folder / "launch.json").is_file():
            old = json.loads((folder / "launch.json").read_bytes())
            err = (folder / f"{job}.err").read_text("ascii")
            if "*** WARNING ***" in err or "*** ERROR ***" in err:
                previous = compile_shell181_apdl(
                    joint, transfers[0], min_boundary_transfer=transfers[1], jobname=job, workdir=folder
                )
                solver.require(
                    old["input_sha256"] != solver.sha(previous.encode("ascii"))
                    and not (folder / "archive.json").exists(),
                    "correct rejected deck first",
                )
                rejected.append(
                    dict(
                        workdir=str(folder),
                        launch=old,
                        warning_count=err.count("*** WARNING ***"),
                        error_count=err.count("*** ERROR ***"),
                        err_sha256=solver.sha((folder / f"{job}.err").read_bytes()),
                        engineering_release=False,
                    )
                )
                folder = root / (job + "_retry")
        deck = compile_shell181_apdl(
            joint, transfers[0], min_boundary_transfer=transfers[1], jobname=job, workdir=folder
        )
        lint = lint_apdl_script(deck, jobname=job, require_cycle=True)
        solver.require(lint.passed, f"{job} {lint.errors}")
        if not os.path.lexists(folder):
            solver.launch(folder, job, deck)
        solver.require(folder.resolve() == folder, "redirected job folder")
        receipt, err, proof, raw = solver.read_job(folder, job, deck)
        summary = parse_results_summary(raw.decode("ascii"), joint)
        report, side, paths = assess_cycle(summary, joint, reference_screening_only=True)
        solver.require(report.reaction_equilibrium.equilibrium_ok, "cut reactions do not close")
        solver.require(
            report.goodman.n_f is not None and report.goodman.stress_range_mpa > 0, "no measurable cycle"
        )
        binary, independent = solver.check_binary(folder / f"{job}.rst", joint, transfers, summary)
        ticket = solver.archive(folder, job, receipt, summary, binary)
        runs.append(
            dict(
                joint=joint.to_dict(),
                source=source,
                launch=receipt,
                binary=binary,
                field_table=field_table,
                independent=independent,
                archive=ticket,
                rejected_attempts=rejected,
                engineering_release=False,
            )
        )
        print(
            f"{name} | {binary['outward_quads']} quads, AR {summary['mesh']['max_aspect_ratio']:.5g}, "
            f"worst closure {max(s['closure_pct'] for s in summary['steps']):.6g}%, "
            f"side {side}, n_f {report.goodman.n_f:.6g}, archive {len(ticket['files'])}",
            flush=True,
        )
    status = solver.storage("--status")
    solver.require(status["wlb"] and status["pending"] == 0, "incomplete archive")
    from .evidence import publish

    publish(OUTPUT, json.loads(canonical_bytes(runs)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="run serial v180 static jobs on E")
    mode.add_argument("--offline", action="store_true", help="verify only sealed files in docs")
    parser.add_argument("--resume", type=Path, help="recheck a campaign and launch only missing jobs")
    args = parser.parse_args(argv)
    if args.offline and args.resume:
        parser.error("--resume requires --run")
    if args.run:
        run(args.resume)
    from .evidence import verify

    verify(OUTPUT)


if __name__ == "__main__":
    main()
