"""Real V5 stdio and graph checks. Only the language proposal may be simulated."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from IntelligentDesignEngine.deep_span.l4_delivery import find_vendor_markers
from IntelligentDesignEngine.deep_span.m4_facade import UnifiedChiefFacade
from IntelligentDesignEngine.deep_span.m4_facade.contracts import (
    OBJECTIVE_AXES, UNIVERSAL_AXES, canonical_json, canonical_sha256, require_research_only,
)
from IntelligentDesignEngine.deep_span.m4_facade.v52_bridge import (
    DESIGN_SCHEMA, NEGOTIATE_SCHEMA, run_v5_design, run_v5_negotiate,
)
from IntelligentDesignEngine.deep_span.m4_facade.v52_intent import Intent
from IntelligentDesignEngine.deep_span.m4_facade.v52_scene import OfflineSession, make_scene, receipt
from IntelligentDesignEngine.deep_span.v4_norms import verify_contract
from IntelligentDesignEngine.deep_span.v5_unified import dual_loop, grammar, negotiation, objectives_intent

ROOT = Path(__file__).resolve().parents[2]
MODULE = "IntelligentDesignEngine.deep_span.m4_facade.cli"


@pytest.fixture(autouse=True)
def local_only(monkeypatch):
    monkeypatch.setenv("JC_RAG_ISOLATED_CAD", "1")
    monkeypatch.setenv("JC_M4_OFFLINE", "1")

    def prohibited(*args, **kwargs):
        pytest.fail("offline V5 must not request a live transport")

    monkeypatch.setattr(socket.socket, "connect", prohibited)
    monkeypatch.setattr("IntelligentDesignEngine.deep_span.l4_benchmark.llm_budget_guard._request_once", prohibited)


def cli(*args, data=None, exit_code=0):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
               JC_RAG_ISOLATED_CAD="1", JC_M4_OFFLINE="1")
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", MODULE, *args],
                            input=json.dumps(data) if data is not None else "", encoding="utf8",
                            capture_output=True, cwd=ROOT, env=env, timeout=1800)
    assert result.returncode == exit_code, result.stdout[:600]
    assert len(result.stdout.splitlines()) == 1
    body = json.loads(result.stdout)
    assert body["engineering_release"] is False
    assert not find_vendor_markers(result.stdout)
    return body


def check_receipt(body, schema):
    require_research_only(body)
    assert body["schema"] == schema and body["engineering_release"] is False
    assert body["mode"] == "offline-mock" and body["http_attempts"] == body["native_sessions"] == 0
    assert body["response_sha256"] == canonical_sha256({k: v for k, v in body.items() if k != "response_sha256"})
    assert verify_contract(body["norm_contract"]) and len(body["norm_contract"]["standard_packs"]) == 18
    assert not find_vendor_markers(canonical_json(body))


@pytest.mark.parametrize("preset", ["balanced", "lightweight", "economy_efficiency", "high_wind_reserve"])
def test_engine_intent_registry(preset):
    intent = Intent(intent=preset)
    info = intent.record()
    assert info["preset"] == preset and info["contract"] == "V52-INTENT-CONTRACT-1"
    assert info["resolved"] and info["engineering_release"] is False
    assert info["source"] == "v5_unified.objectives_intent"
    assert intent.resolved == objectives_intent.resolve_intent(preset)
    assert info["resolved"]["weights"] == objectives_intent.INTENT_PRESETS[preset]


def test_both_facade_weight_spellings_and_no_global_mutation():
    values = (30, 20, 10, 18, 22)
    a = Intent(weights=dict(zip(OBJECTIVE_AXES, values)))
    b = Intent(weights=dict(zip(UNIVERSAL_AXES, values)))
    assert a.record() == b.record()
    assert a.resolved == objectives_intent.resolve_intent(weights=a.weights)
    assert a.weights == dict(zip(OBJECTIVE_AXES, (x / 100 for x in values)))
    assert a.label == "custom" and Intent().label == "balanced"


def test_offline_guard_round_trips_graph_edit_arrays():
    from dataclasses import asdict
    program = grammar.GraphEditProgram((grammar.GraphEditOp("section_material", "root", (160, 80, 10)),))
    wire = OfflineSession(1).call("V52", "site", 1, system="", prompt={},
                                  mock=lambda _: {}, normalize=lambda _: asdict(program))
    assert isinstance(wire["ops"], list) and isinstance(wire["ops"][0]["value"], list)
    assert grammar.parse_edit_program(wire) == program


def test_response_accepts_only_the_replayed_contract_and_scans_free_text():
    guard = OfflineSession(1)
    contract = make_scene().contract()
    check_receipt(receipt(DESIGN_SCHEMA, guard, norm_contract=contract), DESIGN_SCHEMA)
    with pytest.raises(ValueError):
        receipt(DESIGN_SCHEMA, guard, norm_contract=dict(contract, standard_packs=[]))
    with pytest.raises(ValueError, match="Disallowed checkpoint"):
        receipt(DESIGN_SCHEMA, guard, norm_contract=contract, note="password")


def test_site_negotiation_preserves_obstacles_and_owner_locks():
    example = negotiation.scenarios()[4]
    site = negotiation.NegotiationScenario("V52", example.title, example.messages,
                                            example.base_graph, example.obstacles)
    menu = negotiation._site_menu(site, {})
    repair = menu["avoid"].ops
    assert len(repair) == 2 and not menu["base"].ops and "lean" in menu
    assert all(p.ops[:len(repair)] == repair and len(p.ops) <= 8
               for name, p in menu.items() if name != "base")
    assert set(negotiation._site_menu(site, {"locked_assembly": True})) == {"base"}
    with pytest.raises(ValueError, match="conflicting corrosion"):
        run_v5_negotiate(instruction="沿海 C5，抗风优先", corrosion_env="C4")


@pytest.mark.parametrize("request_fields", [
    {"weights": {"other": 1}}, {"weights": dict.fromkeys(OBJECTIVE_AXES, 0)},
    {"weights": dict.fromkeys(OBJECTIVE_AXES, True)}, {"weights": dict.fromkeys(OBJECTIVE_AXES, -1)},
    {"weights": dict.fromkeys(OBJECTIVE_AXES, float("inf"))},
    {"intent": "balanced", "weights": dict.fromkeys(OBJECTIVE_AXES, 1)},
    {"intent": "mass_only"}, {"intent": "custom"}, {"rail_count": 1}, {"span_m": 0},
    {"beam_type": "invalid"}, {"rounds": 0}, {"rounds": True}, {"rounds": dual_loop.EVAL_BUDGET},
    {"obstacles_3d": [[1, 2, 3, 4]]}, {"obstacles_3d": [{"name": "missing extent"}]},
    {"corrosion_env": "unknown"}, {"engineering_release": True},
    {"query": "password"},
    {"obstacles": [{"engineering_release": True}]}, {"allow_live_solvers": True},
    {"offline_mock": True, "live_llm": True}, {"live_llm": True},
])
def test_reject_before_physics(monkeypatch, request_fields):
    monkeypatch.setattr(negotiation, "measure_graph", lambda *a, **kw: pytest.fail("unexpected measurement"))
    with pytest.raises((ValueError, TypeError, PermissionError)):
        UnifiedChiefFacade().execute("v5-design", request_fields)


def test_geometry_and_iso_are_bound_to_input():
    a = make_scene(span_m=31.6, rail_count=3, beam_type="box", corrosion_env="C4")
    b = make_scene(span_m=31.6, rail_count=3, beam_type="deep_box", corrosion_env="C5")
    assert a.graph.bridge.span == b.graph.bridge.span == 31600
    assert a.graph.bridge.height != b.graph.bridge.height
    assert a.contract()["request"]["iso_class"] == "C4"
    assert a.contract()["contract_sha256"] != b.contract()["contract_sha256"]
    for rails in (2, 4):
        example = make_scene(span_m=33.25, rail_count=rails)
        assert len(example.graph.rails.positions) == rails and example.graph.bridge.span == 33250


def test_real_cli_n07_separate_signed_floor_and_normative_veto():
    result = cli("v5-negotiate", "--span-m", "35.4", "--rail-count", "3", "--offline-mock", "--stdin",
                 data={"instruction": negotiation.scenarios()[6].messages[0], "corrosion_env": "C4"})
    check_receipt(result, NEGOTIATE_SCHEMA)
    assert result["status"] == negotiation.STATUS_ILLEGAL
    assert result["llm_calls"] == result["physics_evaluations"] == 0
    assert result["selected"] is None and not result["pareto_frontier"]
    assert result["norm_contract"]["request"]["iso_class"] == "C4"
    assert {c["key"] for c in result["normative_review"]["conflicts"]} == {"guard_height_mm", "buckling_lambda"}


def test_n07_veto_never_enters_model_or_fe(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("veto was too late")

    for name in ("measure_graph", "_menu", "_extract_turns", "_assess"):
        monkeypatch.setattr(negotiation, name, unexpected)
    result = run_v5_negotiate(scenario="N07")
    check_receipt(result, NEGOTIATE_SCHEMA)
    assert result["physics_evaluations"] == result["llm_calls"] == 0
    assert result["normative_review"]["status"] == "CONFLICT_BLOCKED"


def test_owner_override_blocks_design_before_preflight(monkeypatch):
    monkeypatch.setattr(negotiation, "measure_graph", lambda *a: pytest.fail("blocked contract"))
    result = run_v5_design(owner_overrides={"guard_height_mm": 900}, corrosion_env="C5")
    check_receipt(result, DESIGN_SCHEMA)
    assert result["status"] == "CONFLICT_BLOCKED" and not result["trace"]
    assert result["physics_evaluations"] == result["llm_calls"] == 0
    assert result["hard_gates"] is result["cad_preflight"] is result["performance"] is None


def test_n08_compromises_are_measured_and_not_assumed_to_be_approved():
    result = run_v5_negotiate(scenario="V5-N08", offline_mock=True)
    check_receipt(result, NEGOTIATE_SCHEMA)
    assert result["status"] == "NEEDS_USER_DECISION" and result["selected"] is None
    assert result["physics_evaluations"] >= 2 and result["pareto_summary"]["frontier_count"] == 0
    assert result["pareto_summary"]["points"] == result["pareto_frontier"] == []
    rows = {c["measurement_id"]: c for c in result["candidates"]}
    options = result["tradeoff_card"]["options"]
    assert options
    for option in options:
        assert option["requires_owner_approval"] and not option["original_constraints_met"]
        assert rows[option["measurement_id"]]["objectives"] == option["objectives"]
        assert option["obstacle_checks"][0]["passed"] and not rows[option["measurement_id"]]["feasible"]


def test_real_cli_custom_weights_two_obstacle_reconfiguration_and_ir():
    scene = negotiation.scenarios()[4]
    boxes = json.loads(canonical_json(scene.obstacles))
    weights = dict(zip(OBJECTIVE_AXES, [25, 20, 30, 15, 10]))
    result = cli("v5-design", "--span-m", "36", "--rail-count", "3", "--beam-type", "deep_box",
                 "--weights", json.dumps(weights), "--obstacles-3d", json.dumps(boxes), "--corrosion-env", "C4",
                 "--rounds", "2", "--offline-mock")
    check_receipt(result, DESIGN_SCHEMA)
    assert result["status"] == "PASS" and result["scene"]["obstacles_3d"] == boxes
    assert result["intent"]["preset"] == "custom"
    assert result["intent"]["facade_weights"] == {k: v / 100 for k, v in weights.items()}
    assert not result["baseline"]["hard_gates"]["obstacles_3d"]["passed"]
    gates = result["hard_gates"]
    assert gates["all_passed"] and gates["pass_rate"] == 1
    assert all(gates[key]["passed"] for key in ("safety", "dfm", "norms", "obstacles_3d"))
    assert gates["norms"]["contract_sha256"] == result["norm_contract"]["contract_sha256"]
    assert gates["norms"]["design_screen"]["unverified"]
    assert gates["safety"]["states"] + 1 == gates["obstacles_3d"]["clearance_states"]
    assert gates["safety"]["kg_method"] == "full_dof_signed_kg"
    assert len(gates["obstacles_3d"]["loaded"]) == len(boxes)
    metrics = result["performance"]
    assert metrics["obstacle_margin_mm"] == min(r["residual_mm"] for r in gates["obstacles_3d"]["loaded"]) > 0
    cad = result["cad_preflight"]
    assert cad["cad_preflight_ok"] and cad["requires_live_sw_readback"]
    assert len(cad["manifest_sha256"]) == 64 and cad["physics_sha256"] == result["physics_sha256"]
    assert cad["structural_graph_sha256"] == result["structural_graph_sha256"]
    assert cad["coating"]["iso_class"] == "C4"
    assert metrics["part_family_count"] == cad["unique_parts"] > 0
    assert metrics["mass_kg"] == pytest.approx(cad["mass_kg"], abs=.001)
    assert metrics["cost_rmb"] > 0 and metrics["fab_hours"] > 0 and result["five_axis"]
    first = result["trace"][0]
    expected = grammar.GraphEditProgram(tuple(
        grammar.GraphEditOp(op["layer"], op["field"], op["value"], op["reason"])
        for op in first["edit_program"]["ops"]), first["edit_program"]["rationale"])
    assert first["program_sha256"] == grammar.program_canonical_id(expected)
    assert any(op.layer == "obstacle_clearance" for op in expected.ops)
    assert first["status"] == "RECOVERED" and not first["strict_improvement"]


def test_real_balanced_search_never_promotes_an_infeasible_or_non_improving_trial():
    result = run_v5_design(intent="balanced", rounds=3)
    check_receipt(result, DESIGN_SCHEMA)
    assert result["status"] == "PASS" and result["hard_gates"]["all_passed"]
    assert result["physics_evaluations"] == 1 + sum(step["measured"] for step in result["trace"])
    assert result["baseline"]["hard_gates"]["all_passed"] and result["performance"]["clearance_margin_mm"] >= 0
    assert result["intent"]["preset"] == "balanced"
    assert result["utility"] == -result["intent_utility"]
    assert result["baseline"]["utility"] == result["baseline"]["intent_utility"] == 0.
    assert result["intent_utility"] == pytest.approx(objectives_intent.intent_utility(
        result["five_axis"], result["baseline"]["five_axis"], objectives_intent.resolve_intent("balanced")))
    assert result["trace"][0]["loop_mode"] == dual_loop.OUTER_LOOP_LLM_CAUSAL
    assert any(step["edit_program"] and step["measured"] for step in result["trace"])
    for step in result["trace"]:
        assert step["loop_mode"] in (dual_loop.OUTER_LOOP_LLM_CAUSAL, dual_loop.INNER_LOOP_PIGP_LOCAL)
        assert step["switch_reason"] and step["observations"] > 0
        if step["accepted"]:
            assert step["strict_improvement"] and step["hard_gates_passed"]
            assert step["utility"] > step["utility_before"]
    assert result["utility"] >= result["baseline"]["utility"]
    assert result["strict_improvement"] == (result["round"] > 0)
    assert not {"OCP", "cadquery", "win32com.client"}.intersection(sys.modules)
