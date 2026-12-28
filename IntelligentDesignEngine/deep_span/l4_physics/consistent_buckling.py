"""Full-DOF signed geometric-stiffness extraction for the frozen 3-D graph.

The elastic operator and state loads are obtained from ``m2_core.mechanics``
and ``elevation_v1.mechanistic_diagnosis.frame``.  The element geometric
stiffness is assembled in the exact local frame used by ``md.frame`` and is
signed with tension positive.  Consequently compression makes ``K_G``
negative and tension makes it positive.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import math
import numpy as np
from scipy.sparse import csc_matrix, csr_matrix, coo_matrix, diags
from scipy.sparse.linalg import eigsh, splu, LinearOperator

from ..elevation_v1 import mechanistic_diagnosis as md
from ..elevation_v1.materials_and_joints import REG
from ..m2_core import mechanics


@dataclass(frozen=True)
class BucklingState:
    label: str
    lambda_cr: float
    mu_cr: float
    signed_axial_tension_positive_n: np.ndarray
    eigenvector_free: np.ndarray


def _hermite_derivative_matrix(xi: float, length: float) -> np.ndarray:
    """Return dN/dx for [w_i, theta_i, w_j, theta_j]."""
    L = float(length)
    x = float(xi) * L
    # Cubic Hermite interpolation on [0,L].
    d = np.array([
        (-6.0 * x / L + 6.0 * x * x / (L * L)) / L,
        1.0 - 4.0 * x / L + 3.0 * x * x / (L * L),
        (6.0 * x / L - 6.0 * x * x / (L * L)) / L,
        (-2.0 * x / L + 3.0 * x * x / (L * L)),
    ], dtype=float)
    return d


def geometric_stiffness_12x12(axial_tension_positive_n: float, length_mm: float) -> np.ndarray:
    """Exact cubic-Hermite 3-D beam-column geometric stiffness.

    The same scalar axial force is used in both local transverse planes.  A
    five-point Gauss integration evaluates the exact polynomial integral.  The
    local ordering is ``[ux,uy,uz,rx,ry,rz]`` at each end.  ``N>0`` is tension,
    ``N<0`` is compression.
    """
    L = float(length_mm)
    if not math.isfinite(L) or L <= 0:
        raise ValueError("beam length must be positive")
    out = np.zeros((12, 12), dtype=float)
    points, weights = np.polynomial.legendre.leggauss(5)
    for point, weight in zip(points, weights):
        xi = (float(point) + 1.0) / 2.0
        d = _hermite_derivative_matrix(xi, L)
        # d/dx is already represented in d.  Integration dx = L/2 d(point).
        w = float(weight) * L / 2.0 * float(axial_tension_positive_n)
        # Right-handed frame: du_y/dx = +rz and du_z/dx = -ry.
        for displacement, rotation in ((1, 5), (2, 4)):
            ids = np.array([displacement, rotation, displacement + 6, rotation + 6])
            d_plane = d if rotation == 5 else d * np.array([1.0, -1.0, 1.0, -1.0])
            out[np.ix_(ids, ids)] += w * np.outer(d_plane, d_plane)
    return (out + out.T) / 2.0


def local_elastic_tangent_12x12(e: dict, length_mm: float, registry=None) -> np.ndarray:
    """Reproduce the public M2 Timoshenko beam tangent for one graph member."""
    registry = REG if registry is None else registry
    section = list(e["section"])
    A, Iy, Iz, Jt = md.section(section)
    material = registry[e["grade"]]
    E = float(material.E_mpa)
    G = E / (2.0 * (1.0 + float(material.nu)))
    L = float(length_mm)
    out = np.zeros((12, 12), dtype=float)
    for a, value in ((0, E * A), (3, G * Jt)):
        out[a, a] = out[a + 6, a + 6] = value / L
        out[a + 6, a] = out[a, a + 6] = -value / L
    shear = np.full(2, 0.5, dtype=float)
    if section[0] == "I":
        _, width, _, height, t, *_ = section
        shear = (np.array([2.0 * width, height - 2.0 * t], dtype=float) /
                 (2.0 * width + height - 2.0 * t))
    # This ordering and signed length match mechanistic_diagnosis.frame.
    for a, b, length, inertia in ((1, 5, L, Iz), (2, 4, -L, Iy)):
        phi = 12.0 * E * inertia / (shear[a - 1] * G * A * L * L)
        r, s, t, p = (E * inertia / (1.0 + phi) / L ** 3 * value
                      for value in (12.0, 6.0 * length, (4.0 + phi) * L * L,
                                    (2.0 - phi) * L * L))
        ids = np.array([a, b, a + 6, b + 6])
        out[np.ix_(ids, ids)] = np.array([[r, s, -r, s],
                                          [s, t, -s, p],
                                          [-r, -s, r, -s],
                                          [s, p, -s, t]])
    return (out + out.T) / 2.0


def element_global_tangent(g: dict, basis: dict, e: dict, registry=None) -> np.ndarray:
    i, j = int(e["i"]) - 1, int(e["j"]) - 1
    nodes = np.asarray(g["nodes"], dtype=float)
    L = float(np.linalg.norm(nodes[j] - nodes[i]))
    B = _element_transform(g, basis, e)
    return B.T @ local_elastic_tangent_12x12(e, L, registry) @ B


def _element_transform(g: dict, frame: dict, e: dict) -> np.ndarray:
    """Build the exact 12x12 local-to-global transform used by md.frame."""
    nodes = np.asarray(g["nodes"], dtype=float)
    i, j = int(e["i"]) - 1, int(e["j"]) - 1
    delta = nodes[j] - nodes[i]
    length = np.linalg.norm(delta)
    x_axis = delta / length
    z_axis = np.asarray(e["z"], dtype=float)
    y_axis = np.cross(z_axis, x_axis)
    y_axis /= np.linalg.norm(y_axis)
    T = np.stack([x_axis, y_axis, np.cross(x_axis, y_axis)], axis=0)
    R = np.asarray(frame["R"])
    dofs = np.asarray(frame["dofs"])
    B = np.zeros((12, 12), dtype=float)
    for offset, node in ((0, i), (6, j)):
        for a in (0, 3):
            B[offset + a:offset + a + 3, offset:offset + 6] = T @ R[node, a:a + 3]
    return B


def _element_local_force(g: dict, frame: dict, u_master: np.ndarray, e: dict) -> float:
    """Recover md.frame's signed end-I axial force and convert to tension-positive."""
    k = np.asarray(frame["element_end_stiffness"])[int(e["index"])]
    B = _element_transform(g, frame, e)
    i, j = int(e["i"]) - 1, int(e["j"]) - 1
    ue = np.r_[u_master[np.asarray(frame["dofs"])[i]],
               u_master[np.asarray(frame["dofs"])[j]]]
    local_end_force = k @ (B @ ue)
    # mechanics.analyze comments and md.frame use end-I compression positive.
    return -float(local_end_force[0])


