"""Offline verification suite for M4 Level-3 SHELL181 submodel compiler & Goodman engine.

Zero ANSYS 18.0, SolidWorks, or OCCT/CadQuery invocations.
"""

from __future__ import annotations

import json
import math
import re
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.ansys_compiler import seal
from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import (
    level3_fleet,
    rewrite_zone_material_and_joints,
    stock_record,
)
from IntelligentDesignEngine.deep_span.m4_submodel import (
    DEFAULT_ANSYS_RUNS_DIR,
    DEFAULT_ANSYS_TMP_DIR,
    JOINT_KIND_DFM_BOLTED_SPLICE,
    JOINT_KIND_HAUNCHED_FISHBELLY,
    JOINT_KIND_SPATIAL_XZ_STAY,
    PROVENANCE_SCREENING_NOTICE,
    REFERENCE_SCREENING_WARNING_LABEL,
    SCHEMA_VERSION,
    UNITS_MM_N_MPA_TONNE_S,
    CustomSNMaterial,
    GoodmanFatigueAssessment,
    HotspotExtrapolationResult,
    canonical_sha256,
    compile_shell181_apdl,
    default_boundary_transfer,
    evaluate_goodman_safety,
    evidence,
    extract_innovative_joints,
    extrapolate_iiw_hotspot,
    lint_apdl_script,
    parse_results_summary,
    parse_results_summary_and_assess,
    require_non_c_drive_path,
    screen_singularity,
    solver,
)
from IntelligentDesignEngine.deep_span.m4_submodel.run_m4_submodel_verify import OUTPUT
from IntelligentDesignEngine.deep_span.m4_submodel.shell_geometry import ShellGeometry


def _fleet_by_name() -> dict:
    return {g.name: g for g in level3_fleet()}


# ---------------------------------------------------------------------------
# 1. Level-3 Fleet Joint Extraction & Provenance
# ---------------------------------------------------------------------------


def test_extract_innovative_joints_fishbelly_stay_wide_and_asym_hybrid() -> None:
    fleet = _fleet_by_name()

    fish = fleet["M1_L3_FISHBELLY_35_4M"]
    fish_joints = extract_innovative_joints(fish)
    fish_by_kind = {j.joint_kind: j for j in fish_joints}
    assert JOINT_KIND_HAUNCHED_FISHBELLY in fish_by_kind
    assert JOINT_KIND_SPATIAL_XZ_STAY in fish_by_kind

    haunch = fish_by_kind[JOINT_KIND_HAUNCHED_FISHBELLY]
    expected_fish_sha = seal(stock_record(fish))
    assert haunch.design_id == "M1_L3_FISHBELLY_35_4M"
    assert haunch.structural_graph_sha256 == expected_fish_sha
    assert haunch.plate_thickness_mm == 10.0
    assert haunch.mesh_size_mm <= 0.4 * haunch.plate_thickness_mm
    assert haunch.material_grade == "Q355B"
    assert haunch.haunch_depth_delta_mm == 350.0
    assert haunch.units == UNITS_MM_N_MPA_TONNE_S
    assert haunch.engineering_release is False
    assert haunch.material_props is not None
    assert haunch.material_props.E_mpa == 206000.0
    assert haunch.material_props.fy_mpa == 355.0

    # Deterministic re-extraction & JSON serializability
    assert canonical_sha256(haunch) == canonical_sha256(extract_innovative_joints(fish)[0])
    parsed_json = json.loads(haunch.to_json())
    assert parsed_json["engineering_release"] is False
    assert parsed_json["structural_graph_sha256"] == expected_fish_sha

    wide = fleet["M1_L3_STAY_WIDE_45_2M"]
    wide_joints = {j.joint_kind: j for j in extract_innovative_joints(wide)}
    assert JOINT_KIND_SPATIAL_XZ_STAY in wide_joints
    wide_stay = wide_joints[JOINT_KIND_SPATIAL_XZ_STAY]
    assert wide_stay.structural_graph_sha256 == seal(stock_record(wide))
    assert wide_stay.material_grade == "Q460C"
    assert wide_stay.material_props is not None
    assert wide_stay.material_props.fy_mpa == 460.0
    assert wide_stay.plate_thickness_mm == 5.0
    assert wide_stay.branch_section_mm == (40.0, 40.0, 4.0)
    assert wide_stay.mesh_size_mm <= 0.4 * wide_stay.plate_thickness_mm
    assert wide_stay.engineering_release is False

    asym = fleet["M1_L3_ASYM_HYBRID_36M"]
    asym_joints = {j.joint_kind: j for j in extract_innovative_joints(asym)}
    assert JOINT_KIND_SPATIAL_XZ_STAY in asym_joints
    asym_stay = asym_joints[JOINT_KIND_SPATIAL_XZ_STAY]
    assert asym_stay.structural_graph_sha256 == seal(stock_record(asym))
    assert asym_stay.material_grade == "Q460C"
    assert dict(asym_stay.zone_materials)["deck_walkway"] == "6082-T6"
    assert asym_stay.engineering_release is False

    # F06 uses longitudinal_z stays, so it must NOT emit spatial_xz_portal_stay_node
    f06 = fleet["M1_L3_F06_ZERO_CLASH"]
    f06_kinds = {j.joint_kind for j in extract_innovative_joints(f06)}
    assert f06_kinds == {JOINT_KIND_HAUNCHED_FISHBELLY}


def test_extract_innovative_joints_supports_6082_t6_material_properties() -> None:
    fleet = _fleet_by_name()
    asym_al, _ = rewrite_zone_material_and_joints(fleet["M1_L3_ASYM_HYBRID_36M"], "portal", "6082-T6")
    joints = {j.joint_kind: j for j in extract_innovative_joints(asym_al)}
    stay = joints[JOINT_KIND_SPATIAL_XZ_STAY]
    assert stay.material_grade == "6082-T6"
    assert stay.material_props is not None
    assert stay.material_props.family == "aluminum"
    assert math.isclose(stay.material_props.E_mpa, 70000.0, rel_tol=0.05)
    assert stay.material_props.rho_t_mm3 < 3.0e-9
    assert stay.material_props.haz_factor < 1.0


