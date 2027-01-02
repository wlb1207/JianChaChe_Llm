"""Independent V5.2 holdout. Only the proposer is mocked. Real local physics is mandatory.

Optional V52_BLIND_PHYSICS_CACHE_DIR points to a completed run outside basetemp.
Only sealed, role-matched measurement journals are copied. All decisions are fresh.
"""
from contextlib import ExitStack
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import socket

import pytest

from IntelligentDesignEngine.deep_span.l4_benchmark import llm_budget_guard as ledger
from IntelligentDesignEngine.deep_span.l4_causal import PrefixLeakageError
from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.v5_unified import blind6, cohort15
from IntelligentDesignEngine.deep_span.v5_unified import dual_loop as loop
from IntelligentDesignEngine.deep_span.v5_unified import run_v5_evolution as evolution
from IntelligentDesignEngine.deep_span.v5_unified import run_v52_blind6 as runner
from IntelligentDesignEngine.deep_span.v5_unified.objectives_intent import INTENT_PRESETS, intent_utility, resolve_intent


@pytest.fixture(scope="module", autouse=True)
def offline():
    def denied(*args, **kwargs):
        pytest.fail("An offline blind trial attempted network access")

    with pytest.MonkeyPatch.context() as patch:
        for obj, key in ((ledger, "_request_once"), (socket, "create_connection"),
                         (socket.socket, "connect"), (socket.socket, "connect_ex")):
            patch.setattr(obj, key, denied)
        yield


def test_disjoint_ids_spans_envelopes_and_geometry(tmp_path):
    dev, original = cohort15.cohort()
    cases = blind6.cohort()
    assert tuple(c.spec.name for c in cases) == tuple(f"V52-BLIND{i:02}" for i in range(1, 7))
    all_cases = (*dev, *original, *cases)
    assert len(all_cases) == 25
    for key in (lambda c: c.spec.name, lambda c: c.spec.bridge.span,
                lambda c: c.envelope.envelope_sha256, lambda c: cohort15.surveys.geometry_id(c.envelope)):
        assert len({key(c) for c in all_cases}) == 25
    assert {c.envelope.rails for c in cases} == {2, 3, 4}
    assert all(25 <= c.envelope.span_m <= 45 for c in cases)
    assert {"deep_fishbelly", "streamlined_wind_nose", "obstacle_duct"} <= {c.mesh["stratum"] for c in cases}
    assert any(len(c.obstacles) == 2 for c in cases)
    assert all(box.clearance_margin_mm >= 60 for c in cases for box in c.obstacles)
    assert any(c.corrosion_env == "C5" and c.spec.bridge.work_pa >= 350 and c.spec.bridge.park_pa >= 1000
               for c in cases)
    with pytest.raises(PrefixLeakageError):
        blind6.assert_disjoint((original[0], *cases[1:]))
    renamed = replace(cases[0], envelope=replace(cases[0].envelope,
                      polyline=original[0].envelope.polyline, obstacles=original[0].envelope.obstacles,
                      rail_seats_mm=original[0].envelope.rail_seats_mm))
    with pytest.raises(PrefixLeakageError):
        blind6.assert_disjoint((renamed, *cases[1:]))
    with blind6.BlindPhysicsCache(tmp_path, workers=1) as cache:
        assert cache.guard.path.name != "v5_physics_cache.jsonl"
        with pytest.raises(ValueError, match="Foreign survey"):
            cache.read(original[0], original[0].spec)


