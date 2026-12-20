"""Read-only checks of static Ch5 result sets. Units are mm, N, N mm, MPa and kg."""
import csv
import math
import shutil
import tempfile
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from wind_distribution import PLANES, check_wind_faces, nominal_widths, wind_rows

ORIGIN = (3277.5, 0., 675.)
BEAM_DOMAINS = {11: "G1_UPPER", 12: "G2_LOWER", 18: "G2_COL70", 13: "G3_WEB50",
                19: "G3_FIXED", 21: "G3_WEB50", 22: "G3_WEB50", 23: "G3_WEB50",
                14: "G4_TOWER50", 15: "GUARD", 16: "FLANGE", 17: "FLANGE"}
MAIN = tuple(sec for sec, domain in BEAM_DOMAINS.items() if domain.startswith(("G1_", "G2_", "G3_", "G4_")))
EMS = (30, 31, 33, 35, 36, 38)
FORCE_TOL_N, MOMENT_TOL_NMM, STRESS_TOL_MPA = .01, 2., .001


def _require(ok, message):
    if not ok:
        raise ValueError(message)


@contextmanager
def ascii_result(path, temp_root=None):
    """Keep the original E: link intact. Remove only our own temporary copy."""
    path = Path(path).absolute()
    if str(path).isascii():
        yield path
        return
    if temp_root is None:
        temp_root = Path(r"E:\ANSYS_APDL_Workspace\tmp")
    _require(str(Path(temp_root).absolute()).isascii(), "Expected ASCII temporary root")
    with tempfile.TemporaryDirectory(prefix="ch5_rst_", dir=temp_root) as tmp:
        copy = Path(tmp)/"readback.rst"
        shutil.copyfile(path, copy)
        yield copy


def bridge_profile(bridge, walkway_top_y):
    """Explicit global XY polyline, or a mirrored box section relative to the P35 top."""
    if not isinstance(bridge, dict):
        return bridge
    from envelope_solver import BridgeCrossSectionInput, build_bridge_half_polygon
    half, _ = build_bridge_half_polygon(BridgeCrossSectionInput(**{"name": "audit", **bridge}))
    outline = half + [(-x, y) for x, y in reversed(half[:-1])]
    return [[ORIGIN[0]+x, walkway_top_y+y] for x, y in outline]


def bridge_contours(bridge, walkway_top_y):
    """Keep independent obstacle loops separate from the closed deck contour."""
    if not isinstance(bridge, dict) or "outline" not in bridge:
        return [bridge_profile(bridge, walkway_top_y)]
    data = dict(bridge)
    outline = data.pop("outline")
    if not outline:
        return [bridge_profile(data, walkway_top_y)]
    return [region["xy_mm"] for region in contour_records(bridge, walkway_top_y)]


def contour_records(bridge, walkway_top_y):
    if isinstance(bridge, dict) and bridge.get("outline"):
        from layout_metrology import clearance_regions
        return clearance_regions(bridge, walkway_top_y, ORIGIN[0])
    if isinstance(bridge, dict) and "outline" in bridge:
        bridge = {k:v for k,v in bridge.items() if k != "outline"}
    return [dict(kind="bridge", id="bridge", xy_mm=bridge_profile(bridge, walkway_top_y))]


def _clearance_envelope(contours, ids, xyz, sizes, disp):
    reports = [loaded_clearance(loop, ids, xyz, sizes, disp) for loop in contours]
    report = reports[0]
    if len(reports) > 1:
        report["obstacles_xy_mm"] = contours[1:]
        for step in disp:
            choices = [dict(r["by_step"][step], contour=i) for i, r in enumerate(reports)]
            report["by_step"][step] = min(choices, key=lambda v: v["clearance_mm"])
        report["minimum"] = min(report["by_step"].values(), key=lambda v: v["clearance_mm"])
    return report


