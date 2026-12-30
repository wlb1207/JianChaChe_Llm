"""Offline Wave 1A tests for the real M1--M3 L4 adapter."""
from __future__ import annotations

import csv
import json
import re
import subprocess
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from scipy.sparse.linalg import eigsh

from IntelligentDesignEngine.deep_span.m1_physics import graph_dsl as dsl
from IntelligentDesignEngine.deep_span.m2_core import active_mf_agent as agent, mechanics
from IntelligentDesignEngine.deep_span.m3_blind import protocol, screen
from IntelligentDesignEngine.deep_span.l4_physics import consistent_buckling as cb
from IntelligentDesignEngine.deep_span.l4_physics.custom_envelope import (
    build_envelope, compile_initial_schemes)
from IntelligentDesignEngine.deep_span.l4_physics.dfm_logistics import (
    _insulated_joint_checks, audit_dfm, apply_splice_effects,
    member_intersection_angles, _wall_thickness, wall_thickness_ratio)
from IntelligentDesignEngine.deep_span.l4_physics.generative_grammar import (
    GenerativeGraphGrammar, MechanismRejected, _stability_gate)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "l4_wave1"
PYTHON = Path(r"E:/ANSYS_APDL_Workspace/.venv/Scripts/python.exe")


def _f04():
    recipe = ["framing_fish_belly", "web_topology_w_x_k", "portal_stays_spatial_xz",
              "stay_section_40x40x4", "bottom_ramps", "bottom_zones_all", "sway_4",
              "sway_zones_none", "outer_160", "root_140", "tie_60", "leg_100", "seat_10",
              "web_4", "mid_100", "header_200", "tower_clash_clearance_on", "deck_Q355B"]
    spec, cap = protocol.brief("F04")
    return agent.apply_t3(spec, recipe), cap


@pytest.fixture(scope="module")
def f04_data():
    spec, cap = _f04()
    data = screen.prepare(spec)
    basis = mechanics.factor(spec, data[3])
    return spec, cap, data, basis


def test_arbitrary_envelope_contract_and_three_schemes():
    env = build_envelope(
        "C01_ASYM_DUCT_26M", 26.0, 3,
        polyline=((-5600, 0), (5200, 0), (5200, 2800), (3400, 2800),
                  (3400, 3250), (-5600, 3250)),
        obstacles=([(-1400, 1450), (600, 1450), (600, 2000), (-1400, 2000)],))
    assert env.record()["schema"] == "L4-ENVELOPE-1"
    assert len(env.topologies) == 3
    assert len(set(env.rail_seats_mm)) == 3
    assert len(env.envelope_sha256) == 64
    record = env.record()
    assert record["support_domain"] == {
        "vehicle_family": "single_layer_non_telescopic_rail_vehicle",
        "span_range_m": [15.0, 50.0],
        "rails_supported": [2, 3, 4],
        "section_inputs": ["box", "五肋T梁", "双箱阶梯底", "closed_2d_polyline_plus_obstacles"],
    }
    assert all(record[key]["derived_from"] for key in (
        "clearance_boundary", "accessible_region", "forbidden_region",
        "vehicle_placement_region"))
    assert len(record["clearance_boundary"]["profile_polygon"]) == 6
    base, _ = protocol.brief("F02")
    schemes = compile_initial_schemes(env, base)
    assert len(schemes) == 3
    assert all(isinstance(item, dsl.Level3Graph) for item in schemes)
    assert all(item.interface_lock and item.access == base.access for item in schemes)


def test_consistent_geometric_stiffness_signed_and_symmetric():
    kg_t = cb.geometric_stiffness_12x12(200000.0, 1000.0)
    kg_c = cb.geometric_stiffness_12x12(-200000.0, 1000.0)
    assert np.allclose(kg_t, kg_t.T)
    assert np.allclose(kg_c, kg_c.T)
    assert np.allclose(kg_t, -kg_c)
    assert np.linalg.norm(kg_t) > 0.0


def test_full_dof_solver_keeps_indefinite_signed_kg():
    # Tension and compression directions are both retained in the generalized
    # pencil.  A sign-filtered solver would discard one of these directions.
    from scipy.sparse import csc_matrix
    K = csc_matrix(np.diag([2.0, 3.0, 5.0, 7.0]))
    KG = csc_matrix(np.diag([-1.0, 1.0, -2.0, 2.0]))
    value, vector, _ = cb.solve_generalized_buckling(K, KG, modes=4)
    assert value == pytest.approx(2.0, rel=1e-6)
    assert vector.shape == (4,)