def test_live_is_explicit_and_budget_is_bounded(tmp_path, monkeypatch):
    base = ["--output-dir", str(tmp_path)]
    for extra in (["--live", "--mock-llm"], ["--live", "--max-api-calls", "211"],
                  ["--live", "--max-api-calls", "-1"]):
        with pytest.raises(SystemExit) as error:
            runner.main(base + extra)
        assert error.value.code == 2
    for cap in (211, -1, True, 1.5):
        with pytest.raises(ValueError, match="hard cap"):
            runner.run(tmp_path, mock_llm=False, max_api_calls=cap)
    captured = []

    def capture(**options):
        captured.append(options)
        raise StopIteration

    monkeypatch.setattr(runner, "run", capture)
    for extra in ([], ["--mock-llm"], ["--live", "--model", "test-model", "--max-api-calls", "17"]):
        with pytest.raises(StopIteration):
            runner.main(base + extra)
    assert [c["mock_llm"] for c in captured] == [True, True, False]
    assert captured[0]["max_api_calls"] == 210 and captured[-1]["max_api_calls"] == 17
    assert captured[-1]["model"] == "test-model" and not list(tmp_path.iterdir())


def test_total_cap_counts_other_intents_and_failed_calls_on_reopen(tmp_path, monkeypatch):
    dispatched = []

    def transport(system, user, model):
        dispatched.append(model)
        return None, {}

    monkeypatch.setattr(ledger, "_request_once", transport)
    plan = {name: [1] for name in runner.INTENTS}

    def call(guard, turn):
        return guard.call("arm", "case", turn, system="test", prompt={}, mock=None, normalize=lambda x: x)

    with ExitStack() as stack:
        guards = runner._decision_guards(stack, tmp_path, plan, {"call_cap": 5}, False, "test-model", 2)
        for i, (_, guard) in enumerate(guards):
            if i < 2:
                assert call(guard, 1) is None
                assert guard.summary()["statuses"] == {"invalid_action": 1}
            else:
                with pytest.raises(ledger.BudgetExhaustedError):
                    call(guard, 1)
    with ExitStack() as stack:
        _, first = next(runner._decision_guards(stack, tmp_path, plan, {"call_cap": 5}, False, "test-model", 2))
        assert call(first, 1) is None
        with pytest.raises(ledger.BudgetExhaustedError):
            call(first, 2)
    assert dispatched == ["test-model", "test-model"]


def _seed_measurements(source, private, purpose):
    directory = private / purpose
    guard = (cohort15.PhysicsCache(directory, workers=1) if purpose == "development" else
             blind6.BlindPhysicsCache(directory, workers=1, purpose=purpose)).guard
    journal = source / purpose / guard.path.name
    head = journal.with_suffix(".head")
    if not journal.exists() and not head.exists():
        return False
    if not journal.is_file() or not head.is_file():
        raise ledger.LedgerError("Incomplete blind measurement journal")
    with journal.open("rb") as stream:
        if json.loads(stream.readline())["config"] != guard.config:
            return False
    directory.mkdir(parents=True)
    for path in (journal, head):
        shutil.copyfile(path, directory / path.name)
    allowed = cohort15.DEV_IDS if purpose == "development" else blind6.BLIND_IDS
    with guard:
        if (guard.calls or guard.trials or guard.head_path.read_bytes() != head.read_bytes()
                or any(row["bridge_id"] not in allowed for row in guard.measurements.values())):
            raise ledger.LedgerError("Foreign or non-physical blind cache entries")
    return True


