"""Frozen JSON-serializable schemas and canonical SHA-256 provenance sealing for ``l4_delivery``.

Pure Python standard library only (zero ANSYS, OCCT/CadQuery, SolidWorks,
``python-docx``, ``ezdxf``, or heavy physics imports). Every schema permanently
enforces ``engineering_release = False`` and vendor neutrality.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass
import hashlib
import json
import math
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any


ENGINEERING_RELEASE: bool = False
DELIVERY_SCHEMA: str = "L4-DELIVERY-1"
REPLAY_SCHEMA: str = "L4-REPLAY-1"
REPLAY_MODE: str = "ARCHIVED_VERIFIED_REPLAY"
MAX_HIGHWAY_SEGMENT_MM: float = 12500.0

NON_RELEASE_BANNER_ZH: str = "研究验证稿 — 非工程放行文件 (engineering_release: false)"
NON_RELEASE_BANNER_EN: str = (
    "RESEARCH VERIFICATION ARTIFACT — NOT FOR ENGINEERING RELEASE "
    "(engineering_release: false)"
)
EMBODIED_CARBON_NOTICE: str = (
    "所列隐含碳因子均为行业公开参考筛选因子（Reference Screening Factors），"
    "非经第三方认证的 EPD 环境产品声明，仅用于方案比选参考，不作为碳足迹认证或工程放行依据。"
)
SUBMODEL_SCREENING_NOTICE: str = (
    "局部 SHELL181 热点应力与 Goodman 安全系数仅作参考筛选指标（Reference Screening Only），"
    "非经认证的材料 S-N 试验数据或正式疲劳寿命认证。"
)
REPLAY_DISCLOSURE_NOTICE: str = (
    "本归档包运行于 ARCHIVED_VERIFIED_REPLAY（已验证归档无损复现）模式，"
    "所有计算结果与证明文件均来自预先密封的实证归档，不冒充现场实时求解。"
)

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

VALID_SECTION_TYPES: frozenset[str] = frozenset(
    {
        "RHS",
        "HREC",
        "BOX",
        "I",
        "I_BEAM",
        "CTUBE",
        "ROUND",
        "FLAT",
        "PLATE",
        "RECT",
        "CONTOUR_PLATE",
    }
)

_WEB_ZONE_ORDER: tuple[str, ...] = ("root", "mid", "outer")

# Generic corporate/manufacturer markers blocked to keep all artifacts strictly vendor-neutral.
_CORPORATE_MARKER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"重工"),
    re.compile(r"有限公司"),
    re.compile(r"股份有限公司"),
    re.compile(r"机械集团"),
    re.compile(r"\bCo\.?\s*,?\s*Ltd\.?\b", re.IGNORECASE),
    re.compile(r"\bCorp\.?\b", re.IGNORECASE),
    re.compile(r"\bInc\.?\b", re.IGNORECASE),
    re.compile(r"\bGmbH\b", re.IGNORECASE),
    re.compile(r"\bLLC\b"),
)


def require(condition: bool, message: str) -> None:
    """Raise ``ValueError`` when a schema or governance invariant fails."""
    if not condition:
        raise ValueError(message)


def enforce_non_release(value: bool, context: str = "l4_delivery") -> None:
    """Permanently reject any attempt to set ``engineering_release=True``."""
    if value is not False:
        raise ValueError(
            f"Permanent safety invariant violated in {context}: "
            f"engineering_release must be False, got {value!r}."
        )


def enforce_research_tree(value: Any, context: str) -> None:
    """Also enforce the non-release contract inside nested receipts and lists."""
    if isinstance(value, Mapping):
        if "engineering_release" in value:
            enforce_non_release(value["engineering_release"], context)
        for child in value.values():
            enforce_research_tree(child, context)
    elif isinstance(value, (tuple, list)):
        for child in value:
            enforce_research_tree(child, context)


def safe_relative_path(value: str) -> str:
    """A portable POSIX archive name, without alternate streams or Windows drive aliases."""
    rel = require_non_empty_str(value, "relative_path").replace("\\", "/")
    require(":" not in rel and "\0" not in rel and
            all(part not in ("", ".", "..") and part == part.rstrip(" .") for part in rel.split("/")),
            f"Unsafe relative_path: {rel!r}")
    return rel


def is_finite_number(val: Any) -> bool:
    """Return True iff ``val`` is a real finite int/float (excluding bool)."""
    return (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(float(val))
    )


def require_finite(val: Any, name: str) -> float:
    """Validate and return a finite float (normalizing -0.0 to 0.0)."""
    require(is_finite_number(val), f"{name} must be a finite number, got {val!r}")
    fval = float(val)
    return 0.0 if fval == 0.0 else fval


def require_non_negative(val: Any, name: str) -> float:
    """Validate and return a finite float >= 0."""
    fval = require_finite(val, name)
    require(fval >= 0.0, f"{name} must be >= 0, got {fval!r}")
    return fval


def require_positive(val: Any, name: str) -> float:
    """Validate and return a finite float > 0."""
    fval = require_finite(val, name)
    require(fval > 0.0, f"{name} must be > 0, got {fval!r}")
    return fval


def require_non_empty_str(val: Any, name: str) -> str:
    """Validate and return a non-empty string."""
    require(isinstance(val, str) and bool(val.strip()), f"{name} must be a non-empty string")
    return val.strip()


def validate_sha256(value: Any, label: str = "sha256") -> str:
    """Validate and return a lowercase 64-character hex SHA-256 digest."""
    require(
        isinstance(value, str) and bool(_HEX64_RE.match(value)),
        f"invalid SHA-256 hex digest for {label}: {value!r}",
    )
    return value


def find_vendor_markers(text: str, extra_forbidden: Sequence[str] = ()) -> tuple[str, ...]:
    """Return any detected corporate/manufacturer markers in ``text``."""
    hits: list[str] = []
    for pat in _CORPORATE_MARKER_PATTERNS:
        if pat.search(text):
            hits.append(pat.pattern)
    lowered = text.lower()
    for token in extra_forbidden:
        tok = str(token).strip()
        if tok and tok.lower() in lowered:
            hits.append(tok)
    return tuple(hits)


def freeze_value(value: Any) -> Any:
    """Recursively freeze mappings and sequences into immutable JSON-safe objects."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return require_finite(value, "value")
    if isinstance(value, str):
        return value
    if isinstance(value, Path):
        return value.as_posix()
    if is_dataclass(value) and not isinstance(value, type):
        return value
    if isinstance(value, Mapping):
        return MappingProxyType(
            {str(k): freeze_value(value[k]) for k in sorted(value.keys(), key=str)}
        )
    if isinstance(value, (list, tuple)):
        return tuple(freeze_value(v) for v in value)
    if hasattr(value, "item") and callable(value.item):
        return freeze_value(value.item())
    if hasattr(value, "tolist") and callable(value.tolist):
        return freeze_value(value.tolist())
    raise TypeError(f"Unsupported non-JSON-serializable value type: {type(value).__name__}")


