"""Exact V4 measurements. No arm, learned model, search score or online transport here."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from ... import l4_causal as causal
from ..causal_adapter import normalize_mse
from ..evaluation_book import validate_measurement
from ..llm_budget_guard import BudgetGuard, digest
from ..v42 import physics
from .actions import RECIPES


def evaluator_digest():
    """The numerical cache is independent of prompts, reports and arm implementations."""
    root = Path(__file__).resolve().parents[2]
    files = {p for package in ("m1_physics", "m2_core", "m3_blind", "m4_facade", "l4_physics",
                               "l4_causal", "l4_surrogate", "elevation_v1", "mfg", "unified", "v4_norms")
             for p in (root / package).rglob("*.py")}
    files.update(root / "l4_benchmark" / p for p in
                 ("blind24_generator.py", "causal_adapter.py", "evaluation_book.py", "measurements.py",
                  "v42/physics.py"))
    files.update((root.parent / "section_geometry_parser.py", root.parent / "normative_hierarchy.py"))
    return digest({p.relative_to(root.parent).as_posix(): sha256(p.read_bytes()).hexdigest()
                   for p in files})


def identity(case, action_id):
    return digest([asdict(case.spec), case.envelope.envelope_sha256, case.zones, RECIPES[action_id]])


def measure(task):
    """Use the stock private contour binding, both FRF axes and all signed pencils."""
    case, action_id = task
    start = perf_counter()
    recipe = RECIPES[action_id]
    design, data = physics.compile_design(case, recipe)
    row = physics._measure(design, data, physics.describe(design, data))
    if row["physics_sha256"] != data[4]:
        raise ValueError("Solver and mesh identities differ")
    row.update(action_id=action_id, recipe=list(recipe), envelope_sha256=case.envelope.envelope_sha256,
               hard_gates_passed=row["verified"], measurement_seconds=perf_counter() - start)
    return row


def verify(case, action_id, row):
    # validate_measurement recomputes flags, ratios, failures and violation from
    # the measured quantities. In particular, it requires 216 actual signed states.
    validate_measurement(row)
    if (row["bridge_id"] != case.spec.name or row["span_mm"] != case.spec.bridge.span
            or row["action_id"] != action_id or row["recipe"] != list(RECIPES[action_id])
            or row["envelope_sha256"] != case.envelope.envelope_sha256):
        raise causal.PrefixLeakageError("Foreign measurement, recipe or survey")
    if (row["hard_gates_passed"] is not row["verified"]
            or row["verified"] is not (not row["failures"])
            or row["engineering_release"] is not False):
        raise ValueError("Unverified hard-gate decision")
    projection = normalize_mse(row["mse_raw_pct"])
    if (abs(sum(row["mse_raw_pct"].values()) - 100) > 1e-7
            or any(abs(100 * w - row["mse_6zone_pct"][k]) > 1e-7 for k, w in projection.items())):
        raise ValueError("Incomplete modal energy projection")
    obs = row.get("observation")
    if obs and (obs["physics_sha256"] != row["physics_sha256"] or obs["bridge_id"] != row["bridge_id"]
                or obs["descriptors"] != row["descriptors"]):
        raise causal.PrefixLeakageError("Foreign modal observation")
    return row


def measure_grid(directory, tasks, *, workers=2):
    """Replay exact requests only. A single writer journals results in survey order."""
    tasks = tuple(tasks)
    requests = [identity(*task) for task in tasks]
    if len(set(requests)) != len(tasks):
        raise ValueError("Duplicate qualification request")
    with BudgetGuard(directory, study="v43_physics", max_api_calls=0, mock_llm=True, model="offline",
                     protocol=dict(version=1, evaluator_sha256=evaluator_digest())) as journal:
        missing = [(task, key) for task, key in zip(tasks, requests, strict=True)
                   if key not in journal.measurements]
        if missing:
            pool = ProcessPoolExecutor(max_workers=workers)
            try:
                measured = pool.map(measure, (task for task, _ in missing))
                for ((case, action_id), key), row in zip(missing, measured, strict=True):
                    verify(case, action_id, row)
                    journal.save_measurement(key, row)
                    # No test result or hint about a solution in pre-trial console output.
                    print(f"V4 {case.spec.name} {action_id}  {row['measurement_seconds']:.1f}s",
                          flush=True)
            finally:
                # On interruption, keep the sealed prefix and skip queued work.
                pool.shutdown(wait=True, cancel_futures=True)
        rows = {}
        distinct = set()
        for (case, action_id), key in zip(tasks, requests, strict=True):
            row = verify(case, action_id, journal.measurements[key])
            if row["physics_sha256"] in distinct:
                raise causal.PrefixLeakageError("Aliased designs or duplicated physical identity")
            distinct.add(row["physics_sha256"])
            rows.setdefault(case.envelope.envelope_sha256, {})[action_id] = row
        return rows
