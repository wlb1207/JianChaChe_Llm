"""Canonical design files and evidence-based acceptance for both desktop and experiments."""
from dataclasses import asdict, fields
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import re

from envelope_solver import BridgeCrossSectionInput
from design_space_contract import DEFAULT_TAG, validate_search, validate_section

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
    if "confirmation" in payload or "source_kind" in payload:
        from profile_confirmation import confirmed_request
        payload = confirmed_request(payload)
    if "custom_angle_mode" in payload:
        from wave4b_layout import desktop_design
        payload = desktop_design(payload)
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
    if isinstance(payload.get("outline"), dict) and "contours" in payload["outline"]:
        # Keep an explicit conflict visible, but do not inject symmetric wing dimensions.
        bridge.setdefault("wing_root_thick_mm", None)
        bridge.setdefault("wing_tip_thick_mm", None)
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
    from section_materials import normalize_profile
    profile = None
    if "material_profile" in payload:
        profile = normalize_profile(payload["material_profile"])
        if profile["truss"] != payload["material"]:
            raise ValueError("Conflicting truss material codes")
    elif any(k in payload for k in ("plate_material", "plate_material_code", "plate_mm", "plateMaterialCode")):
        raise ValueError("Specify the plate in material_profile")
    from wave2e_geometry import layout_fields
    sides = layout_fields(payload)
    n1 = payload["n1"]
    n2 = sides["n2_left"] if sides else payload["n2"]
    b, h, t = payload["chord_mm"]
    web, col = payload["web_mm"], payload["col70_mm"]
    load = bridge["rated_load_kn"]
    arm = sides["arm_delta_left_mm"] if sides else payload.get("arm_delta_mm", 0.)
    from design_space_contract import flat_topology
    flat = payload.get("custom_outer_flat_mm", 0.)
    tag = flat_topology(flat, payload.get("topology_tag", "custom_outer_flat" if flat else DEFAULT_TAG))
    validate_search(n1, n2, arm, tag)
    validate_section((b, h, t, web, col))
    from portal_interface import offset_for
    offset=payload.get("portal7_offset_mm",0.)
    if (type(offset) not in (int,float) or not math.isfinite(offset) or
            (offset and (offset!=offset_for(h) or tag!=DEFAULT_TAG))):
        raise ValueError("Portal offset conflicts with the chord envelope or topology")
    if profile is None and payload["material"] != "Q355B":
        raise ValueError("Use material_profile for other materials")
    if type(load) not in (int, float) or not math.isfinite(load) or load <= 0:
        raise ValueError("Rated load must be a positive finite number")
    from fixed_span import fixed_delta,layout_spec
    delta=fixed_delta(n1,n2,bridge)
    if ("inner_delta_mm" in payload and payload["inner_delta_mm"]!=delta
        or "fixed_span" in payload and payload["fixed_span"]!=layout_spec(n1,n2,delta)):
        raise ValueError("Conflicting fixed midspan and locked bridge gauge")
    from bridge_outline import outline_data,custom_bridge
    shape=outline_data(payload.get("outline"),bridge)
    if "left" in shape or "contours" in shape:
        bridge=custom_bridge(bridge,shape)
    return {"schema": CONTRACT_VERSION, "n1": n1, "n2": n2, **(sides or {}),
            **({"topology_tag": tag} if tag != DEFAULT_TAG else {}),
            **({"custom_outer_flat_mm":float(flat)} if flat else {}),
            **({"arm_delta_mm":float(arm)} if arm else {}),
            **({"portal7_offset_mm":float(offset)} if offset else {}),
            **({"outline":shape} if shape else {}),
            **({"confirmation":payload["confirmation"]} if "confirmation" in payload else {}),
            **({"fixed_span":layout_spec(n1,n2,delta)} if delta else {}),
            "chord_mm": [float(b), float(h), float(t)], "web_mm": float(web),
            "col70_mm": float(col), "material": payload["material"], "bridge": bridge,
            **({"material_profile": profile} if profile is not None else {})}


def design_bytes(payload):
    return json.dumps(normalize_design(payload), ensure_ascii=False, sort_keys=True,
                      indent=2, allow_nan=False).encode("utf-8")


def design_hash(payload):
    return hashlib.sha256(design_bytes(payload)).hexdigest()


