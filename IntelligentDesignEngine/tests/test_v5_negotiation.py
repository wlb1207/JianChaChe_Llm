"""Stage 1 integration. Only language proposals are mocked. No network or native session."""
from __future__ import annotations

from copy import deepcopy
import csv
from dataclasses import replace
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import socket
import sys
from types import ModuleType

import pytest

from IntelligentDesignEngine.deep_span.l4_benchmark import llm_budget_guard as budget
from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.m1_physics import graph_dsl as dsl, reconstruct
from IntelligentDesignEngine.deep_span.m2_core import objectives_v2
from IntelligentDesignEngine.deep_span.v5_unified import negotiation as n
from IntelligentDesignEngine.deep_span.v5_unified import run_v5_negotiation as runner


def _deny(*args, **kwargs):
    pytest.fail("unexpected dispatch, solve or replay")


@pytest.fixture(autouse=True, scope="module")
def offline():
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", _deny)
        patch.setattr(socket.socket, "connect_ex", _deny)
        patch.setattr(socket, "create_connection", _deny)
        patch.setattr(budget, "_request_once", _deny)
        yield
        assert "IntelligentDesignEngine.deep_span.l4_benchmark.v42.transport" not in sys.modules


def test_lf_is_additive_normalizes_only_crlf_and_includes_namespace(tmp_path, monkeypatch):
    original = {}
    for eol in (b"\n", b"\r\n"):
        root = tmp_path / ("lf" if len(eol) == 1 else "crlf")
        raw = {}
        for name in ("l4_benchmark/llm_budget_guard.py", "m1_physics/a.py", "v4_norms/sub/b.py",
                     "v5_unified/negotiation.py", "v5_unified/.hidden/c.py", "other/custom.py"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"a \rZ" + eol + b"b" + eol)
            if not name.startswith(("other", "v5_unified")):
                raw[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        monkeypatch.setattr(budget, "__file__", str(root / "l4_benchmark/llm_budget_guard.py"))
        legacy = budget.implementation_digest()
        assert legacy == budget.digest(raw)
        normalized = budget.implementation_digest_lf()
        if eol == b"\n":
            original = dict(legacy=legacy, normalized=normalized)
        else:
            assert legacy != original["legacy"]
            assert normalized == original["normalized"]
        assert budget.implementation_digest_lf(()) == original["legacy"]
        assert normalized != budget.implementation_digest_lf(())
        (root / "v5_unified/.hidden/c.py").write_bytes(b"changed")
        assert normalized == budget.implementation_digest_lf()
        assert budget.implementation_digest_lf(("other",)) != normalized
        (root / "v5_unified/negotiation.py").write_bytes(b"a \rZ\nb")
        assert budget.implementation_digest_lf() != normalized
        assert budget.implementation_digest() == legacy


def test_exact_mixed_sense_pareto_hv_and_regret():
    def point(*v):
        return dict(zip(n.OBJECTIVES, v, strict=True))

    a, b = point(1, 2, 3, 1, 7), point(2, 1, 3, 1, 6)
    worse = dict(a, buckling_lambda=5)
    assert n.dominates(a, worse)
    assert not n.dominates(a, a)
    assert not n.dominates(a, b) and not n.dominates(b, a)
    assert n.pareto_frontier([a, worse, b, a]) == [0, 2, 3]
    assert n.pareto_frontier([]) == []
    assert n.hypervolume([a, b, a, worse], point(3, 3, 4, 2, 5)) == pytest.approx(5)
    assert n.scalarized_regret(a, [a, b], (1, 0, 0, 0, 0)) == 0
    assert n.scalarized_regret(b, [a, b], (1, 0, 0, 0, 0)) == 1
    assert n.scalarized_regret(b, [a, b], (0, 1, 0, 0, 0)) == 0
    with pytest.raises(ValueError):
        n.pareto_frontier([dict(a, mass_kg=math.nan)])
    with pytest.raises(ValueError):
        n.scalarized_regret(a, [a], (0,) * 5)


def test_veto_precedes_model_compilation_and_measurements(monkeypatch, tmp_path):
    case = n.scenarios()[6]
    monkeypatch.setattr(n, "measure_graph", _deny)
    monkeypatch.setattr(n, "compile_edit_program", _deny)
    monkeypatch.setattr(n, "_extract_turns", _deny)
    with budget.BudgetGuard(tmp_path, max_api_calls=0) as guard:
        for brief in (case, replace(case, case_id="review", messages=("屈曲系数放宽到 1.6",))):
            trials = n.negotiate_scenario(guard, brief)
            assert len(trials) == 3
            assert not guard.measurements and not guard.calls
            for t in trials:
                assert t["status"] == "CONFLICT_ILLEGAL_RELAXATION"
                assert t["physics_evaluations"] == t["wasted_evals"] == 0
                assert t["selected"] is None and not t["pareto_frontier"]
                norm = t["normative_review"]
                assert norm["pack_count"] == 18
                assert norm["status"] == "CONFLICT_BLOCKED"
                if brief is case:
                    assert norm["contract_status"] == "CONFLICT_BLOCKED"
                    assert {r["key"]: r["governing_value"] for r in norm["conflicts"]} == {
                        "guard_height_mm": 1200, "buckling_lambda": 2.2}
                    assert all(r["code"] == n.STATUS_ILLEGAL for r in norm["conflicts"])
                else:
                    assert norm["contract_status"] == "PASS"
                    assert norm["conflicts"][0]["governing_source_id"] == "L4_SIGNED_KG_FLOOR"


def test_owner_tightening_and_reversal_do_not_weaken_safety():
    prefs = n.extract_preferences(("屈曲系数至少 3.5，极致省工时", "现在业主改口说自重必须压下来，不能用 Q460C"))
    hard = prefs["hard_constraints"]
    assert hard["buckling_lambda_min"] == 3.5 and hard["forbidden_materials"] == ["Q460C"]
    assert prefs["weights"]["mass_kg"] > prefs["weights"]["fab_hours"]
    row = dict(physics_failures=[], obstacles_passed=True, materials={"portal": "Q460C"},
               objectives=dict(buckling_lambda=3.49, mass_kg=9))
    baseline = {"mass_kg": 10}
    targets = n._targets(baseline, hard)
    assert n._violations(row, baseline, hard, targets) == ["buckling_lambda_min", "forbidden_materials"]
    row["objectives"]["buckling_lambda"] = 3.5
    row["materials"]["portal"] = "Q355B"
    assert not n._violations(row, baseline, hard, targets)
    assert n.extract_preferences("buckling_lambda >= 3.5")["hard_constraints"]["buckling_lambda_min"] == 3.5
    protected = n.extract_preferences(("屈曲系数放宽到 1.6", "屈曲系数至少 4.0"))
    assert protected["hard_constraints"]["buckling_lambda_min"] == 1.6
    owner = n.extract_preferences(("护栏至少 1400 mm，成本至少降低 20%，自重至少降低 10%",
                                   "护栏至少 1300 mm，允许增重最多 6%，成本上限 950 元"))
    assert owner["hard_constraints"]["guard_height_mm"] == 1400
    targets = n._targets(dict(mass_kg=100, cost_rmb=1000), owner["hard_constraints"])
    assert targets == dict(mass_kg_max=90, cost_rmb_max=800, buckling_lambda_min=2.2)
    veto = n.extract_preferences(("护栏降到 920 mm", "护栏至少 1300 mm"))
    assert veto["hard_constraints"]["guard_height_mm"] == 920


def test_no_free_form_model_scores_or_unapproved_programs():
    case = n.scenarios()[0]
    programs = {k: n._wire(v) for k, v in n._menu(case).items()}
    prefs = n.extract_preferences(case.messages)
    raw = n._mock_extract(dict(messages=case.messages, programs=programs))
    assert n.normalize_proposal(raw, prefs, programs)["candidate_id"] == "alloy_light"
    bad = deepcopy(raw)
    bad["edit_program"]["ops"][0]["value"] = "unapproved"
    for item in (bad, dict(raw, invented_cost=0), dict(raw, hard_constraints={}),
                 dict(raw, weights=dict.fromkeys(n.OBJECTIVES, 0)),
                 dict(raw, edit_program={"ops": [], "engineering_release": True}), {}, None):
        assert n.normalize_proposal(item, prefs, programs) is None
    alternate = dict(raw, hard_constraints=dict(prefs["hard_constraints"], mass_reduction_pct=8))
    assert n.normalize_proposal(alternate, prefs, programs)["candidate_id"] == "alloy_light"


def test_v51_reversal_matches_validated_edit_sequence_only():
    case = n.scenarios()[5]
    prefs = n.extract_preferences(case.messages)
    programs = {key: n._wire(value) for key, value in n._menu(case).items()}
    wire = programs["alloy_warren"]
    proposed = deepcopy(wire)
    proposed["rationale"] = "偏好变化：先复核自重，再评估工时。"
    for op in proposed["ops"]:
        op["reason"] = "结构修改 [复核] → 再评价"
    raw = dict(weights=prefs["weights"], hard_constraints=prefs["hard_constraints"],
               edit_program=proposed, engineering_release=False)
    accepted = n.normalize_proposal(raw, prefs, programs)
    assert accepted["candidate_id"] == "alloy_warren" and accepted["edit_program"] == wire
    assert accepted["engineering_release"] is False and "rationale" not in accepted["edit_program"]
    assert math.fsum(accepted["weights"].values()) == pytest.approx(1)
    assert proposed != wire
    for flag in (True, 0, 1, None, "false", [], {}):
        assert n.normalize_proposal(dict(raw, engineering_release=flag), prefs, programs) is None
        nested = dict(raw, edit_program=dict(proposed, engineering_release=flag))
        assert n.normalize_proposal(nested, prefs, programs) is None
    ops = proposed["ops"]
    for bad in (dict(proposed, ops=ops[::-1]), dict(proposed, ops=ops + ops[:1]),
                dict(proposed, ops=[dict(ops[0], field="unknown"), *ops[1:]]),
                dict(proposed, ops=[dict(ops[0], reason=False), *ops[1:]]),
                dict(proposed, ops=[dict(ops[0], score=0), *ops[1:]]),
                dict(proposed, rationale=1), dict(proposed, score=0)):
        assert n.normalize_proposal(dict(raw, edit_program=bad), prefs, programs) is None
    for bad_weight in (math.nan, math.inf, -1, False, "1"):
        weights = dict(prefs["weights"], mass_kg=bad_weight)
        assert n.normalize_proposal(dict(raw, weights=weights), prefs, programs) is None
    for limit in (1.6, True, None):
        hard = dict(prefs["hard_constraints"], buckling_lambda_min=limit)
        assert n.normalize_proposal(dict(raw, hard_constraints=hard), prefs, programs) is None
    for empty in ({"ops": []}, {"ops": [], "rationale": "保留原案", "engineering_release": False}):
        request = dict(raw, edit_program=empty)
        assert n.normalize_proposal(request, prefs, programs)["candidate_id"] == "base"
        assert n.normalize_proposal(request, prefs, {"other": wire}) is None


def test_v52_second_turn_name_and_sparse_weights_keep_owner_locks():
    case = n.scenarios()[5]
    menu = n._menu(case)
    programs = {name: n._wire(p) for name, p in menu.items()}
    prefs = n.extract_preferences(case.messages)
    prompts = []

    class Owner:
        def call(self, arm, case_id, turn, *, prompt, normalize, **kwargs):
            prompts.append(prompt)
            if turn == 1:
                return normalize(dict(candidate_id="warren", weights={"fab_hours": 1},
                                      hard_constraints=prompt["locked_constraints"]))
            return normalize(dict(candidate_id="alloy_warren", weights={"mass_kg": 9, "fab_hours": 1},
                                  hard_constraints={"cut_mass": True, "forbidden_materials": "Q460C"}))

    first, second = n._extract_turns(Owner(), case, menu)
    assert first["weights"]["fab_hours"] == 1 and second["weights"]["mass_kg"] == pytest.approx(.9)
    assert second["candidate_id"] == "alloy_warren" and second["edit_program"] == programs["alloy_warren"]
    assert "极致省工时" not in prompts[1]["current_request"]
    assert prompts[1]["previous_choice"] == first["candidate_id"]
    assert prompts[1]["locked_constraints"] == prefs["hard_constraints"] == second["hard_constraints"]
    assert second["hard_constraints"] == {"buckling_lambda_min": 2.2, "cut_mass": True,
                                          "forbidden_materials": ["Q460C"]}
    raw = dict(candidate_id="lean", weights={"mass_kg": 1}, hard_constraints=prefs["hard_constraints"])
    for bad in ({"cut_mass": 1}, {"cut_mass": False}, {"forbidden_materials": []},
                {"buckling_lambda_min": 1.6}, {"invented": 1}):
        reasons = []
        assert n.normalize_proposal(dict(raw, hard_constraints=bad), prefs, programs,
                                    on_reject=reasons.append) is None
        assert reasons == ["hard_constraints"]
    assert n.normalize_proposal(dict(raw, candidate_id="absent"), prefs, programs) is None
    assert n.normalize_proposal(dict(raw, custom_edit_program=programs["lean"]), prefs, programs) is None


def test_v52_custom_measured_program_joins_common_candidates(experiment, tmp_path, monkeypatch):
    _, _, _, measured, _ = experiment
    cases = n.scenarios()
    case = cases[5]
    original = n._mock_extract
    program = n._program(case.base_graph, dict(
        root_truss="Q355B", root=(140, 80, 5), deck_walkway="6082-T6",
        web_topology=("warren", "x_brace", "warren")))
    wire = n._wire(program)
    assert all(n._proposal_ops(wire) != n._proposal_ops(n._wire(p)) for p in n._menu(case).values())

    def offer(prompt):
        if len(prompt["messages"]) == 1:
            return original(prompt)
        assert "section_material" in prompt["primitives"]
        return dict(n.extract_preferences(prompt["messages"]), custom_edit_program=wire)

    monkeypatch.setattr(n, "_mock_extract", offer)
    with budget.BudgetGuard(tmp_path, max_api_calls=3, mock_llm=True, model="offline") as guard:
        # Reuse only the already measured menu. The custom graph must be computed here.
        guard.measurements.update(measured)
        group = n.negotiate_scenario(guard, case, probes=n.obstacle_probes(cases))
        trial = group[-1]
        assert trial["status"] == n.STATUS_PASS and not trial["proposal_rejections"]
        first, second = trial["preference_turns"]
        assert first["weights"]["fab_hours"] > second["weights"]["fab_hours"]
        assert second["custom_edit_program"] == wire and second["candidate_id"].startswith("custom_")
        row = next(r for r in trial["candidates"] if r["candidate_id"] == second["candidate_id"])
        assert row["measurement_id"] not in measured and row["measurement_id"] in guard.measurements
        assert row["edit_program"] == wire and row["physical_states"] > 0
        assert all(row in t["candidates"] and t["normative_review"]["pack_count"] == 18 for t in group)
        assert row["feasible"] and row["native_input_preflight"] == "PASS"
        assert "Q460C" not in row["materials"].values()
        assert row["candidate_id"] in trial["pareto_frontier"]
        assert guard.summary()["http_attempts"] == 0
    prefs = n.extract_preferences(case.messages)
    programs = {k: n._wire(p) for k, p in n._menu(case).items()}
    for invalid in (dict(wire, engineering_release=True), dict(wire, score=0), {"ops": []},
                    dict(wire, ops=wire["ops"]*2)):
        assert n.normalize_proposal(dict(prefs, custom_edit_program=invalid), prefs, programs) is None


def test_v51_select_accepts_only_frontier_and_optional_false():
    case = n.scenarios()[5]
    prefs = n.extract_preferences(case.messages)
    turns = [dict(candidate_id="initial", weights=prefs["weights"])]
    rows = [dict(candidate_id=name, feasible=True, failures=[], objectives=dict.fromkeys(n.OBJECTIVES, 1.))
            for name in ("initial", "front")]

    class Choice:
        def call(self, *args, normalize, **kwargs):
            return normalize(self.reply)

    guard = Choice()
    for data in ({"candidate_id": "front"}, {"candidate_id": "front", "engineering_release": False}):
        guard.reply = data
        assert n._choose_measured(guard, case, turns, rows, rows[1:]) == "front"
    for data in ({"candidate_id": "initial"}, {"candidate_id": "other"}, {}, None,
                 {"candidate_id": "front", "score": 0},
                 *({"candidate_id": "front", "engineering_release": flag} for flag in (True, None, 0, "false"))):
        guard.reply = data
        assert n._choose_measured(guard, case, turns, rows, rows[1:]) is None


def test_authoritative_module_routing_and_vendor_neutrality():
    prefix = n.__package__
    assert n.GRAMMAR_SOURCE == "v5_unified.grammar"
    grammar = sys.modules[prefix + ".grammar"]
    clearance = sys.modules[prefix + ".obstacle_reconfig"]
    assert n.compile_edit_program is grammar.compile_edit_program
    assert n.parse_edit_program is grammar.parse_edit_program
    assert n.evaluate_3d_obstacles is clearance.evaluate_3d_obstacles
    assert n.synthesize_obstacle_avoidance_ops is clearance.synthesize_obstacle_avoidance_ops
    assert prefix + "._track3_fallback" not in sys.modules
    for source in (Path(__file__), Path(budget.__file__), Path(n.__file__), Path(runner.__file__),
                   Path(grammar.__file__), Path(clearance.__file__)):
        assert not find_vendor_markers(source.read_text("utf-8"))


def test_shared_modules_take_precedence_without_silent_partial_fallback(monkeypatch):
    """Exercise the import boundary alone, without pretending to run the other track."""
    prefix = n.__package__
    grammar = ModuleType(prefix + ".grammar")
    obstacle = ModuleType(prefix + ".obstacle_reconfig")
    for name in ("parse_edit_program", "compile_edit_program", "GraphEditOp", "GraphEditProgram"):
        setattr(grammar, name, object())
    for name in ("evaluate_3d_obstacles", "synthesize_obstacle_avoidance_ops", "ObstacleBox3D"):
        setattr(obstacle, name, object())
    monkeypatch.setitem(sys.modules, grammar.__name__, grammar)
    monkeypatch.setitem(sys.modules, obstacle.__name__, obstacle)

    def load_engine():
        spec = importlib.util.spec_from_file_location(prefix + "._routing_probe", n.__file__)
        probe = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, probe)
        spec.loader.exec_module(probe)
        return probe

    module = load_engine()
    assert module.GRAMMAR_SOURCE == "v5_unified.grammar"
    assert module.compile_edit_program is grammar.compile_edit_program
    assert module.evaluate_3d_obstacles is obstacle.evaluate_3d_obstacles
    monkeypatch.setitem(sys.modules, obstacle.__name__, None)
    with pytest.raises(ModuleNotFoundError):
        load_engine()
    monkeypatch.setitem(sys.modules, obstacle.__name__, obstacle)
    monkeypatch.setitem(sys.modules, grammar.__name__, None)
    with pytest.raises(ModuleNotFoundError):
        load_engine()


