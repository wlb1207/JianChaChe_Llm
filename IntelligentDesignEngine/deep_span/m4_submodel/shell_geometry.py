"""Conforming four-sided midsurfaces in local X (span), Y (up), Z (travel).

Every patch owns its physical outside direction. Shared directed edges own a
single division count and end/start size ratio, including across T-junctions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .joints import ROOT, SPLICE, STAY
from .schema import SubmodelJointSpec

Point = tuple[float, float, float]
Spacing = tuple[int, float]
TOE_FRACTIONS = {"04T": 0.4, "09T": 0.9, "10T": 1.0, "14T": 1.4}


def _point(p):
    return tuple(round(float(x), 9) for x in p)


def _spacing(length, size, ratio=1.0) -> Spacing:
    n = max(1, math.ceil(length / size - 1e-10))
    return n, float(ratio) if n > 1 else 1.0


def _reverse(spacing):
    return spacing[0], 1 / spacing[1]


@dataclass(frozen=True)
class Quad:
    region: str
    corners: tuple[Point, ...]
    outward: Point


@dataclass(frozen=True)
class Cut:
    name: str
    axis: str
    center: Point
    part: str
    kind: str


class ShellGeometry:
    """The same geometry drives meshing, cut transfer, readouts and screening."""

    def __init__(self, joint: SubmodelJointSpec):
        self.spec = joint
        self.quads: list[Quad] = []
        self.edges: dict[tuple[Point, Point], Spacing] = {}
        self.cuts: list[Cut] = []
        self.sharp_edges = []
        self.bolts = []
        lo, hi = joint.cut_plane_bounds_mm
        h, w, self.t = joint.chord_section_mm
        self.hy = (h - self.t) / 2
        self.hz = (w - self.t) / 2
        self.cuts.extend(
            Cut(f"CM_CUT_CHORD_{side}", "X", (x, 0.0, 0.0), joint.chord_part, "chord")
            for side, x in zip("LR", (lo[0], hi[0]))
        )
        if not math.isclose(-lo[0], hi[0]):
            raise ValueError("expected symmetric chord cuts")
        if joint.joint_kind == SPLICE:
            self.anchor = joint.flange_thickness_mm / 2
            self.toe = 2 * self.anchor + joint.weld_leg_mm
        else:
            leg_h, leg_w, self.t_leg = joint.leg_section_mm or joint.branch_section_mm
            self.anchor = (leg_h - self.t_leg) / 2
            self.hz_leg = (leg_w - self.t_leg) / 2
            self.toe = self.anchor + self.t_leg / 2 + joint.weld_leg_mm
            self.cuts.append(Cut("CM_CUT_LEG_TOP", "Y", (0.0, hi[1], 0.0), joint.leg_part, "portal leg"))
        if self.toe + 8 * self.t >= hi[0]:
            raise ValueError("cut too close to weld toe")
        self.detail = min(0.73 * hi[0], self.toe + 23 * self.t)
        if joint.joint_kind == STAY:
            self._stay_dimensions()
        self._build()

    def _edge(self, a, b, spacing):
        if a > b:
            a, b, spacing = b, a, _reverse(spacing)
        previous = self.edges.setdefault((a, b), spacing)
        if previous[0] != spacing[0] or not math.isclose(previous[1], spacing[1]):
            raise ValueError(f"incompatible mapped edges {a} -> {b}")

    def _patch(self, region, points, outside, u, v):
        a, b, c, d = (_point(p) for p in points)
        self._edge(a, b, u)
        self._edge(d, c, u)
        self._edge(a, d, v)
        self._edge(b, c, v)
        # A,P1,P2,P3,P4 uses the right-hand rule. Check every corner, even
        # on the tapered haunch webs and the non-orthogonal seat transition.
        corners = (a, b, c, d)
        if np.dot(np.cross(np.subtract(b, a), np.subtract(d, a)), outside) < 0:
            corners = (a, d, c, b)
        xyz = np.asarray(corners)
        normals = np.cross(np.roll(xyz, -1, axis=0) - xyz, np.roll(xyz, 1, axis=0) - xyz)
        if np.min(normals @ outside) <= 1e-8:
            raise ValueError(f"inverted or degenerate {region} surface")
        self.quads.append(Quad(region, corners, _point(outside)))

    def _panel(self, region, outside, uv_to_xyz, u, v):
        for p, q, dp in u:
            for r, s, dr in v:
                self._patch(
                    region, [uv_to_xyz(x, y) for x, y in ((p, r), (q, r), (q, s), (p, s))], outside, dp, dr
                )

    def _stay_dimensions(self):
        spec = self.spec
        a, b = np.array(spec.stay_axis_mm)
        angle = math.radians(spec.stay_angle_deg)
        s, c = math.sin(angle), math.cos(angle)
        self.sin, self.cos = s, c
        # Reconstruct._stay_axes changes its orientation reference for
        # nearly vertical members. Keep the fabricated H and W in that frame.
        h, w, t = spec.branch_section_mm
        if s >= 0.95:
            h, w = w, h
        self.hx_stay, self.hy_stay = (w - t) / 2, (h - t) / 2
        if not self.hx_stay < self.anchor:
            raise ValueError("stay wider than leg footprint")
        z = spec.cut_plane_bounds_mm[0][2]
        cut = a + (b - a) * ((z - a[2]) / (b[2] - a[2]))
        self.cuts.append(Cut("CM_CUT_STAY_Z", "Z", _point(cut), spec.stay_part, "portal stay"))
        # A short radiused, hollow transition lands on the chord web and
        # finishes tangent to the actual YZ stay. It avoids a skew line contact.
        setback = -a[2] - self.hz
        self.radius = max(1.65 * self.hy_stay, (setback + c * self.hy_stay) / s)
        axial = (self.radius * s - setback) / c
        self.seat_y = a[1] + axial * s - self.radius * (1 - c)
        self.collar_end = _point(a + np.array([0.0, s, -c]) * axial)
        if abs(self.seat_y) + self.hy_stay >= self.hy or cut[1] <= self.collar_end[1]:
            raise ValueError("stay transition outside chord or beyond stay cut")

    def _span_strips(self):
        spec = self.spec
        t, a, toe, end = self.t, self.anchor, self.toe, spec.cut_plane_bounds_mm[1][0]
        # 0.2t divisions place 0.4t, 0.8t, 1.0t and 1.4t exactly. Interpolate
        # 0.9t at the centre of its surface edge instead of a forced 0.1t sliver.
        steps = max(1, math.ceil((t / 5) / spec.mesh_size_mm - 1e-9))
        self.pitch = t / (5 * steps)
        fine_end = toe + 1.4 * t
        transition = toe + 7 * t
        right = [
            (a, toe, _spacing(toe - a, self.pitch * 1.25, 0.78)),
            (toe, fine_end, (7 * steps, 1.0)),
            (fine_end, transition, _spacing(transition - fine_end, 2 * self.pitch, 3.3)),
        ]
        far = min(9.0, 1.5 * t)
        if spec.joint_kind == ROOT:
            right.extend(
                [
                    (transition, self.detail, _spacing(self.detail - transition, far * 0.68, 1.6)),
                    (self.detail, end, _spacing(end - self.detail, far, 1.3)),
                ]
            )
        else:
            right.append((transition, end, _spacing(end - transition, far * 0.78, 2.0)))
        inner = []
        if spec.joint_kind == STAY:
            b = self.hx_stay
            size = _spacing(a - b, 3.0, 0.52)
            inner = [(-a, -b, _reverse(size)), (-b, b, _spacing(2 * b, 3.5)), (b, a, size)]
        elif spec.joint_kind != SPLICE:
            # Split at X=0 for symmetric spacing with explicit line directions.
            bias = _spacing(a, 3.3, 0.4)
            inner = [(-a, 0.0, _reverse(bias)), (0.0, a, bias)]
        mirrored = [(-q, -p, _reverse(d)) for p, q, d in reversed(right)]
        return mirrored + inner + right, inner

    def _build(self):
        spec, hy, hz = self.spec, self.hy, self.hz
        xs, inner = self._span_strips()
        zsize = _spacing(hz, min(3.4, 0.49 * self.t), 1.65)
        zs = [(-hz, 0.0, _reverse(zsize)), (0.0, hz, zsize)]
        ysize = _spacing(hy, min(4.5, self.t * 0.75), 0.65)
        ys = [(-hy, 0.0, _reverse(ysize)), (0.0, hy, ysize)]
        if spec.joint_kind == STAY:
            y0, y1 = self.seat_y - self.hy_stay, self.seat_y + self.hy_stay
            ys = [
                (-hy, y0, _spacing(hy + y0, 3.4, 1.5)),
                (y0, y1, _spacing(y1 - y0, 3.5)),
                (y1, hy, _spacing(hy - y1, 3.4, 0.65)),
            ]
        for sign in (-1, 1):
            self._panel("CHORD", (0, sign, 0), lambda x, z: (x, sign * hy, z), xs, zs)
            self._panel("CHORD", (0, 0, sign), lambda x, y: (x, y, sign * hz), xs, ys)
        if spec.joint_kind == SPLICE:
            self._flanges(ys, zs)
            return
        self._leg(inner, zs)
        if spec.joint_kind == ROOT:
            self._haunch(xs, zs)
        else:
            self._stay(inner[1][2], ys[1][2])

    def _leg(self, inner, zs):
        a, hy, hz = self.anchor, self.hy, self.hz
        top = self.cuts[2].center[1]
        knee = min(hy + 50.0, (hy + top) / 2)
        ys = [(hy, knee, _spacing(knee - hy, 3.0, 2.6)), (knee, top, _spacing(top - knee, 7.0, 1.65))]

        # Bring the two wall midsurfaces to one welded line over the first
        # strip. No duplicate crown seam or sub-millimetre web remnant.
        def width(y):
            return hz if y == hy else self.hz_leg

        for sign in (-1, 1):
            self._panel("LEG", (0, 0, sign), lambda x, y: (x, y, sign * width(y)), inner, ys)
            self._panel("LEG", (sign, 0, 0), lambda y, z: (sign * a, y, z * width(y) / hz), ys, zs)
            self.sharp_edges.extend(
                [
                    ("LEG_X_ROOT", (sign * a, hy, -hz), (sign * a, hy, hz)),
                    ("LEG_Z_ROOT", (-a, hy, sign * hz), (a, hy, sign * hz)),
                ]
            )

    def _haunch(self, xs, zs):
        hy, hz, limit = self.hy, self.hz, self.detail
        depth = -self.spec.cut_plane_bounds_mm[0][1] - hy
        # Closed tapered box, with actual end diaphragms at both ends.
        flat = self.toe + 7 * self.t

        def bottom(x):
            return -hy - depth * (1 - 0.42 * max(0.0, abs(x) - flat) / (limit - flat))

        strips = [(x, y, d) for x, y, d in xs if x >= -limit and y <= limit]
        down = _spacing(depth, min(5.0, self.t * 0.82))
        for sign in (-1, 1):
            self._panel(
                "HAUNCH",
                (0, 0, sign),
                lambda x, f: (x, -hy + f * (bottom(x) + hy), sign * hz),
                strips,
                [(0.0, 1.0, down)],
            )
            self._panel(
                "HAUNCH", (sign, 0, 0), lambda y, z: (sign * limit, y, z), [(-hy, bottom(limit), down)], zs
            )
            self.sharp_edges.append(("HAUNCH_ROOT", (sign * limit, -hy, -hz), (sign * limit, -hy, hz)))
        self._panel("HAUNCH", (0, -1, 0), lambda x, z: (x, bottom(x), z), strips, zs)

    def _stay(self, dx, dy):
        s, c, radius = self.sin, self.cos, self.radius
        hx, hy = self.hx_stay, self.hy_stay
        rings = []
        for theta in np.linspace(0.0, math.radians(self.spec.stay_angle_deg), 7):
            st, ct = math.sin(theta), math.cos(theta)
            rings.append((self.seat_y + radius * (1 - ct), -self.hz - radius * st, ct, st))
        cut = self.cuts[-1].center
        rings.append((cut[1], cut[2], c, s))
        for i, (left, right) in enumerate(zip(rings, rings[1:])):
            stay = i == len(rings) - 2
            tag = "STAY" if stay else "COLLAR"
            length = math.dist(left[:2], right[:2])
            ds = _spacing(length, 5.2 if stay else 3.8, 2.0 if stay else 1.0)

            def point(x, v, ring):
                y, z, ct, st = ring
                return (x, y + v * ct, z + v * st)

            for sign in (-1, 1):
                for group, outside, width in (
                    (
                        [(-hx, sign * hy), (hx, sign * hy)],
                        (0.0, sign * (left[2] + right[2]), sign * (left[3] + right[3])),
                        dx,
                    ),
                    ([(sign * hx, -hy), (sign * hx, hy)], (sign, 0.0, 0.0), dy),
                ):
                    pts = [point(*p, left) for p in group] + [point(*p, right) for p in reversed(group)]
                    self._patch(tag, pts, outside, width, ds)
                    if not i:
                        self.sharp_edges.append(("COLLAR_ROOT", pts[0], pts[1]))

    def _flanges(self, ys, zs):
        diameter = self.spec.bolt_diameter_mm
        h, w, _ = self.spec.chord_section_mm
        by, bz = h / 2 + 2 * diameter, w / 2 + 2 * diameter

        def extend(spans, first, bolt):
            edge = bolt + 1.5 * diameter
            extra = [(first, bolt, _spacing(bolt - first, 5.0)), (bolt, edge, _spacing(edge - bolt, 5.0))]
            return [(-q, -p, _reverse(n)) for p, q, n in reversed(extra)] + spans + extra

        for sign in (-1, 1):
            x = sign * self.anchor
            # The exposed plate face is towards its own stub, away from X=0.
            self._panel(
                "FLANGE",
                (sign, 0, 0),
                lambda y, z: (x, y, z),
                extend(ys, self.hy, by),
                extend(zs, self.hz, bz),
            )
            for side in (-1, 1):
                y, z = side * self.hy, side * self.hz
                self.sharp_edges.extend(
                    [
                        ("FLANGE_ROOT", (x, y, -self.hz), (x, y, self.hz)),
                        ("FLANGE_ROOT", (x, -self.hy, z), (x, self.hy, z)),
                    ]
                )
        self.bolts = [(y, z) for y in (-by, 0.0, by) for z in (-bz, 0.0, bz) if y or z]

    @property
    def element_count(self):
        def n(a, b):
            return self.edges[tuple(sorted((a, b)))][0]

        return sum(n(a, b) * n(b, c) for a, b, c, d in (q.corners for q in self.quads))
