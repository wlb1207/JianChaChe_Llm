"""Fixed-pose 3D obstacle audit in the Level 3 survey frame (mm, rad).

For each convex piece use the separating normal n from its exact static
witnesses. For any material point x and box point y,
    ||y-x-u|| >= n.(y-x-u) >= gap(n) - max(n.u).
Maximise over the signed, correlated six-DOF fields, then minimise over
pieces. This also covers changes of controlling member. The bound is for
the M1 piecewise station motion model, not a moving-vehicle sweep.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from itertools import product
import math

import numpy as np

from ..ansys_compiler import seal
from ..l4_delivery.schema import find_vendor_markers, require
from ..m1_physics import deformed_clearance as dc
from ..m1_physics.graph_dsl import Level3Graph
from ..m2_core import mechanics
from . import obstacle_reconfig as static

THRESHOLD_MM = 60.0
_EPS = 1.e-7


def _prepare(graph, contract=None):
    """Use the actual polygon, edge classification and wind book on survey cases."""
    from . import blind6, cohort15, negotiation

    # The held-out bridges also need the measured section polygon and edge
    # classification. Their coastal wind book is applied by blind6.survey.
    sites, survey = ((blind6.SITES, blind6.survey) if graph.name in blind6.BLIND_IDS else
                     ((*cohort15.TEST, *cohort15.DEVELOPMENT), cohort15.survey))
    site = next((s for s in sites if s.name == graph.name), None)
    if site is not None:
        case = cohort15._bound(survey(site), graph)
        design, data = cohort15.physics.compile_design(case, ())
        require(design == graph, "survey compilation changed the design")
        return data
    if contract is not None:
        return negotiation.prepare_graph(graph, contract)
    return mechanics.prepare(graph)


def _labels(states):
    return [f"{d}/{tag}" for d, tag in states]


def _field(graph, data, physics_row, load_states):
    """A scalar maximum displacement in a result row is never a motion field."""
    from .negotiation import _analysis_input_sha256

    model = data[3]
    history = mechanics.states(model)
    expected = _labels(history)
    require(expected and len(set(expected)) == len(expected), "invalid design load book")
    identity = dict(structural_graph_sha256=seal(asdict(graph)), physics_sha256=data[4],
                    analysis_input_sha256=_analysis_input_sha256(data))
    case_id = graph.name
    if physics_row is not None:
        require(isinstance(physics_row, Mapping), "expected a bound physics row")
        # A negotiation ID identifies a trial. Its vehicle may have a
        # different name. Accept the alias only on a bound handoff.
        if "level3_graph" in physics_row:
            require(seal(physics_row["level3_graph"]) == identity["structural_graph_sha256"],
                    "handoff graph mismatch")
            case_id = physics_row["case_id"]
            require(isinstance(case_id, str) and case_id and not find_vendor_markers(case_id),
                    "invalid trial ID")
        for row in (physics_row, physics_row.get("predicted_metrics", {})):
            require(isinstance(row, Mapping) and row.get("engineering_release", False) is False,
                    "invalid physics evidence")
            for key, value in dict(identity, bridge_id=graph.name, case_id=case_id,
                                   states=len(expected)).items():
                require(key not in row or row[key] == value, f"foreign physics row: {key}")
    if isinstance(load_states, Mapping):
        # For independent displacement replays. Caller labels alone cannot
        # certify that the fields were solved from the design's load book.
        labels = list(load_states)
        require(labels and all(isinstance(k, str) and k.strip() and not find_vendor_markers(k)
                               for k in labels), "invalid supplied case labels")
        field = np.asarray(list(load_states.values()), dtype=float)
        source = "supplied_nodal_fields"
        complete = False
    else:
        labels = expected
        if load_states is not None:
            require(isinstance(load_states, (tuple, list)) and load_states, "empty static subset")
            labels = [k if isinstance(k, str) else _labels([k])[0] for k in load_states]
            require(len(set(labels)) == len(labels) and set(labels) <= set(expected),
                    "unknown or repeated static case")
        _, solved, _ = mechanics.analyze(graph, model)
        field = solved[[expected.index(k) for k in labels]]
        source = "m2_core.mechanics.analyze"
        complete = len(labels) == len(expected)
    require(field.shape == (len(labels), len(model["nodes"]), 6) and np.isfinite(field).all(),
            "expected finite (states, nodes, 6) translations in mm and rotations in rad")
    audit = dict(**identity, case_id=case_id, design_id=graph.name,
                 field_source=source, case_ids=labels, states=len(labels),
                 design_static_states=len(expected), all_static_design_cases_covered=complete,
                 max_abs_translation_mm=np.abs(field[:, :, :3]).max((0, 1)).tolist(),
                 dynamic_travel_sweep_covered=False, engineering_release=False)
    return field, audit


def _pieces(part):
    if part["shape"][0] != "prism":
        yield part
        return
    _, base, direction, holes = part["shape"]
    if static._is_convex(np.asarray(base, float)):
        yield part
        return
    loops = static._triangulate_polygon(base)
    require(loops and all(len(loop) == 3 for loop in loops), "invalid concave profile")
    for loop in loops:
        yield dict(part, shape=("prism", loop, direction, holes))


def _motions(part, model, field):
    """Carry M1 station translations and rotations onto *fabricated* cuts.

    Beam centre lines may overrun or stop short of the cut stock. Retain
    interior stations, trim overrun, and transfer end-node rotation to each
    actual miter corner. Rigid attachments keep M1's node and rail rules.
    """
    chunks = list(dc.motions([part], model, field))
    if part["shape"][0] != "prism":
        return chunks
    caps = static.prism_caps(part)
    edges = [(b["i"] - 1, b["j"] - 1) for b in model["beams"] if b["part"] == part["id"]]
    if part.get("rail_fixed") or not edges or part["kind"] in ("knee", "cheek doubler", "flange doubler"):
        base, move = chunks[0]
        stock = np.vstack(caps)
        if not np.array_equal(stock, base):
            # A rigid field is affine. Continue the same generator between
            # nominal caps to its actual intersection with the end planes.
            n = len(stock) // 2
            axis = np.asarray(part["shape"][2], float)
            delta = ((stock - base) @ axis) / (axis @ axis)
            move = move + delta[None, :, None] * np.tile(move[:, n:] - move[:, :n], (1, 2, 1))
        return [(stock, move)]
    require(len(edges) == len(chunks), "missing M1 beam station")
    axis = np.asarray(part["shape"][2], float)
    coordinates = np.asarray(model["nodes"])[np.asarray(edges)] @ axis
    lo, hi = coordinates.min(), coordinates.max()
    require(hi > lo, "degenerate beam station range")
    result = []
    for (vertices, move), nodes, offsets in zip(chunks, edges, coordinates, strict=True):
        ends, shifts = [], []
        for node, offset, raw, shift in zip(nodes, offsets, np.split(vertices, 2),
                                            np.split(move, 2, axis=1), strict=True):
            if offset == lo or offset == hi:
                face = caps[int(offset == hi)]
            else:
                # Clip each extrusion generator independently on a miter.
                span = caps[1] - caps[0]
                t = np.clip(((raw - caps[0]) @ axis) / (span @ axis), 0., 1.)
                face = caps[0] + t[:, None] * span
            ends.append(face)
            shifts.append(shift + np.cross(field[:, node, None, 3:], face - raw))
        result.append((np.vstack(ends), np.concatenate(shifts, axis=1)))
    return result


def _cylinder(part, vertices, shifts):
    """Recover a rigid affine motion from M1 box corners, keeping the round rim."""
    _, start, axis, radius, *_ = part["shape"]
    a, d = np.asarray(start, float), np.asarray(axis, float)
    direction = d / np.linalg.norm(d)
    center = vertices.mean(0)
    rel = vertices - center
    gradient = np.einsum("ki,skj->sij", rel, shifts) / (rel * rel).sum(0)[None, :, None]
    travel = shifts.mean(1)

    def support(v):
        # Support of the bounded cylinder, not of its enclosing cuboid.
        radial = v - (v @ direction)[..., None] * direction
        length = np.linalg.norm(radial, axis=-1, keepdims=True)
        return (a + ((v @ d) > 0)[..., None] * d +
                float(radius) * radial / np.where(length > 0, length, 1.))

    def peak(n):
        v = gradient @ n
        points = support(v)
        return travel @ n + np.sum((points - center) * v, axis=1)

    def nearest(i, corners):
        def point(n):
            x = support((np.eye(3) + gradient[i]) @ n)
            return x + travel[i] + (x - center) @ gradient[i]
        samples = [point(n) for n in np.vstack([np.eye(3), -np.eye(3)])]
        for _ in range(80):
            gap, p, q = dc.closest(samples, corners)
            if gap <= _EPS:
                return gap, p, q
            n = (q - p) / gap
            x = point(n)
            if (x - p) @ n <= _EPS:
                return gap, p, q
            samples.append(x)
        raise ArithmeticError("cylinder witness did not converge")
    return peak, nearest


def _control(part, model, field, labels, lo, hi, corners):
    low, high = static._part_bounds(part)
    distance, p, q = static._distance(part, low, high, lo, hi, corners)
    require(math.isfinite(distance), "nonfinite component distance")
    info = dict(controlling_part_id=part["id"], controlling_part_kind=part["kind"],
                member_point_mm=p.tolist(), obstacle_point_mm=q.tolist(),
                controlling_static_clearance_mm=float(distance))
    if distance <= _EPS:
        return dict(info, worst_case_id="unloaded", loaded_clearance_mm=0.,
                    max_deflection_toward_obstacle_mm=0., normal_to_obstacle=None,
                    witness_clearance_mm=0., loaded_member_point_mm=p.tolist(),
                    loaded_obstacle_point_mm=q.tolist(), static_contact=True)

    n = (q - p) / distance
    chunks = _motions(part, model, field)
    if part["shape"][0] == "round":
        project, nearest = _cylinder(part, *chunks[0])
        projected = project(n)
        gap = distance
    else:
        # Recompute the separating-plane lower certificate. A GJK witness
        # distance alone is the upper endpoint of its convergence tolerance.
        gap = min(distance, (corners @ n).min() - max((x @ n).max() for x, _ in chunks))
        projected = np.maximum.reduce([(move @ n).max(1) for _, move in chunks])

        def nearest(i, corners):
            return min((dc.closest(x + move[i], corners) for x, move in chunks),
                       key=lambda witness: witness[0])

    index = int(np.argmax(projected))
    approach = max(0., float(projected[index]))
    lower = max(0., float(gap) - approach)
    actual, a, b = nearest(index, corners)
    require(math.isfinite(actual) and lower <= actual + 2 * _EPS, "invalid clearance certificate")
    return dict(info, worst_case_id=labels[index], normal_to_obstacle=n.tolist(),
                max_deflection_toward_obstacle_mm=approach, signed_peak_mm=float(projected[index]),
                loaded_clearance_mm=lower, static_contact=False, witness_clearance_mm=float(actual),
                loaded_member_point_mm=a.tolist(), loaded_obstacle_point_mm=b.tolist())


def _envelope(parts, model, field, labels, boxes):
    """Find the limiting projection bound and an independent pose witness."""
    baseline = static._evaluate_parts(parts, boxes)
    if not boxes:
        return []
    vehicle = [p for p in parts if not p["group"].startswith(("10_", "11_"))
               and not p.get("ref_only") and p["material"] != "reference"]
    low, high = np.array([static._part_bounds(p) for p in vehicle]).transpose(1, 0, 2)
    # Uniform Lipschitz bound for culling only. Never deduct a vehicle-wide
    # displacement or an unrelated state from a local obstacle clearance.
    xyz = np.asarray(model["nodes"])
    lever = np.linalg.norm(np.maximum(high - xyz.min(0), xyz.max(0) - low), axis=1)
    reach = (np.linalg.norm(field[:, :, :3], axis=2).max() +
             lever * np.linalg.norm(field[:, :, 3:], axis=2).max())
    reports = []
    for box, original in zip(boxes, baseline["per_obstacle"], strict=True):
        lo, hi = np.asarray(box.bounds, float)
        corners = np.array(list(product(*zip(lo, hi))))
        aabb = np.linalg.norm(np.maximum(0., np.maximum(low - hi, lo - high)), axis=1)
        best = None
        for i in np.argsort(aabb - reach, kind="stable"):
            if aabb[i] - reach[i] > original["clearance_mm"] + _EPS:
                break
            for piece in _pieces(vehicle[i]):
                row = _control(piece, model, field, labels, lo, hi, corners)
                if best is None or row["loaded_clearance_mm"] < best["loaded_clearance_mm"]:
                    best = row
            if best["static_contact"]:
                break
        require(best is not None, "no controlling component")
        gap = min(best["loaded_clearance_mm"], original["clearance_mm"])
        required = max(THRESHOLD_MM, float(box.clearance_margin_mm))
        if abs(gap - required) < 1.e-8:
            gap = required
        best.update(name=box.name, zone=box.zone, static_clearance_mm=original["clearance_mm"],
                    static_nearest=original, loaded_clearance_mm=gap, clearance_margin_mm=required,
                    margin_mm=gap - required, margin_to_60_mm=gap - THRESHOLD_MM,
                    passed=gap >= required, engineering_release=False)
        reports.append(best)
    return reports


def _evaluate_prepared(graph, boxes, data, physics_row=None, load_states=None):
    field, audit = _field(graph, data, physics_row, load_states)
    rows = _envelope(data[1]["parts"], data[3], field, audit["case_ids"], boxes)
    failed = [r["zone"] for r in rows if not r["passed"]]
    return dict(audit, evaluated=bool(rows), per_obstacle=rows,
                all_clear=not failed if rows else None, violating_zones=list(dict.fromkeys(failed)),
                min_loaded_clearance_mm=min((r["loaded_clearance_mm"] for r in rows), default=None),
                min_margin_mm=min((r["margin_mm"] for r in rows), default=None),
                scope="Fixed survey pose, unloaded and listed static states only. No continuous travel sweep.",
                method="Minimum over convex stock pieces of static support gap minus peak inward motion. "
                       "Loaded witness points are at the controlling bound case, not the bound itself.")


def evaluate_loaded_3d_obstacles(graph, obstacles, *, physics_row=None, load_states=None) -> dict:
    """Recompute all signed static states by default. Pass an optional evidence
    row to check identities, a list of case IDs for a subset, or a mapping
    case ID -> (node count, 6) for an externally supplied motion replay.
    Only a complete local solve claims coverage. Empty surveys yield null gaps.
    """
    require(isinstance(graph, Level3Graph), "expected Level3Graph")
    boxes = static._checked_boxes(obstacles)
    contract = None
    if isinstance(physics_row, Mapping) and "norm" in physics_row:
        from .negotiation import adjudicate_normative_contract
        contract = adjudicate_normative_contract(physics_row["norm"]["request"]).to_dict()
        require(contract["contract_sha256"] == physics_row["norm"]["contract_sha256"],
                "norm contract mismatch")
    return _evaluate_prepared(graph, boxes, _prepare(graph, contract), physics_row, load_states)