def test_private_cache_is_role_bound_and_tamper_evident(tmp_path):
    source = tmp_path / "source"
    with blind6.BlindPhysicsCache(source / "search", workers=1) as cache:
        journal = cache.guard.path
        with pytest.raises(ValueError, match="own journal"):
            blind6.qualification(cache)
    assert _seed_measurements(source, tmp_path, "search")
    wrong = source / "qualification"
    wrong.mkdir()
    for path in (journal, journal.with_suffix(".head")):
        shutil.copyfile(path, wrong / path.name)
    assert not _seed_measurements(source, tmp_path, "qualification")
    with journal.open("ab") as stream:
        stream.write(b"{}\n")
    with pytest.raises(ledger.LedgerError):
        _seed_measurements(source, tmp_path / "fresh", "search")


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    root = tmp_path_factory.mktemp("independent_v52")
    if source := os.getenv("V52_BLIND_PHYSICS_CACHE_DIR"):
        for purpose in ("development", "qualification", "search"):
            _seed_measurements(Path(source), root, purpose)
    original = evolution.mock_proposal
    seen = []

    def observed(prompt):
        encoded = ledger.checked_json(prompt)
        assert not any(x in encoded for x in ("qualification", "witness", "physics_cache", "certificate_edits"))
        assert not any(bid in encoded for bid in (*cohort15.TEST_IDS, *cohort15.DEV_IDS))
        assert all(k == prompt["current"]["name"] or k not in encoded for k in blind6.BLIND_IDS)
        assert prompt["engineering_release"] is False
        seen.append((prompt["current"]["name"], prompt["intent"]["name"]))
        return original(prompt)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(evolution, "mock_proposal", observed)
        result = runner.run(root, workers=2)
    assert set(seen) == {(bid, name) for bid in blind6.BLIND_IDS
                         for name in (runner.INTENTS if bid in blind6.REPRESENTATIVES else ("balanced",))}
    assert result["http_attempts"] == 0 and result["engineering_release"] is False
    assert result["mode"] == "mock" and result["mock_llm"] and result["model"] == "offline"
    assert result["calls_used"] == sum(b["calls_used"] for b in result["budgets"].values())
    assert result["ledger_sha256"] == ledger.digest({k: b["ledger_sha256"] for k, b in result["budgets"].items()})
    assert json.loads((root/"v52_blind6_results.json").read_bytes()) == json.loads(ledger.checked_json(result))
    return root, result


def test_independent_qualification_and_trial_budgets(experiment):
    root, result = experiment
    receipts = result["qualification"]
    assert len(receipts) == 6 and len(result["trials"]) == 12 + 3*len(blind6.REPRESENTATIVES)
    journals = [root/name/"v52_blind_physics.jsonl" for name in ("qualification", "search")]
    assert all(p.is_file() for p in journals) and not journals[0].samefile(journals[1])
    assert result["physics"]["shared_baselines"] == 6
    assert result["physics"]["cache_hits_this_run"] >= 6
    observations = {r["bridge_id"]: r["baseline_physics_sha256"] for r in receipts}
    assert all(r["initial_failures"] and r["witness_hard_gates_passed"] and r["dfm_passed"]
               and r["cad_error_count"] == 0 and r["norm_packs"] == 18
               and r["states"] == 216 and r["clearance_states"] == 217 for r in receipts)
    for receipt in receipts:
        if receipt["obstacle_count"]:
            assert receipt["min_obstacle_clearance_mm"] >= 60
    for trial in result["trials"]:
        assert trial["arm"] in runner.ARMS and trial["slots_used"] == trial["eval_budget"] == 6
        assert trial["trace"][0]["metrics_after"]["physics_sha256"] == observations[trial["case_id"]]
        selected = trial["selected_metrics"]
        assert trial["feasible"] and selected["hard_floor_passed"] and not selected["failures"]
        assert selected["dfm_passed"] and selected["cad_preflight_ok"] and selected["cad_error_count"] == 0
        assert selected["norms_passed"] and selected["norm_packs"] == 18 and selected["obstacle_passed"]
        assert selected["seat_kn"] > 0 and selected["rail_kn"] >= 6 and max(selected["ratios"].values()) <= 1
        assert selected["engineering_release"] is False
        assert trial["llm_calls"] <= evolution.V52_CALL_CAP[trial["arm"]]
        if trial["arm"] == evolution.RULE:
            assert trial["memory"] is None and trial["llm_calls"] == 0
        else:
            assert trial["trace"][1]["observations"] == 9
            assert trial["trace"][1]["loop_mode"] == loop.OUTER_LOOP_LLM_CAUSAL
        for event in trial["trace"]:
            if not event["evaluated"]:
                continue
            row = event["metrics_after"]
            assert row["hard_gates_passed"] == row["hard_floor_passed"] == (not row["failures"])
            if event["loop_mode"] == loop.INNER_LOOP_PIGP_LOCAL:
                assert "llm_turn" not in event and event["screen"]["champion"]["p_safe"] >= 1-event["alpha"]
                if event["accepted"]:
                    assert row["hard_floor_passed"] and event["actual_utility_delta"] < -1.e-4
    for f in [Path(__file__), Path(runner.__file__), Path(blind6.__file__),
              root/"v52_blind6_report.md", root/"v52_blind6_results.json"]:
        assert not find_vendor_markers(f.read_text("utf8"))


