"""Level-3 innovative joint extraction, SHELL181 APDL submodel compiler, and static linter.

Compiles deterministic, syntax-validated ANSYS 18.0 APDL ``SHELL181`` local
submodel scripts strictly following ``ansys-apdl-structural`` standards:
- Unit system locked to ``mm - N - MPa - tonne - s``.
- Storage paths strictly locked off ``C:`` drive (defaulting to
  ``E:\\ANSYS_APDL_Workspace\\runs\\<jobname>`` and ``E:\\ANSYS_APDL_Workspace\\tmp``).
- Zero hardcoded entity/node/area IDs for BCs, loads, section assignments, or readout.
- Zero legacy APDL fatigue commands (``FTCALC``/``FP``/``FS``).
- Never launches ANSYS, SolidWorks, or OCCT/CadQuery.
"""

from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

import numpy as np

from ..ansys_compiler import seal
from ..m1_physics.graph_dsl import Level3Graph, fabricate, stock_record
from ..m1_physics.reconstruct import validate_level3
from .schema import (
    ApdlLintReport,
    BoundaryDisplacementTransfer,
    CutBoundaryNodeDOF,
    DEFAULT_ANSYS_RUNS_DIR,
    DEFAULT_ANSYS_TMP_DIR,
    JOINT_KIND_HAUNCHED_FISHBELLY,
    JOINT_KIND_SPATIAL_XZ_STAY,
    MaterialElasticProps,
    SubmodelJointSpec,
    UNITS_MM_N_MPA_TONNE_S,
    require_non_c_drive_path,
)

_JOBNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
_HARDCODED_BC_RE = re.compile(
    r"^\s*(?:D|DA|DK|DL|F|FK|SF|SFA|SFL)\s*,\s*\d+\b", re.IGNORECASE
)
_LEGACY_FATIGUE_RE = re.compile(
    r"^\s*(?:FTCALC|FP|FS|FSNODE|FSSECT|FTWRITE|FL|FE)\s*(?:,|$)", re.IGNORECASE
)
_C_DRIVE_RE = re.compile(r"(?:^|[\s,'\"=(])(?:\\\\[?.]\\)?[Cc]:[/\\]")


