"""Finite, transparent concept screen. No training data, posterior or solver calls."""
from __future__ import annotations

import importlib
import math
import sys
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from threading import RLock
from types import ModuleType
from typing import Any, Mapping

from . import CH5
from .normative_hierarchy import BAND, KnowledgeBase, NormativeAdjudicationReceipt
from .section_geometry_parser import BridgeSectionEnvelope, SHOULDER_MM, TIER_1, mother_layout

Json = dict[str, Any]
Spec = tuple[int, int, int]
SPECS: tuple[Spec, ...] = ((70, 70, 5), (70, 70, 6), (80, 80, 5), (80, 85, 5), (80, 100, 6),
                            (90, 90, 5), (100, 100, 6), (100, 120, 6), (120, 120, 8), (100, 150, 8))
GRADES = ("Q355B", "6061-T6", "Q460C")
G = 9.80665
DEPTH = 1200.0
WEB_AREA = 900.0
PANEL = 1220.0
WHEEL_KG = 40.0
WIND_CX = 1.30
CG_M = 2.0
WHEEL_IMBALANCE = 1.10
OBJECTIVES = ("mass", "stiffness", "overturning_safety", "wheel_pressure", "obstacle_reach",
              "cost", "stock_lead_time")
_IMPORT_LOCK = RLock()


@lru_cache(maxsize=2)
def legacy_module(name: str) -> ModuleType:
    """Resolve the two legacy entry points by location, restoring the search path."""
    if name not in {"pigp_calibrated_v4", "requirement_contract"}:
        raise ValueError("unexpected legacy entry")
    folder = CH5 if name == "pigp_calibrated_v4" else CH5 / "v2_1"
    with _IMPORT_LOCK:
        sys.path.insert(0, str(folder))
        try:
            mod = importlib.import_module(name)
            if not mod.__file__ or (folder / (name + ".py")).resolve() != Path(mod.__file__).resolve():
                raise ImportError("foreign legacy module on search path")
            return mod
        finally:
            sys.path.remove(str(folder))


@dataclass(frozen=True, slots=True)
class ScreenInputs:
    rated_payload_kn: float
    crossfall_pct: float = 0
    actual_self_mass_kg: float | None = None
    hard_mass_cap_kg: float | None = None
    preferred_mass_cap_kg: float | None = None
    material_lock: str | None = None
    chord_lock: Spec | None = None
    minimum_arm_mm: float = 0
    wheel_count: int = 4
    allow_gauge_proposals: bool = False
    allow_material_proposals: bool = True
    allow_wheel_proposals: bool = True


@dataclass(frozen=True, slots=True)
class Candidate:
    material: str
    chord_mm: Spec
    topology: str
    gauge_mm: float
    wheels: int
    arm_mm: float
    angle_deg: float
    mass_kg: float
    mass_prior_kg: float
    mass_inventory: Json
    indicators: dict[str, float]
    utilization: dict[str, float]
    screening_failures: tuple[str, ...]
    objectives: dict[str, float]
    objective_score: float
    engineering_release: bool = False

    def to_dict(self) -> Json:
        return asdict(self)


def _arm_layout(arm_mm: float, angle_deg: float) -> tuple[int, bool, float]:
    along = (arm_mm-SHOULDER_MM)/math.cos(math.radians(angle_deg))
    units = max(2, round(10 + 2*(along-6375)/PANEL))
    return units//2, bool(units % 2), along - 6375 - (units/2-5)*PANEL


