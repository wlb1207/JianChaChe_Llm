"""Pure 2D computational geometry adapter converting parsed DXF sections into L4-DXF-ENVELOPE-1.

Decoupled from physics solvers and aligned field-for-field with ``L4-ENVELOPE-1``.
Permanently enforces ``engineering_release: false`` and strict ODD validation.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

from .dxf_parser import (
    DxfPolygon,
    ParsedDxf,
    Point2D,
    is_polygon_self_intersecting,
    parse_dxf,
    parse_dxf_file,
    polygon_signed_area,
)

DXF_ENVELOPE_SCHEMA = "L4-DXF-ENVELOPE-1"
COMPATIBLE_ENVELOPE_SCHEMA = "L4-ENVELOPE-1"

ODD_SPAN_RANGE_M: tuple[float, float] = (15.0, 50.0)
ODD_RAILS_SUPPORTED: tuple[int, ...] = (2, 3, 4)
ODD_MIN_SECTION_WIDTH_MM = 1000.0
ODD_MIN_SECTION_HEIGHT_MM = 450.0
ODD_MIN_RAIL_SPACING_MM = 500.0
# L4 access tuple order: (body_width_mm, standing_height_mm, side_clearance_mm).
# Note: M1 Access.body uses (side_clearance_mm, standing_height_mm, body_width_mm),
# explicitly mapped in access_spec["m1_access_body_tuple"] to prevent index 0/2 mix-ups.
DEFAULT_ACCESS_MM: tuple[float, float, float] = (500.0, 1800.0, 320.0)


class EnvelopeValidationError(ValueError):
    """Raised when an input section, obstacle set, or ODD parameter is rejected."""


def _clean_float(value: float, ndigits: int = 6) -> float:
    x = float(value)
    if not math.isfinite(x):
        raise EnvelopeValidationError(f"Non-finite envelope numeric value: {value!r}")
    rounded = round(x, ndigits)
    return 0.0 if abs(rounded) < 1e-12 else rounded


def _clean_point(pt: Point2D) -> Point2D:
    return (_clean_float(pt[0]), _clean_float(pt[1]))


def _canonical_sha256(payload: dict[str, Any]) -> str:
    raw = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_access_spec(access: Sequence[float]) -> dict[str, Any]:
    """Build an explicit named access clearance dict alongside ``access``.

    In ``L4-ENVELOPE-1`` / ``L4-DXF-ENVELOPE-1``, ``access`` is ordered as
    ``(body_width_mm, standing_height_mm, side_clearance_mm)`` (default
    ``(500.0, 1800.0, 320.0)``), whereas M1 ``Access.body`` is ordered as
    ``(side_clearance_mm, standing_height_mm, body_width_mm)`` (default
    ``(200, 1800, 500)``). Naming all three dimensions plus exposing
    ``m1_access_body_tuple`` eliminates index 0 / index 2 ambiguity across modules.
    """
    if len(access) != 3:
        raise EnvelopeValidationError(
            "access must be a 3-tuple (body_width_mm, standing_height_mm, side_clearance_mm)"
        )
    if any(isinstance(v, bool) for v in access):
        raise EnvelopeValidationError(
            f"All access clearances must be numeric values in mm, got {tuple(access)!r}"
        )
    body_width_mm, standing_height_mm, side_clearance_mm = (
        _clean_float(float(v)) for v in access
    )
    if body_width_mm <= 0.0 or standing_height_mm <= 0.0 or side_clearance_mm <= 0.0:
        raise EnvelopeValidationError(
            "All access clearances must be positive, got "
            f"{(body_width_mm, standing_height_mm, side_clearance_mm)}"
        )
    return {
        "body_width_mm": body_width_mm,
        "standing_height_mm": standing_height_mm,
        "side_clearance_mm": side_clearance_mm,
        "m1_access_body_tuple": [
            side_clearance_mm,
            standing_height_mm,
            body_width_mm,
        ],
    }


def verify_l4_envelope_sha256(envelope_dict: Mapping[str, Any]) -> bool:
    """Verify the canonical SHA-256 of an ``L4-ENVELOPE-1`` dict (excluding ``envelope_sha256``).

    Computes SHA-256 over ``json.dumps(payload, sort_keys=True, ensure_ascii=False,
    separators=(",", ":"), allow_nan=False)`` after stripping ``"envelope_sha256"``,
    requiring ``schema == "L4-ENVELOPE-1"`` and absence of ``"compatible_envelope_schema"``.
    """
    if not isinstance(envelope_dict, Mapping):
        return False
    if envelope_dict.get("schema") != COMPATIBLE_ENVELOPE_SCHEMA:
        return False
    if "compatible_envelope_schema" in envelope_dict:
        return False
    expected = envelope_dict.get("envelope_sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        return False
    payload = {k: v for k, v in envelope_dict.items() if k != "envelope_sha256"}
    try:
        actual = _canonical_sha256(payload)
    except (TypeError, ValueError):
        return False
    return actual == expected


def _rectangle(x0: float, y0: float, x1: float, y1: float) -> tuple[Point2D, ...]:
    ax, bx = _clean_float(min(x0, x1)), _clean_float(max(x0, x1))
    ay, by = _clean_float(min(y0, y1)), _clean_float(max(y0, y1))
    return ((ax, ay), (bx, ay), (bx, by), (ax, by))


def _convex_hull_ccw(points: Sequence[Point2D]) -> tuple[Point2D, ...]:
    """Andrew's monotone chain 2D convex hull in CCW order."""
    uniq = sorted({(_clean_float(p[0]), _clean_float(p[1])) for p in points})
    if len(uniq) <= 2:
        return tuple(uniq)

    def cross(o: Point2D, a: Point2D, b: Point2D) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Point2D] = []
    for p in uniq:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 1e-9:
            lower.pop()
        lower.append(p)

    upper: list[Point2D] = []
    for p in reversed(uniq):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 1e-9:
            upper.pop()
        upper.append(p)

    hull = lower[:-1] + upper[:-1]
    start_idx = min(range(len(hull)), key=lambda i: (hull[i][1], hull[i][0]))
    hull = hull[start_idx:] + hull[:start_idx]
    return tuple(hull)


