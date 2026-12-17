"""Resolve the four material zones of a variable-span design from the desktop catalog."""
import hashlib
import json
import math
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[2] / "LlmWpfPrototype/Config/material-catalog.json"
ZONES = {"truss": "Truss", "portal": "Portal", "guard": "Guardrail", "plate": "WalkwayPlate"}


def resolve_profile(profile):
    cards = {m["code"].upper(): m for m in json.loads(CATALOG.read_bytes())["materials"]}
    result = {}
    for zone, usage in ZONES.items():
        code = profile.get(zone)
        if not isinstance(code, str) or code.strip().upper() not in cards:
            raise ValueError(f"Material card required for {zone}: {code}")
        card = cards[code.strip().upper()]
        if usage not in card["allowedZones"] or (zone in ("truss", "guard") and not card["isWeldable"]):
            raise ValueError(f"Unsupported material for {zone}: {code}")
        result[zone] = card
    if result["portal"]["family"] != "Steel":
        raise ValueError("The current portal model requires a structural steel card")
    if (result["truss"]["family"] == "Aluminum") != (result["guard"]["family"] == "Aluminum"):
        raise ValueError("Truss and guard welded joint requires compatible material families")
    return result


def normalize_profile(profile):
    cards = resolve_profile(profile)
    permitted = {*ZONES, "plate_mm", "p16_mm", "cards_sha256"}
    if set(profile) - permitted:
        raise ValueError("Unknown field in material profile")
    sizes = profile.get("plate_mm")
    if not isinstance(sizes, (list, tuple)) or len(sizes) != 3 or any(
            type(t) not in (float, int) or not math.isfinite(t) or t <= 0 for t in sizes):
        raise ValueError("Three positive plate thicknesses required (mid, stair, kick)")
    platform = profile.get("p16_mm")
    if platform is not None and (type(platform) not in (float,int) or not math.isfinite(platform) or platform<=0):
        raise ValueError("Invalid platform plate thickness")
    digest = hashlib.sha256(json.dumps(cards, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if profile.get("cards_sha256", digest) != digest:
        raise ValueError("Frozen material cards differ from current desktop catalog")
    return {**{k: v["code"] for k, v in cards.items()}, "plate_mm": list(map(float, sizes)), "cards_sha256": digest,
            **({"p16_mm":float(platform)} if platform is not None and platform!=sizes[1] else {})}