# ---------------------------------------------------------------------------
# 2. Storage & Schema Guardrails (E-Drive Lock + engineering_release=False)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path",
    [
        r"C:\temp\ansys_run",
        r"c:\Users\12556\runs\job1",
        "C:/ansys/tmp",
        r"\\?\C:\ansys_runs\job1",
        r"\\.\c:\scratch",
    ],
)
def test_require_non_c_drive_path_blocks_c_drive(bad_path: str) -> None:
    with pytest.raises(ValueError, match="C-DRIVE BLOCKED"):
        require_non_c_drive_path(bad_path, label="workdir")


def test_require_non_c_drive_path_accepts_e_drive_defaults() -> None:
    runs = require_non_c_drive_path(DEFAULT_ANSYS_RUNS_DIR, label="workdir")
    tmp = require_non_c_drive_path(DEFAULT_ANSYS_TMP_DIR, label="tmpdir")
    assert runs.drive.upper() == "E:"
    assert tmp.drive.upper() == "E:"


def test_schema_enforces_engineering_release_false_and_mesh_refinement() -> None:
    fish_joint = extract_innovative_joints(_fleet_by_name()["M1_L3_FISHBELLY_35_4M"])[0]
    with pytest.raises(ValueError, match="engineering_release"):
        replace(fish_joint, engineering_release=True)
    with pytest.raises(ValueError, match="0.4"):
        replace(fish_joint, mesh_size_mm=0.5 * fish_joint.plate_thickness_mm)
    with pytest.raises(ValueError, match="units"):
        replace(fish_joint, units="m-N-Pa-kg-s")


# ---------------------------------------------------------------------------
# 3. SHELL181 APDL Compilation + Static Linter (Positive & Negative Tests)
# ---------------------------------------------------------------------------


def test_compile_shell181_apdl_all_level3_innovative_joints_pass_lint() -> None:
    fleet = _fleet_by_name()
    target_names = (
        "M1_L3_FISHBELLY_35_4M",
        "M1_L3_STAY_WIDE_45_2M",
        "M1_L3_ASYM_HYBRID_36M",
    )
    compiled_count = 0
    for name in target_names:
        for joint in extract_innovative_joints(fleet[name]):
            transfer = default_boundary_transfer(joint)
            job = f"M4_{name[-4:]}_{joint.joint_kind[:8].upper()}"
            script_a = compile_shell181_apdl(
                joint,
                transfer,
                jobname=job,
                workdir=Path(DEFAULT_ANSYS_RUNS_DIR) / ("wave2_submodel_" + job),
            )
            script_b = compile_shell181_apdl(
                joint,
                transfer,
                jobname=job,
                workdir=Path(DEFAULT_ANSYS_RUNS_DIR) / ("wave2_submodel_" + job),
            )
            assert script_a == script_b, "APDL compilation must be byte-deterministic"

            lint = lint_apdl_script(script_a)
            assert lint.passed is True, f"Lint failed for {joint.joint_id}: {lint.errors}"
            assert lint.engineering_release is False
            assert all(lint.checks_dict.values())

            # Verify key physical/structural artifacts in compiled deck
            assert "ET,1,SHELL181" in script_a
            assert "SECTYPE,1,SHELL" in script_a
            assert "SECDATA,T_CHORD" in script_a
            assert "CM_TOE_04T" in script_a
            assert "CM_TOE_10T" in script_a
            assert "FSUM" in script_a
            assert "*CFOPEN,results_summary,txt" in script_a
            assert "/EXIT,NOSAVE" in script_a
            assert "engineering_release: false" in script_a
            assert joint.structural_graph_sha256 in script_a
            # ANSYS 18.0 /TITLE limit (<=72 chars) & *VWRITE Fortran format limit (<=80 chars)
            for line in script_a.splitlines():
                if line.startswith("/TITLE,"):
                    assert len(line.split(",", 1)[1]) <= 72
                    assert "engineering_release: false" in line
                if line.startswith("('"):
                    assert len(line) <= 80
            _assert_emitted_normals(joint, script_a)
            compiled_count += 1

    assert compiled_count == 6


def test_compile_shell181_apdl_rejects_c_drive_workdir_and_tmpdir() -> None:
    joint = extract_innovative_joints(_fleet_by_name()["M1_L3_FISHBELLY_35_4M"])[0]
    transfer = default_boundary_transfer(joint)
    with pytest.raises(ValueError, match="C-DRIVE BLOCKED"):
        compile_shell181_apdl(joint, transfer, jobname="M4_BAD_C", workdir=r"C:\temp\m4_bad")
    with pytest.raises(ValueError, match="C-DRIVE BLOCKED"):
        compile_shell181_apdl(
            joint,
            transfer,
            jobname="M4_BAD_TMP",
            workdir=r"E:\ANSYS_APDL_Workspace\runs\m4_ok",
            tmpdir=r"C:\Windows\Temp",
        )