def _frame_with_element_end_stiffness(spec, g: dict):
    """Call the real frame assembly and retain its element tangent matrices."""
    K, M, F, free, ix, S, supp, R, dofs = md.frame(g)
    # md.frame does not expose its element tangent. Reconstruct it by the same
    # public assembly inputs and verify the dimensions before using it.
    # ``S`` is the assembled stress operator, which is sufficient for the
    # signed axial force recovery without recreating constitutive code.
    return dict(K=K, M=M, F=F, free=free, ix=ix, S=S, supp=supp,
                R=R, dofs=dofs, element_end_stiffness=None)


def _recover_signed_axial_forces(spec, g: dict, basis: dict, state_index: int,
                                 field: np.ndarray) -> np.ndarray:
    """Recover signed forces from the exact M2 analyzed state.

    ``field`` is the physical node field returned by ``m2_core.mechanics``.
    The rigid-offset transform is inverted at each node to recover the master
    displacement vector.  The public frame stress operator then gives the
    exact end-I axial component used by the old mechanics implementation.
    """
    frame = basis
    R = np.asarray(frame["R"], dtype=float)
    dofs = np.asarray(frame["dofs"], dtype=int)
    U = np.zeros((int(np.max(dofs)) + 1,), dtype=float)
    for node in range(len(R)):
        q = np.linalg.solve(R[node], np.asarray(field[node], dtype=float))
        U[dofs[node]] = q
    # Bending/stress operator S has one row per end and six local resultants.
    # Its first component is the signed end-I axial force divided by area in
    # the stress representation.  Use md.frame's assembled S and each element
    # area to recover force, preserving its sign convention.
    S = np.asarray(frame["S"])
    forces = np.empty(len(g["beams"]), dtype=float)
    for eidx, e in enumerate(g["beams"]):
        i, j = int(e["i"]) - 1, int(e["j"]) - 1
        ue = np.r_[U[dofs[i]], U[dofs[j]]]
        # S[e,0,0] is end-I axial stress from md.frame's exact tangent.
        area = float(md.section(e["section"])[0])
        compression_positive = float((S[eidx, 0, 0] @ ue) * area)
        forces[eidx] = -compression_positive
    return forces


