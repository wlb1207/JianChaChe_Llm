"""V5.2 Track 3. Offline only. No UI, solver process or external archive."""
from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
import importlib.util
import json
import math
from pathlib import Path
import re

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.l4_physics.dfm_logistics import choose_splice_stations
from IntelligentDesignEngine.deep_span.v5_unified import deformed_obstacle as dc, mechanics_audit as ma
from IntelligentDesignEngine.deep_span.v5_unified.obstacle_reconfig import ObstacleBox3D

HYGIENE = ma.DOCS / "v52_repro_hygiene"
SPEC = importlib.util.spec_from_file_location("v52_lf", HYGIENE / "verify_sha256_lf.py")
lf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lf)
BOX = ObstacleBox3D("x", "right_tower_under", 80., 90., -5., 5., -5., 5.)


def _check_false(value):
    if isinstance(value, dict):
        if "engineering_release" in value:
            assert value["engineering_release"] is False
        for v in value.values():
            _check_false(v)
    if isinstance(value, (list, tuple)):
        for v in value:
            _check_false(v)


def _part(part_id="p", x=0., **kwargs):
    p = dict(id=part_id, group="01_vehicle", material="Q355B", kind="test",
             shape=("block", [x, -1., -1.], [10., 2., 2.]))
    p.update(kwargs)
    return p


def _sample(parts, xyz, field, box=BOX, beams=()):
    model = dict(nodes=np.asarray(xyz, float), supports=[1], beams=beams)
    return dc._envelope(parts, model, np.asarray(field, float),
                        [f"case-{i}" for i in range(len(field))], [box])[0]


def test_signed_projection_and_threshold_uses_same_case_xyz():
    u = np.zeros((3, 1, 6))
    u[:, 0, :3] = [[-11., 0., 0.], [10., 0., 0.], [0., 0., 200.]]
    row = _sample([_part()], [[0., 0., 0.]], u)
    assert row["static_clearance_mm"] == 70.
    assert row["loaded_clearance_mm"] == 60.
    assert row["margin_to_60_mm"] == 0. and row["passed"]
    assert row["worst_case_id"] == "case-1"
    assert row["max_deflection_toward_obstacle_mm"] == 10.
    u[1, 0, 0] += .1
    row = _sample([_part()], [[0., 0., 0.]], u)
    assert not row["passed"] and row["margin_to_60_mm"] == pytest.approx(-.1)


def test_rotation_support_arm_and_station_control_change():
    parts = [_part("near"), _part("far", -20.)]
    u = np.zeros((2, 2, 6))
    u[0, 0, 5] = .5
    u[1, 1, 0] = 32.
    row = _sample(parts, [[5., 0., 0.], [-15., 0., 0.]], u)
    assert row["static_nearest"]["nearest_part_id"] == "near"
    assert row["controlling_part_id"] == "far"
    assert row["controlling_static_clearance_mm"] == 90.
    assert row["loaded_clearance_mm"] == 58.
    assert row["worst_case_id"] == "case-1" and not row["passed"]
    rotated = _sample(parts[:1], [[5., 0., 0.]], u[:, :1])
    assert rotated["max_deflection_toward_obstacle_mm"] == pytest.approx(.5)


def test_contact_and_fixed_rail_cannot_hide_a_hazard():
    u = np.full((1, 1, 6), 20.)
    parts = [_part("fixed", rail_fixed=True), _part("ref", 75., ref_only=True)]
    row = _sample(parts, [[0., 0., 0.]], u)
    assert row["loaded_clearance_mm"] == 70. and row["max_deflection_toward_obstacle_mm"] == 0.
    contact = _sample([_part(x=70.)], [[0., 0., 0.]], u)
    assert contact["static_contact"] and contact["loaded_clearance_mm"] == 0.
    assert not contact["passed"]


@pytest.mark.parametrize("z", [-30., 30.])
def test_finite_round_stock_and_travel_axis(z):
    box = ObstacleBox3D("rim", "midspan_soffit", 30., 40., 40., 50., z-1, z+1)
    u = np.zeros((2, 1, 6))
    u[1, 0, 2] = math.copysign(10., z)
    row = _sample([_part(shape=("round", [0., 0., -2.], [0., 0., 4.], 5.))], [[0., 0., 0.]], u, box)
    assert row["static_clearance_mm"] == pytest.approx(math.hypot(45., 27.))
    assert row["witness_clearance_mm"] == pytest.approx(math.hypot(45., 17.), abs=1.e-6)
    assert row["worst_case_id"] == "case-1"
    assert row["loaded_clearance_mm"] <= row["witness_clearance_mm"]