def test_obstacle_interaction_and_finite_z():
    case = n.scenarios()[4]
    start = case.base_graph
    tray, parapet = case.obstacles

    def clear(g, boxes):
        return n._obstacle_passed(n.evaluate_3d_obstacles(g, boxes))

    assert not clear(start, (tray,))
    assert not clear(start, (parapet,))
    assert clear(start, (replace(tray, z_min_mm=2200, z_max_mm=2500),))
    assert not clear(replace(start, tower_width_mm=1200.), case.obstacles)
    assert not clear(replace(start, portal_stays="none"), case.obstacles)
    assert clear(replace(start, tower_width_mm=1200., portal_stays="none"), case.obstacles)


def test_cli_modes_and_budget_zero(tmp_path):
    parser = budget.common_parser("test", runner.MAX_CALLS)
    for mode in ([], ["--live-llm", "--mock-llm"]):
        with pytest.raises(SystemExit):
            parser.parse_args(["--output-dir", str(tmp_path), *mode])
    args = parser.parse_args(["--output-dir", str(tmp_path), "--live-llm"])
    assert not args.mock_llm and args.max_api_calls == 48 and args.model == "gpt-6-astra"
    result = runner.run(tmp_path, max_api_calls=0, model="offline-model-B")
    assert result["status"] == "budget_exhausted" and result["pending"] == "V5-N01"
    assert result["budget"]["model"] == "offline-model-B"
    assert result["budget"]["calls_used"] == result["budget"]["physical_measurements"] == 0
    assert not result["trials"] and result["native_handoff_count"] == 0
    with pytest.raises(budget.LedgerError):
        runner.run(tmp_path, max_api_calls=0, model="offline-model-C")


