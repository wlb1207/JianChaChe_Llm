"""Deterministic Chinese + English mid-iteration engineering steering compiler.

Compiles natural-language mid-iteration engineering change orders into sealed
``SteeringDeltaContract`` objects, runs pre-solver safety/lock contradiction
detection (``detect_steering_conflicts``), and evaluates/ranks candidate pools
into structured ``SteeringDiffCard`` artifacts (``apply_steering_to_candidates``).

Pure Python standard library only: zero solver/CAD/network/LLM side effects,
strictly vendor-neutral, and permanently ``engineering_release=False``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
import math
import re
from typing import Any

from .schema import (
    AUTHORITY_ROLE_ENGINEER,
    AUTHORITY_ROLE_INTERFACE,
    AUTHORITY_ROLE_SAFETY,
    BROADBAND_ACCELERANCE_UNIT,
    DEFAULT_OBJECTIVE_WEIGHTS,
    M1_CANONICAL_ZONES,
    NON_NEGOTIABLE_FLOORS,
    OBJECTIVE_AXES,
    STATUS_NEEDS_USER_DECISION,
    STATUS_PENDING_AUTH,
    STATUS_READY,
    STATUS_UNRECOGNIZED_CLAUSES,
    WEB_TOPOLOGY_ZONES,
    CatalogBlacklistEntry,
    DynamicConstraintOverride,
    SteeringConflict,
    SteeringDeltaContract,
    SteeringDiffCard,
    SteeringSessionReceipt,
    TemporaryObstacleSpec,
    ZoneLockMask,
    _OVERRIDE_METRIC_ALIASES,
    map_steering_zones_to_m1_zones,
    normalize_material_grade,
    normalize_objective_weights,
    normalize_web_topology,
    normalize_web_topology_token,
    seal_steering_contract,
    seal_steering_diff_card,
    seal_steering_session_receipt,
)


# ---------------------------------------------------------------------------
# Clause splitting & canonical vocabularies
# ---------------------------------------------------------------------------

_CLAUSE_SPLIT_RE = re.compile(
    r"(?:[。；;，\n]|,(?!\d)|\.(?=\s+[A-Za-z])|(?:并且|同时|而且|且|还需|另外要求)|"
    r"(?:以及|并(?!联|排|列)|和|、|\band\b)\s*(?=(?:须|需|要|应当|应按|遵循|执行|满足|保证|"
    r"采用|改用|换用|验证|校核|符合|适当|提高|降低|防腐|噪声|耐久|抗震|焊接|ensure\b|comply\b|verify\b))|"
    # An additional measured requirement may have no entry in our vocabulary.
    # Keep lists of locked zones and coordinated nouns in their original clause.
    r"(?<!左端塔)(?<!右端塔)(?:以及|并(?!联|排|列)|和|、|\band\b)\s*(?=[^，,；;。\n\d]{1,32}"
    r"(?:不超过|不低于|不少于|至少|限值|上限|下限|[<>≤≥]|\d+(?:\.\d+)?\s*(?:[a-z%°μ]|毫米|厘米|米|吨|分贝)))|"
    r"(?:且|并|以及|和|、|\band\b)\s*(?=(?:要求|保证|控制|最低|最高|最大|最小|限制)*"
    r"(?:疲劳|寿命|挠度|固有|自振|一阶|频率|材料|牌号|轮压|减重|轻量化|安全优先|"
    r"fatigue|deflection|(?:first\s+)?natural frequency|minimum|maximum|grade|"
    r"(?:采用|换用|改用)?\s*(?:Q|SUS|AL)\d{3,4})))+", re.I
)

_LOCK_VERBS_RE = re.compile(
    r"(?:锁死|锁定|保持|保留|冻结|固定|不要动|不得修改|维持当前|维持|"
    r"\block\b|\bfreeze\b|\bkeep\b|\bpreserve\b|\bfix\b|\bpin\b)",
    re.IGNORECASE,
)

_UNLOCK_VERBS_RE = re.compile(
    r"(?:解锁|放开|取消锁定|取消锁|允许修改|解除锁定|解除|"
    r"\bunlock\b|\bunfreeze\b|\brelease\b|\bdisable\b)",
    re.IGNORECASE,
)

_OBSTACLE_OVERRIDE_REASON_RE = re.compile(
    r"(?:因.*?(?:障碍|电缆槽|声屏障|管廊|护栏|现场避让|干涉)|"
    r"障碍物避让|避让原因|obstacle\s*override|due\s+to\s+(?:site\s+)?obstacle|"
    r"interface\s+override\s+reason|clash\s+avoidance\s+override)",
    re.IGNORECASE,
)

_SAFETY_BYPASS_RE = re.compile(
    r"(?:忽略宽频|取消宽频|跳过宽频|忽略屈曲|关闭屈曲|取消强度校核|忽略碰撞|允许碰撞|"
    r"\bbypass\s+(?:broadband|strength|buckling|clash|safety)\b|"
    r"\bignore\s+(?:broadband|zero[_\s]?clash|buckling|strength)\b|"
    r"\bdisable\s+(?:safety|broadband|buckling)\b)",
    re.IGNORECASE,
)

_ZONE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("framing_mode", ("主桁鱼腹外形", "鱼腹外形", "鱼腹主桁", "等高主桁", "主桁外形", "变截面外形", "framing_mode", "framing mode", "fish_belly", "fish-belly")),
    ("portal_stays", ("门架斜撑", "空间斜撑", "端门斜撑", "门架撑杆", "portal_stays", "portal stays", "portal_stay")),
    ("web_topology", ("三区腹杆", "分区腹杆", "腹杆三区", "web_topology", "web topology")),
    ("brace_topology", ("腹杆拓扑", "斜腹杆拓扑", "华伦腹杆", "普拉特腹杆", "brace_topology", "brace topology")),
    ("outer_chord", ("外弦杆", "上下外弦杆", "外侧弦杆", "outer_chord", "outer chord")),
    ("inner_chord", ("内弦杆", "内侧弦杆", "inner_chord", "inner chord")),
    ("web_bracing", ("斜腹杆", "腹杆截面", "腹杆", "web_bracing", "web bracing")),
    ("tower_column", ("端塔立柱", "门架立柱", "端塔", "tower_column", "tower column")),
    ("walkway_deck", ("走道板", "检修走道", "桥面走道", "走道面板", "walkway_deck", "walkway deck", "walkway")),
    ("cantilever_arm", ("悬臂端", "悬挑臂", "悬臂", "cantilever_arm", "cantilever")),
    ("interface_lock", ("登车接口", "轨道接口", "接口锁", "接口锁定", "interface_lock", "boarding interface", "interface lock")),
    ("bogie_wheelbase", ("行走轮距", "台车轮距", "轮距", "bogie_wheelbase", "wheelbase")),
    ("root_truss", ("root_truss",)),
    ("mid_truss", ("mid_truss",)),
    ("outer_truss", ("outer_truss",)),
    ("portal", ("portal",)),
    ("end_tower", ("end_tower",)),
    ("deck_walkway", ("deck_walkway",)),
    ("ballast_cradle", ("ballast_cradle", "压重架", "配重架")),
)

_FRAMING_MODE_VALUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fish_belly", ("鱼腹", "fish_belly", "fish-belly", "fish belly")),
    ("haunched_root", ("加腋", "变截面根部", "haunched_root", "haunched")),
    ("uniform", ("等高", "等截面", "uniform")),
)

_BRACE_TOPOLOGY_VALUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("warren", ("华伦", "warren")),
    ("pratt", ("普拉特", "pratt")),
    ("x_brace", ("x撑", "x型撑", "x_brace", "x-brace")),
    ("k_brace", ("k撑", "k型撑", "k_brace", "k-brace")),
    ("standard", ("标准腹杆", "standard")),
)

_PORTAL_STAYS_VALUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("spatial_xz", ("空间斜撑", "spatial_xz", "spatial")),
    ("transverse_x", ("横向斜撑", "transverse_x")),
    ("longitudinal_z", ("纵向斜撑", "longitudinal_z")),
    ("none", ("无斜撑",)),
)

_MATERIAL_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("6082-T6", ("6082-t6", "6082_t6", "6082t6", "al6082_t6", "al6082-t6", "al6082t6", "al6082", "6082 铝", "6082铝", "6082铝合金", "6082 aluminum", "6082 aluminium")),
    ("6061-T6", ("6061-t6", "6061_t6", "6061t6", "al6061_t6", "al6061-t6", "al6061t6", "al6061", "6061 铝", "6061铝", "6061铝合金", "6061 aluminum", "6061 aluminium")),
    ("5052-H32", ("5052-h32", "5052_h32", "5052h32", "al5052_h32", "al5052-h32", "al5052h32", "al5052", "5052 铝", "5052铝", "5052铝合金", "5052 aluminum", "5052 aluminium")),
    ("304_SS", ("304_ss", "304-ss", "304ss", "ss304", "ss_304", "ss-304", "sus304", "sus_304", "sus-304", "304不锈钢", "304 不锈钢", "stainless 304", "304 stainless", "aisi304", "aisi 304")),
    ("Q690D", ("q690d", "q690")),
    ("Q460C", ("q460c", "q460")),
    ("Q420B", ("q420b", "q420")),
    ("Q355B", ("q355b", "q355d", "q355nh", "q355", "耐候钢")),
    ("Q235B", ("q235b", "q235")),
)

_SECTION_CODE_RE = re.compile(
    r"\b((?:RHS|SHS|BOX|CHS|I|H)[_-]?\d+(?:[xX×]\d+)*(?:[xX×]\d+(?:\.\d+)?)?)\b",
    re.IGNORECASE,
)

_STOCKOUT_TUBE_RE = re.compile(
    r"(?:仓库|库存|现货|型钢库)?\s*(\d{2,3})\s*(?:mm)?\s*(?:方管|矩形管|方通|矩管)",
    re.IGNORECASE,
)

_STOCKOUT_CUE_RE = re.compile(
    r"(?:断货|缺货|无货|停产|买不到|禁购|禁用|禁止使用|替代型材|换替代|"
    r"\bban\b|\bblacklist\b|\bout\s+of\s+stock\b|\bstockout\b|\bforbid\b|\bprohibit\b)",
    re.IGNORECASE,
)

_SUBSTITUTION_CUE_RE = re.compile(
    r"(?:改用|换用|换成|替换为|采用|改为|\bswitch\s+to\b|\breplace\b.*?\bwith\b|\buse\b.*?\bfor\b)",
    re.IGNORECASE,
)

_OBSTACLE_TYPES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("cable_trough", ("电缆槽", "电缆沟", "线槽", "cable trough", "cable tray", "cable duct"), "vertical"),
    ("noise_barrier", ("声屏障", "隔音屏", "隔声屏", "noise barrier", "sound barrier"), "vertical"),
    ("pipe_rack", ("管廊", "管道", "消防管", "给水管", "pipe rack", "pipeline"), "vertical"),
    ("guardrail", ("防撞护栏", "防撞墙", "护栏", "guardrail", "parapet"), "vertical"),
    ("lighting_pole", ("灯杆", "照明杆", "路灯杆", "lighting pole", "lamp post"), "lateral"),
    ("generic_obstacle", ("障碍物", "既有构件", "临时障碍", "obstacle", "obstruction"), "vertical"),
)

_OBSTACLE_LOCATIONS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("both_towers_under", "both", ("两端塔下", "左右端塔下", "左端塔与右端塔下", "左端塔和右端塔下",
                                   "左端塔、右端塔下", "右端塔与左端塔下", "右端塔和左端塔下", "右端塔、左端塔下",
                                   "under both towers", "both_towers_under")),
    ("right_tower_under", "right", ("右端塔下", "右塔下", "右侧端塔下", "under right tower", "under the right tower", "right_tower_under")),
    ("left_tower_under", "left", ("左端塔下", "左塔下", "左侧端塔下", "under left tower", "under the left tower", "left_tower_under")),
    ("midspan_under", "under", ("跨中下", "主跨下", "主桁下", "梁底下", "under midspan", "under the main span", "midspan_under")),
    ("right_ramp", "right", ("右斜坡", "右侧斜坡", "右坡道", "right ramp", "right_ramp")),
    ("left_ramp", "left", ("左斜坡", "左侧斜坡", "左坡道", "left ramp", "left_ramp")),
    ("left_side", "left", ("左侧", "左边", "左幅", "left side", "left_side", "on left")),
    ("right_side", "right", ("右侧", "右边", "右幅", "right side", "right_side", "on right")),
    ("both_sides", "both", ("两侧", "两边", "both sides", "both_sides")),
)

_DIM_RE = re.compile(r"(?<![-\d.])(\d+(?:\.\d+)?)\s*(mm|毫米|m|米)(?![a-z/])", re.IGNORECASE)
_MARGIN_RE = re.compile(r"(?:(?:预留|另留|保留|留出|留足)?(?:安全)?(?:余量|留空|margin)|"
                        r"(?:预留|留出|留足)(?:安全)?(?:净空|净距))\s*(?:至少|不小于|为|≥|>=|[:=])?"
                        r"\s*(\d+(?:\.\d+)?)\s*(mm|毫米|米|m)(?![a-z/])", re.I)
_MARGIN_AFTER_RE = re.compile(r"(?:预留|留出|另留|保留|留足|allow)\s*(\d+(?:\.\d+)?)\s*(mm|毫米|米|m)"
                              r"\s*(?:安全)?(?:余量|净距|净空|margin)", re.I)


def _normalize_section_code(raw: str) -> str:
    code = raw.strip().upper().replace("×", "X").replace("-", "_")
    # Ensure canonical family_dim format e.g. RHS_160x80x10
    m = re.match(r"^(RHS|SHS|BOX|CHS|I|H)_?(\d.*)$", code)
    if m:
        fam, rest = m.group(1), m.group(2).lower()
        return f"{fam}_{rest}"
    return code


def _suggest_section_substitutes(code: str) -> tuple[str, ...]:
    norm = _normalize_section_code(code)
    m = re.match(r"^(RHS|SHS|BOX|CHS)_(\d+)(?:x(\d+))?(?:x(\d+(?:\.\d+)?))?$", norm)
    if not m:
        return ("RHS_180x100x8", "BOX_160x100x8")
    fam = m.group(1)
    dim1 = int(m.group(2))
    dim2 = int(m.group(3)) if m.group(3) else max(80, dim1 // 2)
    thick = m.group(4) or "8"
    if fam in ("RHS", "SHS"):
        return (
            f"RHS_{dim1 + 20}x{dim2}x{thick}",
            f"RHS_{max(80, dim1 - 10)}x{dim2 + 20}x{thick}",
            f"BOX_{dim1}x{dim2 + 20}x{thick}",
        )
    if fam == "BOX":
        return (
            f"BOX_{dim1 + 20}x{dim2}x{thick}",
            f"RHS_{dim1 + 20}x{dim2}x{thick}",
        )
    return (f"{fam}_{dim1 + 20}x{thick}", f"{fam}_{dim1 + 30}x{thick}")


_NON_METRIC_TOP_KEYS: frozenset[str] = frozenset({
    "metrics",
    "zones",
    "topology_tags",
    "spec",
    "materials",
    "material_zones",
    "obstacle_clearances_mm",
    "hard_gates",
    "axis_scores",
    "cap_violations",
    "rank",
    "weighted_score",
    "turn_index",
})


def _extract_design_id(design: Mapping[str, Any] | None, fallback: str) -> str:
    """Resolve candidate/baseline identifier supporting both ``design_id`` and ``m4_facade``/``t1_alignment`` ``vehicle``."""
    if isinstance(design, Mapping):
        for key in ("design_id", "vehicle", "candidate"):
            val = design.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
    return fallback


def _extract_design_zones(design: Mapping[str, Any] | None) -> dict[str, Any]:
    if not design:
        return {}
    out: dict[str, Any] = {}
    nested_zones = design.get("zones")
    if isinstance(nested_zones, Mapping):
        for k, v in nested_zones.items():
            key = str(k)
            out[key] = normalize_web_topology(v) if key == "web_topology" else v

    known_zones = {z for z, _ in _ZONE_KEYWORDS} | {"web_topology", "brace_topology"}
    # Also accept top-level zone keys and Wave-2 m4_facade topology_tags / spec containers
    containers: list[Mapping[str, Any]] = [design]
    for container_key in ("topology_tags", "spec"):
        nested = design.get(container_key)
        if isinstance(nested, Mapping):
            containers.append(nested)

    for container in containers:
        for k in known_zones:
            if k in container and k not in out and container[k] is not None:
                val = container[k]
                if k == "web_topology":
                    out[k] = normalize_web_topology(val)
                else:
                    out[k] = val

    # t1_alignment stores interface_lock inside metrics and hard_gates
    if "interface_lock" not in out:
        for container_key in ("metrics", "hard_gates"):
            nested = design.get(container_key)
            if isinstance(nested, Mapping) and "interface_lock" in nested and nested["interface_lock"] is not None:
                out["interface_lock"] = nested["interface_lock"]
                break

    return out


def _extract_design_materials(design: Mapping[str, Any] | None) -> dict[str, str]:
    if not design:
        return {}
    out: dict[str, str] = {}
    containers: list[Any] = [
        design.get("materials"),
        design.get("material_zones"),
    ]
    for parent_key in ("topology_tags", "spec"):
        parent = design.get(parent_key)
        if isinstance(parent, Mapping):
            containers.append(parent.get("material_zones"))
            if parent_key == "spec" and parent.get("zones") is not None:
                containers.append(parent.get("zones"))

    for container in containers:
        if isinstance(container, Mapping):
            for k, v in container.items():
                if v is not None and str(v).strip():
                    out.setdefault(str(k), str(v))
        elif isinstance(container, (list, tuple)):
            for item in container:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    k, v = item
                    if v is not None and str(v).strip():
                        out.setdefault(str(k), str(v))
    return out


def _extract_design_metrics(design: Mapping[str, Any] | None) -> dict[str, float]:
    """Extract numeric metrics supporting BOTH ``l4_steering`` and ``m4_facade``/``t1_alignment`` schemas."""
    if not design:
        return {}
    out: dict[str, float] = {}
    nested = design.get("metrics")
    if isinstance(nested, Mapping):
        for k, v in nested.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                out[str(k)] = float(v)
    for k, v in design.items():
        if k in _NON_METRIC_TOP_KEYS:
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
            out.setdefault(str(k), float(v))

    # Synthesize canonical metric aliases from m4_facade / t1_alignment keys while preserving originals
    if "broadband_acc_2pct" not in out and "broadband_peak_2pct" in out:
        out["broadband_acc_2pct"] = out["broadband_peak_2pct"]
    if "broadband_acc_1pct" not in out:
        if "broadband_peak_1pct" in out:
            out["broadband_acc_1pct"] = out["broadband_peak_1pct"]
        elif "broadband_all_damping_peak" in out:
            out["broadband_acc_1pct"] = out["broadband_all_damping_peak"]
    if "strength_util" not in out and "peak_util" in out:
        out["strength_util"] = out["peak_util"]
    if "max_stress_mpa" not in out and "stress_mpa" in out:
        out["max_stress_mpa"] = out["stress_mpa"]
    if "buckling_lambda" not in out and "lambda_cr" in out:
        out["buckling_lambda"] = out["lambda_cr"]
    if "deflection_ratio" not in out:
        defl_vals = [out[k] for k in ("live_ratio", "total_ratio") if k in out]
        if defl_vals:
            out["deflection_ratio"] = max(defl_vals)
    if "min_clearance_mm" not in out:
        clr_vals = [out[k] for k in ("sweep_margin_mm", "deformed_clearance_mm") if k in out]
        if clr_vals:
            out["min_clearance_mm"] = min(clr_vals)
    if "mass_kg" not in out and "mass_t" in out:
        out["mass_kg"] = round(out["mass_t"] * 1000.0, 4)

    return out


def _expand_topology_to_3zone_map(val: Any) -> dict[str, str] | None:
    """Convert scalar ``brace_topology`` or 3-zone ``web_topology`` to a normalized zone dict."""
    norm = normalize_web_topology(val)
    if norm is None:
        return None
    if isinstance(norm, dict):
        return norm
    return {z: str(norm) for z in WEB_TOPOLOGY_ZONES}


def _topology_lock_matches(expected: Any, actual: Any) -> bool:
    """Check topology equality seamlessly across scalar ``brace_topology`` and 3-zone ``web_topology`` dicts."""
    exp_map = _expand_topology_to_3zone_map(expected)
    act_map = _expand_topology_to_3zone_map(actual)
    if exp_map is None or act_map is None:
        return expected == actual
    return all(act_map.get(zk) == zv for zk, zv in exp_map.items())


def _resolve_topology_zone_value(zones: Mapping[str, Any], zone: str) -> Any:
    if zone in zones:
        return zones[zone]
    if zone == "brace_topology":
        return zones.get("web_topology")
    if zone == "web_topology":
        return zones.get("brace_topology")
    return None


def _lookup_zone_materials(mats: Mapping[str, str], zone: str) -> list[tuple[str, str]]:
    """Find material grade(s) for a UI/steering zone or canonical M1 zone."""
    if not mats:
        return []
    if zone in mats:
        return [(zone, mats[zone])]
    m1_targets = map_steering_zones_to_m1_zones(zone)
    found: list[tuple[str, str]] = []
    if isinstance(m1_targets, tuple) and m1_targets:
        for mz in m1_targets:
            if mz in mats:
                found.append((mz, mats[mz]))
        if found:
            return found
        target_set = set(m1_targets)
        for mk, mv in mats.items():
            mk_targets = map_steering_zones_to_m1_zones(mk)
            if isinstance(mk_targets, tuple) and (set(mk_targets) & target_set):
                found.append((mk, mv))
    return found


_GEOMETRY_ONLY_ZONES: frozenset[str] = frozenset({
    "framing_mode",
    "brace_topology",
    "web_topology",
    "portal_stays",
    "interface_lock",
    "bogie_wheelbase",
})


def _zones_overlap_m1(zone_a: str, zone_b: str) -> bool:
    if zone_a == zone_b:
        return True
    if {zone_a, zone_b} <= {"brace_topology", "web_topology"}:
        return True
    m1_a = map_steering_zones_to_m1_zones(zone_a)
    m1_b = map_steering_zones_to_m1_zones(zone_b)
    if isinstance(m1_a, tuple) and isinstance(m1_b, tuple) and m1_a and m1_b:
        return bool(set(m1_a) & set(m1_b))
    return False


def _extract_obstacle_clearances(design: Mapping[str, Any] | None) -> dict[str, float]:
    if not design:
        return {}
    out: dict[str, float] = {}
    nested = design.get("obstacle_clearances_mm")
    if isinstance(nested, Mapping):
        for k, v in nested.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                out[str(k)] = float(v)
    # Optional barrier shorthand
    barriers = design.get("barriers_clearance_mm")
    if isinstance(barriers, (list, tuple)) and len(barriers) == 2:
        barriers = dict(zip(("left", "right"), barriers))
    if isinstance(barriers, Mapping):
        for side in ("left", "right"):
            gap = barriers.get(side)
            if type(gap) in (int, float) and math.isfinite(gap):
                out.setdefault(side + "_side", float(gap))
    return out


def _matches_zone_keywords(clause_lower: str) -> list[str]:
    matched: list[str] = []
    for zone, keywords in _ZONE_KEYWORDS:
        for kw in keywords:
            if kw.isascii():
                if re.search(rf"(?<![a-z0-9_]){re.escape(kw)}(?![a-z0-9_])", clause_lower):
                    matched.append(zone)
                    break
            elif kw in clause_lower:
                matched.append(zone)
                break
    return matched


def _detect_pinned_value(zone: str, clause_lower: str) -> Any:
    if zone == "framing_mode":
        for val, kws in _FRAMING_MODE_VALUES:
            if any(kw in clause_lower for kw in kws):
                return val
    elif zone in ("brace_topology", "web_topology"):
        # Check explicit 3-zone sub-pattern (e.g. "根部X撑，中部华伦，外端普拉特" or "root=x_brace")
        subzone_cues: tuple[tuple[str, tuple[str, ...]], ...] = (
            ("root", ("root", "根部", "根区")),
            ("mid", ("mid", "中部", "中区")),
            ("outer", ("outer", "外端", "外区")),
        )
        zone_map: dict[str, str] = {}
        for sub_name, sub_kws in subzone_cues:
            for skw in sub_kws:
                idx = clause_lower.find(skw)
                if idx != -1:
                    window = clause_lower[idx : idx + 24]
                    for val, kws in _BRACE_TOPOLOGY_VALUES:
                        if any(kw in window for kw in kws):
                            zone_map[sub_name] = normalize_web_topology_token(val)
                            break
                    if sub_name in zone_map:
                        break
        if zone_map:
            return zone_map
        for val, kws in _BRACE_TOPOLOGY_VALUES:
            if any(kw in clause_lower for kw in kws):
                return val
    elif zone == "portal_stays":
        for val, kws in _PORTAL_STAYS_VALUES:
            if any(kw in clause_lower for kw in kws):
                return val
    return None


def _detect_material_in_clause(clause_lower: str) -> str | None:
    for canonical, aliases in _MATERIAL_ALIASES:
        if any(re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", clause_lower)
               for alias in aliases):
            return canonical
    return None


def _unknown_grade(clause):
    tokens = re.findall(r"(?<![a-z0-9])(?:(?:(?:Q|SUS|S|AL|AISI|SS|ZGMn|ZG)\d{3,4}|TC\d{1,3})[a-z0-9_-]*|"
                        r"\d{4}[-_](?:T|H)\d{1,3})(?![a-z0-9])", clause, re.I)
    if re.search(r"材料|钢材|材质|牌号|改用|换用|采用|\b(?:grade|steel|material)\b", clause, re.I):
        tokens.extend(re.findall(r"(?<![a-z0-9])(?:[a-z]{1,8}[-_]?\d{2,5}[a-z0-9_-]*|"
                                 r"\d{1,3}(?:Cr|Mn|Ni|Mo|Si)[a-z0-9]*|\d{2,3}号钢)(?![a-z0-9])",
                                 _SECTION_CODE_RE.sub("", clause), re.I))
    return any(not _detect_material_in_clause(token.lower()) for token in tokens)


def _compare(actual: float, operator: str, threshold: float, tol: float = 1e-9) -> bool:
    if operator == "<=":
        return actual <= threshold + tol
    if operator == "<":
        return actual < threshold - tol
    if operator == ">=":
        return actual >= threshold - tol
    if operator == ">":
        return actual > threshold + tol
    if operator == "==":
        return abs(actual - threshold) <= max(tol, 1e-6 * max(1.0, abs(threshold)))
    raise ValueError(f"Unsupported operator: {operator}")


def _compute_margin(actual: float, operator: str, threshold: float) -> float:
    """Positive margin means comfortably compliant; negative means violated."""
    if operator in ("<=", "<"):
        return round(threshold - actual, 6)
    if operator in (">=", ">"):
        return round(actual - threshold, 6)
    return round(-abs(actual - threshold), 6)


# ---------------------------------------------------------------------------
# Parser helpers
# ---------------------------------------------------------------------------

def _parse_locks_from_clause(
    clause: str,
    baseline_zones: Mapping[str, Any],
    locked_zones: list[str],
    locked_values: dict[str, Any],
    lock_value_conflicts: list[tuple[str, str, str]],
    unlocked_zones: list[str],
    unlock_reasons: dict[str, str],
    lock_quotes: list[str],
    parsed_directives: list[str],
    full_instruction: str,
) -> None:
    cl = clause.lower()
    is_unlock = bool(_UNLOCK_VERBS_RE.search(clause))
    is_lock = bool(_LOCK_VERBS_RE.search(clause)) and not is_unlock

    if not is_lock and not is_unlock:
        return

    zones = _matches_zone_keywords(cl)
    if not zones:
        return

    if is_unlock:
        has_override_reason = bool(
            _OBSTACLE_OVERRIDE_REASON_RE.search(clause)
            or _OBSTACLE_OVERRIDE_REASON_RE.search(full_instruction)
        )
        for z in zones:
            if z not in unlocked_zones:
                unlocked_zones.append(z)
            if has_override_reason:
                unlock_reasons[z] = clause.strip()
            lock_quotes.append(clause.strip())
            parsed_directives.append(f"UNLOCK:{z}")
        return

    for z in zones:
        if z not in locked_zones:
            locked_zones.append(z)
        pinned = _detect_pinned_value(z, cl)
        if pinned is not None:
            if z in locked_values and locked_values[z] != pinned:
                if isinstance(locked_values[z], Mapping) and isinstance(pinned, Mapping):
                    merged = dict(locked_values[z])
                    conflict_found = False
                    for sk, sv in pinned.items():
                        if sk in merged and merged[sk] != sv:
                            lock_value_conflicts.append((f"{z}.{sk}", str(merged[sk]), str(sv)))
                            conflict_found = True
                        else:
                            merged[sk] = sv
                    if not conflict_found:
                        locked_values[z] = merged
                else:
                    lock_value_conflicts.append((z, str(locked_values[z]), str(pinned)))
            else:
                locked_values[z] = pinned
        elif z not in locked_values:
            base_val = (
                _resolve_topology_zone_value(baseline_zones, z)
                if z in ("brace_topology", "web_topology")
                else baseline_zones.get(z)
            )
            if base_val is not None:
                locked_values[z] = base_val
        lock_quotes.append(clause.strip())
        val_suffix = f"={locked_values[z]}" if z in locked_values else ""
        parsed_directives.append(f"LOCK:{z}{val_suffix}")


_COMPARATORS = (
    (">=", r">=|≥|大于等于|不(?:得|能|应|可|允许)?(?:小于|低于|少于)|至少|下限(?:为)?|"
           r"at\s+least|(?:no|not)\s+(?:lower|less)\s+than"),
    ("<=", r"<=|≤|小于等于|不(?:得|能|应|可|允许)?(?:超过|大于|高于|多于)|至多|上限(?:为)?|"
           r"at\s+most|(?:no|not)\s+(?:more|greater|higher)\s+than"),
    (">", r">|大于|高于|greater\s+than|more\s+than"),
    ("<", r"<|小于|低于|less\s+than"),
    ("==", r"==|等于"),
)


def _bound(match, number, default):
    """Read the comparator right before this number without altering its source quote."""
    prefix = match.string[match.start():match.start(number)].rstrip()
    for operator, pattern in _COMPARATORS:
        if re.search(r"(?:" + pattern + r")$", prefix, re.I):
            return operator
    return default


def _supported_value(match, number):
    """Reject signs, ranges, fractions and foreign units left by optional-unit regexes."""
    if not match or re.search(r"[-−－/]\s*$", match.string[:match.start(number)]):
        return False
    tail = match.string[match.end():].lstrip()
    return not re.match(r"(?:[.,]\d|[\d/%°~～–—-]|(?:mm|cm|m|n|kg|g|kn|kpa|mpa|gpa|pa|hz|t|lb|kip|psi)(?![a-z])|"
                        r"毫米|厘米|米|吨|千克|公斤|牛顿|千牛|兆帕|帕斯卡|赫兹)", tail, re.I)


def _parse_constraints_from_clause(
    clause: str,
    overrides: list[DynamicConstraintOverride],
    parsed_directives: list[str],
) -> None:
    cl = clause.lower()

    # 1. Wheel load (kN)
    m_wheel = re.search(
        r"(?:轮压|车轮荷载|wheel[\s_]*load(?:_kn)?)[^\d<>]{0,14}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)\s*(kn|千牛|t|吨)?",
        clause,
        re.IGNORECASE,
    )
    if _supported_value(m_wheel, 2):
        num_s, unit_raw = m_wheel.group(2), (m_wheel.group(3) or "kN")
        val = float(num_s)
        if unit_raw.lower() in ("t", "吨"):
            val = round(val * 9.80665, 3)
        op = _bound(m_wheel, 2, "<=")
        overrides.append(
            DynamicConstraintOverride(
                metric="wheel_load_kn",
                operator=op,
                threshold=val,
                unit="kN",
                is_hard=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:wheel_load_kn {op} {val} kN")

    # 2. Low-damping 1% broadband accelerance check (strictly mm/s^2/N per T1-R2)
    has_1pct_damping = bool(
        re.search(r"1\s*%\s*(?:低阻尼|阻尼|low[\s_-]*damping|damping)", cl)
        or "低阻尼" in cl
        or re.search(r"\bbroadband(?:[\s_]*(?:acc(?:eleration|elerance)?|peak))?_1pct\b", cl)
    )
    if has_1pct_damping:
        m_acc1 = re.search(
            r"(?:<=|<|不超过|不能超过|控制在|压到|limit\s+to|below|under)\s*(\d+(?:\.\d+)?)",
            clause,
            re.IGNORECASE,
        )
        if m_acc1:
            thresh_1pct = float(m_acc1.group(1))
        else:
            m_acc1_alt = re.search(
                r"(\d+(?:\.\d+)?)\s*(?:mm/s(?:\^2|2|²)/n|以下|以内)",
                clause,
                re.IGNORECASE,
            )
            thresh_1pct = float(m_acc1_alt.group(1)) if m_acc1_alt else NON_NEGOTIABLE_FLOORS["broadband_acc_1pct_max"]
        overrides.append(
            DynamicConstraintOverride(
                metric="broadband_acc_1pct",
                operator="<=",
                threshold=thresh_1pct,
                unit=BROADBAND_ACCELERANCE_UNIT,
                is_hard=True,
                damping_pct=1.0,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(
            f"CONSTRAINT:broadband_acc_1pct <= {thresh_1pct} {BROADBAND_ACCELERANCE_UNIT} (1% damping)"
        )

    # 3. Primary 2% damping broadband accelerance (skip if clause was strictly 1% damping)
    if not has_1pct_damping:
        m_bb = re.search(
            r"(?:宽频加速度导纳|宽频加速度|宽频导纳|宽频峰值|宽频振动|宽频|"
            r"broadband(?:[\s_]*(?:acc(?:eleration|elerance)?|peak))?(?:_2pct)?|accelerance)"
            r"(?:\s*[\(（]?\s*2\s*%\s*(?:阻尼|damping)?\s*[\)）]?)?"
            r"[^\d<>]{0,18}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)",
            clause,
            re.IGNORECASE,
        )
        if m_bb:
            op = _bound(m_bb, 2, "<=")
            val = float(m_bb.group(2))
            overrides.append(
                DynamicConstraintOverride(
                    metric="broadband_acc_2pct",
                    operator=op,
                    threshold=val,
                    unit=BROADBAND_ACCELERANCE_UNIT,
                    is_hard=True,
                    damping_pct=2.0,
                    source_quote=clause.strip(),
                )
            )
            parsed_directives.append(
                f"CONSTRAINT:broadband_acc_2pct {op} {val} {BROADBAND_ACCELERANCE_UNIT}"
            )

    # 4. Cost reduction (%) or absolute cost ceiling (CNY)
    m_cost_pct = re.search(
        r"(?:造价|成本|预算|cost)[^\d<>]{0,10}(?:降低|下降|压降|节省|减少|削减|reduction|reduce|cut)[^\d<>]{0,8}(\d+(?:\.\d+)?)\s*%",
        clause,
        re.IGNORECASE,
    )
    if not m_cost_pct:
        m_cost_pct = re.search(
            r"(?:reduce|cut|lower)\s+(?:total\s+)?cost\s+(?:by\s+)?(\d+(?:\.\d+)?)\s*%",
            clause,
            re.IGNORECASE,
        )
    if m_cost_pct:
        pct = float(m_cost_pct.group(1))
        overrides.append(
            DynamicConstraintOverride(
                metric="cost_reduction_pct",
                operator=">=",
                threshold=pct,
                unit="%",
                is_hard=True,
                relative_to_baseline=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:cost_reduction_pct >= {pct}%")
    else:
        m_cost_abs = re.search(
            r"(?:造价|成本|预算|总价|cost|budget)[^\d<>]{0,10}(<=|<|不超过|控制在|压到|以内)?\s*(\d+(?:\.\d+)?)\s*(万元|万|元|cny|rmb)",
            clause,
            re.IGNORECASE,
        )
        if m_cost_abs:
            val = float(m_cost_abs.group(2))
            unit_raw = m_cost_abs.group(3).lower()
            if unit_raw in ("万元", "万"):
                val = round(val * 10000.0, 2)
            overrides.append(
                DynamicConstraintOverride(
                    metric="cost_cny",
                    operator="<=",
                    threshold=val,
                    unit="CNY",
                    is_hard=True,
                    source_quote=clause.strip(),
                )
            )
            parsed_directives.append(f"CONSTRAINT:cost_cny <= {val} CNY")

    # 4b. Cost fabrication index (m4_facade / t1_alignment proxy)
    m_cost_idx = re.search(
        r"cost[\s_]*fab[\s_]*index[^\d<>]{0,10}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)",
        clause,
        re.IGNORECASE,
    )
    if m_cost_idx:
        op = _bound(m_cost_idx, 2, "<=")
        val = float(m_cost_idx.group(2))
        overrides.append(
            DynamicConstraintOverride(
                metric="cost_fab_index",
                operator=op,
                threshold=val,
                unit="index",
                is_hard=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:cost_fab_index {op} {val}")

    # 5. Stress (MPa)
    m_stress = re.search(
        r"(?:最大应力|许用应力|应力|max[\s_]*stress(?:_mpa)?|stress(?:_mpa)?)(?!利用率|\s+util)"
        r"[^\d<>]{0,14}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)\s*(mpa|兆帕)?",
        clause,
        re.IGNORECASE,
    )
    if _supported_value(m_stress, 2) and not re.search(r"疲劳|fatigue", clause, re.I):
        op = _bound(m_stress, 2, "<=")
        val = float(m_stress.group(2))
        overrides.append(
            DynamicConstraintOverride(
                metric="max_stress_mpa",
                operator=op,
                threshold=val,
                unit="MPa",
                is_hard=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:max_stress_mpa {op} {val} MPa")

    # 6. Strength utilization
    m_util = re.search(
        r"(?:强度利用率|应力利用率|strength[\s_]*util(?:ization)?|peak[\s_]*util|utilization)[^\d<>]{0,12}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)",
        clause,
        re.IGNORECASE,
    )
    if m_util:
        op = _bound(m_util, 2, "<=")
        val = float(m_util.group(2))
        if val > 1.5 and "%" in clause:
            val = round(val / 100.0, 4)
        overrides.append(
            DynamicConstraintOverride(
                metric="strength_util",
                operator=op,
                threshold=val,
                unit="ratio",
                is_hard=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:strength_util {op} {val}")

    # 7. Buckling factor
    m_buck = re.search(
        r"(?:屈曲稳定系数|屈曲系数|屈曲安全系数|buckling(?:[\s_]*lambda)?|lambda[\s_]*cr)[^\d<>]{0,12}(>=|>|<=|<)?\s*(\d+(?:\.\d+)?)",
        clause,
        re.IGNORECASE,
    )
    if _supported_value(m_buck, 2):
        op = _bound(m_buck, 2, ">=")
        val = float(m_buck.group(2))
        overrides.append(
            DynamicConstraintOverride(
                metric="buckling_lambda",
                operator=op,
                threshold=val,
                unit="factor",
                is_hard=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:buckling_lambda {op} {val}")

    # 8. Deflection ratio
    m_defl = re.search(
        r"(?:挠度比|刚度挠度比|deflection[\s_]*ratio|live[\s_]*ratio|total[\s_]*ratio)[^\d<>]{0,12}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)",
        clause,
        re.IGNORECASE,
    )
    if _supported_value(m_defl, 2):
        op = _bound(m_defl, 2, "<=")
        val = float(m_defl.group(2))
        overrides.append(
            DynamicConstraintOverride(
                metric="deflection_ratio",
                operator=op,
                threshold=val,
                unit="ratio",
                is_hard=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:deflection_ratio {op} {val}")

    # 9. Mass limit / reduction
    m_mass_pct = re.search(
        r"(?:减重|自重降低|质量降低|mass\s+reduction|reduce\s+mass)[^\d<>]{0,8}(\d+(?:\.\d+)?)\s*%",
        clause,
        re.IGNORECASE,
    )
    if m_mass_pct:
        pct = float(m_mass_pct.group(1))
        overrides.append(
            DynamicConstraintOverride(
                metric="mass_reduction_pct",
                operator=">=",
                threshold=pct,
                unit="%",
                is_hard=True,
                relative_to_baseline=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:mass_reduction_pct >= {pct}%")
    else:
        m_mass = re.search(
            r"(?:总重|自重|整机质量|(mass_t)|(mass_kg)|mass|weight)[^\d<>]{0,12}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)\s*(kg|公斤|t|吨)?",
            clause,
            re.IGNORECASE,
        )
        if _supported_value(m_mass, 4) and (m_mass.group(1) or m_mass.group(2) or m_mass.group(5)):
            op = _bound(m_mass, 4, "<=")
            val = float(m_mass.group(4))
            unit_raw = (m_mass.group(5) or ("t" if m_mass.group(1) else "kg")).lower()
            if unit_raw in ("t", "吨"):
                val = round(val * 1000.0, 2)
            overrides.append(
                DynamicConstraintOverride(
                    metric="mass_kg",
                    operator=op,
                    threshold=val,
                    unit="kg",
                    is_hard=True,
                    source_quote=clause.strip(),
                )
            )
            parsed_directives.append(f"CONSTRAINT:mass_kg {op} {val} kg")

    # 10. Lead time (days)
    m_lead = re.search(
        r"(?:交期|交付周期|制造周期|工期|lead[\s_]*time)[^\d<>]{0,12}(<=|<|>=|>)?\s*(\d+(?:\.\d+)?)\s*(天|日|days?)",
        clause,
        re.IGNORECASE,
    )
    if m_lead:
        val = float(m_lead.group(2))
        op = _bound(m_lead, 2, "<=")
        overrides.append(
            DynamicConstraintOverride(
                metric="leadtime_days",
                operator=op,
                threshold=val,
                unit="days",
                is_hard=True,
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"CONSTRAINT:leadtime_days {op} {val} days")

    # 11. Minimum clearance (mm) — avoid firing on obstacle dimension clauses
    has_obstacle_kw = any(kw in cl for _, kws, _ in _OBSTACLE_TYPES for kw in kws)
    if not has_obstacle_kw:
        m_clr = re.search(
            r"(?:净空余量|最小净空|净空|(sweep[\s_]*margin(?:_mm)?|deformed[\s_]*clearance(?:_mm)?|min[\s_]*clearance(?:_mm)?)|clearance)"
            r"[^\d<>]{0,12}(>=|>|<=|<)?\s*(\d+(?:\.\d+)?)\s*(mm|毫米)?",
            clause,
            re.IGNORECASE,
        )
        if _supported_value(m_clr, 3) and (m_clr.group(1) or m_clr.group(4)):
            op = _bound(m_clr, 3, ">=")
            val = float(m_clr.group(3))
            overrides.append(
                DynamicConstraintOverride(
                    metric="min_clearance_mm",
                    operator=op,
                    threshold=val,
                    unit="mm",
                    is_hard=True,
                    source_quote=clause.strip(),
                )
            )
            parsed_directives.append(f"CONSTRAINT:min_clearance_mm {op} {val} mm")


def _parse_obstacles_from_clause(
    clause: str,
    obstacles: list[TemporaryObstacleSpec],
    parsed_directives: list[str],
) -> None:
    cl = clause.lower()
    obs_type: str | None = None
    default_axis = "vertical"
    for canonical_type, kws, axis in _OBSTACLE_TYPES:
        if any(kw in cl for kw in kws):
            obs_type = canonical_type
            default_axis = axis
            break
    if obs_type is None:
        return

    # A supplied but malformed margin must never fall back to the default.
    # Removing exactly one valid term also exposes double-specified margins.
    m_margin = _MARGIN_AFTER_RE.search(clause) or _MARGIN_RE.search(clause)
    body = clause if not m_margin else clause[:m_margin.start()] + " " + clause[m_margin.end():]
    dimensions = list(_DIM_RE.finditer(body))
    if (len(dimensions) != 1 or re.search(r"余量|留空|\bmargin\b|(?:预留|留出|留足)(?:安全)?(?:净空|净距)|[-−－]\s*\d", body, re.I)
            or re.search(r"\d\s*[×xX*]\s*\d", body)):
        return
    m_dim, = dimensions
    dim_val = float(m_dim.group(1))
    unit = m_dim.group(2).lower()
    if unit in ("m", "米"):
        dim_val = round(dim_val * 1000.0, 2)

    zone = "site_general"
    side = "center"
    for cand_zone, cand_side, kws in _OBSTACLE_LOCATIONS:
        if any(kw in cl for kw in kws):
            zone = cand_zone
            side = cand_side
            break

    margin_mm = 50.0
    if m_margin:
        margin_mm = float(m_margin.group(1)) * (1000 if m_margin.group(2).lower() in ("m", "米") else 1)
    if not (dim_val > 0 and math.isfinite(dim_val + margin_mm)):
        return

    occupied = {o.obstacle_id for o in obstacles}
    number = 1
    while f"OBS-{number:02d}" in occupied:
        number += 1
    obs_id = f"OBS-{number:02d}"
    spec = TemporaryObstacleSpec(
        obstacle_id=obs_id,
        zone=zone,
        side=side,
        obstacle_type=obs_type,
        dimension_mm=dim_val,
        clearance_margin_mm=margin_mm,
        axis=default_axis,
        explicit_interface_override=bool(_OBSTACLE_OVERRIDE_REASON_RE.search(clause)),
        source_quote=clause.strip(),
    )
    # Repeating an accepted order must preserve the measurement key, even
    # when other zones were added in the intervening turns.
    if not any(replace(spec, obstacle_id=o.obstacle_id) == o for o in obstacles):
        obstacles.append(spec)
    parsed_directives.append(f"OBSTACLE:{zone}:{obs_type}={dim_val:.0f}mm(+{margin_mm:.0f}mm)")


def _parse_blacklist_from_clause(
    clause: str,
    blacklist: list[CatalogBlacklistEntry],
    parsed_directives: list[str],
) -> None:
    cl = clause.lower()
    affected_zones = tuple(_matches_zone_keywords(cl))

    # 1. Explicit section code bans/stockouts (e.g. "ban RHS_160x80x10")
    section_codes = [_normalize_section_code(m.group(1)) for m in _SECTION_CODE_RE.finditer(clause)]
    if section_codes and _STOCKOUT_CUE_RE.search(clause):
        reason = "stockout" if re.search(r"断货|缺货|out\s+of\s+stock|stockout", cl) else "explicit_ban"
        for code in section_codes:
            subs = _suggest_section_substitutes(code)
            blacklist.append(
                CatalogBlacklistEntry(
                    target_kind="section",
                    banned_code=code,
                    match_prefixes=(code,),
                    affected_zones=affected_zones,
                    preferred_substitutes=subs,
                    reason=reason,
                    source_quote=clause.strip(),
                )
            )
            parsed_directives.append(f"BLACKLIST_SECTION:{code}({reason})")
        return

    # 2. Chinese tube-size stockout (e.g. "仓库 160 方管断货换替代型材")
    m_tube = _STOCKOUT_TUBE_RE.search(clause)
    if m_tube and _STOCKOUT_CUE_RE.search(clause):
        size_mm = int(m_tube.group(1))
        code = f"RHS_{size_mm}"
        prefixes = (f"RHS_{size_mm}", f"SHS_{size_mm}", f"{size_mm}x", f"{size_mm}×")
        subs = (
            f"RHS_{size_mm + 20}x100x8",
            f"RHS_{max(80, size_mm - 10)}x100x10",
            f"BOX_{size_mm}x100x8",
        )
        blacklist.append(
            CatalogBlacklistEntry(
                target_kind="profile_family",
                banned_code=code,
                match_prefixes=prefixes,
                affected_zones=affected_zones,
                preferred_substitutes=subs,
                reason="stockout",
                source_quote=clause.strip(),
            )
        )
        parsed_directives.append(f"BLACKLIST_FAMILY:{code}(stockout)")
        return

    # 3. Zone-scoped or global material substitution (e.g. "滨海走道板改用 6082 铝")
    mat = _detect_material_in_clause(cl)
    if mat and (_SUBSTITUTION_CUE_RE.search(clause) or _STOCKOUT_CUE_RE.search(clause)):
        if _STOCKOUT_CUE_RE.search(clause) and not _SUBSTITUTION_CUE_RE.search(clause):
            blacklist.append(
                CatalogBlacklistEntry(
                    target_kind="material",
                    banned_code=mat,
                    match_prefixes=(mat,),
                    affected_zones=affected_zones,
                    preferred_substitutes=(
                        ("304_SS", "Q355B")
                        if mat == "6082-T6"
                        else (("Q420B", "Q460C") if mat == "Q355B" else ("Q355B", "Q420B"))
                    ),
                    reason="explicit_ban",
                    source_quote=clause.strip(),
                )
            )
            parsed_directives.append(f"BLACKLIST_MATERIAL:{mat}")
        else:
            is_coastal = bool(re.search(r"滨海|沿海|海洋|腐蚀|coastal|marine", cl))
            reason = "coastal_material_substitution" if is_coastal else "material_substitution"
            blacklist.append(
                CatalogBlacklistEntry(
                    target_kind="material",
                    banned_code=f"NON_{mat}",
                    match_prefixes=(),
                    affected_zones=affected_zones,
                    preferred_substitutes=(mat,),
                    reason=reason,
                    source_quote=clause.strip(),
                )
            )
            zone_tag = ",".join(affected_zones) if affected_zones else "global"
            parsed_directives.append(f"SUBSTITUTE_MATERIAL:{zone_tag}->{mat}")


def _parse_objective_weights(
    instruction: str,
    baseline_weights: Mapping[str, float] | None,
    constraint_overrides: Sequence[DynamicConstraintOverride],
    blacklist_entries: Sequence[CatalogBlacklistEntry],
    temporary_obstacles: Sequence[TemporaryObstacleSpec],
    explicit_weights: Mapping[str, float] | None,
) -> tuple[dict[str, float], bool, list[str]]:
    """Infer normalized 5-axis multi-objective weights from instruction cues."""
    directives: list[str] = []
    if explicit_weights is not None:
        norm = normalize_objective_weights(explicit_weights)
        mass_prio = norm["mass"] >= 0.25
        directives.append("WEIGHTS:explicit_override")
        return norm, mass_prio, directives

    # Check inline explicit weights e.g. "safety_margin=0.35, cost_leadtime=0.25"
    inline_map: dict[str, float] = {}
    inline_patterns: tuple[tuple[str, str], ...] = (
        ("safety_margin", r"(?:safety_margin|安全裕度|安全)\s*[:=]\s*(0?\.\d+|1(?:\.0+)?)"),
        ("stiffness_broadband", r"(?:stiffness_broadband|刚度抗振|抗振|刚度)\s*[:=]\s*(0?\.\d+|1(?:\.0+)?)"),
        ("clearance", r"(?:clearance_coverage|clearance|净空)\s*[:=]\s*(0?\.\d+|1(?:\.0+)?)"),
        ("cost_leadtime", r"(?:cost_leadtime|cost_fab|造价交期|造价|成本)\s*[:=]\s*(0?\.\d+|1(?:\.0+)?)"),
        ("mass", r"(?:mass|质量|轻量化|自重)\s*[:=]\s*(0?\.\d+|1(?:\.0+)?)"),
    )
    for axis, pat in inline_patterns:
        m = re.search(pat, instruction, re.IGNORECASE)
        if m:
            inline_map[axis] = float(m.group(1))
    if len(inline_map) >= 2:
        norm = normalize_objective_weights(inline_map, fill_missing_from_default=True)
        mass_prio = norm["mass"] >= 0.25
        directives.append("WEIGHTS:inline_numeric")
        return norm, mass_prio, directives

    weights = normalize_objective_weights(baseline_weights)
    il = instruction.lower()
    mass_explicitly_prioritized = False

    # Explicit natural-language preference boosts
    if re.search(r"安全优先|安全第一|安全裕度优先|保守设计|高安全|prioritize\s+safety|safety\s+first", il):
        weights["safety_margin"] += 0.25
        directives.append("PREFERENCE:safety_margin+")
    if re.search(r"抗振优先|刚度优先|舒适度优先|抑制振动|vibration\s+first|stiffness\s+first|prioritize\s+stiffness", il):
        weights["stiffness_broadband"] += 0.25
        directives.append("PREFERENCE:stiffness_broadband+")
    if re.search(r"净空优先|避让优先|通行净空|maximize\s+clearance|clearance\s+first|prioritize\s+clearance", il):
        weights["clearance"] += 0.22
        directives.append("PREFERENCE:clearance+")
    if re.search(r"造价优先|成本优先|降本优先|经济性优先|交期优先|工期优先|缩短交期|cost\s+first|prioritize\s+cost|fast\s+delivery", il):
        weights["cost_leadtime"] += 0.25
        directives.append("PREFERENCE:cost_leadtime+")
    if re.search(r"轻量化优先|减重优先|尽量减重|越轻越好|重量最轻|lightweight|minimize\s+mass|prioritize\s+mass|"
                 r"mass\s+first|reduce\s+(?:the\s+)?weight\b", il):
        weights["mass"] += 0.25
        mass_explicitly_prioritized = True
        directives.append("PREFERENCE:mass+")
    if re.search(r"不追求极轻|不以减重为主|mass\s+is\s+secondary|not\s+mass[\s-]only", il):
        weights["mass"] = min(weights["mass"], 0.03)
        mass_explicitly_prioritized = False
        directives.append("PREFERENCE:mass-")
    if re.fullmatch(r"(?:综合评价|综合评估|均衡评价|balanced)[。.\s]*", il):
        directives.append("PREFERENCE:balanced")

    # Gentle contextual coupling from active constraints/obstacles/stockouts
    if any(c.metric in ("broadband_acc_2pct", "broadband_acc_1pct", "deflection_ratio") for c in constraint_overrides):
        weights["stiffness_broadband"] += 0.06
    if any(c.metric in ("max_stress_mpa", "strength_util", "buckling_lambda", "wheel_load_kn") for c in constraint_overrides):
        weights["safety_margin"] += 0.06
    if any(c.metric in ("cost_reduction_pct", "cost_cny", "leadtime_days") for c in constraint_overrides) or blacklist_entries:
        weights["cost_leadtime"] += 0.08
    if temporary_obstacles or any(c.metric == "min_clearance_mm" for c in constraint_overrides):
        weights["clearance"] += 0.06
    if any(c.metric in ("mass_kg", "mass_reduction_pct") for c in constraint_overrides):
        weights["mass"] += 0.10
        mass_explicitly_prioritized = True

    norm = normalize_objective_weights(weights)
    return norm, mass_explicitly_prioritized, directives


# ---------------------------------------------------------------------------
# Pre-solver Hard Safety & Lock Conflict Detector
# ---------------------------------------------------------------------------

def _value_matches_blacklist(value: Any, entry: CatalogBlacklistEntry) -> bool:
    if value is None:
        return False
    if entry.target_kind == "material":
        val_mat = normalize_material_grade(str(value)).upper()
        code_raw = entry.banned_code.strip()
        if not code_raw.upper().startswith("NON_"):
            if val_mat == normalize_material_grade(code_raw).upper():
                return True
        for pref in entry.match_prefixes:
            if pref.strip() and val_mat == normalize_material_grade(pref).upper():
                return True
    val_norm = str(value).strip().upper().replace("×", "X").replace("-", "_")
    code_norm = entry.banned_code.strip().upper().replace("×", "X").replace("-", "_")
    if not code_norm.startswith("NON_") and (val_norm == code_norm or code_norm in val_norm):
        return True
    for pref in entry.match_prefixes:
        p_norm = pref.strip().upper().replace("×", "X").replace("-", "_")
        if p_norm and (val_norm.startswith(p_norm) or p_norm in val_norm):
            return True
    return False


def detect_steering_conflicts(
    *,
    zone_lock_mask: ZoneLockMask,
    constraint_overrides: Sequence[DynamicConstraintOverride],
    blacklist_entries: Sequence[CatalogBlacklistEntry],
    temporary_obstacles: Sequence[TemporaryObstacleSpec] = (),
    baseline_design: Mapping[str, Any] | None = None,
    raw_instruction: str = "",
    lock_value_mismatches: Sequence[tuple[str, str, str]] = (),
) -> tuple[SteeringConflict, ...]:
    """Catch safety floor relaxations and lock/blacklist contradictions BEFORE solver execution."""
    conflicts: list[SteeringConflict] = []
    baseline_zones = _extract_design_zones(baseline_design)
    baseline_materials = _extract_design_materials(baseline_design)

    # 1. Explicit safety bypass language
    if raw_instruction and _SAFETY_BYPASS_RE.search(raw_instruction):
        conflicts.append(
            SteeringConflict(
                conflict_id=f"CONF-SAFETY-BYPASS-{len(conflicts) + 1:02d}",
                code="SAFETY_FLOOR_RELAXATION",
                severity="HARD_BLOCK",
                escalation_status=STATUS_PENDING_AUTH,
                authority_role=AUTHORITY_ROLE_SAFETY,
                summary="指令试图跳过或关闭不可妥协的 T1-R2 结构安全/宽频/零碰撞硬门槛，禁止自动放行。",
                affected_metrics=("broadband_acc_2pct", "strength_util", "buckling_lambda", "zero_clash"),
                compromise_options=(
                    {
                        "option_id": "OPT-KEEP-T1-GATES",
                        "label": "保留全部 T1-R2 硬安全门槛，在未锁定区域寻优",
                        "action": "retain_non_negotiable_safety_floors",
                        "estimated_cost_delta_pct": 1.5,
                        "preserves_safety_floor": True,
                    },
                    {
                        "option_id": "OPT-ESCALATE-SAFETY-REVIEW",
                        "label": "提交结构总工专项安全评审（不可自动求解）",
                        "action": "escalate_pending_human_authorization",
                        "estimated_cost_delta_pct": 0.0,
                        "preserves_safety_floor": True,
                    },
                ),
            )
        )

    # 2. Non-negotiable safety floor relaxations in constraint overrides
    for ov in constraint_overrides:
        canon_metric = _OVERRIDE_METRIC_ALIASES.get(ov.metric, ov.metric)
        floor_violated = False
        floor_desc = ""
        if canon_metric == "broadband_acc_2pct" and ov.operator in ("<=", "<") and ov.threshold > NON_NEGOTIABLE_FLOORS["broadband_acc_2pct_max"]:
            floor_violated = True
            floor_desc = (
                f"2%阻尼宽频加速度导纳上限请求放宽至 {ov.threshold} {BROADBAND_ACCELERANCE_UNIT} "
                f"(> T1-R2 硬门槛 {NON_NEGOTIABLE_FLOORS['broadband_acc_2pct_max']} {BROADBAND_ACCELERANCE_UNIT})"
            )
        elif canon_metric == "broadband_acc_1pct" and ov.operator in ("<=", "<") and ov.threshold > NON_NEGOTIABLE_FLOORS["broadband_acc_1pct_max"]:
            floor_violated = True
            floor_desc = (
                f"1%阻尼宽频加速度导纳上限请求放宽至 {ov.threshold} {BROADBAND_ACCELERANCE_UNIT} "
                f"(> T1-R2 硬门槛 {NON_NEGOTIABLE_FLOORS['broadband_acc_1pct_max']} {BROADBAND_ACCELERANCE_UNIT})"
            )
        elif canon_metric == "strength_util" and ov.operator in ("<=", "<") and ov.threshold > NON_NEGOTIABLE_FLOORS["strength_util_max"]:
            floor_violated = True
            floor_desc = f"强度利用率上限请求放宽至 {ov.threshold} (> 硬门槛 {NON_NEGOTIABLE_FLOORS['strength_util_max']})"
        elif canon_metric == "max_stress_mpa" and ov.operator in ("<=", "<") and ov.threshold > NON_NEGOTIABLE_FLOORS["max_stress_mpa_max"]:
            floor_violated = True
            floor_desc = f"最大应力上限请求放宽至 {ov.threshold} MPa (> 钢材设计上限 {NON_NEGOTIABLE_FLOORS['max_stress_mpa_max']} MPa)"
        elif canon_metric == "buckling_lambda" and ov.operator in (">=", ">") and ov.threshold < NON_NEGOTIABLE_FLOORS["buckling_lambda_min"]:
            floor_violated = True
            floor_desc = f"屈曲稳定系数下限请求降低至 {ov.threshold} (< 硬门槛 {NON_NEGOTIABLE_FLOORS['buckling_lambda_min']})"
        elif canon_metric == "deflection_ratio" and ov.operator in ("<=", "<") and ov.threshold > NON_NEGOTIABLE_FLOORS["deflection_ratio_max"]:
            floor_violated = True
            floor_desc = f"挠度比上限请求放宽至 {ov.threshold} (> 硬门槛 {NON_NEGOTIABLE_FLOORS['deflection_ratio_max']})"
        elif canon_metric == "min_clearance_mm" and ov.operator in (">=", ">") and ov.threshold < NON_NEGOTIABLE_FLOORS["min_clearance_mm_min"]:
            floor_violated = True
            floor_desc = f"净空余量下限请求放宽至 {ov.threshold} mm (< 0 mm 零碰撞底线)"

        if floor_violated:
            conflicts.append(
                SteeringConflict(
                    conflict_id=f"CONF-SAFETY-FLOOR-{len(conflicts) + 1:02d}",
                    code="SAFETY_FLOOR_RELAXATION",
                    severity="HARD_BLOCK",
                    escalation_status=STATUS_PENDING_AUTH,
                    authority_role=AUTHORITY_ROLE_SAFETY,
                    summary=f"不可妥协安全底线冲突：{floor_desc}。",
                    affected_metrics=(canon_metric,),
                    compromise_options=(
                        {
                            "option_id": f"OPT-CLAMP-{ov.metric.upper()}",
                            "label": f"将 {ov.metric} 钳位回 T1-R2 安全底线，通过局部刚度/截面微调满足其它目标",
                            "action": f"clamp_{ov.metric}_to_safety_floor",
                            "estimated_cost_delta_pct": 1.8,
                            "preserves_safety_floor": True,
                        },
                        {
                            "option_id": f"OPT-AUTH-{ov.metric.upper()}",
                            "label": "挂起求解并提交结构总工与复核负责人书面签核",
                            "action": "request_formal_safety_waiver",
                            "estimated_cost_delta_pct": 0.0,
                            "preserves_safety_floor": True,
                        },
                    ),
                )
            )

    # 3. Unauthorized boarding/rail interface_lock unlock
    if "interface_lock" in zone_lock_mask.unlocked_zones:
        override_reason = zone_lock_mask.unlock_reasons.get("interface_lock", "").strip()
        if not override_reason:
            conflicts.append(
                SteeringConflict(
                    conflict_id=f"CONF-INTERFACE-UNLOCK-{len(conflicts) + 1:02d}",
                    code="UNAUTHORIZED_INTERFACE_UNLOCK",
                    severity="AUTHORIZATION_REQUIRED",
                    escalation_status=STATUS_PENDING_AUTH,
                    authority_role=AUTHORITY_ROLE_INTERFACE,
                    summary="未提供明确现场障碍物避让理由即请求解锁登车/轨道接口锁定（interface_lock），需人工授权审批。",
                    affected_zones=("interface_lock",),
                    compromise_options=(
                        {
                            "option_id": "OPT-KEEP-INTERFACE-LOCK",
                            "label": "保持 interface_lock 锁定，仅在非接口上部结构区调整以满足新约束",
                            "action": "retain_interface_lock",
                            "estimated_cost_delta_pct": 1.2,
                            "preserves_safety_floor": True,
                        },
                        {
                            "option_id": "OPT-SUBMIT-OBSTACLE-WAIVER",
                            "label": "补充现场障碍物实测干涉记录后提交设计总工与业主接口授权代表审批",
                            "action": "request_interface_authorization",
                            "estimated_cost_delta_pct": 0.0,
                            "preserves_safety_floor": True,
                        },
                    ),
                )
            )

    # 4. Zone Lock vs Blacklist / Substitution Contradiction
    for entry in blacklist_entries:
        candidate_locked_zones = (
            tuple(
                z
                for z in zone_lock_mask.locked_zones
                if any(_zones_overlap_m1(z, ez) for ez in entry.affected_zones)
            )
            if entry.affected_zones
            else zone_lock_mask.locked_zones
        )
        for zone in candidate_locked_zones:
            if entry.target_kind == "material" and zone in _GEOMETRY_ONLY_ZONES:
                continue
            pinned_or_base = zone_lock_mask.locked_values.get(zone, baseline_zones.get(zone))
            mat_matches = _lookup_zone_materials(baseline_materials, zone)
            base_mat = mat_matches[0][1] if mat_matches else None
            is_sub = entry.reason in ("material_substitution", "coastal_material_substitution", "section_substitution")

            if is_sub and entry.preferred_substitutes:
                current_val = base_mat if (entry.target_kind == "material" and base_mat is not None) else pinned_or_base
                if current_val is not None:
                    if entry.target_kind == "material":
                        cur_norm = normalize_material_grade(str(current_val)).upper()
                        prefs_norm = {normalize_material_grade(p).upper() for p in entry.preferred_substitutes}
                    else:
                        cur_norm = str(current_val).strip().upper()
                        prefs_norm = {p.strip().upper() for p in entry.preferred_substitutes}
                    if cur_norm not in prefs_norm:
                        conflicts.append(
                            SteeringConflict(
                                conflict_id=f"CONF-LOCK-SUB-{len(conflicts) + 1:02d}",
                                code="LOCK_SUBSTITUTION_CONTRADICTION",
                                severity="DECISION_REQUIRED",
                                escalation_status=STATUS_NEEDS_USER_DECISION,
                                authority_role=AUTHORITY_ROLE_ENGINEER,
                                summary=(
                                    f"分区锁定与材料/型材替换冲突：区域 {zone} 已锁定为 {current_val}，"
                                    f"同时要求替换为 {', '.join(entry.preferred_substitutes)}。"
                                ),
                                affected_zones=(zone,),
                                compromise_options=(
                                    {
                                        "option_id": f"OPT-UNLOCK-{zone.upper()}",
                                        "label": f"仅解锁 {zone} 允许替换为 {entry.preferred_substitutes[0]}，保持其余锁定区不变",
                                        "action": f"unlock_zone:{zone}",
                                        "estimated_cost_delta_pct": 2.0,
                                        "preserves_safety_floor": True,
                                    },
                                    {
                                        "option_id": f"OPT-KEEP-LOCK-{zone.upper()}",
                                        "label": f"维持 {zone} 当前锁定状态（{current_val}），改用表面防腐涂装方案",
                                        "action": f"retain_zone_lock:{zone}",
                                        "estimated_cost_delta_pct": 0.6,
                                        "preserves_safety_floor": True,
                                    },
                                ),
                            )
                        )
            else:
                mat_hit = next((mv for _, mv in mat_matches if _value_matches_blacklist(mv, entry)), None)
                if _value_matches_blacklist(pinned_or_base, entry) or mat_hit is not None:
                    matched_val = pinned_or_base if _value_matches_blacklist(pinned_or_base, entry) else mat_hit
                    sub_preview = entry.preferred_substitutes[0] if entry.preferred_substitutes else "catalog_equivalent"
                    conflicts.append(
                        SteeringConflict(
                            conflict_id=f"CONF-LOCK-BL-{len(conflicts) + 1:02d}",
                            code="LOCK_BLACKLIST_CONTRADICTION",
                            severity="DECISION_REQUIRED",
                            escalation_status=STATUS_NEEDS_USER_DECISION,
                            authority_role=AUTHORITY_ROLE_ENGINEER,
                            summary=(
                                f"分区锁定与型材/材料黑名单冲突：已锁定区域 {zone} 当前使用 {matched_val}，"
                                f"但黑名单禁止使用 {entry.banned_code}（原因：{entry.reason}）。"
                            ),
                            affected_zones=(zone,),
                            compromise_options=(
                                {
                                    "option_id": f"OPT-UNLOCK-SUB-{zone.upper()}",
                                    "label": f"仅解锁 {zone} 并采用等效替代型材 {sub_preview}，保持其它锁定结构（如主桁外形）不变",
                                    "action": f"unlock_and_substitute:{zone}:{sub_preview}",
                                    "estimated_cost_delta_pct": 1.4,
                                    "preserves_safety_floor": True,
                                },
                                {
                                    "option_id": f"OPT-WAIVE-BL-{zone.upper()}",
                                    "label": f"对锁定区 {zone} 启用紧急调拨豁免，其余未锁定区继续执行 {entry.banned_code} 黑名单",
                                    "action": f"scope_blacklist_exclude:{zone}",
                                    "estimated_cost_delta_pct": 2.5,
                                    "preserves_safety_floor": True,
                                },
                            ),
                        )
                    )

    # 5. Contradictory bounds on the same metric
    by_metric: dict[str, list[DynamicConstraintOverride]] = {}
    for ov in constraint_overrides:
        by_metric.setdefault(ov.metric, []).append(ov)
    for metric, items in sorted(by_metric.items()):
        upper_bounds = [o.threshold for o in items if o.operator in ("<=", "<")]
        lower_bounds = [o.threshold for o in items if o.operator in (">=", ">")]
        if upper_bounds and lower_bounds and min(upper_bounds) < max(lower_bounds):
            conflicts.append(
                SteeringConflict(
                    conflict_id=f"CONF-BOUND-{len(conflicts) + 1:02d}",
                    code="CONSTRAINT_CONTRADICTION",
                    severity="DECISION_REQUIRED",
                    escalation_status=STATUS_NEEDS_USER_DECISION,
                    authority_role=AUTHORITY_ROLE_ENGINEER,
                    summary=f"约束上下界自相矛盾：{metric} 要求 >= {max(lower_bounds)} 且 <= {min(upper_bounds)}。",
                    affected_metrics=(metric,),
                    compromise_options=(
                        {
                            "option_id": f"OPT-STRICT-{metric.upper()}",
                            "label": f"仅保留较保守的单一约束界限，重新执行筛选",
                            "action": f"resolve_bound:{metric}",
                            "estimated_cost_delta_pct": 0.5,
                            "preserves_safety_floor": True,
                        },
                    ),
                )
            )
        for ov in items:
            if ov.metric in ("wheel_load_kn", "max_stress_mpa", "cost_cny", "mass_kg", "leadtime_days") and ov.threshold <= 0.0:
                conflicts.append(
                    SteeringConflict(
                        conflict_id=f"CONF-IMPOSSIBLE-{len(conflicts) + 1:02d}",
                        code="CONSTRAINT_CONTRADICTION",
                        severity="DECISION_REQUIRED",
                        escalation_status=STATUS_NEEDS_USER_DECISION,
                        authority_role=AUTHORITY_ROLE_ENGINEER,
                        summary=f"物理不可行阈值：{ov.metric} {ov.operator} {ov.threshold} {ov.unit}。",
                        affected_metrics=(ov.metric,),
                        compromise_options=(
                            {
                                "option_id": f"OPT-REENTER-{ov.metric.upper()}",
                                "label": f"请重新确认 {ov.metric} 的正值工程目标",
                                "action": f"clarify_threshold:{ov.metric}",
                                "estimated_cost_delta_pct": 0.0,
                                "preserves_safety_floor": True,
                            },
                        ),
                    )
                )

    # 6. Conflicting pinned values on same locked zone
    for zone, val_a, val_b in lock_value_mismatches:
        conflicts.append(
            SteeringConflict(
                conflict_id=f"CONF-LOCK-VAL-{len(conflicts) + 1:02d}",
                code="LOCK_VALUE_MISMATCH",
                severity="DECISION_REQUIRED",
                escalation_status=STATUS_NEEDS_USER_DECISION,
                authority_role=AUTHORITY_ROLE_ENGINEER,
                summary=f"同一锁定区域 {zone} 指定了相互矛盾的目标值：{val_a} vs {val_b}。",
                affected_zones=(zone,),
                compromise_options=(
                    {
                        "option_id": f"OPT-KEEP-{val_a.upper()}",
                        "label": f"锁定 {zone}={val_a}",
                        "action": f"pin_zone:{zone}:{val_a}",
                        "estimated_cost_delta_pct": 0.0,
                        "preserves_safety_floor": True,
                    },
                    {
                        "option_id": f"OPT-KEEP-{val_b.upper()}",
                        "label": f"锁定 {zone}={val_b}",
                        "action": f"pin_zone:{zone}:{val_b}",
                        "estimated_cost_delta_pct": 0.8,
                        "preserves_safety_floor": True,
                    },
                ),
            )
        )

    for obs in temporary_obstacles:
        if obs.zone == "site_general":
            conflicts.append(SteeringConflict(
                conflict_id=f"CONF-LOCATION-{len(conflicts) + 1:02d}",
                code="OBSTACLE_LOCATION_REQUIRED", severity="DECISION_REQUIRED",
                escalation_status=STATUS_NEEDS_USER_DECISION, authority_role=AUTHORITY_ROLE_ENGINEER,
                summary=f"{obs.obstacle_id} 缺少位置。请注明左或右端塔下方、斜坡、桥侧或主跨下方。",
                affected_metrics=("obstacle_clearances_mm",),
                compromise_options=(dict(option_id="OPT-SPECIFY-LOCATION", label="补充障碍物位置后重算净距",
                                         action="specify_obstacle_location", preserves_safety_floor=True),)))
    return tuple(conflicts)


def _rollup_decision_status(conflicts: Sequence[SteeringConflict]) -> str:
    if any(c.escalation_status == STATUS_PENDING_AUTH for c in conflicts):
        return STATUS_PENDING_AUTH
    if conflicts:
        return STATUS_NEEDS_USER_DECISION
    return STATUS_READY


# ---------------------------------------------------------------------------
# Public Compiler Entry Point
# ---------------------------------------------------------------------------

def _clauses(text):
    clauses = []
    for raw in _CLAUSE_SPLIT_RE.split(text):
        clause = raw.strip()
        if not clause:
            continue
        if ((_MARGIN_RE.fullmatch(clause) or _MARGIN_AFTER_RE.fullmatch(clause)
                or re.match(r"^(?:预留|另留|保留|留出|留足)?(?:安全)?(?:余量|留空|margin)|"
                            r"^(?:预留|留出|留足)(?:安全)?(?:净空|净距)", clause, re.I)) and clauses
                and any(kw in clauses[-1].lower() for _, kws, _ in _OBSTACLE_TYPES for kw in kws)):
            clauses[-1] += " " + clause
        else:
            clauses.append(clause)
    # Neutralized organization headings carry no engineering requirement. A
    # message consisting only of a heading must still fail closed.
    return [c for c in clauses if c != "项目单位"] or clauses


def _parse_extension(clause, parser):
    """An optional parser may only add a hard, typed comparison, never a verdict."""
    if parser is None:
        return None
    units = {"first_natural_freq_hz": "Hz", "max_deflection_mm": "mm",
             "fatigue_life_cycles": "cycles", "wheel_load_kn": "kN",
             "max_stress_mpa": "MPa", "mass_kg": "kg", "min_clearance_mm": "mm",
             "strength_util": "ratio", "buckling_lambda": "factor"}
    try:
        data = parser(clause)
        if (not isinstance(data, Mapping) or set(data) != {"metric", "operator", "threshold", "unit"}
                or units[data["metric"]] != data["unit"] or type(data["threshold"]) not in (int, float)
                or data["threshold"] <= 0 or _unknown_grade(clause)):
            return None
        return DynamicConstraintOverride(**data, source_quote=clause, is_hard=True)
    except Exception:
        # Transport failures, unknown units and invalid proposals stay visible
        # as unrecognized source text. Never echo an exception containing credentials.
        return None


def compile_steering_instruction(
    instruction: str,
    *,
    baseline_design: Mapping[str, Any] | None = None,
    baseline_design_id: str | None = None,
    baseline_weights: Mapping[str, float] | None = None,
    explicit_weights: Mapping[str, float] | None = None,
    extra_locks: Sequence[str] = (),
    extra_blacklist: Sequence[CatalogBlacklistEntry] = (),
    extra_constraints: Sequence[DynamicConstraintOverride] = (),
    extra_obstacles: Sequence[TemporaryObstacleSpec] = (),
    llm_parser: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> SteeringDeltaContract:
    """Parse a Chinese/English mid-iteration engineering change order into a sealed contract."""
    text = (instruction or "").strip()
    base_id = baseline_design_id or _extract_design_id(baseline_design, "BASELINE-000")
    baseline_zones = _extract_design_zones(baseline_design)

    locked_zones: list[str] = list(dict.fromkeys(extra_locks))
    locked_values: dict[str, Any] = {}
    for z in locked_zones:
        val = (
            _resolve_topology_zone_value(baseline_zones, z)
            if z in ("brace_topology", "web_topology")
            else baseline_zones.get(z)
        )
        if val is not None:
            locked_values[z] = val
    lock_value_conflicts: list[tuple[str, str, str]] = []
    unlocked_zones: list[str] = []
    unlock_reasons: dict[str, str] = {}
    lock_quotes: list[str] = []

    overrides: list[DynamicConstraintOverride] = list(extra_constraints)
    blacklist: list[CatalogBlacklistEntry] = list(extra_blacklist)
    obstacles: list[TemporaryObstacleSpec] = list(extra_obstacles)
    parsed_directives: list[str] = []

    unknown = []
    clauses = _clauses(text)
    if not clauses and not (extra_locks or extra_constraints or extra_blacklist or extra_obstacles or explicit_weights):
        raise ValueError("请输入至少一条可核对的工程要求")
    _, _, inline = _parse_objective_weights(text, None, (), (), (), None)
    for clause in clauses:
        start = len(parsed_directives)
        _parse_locks_from_clause(
            clause=clause,
            baseline_zones=baseline_zones,
            locked_zones=locked_zones,
            locked_values=locked_values,
            lock_value_conflicts=lock_value_conflicts,
            unlocked_zones=unlocked_zones,
            unlock_reasons=unlock_reasons,
            lock_quotes=lock_quotes,
            parsed_directives=parsed_directives,
            full_instruction=text,
        )
        _parse_obstacles_from_clause(clause, obstacles, parsed_directives)
        _parse_blacklist_from_clause(clause, blacklist, parsed_directives)
        _parse_constraints_from_clause(clause, overrides, parsed_directives)
        _, _, cues = _parse_objective_weights(clause, None, (), (), (), None)
        if "PREFERENCE:balanced" in cues and len(clauses) > 1 and explicit_weights is None:
            parsed_directives.append("PREFERENCE:balanced")
        if explicit_weights is not None:
            # Replaying a turn may pin the already normalized weights. Retain
            # recognition of its text without applying the preference twice.
            parsed_directives.extend(f"RECOGNIZED:{cue}" for cue in cues)
        numeric_weight = ("WEIGHTS:inline_numeric" in inline and
                          re.search(r"(?:safety_margin|stiffness_broadband|clearance(?:_coverage)?|"
                                    r"cost_leadtime|cost_fab|mass|安全裕度|安全|刚度抗振|抗振|刚度|净空|"
                                    r"造价交期|造价|成本|质量|轻量化|自重)\s*[:=]\s*[\d.]+", clause, re.I))
        supplied_grade = _detect_material_in_clause(clause.lower())
        if numeric_weight and explicit_weights is not None:
            parsed_directives.append("RECOGNIZED:WEIGHTS:inline_numeric")
        grade_handled = any(e.target_kind == "material" and (
            supplied_grade in e.preferred_substitutes if supplied_grade else
            e.source_quote == clause and e.source_quote != "material_zones") for e in extra_blacklist)
        unsupported = (re.search(r"疲劳|寿命|固有频率|自振频率|挠度(?!比)|fatigue|natural\s+freq|"
                                 r"deflection(?![ _]+ratio)|(?:挠度比|deflection[ _]ratio).*\d\s*(?:mm|毫米)",
                                 clause, re.I) or
                       _unknown_grade(clause))
        if grade_handled and len(parsed_directives) == start:
            parsed_directives.append("MATERIAL:" + (supplied_grade or "KEEP_EXISTING"))
        if unsupported or (len(parsed_directives) == start and not cues and not numeric_weight
                           and not _SAFETY_BYPASS_RE.search(clause)):
            proposal = _parse_extension(clause, llm_parser)
            if proposal is None:
                unknown.append(clause)
            else:
                overrides.append(proposal)
                parsed_directives.append(f"LLM_CONSTRAINT:{proposal.metric} {proposal.operator} {proposal.threshold} {proposal.unit}")

    # Deduplicate parsed quotes preserving deterministic order
    zone_lock_mask = ZoneLockMask(
        locked_zones=tuple(locked_zones),
        locked_values=locked_values,
        unlocked_zones=tuple(unlocked_zones),
        unlock_reasons=unlock_reasons,
        source_quotes=tuple(dict.fromkeys(lock_quotes)),
    )

    weights, mass_prio, weight_directives = _parse_objective_weights(
        instruction=text,
        baseline_weights=baseline_weights,
        constraint_overrides=overrides,
        blacklist_entries=blacklist,
        temporary_obstacles=obstacles,
        explicit_weights=explicit_weights,
    )
    parsed_directives.extend(weight_directives)

    conflicts = detect_steering_conflicts(
        zone_lock_mask=zone_lock_mask,
        constraint_overrides=overrides,
        blacklist_entries=blacklist,
        temporary_obstacles=obstacles,
        baseline_design=baseline_design,
        raw_instruction=text,
        lock_value_mismatches=lock_value_conflicts,
    )
    decision_status = _rollup_decision_status(conflicts)
    if (decision_status == STATUS_READY and unknown and
            not any(d != "WEIGHTS:explicit_override" for d in parsed_directives)):
        decision_status = STATUS_UNRECOGNIZED_CLAUSES

    return seal_steering_contract(
        raw_instruction=text,
        baseline_design_id=base_id,
        zone_lock_mask=zone_lock_mask,
        constraint_overrides=tuple(overrides),
        blacklist_entries=tuple(blacklist),
        temporary_obstacles=tuple(obstacles),
        objective_weights=weights,
        mass_explicitly_prioritized=mass_prio,
        conflicts=conflicts,
        decision_status=decision_status,
        parsed_directives=tuple(parsed_directives),
        unrecognized_clauses=tuple(unknown),
    )


# ---------------------------------------------------------------------------
# Candidate Filter, Multi-Objective Ranking & DiffCard Builder
# ---------------------------------------------------------------------------

def _clamp01(val: float) -> float:
    return max(0.0, min(1.0, float(val)))


def _lookup_obstacle_clearance(
    cand: Mapping[str, Any],
    obs: TemporaryObstacleSpec,
) -> float | None:
    clearances = _extract_obstacle_clearances(cand)
    # Side-wall and underside/ramp clearances are different measurements.
    # Never substitute a generic type or side for an unmeasured tower.
    for key in (obs.obstacle_id, obs.zone):
        if key in clearances:
            return clearances[key]
    pair = {"both_towers_under": ("left_tower_under", "right_tower_under"),
            "both_sides": ("left_side", "right_side")}.get(obs.zone)
    if pair and all(k in clearances for k in pair):
        return min(clearances[k] for k in pair)
    return None


def _resolve_metric_for_override(
    cand_metrics: Mapping[str, float],
    baseline_metrics: Mapping[str, float],
    ov: DynamicConstraintOverride,
) -> float | None:
    if ov.metric == "cost_reduction_pct":
        for cost_key in ("cost_cny", "cost_fab_index"):
            base_cost = baseline_metrics.get(cost_key)
            cand_cost = cand_metrics.get(cost_key)
            if base_cost and base_cost > 0.0 and cand_cost is not None:
                return round((base_cost - cand_cost) / base_cost * 100.0, 4)
        return cand_metrics.get("cost_reduction_pct")
    if ov.metric == "mass_reduction_pct":
        base_mass = baseline_metrics.get("mass_kg")
        cand_mass = cand_metrics.get("mass_kg")
        if base_mass and base_mass > 0.0 and cand_mass is not None:
            return round((base_mass - cand_mass) / base_mass * 100.0, 4)
        return cand_metrics.get("mass_reduction_pct")
    if ov.metric in cand_metrics:
        return cand_metrics[ov.metric]
    if ov.metric == "mass_t" and "mass_kg" in cand_metrics:
        return round(cand_metrics["mass_kg"] / 1000.0, 6)
    canon = _OVERRIDE_METRIC_ALIASES.get(ov.metric)
    if canon and canon in cand_metrics:
        return cand_metrics[canon]
    return None


def _evaluate_candidate_compliance(
    cand: Mapping[str, Any],
    contract: SteeringDeltaContract,
    baseline_zones: Mapping[str, Any],
    baseline_metrics: Mapping[str, float],
) -> tuple[bool, tuple[str, ...]]:
    reasons: list[str] = []
    cand_zones = _extract_design_zones(cand)
    cand_mats = _extract_design_materials(cand)
    cand_metrics = _extract_design_metrics(cand)
    hard_gates = cand.get("hard_gates") if isinstance(cand.get("hard_gates"), Mapping) else {}

    # 1. Baseline non-negotiable T1-R2 safety floors
    if "broadband_acc_2pct" in cand_metrics and cand_metrics["broadband_acc_2pct"] > NON_NEGOTIABLE_FLOORS["broadband_acc_2pct_max"] + 1e-9:
        reasons.append(f"t1_safety_violation:broadband_acc_2pct={cand_metrics['broadband_acc_2pct']:.3f}>6.0")
    if "strength_util" in cand_metrics and cand_metrics["strength_util"] > NON_NEGOTIABLE_FLOORS["strength_util_max"] + 1e-9:
        reasons.append(f"t1_safety_violation:strength_util={cand_metrics['strength_util']:.3f}>0.90")
    if "buckling_lambda" in cand_metrics and cand_metrics["buckling_lambda"] < NON_NEGOTIABLE_FLOORS["buckling_lambda_min"] - 1e-9:
        reasons.append(f"t1_safety_violation:buckling_lambda={cand_metrics['buckling_lambda']:.3f}<2.2")
    if "deflection_ratio" in cand_metrics and cand_metrics["deflection_ratio"] > NON_NEGOTIABLE_FLOORS["deflection_ratio_max"] + 1e-9:
        reasons.append(f"t1_safety_violation:deflection_ratio={cand_metrics['deflection_ratio']:.3f}>1.0")
    if "min_clearance_mm" in cand_metrics and cand_metrics["min_clearance_mm"] < 0.0:
        reasons.append(f"t1_safety_violation:min_clearance_mm={cand_metrics['min_clearance_mm']:.1f}<0.0")
    if (
        cand.get("zero_clash") is False
        or hard_gates.get("zero_clash") is False
        or (cand_metrics.get("l2_clash_count", 0.0) > 0.0)
    ):
        reasons.append("t1_safety_violation:zero_clash=False")
    if cand.get("walking_floor_ok") is False or hard_gates.get("walking_floor") is False:
        reasons.append("t1_safety_violation:walking_floor_ok=False")
    if cand.get("hard_gates_passed") is False:
        reasons.append("t1_safety_violation:hard_gates_passed=False")

    # 2. Interface lock default preservation unless explicitly unlocked with reason
    if "interface_lock" not in contract.zone_lock_mask.unlocked_zones:
        if cand_zones.get("interface_lock") is False or hard_gates.get("interface_lock") is False:
            reasons.append("interface_lock_violation:interface_lock=False")
        elif (
            "interface_lock" in baseline_zones
            and "interface_lock" in cand_zones
            and cand_zones["interface_lock"] != baseline_zones["interface_lock"]
        ):
            reasons.append(
                f"interface_lock_violation:expected={baseline_zones['interface_lock']},got={cand_zones['interface_lock']}"
            )

    # 3. ZoneLockMask enforcement (supports scalar brace_topology AND 3-zone web_topology dicts)
    for zone in contract.zone_lock_mask.locked_zones:
        if zone in ("brace_topology", "web_topology"):
            expected = contract.zone_lock_mask.locked_values.get(
                zone, _resolve_topology_zone_value(baseline_zones, zone)
            )
            actual = _resolve_topology_zone_value(cand_zones, zone)
            if expected is not None and not _topology_lock_matches(expected, actual):
                reasons.append(f"zone_lock_violation:{zone}(expected={expected},got={actual})")
        else:
            expected = contract.zone_lock_mask.locked_values.get(zone, baseline_zones.get(zone))
            actual = cand_zones.get(zone)
            if expected is not None and actual != expected:
                reasons.append(f"zone_lock_violation:{zone}(expected={expected},got={actual})")

    # 4. CatalogBlacklistEntry enforcement (canonical material grades + M1 zone mapping)
    for entry in contract.blacklist_entries:
        is_sub = entry.reason in ("material_substitution", "coastal_material_substitution", "section_substitution")
        if is_sub and entry.preferred_substitutes:
            if entry.target_kind == "material":
                prefs_norm = {normalize_material_grade(p).upper() for p in entry.preferred_substitutes}
            else:
                prefs_norm = {p.strip().upper() for p in entry.preferred_substitutes}
            target_zones = entry.affected_zones or tuple(sorted(cand_mats.keys() or cand_zones.keys()))
            for z in target_zones:
                if entry.target_kind == "material":
                    mat_matches = _lookup_zone_materials(cand_mats, z)
                    if mat_matches:
                        for mk, mv in mat_matches:
                            if normalize_material_grade(mv).upper() not in prefs_norm:
                                reasons.append(
                                    f"substitution_violation:{z}({mk}:required={entry.preferred_substitutes},got={mv})"
                                )
                        continue
                    actual_val = cand_zones.get(z)
                    if actual_val is None or normalize_material_grade(str(actual_val)).upper() not in prefs_norm:
                        reasons.append(
                            f"substitution_violation:{z}(required={entry.preferred_substitutes},got={actual_val})"
                        )
                else:
                    actual_val = cand_zones.get(z)
                    if actual_val is None or str(actual_val).strip().upper() not in prefs_norm:
                        reasons.append(
                            f"substitution_violation:{z}(required={entry.preferred_substitutes},got={actual_val})"
                        )
        else:
            inspect_map: dict[str, Any] = {}
            if entry.affected_zones:
                for z in entry.affected_zones:
                    if z in cand_zones:
                        inspect_map[z] = cand_zones[z]
                    for mk, mv in _lookup_zone_materials(cand_mats, z):
                        inspect_map[f"material:{mk}"] = mv
            else:
                inspect_map.update(cand_zones)
                for mk, mv in cand_mats.items():
                    inspect_map[f"material:{mk}"] = mv
            for zkey, zval in sorted(inspect_map.items()):
                if _value_matches_blacklist(zval, entry):
                    reasons.append(f"blacklist_violation:{entry.banned_code}@{zkey}={zval}")

    # 5. DynamicConstraintOverride enforcement
    for ov in contract.constraint_overrides:
        actual = _resolve_metric_for_override(cand_metrics, baseline_metrics, ov)
        if actual is None:
            if ov.is_hard:
                reasons.append(f"missing_metric:{ov.metric}")
            continue
        if ov.is_hard and not _compare(actual, ov.operator, ov.threshold):
            reasons.append(f"constraint_violation:{ov.metric}({actual}{ov.unit} not {ov.operator} {ov.threshold}{ov.unit})")

    # 6. TemporaryObstacleSpec clearance enforcement
    for obs in contract.temporary_obstacles:
        actual_clr = _lookup_obstacle_clearance(cand, obs)
        if actual_clr is None:
            reasons.append(f"missing_obstacle_clearance:{obs.zone}")
        elif actual_clr + 1e-9 < obs.required_clearance_mm:
            reasons.append(
                f"obstacle_clearance_violation:{obs.zone}({actual_clr:.1f}mm<{obs.required_clearance_mm:.1f}mm)"
            )

    return (len(reasons) == 0), tuple(reasons)


def _norm_lower_better(val: float, low: float, high: float) -> float:
    if high - low <= 1e-9:
        return 0.5
    return _clamp01((high - val) / (high - low))


def _norm_higher_better(val: float, low: float, high: float) -> float:
    if high - low <= 1e-9:
        return 0.5
    return _clamp01((val - low) / (high - low))


def _score_compliant_candidates(
    compliant: Sequence[Mapping[str, Any]],
    contract: SteeringDeltaContract,
    baseline_metrics: Mapping[str, float],
) -> list[tuple[Mapping[str, Any], dict[str, float]]]:
    """Score compliant candidates across all 5 axes with deterministic multi-objective ranking."""
    metrics_list = [_extract_design_metrics(c) for c in compliant]

    def _bounds(key: str) -> tuple[float, float] | None:
        vals = [m[key] for m in metrics_list if key in m]
        if not vals:
            return None
        return min(vals), max(vals)

    b_stress = _bounds("max_stress_mpa")
    b_util = _bounds("strength_util")
    b_buck = _bounds("buckling_lambda")
    b_wheel = _bounds("wheel_load_kn")
    b_bb2 = _bounds("broadband_acc_2pct")
    b_bb1 = _bounds("broadband_acc_1pct")
    b_defl = _bounds("deflection_ratio")
    b_clr = _bounds("min_clearance_mm")
    b_cost = _bounds("cost_cny")
    b_cost_idx = _bounds("cost_fab_index")
    b_lead = _bounds("leadtime_days")
    b_mass = _bounds("mass_kg")

    weights = normalize_objective_weights(contract.objective_weights)
    scored: list[tuple[Mapping[str, Any], dict[str, float]]] = []

    for cand, m in zip(compliant, metrics_list):
        # 1. safety_margin (higher buckling, lower stress/util/wheel load)
        safety_parts: list[float] = []
        if "strength_util" in m:
            phys = _clamp01((0.90 - m["strength_util"]) / 0.60)
            rel = _norm_lower_better(m["strength_util"], *b_util) if b_util and b_util[1] > b_util[0] else phys
            safety_parts.append(0.5 * phys + 0.5 * rel)
        if "buckling_lambda" in m:
            phys = _clamp01((m["buckling_lambda"] - 2.2) / 2.0)
            rel = _norm_higher_better(m["buckling_lambda"], *b_buck) if b_buck and b_buck[1] > b_buck[0] else phys
            safety_parts.append(0.5 * phys + 0.5 * rel)
        if "max_stress_mpa" in m:
            phys = _clamp01((310.0 - m["max_stress_mpa"]) / 200.0)
            rel = _norm_lower_better(m["max_stress_mpa"], *b_stress) if b_stress and b_stress[1] > b_stress[0] else phys
            safety_parts.append(0.5 * phys + 0.5 * rel)
        if "wheel_load_kn" in m and b_wheel:
            safety_parts.append(_norm_lower_better(m["wheel_load_kn"], *b_wheel))
        s_safety = sum(safety_parts) / len(safety_parts) if safety_parts else 0.5

        # 2. stiffness_broadband (lower broadband acc & deflection ratio)
        stiff_parts: list[float] = []
        if "broadband_acc_2pct" in m:
            phys = _clamp01((6.0 - m["broadband_acc_2pct"]) / 4.0)
            rel = _norm_lower_better(m["broadband_acc_2pct"], *b_bb2) if b_bb2 and b_bb2[1] > b_bb2[0] else phys
            stiff_parts.append(0.5 * phys + 0.5 * rel)
        if "broadband_acc_1pct" in m:
            phys = _clamp01((6.0 - m["broadband_acc_1pct"]) / 4.0)
            rel = _norm_lower_better(m["broadband_acc_1pct"], *b_bb1) if b_bb1 and b_bb1[1] > b_bb1[0] else phys
            stiff_parts.append(0.5 * phys + 0.5 * rel)
        if "deflection_ratio" in m:
            phys = _clamp01(1.0 - m["deflection_ratio"])
            rel = _norm_lower_better(m["deflection_ratio"], *b_defl) if b_defl and b_defl[1] > b_defl[0] else phys
            stiff_parts.append(0.5 * phys + 0.5 * rel)
        s_stiff = sum(stiff_parts) / len(stiff_parts) if stiff_parts else 0.5

        # 3. clearance (higher min_clearance & obstacle surplus)
        clr_parts: list[float] = []
        if "min_clearance_mm" in m:
            phys = _clamp01(m["min_clearance_mm"] / 250.0)
            rel = _norm_higher_better(m["min_clearance_mm"], *b_clr) if b_clr and b_clr[1] > b_clr[0] else phys
            clr_parts.append(0.5 * phys + 0.5 * rel)
        for obs in contract.temporary_obstacles:
            actual_clr = _lookup_obstacle_clearance(cand, obs)
            if actual_clr is not None:
                clr_parts.append(_clamp01((actual_clr - obs.required_clearance_mm) / 200.0))
        s_clearance = sum(clr_parts) / len(clr_parts) if clr_parts else 0.5

        # 4. cost_leadtime (lower cost / cost_fab_index & shorter lead time)
        cost_parts: list[float] = []
        if "cost_cny" in m:
            base_cost = baseline_metrics.get("cost_cny", m["cost_cny"])
            phys = _clamp01(0.5 + (base_cost - m["cost_cny"]) / max(1.0, 0.30 * abs(base_cost)))
            rel = _norm_lower_better(m["cost_cny"], *b_cost) if b_cost and b_cost[1] > b_cost[0] else phys
            cost_parts.append(0.4 * phys + 0.6 * rel)
        elif "cost_fab_index" in m:
            base_idx = baseline_metrics.get("cost_fab_index", m["cost_fab_index"])
            phys = _clamp01(0.5 + (base_idx - m["cost_fab_index"]) / max(1.0, 0.30 * abs(base_idx)))
            rel = _norm_lower_better(m["cost_fab_index"], *b_cost_idx) if b_cost_idx and b_cost_idx[1] > b_cost_idx[0] else phys
            cost_parts.append(0.4 * phys + 0.6 * rel)
        if "leadtime_days" in m:
            base_lead = baseline_metrics.get("leadtime_days", m["leadtime_days"])
            phys = _clamp01(0.5 + (base_lead - m["leadtime_days"]) / max(1.0, 0.50 * base_lead))
            rel = _norm_lower_better(m["leadtime_days"], *b_lead) if b_lead and b_lead[1] > b_lead[0] else phys
            cost_parts.append(0.4 * phys + 0.6 * rel)
        s_cost = sum(cost_parts) / len(cost_parts) if cost_parts else 0.5

        # 5. mass (lower mass)
        if "mass_kg" in m:
            base_mass = baseline_metrics.get("mass_kg", m["mass_kg"])
            phys = _clamp01(0.5 + (base_mass - m["mass_kg"]) / max(1.0, 0.30 * base_mass))
            rel = _norm_lower_better(m["mass_kg"], *b_mass) if b_mass and b_mass[1] > b_mass[0] else phys
            s_mass = 0.4 * phys + 0.6 * rel
        else:
            s_mass = 0.5

        axis_scores = {
            "safety_margin": round(s_safety, 6),
            "stiffness_broadband": round(s_stiff, 6),
            "clearance": round(s_clearance, 6),
            "cost_leadtime": round(s_cost, 6),
            "mass": round(s_mass, 6),
        }
        composite = sum(weights[ax] * axis_scores[ax] for ax in OBJECTIVE_AXES)
        axis_scores["composite_score"] = round(composite, 6)
        scored.append((cand, axis_scores))

    scored.sort(key=lambda item: (-item[1]["composite_score"], _extract_design_id(item[0], "")))
    return scored


def apply_steering_to_candidates(
    contract: SteeringDeltaContract,
    baseline_design: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
) -> SteeringDiffCard:
    """Evaluate a candidate pool against ``SteeringDeltaContract`` and emit a sealed ``SteeringDiffCard``."""
    baseline_zones = _extract_design_zones(baseline_design)
    baseline_mats = _extract_design_materials(baseline_design)
    baseline_metrics = _extract_design_metrics(baseline_design)

    # Pre-execution conflict gate: never rank or select when conflicts are unresolved.
    if contract.decision_status != STATUS_READY or contract.conflicts:
        rationale = [
            f"Pre-solver gate halted autonomous execution with status={contract.decision_status}.",
            *([contract.warning_zh] if contract.warning_zh else []),
            *[f"[{cf.code}] {cf.summary}" for cf in contract.conflicts],
        ]
        return seal_steering_diff_card(
            contract_id=contract.contract_id,
            contract_sha256=contract.contract_sha256,
            baseline_design_id=contract.baseline_design_id,
            selected_design_id=None,
            decision_status=contract.decision_status,
            evaluated_candidate_count=len(candidates),
            compliant_candidate_count=0,
            rejected_candidate_reasons={},
            ranked_candidate_ids=(),
            before_metrics=baseline_metrics,
            after_metrics={},
            metric_deltas={},
            metric_delta_pct={},
            preserved_locked_zones=contract.zone_lock_mask.locked_zones,
            changed_zones=(),
            zone_diff={},
            constraint_margins=(),
            objective_weights=contract.objective_weights,
            objective_scores={},
            conflicts=contract.conflicts,
            audit_rationale=tuple(rationale),
        )

    compliant: list[Mapping[str, Any]] = []
    rejected_reasons: dict[str, tuple[str, ...]] = {}

    for idx, cand in enumerate(candidates):
        cid = _extract_design_id(cand, f"CAND-{idx + 1:03d}")
        ok, reasons = _evaluate_candidate_compliance(cand, contract, baseline_zones, baseline_metrics)
        if ok:
            compliant.append(cand)
        else:
            rejected_reasons[cid] = reasons

    if not compliant:
        rationale = (
            f"Evaluated {len(candidates)} candidate(s); 0 satisfied all hard locks, blacklists, obstacles, and dynamic constraints.",
            "Escalated to NEEDS_USER_DECISION: expand solver search around unlocked zones or relax soft targets.",
        )
        return seal_steering_diff_card(
            contract_id=contract.contract_id,
            contract_sha256=contract.contract_sha256,
            baseline_design_id=contract.baseline_design_id,
            selected_design_id=None,
            decision_status=STATUS_NEEDS_USER_DECISION,
            evaluated_candidate_count=len(candidates),
            compliant_candidate_count=0,
            rejected_candidate_reasons=rejected_reasons,
            ranked_candidate_ids=(),
            before_metrics=baseline_metrics,
            after_metrics={},
            metric_deltas={},
            metric_delta_pct={},
            preserved_locked_zones=contract.zone_lock_mask.locked_zones,
            changed_zones=(),
            zone_diff={},
            constraint_margins=(),
            objective_weights=contract.objective_weights,
            objective_scores={},
            conflicts=(),
            audit_rationale=rationale,
        )

    ranked = _score_compliant_candidates(compliant, contract, baseline_metrics)
    winner, winner_scores = ranked[0]
    winner_id = _extract_design_id(winner, "CAND-001")
    ranked_ids = tuple(_extract_design_id(c, "") for c, _ in ranked)

    after_metrics = _extract_design_metrics(winner)
    after_zones = _extract_design_zones(winner)
    after_mats = _extract_design_materials(winner)

    metric_deltas: dict[str, float] = {}
    metric_delta_pct: dict[str, float] = {}
    for mk in sorted(set(baseline_metrics.keys()) & set(after_metrics.keys())):
        delta = round(after_metrics[mk] - baseline_metrics[mk], 6)
        metric_deltas[mk] = delta
        if abs(baseline_metrics[mk]) > 1e-9:
            metric_delta_pct[mk] = round(delta / abs(baseline_metrics[mk]) * 100.0, 4)

    # Zone & material diff breakdown (supports scalar brace_topology AND 3-zone web_topology dicts)
    zone_diff: dict[str, dict[str, Any]] = {}
    changed_zones: list[str] = []
    preserved_locked: list[str] = []

    all_zones = sorted(set(baseline_zones.keys()) | set(after_zones.keys()))
    for z in all_zones:
        bval = baseline_zones.get(z)
        aval = after_zones.get(z)
        locked = contract.zone_lock_mask.is_locked(z)
        if z in ("brace_topology", "web_topology"):
            b_map = _expand_topology_to_3zone_map(bval)
            a_map = _expand_topology_to_3zone_map(aval)
            changed = b_map != a_map if (b_map is not None and a_map is not None) else (bval != aval)
            entry_diff: dict[str, Any] = {
                "before": bval,
                "after": aval,
                "locked": locked,
                "changed": changed,
            }
            if isinstance(bval, Mapping) or isinstance(aval, Mapping):
                sub_changes: dict[str, dict[str, Any]] = {}
                if b_map is not None and a_map is not None:
                    for subk in WEB_TOPOLOGY_ZONES:
                        if b_map.get(subk) != a_map.get(subk):
                            sub_changes[subk] = {"before": b_map.get(subk), "after": a_map.get(subk)}
                entry_diff["subzone_changes"] = sub_changes
            zone_diff[z] = entry_diff
        else:
            changed = bval != aval
            zone_diff[z] = {"before": bval, "after": aval, "locked": locked, "changed": changed}
        if locked and not changed:
            preserved_locked.append(z)
        elif locked:
            pinned = contract.zone_lock_mask.locked_values.get(z)
            if z in ("brace_topology", "web_topology"):
                if pinned is not None and _topology_lock_matches(pinned, _resolve_topology_zone_value(after_zones, z)):
                    preserved_locked.append(z)
            elif pinned == aval:
                preserved_locked.append(z)
        if changed:
            changed_zones.append(z)

    # Also ensure locked brace_topology/web_topology cross-matches appear in preserved_locked
    for z in contract.zone_lock_mask.locked_zones:
        if z in ("brace_topology", "web_topology") and z not in preserved_locked:
            expected = contract.zone_lock_mask.locked_values.get(
                z, _resolve_topology_zone_value(baseline_zones, z)
            )
            actual = _resolve_topology_zone_value(after_zones, z)
            if expected is not None and _topology_lock_matches(expected, actual):
                preserved_locked.append(z)

    for mk in sorted(set(baseline_mats.keys()) | set(after_mats.keys())):
        bval = baseline_mats.get(mk)
        aval = after_mats.get(mk)
        changed = (
            normalize_material_grade(bval) != normalize_material_grade(aval)
            if (bval is not None and aval is not None)
            else (bval != aval)
        )
        key = f"material:{mk}"
        mat_locked = contract.zone_lock_mask.is_locked(mk) or any(
            lz not in _GEOMETRY_ONLY_ZONES and _zones_overlap_m1(lz, mk)
            for lz in contract.zone_lock_mask.locked_zones
        )
        zone_diff[key] = {
            "before": bval,
            "after": aval,
            "locked": mat_locked,
            "changed": changed,
        }
        if changed and mk not in changed_zones:
            changed_zones.append(mk)

    # Constraint & obstacle margins on winner
    margins: list[dict[str, Any]] = []
    for ov in contract.constraint_overrides:
        actual = _resolve_metric_for_override(after_metrics, baseline_metrics, ov)
        passed = actual is not None and _compare(actual, ov.operator, ov.threshold)
        margin = _compute_margin(actual, ov.operator, ov.threshold) if actual is not None else -math.inf
        margins.append(
            {
                "metric": ov.metric,
                "operator": ov.operator,
                "threshold": ov.threshold,
                "actual": round(actual, 6) if actual is not None else None,
                "margin": margin if math.isfinite(margin) else None,
                "passed": passed,
                "unit": ov.unit,
                "is_hard": ov.is_hard,
            }
        )
    for obs in contract.temporary_obstacles:
        actual_clr = _lookup_obstacle_clearance(winner, obs)
        req = obs.required_clearance_mm
        passed = actual_clr is not None and actual_clr + 1e-9 >= req
        margin = round(actual_clr - req, 4) if actual_clr is not None else None
        margins.append(
            {
                "metric": f"obstacle_clearance:{obs.zone}",
                "operator": ">=",
                "threshold": req,
                "actual": round(actual_clr, 4) if actual_clr is not None else None,
                "margin": margin,
                "passed": passed,
                "unit": "mm",
                "is_hard": True,
            }
        )

    audit_rationale = [
        f"Selected {winner_id} ({len(compliant)}/{len(candidates)} compliant) with composite_score={winner_scores['composite_score']:.4f}.",
        f"Preserved locked zones: {', '.join(preserved_locked) if preserved_locked else 'none'}.",
        f"Changed zones: {', '.join(changed_zones) if changed_zones else 'none'}.",
        (
            "Multi-objective weights: "
            + ", ".join(f"{ax}={contract.objective_weights[ax]:.2f}" for ax in OBJECTIVE_AXES)
            + "."
        ),
    ]
    if contract.zone_lock_mask.unlock_reasons:
        for z, reason in sorted(contract.zone_lock_mask.unlock_reasons.items()):
            audit_rationale.append(f"Authorized obstacle-backed unlock on {z}: {reason}")

    return seal_steering_diff_card(
        contract_id=contract.contract_id,
        contract_sha256=contract.contract_sha256,
        baseline_design_id=contract.baseline_design_id,
        selected_design_id=winner_id,
        decision_status=STATUS_READY,
        evaluated_candidate_count=len(candidates),
        compliant_candidate_count=len(compliant),
        rejected_candidate_reasons=rejected_reasons,
        ranked_candidate_ids=ranked_ids,
        before_metrics=baseline_metrics,
        after_metrics=after_metrics,
        metric_deltas=metric_deltas,
        metric_delta_pct=metric_delta_pct,
        preserved_locked_zones=tuple(preserved_locked),
        changed_zones=tuple(changed_zones),
        zone_diff=zone_diff,
        constraint_margins=tuple(margins),
        objective_weights=contract.objective_weights,
        objective_scores=winner_scores,
        conflicts=(),
        audit_rationale=tuple(audit_rationale),
    )


def run_steering_turn(
    instruction: str,
    *,
    session_id: str,
    baseline_design: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    turn_index: int = 1,
    previous_receipt: SteeringSessionReceipt | None = None,
    baseline_weights: Mapping[str, float] | None = None,
    explicit_weights: Mapping[str, float] | None = None,
    llm_parser: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> tuple[SteeringDeltaContract, SteeringDiffCard, SteeringSessionReceipt]:
    """End-to-end deterministic mid-iteration steering turn returning contract, diff card, and chained receipt."""
    contract = compile_steering_instruction(
        instruction,
        baseline_design=baseline_design,
        baseline_weights=baseline_weights,
        explicit_weights=explicit_weights,
        llm_parser=llm_parser,
    )
    diff_card = apply_steering_to_candidates(
        contract=contract,
        baseline_design=baseline_design,
        candidates=candidates,
    )
    receipt = seal_steering_session_receipt(
        session_id=session_id,
        contract=contract,
        diff_card=diff_card,
        turn_index=turn_index,
        previous_receipt=previous_receipt,
    )
    return contract, diff_card, receipt
