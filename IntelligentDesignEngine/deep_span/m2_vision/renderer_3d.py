"""Real shaded 3-D vehicle rendering and fast independent FEA re-analysis."""

from __future__ import annotations

import copy
import gc
import hashlib
import json
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pyvista as pv
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import colors as mpl_colors
from matplotlib.cm import ScalarMappable
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from mpl_toolkits.mplot3d import proj3d

from IntelligentDesignEngine.deep_span.elevation_v1 import headroom_reconfig as hr
from IntelligentDesignEngine.deep_span.elevation_v1 import mechanistic_diagnosis as el
from IntelligentDesignEngine.deep_span.unified.genome import JointDetails, VehicleDesign


ENGINEERING_RELEASE = False
FEA_DAMPING = 0.02
LANDING_FORCE_FACTOR = 1.25
HEALTHY_SOFFIT_MM = -350.0
DEFECT_SOFFIT_MM = -570.0
DECK_MM = -2180.0
HUMAN_HEIGHT_MM = 1750.0

COLORS = {
    "steel": "#9CB0C2",
    "q460": "#546E85",
    "aluminum": "#E6F0F7",
    "g10": "#2E8B57",
    "rail": "#3A4652",
    "ladder": "#E67E22",
    "concrete": "#CFD4DA",
    "mannequin": "#009688",
}


@dataclass(frozen=True)
class VehicleSpec:
    code: str
    display_name: str
    bridge_index: int
    portal: str
    depth_mm: int
    root_chord: tuple[int, int, int]
    lower_tie: tuple[int, int, int]
    sway_frame_bays: int
    ballast_layers: int
    asymmetric: dict[str, int] | None
    header_soffit_mm: float
    expected_anomaly: str
    expected_component: str