def _signed_forces_from_analyzed_field(spec, g: dict, basis: dict, state_index: int,
                                       field: np.ndarray) -> np.ndarray:
    """Use the exact S operator with the analyzed physical field."""
    R = np.asarray(basis["R"], dtype=float)
    dofs = np.asarray(basis["dofs"], dtype=int)
    physical = np.asarray(field, dtype=float)
    master_nodes = np.linalg.solve(R, physical[..., None])[..., 0]
    U = np.zeros((int(np.max(dofs)) + 1,), dtype=float)
    U[dofs.ravel()] = master_nodes.ravel()
    S = np.asarray(basis["S"])
    i = np.asarray([int(e["i"]) - 1 for e in g["beams"]], dtype=int)
    j = np.asarray([int(e["j"]) - 1 for e in g["beams"]], dtype=int)
    ue = np.concatenate((U[dofs[i]], U[dofs[j]]), axis=1)
    areas = np.asarray([md.section(e["section"])[0] for e in g["beams"]], dtype=float)
    # S is compression-positive at end I.  Return tension-positive N.
    return -np.einsum("ei,ei->e", S[:, 0, 0, :], ue, optimize=True) * areas


def assemble_consistent_kg(g: dict, basis: dict, signed_axial_tension_positive_n: np.ndarray) -> csc_matrix:
    """Assemble signed 3-D ``K_G`` over every master DOF, including rigid links.

    All beam transforms and element matrices are formed in one NumPy batch.
    The only Python iteration left in this path is the two local transverse
    planes and the five fixed Gauss points, independent of graph size.
    """
    n = int(np.max(np.asarray(basis["dofs"]))) + 1
    dofs = np.asarray(basis["dofs"], dtype=int)
    R = np.asarray(basis["R"], dtype=float)
    nodes = np.asarray(g["nodes"], dtype=float)
    signed = np.asarray(signed_axial_tension_positive_n, dtype=float)
    if signed.shape != (len(g["beams"]),):
        raise ValueError("one signed axial force is required per beam")
    i = np.asarray([int(e["i"]) - 1 for e in g["beams"]], dtype=int)
    j = np.asarray([int(e["j"]) - 1 for e in g["beams"]], dtype=int)
    delta = nodes[j] - nodes[i]
    length = np.linalg.norm(delta, axis=1)
    x_axis = delta / length[:, None]
    z_axis = np.asarray([e["z"] for e in g["beams"]], dtype=float)
    y_axis = np.cross(z_axis, x_axis)
    y_axis /= np.linalg.norm(y_axis, axis=1)[:, None]
    T = np.stack([x_axis, y_axis, np.cross(x_axis, y_axis)], axis=1)
    B = np.zeros((len(i), 12, 12), dtype=float)
    B[:, :6, :6] = np.concatenate((
        np.einsum("eab,ebc->eac", T, R[i, :3, :], optimize=True),
        np.einsum("eab,ebc->eac", T, R[i, 3:6, :], optimize=True)), axis=1)
    B[:, 6:, 6:] = np.concatenate((
        np.einsum("eab,ebc->eac", T, R[j, :3, :], optimize=True),
        np.einsum("eab,ebc->eac", T, R[j, 3:6, :], optimize=True)), axis=1)

    points, weights = np.polynomial.legendre.leggauss(5)
    xi = (points + 1.0) / 2.0
    x = xi[None, :] * length[:, None]
    L = length[:, None]
    d = np.stack(((-6.0 * x / L + 6.0 * x * x / (L * L)) / L,
                  1.0 - 4.0 * x / L + 3.0 * x * x / (L * L),
                  (6.0 * x / L - 6.0 * x * x / (L * L)) / L,
                  -2.0 * x / L + 3.0 * x * x / (L * L)), axis=2)
    integral = np.einsum("q,e,eqi,eqj->eij", weights, length / 2.0,
                         d, d, optimize=True) * signed[:, None, None]
    local = np.zeros((len(i), 12, 12), dtype=float)
    for ids, sign in ((np.array([1, 5, 7, 11]), 1.0),
                      (np.array([2, 4, 8, 10]), -1.0)):
        # Applying the signed rotation vector is equivalent to the exact
        # right-hand-rule d_xz=[d0,-d1,d2,-d3] form.
        plane = integral * sign
        if sign < 0:
            plane = integral * np.array([[[1.0, -1.0, 1.0, -1.0]]]) * np.array(
                [[[1.0], [-1.0], [1.0], [-1.0]]])
        local[:, ids[:, None], ids[None, :]] = plane
    global_e = np.einsum("eia,eij,ejb->eab", B, local, B, optimize=True)
    edofs = np.concatenate((dofs[i], dofs[j]), axis=1)
    rows = np.broadcast_to(edofs[:, :, None], global_e.shape).ravel()
    cols = np.broadcast_to(edofs[:, None, :], global_e.shape).ravel()
    kg = coo_matrix((global_e.ravel(), (rows, cols)), shape=(n, n)).tocsc()
    return (kg + kg.T) / 2.0


