"""Frozen JSON-serializable schemas and canonical SHA-256 sealing for L4 causal skill learning.

All schemas permanently enforce ``engineering_release = False``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any, Mapping, Sequence

ENGINEERING_RELEASE: bool = False


def enforce_non_release(value: bool, context: str = "schema") -> None:
    """Reject any attempt to mark an L4 research artifact as engineering_release=True."""
    if value is not False:
        raise ValueError(
            f"Permanent safety invariant violated in {context}: "
            f"engineering_release must be False, got {value!r}."
        )


def _require_finite(value: float, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric, got bool.")
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"{name} must be finite, got {value!r}.")
    return 0.0 if fval == 0.0 else fval


def _require_non_negative(value: float, name: str) -> float:
    fval = _require_finite(value, name)
    if fval < 0.0:
        raise ValueError(f"{name} must be >= 0, got {value!r}.")
    return fval


def _require_positive(value: float, name: str) -> float:
    fval = _require_finite(value, name)
    if fval <= 0.0:
        raise ValueError(f"{name} must be > 0, got {value!r}.")
    return fval


def _require_non_empty_str(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}.")
    return value


def _freeze_float_mapping(mapping: Mapping[str, float], name: str) -> Mapping[str, float]:
    frozen: dict[str, float] = {}
    for key in sorted(mapping.keys()):
        k = _require_non_empty_str(str(key), f"{name} key")
        frozen[k] = _require_finite(mapping[key], f"{name}[{k!r}]")
    return MappingProxyType(frozen)


def _freeze_str_mapping(mapping: Mapping[str, str], name: str) -> Mapping[str, str]:
    frozen: dict[str, str] = {}
    for key in sorted(mapping.keys()):
        k = _require_non_empty_str(str(key), f"{name} key")
        v = str(mapping[key])
        frozen[k] = v
    return MappingProxyType(frozen)


def _freeze_any_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        if "engineering_release" in value:
            enforce_non_release(value["engineering_release"], "nested payload")
        return MappingProxyType({str(k): _freeze_any_value(value[k]) for k in sorted(value.keys(), key=str)})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_any_value(v) for v in value)
    if isinstance(value, float):
        return _require_finite(value, "value")
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    if hasattr(value, "item") and callable(value.item):
        return _freeze_any_value(value.item())
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _freeze_any_value(value.to_dict())
    raise TypeError(f"Unsupported non-JSON-serializable value type: {type(value).__name__}")


def canonical_normalize(obj: Any) -> Any:
    """Convert dataclasses, frozen mappings, tuples, and NumPy scalars to canonical JSON primitives."""
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, int):
        return int(obj)
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float cannot be canonically serialized: {obj!r}")
        return 0.0 if obj == 0.0 else float(obj)
    if isinstance(obj, str):
        return obj
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        return canonical_normalize(obj.to_dict())
    if isinstance(obj, Mapping):
        return {str(k): canonical_normalize(obj[k]) for k in sorted(obj.keys(), key=str)}
    if isinstance(obj, (list, tuple)):
        return [canonical_normalize(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        items = [canonical_normalize(v) for v in obj]
        return sorted(items, key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":")))
    if hasattr(obj, "tolist") and callable(obj.tolist):
        return canonical_normalize(obj.tolist())
    if hasattr(obj, "item") and callable(obj.item):
        return canonical_normalize(obj.item())
    raise TypeError(f"Cannot canonically normalize object of type {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Return deterministic compact UTF-8 JSON string (sorted keys, no NaN/Inf)."""
    return json.dumps(
        canonical_normalize(obj),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_bytes(obj: Any) -> bytes:
    """Return UTF-8 bytes of canonical JSON serialization."""
    return canonical_json(obj).encode("utf-8")


def sha256_canonical(obj: Any) -> str:
    """Return lowercase 64-hex SHA-256 digest of canonical JSON representation."""
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def sha256_file(path: str | Path) -> str:
    """Compute SHA-256 hex digest of a file on disk."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found for SHA-256 hashing: {p}")
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class BridgeRegimeFingerprint:
    """Dimensionless physical regime fingerprint of a bridge cross-section & span."""

    span_to_depth_ratio: float
    rail_count: int
    asymmetry_ratio: float
    barrier_height_ratio: float
    slope_pct: float
    material_regime: str
    section_kind: str
    bridge_id: str = ""
    wind_exposure_ratio: float = 0.0
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "BridgeRegimeFingerprint")
        object.__setattr__(self, "span_to_depth_ratio", _require_positive(self.span_to_depth_ratio, "span_to_depth_ratio"))
        if not isinstance(self.rail_count, int) or isinstance(self.rail_count, bool) or self.rail_count < 1:
            raise ValueError(f"rail_count must be an int >= 1, got {self.rail_count!r}.")
        object.__setattr__(self, "asymmetry_ratio", _require_finite(self.asymmetry_ratio, "asymmetry_ratio"))
        object.__setattr__(self, "barrier_height_ratio", _require_non_negative(self.barrier_height_ratio, "barrier_height_ratio"))
        object.__setattr__(self, "slope_pct", _require_finite(self.slope_pct, "slope_pct"))
        object.__setattr__(self, "material_regime", _require_non_empty_str(self.material_regime, "material_regime"))
        object.__setattr__(self, "section_kind", _require_non_empty_str(self.section_kind, "section_kind"))
        object.__setattr__(self, "bridge_id", str(self.bridge_id))
        object.__setattr__(self, "wind_exposure_ratio", _require_non_negative(self.wind_exposure_ratio, "wind_exposure_ratio"))

    def regime_cluster_id(self) -> str:
        """Deterministic coarse physical regime cluster identifier."""
        slender = (
            "compact"
            if self.span_to_depth_ratio < 7.0
            else ("medium" if self.span_to_depth_ratio < 10.0 else "slender")
        )
        rail_bucket = f"r{self.rail_count}" if self.rail_count <= 4 else "r5plus"
        asym_bucket = "asym" if abs(self.asymmetry_ratio) >= 0.05 else "sym"
        barrier_bucket = "tall_barrier" if self.barrier_height_ratio >= 0.35 else "low_barrier"
        return f"{self.material_regime}|{self.section_kind}|{slender}|{rail_bucket}|{asym_bucket}|{barrier_bucket}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "bridge_id": self.bridge_id,
            "span_to_depth_ratio": self.span_to_depth_ratio,
            "rail_count": self.rail_count,
            "asymmetry_ratio": self.asymmetry_ratio,
            "barrier_height_ratio": self.barrier_height_ratio,
            "slope_pct": self.slope_pct,
            "material_regime": self.material_regime,
            "section_kind": self.section_kind,
            "wind_exposure_ratio": self.wind_exposure_ratio,
            "regime_cluster": self.regime_cluster_id(),
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class FailureDiagnosisVector:
    """Timoshenko modal-strain-energy (MSE) and governing physical failure diagnosis vector."""

    dominant_failure_mode: str
    broadband_z_ratio: float
    broadband_y_ratio: float
    governing_freq_hz: float
    mse_subsystem_weights: Mapping[str, float]
    clash_pair: str = "none"
    buckling_ratio: float = 0.0
    uq_fragility: float = 0.0
    stress_ratio: float = 0.0
    deflection_ratio: float = 0.0
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "FailureDiagnosisVector")
        object.__setattr__(self, "dominant_failure_mode", _require_non_empty_str(self.dominant_failure_mode, "dominant_failure_mode"))
        object.__setattr__(self, "broadband_z_ratio", _require_non_negative(self.broadband_z_ratio, "broadband_z_ratio"))
        object.__setattr__(self, "broadband_y_ratio", _require_non_negative(self.broadband_y_ratio, "broadband_y_ratio"))
        object.__setattr__(self, "governing_freq_hz", _require_positive(self.governing_freq_hz, "governing_freq_hz"))
        object.__setattr__(self, "buckling_ratio", _require_non_negative(self.buckling_ratio, "buckling_ratio"))
        uq = _require_non_negative(self.uq_fragility, "uq_fragility")
        if uq > 1.0:
            raise ValueError(f"uq_fragility must be in [0.0, 1.0], got {uq!r}.")
        object.__setattr__(self, "uq_fragility", uq)
        object.__setattr__(self, "stress_ratio", _require_non_negative(self.stress_ratio, "stress_ratio"))
        object.__setattr__(self, "deflection_ratio", _require_non_negative(self.deflection_ratio, "deflection_ratio"))
        clash_str = str(self.clash_pair).strip() if self.clash_pair is not None else "none"
        object.__setattr__(self, "clash_pair", clash_str if clash_str else "none")
        if not isinstance(self.mse_subsystem_weights, Mapping) or not self.mse_subsystem_weights:
            raise ValueError("mse_subsystem_weights must be a non-empty mapping of subsystem -> non-negative weight.")
        raw_weights = {}
        total_w = 0.0
        for k in sorted(self.mse_subsystem_weights.keys()):
            ks = _require_non_empty_str(str(k), "mse subsystem key")
            w = _require_non_negative(self.mse_subsystem_weights[k], f"mse_subsystem_weights[{ks!r}]")
            raw_weights[ks] = w
            total_w += w
        if total_w <= 0.0:
            raise ValueError("mse_subsystem_weights must have positive sum.")
        # A second normalization after a JSON round trip can change a bit and
        # invalidate an otherwise identical signed experience record.
        norm_weights = (raw_weights if abs(total_w-1.) <= 1e-15 else
                        {k: v / total_w for k, v in raw_weights.items()})
        object.__setattr__(self, "mse_subsystem_weights", MappingProxyType(norm_weights))

    @property
    def has_clash(self) -> bool:
        return self.clash_pair.lower() not in ("", "none", "null")

    @property
    def dominant_mse_subsystem(self) -> str:
        return max(self.mse_subsystem_weights.items(), key=lambda kv: (kv[1], kv[0]))[0]

    def governing_violation_score(self) -> float:
        """Composite physical violation severity (0.0 means all monitored constraints satisfied with zero clash)."""
        excesses = (
            max(0.0, self.broadband_z_ratio - 1.0),
            max(0.0, self.broadband_y_ratio - 1.0),
            max(0.0, self.buckling_ratio - 1.0),
            max(0.0, self.stress_ratio - 1.0),
            max(0.0, self.deflection_ratio - 1.0),
        )
        peak_excess = max(excesses)
        sum_excess = sum(excesses)
        clash_penalty = 1.0 if self.has_clash else 0.0
        return float(peak_excess + 0.35 * sum_excess + 0.50 * self.uq_fragility + clash_penalty)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dominant_failure_mode": self.dominant_failure_mode,
            "broadband_z_ratio": self.broadband_z_ratio,
            "broadband_y_ratio": self.broadband_y_ratio,
            "governing_freq_hz": self.governing_freq_hz,
            "mse_subsystem_weights": dict(self.mse_subsystem_weights),
            "clash_pair": self.clash_pair,
            "buckling_ratio": self.buckling_ratio,
            "uq_fragility": self.uq_fragility,
            "stress_ratio": self.stress_ratio,
            "deflection_ratio": self.deflection_ratio,
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class AntiPatternBoundary:
    """Explicit negative-transfer exclusion and tapered penalty zone around a failed transfer."""

    boundary_id: str
    skill_id: str
    regime_cluster: str
    center_regime: BridgeRegimeFingerprint
    center_diagnosis: FailureDiagnosisVector
    exclusion_radius: float
    penalty_radius: float
    failure_reason: str
    observed_violation_delta: float
    induced_clash: bool
    source_bridge_id: str
    arrival_index: int
    severity: float
    engineering_release: bool = False
    mechanism_action_class: str = ""
    target_regime: str = ""
    source_physics_sha256: str = ""
    source_operators_sha256: str = ""

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "AntiPatternBoundary")
        object.__setattr__(self, "boundary_id", _require_non_empty_str(self.boundary_id, "boundary_id"))
        object.__setattr__(self, "skill_id", _require_non_empty_str(self.skill_id, "skill_id"))
        object.__setattr__(self, "regime_cluster", _require_non_empty_str(self.regime_cluster, "regime_cluster"))
        if not isinstance(self.center_regime, BridgeRegimeFingerprint):
            raise TypeError("center_regime must be a BridgeRegimeFingerprint.")
        if not isinstance(self.center_diagnosis, FailureDiagnosisVector):
            raise TypeError("center_diagnosis must be a FailureDiagnosisVector.")
        excl = _require_positive(self.exclusion_radius, "exclusion_radius")
        pen = _require_positive(self.penalty_radius, "penalty_radius")
        if pen < excl:
            raise ValueError(f"penalty_radius ({pen}) must be >= exclusion_radius ({excl}).")
        object.__setattr__(self, "exclusion_radius", excl)
        object.__setattr__(self, "penalty_radius", pen)
        object.__setattr__(self, "failure_reason", _require_non_empty_str(self.failure_reason, "failure_reason"))
        object.__setattr__(self, "observed_violation_delta", _require_finite(self.observed_violation_delta, "observed_violation_delta"))
        object.__setattr__(self, "induced_clash", bool(self.induced_clash))
        object.__setattr__(self, "source_bridge_id", _require_non_empty_str(self.source_bridge_id, "source_bridge_id"))
        if not isinstance(self.arrival_index, int) or isinstance(self.arrival_index, bool) or self.arrival_index < 0:
            raise ValueError(f"arrival_index must be an int >= 0, got {self.arrival_index!r}.")
        sev = _require_positive(self.severity, "severity")
        object.__setattr__(self, "severity", min(1.0, sev))
        if self.mechanism_action_class:
            _action_name(self.mechanism_action_class)
            _require_non_empty_str(self.target_regime, "target_regime")
            _require_digest(self.source_physics_sha256)
            _require_digest(self.source_operators_sha256)

    def to_dict(self) -> dict[str, Any]:
        return {
            "boundary_id": self.boundary_id,
            "skill_id": self.skill_id,
            "regime_cluster": self.regime_cluster,
            "center_regime": self.center_regime.to_dict(),
            "center_diagnosis": self.center_diagnosis.to_dict(),
            "exclusion_radius": self.exclusion_radius,
            "penalty_radius": self.penalty_radius,
            "failure_reason": self.failure_reason,
            "observed_violation_delta": self.observed_violation_delta,
            "induced_clash": self.induced_clash,
            "source_bridge_id": self.source_bridge_id,
            "arrival_index": self.arrival_index,
            "severity": self.severity,
            "mechanism_action_class": self.mechanism_action_class,
            "target_regime": self.target_regime,
            "source_physics_sha256": self.source_physics_sha256,
            "source_operators_sha256": self.source_operators_sha256,
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


REGIME_BOUND_FIELDS = frozenset(("span_to_depth_ratio", "rail_count", "asymmetry_ratio",
                                 "barrier_height_ratio", "slope_pct", "wind_exposure_ratio"))


def _require_digest(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise ValueError("expected a lowercase SHA-256 digest")


def _action_name(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z]+(?:_[a-z]+)*", value):
        raise ValueError("mechanism and parameter names must be physical identifiers without sizes")
    return value


def _ratios(mapping: Mapping[str, float]) -> Mapping[str, float]:
    """Dimensionless multipliers. An empty map means the direction alone was verified."""
    return MappingProxyType({_action_name(k): _require_positive(v, k) for k, v in sorted(mapping.items())})


def _bounds(mapping: Mapping[str, tuple[float, float]]) -> Mapping[str, tuple[float, float]]:
    bounds = {}
    for k in sorted(mapping):
        if k not in REGIME_BOUND_FIELDS:
            raise ValueError(f"Unknown regime bound {k!r}")
        lo, hi = mapping[k]
        lo, hi = _require_finite(lo, k), _require_finite(hi, k)
        if lo > hi:
            raise ValueError(f"Invalid regime bound for {k!r}: {lo} > {hi}.")
        bounds[k] = (lo, hi)
    return MappingProxyType(bounds)


@dataclass(frozen=True)
class CausalSkillCard:
    """Structured physics-failure-mode causal skill card (no unstructured prose)."""

    skill_id: str
    source_bridge_id: str
    arrival_index: int
    regime_fingerprint: BridgeRegimeFingerprint
    regime_cluster: str
    failure_diagnosis: FailureDiagnosisVector
    operator_sequence: tuple[str, ...]
    expected_delta_vector: Mapping[str, float]
    mechanism_signature: Mapping[str, Any]
    verified_zero_clash: bool
    source_physics_sha256: str
    is_placebo: bool = False
    placebo_source_skill_id: str = ""
    applicable_regime_bounds: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    engineering_release: bool = False
    target_regime: str = ""
    mechanism_action_class: str = "review_load_path"
    parameter_ratios: Mapping[str, float] = field(default_factory=dict)
    source_passed: bool = True
    solver_converged: bool = True
    after_violation: float | None = None

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "CausalSkillCard")
        object.__setattr__(self, "skill_id", _require_non_empty_str(self.skill_id, "skill_id"))
        object.__setattr__(self, "source_bridge_id", _require_non_empty_str(self.source_bridge_id, "source_bridge_id"))
        if not isinstance(self.arrival_index, int) or isinstance(self.arrival_index, bool) or self.arrival_index < 0:
            raise ValueError(f"arrival_index must be an int >= 0, got {self.arrival_index!r}.")
        if not isinstance(self.regime_fingerprint, BridgeRegimeFingerprint):
            raise TypeError("regime_fingerprint must be a BridgeRegimeFingerprint.")
        if not isinstance(self.failure_diagnosis, FailureDiagnosisVector):
            raise TypeError("failure_diagnosis must be a FailureDiagnosisVector.")
        object.__setattr__(self, "regime_cluster", _require_non_empty_str(self.regime_cluster, "regime_cluster"))
        ops = tuple(_require_non_empty_str(str(op), "operator") for op in self.operator_sequence)
        if not ops:
            raise ValueError("operator_sequence must contain at least one structured operator.")
        object.__setattr__(self, "operator_sequence", ops)
        if not isinstance(self.expected_delta_vector, Mapping) or not self.expected_delta_vector:
            raise ValueError("expected_delta_vector must be a non-empty mapping.")
        object.__setattr__(self, "expected_delta_vector", _freeze_float_mapping(self.expected_delta_vector, "expected_delta_vector"))
        if not isinstance(self.mechanism_signature, Mapping) or not self.mechanism_signature:
            raise ValueError("mechanism_signature must be a non-empty structured mapping.")
        object.__setattr__(self, "mechanism_signature", _freeze_any_value(self.mechanism_signature))
        if (self.source_passed is not True or self.solver_converged is not True
                or self.verified_zero_clash is not True or any(
                    self.mechanism_signature.get(k, True) is not True
                    for k in ("source_pass", "source_passed", "solver_converged", "verified_zero_clash"))):
            raise ValueError("positive skills require hard-gate success, convergence and verified_zero_clash")
        for residual in (self.after_violation, self.mechanism_signature.get("after_violation")):
            if residual is not None and _require_finite(residual, "after_violation") > 0:
                raise ValueError("positive skill cannot retain after_violation")
        _require_digest(self.source_physics_sha256)
        object.__setattr__(self, "target_regime", _require_non_empty_str(
            self.target_regime or self.failure_diagnosis.dominant_failure_mode, "target_regime"))
        _action_name(self.mechanism_action_class)
        object.__setattr__(self, "parameter_ratios", _ratios(self.parameter_ratios))
        object.__setattr__(self, "is_placebo", bool(self.is_placebo))
        object.__setattr__(self, "placebo_source_skill_id", str(self.placebo_source_skill_id))
        object.__setattr__(self, "applicable_regime_bounds", _bounds(self.applicable_regime_bounds))
        if not self.applies_to(self.regime_fingerprint):
            raise ValueError("applicable_regime_bounds exclude source fingerprint")

    def applies_to(self, fingerprint: BridgeRegimeFingerprint) -> bool:
        return all(lo-1e-12 <= getattr(fingerprint, name) <= hi+1e-12
                   for name, (lo, hi) in self.applicable_regime_bounds.items())

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "source_bridge_id": self.source_bridge_id,
            "arrival_index": self.arrival_index,
            "regime_fingerprint": self.regime_fingerprint.to_dict(),
            "regime_cluster": self.regime_cluster,
            "failure_diagnosis": self.failure_diagnosis.to_dict(),
            "operator_sequence": list(self.operator_sequence),
            "expected_delta_vector": dict(self.expected_delta_vector),
            "mechanism_signature": canonical_normalize(self.mechanism_signature),
            "verified_zero_clash": self.verified_zero_clash,
            "source_physics_sha256": self.source_physics_sha256,
            "source_passed": self.source_passed,
            "solver_converged": self.solver_converged,
            "after_violation": self.after_violation,
            "target_regime": self.target_regime,
            "mechanism_action_class": self.mechanism_action_class,
            "parameter_ratios": dict(self.parameter_ratios),
            "is_placebo": self.is_placebo,
            "placebo_source_skill_id": self.placebo_source_skill_id,
            "applicable_regime_bounds": {k: list(v) for k, v in self.applicable_regime_bounds.items()},
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class RetrievalRecommendation:
    """Structured Top-K causal skill retrieval output with mechanism rationale & credibility."""

    rank: int
    skill_id: str
    source_bridge_id: str
    regime_cluster: str
    dominant_failure_mode: str
    operator_sequence: tuple[str, ...]
    expected_delta_vector: Mapping[str, float]
    matched_mechanism: Mapping[str, Any]
    physical_similarity: float
    regime_distance: float
    diagnosis_cosine: float
    posterior_credibility: float
    credibility_alpha: float
    credibility_beta: float
    negative_transfer_penalty: float
    effective_score: float
    circuit_open: bool = False
    is_placebo: bool = False
    advisory_only: bool = True
    engineering_release: bool = False
    target_regime: str = ""
    mechanism_action_class: str = "review_load_path"
    applicable_regime_bounds: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    parameter_ratios: Mapping[str, float] = field(default_factory=dict)
    credible_interval_95: tuple[float, float] = (0., 1.)

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "RetrievalRecommendation")
        if not isinstance(self.rank, int) or isinstance(self.rank, bool) or self.rank < 1:
            raise ValueError(f"rank must be an int >= 1, got {self.rank!r}.")
        object.__setattr__(self, "skill_id", _require_non_empty_str(self.skill_id, "skill_id"))
        object.__setattr__(self, "source_bridge_id", _require_non_empty_str(self.source_bridge_id, "source_bridge_id"))
        object.__setattr__(self, "regime_cluster", _require_non_empty_str(self.regime_cluster, "regime_cluster"))
        object.__setattr__(self, "dominant_failure_mode", _require_non_empty_str(self.dominant_failure_mode, "dominant_failure_mode"))
        ops = tuple(_require_non_empty_str(str(op), "operator") for op in self.operator_sequence)
        if not ops:
            raise ValueError("operator_sequence must be non-empty.")
        object.__setattr__(self, "operator_sequence", ops)
        object.__setattr__(self, "expected_delta_vector", _freeze_float_mapping(self.expected_delta_vector, "expected_delta_vector"))
        object.__setattr__(self, "matched_mechanism", _freeze_any_value(self.matched_mechanism))
        object.__setattr__(self, "physical_similarity", _require_non_negative(self.physical_similarity, "physical_similarity"))
        object.__setattr__(self, "regime_distance", _require_non_negative(self.regime_distance, "regime_distance"))
        object.__setattr__(self, "diagnosis_cosine", _require_finite(self.diagnosis_cosine, "diagnosis_cosine"))
        cred = _require_non_negative(self.posterior_credibility, "posterior_credibility")
        if cred > 1.0:
            raise ValueError(f"posterior_credibility must be in [0, 1], got {cred!r}.")
        object.__setattr__(self, "posterior_credibility", cred)
        object.__setattr__(self, "credibility_alpha", _require_positive(self.credibility_alpha, "credibility_alpha"))
        object.__setattr__(self, "credibility_beta", _require_positive(self.credibility_beta, "credibility_beta"))
        pen = _require_non_negative(self.negative_transfer_penalty, "negative_transfer_penalty")
        if pen > 1.0:
            raise ValueError(f"negative_transfer_penalty must be in [0, 1], got {pen!r}.")
        object.__setattr__(self, "negative_transfer_penalty", pen)
        object.__setattr__(self, "effective_score", _require_finite(self.effective_score, "effective_score"))
        object.__setattr__(self, "circuit_open", bool(self.circuit_open))
        object.__setattr__(self, "is_placebo", bool(self.is_placebo))
        if self.advisory_only is not True:
            raise ValueError("causal recommendations must be advisory_only")
        object.__setattr__(self, "target_regime", self.target_regime or self.dominant_failure_mode)
        _action_name(self.mechanism_action_class)
        object.__setattr__(self, "applicable_regime_bounds", _bounds(self.applicable_regime_bounds))
        object.__setattr__(self, "parameter_ratios", _ratios(self.parameter_ratios))
        lo, hi = self.credible_interval_95
        if not 0. <= lo <= hi <= 1.:
            raise ValueError("invalid 95% credible interval")
        object.__setattr__(self, "credible_interval_95", (lo, hi))

    def instantiate(self, target_parameters: Mapping[str, float]) -> dict[str, float]:
        """Scale only target-local values. The caller must recheck geometry and all gates."""
        if self.circuit_open or self.is_placebo:
            raise ValueError("cannot instantiate a suppressed or placebo recommendation")
        return {k: _require_finite(_require_positive(target_parameters[k], k) * ratio, k)
                for k, ratio in self.parameter_ratios.items()}

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "skill_id": self.skill_id,
            "source_bridge_id": self.source_bridge_id,
            "regime_cluster": self.regime_cluster,
            "dominant_failure_mode": self.dominant_failure_mode,
            "operator_sequence": list(self.operator_sequence),
            "expected_delta_vector": dict(self.expected_delta_vector),
            "matched_mechanism": canonical_normalize(self.matched_mechanism),
            "physical_similarity": self.physical_similarity,
            "regime_distance": self.regime_distance,
            "diagnosis_cosine": self.diagnosis_cosine,
            "posterior_credibility": self.posterior_credibility,
            "credibility_alpha": self.credibility_alpha,
            "credibility_beta": self.credibility_beta,
            "negative_transfer_penalty": self.negative_transfer_penalty,
            "effective_score": self.effective_score,
            "circuit_open": self.circuit_open,
            "is_placebo": self.is_placebo,
            "advisory_only": self.advisory_only,
            "target_regime": self.target_regime,
            "mechanism_action_class": self.mechanism_action_class,
            "parameter_ratios": dict(self.parameter_ratios),
            "applicable_regime_bounds": {k: list(v) for k, v in self.applicable_regime_bounds.items()},
            "credible_interval_95": list(self.credible_interval_95),
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class TrialOutcomeRecord:
    """Single bridge-order-arm-seed trial outcome with cryptographic prefix provenance."""

    trial_id: str
    bridge_id: str
    order_id: str
    arrival_index: int
    arm_id: str
    backbone_id: str
    seed: int
    observed_prefix_bridge_ids: tuple[str, ...]
    prefix_digest_sha256: str
    solved: bool
    primary_metric: float
    metrics: Mapping[str, float]
    budget_used: int
    verified_zero_clash: bool
    continuation_script_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "TrialOutcomeRecord")
        object.__setattr__(self, "trial_id", _require_non_empty_str(self.trial_id, "trial_id"))
        object.__setattr__(self, "bridge_id", _require_non_empty_str(self.bridge_id, "bridge_id"))
        object.__setattr__(self, "order_id", _require_non_empty_str(self.order_id, "order_id"))
        if not isinstance(self.arrival_index, int) or isinstance(self.arrival_index, bool) or self.arrival_index < 0:
            raise ValueError(f"arrival_index must be int >= 0, got {self.arrival_index!r}.")
        object.__setattr__(self, "arm_id", _require_non_empty_str(self.arm_id, "arm_id"))
        object.__setattr__(self, "backbone_id", _require_non_empty_str(self.backbone_id, "backbone_id"))
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise ValueError(f"seed must be an int, got {self.seed!r}.")
        prefix_ids = tuple(_require_non_empty_str(str(b), "prefix bridge_id") for b in self.observed_prefix_bridge_ids)
        object.__setattr__(self, "observed_prefix_bridge_ids", prefix_ids)
        object.__setattr__(self, "prefix_digest_sha256", _require_non_empty_str(self.prefix_digest_sha256, "prefix_digest_sha256"))
        object.__setattr__(self, "solved", bool(self.solved))
        object.__setattr__(self, "primary_metric", _require_finite(self.primary_metric, "primary_metric"))
        merged_metrics = dict(self.metrics)
        merged_metrics.setdefault("primary_metric", self.primary_metric)
        merged_metrics.setdefault("solved", 1.0 if self.solved else 0.0)
        object.__setattr__(self, "metrics", _freeze_float_mapping(merged_metrics, "metrics"))
        if not isinstance(self.budget_used, int) or isinstance(self.budget_used, bool) or self.budget_used < 0:
            raise ValueError(f"budget_used must be int >= 0, got {self.budget_used!r}.")
        object.__setattr__(self, "verified_zero_clash", bool(self.verified_zero_clash))
        object.__setattr__(self, "continuation_script_sha256", str(self.continuation_script_sha256))

    def to_dict(self) -> dict[str, Any]:
        return {
            "trial_id": self.trial_id,
            "bridge_id": self.bridge_id,
            "order_id": self.order_id,
            "arrival_index": self.arrival_index,
            "arm_id": self.arm_id,
            "backbone_id": self.backbone_id,
            "seed": self.seed,
            "observed_prefix_bridge_ids": list(self.observed_prefix_bridge_ids),
            "prefix_digest_sha256": self.prefix_digest_sha256,
            "solved": self.solved,
            "primary_metric": self.primary_metric,
            "metrics": dict(self.metrics),
            "budget_used": self.budget_used,
            "verified_zero_clash": self.verified_zero_clash,
            "continuation_script_sha256": self.continuation_script_sha256,
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class PreregistrationSpec:
    """Cryptographically sealed pre-execution preregistration contract for Blind-24 campaigns."""

    spec_id: str
    protocol_version: str
    sealed_utc: str
    code_hashes: Mapping[str, str]
    action_grammar_hash: str
    bridge_generator_spec_hash: str
    continuation_script_hashes: Mapping[str, str]
    budget_cap_per_bridge: int
    total_budget_cap: int
    n_bridges_planned: int
    arrival_orders: Mapping[str, tuple[str, ...]]
    arms: tuple[str, ...]
    hypothesis_family: tuple[Mapping[str, Any], ...]
    alpha_fwer: float
    preregistration_sha256: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "PreregistrationSpec")
        object.__setattr__(self, "spec_id", _require_non_empty_str(self.spec_id, "spec_id"))
        object.__setattr__(self, "protocol_version", _require_non_empty_str(self.protocol_version, "protocol_version"))
        object.__setattr__(self, "sealed_utc", _require_non_empty_str(self.sealed_utc, "sealed_utc"))
        object.__setattr__(self, "code_hashes", _freeze_str_mapping(self.code_hashes, "code_hashes"))
        object.__setattr__(self, "action_grammar_hash", _require_non_empty_str(self.action_grammar_hash, "action_grammar_hash"))
        object.__setattr__(self, "bridge_generator_spec_hash", _require_non_empty_str(self.bridge_generator_spec_hash, "bridge_generator_spec_hash"))
        object.__setattr__(self, "continuation_script_hashes", _freeze_str_mapping(self.continuation_script_hashes, "continuation_script_hashes"))
        if not isinstance(self.budget_cap_per_bridge, int) or isinstance(self.budget_cap_per_bridge, bool) or self.budget_cap_per_bridge <= 0:
            raise ValueError(f"budget_cap_per_bridge must be int > 0, got {self.budget_cap_per_bridge!r}.")
        if not isinstance(self.total_budget_cap, int) or isinstance(self.total_budget_cap, bool) or self.total_budget_cap < self.budget_cap_per_bridge:
            raise ValueError(f"total_budget_cap must be >= budget_cap_per_bridge, got {self.total_budget_cap!r}.")
        if not isinstance(self.n_bridges_planned, int) or isinstance(self.n_bridges_planned, bool) or self.n_bridges_planned <= 0:
            raise ValueError(f"n_bridges_planned must be int > 0, got {self.n_bridges_planned!r}.")
        frozen_orders: dict[str, tuple[str, ...]] = {}
        for oid in sorted(self.arrival_orders.keys()):
            seq = tuple(_require_non_empty_str(str(b), f"arrival_orders[{oid!r}] bridge") for b in self.arrival_orders[oid])
            if len(seq) != self.n_bridges_planned or len(set(seq)) != self.n_bridges_planned:
                raise ValueError(f"Order {oid!r} must contain exactly {self.n_bridges_planned} unique bridges.")
            frozen_orders[str(oid)] = seq
        if not frozen_orders:
            raise ValueError("arrival_orders must be non-empty.")
        object.__setattr__(self, "arrival_orders", MappingProxyType(frozen_orders))
        arms = tuple(_require_non_empty_str(str(a), "arm") for a in self.arms)
        if not arms or len(set(arms)) != len(arms):
            raise ValueError("arms must be a non-empty sequence of unique arm names.")
        object.__setattr__(self, "arms", arms)
        hyps = tuple(_freeze_any_value(h) for h in self.hypothesis_family)
        if not hyps:
            raise ValueError("hypothesis_family must be non-empty.")
        object.__setattr__(self, "hypothesis_family", hyps)
        alpha = _require_positive(self.alpha_fwer, "alpha_fwer")
        if alpha >= 1.0:
            raise ValueError(f"alpha_fwer must be in (0, 1), got {alpha!r}.")
        object.__setattr__(self, "alpha_fwer", alpha)
        object.__setattr__(self, "preregistration_sha256", _require_non_empty_str(self.preregistration_sha256, "preregistration_sha256"))

    def payload_without_seal(self) -> dict[str, Any]:
        return {
            "spec_id": self.spec_id,
            "protocol_version": self.protocol_version,
            "sealed_utc": self.sealed_utc,
            "code_hashes": dict(self.code_hashes),
            "action_grammar_hash": self.action_grammar_hash,
            "bridge_generator_spec_hash": self.bridge_generator_spec_hash,
            "continuation_script_hashes": dict(self.continuation_script_hashes),
            "budget_cap_per_bridge": self.budget_cap_per_bridge,
            "total_budget_cap": self.total_budget_cap,
            "n_bridges_planned": self.n_bridges_planned,
            "arrival_orders": {k: list(v) for k, v in self.arrival_orders.items()},
            "arms": list(self.arms),
            "hypothesis_family": [canonical_normalize(h) for h in self.hypothesis_family],
            "alpha_fwer": self.alpha_fwer,
            "engineering_release": False,
        }

    def to_dict(self) -> dict[str, Any]:
        out = self.payload_without_seal()
        out["preregistration_sha256"] = self.preregistration_sha256
        return out

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class BridgeClusterContrast:
    """Paired contrast strictly aggregated at the independent bridge-cluster level."""

    contrast_id: str
    arm_a: str
    arm_b: str
    metric: str
    family_group: str
    n_independent_bridges: int
    n_raw_trial_pairs: int
    bridge_ids: tuple[str, ...]
    bridge_deltas: tuple[float, ...]
    mean_delta: float
    median_delta: float
    std_delta: float
    ci_95_low: float
    ci_95_high: float
    p_value_raw: float
    p_value_holm: float
    permutation_method: str
    n_permutations: int
    wins: int
    ties: int
    losses: int
    significant_holm: bool
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "BridgeClusterContrast")
        object.__setattr__(self, "contrast_id", _require_non_empty_str(self.contrast_id, "contrast_id"))
        object.__setattr__(self, "arm_a", _require_non_empty_str(self.arm_a, "arm_a"))
        object.__setattr__(self, "arm_b", _require_non_empty_str(self.arm_b, "arm_b"))
        object.__setattr__(self, "metric", _require_non_empty_str(self.metric, "metric"))
        object.__setattr__(self, "family_group", _require_non_empty_str(self.family_group, "family_group"))
        bids = tuple(_require_non_empty_str(str(b), "bridge_id") for b in self.bridge_ids)
        deltas = tuple(_require_finite(d, "bridge_delta") for d in self.bridge_deltas)
        if len(set(bids)) != len(bids):
            raise ValueError("Duplicate bridge_id detected in BridgeClusterContrast (pseudoreplication violation).")
        if self.n_independent_bridges != len(bids) or len(deltas) != len(bids):
            raise ValueError(
                f"n_independent_bridges ({self.n_independent_bridges}) must equal "
                f"len(unique bridge_ids) ({len(bids)}) and len(bridge_deltas) ({len(deltas)})."
            )
        if self.n_independent_bridges <= 0:
            raise ValueError("n_independent_bridges must be > 0.")
        if self.n_raw_trial_pairs < self.n_independent_bridges:
            raise ValueError("n_raw_trial_pairs cannot be less than n_independent_bridges.")
        object.__setattr__(self, "bridge_ids", bids)
        object.__setattr__(self, "bridge_deltas", deltas)
        object.__setattr__(self, "mean_delta", _require_finite(self.mean_delta, "mean_delta"))
        object.__setattr__(self, "median_delta", _require_finite(self.median_delta, "median_delta"))
        object.__setattr__(self, "std_delta", _require_non_negative(self.std_delta, "std_delta"))
        lo = _require_finite(self.ci_95_low, "ci_95_low")
        hi = _require_finite(self.ci_95_high, "ci_95_high")
        if lo > hi + 1e-12:
            raise ValueError(f"ci_95_low ({lo}) > ci_95_high ({hi}).")
        object.__setattr__(self, "ci_95_low", lo)
        object.__setattr__(self, "ci_95_high", hi)
        p_raw = _require_non_negative(self.p_value_raw, "p_value_raw")
        p_holm = _require_non_negative(self.p_value_holm, "p_value_holm")
        if p_raw > 1.0 or p_holm > 1.0:
            raise ValueError(f"p-values must be in [0, 1], got raw={p_raw}, holm={p_holm}.")
        if p_holm + 1e-12 < p_raw:
            raise ValueError(f"p_value_holm ({p_holm}) cannot be less than p_value_raw ({p_raw}).")
        object.__setattr__(self, "p_value_raw", p_raw)
        object.__setattr__(self, "p_value_holm", p_holm)
        if self.permutation_method not in ("exact_sign_flip", "monte_carlo_sign_flip"):
            raise ValueError(f"Unsupported permutation_method: {self.permutation_method!r}.")
        if self.n_permutations <= 0:
            raise ValueError("n_permutations must be > 0.")
        if self.wins + self.ties + self.losses != self.n_independent_bridges:
            raise ValueError("wins + ties + losses must equal n_independent_bridges.")
        object.__setattr__(self, "significant_holm", bool(self.significant_holm))

    def to_dict(self) -> dict[str, Any]:
        return {
            "contrast_id": self.contrast_id,
            "arm_a": self.arm_a,
            "arm_b": self.arm_b,
            "metric": self.metric,
            "family_group": self.family_group,
            "n_independent_bridges": self.n_independent_bridges,
            "n_raw_trial_pairs": self.n_raw_trial_pairs,
            "bridge_ids": list(self.bridge_ids),
            "bridge_deltas": list(self.bridge_deltas),
            "mean_delta": self.mean_delta,
            "median_delta": self.median_delta,
            "std_delta": self.std_delta,
            "ci_95_low": self.ci_95_low,
            "ci_95_high": self.ci_95_high,
            "p_value_raw": self.p_value_raw,
            "p_value_holm": self.p_value_holm,
            "permutation_method": self.permutation_method,
            "n_permutations": self.n_permutations,
            "wins": self.wins,
            "ties": self.ties,
            "losses": self.losses,
            "significant_holm": self.significant_holm,
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class CounterfactualStatsReport:
    """Anti-pseudoreplication bridge-clustered statistical report with Holm-Bonferroni FWER."""

    report_id: str
    protocol_version: str
    alpha_fwer: float
    n_independent_bridges: int
    n_orders_observed: int
    n_seeds_observed: int
    n_raw_records: int
    pseudoreplication_guard_verified: bool
    arm_summaries: Mapping[str, Mapping[str, float]]
    contrasts: tuple[BridgeClusterContrast, ...]
    report_sha256: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "CounterfactualStatsReport")
        object.__setattr__(self, "report_id", _require_non_empty_str(self.report_id, "report_id"))
        object.__setattr__(self, "protocol_version", _require_non_empty_str(self.protocol_version, "protocol_version"))
        alpha = _require_positive(self.alpha_fwer, "alpha_fwer")
        if alpha >= 1.0:
            raise ValueError(f"alpha_fwer must be in (0, 1), got {alpha!r}.")
        object.__setattr__(self, "alpha_fwer", alpha)
        if self.n_independent_bridges <= 0:
            raise ValueError("n_independent_bridges must be > 0.")
        if self.pseudoreplication_guard_verified is not True:
            raise ValueError("pseudoreplication_guard_verified must be True.")
        frozen_arms = {
            _require_non_empty_str(str(arm), "arm_summaries key"): _freeze_float_mapping(stats, f"arm_summaries[{arm!r}]")
            for arm, stats in sorted(self.arm_summaries.items())
        }
        object.__setattr__(self, "arm_summaries", MappingProxyType(frozen_arms))
        c_tuple = tuple(self.contrasts)
        if not c_tuple or not all(isinstance(c, BridgeClusterContrast) for c in c_tuple):
            raise ValueError("contrasts must be a non-empty sequence of BridgeClusterContrast.")
        object.__setattr__(self, "contrasts", c_tuple)
        object.__setattr__(self, "report_sha256", _require_non_empty_str(self.report_sha256, "report_sha256"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "protocol_version": self.protocol_version,
            "alpha_fwer": self.alpha_fwer,
            "n_independent_bridges": self.n_independent_bridges,
            "n_orders_observed": self.n_orders_observed,
            "n_seeds_observed": self.n_seeds_observed,
            "n_raw_records": self.n_raw_records,
            "pseudoreplication_guard_verified": self.pseudoreplication_guard_verified,
            "arm_summaries": {k: dict(v) for k, v in self.arm_summaries.items()},
            "contrasts": [c.to_dict() for c in self.contrasts],
            "report_sha256": self.report_sha256,
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())


@dataclass(frozen=True)
class CrossBackboneSummary:
    """Multi-backbone generalization summary for Chief+CausalSkill vs BlindLLM."""

    summary_id: str
    treatment_arm: str
    baseline_arm: str
    metric: str
    backbones: tuple[str, ...]
    per_backbone_contrasts: Mapping[str, BridgeClusterContrast]
    per_backbone_lift: Mapping[str, float]
    per_backbone_relative_lift_pct: Mapping[str, float]
    consistent_positive_lift: bool
    all_significant_holm: bool
    min_backbone_lift: float
    max_backbone_lift: float
    cross_backbone_retention_ratio: float
    pooled_bridge_contrast: BridgeClusterContrast
    summary_sha256: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "CrossBackboneSummary")
        object.__setattr__(self, "summary_id", _require_non_empty_str(self.summary_id, "summary_id"))
        object.__setattr__(self, "treatment_arm", _require_non_empty_str(self.treatment_arm, "treatment_arm"))
        object.__setattr__(self, "baseline_arm", _require_non_empty_str(self.baseline_arm, "baseline_arm"))
        object.__setattr__(self, "metric", _require_non_empty_str(self.metric, "metric"))
        bbs = tuple(_require_non_empty_str(str(b), "backbone") for b in self.backbones)
        if not bbs or len(set(bbs)) != len(bbs):
            raise ValueError("backbones must be a non-empty sequence of unique backbone IDs.")
        object.__setattr__(self, "backbones", bbs)
        frozen_contrasts: dict[str, BridgeClusterContrast] = {}
        for bb in bbs:
            if bb not in self.per_backbone_contrasts:
                raise ValueError(f"Missing contrast for backbone {bb!r}.")
            c = self.per_backbone_contrasts[bb]
            if not isinstance(c, BridgeClusterContrast):
                raise TypeError(f"Contrast for backbone {bb!r} must be BridgeClusterContrast.")
            frozen_contrasts[bb] = c
        object.__setattr__(self, "per_backbone_contrasts", MappingProxyType(frozen_contrasts))
        object.__setattr__(self, "per_backbone_lift", _freeze_float_mapping(self.per_backbone_lift, "per_backbone_lift"))
        object.__setattr__(
            self,
            "per_backbone_relative_lift_pct",
            _freeze_float_mapping(self.per_backbone_relative_lift_pct, "per_backbone_relative_lift_pct"),
        )
        object.__setattr__(self, "consistent_positive_lift", bool(self.consistent_positive_lift))
        object.__setattr__(self, "all_significant_holm", bool(self.all_significant_holm))
        object.__setattr__(self, "min_backbone_lift", _require_finite(self.min_backbone_lift, "min_backbone_lift"))
        object.__setattr__(self, "max_backbone_lift", _require_finite(self.max_backbone_lift, "max_backbone_lift"))
        object.__setattr__(
            self,
            "cross_backbone_retention_ratio",
            _require_finite(self.cross_backbone_retention_ratio, "cross_backbone_retention_ratio"),
        )
        if not isinstance(self.pooled_bridge_contrast, BridgeClusterContrast):
            raise TypeError("pooled_bridge_contrast must be a BridgeClusterContrast.")
        object.__setattr__(self, "summary_sha256", _require_non_empty_str(self.summary_sha256, "summary_sha256"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary_id": self.summary_id,
            "treatment_arm": self.treatment_arm,
            "baseline_arm": self.baseline_arm,
            "metric": self.metric,
            "backbones": list(self.backbones),
            "per_backbone_contrasts": {k: v.to_dict() for k, v in self.per_backbone_contrasts.items()},
            "per_backbone_lift": dict(self.per_backbone_lift),
            "per_backbone_relative_lift_pct": dict(self.per_backbone_relative_lift_pct),
            "consistent_positive_lift": self.consistent_positive_lift,
            "all_significant_holm": self.all_significant_holm,
            "min_backbone_lift": self.min_backbone_lift,
            "max_backbone_lift": self.max_backbone_lift,
            "cross_backbone_retention_ratio": self.cross_backbone_retention_ratio,
            "pooled_bridge_contrast": self.pooled_bridge_contrast.to_dict(),
            "summary_sha256": self.summary_sha256,
            "engineering_release": False,
        }

    def content_sha256(self) -> str:
        return sha256_canonical(self.to_dict())
