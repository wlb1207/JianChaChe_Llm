"""V5 surveys, independent qualification, and the arm-blind V4 measurement store.

The overlay of finite 3-D boxes is checked separately from V4's extruded
contours. No controller receives a qualification witness or a cache listing.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from ..l4_benchmark.blind24_generator import Case
from ..l4_benchmark.causal_adapter import normalize_mse
from ..l4_benchmark.evaluation_book import validate_measurement
from ..l4_benchmark.llm_budget_guard import BudgetGuard, digest, implementation_digest_lf
from ..l4_benchmark.v42 import physics
from ..l4_benchmark.v43 import cohort as surveys
from ..l4_physics import custom_envelope
from ..m1_physics import graph_dsl as dsl
from ..m2_core.active_mf_agent import T3_ACTIONS
from ..m2_core.envelope_and_schemes import graph_sha256
from .obstacle_reconfig import ObstacleBox3D

Site = surveys.Site
STRATA = surveys.STRATA
TEST_IDS = tuple(f"V5-B{i:02}" for i in range(1, 16))
DEV_IDS = tuple(f"V5-DEV{i:02}" for i in range(1, 5))
# Interleave span bands and rail counts. The last five are not all long spans.
# name, span, number of rails, stratum, survey draw, wing, inset, load, wheel limit.
TEST = (
    Site("V5-B01", 24000, 2, 0, 1, 5960, 520, 17, 21),
    Site("V5-B02", 35750, 3, 1, 1, 6850, 680, 18, 22),
    Site("V5-B03", 42300, 4, 2, 3, 7620, 760, 18, 22),
    Site("V5-B04", 32750, 2, 3, 1, 6950, 920, 19, 23),
    Site("V5-B05", 45100, 4, 0, 1, 8080, 670, 18, 22),
    Site("V5-B06", 27950, 2, 1, 1, 6470, 690, 18, 22),
    Site("V5-B07", 37450, 3, 3, 1, 7230, 810, 18, 22),
    Site("V5-B08", 40050, 3, 2, 1, 7360, 770, 19, 22),
    Site("V5-B09", 34600, 2, 0, 1, 7510, 1080, 28, 24),
    Site("V5-B10", 46500, 4, 1, 1, 8210, 640, 17, 22),
    Site("V5-B11", 31250, 3, 2, 1, 6400, 460, 16, 21),
    Site("V5-B12", 43450, 4, 3, 1, 7940, 640, 18, 22),
    Site("V5-B13", 25650, 2, 0, 1, 6140, 550, 18, 22),
    Site("V5-B14", 38850, 3, 1, 1, 7350, 660, 19, 22),
    Site("V5-B15", 29500, 2, 3, 1, 6670, 740, 18, 22),
)
DEVELOPMENT = (
    Site("V5-DEV01", 26700, 2, 0, 1, 6340, 535, 18, 22),
    Site("V5-DEV02", 33100, 2, 1, 1, 6980, 880, 20, 23),
    Site("V5-DEV03", 36700, 3, 2, 1, 6840, 570, 17, 22),
    Site("V5-DEV04", 41700, 4, 3, 1, 7570, 550, 17, 22),
)


def assert_disjoint(development, held_out):
    surveys.assert_disjoint(development, held_out)
    for case in (*development, *held_out):
        if case.spec.bridge.obstacles != case.envelope.obstacles or case.engineering_release is not False:
            raise ValueError("Unbound survey obstacles")


def _uniform(envelope, base):
    # The survey consumes only scheme zero. Skip building two unused schemes
    # and reloading material rules between each of six stock section writes.
    first = custom_envelope.base_level3_spec(envelope, base)
    return (replace(first, web_topology=("warren",) * 3, clash_clear_tower=True),)


def _stock(graph, recipe):
    if recipe != surveys.BASELINE:
        raise ValueError("Changed V4 baseline")
    values = {T3_ACTIONS[k][1]: T3_ACTIONS[k][2] for k in recipe}
    graph = replace(graph, **values)
    dsl.grammar(graph)
    return graph


# Private function bindings retain V4's survey RNG, parser, bearing strips and
# stratum morphs, with no mutation of the shared grammar or evaluator.
_survey = dsl.h.bind(
    surveys.survey,
    custom_envelope=SimpleNamespace(build_envelope=custom_envelope.build_envelope,
                                    compile_initial_schemes=_uniform),
    SubgraphActionGrammar=SimpleNamespace(compile=_stock))


@dataclass(frozen=True)
class BridgeCase(Case):
    @property
    def obstacles(self):
        if self.mesh["stratum"] != "obstacle_duct":
            return ()
        b = self.spec.bridge
        # Fixed site coordinates, independent of any subsequent width edit.
        # The stock outer post ends 400 + 1500 mm beyond the right deck
        # edge, spans the last 80 mm and lies on the Z = +650 mm plane.
        x, h = b.offset + b.span/2 + 400 + 1500, b.height
        return (ObstacleBox3D(self.spec.name + "-cable", "right_tower_under",
                              x-100, x+120, h-1260, h-940, 610., 720., 60.),)

    def record(self):
        return dict(super().record(), obstacles_3d=[asdict(o) for o in self.obstacles],
                    geometry_sha256=surveys.geometry_id(self.envelope))


@lru_cache(maxsize=64)
def survey(site):
    return BridgeCase(**vars(_survey(site)))


def cohort():
    dev, test = tuple(map(survey, DEVELOPMENT)), tuple(map(survey, TEST))
    assert_disjoint(dev, test)
    if (tuple(c.spec.name for c in test) != TEST_IDS or tuple(c.spec.name for c in dev) != DEV_IDS
            or {c.mesh["stratum"] for c in test} != set(STRATA)
            or {c.envelope.rails for c in test} != {2, 3, 4}
            or min(c.envelope.span_m for c in test) != 24 or max(c.envelope.span_m for c in test) != 46.5):
        raise ValueError("Incomplete V5 survey")
    return dev, test


def _bound(case, graph):
    base = case.spec
    if (graph.name != base.name or graph.bridge != base.bridge or not graph.interface_lock
            or graph.rails.positions != case.envelope.rail_seats_mm
            or (graph.access, graph.arms, graph.towers, graph.rated_capacity_kn, graph.operating_load_kn)
            != (base.access, base.arms, base.towers, base.rated_capacity_kn, base.operating_load_kn)):
        raise ValueError("Locked geometry, loads, bearing positions or access changed")
    return replace(case, spec=graph)


def identity(case, graph):
    _bound(case, graph)
    return digest([case.envelope.envelope_sha256, graph_sha256(graph)])


class GeometryRejected(ValueError):
    """The stock mesh could not be built. Never catch solver failures as parse errors."""


@dataclass(frozen=True)
class PhysicalAlias:
    """A previously charged mesh within this trial. No new response or solver credit."""
    physics_sha256: str
    engineering_release: bool = False


def measure(task, *, exclude_physics=()):
    """V4.3's exact evaluator, with an already composed graph and an empty V4 recipe."""
    case, graph = task
    bound = _bound(case, graph)
    try:
        design, data = physics.compile_design(bound, ())
    except physics.GEOMETRY_ERRORS as exc:
        raise GeometryRejected("Unbuildable survey or stock geometry") from exc
    # Some surveys have no member of a particular stock group. A new
    # graph hash is insufficient to establish that the FE model changed.
    if data[4] in exclude_physics:
        return PhysicalAlias(data[4])
    row = physics._measure(design, data, physics.describe(design, data))
    if design != graph or row["physics_sha256"] != data[4]:
        raise ValueError("Physical identity changed in compilation")
    row.update(envelope_sha256=case.envelope.envelope_sha256, zones_sha256=digest(case.zones),
               hard_gates_passed=row["verified"])
    return verify(case, graph, row)