def to_plain(obj: Any) -> Any:
    """Recursively convert frozen DTOs, proxies, tuples, and paths to JSON primitives."""
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, int):
        return int(obj)
    if isinstance(obj, float):
        return require_finite(obj, "float")
    if isinstance(obj, str):
        return obj
    if isinstance(obj, Path):
        return obj.as_posix()
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_plain(getattr(obj, f.name)) for f in fields(obj)
                if not f.metadata.get("omit_none") or getattr(obj, f.name) is not None}
    if isinstance(obj, Mapping):
        return {str(k): to_plain(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (tuple, list)):
        return [to_plain(item) for item in obj]
    if hasattr(obj, "item") and callable(obj.item):
        return to_plain(obj.item())
    if hasattr(obj, "tolist") and callable(obj.tolist):
        return to_plain(obj.tolist())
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
    """Return lowercase 64-hex SHA-256 digest over canonical JSON encoding."""
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def sha256_file(path: str | Path) -> str:
    """Compute lowercase 64-hex SHA-256 digest of a file on disk."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found for SHA-256 hashing: {p}")
    digest = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def seal_payload(
    payload: Mapping[str, Any],
    exclude_keys: tuple[str, ...] = (
        "summary_sha256",
        "artifact_sha256",
        "manifest_sha256",
        "result_sha256",
        "receipt_sha256",
    ),
) -> str:
    """Compute canonical SHA-256 seal excluding self-referential digest fields."""
    stripped = {str(k): v for k, v in payload.items() if str(k) not in exclude_keys}
    return canonical_sha256(stripped)


def verify_payload_seal(
    obj: Any,
    seal_field: str,
    exclude_keys: tuple[str, ...] | None = None,
) -> bool:
    """Verify that a frozen DTO or dict matches its declared canonical SHA-256 seal."""
    data = to_plain(obj)
    if not isinstance(data, Mapping):
        return False
    declared = data.get(seal_field)
    if not isinstance(declared, str) or not _HEX64_RE.match(declared):
        return False
    ex = exclude_keys if exclude_keys is not None else (seal_field,)
    return declared == seal_payload(data, exclude_keys=ex)


def compute_provenance_chain_sha256(
    design_id: str,
    structural_graph_sha256: str,
    geometry_sha256: str,
    physics_sha256: str,
    evidence_sha256: str,
) -> str:
    """Bind the five mandatory L4 provenance anchors into one canonical SHA-256 digest."""
    did = require_non_empty_str(design_id, "design_id")
    sg = validate_sha256(structural_graph_sha256, "structural_graph_sha256")
    geo = validate_sha256(geometry_sha256, "geometry_sha256")
    phy = validate_sha256(physics_sha256, "physics_sha256")
    evi = validate_sha256(evidence_sha256, "evidence_sha256")
    return canonical_sha256(
        {
            "design_id": did,
            "structural_graph_sha256": sg,
            "geometry_sha256": geo,
            "physics_sha256": phy,
            "evidence_sha256": evi,
            "engineering_release": False,
        }
    )


def format_web_topology(value: str | Mapping[str, Any]) -> str:
    """Normalize a ``str`` or 3-zone ``Mapping[str, str]`` into a clean canonical label.

    Example: ``{"root": "k_brace", "mid": "x_brace", "outer": "warren"}`` ->
    ``"root:k_brace / mid:x_brace / outer:warren"``.
    """
    if isinstance(value, str):
        return require_non_empty_str(value, "web_topology")
    if isinstance(value, Mapping):
        require(len(value) >= 1, "web_topology mapping must not be empty")
        normalized: dict[str, str] = {}
        for k, v in value.items():
            key = require_non_empty_str(str(k), "web_topology key")
            val = require_non_empty_str(str(v), f"web_topology[{key!r}]")
            normalized[key] = val
        ordered_keys = [k for k in _WEB_ZONE_ORDER if k in normalized] + sorted(
            k for k in normalized if k not in _WEB_ZONE_ORDER
        )
        return " / ".join(f"{k}:{normalized[k]}" for k in ordered_keys)
    raise ValueError(f"web_topology must be a non-empty str or Mapping[str, str], got {type(value).__name__}")


def extract_dfm_weld_angle_deg(dfm: Mapping[str, Any] | None) -> float | None:
    """Extract minimum weld access angle (deg) from either ``l4_delivery`` or ``l4_physics`` DFM dicts.

    Accepts both ``min_weld_access_angle_deg`` and ``min_weld_angle_deg`` (plus
    ``governing_weld_joint.weld_access_angle_deg`` fallback) without silently
    defaulting a valid angle to ``0.0``.
    """
    if not isinstance(dfm, Mapping):
        return None
    for key in ("min_weld_access_angle_deg", "min_weld_angle_deg"):
        val = dfm.get(key)
        if is_finite_number(val):
            return float(val)
    gov = dfm.get("governing_weld_joint")
    if isinstance(gov, Mapping):
        for key in ("weld_access_angle_deg", "min_weld_angle_deg", "angle_deg"):
            val = gov.get(key)
            if is_finite_number(val):
                return float(val)
    return None


def extract_submodel_metrics(sub: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Extract hotspot & Goodman screening values from flat or nested ``m4_submodel`` dicts."""
    if not isinstance(sub, Mapping):
        return None
    hotspot = sub.get("hotspot") if isinstance(sub.get("hotspot"), Mapping) else {}
    goodman = sub.get("goodman") if isinstance(sub.get("goodman"), Mapping) else {}

    def _pick_num(*candidates: Any) -> float | None:
        for val in candidates:
            if is_finite_number(val):
                return float(val)
        return None

    def _pick_str(*candidates: Any, default: str) -> str:
        for val in candidates:
            if isinstance(val, str) and val.strip():
                return val.strip()
        return default

    return {
        "joint_kind": _pick_str(
            sub.get("joint_kind"),
            default="haunched_fishbelly_root_portal",
        ),
        "hotspot_stress_mpa": _pick_num(
            sub.get("hotspot_stress_mpa"),
            hotspot.get("governing_sigma_hs_mpa"),
            hotspot.get("sigma_hs_linear_mpa"),
        ),
        "alternating_stress_mpa": _pick_num(
            sub.get("alternating_stress_mpa"),
            goodman.get("sigma_alt_mpa"),
        ),
        "mean_stress_mpa": _pick_num(
            sub.get("mean_stress_mpa"),
            goodman.get("sigma_mean_mpa"),
        ),
        "goodman_safety_factor": _pick_num(
            sub.get("goodman_safety_factor"),
            goodman.get("n_f"),
        ),
        "screening_notice": _pick_str(
            sub.get("screening_notice"),
            goodman.get("provenance_notice"),
            sub.get("provenance_notice"),
            default=SUBMODEL_SCREENING_NOTICE,
        ),
    }


def _validate_vec3(vec: Sequence[float], label: str) -> tuple[float, float, float]:
    require(len(vec) == 3, f"{label} must have length 3")
    return (
        require_finite(vec[0], f"{label}[0]"),
        require_finite(vec[1], f"{label}[1]"),
        require_finite(vec[2], f"{label}[2]"),
    )


def _validate_vec2(vec: Sequence[float], label: str) -> tuple[float, float]:
    require(len(vec) == 2, f"{label} must have length 2")
    return (
        require_finite(vec[0], f"{label}[0]"),
        require_finite(vec[1], f"{label}[1]"),
    )


@dataclass(frozen=True)
class MemberSpec:
    """Single 3D structural member or deck panel in the delivery input bundle.

    Coordinates follow the deep-span convention (mm):
    - ``X``: transverse span axis (across bridge width)
    - ``Y``: vertical axis (upward)
    - ``Z``: longitudinal travel axis (along bridge)
    """

    member_id: str
    zone: str
    kind: str
    material: str
    section_type: str
    section_dims_mm: tuple[float, ...]
    start_mm: tuple[float, float, float]
    end_mm: tuple[float, float, float]
    quantity: int = 1
    mass_kg_override: float | None = None
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "MemberSpec")
        object.__setattr__(self, "member_id", require_non_empty_str(self.member_id, "member_id"))
        object.__setattr__(self, "zone", require_non_empty_str(self.zone, "zone"))
        object.__setattr__(self, "kind", require_non_empty_str(self.kind, "kind"))
        object.__setattr__(self, "material", require_non_empty_str(self.material, "material"))
        stype = require_non_empty_str(self.section_type, "section_type").upper()
        require(
            stype in VALID_SECTION_TYPES,
            f"Unsupported section_type: {stype!r}",
        )
        object.__setattr__(self, "section_type", stype)
        dims = tuple(require_positive(v, "section_dims_mm") for v in self.section_dims_mm)
        min_dims = 1 if stype == "ROUND" else 2
        require(
            len(dims) >= min_dims,
            f"section_dims_mm requires at least {min_dims} positive dimension(s) for {stype}",
        )
        object.__setattr__(self, "section_dims_mm", dims)
        s = _validate_vec3(self.start_mm, "start_mm")
        e = _validate_vec3(self.end_mm, "end_mm")
        require(math.dist(s, e) > 1e-6, f"Member {self.member_id!r} has zero length")
        object.__setattr__(self, "start_mm", s)
        object.__setattr__(self, "end_mm", e)
        require(isinstance(self.quantity, int) and not isinstance(self.quantity, bool) and self.quantity >= 1,
                "quantity must be a positive int")
        if self.mass_kg_override is not None:
            object.__setattr__(self, "mass_kg_override", require_positive(self.mass_kg_override, "mass_kg_override"))

    def length_mm(self) -> float:
        """Return 3D member centerline length in mm."""
        return float(math.dist(self.start_mm, self.end_mm))

    def section_area_mm2(self) -> float:
        """Return closed-form cross-sectional area in mm^2."""
        st = self.section_type
        d = self.section_dims_mm
        if st in {"RHS", "HREC", "BOX"}:
            require(len(d) >= 3, f"{st} requires (h, b, t) dimensions")
            h, b, t = d[0], d[1], d[2]
            inner_h = max(0.0, h - 2.0 * t)
            inner_b = max(0.0, b - 2.0 * t)
            area = h * b - inner_h * inner_b
            require(area > 0.0, f"Invalid hollow section dimensions {d}")
            return float(area)
        if st in {"I", "I_BEAM"}:
            if len(d) >= 4:
                bf, h, tw, tf = d[0], d[1], d[2], d[3]
                web_h = max(0.0, h - 2.0 * tf)
                return float(2.0 * bf * tf + web_h * tw)
            require(len(d) >= 3, f"{st} section requires (h, b, t) or (bf, h, tw, tf) dimensions")
            h, bf, t = d[0], d[1], d[2]
            web_h = max(0.0, h - 2.0 * t)
            return float(2.0 * bf * t + web_h * t)
        if st == "CTUBE":
            r_in, r_out = d[0], d[1]
            require(r_out > r_in >= 0.0, f"Invalid CTUBE radii {d}")
            return float(math.pi * (r_out * r_out - r_in * r_in))
        if st == "ROUND":
            # Accepts (od,), (od, wall_t), or (od, od, wall_t) from CAD manifests.
            r_out = 0.5 * d[0]
            if len(d) == 1:
                r_in = 0.0
            elif len(d) == 2:
                r_in = max(0.0, r_out - d[1])
            else:
                r_in = max(0.0, r_out - d[2])
            area = math.pi * (r_out * r_out - r_in * r_in)
            require(area > 0.0, f"Invalid ROUND section dimensions {d}")
            return float(area)
        # FLAT, PLATE, RECT, CONTOUR_PLATE: (width_mm, thickness_mm) or (h, w, t)
        return float(d[0] * d[1])

    def section_label(self) -> str:
        """Return concise engineering designation such as ``RHS 160x80x10``."""
        dim_str = "x".join(f"{v:g}" for v in self.section_dims_mm)
        return f"{self.section_type} {dim_str}"

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MemberSpec:
        return cls(
            member_id=str(data["member_id"]),
            zone=str(data["zone"]),
            kind=str(data["kind"]),
            material=str(data["material"]),
            section_type=str(data["section_type"]),
            section_dims_mm=tuple(float(v) for v in data["section_dims_mm"]),
            start_mm=tuple(float(v) for v in data["start_mm"]),  # type: ignore[arg-type]
            end_mm=tuple(float(v) for v in data["end_mm"]),  # type: ignore[arg-type]
            quantity=int(data.get("quantity", 1)),
            mass_kg_override=(
                float(data["mass_kg_override"])
                if data.get("mass_kg_override") is not None
                else None
            ),
            engineering_release=bool(data.get("engineering_release", False)),
        )