def test_study_refuses_replay_across_material_price_changes(tmp_path, monkeypatch):
    first = runner.run(tmp_path, max_api_calls=0)
    assert len(first["materials_sha256"]) == 64
    original = dsl.Level3Graph.registry

    def changed_price(graph):
        stock = original(graph)
        grade = stock["Q355B"]
        stock["Q355B"] = replace(grade, price_rmb_per_kg=grade.price_rmb_per_kg + 1)
        return stock

    monkeypatch.setattr(dsl.Level3Graph, "registry", changed_price)
    with pytest.raises(budget.LedgerError):
        runner.run(tmp_path, max_api_calls=0)


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    root = tmp_path_factory.mktemp("negotiation")
    ledger = root / "v5_negotiation.jsonl"
    partial = runner.run(root, max_api_calls=1, mock_llm=True)
    assert partial["status"] == "budget_exhausted" and partial["budget"]["calls_used"] == 1
    prefix = ledger.read_bytes()
    assert runner.main(["--mock-llm", "--output-dir", str(root)]) == 0
    assert ledger.read_bytes().startswith(prefix)
    report = json.loads((root / "v5_negotiation_results.json").read_bytes())
    handoff = json.loads((root / "v5_native_handoff_candidates.json").read_bytes())
    rows = [json.loads(line) for line in ledger.read_bytes().splitlines()]
    measurements = {r["identity"]: r["result"] for r in rows if r["event"] == "measurement"}
    trials = {(t["case_id"], t["arm"]): t for t in report["trials"]}
    return root, report, trials, measurements, handoff


