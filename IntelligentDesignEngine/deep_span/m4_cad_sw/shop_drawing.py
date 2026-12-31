"""One A3 sheet model for dimensioned DXF, SVG and PDF. All lengths in mm.

The cutting path stays in model coordinates. Annotations use paper coordinates
so a 10 m chord and a 40 mm end cap have the same legible type and margins.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import textwrap

from .fabrication import PLATES, folded_section, hoop_section
from .manufacturing import norm_gates


def number(x):
    return f"{x:.4f}".rstrip("0").rstrip(".") if abs(x) >= .00005 else "0"


@dataclass(frozen=True)
class Cut:
    mode: str
    loops: tuple
    drills: tuple

    @property
    def bounds(self):
        x, y = zip(*self.loops[0])
        return min(x), min(y), max(x), max(y)


def cutting_path(p):
    """Only through diameters go on DRILL. Blind operations stay on the sheet.

    Plates retain the native sketch frame. For members use the true axial cut
    template in the plane of the tilt. A compound rectangular tube needs the
    unfolded outer perimeter, as a single elevation loses one gradient.
    """
    if p.section_profile in PLATES and p.miter_orientation == "NONE":
        if p.kind == "cage hoop":
            # This rolled flat has a known neutral radius. A section of the
            # formed hoop would order an entirely different plate.
            w, h = p.finished_overall_length_mm, p.extrusion_mm
            return Cut("ROLLED STRIP DEVELOPMENT", (((0.,0.), (w,0.), (w,h), (0.,h)),), ())
        if p.kind == "P17 folded tread":
            w, h = p.extrusion_mm, folded_section(p.contours_mm[0])[0]
            return Cut("NOMINAL FOLD DEVELOPMENT", (((0.,0.), (w,0.), (w,h), (0.,h)),), ())
        holes = {}
        for x, y, dia, depth in p.holes_mm:
            if abs(depth-p.extrusion_mm) <= 1.e-6:
                holes[x, y] = max(dia, holes.get((x, y), 0.))
        return Cut("PLATE FACE", p.contours_mm, tuple((x, y, d) for (x, y), d in sorted(holes.items())))
    a, b = p.miter_slopes
    c, d = p.miter_slopes_y
    depth = p.extrusion_mm
    if p.miter_orientation == "COMPOUND":
        if not p.contours_mm:
            raise ValueError("compound circular cuts require a separate turning operation")
        first, last = [], []
        distance = 0.
        loop = p.contours_mm[0]
        for i, (x, y) in enumerate((*loop, loop[0])):
            if i:
                distance += math.dist(loop[i-1], (x, y))
            first.append((a*x+c*y, distance))
            last.append((depth+b*x+d*y, distance))
        return Cut("DEVELOPED OUTER SKIN", (tuple(first+last[::-1]),), ())
    axis = int(bool(c or d))
    if p.contours_mm:
        values = [pt[axis] for pt in p.contours_mm[0]]
        lo, hi = min(values), max(values)
    else:
        lo, hi = -p.section_height_mm/2, p.section_height_mm/2
    left, right = (c, d) if axis else (a, b)
    outline = ((lo*left, lo), (depth+lo*right, lo), (depth+hi*right, hi), (hi*left, hi))
    return Cut("AXIAL TEMPLATE Z" + "XY"[axis], (outline,), ())


@dataclass(frozen=True)
class Line:
    a: tuple
    b: tuple
    layer: str = "TITLE"


@dataclass(frozen=True)
class Text:
    at: tuple
    text: str
    size: float
    layer: str = "NOTES"
    vertical: bool = False
    centered: bool = False


@dataclass(frozen=True)
class Dimension:
    role: str
    start: tuple
    end: tuple
    base: tuple
    text_at: tuple
    axis: int
    marks: tuple


@dataclass(frozen=True)
class Drawing:
    cut: Cut
    origin: tuple
    scale: float
    dimensions: tuple
    marks: tuple

    def model(self, point):
        return tuple((x-offset)/self.scale for x, offset in zip(point, self.origin))

    def paper(self, point):
        return tuple(x*self.scale+offset for x, offset in zip(point, self.origin))

    def graphics(self):
        for loop in self.cut.loops:
            for a, b in zip(loop, (*loop[1:], loop[0])):
                yield Line(self.paper(a), self.paper(b), "OUTLINE")
        for dim in self.dimensions:
            yield from dim.marks
        yield from self.marks


def _dimension(role, a, b, level, axis, paper):
    """Use actual witness points. Projection onto the dimension axis gives the value."""
    i, j = axis, 1-axis
    if a[i] > b[i]:
        a, b = b, a
    lo, hi = paper(a)[i], paper(b)[i]
    label = number(b[i]-a[i])
    def xy(t, s):
        return (s, t) if i else (t, s)
    marks = []
    def segment(start, end):
        marks.append(Line(start, end, "DIMENSIONS"))
    for pos, p in ((lo, paper(a)), (hi, paper(b))):
        sign = math.copysign(1., level-p[j])
        segment(xy(pos, p[j]+sign*1.2), xy(pos, level+sign*1.5))
    segment(xy(lo, level), xy(hi, level))
    # Architectural ticks stay legible even on narrow terminal spacings.
    for pos in (lo, hi):
        segment(xy(pos-1.25, level-1.25), xy(pos+1.25, level+1.25))
    mid = (lo+hi)/2
    if hi-lo < 2.6*len(label)+2:
        mid = hi + 3 + len(label)*1.2
        segment(xy(hi, level), xy(2*mid-hi, level))
    at = xy(mid, level+(-3.2 if i else 3.2))
    marks.append(Text(at, label, 3.8, "DIMENSIONS", bool(i), True))
    return Dimension(role, a, b, xy(hi, level), at, axis, tuple(marks))


def _end_details(p, cut, marks):
    """Enlarge steep or barely visible cuts without changing 1:1 geometry."""
    def label(x, y, value, heading=False):
        marks.append(Text((x, y), value, 4. if heading else 3.4,
                          "HEADING" if heading else "NOTES", centered=True))
    def line(a, b, layer="DETAIL"):
        marks.append(Line(a, b, layer))
    line((17, 163), (294, 163), "TITLE")
    for x in (106, 204):
        line((x, 76), (x, 155), "TITLE")

    # End sections looking at the same face as the axial view. The broken
    # edge is on the retained side. +Z always runs from A to B.
    _, low, _, high = cut.bounds
    slopes = p.miter_slopes_y if cut.mode.endswith("Y") else p.miter_slopes
    span = high-low
    zoom = min(42./span, 42./(span*max(1., *map(abs, slopes))))
    for i, (x, direction) in enumerate(((49., 1.), (261., -1.))):
        center = x+direction*10
        label(center, 151, f"END {'AB'[i]}   /   {number(p.cut_angles_deg[i])} deg", True)
        dx, dy = zoom*span*slopes[i]/2, zoom*span/2
        a, b, edge = (x-dx, 116-dy), (x+dx, 116+dy), x+direction*34
        line((x-direction*(abs(dx)+4),116), (edge+direction*4,116), "CENTER")
        line(a, b)
        line(a, (edge, a[1]))
        line(b, (edge, b[1]))
        kink = min(3., .55*dy)
        pts = [(edge, a[1]-2), (edge, 116-kink), (edge+2,116-kink/2),
               (edge-2,116+kink/2), (edge,116+kink), (edge,b[1]+2)]
        for first, last in zip(pts, pts[1:]):
            line(first, last, "TITLE")
        label(center, 82, f"TOP - BOTTOM   {number(span*slopes[i])} mm")

    label(155,151,"SECTION XY   /   ENLARGED", True)
    if p.contours_mm:
        xx, yy = zip(*p.contours_mm[0])
        mx, my = (max(xx)+min(xx))/2, (max(yy)+min(yy))/2
        s = min(56./(max(xx)-min(xx)), 42./(max(yy)-min(yy)))
        for loop in p.contours_mm:
            pts = [(155+(x-mx)*s, 116+(y-my)*s) for x,y in loop]
            for a,b in zip(pts, (*pts[1:],pts[0])):
                line(a,b)
        label(155,82,f"{number(max(xx)-min(xx))} x {number(max(yy)-min(yy))} mm")
    else:
        outer = p.section_height_mm
        for diameter in (outer, outer-2*p.wall_thickness_mm):
            if diameter > 0:
                # A view-only circular section. No drill entity enters the CNC file.
                r = 21.*diameter/outer
                pts = [(155+r*math.cos(i*math.pi/32),116+r*math.sin(i*math.pi/32)) for i in range(64)]
                for a,b in zip(pts, (*pts[1:],pts[0])):
                    line(a,b)
        label(155,82,f"OD {number(outer)} mm")


def drawing(p, quantity):
    cut = cutting_path(p)
    x0, y0, x1, y1 = cut.bounds
    w, h = x1-x0, y1-y0
    scale = min(228./w, 142./h, 4.)
    detail = cut.mode.startswith("AXIAL") and h*scale < 46 and not p.holes_mm
    origin = 154.-(x0+x1)*scale/2, (205. if detail else 170.)-(y0+y1)*scale/2
    def paper(pt):
        return (origin[0]+pt[0]*scale, origin[1]+pt[1]*scale)
    left, bottom = paper((x0, y0))
    right, top = paper((x1, y1))
    dims, marks = [], []
    if detail:
        _end_details(p, cut, marks)
    def line(x, y, X, Y, layer="TITLE"):
        marks.append(Line((x, y), (X, Y), layer))
    def text(x, y, label, size=3.5, layer="NOTES"):
        marks.append(Text((x, y), str(label), size, layer))
    def dim(role, p1, p2, level, axis):
        dims.append(_dimension(role, p1, p2, level, axis, paper))
    pts = cut.loops[0]
    dim("OVERALL X", max(pts, key=lambda q: (-q[0], q[1])),
        max(pts, key=lambda q: (q[0], q[1])), top+16., 0)
    dim("OVERALL Y", min(pts, key=lambda q: (q[1], q[0])),
        min(pts, key=lambda q: (-q[1], q[0])), left-15., 1)
    centers = sorted(set((x, y) for x, y, _, _ in p.holes_mm))
    for center in centers:
        x, y = paper(center)
        r = max(d for a, b, d, _ in p.holes_mm if (a,b) == center)*scale/2+1.6
        line(x-r, y, x+r, y, "CENTER")
        line(x, y-r, x, y+r, "CENTER")
    # Mirror the same dimension chains on both axes. Datum the chain to
    # actual corners of the plate (the edge distances below also check notches).
    for i, level in enumerate((bottom-14., right+16.)):
        if not centers:
            break
        key = (lambda q: -q[1]) if i == 0 else (lambda q: q[0])
        stations = {}
        for point in centers:
            if point[i] not in stations or key(point) > key(stations[point[i]]):
                stations[point[i]] = point
        ends = [max((q for q in pts if q[i] == t), key=key) for t in ((x0,x1),(y0,y1))[i]]
        chain = [ends[0], *(stations[v] for v in sorted(stations)), ends[1]]
        for j, (a, b) in enumerate(zip(chain, chain[1:])):
            edge = j in (0, len(chain)-2)
            role = ("END" if edge else "PITCH") if i == p.plate_end_axis else ("EDGE" if edge else "GAUGE")
            dim(role, a, b, level, i)
    # A3 landscape. The operations column and title block are outside every
    # dimension lane. No lettering is placed on the cutting path.
    for x in (10, 410):
        line(x, 10, x, 287)
    for y in (10, 68, 269, 287):
        line(10, y, 410, y)
    line(301, 68, 301, 269)
    line(301, 245, 410, 245)
    text(16, 276, "FABRICATION   /   "+cut.mode, 5.5, "HEADING")
    text(305, 276, p.mfg_drawing_id, 6.5, "HEADING")
    text(307, 256, "01   /   CUT DATA", 4.6, "HEADING")
    fields = [f"AXIS       {number(p.axis_length_mm)} mm",
              f"FINISHED   {number(p.finished_overall_length_mm)} mm",
              f"SAW BLANK  {number(p.saw_blank_length_mm)} mm",
              f"TRIM       +{number(p.saw_blank_length_mm-p.finished_overall_length_mm)} mm TOTAL",
              p.miter_orientation,
              "CUT A / B    " + " / ".join(map(number, p.cut_angles_deg)) + " deg"]
    if p.miter_orientation != "NONE":
        fields += [f"{end}   dZ/dX {x:+.6f}    dZ/dY {y:+.6f}"
                   for end,x,y in zip("AB",p.miter_slopes,p.miter_slopes_y)]
    for i, field in enumerate(fields):
        text(307,235-8*i,field)
    line(301, 170, 410, 170)
    text(307, 160, "02   /   OPERATIONS", 4.6, "HEADING")
    ops = []
    if p.holes_mm:
        for dia, depth in sorted(set(h[2:] for h in p.holes_mm)):
            n = sum(h[2:] == (dia, depth) for h in p.holes_mm)
            end = "THRU" if abs(depth-p.extrusion_mm) <= 1.e-6 else f"DEPTH {number(depth)} FROM +Z"
            ops.append(f"{n}-Φ{number(dia)}  {end}")
        if p.kind in norm_gates.DRAWING_PLATES:
            gate = norm_gates.drilled_plate_gate(p.kind, pts, p.holes_mm, p.extrusion_mm, p.plate_end_axis)
            ops.extend([f"LOAD AXIS   {'XY'[p.plate_end_axis]}",
                        f"MIN END     {number(gate['end_mm'])} mm",
                        f"MIN EDGE    {number(gate['edge_mm'])} mm",
                        f"MIN PITCH   {number(gate['pitch_mm'])} mm",
                        "CHECK CENTRES BEFORE COATING"])
    else:
        ops.append("NO DRILL OPERATIONS")
    if cut.mode == "NOMINAL FOLD DEVELOPMENT":
        ops.extend(["90 deg   /   OUTSIDE LEGS",
                    f"{number(p.section_width_mm)} x {number(p.section_height_mm)} mm",
                    "SHARP-CORNER MODEL ONLY", "HOLD FOR BEND DEDUCTION"])
    elif cut.mode == "ROLLED STRIP DEVELOPMENT":
        radius, _ = hoop_section(p.contours_mm[0])
        ops.extend([f"ROLL 180 deg   /   R{number(radius)} NEUTRAL",
                    "CONFIRM FORMING AND TRIM"])
    elif cut.mode == "DEVELOPED OUTER SKIN":
        ops.extend(["START AT PROFILE VERTEX 1", "VERIFY BOTH PLANE GRADIENTS"])
    elif cut.mode.startswith("AXIAL"):
        ops.append("CUT ANGLES FROM SQUARE")
    ops.append("DEBURR ALL CUT EDGES")
    for i, field in enumerate(ops):
        text(307, 148-8*i, field, 4.3 if i == 0 else 3.5,
             "HOLD" if field.startswith("HOLD") else "NOTES")
    for x in (159, 301):
        line(x, 10, x, 68)
    text(16, 58, p.kind.upper(), 5.2, "HEADING")
    text(16, 48, f"MATERIAL   {p.material_grade}     QTY   {quantity}", 4.)
    t = p.wall_thickness_mm
    if p.kind == "P17 folded tread":
        _, t = folded_section(p.contours_mm[0])
    elif p.kind == "cage hoop":
        _, t = hoop_section(p.contours_mm[0])
    if p.section_profile == "ROUND" and 2*t == p.section_height_mm:
        text(16, 39, f"SOLID ROUND   /   OD {number(p.section_height_mm)} mm")
    else:
        text(16, 39, f"{p.section_profile}   /   THICKNESS {number(t)} mm")
    for i, field in enumerate(textwrap.wrap(p.section_spec, width=62)):
        text(16, 29-i*7, field)
    text(165, 58, "03   /   FINISH", 4.6, "HEADING")
    for i, field in enumerate(textwrap.wrap("WELD   "+p.weld_grade, width=56)):
        text(165, 48-i*7, field)
    text(165, 32, "COATING   "+p.coating_spec)
    text(165, 20, "TOL   "+p.tolerance_spec, 3.1)
    text(307, 58, "FOR REVIEW ONLY", 4.6, "HOLD")
    text(307, 46, "engineering_release=false", 4., "HOLD")
    text(307, 32, "MM    /    CAD 1:1    /    A3")
    text(307, 20, "DO NOT SCALE PRINT")
    return Drawing(cut, origin, scale, tuple(dims), tuple(marks))