def test_lint_apdl_script_negative_cases() -> None:
    joint = extract_innovative_joints(_fleet_by_name()["M1_L3_FISHBELLY_35_4M"])[0]
    transfer = default_boundary_transfer(joint)
    good_script = compile_shell181_apdl(joint, transfer, jobname="M4_LINT_BASE")
    assert lint_apdl_script(good_script).passed is True

    # 1. Hardcoded node/area/keypoint BC/load IDs
    for bad_cmd in ("D,1,ALL,0", "DA,12,ALL,0", "FK,5,FY,-100"):
        mutated = good_script.replace("SOLVE\n", f"{bad_cmd}\nSOLVE\n", 1)
        report = lint_apdl_script(mutated)
        assert report.passed is False
        assert report.checks_dict["zero_hardcoded_bc_ids"] is False

    # 2. Missing FSUM
    no_fsum = "\n".join(line for line in good_script.splitlines() if line.strip().upper() != "FSUM")
    report_no_fsum = lint_apdl_script(no_fsum)
    assert report_no_fsum.passed is False
    assert report_no_fsum.checks_dict["fsum_equilibrium"] is False

    # 3. Legacy APDL fatigue commands (FTCALC, FP, FS)
    for legacy_cmd in ("FTCALC,1,1", "FP,1,100", "FS,1,1,1,1"):
        mutated = good_script.replace("FSUM\n", f"FSUM\n{legacy_cmd}\n", 1)
        report = lint_apdl_script(mutated)
        assert report.passed is False
        assert report.checks_dict["no_legacy_fatigue"] is False

    # 4. C:\ path anywhere in script
    c_path_script = good_script.replace(
        r"E:\ANSYS_APDL_Workspace\runs\wave2_submodel_M4_LINT_BASE",
        r"C:\ANSYS_Runs\M4_LINT_BASE",
    )
    report_c = lint_apdl_script(c_path_script)
    assert report_c.passed is False
    assert report_c.checks_dict["no_c_drive_paths"] is False

    # 5. Missing /CLEAR,NOSTART
    no_clear = good_script.replace("/CLEAR,NOSTART\n", "", 1)
    assert lint_apdl_script(no_clear).checks_dict["clear_nostart"] is False

    # 6. Claiming engineering_release: true
    bad_rel = good_script.replace("engineering_release: false", "engineering_release: true")
    assert lint_apdl_script(bad_rel).checks_dict["engineering_release_false"] is False


# ---------------------------------------------------------------------------
# 4. IIW Weld-Toe Hotspot Extrapolation & Singularity Screening
# ---------------------------------------------------------------------------


def test_iiw_hotspot_linear_and_quadratic_exact_closed_form() -> None:
    # Linear 0.4t / 1.0t: 1.67 * 120 - 0.67 * 90 = 200.4 - 60.3 = 140.1 MPa
    lin = extrapolate_iiw_hotspot(120.0, 90.0, plate_thickness_mm=10.0)
    assert isinstance(lin, HotspotExtrapolationResult)
    assert lin.method == "iiw_linear_04t_10t"
    assert math.isclose(lin.sigma_hs_linear_mpa, 140.1, rel_tol=1e-12)
    assert math.isclose(lin.governing_sigma_hs_mpa, 140.1, rel_tol=1e-12)
    assert lin.sigma_hs_quadratic_mpa is None
    assert lin.engineering_release is False

    # Exact quadratic polynomial sigma(xi) = 180 - 60*xi + 20*xi^2
    # sigma(0.4)=159.2, sigma(0.9)=142.2, sigma(1.0)=140.0, sigma(1.4)=135.2 -> exact 180.0
    quad = extrapolate_iiw_hotspot(159.2, 140.0, sigma_09t=142.2, sigma_14t=135.2, plate_thickness_mm=10.0)
    assert quad.method == "iiw_quadratic_04t_09t_14t"
    assert quad.sigma_hs_quadratic_mpa is not None
    assert math.isclose(quad.sigma_hs_quadratic_mpa, 180.0, abs_tol=1e-12)
    assert math.isclose(quad.governing_sigma_hs_mpa, 180.0, abs_tol=1e-12)
    assert math.isclose(quad.sigma_hs_linear_mpa, 1.67 * 159.2 - 0.67 * 140.0, abs_tol=1e-12)

    with pytest.raises(ValueError, match="Both sigma_09t and sigma_14t"):
        extrapolate_iiw_hotspot(159.2, 140.0, sigma_09t=142.2)


def test_singularity_screening_distance_threshold() -> None:
    planes = (
        ("CM_CUT_CHORD_L", "X", -400.0),
        ("CM_CUT_CHORD_R", "X", 400.0),
        ("CM_CUT_LEG_TOP", "Y", 380.0),
        {"name": "POINT_LOAD_A", "point_mm": (0.0, 200.0, 0.0)},
    )

    # Inside 1.0*t = 10 mm from CM_CUT_CHORD_L (dist = 4 mm) -> flagged
    near_cut = screen_singularity((-396.0, 80.0, 0.0), 410.0, planes, thickness_mm=10.0)
    assert near_cut.singularity_suspected is True
    assert math.isclose(near_cut.min_distance_mm, 4.0, abs_tol=1e-12)
    assert near_cut.nearest_constraint == "CM_CUT_CHORD_L"
    assert "SUSPECTED STRESS SINGULARITY" in near_cut.advisory

    # Inside 1.0*t from point load (dist = 5 mm) -> flagged
    near_pt = screen_singularity((3.0, 204.0, 0.0), 390.0, planes, thickness_mm=10.0)
    assert near_pt.singularity_suspected is True
    assert math.isclose(near_pt.min_distance_mm, 5.0, abs_tol=1e-12)
    assert near_pt.nearest_constraint == "POINT_LOAD_A"

    # At weld toe (x=74, y=80, z=0), distance >= 120 mm >> 10 mm -> clear
    clear = screen_singularity((74.0, 80.0, 0.0), 185.0, planes, thickness_mm=10.0)
    assert clear.singularity_suspected is False
    assert clear.min_distance_mm >= 10.0
    assert clear.engineering_release is False


# ---------------------------------------------------------------------------
# 5. Modified Goodman Fatigue Safety Factor & Strict Material Provenance
# ---------------------------------------------------------------------------