def test_real_cut_and_physics_objectives(experiment):
    _, _, trials, measurements, _ = experiment
    row = trials["V5-N01", n.NEGOTIATOR]["selected"]
    m = measurements[row["measurement_id"]]
    graph = n.restore_level3_graph(m["vehicle_spec"])
    layout, shop = dsl.fabricate(graph)
    items = reconstruct.analysis_takeoff(shop["parts"])
    v = n.evaluate_multi_objective(graph, m)
    assert set(v) == set(n.OBJECTIVES) and v == row["objectives"]
    assert v["mass_kg"] == pytest.approx(sum(p["total_mass_kg"] for p in items))
    assert v["mass_kg"] == pytest.approx(m["mass_kg"])
    assert v["cost_rmb"] == pytest.approx(objectives_v2.f1_procurement_transport_rmb(graph, items, layout)["rmb"])
    assert v["fab_hours"] == pytest.approx(objectives_v2.f2_fab_maint_hours(graph, items)["hours"])
    assert v["disturbance_risk"] == objectives_v2.f3_disturbance_risk(m["ratios"])
    assert v["buckling_lambda"] == min(m["kg_by_state"].values()) >= 2.2
    for bad in (dict(m, mass_kg=1), dict(m, structural_graph_sha256="foreign"), dict(m, ratios={}),
                dict(m, lambda_cr=m["lambda_cr"] + .01), dict(m, ratios={"strength": .1})):
        with pytest.raises(ValueError):
            n.evaluate_multi_objective(graph, bad)


