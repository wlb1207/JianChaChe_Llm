"""R1 splice pair with actual holes, four triangular PL10 ribs and separate washer annuli."""

from __future__ import annotations

import numpy as np

from .shell_geometry import SIGNS, X, Y, Z, Cut, Section, grid, lerp, point, rectangle, toe_grid, unit, within


def _kite(a, b, c, d, u, v):
    """Mapped convex patch. Reuse exactly the same edge parameters on neighbouring kites."""
    return lerp(lerp(a, b, u)[:, None, :], lerp(d, c, u)[:, None, :], v[None, :])


def _tip_patch(b, bc, o, ab, v):
    """Two straight fans meeting on the bisector of the acute rib tip.

    A bilinear patch at B generates nearly flat angles opposite a sharp
    tip. Each nested row instead joins the two equal-radius stations with
    a shallow chevron. The diagonal cells remain four-node kites.
    """
    i, j = v[:, None, None], v[None, :, None]
    return np.where(i >= j, b + i * (bc - b) + j * (o - bc), b + j * (ab - b) + i * (o - ab))


def _rib(m, sign, face, distances, y, tangent, rib):
    # Continue the two bearing edges only to the respective shell midsurfaces.
    # The R1 polygon (including its 75 mm skin edge) stays in the joint record.
    section = Section("RIB", rib.thickness_mm, rib.material)
    a = np.array([sign * m.anchor, y, 0.])
    b = a + sign * (distances[-1] - m.anchor) / tangent[0] * tangent
    c = np.array([a[0], rib.vertices_mm[2][1], 0.])
    # The 58% split and 0.48 chevron depth control the 16-degree tip on
    # the steepest R2 chord while retaining every weld-side grid station.
    k = int(np.argmin(abs(distances - (distances[0] + .58 * np.ptp(distances)))))
    u = (distances[:k + 1] - distances[0]) / (distances[k] - distances[0])
    v = (distances[-1] - distances[:k - 1:-1]) / (distances[-1] - distances[k])
    ab = a + (b - a) * (distances[k] - distances[0]) / np.ptp(distances)
    bc = b + np.linalg.norm(ab - b) * unit(c - b)
    ac = (a + c) / 2
    centre = (ab + bc) / 2
    o = centre + .48 * np.linalg.norm(ab - bc) * unit(centre - b)
    label = "RIB_" + ("R" if sign > 0 else "L") + ("T" if face > 0 else "B")
    # Relax the tightly spaced sampling grid toward a uniform distribution
    # on the free side without changing the chord or plate intersections.
    w = .5 * (u + np.linspace(0., 1., k + 1))
    lower = lerp(lerp(a, ab, u)[:, None, :], lerp(ac, o, w)[:, None, :], v[None, :])
    m.panel(section, label, lower, Z)
    m.panel(section, label, _tip_patch(b, bc, o, ab, v), Z)
    m.panel(section, label, _kite(c, ac, o, bc, v, w), Z)
    m.sharp_edges.extend([("RIB_ROOT", point(a), point(b)), ("RIB_HEEL", point(a), point(c))])
    return np.r_[lerp(a, ac, v)[:-1, 1], lerp(c, ac, v)[::-1, 1]]


def _perforated_plate(m, side, sign, section, y_levels, z_levels, size):
    """A square-to-circle O-grid around each through bore. There are no hole-centre shells."""
    s = m.spec
    x = sign * m.anchor
    plate = "FL_" + side
    radius = s.bore_diameter_mm / 2
    washer = s.washer_outer_diameter_mm / 2
    y_levels = grid(y_levels, size)
    z_levels = grid(z_levels, size)
    y0, y1 = y_levels[:-1], y_levels[1:]
    z0, z1 = z_levels[:-1], z_levels[1:]
    keep = np.ones((len(y0), len(z0)), dtype=bool)
    for i, (y, z) in enumerate(m.bolts, 1):
        # Choose a structured rectangular boundary from existing grid lines.
        # Project every perimeter station radially onto the two exact circles.
        yl, yh = (y_levels[np.argmin(abs(y_levels - (y + d)))] for d in (-25., 25.))
        zl, zh = z - 25., z + 25.
        if min(y - yl, yh - y, z - zl, zh - z) <= washer:
            raise ValueError("washer footprint outside the R1 flange mesh")
        ys, zs = within(y_levels, yl, yh), within(z_levels, zl, zh)
        keep &= ~(((y0 >= yl - 1e-6) & (y1 <= yh + 1e-6))[:, None]
                  & ((z0 >= zl - 1e-6) & (z1 <= zh + 1e-6))[None, :])
        rim = np.array([(x, r, zl) for r in ys[:-1]] + [(x, yh, r) for r in zs[:-1]]
                       + [(x, r, zh) for r in ys[:0:-1]] + [(x, yl, r) for r in zs[:0:-1]]
                       + [(x, yl, zl)])
        origin = np.array((x, y, z))
        radial = rim - origin
        radial /= np.linalg.norm(radial, axis=1)[:, None]
        inner, outer = origin + radius * radial, origin + washer * radial
        m.panel(section, f"W_{side}{i}", lerp(inner, outer, np.linspace(0, 1, 4)[:, None]), sign * X)
        m.panel(section, plate, lerp(outer, rim, np.linspace(0, 1, 5)[:, None]), sign * X)
    # Run-length rectangles preserve the cutout edges even where the two
    # chords have different heights or inclinations.
    for i, row in enumerate(keep):
        breaks = np.flatnonzero(np.diff(np.r_[False, row, False].astype(int)))
        for a, b in breaks.reshape(-1, 2):
            m.panel(section, plate, rectangle(x * X, Y, Z, [y0[i], y1[i]], z_levels[a:b + 1]), sign * X)


