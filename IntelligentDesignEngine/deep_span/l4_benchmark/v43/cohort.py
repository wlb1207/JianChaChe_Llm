"""Deterministic surveys. Building an envelope never consults an arm or a response."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from ... import l4_causal as causal
from ...l4_physics import custom_envelope
from ...m1_physics import graph_dsl as dsl
from .. import blind24_generator as gen
from ..causal_adapter import SubgraphActionGrammar
from ..v42.physics import STRATA, _morph
from . import DEV_IDS, SEED, TEST_IDS

# All sites start from the same light, uniform steel Warren truss. Seat positions,
# design load, wind, grade and the surveyed contours remain locked during repair.
BASELINE = ("root_120", "mid_100_4", "outer_100", "leg_100", "tie_60", "web_4")


@dataclass(frozen=True)
class Site:
    name: str
    span_mm: int
    rails: int
    kind: int
    attempt: int = 1
    wing_mm: int | None = None
    inset_mm: int | None = None
    load_kn: int | None = None
    wheel_kn: int | None = None

    @property
    def stratum(self):
        return STRATA[self.kind]


TEST = (
    Site("C01", 26000, 2, 0, 1, 6300, 720),
    Site("C02", 28400, 2, 1, 2, 6450, 685),
    Site("C03", 30700, 3, 2, 4),
    Site("C04", 32600, 2, 3),
    Site("C05", 34300, 2, 0, 1, 7310, 1160, 19),
    Site("C06", 36400, 3, 1),
    Site("C07", 39100, 4, 3),
    Site("C08", 41200, 3, 2),
    Site("C09", 43900, 4, 0),
    Site("C10", 46000, 4, 1),
)
# Alternate surveys in the same span bands. Qualification chooses exactly
# one physical section per test ID before any controller runs.
ALTERNATIVES = (
    Site("C04", 32600, 2, 3, 3, 6930, 1030, 19),
    Site("C04", 33500, 2, 3, 12, 6930, 1030, 19),
    Site("C07", 39100, 4, 3, 1, 7400, 560, 18),
    Site("C08", 41200, 2, 2, 1, 7820, 925, 19),
    Site("C10", 46000, 4, 1, 1, 8146, 650, 17),
)
DEVELOPMENT = (
    Site("DEV01", 27600, 2, 2, 1, 6600, 600),
    Site("DEV02", 31200, 3, 0),
    Site("DEV03", 34900, 2, 1),
    Site("DEV04", 38300, 3, 3),
    Site("DEV05", 41800, 4, 0),
    Site("DEV06", 37300, 2, 0, 1, 7390, 910, 18),
)


def survey(site: Site):
    """Generate the original bearing strips, access, obstacles and actual section edges."""
    name, span, n = site.name, site.span_mm, site.rails
    key = f"cross10|{SEED}|{name}|{site.attempt}"

    def draw(tag, lo, hi):
        return gen._draw(key, tag, lo, hi)

    height = round(2480 + .061 * (span - 15500)) + draw("height", -140, 155)
    wing = site.wing_mm or round(3910 + .139 * (span - 15500)) + draw("wing", -160, 200)
    bottom = span - 2 * wing
    offset = draw("offset", 45, min(750, bottom // 53)) * (-1 if draw("side", 0, 1) else 1)
    web = bottom + 2 * min(wing - 760, round((height - 450) / .74))
    inset = site.inset_mm or draw("inset", 10, max(150, bottom // 24))
    gauge = bottom - 2 * (1140 + abs(offset) + inset)
    seats = tuple(np.linspace(-gauge / 2, gauge / 2, n).tolist())
    barriers = [0, 0]
    if draw("has_barrier", 0, 2):
        barriers[draw("edge", 0, 1)] = draw("barrier", 720, 1350)
    barriers = tuple(barriers)
    profile = "polyline" if site.stratum == "obstacle_duct" else "box"
    points, zones, obstacles = gen._profile(
        span, bottom, height, offset, web, profile, seats, barriers, draw)
    raw = custom_envelope.build_envelope(name, span / 1000, n, polyline=points, obstacles=obstacles)
    lo, hi = raw.accessible_region["rail_seat_interval_mm"]
    if not lo <= seats[0] < seats[-1] <= hi:
        raise ValueError("Survey has no admissible bearing strip")
    topology = dict(raw.topologies[0], name="uniform_warren", web_topology=("warren",) * 3)
    env = replace(raw, section_kind=profile, rail_seats_mm=seats,
                  topologies=(topology, *raw.topologies[1:]),
                  vehicle_placement_region={**raw.vehicle_placement_region, "rail_seats_mm": seats})
    contract = env.record()
    del contract["envelope_sha256"]
    env = replace(env, envelope_sha256=causal.sha256_canonical(contract))
    bridge = dsl.Bridge(span, bottom, height, offset, barriers, draw("slope", 8, 30) / 10,
                        draw("work", 220, 400), 800, site.wheel_kn or draw("wheel", 17, 22),
                        web, env.obstacles)
    supports = dsl.Rails(seats, 40 if n > 2 else 0, .4 if n > 2 else 0)
    load = site.load_kn or draw("load", 15, 19)
    base = dsl.StructuralGraph(name, bridge, supports, load, load, sway_bays=0)
    initial = custom_envelope.compile_initial_schemes(env, base)[0]
    case = _morph(gen.Case(initial, env, tuple(zones), site.attempt, {}), site.stratum)
    return replace(case, spec=SubgraphActionGrammar.compile(case.spec, BASELINE),
                   mesh=dict(stratum=site.stratum, engineering_release=False))


def geometry_id(env):
    """Ignore the survey name so renaming a copied envelope cannot hide overlap."""
    return causal.sha256_canonical([env.polyline, env.obstacles, env.rail_seats_mm])


def assert_disjoint(development, held_out):
    cases = (*development, *held_out)
    for label, values in (
        ("ID", [c.spec.name for c in cases]),
        ("span", [c.spec.bridge.span for c in cases]),
        ("envelope", [c.envelope.envelope_sha256 for c in cases]),
        ("geometry", [geometry_id(c.envelope) for c in cases]),
    ):
        if len(set(values)) != len(cases):
            raise causal.PrefixLeakageError(f"Repeated {label} across or within folds")
    for c in cases:
        env = c.envelope
        payload = env.record()
        seal = payload.pop("envelope_sha256")
        if (seal != causal.sha256_canonical(payload) or c.spec.name != env.name
                or c.spec.bridge.span != env.span_m * 1000 or c.spec.rails.positions != env.rail_seats_mm
                or env.engineering_release is not False or not c.spec.interface_lock):
            raise causal.PrefixLeakageError("Unbound survey or interface")


def cohort():
    development, held_out = tuple(map(survey, DEVELOPMENT)), tuple(map(survey, TEST))
    assert_disjoint(development, held_out)
    if (tuple(c.spec.name for c in held_out) != TEST_IDS
            or tuple(c.spec.name for c in development) != DEV_IDS
            or {c.mesh["stratum"] for c in held_out} != set(STRATA)
            or {c.envelope.rails for c in held_out} != {2, 3, 4}
            or any(not 26000 <= c.spec.bridge.span <= 46000 for c in held_out)):
        raise ValueError("Incomplete survey strata")
    return development, held_out
