"""Local, millimetre-based fabrication geometry. No CAD or scientific imports."""
from __future__ import annotations

import math

from .schema import canonical_sha256


# Total trim/kerf per blank, not per face. No trim is applied to purchased
# hardware or excluded references. This is independent of the temporary,
# midpoint-symmetric oversize boss used by the CAD cutter.
SQUARE_TRIM_MM = 2.0
MITER_TRIM_MM = 6.0
PLATES = ("PLATE", "CONTOUR_PLATE")


def cap_limits(contours, diameter, sx, sy):
    """Extrema of z - z_axis = sx*x + sy*y on the actual outer boundary."""
    if contours:
        offsets = [sx*x + sy*y for x, y in contours[0]]
        return min(offsets), max(offsets)
    radius = diameter * .5 * math.hypot(sx, sy)
    return -radius, radius


def hoop_section(loop):
    """Recover the centreline radius and wall of a semicircular rolled strip.

    In the shop sketch the two shortest edges join the inner and outer arcs.
    The line between their midpoints is the neutral diameter, in any frame.
    """
    edges = sorted((math.dist(a,b), tuple((x+y)/2 for x,y in zip(a,b)))
                   for a,b in zip(loop, (*loop[1:],loop[0])))
    (t, a), (wall, b) = edges[:2]
    if t <= 0 or abs(t-wall) > 1.e-6 or edges[2][0] <= wall + 1.e-6:
        raise ValueError("ambiguous rolled hoop end faces")
    radius = math.dist(a,b)/2
    center = tuple((x+y)/2 for x,y in zip(a,b))
    if any(abs(abs(math.dist(p,center)-radius)-t/2) > 1.e-6 for p in loop):
        raise ValueError("invalid semicircular hoop profile")
    return round(radius, 6), round(t, 6)


def folded_section(loop):
    """Nominal development of the modelled sharp-corner, constant-gauge L.

    Preserve material volume. The shop still has to supply the real bend
    radius and bend deduction before using the contour for production.
    """
    edges = list(zip(loop, (*loop[1:],loop[0])))
    lengths = sorted(math.dist(a,b) for a,b in edges)
    t = lengths[0]
    if (len(loop) != 6 or t <= 0 or abs(t-lengths[1]) > 1.e-6 or
            any(min(abs(x-X),abs(y-Y)) > 1.e-6 for (x,y),(X,Y) in edges)):
        raise ValueError("invalid folded tread profile")
    area = abs(math.fsum(x*Y-y*X for (x,y),(X,Y) in edges))/2
    x, y = zip(*loop)
    length = max(x)-min(x)+max(y)-min(y)-t
    if abs(area - t*length) > 1.e-4:
        raise ValueError("folded tread material volume mismatch")
    return round(length, 6), round(t, 6)


