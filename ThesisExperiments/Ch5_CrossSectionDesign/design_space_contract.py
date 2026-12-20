"""Shared search, generation and saved-evidence boundaries. All dimensions in mm."""
import hashlib
import json
import math
import re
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


def native_trial(n1, n2, arm, delta=0., *, save_floating=False):
    """Admit one controlled rebuild. A trial never implies a verified parameter."""
    from fixed_span import check_delta
    validate_search(n1, n2, arm)
    check_delta(n1, n2, delta)
    extra = [n1, n2] in NATIVE["supplementary_pairs"]
    lo, hi = NATIVE["trial_arm_range_mm"]
    if (n1, n2) not in NATIVE_PAIRS and not extra:
        raise ValueError("Native topology has no placement protocol")
    if not lo <= arm <= hi or not apdl_arm(arm):
        raise ValueError("Outside native trial arm interval")
    if type(save_floating) is not bool or (save_floating and (not delta or not NATIVE["save_floating_available"])):
        raise ValueError("Floating positions require a continuous midspan")
    return dict(supplementary_pattern=extra, save_floating=save_floating,
                trial_arm_range_mm=[lo, hi], requires_readback=True)


def study_native(d):
    """The saved-material, portal and supplementary-bay protocols share one isolated CAD batch."""
    return bool(d.get("portal7_offset_mm") or d.get("material_profile")
                or d["chord_mm"][1] >= PORTAL_Y
                or [d["n1"],d["n2"]] in NATIVE["supplementary_pairs"]
                or abs(d.get("arm_delta_mm",0.))>NATIVE["max_abs_arm_mm"])


def apdl_pair(n1, n2):
    return all(positive_count(n) and lo <= n <= hi
               for n, (lo, hi) in ((n1, APDL["n1"]), (n2, APDL["n2"])))


def apdl_arm(arm):
    lo, hi = APDL["arm_range_mm"]
    return finite(arm) and lo <= arm <= hi


def flat_topology(value, tag=None):
    lo, hi = SEARCH["custom_outer_flat_range_mm"]
    if not finite(value) or not lo <= value <= hi:
        raise ValueError("定制外侧平段调整量超出研究范围")
    if value and tag not in (None, "custom_outer_flat"):
        raise ValueError("定制外侧平段与构型标签冲突")
    return "custom_outer_flat" if value else DEFAULT_TAG if tag is None else tag


def apdl_flat(value):
    lo, hi = APDL["outer_flat_concept_mm"]
    return finite(value) and (lo <= value <= 0 or APDL["outer_flat_min_extension_mm"] <= value <= hi)


def record_digest(record):
    """Detect inconsistent data across a single saved geometry, material, edit and RST binding."""
    body={k:v for k,v in record.items() if k!="binding_sha256"}
    return hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False,allow_nan=False,
                                     separators=(",",":")).encode("utf8")).hexdigest()


ANALYSIS_KEYS = ("run","registration_sha256","rst_sha256","readback_sha256",
                 "mass_accounts_sha256","binding_sha256")


def previous_analysis(record):
    """Recover and authenticate the initial registration from a paired 2C binding."""
    initial = record.get("initial_analysis")
    if (not isinstance(initial,dict) or set(initial)!=set(ANALYSIS_KEYS)
            or not isinstance(initial["run"],str) or not isinstance(record.get("run"),str)
            or not re.fullmatch(r"wave2_2c_20261218/[a-z0-9_]+",initial["run"])
            or record["run"]!=initial["run"].rsplit("_",1)[0]+"_axes"
            or record["run"]==initial["run"] or any(
                not isinstance(initial[k],str) or not re.fullmatch("[0-9a-f]{64}",initial[k])
                or initial[k]==record.get(k) for k in ANALYSIS_KEYS[1:])):
        return None
    previous = {k:v for k,v in record.items() if k!="initial_analysis"}
    previous.update(initial)
    return previous if previous["binding_sha256"]==record_digest(previous) else None