def test_m2_screen_and_signed_envelope_keep_their_own_physics(experiment):
    _, _, trials, measurements, _ = experiment
    base = trials["V5-N01", n.NEGOTIATOR]["candidates"][0]
    signed = measurements[base["measurement_id"]]
    graph = n.restore_level3_graph(signed["vehicle_spec"])
    layout, _, items, model, _ = n.mechanics.prepare(graph)
    metrics, _, _ = n.mechanics.analyze(graph, model)
    vector = n.evaluate_multi_objective(graph, metrics)
    assert vector["cost_rmb"] == objectives_v2.f1_procurement_transport_rmb(graph, items, layout)["rmb"]
    assert vector["fab_hours"] == objectives_v2.f2_fab_maint_hours(graph, items)["hours"]
    risk = objectives_v2.f3_disturbance_risk(objectives_v2.utilization(graph, metrics))
    assert vector["disturbance_risk"] == risk
    assert vector["buckling_lambda"] == pytest.approx(signed["ritz_audit"])
    assert base["objectives"]["buckling_lambda"] == signed["lambda_cr"]
    assert base["objectives"]["buckling_lambda"] != pytest.approx(vector["buckling_lambda"])
    assert base["objectives"]["mass_kg"] == pytest.approx(vector["mass_kg"])


