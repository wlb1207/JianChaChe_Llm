"""MAPDL 18 static clearance in the rail-midpoint frame, in mm and radians.

The Ch5 model uses quadratic BEAM188 and centred SHELL181 sections. The
orientation and quadratic nodes have distinct slots in the binary file.
"""
import hashlib

import numpy as np

from clearance_traces import TOL_MM, trace_minimum
from fea_post_audit import BEAM_DOMAINS, ORIGIN, _indices, _require

DOF = ["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"]
SHELL_DOMAINS = {31: "P35", 32: "P17", 33: "P11", 34: "P16", 35: "P18"}
# The first four paths are corners, the remaining four are side midlines.
OFFSETS = np.array([[-1,-1],[-1,1],[1,1],[1,-1],[-1,0],[0,1],[1,0],[0,-1]])
BEAM_STATIONS = 9
SHELL_STATIONS = 5
# Per face: I-J, J-K, K-L, L-I and both diagonals.
EDGES = np.array([[0,1],[1,2],[2,3],[3,0],[0,2],[1,3]])
CURVATURE_TOL = 1.e-9  # rad/mm, including single-precision SMISC output


def norm(v):
    return np.linalg.norm(v, axis=-1)


def unit(v):
    length = norm(v)
    _require(np.all(np.isfinite(length) & (length > 1.e-10)), "Degenerate local axis")
    return v/length[..., None]


def local_axes(ends, oriented, k_xyz):
    """Rows are local x, y, z in global coordinates. K fixes the positive x-z half plane."""
    x = unit(ends[:, 1]-ends[:, 0])
    y = np.cross([0., 0., 1.], x)
    vertical = norm(y) <= .0001
    y[vertical] = [0., 1., 0.]
    y[oriented] = np.cross(k_xyz-ends[oriented, 0], x[oriented])
    z = unit(np.cross(x, unit(y)))
    axes = np.stack([x, np.cross(z, x), z], axis=1)
    _require(np.allclose(np.linalg.det(axes), 1., atol=1.e-10, rtol=0.), "Invalid beam frame")
    return axes, vertical & ~oriented


def dimensions(record):
    """Local y and z half-extents. RST 18 HREC or solid RECT only, centred."""
    if record[0] == 1 and record[1] == 12:
        sizes = record[7:9]  # HREC centroid measured from the outside corner
    elif record[0] == 1 and record[1] == 1:
        sizes = np.sqrt(3.*np.array([record[13], record[11]])/record[6])
    else:
        raise ValueError("Unrecognized section shape")
    _require(min(sizes) > 0 and np.isfinite(sizes).all() and abs(record[12]) < 1.e-5,
             "Invalid rectangular RST section")
    return sizes


def rotate(theta, vector):
    """Right-handed exponential map. Both inputs are in the global Cartesian frame."""
    angle = norm(theta)[..., None]
    first = np.cross(theta, vector)
    return (vector + np.sinc(angle/np.pi)*first
            + .5*np.sinc(.5*angle/np.pi)**2*np.cross(theta, first))


def quadratic(nodes, t):
    """Interpolating the actual I, J and M nodal fields at 0, 1 and 1/2."""
    t = t[..., None]
    return ((1.-t)*(1.-2.*t)*nodes[..., 0, :] + t*(2.*t-1.)*nodes[..., 1, :]
            + 4.*t*(1.-t)*nodes[..., 2, :])


def derivatives(values):
    i, j, m = values.transpose(1, 0, 2)
    return -3*i-j+4*m, i+3*j-4*m


def verify_curvatures(axes, lengths, rotations, ems):
    """Check both local ends against independently stored torsion and curvatures.

    SMISC at I = 10,8,9 and J = 23,21,22 (one-based TE,KY,KZ).
    This rejects radians/degrees, local-axis swaps and reversed rotation signs.
    """
    residuals = []
    for derivative, offset in zip(derivatives(rotations), (0, 13)):
        prediction = np.einsum("nij,nj->ni", axes, derivative)/lengths[:, None]
        residuals.append(prediction-ems[:, np.array([9,7,8])+offset])
    error = np.max(np.abs(residuals), axis=(0, 1))
    _require(np.isfinite(error).all() and error.max() < CURVATURE_TOL,
             f"BEAM188 local axes or angular units disagree with SMISC: {error}")
    return error.tolist()