def test_goodman_safety_closed_form_r_minus1_r0_and_compressive_clamping() -> None:
    # Q355B reference: Su = 470 MPa, Se = 210 MPa
    # (a) Fully reversed R = -1: sigma_max=+100, sigma_min=-100 -> sigma_m=0, sigma_a=100
    g_rev = evaluate_goodman_safety(100.0, -100.0, material_grade="Q355B")
    assert isinstance(g_rev, GoodmanFatigueAssessment)
    assert math.isclose(g_rev.sigma_mean_mpa, 0.0, abs_tol=1e-12)
    assert math.isclose(g_rev.sigma_alt_mpa, 100.0, abs_tol=1e-12)
    assert math.isclose(g_rev.stress_range_mpa, 200.0, abs_tol=1e-12)
    assert math.isclose(g_rev.sigma_alt_eq_mpa or 0.0, 100.0, abs_tol=1e-12)
    assert math.isclose(g_rev.n_f or 0.0, 210.0 / 100.0, rel_tol=1e-12)
    assert g_rev.passed_goodman_screening is True
    assert g_rev.reference_screening_only is True
    assert REFERENCE_SCREENING_WARNING_LABEL in g_rev.material_provenance_warning
    assert g_rev.provenance_notice == PROVENANCE_SCREENING_NOTICE
    assert g_rev.engineering_release is False

    # (b) Pulsating tension R = 0: sigma_max=+160, sigma_min=0 -> sigma_m=80, sigma_a=80
    g_r0 = evaluate_goodman_safety(160.0, 0.0, material_grade="Q355B")
    expected_eq = 80.0 / (1.0 - 80.0 / 470.0)
    expected_nf = 1.0 / (80.0 / 210.0 + 80.0 / 470.0)
    assert math.isclose(g_r0.sigma_alt_eq_mpa or 0.0, expected_eq, rel_tol=1e-12)
    assert math.isclose(g_r0.n_f or 0.0, expected_nf, rel_tol=1e-12)
    assert math.isclose(g_r0.iiw_fat_range_ratio, 160.0 / 90.0, rel_tol=1e-12)
    assert g_r0.gb3811_k3_allowable_range_mpa > g_r0.gb3811_k4_allowable_range_mpa > 0.0
    assert math.isclose(
        g_r0.gb3811_k3_range_ratio * (g_r0.gb3811_k3_safety_factor or 0.0),
        1.0,
        rel_tol=1e-12,
    )

    # (c) Compressive mean stress clamping: max(sigma_m, 0) = 0
    # sigma_max=+40, sigma_min=-160 -> sigma_m=-60 < 0, sigma_a=100
    g_comp = evaluate_goodman_safety(40.0, -160.0, material_grade="Q355B")
    assert math.isclose(g_comp.sigma_mean_mpa, -60.0, abs_tol=1e-12)
    assert math.isclose(g_comp.sigma_alt_mpa, 100.0, abs_tol=1e-12)
    assert math.isclose(g_comp.sigma_alt_eq_mpa or 0.0, 100.0, abs_tol=1e-12)
    assert math.isclose(g_comp.n_f or 0.0, 210.0 / 100.0, rel_tol=1e-12)

    # (d) Static overload when tensile mean >= Su remains JSON-serializable (no Inf/NaN)
    g_over = evaluate_goodman_safety(520.0, 480.0, material_grade="Q355B")
    assert g_over.static_overload is True
    assert g_over.sigma_alt_eq_mpa is None
    assert g_over.passed_goodman_screening is False
    assert json.loads(g_over.to_json())["engineering_release"] is False


def test_goodman_strict_material_provenance_refusal_and_custom_sn() -> None:
    # MUST refuse when reference_screening_only=False and custom_sn=None
    with pytest.raises(ValueError, match="Strict material provenance"):
        evaluate_goodman_safety(
            120.0,
            0.0,
            material_grade="Q355B",
            reference_screening_only=False,
            custom_sn=None,
        )

    # Explicit custom_sn succeeds without reference_screening_only
    custom = CustomSNMaterial(
        name="Q460C_LAB_TEST_BATCH_01",
        uts_mpa=580.0,
        endurance_limit_mpa=250.0,
        basquin_a_mpa=950.0,
        basquin_b=-0.088,
        iiw_fat_class_mpa=100.0,
        provenance_source="coupon_test_report_2026_04",
    )
    res = evaluate_goodman_safety(
        180.0,
        20.0,
        reference_screening_only=False,
        custom_sn=custom,
    )
    expected_nf = 1.0 / (80.0 / 250.0 + 100.0 / 580.0)
    assert math.isclose(res.n_f or 0.0, expected_nf, rel_tol=1e-12)
    assert res.reference_screening_only is False
    assert "coupon_test_report_2026_04" in res.material_provenance_warning
    assert res.engineering_release is False


# ---------------------------------------------------------------------------
# 6. Real, sealed solver fixtures and independent geometry checks
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def accepted_runs():
    runs = json.loads((OUTPUT / evidence.BUNDLE).read_bytes())["runs"]
    return {r["joint"]["joint_kind"]: r for r in runs}


KINDS = (JOINT_KIND_HAUNCHED_FISHBELLY, JOINT_KIND_SPATIAL_XZ_STAY, JOINT_KIND_DFM_BOLTED_SPLICE)


def _input_text(kind, suffix):
    return next((OUTPUT / kind).glob("*." + suffix)).read_text("ascii")


def _summary(kind):
    return (OUTPUT / kind / "results_summary.txt").read_text("ascii")