def freeze_design(payload, root):
    content = design_bytes(payload)
    digest = hashlib.sha256(content).hexdigest()
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{digest}.json"
    try:
        with path.open("xb") as output:
            output.write(content)
    except FileExistsError:
        if path.read_bytes() != content:
            raise ValueError("Stored design digest does not match its content")
    return {"design_sha256": digest, "design_json_path": str(path),
            "payload": json.loads(content)}


def evidence_design_matches(design, evidence):
    """Accept a legacy numeric representation only after verifying its original bytes and payload."""
    if evidence.get("design_sha256") == design_hash(design):
        return True
    original_path = evidence.get("design_file")
    if not original_path:
        return False
    try:
        original = Path(original_path).read_bytes()
        return (hashlib.sha256(original).hexdigest() == evidence.get("design_sha256")
                and normalize_design(json.loads(original)) == normalize_design(design))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def check_cad_evidence(design, audit):
    """Require saved dimensions and physical section measurements, never inferred defaults."""
    design = normalize_design(design)
    issues = []
    if design.get("topology_tag",DEFAULT_TAG) != DEFAULT_TAG:
        issues.append("CAD_TOPOLOGY_UNVERIFIED")
    if design.get("fixed_span"):
        expected_delta = design["fixed_span"]["inner_delta_mm"]
        actual_delta = audit.get("inner_delta_mm")
        cont = audit.get("continuous_midspan") or {}
        if (not isinstance(actual_delta, (int, float)) or abs(actual_delta - expected_delta) > 1e-6
                or cont.get("inner_7_swapped") != 4 or cont.get("inner_21_swapped") != 2
                or (cont.get("truss1_audit") or {}).get("red_errors") != []
                or (cont.get("top_audit") or {}).get("red_errors") != []):
            issues.append("CAD_CONTINUOUS_MIDSPAN_UNVERIFIED")
    if audit.get("arm_delta_mm",0.)!=design.get("arm_delta_mm",0.):
        issues.append("CAD_ARM_ADJUSTMENT_MISMATCH")
    if design.get("arm_delta_mm"):
        try:
            measure=audit["brep_metrology"]["arm_dimensions"]
            required={5:[6000.],10:[6375.],12:[6187.],15:[6189.,6251.],16:[6051.,6158.],8:[6650.],9:[6705.]}
            shift=1220*(design["n2"]-5)+design["arm_delta_mm"]
            expected=sorted((k,x+shift) for k,v in required.items() for x in v)
            actual=sorted((int(x["part"].split("-")[0]),x["measured_mm"]) for x in measure)
            if len(actual)!=len(expected) or not all(a==b and abs(x-y)<.02 for (a,x),(b,y) in zip(actual,expected)):
                issues.append("CAD_ARM_LENGTH_MISMATCH")
        except (KeyError,ValueError,TypeError,AttributeError):
            issues.append("CAD_ARM_READBACK_INCOMPLETE")
    identity_matches = evidence_design_matches(design, audit)
    if not identity_matches:
        issues.append("CAD_DESIGN_DIGEST_MISMATCH")
    for key, expected in (("n1", design["n1"]), ("n2", design["n2"]),
                          ("chord_bht", design["chord_mm"]), ("web_t", design["web_mm"]),
                          ("col70_t", design["col70_mm"])):
        if audit.get(key) != expected:
            issues.append(f"CAD_PARAMETER_MISMATCH:{key}")
    shift=design.get("portal7_offset_mm",0.)
    observed=(audit.get("brep_metrology") or {}).get("portal7",{})
    if shift or observed:
        spec=observed.get("plan",{})
        reading=observed.get("saved",{})
        bearings=observed.get("end_bearings",[])
        if (not shift or spec.get("post_length_mm")!=1202.+shift or len(bearings)!=8
                or any(abs(v.get("length_mm",0.)-1202.-shift)>.01 or min(v.get("margins_mm") or [-1])<0.
                       for v in bearings) or spec.get("portal7_offset_mm")!=shift or spec.get("connector_thickness_mm")!=20.+shift
                or reading.get("verified") is not True or reading.get("pin_bores")!=8
                or reading.get("diameter_mm")!=52. or spec.get("support_delta_y_mm")!=-shift):
            issues.append("PORTAL_INTERFACE_UNVERIFIED")
    platform=design.get("material_profile",{}).get("p16_mm")
    if platform or audit.get("p16_readback"):
        evidence=audit.get("p16_readback") or {}
        if evidence.get("instances")!=2 or evidence.get("readback_mm")!=platform or not platform:
            issues.append("P16_CAD_THICKNESS_UNVERIFIED")
    if audit.get("outside_sandbox") != 0 or not audit.get("instances"):
        issues.append("CAD_REFERENCES_UNVERIFIED")
    for key in ("top_audit", "truss1", "truss2"):
        part = audit.get(key, {})
        feature_audit = part if key == "top_audit" else part.get("audit")
        if key != "top_audit" and part.get("skipped") is True:
            continue
        if not isinstance(feature_audit, dict) or feature_audit.get("red_errors") != []:
            issues.append(f"CAD_FEATURES_UNVERIFIED:{key}")
    rows = audit.get("section_upgrades", [])
    if not rows:
        issues.append("CAD_SECTION_READBACK_MISSING")
    for row in rows:
        edits, actual = row.get("applied", []), row.get("readback_mm", {})
        if not edits or any(name not in actual or abs(actual[name]-mm) > .01 for name, _, mm in edits):
            issues.append(f"CAD_SECTION_READBACK_MISMATCH:{row.get('part')}")
    cavities = {"3-方管70×70×5-1603.SLDPRT": (70, design["chord_mm"][2], 1.0),
                "7-方管50×50×5×1748.SLDPRT": (50, design["web_mm"], math.cos(math.radians(27))),
                "5-方管50×50×5-1603.SLDPRT": (50, design["web_mm"], math.cos(math.radians(12)))}
    for name, (outer, wall, factor) in cavities.items():
        row = next((r for r in rows if r.get("part") == name), {})
        axes = row.get("solid_section", {}).get("axes", [])
        if len(axes) != 2:
            issues.append(f"CAD_SOLID_SECTION_MISSING:{name}")
            continue
        expected_axes = sorted([(outer, wall), (outer*factor, wall*factor)])
        for axis, (expected_outer, expected_wall) in zip(sorted(axes, key=lambda x:x["outer_mm"]), expected_axes):
            if (abs(axis["outer_mm"]-expected_outer) > .03 or len(axis["walls_mm"]) != 2
                    or any(abs(v-expected_wall) > .03 for v in axis["walls_mm"])):
                issues.append(f"CAD_SOLID_SECTION_MISMATCH:{name}")
    placement = audit.get("placement_audit", {})
    required_placement_checks={
        'all_instances_fully_resolved','saved_active_instances_stable','all_references_isolated',
        'no_exact_duplicate_instances','all_instance_transforms_finite_and_orthogonal',
        'all_orientations_match_reference_family','end_connector_x_position',
        'step_support_relative_height','both_end_flange_mounting_regions',
        'both_platform_support_sets_follow_plate','source_drawing_fixed_member_quantities'}
    placement_checks=placement.get('checks',[])
    if (placement.get("status") != "VERIFIED" or placement.get("all_instances_checked") is not True
            or not required_placement_checks.issubset({c.get('name') for c in placement_checks})
            or any(c.get("pass") is not True for c in placement_checks)):
        issues.append("CAD_COMPONENT_PLACEMENT_UNVERIFIED")
    if design.get("material_profile") and not audit.get("verified_material_profile") == design["material_profile"]:
        issues.append("CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED")
    from drawing_bom import check_bom_audit
    issues.extend(check_bom_audit(audit.get('bom_audit')))
    interference = audit.get("interference_top")
    if (not isinstance(interference, dict) or type(interference.get("count")) is not int
            or interference["count"] < 0):
        issues.append("CAD_INTERFERENCE_CHECK_MISSING")
    return {"evidence_complete": not issues, "issues": issues,
            "identity_match": identity_matches,
            "identity_mode": "canonical_digest" if audit.get("design_sha256") == design_hash(design) else "verified_original_payload" if identity_matches else "unverified",
            "interference_count": interference.get("count") if isinstance(interference, dict) else None,
            "assembly_release": "PENDING_INTERFERENCE_REVIEW" if isinstance(interference, dict) and interference.get("count", 0) else "CHECKED"}