def test_real_f04_full_3d_graph_stability_and_stock_clash(f04_data):
    spec, cap, data, basis = f04_data
    check = _stability_gate(data[3], basis)
    assert check["passed"] and check["nodes"] >= 500 and check["beams"] > 700
    guard = __import__(
        "IntelligentDesignEngine.deep_span.m1_physics.clash_guard",
        fromlist=["clash_guard"]).clash_guard(data[1]["parts"])
    assert guard["zero_clash"] is True


def test_modal_extraction_preserves_physical_coordinates_and_both_sides(f04_data):
    spec, _, data, basis = f04_data
    _, _, hz, modes = basis["walking"]
    modal = cb.extract_modal_state(spec, data, basis, compute_consistent_kg=False)
    assert modal["lambda_cr"] is None and modal["governing_state"] is None
    np.testing.assert_array_equal(modal["hz"], hz[:6])
    for label, axis in (("Y", 1), ("Z", 2)):
        sides = np.array([modes[i, axis, :6].mean(axis=0) for i in mechanics.md.platform(data[3])])
        envelope = np.max(np.abs(sides), axis=0)
        assert sides.shape == (2, 6)
        np.testing.assert_array_equal(modal["side_participation_factors"][label], sides)
        np.testing.assert_array_equal(modal["participation_factors"][label], envelope)
        np.testing.assert_array_equal(modal["effective_masses"][label], envelope**2)
    with pytest.raises(ValueError, match="mode count"):
        cb.extract_modal_state(spec, data, basis, m=len(hz)+1, compute_consistent_kg=False)


def test_mechanism_rejection_uses_real_graph(f04_data):
    spec, cap, data, basis = f04_data
    broken = dict(data[3])
    broken["beams"] = list(broken["beams"][:-1])
    broken["rigid"] = []
    with pytest.raises(MechanismRejected):
        _stability_gate(broken, basis)


def test_generative_gate_reports_real_broadband_and_damping(f04_data):
    spec, cap, data, basis = f04_data
    result = GenerativeGraphGrammar(spec, cap).gate(spec)
    assert result["engineering_release"] is False
    assert set(result["damping"]) == {"1.0", "2.0", "3.0"}
    assert result["strict_broadband"]["band_hz"] == [1.35, 3.3]
    assert result["clash_guard"]["internal_mm3"] == pytest.approx(0.0)
    assert result["clash_guard"]["bridge_mm3"] == pytest.approx(0.0)


def test_dfm_uses_real_moment_and_splice_changes_full_blocks(f04_data):
    spec, cap, data, basis = f04_data
    metrics, field, _ = mechanics.analyze(spec, data[3], basis=basis, adjoint=False)
    dfm, details = audit_dfm(data[3], basis, field, spec)
    assert len(dfm.bolt_spacing_checks)==2*len(data[3]["splices"])>0
    assert all(p["passed"] and p["end_mm"]>=44 and p["edge_mm"]>=33 and
               p["pitch_mm"]>=66 and "50017" in p["clause"] for p in dfm.bolt_spacing_checks)
    bad = [dict(p) for p in data[3]["splices"]]
    bad[0]["bolt_spacing"]=[dict(p,end_mm=43.99) for p in bad[0]["bolt_spacing"]]
    with pytest.raises(ValueError,match="end_distance"):
        audit_dfm(dict(data[3],splices=bad),basis,field,spec)
    assert all(x <= 12500.0 + 1e-6 for x in dfm.segment_lengths_mm)
    assert dfm.splice_stations
    assert 0.0 <= dfm.splice_stations[0]["moment_ratio_vs_peak"] <= 1.0
    assert dfm.governing_weld_joint is not None
    assert dfm.governing_wall_thickness_pair is not None
    from IntelligentDesignEngine.deep_span.elevation_v1 import mechanistic_diagnosis as md
    effect = apply_splice_effects(data[3], basis, spec, dfm.splice_stations,
                                  md.takeoff(data[1]["parts"]))
    assert effect["measurable_model"] is True
    assert effect["affected_elements"]
    assert effect["stiffness_factor"] < 1.0
    assert effect["hardware_mass_kg"] > 0.0
    assert (effect["K"] - basis["K"]).nnz > 0


