"""V5.2 held-out surveys. The existence checks are separate from every controller."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from pathlib import Path

from ..l4_benchmark.llm_budget_guard import BudgetGuard, digest
from . import cohort15
from .obstacle_reconfig import ObstacleBox3D

BLIND_IDS = tuple(f"V52-BLIND{i:02}" for i in range(1, 7))
Site = cohort15.Site
# ID, span, rails, contour family, deterministic draw, wing, inset, load, wheel limit.
SITES = (
    Site(BLIND_IDS[0], 25200, 2, 1, 1, 6110, 565, 18, 22),
    Site(BLIND_IDS[1], 28650, 2, 3, 1, 6510, 735, 18, 22),
    Site(BLIND_IDS[2], 32400, 3, 2, 1, 6560, 505, 17, 22),
    Site(BLIND_IDS[3], 36850, 3, 1, 1, 6980, 655, 18, 23),
    Site(BLIND_IDS[4], 40750, 4, 3, 1, 7420, 640, 17, 22),
    Site(BLIND_IDS[5], 44500, 4, 2, 3, 7810, 625, 17, 23),
)
REPRESENTATIVES = (BLIND_IDS[2],)


@dataclass(frozen=True)
class BlindBridge(cohort15.BridgeCase):
    boxes: tuple = ()
    corrosion_env: str = "inland"

    @property
    def obstacles(self):
        return self.boxes

    def record(self):
        return dict(super().record(), corrosion_env=self.corrosion_env,
                    work_pa=self.spec.bridge.work_pa, park_pa=self.spec.bridge.park_pa,
                    engineering_release=False)


def _boxes(bridge, count):
    # Physical survey coordinates remain fixed when the tower is narrowed.
    boxes = []
    for sign, side in ((1, "right"), (-1, "left"))[:count]:
        x = bridge.offset + sign * (bridge.span / 2 + 1900)
        h = bridge.height
        z = sign * 650
        boxes.append(ObstacleBox3D(side + "-duct", side + "_tower_under",
                                   x - 108, x + 108, h - 1220, h - 915, z - 65, z + 65, 60.))
    return tuple(boxes)


def survey(site):
    base = cohort15.survey(site)
    graph = base.spec
    coastal = site.name in (BLIND_IDS[3], BLIND_IDS[5])
    if coastal:
        graph = replace(graph, bridge=replace(graph.bridge, work_pa=400, park_pa=1050))
    count = 2 if site.name == BLIND_IDS[2] else int(site.stratum == "obstacle_duct")
    return BlindBridge(**vars(replace(base, spec=graph)), boxes=_boxes(graph.bridge, count),
                       corrosion_env="C5" if coastal else "inland")


def assert_disjoint(cases, reference=None):
    if reference is None:
        dev, test = cohort15.cohort()
        reference = (*dev, *test)
    # Compares bare geometry (without names), spans, IDs and sealed envelopes.
    cohort15.assert_disjoint(reference, cases)
    if (tuple(c.spec.name for c in cases) != BLIND_IDS
            or {c.envelope.rails for c in cases} != {2, 3, 4}
            or not all(25 <= c.envelope.span_m <= 45 for c in cases)
            or not any(len(c.obstacles) == 2 for c in cases)
            or not any(c.corrosion_env == "C5" and c.spec.bridge.park_pa > 800 for c in cases)):
        raise ValueError("Incomplete blind survey coverage")


@lru_cache(maxsize=1)
def cohort():
    cases = tuple(map(survey, SITES))
    assert_disjoint(cases)
    return cases


class BlindPhysicsCache(cohort15.PhysicsCache):
    """A separate journal and protocol. Never read a V5 development/15-bridge cache."""

    def __init__(self, directory, *, workers=2, purpose="search"):
        if purpose not in ("qualification", "search"):
            raise ValueError("Unknown blind measurement purpose")
        self.purpose = purpose
        super().__init__(directory, workers=workers)
        self.guard = BudgetGuard(Path(directory), study="v52_blind_physics", max_api_calls=0,
                                 model="offline", mock_llm=True, protocol=dict(
                                     family="V52-BLIND6", purpose=purpose, evaluator=cohort15.evaluator_digest(),
                                     sites=[asdict(site) for site in SITES]))

    def measure_many(self, tasks, **kwargs):
        tasks = tuple(tasks)
        if any(case not in cohort() for case, _ in tasks):
            raise ValueError("Foreign survey in blind cache")
        return super().measure_many(tasks, **kwargs)


def _certificate_edits(case):
    """Private feasibility witness. Neither the edits nor its measurements are policy inputs."""
    edits = dict(web_topology=("x_brace",) * 3, portal_stays="transverse_x",
                 stay_section=(40, 40, 4), tie=(80, 80, 6), root=(140, 80, 6), leg=(120, 80, 8))
    if case.envelope.rails >= 3:
        edits["kn_mm"] = 10
    if case.envelope.rails == 4:
        edits.pop("leg")
        edits.update(root=(160, 80, 10), outer=(120, 80, 6))
    if case.obstacles:
        edits["tower_width_mm"] = 1150
    if case.corrosion_env == "C5":
        edits["ramp_pitch_mm"] = 1250
    return edits


def qualification(cache, cases=None):
    """Return only existence receipts. No graph edits are included in the public data."""
    from . import dual_loop as loop

    cases = cohort() if cases is None else tuple(cases)
    assert_disjoint(cases)
    if not isinstance(cache, BlindPhysicsCache) or cache.purpose != "qualification":
        raise ValueError("Blind verification requires its own journal")
    compiled = []
    for case in cases:
        program = loop.program(case.spec, _certificate_edits(case), "隔离的可行性核验")
        item, reason = loop.compile_and_screen(case.spec, program, case.obstacles,
                                               corrosion_env=case.corrosion_env)
        if item is None or not item.cad_preflight_ok:
            raise ValueError(f"Qualification preflight failed for {case.spec.name}: {reason}")
        compiled.append(item)
    rows = cache.measure_many((case, graph) for case, item in zip(cases, compiled, strict=True)
                              for graph in (case.spec, item.graph))
    receipts = []
    for i, (case, item) in enumerate(zip(cases, compiled, strict=True)):
        initial = loop.metrics(case, case.spec, rows[2*i])
        final = loop.metrics(case, item.graph, rows[2*i+1])
        if (initial["hard_floor_passed"] or not final["hard_floor_passed"]
                or final["physics_sha256"] == initial["physics_sha256"]
                or not final["dfm_passed"] or final["cad_error_count"] != 0
                or not final["norms_passed"] or final["norm_packs"] != 18
                or item.norm_audit["contract_sha256"] != final["norm_contract_sha256"]
                or case.obstacles and (initial["obstacle_passed"] or not final["obstacle_passed"])):
            raise ValueError("No valid independent witness for " + case.spec.name)
        receipts.append(dict(
            bridge_id=case.spec.name, envelope_sha256=case.envelope.envelope_sha256,
            geometry_sha256=cohort15.surveys.geometry_id(case.envelope),
            condition_sha256=digest(case.record()), rails=case.envelope.rails, span_m=case.envelope.span_m,
            stratum=case.mesh["stratum"], corrosion_env=case.corrosion_env,
            initial_failures=initial["failures"], baseline_physics_sha256=initial["physics_sha256"],
            witness_physics_sha256=final["physics_sha256"], witness_graph_sha256=final["structural_graph_sha256"],
            witness_hard_gates_passed=final["hard_floor_passed"], states=final["states"],
            clearance_states=final["clearance_states"], obstacle_count=len(case.obstacles),
            min_obstacle_clearance_mm=final["min_obstacle_clearance_mm"], norm_packs=final["norm_packs"],
            norm_unverified=final["norm_unverified"], cad_error_count=final["cad_error_count"],
            dfm_passed=final["dfm_passed"], engineering_release=False))
    return receipts


def qualify(directory, *, workers=2):
    with BlindPhysicsCache(directory, workers=workers, purpose="qualification") as cache:
        return qualification(cache)