def _line_intersection(
    p1: Point2D, p2: Point2D, p3: Point2D, p4: Point2D
) -> Point2D | None:
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) <= 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def _raw_offset_ccw(
    polygon: Sequence[Point2D],
    distance_mm: float,
    miter_limit: float = 2.0,
) -> tuple[Point2D, ...]:
    """Local outward bevel/miter offset for a CCW polygon."""
    pts = list(polygon)
    n = len(pts)
    if n < 3 or distance_mm <= 0.0:
        return tuple(_clean_point(p) for p in pts)

    edges: list[tuple[Point2D, Point2D, Point2D, Point2D]] = []
    for i in range(n):
        p0 = pts[i]
        p1 = pts[(i + 1) % n]
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            continue
        tx, ty = dx / length, dy / length
        nx, ny = ty, -tx  # outward right-hand normal for CCW polygon
        a = (p0[0] + distance_mm * nx, p0[1] + distance_mm * ny)
        b = (p1[0] + distance_mm * nx, p1[1] + distance_mm * ny)
        edges.append((a, b, (tx, ty), p0))

    m = len(edges)
    if m < 3:
        return tuple(_clean_point(p) for p in pts)

    out: list[Point2D] = []
    for i in range(m):
        a_prev, b_prev, t_prev, _ = edges[i - 1]
        a_curr, b_curr, t_curr, vtx = edges[i]
        cross = t_prev[0] * t_curr[1] - t_prev[1] * t_curr[0]
        inter = _line_intersection(a_prev, b_prev, a_curr, b_curr)
        if cross > 1e-9:
            # Convex corner: miter if within limit, else beveled join
            if inter is not None and math.dist(vtx, inter) <= miter_limit * distance_mm:
                out.append(_clean_point(inter))
            else:
                out.append(_clean_point(b_prev))
                out.append(_clean_point(a_curr))
        elif cross < -1e-9:
            # Reflex corner: use intersection if well-behaved, else midpoint fallback
            if inter is not None and math.dist(vtx, inter) <= 3.0 * distance_mm:
                out.append(_clean_point(inter))
            else:
                out.append(_clean_point((0.5 * (b_prev[0] + a_curr[0]), 0.5 * (b_prev[1] + a_curr[1]))))
        else:
            out.append(_clean_point(a_curr))

    dedup: list[Point2D] = []
    for pt in out:
        if not dedup or math.dist(dedup[-1], pt) > 1e-3:
            dedup.append(pt)
    if len(dedup) >= 2 and math.dist(dedup[0], dedup[-1]) <= 1e-3:
        dedup.pop()
    if len(dedup) >= 3:
        if polygon_signed_area(dedup) < 0.0:
            dedup.reverse()
        start_idx = min(range(len(dedup)), key=lambda idx: (dedup[idx][1], dedup[idx][0]))
        dedup = dedup[start_idx:] + dedup[:start_idx]
    return tuple(dedup)


def offset_polygon_outward(
    polygon: Sequence[Point2D],
    distance_mm: float,
    miter_limit: float = 2.0,
) -> tuple[Point2D, ...]:
    """Compute a guaranteed simple, CCW conservative outward offset polygon."""
    pts = list(polygon)
    if len(pts) < 3:
        raise EnvelopeValidationError("Cannot offset a polygon with fewer than 3 vertices")
    if polygon_signed_area(pts) < 0.0:
        pts.reverse()
    if distance_mm <= 0.0:
        return tuple(_clean_point(p) for p in pts)

    candidate = _raw_offset_ccw(pts, distance_mm=distance_mm, miter_limit=miter_limit)
    if (
        len(candidate) >= 3
        and polygon_signed_area(candidate) > 1.0
        and not is_polygon_self_intersecting(candidate)
    ):
        return candidate

    # Conservative fallback for deep concave notches where opposite offset walls merge:
    # outward offset of the convex hull is guaranteed simple and strictly encloses the profile.
    hull = _convex_hull_ccw(pts)
    hull_offset = _raw_offset_ccw(hull, distance_mm=distance_mm, miter_limit=miter_limit)
    if len(hull_offset) >= 3 and not is_polygon_self_intersecting(hull_offset):
        return hull_offset

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return _rectangle(
        min(xs) - distance_mm,
        min(ys) - distance_mm,
        max(xs) + distance_mm,
        max(ys) + distance_mm,
    )