def test_weld_angle_rejection_is_geometric():
    g = {"nodes": np.array([[0., 0., 0.], [1., 0., 0.], [2., 0.5, 0.]]),
         "beams": [{"i": 1, "j": 2, "kind": "a", "zone": "root_truss"},
                   {"i": 2, "j": 3, "kind": "b", "zone": "mid_truss"}]}
    angles = member_intersection_angles(g)
    assert angles.size and float(angles.min()) < 30.0


def test_inline_continuation_is_not_a_zero_degree_weld():
    # Two end-to-end primary members are an inline butt splice.  The branch
    # member is the only weld-access angle that belongs in the result.
    g = {"nodes": np.array([[0., 0., 0.], [1., 0., 0.], [2., 0., 0.],
                             [1., 1., 0.]]),
         "beams": [{"i": 1, "j": 2, "kind": "root chord", "zone": "root_truss",
                    "section": ("HREC", 100, 100, 8, 8, 8, 8)},
                   {"i": 2, "j": 3, "kind": "mid chord", "zone": "mid_truss",
                    "section": ("HREC", 100, 100, 8, 8, 8, 8)},
                   {"i": 2, "j": 4, "kind": "branch", "zone": "outer_truss",
                    "section": ("HREC", 100, 100, 4, 4, 4, 4)}]}
    values, details = member_intersection_angles(g, return_details=True)
    assert values.size == 2
    assert np.allclose(values, 90.0)
    assert all(item["dot"] > -0.995 for item in details)


def test_hrec_thickness_and_connected_ratio_use_wall_fields():
    hrec8 = {"section": ("HREC", 100, 120, 8, 8, 8, 8),
             "zone": "root_truss", "kind": "root chord"}
    hrec4 = {"section": ("HREC", 80, 80, 4, 4, 4, 4),
             "zone": "mid_truss", "kind": "web"}
    assert _wall_thickness(hrec8) == pytest.approx(8.0)
    g = {"nodes": np.array([[0., 0., 0.], [1., 0., 0.], [2., 1., 0.]]),
         "beams": [{"i": 1, "j": 2, **hrec8}, {"i": 2, "j": 3, **hrec4}]}
    ratio, pairs, governing = wall_thickness_ratio(g, return_details=True)
    assert ratio == pytest.approx(2.0)
    assert len(pairs) == 1 and governing["joint_component"] == 2


def test_dissimilar_material_boundary_requires_insulation(f04_data):
    spec, cap, data, basis = f04_data
    # Use the real F04 graph and force one actual connected member boundary to
    # the stock aluminum catalog grade.  Removing the joint detail is the
    # rejected condition that the gate must expose.
    mixed_spec = replace(spec, joints=())
    mixed_graph = dict(data[3])
    mixed_graph["beams"] = list(data[3]["beams"])
    mixed_graph["beams"][0] = dict(mixed_graph["beams"][0], grade="6082-T6")
    checks = _insulated_joint_checks(mixed_graph, mixed_spec)
    assert checks and any(not item["insulated"] for item in checks)


def test_custom_c02_saved_stock_occt_and_zero_clash():
    evidence = DOCS / "l4_a_physics_evidence.json"
    if not evidence.exists():
        pytest.skip("online verifier has not generated evidence yet")
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    record = next(item for item in payload["candidate_records"]
                  if item["bridge_id"] == "C02_DEEP_TWIN_OBS_38M")
    assert record["clash_guard"]["internal_mm3"] == pytest.approx(0.0)
    assert record["clash_guard"]["bridge_mm3"] == pytest.approx(0.0)
    step = next(item for item in payload["steps"]
                if item["bridge_id"] == "C02_DEEP_TWIN_OBS_38M")
    # The current real custom candidate is recorded as an OCCT solid failure.
    # This test prevents that negative result from being silently turned into
    # a false STEP pass.
    if step["stock_occt"]:
        assert Path(step["path"]).exists()
    else:
        assert "solid failure" in step.get("error", "")


