"""Independent v180 RST checks for reactions and single-layer SHELL181 stresses."""

from __future__ import annotations

import numpy as np

from .shell_geometry import TOE_FRACTIONS


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _indices(mesh, numbers):
    # Result records refer to native numbers. All selections use coordinates.
    order = np.argsort(mesh.nnum)
    pos = np.searchsorted(mesh.nnum[order], numbers)
    _check(np.all(pos < len(order)), "unknown result node")
    indices = order[pos]
    _check(np.array_equal(mesh.nnum[indices], numbers), "unmatched RST connectivity")
    return indices


def cut_mask(xyz, model, cut):
    offset = xyz - cut.center
    if cut.name == "CM_CUT_STAY_Z":
        return (xyz[:, 2] < -model.hz - 1e-4) & (
            np.abs(offset[:, 1] * model.sin - offset[:, 2] * model.cos) < 1e-5
        )
    return np.abs(offset[:, "XYZ".index(cut.axis)]) < 1e-5


def _reactions(result, number, model):
    mesh = result.mesh
    values, numbers, dofs = result.nodal_reaction_forces(number)
    _check(
        list(result.result_dof(number)) == ["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"]
        and np.all((dofs >= 1) & (dofs <= 6)),
        "unexpected reaction DOFs",
    )
    field = np.full((len(mesh.nnum), 6), np.nan)
    field[_indices(mesh, numbers), dofs - 1] = values
    reactions = {}
    for cut in model.cuts:
        mask = cut_mask(mesh.nodes, model, cut)
        rf = field[mask]
        _check(len(rf) and np.all(np.isfinite(rf)), "incomplete reaction set")
        moment = rf[:, 3:] + np.cross(mesh.nodes[mask], rf[:, :3])
        reactions[cut.name] = dict(
            count=len(rf), force_n=rf[:, :3].sum(0).tolist(), moment_nmm=moment.sum(0).tolist()
        )
    _check(len(values) == 6 * sum(c["count"] for c in reactions.values()), "extra or repeated constraints")
    return reactions


def _unit(vec):
    length = np.linalg.norm(vec, axis=1)
    _check(np.all(length > 1e-12), "degenerate element coordinate frame")
    return vec / length[:, None]


def _tensors(result, number):
    """Convert raw element axes to XYZ before nodal component averaging.

    One section layer, KEYOPT(8)=2. The raw ENS record has four corner
    tensors on each of BOT, TOP and MID. A generic first-four-corner reader
    cannot distinguish those surfaces. The element frame uses the default
    first parametric direction at the center and the oriented shell normal.
    """
    mesh = result.mesh
    _, values, numbers = result.element_solution_data(number, "ENS")
    corners = _indices(mesh, np.asarray(numbers))
    _check(corners.shape == (len(mesh.elem), 4), "expected four stress corners")
    xyz = mesh.nodes[corners]
    ex = _unit(xyz[:, 1] + xyz[:, 2] - xyz[:, 0] - xyz[:, 3])
    ez = _unit(np.cross(ex, xyz[:, 3] + xyz[:, 2] - xyz[:, 0] - xyz[:, 1]))
    axes = np.stack((ex, np.cross(ez, ex), ez), axis=-1)
    raw = np.asarray(values)
    _check(raw.shape == (len(corners), 72) and np.isfinite(raw).all(), "invalid layered ENS")
    components = raw.reshape(-1, 3, 4, 6)
    weights = np.bincount(corners.ravel(), minlength=len(mesh.nnum))
    _check(np.all(weights > 0), "unconnected stress location")
    for layer, face in enumerate(("BOT", "TOP")):
        tensor = components[:, layer]
        local = tensor[:, :, [[0, 3, 5], [3, 1, 4], [5, 4, 2]]]
        global_stress = axes[:, None] @ local @ axes[:, None].swapaxes(2, 3)
        total = np.zeros((len(mesh.nnum), 3, 3))
        np.add.at(total, corners, global_stress)
        stress = total / weights[:, None, None]
        principal = np.linalg.eigvalsh(stress)
        vm = np.linalg.norm(principal - np.roll(principal, 1, axis=1), axis=1) / np.sqrt(2.0)
        yield face, np.column_stack((stress[:, 0, 0], principal[:, 2], principal[:, 0], vm))


