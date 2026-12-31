"""Independent native shell checks. Mixed contact/beam records never enter stress averages."""

from __future__ import annotations

import numpy as np

from .shell_geometry import TOE_FRACTIONS


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _indices(numbers, requested):
    numbers = np.asarray(numbers)
    order = np.argsort(numbers)
    pos = np.searchsorted(numbers[order], requested)
    _check(np.all(pos < len(order)), "unknown result ID")
    indices = order[pos]
    _check(np.array_equal(numbers[indices], requested), "unmatched RST connectivity")
    return indices


def shell_field(result, number, model):
    numbers, field = result.nodal_solution(number)
    ids = _indices(numbers, np.arange(1, len(model.nodes) + 1))
    field = field[ids, :6]
    _check(field.shape == (len(model.nodes), 6) and np.isfinite(field).all(), "missing shell DOF")
    return field


def shell_inventory(mesh, model):
    """Compare coordinates, node order, winding and section on *every* structural quad."""
    ids = _indices(mesh.nnum, np.arange(1, len(model.nodes) + 1))
    _check(np.allclose(mesh.nodes[ids], model.nodes, atol=1e-6, rtol=0), "wrong shell nodes")
    order = _indices(mesh.enum, np.arange(1, model.element_count + 1))
    _check(np.all(mesh.etype[order] == 181) and (mesh.etype == 181).sum() == len(order), "shell count")
    conn = np.array([mesh.elem[i][10:14] for i in order])
    _check(np.array_equal(conn, model.connectivity + 1), "RST shell winding or connectivity mismatch")
    for (_, section), sl in model.groups.items():
        _check(np.all(mesh.section[order[sl]] == model.sections.index(section)+1), "RST shell section mismatch")
    xyz = mesh.nodes[ids][conn - 1]
    edges = np.roll(xyz, -1, axis=1) - xyz
    oriented = np.einsum("nki,ni->nk", np.cross(edges, np.roll(edges, -1, axis=1)), model.outward)
    _check(np.min(oriented) > 0, "inverted RST shell")
    lengths = np.linalg.norm(edges, axis=2)
    return dict(outward_quads=len(conn), min_edge_mm=float(lengths.min()), max_edge_mm=float(lengths.max()),
                max_edge_ratio=float((lengths.max(1) / lengths.min(1)).max()))


def bolt_inventory(mesh, model):
    """Check each split beam, its duplicated cut node and unique pretension control node."""
    if not model.bolts:
        _check(set(mesh.etype) == {181}, "unexpected non-shell element")
        return {}
    _check(set(mesh.etype) == {181, 188, 179, 170, 174}, "missing or unrecognised fastener element type")
    beams = [e for e, k in zip(mesh.elem, mesh.etype) if k == 188]
    prets = [e for e, k in zip(mesh.elem, mesh.etype) if k == 179]
    _check(len(prets) == 4 and len(beams) == 8, "expected four pretension cuts and eight beam halves")
    coords = {n: xyz for n, xyz in zip(mesh.nnum, mesh.nodes)}
    controls = set()
    t = model.spec.flange_thickness_mm
    for i, (y, z) in enumerate(model.bolts, 1):
        pair = [e for e in beams if all(np.allclose(coords[k][1:], (y, z), atol=1e-6, rtol=0)
                                         for k in e[10:12])]
        _check(len(pair) == 2, "misplaced M20 shank")
        endpoints = [k for e in pair for k in e[10:12]]
        _check(len(set(endpoints)) == 4 and np.allclose(sorted(coords[k][0] for k in endpoints),
                                                     [-t, 0., 0., t]), "unsplit or misplaced pretension cut")
        cut = {k for k in endpoints if abs(coords[k][0]) < 1e-6}
        p = [e for e in prets if set(e[10:12]) == cut]
        _check(len(p) == 1 and p[0][3] == 100 + i, "wrong PRETS179 section")
        controls.add(int(p[0][12]))
        for side, real, sign in (("L", 10 + i, -1), ("R", 20 + i, 1)):
            pilot = [e[10] for e, k in zip(mesh.elem, mesh.etype) if k == 170 and e[2] == real]
            _check(len(pilot) == 1 and pilot[0] in endpoints and abs(coords[pilot[0]][0] - sign * t) < 1e-6,
                   "washer pilot mismatch")
            ring = [e[10:14] for e, k in zip(mesh.elem, mesh.etype) if k == 174 and e[2] == real]
            _check(len(ring) == len(model.face_elements(f"W_{side}{i}"))
                   and np.array_equal(np.unique(ring), model.face_indices(f"W_{side}{i}") + 1),
                   "washer annulus mismatch")
    _check(len(controls) == 4, "shared pretension control")
    for side, etype in (("L", 170), ("R", 174)):
        face = [e[10:14] for e, k in zip(mesh.elem, mesh.etype) if e[2] == 1 and k == etype]
        indices = np.concatenate([model.face_elements(f) for f in model.faces
                                  if f == f"FL_{side}" or f.startswith(f"W_{side}")])
        _check(len(face) == len(indices) and np.array_equal(np.unique(face), np.unique(model.connectivity[indices])+1),
               "incomplete flange contact face")
        points = mesh.nodes[_indices(mesh.nnum, np.asarray(face))]
        nx = np.cross(points[:, 1] - points[:, 0], points[:, 3] - points[:, 0])[:, 0]
        _check(np.all(nx > 0 if side == "L" else nx < 0), "outward-facing flange contact")
    return dict(bolt_groups=4, pretension_nodes=sorted(controls), washer_surfaces=8)