def verify(case, graph, row):
    validate_measurement(row)
    if (row["bridge_id"] != case.spec.name or row["span_mm"] != case.spec.bridge.span
            or row["structural_graph_sha256"] != graph_sha256(graph)
            or row["envelope_sha256"] != case.envelope.envelope_sha256
            or row["zones_sha256"] != digest(case.zones)
            or row["hard_gates_passed"] is not row["verified"] or row["engineering_release"] is not False
            or row["verified"] is not (not row["failures"])):
        raise ValueError("Wrong measurement binding")
    observation = row.get("observation")
    if observation and (observation["physics_sha256"] != row["physics_sha256"]
                        or observation["bridge_id"] != row["bridge_id"]
                        or observation["descriptors"] != row["descriptors"]
                        or observation["engineering_release"] is not False):
        raise ValueError("Foreign modal observation")
    projection = normalize_mse(row["mse_raw_pct"])
    if (abs(sum(row["mse_raw_pct"].values()) - 100) > 1e-7
            or any(abs(100*w - row["mse_6zone_pct"][k]) > 1e-7 for k, w in projection.items())):
        raise ValueError("Incomplete modal energy projection")
    return row


def numerical_sha256(row):
    """Identity of the actual numerical evidence, independent of solver wall time."""
    return digest({k: v for k, v in row.items() if k not in ("measurement_seconds", "stage_seconds")})