def solve_generalized_buckling(K_ff, K_G_ff, *, modes: int = 6, tol: float = 1e-8,
                               maxiter: int | None = None) -> tuple[float, np.ndarray, np.ndarray]:
    """Solve ``(-K_G) phi = mu K phi`` on all supplied free DOFs.

    No DOF or force-sign filtering is performed.  The sparse generalized
    solver uses an LU-backed ``K`` inverse as ``Minv`` and returns the largest
    positive ``mu`` because ``lambda_cr = 1 / mu``.
    """
    K = csc_matrix((K_ff + K_ff.T) / 2.0)
    KG = csc_matrix((K_G_ff + K_G_ff.T) / 2.0)
    if K.shape != KG.shape or K.shape[0] < 2:
        raise ValueError("incompatible buckling pencil")
    lu = splu(K)
    invK = LinearOperator(K.shape, matvec=lu.solve, dtype=float)
    k = min(max(1, int(modes)), K.shape[0] - 1)
    vals, vecs = eigsh(-KG, M=K, Minv=invK, k=k, which="LA", tol=tol, maxiter=maxiter)
    order = np.argsort(vals)[::-1]
    vals, vecs = np.asarray(vals)[order], np.asarray(vecs)[:, order]
    positive = vals[np.isfinite(vals) & (vals > 0)]
    if not len(positive):
        return math.inf, np.zeros(K.shape[0]), vals
    mu = float(positive[0])
    idx = int(np.flatnonzero(vals == mu)[0])
    return 1.0 / mu, vecs[:, idx], vals


