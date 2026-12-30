"""Frozen JSON-serializable schemas & E-drive storage guardrails for M4 SHELL181 submodeling.

Units are strictly locked to ``mm-N-MPa-tonne-s``.
All default and validated ANSYS run/tmp directories live off ``C:`` drive
(defaulting to ``E:\\ANSYS_APDL_Workspace\\runs`` and ``E:\\ANSYS_APDL_Workspace\\tmp``).
All outputs permanently carry ``engineering_release=False``.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .weld_fatigue import WeldFatigueAssessment

SCHEMA_VERSION = "M4-SUBMODEL-R2R3-2"

DEFAULT_ANSYS_WORKSPACE = r"E:\ANSYS_APDL_Workspace"
DEFAULT_ANSYS_RUNS_DIR = r"E:\ANSYS_APDL_Workspace\runs"
DEFAULT_ANSYS_TMP_DIR = r"E:\ANSYS_APDL_Workspace\tmp"

UNITS_MM_N_MPA_TONNE_S = "mm-N-MPa-tonne-s"

JOINT_KIND_HAUNCHED_FISHBELLY = "haunched_fishbelly_root_portal"
JOINT_KIND_SPATIAL_XZ_STAY = "spatial_xz_portal_stay_node"
JOINT_KIND_DFM_BOLTED_SPLICE = "dfm_bolted_splice_flange"
VALID_JOINT_KINDS = (
    JOINT_KIND_HAUNCHED_FISHBELLY,
    JOINT_KIND_SPATIAL_XZ_STAY,
    JOINT_KIND_DFM_BOLTED_SPLICE,
)

PROVENANCE_SCREENING_NOTICE = (
    "Reference screening only. As-welded steel uses full signed hot-spot ranges "
    "and an assumed detail FAT class. Modified Goodman is confined to unwelded "
    "parent material. No certified life or engineering release."
)
REFERENCE_SCREENING_WARNING_LABEL = "reference_screening_only (non-certified material data)"

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_VALID_AXES = ("X", "Y", "Z")
_APDL_CM_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")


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


def _validate_vec3(vec: tuple[float, float, float], label: str) -> None:
    _require(
        isinstance(vec, tuple) and len(vec) == 3 and all(_is_finite_number(v) for v in vec),
        f"invalid 3-vector for {label}: {vec!r}",
    )


def _validate_bounds(
    bounds: tuple[tuple[float, float, float], tuple[float, float, float]],
    label: str,
) -> None:
    _require(
        isinstance(bounds, tuple) and len(bounds) == 2,
        f"invalid bounds tuple for {label}",
    )
    lo, hi = bounds
    _validate_vec3(lo, f"{label}.lo")
    _validate_vec3(hi, f"{label}.hi")
    _require(
        all(float(hi[i]) >= float(lo[i]) - 1e-9 for i in range(3)),
        f"inverted bounds for {label}: lo={lo}, hi={hi}",
    )


def require_non_c_drive_path(path: str | Path, label: str = "workdir") -> Path:
    """Strictly reject any path targeting ``C:`` drive (raw, UNC-prefixed, or resolved)."""
    raw = str(path).strip()
    _require(bool(raw), f"{label} must be a non-empty path")

    normalized = raw.replace("/", "\\")
    stripped = normalized
    for prefix in ("\\\\?\\", "\\\\.\\"):
        if stripped.startswith(prefix):
            stripped = stripped[len(prefix) :]

    if len(stripped) >= 2 and stripped[1] == ":" and stripped[0].upper() == "C":
        raise ValueError(
            f"[C-DRIVE BLOCKED] Refusing C: drive path for ANSYS {label}: {raw!r}. "
            f"Use {DEFAULT_ANSYS_RUNS_DIR} or {DEFAULT_ANSYS_TMP_DIR}."
        )

    resolved = Path(raw).expanduser().resolve()
    if resolved.drive.upper() == "C:":
        raise ValueError(
            f"[C-DRIVE BLOCKED] Refusing resolved C: drive path for ANSYS {label}: {resolved}. "
            f"Use {DEFAULT_ANSYS_RUNS_DIR} or {DEFAULT_ANSYS_TMP_DIR}."
        )
    return resolved


def _to_plain(obj: Any) -> Any:
    """Recursively convert dataclasses, tuples, Paths, mappings, and arrays to JSON primitives."""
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
    """Return canonical UTF-8 bytes matching ``ansys_compiler.encode``."""
    return canonical_json(obj).encode("utf-8")


def canonical_sha256(obj: Any) -> str:
    """Return deterministic SHA-256 hex digest over canonical JSON encoding."""
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


@dataclass(frozen=True)
class MaterialElasticProps:
    """Isotropic linear-elastic material constants in ``mm-N-MPa-tonne-s``."""

    grade: str
    family: str
    E_mpa: float
    nu: float
    rho_t_mm3: float
    fy_mpa: float
    allowable_mpa: float
    haz_factor: float = 1.0

    def __post_init__(self) -> None:
        _require(bool(self.grade.strip()), "material grade must be non-empty")
        _require(
            self.family in ("steel", "aluminum"),
            f"unsupported structural material family: {self.family!r}",
        )
        _require(
            _is_finite_number(self.E_mpa) and self.E_mpa > 0.0,
            "E_mpa must be finite and > 0",
        )
        _require(
            _is_finite_number(self.nu) and 0.0 < self.nu < 0.5,
            "nu must be in (0, 0.5)",
        )
        _require(
            _is_finite_number(self.rho_t_mm3) and self.rho_t_mm3 > 0.0,
            "rho_t_mm3 must be finite and > 0",
        )
        _require(
            _is_finite_number(self.fy_mpa) and self.fy_mpa > 0.0,
            "fy_mpa must be finite and > 0",
        )
        _require(
            _is_finite_number(self.allowable_mpa) and 0.0 < self.allowable_mpa <= self.fy_mpa,
            "allowable_mpa must be in (0, fy_mpa]",
        )
        _require(
            _is_finite_number(self.haz_factor) and 0.0 < self.haz_factor <= 1.0,
            "haz_factor must be in (0, 1]",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


Point = tuple[float, float, float]


@dataclass(frozen=True)
class FabricatedTube:
    """R1 analytical endpoints, section orientation and physical end planes, in local mm."""

    part: str
    kind: str
    section_mm: Point
    axis_mm: tuple[Point, Point]
    height_direction: Point
    end_planes: tuple[tuple[Point, Point], tuple[Point, Point]]
    material: str
    mode: str = ""

    def __post_init__(self):
        _validate_vec3(self.section_mm, "tube section")
        h, b, t = self.section_mm
        _require(0 < 2 * t < min(h, b), "invalid tube wall")
        _require(len(self.axis_mm) == len(self.end_planes) == 2, "missing R1 axes or planes")
        for p in (*self.axis_mm, self.height_direction):
            _validate_vec3(p, self.part)
        for p, normal in self.end_planes:
            _validate_vec3(p, self.part)
            _validate_vec3(normal, self.part)
            _require(math.isclose(math.hypot(*normal), 1.0, abs_tol=1e-7), "invalid end normal")
        _require(math.dist(*self.axis_mm) > 0 and bool(self.part), "degenerate tube")
        _require(math.isclose(math.hypot(*self.height_direction), 1.0, abs_tol=1e-7),
                 "invalid section direction")
        a, b = self.axis_mm
        residual = math.fsum((b[i] - a[i]) * self.height_direction[i] for i in range(3))
        _require(abs(residual) <= 1e-7 * math.dist(a, b), "RHS axis and height are not orthogonal")


@dataclass(frozen=True)
class FabricatedPlate:
    """R1 polygon on the first face and its extrusion vector. Axis-aligned blocks are prisms too."""

    part: str
    kind: str
    vertices_mm: tuple[Point, ...]
    extrusion_mm: Point
    material: str
    parent: str = ""
    side: int = 0

    def __post_init__(self):
        _require(len(self.vertices_mm) in (3, 4) and bool(self.part), "invalid R1 plate")
        for point in (*self.vertices_mm, self.extrusion_mm):
            _validate_vec3(point, self.part)
        _require(self.thickness_mm > 0, "zero plate extrusion")

    @property
    def thickness_mm(self):
        return math.hypot(*self.extrusion_mm)

    @property
    def bounds_mm(self):
        return tuple(tuple(fn(p[i] for p in self.vertices_mm) + fn(0.0, self.extrusion_mm[i])
                           for i in range(3)) for fn in (min, max))


@dataclass(frozen=True)
class SubmodelJointSpec:
    """Target Level-3 innovative joint specification for local ``SHELL181`` submodeling."""

    design_id: str
    structural_graph_sha256: str
    joint_kind: str
    cut_plane_bounds_mm: tuple[tuple[float, float, float], tuple[float, float, float]]
    plate_thickness_mm: float
    weld_leg_mm: float
    material_grade: str
    mesh_size_mm: float
    units: str = UNITS_MM_N_MPA_TONNE_S
    joint_id: str = ""
    joint_origin_global_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    chord_section_mm: tuple[float, float, float] = (160.0, 80.0, 10.0)
    branch_section_mm: tuple[float, float, float] = (120.0, 80.0, 8.0)
    secondary_thickness_mm: float = 8.0
    haunch_depth_delta_mm: float = 0.0
    portal_stay_mode: str = "none"
    stay_angle_deg: float = 45.0
    material_props: MaterialElasticProps | None = None
    zone_materials: tuple[tuple[str, str], ...] = ()
    engineering_release: bool = False
    leg_section_mm: tuple[float, float, float] | None = None
    chord_part: str = ""
    leg_part: str = ""
    stay_part: str = ""
    # Local centrelines, relative to the chord reference point.
    stay_axis_mm: tuple[tuple[float, float, float], ...] = ()
    flange_thickness_mm: float = 0.0
    bolt_diameter_mm: float = 0.0
    segment_lengths_mm: tuple[float, ...] = ()
    chords: tuple[FabricatedTube, ...] = ()
    leg: FabricatedTube | None = None
    stays: tuple[FabricatedTube, ...] = ()
    plates: tuple[FabricatedPlate, ...] = ()
    bolt_centers_mm: tuple[tuple[float, float], ...] = ()
    bolt_parts: tuple[str, ...] = ()
    bolt_material: str = ""
    bore_diameter_mm: float = 0.0
    washer_outer_diameter_mm: float = 0.0
    bolt_preload_n: float = 0.0
    friction_coefficient: float = 0.30
    diaphragm_thickness_mm: float = 0.0
    doubler_thickness_mm: float = 0.0
    detail_materials: tuple[MaterialElasticProps, ...] = ()
    fabrication_sha256: str = ""
    dfm_screen_passed: bool | None = None
    reference_screening_only: bool = True

    @property
    def ribs(self):
        return tuple(p for p in self.plates if p.kind == "flange rib")

    @property
    def base_plate(self):
        return next((p for p in self.plates if p.kind == "portal base plate"), None)

    @property
    def bolt_count(self):
        return len(self.bolt_centers_mm)

    def __post_init__(self) -> None:
        _require(bool(self.design_id.strip()), "design_id must be non-empty")
        _validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        _require(
            self.joint_kind in VALID_JOINT_KINDS,
            f"unsupported joint_kind {self.joint_kind!r}; expected one of {VALID_JOINT_KINDS}",
        )
        _validate_bounds(self.cut_plane_bounds_mm, "cut_plane_bounds_mm")
        lo, hi = self.cut_plane_bounds_mm
        _require(
            all(float(hi[i]) - float(lo[i]) > 1.0 for i in range(3)),
            "cut_plane_bounds_mm must span positive non-degenerate X/Y/Z volume",
        )
        _require(
            _is_finite_number(self.plate_thickness_mm) and self.plate_thickness_mm > 0.0,
            "plate_thickness_mm must be finite and > 0",
        )
        _require(
            _is_finite_number(self.weld_leg_mm) and self.weld_leg_mm > 0.0,
            "weld_leg_mm must be finite and > 0",
        )
        _require(bool(self.material_grade.strip()), "material_grade must be non-empty")
        _require(
            _is_finite_number(self.mesh_size_mm) and self.mesh_size_mm > 0.0,
            "mesh_size_mm must be finite and > 0",
        )
        _require(
            self.mesh_size_mm <= 0.4 * self.plate_thickness_mm + 1e-9,
            f"mesh_size_mm ({self.mesh_size_mm}) must be <= 0.4 * plate_thickness_mm "
            f"({0.4 * self.plate_thickness_mm:.4f}) near weld toe",
        )
        _require(
            self.units == UNITS_MM_N_MPA_TONNE_S,
            f"units must be strictly locked to {UNITS_MM_N_MPA_TONNE_S!r}",
        )
        _validate_vec3(self.joint_origin_global_mm, "joint_origin_global_mm")
        for sec, name in (
            (self.chord_section_mm, "chord_section_mm"),
            (self.branch_section_mm, "branch_section_mm"),
        ):
            _validate_vec3(sec, name)
            _require(
                sec[0] > 0.0 and sec[1] > 0.0 and 0.0 < 2.0 * sec[2] < min(sec[0], sec[1]),
                f"invalid RHS dimensions in {name}: {sec}",
            )
        _require(
            _is_finite_number(self.secondary_thickness_mm) and self.secondary_thickness_mm > 0.0,
            "secondary_thickness_mm must be > 0",
        )
        _require(self.reference_screening_only is True, "reference screening only")
        _validate_sha256(self.fabrication_sha256, "fabrication_sha256")
        _require(bool(self.chords) and self.chord_part == self.chords[0].part
                 and self.chord_section_mm == self.chords[0].section_mm, "R1 chord mismatch")
        _require(self.dfm_screen_passed is None or type(self.dfm_screen_passed) is bool, "invalid DFM state")
        _require(self.secondary_thickness_mm == self.branch_section_mm[2], "secondary wall mismatch")
        stock = (*self.chords, *self.stays, *self.plates) + ((self.leg,) if self.leg else ())
        part_ids = [p.part for p in stock] + list(self.bolt_parts)
        _require(len(part_ids) == len(set(part_ids)), "duplicate R1 member")
        grades = {p.grade for p in self.detail_materials}
        _require(len(grades) == len(self.detail_materials) and {p.material for p in stock} <= grades,
                 "unresolved R1 material")
        for thickness in (self.diaphragm_thickness_mm, self.doubler_thickness_mm):
            _require(_is_finite_number(thickness) and thickness >= 0, "invalid stiffener")
        if self.joint_kind != JOINT_KIND_DFM_BOLTED_SPLICE:
            _require(self.leg is not None and self.leg_part == self.leg.part
                     and self.leg_section_mm == self.leg.section_mm and len(self.chords) == 1,
                     "R1 portal leg mismatch")
            for name, count in (("portal base plate", 1),
                                ("portal diaphragm", 2 if self.diaphragm_thickness_mm else 0),
                                ("flange doubler", 1 if self.doubler_thickness_mm else 0),
                                ("cheek doubler", 2 if self.doubler_thickness_mm else 0)):
                _require(sum(p.kind == name for p in self.plates) == count, f"R1 {name} count")
            _require(not self.bolt_count and not self.bolt_parts and not self.ribs,
                     "unexpected fastener at portal")
            lower, upper = self.base_plate.bounds_mm
            _require(self.base_plate.thickness_mm == 16 and lower[1] == self.chord_section_mm[0]/2+self.doubler_thickness_mm
                     and upper[1] == self.leg.end_planes[0][0][1] and lower[0] == -upper[0] and lower[2] == -upper[2],
                     "R1 base plate geometry or seat mismatch")
            if self.joint_kind == JOINT_KIND_HAUNCHED_FISHBELLY:
                _require(not self.stays and self.branch_section_mm == self.leg_section_mm,
                         "unexpected root extension")
        _require(
            _is_finite_number(self.haunch_depth_delta_mm) and self.haunch_depth_delta_mm >= 0.0,
            "haunch_depth_delta_mm must be finite and >= 0",
        )
        _require(
            _is_finite_number(self.stay_angle_deg) and 5.0 <= self.stay_angle_deg <= 85.0,
            "stay_angle_deg must be in [5, 85] degrees",
        )
        if self.material_props is not None:
            _require(
                self.material_props.grade == self.material_grade,
                "material_props.grade must match material_grade",
            )
        _require(
            math.isclose(self.plate_thickness_mm, self.chord_section_mm[2]),
            "plate_thickness_mm must match the chord wall",
        )
        if self.leg_section_mm is not None:
            _validate_vec3(self.leg_section_mm, "leg_section_mm")
            h, w, t = self.leg_section_mm
            _require(0 < 2 * t < min(h, w), "invalid leg_section_mm")
        if self.joint_kind == JOINT_KIND_SPATIAL_XZ_STAY:
            _require(
                self.leg_section_mm is not None and len(self.stay_axis_mm) == 2,
                "spatial stay requires separate leg section and actual stay axis",
            )
            _require(tuple(v.mode for v in self.stays) ==
                     ("transverse_x", "transverse_x", "longitudinal_z")
                     and self.stay_axis_mm == self.stays[2].axis_mm
                     and self.stay_part == self.stays[2].part, "missing physical A or Z stay")
            left, right, _ = self.stays
            _require(tuple((-x, y, z) for x, y, z in left.axis_mm) == right.axis_mm
                     and left.axis_mm[0][0] < 0 and left.axis_mm[1][0] == 0
                     and all(v.section_mm == self.branch_section_mm for v in self.stays),
                     "R1 A-frame or stay section mismatch")
            a, b = self.stay_axis_mm
            _validate_vec3(a, "stay root")
            _validate_vec3(b, "stay end")
            _require(
                abs(a[0]) < 1e-6 and abs(b[0]) < 1e-6 and b[1] > a[1] and b[2] < a[2],
                "expected a rising longitudinal stay on the negative Z side",
            )
            angle = math.degrees(math.atan2(b[1] - a[1], a[2] - b[2]))
            _require(
                math.isclose(angle, self.stay_angle_deg, abs_tol=1e-6) and b[2] < lo[2] < a[2],
                "stay angle or cut does not match the physical axis",
            )
        if self.joint_kind == JOINT_KIND_DFM_BOLTED_SPLICE:
            _require(len(self.chords) == 2 and self.chords[0].part != self.chords[1].part,
                     "two separate R1 members required")
            _require(self.flange_thickness_mm in (20.0, 25.0) and self.bolt_diameter_mm == 20
                     and self.bore_diameter_mm == 22 and self.bolt_count == len(self.bolt_parts) == len(set(self.bolt_parts)) == 4
                     and any(p.grade == self.bolt_material and p.family == "steel" for p in self.detail_materials)
                     and set(self.bolt_centers_mm) == {(y, z) for y in (-60, 60) for z in (-80, 80)},
                     "R1 flange thickness, bore or M20 pattern mismatch")
            flanges = [p for p in self.plates if p.kind == "bolted splice flange"]
            _require(len(flanges) == 2 and {p.side for p in flanges} == {-1, 1}
                     and all(p.thickness_mm == self.flange_thickness_mm for p in flanges),
                     "missing R1 flange pair")
            h, w, t = self.branch_section_mm
            for plate in flanges:
                expected = ((min(0, plate.side * t), -h / 2, -w / 2), (max(0, plate.side * t), h / 2, w / 2))
                _require(plate.bounds_mm == expected, "R1 flange dimensions differ from plate stock")
            _require(len(self.ribs) == 4 and all(r.thickness_mm == 10 for r in self.ribs)
                     and all({r.side for r in self.ribs if r.parent == p.part} == {-1, 1}
                             for p in flanges), "R1 PL10 rib mismatch")
            _require(_is_finite_number(self.bolt_preload_n) and self.bolt_preload_n > 0
                     and self.friction_coefficient == 0.30
                     and self.bore_diameter_mm < self.washer_outer_diameter_mm < 50.0,
                     "invalid M20 preload, washer or friction")
            _require(
                self.material_props is not None and self.material_props.family == "steel",
                "steel end plates require a steel chord",
            )
            _require(
                all(
                    _is_finite_number(x) and x > 0 for x in (self.flange_thickness_mm, self.bolt_diameter_mm)
                ),
                "missing flange thickness or bolt diameter",
            )
            _require(
                math.isclose(self.flange_thickness_mm, self.branch_section_mm[2])
                and math.isclose(self.flange_thickness_mm, self.secondary_thickness_mm),
                "inconsistent end plate thickness",
            )
            _require(
                len(self.segment_lengths_mm) >= 2
                and all(_is_finite_number(x) and 0 < x <= 12500 for x in self.segment_lengths_mm),
                "DFM segment lengths must be in (0, 12500] mm",
            )
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class CutBoundaryNodeDOF:
    """Single global ``BEAM188`` cut-boundary station's 6-DOF displacement/rotation payload."""

    station_name: str
    cut_axis: str
    cut_coord_mm: float
    center_mm: tuple[float, float, float]
    ux_mm: float
    uy_mm: float
    uz_mm: float
    rotx_rad: float
    roty_rad: float
    rotz_rad: float
    bounding_box_mm: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None

    def __post_init__(self) -> None:
        _require(
            bool(_APDL_CM_NAME_RE.match(self.station_name)),
            f"station_name must be a valid APDL component identifier (<=32 chars): {self.station_name!r}",
        )
        _require(
            self.cut_axis in _VALID_AXES,
            f"cut_axis must be one of {_VALID_AXES}, got {self.cut_axis!r}",
        )
        _require(_is_finite_number(self.cut_coord_mm), "cut_coord_mm must be finite")
        _validate_vec3(self.center_mm, f"{self.station_name}.center_mm")
        for val, lbl in (
            (self.ux_mm, "ux_mm"),
            (self.uy_mm, "uy_mm"),
            (self.uz_mm, "uz_mm"),
            (self.rotx_rad, "rotx_rad"),
            (self.roty_rad, "roty_rad"),
            (self.rotz_rad, "rotz_rad"),
        ):
            _require(_is_finite_number(val), f"{self.station_name}.{lbl} must be finite")
        if self.bounding_box_mm is not None:
            _validate_bounds(self.bounding_box_mm, f"{self.station_name}.bounding_box_mm")

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class BoundaryDisplacementTransfer:
    """6-DOF beam cut-boundary nodal displacement/rotation transfer from global ``BEAM188``."""

    design_id: str
    structural_graph_sha256: str
    load_case_id: str
    stations: tuple[CutBoundaryNodeDOF, ...]
    global_model_source: str = "m2_core.mechanics Timoshenko"
    units: str = UNITS_MM_N_MPA_TONNE_S
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(bool(self.design_id.strip()), "design_id must be non-empty")
        _validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        _require(bool(self.load_case_id.strip()), "load_case_id must be non-empty")
        _require(
            isinstance(self.stations, tuple) and len(self.stations) >= 2,
            "BoundaryDisplacementTransfer requires at least 2 cut-boundary stations",
        )
        names = [s.station_name for s in self.stations]
        _require(
            len(set(names)) == len(names),
            f"duplicate cut-boundary station names: {names}",
        )
        _require(
            self.units == UNITS_MM_N_MPA_TONNE_S,
            f"units must be locked to {UNITS_MM_N_MPA_TONNE_S!r}",
        )
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class SingularityScreeningResult:
    """Stress singularity proximity screening against rigid constraints / point loads."""

    peak_xyz_mm: tuple[float, float, float]
    peak_seqv_mpa: float
    min_distance_mm: float
    threshold_mm: float
    nearest_constraint: str
    singularity_suspected: bool
    advisory: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _validate_vec3(self.peak_xyz_mm, "peak_xyz_mm")
        _require(_is_finite_number(self.peak_seqv_mpa), "peak_seqv_mpa must be finite")
        _require(
            _is_finite_number(self.min_distance_mm) and self.min_distance_mm >= 0.0,
            "min_distance_mm must be finite and >= 0",
        )
        _require(
            _is_finite_number(self.threshold_mm) and self.threshold_mm > 0.0,
            "threshold_mm must be finite and > 0",
        )
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class HotspotExtrapolationResult:
    """IIW Type-A weld-toe hotspot extrapolation (0.4t/1.0t linear & optional quadratic)."""

    method: str
    plate_thickness_mm: float
    sigma_04t_mpa: float
    sigma_10t_mpa: float
    sigma_hs_linear_mpa: float
    governing_sigma_hs_mpa: float
    sigma_09t_mpa: float | None = None
    sigma_14t_mpa: float | None = None
    sigma_hs_quadratic_mpa: float | None = None
    singularity_screening: SingularityScreeningResult | None = None
    singularity_suspected: bool = False
    units: str = UNITS_MM_N_MPA_TONNE_S
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(
            self.method in ("iiw_linear_04t_10t", "iiw_quadratic_04t_09t_14t"),
            f"unsupported hotspot method: {self.method!r}",
        )
        _require(
            _is_finite_number(self.plate_thickness_mm) and self.plate_thickness_mm > 0.0,
            "plate_thickness_mm must be > 0",
        )
        for val, lbl in (
            (self.sigma_04t_mpa, "sigma_04t_mpa"),
            (self.sigma_10t_mpa, "sigma_10t_mpa"),
            (self.sigma_hs_linear_mpa, "sigma_hs_linear_mpa"),
            (self.governing_sigma_hs_mpa, "governing_sigma_hs_mpa"),
        ):
            _require(_is_finite_number(val), f"{lbl} must be finite")
        for val, lbl in (
            (self.sigma_09t_mpa, "sigma_09t_mpa"),
            (self.sigma_14t_mpa, "sigma_14t_mpa"),
            (self.sigma_hs_quadratic_mpa, "sigma_hs_quadratic_mpa"),
        ):
            if val is not None:
                _require(_is_finite_number(val), f"{lbl} must be finite")
        _require(
            self.units == UNITS_MM_N_MPA_TONNE_S,
            f"units must be locked to {UNITS_MM_N_MPA_TONNE_S!r}",
        )
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class CustomSNMaterial:
    """Explicit caller-supplied S-N & Goodman parameters (never fabricated)."""

    name: str
    uts_mpa: float
    endurance_limit_mpa: float
    basquin_a_mpa: float | None = None
    basquin_b: float | None = None
    knee_cycles: float = 2.0e6
    iiw_fat_class_mpa: float = 90.0
    gb3811_k3_basic_mpa: float = 45.0
    gb3811_k4_basic_mpa: float = 27.0
    provenance_source: str = "caller_supplied_custom_sn"

    def __post_init__(self) -> None:
        _require(bool(self.name.strip()), "CustomSNMaterial.name must be non-empty")
        _require(
            _is_finite_number(self.uts_mpa) and self.uts_mpa > 0.0,
            "uts_mpa must be finite and > 0",
        )
        _require(
            _is_finite_number(self.endurance_limit_mpa) and 0.0 < self.endurance_limit_mpa < self.uts_mpa,
            "endurance_limit_mpa must be in (0, uts_mpa)",
        )
        if self.basquin_a_mpa is not None:
            _require(
                _is_finite_number(self.basquin_a_mpa) and self.basquin_a_mpa > 0.0,
                "basquin_a_mpa must be > 0",
            )
        if self.basquin_b is not None:
            _require(
                _is_finite_number(self.basquin_b) and self.basquin_b < 0.0,
                "basquin_b must be < 0",
            )
        _require(
            _is_finite_number(self.knee_cycles) and self.knee_cycles > 0.0,
            "knee_cycles must be > 0",
        )
        _require(
            _is_finite_number(self.iiw_fat_class_mpa) and self.iiw_fat_class_mpa > 0.0,
            "iiw_fat_class_mpa must be > 0",
        )
        _require(
            _is_finite_number(self.gb3811_k3_basic_mpa) and self.gb3811_k3_basic_mpa > 0.0,
            "gb3811_k3_basic_mpa must be > 0",
        )
        _require(
            _is_finite_number(self.gb3811_k4_basic_mpa) and self.gb3811_k4_basic_mpa > 0.0,
            "gb3811_k4_basic_mpa must be > 0",
        )
        _require(
            bool(self.provenance_source.strip()),
            "provenance_source must be non-empty",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class GoodmanFatigueAssessment:
    """Unwelded parent-material appendix only. Legacy reference ratios have no decision role."""

    material_grade: str
    sigma_max_mpa: float
    sigma_min_mpa: float
    sigma_mean_mpa: float
    sigma_alt_mpa: float
    stress_range_mpa: float
    stress_ratio_r: float | None
    uts_mpa: float
    endurance_limit_mpa: float
    sigma_alt_eq_mpa: float | None
    n_f: float | None
    static_overload: bool
    gb3811_k3_allowable_range_mpa: float
    gb3811_k3_range_ratio: float
    gb3811_k3_safety_factor: float | None
    gb3811_k4_allowable_range_mpa: float
    gb3811_k4_range_ratio: float
    gb3811_k4_safety_factor: float | None
    iiw_fat_class_mpa: float
    iiw_fat_range_ratio: float
    iiw_fat_safety_factor: float | None
    passed_goodman_screening: bool
    reference_screening_only: bool
    material_provenance_warning: str
    provenance_notice: str = PROVENANCE_SCREENING_NOTICE
    units: str = UNITS_MM_N_MPA_TONNE_S
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(bool(self.material_grade.strip()), "material_grade must be non-empty")
        for val, lbl in (
            (self.sigma_max_mpa, "sigma_max_mpa"),
            (self.sigma_min_mpa, "sigma_min_mpa"),
            (self.sigma_mean_mpa, "sigma_mean_mpa"),
            (self.sigma_alt_mpa, "sigma_alt_mpa"),
            (self.stress_range_mpa, "stress_range_mpa"),
            (self.uts_mpa, "uts_mpa"),
            (self.endurance_limit_mpa, "endurance_limit_mpa"),
            (self.gb3811_k3_allowable_range_mpa, "gb3811_k3_allowable_range_mpa"),
            (self.gb3811_k3_range_ratio, "gb3811_k3_range_ratio"),
            (self.gb3811_k4_allowable_range_mpa, "gb3811_k4_allowable_range_mpa"),
            (self.gb3811_k4_range_ratio, "gb3811_k4_range_ratio"),
            (self.iiw_fat_class_mpa, "iiw_fat_class_mpa"),
            (self.iiw_fat_range_ratio, "iiw_fat_range_ratio"),
        ):
            _require(_is_finite_number(val), f"{lbl} must be finite")
        for opt_val, lbl in (
            (self.stress_ratio_r, "stress_ratio_r"),
            (self.sigma_alt_eq_mpa, "sigma_alt_eq_mpa"),
            (self.n_f, "n_f"),
            (self.gb3811_k3_safety_factor, "gb3811_k3_safety_factor"),
            (self.gb3811_k4_safety_factor, "gb3811_k4_safety_factor"),
            (self.iiw_fat_safety_factor, "iiw_fat_safety_factor"),
        ):
            if opt_val is not None:
                _require(_is_finite_number(opt_val), f"{lbl} must be finite when set")
        _require(
            self.provenance_notice == PROVENANCE_SCREENING_NOTICE,
            "provenance_notice must retain mandatory screening disclaimer",
        )
        if self.reference_screening_only:
            _require(
                REFERENCE_SCREENING_WARNING_LABEL in self.material_provenance_warning,
                "reference_screening_only assessments must carry explicit non-certified warning",
            )
        _require(
            self.units == UNITS_MM_N_MPA_TONNE_S,
            f"units must be locked to {UNITS_MM_N_MPA_TONNE_S!r}",
        )
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class ApdlLintReport:
    """Offline static audit report for generated ANSYS 18.0 APDL scripts."""

    passed: bool
    checks: tuple[tuple[str, bool], ...]
    errors: tuple[str, ...]
    warnings: tuple[str, ...] = ()
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )
        if self.passed:
            _require(len(self.errors) == 0, "passed lint report cannot have errors")
        else:
            _require(len(self.errors) > 0, "failed lint report must list errors")

    @property
    def checks_dict(self) -> dict[str, bool]:
        return dict(self.checks)

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class ReactionEquilibriumCheck:
    """Cut-boundary static reaction closure summary from APDL ``FSUM``."""

    total_force_n: tuple[float, float, float]
    total_moment_nmm: tuple[float, float, float]
    primary_force_n: tuple[float, float, float]
    primary_moment_nmm: tuple[float, float, float]
    max_force_residual_n: float
    max_moment_residual_nmm: float
    equilibrium_ok: bool
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _validate_vec3(self.total_force_n, "total_force_n")
        _validate_vec3(self.total_moment_nmm, "total_moment_nmm")
        _validate_vec3(self.primary_force_n, "primary_force_n")
        _validate_vec3(self.primary_moment_nmm, "primary_moment_nmm")
        _require(
            _is_finite_number(self.max_force_residual_n) and self.max_force_residual_n >= 0.0,
            "max_force_residual_n must be >= 0",
        )
        _require(
            _is_finite_number(self.max_moment_residual_nmm) and self.max_moment_residual_nmm >= 0.0,
            "max_moment_residual_nmm must be >= 0",
        )
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)