def _assert_emitted_normals(joint, deck):
    """Reconstruct every A from the emitted K records, including symbolic dimensions."""
    m = ShellGeometry(joint)
    variables = {}
    keypoints = {}
    faces = {frozenset(q.corners): q for q in m.quads}
    assert len(faces) == len(m.quads)
    regions = set()
    region = None

    def number(field):
        if field.startswith("SEAT_Y"):
            return variables["SEAT_Y"] + number(field[6:])
        if field.lstrip("+-") in variables:
            return (-1 if field.startswith("-") else 1) * variables[field.lstrip("+-")]
        return float(field)

    lines = deck.splitlines()
    for i, line in enumerate(lines):
        if re.fullmatch(r"[A-Z0-9_]+=[0-9E.+-]+", line):
            name, value = line.split("=")
            variables[name] = float(value)
        elif line.startswith("K,,"):
            get, variable, entity, zero, item, op = lines[i + 1].split(",")
            assert (get, entity, zero, item, op) == ("*GET", "KP", "0", "NUM", "MAX")
            assert variable not in keypoints
            keypoints[variable] = tuple(round(number(v), 9) for v in line[3:].split(","))
        elif line.endswith(" outward wound midsurfaces"):
            region = line.split()[1]
        elif line.startswith("A,"):
            points = tuple(keypoints[name] for name in line.split(",")[1:])
            assert len(points) == len(set(points)) == 4
            face = faces.pop(frozenset(points))
            assert region == face.region
            regions.add(region)
            xyz = np.array(points)
            center = xyz.mean(axis=0)
            # All four cross-products must have the physical outward sign.
            normal = np.cross(np.roll(xyz, -1, axis=0) - xyz, np.roll(xyz, 1, axis=0) - xyz)
            assert (normal @ face.outward > 0).all()
            assert np.allclose(normal @ (xyz[2] - xyz[0]), 0.0, atol=1e-5)
            if region == "CHORD":
                assert (normal @ [0.0, *center[1:]] > 0).all()
            elif region == "LEG":
                assert (normal @ [center[0], 0.0, center[2]] > 0).all()
            elif region == "FLANGE":
                assert (normal[:, 0] * center[0] > 0).all()
            elif region == "HAUNCH":
                assert (normal @ (center - [0.0, -m.hy, 0.0]) > 0).all()
            elif region == "STAY":
                start, end = np.asarray(joint.stay_axis_mm)
                v = end - start
                axis = start + (center - start) @ v / (v @ v) * v
                assert (normal @ (center - axis) > 0).all()
            elif region == "COLLAR":
                # Ray through the panel mid-angle, from the swept centreline.
                cy, cz = m.seat_y + m.radius, -m.hz
                ray = center[1:] - [cy, cz]
                radius = m.radius * math.cos(math.radians(joint.stay_angle_deg) / 12)
                axis = np.array([0.0, cy, cz])
                axis[1:] += radius * ray / np.linalg.norm(ray)
                assert (normal @ (center - axis) > 0).all()
            else:
                pytest.fail(f"unverified face region {region}")
    assert not faces and "CHORD" in regions


@pytest.mark.parametrize("kind", KINDS)
def test_all_emitted_quads_are_outward_and_mapped(accepted_runs, kind):
    r = accepted_runs[kind]
    joint = evidence.joint_from_dict(r["joint"])
    deck = _input_text(kind, "mac")
    _assert_emitted_normals(joint, deck)
    assert "MSHKEY,1" in deck and "MSHKEY,0" not in deck and "MSHAPE,0,2D" in deck
    geom = ShellGeometry(joint)
    assert deck.count("LESIZE,ALL,,,") == len(geom.edges)
    for axis in range(3):
        assert any(
            abs(a[axis] - b[axis]) > 1e-6 and ratio != 1.0 for (a, b), (_, ratio) in geom.edges.items()
        )
    assert geom.element_count == r["binary"]["outward_quads"] == r["parsed"]["mesh"]["elements"]
    assert r["binary"]["min_edge_mm"] > 0.5
    assert 1 <= r["parsed"]["mesh"]["max_aspect_ratio"] < 12
    assert r["binary"]["max_edge_ratio"] < 12
    assert len(deck.split("SOLVE\n")) == 3
    command = r["launch"]["command"]
    job = command[command.index("-j") + 1]
    assert lint_apdl_script(deck, jobname=job, require_cycle=True).passed
    assert not lint_apdl_script(deck, jobname=job + "_other").passed
    assert not lint_apdl_script(deck.replace("MSHKEY,1", "MSHKEY,0")).passed
    assert not lint_apdl_script(deck.replace("SOLVE\n", "", 1), require_cycle=True).passed
    assert all(len(x) <= 80 for x in deck.splitlines() if x.startswith(("(", "*VWRITE")))
    assert all(len(x) <= 80 for x in _summary(kind).splitlines())


def test_stay_has_separate_leg_wall_and_real_inclined_cut(accepted_runs):
    kind = JOINT_KIND_SPATIAL_XZ_STAY
    r = accepted_runs[kind]
    deck = _input_text(kind, "mac")
    assert "T_LEG=8\nSECTYPE,4,SHELL,,LEG_WALL\nSECDATA,T_LEG," in deck
    assert "T_STAY=4\nSECTYPE,2,SHELL,,STAY_WALL\nSECDATA,T_STAY," in deck
    assert "T_COLLAR=5" in deck
    assert "K,,HX_STAY,SEAT_Y+HY_STAY," in deck
    assert r["parsed"]["mesh"]["sections"]["LEG"][2] == 4
    assert r["parsed"]["mesh"]["sections"]["STAY"][2] == 2
    assert r["parsed"]["mesh"]["sections"]["COLLAR"][1] > 0
    assert r["parsed"]["component_counts"]["CM_CUT_STAY_Z"] > 0
    for state in r["source"]["states"]:
        cut = state["end_fields"][-1]
        assert cut["component"] == "CM_CUT_STAY_Z"
        assert cut["part"] == r["joint"]["stay_part"]
        dy, dz = np.subtract(*cut["ends_global_mm"])[1:]
        assert abs(dy / dz) == pytest.approx(math.tan(math.radians(r["joint"]["stay_angle_deg"])))