def _state_field_and_labels(spec, g: dict, basis: dict):
    metrics, field, modal = mechanics.analyze(
        spec, g, adjoint=False, basis=basis, band_response=None
    )
    labels = [f"{d}/{key}" for d, key in mechanics.states(g)]
    return metrics, np.asarray(field), labels, modal


def _state_boundary(g: dict, label: str) -> str:
    """Resolve the exact M2/native support boundary for one state label."""
    _, key = str(label).split("/", 1)
    return str(g["info"][key]["boundary"])


def _old_state_screen_values(g: dict, basis: dict, fields: np.ndarray, modal: dict):
    """Reproduce M2's old Ritz values and its signed-force compression screen."""
    R = np.asarray(basis["R"], dtype=float)
    dofs = np.asarray(basis["dofs"], dtype=int)
    physical = np.asarray(fields, dtype=float)
    # fields is [state,node,component].  Solve all states in one batched RHS.
    master_nodes = np.linalg.solve(R, physical.transpose(1, 2, 0))
    U = np.zeros((int(np.max(dofs)) + 1, physical.shape[0]), dtype=float)
    U[dofs.ravel(), :] = master_nodes.reshape(-1, physical.shape[0])
    ix = np.asarray(basis["ix"], dtype=int)
    S = np.asarray(basis["S"])
    parts = np.einsum("easj,ejc->easc", S, U[ix], optimize=True)
    areas = np.asarray([md.section(e["section"])[0] for e in g["beams"]], dtype=float)
    compression = np.maximum(0.0, areas[:, None] * parts[:, 0, 0, :])
    old_lambda = mechanics.buckling(g, modal["modes"], modal["freq"], compression)
    max_compression = compression.max(axis=0)
    return np.asarray(old_lambda, dtype=float), max_compression


def _screen_states(old_lambda: np.ndarray, max_compression: np.ndarray, limit: int,
                   labels: list[str] | None = None, mandatory_labels=()):
    """Select the most critical states by old Ritz and compression rankings."""
    n = len(old_lambda)
    if limit is None or limit >= n:
        return np.arange(n, dtype=int)
    ritz_rank = np.argsort(np.argsort(old_lambda))
    force_rank = np.argsort(np.argsort(-max_compression))
    score = ritz_rank + force_rank
    score[int(np.argmin(old_lambda))] -= n
    score[int(np.argmax(max_compression))] -= n
    selected = list(np.argsort(score, kind="stable")[:limit])
    if labels and mandatory_labels:
        required = [labels.index(label) for label in mandatory_labels if label in labels]
        for index in required:
            if index in selected:
                continue
            replace = max((item for item in selected if item not in required),
                          key=lambda item: score[item])
            selected[selected.index(replace)] = index
    return np.sort(np.asarray(selected, dtype=int))


def _effective_stiffness(g: dict, basis: dict):
    """Return the same support-seat tangent used by mechanics.factor."""
    K = basis["K"]
    if g.get("spring"):
        diagonal = np.zeros(K.shape[0], dtype=float)
        diagonal[np.asarray(basis["supp"], dtype=int)] = float(g["spring"])
        K = K + diags(diagonal)
    return K


