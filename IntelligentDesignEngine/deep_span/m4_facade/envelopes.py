"""One validated DXF/polyline contract for design, overlay and replay."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path, PureWindowsPath
from typing import Any, Mapping

from .. import l4_dxf as dxf
from .contracts import UniversalDesignRequest, _is_finite_number, _to_plain, canonical_json


ROOT = Path(__file__).resolve().parents[3]
WAVE1 = ROOT / "docs/l4_wave1"
DEFAULT_EVENTS = WAVE1 / "l4_b_evolution_events.json"


def output_folder(value: str | Path) -> Path:
    """Resolve the physical target before mkdir. Refuse links, frozen assets and the master model."""
    raw = Path(value)
    win = PureWindowsPath(value)
    if not str(value).strip() or (win.drive and (win.drive.upper() != "E:" or not win.is_absolute())):
        raise ValueError("output must be an absolute E: path or a local relative path")
    path = raw.absolute()
    if ".." in raw.parts or any(":" in s or s.rstrip(" .") != s for s in path.parts[1:]):
        raise ValueError("ambiguous output path")
    actual = path.resolve()
    if os.name == "nt" and (path.drive.upper() != "E:" or actual.drive.upper() != "E:"):
        raise ValueError("output must stay on E:")
    if actual == Path(actual.anchor) or any(p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())
                                            for p in (path, *path.parents)):
        raise ValueError("directory links are not valid workspaces")
    if ("初始模型" in actual.parts or ".git" in actual.parts or
            any(actual.is_relative_to(p.resolve()) for p in
                (WAVE1, ROOT / "docs/l4_wave2/r2_flagships", ROOT / "docs/l4_wave2/cad_sw", ROOT / "docs/l4_wave2/submodel",
                 ROOT / "IntelligentDesignEngine/deep_span"))):
        raise ValueError("protected directory")
    return actual


def write_new(path: Path, content: Any) -> None:
    output_folder(path.parent).mkdir(exist_ok=True, parents=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(content if isinstance(content, str) else canonical_json(content) + "\n")


def _polygon(vertices) -> tuple:
    if isinstance(vertices, Mapping):
        vertices = vertices.get("vertices", vertices.get("polyline"))
    if not isinstance(vertices, (tuple, list)) or not 3 <= len(vertices) <= 10000:
        raise ValueError("expected a closed polygon with 3–10000 vertices in mm")
    if any(not isinstance(p, (tuple, list)) or len(p) != 2 or not all(map(_is_finite_number, p))
           for p in vertices):
        raise ValueError("expected finite [x, y] coordinates in mm")
    return tuple(tuple(map(float, p)) for p in vertices)


def standard_profile(span_m: float, section: str) -> list:
    """Scale the deck, support width and web inclines continuously with span."""
    half = span_m * 500.0
    # Maintain a flat landing and limit long unsupported arms. Blend the
    # short-span wide soffit into the regular family without snapping the span.
    fraction = .46 + .35 * max(0., min(1., (28.0 - span_m) / 11.0))
    bottom = round(max(half * fraction, half - 8000.0), 3)
    h = round(min(4550.0, max(2450.0, half * .23), 650 + (half - bottom - 750) / 1.30), 3)
    web = round(bottom + 1.30 * (h - 650), 3)
    wing = [(web, h - 650), (half, h - 450), (half, h), (-half, h),
            (-half, h - 450), (-web, h - 650)]
    if section in ("box", "standard", "箱梁"):
        return [(-bottom, 0), (bottom, 0), *wing]
    if section in ("五肋T梁", "双箱阶梯底"):
        count = 5 if section == "五肋T梁" else 2
        pitch = 2 * bottom / count
        edges = [(-bottom, 0)]
        for i in range(1, count):
            mid = -bottom + i * pitch
            a, b = mid - 0.15 * pitch, mid + 0.15 * pitch
            edges.extend([(a, 0), (a, h * .56), (b, h * .56), (b, 0)])
        return edges + [(bottom, 0), *wing]
    raise ValueError("unknown standard section")


def _parse_polygons(polyline, obstacles):
    curves = [{"layer": "BRIDGE_SECTION", "vertices": _polygon(polyline), "closed": True}]
    curves += [{"layer": "OBSTACLE", "vertices": _polygon(poly), "closed": True} for poly in obstacles]
    return dxf.parse_dxf(dxf.write_ascii_dxf(lwpolylines=curves), strict=True)


def _avoid_recesses(parsed, derived, req):
    """An envelope may span several bearing strips separated by deep recesses."""
    if parsed.rail_markers_x_mm:
        return derived  # Explicit seats are immutable. Compilation checks all bearing margins.
    from ..l4_dxf.envelope_adapter import _select_rail_seats
    data = derived.to_l4_envelope_dict()
    strips = data["vehicle_placement_region"]["support_segments_mm"]
    free = data["accessible_region"]["free_rail_intervals_mm"]
    intervals = sorted((max(a + 135, lo), min(b - 135, hi))
                       for a, b, _ in strips for lo, hi in free
                       if max(a + 135, lo) <= min(b - 135, hi))
    if all(any(lo <= x <= hi for lo, hi in intervals) for x in data["rail_seats_mm"]):
        return derived
    seats = _select_rail_seats(intervals, req.rail_count, data["support_domain"]["min_rail_spacing_mm"])
    return dxf.build_dxf_envelope(replace(parsed, rail_markers_x_mm=seats),
                                  name=req.name, span_m=req.span_m, rails=req.rail_count)


def build_contract(req: UniversalDesignRequest) -> dict:
    if req.envelope is not None:
        env = dict(req.envelope)
        if not dxf.verify_l4_envelope_sha256(env) or env.get("engineering_release") is not False:
            raise ValueError("invalid L4-ENVELOPE-1 seal")
        if env.get("requires_human_confirmation") or "pdf_source" in env:
            from ..l4_dxf.envelope_adapter import _canonical_sha256
            source = env.get("pdf_source")
            geometry = {k: env[k] for k in ("polyline", "obstacles", "interior_voids_mm",
                                            "rail_seats_mm", "soffit_clearance_mm")
                        if k in env}
            if (env.get("requires_human_confirmation") or not isinstance(source, Mapping)
                    or source.get("human_confirmed") is not True
                    or source.get("parse_mode") not in (dxf.VECTOR_EXTRACTED, dxf.PARTIAL_VECTOR_NEEDS_REVIEW)
                    or source.get("reviewed_geometry_sha256") != _canonical_sha256(geometry)):
                raise ValueError("PDF geometry requires human confirmation")
        if (env["span_m"], env["rails"], env["interface_lock"]) != (req.span_m, req.rail_count, True):
            raise ValueError("requested span, rail count or lock conflicts with the sealed envelope")
        if "soffit_clearance_mm" in env:
            height = env["soffit_clearance_mm"]
            if not _is_finite_number(height) or height < env["access"][1]:
                raise ValueError("invalid soffit_clearance_mm for the standing envelope")
            if req.soffit_clearance_mm is not None and abs(height - req.soffit_clearance_mm) > 1e-6:
                raise ValueError("requested soffit_clearance_mm conflicts with the sealed envelope")
        elif req.soffit_clearance_mm is not None:
            from ..l4_dxf.envelope_adapter import _canonical_sha256
            env["soffit_clearance_mm"] = req.soffit_clearance_mm
            if "pdf_source" in env:
                env["pdf_source"] = dict(env["pdf_source"], reviewed_geometry_sha256=_canonical_sha256({
                    **geometry, "soffit_clearance_mm": req.soffit_clearance_mm}))
            env.pop("envelope_sha256")
            env["envelope_sha256"] = _canonical_sha256(env)
        # Re-validate polygons and marker clearance. A caller cannot bypass geometry by recomputing a hash.
        source = _parse_polygons(env["polyline"], env["obstacles"])
        if "interior_voids_mm" in env:
            from ..l4_dxf.dxf_parser import _cavity, is_polygon_self_intersecting, polygon_signed_area
            voids = env["interior_voids_mm"]
            if not isinstance(voids, (tuple, list)) or len(voids) > 256:
                raise ValueError("invalid number of section voids")
            for ring in voids:
                points = _polygon(ring)
                if (not polygon_signed_area(points) or is_polygon_self_intersecting(points)
                        or not _cavity(points, source.bridge_section.vertices)):
                    raise ValueError("invalid interior section void")
        rebuilt = dxf.build_dxf_envelope(replace(source, rail_markers_x_mm=tuple(env["rail_seats_mm"])),
                                         name=env["name"], span_m=req.span_m, rails=req.rail_count)
        for key in ("polyline", "obstacles", "access", "rail_seats_mm", "vehicle_placement_region"):
            if canonical_json(env[key]) != canonical_json(rebuilt.to_l4_envelope_dict()[key]):
                raise ValueError("inconsistent envelope field: " + key)
        return _to_plain(env)
    if req.dxf_path is not None:
        src = Path(req.dxf_path)
        if src.suffix.lower() != ".dxf" or src.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("expected a DXF of at most 32 MiB")
        parsed = dxf.parse_dxf_file(src, strict=True, unit_override=req.unit_override)
        if req.obstacles:
            extra = _parse_polygons(parsed.bridge_section.vertices, req.obstacles)
            parsed = replace(parsed, obstacles=(*parsed.obstacles, *extra.obstacles))
    else:
        polyline = req.polyline if req.polyline is not None else standard_profile(req.span_m, req.section)
        parsed = _parse_polygons(polyline, req.obstacles)
    if req.rail_seats_mm is not None:
        if parsed.rail_markers_x_mm:
            raise ValueError("rail locations are already specified in the DXF")
        parsed = replace(parsed, rail_markers_x_mm=tuple(sorted(req.rail_seats_mm)))
    derived = dxf.build_dxf_envelope(parsed, name=req.name, span_m=req.span_m, rails=req.rail_count)
    env = _avoid_recesses(parsed, derived, req).to_l4_envelope_dict()
    if req.soffit_clearance_mm is not None:
        from ..l4_dxf.envelope_adapter import _canonical_sha256
        env["soffit_clearance_mm"] = req.soffit_clearance_mm
        env.pop("envelope_sha256", None)
        env["envelope_sha256"] = _canonical_sha256(env)
    if not dxf.verify_l4_envelope_sha256(env):
        raise ValueError("envelope serialization mismatch")
    return _to_plain(env)


def _blueprint(env: dict) -> str:
    """Use upstream geometry. Place labels in the free margin, including for tiny obstacles."""
    from xml.etree import ElementTree as xml

    svg = dxf.render_envelope_svg(env, width_px=1600, height_px=960)
    root = xml.fromstring(svg)
    bottom = max(float(pair.split(",")[1]) for shape in root.findall(".//{*}polygon")
                 for pair in shape.get("points").split())
    items = []
    for group_id in ("layer-rail-seats", "layer-obstacles"):
        group = root.find(f"{{*}}g[@id='{group_id}']")
        if group is None:
            continue
        for index, label in enumerate(group.findall("{*}text")):
            if group_id == "layer-rail-seats":
                anchor = group.findall("{*}line")[index]
                y = float(anchor.get("y2"))
                color, detail = "#075985", "轨位 · mm"
            else:
                y = float(label.get("y")) - 4
                x_values, y_values = zip(*env["obstacles"][index])
                w, h = max(x_values) - min(x_values), max(y_values) - min(y_values)
                color, detail = "#991B1B", f"{w:g} × {h:g} mm"
            items.append((float(label.get("x")), y, color, detail, label, group))
    # A tall section or very dense survey may need the entire viewport.
    if bottom > 726 or len(items) > 9 or any(len(item[3]) > 20 for item in items):
        return svg
    for item in root.iter():
        item.tag = item.tag.removeprefix("{http://www.w3.org/2000/svg}")
    root.set("xmlns", "http://www.w3.org/2000/svg")
    layer = xml.SubElement(root, "g", id="layer-identifiers", **{"font-family": "Segoe UI, sans-serif"})
    items.sort(key=lambda item: item[0])
    # Preserve left-to-right order with disjoint label rectangles even at tight spacings.
    pitch = 168
    shift = (items[0][0] + items[-1][0] - (len(items) - 1) * pitch) / 2
    first = min(max(shift, 116), 1484 - (len(items) - 1) * pitch)
    top = min(bottom + 85, 775)
    for i, (x, y, color, detail, label, group) in enumerate(items):
        dest = first + i * pitch
        group.remove(label)
        xml.SubElement(layer, "polyline", points=f"{x},{y} {x},{bottom + 13} {dest:.2f},{top:.2f}",
                       fill="none", stroke=color, **{"stroke-width": "1.2"})
        box = xml.SubElement(layer, "g", transform=f"translate({dest:.2f},{top:.2f})",
                             fill=color, **{"text-anchor": "middle"})
        xml.SubElement(box, "rect", x="-77", y="0", width="154", height="51", rx="5",
                       fill="#FFFFFF", stroke=color)
        xml.SubElement(box, "text", y="20", **{"font-size": "15", "font-weight": "700"}).text = label.text
        xml.SubElement(box, "text", y="39", **{"font-size": "12"}).text = detail
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + xml.tostring(root, encoding="unicode") + "\n"


def parse_request(req: UniversalDesignRequest, output_dir=None) -> dict:
    env = build_contract(req)
    svg = _blueprint(env)
    result = {"schema": "M4-SECTION-1", "envelope": env, "svg": svg, "engineering_release": False}
    if output_dir is not None:
        folder = output_folder(output_dir)
        files = {"envelope_json": folder / "envelope.json", "overlay_svg": folder / "overlay.svg"}
        if any(p.exists() for p in files.values()):
            raise FileExistsError("choose a new preview directory")
        write_new(files["envelope_json"], env)
        write_new(files["overlay_svg"], svg)
        result["paths"] = {key: str(p) for key, p in files.items()}
    return result
