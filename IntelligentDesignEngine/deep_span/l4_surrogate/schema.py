"""Frozen JSON-serializable schema contracts for ``l4_surrogate``.

Pure Python standard library + NumPy/SciPy compatibility (no ``l4_physics``,
``m1_physics``, ``win32com``, ``ansys``, or ``occt`` imports). Every DTO and
serialized report permanently enforces ``engineering_release=False`` and
provides canonical SHA-256 sealing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any


ENGINEERING_RELEASE: bool = False
L4_SURROGATE_SCHEMA: str = "L4-SURROGATE-1"

BROADBAND_BAND_HZ: tuple[float, float] = (1.35, 3.30)
DAMPING_RATIOS: tuple[float, float, float] = (0.01, 0.02, 0.03)
NOMINAL_DAMPING_RATIO: float = 0.02

# The frozen Wave 1B comparators only have the five original targets.
BASE_RESPONSE_CHANNELS: tuple[str, ...] = (
    "stress_mpa",
    "live_deflection_ratio",
    "broadband_z_acc",
    "broadband_y_acc",
    "lambda_cr",
)

SUPPORT_CHANNELS = ("min_rail_kn", "min_seat_kn", "min_overturning_margin")
RESPONSE_CHANNELS = BASE_RESPONSE_CHANNELS + SUPPORT_CHANNELS
LOWER_BOUNDED_CHANNELS = frozenset(("lambda_cr", *SUPPORT_CHANNELS))

VALID_EVOLUTION_BADGES: tuple[str, ...] = (
    "CALIBRATING",
    "EVOLVED_IN_DOMAIN",
    "ABSTAIN_OOD",
)

VALID_SCREENING_ACTIONS: tuple[str, ...] = (
    "SAFE_PASS",
    "SAFE_PRUNE",
    "ABSTAIN_OOD",
)

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def require(condition: bool, message: str) -> None:
    """Raise ``ValueError`` when a schema or governance invariant fails."""
    if not condition:
        raise ValueError(message)


def is_finite_number(val: Any) -> bool:
    """Return True iff ``val`` is a real finite int/float (excluding bool)."""
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def overturning_margin(k_nom: float, k_105: float, k_park: float) -> float:
    """Worst normalized reserve across rated, 105% proof and parked states."""
    require(all(is_finite_number(k) for k in (k_nom, k_105, k_park)),
            "all three overturning factors must be finite")
    return min(k_nom / 1.50, k_105 / 1.50, k_park / 1.25)


def channel_passes(channel: str, value: Any, limit: float) -> Any:
    """Use exactly the same inequalities for observations and whole MC draws."""
    if channel == "min_seat_kn":
        return value > limit
    return value >= limit if channel in LOWER_BOUNDED_CHANNELS else value <= limit


def validate_sha256(value: str, label: str = "sha256") -> None:
    """Validate lowercase 64-character hexadecimal SHA-256 digest."""
    require(
        isinstance(value, str) and bool(_HEX64_RE.match(value)),
        f"invalid SHA-256 hex digest for {label}: {value!r}",
    )


def to_plain(obj: Any) -> Any:
    """Recursively convert frozen dataclasses, mappings, tuples, and arrays to JSON primitives."""
    # The calibration and posterior ledgers contain hundreds of thousands of
    # plain scalars. Avoid dataclass reflection on every value during replay.
    if obj is None or isinstance(obj, (str, int)):
        return obj
    if isinstance(obj, float):
        require(math.isfinite(obj), "non-finite float in canonical JSON payload")
        return 0.0 if obj == 0.0 else obj
    if isinstance(obj, (tuple, list)):
        return [to_plain(item) for item in obj]
    if type(obj) is dict:
        return {str(k): to_plain(v) for k, v in obj.items()}
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_plain(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, Mapping):
        return {str(k): to_plain(v) for k, v in obj.items()}
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "tolist") and callable(obj.tolist):
        return to_plain(obj.tolist())
    if hasattr(obj, "item") and callable(obj.item):
        return to_plain(obj.item())
    raise TypeError(f"Unsupported type for canonical JSON serialization: {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Serialize ``obj`` to deterministic sorted-key UTF-8 JSON without NaN/Inf."""
    return json.dumps(
        to_plain(obj),
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def canonical_bytes(obj: Any) -> bytes:
    """Return deterministic UTF-8 canonical JSON bytes."""
    return canonical_json(obj).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    """Return lowercase SHA-256 hex digest over canonical JSON encoding."""
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def seal_payload(payload: Mapping[str, Any], exclude_keys: tuple[str, ...] = ("payload_sha256", "report_sha256")) -> str:
    """Compute canonical SHA-256 digest excluding self-referential seal fields."""
    stripped = {str(k): v for k, v in payload.items() if str(k) not in exclude_keys}
    return canonical_sha256(stripped)


def verify_seal(
    obj: Any,
    seal_field: str = "payload_sha256",
    exclude_keys: tuple[str, ...] = ("payload_sha256", "report_sha256"),
) -> bool:
    """Verify that a frozen DTO or dict matches its canonical SHA-256 seal."""
    data = obj.to_dict() if hasattr(obj, "to_dict") else dict(obj)
    declared = data.get(seal_field)
    if not isinstance(declared, str) or not _HEX64_RE.match(declared):
        return False
    return declared == seal_payload(data, exclude_keys=exclude_keys)


@dataclass(frozen=True)
class SafetyLimits:
    """Structural and broadband dynamic safety thresholds."""

    max_stress_mpa: float = 250.0
    max_live_deflection_ratio: float = 1.0
    max_broadband_z_acc: float = 6.0
    max_broadband_y_acc: float = 6.0
    min_lambda_cr: float = 2.2
    engineering_release: bool = False
    min_rail_kn: float = 6.0
    min_seat_kn: float = 0.0
    min_overturning_margin: float = 1.0

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        for field_name in (
            "max_stress_mpa",
            "max_live_deflection_ratio",
            "max_broadband_z_acc",
            "max_broadband_y_acc",
            "min_lambda_cr",
        ):
            val = getattr(self, field_name)
            require(is_finite_number(val) and float(val) > 0.0, f"{field_name} must be positive finite")
        for name, floor in zip(SUPPORT_CHANNELS, (6.0, 0.0, 1.0), strict=True):
            value = getattr(self, name)
            require(is_finite_number(value) and value >= floor, f"{name} cannot be below {floor}")

    def as_channel_dict(self, stress_limit_override: float | None = None) -> dict[str, float]:
        """Return limits keyed by ``RESPONSE_CHANNELS``."""
        stress_lim = float(stress_limit_override) if stress_limit_override is not None else float(self.max_stress_mpa)
        require(math.isfinite(stress_lim) and stress_lim > 0.0, "stress_limit_override must be positive finite")
        return {
            "stress_mpa": stress_lim,
            "live_deflection_ratio": float(self.max_live_deflection_ratio),
            "broadband_z_acc": float(self.max_broadband_z_acc),
            "broadband_y_acc": float(self.max_broadband_y_acc),
            "lambda_cr": float(self.min_lambda_cr),
            **{ch: float(getattr(self, ch)) for ch in SUPPORT_CHANNELS},
        }

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


DEFAULT_SAFETY_LIMITS = SafetyLimits()


def gate_sigma(channel: str, mean: float, std: float, limit: float) -> float:
    """Dimensionless one-sigma uncertainty for a decision, not an error metric.

    Upper bounds use their limit. For a *lower* bound, clearance above the
    required multiplier must not make an equally precise design more OOD.
    Use fractional uncertainty above the threshold and retain the limit below.
    """
    # A zero kN seat limit is a sign test. Use a 1 kN reference near zero.
    if channel == "min_seat_kn":
        return float(std / max(1., abs(mean), limit))
    scale = max(limit, mean) if channel in LOWER_BOUNDED_CHANNELS else limit
    return float(std / scale)


@dataclass(frozen=True)
class ModalStateObservation:
    """Verified (or audited) physical modal and static observation for one bridge design."""

    observation_id: str
    bridge_id: str
    topology_family: str
    descriptors: dict[str, float]
    hz: tuple[float, ...]
    omega_rad_s: tuple[float, ...]
    modal_effective_mass_z: tuple[float, ...]
    modal_effective_mass_y: tuple[float, ...]
    participation_z: tuple[float, ...]
    participation_y: tuple[float, ...]
    stress_mpa: float
    live_deflection_ratio: float
    lambda_cr: float
    broadband_z_acc: float
    broadband_y_acc: float
    broadband_z_by_damping: dict[str, float]
    broadband_y_by_damping: dict[str, float]
    solver_converged: bool = True
    zero_clash_verified: bool = True
    stress_limit_mpa: float = 250.0
    physics_sha256: str = ""
    prescription_id: str | None = None
    engineering_release: bool = False
    side_participation_z: tuple[tuple[float, ...], ...] | None = None
    side_participation_y: tuple[tuple[float, ...], ...] | None = None
    min_rail_kn: float | None = None
    min_seat_kn: float | None = None
    min_overturning_margin: float | None = None

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(bool(self.observation_id.strip()), "observation_id must be non-empty")
        require(bool(self.bridge_id.strip()), "bridge_id must be non-empty")
        require(bool(self.topology_family.strip()), "topology_family must be non-empty")
        require(isinstance(self.descriptors, Mapping) and len(self.descriptors) > 0, "descriptors must be non-empty")
        for key, val in self.descriptors.items():
            require(bool(str(key).strip()), "descriptor key must be non-empty")
            require(is_finite_number(val), f"descriptor {key!r} must be finite, got {val!r}")

        n_modes = len(self.hz)
        require(n_modes >= 2, f"at least 2 natural frequencies required, got {n_modes}")
        for name in (
            "omega_rad_s",
            "modal_effective_mass_z",
            "modal_effective_mass_y",
            "participation_z",
            "participation_y",
        ):
            seq = getattr(self, name)
            require(len(seq) == n_modes, f"{name} length ({len(seq)}) must match hz length ({n_modes})")
            for idx, val in enumerate(seq):
                require(is_finite_number(val), f"{name}[{idx}] must be finite")

        for idx, (f_val, w_val) in enumerate(zip(self.hz, self.omega_rad_s)):
            require(is_finite_number(f_val) and float(f_val) > 0.0, f"hz[{idx}] must be > 0")
            require(
                abs(float(w_val) - 2.0 * math.pi * float(f_val)) <= max(1e-3, 1e-3 * abs(float(w_val))),
                f"omega_rad_s[{idx}] inconsistent with 2*pi*hz[{idx}]",
            )
        for name in ("modal_effective_mass_z", "modal_effective_mass_y"):
            for idx, val in enumerate(getattr(self, name)):
                require(float(val) >= 0.0, f"{name}[{idx}] must be >= 0")
        require((self.side_participation_y is None) == (self.side_participation_z is None),
                "both axes required for landing-specific modal coordinates")
        for axis in ("y", "z"):
            sides = getattr(self, "side_participation_" + axis)
            if sides is not None:
                require(len(sides) == 2 and all(len(s) == n_modes for s in sides),
                        "expected two landing vectors per axis")
                for a, b, p, mass in zip(*sides, getattr(self, "participation_"+axis),
                                         getattr(self, "modal_effective_mass_"+axis), strict=True):
                    require(is_finite_number(a) and is_finite_number(b)
                            and p == max(abs(a), abs(b)) and math.isclose(mass, p*p, rel_tol=1e-12),
                            "inconsistent physical landing envelope")


        for name in ("stress_mpa", "live_deflection_ratio", "lambda_cr", "stress_limit_mpa"):
            val = getattr(self, name)
            require(is_finite_number(val) and float(val) > 0.0, f"{name} must be > 0, got {val!r}")
        for name in ("broadband_z_acc", "broadband_y_acc"):
            val = getattr(self, name)
            require(is_finite_number(val) and float(val) >= 0.0, f"{name} must be finite >= 0, got {val!r}")

        for mapping_name in ("broadband_z_by_damping", "broadband_y_by_damping"):
            mp = getattr(self, mapping_name)
            require(isinstance(mp, Mapping) and len(mp) > 0, f"{mapping_name} must be non-empty")
            for k, v in mp.items():
                require(is_finite_number(v) and float(v) >= 0.0, f"{mapping_name}[{k!r}] must be finite >= 0")

        require(isinstance(self.solver_converged, bool), "solver_converged must be bool")
        require(isinstance(self.zero_clash_verified, bool), "zero_clash_verified must be bool")
        for ch in SUPPORT_CHANNELS:
            value = getattr(self, ch)
            require(value is None or is_finite_number(value), f"{ch} must be finite or unobserved")

        if not self.physics_sha256:
            digest = canonical_sha256(
                {
                    "observation_id": self.observation_id,
                    "bridge_id": self.bridge_id,
                    "topology_family": self.topology_family,
                    "descriptors": self.descriptors,
                    "hz": self.hz,
                    "participation_z": self.participation_z,
                    "participation_y": self.participation_y,
                    "side_participation_z": self.side_participation_z,
                    "side_participation_y": self.side_participation_y,
                    **{ch: getattr(self, ch) for ch in SUPPORT_CHANNELS},
                    "stress_mpa": self.stress_mpa,
                    "live_deflection_ratio": self.live_deflection_ratio,
                    "lambda_cr": self.lambda_cr,
                    "broadband_z_acc": self.broadband_z_acc,
                    "broadband_y_acc": self.broadband_y_acc,
                    "solver_converged": self.solver_converged,
                    "zero_clash_verified": self.zero_clash_verified,
                    "engineering_release": False,
                }
            )
            object.__setattr__(self, "physics_sha256", digest)
        else:
            validate_sha256(self.physics_sha256, "physics_sha256")

    def transfer_coordinates(self) -> tuple:
        """Return the exact signed sides when available, otherwise a single collocated vector."""
        return (self.hz, self.side_participation_z or self.participation_z,
                self.side_participation_y or self.participation_y)

    @property
    def unobserved_channels(self) -> tuple[str, ...]:
        return tuple(ch for ch in SUPPORT_CHANNELS if getattr(self, ch) is None)

    @property
    def channel_status(self) -> dict[str, str]:
        return {ch: "UNOBSERVED" if getattr(self, ch) is None else "OBSERVED" for ch in RESPONSE_CHANNELS}

    def response_dict(self) -> dict[str, float]:
        """Return measured targets only. Missing reactions never acquire invented labels."""
        return {ch: float(getattr(self, ch)) for ch in RESPONSE_CHANNELS if getattr(self, ch) is not None}

    def is_admissible_for_training(self) -> bool:
        """True iff solver converged and geometry passed zero-clash guard.

        Both mechanically feasible and mechanically infeasible designs are
        admissible once converged and zero-clash so the surrogate learns
        failure boundaries accurately.
        """
        return bool(self.solver_converged and self.zero_clash_verified)

    def is_mechanically_safe(self, limits: SafetyLimits | None = None) -> bool:
        """Require complete evidence and all eight gates, including positive seat contact."""
        lim = DEFAULT_SAFETY_LIMITS if limits is None else limits
        ch_lim = lim.as_channel_dict(stress_limit_override=self.stress_limit_mpa)
        return not self.unobserved_channels and all(
            channel_passes(ch, getattr(self, ch), ch_lim[ch]) for ch in RESPONSE_CHANNELS
        )

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class SurrogatePrediction:
    """Calibrated predictive distribution for all governing response channels."""

    model_name: str
    mean: dict[str, float]
    std: dict[str, float]
    q025: dict[str, float]
    q975: dict[str, float]
    channel_p_safe: dict[str, float]
    p_safe: float
    p_unsafe: float
    normalized_sigma: float
    observation_id: str | None = None
    bridge_id: str | None = None
    topology_family: str | None = None
    modal_hz_mean: tuple[float, ...] | None = None
    modal_hz_std: tuple[float, ...] | None = None
    broadband_damping_sensitivity: dict[str, dict[str, float]] | None = None
    support_distance: float | None = None
    ood_flags: tuple[str, ...] = ()
    payload_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(bool(self.model_name.strip()), "model_name must be non-empty")
        expected = set(self.mean)
        require(set(BASE_RESPONSE_CHANNELS) <= expected <= set(RESPONSE_CHANNELS),
                "missing base or unknown prediction channel")
        for field_name in ("mean", "std", "q025", "q975", "channel_p_safe"):
            mp = getattr(self, field_name)
            require(isinstance(mp, Mapping) and set(mp.keys()) == expected, f"{field_name} must match mean channels")
            for ch, val in mp.items():
                require(is_finite_number(val), f"{field_name}[{ch}] must be finite")
                if field_name == "std":
                    require(float(val) >= 0.0, f"std[{ch}] must be >= 0")
                if field_name == "channel_p_safe":
                    require(0.0 <= float(val) <= 1.0, f"channel_p_safe[{ch}] must be in [0, 1]")
        for ch in expected:
            require(
                float(self.q025[ch]) <= float(self.q975[ch]) + 1e-12,
                f"q025[{ch}] must be <= q975[{ch}]",
            )
        require(is_finite_number(self.p_safe) and 0.0 <= float(self.p_safe) <= 1.0, "p_safe must be in [0, 1]")
        require(is_finite_number(self.p_unsafe) and 0.0 <= float(self.p_unsafe) <= 1.0, "p_unsafe must be in [0, 1]")
        require(abs((float(self.p_safe) + float(self.p_unsafe)) - 1.0) <= 1e-6, "p_safe + p_unsafe must equal 1.0")
        require(
            is_finite_number(self.normalized_sigma) and float(self.normalized_sigma) >= 0.0,
            "normalized_sigma must be finite >= 0",
        )
        if self.support_distance is not None:
            require(
                is_finite_number(self.support_distance) and float(self.support_distance) >= 0.0,
                "support_distance must be finite >= 0",
            )
        if not self.payload_sha256:
            object.__setattr__(self, "payload_sha256", seal_payload(to_plain(self)))
        else:
            validate_sha256(self.payload_sha256, "payload_sha256")

    @property
    def unobserved_channels(self) -> tuple[str, ...]:
        return tuple(ch for ch in SUPPORT_CHANNELS if ch not in self.mean)

    @property
    def channel_status(self) -> dict[str, str]:
        return {ch: "PREDICTED" if ch in self.mean else "UNOBSERVED" for ch in RESPONSE_CHANNELS}

    def with_unobserved(self, channels: tuple[str, ...]) -> SurrogatePrediction:
        """Veto an incomplete historical query after prediction, using only the availability mask."""
        if not channels:
            return self
        require(set(channels) <= set(SUPPORT_CHANNELS), "unknown support channel")
        missing = set(channels) | set(self.unobserved_channels)
        flags = tuple(f"UNOBSERVED:{ch}" for ch in SUPPORT_CHANNELS if ch in missing)
        flags += tuple(flag for flag in self.ood_flags if not flag.startswith("UNOBSERVED:"))
        if flags == self.ood_flags and not missing.intersection(self.mean) and self.p_safe == 0.:
            return self
        outputs = {name: {ch: v for ch, v in getattr(self, name).items() if ch not in missing}
                   for name in ("mean", "std", "q025", "q975", "channel_p_safe")}
        return replace(self, **outputs, ood_flags=flags, p_safe=0., p_unsafe=1., payload_sha256="")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class ScreeningDecision:
    """Two-stage safety screening decision for one candidate design."""

    decision_id: str
    observation_id: str
    bridge_id: str
    topology_family: str
    action: str
    p_safe: float
    p_unsafe: float
    predictive_sigma: float
    sigma_ood_threshold: float
    reasons: tuple[str, ...]
    solver_invoked: bool
    observation_admitted: bool
    prediction: SurrogatePrediction
    rejection_reason: str | None = None
    evolution_event_id: str | None = None
    payload_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(bool(self.decision_id.strip()), "decision_id must be non-empty")
        require(bool(self.observation_id.strip()), "observation_id must be non-empty")
        require(bool(self.bridge_id.strip()), "bridge_id must be non-empty")
        require(bool(self.topology_family.strip()), "topology_family must be non-empty")
        require(self.action in VALID_SCREENING_ACTIONS, f"invalid action: {self.action!r}")
        require(is_finite_number(self.p_safe) and 0.0 <= float(self.p_safe) <= 1.0, "p_safe must be in [0, 1]")
        require(is_finite_number(self.p_unsafe) and 0.0 <= float(self.p_unsafe) <= 1.0, "p_unsafe must be in [0, 1]")
        require(
            is_finite_number(self.predictive_sigma) and float(self.predictive_sigma) >= 0.0,
            "predictive_sigma must be finite >= 0",
        )
        require(
            is_finite_number(self.sigma_ood_threshold) and float(self.sigma_ood_threshold) > 0.0,
            "sigma_ood_threshold must be > 0",
        )
        require(len(self.reasons) > 0, "reasons must be non-empty")
        if self.action in ("SAFE_PASS", "SAFE_PRUNE"):
            require(self.solver_invoked is False, f"{self.action} must not invoke solver")
            require(self.observation_admitted is False, f"{self.action} cannot admit new solver observation")
        if self.observation_admitted:
            require(self.solver_invoked is True, "admitted observation requires solver_invoked=True")
            require(self.rejection_reason is None, "admitted observation cannot carry rejection_reason")
        if not self.payload_sha256:
            object.__setattr__(self, "payload_sha256", seal_payload(to_plain(self)))
        else:
            validate_sha256(self.payload_sha256, "payload_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class EvolutionEvent:
    """Verified zero-clash active-learning update event aligned with ``m4_facade``.

    Exposes both the L4 screening telemetry fields (``before_sigma``,
    ``after_sigma``, ``heldout_mae_before``, ``heldout_mae_after``,
    ``abstention_rate``, ``prescription_id``) and a lossless
    ``to_m4_facade_dict()`` projection accepted directly by
    ``m4_facade.unified_facade.UnifiedFacade.build_evolution_panel``.
    """

    event_id: str
    bridge_id: str
    topology_family: str
    trigger_reason: tuple[str, ...]
    before_sigma: float
    after_sigma: float
    heldout_mae_before: float
    heldout_mae_after: float
    assimilated_mae_before: float
    assimilated_mae_after: float
    p_safe_before: float
    p_safe_after: float
    abstention_rate: float
    status: str
    new_causal_memory_id: str
    zero_clash_verified: bool
    solver_converged: bool
    verified_physics_sha256: str
    bank_size_after: int
    prescription_id: str | None = None
    error_scope: str = "heldout_probe_mae"
    payload_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(bool(self.event_id.strip()), "event_id must be non-empty")
        require(bool(self.bridge_id.strip()), "bridge_id must be non-empty")
        require(bool(self.topology_family.strip()), "topology_family must be non-empty")
        require(len(self.trigger_reason) > 0, "trigger_reason must be non-empty")
        require(self.status in VALID_EVOLUTION_BADGES, f"invalid status badge: {self.status!r}")
        require(bool(self.new_causal_memory_id.strip()), "new_causal_memory_id must be non-empty")
        require(self.zero_clash_verified is True, "clashing observation cannot enter EvolutionEvent")
        require(self.solver_converged is True, "unconverged observation cannot enter EvolutionEvent")
        validate_sha256(self.verified_physics_sha256, "verified_physics_sha256")
        for field_name in (
            "before_sigma",
            "after_sigma",
            "heldout_mae_before",
            "heldout_mae_after",
            "assimilated_mae_before",
            "assimilated_mae_after",
        ):
            val = getattr(self, field_name)
            require(is_finite_number(val) and float(val) >= 0.0, f"{field_name} must be finite >= 0")
        for field_name in ("p_safe_before", "p_safe_after", "abstention_rate"):
            val = getattr(self, field_name)
            require(is_finite_number(val) and 0.0 <= float(val) <= 1.0, f"{field_name} must be in [0, 1]")
        require(isinstance(self.bank_size_after, int) and self.bank_size_after >= 1, "bank_size_after must be >= 1")
        if not self.payload_sha256:
            object.__setattr__(self, "payload_sha256", seal_payload(to_plain(self)))
        else:
            validate_sha256(self.payload_sha256, "payload_sha256")

    def to_m4_facade_dict(self) -> dict[str, Any]:
        """Project into the exact JSON payload contract consumed by ``m4_facade`` WPF panels."""
        post_ood = self.status == "ABSTAIN_OOD"
        return to_plain(
            {
                "event_id": self.event_id,
                "bridge_id": self.bridge_id,
                "topology_family": self.topology_family,
                "trigger_reason": list(self.trigger_reason),
                "sigma_before": float(self.before_sigma),
                "sigma_after": float(self.after_sigma),
                "mae_before": float(self.heldout_mae_before),
                "mae_after": float(self.heldout_mae_after),
                "p_safe_before": float(self.p_safe_before),
                "p_safe_after": float(self.p_safe_after),
                "status": self.status,
                "new_causal_memory_id": self.new_causal_memory_id,
                "zero_clash_verified": True,
                "solver_converged": True,
                "verified_physics_sha256": self.verified_physics_sha256,
                "error_scope": self.error_scope,
                "post_update": {
                    "ood": post_ood,
                    "status": "ABSTAIN_OOD" if post_ood else "PRESCREEN_PASS",
                    "sigma_after": float(self.after_sigma),
                    "p_safe_after": float(self.p_safe_after),
                },
                # L4 surrogate telemetry fields preserved alongside m4_facade fields.
                "before_sigma": float(self.before_sigma),
                "after_sigma": float(self.after_sigma),
                "heldout_mae_before": float(self.heldout_mae_before),
                "heldout_mae_after": float(self.heldout_mae_after),
                "assimilated_mae_before": float(self.assimilated_mae_before),
                "assimilated_mae_after": float(self.assimilated_mae_after),
                "abstention_rate": float(self.abstention_rate),
                "bank_size_after": int(self.bank_size_after),
                "prescription_id": self.prescription_id,
                "payload_sha256": self.payload_sha256,
                "engineering_release": False,
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class LoboFoldMetrics:
    """Strict bridge-held-out metrics for one model on one LOBO fold."""

    model_name: str
    held_out_bridge_id: str
    train_bridge_ids: tuple[str, ...]
    n_train: int
    n_test: int
    channel_mae: dict[str, float]
    channel_rmse: dict[str, float]
    channel_r2: dict[str, float | None]
    channel_picp_95: dict[str, float]
    pooled_mae: float
    pooled_rmse: float
    pooled_r2: float | None
    pooled_picp_95: float
    unsafe_count: int
    safe_pass_count: int
    unsafe_false_pass_count: int
    unsafe_false_pass_rate: float
    calibration_multipliers: dict[str, float]
    payload_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(bool(self.model_name.strip()), "model_name must be non-empty")
        require(bool(self.held_out_bridge_id.strip()), "held_out_bridge_id must be non-empty")
        require(
            self.held_out_bridge_id not in set(self.train_bridge_ids),
            f"bridge leakage detected in LoboFoldMetrics: {self.held_out_bridge_id!r} in train_bridge_ids",
        )
        require(self.n_train > 0 and self.n_test > 0, "n_train and n_test must be > 0")
        expected = set(self.channel_mae)
        require(expected in (set(BASE_RESPONSE_CHANNELS), set(RESPONSE_CHANNELS)), "invalid LOBO channels")
        for name in ("channel_mae", "channel_rmse", "channel_r2", "channel_picp_95"):
            mp = getattr(self, name)
            require(isinstance(mp, Mapping) and set(mp.keys()) == expected, f"{name} must cover all response channels")
        require(0.0 <= float(self.pooled_picp_95) <= 1.0, "pooled_picp_95 must be in [0, 1]")
        require(0.0 <= float(self.unsafe_false_pass_rate) <= 1.0, "unsafe_false_pass_rate must be in [0, 1]")
        if not self.payload_sha256:
            object.__setattr__(self, "payload_sha256", seal_payload(to_plain(self)))
        else:
            validate_sha256(self.payload_sha256, "payload_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class LoboBenchmarkReport:
    """Complete multi-model bridge-grouped LOBO cross-validation report."""

    benchmark_id: str
    bridge_ids: tuple[str, ...]
    n_observations: int
    n_bridges: int
    model_names: tuple[str, ...]
    model_summaries: dict[str, dict[str, Any]]
    fold_metrics: tuple[LoboFoldMetrics, ...]
    zero_leakage_verified: bool
    dataset_sha256: str
    schema: str = L4_SURROGATE_SCHEMA
    validation_protocol: str = "group_by_bridge_LOBO"
    report_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(self.schema == L4_SURROGATE_SCHEMA, f"schema must be {L4_SURROGATE_SCHEMA!r}")
        require(self.zero_leakage_verified is True, "zero_leakage_verified must be True")
        require(self.n_bridges == len(self.bridge_ids) and self.n_bridges >= 3, "at least 3 unique bridges required")
        require(self.n_observations >= self.n_bridges, "n_observations must be >= n_bridges")
        validate_sha256(self.dataset_sha256, "dataset_sha256")
        require(set(self.model_summaries.keys()) == set(self.model_names), "model_summaries keys mismatch model_names")
        if not self.report_sha256:
            object.__setattr__(self, "report_sha256", seal_payload(to_plain(self)))
        else:
            validate_sha256(self.report_sha256, "report_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class ScreeningAblationReport:
    """Budget-matched ON vs OFF two-stage safety screening ablation report."""

    ablation_id: str
    total_candidates: int
    feasible_candidates: int
    infeasible_candidates: int
    clashing_or_unconverged_candidates: int
    baseline_off_solver_calls: int
    screening_on_solver_calls: int
    solver_calls_saved: int
    solver_calls_saved_fraction: float
    baseline_off_wall_s: float
    screening_on_wall_s: float
    wall_time_ratio: float
    safe_pass_count: int
    safe_prune_count: int
    abstain_ood_count: int
    unsafe_false_pass_count: int
    unsafe_false_pass_rate: float
    good_topology_false_reject_count: int
    good_topology_false_reject_rate: float
    admitted_observations: int
    rejected_observations: int
    abstention_rate_curve: tuple[float, ...]
    sigma_trajectory: tuple[float, ...]
    heldout_mae_trajectory: tuple[float, ...]
    evolution_events: tuple[EvolutionEvent, ...]
    schema: str = L4_SURROGATE_SCHEMA
    report_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(self.schema == L4_SURROGATE_SCHEMA, f"schema must be {L4_SURROGATE_SCHEMA!r}")
        require(self.total_candidates > 0, "total_candidates must be > 0")
        require(
            self.safe_pass_count + self.safe_prune_count + self.abstain_ood_count == self.total_candidates,
            "screening action counts must sum to total_candidates",
        )
        require(
            self.baseline_off_solver_calls == self.total_candidates,
            "OFF baseline must evaluate all candidates",
        )
        require(
            self.screening_on_solver_calls == self.abstain_ood_count,
            "ON arm solver calls must equal abstain_ood_count",
        )
        require(
            self.solver_calls_saved == self.baseline_off_solver_calls - self.screening_on_solver_calls,
            "solver_calls_saved arithmetic mismatch",
        )
        require(0.0 <= float(self.unsafe_false_pass_rate) <= 1.0, "unsafe_false_pass_rate must be in [0, 1]")
        require(
            0.0 <= float(self.good_topology_false_reject_rate) <= 1.0,
            "good_topology_false_reject_rate must be in [0, 1]",
        )
        require(len(self.evolution_events) == self.admitted_observations, "evolution_events count mismatch")
        if not self.report_sha256:
            object.__setattr__(self, "report_sha256", seal_payload(to_plain(self)))
        else:
            validate_sha256(self.report_sha256, "report_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)
