"""V52-INTENT-CONTRACT-1. A hard admissibility test followed by five preferences.

A PASS here is the complete *offline* floor. Factory evidence and native CAD
readback cannot be inferred from a contract, a compiler or a numerical solve.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import math
from numbers import Real

from .. import v4_norms
from ..l4_benchmark import measurements
from ..l4_benchmark.causal_adapter import normalize_mse
from ..l4_benchmark.evaluation_book import checked, validate_measurement
from ..l4_benchmark.llm_budget_guard import checked_json
from ..m1_physics import graph_dsl as dsl, reconstruct
from ..m2_core import objectives_v2 as objectives
from ..m2_core.envelope_and_schemes import graph_sha256
from ..m4_facade.contracts import OBJECTIVE_AXES, STEERING_AXES, UNIVERSAL_AXES
from . import grammar, obstacle_reconfig

INTENT_CONTRACT = "V52-INTENT-CONTRACT-1"
INTENT_AXES = ("mass_kg", "cost_rmb", "fab_hours", "safety_reserve", "clearance_reserve")
_METRICS = (*INTENT_AXES[:-1], "clearance_reserve_mm")
_SIGNS = (1, 1, 1, -1, -1)
INTENT_PRESETS = {
    name: dict(zip(INTENT_AXES, values, strict=True))
    for name, values in (
        ("balanced", (.20, .20, .20, .20, .20)),
        ("lightweight", (.76, .06, .04, .10, .04)),
        ("economy_efficiency", (.05, .41, .42, .08, .04)),
        ("high_wind_reserve", (.04, .05, .04, .80, .07)),
    )
}
_NOTES = {
    "balanced": "综合均衡，五维同权。",
    "lightweight": "轻量化与低轮压优先，复核轮压实测值。",
    "economy_efficiency": "低造价与高制造维保效率优先，所有方案须满足相同的可制造性底线。",
    "high_wind_reserve": "沿海高抗风、高安全储备优先，复核双轴振动、屈曲和倾覆裕度。",
}


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError("Expected a finite engineering quantity")
    return float(value)


def _normalize(values, axes):
    if not isinstance(values, Mapping) or not values or set(values).difference(axes):
        raise ValueError("Missing or unknown weight axis")
    try:
        vector = [_finite(values.get(axis, 0.)) for axis in axes]
        total = math.fsum(vector)
    except OverflowError as exc:
        raise ValueError("Weight overflow") from exc
    if min(vector) < 0 or total <= 0:
        raise ValueError("Weights must be nonnegative with a positive sum")
    return {axis: v / total for axis, v in zip(axes, vector, strict=True)}


@dataclass(frozen=True)
class IntentProfile:
    name: str
    weights: dict[str, float]
    prompt_note: str = ""
    engineering_release: bool = False

    def __post_init__(self):
        if (self.engineering_release is not False or not isinstance(self.name, str) or not self.name.strip()
                or not isinstance(self.prompt_note, str)):
            raise ValueError("Invalid research intent")
        object.__setattr__(self, "weights", _normalize(self.weights, INTENT_AXES))
        checked_json(asdict(self))


def from_facade_weights(facade_weights):
    """Read WPF, M4 or steering keys. Split the combined cost/labor slider equally."""
    if facade_weights is None:
        return INTENT_PRESETS["balanced"].copy()
    if not isinstance(facade_weights, Mapping):
        raise ValueError("Expected facade weights")
    aliases = {alias: axis for keys in (UNIVERSAL_AXES, OBJECTIVE_AXES, STEERING_AXES)
               for alias, axis in zip(keys, UNIVERSAL_AXES, strict=True)}
    converted = {aliases.get(k, k): v for k, v in facade_weights.items()}
    if len(converted) != len(facade_weights):
        raise ValueError("Ambiguous facade weights")
    safety, dynamic, clearance, cost, mass = _normalize(converted, UNIVERSAL_AXES).values()
    return dict(mass_kg=mass, cost_rmb=cost/2, fab_hours=cost/2,
                safety_reserve=safety+dynamic, clearance_reserve=clearance)


def to_facade_weights(intent_weights):
    """Project onto the WPF sliders. Keep the original profile for exact replay.

    The UI has only one cost/production slider and separate safety/dynamics
    sliders. Preserve each group's total and split the latter equally.
    """
    if isinstance(intent_weights, IntentProfile):
        intent_weights = intent_weights.weights
    mass, cost, hours, safety, clearance = _normalize(intent_weights, INTENT_AXES).values()
    return dict(zip(UNIVERSAL_AXES, (safety/2, safety/2, clearance, cost+hours, mass), strict=True))


def resolve_intent(preset_or_text=None, weights=None) -> IntentProfile:
    """Explicit numeric priorities win. The text adapter never edits hard limits."""
    if isinstance(preset_or_text, IntentProfile):
        return replace(preset_or_text, weights=preset_or_text.weights if weights is None else weights)
    if isinstance(preset_or_text, Mapping):
        if weights is not None:
            raise ValueError("Multiple weight vectors")
        weights, preset_or_text = preset_or_text, None
    if preset_or_text is not None and not isinstance(preset_or_text, str):
        raise ValueError("Expected a profile, a preset or owner text")
    text = (preset_or_text or "").strip().lower().rsplit("现在", 1)[-1]
    name = text if text in INTENT_PRESETS else "balanced"
    if text not in INTENT_PRESETS:
        for preset, terms in (
            ("high_wind_reserve", ("抗风", "高风", "沿海", "安全储备", "抗振", "wind", "reserve")),
            ("economy_efficiency", ("造价", "成本", "经济", "工时", "制造效率", "维保", "cost", "efficiency")),
            ("lightweight", ("减重", "轻量", "自重", "低轮压", "质量优先", "lightweight", "mass")),
        ):
            if any(token in text for token in terms):
                name = preset
                break
    if weights is not None:
        if isinstance(weights, Mapping) and not set(weights).intersection(INTENT_AXES):
            weights = from_facade_weights(weights)
        return IntentProfile("custom", weights, "按业主给定五维权重选优，所有硬门槛保持不变。")
    return IntentProfile(name, INTENT_PRESETS[name], _NOTES[name])


def objective_vector(metrics):
    """All coordinates oriented for minimization, in their original units."""
    if metrics.get("engineering_release", False) is not False:
        raise ValueError("Engineering release is forbidden")
    return tuple(sign * _finite(metrics[k] if k in metrics else metrics[axis])
                 for sign, k, axis in zip(_SIGNS, _METRICS, INTENT_AXES, strict=True))


def intent_utility(metrics_dict, baseline_metrics, profile: IntentProfile) -> float:
    """Signed, dimensionless change against ONE fixed reference for the whole trial.

    A unit capacity ratio and the 60 mm clearance requirement set scale floors
    for zero or near-zero reserves. A negative baseline margin never flips sense.
    Hard eligibility is evaluated separately, before comparing this loss.
    """
    profile = profile if isinstance(profile, IntentProfile) else resolve_intent(profile)
    current, baseline = objective_vector(metrics_dict), objective_vector(baseline_metrics)
    scales = (1., 1., 1., 1., 60.)
    return math.fsum(profile.weights[axis] * (now - ref) / max(abs(ref), scale)
                     for axis, now, ref, scale in zip(INTENT_AXES, current, baseline, scales, strict=True))


def pareto_dominates(a, b):
    def passed(point):
        return point.get("hard_floor_passed", True) and point.get("hard_gates_passed", True)
    if not passed(a):
        return False
    if not passed(b):
        return True
    pairs = tuple(zip(objective_vector(a), objective_vector(b), strict=True))
    return all(x <= y for x, y in pairs) and any(x < y for x, y in pairs)


def minimum_boxes(graph, obstacles):
    """A site may tighten the 60 mm floor, including on a registered tower override."""
    return tuple(replace(box, clearance_margin_mm=max(60., box.clearance_margin_mm))
                 for box in obstacle_reconfig._active_boxes(graph, obstacles))


@lru_cache(maxsize=128)
def normative_contract(span_m, rails, corrosion_env="inland"):
    contract = v4_norms.adjudicate_normative_contract(
        dict(span_m=span_m, rail_count=rails, corrosion_env=corrosion_env))
    if contract.status != "PASS" or len(contract.standard_packs) != 18 or not contract.verify():
        raise ValueError("Blocked or incomplete normative contract")
    return contract


@lru_cache(maxsize=512)
def _inventory(graph, boxes, environment, registry_seal):
    """Cache only deterministic shop evidence, never a physics verdict or a rank."""
    contract = normative_contract(graph.bridge.span/1000, len(graph.rails.positions), environment).to_dict()
    layout, shop = dsl.fabricate(graph, norm_contract=contract)
    return _audit_inventory(graph, boxes, environment, contract, layout, shop)


def _audit_inventory(graph, boxes, environment, contract, layout, shop):
    if shop["design_sha256"] != graph_sha256(graph):
        raise ValueError("Cut inventory belongs to a different graph")
    items = reconstruct.analysis_takeoff(shop["parts"])
    f1 = objectives.f1_procurement_transport_rmb(graph, items, layout)
    f2 = objectives.f2_fab_maint_hours(graph, items, visits=10)
    result = dict(mass_kg=math.fsum(p["total_mass_kg"] for p in items),
                  cost_rmb=float(f1["rmb"]), fab_hours=float(f2["hours"]),
                  unique_part_families=len({(p["kind"], p["section"], p["material"]) for p in items}),
                  transport_max_mm=float(max(f1["segment_mm"])),
                  norm_contract_sha256=contract["contract_sha256"], norm_packs=len(contract["standard_packs"]),
                  corrosion_env=environment, norms_passed=False, cad_preflight_ok=False,
                  cad_error_count=None, bolt_spacing_passed=False, engineering_release=False)
    audit = {}
    try:
        grammar._validate_graph(graph)
        grammar._audit_stock(graph, layout, shop, contract, audit)
        coverage = audit["coverage"]
        spacing = audit["geometry"]["minimum_bolt_spacing_mm"]
        result.update(norm_status=audit["status"], norm_checked=coverage["checked"],
                      norm_unverified=coverage["unverified"],
                      unverified_keys=tuple(c["key"] for c in audit["unverified"]),
                      bolt_spacing_passed=all(spacing[k] > 0 for k in ("edge_mm", "end_mm", "pitch_mm")),
                      norms_passed=bool(audit["norm_preflight_ok"] and coverage["checked"] > 0
                                        and not coverage["failed"] and not audit["request_mismatches"]))
        cad = grammar._cad_preflight(graph, layout, shop["parts"], contract)
        result.update(cad_error_count=cad["error_count"], cad_manifest_sha256=cad["manifest_sha256"],
                      unique_part_families=cad["part_count"],
                      cad_preflight_ok=bool(cad["cad_preflight_ok"] and cad["error_count"] == 0
                                            and cad["structural_graph_sha256"] == shop["design_sha256"]))
    except grammar._PREFLIGHT_ERRORS:
        # Keep diagnostic costs on inadmissible graphs, never grant a missing check.
        result["preflight_failure"] = "cad" if result["norms_passed"] else "norm_or_stock"
    audit3d = obstacle_reconfig._evaluate_parts(shop["parts"], boxes)
    result["obstacle_audit"] = dict(audit3d, passed=audit3d["all_clear"],
                                    min_margin_mm=audit3d["min_margin_mm"] if boxes else None)
    return result


def _site_inventory(graph, row, boxes, contract):
    """Replay a site-specific load book. The registered survey validator requires exactly 216 states."""
    from . import negotiation

    checked(row)
    if (not v4_norms.verify_contract(contract) or contract["status"] != "PASS"
            or contract["contract_sha256"] != row.get("norm_contract_sha256")
            or contract["request"]["span_m"] != graph.bridge.span / 1000
            or contract["request"]["rail_count"] != len(graph.rails.positions)):
        raise ValueError("Unbound site contract")
    # Recompile stock and loads only. No second factorization or solver call.
    data = negotiation.prepare_graph(graph, contract)
    states = negotiation.mechanics.states(data[3])
    labels = {f"{d}/{tag}" for d, tag in states}
    kg = row["kg_by_state"]
    if (not labels or len(labels) != len(states) or set(kg) != labels or row["states"] != len(states)
            or row["clearance_states"] != len(states) + 1
            or row["kg_method"] != "full_dof_signed_kg"
            or row["lambda_cr"] != kg.get(row["kg_state"]) or row["lambda_cr"] != min(kg.values())
            or data[4] != row["physics_sha256"]
            or negotiation._analysis_input_sha256(data) != row["analysis_input_sha256"]):
        raise ValueError("Incomplete or foreign signed site load book")
    projected = normalize_mse(row["mse_raw_pct"])
    if (row["last_mode_hz"] <= 3.30 or row["measurement_seconds"] <= 0 or row["mass_kg"] <= 0
            or any(row[k] != v for k, v in measurements.verdict(row).items())
            or measurements.diagnosis(row).to_dict() != row["diagnosis"]
            or abs(math.fsum(row["mse_raw_pct"].values()) - 100) > 1.e-7
            or set(projected) != set(row["mse_6zone_pct"])
            or any(abs(100*v - row["mse_6zone_pct"][k]) > 1.e-7 for k, v in projected.items())):
        raise ValueError("Inconsistent site measurement or diagnosis")
    for pct in (1, 2):
        for axis in "ZY":
            peak = row[f"peak_{pct}pct"][axis]
            key = "acc_" + axis.lower() + ("_1pct" if pct == 1 else "")
            if peak["damping_pct"] != pct or not 1.35 <= peak["drive"] <= 3.30 or row[key] != peak["acc"]:
                raise ValueError("Incomplete site broadband audit")
    return _audit_inventory(graph, boxes, contract["request"]["corrosion_env"], contract, *data[:2])


def evaluate_five_axis(graph, physics_row, obstacles=(), *, norm_contract=None) -> dict:
    """Bind an actual V4 signed-state measurement to fabrication, norms and static 3-D clearance."""
    row = physics_row
    if (row.get("engineering_release") is not False or row.get("bridge_id") != graph.name
            or row.get("structural_graph_sha256") != graph_sha256(graph)
            or row.get("span_mm") != graph.bridge.span or row.get("wheel_limit_kn") != graph.bridge.wheel_kn):
        raise ValueError("Unbound physical observation")
    boxes = minimum_boxes(graph, obstacles)
    if norm_contract is None:
        validate_measurement(row)
        environment = row.get("corrosion_env", "inland")
        materials = tuple((key, repr(value)) for key, value in sorted(graph.registry().items()))
        result = deepcopy(_inventory(graph, boxes, environment, materials))
    else:
        result = _site_inventory(graph, row, boxes, norm_contract)
    if not math.isclose(result["mass_kg"], _finite(row["mass_kg"]), rel_tol=1e-8, abs_tol=.001):
        raise ValueError("Cut inventory and solver mass disagree")
    ratios = {k: _finite(value) for k, value in row["ratios"].items()}
    risk = float(objectives.f3_disturbance_risk(ratios))
    audit = result["obstacle_audit"]
    margin = audit["min_margin_mm"]
    # No artificial infinite clearance on an unobstructed survey.
    reserve = margin if boxes else _finite(row["structure_min_mm"]) - 150.
    dfm = bool(row["flags"]["dfm"] and result["bolt_spacing_passed"]
               and result["transport_max_mm"] <= 12500. + 1e-6 and result["cad_preflight_ok"])
    physical = bool(row["verified"] and row.get("hard_gates_passed", True) is True
                    and row["lambda_cr"] >= 2.2 and risk <= 1 and not row["failures"])
    passed = physical and dfm and result["norms_passed"] and audit["passed"]
    # The governing capacity/demand ratio gives a bounded deficit even on loss of contact.
    result.update(disturbance_risk=risk, buckling_lambda=float(row["lambda_cr"]),
                  safety_reserve=1./max(risk, 1.e-12)-1., clearance_reserve_mm=float(reserve),
                  obstacle_margin_mm=margin, obstacle_passed=audit["passed"],
                  min_obstacle_clearance_mm=audit["min_clearance_mm"] if boxes else None,
                  wheel_kn=float(row["wheel_kn"]), dfm_passed=dfm, hard_floor_passed=passed,
                  physical_passed=physical, engineering_release=False)
    checked_json(result)
    return result
