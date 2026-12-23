"""Closed JSON Schemas shared by cognition, search and downstream CAD adapters."""
from __future__ import annotations

import json
import math
from typing import Any, Iterable

from jsonschema import Draft202012Validator

from ._physics import GRADES, OBJECTIVES
from .normative_hierarchy import BAND, INDEXED_LIMITS, MINIMA, MAXIMA, STUDY_LIMITS, Tier
from .section_geometry_parser import TIER_1, TIER_2

Json = dict[str, Any]


def closed(properties: Json, optional: Iterable[str] = ()) -> Json:
    return {"type": "object", "additionalProperties": False, "properties": properties,
            "required": [k for k in properties if k not in optional]}


def array(item: Json, size: int | None = None) -> Json:
    data: Json = {"type": "array", "items": item}
    if size is not None:
        data.update(minItems=size, maxItems=size)
    return data


def nullable(item: Json) -> Json:
    return {"anyOf": [item, {"type": "null"}]}


NUMBER = {"type": "number"}
POSITIVE = {"type": "number", "exclusiveMinimum": 0}
NONNEG = {"type": "number", "minimum": 0}
TEXT = {"type": "string"}
STR = {"type": "string", "minLength": 1}
SHA = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
TOPOLOGY = {"type": "string", "enum": ["standard", "FRXFR", "K_BRACE", "X_BRACE"]}
ANGLE = {"type": "number", "minimum": 30, "maximum": 45}
POINT = array(NUMBER, 2)
CONTOUR = closed({"id": STR, "vertices": {**array(POINT), "minItems": 3},
                  "zones": {**array(TEXT), "minItems": 3}})
SECTION = closed({
    "status": {"const": "OK"}, "reasons": array(STR), "source": STR, "source_sha256": SHA,
    "source_kind": STR, "kind": STR, "datum_basis": STR, "scale_mm_per_px": nullable(POSITIVE),
    "soffit_y": NUMBER, "rail_mid_x": NUMBER, "deck_total_width_mm": POSITIVE,
    "bottom_width_mm": POSITIVE, "bottom_segments_mm": array(POINT), "girder_height_mm": POSITIVE,
    "rail_gauge_mm": POSITIVE, "walkway_to_soffit_mm": POSITIVE, "left_rail_elevation_mm": NUMBER,
    "right_rail_elevation_mm": NUMBER, "support_edges": array({"type": "array", "minItems": 2,
        "maxItems": 2, "prefixItems": [STR, {"type": "integer", "minimum": 0}]}, 2),
    "left_arm_mm": POSITIVE, "right_arm_mm": POSITIVE, "obstacle_height_mm": NONNEG,
    "contours": {**array(CONTOUR), "minItems": 1}, "obstacles": array(CONTOUR),
    "obstacle_envelopes": array(array(NUMBER, 4)),
    "guardrail_envelopes": array(array(NUMBER, 4)), "wind_nose_envelopes": array(array(NUMBER, 4)),
    "angle_range_deg": array(ANGLE, 2), "nominal_angle_deg": {"const": 32},
    "recommended_angle_deg": ANGLE, "locked_angle_deg": nullable(ANGLE), "clearance_mm": NUMBER,
    "min_clearance_mm": {"type": "number", "minimum": 150}, "guard_height_mm": POSITIVE,
    "brace_topology": TOPOLOGY, "applicability_tier": {"enum": [TIER_1, TIER_2]},
    "cad_route": {"enum": ["JC_GD_NG_SOLIDWORKS_8_DOMAIN", "STEP_2C_CADQUERY_STEP"]},
    "cad_verified": {"const": False}, "engineering_release": {"const": False},
})
INTENT_SCHEMA = closed({
    "configuration": {"type": "string", "enum": ["fixed", "telescopic", "cable_interference", "tight_curve_torsion"]},
    "stock_material": nullable({"type": "string", "enum": list(GRADES)}),
    "priority_axes": array({"type": "string", "enum": list(OBJECTIVES)}),
    "brace_topology": nullable(TOPOLOGY),
    "allow_gauge_proposals": {"type": "boolean"},
})
def _scalar_limit(key: str) -> Json:
    values = [row[key] for _, _, row in INDEXED_LIMITS if key in row]
    values.extend(v for k, v, _ in STUDY_LIMITS if k == key and isinstance(v, (int, float)))
    if not values:
        return POSITIVE
    return {**POSITIVE, **({"minimum": max(values)} if key in MINIMA else {"maximum": min(values)})}


LIMITS = closed({**{k: _scalar_limit(k) for k in sorted(MINIMA | MAXIMA)},
                 BAND: {**array(array(POSITIVE, 2)), "minItems": 1}},
                optional=("wheel_limit_kn", "allowable_stress_mpa"))
