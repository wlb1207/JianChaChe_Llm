"""Resolve the four material zones of a variable-span design from the desktop catalog."""
import hashlib
import json
import math
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[2] / "LlmWpfPrototype/Config/material-catalog.json"
ZONES = {"truss": "Truss", "portal": "Portal", "guard": "Guardrail", "plate": "WalkwayPlate"}


def material_cards():
    cards = {m["code"].upper(): m for m in json.loads(CATALOG.read_bytes())["materials"]}
    # Legacy Q460D is a separate research hypothesis. GB/T 1591-2018
    # distinguishes N/M delivery states. Do not silently relabel a Q460C.
    cards.setdefault("Q460D", dict(code="Q460D", family="Steel",
        standardRef="GB/T 1591-2008 Q460D, t<=16 mm; legacy research only",
        elasticModulusMpa=206000., poissonRatio=.28, densityKgPerM3=7850.,
        yieldStrengthMpa=460., tensileStrengthMpa=550., weldedHazStrengthMpa=460.,
        minWallModerateMm=4., allowedZones=["Truss","Portal","Flange"],
        isWeldable=True, delivery_state_review_required=True, engineering_release=False,
        **{"allowableCombo"+k+"Mpa":round(460./n,1) for k,n in zip("ABC",(1.48,1.34,1.22))}))
    return cards


def resolve_profile(profile):
    cards = material_cards()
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


def strength_reference(card):
    """Separate the catalogue allowables from a basic-strength sensitivity check.

    The locked studies used the catalogue. Use the declared minimum tensile
    strength for GB/T 3811 Eq. (28), without changing that historical basis.
    No steel correction is applied to a heat-affected aluminium section.
    """
    from load_cases import COMBOS
    fy, fu = card["yieldStrengthMpa"], card["tensileStrengthMpa"]
    if not all(math.isfinite(x) and x > 0 for x in (fy, fu)):
        raise ValueError("Missing strength reference")
    steel = card["family"] == "Steel"
    high_ratio = steel and fy >= .7 * fu
    if steel:
        stress = .5 * fy + .35 * fu if high_ratio else fy
        rule = "GB/T 3811-2008 Eq. (28)" if high_ratio else "GB/T 3811-2008 Table 22"
    elif card["family"] == "Aluminum":
        stress = min(fy, card["weldedHazStrengthMpa"])
        rule = "Welded HAZ sensitivity, project factors"
    else:
        return dict(rule="Material-specific review required", engineering_release=False)
    return dict(rule=rule, tensile_mpa=fu, yield_tensile_ratio=fy / fu, basis_mpa=stress,
                allowable_mpa={code: stress / n for code, (n, _) in COMBOS.items()},
                catalogue_overridden=False, engineering_release=False)


def material_limits(profile=None):
    """Project LC5 ratios and allowable-stress screens. Do not claim a welded detail check."""
    from load_cases import COMBOS
    cards = resolve_profile(profile or dict.fromkeys(ZONES,"Q355B"))
    truss=cards["truss"]
    aluminum=truss["family"]=="Aluminum"
    return dict(mid_divisor=500 if aluminum else 800,cant_divisor=250 if aluminum else 400,
        factors={k:v[0] for k,v in COMBOS.items()},
        zones={key:dict(code=c["code"],family=c["family"],yield_mpa=c["yieldStrengthMpa"],
                        haz_mpa=c["weldedHazStrengthMpa"],density_kg_m3=c["densityKgPerM3"],
                        modulus_mpa=c["elasticModulusMpa"],source=c["standardRef"],
                        strength_reference=strength_reference(c),
                        allowable_mpa={code:c["allowableCombo"+code+"Mpa"] for code in COMBOS})
               for key,c in cards.items()},engineering_release=False)