def test_miter_uses_shop_end_and_middle_fe_station():
    p = _part(shape=("prism", [[0., 0., 0.], [0., 1., 0.], [0., 1., 2.], [0., 0., 2.]], [10., 0., 0.], []),
              end_planes=[([1., 0., 0.], [-1., 0., 0.]), ([8., 0., 0.], [1., -1., 0.])])
    xyz = [[-1., .5, 1.], [5., .5, 1.], [12., .5, 1.]]
    beams = [dict(part="p", i=1, j=2), dict(part="p", i=2, j=3)]
    u = np.zeros((2, 3, 6))
    u[1, 1, 0] = 15.
    r = _sample([p], xyz, u, beams=beams)
    assert r["static_clearance_mm"] == pytest.approx(71.)
    assert r["max_deflection_toward_obstacle_mm"] == pytest.approx(15.)
    assert r["loaded_clearance_mm"] == pytest.approx(56.)
    assert r["witness_clearance_mm"] == pytest.approx(60.)


def test_bound_replay_and_untrusted_or_partial_fields():
    c = ma.load_design("V5-N05")
    row = dict(c.metrics, level3_graph=asdict(c.graph), case_id=c.case_id)
    result = dc._evaluate_prepared(c.graph, c.boxes, c.data, row, ["0/D"])
    assert result["states"] == 1 and result["design_static_states"] == 132
    assert not result["all_static_design_cases_covered"]
    assert result["case_id"] != result["design_id"]
    zeros = np.zeros((len(c.data[3]["nodes"]), 6))
    supplied = dc._evaluate_prepared(c.graph, c.boxes, c.data, row, {"0/D": zeros})
    assert not supplied["all_static_design_cases_covered"]
    assert supplied["per_obstacle"][0]["loaded_clearance_mm"] == pytest.approx(130.)
    for invalid in ({"a": zeros[:-1]}, {"a": zeros + np.nan}, [], ["not-a-state"], ["0/D", "0/D"]):
        with pytest.raises(ValueError):
            dc._field(c.graph, c.data, row, invalid)
    for key in ("structural_graph_sha256", "analysis_input_sha256", "physics_sha256", "states"):
        with pytest.raises(ValueError, match="foreign"):
            dc._field(c.graph, c.data, dict(row, **{key: None}), None)


def test_public_handoff_api_and_n05_case_alias():
    book = ma._read(ma.SELECTION)
    c = next(r for r in book["candidates"] if r["case_id"] == "V5-N05")
    graph = ma.negotiation.restore_level3_graph(c["level3_graph"])
    boxes = tuple(ObstacleBox3D(**r) for r in c["obstacles"])
    result = dc.evaluate_loaded_3d_obstacles(graph, boxes, physics_row=c)
    assert result["states"] == 132 and result["case_id"] == "V5-N05"
    first, second = result["per_obstacle"]
    assert first["signed_peak_mm"] < 0. and first["max_deflection_toward_obstacle_mm"] == 0.
    assert first["loaded_clearance_mm"] == pytest.approx(130.)
    assert second["static_nearest"]["nearest_part_id"] == "P02169"
    assert second["controlling_part_id"] == "P02146"
    assert second["loaded_clearance_mm"] == pytest.approx(127.83856034, abs=1.e-5)


@pytest.fixture(scope="module")
def report():
    return ma.offline_preflight()


@pytest.mark.parametrize("case,states,nboxes", [
    ("V5-B12", 216, 1), ("V5-N05", 132, 2), ("V5-B08", 216, 0), ("V5-B07", 216, 1)])
