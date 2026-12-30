"""Portal root and spatial A-frame. Physical end planes are continued to shell intersections."""

from __future__ import annotations

import math

import numpy as np

from .joints import STAY
from .shell_geometry import SIGNS, X, Y, Z, Cut, Section, grid, lerp, point, rectangle, toe_grid, unit, within


def _ramp(m, section, face, start, end, width_axis, stations, outward):
    across = np.linspace(0, 1, max(2, math.ceil(math.dist(start, end) / 4) + 1))
    xyz = lerp(start, end, across)[:, None, :] + np.outer(stations, width_axis)[None, :, :]
    m.panel(section, face, xyz, outward)


def _reinforced(m, walls, xs, ys, zs):
    """Perfectly bonded doubler strips. Keep the inside wall fixed with a section offset.

    R1's 1:3 taper is integrated by band-average thickness. No extra hollow
    haunch or double-counting of the underlying wall.
    """
    s = m.spec
    components = [p for p in s.plates if p.kind.endswith("doubler")]
    for a, b in zip(xs, xs[1:]):
        x = (a + b) / 2
        for face, direction, coords, normal in (
            ("TOP", Z, zs, Y), ("BOT", Z, zs, -Y), ("POS", Y, ys, Z), ("NEG", Y, ys, -Z)
        ):
            section = walls
            for part in components:
                flange = part.kind == "flange doubler"
                name = "TOP" if flange else ("POS" if part.bounds_mm[1][2] > 0 else "NEG")
                if face != name:
                    continue
                outline = np.asarray(part.vertices_mm)
                i = 1 if flange else 2
                extra = float(np.interp(x, outline[:, 0], abs(outline[:, i] - outline[0, i]), left=0, right=0))
                if extra > 1e-6:
                    if walls.material != part.material:
                        raise ValueError("dissimilar doubler needs a separate layered section")
                    extra = round(extra, 6)
                    section = Section("FLANGE_DOUBLER" if flange else "CHEEK_DOUBLER",
                                      round(m.t + extra, 6), part.material, -extra / 2)
            pos = (m.hy if direction is Z else m.hz) * normal
            m.panel(section, "CH_" + face, rectangle(pos, X, direction, [a, b], coords), normal)
    for part in s.plates:
        if part.kind == "portal diaphragm":
            x = sum(q[0] for q in part.bounds_mm) / 2
            section = Section("DIAPHRAGM", part.thickness_mm, part.material)
            m.panel(section, "DIAPH", rectangle(x * X, Y, Z, ys, zs), X)


def _brace(m, tube, name, first, last, width, outside, half, size):
    """Loft a straight RHS between two clipped rings. Wall normals follow the R1 sweep."""
    section = Section(name, tube.section_mm[2], tube.material)
    tangent = unit(np.subtract(*tube.axis_mm[::-1]))
    u = np.asarray(tube.height_direction)
    count = max(3, math.ceil(np.linalg.norm(last - first, axis=1).max() / size))
    fractions = np.linspace(0, 1, count + 1)
    # first/last run from -u to +u. Cut intersections stretch this coordinate
    # but leave the transverse width unchanged at both ends.
    mid = lerp(first, last, fractions[:, None])
    for sign in SIGNS:
        m.panel(section, name + ("_POS" if sign > 0 else "_NEG"), mid + sign * half * outside, sign * outside)
        line = mid[:, -1 if sign > 0 else 0, :]
        m.panel(section, name + ("_TOP" if sign > 0 else "_BOT"),
                line[:, None, :] + np.outer(width, outside)[None, :, :], sign * u)
    if abs(tangent @ u) > 1e-6:
        raise ValueError("invalid R1 brace orientation")


def _clip(tube, end, axis, coord, values):
    direction = unit(np.subtract(*tube.axis_mm[::-1]))
    p = np.asarray(tube.axis_mm[end]) + np.outer(values, tube.height_direction)
    return p + np.outer((coord - p[:, axis]) / direction[axis], direction)