DESIGN_CONTRACT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "title": "DesignContract",
    **closed({
        "version": {"const": "2A.1"}, "task": STR, "engineering_release": {"const": False},
        "section": SECTION, "applicability_tier": {"enum": [TIER_1, TIER_2]},
        "objective_weights": closed({k: {"type": "number", "minimum": 0, "maximum": 1}
                                      for k in OBJECTIVES}),
        "actual_self_mass_kg": nullable(POSITIVE), "crossfall_pct": NONNEG,
        "hard_locks": closed({"rated_payload_kn": {"type": "number", "minimum": 15},
                              "self_mass_cap_kg": nullable(POSITIVE),
                              "material": nullable({"enum": list(GRADES)}),
                              "chord_mm": nullable(array({"type": "integer", "minimum": 1}, 3)),
                              "minimum_arm_mm": NONNEG, "rail_gauge_mm": POSITIVE,
                              "wheel_count": {"enum": [4, 6, 8]}, "topology": TOPOLOGY,
                              "angle_deg": nullable(ANGLE), "limits": LIMITS}),
        "soft_preferences": closed({"self_mass_target_kg": nullable(POSITIVE),
                                    "priority_axes": array({"enum": list(OBJECTIVES)})}),
        "proposal_permissions": closed({key: {"type": "boolean"} for key in
                                        ("rail_gauge", "material", "wheel_count")}),
        "evidence": closed({
            "requirement_contract_version": STR, "section_sha256": SHA, "receipt_sha256": SHA,
            "intent_provider": STR, "model": STR,
            "quantities": array(closed({"field": STR, "source": STR, "text": TEXT})),
            "rules": array(closed({"key": STR, "governing_source_id": STR,
                                   "governing_tier": {"enum": [tier.value for tier in Tier]},
                                   "provenance": TEXT, "badge": {"const": "NORM_DIRECT"}})),
        }),
    }),
}
Draft202012Validator.check_schema(DESIGN_CONTRACT_SCHEMA)
VALIDATOR = Draft202012Validator(DESIGN_CONTRACT_SCHEMA)


def validate_contract(data: Json) -> None:
    json.dumps(data, allow_nan=False)
    VALIDATOR.validate(data)
    if not math.isclose(sum(data["objective_weights"].values()), 1.0, abs_tol=1e-10):
        raise ValueError("objective weights must sum to 1")
    section, locks = data["section"], data["hard_locks"]
    limits = locks["limits"]
    if locks["self_mass_cap_kg"] is not None and data["soft_preferences"]["self_mass_target_kg"] is not None:
        raise ValueError("ambiguous hard and soft mass targets")
    if set(limits) != {r["key"] for r in data["evidence"]["rules"]}:
        raise ValueError("missing or unbound rule source")
    if not all(lo < hi for lo, hi in limits[BAND]) or not any(lo <= 1.5 and hi >= 3 for lo, hi in limits[BAND]):
        raise ValueError("unprotected comfort band")
    if any(limits[mode+"_wind_pa"] + 1e-9 < .625*limits[mode+"_wind_m_s"]**2 for mode in ("work", "park")):
        raise ValueError("design pressure below wind speed requirement")
    if locks["chord_mm"]:
        b, h, t = locks["chord_mm"]
        if min(b, h) <= 2*t:
            raise ValueError("invalid hollow section")
    lo, hi = section["angle_range_deg"]
    if not lo <= section["recommended_angle_deg"] <= hi or (
            locks["angle_deg"] is not None and locks["angle_deg"] != section["recommended_angle_deg"]):
        raise ValueError("angle is outside the recorded envelope")
    if any(len(c["vertices"]) != len(c["zones"]) for c in section["contours"]+section["obstacles"]):
        raise ValueError("missing edge metadata")
    if (section["source_sha256"] != data["evidence"]["section_sha256"]
            or data["applicability_tier"] != section["applicability_tier"]
            or locks["rail_gauge_mm"] != section["rail_gauge_mm"]
            or locks["topology"] != section["brace_topology"]
            or locks["angle_deg"] != section["locked_angle_deg"]
            or limits["min_clearance_mm"] != section["min_clearance_mm"]
            or limits["guard_height_mm"] != section["guard_height_mm"]
            or locks["rated_payload_kn"] < limits["rated_payload_min_kn"]
            or section["clearance_mm"] < limits["min_clearance_mm"]
            or not limits["headroom_min_mm"] <= section["walkway_to_soffit_mm"] <= limits["headroom_max_mm"]
            or ((section["applicability_tier"] == TIER_1) != (section["cad_route"] == "JC_GD_NG_SOLIDWORKS_8_DOMAIN"))):
        raise ValueError("contract disagrees with the confirmed section")