@dataclass(frozen=True)
class SubmodelAssessmentReport:
    """End-to-end offline post-processing bundle from ``results_summary.txt``."""

    schema: str
    design_id: str
    structural_graph_sha256: str
    joint_kind: str
    max_usum_mm: float
    peak_seqv_mpa: float
    peak_xyz_mm: tuple[float, float, float]
    reaction_equilibrium: ReactionEquilibriumCheck
    hotspot: HotspotExtrapolationResult
    welded_fatigue: WeldFatigueAssessment
    governing_path: str
    parent_material_reference: GoodmanFatigueAssessment | None
    report_sha256: str
    reference_screening_only: bool = True
    units: str = UNITS_MM_N_MPA_TONNE_S
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.schema == SCHEMA_VERSION, f"schema must be {SCHEMA_VERSION!r}")
        _validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        _validate_sha256(self.report_sha256, "report_sha256")
        _require(self.reference_screening_only is True and self.welded_fatigue.engineering_release is False,
                 "welded assessment is screening only")
        _require(
            self.joint_kind in VALID_JOINT_KINDS,
            f"unsupported joint_kind: {self.joint_kind!r}",
        )
        _require(_is_finite_number(self.max_usum_mm), "max_usum_mm must be finite")
        _require(_is_finite_number(self.peak_seqv_mpa), "peak_seqv_mpa must be finite")
        _validate_vec3(self.peak_xyz_mm, "peak_xyz_mm")
        _require(
            self.units == UNITS_MM_N_MPA_TONNE_S,
            f"units must be locked to {UNITS_MM_N_MPA_TONNE_S!r}",
        )
        _require(
            self.engineering_release is False,
            "engineering_release MUST remain False",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)
