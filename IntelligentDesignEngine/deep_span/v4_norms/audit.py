"""Full-vehicle parameter screening. Missing measurements never count as compliance."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import replace
import json
import re

from .contract import _replay, normalize_corrosion_env
from .limits import BOLT_DISTANCES, MODULES, Bound, bind_limits, number, parse_value
from .registry import find_vendor_markers, load_registry, require, to_plain

_ALIASES = {
    "clear_width_mm": ("net_width_mm", "truss_clear_width_mm", "walkway_width_mm"),
    "guard_height_mm": ("guardrail_height_mm",),
    "kickplate_height_mm": ("toe_board_height_mm", "kickplate_mm"),
    "entrance_kickplate_height_mm": ("entry_kickplate_height_mm",),
    "ladder_rung_pitch_mm": ("rung_pitch_mm",),
    "cage_present": ("has_cage", "ladder_cage_present"),
    "cage_start_height_mm": ("cage_start_mm",),
    "bolt_hole_diameter_mm": ("d0_mm", "hole_diameter_mm"),
    "bolt_end_distance_mm": ("bolt_end_dist_mm",),
    "bolt_edge_distance_mm": ("bolt_edge_dist_mm",),
    "bolt_pitch_mm": ("bolt_spacing_mm",),
    "transport_length_mm": ("segment_length_mm", "transport_segment_length_mm", "max_segment_length_mm"),
    "transport_width_mm": ("segment_width_mm", "transport_segment_width_mm"),
    "transport_height_mm": ("segment_height_mm", "transport_segment_height_mm"),
    "site_reference_wind_m_s": ("site_design_wind_m_s",),
    "coating_dft_um": ("dry_film_thickness_um", "coating_thickness_um"),
    "control_cabinet_ip": ("cabinet_ip",),
    "dynamic_load_factor": ("dynamic_test_factor",),
    "static_load_factor": ("static_test_factor",),
    "estop_required_each_station": ("estop_each_station",),
    "wind_interlock_required": ("wind_interlock",),
    "independent_brake_required": ("independent_brake",),
    "rail_brake_required": ("rail_brake",),
    "emergency_recovery_required": ("emergency_recovery",),
    "zinc_chromate_required": ("zinc_chromate",),
    "bolt_coating_required": ("bolt_coating",),
    "hanger_pullout_safety_factor": ("pullout_safety_factor",),
}


def _read(params, field, key=None):
    names = {field, *_ALIASES.get(field, ())}
    if key:
        names.add(key)
    values = [params[k] for k in sorted(names) if k in params]
    require(len(values) <= 1, f"重复提供 {field}，请保留一种表示。")
    return values[0] if values else None


def _positive(value, key):
    v = number(value, key)
    require(v > 0, f"{key} 应为正数。")
    return v


def _module(params, key):
    sources = [params]
    for name in ("safety_modules_summary", "safety_modules"):
        if name in params:
            require(isinstance(params[name], Mapping), "安全模块应按名称提供。")
            sources.append(params[name])
    entries = [src[key] for src in sources if key in src]
    require(len(entries) <= 1, f"重复的安全模块 {key}")
    if not entries:
        return None, {}
    value = entries[0]
    if isinstance(value, Mapping):
        value = value.get("count")
    if value is None or type(value) is bool:
        return value, {}
    require(type(value) is int and value >= 0, "模块数量必须是非负整数。")
    return value > 0, {"count": value}


def _ladder(params, bound, limit, trigger):
    installed = params.get("ladder_present")
    require(installed is None or type(installed) is bool, "直梯状态须为布尔值。")
    if installed is False:
        require(not any(k in params for k in ("ladder_height_mm", "ladder_width_mm",
                    "ladder_rung_pitch_mm", "cage_start_height_mm", "cage_diameter_mm"))
                and _read(params, "cage_present") in (None, False), "申报无梯但存在梯笼参数。")
        return "N_A", None, "已声明无直梯。", {}
    if not bound.key.startswith("cage_"):
        return None
    height = params.get("ladder_height_mm")
    present = _read(params, "cage_present")
    require(type(present) is bool or present is None, "护笼状态须为布尔值。")
    if height is None:
        if bound.key == "cage_required_height_mm" or present is not True:
            return "UNVERIFIED", None, "缺少直梯垂高，无法判定护笼适用性。", {}
        return None
    height = _positive(height, "ladder_height_mm")
    if bound.key == "cage_required_height_mm":
        evidence = {"cage_present": present, "trigger_mm": limit}
        if height < limit:
            return "PASS", height, "梯高低于设置护笼的触发值。", evidence
        if present is None:
            return "UNVERIFIED", height, "梯高达到触发值，缺少护笼配置记录。", evidence
        return ("PASS" if present else "FAIL", height, "梯高达到触发值，须设护笼。", evidence)
    if height < trigger and present is not True:
        require(_read(params, bound.field) is None, "已提供笼体尺寸，须确认护笼配置。")
        return "N_A", None, "低于触发高度且未配置护笼。", {}
    return None


def _transport(params, bound, value):
    segments = params.get("transport_segments")
    if segments is None:
        return value, {}
    require(isinstance(segments, (list, tuple)) and segments, "运输分节清单为空或无效。")
    dim = bound.field.removeprefix("transport_")
    raw = [s.get(dim) if isinstance(s, Mapping) else s if dim == "length_mm" else value
           for s in segments]
    if value is not None:
        raw = [v if v is not None else value for v in raw]
    sizes = [_positive(v, dim) if v is not None else None for v in raw]
    if value is not None:
        sizes.append(_positive(value, dim))
    return max((v for v in sizes if v is not None), default=None), {
        "segments_mm": sizes[:len(segments)], "incomplete": None in sizes,
    }


def _bolt_ratio(params, bound, ratio):
    distance = _read(params, BOLT_DISTANCES[bound.key])
    if distance is None:
        return ratio, {}
    hole = _read(params, "bolt_hole_diameter_mm", "m20_hole_diameter_mm")
    if hole is None:
        return None, {"distance_mm": distance}
    actual = number(distance, bound.field) / _positive(hole, "d0")
    if ratio is not None:
        require(abs(number(ratio, bound.key) - actual) <= 1e-9, "申报比值与实测孔径、距离不一致。")
    return actual, {"hole_diameter_mm": hole, "distance_mm": distance}


def _grade(value):
    if isinstance(value, str):
        require(re.fullmatch(r"\d+\.\d[Ss]?", value) is not None, "螺栓等级格式无效。")
        return float(value.rstrip("Ss"))
    return number(value, "bolt_grade")


def _fillet(params, table):
    t = params.get("weld_thickness_mm")
    dynamic = params.get("weld_dynamic")
    if t is None or dynamic is None:
        return None
    t = _positive(t, "weld_thickness_mm")
    require(type(dynamic) is bool, "缺少有效的焊缝动载标记。")
    if t <= table["t1_mm"]:
        return table["fillet_thin_dynamic_mm" if dynamic else "fillet_thin_static_mm"]
    if t <= table["t2_mm"]:
        return table["fillet_medium_mm"]
    return table["fillet_thick_mm" if t <= table["t3_mm"] else "fillet_heavy_mm"]


def _measure(params, bound: Bound, limit, decisions, registry, env):
    key = bound.key
    detail = {}
    if bound.category == "ladder":
        trigger = decisions["cage_required_height_mm"]["governing_value"]
        special = _ladder(params, bound, limit, trigger)
        if special:
            return special
    raw = _read(params, bound.field, key)
    if key in MODULES:
        raw, detail = _module(params, key)
    elif key in BOLT_DISTANCES:
        raw, detail = _bolt_ratio(params, bound, raw)
    elif key == "m20_10_9s_pretension_kn":
        scope = registry.get(bound.rule_id)["applies_to"]
        detail = {k: params.get(k) for k in scope}
        if None in detail.values():
            return "UNVERIFIED", raw, "须确认公称直径和螺栓等级后再取预拉力。", detail
        detail["bolt_grade"] = _grade(detail["bolt_grade"])
        if detail != scope:
            return "UNVERIFIED", raw, "超出 M20、10.9 级预拉力取值范围，须另行查表。", detail
    elif bound.category == "transport":
        raw, detail = _transport(params, bound, raw)
    elif key == "fillet_min_mm":
        table = registry.get(bound.rule_id)["numeric_limits"]
        floor = _fillet(params, table)
        if floor is None:
            if raw is None or number(raw, key) >= limit:
                return "UNVERIFIED", raw, "缺少表 5.4.2 计算板厚或动载条件。", {}
        else:
            limit = max(limit, floor)
            detail = {"table_min_mm": floor, "effective_limit": limit,
                      "weld_thickness_mm": params["weld_thickness_mm"], "weld_dynamic": params["weld_dynamic"]}
    elif key == "coating_dft_um" and "corrosion_env" in params:
        coating = normalize_corrosion_env(params["corrosion_env"])
        require(coating["corrosion_env"] == env, "设计腐蚀环境与契约不一致，须按实际环境重新仲裁。")
        if coating["iso_class"]:
            detail = coating
    elif key == "bolt_grade_exclusive_min" and raw is not None:
        raw = _grade(raw)
    if raw is None:
        return "UNVERIFIED", None, f"缺少 {bound.field} 的有效记录。", detail
    if bound.unit == "IP":
        ratings = raw.split("/") if isinstance(raw, str) else [raw]
        values = [parse_value(bound, item) for item in ratings]
        if any(bound.accepts(v, limit) for v in values):
            return "PASS", raw, "防尘及防水两位均满足要求。", detail
        if any(v // 10 >= limit // 10 and v % 10 > 6 for v in values):
            return "UNVERIFIED", raw, "另需覆盖规定喷水或溅水等级的试验证据。", detail
        return "FAIL", raw, "防尘或防水等级不足。", detail

    value = parse_value(bound, raw)
    if bound.direction != "required" and value <= 0:
        return "FAIL", value, "实测尺寸、等级、载荷或比值须为正数。", detail
    if not bound.accepts(value, limit):
        return "FAIL", value, "不满足主控限制。", detail
    if detail.get("incomplete"):
        return "UNVERIFIED", value, "部分运输分节缺少该方向的外廓尺寸。", detail
    return "PASS", value, "符合本项筛查条件。", detail


# Reference selections are conditional. A different section or tolerance class
# needs a separate review rather than an invented severity order for product names.
_SELECTIONS = {
    "stainless_grade": ("V4-STAINLESS", "stainless_grade_min"),
    "al_checker_plate_mm": ("V4-CHECKER", "al_checker_plate_min_mm"),
    "track_beam_spec": ("V4-TRACK", "track_beam_spec"),
    "al_extrusion_grade": ("V4-EXTRUSION", "al_extrusion_grade"),
    "steel_grating_spec": ("V4-GRATING", "steel_grating_spec"),
    "machining_linear_class": ("V4-MACHINING", "machining_linear_class"),
    "machining_geom_class": ("V4-MACHINING", "machining_geom_class"),
    "welding_linear_class": ("V4-WELD-TOL", "welding_linear_class"),
    "welding_geom_class": ("V4-WELD-TOL", "welding_geom_class"),
    "sound_barrier_ref_bom_exclude": ("V4-BARRIER-UPRIGHT", "sound_barrier_ref_bom_exclude"),
}


def _selected_checks(params, registry):
    for field, (rid, key) in _SELECTIONS.items():
        if field not in params:
            continue
        value = params[field]
        rule = registry.get(rid)
        target = (rule["numeric_limits"] or rule["requirements"])[key]
        direction, unit = "eq", ""
        if field == "stainless_grade":
            family, strength = target.split("-")
            match = re.fullmatch(r"([A-Z]\d)-(\d+)", str(value).upper())
            ok = match and match[1] == family and int(match[2]) >= int(strength)
            direction = "min"
        elif field == "al_checker_plate_mm":
            ok = type(value) in (int, float) and value >= target
            direction, unit = "min", "mm"
        elif type(target) is bool:
            ok = value is target
        elif field == "track_beam_spec":
            ok = re.sub(r"\s", "", str(value)).lower().replace("×", "x") == target.lower()
        else:
            ok = value == target
        state, reason = "PASS", "符合所选项目参数。"
        if value is None or (not ok and direction == "eq" and type(target) is str):
            state, reason = "UNVERIFIED", "资料缺失或偏离项目参考选型，须另核适用性。"
        elif not ok:
            state, reason = "FAIL", "不满足选用条件。"
        yield {
            "item_id": "TR-" + field.replace("_", "-").upper(), "category": "selection",
            "parameter": key, "key": key, "field": field, "actual": value,
            "standard_code": rule["standard_code"], "clause_ref": rule["clause"],
            "rule_id": rid, "governing_source_id": rid, "governing_value": target,
            "provenance_tier": rule["provenance_tier"], "limit_text": "，".join(rule["key_limits"]),
            "unit": unit, "direction": direction, "status": state, "passed": state == "PASS",
            "reason": reason, "evidence": {},
        }


def _coverage(checks):
    states = Counter(c["status"] for c in checks)
    applicable = len(checks) - states["N_A"]
    checked = states["PASS"] + states["FAIL"]
    clauses = defaultdict(list)
    for c in checks:
        if c["status"] != "N_A":
            clauses[c["standard_code"], c["clause_ref"]].append(c["status"])
    covered = sum("UNVERIFIED" not in group for group in clauses.values())
    return {
        "total": len(checks), "applicable": applicable, "checked": checked,
        "passed": states["PASS"], "failed": states["FAIL"], "unverified": states["UNVERIFIED"],
        "not_applicable": states["N_A"], "ratio": checked / applicable if applicable else 0.0,
        "total_clauses": len(clauses), "covered_clauses": covered,
        "clause_coverage_ratio": covered / len(clauses) if clauses else 0.0,
    }


def audit_design_against_contract(design_params: Mapping, contract: Mapping) -> dict:
    """Audit declared measurements against a replayed contract, never infer missing evidence."""
    require(isinstance(design_params, Mapping), "expected design parameters")
    require(design_params.get("engineering_release", False) is False, "engineering_release must be false")
    params = to_plain(design_params)
    require(not find_vendor_markers(json.dumps(params, ensure_ascii=False, allow_nan=False)),
            "non-neutral design input")
    registry = load_registry()
    verified = _replay(contract, registry)
    env = verified.request["corrosion_env"]
    bounds = bind_limits(registry, env)
    decisions = verified.governing_limits
    trace = {t["parameter"]: t for t in verified.clause_traceability}
    checks = []

    for key, decision in decisions.items():
        bound = bounds[key]
        limit = decision["governing_value"]
        try:
            state, actual, reason, evidence = _measure(params, bound, limit, decisions, registry, env)
        except (TypeError, ValueError, OverflowError) as error:
            state, actual, reason, evidence = "FAIL", params.get(bound.field), str(error), {}
        citation = bound.trace(evidence["effective_limit"]) if "effective_limit" in evidence else trace[key]
        checks.append({
            **citation, "key": key, "field": bound.field, "actual": actual,
            "governing_value": evidence.get("effective_limit", limit),
            "governing_source_id": decision["governing_source_id"],
            "unit": bound.unit, "direction": bound.direction, "status": state,
            "passed": state == "PASS", "reason": reason, "evidence": evidence,
        })

    # Site-specific wind is a strict independent check. A project baseline of 30 m/s
    # cannot be substituted for evidence of the bridge's actual design reference wind.
    wind = bounds["work_wind_m_s"]
    site = replace(wind, key="park_above_site_m_s", field="park_wind_m_s", direction="gt")
    actual = params.get("park_wind_m_s")
    reference = None
    try:
        reference = _read(params, "site_reference_wind_m_s")
        if reference is None or actual is None:
            state, reason = "UNVERIFIED", "须提供桥址设计基准风速及驻车抗风能力。"
        else:
            ok = _positive(actual, site.field) > _positive(reference, "site_reference_wind_m_s")
            state, reason = ("PASS" if ok else "FAIL"), "驻车抗风能力须严格大于桥址设计基准风速。"
    except (TypeError, ValueError, OverflowError) as error:
        state, reason = "FAIL", str(error)
    checks.append({
        **site.trace(site.baseline), "key": site.key, "field": site.field,
        "limit_text": "驻车抗风能力 > 桥址设计基准风速", "governing_value": reference,
        "governing_source_id": site.rule_id, "unit": site.unit, "direction": "gt",
        "status": state, "actual": actual, "passed": state == "PASS", "reason": reason, "evidence": {},
    })

    checks.extend(_selected_checks(params, registry))
    known = {
        *bounds, *(b.field for b in bounds.values()), *_SELECTIONS, *BOLT_DISTANCES.values(),
        *(name for aliases in _ALIASES.values() for name in aliases),
        "engineering_release", "span_m", "rail_count", "corrosion_env", "site_reference_wind_m_s",
        "ladder_present", "cage_present", "transport_segments", "bolt_nominal_diameter_mm",
        "weld_thickness_mm", "weld_dynamic", "safety_modules", "safety_modules_summary",
    }
    # Input identity is a contract condition. Do not attach a fictitious standard clause.
    mismatches = [
        {"key": key, "requested": verified.request[key], "actual": params[key]}
        for key in ("span_m", "rail_count") if key in params
        and (type(params[key]) not in (int, float) or params[key] != verified.request[key])
    ]
    coverage = _coverage(checks)
    coverage["by_provenance_tier"] = {
        tier: _coverage([c for c in checks if c["provenance_tier"] == tier])
        for tier in verified.provenance_tiers
    }
    status = verified.status
    if status == "PASS":
        if coverage["failed"]:
            status = "FAIL"
        elif mismatches or coverage["unverified"] or not coverage["checked"]:
            status = "UNVERIFIED"
    return {
        "schema": "V4-NORM-AUDIT-1", "engineering_release": False, "status": status,
        "contract_sha256": verified.contract_sha256, "contract_status": verified.status,
        "overall_pass": status == "PASS", "checks": checks,
        "request_mismatches": mismatches, "unassessed_fields": sorted(set(params) - known),
        "violations": [c for c in checks if c["status"] == "FAIL"],
        "unverified": [c for c in checks if c["status"] == "UNVERIFIED"],
        "coverage": coverage, "clause_coverage": coverage["clause_coverage_ratio"],
        "conflicts": to_plain(verified.conflicts), "waivers": to_plain(verified.waivers),
    }
