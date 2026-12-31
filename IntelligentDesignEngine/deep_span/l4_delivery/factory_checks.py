"""V4 research checks, in kN, mm, kN m and MPa. No solver or desktop dependencies.

Inputs may be a DeliveryInputBundle, its JSON image, or a metrics object. Optional
factory_inputs contains loads, bolt_group (or bolt_groups), weld (or welds) and
hanger. A bolt group can supply submodel_prying_evidence directly, or inherit a
station-specific or default record from factory_inputs. Positive axial force is tension.
A modeled response, a load-scaled estimate and an unloading measurement are
deliberately separate evidence.
"""
from __future__ import annotations

from collections.abc import Mapping
from itertools import combinations
import math
import re

from .schema import (DELIVERY_SCHEMA, DeliveryInputBundle, canonical_json, canonical_sha256, enforce_non_release,
                     enforce_research_tree, find_vendor_markers, require, require_finite,
                     require_non_empty_str, require_non_negative, require_positive, verify_payload_seal)

SCHEMA = "V4-FACTORY-CHECKS-1"
CHECKS = ("dynamic_1_25x", "static_1_5x", "bolt_group_gb50017", "weld_gb50661",
          "hanger_interface_envelope")
GRAVITY = 9.80665
_PRYING_EVIDENCE = "submodel_prying_evidence"
_PENDING = "ESCALATE_TO_SHELL181_SUBMODEL"
_RESOLVED = "RESOLVED_BY_SHELL181_SUBMODEL"
_STILL_FAIL = "STILL_FAIL_AFTER_SUBMODEL"


def _num(data, key, *aliases, default=None, signed=False):
    for field in (key, *aliases):
        if field in data and data[field] is not None:
            return (require_finite if signed else require_non_negative)(data[field], field)
    return default


def _count(data, key, default):
    n = data.get(key, default)
    require(type(n) is int and n > 0, f"{key} must be a positive integer")
    return n


def _flag(data, key, default):
    value = data.get(key, default)
    require(type(value) is bool, f"{key} must be boolean")
    return value


def _floor(limits, key, value):
    row = limits.get(key, {})
    return max(value, require_positive(row.get("governing_value", value), key))


def _metrics(source):
    if isinstance(source, DeliveryInputBundle):
        source = source.to_dict()
    require(isinstance(source, Mapping), "expected a delivery bundle or metrics")
    enforce_research_tree(source, SCHEMA)
    selected = source.get("selected", source)
    data = dict(source.get("physics_216_summary", {}))
    data.update(selected.get("metrics", {}))
    data.update(source)
    if "reaction_gate" in selected:
        data["reaction_gate"] = selected["reaction_gate"]
    extra = data.get("factory_inputs", data.get("odd_summary", {}).get("factory_inputs", {}))
    require(isinstance(extra, Mapping), "factory_inputs must be an object")
    data.update(extra)
    data.update(data.get("loads", {}))
    if source.get("schema") == DELIVERY_SCHEMA:
        require(data.get("rated_capacity_kn") == source["rated_capacity_kn"],
                "factory_inputs cannot replace the modeled rated_capacity_kn")
    if "members" in data and not data.get("mass_kg") and "dead_load_kn" not in data:
        from .bom_and_drawing import material_reference
        from .schema import MemberSpec
        members = [MemberSpec.from_dict(row) for row in data["members"]]
        data["mass_kg"] = math.fsum(m.quantity * (m.mass_kg_override if m.mass_kg_override is not None else
            m.section_area_mm2() * m.length_mm() * material_reference(m.material)["density_kg_m3"] * 1e-9)
            for m in members)
        data["mass_from_members"] = True
    return data


def proof_loads(data, limits):
    """Apply the multiplier only to the two live loads. Travel impact also acts on dead weight."""
    mass = _num(data, "mass_kg", "total_mass_kg", "self_weight_kg")
    dead = _num(data, "dead_load_kn", "self_weight_kn", default=mass * GRAVITY / 1000 if mass else None)
    min_point = _floor(limits, "point_load_min_kn", 3.5)
    point = _num(data, "point_load_kn", "concentrated_load_kn", "patch_kn", default=min_point)
    rated = _num(data, "rated_capacity_kn", "rated_load_kn", "rated_payload_kn")
    uniform = _num(data, "distributed_load_kn", "personnel_load_kn", "uniform_load_kn", default=rated)
    if rated is None:
        rated = uniform
    # Same 0.20 m/s, 1 mm rail-step study assumptions as the M1 signed load book.
    impact = _num(data, "dynamic_coefficient", "dynamic_factor", "impact_factor", default=1.1116)
    require(impact >= 1, "dynamic_coefficient cannot reduce gravity loads")
    return dict(dead_load_kn=dead, point_load_kn=point, distributed_load_kn=uniform,
                rated_capacity_kn=rated, dynamic_coefficient=impact,
                point_load_min_kn=min_point, rated_payload_min_kn=_floor(limits, "rated_payload_min_kn", 15.))


