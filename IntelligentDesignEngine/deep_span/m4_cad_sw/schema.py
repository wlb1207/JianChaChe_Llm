"""Frozen JSON-serializable schemas & storage guardrails for M4 SolidWorks CAD IR.

Native documents use MMGS. The IR records mm, degrees and SI mass in kg for SOLIDWORKS 2018 SP0.
All outputs are non-engineering-release (``engineering_release=False``) and
strictly prohibited from targeting ``C:`` drive.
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


DEFAULT_WORKSPACE_ROOT = r"E:\SolidWorks_CAD_Workspace"
DEFAULT_MODELS_DIR = r"E:\SolidWorks_CAD_Workspace\models\r2_flagships"
DEFAULT_EXPORTS_DIR = r"E:\SolidWorks_CAD_Workspace\exports\r2_flagships"
DEFAULT_TMP_DIR = r"E:\SolidWorks_CAD_Workspace\tmp"
SW_PYTHON = r"E:\SolidWorks_CAD_Workspace\.venv\Scripts\python.exe"
SW_EXE = r"D:\sw\SOLIDWORKS\SLDWORKS.exe"
MATERIALS = {"Q355B": 7850, "Q460C": 7850, "6082-T6": 2700,
             "6061-T6": 2700, "304_SS": 7930, "G10": 1850, "EPDM": 1150, "reference": 2400}

UNITS_MMGS = "MMGS"
SW_VERSION_TARGET = "SOLIDWORKS 2018 SP0"

VALID_SECTION_PROFILES = (
    "RHS",
    "BOX",
    "PLATE",
    "ROUND",
    "FLAT",
    "I_BEAM",
    "CONTOUR_PLATE",
)

VALID_MATE_TYPES = (
    "Fix",
    "Lock",
    "Coincident",
    "Concentric",
    "Distance",
    "Parallel",
)

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_RAW_SW_DIM_RE = re.compile(r"^D\d+(?:@|$)", re.IGNORECASE)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def is_raw_sw_dimension_name(name: str) -> bool:
    """Return True if ``name`` is an unsemantic auto-generated SW dim like ``D1@Sketch1``."""
    return bool(_RAW_SW_DIM_RE.match(str(name).strip()))


def require_non_c_drive_path(path: str | Path, label: str = "output_path") -> Path:
    """Confine CAD paths, including symlink and junction targets, to the E workspace."""
    raw = str(path).strip()
    _require(bool(raw), f"{label} must be a non-empty path")

    normalized = raw.replace("/", "\\")
    stripped = normalized
    for prefix in ("\\\\?\\", "\\\\.\\"):
        if stripped.startswith(prefix):
            stripped = stripped[len(prefix):]

    if len(stripped) >= 2 and stripped[1] == ":" and stripped[0].upper() == "C":
        raise ValueError(
            f"Storage guardrail blocked C: drive path for {label}: {raw!r}. "
            f"Use {DEFAULT_WORKSPACE_ROOT}."
        )

    resolved = Path(raw).expanduser().resolve()
    if resolved.drive.upper() == "C:":
        raise ValueError(
            f"Storage guardrail blocked resolved C: drive path for {label}: {resolved}. "
            f"Use {DEFAULT_WORKSPACE_ROOT}."
        )
    root = Path(DEFAULT_WORKSPACE_ROOT)
    _require(root.resolve() == root.absolute() and resolved.is_relative_to(root.absolute()),
             f"{label} must be inside {DEFAULT_WORKSPACE_ROOT}")
    return resolved


def cad_path(path: str | Path, root: str, suffix: str = "") -> Path:
    target = require_non_c_drive_path(path)
    _require(target.is_relative_to(Path(root)) and
             (not suffix or target.suffix.lower() == suffix.lower()),
             f"Expected {suffix} under {root}, got {target}")
    return target


def _to_plain(obj: Any) -> Any:
    """Recursively convert dataclasses, tuples, Paths, mappings, and numpy arrays to JSON primitives."""
    if is_dataclass(obj) and not isinstance(obj, type):
        if isinstance(obj, SwAssemblyManifest):
            return obj.to_dict()  # include precisely the fields covered by the original seal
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
        _require(math.isfinite(obj), "non-finite float in canonical payload")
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


def _validate_sha256(value: str, label: str) -> None:
    _require(isinstance(value, str) and bool(_HEX64_RE.match(value)), f"invalid SHA-256 for {label}: {value!r}")


def _validate_vec3(vec: tuple[float, float, float], label: str) -> None:
    _require(len(vec) == 3 and all(_is_finite_number(v) for v in vec), f"invalid 3-vector for {label}")


def _validate_bounds(bounds: tuple[tuple[float, float, float], tuple[float, float, float]], label: str) -> None:
    _require(len(bounds) == 2, f"invalid bounds tuple for {label}")
    lo, hi = bounds
    _validate_vec3(lo, f"{label}.lo")
    _validate_vec3(hi, f"{label}.hi")
    _require(all(hi[i] >= lo[i] - 1e-9 for i in range(3)), f"inverted bounds for {label}")


def _tuples(value):
    return tuple(_tuples(v) for v in value) if isinstance(value, (tuple, list)) else value


@dataclass(frozen=True)
class SwPartSpec:
    """Deduplicated ``.SLDPRT`` structural member or plate specification (MMGS)."""

    part_key: str
    file_name: str
    part_path: str
    kind: str
    group: str
    zone: str
    section_profile: str
    section_callout: str
    origin_mm: tuple[float, float, float]
    axis_direction: tuple[float, float, float]
    length_mm: float
    section_height_mm: float
    section_width_mm: float
    wall_thickness_mm: float
    material_grade: str
    density_kg_m3: float
    volume_mm3: float
    unit_mass_kg: float
    semantic_dimensions: tuple[tuple[str, float, str], ...]
    instance_count: int
    instance_ids: tuple[str, ...]
    joint_callout: str = "weld"
    bore_count: int = 0
    end_cut_angle_deg: float = 0.0
    # Local XY loops (outer first), extruded along +Z. Z=0 is the member midpoint.
    contours_mm: tuple[tuple[tuple[float, float], ...], ...] = ()
    extrusion_mm: float = 0.0
    # The two independent cap equations are z = +/- depth/2 + sx*x + sy*y.
    miter_slopes: tuple[float, float] = (0.0, 0.0)
    miter_slopes_y: tuple[float, float] = (0.0, 0.0)
    # x, y, diameter, depth from positive Z end face. Counterbores may be nested.
    holes_mm: tuple[tuple[float, float, float, float], ...] = ()
    removed_volume_mm3: float = 0.0
    part_no: str = ""
    standard_code: str = ""
    section_spec: str = ""
    stock_length_mm: float = 0.
    cut_angles_deg: tuple[float, float] = (0.,0.)
    weld_grade: str = ""
    coating_spec: str = ""
    fastener_grade: str = ""
    tolerance_spec: str = ""
    norm_clause_ids: tuple[str, ...] = ()
    ref_only: bool = False
    bom_exclude: bool = False
    reference_name: str = ""
    fixing_count: int = 0
    plate_end_axis: int | None = None
    part_sha256: str = ""
    engineering_release: bool = False
    axis_length_mm: float = 0.
    finished_overall_length_mm: float = 0.
    miter_orientation: str = ""
    saw_blank_length_mm: float = 0.
    corrosion_env: str = ""
    mfg_drawing_id: str = ""

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must be False")
        _require(bool(self.part_key.strip()), "part_key must be non-empty")
        _require(self.file_name.upper().endswith(".SLDPRT"), f"file_name must end with .SLDPRT: {self.file_name}")
        target = cad_path(self.part_path, DEFAULT_MODELS_DIR, ".SLDPRT")
        _require(target.name == self.file_name and target.stem == self.part_key,
                 "part path, file name and key must agree")
        _require(self.material_grade in MATERIALS and math.isclose(
            self.density_kg_m3, MATERIALS[self.material_grade], abs_tol=1e-5),
            "unsupported grade or density mismatch")
        _require(len(self.holes_mm) == self.bore_count, "hole count mismatch")
        _require(all(len(h) == 4 and all(_is_finite_number(v) for v in h) and
                     h[2] > 0 and 0 < h[3] <= self.extrusion_mm + 1e-6 for h in self.holes_mm),
                 "invalid hole dimensions")
        _require(len(self.miter_slopes) == 2 and all(map(_is_finite_number, self.miter_slopes))
                 and len(self.miter_slopes_y) == 2 and all(map(_is_finite_number, self.miter_slopes_y))
                 and self.removed_volume_mm3 >= 0, "invalid cut")
        # A signed zero is not a cut direction. Keep in-memory CSV and drawing
        # labels byte-identical to an isolated export of the canonical JSON.
        for key in ("miter_slopes", "miter_slopes_y"):
            object.__setattr__(self, key, tuple(v or 0.0 for v in getattr(self, key)))
        _require(self.material_grade != "reference" or self.group.startswith("11_"),
                 "reference density is for excluded bridge solids only")
        for loop in self.contours_mm:
            _require(len(loop) >= 3 and all(len(point) == 2 and all(
                _is_finite_number(x) for x in point) for point in loop), "invalid contour")
        _require(
            self.section_profile in VALID_SECTION_PROFILES,
            f"unsupported section_profile: {self.section_profile!r}",
        )
        _validate_vec3(self.origin_mm, "origin_mm")
        _validate_vec3(self.axis_direction, "axis_direction")
        norm = math.sqrt(sum(c * c for c in self.axis_direction))
        _require(abs(norm - 1.0) <= 1e-4, f"axis_direction must be unit vector, norm={norm}")
        for name, val in (
            ("length_mm", self.length_mm),
            ("section_height_mm", self.section_height_mm),
            ("section_width_mm", self.section_width_mm),
            ("wall_thickness_mm", self.wall_thickness_mm),
            ("density_kg_m3", self.density_kg_m3),
            ("volume_mm3", self.volume_mm3),
            ("unit_mass_kg", self.unit_mass_kg),
        ):
            _require(_is_finite_number(val) and float(val) > 0.0, f"{name} must be positive finite, got {val}")
        _require(bool(self.material_grade.strip()), "material_grade must be non-empty")
        _require(len(self.semantic_dimensions) > 0, f"semantic_dimensions required for {self.part_key}")
        for dim_name, dim_val, dim_unit in self.semantic_dimensions:
            _require(bool(dim_name.strip()), "empty semantic dimension name")
            _require(
                not is_raw_sw_dimension_name(dim_name),
                f"raw SolidWorks dimension name forbidden: {dim_name!r}",
            )
            _require(_is_finite_number(dim_val) and float(dim_val) >= 0.0, f"invalid dim value: {dim_name}={dim_val}")
            _require(dim_unit in ("mm", "deg", "count"), f"unsupported unit {dim_unit!r} for {dim_name}")
        _require(_is_finite_number(self.extrusion_mm) and self.extrusion_mm > 0, "invalid extrusion")
        _require(bool(self.contours_mm) == (self.section_profile != "ROUND"), "missing or unexpected outline")
        _require(_is_finite_number(self.removed_volume_mm3) and
                 bool(self.bore_count) == bool(self.removed_volume_mm3), "inconsistent drill volume")
        _require(len({dim[0] for dim in self.semantic_dimensions}) == len(self.semantic_dimensions),
                 "duplicate semantic dimension")
        _require(self.instance_count >= 1 and len(self.instance_ids) == self.instance_count, "instance_count mismatch")
        if self.part_sha256:
            _validate_sha256(self.part_sha256, "part_sha256")
        ref = self.group.startswith(("10_","11_"))
        legacy_r2 = (
            not any((self.part_no, self.standard_code, self.section_spec, self.weld_grade,
                     self.coating_spec, self.fastener_grade, self.tolerance_spec, self.norm_clause_ids,
                     self.reference_name))
            and self.stock_length_mm == 0.0 and self.cut_angles_deg == (0., 0.)
            and not self.ref_only and not self.bom_exclude
            and self.plate_end_axis is None
        )
        if not legacy_r2:
            from .manufacturing import norm_gates
            if self.kind in norm_gates.DRAWING_PLATES:
                _require(self.plate_end_axis in (0,1) and len(self.contours_mm)==1, "missing drawing datum")
                norm_gates.drilled_plate_gate(self.kind,self.contours_mm[0],self.holes_mm,
                                              self.extrusion_mm,self.plate_end_axis)
            _require(self.ref_only is ref and self.bom_exclude is ref and
                     bool(self.reference_name)==ref,"inconsistent reference/BOM role")
            _require(all((self.part_no,self.standard_code,self.section_spec,self.weld_grade,
                          self.coating_spec,self.fastener_grade,self.tolerance_spec,self.norm_clause_ids))
                     and all(isinstance(v,str) and v.strip() for v in self.norm_clause_ids)
                     and _is_finite_number(self.stock_length_mm) and self.stock_length_mm>0
                     and len(self.cut_angles_deg)==2 and all(_is_finite_number(a) and
                        0<=a<=90 for a in self.cut_angles_deg) and self.fixing_count>=0,
                     "incomplete manufacturing properties")

        from .fabrication import drawing_id, part_cut
        from .manufacturing import DFT_UM, normalize_corrosion_env, r2_attributes
        # Upgrade unversioned R2/V4 parts from their actual local cap equations.
        # A supplied cut record, on the other hand, must agree in every field.
        expected = part_cut(self)
        if not any((self.axis_length_mm, self.finished_overall_length_mm,
                    self.saw_blank_length_mm, self.miter_orientation)):
            upgrade = r2_attributes(self, expected) if legacy_r2 else expected
            for key, value in upgrade.items():
                object.__setattr__(self, key, value)
        else:
            _require(all(_is_finite_number(v) for v in (self.axis_length_mm,
                         self.finished_overall_length_mm, self.saw_blank_length_mm)) and
                     all(getattr(self, k) == v for k, v in expected.items()),
                     "cut record differs from physical geometry")
        env = self.corrosion_env or next(
            (k for k in DFT_UM if f" {k} DFT " in self.coating_spec), "inland")
        env = normalize_corrosion_env(env)
        if self.coating_spec and self.coating_spec != "N/A":
            _require(f" {env} DFT {DFT_UM[env]} um" in self.coating_spec, "coating declaration mismatch")
        object.__setattr__(self, "corrosion_env", env)
        ident = drawing_id(self)
        _require(not self.mfg_drawing_id or self.mfg_drawing_id == ident, "fabrication drawing ID mismatch")
        object.__setattr__(self, "mfg_drawing_id", ident)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, corrosion_env=None) -> SwPartSpec:
        """Decode legacy parts without changing their sealed wire representation."""
        values = {k: _tuples(v) for k, v in data.items()}
        new = {"axis_length_mm", "finished_overall_length_mm", "saw_blank_length_mm", "miter_orientation"}
        if new.intersection(values):
            _require(new <= values.keys() and all(values[k] for k in new), "incomplete cut record")
        if corrosion_env and "corrosion_env" not in values and " DFT " not in values.get("coating_spec", ""):
            values["corrosion_env"] = corrosion_env
        part = cls(**values)
        if "mfg_drawing_id" in data:
            _require(data["mfg_drawing_id"] == part.mfg_drawing_id, "fabrication drawing ID mismatch")
        if not new.intersection(data):
            object.__setattr__(part, "_legacy_keys", frozenset(data))
            object.__setattr__(part, "_legacy_values", {
                k:_to_plain(v) for k,v in data.items() if _tuples(v) != getattr(part,k)})
        return part

    def sealed_dict(self):
        """Preserve the original assembly seal and native template cache identity."""
        row = self.to_dict()
        if hasattr(self, "_legacy_keys"):
            row.update(_to_plain(self._legacy_values))
            return {k: row[k] for k in self._legacy_keys}
        return row

    def custom_properties_map(self) -> dict[str, str]:
        from .manufacturing import part_properties
        return part_properties(self)

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class SwComponentInstance:
    """Placed ``.SLDASM`` component occurrence with rigid SE(3) world transform (mm)."""

    instance_id: str
    component_name: str
    part_key: str
    kind: str
    group: str
    zone: str
    material_grade: str
    world_origin_mm: tuple[float, float, float]
    world_axis_direction: tuple[float, float, float]
    transform_4x4: tuple[tuple[float, float, float, float], ...]
    world_bounds_mm: tuple[tuple[float, float, float], tuple[float, float, float]]
    grounded: bool = False
    mate_parent_id: str = ""

    def __post_init__(self) -> None:
        _require(bool(self.instance_id.strip()), "instance_id must be non-empty")
        _require(bool(self.component_name.strip()), "component_name must be non-empty")
        _require(bool(self.part_key.strip()), "part_key must be non-empty")
        _validate_vec3(self.world_origin_mm, "world_origin_mm")
        _validate_vec3(self.world_axis_direction, "world_axis_direction")
        norm = math.sqrt(sum(c * c for c in self.world_axis_direction))
        _require(abs(norm - 1.0) <= 1e-4, f"world_axis_direction must be unit vector, norm={norm}")
        _require(
            len(self.transform_4x4) == 4 and all(len(row) == 4 for row in self.transform_4x4),
            "transform_4x4 must be 4x4",
        )
        _require(
            all(_is_finite_number(v) for row in self.transform_4x4 for v in row),
            "non-finite transform_4x4",
        )
        _validate_bounds(self.world_bounds_mm, "world_bounds_mm")
        t = self.transform_4x4
        _require(tuple(t[3]) == (0, 0, 0, 1) and all(
            abs(t[i][3] - self.world_origin_mm[i]) <= 1e-5 for i in range(3)),
            "inconsistent SE(3) translation")
        a, b, c = (row[:3] for row in t[:3])
        det = sum(a[i] * (b[(i+1)%3]*c[(i+2)%3] - b[(i+2)%3]*c[(i+1)%3]) for i in range(3))
        _require(abs(det - 1) < 1e-7 and all(abs(sum(t[i][k]*t[j][k] for k in range(3))
                 - int(i == j)) < 1e-7 for i in range(3) for j in range(3)), "invalid SE(3) rotation")

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class SwMateSpec:
    """Explicit SolidWorks assembly geometric mate linking components in MMGS."""

    mate_id: str
    mate_type: str
    component_a: str
    component_b: str | None
    entity_a: str
    entity_b: str
    value_mm: float = 0.0
    alignment: str = "Aligned"
    connection_note: str = ""

    def __post_init__(self) -> None:
        _require(bool(self.mate_id.strip()), "mate_id must be non-empty")
        _require(self.mate_type in VALID_MATE_TYPES, f"unsupported mate_type: {self.mate_type!r}")
        _require(bool(self.component_a.strip()), "component_a must be non-empty")
        if self.mate_type == "Fix":
            _require(self.component_b is None, "Fix mate must have component_b=None")
        else:
            _require(bool(self.component_b and self.component_b.strip()), f"{self.mate_type} requires component_b")
            _require(self.component_a != self.component_b, f"self-mate forbidden on {self.component_a}")
        _require(bool(self.entity_a.strip()) and bool(self.entity_b.strip()), "mate entities must be non-empty")
        _require(_is_finite_number(self.value_mm) and float(self.value_mm) >= 0.0, "value_mm must be finite >= 0")
        _require(self.alignment in ("Aligned", "AntiAligned", "Closest"), f"invalid alignment: {self.alignment!r}")

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class SwAssemblyManifest:
    """Deterministic ``Level3Graph`` -> SOLIDWORKS 2018 general assembly manifest."""

    design_id: str
    structural_graph_sha256: str
    cut_list_sha256: str
    manifest_sha256: str
    topology_tags: dict[str, Any]
    datum_anchor_id: str
    assembly_file: str
    step_export_file: str
    parts: tuple[SwPartSpec, ...]
    instances: tuple[SwComponentInstance, ...]
    mates: tuple[SwMateSpec, ...]
    expected_mass_kg: float
    expected_bounds_mm: tuple[tuple[float, float, float], tuple[float, float, float]]
    preflight_summary: dict[str, Any]
    physics_sha256: str | None = None
    units: str = UNITS_MMGS
    sw_version_target: str = SW_VERSION_TARGET
    workspace_root: str = DEFAULT_WORKSPACE_ROOT
    schema_version: str = "m4_cad_sw.r2"
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must be False")
        _require(self.units == UNITS_MMGS, f"units must be MMGS, got {self.units!r}")
        _require(bool(self.design_id.strip()), "design_id must be non-empty")
        _validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        _validate_sha256(self.cut_list_sha256, "cut_list_sha256")
        _validate_sha256(self.manifest_sha256, "manifest_sha256")
        if self.physics_sha256 is not None:
            _validate_sha256(self.physics_sha256, "physics_sha256")
        require_non_c_drive_path(self.workspace_root, label="workspace_root")
        cad_path(self.assembly_file, DEFAULT_MODELS_DIR, ".SLDASM")
        cad_path(self.step_export_file, DEFAULT_EXPORTS_DIR, ".STEP")
        _require(re.fullmatch(r"[A-Za-z0-9_-]+", self.design_id) is not None, "unsafe design_id")
        _require(Path(self.assembly_file).stem == self.design_id == Path(self.step_export_file).stem,
                 "assembly and STEP names must match design_id")
        _require(self.sw_version_target == SW_VERSION_TARGET, "wrong target version")
        for key in ("framing_mode", "web_topology", "portal_stays", "material_zones"):
            _require(key in self.topology_tags, f"topology_tags missing required key: {key}")
        _require(len(self.parts) > 0 and len(self.instances) > 0, "manifest must contain parts and instances")
        _require(len(self.mates) > 0, "manifest must contain explicit mates")
        _require(_is_finite_number(self.expected_mass_kg) and self.expected_mass_kg > 0.0, "expected_mass_kg must be > 0")
        _validate_bounds(self.expected_bounds_mm, "expected_bounds_mm")

        part_keys = {p.part_key for p in self.parts}
        instance_ids = {inst.instance_id for inst in self.instances}
        _require(len(part_keys) == len(self.parts) and len(instance_ids) == len(self.instances),
                 "duplicate parts or instances")
        _require(len({inst.component_name for inst in self.instances}) == len(self.instances),
                 "duplicate component name")
        _require(all(p.engineering_release is False for p in self.parts), "part release drift")
        usage = {}
        for inst in self.instances:
            usage.setdefault(inst.part_key, []).append(inst.instance_id)
        _require(all(sorted(usage.get(p.part_key, ())) == sorted(p.instance_ids) for p in self.parts),
                 "part usage differs from instances")
        _require(all(Path(p.part_path).parent == Path(self.assembly_file).parent/"parts" for p in self.parts),
                 "part references outside the assembly parts folder")
        fixed = {i.instance_id for i in self.instances if i.grounded}
        anchors = [m.component_a for m in self.mates if m.mate_type == "Fix"]
        _require(anchors == [self.datum_anchor_id] and fixed == {self.datum_anchor_id},
                 "one datum required")
        _require(len(self.mates) == len(self.instances) and
                 all(m.component_a in instance_ids and (not m.component_b or m.component_b in instance_ids)
                     and m.mate_type in ("Fix", "Lock") for m in self.mates),
                 "invalid rigid placement plan")
        _require({m.component_b for m in self.mates if m.mate_type != "Fix"} == instance_ids-fixed,
                 "missing or duplicated placement")
        _require(self.datum_anchor_id in instance_ids, "datum_anchor_id missing from instances")
        _require(all(inst.part_key in part_keys for inst in self.instances), "instance references unknown part_key")
        _require(
            any(m.mate_type == "Fix" and m.component_a == self.datum_anchor_id for m in self.mates),
            "datum_anchor_id must have an explicit Fix mate",
        )

    def custom_properties_map(self) -> dict[str, str]:
        """Return canonical SolidWorks custom file properties bound to this manifest."""
        from .manufacturing import assembly_properties
        props: dict[str, str] = {
            "design_id": self.design_id,
            "structural_graph_sha256": self.structural_graph_sha256,
            "cut_list_sha256": self.cut_list_sha256,
            "manifest_sha256": self.manifest_sha256,
            "units": self.units,
            "sw_version_target": self.sw_version_target,
            "engineering_release": "false",
        }
        if self.physics_sha256 is not None:
            props["physics_sha256"] = self.physics_sha256
        props.update(assembly_properties(self.design_id,self.parts,all(p.ref_only for p in self.parts)))
        return props

    @classmethod
    def from_json(cls, text: str) -> SwAssemblyManifest:
        """Validate the compiler seal before consuming any paths in the COM interpreter."""
        data = json.loads(text)
        digest = data.pop("manifest_sha256")
        _require(canonical_sha256(data) == digest, "invalid manifest seal")
        _require(data["schema_version"] == "m4_cad_sw.r2", "unsupported manifest schema")
        from .manufacturing import corrosion_from
        source = data["preflight_summary"].get("source_details", {})
        env = corrosion_from(source, source.get("norm_contract"), source.get("contract"))
        data["parts"] = tuple(SwPartSpec.from_dict(obj, corrosion_env=env) for obj in data["parts"])
        legacy_instances = all("mate_parent_id" not in obj for obj in data["instances"])
        for key, model in (("instances", SwComponentInstance), ("mates", SwMateSpec)):
            data[key] = tuple(model(**{k: _tuples(v) for k, v in obj.items()}) for obj in data[key])
        data["expected_bounds_mm"] = _tuples(data["expected_bounds_mm"])
        model = cls(**data, manifest_sha256=digest)
        if legacy_instances:
            object.__setattr__(model, "_legacy_instances", True)
        return model

    def to_dict(self) -> dict[str, Any]:
        data = {f.name:_to_plain(getattr(self, f.name)) for f in fields(self) if f.name != "parts"}
        data["parts"] = [p.sealed_dict() for p in self.parts]
        if getattr(self, "_legacy_instances", False):
            for row in data["instances"]:
                row.pop("mate_parent_id")
        return data

    def to_json(self) -> str:
        return canonical_json(self)


@dataclass(frozen=True)
class SwReadbackAudit:
    """Close-and-reopen readback verification audit for a compiled SolidWorks assembly."""

    design_id: str
    assembly_path: str
    step_path: str
    reopened_from_disk: bool
    units_verified: str
    rebuild_passed: bool
    rebuild_error_count: int | None
    rebuild_warning_count: int | None
    rollback_triggered: bool
    expected_component_count: int
    actual_component_count: int | None
    missing_components: tuple[str, ...]
    unexpected_components: tuple[str, ...]
    expected_bounds_mm: tuple[tuple[float, float, float], tuple[float, float, float]]
    actual_bounds_mm: tuple[tuple[float, float, float], tuple[float, float, float]] | None
    bounds_max_drift_mm: float | None
    expected_mass_kg: float
    actual_mass_kg: float | None
    mass_rel_error: float | None
    mass_tolerance_rel: float
    interference_volume_mm3: float | None
    interference_pairs: tuple[tuple[str, str], ...]
    expected_properties: dict[str, str]
    actual_properties: dict[str, str]
    property_mismatches: dict[str, tuple[str, str]]
    checks: dict[str, bool]
    passed: bool
    failure_reasons: tuple[str, ...]
    audit_sha256: str
    observations: dict[str, Any] | None = None
    engineering_release: bool = False

    def __post_init__(self) -> None:
        _require(self.engineering_release is False, "engineering_release must be False")
        require_non_c_drive_path(self.assembly_path, label="assembly_path")
        require_non_c_drive_path(self.step_path, label="step_path")
        _validate_sha256(self.audit_sha256, "audit_sha256")
        _require(
            self.passed == (all(self.checks.values()) and not self.rollback_triggered and not self.failure_reasons),
            "SwReadbackAudit.passed inconsistent with checks/rollback/failure_reasons",
        )

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    def to_json(self) -> str:
        return canonical_json(self)
