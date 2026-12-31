"""Offline verification for V4 SHELL181, historical R2-R3 and IIW Miner screening.

Zero ANSYS 18.0, SolidWorks, or OCCT/CadQuery invocations.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import json
import math
import re
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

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
    FLAGSHIPS,
    WeldCycle,
    WeldFATCurve,
    assess_cycle,
    assess_path_spectrum,
    evaluate_weld_fatigue,
    prepare_flagship,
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
from IntelligentDesignEngine.deep_span.m4_submodel import run_m4_submodel_verify as runner, rst_audit
from IntelligentDesignEngine.deep_span.m4_submodel.shell_geometry import ShellGeometry, TOE_FRACTIONS, geometry_for


@lru_cache(maxsize=1)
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
    assert haunch.plate_thickness_mm == float(fish.root[2])
    assert haunch.mesh_size_mm <= 0.4 * haunch.plate_thickness_mm
    assert haunch.material_grade == "Q355B"
    assert haunch.haunch_depth_delta_mm == float(fish.root_depth_delta_mm)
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
            assert "CM_TOE_R_CROWN_04T" in script_a
            assert "CM_TOE_L_CROWN_10T" in script_a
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
            _assert_explicit_mesh(joint, script_a)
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

# 6. R2 fabrication, cut recovery, topology and v180 sequence


KINDS = (JOINT_KIND_HAUNCHED_FISHBELLY, JOINT_KIND_SPATIAL_XZ_STAY, JOINT_KIND_DFM_BOLTED_SPLICE)
ROOT, STAY, SPLICE = KINDS


def _assert_explicit_mesh(joint, deck):
    m = geometry_for(joint)
    nodes = [line[2:] for line in deck.splitlines() if re.match(r"^N,\d", line)]
    elements = [line[2:] for line in deck.splitlines() if re.match(r"^E,\d", line)]
    n = np.fromstring(",".join(nodes), sep=",").reshape(-1, 4)
    e = np.fromstring(",".join(elements), sep=",", dtype=int).reshape(-1, 4)
    assert np.array_equal(n[:, 0], np.arange(1, len(m.nodes) + 1))
    np.testing.assert_allclose(n[:, 1:], m.nodes, atol=1e-6, rtol=0)
    assert np.array_equal(e - 1, m.connectivity)
    points = n[e - 1, 1:]
    edges = np.roll(points, -1, axis=1) - points
    cross = np.cross(edges, np.roll(edges, -1, axis=1))
    assert np.all(np.einsum("nki,ni->nk", cross, m.outward) > 0)
    assert 1 <= m.max_edge_ratio < 12 and m.min_edge_mm > 0
    assert not re.search(r"[ \t]\*", deck)
    assert len(re.findall(r"^\*VWRITE,", deck, re.M)) == len(re.findall(r"^\('", deck, re.M))
    assert all(len(line) <= 80 for line in deck.splitlines() if line.startswith(("(", "*VWRITE")))
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    a, b = e.ravel() - 1, np.roll(e, -1, axis=1).ravel() - 1
    net = coo_matrix((np.ones(len(a)), (a, b)), shape=(len(n), len(n)))
    assert connected_components(net, directed=False, return_labels=False) == (2 if m.bolts else 1)


@pytest.fixture(scope="module", params=tuple(FLAGSHIPS))
def frame(request):
    return prepare_flagship(request.param)


@pytest.fixture(scope="module")
def jobs(frame):
    root = solver.RUNS / "wave2_submodel_v4_preview"
    return {j.joint.joint_kind: j for j in runner._jobs(frame, root, None, 90)}


def test_flagship_uses_v4_production_recipe_and_real_cut_fields(frame, jobs):
    assert tuple(jobs) == KINDS
    assert frame.record["dfm"]["passed"] is True
    assert frame.archive["physics_sha256"] == frame.record["physics_sha256"]
    assert frame.archive["parts_sha256"] == frame.record["parts_sha256"]
    assert frame.archive["input_sha256"] == frame.archive["files_sha256"]["frame.inp"]
    for job in jobs.values():
        joint = job.joint
        assert joint.design_id == FLAGSHIPS[frame.key]
        assert joint.dfm_screen_passed is True
        assert not joint.engineering_release and joint.reference_screening_only
        assert evidence.joint_from_dict(json.loads(joint.to_json())) == joint
        assert joint.fabrication_sha256 in job.deck
        assert not job.source["native_rst_verified"] and job.field_table is None
        check = job.source["cad_readback"]
        assert check["stage"] == "V4-PROD" and len(check["files_sha256"]) == 5
        assert job.source["run_id"] == "v4prod"
        assert job.source["origin"] == f"docs/v4_flagships/{frame.key}_m2.json"
        assert len(check["part_ids"]) == {ROOT: 3, STAY: 6, SPLICE: 12}[joint.joint_kind]
        assert check["measured_planes"] == (10 if joint.joint_kind == STAY else 4)
        assert check["max_plane_offset_mm"] < 1e-5 and check["max_extent_error_mm"] < 1e-5
        assert check["max_volume_relative_error"] < 1e-7 and not check["engineering_release"]
        if joint.bolt_count:
            assert check["max_seat_error_mm"] < 1e-5 and check["max_bore_offset_mm"] < 1e-5
        a, b = job.source["states"]
        assert a["load_case_id"] == job.source["working_governing_case"]
        assert not a["conditions"]["proof"] and a["conditions"]["live_kn"] > 0
        assert b["conditions"]["live_kn"] == 0
        assert a["settlement_mm"] == b["settlement_mm"]
        assert a["field_sha256"] != b["field_sha256"]
        for state, transfer in zip((a, b), job.transfers):
            assert evidence.transfer_from_dict(state["transfer"]) == transfer
            for record, cut in zip(state["end_fields"], geometry_for(joint).cuts, strict=True):
                assert record["part"] == cut.part
                assert record["target_global_mm"] == pytest.approx(np.add(joint.joint_origin_global_mm, cut.center))
                for p, u in zip(record["ends_global_mm"], record["end_dof"]):
                    assert evidence.interpolate_beam({**record, "target_global_mm": p}) == pytest.approx(u)
    assert jobs[STAY].joint.branch_section_mm == (80, 60, 5)


@pytest.mark.parametrize("kind", KINDS)
def test_all_flagship_decks_have_physical_quad_mesh_and_signed_paths(jobs, kind):
    job = jobs[kind]
    deck = job.deck
    joint = job.joint
    m = geometry_for(joint)
    _assert_explicit_mesh(joint, deck)
    assert m.max_jacobian_ratio < 10 and 20 < m.min_corner_angle_deg < m.max_corner_angle_deg < 155
    assert m.max_parallel_deviation_deg < 70 and m.max_aspect_ratio < 12
    _check_free_edges(m)
    assert deck == compile_shell181_apdl(joint, job.transfers[0], jobname=job.job,
                                       min_boundary_transfer=job.transfers[1], workdir=job.folder)
    restored = evidence.joint_from_dict(json.loads(joint.to_json()))
    a, b = (evidence.transfer_from_dict(json.loads(t.to_json())) for t in job.transfers)
    assert deck == compile_shell181_apdl(restored, a, jobname=job.job, min_boundary_transfer=b, workdir=job.folder)
    assert not re.search(r"(?<=[(=,])-0(?=,|\)|$|\*)", deck, re.M)
    assert lint_apdl_script(deck, jobname=job.job, require_cycle=True).passed
    assert not lint_apdl_script(deck, jobname=job.job + "_other").passed
    assert deck.count("SOLVE\n") == 2 + bool(m.bolts)
    assert "OUTRES,ALL,LAST" in deck and "SET,1,1" not in deck
    assert "SHELL,TOP" in deck and "*GET,T_SX,NODE,PT_A,S,X" in deck
    assert len(m.paths) == (27 if kind == STAY else 20)
    assert len(m.samples) == 4 * len(m.paths)
    for path in m.paths:
        for tag, ratio in TOE_FRACTIONS.items():
            key = path.component(tag)
            assert f"CM,{key},NODE\n" in deck
            assert deck.count(f"CMSEL,S,{key}\n") == 2
            xyz = m.nodes[m.samples[key]]
            assert math.dist(path.origin, xyz) == pytest.approx(ratio * path.thickness_mm, abs=1e-5)
            assert np.subtract(xyz, path.origin) == pytest.approx(np.multiply(path.direction, ratio*path.thickness_mm), abs=1e-5)
    for side in "LR":
        assert f"CM_TOE_{side}_CROWN_04T" in deck
        for tag in TOE_FRACTIONS:
            for i in (1, 2, 3, 4):
                assert m.samples[f"CM_TOE_{side}_C{i}_{tag}"] == m.samples[f"CM_TOE_{side}_C{i}W_{tag}"]
            corners = m.nodes[[m.samples[f"CM_TOE_{side}_C{i}_{tag}"] for i in range(1, 5)]]
            assert set(map(tuple, corners[:, 1:])) == {(sy*m.hy, sz*m.hz) for sy in (-1, 1) for sz in (-1, 1)}
    assert " *" not in deck


def test_real_portal_stock_and_symmetric_stays(frame, jobs):
    root, stay = jobs[ROOT].joint, jobs[STAY].joint
    assert root.base_plate.thickness_mm == 16
    assert root.base_plate.bounds_mm == ((-root.leg_section_mm[0] / 2 - 20, 80, -40),
                                         (root.leg_section_mm[0] / 2 + 20, 96, 40))
    assert root.diaphragm_thickness_mm == frame.record["spec"]["diaphragm"] == 0
    assert root.doubler_thickness_mm == frame.record["spec"]["doubler"] == 0
    assert [p.kind for p in root.plates] == ["portal base plate"]
    assert root.leg.end_planes[0][0][1] == 96
    assert root.cut_plane_bounds_mm[0][1] == -80
    assert root.base_plate == stay.base_plate
    m = geometry_for(stay)
    a, b, z = stay.stays
    assert a.mode == b.mode == "transverse_x" and z.mode == "longitudinal_z"
    assert a.axis_mm[0][0] == -620 and b.axis_mm[0][0] == 620
    with pytest.raises(ValueError, match="A-frame"):
        replace(stay, stays=(b, a, z))
    assert a.axis_mm[1] == b.axis_mm[1] == (0., 520., 0.)
    assert z.axis_mm == ((0., 210., 0.), (0., 675., -290.))
    assert z.end_planes[0][0][2] == -40
    assert {s.name for s in m.sections} == {"CHORD", "BASE", "LEG", "WELD", "STAY_XM", "STAY_XP", "STAY_Z"}
    assert {c.name for c in m.cuts} == {"CM_CUT_CHORD_L", "CM_CUT_CHORD_R", "CM_CUT_STAY_Z", "CM_CUT_LEG_TOP"}
    assert all(np.allclose((m.nodes[m.cut_nodes[c.name]] - c.center) @ c.normal, 0., atol=1e-6)
               for c in m.cuts)
    for name in ("STAY_XM", "STAY_XP", "STAY_Z"):
        assert f"GE_{name}_TOP" in jobs[STAY].deck
    for job in (jobs[ROOT], jobs[STAY]):
        assert "COLLAR" not in job.deck and "HAUNCH" not in job.deck
        model = geometry_for(job.joint)
        xyz = model.nodes[model.face_indices("LEG_WELD")]
        assert np.ptp(xyz[:, 1]) > 0 and np.ptp(abs(xyz[:, 0])) > 0
    for sign in (-1., 1.):
        flag = screen_singularity((sign * m.toe, m.hy, 0), 100., [], m.t, joint_spec=stay)
        assert flag.singularity_suspected and flag.nearest_constraint == "BASE_ROOT"


def test_r1_optional_diaphragm_and_tapered_doublers_are_data_driven():
    spec = replace(_fleet_by_name()["M1_L3_FISHBELLY_35_4M"], diaphragm=10, doubler=8)
    joint = extract_innovative_joints(spec)[0]
    assert joint.diaphragm_thickness_mm == 10 and joint.doubler_thickness_mm == 8
    assert joint.base_plate.bounds_mm[0][1] == 88
    assert sum(p.kind == "portal diaphragm" for p in joint.plates) == 2
    assert sum(p.kind == "cheek doubler" for p in joint.plates) == 2
    assert sum(p.kind == "flange doubler" for p in joint.plates) == 1
    m = ShellGeometry(joint)
    assert [face for face, _ in m.groups] == [f for f in m.faces for _ in m.faces[f]]
    assert set(m.nodes[m.face_indices("DIAPH"), 0]) == {-spec.leg[0] / 2., spec.leg[0] / 2.}
    for kind in ("CHEEK_DOUBLER", "FLANGE_DOUBLER"):
        secs = [s for s in m.sections if s.name == kind]
        assert len(secs) > 2 and max(s.thickness for s in secs) == pytest.approx(m.t + spec.doubler)
        assert all(s.offset == pytest.approx((m.t - s.thickness) / 2) for s in secs)
    with pytest.raises(ValueError, match="diaphragm"):
        replace(joint, plates=tuple(p for p in joint.plates if p.kind != "portal diaphragm"))


def test_splice_holes_ribs_midsurfaces_and_real_part_identity(jobs):
    job = jobs[SPLICE]
    s = job.joint
    m = geometry_for(s)
    assert s.branch_section_mm == (240, 230, 25)
    assert s.flange_thickness_mm == 25 and s.bolt_diameter_mm == 20 and s.bore_diameter_mm == 22
    assert s.bolt_count == len(set(s.bolt_parts)) == 4
    assert set(s.bolt_centers_mm) == {(y, z) for y in (-60., 60.) for z in (-80., 80.)}
    assert len(s.ribs) == 4 and all(p.thickness_mm == 10 for p in s.ribs)
    assert all(math.dist(*p.vertices_mm[:2]) == pytest.approx(75) for p in s.ribs)
    assert s.chords[0].part != s.chords[1].part
    assert [c.part for c in m.cuts] == [tube.part for tube in s.chords]
    assert max(s.segment_lengths_mm) <= 12500
    assert s.joint_origin_global_mm[0] in {q["x_mm"] for q in job.source["dfm"]["splice_stations"]}
    assert all(plane[0][0] == sign * s.flange_thickness_mm for sign, plane in
               zip((-1, 1), (s.chords[0].end_planes[1], s.chords[1].end_planes[0])))
    for side, sign in zip("LR", (-1, 1)):
        nodes = m.nodes[np.unique(np.concatenate([m.face_indices(f) for f in m.faces
                                                if f == f"FL_{side}" or f.startswith(f"W_{side}")]))]
        assert np.all(nodes[:, 0] == sign * 1e-4)
        assert np.ptp(nodes[:, 1:3], axis=0) == pytest.approx([240, 230])
        for i, (y, z) in enumerate(m.bolts, 1):
            d = np.linalg.norm(nodes[:, 1:3] - [y, z], axis=1)
            assert d.min() == pytest.approx(11)
            assert np.isclose(d, 11).sum() >= 24
            annulus = m.nodes[m.face_indices(f"W_{side}{i}")]
            r = np.linalg.norm(annulus[:, 1:] - [y, z], axis=1)
            assert (min(r), max(r)) == pytest.approx((11, 18.5))
            assert len(annulus) > 40
    for field in (dict(flange_thickness_mm=10), dict(bolt_diameter_mm=24), dict(bolt_preload_n=-1),
                  dict(bore_diameter_mm=20), dict(bolt_centers_mm=s.bolt_centers_mm[:-1]),
                  dict(branch_section_mm=(328, 248, 25)), dict(friction_coefficient=.15),
                  dict(segment_lengths_mm=(13000.,)), dict(plates=s.plates[:-1])):
        with pytest.raises(ValueError):
            replace(s, **field)


def test_outer_20mm_seat_uses_sloping_axes_and_different_sections():
    from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import fabricate
    spec = _fleet_by_name()["M1_L3_FISHBELLY_35_4M"]
    parts = fabricate(spec)[1]["parts"]
    idx = next(i for i, p in enumerate(parts) if p["kind"] == "bolted splice flange"
               and not p["tower_interface"] and p["thickness_mm"] == 20 and p["cap_level"] == "lower"
               and p["shape"][1][2] < 0)
    station = parts[idx]["flange_station_mm"]
    def extract(rows, at=station):
        return extract_innovative_joints(spec, parts=rows, splice_x_mm=at)[-1]
    s = extract(parts)
    assert s.flange_thickness_mm == 20 and s.bolt_count == 4
    assert s.chords[0].section_mm != s.chords[1].section_mm
    assert s.branch_section_mm == (290., 230., 20.)
    m = geometry_for(s)
    assert not math.isclose(m.cuts[0].center[1], 0)
    for cut, tube in zip(m.cuts, s.chords):
        a, b = np.asarray(tube.axis_mm)
        assert np.linalg.norm(np.cross(cut.center - a, b - a)) / np.linalg.norm(b - a) < 1e-5
    assert any(abs(p.direction[1]) > .01 for p in m.paths if p.name.startswith("L_"))
    with pytest.raises(ValueError, match="station"):
        extract(parts, 0)
    with pytest.raises(ValueError, match="pair"):
        extract(parts[:idx] + parts[idx + 1:])
    bad = dict(parts[idx], bores=parts[idx]["bores"][:-1])
    with pytest.raises(ValueError, match="bores"):
        extract(parts[:idx] + [bad] + parts[idx + 1:])
    with pytest.raises(ValueError, match="R1 PL10"):
        extract([p for p in parts if p["id"] != s.ribs[0].part])
    with pytest.raises(ValueError, match="shank"):
        extract([p for p in parts if p["id"] != s.bolt_parts[0]])


def test_contact_pretension_non_linear_order_and_no_cross_plate_rigid_link(jobs):
    deck = jobs[SPLICE].deck
    prep, rest = deck.split("/SOLU\n")
    sol, post = rest.split("/POST1\n")
    for line in ("ET,2,TARGE170", "ET,3,CONTA174", "ET,4,BEAM188", "ET,5,PRETS179", "ET,6,TARGE170",
                 "ET,7,CONTA174", "MP,MU,90,0.30", "KEYOPT,3,2,0", "KEYOPT,3,4,2", "KEYOPT,3,11,0",
                 "KEYOPT,3,12,0", "KEYOPT,7,2,2", "KEYOPT,7,4,1", "KEYOPT,7,12,5", "SECOFFSET,BOT"):
        assert line in prep.splitlines()
    assert prep.count("ESURF,,BOTTOM") == 2 and prep.count("ESURF,,TOP") == 8
    assert prep.count("TSHAP,PILO") == 8
    assert not any(k in deck for k in ("CERIG,", "RBE3,", "CP,", "NUMMRG,", "SHPP,OFF", " *"))
    assert prep.count("PSMESH,") == prep.count("SLOAD,") == 4
    for i in range(1, 5):
        cut = f"PSMESH,{100+i},BOLT{i},,ALL,,0,X,0,,1E-5,5"
        assert prep.index(f"E,BH{i},BM{i}\n") < prep.index(f"E,BM{i},BN{i}\n") < prep.index(cut)
        assert prep.index(cut) < prep.index(f"SLOAD,{100+i},PL01,TINY,FORC,PRE_N,1,2")
        for side, tag in (("L", "BH"), ("R", "BN")):
            assert f"TSHAP,PILO\nE,{tag}{i}\nCMSEL,S,GE_W_{side}{i}\nNSLE,S" in prep
    preload, peak, tare, _ = sol.split("SOLVE\n")
    assert "NLGEOM,OFF" in preload and "D,ALL,ALL,0" in preload and "D,CUR_N" not in preload
    assert all(c in preload for c in ("NROPT,UNSYM", "AUTOTS,ON", "NEQIT,60", "LNSRCH,ON",
                                      "CNVTOL,F,,0.005,2,1.0", "CNVTOL,M,,0.005,2,1.0"))
    for step, group in enumerate((preload, peak, tare), 1):
        assert f"TIME,{step}\nKBC,0\nNSUBST,5,100,2" in group
    assert "D,CUR_N" in peak and "D,CUR_N" in tare
    assert [line for line in post.splitlines() if line.startswith("SET,")] == [
        "SET,1,LAST", "SET,2,LAST", "SET,3,LAST"]
    assert post.count("('LOAD_STEP = ") == 2 and post.count("('PRE_TIME = ") == 1
    assert "NMISC,9" in post and "ETABLE,BAX,SMISC,1" in post
    for corner in range(4):
        assert post.count(f"ETABLE,CPRES{corner},SMISC,{1+corner}\n") == 3
        assert post.count(f"ETABLE,CPEN{corner},NMISC,{9+corner}\n") == 3
    assert "('PRE_AXIAL_1_N = " in post and "('AXIAL_4_N = " in post


@pytest.mark.parametrize(("good", "bad"), [
    ("KEYOPT,3,11,0", "KEYOPT,3,11,1"), ("MP,MU,90,0.30", "MP,MU,90,0.01"),
    ("ESURF,,BOTTOM", "ESURF,,TOP"), ("PSMESH,101", "PSMESH,201"),
    ("SLOAD,101,PL01,TINY,FORC,PRE_N,1,2", "SLOAD,101,PL01,TINY,FORC,PRE_N,1,3"),
    ("NLGEOM,OFF", "NLGEOM,ON"), ("SET,3,LAST", "SET,3,1"), ("KEYOPT,7,4,1", "KEYOPT,7,4,2"),
    ("CM,CM_TOE_L_C4W_04T,NODE", "! Missing corner"), ("NEQIT,60", " * wrong APDL comment"),
    ("NEQIT,60", "NEQIT,2"), ("PRE_N=110000", "PRE_N=0"), ("D_BOLT=20", "D_BOLT=24"),
    ("T_FLANGE=25", "T_FLANGE=10"), ("KEYOPT,3,11,0", "KEYOPT,3,11,0\nKEYOPT,3,11,1"),
    ("ETABLE,CPEN3,NMISC,12", "ETABLE,CPEN3,NMISC,11"), ("TYPE,2\nESURF,,BOTTOM", "TYPE,3\nESURF,,BOTTOM"),
    ("*VWRITE,T_SN,T_SEQV", "*VWRITE,T_SEQV,T_SEQV"), ("REAL,11", "REAL,12"),
])
def test_linter_detects_splice_regression(jobs, good, bad):
    deck = jobs[SPLICE].deck
    assert good in deck
    assert not lint_apdl_script(deck.replace(good, bad, 1), require_cycle=True).passed


def test_linter_rejects_fixed_ids_disabled_checks_and_mesh_tampering(jobs):
    macro = jobs[SPLICE].deck
    for command in ("NSEL,S,NODE,,123", "ASEL,S,AREA,,1", "LSEL,S,LINE,,42", "*GET,PT,NODE,3,S,X",
                    "CERIG,B_MASTER,3,ALL", "AMESH,8", "LESIZE,8,,,2", "D,101,UY,0",
                    "SFE,14,1,PRES,1,10", "SHPP,OFF", "ENG_REL=1"):
        mutated = macro.replace("SOLVE\n", command + "\nSOLVE\n", 1)
        assert not lint_apdl_script(mutated, require_cycle=True).passed, command
    assert not lint_apdl_script(macro.replace("\nN,1,", "\nN,99,", 1)).passed
    assert not lint_apdl_script(macro.replace("SOLVE\n", "", 1), require_cycle=True).passed


def test_working_spectrum_transfers_recover_half_load_at_linear_frame_only(frame):
    joint = frame.joints[-1]
    pairs = {key: frame.recover(joint, key) for key in ("full_load", "half_load", "eccentric", "braking")}
    for key, (_, source, _) in pairs.items():
        a, b = source["states"]
        assert source["case"] == key and a["conditions"]["live_kn"] > 0 == b["conditions"]["live_kn"]
        assert a["conditions"]["baseline"] == b["load_case_id"].split("/")[1]
    assert pairs["braking"][1]["states"][0]["conditions"]["brake_g"] == .05
    assert pairs["eccentric"][1]["states"][0]["load_case_id"] == "0/PATCH"
    full, tare = pairs["full_load"][0]
    half, tare2 = pairs["half_load"][0]
    assert tare == tare2
    for a, b, c in zip(full.stations, tare.stations, half.stations):
        for k in ("ux_mm", "uy_mm", "uz_mm", "rotx_rad", "roty_rad", "rotz_rad"):
            assert getattr(c, k) == pytest.approx((getattr(a, k) + getattr(b, k)) / 2, abs=1e-10)
    with pytest.raises(ValueError, match="distinct"):
        compile_shell181_apdl(joint, full, jobname="same", min_boundary_transfer=replace(full, load_case_id="copy"))
    with pytest.raises(ValueError, match="incomplete"):
        compile_shell181_apdl(frame.joints[1], full, jobname="wrong")


# 7. As-welded structural stress. Do not mix means, signs, locations or cycles.


@pytest.mark.parametrize(("peak", "tare"), [(90., 0.), (45., -45.), (-110., -200.), (-200., -110.), (190., 100.)])
def test_fat90_equal_full_ranges_including_all_compressive(peak, tare):
    result = evaluate_weld_fatigue([WeldCycle("reversal", 2_000_000, peak, tare)], thickness_mm=10.)
    term, = result.spectrum
    assert term.stress_range_mpa == 90
    assert term.cycles_to_failure == 2_000_000 and term.slope == 3
    assert result.damage == 1 and result.equivalent_range_mpa == 90
    assert result.total_cycles == result.reference_cycles == 2_000_000
    assert not result.mean_stress_credit and result.reference_screening_only
    assert not result.engineering_release and "GB 50017" in result.basis and "GB/T 3811" in result.basis
    assert json.loads(result.to_json())["spectrum"][0]["cycle"]["peak_mpa"] == peak
    for kwargs in (dict(mean_stress_credit=True), dict(reference_screening_only=False), dict(engineering_release=True)):
        with pytest.raises(ValueError):
            replace(result, **kwargs)


def test_iiw_signed_parabola_exact_and_linear_formula():
    # The exact intercept matters. Extrapolating unsigned equivalent stresses loses it.
    def signed(x):
        return -130 + 250 * x - 85 * x * x
    values = [signed(x) for x in (.4, .9, 1., 1.4)]
    hs = extrapolate_iiw_hotspot(values[0], values[2], sigma_09t=values[1], sigma_14t=values[3])
    assert hs.governing_sigma_hs_mpa == pytest.approx(-130, abs=1e-12)
    assert hs.sigma_hs_linear_mpa == pytest.approx(1.67 * signed(.4) - .67 * signed(1), abs=1e-12)


@pytest.mark.parametrize(("fat", "t", "exponent"), [(90, 8, .3), (90, 25, .3), (90, 50, .3), (100, 40, .2), (100, 25, .3)])
def test_knee_thickness_slope_and_life_inverse(fat, t, exponent):
    curve = WeldFATCurve(t, fat, exponent)
    reference = fat * min(1, (25 / t)**exponent)
    knee = reference * (.2**(1 / 3))
    assert curve.corrected_fat_mpa == pytest.approx(reference)
    assert curve.knee_range_mpa == pytest.approx(knee)
    for stress, life in ((2 * reference, 250_000), (reference, 2_000_000), (knee, 10_000_000),
                        (knee / 2, 320_000_000), (knee / 10, 1e12)):
        assert curve.cycles_to_failure(stress) == pytest.approx(life, rel=1e-12)
        assert curve.equivalent_range(1000 / life, 1000) == pytest.approx(stress, rel=1e-12)
    assert curve.equivalent_range(0., 1) == 0
    assert curve.cycles_to_failure(0) is None
    if t > 25:
        assert curve.cycles_to_failure(fat) < 2_000_000


def test_four_case_miner_both_slopes_no_cutoff_and_zero_range_is_json_safe():
    knee = 90 * (.2**(1 / 3))
    spectrum = [
        WeldCycle("full_load", 500_000, -210, -120),
        WeldCycle("half_load", 8_000_000, knee / 2, 0),
        dict(name="eccentric", cycles=100_000, peak_mpa=90, tare_mpa=-90),
        WeldCycle("braking", 400_000, 30, 30),
    ]
    result = evaluate_weld_fatigue(spectrum, thickness_mm=20, spectrum_assumption="Illustrative counts")
    assert [s.slope for s in result.spectrum] == [3, 5, 3, 5]
    assert [s.damage for s in result.spectrum] == pytest.approx([.25, .025, .4, 0], rel=1e-12)
    assert result.damage == pytest.approx(.675, rel=1e-12)
    assert result.total_cycles == 9_000_000
    assert result.equivalent_range_mpa == pytest.approx(knee * (.675 * 10 / 9)**.2, rel=1e-12)
    assert result.equivalent_range_at_2m_mpa == pytest.approx(90 * .675**(1 / 3), rel=1e-12)
    assert json.loads(result.to_json())["spectrum"][3]["cycles_to_failure"] is None
    assert result.spectrum_assumption == "Illustrative counts" and "Infinity" not in result.to_json()
    zero = evaluate_weld_fatigue(spectrum[-1:], thickness_mm=15.)
    assert zero.damage == zero.equivalent_range_mpa == zero.equivalent_range_at_2m_mpa == 0
    severe = evaluate_weld_fatigue([WeldCycle("double", 4_000_000, 100, 0)], thickness_mm=25, fat_class_mpa=100)
    assert severe.damage == 2 and severe.equivalent_range_mpa == 100
    assert not severe.engineering_release


def test_miner_traces_the_same_physical_point_for_the_whole_spectrum():
    pairs = {"full_load": {"left": (-100, -10), "right": (0, 0)},
           "braking": {"left": (-300, -300), "right": (110, 20)}}
    counts = {"full_load": 1_000_000, "braking": 1_100_000}
    thickness = {"left": 10, "right": 10}
    key, by_path = assess_path_spectrum(pairs, counts, thickness)
    assert key == "right" and by_path[key].damage == pytest.approx(.55)
    assert by_path["left"].damage == .5
    with pytest.raises(ValueError, match="matched"):
        assess_path_spectrum(pairs, {"full_load": 1}, thickness)
    with pytest.raises(ValueError, match="physical paths"):
        assess_path_spectrum(pairs, counts, {"left": 10})


@pytest.mark.parametrize("invalid", [dict(thickness_mm=0), dict(thickness_mm=math.nan), dict(fat_class_mpa=80),
                                    dict(thickness_exponent=-.1), dict(thickness_exponent=math.inf),
                                    dict(material_family="aluminium"), dict(spectrum_assumption=" "),
                                    dict(reference_screening_only=False)])
def test_welded_curve_rejects_out_of_scope_inputs(invalid):
    with pytest.raises(ValueError):
        evaluate_weld_fatigue([WeldCycle("working", 1, 0, -55)], **{"thickness_mm": 10, **invalid})


@pytest.mark.parametrize("args", [("", 1, 90, 0), ("x", True, 90, 0), ("x", 1.5, 90, 0), ("x", 0, 90, 0), ("x", -1, 90, 0),
                                 ("x", 2, math.nan, 0), ("x", 1, 90, math.inf), ("x", 2, 1e308, -1e308)])
def test_weld_cycle_validation(args):
    with pytest.raises(ValueError):
        WeldCycle(*args)


def test_empty_duplicate_and_invalid_stress_ranges():
    for spectrum in ([], [WeldCycle("same", 1, 10, 0)] * 2, [None]):
        with pytest.raises(ValueError):
            evaluate_weld_fatigue(spectrum, thickness_mm=10.)
    for value in (-1, math.inf, math.nan, True):
        with pytest.raises(ValueError):
            WeldFATCurve(10).cycles_to_failure(value)
        with pytest.raises(ValueError):
            WeldFATCurve(10).equivalent_range(value, 10)


# 8. Fabricated ASCII data for parser contract testing. No solver results are written.


def _synthetic_summary(job):
    """Independently build every field printed by the paired deck, in APDL record order."""
    m = geometry_for(job.joint)
    lines = []
    def put(k, *values):
        lines.append(k + " = " + ",".join(f"{float(x):.12E}" for x in values))
    def bolt(prefix):
        put(prefix + "CONTACT", 83, .0001)
        put(prefix + "GAP_MM", 0 if prefix else .05)
        for i in range(1, 5):
            put(f"{prefix}AXIAL_{i}_N", job.joint.bolt_preload_n + (0 if prefix else 600 * i))
    put("ENGINEERING_RELEASE", 0)
    put("N_ELEMENTS", m.element_count)
    put("N_NODES", len(m.nodes))
    put("MAX_ASPECT_RATIO", m.max_edge_ratio)
    for i, section in enumerate(m.sections, 1):
        put(f"SECTION_{i}", m.section_counts[section], i)
    if m.bolts:
        rings = [sum(len(m.face_elements(f"W_{side}{i}")) for i in range(1, 5)) for side in "LR"]
        put("PAIR_COUNT", *(r + len(m.face_elements(f"FL_{side}")) for side, r in zip("LR", rings)))
        put("PRE_PIL_MPC", 4, 8, sum(rings))
        for i in range(1, 5):
            put(f"BOLT_{i}", 2, len(m.face_indices(f"W_L{i}")), len(m.face_indices(f"W_R{i}")))
    for name, nodes in m.cut_nodes.items():
        put(name + "_COUNT", len(nodes))
    put("CM_CUT_ALL_COUNT", sum(map(len, m.cut_nodes.values())))
    for name in m.samples:
        put(name + "_COUNT", 1)
    if m.bolts:
        put("PRE_TIME", 1)
        bolt("PRE_")
    for order, transfer in enumerate(job.transfers):
        step = 1 + order + int(bool(m.bolts))
        put("LOAD_STEP", step)
        put("TIME_END", step)
        if m.bolts:
            bolt("")
        put("FSUM_TOTAL_F_N", 0, 0, 0)
        put("FSUM_TOTAL_M_NMM", 0, 0, 0)
        for cut, station in zip(m.cuts, transfer.stations, strict=True):
            suffix = cut.name.removeprefix("CM_CUT_")
            sign = {"CHORD_L": 1, "CHORD_R": -1}.get(suffix, 0)
            put(f"FSUM_{suffix}_F_N", 100 * sign, 0, 0)
            put(f"FSUM_{suffix}_M_NMM", 0, 0, 200 * sign)
            xyz = m.nodes[m.cut_nodes[cut.name][0]]
            rotation = np.array([station.rotx_rad, station.roty_rad, station.rotz_rad])
            center_u = np.array([station.ux_mm, station.uy_mm, station.uz_mm])
            put(f"BC_{suffix}_XYZ", *xyz)
            put(f"BC_{suffix}_U", *(center_u + np.cross(rotation, xyz - cut.center)))
            put(f"BC_{suffix}_ROT", *rotation)
        put("MAX_USUM_MM", 60.)
        for face in ("BOT", "TOP"):
            put(face + "_SEQV_MPA", 240 if face == "TOP" else 220)
            put(face + "_XYZ_MM", *m.nodes[0])
        for path in m.paths:
            # The high crown peak is almost constant. The all-compressive corner
            # range on the adjacent web at that same node must govern.
            stress = {"L_C3W": (-210., -120.), "L_CROWN": (230., 221.)}.get(path.name, (28., -10.))[order]
            for tag in TOE_FRACTIONS:
                stem = path.component(tag)[3:]
                put(stem + "_XYZ", *path.sample(tag))
                put(stem + "_S", stress, stress, 0)
                put(stem + "_N_VM", stress, abs(stress))
                put(stem + "_S1_S3", max(0, stress), min(0, stress))
    return "\n".join(lines) + "\n"


def _changed_record(raw, key, value):
    out, n = re.subn(r"^" + re.escape(key) + r" = .*$", key + " = " + value, raw, count=1, flags=re.M)
    assert n == 1
    return out


@pytest.mark.parametrize("kind", KINDS)
def test_readout_order_corner_stress_and_report_are_consistent_with_compiler(jobs, kind):
    job = jobs[kind]
    m = geometry_for(job.joint)
    text = _synthetic_summary(job)
    names = re.findall(r"^\('([A-Z0-9_]+) = ", job.deck, re.M)
    assert names == [line.partition(" = ")[0] for line in text.splitlines()]
    parsed = parse_results_summary(text, job.joint)
    assert len(parsed["steps"]) == 2
    assert [s["step"] for s in parsed["steps"]] == ([2, 3] if m.bolts else [1, 2])
    if m.bolts:
        assert parsed["preload"]["max_pressure_mpa"] == 83
        assert parsed["bolt_response"]["axial_change_from_target_n"] == (600, 1200, 1800, 2400)
        assert parsed["bolt_response"]["axial_change_from_preload_n"] == (600, 1200, 1800, 2400)
        assert parsed["bolt_response"]["max_reported_gap_mm"] == .05
    else:
        assert parsed["preload"] is parsed["bolt_response"] is None
    report, selected, paths = assess_cycle(parsed, job.joint, cycles=2_000_000, spectrum_assumption="test counts")
    assert selected == report.governing_path == "L_C3W"
    assert report.hotspot.governing_sigma_hs_mpa == pytest.approx(-210)
    assert paths["L_C3"]["peak"].governing_sigma_hs_mpa == pytest.approx(28)
    assert paths["L_CROWN"]["welded_fatigue"].spectrum[0].stress_range_mpa == pytest.approx(9)
    assert set(paths) == {p.name for p in m.paths}
    assert report.welded_fatigue.damage == pytest.approx(1., abs=1e-12)
    assert report.parent_material_reference is None
    assert report.reaction_equilibrium.equilibrium_ok and report.reference_screening_only
    doc = json.loads(report.to_json())
    digest = doc.pop("report_sha256")
    assert digest == canonical_sha256(doc) and doc["engineering_release"] is False
    assert doc["schema"] == SCHEMA_VERSION
    assert parse_results_summary_and_assess(text, job.joint, cycles=2_000_000, spectrum_assumption="test counts") == report
    with_ref = parse_results_summary_and_assess(text, job.joint, parent_material_stresses=(80, -20),
                                              use_quadratic_if_available=False)
    assert with_ref.parent_material_reference is not None
    assert with_ref.governing_path == selected and "linear" in with_ref.hotspot.method
    assert with_ref.welded_fatigue.damage == pytest.approx(1 / 2_000_000, rel=1e-12)
    assert not with_ref.parent_material_reference.engineering_release
    with pytest.raises(ValueError, match="screening"):
        assess_cycle(parsed, job.joint, reference_screening_only=False)


def test_reject_bad_contact_pretension_sequence_and_incomplete_readouts(jobs):
    job = jobs[SPLICE]
    text = _synthetic_summary(job)
    corrupt = [
        ("ENGINEERING_RELEASE", "1"), ("N_NODES", "0"), ("N_ELEMENTS", "15"),
        ("SECTION_1", "100,1"), ("MAX_ASPECT_RATIO", "12"), ("CM_CUT_CHORD_L_COUNT", "2.1"),
        ("CM_TOE_L_C3W_14T_COUNT", "2"), ("PRE_CONTACT", "83,0.02"), ("PRE_CONTACT", "0,0"),
        ("PRE_TIME", "0.90"), ("GAP_MM", "-.2"), ("PRE_AXIAL_2_N", "1099"), ("PRE_PIL_MPC", "3,8,9"),
        ("PAIR_COUNT", "1,1"), ("BOLT_3", "2,3,4"), ("CONTACT", "-1,0"), ("AXIAL_3_N", "NAN"),
        ("LOAD_STEP", "1"), ("TIME_END", "1.9"), ("FSUM_TOTAL_M_NMM", "1,0,0"),
        ("FSUM_TOTAL_F_N", "0,0"), ("TOP_SEQV_MPA", "-10"), ("MAX_USUM_MM", "-1"),
        ("TOE_R_C4_04T_XYZ", "0,0,0"), ("TOE_R_C4_04T_N_VM", "-28,28"),
        ("TOE_L_C3W_14T_S1_S3", "100,11"), ("TOE_L_C3W_10T_S", "1D999,1,1"),
    ]
    for key, value in corrupt:
        with pytest.raises(ValueError):
            parse_results_summary(_changed_record(text, key, value), job.joint)
    for raw in ("", text + "\nENGINEERING_RELEASE = 0", text + "\nBAD", text + "\nLOAD_STEP = 4",
                text + "\nPRE_TIME = 1", text + "\nMAX_USUM_MM = 11"):
        with pytest.raises(ValueError):
            parse_results_summary(raw, job.joint)
    with pytest.raises(ValueError, match="joint_spec"):
        parse_results_summary(text)
    parsed = parse_results_summary(text, job.joint)
    single = {**parsed, "steps": parsed["steps"][:1]}
    with pytest.raises(ValueError, match="two measured"):
        assess_cycle(single, job.joint)
    with pytest.raises(ValueError, match="distinct"):
        assess_cycle({**parsed, "steps": single["steps"] * 2}, job.joint)
    with pytest.raises(ValueError, match="mismatched"):
        assess_cycle(parsed, jobs[ROOT].joint)
    with pytest.raises(ValueError, match="unwelded"):
        assess_cycle(parsed, job.joint, custom_sn=object())


def _synthetic_independent_sets(parsed):
    sets = []
    for step in parsed["steps"]:
        native = deepcopy(step)
        for path in native["paths"].values():
            for row in path.values():
                row["count"] = 1
        for name, row in native["reactions"].items():
            row["count"] = parsed["component_counts"][name]
            for key in ("force_n", "moment_nmm"):
                row[key] = [-v for v in row[key]]
        sets.append(native)
    return sets


def test_binary_ascii_reconciliation_checks_every_signed_trace_and_reaction(jobs):
    job = jobs[SPLICE]
    parsed = parse_results_summary(_synthetic_summary(job), job.joint)
    sets = _synthetic_independent_sets(parsed)
    diff = rst_audit.compare(sets, parsed)
    assert diff["max_toe_difference_mpa"] == diff["max_resultant_relative_difference"] == 0
    sets[1]["paths"]["L_C4W"]["09T"]["normal_mpa"] += .001
    with pytest.raises(ValueError, match="stress mismatch"):
        rst_audit.compare(sets, parsed)
    sets[1]["paths"]["L_C4W"]["09T"]["normal_mpa"] -= .001
    sets[0]["reactions"]["CM_CUT_CHORD_L"]["force_n"][0] += 3
    with pytest.raises(ValueError, match="resultant"):
        rst_audit.compare(sets, parsed)


# 9. Public entry point, provenance checks and non-destructive publication boundaries.


def _no_external_call(*args, **kwargs):
    raise AssertionError("offline path attempted to access a native solver or archive")


def test_cli_compiles_to_fresh_location_only(tmp_path, monkeypatch, jobs, frame, capsys):
    for name in ("preflight", "storage", "launch", "check_binary", "archive"):
        monkeypatch.setattr(solver, name, _no_external_call)
    assert evidence.HISTORICAL == evidence.SEALED.with_name("submodel_r2r3")
    assert runner.OUTPUT == evidence.DOCS / "v4_flagships" / "submodel_v4"
    with pytest.raises(ValueError):
        evidence.output_location(evidence.HISTORICAL)
    preview = tmp_path / "preview"
    seen = []
    def compile_offline(**kwargs):
        seen.append(kwargs)
        return tuple(jobs.values())
    monkeypatch.setattr(runner, "compile_flagships", compile_offline)
    rows = runner.main(["--compile-only", "--vehicle", frame.key, "--output-dir", str(preview)])
    assert seen == [dict(vehicle=frame.key, spectrum=None, fat_class_mpa=90, bolt_preload_n=110_000.)]
    assert len(rows) == 3 and capsys.readouterr().out.count("COMPILED") == 3
    manifest = json.loads((preview / "compiled.json").read_bytes())
    for row, job in zip(manifest, jobs.values(), strict=True):
        assert row["job"] == job.job and row["design"] == FLAGSHIPS[frame.key]
        assert row["reference_screening_only"] and not row["analysis_run"] and not row["engineering_release"]
        macro = (preview / (job.job + ".mac")).read_bytes()
        assert macro == job.deck.encode("ascii") and solver.sha(macro) == row["apdl_sha256"]
    with pytest.raises(FileExistsError):
        runner._preview(tuple(jobs.values()), preview)
    with pytest.raises(FileExistsError):
        evidence.publish(preview, [])
    assert runner.main(["--compile-only", "--vehicle", FLAGSHIPS[frame.key], "--fat-class", "100",
                        "--preload-n", "95000", "--cycles", "full_load=11", "half_load=22",
                        "eccentric=33", "braking=44"]) == rows
    assert seen[-1] == dict(vehicle=FLAGSHIPS[frame.key], fat_class_mpa=100, bolt_preload_n=95000.,
                          spectrum={"full_load": 11, "half_load": 22, "eccentric": 33, "braking": 44})


@pytest.mark.parametrize("args", [["--preload-n", "nan"], ["--preload-n", "0"], ["--fat-class", "80"],
                                 ["--resume", "job"], ["--cycles", "proof=15"], ["--cycles", "full_load=0"],
                                 ["--cycles", "braking=-1"], ["--cycles", "braking=1.5"],
                                 ["--cycles", "full_load=1", "full_load=2"],
                                 ["--cycles", "working_peak=1", "eccentric=2"]])
def test_cli_rejects_invalid_scope_before_compiling(monkeypatch, args):
    monkeypatch.setattr(runner, "compile_flagships", _no_external_call)
    with pytest.raises(SystemExit) as stop:
        runner.main(["--compile-only", *args])
    assert stop.value.code == 2


def test_vendor_neutral_sources_and_generated_artifacts(jobs):
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers

    package = Path(evidence.__file__).parent
    repo_tag = re.sub(r"[vV]\d+.*$", "", evidence.DOCS.parent.name).strip()
    extra = (repo_tag,) if len(repo_tag) >= 2 else ()
    for path in [Path(__file__), *package.glob("*.py"), *package.glob("*.md"), *evidence.SEALED.rglob("*")]:
        if path.is_file():
            assert not find_vendor_markers(path.read_text("utf-8"), extra_forbidden=extra), path.name
    for job in jobs.values():
        assert not find_vendor_markers(job.deck, extra_forbidden=extra)
        assert not find_vendor_markers(job.joint.to_json(), extra_forbidden=extra)
        assert not find_vendor_markers(json.dumps(job.source, ensure_ascii=False), extra_forbidden=extra)


def test_storage_boundaries_and_historical_archive_hashes(tmp_path, monkeypatch):
    for name in ("preflight", "storage", "launch", "check_binary", "archive"):
        monkeypatch.setattr(solver, name, _no_external_call)
    for target in (evidence.SEALED, evidence.SEALED / "subfolder", Path("C:/temp/unsafe"),
                   Path("F:/unsafe"), Path("E:/")):
        with pytest.raises(ValueError):
            evidence.output_location(target)
    assert evidence.output_location(runner.OUTPUT) == runner.OUTPUT
    old = evidence.verify_sealed_archive()
    assert len(old["runs"]) == 3 and len(old["files_sha256"]) == 17
    assert old["engineering_release"] is False and old["reference_screening_only"] is True
    with pytest.raises(ValueError, match="release"):
        evidence._check_release({"reports": [{"engineering_release": True}]})
    stage = tmp_path / "old_checks"
    shutil.copytree(evidence.SEALED, stage)
    assert evidence.verify(stage) == old
    file = stage / evidence.CSV
    file.write_bytes(file.read_bytes() + b"changed\n")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        evidence.verify_sealed_archive(stage)


def test_solver_log_demands_zero_warnings_and_all_nonlinear_substeps():
    err = "RELEASE 18.0\n"
    lines = ["Number of processes requested : 1", "Number of threads per process requested : 2"]
    for step in range(1, 4):
        for substep in range(1, 4):
            lines.append(f"LOAD STEP {step} SUBSTEP {substep} COMPLETED")
    lines += ["NUMBER OF WARNING MESSAGES ENCOUNTERED = 0", "NUMBER OF ERROR MESSAGES ENCOUNTERED = 0",
            "ANSYS RUN COMPLETED"]
    proof = "\n".join(lines)
    assert solver.audit_log(err, proof, 0, steps=3) == {"warning_count": 0, "error_count": 0}
    bad = [(err + "*** WARNING ***", proof, 0), (err, proof, 1), (err, proof + "\n*** ERROR ***", 0),
         (err, proof.replace("LOAD STEP 2 SUBSTEP 2 COMPLETED", ""), 0),
         (err, proof.replace("LOAD STEP 3", "LOAD STEP 2"), 0),
         (err, proof.replace("ANSYS RUN COMPLETED", ""), 0), (err, proof.replace(" = 0", " = 1"), 0)]
    for args in bad:
        with pytest.raises(ValueError):
            solver.audit_log(*args, steps=3)


def test_global_field_replay_and_corruption_checks_with_synthetic_second_field(frame, jobs, monkeypatch):
    from IntelligentDesignEngine.deep_span.m4_submodel import global_frames as gf
    # An in-memory comparator exercises the same CSV and beam cuts. No RST file or evidence bundle.
    sentinel = object()
    def field(obj, index, nn):
        assert obj is sentinel and nn == len(frame.graph["nodes"])
        return (1 + 1e-10) * frame.fields[index]
    monkeypatch.setattr(gf.ac, "_dof", field)
    paired = replace(frame, native_result=sentinel)
    for kind, case in zip(KINDS, ("working_peak", "half_load", "braking"), strict=True):
        job = jobs[kind]
        transfers, source, table = paired.recover(job.joint, case)
        sample = _synthetic_summary(replace(job, transfers=transfers))
        parsed = parse_results_summary(sample, job.joint)
        replay = evidence._check_source(job.joint, source, parsed, table.encode("ascii"))
        assert tuple(replay) == transfers
        bad_cad = deepcopy(source)
        bad_cad["cad_readback"]["max_plane_offset_mm"] = 3
        with pytest.raises(ValueError, match="assembly"):
            evidence._check_source(job.joint, bad_cad, parsed, table.encode("ascii"))
        with pytest.raises(ValueError, match="peak and matched"):
            evidence._check_source(job.joint, dict(source, native_rst_verified=False), parsed, table.encode("ascii"))
        with pytest.raises(ValueError, match="incomplete field"):
            evidence._read_fields(table.replace("False", "True", 1).encode("ascii"), source)
        altered = deepcopy(source)
        altered["states"][0]["native_field_sha256"] = "0" * 64
        with pytest.raises(ValueError, match="displacement data mismatch"):
            evidence._check_source(job.joint, altered, parsed, table.encode("ascii"))
        parsed["steps"][0]["boundary_readback"][geometry_for(job.joint).cuts[0].name]["U"] = (1000., 0., 0.)
        with pytest.raises(ValueError, match="displacement readback"):
            evidence._check_source(job.joint, source, parsed, table.encode("ascii"))


def test_spectrum_reports_replay_per_case_and_reject_changed_curves(frame, jobs):
    from IntelligentDesignEngine.deep_span.m4_submodel.schema import canonical_json
    runs = []
    for job in jobs.values():
        parsed = parse_results_summary(_synthetic_summary(job), job.joint)
        for name, count in (("full_load", 600_000), ("half_load", 1_400_000)):
            options = dict(job.fatigue_options, cycles=count, case_name=name, spectrum_assumption="Test counts")
            report, key, paths = assess_cycle(parsed, job.joint, **options)
            assert report.governing_path == key
            clamp = []
            if job.joint.bolt_count:
                values = [parsed["preload"], *(s["bolt_response"] for s in parsed["steps"])]
                clamp = [dict(v, max_reported_slide_mm=.002, engineering_release=False) for v in values]
            runs.append(dict(joint=job.joint.to_dict(), source=dict(case=name, key=frame.key),
                             parsed=parsed, independent=dict(clamp=clamp),
                             paths=json.loads(canonical_json(paths)), fatigue_options=options))
    data = evidence.aggregate(runs)
    assert len(data) == 3
    for row in data:
        assert row["vehicle"] == FLAGSHIPS[frame.key] and row["governing_path"] == "L_C3W"
        assert row["welded_fatigue"]["damage"] == pytest.approx(1.)
        assert row["path_damage"]["L_C3W"] == max(row["path_damage"].values())
        assert row["dfm_screen_passed"] is True
        assert not row["engineering_release"] and row["reference_screening_only"]
    reports = evidence._reports(data)
    assert len(reports[evidence.CSV].splitlines()) == 4
    assert b"engineering_release=False" in reports[evidence.REPORT]
    assert b"weld access" in reports[evidence.REPORT]
    assert b"Change from preload" in reports[evidence.REPORT] and b"n/N" in reports[evidence.REPORT]
    assert b"600, 1200, 1800, 2400" in reports[evidence.REPORT]
    with pytest.raises(ValueError, match="duplicate"):
        evidence.aggregate(runs + [runs[0]])
    runs[-1]["fatigue_options"]["fat_class_mpa"] = 100
    with pytest.raises(ValueError, match="curve"):
        evidence.aggregate(runs)


@pytest.mark.parametrize("kind", KINDS)
def test_delivery_adapter_accepts_report_structure_without_promotion(frame, jobs, kind):
    from IntelligentDesignEngine.deep_span.l4_delivery.adapters import build_delivery_bundle_from_upstream
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import MemberSpec
    job = jobs[kind]
    src = job.source
    spec = frame.record["spec"]
    a = src["states"][0]["end_fields"][0]
    report = parse_results_summary_and_assess(_synthetic_summary(job), job.joint)
    member = MemberSpec(member_id=a["part"], zone=a["kind"].split()[0] + "_truss",
                      kind=a["kind"], material=job.joint.chords[0].material, section_type=a["section"][0],
                      section_dims_mm=tuple(a["section"][1:4]), start_mm=tuple(a["ends_global_mm"][0]),
                      end_mm=tuple(a["ends_global_mm"][1]))
    bridge = spec["bridge"]
    bundle = build_delivery_bundle_from_upstream(
        submodel_report=report.to_dict(), members=[member], span_mm=bridge["span"],
        rail_positions_mm=tuple(spec["rails"]["positions"]), bridge_bottom_width_mm=bridge["bottom"],
        bridge_height_mm=bridge["height"], geometry_sha256=src["nodes_sha256"],
        physics_sha256=src["physics_sha256"], evidence_sha256=src["origin_sha256"],
        operating_load_kn=spec["operating_load_kn"], rated_capacity_kn=spec["rated_capacity_kn"],
        wind_work_pa=bridge["work_pa"], wind_park_pa=bridge["park_pa"], slope_pct=bridge["slope"])
    assert bundle.design_id == job.joint.design_id
    assert bundle.structural_graph_sha256 == job.joint.structural_graph_sha256
    assert bundle.local_submodel_summary["report_sha256"] == report.report_sha256
    assert bundle.local_submodel_summary["joint_kind"] == kind
    assert bundle.vendor_neutral and bundle.engineering_release is False


# 10. Independent shell and mixed-element checks with in-memory arrays.


def _check_free_edges(m):
    """A face-only match could conceal hanging nodes or a disconnected bearing edge."""
    a = m.connectivity.ravel()
    b = np.roll(m.connectivity, -1, axis=1).ravel()
    pairs = np.sort(np.column_stack((a, b)), axis=1)
    edges, idx, counts = np.unique(pairs, axis=0, return_index=True, return_counts=True)
    open_edge = counts == 1
    for nodes in m.cut_nodes.values():
        open_edge &= ~np.isin(edges, nodes).all(axis=1)
    owners = idx[open_edge] // 4
    xyz = m.nodes[edges[open_edge]]
    for face, spans in m.faces.items():
        test = np.logical_or.reduce([(owners >= s.start) & (owners < s.stop) for s in spans])
        if not test.any():
            continue
        line = xyz[test]
        if face == "LEG_WELD":
            assert np.allclose(abs(line[:, :, 2]), m.hz_leg)
        elif face.startswith("RIB_"):
            # A triangular rib has one free diagonal from the heel to the tip.
            side = -1 if face[4] == "L" else 1
            chord = m.spec.chords[0 if side < 0 else 1]
            rib_side = -1 if face.endswith("B") else 1
            plate = next(q for q in m.spec.plates if q.kind == "bolted splice flange" and q.side == side)
            rib = next(r for r in m.spec.ribs if r.parent == plate.part and r.side == rib_side)
            heel = (m.anchor * side, rib.vertices_mm[2][1], 0)
            axis = np.subtract(*chord.axis_mm[::-1])
            slope = axis[1] / axis[0]
            x = rib.vertices_mm[1][0]
            half = (chord.section_mm[0] - chord.section_mm[2]) / 2
            tip = (x, x * slope + rib_side * half * math.hypot(1, slope), 0)
            assert np.max(abs(np.cross(line - heel, np.subtract(tip, heel)))) < 1e-4
        elif face.startswith("W_"):
            center = m.bolts[int(face[-1]) - 1]
            radius = np.linalg.norm(line[:, :, 1:] - center, axis=2)
            assert np.allclose(radius, m.spec.bore_diameter_mm / 2, atol=1e-6, rtol=0)
        elif face.startswith("FL_"):
            h, w, _ = m.spec.branch_section_mm
            assert np.all(np.isclose(abs(line[:, :, 1]), h / 2).all(1) |
                          np.isclose(abs(line[:, :, 2]), w / 2).all(1))
        else:
            pytest.fail(f"unjoined interior edge on {face} at {line[0]}")


def test_v180_shell_corner_euler_records_and_mixed_stress_recovery():
    """Check all four local frames and the BOT/TOP/MID order for KEYOPT(8)=2."""
    model = SimpleNamespace(element_count=2, bolts=True)
    enum = np.array([7, 2, 1, 6])
    data = np.zeros((3, 4, 6))
    data[0, :, 0] = 10.
    data[1, :, 0] = -75.
    data[2, :, 0] = 999.
    angles = np.array([0, 0, 0, 90, 0, 0, 0, 0, 90, 45, 0, 0, 0.])
    rows = {"ENS": [None, data.ravel(), data.ravel(), [1000.]], "EUL": [None, None, angles, None]}
    native = SimpleNamespace(element_solution_data=lambda n, k: (enum, rows[k], []))
    fields = dict(rst_audit._tensors(native, 0, model))
    assert set(fields) == {"TOP", "BOT"}
    top = fields["TOP"]
    assert top[0, :, 0, 0] == pytest.approx([-75, 0, 0, -37.5], abs=1e-12)
    assert top[0, :, 1, 1] == pytest.approx([0, -75, 0, -37.5], abs=1e-12)
    assert top[0, :, 2, 2] == pytest.approx([0, 0, -75, 0], abs=1e-12)
    assert top[0, 3, 0, 1] == pytest.approx(-37.5, abs=1e-12)
    assert np.allclose(top[1, :, 0, 0], -75.)
    assert np.allclose(rst_audit._invariants(fields["BOT"])[1], 10.)
    for wrong in ([0, 0, 0], [0] * 12, [0] * 12 + [1], [math.nan] * 13):
        rows["EUL"][2] = wrong
        with pytest.raises(ValueError, match="EUL|rotation"):
            list(rst_audit._tensors(native, 0, model))
    rows["ENS"][1] = None
    with pytest.raises(ValueError):
        list(rst_audit._tensors(native, 0, model))


def _mixed_mesh(model):
    # A shuffled mesh with deliberate high IDs for pilots, duplicated centre
    # nodes and control nodes. Element slot offsets mirror the v180 RST layout.
    pts = model.nodes.tolist()
    shells = np.zeros((model.element_count, 14), dtype=np.int64)
    shells[:, 10:14] = model.connectivity + 1
    shells[:, 8] = 1 + np.arange(model.element_count)
    for (_, s), sl in model.groups.items():
        shells[sl, 3] = model.sections.index(s) + 1
    rows = list(shells)
    types = [181] * model.element_count
    def add(etype, nodes, real=0, section=0):
        row = np.zeros(14, dtype=np.int64)
        row[2], row[3], row[8] = real, section, len(rows) + 1
        row[10:10 + len(nodes)] = nodes
        rows.append(row)
        types.append(etype)
    t = model.spec.flange_thickness_mm
    for i, (y, z) in enumerate(model.bolts, 1):
        head = len(pts) + 1
        a, b, nut, control = range(head + 1, head + 5)
        pts.extend([[x, y, z] for x in [-t, 0, 0, t, 0]])
        add(188, [head, a], section=90)
        add(188, [b, nut], section=90)
        add(179, [a, b, control], section=100 + i)
        for side, pilot, real in (("L", head, 10 + i), ("R", nut, 20 + i)):
            add(170, [pilot], real=real)
            for q in model.face_elements(f"W_{side}{i}"):
                add(174, model.connectivity[q] + 1, real=real)
    for side, kind in (("L", 170), ("R", 174)):
        for name in model.faces:
            if name == f"FL_{side}" or name.startswith(f"W_{side}"):
                for q in model.face_elements(name):
                    add(kind, model.connectivity[q, ::-1] + 1, real=1)
    e = np.array(rows)[::-1]
    return SimpleNamespace(nodes=np.array(pts)[::-1], nnum=np.arange(len(pts), 0, -1),
                           enum=e[:, 8], section=e[:, 3], elem=e, etype=np.array(types)[::-1])


def test_mixed_mesh_rejects_reversed_pair_missing_washer_or_shared_control(jobs):
    m = geometry_for(jobs[SPLICE].joint)
    mesh = _mixed_mesh(m)
    assert rst_audit.shell_inventory(mesh, m)["outward_quads"] == m.element_count
    bolts = rst_audit.bolt_inventory(mesh, m)
    assert len(bolts["pretension_nodes"]) == 4 and bolts["washer_surfaces"] == 8
    mesh.elem[0, 10:14] = mesh.elem[0, 10:14][::-1]
    with pytest.raises(ValueError, match="outward"):
        rst_audit.bolt_inventory(mesh, m)
    mesh.elem[0, 10:14] = mesh.elem[0, 10:14][::-1]
    j = np.flatnonzero((mesh.etype == 174) & (mesh.elem[:, 2] == 11))[0]
    mesh.elem[j, 2] = 12
    with pytest.raises(ValueError, match="annulus"):
        rst_audit.bolt_inventory(mesh, m)
    mesh.elem[j, 2] = 11
    a, b, *_ = np.flatnonzero(mesh.etype == 179)
    mesh.elem[b, 12] = mesh.elem[a, 12]
    with pytest.raises(ValueError, match="control"):
        rst_audit.bolt_inventory(mesh, m)
    mesh.elem[-1, 10:14] = mesh.elem[-1, 10:14][::-1]
    with pytest.raises(ValueError, match="winding"):
        rst_audit.shell_inventory(mesh, m)


def test_nonlinear_reactions_use_deformed_lever_arm_and_exclude_control_dof():
    result = SimpleNamespace()
    result.mesh = SimpleNamespace(elem=[[0] * 12 + [3]], etype=[179])
    result.nodal_solution = lambda n: (np.array([3, 2, 1]), np.array([[0] * 6, [0] * 6, [0, 2, 0, 0, 0, 0]]))
    result.result_dof = lambda n: ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")
    numbers = np.r_[np.repeat([1, 2], 6), 3]
    dofs = np.r_[np.tile(np.arange(1, 7), 2), 1]
    loads = np.array([100., 0., 0., 0., 0., -5., -100., 0., 0., 0., 0., 5., 1000.])
    result.nodal_reaction_forces = lambda n: (loads, numbers, dofs)
    m = SimpleNamespace(bolts=True, nodes=np.array([[-1., 3., 0.], [1., 3., 0.]]),
                      cut_nodes={"left": np.array([0]), "right": np.array([1])})
    u = rst_audit.shell_field(result, 0, m)
    reactions = rst_audit._reactions(result, 0, m, u)
    assert reactions["left"]["moment_nmm"] == [0., 0., -305.]
    assert reactions["right"]["moment_nmm"] == [0., 0., 305.]
    numbers[-1] = 4
    with pytest.raises(ValueError, match="restraint"):
        rst_audit._reactions(result, 0, m, u)


def test_contact_readback_filters_washer_mpcs_and_uses_the_same_corner_for_slip(jobs):
    job = jobs[SPLICE]
    model = geometry_for(job.joint)
    parsed = parse_results_summary(_synthetic_summary(job), job.joint)
    mesh = _mixed_mesh(model)
    pair = (mesh.etype == 174) & (mesh.elem[:, 2] == 1)
    washer = (mesh.etype == 174) & ~pair
    emn = np.zeros((len(mesh.enum), 24))
    ems = np.zeros((len(mesh.enum), 4))
    # A high dummy pressure on the washer surfaces must never enter the flange result.
    ems[washer] = 900.
    ems[pair, 2] = 83.
    emn[pair, 9] = .0001
    emn[pair, 17] = .003
    emn[pair, 21] = .004
    emn[pair, 16] = .004
    native = SimpleNamespace(mesh=mesh, element_solution_data=lambda n, k: (mesh.enum, ems if k == "EMS" else emn, []))
    responses = []
    xyz = dict(zip(mesh.nnum, mesh.nodes))
    for n in range(3):
        emn[pair, 10] = -.05 if n else 0.
        for i in np.flatnonzero(mesh.etype == 188):
            key = tuple(xyz[mesh.elem[i, 10]][1:])
            ems[i, 0] = job.joint.bolt_preload_n + (600 * (model.bolts.index(key) + 1) if n else 0)
        row = rst_audit.clamp_readback(native, n, model)
        assert row["max_pressure_mpa"] == 83
        assert row["max_penetration_mm"] == .0001
        assert row["max_reported_slide_mm"] == pytest.approx(.005)
        assert row["max_reported_gap_mm"] == (.05 if n else 0.)
        responses.append(row)
    rst_audit.compare_clamp(responses, parsed)
    with pytest.raises(ValueError, match="missing preload"):
        rst_audit.compare_clamp(responses[1:], parsed)
    responses[2]["axial_n"][0] += 1.
    with pytest.raises(ValueError, match="axial_n"):
        rst_audit.compare_clamp(responses, parsed)
    ems[pair, 2] = math.nan
    with pytest.raises(ValueError, match="nonfinite"):
        rst_audit.clamp_readback(native, 1, model)


def test_critical_output_only_reports_actual_clamp_increment(jobs):
    job = jobs[SPLICE]
    text = _changed_record(_synthetic_summary(job), "PRE_AXIAL_1_N", "109900")
    parsed = parse_results_summary(text, job.joint)
    assert parsed["bolt_response"]["axial_change_from_target_n"][0] == 600
    assert parsed["bolt_response"]["axial_change_from_preload_n"][0] == 700


def test_public_compile_entry_defaults_to_only_one_paired_cycle(frame, monkeypatch):
    from IntelligentDesignEngine.deep_span import m4_submodel
    def stock(key, **kw):
        assert key == frame.key and kw == dict(bolt_preload_n=110_000.)
        return frame
    monkeypatch.setattr(runner, "prepare_flagship", stock)
    monkeypatch.setattr(solver, "launch", _no_external_call)
    compiled = m4_submodel.compile_flagships(FLAGSHIPS[frame.key])
    assert len(compiled) == 3
    assert {job.joint.joint_kind for job in compiled} == set(KINDS)
    assert all(job.fatigue_options["cycles"] == 1 and "No measured" in job.fatigue_options["spectrum_assumption"]
               and job.source["case"] == "working_peak" and not job.engineering_release for job in compiled)


@pytest.mark.parametrize(("key", "station_count", "heights"), [
    ("fish", 5, {240., 250., 290.}), ("custom", 4, {240., 310., 320.}),
])
def test_all_internal_lower_splices_meet_quad_shape_and_conformity_checks(key, station_count, heights):
    from contextlib import nullcontext

    from IntelligentDesignEngine.deep_span.l4_physics.custom_envelope import stock_custom_profile
    from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import fabricate
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_physics import profile

    spec, env = profile(key)
    with stock_custom_profile(env) if env else nullcontext():
        parts = fabricate(spec)[1]["parts"]
    stations = sorted({p["flange_station_mm"] for p in parts if p["kind"] == "bolted splice flange"
                     and p["cap_level"] == "lower" and not p["tower_interface"]})
    assert len(stations) == station_count
    seen = set()
    for station in stations:
        joint = extract_innovative_joints(spec, parts=parts, splice_x_mm=station)[-1]
        assert joint.joint_kind == SPLICE and joint.joint_origin_global_mm[0] == station
        assert joint.flange_thickness_mm in (20., 25.)
        m = ShellGeometry(joint)
        seen.add(joint.branch_section_mm[0])
        assert m.max_edge_ratio < 12 and m.max_aspect_ratio < 12
        assert m.max_corner_angle_deg < 155 and m.max_parallel_deviation_deg < 70
        assert m.max_jacobian_ratio < 10
        _check_free_edges(m)
    assert seen == heights


def test_replay_contract_on_temporary_splice_fixture(tmp_path, monkeypatch, frame, jobs):
    """Validate the parser-to-report contract in pytest scratch, with no native run or publication."""
    from IntelligentDesignEngine.deep_span.m4_submodel import global_frames as gf

    for name in ("launch", "storage", "archive", "preflight", "check_binary"):
        monkeypatch.setattr(solver, name, _no_external_call)
    job = jobs[SPLICE]
    m = geometry_for(job.joint)
    monkeypatch.setattr(gf.ac, "_dof", lambda obj, index, n: frame.fields[index].copy())
    _, source, table = replace(frame, native_result=object()).recover(job.joint)
    raw = _synthetic_summary(job)
    parsed = parse_results_summary(raw, job.joint)
    sets = _synthetic_independent_sets(parsed)
    clamp = [dict(s, max_reported_slide_mm=.02, engineering_release=False)
           for s in (parsed["preload"], *(r["bolt_response"] for r in parsed["steps"]))]
    # Synthetic identity only. There is deliberately no RST, launch record or sealed bundle on disk.
    fingerprint = solver.sha(b"offline fixture")
    binary = dict(sets=3, rst_sha256=fingerprint, rst_bytes=1, outward_quads=m.element_count,
                max_cut_du_mm=0., max_cut_drot_rad=0., min_edge_mm=m.min_edge_mm,
                max_edge_mm=5., max_edge_ratio=m.max_edge_ratio, bolt_groups=4,
                washer_surfaces=8, pretension_nodes=[1, 2, 3, 4], engineering_release=False)
    independent = dict(sets=sets, rst_sha256=fingerprint, clamp=clamp, differences=rst_audit.compare(sets, parsed))
    test_dir = tmp_path / "fixture_only"
    here = test_dir / job.job
    here.mkdir(parents=True)
    err = b"RELEASE 18.0\n"
    text = raw.encode("ascii")
    macro = job.deck.encode("ascii")
    (here / f"{job.job}.mac").write_bytes(macro.replace(b"\n", b"\r\n"))
    (here / f"{job.job}.err").write_bytes(err)
    (here / "results_summary.txt").write_bytes(text)
    (here / evidence.FIELDS).write_bytes(table.encode("ascii"))
    proof = ("Number of processes requested : 1\nNumber of threads per process requested : 2\n"
           + "".join(f"LOAD STEP {step} SUBSTEP 1 COMPLETED\n" for step in (1, 2, 3))
           + "NUMBER OF WARNING MESSAGES ENCOUNTERED = 0\nNUMBER OF ERROR MESSAGES ENCOUNTERED = 0\n"
           + "ANSYS RUN COMPLETED\n")
    (here / "solver_proof.txt").write_bytes(proof.encode("ascii"))
    command = solver.command(job.folder, job.job)
    launch = dict(command_sha256=canonical_sha256(command), command=[solver.EXE.name, *command[1:]],
                exe_sha256=fingerprint, wall_time_s=1., scratch={k: str(solver.TMP) for k in solver.SCRATCH_KEYS},
                input_sha256=solver.sha(macro), err_sha256=solver.sha(err), summary_sha256=solver.sha(text),
                workdir=str(job.folder), exit_code=0, error_count=0, warning_count=0, engineering_release=False)
    receipt = dict(case_registered=0, case_archived=0, case_unconfirmed=0, case_pending=0, previously_linked=[],
                 pending=0, errors=[])
    record = dict(job=job.job, joint=job.joint.to_dict(), launch=launch, source=source, binary=binary,
                independent=independent, fatigue_options=job.fatigue_options, archive=dict(receipt=receipt, files=[]),
                fixture_only=True, engineering_release=False)
    replay = evidence._check_artifacts(test_dir, record)
    assert replay["assessment"]["governing_path"] == "L_C3W"
    assert replay["assessment"]["welded_fatigue"]["damage"] == pytest.approx(1 / 2_000_000)
    assert replay["lint"]["passed"] is True
    assert not (test_dir / evidence.BUNDLE).exists()
    binary["rst_bytes"] = 20 * 1024**2
    with pytest.raises(ValueError, match="archive readback"):
        evidence._check_artifacts(test_dir, record)
    # Restoring a queued job must distinguish already linked files from new registrations.
    name = job.job + ".rst"
    receipt["previously_linked"] = [name]
    record["archive"]["files"] = [dict(file=name, slot="fixture", bytes=binary["rst_bytes"],
                                     sha256=fingerprint, original_path=str(job.folder / name),
                                     archive_path="fixture.rst", readback=True)]
    assert evidence._check_artifacts(test_dir, record) == replay
    receipt["previously_linked"] = []
    with pytest.raises(ValueError, match="archive readback"):
        evidence._check_artifacts(test_dir, record)
    (here / f"{job.job}.mac").write_bytes(macro + b"! changed\n")
    with pytest.raises(ValueError, match="SHA-256"):
        evidence._check_artifacts(test_dir, record)


def test_cad_endpoint_and_stack_mismatch_detection(frame, jobs):
    from IntelligentDesignEngine.deep_span.m4_submodel import global_frames as gf, r2_readback

    joint = jobs[SPLICE].joint
    path = gf.active_docs(joint.design_id) / f"{joint.design_id}_mates_gaps.json"
    mates = json.loads(path.read_bytes())
    seat = next(s for s in mates["splices"]["scene"] if s["x_mm"] == joint.joint_origin_global_mm[0])
    seat["sides"][0]["seats"].pop(joint.bolt_parts[0])
    with pytest.raises(ValueError, match="stack"):
        r2_readback._seats(joint, mates)
    stay = jobs[STAY].joint
    end = mates["gap"]["r1_end_planes"]["ends"][stay.stays[1].part][0]
    end["point_mm"][1] += 5.
    with pytest.raises(ValueError, match="plane"):
        r2_readback._end_planes(stay, stay.stays, mates)
