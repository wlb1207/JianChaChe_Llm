"""Compile V4-PROD, run serial jobs, or verify V4 and historical sealed results."""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import evidence, solver
from .evidence import OUTPUT
from .global_frames import FLAGSHIPS, LOAD_CASES, prepare_flagship, vehicle_key
from .goodman_fatigue import assess_cycle, parse_results_summary
from .joints import DEFAULT_PRELOAD_N
from .schema import BoundaryDisplacementTransfer, SubmodelJointSpec, canonical_bytes
from .shell181_compiler import compile_shell181_apdl, lint_apdl_script
from .shell_geometry import geometry_for

PREFIX = solver.V4_PREFIX
DEFAULT_SPECTRUM = {"working_peak": 1}
SINGLE_NOTICE = (
    "One matched working-envelope excursion per detail. No measured operating counts. "
    "Parked and proof states are excluded from fatigue."
)
SPECTRUM_NOTICE = (
    "User-specified cycle counts, assumed independent excursions from the matched tare. "
    "Half load interpolates only the global RATED-D increment. Eccentric uses PATCH. "
    "Braking uses BRAKE+1 or BRAKE-1 and its braking tare. No sequence or transient model."
)


@dataclass(frozen=True)
class CompiledJob:
    job: str
    folder: Path
    joint: SubmodelJointSpec
    transfers: tuple[BoundaryDisplacementTransfer, ...]
    deck: str
    source: dict
    field_table: str | None
    fatigue_options: dict

    @property
    def engineering_release(self):
        return False


def _counts(spectrum):
    if spectrum is None:
        return DEFAULT_SPECTRUM.copy()
    if not isinstance(spectrum, dict) or not spectrum or set(spectrum) - set(LOAD_CASES):
        raise ValueError(f"expected cycle counts keyed by {list(LOAD_CASES)}")
    if any(type(x) is not int or x <= 0 for x in spectrum.values()):
        raise ValueError("positive integer cycle counts required")
    if "working_peak" in spectrum and len(spectrum) > 1:
        raise ValueError("do not double-count working_peak together with a duty spectrum")
    return {k: spectrum[k] for k in LOAD_CASES if k in spectrum}


def _keys(vehicle):
    return tuple(FLAGSHIPS) if vehicle == "both" else (vehicle_key(vehicle),)


def _validate_inputs(fat_class_mpa, bolt_preload_n):
    if fat_class_mpa not in (90, 100):
        raise ValueError("use FAT 90 or FAT 100")
    if (isinstance(bolt_preload_n, bool) or not isinstance(bolt_preload_n, (float, int))
            or not math.isfinite(bolt_preload_n) or bolt_preload_n <= 0):
        raise ValueError("invalid bolt preload")


def _jobs(frame, root, spectrum, fat_class_mpa):
    counts = _counts(spectrum)
    for case, n in counts.items():
        for joint in frame.joints:
            job = evidence.job_name(joint.joint_kind, frame.key, case)
            folder = root / job
            transfers, source, table = frame.recover(joint, case)
            deck = compile_shell181_apdl(joint, transfers[0], min_boundary_transfer=transfers[1],
                                         jobname=job, workdir=folder)
            lint = lint_apdl_script(deck, jobname=job, require_cycle=True)
            solver.require(lint.passed, f"{job} lint failed {lint.errors}")
            fatigue = dict(fat_class_mpa=fat_class_mpa, cycles=n, case_name=case,
                           reference_screening_only=True,
                           spectrum_assumption=SINGLE_NOTICE if spectrum is None else SPECTRUM_NOTICE)
            yield CompiledJob(job, folder, joint, transfers, deck, source, table, fatigue)


def compile_flagships(vehicle="both", *, spectrum=None, fat_class_mpa=90., bolt_preload_n=DEFAULT_PRELOAD_N,
                      factory_governing=False):
    """Return all requested real-field decks. No filesystem output or native binary access."""
    _validate_inputs(fat_class_mpa, bolt_preload_n)
    _counts(spectrum)
    root = solver.RUNS / (PREFIX + "preview")
    jobs = []
    for key in _keys(vehicle):
        frame = prepare_flagship(key, bolt_preload_n=bolt_preload_n,
                                 **({"factory_governing": True} if factory_governing else {}))
        jobs.extend(_jobs(frame, root, spectrum, fat_class_mpa))
    return tuple(jobs)