def loaded_clearance(profile, node_ids, xyz, half_width, displacements, *, axis_x=ORIGIN[0]):
    """Signed point-to-contour distances for beam ends. A closed contour has a solid interior."""
    import numpy as np
    profile = np.asarray(profile, float)
    ids, xyz, radii = np.asarray(node_ids), np.asarray(xyz, float), np.asarray(half_width, float)
    _require(profile.ndim == 2 and profile.shape[1] == 2 and len(profile) >= 2
             and np.isfinite(profile).all() and np.any(np.diff(profile, axis=0)), "Invalid bridge profile")
    _require(len(ids) and xyz.shape == (len(ids), 3) and radii.shape == (len(ids),)
             and np.isfinite(radii).all() and (radii >= 0).all(), "Invalid beam extents")
    closed = np.array_equal(profile[0], profile[-1])
    by_step = {}
    for step, u in displacements.items():
        pos = xyz + u
        _require(np.shape(u) == xyz.shape and np.isfinite(pos).all(), "Invalid beam displacement")
        xy = pos[:, :2]
        inside = np.zeros(len(ids), bool)
        best = np.full(len(ids), np.inf)
        near = np.empty_like(xy)
        for a, b in zip(profile, profile[1:]):
            v = b-a
            if not np.any(v):
                continue
            t = np.clip(((xy-a) @ v) / (v @ v), 0., 1.)
            foot = a + t[:, None]*v
            dist = np.linalg.norm(xy-foot, axis=1)
            mask = dist < best
            best[mask], near[mask] = dist[mask], foot[mask]
            if closed and v[1]:
                crosses = (a[1] > xy[:, 1]) != (b[1] > xy[:, 1])
                inside ^= crosses & (xy[:, 0] < a[0]+v[0]*(xy[:, 1]-a[1])/v[1])
        clearance = np.where(inside, -best, best)-radii
        j = int(clearance.argmin())
        by_step[step] = dict(step=step, node=int(ids[j]), side="L" if xyz[j, 0] < axis_x else "R",
                             clearance_mm=float(clearance[j]), xyz_mm=xyz[j].tolist(), loaded_xyz_mm=pos[j].tolist(),
                             half_width_mm=float(radii[j]), closest_xy_mm=near[j].tolist())
    _require(by_step, "No static result sets")
    return dict(minimum=min(by_step.values(), key=lambda v: v["clearance_mm"]), by_step=by_step,
                profile_xy_mm=profile.tolist(), closed=closed, scope="2D beam nodes with section half-widths")


def _indices(haystack, needles):
    import numpy as np
    idx = np.searchsorted(haystack, needles)
    _require((idx < len(haystack)).all() and np.array_equal(haystack[idx], needles), "Missing RST IDs")
    return idx


def _mesh(rst):
    import numpy as np
    elems = rst.mesh.elem
    _require(all(e[1] in (1, 2, 3, 4) for e in elems), "Unexpected element type")
    links=[e[:11] for e in elems if e[1]==4]
    beams, masses, shells = (np.asarray([e[:size] for e in elems if e[1] == kind], int)
                              for kind, size in ((1, 12), (2, 11), (3, 14)))
    ids, xyz = rst.mesh.nnum, rst.mesh.nodes
    ends = xyz[_indices(ids, beams[:, 10:12])]
    corners = xyz[_indices(ids, shells[:, 10:14])]
    # Two triangles give the area centroid even for a non-rectangular SHELL181.
    a, b, c, d = corners.transpose(1, 0, 2)
    first = .5*np.cross(b-a, c-a)
    second = .5*np.cross(c-a, d-a)
    aa, ab = (np.linalg.norm(v, axis=1) for v in (first, second))
    area = aa + ab
    _require((area > 0).all(), "Degenerate shell")
    centers = ((a+b+c)*aa[:, None]+(a+c+d)*ab[:, None])/(3*area[:, None])
    return dict(ids=ids, xyz=xyz, links=links, beams=beams, masses=masses, shells=shells, ends=ends, area=area,
                normal=(first+second)/area[:, None], centers=centers, corners=corners, secs=rst.section_data)


def mass_attachments(mesh):
    """R22..25 must sit on physical I/J nodes. R26 is checked separately at its offset."""
    import numpy as np
    ends=np.unique(mesh["beams"][:,10:12])
    mass=mesh["masses"]
    report={}
    for real in (22,23,24,25):
        ids=mass[mass[:,2]==real,10]
        bad=np.setdiff1d(ids,ends)
        report[str(real)]=dict(count=len(ids),off_beam=bad.tolist(),duplicates=len(ids)-len(np.unique(ids)))
    return report