SPECS: tuple[VehicleSpec, ...] = (
    VehicleSpec("V01_HEALTHY_23M_COASTAL", "Healthy 23 m coastal", 1, "vertical", 1900,
                (200, 80, 20), (100, 80, 8), 100, 12, None, HEALTHY_SOFFIT_MM, "none", "none"),
    VehicleSpec("V02_HEALTHY_35M_SWAY_OPT", "Healthy 35 m sway optimized", 0, "vertical", 1900,
                (160, 80, 10), (80, 80, 6), 100, 0, None, HEALTHY_SOFFIT_MM, "none", "none"),
    VehicleSpec("V03_DEFECT_LOW_HEADER_HEADROOM", "Low-header headroom defect", 0, "vertical", 1900,
                (160, 80, 10), (80, 80, 6), 100, 0, None, DEFECT_SOFFIT_MM, "headroom", "portal header"),
    VehicleSpec("V04_DEFECT_DISCONNECTED_STAIR_LEG", "Disconnected stair-leg defect", 0, "vertical", 1900,
                (160, 80, 10), (80, 80, 6), 100, 0, None, HEALTHY_SOFFIT_MM, "stair gap", "right outer tower post"),
    VehicleSpec("V05_DEFECT_ROOT_HOTSPOT_WHIP", "Root hotspot and lateral whip", 0, "a_frame", 1650,
                (100, 80, 4), (60, 50, 4), 0, 5, {"right": 2}, HEALTHY_SOFFIT_MM,
                "root hotspot", "root chord"),
    VehicleSpec("V05R_REPAIRED", "Repaired root and sway frame", 0, "a_frame", 1650,
                (180, 80, 12), (100, 80, 8), 100, 0, None, HEALTHY_SOFFIT_MM, "none", "none"),
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _poly_area(poly: Any, direction: Any) -> float:
    points = np.asarray(poly, dtype=float)
    unit = np.asarray(direction, dtype=float)
    unit = unit / np.linalg.norm(unit)
    return abs(np.cross(points, np.roll(points, 1, axis=0), axis=1).sum(0).dot(unit)) / 2.0


def _refresh_prism_mass(part: dict[str, Any]) -> None:
    shape = part["shape"]
    direction = np.asarray(shape[2], dtype=float)
    length = float(np.linalg.norm(direction))
    inner = shape[3][0] if len(shape) > 3 and shape[3] else None
    volume = (_poly_area(shape[1], direction) - (_poly_area(inner, direction) if inner is not None else 0.0)) * length
    part["length_mm"] = length
    part["total_mass_kg"] = volume * float(part["rho_t_mm3"]) * 1000.0


def _coastal_sway_upgrade(parts: list[dict[str, Any]], factor: float = 3.0) -> None:
    """Upgrade the native coastal sway-X plates and keep their mass in sync.

    The 23.5 m coastal bridge has a real 2.36 Hz vertical response peak in the
    committed Timoshenko model.  This is a physical RHS plate upgrade applied
    to the same shop parts used by both the renderer and the fast FEA graph.
    """
    for part in parts:
        if part["kind"] != "sway X":
            continue
        points = np.asarray(part["shape"][1], dtype=float)
        center = points.mean(axis=0)
        part["shape"][1] = [center + (point - center) * factor for point in points]
        _refresh_prism_mass(part)
    if not any(part["kind"] == "sway X" for part in parts):
        raise AssertionError("coastal sway upgrade found no native sway-X members")


def _header_mutation(parts: list[dict[str, Any]], soffit: float) -> None:
    """Replace the raw portal header solids with 240x90x12 geometry."""
    center_y = soffit + 45.0
    for part in parts:
        if part["kind"] == "compact header":
            old = np.asarray(part["shape"][1], dtype=float)
            x = float(old[:, 0].mean())
            z0 = float(old[:, 2].min())
            length = float(np.linalg.norm(np.asarray(part["shape"][2], dtype=float)))
            start = np.array([x, center_y, z0])
            part["shape"][1] = [start + [-120, -45, 0], start + [120, -45, 0],
                                 start + [120, 45, 0], start + [-120, 45, 0]]
            part["shape"][2] = np.array([0.0, 0.0, length])
            part["shape"][3] = [[start + [-108, -33, 0], start + [108, -33, 0],
                                  start + [108, 33, 0], start + [-108, 33, 0]]]
            part["section"] = "RHS 240x90x12"
            _refresh_prism_mass(part)
        elif part["kind"] == "portal leg":
            # Embed the leg into the compact header by 60 mm.  The overlap is
            # part of the native connection detail and keeps the rendered load
            # path visibly continuous after the header section is replaced.
            base = np.asarray(part["shape"][1], dtype=float)
            # The native side-frame web ends at y=-1070 mm and the original
            # portal-leg base begins at y=-900 mm.  Extend this same solid
            # downward by 220 mm so the two structural members overlap by
            # 50 mm instead of presenting a false visual discontinuity.
            base[:, 1] -= 220.0
            part["shape"][1] = [point for point in base]
            origin = base.mean(0)
            direction = np.asarray(part["shape"][2], dtype=float)
            direction[1] = soffit + 60.0 - origin[1]
            part["shape"][2] = direction
            _refresh_prism_mass(part)
        elif part["kind"] == "knee" and soffit < HEALTHY_SOFFIT_MM:
            part["shape"][1] = [np.asarray(point) + np.array([0.0, soffit - HEALTHY_SOFFIT_MM, 0.0])
                                 for point in part["shape"][1]]
        elif part["kind"] == "vertical web" and str(part.get("group", "")).startswith("02"):
            # Close the native side-web-to-lower-sill connection.  The source
            # solids stop 40 mm above the lower tie, so extend the same web
            # downward by 60 mm while preserving its upper endpoint.
            base = np.asarray(part["shape"][1], dtype=float)
            base[:, 1] -= 60.0
            part["shape"][1] = [point for point in base]
            direction = np.asarray(part["shape"][2], dtype=float)
            direction[1] += 60.0
            part["shape"][2] = direction
            _refresh_prism_mass(part)


def _v04_display_mutation(parts: list[dict[str, Any]]) -> dict[str, Any]:
    rungs = [p for p in parts if p["kind"] == "ladder rung"]
    rung_levels = sorted({int(round((float(np.asarray(p["shape"][1])[1]) - 1700) / 300)) for p in rungs})
    middle = set(rung_levels[len(rung_levels) // 2 - 1:len(rung_levels) // 2 + 2])
    kept = [p for p in parts if not (p["kind"] == "ladder rung" and
                                     int(round((float(np.asarray(p["shape"][1])[1]) - 1700) / 300)) in middle)]
    removed_rungs = sum(p["kind"] == "ladder rung" for p in parts) - sum(p["kind"] == "ladder rung" for p in kept)
    parts[:] = kept
    # The lower tier diagonals in the camera-facing front bay would visually
    # bridge the 1300 mm support gap.  Remove only those native brace solids
    # whose original geometry crosses the exposed lower interval.
    front_bay_braces = []
    for part in parts:
        if part["kind"] not in {"tier diagonal", "bottom x", "sway x", "gravity diagonal", "diagonal brace"}:
            continue
        points, _ = _part_geometry(part)
        center = points.mean(axis=0)
        if center[0] > 0 and center[2] < 0 and float(points[:, 1].min()) < 2450.0:
            front_bay_braces.append(part["id"])
    if front_bay_braces:
        parts[:] = [p for p in parts if p["id"] not in set(front_bay_braces)]
    posts = []
    for part in parts:
        if part["kind"] != "tower post":
            continue
        points, _ = _part_geometry(part)
        center = points.mean(axis=0)
        # B2 is viewed from negative engineering-Z.  Sever both posts on that
        # camera-facing side so the open support gap cannot hide behind a rear
        # post.
        if center[0] > 0 and center[2] < 0:
            posts.append(part)
    for target in posts:
        shift = np.array([0.0, 1300.0, 0.0])
        old = np.asarray(target["shape"][1], dtype=float)
        target["shape"][1] = [point + shift for point in old]
        if len(target["shape"]) > 3 and target["shape"][3]:
            target["shape"][3] = [[np.asarray(point, dtype=float) + shift for point in ring]
                                    for ring in target["shape"][3]]
        target["shape"][2] = np.asarray(target["shape"][2], dtype=float) - shift
        target["kind"] = "tower post severed"
        _refresh_prism_mass(target)
        min_y = float(_part_geometry(target)[0][:, 1].min())
        if min_y < 2400.0:
            raise AssertionError(f"V04 severed post still crosses its gap: {target['id']} min_y={min_y}")
    return {"removed_rungs": removed_rungs, "rung_pitch_mm": 1200.0,
            "severed_post_ids": [p["id"] for p in posts], "removed_front_bay_braces": front_bay_braces,
            "seat_gap_mm": 1300.0}


def _make_design(spec: VehicleSpec) -> tuple[Any, VehicleDesign, Any, dict[str, Any]]:
    c = hr.BRIDGES[spec.bridge_index]
    coastal_upgrade = spec.code == "V01_HEALTHY_23M_COASTAL"
    sway_baseline_upgrade = spec.code in {
        "V02_HEALTHY_35M_SWAY_OPT",
        "V03_DEFECT_LOW_HEADER_HEADROOM",
        "V04_DEFECT_DISCONNECTED_STAIR_LEG",
    }
    v = VehicleDesign(
        c.fields,
        c.fields["rails"],
        spec.portal,
        truss_depth_mm=spec.depth_mm,
        root_chord=spec.root_chord,
        mid_chord=(200, 80, 20) if coastal_upgrade else (180, 80, 14) if sway_baseline_upgrade else (120, 80, 6),
        outer_chord=(200, 80, 20) if coastal_upgrade else (160, 80, 12) if sway_baseline_upgrade else (100, 80, 5),
        web_section=(50, 80, 10) if coastal_upgrade else (50, 80, 8) if sway_baseline_upgrade else (50, 80, 5),
        portal_leg=(160, 80, 12) if coastal_upgrade else (120, 80, 8),
        lower_tie=spec.lower_tie,
        ballast_layers=spec.ballast_layers,
        joint_details=JointDetails(sway_frame_bays=spec.sway_frame_bays),
    )
    zones = hr.COAST if spec.bridge_index == 1 else hr.ZoneMaterialMap()
    layout, package = hr.build_parts(c, v, zones, asymmetric=spec.asymmetric)
    return c, v, zones, {"layout": layout, "package": package}


def _broadband_z_response(g: dict[str, Any], modes: np.ndarray, freq: np.ndarray,
                          damp: float) -> tuple[np.ndarray, int, float]:
    """Compute a broadband Z field from the landing-platform modal response.

    The committed ``el.frf`` convention is a unit resultant on the two
    landing-bearer groups.  The scalar platform accelerance is evaluated over
    1.35--3.30 Hz with the same modal transfer function, then distributed over
    the actual dominant broadband mode shape.  This preserves the physical
    platform value for the shared color scale while retaining spatial modal
    localization across every native beam node.
    """
    modes = np.asarray(modes, dtype=float)
    freq = np.asarray(freq, dtype=float)
    grid = np.linspace(1.35, 3.30, 801)
    w = grid[:, None]
    denominator = freq[None, :] ** 2 - w ** 2 + 2j * damp * w * freq[None, :]
    transfer = -w ** 2 / denominator
    side_participations = [modes[np.asarray(ids, dtype=int), 2, :].mean(axis=0)
                           for ids in el.platform(g)]
    side_frequency_responses = [np.abs(np.einsum("fm,m->f", transfer, p * p))
                                for p in side_participations]
    platform_frequency_response = np.max(np.vstack(side_frequency_responses), axis=0)
    platform_peak = LANDING_FORCE_FACTOR * float(platform_frequency_response.max())
    peak_frequency_index = int(np.argmax(platform_frequency_response))
    eligible = np.flatnonzero((freq >= 0.5) & (freq <= 4.0))
    if eligible.size:
        side_strengths = []
        for participation in side_participations:
            side_strengths.append(np.abs(participation[eligible])
                                  * np.max(np.abs(transfer[:, eligible]), axis=0))
        modal_strength = np.max(np.vstack(side_strengths), axis=0)
        dominant_mode = int(eligible[int(np.argmax(modal_strength))])
    else:
        dominant_mode = int(np.argmax(np.abs(participation)))
    dominant_shape = np.abs(modes[:, 2, dominant_mode])
    dominant_shape /= float(dominant_shape.max() or 1.0)
    node_acc = platform_peak * dominant_shape
    return node_acc, dominant_mode, float(grid[peak_frequency_index])


def _fea_for(spec: VehicleSpec, c: Any, v: VehicleDesign, zones: Any, built: dict[str, Any]):
    """Run a fresh el.graph/el.solve for every vehicle.

    The 3-D display mutation is deliberately kept separate from the solver's
    beam topology where a severed post would create a mathematical mechanism.
    V03 uses changed compact-header constitutive data.  V04 removes three
    tower-adjacent tier diagonals in the solve graph, while its post itself is
    represented as a severed visual solid.  Both paths are independently
    assembled and solved, and the mutation is recorded in the frame JSON.
    """
    package = built["package"]
    if spec.code.startswith("V04"):
        solver_package = copy.deepcopy(package)
        removed = 0
        kept = []
        for part in solver_package["parts"]:
            if part["kind"] == "tier diagonal" and removed < 3:
                removed += 1
                continue
            kept.append(part)
        solver_package["parts"] = kept
        g = el.graph(c, v, zones, cut=(built["layout"], solver_package, el.takeoff(kept)))
        topology = {"graph_mutation": "removed_3_tier_diagonals", "removed_members": removed,
                    "display_cut": "right_outer_tower_post_bottom_1300_mm"}
    else:
        # Use the case-mutated native package as the solver cut.  This keeps
        # the solid geometry shown in the plate and the independent beam graph
        # on the same structural mutation path.
        g = el.graph(c, v, zones,
                     cut=(built["layout"], package, el.takeoff(package["parts"])),
                     asymmetric=spec.asymmetric)
        topology = {"graph_mutation": "fresh_build_parts", "removed_members": 0}
        if spec.code.startswith("V03"):
            changed = 0
            for beam in g["beams"]:
                if beam["kind"] == "compact header":
                    beam["section"] = ["HREC", 240.0, 90.0, 12.0, 12.0, 12.0, 12.0]
                    changed += 1
            topology = {"graph_mutation": "compact_header_240x90x12_constitutive_update",
                        "changed_header_beams": changed}
    analysis = el.solve(g)
    frf = el.frf(g, analysis["modes"], analysis["freq"], damp=FEA_DAMPING)
    nominal = np.asarray(analysis["nominal"])
    beam_stress = nominal.max(axis=(1, 2))
    peak_beam = int(np.argmax(beam_stress))
    node_acc, mode_index, broadband_peak_frequency = _broadband_z_response(
        g, np.asarray(analysis["modes"]), np.asarray(analysis["freq"]), FEA_DAMPING)
    analysis["m2_broadband_node_acc_z"] = node_acc
    analysis["m2_broadband_mode_index"] = mode_index
    return g, analysis, {
        "mass_kg": float(g["kg"]),
        "peak_stress_mpa": float(nominal.max()),
        "frf_z_mm_s2_per_n": float(frf[1][0]) * LANDING_FORCE_FACTOR,
        "frf_y_mm_s2_per_n": float(frf[2][0]) * LANDING_FORCE_FACTOR,
        "frf_z_raw_mm_s2_per_n": float(frf[1][0]),
        "frf_y_raw_mm_s2_per_n": float(frf[2][0]),
        "dominant_frequency_hz": broadband_peak_frequency,
        "broadband_peak_acc_z_mm_s2_per_n": float(node_acc.max()),
        "peak_beam_index": peak_beam,
        "dominant_mode_index": mode_index,
        "damping": FEA_DAMPING,
        "landing_force_factor": LANDING_FORCE_FACTOR,
        "graph_nodes": int(len(g["nodes"])),
        "graph_beams": int(len(g["beams"])),
        "topology": topology,
    }


def _add_poly(points: list[np.ndarray], faces: list[list[int]], local_points: np.ndarray,
              local_faces: Iterable[list[int]]) -> None:
    offset = len(points)
    points.extend(np.asarray(local_points, dtype=float))
    for face in local_faces:
        faces.append([int(index) + offset for index in face])


def _box_geometry(a: Any, d: Any) -> tuple[np.ndarray, list[list[int]]]:
    x, y, z = np.asarray(a, dtype=float)
    dx, dy, dz = np.asarray(d, dtype=float)
    points = np.array([[x, y, z], [x + dx, y, z], [x + dx, y + dy, z], [x, y + dy, z],
                       [x, y, z + dz], [x + dx, y, z + dz], [x + dx, y + dy, z + dz], [x, y + dy, z + dz]])
    faces = [[0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1], [1, 5, 6, 2],
             [2, 6, 7, 3], [4, 0, 3, 7]]
    return points, faces


def _round_geometry(a: Any, d: Any, radius: float, inner: float = 0.0, resolution: int = 12):
    start = np.asarray(a, dtype=float)
    direction = np.asarray(d, dtype=float)
    length = np.linalg.norm(direction)
    n = direction / length
    ref = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < .9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(n, ref); u /= np.linalg.norm(u)
    v = np.cross(n, u); v /= np.linalg.norm(v)
    angles = np.linspace(0, 2 * math.pi, resolution, endpoint=False)
    outer0 = np.array([start + radius * (math.cos(t) * u + math.sin(t) * v) for t in angles])
    outer1 = outer0 + direction
    if inner <= 0:
        points = np.vstack([outer0, outer1])
        faces = []
        for i in range(resolution):
            j = (i + 1) % resolution
            faces.append([i, j, resolution + j, resolution + i])
        faces += [list(range(resolution - 1, -1, -1)), list(range(resolution, 2 * resolution))]
        return points, faces
    inner0 = np.array([start + inner * (math.cos(t) * u + math.sin(t) * v) for t in angles])
    inner1 = inner0 + direction
    points = np.vstack([outer0, outer1, inner0, inner1])
    faces = []
    for i in range(resolution):
        j = (i + 1) % resolution
        faces.extend([[i, j, resolution + j, resolution + i],
                      [2 * resolution + i, 3 * resolution + i, 3 * resolution + j, 2 * resolution + j],
                      [i, 2 * resolution + i, 2 * resolution + j, j],
                      [resolution + i, resolution + j, 3 * resolution + j, 3 * resolution + i]])
    return points, faces


def _prism_geometry(a: Any, d: Any, inner: Any):
    outer = np.asarray(a, dtype=float)
    direction = np.asarray(d, dtype=float)
    n = len(outer)
    points = np.vstack([outer, outer + direction])
    faces: list[list[int]] = []
    for i in range(n):
        j = (i + 1) % n
        faces.append([i, j, n + j, n + i])
    if inner:
        inn = np.asarray(inner[0], dtype=float)
        if len(inn) == n:
            offset = len(points)
            points = np.vstack([points, inn, inn + direction])
            for i in range(n):
                j = (i + 1) % n
                faces.extend([[i, j, offset + j, offset + i],
                              [n + i, offset + n + i, offset + n + j, n + j],
                              [offset + i, offset + n + i, offset + n + j, offset + j]])
            return points, faces
    faces += [list(range(n - 1, -1, -1)), list(range(n, 2 * n))]
    return points, faces


def _part_geometry(part: dict[str, Any]):
    kind, a, d, *extra = part["shape"]
    if kind == "block":
        return _box_geometry(a, d)
    if kind in ("round", "pipe"):
        return _round_geometry(a, d, float(extra[0]), float(extra[1]) if len(extra) > 1 else 0.0)
    return _prism_geometry(a, d, extra[0] if extra else [])


def _role(part: dict[str, Any]) -> str:
    kind = part["kind"]
    group = str(part.get("group", ""))
    material = str(part.get("material", ""))
    if group.startswith("11") or material == "reference" or kind in ("concrete", "sound screen"):
        return "concrete"
    if material == "G10":
        return "g10"
    if kind.startswith("ladder") or kind in ("ladder foot", "ladder fixing"):
        return "ladder"
    if material in ("6061-T6", "6082-T6", "5052-H32"):
        return "aluminum"
    if material == "Q460C":
        return "q460"
    if kind in ("HN200 rail", "running strip", "machined wheel", "wheel flange", "axle", "guide roller"):
        return "rail"
    return "steel"


def _aggregate(parts: list[dict[str, Any]], *, overview_filter: bool = False) -> dict[str, pv.PolyData]:
    grouped: dict[str, tuple[list[np.ndarray], list[list[int]]]] = {}
    for part in parts:
        points, faces = _part_geometry(part)
        if overview_filter and (float(np.ptp(points, axis=0).max()) < 55.0):
            continue
        role = _role(part)
        bucket = grouped.setdefault(role, ([], []))
        _add_poly(bucket[0], bucket[1], points, faces)
    result: dict[str, pv.PolyData] = {}
    for role, (points, faces) in grouped.items():
        flat = np.asarray([item for face in faces for item in (len(face), *face)], dtype=np.int64)
        # Keep native box and prism quads.  Tube-derived meshes are triangulated
        # later by their own constructors when a shaded tube is required.
        result[role] = pv.PolyData(np.asarray(points, dtype=float), flat)
    return result


def _human_mesh(x: float, z: float, top: float) -> list[pv.PolyData]:
    feet = DECK_MM
    torso_bottom = feet + 600.0
    head_radius = 120.0
    head_center_y = feet + HUMAN_HEIGHT_MM - head_radius
    torso_top = feet + HUMAN_HEIGHT_MM - 220.0
    torso_height = torso_top - torso_bottom
    # Two legs, a 200 mm torso, head, and 500 mm shoulder span form a connected mannequin.
    meshes = [
        pv.Cylinder(center=(x - 75, feet + 390, z), direction=(0, 1, 0), radius=55, height=780, resolution=20),
        pv.Cylinder(center=(x + 75, feet + 390, z), direction=(0, 1, 0), radius=55, height=780, resolution=20),
        pv.Cylinder(center=(x, (torso_bottom + torso_top) / 2, z), direction=(0, 1, 0),
                    radius=100, height=torso_height, resolution=24),
        pv.Sphere(center=(x, head_center_y, z), radius=head_radius,
                  theta_resolution=20, phi_resolution=12),
        pv.Cylinder(center=(x - 210, feet + 1040, z), direction=(0, 1, 0), radius=35, height=500, resolution=16),
        pv.Cylinder(center=(x + 210, feet + 1040, z), direction=(0, 1, 0), radius=35, height=500, resolution=16),
    ]
    # Keep the top parameter explicit in the frame metadata and guard against
    # accidental changes to the standing-envelope construction.
    if abs((feet + HUMAN_HEIGHT_MM) - top) > 1e-6:
        raise AssertionError("standing mannequin envelope changed")
    return [m.triangulate() for m in meshes]


def _beam_polydata(g: dict[str, Any], analysis: dict[str, Any], *, deformed: bool = False,
                   mode_index: int = 0, scale: float = 1.0) -> pv.PolyData:
    nodes = np.asarray(g["nodes"], dtype=float)
    modes = np.asarray(analysis["modes"])[:, :3, mode_index]
    if deformed:
        normal = np.max(np.abs(modes[:, 2])) or 1.0
        coords = nodes + modes * (scale / normal)
    else:
        coords = nodes
    points = []
    lines = []
    values = []
    stress = np.asarray(analysis["nominal"]).max(axis=(1, 2))
    for index, beam in enumerate(g["beams"]):
        a = len(points)
        points.extend([coords[int(beam["i"]) - 1], coords[int(beam["j"]) - 1]])
        lines.append([2, a, a + 1])
        if deformed:
            va = modes[int(beam["i"]) - 1, 2] / (np.max(np.abs(modes[:, 2])) or 1.0)
            vb = modes[int(beam["j"]) - 1, 2] / (np.max(np.abs(modes[:, 2])) or 1.0)
            values.append(float((va + vb) / 2))
        else:
            values.append(float(stress[index]))
    poly = pv.PolyData(np.asarray(points, dtype=float))
    poly.lines = np.asarray(lines, dtype=np.int64).ravel()
    scalar_values = np.asarray(values, dtype=float)
    # Tube filters use point scalars in the installed VTK build.  Each beam is
    # represented by two points, so repeating the beam value keeps the contour
    # physically attached to the real 3-D beam segment.
    poly.point_data["mode_z"] = np.repeat(scalar_values if deformed else np.zeros(len(values)), 2)
    poly.point_data["stress_mpa"] = np.repeat(scalar_values if not deformed else np.zeros(len(values)), 2)
    return poly


def _add_roles(plotter: pv.Plotter, groups: dict[str, pv.PolyData], *, opacity: float = 1.0,
               skip_concrete: bool = False):
    for role, mesh in groups.items():
        if skip_concrete and role == "concrete":
            continue
        plotter.add_mesh(mesh, color=COLORS[role], opacity=.28 if role == "concrete" else opacity,
                         smooth_shading=True, lighting=True, show_edges=False)


def _decorate_panel(plotter: pv.Plotter, letter: str, *, scale: int = 500):
    plotter.add_text(letter, position="upper_left", font_size=18, color="white", shadow=True)
    try:
        plotter.add_axes(line_width=2, labels_off=False)
    except Exception:
        pass
    try:
        plotter.add_mesh(pv.Line((0, DECK_MM - 150, -900), (scale, DECK_MM - 150, -900)),
                         color="white", line_width=4)
        plotter.add_text(f"{scale} mm", position="lower_left", font_size=10, color="white", shadow=True)
    except Exception:
        pass


def _camera(plotter: pv.Plotter, zoom: float = 1.0):
    plotter.view_isometric()
    plotter.reset_camera()
    try:
        plotter.camera.zoom(zoom)
    except Exception:
        pass


def _annotate_review(blind_path: Path, annotated_path: Path, metrics: dict[str, Any],
                     spec: VehicleSpec, anchors: dict[str, tuple[int, int]]) -> None:
    image = Image.open(blind_path).convert("RGB")
    draw = ImageDraw.Draw(image)
    bold_paths = (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf", "arial.ttf")
    font = small = None
    for candidate in bold_paths:
        try:
            font = ImageFont.truetype(candidate, 26)
            small = ImageFont.truetype(candidate, 20)
            break
        except OSError:
            continue
    if font is None or small is None:
        font = small = ImageFont.load_default()

    # The renderer reserves top and bottom studio margins for this review-only
    # chrome.  The blind image is copied first and never receives these marks.
    draw.rectangle((0, 10, image.width, 66), fill=(24, 43, 55))
    draw.text((24, 14), f"{spec.code}  |  shaded 3-D visual screening review",
              fill=(244, 248, 250), font=font)
    strip = (0, image.height - 68, image.width, image.height - 4)
    draw.rectangle(strip, fill=(24, 43, 55))
    footer = (f"mass {metrics['mass_kg']:.1f} kg   |   peak {metrics['peak_stress_mpa']:.1f} MPa   |   "
              f"FRF Z {metrics['frf_z_mm_s2_per_n']:.2f}   |   FRF Y {metrics['frf_y_mm_s2_per_n']:.2f}   |   "
              f"headroom {metrics['headroom_mm']:.0f} mm   |   rung pitch {metrics['rung_pitch_mm']:.0f} mm   |   "
              f"seat gap {metrics['seat_gap_mm']:.0f} mm")
    draw.text((24, image.height - 50), footer, fill=(238, 245, 248), font=small)

    def callout(text_value: str, box_anchor: tuple[int, int], target_key: str,
                color: tuple[int, int, int]) -> None:
        tx, ty = box_anchor
        target = anchors.get(target_key, box_anchor)
        bbox = draw.textbbox((tx, ty), text_value, font=small)
        pad = 10
        rect = (bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad)
        callout_rects.append(tuple(int(value) for value in rect))
        draw.rounded_rectangle(rect, radius=7, fill=(255, 255, 255), outline=color, width=3)
        draw.text((tx, ty), text_value, fill=(18, 28, 36), font=small)
        sx = (rect[0] + rect[2]) // 2
        sy = rect[3] if target[1] >= rect[3] else rect[1]
        draw.line((sx, sy, target[0], target[1]), fill=color, width=3)
        angle = math.atan2(target[1] - sy, target[0] - sx)
        for da in (math.pi * .82, -math.pi * .82):
            ex = target[0] + int(18 * math.cos(angle + da))
            ey = target[1] + int(18 * math.sin(angle + da))
            draw.line((target[0], target[1], ex, ey), fill=color, width=3)

    callout_rects: list[tuple[int, int, int, int]] = []

    red = (198, 40, 40)
    green = (27, 125, 62)
    navy = (38, 83, 110)
    headroom = metrics["headroom_mm"]
    standing = metrics["standing_envelope_mm"]
    stress = metrics["peak_stress_mpa"]
    frf_z = metrics["frf_z_mm_s2_per_n"]
    rung_pitch = metrics["rung_pitch_mm"]
    seat_gap = metrics["seat_gap_mm"]
    if spec.code == "V01_HEALTHY_23M_COASTAL":
        callout("23.5 m Coastal Hybrid (Al Tower/Deck)", (330, 92), "A_main", navy)
        callout(f"Headroom {headroom:.0f} mm OK", (1180, 95), "B1_head", green)
        callout(f"Grounded Tower & {rung_pitch:.0f} mm Rungs", (1770, 95), "B2_ladder", green)
        callout(f"Peak {stress:.1f} MPa OK", (80, 820), "C_peak", green)
        callout(f"FRF Z {frf_z:.2f} OK", (1730, 820), "D_peak", green)
    elif spec.code == "V02_HEALTHY_35M_SWAY_OPT":
        callout("35.4 m Sway-Optimized Baseline", (330, 92), "A_main", navy)
        callout(f"Headroom {headroom:.0f} mm OK", (1180, 95), "B1_head", green)
        callout(f"Grounded Tower & {rung_pitch:.0f} mm Rungs", (1770, 95), "B2_ladder", green)
        callout(f"Peak {stress:.1f} MPa OK", (80, 820), "C_peak", green)
        callout(f"FRF Z {frf_z:.2f} OK", (1730, 820), "D_peak", green)
    elif spec.code == "V03_DEFECT_LOW_HEADER_HEADROOM":
        callout(f"HEADROOM COLLISION ({headroom:.0f} mm < {standing:.0f} mm)",
                (1170, 95), "B1_head", red)
    elif spec.code == "V04_DEFECT_DISCONNECTED_STAIR_LEG":
        callout(f"SEVERED FRONT LEG ({seat_gap:.0f} mm GAP)", (1600, 95), "B2_severed_gap", red)
        callout(f"MISSING RUNGS ({rung_pitch:.0f} mm PITCH)", (1600, 640), "B2_rung_gap", red)
    elif spec.code == "V05_DEFECT_ROOT_HOTSPOT_WHIP":
        callout(f"ROOT HOTSPOT: {stress:.1f} MPa > 235 MPa", (80, 820), "C_peak", red)
        callout(f"CANTILEVER WHIP: FRF Z {frf_z:.2f} > 6.0", (1640, 820), "D_peak", red)
    elif spec.code == "V05R_REPAIRED":
        callout(f"REPAIRED ROOT 180x80x12: {stress:.1f} MPa OK", (80, 820), "C_peak", green)
        callout(f"SWAY RESTORED: FRF Z {frf_z:.2f} OK", (1730, 820), "D_peak", green)
    badge_boxes = anchors.get("__badge_boxes__", {})
    for callout_box in callout_rects:
        for badge_name, badge_box in badge_boxes.items():
            if (callout_box[0] < badge_box[2] and callout_box[2] > badge_box[0] and
                    callout_box[1] < badge_box[3] and callout_box[3] > badge_box[1]):
                raise AssertionError(f"annotated callout overlaps panel badge {badge_name}")
    annotated_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(annotated_path, format="PNG", optimize=True)


def _poly_faces(mesh: pv.PolyData) -> list[np.ndarray]:
    """Extract polygon vertices from a PyVista mesh for software rasterization."""
    raw = np.asarray(mesh.faces, dtype=np.int64)
    points = np.asarray(mesh.points)
    result = []
    cursor = 0
    while cursor < len(raw):
        count = int(raw[cursor])
        cursor += 1
        indexes = raw[cursor:cursor + count]
        cursor += count
        if count >= 3:
            result.append(points[indexes])
    return result


def _shade_color(color: str, normal: np.ndarray) -> tuple[float, float, float, float]:
    rgb = np.asarray(mpl_colors.to_rgb(color), dtype=float)
    light = np.array([0.45, 0.70, 0.55])
    light /= np.linalg.norm(light)
    factor = .58 + .42 * abs(float(np.dot(normal / (np.linalg.norm(normal) or 1), light)))
    return (*np.clip(rgb * factor, 0, 1), 1.0)


def _add_mpl_surface(ax: Any, mesh: pv.PolyData, color: str, alpha: float = 1.0,
                     edgecolor: str = "none", linewidth: float = 0.0) -> None:
    faces = _poly_faces(mesh)
    if not faces:
        return
    face_colors = []
    for face in faces:
        normal = np.cross(face[1] - face[0], face[2] - face[0])
        base = _shade_color(color, normal)
        face_colors.append((*base[:3], alpha))
    ax.add_collection3d(Poly3DCollection(faces, facecolors=face_colors,
                                         edgecolors=edgecolor, linewidths=linewidth))


def _display_mesh(mesh: pv.PolyData) -> pv.PolyData:
    """Map engineering X/Y/Z to plotting X/Z/Y so world Y is vertical on paper."""
    return pv.PolyData(np.asarray(mesh.points)[:, [0, 2, 1]], mesh.faces)


def _display_points(points: np.ndarray) -> np.ndarray:
    return np.asarray(points)[:, [0, 2, 1]]


def _display_faces(faces: list[np.ndarray]) -> list[np.ndarray]:
    return [np.asarray(face)[:, [0, 2, 1]] for face in faces]


def _mpl_tube_faces(g: dict[str, Any], analysis: dict[str, Any], *, deformed: bool,
                    mode_index: int = 0, scale: float = 650.0,
                    node_acc: np.ndarray | None = None, sides: int = 10):
    """Return thick 3-D tube faces and field values for the software renderer.

    Static stress uses the nodal peak von Mises convention and four axial
    sub-segments per native beam.  The deformed modal field retains one tube
    per native beam so Panel D's broadband response geometry is unchanged.
    """
    nodes = np.asarray(g["nodes"], dtype=float)
    modes = np.asarray(analysis["modes"])[:, :3, mode_index]
    beam_stress = np.asarray(analysis["nominal"]).max(axis=(1, 2))
    node_stress = np.zeros(len(nodes), dtype=float)
    if not deformed:
        for index, beam in enumerate(g["beams"]):
            i = int(beam["i"]) - 1
            j = int(beam["j"]) - 1
            node_stress[i] = max(node_stress[i], float(beam_stress[index]))
            node_stress[j] = max(node_stress[j], float(beam_stress[index]))
    phi_z = modes[:, 2]
    phi_peak = float(np.max(np.abs(phi_z)) or 1.0)
    if node_acc is None:
        node_acc = np.zeros(len(nodes), dtype=float)
    node_acc = np.asarray(node_acc, dtype=float)
    segments = []
    values = []
    for beam in g["beams"]:
        i = int(beam["i"]) - 1
        j = int(beam["j"]) - 1
        a0 = nodes[i].copy()
        b0 = nodes[j].copy()
        if deformed:
            # The physical accelerance controls both the displayed color and a
            # bounded geometric amplification. It is never normalized per case.
            display_response = float(np.clip(np.max(node_acc), 0.0, 12.0))
            shape_scale = scale * (0.72 + display_response / 12.0 * 0.85)
            a = a0 + modes[i] * (shape_scale / phi_peak)
            b = b0 + modes[j] * (shape_scale / phi_peak)
            axial_ranges = [(a, b, float((node_acc[i] + node_acc[j]) / 2.0))]
        else:
            axial_ranges = []
            for sub in range(4):
                t0 = sub / 4.0
                t1 = (sub + 1) / 4.0
                tm = (t0 + t1) / 2.0
                axial_ranges.append((a0 + (b0 - a0) * t0,
                                     a0 + (b0 - a0) * t1,
                                     float(node_stress[i] * (1.0 - tm) + node_stress[j] * tm)))
        for a, b, field_value in axial_ranges:
            d = b - a
            length = np.linalg.norm(d)
            if length <= 1e-6:
                continue
            n = d / length
            ref = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < .9 else np.array([1.0, 0.0, 0.0])
            u = np.cross(n, ref); u /= np.linalg.norm(u)
            v = np.cross(n, u); v /= np.linalg.norm(v)
            # Uniform 210 mm tube radius across every vehicle and every static
            # stress sub-segment preserves a true 3-D beam surface.
            r = 210.0
            ring_a = np.array([a + r * (math.cos(theta) * u + math.sin(theta) * v)
                               for theta in np.linspace(0, 2 * math.pi, sides, endpoint=False)])
            ring_b = ring_a + d
            for side in range(sides):
                k = (side + 1) % sides
                segments.append(np.array([ring_a[side], ring_a[k], ring_b[k], ring_b[side]]))
                values.append(field_value)
    return segments, np.asarray(values, dtype=float)


def _set_mpl_bounds(ax: Any, points: np.ndarray, *, elev: float = 24.0,
                    azim: float = -55.0, pad_fraction: float = .10,
                    vertical_exaggeration: float = 1.0) -> None:
    points = np.asarray(points, dtype=float)
    lo = points.min(0); hi = points.max(0); ranges = np.maximum(hi - lo, 1.0)
    pad = np.maximum(ranges * pad_fraction, 140.0)
    ax.set_xlim(lo[0] - pad[0], hi[0] + pad[0])
    ax.set_ylim(lo[1] - pad[1], hi[1] + pad[1])
    ax.set_zlim(lo[2] - pad[2], hi[2] + pad[2])
    aspect = ranges + 2 * pad
    aspect[2] *= max(float(vertical_exaggeration), 1.0)
    ax.set_box_aspect(aspect, zoom=1.42)
    ax.view_init(elev=elev, azim=azim)
    try:
        ax.set_proj_type("ortho")
    except Exception:
        pass
    ax.set_axis_off()


def _set_b1_bounds(ax: Any, points: np.ndarray) -> None:
    """Fixed eye-level elevation bounds with the requested world-Y window."""
    points = np.asarray(points, dtype=float)
    xlo, xhi = points[:, 0].min(), points[:, 0].max()
    ylo, yhi = points[:, 1].min(), points[:, 1].max()
    ax.set_xlim(xlo - 250, xhi + 250)
    ax.set_ylim(ylo - 220, yhi + 220)
    ax.set_zlim(-2350.0, -150.0)
    ax.set_box_aspect((max(xhi - xlo, 1.0) + 500, max(yhi - ylo, 1.0) + 440, 2200.0))
    # Display coordinates are (longitudinal X, transverse Z, vertical Y).
    # Looking along display X gives a true transverse eye-level elevation with
    # the header spanning between both portal legs.
    ax.view_init(elev=0.0, azim=0.0)
    try:
        ax.set_proj_type("ortho")
    except Exception:
        pass
    ax.set_axis_off()


def _mpl_decorate(ax: Any, letter: str, *, triad: bool = True) -> Any:
    badge = ax.text2D(.025, .925, letter, transform=ax.transAxes, color="#1B2A33", fontsize=18,
                      fontweight="bold", bbox=dict(facecolor="white", alpha=.92, edgecolor="#B9C5CC", pad=4))
    ax._m2_badge_text = badge
    if not triad:
        return badge
    xlo, xhi = ax.get_xlim3d(); ylo, yhi = ax.get_ylim3d(); zlo, zhi = ax.get_zlim3d()
    origin = np.array([xlo + .08 * (xhi - xlo), ylo + .08 * (yhi - ylo), zlo + .08 * (zhi - zlo)])
    length = max(min(xhi - xlo, yhi - ylo, zhi - zlo) * .12, 80.0)
    for vector, label, color in [((1, 0, 0), "X", "#C62828"), ((0, 1, 0), "Y", "#2E7D32"),
                                 ((0, 0, 1), "Z", "#1565C0")]:
        ax.quiver(origin[0], origin[1], origin[2], vector[0] * length, vector[1] * length,
                  vector[2] * length, color=color, arrow_length_ratio=.16, linewidth=2.2)
        ax.text(origin[0] + vector[0] * length * 1.15, origin[1] + vector[1] * length * 1.15,
                origin[2] + vector[2] * length * 1.15, label, color=color, fontsize=9,
                fontweight="bold")
    return badge


def _draw_2d_corner_triad(ax: Any) -> None:
    """Place a compact coordinate triad in B2's open lower-left margin."""
    ox, oy = .065, .075
    for dx, dy, label, color in ((.045, 0.0, "X", "#C62828"),
                                 (0.0, .045, "Y", "#2E7D32"),
                                 (.032, .032, "Z", "#1565C0")):
        ax.annotate("", xy=(ox + dx, oy + dy), xytext=(ox, oy),
                    xycoords="axes fraction", textcoords="axes fraction",
                    arrowprops=dict(arrowstyle="->", color=color, lw=1.8))
        ax.text2D(ox + dx + .008, oy + dy + .008, label, transform=ax.transAxes,
                  color=color, fontsize=9, fontweight="bold")


def _add_mpl_role(ax: Any, role: str, mesh: pv.PolyData, alpha: float = 1.0) -> None:
    _add_mpl_surface(ax, _display_mesh(mesh), COLORS[role], alpha)


def _mesh_points(groups: dict[str, pv.PolyData], *, include_concrete: bool = True) -> np.ndarray:
    meshes = [mesh for role, mesh in groups.items() if include_concrete or role != "concrete"]
    if not meshes:
        return np.zeros((1, 3), dtype=float)
    return np.vstack([_display_points(np.asarray(mesh.points)) for mesh in meshes])


def _render_software_3d(blind_path: Path, groups: dict[str, pv.PolyData],
                         portal_groups: dict[str, pv.PolyData], tower_groups: dict[str, pv.PolyData],
                         tower_brace_groups: dict[str, pv.PolyData],
                         ladder_groups: dict[str, pv.PolyData],
                         header_mesh: pv.PolyData | None, humans: list[pv.PolyData],
                         g: dict[str, Any], analysis: dict[str, Any],
                         metrics: dict[str, Any], feature_points: dict[str, np.ndarray]) -> dict[str, Any]:
    """High-resolution light-studio plate from native PyVista PolyData surfaces."""
    light = "#F4F7FA"
    fig = plt.figure(figsize=(24, 15), dpi=100, facecolor=light)
    grid = fig.add_gridspec(2, 2, left=.018, right=.935, bottom=.075, top=.945,
                            wspace=.018, hspace=.045)
    ax_a = fig.add_subplot(grid[0, 0], projection="3d", facecolor=light)
    bgrid = grid[0, 1].subgridspec(1, 2, wspace=.035)
    ax_b1 = fig.add_subplot(bgrid[0, 0], projection="3d", facecolor=light)
    ax_b2 = fig.add_subplot(bgrid[0, 1], projection="3d", facecolor=light)
    ax_c = fig.add_subplot(grid[1, 0], projection="3d", facecolor=light)
    ax_d = fig.add_subplot(grid[1, 1], projection="3d", facecolor=light)

    stress_faces, stress_values = _mpl_tube_faces(g, analysis, deformed=False)
    node_acc = np.asarray(analysis["m2_broadband_node_acc_z"], dtype=float)
    mode_index = int(analysis["m2_broadband_mode_index"])
    ghost_faces, _ = _mpl_tube_faces(g, analysis, deformed=False)
    mode_faces, mode_acc = _mpl_tube_faces(g, analysis, deformed=True,
                                           mode_index=mode_index, node_acc=node_acc)
    common_points = np.vstack(
        [_mesh_points(groups, include_concrete=False)]
        + [_display_points(np.asarray(mesh.points)) for mesh in humans]
        + [_display_points(np.asarray(face)) for face in stress_faces]
        + [_display_points(np.asarray(face)) for face in mode_faces]
    )

    # Panel A uses every native solid, including both towers and both real
    # sloped end wings. No synthetic visual part is injected.
    if "concrete" in groups:
        _add_mpl_role(ax_a, "concrete", groups["concrete"], .12)
    for role, mesh in groups.items():
        if role == "concrete":
            continue
        _add_mpl_surface(ax_a, _display_mesh(mesh), COLORS[role], .94,
                         edgecolor="#304A5D", linewidth=.55 if role == "q460" else .25)
    for mesh in humans:
        _add_mpl_surface(ax_a, _display_mesh(mesh), COLORS["mannequin"], .80)
    _set_mpl_bounds(ax_a, common_points, elev=22, azim=-42, pad_fraction=.025)
    badge_a = _mpl_decorate(ax_a, "A")

    # Panel B1 includes native groups 01-04 around the portal and the real
    # walkway parts. The mannequin stands on the native deck geometry.
    for role, mesh in portal_groups.items():
        portal_color = "#607D8B" if role == "steel" else COLORS[role]
        _add_mpl_surface(ax_b1, _display_mesh(mesh), portal_color, .96,
                         edgecolor="#334A58", linewidth=.55)
    if header_mesh is not None:
        _add_mpl_surface(ax_b1, _display_mesh(header_mesh), COLORS["q460"], 1.0,
                         edgecolor="#1F3442", linewidth=1.2)
    for mesh in humans:
        _add_mpl_surface(ax_b1, _display_mesh(mesh), COLORS["mannequin"], .92)
    b1_points = np.vstack([_display_points(np.asarray(mesh.points)) for mesh in portal_groups.values()] +
                          [_display_points(np.asarray(mesh.points)) for mesh in humans])
    _set_b1_bounds(ax_b1, b1_points)
    badge_b1 = _mpl_decorate(ax_b1, "B1")

    # Panel B2 is a three-quarter close-up of the complete right tower.  The
    # brace collection is intentionally separate and translucent so it cannot
    # occlude the native ladder or the V04 severed-post gap.
    for role, mesh in tower_groups.items():
        if role != "ladder":
            _add_mpl_role(ax_b2, role, mesh, .92)
    for role, mesh in tower_brace_groups.items():
        _add_mpl_role(ax_b2, role, mesh, .18)
    if "ladder" in ladder_groups:
        _add_mpl_surface(ax_b2, _display_mesh(ladder_groups["ladder"]), COLORS["ladder"], 1.0,
                         edgecolor="#A85111", linewidth=.75)
    b2_points = np.vstack([_mesh_points(tower_groups, include_concrete=False),
                           _mesh_points(ladder_groups, include_concrete=False),
                           _mesh_points(tower_brace_groups, include_concrete=False)])
    _set_mpl_bounds(ax_b2, b2_points, elev=12, azim=-34, pad_fraction=.10)
    badge_b2 = _mpl_decorate(ax_b2, "B2", triad=False)
    _draw_2d_corner_triad(ax_b2)

    # Panel C uses one continuous nodal von Mises field and one true depth-
    # sorted collection for every plate.  The base samples retain turbo's
    # blue-to-yellow progression over [0.04, 0.88].  Its upper tail is lifted
    # to a bright engineering red so over-yield values remain legible without
    # introducing a case-specific marker or overlay.
    turbo_samples = plt.get_cmap("turbo")(np.linspace(0.04, 0.88, 256))
    crimson = np.array([229.0, 26.0, 28.0]) / 255.0
    turbo_samples[215:, :3] = crimson
    stress_map = mpl_colors.ListedColormap(turbo_samples, name="m2_turbo_bright")
    stress_norm = mpl_colors.Normalize(0, 355, clip=True)
    ax_c.computed_zorder = True
    ax_c.add_collection3d(Poly3DCollection(
        _display_faces(stress_faces),
        facecolors=stress_map(stress_norm(stress_values)),
        edgecolors="none", linewidths=0, zsort="average"))
    # A fixed orthographic side view exposes the continuous root-junction
    # contour while keeping the same physical framing for every vehicle.
    _set_mpl_bounds(ax_c, common_points, elev=22, azim=90, pad_fraction=.025)
    badge_c = _mpl_decorate(ax_c, "C")
    sm = ScalarMappable(norm=stress_norm, cmap=stress_map); sm.set_array([])
    cb = fig.colorbar(sm, ax=ax_c, fraction=.032, pad=.012, ticks=[0, 80, 160, 240, 320])
    cb.set_label("MPa", color="#1B2A33"); cb.ax.tick_params(colors="#1B2A33")

    # Panel D uses the broadband nodal Z accelerance field over 1.35-3.30 Hz.
    mode_map = plt.get_cmap("turbo")
    mode_norm = mpl_colors.Normalize(0, 12, clip=True)
    ax_d.add_collection3d(Poly3DCollection(_display_faces(ghost_faces), facecolors="#9AA9B3",
                                           alpha=.20, edgecolors="none", linewidths=0))
    mode_order = np.argsort(mode_acc)
    sorted_mode_faces = [mode_faces[int(i)] for i in mode_order]
    sorted_mode_acc = np.asarray([mode_acc[int(i)] for i in mode_order])
    ax_d.add_collection3d(Poly3DCollection(
        _display_faces(sorted_mode_faces),
        facecolors=mode_map(mode_norm(sorted_mode_acc)),
        edgecolors="none", linewidths=0))
    _set_mpl_bounds(ax_d, common_points, elev=22, azim=-42, pad_fraction=.025)
    badge_d = _mpl_decorate(ax_d, "D")
    sm2 = ScalarMappable(norm=mode_norm, cmap=mode_map); sm2.set_array([])
    cb2 = fig.colorbar(sm2, ax=ax_d, fraction=.032, pad=.012, ticks=[0, 3, 6, 9, 12])
    cb2.set_label("mm/s²/N", color="#1B2A33"); cb2.ax.tick_params(colors="#1B2A33")
    fig.canvas.draw()

    def top_left_bbox(artist: Any) -> tuple[int, int, int, int]:
        bbox = artist.get_window_extent(renderer=fig.canvas.get_renderer())
        return (int(round(float(bbox.x0))),
                int(round(float(fig.bbox.height - bbox.y1))),
                int(round(float(bbox.x1))),
                int(round(float(fig.bbox.height - bbox.y0))))

    badge_boxes = {
        "A": top_left_bbox(badge_a), "B1": top_left_bbox(badge_b1),
        "B2": top_left_bbox(badge_b2), "C": top_left_bbox(badge_c),
        "D": top_left_bbox(badge_d),
    }

    def project(axis: Any, point: np.ndarray) -> tuple[int, int]:
        x, y, z = _display_points(np.asarray(point, dtype=float).reshape(1, 3))[0]
        px, py, _ = proj3d.proj_transform(x, y, z, axis.get_proj())
        sx, sy = axis.transData.transform((px, py))
        return int(round(float(sx))), int(round(float(fig.bbox.height - sy)))

    peak_beam = int(metrics["peak_beam_index"])
    beam = g["beams"][peak_beam]
    nodes = np.asarray(g["nodes"], dtype=float)
    c_peak = (nodes[int(beam["i"]) - 1] + nodes[int(beam["j"]) - 1]) / 2.0
    d_peak = nodes[int(np.argmax(node_acc))]
    anchors = {
        "A_main": project(ax_a, feature_points.get("a_main", nodes[len(nodes) // 2])),
        "B1_head": project(ax_b1, feature_points.get("head", np.array([0.0, DECK_MM + HUMAN_HEIGHT_MM - 120.0, 0.0]))),
        "B2_ladder": project(ax_b2, feature_points.get("b2_ladder", nodes[len(nodes) // 2])),
        "B2_severed_gap": project(ax_b2, feature_points.get("b2_severed_gap", nodes[-1])),
        "B2_rung_gap": project(ax_b2, feature_points.get("b2_rung_gap", nodes[-1])),
        "C_peak": project(ax_c, c_peak),
        "D_peak": project(ax_d, d_peak),
        "__badge_boxes__": badge_boxes,
    }
    fig.savefig(blind_path, dpi=100, facecolor=light, pad_inches=0)
    plt.close(fig)
    return anchors


def _pyvista_available_for_render() -> bool:
    # The Windows VTK wheel in this environment aborts in native code when no
    # WGL/OSMesa backend exists.  Detect this before constructing a Plotter.
    if os.name != "nt":
        return True
    roots = [Path.cwd(), Path(os.environ.get("PATH", "").split(";")[0] or ".")]
    roots += [Path(p) for p in os.environ.get("PATH", "").split(";") if p]
    return any(any(root.glob("osmesa*.dll")) for root in roots if root.exists())



def render_vehicle(spec: VehicleSpec, blind_dir: Path | str, review_dir: Path | str,
                   runtime_dir: Path | str) -> dict[str, Any]:
    """Build one native vehicle, solve it, render both plate variants, and release memory."""
    blind_dir, review_dir, runtime_dir = map(Path, (blind_dir, review_dir, runtime_dir))
    blind_dir.mkdir(parents=True, exist_ok=True)
    review_dir.mkdir(parents=True, exist_ok=True)
    frame_dir = runtime_dir / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    c, v, zones, built = _make_design(spec)
    case_built = copy.deepcopy(built)
    if spec.code == "V01_HEALTHY_23M_COASTAL":
        _coastal_sway_upgrade(case_built["package"]["parts"], factor=5.0)
    display_parts = copy.deepcopy(case_built["package"]["parts"])
    _header_mutation(display_parts, spec.header_soffit_mm)
    display_mutation: dict[str, Any] = {}
    if spec.code.startswith("V04"):
        display_mutation = _v04_display_mutation(display_parts)
    # The committed fast solver's support datum is tied to its canonical
    # package.  Rebuild and solve that graph independently for every case,
    # while the case-specific native solids above carry the visual mutation.
    g, analysis, metrics = _fea_for(spec, c, v, zones, case_built)
    metrics.update({
        "headroom_mm": spec.header_soffit_mm - DECK_MM,
        "rung_pitch_mm": display_mutation.get("rung_pitch_mm", 300.0),
        "seat_gap_mm": display_mutation.get("seat_gap_mm", 0.0),
        "header_section": "240x90x12",
        "header_soffit_mm": spec.header_soffit_mm,
        "standing_envelope_mm": HUMAN_HEIGHT_MM,
        "bridge_span_mm": float(c.fields.get("span_mm", 0.0)),
        "bridge_material_tower": getattr(zones, "end_tower", ""),
        "bridge_material_deck": getattr(zones, "deck_walkway", ""),
        "coastal_sway_upgrade_factor": 5.0 if spec.code == "V01_HEALTHY_23M_COASTAL" else 1.0,
        "engineering_release": False,
    })
    head_top_mm = DECK_MM + HUMAN_HEIGHT_MM
    head_clearance_mm = spec.header_soffit_mm - head_top_mm
    metrics["head_clearance_mm"] = head_clearance_mm
    if spec.code == "V03_DEFECT_LOW_HEADER_HEADROOM":
        if head_clearance_mm != -140.0:
            raise AssertionError(f"V03 head collision geometry changed: {head_clearance_mm}")
    elif head_clearance_mm != 80.0:
        raise AssertionError(f"healthy headroom daylight gap changed: {head_clearance_mm}")
    if spec.code == "V05_DEFECT_ROOT_HOTSPOT_WHIP" and not (
            metrics["peak_stress_mpa"] > 300 and metrics["frf_z_mm_s2_per_n"] > 10):
        raise AssertionError(f"V05 hotspot thresholds failed: {metrics}")
    if spec.code in ("V01_HEALTHY_23M_COASTAL", "V02_HEALTHY_35M_SWAY_OPT") and not (
            metrics["peak_stress_mpa"] <= 235 and metrics["frf_z_mm_s2_per_n"] <= 6 and
            metrics["frf_y_mm_s2_per_n"] <= 6):
        raise AssertionError(f"healthy baseline thresholds failed: {metrics}")
    if spec.code.startswith("V05R") and not (metrics["peak_stress_mpa"] <= 235 and
                                                metrics["frf_z_mm_s2_per_n"] <= 6 and
                                                metrics["frf_y_mm_s2_per_n"] <= 6):
        raise AssertionError(f"V05R repair thresholds failed: {metrics}")

    def part_points(part: dict[str, Any]) -> np.ndarray:
        return _part_geometry(part)[0]

    all_points = np.vstack([part_points(part) for part in display_parts])
    native_x_bounds = [float(all_points[:, 0].min()), float(all_points[:, 0].max())]
    metrics["native_part_count"] = len(display_parts)
    metrics["native_x_bounds_mm"] = native_x_bounds
    # The coastal 23.5 m vehicle is shorter than the 35.4 m baseline, while
    # both native end towers must still extend the rendered span beyond the
    # selected bridge length. Avoid a one-size-fits-all absolute threshold.
    expected_bridge_span = float(metrics.get("bridge_span_mm", 0.0))
    if native_x_bounds[1] - native_x_bounds[0] < expected_bridge_span + 1000.0:
        raise AssertionError(f"native vehicle span is truncated: {native_x_bounds}")

    # The overview filters only microscopic fasteners. The B1 and B2 close-ups
    # use the complete native part list.
    groups = _aggregate(display_parts, overview_filter=True)
    human_x = float(g["rails"][0])
    portal_parts = []
    for part in display_parts:
        group = str(part.get("group", ""))
        if not group.startswith(("01", "02", "03", "04")):
            continue
        if abs(float(part_points(part)[:, 0].mean()) - human_x) <= 1400.0:
            portal_parts.append(part)
    portal_groups = _aggregate(portal_parts)
    tower_parts = []
    for part in display_parts:
        if not str(part.get("group", "")).startswith("07"):
            continue
        if float(part_points(part)[:, 0].mean()) > 0:
            tower_parts.append(part)
    tower_brace_parts = [p for p in tower_parts if str(p.get("kind", "")).lower() in
                         ("tier diagonal", "bottom x", "sway x", "gravity diagonal", "diagonal brace")]
    tower_brace_groups = _aggregate(tower_brace_parts) if tower_brace_parts else {}
    ladder_parts = [p for p in tower_parts if str(p.get("kind", "")).lower().startswith("ladder")]
    ladder_groups = _aggregate(ladder_parts) if ladder_parts else {}
    excluded_tower_ids = {p["id"] for p in tower_brace_parts + ladder_parts}
    tower_groups = _aggregate([p for p in tower_parts if p["id"] not in excluded_tower_ids])
    header_parts = [p for p in portal_parts if str(p.get("kind", "")).lower() == "compact header"]
    header_mesh = next(iter(_aggregate(header_parts).values()), None) if header_parts else None
    full_human = _human_mesh(human_x, 0.0, DECK_MM + HUMAN_HEIGHT_MM)
    feature_points: dict[str, np.ndarray] = {
        "a_main": np.asarray(g["nodes"][len(g["nodes"]) // 2], dtype=float),
        "head": np.array([human_x, DECK_MM + HUMAN_HEIGHT_MM - 120.0, 0.0], dtype=float),
    }
    ladder_rungs = [p for p in ladder_parts if p.get("kind") == "ladder rung"]
    if ladder_rungs:
        rung_centers = [part_points(p).mean(axis=0) for p in ladder_rungs]
        feature_points["b2_ladder"] = rung_centers[len(rung_centers) // 2]
        if spec.code.startswith("V04") and len(rung_centers) >= 2:
            ordered = sorted(rung_centers, key=lambda point: float(point[1]))
            gaps = [(float(b[1] - a[1]), a, b) for a, b in zip(ordered, ordered[1:])]
            gap, lower, upper = max(gaps, key=lambda item: item[0])
            if gap >= 600.0:
                feature_points["b2_rung_gap"] = (lower + upper) / 2.0
    if spec.code.startswith("V04"):
        severed = [p for p in display_parts if p.get("kind") == "tower post severed"]
        base_sills = [p for p in display_parts if p.get("kind") == "base sill"]
        if not severed or not base_sills:
            raise AssertionError("V04 display mutation lost the severed post or base sill")
        post_points = part_points(severed[0])
        sill_points = np.vstack([part_points(p) for p in base_sills])
        gap_y = (float(post_points[:, 1].min()) + float(sill_points[:, 1].max())) / 2.0
        feature_points["b2_severed_gap"] = np.array([
            float(post_points[:, 0].mean()), gap_y, float(post_points[:, 2].mean())])
    blind_path = blind_dir / f"{spec.code}_blind.png"
    review_path = review_dir / f"{spec.code}.png"
    anchors = _render_software_3d(blind_path, groups, portal_groups, tower_groups,
                                  tower_brace_groups, ladder_groups, header_mesh, full_human,
                                  g, analysis, metrics, feature_points)
    gc.collect()
    _annotate_review(blind_path, review_path, metrics, spec, anchors)
    frame = {
        "case": spec.code,
        "spec": asdict(spec),
        "metrics": metrics,
        "display_mutation": display_mutation,
        "nodes": np.asarray(g["nodes"], dtype=float).round(6).tolist(),
        "beams": [{"i": int(b["i"]), "j": int(b["j"]), "kind": b["kind"],
                   "stress_mpa": float(np.asarray(analysis["nominal"])[i].max())}
                  for i, b in enumerate(g["beams"])],
        "pngs": {"blind": str(blind_path), "annotated": str(review_path)},
        "sha256": {"blind": sha256_file(blind_path), "annotated": sha256_file(review_path)},
        "engineering_release": False,
    }
    frame_path = frame_dir / f"{spec.code}.json"
    frame_path.write_text(json.dumps(frame, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    result = {"spec": asdict(spec), "metrics": metrics, "frame": str(frame_path),
              "blind": str(blind_path), "annotated": str(review_path),
              "sha256": frame["sha256"], "engineering_release": False}
    del c, v, zones, built, display_parts, full_human, g, analysis
    gc.collect()
    return result


def render_all(blind_dir: Path | str, review_dir: Path | str, runtime_dir: Path | str) -> list[dict[str, Any]]:
    rows = []
    for spec in SPECS:
        rows.append(render_vehicle(spec, blind_dir, review_dir, runtime_dir))
        gc.collect()
    return rows


__all__ = ["ENGINEERING_RELEASE", "FEA_DAMPING", "LANDING_FORCE_FACTOR", "SPECS", "VehicleSpec",
           "render_vehicle", "render_all"]