def isolated_model(root):
    """Permit only direct children of the approved local model stores."""
    store = Path(r"E:\SolidWorks_CAD_Workspace\models")
    batches = ("wave2_2b_20261218", "wave2_2c_20261218", "wave2_2e_20261219")
    return (root.name.lower() not in ("oem_span_v1", *batches)
            and root.parent in (store, *(store/name for name in batches)) and root.resolve() == root)


def projection_check(design,cad_audit,metrology):
    """A local, bound trace is mandatory for new static-clearance receipts."""
    from envelope_solver import BridgeCrossSectionInput, build_bridge_half_polygon
    from section_body_audit import evaluate_saved
    summary=metrology["static_projection"]
    design_path=Path(cad_audit["design_file"]).resolve()
    root=design_path.parent
    if not isolated_model(root) or design_path.name != 'design.json':
        raise ValueError("Unexpected projection proof location")
    evidence=(root/"placement_evidence").resolve()
    if evidence.parent!=root:
        raise ValueError("External projection proof")
    assembly=root/"总装配"/"总装配体.SLDASM"
    proof=evidence/"projection.json"
    for f in (assembly,proof,evidence/"adaptive_body_extremes.tsv",evidence/"bridge_extra.tsv"):
        if not f.resolve().is_relative_to(root):raise ValueError("External CAD data")
    content=proof.read_bytes()
    if hashlib.sha256(content).hexdigest()!=summary["proof_sha256"]:
        raise ValueError("Stale projection proof")
    from bridge_outline import projection_source
    half=projection_source(design["bridge"],design.get("outline"))
    data=evaluate_saved(evidence/"adaptive_body_extremes.tsv",assembly,metrology,half,
                        design["bridge"]["min_clearance_mm"],evidence)
    data.update(design_sha256=design_hash(design),source_bridge_half=half,
                assembly_sha256=hashlib.sha256(assembly.read_bytes()).hexdigest())
    if json.loads(content)!=json.loads(json.dumps(data)):
        raise ValueError("Projection could not be reproduced")
    expected={k:v for k,v in data.items() if k!='rows'}
    expected['proof_sha256']=hashlib.sha256(content).hexdigest()
    if json.loads(json.dumps(expected))!=json.loads(json.dumps(summary)):
        raise ValueError("Stale clearance summary")
    return data["status"]


