"""Extract proof loads and actual flange data from the recomputed offline frame.

The delivery checker consumes only the resulting JSON. This adapter uses the
same mesh, offsets, elastic supports and member end operators as M2.
"""
from __future__ import annotations

import numpy as np
from scipy.sparse import diags
from scipy.sparse.linalg import splu

from ..elevation_v1 import mechanistic_diagnosis as md
from ..l4_delivery.factory_checks import _floor, _num, proof_loads
from ..m1_physics import graph_dsl as dsl


def measured_dimensions(items, norm_gates=None):
    """Measure the assembled part envelopes. No design defaults or CAD session required."""
    boxes = {}
    for part in items:
        kind = part["kind"]
        if kind in ("knee", "toe board", "waist rail", "ladder rung", "landing rail", "P16 rail",
                    "landing toe", "P16 toe", "landing grate edge", "P16 grate edge"):
            boxes.setdefault(kind, []).append(dsl.bounds(part))
    result = {}
    widths = {}
    for kind in ("knee", "toe board", "waist rail"):
        rows = boxes.get(kind, ())
        plus = [lo[2] for lo, hi in rows if lo[2] > 0]
        minus = [hi[2] for lo, hi in rows if hi[2] < 0]
        if plus and minus:
            widths[kind] = float(min(plus) - max(minus))
    if widths:
        result.update(width_sections_mm=widths, clear_width_min_mm=min(widths.values()),
                      clear_width_max_mm=max(widths.values()))

    heights, toe_heights, gaps = [], [], []
    for end in (-1, 1):
        for family in ("landing", "P16"):
            def stations(suffix):
                return [(lo, hi) for lo, hi in boxes.get(family + suffix, ()) if end*(lo[0]+hi[0]) > 0]
            edges = stations(" grate edge")
            if not edges:
                continue
            floor = max(hi[1] for lo, hi in edges)
            for side in (-1, 1):
                rails = sorted((lo[1], hi[1]) for lo, hi in stations(" rail") if side*(lo[2]+hi[2]) > 0)
                toes = [hi[1] for lo, hi in stations(" toe") if side*lo[2] > 0 and side*hi[2] > 0]
                if rails and toes:
                    heights.append(rails[-1][1] - floor)
                    toe_heights.append(min(toes) - floor)
                    tops = [min(toes)] + [hi for lo, hi in rails[:-1]]
                    gaps.extend(lo - top for (lo, hi), top in zip(rails, tops))
    if heights:
        result.update(guard_height_mm=float(min(heights)), kickplate_height_mm=float(min(toe_heights)),
                      guard_gap_mm=float(max(gaps)), platform_sides=len(heights))

    # The ladder is transverse. Keep pitch ranges separate from the stair going.
    pitches, spans = [], []
    for end in (-1, 1):
        rungs = [(lo, hi) for lo, hi in boxes.get("ladder rung", ()) if end*(lo[0]+hi[0]) > 0]
        spans.extend(hi[2]-lo[2] for lo, hi in rungs)
        pitches.extend(np.diff(sorted((lo[1]+hi[1])/2 for lo, hi in rungs)))
    if pitches:
        result.update(ladder_rung_pitch_min_mm=float(min(pitches)), ladder_rung_pitch_max_mm=float(max(pitches)))
    if spans:
        result.update(ladder_width_min_mm=float(min(spans)), ladder_width_max_mm=float(max(spans)))
    if norm_gates:
        # The signed IR covers the stair noses, gates and returns as well as
        # platform sides. Keep the old clear opening separate from axis spacing.
        for field, key in (("min_guard_height_mm", "guard_height_mm"),
                           ("min_kickplate_mm", "kickplate_height_mm"),
                           ("min_entrance_kickplate_mm", "entrance_kickplate_height_mm"),
                           ("minimum_stair_guard_mm", "minimum_stair_guard_mm"),
                           ("guards_checked", "guards_checked")):
            if norm_gates.get(field) is not None:
                result[key] = norm_gates[field]
        if norm_gates.get("max_midrail_gap_mm") is not None:
            result["platform_clear_gap_mm"] = result.get("guard_gap_mm")
            result["guard_gap_mm"] = norm_gates["max_midrail_gap_mm"]
        ladders = norm_gates.get("ladders", ())
        if ladders:
            result["ladder_count"] = len(ladders)
            result["max_ladder_climb_mm"] = max(row["climb_mm"] for row in ladders)
            result["cage_count"] = sum(row.get("cage_diameter_mm") is not None for row in ladders)
            for field, key in (("width_mm", "ladder_width"), ("rung_pitch_mm", "ladder_rung_pitch"),
                               ("cage_start_mm", "cage_start_height"), ("cage_diameter_mm", "cage_diameter")):
                values = [row[field] for row in ladders if row.get(field) is not None]
                for end, op in (("min", min), ("max", max)):
                    name = f"{key}_{end}_mm"
                    if values:
                        result[name] = op([result[name], *values] if name in result else values)
    return result