def _extract_soffit_support_segments(
    profile: Sequence[Point2D],
    profile_ymin: float,
    profile_height: float,
    max_slope_deg: float = 3.0,
    min_segment_dx_mm: float = 150.0,
) -> tuple[list[tuple[float, float, float]], float, float, float]:
    """Identify downward-facing flat/low-slope soffit support segments near the girder bottom.

    Excludes short tangent chords from curved corner fillets while preserving true flat
    soffits, stepped twin-box soffits, multi-rib T-beam bottoms, and gentle bridge camber.
    Returns ``(segments[(x0, x1, y_avg), ...], support_lo, support_hi, soffit_band_top_y)``.
    """
    tan_limit = math.tan(math.radians(max_slope_deg))
    step_band_mm = min(600.0, 0.25 * profile_height)
    n = len(profile)

    primary_flat: list[tuple[float, float, float]] = []
    stepped_band: list[tuple[float, float, float]] = []
    short_fallback: list[tuple[float, float, float]] = []

    for i in range(n):
        a = profile[i]
        b = profile[(i + 1) % n]
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        # In a CCW polygon, bottom/soffit-facing edges travel left-to-right (dx > 0)
        if dx <= 1e-6:
            continue
        if abs(dy) / dx > tan_limit:
            continue
        y_mid = 0.5 * (a[1] + b[1])
        seg = (_clean_float(a[0]), _clean_float(b[0]), _clean_float(y_mid))
        if y_mid <= profile_ymin + step_band_mm + 1e-6:
            if dx >= min_segment_dx_mm - 1e-6 or abs(dy) <= 1e-3:
                stepped_band.append(seg)
                if abs(a[1] - profile_ymin) <= 1.0 and abs(b[1] - profile_ymin) <= 1.0:
                    primary_flat.append(seg)
            else:
                short_fallback.append(seg)

    chosen = stepped_band if stepped_band else (primary_flat if primary_flat else short_fallback)
    if not chosen:
        # Fallback to lowest edge spans if profile has a curved bottom without flat spans
        xs = [p[0] for p in profile]
        return [(_clean_float(min(xs)), _clean_float(max(xs)), _clean_float(profile_ymin))], _clean_float(min(xs)), _clean_float(max(xs)), _clean_float(profile_ymin)

    chosen.sort(key=lambda s: (s[0], s[1]))
    support_lo = min(s[0] for s in chosen)
    support_hi = max(s[1] for s in chosen)
    soffit_top_y = max(s[2] for s in chosen)
    return chosen, _clean_float(support_lo), _clean_float(support_hi), _clean_float(soffit_top_y)