def native_datum_review(design, cad_audit):
    """Research consistency only. No code tolerance or structural certification is implied."""
    raw = cad_audit.get("brep_metrology")
    if raw is None and not cad_audit.get("native_datum_required"):
        return dict(status="HISTORICAL_NOT_REMEASURED",required=False,issues=[])
    issues=[]
    report=dict(required=True,issues=issues,coordinate_review_mm=0.1,rail_review_mm=0.01,
                basis="diagnostic coordinate matching only, not a manufacturing tolerance")
    try:
        if not isinstance(raw,dict) or raw.get("source")!="NATIVE_ACTIVE_SOLID_EXTREMA" or raw.get("read_only") is not True or raw.get("design_sha256")!=design_hash(design):
            raise ValueError("missing or mismatched native extraction")
        def numeric(v):
            if type(v) not in (int,float) or not math.isfinite(v): raise ValueError("invalid mm")
            return v
        from adaptive_layout import component_schedule
        from build_parametric_apdl import StairMapping
        plan=component_schedule(design)
        n1,n2=design["n1"],design["n2"]
        a,h,_=design["chord_mm"]
        stair=StairMapping(n1,n2,(a,h,a,h),design.get("fixed_span",{}).get("inner_delta_mm",0.0),arm_delta_mm=design.get("arm_delta_mm",0.))
        if raw["feature_recheck"]["red_errors"]!=[] or raw["feature_recheck"]["features_checked"]<=0:
            issues.append("REOPEN_FEATURES")
        if min(raw["body_count"],raw["parts_with_solids"],raw["active_instances"])<=0:
            issues.append("REOPEN_BODIES")
        if (raw["all_instances"] != cad_audit.get("instances")
                or raw["all_instances"] != raw["active_instances"] + len(raw["suppressed_instances"])):
            issues.append("REOPEN_INSTANCE_COUNT")
        span=numeric(raw["portal_gauge_mm"])
        rail=plan["rail_target_mm"]
        report["gauge_error_mm"]=abs(span-plan["rail_generated_mm"])
        if report["gauge_error_mm"]>0.01 or (rail is not None and abs(span-rail)>0.01):
            issues.append("NATIVE_RAIL_GAUGE")
        towers=raw["towers"]
        if len(towers)!=2 or {t["sign"] for t in towers}!={-1,1}:
            raise ValueError("both towers required")
        if design.get("arm_delta_mm"):
            if any(abs(numeric(t["tower_inner_s_mm"])-plan["tower_inner_s_mm"])>.1 or
                   abs(numeric(t["platform_y_mm"])-plan["platform_y_reference_mm"])>.1 for t in towers):
                issues.append("ARM_TOWER_MOTION_MISMATCH")
        if any(abs(numeric(t["p16_mm"])-plan["floor_thickness_mm"]["P16"])>.01 for t in towers):
            issues.append("NATIVE_PLATFORM_THICKNESS")
        for key in ("overall_width_mm","overall_height_mm"):
            if numeric(raw[key])<=0: raise ValueError("nonpositive dimensions")
        if cad_audit.get('section_clearance_required'):
            try:
                status=projection_check(design,cad_audit,raw)
            except (OSError,KeyError,TypeError,ValueError,IndexError,OverflowError,ArithmeticError,AttributeError):
                status='INVALID_OR_MISSING'
            report['projection_status']=status
            if status!='LOWER_BOUND_AT_LEAST_LIMIT':issues.append('STATIC_'+status)
            # The 131 mm axial mate alone cannot prevent the two mirrored
            # end tubes from sliding up through P35 or away from their seat.
            # This test includes both sides, even for zero collision pairs.
            try:
                from midspan_datum import from_receipt
                midspan=from_receipt(cad_audit)
                report["middle_cross_tube"]=midspan
                issues.extend(midspan["issues"])
            except (OSError,KeyError,TypeError,ValueError,IndexError,OverflowError,ArithmeticError,AttributeError):
                issues.append("MIDSPAN_T20_INCOMPLETE")
        sides=raw["stair_to_apdl"]
        if len(sides)!=2 or {s["side"] for s in sides}!={-1,1}:
            raise ValueError("both arms required")
        for key,target in (("p13",stair.rungs()),("p20",stair.transition_beams())):
            errors=[]
            for s in sides:
                actual=s[key]["actual"]
                if len(actual)!=len(target): raise ValueError("support count")
                errors.extend(math.dist(tuple(numeric(x) for x in p),q) for p,q in zip(actual,target))
            report[key+"_max_offset_mm"]=max(errors)
            if max(errors)>report["coordinate_review_mm"]:
                issues.append(key.upper()+"_CENTRES")
    except (KeyError,ValueError,TypeError,IndexError,OverflowError):
        issues.append("REOPEN_DATUM_INCOMPLETE")
    return dict(report,status="REVIEW_REQUIRED" if issues else "CONSISTENT_AT_REVIEW_PRECISION")


