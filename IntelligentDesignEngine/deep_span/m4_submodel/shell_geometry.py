"""Mapped, conforming SHELL181 mesh generated in Python, in local X/Y/Z (mm).

The same explicit connectivity controls the deck, cut transfers, selections and
independent RST checks. No post-mesh merges or automatic remeshing in MAPDL.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .joints import SPLICE
from .schema import Point, SubmodelJointSpec

TOE_FRACTIONS = {"04T": 0.4, "09T": 0.9, "10T": 1.0, "14T": 1.4}
X, Y, Z = np.eye(3)
SIGNS = (-1, 1)


def point(xyz):
    return tuple(round(float(v), 7) for v in xyz)


def unit(vector):
    return np.asarray(vector) / np.linalg.norm(vector)


def grid(knots, size):
    """Piecewise uniform grid with every supplied station retained exactly."""
    v = np.unique(np.round(knots, 7))
    if len(v) < 2 or size <= 0:
        raise ValueError("degenerate grid")
    counts = np.maximum(1, np.ceil(np.diff(v) / size - 1e-7).astype(int))
    return np.concatenate([*(np.linspace(a, b, c, endpoint=False) for a, b, c in zip(v, v[1:], counts)), v[-1:]])


def within(values, low, high):
    return values[(values >= low - 1e-6) & (values <= high + 1e-6)]


def lerp(a, b, fraction):
    return np.asarray(a) + np.asarray(fraction)[..., None] * np.subtract(b, a)


def rectangle(origin, left, right, u, v):
    return np.asarray(origin) + np.outer(u, left)[:, None, :] + np.outer(v, right)[None, :, :]


def toe_grid(t, size):
    """Both 0.9t and 1.0t have physical nodes, with no interpolation across faces."""
    return grid([0, *(x * t for x in TOE_FRACTIONS.values())], min(size, .4 * t))


@dataclass(frozen=True)
class Cut:
    name: str
    axis: str
    center: Point
    part: str
    kind: str
    group: str
    normal: Point


@dataclass(frozen=True)
class ToePath:
    """A single exterior shell face and fixed signed normal-stress direction."""

    name: str
    face: str
    origin: Point
    direction: Point
    thickness_mm: float

    def sample(self, tag):
        return point(self.origin + np.multiply(self.direction, self.thickness_mm * TOE_FRACTIONS[tag]))

    def component(self, tag):
        return f"CM_TOE_{self.name}_{tag}"


@dataclass(frozen=True)
class Section:
    name: str
    thickness: float
    material: str
    offset: float = 0.0
    offset_mode: str = ""


@dataclass
class Panel:
    section: Section
    face: str
    xyz: np.ndarray
    outward: Point


class ShellGeometry:
    """Outward-wound, four-node mapped panels with a shared coordinate registry."""

    def __init__(self, joint: SubmodelJointSpec):
        from .portal_mesh import portal
        from .splice_mesh import splice

        self.spec = joint
        h, w, self.t = joint.chord_section_mm
        self.hy, self.hz = (h - self.t) / 2, (w - self.t) / 2
        self.pitch = joint.mesh_size_mm
        self.bolts = joint.bolt_centers_mm
        self.sharp_edges = []
        self.paths: list[ToePath] = []
        self.panels: list[Panel] = []
        self.cuts: list[Cut] = []
        self.anchor = 1e-4 if joint.joint_kind == SPLICE else joint.flange_thickness_mm / 2
        if joint.joint_kind == SPLICE:
            splice(self)
        else:
            self.t_leg = joint.leg_section_mm[2]
            self.anchor = (joint.leg_section_mm[0] - self.t_leg) / 2
            self.hz_leg = (joint.leg_section_mm[1] - self.t_leg) / 2
            portal(self)
        self._assemble()

    def panel(self, section, face, xyz, outward):
        if xyz.ndim != 3 or min(xyz.shape[:2]) < 2 or xyz.shape[2] != 3:
            raise ValueError(f"invalid {face} grid")
        self.panels.append(Panel(section, face, xyz, point(unit(outward))))

    def add_path(self, name, face, xyz, direction, t):
        self.paths.append(ToePath(name, face, point(xyz), tuple(map(float, unit(direction))), float(t)))

    def add_chord_paths(self, prefix, sign, side, t, hy, hz, tangent, station):
        """Separate adjacent wall traces at corners so shell normals are never averaged."""
        normal = np.array([-tangent[1], tangent[0], 0.])
        for corner, (sy, sz) in enumerate(((1, -1), (1, 1), (-1, 1), (-1, -1)), 1):
            toe = station(sy, sz) + sy * hy * normal + sz * hz * Z
            wall = "TOP" if sy > 0 else "BOT"
            web = "POS" if sz > 0 else "NEG"
            self.add_path(f"{side}_C{corner}", f"{prefix}_{wall}", toe, sign * tangent, t)
            self.add_path(f"{side}_C{corner}W", f"{prefix}_{web}", toe, sign * tangent, t)
        self.add_path(f"{side}_CROWN", f"{prefix}_TOP",
                      station(1, 0) + hy * normal, sign * tangent, t)

    def _assemble(self):
        # All coordinates are rounded exactly once at model scale. No tolerance
        # merge can connect opposite plates or join a bolt to a bore.
        by_group = {}
        normals = []
        for p in self.panels:
            xyz = p.xyz
            block = np.stack([xyz[:-1, :-1], xyz[1:, :-1], xyz[1:, 1:], xyz[:-1, 1:]], axis=2).reshape(-1, 4, 3)
            if np.dot(np.cross(block[0, 1] - block[0, 0], block[0, 3] - block[0, 0]), p.outward) < 0:
                block = block[:, [0, 3, 2, 1]]
            by_group.setdefault((p.face, p.section), []).append((block, p.outward))
        # The compiler creates one component per face. A taper can introduce
        # several sections on a single face, interleaved with other walls in
        # the panel builder. Preserve face-major order for RST element IDs.
        faces = tuple(dict.fromkeys(face for face, _ in by_group))
        by_group = {k: by_group[k] for face in faces for k in by_group if k[0] == face}
        self.sections = list(dict.fromkeys(section for _, section in by_group))
        self.groups = {}
        self.faces = {}
        self.section_counts = {k: 0 for k in self.sections}
        all_blocks = []
        start = 0
        for key, items in by_group.items():
            face, sec = key
            for block, outward in items:
                all_blocks.append(block)
                normals.append(np.broadcast_to(outward, (len(block), 3)))
            n = sum(len(b) for b, _ in items)
            self.groups[key] = slice(start, start + n)
            self.section_counts[sec] += n
            self.faces.setdefault(face, []).append(slice(start, start + n))
            start += n
        xyz = np.concatenate(all_blocks).round(7)
        self.outward = np.concatenate(normals)
        self.element_count = len(xyz)
        self.nodes, inverse = np.unique(xyz.reshape(-1, 3), axis=0, return_inverse=True)
        self.connectivity = inverse.reshape(-1, 4)
        edges = np.roll(xyz, -1, axis=1) - xyz
        lengths = np.linalg.norm(edges, axis=2)
        areas = np.cross(edges, np.roll(edges, -1, axis=1))
        oriented = np.einsum("nki,ni->nk", areas, self.outward)
        if not np.isfinite(xyz).all() or oriented.min() <= 1e-7:
            k = int(oriented.min(axis=1).argmin())
            raise ValueError(f"non-convex shell element {k+1}: {xyz[k]}")
        self.min_edge_mm = float(lengths.min())
        self.max_edge_ratio = float((lengths.max(1) / lengths.min(1)).max())
        # v180 quadrilateral ASPE uses the two rectangles through opposite
        # edge midpoints. The longest/shortest edge ratio alone misses skew.
        u = (edges[:, 0] - edges[:, 2]) / 2
        v = (edges[:, 1] - edges[:, 3]) / 2
        area = np.linalg.norm(np.cross(u, v), axis=1)
        self.max_aspect_ratio = float((np.maximum((u * u).sum(1), (v * v).sum(1)) / area).max())
        parallel = -np.sum(edges[:, :2] * edges[:, 2:], axis=2) / (lengths[:, :2] * lengths[:, 2:])
        self.max_parallel_deviation_deg = float(np.rad2deg(np.arccos(np.clip(parallel.min(), -1., 1.))))
        self.max_jacobian_ratio = float((oriented.max(1) / oriented.min(1)).max())
        cosines = -np.sum(edges * np.roll(edges, -1, axis=1), axis=2)
        cosines /= lengths * np.roll(lengths, -1, axis=1)
        angles = np.rad2deg(np.arccos(np.clip(cosines, -1., 1.)))
        self.min_corner_angle_deg = float(angles.min())
        self.max_corner_angle_deg = float(angles.max())
        if len(np.unique(np.sort(self.connectivity, axis=1), axis=0)) != self.element_count:
            raise ValueError("duplicate shell element")
        if len({p.name for p in self.paths}) != len(self.paths):
            raise ValueError("duplicate weld path")
        self._lookup = {tuple(v): i for i, v in enumerate(self.nodes.tolist())}
        face_nodes = {f: set(self.face_indices(f).tolist()) for f in self.faces}
        self.samples = {}
        for path in self.paths:
            for tag in TOE_FRACTIONS:
                key = path.component(tag)
                xyz = path.sample(tag)
                # Rounding the origin and then adding a direction can change
                # the last decimal on an inclined chord. Require a unique node.
                idx = self._lookup.get(xyz)
                if idx is None:
                    possible = np.flatnonzero(np.max(abs(self.nodes - xyz), axis=1) < 1e-5)
                    if len(possible) != 1:
                        raise ValueError(f"missing physical sample {key} at {xyz}")
                    idx = int(possible[0])
                if idx not in face_nodes[path.face]:
                    raise ValueError(f"sample {key} is not on {path.face}")
                self.samples[key] = idx
        self.cut_nodes = {}
        for c in self.cuts:
            member = np.unique(np.concatenate([self.face_indices(f) for f in self.faces
                                                if f.startswith(c.group + "_")]))
            ids = member[np.abs((self.nodes[member] - c.center) @ c.normal) < 1e-5]
            if len(ids) < 4 or any(np.intersect1d(ids, v).size for v in self.cut_nodes.values()):
                raise ValueError("missing or overlapping physical cuts")
            self.cut_nodes[c.name] = ids

    def face_indices(self, face):
        return np.unique(np.concatenate([self.connectivity[s].ravel() for s in self.faces[face]]))

    def face_elements(self, face):
        return np.concatenate([np.arange(s.start, s.stop) for s in self.faces[face]])


@lru_cache(maxsize=8)
def geometry_for(joint):
    """Mesh reuse across multiple independently recovered load states."""
    return ShellGeometry(joint)