@dataclass(frozen=True)
class SpliceStationSpec:
    """Highway-transport segmentation splice station (<= 12.5 m per module)."""

    station_id: str
    x_mm: float
    segment_left_mm: float
    segment_right_mm: float
    moment_nmm: float = 0.0
    moment_ratio_vs_peak: float = 0.0
    flange_count: int = 4
    flange_dims_mm: tuple[float, float, float] = (260.0, 180.0, 20.0)
    flange_material: str = "Q355B"
    bolt_grade: str = "10.9S"
    bolt_spec: str = "M20x80"
    bolts_per_flange: int = 8
    node_id: int = 0
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "SpliceStationSpec")
        object.__setattr__(self, "station_id", require_non_empty_str(self.station_id, "station_id"))
        object.__setattr__(self, "x_mm", require_finite(self.x_mm, "x_mm"))
        object.__setattr__(self, "segment_left_mm", require_positive(self.segment_left_mm, "segment_left_mm"))
        object.__setattr__(self, "segment_right_mm", require_positive(self.segment_right_mm, "segment_right_mm"))
        object.__setattr__(self, "moment_nmm", require_non_negative(self.moment_nmm, "moment_nmm"))
        object.__setattr__(
            self, "moment_ratio_vs_peak", require_non_negative(self.moment_ratio_vs_peak, "moment_ratio_vs_peak")
        )
        require(isinstance(self.flange_count, int) and self.flange_count >= 1, "flange_count must be >= 1")
        dims = tuple(require_positive(v, "flange_dims_mm") for v in self.flange_dims_mm)
        require(len(dims) == 3, "flange_dims_mm must have (H, W, t)")
        object.__setattr__(self, "flange_dims_mm", dims)
        object.__setattr__(self, "flange_material", require_non_empty_str(self.flange_material, "flange_material"))
        object.__setattr__(self, "bolt_grade", require_non_empty_str(self.bolt_grade, "bolt_grade"))
        object.__setattr__(self, "bolt_spec", require_non_empty_str(self.bolt_spec, "bolt_spec"))
        require(isinstance(self.bolts_per_flange, int) and self.bolts_per_flange >= 2, "bolts_per_flange must be >= 2")
        require(isinstance(self.node_id, int) and not isinstance(self.node_id, bool), "node_id must be int")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, index: int = 1) -> SpliceStationSpec:
        raw_sid = data.get("station_id")
        if isinstance(raw_sid, str) and raw_sid.strip():
            station_id = raw_sid.strip()
        else:
            station_id = f"SPL-{int(index):02d}"
        return cls(
            station_id=station_id,
            x_mm=float(data["x_mm"]),
            segment_left_mm=float(data["segment_left_mm"]),
            segment_right_mm=float(data["segment_right_mm"]),
            moment_nmm=abs(float(data.get("moment_nmm", 0.0))),
            moment_ratio_vs_peak=abs(float(data.get("moment_ratio_vs_peak", 0.0))),
            flange_count=int(data.get("flange_count", 4)),
            flange_dims_mm=tuple(float(v) for v in data.get("flange_dims_mm", (260.0, 180.0, 20.0))),  # type: ignore[arg-type]
            flange_material=str(data.get("flange_material", "Q355B")),
            bolt_grade=str(data.get("bolt_grade", "10.9S")),
            bolt_spec=str(data.get("bolt_spec", "M20x80")),
            bolts_per_flange=int(data.get("bolts_per_flange", 8)),
            node_id=int(data.get("node_id", 0)),
            engineering_release=bool(data.get("engineering_release", False)),
        )