def _deck(g, dofs, transform, size):
    """Unit vertical point loads and tributary-width fractions along the floor."""
    joists = sorted((e["i"]-1, e["j"]-1) for e in g["beams"] if e["kind"] == "floor joist")
    joists.sort(key=lambda p: g["nodes"][p[0], 0])
    x = np.array([g["nodes"][i, 0] for i, j in joists])
    if len(x) < 2 or np.any(np.diff(x) <= 0):
        raise ValueError("missing ordered floor joists for proof loads")
    widths = np.diff(np.r_[x[0], (x[1:]+x[:-1])/2, x[-1]])
    ids = [i for pair in joists for i in pair]
    positions = sorted(set(ids).union(*md.platform(g)))
    forces = np.zeros((size, len(positions)))
    for col, node in enumerate(positions):
        np.add.at(forces[:, col], dofs[node], -1000 * transform[node, 1])
    fractions = np.repeat(widths / (2 * widths.sum()), 2)
    uniform = forces[:, [positions.index(i) for i in ids]] @ fractions
    return forces, uniform, [f"N{i+1}" for i in positions]


def _end_actions(g, stress, displacement, transform, dofs):
    """Recover bending, transverse shear by equilibrium and elastic twist per member."""
    units, shear_area, torsion = [], [], []
    for e in g["beams"]:
        s = e["section"]
        area, iy, iz, jt = md.section(s)
        w, h = s[1:3]
        ay = az = .5 * area
        if s[0] == "I":
            h, t = s[3:5]
            ay, az = 2*w*t, (h-2*t)*t
            inv_wt = t / jt
        elif s[0] == "CTUBE":
            w = h = 2*s[2]
            inv_wt = s[2] / jt
        elif s[0] == "RECT":
            inv_wt = min(w, h) / jt
        else:
            t = min(s[3:7])
            inv_wt = 1 / (2 * (w-t) * (h-t) * t)
        units.append([area, 2*iy/h, 2*iz/w])
        shear_area.append([ay, az])
        torsion.append(e["G_mpa"] * jt * inv_wt)
    resultants = stress * np.array(units)[:, None, :, None]
    i, j = np.array([(e["i"]-1, e["j"]-1) for e in g["beams"]]).T
    axis = g["nodes"][j] - g["nodes"][i]
    length = np.linalg.norm(axis, axis=1)
    shear = resultants[:, :, [2, 1]].sum(axis=1) / length[:, None, None]
    rotations = (transform @ displacement[dofs])[:, 3:]
    twist = np.einsum("ej,ejc->ec", axis, rotations[j] - rotations[i]) / length[:, None]**2
    tau = np.linalg.norm(shear / np.array(shear_area)[:, :, None], axis=1) + abs(twist) * np.array(torsion)[:, None]
    normal = abs(stress).sum(axis=2).max(axis=1)
    equivalent = np.hypot(normal, np.sqrt(3.) * tau)
    return equivalent, resultants, twist


def _flange_actions(g, member, end, forces, twist):
    """Resolve the six local end resultants on the physical flange (global normal X)."""
    beam = g["beams"][member]
    axis = g["nodes"][beam["j"]-1] - g["nodes"][beam["i"]-1]
    length = np.linalg.norm(axis)
    x = axis / length
    y = np.cross(beam["z"], x)
    y /= np.linalg.norm(y)
    transform = np.column_stack((x, y, np.cross(x, y)))
    n, my, mz = forces[member, end]
    # End moments of the unloaded span balance the two opposite end shears.
    vy = forces[member, :, 2].sum(axis=0) / length
    vz = -forces[member, :, 1].sum(axis=0) / length
    torque = beam["G_mpa"] * md.section(beam["section"])[3] * twist[member]
    sign = 1 if end == 0 else -1
    fx, fy, fz = transform @ np.stack((n, sign*vy, sign*vz))
    mx, my, mz = transform @ np.stack((-sign*torque, my, mz))
    return np.stack((abs(fx)/1000, np.hypot(fy, fz)/1000, abs(my)/1e6, abs(mz)/1e6, abs(mx)/1e6))