def test_v4_c02_floor_datum_and_signoff_propagate():
    from IntelligentDesignEngine.deep_span.l4_physics.custom_envelope import stock_custom_profile
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_physics import profile
    spec,env=profile("custom")
    assert env.walkway_to_soffit_mm==2180 and not env.normative_waivers
    assert env.access[1]==1800
    kw=dict(polyline=env.polyline,obstacles=env.obstacles,access=env.access)
    old=build_envelope(env.name,env.span_m,env.rails,**kw,floor_mm=-2250)
    again=build_envelope(env.name,env.span_m,env.rails,**kw,walkway_to_soffit_mm=2250)
    assert old.envelope_sha256==again.envelope_sha256!=env.envelope_sha256
    assert old.normative_waivers[0]["clause"]=="JT/T 1430—2022 4.3 表2"
    assert old.normative_waivers[0]["requires_human_signoff"] is True
    with stock_custom_profile(old):
        layout=dsl.layout(spec,spec.bindings()[0])
        assert layout["floor_mm"]==-2250
        assert tuple(layout["normative_waivers"])==old.normative_waivers
        with pytest.raises(ValueError,match="waiver"):
            dsl.layout(spec,dict(spec.bindings()[0],floor_mm=-2180))
    with stock_custom_profile(env):
        layout,m=dsl.fabricate(spec,floor_mm=-2250)
        assert m["normative_waivers"]==layout["normative_waivers"]==list(old.normative_waivers)
        assert m["norm_gates"]["walkway_to_soffit_mm"]==2250


def test_v4_governing_limits_never_relax_or_ignore_blocked_contracts():
    from IntelligentDesignEngine.deep_span.mfg.norm_gates import guardrail_gate
    packs=[dict(pack_id=str(i),layer="baseline_v1_readonly" if i<9 else "v4_incremental")
           for i in range(18)]
    contract=dict(schema="V4-NORM-CONTRACT-1",status="PASS",engineering_release=False,
                  standard_packs=packs,conflicts=[],waivers=[],request=dict(headroom_mm=2160),
                  governing_limits=dict(guard_height_mm=dict(direction="min",governing_value=1300),
                                        headroom_max_mm=dict(direction="max",governing_value=2170)))
    env=build_envelope("tighter",26,2,norm_contract=contract)
    assert env.walkway_to_soffit_mm==2160 and not env.normative_waivers
    with pytest.raises(ValueError,match="guard_height"):
        guardrail_gate(1200,150,[400,400],contract=contract)
    assert guardrail_gate(1300,150,[400,400],contract=contract)["passed"]
    for edit in (dict(status="CONFLICT_BLOCKED",conflicts=[dict(code="CONFLICT_ILLEGAL_RELAXATION")]),
                 dict(engineering_release=True),dict(standard_packs=packs[:-1]),
                 dict(status="PASS",waivers=[dict(clause="pending")]),
                 dict(governing_limits=dict(headroom_max_mm=dict(direction="max",governing_value=2250)))):
        with pytest.raises(ValueError):
            build_envelope("blocked",26,2,norm_contract=dict(contract,**edit))
    pending=dict(contract,status="WAIVER_REQUIRED",waivers=[dict(clause="pending")])
    env=build_envelope("pending",26,2,norm_contract=pending)
    assert env.normative_waivers[0]["requires_human_signoff"] is True
    assert env.engineering_release is False


def test_native_archives_are_real_full_graph_and_clean():
    path = DOCS / "l4_a_physics_evidence.json"
    if not path.exists():
        pytest.skip("online verifier has not generated evidence yet")
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("native_archives", ())
    assert len(rows) == 3
    assert {row["source_candidate"] for row in rows} == {"F02", "F05", "F06"}
    for row in rows:
        states = row["matched_states"]
        assert row["l2_method"] == "full_dof_signed_kg" and row["l2_screened"] is False
        assert len(states) == row["native_state_count"] == row["l2_matched_state_count"]
        assert len({s["label"] for s in states}) == len(states)
        assert min(s["l2_lambda_cr"] for s in states) == row["l2_consistent_kg_lambda_cr"]
        assert min(s["native_lambda_cr"] for s in states) == row["native_lambda_cr"]
        assert row["native_lambda_cr"] == pytest.approx(row["native_lambda_cr_out"], rel=1e-7)
        assert row["native_relative_error_pct"] == pytest.approx(
            100 * abs(row["l2_consistent_kg_lambda_cr"] / row["native_lambda_cr"] - 1))
        for key in ("stress_mpa", "live_arm_ratio", "live_bay_ratio", "broadband_y_acc", "broadband_z_acc"):
            assert row["l2_"+key] > 0 and row["native_"+key] > 0
            assert row[key+"_error_pct"] == pytest.approx(100 * abs(row["l2_"+key]/row["native_"+key]-1))
        assert row["full_graph_native_api"] == "m1_physics.native.prepare"
        assert row["toy_deck"] is False
        assert row["error_count"] == row["warning_count"] == 0
        assert row["native_buckling_values_count"] > 0
        assert float(row["native_lambda_cr"]) > 0.0
        assert row["stock_occt"] is True
        assert Path(row["stock_step_path"]).exists()
        assert Path(row["ansys_folder"]).joinpath("graph.json").exists()
        assert Path(row["ansys_folder"]).joinpath("frame.esav").exists()
        assert row["engineering_release"] is False


