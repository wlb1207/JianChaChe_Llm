"""Content identities. SI-derived working units: mm, kN, Pa, degrees, kg."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def number(x):
    require(type(x) in (int, float) and math.isfinite(x), "expected finite number")
    return x


def label(x):
    require(isinstance(x, str) and x.strip(), "missing identifier")
    return x


def plain(x):
    if is_dataclass(x):
        return {f.name: plain(getattr(x, f.name)) for f in fields(x)}
    if isinstance(x, Mapping):
        return {label(k): plain(v) for k, v in x.items()}
    if isinstance(x, (tuple, list)):
        return [plain(i) for i in x]
    if isinstance(x, float):
        number(x)
        return 0.0 if x == 0 else x
    if x is None or isinstance(x, (str, int, bool)):
        return x
    if hasattr(x, "tolist"):
        return plain(x.tolist())
    raise TypeError(type(x))


def canonical(x):
    return json.dumps(
        plain(x), sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


def digest(x):
    return hashlib.sha256(canonical(x)).hexdigest()


def is_hash(x):
    return isinstance(x, str) and re.fullmatch("[0-9a-f]{64}", x) is not None


def freeze(x):
    if isinstance(x, Mapping):
        return MappingProxyType({label(k): freeze(v) for k, v in x.items()})
    if isinstance(x, (list, tuple)):
        return tuple(freeze(i) for i in x)
    if isinstance(x, Record):
        return x
    if is_dataclass(x):
        return freeze(plain(x))
    if hasattr(x, "tolist"):
        return freeze(x.tolist())
    return plain(x)


class Record:
    __slots__ = ()

    def __post_init__(self):
        for f in fields(self):
            object.__setattr__(self, f.name, freeze(getattr(self, f.name)))

    def to_dict(self):
        return plain(self)

    def to_json(self):
        return canonical(self).decode()


class Absence(StrEnum):
    CONFIRMED_ABSENT = "CONFIRMED_ABSENT"
    UNSPECIFIED = "UNSPECIFIED"
    ATTACHMENT_ZERO = "ATTACHMENT_ZERO"


UNITS = {
    "m": ("mm", 1000),
    "cm": ("mm", 10),
    "N": ("kN", 0.001),
    "kPa": ("Pa", 1000),
    "MPa": ("Pa", 1000000),
    "t": ("kg", 1000),
}


@dataclass(frozen=True, slots=True)
class RequirementField(Record):
    value: object
    unit: str
    provenance: str
    applicability: str = "APPLICABLE"
    locked_by: str | None = None
    absence: Absence | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        label(self.unit)
        label(self.provenance)
        label(self.applicability)
        if self.locked_by is not None:
            label(self.locked_by)
        if self.absence is not None:
            object.__setattr__(self, "absence", Absence(self.absence))
            if self.absence == Absence.ATTACHMENT_ZERO:
                require(number(self.value) == 0, "attachment needs explicit zero")
            else:
                require(self.value is None, "absence cannot imply a quantity")
        else:
            require(self.value is not None, "missing absence state")

    def normalized(self):
        value = self.value
        unit, factor = UNITS.get(self.unit, (self.unit, 1))
        if type(value) in (float, int):
            value = float(Decimal(str(value)) * Decimal(str(factor)))
            number(value)
        elif value is not None:
            require(self.unit in ("1", "enum", "bool", "text"), "nonnumeric quantity")
        return {
            "value": value,
            "unit": unit,
            "applicability": self.applicability,
            "locked_by": self.locked_by,
            "absence": self.absence,
        }


@dataclass(frozen=True, slots=True)
class Approval(Record):
    actor: str
    action: str
    timestamp: str
    previous_sha256: str
    subject_sha256: str
    signature_hex: str

    def payload(self):
        return {k: v for k, v in self.to_dict().items() if k != "signature_hex"}


@dataclass(frozen=True, slots=True)
class RequirementVersion(Record):
    entries: Mapping[str, RequirementField]
    change_log: tuple[Approval, ...] = ()

    def __post_init__(self):
        Record.__post_init__(self)
        require(
            isinstance(self.entries, Mapping)
            and self.entries
            and all(isinstance(v, RequirementField) for v in self.entries.values()),
            "typed entries",
        )
        for k, v in self.constraints.items():
            if k in ("operating_load_kn", "rated_capacity_kn"):
                require(
                    v["unit"] == "kN" and (v["value"] is None or number(v["value"]) >= 0), "load in kN"
                )
        require(all(isinstance(x, Approval) for x in self.change_log), "approval type")

    @property
    def constraints(self):
        return {k: v.normalized() for k, v in self.entries.items()}

    def load(self, key):
        e = self.entries.get(key)
        if e and e.applicability == "APPLICABLE" and e.absence is None:
            return e.normalized()["value"]

    @property
    def operating_load_kn(self):
        return self.load("operating_load_kn")

    @property
    def rated_capacity_kn(self):
        return self.load("rated_capacity_kn")

    @property
    def requirement_sha256(self):
        return digest(self)

    @property
    def normalized_constraints_sha256(self):
        return digest(self.constraints)

    def signed(self, actor, action, timestamp, private_key):
        """Ed25519. Key custody and trusted actor registry are caller responsibilities."""
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        require(isinstance(private_key, Ed25519PrivateKey), "Ed25519 required")
        event = Approval(
            label(actor),
            label(action),
            label(timestamp),
            digest(self.change_log),
            digest(self.entries),
            "",
        )
        event = replace(event, signature_hex=private_key.sign(canonical(event.payload())).hex())
        return replace(self, change_log=(*self.change_log, event))

    def verify_log(self, trusted_keys):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        if not self.change_log or self.change_log[-1].subject_sha256 != digest(self.entries):
            return False
        for i, e in enumerate(self.change_log):
            key = trusted_keys.get(e.actor)
            if not isinstance(key, Ed25519PublicKey) or e.previous_sha256 != digest(self.change_log[:i]):
                return False
            try:
                key.verify(bytes.fromhex(e.signature_hex), canonical(e.payload()))
            except (ValueError, TypeError, InvalidSignature):
                return False
        return True

    @classmethod
    def from_dict(cls, d):
        return cls(
            {k: RequirementField(**v) for k, v in d["entries"].items()},
            tuple(Approval(**x) for x in d["change_log"]),
        )


@dataclass(frozen=True, slots=True)
class Member(Record):
    member_id: str
    group: str
    panel: str
    end_nodes: tuple[int, int]
    section_H_B_t: tuple[float, float, float]
    local_axis_angle_deg: float
    material_grade: str
    family: str = "RHS"
    flange_mm: float | None = None
    local_z: tuple = ()
    mode: str = "frame"

    def __post_init__(self):
        Record.__post_init__(self)
        for x in (self.member_id, self.group, self.panel, self.material_grade, self.mode):
            label(x)
        require(
            len(self.end_nodes) == 2 and all(type(i) == int and i > 0 for i in self.end_nodes),
            "end nodes",
        )
        h, b, t = map(number, self.section_H_B_t)
        require(self.family in ("RHS", "BOX", "CHS", "CSOLID", "RECT", "I") and min(h, b) > 0, "section")
        if self.family in ("RECT", "CSOLID"):
            require(t == 0, "solid section")
        else:
            tf = t if self.flange_mm is None else number(self.flange_mm)
            require(0 < 2 * tf < h and 0 < t and t * (1 if self.family == "I" else 2) < b, "wall")
        if self.family in ("CSOLID", "CHS"):
            require(h == b, "diameter")
        if self.local_z:
            require(
                len(self.local_z) == 3 and math.isclose(math.hypot(*self.local_z), 1, abs_tol=1e-6),
                "axis",
            )
        object.__setattr__(self, "section_H_B_t", tuple(map(float, (h, b, t))))
        object.__setattr__(self, "local_axis_angle_deg", float(number(self.local_axis_angle_deg)) % 360)


@dataclass(frozen=True, slots=True)
class Support(Record):
    node_id: int
    station_mm: float
    boundary_types: tuple[str, ...]

    def __post_init__(self):
        Record.__post_init__(self)
        require(
            type(self.node_id) == int
            and self.node_id > 0
            and self.boundary_types
            and set(self.boundary_types) <= {"UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"},
            "support",
        )
        object.__setattr__(self, "station_mm", float(number(self.station_mm)))
        object.__setattr__(self, "boundary_types", tuple(sorted(set(self.boundary_types))))


@dataclass(frozen=True, slots=True)
class PhysicalDesignVersion(Record):
    bridge_profile: Mapping
    nodes: tuple
    members: tuple[Member, ...]
    supports: tuple[Support, ...]
    joint_details: Mapping
    rigid_links: tuple = ()
    attachments: tuple = ()

    def __post_init__(self):
        Record.__post_init__(self)
        require(self.nodes and all(len(p) == 3 for p in self.nodes), "3-D nodes")
        require(
            isinstance(self.bridge_profile, Mapping)
            and isinstance(self.joint_details, Mapping)
            and self.bridge_profile
            and self.members
            and self.supports,
            "empty design",
        )
        for record in (self.bridge_profile, self.joint_details):
            require(
                not set(record).intersection(
                    {
                        "prompt",
                        "constraints",
                        "provenance",
                        "preference",
                        "brief",
                        "wheel_kn",
                        "locked_by",
                        "payload_kn",
                        "source_sha256",
                    }
                ),
                "nonphysical design metadata",
            )
        require(
            all(isinstance(m, Member) for m in self.members)
            and all(isinstance(s, Support) for s in self.supports),
            "typed graph",
        )
        object.__setattr__(self, "nodes", tuple(tuple(float(number(x)) for x in p) for p in self.nodes))
        object.__setattr__(self, "members", tuple(sorted(self.members, key=lambda m: m.member_id)))
        object.__setattr__(self, "supports", tuple(sorted(self.supports, key=lambda s: s.node_id)))
        object.__setattr__(self, "rigid_links", tuple(sorted(self.rigid_links)))

    @property
    def physics_sha256(self):
        return digest(self)

    @classmethod
    def from_dict(cls, d):
        return cls(
            **dict(
                d,
                members=[Member(**m) for m in d["members"]],
                supports=[Support(**s) for s in d["supports"]],
            )
        )

    @classmethod
    def from_vehicle_design(cls, vehicle, bridge_case=None, *, graph=None):
        from .adapters import vehicle_graph

        return vehicle_graph(vehicle, bridge_case, graph)

    @classmethod
    def from_canonical_case(cls, case):
        from .adapters import canonical_graph

        return canonical_graph(case)


class Fidelity(StrEnum):
    L0_GEOMETRY = "L0_GEOMETRY"
    L1_FAST_BEAM = "L1_FAST_BEAM"
    L2_CONTACT_PLATE_SWEPT = "L2_CONTACT_PLATE_SWEPT"
    L3_NATIVE_ANSYS_SHELL = "L3_NATIVE_ANSYS_SHELL"


class Boundary(StrEnum):
    WALKING_SINGLE_UZ = "WALKING_SINGLE_UZ"
    BRAKING_MULTI_UZ = "BRAKING_MULTI_UZ"


@dataclass(frozen=True, slots=True)
class ComputationVersion(Record):
    fidelity: Fidelity
    boundary: Boundary
    load_case_schema: Mapping
    solver_version: str
    measurement_protocol: str
    norm_contract_id: str
    mandatory_margins: tuple[str, ...] = ("stress", "arm", "bay", "rated_capacity")

    def __post_init__(self):
        Record.__post_init__(self)
        object.__setattr__(self, "fidelity", Fidelity(self.fidelity))
        object.__setattr__(self, "boundary", Boundary(self.boundary))
        for key in (self.solver_version, self.measurement_protocol, self.norm_contract_id):
            label(key)
        require(
            isinstance(self.load_case_schema, Mapping)
            and self.load_case_schema
            and all(isinstance(s, Mapping) for s in self.load_case_schema.values())
            and isinstance(self.mandatory_margins, tuple)
            and self.mandatory_margins
            and all(label(k) for k in self.mandatory_margins),
            "computation schema",
        )
        for k, s in self.load_case_schema.items():
            if "rated_test_kn" in s:
                require(
                    k not in ("LC1", "LC5", "LC5+", "LC5-") and number(s["rated_test_kn"]) > 0,
                    "rated test must be a payload case",
                )

    @property
    def computation_sha256(self):
        return digest(self)


@dataclass(frozen=True, slots=True)
class ResultReceipt(Record):
    receipt_id: str
    requirement_sha256: str
    physics_sha256: str
    computation_sha256: str
    artifact_sha256: Mapping
    solver_exit_code: int | None
    force_residual_n: float | None
    moment_residual_nmm: float | None
    margins: Mapping
    unverified_items: tuple[str, ...]
    human_sign_off: Mapping
    receipt_sha256: str = ""
    rated_test_kn: float | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        label(self.receipt_id)
        require(
            isinstance(self.unverified_items, tuple) and all(label(k) for k in self.unverified_items),
            "unverified items must be explicit",
        )
        for m in (self.artifact_sha256, self.margins, self.human_sign_off):
            require(isinstance(m, Mapping), "receipt mapping")
        for v in (
            *self.margins.values(),
            self.force_residual_n,
            self.moment_residual_nmm,
            self.rated_test_kn,
        ):
            if v is not None:
                number(v)
        require(self.solver_exit_code is None or type(self.solver_exit_code) == int, "exit code")
        require(all(v is not None for v in self.margins.values()), "missing numeric margin")

    def computed_hash(self):
        return digest({k: v for k, v in self.to_dict().items() if k != "receipt_sha256"})

    @property
    def valid_seal(self):
        return (
            self.receipt_sha256 == self.computed_hash()
            and bool(self.artifact_sha256)
            and all(
                is_hash(h)
                for h in (
                    self.requirement_sha256,
                    self.physics_sha256,
                    self.computation_sha256,
                    *self.artifact_sha256.values(),
                )
            )
        )

    @classmethod
    def issue(cls, req, phys, comp, **kwargs):
        r = cls(
            requirement_sha256=req.requirement_sha256,
            physics_sha256=phys.physics_sha256,
            computation_sha256=comp.computation_sha256,
            **kwargs,
        )
        return replace(r, receipt_sha256=r.computed_hash())