class BeamPaths:
    def __init__(self, xyz, rotation, vectors):
        self.xyz, self.theta, self.vectors = xyz, rotation, vectors
        n = vectors.shape[1]
        t = np.linspace(0., 1., BEAM_STATIONS)
        positions = quadratic(xyz[:, None], t)
        turns = quadratic(rotation[:, None], t)
        grid = positions[:, None]+rotate(turns[:, None], vectors[:, :, None])
        self.samples = grid.reshape((-1, len(t), 3))
        # For exp(skew(theta)), ||R'|| <= ||theta'|| and
        # ||R''|| <= ||theta''||+||theta'||**2 in the spectral norm.
        a, b = derivatives(xyz)
        c, d = derivatives(rotation)
        radial = norm(vectors)
        angular = np.maximum(norm(c), norm(d))
        self.speed = (np.maximum(norm(a), norm(b))[:, None]+radial*angular[:, None]).ravel()
        self.curvature = (norm(b-a)[:, None]+radial*(norm(d-c)+angular**2)[:, None]).ravel()
        self.paths_per_element = n

    def evaluate(self, paths, t):
        e, v = divmod(paths, self.paths_per_element)
        return quadratic(self.xyz[e], t)+rotate(quadratic(self.theta[e], t), self.vectors[e, v])

    def witness(self, result, model):
        e, i = divmod(result.pop("path"), self.paths_per_element)
        row = model.beams[e]
        t = np.asarray(result["station"])
        local = OFFSETS[i]*model.half[e]
        return dict(result, element_type="BEAM188", element=int(row[8]), section=int(row[3]),
                    domain=BEAM_DOMAINS[row[3]], nodes_ijm=row[10:13].tolist(),
                    orientation_node=int(row[13]) or None, local_axes=model.axes[e].tolist(),
                    corner=i if i < 4 else None, section_yz_mm=local.tolist(),
                    point_kind="corner" if i < 4 else "face_midpoint",
                    center_xyz_mm=quadratic(self.xyz[e], t).tolist(),
                    rotation_rad=quadratic(self.theta[e], t).tolist())


class ShellPaths:
    def __init__(self, centers, directors):
        surfaces = centers[:, None]+np.array([-1., 1.])[None, :, None, None]*directors[:, None]
        self.ends = surfaces[:, :, EDGES].reshape((-1, 2, 3))
        self.speed = norm(self.ends[:, 1]-self.ends[:, 0])
        self.curvature = np.zeros_like(self.speed)
        self.samples = self.evaluate(np.arange(len(self.ends))[:, None],
                                     np.linspace(0., 1., SHELL_STATIONS))

    def evaluate(self, paths, t):
        a, b = self.ends[paths, 0], self.ends[paths, 1]
        return a+(b-a)*t[..., None]

    def witness(self, result, model):
        e, path = divmod(result.pop("path"), 2*len(EDGES))
        face, edge = divmod(path, len(EDGES))
        row = model.shells[e]
        a, b = EDGES[edge]
        t = result["station"]
        return dict(result, element_type="SHELL181", element=int(row[8]), section=int(row[3]),
                    domain=SHELL_DOMAINS[row[3]], thickness_mm=float(model.thickness[e]),
                    face=("minus", "plus")[face], edge=["IJKL"[a], "IJKL"[b]],
                    nodes=[int(row[10+a]), int(row[10+b])],
                    corner=int(a) if t == 0 else int(b) if t == 1 else None,
                    point_kind="corner" if t in (0.,1.) else "edge" if edge < 4 else "face_diagonal")


def closest(paths, model, contours, step):
    best = []
    for index, region in enumerate(contours):
        entry = trace_minimum(paths.samples, paths.speed, paths.curvature, paths.evaluate, region["xy_mm"])
        point = paths.witness(entry, model)
        point.update(step=step, side="L" if point["loaded_xyz_mm"][0] < ORIGIN[0] else "R",
                     contour=index, contour_id=region["id"], contour_kind=region["kind"])
        best.append(point)
    return best


