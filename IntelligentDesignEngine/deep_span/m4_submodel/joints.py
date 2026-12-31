"""Extract local joints from the very same R1 shop rows that drive the R2 assemblies.

Coordinates are relative to a physical chord station.  fea_axis is the analytical
axis, while end_planes and the plate polygons describe the trimmed stock.  The
logistics optimiser's suggested divisions are not physical flange locations.
"""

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
from .schema import FabricatedPlate, FabricatedTube, MaterialElasticProps, SubmodelJointSpec

# Screening assumptions, not procurement attributes or measured clamp forces.
DEFAULT_PRELOAD_N = 110_000.0
DEFAULT_WASHER_OD_MM = 37.0
CHORD_KINDS = ("root chord", "mid chord", "outer chord")
ROOT_PLATES = ("portal base plate", "portal diaphragm", "flange doubler", "cheek doubler")


def _p(values):
    return tuple(round(float(v), 9) for v in values)


def _same(a, b):
    return bool(np.allclose(a, b, atol=1e-6, rtol=0))


def _one(rows, label):
    selection = list(rows)
    if len(selection) != 1:
        raise ValueError(f"expected one R1 {label}, found {len(selection)}")
    return selection[0]


def _material(spec, grade):
    m = spec.registry()[grade]
    return MaterialElasticProps(
        grade, m.family, m.E_mpa, m.nu, m.rho_t_mm3, m.fy_mpa, m.allowable_mpa, m.haz_factor
    )


def _tube(p, origin, section):
    typ, polygon, _, voids = p["shape"]
    if typ != "prism" or len(polygon) != 4 or len(voids) != 1:
        raise ValueError("expected hollow R1 stock")
    exterior, interior = np.asarray(polygon), np.asarray(voids[0])
    edges = np.linalg.norm(exterior[1:3] - exterior[:2], axis=1)
    clear = np.linalg.norm(interior[1:3] - interior[:2], axis=1)
    if not _same(edges, section[:2]) or not _same((edges - clear) / 2, section[2]):
        raise ValueError(f"shop section differs from graph for {p['id']}")
    return FabricatedTube(
        part=p["id"], kind=p["kind"], section_mm=_p(section),
        axis_mm=tuple(_p(np.subtract(q, origin)) for q in p["fea_axis"]),
        height_direction=_p((exterior[1] - exterior[0]) / edges[0]),
        end_planes=tuple((_p(np.subtract(q, origin)), _p(n)) for q, n in p["end_planes"]),
        material=p["material"], mode=p.get("portal_stay_mode", ""),
    )


def _plate(p, origin):
    typ, base, travel = p["shape"][:3]
    if typ == "block":
        i = 1 if p["kind"] == "portal base plate" else 0
        u, v, d = np.roll(np.diag(travel), -i - 1, axis=0)
        a = np.asarray(base)
        vertices = (a, a + u, a + u + v, a + v)
    elif typ == "prism":
        vertices, d = base, travel
    else:
        raise ValueError("unexpected R1 plate shape")
    return FabricatedPlate(
        p["id"], p["kind"], tuple(_p(np.subtract(q, origin)) for q in vertices),
        _p(d), p["material"], p.get("flange_id", ""), p.get("flange_side", p.get("chord_face", 0)),
    )


