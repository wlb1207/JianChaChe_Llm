"""Recover cut kinematics from solved global Timoshenko frame fields."""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from ..ansys_compiler import seal
from ..m1_physics import graph_dsl
from .schema import BoundaryDisplacementTransfer, CutBoundaryNodeDOF
from .shell_geometry import geometry_for


def _split_field(length, distance, v, rotation, phi):
    """Exact homogeneous Timoshenko interpolation for one bending plane.

    The frame applies all distributed loads as end nodal loads. With no loads
    in the open interval, curvature is linear and shear strain is constant.
    phi = 12 EI/(kGA L^2), with the same k as the M2 closed-section element.
    """
    x = distance / length
    v0, v1 = v
    r0, r1 = rotation
    difference = (v1 - v0) / length - (r0 + r1) / 2
    bend = difference / (1 + phi)
    angle = (1 - x) * r0 + x * r1 + 6 * x * (1 - x) * bend
    shift = v0 + length * (x * r0 + 0.5 * x * x * (r1 - r0) + bend * (3 * x * x - 2 * x**3 + phi * x))
    return shift, angle


def interpolate_beam(record):
    """Interpolate the six components from two solved global end vectors."""
    from ..m2_core.mechanics import md

    a, b = np.array(record["ends_global_mm"], dtype=float)
    target = np.array(record["target_global_mm"], dtype=float)
    length = np.linalg.norm(b - a)
    if length <= 1e-6 or record["section"][0] != "HREC":
        raise ValueError("expected a nondegenerate rectangular hollow beam")
    x = (b - a) / length
    y = np.cross(record["orientation_z"], x)
    norm = np.linalg.norm(y)
    if not np.isfinite(norm) or norm <= 1e-12:
        raise ValueError("invalid frame orientation")
    y /= norm
    matrix = np.vstack((x, y, np.cross(x, y)))
    distance = np.dot(target - a, x)
    residual = target - a - x * distance
    if not -1e-5 <= distance <= length + 1e-5 or np.linalg.norm(residual) > 1e-5:
        raise ValueError("cut centre is not on the specified beam")
    ends = np.asarray(record["end_dof"], dtype=float)
    if ends.shape != (2, 6) or not np.all(np.isfinite(ends)):
        raise ValueError("invalid end kinematics")
    if distance < 1e-6 or distance > length - 1e-6:
        return ends[0 if distance < 1e-6 else 1].copy()
    local = (ends.reshape(4, 3) @ matrix.T).reshape(2, 6)
    fraction = distance / length
    q = local[0] * (1 - fraction) + local[1] * fraction
    area, iy, iz, _ = md.section(record["section"])
    e_over_g = 2 * (1 + record["nu"])
    for i, j, sign, inertia in ((1, 5, 1.0, iz), (2, 4, -1.0, iy)):
        phi = 12 * e_over_g * inertia / (0.5 * area * length**2)
        q[i], angle = _split_field(length, distance, local[:, i], sign * local[:, j], phi)
        q[j] = sign * angle
    return (q.reshape(2, 3) @ matrix).ravel()


def _beam_at(graph, part, kind, target):
    matches = []
    for b in graph["beams"]:
        if b["part"] != part or not b["kind"].endswith(kind):
            continue
        a, z = graph["nodes"][[b["i"] - 1, b["j"] - 1]]
        delta = z - a
        x = np.clip((target - a) @ delta / (delta @ delta), 0.0, 1.0)
        distance = np.linalg.norm(a + delta * x - target)
        if distance < 1e-5:
            matches.append((distance, b))
    if not matches:
        raise ValueError(f"no {kind} beam in part {part} at {target}")
    return min(matches, key=lambda pair: pair[0])[1]


def recover_transfer(joint, graph, field, load_case_id):
    stations, traces = [], []
    for cut in geometry_for(joint).cuts:
        target = np.add(joint.joint_origin_global_mm, cut.center)
        member = _beam_at(graph, cut.part, cut.kind, target)
        ends = [member["i"] - 1, member["j"] - 1]
        trace = dict(
            component=cut.name,
            part=cut.part,
            kind=member["kind"],
            section=list(member["section"]),
            nu=float(member["nu"]),
            orientation_z=np.asarray(member["z"]).tolist(),
            target_global_mm=target.tolist(),
            ends_global_mm=graph["nodes"][ends].tolist(),
            end_node_indices=[int(i) for i in ends],
            end_dof=field[ends].tolist(),
        )
        values = tuple(map(float, interpolate_beam(trace)))
        coord = cut.center["XYZ".index(cut.axis)]
        stations.append(CutBoundaryNodeDOF(cut.name, cut.axis, coord, cut.center, *values))
        traces.append(trace)
    return BoundaryDisplacementTransfer(
        joint.design_id, joint.structural_graph_sha256, load_case_id, tuple(stations)
    ), traces


def select_cycle(graph, history, nominal):
    """Largest working stress with matched tare. Retain the full envelope for audit."""
    from ..m2_core.mechanics import states

    all_states = states(graph)
    ids = [all_states.index(pair) for pair in history]
    envelope = nominal[:, :, ids].max(axis=(0, 1))
    if not np.isfinite(envelope).all():
        raise ValueError("invalid stress envelope")
    for k in np.argsort(-envelope, kind="stable"):
        peak = delta, tag = history[k]
        conditions = graph["info"][tag]
        base = (delta, conditions["baseline"])
        if conditions["proof"] or conditions["live_kn"] <= 0 or base not in history:
            continue
        check_pair(graph, peak, base)
        return (int(k), history.index(base)), envelope
    raise ValueError("no working cycle with matched tare")


def check_pair(graph, peak, base):
    loaded, tare = (graph["info"][tag] for _, tag in (peak, base))
    if (peak[0] != base[0] or loaded["baseline"] != base[1]
            or loaded["proof"] or tare["proof"] or loaded["live_kn"] <= 0 or tare["live_kn"] != 0
            or any(tare[k] != loaded[k] for k in ("wind_n", "slope_rad", "brake_g", "drive_g", "boundary"))):
        raise ValueError("working pair requires matching environment, settlement and support state")


@lru_cache(maxsize=4)
def _fleet_peak(design_id, graph_sha):
    """Recover one peak field per design. Cuts at different joints reuse that field."""
    from ..m2_core import mechanics

    spec = next((s for s in graph_dsl.level3_fleet() if s.name == design_id), None)
    if spec is None or seal(graph_dsl.stock_record(spec)) != graph_sha:
        return None
    _, _, _, g, _ = mechanics.prepare(spec)
    _, fields, modal = mechanics.analyze(spec, g)
    history = mechanics.states(g)
    (peak, _), _ = select_cycle(g, history, modal["nominal"])
    return g, fields[peak].copy(), "%s/%s" % history[peak]


def default_boundary_transfer(joint_spec):
    """Compatibility helper for fleet compilation. Never create dummy motion."""
    field = _fleet_peak(joint_spec.design_id, joint_spec.structural_graph_sha256)
    if field is not None:
        return recover_transfer(joint_spec, *field)[0]
    from .global_frames import FLAGSHIPS, flagship_transfer
    if joint_spec.design_id in FLAGSHIPS.values():
        return flagship_transfer(joint_spec)
    raise ValueError("supply solved frame fields via recover_transfer for this design")