def beam_properties(mesh, p, *, enforce=True, replacement=None):
    """Independent area and centroidal inertia check using the RST library.

    Slots 6, 11 and 13 are A, Iyy and Izz in the release-18 beam record.
    Derive both diagonal walls from the projected void, independently of
    the order in SECDATA. Older inputs can be diagnosed without admission.
    """
    def hollow(a,b,u,v):
        return (a*b-u*v, (a*b**3-u*v**3)/12., (b*a**3-v*u**3)/12.)

    present=set(map(int,mesh["beams"][:,3]))
    expected={}
    for sec,h,b,t in ((11,p.upper_h,p.upper_b,p.upper_t),(12,p.lower_h,p.lower_b,p.lower_t)):
        h,b,t=(round(v,3) for v in (h,b,t))
        expected[sec]=hollow(h,b,h-2*t,b-2*t)
    _require({11,12}<=present, "Missing chord sections")
    if p.measured_web_override:
        if replacement is None:
            _require({21,22}<=present, "Missing oblique web sections")
        else:
            _require(replacement in ("FRXFR","K_BRACE","X_BRACE") and {13,22}<=present
                     and not {21,23}.intersection(present), "Incorrect replacement brace sections")
        if p.inner_delta_mm:
            _require(23 in present,"Missing interior diagonal section")
        factors={21:math.cos(math.radians(27)),22:math.cos(math.radians(12))}
        if replacement:
            del factors[21]
            expected[13]=hollow(50.,50.,50.-2*p.web_t,50.-2*p.web_t)
        if 23 in present:
            slope=(.781771640551496/1.53431323465237)*(1+p.inner_delta_mm/1050.)
            factors[23]=1/math.hypot(1.,slope)
        void=50.-2*p.web_t
        for sec,co in factors.items():
            expected[sec]=hollow(50.*co,50.,void*co,void)
    result={}
    for sec,reference in expected.items():
        actual=tuple(float(mesh["secs"][sec][i]) for i in (6,11,13))
        errors=[abs(a-b)/b for a,b in zip(actual,reference)]
        passed=all(math.isfinite(e) and e<1.e-7 for e in errors)
        _require(passed or not enforce,f"RST area or second moment mismatch, SEC{sec}: {actual} vs {reference}")
        result[str(sec)]=dict(rst_area_mm2=actual[0],expected_area_mm2=reference[0],
                rst_iyy_izz_mm4=list(actual[1:]),expected_iyy_izz_mm4=list(reference[1:]),
                max_relative_error=max(errors),passed=passed)
    return result


def _ledger(mesh, p):
    import numpy as np
    attachments=mass_attachments(mesh)
    _require(all(not r["off_beam"] and not r["duplicates"] for r in attachments.values()),
             "MASS21 requires unique beam I/J attachment nodes: "+str(attachments))
    sections, by_domain = {}, {}
    moment = np.zeros(3)

    def add(key, domain, weights, centers, length=0., **other):
        total = float(weights.sum())
        moment[:] += weights @ centers
        sections[key] = dict(domain=domain, count=len(weights), mass_kg=total, length_mm=length, **other)
        bucket = by_domain.setdefault(domain, dict(mass_kg=0., length_mm=0.))
        bucket["mass_kg"] += total
        bucket["length_mm"] += length

    beams, shells, masses, secs = (mesh[k] for k in ("beams", "shells", "masses", "secs"))
    for sec in np.unique(beams[:, 3]):
        ends = mesh["ends"][beams[:, 3] == sec]
        lengths = np.linalg.norm(ends[:, 0]-ends[:, 1], axis=1)
        rho = p.guard_rho if sec == 15 else p.truss_rho
        area = float(secs[sec][6])
        add(str(sec), BEAM_DOMAINS[sec], lengths*area*rho*1000, ends.mean(axis=1),
            float(lengths.sum()), section_area_mm2=area)
    ratio = round(p.plate_mat_ratio, 5)
    density = 7.85e-9*(p.plate_mat_ratio if p.material_profile else ratio)
    for sec in np.unique(shells[:, 3]):
        mask = shells[:, 3] == sec
        thickness = float(secs[sec][3])
        area = mesh["area"][mask]
        add(str(sec), "SHELL181", area*thickness*density*1000, mesh["centers"][mask],
            surface_mm2=float(area.sum()), thickness_mm=thickness)
    # Reader does not expose MASS21 real constants. Rebuild from the documented deck residuals
    # and actual RST node groups. Independent LC6 forces and first moments check this assumption.
    inc = round(.04772*((p.n2+p.arm_delta_mm/1220.)/5), 5)*p.t_plate_kick/4*ratio
    end = .013015*(p.t_plate_mid/4 if not p.material_profile and ratio < .5 else 1.)
    for real in np.unique(masses[:, 2]):
        nodes = masses[masses[:, 2] == real, 10]
        if real==26:
            # Independent slot subtraction. Check positions separately against the RST.
            area=120.*180.-2.*(22.*18.+math.pi*11.**2)
            kg=len(nodes)*area*p.portal7_offset_mm*p.truss_rho*1000
        else:
            kg = {22: inc, 23: inc, 24: end, 25: end}[real]*1000
        add("R"+str(real), "MASS21", np.full(len(nodes), kg/len(nodes)), mesh["xyz"][_indices(mesh["ids"], nodes)])
    total = sum(v["mass_kg"] for v in sections.values())
    return dict(cad_total_kg=None, suspended_net_kg=None, fea_kg=total, unmapped_residual_kg=None,
                centroid_mm=(moment/total).tolist(), by_section=sections, by_domain=by_domain,
                source="RST geometry and section data, resolved densities and MASS21 constants")