@dataclass(frozen=True)
class InsulatedJointSpec:
    """Dissimilar-metal galvanic isolation joint (G10 pad + Al adapter + insulated bolt set)."""

    joint_id: str
    node_id: int
    x_mm: float
    y_mm: float
    z_mm: float
    material_a: str
    material_b: str
    g10_pad_mm: tuple[float, float, float] = (4.0, 160.0, 100.0)
    adapter_plate_mm: tuple[float, float, float] = (8.0, 160.0, 100.0)
    bolt_sets: int = 4
    bolt_pitch_mm: float = 12.0
    end_plate_clearance_mm: float = 6.0
    insulated_verified: bool = True
    shop_callout: str = "NO direct weld / 4 mm G10 pad + 8 mm Al adapter + M12 insulated sleeve set"
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "InsulatedJointSpec")
        object.__setattr__(self, "joint_id", require_non_empty_str(self.joint_id, "joint_id"))
        require(isinstance(self.node_id, int) and not isinstance(self.node_id, bool), "node_id must be int")
        object.__setattr__(self, "x_mm", require_finite(self.x_mm, "x_mm"))
        object.__setattr__(self, "y_mm", require_finite(self.y_mm, "y_mm"))
        object.__setattr__(self, "z_mm", require_finite(self.z_mm, "z_mm"))
        object.__setattr__(self, "material_a", require_non_empty_str(self.material_a, "material_a"))
        object.__setattr__(self, "material_b", require_non_empty_str(self.material_b, "material_b"))
        g10 = tuple(require_positive(v, "g10_pad_mm") for v in self.g10_pad_mm)
        require(len(g10) == 3, "g10_pad_mm must be (thickness, H, W)")
        object.__setattr__(self, "g10_pad_mm", g10)
        adp = tuple(require_positive(v, "adapter_plate_mm") for v in self.adapter_plate_mm)
        require(len(adp) == 3, "adapter_plate_mm must be (thickness, H, W)")
        object.__setattr__(self, "adapter_plate_mm", adp)
        require(isinstance(self.bolt_sets, int) and self.bolt_sets >= 1, "bolt_sets must be >= 1")
        object.__setattr__(self, "bolt_pitch_mm", require_non_negative(self.bolt_pitch_mm, "bolt_pitch_mm"))
        object.__setattr__(
            self,
            "end_plate_clearance_mm",
            require_non_negative(self.end_plate_clearance_mm, "end_plate_clearance_mm"),
        )
        object.__setattr__(self, "insulated_verified", bool(self.insulated_verified))
        object.__setattr__(self, "shop_callout", require_non_empty_str(self.shop_callout, "shop_callout"))

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        index: int = 1,
        node_coords_mm: Mapping[Any, Sequence[float]] | None = None,
    ) -> InsulatedJointSpec:
        node_id = int(data.get("node_id", 0))
        raw_jid = data.get("joint_id")
        if isinstance(raw_jid, str) and raw_jid.strip():
            joint_id = raw_jid.strip()
        else:
            joint_id = f"G10-{int(index):02d}"

        # Resolve (x_mm, y_mm, z_mm) from direct fields -> xyz_mm/coords_mm -> node_coords_mm -> 0.0 with note.
        fallback_xyz: Sequence[float] | None = None
        for vec_key in ("xyz_mm", "coords_mm", "position_mm"):
            cand = data.get(vec_key)
            if isinstance(cand, Sequence) and not isinstance(cand, (str, bytes)) and len(cand) >= 3:
                fallback_xyz = cand
                break
        if fallback_xyz is None and isinstance(node_coords_mm, Mapping):
            for lookup_key in (node_id, str(node_id)):
                cand = node_coords_mm.get(lookup_key)
                if isinstance(cand, Sequence) and not isinstance(cand, (str, bytes)) and len(cand) >= 3:
                    fallback_xyz = cand
                    break

        defaulted_axes: list[str] = []
        coords: list[float] = []
        for axis_idx, axis_key in enumerate(("x_mm", "y_mm", "z_mm")):
            if data.get(axis_key) is not None:
                coords.append(float(data[axis_key]))
            elif fallback_xyz is not None:
                coords.append(float(fallback_xyz[axis_idx]))
            else:
                coords.append(0.0)
                defaulted_axes.append(axis_key)

        if data.get("g10_pad_mm") is not None:
            g10_pad = tuple(float(v) for v in data["g10_pad_mm"])
        elif is_finite_number(data.get("required_pad_mm")) and float(data["required_pad_mm"]) > 0.0:
            g10_pad = (float(data["required_pad_mm"]), 160.0, 100.0)
        else:
            g10_pad = (4.0, 160.0, 100.0)

        raw_callout = data.get("shop_callout") or data.get("required_callout")
        callout = (
            str(raw_callout).strip()
            if isinstance(raw_callout, str) and raw_callout.strip()
            else "NO direct weld / 4 mm G10 pad + 8 mm Al adapter + M12 insulated sleeve set"
        )
        if defaulted_axes and "defaulted" not in callout.lower():
            callout = f"{callout} [coords {', '.join(defaulted_axes)} defaulted to 0.0 — node map omitted]"

        if "bolt_pitch_mm" in data and data["bolt_pitch_mm"] is not None:
            bolt_pitch = float(data["bolt_pitch_mm"])
        elif "required_bolt_pitch_mm" in data and data["required_bolt_pitch_mm"] is not None:
            bolt_pitch = float(data["required_bolt_pitch_mm"])
        else:
            bolt_pitch = 12.0

        if "end_plate_clearance_mm" in data and data["end_plate_clearance_mm"] is not None:
            clearance = float(data["end_plate_clearance_mm"])
        elif "required_end_plate_clearance_mm" in data and data["required_end_plate_clearance_mm"] is not None:
            clearance = float(data["required_end_plate_clearance_mm"])
        else:
            clearance = 6.0

        if "insulated_verified" in data:
            insulated_verified = bool(data["insulated_verified"])
        elif "insulated" in data:
            insulated_verified = bool(data["insulated"])
        else:
            insulated_verified = True

        return cls(
            joint_id=joint_id,
            node_id=node_id,
            x_mm=coords[0],
            y_mm=coords[1],
            z_mm=coords[2],
            material_a=str(data["material_a"]),
            material_b=str(data["material_b"]),
            g10_pad_mm=g10_pad,  # type: ignore[arg-type]
            adapter_plate_mm=tuple(float(v) for v in data.get("adapter_plate_mm", (8.0, 160.0, 100.0))),  # type: ignore[arg-type]
            bolt_sets=int(data.get("bolt_sets", 4)),
            bolt_pitch_mm=bolt_pitch,
            end_plate_clearance_mm=clearance,
            insulated_verified=insulated_verified,
            shop_callout=callout,
            engineering_release=bool(data.get("engineering_release", False)),
        )


