"""Single binding table for contract decisions and audit measurements."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re

from IntelligentDesignEngine.normative_hierarchy import Tier

from .registry import NormativeRegistry, require


@dataclass(frozen=True, slots=True)
class Bound:
    key: str
    field: str
    category: str
    unit: str
    direction: str
    baseline: float | bool
    tier: Tier
    rule_id: str
    standard_code: str
    clause_ref: str
    provenance_tier: str

    def accepts(self, actual, limit, *, proposal=False) -> bool:
        """The same strict upper bound is legal to propose, but not to measure."""
        if self.unit == "IP":
            # The two digits are independent. Immersion alone does not prove jet protection.
            solid, water = divmod(int(actual), 10)
            dust, spray = divmod(int(limit), 10)
            return solid >= dust and (water == spray or spray <= water <= 6)
        if self.direction == "required":
            return actual is True
        if self.direction == "eq":
            return actual == limit
        if self.direction == "max":
            return actual <= limit
        if self.direction == "lt":
            return actual <= limit if proposal else actual < limit
        if self.direction == "gt":
            return actual >= limit if proposal else actual > limit
        return actual >= limit

    def trace(self, value) -> dict:
        symbol = {"min": "≥", "max": "≤", "eq": "=", "lt": "<", "gt": ">", "required": "="}
        def display(v):
            if type(v) is bool:
                return "true" if v else "false"
            return f"IP{v:g}" if self.unit == "IP" else f"{v:g} {self.unit}".strip()

        text = f"{self.field} {symbol[self.direction]} {display(value)}"
        if self.key == "cage_required_height_mm":
            text = f"梯高 ≥ {display(value)} 时须有护笼"
        if self.key == "fillet_min_mm":
            text += "，并按计算板厚和动载条件从严取表值"
        if value != self.baseline:
            text += f"（原基线 {display(self.baseline)}）"
        return {
            "item_id": "TR-" + self.key.removesuffix("_mm").replace("_", "-").upper(),
            "category": self.category, "parameter": self.key, "standard_code": self.standard_code,
            "clause_ref": self.clause_ref, "rule_id": self.rule_id, "limit_text": text,
            "provenance_tier": self.provenance_tier,
        }


def number(value, key: str) -> float:
    require(type(value) in (int, float) and math.isfinite(value), f"expected finite number: {key}")
    return float(value)


def parse_value(bound: Bound, value):
    if bound.direction == "required":
        require(type(value) is bool, f"expected boolean: {bound.key}")
        return value
    if bound.unit == "IP":
        if isinstance(value, str):
            match = re.fullmatch(r"(?:IP)?([0-6][0-9])", value.strip(), re.I)
            require(match is not None, f"invalid IP code: {bound.key}")
            value = int(match[1])
        value = number(value, bound.key)
        require(value.is_integer() and 0 <= value <= 69, f"invalid IP code: {bound.key}")
        return int(value)
    value = number(value, bound.key)
    if bound.unit in ("次", "级"):
        require(value.is_integer(), f"expected integer: {bound.key}")
    return value


MODULES = ("anti_derail_hooks", "wind_lock_clamps", "drive_motor_mounts", "end_buffers_and_limits")
BOLT_DISTANCES = {
    "bolt_end_dist_ratio_d0": "bolt_end_distance_mm",
    "bolt_edge_dist_ratio_d0": "bolt_edge_distance_mm",
    "bolt_pitch_min_ratio_d0": "bolt_pitch_mm",
}
INTERVALS = ("headroom", "clear_width", "ladder_width", "ladder_rung_pitch",
             "cage_start_height", "cage_diameter")

# Project screening profiles, not a universal thickness prescription by ISO class.
# Keep the public helper cheap enough to use per part. Binding checks the sealed DFT.
_CORROSION_PROFILES = {
    alias: (env, alias.upper() if alias in grades else None, dft)
    for env, dft, names, grades in (
        ("inland", 240, ("内陆", "一般大气"), ("c2", "c3")),
        ("industrial", 280, ("工业", "工业大气"), ("c4",)),
        ("coastal", 320, ("沿海", "海洋"), ("c5", "c5-m", "c5-i", "c5m", "c5i", "cx")),
    )
    for alias in (env, *names, *grades)
}


def corrosion_profile(value: str) -> tuple[str, str | None, int]:
    key = value.strip().casefold() if isinstance(value, str) else ""
    require(key in _CORROSION_PROFILES, "unknown corrosion_env")
    return _CORROSION_PROFILES[key]


def bind_limits(registry: NormativeRegistry, environment: str) -> dict[str, Bound]:
    """All numeric values come from the sealed index, including project screening floors."""
    environment, _, dft = corrosion_profile(environment)
    bounds = {}

    def bind(key, rule_id, category, unit="mm", direction="min", *, field=None,
             source=None, clause=None, project=False):
        rule = registry.get(rule_id)
        params = rule["requirements"] if direction == "required" else rule["numeric_limits"]
        value = params[source or key]
        require(key not in bounds, f"duplicate limit: {key}")
        bounds[key] = Bound(
            key, field or key, category, unit, direction, value,
            Tier.ENTERPRISE if project else Tier.NATIONAL, rule_id, rule["standard_code"],
            clause or rule["clause"], rule["provenance_tier"],
        )

    for name, rule in zip(INTERVALS, ("JT1430-01", "JT1430-01", "V4-LADDER-WIDTH",
                                      "V4-LADDER-PITCH", "V4-CAGE-START", "V4-CAGE-DIAMETER")):
        for side in ("min", "max"):
            bind(f"{name}_{side}_mm", rule, "geometry" if rule == "JT1430-01" else "ladder",
                 direction=side, field=name + "_mm", clause="4.3 表2" if rule == "JT1430-01" else None)
    # Lowering the trigger makes protection mandatory sooner.
    bind("cage_required_height_mm", "V4-CAGE-START", "ladder", direction="max",
         field="ladder_height_mm", project=True)
    for key in ("guard_height_mm", "kickplate_height_mm", "entrance_kickplate_height_mm"):
        bind(key, "JT1430-EXT-GUARD", "guard")
    bind("guard_gap_max_mm", "JT1430-EXT-GUARD", "guard", direction="lt", field="guard_gap_mm")
    bind("guard_horizontal_load_n_per_m", "V4-GUARD", "guard", "N/m", project=True)
    bind("work_wind_m_s", "JT1430-02", "wind", "m/s", clause="5.1.4")
    bind("park_wind_m_s", "V4-PARK-WIND", "wind", "m/s", source="park_wind_m_s_baseline", project=True)
    bind("park_wind_pa", "V4-PARK-PRESSURE", "wind", "Pa", source="park_wind_pa_baseline", project=True)
    bind("hanger_pullout_safety_factor_min", "V4-HANGER", "interface", "1",
         field="hanger_pullout_safety_factor", project=True)
    bind("rated_payload_min_kn", "JT1430-02", "load", "kN", field="rated_payload_kn", clause="5.1.3")
    bind("point_load_min_kn", "JT1430-02", "load", "kN", field="point_load_kn", clause="5.1.3")
    for key in ("dynamic_load_factor", "static_load_factor"):
        bind(key, "JT1430-EXT-" + key.split("_")[0].upper(), "factory", "倍")
    bind("dynamic_cycles", "JT1430-EXT-DYNAMIC", "factory", "次")
    bind("static_hold_minutes", "JT1430-EXT-STATIC", "factory", "min")
    for dim in ("length", "width", "height"):
        bind(f"highway_transport_{dim}_max_mm", "V4-TRANSPORT", "transport",
             direction="max", field=f"transport_{dim}_mm")
    for key in BOLT_DISTANCES:
        bind(key, "GB50017-EXT-SPACING", "bolts", "d0")
    bind("m20_hole_diameter_mm", "V4-M20", "bolts", direction="eq", field="bolt_hole_diameter_mm",
         project=True)
    bind("m20_10_9s_pretension_kn", "GB50017-EXT-PRETENSION", "bolts", "kN", "eq",
         field="bolt_pretension_kn")
    bind("wrench_clearance_min_mm", "V4-WRENCH", "bolts", field="wrench_clearance_mm", project=True)
    bind("bolt_grade_exclusive_min", "JT1430-EXT-FASTENERS", "bolts", "性能等级", "gt", field="bolt_grade")
    bind("coating_dft_um", "V4-DFT", "coating", "μm", source=f"coating_dft_{environment}_um", project=True)
    require(bounds["coating_dft_um"].baseline == dft, "coating profile differs from V4-DFT")
    bind("fillet_min_mm", "GB50661-EXT-FILLET", "weld", source="fillet_thin_static_mm",
         field="fillet_weld_mm")
    bind("fatigue_fillet_grade_max", "GB50661-EXT-GRADE", "weld", "级", "max", field="weld_grade")
    for component in ("control_cabinet", "motor", "button_box"):
        bind(component + "_ip_min", "JT1430-EXT-IP", "electrical", "IP", field=component + "_ip")

    # The four production-module names denote project implementations. Presence alone
    # is not evidence of braking performance, emergency recovery or an interlock test.
    for key, suffix, source in (
        ("anti_derail_hooks", "DERAIL", "anti_derail_required"),
        ("wind_lock_clamps", "LOCK", "parking_lock_required"),
        ("drive_motor_mounts", "BRAKE", "independent_brake_required"),
        ("end_buffers_and_limits", "LIMITS", "end_limits_required"),
        ("independent_brake_required", "BRAKE", None),
        ("rail_brake_required", "DERAIL", None),
        ("emergency_recovery_required", "ESCAPE", None),
        ("estop_required_each_station", "ESTOP", None),
        ("wind_interlock_required", "ESTOP", None),
        ("zinc_chromate_required", "FASTENERS", None),
        ("bolt_coating_required", "FASTENERS", None),
        ("no_residual_deformation", "STATIC", None),
    ):
        bind(key, "JT1430-EXT-" + suffix, "safety" if key in MODULES else {
            "FASTENERS": "bolts", "ESTOP": "electrical", "STATIC": "factory"
        }.get(suffix, "safety"), "", "required", source=source, project=key in MODULES)
    return bounds