def _spatial(m, size, xs, heights):
    s = m.spec
    h, w, t = s.stays[0].section_mm
    hu, hw = (h - t) / 2, (w - t) / 2
    width = grid([-hw, 0, hw], size)
    z_bottom = None
    for i, tube in enumerate(s.stays):
        sign = (-1, 1, 0)[i]
        name = ("STAY_XM", "STAY_XP", "STAY_Z")[i]
        tangent = unit(np.subtract(*tube.axis_mm[::-1]))
        scale = min(abs(x) for x in tangent if abs(x) > 1e-6)
        u = grid([-hu, 0, hu], size * scale)
        if sign:
            foot = _clip(tube, 0, 1, m.hy, u)
            head = _clip(tube, 1, 0, sign * m.anchor, u)
            xs.extend(foot[:, 0])
            heights.extend(head[:, 1])
            _brace(m, tube, name, foot, head, width, Z, hw, size)
            # Sample clear of the outside edge of each oblique seat.
            outer = _clip(tube, 0, 1, s.chord_section_mm[0] / 2, [-h / 2, h / 2])
            toe = max(abs(outer[:, 0])) + s.weld_leg_mm
            xs.extend(sign * (toe + toe_grid(m.t, m.pitch)))
            for label, z in (("MID", 0), ("A", -hw), ("B", hw)):
                m.add_path(("XM_" if sign < 0 else "XP_") + label, "CH_TOP",
                           (sign * toe, m.hy, z), sign * X, m.t)
            for a in (foot[0], foot[-1]):
                m.sharp_edges.append((name + "_ROOT", point(a - hw * Z), point(a + hw * Z)))
        else:
            foot = _clip(tube, 0, 2, -m.hz_leg, u)
            heights.extend(foot[:, 1])
            z = s.cut_plane_bounds_mm[0][2]
            center = _clip(tube, 0, 2, z, [0])[0]
            head = center + np.outer(u, tube.height_direction)
            _brace(m, tube, name, foot, head, width, X, hw, size)
            m.cuts.append(Cut("CM_CUT_STAY_Z", "Z", point(center), tube.part, tube.kind, name, tuple(tangent)))
            # Upper toe in the leg side plate, stress normal to this weld is SY.
            y = _clip(tube, 0, 2, -s.leg_section_mm[1] / 2, [-h / 2, h / 2])[:, 1].max() + s.weld_leg_mm
            heights.extend(y + toe_grid(m.t_leg, min(m.pitch, m.t_leg / 5)))
            m.add_path("Z_LEG", "LEG_NEG", (0, y, -m.hz_leg), Y, m.t_leg)
            z_bottom = float(foot[:, 1].min())
    return width, z_bottom