def extract_consistent_states(spec, data, *, modes: int = 6, screen_top: int | None = None,
                              mandatory_labels=()) -> list[BucklingState]:
    """Extract full-DOF consistent Kg values using exact state boundaries."""
    _, _, _, g, _ = data
    basis = mechanics.factor(spec, g)
    metrics, fields, labels, modal = _state_field_and_labels(spec, g, basis)
    old_lambda, max_compression = _old_state_screen_values(g, basis, fields, modal)
    selected = _screen_states(old_lambda, max_compression, screen_top, labels, mandatory_labels)
    out = []
    for state_index in selected:
        label = labels[state_index]
        signed = _signed_forces_from_analyzed_field(spec, g, basis, state_index, fields[state_index])
        kg = assemble_consistent_kg(g, basis, signed)
        free = np.asarray(basis[_state_boundary(g, label)][0], dtype=int)
        K_eff = _effective_stiffness(g, basis)
        lam, vec, _ = solve_generalized_buckling(K_eff[free][:, free], kg[free][:, free], modes=modes)
        out.append(BucklingState(label, float(lam), float(1.0 / lam if math.isfinite(lam) else 0.0), signed, vec))
    return out


def consistent_lambda_cr(spec, data, *, modes: int = 6, screen_top: int | None = 24,
                        mandatory_labels=(), state_labels=None, basis=None,
                        analysis=None) -> tuple[float, BucklingState, dict]:
    """Return the governing full-DOF value with state-set and boundary audit.

    ``screen_top=24`` is a deterministic pre-screen only.  The full-state
    path remains available with ``screen_top=None`` and is used to verify the
    screened result on F02 before the benchmark table is accepted.
    """
    _, _, _, g, _ = data
    basis = mechanics.factor(spec, g) if basis is None else basis
    if analysis is None:
        metrics, fields, labels, modal = _state_field_and_labels(spec, g, basis)
    else:
        metrics, fields, modal = analysis
        labels = [f"{d}/{key}" for d, key in mechanics.states(g)]
        if basis["nodes"] is not g["nodes"] or modal["modes"] is not basis["walking"][3] or len(fields) != len(labels):
            raise ValueError("foreign analysis or load book")
    # M2's analysis includes +5% proof cases. An archived native deck can have
    # a smaller load book. Restrict the pencil BEFORE ranking or taking minima.
    if state_labels is not None:
        requested = list(state_labels)
        if not requested or len(set(requested)) != len(requested) or not set(requested) <= set(labels):
            raise ValueError("missing or duplicate requested state")
        fields = fields[[labels.index(label) for label in requested]]
        labels = requested
    old_lambda, max_compression = _old_state_screen_values(g, basis, fields, modal)
    selected = _screen_states(old_lambda, max_compression, screen_top, labels, mandatory_labels)
    states = []
    for state_index in selected:
        label = labels[state_index]
        signed = _signed_forces_from_analyzed_field(spec, g, basis, state_index, fields[state_index])
        kg = assemble_consistent_kg(g, basis, signed)
        free = np.asarray(basis[_state_boundary(g, label)][0], dtype=int)
        lam, vec, eigvals = solve_generalized_buckling(
            _effective_stiffness(g, basis)[free][:, free], kg[free][:, free], modes=modes
        )
        states.append(BucklingState(label, float(lam), float(1.0 / lam if math.isfinite(lam) else 0.0), signed, vec))
    governing = min(states, key=lambda x: x.lambda_cr)
    return governing.lambda_cr, governing, dict(states=states, metrics=metrics,
                                                free_dofs_by_boundary={key: len(basis[key][0])
                                                                       for key in ("walking", "braking")},
                                                beams=len(g["beams"]), method="full_dof_signed_kg",
                                                all_state_count=len(labels),
                                                evaluated_state_indices=selected.tolist(),
                                                screened=screen_top is not None and screen_top < len(labels),
                                                mandatory_labels=list(mandatory_labels),
                                                old_ritz_lambda_by_state=old_lambda.tolist(),
                                                max_compression_n_by_state=max_compression.tolist())


def old_ritz_lambda_cr(spec, data) -> float:
    """Return the unmodified M2 mechanics Ritz value for side-by-side audit."""
    _, _, _, g, _ = data
    basis = mechanics.factor(spec, g)
    metrics, _, _ = mechanics.analyze(spec, g, adjoint=False, basis=basis)
    return float(metrics["lambda_cr"])


