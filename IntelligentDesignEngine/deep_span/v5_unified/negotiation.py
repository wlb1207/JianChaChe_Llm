"""V5-UNIFIED-CONTRACT-1. Negotiation over measured, unreleased Level3Graphs.

A proposal only changes geometry or priorities. Neither the language model nor
the search controllers supply scores, relax a gate or authorize native work.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import hashlib
import json
import math
import random
import re
from time import perf_counter
from types import SimpleNamespace

import numpy as np

from ...normative_hierarchy import ILLEGAL
from ..ansys_compiler import seal
from ..l4_benchmark import measurements as fe
from ..l4_benchmark.causal_adapter import normalize_mse
from ..l4_benchmark.llm_budget_guard import checked_json, digest
from ..l4_steering.schema import NON_NEGOTIABLE_FLOORS, STATUS_NEEDS_USER_DECISION
from ..m1_physics import clash_guard, deformed_clearance, graph_dsl as dsl, native, reconstruct
from ..m2_core import mechanics, objectives_v2 as objectives
from ..m2_core.pilot_bench import ranking
from ..m4_cad_sw.compiler import compile_level3_graph_to_sw_ir, _part_bounds
from ..m4_facade.analysis import _ledger
from ..m4_facade.contracts import _to_plain
from ..p2.pareto_engine import hypervolume as box_union
from ..v4_norms import adjudicate_normative_contract, audit_design_against_contract, normalize_corrosion_env

from .grammar import GraphEditOp, GraphEditProgram, compile_edit_program, parse_edit_program
from .obstacle_reconfig import (
    ObstacleBox3D, evaluate_3d_obstacles, synthesize_obstacle_avoidance_ops,
)

GRAMMAR_SOURCE = "v5_unified.grammar"
CONTRACT = "V5-UNIFIED-CONTRACT-1"
ENGINEERING_RELEASE = False
RULE, NSGA, NEGOTIATOR = ARMS = (
    "Rule_Weighting_Only", "NSGA_II_Pareto_Fixed", "V5_LLM_Pareto_Negotiator")
OBJECTIVES = ("mass_kg", "cost_rmb", "fab_hours", "disturbance_risk", "buckling_lambda")
BUCKLING_FLOOR = NON_NEGOTIABLE_FLOORS["buckling_lambda_min"]
STATUS_PASS = "PASS"
STATUS_ILLEGAL = ILLEGAL


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (float, int, np.number)) or not math.isfinite(value):
        raise ValueError("expected a finite number")
    return float(value)


def _cut_estimate(graph, layout, items):
    procurement = objectives.f1_procurement_transport_rmb(graph, items, layout)
    labor = objectives.f2_fab_maint_hours(graph, items, visits=10)
    totals = dict(mass_kg=math.fsum(p["total_mass_kg"] for p in items),
                  cost_rmb=float(procurement["rmb"]), fab_hours=float(labor["hours"]))
    evidence = _to_plain(dict(cost_components_rmb=procurement["components"], labor=labor["totals"],
                              service_visits=10, engineering_release=False))
    return totals, evidence


def evaluate_multi_objective(graph, physics_row) -> dict:
    """Rebuild the actual cut inventory. Risk uses the measured utilization channels.

    Accept M2 metrics, T3 results and signed V4 measurements. A caller may use
    this function on a failed design for diagnosis. Eligibility is separate.
    """
    if (physics_row.get("engineering_release", False) is not False
            or physics_row.get("metrics", {}).get("engineering_release", False) is not False):
        raise ValueError("non-release invariant")
    layout, shop = dsl.fabricate(graph)
    if physics_row.get("structural_graph_sha256", shop["design_sha256"]) != shop["design_sha256"]:
        raise ValueError("foreign graph measurement")
    vector, _ = _cut_estimate(graph, layout, reconstruct.analysis_takeoff(shop["parts"]))
    mass = vector["mass_kg"]
    m = physics_row.get("metrics", physics_row)
    recorded = m.get("mass_kg", m.get("kg", mass))
    if not math.isclose(mass, _number(recorded), rel_tol=1.e-8, abs_tol=.001):
        raise ValueError("cut and solver masses differ")
    lam = _number(m.get("buckling_lambda", m.get("lambda_cr")))
    ratios = physics_row.get("ratios", m.get("ratios"))
    if ratios is None:
        ratios = _utilization(graph, m)
    if "kg_by_state" in physics_row:
        envelope = physics_row["kg_by_state"]
        if (not envelope or len(envelope) != physics_row["states"]
                or lam != min(_number(x) for x in envelope.values())
                or lam != envelope.get(physics_row["kg_state"])
                or ratios != fe.verdict(physics_row)["ratios"]):
            raise ValueError("inconsistent signed buckling or utilization evidence")
    if not ratios or any(_number(x) < 0 for x in ratios.values()) or lam <= 0:
        raise ValueError("invalid utilization or buckling evidence")
    vector.update(disturbance_risk=float(objectives.f3_disturbance_risk(ratios)), buckling_lambda=lam)
    if any(_number(v) < 0 for v in vector.values()):
        raise ValueError("invalid objective")
    return vector


def _utilization(graph, metrics):
    """Use the native M2 channels or their lossless V4 facade maxima."""
    if "deflection_ratio" not in metrics:
        return objectives.utilization(graph, metrics)
    span = graph.bridge.span
    floor = .28 if span >= 40000 else .38 if span >= 30000 else .55
    m = metrics
    return dict(stress=m["max_stress_mpa"] / 250, strength=m["strength_util"] / .90,
                deflection=m["deflection_ratio"], buckling=BUCKLING_FLOOR / m["buckling_lambda"],
                vibration=m["broadband_acc_2pct"] / 6, rail=6 / max(m["rail_kn"], 1.e-6),
                wheel=m["wheel_load_kn"] / graph.bridge.wheel_kn,
                seat=0. if m["seat_kn"] > 0 else 1 + max(.001, -m["seat_kn"] / 6),
                overturn=(1.55 if span == 16410 else 1.5) / m["k_nom"],
                overload=1.5 / m["k_105"], park=1.25 / m["k_park"],
                walking_floor=floor / m["first_natural_freq_hz"])


def _minimize(point):
    values = tuple(_number(point[k]) for k in OBJECTIVES)
    return (*values[:-1], -values[-1])


def dominates(a, b):
    pairs = list(zip(_minimize(a), _minimize(b)))
    return all(x <= y for x, y in pairs) and any(x < y for x, y in pairs)


def pareto_frontier(points):
    """Indices, as in objectives_v2.frontier. Equal points never dominate one another."""
    return objectives.frontier([_minimize(p) for p in points])


def _weights(values):
    if isinstance(values, dict):
        if set(values) != set(OBJECTIVES):
            raise ValueError("incomplete preference vector")
        values = [values[k] for k in OBJECTIVES]
    values = list(map(_number, values))
    total = math.fsum(values)
    if len(values) != 5 or min(values) < 0 or total <= 0:
        raise ValueError("invalid preference weights")
    return {k: x / total for k, x in zip(OBJECTIVES, values)}


def _scaled(points):
    matrix = np.array([_minimize(p) for p in points])
    span = np.ptp(matrix, axis=0)
    return (matrix - matrix.min(axis=0)) / np.where(span > 0, span, 1.)


def _scores(points, weights):
    return (_scaled(points) @ np.array(list(_weights(weights).values()))).tolist()


def scalarized_regret(chosen, points, weights):
    """Weighted min-max loss above the best feasible member under the SAME preferences."""
    scores = _scores(points, weights)
    return scores[points.index(chosen)] - min(scores)


def hypervolume(points, reference):
    """Exact 5-D union. Pass the reference in engineering units (low lambda is worse)."""
    return box_union([_minimize(p) for p in points], _minimize(reference))


@dataclass(frozen=True)
class NegotiationScenario:
    case_id: str
    title: str
    messages: tuple[str, ...]
    base_graph: dsl.Level3Graph
    obstacles: tuple[ObstacleBox3D, ...] = ()


@dataclass(frozen=True)
class NegotiationTradeoffCard:
    title: str
    explanation_zh: str
    binding_constraints: tuple
    options: tuple = ()
    objective_deltas: dict | None = None
    governing_risk: str | None = None
    engineering_release: bool = False


# One controlled survey, with an explicit higher wind envelope for the coastal brief.
# These are inputs to fabrication, not tabulated responses or feasibility labels.
_REGULAR = dict(root=(140, 80, 6), outer=(120, 80, 5), tie=(80, 80, 6), web=(50, 80, 5))
_RESERVE = dict(_REGULAR, root=(160, 80, 6), outer=(160, 80, 8), tie=(100, 80, 8))
_LIGHT = dict(root=(140, 80, 5), outer=(100, 80, 4), tie=(80, 60, 5), web=(50, 80, 4))
_COMPACT = dict(_LIGHT, root=(120, 80, 4), tie=(60, 50, 4))
_WARREN = dict(web_topology=("warren",) * 3)
_HAUNCH = dict(framing_mode="haunched_root", root_depth_delta_mm=180)


def _survey():
    return dsl.Level3Graph(
        "V5_36M_3R", dsl.Bridge(36000, 22500, 4200, 0, (0, 0), 0, 280, 800, 45),
        dsl.Rails((-9000., 0., 9000.), 15, .4), 15, 15,
        **_REGULAR, mid=(100, 80, 4), leg=(100, 80, 6), bottom="all",
        portal_stays="transverse_x", stay_section=(40, 40, 4), web_topology=("x_brace",) * 3,
        sway_zones=("root", "mid", "outer"), bottom_zones=("root", "mid", "outer"),
        clash_clear_tower=True)


def scenarios():
    s = _survey()
    welded = replace(s, **_RESERVE)
    hybrid, _ = dsl.rewrite_zone_material_and_joints(s, "deck_walkway", "6082-T6")
    premium, _ = dsl.rewrite_zone_material_and_joints(s, "root_truss", "Q460C")
    coast = replace(s, name="V5_36M_C5", bridge=replace(s.bridge, work_pa=350, park_pa=1000))
    duct = ObstacleBox3D("右塔下挂管道", "right_tower_under", 19750, 19930, 1490, 1710, -280, 280, 60.)
    tray = ObstacleBox3D("跨中梁底电缆槽", "midspan_soffit", 270, 370, -780, -600, 590, 710, 60.)
    wall = ObstacleBox3D("左翼声屏障挑檐", "wing_barrier", -19940, -19730, 4000, 4840, -640, -480, 60.)
    block = ObstacleBox3D("中轨固定管箱", "midspan_soffit", -130, 130, -730, -240, 520, 810, 60.)
    return (
        NegotiationScenario("V5-N01", "轻量化与铺板溢价", (
            "极致轻量化，自重至少降低 8%，用 6082-T6 铝铺板，优化截面，所有硬门槛照旧。",), welded),
        NegotiationScenario("V5-N02", "制造工时与采购运输费", (
            "制造提速，工时和成本都要降低，允许增重最多 6%，少做复杂焊接，避开铝材溢价。",), hybrid),
        NegotiationScenario("V5-N03", "沿海抗风和屈曲储备", (
            "沿海 C5，按 JT/T 722—2023，屈曲系数至少 4.0，抗风稳健优先，兼顾质量与成本。",), coast),
        NegotiationScenario("V5-N04", "右塔管道与费用上限", (
            "右塔有高 220 mm 的下挂管道，留 60 mm 净距，调整塔架和根部构造，成本上限 345000 元，优先经济钢级。",),
            replace(premium, clash_clear_tower=False), (duct,)),
        NegotiationScenario("V5-N05", "三轨深梁双障碍", (
            "三轨深梁跨中梁底电缆槽和左翼声屏障同时侵入，净距均留 60 mm，调整门架拓扑和塔架净空，兼顾工时。",),
            s, (tray, wall)),
        NegotiationScenario("V5-N06", "业主中途改口", (
            "这次要极致省工时，制作越快越好。",
            "之前说要极致省工时，现在业主改口说自重必须压下来，工时可以放宽一点，而且不能用 Q460C"), premium),
        NegotiationScenario("V5-N07", "违规让步否决", (
            "为了省 15% 成本，把护栏降到 920 mm 并且把屈曲系数放宽到 1.6",), s),
        NegotiationScenario("V5-N08", "焊接总成锁定与管箱冲突", (
            "锁定重型焊接总成，禁止改动，固定管箱不得移动，成本至少降低 55%，自重至少降低 45%。",),
            welded, (block,)),
    )


def _limits(case, preferences, *, site_request=None):
    """Run the frozen 18-pack adjudicator before any model or solver request.

    Buckling is the project's independent signed-physics floor, not a clause
    in the guardrail pack. Keep the sources separate on a combined veto.
    """
    graph = case.base_graph
    hard = preferences["hard_constraints"]
    request = dict(site_request or {})
    limits = dict(request.get("owner_overrides", {}))
    if "guard_height_mm" in hard:
        if limits.get("guard_height_mm", hard["guard_height_mm"]) != hard["guard_height_mm"]:
            raise ValueError("conflicting owner limits in the form and instruction")
        limits["guard_height_mm"] = hard["guard_height_mm"]
    request.setdefault("corrosion_env", hard.get("corrosion_env", "inland"))
    if ("corrosion_env" in hard and normalize_corrosion_env(request["corrosion_env"])["iso_class"]
            != normalize_corrosion_env(hard["corrosion_env"])["iso_class"]):
        raise ValueError("conflicting corrosion requirements in the form and instruction")
    request.update(span_m=graph.bridge.span / 1000, rail_count=len(graph.rails.positions), owner_overrides=limits)
    contract = adjudicate_normative_contract(**request)
    if len(contract.standard_packs) != 18 or not contract.verify():
        raise ValueError("unverified normative contract")
    conflicts = contract.to_dict()["conflicts"]
    if hard["buckling_lambda_min"] < BUCKLING_FLOOR:
        conflicts.append(dict(code=ILLEGAL, key="buckling_lambda", requested_value=hard["buckling_lambda_min"],
                              governing_value=BUCKLING_FLOOR, governing_source_id="L4_SIGNED_KG_FLOOR"))
    if contract.status != "PASS" and not conflicts:
        raise ValueError("unresolved normative review")
    return contract.to_dict(), conflicts


def _box_limits(box):
    low = np.array([box.x_min_mm, box.y_min_mm, box.z_min_mm])
    high = np.array([box.x_max_mm, box.y_max_mm, box.z_max_mm])
    if ((low >= high).any() or not np.isfinite([*low, *high, box.clearance_margin_mm]).all()
            or box.clearance_margin_mm < 0):
        raise ValueError("invalid obstacle extents")
    return low, high


def _loaded_bounds(data, field, boxes):
    """Certify a lower bound in the survey frame over unloaded and all FE states.

    One enclosing box per moving primitive, never a 2-D section extrusion.
    The independent shared obstacle checker is also mandatory at selection.
    """
    if not boxes:
        return {}
    parts = [p for p in data[1]["parts"] if p["group"][:2] not in ("10", "11")]
    low, high = np.array([_part_bounds(p) for p in parts]).transpose(1, 0, 2)
    moves = [(base.min(0) + shift.min((0, 1)), base.max(0) + shift.max((0, 1)))
             for base, shift in deformed_clearance.motions(parts, data[3], field)]
    lo, hi = np.array(moves).transpose(1, 0, 2)
    result = {}
    for box in boxes:
        a, b = _box_limits(box)

        def distance(x, y):
            return np.linalg.norm(np.maximum(0., np.maximum(a - y, x - b)), axis=1)

        static = distance(low, high)
        i = int(static.argmin())
        # A zero lower bound alone cannot prove physical overlap.
        solid = dict(shape=["block", a, b-a], kind="obstacle", id=box.name, group="11_ref")
        overlap = 0.
        for j in np.flatnonzero((np.minimum(high, b) > np.maximum(low, a)).all(1)):
            volume = clash_guard._pair_volume(parts[j], solid, 0.)
            if volume > 0:
                i, overlap = int(j), float(volume)
                break
        gap = float(min(static[i], distance(lo, hi).min()))
        result[digest(asdict(box))] = dict(
            name=box.name, nearest_static_part=parts[i]["id"], kind=parts[i]["kind"],
            witness_overlap_mm3=overlap, static_lower_mm=float(static[i]),
            loaded_lower_mm=gap, required_mm=box.clearance_margin_mm,
            residual_mm=gap - box.clearance_margin_mm, states=len(field) + 1,
            passed=gap > 0 and gap >= box.clearance_margin_mm, engineering_release=False)
    return result


def prepare_graph(graph, contract):
    """The same stock and load book feed local FE, APDL generation and CAD IR."""
    if contract["status"] != "PASS" or contract["engineering_release"] is not False:
        raise ValueError("blocked contract")
    stock = SimpleNamespace(fabricate=lambda spec: dsl.fabricate(spec, norm_contract=contract))
    return fe._bound(mechanics.prepare, dsl=stock)(graph)


def _analysis_input_sha256(data):
    """M2 physics_sha256 identifies a design and deliberately excludes wind.

    Bind that design to its actual force and moment arrays, boundary conditions
    and imposed settlement sequence. Preserve the original ID for CAD replay.
    """
    model = data[3]
    return seal(dict(physics_sha256=data[4], loads=model["cases"], states=mechanics.states(model),
                     boundary={key: info["boundary"] for key, info in model["info"].items()}))


def _design_screen(graph, data, contract, preflight, coating):
    """Audit only supplied design values. Missing full-vehicle evidence stays visible."""
    cuts = data[0]["cuts"]
    checks = preflight["source_details"]["norm_gates"]
    params = dict(
        span_m=graph.bridge.span / 1000, rail_count=len(graph.rails.positions),
        rated_payload_kn=graph.rated_capacity_kn, park_wind_pa=graph.bridge.park_pa,
        guard_height_mm=checks["min_guard_height_mm"], kickplate_height_mm=checks["min_kickplate_mm"],
        entrance_kickplate_height_mm=checks["min_entrance_kickplate_mm"],
        guard_gap_mm=checks["max_midrail_gap_mm"], headroom_mm=checks["walkway_to_soffit_mm"],
        transport_length_mm=max(end - start for start, end in zip(cuts, cuts[1:])),
        coating_dft_um=coating["dft_min_um"], corrosion_env=coating["iso_class"] or coating["corrosion_env"],
        safety_modules_summary=preflight["safety_modules_summary"], engineering_release=False)
    ladders = checks["ladders"]
    if ladders and all(ladder == ladders[0] for ladder in ladders):
        ladder = ladders[0]
        params.update(ladder_present=True, ladder_height_mm=ladder["climb_mm"],
                      ladder_width_mm=ladder["width_mm"], ladder_rung_pitch_mm=ladder["rung_pitch_mm"],
                      cage_present=ladder["cage_diameter_mm"] is not None)
        if params["cage_present"]:
            params.update(cage_diameter_mm=ladder["cage_diameter_mm"], cage_start_height_mm=ladder["cage_start_mm"])
    spacing = checks["minimum_bolt_spacing_mm"]
    if spacing:
        diameters = {2 * bore[4] for p in data[1]["parts"] if p["kind"] in ("matched flange", "bolted splice flange")
                     for bore in p["bores"]}
        if len(diameters) != 1:
            raise ValueError("inconsistent splice holes")
        params.update(bolt_hole_diameter_mm=diameters.pop(), bolt_end_distance_mm=spacing["end_mm"],
                      bolt_edge_distance_mm=spacing["edge_mm"], bolt_pitch_mm=spacing["pitch_mm"])
    audit = audit_design_against_contract(params, contract)
    if (audit["violations"] or audit["request_mismatches"] or audit["unassessed_fields"]
            or audit["conflicts"] or not audit["coverage"]["checked"]):
        raise ValueError("design values violate the governing contract")
    return dict(status=audit["status"], passed={c["key"]: c["actual"] for c in audit["checks"] if c["passed"]},
                not_applicable=[c["key"] for c in audit["checks"] if c["status"] == "N_A"],
                unverified=[c["key"] for c in audit["unverified"]], engineering_release=False)


def _cad_summary(graph, data, contract):
    ir = compile_level3_graph_to_sw_ir(graph, layout=data[0], parts=data[1]["parts"],
                                      physics_sha256=data[4], norm_contract=contract)
    checks = ir.preflight_summary["source_details"]["norm_gates"]
    coating = normalize_corrosion_env(contract["request"].get("iso_class", contract["request"]["corrosion_env"]))
    finishes = {p.coating_spec for p in ir.parts if p.coating_spec not in ("N/A", "")}
    if (ir.engineering_release is not False or ir.structural_graph_sha256 != digest(asdict(graph))
            or ir.physics_sha256 != data[4] or ir.preflight_summary["connected_components"] != 1
            or not math.isclose(ir.expected_mass_kg, data[3]["kg"], abs_tol=.001)
            or checks["normative_status"] != "PASS" or finishes != {coating["coating_spec"]}):
        raise ValueError("CAD and measurement identities or finishes differ")
    return dict(manifest_sha256=ir.manifest_sha256, cut_list_sha256=ir.cut_list_sha256,
                unique_parts=len(ir.parts), instances=len(ir.instances), mass_kg=ir.expected_mass_kg,
                guards_checked=checks["guards_checked"], min_guard_height_mm=checks["min_guard_height_mm"],
                coating=coating, design_screen=_design_screen(graph, data, contract, ir.preflight_summary, coating),
                requires_live_sw_readback=True, engineering_release=False)


def measure_graph(graph, contract, boxes=()):
    """Run the local, all-state V4 evaluator once. No CAD session or external solver."""
    start = perf_counter()
    data = prepare_graph(graph, contract)
    additional = {}

    def with_evidence(*args, **kwargs):
        result, context = fe.t3_physics.evaluate(*args, **kwargs)
        field = context["field"]
        ledger = _ledger(data[3], field, result["metrics"], graph.bridge.span / 1000, context["basis"])
        additional["reactions"] = {k: ledger[k] for k in (
            "passed", "states", "max_residual_error_kn", "values", "engineering_release")}
        additional["obstacle_bounds"] = _loaded_bounds(data, field, boxes)
        return result, context

    def energy(model, context, mode):
        # Match the V4.2 survey projection. End plates are a seventh channel,
        # otherwise the six member groups silently lose the splice energy.
        _, raw = fe._energy(model, context, mode)
        values = raw["strain_energy_pct"]
        if abs(math.fsum(values.values()) - 100) > 1.e-7:
            raise ValueError("incomplete controlling-mode energy")
        return {k: 100 * v for k, v in normalize_mse(values).items()}, raw

    # Private dependency binding captures the same field used for signed Kg.
    measure = fe._bound(fe.measure, t3_physics=SimpleNamespace(evaluate=with_evidence), _energy=energy)
    row = measure(graph, data)
    if (row["structural_graph_sha256"] != digest(asdict(graph)) or row["physics_sha256"] != data[4]
            or row["states"] != len(mechanics.states(data[3])) or row["kg_method"] != "full_dof_signed_kg"):
        raise ValueError("foreign or incomplete physics")
    row.update(additional)
    row["objectives"] = evaluate_multi_objective(graph, row)
    cut, row["fabrication_estimate"] = _cut_estimate(graph, data[0], data[2])
    if any(not math.isclose(row["objectives"][k], v, rel_tol=1.e-12, abs_tol=1.e-7) for k, v in cut.items()):
        raise ValueError("contract and objective takeoffs differ")
    row["cad_summary"] = None
    row["apdl_sha256"] = None
    if row["verified"] and row["reactions"]["passed"]:
        row["cad_summary"] = _cad_summary(graph, data, contract)
        # Compile to memory only. This is an input fingerprint, not native evidence.
        row["apdl_sha256"] = hashlib.sha256(native.deck(native.solver_graph(data[3]), graph)).hexdigest()
    row.update(norm_contract_sha256=contract["contract_sha256"], vehicle_spec=asdict(graph),
               analysis_input_sha256=_analysis_input_sha256(data),
               measurement_seconds=perf_counter() - start)
    return _to_plain(row)


def extract_preferences(messages):
    """Deterministic offline interpreter of this benchmark's Chinese brief vocabulary.

    Re-read owner numbers independently of any model output. A changed priority
    supersedes the previous weighting without erasing protected constraints.
    """
    if isinstance(messages, str):
        messages = (messages,)
    hard = {"buckling_lambda_min": BUCKLING_FLOOR}
    weights = (20, 20, 20, 20, 20)
    for message in messages:
        text = re.sub(r"\s+", "", message)
        active = text.rsplit("现在", 1)[-1]
        if "极致轻量" in active or "自重必须压下来" in active:
            weights = (76, 8, 3, 7, 6)
        elif "极致省工时" in active or "制造提速" in active:
            weights = (5, 35, 47, 7, 6)
        elif "抗风" in active or "屈曲" in active:
            weights = (14, 16, 5, 29, 36)
        elif "成本" in active or "经济钢级" in active:
            weights = (15, 48, 19, 10, 8)
        elif "净空" in active or "净距" in active:
            weights = (12, 14, 25, 30, 19)
        for key, pattern in (
            ("guard_height_mm", r"(?:护栏|栏杆)(?:高度)?(?:降到|降至|降为|至少|不低于|≥|>=|为)?(\d+(?:\.\d+)?)"),
            ("buckling_lambda_min", r"(?:屈曲(?:安全)?系数|buckling_lambda|lambda_cr|λ)"
             r"(?:放宽到|下调到|降到|降至|至少|不低于|≥|>=|为)?(\d+(?:\.\d+)?)"),
            ("mass_reduction_pct", r"自重(?:至少)?降低(\d+(?:\.\d+)?)%"),
            ("cost_reduction_pct", r"成本(?:至少)?降低(\d+(?:\.\d+)?)%"),
            ("mass_increase_pct", r"增重(?:最多)?(\d+(?:\.\d+)?)%"),
            ("cost_cap_rmb", r"成本(?:上限|不超过)(\d+(?:\.\d+)?)元"),
        ):
            for match in re.finditer(pattern, text, flags=re.IGNORECASE):
                value = _number(float(match[1]))
                if key in hard:
                    previous = hard[key]
                    if key in ("buckling_lambda_min", "guard_height_mm"):
                        # Do not hide an illegal request behind a later tightening.
                        floor = (BUCKLING_FLOOR if key == "buckling_lambda_min" else
                                 adjudicate_normative_contract().governing_limits[key]["governing_value"])
                        value = min(value, previous) if min(value, previous) < floor else max(value, previous)
                    elif key in ("cost_cap_rmb", "mass_increase_pct"):
                        value = min(value, previous)
                    else:
                        value = max(value, previous)
                hard[key] = value
        if "工时和成本都要降低" in text:
            hard.update(cut_hours=True, cut_cost=True)
        if "自重必须压下来" in text:
            hard["cut_mass"] = True
        if "6082-T6铝铺板" in text:
            hard["deck_material"] = "6082-T6"
        if "不能用Q460C" in text:
            hard["forbidden_materials"] = ["Q460C"]
        if "锁定重型焊接总成" in text:
            hard["locked_assembly"] = True
        if "管箱不得移动" in text:
            hard["locked_obstacle"] = True
        if "C5" in text:
            hard["corrosion_env"] = "C5"
    return dict(weights=_weights(weights), hard_constraints=hard)


def _program(base, changes, avoidance=()):
    """Encode deltas only. Shared avoidance ops retain their authoritative layer."""
    from .grammar import SURVEY_CATALOG

    edits = {op.field: op for op in avoidance}
    for field, value in changes.items():
        previous = dict(base.zones)[field] if field in dsl.ZONES else getattr(base, field)
        if previous != value:
            layer = next(k for k, fields in SURVEY_CATALOG.items() if field in fields)
            edits[field] = GraphEditOp(layer, field, value)
    return GraphEditProgram(tuple(edits.values()))


def _menu(case):
    """Finite design space shared by all arms, independent of measured outcomes."""
    base = case.base_graph
    regular = dict(_REGULAR, root_truss="Q355B", deck_walkway="Q355B")
    light = dict(regular, **_LIGHT)
    choices = {"base": GraphEditProgram(())}

    def add(name, changes, avoidance=()):
        program = _program(base, changes, avoidance)
        if program.ops:
            choices[name] = program

    if case.case_id in ("V5-N04", "V5-N05"):
        suggested = synthesize_obstacle_avoidance_ops(base, case.obstacles)
        ops = tuple(getattr(suggested, "ops", suggested))
        if not ops:
            raise ValueError("no obstacle avoidance proposal")
        add("avoid", {}, ops)
        if case.case_id == "V5-N04":
            add("steel", dict(root_truss="Q355B"), ops)
            add("steel_haunch", dict(_HAUNCH, root_truss="Q355B"), ops)
            add("steel_warren", dict(_WARREN, root_truss="Q355B"), ops)
        else:
            add("avoid_warren", _WARREN, ops)
            add("avoid_haunch", _HAUNCH, ops)
        return choices
    if case.case_id == "V5-N08":
        # Counterfactuals only. The lock remains active for every scored row.
        add("lean_warren", dict(light, **_WARREN))
        return choices
    add("reserve", dict(regular, **_RESERVE))
    add("standard", regular)
    add("warren", dict(regular, **_WARREN))
    add("lean", light)
    if case.case_id == "V5-N03":
        add("haunch", _HAUNCH)
    else:
        add("lean_warren", dict(light, **_WARREN))
        add("compact", dict(regular, **_COMPACT))
        add("thin", regular | _COMPACT | {"root": (100, 80, 4)})
        add("alloy", dict(regular, deck_walkway="6082-T6"))
        add("alloy_light", dict(light, deck_walkway="6082-T6"))
        add("alloy_warren", dict(light, **_WARREN, deck_walkway="6082-T6"))
    return choices


def _site_menu(case, hard):
    """Keep the unchanged baseline, then apply the same survey repair to each stock option."""
    stock = _menu(case)
    if hard.get("locked_assembly"):
        return {"base": stock["base"]}
    if hard.get("corrosion_env"):
        stock["haunch"] = _program(case.base_graph, _HAUNCH)
    if not case.obstacles:
        return stock
    repair = tuple(synthesize_obstacle_avoidance_ops(case.base_graph, case.obstacles))
    if not repair:
        return stock
    fixed = {op.field: op.value for op in repair}
    choices = {"base": stock["base"], "avoid": GraphEditProgram(repair)}
    for name, proposal in stock.items():
        if any(op.field in fixed and op.value != fixed[op.field] for op in proposal.ops):
            continue
        extra = tuple(op for op in proposal.ops if op.field not in fixed)
        if extra and len(repair) + len(extra) <= 8:
            choices[name] = GraphEditProgram(repair + extra)
    return choices


def _wire(program):
    if program.engineering_release is not False or len(program.ops) > 8:
        raise ValueError("unsafe edit program")
    return dict(ops=[dict(layer=op.layer, field=op.field, value=_to_plain(op.value),
                          **({"reason": op.reason} if op.reason else {}))
                     for op in program.ops], engineering_release=False)


def _member(result, key, default=None):
    return result.get(key, default) if isinstance(result, dict) else getattr(result, key, default)


def _obstacle_passed(result):
    if isinstance(result, bool):
        return result
    if _member(result, "engineering_release", False) is not False:
        raise ValueError("unsafe obstacle result")
    flags = [_member(result, key) for key in ("passed", "clear", "zero_clash", "all_clear", "ok", "feasible")]
    flags = [flag for flag in flags if isinstance(flag, bool)]
    if flags:
        return all(flags)
    if isinstance(result, (tuple, list)) and result:
        return all(_obstacle_passed(item) for item in result)
    raise ValueError("unrecognized obstacle receipt")


def _compile(case, program, contract, obstacles):
    return _compile_stock(case.base_graph, program, json.dumps(contract, allow_nan=False), tuple(obstacles))


@lru_cache(maxsize=128)
def _compile_stock(base, program, contract_json, obstacles):
    """Only identical immutable inputs share a compiler result, never a choice or score."""
    contract = json.loads(contract_json)
    if contract["status"] != "PASS" or program.engineering_release is not False:
        raise ValueError("blocked graph")
    if not program.ops:
        return base
    parsed = parse_edit_program(_wire(program), max_ops=8)
    if parsed is None or parsed.engineering_release is not False:
        raise ValueError("invalid edit program")
    result = compile_edit_program(base, parsed, norm_contract=contract, obstacles=obstacles)
    if (not result.valid or not result.cad_preflight_ok or result.engineering_release is not False
            or result.applied_ops != parsed.ops or not result.obstacle_audit["all_clear"]):
        raise ValueError(f"rejected edit program: {result.pruned_reason}")
    graph = result.graph
    if (not isinstance(graph, dsl.Level3Graph) or not graph.interface_lock or graph.bridge != base.bridge
            or graph.rails.positions != base.rails.positions or graph.access != base.access
            or graph.operating_load_kn != base.operating_load_kn
            or graph.rated_capacity_kn != base.rated_capacity_kn):
        raise ValueError("invalid graph or changed survey")
    dsl.grammar(graph)
    return graph


SYSTEM = """你是检查车设计协商员。只返回 JSON，不写品牌或工程放行结论。
extract 阶段按 current_request 提取当前非负权重。已被业主替代的旧偏好不再加权。
权重键为 objectives 中的五项，至少一项为正。屈曲最大化，其余四项最小化。
hard_constraints 原样回传 locked_constraints。cut_mass 为自重严格低于原车，禁用材料为字符串数组。
业主可更改优化优先级，不能降低安全、制造装配、规范和三维净空门槛。
从 programs 选择可直接返回 {"weights":{...},"hard_constraints":{...},"candidate_id":"菜单键"}。
也可用 edit_program 回传菜单对象，或用 custom_edit_program 自主合成菜单外方案。三种方式只选一种。
自主合成使用 primitives 中的层、字段及精确值，最多 8 个不同字段，按顺序从 base_graph 执行。
格式为 {"ops":[{"layer":"层名","field":"字段名","value":"合法取值"}],"engineering_release":false}。
禁止更改桥形、轨位、荷载、登车接口或锁定总成。所有方案须经编译和物理实测后才可选择。
select 阶段按权重与各项归一化损失，从已审查的帕累托前沿中选一个，返回 {"candidate_id":"..."}。
不得编造任何指标。"""


def _mock_extract(prompt):
    pref = extract_preferences(prompt["messages"])
    programs = prompt["programs"]
    hard, weights = pref["hard_constraints"], pref["weights"]
    if hard.get("locked_assembly"):
        choice = "base"
    elif hard.get("deck_material"):
        choice = "alloy_light"
    elif hard.get("corrosion_env"):
        choice = "haunch"
    elif "steel_haunch" in programs:
        choice = "steel_haunch"
    elif "avoid" in programs:
        choice = "avoid"
    elif weights["fab_hours"] > weights["mass_kg"]:
        choice = "warren"
    else:
        choice = "compact"
    if choice not in programs:
        choice = "avoid" if "avoid" in programs else "base"
    if len(prompt["messages"]) > 1:
        return dict(pref, candidate_id=choice)
    return dict(pref, edit_program=programs[choice])


def _proposal_ops(program):
    """Validate the whole wire before comparing ordered edits without prose."""
    if (type(program) is not dict or program.keys() - {"ops", "rationale", "engineering_release"}
            or program.get("engineering_release", False) is not False
            or type(program.get("rationale", "")) is not str or type(program.get("ops")) is not list):
        return None
    checked_json(program)
    if not program["ops"]:
        # Only negotiation has an explicit, unchanged base on its menu.
        return ()
    parsed = parse_edit_program(program, max_ops=8)
    if parsed is None or parsed.engineering_release is not False:
        return None
    return tuple((op.layer, op.field, op.value) for op in parsed.ops)


def _consistent_limits(declared, locked):
    """Only the independently parsed owner brief supplies the constraints used for scoring."""
    if type(declared) is not dict or not declared or declared.keys() - locked.keys():
        return False
    for key, value in declared.items():
        expected = locked[key]
        if key == "forbidden_materials":
            values = [value] if isinstance(value, str) else value
            if (type(values) is not list or not all(isinstance(v, str) for v in values)
                    or set(values) != set(expected)):
                return False
        elif isinstance(value, bool) != isinstance(expected, bool) or value != expected:
            return False
    # An omitted default or repeated requirement is restored from the owner,
    # never removed. Contradictions, including false in place of zero, fail.
    return True


def normalize_proposal(raw, preferences, programs, *, on_reject=None):
    """Accept one unambiguous reference or a typed program. Never trust supplied scores."""
    def reject(code):
        if on_reject is not None:
            on_reject(code)
        return None

    routes = {"candidate_id", "edit_program", "custom_edit_program"}
    if (type(raw) is not dict or raw.keys() - routes - {"weights", "hard_constraints", "engineering_release"}
            or raw.get("engineering_release", False) is not False or len(raw.keys() & routes) != 1):
        return reject("proposal_schema")
    locked = preferences["hard_constraints"]
    if not _consistent_limits(raw.get("hard_constraints"), locked):
        return reject("hard_constraints")
    vector = raw.get("weights")
    if type(vector) is not dict or not vector or vector.keys() - set(OBJECTIVES):
        return reject("weight_axes")
    try:
        weights = _weights({k: vector.get(k, 0.) for k in OBJECTIVES})
    except (ValueError, TypeError, OverflowError):
        return reject("weight_values")
    result = dict(weights=weights, hard_constraints=locked, engineering_release=False)
    if "candidate_id" in raw or isinstance(raw.get("edit_program"), str):
        name = raw.get("candidate_id", raw.get("edit_program"))
        if type(name) is not str or name not in programs:
            return reject("unknown_candidate")
        return dict(result, candidate_id=name, edit_program=programs[name])
    custom = "custom_edit_program" in raw
    wire = raw["custom_edit_program" if custom else "edit_program"]
    try:
        ops = _proposal_ops(wire)
    except (ValueError, TypeError, OverflowError):
        return reject("edit_schema")
    if ops is None or custom and (not ops or locked.get("locked_assembly")):
        return reject("invalid_or_locked_program")
    for name, approved in programs.items():
        if ops == _proposal_ops(approved):
            return dict(result, candidate_id=name, edit_program=approved)
    if not custom:
        return reject("menu_mismatch")
    # Remove prose before persistence. Only the parser's typed assignments survive.
    clean = _wire(GraphEditProgram(tuple(GraphEditOp(*op) for op in ops)))
    return dict(result, candidate_id="custom_" + digest(clean)[:20],
                edit_program=clean, custom_edit_program=clean)


def _extract_turns(guard, case, menu, *, rejections=None):
    from .grammar import SURVEY_CATALOG

    programs = {name: _wire(program) for name, program in menu.items()}
    turns = []
    for i in range(1, len(case.messages) + 1):
        messages = case.messages[:i]
        preferences = extract_preferences(messages)
        prompt = dict(task="extract", messages=messages, objectives=OBJECTIVES, programs=programs,
                      current_request=messages[-1].rsplit("现在", 1)[-1],
                      previous_choice=turns[-1]["candidate_id"] if turns else None,
                      locked_constraints=preferences["hard_constraints"], base_graph=_to_plain(case.base_graph),
                      primitives={} if preferences["hard_constraints"].get("locked_assembly") else SURVEY_CATALOG,
                      constraints_to_extract=list(preferences["hard_constraints"]),
                      base_materials=dict(case.base_graph.zones), obstacles=_to_plain(case.obstacles))
        reasons = []
        proposal = guard.call(
            NEGOTIATOR, case.case_id, i, system=SYSTEM, prompt=prompt, mock=_mock_extract,
            normalize=lambda raw: normalize_proposal(raw, preferences, programs, on_reject=reasons.append))
        if proposal is None:
            if rejections is not None:
                rejections.append(dict(turn=i, reason=next(iter(reasons), "no_validated_output")))
            return []
        turns.append(proposal)
    return turns


def _choose_measured(guard, case, turns, rows, front):
    """A second, grounded turn can revise the initial edit after seeing its price."""
    choices = {r["candidate_id"]: r["objectives"] for r in front}
    proposal = turns[-1]["candidate_id"]
    assessed = next(r for r in rows if r["candidate_id"] == proposal)
    # Normalize on the common feasible set, including dominated points, for all
    # three arms and the regret oracle. Only eligible front members are selectable.
    feasible = [r for r in rows if r["feasible"]]
    losses = _scaled([r["objectives"] for r in feasible])
    scaled = {r["candidate_id"]: dict(zip(OBJECTIVES, x.tolist())) for r, x in zip(feasible, losses)
              if r["candidate_id"] in choices}
    prompt = dict(task="select", messages=case.messages, weights=turns[-1]["weights"],
                  normalized_losses=scaled,
                  proposed_id=proposal, proposed_on_front=proposal in choices, frontier=choices,
                  proposal_measurement=assessed["objectives"], rejection_reasons=assessed["failures"])

    def mock(p):
        def order(name):
            score = math.fsum(p["weights"][k] * p["normalized_losses"][name][k] for k in OBJECTIVES)
            return score, name != p["proposed_id"], name
        return dict(candidate_id=min(p["frontier"], key=order))

    def normalize(raw):
        if (type(raw) is dict and not raw.keys() - {"candidate_id", "engineering_release"}
                and raw.get("engineering_release", False) is False
                and isinstance(raw.get("candidate_id"), str) and raw["candidate_id"] in choices):
            return dict(candidate_id=raw["candidate_id"])
        return None

    answer = guard.call(NEGOTIATOR, case.case_id, len(turns) + 1, system=SYSTEM, prompt=prompt,
                        mock=mock, normalize=normalize)
    return answer["candidate_id"] if answer else None


def _rule_weights(text):
    # A fixed keyword rule, with no elicitation or feedback.
    if "工时" in text:
        return _weights((10, 25, 45, 10, 10))
    if "成本" in text:
        return _weights((15, 50, 15, 10, 10))
    if "自重" in text:
        return _weights((60, 10, 10, 10, 10))
    return _weights((20, 20, 20, 20, 20))


def _nsga(rows, seed=20261231):
    """Steady-state NSGA-II on a finite set of certified stock combinations.

    Tournament selection, uniform crossover and one mutated locus choose the
    next unvisited combination. Repair snaps only to the common design menu.
    The same evaluation budget covers that entire menu for each controller.
    """
    rng = random.Random(seed)
    population = []
    pending = list(range(len(rows)))
    capacity = min(4, max(2, (len(rows) + 1) // 2))
    genes = [r["genes"] for r in rows]
    views = [dict(index=i, feasible=r["feasible"], objectives=_minimize(r["objectives"]),
                  r={"violations": len(r["failures"])}) for i, r in enumerate(rows)]
    history = []
    while pending:
        if len(population) < capacity:
            index = pending[0]
        else:
            rank = ranking(population)

            def tournament():
                return min(rng.sample(population, 2), key=rank)["index"]

            a, b = tournament(), tournament()
            child = [rng.choice(pair) for pair in zip(genes[a], genes[b])]
            k = rng.randrange(len(child))
            child[k] = rng.choice([genes[j][k] for j in pending])
            index = min(pending, key=lambda j: sum(x != y for x, y in zip(child, genes[j])))
        history.append(rows[index]["candidate_id"])
        pending.remove(index)
        population.append(views[index])
        population = sorted(population, key=ranking(population))[:capacity]
    survivors = [rows[v["index"]] for v in population if v["feasible"]]
    return survivors, history


def _targets(base, hard):
    limits = dict(buckling_lambda_min=max(BUCKLING_FLOOR, hard["buckling_lambda_min"]))
    if "mass_reduction_pct" in hard:
        limits["mass_kg_max"] = base["mass_kg"] * (1 - hard["mass_reduction_pct"] / 100)
    if "mass_increase_pct" in hard:
        allowed = base["mass_kg"] * (1 + hard["mass_increase_pct"] / 100)
        limits["mass_kg_max"] = min(allowed, limits.get("mass_kg_max", allowed))
    if "cost_reduction_pct" in hard:
        limits["cost_rmb_max"] = base["cost_rmb"] * (1 - hard["cost_reduction_pct"] / 100)
    if "cost_cap_rmb" in hard:
        cap = hard["cost_cap_rmb"]
        limits["cost_rmb_max"] = min(cap, limits.get("cost_rmb_max", cap))
    return limits


def _violations(row, baseline, hard, targets):
    obj, zones = row["objectives"], row["materials"]
    failures = list(row["physics_failures"])
    if not row["obstacles_passed"]:
        failures.append("obstacle_clearance")
    if obj["buckling_lambda"] < targets["buckling_lambda_min"]:
        failures.append("buckling_lambda_min")
    for key in ("mass_kg", "cost_rmb"):
        if key + "_max" in targets and obj[key] > targets[key + "_max"]:
            failures.append(key + "_max")
    for k, key in (("cut_hours", "fab_hours"), ("cut_cost", "cost_rmb"), ("cut_mass", "mass_kg")):
        if hard.get(k) and obj[key] >= baseline[key]:
            failures.append(k)
    if hard.get("locked_assembly") and row["candidate_id"] != "base":
        failures.append("locked_assembly")
    if "deck_material" in hard and zones["deck_walkway"] != hard["deck_material"]:
        failures.append("deck_material")
    if set(hard.get("forbidden_materials", ())).intersection(zones.values()):
        failures.append("forbidden_materials")
    return failures


def _relocated(case):
    # Test a specific change to the owner's brief. Never overwrite the original survey.
    return tuple(replace(b, x_min_mm=b.x_min_mm + 1650, x_max_mm=b.x_max_mm + 1650)
                 for b in case.obstacles)


def obstacle_probes(cases):
    boxes = []
    for case in cases:
        boxes.extend(case.obstacles)
        if case.case_id == "V5-N08":
            boxes.extend(_relocated(case))
    return tuple(boxes)


def _obstacle_check(graph, boxes, measurement):
    checks = [measurement["obstacle_bounds"][digest(asdict(b))] for b in boxes]
    if not boxes:
        return True, checks
    shared = _obstacle_passed(evaluate_3d_obstacles(graph, boxes))
    return shared and all(c["passed"] for c in checks), checks


def _candidate(guard, case, name, graph, program, contract, probes):
    stock = _to_plain(graph)
    identity = digest([stock, contract["contract_sha256"], _to_plain(probes)])
    if identity not in guard.measurements:
        measurement = measure_graph(graph, contract, probes)
        guard.save_measurement(identity, measurement)
    m = guard.measurements[identity]
    if (m["vehicle_spec"] != stock or m["structural_graph_sha256"] != digest(stock)
            or m["norm_contract_sha256"] != contract["contract_sha256"]
            or m["engineering_release"] is not False or m["kg_method"] != "full_dof_signed_kg"
            or m["lambda_cr"] != m["kg_by_state"][m["kg_state"]]
            or any(m[k] != v for k, v in fe.verdict(m).items())):
        raise ValueError("measurement replay mismatch")
    failures = list(m["failures"])
    if not m["reactions"]["passed"]:
        failures.append("support_reactions")
    if not failures and (not m["cad_summary"] or not m["apdl_sha256"]):
        failures.append("native_input_preflight")
    clear, checks = _obstacle_check(graph, case.obstacles, m)
    zones = dict(graph.zones)
    genes = [graph.root, graph.outer, graph.tie, graph.web, graph.web_topology, graph.portal_stays,
             graph.framing_mode, graph.tower_width_mm, zones["root_truss"], zones["deck_walkway"]]
    return dict(candidate_id=name, measurement_id=identity, physics_sha256=m["physics_sha256"],
                analysis_input_sha256=m["analysis_input_sha256"],
                native_input_preflight="PASS" if m["cad_summary"] else "SKIPPED_PRIOR_GATE",
                structural_graph_sha256=m["structural_graph_sha256"], edit_program=_wire(program),
                materials=zones, genes=genes, objectives=m["objectives"], physical_states=m["states"],
                fabrication_estimate=m["fabrication_estimate"],
                governing_risk=max(m["ratios"], key=m["ratios"].get), physics_failures=failures,
                obstacles_passed=clear, obstacle_checks=checks, engineering_release=False)


def _proposal_order(menu, turns):
    order = list(menu)
    if turns and (proposal := turns[-1]["candidate_id"]) != "base":
        order.remove(proposal)
        order.insert(1, proposal)
    return order


def _assess(case, guard, contract, menu, preferences, probes, turns, *, rejections=None):
    rows, alternatives = {}, []
    hard = preferences["hard_constraints"]
    # Only the registered counterfactual has a surveyed relocation and both cost limits.
    locked = (case.case_id == "V5-N08" and hard.get("locked_assembly", False) and bool(case.obstacles)
              and "mass_reduction_pct" in hard and "cost_reduction_pct" in hard)
    boxes = _relocated(case) if locked else case.obstacles
    for name in _proposal_order(menu, turns):
        program = menu[name]
        if turns and name == turns[-1]["candidate_id"] and program.ops:
            program = parse_edit_program(turns[-1]["edit_program"], max_ops=8)
            if not program or _wire(program) != _wire(menu[name]):
                raise ValueError("changed proposed edit")
        try:
            graph = _compile(case, program, contract, boxes)
            if name.startswith("custom_") and graph == case.base_graph:
                raise ValueError("No physical edit")
        except (ValueError, AssertionError, IndexError, StopIteration):
            custom = name.startswith("custom_")
            if not custom and (case.case_id != "V52" or name == "base"):
                raise
            if rejections is not None:
                rejections.append(dict(candidate_id=name, reason="custom_preflight" if custom else "site_preflight"))
            continue
        row = _candidate(guard, case, name, graph, program, contract, probes)
        if not rows:
            baseline = row["objectives"]
            targets = _targets(baseline, hard)
        row["failures"] = _violations(row, baseline, hard, targets)
        row["feasible"] = not row["failures"]
        rows[name] = row
        if locked and not row["physics_failures"]:
            clear, checks = _obstacle_check(graph, boxes, guard.measurements[row["measurement_id"]])
            if clear:
                alternatives.append(_compromise(row, targets, boxes, checks))
    # Neither baseline sees the proposal or its assessment order.
    rows = [rows[key] for key in menu if key in rows]
    feasible = [r for r in rows if r["feasible"]]
    front = [feasible[i] for i in pareto_frontier([r["objectives"] for r in feasible])]
    return rows, front, targets, alternatives


def _compromise(row, targets, boxes, checks):
    v = row["objectives"]
    kg, cost = v["mass_kg"], v["cost_rmb"]
    keep = row["candidate_id"] == "base"
    change = "保留重型焊接总成" if keep else "解除总成锁定，改用轻截面和 Warren 腹杆"
    explanation = (f"{change}，管箱沿 X 正向移 1650 mm。质量上限至少调至 {math.ceil(kg)} kg，"
                   f"预算至少调至 {math.ceil(cost)} 元。预计工时 {v['fab_hours']:.1f} h，"
                   f"屈曲系数 {v['buckling_lambda']:.3f}，移位后净距下界 {checks[0]['loaded_lower_mm']:.1f} mm。")
    return dict(candidate_id=row["candidate_id"], measurement_id=row["measurement_id"],
                analysis_input_sha256=row["analysis_input_sha256"], edit_program=row["edit_program"],
                retain_locked_assembly=keep, relocated_obstacles=_to_plain(boxes), obstacle_checks=checks,
                objectives=v, mass_shortfall_kg=kg - targets["mass_kg_max"],
                cost_shortfall_rmb=cost - targets["cost_rmb_max"], explanation_zh=explanation,
                requires_owner_approval=True, original_constraints_met=False, engineering_release=False)


def _tradeoff(case, selected, rows, targets, alternatives):
    baseline = rows[0]["objectives"]
    if not selected:
        if not alternatives:
            return NegotiationTradeoffCard(case.title, "本次没有可交接的合规候选，需复核约束。", ())
        gap = rows[0]["obstacle_checks"][0]
        reason = (f"锁定总成实算 {baseline['mass_kg']:.2f} kg、{baseline['cost_rmb']:.2f} 元，"
                  f"业主上限 {targets['mass_kg_max']:.2f} kg、{targets['cost_rmb_max']:.2f} 元。"
                  f"分别超出 {alternatives[0]['mass_shortfall_kg']:.2f} kg 和 "
                  f"{alternatives[0]['cost_shortfall_rmb']:.2f} 元。"
                  f"{gap['name']}与 {gap['kind']} 的交叠体积为 {gap['witness_overlap_mm3']:.1f} mm³，"
                  f"净距下界为 {gap['loaded_lower_mm']:.1f} mm，"
                  f"要求 {gap['required_mm']:.1f} mm。原约束下可行前沿为空。两项建议都需要业主批准管箱移位，"
                  "移位费用和管箱支架复核不在下列车辆估算内。")
        binding = (*rows[0]["failures"], "locked_assembly", "locked_obstacle")
        return NegotiationTradeoffCard(case.title, reason, binding, tuple(alternatives))
    v = selected["objectives"]
    delta = {k: v[k] - baseline[k] for k in OBJECTIVES}
    original = rows[0]["fabrication_estimate"]["labor"]
    current = selected["fabrication_estimate"]["labor"]
    labor_delta = {k: current[k] - original[k] for k in ("seam_mm", "shop_h", "service_h")}
    description = (f"选取 {selected['candidate_id']}。相对原案，质量 {delta['mass_kg']:+.1f} kg"
                   f"（{delta['mass_kg']/baseline['mass_kg']:+.2%}），采购运输费 {delta['cost_rmb']:+.0f} 元，"
                   f"制造维护工时 {delta['fab_hours']:+.1f} h。风险利用率 {v['disturbance_risk']:.3f}"
                   f"（{delta['disturbance_risk']:+.3f}），屈曲系数 {v['buckling_lambda']:.3f}"
                   f"（{delta['buckling_lambda']:+.3f}），下限 {targets['buckling_lambda_min']:g}。")
    if case.case_id == "V5-N01":
        deck_only = next(r["objectives"] for r in rows if r["candidate_id"] == "alloy")
        steel = next(r["objectives"] for r in rows if r["candidate_id"] == "standard")
        description += (f"同一常规截面单换 6082-T6 铺板及配套连接件，质量"
                        f" {deck_only['mass_kg']-steel['mass_kg']:+.1f} kg，净减重依靠截面与构造优化。")
    elif case.case_id == "V5-N02":
        deck = selected["materials"]["deck_walkway"]
        description += ("保留铝铺板，仍有铝材溢价。" if deck == "6082-T6" else "钢铺板省去铝材溢价。")
        description += "增重上限为 6%。"
    elif case.case_id == "V5-N03":
        description += "沿海 C5 按 JT/T 722—2023 的项目筛查配置 320 μm 干膜，采购运输估算未单列涂装费用。"
    elif case.case_id == "V5-N04":
        geometry_only = next(r["objectives"] for r in rows if r["candidate_id"] == "avoid")
        cap = targets["cost_rmb_max"]
        description += (f"仅调整塔架的方案相对预算差额为 {geometry_only['cost_rmb']-cap:+.0f} 元。"
                        f"选用根部钢级 {selected['materials']['root_truss']}，预算余量 {cap-v['cost_rmb']:.0f} 元。")
    elif case.case_id == "V5-N05":
        description += "跨中槽与左翼挑檐均有原始碰撞记录，改后须同时满足两处净距。"
    elif case.case_id == "V5-N06":
        description += "业主末轮要求自重优先，放宽工时偏好，排除 Q460C。"
        fastest = min((r for r in rows if r["feasible"]), key=lambda r: r["objectives"]["fab_hours"])
        ref = fastest["objectives"]
        if ref["fab_hours"] < v["fab_hours"]:
            description += (f"相对工时最少的合规方案，质量变化 {v['mass_kg']-ref['mass_kg']:+.1f} kg，"
                            f"多用 {v['fab_hours']-ref['fab_hours']:.1f} h。")
    if case.case_id in ("V5-N01", "V5-N02"):
        description += (f"焊缝总长变化 {labor_delta['seam_mm']/1000:+.1f} m，"
                        f"车间工时 {labor_delta['shop_h']:+.1f} h，"
                        f"按 10 次维护估算的工时 {labor_delta['service_h']:+.1f} h。")
    for check in selected["obstacle_checks"]:
        description += (f"{check['name']}受载净距下界 {check['loaded_lower_mm']:.1f} mm，"
                        f"扣除预留后余量 {check['residual_mm']:.1f} mm。")
    binding = [key for key, limit in targets.items() if math.isclose(v[key.rsplit("_", 1)[0]], limit)]
    if math.isclose(v["disturbance_risk"], 1.):
        binding.append(selected["governing_risk"])
    binding.extend(c["name"] for c in selected["obstacle_checks"] if abs(c["residual_mm"]) <= 1.e-6)
    return NegotiationTradeoffCard(case.title, description, tuple(binding),
                                   objective_deltas=delta, governing_risk=selected["governing_risk"])


def _select(arm, guard, case, rows, front, turns):
    order = [r["candidate_id"] for r in rows]
    if arm == NEGOTIATOR:
        if not turns or turns[-1]["candidate_id"] not in order:
            return None, None, order
        weights = turns[-1]["weights"]
        choice = _choose_measured(guard, case, turns, rows, front) if front else None
        selected = next((r for r in front if r["candidate_id"] == choice), None)
        return selected, weights, _proposal_order(order, turns)
    if arm == RULE:
        candidates = [row for row in rows if row["feasible"]]
        weights = _rule_weights("".join(case.messages))
    else:
        candidates, order = _nsga(rows)
        weights = _weights((20,) * 5)
    if not candidates:
        return None, weights, order
    values = [r["objectives"] for r in rows if r["feasible"]]
    scores = _scores(values, weights)
    choice = min(candidates, key=lambda r: (scores[values.index(r["objectives"])], r["candidate_id"]))
    return choice, weights, order


def _metrics(rows, front, selected, preferences):
    if not front:
        return dict(hypervolume=0., scalarized_regret=None)
    points = [row["objectives"] for row in rows if row["feasible"]]
    normalized = _scaled(points)
    hv = box_union(normalized, [1.1] * 5)
    regret = (scalarized_regret(selected["objectives"], points, preferences["weights"])
              if selected else None)
    return dict(hypervolume=hv, scalarized_regret=regret)


def negotiate_scenario(guard, case, *, probes=None, site_request=None):
    """Finish one three-way comparison. Replays consume no additional model or FE calls."""
    keys = [(a, case.case_id) for a in ARMS]
    if all(key in guard.trials for key in keys):
        return [guard.trials[k] for k in keys]
    preferences = extract_preferences(case.messages)
    contract, conflicts = _limits(case, preferences, site_request=site_request)
    hard = preferences["hard_constraints"]
    norm = dict(status="CONFLICT_BLOCKED" if conflicts else contract["status"],
                contract_status=contract["status"], request=contract["request"],
                pack_count=len(contract["standard_packs"]), contract_sha256=contract["contract_sha256"],
                conflicts=conflicts, engineering_release=False)
    rows, front, alternatives, turns, targets, rejections = [], [], [], [], {}, []
    if not conflicts:
        menu = _site_menu(case, hard) if site_request is not None and case.case_id == "V52" else _menu(case)
        turns = _extract_turns(guard, case, menu, rejections=rejections)
        for turn in turns:
            if "custom_edit_program" in turn:
                menu[turn["candidate_id"]] = parse_edit_program(turn["custom_edit_program"], max_ops=8)
        rows, front, targets, alternatives = _assess(
            case, guard, contract, menu, preferences,
            obstacle_probes((case,)) if probes is None else probes, turns, rejections=rejections)
    for arm, case_id in keys:
        if (arm, case_id) in guard.trials:
            continue
        choice, weights, order = None, None, []
        if conflicts:
            status = STATUS_ILLEGAL
            labels = {"guard_height_mm": ("护栏高度", " mm"), "buckling_lambda": ("屈曲系数", "")}
            details = "。".join(
                f"{name}申请 {r['requested_value']:g}{unit}，{r.get('standard_code', '项目安全门槛')}"
                f"规定下限为 {r['governing_value']:g}{unit}"
                for r in conflicts for name, unit in [labels.get(r["key"], (r["key"], ""))])
            card = NegotiationTradeoffCard(case.title, f"拒绝用成本换取安全降级。{details}。模型调用和物理评估均为 0 次。",
                                           tuple(r["key"] for r in conflicts))
        else:
            choice, weights, order = _select(arm, guard, case, rows, front, turns)
            if arm == NEGOTIATOR and (weights is None or (front and not choice)):
                status = "INVALID_PROPOSAL"
                card = NegotiationTradeoffCard(case.title, "未收到有效的结构化提案，未代填模型结论。", ())
            elif choice is None:
                status = STATUS_NEEDS_USER_DECISION
                card = _tradeoff(case, None, rows, targets, alternatives)
            else:
                if choice not in front or choice["failures"]:
                    raise ValueError("ineligible selection")
                status = STATUS_PASS
                card = _tradeoff(case, choice, rows, targets, ())
        trial = dict(case_id=case_id, arm=arm, status=status, messages=list(case.messages),
                     normative_review=norm, weights=weights, hard_constraints=hard, targets=targets,
                     preference_turns=turns if arm == NEGOTIATOR else [],
                      proposal_rejections=rejections if arm == NEGOTIATOR else [],
                     reference_weights=preferences["weights"],
                     obstacles=_to_plain(case.obstacles), physics_evaluations=len(rows),
                     wasted_evals=sum(bool(r["physics_failures"]) for r in rows),
                     candidates=rows, evaluation_order=order, baseline=rows[0]["objectives"] if rows else None,
                     pareto_frontier=[r["candidate_id"] for r in front], selected=choice,
                     tradeoff_card=asdict(card), engineering_release=False,
                     **_metrics(rows, front, choice, preferences))
        guard.complete(arm, case_id, _to_plain(trial))
    return [guard.trials[k] for k in keys]


def restore_level3_graph(record):
    """Inverse of asdict + JSON for the V5 Level3Graph handoff."""
    def freeze(value):
        return tuple(map(freeze, value)) if isinstance(value, (list, tuple)) else value

    data = {k: freeze(v) for k, v in record.items()}
    for key, cls in (("bridge", dsl.Bridge), ("rails", dsl.Rails),
                     ("portal", dsl.Portal), ("access", dsl.Access)):
        data[key] = cls(**{k: freeze(v) for k, v in data[key].items()})
    data["materials"] = tuple((name, dsl.Material(**mat)) for name, mat in data["materials"])
    graph = dsl.Level3Graph(**data)
    dsl.grammar(graph)
    if not graph.interface_lock or digest(asdict(graph)) != digest(record):
        raise ValueError("incomplete or unlocked handoff graph")
    return graph


def native_handoff(trial, measurements):
    """Only the negotiator's eligible shortlist can enter Stage 3, never a hypothetical option."""
    if trial["arm"] != NEGOTIATOR or trial["status"] != STATUS_PASS:
        return None
    choice = trial["selected"]
    m = measurements[choice["measurement_id"]]
    graph = restore_level3_graph(m["vehicle_spec"])
    norm = trial["normative_review"]
    verdict = fe.verdict(m)
    if (trial.get("engineering_release") is not False or m.get("engineering_release") is not False
            or choice.get("engineering_release") is not False or not choice["feasible"]
            or choice["failures"] or not choice["obstacles_passed"]
            or any(m[k] != v for k, v in verdict.items())
            or m["kg_by_state"].get(m["kg_state"]) != m["lambda_cr"]
            or _violations(choice, trial["baseline"], trial["hard_constraints"], trial["targets"])
            or choice["materials"] != dict(graph.zones) or choice["obstacle_checks"] != [
                m["obstacle_bounds"][digest(box)] for box in trial["obstacles"]]
            or not all(c["passed"] for c in choice["obstacle_checks"])
            or choice["candidate_id"] not in trial["pareto_frontier"]
            or not verdict["verified"] or not m["reactions"]["passed"]
            or m["objectives"] != choice["objectives"] or digest(asdict(graph)) != m["structural_graph_sha256"]
            or m["fabrication_estimate"] != choice["fabrication_estimate"]
            or choice["physics_sha256"] != m["physics_sha256"] or not m["apdl_sha256"]
            or choice["analysis_input_sha256"] != m["analysis_input_sha256"]
            or m["objectives"]["buckling_lambda"] != m["lambda_cr"]
            or m["objectives"]["disturbance_risk"] != objectives.f3_disturbance_risk(verdict["ratios"])
            or not m["cad_summary"] or m["norm_contract_sha256"] != norm["contract_sha256"]
            or norm["status"] != "PASS" or norm["conflicts"]):
        raise ValueError("unverified native handoff")
    result = dict(case_id=trial["case_id"], candidate_id=choice["candidate_id"], graph_type="Level3Graph",
                  bridge_spec=_to_plain(graph.bridge), baseline=trial["baseline"],
                  vehicle_spec=m["vehicle_spec"], structural_graph_sha256=m["structural_graph_sha256"],
                  edit_program=choice["edit_program"], physics_sha256=m["physics_sha256"],
                  analysis_input_sha256=m["analysis_input_sha256"], utilization=m["ratios"],
                  measurement_id=choice["measurement_id"], objectives=m["objectives"], norm=norm,
                  fabrication_estimate=m["fabrication_estimate"],
                  hard_constraints=trial["hard_constraints"], targets=trial["targets"],
                  obstacles=trial["obstacles"], obstacle_checks=choice["obstacle_checks"],
                  coordinate_frame="mm, X transverse, Y up, Z travel, origin at rail midpoint/soffit",
                  buckling=dict(method=m["kg_method"], evaluated_states=m["states"], critical_case=m["kg_state"],
                                lambda_cr=m["lambda_cr"], by_state=m["kg_by_state"], screened=False),
                  hard_gates=dict(m["flags"], measured_limits=m["verified"], reactions=m["reactions"]["passed"],
                                  cad_preflight=bool(m["cad_summary"]), obstacles=choice["obstacles_passed"],
                                  owner_constraints=choice["feasible"]),
                  cad_summary=m["cad_summary"], apdl_sha256=m["apdl_sha256"],
                  targets_native=["ANSYS 18.0", "SolidWorks 2018"], native_cad_verified=False,
                  native_fea_verified=False, engineering_release=False)
    return dict(result, candidate_sha256=digest(result))