def test_hardening_audit_is_search_only_and_nonrelease():
    path = DOCS / "l4_a_physics_evidence.json"
    if not path.exists():
        pytest.skip("online verifier has not generated evidence yet")
    payload = json.loads(path.read_text(encoding="utf-8"))
    audit = payload.get("hardening_audit", ())
    assert audit
    for item in audit:
        assert item["used_oos_for_selection"] is False
        assert item["promoted"] is False
        assert item["engineering_release"] is False


def test_initial_scheme_audit_records_level3_compile_and_stock_failures():
    path = DOCS / "l4_a_physics_evidence.json"
    if not path.exists():
        pytest.skip("online verifier has not generated evidence yet")
    payload = json.loads(path.read_text(encoding="utf-8"))
    audit = {item["bridge_id"]: item for item in payload["initial_scheme_audit"]}
    assert set(audit) == {"F01", "F04", "C01_ASYM_DUCT_26M", "C02_DEEP_TWIN_OBS_38M"}
    assert all(item["scheme_count"] == 3 for item in audit.values())
    assert all(all(s["level3_type"] == "Level3Graph" for s in item["schemes"])
               for item in audit.values())
    assert all(s["prepare_status"] == "PASS" for name in ("C01_ASYM_DUCT_26M", "C02_DEEP_TWIN_OBS_38M")
               for s in audit[name]["schemes"])
    assert all(s["prepare_status"] == "FAIL" for name in ("F01", "F04")
               for s in audit[name]["schemes"])


def test_no_toy_shortcuts_or_buckling_calibration_constants():
    package = ROOT / "IntelligentDesignEngine" / "deep_span" / "l4_physics"
    source = "\n".join(p.read_text(encoding="utf-8") for p in package.glob("*.py"))
    assert "_native_deck" not in source
    assert "N,1" not in source and "EN,1,1,2" not in source
    assert "lateral_spring" not in source and "spring_series" not in source
    assert "internal_roundoff" not in source
    assert "0.032" not in source and "-0.041" not in source
    assert "old_ritz_lambda_cr = native" not in source
    assert "2mm" not in source


def test_oos_ledgers_are_disjoint_and_real_if_generated():
    path = DOCS / "l4_a_uq_oos100.csv"
    if not path.exists():
        pytest.skip("online verifier has not generated the ledger yet")
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    search = {(r["rail_settlement_mm"], r["damping_pct"], r["wind_factor"], r["live_factor"])
              for r in rows if r["cohort"] == "search_40"}
    oos = {(r["rail_settlement_mm"], r["damping_pct"], r["wind_factor"], r["live_factor"])
           for r in rows if r["cohort"] == "oos100"}
    assert len(search) == 40
    assert len(oos) == 100
    assert not search.intersection(oos)
    assert all(r["engineering_release"] == "False" for r in rows)


def test_offline_verifier():
    evidence = DOCS / "l4_a_physics_evidence.json"
    if not evidence.exists():
        pytest.skip("online verifier has not generated evidence yet")
    completed = subprocess.run(
        [str(PYTHON), "-B", "-X", "utf8", "-m",
         "IntelligentDesignEngine.deep_span.l4_physics.run_l4_physics_verify", "--offline"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "PASS" in completed.stdout


def test_evidence_is_non_release():
    path = DOCS / "l4_a_physics_evidence.json"
    if path.exists():
        evidence = json.loads(path.read_text(encoding="utf-8"))
        assert evidence["engineering_release"] is False
        assert evidence["physical_release"] is False
