"""Static 3D clearance to finite obstacles, in the Level 3 rail/soffit frame.

X is transverse, Y is up and Z is travel. The protected envelope includes
hollow interiors and drilled holes. Clearance never relies on fitting a site
obstruction inside a hole in the vehicle.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from itertools import groupby, product
import json
import math
from numbers import Real

import numpy as np

from ..ansys_compiler import encode
from ..l4_delivery.schema import find_vendor_markers, require
from ..m1_physics import graph_dsl as dsl, reconstruct
from ..m1_physics.clash_guard import _is_convex, _triangulate_polygon
from ..m1_physics.deformed_clearance import closest
from ..m1_physics.graph_dsl import Level3Graph
from ..m4_cad_sw.compiler import _part_bounds
from ..mfg.mfg_assembly import Shop, prism_caps
from .grammar import GraphEditOp, PRIMITIVE_CATALOG, SURVEY_CATALOG, _apply_edit, _PREFLIGHT_ERRORS

_ZONES = ("right_tower_under", "left_tower_under", "midspan_soffit", "wing_barrier")
_SURVEY = "V5 3D obstacle clearance "


def _rectangle(x, y, X, Y):
    return ((x, y), (X, y), (X, Y), (x, Y))


@dataclass(frozen=True)
class ObstacleBox3D:
    name: str
    zone: str
    x_min_mm: float
    x_max_mm: float
    y_min_mm: float
    y_max_mm: float
    z_min_mm: float
    z_max_mm: float
    clearance_margin_mm: float = 60.0

    def __post_init__(self):
        require(type(self.name) is str and self.name.strip() and not find_vendor_markers(self.name),
                "invalid obstacle name")
        require(type(self.zone) is str and self.zone in _ZONES, "unknown obstacle zone")
        lo, hi = self.bounds
        require(all(isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v)
                    for v in (*lo, *hi, self.clearance_margin_mm)), "nonfinite obstacle dimension")
        require(all(a < b for a, b in zip(lo, hi)) and self.clearance_margin_mm >= 0,
                "invalid obstacle bounds or margin")

    @property
    def bounds(self):
        return ((self.x_min_mm, self.y_min_mm, self.z_min_mm),
                (self.x_max_mm, self.y_max_mm, self.z_max_mm))

    @property
    def footprint(self):
        return _rectangle(self.x_min_mm, self.y_min_mm, self.x_max_mm, self.y_max_mm)


def _checked_boxes(obstacles) -> tuple[ObstacleBox3D, ...]:
    require(isinstance(obstacles, (list, tuple))
            and all(isinstance(b, ObstacleBox3D) for b in obstacles), "expected ObstacleBox3D sequence")
    return tuple(obstacles)


def _distance(part, low, high, box_lo, box_hi, corners):
    """Distance and witness points on the vehicle and box, respectively."""
    kind, start, travel, *extra = part["shape"]
    if kind == "prism":
        # Use the actual two cut planes, including compound miters. A folded
        # tread or rolled hoop has reentrant corners, so preserve its outline.
        base = np.asarray(start, dtype=float)
        if _is_convex(base):
            return closest(np.vstack(prism_caps(part)), corners)
        loops = _triangulate_polygon(base)
        require(loops and all(len(loop) == 3 for loop in loops), "unable to decompose shop profile")
        return min((closest(np.vstack(prism_caps(part, loop)), corners) for loop in loops),
                   key=lambda result: result[0])
    point = np.clip(box_lo, low, high)
    if kind == "round":
        # Level 3 pins, rungs, wheels and bolts have axis-aligned finite axes.
        # The radial gap to a disk and axial gap to the caps are independent.
        axes = np.flatnonzero(travel)
        require(len(axes) == 1, "unsupported round stock axis")
        axis = axes[0]
        center = np.array(start, dtype=float)
        center[axis] = point[axis]
        radial = np.clip(center, box_lo, box_hi) - center
        radial[axis] = 0.
        radius = float(extra[0])
        point = center + radial * (radius / max(radius, np.linalg.norm(radial)))
    else:
        require(kind == "block", "unsupported obstacle envelope primitive")
    other = np.clip(point, box_lo, box_hi)
    return np.linalg.norm(point - other), point, other


def _evaluate_parts(parts, boxes):
    rows = []
    if boxes:
        vehicle = [p for p in parts if not p["group"].startswith(("10_", "11_"))
                   and not p.get("ref_only") and p["material"] != "reference"]
        require(vehicle, "no fabricated vehicle members")
        low, high = np.array([_part_bounds(p) for p in vehicle]).transpose(1, 0, 2)
    for box in boxes:
        lo, hi = np.asarray(box.bounds, dtype=float)
        corners = np.array(list(product(*zip(lo, hi))))
        # The distance between two AABBs is a lower bound only. Visit nearest
        # bounds first and terminate when no remaining member can improve it.
        lower = np.linalg.norm(np.maximum(0., np.maximum(low - hi, lo - high)), axis=1)
        best = math.inf
        for i in np.argsort(lower, kind="stable"):
            if lower[i] >= best:
                break
            distance, p, q = _distance(vehicle[i], low[i], high[i], lo, hi, corners)
            require(math.isfinite(distance), "invalid obstacle clearance")
            if distance < best:
                best = 0.0 if distance <= 1.e-7 else float(distance)
                nearest, member_pt, box_pt = vehicle[i], p.tolist(), q.tolist()
        require(math.isfinite(best), "nonfinite obstacle clearance")
        required = float(box.clearance_margin_mm)
        # A face on the requested tolerance can differ by a few floating-point
        # units after a world-space projection. Never forgive actual contact.
        if best > 0 and required > 0 and abs(best - required) < 1.e-8:
            best = required
        rows.append(dict(name=box.name, zone=box.zone, clearance_mm=best,
                         clearance_margin_mm=required, margin_mm=best - required,
                         intersects=best == 0, passed=best > 0 and best >= required,
                         nearest_part_id=nearest["id"], nearest_part_kind=nearest["kind"],
                         nearest_part_zone=nearest.get("structural_zone") or nearest.get("zone"),
                         member_point_mm=member_pt, obstacle_point_mm=box_pt,
                         engineering_release=False))
    failed = [r["zone"] for r in rows if not r["passed"]]
    # Keep the empty case finite for strict JSON consumers.
    return dict(all_clear=not failed, min_clearance_mm=min((r["clearance_mm"] for r in rows), default=0.),
                min_margin_mm=min((r["margin_mm"] for r in rows), default=0.),
                per_obstacle=rows, violating_zones=list(dict.fromkeys(failed)), evaluated=True,
                engineering_release=False)


def evaluate_3d_obstacles(graph: Level3Graph, obstacles: tuple[ObstacleBox3D, ...]) -> dict:
    """Evaluate all vehicle parts against each box, regardless of its zone label."""
    require(isinstance(graph, Level3Graph), "expected Level3Graph")
    boxes = _checked_boxes(obstacles)
    parts = dsl.fabricate(graph)[1]["parts"] if boxes else ()
    return _evaluate_parts(parts, boxes)


def _violations(graph, boxes):
    report = evaluate_3d_obstacles(graph, boxes)
    return tuple(box for box, row in zip(boxes, report["per_obstacle"]) if not row["passed"])


def _tower_side(box):
    if box.zone == "left_tower_under":
        return 0
    if box.zone == "right_tower_under":
        return 1
    if box.zone == "wing_barrier":
        return int(box.x_min_mm + box.x_max_mm >= 0)
    return None


def _uncovered(profile, panel):
    """Subtract one projected rectangle without filling empty corners."""
    (x, y), _, (X, Y), _ = profile
    (u, v), _, (U, V), _ = panel
    left, right = max(x, u), min(X, U)
    bottom, top = max(y, v), min(Y, V)
    if left >= right or bottom >= top:
        yield profile
        return
    if x < left:
        yield _rectangle(x, y, left, Y)
    if right < X:
        yield _rectangle(right, y, X, Y)
    if y < bottom:
        yield _rectangle(left, y, right, bottom)
    if top < Y:
        yield _rectangle(left, top, right, Y)


def _survey_profiles(original, boxes):
    # The native CAD reference extrudes every contour through the same Z
    # interval. Tile the exact XY union once, even for widely separated boxes.
    panels = []
    for box in boxes:
        if box.footprint in original:
            continue
        pieces = [box.footprint]
        for panel in panels:
            pieces = [piece for rect in pieces for piece in _uncovered(rect, panel)]
        panels.extend(pieces)
    return (*original, *panels)


def _registered_survey(graph):
    """Read the finite survey behind an earlier locked interface rewrite.

    Level 3 stores XY contours only. Keep the complete authorization in the
    existing reason field so stock_record round trips have no extra keys.
    """
    reason = graph.interface_override_reason
    profiles = graph.bridge.obstacles
    if not reason.startswith(_SURVEY):
        return (), len(profiles), reason
    record = json.loads(reason[len(_SURVEY):])
    boxes = tuple(ObstacleBox3D(**row) for row in record["boxes"])
    count = record["original_count"]
    require(boxes and type(count) is int and 0 <= count <= len(profiles), "invalid survey origin")
    require(_survey_profiles(profiles[:count], boxes) == profiles, "3D survey footprint mismatch")
    return boxes, count, record["reason"]


def _active_boxes(graph, obstacles):
    boxes = _checked_boxes(obstacles)
    prior, _, _ = _registered_survey(graph)
    return boxes + tuple(box for box in prior if box not in boxes)


def _physical_scene(graph, layout, parts, boxes):
    """Use finite survey boxes in the access audit. Preserve native site fixtures."""
    _, count, _ = _registered_survey(graph)
    if count < len(graph.bridge.obstacles):
        # Only discard the extra XY extrusions generated for this override.
        # Keep every reference which predated it, including existing ducts.
        original = replace(graph, bridge=replace(graph.bridge, obstacles=graph.bridge.obstacles[:count]))
        first = len(dsl.layout(original, original.bindings()[0])["contours"])
        require(all(contour in graph.bridge.obstacles[count:] for contour in layout["contours"][first:]),
                "unexpected survey contour")
        parts = [p for p in parts if p.get("survey_index", -1) < first]
    site = Shop()
    for i, box in enumerate(boxes):
        lo, hi = np.asarray(box.bounds, dtype=float)
        ref = site.plate(11, "surveyed box", *lo, *(hi - lo), mat="reference", joint="reference")
        ref.update(id=f"V5_BOX_{i}", ref_only=True)
    return parts, site.parts


def _move_interface(graph, field, delta, obstacles):
    """Move just the affected side, retaining the native, audited interface lock."""
    if not delta:
        return graph
    affected = [b for b in obstacles if _tower_side(b) is not None]
    require(affected, "boarding interface lock requires a conflicting tower or wing obstacle")
    layout = dsl.layout(graph, graph.bindings()[0])
    arm = field == "arm_extension_mm"
    values = list(graph.arms if arm else graph.towers)
    for index in sorted({_tower_side(b) for b in affected}):
        side = layout["sides"][("left", "right")[index]]
        rail = graph.rails.positions[0 if index == 0 else -1]
        current = abs(side["base_x"] - rail) if arm else side["height"]
        values[index] = float(current + delta)

    # The Level 3 rewrite requires survey polygons and an explicit override.
    # Keep existing survey features, record the finite Z interval, and evaluate
    # the actual box separately from the XY footprint used for the interface.
    prior, count, previous = _registered_survey(graph)
    evidence = tuple(dict.fromkeys((*prior, *affected)))
    profiles = _survey_profiles(graph.bridge.obstacles[:count], evidence)
    change = f"{field} +{delta} mm for " + ", ".join(b.name for b in affected)
    reason = _SURVEY + encode(dict(original_count=count, boxes=[asdict(b) for b in evidence],
                                   reason=" | ".join(filter(None, (previous, change))))).decode("utf-8")
    registered = replace(graph, bridge=replace(graph.bridge, obstacles=profiles))
    changes = {"arms" if arm else "towers": tuple(values)}
    return dsl.rewrite(registered, field, interface_override_reason=reason, **changes)[0]


def _proposals(graph, failed):
    """Try local hardware first, then only the truss zones implicated by the cut stock."""
    def topology(field, value):
        return GraphEditOp("topology", field, value, "Clear the obstructed member envelope")

    towers = [r for r in failed if r["zone"] != "midspan_soffit"]
    if graph.portal_stays != "none" and any(r["nearest_part_kind"] == "portal stay" for r in failed):
        # A local obstruction can be due to the stay, not a gravity diagonal.
        # The combined graph still needs a fresh stiffness and stability check.
        yield (topology("portal_stays", "none"),)
    if towers:
        if not graph.clash_clear_tower and any(r["nearest_part_kind"] == "ring tie" for r in towers):
            yield (topology("clash_clear_tower", True),)
        if all(r["nearest_part_kind"] in ("tower post", "base tie", "P16 post") for r in towers):
            # Refit the outer post and its ties without moving either bearing
            # or adding extruded contours to a locked finite survey.
            ties = () if graph.clash_clear_tower else (topology("clash_clear_tower", True),)
            for width in SURVEY_CATALOG["obstacle_clearance"]["tower_width_mm"]:
                if width < graph.tower_width_mm:
                    yield (GraphEditOp("obstacle_clearance", "tower_width_mm", width,
                                       "Reduce the tower footprint at the fixed boarding datum"), *ties)
        fields = ["arm_extension_mm", "tower_raise_mm"]
        if any(r["nearest_part_kind"].startswith(("P16", "hatch", "gate", "cage")) for r in towers):
            fields.reverse()
        moves = []
        for field in fields:
            choices = [GraphEditOp("obstacle_clearance", field, delta,
                                   "Move the affected tower clear of the surveyed box")
                       for delta in PRIMITIVE_CATALOG["obstacle_clearance"][field] if delta]
            moves.append(choices)
            for op in choices:
                yield (op,)
        # At a platform corner a lateral move can expose the hatch and an
        # upward move can expose a stile. Try coordinated moves only after
        # the single-axis choices, in increasing total travel.
        if any(r["nearest_part_zone"] == "end_tower" for r in towers):
            yield from sorted(product(*moves), key=lambda pair: sum(op.value for op in pair))

    webs = {r["nearest_part_zone"] for r in failed
            if r["nearest_part_kind"] in ("gravity diagonal", "crossing splice plate")}
    if webs:
        original = reconstruct.validate_level3(graph)["web_topology"]
        current = tuple(original[z] for z in reconstruct.ZONE_NAMES)
        choices = PRIMITIVE_CATALOG["topology"]["web_topology"]
        for new in sorted(choices, key=lambda w: sum(a != b for a, b in zip(w, current))):
            if new != current and all(a == b or (a == "pratt" and b == "warren") or zone + "_truss" in webs
                                      for a, b, zone in zip(current, new, reconstruct.ZONE_NAMES)):
                yield (topology("web_topology", new),)

    if any(r["nearest_part_zone"] in ("root_truss", "mid_truss") for r in failed):
        uniform = graph.framing_mode == "uniform"
        current = 0 if uniform else graph.root_depth_delta_mm
        choices = PRIMITIVE_CATALOG["topology"]["root_depth_delta_mm"]
        for depth in sorted(choices, key=lambda d: abs(d - current)):
            if depth == current:
                continue
            if depth == 0:
                yield (topology("framing_mode", "uniform"),)
            else:
                mode = (topology("framing_mode", "haunched_root"),) if uniform else ()
                yield (*mode, topology("root_depth_delta_mm", depth))


def synthesize_obstacle_avoidance_ops(graph: Level3Graph,
                                     obstacles: tuple[ObstacleBox3D, ...]) -> list[GraphEditOp]:
    """Return a deterministic, field-unique repair that clears every measured box.

    Each candidate is refabricated. Independent conflicts can be repaired in
    succession. An empty result means no change was needed or no verified local
    repair was found. The caller still runs the combined program's full gates.
    """
    boxes = _active_boxes(graph, obstacles)
    report = evaluate_3d_obstacles(graph, boxes)
    selected = []
    used = set()
    targets = ()
    while not report["all_clear"]:
        failed = [r for r in report["per_obstacle"] if not r["passed"]]
        # As in compile_edit_program, freeze the set of affected sides when
        # the first interface move is applied.
        if used.isdisjoint(PRIMITIVE_CATALOG["obstacle_clearance"]):
            targets = tuple(b for b, row in zip(boxes, report["per_obstacle"]) if not row["passed"])
        # A short arm move can fix one box while a longer move fixes both.
        # Finish the choices for a field before committing a partial repair.
        for fields, proposals in groupby(_proposals(graph, failed), lambda seq: tuple(op.field for op in seq)):
            if used.intersection(fields):
                continue
            best = None
            remaining = len(failed)
            for proposal in proposals:
                try:
                    trial = graph
                    for op in proposal:
                        trial = _apply_edit(trial, op, targets)
                    after = evaluate_3d_obstacles(trial, boxes)
                except _PREFLIGHT_ERRORS:
                    continue  # E.g. an arm length would exceed the transport limit.
                if after["all_clear"]:
                    return [*selected, *proposal]
                count = sum(not r["passed"] for r in after["per_obstacle"])
                if count < remaining and all(not a["passed"] or b["passed"] for a, b in
                                             zip(report["per_obstacle"], after["per_obstacle"])):
                    remaining, best = count, (proposal, trial, after)
            if best:
                proposal, graph, report = best
                selected.extend(proposal)
                used.update(fields)
                break
        else:
            break
    return []