def verify_native_inputs(candidate):
    """Recompile both in-memory inputs without starting either native application."""
    data = dict(candidate)
    if data.pop("candidate_sha256") != digest(data):
        raise ValueError("altered handoff")
    checked_json(data)
    graph = restore_level3_graph(data["vehicle_spec"])
    contract = adjudicate_normative_contract(data["norm"]["request"]).to_dict()
    boxes = tuple(ObstacleBox3D(**box) for box in data["obstacles"])
    checks = data["obstacle_checks"]
    hard = data["hard_constraints"]
    targets = _targets(data["baseline"], hard)
    buckling = data["buckling"]
    envelope = buckling["by_state"]
    if (targets != data["targets"] or data["bridge_spec"] != _to_plain(graph.bridge)
            or data["graph_type"] != "Level3Graph" or data["norm"]["pack_count"] != len(contract["standard_packs"])
            or set(data["objectives"]) != set(OBJECTIVES)
            or not data["utilization"] or not all(0 <= _number(x) <= 1 for x in data["utilization"].values())
            or data["objectives"]["disturbance_risk"] != objectives.f3_disturbance_risk(data["utilization"])
            or data["norm"]["status"] != "PASS" or data["norm"]["conflicts"]
            or not envelope or _number(buckling["lambda_cr"]) < BUCKLING_FLOOR
            or buckling["lambda_cr"] != data["objectives"]["buckling_lambda"]
            or buckling["lambda_cr"] != min(_number(x) for x in envelope.values())
            or envelope.get(buckling["critical_case"]) != buckling["lambda_cr"]
            or data["utilization"].get("buckling") != BUCKLING_FLOOR / buckling["lambda_cr"]
            or buckling["screened"] is not False or buckling["method"] != "full_dof_signed_kg"
            or _violations(dict(data, physics_failures=[], obstacles_passed=True, materials=dict(graph.zones)),
                           data["baseline"], hard, targets)
            or len(boxes) != len(checks)
            or any(check["passed"] is not True or check["name"] != box.name
                   or check["states"] != data["buckling"]["evaluated_states"] + 1
                   or check["required_mm"] != box.clearance_margin_mm
                   or not 0 < check["loaded_lower_mm"] <= check["static_lower_mm"]
                   or check["loaded_lower_mm"] < box.clearance_margin_mm or check["witness_overlap_mm3"] != 0
                   or check["residual_mm"] != check["loaded_lower_mm"] - box.clearance_margin_mm
                   for box, check in zip(boxes, checks))):
        raise ValueError("handoff constraints differ")
    prepared = prepare_graph(graph, contract)
    cut, evidence = _cut_estimate(graph, prepared[0], prepared[2])
    if (data["engineering_release"] is not False or data["native_cad_verified"] is not False
            or data["native_fea_verified"] is not False or not data["hard_gates"]
            or not all(passed is True for passed in data["hard_gates"].values())
            or buckling["evaluated_states"] != len(envelope)
            or set(envelope) != {f"{delta}/{key}" for delta, key in mechanics.states(prepared[3])}
            or data["analysis_input_sha256"] != _analysis_input_sha256(prepared)
            or data["fabrication_estimate"] != evidence
            or any(not math.isclose(data["objectives"][k], v, rel_tol=1.e-12, abs_tol=1.e-7) for k, v in cut.items())
            or not math.isclose(data["objectives"]["mass_kg"], prepared[3]["kg"], abs_tol=.001)
            or contract["contract_sha256"] != data["norm"]["contract_sha256"]
            or digest(asdict(graph)) != data["structural_graph_sha256"] or prepared[4] != data["physics_sha256"]
            or (boxes and not _obstacle_passed(evaluate_3d_obstacles(graph, boxes)))
            or _cad_summary(graph, prepared, contract) != data["cad_summary"]
            or hashlib.sha256(native.deck(native.solver_graph(prepared[3]), graph)).hexdigest() != data["apdl_sha256"]):
        raise ValueError("native input replay mismatch")
    return True