def _load_check(data, loads, limits, *, dynamic):
    name = "dynamic" if dynamic else "static"
    factor = _floor(limits, name + "_load_factor", 1.25 if dynamic else 1.5)
    impact = loads["dynamic_coefficient"] if dynamic else 1.
    dead, point, uniform = (loads[k] for k in ("dead_load_kn", "point_load_kn", "distributed_load_kn"))
    rated = loads["rated_capacity_kn"]
    total = impact * (dead + factor * (point + uniform)) if dead and uniform else None
    proof = data.get("proof_envelope", {}).get(name)
    strength_key = "allowable_mpa" if dynamic else "yield_mpa"
    strength = (_num(data, "allowable_stress_mpa", "allowable_mpa") if dynamic else
                _num(data, "yield_mpa", "yield_strength_mpa", "fy_mpa", "f_y_mpa"))
    if dynamic and "allowable_stress_mpa" in limits:
        bound = require_positive(limits["allowable_stress_mpa"]["governing_value"], "allowable_stress_mpa")
        strength = min(strength, bound) if strength is not None else bound
    components = [_num(data, key) for key in ("dead_stress_mpa", "point_stress_mpa", "distributed_stress_mpa")]
    stress = _num(data, name + "_max_stress_mpa", name + "_stress_mpa")
    method = "SUPPLIED_PROOF_RESPONSE"
    if proof is not None:
        require(proof["factor"] == factor and proof["total_load_kn"] == total, "proof load mismatch")
        stress = require_positive(proof["max_stress_mpa"], "proof stress")
        capacity = require_positive(proof[strength_key], strength_key)
        strength = min(strength, capacity) if strength is not None else capacity
        method = "SIGNED_BEAM_ENVELOPE"
    elif all(x is not None for x in components):
        g, p, q = components
        stress = impact * (g + factor * (p + q))
        method = "LINEAR_COMPONENT_ENVELOPE"
    elif stress is None:
        # A legacy service envelope contains neither a matched tare nor the
        # position of the governing point load. Do not certify a ratio estimate.
        service = _num(data, "max_stress_mpa", "stress_mpa")
        reference = _num(data, "reference_live_load_kn", default=rated)
        stress = service * total / (dead + reference) if total and reference and service else None
        method = "LOAD_RATIO_ESTIMATE" if stress is not None else "INSUFFICIENT_DATA"
    util = stress / strength if strength and stress is not None else None
    loads_ok = bool(total and point >= loads["point_load_min_kn"] and
                    uniform >= rated >= loads["rated_payload_min_kn"])
    verified = method not in ("LOAD_RATIO_ESTIMATE", "INSUFFICIENT_DATA") and stress is not None and stress > 0
    result = dict(factor=factor, clause="JT/T 1430—2022 附录A " + ("A.4.3" if dynamic else "A.4.4"),
                  **loads, factored_point_kn=factor * point, factored_distributed_kn=factor * uniform if uniform else None,
                  total_load_kn=total, max_stress_mpa=stress, utilization=util, loads_ok=loads_ok, method=method,
                  **{strength_key: strength})
    result["dynamic_coefficient"] = impact
    if proof:
        result.update(critical_member=proof["critical_member"], critical_case=proof["critical_case"],
                      states=proof["states"], point_positions=proof["point_positions"])
    if dynamic:
        cap = min(1., limits.get("stress_utilization", {}).get("governing_value", 1.))
        minimum = math.ceil(_floor(limits, "dynamic_cycles", 3))
        cycles = _count(data, "dynamic_cycles", minimum)
        result.update(cycles=cycles, required_cycles=minimum, utilization_limit=cap,
                      passed=bool(verified and loads_ok and cycles >= minimum and util is not None and util <= cap))
    else:
        minimum = _floor(limits, "static_hold_minutes", 15)
        hold = _num(data, "hold_minutes", "static_hold_minutes", default=minimum)
        residual = _num(data, "residual_deformation_mm", "residual_deflection_mm", signed=True)
        elastic = bool(verified and util is not None and stress < strength)
        reported = _flag(data, "no_residual_deformation", True)
        no_residual = elastic and loads_ok and hold >= minimum and reported and residual in (None, 0)
        evidence = ("MEASURED" if residual is not None else "REPORTED" if "no_residual_deformation" in data
                    else "ELASTIC_PREDICTION_ONLY" if verified else "INSUFFICIENT_DATA")
        result.update(hold_minutes=hold, required_hold_minutes=minimum, below_yield=elastic,
                      no_residual_deformation=no_residual, residual_deformation_mm=residual,
                      residual_evidence=evidence, unloading_test_required=residual is None,
                      passed=no_residual)
    return result