def p16_evidence(measured_apdl):
    """Replay the recorded geometry and actual bearing pairs. Never upgrade legacy text tokens."""
    from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
    from p16_roof_support import BEARING_MODES, audit_p16_roof_csv

    meta = measured_apdl.get("meta") or {}
    verdict = dict(p16_cutout_current=False, p16_support_verified=False,
                   p16_weld_verified=False, p16_status="LEGACY_UNVERIFIED")
    if not isinstance(meta, dict) or "p16_roof" not in meta:
        return verdict
    verdict["p16_status"] = "GEOMETRY_EVIDENCE_INVALID"
    try:
        path = Path(meta["mac_path"])
        raw = path.read_bytes()
        params = ApdlDesignParams(**measured_apdl["params"])
        commands, expected = render_apdl_macro(params)
        if (hashlib.sha256(raw).hexdigest() != meta["mac_sha256"]
                or path.read_text(encoding="ascii") != commands
                or any(meta[k] != expected[k] for k in ("p16_roof", "end_load", "convention_version"))
                or meta["p16_weld_verified"] is not False):
            return verdict
        verdict["p16_cutout_current"] = True
        if params.p16_mode not in BEARING_MODES:
            verdict["p16_status"] = "CONTROL_ONLY"
            return verdict
        verdict["p16_status"] = "SUPPORT_EVIDENCE_INVALID"
        roof = meta["p16_roof"]
        if (roof["tsv_sha256"] and meta["p16_support_verified"] is True
                and measured_apdl.get("ok") is True and measured_apdl.get("ansys_errors") == 0
                and measured_apdl.get("ansys_warnings") == 0
                and measured_apdl["metrics"]["p16_mesh_lines"] == roof["line_count"]
                and audit_p16_roof_csv(path.with_name("roof.csv"), roof) == measured_apdl["p16"]["roof_csv"]):
            verdict.update(p16_support_verified=True, p16_status="BEARING_MAPPING_VERIFIED")
    except (KeyError, OSError, TypeError, ValueError, RuntimeError):
        pass
    return verdict