def _connections(g, items, forces, twist, labels):
    """Conservatively envelope both chord ends over service and proof loads."""
    parts = {p["id"]: p for p in items}
    bolts, welds = [], []
    for joint in g.get("splices", ()):
        plate = parts[joint["strips"][0]["plate"]]
        _, y, z = joint["xyz_mm"]
        holes = [[b[2] - z, b[1] - y] for b in plate["bores"]]
        t, h, w = plate["shape"][2]
        a, b = joint["elements"]
        actions = np.maximum(_flange_actions(g, a, 1, forces, twist),
                             _flange_actions(g, b, 0, forces, twist))
        axial, v, my, mz, mx = actions.max(axis=1)
        controls = dict(zip(("axial", "shear", "my", "mz", "torsion"),
                            (labels[i] for i in actions.argmax(axis=1))))
        bolts.append(dict(station_id=plate["id"], flange_dims_mm=[h, w, t], bolt_positions_mm=holes,
                          bolt_spec=plate["joint"], hole_diameter_mm=2*plate["bores"][0][4],
                          prying_lever_mm=max(r["reach_mm"] for r in joint["strips"]),
                          moment_knm=mz, secondary_moment_knm=my, torsion_knm=mx,
                          axial_kn=axial, shear_kn=v, controlling_cases=controls, states=len(labels)))
        # No actual weld callout is stored in the baseline IR. Report the
        # required size and forces, never invent an executed weld or an NDT pass.
        welds.append(dict(station_id=plate["id"], base_thickness_mm=t, tension_kn=axial, shear_kn=v))
    return bolts, welds


def _responses(K, solver, boundary, supports, loads, spring, delta):
    """Spring bases move by delta. With rigid supports prescribe displacement directly."""
    displacement = np.zeros_like(loads)
    rhs = loads.copy()
    if spring:
        rhs[supports] += delta * spring
    else:
        displacement[supports] = delta
        rhs -= K @ displacement
    displacement[boundary] = solver.solve(rhs[boundary])
    seats = (K[supports] @ displacement - loads[supports]) / 1000
    return displacement, seats


def _weld_schedule(model, supplied):
    """Apply a common detail or per-station details without replacing the load envelope."""
    if "weld" in supplied:
        detail = supplied["weld"]
        requested = [detail] if "station_id" in detail or not model else [
            dict(detail, station_id=row["station_id"]) for row in model]
    else:
        requested = supplied.get("welds", ())
    stations = {row["station_id"]: row for row in model}
    seen, extra = set(), []
    for detail in requested:
        key = detail.get("station_id")
        if key not in stations:
            extra.append(detail)
            continue
        if key in seen:
            raise ValueError("duplicate weld station: " + str(key))
        seen.add(key)
        original = stations[key]
        row = dict(detail, station_id=key)
        for field, aliases in (("base_thickness_mm", ("plate_thickness_mm", "parent_thickness_mm")),
                               ("tension_kn", ("normal_kn", "axial_kn", "weld_tension_kn")),
                               ("shear_kn", ("weld_shear_kn",))):
            value = _num(detail, field, *aliases, default=0., signed=field != "base_thickness_mm")
            row[field] = max(abs(value), abs(original[field]))
        stations[key] = row
    return [*stations.values(), *extra]