def test_three_arms_same_physics_gates_front_and_no_fabrication(experiment):
    _, report, trials, measurements, _ = experiment
    assert report["status"] == "complete" and report["mode"] == "mock"
    assert report["budget"]["completed_trials"] == len(trials) == 24
    assert report["budget"]["physical_measurements"] == len(measurements)
    assert report["distinct_physical_designs"] == len({m["physics_sha256"] for m in measurements.values()})
    assert report["distinct_physics_inputs"] == len({m["analysis_input_sha256"] for m in measurements.values()})
    assert report["budget"]["http_attempts"] == 0
    assert report["budget"]["calls_used"] == 14
    assert report["budget"]["statuses"] == {"ok": 14}
    for case in n.scenarios():
        group = [trials[case.case_id, a] for a in n.ARMS]
        rows = group[0]["candidates"]
        assert all(t["candidates"] == rows and t["normative_review"]["pack_count"] == 18 for t in group)
        for row in rows:
            m = measurements[row["measurement_id"]]
            assert m["objectives"] == row["objectives"]
            assert m["physics_sha256"] == row["physics_sha256"]
            assert m["analysis_input_sha256"] == row["analysis_input_sha256"]
            assert m["engineering_release"] is False
            assert m["states"] == len(m["kg_by_state"]) == m["reactions"]["states"] > 0
            assert m["kg_method"] == "full_dof_signed_kg" and m["clearance_states"] == m["states"] + 1
            assert m["reactions"]["max_residual_error_kn"] <= 1.e-5
            assert row["feasible"] == (not row["failures"])
        valid = [r for r in rows if r["feasible"]]
        expected = {r["candidate_id"] for r in valid if not any(
            n.dominates(other["objectives"], r["objectives"]) for other in valid)}
        for t in group:
            assert set(t["pareto_frontier"]) == expected
            assert sorted(t["evaluation_order"]) == sorted(r["candidate_id"] for r in rows)
            if case.case_id in ("V5-N07", "V5-N08"):
                assert not t["selected"] and not valid and t["scalarized_regret"] is None
                continue
            assert t["status"] == n.STATUS_PASS
            assert t["selected"]["candidate_id"] in expected
            assert t["scalarized_regret"] >= 0 and t["hypervolume"] > 0
            assert t["tradeoff_card"]["explanation_zh"]
            assert t["tradeoff_card"]["objective_deltas"] == {
                k: t["selected"]["objectives"][k] - t["baseline"][k] for k in n.OBJECTIVES}
            assert t["selected"]["objectives"]["buckling_lambda"] >= t["targets"]["buckling_lambda_min"]
        if case.case_id in ("V5-N01", "V5-N02", "V5-N06"):
            thin = next(r for r in rows if r["candidate_id"] == "thin")
            assert "strength" in thin["physics_failures"] and not thin["feasible"]


def test_measured_lightweight_cost_wind_and_preference_reversal(experiment):
    _, _, trials, measurements, _ = experiment
    first, second, coast, reversal = [trials["V5-N0" + i, n.NEGOTIATOR] for i in "1236"]
    assert first["selected"]["materials"]["deck_walkway"] == "6082-T6"
    assert first["selected"]["objectives"]["mass_kg"] <= first["baseline"]["mass_kg"] * .92
    assert any(op["field"] in {"root", "outer", "web", "tie"} for op in first["selected"]["edit_program"]["ops"])
    assert second["selected"]["objectives"]["mass_kg"] <= 1.06 * second["baseline"]["mass_kg"]
    for key in ("cost_rmb", "fab_hours"):
        assert second["selected"]["objectives"][key] < second["baseline"][key]
    before, after = (r["fabrication_estimate"] for r in (second["candidates"][0], second["selected"]))
    assert before["service_visits"] == after["service_visits"] == 10
    for key in ("shop_h", "service_h", "seam_mm"):
        assert after["labor"][key] < before["labor"][key]
    assert sum(after["cost_components_rmb"].values()) == pytest.approx(second["selected"]["objectives"]["cost_rmb"])
    assert after["labor"]["shop_h"] + after["labor"]["service_h"] == second["selected"]["objectives"]["fab_hours"]
    assert coast["selected"]["objectives"]["buckling_lambda"] >= coast["targets"]["buckling_lambda_min"] == 4
    c = measurements[coast["selected"]["measurement_id"]]["cad_summary"]["coating"]
    assert c["iso_class"] == "C5" and c["coating_standard"] == "JT/T 722—2023" and c["dft_min_um"] == 320
    before, after = reversal["preference_turns"]
    assert before["weights"]["fab_hours"] > before["weights"]["mass_kg"]
    assert after["weights"]["mass_kg"] > after["weights"]["fab_hours"]
    assert before["candidate_id"] != after["candidate_id"]
    assert reversal["evaluation_order"][1] == after["candidate_id"]
    initial = next(r for r in reversal["candidates"] if r["candidate_id"] == before["candidate_id"])
    assert initial["objectives"]["fab_hours"] < reversal["selected"]["objectives"]["fab_hours"]
    assert reversal["selected"]["objectives"]["mass_kg"] < reversal["baseline"]["mass_kg"]
    assert "Q460C" not in reversal["selected"]["materials"].values()