def _portal(parts, spec, rail_x_mm, spatial):
    legs = [p for p in parts if p["kind"] == "portal leg" and p["fea_axis"][0][2] < 0]
    if rail_x_mm is not None:
        legs = [p for p in legs if _same(p["fea_axis"][0][0], rail_x_mm + spec.portal.offset)]
    # Prefer a full A-frame with both chord cuts well inside the same module.
    choices = []
    for leg in legs:
        x, y, z = leg["fea_axis"][0]
        for p in parts:
            if p["kind"] != "root chord" or p["chord_level"] != "upper":
                continue
            a, b = p["fea_axis"]
            if not (_same(a[1:], (y, z)) and _same(b[1:], (y, z)) and a[0] < x < b[0]):
                continue
            room = min(x - p["end_planes"][0][0][0], p["end_planes"][1][0][0] - x)
            choices.append((room, x, p, leg))
    if not choices:
        raise ValueError("no matching R1 portal leg and horizontal upper root chord")
    room, _, chord, leg = max(choices, key=lambda row: (min(1000., row[0]), -row[1]))
    origin = _p(leg["fea_axis"][0])
    x, _, z = origin
    plates = []
    for p in parts:
        if p["kind"] not in ROOT_PLATES:
            continue
        plate = _plate(p, origin)
        low, high = plate.bounds_mm
        cx, _, cz = (np.add(low, high) / 2)
        if abs(cx) <= spec.leg[0] / 2 + 1e-5 and abs(cz) < spec.root[1]:
            plates.append(plate)
    base = _one((q for q in plates if q.kind == "portal base plate"), "portal base plate")
    lower, upper = base.bounds_mm
    leg = _tube(leg, origin, spec.leg)
    if (not _same(lower[1], spec.root[0] / 2 + spec.doubler)
            or not _same(leg.end_planes[0][0][1], upper[1])
            or not _same(np.add(lower, upper)[[0, 2]], (0., 0.))):
        raise ValueError("unseated R1 portal base")
    for part in plates:
        a, b = part.bounds_mm
        if part.kind == "portal diaphragm":
            h, w, t = spec.root
            if (not _same(part.thickness_mm, spec.diaphragm)
                    or not _same(abs(a[0] + b[0]), spec.leg[0])
                    or not _same(np.subtract(b, a)[1:], (h - 2 * t, w - 2 * t))):
                raise ValueError("diaphragm does not fit the R1 cavity")
        if part.kind.endswith("doubler"):
            i = 1 if part.kind == "flange doubler" else 2
            outline = np.asarray(part.vertices_mm)
            if (not _same(b[i] - a[i], spec.doubler)
                    or not _same(np.diff(outline[:, 0])[[0, 2]], 3 * spec.doubler)):
                raise ValueError("R1 doubler taper mismatch")
    stays = ()
    if spatial:
        rows = [p for p in parts if p["kind"] == "portal stay"
                and _same(p["fea_axis"][0][2], z) and _same(p["fea_axis"][1][0], x)]
        stays = tuple(_tube(p, origin, spec.stay_section) for p in
                      sorted(rows, key=lambda row: (row["portal_stay_mode"] == "longitudinal_z",
                                                    row["fea_axis"][0][0])))
        if len(stays) != 3:
            raise ValueError("expected a symmetric transverse pair and one Z brace")
        left, right, longitudinal = stays
        if (not _same(np.asarray(left.axis_mm) * [-1, 1, 1], right.axis_mm)
                or left.axis_mm[0][0] >= 0 or not _same(left.axis_mm[1][0], 0)
                or not _same(np.asarray(left.axis_mm)[:, 2], 0)
                or not _same(longitudinal.end_planes[0][0][2], -spec.leg[1] / 2)):
            raise ValueError("asymmetric or misplaced R1 stay")
        for brace in (left, right):
            if (not _same(abs(brace.end_planes[1][0][0]), spec.leg[0] / 2)
                    or not _same(brace.end_planes[0][0][1], spec.root[0] / 2)):
                raise ValueError("stay does not land on leg and chord")
    return origin, float(room), _tube(chord, origin, spec.root), leg, tuple(plates), stays


