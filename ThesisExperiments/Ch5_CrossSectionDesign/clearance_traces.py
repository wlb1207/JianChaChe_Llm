"""Signed clearance of 3D point paths against constant, solid XY extrusions.

All endpoints and intermediate stations are generated before pruning. Bounds
on *traces*, not on the untracked interiors of a shell or a beam face.
"""
import numpy as np

TOL_MM = 1.e-8


def edges(ring):
    loop = np.asarray(ring, dtype=float)
    if (loop.ndim != 2 or loop.shape[1] != 2 or len(loop) < 4
            or not np.isfinite(loop).all() or not np.array_equal(loop[0], loop[-1])):
        raise ValueError("Expected a closed finite XY ring")
    records = []
    for a, b in zip(loop, loop[1:]):
        delta = b-a
        norm2 = delta @ delta
        # Old sharp-tip contours can have two equal consecutive points.
        if norm2:
            records.append((a, delta, norm2))
    if len(records) < 3:
        raise ValueError("Empty clearance contour")
    return records


def _edge_distance(x, y, a, d, length2):
    dx, dy = x-a[0], y-a[1]
    t = np.clip((dx*d[0]+dy*d[1])/length2, 0., 1.)
    return (dx-t*d[0])**2+(dy-t*d[1])**2


def signed_distance(points, boundary):
    """Euclidean distance to the nearest edge, negative at odd crossing parity."""
    x, y = points[..., 0], points[..., 1]
    inside = np.zeros(x.shape, dtype=bool)
    best = np.full(x.shape, np.inf)
    for a, d, length2 in boundary:
        np.minimum(best, _edge_distance(x, y, a, d, length2), out=best)
        if d[1]:
            crosses = (a[1] > y) != (a[1]+d[1] > y)
            inside ^= crosses & (x < a[0]+d[0]*(y-a[1])/d[1])
    return np.where(inside, -1., 1.)*np.sqrt(best)


def nearest(point, boundary):
    best = np.inf
    for i, (a, d, length2) in enumerate(boundary):
        t = np.clip((point[:2]-a) @ d/length2, 0., 1.)
        foot = a+t*d
        distance = np.linalg.norm(point[:2]-foot)
        if distance < best:
            best, edge, closest = distance, i, foot
    return int(edge), closest.tolist()


def _chord_lower(p, q, d0, d1, boundary):
    """Lower bound for the signed distance on a straight chord.

    Outside, segment distance is attained at an endpoint, a polygon vertex
    projected onto the chord, or a crossing. Inside, distance to any single
    edge is convex along a chord and bounded above by its endpoint maximum.
    """
    x, y = p[:, 0], p[:, 1]
    ux, uy = q[:, 0]-x, q[:, 1]-y
    length2 = ux*ux+uy*uy
    best = np.minimum(d0*d0, d1*d1)
    upper = np.full(len(x), np.inf)
    crossing = (d0 <= 0) | (d1 <= 0)
    for a, d, n2 in boundary:
        rx, ry = a[0]-x, a[1]-y
        s = np.clip((ux*rx+uy*ry)/np.where(length2, length2, 1.), 0., 1.)
        np.minimum(best, (rx-s*ux)**2+(ry-s*uy)**2, out=best)
        den = ux*d[1]-uy*d[0]
        t = rx*d[1]-ry*d[0]
        u = rx*uy-ry*ux
        lo, hi = np.minimum(den, 0.), np.maximum(den, 0.)
        crossing |= ((den != 0.) & (t >= lo) & (t <= hi) & (u >= lo) & (u <= hi))
        np.minimum(upper, np.maximum(_edge_distance(x, y, a, d, n2),
                                    _edge_distance(q[:, 0], q[:, 1], a, d, n2)), out=upper)
    return np.where(crossing, -np.sqrt(upper), np.sqrt(best))


def trace_minimum(samples, speed, curvature, evaluate, ring, tolerance=TOL_MM):
    """Refine every interval able to improve the witness by more than tolerance.

    speed and curvature bound |P'| and |P''| for t in [0,1]. A curve deviates
    from its chord by at most curvature*dt**2/8. Signed distance is 1-Lipschitz.
    """
    bounds = edges(ring)
    if (samples.ndim != 3 or samples.shape[2] != 3 or not samples.size
            or samples.shape[1] < 3 or not np.isfinite(samples).all()
            or tolerance <= 0 or any(v.shape != (len(samples),) or
            not np.isfinite(v).all() or np.any(v < 0) for v in (speed, curvature))):
        raise ValueError("Invalid point paths")
    divisions = samples.shape[1]-1
    # A box distance is only used to prune whole paths strictly outside a
    # contour. Allow half a step of travel for every intervening point.
    seed = signed_distance(samples[::max(1, len(samples)//512)], bounds).min()
    xy = samples[:, :, :2]
    extent = np.asarray(ring)
    low = np.maximum(np.min(extent, 0)-xy.max(1), xy.min(1)-np.max(extent, 0))
    keep = np.flatnonzero(np.linalg.norm(np.maximum(low, 0.), axis=1)
                          <= max(0., seed)+.5*speed/divisions+1.e-8)
    values = signed_distance(samples[keep], bounds)
    i, j = np.unravel_index(values.argmin(), values.shape)
    best, path, station = float(values[i, j]), int(keep[i]), j/divisions
    # Both endpoints are observed. The nearer in parameter is at most dt/2 away.
    row, col = np.nonzero(np.minimum(values[:, :-1], values[:, 1:])
                          -.5*speed[keep, None]/divisions < best-tolerance)
    index = keep[row]
    left, right = col/divisions, (col+1)/divisions
    p, q = samples[index, col], samples[index, col+1]
    a, b = values[row, col], values[row, col+1]
    refined = 0
    for _ in range(40):
        if not len(index):
            break
        width = right-left
        bound = _chord_lower(p, q, a, b, bounds)-curvature[index]*width**2/8.
        active = bound < best-tolerance
        if not active.any():
            break
        index, left, right, p, q, a, b = [v[active] for v in (index, left, right, p, q, a, b)]
        mid = .5*(left+right)
        xyz = evaluate(index, mid)
        distance = signed_distance(xyz, bounds)
        if not np.isfinite(distance).all():
            raise ValueError("Non-finite intermediate clearance")
        refined += len(mid)
        i = int(distance.argmin())
        if distance[i] < best:
            best, path, station = float(distance[i]), int(index[i]), float(mid[i])
        index = np.tile(index, 2)
        left, right = np.r_[left, mid], np.r_[mid, right]
        p, q = np.vstack((p, xyz)), np.vstack((xyz, q))
        a, b = np.r_[a, distance], np.r_[distance, b]
    else:
        raise ValueError("Unresolved trace minimum")
    point = evaluate(np.array([path]), np.array([station]))[0]
    if abs(signed_distance(point[None], bounds)[0]-best) > 1.e-7:
        raise ValueError("Point reconstruction mismatch")
    edge, foot = nearest(point, bounds)
    return dict(path=path, station=float(station), clearance_mm=best, loaded_xyz_mm=point.tolist(),
                closest_xy_mm=foot, contour_edge=edge, refinements=refined)