def _patches(mesh, plan):
    import numpy as np
    from p16_roof_support import AREA_MM2
    sec, center = mesh["shells"][:, 3], mesh["centers"]
    regions = {}

    def region(name, mask, expected):
        area = mesh["area"][mask]
        _require(abs(area.sum()-expected) < .1 and np.all(mesh["normal"][mask, 1] > .999999),
                 f"Unexpected mesh area or normal for {name}: {area.sum()}")
        regions[name] = dict(area_mm2=float(area.sum()), elements=len(area),
                             xyz_mm=np.average(center[mask], axis=0, weights=area).tolist())

    region("mid", sec == 31, plan["mid_area_mm2"])
    for side in ("L", "R"):
        region(side, (sec == 34) & ((center[:, 0] < ORIGIN[0]) == (side == "L")), AREA_MM2)
    size = plan["footprint_mm"]
    for part, code in (("P35", 31), ("P17", 32)):
        delta = np.abs(mesh["corners"]-plan["patches"][part])
        mask = (sec == code) & np.all(delta <= [size/2+.001, .001, size/2+.001], axis=(1, 2))
        region(part, mask, size**2)
    return regions


def _end_nodes(mesh, folder, meta):
    import numpy as np
    if meta["end_load"]["mode"] == "plate":
        return {}
    groups = {"L": [], "R": []}
    seen = set()
    with (folder/"end_nodes.csv").open(encoding="ascii") as stream:
        for line in csv.reader(stream):
            side, node, *pos = map(float, line)
            _require(node.is_integer() and side in (1, 2) and node not in seen, "Invalid end node")
            seen.add(node)
            xyz = mesh["xyz"][_indices(mesh["ids"], np.array(int(node)))]
            _require(math.dist(xyz, pos) < .001 and (side == 1) == (xyz[0] < ORIGIN[0]), "End node mismatch")
            groups["L" if side == 1 else "R"].append(xyz)
    _require(all(groups.values()), "Missing end load nodes")
    return {side: np.mean(points, axis=0).tolist() for side, points in groups.items()}


def _wind(mesh, p, folder, plan):
    import numpy as np
    path = folder/"wind_faces.csv"
    faces = check_wind_faces(path, plan)
    table = {(i, n): (x, y, z, w) for i, n, x, y, z, w in wind_rows(path)}
    widths = nominal_widths(p)
    for i, z in enumerate(PLANES, 1):
        weights = defaultdict(float)
        ends = mesh["ends"]
        on_face = np.all(np.abs(ends[:, :, 2]-z) <= .01, axis=1)
        for row, (a, b) in zip(mesh["beams"][on_face], ends[on_face]):
            w = math.dist(a[:2], b[:2])*widths[row[3]]/2
            for n in row[10:12]:
                weights[n] += w
        errors = []
        for node, w in weights.items():
            x, y, zn, raw = table.pop((i, node))
            pos = mesh["xyz"][_indices(mesh["ids"], node)]
            _require(math.dist((x, y, zn), pos) < .001, "Wind node position mismatch")
            errors.append(abs(raw-w))
        faces[i-1]["max_node_weight_error_mm2"] = max(errors)
        _require(max(errors) < .001, "Wind nodal weights differ from BEAM188")
    _require(not table, "Unexpected wind node")
    return faces


