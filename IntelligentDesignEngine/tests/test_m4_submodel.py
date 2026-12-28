"""Offline verification suite for M4 Level-3 SHELL181 submodel compiler & Goodman engine.

Zero ANSYS 18.0, SolidWorks, or OCCT/CadQuery invocations.
"""

from __future__ import annotations

from dataclasses import replace
import json
import math
from pathlib import Path

import pytest

from IntelligentDesignEngine.deep_span.ansys_compiler import seal
from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import (
    level3_fleet,
    rewrite_zone_material_and_joints,
    stock_record,
)
from IntelligentDesignEngine.deep_span.m4_submodel import (
    BoundaryDisplacementTransfer,
    CustomSNMaterial,
    CutBoundaryNodeDOF,
    DEFAULT_ANSYS_RUNS_DIR,
    DEFAULT_ANSYS_TMP_DIR,
    GoodmanFatigueAssessment,
    HotspotExtrapolationResult,
    JOINT_KIND_HAUNCHED_FISHBELLY,
    JOINT_KIND_SPATIAL_XZ_STAY,
    PROVENANCE_SCREENING_NOTICE,
    REFERENCE_SCREENING_WARNING_LABEL,
    SCHEMA_VERSION,
    SubmodelJointSpec,
    UNITS_MM_N_MPA_TONNE_S,
    canonical_sha256,
    compile_shell181_apdl,
    default_boundary_transfer,
    evaluate_goodman_safety,
    extract_innovative_joints,
    extrapolate_iiw_hotspot,
    lint_apdl_script,
    parse_results_summary_and_assess,
    require_non_c_drive_path,
    screen_singularity,
)


def _fleet_by_name() -> dict:
    return {g.name: g for g in level3_fleet()}


def _mock_results_summary(
    *,
    max_usum: float = 1.425,
    peak_seqv: float = 188.5,
    peak_xyz: tuple[float, float, float] = (74.0, 80.0, 0.0),
    s04: tuple[float, float, float] = (155.0, 159.2, -12.0),
    s09: tuple[float, float, float] | None = (138.0, 142.2, -10.5),
    s10: tuple[float, float, float] = (135.0, 139.0, -10.0),
    s14: tuple[float, float, float] | None = (130.0, 135.2, -9.5),
    fsum_tot_f: tuple[float, float, float] = (0.012, -0.008, 0.003),
    fsum_tot_m: tuple[float, float, float] = (1.25, -0.85, 2.10),
    fsum_pri_f: tuple[float, float, float] = (-24500.0, 18200.0, -3100.0),
    fsum_pri_m: tuple[float, float, float] = (4.2e5, -1.8e5, 9.6e6),
) -> str:
    lines = [
        "ENGINEERING_RELEASE =    0.",
        f"MAX_USUM_MM = {max_usum:.8E}",
        f"PEAK_SEQV_MPA = {peak_seqv:.8E}",
        f"PEAK_XYZ_MM = {peak_xyz[0]:.8E}, {peak_xyz[1]:.8E}, {peak_xyz[2]:.8E}",
        f"GLOBAL_S1_S3_MPA = {peak_seqv:.8E}, {-45.0:.8E}",
        f"TOE_04T_SEQV_S1_S3_MPA = {s04[0]:.8E}, {s04[1]:.8E}, {s04[2]:.8E}",
    ]
    if s09 is not None:
        lines.append(
            f"TOE_09T_SEQV_S1_S3_MPA = {s09[0]:.8E}, {s09[1]:.8E}, {s09[2]:.8E}"
        )
    lines.append(
        f"TOE_10T_SEQV_S1_S3_MPA = {s10[0]:.8E}, {s10[1]:.8E}, {s10[2]:.8E}"
    )
    if s14 is not None:
        lines.append(
            f"TOE_14T_SEQV_S1_S3_MPA = {s14[0]:.8E}, {s14[1]:.8E}, {s14[2]:.8E}"
        )
    lines.extend(
        [
            f"FSUM_TOTAL_F_N = {fsum_tot_f[0]:.8E}, {fsum_tot_f[1]:.8E}, {fsum_tot_f[2]:.8E}",
            f"FSUM_TOTAL_M_NMM = {fsum_tot_m[0]:.8E}, {fsum_tot_m[1]:.8E}, {fsum_tot_m[2]:.8E}",
            f"FSUM_PRIMARY_F_N = {fsum_pri_f[0]:.8E}, {fsum_pri_f[1]:.8E}, {fsum_pri_f[2]:.8E}",
            f"FSUM_PRIMARY_M_NMM = {fsum_pri_m[0]:.8E}, {fsum_pri_m[1]:.8E}, {fsum_pri_m[2]:.8E}",
        ]
    )
    return "\n".join(lines) + "\n"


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
    assert canonical_sha256(haunch) == canonical_sha256(
        extract_innovative_joints(fish)[0]
    )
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
    asym_al, _ = rewrite_zone_material_and_joints(
        fleet["M1_L3_ASYM_HYBRID_36M"], "portal", "6082-T6"
    )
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
                workdir=Path(DEFAULT_ANSYS_RUNS_DIR) / job,
            )
            script_b = compile_shell181_apdl(
                joint,
                transfer,
                jobname=job,
                workdir=Path(DEFAULT_ANSYS_RUNS_DIR) / job,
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
            compiled_count += 1

    assert compiled_count == 6


def test_compile_shell181_apdl_rejects_c_drive_workdir_and_tmpdir() -> None:
    joint = extract_innovative_joints(_fleet_by_name()["M1_L3_FISHBELLY_35_4M"])[0]
    transfer = default_boundary_transfer(joint)
    with pytest.raises(ValueError, match="C-DRIVE BLOCKED"):
        compile_shell181_apdl(
            joint, transfer, jobname="M4_BAD_C", workdir=r"C:\temp\m4_bad"
        )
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
    no_fsum = "\n".join(
        line for line in good_script.splitlines() if line.strip().upper() != "FSUM"
    )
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
        r"E:\ANSYS_APDL_Workspace\runs\M4_LINT_BASE",
        r"C:\ANSYS_Runs\M4_LINT_BASE",
    )
    report_c = lint_apdl_script(c_path_script)
    assert report_c.passed is False
    assert report_c.checks_dict["no_c_drive_paths"] is False

    # 5. Missing /CLEAR,NOSTART
    no_clear = good_script.replace("/CLEAR,NOSTART\n", "", 1)
    assert lint_apdl_script(no_clear).checks_dict["clear_nostart"] is False

    # 6. Claiming engineering_release: true
    bad_rel = good_script.replace(
        "engineering_release: false", "engineering_release: true"
    )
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
    quad = extrapolate_iiw_hotspot(
        159.2, 140.0, sigma_09t=142.2, sigma_14t=135.2, plate_thickness_mm=10.0
    )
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
# 6. End-to-End Offline Mock results_summary.txt -> Hotspot -> Goodman
# ---------------------------------------------------------------------------


