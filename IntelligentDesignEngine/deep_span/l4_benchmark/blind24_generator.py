"""Cohort assignment, compile-only qualification and the pre-outcome seal.

No response, mass, clearance, clash or outcome enters stratification. The only
retry criterion is whether the stock builders can construct a connected mesh.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ...section_geometry_parser import parse_section
from .. import l4_causal as causal, l4_steering as steering
from ..l4_physics import custom_envelope as ce
from ..m1_physics import graph_dsl as dsl
from ..m2_core import mechanics as mech
from ..m3_blind import protocol
from .causal_adapter import SubgraphActionGrammar as Grammar, to_bridge_fingerprint

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUTPUT = ROOT / "docs" / "l4_wave3"
HISTORY = ROOT / "docs" / "l4_wave1" / "l4_a_custom_envelopes.json"
IDS = tuple(f"B{i:02}" for i in range(1, 25))
KINDS = ("box", "五肋T梁", "双箱阶梯底", "polyline")
ARMS = ("Strong_Rule", "NSGA_II", "Causal_Rule_Heuristic")
FUTURE = ("M_Causal", "M_Shuffled", "M_None", "SingleShot_LLM")
SEED = sha256(b"Blind24-L4|wave3|2.4|geometry-only|v1").hexdigest()
ORDER_SEED = int(SEED[:8], 16)
CAP = 12
TRIAL_SIZE = 6
VERSION = "Blind24-L4-v1"
STEERING = (
    ("stockout", "中途仓库 RHS_160x80x10 断货，换替代型材", "BLACKLIST_SECTION:"),
    ("site_obstacle", "右端塔下方新增电缆槽 180 mm 余量 60 mm", "OBSTACLE:"),
    ("lighter", "整机减重 8%，轻量化优先", "CONSTRAINT:mass_reduction_pct"),
    ("clearance_lock", "锁定登车接口，最小净空 >= 180 mm", "CONSTRAINT:min_clearance_mm"),
    ("weld_fixture", "焊接工装已定，锁定腹杆拓扑和门架斜撑，cost_fab_index <= 1.08",
     "CONSTRAINT:cost_fab_index"),
    ("wheel_limit", "轮压 <= 16 kN，安全优先", "CONSTRAINT:wheel_load_kn"),
    ("low_damping", "1%低阻尼下宽频峰值不超过 5.8，抗振优先", "CONSTRAINT:broadband_acc_1pct"),
    ("stiffness", "屈曲安全系数 >= 2.5，挠度比 <= 0.90", "CONSTRAINT:buckling_lambda"),
)


def compile_steering_directive(text):
    """The installed steering package calls the directive compiler 'instruction'."""
    compiler = getattr(steering, "compile_steering_directive", None) or steering.compile_steering_instruction
    return compiler(text, baseline_design_id="uniform_warren",
                    baseline_design={"interface_lock": True, "web_topology": "warren",
                                     "portal_stays": "none", "web_bracing": "RHS_50x80x5"})


def stress_orders():
    orders = []
    for i, (key, text, expected) in enumerate(STEERING):
        contract = compile_steering_directive(text)
        if (not contract.verify_seal() or contract.decision_status != steering.STATUS_READY
                or not any(s.startswith(expected) for s in contract.parsed_directives)):
            raise ValueError(f"Uncompiled steering directive {key}")
        orders.append(dict(order_id=f"S{i+1:02}", scenario=key, after_evaluation=3,
                           bridge_ids=IDS[i::8], contract=contract.to_dict(), engineering_release=False))
    return orders


def reference_spans():
    custom = json.loads(HISTORY.read_bytes())["envelopes"]
    if [c["name"][:3] for c in custom] != ["C01", "C02"] or len(protocol.FAMILIES) != 12:
        raise ValueError("Incomplete historical exclusion inventory")
    return {**{key: v["span_mm"] for key, v in protocol.FAMILIES.items()},
            **{v["name"][:3]: round(v["span_m"] * 1000) for v in custom}}


def generator_spec():
    return dict(version=VERSION, seed_sha256=SEED, ids=IDS, spans_mm=[15500, 48500],
                strata="24 disjoint 1375 mm bins, all 12 section x rail pairs per half",
                rails=[2, 3, 4], section_kinds=KINDS, excluded_span_mm=reference_spans(),
                qualification="first parseable, supported, connected initial mesh in each bin",
                stress_orders=STEERING, steering_scope="compiled only, reserved for future stress trials",
                evaluation=dict(trial_size=TRIAL_SIZE, physical_cap=CAP, seeds_shared=3,
                                rule_shared_moves=2, rule_final=1, evolutionary_offspring=3,
                                causal_transfer_per_order=1, selection="strict feasibility, violation, mass",
                                damping_pct=2, band_hz=[1.35, 3.30], max_acc=6.0, audit_pct=1,
                                max_stress_mpa=250, max_strength_util=0.90, deflection=1,
                                min_lambda=2.2, kg_screening=False, min_rail_kn=6, seat_kn=">0",
                                overturn_min=[1.5, 1.5, 1.25], structure_mm=150, truck_mm=">0",
                                zero_clash=True, dfm=True, fixed_interfaces=True),
                analysis=dict(cluster="bridge", orders="equal weight within bridge", seed=ORDER_SEED,
                              sign_flip="exact two-sided over all 2^24 signs", bootstrap=20000,
                              holm_scope="all six deterministic tests jointly, future tests separately",
                              primary="solved", secondary="selected mass in kg including failed attempts"),
                engineering_release=False)


def hypotheses():
    pairs = [(ARMS[2], ARMS[0]), (ARMS[2], ARMS[1]), (ARMS[0], ARMS[1])]
    later = [(FUTURE[0], b) for b in (*FUTURE[1:], *ARMS)]
    return [dict(contrast_id=f"{stage}{i+1}_{metric}", arm_a=a, arm_b=b,
                 direction="two_sided", metric=metric, family_group=group)
            for stage, comparisons in (("D", pairs), ("F", later))
            for group, metric in (("primary", "solved"), ("secondary", "mass_kg"))
            for i, (a, b) in enumerate(comparisons)]


def code_files():
    """Portable module names. Bind the policy and the actual local physics dependencies."""
    base = HERE.parent
    paths = {p.relative_to(base).as_posix(): p
             for directory in ("l4_benchmark", "l4_causal", "l4_physics", "l4_steering",
                               "m1_physics", "m1_governance", "m2_core", "elevation_v1")
             for p in (base / directory).glob("*.py")
             if directory != "elevation_v1" or p.stem in
             ("__init__", "headroom_reconfig", "mechanistic_diagnosis", "norm_compiler",
              "materials_and_joints")}
    for name in ("m3_blind/protocol", "m3_blind/screen", "m3_blind/t3_physics",
                 "unified/fast_solver", "unified/genome", "unified/loads_gb3811", "mfg/auto_envelope",
                 "mfg/walkability_gate", "step2_intel/bridge_suite_22", "step2_intel/native"):
        paths[name + ".py"] = base / (name + ".py")
    paths["section_geometry_parser.py"] = base.parent / "section_geometry_parser.py"
    paths["normative_hierarchy.py"] = base.parent / "normative_hierarchy.py"
    paths["material_and_norm_inventory"] = base.parent / "wave4b_knowledge_supplement.json"
    paths["material_and_norm_receipt"] = ROOT / "docs" / "wave4b_kb_evidence.json"
    paths["common_serialization"] = Path(mech.ac.__file__)
    paths["historical_custom_geometry"] = HISTORY
    return paths


def seal_preregistration(sealed_utc=None):
    return causal.seal_preregistration(
        spec_id="L4-C-deterministic-prep", protocol_version=VERSION,
        arrival_orders=causal.generate_counterbalanced_orders(IDS, seed=ORDER_SEED),
        arms=ARMS + FUTURE, hypothesis_family=hypotheses(),
        budget_cap_per_bridge=CAP, total_budget_cap=len(IDS) * CAP,
        code_files=code_files(), action_grammar=Grammar.to_dict(),
        bridge_generator_spec=generator_spec(), sealed_utc=sealed_utc,
    )


def verify_spec(spec, trials=None):
    from .continuation import ORIGINAL, verify_continuation
    if spec.preregistration_sha256 == ORIGINAL:
        return verify_continuation(spec, trials)
    audit = causal.verify_preregistration_integrity(
        spec, code_files=code_files(), action_grammar=Grammar.to_dict(),
        bridge_generator_spec=generator_spec(), trials=trials)
    if spec != seal_preregistration(spec.sealed_utc):
        raise causal.PreregistrationIntegrityError("Unexpected study plan or arrival order")
    return audit


def _draw(seed, tag, lo, hi):
    """Counter-based SHA-256 with rejection to avoid integer modulo bias."""
    n = hi - lo + 1
    i = 0
    while True:
        x = int.from_bytes(sha256(f"{seed}|{tag}|{i}".encode()).digest())
        if x < (1 << 256) // n * n:
            return lo + x % n
        i += 1


def _profile(span, b, h, offset, web, kind, seats, barriers, draw):
    """Explicit counterclockwise closing edge. All bearing strips are real soffit."""
    lo, hi = offset - b / 2, offset + b / 2
    left, right = offset - span / 2, offset + span / 2
    recesses = []
    if kind == KINDS[1]:
        # Divide the underside into exactly five ribs with the rails inside ribs.
        centers = list(seats)
        while len(centers) < 5:
            gap = int(np.argmax(np.diff(centers)))
            centers.insert(gap + 1, (centers[gap] + centers[gap + 1]) / 2)
        for u, v in zip(centers, centers[1:]):
            recesses.append((u + 0.23 * (v - u), v - 0.23 * (v - u), h - 450))
    if kind == KINDS[2]:
        # An odd support count requires an off-centre step to avoid the central seat.
        j = (len(seats) - 2) // 2
        u, v = seats[j:j + 2]
        recesses.append((u + 0.31 * (v - u), v - 0.31 * (v - u), draw("step", 720, 1100)))
    points, zones = [(lo, 0)], []
    for u, v, y in recesses:
        points.extend(((u, 0), (u, y), (v, y), (v, 0)))
        zones.extend(("soffit", "skip", "skip", "skip"))
    custom = kind == KINDS[3]
    skew = draw("skew", 60, 165) if custom else 0
    points.extend(((hi, 0), (offset + web / 2 - skew, h - 450),
                   (right, h - 250 - skew / 2), (right, h), (left, h),
                   (left, h - 250), (offset - web / 2, h - 450)))
    zones.extend(("soffit", "web", "wing_soffit", "skip", "skip", "skip", "wing_soffit", "web"))
    obstacles = []
    if custom:
        # A service duct hangs below the inclined wing, with a gap to the underside.
        x = (offset + web / 2 - skew + right) / 2
        y = h - 470
        depth = draw("duct", 105, 240)
        obstacles.append(((x - 145, y - depth), (x + 145, y - depth),
                          (x + 145, y), (x - 145, y)))
    for x, height in zip((left, right - 100), barriers):
        if height:
            obstacles.append(((x, h), (x + 100, h), (x + 100, h + height), (x, h + height)))
    return points, zones, obstacles


def _parse(env, zones):
    section = parse_section(dict(
        source_kind="vector", kind={"polyline": "custom", "box": "box",
                                     "五肋T梁": "t_beam", "双箱阶梯底": "twin_box"}[env.section_kind],
        unit="mm", soffit_y=0, rail_mid_x=0, rail_gauge_mm=env.rail_seats_mm[-1] * 2,
        walkway_to_soffit_mm=-dsl.h.FLOOR,
        contours=[dict(id=env.name, vertices=env.polyline, zones=zones)],
        obstacles=[dict(id=f"obstacle_{i}", vertices=p) for i, p in enumerate(env.obstacles)]))
    if not section.contours or not all(any(u + 135 <= x <= v - 135
                                            for u, v in section.bottom_segments_mm)
                                       for x in env.rail_seats_mm):
        raise ValueError(f"Missing bearing strip or rejected section {section.reasons}")
    return section


@dataclass(frozen=True)
class Case:
    spec: dsl.Level3Graph
    envelope: ce.Envelope
    zones: tuple
    attempt: int
    mesh: dict

    @property
    def engineering_release(self):
        return False

    def record(self):
        return dict(bridge_id=self.spec.name, envelope=self.envelope.record(),
                    closed_polyline_mm=(*self.envelope.polyline, self.envelope.polyline[0]),
                    section_edge_zones=self.zones, initial_scheme=asdict(self.spec),
                    regime=to_bridge_fingerprint(self.spec, self.envelope).to_dict(),
                    geometry_attempt=self.attempt, mesh=self.mesh, engineering_release=False)


def prepare(case, spec):
    """Build the actual reference prisms and mesh with private function bindings.

    A generic envelope's rectangular placeholder cannot represent recesses.
    Preserve edge zones, exact seats and barriers in the stock stair builder.
    Obstacles already seen by the stair builder must be added exactly once.
    """
    env = case.envelope
    if (spec.bridge != case.spec.bridge or spec.name != env.name
            or spec.rails.positions != env.rail_seats_mm or not spec.interface_lock):
        raise ValueError("Changed site or boarding interface")
    section = _parse(env, case.zones)
    h = dsl.h
    site = SimpleNamespace(FLOOR=h.FLOOR, layout=h.layout,
                           ae=SimpleNamespace(inferred_section=lambda _: section, underside=h.ae.underside))
    layout = h.bind(dsl.layout, h=site)

    def locked(graph, f):
        result = layout(replace(graph, bridge=replace(graph.bridge, obstacles=())), f)
        if causal.sha256_canonical(result["contours"]) != causal.sha256_canonical(
                [env.polyline, *env.obstacles]):
            raise ValueError("Reference contour mismatch")
        return result

    fabricate = h.bind(dsl.fabricate, layout=locked)
    build = h.bind(mech.prepare, dsl=SimpleNamespace(fabricate=fabricate))
    data = build(spec)
    if len([p for p in data[1]["parts"] if p["group"].startswith("11") and p.get("kind") != "duct hanger"]) != 1 + len(env.obstacles):
        raise ValueError("Missing obstacle prism")
    return data


def _case(index, attempt, seed=SEED):
    name = IDS[index]
    lo = 15500 + index * 1375
    key = f"{seed}|{name}|{attempt}"
    def draw(tag, low, high):
        return _draw(key, tag, low, high)

    span = 15500 if index == 0 else 48500 if index == 23 else draw("span", lo, lo + 1374)
    if span in reference_spans().values():
        raise ValueError("Historical geometry")
    block, pos = divmod(index, 4)
    kind = KINDS[(pos + _draw(seed, f"rotate{block}", 0, 3)) % 4]
    rails = 2 + block % 3
    h = round(2480 + 0.061 * (span - 15500)) + draw("height", -140, 155)
    wing = round(3910 + 0.139 * (span - 15500)) + draw("wing", -130, 200)
    b = span - 2 * wing
    offset = draw("offset", 45, min(750, b // 53)) * (-1 if (index + block) % 2 else 1)
    web = b + 2 * min(wing - 760, round((h - 450) / 0.74))
    gauge = b - 2 * (1140 + abs(offset) + draw("inset", 10, max(150, b // 24)))
    seats = tuple(np.linspace(-gauge / 2, gauge / 2, rails).tolist())
    barriers = (draw("L", 720, 1500) if pos == 1 else 0,
                draw("R", 650, 1650) if pos >= 2 else 0)
    points, zones, obstacles = _profile(span, b, h, offset, web, kind, seats, barriers, draw)
    raw = ce.build_envelope(name, span / 1000, rails, polyline=points, obstacles=obstacles)
    u, v = raw.accessible_region["rail_seat_interval_mm"]
    if not u <= seats[0] < seats[-1] <= v:
        raise ValueError("Rail outside locked interval")
    # The stock compiler lowers its first menu entry to a Warren web.
    topology = dict(raw.topologies[0], name="uniform_warren", web_topology=("warren",) * 3)
    env = replace(raw, section_kind=kind, rail_seats_mm=seats,
                  topologies=(topology, *raw.topologies[1:]),
                  vehicle_placement_region={**raw.vehicle_placement_region, "rail_seats_mm": seats})
    contract = env.record()
    del contract["envelope_sha256"]
    env = replace(env, envelope_sha256=causal.sha256_canonical(contract))
    bridge = dsl.Bridge(span, b, h, offset, barriers, draw("slope", 7, 32) / 10,
                        draw("work", 200, 425), 800, draw("wheel", 17, 22), web, env.obstacles)
    supports = dsl.Rails(seats, 40 if rails > 2 else 0, 0.4 if rails > 2 else 0)
    load = draw("load", 15, 19)
    base = dsl.StructuralGraph(name, bridge, supports, load, load, sway_bays=0)
    if (block + pos) % 2:
        base = dsl.rewrite_zone_material_and_joints(base, "deck_walkway", "6082-T6")[0]
    spec = ce.compile_initial_schemes(env, base)[0]
    return Case(spec, env, tuple(zones), attempt, {})


def generate_blind24(spec):
    """Verify the plan first. Never evaluate a baseline while choosing sites."""
    verify_spec(spec)
    cohort = []
    for index, name in enumerate(IDS):
        for attempt in range(1, 65):
            try:
                case = _case(index, attempt)
                data = prepare(case, case.spec)
            except (ValueError, AssertionError, StopIteration, IndexError) as exc:
                if attempt == 64:
                    raise ValueError(f"{name} did not compile") from exc
                continue
            mesh = dict(nodes=len(data[3]["nodes"]), beams=len(data[3]["beams"]),
                        rigid_links=len(data[3]["rigid"]), physics_sha256=data[4],
                        initial_mesh_compiled=True, engineering_release=False)
            cohort.append(replace(case, mesh=mesh))
            break
    spans = {c.spec.bridge.span for c in cohort}
    if len(spans) != 24 or spans.intersection(reference_spans().values()):
        raise ValueError("Duplicate or historical bridge")
    return tuple(cohort)
