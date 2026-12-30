"""Deterministic pure-Python blueprint SVG overlay renderer for L4-DXF-ENVELOPE-1.

Renders bridge cross-section geometry, obstacles (forbidden region), offset clearance
boundary, accessible region, vehicle placement region, rail seats, dynamic engineering
scale bar, legend, and permanent ``engineering_release: false`` badge with zero
external plotting libraries.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Sequence
from xml.sax.saxutils import escape

from .envelope_adapter import DxfEnvelope


def _as_mapping(envelope: DxfEnvelope | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(envelope, DxfEnvelope):
        return envelope.record()
    if isinstance(envelope, Mapping):
        if envelope.get("engineering_release") is not False:
            raise ValueError("SVG overlay requires engineering_release: false")
        return envelope
    raise TypeError(f"Expected DxfEnvelope or mapping, got {type(envelope).__name__}")


def _collect_extents(data: Mapping[str, Any]) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []

    def add_poly(poly: Sequence[Sequence[float]] | None) -> None:
        if not poly:
            return
        for pt in poly:
            xs.append(float(pt[0]))
            ys.append(float(pt[1]))

    add_poly(data.get("polyline"))
    for obs in data.get("obstacles", ()):
        add_poly(obs)

    cb = data.get("clearance_boundary", {})
    add_poly(cb.get("offset_profile_polygon"))
    for obs_c in cb.get("obstacle_clearance_polygons", ()):
        add_poly(obs_c)
    cb_bounds = cb.get("bounds_mm")
    if isinstance(cb_bounds, Mapping):
        xs.extend([float(cb_bounds["xmin"]), float(cb_bounds["xmax"])])
        ys.extend([float(cb_bounds["ymin"]), float(cb_bounds["ymax"])])

    ar = data.get("accessible_region", {})
    add_poly(ar.get("polygon"))

    vpr = data.get("vehicle_placement_region", {})
    add_poly(vpr.get("polygon"))

    if not xs or not ys:
        raise ValueError("Envelope contains no renderable 2D coordinates")

    return min(xs), min(ys), max(xs), max(ys)


def _nice_scale_length_mm(world_width_mm: float, scale_px_per_mm: float) -> float:
    """Choose a clean 1-2-5 engineering scale bar length targeting ~150 px."""
    target_mm = max(100.0, 150.0 / max(scale_px_per_mm, 1e-6))
    exponent = math.floor(math.log10(target_mm))
    base = 10.0 ** exponent
    candidates = [base * m for m in (1.0, 2.0, 5.0, 10.0)]
    chosen = min(candidates, key=lambda c: abs(c - target_mm))
    return min(chosen, max(100.0, world_width_mm * 0.45))


def _nice_grid_step_mm(world_span_mm: float) -> float:
    target = max(200.0, world_span_mm / 8.0)
    exponent = math.floor(math.log10(target))
    base = 10.0 ** exponent
    for m in (1.0, 2.0, 5.0, 10.0):
        if base * m >= target:
            return base * m
    return base * 10.0


def render_envelope_svg(
    envelope: DxfEnvelope | Mapping[str, Any],
    *,
    width_px: int = 1200,
    height_px: int = 820,
    title: str | None = None,
) -> str:
    """Render an L4-DXF-ENVELOPE-1 contract into a deterministic engineering blueprint SVG."""
    data = _as_mapping(envelope)
    w = int(width_px)
    h = int(height_px)
    if w < 480 or h < 360:
        raise ValueError("SVG canvas dimensions must be at least 480 x 360 px")

    header_h = 74.0
    footer_h = 108.0
    pad_outer = 24.0
    vp_x = pad_outer
    vp_y = header_h + 10.0
    vp_w = w - 2.0 * pad_outer
    vp_h = h - header_h - footer_h - 20.0

    w_xmin, w_ymin, w_xmax, w_ymax = _collect_extents(data)
    world_w = max(w_xmax - w_xmin, 100.0)
    world_h = max(w_ymax - w_ymin, 100.0)

    # 10% breathing margin around geometry inside viewport
    margin_x = world_w * 0.08
    margin_y = world_h * 0.12
    view_xmin = w_xmin - margin_x
    view_xmax = w_xmax + margin_x
    view_ymin = w_ymin - margin_y
    view_ymax = w_ymax + margin_y

    scale = min(vp_w / (view_xmax - view_xmin), vp_h / (view_ymax - view_ymin))
    cx_world = 0.5 * (view_xmin + view_xmax)
    cy_world = 0.5 * (view_ymin + view_ymax)
    cx_vp = vp_x + 0.5 * vp_w
    cy_vp = vp_y + 0.5 * vp_h

    def sx(x: float) -> float:
        return cx_vp + (x - cx_world) * scale

    def sy(y: float) -> float:
        return cy_vp - (y - cy_world) * scale

    def poly_points_attr(poly: Sequence[Sequence[float]]) -> str:
        return " ".join(f"{sx(float(p[0])):.2f},{sy(float(p[1])):.2f}" for p in poly)

    name = str(data.get("name", "bridge_section"))
    span_m = float(data.get("span_m", 0.0))
    rails = int(data.get("rails", 0))
    schema = str(data.get("schema", "L4-DXF-ENVELOPE-1"))
    sha_short = str(data.get("envelope_sha256", ""))[:16]
    clearance_mm = float(data.get("clearance_boundary", {}).get("clearance_mm", 0.0))
    header_title = title if title is not None else f"L4 DXF Cross-Section Envelope — {name}"

    profile = data.get("polyline", ())
    profile_ymin = min(float(p[1]) for p in profile) if profile else w_ymin

    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}" role="img" aria-label="{escape(header_title)}">'
        ),
        "  <defs>",
        f'    <clipPath id="vp-clip"><rect x="{vp_x:.2f}" y="{vp_y:.2f}" width="{vp_w:.2f}" height="{vp_h:.2f}"/></clipPath>',
        '    <pattern id="section-hatch" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">',
        '      <line x1="0" y1="0" x2="0" y2="10" stroke="#475569" stroke-opacity="0.22" stroke-width="1.4"/>',
        "    </pattern>",
        '    <pattern id="hazard-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">',
        '      <line x1="0" y1="0" x2="0" y2="8" stroke="#DC2626" stroke-opacity="0.28" stroke-width="1.3"/>',
        "    </pattern>",
        "  </defs>",
        # Blueprint background and header strip
        f'  <rect x="0" y="0" width="{w}" height="{h}" fill="#F4F8FC"/>',
        f'  <rect x="0" y="0" width="{w}" height="{header_h:.2f}" fill="#0F2942"/>',
        (
            f'  <text x="{pad_outer:.2f}" y="31" fill="#F8FAFC" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="18" font-weight="700">'
            f"{escape(header_title)}</text>"
        ),
        (
            f'  <text x="{pad_outer:.2f}" y="54" fill="#93C5FD" '
            f'font-family="Consolas, Menlo, monospace" font-size="12">'
            f"Schema: {escape(schema)} | Span: {span_m:.1f} m | Rails: {rails} | "
            f"Clearance: {clearance_mm:.0f} mm | SHA256: {escape(sha_short)}</text>"
        ),
    ]

    # Permanent engineering_release: false badge
    badge_w = 248.0
    badge_h = 34.0
    badge_x = w - pad_outer - badge_w
    badge_y = 20.0
    lines.extend(
        [
            '  <g id="layer-badge">',
            (
                f'    <rect x="{badge_x:.2f}" y="{badge_y:.2f}" width="{badge_w:.2f}" height="{badge_h:.2f}" '
                'rx="6" fill="#7C2D12" stroke="#F59E0B" stroke-width="1.6"/>'
            ),
            (
                f'    <text x="{badge_x + badge_w / 2:.2f}" y="{badge_y + 21.5:.2f}" '
                'text-anchor="middle" fill="#FEF3C7" font-family="Consolas, Menlo, monospace" '
                'font-size="12.5" font-weight="700">engineering_release: false</text>'
            ),
            "  </g>",
        ]
    )

    # Viewport frame + engineering blueprint grid
    lines.append(
        f'  <rect x="{vp_x:.2f}" y="{vp_y:.2f}" width="{vp_w:.2f}" height="{vp_h:.2f}" '
        'fill="#FFFFFF" stroke="#1E3A5F" stroke-width="1.5"/>'
    )

    grid_step = _nice_grid_step_mm(max(view_xmax - view_xmin, view_ymax - view_ymin))
    gx_start = math.floor(view_xmin / grid_step) * grid_step
    gx_end = math.ceil(view_xmax / grid_step) * grid_step
    gy_start = math.floor(view_ymin / grid_step) * grid_step
    gy_end = math.ceil(view_ymax / grid_step) * grid_step

    lines.append('  <g id="layer-grid" clip-path="url(#vp-clip)">')
    gx = gx_start
    while gx <= gx_end + 1e-6:
        px = sx(gx)
        is_axis = abs(gx) < 1e-6
        stroke = "#94A3B8" if is_axis else "#E2ECF5"
        sw = "1.1" if is_axis else "0.8"
        lines.append(
            f'    <line x1="{px:.2f}" y1="{vp_y:.2f}" x2="{px:.2f}" y2="{vp_y + vp_h:.2f}" '
            f'stroke="{stroke}" stroke-width="{sw}"/>'
        )
        gx += grid_step
    gy = gy_start
    while gy <= gy_end + 1e-6:
        py = sy(gy)
        is_axis = abs(gy) < 1e-6
        stroke = "#94A3B8" if is_axis else "#E2ECF5"
        sw = "1.1" if is_axis else "0.8"
        lines.append(
            f'    <line x1="{vp_x:.2f}" y1="{py:.2f}" x2="{vp_x + vp_w:.2f}" y2="{py:.2f}" '
            f'stroke="{stroke}" stroke-width="{sw}"/>'
        )
        gy += grid_step
    lines.append("  </g>")

    # 1. Vehicle placement region
    vpr_poly = data.get("vehicle_placement_region", {}).get("polygon")
    lines.append('  <g id="layer-vehicle-placement" clip-path="url(#vp-clip)">')
    if vpr_poly:
        lines.append(
            f'    <polygon points="{poly_points_attr(vpr_poly)}" fill="#2563EB" fill-opacity="0.07" '
            'stroke="#2563EB" stroke-width="1.4" stroke-dasharray="10,4,2,4"/>'
        )
    lines.append("  </g>")

    # 2. Accessible region
    ar = data.get("accessible_region", {})
    ar_polys = ar.get("free_interval_polygons") or ([ar["polygon"]] if ar.get("polygon") else [])
    lines.append('  <g id="layer-accessible-region" clip-path="url(#vp-clip)">')
    for poly in ar_polys:
        lines.append(
            f'    <polygon points="{poly_points_attr(poly)}" fill="#0D9488" fill-opacity="0.18" '
            'stroke="#0F766E" stroke-width="1.6" stroke-dasharray="6,4"/>'
        )
    lines.append("  </g>")

    # 3. Clearance boundary (offset profile contour)
    cb = data.get("clearance_boundary", {})
    offset_profile = cb.get("offset_profile_polygon")
    lines.append('  <g id="layer-clearance-boundary" clip-path="url(#vp-clip)">')
    if offset_profile:
        lines.append(
            f'    <polygon points="{poly_points_attr(offset_profile)}" fill="none" '
            'stroke="#D97706" stroke-width="1.8" stroke-dasharray="10,6"/>'
        )
    lines.append("  </g>")

    # 4. Forbidden region (inflated obstacle clearance polygons)
    fr = data.get("forbidden_region", {})
    obs_clearance_polys = fr.get("obstacle_clearance_polygons", ())
    lines.append('  <g id="layer-forbidden-region" clip-path="url(#vp-clip)">')
    for poly in obs_clearance_polys:
        pts_str = poly_points_attr(poly)
        lines.append(
            f'    <polygon points="{pts_str}" fill="#EF4444" fill-opacity="0.12" stroke="none"/>'
        )
        lines.append(
            f'    <polygon points="{pts_str}" fill="url(#hazard-hatch)" '
            'stroke="#DC2626" stroke-width="1.5" stroke-dasharray="5,4"/>'
        )
    lines.append("  </g>")

    # 5. Bridge cross-section
    lines.append('  <g id="layer-bridge-section" clip-path="url(#vp-clip)">')
    if profile:
        pts_str = poly_points_attr(profile)
        lines.append(
            f'    <polygon points="{pts_str}" fill="#CBD5E1" fill-opacity="0.72" stroke="none"/>'
        )
        lines.append(
            f'    <polygon points="{pts_str}" fill="url(#section-hatch)" '
            'stroke="#0F2942" stroke-width="2.4" stroke-linejoin="round"/>'
        )
        for ring in data.get("interior_voids_mm", data.get("dxf_metadata", {}).get("interior_voids_mm", ())):
            lines.append(f'    <polygon class="section-void" points="{poly_points_attr(ring)}" '
                         'fill="#FFFFFF" stroke="#475569" stroke-width="1.4"/>')
    lines.append("  </g>")

    # 6. Physical obstacles
    lines.append('  <g id="layer-obstacles" clip-path="url(#vp-clip)">')
    for idx, obs in enumerate(data.get("obstacles", ())):
        pts_str = poly_points_attr(obs)
        lines.append(
            f'    <polygon points="{pts_str}" fill="#B91C1C" fill-opacity="0.78" '
            'stroke="#7F1D1D" stroke-width="1.8"/>'
        )
        ox = sum(float(p[0]) for p in obs) / len(obs)
        oy = sum(float(p[1]) for p in obs) / len(obs)
        lines.append(
            f'    <text x="{sx(ox):.2f}" y="{sy(oy) + 4:.2f}" text-anchor="middle" '
            'fill="#FFFFFF" font-family="Consolas, Menlo, monospace" font-size="10" font-weight="700">'
            f"OBS{idx + 1}</text>"
        )
    lines.append("  </g>")

    # 7. Rail seats
    seats = data.get("rail_seats_mm", ())
    lines.append('  <g id="layer-rail-seats" clip-path="url(#vp-clip)">')
    seat_y_px = sy(profile_ymin)
    for idx, seat_x in enumerate(seats):
        rx_px = sx(float(seat_x))
        # Vertical rail axis guide + inverted triangle seat marker
        lines.append(
            f'    <line x1="{rx_px:.2f}" y1="{seat_y_px - 8:.2f}" x2="{rx_px:.2f}" y2="{seat_y_px + 28:.2f}" '
            'stroke="#0284C7" stroke-width="1.5" stroke-dasharray="3,2"/>'
        )
        tri = (
            f"{rx_px:.2f},{seat_y_px:.2f} "
            f"{rx_px - 7.5:.2f},{seat_y_px + 13.0:.2f} "
            f"{rx_px + 7.5:.2f},{seat_y_px + 13.0:.2f}"
        )
        lines.append(
            f'    <polygon points="{tri}" fill="#0284C7" stroke="#0C4A6E" stroke-width="1.3"/>'
        )
        lines.append(
            f'    <text x="{rx_px:.2f}" y="{seat_y_px + 42:.2f}" text-anchor="middle" '
            'fill="#0C4A6E" font-family="Consolas, Menlo, monospace" font-size="10.5" font-weight="700">'
            f"R{idx + 1}: {float(seat_x):.0f}</text>"
        )
    lines.append("  </g>")

    # 8. Scale bar (bottom-left of footer)
    scale_mm = _nice_scale_length_mm(world_w, scale)
    bar_px = scale_mm * scale
    bar_x = pad_outer + 8.0
    bar_y = h - footer_h + 26.0
    bar_h = 10.0
    half_bar = 0.5 * bar_px
    scale_label = f"{scale_mm / 1000.0:.2f} m ({scale_mm:.0f} mm)" if scale_mm >= 1000.0 else f"{scale_mm:.0f} mm"
    lines.extend(
        [
            '  <g id="layer-scale-bar">',
            (
                f'    <rect x="{bar_x:.2f}" y="{bar_y:.2f}" width="{half_bar:.2f}" height="{bar_h:.2f}" '
                'fill="#0F2942" stroke="#0F2942" stroke-width="1"/>'
            ),
            (
                f'    <rect x="{bar_x + half_bar:.2f}" y="{bar_y:.2f}" width="{half_bar:.2f}" height="{bar_h:.2f}" '
                'fill="#FFFFFF" stroke="#0F2942" stroke-width="1"/>'
            ),
            (
                f'    <text x="{bar_x:.2f}" y="{bar_y + 26:.2f}" fill="#0F2942" '
                'font-family="Consolas, Menlo, monospace" font-size="11">0</text>'
            ),
            (
                f'    <text x="{bar_x + bar_px:.2f}" y="{bar_y + 26:.2f}" text-anchor="end" fill="#0F2942" '
                f'font-family="Consolas, Menlo, monospace" font-size="11" font-weight="700">{escape(scale_label)}</text>'
            ),
            (
                f'    <text x="{bar_x:.2f}" y="{bar_y + 48:.2f}" fill="#475569" '
                'font-family="Consolas, Menlo, monospace" font-size="10.5">'
                f"Grid: {grid_step:.0f} mm | Units: mm (Y-up blueprint)</text>"
            ),
            "  </g>",
        ]
    )

    # 9. Legend panel (right side of footer)
    legend_items = [
        ("Bridge Cross-Section", "#CBD5E1", "#0F2942", ""),
        ("Obstacles (Forbidden)", "#B91C1C", "#DC2626", "5,3"),
        ("Clearance Boundary", "none", "#D97706", "8,4"),
        ("Accessible Region", "#0D9488", "#0F766E", "5,3"),
        ("Vehicle Placement", "#2563EB", "#2563EB", "8,3,2,3"),
        ("Rail Seats (mm)", "#0284C7", "#0C4A6E", ""),
    ]
    legend_x0 = max(bar_x + bar_px + 48.0, w * 0.34)
    col_w = (w - pad_outer - legend_x0) / 3.0
    lines.append('  <g id="layer-legend">')
    for idx, (label, fill, stroke, dash) in enumerate(legend_items):
        col = idx % 3
        row = idx // 3
        lx = legend_x0 + col * col_w
        ly = h - footer_h + 22.0 + row * 34.0
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        fill_op = "0.22" if fill in ("#0D9488", "#2563EB") else "0.80"
        lines.append(
            f'    <rect x="{lx:.2f}" y="{ly:.2f}" width="22" height="14" rx="2" '
            f'fill="{fill}" fill-opacity="{fill_op}" stroke="{stroke}" stroke-width="1.6"{dash_attr}/>'
        )
        lines.append(
            f'    <text x="{lx + 30:.2f}" y="{ly + 11:.2f}" fill="#1E293B" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="12">{escape(label)}</text>'
        )
    lines.append("  </g>")

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def write_envelope_svg(
    path: str | Path,
    envelope: DxfEnvelope | Mapping[str, Any],
    *,
    width_px: int = 1200,
    height_px: int = 820,
    title: str | None = None,
) -> Path:
    """Render and write a deterministic blueprint SVG file to disk."""
    svg_text = render_envelope_svg(envelope, width_px=width_px, height_px=height_px, title=title)
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg_text, encoding="utf-8")
    return out_path
