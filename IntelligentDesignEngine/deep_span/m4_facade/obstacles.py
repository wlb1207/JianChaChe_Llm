"""Static XY exclusion checks in the surveyed rail/soffit coordinate frame.

Zone-only orders have no site coordinates. Their reference segments are
explicit, replayable assumptions. The requested projection and margin dilate
the reference by a disk, conservatively covering either axis of intrusion.
"""
from __future__ import annotations

import math

from .contracts import canonical_sha256


def _cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def _hull(points):
    ordered = sorted(set((float(p[0]), float(p[1])) for p in points))

    def half(sequence):
        out = []
        for p in sequence:
            while len(out) >= 2 and _cross(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        return out

    return half(ordered)[:-1] + half(reversed(ordered))[:-1] if len(ordered) > 1 else ordered


def _point_distance(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    t = ((p[0]-a[0])*dx + (p[1]-a[1])*dy) / (dx*dx + dy*dy or 1.)
    t = max(0., min(1., t))
    return math.hypot(a[0]+t*dx-p[0], a[1]+t*dy-p[1])


def segment_clearance(a, b, hull):
    """Euclidean distance from a segment to the closed convex projection."""
    edges = list(zip(hull, hull[1:]+hull[:1]))
    if len(hull) >= 3 and (all(_cross(p, q, a) >= 0 for p, q in edges)
                           or all(_cross(p, q, a) <= 0 for p, q in edges)):
        return 0.
    gap = math.inf
    for p, q in edges:
        if (_cross(a, b, p)*_cross(a, b, q) < 0 and
                _cross(p, q, a)*_cross(p, q, b) < 0):
            return 0.
        gap = min(gap, _point_distance(p, a, b), _point_distance(a, p, q), _point_distance(b, p, q))
    return gap


def _segments(layout):
    """Y=0 is the lowest surveyed soffit. X=0 is midway between outer rails."""
    regions = {}
    for key, s in layout["sides"].items():
        edge, base = s["edge"], s["base_x"]
        regions[key + "_tower_under"] = [((base, 0.), (base + s["sign"]*s["width"], 0.))]
        regions[key + "_side"] = [((edge, s["tip"]), (edge, s["deck"]))]
        regions[key + "_ramp"] = [(a, b) for tag, a, b in layout["surface"]
                                  if tag in ("web", "wing_soffit")
                                  and s["sign"]*((a[0]+b[0])*.5 - s["web_toe"]) >= 0]
    seats = sorted(layout["rails"])
    # Check both central bays when a third rail lies on the datum. Never
    # silently prefer one side of an asymmetric surveyed section.
    regions["midspan_under"] = [((.75*lo+.25*hi, 0.), (.25*lo+.75*hi, 0.))
                                  for lo, hi in zip(seats, seats[1:]) if lo <= 0 <= hi]
    regions["both_sides"] = regions["left_side"] + regions["right_side"]
    regions["both_towers_under"] = regions["left_tower_under"] + regions["right_tower_under"]
    return {k: v for k, v in regions.items() if v}


def zone_clearances(layout, parts):
    """Use cut end planes on inclined members, never slope bounding boxes as the final gap."""
    from ..m4_cad_sw.compiler import _part_bounds, prism_caps
    from .contracts import _to_plain

    regions = _segments(layout)
    gaps = {k: math.inf for k in regions}
    nearest, kinds = {}, {}
    for part in parts:
        if part.get("material") == "reference" or part.get("joint") in ("reference", "track", "anchor"):
            continue
        low, high = _part_bounds(part)
        x0, y0, x1, y1 = float(low[0]), float(low[1]), float(high[0]), float(high[1])
        hull = None
        for zone, segments in regions.items():
            for a, b in segments:
                lower = math.hypot(max(0., x0-max(a[0], b[0]), min(a[0], b[0])-x1),
                                   max(0., y0-max(a[1], b[1]), min(a[1], b[1])-y1))
                if lower >= gaps[zone]:
                    continue
                if hull is None:
                    kind, points, delta, *_ = part["shape"]
                    if kind == "prism":
                        if "end_planes" in part:
                            first, last = prism_caps(part)
                            hull = _hull([*first, *last])
                        else:
                            hull = _hull([*points, *((p[0]+delta[0], p[1]+delta[1]) for p in points)])
                    else:
                        # Circumscribed rectangle for round hardware, exact projection for blocks.
                        hull = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                distance = segment_clearance(a, b, hull)
                if distance < gaps[zone]:
                    gaps[zone] = distance
                    nearest[zone] = part["id"]
                    kinds[zone] = part.get("kind", "")
    if not all(math.isfinite(g) for g in gaps.values()):
        raise ValueError("incomplete vehicle projection for temporary obstacles")
    return _to_plain(dict(obstacle_clearances_mm=gaps, obstacle_geometry=dict(
        method="static_xy_segment_to_projected_parts", datum="outer_rail_midpoint_lowest_soffit",
        assumed_regions=True, reference_segments_mm=regions, nearest_part_ids=nearest, nearest_part_kinds=kinds,
        engineering_release=False)))


def check_obstacles(candidate, contract):
    """Recheck the active order even for already evaluated alternatives. No in-place resealing."""
    obstacles = contract.get("temporary_obstacles", ())
    if not obstacles and "obstacle_checks" not in candidate:
        return candidate
    clearances = candidate.get("obstacle_clearances_mm", {})
    geometry = candidate.get("obstacle_geometry", {})
    checks = []
    for item in obstacles:
        zone = item["zone"]
        gap = clearances.get(item["obstacle_id"], clearances.get(zone))
        required = item["dimension_mm"] + item["clearance_margin_mm"]
        valid = type(gap) in (float, int) and math.isfinite(gap)
        checks.append(dict(obstacle_id=item["obstacle_id"], zone=zone, available_mm=gap,
                           nearest_part_id=geometry.get("nearest_part_ids", {}).get(zone),
                           nearest_part_kind=geometry.get("nearest_part_kinds", {}).get(zone),
                           required_mm=required, residual_mm=gap-required if valid else None,
                           passed=valid and gap + 1.e-9 >= required, engineering_release=False))
    ok = all(c["passed"] for c in checks)
    failures = [f for f in candidate["failures"] if f != "temporary_obstacle_clash"]
    if not ok:
        failures.append("temporary_obstacle_clash")
    hard = dict(candidate["hard_gates"])
    previous = hard.pop("temporary_obstacles", None)
    eligible = candidate["hard_gates_passed"] or (
        previous is False and candidate["failures"] == ["temporary_obstacle_clash"]
        and all(value is True for value in hard.values()))
    if obstacles:
        hard["temporary_obstacles"] = ok
    row = dict(candidate, obstacle_checks=checks, hard_gates=hard, failures=failures,
               hard_gates_passed=eligible and ok)
    if not obstacles:
        row.pop("obstacle_checks", None)
    row.pop("evidence_sha256", None)
    row["evidence_sha256"] = canonical_sha256(row)
    return row


def clearance_failure(candidates, contract):
    """Explain a shared obstruction without claiming that all designs are infeasible."""
    messages = []
    for obstacle in contract.get("temporary_obstacles", ()):
        checks = [row for c in candidates for row in c.get("obstacle_checks", ())
                  if row["obstacle_id"] == obstacle["obstacle_id"] and row["zone"] == obstacle["zone"]]
        if not checks or any(row["passed"] for row in checks):
            continue
        known = [row for row in checks if row["residual_mm"] is not None]
        label = f'{obstacle["obstacle_id"]}（{obstacle["zone"]}）'
        if not known:
            messages.append(f"{label}缺少二维净距证据，需核对位置。")
            continue
        best = max(known, key=lambda row: row["residual_mm"])
        part = " ".join(filter(None, (best["nearest_part_id"], best["nearest_part_kind"])))
        nearest = f"最近构件为 {part}。" if part else ""
        messages.append(f'{label}已测候选最大净距 {best["available_mm"]:.2f} mm，'
                        f'要求 {best["required_mm"]:.2f} mm，尚缺 {-best["residual_mm"]:.2f} mm。{nearest}')
    return "".join(messages)