def test_dfm_splice_comes_from_audited_steel_station(accepted_runs):
    from IntelligentDesignEngine.deep_span.m4_submodel.global_frames import _source

    kind = JOINT_KIND_DFM_BOLTED_SPLICE
    r = accepted_runs[kind]
    spec, *_, dfm = _source(kind)
    (joint,) = extract_innovative_joints(spec, dfm=dfm)
    assert joint == evidence.joint_from_dict(r["joint"])
    assert joint.joint_origin_global_mm[0] in [s["x_mm"] for s in dfm["splice_stations"]]
    assert joint.flange_thickness_mm == 10 and joint.bolt_diameter_mm == 24
    assert max(joint.segment_lengths_mm) <= 12500
    assert len(ShellGeometry(joint).bolts) == r["binary"]["bolt_groups"] == 8
    assert r["binary"]["max_bolt_du_mm"] < 1e-5 and r["binary"]["max_bolt_drot_rad"] < 1e-7
    deck = _input_text(kind, "mac")
    assert deck.count("CERIG,B_MASTER,DEP_N,ALL") == deck.count("CMSEL,A,CM_BOLT_C_") == 8
    assert "T_FLANGE=10\nSECTYPE,5,SHELL,,FLANGE" in deck
    assert all(a == 1 and b > 0 for a, b in r["parsed"]["mesh"]["bolts"].values())
    with pytest.raises(ValueError):
        replace(joint, segment_lengths_mm=(12500.1, 9700.0))
    with pytest.raises(ValueError):
        replace(joint, flange_thickness_mm=0.0)
    with pytest.raises(ValueError):
        extract_innovative_joints(spec, dfm={**dfm, "passed": False})
    with pytest.raises(ValueError):
        extract_innovative_joints(spec, dfm=dfm, splice_x_mm=0.0)


@pytest.mark.parametrize("kind", KINDS)
def test_both_midsurface_root_lines_flag_one_thickness(accepted_runs, kind):
    joint = evidence.joint_from_dict(accepted_runs[kind]["joint"])
    model = ShellGeometry(joint)
    label = "FLANGE_ROOT" if kind == JOINT_KIND_DFM_BOLTED_SPLICE else "LEG_X_ROOT"
    for sign in (-1.0, 1.0):
        for d in (0.0, model.t, model.t + 0.001):
            pt = (sign * (model.anchor + d), model.hy, 0.0)
            flag = screen_singularity(pt, 100.0, [], model.t, joint_spec=joint)
            assert flag.nearest_constraint == label
            assert flag.min_distance_mm == pytest.approx(d)
            assert flag.singularity_suspected == (d <= model.t)


@pytest.mark.parametrize("kind", KINDS)
def test_real_dual_step_iiw_goodman_and_delivery_contract(accepted_runs, kind):
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import (
        extract_submodel_metrics,
    )

    r = accepted_runs[kind]
    joint = evidence.joint_from_dict(r["joint"])
    raw = _summary(kind)
    parsed = parse_results_summary(raw, joint)
    report = parse_results_summary_and_assess(raw, joint, reference_screening_only=True)
    assert report.schema == SCHEMA_VERSION
    assert json.loads(report.to_json()) == r["assessment"]
    assert report.structural_graph_sha256 == joint.structural_graph_sha256
    assert report.reaction_equilibrium.equilibrium_ok is True
    assert report.hotspot.singularity_suspected is True
    assert report.engineering_release is report.goodman.engineering_release is False
    assert report.goodman.reference_screening_only is True
    assert report.goodman.provenance_notice == PROVENANCE_SCREENING_NOTICE
    assert report.goodman.iiw_fat_class_mpa == 90
    assert len(parsed["steps"]) == 2
    paths = {}
    for side in ("L", "R"):
        pair = []
        for state, step in zip(("peak", "tare"), parsed["steps"]):
            assert step["closure_pct"] < 1.0
            for key, result, label in (
                ("force_n", "fsum_total_f_n", "force_residual_pct"),
                ("moment_nmm", "fsum_total_m_nmm", "moment_residual_pct"),
            ):
                cuts = np.array([v[key] for v in step["reactions"].values()])
                reference = np.abs(cuts).max()
                assert step[label] == pytest.approx(100 * np.abs(step[result]).max() / reference)
                assert cuts.sum(0) == pytest.approx(step[result], abs=reference * 2e-6)
            path = step["paths"][side]
            assert all(v["xyz_mm"][2] == 0 for v in path.values())
            sx = [path[tag]["sx_mpa"] for tag in ("04T", "09T", "10T", "14T")]
            linear = 1.67 * sx[0] - 0.67 * sx[2]
            # Interpolate an independent polynomial to x=0.
            quadratic = np.polynomial.polynomial.polyfit([0.4, 0.9, 1.4], [sx[0], sx[1], sx[3]], 2)[0]
            assert r["sides"][side][state]["sigma_hs_linear_mpa"] == pytest.approx(linear)
            assert r["sides"][side][state]["sigma_hs_quadratic_mpa"] == pytest.approx(quadratic)
            pair.append(quadratic)
        paths[side] = pair
    side = max(paths, key=lambda s: abs(paths[s][0] - paths[s][1]))
    low, high = sorted(paths[side])
    g = report.goodman
    assert high == pytest.approx(g.sigma_max_mpa)
    assert low == pytest.approx(g.sigma_min_mpa)
    assert report.hotspot.governing_sigma_hs_mpa == pytest.approx(paths[side][0])
    assert g.n_f == pytest.approx(
        2 / ((high - low) / g.endurance_limit_mpa + max(0.0, high + low) / g.uts_mpa)
    )
    assert g.iiw_fat_range_ratio == pytest.approx((high - low) / 90.0)
    if kind == JOINT_KIND_DFM_BOLTED_SPLICE:
        assert low < high < 0 and paths[side][1] == high
    if kind == JOINT_KIND_HAUNCHED_FISHBELLY:
        assert g.gb3811_k4_range_ratio > g.gb3811_k3_range_ratio > 1.0
    metrics = extract_submodel_metrics(report.to_dict())
    assert metrics["joint_kind"] == kind
    assert metrics["hotspot_stress_mpa"] == report.hotspot.governing_sigma_hs_mpa
    assert metrics["goodman_safety_factor"] == g.n_f
    assert metrics["screening_notice"] == PROVENANCE_SCREENING_NOTICE