def test_real_clearances(report, case, states, nboxes):
    audit = report["clearance"][case]
    assert audit["all_static_design_cases_covered"] and not audit["dynamic_travel_sweep_covered"]
    assert audit["design_static_states"] == audit["states"] == len(set(audit["case_ids"])) == states
    assert audit["case_id"] == case and len(audit["per_obstacle"]) == nboxes
    if nboxes == 0:
        assert audit["min_loaded_clearance_mm"] is audit["all_clear"] is None
        assert not audit["evaluated"] and max(audit["max_abs_translation_mm"]) > 100
        return
    assert audit["all_clear"]
    for r in audit["per_obstacle"]:
        assert r["worst_case_id"] in audit["case_ids"]
        assert r["static_clearance_mm"] >= r["loaded_clearance_mm"] >= 60.
        assert r["loaded_clearance_mm"] <= r["witness_clearance_mm"] + 1.e-6
        assert math.dist(r["loaded_member_point_mm"], r["loaded_obstacle_point_mm"]) == pytest.approx(
            r["witness_clearance_mm"], abs=1.e-6)
        assert r["controlling_static_clearance_mm"] - r["max_deflection_toward_obstacle_mm"] == pytest.approx(
            r["loaded_clearance_mm"], abs=1.e-6)
        assert r["margin_mm"] == pytest.approx(r["loaded_clearance_mm"] - 60.)
        if case in ("V5-B12", "V5-B07"):
            assert r["static_clearance_mm"] == pytest.approx(200.)
            assert r["controlling_part_kind"] == "tower post"
            assert 0. < r["max_deflection_toward_obstacle_mm"] < 40.


def test_evolution_arm_and_offline_ir(report):
    fish, mixed = report["non_uniform"]
    assert fish["framing_mode"] == "fish_belly" and fish["obstacles"] == []
    assert mixed["framing_mode"] == "uniform" and mixed["web_topology"] == ["warren", "x_brace", "warren"]
    assert mixed["obstacles"][0]["zone"] == "right_tower_under"
    for row, trial, digest in (
            (fish, 47, "bdcceb95a404b7f133f158fc5c7f481dd6df8c1e3894ce6a1ec50dd1926e8bae"),
            (mixed, 41, "ba8229d473ba2da71865b18ccda23a764285f4166c4d2bd017f94e03d926dbd9")):
        p = row["provenance"]
        assert p["arm"] == "V5_OnlineCausal_DualLoop" and p["selected_slot"] == 4
        assert p["trial_index_zero_based"] == trial and [e["slot"] for e in p["lineage"]] == [1, 2, 3, 4]
        assert ma.seal(row["level3_graph"]) == row["structural_graph_sha256"] == digest
        assert row["sw_ir"]["errors"] == [] and row["sw_ir"]["instances"] > 2000
        assert row["loads"]["static"] == row["loads"]["buckling"] == 216
        assert row["solve_statements"] == 652 and row["units"] == "mm-N-MPa-tonne-s"
        assert not row["executed"] and not row["native_cad_verified"] and not row["native_occt_verified"]


def test_buckling_controlled_decks(report):
    for row, n, seat, expected in zip(report["buckling"], (216, 132), (5000, 7500),
                                      (-3.96485311, -6.40315144), strict=True):
        assert row["archived_signed_error_pct"] == pytest.approx(expected)
        assert row["decomposition"] is None
        jobs = {j["variant"]: j for j in row["jobs"]}
        assert set(jobs) == set(ma.VARIANTS)
        assert jobs["B"]["matches_archived_core"] and len({j["apdl_sha256"] for j in jobs.values()}) == 6
        for name, job in jobs.items():
            assert job["loads"]["static"] == job["loads"]["buckling"] == n
            assert job["loads"]["blocks"] == 2*n+2 and job["loads"]["max_nodal_abs_n_or_nmm"] <= 1.01e-9
            assert job["segment_n_mm"] == seat * job["seat_segments"]
            assert job["beam188_keyopt_3"] == (0 if name == "linear" else 2)
            assert job["lambda_cr"] is None and not job["executed"]
    assert report["calibration"]["rounded_down_factor"] == .935


def test_mass_only_equipment_cannot_become_a_beam_or_supply_an_mp_card():
    model = dict(grades=["EPDM", "Q355B"], beams=[dict(mat=2, grade="Q355B")])
    prep = b"MP,EX,2,206000.0\nMP,PRXY,2,0.28\nMP,DENS,2,7.85E-09\nMAT,2\n"
    ma._check_frame_materials(model, prep, .28)
    for bad in (prep.replace(b"MAT,2", b"MAT,1"), prep + b"MP,EX,1,206000\n",
                prep + b"MP,DENS,2,7.85E-09\n", prep.replace(b"E-09", b"E-06")):
        with pytest.raises(ValueError):
            ma._check_frame_materials(model, bad, .28)
    with pytest.raises(ValueError, match="nonstructural"):
        ma._check_frame_materials(dict(model, beams=[dict(mat=1, grade="EPDM")]),
                                  prep.replace(b"MAT,2", b"MAT,1"), .28)