def portal(m):
    s = m.spec
    chord, leg, base = s.chords[0], s.leg, s.base_plate
    lo, hi = s.cut_plane_bounds_mm
    size = min(5., m.t * .8)
    (xmin, ymin, zmin), (xmax, ymax, zmax) = base.bounds_mm
    mid = (ymin + ymax) / 2
    t = leg.section_mm[2]
    m.toe = xmax + s.weld_leg_mm
    leg_toe = ymax + s.weld_leg_mm
    if m.toe + 3 * m.t >= hi[0] or leg_toe + 1.4 * t >= hi[1]:
        raise ValueError("cut too close to a portal toe")
    for suffix, sign in zip(("L", "R"), SIGNS):
        m.cuts.append(Cut("CM_CUT_CHORD_"+suffix, "X", (sign*hi[0], 0., 0.), chord.part, "chord", "CH", point(X)))
        m.add_chord_paths("CH", sign, suffix, m.t, m.hy, m.hz, X, lambda sy, sz: sign * m.toe * X)
    m.cuts.append(Cut("CM_CUT_LEG_TOP", "Y", (0., hi[1], 0.), leg.part, leg.kind, "LEG", point(Y)))
    heights = [mid, hi[1], *(leg_toe + toe_grid(t, min(m.pitch, t / 5)))]
    xs = [lo[0], hi[0]]
    for sign in SIGNS:
        xs.extend(sign * (m.toe + toe_grid(m.t, m.pitch)))
        m.add_path("LEG_" + ("L" if sign < 0 else "R"), "LEG_" + ("XM" if sign < 0 else "XP"),
                   (sign * m.anchor, leg_toe, 0.), Y, t)
        m.sharp_edges.extend([
            ("BASE_ROOT", (sign * m.toe, m.hy, -m.hz), (sign * m.toe, m.hy, m.hz)),
            ("LEG_ROOT", (sign * m.anchor, mid, -m.hz_leg), (sign * m.anchor, mid, m.hz_leg)),
        ])
    for part in s.plates:
        if part.kind.endswith("doubler"):
            xs.extend(p[0] for p in part.vertices_mm)
    strip = np.array([0.])
    if s.joint_kind == STAY:
        strip, z_bottom = _spatial(m, size, xs, heights)
        if z_bottom <= leg_toe + 1.4 * t:
            raise ValueError("longitudinal stay interrupts leg sampling")
    if max(abs(strip)) >= min(m.hz, m.hz_leg, m.anchor):
        raise ValueError("brace width exceeds the receiving RHS")
    if max(xs) > hi[0] + 1e-6 or min(xs) < lo[0] - 1e-6:
        raise ValueError("R1 reinforcement beyond chord cuts")
    # Match edge counts on both sides of the sloping perimeter weld, while
    # retaining the exact diaphragm planes and both RHS widths.
    land = leg.section_mm[0] / 2 + s.weld_leg_mm
    if land >= xmax or m.hz_leg >= zmax:
        raise ValueError("insufficient base plate for leg weld")
    def symmetric(centre, outer):
        return np.concatenate([-outer[:0:-1], centre, outer[1:]])
    leg_x = grid([-m.anchor, *strip, m.anchor], size)
    leg_z = grid([-m.hz_leg, *strip, m.hz_leg], size)
    base_z = np.r_[zmin, leg_z, zmax]
    n_outer = (len(base_z) - len(strip)) // 2
    zs = symmetric(strip, np.linspace(strip[-1], m.hz, n_outer + 1))
    joint_x = grid([m.anchor, leg.section_mm[0] / 2, land], size)
    divisions = math.ceil((m.toe - land) / size)
    base_x = symmetric(leg_x, np.r_[joint_x, np.linspace(land, xmax, divisions + 1)[1:]])
    crown_x = symmetric(leg_x, np.r_[joint_x, np.linspace(land, m.toe, divisions + 1)[1:]])
    outer = grid([x for x in xs if x >= m.toe - 1e-6], size)
    xs = symmetric(crown_x, outer)
    ys = grid([-m.hy, 0, m.hy], size)
    heights = grid(heights, size)
    wall = Section("CHORD", m.t, chord.material)
    _reinforced(m, wall, xs, ys, zs)
    post = Section("LEG", t, leg.material)
    for sign in SIGNS:
        m.panel(post, "LEG_" + ("XP" if sign > 0 else "XM"),
                rectangle(sign * m.anchor * X, Y, Z, heights, leg_z), sign * X)
        m.panel(post, "LEG_" + ("POS" if sign > 0 else "NEG"),
                rectangle(sign * m.hz_leg * Z, Y, X, heights, leg_x), sign * Z)

    # Base and post have independent physical thicknesses. The post walls
    # continue to the plate midsurface. Inclined throat strips distribute load
    # from the post into the plate and around the perimeter onto the chord.
    plate = Section("BASE", base.thickness_mm, base.material)
    weld = Section("WELD", round(s.weld_leg_mm / math.sqrt(2), 6), leg.material)
    m.panel(plate, "BASE", rectangle(mid * Y, X, Z, base_x, base_z), Y)
    for sign in SIGNS:
        _ramp(m, weld, "LEG_WELD", sign * m.anchor * X + leg_toe * Y, sign * land * X + mid * Y,
              Z, leg_z, sign * X + Y)
        # Align both long sides of the perimeter to the same material stations.
        # End strips are trimmed to the common corner on each supporting sheet.
        end_a = np.outer(base_z, Z) + sign * xmax * X + mid * Y
        end_b = np.outer(zs, Z) + sign * m.toe * X + m.hy * Y
        _transition(m, weld, "BASE_END", end_a, end_b, sign * X + Y)
        side_a = np.outer(base_x, X) + mid * Y + sign * zmax * Z
        side_b = np.outer(within(xs, -m.toe, m.toe), X) + m.hy * Y + sign * m.hz * Z
        _transition(m, weld, "BASE_SIDE", side_a, side_b, sign * Z + Y)


def _transition(m, sec, name, a, b, outside):
    """Map a perimeter weld from corresponding edge nodes on both sheets."""
    if len(a) != len(b):
        raise ValueError(f"unequal {name} weld grids {len(a)} / {len(b)}")
    m.panel(sec, name, lerp(a, b, np.linspace(0, 1, 5)[:, None]), outside)
