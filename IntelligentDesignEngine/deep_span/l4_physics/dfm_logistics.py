"""DFM, transport segmentation, and physical splice effects on the real graph."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import math
import numpy as np
from scipy.sparse import csc_matrix, lil_matrix

from ..elevation_v1 import mechanistic_diagnosis as md
from ..m1_physics import graph_dsl as dsl
from ..m2_core import mechanics
from . import consistent_buckling as cb

MAX_SEGMENT_MM = 12500.0


@dataclass(frozen=True)
class SpliceStation:
    x_mm: float
    segment_left_mm: float
    segment_right_mm: float
    moment_nmm: float
    moment_ratio_vs_peak: float
    node_id: int


@dataclass(frozen=True)
class DfmAuditReport:
    passed: bool
    segment_lengths_mm: tuple
    splice_stations: tuple
    min_weld_angle_deg: float
    max_wall_thickness_ratio: float
    insulated_joint_checks: tuple
    governing_weld_joint: dict | None = None
    governing_wall_thickness_pair: dict | None = None
    engineering_release: bool = False

    def record(self):
        return asdict(self)


def _u_from_field(field, basis):
    R = np.asarray(basis["R"], dtype=float)
    dofs = np.asarray(basis["dofs"], dtype=int)
    out = np.zeros(int(dofs.max()) + 1)
    for node in range(len(R)):
        out[dofs[node]] = np.linalg.solve(R[node], field[node])
    return out


def _resultants_for_state(g, basis, field):
    U = _u_from_field(field, basis)
    S = np.asarray(basis["S"])
    out = []
    for idx, e in enumerate(g["beams"]):
        i, j = int(e["i"]) - 1, int(e["j"]) - 1
        q = np.r_[U[basis["dofs"][i]], U[basis["dofs"][j]]]
        stress = np.asarray([S[idx, end] @ q for end in (0, 1)])
        section = e["section"]
        A, Iy, Iz, _ = md.section(section)
        if section[0] == "I":
            width, height = float(section[1]), float(section[3])
        elif section[0] == "CTUBE":
            width = height = 2.0 * float(section[2])
        else:
            width, height = float(section[1]), float(section[2])
        scale = np.array([A, Iy / max(height / 2.0, 1e-12),
                          Iz / max(width / 2.0, 1e-12)])
        out.append(stress * scale)
    return np.asarray(out)


def bending_moment_envelope(g, basis, fields):
    """Compute M(x) from the exact M2 end resultants for every analyzed state."""
    moments = []
    for field in np.asarray(fields):
        resultants = _resultants_for_state(g, basis, field)
        moments.append(np.linalg.norm(resultants[:, :, 1:3], axis=2).max(axis=1))
    values = np.max(np.asarray(moments), axis=0)
    nodes = np.asarray(g["nodes"], dtype=float)
    x = np.asarray([(nodes[int(e["i"]) - 1, 0] + nodes[int(e["j"]) - 1, 0]) / 2.0
                    for e in g["beams"]])
    return x, values


def _rigid_components(g):
    parent = {i: i for i in range(1, len(g["nodes"]) + 1)}

    def root(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for link in g.get("rigid", ()):
        a, b = int(link[0]), int(link[1])
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[ra] = rb
    return root


def _primary_member(edge):
    zone = str(edge.get("zone", ""))
    kind = str(edge.get("kind", "")).lower()
    # DFM joint checks cover the primary load path.  ``knee``, ``base tie``
    # and the end-tower/boarding accessories are connection and access
    # hardware with their own local detailing rules.  Including them here
    # would compare a main HREC chord to a 3 mm guard/tie member and would
    # make a transport splice audit depend on a non-primary access detail.
    if kind in {"knee", "portal stay", "base tie", "ring tie", "landing rail", "landing post",
                "landing return", "p16 post", "p16 rail", "p16 return"}:
        return False
    return zone in {"root_truss", "mid_truss", "outer_truss", "portal"}


def member_intersection_angles(g, *, return_details=False):
    """Return real branching weld-access angles after rigid-link contraction.

    Beam endpoints in the M1 graph are often coupled through rigid links.  A
    raw beam-node degree therefore sees only two collinear chord pieces and
    reports their 180-degree continuation as a false zero-degree weld angle.
    The DFM joint is the contracted rigid-link component.  Inline continuations
    and same-direction overlap are excluded, while every remaining primary
    member pair is measured in its actual 3-D direction.
    """
    nodes = np.asarray(g["nodes"], dtype=float)
    root = _rigid_components(g)
    attached = {}
    for idx, e in enumerate(g["beams"]):
        if not _primary_member(e):
            continue
        for node, other in ((int(e["i"]), int(e["j"])), (int(e["j"]), int(e["i"]))):
            vector = nodes[other - 1] - nodes[node - 1]
            vector /= np.linalg.norm(vector)
            attached.setdefault(root(node), []).append((idx, vector, e, node, other))
    angles = []
    details = []
    for joint_node, rows in attached.items():
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                if rows[i][0] == rows[j][0]:
                    continue
                dot = float(np.dot(rows[i][1], rows[j][1]))
                if dot <= -0.995 or dot >= 0.995:
                    continue
                theta = math.degrees(math.acos(float(np.clip(dot, -1.0, 1.0))))
                if not 0.0 < theta < 175.0:
                    continue
                access = min(theta, 180.0 - theta)
                angles.append(access)
                details.append({
                    "joint_component": int(joint_node),
                    "beam_i": int(rows[i][0]), "beam_j": int(rows[j][0]),
                    "node_i": int(rows[i][3]), "node_j": int(rows[j][3]),
                    "kind_i": rows[i][2].get("kind", ""),
                    "kind_j": rows[j][2].get("kind", ""),
                    "zone_i": rows[i][2].get("zone", ""),
                    "zone_j": rows[j][2].get("zone", ""),
                    "dot": dot, "theta_deg": theta,
                    "weld_access_angle_deg": access,
                })
    values = np.asarray(angles, dtype=float)
    if return_details:
        return values, tuple(details)
    return values


def _wall_thickness(e):
    s = e["section"]
    if s[0] == "HREC":
        return float(s[3])
    if s[0] == "I":
        return min(float(s[3]), float(s[4]))
    if s[0] == "CTUBE":
        return float(s[2]) - float(s[1])
    if s[0] == "RECT":
        return min(map(float, s[1:]))
    return float(s[-1])


def wall_thickness_ratio(g, *, return_details=False):
    """Compare thicknesses only for adjacent primary members at a real joint."""
    root = _rigid_components(g)
    attached = {}
    for idx, edge in enumerate(g["beams"]):
        if not _primary_member(edge):
            continue
        for node in (int(edge["i"]), int(edge["j"])):
            attached.setdefault(root(node), []).append((idx, edge))
    pairs = []
    for joint_node, rows in attached.items():
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                if rows[i][0] == rows[j][0]:
                    continue
                left, right = rows[i][1], rows[j][1]
                t_left, t_right = _wall_thickness(left), _wall_thickness(right)
                if t_left <= 0.0 or t_right <= 0.0:
                    continue
                pairs.append({
                    "joint_component": int(joint_node),
                    "beam_i": int(rows[i][0]), "beam_j": int(rows[j][0]),
                    "kind_i": left.get("kind", ""), "kind_j": right.get("kind", ""),
                    "zone_i": left.get("zone", ""), "zone_j": right.get("zone", ""),
                    "thickness_i_mm": float(t_left), "thickness_j_mm": float(t_right),
                    "ratio": float(max(t_left, t_right) / min(t_left, t_right)),
                })
    if not pairs:
        value, governing = 1.0, None
    else:
        governing = max(pairs, key=lambda item: (item["ratio"], item["beam_i"], item["beam_j"]))
        value = float(governing["ratio"])
    if return_details:
        return value, tuple(pairs), governing
    return value


def _insulated_joint_checks(g, spec):
    registry = spec.registry()
    root = _rigid_components(g)
    attached = {}
    for idx, e in enumerate(g["beams"]):
        for node in (int(e["i"]), int(e["j"])):
            attached.setdefault(root(node), []).append((idx, e))
    checks = []
    seen = set()
    for node, rows in attached.items():
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                idx_a, edge_a = rows[i]
                idx_b, edge_b = rows[j]
                if idx_a == idx_b:
                    continue
                mat_a, mat_b = edge_a["grade"], edge_b["grade"]
                family_a, family_b = registry[mat_a].family, registry[mat_b].family
                if family_a == family_b:
                    continue
                pair_key = (int(node), min(idx_a, idx_b), max(idx_a, idx_b))
                if pair_key in seen:
                    continue
                seen.add(pair_key)
                required = dsl.detail(registry, mat_a, mat_b)
                required_callout = str(required[2])
                required_pad = float(required[3])
                required_pitch = float(required[4])
                required_clearance = float(required[5])
                valid_details = []
                for row in getattr(spec, "joints", ()):
                    values = tuple(row)
                    text = " ".join(map(str, values)).lower()
                    same_materials = {str(mat_a), str(mat_b)} <= {str(values[0]), str(values[1])} if len(values) >= 2 else False
                    if same_materials and required_callout.lower() in text:
                        valid_details.append(values)
                insulated = any(
                    len(row) >= 6 and float(row[3]) >= required_pad and
                    float(row[4]) >= required_pitch and float(row[5]) >= required_clearance
                    for row in valid_details)
                checks.append(dict(
                    node_id=int(node), beam_i=idx_a, beam_j=idx_b,
                    material_a=mat_a, material_b=mat_b,
                    families=sorted((family_a, family_b)),
                    required_callout=required_callout,
                    required_pad_mm=required_pad,
                    required_bolt_pitch_mm=required_pitch,
                    required_end_plate_clearance_mm=required_clearance,
                    insulated=bool(insulated),
                    bolt_pitch_mm=required_pitch if insulated else 0.0,
                    end_plate_clearance_mm=required_clearance if insulated else 0.0,
                    engineering_release=False))
    return tuple(checks)


def choose_splice_stations(g, x_mm, moment_nmm, max_segment_mm=MAX_SEGMENT_MM):
    nodes = np.asarray(g["nodes"], dtype=float)
    main_nodes = []
    main_node_ids = set()
    for edge in g["beams"]:
        zone = str(edge.get("zone", ""))
        if "truss" in zone:
            i, j = int(edge["i"]), int(edge["j"])
            main_nodes.extend((nodes[i - 1, 0], nodes[j - 1, 0]))
            main_node_ids.update((i, j))
    if not main_nodes:
        main_nodes = nodes[:, 0].tolist()
    x_min = float(np.min(main_nodes))
    x_max = float(np.max(main_nodes))
    peak = max(float(np.max(moment_nmm)), 1e-12)
    total_length = x_max - x_min
    minimum_segments = int(math.ceil(total_length / float(max_segment_mm)))
    if minimum_segments < 1:
        raise ValueError("invalid transport span")

    # The stock graph has non-uniform bay locations.  The mathematical minimum
    # number of modules can therefore have an empty legal interval even though
    # a slightly finer partition has real connected joints.  Try increasing
    # the module count, retaining the <=12.5 m constraint at every attempt.
    for segment_count in range(minimum_segments, minimum_segments + 9):
        stations = []
        current = x_min
        failed = False
        for station_index in range(1, segment_count):
            lower = x_max - (segment_count - station_index) * float(max_segment_mm)
            upper = current + float(max_segment_mm)
            node_candidates = []
            for node_id in sorted(main_node_ids):
                x = float(nodes[node_id - 1, 0])
                if x <= current + 100.0 or x > upper + 1e-6 or x < lower - 1e-6:
                    continue
                node_candidates.append((node_id, x))
            if not node_candidates:
                failed = True
                break
            ideal = x_min + total_length * station_index / segment_count
            # Choose the minimum measured moment among legal physical joints.
            # Distance to the equal-length target breaks ties deterministically.
            node_id, x = min(
                node_candidates,
                key=lambda row: (float(moment_nmm[int(np.argmin(np.abs(x_mm - row[1])))]),
                                 abs(row[1] - ideal), row[0]))
            moment = float(moment_nmm[int(np.argmin(np.abs(x_mm - x)))])
            stations.append(SpliceStation(x, x - current, x_max - x,
                                          moment, float(moment / peak), node_id))
            current = x
        if failed:
            continue
        boundaries = [x_min] + [s.x_mm for s in stations] + [x_max]
        lengths = tuple(float(b - a) for a, b in zip(boundaries, boundaries[1:]))
        if any(length > max_segment_mm + 1e-6 for length in lengths):
            continue
        fixed = []
        for idx, s in enumerate(stations):
            a, b = boundaries[idx], boundaries[idx + 2]
            fixed.append(SpliceStation(s.x_mm, s.x_mm - a, b - s.x_mm,
                                       s.moment_nmm, s.moment_ratio_vs_peak, s.node_id))
        return tuple(fixed), lengths
    raise ValueError("no real beam bay available for transport splice")


def audit_dfm(g, basis, fields, spec, *, max_segment_mm=MAX_SEGMENT_MM):
    x, moment = bending_moment_envelope(g, basis, fields)
    stations, lengths = choose_splice_stations(g, x, moment, max_segment_mm)
    angles, angle_details = member_intersection_angles(g, return_details=True)
    min_angle = float(np.min(angles)) if len(angles) else math.inf
    ratio, thickness_pairs, thickness_governing = wall_thickness_ratio(g, return_details=True)
    insulated = _insulated_joint_checks(g, spec)
    insulated_pass = all(x["insulated"] and x["bolt_pitch_mm"] >= 8 and x["end_plate_clearance_mm"] >= 4
                         for x in insulated)
    passed = bool(all(length <= max_segment_mm + 1e-6 for length in lengths) and
                  min_angle >= 30.0 and ratio <= 2.5 and insulated_pass)
    weld_governing = min(angle_details, key=lambda item: item["weld_access_angle_deg"]) if angle_details else None
    return DfmAuditReport(passed, lengths, tuple(asdict(x) for x in stations),
                          min_angle, ratio, insulated, weld_governing, thickness_governing), dict(
                              x_mm=x, moment_nmm=moment,
                              angles_deg=angles.tolist(), angle_details=angle_details,
                              thickness_pairs=thickness_pairs,
                              engineering_release=False)


def apply_splice_effects(g, basis, spec, stations, parts=(), *, compliance=0.35):
    """Reduce real beam EI and add hardware mass at actual graph nodes."""
    if compliance <= 0:
        raise ValueError("splice compliance must be positive")
    nodes = np.asarray(g["nodes"], dtype=float)
    K = cb._effective_stiffness(g, basis).tolil(copy=True)
    K0 = K.tocsc()
    affected = []
    factor = 1.0 / (1.0 + float(compliance))
    normalized_stations = tuple(
        s if isinstance(s, SpliceStation) else SpliceStation(**s) for s in stations)
    for eidx, e in enumerate(g["beams"]):
        x0 = nodes[int(e["i"]) - 1, 0]
        x1 = nodes[int(e["j"]) - 1, 0]
        if any(min(x0, x1) - 200.0 <= s.x_mm <= max(x0, x1) + 200.0
               for s in normalized_stations):
            delta = cb.element_global_tangent(g, basis, e, spec.registry()) * (factor - 1.0)
            edofs = np.r_[basis["dofs"][int(e["i"]) - 1], basis["dofs"][int(e["j"]) - 1]]
            for i, di in enumerate(edofs):
                for j, dj in enumerate(edofs):
                    K[di, dj] += delta[i, j]
            affected.append(int(eidx))
    # Use the candidate's real material registry.  The stock mechanistic
    # helper defaults to the global registry, which cannot represent a legal
    # custom material grade such as C1-HS-study.
    frame = mechanics.h.bind(md.frame, REG=spec.registry())
    M = frame(g)[1].tolil(copy=True)
    R = np.asarray(basis["R"])
    hardware = 0.0
    hardware_details = []
    for station in normalized_stations:
        node = int(station.node_id) - 1
        local_mass = 0.0
        for part in parts:
            kind = str(part.get("kind", "")).lower()
            if any(token in kind for token in ("flange", "bolt", "nut", "washer", "sleeve")):
                center = np.asarray(part.get("centroid_mm", [math.inf] * 3), dtype=float)
                if abs(center[0] - station.x_mm) <= 250.0:
                    local_mass += float(part.get("total_mass_kg", 0.0))
        if local_mass <= 0.0:
            # The stock shop list has no splice hardware until a splice is
            # requested.  Build the lumped mass from the connected real beam
            # section and the documented bolted end-plate catalogue geometry.
            connected = [e for e in g["beams"]
                         if int(e["i"]) == station.node_id or int(e["j"]) == station.node_id]
            if not connected:
                raise ValueError("splice station is not a connected graph node")
            beam = connected[0]
            section = beam["section"]
            width = float(section[1]) if section[0] in ("HREC", "RECT") else float(section[2])
            thickness = max(_wall_thickness(beam), 6.0)
            flange_length = 600.0
            bolt_count, bolt_diameter, bolt_grip = 8.0, 24.0, 80.0
            flange_volume = 2.0 * width * flange_length * thickness
            bolt_volume = bolt_count * math.pi * (bolt_diameter / 2.0) ** 2 * bolt_grip
            rho = float(spec.registry()[beam["grade"]].rho_t_mm3) * 1e9
            local_mass = (flange_volume + bolt_volume) * rho * 1e-6
            hardware_details.append(dict(node_id=station.node_id, x_mm=station.x_mm,
                                         flange_length_mm=flange_length,
                                         flange_thickness_mm=thickness,
                                         bolt_count=int(bolt_count),
                                         bolt_diameter_mm=bolt_diameter,
                                         mass_kg=local_mass,
                                         source="catalogue_end_plate_and_bolt_geometry"))
        if local_mass <= 0:
            continue
        hardware += local_mass
        dofs = np.asarray(basis["dofs"])[node]
        block = R[node, :3].T @ R[node, :3] * local_mass / 1000.0
        for i, di in enumerate(dofs):
            for j, dj in enumerate(dofs):
                M[di, dj] += block[i, j]
    return dict(K=K.tocsc(), M=M.tocsc(), affected_elements=tuple(affected),
                stiffness_factor=factor, hardware_mass_kg=hardware,
                hardware_details=tuple(hardware_details),
                measurable_model=True, engineering_release=False)


def splice_apdl_metadata(effect):
    return dict(affected_elements=list(effect["affected_elements"]),
                stiffness_factor=effect["stiffness_factor"],
                hardware_mass_kg=effect["hardware_mass_kg"],
                native_requirement="full graph deck must use the same reduced EI sections and MASS21 at these nodes",
                engineering_release=False)

