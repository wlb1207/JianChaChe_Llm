"""Shared search, generation and saved-evidence boundaries. All dimensions in mm."""
import json
import math
from functools import lru_cache
from pathlib import Path

CONTRACT = json.loads(Path(__file__).with_suffix(".json").read_bytes())
SEARCH = CONTRACT["search_domain"]
APDL = CONTRACT["apdl_supported_domain"]
NATIVE = CONTRACT["native_copy"]
CAD = CONTRACT["cad_verified_domain"]
PORTAL_Y = NATIVE["portal7_y_mm"]
DEFAULT_TAG = APDL["topology_tag"]
NATIVE_PAIRS = {tuple(pair) for pair in NATIVE["pairs"]}
DIM_KEYS = ("chord_b_mm", "chord_h_mm", "chord_t_mm", "web_t_mm", "col70_t_mm")


def positive_count(n):
    return type(n) is int and n >= SEARCH["min_bays"]


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def validate_section(dims):
    b, h, t, web, col = dims
    if (not all(finite(x) and x > 0 for x in dims)
            or 2*t >= min(b, h) or 2*web >= 50 or 2*col >= 70):
        raise ValueError("Invalid hollow section")
    return tuple(map(float, dims))


def validate_search(n1, n2, arm, tag=DEFAULT_TAG):
    if not positive_count(n1) or not positive_count(n2):
        raise ValueError("节数必须为正整数")
    if not finite(arm):
        raise ValueError("arm_delta_mm must be finite")
    if tag not in SEARCH["topology_tags"]:
        raise ValueError("未登记的构型标签")


def window(options=None):
    """Closed integer intervals. An explicit count replaces the default axis."""
    options = options or {}
    axes = []
    for name, default in zip(("n1", "n2"), SEARCH["default_window"]):
        bounds = options.get(name + "_range", default)
        if (not isinstance(bounds, (list, tuple)) or len(bounds) != 2
                or not all(map(positive_count, bounds)) or bounds[0] > bounds[1]):
            raise ValueError(f"{name} 搜索窗应为两个有序正整数")
        if name in options:
            n = options[name]
            if not positive_count(n) or (name+"_range" in options and not bounds[0] <= n <= bounds[1]):
                raise ValueError(f"{name} 需为本次搜索窗内的正整数")
            bounds = [n, n]
        axes.append(range(bounds[0], bounds[1]+1))
    return tuple(axes)


def apdl_pair(n1, n2):
    return all(positive_count(n) and lo <= n <= hi
               for n, (lo, hi) in ((n1, APDL["n1"]), (n2, APDL["n2"])))


def apdl_arm(arm):
    return finite(arm) and abs(arm) <= APDL["max_abs_arm_mm"]


def cad_record(n1, n2, delta, arm, dims, profile=None, tag=DEFAULT_TAG):
    if profile or tag != DEFAULT_TAG:
        return None
    key = [n1, n2, delta, arm, *dims]
    return next((r for r in CAD["verified"] if r["parameters"] == key), None)


def native_limits(n1, n2, dims, profile=None, delta=0., fixed_gauge=None,
                  arm=0., tag=DEFAULT_TAG):
    """Can propose an isolated native check; this says nothing about acceptance."""
    reasons = []
    if fixed_gauge is not None and abs(fixed_gauge-(1050*n1+2*delta)) > 1e-6:
        reasons.append("GAUGE_CONFIRMATION")
    if (n1, n2) not in NATIVE_PAIRS:
        reasons.append("NATIVE_TOPOLOGY_READBACK_REQUIRED")
    if delta and (n1 < APDL["inner_bay_first_n1"] or abs(delta) > APDL["max_inner_delta_mm"]+1e-6):
        reasons.append("NONSTANDARD_BAYS")
    if abs(arm) > NATIVE["max_abs_arm_mm"]:
        reasons.append("NATIVE_ARM_MAPPING_REQUIRED")
    if tag != DEFAULT_TAG:
        reasons.append("TOPOLOGY_MAPPING_REQUIRED")
    p = profile or {}
    if (list(p.get("plate_mm", NATIVE["plate_mm"])) != NATIVE["plate_mm"]
            or p.get("p16_mm") not in (None, *NATIVE["p16_mm"])):
        reasons.append("PLATE_NOT_MAPPED")
    if dims[1] > PORTAL_Y:
        reasons.append("PORTAL7_OFFSET_REQUIRED")
    return reasons