class RotationAudit:
    def __init__(self, rst, mesh, contours, macro, sha256=None):
        self.contours = contours
        self.steps = {}
        _require(rst.version == "18.0" or str(rst.version) == "18.0", "Expected MAPDL 18.0 RST")
        _require(macro.isascii() and (not sha256 or hashlib.sha256(macro).hexdigest() == sha256),
                 "Unknown MAPDL input or non-ASCII command")
        commands = [s.split("!")[0].replace(" ", "").upper() for s in macro.decode("ascii").splitlines()]
        _require("KEYOPT,1,3,2" in commands and not any(c.startswith(("SECOFFSET,", "NROTAT,"))
                 for c in commands), "Only centred quadratic Ch5 beams and mid-surface shells supported")
        _require(dict(rst.mesh.ekey).get(1) == 188 and dict(rst.mesh.ekey).get(3) == 181
                 and np.all(rst.mesh.node_angles == 0), "Unexpected elements or rotated nodal systems")
        self.beams = np.asarray([e for e in rst.mesh.elem if e[1] == 1], int)
        self.shells = mesh["shells"]
        _require(self.beams.shape[1] == 14 and np.array_equal(self.beams[:, :12], mesh["beams"])
                 and np.all(self.beams[:, 4] == 0), "Unexpected BEAM188 connectivity or ESYS")
        # MAPDL 18 KEYOPT(3)=2: binary connectivity is I,J,M,K. M has
        # displacements/rotations. K is a separate direction point or zero.
        self.ijm = self.beams[:, 10:13]
        self.xyz = mesh["xyz"][_indices(mesh["ids"], self.ijm)]
        _require(np.max(norm(self.xyz[:, 2]-self.xyz[:, :2].mean(1))) < 1.e-6,
                 "Invalid quadratic midpoint")
        self.lengths = norm(self.xyz[:, 1]-self.xyz[:, 0])
        oriented = self.beams[:, 13] != 0
        k = mesh["xyz"][_indices(mesh["ids"], self.beams[oriented, 13])]
        self.axes, vertical = local_axes(self.xyz, oriented, k)
        self.half = np.empty((len(self.beams), 2))
        section_sizes = {}
        for sec in np.unique(self.beams[:, 3]):
            dims = dimensions(mesh["secs"][sec])
            self.half[self.beams[:, 3] == sec] = dims
            section_sizes[str(sec)] = list(map(float, dims))
        self.vectors = np.einsum("nri,nij->nrj", self.half[:, None]*OFFSETS, self.axes[:, 1:])
        self.corners = mesh["corners"]
        self.thickness = np.array([mesh["secs"][sec][3] for sec in self.shells[:, 3]])
        _require(np.all(np.isfinite(self.thickness) & (self.thickness > 0))
                 and np.allclose(norm(mesh["normal"]), 1., atol=1.e-8, rtol=0.),
                 "Unverified shell thickness or warped reference normal")
        self.director = .5*self.thickness[:, None, None]*unit(mesh["normal"])[:, None, :]
        self.metadata = dict(beam_count=len(self.beams), shell_count=len(self.shells),
            beam_nodes_ijm=len(np.unique(self.ijm)), orientation_points=int(oriented.sum()),
            default_z_parallel=int(vertical.sum()), default_xy=int((~(oriented | vertical)).sum()),
            half_yz_mm=section_sizes,
            shell_mm={str(k):float(mesh["secs"][k][3]) for k in np.unique(self.shells[:, 3])},
            dofs=DOF, rotation_unit="rad", basis="global Cartesian, right-handed",
            reference="MAPDL 18 BEAM188 I,J,M,K and SHELL181 I,J,K,L",
            beam_stations=BEAM_STATIONS, beam_traces_per_element=len(OFFSETS),
            shell_stations=SHELL_STATIONS, shell_traces_per_element=2*len(EDGES),
            smisc_ij=[[10,8,9],[23,21,22]], curvature_threshold_per_mm=CURVATURE_TOL,
            trace_tolerance_mm=TOL_MM, beam_axis_sha256=hashlib.sha256(
                np.round(self.axes, 12).astype("<f8").tobytes()).hexdigest())

    def add_step(self, step, dofs, nodes, raw, ems_ids, ems_fields):
        _require(list(dofs) == DOF and raw.shape == (len(nodes), 6)
                 and np.all(np.diff(nodes) > 0), "Need sorted global translations and rotations")
        beam = raw[_indices(nodes, self.ijm)]
        shell = raw[_indices(nodes, self.shells[:, 10:14])]
        _require(np.isfinite(beam).all() and np.isfinite(shell).all(), "Missing rotational result")
        ems = np.asarray([ems_fields[j][:26] for j in _indices(ems_ids, self.beams[:, 8])], float)
        error = verify_curvatures(self.axes, self.lengths, beam[:, :, 3:], ems)
        paths = BeamPaths(self.xyz+beam[:, :, :3], beam[:, :, 3:], self.vectors)
        plates = ShellPaths(self.corners+shell[:, :, :3], rotate(shell[:, :, 3:], self.director))
        traces = {}
        for key, obj in (("beam", paths), ("shell", plates)):
            rows = closest(obj, self, self.contours, step)
            traces[key] = dict(minimum=min(rows, key=lambda r:r["clearance_mm"]),
                               by_contour=rows, initial_samples=len(obj.samples)*obj.samples.shape[1])
        self.steps[step] = dict(**traces, max_curvature_error_per_mm=error,
            maximum_rotation_rad=float(max(norm(beam[:, :, 3:]).max(), norm(shell[:, :, 3:]).max())),
            minimum=min((row["minimum"] for row in traces.values()), key=lambda r:r["clearance_mm"]))

    def finish(self, top, required):
        minimum = min((s["minimum"] for s in self.steps.values()), key=lambda r:r["clearance_mm"])
        distance = minimum["clearance_mm"]
        # A tolerance-sized ambiguity remains under review, never a pass.
        ok = distance-TOL_MM >= required if required is not None else None
        deficit = max(0., required-distance) if required is not None else None
        return dict(minimum=minimum, by_step=self.steps, model=self.metadata, contours=self.contours,
                    required_mm=required, signed_margin_mm=distance-required if required is not None else None,
                    deficit_mm=deficit, ok=ok, walkway_top_y_mm=float(top),
                    scope="3D deformed perimeter traces against constant XY solids extruded along Z",
                    whole_vehicle_verified=False, engineering_release=False)