@dataclass(frozen=True)
class DeliveryInputBundle:
    """Self-contained, cryptographically anchored input bundle for L4 delivery generation."""

    design_id: str
    structural_graph_sha256: str
    geometry_sha256: str
    physics_sha256: str
    evidence_sha256: str
    bridge_name: str
    section_kind: str
    span_mm: float
    rail_gauge_mm: float
    rail_positions_mm: tuple[float, ...]
    clear_headroom_mm: float
    bridge_bottom_width_mm: float
    bridge_height_mm: float
    bridge_envelope_xy_mm: tuple[tuple[float, float], ...]
    framing_mode: str
    web_topology: str | Mapping[str, str]
    portal_stays: str
    material_zones: Mapping[str, str]
    members: tuple[MemberSpec, ...]
    splice_stations: tuple[SpliceStationSpec, ...]
    segment_lengths_mm: tuple[float, ...]
    physics_216_summary: Mapping[str, Any]
    uq_100_summary: Mapping[str, Any]
    dfm_audit: Mapping[str, Any]
    insulated_joints: tuple[InsulatedJointSpec, ...] = ()
    obstacles_xy_mm: tuple[tuple[tuple[float, float], ...], ...] = ()
    local_submodel_summary: Mapping[str, Any] | None = None
    odd_summary: Mapping[str, Any] = MappingProxyType({})
    operating_load_kn: float = 6.0
    rated_capacity_kn: float = 10.0
    wind_work_pa: float = 250.0
    wind_park_pa: float = 800.0
    slope_pct: float = 2.0
    interface_lock: bool = True
    provenance_sha256: str = ""
    schema: str = DELIVERY_SCHEMA
    vendor_neutral: bool = True
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "DeliveryInputBundle")
        require(self.vendor_neutral is True, "vendor_neutral must be True")
        require(self.schema == DELIVERY_SCHEMA, f"schema must be {DELIVERY_SCHEMA!r}")

        did = require_non_empty_str(self.design_id, "design_id")
        sg = validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        geo = validate_sha256(self.geometry_sha256, "geometry_sha256")
        phy = validate_sha256(self.physics_sha256, "physics_sha256")
        evi = validate_sha256(self.evidence_sha256, "evidence_sha256")
        object.__setattr__(self, "design_id", did)
        object.__setattr__(self, "structural_graph_sha256", sg)
        object.__setattr__(self, "geometry_sha256", geo)
        object.__setattr__(self, "physics_sha256", phy)
        object.__setattr__(self, "evidence_sha256", evi)

        expected_prov = compute_provenance_chain_sha256(did, sg, geo, phy, evi)
        if not self.provenance_sha256:
            object.__setattr__(self, "provenance_sha256", expected_prov)
        else:
            supplied = validate_sha256(self.provenance_sha256, "provenance_sha256")
            require(
                supplied == expected_prov,
                "provenance_sha256 does not match canonical binding of identity hashes",
            )
            object.__setattr__(self, "provenance_sha256", supplied)

        object.__setattr__(self, "bridge_name", require_non_empty_str(self.bridge_name, "bridge_name"))
        object.__setattr__(self, "section_kind", require_non_empty_str(self.section_kind, "section_kind"))
        object.__setattr__(self, "span_mm", require_positive(self.span_mm, "span_mm"))
        object.__setattr__(self, "rail_gauge_mm", require_positive(self.rail_gauge_mm, "rail_gauge_mm"))
        rails = tuple(require_finite(r, "rail_positions_mm") for r in self.rail_positions_mm)
        require(len(rails) >= 2, "rail_positions_mm requires at least 2 rails")
        object.__setattr__(self, "rail_positions_mm", rails)
        object.__setattr__(self, "clear_headroom_mm", require_positive(self.clear_headroom_mm, "clear_headroom_mm"))
        object.__setattr__(
            self, "bridge_bottom_width_mm", require_positive(self.bridge_bottom_width_mm, "bridge_bottom_width_mm")
        )
        object.__setattr__(self, "bridge_height_mm", require_positive(self.bridge_height_mm, "bridge_height_mm"))

        env_poly = tuple(_validate_vec2(pt, "bridge_envelope_xy_mm") for pt in self.bridge_envelope_xy_mm)
        require(len(env_poly) >= 3, "bridge_envelope_xy_mm must have at least 3 vertices")
        object.__setattr__(self, "bridge_envelope_xy_mm", env_poly)

        obs_polys = tuple(
            tuple(_validate_vec2(pt, "obstacles_xy_mm") for pt in poly)
            for poly in self.obstacles_xy_mm
        )
        for poly in obs_polys:
            require(len(poly) >= 3, "Each obstacle polygon must have at least 3 vertices")
        object.__setattr__(self, "obstacles_xy_mm", obs_polys)

        object.__setattr__(self, "framing_mode", require_non_empty_str(self.framing_mode, "framing_mode"))
        object.__setattr__(self, "web_topology", format_web_topology(self.web_topology))
        object.__setattr__(self, "portal_stays", require_non_empty_str(self.portal_stays, "portal_stays"))

        mz = {
            require_non_empty_str(str(k), "material_zones key"): require_non_empty_str(str(v), "material_zones val")
            for k, v in sorted(self.material_zones.items(), key=lambda kv: str(kv[0]))
        }
        require(bool(mz), "material_zones must not be empty")
        object.__setattr__(self, "material_zones", MappingProxyType(mz))

        members_tuple = tuple(self.members)
        require(len(members_tuple) >= 1, "members must contain at least one MemberSpec")
        require(all(isinstance(m, MemberSpec) for m in members_tuple), "members must be MemberSpec instances")
        object.__setattr__(self, "members", members_tuple)

        splices_tuple = tuple(self.splice_stations)
        require(
            all(isinstance(s, SpliceStationSpec) for s in splices_tuple),
            "splice_stations must be SpliceStationSpec instances",
        )
        object.__setattr__(self, "splice_stations", splices_tuple)

        segs = tuple(require_positive(v, "segment_lengths_mm") for v in self.segment_lengths_mm)
        require(len(segs) >= 1, "segment_lengths_mm must contain at least one segment")
        object.__setattr__(self, "segment_lengths_mm", segs)

        joints_tuple = tuple(self.insulated_joints)
        require(
            all(isinstance(j, InsulatedJointSpec) for j in joints_tuple),
            "insulated_joints must be InsulatedJointSpec instances",
        )
        object.__setattr__(self, "insulated_joints", joints_tuple)

        object.__setattr__(self, "physics_216_summary", freeze_value(dict(self.physics_216_summary)))
        object.__setattr__(self, "uq_100_summary", freeze_value(dict(self.uq_100_summary)))
        object.__setattr__(self, "dfm_audit", freeze_value(dict(self.dfm_audit)))
        if self.local_submodel_summary is not None:
            object.__setattr__(self, "local_submodel_summary", freeze_value(dict(self.local_submodel_summary)))

        default_odd = {
            "vehicle_family": "single_layer_non_telescopic_rail_vehicle",
            "span_range_m": [15.0, 50.0],
            "rails_supported": [2, 3, 4],
            "broadband_band_hz": [1.35, 3.30],
            "damping_ratios_pct": [1.0, 2.0, 3.0],
            "max_highway_segment_m": 12.5,
            "interface_lock_required": True,
        }
        merged_odd = dict(default_odd)
        merged_odd.update(dict(self.odd_summary))
        object.__setattr__(self, "odd_summary", freeze_value(merged_odd))

        object.__setattr__(self, "operating_load_kn", require_positive(self.operating_load_kn, "operating_load_kn"))
        object.__setattr__(self, "rated_capacity_kn", require_positive(self.rated_capacity_kn, "rated_capacity_kn"))
        object.__setattr__(self, "wind_work_pa", require_non_negative(self.wind_work_pa, "wind_work_pa"))
        object.__setattr__(self, "wind_park_pa", require_non_negative(self.wind_park_pa, "wind_park_pa"))
        object.__setattr__(self, "slope_pct", require_non_negative(self.slope_pct, "slope_pct"))
        object.__setattr__(self, "interface_lock", bool(self.interface_lock))

        # Vendor neutrality check across text metadata fields.
        for label, text_val in (
            ("design_id", self.design_id),
            ("bridge_name", self.bridge_name),
            ("section_kind", self.section_kind),
        ):
            hits = find_vendor_markers(text_val)
            require(not hits, f"Vendor/corporate marker detected in {label}: {hits}")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)

    def bundle_sha256(self) -> str:
        return canonical_sha256(self.to_dict())

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DeliveryInputBundle:
        node_coords = data.get("node_coords_mm")
        node_map = node_coords if isinstance(node_coords, Mapping) else None
        raw_web = data["web_topology"]
        web_val: str | Mapping[str, str] = dict(raw_web) if isinstance(raw_web, Mapping) else str(raw_web)
        return cls(
            design_id=str(data["design_id"]),
            structural_graph_sha256=str(data["structural_graph_sha256"]),
            geometry_sha256=str(data["geometry_sha256"]),
            physics_sha256=str(data["physics_sha256"]),
            evidence_sha256=str(data["evidence_sha256"]),
            bridge_name=str(data["bridge_name"]),
            section_kind=str(data["section_kind"]),
            span_mm=float(data["span_mm"]),
            rail_gauge_mm=float(data["rail_gauge_mm"]),
            rail_positions_mm=tuple(float(r) for r in data["rail_positions_mm"]),
            clear_headroom_mm=float(data["clear_headroom_mm"]),
            bridge_bottom_width_mm=float(data["bridge_bottom_width_mm"]),
            bridge_height_mm=float(data["bridge_height_mm"]),
            bridge_envelope_xy_mm=tuple(
                (float(p[0]), float(p[1])) for p in data["bridge_envelope_xy_mm"]
            ),
            framing_mode=str(data["framing_mode"]),
            web_topology=web_val,
            portal_stays=str(data["portal_stays"]),
            material_zones=dict(data["material_zones"]),
            members=tuple(MemberSpec.from_dict(m) for m in data["members"]),
            splice_stations=tuple(
                SpliceStationSpec.from_dict(s, index=idx)
                for idx, s in enumerate(data.get("splice_stations", ()), start=1)
            ),
            segment_lengths_mm=tuple(float(v) for v in data["segment_lengths_mm"]),
            physics_216_summary=dict(data["physics_216_summary"]),
            uq_100_summary=dict(data["uq_100_summary"]),
            dfm_audit=dict(data["dfm_audit"]),
            insulated_joints=tuple(
                InsulatedJointSpec.from_dict(j, index=idx, node_coords_mm=node_map)
                for idx, j in enumerate(data.get("insulated_joints", ()), start=1)
            ),
            obstacles_xy_mm=tuple(
                tuple((float(p[0]), float(p[1])) for p in poly)
                for poly in data.get("obstacles_xy_mm", ())
            ),
            local_submodel_summary=(
                dict(data["local_submodel_summary"])
                if data.get("local_submodel_summary") is not None
                else None
            ),
            odd_summary=dict(data.get("odd_summary", {})),
            operating_load_kn=float(data.get("operating_load_kn", 6.0)),
            rated_capacity_kn=float(data.get("rated_capacity_kn", 10.0)),
            wind_work_pa=float(data.get("wind_work_pa", 250.0)),
            wind_park_pa=float(data.get("wind_park_pa", 800.0)),
            slope_pct=float(data.get("slope_pct", 2.0)),
            interface_lock=bool(data.get("interface_lock", True)),
            provenance_sha256=str(data.get("provenance_sha256", "")),
            schema=str(data.get("schema", DELIVERY_SCHEMA)),
            vendor_neutral=bool(data.get("vendor_neutral", True)),
            engineering_release=bool(data.get("engineering_release", False)),
        )


