"""Frozen JSON-serializable contracts and SHA-256 sealing for ``l4_steering``.

Provides vendor-neutral, stdlib-only data contracts for mid-iteration
human-in-the-loop (HITL) engineering steering:
- Partial structural zone locks (``ZoneLockMask``)
- Dynamic hard/soft constraint overrides (``DynamicConstraintOverride``)
- Supply-chain stockout blacklists & material substitutions (``CatalogBlacklistEntry``)
- Temporary site obstacle clearances (``TemporaryObstacleSpec``)
- Pre-solver safety/lock conflict detection records (``SteeringConflict``)
- Sealed change-order contract (``SteeringDeltaContract``)
- Before/after candidate diff card (``SteeringDiffCard``)
- Chained immutable audit receipt (``SteeringSessionReceipt``)

Permanently enforces ``engineering_release=False`` across every artifact.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any


ENGINEERING_RELEASE: bool = False
STEERING_SCHEMA_VERSION: str = "L4-STEERING-1"
BROADBAND_ACCELERANCE_UNIT: str = "mm/s^2/N"

OBJECTIVE_AXES: tuple[str, ...] = (
    "safety_margin",
    "stiffness_broadband",
    "clearance",
    "cost_leadtime",
    "mass",
)

FACADE_OBJECTIVE_AXES: tuple[str, ...] = (
    "safety_margin",
    "stiffness_broadband",
    "clearance_coverage",
    "cost_fab",
    "mass",
)

CANONICAL_MATERIAL_GRADES: tuple[str, ...] = (
    "6082-T6",
    "6061-T6",
    "5052-H32",
    "304_SS",
    "Q235B",
    "Q355B",
    "Q420B",
    "Q460C",
    "Q690D",
)

MATERIAL_GRADE_ALIASES: dict[str, str] = {
    "6082-t6": "6082-T6",
    "6082_t6": "6082-T6",
    "6082t6": "6082-T6",
    "al6082_t6": "6082-T6",
    "al6082-t6": "6082-T6",
    "al6082t6": "6082-T6",
    "al6082": "6082-T6",
    "6082铝": "6082-T6",
    "6082 铝": "6082-T6",
    "6082铝合金": "6082-T6",
    "6082 aluminum": "6082-T6",
    "6082 aluminium": "6082-T6",
    "6061-t6": "6061-T6",
    "6061_t6": "6061-T6",
    "6061t6": "6061-T6",
    "al6061_t6": "6061-T6",
    "al6061-t6": "6061-T6",
    "al6061t6": "6061-T6",
    "al6061": "6061-T6",
    "6061铝": "6061-T6",
    "6061 铝": "6061-T6",
    "6061铝合金": "6061-T6",
    "6061 aluminum": "6061-T6",
    "6061 aluminium": "6061-T6",
    "5052-h32": "5052-H32",
    "5052_h32": "5052-H32",
    "5052h32": "5052-H32",
    "al5052_h32": "5052-H32",
    "al5052-h32": "5052-H32",
    "al5052h32": "5052-H32",
    "al5052": "5052-H32",
    "5052铝": "5052-H32",
    "5052 铝": "5052-H32",
    "5052铝合金": "5052-H32",
    "5052 aluminum": "5052-H32",
    "5052 aluminium": "5052-H32",
    "304_ss": "304_SS",
    "304-ss": "304_SS",
    "304ss": "304_SS",
    "ss304": "304_SS",
    "ss_304": "304_SS",
    "ss-304": "304_SS",
    "sus304": "304_SS",
    "sus_304": "304_SS",
    "sus-304": "304_SS",
    "304不锈钢": "304_SS",
    "304 不锈钢": "304_SS",
    "stainless 304": "304_SS",
    "304 stainless": "304_SS",
    "aisi304": "304_SS",
    "aisi 304": "304_SS",
    "q235b": "Q235B",
    "q235": "Q235B",
    "q355b": "Q355B",
    "q355d": "Q355B",
    "q355nh": "Q355B",
    "q355": "Q355B",
    "耐候钢": "Q355B",
    "q420b": "Q420B",
    "q420": "Q420B",
    "q460c": "Q460C",
    "q460": "Q460C",
    "q690d": "Q690D",
    "q690": "Q690D",
}

WEB_TOPOLOGY_ZONES: tuple[str, ...] = ("root", "mid", "outer")

WEB_TOPOLOGY_ALIASES: dict[str, str] = {
    "standard": "pratt",
    "pratt": "pratt",
    "warren": "warren",
    "x_brace": "x_brace",
    "x-brace": "x_brace",
    "xbrace": "x_brace",
    "k_brace": "k_brace",
    "k-brace": "k_brace",
    "kbrace": "k_brace",
}

M1_CANONICAL_ZONES: tuple[str, ...] = (
    "root_truss",
    "mid_truss",
    "outer_truss",
    "portal",
    "end_tower",
    "deck_walkway",
    "ballast_cradle",
)

STEERING_TO_M1_ZONE_MAP: dict[str, tuple[str, ...]] = {
    # Canonical M1 zones (identity)
    "root_truss": ("root_truss",),
    "mid_truss": ("mid_truss",),
    "outer_truss": ("outer_truss",),
    "portal": ("portal",),
    "end_tower": ("end_tower",),
    "deck_walkway": ("deck_walkway",),
    "ballast_cradle": ("ballast_cradle",),
    # 3-zone truss shorthands
    "root": ("root_truss",),
    "mid": ("mid_truss",),
    "outer": ("outer_truss",),
    # UI / l4_steering structural zones
    "outer_chord": ("root_truss", "mid_truss", "outer_truss"),
    "inner_chord": ("root_truss", "mid_truss", "outer_truss"),
    "web_bracing": ("root_truss", "mid_truss", "outer_truss"),
    "brace_topology": ("root_truss", "mid_truss", "outer_truss"),
    "web_topology": ("root_truss", "mid_truss", "outer_truss"),
    "framing_mode": ("root_truss", "mid_truss", "outer_truss"),
    "primary_truss": ("root_truss", "mid_truss", "outer_truss"),
    "main_truss": ("root_truss", "mid_truss", "outer_truss"),
    "cantilever_arm": ("outer_truss",),
    "cantilever": ("outer_truss",),
    "tower_column": ("end_tower",),
    "tower": ("end_tower",),
    "walkway_deck": ("deck_walkway",),
    "walkway": ("deck_walkway",),
    "portal_stays": ("portal",),
    "portal_frame": ("portal",),
    "bogie_wheelbase": ("portal",),
    "interface_lock": ("portal",),
    "ballast": ("ballast_cradle",),
    "counterweight": ("ballast_cradle",),
    "material_zones": M1_CANONICAL_ZONES,
}

_OVERRIDE_METRIC_ALIASES: dict[str, str] = {
    "broadband_peak_2pct": "broadband_acc_2pct",
    "broadband_acc_2pct": "broadband_acc_2pct",
    "broadband_peak_1pct": "broadband_acc_1pct",
    "broadband_acc_1pct": "broadband_acc_1pct",
    "peak_util": "strength_util",
    "strength_util": "strength_util",
    "stress_mpa": "max_stress_mpa",
    "max_stress_mpa": "max_stress_mpa",
    "lambda_cr": "buckling_lambda",
    "buckling_lambda": "buckling_lambda",
    "live_ratio": "deflection_ratio",
    "total_ratio": "deflection_ratio",
    "deflection_ratio": "deflection_ratio",
    "sweep_margin_mm": "min_clearance_mm",
    "deformed_clearance_mm": "min_clearance_mm",
    "min_clearance_mm": "min_clearance_mm",
    "cost_fab_index": "cost_fab_index",
    "cost_cny": "cost_cny",
    "mass_kg": "mass_kg",
    "mass_t": "mass_kg",
}

OBJECTIVE_AXIS_ALIASES: dict[str, str] = {
    "safety_margin": "safety_margin",
    "safety": "safety_margin",
    "stiffness_broadband": "stiffness_broadband",
    "stiffness": "stiffness_broadband",
    "broadband": "stiffness_broadband",
    "vibration": "stiffness_broadband",
    "clearance": "clearance",
    "clearance_coverage": "clearance",
    "envelope": "clearance",
    "cost_leadtime": "cost_leadtime",
    "cost_fab": "cost_leadtime",
    "cost": "cost_leadtime",
    "leadtime": "cost_leadtime",
    "mass": "mass",
    "weight": "mass",
}

# Balanced multi-objective engineering defaults; mass is explicitly secondary
# and NEVER silently hardcoded as the sole optimization objective.
DEFAULT_OBJECTIVE_WEIGHTS: dict[str, float] = {
    "safety_margin": 0.30,
    "stiffness_broadband": 0.30,
    "clearance": 0.20,
    "cost_leadtime": 0.15,
    "mass": 0.05,
}

STATUS_READY: str = "READY"
STATUS_NEEDS_USER_DECISION: str = "NEEDS_USER_DECISION"
STATUS_PENDING_AUTH: str = "PENDING_HUMAN_AUTHORIZATION"
STATUS_UNRECOGNIZED_CLAUSES: str = "UNRECOGNIZED_CLAUSES"

VALID_STEERING_STATUSES: tuple[str, ...] = (
    STATUS_READY,
    STATUS_NEEDS_USER_DECISION,
    STATUS_PENDING_AUTH,
    STATUS_UNRECOGNIZED_CLAUSES,
)

VALID_OPERATORS: tuple[str, ...] = ("<=", ">=", "<", ">", "==")

VALID_BLACKLIST_KINDS: tuple[str, ...] = ("section", "material", "profile_family")

VALID_CONFLICT_SEVERITIES: tuple[str, ...] = (
    "HARD_BLOCK",
    "AUTHORIZATION_REQUIRED",
    "DECISION_REQUIRED",
)

VALID_OBSTACLE_AXES: tuple[str, ...] = (
    "vertical",
    "lateral",
    "longitudinal",
    "radial",
)

SUPPORTED_STRUCTURAL_ZONES: tuple[str, ...] = (
    "framing_mode",
    "brace_topology",
    "web_topology",
    "portal_stays",
    "outer_chord",
    "inner_chord",
    "web_bracing",
    "tower_column",
    "walkway_deck",
    "cantilever_arm",
    "interface_lock",
    "material_zones",
    "bogie_wheelbase",
)

# Non-negotiable T1-R2 physical safety floors that mid-iteration steering
# cannot silently relax without formal human engineering authorization.
NON_NEGOTIABLE_FLOORS: dict[str, float] = {
    "broadband_acc_2pct_max": 6.0,
    "broadband_acc_1pct_max": 6.0,
    "strength_util_max": 0.90,
    "max_stress_mpa_max": 310.0,
    "buckling_lambda_min": 2.2,
    "deflection_ratio_max": 1.0,
    "min_clearance_mm_min": 0.0,
}

AUTHORITY_ROLE_SAFETY: str = "结构总工与项目技术复核负责人"
AUTHORITY_ROLE_INTERFACE: str = "设计总工与业主接口授权代表"
AUTHORITY_ROLE_ENGINEER: str = "主管结构设计工程师"

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_ZONE_TOKEN_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_finite_number(val: Any) -> bool:
    return (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(float(val))
    )


def _validate_sha256(value: str, label: str) -> None:
    _require(
        isinstance(value, str) and bool(_HEX64_RE.match(value)),
        f"invalid SHA-256 hex digest for {label}: {value!r}",
    )


def _to_plain(obj: Any) -> Any:
    """Recursively convert frozen dataclasses, mappings, and sequences to JSON primitives."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _to_plain(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, Mapping):
        return {str(k): _to_plain(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (tuple, list)):
        return [_to_plain(item) for item in obj]
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, bool) or obj is None or isinstance(obj, (str, int)):
        return obj
    if isinstance(obj, float):
        _require(math.isfinite(obj), "non-finite float in canonical JSON payload")
        return 0.0 if obj == 0.0 else round(obj, 10)
    if hasattr(obj, "tolist"):
        return _to_plain(obj.tolist())
    raise TypeError(f"Unsupported type for canonical JSON serialization: {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Return deterministic sorted-key UTF-8 JSON without NaN/Inf."""
    return json.dumps(
        _to_plain(obj),
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def canonical_bytes(obj: Any) -> bytes:
    """Return deterministic UTF-8 canonical JSON bytes."""
    return canonical_json(obj).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    """Return SHA-256 hex digest over canonical JSON encoding."""
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def normalize_objective_weights(
    raw_weights: Mapping[str, float] | None,
    *,
    fill_missing_from_default: bool = True,
) -> dict[str, float]:
    """Normalize a 5-axis preference weight mapping to sum strictly to 1.0.

    Accepts canonical L4 axis names as well as ``m4_facade`` aliases
    (``clearance_coverage`` -> ``clearance``, ``cost_fab`` -> ``cost_leadtime``).
    """
    if raw_weights is None:
        return dict(DEFAULT_OBJECTIVE_WEIGHTS)

    accum: dict[str, float] = (
        dict(DEFAULT_OBJECTIVE_WEIGHTS) if fill_missing_from_default else {k: 0.0 for k in OBJECTIVE_AXES}
    )
    provided_axes: set[str] = set()
    for raw_key, raw_val in raw_weights.items():
        key = OBJECTIVE_AXIS_ALIASES.get(str(raw_key).strip().lower())
        _require(key is not None, f"unknown objective axis: {raw_key!r}")
        _require(_is_finite_number(raw_val) and float(raw_val) >= 0.0, f"invalid weight for {raw_key}: {raw_val!r}")
        if key in provided_axes:
            accum[key] += float(raw_val)
        else:
            accum[key] = float(raw_val)
            provided_axes.add(key)

    total = sum(accum.values())
    _require(total > 0.0 and math.isfinite(total), "objective weights must have a positive finite sum")

    normalized = {axis: round(accum[axis] / total, 6) for axis in OBJECTIVE_AXES}
    residual = round(1.0 - sum(normalized.values()), 6)
    if abs(residual) > 0.0:
        # Apply minimal rounding residual deterministically to highest-weight axis.
        dominant = max(OBJECTIVE_AXES, key=lambda ax: (normalized[ax], ax))
        normalized[dominant] = round(normalized[dominant] + residual, 6)

    _require(abs(sum(normalized.values()) - 1.0) <= 1e-6, "normalized weights failed sum-to-1 invariant")
    return normalized


def to_facade_objective_weights(
    weights: Mapping[str, float],
    *,
    fill_missing_from_default: bool = True,
) -> dict[str, float]:
    """Project L4 steering weights onto Wave-2 ``m4_facade``/``t1_alignment`` canonical axis names."""
    norm = normalize_objective_weights(
        weights,
        fill_missing_from_default=fill_missing_from_default,
    )
    return {
        "safety_margin": norm["safety_margin"],
        "stiffness_broadband": norm["stiffness_broadband"],
        "clearance_coverage": norm["clearance"],
        "cost_fab": norm["cost_leadtime"],
        "mass": norm["mass"],
    }


def normalize_material_grade(raw: str) -> str:
    """Map material aliases (e.g. ``AL6082_T6``, ``6082铝``, ``SUS304``) to canonical ``MaterialRegistry`` tokens."""
    text = str(raw).strip()
    if not text:
        return text
    cleaned = re.sub(r"\s+", " ", text.lower())
    mapped = MATERIAL_GRADE_ALIASES.get(cleaned)
    if mapped is not None:
        return mapped
    compact = cleaned.replace(" ", "")
    mapped = MATERIAL_GRADE_ALIASES.get(compact)
    if mapped is not None:
        return mapped
    return text


def normalize_web_topology_token(token: str) -> str:
    """Normalize a web/brace topology token (mapping ``standard`` -> ``pratt``, ``x-brace`` -> ``x_brace``)."""
    cleaned = str(token).strip().lower()
    return WEB_TOPOLOGY_ALIASES.get(cleaned, cleaned)


def normalize_web_topology(raw: Any) -> dict[str, str] | str | None:
    """Normalize scalar ``brace_topology`` or 3-zone ``web_topology`` (dict or 3-sequence)."""
    if raw is None:
        return None
    if isinstance(raw, Mapping):
        zone_alias = {
            "root": "root",
            "root_truss": "root",
            "mid": "mid",
            "mid_truss": "mid",
            "outer": "outer",
            "outer_truss": "outer",
        }
        out: dict[str, str] = {}
        for k, v in raw.items():
            zk = zone_alias.get(str(k).strip().lower(), str(k).strip().lower())
            if v is not None and str(v).strip():
                out[zk] = normalize_web_topology_token(str(v))
        return out
    if isinstance(raw, (list, tuple)) and len(raw) == 3:
        return {
            z: normalize_web_topology_token(str(v))
            for z, v in zip(WEB_TOPOLOGY_ZONES, raw)
        }
    if isinstance(raw, str):
        stripped = raw.strip()
        return normalize_web_topology_token(stripped) if stripped else None
    return str(raw)


def map_steering_zones_to_m1_zones(
    zones: str | Mapping[str, Any] | tuple[str, ...] | list[str] | set[str] | frozenset[str],
    *,
    normalize_materials: bool = True,
    strict: bool = False,
) -> tuple[str, ...] | dict[str, Any]:
    """Translate UI/steering zone tokens or zone mappings to canonical M1 structural zones.

    Canonical M1 zones:
    ``("root_truss", "mid_truss", "outer_truss", "portal", "end_tower", "deck_walkway", "ballast_cradle")``.

    - Given a single zone ``str``, returns a ``tuple[str, ...]`` of canonical M1 zones.
    - Given a sequence/set of zone names, returns a deduplicated ``tuple[str, ...]`` of canonical M1 zones.
    - Given a ``Mapping`` (e.g. ``{"walkway_deck": "AL6082_T6", "tower_column": "Q355B"}``),
      returns a ``dict[str, Any]`` keyed strictly by canonical M1 zones, applying broader truss
      entries first and more specific / canonical M1 keys last so exact overrides win deterministically.
    """
    if isinstance(zones, str):
        key = zones.strip().lower()
        mapped = STEERING_TO_M1_ZONE_MAP.get(key)
        if mapped is None:
            if strict:
                raise ValueError(f"unknown steering zone: {zones!r}")
            return ()
        return mapped

    if isinstance(zones, Mapping):
        tiered: list[tuple[int, str, tuple[str, ...], Any]] = []
        for raw_key, raw_val in zones.items():
            key = str(raw_key).strip().lower()
            targets = STEERING_TO_M1_ZONE_MAP.get(key)
            if targets is None:
                if strict:
                    raise ValueError(f"unknown steering zone: {raw_key!r}")
                continue
            if len(targets) > 1:
                tier = 0
            elif key != targets[0]:
                tier = 1
            else:
                tier = 2
            val = normalize_material_grade(raw_val) if (normalize_materials and isinstance(raw_val, str)) else raw_val
            tiered.append((tier, key, targets, val))

        tiered.sort(key=lambda item: (item[0], item[1]))
        resolved: dict[str, Any] = {}
        for _, _, targets, val in tiered:
            for mz in targets:
                resolved[mz] = val
        return {mz: resolved[mz] for mz in M1_CANONICAL_ZONES if mz in resolved}

    items = sorted(zones) if isinstance(zones, (set, frozenset)) else list(zones)
    seen: list[str] = []
    for raw_zone in items:
        key = str(raw_zone).strip().lower()
        targets = STEERING_TO_M1_ZONE_MAP.get(key)
        if targets is None:
            if strict:
                raise ValueError(f"unknown steering zone: {raw_zone!r}")
            continue
        for mz in targets:
            if mz not in seen:
                seen.append(mz)
    return tuple(seen)


@dataclass(frozen=True)
class ZoneLockMask:
    """Partial structural zone lock mask enforced during mid-iteration steering."""

    locked_zones: tuple[str, ...] = ()
    locked_values: dict[str, Any] = field(default_factory=dict)
    unlocked_zones: tuple[str, ...] = ()
    unlock_reasons: dict[str, str] = field(default_factory=dict)
    source_quotes: tuple[str, ...] = ()
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        for zone in self.locked_zones:
            _require(
                isinstance(zone, str) and bool(_ZONE_TOKEN_RE.match(zone)),
                f"invalid locked zone token: {zone!r}",
            )
        for zone in self.unlocked_zones:
            _require(
                isinstance(zone, str) and bool(_ZONE_TOKEN_RE.match(zone)),
                f"invalid unlocked zone token: {zone!r}",
            )
        for key in self.locked_values:
            _require(
                isinstance(key, str) and bool(_ZONE_TOKEN_RE.match(key)),
                f"invalid locked_values key: {key!r}",
            )

    def is_locked(self, zone: str) -> bool:
        return zone in self.locked_zones

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class DynamicConstraintOverride:
    """Mid-iteration dynamic constraint override (hard or soft)."""

    metric: str
    operator: str
    threshold: float
    unit: str
    is_hard: bool = True
    damping_pct: float | None = None
    relative_to_baseline: bool = False
    source_quote: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        _require(isinstance(self.metric, str) and bool(self.metric.strip()), "metric must be non-empty")
        _require(self.operator in VALID_OPERATORS, f"unsupported operator: {self.operator!r}")
        _require(_is_finite_number(self.threshold), f"non-finite threshold: {self.threshold!r}")
        _require(isinstance(self.unit, str) and bool(self.unit.strip()), "unit must be non-empty")
        if self.damping_pct is not None:
            _require(
                _is_finite_number(self.damping_pct) and float(self.damping_pct) > 0.0,
                f"invalid damping_pct: {self.damping_pct!r}",
            )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class CatalogBlacklistEntry:
    """Supply-chain stockout blacklist or zone-scoped material/section substitution."""

    target_kind: str
    banned_code: str
    match_prefixes: tuple[str, ...] = ()
    affected_zones: tuple[str, ...] = ()
    preferred_substitutes: tuple[str, ...] = ()
    reason: str = "stockout"
    source_quote: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        _require(
            self.target_kind in VALID_BLACKLIST_KINDS,
            f"invalid target_kind: {self.target_kind!r}",
        )
        _require(
            isinstance(self.banned_code, str) and bool(self.banned_code.strip()),
            "banned_code must be non-empty",
        )
        for zone in self.affected_zones:
            _require(
                isinstance(zone, str) and bool(_ZONE_TOKEN_RE.match(zone)),
                f"invalid affected_zone token: {zone!r}",
            )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class TemporaryObstacleSpec:
    """Temporary or newly introduced site clearance obstacle."""

    obstacle_id: str
    zone: str
    side: str
    obstacle_type: str
    dimension_mm: float
    clearance_margin_mm: float = 50.0
    axis: str = "vertical"
    explicit_interface_override: bool = False
    source_quote: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        _require(isinstance(self.obstacle_id, str) and bool(self.obstacle_id.strip()), "obstacle_id required")
        _require(isinstance(self.zone, str) and bool(_ZONE_TOKEN_RE.match(self.zone)), f"invalid zone: {self.zone!r}")
        _require(
            _is_finite_number(self.dimension_mm) and float(self.dimension_mm) > 0.0,
            f"dimension_mm must be positive finite: {self.dimension_mm!r}",
        )
        _require(
            _is_finite_number(self.clearance_margin_mm) and float(self.clearance_margin_mm) >= 0.0,
            f"clearance_margin_mm must be non-negative finite: {self.clearance_margin_mm!r}",
        )
        _require(self.axis in VALID_OBSTACLE_AXES, f"invalid obstacle axis: {self.axis!r}")

    @property
    def required_clearance_mm(self) -> float:
        return round(float(self.dimension_mm) + float(self.clearance_margin_mm), 3)

    def to_dict(self) -> dict[str, Any]:
        data = _to_plain(self)
        data["required_clearance_mm"] = self.required_clearance_mm
        return data


@dataclass(frozen=True)
class SteeringConflict:
    """Pre-solver hard safety or lock contradiction requiring user/authority action."""

    conflict_id: str
    code: str
    severity: str
    escalation_status: str
    authority_role: str
    summary: str
    affected_zones: tuple[str, ...] = ()
    affected_metrics: tuple[str, ...] = ()
    compromise_options: tuple[dict[str, Any], ...] = ()
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        _require(isinstance(self.conflict_id, str) and bool(self.conflict_id.strip()), "conflict_id required")
        _require(isinstance(self.code, str) and bool(self.code.strip()), "code required")
        _require(
            self.severity in VALID_CONFLICT_SEVERITIES,
            f"invalid conflict severity: {self.severity!r}",
        )
        _require(
            self.escalation_status in (STATUS_NEEDS_USER_DECISION, STATUS_PENDING_AUTH),
            f"invalid escalation_status: {self.escalation_status!r}",
        )
        _require(len(self.compromise_options) >= 1, "every conflict must include at least one compromise option")

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class SteeringDeltaContract:
    """Sealed mid-iteration engineering steering contract."""

    contract_id: str
    raw_instruction: str
    baseline_design_id: str
    zone_lock_mask: ZoneLockMask
    constraint_overrides: tuple[DynamicConstraintOverride, ...]
    blacklist_entries: tuple[CatalogBlacklistEntry, ...]
    temporary_obstacles: tuple[TemporaryObstacleSpec, ...]
    objective_weights: dict[str, float]
    mass_explicitly_prioritized: bool
    conflicts: tuple[SteeringConflict, ...]
    decision_status: str
    parsed_directives: tuple[str, ...]
    contract_sha256: str
    unrecognized_clauses: tuple[str, ...] = ()
    has_unrecognized_clauses: bool = False
    warning_zh: str = ""
    schema_version: str = STEERING_SCHEMA_VERSION
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        _require(self.schema_version == STEERING_SCHEMA_VERSION, "unexpected schema_version")
        _require(isinstance(self.contract_id, str) and bool(self.contract_id.strip()), "contract_id required")
        _require(
            isinstance(self.baseline_design_id, str) and bool(self.baseline_design_id.strip()),
            "baseline_design_id required",
        )
        _require(
            set(self.objective_weights.keys()) in (set(OBJECTIVE_AXES), set(FACADE_OBJECTIVE_AXES)),
            "objective_weights must contain all 5 canonical axes (L4 or m4_facade)",
        )
        for axis, val in self.objective_weights.items():
            _require(_is_finite_number(val) and float(val) >= 0.0, f"invalid weight for {axis}: {val!r}")
        _require(
            abs(sum(float(v) for v in self.objective_weights.values()) - 1.0) <= 1e-6,
            "objective_weights must sum to 1.0",
        )
        _require(
            self.decision_status in VALID_STEERING_STATUSES,
            f"invalid decision_status: {self.decision_status!r}",
        )
        if self.conflicts:
            _require(
                self.decision_status != STATUS_READY,
                "contract with unresolved conflicts cannot have status READY",
            )
        _validate_sha256(self.contract_sha256, "contract_sha256")
        _require(len({o.obstacle_id for o in self.temporary_obstacles}) == len(self.temporary_obstacles),
                 "duplicate temporary obstacle ID")
        _require(self.has_unrecognized_clauses is bool(self.unrecognized_clauses),
                 "inconsistent unrecognized clause flag")

    def payload_for_hash(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "raw_instruction": self.raw_instruction,
            "baseline_design_id": self.baseline_design_id,
            "zone_lock_mask": self.zone_lock_mask.to_dict(),
            "constraint_overrides": [c.to_dict() for c in self.constraint_overrides],
            "blacklist_entries": [b.to_dict() for b in self.blacklist_entries],
            "temporary_obstacles": [o.to_dict() for o in self.temporary_obstacles],
            "objective_weights": dict(self.objective_weights),
            "mass_explicitly_prioritized": self.mass_explicitly_prioritized,
            "conflicts": [cf.to_dict() for cf in self.conflicts],
            "decision_status": self.decision_status,
            "parsed_directives": list(self.parsed_directives),
            "unrecognized_clauses": list(self.unrecognized_clauses),
            "has_unrecognized_clauses": self.has_unrecognized_clauses,
            "warning_zh": self.warning_zh,
            "engineering_release": self.engineering_release,
        }

    def verify_seal(self) -> bool:
        return (
            self.engineering_release is False
            and canonical_sha256(self.payload_for_hash()) == self.contract_sha256
        )

    def to_facade_request_patch(self) -> dict[str, Any]:
        """Build a Wave-2 ``m4_facade.contracts.FacadeDesignRequest``-compatible patch dict.

        All top-level keys strictly match ``FacadeDesignRequest`` fields:
        - ``objective_weights`` emits canonical ``m4_facade``/``t1_alignment`` 5-axis names summing to 1.0
        - ``material_zones`` translates UI/steering zones to canonical M1 zones with ``MaterialRegistry`` tokens
        - ``contract_caps`` aligns T1-R2 broadband accelerance units strictly to ``mm/s^2/N``
        - ``allow_live_solvers`` and ``engineering_release`` remain permanently ``False``
        """
        patch: dict[str, Any] = {
            "prompt": self.raw_instruction,
            "design_id": self.baseline_design_id,
            "objective_weights": to_facade_objective_weights(self.objective_weights),
            "allow_live_solvers": False,
            "engineering_release": False,
        }

        locked_vals = self.zone_lock_mask.locked_values
        framing = locked_vals.get("framing_mode")
        if isinstance(framing, str) and framing.strip():
            patch["framing_mode"] = framing.strip()

        stays = locked_vals.get("portal_stays")
        if isinstance(stays, str) and stays.strip():
            patch["portal_stays"] = stays.strip()

        web_lock = locked_vals.get("web_topology")
        brace_lock = locked_vals.get("brace_topology")
        topo_source = web_lock if web_lock is not None else brace_lock
        web_topology_cap: dict[str, str] | None = None
        if isinstance(topo_source, str) and topo_source.strip():
            patch["brace_topology"] = normalize_web_topology_token(topo_source)
        elif isinstance(topo_source, Mapping):
            norm_map = normalize_web_topology(topo_source)
            if isinstance(norm_map, dict) and norm_map:
                web_topology_cap = norm_map
                unique_vals = set(norm_map.values())
                if len(unique_vals) == 1:
                    patch["brace_topology"] = next(iter(unique_vals))

        has_unauth_unlock = any(c.code == "UNAUTHORIZED_INTERFACE_UNLOCK" for c in self.conflicts)
        if (
            "interface_lock" in self.zone_lock_mask.unlocked_zones
            and bool(self.zone_lock_mask.unlock_reasons.get("interface_lock", "").strip())
            and not has_unauth_unlock
        ):
            patch["interface_lock"] = False
        else:
            patch["interface_lock"] = True

        raw_mat_zones: dict[str, str] = {}
        if isinstance(locked_vals.get("material_zones"), Mapping):
            for zk, gv in locked_vals["material_zones"].items():
                if str(zk).strip() and str(gv).strip():
                    raw_mat_zones[str(zk)] = normalize_material_grade(str(gv))
        for entry in self.blacklist_entries:
            is_sub = entry.reason in ("material_substitution", "coastal_material_substitution")
            if entry.target_kind == "material" and is_sub and entry.preferred_substitutes:
                canon_grade = normalize_material_grade(entry.preferred_substitutes[0])
                targets = entry.affected_zones or M1_CANONICAL_ZONES
                for z in targets:
                    raw_mat_zones[z] = canon_grade
        if raw_mat_zones:
            m1_mats = map_steering_zones_to_m1_zones(raw_mat_zones, normalize_materials=True)
            if isinstance(m1_mats, dict) and m1_mats:
                patch["material_zones"] = m1_mats

        contract_caps: dict[str, Any] = {
            "steering_contract_id": self.contract_id,
            "steering_contract_sha256": self.contract_sha256,
            "steering_decision_status": self.decision_status,
        }
        if self.zone_lock_mask.locked_zones:
            contract_caps["locked_zones"] = list(self.zone_lock_mask.locked_zones)
            locked_m1 = map_steering_zones_to_m1_zones(self.zone_lock_mask.locked_zones)
            if locked_m1:
                contract_caps["locked_m1_zones"] = list(locked_m1)
        if web_topology_cap is not None:
            contract_caps["web_topology"] = web_topology_cap

        for ov in self.constraint_overrides:
            metric = _OVERRIDE_METRIC_ALIASES.get(ov.metric, ov.metric)
            thresh = float(ov.threshold)
            if ov.metric == "mass_t":
                thresh = round(thresh * 1000.0, 2)
            if metric == "broadband_acc_2pct" and ov.operator in ("<=", "<"):
                contract_caps["broadband_target_acc"] = min(
                    thresh, NON_NEGOTIABLE_FLOORS["broadband_acc_2pct_max"]
                )
                contract_caps["broadband_unit"] = BROADBAND_ACCELERANCE_UNIT
            elif metric == "broadband_acc_1pct" and ov.operator in ("<=", "<"):
                contract_caps["broadband_1pct_target_acc"] = min(
                    thresh, NON_NEGOTIABLE_FLOORS["broadband_acc_1pct_max"]
                )
                contract_caps["broadband_unit"] = BROADBAND_ACCELERANCE_UNIT
            elif metric == "mass_kg" and ov.operator in ("<=", "<"):
                contract_caps["mass_cap_kg"] = thresh
            elif metric == "strength_util" and ov.operator in ("<=", "<"):
                contract_caps["max_peak_util"] = min(
                    thresh, NON_NEGOTIABLE_FLOORS["strength_util_max"]
                )
            elif metric == "min_clearance_mm" and ov.operator in (">=", ">"):
                contract_caps["min_sweep_margin_mm"] = max(0.0, thresh)
            elif metric == "max_stress_mpa" and ov.operator in ("<=", "<"):
                contract_caps["max_stress_mpa"] = min(
                    thresh, NON_NEGOTIABLE_FLOORS["max_stress_mpa_max"]
                )
            elif metric == "buckling_lambda" and ov.operator in (">=", ">"):
                contract_caps["min_buckling_lambda"] = max(
                    thresh, NON_NEGOTIABLE_FLOORS["buckling_lambda_min"]
                )
            elif metric == "deflection_ratio" and ov.operator in ("<=", "<"):
                contract_caps["max_deflection_ratio"] = min(
                    thresh, NON_NEGOTIABLE_FLOORS["deflection_ratio_max"]
                )
            elif metric == "wheel_load_kn" and ov.operator in ("<=", "<"):
                contract_caps["max_wheel_load_kn"] = thresh
            elif metric == "cost_cny" and ov.operator in ("<=", "<"):
                contract_caps["max_cost_cny"] = thresh
            elif metric == "cost_fab_index" and ov.operator in ("<=", "<"):
                contract_caps["max_cost_fab_index"] = thresh
            elif metric == "cost_reduction_pct" and ov.operator in (">=", ">"):
                contract_caps["cost_reduction_pct_min"] = thresh
            elif metric == "leadtime_days" and ov.operator in ("<=", "<"):
                contract_caps["max_leadtime_days"] = thresh

        banned_codes = [
            e.banned_code
            for e in self.blacklist_entries
            if not e.banned_code.upper().startswith("NON_")
        ]
        if banned_codes:
            contract_caps["blacklisted_codes"] = banned_codes
        if self.temporary_obstacles:
            contract_caps["temporary_obstacles"] = [o.to_dict() for o in self.temporary_obstacles]

        patch["contract_caps"] = contract_caps
        return patch

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


def seal_steering_contract(
    *,
    raw_instruction: str,
    baseline_design_id: str,
    zone_lock_mask: ZoneLockMask,
    constraint_overrides: tuple[DynamicConstraintOverride, ...],
    blacklist_entries: tuple[CatalogBlacklistEntry, ...],
    temporary_obstacles: tuple[TemporaryObstacleSpec, ...],
    objective_weights: Mapping[str, float],
    mass_explicitly_prioritized: bool,
    conflicts: tuple[SteeringConflict, ...],
    decision_status: str,
    parsed_directives: tuple[str, ...],
    unrecognized_clauses: tuple[str, ...] = (),
) -> SteeringDeltaContract:
    """Create and SHA-256-seal a ``SteeringDeltaContract``."""
    norm_weights = normalize_objective_weights(objective_weights)
    warning = (("未识别到有效工程条款，已停止自动选型。"
                if decision_status == STATUS_UNRECOGNIZED_CLAUSES else "部分要求未纳入本次筛选。")
               + "请人工核对或补充可计算的指标和单位。" + "、".join(unrecognized_clauses)
               if unrecognized_clauses else "")
    payload = {
        "schema_version": STEERING_SCHEMA_VERSION,
        "raw_instruction": raw_instruction,
        "baseline_design_id": baseline_design_id,
        "zone_lock_mask": zone_lock_mask.to_dict(),
        "constraint_overrides": [c.to_dict() for c in constraint_overrides],
        "blacklist_entries": [b.to_dict() for b in blacklist_entries],
        "temporary_obstacles": [o.to_dict() for o in temporary_obstacles],
        "objective_weights": norm_weights,
        "mass_explicitly_prioritized": bool(mass_explicitly_prioritized),
        "conflicts": [cf.to_dict() for cf in conflicts],
        "decision_status": decision_status,
        "parsed_directives": list(parsed_directives),
        "unrecognized_clauses": list(unrecognized_clauses),
        "has_unrecognized_clauses": bool(unrecognized_clauses),
        "warning_zh": warning,
        "engineering_release": False,
    }
    digest = canonical_sha256(payload)
    return SteeringDeltaContract(
        contract_id=f"STEER-{digest[:12]}",
        raw_instruction=raw_instruction,
        baseline_design_id=baseline_design_id,
        zone_lock_mask=zone_lock_mask,
        constraint_overrides=constraint_overrides,
        blacklist_entries=blacklist_entries,
        temporary_obstacles=temporary_obstacles,
        objective_weights=norm_weights,
        mass_explicitly_prioritized=bool(mass_explicitly_prioritized),
        conflicts=conflicts,
        decision_status=decision_status,
        parsed_directives=parsed_directives,
        unrecognized_clauses=unrecognized_clauses,
        has_unrecognized_clauses=bool(unrecognized_clauses),
        warning_zh=warning,
        contract_sha256=digest,
        schema_version=STEERING_SCHEMA_VERSION,
        engineering_release=False,
    )


@dataclass(frozen=True)
class SteeringDiffCard:
    """Structured before-vs-after steering diff card for WPF UI and L4-C audit."""

    contract_id: str
    contract_sha256: str
    baseline_design_id: str
    selected_design_id: str | None
    decision_status: str
    evaluated_candidate_count: int
    compliant_candidate_count: int
    rejected_candidate_reasons: dict[str, tuple[str, ...]]
    ranked_candidate_ids: tuple[str, ...]
    before_metrics: dict[str, float]
    after_metrics: dict[str, float]
    metric_deltas: dict[str, float]
    metric_delta_pct: dict[str, float]
    preserved_locked_zones: tuple[str, ...]
    changed_zones: tuple[str, ...]
    zone_diff: dict[str, dict[str, Any]]
    constraint_margins: tuple[dict[str, Any], ...]
    objective_weights: dict[str, float]
    objective_scores: dict[str, float]
    conflicts: tuple[SteeringConflict, ...]
    audit_rationale: tuple[str, ...]
    diff_sha256: str
    schema_version: str = STEERING_SCHEMA_VERSION
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        _require(self.schema_version == STEERING_SCHEMA_VERSION, "unexpected schema_version")
        _require(self.decision_status in VALID_STEERING_STATUSES, f"invalid decision_status: {self.decision_status!r}")
        _require(self.evaluated_candidate_count >= 0, "evaluated_candidate_count must be >= 0")
        _require(
            0 <= self.compliant_candidate_count <= self.evaluated_candidate_count,
            "compliant_candidate_count out of bounds",
        )
        _validate_sha256(self.contract_sha256, "contract_sha256")
        _validate_sha256(self.diff_sha256, "diff_sha256")

    def payload_for_hash(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "contract_id": self.contract_id,
            "contract_sha256": self.contract_sha256,
            "baseline_design_id": self.baseline_design_id,
            "selected_design_id": self.selected_design_id,
            "decision_status": self.decision_status,
            "evaluated_candidate_count": self.evaluated_candidate_count,
            "compliant_candidate_count": self.compliant_candidate_count,
            "rejected_candidate_reasons": {
                k: list(v) for k, v in sorted(self.rejected_candidate_reasons.items())
            },
            "ranked_candidate_ids": list(self.ranked_candidate_ids),
            "before_metrics": dict(self.before_metrics),
            "after_metrics": dict(self.after_metrics),
            "metric_deltas": dict(self.metric_deltas),
            "metric_delta_pct": dict(self.metric_delta_pct),
            "preserved_locked_zones": list(self.preserved_locked_zones),
            "changed_zones": list(self.changed_zones),
            "zone_diff": _to_plain(self.zone_diff),
            "constraint_margins": _to_plain(self.constraint_margins),
            "objective_weights": dict(self.objective_weights),
            "objective_scores": dict(self.objective_scores),
            "conflicts": [c.to_dict() for c in self.conflicts],
            "audit_rationale": list(self.audit_rationale),
            "engineering_release": self.engineering_release,
        }

    def verify_seal(self) -> bool:
        return (
            self.engineering_release is False
            and canonical_sha256(self.payload_for_hash()) == self.diff_sha256
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


def seal_steering_diff_card(
    *,
    contract_id: str,
    contract_sha256: str,
    baseline_design_id: str,
    selected_design_id: str | None,
    decision_status: str,
    evaluated_candidate_count: int,
    compliant_candidate_count: int,
    rejected_candidate_reasons: Mapping[str, tuple[str, ...]],
    ranked_candidate_ids: tuple[str, ...],
    before_metrics: Mapping[str, float],
    after_metrics: Mapping[str, float],
    metric_deltas: Mapping[str, float],
    metric_delta_pct: Mapping[str, float],
    preserved_locked_zones: tuple[str, ...],
    changed_zones: tuple[str, ...],
    zone_diff: Mapping[str, dict[str, Any]],
    constraint_margins: tuple[dict[str, Any], ...],
    objective_weights: Mapping[str, float],
    objective_scores: Mapping[str, float],
    conflicts: tuple[SteeringConflict, ...],
    audit_rationale: tuple[str, ...],
) -> SteeringDiffCard:
    """Create and SHA-256-seal a ``SteeringDiffCard``."""
    norm_weights = normalize_objective_weights(objective_weights)
    rej_copy = {str(k): tuple(v) for k, v in sorted(rejected_candidate_reasons.items())}
    before_copy = {str(k): round(float(v), 6) for k, v in sorted(before_metrics.items())}
    after_copy = {str(k): round(float(v), 6) for k, v in sorted(after_metrics.items())}
    deltas_copy = {str(k): round(float(v), 6) for k, v in sorted(metric_deltas.items())}
    pct_copy = {str(k): round(float(v), 4) for k, v in sorted(metric_delta_pct.items())}
    scores_copy = {str(k): round(float(v), 6) for k, v in sorted(objective_scores.items())}
    zone_diff_copy = {str(k): dict(v) for k, v in sorted(zone_diff.items())}

    payload = {
        "schema_version": STEERING_SCHEMA_VERSION,
        "contract_id": contract_id,
        "contract_sha256": contract_sha256,
        "baseline_design_id": baseline_design_id,
        "selected_design_id": selected_design_id,
        "decision_status": decision_status,
        "evaluated_candidate_count": evaluated_candidate_count,
        "compliant_candidate_count": compliant_candidate_count,
        "rejected_candidate_reasons": {k: list(v) for k, v in rej_copy.items()},
        "ranked_candidate_ids": list(ranked_candidate_ids),
        "before_metrics": before_copy,
        "after_metrics": after_copy,
        "metric_deltas": deltas_copy,
        "metric_delta_pct": pct_copy,
        "preserved_locked_zones": list(preserved_locked_zones),
        "changed_zones": list(changed_zones),
        "zone_diff": _to_plain(zone_diff_copy),
        "constraint_margins": _to_plain(constraint_margins),
        "objective_weights": norm_weights,
        "objective_scores": scores_copy,
        "conflicts": [c.to_dict() for c in conflicts],
        "audit_rationale": list(audit_rationale),
        "engineering_release": False,
    }
    digest = canonical_sha256(payload)
    return SteeringDiffCard(
        contract_id=contract_id,
        contract_sha256=contract_sha256,
        baseline_design_id=baseline_design_id,
        selected_design_id=selected_design_id,
        decision_status=decision_status,
        evaluated_candidate_count=evaluated_candidate_count,
        compliant_candidate_count=compliant_candidate_count,
        rejected_candidate_reasons=rej_copy,
        ranked_candidate_ids=ranked_candidate_ids,
        before_metrics=before_copy,
        after_metrics=after_copy,
        metric_deltas=deltas_copy,
        metric_delta_pct=pct_copy,
        preserved_locked_zones=preserved_locked_zones,
        changed_zones=changed_zones,
        zone_diff=zone_diff_copy,
        constraint_margins=constraint_margins,
        objective_weights=norm_weights,
        objective_scores=scores_copy,
        conflicts=conflicts,
        audit_rationale=audit_rationale,
        diff_sha256=digest,
        schema_version=STEERING_SCHEMA_VERSION,
        engineering_release=False,
    )


@dataclass(frozen=True)
class SteeringSessionReceipt:
    """Tamper-evident chained receipt for a mid-iteration steering turn."""

    session_id: str
    turn_index: int
    previous_receipt_sha256: str | None
    baseline_design_id: str
    contract_id: str
    contract_sha256: str
    diff_sha256: str
    selected_design_id: str | None
    decision_status: str
    conflict_count: int
    receipt_sha256: str
    schema_version: str = STEERING_SCHEMA_VERSION
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must permanently be False")
        _require(self.schema_version == STEERING_SCHEMA_VERSION, "unexpected schema_version")
        _require(isinstance(self.session_id, str) and bool(self.session_id.strip()), "session_id required")
        _require(isinstance(self.turn_index, int) and self.turn_index >= 1, "turn_index must be >= 1")
        if self.turn_index == 1:
            _require(
                self.previous_receipt_sha256 is None,
                "turn 1 must have previous_receipt_sha256=None",
            )
        else:
            _require(
                self.previous_receipt_sha256 is not None,
                "turn > 1 must chain previous_receipt_sha256",
            )
            _validate_sha256(self.previous_receipt_sha256, "previous_receipt_sha256")
        _validate_sha256(self.contract_sha256, "contract_sha256")
        _validate_sha256(self.diff_sha256, "diff_sha256")
        _validate_sha256(self.receipt_sha256, "receipt_sha256")
        _require(self.decision_status in VALID_STEERING_STATUSES, f"invalid decision_status: {self.decision_status!r}")
        _require(self.conflict_count >= 0, "conflict_count must be >= 0")

    def payload_for_hash(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "session_id": self.session_id,
            "turn_index": self.turn_index,
            "previous_receipt_sha256": self.previous_receipt_sha256,
            "baseline_design_id": self.baseline_design_id,
            "contract_id": self.contract_id,
            "contract_sha256": self.contract_sha256,
            "diff_sha256": self.diff_sha256,
            "selected_design_id": self.selected_design_id,
            "decision_status": self.decision_status,
            "conflict_count": self.conflict_count,
            "engineering_release": self.engineering_release,
        }

    def verify_seal(self) -> bool:
        return (
            self.engineering_release is False
            and canonical_sha256(self.payload_for_hash()) == self.receipt_sha256
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


def seal_steering_session_receipt(
    *,
    session_id: str,
    contract: SteeringDeltaContract,
    diff_card: SteeringDiffCard,
    turn_index: int = 1,
    previous_receipt: SteeringSessionReceipt | None = None,
) -> SteeringSessionReceipt:
    """Create and SHA-256-seal a chained ``SteeringSessionReceipt``."""
    _require(contract.contract_sha256 == diff_card.contract_sha256, "contract/diff SHA-256 mismatch")
    prev_sha = previous_receipt.receipt_sha256 if previous_receipt is not None else None
    if previous_receipt is not None:
        _require(
            turn_index == previous_receipt.turn_index + 1,
            f"expected turn_index={previous_receipt.turn_index + 1}, got {turn_index}",
        )
    payload = {
        "schema_version": STEERING_SCHEMA_VERSION,
        "session_id": session_id,
        "turn_index": turn_index,
        "previous_receipt_sha256": prev_sha,
        "baseline_design_id": contract.baseline_design_id,
        "contract_id": contract.contract_id,
        "contract_sha256": contract.contract_sha256,
        "diff_sha256": diff_card.diff_sha256,
        "selected_design_id": diff_card.selected_design_id,
        "decision_status": diff_card.decision_status,
        "conflict_count": len(diff_card.conflicts),
        "engineering_release": False,
    }
    digest = canonical_sha256(payload)
    return SteeringSessionReceipt(
        session_id=session_id,
        turn_index=turn_index,
        previous_receipt_sha256=prev_sha,
        baseline_design_id=contract.baseline_design_id,
        contract_id=contract.contract_id,
        contract_sha256=contract.contract_sha256,
        diff_sha256=diff_card.diff_sha256,
        selected_design_id=diff_card.selected_design_id,
        decision_status=diff_card.decision_status,
        conflict_count=len(diff_card.conflicts),
        receipt_sha256=digest,
        schema_version=STEERING_SCHEMA_VERSION,
        engineering_release=False,
    )
