"""Bind local shell details to fabricated members and measured transport stations."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from ..ansys_compiler import seal
from ..m1_physics.graph_dsl import Level3Graph, fabricate, stock_record
from ..m1_physics.reconstruct import validate_level3
from .schema import JOINT_KIND_DFM_BOLTED_SPLICE as SPLICE
from .schema import JOINT_KIND_HAUNCHED_FISHBELLY as ROOT
from .schema import JOINT_KIND_SPATIAL_XZ_STAY as STAY
from .schema import (
    MaterialElasticProps,
    SubmodelJointSpec,
)


def _part_centreline(part):
    typ, first, direction = part["shape"][:3]
    points = np.asarray(first, dtype=float)
    a = points if typ in ("block", "round") else points.mean(axis=0)
    return a, a + np.asarray(direction, dtype=float)


def _chord_at(parts, x, half_length, *, lower=False, z_sign=-1):
    """A single unbroken, horizontal steel RHS must cover both cut sections."""
    choices = []
    for p in parts:
        if p["kind"] not in ("root chord", "mid chord", "outer chord"):
            continue
        a, b = _part_centreline(p)
        if (
            min(a[0], b[0]) <= x - half_length
            and max(a[0], b[0]) >= x + half_length
            and z_sign * a[2] > 0
            and np.allclose(a[1:], b[1:], rtol=0, atol=1e-6)
        ):
            choices.append((a[1], p, (float(x), float(a[1]), float(a[2]))))
    if not choices:
        raise ValueError(f"No continuous horizontal chord at x={x} for length {2 * half_length}")
    return (min if lower else max)(choices, key=lambda row: row[0])[1:]


def _material(spec, grade):
    m = spec.registry()[grade]
    return MaterialElasticProps(
        grade, m.family, m.E_mpa, m.nu, m.rho_t_mm3, m.fy_mpa, m.allowable_mpa, m.haz_factor
    )


def _audit_transport(spec):
    from ..l4_physics.dfm_logistics import audit_dfm
    from ..m2_core import mechanics

    _, _, _, graph, _ = mechanics.prepare(spec)
    basis = mechanics.factor(spec, graph)
    _, fields, _ = mechanics.analyze(spec, graph, basis=basis)
    return audit_dfm(graph, basis, fields, spec)[0]


def extract_innovative_joints(
    spec: Level3Graph,
    *,
    dfm: Mapping[str, Any] | None = None,
    include_splice: bool | None = None,
    rail_x_mm: float | None = None,
    splice_x_mm: float | None = None,
    parts=None,
) -> tuple[SubmodelJointSpec, ...]:
    """Extract portal details and a splice on the lower chord of a DFM cross-section.

    A supplied audit avoids a second global solve. For a uniform frame without
    portals the transport audit is automatic. Use include_splice=True to request
    the same calculation for another frame without an existing DFM audit.
    """
    if not isinstance(spec, Level3Graph):
        raise TypeError("extract_innovative_joints requires Level3Graph")
    cfg = validate_level3(spec)
    if parts is None:
        parts = fabricate(spec)[1]["parts"]
    zones = dict(spec.zones)
    graph_sha = seal(stock_record(spec))
    joints = []

    def add(kind, chord, branch, grade, origin, bounds, chord_part, **extra):
        t = chord[2]
        thinner = min(t, branch[2])
        weld = round(min(thinner, max(3.0, 0.8 * thinner)), 4)
        joints.append(
            SubmodelJointSpec(
                design_id=spec.name,
                structural_graph_sha256=graph_sha,
                joint_kind=kind,
                joint_id=f"{spec.name}__{kind}",
                joint_origin_global_mm=origin,
                cut_plane_bounds_mm=bounds,
                chord_section_mm=chord,
                branch_section_mm=branch,
                secondary_thickness_mm=branch[2],
                plate_thickness_mm=t,
                weld_leg_mm=weld,
                mesh_size_mm=t / 5,
                material_grade=grade,
                material_props=_material(spec, grade),
                zone_materials=tuple(sorted(zones.items())),
                chord_part=chord_part,
                portal_stay_mode=cfg["portal_stays"],
                engineering_release=False,
                **extra,
            )
        )

    root = cfg["framing_mode"] in ("fish_belly", "haunched_root") and cfg["root_depth_delta_mm"] > 0
    spatial = cfg["portal_stays"] == "spatial_xz"
    if root or spatial:
        rail = float(min(spec.rails.positions) if rail_x_mm is None else rail_x_mm)
        rail += float(spec.portal.offset)
        chord = tuple(map(float, spec.root))
        leg = tuple(map(float, spec.leg))
        half = max(330.0, 2 * chord[0], leg[0] / 2 + 18 * chord[2])
        part, origin = _chord_at(parts, rail, half)
        if part["kind"] != "root chord":
            raise ValueError("portal cut does not lie on root chord")
        leg_part = next(
            (
                p
                for p in parts
                if p["kind"] == "portal leg"
                and np.allclose(_part_centreline(p)[0][[0, 2]], (rail, origin[2]), rtol=0, atol=1e-5)
            ),
            None,
        )
        if leg_part is None:
            raise ValueError("no matching fabricated portal leg")
        top = min(280.0, float(_part_centreline(leg_part)[1][1]) - origin[1])
        hy, hz = chord[0] / 2, chord[1] / 2
        portal = dict(
            leg_section_mm=leg,
            leg_part=leg_part["id"],
            haunch_depth_delta_mm=float(cfg["root_depth_delta_mm"]),
        )
        if root:
            # The truss depth change is global. This short tapered box is a
            # local reinforcement hypothesis, not a change of the RHS height.
            drop = min(0.45 * cfg["root_depth_delta_mm"], 0.38 * half)
            add(
                ROOT,
                chord,
                leg,
                zones["root_truss"],
                origin,
                ((-half, -hy - drop, -hz), (half, top, hz)),
                part["id"],
                collar_or_haunch_thickness_mm=max(chord[2], leg[2], float(spec.doubler)),
                **portal,
            )

        if spatial:
            stay_part = next(
                (
                    p
                    for p in parts
                    if p["kind"] == "portal stay"
                    and p.get("portal_stay_mode") == "longitudinal_z"
                    and abs(_part_centreline(p)[0][0] - rail) < 1e-5
                    and _part_centreline(p)[0][2] < 0
                ),
                None,
            )
            if stay_part is None:
                raise ValueError("no longitudinal stay at selected portal")
            a, b = (q - origin for q in _part_centreline(stay_part))
            tangent = (b - a) / np.linalg.norm(b - a)
            angle = math.degrees(math.atan2(tangent[1], -tangent[2]))
            section = tuple(map(float, spec.stay_section))
            # Cut normal to the actual inclined beam, before the header.
            center = a + min(220.0, 0.4 * np.linalg.norm(b - a)) * tangent
            add(
                STAY,
                chord,
                section,
                zones["portal"],
                origin,
                ((-half, -hy, float(center[2])), (half, top, hz)),
                part["id"],
                stay_axis_mm=(tuple(map(float, a)), tuple(map(float, b))),
                stay_angle_deg=angle,
                stay_part=stay_part["id"],
                collar_or_haunch_thickness_mm=max(section[2], min(chord[2], 12.0)),
                **portal,
            )

    if dfm is not None or include_splice or (include_splice is None and not joints):
        if dfm is None:
            dfm = _audit_transport(spec).record()
        if dfm.get("engineering_release") is not False or not dfm.get("passed"):
            raise ValueError("a passed non-release DFM audit is required")
        lengths = tuple(map(float, dfm["segment_lengths_mm"]))
        stations = sorted(dfm["splice_stations"], key=lambda r: r["x_mm"])
        if not stations or len(stations) + 1 != len(lengths):
            raise ValueError("missing or inconsistent DFM segmentation")
        for i, station in enumerate(stations):
            if not np.allclose(
                [station["segment_left_mm"], station["segment_right_mm"]],
                lengths[i : i + 2],
                atol=1e-5,
                rtol=0,
            ) or (i and abs(station["x_mm"] - stations[i - 1]["x_mm"] - lengths[i]) > 1e-5):
                raise ValueError("DFM station and segment mismatch")
        for st in reversed(stations):
            x = float(st["x_mm"])
            if splice_x_mm is not None and abs(x - splice_x_mm) > 1e-6:
                continue
            try:
                part, origin = _chord_at(parts, x, 320.0, lower=True)
            except ValueError:
                continue
            zone = part["kind"].split()[0]
            chord = tuple(map(float, getattr(spec, zone)))
            if spec.registry()[zones[zone + "_truss"]].family != "steel":
                continue
            # L4 logistics end-plate and bolt stock. An eight-position pattern
            # and edge distances are explicit local design choices.
            t = max(6.0, chord[2])
            diameter = 24.0
            h, w = (d / 2 + 3.5 * diameter for d in chord[:2])
            add(
                SPLICE,
                chord,
                (2 * h, 2 * w, t),
                zones[zone + "_truss"],
                origin,
                ((-320.0, -h, -w), (320.0, h, w)),
                part["id"],
                flange_thickness_mm=t,
                bolt_diameter_mm=diameter,
                segment_lengths_mm=lengths,
            )
            break
        else:
            raise ValueError("no eligible steel chord at audited DFM stations")
    if not joints:
        raise ValueError("no eligible local joint")
    return tuple(joints)