def cut_geometry(profile, length, depth, contours, diameter, slopes, slopes_y,
                 *, kind="", fabricated=True):
    """Project both finite end faces onto local Z, in the same frame as the B-Rep.

    A flat plate uses its major blank span, not the extruded sheet thickness.
    The rolled cage hoop is specified by its developed neutral-axis length.
    Angles measure departure from square. Signed gradients retain cut direction.
    """
    if len(slopes) != 2 or len(slopes_y) != 2 or not all(
            math.isfinite(x) for x in (length, depth, diameter, *slopes, *slopes_y)):
        raise ValueError("invalid cut geometry")
    ends = tuple(zip(slopes, slopes_y))
    angles = tuple(round(math.degrees(math.atan(math.hypot(*end))), 6) for end in ends)
    if any(slopes_y):
        orientation = "COMPOUND" if any(slopes) else "OUT_OF_PLANE"
    elif any(slopes):
        orientation = ("IN_PLANE_PARALLEL" if slopes[0] == slopes[1]
                       else "IN_PLANE_TRAPEZOID")
    else:
        orientation = "NONE"
    axis = depth
    if orientation != "NONE":
        if not contours and profile != "ROUND":
            raise ValueError("miter needs a projected section")
        # Positive separation is required at *every* generator, not only
        # at the section centre. Linear functions attain extrema at vertices.
        minimum = cap_limits(contours, diameter, slopes[1]-slopes[0], slopes_y[1]-slopes_y[0])[0]
        if depth + minimum <= 0:
            raise ValueError("intersecting miter planes")
        start = cap_limits(contours, diameter, *ends[0])[0]
        finish = cap_limits(contours, diameter, *ends[1])[1]
        overall = depth + finish - start
    else:
        if profile == "PLATE" or not fabricated:
            axis = length
        elif profile == "CONTOUR_PLATE":
            axis = max([depth] + [max(a)-min(a) for a in zip(*contours[0])]) if contours else length
            if kind == "cage hoop" and contours:
                axis = math.pi * hoop_section(contours[0])[0]
            if kind == "P17 folded tread" and contours:
                axis = max(depth, folded_section(contours[0])[0])
        overall = axis
    axis, overall = round(float(axis), 6), round(float(overall), 6)
    if not (0 < axis <= overall and math.isfinite(overall)):
        raise ValueError("invalid finished length")
    trim = (SQUARE_TRIM_MM if orientation == "NONE" else MITER_TRIM_MM) if fabricated else 0.
    blank = round(overall + trim, 6)
    return dict(axis_length_mm=axis, finished_overall_length_mm=overall,
                miter_orientation=orientation, cut_angles_deg=angles,
                saw_blank_length_mm=blank, stock_length_mm=blank)


def _project_stock(row):
    """Recover local section and cap gradients for standalone shop attributes.

    The compiler supplies its CAD-local sketch directly. An isolated worker
    can also receive a raw Shop row, where only world vertices are available.
    Never infer signed cut planes from two unsigned angle magnitudes.
    """
    def dot(a,b):
        return math.fsum(x*y for x,y in zip(a,b))

    def sub(a,b):
        return tuple(x-y for x,y in zip(a,b))

    def cross(a,b):
        x,y,z = a
        u,v,w = b
        return y*w-z*v, z*u-x*w, x*v-y*u

    def unit(a):
        norm = math.hypot(*a)
        if norm < 1.e-10:
            raise ValueError("degenerate stock direction")
        return tuple(x/norm for x in a)

    shape, start, vector, *extra = row["shape"]
    square = (0.,0.)
    if shape == "block":
        normal = next((i for i,k in enumerate(("bores","vertical_bores","longitudinal_bores"))
                       if row.get(k)), min(range(3),key=vector.__getitem__))
        length = max(x for i,x in enumerate(vector) if i != normal)
        return length, vector[normal], (), 0., square, square
    depth = math.hypot(*vector)
    n = unit(vector)
    if shape in ("pipe","round"):
        if shape == "pipe" and (abs(n[0]) < 1.e-7 or abs(n[2]) > 1.e-7):
            raise ValueError("invalid pipe end planes")
        slope = round(n[1]/abs(n[0]),12) if shape == "pipe" else 0.
        return depth, depth, (), 2*extra[0], (slope,slope), square
    if shape != "prism":
        raise ValueError("unsupported raw shop shape")
    center = tuple(math.fsum(v)/len(start) for v in zip(*start))
    points = [sub(p,center) for p in start]
    area = [cross(a,b) for a,b in zip(points,(*points[1:],points[0]))]
    normal = unit(tuple(math.fsum(v) for v in zip(*area)))
    v = unit(cross(n,sub(start[1],start[0])))
    if abs(dot(normal,n)) < 1.e-10:
        raise ValueError("cap parallel to stock axis")
    if abs(dot(normal,v)/dot(normal,n)) > 1.e-8:
        v = unit(cross(n,normal))
    u = cross(v,n)
    section = tuple((round(dot(p,u),8), round(dot(p,v),8)) for p in points)
    if "end_planes" in row:
        planes = row["end_planes"]
        distances = [dot(sub(anchor,center),s)/dot(s,n) for anchor,s in planes]
        depth = distances[1]-distances[0]
        normals = [s for _,s in planes]
    else:
        normals = [normal,normal]
    def gradient(axis):
        return tuple(round(-dot(s,axis)/dot(s,n),12) for s in normals)
    return depth, round(depth,9), (section,), 0., gradient(u), gradient(v)