def test_poisson_pair_and_guarded_material_conversion():
    source = b"MP,EX,2,206000.0\nMP,PRXY,2,0.28\nMP,DENS,2,7.85E-09\n"
    assert ma._steel(source, .28) == source
    assert ma._steel(source, .30) == source.replace(b"0.28", b"0.30")
    with pytest.raises(ValueError):
        ma._steel(source.replace(b"206000", b"206"), .30)
    with pytest.raises(ValueError):
        ma._steel(source.replace(b"0.28", b"0.31"), .28)


def test_synthetic_path_closes_and_exposes_interaction():
    values = dict(A=8., B=7.8, A_direct=8.2, B_direct=8.1, linear=9., shear=8.5)
    result = ma.decompose_buckling(10., values)
    assert result["total_pct"] == pytest.approx(-22.)
    assert result["percentage_points"]["poisson"] == pytest.approx(-2.)
    assert result["interaction_pp"] == pytest.approx(-1.)
    assert sum(result["percentage_points"].values()) == pytest.approx(result["total_pct"])
    for bad in (dict(values, B=np.nan), dict(values, linear=0.), {}):
        with pytest.raises(ValueError):
            ma.decompose_buckling(10., bad)


def test_historical_stations_and_one_factor_sensitivity(report):
    jobs = report["m1"]["jobs"]
    assert len(jobs) == 10
    nominal = [j for j in jobs if j["station_id"] in ma.HISTORICAL]
    assert {(j["station_id"], j["scenario"]) for j in nominal} == {
        (s, k) for s in ma.HISTORICAL for k in ma.SCENARIOS}
    for row in jobs:
        assert row["NLGEOM"] == "ON" and row["steel_nu"] == row["contact_mu"] == .3
        assert row["load_steps"] == 3 and row["deck_checks"]["status"] == "PASS"
        assert not row["executed"] and not row["provenance"]["native_rst_opened"]
    for row in nominal:
        prov = row["provenance"]
        assert prov["historical_transfer_reproduced"] is not (
            row["station_id"] == "P01083" and row["scenario"] == "proof105")
        assert prov["tare_set"] == 180 and prov["load_set"] == (187 if row["scenario"] == "working" else 216)
    series = {j["variant"]: j for j in jobs if j["station_id"] == "P01047"}
    assert len(series) == 4
    assert len({j["deck_checks"]["step_sha256"] for j in series.values()}) == 1
    assert len({j["provenance"]["transfer_sha256"] for j in series.values()}) == 1
    assert len({j["deck_checks"]["contact_sha256"] for j in jobs}) == 1
    assert series["base"]["preload_n"] == series["fine"]["preload_n"] == 155000.
    assert series["minus10"]["preload_n"] == 139500. and series["plus10"]["preload_n"] == 170500.
    assert series["fine"]["mesh_size_mm"] * 1.5 == pytest.approx(series["base"]["mesh_size_mm"])
    assert series["fine"]["shell_elements"] > 1.5 * series["base"]["shell_elements"]


def test_archived_preload_concentration():
    rows = ma.archived_moment_diagnostics()
    assert len(rows["steps"]) == 42 and rows["preload_jobs"] == 14
    assert rows["preload_exceedances"] == 10 and rows["load_or_tare_exceedances"] == 0
    assert rows["worst_preload_job"] == "v5_p01047_proof105"
    assert rows["max_abs_preload_residual_nmm"] == pytest.approx(5.3652433157)
    assert rows["max_preload_ratio"] == pytest.approx(.001137976669)
    assert rows["max_preload_arm_effect_nmm"] < 1.e-6
    assert max(r["peak_cut_arm_effect_nmm"] for r in rows["steps"] if r["step"] == 2) > 1.


def test_moment_exports_reject_reordered_cut_and_preserve_sign(tmp_path):
    full, fixed = [], []
    for step in (1, 2, 3):
        for side, scale in enumerate((.01, 1., -.99)):
            force = [scale*20., 0, 0]
            original = [0, scale*200., 0]
            moved = [0, scale*(200. + step - 1), 0]
            full.extend([[step, side, *v] for v in (force, original, force, moved)])
            fixed.extend([[step, side, *v] for v in (force, original)])
    np.savetxt(tmp_path / "cut_check.txt", full)
    np.savetxt(tmp_path / "cut_original.txt", fixed)
    rows = ma.diagnose_moment_exports(tmp_path)["steps"]
    assert [r["peak_cut_arm_effect_nmm"] for r in rows] == pytest.approx([0., 1., 2.])
    assert rows[0]["fsum"]["relative_moment"] == pytest.approx(.01)
    np.savetxt(tmp_path / "cut_original.txt", fixed[::-1])
    with pytest.raises(ValueError):
        ma.diagnose_moment_exports(tmp_path)