def clamp_readback(result, number, model):
    """Check BEAM188 axial loads and CONTA174 corner outputs on the flange pair only.

    Separate the MPC washer patches by real-constant set. The two components
    of accumulated sliding are read from the same detection point.
    """
    mesh = result.mesh
    contacts = [e[8] for e, k in zip(mesh.elem, mesh.etype) if k == 174 and e[2] == 1]
    _check(model.bolts and contacts, "missing flange contact records")
    beams = [e for e, k in zip(mesh.elem, mesh.etype) if k == 188]
    xyz = dict(zip(mesh.nnum, mesh.nodes))
    head_ids = []
    for y, z in model.bolts:
        pair = [e[8] for e in beams if np.allclose(xyz[e[10]][1:], (y, z), atol=1e-6, rtol=0)]
        _check(len(pair) == 2, "missing beam half")
        head_ids.append(min(pair))

    def extract(kind, ids, start, end, *, status=None):
        numbers, records = tables[kind]
        rows = [records[i] for i in _indices(numbers, ids)]
        if status is not None:
            _check(any(v is not None for v in rows), "missing clamp " + kind)
            out = []
            for v, st in zip(rows, status, strict=True):
                if v is None:
                    # ANSYS v180 omits EMS records on open (STAT <= 1) contact elements.
                    _check(np.all(st <= 1.5), "missing active clamp " + kind)
                    out.append(np.zeros(end - start, dtype=float))
                else:
                    _check(len(v) >= end, "missing clamp " + kind)
                    out.append(np.asarray(v[start:end], dtype=float))
            values = np.asarray(out, dtype=float)
        else:
            _check(all(v is not None and len(v) >= end for v in rows), "missing clamp " + kind)
            values = np.array([v[start:end] for v in rows], dtype=float)
        _check(np.isfinite(values).all(), "nonfinite clamp field")
        return values

    tables = {kind: result.element_solution_data(number, kind)[:2] for kind in ("EMS", "EMN")}
    axial = extract("EMS", head_ids, 0, 1).ravel()
    status = extract("EMN", contacts, 0, 4)
    pressure = extract("EMS", contacts, 0, 4, status=status)
    penetration = extract("EMN", contacts, 8, 12)
    slip = extract("EMN", contacts, 16, 24)
    return dict(
        max_pressure_mpa=float(pressure.max(initial=0)),
        max_penetration_mm=float(penetration.max(initial=0)),
        max_reported_gap_mm=float(-penetration.min(initial=0)),
        max_reported_slide_mm=float(np.hypot(slip[:, :4], slip[:, 4:]).max()),
        axial_n=axial.tolist(), engineering_release=False,
    )


def compare_clamp(records, parsed):
    """Reconcile the entire load path, including the force-controlled first step."""
    expected = [] if parsed["preload"] is None else [
        parsed["preload"], *(step["bolt_response"] for step in parsed["steps"])
    ]
    _check(len(records) == len(expected), "missing preload or unexpected bolt data")
    for record, state in zip(records, expected, strict=True):
        for name, tol in (("max_pressure_mpa", 1e-4), ("max_penetration_mm", 1e-6),
                          ("max_reported_gap_mm", 1e-6), ("axial_n", .01)):
            _check(np.allclose(record[name], state[name], atol=tol, rtol=1e-7),
                   "RST clamp response mismatch " + name)
        slip = record["max_reported_slide_mm"]
        _check(np.isfinite(slip) and slip >= 0 and record["engineering_release"] is False,
               "invalid tangential slip record")


