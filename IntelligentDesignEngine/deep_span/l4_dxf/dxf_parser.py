"""Zero-dependency pure-Python ASCII DXF parser and writer for 2D bridge cross-sections.

Supports ``LWPOLYLINE`` (including bulge arc segments), ``POLYLINE``/``VERTEX``/``SEQEND``,
``LINE``, ``ARC``, ``CIRCLE``, ``POINT``, rational ``SPLINE``, ``ELLIPSE``,
and nested ``INSERT`` / ``BLOCK`` instances from model space,
``$INSUNITS`` normalization (mm/cm/m -> mm), layer-based semantic classification with
geometric fallback, endpoint chaining within configurable snap tolerance, collinear and
duplicate vertex cleanup, self-intersection detection, orientation normalization, and
deterministic ASCII DXF synthesis for round-trip testing. A binary file can
also supply the same group codes via the optional low-level ezdxf reader.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, Mapping, Sequence

PARSED_DXF_SCHEMA = "L4-DXF-PARSED-1"

Point2D = tuple[float, float]
Tag = tuple[int, str]

INSUNITS_MAP: dict[int, str] = {
    4: "mm",
    5: "cm",
    6: "m",
}

UNIT_TO_MM: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
}

UNIT_TO_INSUNITS: dict[str, int] = {
    "mm": 4,
    "cm": 5,
    "m": 6,
}

DEFAULT_LAYER_ALIASES: dict[str, tuple[str, ...]] = {
    "bridge_section": (
        "bridge_section",
        "bridge",
        "section",
        "girder",
        "box_girder",
        "t_beam",
        "deck",
        "soffit",
        "main_girder",
        "profile",
        "主梁",
        "箱梁",
        "梁体",
        "断面",
        "桥面",
    ),
    "obstacles": (
        "obstacles",
        "obstacle",
        "barrier",
        "sound_barrier",
        "noise_barrier",
        "duct",
        "cable_duct",
        "pipe",
        "guardrail",
        "parapet",
        "clash",
        "forbidden",
        "障碍",
        "声屏障",
        "电缆槽",
        "管廊",
        "管道",
        "护栏",
    ),
    "rails": (
        "rails",
        "rail",
        "track",
        "rail_seat",
        "hang_rail",
        "挂轨",
        "轨道",
        "轨位",
    ),
}


class DxfParseError(ValueError):
    """Raised when a DXF payload fails structural or strict validation."""


def _clean_float(value: float, ndigits: int = 6) -> float:
    x = float(value)
    if not math.isfinite(x):
        raise DxfParseError(f"Non-finite numeric value in DXF geometry: {value!r}")
    rounded = round(x, ndigits)
    return 0.0 if abs(rounded) < 1e-12 else rounded


def _clean_point(pt: Point2D, ndigits: int = 6) -> Point2D:
    return (_clean_float(pt[0], ndigits), _clean_float(pt[1], ndigits))


def _parse_float(raw: str, label: str) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise DxfParseError(f"Invalid numeric DXF value for {label}: {raw!r}") from exc
    if not math.isfinite(val):
        raise DxfParseError(f"Non-finite DXF value for {label}: {raw!r}")
    return val


def _parse_int(raw: str, label: str) -> int:
    try:
        return int(raw.strip())
    except (TypeError, ValueError) as exc:
        raise DxfParseError(f"Invalid integer DXF value for {label}: {raw!r}") from exc


def polygon_signed_area(points: Sequence[Point2D]) -> float:
    """Compute signed area via shoelace formula (>0 CCW, <0 CW)."""
    n = len(points)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % n]
        total += x0 * y1 - x1 * y0
    return 0.5 * total


def _polygon_bounds(points: Sequence[Point2D]) -> dict[str, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return {
        "xmin_mm": _clean_float(min(xs)),
        "xmax_mm": _clean_float(max(xs)),
        "ymin_mm": _clean_float(min(ys)),
        "ymax_mm": _clean_float(max(ys)),
    }


def _cross(o: Point2D, a: Point2D, b: Point2D) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _point_on_segment(p: Point2D, a: Point2D, b: Point2D, eps: float = 1e-6) -> bool:
    if (
        min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps
    ):
        seg_len = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg_len <= eps:
            return math.dist(p, a) <= eps
        return abs(_cross(a, b, p)) / seg_len <= eps
    return False


def _segments_intersect(
    a: Point2D, b: Point2D, c: Point2D, d: Point2D, eps: float = 1e-6
) -> bool:
    if (
        max(a[0], b[0]) + eps < min(c[0], d[0])
        or max(c[0], d[0]) + eps < min(a[0], b[0])
        or max(a[1], b[1]) + eps < min(c[1], d[1])
        or max(c[1], d[1]) + eps < min(a[1], b[1])
    ):
        return False

    ab_len = max(math.hypot(b[0] - a[0], b[1] - a[1]), eps)
    cd_len = max(math.hypot(d[0] - c[0], d[1] - c[1]), eps)
    d1 = _cross(a, b, c) / ab_len
    d2 = _cross(a, b, d) / ab_len
    d3 = _cross(c, d, a) / cd_len
    d4 = _cross(c, d, b) / cd_len

    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and (
        (d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)
    ):
        return True

    if abs(d1) <= eps and _point_on_segment(c, a, b, eps):
        return True
    if abs(d2) <= eps and _point_on_segment(d, a, b, eps):
        return True
    if abs(d3) <= eps and _point_on_segment(a, c, d, eps):
        return True
    if abs(d4) <= eps and _point_on_segment(b, c, d, eps):
        return True
    return False


def _cavity(inner, deck):
    """Strict ring containment. Recesses and touching services remain external."""
    x, y = inner[0]
    inside = False
    perimeter = list(zip(deck, deck[1:] + deck[:1]))
    for (a, b), (u, v) in perimeter:
        if (b > y) != (v > y) and x < (u - a) * (y - b) / (v - b) + a:
            inside = not inside
    return inside and not any(
        _segments_intersect(a, b, p, q) for a, b in zip(inner, inner[1:] + inner[:1])
        for p, q in perimeter)


def _rectangular_frame(ring):
    return len(ring) == 4 and len({x for x, _ in ring}) == len({y for _, y in ring}) == 2


def _unlabelled_section(polygons):
    """Ignore sheet-shaped borders around a distinct wide section on layer 0.

    Do not strip a rectangular girder around its own cells. A border needs a
    sheet aspect ratio, with a wide, non-rectangular contour strictly inside.
    """
    largest = max(polygons, key=lambda p: abs(p.signed_area_mm2))
    box = largest.bounds_mm
    if (not _rectangular_frame(largest.vertices) or
            box["xmax_mm"] - box["xmin_mm"] > 2.2 * (box["ymax_mm"] - box["ymin_mm"])):
        return largest
    candidates = []
    for poly in polygons:
        b = poly.bounds_mm
        width, depth = b["xmax_mm"] - b["xmin_mm"], b["ymax_mm"] - b["ymin_mm"]
        if (len(poly.vertices) > 4 and width >= 1.6 * depth and
                width >= .35 * (box["xmax_mm"] - box["xmin_mm"]) and
                _cavity(poly.vertices, largest.vertices)):
            candidates.append(poly)
    return max(candidates, key=lambda p: abs(p.signed_area_mm2), default=largest)


def is_polygon_self_intersecting(points: Sequence[Point2D], eps: float = 1e-6) -> bool:
    """Return True if any non-adjacent edges intersect or adjacent edges fold back 180 deg."""
    n = len(points)
    if n < 3:
        return True

    for i in range(n):
        a = points[i - 1]
        b = points[i]
        c = points[(i + 1) % n]
        ba = (a[0] - b[0], a[1] - b[1])
        bc = (c[0] - b[0], c[1] - b[1])
        len_ba = math.hypot(ba[0], ba[1])
        len_bc = math.hypot(bc[0], bc[1])
        if len_ba <= eps or len_bc <= eps:
            return True
        sin_mag = abs(ba[0] * bc[1] - ba[1] * bc[0]) / (len_ba * len_bc)
        dot = (ba[0] * bc[0] + ba[1] * bc[1]) / (len_ba * len_bc)
        if sin_mag <= 1e-6 and dot > 0.0:
            return True

    if n < 4:
        return False

    for i in range(n):
        a = points[i]
        b = points[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c = points[j]
            d = points[(j + 1) % n]
            if _segments_intersect(a, b, c, d, eps=eps):
                return True
    return False


def _dedup_consecutive(points: Sequence[Point2D], closed: bool, tol: float) -> list[Point2D]:
    out: list[Point2D] = []
    for pt in points:
        if not out or math.dist(out[-1], pt) > tol:
            out.append(pt)
    if closed and len(out) >= 2 and math.dist(out[0], out[-1]) <= tol:
        out.pop()
    return out


def _cleanup_closed_polygon(
    points: Sequence[Point2D],
    dup_tol_mm: float = 1e-4,
    collinear_tol_mm: float = 1e-3,
) -> list[Point2D]:
    """Remove duplicate and strictly collinear interior vertices from a closed loop."""
    pts = _dedup_consecutive(points, closed=True, tol=dup_tol_mm)
    changed = True
    guard = 0
    while changed and len(pts) >= 3 and guard < 32:
        changed = False
        guard += 1
        pts = _dedup_consecutive(pts, closed=True, tol=dup_tol_mm)
        if len(pts) < 3:
            break
        cleaned: list[Point2D] = []
        n = len(pts)
        for i in range(n):
            a = pts[i - 1]
            b = pts[i]
            c = pts[(i + 1) % n]
            abx, aby = b[0] - a[0], b[1] - a[1]
            bcx, bcy = c[0] - b[0], c[1] - b[1]
            acx, acy = c[0] - a[0], c[1] - a[1]
            ac_len = math.hypot(acx, acy)
            if ac_len > dup_tol_mm:
                perp = abs(abx * acy - aby * acx) / ac_len
                dot = abx * bcx + aby * bcy
                if perp <= collinear_tol_mm and dot > 0.0:
                    changed = True
                    continue
            cleaned.append(b)
        pts = cleaned
    return [_clean_point(p) for p in pts]


def _normalize_orientation_and_start(
    points: Sequence[Point2D],
    orientation: str = "ccw",
    canonicalize_start: bool = True,
) -> tuple[tuple[Point2D, ...], float, str]:
    if orientation not in ("ccw", "cw"):
        raise DxfParseError(f"orientation must be 'ccw' or 'cw', got {orientation!r}")
    pts = list(points)
    area = polygon_signed_area(pts)
    original_orientation = "ccw" if area >= 0.0 else "cw"
    if (orientation == "ccw" and area < 0.0) or (orientation == "cw" and area > 0.0):
        pts.reverse()
        area = -area
    if canonicalize_start and pts:
        start_idx = min(range(len(pts)), key=lambda idx: (pts[idx][1], pts[idx][0]))
        pts = pts[start_idx:] + pts[:start_idx]
    return tuple(pts), _clean_float(area), original_orientation


def _discretize_arc_points(
    center: Point2D,
    radius: float,
    start_rad: float,
    sweep_rad: float,
    chord_tol_mm: float,
    end_point: Point2D | None = None,
) -> list[Point2D]:
    """Deterministically discretize a circular arc at a chord sagitta tolerance."""
    if radius <= 1e-9 or abs(sweep_rad) <= 1e-12:
        p0 = _clean_point((center[0] + radius * math.cos(start_rad), center[1] + radius * math.sin(start_rad)))
        return [p0] if end_point is None else [p0, _clean_point(end_point)]

    tol = max(float(chord_tol_mm), 1e-3)
    if tol < radius:
        cos_half = max(-1.0, min(1.0, 1.0 - tol / radius))
        max_step = 2.0 * math.acos(cos_half)
    else:
        max_step = math.pi / 6.0
    max_step = min(max_step, math.pi / 6.0)
    steps = max(2, min(4096, int(math.ceil(abs(sweep_rad) / max(max_step, 1e-4)))))

    pts: list[Point2D] = []
    for k in range(steps + 1):
        if k == steps and end_point is not None:
            pts.append(_clean_point(end_point))
        else:
            ang = start_rad + sweep_rad * (k / steps)
            pts.append(
                _clean_point(
                    (center[0] + radius * math.cos(ang), center[1] + radius * math.sin(ang))
                )
            )
    return pts


def _discretize_bulge_segment(
    p1: Point2D,
    p2: Point2D,
    bulge: float,
    chord_tol_mm: float,
) -> list[Point2D]:
    """Expand a DXF bulge segment from p1 to p2 (excluding p1, including p2)."""
    if abs(bulge) <= 1e-9:
        return [_clean_point(p2)]
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    chord = math.hypot(dx, dy)
    if chord <= 1e-9:
        return [_clean_point(p2)]

    theta = 4.0 * math.atan(bulge)
    radius = chord * (1.0 + bulge * bulge) / (4.0 * abs(bulge))
    h = chord * (1.0 - bulge * bulge) / (4.0 * bulge)
    mx = 0.5 * (p1[0] + p2[0])
    my = 0.5 * (p1[1] + p2[1])
    nx = -dy / chord
    ny = dx / chord
    cx = mx + h * nx
    cy = my + h * ny
    start_rad = math.atan2(p1[1] - cy, p1[0] - cx)

    arc_pts = _discretize_arc_points(
        center=(cx, cy),
        radius=radius,
        start_rad=start_rad,
        sweep_rad=theta,
        chord_tol_mm=chord_tol_mm,
        end_point=p2,
    )
    return arc_pts[1:]


def _expand_bulge_polyline(
    vertices: Sequence[tuple[float, float, float]],
    closed: bool,
    chord_tol_mm: float,
    dup_tol_mm: float = 1e-4,
) -> tuple[list[Point2D], bool, bool]:
    """Expand (x, y, bulge) vertices into discretized 2D points.

    Returns ``(points, effective_closed, has_arcs)``.
    """
    verts = list(vertices)
    if len(verts) < 2:
        return [(_clean_float(v[0]), _clean_float(v[1])) for v in verts], closed, False

    effective_closed = closed
    if math.dist((verts[0][0], verts[0][1]), (verts[-1][0], verts[-1][1])) <= dup_tol_mm:
        verts.pop()
        effective_closed = True

    if len(verts) < 2:
        return [(_clean_float(v[0]), _clean_float(v[1])) for v in verts], effective_closed, False

    has_arcs = False
    out: list[Point2D] = [_clean_point((verts[0][0], verts[0][1]))]
    seg_count = len(verts) if effective_closed else len(verts) - 1
    for i in range(seg_count):
        x1, y1, bulge = verts[i]
        x2, y2, _ = verts[(i + 1) % len(verts)]
        if abs(bulge) > 1e-9:
            has_arcs = True
        seg_pts = _discretize_bulge_segment((x1, y1), (x2, y2), bulge, chord_tol_mm)
        out.extend(seg_pts)

    if effective_closed and len(out) >= 2 and math.dist(out[0], out[-1]) <= dup_tol_mm:
        out.pop()

    return out, effective_closed, has_arcs


@dataclass(frozen=True)
class DxfPolygon:
    layer: str
    role: str
    source_kind: str
    vertices: tuple[Point2D, ...]
    signed_area_mm2: float
    original_orientation: str
    is_self_intersecting: bool
    bounds_mm: dict[str, float]
    has_arcs: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer,
            "role": self.role,
            "source_kind": self.source_kind,
            "vertices": [[p[0], p[1]] for p in self.vertices],
            "signed_area_mm2": self.signed_area_mm2,
            "original_orientation": self.original_orientation,
            "is_self_intersecting": self.is_self_intersecting,
            "bounds_mm": dict(self.bounds_mm),
            "has_arcs": self.has_arcs,
        }


@dataclass(frozen=True)
class DxfOpenChain:
    layer: str
    source_kind: str
    vertices: tuple[Point2D, ...]
    gap_mm: float
    has_arcs: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer,
            "source_kind": self.source_kind,
            "vertices": [[p[0], p[1]] for p in self.vertices],
            "gap_mm": self.gap_mm,
            "has_arcs": self.has_arcs,
        }


@dataclass(frozen=True)
class ParsedDxf:
    source_name: str
    source_sha256: str
    header_unit: str | None
    effective_unit: str
    unit_scale_to_mm: float
    classification_mode: str
    bridge_section: DxfPolygon | None
    obstacles: tuple[DxfPolygon, ...]
    rail_markers_x_mm: tuple[float, ...]
    open_chains: tuple[DxfOpenChain, ...]
    invalid_polygons: tuple[DxfPolygon, ...]
    entity_counts: dict[str, int]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    is_valid: bool
    schema: str = PARSED_DXF_SCHEMA
    engineering_release: bool = False
    interior_voids_mm: tuple[tuple[Point2D, ...], ...] = ()

    def __post_init__(self) -> None:
        if self.engineering_release is not False:
            raise ValueError("engineering_release must permanently remain False")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "source_name": self.source_name,
            "source_sha256": self.source_sha256,
            "header_unit": self.header_unit,
            "effective_unit": self.effective_unit,
            "unit_scale_to_mm": self.unit_scale_to_mm,
            "classification_mode": self.classification_mode,
            "bridge_section": self.bridge_section.to_dict() if self.bridge_section else None,
            "obstacles": [obs.to_dict() for obs in self.obstacles],
            "interior_voids_mm": [[list(p) for p in ring] for ring in self.interior_voids_mm],
            "rail_markers_x_mm": list(self.rail_markers_x_mm),
            "open_chains": [c.to_dict() for c in self.open_chains],
            "invalid_polygons": [p.to_dict() for p in self.invalid_polygons],
            "entity_counts": dict(self.entity_counts),
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "is_valid": self.is_valid,
            "engineering_release": False,
        }


def _tokenize_dxf(text: str) -> list[Tag]:
    if not isinstance(text, str) or not text.strip():
        raise DxfParseError("Empty DXF content")
    if text.startswith("AutoCAD Binary DXF"):
        raise DxfParseError("Binary DXF is not supported; supply an ASCII DXF file")

    raw_lines = text.splitlines()
    # Trim trailing blank lines only if the file ends with trailing newline artifacts
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()
    while raw_lines and not raw_lines[0].strip():
        raw_lines.pop(0)
    if len(raw_lines) % 2 != 0:
        raise DxfParseError(
            f"Malformed ASCII DXF: expected paired (group_code, value) lines, got {len(raw_lines)} lines"
        )

    tags: list[Tag] = []
    for idx in range(0, len(raw_lines), 2):
        code = _parse_int(raw_lines[idx], f"group code at line {idx + 1}")
        value = raw_lines[idx + 1].strip()
        if code != 999:
            tags.append((code, value))
    return tags


def _extract_sections(tags: Sequence[Tag]) -> dict[str, list[Tag]]:
    sections: dict[str, list[Tag]] = {}
    i = 0
    n = len(tags)
    while i < n:
        code, value = tags[i]
        if code == 0 and value.upper() == "SECTION":
            if i + 1 >= n or tags[i + 1][0] != 2:
                raise DxfParseError("DXF SECTION missing section name (group code 2)")
            sec_name = tags[i + 1][1].upper()
            i += 2
            body: list[Tag] = []
            found_end = False
            while i < n:
                if tags[i][0] == 0 and tags[i][1].upper() == "ENDSEC":
                    found_end = True
                    i += 1
                    break
                body.append(tags[i])
                i += 1
            if not found_end:
                raise DxfParseError(f"DXF SECTION '{sec_name}' missing ENDSEC")
            sections[sec_name] = body
        else:
            i += 1
    return sections


def _resolve_units(
    header_tags: Sequence[Tag],
    unit_override: str | None,
    warnings: list[str],
) -> tuple[str | None, str, float]:
    insunits_code: int | None = None
    for idx, (code, value) in enumerate(header_tags):
        if code == 9 and value.upper() == "$INSUNITS":
            if idx + 1 >= len(header_tags) or header_tags[idx + 1][0] != 70:
                raise DxfParseError("DXF $INSUNITS header variable missing group code 70 value")
            insunits_code = _parse_int(header_tags[idx + 1][1], "$INSUNITS")
            break

    header_unit: str | None = None
    if insunits_code is not None:
        if insunits_code in INSUNITS_MAP:
            header_unit = INSUNITS_MAP[insunits_code]
        elif insunits_code == 0:
            header_unit = None
            warnings.append("DXF $INSUNITS is 0 (unitless)")
        elif unit_override is None:
            raise DxfParseError(
                f"Unsupported DXF $INSUNITS code {insunits_code}; supported units are mm (4), cm (5), m (6), or pass unit_override"
            )
        else:
            warnings.append(
                f"DXF $INSUNITS code {insunits_code} overridden by explicit unit_override={unit_override!r}"
            )

    if unit_override is not None:
        norm = unit_override.strip().lower()
        if norm not in UNIT_TO_MM:
            raise DxfParseError(
                f"Unsupported unit_override {unit_override!r}; expected one of {sorted(UNIT_TO_MM)}"
            )
        return header_unit, norm, UNIT_TO_MM[norm]

    if header_unit is not None:
        return header_unit, header_unit, UNIT_TO_MM[header_unit]

    warnings.append("DXF $INSUNITS not specified; defaulting to 'mm'")
    return None, "mm", 1.0


def _group_entities(entity_tags: Sequence[Tag]) -> list[tuple[str, list[Tag]]]:
    entities: list[tuple[str, list[Tag]]] = []
    current_name: str | None = None
    current_tags: list[Tag] = []
    for code, value in entity_tags:
        if code == 0:
            if current_name is not None:
                entities.append((current_name, current_tags))
            current_name = value.upper()
            current_tags = []
        else:
            if current_name is None:
                raise DxfParseError("Unexpected DXF entity tag before entity type (code 0)")
            current_tags.append((code, value))
    if current_name is not None:
        entities.append((current_name, current_tags))
    return entities


def _validate_2d_extrusion(tags: Sequence[Tag], entity_name: str) -> None:
    for code, val in tags:
        if code in (210, 220) and abs(_parse_float(val, f"{entity_name} extrusion")) > 1e-6:
            raise DxfParseError(f"Non-planar DXF {entity_name} extrusion vector is unsupported")
        if code == 230 and abs(_parse_float(val, f"{entity_name} extrusion Z") - 1.0) > 1e-6:
            raise DxfParseError(f"Inverted/non-standard DXF {entity_name} extrusion Z is unsupported")


def _get_layer(tags: Sequence[Tag]) -> str:
    for code, val in tags:
        if code == 8:
            return val.strip() or "0"
    return "0"


def _get_tag(tags: Sequence[Tag], target_code: int, default: str | None = None) -> str:
    for code, val in tags:
        if code == target_code:
            return val
    if default is not None:
        return default
    raise DxfParseError(f"Missing required DXF group code {target_code}")


def _classify_layer(
    layer: str,
    layer_aliases: Mapping[str, Sequence[str]],
) -> str:
    norm = layer.strip().lower().replace("-", "_").replace(" ", "_")
    tokens = {t for t in norm.split("_") if t}
    # "桥面护栏" and "BRIDGE_RAIL" refer to the service, not a second girder.
    # Guardrails must take precedence over the shorter substring "rail".
    for role in ("obstacles", "rails", "bridge_section"):
        aliases = layer_aliases.get(role, ())
        for raw_alias in aliases:
            alias = raw_alias.strip().lower().replace("-", "_").replace(" ", "_")
            if not alias:
                continue
            if norm == alias or alias in tokens or alias in norm:
                return "obstacle" if role == "obstacles" else ("rail" if role == "rails" else "bridge_section")
    return "unclassified"


def _chain_open_paths(
    layer: str,
    paths: Sequence[tuple[list[Point2D], bool, str]],
    snap_tol_mm: float,
) -> tuple[list[tuple[list[Point2D], bool, str]], list[DxfOpenChain]]:
    """Chain open LINE/ARC/polyline segments on one layer into closed loops or open chains."""
    remaining: list[tuple[list[Point2D], bool, str]] = []
    for pts, has_arcs, kind in paths:
        cleaned = _dedup_consecutive(pts, closed=False, tol=1e-6)
        if len(cleaned) >= 2:
            remaining.append((cleaned, has_arcs, kind))

    closed_loops: list[tuple[list[Point2D], bool, str]] = []
    open_chains: list[DxfOpenChain] = []
    used = [False] * len(remaining)

    for start_idx in range(len(remaining)):
        if used[start_idx]:
            continue
        used[start_idx] = True
        pts0, arcs0, kind0 = remaining[start_idx]
        cur = list(pts0)
        cur_arcs = arcs0
        cur_kinds = {kind0}
        piece_count = 1

        while True:
            if (
                len(cur) >= 4
                and math.dist(cur[0], cur[-1]) <= snap_tol_mm
                and (piece_count >= 2 or len(cur) >= 4)
            ):
                break

            best_idx = -1
            best_dist = snap_tol_mm + 1.0
            best_mode = ""

            head = cur[0]
            tail = cur[-1]
            for j in range(len(remaining)):
                if used[j]:
                    continue
                cand = remaining[j][0]
                d_tail_start = math.dist(tail, cand[0])
                if d_tail_start <= snap_tol_mm and d_tail_start < best_dist:
                    best_dist, best_idx, best_mode = d_tail_start, j, "tail_fwd"
                d_tail_end = math.dist(tail, cand[-1])
                if d_tail_end <= snap_tol_mm and d_tail_end < best_dist:
                    best_dist, best_idx, best_mode = d_tail_end, j, "tail_rev"
                d_head_end = math.dist(head, cand[-1])
                if d_head_end <= snap_tol_mm and d_head_end < best_dist:
                    best_dist, best_idx, best_mode = d_head_end, j, "head_fwd"
                d_head_start = math.dist(head, cand[0])
                if d_head_start <= snap_tol_mm and d_head_start < best_dist:
                    best_dist, best_idx, best_mode = d_head_start, j, "head_rev"

            if best_idx < 0:
                break

            used[best_idx] = True
            cand_pts, cand_arcs, cand_kind = remaining[best_idx]
            cur_arcs = cur_arcs or cand_arcs
            cur_kinds.add(cand_kind)
            piece_count += 1

            if best_mode == "tail_fwd":
                cur.extend(cand_pts[1:])
            elif best_mode == "tail_rev":
                cur.extend(reversed(cand_pts[:-1]))
            elif best_mode == "head_fwd":
                cur = list(cand_pts[:-1]) + cur
            elif best_mode == "head_rev":
                cur = list(reversed(cand_pts[1:])) + cur

        gap = _clean_float(math.dist(cur[0], cur[-1]))
        source_label = "CHAINED_SEGMENTS" if piece_count > 1 else next(iter(cur_kinds))
        if gap <= snap_tol_mm and len(_dedup_consecutive(cur, closed=True, tol=1e-4)) >= 3:
            closed_loops.append((cur[:-1], cur_arcs, source_label))
        else:
            open_chains.append(
                DxfOpenChain(
                    layer=layer,
                    source_kind=source_label,
                    vertices=tuple(_clean_point(p) for p in cur),
                    gap_mm=gap,
                    has_arcs=cur_arcs,
                )
            )

    return closed_loops, open_chains


def parse_dxf(
    text: str | bytes,
    *,
    source_name: str = "inline.dxf",
    unit_override: str | None = None,
    chord_tol_mm: float = 5.0,
    snap_tol_mm: float = 1.0,
    collinear_tol_mm: float = 1e-3,
    min_area_mm2: float = 1.0,
    orientation: str = "ccw",
    canonicalize_start: bool = True,
    layer_aliases: Mapping[str, Sequence[str]] | None = None,
    strict: bool = False,
) -> ParsedDxf:
    """Parse text or original file bytes into validated, normalized 2D geometry."""
    from ._dxf_geometry import binary_tags, ellipse, expand_instances, spline

    if not math.isfinite(chord_tol_mm) or chord_tol_mm <= 0.0:
        raise DxfParseError("chord_tol_mm must be positive")
    if not math.isfinite(snap_tol_mm) or snap_tol_mm < 0.0:
        raise DxfParseError("snap_tol_mm must be non-negative")

    aliases = layer_aliases if layer_aliases is not None else DEFAULT_LAYER_ALIASES
    raw = text.encode("utf-8") if isinstance(text, str) else text
    if not isinstance(raw, bytes) or len(raw) > 32 * 1024 * 1024:
        raise DxfParseError("Expected DXF text or bytes of at most 32 MiB")
    source_sha256 = hashlib.sha256(raw).hexdigest()
    binary = raw.startswith(b"AutoCAD Binary DXF")
    if binary:
        tags = binary_tags(raw)
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw.decode("gb18030")
            except UnicodeDecodeError as exc:
                raise DxfParseError("DXF text must be UTF-8 or GBK/GB18030") from exc
        tags = _tokenize_dxf(text)
    tags = [(code, re.sub(r"\\U\+([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), value)
             if r"\U+" in value else value) for code, value in tags]
    sections = _extract_sections(tags)

    if "ENTITIES" not in sections:
        raise DxfParseError("DXF missing required ENTITIES section")

    warnings: list[str] = []
    if binary:
        warnings.append("Binary DXF decoded using ezdxf")
    errors: list[str] = []
    header_unit, effective_unit, scale = _resolve_units(
        sections.get("HEADER", ()),
        unit_override=unit_override,
        warnings=warnings,
    )

    entity_counts: dict[str, int] = {}
    hidden = {_get_tag(row, 2).casefold() for kind, row in _group_entities(sections.get("TABLES", ()))
              if kind == "LAYER" and (_parse_int(_get_tag(row, 62, "7"), "layer color") < 0
                                      or _parse_int(_get_tag(row, 70, "0"), "layer flags") & 1)}
    if hidden:
        warnings.append(f"Skipped {len(hidden)} off or frozen drawing layers")
    entities = expand_instances(_group_entities(sections["ENTITIES"]),
                                _group_entities(sections.get("BLOCKS", ())), scale, entity_counts, warnings, hidden)

    raw_closed: list[tuple[str, list[Point2D], bool, str]] = []
    raw_open_by_layer: dict[str, list[tuple[list[Point2D], bool, str]]] = {}
    rail_points_x: list[float] = []

    idx = 0
    while idx < len(entities):
        etype, etags, transform = entities[idx]
        entity_counts[etype] = entity_counts.get(etype, 0) + 1
        layer = _get_layer(etags)
        local_tol = chord_tol_mm / transform.stretch
        if re.search(r"(?:^|[-_ ])(?:dims?|dimensions?|title_?block|border|anno|defpoints|centerline)(?:$|[-_ ])"
                     r"|^frame$|图框|尺寸标注|标题栏|中心线", layer, re.I):
            idx += 1
            if etype == "POLYLINE":
                while idx < len(entities) and entities[idx][0] in ("VERTEX", "SEQEND"):
                    idx += 1
            continue

        if etype in {"ELLIPSE", "SPLINE"}:
            _validate_2d_extrusion(etags, etype)
            pts, closed = (ellipse(etags, scale, local_tol) if etype == "ELLIPSE"
                           else spline(etags, scale, local_tol, warnings))
            pts = list(map(transform, pts))
            if closed:
                raw_closed.append((layer, pts, True, etype))
            else:
                raw_open_by_layer.setdefault(layer, []).append((pts, True, etype))
            idx += 1
            continue

        if etype == "LWPOLYLINE":
            _validate_2d_extrusion(etags, etype)
            layer = _get_layer(etags)
            flags = _parse_int(_get_tag(etags, 70, "0"), "LWPOLYLINE flags")
            closed = bool(flags & 1)
            verts: list[tuple[float, float, float]] = []
            cur_x: float | None = None
            cur_y: float | None = None
            cur_bulge = 0.0
            for code, val in etags:
                if code == 10:
                    if cur_x is not None:
                        if cur_y is None:
                            raise DxfParseError("LWPOLYLINE vertex missing Y coordinate (code 20)")
                        verts.append((cur_x * scale, cur_y * scale, cur_bulge))
                    cur_x = _parse_float(val, "LWPOLYLINE x")
                    cur_y = None
                    cur_bulge = 0.0
                elif code == 20:
                    cur_y = _parse_float(val, "LWPOLYLINE y")
                elif code == 42:
                    cur_bulge = _parse_float(val, "LWPOLYLINE bulge")
            if cur_x is not None:
                if cur_y is None:
                    raise DxfParseError("LWPOLYLINE last vertex missing Y coordinate (code 20)")
                verts.append((cur_x * scale, cur_y * scale, cur_bulge))

            if len(verts) < 2:
                errors.append(f"LWPOLYLINE on layer '{layer}' has fewer than 2 vertices")
            else:
                pts, eff_closed, has_arcs = _expand_bulge_polyline(verts, closed, local_tol)
                pts = list(map(transform, pts))
                if eff_closed:
                    raw_closed.append((layer, pts, has_arcs, "LWPOLYLINE"))
                else:
                    raw_open_by_layer.setdefault(layer, []).append((pts, has_arcs, "LWPOLYLINE"))
            idx += 1

        elif etype == "POLYLINE":
            _validate_2d_extrusion(etags, etype)
            layer = _get_layer(etags)
            flags = _parse_int(_get_tag(etags, 70, "0"), "POLYLINE flags")
            if flags & (16 | 64):
                raise DxfParseError("3D polygon/polyface mesh POLYLINE entities are unsupported")
            closed = bool(flags & 1)
            verts = []
            found_seqend = False
            idx += 1
            while idx < len(entities):
                sub_type, sub_tags, _ = entities[idx]
                entity_counts[sub_type] = entity_counts.get(sub_type, 0) + 1
                idx += 1
                if sub_type == "SEQEND":
                    found_seqend = True
                    break
                if sub_type == "VERTEX":
                    vflags = _parse_int(_get_tag(sub_tags, 70, "0"), "VERTEX flags")
                    if vflags & 16:
                        continue
                    vx = _parse_float(_get_tag(sub_tags, 10), "VERTEX x") * scale
                    vy = _parse_float(_get_tag(sub_tags, 20), "VERTEX y") * scale
                    vbulge = _parse_float(_get_tag(sub_tags, 42, "0.0"), "VERTEX bulge")
                    verts.append((vx, vy, vbulge))
            if not found_seqend:
                raise DxfParseError(f"POLYLINE on layer '{layer}' missing terminating SEQEND")
            if len(verts) < 2:
                errors.append(f"POLYLINE on layer '{layer}' has fewer than 2 vertices")
            else:
                pts, eff_closed, has_arcs = _expand_bulge_polyline(verts, closed, local_tol)
                pts = list(map(transform, pts))
                if eff_closed:
                    raw_closed.append((layer, pts, has_arcs, "POLYLINE"))
                else:
                    raw_open_by_layer.setdefault(layer, []).append((pts, has_arcs, "POLYLINE"))

        elif etype == "LINE":
            _validate_2d_extrusion(etags, etype)
            layer = _get_layer(etags)
            x1 = _parse_float(_get_tag(etags, 10), "LINE x1") * scale
            y1 = _parse_float(_get_tag(etags, 20), "LINE y1") * scale
            x2 = _parse_float(_get_tag(etags, 11), "LINE x2") * scale
            y2 = _parse_float(_get_tag(etags, 21), "LINE y2") * scale
            x1, y1 = transform((x1, y1))
            x2, y2 = transform((x2, y2))
            role_hint = _classify_layer(layer, aliases)
            if role_hint == "rail":
                rail_points_x.append(_clean_float(0.5 * (x1 + x2)))
            else:
                raw_open_by_layer.setdefault(layer, []).append(
                    ([_clean_point((x1, y1)), _clean_point((x2, y2))], False, "LINE")
                )
            idx += 1

        elif etype == "ARC":
            _validate_2d_extrusion(etags, etype)
            layer = _get_layer(etags)
            cx = _parse_float(_get_tag(etags, 10), "ARC cx") * scale
            cy = _parse_float(_get_tag(etags, 20), "ARC cy") * scale
            radius = _parse_float(_get_tag(etags, 40), "ARC radius") * scale
            if radius <= 0.0:
                raise DxfParseError(f"ARC on layer '{layer}' has non-positive radius {radius}")
            start_deg = _parse_float(_get_tag(etags, 50), "ARC start_angle")
            end_deg = _parse_float(_get_tag(etags, 51), "ARC end_angle")
            sweep_deg = (end_deg - start_deg) % 360.0
            if sweep_deg <= 1e-9:
                sweep_deg = 360.0
            pts = _discretize_arc_points(
                center=(cx, cy),
                radius=radius,
                start_rad=math.radians(start_deg),
                sweep_rad=math.radians(sweep_deg),
                chord_tol_mm=local_tol,
            )
            pts = list(map(transform, pts))
            if sweep_deg >= 360.0 - 1e-6:
                raw_closed.append((layer, pts[:-1], True, "ARC"))
            else:
                raw_open_by_layer.setdefault(layer, []).append((pts, True, "ARC"))
            idx += 1

        elif etype == "CIRCLE":
            _validate_2d_extrusion(etags, etype)
            layer = _get_layer(etags)
            cx = _parse_float(_get_tag(etags, 10), "CIRCLE cx") * scale
            cy = _parse_float(_get_tag(etags, 20), "CIRCLE cy") * scale
            radius = _parse_float(_get_tag(etags, 40), "CIRCLE radius") * scale
            if radius <= 0.0:
                raise DxfParseError(f"CIRCLE on layer '{layer}' has non-positive radius {radius}")
            pts = _discretize_arc_points(
                center=(cx, cy),
                radius=radius,
                start_rad=0.0,
                sweep_rad=2.0 * math.pi,
                chord_tol_mm=local_tol,
            )
            pts = list(map(transform, pts))
            raw_closed.append((layer, pts[:-1], True, "CIRCLE"))
            idx += 1

        elif etype == "POINT":
            _validate_2d_extrusion(etags, etype)
            layer = _get_layer(etags)
            px = _parse_float(_get_tag(etags, 10), "POINT x") * scale
            py = _parse_float(_get_tag(etags, 20), "POINT y") * scale
            px, _ = transform((px, py))
            role_hint = _classify_layer(layer, aliases)
            if role_hint == "rail":
                rail_points_x.append(_clean_float(px))
            else:
                warnings.append(f"Ignored non-rail POINT entity on layer '{layer}'")
            idx += 1

        else:
            warnings.append(f"Ignored unsupported DXF entity '{etype}'")
            idx += 1

    # Chain open paths per layer
    open_chains: list[DxfOpenChain] = []
    for layer, paths in raw_open_by_layer.items():
        chained_closed, layer_open = _chain_open_paths(layer, paths, snap_tol_mm=snap_tol_mm)
        for pts, has_arcs, source_kind in chained_closed:
            raw_closed.append((layer, pts, has_arcs, source_kind))
        open_chains.extend(layer_open)

    # Validate, clean, and orient all closed polygons
    valid_polygons: list[DxfPolygon] = []
    invalid_polygons: list[DxfPolygon] = []

    for layer, pts, has_arcs, source_kind in raw_closed:
        role = _classify_layer(layer, aliases)
        cleaned = _cleanup_closed_polygon(
            pts, dup_tol_mm=1e-4, collinear_tol_mm=collinear_tol_mm
        )
        if len(cleaned) < 3:
            errors.append(
                f"Degenerate closed contour on layer '{layer}' ({source_kind}): fewer than 3 vertices after cleanup"
            )
            continue

        norm_pts, signed_area, orig_orient = _normalize_orientation_and_start(
            cleaned, orientation=orientation, canonicalize_start=canonicalize_start
        )
        bounds = _polygon_bounds(norm_pts)
        self_int = is_polygon_self_intersecting(norm_pts)

        poly = DxfPolygon(
            layer=layer,
            role=role,
            source_kind=source_kind,
            vertices=norm_pts,
            signed_area_mm2=signed_area,
            original_orientation=orig_orient,
            is_self_intersecting=self_int,
            bounds_mm=bounds,
            has_arcs=has_arcs,
        )

        if self_int:
            invalid_polygons.append(poly)
            errors.append(
                f"Self-intersecting polygon detected on layer '{layer}' ({source_kind}, {len(norm_pts)} vertices)"
            )
            continue

        if abs(signed_area) < min_area_mm2:
            invalid_polygons.append(poly)
            errors.append(
                f"Degenerate zero/tiny-area polygon on layer '{layer}' (area={abs(signed_area):.4f} mm^2 < {min_area_mm2} mm^2)"
            )
            continue

        if role == "rail":
            cx = 0.5 * (bounds["xmin_mm"] + bounds["xmax_mm"])
            rail_points_x.append(_clean_float(cx))
            continue

        valid_polygons.append(poly)

    # Report unclosed chains on geometric layers as actionable errors
    for chain in open_chains:
        role_hint = _classify_layer(chain.layer, aliases)
        if role_hint != "rail":
            errors.append(
                f"Unclosed contour on layer '{chain.layer}' ({chain.source_kind}, endpoint gap={chain.gap_mm:.2f} mm > snap_tol={snap_tol_mm:.2f} mm)"
            )

    # Layer-based semantic classification with geometric fallback
    explicit_bridge = [p for p in valid_polygons if p.role == "bridge_section"]
    explicit_obstacles = [p for p in valid_polygons if p.role == "obstacle"]
    unclassified = [p for p in valid_polygons if p.role == "unclassified"]

    bridge_section: DxfPolygon | None = None
    obstacles: list[DxfPolygon] = list(explicit_obstacles)
    voids = set()

    if explicit_bridge:
        bridge_section = max(explicit_bridge, key=lambda p: abs(p.signed_area_mm2))
        if len(explicit_bridge) > 1:
            warnings.append(
                f"Multiple bridge_section polygons found ({len(explicit_bridge)}); selected largest area contour"
            )
        classification_mode = "hybrid" if unclassified else "layer_semantic"
    elif unclassified:
        primary = _unlabelled_section(unclassified)
        bridge_section = replace(primary, role="bridge_section")
        unclassified.remove(primary)
        classification_mode = "geometric_fallback"
        warnings.append(
            "No explicit bridge_section layer found; selected the largest section after drawing frame checks"
        )
    else:
        classification_mode = "unresolved"
        errors.append("No valid closed bridge cross-section polygon found in DXF ENTITIES")

    if bridge_section:
        # Never suppress a declared obstacle. An unlabelled ring wholly inside
        # solid concrete is a cell, but a duct in a T-beam recess is external.
        deck = bridge_section.vertices
        for poly in explicit_bridge:
            if poly is not bridge_section and _cavity(poly.vertices, deck):
                voids.add(poly.vertices)
        for poly in unclassified:
            ring = poly.vertices
            if _cavity(ring, deck):
                voids.add(ring)
                warnings.append(f"Excluded internal section void from obstacles on layer '{poly.layer}'")
            elif _rectangular_frame(ring) and _cavity(deck, ring):
                warnings.append(f"Ignored enclosing rectangular drawing frame on layer '{poly.layer}'")
            elif ring == deck:
                warnings.append("Ignored repeated bridge perimeter")
            else:
                obstacles.append(replace(poly, role="obstacle"))

    # Deterministic ordering of obstacles (left-to-right, bottom-to-top) and rail markers
    obstacles.sort(key=lambda p: (p.bounds_mm["xmin_mm"], p.bounds_mm["ymin_mm"], -abs(p.signed_area_mm2)))
    dedup_rails: list[float] = []
    for rx in sorted(rail_points_x):
        if not dedup_rails or abs(rx - dedup_rails[-1]) > 1e-3:
            dedup_rails.append(rx)

    is_valid = (bridge_section is not None) and (len(errors) == 0)

    result = ParsedDxf(
        source_name=source_name,
        source_sha256=source_sha256,
        header_unit=header_unit,
        effective_unit=effective_unit,
        unit_scale_to_mm=scale,
        classification_mode=classification_mode,
        bridge_section=bridge_section,
        obstacles=tuple(obstacles),
        interior_voids_mm=tuple(sorted(voids)),
        rail_markers_x_mm=tuple(dedup_rails),
        open_chains=tuple(open_chains),
        invalid_polygons=tuple(invalid_polygons),
        entity_counts=dict(sorted(entity_counts.items())),
        warnings=tuple(warnings),
        errors=tuple(errors),
        is_valid=is_valid,
        engineering_release=False,
    )

    if strict and not result.is_valid:
        raise DxfParseError("; ".join(result.errors))
    return result


def parse_dxf_file(path: str | Path, **kwargs: Any) -> ParsedDxf:
    """Preserve the byte digest across text encodings and binary DXF."""
    file_path = Path(path)
    if file_path.stat().st_size > 32 * 1024 * 1024:
        raise DxfParseError("Expected a DXF file of at most 32 MiB")
    kwargs.setdefault("source_name", file_path.name)
    return parse_dxf(file_path.read_bytes(), **kwargs)


def _fmt(val: float) -> str:
    cleaned = _clean_float(val, ndigits=6)
    return f"{cleaned:.6f}".rstrip("0").rstrip(".") or "0"


def write_ascii_dxf(
    *,
    lwpolylines: Sequence[Mapping[str, Any]] = (),
    polylines: Sequence[Mapping[str, Any]] = (),
    lines: Sequence[Mapping[str, Any]] = (),
    arcs: Sequence[Mapping[str, Any]] = (),
    circles: Sequence[Mapping[str, Any]] = (),
    points: Sequence[Mapping[str, Any]] = (),
    dxf_unit: str = "mm",
    input_unit: str = "mm",
    include_insunits: bool = True,
    path: str | Path | None = None,
) -> str:
    """Synthesize a clean deterministic ASCII DXF string (and optionally write to disk).

    Coordinate values provided in ``input_unit`` are converted into ``dxf_unit`` before
    emitting entities, allowing exact round-trip testing across mm/cm/m units.

    Supported entity mappings:
      - ``lwpolylines``: ``{"vertices": [(x, y), ...], "bulges": [...], "closed": True, "layer": "BRIDGE_SECTION"}``
      - ``polylines``: ``{"vertices": [(x, y), ...], "bulges": [...], "closed": True, "layer": "BRIDGE_SECTION"}``
      - ``lines``: ``{"start": (x1, y1), "end": (x2, y2), "layer": "BRIDGE_SECTION"}``
      - ``arcs``: ``{"center": (cx, cy), "radius": r, "start_deg": a0, "end_deg": a1, "layer": "BRIDGE_SECTION"}``
      - ``circles``: ``{"center": (cx, cy), "radius": r, "layer": "OBSTACLES"}``
      - ``points``: ``{"point": (x, y), "layer": "RAILS"}``
    """
    in_u = input_unit.strip().lower()
    out_u = dxf_unit.strip().lower()
    if in_u not in UNIT_TO_MM:
        raise DxfParseError(f"Unsupported input_unit {input_unit!r}")
    if out_u not in UNIT_TO_MM:
        raise DxfParseError(f"Unsupported dxf_unit {dxf_unit!r}")
    factor = UNIT_TO_MM[in_u] / UNIT_TO_MM[out_u]

    out: list[str] = []

    def emit(code: int, value: Any) -> None:
        out.append(str(code))
        out.append(str(value))

    emit(999, "L4-DXF deterministic ASCII DXF (engineering_release: false)")
    emit(0, "SECTION")
    emit(2, "HEADER")
    emit(9, "$ACADVER")
    emit(1, "AC1015")
    if include_insunits:
        emit(9, "$INSUNITS")
        emit(70, UNIT_TO_INSUNITS[out_u])
    emit(0, "ENDSEC")

    emit(0, "SECTION")
    emit(2, "ENTITIES")

    for spec in lwpolylines:
        verts = list(spec["vertices"])
        bulges = list(spec.get("bulges", [0.0] * len(verts)))
        if len(bulges) != len(verts):
            raise DxfParseError("lwpolyline bulges length must match vertices length")
        closed = bool(spec.get("closed", True))
        layer = str(spec.get("layer", "0"))
        emit(0, "LWPOLYLINE")
        emit(8, layer)
        emit(90, len(verts))
        emit(70, 1 if closed else 0)
        for (vx, vy), bulge in zip(verts, bulges):
            emit(10, _fmt(float(vx) * factor))
            emit(20, _fmt(float(vy) * factor))
            if abs(float(bulge)) > 1e-12:
                emit(42, _fmt(float(bulge)))

    for spec in polylines:
        verts = list(spec["vertices"])
        bulges = list(spec.get("bulges", [0.0] * len(verts)))
        if len(bulges) != len(verts):
            raise DxfParseError("polyline bulges length must match vertices length")
        closed = bool(spec.get("closed", True))
        layer = str(spec.get("layer", "0"))
        emit(0, "POLYLINE")
        emit(8, layer)
        emit(66, 1)
        emit(70, 1 if closed else 0)
        for (vx, vy), bulge in zip(verts, bulges):
            emit(0, "VERTEX")
            emit(8, layer)
            emit(10, _fmt(float(vx) * factor))
            emit(20, _fmt(float(vy) * factor))
            if abs(float(bulge)) > 1e-12:
                emit(42, _fmt(float(bulge)))
        emit(0, "SEQEND")
        emit(8, layer)

    for spec in lines:
        p1 = spec["start"]
        p2 = spec["end"]
        layer = str(spec.get("layer", "0"))
        emit(0, "LINE")
        emit(8, layer)
        emit(10, _fmt(float(p1[0]) * factor))
        emit(20, _fmt(float(p1[1]) * factor))
        emit(11, _fmt(float(p2[0]) * factor))
        emit(21, _fmt(float(p2[1]) * factor))

    for spec in arcs:
        cx, cy = spec["center"]
        radius = float(spec["radius"]) * factor
        start_deg = float(spec["start_deg"])
        end_deg = float(spec["end_deg"])
        layer = str(spec.get("layer", "0"))
        emit(0, "ARC")
        emit(8, layer)
        emit(10, _fmt(float(cx) * factor))
        emit(20, _fmt(float(cy) * factor))
        emit(40, _fmt(radius))
        emit(50, _fmt(start_deg))
        emit(51, _fmt(end_deg))

    for spec in circles:
        cx, cy = spec["center"]
        radius = float(spec["radius"]) * factor
        layer = str(spec.get("layer", "0"))
        emit(0, "CIRCLE")
        emit(8, layer)
        emit(10, _fmt(float(cx) * factor))
        emit(20, _fmt(float(cy) * factor))
        emit(40, _fmt(radius))

    for spec in points:
        px, py = spec["point"]
        layer = str(spec.get("layer", "RAILS"))
        emit(0, "POINT")
        emit(8, layer)
        emit(10, _fmt(float(px) * factor))
        emit(20, _fmt(float(py) * factor))

    emit(0, "ENDSEC")
    emit(0, "EOF")

    dxf_text = "\n".join(out) + "\n"
    if path is not None:
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(dxf_text, encoding="utf-8")
    return dxf_text