def _part_centreline(part: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    shape = part["shape"]
    typ, first, direction = shape[0], shape[1], shape[2]
    arr = np.asarray(first, dtype=float)
    a = arr if typ in ("block", "round") else arr.mean(axis=0)
    return a, a + np.asarray(direction, dtype=float)


def _material_props_from_registry(spec: Level3Graph, grade: str) -> MaterialElasticProps:
    reg = spec.registry()
    if grade not in reg:
        raise ValueError(f"material grade {grade!r} not found in Level3Graph registry")
    m = reg[grade]
    return MaterialElasticProps(
        grade=grade,
        family=str(m.family),
        E_mpa=float(m.E_mpa),
        nu=float(m.nu),
        rho_t_mm3=float(m.rho_t_mm3),
        fy_mpa=float(m.fy_mpa),
        allowable_mpa=float(m.allowable_mpa),
        haz_factor=float(m.haz_factor),
    )


def _weld_leg_for_thicknesses(t_primary: float, t_secondary: float) -> float:
    t_min = min(float(t_primary), float(t_secondary))
    # Structural fillet weld leg conservatively bounded inside [3.0, t_min]
    leg = round(min(t_min, max(3.0, 0.8 * t_min)), 2)
    return float(leg)


def _toe_mesh_size(plate_thickness_mm: float) -> float:
    # 0.2 * t <= 0.4 * t guarantees clean node placement on 0.4t / 1.0t / 1.4t lines
    return round(0.2 * float(plate_thickness_mm), 4)


def extract_innovative_joints(spec: Level3Graph) -> tuple[SubmodelJointSpec, ...]:
    """Extract Level-3 innovative ``SHELL181`` joint submodel specs from a ``Level3Graph``.

    Identifies and extracts the two Level-3 innovative joint families:
    - ``haunched_fishbelly_root_portal``: when ``framing_mode`` is ``fish_belly``
      or ``haunched_root`` with ``root_depth_delta_mm > 0`` (e.g. ``M1_L3_FISHBELLY_35_4M``).
    - ``spatial_xz_portal_stay_node``: when ``portal_stays == "spatial_xz"``
      (e.g. ``M1_L3_STAY_WIDE_45_2M``, ``M1_L3_ASYM_HYBRID_36M``, ``M1_L3_FISHBELLY_35_4M``).
    """
    if not isinstance(spec, Level3Graph):
        raise TypeError(
            f"extract_innovative_joints requires Level3Graph, got {type(spec).__name__}"
        )

    cfg = validate_level3(spec)
    graph_sha = seal(stock_record(spec))
    _, fabricated = fabricate(spec)
    parts = fabricated["parts"]
    zones_map = dict(spec.zones)
    zone_pairs = tuple(sorted((str(k), str(v)) for k, v in zones_map.items()))

    rail_x = float(min(spec.rails.positions))
    truss_z = -650.0

    # Locate real fabricated portal leg & upper root chord near (rail_x, truss_z)
    portal_legs = [
        p
        for p in parts
        if p.get("kind") == "portal leg"
        and abs(_part_centreline(p)[0][0] - rail_x) < 150.0
        and _part_centreline(p)[0][2] < 0.0
    ]
    upper_root_chords = [
        p
        for p in parts
        if p.get("kind") == "root chord"
        and _part_centreline(p)[0][2] < 0.0
        and (_part_centreline(p)[0][1] + _part_centreline(p)[1][1]) / 2.0 > -1500.0
    ]

    if upper_root_chords:
        a_rc, b_rc = _part_centreline(upper_root_chords[0])
        t_param = (
            0.0
            if abs(b_rc[0] - a_rc[0]) < 1e-9
            else float(np.clip((rail_x - a_rc[0]) / (b_rc[0] - a_rc[0]), 0.0, 1.0))
        )
        origin_pt = a_rc + t_param * (b_rc - a_rc)
        origin_xyz = (
            round(float(origin_pt[0]), 3),
            round(float(origin_pt[1]), 3),
            round(float(origin_pt[2]), 3),
        )
    else:
        origin_xyz = (round(rail_x, 3), -980.0, truss_z)

    if portal_legs:
        leg_a, leg_b = _part_centreline(portal_legs[0])
        leg_len = float(abs(leg_b[1] - leg_a[1]))
    else:
        leg_len = 550.0

    chord_h, chord_w, chord_t = (float(x) for x in spec.root)
    leg_h, leg_w, leg_t = (float(x) for x in spec.leg)
    stay_h, stay_w, stay_t = (float(x) for x in spec.stay_section)

    joints: list[SubmodelJointSpec] = []

    # (a) Haunched / Fish-belly Root-Portal Junction
    if cfg["framing_mode"] in ("fish_belly", "haunched_root") and cfg["root_depth_delta_mm"] > 0.0:
        mat_grade = str(zones_map.get("root_truss", "Q355B"))
        mat_props = _material_props_from_registry(spec, mat_grade)
        haunch_drop = round(min(220.0, max(80.0, 0.45 * float(cfg["root_depth_delta_mm"]))), 3)
        cut_half_x = round(max(360.0, 2.5 * chord_h, leg_h / 2.0 + 18.0 * chord_t), 3)
        leg_cut_top = round(min(360.0, max(220.0, 0.55 * leg_len)), 3)
        cut_bounds = (
            (-cut_half_x, round(-(chord_h / 2.0 + haunch_drop), 3), round(-chord_w / 2.0, 3)),
            (cut_half_x, round(chord_h / 2.0 + leg_cut_top, 3), round(chord_w / 2.0, 3)),
        )
        weld_leg = _weld_leg_for_thicknesses(chord_t, leg_t)
        mesh_toe = _toe_mesh_size(chord_t)
        collar_t = round(max(chord_t, leg_t, float(spec.doubler or 0.0)), 3)
        joints.append(
            SubmodelJointSpec(
                design_id=spec.name,
                structural_graph_sha256=graph_sha,
                joint_kind=JOINT_KIND_HAUNCHED_FISHBELLY,
                cut_plane_bounds_mm=cut_bounds,
                plate_thickness_mm=chord_t,
                weld_leg_mm=weld_leg,
                material_grade=mat_grade,
                mesh_size_mm=mesh_toe,
                units=UNITS_MM_N_MPA_TONNE_S,
                joint_id=f"{spec.name}__{JOINT_KIND_HAUNCHED_FISHBELLY}",
                joint_origin_global_mm=origin_xyz,
                chord_section_mm=(chord_h, chord_w, chord_t),
                branch_section_mm=(leg_h, leg_w, leg_t),
                secondary_thickness_mm=leg_t,
                collar_or_haunch_thickness_mm=collar_t,
                haunch_depth_delta_mm=float(cfg["root_depth_delta_mm"]),
                portal_stay_mode=str(cfg["portal_stays"]),
                stay_angle_deg=45.0,
                material_props=mat_props,
                zone_materials=zone_pairs,
                engineering_release=False,
            )
        )

    # (b) Spatial X-Z Portal Stay Node (with face-seat collar)
    if cfg["portal_stays"] == "spatial_xz":
        mat_grade = str(zones_map.get("portal", "Q355B"))
        mat_props = _material_props_from_registry(spec, mat_grade)
        stays = [
            p
            for p in parts
            if p.get("kind") == "portal stay"
            and p.get("portal_stay_mode") == "transverse_x"
            and _part_centreline(p)[0][2] < 0.0
        ]
        if stays:
            sa, sb = _part_centreline(stays[0])
            dv = sb - sa
            stay_angle = float(
                np.degrees(math.atan2(abs(float(dv[1])), max(1e-6, abs(float(dv[0])))))
            )
            stay_angle = round(float(np.clip(stay_angle, 20.0, 75.0)), 2)
        else:
            stay_angle = 48.0

        cut_half_x = round(max(400.0, 2.5 * chord_h, leg_h / 2.0 + stay_h + 18.0 * chord_t), 3)
        leg_cut_top = round(min(360.0, max(240.0, 0.55 * leg_len)), 3)
        z_stay_stub = round(max(140.0, 2.2 * stay_w), 3)
        cut_bounds = (
            (-cut_half_x, round(-chord_h / 2.0, 3), round(-(chord_w / 2.0 + z_stay_stub), 3)),
            (cut_half_x, round(chord_h / 2.0 + leg_cut_top, 3), round(chord_w / 2.0, 3)),
        )
        weld_leg = _weld_leg_for_thicknesses(chord_t, stay_t)
        mesh_toe = _toe_mesh_size(chord_t)
        collar_t = round(max(stay_t, min(chord_t, 12.0)), 3)
        joints.append(
            SubmodelJointSpec(
                design_id=spec.name,
                structural_graph_sha256=graph_sha,
                joint_kind=JOINT_KIND_SPATIAL_XZ_STAY,
                cut_plane_bounds_mm=cut_bounds,
                plate_thickness_mm=chord_t,
                weld_leg_mm=weld_leg,
                material_grade=mat_grade,
                mesh_size_mm=mesh_toe,
                units=UNITS_MM_N_MPA_TONNE_S,
                joint_id=f"{spec.name}__{JOINT_KIND_SPATIAL_XZ_STAY}",
                joint_origin_global_mm=origin_xyz,
                chord_section_mm=(chord_h, chord_w, chord_t),
                branch_section_mm=(stay_h, stay_w, stay_t),
                secondary_thickness_mm=stay_t,
                collar_or_haunch_thickness_mm=collar_t,
                haunch_depth_delta_mm=float(cfg["root_depth_delta_mm"]),
                portal_stay_mode="spatial_xz",
                stay_angle_deg=stay_angle,
                material_props=mat_props,
                zone_materials=zone_pairs,
                engineering_release=False,
            )
        )

    if not joints:
        raise ValueError(
            f"Level3Graph {spec.name!r} exposes neither haunched/fishbelly root portal "
            f"nor spatial_xz portal stay innovative joints"
        )
    return tuple(joints)


def default_boundary_transfer(
    joint_spec: SubmodelJointSpec,
    *,
    load_case_id: str = "LC1_OPERATING_SCREENING",
    chord_right_ux_mm: float = 0.25,
    chord_right_uy_mm: float = -1.20,
    chord_right_rotz_rad: float = -0.0018,
    leg_top_uy_mm: float = -0.35,
    leg_top_ux_mm: float = 0.15,
    stay_z_uz_mm: float = -0.18,
) -> BoundaryDisplacementTransfer:
    """Create a geometrically consistent 6-DOF cut-boundary transfer payload for a joint."""
    (xmin, ymin, zmin), (xmax, ymax, zmax) = joint_spec.cut_plane_bounds_mm
    chord_h, chord_w, _ = joint_spec.chord_section_mm
    hy_c = chord_h / 2.0
    hz_c = chord_w / 2.0

    stations: list[CutBoundaryNodeDOF] = [
        CutBoundaryNodeDOF(
            station_name="CM_CUT_CHORD_L",
            cut_axis="X",
            cut_coord_mm=float(xmin),
            center_mm=(float(xmin), 0.0, 0.0),
            ux_mm=0.0,
            uy_mm=0.0,
            uz_mm=0.0,
            rotx_rad=0.0,
            roty_rad=0.0,
            rotz_rad=0.0,
            bounding_box_mm=((xmin - 1.0, -hy_c - 1.0, -hz_c - 1.0), (xmin + 1.0, hy_c + 1.0, hz_c + 1.0)),
        ),
        CutBoundaryNodeDOF(
            station_name="CM_CUT_CHORD_R",
            cut_axis="X",
            cut_coord_mm=float(xmax),
            center_mm=(float(xmax), 0.0, 0.0),
            ux_mm=float(chord_right_ux_mm),
            uy_mm=float(chord_right_uy_mm),
            uz_mm=0.0,
            rotx_rad=0.0,
            roty_rad=0.0,
            rotz_rad=float(chord_right_rotz_rad),
            bounding_box_mm=((xmax - 1.0, -hy_c - 1.0, -hz_c - 1.0), (xmax + 1.0, hy_c + 1.0, hz_c + 1.0)),
        ),
        CutBoundaryNodeDOF(
            station_name="CM_CUT_LEG_TOP",
            cut_axis="Y",
            cut_coord_mm=float(ymax),
            center_mm=(0.0, float(ymax), 0.0),
            ux_mm=float(leg_top_ux_mm),
            uy_mm=float(leg_top_uy_mm),
            uz_mm=0.0,
            rotx_rad=0.0,
            roty_rad=0.0,
            rotz_rad=float(0.5 * chord_right_rotz_rad),
            bounding_box_mm=((xmin - 1.0, ymax - 1.0, -hz_c - 1.0), (xmax + 1.0, ymax + 1.0, hz_c + 1.0)),
        ),
    ]

    if joint_spec.joint_kind == JOINT_KIND_SPATIAL_XZ_STAY:
        stations.append(
            CutBoundaryNodeDOF(
                station_name="CM_CUT_STAY_Z",
                cut_axis="Z",
                cut_coord_mm=float(zmin),
                center_mm=(0.0, 0.0, float(zmin)),
                ux_mm=float(0.25 * leg_top_ux_mm),
                uy_mm=float(0.5 * leg_top_uy_mm),
                uz_mm=float(stay_z_uz_mm),
                rotx_rad=0.0004,
                roty_rad=0.0,
                rotz_rad=0.0,
                bounding_box_mm=((xmin - 1.0, ymin - 1.0, zmin - 1.0), (xmax + 1.0, ymax + 1.0, zmin + 1.0)),
            )
        )

    return BoundaryDisplacementTransfer(
        design_id=joint_spec.design_id,
        structural_graph_sha256=joint_spec.structural_graph_sha256,
        load_case_id=load_case_id,
        stations=tuple(stations),
        global_model_source="BEAM188_GLOBAL_TRANSFER",
        units=UNITS_MM_N_MPA_TONNE_S,
        engineering_release=False,
    )


def _resolve_material_constants(joint_spec: SubmodelJointSpec) -> tuple[float, float, float, float]:
    if joint_spec.material_props is not None:
        mp = joint_spec.material_props
        return mp.E_mpa, mp.nu, mp.rho_t_mm3, mp.fy_mpa
    defaults = {
        "Q355B": (206000.0, 0.30, 7.85e-9, 355.0),
        "Q460C": (206000.0, 0.30, 7.85e-9, 460.0),
        "Q235B": (206000.0, 0.30, 7.85e-9, 235.0),
        "6082-T6": (70000.0, 0.33, 2.70e-9, 250.0),
    }
    if joint_spec.material_grade in defaults:
        return defaults[joint_spec.material_grade]
    raise ValueError(
        f"material_props missing for custom grade {joint_spec.material_grade!r}; "
        "supply MaterialElasticProps on SubmodelJointSpec"
    )


def _fmt(val: float) -> str:
    return f"{float(val):.6G}" if abs(float(val)) >= 1e-4 or val == 0.0 else f"{float(val):.6E}"


def _emit_quad_area_lines(
    p1: tuple[str, str, str],
    p2: tuple[str, str, str],
    p3: tuple[str, str, str],
    p4: tuple[str, str, str],
) -> list[str]:
    return [
        f"K,,{p1[0]},{p1[1]},{p1[2]}",
        "*GET,K_A,KP,0,NUM,MAX",
        f"K,,{p2[0]},{p2[1]},{p2[2]}",
        "*GET,K_B,KP,0,NUM,MAX",
        f"K,,{p3[0]},{p3[1]},{p3[2]}",
        "*GET,K_C,KP,0,NUM,MAX",
        f"K,,{p4[0]},{p4[1]},{p4[2]}",
        "*GET,K_D,KP,0,NUM,MAX",
        "A,K_A,K_B,K_C,K_D",
    ]


def compile_shell181_apdl(
    joint_spec: SubmodelJointSpec,
    boundary_transfer: BoundaryDisplacementTransfer,
    *,
    jobname: str,
    workdir: str | Path | None = None,
    tmpdir: str | Path | None = None,
) -> str:
    """Compile a deterministic, syntax-validated ANSYS 18.0 APDL ``SHELL181`` submodel script."""
    if not _JOBNAME_RE.match(jobname):
        raise ValueError(
            f"jobname must match ^[A-Za-z][A-Za-z0-9_-]{{0,31}}$, got {jobname!r}"
        )
    if boundary_transfer.design_id != joint_spec.design_id:
        raise ValueError(
            f"design_id mismatch: joint_spec={joint_spec.design_id!r}, "
            f"boundary_transfer={boundary_transfer.design_id!r}"
        )
    if boundary_transfer.structural_graph_sha256 != joint_spec.structural_graph_sha256:
        raise ValueError("structural_graph_sha256 mismatch between joint_spec and boundary_transfer")

    resolved_workdir = require_non_c_drive_path(
        Path(DEFAULT_ANSYS_RUNS_DIR) / jobname if workdir is None else workdir,
        label="workdir",
    )
    resolved_tmpdir = require_non_c_drive_path(
        DEFAULT_ANSYS_TMP_DIR if tmpdir is None else tmpdir,
        label="tmpdir",
    )

    mat_ex, mat_nu, mat_dens, mat_fy = _resolve_material_constants(joint_spec)
    (xmin, ymin, zmin), (xmax, ymax, zmax) = joint_spec.cut_plane_bounds_mm
    chord_h, chord_w, chord_t = joint_spec.chord_section_mm
    branch_h, branch_w, branch_t = joint_spec.branch_section_mm
    t_plate = float(joint_spec.plate_thickness_mm)
    t_branch = float(joint_spec.secondary_thickness_mm)
    t_collar = float(joint_spec.collar_or_haunch_thickness_mm)
    weld_leg = float(joint_spec.weld_leg_mm)
    mesh_toe = float(joint_spec.mesh_size_mm)
    mesh_far = round(max(mesh_toe * 4.0, min(20.0, chord_w / 4.0)), 4)
    # Keep TOL_LOC <= 0.02 * t so 0.9t and 1.0t lines (0.1t apart) never collide
    tol_loc = round(min(0.05, 0.02 * t_plate), 4)

    hy_c = chord_h / 2.0
    hz_c = chord_w / 2.0
    # Portal leg footprint in X/Z on chord crown
    hx_leg = min(branch_h / 2.0 if joint_spec.joint_kind == JOINT_KIND_HAUNCHED_FISHBELLY else 60.0, 0.35 * xmax)
    hz_leg = min(branch_w / 2.0 if joint_spec.joint_kind == JOINT_KIND_HAUNCHED_FISHBELLY else hz_c, hz_c)

    # Weld toe on chord crown along +X (and explicit IIW 0.4t / 0.9t / 1.0t / 1.4t stations)
    x_toe = round(hx_leg + weld_leg, 4)
    x_04t = round(x_toe + 0.4 * t_plate, 4)
    x_09t = round(x_toe + 0.9 * t_plate, 4)
    x_10t = round(x_toe + 1.0 * t_plate, 4)
    x_14t = round(x_toe + 1.4 * t_plate, 4)
    hx_detail = round(min(xmax - 40.0, max(x_14t + 40.0, hx_leg + 120.0)), 4)
    if x_14t >= xmax - 20.0:
        raise ValueError(
            f"cut_plane_bounds_mm xmax ({xmax}) too small for 1.4t hotspot path ({x_14t})"
        )

    # Strictly sorted, unique X-grid stations for conformal chord shell strips
    raw_x_grid = [
        float(xmin),
        -hx_detail,
        -x_14t,
        -x_toe,
        -hx_leg,
        hx_leg,
        x_toe,
        x_04t,
        x_09t,
        x_10t,
        x_14t,
        hx_detail,
        float(xmax),
    ]
    x_grid: list[float] = []
    for val in sorted(raw_x_grid):
        if not x_grid or val - x_grid[-1] > 4.0 * tol_loc:
            x_grid.append(round(val, 4))

    kind_tag = (
        "haunch_root"
        if joint_spec.joint_kind == JOINT_KIND_HAUNCHED_FISHBELLY
        else "spatial_stay"
    )
    title_str = f"{joint_spec.design_id[:24]} {kind_tag} | engineering_release: false"

    lines: list[str] = [
        "! ============================================================================",
        "! ANSYS 18.0 Mechanical APDL SHELL181 Local Submodel Script",
        "! Unit System       : mm - N - MPa - tonne - s",
        "! Reference Steel   : E = 2.06E5 MPa, nu = 0.30, rho = 7.85E-9 tonne/mm^3",
        f"! Design ID         : {joint_spec.design_id}",
        f"! Graph SHA-256     : {joint_spec.structural_graph_sha256}",
        f"! Joint Kind        : {joint_spec.joint_kind}",
        f"! Joint Origin (mm) : {joint_spec.joint_origin_global_mm}",
        f"! Material Grade    : {joint_spec.material_grade}",
        f"! Load Case         : {boundary_transfer.load_case_id}",
        f"! Workdir (E-drive) : {resolved_workdir}",
        f"! Tmpdir  (E-drive) : {resolved_tmpdir}",
        "! engineering_release: false",
        "! ============================================================================",
        "FINISH",
        "/CLEAR,NOSTART",
        f"/FILNAME,{jobname},0",
        f"/TITLE,{title_str}",
        "",
        "! --- 1. Consolidated Model Parameters (mm - N - MPa - tonne - s) ---",
        f"ENG_REL      = 0",
        f"X_MIN        = {_fmt(xmin)}",
        f"X_MAX        = {_fmt(xmax)}",
        f"Y_MIN        = {_fmt(ymin)}",
        f"Y_MAX        = {_fmt(ymax)}",
        f"Z_MIN        = {_fmt(zmin)}",
        f"Z_MAX        = {_fmt(zmax)}",
        f"H_CHORD      = {_fmt(chord_h)}",
        f"W_CHORD      = {_fmt(chord_w)}",
        f"HY_C         = {_fmt(hy_c)}",
        f"HZ_C         = {_fmt(hz_c)}",
        f"HX_LEG       = {_fmt(hx_leg)}",
        f"HZ_LEG       = {_fmt(hz_leg)}",
        f"HX_DETAIL    = {_fmt(hx_detail)}",
        f"T_CHORD      = {_fmt(t_plate)}",
        f"T_BRANCH     = {_fmt(t_branch)}",
        f"T_COLLAR     = {_fmt(t_collar)}",
        f"WELD_LEG     = {_fmt(weld_leg)}",
        f"TOE_X0       = {_fmt(x_toe)}",
        f"TOE_X_04T    = {_fmt(x_04t)}",
        f"TOE_X_09T    = {_fmt(x_09t)}",
        f"TOE_X_10T    = {_fmt(x_10t)}",
        f"TOE_X_14T    = {_fmt(x_14t)}",
        f"TOE_Y_REF    = {_fmt(hy_c)}",
        f"TOE_Z_HALF   = {_fmt(0.5 * hz_leg)}",
        f"MESH_TOE     = {_fmt(mesh_toe)}",
        f"MESH_FAR     = {_fmt(mesh_far)}",
        f"TOL_LOC      = {_fmt(tol_loc)}",
        f"MAT_EX       = {_fmt(mat_ex)}",
        f"MAT_PRXY     = {_fmt(mat_nu)}",
        f"MAT_DENS     = {mat_dens:.6E}",
        f"MAT_FY       = {_fmt(mat_fy)}",
    ]

    if joint_spec.joint_kind == JOINT_KIND_HAUNCHED_FISHBELLY:
        haunch_drop = max(20.0, round(abs(ymin) - hy_c, 4))
        haunch_nose = round(max(12.0, 0.25 * haunch_drop), 4)
        lines.extend(
            [
                f"HAUNCH_DROP  = {_fmt(haunch_drop)}",
                f"HAUNCH_NOSE  = {_fmt(haunch_nose)}",
                f"Y_HAUNCH_BOT = {_fmt(-(hy_c + haunch_drop))}",
                f"Y_HAUNCH_END = {_fmt(-(hy_c + haunch_nose))}",
            ]
        )
    else:
        z_stay_len = max(40.0, round(abs(zmin) - hz_c, 4))
        hx_stay = round(min(hx_leg, max(20.0, branch_h / 2.0)), 4)
        hy_stay = round(min(hy_c, max(20.0, branch_w / 2.0)), 4)
        lines.extend(
            [
                f"STAY_ANG_DEG = {_fmt(joint_spec.stay_angle_deg)}",
                f"Z_STAY_END   = {_fmt(-(hz_c + z_stay_len))}",
                f"Z_COLLAR_END = {_fmt(-(hz_c + 24.0))}",
                f"HX_STAY      = {_fmt(hx_stay)}",
                f"HY_STAY      = {_fmt(hy_stay)}",
            ]
        )

    lines.append("")
    lines.append("! --- 1b. Global BEAM188 6-DOF Cut-Boundary Transfer Parameters ---")
    for idx, st in enumerate(boundary_transfer.stations, 1):
        lines.extend(
            [
                f"! Station {idx}: {st.station_name} (axis={st.cut_axis}, coord={_fmt(st.cut_coord_mm)} mm)",
                f"CUT_C_{idx}  = {_fmt(st.cut_coord_mm)}",
                f"CX_{idx}     = {_fmt(st.center_mm[0])}",
                f"CY_{idx}     = {_fmt(st.center_mm[1])}",
                f"CZ_{idx}     = {_fmt(st.center_mm[2])}",
                f"UX_{idx}     = {st.ux_mm:.8E}",
                f"UY_{idx}     = {st.uy_mm:.8E}",
                f"UZ_{idx}     = {st.uz_mm:.8E}",
                f"ROTX_{idx}   = {st.rotx_rad:.8E}",
                f"ROTY_{idx}   = {st.roty_rad:.8E}",
                f"ROTZ_{idx}   = {st.rotz_rad:.8E}",
            ]
        )

    lines.extend(
        [
            "",
            "! --- 2. Pre-Processing (/PREP7): SHELL181 Geometry, Sections & Refined Mesh ---",
            "/PREP7",
            "ET,1,SHELL181",
            "KEYOPT,1,3,2",
            "KEYOPT,1,8,2",
            "MP,EX,1,MAT_EX",
            "MP,PRXY,1,MAT_PRXY",
            "MP,DENS,1,MAT_DENS",
            "SECTYPE,1,SHELL,,CHORD_WALL",
            "SECDATA,T_CHORD,1,0.0,5",
            "SECOFFSET,MID",
            "SECTYPE,2,SHELL,,BRANCH_WALL",
            "SECDATA,T_BRANCH,1,0.0,5",
            "SECOFFSET,MID",
            "SECTYPE,3,SHELL,,DETAIL_PLATE",
            "SECDATA,T_COLLAR,1,0.0,5",
            "SECOFFSET,MID",
            "",
            "! Conformal X-station grid placing explicit lines at 0.4t, 0.9t, 1.0t, 1.4t",
            f"N_XGRID = {len(x_grid)}",
            f"*DIM,X_GRID,ARRAY,{len(x_grid)}",
        ]
    )
    for gi, gx in enumerate(x_grid, 1):
        lines.append(f"X_GRID({gi}) = {_fmt(gx)}")

    lines.extend(
        [
            "*DO,IX,1,N_XGRID-1",
            "  XA = X_GRID(IX)",
            "  XB = X_GRID(IX+1)",
            "  ! Chord crown (Y = +HY_C)",
            *_emit_quad_area_lines(
                ("XA", "HY_C", "-HZ_C"),
                ("XB", "HY_C", "-HZ_C"),
                ("XB", "HY_C", "HZ_C"),
                ("XA", "HY_C", "HZ_C"),
            ),
            "  ! Chord floor (Y = -HY_C)",
            *_emit_quad_area_lines(
                ("XA", "-HY_C", "-HZ_C"),
                ("XB", "-HY_C", "-HZ_C"),
                ("XB", "-HY_C", "HZ_C"),
                ("XA", "-HY_C", "HZ_C"),
            ),
            "  ! Chord +Z web wall",
            *_emit_quad_area_lines(
                ("XA", "-HY_C", "HZ_C"),
                ("XB", "-HY_C", "HZ_C"),
                ("XB", "HY_C", "HZ_C"),
                ("XA", "HY_C", "HZ_C"),
            ),
            "  ! Chord -Z web wall",
            *_emit_quad_area_lines(
                ("XA", "-HY_C", "-HZ_C"),
                ("XB", "-HY_C", "-HZ_C"),
                ("XB", "HY_C", "-HZ_C"),
                ("XA", "HY_C", "-HZ_C"),
            ),
            "*ENDDO",
            "",
            "! Vertical portal leg shell walls rising from chord crown (Y = +HY_C to Y_MAX)",
            *_emit_quad_area_lines(
                ("-HX_LEG", "HY_C", "-HZ_C"),
                ("HX_LEG", "HY_C", "-HZ_C"),
                ("HX_LEG", "Y_MAX", "-HZ_C"),
                ("-HX_LEG", "Y_MAX", "-HZ_C"),
            ),
            *_emit_quad_area_lines(
                ("-HX_LEG", "HY_C", "HZ_C"),
                ("HX_LEG", "HY_C", "HZ_C"),
                ("HX_LEG", "Y_MAX", "HZ_C"),
                ("-HX_LEG", "Y_MAX", "HZ_C"),
            ),
            *_emit_quad_area_lines(
                ("-HX_LEG", "HY_C", "-HZ_C"),
                ("-HX_LEG", "HY_C", "HZ_C"),
                ("-HX_LEG", "Y_MAX", "HZ_C"),
                ("-HX_LEG", "Y_MAX", "-HZ_C"),
            ),
            *_emit_quad_area_lines(
                ("HX_LEG", "HY_C", "-HZ_C"),
                ("HX_LEG", "HY_C", "HZ_C"),
                ("HX_LEG", "Y_MAX", "HZ_C"),
                ("HX_LEG", "Y_MAX", "-HZ_C"),
            ),
        ]
    )

    if joint_spec.joint_kind == JOINT_KIND_HAUNCHED_FISHBELLY:
        # Build conformal strip-by-strip haunch transition webs & bottom flange
        # aligned with X_GRID stations inside [-HX_DETAIL, +HX_DETAIL].
        haunch_indices = [
            i
            for i in range(len(x_grid) - 1)
            if x_grid[i] >= -hx_detail - tol_loc and x_grid[i + 1] <= hx_detail + tol_loc
        ]
        lines.extend(
            [
                "",
                "! Conformal haunched / fish-belly root transition webs & bottom flange",
            ]
        )
        for hi in haunch_indices:
            xa_val, xb_val = x_grid[hi], x_grid[hi + 1]
            span_taper = max(1.0, hx_detail - hx_leg)
            frac_a = max(0.0, min(1.0, (abs(xa_val) - hx_leg) / span_taper))
            frac_b = max(0.0, min(1.0, (abs(xb_val) - hx_leg) / span_taper))
            ya_expr = (
                "Y_HAUNCH_BOT"
                if frac_a <= 1e-9
                else f"Y_HAUNCH_BOT+({_fmt(frac_a)})*(Y_HAUNCH_END-Y_HAUNCH_BOT)"
            )
            yb_expr = (
                "Y_HAUNCH_BOT"
                if frac_b <= 1e-9
                else f"Y_HAUNCH_BOT+({_fmt(frac_b)})*(Y_HAUNCH_END-Y_HAUNCH_BOT)"
            )
            xa_s, xb_s = f"X_GRID({hi + 1})", f"X_GRID({hi + 2})"
            lines.extend(
                [
                    *_emit_quad_area_lines(
                        (xa_s, "-HY_C", "-HZ_C"),
                        (xb_s, "-HY_C", "-HZ_C"),
                        (xb_s, yb_expr, "-HZ_C"),
                        (xa_s, ya_expr, "-HZ_C"),
                    ),
                    *_emit_quad_area_lines(
                        (xa_s, "-HY_C", "HZ_C"),
                        (xb_s, "-HY_C", "HZ_C"),
                        (xb_s, yb_expr, "HZ_C"),
                        (xa_s, ya_expr, "HZ_C"),
                    ),
                    *_emit_quad_area_lines(
                        (xa_s, ya_expr, "-HZ_C"),
                        (xb_s, yb_expr, "-HZ_C"),
                        (xb_s, yb_expr, "HZ_C"),
                        (xa_s, ya_expr, "HZ_C"),
                    ),
                ]
            )
    else:
        lines.extend(
            [
                "",
                "! Spatial X-Z stay face-seat collar & longitudinal-Z stay stub",
                *_emit_quad_area_lines(
                    ("-HX_LEG", "HY_C", "-HZ_C"),
                    ("HX_LEG", "HY_C", "-HZ_C"),
                    ("HX_LEG", "HY_C", "Z_COLLAR_END"),
                    ("-HX_LEG", "HY_C", "Z_COLLAR_END"),
                ),
                *_emit_quad_area_lines(
                    ("-HX_LEG", "-HY_C", "-HZ_C"),
                    ("HX_LEG", "-HY_C", "-HZ_C"),
                    ("HX_LEG", "-HY_C", "Z_COLLAR_END"),
                    ("-HX_LEG", "-HY_C", "Z_COLLAR_END"),
                ),
                *_emit_quad_area_lines(
                    ("-HX_LEG", "-HY_C", "-HZ_C"),
                    ("-HX_LEG", "HY_C", "-HZ_C"),
                    ("-HX_LEG", "HY_C", "Z_COLLAR_END"),
                    ("-HX_LEG", "-HY_C", "Z_COLLAR_END"),
                ),
                *_emit_quad_area_lines(
                    ("HX_LEG", "-HY_C", "-HZ_C"),
                    ("HX_LEG", "HY_C", "-HZ_C"),
                    ("HX_LEG", "HY_C", "Z_COLLAR_END"),
                    ("HX_LEG", "-HY_C", "Z_COLLAR_END"),
                ),
                "! Longitudinal-Z stay stub extending from collar to Z_STAY_END",
                *_emit_quad_area_lines(
                    ("-HX_LEG", "HY_C", "Z_COLLAR_END"),
                    ("HX_LEG", "HY_C", "Z_COLLAR_END"),
                    ("HX_LEG", "HY_C", "Z_STAY_END"),
                    ("-HX_LEG", "HY_C", "Z_STAY_END"),
                ),
                *_emit_quad_area_lines(
                    ("-HX_LEG", "-HY_C", "Z_COLLAR_END"),
                    ("HX_LEG", "-HY_C", "Z_COLLAR_END"),
                    ("HX_LEG", "-HY_C", "Z_STAY_END"),
                    ("-HX_LEG", "-HY_C", "Z_STAY_END"),
                ),
                *_emit_quad_area_lines(
                    ("-HX_LEG", "-HY_C", "Z_COLLAR_END"),
                    ("-HX_LEG", "HY_C", "Z_COLLAR_END"),
                    ("-HX_LEG", "HY_C", "Z_STAY_END"),
                    ("-HX_LEG", "-HY_C", "Z_STAY_END"),
                ),
                *_emit_quad_area_lines(
                    ("HX_LEG", "-HY_C", "Z_COLLAR_END"),
                    ("HX_LEG", "HY_C", "Z_COLLAR_END"),
                    ("HX_LEG", "HY_C", "Z_STAY_END"),
                    ("HX_LEG", "-HY_C", "Z_STAY_END"),
                ),
            ]
        )

    lines.extend(
        [
            "",
            "! Merge shared keypoints for conformal shell connectivity",
            "NUMMRG,KP,TOL_LOC",
            "ALLSEL,ALL",
            "",
            "! Coordinate-based section assignments via named components (zero hardcoded IDs)",
            "ASEL,S,LOC,Y,-HY_C-TOL_LOC,HY_C+TOL_LOC",
            "ASEL,R,LOC,Z,-HZ_C-TOL_LOC,HZ_C+TOL_LOC",
            "CM,CM_AREA_CHORD,AREA",
            "CMSEL,S,CM_AREA_CHORD",
            "AATT,1,,1,0,1",
            "ALLSEL,ALL",
            "ASEL,S,LOC,Y,HY_C+TOL_LOC,Y_MAX+TOL_LOC",
            "CM,CM_AREA_BRANCH,AREA",
            "CMSEL,S,CM_AREA_BRANCH",
            "AATT,1,,1,0,2",
            "ALLSEL,ALL",
        ]
    )

    if joint_spec.joint_kind == JOINT_KIND_HAUNCHED_FISHBELLY:
        lines.extend(
            [
                "ASEL,S,LOC,Y,Y_HAUNCH_BOT-TOL_LOC,-HY_C-TOL_LOC",
                "CM,CM_AREA_DETAIL,AREA",
                "CMSEL,S,CM_AREA_DETAIL",
                "AATT,1,,1,0,3",
                "ALLSEL,ALL",
            ]
        )
    else:
        lines.extend(
            [
                "ASEL,S,LOC,Z,Z_COLLAR_END-TOL_LOC,-HZ_C-TOL_LOC",
                "CM,CM_AREA_COLLAR,AREA",
                "CMSEL,S,CM_AREA_COLLAR",
                "AATT,1,,1,0,3",
                "ALLSEL,ALL",
                "ASEL,S,LOC,Z,Z_STAY_END-TOL_LOC,Z_COLLAR_END-TOL_LOC",
                "CM,CM_AREA_STAY,AREA",
                "CMSEL,S,CM_AREA_STAY",
                "AATT,1,,1,0,2",
                "ALLSEL,ALL",
            ]
        )

    lines.extend(
        [
            "",
            "! Refined weld-toe mesh sizing (MESH_TOE <= 0.4 * T_CHORD)",
            "ESIZE,MESH_FAR",
            "LSEL,S,LOC,X,-TOE_X_14T-TOL_LOC,TOE_X_14T+TOL_LOC",
            "LSEL,R,LOC,Y,HY_C-TOL_LOC,HY_C+TOL_LOC",
            "CM,CM_LINE_WELD_TOE,LINE",
            "CMSEL,S,CM_LINE_WELD_TOE",
            "LESIZE,ALL,MESH_TOE",
            "ALLSEL,ALL",
            "MSHAPE,0,2D",
            "MSHKEY,0",
            "AMESH,ALL",
            "NUMMRG,NODE,TOL_LOC",
            "ALLSEL,ALL",
            "",
            "! Coordinate-based cut-boundary node components (zero hardcoded node IDs)",
        ]
    )

    for idx, st in enumerate(boundary_transfer.stations, 1):
        lines.append(
            f"NSEL,S,LOC,{st.cut_axis},CUT_C_{idx}-TOL_LOC,CUT_C_{idx}+TOL_LOC"
        )
        if st.bounding_box_mm is not None:
            (blo, bhi) = st.bounding_box_mm
            for ax_i, ax_name in enumerate(("X", "Y", "Z")):
                if ax_name != st.cut_axis:
                    lines.append(
                        f"NSEL,R,LOC,{ax_name},{_fmt(blo[ax_i])},{_fmt(bhi[ax_i])}"
                    )
        lines.append(f"CM,{st.station_name},NODE")
        lines.append("ALLSEL,ALL")

    # Union component of all cut-boundary nodes for global FSUM closure check
    for idx, st in enumerate(boundary_transfer.stations, 1):
        mode = "S" if idx == 1 else "A"
        lines.append(f"CMSEL,{mode},{st.station_name}")
    lines.extend(
        [
            "CM,CM_CUT_ALL,NODE",
            "ALLSEL,ALL",
            "",
            "! Coordinate-based IIW weld-toe hotspot readout components (0.4t, 0.9t, 1.0t, 1.4t)",
        ]
    )
    for tag, var in (
        ("CM_TOE_04T", "TOE_X_04T"),
        ("CM_TOE_09T", "TOE_X_09T"),
        ("CM_TOE_10T", "TOE_X_10T"),
        ("CM_TOE_14T", "TOE_X_14T"),
    ):
        lines.extend(
            [
                f"NSEL,S,LOC,X,{var}-TOL_LOC,{var}+TOL_LOC",
                "NSEL,R,LOC,Y,TOE_Y_REF-TOL_LOC,TOE_Y_REF+TOL_LOC",
                "NSEL,R,LOC,Z,-TOE_Z_HALF-TOL_LOC,TOE_Z_HALF+TOL_LOC",
                f"CM,{tag},NODE",
                "ALLSEL,ALL",
            ]
        )

    lines.extend(
        [
            "FINISH",
            "",
            "! --- 3. Static Solution (/SOLU): Rigid Cross-Section 6-DOF Transfer ---",
            "/SOLU",
            "ANTYPE,STATIC",
            "NLGEOM,OFF",
            "EQSLV,SPARSE",
            "OUTRES,ALL,ALL",
        ]
    )

    for idx, st in enumerate(boundary_transfer.stations, 1):
        lines.extend(
            [
                f"! Apply 6-DOF beam cut-boundary kinematics to {st.station_name}",
                f"CMSEL,S,{st.station_name}",
                "*GET,N_CNT,NODE,0,COUNT",
                "*IF,N_CNT,GT,0,THEN",
                "  *GET,CUR_N,NODE,0,NUM,MIN",
                "  *DO,I_ND,1,N_CNT",
                f"    DX_LOC = NX(CUR_N) - CX_{idx}",
                f"    DY_LOC = NY(CUR_N) - CY_{idx}",
                f"    DZ_LOC = NZ(CUR_N) - CZ_{idx}",
                f"    UX_KIN = UX_{idx} + ROTY_{idx}*DZ_LOC - ROTZ_{idx}*DY_LOC",
                f"    UY_KIN = UY_{idx} + ROTZ_{idx}*DX_LOC - ROTX_{idx}*DZ_LOC",
                f"    UZ_KIN = UZ_{idx} + ROTX_{idx}*DY_LOC - ROTY_{idx}*DX_LOC",
                "    D,CUR_N,UX,UX_KIN",
                "    D,CUR_N,UY,UY_KIN",
                "    D,CUR_N,UZ,UZ_KIN",
                f"    D,CUR_N,ROTX,ROTX_{idx}",
                f"    D,CUR_N,ROTY,ROTY_{idx}",
                f"    D,CUR_N,ROTZ,ROTZ_{idx}",
                "    CUR_N = NDNEXT(CUR_N)",
                "  *ENDDO",
                "*ENDIF",
                "ALLSEL,ALL",
            ]
        )

    primary_station = boundary_transfer.stations[0].station_name
    lines.extend(
        [
            "ALLSEL,ALL",
            "SOLVE",
            "FINISH",
            "",
            "! --- 4. Post-Processing (/POST1): FSUM Equilibrium, Hotspot Paths & Singularity ---",
            "/POST1",
            "SET,LAST",
            "RSYS,0",
            "SHELL,TOP",
            "",
            "! Reaction equilibrium check across all cut boundaries (must close to ~0)",
            "CMSEL,S,CM_CUT_ALL",
            "FSUM",
            "*GET,RFX_TOT,FSUM,0,ITEM,FX",
            "*GET,RFY_TOT,FSUM,0,ITEM,FY",
            "*GET,RFZ_TOT,FSUM,0,ITEM,FZ",
            "*GET,RMX_TOT,FSUM,0,ITEM,MX",
            "*GET,RMY_TOT,FSUM,0,ITEM,MY",
            "*GET,RMZ_TOT,FSUM,0,ITEM,MZ",
            "ALLSEL,ALL",
            "",
            f"! Primary cut-boundary section reaction check ({primary_station})",
            f"CMSEL,S,{primary_station}",
            "FSUM",
            "*GET,RFX_PRI,FSUM,0,ITEM,FX",
            "*GET,RFY_PRI,FSUM,0,ITEM,FY",
            "*GET,RFZ_PRI,FSUM,0,ITEM,FZ",
            "*GET,RMX_PRI,FSUM,0,ITEM,MX",
            "*GET,RMY_PRI,FSUM,0,ITEM,MY",
            "*GET,RMZ_PRI,FSUM,0,ITEM,MZ",
            "ALLSEL,ALL",
            "",
            "! Global peak USUM, peak SEQV + (X,Y,Z) coordinates for singularity screening",
            "NSORT,U,SUM,0,0",
            "*GET,MAX_USUM,SORT,0,MAX",
            "NSORT,S,EQV,0,0",
            "*GET,PEAK_SEQV,SORT,0,MAX",
            "*GET,PEAK_NODE,SORT,0,IMAX",
            "*GET,PEAK_X,NODE,PEAK_NODE,LOC,X",
            "*GET,PEAK_Y,NODE,PEAK_NODE,LOC,Y",
            "*GET,PEAK_Z,NODE,PEAK_NODE,LOC,Z",
            "NSORT,S,1,0,0",
            "*GET,MAX_S1,SORT,0,MAX",
            "NSORT,S,3,1,0",
            "*GET,MIN_S3,SORT,0,MIN",
            "",
            "! Weld-toe extrapolation path stress extraction (0.4t, 0.9t, 1.0t, 1.4t)",
        ]
    )

    for tag, prefix in (
        ("CM_TOE_04T", "S04T"),
        ("CM_TOE_09T", "S09T"),
        ("CM_TOE_10T", "S10T"),
        ("CM_TOE_14T", "S14T"),
    ):
        lines.extend(
            [
                f"CMSEL,S,{tag}",
                "NSORT,S,EQV,0,0",
                f"*GET,{prefix}_SEQV,SORT,0,MAX",
                "NSORT,S,1,0,0",
                f"*GET,{prefix}_S1,SORT,0,MAX",
                "NSORT,S,3,1,0",
                f"*GET,{prefix}_S3,SORT,0,MIN",
                "ALLSEL,ALL",
            ]
        )

    lines.extend(
        [
            "",
            "! Export structured verification summary to E-drive workdir/results_summary.txt",
            "*CFOPEN,results_summary,txt",
            "*VWRITE,ENG_REL",
            "('ENGINEERING_RELEASE = ',F4.0)",
            "*VWRITE,MAX_USUM",
            "('MAX_USUM_MM = ',E16.8)",
            "*VWRITE,PEAK_SEQV",
            "('PEAK_SEQV_MPA = ',E16.8)",
            "*VWRITE,PEAK_X,PEAK_Y,PEAK_Z",
            "('PEAK_XYZ_MM = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,MAX_S1,MIN_S3",
            "('GLOBAL_S1_S3_MPA = ',E16.8,', ',E16.8)",
            "*VWRITE,S04T_SEQV,S04T_S1,S04T_S3",
            "('TOE_04T_SEQV_S1_S3_MPA = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,S09T_SEQV,S09T_S1,S09T_S3",
            "('TOE_09T_SEQV_S1_S3_MPA = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,S10T_SEQV,S10T_S1,S10T_S3",
            "('TOE_10T_SEQV_S1_S3_MPA = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,S14T_SEQV,S14T_S1,S14T_S3",
            "('TOE_14T_SEQV_S1_S3_MPA = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,RFX_TOT,RFY_TOT,RFZ_TOT",
            "('FSUM_TOTAL_F_N = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,RMX_TOT,RMY_TOT,RMZ_TOT",
            "('FSUM_TOTAL_M_NMM = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,RFX_PRI,RFY_PRI,RFZ_PRI",
            "('FSUM_PRIMARY_F_N = ',E16.8,', ',E16.8,', ',E16.8)",
            "*VWRITE,RMX_PRI,RMY_PRI,RMZ_PRI",
            "('FSUM_PRIMARY_M_NMM = ',E16.8,', ',E16.8,', ',E16.8)",
            "*CFCLOS",
            "FINISH",
            "/EXIT,NOSAVE",
            "",
        ]
    )

    return "\n".join(lines)


def lint_apdl_script(apdl_text: str) -> ApdlLintReport:
    """Offline static APDL auditor enforcing ``ansys-apdl-structural`` standards."""
    if not isinstance(apdl_text, str) or not apdl_text.strip():
        return ApdlLintReport(
            passed=False,
            checks=(("non_empty", False),),
            errors=("APDL script is empty",),
            engineering_release=False,
        )

    raw_lines = apdl_text.splitlines()
    code_lines: list[tuple[int, str]] = []
    comment_lines: list[tuple[int, str]] = []
    for lineno, raw in enumerate(raw_lines, 1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("!"):
            comment_lines.append((lineno, stripped))
        else:
            # Strip trailing inline comment for command inspection
            cmd_part = stripped.split("!", 1)[0].strip()
            if cmd_part:
                code_lines.append((lineno, cmd_part))

    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, bool] = {}

    # 1. Explicit unit-system header declaration
    top_comments = "\n".join(text for _, text in comment_lines[:20])
    has_unit_header = bool(
        re.search(r"mm\s*-\s*N\s*-\s*MPa\s*-\s*tonne\s*-\s*s", top_comments, re.IGNORECASE)
    )
    checks["unit_header"] = has_unit_header
    if not has_unit_header:
        errors.append("Missing explicit unit-system header comment (mm - N - MPa - tonne - s)")

    # 2. Starts with FINISH and /CLEAR,NOSTART
    first_two = [cmd.upper() for _, cmd in code_lines[:2]]
    has_clear_nostart = (
        len(first_two) >= 2
        and first_two[0] == "FINISH"
        and bool(re.match(r"^/CLEAR\s*,\s*NOSTART\b", first_two[1]))
    )
    checks["clear_nostart"] = has_clear_nostart
    if not has_clear_nostart:
        errors.append("Script must start with FINISH followed by /CLEAR,NOSTART")

    # 3. /PREP7 -> /SOLU -> /POST1 stage ordering
    def _find_cmd(pattern: str) -> int:
        rx = re.compile(pattern, re.IGNORECASE)
        for idx, (_, cmd) in enumerate(code_lines):
            if rx.match(cmd):
                return idx
        return -1

    idx_prep = _find_cmd(r"^/PREP7\b")
    idx_solu = _find_cmd(r"^/SOLU\b")
    idx_post = _find_cmd(r"^/POST1\b")
    stages_ok = 0 <= idx_prep < idx_solu < idx_post
    checks["stages_order"] = stages_ok
    if not stages_ok:
        errors.append("Script must contain /PREP7, /SOLU, and /POST1 in order")

    # 4. SHELL181 element type
    has_shell181 = _find_cmd(r"^ET\s*,\s*\d+\s*,\s*SHELL181\b") >= 0
    checks["shell181_element"] = has_shell181
    if not has_shell181:
        errors.append("Missing ET,<n>,SHELL181 element definition")

    # 5. SECTYPE / SECDATA shell definitions
    has_sectype = _find_cmd(r"^SECTYPE\s*,\s*\d+\s*,\s*SHELL\b") >= 0
    has_secdata = _find_cmd(r"^SECDATA\s*,") >= 0
    checks["shell_section"] = has_sectype and has_secdata
    if not checks["shell_section"]:
        errors.append("Missing SHELL181 SECTYPE,<n>,SHELL and/or SECDATA definitions")

    # 6. Zero hardcoded entity/node/area IDs on BC/load commands
    hardcoded_hits: list[str] = []
    for lineno, cmd in code_lines:
        if _HARDCODED_BC_RE.match(cmd):
            hardcoded_hits.append(f"line {lineno}: {cmd}")
    checks["zero_hardcoded_bc_ids"] = len(hardcoded_hits) == 0
    if hardcoded_hits:
        errors.append(
            "Hardcoded entity/node/area IDs forbidden in BC/load commands: "
            + "; ".join(hardcoded_hits[:5])
        )

    # 7. Coordinate-based selection + CM + CMSEL + ALLSEL,ALL
    has_loc_sel = _find_cmd(r"^(?:NSEL|ASEL|LSEL)\s*,\s*[SRU]\s*,\s*LOC\s*,") >= 0
    has_cm = _find_cmd(r"^CM\s*,") >= 0
    has_cmsel = _find_cmd(r"^CMSEL\s*,") >= 0
    has_allsel = _find_cmd(r"^ALLSEL\s*,\s*ALL\b") >= 0
    checks["component_selection"] = has_loc_sel and has_cm and has_cmsel and has_allsel
    if not checks["component_selection"]:
        errors.append(
            "Must use coordinate-based selection (NSEL/ASEL/LSEL,LOC) with CM, CMSEL, and ALLSEL,ALL"
        )

    # 8. Static solve commands
    has_static = _find_cmd(r"^ANTYPE\s*,\s*STATIC\b") >= 0
    has_outres = _find_cmd(r"^OUTRES\s*,\s*ALL\s*,\s*ALL\b") >= 0
    has_solve = _find_cmd(r"^SOLVE\b") >= 0
    checks["static_solve"] = has_static and has_outres and has_solve
    if not checks["static_solve"]:
        errors.append("Missing ANTYPE,STATIC, OUTRES,ALL,ALL, or SOLVE")

    # 9. FSUM reaction equilibrium check in /POST1
    has_fsum_post1 = any(
        re.match(r"^FSUM\b", cmd, re.IGNORECASE)
        for idx, (_, cmd) in enumerate(code_lines)
        if idx_post >= 0 and idx > idx_post
    )
    checks["fsum_equilibrium"] = has_fsum_post1
    if not has_fsum_post1:
        errors.append("Missing FSUM reaction equilibrium check in /POST1")

    # 10. *CFOPEN,results_summary,txt + *VWRITE + *CFCLOS
    has_cfopen = _find_cmd(r"^\*CFOPEN\s*,\s*results_summary\s*,\s*txt\b") >= 0
    has_vwrite = _find_cmd(r"^\*VWRITE\b") >= 0
    has_cfclos = _find_cmd(r"^\*CFCLOS\b") >= 0
    checks["results_summary_export"] = has_cfopen and has_vwrite and has_cfclos
    if not checks["results_summary_export"]:
        errors.append(
            "Missing *CFOPEN,results_summary,txt / *VWRITE / *CFCLOS automated export"
        )

    # 11. Ends with FINISH and /EXIT,NOSAVE
    last_two = [cmd.upper() for _, cmd in code_lines[-2:]]
    has_exit_nosave = (
        len(last_two) >= 2
        and last_two[0] == "FINISH"
        and bool(re.match(r"^/EXIT\s*,\s*NOSAVE\b", last_two[1]))
    )
    checks["exit_nosave"] = has_exit_nosave
    if not has_exit_nosave:
        errors.append("Script must terminate with FINISH followed by /EXIT,NOSAVE")

    # 12. Zero legacy APDL fatigue commands (FTCALC / FP / FS)
    legacy_hits: list[str] = []
    for lineno, cmd in code_lines:
        if _LEGACY_FATIGUE_RE.match(cmd):
            legacy_hits.append(f"line {lineno}: {cmd}")
    checks["no_legacy_fatigue"] = len(legacy_hits) == 0
    if legacy_hits:
        errors.append(
            "Legacy APDL fatigue commands (FTCALC/FP/FS) are strictly forbidden: "
            + "; ".join(legacy_hits[:5])
        )

    # 13. Strict non-C-drive path check across entire script
    c_drive_hits: list[str] = []
    for lineno, raw in enumerate(raw_lines, 1):
        if _C_DRIVE_RE.search(raw):
            c_drive_hits.append(f"line {lineno}: {raw.strip()}")
    checks["no_c_drive_paths"] = len(c_drive_hits) == 0
    if c_drive_hits:
        errors.append(
            "C: drive paths are strictly forbidden in APDL scripts: "
            + "; ".join(c_drive_hits[:5])
        )

    # 14. Engineering release safety check
    claims_release_true = bool(
        re.search(r"engineering_release\s*[:=]\s*true\b", apdl_text, re.IGNORECASE)
    )
    checks["engineering_release_false"] = not claims_release_true
    if claims_release_true:
        errors.append("APDL script must NEVER claim engineering_release: true")

    return ApdlLintReport(
        passed=len(errors) == 0,
        checks=tuple(checks.items()),
        errors=tuple(errors),
        warnings=tuple(warnings),
        engineering_release=False,
    )
