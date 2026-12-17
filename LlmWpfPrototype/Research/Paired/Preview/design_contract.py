"""Canonical design files and evidence-based acceptance for both desktop and experiments."""

from dataclasses import asdict, fields

from decimal import Decimal

import hashlib

import json

import math

from pathlib import Path

import re

from envelope_solver import BridgeCrossSectionInput

GRAVITY = Decimal("9.80665")

CONTRACT_VERSION = 2

def load_to_kn(value, unit):
    factors = {"kn": Decimal(1), "n": Decimal("0.001"),
               "kg": GRAVITY / 1000, "公斤": GRAVITY / 1000,
               "吨": GRAVITY, "t": GRAVITY}
    number = Decimal(str(value))
    if not number.is_finite() or number <= 0 or unit.lower() not in factors:
        raise ValueError("Invalid rated load or unit")
    return float(number * factors[unit.lower()])

def normalize_requirement_load(parsed, text):
    """Preserve the model response separately and convert explicit loads with standard gravity."""
    result = dict(parsed)
    value, unit = parsed.get("rated_load_value"), parsed.get("rated_load_unit")
    explicit = re.search(r"(?:额定(?:总)?(?:载荷|载重|荷载|载)|(?:总)?(?:载荷|载重|荷载))[^\d]{0,12}(\d+(?:\.\d+)?)\s*(kN|KN|kn|kg|公斤|吨|t|N)", text)
    if explicit:
        value, unit = explicit.groups()
    if value is not None and unit:
        result["rated_load_kn"] = load_to_kn(value, unit)
    return result

def normalize_design(payload):
    if payload.get("schema") not in (1, CONTRACT_VERSION):
        raise ValueError("Unsupported design schema")
    raw_bridge = payload["bridge"]
    bridge = {}
    for field in fields(BridgeCrossSectionInput):
        name = field.name
        pascal = "".join(part.capitalize() for part in name.split("_"))
        present = [key for key in (name, pascal) if key in raw_bridge]
        if len(present) == 2 and raw_bridge[present[0]] != raw_bridge[present[1]]:
            raise ValueError(f"Conflicting bridge aliases: {name}")
        if present:
            bridge[name] = raw_bridge[present[0]]
    bridge.setdefault("name", "CrossSectionDesign")
    bridge = asdict(BridgeCrossSectionInput(**bridge))
    # JSON serializers may emit 4200 or 4200.0 for the same physical dimension.
    bridge = {key: float(value) if isinstance(value, (int, float)) and not isinstance(value, bool)
              else value for key, value in bridge.items()}
    from project_loads import wind_pa
    if bridge["wind_q_pa"] is None:
        bridge.pop("wind_q_pa")  # preserve the hashes of archived geometry-only designs
    else:
        bridge["wind_q_pa"] = wind_pa(bridge["wind_q_pa"], required=True)
    if any(k in payload for k in ("wind_q_pa","wind_pa","WindQPa","WindPressurePa")):
        raise ValueError("Wind pressure belongs to bridge.wind_q_pa")
    if any(k in raw_bridge for k in ("wind_pa","WindPressurePa","wind_speed","wind_pressure_pa")):
        raise ValueError("Use wind_q_pa in Pa. Other weather inputs require review.")
    targets = bridge.get("inspection_targets")
    if targets is not None:
        if set(targets) - {"soffit", "web", "wing_soffit"}:
            raise ValueError("Unsupported inspection target")
        bridge["inspection_targets"] = sorted(set(targets))
    
    profile = None
    if "material_profile" in payload:
        raise ValueError("仅支持 Q355B 标准截面。")
        if profile["truss"] != payload["material"]:
            raise ValueError("Conflicting truss material codes")
    elif any(k in payload for k in ("plate_material", "plate_material_code", "plate_mm", "plateMaterialCode")):
        raise ValueError("Specify the plate in material_profile")
    n1, n2 = payload["n1"], payload["n2"]
    b, h, t = payload["chord_mm"]
    web, col = payload["web_mm"], payload["col70_mm"]
    load = bridge["rated_load_kn"]
    if (type(n1) is not int or type(n2) is not int or n1 not in range(2, 8)
            or n2 not in range(3, 8) or (profile is None and payload["material"] != "Q355B")):
        raise ValueError("Invalid topology or material")
    values = (b, h, t, web, col, load)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("Design dimensions and rated load must be positive finite numbers")
    if 2*t >= min(b, h) or 2*web >= 50 or 2*col >= 70:
        raise ValueError("Invalid hollow section")
    from fixed_span import fixed_delta,layout_spec
    delta=fixed_delta(n1,n2,bridge)
    if ("inner_delta_mm" in payload and payload["inner_delta_mm"]!=delta
        or "fixed_span" in payload and payload["fixed_span"]!=layout_spec(n1,n2,delta)):
        raise ValueError("Conflicting fixed midspan and locked bridge gauge")
    from bridge_outline import outline_data,custom_bridge
    shape=outline_data(payload.get("outline"),bridge)
    if "left" in shape:
        bridge=custom_bridge(bridge,shape)
    arm = payload.get("arm_delta_mm",0.0)
    if type(arm) not in (int,float) or not math.isfinite(arm) or abs(arm)>100:
        raise ValueError("arm_delta_mm must be finite and within the research interval [-100,100]")
    return {"schema": CONTRACT_VERSION, "n1": n1, "n2": n2,
            **({"arm_delta_mm":float(arm)} if arm else {}),
            **({"outline":shape} if shape else {}),
            **({"fixed_span":layout_spec(n1,n2,delta)} if delta else {}),
            "chord_mm": [float(b), float(h), float(t)], "web_mm": float(web),
            "col70_mm": float(col), "material": payload["material"], "bridge": bridge,
            **({"material_profile": profile} if profile is not None else {})}

def design_bytes(payload):
    return json.dumps(normalize_design(payload), ensure_ascii=False, sort_keys=True,
                      indent=2, allow_nan=False).encode("utf-8")

def design_hash(payload):
    return hashlib.sha256(design_bytes(payload)).hexdigest()