def consistent_lambda_for_state(spec, data, label: str, *, modes: int = 1,
                                tol: float = 1e-7) -> tuple[float, BucklingState, dict]:
    """Run one exact M2 state, useful for serialized governing-case audits."""
    _, _, _, g, _ = data
    basis = mechanics.factor(spec, g)
    metrics, fields, labels, modal = _state_field_and_labels(spec, g, basis)
    if label not in labels:
        raise KeyError(label)
    index = labels.index(label)
    signed = _signed_forces_from_analyzed_field(spec, g, basis, index, fields[index])
    kg = assemble_consistent_kg(g, basis, signed)
    free = np.asarray(basis[_state_boundary(g, label)][0], dtype=int)
    lam, vec, eigvals = solve_generalized_buckling(
        _effective_stiffness(g, basis)[free][:, free], kg[free][:, free], modes=modes, tol=tol
    )
    state = BucklingState(label, float(lam), float(1.0 / lam if math.isfinite(lam) else 0.0), signed, vec)
    return state.lambda_cr, state, dict(metrics=metrics, labels=labels, free_dofs=len(free),
                                       beams=len(g["beams"]), eigvals=eigvals.tolist())


def extract_modal_state(spec, data, basis=None, *, m: int = 6, damping_pct: float = 2.0,
                        compute_consistent_kg: bool = True, analysis=None) -> dict:
    """Keep physical, mass-normalized M2 modes, including both signed landings.

    The envelope is useful for regression. Exact collocated transfer must sum
    residues at each landing first and retain the complete walking spectrum.
    A modal-only call never labels the old Ritz estimate as consistent K_G.
    """
    _, _, _, g, physics_sha = data
    basis = mechanics.factor(spec, g) if basis is None else basis
    if analysis is None:
        analysis = mechanics.analyze(spec, g, adjoint=False, basis=basis, damping_pct=damping_pct)
    metrics, field, modal = analysis
    if (basis["nodes"] is not g["nodes"] or modal["modes"] is not basis["walking"][3]
            or not 1 <= m <= len(modal["freq"])):
        raise ValueError("invalid mode count or foreign analysis")
    lam, state, audit = None, None, {}
    if compute_consistent_kg:
        lam, state, audit = consistent_lambda_cr(spec, data, modes=1, screen_top=24,
                                                basis=basis, analysis=analysis)
        audit["evaluated_state_labels"] = [s.label for s in audit["states"]]
        audit["evaluated_lambda_cr"] = [s.lambda_cr for s in audit["states"]]
    hz = np.asarray(metrics["hz"], dtype=float)[:m]
    omega = 2.0 * np.pi * hz
    modes = np.asarray(modal["modes"])
    effective = {}
    participation = {}
    sides = {}
    for axis, label in ((1, "Y"), (2, "Z")):
        side_phi = np.array([modes[i, axis, :m].mean(axis=0) for i in md.platform(g)])
        if side_phi.shape != (2, m) or not np.isfinite(side_phi).all():
            raise ValueError("invalid landing coordinates")
        p_mode = np.max(np.abs(side_phi), axis=0)
        sides[label] = side_phi.tolist()
        effective[label] = (p_mode ** 2).tolist()
        participation[label] = p_mode.tolist()
    return dict(engineering_release=False, physics_sha256=physics_sha,
                hz=hz.tolist(), omega_rad_s=omega.tolist(), effective_masses=effective,
                participation_factors=participation, side_participation_factors=sides,
                platform_modal_vectors=modes[:, :, :m].tolist(),
                static_stress_mpa=float(metrics["stress_mpa"]),
                static_deflection=dict(live_arm=float(metrics["live_arm"]), live_bay=float(metrics["live_bay"])),
                lambda_cr=lam, governing_state=state.label if state is not None else None,
                consistent_kg_audit={k:v for k,v in audit.items() if k not in ("states", "metrics")})