def wrench(xyz, force, couple=(0., 0., 0.)):
    """[Fx,Fy,Fz,Mx,My,Mz] about the common datum, including restrained rotations."""
    import numpy as np
    return np.r_[force, np.cross(np.asarray(xyz)-ORIGIN, force)+couple]


def _reactions(rst, index, mesh, meta):
    import numpy as np
    values, ids, dofs = rst.nodal_reaction_forces(index)
    nodes = np.unique(ids)
    xyz = mesh["xyz"][_indices(mesh["ids"], nodes)]
    expected = (meta["portal7"]["supports_mm"] if meta.get("portal7") else
                [(meta[f"x_pin_{side}_mm"], 0, z) for z in PLANES for side in ("l", "r")])
    _require(len(nodes) == 4 and all(min(math.dist(t, x) for x in xyz) < .02 for t in expected)
             and np.isfinite(values).all() and np.isin(dofs, range(1, 7)).all(), "Invalid RST supports")
    sums, pins = np.zeros(6), []
    for node, point in zip(nodes, xyz):
        local = np.zeros(6)
        mask = ids == node
        _require(2 in dofs[mask] and len(set(dofs[mask])) == mask.sum(), "Missing or duplicate reaction")
        local[dofs[mask]-1] = values[mask]
        sums += wrench(point, local[:3], local[3:])
        pins.append(dict(node=int(node), xyz_mm=point.tolist(), reactions=local.tolist()))
    return sums, pins


def _applied(step, patches, ends, faces, mesh):
    import numpy as np
    parts = {}
    for zone, force in step["zones_n"].items():
        pos = ends[zone] if zone in ends and step["mode"] != "plate" else patches[zone]["xyz_mm"]
        parts[zone] = wrench(pos, [0., -force, 0.])
    point = step["point"]
    if point:
        corners = mesh["corners"][mesh["shells"][:, 3] == 34].reshape((-1, 3))
        dist = np.linalg.norm(corners-point["xyz_mm"], axis=1)
        _require(dist.min() < .001, "Missing concentrated load node")
        parts["point"] = wrench(corners[dist.argmin()], [0., -point["force_n"], 0.])
    for face, coeff in zip(faces, step["wind_weights"], strict=True):
        if coeff:
            pos = [*face["centroid_xy_mm"], PLANES[face["plane"]-1]]
            parts["wind_"+str(face["plane"])] = wrench(pos, [0., 0., abs(step["wind_fz_n"])*coeff/1.7])
    return sum(parts.values(), np.zeros(6)), {k: v.tolist() for k, v in parts.items()}


def _main_stress(rst, index, beams, expected, *, rotation=None, solution=None):
    import numpy as np
    primary = beams[np.isin(beams[:, 3], MAIN)]
    ids, fields, _ = rst.element_solution_data(index, "EMS")
    if rotation is not None:
        name, nodes, raw = solution
        rotation.add_step(name, rst.result_dof(index), nodes, raw, ids, fields)
    rows = _indices(ids, primary[:, 8])
    values = np.asarray([fields[j][list(EMS)] for j in rows], float).reshape((-1, 2, 3))
    peaks = np.abs(values).sum(axis=2)
    _require(np.isfinite(peaks).all(), "Non-finite EMS")
    i, end = np.unravel_index(peaks.argmax(), peaks.shape)
    peak = float(peaks[i, end])
    return dict(peak_mpa=peak, apdl_mpa=expected, abs_error_mpa=abs(peak-expected),
                element=int(primary[i, 8]), section=int(primary[i, 3]), end="IJ"[end],
                components_mpa=values[i, end].tolist())