def _preview(jobs, output_dir=None):
    target = evidence.output_location(output_dir) if output_dir is not None else None
    if target is not None:
        target.mkdir(parents=True, exist_ok=False)
    manifest = []
    for j in jobs:
        mesh = geometry_for(j.joint)
        data = j.deck.encode("ascii")
        row = dict(job=j.job, design=j.joint.design_id, geometry=j.joint.to_dict(),
                   fatigue_options=j.fatigue_options, source=j.source,
                   shell_count=mesh.element_count, paths=len(mesh.paths), samples=len(mesh.samples),
                   max_aspect_ratio=mesh.max_aspect_ratio, max_corner_angle_deg=mesh.max_corner_angle_deg,
                   max_parallel_deviation_deg=mesh.max_parallel_deviation_deg,
                   max_jacobian_ratio=mesh.max_jacobian_ratio,
                   apdl_sha256=solver.sha(data), analysis_run=False, engineering_release=False,
                   reference_screening_only=True)
        manifest.append(row)
        if target is not None:
            (target / (j.job + ".mac")).write_bytes(data)
        clamp = f"| {j.joint.plates[0].part} {j.joint.bolt_preload_n:g} N " if j.joint.bolt_count else ""
        print(f"COMPILED {j.job} | {j.joint.design_id} | {j.source['origin']} | {j.source['run_id']} "
              f"| {mesh.element_count} shells {clamp}"
              f"| {len(mesh.samples)} signed samples per external state | no solver", flush=True)
    if target is not None:
        (target / "compiled.json").write_bytes(canonical_bytes(manifest))
    return manifest