def joint_acceptance(design, cad_audit, measured_apdl):
    design = normalize_design(design)
    cad = check_cad_evidence(design, cad_audit)
    b, h, t = design["chord_mm"]
    from build_parametric_apdl import ApdlDesignParams
    from project_loads import bridge_wind
    expected = asdict(ApdlDesignParams(wind_q_pa=bridge_wind(design["bridge"]),
        custom_outer_flat_mm=design.get("custom_outer_flat_mm",0.),
        portal7_offset_mm=design.get("portal7_offset_mm",0.),
        arm_delta_mm=design.get("arm_delta_mm",0.), inner_delta_mm=design.get("fixed_span",{}).get("inner_delta_mm",0.), n1=design["n1"], n2=design["n2"],
        upper_b=b, upper_h=h, upper_t=t, lower_b=b, lower_h=h, lower_t=t,
        web_t=design["web_mm"], col70_t=design["col70_mm"], material=design["material"],
        material_profile=design.get("material_profile"), live_total_n=design["bridge"]["rated_load_kn"] * 1000,
        do_modal=1, modal_prestress=1, do_fatigue=1, measured_web_override=True).resolved())
    params = measured_apdl.get("params", {})
    p16 = p16_evidence(measured_apdl)
    # Accept a measured frame only after replay. A different load hypothesis is still a separate study.
    if p16["p16_support_verified"]:
        for key in ("p16_mode", "p16_extremes_tsv", "p16_mesh_mm"):
            expected[key] = params[key]
    legacy = dict(material_profile=None, inner_delta_mm=0., arm_delta_mm=0., custom_outer_flat_mm=0., portal7_offset_mm=0.,
                  linear_solver="default", keypoint_decimals=3, p16_mode="perimeter_control",
                  p16_mesh_mm=75., p16_extremes_tsv=None, p18_contact_sha256=None, end_load_mode="nodes", eccentric_ratio=.75)
    parameter_match = ({**legacy, **params, "do_png": 0} == expected
                       and params.get("do_png") in (0, 1))
    from build_parametric_apdl import evaluate_apdl_metrics, stair_mapping
    # Equal loads/sections alone cannot authenticate results from the old stair geometry.
    mapping = stair_mapping(ApdlDesignParams(**expected))
    expected_map = mapping.audit()
    recorded_map = (measured_apdl.get("meta") or {}).get("stair_mapping")
    current_map = json.dumps(expected_map, sort_keys=True) == json.dumps(recorded_map, sort_keys=True)
    # Legacy variants have the same N1/N2 and section but a different stair.
    # Require saved native readback before pairing with a new FE result.
    require_saved = bool(isinstance(cad_audit,dict) and cad_audit.get("saved_stair_required"))
    stair_verified = design["n2"] == 5 and not require_saved
    if not stair_verified and isinstance(cad_audit, dict):
        stair = (cad_audit.get("truss2") or {}).get("stair") or {}
        # When only the chord changes the five-bay CAD still has a freshly
        # seated landing. Its pattern is exported by the adaptive CAD module
        # while the unchanged nominal FE still uses the upper seed version.
        # Validate the physical pitch independently; never promote the old
        # nominal FE coordinates to a measured mapping.
        cad_version = "adaptive_stair_v1" if require_saved else expected_map["version"]
        if isinstance(stair,dict) and stair.get("version")==cad_version:
            pattern, saved = stair.get("pattern"), stair.get("reopen")
            if isinstance(pattern,dict) and isinstance(saved,dict):
                values = [pattern.get(k) for k in ("pitch","run","rise")]
                targets = [mapping.pitch, *mapping.adjusted_tread]
                gaps = saved.get("support_distances_mm")
                stair_verified = (
                    saved.get("tread_count") == 11 + expected_map["extra_steps"]
                    and all(isinstance(v,(float,int)) and abs(v-t)<.001 for v,t in zip(values,targets))
                    and isinstance(gaps,dict) and len(gaps)==7
                    and all(isinstance(v,(float,int)) and 0<=v<=.01 for v in gaps.values()))
                if require_saved:
                    features=saved.get("features") or {}
                    residual=saved.get("lip_error_mm")
                    first_tube=f"13-方管50×50×5-1200-{82+mapping.extra}"
                    seats={first_tube,"20-下-方管70×70×5-1280-2",
                           *(f"21-方管50×50×5-120-{i}" for i in range(1,6))}
                    landing=stair.get("landing")
                    stair_verified=bool(stair_verified and saved.get("seat_status")==3
                        and pattern.get("intervals")==10+mapping.extra
                        and saved.get("first_tube")==first_tube and set(gaps)==seats
                        and isinstance(landing,dict) and landing.get("measured_chord_bh_mm")==[b,h]
                        and type(residual) in (int,float) and abs(residual)<=.01
                        and isinstance(features,dict) and features.get("red_errors")==[]
                        and features.get("yellow_warnings")==[] and type(features.get("features_checked")) is int
                        and features["features_checked"]>0)
    mapping_ready = (current_map and stair_verified and not expected_map["p18_connection_pending"]
                     and not expected_map["lower_chord_reference_pending"]
                     and expected_map["reference"] != "nominal_unmeasured")
    raw = measured_apdl.get("metrics")
    checked = (evaluate_apdl_metrics(raw, ApdlDesignParams(**expected))
               if parameter_match and isinstance(raw, dict) else {})
    physics = (checked.get("overall_pass") is True and evidence_design_matches(design, measured_apdl)
               and measured_apdl.get("ok") is True
               and measured_apdl.get("ansys_errors") == 0 and parameter_match
               and measured_apdl.get("params", {}).get("measured_web_override") is True
               and measured_apdl.get("audit", {}).get("overall_pass") is True)
    pending_material = cad["issues"] == ["CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED"]
    datum = native_datum_review(design, cad_audit)
    mapping_ready = mapping_ready and not datum["issues"]
    complete = cad["evidence_complete"] and physics and mapping_ready and p16["p16_support_verified"]
    return {"design_sha256": design_hash(design), "cad": cad,
            "measured_mechanics_pass": physics, "physics_parameters_match": parameter_match,
            "cad_cae_correspondence_verified": complete,
            "stair_mapping_current": current_map, **p16,
            "stair_cad_readback_match": stair_verified,
            "stair_reference": expected_map["reference"],
            "native_datum_review": datum,
            "lower_chord_reference_pending": expected_map["lower_chord_reference_pending"],
            "p18_connection_pending": expected_map["p18_connection_pending"],
            "geometry_verified_material_pending": pending_material and physics and mapping_ready and p16["p16_support_verified"],
            "status": "CAD_CAE_MATCHED_PENDING_INTERFERENCE_REVIEW" if complete and cad["interference_count"]
            else "JOINT_VERIFIED" if complete else "EVIDENCE_INCOMPLETE_OR_FAILED"}


