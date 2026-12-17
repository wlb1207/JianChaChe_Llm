"""Continuous 2-D checks for the existing single-level car template (mm).
Only the inner steel polyline is modelled. Negative offsets are conflict
indicators, not penetration depths of the 3-D assembly.
"""
import math
from envelope_solver import _dist_pt_to_seg, _point_in_poly, _sample_polyline, ARM_ANGLE_DEG

REACH_ERROR_MM = 1e-6
# Conservative radial bound on rigid parts of the outlet leaf, about the large hinge.
# Source: integrated_variant_20261212, baseline_native_vertices + access_geometry_evidence.
# Local datum = (tower inner face, P16 top), expressed in the positive half-section.
HINGE_DS_MM = -10.1377319234
HINGE_DY_MM = -4.1143160845
RADIUS_UPPER_MM = 1310.32


def boarding_review(gap, rise):
    """Hypothesis only: test the deck outer corner, not the unknown parking landing."""
    distance = math.hypot(gap + HINGE_DS_MM, rise + HINGE_DY_MM)
    return dict(status="PENDING", target="DECK_OUTER_CORNER_PROXY",
                radius_upper_mm=RADIUS_UPPER_MM, hinge_to_target_mm=round(distance, 4),
                radial_margin_mm=round(RADIUS_UPPER_MM - distance, 4),
                proxy_state="OUTSIDE_REFERENCE_RADIUS" if distance > RADIUS_UPPER_MM
                            else "WITHIN_REFERENCE_RADIUS",
                assumption="OEM hinge and leaf, P16 reference surface unchanged",
                pending=["parking_landing", "opening_angle_and_lock", "obstacles_and_bearing"],
                whole_vehicle_verified=False)


def _crossing(a, b, c, d):
    # Collinear contacts are also covered by endpoint-to-segment projections.
    x, y = b[0] - a[0], b[1] - a[1]
    u, v = d[0] - c[0], d[1] - c[1]
    det = x*v - y*u
    if det == 0:
        return None
    dx, dy = c[0]-a[0], c[1]-a[1]
    t, s = (dx*v - dy*u)/det, (dx*y - dy*x)/det
    if 0 <= t <= 1 and 0 <= s <= 1:
        return a[0]+t*x, a[1]+t*y
    return None


def signed_clearance(car, bridge):
    edges = list(zip(bridge, bridge[1:] + bridge[:1]))
    best = float('inf')
    ca = br = None
    for a, b in zip(car, car[1:]):
        for c, d in edges:
            hit = _crossing(a, b, c, d)
            if hit is not None:
                best, ca, br = 0., hit, hit
            for p in (a, b):
                dist, q = _dist_pt_to_seg(*p, *c, *d)
                if dist < best:
                    best, ca, br = dist, p, q
            dist, q = _dist_pt_to_seg(*c, *a, *b)
            if dist < best:
                best, ca, br = dist, q, c
    # Retain the original envelope-side test (a section entirely outside the
    # tower can be disjoint from its inner boundary and still be inadmissible).
    tower_s, tower_y = car[-1]
    inner, outer = car[2], car[3]
    for bx, by in _sample_polyline(bridge[:4], step_mm=50.0):
        if bx > tower_s and by <= tower_y:
            depth, q = bx - tower_s, (tower_s, by)
        elif inner[0] <= bx <= outer[0]:
            y = inner[1] + (bx-inner[0]) * (outer[1]-inner[1])/(outer[0]-inner[0])
            depth, q = (y-by)*math.cos(math.radians(ARM_ANGLE_DEG)), (bx, y)
        elif bx < inner[0]:
            depth, q = car[0][1]-by, (bx, car[0][1])
        else:
            continue
        if depth > 0 and -depth < best:
            best, ca, br = -depth, q, (bx, by)
    if best <= 0 or _point_in_poly(*car[0], bridge):
        for p in _sample_polyline(car, step_mm=40.0):
            if _point_in_poly(*p, bridge):
                dist, q = min(_dist_pt_to_seg(*p, *c, *d) for c, d in edges)
                if -dist < best:
                    best, ca, br = -dist, p, q
    return best, ca, br


def check_inspection_reach(segments, targets, standing):
    """Bound the continuous maximum of the nearest distance along each target.

    Distance to each individual closed segment is convex along a straight line.
    Thus min_i max(d_i(left),d_i(right)) bounds the entire interval from above.
    Subdivide only intervals that could exceed the sampled maximum. Return the
    conservative upper bound and a witness within REACH_ERROR_MM.
    """
    def distances(p):
        return [_dist_pt_to_seg(*p, *a, *b)[0] for a,b in standing]
    zones, points = {}, {}
    for key in targets:
        left, right = segments[key]
        stack = [(left, right, distances(left), distances(right))]
        lower = upper = -1.
        while stack:
            a,b,da,db = stack.pop()
            for p,ds in ((a,da),(b,db)):
                distance = min(ds)
                if distance > lower:
                    lower, points[key] = distance, p
            bound = min(max(x,y) for x,y in zip(da,db))
            if bound <= lower + REACH_ERROR_MM:
                upper = max(upper, bound)
            else:
                mid = ((a[0]+b[0])/2, (a[1]+b[1])/2)
                if mid in (a,b):
                    raise ArithmeticError("Target coordinates exceed numerical precision")
                dm = distances(mid)
                stack.extend(((mid,b,dm,db),(a,mid,da,dm)))
        zones[key] = max(lower,upper)
    worst = max(zones, key=zones.get)
    return zones[worst], worst, points[worst], zones
