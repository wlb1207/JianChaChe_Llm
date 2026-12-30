"""Convert the centred SolidWorks IR to member axes and 1:1 orthographic views."""
from __future__ import annotations

import math
from pathlib import Path
from xml.sax.saxutils import escape

from ..l4_delivery.bom_and_drawing import _AsciiDxfWriter, _member_dxf_layer, _member_svg_style, safe_file_stem
from ..l4_delivery.schema import MemberSpec, enforce_non_release


def members_from_ir(ir):
    """IR transforms locate midpoints. Plate length is local X, rod length is local Z."""
    parts = {p.part_key: p for p in ir.parts}
    seen, members = set(), []
    for inst in ir.instances:
        if inst.instance_id in seen:
            raise ValueError(f"duplicate instance {inst.instance_id}")
        seen.add(inst.instance_id)
        p = parts[inst.part_key]
        profile = p.section_profile
        h, w, t = p.section_height_mm, p.section_width_mm, p.wall_thickness_mm
        dims = (h, t) if profile == "ROUND" else (h, w) if profile in {"RECT", "FLAT"} else (h, w, t)
        col = 0 if profile == "PLATE" else 2
        vector = tuple(row[col] for row in inst.transform_4x4[:3])
        factor = p.length_mm / (2 * math.hypot(*vector))
        ends = tuple(tuple(o + sign * u * factor for o, u in zip(inst.world_origin_mm, vector))
                     for sign in (-1, 1))
        lo, hi = inst.world_bounds_mm
        if any(not a - 0.01 <= x <= b + 0.01 for end in ends for a, x, b in zip(lo, end, hi)):
            raise ValueError(f"member axis outside the CAD bounds for {inst.instance_id}")
        members.append(MemberSpec(
            member_id=inst.instance_id, zone=inst.zone, kind=inst.kind, material=inst.material_grade,
            section_type=profile, section_dims_mm=dims, start_mm=ends[0], end_mm=ends[1],
            quantity=1, mass_kg_override=p.unit_mass_kg, engineering_release=False))
    return tuple(members)


def _number(value):
    return f"{value:.3f}".rstrip("0").rstrip(".")


def dimension_datums(bundle, ir):
    """Separate surveyed width, shipping girder and nominal walkway elevation."""
    xs = [pt[0] for pt in bundle.bridge_envelope_xy_mm]
    stations = sorted(s.x_mm for s in bundle.splice_stations)
    lengths = bundle.segment_lengths_mm
    chords = [m for m in bundle.members if "chord" in m.kind]
    ends = [pt[0] for m in chords for pt in (m.start_mm, m.end_mm)]
    # In a mitred assembly the actual tube ends and analysis joint stations
    # need not coincide. Use the independently recompiled DFM node datums.
    left, right = bundle.odd_summary.get("dfm_truss_x_mm", (min(ends), max(ends)))
    edges = [left, *stations, right]
    if len(edges) != len(lengths) + 1 or any(
        not math.isclose(b - a, length, abs_tol=0.05)
        for a, b, length in zip(edges, edges[1:], lengths)
    ):
        raise ValueError("DFM stationing disagrees with the truss node limits")
    gap = bundle.physics_216_summary.get("walkway_to_soffit_mm")
    floor = -float(gap) if gap is not None else min(
        (i.world_bounds_mm[1][1] for i in ir.instances if i.kind == "checker"), default=None)
    return (min(xs), max(xs)), edges, floor


def _fit_label(value, limit):
    import unicodedata
    n = 0
    for idx, ch in enumerate(value):
        n += 2 if unicodedata.east_asian_width(ch) in "FW" else 1
        if n > limit:
            return value[:max(0, idx - 1)] + "…"
    return value