def pretension_controls(result):
    """Read each PRETS179 node in bolt section order, independently of BEAM188 EMS."""
    controls = sorted((int(e[3]), int(e[12])) for e, kind in zip(result.mesh.elem, result.mesh.etype)
                      if kind == 179)
    _check([s for s, _ in controls] == [101, 102, 103, 104], "unexpected pretension sections")
    nodes = [n for _, n in controls]
    lengths, reactions = [], []
    for number in range(3):
        ids, field = result.nodal_solution(number)
        lengths.append(field[_indices(ids, nodes), 0].tolist())
        values, ids, dofs = result.nodal_reaction_forces(number)
        selected = (dofs == 1) & np.isin(ids, nodes)
        _check(int(selected.sum()) == (4 if number else 0), "unexpected PRETS179 control restraints")
        if number:
            reactions.append(values[selected][_indices(ids[selected], nodes)].tolist())
    return dict(control_nodes=nodes, extensions_mm=lengths, locked_reactions_n=reactions,
                engineering_release=False)


def compare_pretension_controls(history, binary, clamp):
    """Step 1 is force-controlled. Steps 2/3 retain that extension and report control reactions."""
    lengths = np.asarray(history["extensions_mm"], dtype=float)
    reactions = np.asarray(history["locked_reactions_n"], dtype=float)
    _check(history["engineering_release"] is False and len(set(history["control_nodes"])) == 4
           and sorted(history["control_nodes"]) == binary["pretension_nodes"] and len(clamp) == 3
           and lengths.shape == (3, 4) and reactions.shape == (2, 4) and np.all(lengths > 0),
           "incomplete PRETS179 controls")
    drift = float(np.max(np.abs(lengths[1:] - lengths[0])))
    delta = float(np.max(np.abs(reactions - np.array([state["axial_n"] for state in clamp[1:]]))))
    _check(drift <= 1e-9 and delta <= .01, "PRETS179 extension or axial reaction mismatch")
    return dict(max_lock_drift_mm=drift, max_beam188_difference_n=delta,
                history=history, engineering_release=False)


def _reactions(result, number, model, field):
    values, numbers, dofs = result.nodal_reaction_forces(number)
    _check(list(result.result_dof(number))[:6] == ["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"],
           "unexpected reaction DOFs")
    rf = np.full((len(model.nodes), 6), np.nan)
    mask = numbers <= len(model.nodes)
    _check(np.all((dofs[mask] >= 1) & (dofs[mask] <= 6)) and np.all(numbers[mask] > 0),
           "invalid reaction components")
    rf[numbers[mask] - 1, dofs[mask] - 1] = values[mask]
    if model.bolts:
        pret = {e[12] for e, k in zip(result.mesh.elem, result.mesh.etype) if k == 179}
        extra = ~mask & (values != 0.0)
        _check(set(numbers[extra]).issubset(pret) and np.all(dofs[extra] == 1), "unexpected extra restraint")
    else:
        _check(mask.all(), "extra constraints")
    xyz = model.nodes
    reactions = {}
    for name, indices in model.cut_nodes.items():
        r = rf[indices]
        _check(len(r) and np.isfinite(r).all(), "incomplete reaction set")
        moment = r[:, 3:] + np.cross(xyz[indices], r[:, :3])
        reactions[name] = dict(count=len(r), force_n=r[:, :3].sum(0).tolist(),
                               moment_nmm=moment.sum(0).tolist())
    _check(mask.sum() == 6 * sum(c["count"] for c in reactions.values()), "extra or repeated constraints")
    return reactions


def _corner_axes(result, number, ids):
    """v180 Programmer's Reference, results file EUL record, SHELL181.

    Section input with KEYOPT(8)=2 writes four THXY, THYZ, THZX triples
    and one angle per layer. All sections here have a single unrotated
    layer. The reader returns None for an omitted identity rotation.
    """
    from scipy.spatial.transform import Rotation

    enum, angles, _ = result.element_solution_data(number, "EUL")
    order = _indices(enum, ids)
    rotations = np.zeros((len(ids), 13))
    for i, index in enumerate(order):
        values = angles[index]
        if values is not None:
            _check(np.shape(values) == (13,), "invalid SHELL181 EUL record")
            rotations[i] = values
    _check(np.isfinite(rotations).all() and not np.any(rotations[:, 12]),
           "nonfinite shell rotation or unexpected layer angle")
    triples = rotations[:, :12].reshape(-1, 3)
    return Rotation.from_euler("ZXY", triples, degrees=True).as_matrix().reshape(-1, 4, 3, 3)