def read_set(result, number, model):
    peaks, paths = {}, {}
    xyz = result.mesh.nodes
    for face, stress in _tensors(result, number):
        pos = np.argmax(stress[:, 3])
        peaks[face] = dict(xyz_mm=xyz[pos].tolist(), seqv_mpa=float(stress[pos, 3]))
        if face != "TOP":
            continue
        for side, sign in (("L", -1), ("R", 1)):
            paths[side] = {}
            for tag, fraction in TOE_FRACTIONS.items():
                target = sign * (model.toe + fraction * model.t)
                mask = (
                    (np.abs(xyz[:, 0] - target) < 0.51 * model.pitch)
                    & (np.abs(xyz[:, 1] - model.hy) < 1e-6)
                    & (np.abs(xyz[:, 2]) < 1e-6)
                )
                _check(mask.any(), "missing RST weld-toe sample")
                values = stress[mask].mean(axis=0)
                paths[side][tag] = dict(
                    count=int(mask.sum()),
                    xyz_mm=xyz[mask].mean(axis=0).tolist(),
                    sx_mpa=float(values[0]),
                    s1_mpa=float(values[1]),
                    s3_mpa=float(values[2]),
                    seqv_mpa=float(values[3]),
                )
    return dict(
        surface_peaks=peaks,
        paths=paths,
        reactions=_reactions(result, number, model),
        engineering_release=False,
    )


def compare(sets, parsed):
    """Compare independent binary results to the rounded APDL printout."""
    sample_diffs, peak_diffs, reaction_diffs = [], [], []
    for native, step in zip(sets, parsed["steps"], strict=True):
        for side in ("L", "R"):
            for tag in TOE_FRACTIONS:
                row = native["paths"][side][tag]
                key = "CM_TOE_" + ("L_" if side == "L" else "") + tag
                expected = step["paths"][side][tag]
                _check(
                    row["count"] == parsed["component_counts"][key]
                    and np.allclose(row["xyz_mm"], expected["xyz_mm"], rtol=0, atol=1e-5),
                    "weld-toe RST selection mismatch",
                )
                sample_diffs.extend(
                    abs(row[k] - expected[k]) for k in ("sx_mpa", "s1_mpa", "s3_mpa", "seqv_mpa")
                )
        for face in ("TOP", "BOT"):
            a, b = native["surface_peaks"][face], step["surface_peaks"][face]
            _check(np.allclose(a["xyz_mm"], b["xyz_mm"], rtol=0, atol=1e-5), "RST peak location mismatch")
            peak_diffs.append(abs(a["seqv_mpa"] - b["seqv_mpa"]))
        for key, cut in step["reactions"].items():
            data = native["reactions"][key]
            _check(data["count"] == parsed["component_counts"][key], "RST cut selection mismatch")
            for unit in ("force_n", "moment_nmm"):
                # Element nodal forces and support reactions have opposite signs.
                denom = np.max(np.abs(data[unit]))
                _check(denom > 0, "empty resultant")
                reaction_diffs.append(float(np.max(np.abs(np.add(data[unit], cut[unit]))) / denom))
    _check(max(sample_diffs) < 1e-4 and max(peak_diffs) < 1e-4, "RST and APDL stress mismatch")
    _check(max(reaction_diffs) < 1e-6, "RST and FSUM resultant mismatch")
    return dict(
        max_toe_difference_mpa=max(sample_diffs),
        max_peak_difference_mpa=max(peak_diffs),
        max_resultant_relative_difference=max(reaction_diffs),
        engineering_release=False,
    )