def test_parse_results_summary_and_assess_end_to_end() -> None:
    fleet = _fleet_by_name()
    joint = extract_innovative_joints(fleet["M1_L3_FISHBELLY_35_4M"])[0]

    # Single-loadcase R=0.15 mock summary (quadratic 0.4t/0.9t/1.4t = exact 180.0 MPa)
    summary_max = _mock_results_summary(
        peak_xyz=(74.0, 80.0, 0.0),
        s04=(155.0, 159.2, -12.0),
        s09=(138.0, 142.2, -10.5),
        s10=(135.0, 140.0, -10.0),
        s14=(130.0, 135.2, -9.5),
    )
    report = parse_results_summary_and_assess(
        summary_max,
        joint,
        stress_ratio_r=0.15,
        reference_screening_only=True,
    )
    assert report.schema == SCHEMA_VERSION
    assert report.design_id == "M1_L3_FISHBELLY_35_4M"
    assert report.structural_graph_sha256 == joint.structural_graph_sha256
    assert report.engineering_release is False
    assert report.reaction_equilibrium.equilibrium_ok is True
    assert report.hotspot.method == "iiw_quadratic_04t_09t_14t"
    assert math.isclose(report.hotspot.governing_sigma_hs_mpa, 180.0, abs_tol=1e-9)
    assert report.hotspot.singularity_suspected is False
    assert math.isclose(report.goodman.sigma_max_mpa, 180.0, abs_tol=1e-9)
    assert math.isclose(report.goodman.sigma_min_mpa, 27.0, abs_tol=1e-9)
    assert report.goodman.engineering_release is False
    assert report.goodman.reference_screening_only is True

    # JSON round-trip & deterministic report SHA-256
    report_2 = parse_results_summary_and_assess(
        summary_max, joint, stress_ratio_r=0.15, reference_screening_only=True
    )
    assert report.report_sha256 == report_2.report_sha256
    payload = json.loads(report.to_json())
    assert payload["engineering_release"] is False
    assert payload["goodman"]["engineering_release"] is False
    assert payload["hotspot"]["engineering_release"] is False

    # Two-loadcase mode (explicit min-load summary) + singularity near left cut boundary
    xmin = joint.cut_plane_bounds_mm[0][0]
    summary_singular = _mock_results_summary(
        peak_seqv=420.0,
        peak_xyz=(xmin + 2.0, 80.0, 0.0),  # 2 mm < 1.0 * 10 mm -> singularity!
        fsum_tot_f=(250.0, 0.0, 0.0),       # unbalanced reaction -> equilibrium_ok=False
    )
    summary_min = _mock_results_summary(
        s04=(30.0, 32.0, -5.0),
        s09=(27.0, 29.0, -4.0),
        s10=(26.0, 28.0, -4.0),
        s14=(25.0, 27.0, -3.5),
    )
    report_two = parse_results_summary_and_assess(
        summary_singular,
        joint,
        min_load_results_summary_text=summary_min,
        reference_screening_only=True,
    )
    assert report_two.hotspot.singularity_suspected is True
    assert report_two.reaction_equilibrium.equilibrium_ok is False
    assert report_two.goodman.sigma_min_mpa < report_two.goodman.sigma_max_mpa
    assert report_two.engineering_release is False