def cad_record(n1, n2, delta, arm, dims, profile=None, tag=DEFAULT_TAG, offset=0.):
    if tag != DEFAULT_TAG:
        return None
    key = [n1, n2, delta, arm, *dims]
    matches = [r for r in CAD["verified"] if r["parameters"] == key
               and r.get("material_profile")==profile and r.get("portal7_offset_mm",0.)==offset]
    if len(matches) != 1:
        return None
    record = matches[0]
    names = ["design", "audit", "saved"]
    if record["copy"].startswith("wave2_2c_20261218/"):
        names += ["diff","mass","registration","rst","mass_accounts","assembly","level1","level2",
                  "metrology","extremes","mass_bodies","measurement","readback"]
        if (record.get("binding_sha256")!=record_digest(record)
                or record.get("engineering_release") is not False
                or (("initial_analysis" in record or str(record.get("run","")).endswith("_axes"))
                    and previous_analysis(record) is None)):
            return None
        if offset:
            from portal_interface import offset_for
            if offset!=offset_for(dims[1]):
                return None
            names+=["portal7","offset_diff"]
        if profile:
            names+=["material_writes","material_database"]
    if record["copy"].startswith("wave2_2b_20261218/"):
        names += ["assembly", "level1", "level2", "metrology", "extremes"]
    if not (record.get("identity_verified") is True
            and abs(record["gauge_mm"]-(n1*1050+2*delta)) <= .01
            and all(re.fullmatch(r"[0-9a-f]{64}",record.get(k+"_sha256","")) for k in names)):
        return None
    return record


def native_limits(n1, n2, dims, profile=None, delta=0., fixed_gauge=None,
                  arm=0., tag=DEFAULT_TAG, offset=0.):
    """Can propose an isolated native check; this says nothing about acceptance."""
    reasons = []
    # A new pair or arm range is admitted only at a saved parameter point.
    # This never promotes neighbouring gauges, materials, arms or sections.
    exact = cad_record(n1,n2,delta,arm,dims,profile,tag,offset)
    if fixed_gauge is not None and abs(fixed_gauge-(1050*n1+2*delta)) > APDL["nominal_tolerance_mm"]:
        reasons.append("GAUGE_CONFIRMATION")
    if (n1, n2) not in NATIVE_PAIRS and not exact:
        reasons.append("NATIVE_TOPOLOGY_READBACK_REQUIRED")
    if delta and (n1 < APDL["inner_bay_first_n1"] or abs(delta) > APDL["max_inner_delta_mm"]+1e-6):
        reasons.append("NONSTANDARD_BAYS")
    if abs(arm) > NATIVE["max_abs_arm_mm"] and not exact:
        reasons.append("NATIVE_ARM_MAPPING_REQUIRED")
    if tag != DEFAULT_TAG:
        reasons.append("TOPOLOGY_MAPPING_REQUIRED")
    p = profile or {}
    if (list(p.get("plate_mm", NATIVE["plate_mm"])) != NATIVE["plate_mm"]
            or p.get("p16_mm") not in (None, *NATIVE["p16_mm"])):
        reasons.append("PLATE_NOT_MAPPED")
    if dims[1] > PORTAL_Y+offset:
        reasons.append("PORTAL7_OFFSET_REQUIRED")
    elif offset and not exact:
        reasons.append("PORTAL7_LINKAGE_READBACK_REQUIRED")
    return reasons


def parameters(d):
    b = d["bridge"]
    return (d["n1"], d["n2"], (*d["chord_mm"], d["web_mm"], d["col70_mm"]),
            d.get("material_profile"), d.get("fixed_span", {}).get("inner_delta_mm", 0.),
            b.get("rail_gauge_mm") if b.get("rail_mode") == "fixed" else None,
            d.get("arm_delta_mm", 0.), d.get("topology_tag", DEFAULT_TAG),d.get("portal7_offset_mm",0.))