def _grid(b):
    holes = b.get("bolt_positions_mm", b.get("bolt_layout_mm"))
    if holes is not None:
        require(0 < len(holes) <= 1000, "invalid bolt layout")
        return [(require_finite(x, "bolt x"), require_finite(y, "bolt y")) for x, y in holes]
    pitch = _num(b, "pitch_mm", "bolt_pitch_mm")
    gauge = _num(b, "gauge_mm", "bolt_gauge_mm", default=pitch)
    if not pitch or not gauge:
        return []
    count = _count(b, "bolt_count", b.get("bolts_per_flange", 4))
    cols = _count(b, "columns", b.get("bolt_columns", 2))
    rows = _count(b, "rows", b.get("bolt_rows", count // cols))
    require(rows * cols <= 1000, "invalid bolt layout")
    return [((i - (cols-1)/2) * gauge, (j - (rows-1)/2) * pitch) for i in range(cols) for j in range(rows)]


def _bolt_actions(b, limits):
    """Rigid plane extension N/n + a*y + b*x on the actual bolt centroids, standard holes."""
    p, d0 = 155., 22.
    holes = _grid(b)
    n = len(holes)
    thickness = _num(b, "plate_thickness_mm", "flange_thickness_mm")
    end = _num(b, "end_distance_mm", "end_dist_mm", "bolt_end_distance_mm")
    edge = _num(b, "edge_distance_mm", "edge_dist_mm", "bolt_edge_distance_mm")
    pitch = min((math.dist(a, c) for a, c in combinations(holes, 2)), default=None)
    if n and b.get("flange_dims_mm"):
        h, w, t = (require_positive(x, "flange_dims_mm") for x in b["flange_dims_mm"])
        end = min(h/2 - max(abs(y) for x, y in holes), end if end is not None else h)
        edge = min(w/2 - max(abs(x) for x, y in holes), edge if edge is not None else w)
        thickness = min(t, thickness) if thickness is not None else t
    spacing = {"end": (end, d0 * _floor(limits, "bolt_end_dist_ratio_d0", 2.)),
               "edge": (edge, d0 * _floor(limits, "bolt_edge_dist_ratio_d0", 1.5)),
               "pitch": (pitch, d0 * _floor(limits, "bolt_pitch_min_ratio_d0", 3.))}
    spacing_ok = all(a is not None and a >= minimum for a, minimum in spacing.values())
    hole = _num(b, "hole_diameter_mm", "d0_mm", default=d0)
    pretension = _num(b, "pretension_kn", default=p)
    spec = str(b.get("bolt_spec", "M20 10.9S"))
    grade_limit = _floor(limits, "bolt_grade_exclusive_min", 8.8)
    bolt_ok = (b.get("bolt_grade", "10.9S") == "10.9S" and 10.9 > grade_limit and
               bool(re.fullmatch(r"(?:10\.9S\s+)?M20(?:[x×]\d+)?(?:\s+10\.9S)?", spec))
               and hole == d0 == limits.get("m20_hole_diameter_mm", {}).get("governing_value", d0)
               and pretension == p == limits.get("m20_10_9s_pretension_kn", {}).get("governing_value", p))
    shear = _num(b, "shear_kn", "splice_shear_kn", signed=True)
    axial = _num(b, "axial_kn", "axial_force_kn", "splice_axial_kn", signed=True)
    moment = _num(b, "moment_knm", "bending_moment_knm", "splice_moment_knm", signed=True)
    if moment is None and "moment_nmm" in b:
        moment = require_finite(b["moment_nmm"], "moment_nmm") / 1e6
    secondary = _num(b, "secondary_moment_knm", default=0., signed=True)
    torsion = _num(b, "torsion_knm", default=0., signed=True)
    prying = _num(b, "prying_factor", "prying_amplification")
    reach = _num(b, "prying_lever_mm", "bolt_to_weld_mm")
    if prying is None and reach and edge and edge > 0:
        prying = 1. + reach / edge
    if prying is not None:
        require(prying >= 1., "prying_factor must be >= 1")
    mu = _num(b, "slip_factor", "friction_coefficient", "mu", default=.35)
    require(0 < mu <= .45, "invalid slip factor")
    faces = _count(b, "friction_surfaces", 1)
    planes = _count(b, "shear_planes", 1)
    # Lower-bound study value (Q235 plate). Use the actual plate resistance when declared.
    fc = require_positive(b.get("bearing_strength_mpa", 470.), "bearing_strength_mpa")
    answer = dict(bolt_spec="M20 10.9S", standard="GB 50017—2017 Ch.11 / GB/T 1231—2024",
                  clause="11.4.2、11.4.3、11.5.2、11.5.4", pretension_kn=p, hole_diameter_mm=d0,
                  supplied_spec=spec, supplied_pretension_kn=pretension, supplied_hole_diameter_mm=hole,
                  bolt_count=n, station_id=str(b.get("station_id", "—")), spacing_ok=spacing_ok, bolt_spec_ok=bolt_ok,
                  end_distance_mm=end, edge_distance_mm=edge, pitch_mm=pitch,
                  minimum_mm={k: v[1] for k, v in spacing.items()}, plate_thickness_mm=thickness,
                  prying_factor=prying, slip_factor=mu, bearing_strength_mpa=fc, friction_surfaces=faces,
                  moment_knm=moment, secondary_moment_knm=secondary, torsion_knm=torsion, shear_kn=shear, axial_kn=axial,
                  states=b.get("states"), controlling_cases=b.get("controlling_cases", {}),
                  shear_util=None, friction_shear_util=None, bearing_shear_util=None, tension_util=None,
                  bearing_util=None, prying_util=None, passed=False)
    missing = [k for k in ("axial_kn", "shear_kn", "moment_knm", "plate_thickness_mm", "prying_factor",
                            "end_distance_mm", "edge_distance_mm") if answer[k] is None]
    if n < 2 or n != b.get("bolt_count", b.get("bolts_per_flange", n)):
        missing.append("bolt_positions_mm")
    if missing or not thickness:
        return dict(answer, missing_inputs=missing, status="INSUFFICIENT_DATA")
    cx, cy = (sum(v)/n for v in zip(*holes))
    grid = [(x-cx, y-cy) for x, y in holes]
    xx, yy = (sum(v*v for v in col) for col in zip(*grid))
    if not (xx + yy):
        return dict(answer, status="INVALID_BOLT_LAYOUT")
    xy = sum(x*y for x, y in grid)
    det = xx * yy - xy**2
    if det <= 0:
        if xy or (moment and not yy) or (secondary and not xx):
            return dict(answer, status="UNSUPPORTED_BOLT_AXIS")
        a, c = moment / (yy or 1), secondary / (xx or 1)
    else:
        a, c = (xx*moment - xy*secondary)/det, (yy*secondary - xy*moment)/det
    tension = max(0., max(axial/n + 1000*(a*y+c*x) for x, y in grid))
    # Envelop torsional shear conservatively when the transverse direction is unspecified.
    torsional_shear = abs(torsion)*1000 * max(math.hypot(x, y) for x, y in grid) / (xx + yy)
    v = abs(shear)/n + torsional_shear
    friction = v / (.9 * faces * mu * p)
    tension_f = tension / (.8*p)
    # M20 effective threaded area 245 mm², GB 50017 table 4.4.6, conservatively
    # locating the shear plane in the thread. Interactions per 11.4.3-1/2.
    shear_b = v / (planes * 245 * 310 / 1000)
    tension_b = tension / (245 * 500 / 1000)
    bearing = v * (1.2 if tension else 1.) / (20 * thickness * fc / 1000)
    connection = b.get("connection_type", "friction")
    require(connection in ("friction", "bearing"), "unknown bolt connection_type")
    allowed = connection == "friction" or not _flag(b, "direct_dynamic", True)
    tension_util = tension_f if connection == "friction" else tension_b
    return dict(answer, shear_util=friction if connection == "friction" else shear_b, friction_shear_util=friction,
                bearing_shear_util=shear_b, friction_tension_util=tension_f, bearing_tension_util=tension_b,
                tension_util=tension_util, bearing_util=bearing,
                max_bolt_tension_kn=tension, max_bolt_shear_kn=v, torsional_shear_kn=torsional_shear,
                connection_type=connection, connection_allowed=allowed)


def _bolt_interaction(row, factor):
    """Only the prying multiplier changes between the two evaluations."""
    friction = row["friction_shear_util"] + row["friction_tension_util"] * factor
    bearing = math.hypot(row["bearing_shear_util"], row["bearing_tension_util"] * factor)
    interaction = friction if row["connection_type"] == "friction" else bearing
    governing = max(interaction, row["bearing_util"])
    passed = bool(row["bolt_spec_ok"] and row["spacing_ok"] and row["connection_allowed"] and governing <= 1.)
    return dict(prying_factor=factor, prying_util=row["tension_util"] * factor,
                friction_interaction_util=friction, bearing_interaction_util=bearing,
                governing_interaction_util=interaction, governing_util=governing,
                passed=passed, status="PASS" if passed else "FAIL")


def _verified_prying_evidence(record):
    """Validate a supplied receipt. No solver or external result file is opened here."""
    require(isinstance(record, Mapping), "submodel_prying_evidence must be an object")
    enforce_non_release(record.get("engineering_release"), _PRYING_EVIDENCE)
    for key in ("ansys_zero_error", "shell181_contact_verified"):
        require(record.get(key) is True, f"submodel_prying_evidence requires {key}=True")
    factor = require_finite(record.get("prying_factor"), "submodel prying_factor")
    require(factor >= 1., "submodel prying_factor must be >= 1")
    digest = record.get("result_sha256")
    require(isinstance(digest, str) and re.fullmatch(r"[0-9a-fA-F]{64}", digest) is not None,
            "invalid submodel result_sha256")
    evidence = dict(submodel_id=require_non_empty_str(record.get("submodel_id"), "submodel_id"),
                    prying_factor=factor, result_sha256=digest.lower(), ansys_zero_error=True,
                    shell181_contact_verified=True, engineering_release=False)
    if "station_id" in record:
        evidence["station_id"] = require_non_empty_str(record["station_id"], "station_id")
    if "stiffened_flange_note" in record:
        require(isinstance(record["stiffened_flange_note"], str), "invalid stiffened_flange_note")
        evidence["stiffened_flange_note"] = record["stiffened_flange_note"]
    if "max_bolt_tension_kn" in record:
        evidence["max_bolt_tension_kn"] = require_non_negative(record["max_bolt_tension_kn"], "max_bolt_tension_kn")
    # The bundle also archives the original input, including any extra metadata.
    require(not find_vendor_markers(canonical_json(record)), "non-neutral submodel evidence")
    return evidence


def _prying_decision(row, factor, evidence, source):
    """Compute the two stages from unchanged bolt actions, also used to verify sealed receipts."""
    if "connection_type" in row:
        require(require_finite(factor, "simplified_prying_factor") >= 1., "invalid simplified prying factor")
        result = _bolt_interaction(row, factor)
    else:
        result = dict(prying_factor=factor, passed=False)
    util = result.get("governing_util")
    simplified = dict(simplified_prying_factor=factor, simplified_governing_util=util,
                      simplified_passed=result["passed"])
    escalation = dict(**simplified, status="NOT_EVALUATED" if util is None else "NOT_REQUIRED",
                      evidence_used=False, engineering_release=False)
    result.update(**simplified, multi_fidelity_escalation=escalation)
    if evidence is not None:
        station = row["station_id"]
        require(source in ("bolt_group", "station_id", "default"), "invalid submodel evidence source")
        require(evidence.get("station_id", station) == station, "submodel station_id mismatch")
    if util is None or util <= 1.:
        return result
    if evidence is None:
        escalation["status"] = _PENDING
        return result

    # Keep raw group actions, plate bearing, spacing, bolt grade and the direct
    # dynamic restriction independent of the supplied stiffened-flange factor.
    provenance = dict(submodel_prying_factor=evidence["prying_factor"],
                      submodel_id=evidence["submodel_id"], submodel_result_sha256=evidence["result_sha256"])
    result.update(_bolt_interaction(row, evidence["prying_factor"]), **provenance)
    escalation.update(**provenance, evidence_used=True, evidence_source=source,
                      submodel_prying_evidence=evidence, submodel_governing_util=result["governing_util"],
                      status=_RESOLVED if result["passed"] else _STILL_FAIL)
    return result


def _bolt(b, limits, *, by_station=None):
    row = _bolt_actions(b, limits)
    station = row["station_id"]
    evidence = source = None
    if _PRYING_EVIDENCE in b:
        evidence = _verified_prying_evidence(b[_PRYING_EVIDENCE])
        source = "bolt_group"
    elif by_station:
        evidence = by_station.get(station, by_station.get("default"))
        source = "station_id" if station in by_station else "default"
    row.update(_prying_decision(row, row["prying_factor"], evidence, source))
    return row


def _bolt_rows(groups, data, limits):
    records = data.get(_PRYING_EVIDENCE, {})
    require(isinstance(records, Mapping), "submodel_prying_evidence must be keyed by station_id or default")
    if "prying_factor" in records and len(groups) == 1:
        if groups[0] is data:  # The legacy flat metrics form is itself a single group.
            return [_bolt(data, limits)]
        records = {"default": records}
    by_station = {require_non_empty_str(k, "station_id"): _verified_prying_evidence(v)
                  for k, v in records.items()}
    require(len(by_station) == len(records), "duplicate submodel station_id")
    require(not any(find_vendor_markers(k) for k in by_station), "non-neutral submodel station_id")
    rows = []
    for group in groups:
        if group is data:
            group = {k: v for k, v in group.items() if k != _PRYING_EVIDENCE}
        rows.append(_bolt(group, limits, by_station=by_station))
    return rows


def _escalation_summary(rows):
    counts = dict.fromkeys(("NOT_EVALUATED", "NOT_REQUIRED", _PENDING, _RESOLVED, _STILL_FAIL), 0)
    for row in rows:
        counts[row["multi_fidelity_escalation"]["status"]] += 1
    return dict(total_groups=len(rows), status_counts=counts, pending_count=counts[_PENDING],
                resolved_count=counts[_RESOLVED], still_failed_count=counts[_STILL_FAIL],
                escalated_count=counts[_PENDING] + counts[_RESOLVED] + counts[_STILL_FAIL],
                engineering_release=False)


def _validate_escalations(checks):
    group = checks["bolt_group_gb50017"]
    rows = group.get("locations", [group])
    if "multi_fidelity_escalation_summary" not in checks:
        require(all("multi_fidelity_escalation" not in r and "submodel_id" not in r for r in (group, *rows)),
                "missing escalation summary")
        return  # Pre-escalation receipt, verified against its original bundle during archive replay.
    for row in rows:
        detail = row.get("multi_fidelity_escalation")
        require(isinstance(detail, Mapping), "missing multi_fidelity_escalation")
        evidence = _verified_prying_evidence(detail[_PRYING_EVIDENCE]) if _PRYING_EVIDENCE in detail else None
        expected = _prying_decision(row, row.get("simplified_prying_factor"), evidence, detail.get("evidence_source"))
        require(all(k in row and row[k] == v for k, v in expected.items()), "inconsistent bolt escalation")
    require(checks["multi_fidelity_escalation_summary"] == _escalation_summary(rows),
            "inconsistent escalation summary")
    if "locations" in group:
        expected = _governing(rows, ("governing_interaction_util", "bearing_util"))
        require(canonical_json(group) == canonical_json(expected), "inconsistent governing bolt group")


def _weld(w, limits):
    """Continuous right-angle fillets. Input length is gross length per weld line."""
    t = _num(w, "base_thickness_mm", "plate_thickness_mm", "parent_thickness_mm")
    hf = _num(w, "fillet_mm", "fillet_size_mm", "weld_leg_mm", "hf_mm")
    length = _num(w, "length_mm", "weld_length_mm")
    normal = _num(w, "tension_kn", "normal_kn", "axial_kn", "weld_tension_kn", signed=True)
    shear = _num(w, "shear_kn", "weld_shear_kn", signed=True)
    dynamic = _flag(w, "direct_dynamic", True)
    fatigue = _flag(w, "fatigue_required", dynamic)
    grade_max = min(2, limits.get("fatigue_fillet_grade_max", {}).get("governing_value", 2)) if fatigue else 3
    grade = _count(w, "quality_grade", None) if "quality_grade" in w else None
    require(grade is None or grade <= 3, "weld quality_grade must be 1, 2 or 3")
    strength = _num(w, "strength_mpa", "weld_strength_mpa", "allowable_weld_mpa")
    minimum = None
    if t:
        minimum = max(_floor(limits, "fillet_min_mm", 5 if dynamic else 3),
                      3 if t <= 6 else 5 if t <= 12 else 6 if t <= 20 else 8)
    he = 7 * hf / 10 if hf else None
    lw = max(0., length-2*hf) if length and hf else None
    beta = 1. if dynamic else 1.22
    answer = dict(standard="GB 50661—2011 / GB 50017—2017", clause="表5.4.2、11.2.2、11.3.4、表11.3.5",
                  station_id=str(w.get("station_id", "—")), base_thickness_mm=t, min_fillet_mm=minimum,
                  min_effective_throat_mm=7*minimum/10 if minimum else None,
                  fillet_mm=hf, effective_throat_mm=he, effective_length_mm=lw, beta_f=beta, strength_mpa=strength,
                  tension_kn=normal, shear_kn=shear, stress_util=None, passed=False,
                  ndt_standard="JT/T 1430—2022 7.5.2 / NB/T 47013.3 / NB/T 47013.5",
                  ndt_requirement="超声 UT、渗透 PT 按适用接头选用。动载疲劳等强横向对接受拉一级、受压不低于二级。"
                                  "直接动载且需疲劳验算的角焊缝按 GB 50661 第 5.1.5 条不低于二级。"
                                  "检测等级与比例须按图样和检测工艺核签。",
                  quality_grade=grade, required_quality_grade_max=grade_max, ndt_verified=False)
    if not all((t, hf, length, strength)) or shear is None or normal is None:
        return dict(answer, status="INSUFFICIENT_DATA")
    if not lw:
        return dict(answer, status="FAIL")
    count = _count(w, "weld_count", 1)
    long_factor = max(.5, min(1., 1.5-lw/(120*hf))) if _flag(w, "lap_joint", False) else 1.
    area = count * lw * he * long_factor
    sigma, tau = 1000 * abs(normal)/area, 1000 * abs(shear)/area
    util = math.hypot(sigma / beta, tau) / strength
    geometry = (hf >= minimum and lw >= max(40., 8*hf) and _num(w, "gap_mm", default=0.) <= 1.5
                and (not dynamic or _flag(w, "continuous", True)))
    passed = bool(geometry and util <= 1 and (grade is None or grade <= grade_max))
    return dict(answer, normal_stress_mpa=sigma, shear_stress_mpa=tau, stress_util=util,
                geometry_ok=geometry, weld_count=count, length_factor=long_factor,
                passed=passed, status="PASS" if passed else "FAIL")


def _hanger(data, limits):
    """Envelope simultaneous rail reactions, keeping downward load and uplift separate."""
    extra = data.get("hanger", data.get("hanger_interface", {}))
    h = {**data, **extra}
    rows = [*data.get("reaction_gate", {}).get("cases", ()), *data.get("reaction_cases", ()),
            *extra.get("reaction_cases", ()),
            *data.get("proof_reactions", ())]

    def bound(*keys, select=max):
        values = [_num(row, key) for row in (data, extra) for key in keys if row.get(key) is not None]
        return select(values, default=None)

    wheel = bound("max_wheel_load_kn", "wheel_load_kn", "wheel_kn")
    group = bound("max_multi_wheel_load_kn", "max_rail_load_kn", "max_rail_reaction_kn")
    uplift = bound("max_uplift_kn", "uplift_kn")
    lateral = bound("park_wind_force_kn", "park_lateral_kn", "max_lateral_load_kn")
    area = bound("wind_area_m2", "projected_area_m2")
    effective_area = bound("effective_wind_area_m2")
    if area:
        effective_area = max(effective_area or 0., area * require_positive(h.get("drag_coefficient", 1.), "drag"))
    modeled_pressure = _num(data, "wind_park_pa", "park_wind_pa")
    pressure = bound("wind_park_pa", "park_wind_pa")
    if "park_wind_pa" in limits:
        pressure = _floor(limits, "park_wind_pa", pressure or 0.)
    if effective_area and pressure is not None:
        lateral = max(lateral or 0., effective_area * pressure / 1000)
    controls = {}
    positions = data.get("rail_positions_mm") or ()
    per_rail = []
    for i, row in enumerate(rows):
        label = str(row.get("label", i + 1))
        seats = [require_finite(v, "seat_kn") for v in row.get("seat_kn", ())]
        rails = [require_finite(v, "rail_kn") for v in row.get("rail_kn", ())]
        if seats:
            require(len(seats) % 2 == 0, "two seats required per rail")
            paired = [sum(seats[j:j+2]) for j in range(0, len(seats), 2)]
            require(not rails or (len(rails) == len(paired) and
                    all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(rails, paired))), "rail/seat imbalance")
            rails = paired
            # M2 mechanics uses four wheels per seat and a 1.15 inequality factor.
            one = max(0., max(seats)) * 1.15 / 4
            if wheel is None or one >= wheel:
                wheel, controls["wheel"] = one, label
        if rails:
            if not per_rail:
                require(not positions or len(positions) == len(rails), "rail count differs from model")
                per_rail = [dict(rail_index=j+1, rail_x_mm=positions[j] if positions else None,
                                 max_wheel_load_kn=None, max_multi_wheel_load_kn=0., max_uplift_kn=0.,
                                 vertical_case=None, wheel_case=None, uplift_case=None)
                            for j in range(len(rails))]
            require(len(rails) == len(per_rail), "inconsistent rail count in reaction history")
            for j, (rail, support) in enumerate(zip(rails, per_rail)):
                pair = seats[2*j:2*j+2]
                if pair:
                    force = max(0., max(pair)) * 1.15 / 4
                    if support["max_wheel_load_kn"] is None or force > support["max_wheel_load_kn"]:
                        support.update(max_wheel_load_kn=force, wheel_case=label)
                if rail > support["max_multi_wheel_load_kn"]:
                    support.update(max_multi_wheel_load_kn=rail, vertical_case=label)
                up = max(0., -min([rail, *pair]))
                if up > support["max_uplift_kn"]:
                    support.update(max_uplift_kn=up, uplift_case=label)
            if group is None or max(rails) > group:
                group, controls["multi_wheel"] = max(0., max(rails)), label
            up = max(0., -min(rails + seats))
            if uplift is None or up > uplift:
                uplift = up
                if up:
                    controls["uplift"] = label
        if row.get("overturning_group") == "k_park" and "wind_n" in row:
            force = abs(require_finite(row["wind_n"], "wind_n")) / 1000
            if lateral is None or force > lateral:
                lateral, controls["park_wind"] = force, label
    for row in (data, extra):
        if "wheel_loads_kn" not in row:
            continue
        values = [require_finite(v, "wheel_loads_kn") for v in row["wheel_loads_kn"]]
        require(bool(values), "empty wheel_loads_kn")
        wheel = max(wheel or 0., max(values))
        group = max(group or 0., sum(values))
        uplift = max(uplift or 0., -min(values), -sum(values))
    count = _count(h, "hangers_per_rail", 1)
    wind_count = _count(h, "wind_resisting_hangers", 1)
    tension = bound("max_hanger_tension_kn", "hanger_tension_kn")
    shear = bound("max_hanger_shear_kn", "hanger_shear_kn")
    if group is not None:
        tension = max(tension or 0., max(group, uplift or 0.) / count)
    if lateral is not None:
        shear = max(shear or 0., lateral / wind_count)
    capacity = bound("hanger_pullout_capacity_kn", "pullout_capacity_kn", "anchor_capacity_kn", select=min)
    sf = capacity / tension if capacity is not None and tension else None
    minimum = _floor(limits, "hanger_pullout_safety_factor_min", 2.)
    for support in per_rail:
        force = max(support["max_multi_wheel_load_kn"], support["max_uplift_kn"]) / count
        support.update(max_hanger_tension_kn=force, required_pullout_capacity_kn=minimum*force)
    wheel_limit = bound("wheel_load_limit_kn", "wheel_limit_kn", select=min)
    if "wheel_limit_kn" in limits:
        cap = require_positive(limits["wheel_limit_kn"]["governing_value"], "wheel_limit_kn")
        wheel_limit = min(wheel_limit, cap) if wheel_limit is not None else cap
    complete = (all(x is not None for x in (wheel, group, uplift, lateral, tension, shear, sf, wheel_limit))
                and wheel > 0 and group >= wheel)
    reanalysis = bool(rows and modeled_pressure is not None and pressure > modeled_pressure)
    passed = bool(complete and not reanalysis and wheel <= wheel_limit and sf >= minimum)
    return dict(standard="JTG D60—2015 / JT/T 1430—2022", clause="JT/T 1430 附录B B.3.1",
                max_wheel_load_kn=wheel, max_multi_wheel_load_kn=group, max_uplift_kn=uplift,
                max_park_lateral_kn=lateral, park_wind_pa=pressure, effective_wind_area_m2=effective_area,
                max_hanger_tension_kn=tension, max_hanger_shear_kn=shear,
                hangers_per_rail=count, wind_resisting_hangers=wind_count, pullout_capacity_kn=capacity,
                wheel_load_limit_kn=wheel_limit, pullout_safety_factor=sf, required_safety_factor=minimum,
                required_pullout_capacity_kn=minimum*tension if tension is not None else None,
                controlling_cases=controls, case_count=len(rows), rail_envelopes=per_rail, passed=passed,
                vertical_wind_reanalysis_required=reanalysis, modeled_park_wind_pa=modeled_pressure,
                status="PASS" if passed else "REANALYSIS_REQUIRED" if reanalysis else
                "FAIL" if complete else "INSUFFICIENT_DATA")


def _governing(rows, ratios):
    """Keep the controlling joint and its own coherent location, forces and geometry."""
    require(bool(rows), "empty connection set")
    if len(rows) == 1:
        return rows[0]
    def score(row):
        return (not row["passed"], max((row.get(key) or 0.) for key in ratios),
                math.hypot(row.get("tension_kn") or 0., row.get("shear_kn") or 0.))
    worst = max(rows, key=score)
    summary = dict(worst, checked_count=len(rows), failed_count=sum(not r["passed"] for r in rows),
                   locations=rows)
    if "spacing_ok" in worst:
        summary["spacing_ok"] = all(r["spacing_ok"] for r in rows)
        summary["spacing_failures"] = [r["station_id"] for r in rows if not r["spacing_ok"]]
    return summary


def run_factory_checks(bundle_or_metrics, norm_contract=None):
    """Compute and seal the five V4 checks. Absent evidence never produces a passing check."""
    from .norm_bridge import contract_for_bundle, validate_contract
    if isinstance(bundle_or_metrics, Mapping) and bundle_or_metrics.get("schema") == DELIVERY_SCHEMA:
        bundle_or_metrics = DeliveryInputBundle.from_dict(bundle_or_metrics)
    if isinstance(bundle_or_metrics, DeliveryInputBundle):
        norm_contract = contract_for_bundle(bundle_or_metrics, norm_contract)
    elif norm_contract is not None:
        norm_contract = validate_contract(norm_contract)
    limits = (norm_contract or {}).get("governing_limits", {})
    data = _metrics(bundle_or_metrics)
    loads = proof_loads(data, limits)
    groups = data.get("bolt_groups")
    if groups is None:
        base = data.get("bolt_group", data.get("bolts", data))
        stations = data.get("splice_stations", ())
        groups = ([dict(row, plate_thickness_mm=row["flange_dims_mm"][-1]) for row in stations]
                  if stations and base is data else [base])
    welds = data.get("welds", [data.get("weld", data)])
    bolts = _bolt_rows(groups, data, limits)
    result = dict(schema=SCHEMA, engineering_release=False,
                  norm_status=(norm_contract or {}).get("status", "NOT_SUPPLIED"),
                  contract_sha256=(norm_contract or {}).get("contract_sha256"),
                  dynamic_1_25x=_load_check(data, loads, limits, dynamic=True),
                  static_1_5x=_load_check(data, loads, limits, dynamic=False),
                  bolt_group_gb50017=_governing(bolts, ("governing_interaction_util", "bearing_util")),
                  multi_fidelity_escalation_summary=_escalation_summary(bolts),
                  weld_gb50661=_governing([_weld(w, limits) for w in welds], ("stress_util",)),
                  hanger_interface_envelope=_hanger(data, limits))
    result["overall_pass"] = (result["norm_status"] in ("NOT_SUPPLIED", "PASS")
                              and all(result[k]["passed"] for k in CHECKS))
    require(not find_vendor_markers(canonical_json(result)), "non-neutral factory evidence")
    result["factory_checks_sha256"] = canonical_sha256(result)
    return result


# Preserve the established delivery entry point and expose the evaluation API.
evaluate_factory_checks = run_factory_checks


def validate_factory_checks(checks, contract):
    require(checks.get("schema") == SCHEMA and verify_payload_seal(checks, "factory_checks_sha256"),
            "invalid factory_checks_sha256 or schema")
    enforce_research_tree(checks, SCHEMA)
    enforce_non_release(checks.get("engineering_release"), SCHEMA)
    _validate_escalations(checks)
    require(checks.get("contract_sha256") == contract["contract_sha256"] and
            checks.get("norm_status") == contract["status"], "factory_checks norm_contract mismatch")
    require(checks.get("overall_pass") is (contract["status"] == "PASS" and
            all(checks[k]["passed"] is True for k in CHECKS)), "inconsistent factory_checks verdict")
    return checks