def test_transport_cut_follows_four_cad_chords_not_a_sliding_minimum():
    x = np.array([0., 9000., 11000., 20000.])
    g = dict(transport_cuts_mm=[0., 9000., 20000.], nodes=[[9000., i, 0.] for i in range(4)],
             splices=[dict(x_mm=9000., i=i+1, elements=(1,)) for i in range(4)])
    for a, b in ((1., 5.), (5., 1.)):
        stations, lengths = choose_splice_stations(g, x, np.array([20., a, b, 10.]))
        assert lengths == (9000., 11000.) and stations[0].x_mm == 9000.
        assert a in asdict(stations[0]).values()
    with pytest.raises(ValueError, match="four-chord"):
        choose_splice_stations(dict(g, splices=g["splices"][:3]), x, x)
    with pytest.raises(KeyError, match="transport_cuts_mm"):
        choose_splice_stations({}, x, x)


def test_lf_and_binary_rules():
    assert lf.sha256_lf("deck.mac", b"A\r\nB\r\n") == lf.sha256_lf("deck.mac", b"A\nB\n")
    assert lf.sha256_lf("deck.mac", b"A\n") != lf.sha256_lf("deck.mac", b"A")
    assert lf.sha256_lf("s.opju", b"A\r\n") == sha256(b"A\r\n").hexdigest()
    assert lf.sha256_lf("x", b"\x00A\r\n") == sha256(b"\x00A\r\n").hexdigest()
    assert lf.sha256_lf("s.svg", b"A\r\n") == sha256(b"A\n").hexdigest()
    for bad in ("../a", "/root", "a\\b", "a/../b"):
        with pytest.raises(ValueError):
            lf._parse(("0" * 64 + "  " + bad + "\n").encode())
    with pytest.raises(ValueError):
        lf._parse(("0" * 64 + "  a\n").encode() * 2)


def test_disk_and_git_show_whole_tree():
    proof = lf.verify()
    assert proof["manifest_files"] == proof["text_files"] + proof["binary_files"]
    assert proof["head_files"] == proof["head_lf_matches"] >= 294
    assert proof["historical_crlf_files"] == 34
    assert all(x.startswith("v52_repro_hygiene/") for x in proof["disk_only"])
    assert proof["status"] == "PASS" and proof["engineering_release"] is False


def test_regression_partition_preserves_every_sealed_node():
    audit = ma._read(ma.DOCS / "final_regression_audit.json")["pytest"]
    scope = ma._read(HYGIENE / "active_pytest_targets.json")
    source = set(audit["counts_by_module"])
    assert len(source) == 43
    frozen = {e["nodeid"] for e in scope["frozen_nodes"]}
    retained = {e["nodeid"] for e in scope["retained_issues"]}
    assert frozen.isdisjoint(retained) and len(retained) == 6
    assert frozen | retained == {i["nodeid"] for i in audit["issues"]}
    assert len(frozen) == 67 and all(e["reason"] and e["revision"] for e in scope["frozen_nodes"])
    assert {e["category"] for e in scope["retained_issues"]} == {"tracked_diff", "p3_child", "module_isolation"}
    assert len(scope["post_commit_diff_nodes"]) == 5
    assert set(scope["post_commit_diff_nodes"]) <= retained
    assert {Path(f).name for f in scope["active_pytest_targets"]} == source | {Path(__file__).name}
    assert {Path(f).name for f in scope["full_active_files"]}.isdisjoint(
        {Path(f).name for f in scope["files_with_frozen_nodes"]})
    assert set(scope["active_pytest_targets"]) == set(scope["full_active_files"] + scope["files_with_frozen_nodes"])
    assert all((ma.ROOT / p).is_file() for p in scope["active_pytest_targets"])
    assert scope["baseline_active_count"] + len(frozen) == audit["total"]
    assert scope["required_pass_fraction"] == 1.


def test_release_and_neutrality(report):
    _check_false(report)
    assert not find_vendor_markers(json.dumps(report, ensure_ascii=False, allow_nan=False))
    for p in (Path(dc.__file__), Path(ma.__file__), Path(__file__), *HYGIENE.iterdir()):
        if p.is_file():
            assert not find_vendor_markers(p.read_text("utf-8")), p.name