@lru_cache(maxsize=1024)
def _geometry(n1, n2, dims, delta, arm, material, flat=0., offset=0.):
    """Render only. Never write a macro, access a solver or infer a CAD pass."""
    from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
    b, h, t, web, col = dims
    try:
        commands, meta = render_apdl_macro(ApdlDesignParams(
            n1, n2, upper_b=b, upper_h=h, upper_t=t, lower_b=b, lower_h=h, lower_t=t,
            web_t=web, col70_t=col, inner_delta_mm=delta, arm_delta_mm=arm,
            material_profile=json.loads(material), measured_web_override=True, do_fatigue=0,
            custom_outer_flat_mm=flat,portal7_offset_mm=offset))
        from section_library import strong_axis
        if not strong_axis(commands):
            raise ValueError("ASCII / SECDATA H,B check failed")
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
    from wave2e_geometry import layout_fields, review_layout
    if layout_fields(d):
        return review_layout(d)
    n1, n2, dims, profile, delta, gauge, arm, tag, offset = parameters(d)
    from section_library import section_screen
    section=section_screen(dims,profile,offset_mm=offset)
    flat = d.get("custom_outer_flat_mm", 0.)
    concept = tag == "custom_outer_flat" and bool(flat)
    blockers = native_limits(*parameters(d))
    apdl = []
    if not apdl_pair(n1, n2):
        apdl.append("APDL_BAY_MAPPING_REQUIRED")
    if not apdl_arm(arm):
        apdl.append("APDL_ARM_MAPPING_REQUIRED")
    apdl.extend(r for r in blockers if r in ("NONSTANDARD_BAYS", "GAUGE_CONFIRMATION"))
    if tag != flat_topology(flat, tag) or (tag != DEFAULT_TAG and not concept):
        apdl.append("TOPOLOGY_MAPPING_REQUIRED")
    elif concept and not apdl_flat(flat):
        apdl.append("OUTER_FLAT_MAPPING_REQUIRED")
    detail = None
    if not apdl:
        code, detail = _geometry(n1, n2, dims, delta, arm, json.dumps(profile, sort_keys=True), flat, offset)
        if code:
            apdl.append(code)
    concept_passed = concept and not apdl
    if concept_passed:
        # A renderable research proposal must never fall through an older
        # solve entry point that knows only the original single-fixed frame.
        apdl.append("CUSTOM_OUTER_FLAT_CONCEPT_ONLY")
    reasons = list(dict.fromkeys(apdl + blockers))
    if d["bridge"].get("rail_mode") == "free":
        reasons.append("FREE_RAIL_MOUNTING_REVIEW")
    record = None if "GAUGE_CONFIRMATION" in blockers else cad_record(n1,n2,delta,arm,dims,profile,tag,offset)
    if profile and not record:
        reasons.append("CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED")
    reasons=list(dict.fromkeys(reasons+section["reasons"]))
    return dict(mapping_status=("MAPPING_REVIEW_REQUIRED" if apdl else
                                "READY_FOR_APDL_ONLY" if blockers else "READY_FOR_NATIVE_CHECK"),
                apdl_geometry_passed=not apdl, apdl_blockers=apdl, audit_detail=detail,
                apdl_concept_passed=concept_passed, custom_outer_flat_mm=flat,
                arm_tier_mm=next((n for n in SEARCH["arm_tiers_mm"] if abs(arm) <= n), None),
                arm_delta_mm=arm, arm_in_apdl_range=apdl_arm(arm),
                mapping_layer=("CAD_PARAMETER_WITNESS" if record and not apdl else
                               "APDL_CONCEPT" if concept_passed else "APDL" if not apdl else "SEARCH"),
                native_blockers=blockers, portal7_gap_mm=PORTAL_Y+offset-dims[1],portal7_offset_mm=offset,
                section_screen=section,
                cad_parameter_witness=record["copy"] if record else None,
                cad_verified_domain=bool(record), whole_vehicle_verified=False,
                reason_codes=reasons)


def fidelity(mapping):
    """Identify a mapping route without promoting it to vehicle or CAD evidence."""
    native = not mapping["native_blockers"] and not mapping["apdl_concept_passed"]
    return dict(cad_backend="oem_native" if native else "apdl_concept",
                fidelity_tier=mapping["mapping_layer"], cad_verified=False,
                cad_parameter_witness=mapping["cad_parameter_witness"],
                engineering_release=False)


def from_spec(bridge, n1, n2, spec):
    """Preserve the same physical input for the catalogue and single-design gates."""
    from dataclasses import asdict
    from fixed_span import fixed_delta
    return dict(n1=n1, n2=n2, bridge=asdict(bridge), chord_mm=[spec[k] for k in DIM_KEYS[:3]],
                web_mm=spec["web_t_mm"], col70_mm=spec["col70_t_mm"],
                fixed_span=dict(inner_delta_mm=fixed_delta(n1,n2,bridge)),
                material_profile=spec.get("material_profile"), arm_delta_mm=spec.get("arm_delta_mm",0.),
                outline=spec.get("outline"), custom_outer_flat_mm=spec.get("custom_outer_flat_mm",0.),
                portal7_offset_mm=spec.get("portal7_offset_mm",0.),
                topology_tag=flat_topology(spec.get("custom_outer_flat_mm",0.),spec.get("topology_tag")))


def material_witness(bridge, n1, n2, spec):
    """Match the actual selected zones, sheet and P16 sizes at this exact layout."""
    if not spec.get("material_profile") or any(k not in spec for k in DIM_KEYS):
        return None
    d=from_spec(bridge,n1,n2,spec)
    _,_,dims,profile,delta,gauge,arm,tag,offset=parameters(d)
    if gauge is not None and abs(1050*n1+2*delta-gauge)>APDL["nominal_tolerance_mm"]:
        return None
    rec=cad_record(n1,n2,delta,arm,dims,profile,tag,offset)
    if rec and rec.get("material_database_sha256") and rec.get("material_writes_sha256"):
        return rec["copy"]
    return None


def outside_generator(n1, n2, spec):
    return (not apdl_pair(n1, n2) or not apdl_arm(spec.get("arm_delta_mm",0.)) or bool(spec.get("custom_outer_flat_mm"))
            or spec.get("topology_tag", DEFAULT_TAG) != DEFAULT_TAG)