def stock_cut(part, profile, *, fabricated):
    if "shape" in part and "miter_slopes" not in part:
        values = _project_stock(part)
    else:
        length = float(part["length_mm"])
        values = (length, part.get("extrusion_mm",length), part.get("contours_mm",()),
                  part.get("section_height_mm",0.), part.get("miter_slopes",(0.,0.)),
                  part.get("miter_slopes_y",(0.,0.)))
    return cut_geometry(profile, *values, kind=part["kind"], fabricated=fabricated)


def part_cut(p):
    from .manufacturing import BOUGHT
    return cut_geometry(p.section_profile, p.length_mm, p.extrusion_mm, p.contours_mm,
                        p.section_height_mm, p.miter_slopes, p.miter_slopes_y, kind=p.kind,
                        fabricated=not (p.ref_only or p.bom_exclude or p.kind in BOUGHT or
                                        p.group.startswith(("10_", "11_"))))


def _loop_key(loop):
    """Ignore vertex indexing and winding."""
    points = tuple((round(x, 6), round(y, 6)) for x, y in loop)
    first = min(points)
    return min(seq[i:]+seq[:i] for seq in (points, points[::-1])
               for i, pt in enumerate(seq) if pt == first)


def _oriented_profile(p):
    """Canonicalize by *proper* rotations about local axes, never by 3D reflection.

    A uniform plate may turn end-for-end. Only a constant-section plate
    without a face-specific operation may also turn over. Preserve every
    signed member gradient, local load axis and blind machining face.
    """
    rotations = [(1,1,1)]
    if p.section_profile in PLATES and p.miter_orientation == "NONE":
        rotations.append((-1,-1,1))
        if all(abs(depth-p.extrusion_mm) <= 1.e-6 for _,_,_,depth in p.holes_mm):
            rotations.extend(((1,-1,-1), (-1,1,-1)))

    def oriented(signs):
        sx,sy,_ = signs
        loops = [_loop_key((sx*x,sy*y) for x,y in loop) for loop in p.contours_mm]
        holes = sorted((sx*x,sy*y,d,h) for x,y,d,h in p.holes_mm)
        return loops[:1]+sorted(loops[1:]), holes
    return min(((oriented(r),r) for r in rotations), key=lambda item:item[0])


def drawing_rotation(p, representative):
    """Diagonal of the rigid rotation from template to the chosen sheet's 3D frame."""
    _, a = _oriented_profile(p)
    _, b = _oriented_profile(representative)
    return [x*y for x,y in zip(a,b)]


def drawing_signature(p):
    """Hash local manufacturing content only, excluding CAD paths and occurrence IDs."""
    (loops, holes), _ = _oriented_profile(p)
    return canonical_sha256(dict(
        kind=p.kind, profile=p.section_profile, section=p.section_callout,
        height=p.section_height_mm, width=p.section_width_mm, thickness=p.wall_thickness_mm,
        depth=round(p.extrusion_mm, 6), finished=p.finished_overall_length_mm,
        axis=p.axis_length_mm, angles=p.cut_angles_deg,
        gradients=tuple(zip(p.miter_slopes, p.miter_slopes_y)),
        contours=loops, holes=holes,
        end_axis=p.plate_end_axis, material=p.material_grade, weld=p.weld_grade,
        coating=p.coating_spec, corrosion_env=p.corrosion_env,
        tolerance=p.tolerance_spec, fastener=p.fastener_grade))


def drawing_id(p):
    from .manufacturing import BOUGHT
    if p.ref_only or p.bom_exclude or p.kind in BOUGHT:
        return ""
    family = "PL" if p.section_profile in PLATES else "MB"
    return f"FAB-{family}-{drawing_signature(p)[:8].upper()}"