def _changed_record(text, name, new_value, occurrence=0):
    lines = text.splitlines()
    idx = [i for i, line in enumerate(lines) if line.partition("=")[0].strip() == name][occurrence]
    lines[idx] = f"{name} = {new_value}"
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("kind", KINDS)
def test_reject_every_empty_or_missing_cut_and_toe(accepted_runs, kind):
    raw = _summary(kind)
    for key in accepted_runs[kind]["parsed"]["component_counts"]:
        name = key + "_COUNT"
        for value in ("0", "-1", ".5", "NaN", "*****"):
            with pytest.raises(ValueError, match=key):
                parse_results_summary(_changed_record(raw, name, value))
        missing = "\n".join(x for x in raw.splitlines() if not x.startswith(name + " "))
        with pytest.raises(ValueError, match="component counts"):
            parse_results_summary(missing)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("TOE_04T_A_XYZ", "20.,0.,3."),
        ("TOE_09T_SX_MPA", "1e309"),
        ("TOE_L_10T_SX_MPA", "0."),
        ("TOE_14T_A_S1_S3", "-10.,50."),
        ("FSUM_TOTAL_M_NMM", "0,0,200000"),
        ("CM_CUT_ALL_COUNT", "1"),
        ("ENGINEERING_RELEASE", "1"),
        ("MAX_ASPECT_RATIO", "12"),
        ("AREA_LEG", "16,4592,2"),
        ("TOP_SEQV_MPA", "-1"),
        ("MAX_USUM_MM", "-0.1"),
    ],
)
def test_refuse_inconsistent_raw_state(accepted_runs, key, value):
    kind = JOINT_KIND_HAUNCHED_FISHBELLY
    joint = evidence.joint_from_dict(accepted_runs[kind]["joint"])
    with pytest.raises(ValueError):
        parse_results_summary(_changed_record(_summary(kind), key, value), joint)


def test_real_tare_required_and_both_states_must_close(accepted_runs):
    kind = JOINT_KIND_HAUNCHED_FISHBELLY
    r = accepted_runs[kind]
    joint = evidence.joint_from_dict(r["joint"])
    raw = _summary(kind)
    header, first, second = raw.split("LOAD_STEP")
    peak = header + "LOAD_STEP" + first
    tare = header + "LOAD_STEP = 1\n" + second.split("\n", 1)[1]
    with pytest.raises(ValueError, match="two measured"):
        parse_results_summary_and_assess(peak, joint)
    with pytest.raises(ValueError, match="distinct"):
        parse_results_summary_and_assess(peak, joint, min_load_results_summary_text=peak)
    with pytest.raises(ValueError, match="distinct"):
        field = evidence.transfer_from_dict(r["source"]["states"][0]["transfer"])
        compile_shell181_apdl(
            joint, field, jobname="same", min_boundary_transfer=replace(field, load_case_id="copy")
        )
    report = parse_results_summary_and_assess(peak, joint, min_load_results_summary_text=tare)
    assert json.loads(report.to_json()) == r["assessment"]
    # Apply a perturbation to one tare reaction and its independently queried union.
    for key in ("FSUM_TOTAL_F_N", "FSUM_CHORD_R_F_N"):
        record = next(line for line in tare.splitlines() if line.startswith(key + " "))
        xyz = [float(v) for v in record.split("=")[1].split(",")]
        xyz[0] += 20000.0
        tare = _changed_record(tare, key, ",".join(str(x) for x in xyz))
    report = parse_results_summary_and_assess(peak, joint, min_load_results_summary_text=tare)
    assert report.reaction_equilibrium.equilibrium_ok is False


@pytest.mark.parametrize("kind", KINDS)
def test_measured_cut_transfer_and_native_state_provenance(accepted_runs, kind):
    r = accepted_runs[kind]
    joint = evidence.joint_from_dict(r["joint"])
    peak, tare = r["source"]["states"]
    assert peak["conditions"]["live_kn"] > 0 == tare["conditions"]["live_kn"]
    assert peak["native_set"] != tare["native_set"]
    assert peak["field_sha256"] != tare["field_sha256"]
    assert r["binary"]["max_cut_du_mm"] < 1e-5 and r["binary"]["max_cut_drot_rad"] < 1e-7
    for state in (peak, tare):
        for trace in state["end_fields"]:
            for x, expected in zip(trace["ends_global_mm"], trace["end_dof"]):
                assert evidence.interpolate_beam({**trace, "target_global_mm": x}) == pytest.approx(expected)
    changed = json.loads(json.dumps(r["source"]))
    changed["states"][1]["end_fields"][0]["end_dof"][0][0] += 1.0
    with pytest.raises(ValueError, match="cut reconstruction"):
        evidence._check_source(joint, changed, r["parsed"], (OUTPUT / kind / evidence.FIELDS).read_bytes())


