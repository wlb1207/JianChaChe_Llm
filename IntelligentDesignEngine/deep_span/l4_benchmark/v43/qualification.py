"""Hold out response tables from controllers. Count designs by physical identity."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import product

from ..blind24_generator import Case
from ..llm_budget_guard import digest
from . import TEST_IDS
from .actions import ACTIONS, ANCHOR, RECIPES
from .cohort import ALTERNATIVES, assert_disjoint, cohort, geometry_id, survey
from .memory import Prior, fingerprint
from .physics import measure_grid, verify


@dataclass(frozen=True)
class QualifiedSite:
    case: Case
    read: Callable[[str], dict]
    deck: tuple
    screens: dict
    receipt: dict


@dataclass(frozen=True)
class Study:
    development: tuple[Case, ...]
    sites: tuple[QualifiedSite, ...]
    prior: Prior
    screening: list
    hits: int
    grid_digest: str


def case_record(case):
    return dict(case.record(), regime=fingerprint(case).to_dict())


def inspect(case, rows):
    if set(rows) != set(RECIPES):
        raise ValueError("Incomplete site qualification")
    physical = set()
    for key, row in rows.items():
        verify(case, key, row)
        if row["physics_sha256"] in physical:
            raise ValueError("A physical alias cannot count as another feasible design")
        physical.add(row["physics_sha256"])
    initial = rows[ANCHOR]
    feasible = [r["physics_sha256"] for k, r in rows.items() if k != ANCHOR and r["hard_gates_passed"]]
    bridge = case.spec.bridge
    return dict(bridge_id=case.spec.name, span_mm=bridge.span, stratum=case.mesh["stratum"],
                height_mm=bridge.height, bottom_mm=bridge.bottom, rail_seats_mm=case.envelope.rail_seats_mm,
                operating_load_kn=case.spec.operating_load_kn, work_wind_pa=bridge.work_pa,
                rails=case.envelope.rails, envelope_sha256=case.envelope.envelope_sha256,
                geometry_sha256=geometry_id(case.envelope), baseline_physics_sha256=initial["physics_sha256"],
                initial_failures=initial["failures"], hard_gates_passed=initial["hard_gates_passed"],
                feasible_pool_count=len(feasible), feasible_physics_sha256=sorted(feasible),
                repair_pool_size=len(rows) - 1, eligible=not initial["verified"] and bool(feasible),
                selected=False, engineering_release=False)


def _priority(item):
    receipt = item[1]
    size = receipt["feasible_pool_count"]
    return (2 <= size <= 6, len(receipt["initial_failures"]), -abs(size - 4))


def qualify(directory, *, workers=2):
    development, initial = cohort()
    alternatives = tuple(map(survey, ALTERNATIVES))
    for case in alternatives:
        assert_disjoint(development, [case, *(c for c in initial if c.spec.name != case.spec.name)])
    candidates = (*initial, *alternatives)
    grid = measure_grid(directory, product((*development, *candidates), RECIPES), workers=workers)
    support = {c.spec.name: grid[c.envelope.envelope_sha256] for c in development}

    inspected = [(c, inspect(c, grid[c.envelope.envelope_sha256])) for c in candidates]
    selected = []
    for name in TEST_IDS:
        options = [(case, r) for case, r in inspected if case.spec.name == name and r["eligible"]]
        if not options:
            raise ValueError(f"No initially failed and physically repairable survey for {name}")
        case, receipt = max(options, key=_priority)  # stable survey order breaks ties
        receipt["selected"] = True
        selected.append((case, receipt))
    held_out = tuple(case for case, _ in selected)
    assert_disjoint(development, held_out)
    if (len({tuple(r["initial_failures"]) for _, r in selected}) < 2
            or {case.envelope.rails for case in held_out} != {2, 3, 4}):
        raise ValueError("Insufficient physical diversity")

    prior = Prior.fit(directory, development, held_out, support)
    sites = []
    for case, receipt in selected:
        rows = grid[case.envelope.envelope_sha256]
        baseline = rows[ANCHOR]
        mesh = dict(case.mesh, **{k: baseline[k] for k in ("physics_sha256", "nodes", "beams")})
        case = replace(case, mesh=mesh)
        deck = prior.deck(case, baseline)
        screens = prior.screen({key: rows[key]["descriptors"] for key in ACTIONS})
        receipt.update(eligible_positive_cards=deck[2]["eligible"],
                       displayed_positive_cards=deck[2]["displayed_positive"])
        sites.append(QualifiedSite(case, rows.__getitem__, deck, screens, receipt))
    # Hit means an applicable positive recommendation actually reached the prompt.
    hits = sum(s.receipt["displayed_positive_cards"] > 0 for s in sites)
    if hits < 7:
        raise ValueError("Fewer than seven bridges received a strictly applicable positive card")
    # Seal the numerical table independently of wall times, file paths and worker order.
    seal = digest({env: {key: digest({k: v for k, v in row.items()
                                      if k not in ("measurement_seconds", "stage_seconds")})
                         for key, row in rows.items()} for env, rows in grid.items()})
    return Study(development, tuple(sites), prior, [r for _, r in inspected], hits, seal)