def _stations(mesh, meta):
    import numpy as np
    beams = mesh["beams"]
    ids = np.unique(np.r_[beams[:, 10:12].ravel(), mesh["shells"][:, 10:14].ravel()])
    b_ids = np.unique(beams[:, 10:12])
    xyz = mesh["xyz"][_indices(mesh["ids"], ids)]
    beam = _indices(ids, b_ids)
    b_xyz = xyz[beam]
    stations = {}
    for key, name in (("MID", "midspan"), ("LEFT", "left_cantilever_tip"), ("RIGHT", "right_cantilever_tip")):
        stations[name] = beam[np.abs(b_xyz[:, 0]-meta["station_x_mm"][key]) < .01]
    towers = _indices(ids, np.unique(beams[beams[:, 3] == 14, 10:12]))
    for side in ("L", "R"):
        group = towers[(xyz[towers, 0] < ORIGIN[0]) == (side == "L")]
        stations["end_tower_top_"+side] = group[xyz[group, 1] >= xyz[group, 1].max()-.01]
    stations["global_worst"] = np.arange(len(ids))
    _require(all(len(v) for v in stations.values()), "Missing measurement station")
    sizes = np.zeros(len(b_ids))
    for sec in np.unique(beams[:, 3]):
        # Solid flange sections store their centroid instead of tube half-extents.
        half = {16: 230./2, 17: 210./2}.get(sec, max(mesh["secs"][sec][7:9]))
        nodes = np.unique(beams[beams[:, 3] == sec, 10:12])
        np.maximum.at(sizes, _indices(b_ids, nodes), half)
    _require(np.all(sizes > 0), "Missing section extent")
    return ids, xyz, beam, sizes, stations


def _read_stations(ids, xyz, u, stations, meta):
    import numpy as np
    def point(i, direction, reference):
        return dict(node=int(ids[i]), xyz_mm=xyz[i].tolist(), u_mm=u[i].tolist(), uy_mm=float(u[i, 1]),
                    usum_mm=float(np.linalg.norm(u[i])), direction=direction, reference=reference,
                    reference_mm=meta[reference] if reference else None)
    records = {}
    for name, group in stations.items():
        idx = group[u[group, 1].argmin()]
        ref = "l_span_mm" if name == "midspan" else "l_cant_mm" if name != "global_worst" else None
        records[name] = point(idx, "UY_MIN", ref)
    records["global_usum"] = point(np.linalg.norm(u, axis=1).argmax(), "USUM_MAX", None)
    records["end_tower_top"] = {k: records.pop("end_tower_top_"+k) for k in ("L", "R")}
    return records


def _fixed_stations(records, beam_ids, disp):
    """Follow the LC5 governing beam nodes without switching sides when the wind reverses."""
    reference = records["LC5"]["points"]

    def track(point):
        i = _indices(beam_ids, point["node"])
        return dict(node=point["node"], xyz_mm=point["xyz_mm"], direction="UY",
                    reference=point["reference"], reference_mm=point["reference_mm"],
                    uy_mm={step: float(u[i, 1]) for step, u in disp.items()})

    tracks = {k: track(reference[k]) for k in ("midspan", "left_cantilever_tip", "right_cantilever_tip")}
    tracks["end_tower_top"] = {side: track(q) for side, q in reference["end_tower_top"].items()}
    # The global extremum intentionally remains a per-step search over beams and shells.
    return dict(selection_step="LC5", **tracks)


def _roof_nodes(folder, mesh):
    import numpy as np
    slaves = set(mesh["shells"][mesh["shells"][:, 3] == 34, 10:14].ravel())
    masters = set(mesh["beams"][mesh["beams"][:, 3] == 14, 10:12].ravel())
    count = 0
    with (folder/"roof.csv").open(encoding="ascii") as stream:
        for row in csv.reader(stream):
            _, _, slave, master, *coords = map(float, row)
            _require(slave in slaves and master in masters, "P16 mesh ID mismatch")
            pair = mesh["xyz"][_indices(mesh["ids"], np.array([slave, master], int))]
            _require(np.max(np.abs(pair.ravel()-coords)) < .001, "P16 mesh position mismatch")
            count += 1
    return count