def _tensors(result, number, model):
    """Transform one-layer KEYOPT(8)=2 BOT/TOP/MID ENS before averaging.

    For a large-deflection solution use the solver's result-set element Euler
    angles. Ignoring the co-rotation can change the signed weld range.
    """
    enum, values, _ = result.element_solution_data(number, "ENS")
    ids = np.arange(1, model.element_count + 1)
    raw = np.asarray([values[i] for i in _indices(enum, ids)])
    _check(raw.shape == (model.element_count, 72) and np.isfinite(raw).all(), "invalid layered ENS")
    axes = _corner_axes(result, number, ids)
    components = raw.reshape(-1, 3, 4, 6)
    for layer, face in enumerate(("BOT", "TOP")):
        local = components[:, layer][:, :, [[0, 3, 5], [3, 1, 4], [5, 4, 2]]]
        yield face, axes @ local @ axes.swapaxes(2, 3)


def _invariants(tensor):
    principal = np.linalg.eigvalsh(tensor)
    vm = np.linalg.norm(principal - np.roll(principal, 1, axis=-1), axis=-1) / np.sqrt(2.)
    return principal, vm


def read_set(result, number, model, field=None):
    if field is None:
        field = shell_field(result, number, model)
    corners = model.connectivity
    counts = np.bincount(corners.ravel(), minlength=len(model.nodes))
    _check(np.all(counts > 0), "unconnected stress location")
    peaks, paths = {}, {}
    for face, stress in _tensors(result, number, model):
        total = np.zeros((len(model.nodes), 3, 3))
        np.add.at(total, corners, stress)
        _, vm = _invariants(total / counts[:, None, None])
        pos = int(np.argmax(vm))
        peaks[face] = dict(xyz_mm=model.nodes[pos].tolist(), seqv_mpa=float(vm[pos]))
        if face != "TOP":
            continue
        for path in model.paths:
            paths[path.name] = {}
            ids = model.face_elements(path.face)
            direction = np.asarray(path.direction)
            for tag in TOE_FRACTIONS:
                node = model.samples[path.component(tag)]
                mask = corners[ids] == node
                _check(mask.any(), "missing exterior shell stress")
                tensor = stress[ids][mask].mean(axis=0)
                principal, vm = _invariants(tensor)
                paths[path.name][tag] = dict(
                    count=1, xyz_mm=model.nodes[node].tolist(), sx_mpa=float(tensor[0, 0]),
                    sy_mpa=float(tensor[1, 1]), sxy_mpa=float(tensor[0, 1]),
                    normal_mpa=float(direction @ tensor @ direction), s1_mpa=float(principal[2]),
                    s3_mpa=float(principal[0]), seqv_mpa=float(vm),
                )
    return dict(surface_peaks=peaks, paths=paths, reactions=_reactions(result, number, model, field),
                engineering_release=False)


def compare(sets, parsed):
    """Reconcile paired native fields, the selected face and APDL's rounded printout."""
    samples, peaks, reactions = [], [], []
    for native, step in zip(sets, parsed["steps"], strict=True):
        _check(set(native["paths"]) == set(step["paths"]), "RST weld paths")
        for side, path in step["paths"].items():
            for tag in TOE_FRACTIONS:
                row = native["paths"][side][tag]
                key = f"CM_TOE_{side}_{tag}"
                expected = path[tag]
                _check(row["count"] == parsed["component_counts"][key]
                       and np.allclose(row["xyz_mm"], expected["xyz_mm"], rtol=0, atol=1e-5),
                       "weld-toe RST selection mismatch")
                samples.extend(abs(row[k] - expected[k]) for k in
                               ("sx_mpa", "sy_mpa", "sxy_mpa", "normal_mpa", "s1_mpa", "s3_mpa", "seqv_mpa"))
        for face in ("TOP", "BOT"):
            a, b = native["surface_peaks"][face], step["surface_peaks"][face]
            _check(np.allclose(a["xyz_mm"], b["xyz_mm"], rtol=0, atol=1e-5), "RST peak location mismatch")
            peaks.append(abs(a["seqv_mpa"] - b["seqv_mpa"]))
        for key, cut in step["reactions"].items():
            data = native["reactions"][key]
            _check(data["count"] == parsed["component_counts"][key], "RST cut selection mismatch")
            for k in ("force_n", "moment_nmm"):
                denom = max(1., float(np.max(np.abs(data[k]))))
                reactions.append(float(np.max(np.abs(np.add(data[k], cut[k]))) / denom))
    _check(max(samples) < 1e-4 and max(peaks) < 1e-4, "RST and APDL stress mismatch")
    _check(max(reactions) < 1e-6, "RST and APDL resultant mismatch")
    return dict(max_toe_difference_mpa=max(samples), max_peak_difference_mpa=max(peaks),
                max_resultant_relative_difference=max(reactions), engineering_release=False)