@dataclass(frozen=True)
class BomLineItem:
    """Itemized BOM line for structural members, transport splice hardware, or G10 joints."""

    item_no: int
    part_code: str
    category: str
    description: str
    zone: str
    material: str
    specification: str
    unit_length_mm: float
    quantity: int
    unit_mass_kg: float
    total_mass_kg: float
    unit_price_cny_per_kg: float
    material_cost_cny: float
    fabrication_cost_cny: float
    line_total_cost_cny: float
    carbon_factor_kgco2e_per_kg: float
    embodied_carbon_kgco2e: float
    carbon_basis_label: str = "reference_screening_factor_not_certified_EPD"
    notes: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "BomLineItem")
        require(isinstance(self.item_no, int) and self.item_no >= 1, "item_no must be >= 1")
        object.__setattr__(self, "part_code", require_non_empty_str(self.part_code, "part_code"))
        object.__setattr__(self, "category", require_non_empty_str(self.category, "category"))
        object.__setattr__(self, "description", require_non_empty_str(self.description, "description"))
        object.__setattr__(self, "zone", require_non_empty_str(self.zone, "zone"))
        object.__setattr__(self, "material", require_non_empty_str(self.material, "material"))
        object.__setattr__(self, "specification", require_non_empty_str(self.specification, "specification"))
        object.__setattr__(self, "unit_length_mm", require_non_negative(self.unit_length_mm, "unit_length_mm"))
        require(isinstance(self.quantity, int) and self.quantity >= 1, "quantity must be >= 1")
        object.__setattr__(self, "unit_mass_kg", require_non_negative(self.unit_mass_kg, "unit_mass_kg"))
        object.__setattr__(self, "total_mass_kg", require_non_negative(self.total_mass_kg, "total_mass_kg"))
        object.__setattr__(
            self, "unit_price_cny_per_kg", require_non_negative(self.unit_price_cny_per_kg, "unit_price_cny_per_kg")
        )
        object.__setattr__(self, "material_cost_cny", require_non_negative(self.material_cost_cny, "material_cost_cny"))
        object.__setattr__(
            self, "fabrication_cost_cny", require_non_negative(self.fabrication_cost_cny, "fabrication_cost_cny")
        )
        object.__setattr__(
            self, "line_total_cost_cny", require_non_negative(self.line_total_cost_cny, "line_total_cost_cny")
        )
        object.__setattr__(
            self,
            "carbon_factor_kgco2e_per_kg",
            require_non_negative(self.carbon_factor_kgco2e_per_kg, "carbon_factor_kgco2e_per_kg"),
        )
        object.__setattr__(
            self,
            "embodied_carbon_kgco2e",
            require_non_negative(self.embodied_carbon_kgco2e, "embodied_carbon_kgco2e"),
        )
        require("EPD" in self.carbon_basis_label or "screening" in self.carbon_basis_label.lower(),
                "carbon_basis_label must explicitly disclose screening (non-EPD) status")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)