def _splice(parts, spec, requested, station_id=None):
    level, side_z = "lower", -1
    if station_id is not None:
        if requested is not None:
            raise ValueError("choose a station ID or an X coordinate")
        selected = _one((p for p in parts if p["kind"] == "bolted splice flange"
                         and p["id"] == station_id and p["flange_side"] == -1), "factory flange")
        level = selected["cap_level"]
        side_z = np.sign(selected["shape"][1][2])
        requested = selected["flange_station_mm"]
    stock = [p for p in parts if p["kind"] == "bolted splice flange"
             and p["cap_level"] == level and p["shape"][1][2] * side_z > 0]
    positions = sorted({float(p["flange_station_mm"]) for p in stock})
    segments = tuple(map(float, np.diff(positions)))
    eligible = [q for q in stock if not q["tower_interface"]
                and (requested is None or _same(q["flange_station_mm"], requested))]
    if not eligible:
        raise ValueError("no internal R1 flange pair at the selected station")
    x = float(min(eligible, key=lambda q: abs(q["flange_station_mm"]))["flange_station_mm"])
    pair = [p for p in eligible if _same(p["flange_station_mm"], x)]
    if len(pair) != 2:
        raise ValueError("incomplete R1 flange pair")
    _, center, dims = pair[0]["shape"][:3]
    _, y, z = np.add(center, np.multiply(dims, .5))
    origin = (x, float(y), float(z))
    plates, tubes, holes = [], [], []
    t, h, w = _p(dims)
    for sign in (-1, 1):
        raw = _one((p for p in pair if p["flange_side"] == sign), "flange side")
        plate = _plate(raw, origin)
        if (not _same(plate.bounds_mm, ((min(0, sign * t), -h / 2, -w / 2), (max(0, sign * t), h / 2, w / 2)))
                or raw["thickness_mm"] != t or raw.get("joint") != "M20"):
            raise ValueError("inconsistent R1 flange pair")
        plates.append(plate)
        bores = sorted((round(float(yy - y), 7), round(float(zz - z), 7), float(2 * r))
                       for start, yy, zz, length, r in raw["bores"]
                       if start <= x - t and start + length >= x + t)
        if len(bores) != 4 or (holes and bores != holes):
            raise ValueError("unaligned R1 bores")
        holes = bores
        tube = _one((p for p in parts if p["kind"] in CHORD_KINDS
                     and p["chord_level"] == level
                     and _same(p["fea_axis"][int(sign < 0)], origin)), "receiving chord")
        chord = _tube(tube, origin, getattr(spec, tube["kind"].split()[0]))
        if not _same(chord.end_planes[int(sign < 0)][0][0], sign * t):
            raise ValueError("R1 chord is not seated on the flange back")
        tubes.append(chord)
        for p in parts:
            if p["kind"] != "flange rib" or p["flange_id"] != plate.part:
                continue
            rib = _plate(p, origin)
            root, tip, heel = np.asarray(rib.vertices_mm)
            delta = np.subtract(*chord.axis_mm[::-1])
            tangent = delta / np.linalg.norm(delta)
            if (not _same(tip - root, 75. * sign * tangent) or not _same(root[0], sign * t)
                    or not _same(root[[0, 2]], heel[[0, 2]]) or not _same(root[2], -5.)
                    or not _same(np.dot(root, chord.height_direction), rib.side * chord.section_mm[0] / 2)
                    or not 32 - 1e-6 <= rib.side * (heel[1] - root[1]) <= 45 + 1e-6):
                raise ValueError("unseated R1 triangular rib")
            plates.append(rib)
    shanks = []
    for dy, dz, diameter in holes:
        p = _one((p for p in parts if p["kind"] == "M20 shank"
                  and _same(p["shape"][1][1:], (y + dy, z + dz))
                  and p["shape"][1][0] < x - t and p["shape"][1][0] + p["shape"][2][0] > x + t),
                 "M20 shank")
        if p["shape"][3] != 10 or diameter != 22 or p["joint"] != "M20":
            raise ValueError("wrong M20 shank or clearance")
        shanks.append(p)
    if len({p["material"] for p in shanks}) != 1:
        raise ValueError("inconsistent shank materials")
    return dict(
        origin=origin, chords=tuple(tubes), plates=tuple(plates), branch=(h, w, t),
        bolt_material=shanks[0]["material"],
        segment_lengths_mm=segments, flange_thickness_mm=t,
        bore_diameter_mm=holes[0][2], bolt_diameter_mm=2. * shanks[0]["shape"][3],
        bolt_centers_mm=tuple((a, b) for a, b, _ in holes), bolt_parts=tuple(p["id"] for p in shanks),
    )