def mass_inventory(section: BridgeSectionEnvelope, grade: str, spec: Spec, wheels: int,
                   arm_min: float, steel_plate: float, steel_stair: float) -> Json:
    """Use the design inventory (m_prior), never the APDL density observation offset."""
    b, h, t = spec
    gauge, angle = float(section.rail_gauge_mm), float(section.recommended_angle_deg)
    # For a half-step tie use the larger bay count so 2625 mm can use
    # three bays at the admissible -262.5 mm per-side compensation.
    n1 = max(2, math.floor(gauge/1050 + .5))
    left = _arm_layout(max(arm_min, float(section.left_arm_mm)), angle)
    right = _arm_layout(max(arm_min, float(section.right_arm_mm)), angle)
    if section.applicability_tier == TIER_1:
        layout = mother_layout(section)
        if layout is None:
            raise ValueError("no admissible JC-GD-NG layout")
        n1, n2, extra = layout
        left = right = (n2, False, extra)
    sample = {"material": grade, "n1": n1, "inner_delta_mm": (gauge-1050*n1)/2,
              "n2_left": left[0], "n2_right": right[0], "half_bay_left": left[1],
              "half_bay_right": right[1], "arm_delta_mm": (left[2]+right[2])/2,
              "arm_angle_deg": angle, "brace_topology": section.brace_topology,
              "upper_b": b, "upper_h": h, "upper_t": t, "t_plate_mid": max(4, steel_plate),
              "t_plate_inc": max(4, steel_plate, steel_stair),
              "portal7_offset_mm": h-85+5 if h > 85 else 0}
    result = legacy_module("pigp_calibrated_v4").mass_components(sample)
    if any(v < 0 for v in result["steel_components_kg"].values()):
        raise ValueError("mass takeoff outside supported range")
    # Supplement v4's standard web length. No automatic stiffness credit for a new joint.
    diagonal = math.hypot(PANEL, DEPTH)
    extra_length = {"standard": 0, "FRXFR": 0, "X_BRACE": diagonal,
                    "K_BRACE": 2*math.hypot(PANEL, DEPTH/2)-diagonal}[section.brace_topology]
    panels = n1+left[0]+right[0]+left[1]+right[1]
    brace = 2 * panels * extra_length * WEB_AREA * 7.85e-6 * result["rho_ratio"]
    deck_top = max(c.bounds[3] for c in section.contours)
    tower_extension = max([0.0] + [c.bounds[3]-deck_top for c in section.obstacles])
    tower = 4 * tower_extension * WEB_AREA * 7.85e-6
    extra_guard = max(0.0, section.guard_height_mm-1200) * 2 * (panels+1) * WEB_AREA * 7.85e-6
    return {"sample": sample, "left_residual_mm": left[2], "right_residual_mm": right[2],
            "m_prior_kg": result["m_prior"], "fixed_steel_kg": result["m_fixed_steel"],
            "truss_kg": result["m_switched_truss"] * result["rho_ratio"], "brace_extra_kg": brace,
            "tower_extension_mm": tower_extension, "tower_extra_kg": tower, "guard_extra_kg": extra_guard,
            "tower_base_kg": result["steel_components_kg"]["tower"], "running_gear_kg": wheels*WHEEL_KG,
            "screen_mass_kg": result["m_prior"]+brace+tower+extra_guard+wheels*WHEEL_KG,
            "basis": "pigp_calibrated_v4.mass_components.m_prior + explicit study allowances"}


def _reactions(gauge: float, arm: float, eccentricity: float, dead: float, payload: float,
               slope: float, work: float, park: float, wheels: int) -> dict[str, float]:
    """Units kN and m. Envelope both signs of wind, crossfall and end load."""
    half, tip = gauge/2, payload/2
    dead_bias = dead*(eccentricity + slope*CG_M)
    live_bias = tip*(half+arm) + payload*slope*CG_M
    gravity = dead*half-dead_bias
    stabilizing = gravity + tip*half
    overturning = tip*arm + payload*slope*CG_M
    work_kq = stabilizing / (overturning+work)
    park_kq = gravity / park
    reaction_work = (dead+payload)/2 + (dead_bias+live_bias+work)/gauge
    reaction_park = dead/2 + (dead_bias+park)/gauge
    return {"kq": min(work_kq, park_kq), "work_kq": work_kq, "park_kq": park_kq,
            "work_resisting_knm": stabilizing, "work_overturning_knm": overturning+work,
            "work_wind_knm": work, "park_wind_knm": park,
            "factored_reserve_knm": min(stabilizing-1.5*overturning, stabilizing-1.3*overturning-work,
                                        gravity-1.2*park),
            "min_rail_reaction_kn": min(dead+payload-reaction_work, dead-reaction_park),
            "wheel_kn": WHEEL_IMBALANCE*max(reaction_work, reaction_park)/(wheels/2)}


def _fabrication_cost(inv: Json, mat: Mapping[str, float], steel: Mapping[str, float]) -> float:
    variable = inv["truss_kg"] + inv["brace_extra_kg"]
    fixed = inv["screen_mass_kg"] - variable
    return (variable * mat["unitPriceRmbPerTonne"] * mat["fabricationMultiplier"]
            + fixed * steel["unitPriceRmbPerTonne"] * steel["fabricationMultiplier"]) / 1000