def test_sealed_offline_replay_and_diagnostic_tampering(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("no solver, storage or subprocess in offline replay")

    monkeypatch.setattr(solver, "launch", forbidden)
    monkeypatch.setattr(solver, "storage", forbidden)
    monkeypatch.setattr(solver.subprocess, "run", forbidden)
    destination = tmp_path / "copy"
    shutil.copytree(OUTPUT, destination)
    verified = evidence.verify(destination)
    assert len(verified["runs"]) == 3
    assert verified["engineering_release"] is False
    kind = JOINT_KIND_DFM_BOLTED_SPLICE
    err = next((destination / kind).glob("*.err"))
    proof = (destination / kind / "solver_proof.txt").read_text("ascii")
    original = err.read_text("ascii")
    for bad in ("*** WARNING ***", "*** ERROR ***", "*** FATAL ***"):
        with pytest.raises(ValueError):
            solver.audit_log(original + "\n" + bad, proof, 0)
    with pytest.raises(ValueError):
        solver.audit_log(original, proof, 1)
    with pytest.raises(ValueError):
        solver.audit_log(original, proof.replace("LOAD STEP", "missing"), 0)
    err.write_text(original + "\n*** WARNING ***", encoding="ascii")
    with pytest.raises(ValueError, match="changed evidence"):
        evidence.verify(destination)
    manifest = destination / evidence.BUNDLE
    manifest.write_bytes(manifest.read_bytes() + b" ")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        evidence.verify(destination)


def test_vendor_neutral_sources_and_all_artifacts():
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers

    package = Path(evidence.__file__).parent
    repo_tag = re.sub(r"[vV]\d+.*$", "", OUTPUT.parents[2].name).strip()
    extra = (repo_tag,) if len(repo_tag) >= 2 else ()
    for file in [Path(__file__), *package.glob("*.py"), *OUTPUT.rglob("*")]:
        if file.is_file():
            assert not find_vendor_markers(file.read_text("utf-8"), extra_forbidden=extra), file.name


@pytest.mark.parametrize("kind", KINDS)
def test_delivery_adapter_accepts_each_real_report(accepted_runs, kind):
    """Bind the actual chord segment and report. This exercises ingestion only."""
    from IntelligentDesignEngine.deep_span.l4_delivery.adapters import (
        build_delivery_bundle_from_upstream,
    )
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import MemberSpec
    from IntelligentDesignEngine.deep_span.m4_submodel.global_frames import _source

    r = accepted_runs[kind]
    src = r["source"]
    spec = _source(kind)[0]
    a = src["states"][0]["end_fields"][0]
    member = MemberSpec(
        member_id=a["part"],
        zone=a["kind"].split()[0] + "_truss",
        kind=a["kind"],
        material=r["joint"]["material_grade"],
        section_type=a["section"][0],
        section_dims_mm=tuple(a["section"][1:4]),
        start_mm=tuple(a["ends_global_mm"][0]),
        end_mm=tuple(a["ends_global_mm"][1]),
    )
    bundle = build_delivery_bundle_from_upstream(
        submodel_report=r["assessment"],
        members=[member],
        span_mm=spec.bridge.span,
        rail_positions_mm=spec.rails.positions,
        bridge_bottom_width_mm=spec.bridge.bottom,
        bridge_height_mm=spec.bridge.height,
        geometry_sha256=src["nodes_sha256"],
        physics_sha256=src["physics_sha256"],
        evidence_sha256=src["origin_sha256"],
        operating_load_kn=spec.operating_load_kn,
        rated_capacity_kn=spec.rated_capacity_kn,
        wind_work_pa=spec.bridge.work_pa,
        wind_park_pa=spec.bridge.park_pa,
        slope_pct=spec.bridge.slope,
    )
    assert bundle.design_id == spec.name
    assert bundle.structural_graph_sha256 == r["assessment"]["structural_graph_sha256"]
    assert bundle.local_submodel_summary["report_sha256"] == r["assessment"]["report_sha256"]
    assert bundle.local_submodel_summary["joint_kind"] == kind
    assert bundle.vendor_neutral and bundle.engineering_release is False


@pytest.mark.parametrize("kind", KINDS)
def test_independent_reaction_and_layered_stress_evidence(accepted_runs, kind):
    from copy import deepcopy

    from IntelligentDesignEngine.deep_span.m4_submodel.rst_audit import compare

    run = accepted_runs[kind]
    proof = run["independent"]
    assert proof["rst_sha256"] == run["binary"]["rst_sha256"]
    assert compare(proof["sets"], run["parsed"]) == proof["differences"]
    assert proof["differences"]["max_resultant_relative_difference"] < 1e-6
    assert proof["differences"]["max_toe_difference_mpa"] < 1e-4
    for state in (0, 1):
        altered = deepcopy(proof["sets"])
        faces = altered[state]["surface_peaks"]
        faces["TOP"], faces["BOT"] = faces["BOT"], faces["TOP"]
        with pytest.raises(ValueError, match="RST peak|stress mismatch"):
            compare(altered, run["parsed"])
        altered = deepcopy(proof["sets"])
        f = altered[state]["reactions"]["CM_CUT_CHORD_L"]["force_n"]
        f[:] = [-x for x in f]
        with pytest.raises(ValueError, match="resultant mismatch"):
            compare(altered, run["parsed"])
        altered = deepcopy(proof["sets"])
        altered[state]["paths"]["L"]["09T"]["sx_mpa"] += 1.0
        with pytest.raises(ValueError, match="stress mismatch"):
            compare(altered, run["parsed"])


def test_linter_rejects_fixed_ids_and_disabled_mesh_checks():
    macro = _input_text(JOINT_KIND_DFM_BOLTED_SPLICE, "mac")
    for command in (
        "NSEL,S,NODE,,123",
        "ASEL,S,AREA,,1",
        "LSEL,S,LINE,,42",
        "*GET,PT,NODE,3,S,X",
        "CERIG,B_MASTER,3,ALL",
        "AMESH,8",
        "LESIZE,8,,,2",
        "D,101,UY,0",
        "SFE,14,1,PRES,1,10",
        "SHPP,OFF",
        "ENG_REL=1",
    ):
        mutated = macro.replace("SOLVE\n", command + "\nSOLVE\n", 1)
        assert not lint_apdl_script(mutated, require_cycle=True).passed, command