def test_all_selected_designs_replay_on_their_own_loaded_survey(experiment):
    _, result = experiment
    surveys = {c.spec.name: c for c in blind6.cohort()}
    assert len(result["selected_clearance"]) == len(result["trials"])
    for record, trial in zip(result["selected_clearance"], result["trials"], strict=True):
        assert record["case_id"] == trial["case_id"] and record["arm"] == trial["arm"]
        assert record["intent"] == trial["intent"]["name"] and record["selected_slot"] == trial["selected_slot"]
        case = surveys[trial["case_id"]]
        audit = record["audit"]
        assert audit["engineering_release"] is record["engineering_release"] is False
        assert audit["all_static_design_cases_covered"] and not audit["dynamic_travel_sweep_covered"]
        assert audit["states"] == len(set(audit["case_ids"])) == 216
        for key in ("structural_graph_sha256", "physics_sha256", "states"):
            assert audit[key] == trial["selected_metrics"][key]
        assert audit["evaluated"] is bool(case.obstacles)
        assert len(audit["per_obstacle"]) == len(case.obstacles)
        if case.obstacles:
            assert audit["all_clear"] is True and audit["min_loaded_clearance_mm"] >= 60
            assert all(r["passed"] and r["margin_mm"] >= 0 for r in audit["per_obstacle"])
        else:
            assert audit["all_clear"] is audit["min_loaded_clearance_mm"] is audit["min_margin_mm"] is None


def test_same_bridge_four_intents_are_real_distinct_strict_improvements(experiment):
    _, result = experiment
    for comparison in result["one_bridge_four_intents"]:
        by_arm = [t for t in result["trials"] if t["case_id"] == comparison["case_id"]]
        rule, = [t for t in by_arm if t["arm"] == evolution.RULE]
        adaptive = {t["intent"]["name"]: t for t in by_arm if t["arm"] == evolution.COLLAB}
        assert set(adaptive) == set(INTENT_PRESETS)
        assert comparison["hard_floor_count"] == 4 and comparison["distinct_physical_designs"] == 4
        assert len({t["selected_metrics"]["structural_graph_sha256"] for t in adaptive.values()}) == 4
        assert len({ledger.digest([t["selected_graph"][field] for field in
                                   ("framing_mode", "web_topology", "zones", *loop.SECTIONS)])
                    for t in adaptive.values()}) == 4
        baseline = rule["trace"][0]["metrics_after"]
        for name, trial in adaptive.items():
            row = trial["selected_metrics"]
            assert row["hard_floor_passed"] and row["dfm_passed"] and row["cad_preflight_ok"]
            assert row["cad_error_count"] == 0 and row["norms_passed"] and row["norm_packs"] == 18
            assert row["buckling_lambda"] >= 2.2 and row["weld_angle_deg"] >= 30 and max(row["segments_mm"]) <= 12500
            assert max(row["ratios"].values()) <= 1 and row["seat_kn"] > 0 and row["rail_kn"] >= 6
            assert row["obstacle_passed"] and row["engineering_release"] is False
            assert all(s["clearance_mm"] >= 60 for s in row["obstacle_audit"]["per_obstacle"])
            profile = resolve_intent(name)
            score = intent_utility(row, baseline, profile)
            assert score == pytest.approx(trial["best_feasible_utility"])
            assert all(score < intent_utility(t["selected_metrics"], baseline, profile)
                       for other, t in adaptive.items() if name != other)
            assert rule["feasible"] and score < intent_utility(rule["selected_metrics"], baseline, profile)
        assert all(comparison["strict_axis_advantage"].values())
        assert comparison["all_beat_fixed"] and comparison["all_strictly_preferred"]