def test_same_structure_different_wind_requires_distinct_analysis_inputs(experiment):
    _, _, trials, measurements, _ = experiment
    cases = [trials["V5-N0" + i, n.NEGOTIATOR]["candidates"][0] for i in "53"]
    ordinary, coast = cases
    assert ordinary["physics_sha256"] == coast["physics_sha256"]
    assert ordinary["measurement_id"] != coast["measurement_id"]
    assert ordinary["analysis_input_sha256"] != coast["analysis_input_sha256"]
    assert ordinary["objectives"]["buckling_lambda"] != coast["objectives"]["buckling_lambda"]
    assert [measurements[c["measurement_id"]]["vehicle_spec"]["bridge"]["park_pa"] for c in cases] == [800, 1000]


@pytest.mark.parametrize("case_id,count", [("V5-N04", 1), ("V5-N05", 2)])
def test_obstacles_require_real_graph_changes(experiment, case_id, count):
    _, _, trials, measurements, _ = experiment
    t = trials[case_id, n.NEGOTIATOR]
    base, winner = t["candidates"][0], t["selected"]
    assert not base["obstacles_passed"] and all(c["witness_overlap_mm3"] > 0 for c in base["obstacle_checks"])
    assert len(winner["obstacle_checks"]) == len(t["obstacles"]) == count
    assert all(c["passed"] and c["loaded_lower_mm"] >= c["required_mm"] == 60
               and c["states"] == winner["physical_states"] + 1 for c in winner["obstacle_checks"])
    m = measurements[winner["measurement_id"]]
    assert m["cad_summary"]["manifest_sha256"] and m["verified"]
    graph = n.restore_level3_graph(m["vehicle_spec"])
    assert graph.interface_lock and graph.tower_width_mm < 1500
    if count == 1:
        duct, = t["obstacles"]
        assert duct["y_max_mm"] - duct["y_min_mm"] == 220
        geometry_only = next(c for c in t["candidates"] if c["candidate_id"] == "avoid")
        assert geometry_only["obstacles_passed"] and geometry_only["failures"] == ["cost_rmb_max"]
        assert winner["objectives"]["cost_rmb"] <= t["targets"]["cost_rmb_max"]
        assert graph.clash_clear_tower and dict(graph.zones)["root_truss"] == "Q355B"
    else:
        assert len(graph.rails.positions) == 3 and graph.bridge.height >= 4000
        assert graph.portal_stays != n.scenarios()[4].base_graph.portal_stays


def test_infeasible_options_are_grounded_counterfactuals_only(experiment):
    _, _, trials, measurements, handoff = experiment
    for arm in n.ARMS:
        veto = trials["V5-N07", arm]
        assert not veto["physics_evaluations"] and not veto["wasted_evals"]
        conflict = trials["V5-N08", arm]
        assert conflict["status"] == n.STATUS_NEEDS_USER_DECISION
        card = conflict["tradeoff_card"]
        assert set(card["binding_constraints"]) >= {"mass_kg_max", "cost_rmb_max", "obstacle_clearance",
                                                    "locked_obstacle", "locked_assembly"}
        assert len(card["options"]) == 2
        assert {x["retain_locked_assembly"] for x in card["options"]} == {False, True}
        for option in card["options"]:
            obj = measurements[option["measurement_id"]]["objectives"]
            assert option["objectives"] == obj and option["original_constraints_met"] is False
            assert option["requires_owner_approval"] is True
            assert option["mass_shortfall_kg"] == obj["mass_kg"] - conflict["targets"]["mass_kg_max"] > 0
            assert option["cost_shortfall_rmb"] == obj["cost_rmb"] - conflict["targets"]["cost_rmb_max"] > 0
            assert option["relocated_obstacles"] != conflict["obstacles"]
            assert all(c["passed"] for c in option["obstacle_checks"])
    assert not {"V5-N07", "V5-N08"}.intersection(c["case_id"] for c in handoff["candidates"])