def find_joint_evidence(design, runs_root):
    """Find current, matching evidence and recompute its verdict instead of trusting a saved status."""
    digest = design_hash(design)
    pending = None
    candidates = sorted(Path(runs_root).glob("*/apdl_audit.json"),
                        key=lambda p:p.stat().st_mtime_ns, reverse=True)
    for physical in candidates:
        folder = physical.parent
        physics_file = folder / "apdl_audit.json"
        frozen_file = folder / "design.json"
        if not physics_file.is_file() or not frozen_file.is_file():
            continue
        try:
            if design_hash(json.loads(frozen_file.read_bytes())) != digest:
                continue
            export = Path("E:/SolidWorks_CAD_Workspace/exports/oem_span_v1") / (folder.name + "_audit.json")
            physics = json.loads(physics_file.read_bytes())
            cad = json.loads(export.read_bytes())
            result = {"cad_audit_path": str(export), "apdl_audit_path": str(physics_file),
                      **joint_acceptance(design, cad, physics)}
            if result["cad_cae_correspondence_verified"]:
                return result
            if pending is None:
                pending = result
        except (OSError, ValueError, KeyError):
            continue
    if pending is not None:
        return pending
    return {"design_sha256": digest, "cad_cae_correspondence_verified": False,
            "status": "AWAITING_CURRENT_ASSEMBLY_EVIDENCE"}