def extract_proof_inputs(spec, data, contract, extra=None, *, reaction_gate=None):
    """Sweep floor/landing point loads at three settlements with independently factored gravity."""
    from .contracts import _to_plain, require_research_only
    require_research_only(extra)
    _, _, items, g, _ = data
    supplied = dict(extra or {})
    allowed = {"point_load_kn", "distributed_load_kn", "dynamic_coefficient", "dynamic_cycles", "hold_minutes",
               "residual_deformation_mm", "no_residual_deformation", "weld", "welds", "hanger",
               "bolt_group", "bolt_groups", "submodel_prying_evidence"}
    if set(supplied) - allowed or any(k in supplied and k+"s" in supplied for k in ("weld", "bolt_group")):
        raise ValueError("unsupported or duplicate factory_inputs")
    limits = contract["governing_limits"]
    impact = float(g["info"]["D"]["impact"])
    loads = proof_loads(dict(mass_kg=float(g["kg"]), rated_capacity_kn=spec.rated_capacity_kn,
                             **{"dynamic_coefficient": impact, **supplied}), limits)
    if not loads["distributed_load_kn"] or not loads["point_load_kn"]:
        raise ValueError("proof loads must be positive")
    if loads["dynamic_coefficient"] < round(impact, 10):
        raise ValueError("dynamic_coefficient below model travel impact")
    registry = spec.registry()
    frame = dsl.h.bind(md.frame, REG=registry)
    K, _, F, free, ix, S, supports, R, dofs = frame(g)
    springs = np.zeros(len(F))
    springs[supports] = g["spring"]
    Kspr = K + diags(springs)
    if g["spring"]:
        free = np.union1d(free, supports)
    points, uniform, positions = _deck(g, dofs, R, len(F))
    known = list(g["cases"])
    dead = F[:, known.index("D")] / impact
    # Retain the eccentric 200 x 200 panel load in addition to the nodal sweep.
    if "PATCH" in known:
        info = g["info"]["PATCH"]
        patch = (F[:, known.index("PATCH")] / info["impact"] - dead) / info["live_kn"]
        points = np.column_stack((points, patch))
        positions.append("PATCH")
    live = loads["point_load_kn"] * points + loads["distributed_load_kn"] * uniform[:, None]
    settlement = np.repeat((-1.)**np.arange(len(supports)//2), 2)[:, None]
    offsets = (0., g["settlement"], -g["settlement"]) if g["settlement"] else (0.,)
    groups, labels, reactions, proof = [], [], [], {}
    operating, service_labels, service_seats = [], [], {}
    for name, multiplier, phi in (("dynamic", 1.25, loads["dynamic_coefficient"]), ("static", 1.5, 1.)):
        factor = _floor(limits, name + "_load_factor", multiplier)
        gravity = phi * (dead[:, None] + factor * live)
        total = phi * (loads["dead_load_kn"] + factor*(loads["point_load_kn"] + loads["distributed_load_kn"]))
        start = len(labels)
        boundary = free if name == "dynamic" else np.setdiff1d(free, dofs[np.array(g["supports"])-1, 2])
        solver = splu(Kspr[boundary][:, boundary].tocsc())
        state = "walking" if name == "dynamic" else "braking"
        columns = [i for i, key in enumerate(known) if g["info"][key]["boundary"] == state]
        for delta in offsets:
            displacement, seats = _responses(K, solver, boundary, supports, gravity, g["spring"], delta * settlement)
            if not np.allclose(seats.sum(axis=0), total, atol=1e-5, rtol=1e-8):
                raise ValueError("proof load vertical equilibrium mismatch")
            groups.append(displacement)
            for node, row in zip(positions, seats.T):
                label = f"{name}/{delta:g}/{node}"
                labels.append(label)
                reactions.append(dict(label=label, seat_kn=row.tolist()))
            if columns:
                u, service = _responses(K, solver, boundary, supports, F[:, columns], g["spring"], delta * settlement)
                operating.append(u)
                for col, row in zip(columns, service.T):
                    label = f"{delta:g}/{known[col]}"
                    service_labels.append(label)
                    service_seats[label] = row
        proof[name] = dict(factor=factor, total_load_kn=total, start=start, states=len(labels)-start,
                           point_positions=len(positions))
    if reaction_gate is not None:
        expected = {row["label"]: row["seat_kn"] for row in reaction_gate["cases"]}
        if (set(expected) != set(service_seats) or any(
                not np.allclose(expected[k], service_seats[k], atol=1e-6, rtol=1e-8) for k in expected)):
            raise ValueError("service reactions disagree with sealed reaction gate")
    displacement = np.hstack(groups + operating)
    stress = np.einsum("easj,ejc->easc", S, displacement[ix], optimize=True)
    equivalent, forces, twist = _end_actions(g, stress, displacement, R, dofs)
    for name, row in proof.items():
        start = row.pop("start")
        values = equivalent[:, start:start+row["states"]]
        member, state = np.unravel_index(values.argmax(), values.shape)
        row.update(max_stress_mpa=float(values.max()), critical_member=g["beams"][member]["part"],
                   critical_case=labels[start+state],
                   allowable_mpa=min(float(e["limit"]) for e in g["beams"]),
                   yield_mpa=min(float(registry[e["grade"]].fy_mpa) for e in g["beams"]))
    bolts, welds = _connections(g, items, forces, twist, labels + service_labels)
    # Supplemental checks cannot delete the actual hole layout from the review.
    bolts.extend(supplied.pop("bolt_groups", []))
    if "bolt_group" in supplied:
        bolts.append(supplied.pop("bolt_group"))
    if bolts:
        supplied["bolt_groups"] = bolts
    if welds or "weld" in supplied or "welds" in supplied:
        supplied["welds"] = _weld_schedule(welds, supplied)
        supplied.pop("weld", None)
    parking = [v for v in g["info"].values() if v["kind"] == "LC5"]
    wind = max(abs(v["wind_n"]) for v in parking)
    area = max(v["area_m2"] * v["drag"] for v in parking)
    return _to_plain(dict(**loads, proof_envelope=proof, proof_reactions=reactions,
                          park_wind_force_kn=wind/1000, effective_wind_area_m2=area,
                          service_states_checked=len(service_labels), engineering_release=False) | supplied)