def splice(m):
    s = m.spec
    h, w, t_plate = s.branch_section_mm
    m.toe = t_plate + s.weld_leg_mm
    for sign, side, tube in zip(SIGNS, ("L", "R"), s.chords):
        h0, w0, t = tube.section_mm
        hy, hz = (h0 - t) / 2, (w0 - t) / 2
        size = min(5., .75 * t)
        tangent = unit(np.subtract(*tube.axis_mm[::-1]))
        if tangent[0] <= 0 or abs(tangent[2]) > 1e-6:
            raise ValueError("unsupported chord direction")
        slope = tangent[1] / tangent[0]
        normal = np.array([-tangent[1], tangent[0], 0.])
        end = s.cut_plane_bounds_mm[1][0]
        center = sign * end * tangent / tangent[0]
        prefix = "CH" + side
        m.cuts.append(Cut("CM_CUT_CHORD_" + side, "X", point(center), tube.part, "chord", prefix, point(X)))
        plate = next(p for p in s.plates if p.kind == "bolted splice flange" and p.side == sign)
        ribs = {q.side: q for q in s.ribs if q.parent == plate.part}
        tip = abs(ribs[1].vertices_mm[1][0])
        toe = t_plate + s.weld_leg_mm * tangent[0]
        rib_toe = tip + s.weld_leg_mm * tangent[0]
        fine = toe_grid(t, m.pitch) * tangent[0]
        ax = grid([m.anchor, t_plate, *(toe + fine), tip, *(rib_toe + fine), end], size * tangent[0])
        if ax[-1] > end + 1e-6:
            raise ValueError("chord cut crosses rib sampling band")
        ay = grid([-hy, 0, hy], size * tangent[0])
        az = grid([-hz, 0, hz], size)
        root_y = sign * m.anchor * slope + ay / tangent[0]
        flange_y = [-h / 2, h / 2, *root_y]
        flange_z = [-w / 2, w / 2, *az, *(z + v for _, z in m.bolts for v in (-25., 25.))]
        chord = Section("CHORD" if sign < 0 else "CHORD_R", t, tube.material)
        flange = Section("FLANGE" if sign < 0 else "FLANGE_R", t_plate, plate.material, offset_mode="BOT")
        run = tangent / tangent[0]
        for face in SIGNS:
            y = sign * m.anchor * slope + face * hy / tangent[0]
            span = sign * ax
            m.panel(chord, prefix + ("_TOP" if face > 0 else "_BOT"),
                    rectangle(face * hy / tangent[0] * Y, run, Z, span, az), face * normal)
            m.panel(chord, prefix + ("_POS" if face > 0 else "_NEG"),
                    rectangle(face * hz * Z, run, Y / tangent[0], span, ay), face * Z)
            coords = _rib(m, sign, face, within(ax, m.anchor, tip), y, tangent, ribs[face])
            flange_y.extend(coords)
            m.sharp_edges.append(("FLANGE_ROOT", (sign * m.anchor, y, -hz), (sign * m.anchor, y, hz)))
        _perforated_plate(m, side, sign, flange, flange_y, flange_z, size)

        def station(sy, sz):
            # Centreline hot spot is beyond the triangular rib tip. Corners
            # use the plate back weld. Distances are along the chord, not X.
            pos = rib_toe if sz == 0 else toe
            return (sign * pos + sy * hy * tangent[1]) * run

        m.add_chord_paths(prefix, sign, side, t, hy, hz, tangent, station)
        m.add_path(side + "_RIB_B", prefix + "_BOT", station(-1, 0) - hy * normal, sign * tangent, t)