def extract_innovative_joints(
    spec: Level3Graph,
    *,
    dfm: Mapping[str, Any] | None = None,
    include_splice: bool | None = None,
    rail_x_mm: float | None = None,
    splice_x_mm: float | None = None,
    splice_station_id: str | None = None,
    parts=None,
    bolt_preload_n: float = DEFAULT_PRELOAD_N,
    washer_outer_diameter_mm: float = DEFAULT_WASHER_OD_MM,
) -> tuple[SubmodelJointSpec, ...]:
    """Return physical portal and/or internal splice joints, retaining any DFM flags.

    Use the prepared R2 shop for a custom bridge.  Suggested logistics stations
    never relocate a joint. Passing a failed DFM is allowed only for an explicit
    screening request.  It remains failed in the exported record.
    """
    if not isinstance(spec, Level3Graph):
        raise TypeError("extract_innovative_joints requires Level3Graph")
    cfg = validate_level3(spec)
    if dfm is not None and (dfm.get("engineering_release") is not False
                            or type(dfm.get("passed")) is not bool
                            or (not dfm["passed"] and include_splice is not True)):
        raise ValueError("explicit screening required for a non-passing DFM audit")
    if parts is None:
        parts = fabricate(spec)[1]["parts"]
    graph_sha = seal(stock_record(spec))
    joints = []
    index = {p["id"]: p for p in parts}
    if len(index) != len(parts):
        raise ValueError("duplicate R1 part")
    zones = dict(spec.zones)

    def add(kind, origin, chords, branch, plates, bounds, *, leg=None, stays=(), **extra):
        chord = chords[0].section_mm
        grade = leg.material if kind == STAY else chords[0].material
        selected = (*chords, *plates, *stays, *((leg,) if leg else ()))
        ids = sorted({p.part for p in selected} | set(extra.get("bolt_parts", ())))
        materials = tuple(_material(spec, g) for g in sorted({index[k]["material"] for k in ids}))
        thinner = min(branch[2], *(q.section_mm[2] for q in chords))
        joints.append(SubmodelJointSpec(
            design_id=spec.name, structural_graph_sha256=graph_sha, joint_kind=kind,
            joint_id=f"{spec.name}__{kind}", joint_origin_global_mm=origin,
            cut_plane_bounds_mm=tuple(map(_p, bounds)), chord_section_mm=chord,
            branch_section_mm=branch, secondary_thickness_mm=branch[2],
            plate_thickness_mm=chord[2], weld_leg_mm=round(min(thinner, max(3., .8 * thinner)), 4),
            mesh_size_mm=min(p.section_mm[2] for p in chords) / 5,
            material_grade=grade, material_props=_material(spec, grade), detail_materials=materials,
            zone_materials=tuple(sorted(zones.items())), chord_part=chords[0].part,
            portal_stay_mode=cfg["portal_stays"], chords=chords, plates=plates, leg=leg, stays=stays,
            fabrication_sha256=seal([index[k] for k in ids]),
            dfm_screen_passed=None if dfm is None else dfm["passed"], engineering_release=False, **extra,
        ))

    root = cfg["framing_mode"] in ("fish_belly", "haunched_root") and cfg["root_depth_delta_mm"] > 0
    spatial = cfg["portal_stays"] == "spatial_xz"
    if root or spatial:
        origin, room, chord, leg, plates, stays = _portal(parts, spec, rail_x_mm, spatial)
        h, w, t = chord.section_mm
        common = dict(origin=origin, chords=(chord,), leg=leg, plates=plates, leg_section_mm=leg.section_mm,
                      leg_part=leg.part, haunch_depth_delta_mm=float(cfg["root_depth_delta_mm"]),
                      diaphragm_thickness_mm=float(spec.diaphragm), doubler_thickness_mm=float(spec.doubler))
        pad = spec.doubler
        if root:
            half = min(max(340., 2 * h, max(p.bounds_mm[1][0] for p in plates) + 6 * t), room - 20.)
            # A short root-only cut below the first brace seat. The full spatial
            # model separately resolves the upper leg, brace seats and base.
            top = leg.end_planes[0][0][1] + max(3 * leg.section_mm[2], 26.)
            add(ROOT, branch=leg.section_mm,
                bounds=((-half, -h / 2, -w / 2 - pad), (half, top, w / 2 + pad)), **common)
        if spatial:
            stay = stays[-1]
            a, b = np.asarray(stay.axis_mm)
            rise = stays[0].axis_mm[1][1]
            reach = abs(stays[0].axis_mm[0][0])
            half = min(room - 20, reach + max(100., 12 * t))
            # Cut the longitudinal brace normal to its real centreline.
            center = a + .62 * (b - a)
            top = leg.end_planes[1][0][1] - 20
            if half < reach + 20 or top <= rise:
                raise ValueError("insufficient room for the physical stay cuts")
            add(STAY, stays=stays, branch=stay.section_mm, bounds=((-half, -h/2, center[2]), (half, top, w/2+pad)),
                stay_axis_mm=stay.axis_mm, stay_part=stay.part,
                stay_angle_deg=math.degrees(math.atan2(b[1] - a[1], a[2] - b[2])), **common)

    if (include_splice or dfm is not None or splice_x_mm is not None or splice_station_id is not None
            or (include_splice is None and not joints)):
        detail = _splice(parts, spec, splice_x_mm, splice_station_id)
        h, w, _ = detail["branch"]
        if any(spec.registry()[q.material].family != "steel" for q in detail["chords"]):
            raise ValueError("requires two steel splice chords")
        # Keep cuts between the rib tips and the nearest R1 end-frame web.
        half = 180.
        add(SPLICE, bounds=((-half, -h / 2, -w / 2), (half, h / 2, w / 2)),
            bolt_preload_n=bolt_preload_n, washer_outer_diameter_mm=washer_outer_diameter_mm, **detail)
    if not joints:
        raise ValueError("no eligible local joint")
    return tuple(joints)