def parameters(d):
    b = d["bridge"]
    return (d["n1"], d["n2"], (*d["chord_mm"], d["web_mm"], d["col70_mm"]),
            d.get("material_profile"), d.get("fixed_span", {}).get("inner_delta_mm", 0.),
            b.get("rail_gauge_mm") if b.get("rail_mode") == "fixed" else None,
            d.get("arm_delta_mm", 0.), d.get("topology_tag", DEFAULT_TAG))


@lru_cache(maxsize=1024)
def _geometry(n1, n2, dims, delta, arm, material):
    """Render only. Never write a macro, access a solver or infer a CAD pass."""
    from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
    b, h, t, web, col = dims
    try:
        _, meta = render_apdl_macro(ApdlDesignParams(
            n1, n2, upper_b=b, upper_h=h, upper_t=t, lower_b=b, lower_h=h, lower_t=t,
            web_t=web, col70_t=col, inner_delta_mm=delta, arm_delta_mm=arm,
            material_profile=json.loads(material), measured_web_override=True, do_fatigue=0))
        if meta["p12_backward_segments"] or not meta["chord_guard"]["ok"]:
            return "APDL_GEOMETRY_AUDIT_REQUIRED", "P12/chord guard"
    except (ValueError, RuntimeError, ArithmeticError, OSError) as exc:
        message = str(exc)
        code = ("CHORD_GUARD_REQUIRED" if "Lower chord" in message else
                "P12_STATION_REVIEW_REQUIRED" if "P12" in message else "APDL_GEOMETRY_AUDIT_REQUIRED")
        return code, message[:240]
    return None, None


def mapping_review(d):
    """Classify a normalized design on two axes, independently of geometry fit."""
    n1, n2, dims, profile, delta, gauge, arm, tag = parameters(d)
    blockers = native_limits(*parameters(d))
    apdl = []
    if not apdl_pair(n1, n2):
        apdl.append("APDL_BAY_MAPPING_REQUIRED")
    if not apdl_arm(arm):
        apdl.append("APDL_ARM_MAPPING_REQUIRED")
    apdl.extend(r for r in blockers if r in ("TOPOLOGY_MAPPING_REQUIRED", "NONSTANDARD_BAYS", "GAUGE_CONFIRMATION"))
    detail = None
    if not apdl:
        code, detail = _geometry(n1, n2, dims, delta, arm, json.dumps(profile, sort_keys=True))
        if code:
            apdl.append(code)
    reasons = list(dict.fromkeys(apdl + blockers))
    if d["bridge"].get("rail_mode") == "free":
        reasons.append("FREE_RAIL_MOUNTING_REVIEW")
    if profile:
        reasons.append("CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED")
    record = cad_record(n1, n2, delta, arm, dims, profile, tag)
    return dict(mapping_status=("MAPPING_REVIEW_REQUIRED" if apdl else
                                "READY_FOR_APDL_ONLY" if blockers else "READY_FOR_NATIVE_CHECK"),
                apdl_geometry_passed=not apdl, apdl_blockers=apdl, audit_detail=detail,
                native_blockers=blockers, portal7_gap_mm=PORTAL_Y-dims[1],
                cad_parameter_witness=record["copy"] if record else None,
                cad_verified_domain=bool(record), whole_vehicle_verified=False,
                reason_codes=reasons)


def from_spec(bridge, n1, n2, spec):
    """Preserve the same physical input for the catalogue and single-design gates."""
    from dataclasses import asdict
    from fixed_span import fixed_delta
    return dict(n1=n1, n2=n2, bridge=asdict(bridge), chord_mm=[spec[k] for k in DIM_KEYS[:3]],
                web_mm=spec["web_t_mm"], col70_mm=spec["col70_t_mm"],
                fixed_span=dict(inner_delta_mm=fixed_delta(n1,n2,bridge)),
                material_profile=spec.get("material_profile"), arm_delta_mm=spec.get("arm_delta_mm",0.),
                outline=spec.get("outline"), topology_tag=spec.get("topology_tag",DEFAULT_TAG))


def outside_generator(n1, n2, spec):
    return (not apdl_pair(n1, n2) or not apdl_arm(spec.get("arm_delta_mm",0.))
            or spec.get("topology_tag", DEFAULT_TAG) != DEFAULT_TAG)
