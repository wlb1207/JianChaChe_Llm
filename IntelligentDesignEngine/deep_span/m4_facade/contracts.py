"""Frozen JSON-serializable desktop/CLI contract DTOs for ``m4_facade``.

Designed for direct consumption by ``LlmWpfPrototype`` (C# desktop UI) via
JSON-over-stdio CLI in T4-WPF. Uses Python standard library only so importing
this module introduces zero heavy dependencies and zero COM/solver side effects.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any


ENGINEERING_RELEASE = False
FACADE_SCHEMA = "M4-FACADE-1"

OBJECTIVE_AXES: tuple[str, ...] = (
    "safety_margin",
    "stiffness_broadband",
    "clearance_coverage",
    "cost_fab",
    "mass",
)

VALID_NEGOTIATION_STATUSES: tuple[str, ...] = (
    "READY",
    "NEEDS_USER_DECISION",
    "PENDING_HUMAN_AUTHORIZATION",
)

VALID_EVOLUTION_BADGES: tuple[str, ...] = (
    "CALIBRATING",
    "EVOLVED_IN_DOMAIN",
    "ABSTAIN_OOD",
)

SUPPORTED_WEB_TOPOLOGIES: tuple[str, ...] = (
    "standard",
    "pratt",
    "warren",
    "x_brace",
    "k_brace",
)

SUPPORTED_FRAMING_MODES: tuple[str, ...] = (
    "uniform",
    "haunched_root",
    "fish_belly",
)

SUPPORTED_PORTAL_STAYS: tuple[str, ...] = (
    "none",
    "transverse_x",
    "longitudinal_z",
    "spatial_xz",
)

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _validate_sha256(value: str, label: str) -> None:
    _require(
        isinstance(value, str) and bool(_HEX64_RE.match(value)),
        f"invalid SHA-256 hex digest for {label}: {value!r}",
    )


def _to_plain(obj: Any) -> Any:
    """Recursively convert frozen DTOs, tuples, Paths, and mappings to JSON primitives."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _to_plain(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, Mapping):
        return {str(k): _to_plain(v) for k, v in obj.items()}
    if isinstance(obj, (tuple, list)):
        return [_to_plain(item) for item in obj]
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, bool) or obj is None or isinstance(obj, (str, int)):
        return obj
    if isinstance(obj, float):
        _require(math.isfinite(obj), "non-finite float in canonical JSON payload")
        return 0.0 if obj == 0.0 else obj
    if hasattr(obj, "tolist"):
        return _to_plain(obj.tolist())
    raise TypeError(f"Unsupported type for canonical JSON serialization: {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Return canonical sorted-key UTF-8 JSON with no NaN/Inf."""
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


@dataclass(frozen=True)
class FacadeDesignRequest:
    """Unified natural-language and/or structured cross-section design request.

    Objective weights are optional and cover all five multi-objective axes
    (``safety_margin``, ``stiffness_broadband``, ``clearance_coverage``,
    ``cost_fab``, ``mass``); minimum-mass-only is NEVER hardcoded.
    """

    prompt: str = ""
    turns: tuple[str, ...] = ()
    span_mm: float | None = None
    bottom_mm: float | None = None
    height_mm: float | None = None
    gauge_mm: float | None = None
    rails: int | None = None
    offset_mm: float | None = None
    barriers_mm: tuple[float, float] | None = None
    slope_pct: float | None = None
    rated_kn: float | None = None
    wind_pa: float | None = None
    objective_weights: dict[str, float] | None = None
    target_topology_families: tuple[str, ...] = ()
    brace_topology: str | None = None
    framing_mode: str | None = None
    portal_stays: str | None = None
    material_zones: dict[str, str] | None = None
    custom_angle_mode: bool = False
    arm_angle_deg: float | None = None
    interface_lock: bool = True
    contract_caps: dict[str, Any] | None = None
    design_id: str | None = None
    allow_live_solvers: bool = False
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must be False")
        _require(isinstance(self.prompt, str), "prompt must be a string")
        _require(isinstance(self.turns, tuple), "turns must be a tuple of strings")
        for turn in self.turns:
            _require(isinstance(turn, str), "every item in turns must be a string")
        _require(isinstance(self.allow_live_solvers, bool), "allow_live_solvers must be a bool")
        _require(isinstance(self.custom_angle_mode, bool), "custom_angle_mode must be a bool")
        _require(isinstance(self.interface_lock, bool), "interface_lock must be a bool")

        for name in ("span_mm", "bottom_mm", "height_mm", "gauge_mm", "rated_kn", "wind_pa"):
            val = getattr(self, name)
            if val is not None:
                _require(_is_finite_number(val) and float(val) > 0.0, f"{name} must be positive finite, got {val!r}")
        for name in ("offset_mm", "slope_pct", "arm_angle_deg"):
            val = getattr(self, name)
            if val is not None:
                _require(_is_finite_number(val), f"{name} must be finite, got {val!r}")
        if self.rails is not None:
            _require(
                isinstance(self.rails, int) and not isinstance(self.rails, bool) and 2 <= self.rails <= 4,
                f"rails must be integer in [2, 4], got {self.rails!r}",
            )
        if self.barriers_mm is not None:
            _require(
                len(self.barriers_mm) == 2
                and all(_is_finite_number(v) and float(v) >= 0.0 for v in self.barriers_mm),
                f"barriers_mm must be a 2-tuple of non-negative numbers, got {self.barriers_mm!r}",
            )
        if self.span_mm is not None and self.bottom_mm is not None:
            _require(
                float(self.span_mm) > float(self.bottom_mm),
                f"span_mm ({self.span_mm}) must exceed bottom_mm ({self.bottom_mm})",
            )
        if self.objective_weights is not None:
            _require(isinstance(self.objective_weights, Mapping), "objective_weights must be a mapping")
            extra = set(self.objective_weights) - set(OBJECTIVE_AXES)
            _require(not extra, f"unknown objective_weights axes: {sorted(extra)}")
            total = 0.0
            for axis, val in self.objective_weights.items():
                _require(
                    _is_finite_number(val) and float(val) >= 0.0,
                    f"invalid objective weight for {axis}: {val!r}",
                )
                total += float(val)
            _require(total > 0.0, "objective_weights must have positive sum")
        if self.material_zones is not None:
            _require(isinstance(self.material_zones, Mapping), "material_zones must be a mapping")
            for zone, grade in self.material_zones.items():
                _require(bool(str(zone).strip()) and bool(str(grade).strip()), "material_zones entries must be non-empty")
        if self.design_id is not None:
            _require(bool(str(self.design_id).strip()), "design_id must be non-empty when provided")

    def effective_turns(self) -> list[str]:
        """Return non-empty NLP turns derived from ``turns``, ``prompt``, or structured fields."""
        cleaned_turns = [t.strip() for t in self.turns if t and t.strip()]
        if cleaned_turns:
            return cleaned_turns
        if self.prompt.strip():
            return [self.prompt.strip()]

        # Synthesize a neutral structured brief when only numeric bridge fields were supplied.
        fragments: list[str] = ["单层定长桥梁检查车设计，兼顾结构安全裕度、宽频抗振刚度与通行净空"]
        if self.span_mm is not None:
            fragments.append(f"桥面宽{self.span_mm:g} mm")
        if self.height_mm is not None:
            fragments.append(f"梁高{self.height_mm:g} mm")
        if self.gauge_mm is not None:
            fragments.append(f"既有轨道中心距{self.gauge_mm:g} mm，按既有预埋件锁定不得移动")
        if self.rated_kn is not None:
            fragments.append(f"作业载荷{self.rated_kn:g} kN")
        if self.barriers_mm is not None and self.barriers_mm == (0.0, 0.0):
            fragments.append("两侧无声屏障")
        return ["，".join(fragments) + "。"]

    def structured_fields_dict(self) -> dict[str, Any]:
        """Return only the structured bridge cross-section fields."""
        return {
            "span_mm": self.span_mm,
            "bottom_mm": self.bottom_mm,
            "height_mm": self.height_mm,
            "gauge_mm": self.gauge_mm,
            "rails": self.rails,
            "offset_mm": self.offset_mm,
            "barriers_mm": list(self.barriers_mm) if self.barriers_mm is not None else None,
            "slope_pct": self.slope_pct,
            "rated_kn": self.rated_kn,
            "wind_pa": self.wind_pa,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> FacadeDesignRequest:
        """Deserialize a JSON dict (e.g. from WPF ``ProcessStartInfo``) into a validated DTO."""
        _require(isinstance(data, Mapping), "request payload must be a JSON object")

        raw_turns = data.get("turns", ())
        if isinstance(raw_turns, str):
            turns = (raw_turns,)
        elif raw_turns is None:
            turns = ()
        else:
            turns = tuple(str(x) for x in raw_turns)

        raw_barriers = data.get("barriers_mm")
        barriers: tuple[float, float] | None = None
        if raw_barriers is not None:
            _require(isinstance(raw_barriers, (list, tuple)) and len(raw_barriers) == 2, "barriers_mm must have 2 elements")
            barriers = (float(raw_barriers[0]), float(raw_barriers[1]))

        raw_families = data.get("target_topology_families", ())
        if isinstance(raw_families, str):
            families = (raw_families,)
        elif raw_families is None:
            families = ()
        else:
            families = tuple(str(x) for x in raw_families if str(x).strip())

        raw_weights = data.get("objective_weights")
        weights = (
            {str(k): float(v) for k, v in raw_weights.items()}
            if raw_weights is not None
            else None
        )

        raw_zones = data.get("material_zones")
        zones = (
            {str(k): str(v) for k, v in raw_zones.items()}
            if raw_zones is not None
            else None
        )

        raw_caps = data.get("contract_caps")
        caps = dict(raw_caps) if raw_caps is not None else None

        def _opt_float(key: str) -> float | None:
            val = data.get(key)
            return None if val is None else float(val)

        raw_rails = data.get("rails")
        rails = None if raw_rails is None else int(raw_rails)

        return cls(
            prompt=str(data.get("prompt", "") or ""),
            turns=turns,
            span_mm=_opt_float("span_mm"),
            bottom_mm=_opt_float("bottom_mm"),
            height_mm=_opt_float("height_mm"),
            gauge_mm=_opt_float("gauge_mm"),
            rails=rails,
            offset_mm=_opt_float("offset_mm"),
            barriers_mm=barriers,
            slope_pct=_opt_float("slope_pct"),
            rated_kn=_opt_float("rated_kn"),
            wind_pa=_opt_float("wind_pa"),
            objective_weights=weights,
            target_topology_families=families,
            brace_topology=None if data.get("brace_topology") is None else str(data["brace_topology"]),
            framing_mode=None if data.get("framing_mode") is None else str(data["framing_mode"]),
            portal_stays=None if data.get("portal_stays") is None else str(data["portal_stays"]),
            material_zones=zones,
            custom_angle_mode=bool(data.get("custom_angle_mode", False)),
            arm_angle_deg=_opt_float("arm_angle_deg"),
            interface_lock=bool(data.get("interface_lock", True)),
            contract_caps=caps,
            design_id=None if data.get("design_id") is None else str(data["design_id"]),
            allow_live_solvers=bool(data.get("allow_live_solvers", False)),
            engineering_release=bool(data.get("engineering_release", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class EvolutionEventItem:
    """Single schema-validated, zero-clash-verified active-learning evolution event."""

    event_id: str
    bridge_id: str
    topology_family: str
    trigger_reason: tuple[str, ...]
    sigma_before: float
    sigma_after: float
    mae_before: float
    mae_after: float
    p_safe_before: float
    p_safe_after: float
    status: str
    new_causal_memory_id: str
    zero_clash_verified: bool
    verified_physics_sha256: str | None = None
    error_scope: str = "assimilated point, not out-of-fold"
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must be False")
        _require(bool(self.event_id.strip()), "event_id must be non-empty")
        _require(bool(self.bridge_id.strip()), "bridge_id must be non-empty")
        _require(bool(self.topology_family.strip()), "topology_family must be non-empty")
        _require(len(self.trigger_reason) > 0, "trigger_reason must be non-empty")
        for name in ("sigma_before", "sigma_after", "mae_before", "mae_after"):
            val = getattr(self, name)
            _require(_is_finite_number(val) and float(val) >= 0.0, f"{name} must be finite >= 0")
        for name in ("p_safe_before", "p_safe_after"):
            val = getattr(self, name)
            _require(_is_finite_number(val) and 0.0 <= float(val) <= 1.0, f"{name} must be in [0, 1]")
        _require(self.status in VALID_EVOLUTION_BADGES, f"invalid evolution status badge: {self.status!r}")
        _require(bool(self.new_causal_memory_id.strip()), "new_causal_memory_id must be non-empty")
        _require(self.zero_clash_verified is True, "unverified or clashing event cannot enter EvolutionEventItem")
        if self.verified_physics_sha256 is not None:
            _validate_sha256(self.verified_physics_sha256, "verified_physics_sha256")

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class EvolutionPanelState:
    """Observable Active Learning UI panel view-model for WPF.

    Strictly preserves honest ``CALIBRATING`` vs ``EVOLVED_IN_DOMAIN`` vs
    ``ABSTAIN_OOD`` status badges without faking convergence when empty or
    calibrating, and isolates rejected unverified/clashing events.
    """

    overall_status: str
    total_ingested: int
    accepted_count: int
    rejected_count: int
    status_counts: dict[str, int]
    mean_sigma_before: float | None
    mean_sigma_after: float | None
    mean_sigma_reduction_pct: float | None
    mean_mae_before: float | None
    mean_mae_after: float | None
    mean_mae_reduction_pct: float | None
    latest_p_safe_before: float | None
    latest_p_safe_after: float | None
    topology_families_seen: tuple[str, ...]
    causal_memory_ids: tuple[str, ...]
    events: tuple[EvolutionEventItem, ...]
    rejected_events: tuple[dict[str, Any], ...]
    honesty_note: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must be False")
        _require(
            self.overall_status in VALID_EVOLUTION_BADGES,
            f"invalid overall_status badge: {self.overall_status!r}",
        )
        _require(
            self.total_ingested == self.accepted_count + self.rejected_count,
            "total_ingested must equal accepted_count + rejected_count",
        )
        _require(len(self.events) == self.accepted_count, "events length mismatch")
        _require(len(self.rejected_events) == self.rejected_count, "rejected_events length mismatch")
        _require(
            set(self.status_counts) == set(VALID_EVOLUTION_BADGES),
            "status_counts must contain all valid evolution badges",
        )
        if self.accepted_count == 0:
            _require(
                self.overall_status != "EVOLVED_IN_DOMAIN",
                "empty evolution panel cannot claim EVOLVED_IN_DOMAIN",
            )
        if self.overall_status == "EVOLVED_IN_DOMAIN":
            _require(
                self.status_counts["EVOLVED_IN_DOMAIN"] > 0,
                "EVOLVED_IN_DOMAIN overall_status requires at least one verified EVOLVED_IN_DOMAIN event",
            )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class CadSupportDomainVerdict:
    """Real compiler capability verdict replacing legacy WPF ``IsConcept`` blocker.

    Evaluates ``standard/pratt/warren/x_brace/k_brace``,
    ``uniform/haunched_root/fish_belly``, ``none/transverse_x/longitudinal_z/spatial_xz``
    stays, multi-material zones, and locked boarding interfaces against
    ``m4_cad_sw`` capabilities while honestly retaining
    ``requires_live_sw_readback=True`` until live SOLIDWORKS 2018 readback runs.
    """

    supported_by_sw_compiler: bool
    requires_live_sw_readback: bool
    structural_graph_sha256: str | None
    reason: str
    framing_mode: str
    web_topology: dict[str, str]
    portal_stays: str
    material_zones: dict[str, str]
    interface_lock: bool = True
    mock_readback_passed: bool | None = None
    replaces_legacy_is_concept: bool = True
    legacy_is_concept_would_have_blocked: bool = False
    unsupported_features: tuple[str, ...] = ()
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must be False")
        _require(isinstance(self.supported_by_sw_compiler, bool), "supported_by_sw_compiler must be bool")
        _require(isinstance(self.requires_live_sw_readback, bool), "requires_live_sw_readback must be bool")
        _require(bool(self.reason.strip()), "reason must be non-empty")
        if self.structural_graph_sha256 is not None:
            _validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        if self.supported_by_sw_compiler:
            _require(len(self.unsupported_features) == 0, "supported verdict cannot list unsupported_features")
        else:
            _require(len(self.unsupported_features) > 0, "unsupported verdict must explain unsupported_features")

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class FacadeDesignResponse:
    """Sealed full-chain response contract (``schema="M4-FACADE-1"``) for desktop/CLI callers."""

    schema: str
    design_id: str
    envelope_summary: dict[str, Any]
    objective_preferences: dict[str, Any]
    t1_gate_spec: dict[str, Any]
    negotiation_status: str
    ranked_candidates: tuple[dict[str, Any], ...]
    cad_support_verdict: CadSupportDomainVerdict
    sw_manifest_summary: dict[str, Any] | None
    evolution_panel: EvolutionPanelState
    lineage_receipt: dict[str, Any]
    vision_summary: dict[str, Any] | None
    submodel_readiness: dict[str, Any]
    structural_graph_sha256: str | None
    response_sha256: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.schema == FACADE_SCHEMA, f"schema must be {FACADE_SCHEMA!r}, got {self.schema!r}")
        _require(self.engineering_release is False, "engineering_release must be False")
        _require(bool(self.design_id.strip()), "design_id must be non-empty")
        _require(
            self.negotiation_status in VALID_NEGOTIATION_STATUSES,
            f"invalid negotiation_status: {self.negotiation_status!r}",
        )
        _validate_sha256(self.response_sha256, "response_sha256")
        if self.structural_graph_sha256 is not None:
            _validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        if self.cad_support_verdict.structural_graph_sha256 is not None and self.structural_graph_sha256 is not None:
            _require(
                self.cad_support_verdict.structural_graph_sha256 == self.structural_graph_sha256,
                "cad_support_verdict.structural_graph_sha256 disagrees with response.structural_graph_sha256",
            )
        if self.sw_manifest_summary is not None:
            _require(
                self.sw_manifest_summary.get("engineering_release") is False,
                "sw_manifest_summary.engineering_release must be False",
            )
            _require(
                self.sw_manifest_summary.get("structural_graph_sha256") == self.structural_graph_sha256,
                "sw_manifest_summary.structural_graph_sha256 disagrees with response.structural_graph_sha256",
            )
        _require(
            self.lineage_receipt.get("design_id") == self.design_id,
            "lineage_receipt.design_id disagrees with response.design_id",
        )
        _require(
            self.lineage_receipt.get("structural_graph_sha256") == self.structural_graph_sha256,
            "lineage_receipt.structural_graph_sha256 disagrees with response.structural_graph_sha256",
        )
        _require(
            self.lineage_receipt.get("engineering_release") is False,
            "lineage_receipt.engineering_release must be False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


def compute_response_sha256(payload: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 over a response payload excluding ``response_sha256`` and CLI ``status``."""
    stripped = {
        str(k): v
        for k, v in payload.items()
        if str(k) not in ("response_sha256", "status")
    }
    return canonical_sha256(stripped)


def verify_response_seal(response: FacadeDesignResponse | Mapping[str, Any]) -> bool:
    """Verify that a ``FacadeDesignResponse`` (or serialized dict) matches its ``response_sha256`` seal."""
    data = response.to_dict() if isinstance(response, FacadeDesignResponse) else dict(response)
    declared = data.get("response_sha256")
    if not isinstance(declared, str) or not _HEX64_RE.match(declared):
        return False
    return declared == compute_response_sha256(data)