def draw_views(bundle, ir, target: Path):
    """Both files use one orthographic projection. DXF keeps native XY coordinates in mm."""
    enforce_non_release(bundle.engineering_release, "draw_views")
    from xml.etree import ElementTree

    span, edges, floor = dimension_datums(bundle, ir)
    bounds = [pt for i in ir.instances for pt in i.world_bounds_mm]
    xs, ys, zs = map(list, zip(*bounds))
    for ring in (bundle.bridge_envelope_xy_mm, *bundle.obstacles_xy_mm):
        for x, y in ring:
            xs.append(x)
            ys.append(y)
    zlo, zhi = min(zs), max(zs)
    scale = min(1040 / (max(xs) - min(xs)), 325 / (max(ys) - min(ys)), 124 / (zhi - zlo))
    x0, y0 = 590 - scale * (min(xs) + max(xs)) / 2, 365 + scale * (min(ys) + max(ys)) / 2
    plan, side = 797 + scale * (zlo + zhi) / 2, 1350 - scale * (zlo + zhi) / 2
    dxf = _AsciiDxfWriter()
    dark, neutral, accent, dim = "#122e49", "#536e84", "#00796b", "#99510a"
    svg = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" width="1640" height="1100" viewBox="0 0 1640 1100" '
           'font-family="Microsoft YaHei, Arial, sans-serif">',
           '<rect width="1640" height="1100" fill="#fff"/>']

    def px(x):
        return x0 + scale * x

    def py(y):
        return y0 - scale * y

    def mm(x, y):
        return ((x - x0) / scale, (y0 - y) / scale)

    def label(x, y, text, size=14, color=dark, anchor="start", weight=400, ascii_text=None,
              layer="TITLE_BLOCK"):
        svg.append(f'<text x="{x:.3f}" y="{y:.3f}" text-anchor="{anchor}" font-size="{size}" '
                   f'fill="{color}" font-weight="{weight}">{escape(str(text))}</text>')
        if ascii_text:
            dxf.add_text(layer, *mm(x, y), size * 0.72 / scale, ascii_text, anchor=anchor)

    def line(x1, y1, x2, y2, color, width=1, layer=None, dash=""):
        attr = f' stroke-dasharray="{dash}"' if dash else ""
        svg.append(f'<line x1="{x1:.4f}" y1="{y1:.4f}" x2="{x2:.4f}" y2="{y2:.4f}" '
                   f'stroke="{color}" stroke-width="{width}"{attr}/>')
        if layer and math.hypot(x1 - x2, y1 - y2) > 0.0001:
            dxf.add_line(layer, *mm(x1, y1), *mm(x2, y2))

    def marker(x, y, r, color, layer):
        svg.append(f'<circle cx="{x:.4f}" cy="{y:.4f}" r="{r}" stroke="{color}" '
                   'stroke-width="1.6" fill="white"/>')
        dxf.add_circle(layer, *mm(x, y), r / scale)

    def hdim(a, b, y_ref, y, text):
        x1, x2 = px(a), px(b)
        for x in (x1, x2):
            line(x, y_ref, x, y, dim, 0.7, "DIMENSIONS", "4 4")
            line(x - 3, y + 3, x + 3, y - 3, dim, 1.4, "DIMENSIONS")
        line(x1, y, x2, y, dim, 1, "DIMENSIONS")
        label((x1 + x2) / 2, y - 7, text, min(13, (x2 - x1) / (len(text) * 0.68)), dim, "middle",
              600, text, "DIMENSIONS")

    def vdim(y1, y2, ref, x, text):
        for y in (y1, y2):
            line(ref, y, x, y, dim, 0.7, "DIMENSIONS", "4 4")
            line(x - 3, y + 3, x + 3, y - 3, dim, 1.4, "DIMENSIONS")
        line(x, y1, x, y2, dim, 1, "DIMENSIONS")
        if text:
            label(x + 9, (y1 + y2) / 2 + 4, text, 12, dim, weight=600, ascii_text=text, layer="DIMENSIONS")

    label(32, 51, "桥梁检查车   /   总体布置图", 26, weight=700,
          ascii_text="BRIDGE INSPECTION VEHICLE    /    GENERAL ARRANGEMENT")
    label(32, 78, _fit_label(bundle.bridge_name, 76), 16, neutral)
    label(1606, 47, "研究级辅助设计   ·   engineering_release: false", 17, "#9b2c2c", "end", 700,
          "RESEARCH ONLY    /    engineering_release: false", "NON_RELEASE_NOTICE")
    label(1606, 77, f"{bundle.design_id}     |     GA  01     |     mm", 14, neutral, "end", 600,
          f"{bundle.design_id}    |    GA 01    |    mm")
    for x, y, w, h, name, en in (
        (32, 100, 1120, 525, "01   主视图", "FRONT   /   X-Y"),
        (1168, 100, 440, 525, "02   端视图", "END   /   Z-Y"),
        (32, 641, 1120, 396, "03   俯视图", "PLAN   /   X-Z"),
        (1168, 641, 440, 396, "04   方案信息", "DESIGN DATA"),
    ):
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="#bccbd4"/>')
        label(x + 20, y + 30, name, 16, weight=700, ascii_text=en)
        label(x + w - 18, y + 30, en, 13, neutral, "end", 600)
    svg.append('<g id="layer-bridge-envelope">')
    for idx, ring in enumerate((bundle.bridge_envelope_xy_mm, *bundle.obstacles_xy_mm)):
        coords = " ".join(f"{px(x):.4f},{py(y):.4f}" for x, y in ring)
        color, fill = ("#ba3034", "#fdbba8") if idx else ("#54748c", "#edf3f7")
        svg.append(f'<polygon points="{coords}" fill="{fill}" stroke="{color}" stroke-width="1.25"/>')
        dxf.add_polyline_closed("OBSTACLES" if idx else "BRIDGE_ENVELOPE", ring)
        if idx == 0:
            for cell in bundle.odd_summary.get("interior_voids_mm", ()):
                coords = " ".join(f"{px(x):.4f},{py(y):.4f}" for x, y in cell)
                svg.append(f'<polygon points="{coords}" fill="#fff" stroke="#54748c" stroke-width="1.25"/>')
                dxf.add_polyline_closed("SECTION_VOIDS", cell)
    for y in (0.0, bundle.bridge_height_mm):
        line(side + scale * zlo - 18, py(y), side + scale * zhi + 18, py(y),
             neutral, 0.8, "BRIDGE_ENVELOPE", "6 4")
    svg.append('</g>\n<g id="layer-members" stroke-linecap="round">')
    for m in bundle.members:
        x, y, z = m.start_mm
        a, b, c = m.end_mm
        color, width = _member_svg_style(m.material, m.zone)
        if color == "#0f172a":
            color = dark
        pen = (color, round(width * 0.55, 3), _member_dxf_layer(m.material))
        line(px(x), py(y), px(a), py(b), *pen)
        line(px(x), plan - scale * z, px(a), plan - scale * c, *pen)
        line(side + scale * z, py(y), side + scale * c, py(b), *pen)
    svg.append('</g>\n<g id="layer-dimensions">')
    for i, x in enumerate(bundle.rail_positions_mm, 1):
        marker(px(x), py(0), 4, accent, "BRIDGE_ENVELOPE")
        line(px(x), 721, px(x), 875, accent, 1.15, "BRIDGE_ENVELOPE", "6 4")
        label(px(x), 712, f"R{i}", 13, accent, "middle", 600, f"R{i}")
    for s in bundle.splice_stations:
        line(px(s.x_mm), py(0) + 6, px(s.x_mm), 538, "#814599", 1, "SPLICE_STATIONS", "5 4")
    for j in bundle.insulated_joints:
        marker(px(j.x_mm), py(j.y_mm), 3, "#63912a", "INSULATED_JOINTS")
        marker(px(j.x_mm), plan - scale * j.z_mm, 3, "#63912a", "INSULATED_JOINTS")
    hdim(*span, py(max(y for x, y in bundle.bridge_envelope_xy_mm)), 174,
         f"BRIDGE  {_number(span[1] - span[0])}")
    for i, (a, b) in enumerate(zip(edges, edges[1:]), 1):
        hdim(a, b, 535, 577, f"S{i}   {_number(b - a)}")
    rails = bundle.rail_positions_mm
    hdim(min(rails), max(rails), 875, 918, f"R1 - R{len(rails)}   {_number(max(rails) - min(rails))}")
    if floor is not None:
        vdim(py(0), py(floor), side + scale * zhi, 1443, f"H gap  {_number(-floor)}")
    vdim(plan - scale * zhi, plan - scale * zlo, 1110, 1122, "")
    line(1122, plan - scale * zlo, 1122, 886, dim, 0.8, "DIMENSIONS", "3 3")
    label(1134, 902, f"Z   {_number(zhi - zlo)}", 12, dim, "end", 600,
          f"Z = {_number(zhi - zlo)}", "DIMENSIONS")
    svg.append('</g>\n<g id="layer-title-block">')
    label(53, 609, "S 为主桁运输段，分段长度不含两端登车平台。", 13, neutral)
    label(1189, 609, "H gap 为走道至梁底的标高差，局部障碍另核。", 13, neutral)
    label(53, 970, "图例", 14, weight=700)
    for n, (color, title) in enumerate(((dark, "钢构件"), ("#1d4ed8", "高强钢"), ("#0d9488", "铝合金"),
                                       (accent, "轨位"), ("#814599", "运输拼接"), ("#ba3034", "障碍物"),
                                       ("#63912a", "G10 绝缘"))):
        x = 135 + n * 140
        line(x, 965, x + 22, 965, color, 3)
        label(x + 32, 970, title, 13, neutral)
    label(53, 1009, "三视图按构件轴线等比例投影。尺寸单位为毫米，DXF 模型空间为 1∶1。零件轮廓、切口与孔位以 CAD 清单为准。", 14, neutral)
    web = bundle.web_topology.replace("root:", "").replace("mid:", "").replace("outer:", "").replace("_brace", "")
    rows = [
        ("主桁形式", "Frame", bundle.framing_mode), ("根 / 中 / 外腹杆", "Web", web),
        ("门架支撑", "Stays", bundle.portal_stays), ("轨道坐标", "Rails", " / ".join(map(_number, rails))),
        ("主桁运输段", "Segments", " / ".join(map(_number, bundle.segment_lengths_mm))),
        ("跨度 / 实例数", "Span / instances", f"{_number(bundle.span_mm)} mm / {len(bundle.members)}"),
        ("结构图哈希", "Graph", bundle.structural_graph_sha256[:16]),
        ("物理哈希", "Physics", bundle.physics_sha256[:16]),
        ("方案编号", "Design", bundle.design_id),
    ]
    for n, (title, en, value) in enumerate(rows):
        y = 713 + n * 36
        line(1189, y - 23, 1587, y - 23, "#dfe7ee", layer="TITLE_BLOCK")
        label(1189, y, title, 13, neutral, ascii_text=en)
        label(1587, y, value, min(14, 270 / (0.63 * max(1, len(value)))), dark, "end", 600, value)
    dxf.add_polyline_closed("TITLE_BLOCK", tuple(mm(x, y) for x, y in
                            ((1168, 641), (1608, 641), (1608, 1037), (1168, 1037))))
    label(32, 1074, "研究验证稿    /    本图不作为制造、安装或施工依据", 14, "#9b2c2c", weight=600)
    label(1606, 1074, "L4   /   GENERAL ARRANGEMENT      ·      01 / 01", 13, neutral, "end", 600)
    svg.append("</g></svg>")
    source = "\n".join(svg) + "\n"
    ElementTree.fromstring(source)
    stem = safe_file_stem(bundle.design_id) + "_ga_2d"
    paths = target / (stem + ".svg"), target / (stem + ".dxf")
    paths[0].write_text(source, encoding="utf-8", newline="\n")
    dxf.add_section_detail(bundle)
    paths[1].write_text(dxf.render(), encoding="ascii", newline="\n")
    return paths