def _campaign(resume):
    status = solver.preflight()
    print(f"Preflight: WLB={status['wlb']}, pending={status['pending']}, MAPDL=0, 1 process / 2 threads", flush=True)
    if resume is not None:
        path = Path(resume).absolute()
        solver.require(path.resolve(strict=True) == path and path.parent == solver.RUNS
                       and path.name.startswith(PREFIX) and path.is_dir(), "invalid resume path")
        return path
    path = solver.RUNS / (PREFIX + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    path.mkdir()
    return path


def _accept(job):
    name, folder = job.job, job.folder
    solver.require(job.source["native_rst_verified"] and job.field_table,
                   "live job requires verified V4 native fields")
    if not os.path.lexists(folder):
        solver.launch(folder, name, job.deck)
    solver.require(folder.resolve() == folder and (folder / "launch.json").is_file(),
                   "incomplete or redirected job, retained for diagnosis")
    receipt, _, proof, raw = solver.read_job(folder, name, job.deck)
    parsed = parse_results_summary(raw.decode("ascii"), job.joint)
    report, path, _ = assess_cycle(parsed, job.joint, **job.fatigue_options)
    solver.require(report.reaction_equilibrium.equilibrium_ok, "cut reactions do not close")
    solver.require(report.welded_fatigue.damage > 0, "no measurable welded cycle")
    binary, independent = solver.check_binary(folder / f"{name}.rst", job.joint, job.transfers, parsed)
    ticket = solver.archive(folder, name, receipt, parsed, binary)
    print(f"{name} | {binary['sets']} sets | {path} | D {report.welded_fatigue.damage:.8g} "
          f"| {len(ticket['files'])} verified archive files", flush=True)
    return dict(job=name, joint=job.joint.to_dict(), source=job.source, field_table=job.field_table,
                proof=proof, launch=receipt, independent=independent, binary=binary, archive=ticket,
                fatigue_options=job.fatigue_options, engineering_release=False)


def run(resume=None, *, output_dir=OUTPUT, vehicle="both", spectrum=None,
        fat_class_mpa=90., bolt_preload_n=DEFAULT_PRELOAD_N, factory_governing=False):
    """Coordinator-only entry point. One campaign per directory and one native process at a time."""
    _validate_inputs(fat_class_mpa, bolt_preload_n)
    keys = _keys(vehicle)
    _counts(spectrum)
    target = evidence.output_location(output_dir)
    if os.path.lexists(target):
        raise FileExistsError(f"already published, use --offline --output-dir {target}")
    root = _campaign(resume)
    print(f"Campaign {root}", flush=True)
    runs = []
    for key in keys:
        frame = prepare_flagship(key, verify_native=True, bolt_preload_n=bolt_preload_n,
                                 factory_governing=factory_governing)
        for job in _jobs(frame, root, spectrum, fat_class_mpa):
            runs.append(_accept(job))
        del frame
        gc.collect()
    status = solver.storage("--status")
    solver.require(status["wlb"] and not status["pending"], "incomplete archive, retain local jobs")
    solver.require_idle()
    evidence.publish(target, json.loads(canonical_bytes(runs)))
    print(f"Published {target} | reference_screening_only=True | engineering_release=False")
    return target


def _parse_counts(items):
    if items is None:
        return None
    result = {}
    for item in items:
        name, _, n = item.partition("=")
        if name in result or not n.isdecimal():
            raise ValueError("use distinct CASE=COUNT entries")
        result[name] = int(n)
    return _counts(result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compile-only", action="store_true", help="in memory unless --output-dir is supplied")
    mode.add_argument("--run", action="store_true", help="serial native v180 jobs on E after integration")
    mode.add_argument("--offline", action="store_true", help="verify a published evidence directory")
    mode.add_argument("--verify-native", action="store_true", help="read-only V4 RST and WLB ticket audit")
    mode.add_argument("--verify-sealed", action="store_true", help="read-only v1 integrity check")
    parser.add_argument("--vehicle", default="both", choices=("both", *FLAGSHIPS, *FLAGSHIPS.values()))
    parser.add_argument("--output-dir", type=Path, help=f"fresh live evidence directory, default {OUTPUT.name}")
    parser.add_argument("--np", type=int, choices=(2,), default=2, help="fixed at 2 SMP threads")
    parser.add_argument("--factory-governing", action="store_true",
                        help="use each V4 factory check's controlling flange ID and verify preload")
    parser.add_argument("--resume", type=Path, help="recheck finished jobs and run missing jobs only")
    parser.add_argument("--cycles", nargs="+", metavar="CASE=COUNT", help=" ".join(LOAD_CASES))
    parser.add_argument("--fat-class", type=int, choices=(90, 100), default=90)
    parser.add_argument("--preload-n", type=float, default=DEFAULT_PRELOAD_N)
    args = parser.parse_args(argv)
    if args.resume and not args.run:
        parser.error("--resume requires --run")
    if args.verify_sealed:
        evidence.verify_sealed_archive()
        print("PASS | historical hashes only, no R2 result claimed")
        return
    if args.verify_native:
        evidence.verify_native(args.output_dir or OUTPUT)
        return
    if args.offline:
        base = args.output_dir or evidence.HISTORICAL
        if not (base / evidence.BUNDLE).is_file():
            dirs = sorted(p for p in base.glob("wave2_submodel_*") if (p / evidence.SEAL).is_file())
            if not dirs:
                parser.error("no published submodel evidence directory")
            base = dirs[-1]
        evidence.verify(base)
        return
    try:
        spectrum = _parse_counts(args.cycles)
        _validate_inputs(args.fat_class, args.preload_n)
        if args.output_dir:
            evidence.output_location(args.output_dir)
    except ValueError as exc:
        parser.error(str(exc))
    options = dict(vehicle=args.vehicle, spectrum=spectrum, fat_class_mpa=args.fat_class, bolt_preload_n=args.preload_n)
    if args.factory_governing:
        options["factory_governing"] = True
    if args.run:
        return run(args.resume, output_dir=args.output_dir or OUTPUT, **options)
    return _preview(compile_flagships(**options), args.output_dir)


if __name__ == "__main__":
    main()