def evaluate(section: BridgeSectionEnvelope, req: ScreenInputs, rules: NormativeAdjudicationReceipt,
             kb: KnowledgeBase, grade: str, spec: Spec, wheels: int, weights: Mapping[str, float]) -> Candidate:
    """One concept, including pure payload deflection and a separate dead-load strength check."""
    b, h, t = spec
    mat = kb.materials[grade]
    e = mat["elasticModulusMpa"]
    gauge = float(section.rail_gauge_mm)
    left = max(float(section.left_arm_mm), req.minimum_arm_mm)
    right = max(float(section.right_arm_mm), req.minimum_arm_mm)
    if section.applicability_tier == TIER_1:
        layout = mother_layout(section)
        if layout is None:
            raise ValueError("no admissible JC-GD-NG layout")
        _, n2, extra = layout
        left = right = SHOULDER_MM + (6375+1220*(n2-5)+extra)*45/53
    arm = max(left, right)
    length = left + right + gauge
    inv = mass_inventory(section, grade, spec, wheels, req.minimum_arm_mm,
                         rules.limit("steel_plate_mm"), rules.limit("steel_stair_mm"))
    m = inv["screen_mass_kg"]
    # If a measured mass is supplied, do not count unconfirmed extra ballast as restoring force.
    lower_mass = min(m, req.actual_self_mass_kg or m)
    upper_mass = max(m, req.actual_self_mass_kg or m)
    dead, live = upper_mass*G/1000, req.rated_payload_kn
    slope = abs(req.crossfall_pct)/100
    net_area = .30*length*DEPTH/1e6 + 2*.60*(2+inv["tower_extension_mm"]/1000)
    work, park = (rules.limit(mode+"_wind_pa") * WIND_CX * net_area * CG_M/1000
                  for mode in ("work", "park"))
    reactions = [_reactions(gauge/1000, arm/1000, abs(left-right)/2000, mass*G/1000, live,
                            slope, work, park, wheels) for mass in (lower_mass, upper_mass)]
    indicators = dict(reactions[0])
    indicators["wheel_kn"] = max(r["wheel_kn"] for r in reactions)
    for k in ("min_rail_reaction_kn", "factored_reserve_knm", "kq"):
        indicators[k] = min(r[k] for r in reactions)
    indicators["work_wind_margin_to_kq_pa"] = (
        indicators["work_resisting_knm"]/rules.limit("min_kq") - indicators["work_overturning_knm"]
    ) * rules.limit("work_wind_pa") / work
    # Four identical hollow chords, in two planes, with effective depth DEPTH.
    area = b*h - (b-2*t)*(h-2*t)
    local_i = (b*h**3 - (b-2*t)*(h-2*t)**3)/12
    weak_i = (h*b**3 - (h-2*t)*(b-2*t)**3)/12
    inertia = 4 * (local_i + area*(DEPTH/2)**2)
    ei = e * inertia
    tip = live*500  # N, 50% at one end and 50% between the rails
    shear_per_mm = math.hypot(PANEL, DEPTH)**3/(2*PANEL*e*WEB_AREA*DEPTH**2)
    arm_compliance = arm**3/(3*ei) + arm*shear_per_mm
    tip_defl = tip*arm_compliance
    mid_defl = (tip*gauge**3/(48*ei) + tip*arm*gauge**2/(16*ei) +
                tip*gauge*shear_per_mm/4)
    # Preserve the original steel task floor on material swaps, even for an Al truss.
    tip_div, mid_div = rules.limit("cantilever_divisor"), rules.limit("midspan_divisor")
    if grade == "6061-T6":
        tip_div = max(tip_div, rules.limit("al_cantilever_divisor"))
        mid_div = max(mid_div, rules.limit("al_midspan_divisor"))
    tip_limit, mid_limit = arm/tip_div, gauge/mid_div
    tower_mass = inv["tower_base_kg"]/2 + inv["tower_extra_kg"]
    distributed = max(0, upper_mass-inv["running_gear_kg"]-2*tower_mass)*arm/length
    end_force = tower_mass*G + tip
    bending = (end_force + .5*distributed*G)*arm + work*1e6
    mid_bending = live*1000*gauge/4 + dead*1000*gauge/8
    stress = max(bending, mid_bending) * (DEPTH+h)/2 / inertia
    allowable = min(mat["allowableComboAMpa"], mat["weldedHazStrengthMpa"]/1.48)
    if "allowable_stress_mpa" in rules.decisions:
        allowable = min(allowable, rules.limit("allowable_stress_mpa"))
    euler = math.pi**2 * e * min(local_i, weak_i)/(PANEL**2 * area * 1.48)
    stability_limit = 1/(1/allowable + 1/euler)
    # A lumped first-mode indicator, with and without tip payload. Not a modal analysis.
    def frequency(inertial_mass: float) -> float:
        return math.sqrt(1000/(arm_compliance*inertial_mass))/(2*math.pi)

    f_min = frequency(tower_mass + .236*distributed + tip/G)
    f_max = frequency(tower_mass + .236*distributed)
    forbidden = rules.decisions[BAND].governing_value
    intersects = any(f_min <= hi and f_max >= lo for lo, hi in forbidden)
    deflection_reserve = (end_force + .375*distributed*G + work*1000/CG_M)*arm_compliance
    clear = float(section.clearance_mm) - deflection_reserve
    indicators.update({"rated_payload_kn": live, "work_wind_pa": rules.limit("work_wind_pa"),
                       "park_wind_pa": rules.limit("park_wind_pa"), "wind_area_m2": net_area,
                       "cantilever_mm": tip_defl, "cantilever_limit_mm": tip_limit,
                       "midspan_mm": mid_defl, "midspan_limit_mm": mid_limit, "chord_area_mm2": area,
                       "bending_only_min_i_mm4": tip*arm**3/(3*e*tip_limit), "effective_i_mm4": inertia,
                       "stress_mpa": stress, "allowable_mpa": allowable, "stability_limit_mpa": stability_limit,
                       "estimated_loaded_hz": f_min, "estimated_empty_hz": f_max,
                       "static_clearance_mm": float(section.clearance_mm), "movement_allowance_mm": deflection_reserve,
                       "screened_clearance_mm": clear, "comparison_mass_kg": upper_mass,
                       "cost_proxy_rmb": _fabrication_cost(inv, mat, kb.materials["Q355B"])})
    utils = {"cantilever": tip_defl/tip_limit, "midspan": mid_defl/mid_limit,
             "stress": stress/allowable/rules.limit("stress_utilization"),
             "stability": stress/stability_limit/rules.limit("stability_utilization"),
             "clearance": max(section.min_clearance_mm, rules.limit("min_clearance_mm"))/max(.001, clear),
             "kq": rules.limit("min_kq")/max(.001, indicators["kq"])}
    if "wheel_limit_kn" in rules.decisions:
        utils["wheel"] = indicators["wheel_kn"]/rules.limit("wheel_limit_kn")
    if req.hard_mass_cap_kg is not None:
        utils["mass"] = upper_mass/req.hard_mass_cap_kg
    failures = [k for k, v in utils.items() if v > 1]
    if (abs(inv["sample"]["inner_delta_mm"]) > 262.5 or
            (inv["sample"]["n1"] < 3 and abs(inv["sample"]["inner_delta_mm"]) > 1e-6)):
        failures.append("gauge_layout")
    for flag, failed in (("frequency", intersects), ("uplift", indicators["min_rail_reaction_kn"] <= 0),
                         ("factored_moment", indicators["factored_reserve_knm"] < 0)):
        if failed:
            failures.append(flag)
    objectives = {"mass": upper_mass/(req.preferred_mass_cap_kg or req.hard_mass_cap_kg or 6000),
                  "stiffness": max(utils["cantilever"], utils["midspan"]),
                  "overturning_safety": utils["kq"], "wheel_pressure": utils.get("wheel", indicators["wheel_kn"]/30),
                  "obstacle_reach": utils["clearance"], "cost": indicators["cost_proxy_rmb"]/75000,
                  "stock_lead_time": {"Q355B": .25, "Q460C": .65, "6061-T6": 1.0}[grade]
                                     + .25*(section.brace_topology != "standard") + .05*(wheels-4)}
    score = math.fsum(weights[k]*v for k, v in objectives.items())
    return Candidate(grade, spec, section.brace_topology, gauge, wheels, arm,
                     float(section.recommended_angle_deg), m, inv["m_prior_kg"], inv,
                     indicators, utils, tuple(failures), objectives, score)