def evaluator_digest():
    """Seal V4 dependencies and both top-level parsers without binding V5 policies."""
    engine = Path(__file__).resolve().parents[2]
    parsers = {name: sha256((engine/name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
               for name in ("section_geometry_parser.py", "normative_hierarchy.py")}
    return digest(dict(packages=implementation_digest_lf(("mfg", "unified", "m4_cad_sw")),
                       parsers=parsers))


@lru_cache(maxsize=1)
def _cache_protocol():
    return dict(version=2, evaluator_sha256=evaluator_digest())


class PhysicsCache:
    """One durable writer. Collapse duplicates before dispatching to either worker."""
    def __init__(self, directory, *, workers=2):
        if type(workers) is not int or not 1 <= workers <= 2:
            raise ValueError("Use one or two measurement workers")
        self.workers = workers
        self.guard = BudgetGuard(Path(directory), study="v5_physics_cache", max_api_calls=0,
                                 model="offline", mock_llm=True, protocol=_cache_protocol())
        self.pool = None
        self.computed = self.hits = 0
        self.accessed = {}

    def __enter__(self):
        self.guard.__enter__()
        return self

    def __exit__(self, *exc):
        try:
            if self.pool:
                self.pool.shutdown(wait=True, cancel_futures=True)
                self.pool = None
        finally:
            self.guard.__exit__(*exc)

    def measure_many(self, tasks, *, allow_rejected=False, exclude_physics=None):
        tasks = tuple(tasks)
        keys = [identity(*task) for task in tasks]
        rows = self.guard.measurements
        missing = {k: t for k, t in zip(keys, tasks, strict=True) if k not in rows}
        prior = (tuple(map(frozenset, exclude_physics)) if exclude_physics is not None
                 else (frozenset(),)*len(tasks))
        blocked, aliases = {}, {}
        for key, seen in zip(keys, prior, strict=True):
            # A shared request still needs a solve if any requesting arm
            # has not observed the design. Never suppress a different arm.
            blocked[key] = blocked[key] & seen if key in blocked else seen
        if missing:
            if self.workers > 1 and self.pool is None:
                self.pool = ProcessPoolExecutor(max_workers=self.workers)
            queued = ({k: self.pool.submit(measure, task, exclude_physics=blocked[k])
                       for k, task in missing.items()} if self.pool else {})
            first_error = None
            for key, task in missing.items():
                try:
                    row = queued[key].result() if self.pool else measure(task, exclude_physics=blocked[key])
                except GeometryRejected as exc:
                    first_error = first_error or exc
                    continue
                if isinstance(row, PhysicalAlias):
                    aliases[key] = row
                    continue
                verify(*task, row)
                self.guard.save_measurement(key, row)
                self.computed += 1
            if first_error and not allow_rejected:
                raise first_error
        self.hits += len(keys) - len(missing)
        result = []
        for key, task, seen in zip(keys, tasks, prior, strict=True):
            if key in aliases:
                result.append(aliases[key])
                continue
            row = verify(*task, rows[key]) if key in rows else None
            if row and row["physics_sha256"] in seen:
                result.append(PhysicalAlias(row["physics_sha256"]))
                continue
            if row and key not in self.accessed:
                self.accessed[key] = numerical_sha256(row)
            result.append(deepcopy(row))
        return result

    def read(self, case, graph):
        return self.measure_many(((case, graph),))[0]


def _qualification_edits(case):
    """Held-out existence certificates only. Receipts disclose hashes, never a policy input."""
    from .dual_loop import synthesize_obstacle_avoidance_ops
    g = case.spec
    edits = dict(web_topology=("x_brace",)*3, portal_stays="transverse_x", stay_section=(40, 40, 4),
                 root=(140, 80, 6), tie=(80, 80, 6), leg=(120, 80, 8))
    if g.name in {"V5-B03", "V5-B05", "V5-B08", "V5-B09", "V5-B10", "V5-B14"}:
        del edits["leg"]
        edits.update(root=(160, 80, 10), outer=(120, 80, 6))
    if g.name == "V5-B07":
        edits["web_topology"] = ("x_brace", "x_brace", "warren")
    if g.name in {"V5-B03", "V5-B09"}:
        edits["ramp_pitch_mm"] = 1250
    if g.name == "V5-B09":
        edits["leg"] = (140, 80, 10)
    if case.envelope.rails > 2:
        edits["kn_mm"] = 10
    if case.obstacles:
        edits.update({op.field: op.value for op in synthesize_obstacle_avoidance_ops(g, case.obstacles)})
    return edits


def _compiled(case, edits):
    from .dual_loop import preflight, program
    proposed = program(case.spec, edits, "独立物理校核")
    result = preflight(case.spec, proposed, case.obstacles)
    if result is None:
        raise ValueError("Rejected qualification graph for " + case.spec.name)
    return result


def development_pairs(cache, development):
    """Exactly one atomic transition per development bridge, including adverse effects."""
    from .dual_loop import metrics, synthesize_obstacle_avoidance_ops
    if tuple(c.spec.name for c in development) != DEV_IDS:
        raise ValueError("Development fold changed")
    edits = [dict(portal_stays="transverse_x"), dict(root=(160, 80, 10)), dict(kn_mm=10),
             {o.field: o.value for o in synthesize_obstacle_avoidance_ops(
                 development[-1].spec, development[-1].obstacles)}]
    items = [_compiled(c, e) for c, e in zip(development, edits, strict=True)]
    rows = cache.measure_many((c, g) for c, item in zip(development, items, strict=True)
                              for g in (c.spec, item.graph))
    pairs = []
    for i, (case, item) in enumerate(zip(development, items, strict=True)):
        a = metrics(case, case.spec, rows[i*2])
        b = metrics(case, item.graph, rows[i*2+1])
        pairs.append((case.spec, a, item.graph, b, item.applied_ops))
    return pairs


def qualification(cache, cases):
    """Bind each witness through the active V5 compiler before reading any V4 row."""
    from .dual_loop import grammar, metrics
    programs = [_compiled(c, _qualification_edits(c)) for c in cases]
    rows = cache.measure_many((case, g) for case, result in zip(cases, programs, strict=True)
                              for g in (case.spec, result.graph))
    receipts = []
    for i, (case, compiled) in enumerate(zip(cases, programs, strict=True)):
        a, b = rows[2*i:2*i+2]
        baseline = metrics(case, case.spec, a)
        witness = metrics(case, compiled.graph, b)
        if (a["verified"] or not b["verified"] or not witness["hard_gates_passed"]
                or len(compiled.applied_ops) < 2 or a["physics_sha256"] == b["physics_sha256"]
                or case.obstacles and "obstacle_clash" not in baseline["failures"]):
            raise ValueError("Failed V5 hard-but-feasible qualification for " + case.spec.name)
        receipts.append(dict(
            bridge_id=case.spec.name, span_m=case.envelope.span_m, rails=case.envelope.rails,
            stratum=case.mesh["stratum"], geometry_sha256=surveys.geometry_id(case.envelope),
            envelope_sha256=case.envelope.envelope_sha256, obstacles_3d=[asdict(o) for o in case.obstacles],
            initial_failures=baseline["failures"], hard_gates_passed=baseline["hard_gates_passed"],
            baseline_obstacle_margin_mm=baseline["obstacle_margin_mm"],
            witness_obstacle_margin_mm=witness["obstacle_margin_mm"],
            baseline_physics_sha256=a["physics_sha256"], witness_physics_sha256=b["physics_sha256"],
            baseline_graph_sha256=a["structural_graph_sha256"], witness_graph_sha256=b["structural_graph_sha256"],
            witness_ops=len(compiled.applied_ops), witness_hard_gates_passed=witness["hard_gates_passed"],
            grammar=grammar.__name__.rsplit(".", 1)[-1], states=b["states"], clearance_states=b["clearance_states"],
            engineering_release=False))
    if len(cases) == 15:
        modes = set().union(*(r["initial_failures"] for r in receipts))
        if (not {"FRF_Z", "FRF_Y", "walking_floor", "rail", "seat", "arm", "strength", "obstacle_clash"} <= modes
                or sum(bool(r["obstacles_3d"]) for r in receipts) < 4):
            raise ValueError("Insufficient failure diversity")
    return receipts


def qualify(directory, *, workers=2, count=15):
    if type(count) is not int or not 1 <= count <= 15:
        raise ValueError("Expected a nonempty V5 prefix")
    _, test = cohort()
    with PhysicsCache(directory, workers=workers) as cache:
        return qualification(cache, test[:count])