def test_native_handoff_schema_and_recompile_every_shortlisted_graph(experiment):
    _, report, trials, _, handoff = experiment
    assert handoff["stage"] == 3 and handoff["schema"] == "V5-NATIVE-HANDOFF-1"
    assert report["handoff_sha256"] == budget.digest(handoff)
    assert handoff["ledger_sha256"] == report["budget"]["ledger_sha256"]
    assert {c["case_id"] for c in handoff["candidates"]} == {f"V5-N{i:02d}" for i in range(1, 7)}
    for c in handoff["candidates"]:
        choice = trials[c["case_id"], n.NEGOTIATOR]["selected"]
        assert c["graph_type"] == "Level3Graph" and c["measurement_id"] == choice["measurement_id"]
        assert c["analysis_input_sha256"] == choice["analysis_input_sha256"]
        assert c["fabrication_estimate"] == choice["fabrication_estimate"]
        assert c["objectives"] == choice["objectives"] and c["obstacle_checks"] == choice["obstacle_checks"]
        assert not c["native_fea_verified"] and not c["native_cad_verified"]
        assert all(c["hard_gates"].values()) and c["buckling"]["screened"] is False
        by_state = c["buckling"]["by_state"]
        assert len(by_state) == c["buckling"]["evaluated_states"] == choice["physical_states"]
        assert by_state[c["buckling"]["critical_case"]] == min(by_state.values()) == c["objectives"]["buckling_lambda"]
        screen = c["cad_summary"]["design_screen"]
        assert screen["status"] == "UNVERIFIED" and "park_above_site_m_s" in screen["unverified"]
        assert screen["passed"]["guard_height_mm"] >= 1200
        assert screen["passed"]["park_wind_pa"] == c["bridge_spec"]["park_pa"]
        assert screen["passed"]["coating_dft_um"] == c["cad_summary"]["coating"]["dft_min_um"]
        assert n.verify_native_inputs(c)
    missing = deepcopy(handoff["candidates"][0])
    missing["buckling"]["by_state"].pop(missing["buckling"]["critical_case"])
    del missing["candidate_sha256"]
    with pytest.raises(ValueError, match="constraints"):
        n.verify_native_inputs(dict(missing, candidate_sha256=budget.digest(missing)))
    modified = deepcopy(handoff["candidates"][0])
    modified["vehicle_spec"]["root"][0] += 20
    with pytest.raises(ValueError, match="altered"):
        n.verify_native_inputs(modified)
    altered = deepcopy(handoff["candidates"][4])
    altered["obstacle_checks"][0]["loaded_lower_mm"] = 0
    del altered["candidate_sha256"]
    with pytest.raises(ValueError, match="constraints"):
        n.verify_native_inputs(dict(altered, candidate_sha256=budget.digest(altered)))
    fake_price = deepcopy(handoff["candidates"][0])
    fake_price["objectives"]["cost_rmb"] -= 10000
    del fake_price["candidate_sha256"]
    with pytest.raises(ValueError, match="replay mismatch"):
        n.verify_native_inputs(dict(fake_price, candidate_sha256=budget.digest(fake_price)))


def test_rejected_language_output_cannot_inherit_a_baseline_pick(experiment, tmp_path, monkeypatch):
    _, _, _, measured, _ = experiment
    monkeypatch.setattr(n, "_mock_extract", lambda prompt: {"invented_cost": 0})
    monkeypatch.setattr(n, "measure_graph", _deny)
    cases = n.scenarios()
    with budget.BudgetGuard(tmp_path, max_api_calls=1, mock_llm=True) as guard:
        guard.measurements.update(measured)
        rule, fixed, model = n.negotiate_scenario(guard, cases[0], probes=n.obstacle_probes(cases))
        assert rule["status"] == fixed["status"] == n.STATUS_PASS
        assert model["status"] == "INVALID_PROPOSAL" and not model["selected"]
        assert model["scalarized_regret"] is None and n.native_handoff(model, measured) is None
        assert guard.summary()["statuses"] == {"invalid_action": 1}


def test_csv_chain_replay_and_tamper_rejection(experiment, tmp_path, monkeypatch):
    root, report, trials, _, _ = experiment
    name = "v5_negotiation"
    events = root / (name + ".jsonl")
    marker = root / (name + ".head")
    previous = budget.ZERO
    lines = events.read_bytes().splitlines()
    for index, line in enumerate(lines):
        record = json.loads(line)
        assert record["seq"] == index and record["previous"] == previous
        assert line == budget.checked_json(record).encode("utf-8")
        previous = record.pop("sha256")
        assert previous == hashlib.sha256(budget.canonical(record).encode("utf-8")).hexdigest()
        assert record["engineering_release"] is False
    assert previous == report["budget"]["ledger_sha256"]
    assert json.loads(marker.read_bytes()) == dict(lines=len(lines), sha256=previous, engineering_release=False)
    with (root / "v5_pareto_frontier.csv").open(encoding="utf-8", newline="") as source:
        data = list(csv.DictReader(source))
    assert len(data) == sum(len(t["pareto_frontier"]) for t in trials.values())
    for row in data:
        trial = trials[row["case_id"], row["arm"]]
        assert row["candidate_id"] in trial["pareto_frontier"] and row["engineering_release"] == "false"
        point = next(c for c in trial["candidates"] if c["candidate_id"] == row["candidate_id"])
        assert row["analysis_input_sha256"] == point["analysis_input_sha256"]
        assert all(float(row[k]) == point["objectives"][k] for k in n.OBJECTIVES)
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.suffix != ".lock"}
    assert "证据边界" in before["v5_negotiation_report.md"].decode("utf-8")
    assert all(not find_vendor_markers(data.decode("utf-8")) for data in before.values())
    monkeypatch.setattr(n, "measure_graph", _deny)
    monkeypatch.setattr(n, "_mock_extract", _deny)
    runner.run(root)
    assert before == {p.name: p.read_bytes() for p in root.iterdir() if p.suffix != ".lock"}
    (tmp_path / marker.name).write_bytes(marker.read_bytes())
    damaged = events.read_bytes().replace(b'"seq":1,', b'"seq":9,', 1)
    assert damaged != events.read_bytes()
    (tmp_path / events.name).write_bytes(damaged)
    with pytest.raises(budget.LedgerError):
        runner.run(tmp_path)