@dataclass(frozen=True)
class BomCostCarbonSummary:
    """Aggregated BOM mass, fabrication/transport cost, and screening carbon summary."""

    design_id: str
    structural_graph_sha256: str
    geometry_sha256: str
    physics_sha256: str
    evidence_sha256: str
    provenance_sha256: str
    line_items: tuple[BomLineItem, ...]
    total_line_count: int
    total_member_mass_kg: float
    total_splice_hardware_mass_kg: float
    total_insulation_joint_mass_kg: float
    total_mass_kg: float
    mass_by_material_kg: Mapping[str, float]
    mass_by_category_kg: Mapping[str, float]
    material_cost_cny: float
    fabrication_cost_cny: float
    transport_cost_cny: float
    total_estimated_cost_cny: float
    cost_by_category_cny: Mapping[str, float]
    total_embodied_carbon_kgco2e: float
    carbon_by_material_kgco2e: Mapping[str, float]
    carbon_methodology_notice: str
    transport_segment_count: int
    max_segment_length_mm: float
    csv_path: str
    json_path: str
    csv_sha256: str
    json_sha256: str
    summary_sha256: str = ""
    schema: str = DELIVERY_SCHEMA
    vendor_neutral: bool = True
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "BomCostCarbonSummary")
        require(self.vendor_neutral is True, "vendor_neutral must be True")
        require(self.schema == DELIVERY_SCHEMA, f"schema must be {DELIVERY_SCHEMA!r}")
        did = require_non_empty_str(self.design_id, "design_id")
        sg = validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        geo = validate_sha256(self.geometry_sha256, "geometry_sha256")
        phy = validate_sha256(self.physics_sha256, "physics_sha256")
        evi = validate_sha256(self.evidence_sha256, "evidence_sha256")
        prov = validate_sha256(self.provenance_sha256, "provenance_sha256")
        require(prov == compute_provenance_chain_sha256(did, sg, geo, phy, evi), "provenance mismatch")

        items = tuple(self.line_items)
        require(len(items) == self.total_line_count and len(items) >= 1, "line_items count mismatch")
        object.__setattr__(self, "line_items", items)
        object.__setattr__(self, "mass_by_material_kg", freeze_value(dict(self.mass_by_material_kg)))
        object.__setattr__(self, "mass_by_category_kg", freeze_value(dict(self.mass_by_category_kg)))
        object.__setattr__(self, "cost_by_category_cny", freeze_value(dict(self.cost_by_category_cny)))
        object.__setattr__(self, "carbon_by_material_kgco2e", freeze_value(dict(self.carbon_by_material_kgco2e)))
        validate_sha256(self.csv_sha256, "csv_sha256")
        validate_sha256(self.json_sha256, "json_sha256")
        require("EPD" in self.carbon_methodology_notice, "carbon_methodology_notice must disclaim certified EPD")

        if not self.summary_sha256:
            object.__setattr__(
                self,
                "summary_sha256",
                seal_payload(self.to_dict(), exclude_keys=("summary_sha256", "json_sha256")),
            )
        else:
            validate_sha256(self.summary_sha256, "summary_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)


@dataclass(frozen=True)
class Drawing2DArtifact:
    """Metadata and cryptographic seal for generated 2D orthographic GA drawings (SVG + DXF)."""

    design_id: str
    structural_graph_sha256: str
    geometry_sha256: str
    physics_sha256: str
    evidence_sha256: str
    provenance_sha256: str
    views: tuple[str, ...]
    member_count: int
    splice_station_count: int
    insulated_joint_count: int
    key_dimensions_mm: Mapping[str, Any]
    svg_path: str
    dxf_path: str
    svg_sha256: str
    dxf_sha256: str
    dxf_entity_count: int
    svg_element_count: int
    title_block_fields: Mapping[str, str]
    units: str = "mm"
    artifact_sha256: str = ""
    schema: str = DELIVERY_SCHEMA
    vendor_neutral: bool = True
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "Drawing2DArtifact")
        require(self.vendor_neutral is True, "vendor_neutral must be True")
        require(self.schema == DELIVERY_SCHEMA, f"schema must be {DELIVERY_SCHEMA!r}")
        did = require_non_empty_str(self.design_id, "design_id")
        sg = validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        geo = validate_sha256(self.geometry_sha256, "geometry_sha256")
        phy = validate_sha256(self.physics_sha256, "physics_sha256")
        evi = validate_sha256(self.evidence_sha256, "evidence_sha256")
        prov = validate_sha256(self.provenance_sha256, "provenance_sha256")
        require(prov == compute_provenance_chain_sha256(did, sg, geo, phy, evi), "provenance mismatch")

        object.__setattr__(self, "views", tuple(str(v) for v in self.views))
        require(set(self.views) >= {"front_XY", "plan_XZ", "end_ZY"}, "views must include front_XY, plan_XZ, end_ZY")
        object.__setattr__(self, "key_dimensions_mm", freeze_value(dict(self.key_dimensions_mm)))
        object.__setattr__(self, "title_block_fields", freeze_value(dict(self.title_block_fields)))
        validate_sha256(self.svg_sha256, "svg_sha256")
        validate_sha256(self.dxf_sha256, "dxf_sha256")
        require(self.dxf_entity_count >= 1, "dxf_entity_count must be >= 1")
        require(self.svg_element_count >= 1, "svg_element_count must be >= 1")

        if not self.artifact_sha256:
            object.__setattr__(self, "artifact_sha256", seal_payload(self.to_dict(), exclude_keys=("artifact_sha256",)))
        else:
            validate_sha256(self.artifact_sha256, "artifact_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)


@dataclass(frozen=True)
class CalculationBookArtifact:
    """Metadata and cryptographic seal for generated Markdown + OOXML DOCX calculation book."""

    design_id: str
    structural_graph_sha256: str
    geometry_sha256: str
    physics_sha256: str
    evidence_sha256: str
    provenance_sha256: str
    title: str
    sections: tuple[str, ...]
    includes_local_submodel: bool
    includes_damping_1pct_disclosure: bool
    markdown_path: str
    docx_path: str
    markdown_sha256: str
    docx_sha256: str
    docx_parts: tuple[str, ...]
    table_count: int
    artifact_sha256: str = ""
    schema: str = DELIVERY_SCHEMA
    vendor_neutral: bool = True
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "CalculationBookArtifact")
        require(self.vendor_neutral is True, "vendor_neutral must be True")
        require(self.schema == DELIVERY_SCHEMA, f"schema must be {DELIVERY_SCHEMA!r}")
        did = require_non_empty_str(self.design_id, "design_id")
        sg = validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        geo = validate_sha256(self.geometry_sha256, "geometry_sha256")
        phy = validate_sha256(self.physics_sha256, "physics_sha256")
        evi = validate_sha256(self.evidence_sha256, "evidence_sha256")
        prov = validate_sha256(self.provenance_sha256, "provenance_sha256")
        require(prov == compute_provenance_chain_sha256(did, sg, geo, phy, evi), "provenance mismatch")

        object.__setattr__(self, "title", require_non_empty_str(self.title, "title"))
        object.__setattr__(self, "sections", tuple(str(s) for s in self.sections))
        object.__setattr__(self, "docx_parts", tuple(str(p) for p in self.docx_parts))
        validate_sha256(self.markdown_sha256, "markdown_sha256")
        validate_sha256(self.docx_sha256, "docx_sha256")
        require(self.table_count >= 1, "table_count must be >= 1")
        require(self.includes_damping_1pct_disclosure is True, "1% damping disclosure is mandatory")

        if not self.artifact_sha256:
            object.__setattr__(self, "artifact_sha256", seal_payload(self.to_dict(), exclude_keys=("artifact_sha256",)))
        else:
            validate_sha256(self.artifact_sha256, "artifact_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)


@dataclass(frozen=True)
class ReplayFileEntry:
    """Single sealed file record inside a tamper-evident replay manifest."""

    relative_path: str
    role: str
    size_bytes: int
    sha256: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "ReplayFileEntry")
        rel = safe_relative_path(self.relative_path)
        object.__setattr__(self, "relative_path", rel)
        object.__setattr__(self, "role", require_non_empty_str(self.role, "role"))
        require(isinstance(self.size_bytes, int) and self.size_bytes >= 0, "size_bytes must be non-negative int")
        validate_sha256(self.sha256, f"file:{rel}")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)