def _merge_intervals(intervals: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    cleaned = sorted((min(a, b), max(a, b)) for a, b in intervals if max(a, b) > min(a, b))
    if not cleaned:
        return []
    merged = [cleaned[0]]
    for a, b in cleaned[1:]:
        prev_a, prev_b = merged[-1]
        if a <= prev_b + 1e-6:
            merged[-1] = (prev_a, max(prev_b, b))
        else:
            merged.append((a, b))
    return [(_clean_float(a), _clean_float(b)) for a, b in merged]


def _subtract_intervals(
    base: tuple[float, float],
    blocked: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    lo, hi = base
    if hi <= lo:
        return []
    free: list[tuple[float, float]] = [(lo, hi)]
    for b_lo, b_hi in _merge_intervals(blocked):
        next_free: list[tuple[float, float]] = []
        for f_lo, f_hi in free:
            if b_hi <= f_lo + 1e-9 or b_lo >= f_hi - 1e-9:
                next_free.append((f_lo, f_hi))
            else:
                if b_lo > f_lo + 1e-6:
                    next_free.append((f_lo, b_lo))
                if b_hi < f_hi - 1e-6:
                    next_free.append((b_hi, f_hi))
        free = next_free
    return [(_clean_float(a), _clean_float(b)) for a, b in free if b - a > 1e-6]


def _place_with_spacing(
    free_intervals: Sequence[tuple[float, float]],
    rails: int,
    spacing: float,
) -> list[float] | None:
    if not free_intervals:
        return None
    seats = [free_intervals[0][0]]
    iv_idx = 0
    for _ in range(1, rails):
        target = seats[-1] + spacing
        while iv_idx < len(free_intervals) and free_intervals[iv_idx][1] < target - 1e-9:
            iv_idx += 1
        if iv_idx >= len(free_intervals):
            return None
        lo, hi = free_intervals[iv_idx]
        pos = max(target, lo)
        if pos > hi + 1e-9:
            return None
        seats.append(pos)
    return seats


def _select_rail_seats(
    free_intervals: Sequence[tuple[float, float]],
    rails: int,
    min_spacing_mm: float,
    explicit_markers: Sequence[float] = (),
) -> tuple[float, ...]:
    """Select optimal unblocked rail seats within free intervals."""
    if not free_intervals:
        raise EnvelopeValidationError(
            "Obstacles completely block all available rail seats along the bridge soffit; "
            "relocate obstacles or review boarding clearance envelope"
        )

    if explicit_markers:
        if len(explicit_markers) != rails:
            raise EnvelopeValidationError(
                f"DXF RAILS layer defines {len(explicit_markers)} rail marker(s), "
                f"but rails={rails} was requested"
            )
        sorted_markers = sorted(_clean_float(x) for x in explicit_markers)
        for rx in sorted_markers:
            if not any(lo - 1e-6 <= rx <= hi + 1e-6 for lo, hi in free_intervals):
                raise EnvelopeValidationError(
                    f"Explicit DXF rail seat at x={rx:.1f} mm is blocked by an obstacle "
                    f"or lies outside the allowable soffit support envelope"
                )
        for a, b in zip(sorted_markers, sorted_markers[1:]):
            if b - a < min_spacing_mm - 1e-6:
                raise EnvelopeValidationError(
                    f"Explicit DXF rail seats at x={a:.1f} mm and x={b:.1f} mm violate "
                    f"minimum rail spacing ({min_spacing_mm:.1f} mm)"
                )
        return tuple(sorted_markers)

    # Single unobstructed interval: exact uniform spacing matching L4-ENVELOPE-1
    if len(free_intervals) == 1:
        lo, hi = free_intervals[0]
        if hi - lo < (rails - 1) * min_spacing_mm - 1e-6:
            raise EnvelopeValidationError(
                f"Remaining unobstructed soffit width ({hi - lo:.1f} mm) cannot fit {rails} rails "
                f"at minimum spacing {min_spacing_mm:.1f} mm"
            )
        step = (hi - lo) / (rails - 1)
        return tuple(_clean_float(lo + i * step) for i in range(rails))

    # Multi-interval case: exact max-min dispersion via binary search on feasible spacing
    if _place_with_spacing(free_intervals, rails, min_spacing_mm) is None:
        raise EnvelopeValidationError(
            f"Obstacles fragment or block the soffit support zone so {rails} rails cannot be placed "
            f"with minimum spacing {min_spacing_mm:.1f} mm across remaining free intervals "
            f"{[(round(a, 1), round(b, 1)) for a, b in free_intervals]}"
        )

    lo_s = min_spacing_mm
    hi_s = free_intervals[-1][1] - free_intervals[0][0]
    for _ in range(44):
        mid = 0.5 * (lo_s + hi_s)
        if _place_with_spacing(free_intervals, rails, mid) is not None:
            lo_s = mid
        else:
            hi_s = mid

    seats = _place_with_spacing(free_intervals, rails, lo_s)
    assert seats is not None
    # Anchor rightmost seat to outer free boundary if doing so preserves/increases spacing
    rightmost = free_intervals[-1][1]
    if rightmost > seats[-1] and rightmost - seats[-2] >= lo_s - 1e-6:
        seats[-1] = rightmost
    return tuple(_clean_float(x) for x in seats)


@dataclass(frozen=True)
class DxfEnvelope:
    name: str
    span_m: float
    rails: int
    section_kind: str
    polyline: tuple[Point2D, ...]
    obstacles: tuple[tuple[Point2D, ...], ...]
    interface_lock: bool
    access: tuple[float, float, float]
    access_spec: dict[str, Any]
    bounds: dict[str, float]
    rail_seats_mm: tuple[float, ...]
    tower_bounds_mm: dict[str, float]
    cantilever_bounds_mm: dict[str, float]
    vertical_clearance_mm: dict[str, float]
    support_domain: dict[str, Any]
    clearance_boundary: dict[str, Any]
    accessible_region: dict[str, Any]
    forbidden_region: dict[str, Any]
    vehicle_placement_region: dict[str, Any]
    topologies: tuple[dict[str, Any], ...]
    dxf_metadata: dict[str, Any]
    envelope_sha256: str
    schema: str = DXF_ENVELOPE_SCHEMA
    compatible_envelope_schema: str = COMPATIBLE_ENVELOPE_SCHEMA
    engineering_release: bool = False

    def __post_init__(self) -> None:
        if self.engineering_release is not False:
            raise ValueError("engineering_release must permanently remain False")

    def record(self) -> dict[str, Any]:
        """Return the self-contained JSON-serializable L4-DXF-ENVELOPE-1 contract."""
        data = asdict(self)
        data["schema"] = DXF_ENVELOPE_SCHEMA
        data["compatible_envelope_schema"] = COMPATIBLE_ENVELOPE_SCHEMA
        data["engineering_release"] = False
        return data

    def to_dict(self) -> dict[str, Any]:
        return self.record()

    def to_l4_envelope_dict(self) -> dict[str, Any]:
        """Return an L4-ENVELOPE-1 projection with recomputed canonical SHA-256.

        Transforms the contract into ``L4-ENVELOPE-1`` schema layout (``schema="L4-ENVELOPE-1"``,
        ``section_kind="polyline"``, omitting ``compatible_envelope_schema`` and ``dxf_metadata``),
        preserves ``access_spec`` alongside ``access`` and ``source_dxf_envelope_sha256`` for
        cross-contract lineage, and recomputes ``envelope_sha256`` over the exact exported
        ``L4-ENVELOPE-1`` payload (excluding ``envelope_sha256``).
        """
        payload: dict[str, Any] = {
            "schema": COMPATIBLE_ENVELOPE_SCHEMA,
            "name": self.name,
            "span_m": self.span_m,
            "rails": self.rails,
            "section_kind": "polyline",
            "polyline": self.polyline,
            "obstacles": self.obstacles,
            "interface_lock": self.interface_lock,
            "access": self.access,
            "access_spec": copy.deepcopy(self.access_spec),
            "bounds": copy.deepcopy(self.bounds),
            "rail_seats_mm": self.rail_seats_mm,
            "tower_bounds_mm": copy.deepcopy(self.tower_bounds_mm),
            "cantilever_bounds_mm": copy.deepcopy(self.cantilever_bounds_mm),
            "vertical_clearance_mm": copy.deepcopy(self.vertical_clearance_mm),
            "support_domain": copy.deepcopy(self.support_domain),
            "clearance_boundary": copy.deepcopy(self.clearance_boundary),
            "accessible_region": copy.deepcopy(self.accessible_region),
            "forbidden_region": copy.deepcopy(self.forbidden_region),
            "vehicle_placement_region": copy.deepcopy(self.vehicle_placement_region),
            "topologies": copy.deepcopy(self.topologies),
            "source_dxf_envelope_sha256": self.envelope_sha256,
            "engineering_release": False,
        }
        # A drafting reference only. Internal cells never become accessible
        # space, additional collision solids or load-bearing soffits.
        if self.dxf_metadata.get("interior_voids_mm"):
            payload["interior_voids_mm"] = copy.deepcopy(self.dxf_metadata["interior_voids_mm"])
        payload["envelope_sha256"] = _canonical_sha256(payload)
        return payload


def build_dxf_envelope(
    parsed_dxf: ParsedDxf,
    *,
    name: str,
    span_m: float,
    rails: int,
    section_kind: str = "dxf_polyline",
    interface_lock: bool = True,
    access: Sequence[float] = DEFAULT_ACCESS_MM,
    min_rail_spacing_mm: float = ODD_MIN_RAIL_SPACING_MM,
    use_dxf_rail_markers: bool = True,
) -> DxfEnvelope:
    """Convert a parsed DXF cross-section into an ODD-validated L4-DXF-ENVELOPE-1 contract."""
    if not isinstance(name, str) or not name.strip():
        raise EnvelopeValidationError("Envelope name must be a non-empty string")
    if isinstance(span_m, bool):
        raise EnvelopeValidationError("span_m must be a numeric value in meters")
    span_val = _clean_float(float(span_m))
    if not (ODD_SPAN_RANGE_M[0] <= span_val <= ODD_SPAN_RANGE_M[1]):
        raise EnvelopeValidationError(
            f"Out-of-ODD span_m={span_val} m; supported operational design domain is "
            f"[{ODD_SPAN_RANGE_M[0]}, {ODD_SPAN_RANGE_M[1]}] m"
        )
    if isinstance(rails, bool) or rails not in ODD_RAILS_SUPPORTED:
        raise EnvelopeValidationError(
            f"Out-of-ODD rails={rails!r}; supported rail counts are {list(ODD_RAILS_SUPPORTED)}"
        )

    access_spec = build_access_spec(access)
    body_width_mm = access_spec["body_width_mm"]
    standing_height_mm = access_spec["standing_height_mm"]
    side_clearance_mm = access_spec["side_clearance_mm"]
    access_tuple: tuple[float, float, float] = (
        body_width_mm,
        standing_height_mm,
        side_clearance_mm,
    )

    if not parsed_dxf.is_valid or parsed_dxf.bridge_section is None:
        reason_text = "; ".join(parsed_dxf.errors) if parsed_dxf.errors else "no valid closed bridge section"
        raise EnvelopeValidationError(
            f"Parsed DXF cross-section failed geometric validation: {reason_text}"
        )

    bridge_poly: DxfPolygon = parsed_dxf.bridge_section
    profile = tuple(_clean_point(p) for p in bridge_poly.vertices)
    if len(profile) < 3 or abs(polygon_signed_area(profile)) <= 1e-6:
        raise EnvelopeValidationError("Degenerate bridge cross-section polygon")
    if polygon_signed_area(profile) < 0.0:
        profile = tuple(reversed(profile))
    if is_polygon_self_intersecting(profile):
        raise EnvelopeValidationError("Bridge cross-section polygon is self-intersecting")

    obstacle_polys: list[tuple[Point2D, ...]] = []
    for idx, obs in enumerate(parsed_dxf.obstacles):
        pts = tuple(_clean_point(p) for p in obs.vertices)
        if len(pts) < 3 or abs(polygon_signed_area(pts)) <= 1e-6:
            raise EnvelopeValidationError(f"Obstacle #{idx} is degenerate")
        if polygon_signed_area(pts) < 0.0:
            pts = tuple(reversed(pts))
        if is_polygon_self_intersecting(pts):
            raise EnvelopeValidationError(f"Obstacle #{idx} is self-intersecting")
        obstacle_polys.append(pts)
    obstacles_tuple = tuple(obstacle_polys)

    # Compute profile bounds and overall envelope bounds
    pxs = [p[0] for p in profile]
    pys = [p[1] for p in profile]
    p_xmin, p_xmax = _clean_float(min(pxs)), _clean_float(max(pxs))
    p_ymin, p_ymax = _clean_float(min(pys)), _clean_float(max(pys))
    p_width = p_xmax - p_xmin
    p_height = p_ymax - p_ymin

    if p_width < ODD_MIN_SECTION_WIDTH_MM or p_height < ODD_MIN_SECTION_HEIGHT_MM:
        raise EnvelopeValidationError(
            f"Out-of-ODD bridge cross-section dimensions ({p_width:.1f} x {p_height:.1f} mm); "
            f"minimum required is {ODD_MIN_SECTION_WIDTH_MM:.0f} x {ODD_MIN_SECTION_HEIGHT_MM:.0f} mm"
        )

    all_xs = list(pxs)
    all_ys = list(pys)
    for obs in obstacles_tuple:
        all_xs.extend(p[0] for p in obs)
        all_ys.extend(p[1] for p in obs)
    xmin, xmax = _clean_float(min(all_xs)), _clean_float(max(all_xs))
    ymin, ymax = _clean_float(min(all_ys)), _clean_float(max(all_ys))
    total_width = xmax - xmin

    clearance = _clean_float(body_width_mm + 2.0 * side_clearance_mm)

    # Extract soffit support intervals from the bridge cross-section
    support_segs, support_lo, support_hi, soffit_top_y = _extract_soffit_support_segments(
        profile, profile_ymin=p_ymin, profile_height=p_height
    )
    seat_lo = _clean_float(support_lo + clearance)
    seat_hi = _clean_float(support_hi - clearance)
    if seat_hi <= seat_lo:
        raise EnvelopeValidationError(
            f"Locked boarding clearance ({clearance:.1f} mm per side) exceeds soffit support span "
            f"[{support_lo:.1f}, {support_hi:.1f}] mm, leaving no feasible rail seat"
        )

    # Compute conservative outward clearance polygons for bridge profile and obstacles
    offset_profile = offset_polygon_outward(profile, distance_mm=clearance)
    obstacle_clearance_rects = tuple(
        _rectangle(
            min(p[0] for p in obs) - clearance,
            min(p[1] for p in obs) - clearance,
            max(p[0] for p in obs) + clearance,
            max(p[1] for p in obs) + clearance,
        )
        for obs in obstacles_tuple
    )
    obstacle_clearance_offsets = tuple(
        offset_polygon_outward(obs, distance_mm=clearance) for obs in obstacles_tuple
    )

    # Determine which obstacles intrude into the vertical rail/under-soffit operating zone
    rail_zone_ymin = p_ymin - standing_height_mm
    rail_zone_ymax = soffit_top_y + max(300.0, side_clearance_mm)
    blocked_intervals_raw: list[tuple[float, float]] = []
    for obs in obstacles_tuple:
        o_xmin = min(p[0] for p in obs)
        o_xmax = max(p[0] for p in obs)
        o_ymin = min(p[1] for p in obs)
        o_ymax = max(p[1] for p in obs)
        if o_ymin <= rail_zone_ymax + 1e-6 and o_ymax >= rail_zone_ymin - 1e-6:
            blocked_intervals_raw.append((o_xmin - clearance, o_xmax + clearance))

    blocked_intervals = _merge_intervals(blocked_intervals_raw)
    free_intervals = _subtract_intervals((seat_lo, seat_hi), blocked_intervals)

    explicit_markers = parsed_dxf.rail_markers_x_mm if use_dxf_rail_markers else ()
    seats = _select_rail_seats(
        free_intervals=free_intervals,
        rails=rails,
        min_spacing_mm=min_rail_spacing_mm,
        explicit_markers=explicit_markers,
    )

    overhang_min = _clean_float(max(250.0, clearance / 2.0))
    overhang_max = _clean_float(max(overhang_min, total_width / 2.0 - 135.0))
    tower_min = _clean_float(max(1950.0, standing_height_mm + 150.0))
    tower_max = _clean_float(max(tower_min, tower_min + max(450.0, ymax - ymin)))

    support_domain: dict[str, Any] = {
        "vehicle_family": "single_layer_non_telescopic_rail_vehicle",
        "span_range_m": [ODD_SPAN_RANGE_M[0], ODD_SPAN_RANGE_M[1]],
        "rails_supported": list(ODD_RAILS_SUPPORTED),
        "section_inputs": [
            "box",
            "五肋T梁",
            "双箱阶梯底",
            "closed_2d_polyline_plus_obstacles",
            "ascii_dxf_2d_section",
        ],
        "dxf_units_supported": ["mm", "cm", "m"],
        "min_section_width_mm": ODD_MIN_SECTION_WIDTH_MM,
        "min_section_height_mm": ODD_MIN_SECTION_HEIGHT_MM,
        "min_rail_spacing_mm": _clean_float(min_rail_spacing_mm),
    }

    acc_y0 = _clean_float(p_ymin + standing_height_mm)
    acc_y1 = _clean_float(max(p_ymax, acc_y0 + 200.0))
    accessible_lo = _clean_float(free_intervals[0][0])
    accessible_hi = _clean_float(free_intervals[-1][1])

    accessible_region: dict[str, Any] = {
        "polygon": _rectangle(accessible_lo, acc_y0, accessible_hi, acc_y1),
        "free_interval_polygons": tuple(
            _rectangle(a, acc_y0, b, acc_y1) for a, b in free_intervals
        ),
        "free_rail_intervals_mm": [[a, b] for a, b in free_intervals],
        "rail_seat_interval_mm": [accessible_lo, accessible_hi],
        "vertical_interval_mm": [acc_y0, acc_y1],
        "derived_from": ["polyline", "obstacles", "rail_seats_mm", "access"],
    }

    forbidden_region: dict[str, Any] = {
        "obstacle_polygons": obstacles_tuple,
        "obstacle_clearance_polygons": obstacle_clearance_rects,
        "obstacle_offset_polygons": obstacle_clearance_offsets,
        "outside_profile_boundary": profile,
        "blocked_rail_intervals_mm": [[a, b] for a, b in blocked_intervals],
        "clearance_mm": clearance,
        "derived_from": ["polyline", "obstacles", "access"],
    }

    clearance_boundary: dict[str, Any] = {
        "profile_polygon": profile,
        "offset_profile_polygon": offset_profile,
        "obstacle_clearance_polygons": obstacle_clearance_rects,
        "clearance_mm": clearance,
        "bounds_mm": {
            "xmin": _clean_float(xmin - clearance),
            "xmax": _clean_float(xmax + clearance),
            "ymin": _clean_float(ymin - clearance),
            "ymax": _clean_float(ymax + clearance),
        },
        "derived_from": ["polyline", "obstacles", "access"],
    }

    vehicle_placement_region: dict[str, Any] = {
        "polygon": _rectangle(
            seats[0] - overhang_max,
            ymin,
            seats[-1] + overhang_max,
            ymax,
        ),
        "rail_seats_mm": seats,
        "support_interval_mm": [support_lo, support_hi],
        "support_segments_mm": [[s[0], s[1], s[2]] for s in support_segs],
        "vertical_clearance_mm": [standing_height_mm, _clean_float(ymax - ymin)],
        "interface_lock": bool(interface_lock),
        "derived_from": ["polyline", "rail_seats_mm", "access", "cantilever_bounds_mm"],
    }

    topologies = (
        {
            "name": "uniform_pratt",
            "framing_mode": "uniform",
            "web_topology": ("pratt", "pratt", "pratt"),
            "portal_stays": "none",
        },
        {
            "name": "haunched_warren",
            "framing_mode": "haunched_root",
            "web_topology": ("warren", "warren", "warren"),
            "portal_stays": "spatial_xz",
        },
        {
            "name": "fishbelly_xbrace",
            "framing_mode": "fish_belly",
            "web_topology": ("x_brace", "x_brace", "x_brace"),
            "portal_stays": "transverse_x",
        },
    )

    dxf_metadata: dict[str, Any] = {
        "source_name": parsed_dxf.source_name,
        "source_sha256": parsed_dxf.source_sha256,
        "header_unit": parsed_dxf.header_unit,
        "effective_unit": parsed_dxf.effective_unit,
        "unit_scale_to_mm": parsed_dxf.unit_scale_to_mm,
        "classification_mode": parsed_dxf.classification_mode,
        "profile_layer": bridge_poly.layer,
        "profile_source_kind": bridge_poly.source_kind,
        "profile_area_mm2": _clean_float(abs(bridge_poly.signed_area_mm2)),
        "profile_bounds_mm": dict(bridge_poly.bounds_mm),
        "obstacle_count": len(obstacles_tuple),
        "has_arcs": bridge_poly.has_arcs or any(o.has_arcs for o in parsed_dxf.obstacles),
    }
    if parsed_dxf.interior_voids_mm:
        dxf_metadata["interior_voids_mm"] = parsed_dxf.interior_voids_mm

    bounds = {
        "xmin_mm": xmin,
        "xmax_mm": xmax,
        "ymin_mm": ymin,
        "ymax_mm": ymax,
    }
    tower_bounds_mm = {"min": tower_min, "max": tower_max}
    cantilever_bounds_mm = {"min": overhang_min, "max": overhang_max}
    vertical_clearance_mm = {"min": standing_height_mm, "max": _clean_float(ymax - ymin)}

    # Canonical contract payload used for SHA-256 sealing (excludes envelope_sha256 itself)
    core_for_hash: dict[str, Any] = {
        "schema": DXF_ENVELOPE_SCHEMA,
        "compatible_envelope_schema": COMPATIBLE_ENVELOPE_SCHEMA,
        "name": name.strip(),
        "span_m": span_val,
        "rails": int(rails),
        "section_kind": str(section_kind),
        "polyline": profile,
        "obstacles": obstacles_tuple,
        "interface_lock": bool(interface_lock),
        "access": access_tuple,
        "access_spec": access_spec,
        "bounds": bounds,
        "rail_seats_mm": seats,
        "tower_bounds_mm": tower_bounds_mm,
        "cantilever_bounds_mm": cantilever_bounds_mm,
        "vertical_clearance_mm": vertical_clearance_mm,
        "support_domain": support_domain,
        "clearance_boundary": clearance_boundary,
        "accessible_region": accessible_region,
        "forbidden_region": forbidden_region,
        "vehicle_placement_region": vehicle_placement_region,
        "topologies": topologies,
        "engineering_release": False,
    }
    envelope_sha256 = _canonical_sha256(core_for_hash)

    return DxfEnvelope(
        name=name.strip(),
        span_m=span_val,
        rails=int(rails),
        section_kind=str(section_kind),
        polyline=profile,
        obstacles=obstacles_tuple,
        interface_lock=bool(interface_lock),
        access=access_tuple,
        access_spec=access_spec,
        bounds=bounds,
        rail_seats_mm=seats,
        tower_bounds_mm=tower_bounds_mm,
        cantilever_bounds_mm=cantilever_bounds_mm,
        vertical_clearance_mm=vertical_clearance_mm,
        support_domain=support_domain,
        clearance_boundary=clearance_boundary,
        accessible_region=accessible_region,
        forbidden_region=forbidden_region,
        vehicle_placement_region=vehicle_placement_region,
        topologies=topologies,
        dxf_metadata=dxf_metadata,
        envelope_sha256=envelope_sha256,
        schema=DXF_ENVELOPE_SCHEMA,
        compatible_envelope_schema=COMPATIBLE_ENVELOPE_SCHEMA,
        engineering_release=False,
    )


def dxf_to_envelope(
    dxf_source: str | Path,
    *,
    name: str,
    span_m: float,
    rails: int,
    section_kind: str = "dxf_polyline",
    interface_lock: bool = True,
    access: Sequence[float] = DEFAULT_ACCESS_MM,
    min_rail_spacing_mm: float = ODD_MIN_RAIL_SPACING_MM,
    use_dxf_rail_markers: bool = True,
    unit_override: str | None = None,
    chord_tol_mm: float = 5.0,
    snap_tol_mm: float = 1.0,
    layer_aliases: dict[str, Sequence[str]] | None = None,
) -> DxfEnvelope:
    """Parse an ASCII DXF string or file path and directly build an L4-DXF-ENVELOPE-1 contract."""
    if isinstance(dxf_source, Path):
        parsed = parse_dxf_file(
            dxf_source,
            unit_override=unit_override,
            chord_tol_mm=chord_tol_mm,
            snap_tol_mm=snap_tol_mm,
            layer_aliases=layer_aliases,
        )
    else:
        parsed = parse_dxf(
            dxf_source,
            source_name=f"{name}.dxf",
            unit_override=unit_override,
            chord_tol_mm=chord_tol_mm,
            snap_tol_mm=snap_tol_mm,
            layer_aliases=layer_aliases,
        )
    return build_dxf_envelope(
        parsed,
        name=name,
        span_m=span_m,
        rails=rails,
        section_kind=section_kind,
        interface_lock=interface_lock,
        access=access,
        min_rail_spacing_mm=min_rail_spacing_mm,
        use_dxf_rail_markers=use_dxf_rail_markers,
    )


def write_envelope_json(path: str | Path, envelope: DxfEnvelope) -> Path:
    """Write a deterministic JSON contract file to disk."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(envelope.record(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return out_path