def _audit(rst, folder, meta, metrics, p, bridge, *, rotational=None):
    import numpy as np
    from load_cases import step_map
    from p16_roof_support import BEARING_MODES

    plan, order = meta["load_plan"], step_map(p.full_envelope)
    times = meta["static_result_times"]
    _require(meta["step_map"] == order and list(plan["steps"]) == list(order)
             and len(rst.time_values) == len(order) and np.allclose(rst.time_values, times, atol=1e-7, rtol=0),
             "Unexpected static RST result sets")
    mesh = _mesh(rst)
    properties = {}
    if "oblique_web_basis" in meta:
        _require(meta["oblique_web_basis"]=="HREC_projected_outer_and_inner_v2","Unknown web basis")
        frame = meta.get("frame_2e")
        tag = frame["layout"]["brace_topology"] if frame else "standard"
        replacement = tag if tag!="standard" else None
        properties = dict(beam_properties=beam_properties(mesh,p,replacement=replacement),
                          mass_attachments=mass_attachments(mesh))
        if replacement:
            from wave2e_geometry import audit_meshed_webs
            properties["brace_mesh"] = audit_meshed_webs(folder/"case.mac",mesh,frame,p.n1)
    from portal_fea import check_links, check_displacement
    offsets=check_links(mesh,meta,p)
    from mass_accounts import from_frozen
    ledger = from_frozen(folder,p,_ledger(mesh,p))
    ledger["error_kg"] = ledger["fea_kg"]-metrics["mass_tot_kg"]
    _require(abs(ledger["error_kg"]) < .001, "Mass ledger mismatch")
    patches = _patches(mesh, plan)
    ends = _end_nodes(mesh, folder, meta)
    faces = _wind(mesh, p, folder, meta["wind_plan"])
    roof_count = _roof_nodes(folder, mesh) if p.p16_mode in BEARING_MODES else None
    ids, xyz, beam, sizes, stations = _stations(mesh, meta)
    base = _reactions(rst, order["LC6"]-1, mesh, meta)[0]
    gravity = wrench(ledger["centroid_mm"], [0., -9.80665*ledger["fea_kg"], 0.])
    records, disp, contrasts = {}, {}, {}
    residuals, failures = [], []
    rotation = None
    if bridge is not None:
        top = patches["mid"]["xyz_mm"][1]+mesh["secs"][31][3]/2
        limit = bridge.get("min_clearance_mm") if isinstance(bridge, dict) else None
        # Old audit blobs remain byte-replayable. Explicitly opt in for historical pairs.
        if rotational or meta.get("convention_version") in ("0A-2D", "0A-2E"):
            from rotated_clearance import RotationAudit
            macro = folder/Path(meta["mac_path"]).name
            rotation = RotationAudit(rst, mesh, contour_records(bridge, top),
                                     macro.read_bytes(), meta["mac_sha256"])
    for name, index in order.items():
        load = plan["steps"][name]
        prefix = name.lower()+"_"
        reaction, pins = _reactions(rst, index-1, mesh, meta)
        live, zones = _applied(load, patches, ends, faces, mesh)
        actual = reaction-base if load["gravity"] else reaction
        total = live+gravity if load["gravity"] else live
        residual = total+reaction
        residuals.extend((residual, actual+live))
        nodes, raw = rst.nodal_solution(index-1)
        stress = _main_stress(rst, index-1, mesh["beams"], metrics[prefix+"smain_mpa"],
                              rotation=rotation, solution=(name, nodes, raw))
        u = raw[_indices(nodes, ids), :3]
        _require(np.isfinite(u).all(), "Non-finite nodal displacement")
        points = _read_stations(ids, xyz, u, stations, meta)
        diffs = [abs(points["global_worst"]["uy_mm"]-metrics[prefix+"global_uymin_mm"]),
                 abs(points["global_usum"]["usum_mm"]-metrics[prefix+"global_usum_mm"])]
        if name == "LC5":
            for key, station in (("mid", "midspan"), ("left", "left_cantilever_tip"), ("right", "right_cantilever_tip")):
                diffs.append(abs(metrics[f"lc5_{key}_fixed_mm"]-points[station]["uy_mm"]))
        if max(diffs) > .001:
            failures.append(f"{name} displacement difference {max(diffs):g} mm")
        if stress["abs_error_mpa"] >= STRESS_TOL_MPA:
            failures.append(f"{name} EMS mismatch")
        for axis, field in ((1, "rfy_n"), (2, "rfz_n")):
            if abs(reaction[axis]+metrics[prefix+field]) >= FORCE_TOL_N:
                failures.append(f"{name} {field} mismatch")
        if name.startswith("LC7_"):
            if (abs(actual[1]-p.f_stand_n) >= FORCE_TOL_N
                    or abs(metrics[prefix+"delta_rfy_n"]-actual[1]) >= FORCE_TOL_N
                    or abs(metrics[prefix+"area_mm2"]-patches[name[4:]]["area_mm2"]) >= .1):
                failures.append(f"{name} footprint mismatch")
        disp[name] = u[beam]
        records[name] = dict(index=index, reactions=reaction.tolist(), supports=pins, applied=total.tolist(),
            live_and_wind=live.tolist(), by_zone=zones, residual=residual.tolist(), incremental_residual=(actual+live).tolist(),
            delta_rfy_n=float(actual[1]), points=points, ems=stress, max_u_error_mm=float(max(diffs)))
        if offsets:
            records[name]["offset_check"]=check_displacement(offsets,nodes,raw)

    for first, second in (("LC2", "LC9"), ("LC8", "LC10"), ("LC2", "LC8"), ("LC9", "LC10")):
        if second not in records:
            continue
        a, b = records[first], records[second]
        applied = np.subtract(a["live_and_wind"], b["live_and_wind"])
        measured = np.subtract(a["reactions"], b["reactions"])
        residuals.append(applied+measured)
        contrasts[first+"-"+second] = dict(load=applied.tolist(), reaction=measured.tolist(),
                                           residual=(applied+measured).tolist())
    errs = np.max(np.abs(residuals), axis=0)
    moment_tol_nmm = float(getattr(p, "equilibrium_moment_tol_nmm", MOMENT_TOL_NMM))
    if not (errs[:3].max() < FORCE_TOL_N and errs[3:].max() < moment_tol_nmm):
        failures.append(f"Equilibrium residual {errs.tolist()} (moment_tol_nmm={moment_tol_nmm:g})")
    clearance = None
    if bridge is not None:
        clearance = _clearance_envelope(bridge_contours(bridge, top), ids[beam], xyz[beam], sizes, disp)
        if rotation is not None:
            properties["clearance_3d"] = rotation.finish(top, limit)
            if isinstance(bridge, dict) and (bridge.get("outline") or {}).get("contours"):
                regions = rotation.contours
                clearance["bridges_xy_mm"] = [r["xy_mm"] for r in regions if r["kind"]=="bridge"]
                clearance["obstacles_xy_mm"] = [r["xy_mm"] for r in regions if r["kind"]=="obstacle"]
                for point in clearance["by_step"].values():
                    region = regions[point.setdefault("contour", 0)]
                    point.update(contour_id=region["id"], contour_kind=region["kind"])
        clearance.update(walkway_top_y_mm=float(top), required_mm=limit,
                         ok=None if limit is None else clearance["minimum"]["clearance_mm"] >= limit)
    return dict(ok=not failures, failures=failures, origin_mm=list(ORIGIN),
        component_order=["FX_N", "FY_N", "FZ_N", "MX_Nmm", "MY_Nmm", "MZ_Nmm"],
        max_abs_residual=errs.tolist(), max_force_error_n=float(errs[:3].max()),
        max_moment_error_nmm=float(errs[3:].max()), moment_tolerance_nmm=moment_tol_nmm,
        gravity=gravity.tolist(),
        max_ems_error_mpa=max(r["ems"]["abs_error_mpa"] for r in records.values()),
        ems_indices=list(EMS), main_sections=list(MAIN), steps=records, contrasts=contrasts,
        wind_faces=faces, roof_pairs=roof_count, patches=patches, end_nodes_center_mm=ends,
        fixed_stations=_fixed_stations(records, ids[beam], disp), mass=ledger, clearance=clearance, **properties)


def audit_rst(path, meta, metrics, params, bridge=None, *, rotational=None):
    """Static tributary run only. Import binary reader lazily for stdlib-only command generation."""
    from ansys.mapdl import reader
    _require(meta.get("wind_plan"), "Independent audit requires a tributary wind plan")
    path = Path(path)
    with ascii_result(path) as source:
        rst = reader.read_binary(str(source))
        try:
            return _audit(rst, path.parent, meta, metrics, params.resolved(), bridge, rotational=rotational)
        finally:
            del rst