@dataclass(frozen=True)
class ReplayArchiveManifest:
    """Tamper-evident defense-demo replay manifest (``schema='L4-REPLAY-1'``)."""

    design_id: str
    structural_graph_sha256: str
    geometry_sha256: str
    physics_sha256: str
    evidence_sha256: str
    provenance_sha256: str
    files: tuple[ReplayFileEntry, ...]
    key_metrics_snapshot: Mapping[str, Any]
    created_utc: str
    schema: str = REPLAY_SCHEMA
    mode: str = REPLAY_MODE
    live_compute_claimed: bool = False
    replay_disclosure: str = REPLAY_DISCLOSURE_NOTICE
    manifest_sha256: str = ""
    vendor_neutral: bool = True
    engineering_release: bool = False
    norm_contract: Mapping[str, Any] | None = field(default=None, metadata={"omit_none": True})
    factory_checks: Mapping[str, Any] | None = field(default=None, metadata={"omit_none": True})
    manufacturing_pack: Mapping[str, Any] | None = field(default=None, metadata={"omit_none": True})

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "ReplayArchiveManifest")
        require(self.vendor_neutral is True, "vendor_neutral must be True")
        require(self.schema == REPLAY_SCHEMA, f"schema must be {REPLAY_SCHEMA!r}")
        require(
            self.mode == REPLAY_MODE,
            f"mode must be {REPLAY_MODE!r} (never pretend archived replay is live compute), got {self.mode!r}",
        )
        require(self.live_compute_claimed is False, "live_compute_claimed must be False")

        did = require_non_empty_str(self.design_id, "design_id")
        sg = validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        geo = validate_sha256(self.geometry_sha256, "geometry_sha256")
        phy = validate_sha256(self.physics_sha256, "physics_sha256")
        evi = validate_sha256(self.evidence_sha256, "evidence_sha256")
        prov = validate_sha256(self.provenance_sha256, "provenance_sha256")
        require(prov == compute_provenance_chain_sha256(did, sg, geo, phy, evi), "provenance mismatch")

        file_entries = tuple(sorted(self.files, key=lambda f: f.relative_path))
        require(len(file_entries) >= 1, "ReplayArchiveManifest must contain at least one file")
        seen_paths = {f.relative_path.casefold() for f in file_entries}
        require(len(seen_paths) == len(file_entries), "Duplicate relative_path in ReplayArchiveManifest")
        object.__setattr__(self, "files", file_entries)
        object.__setattr__(self, "key_metrics_snapshot", freeze_value(dict(self.key_metrics_snapshot)))
        object.__setattr__(self, "created_utc", require_non_empty_str(self.created_utc, "created_utc"))
        object.__setattr__(self, "replay_disclosure", require_non_empty_str(self.replay_disclosure, "replay_disclosure"))
        for key in ("norm_contract", "factory_checks", "manufacturing_pack"):
            payload = getattr(self, key)
            if payload is not None:
                enforce_non_release(payload.get("engineering_release"), key)
                enforce_research_tree(payload, key)
                require(not find_vendor_markers(canonical_json(payload)), "non-neutral " + key)
                object.__setattr__(self, key, freeze_value(payload))

        if not self.manifest_sha256:
            object.__setattr__(
                self,
                "manifest_sha256",
                seal_payload(self.to_dict(), exclude_keys=("manifest_sha256",)),
            )
        else:
            validate_sha256(self.manifest_sha256, "manifest_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)


@dataclass(frozen=True)
class ReplayVerificationResult:
    """Verification verdict for a sealed ``L4-REPLAY-1`` archive."""

    verified: bool
    manifest_path: str
    design_id: str
    provenance_chain_valid: bool
    manifest_seal_valid: bool
    non_release_valid: bool
    mode_disclosure_valid: bool
    files_checked: int
    files_valid: int
    missing_files: tuple[str, ...] = ()
    hash_mismatches: tuple[str, ...] = ()
    tampered_fields: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    schema: str = REPLAY_SCHEMA
    mode: str = REPLAY_MODE
    result_sha256: str = ""
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "ReplayVerificationResult")
        require(self.schema == REPLAY_SCHEMA, f"schema must be {REPLAY_SCHEMA!r}")
        require(self.mode == REPLAY_MODE, f"mode must be {REPLAY_MODE!r}")
        object.__setattr__(self, "verified", bool(self.verified))
        object.__setattr__(self, "missing_files", tuple(str(x) for x in self.missing_files))
        object.__setattr__(self, "hash_mismatches", tuple(str(x) for x in self.hash_mismatches))
        object.__setattr__(self, "tampered_fields", tuple(str(x) for x in self.tampered_fields))
        object.__setattr__(self, "errors", tuple(str(x) for x in self.errors))
        if self.verified:
            require(
                self.provenance_chain_valid
                and self.manifest_seal_valid
                and self.non_release_valid
                and self.mode_disclosure_valid
                and not self.missing_files
                and not self.hash_mismatches
                and not self.tampered_fields
                and not self.errors,
                "verified=True requires zero failures or tampered items",
            )
        if not self.result_sha256:
            object.__setattr__(self, "result_sha256", seal_payload(self.to_dict(), exclude_keys=("result_sha256",)))
        else:
            validate_sha256(self.result_sha256, "result_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)


@dataclass(frozen=True)
class DeliveryPackageReceipt:
    """End-to-end sealed receipt tying together BOM, 2D GA, calc book, and replay archive."""

    design_id: str
    structural_graph_sha256: str
    geometry_sha256: str
    physics_sha256: str
    evidence_sha256: str
    provenance_sha256: str
    bom_summary: BomCostCarbonSummary
    drawing_2d: Drawing2DArtifact
    calc_book: CalculationBookArtifact
    output_dir: str
    replay_manifest: ReplayArchiveManifest | None = None
    replay_verification: ReplayVerificationResult | None = None
    receipt_sha256: str = ""
    schema: str = DELIVERY_SCHEMA
    vendor_neutral: bool = True
    engineering_release: bool = False

    def __post_init__(self) -> None:
        enforce_non_release(self.engineering_release, "DeliveryPackageReceipt")
        require(self.vendor_neutral is True, "vendor_neutral must be True")
        require(self.schema == DELIVERY_SCHEMA, f"schema must be {DELIVERY_SCHEMA!r}")
        did = require_non_empty_str(self.design_id, "design_id")
        sg = validate_sha256(self.structural_graph_sha256, "structural_graph_sha256")
        geo = validate_sha256(self.geometry_sha256, "geometry_sha256")
        phy = validate_sha256(self.physics_sha256, "physics_sha256")
        evi = validate_sha256(self.evidence_sha256, "evidence_sha256")
        prov = validate_sha256(self.provenance_sha256, "provenance_sha256")
        require(prov == compute_provenance_chain_sha256(did, sg, geo, phy, evi), "provenance mismatch")

        for label, sub in (
            ("bom_summary", self.bom_summary),
            ("drawing_2d", self.drawing_2d),
            ("calc_book", self.calc_book),
        ):
            require(sub.design_id == did, f"{label}.design_id mismatch")
            require(sub.provenance_sha256 == prov, f"{label}.provenance_sha256 mismatch")
            enforce_non_release(sub.engineering_release, label)

        if self.replay_manifest is not None:
            require(self.replay_manifest.provenance_sha256 == prov, "replay_manifest provenance mismatch")
            enforce_non_release(self.replay_manifest.engineering_release, "replay_manifest")
        if self.replay_verification is not None:
            enforce_non_release(self.replay_verification.engineering_release, "replay_verification")

        if not self.receipt_sha256:
            object.__setattr__(self, "receipt_sha256", seal_payload(self.to_dict(), exclude_keys=("receipt_sha256",)))
        else:
            validate_sha256(self.receipt_sha256, "receipt_sha256")

    def to_dict(self) -> dict[str, Any]:
        return to_plain(self)
