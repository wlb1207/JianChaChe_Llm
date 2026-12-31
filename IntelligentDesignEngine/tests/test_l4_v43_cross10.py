"""Offline acceptance, including an interrupted mid-trial replay with real V4 rows."""
from __future__ import annotations

from collections import Counter
from dataclasses import fields, replace
import json
import os
from pathlib import Path
import shutil
import socket
import sys

import pytest

from IntelligentDesignEngine.deep_span import l4_causal as causal
from IntelligentDesignEngine.deep_span.l4_benchmark import llm_budget_guard as ledger
from IntelligentDesignEngine.deep_span.l4_benchmark import run_v43_cross_bridge_10 as runner
from IntelligentDesignEngine.deep_span.l4_benchmark.causal_adapter import SubgraphActionGrammar
from IntelligentDesignEngine.deep_span.l4_benchmark.evaluation_book import validate_measurement
from IntelligentDesignEngine.deep_span.l4_benchmark.v43 import ARMS, DEV_IDS, SEED, TEST_IDS
from IntelligentDesignEngine.deep_span.l4_benchmark.v43 import statistics as stats, trials
from IntelligentDesignEngine.deep_span.l4_benchmark.v43.actions import ACTIONS, ANCHOR, RECIPES, menu, normalize
from IntelligentDesignEngine.deep_span.l4_benchmark.v43.cohort import STRATA, assert_disjoint, geometry_id
from IntelligentDesignEngine.deep_span.l4_benchmark.v43.memory import Prior, fingerprint
from IntelligentDesignEngine.deep_span.l4_benchmark.v43.physics import measure, verify
from IntelligentDesignEngine.deep_span.l4_benchmark.v43.proposal import SYSTEM, diagnostic, mock_proposal, prompt_for
from IntelligentDesignEngine.deep_span.l4_benchmark.v43.qualification import qualify
from IntelligentDesignEngine.deep_span.l4_benchmark.measurements import diagnosis
from IntelligentDesignEngine.deep_span.m2_core.active_mf_agent import T3_ACTIONS

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def offline_only():
    def deny(*args, **kwargs):
        pytest.fail("No network or model transport permitted")

    with pytest.MonkeyPatch.context() as patch:
        for owner, attr in ((socket, "create_connection"), (socket.socket, "connect"),
                            (socket.socket, "connect_ex"), (ledger, "_request_once")):
            patch.setattr(owner, attr, deny)
        yield
    assert "IntelligentDesignEngine.deep_span.l4_benchmark.v42.transport" not in sys.modules


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    root = tmp_path_factory.mktemp("cross10")
    # Optional, read-only acceleration. Copy only numerical evidence, never a
    # model decision, report, fitted posterior, graph or trial checkpoint.
    if source := os.environ.get("V43_QUALIFICATION_DIR"):
        for suffix in (".head", ".jsonl"):
            name = "v43_physics" + suffix
            shutil.copyfile(Path(source) / name, root / name)
    return root


@pytest.fixture(scope="module")
def study(folder):
    return qualify(folder)


def events(file):
    rows = []
    previous = ledger.ZERO
    for seq, line in enumerate(file.read_bytes().splitlines()):
        event = json.loads(line)
        assert event["seq"] == seq and event["previous"] == previous
        assert event["engineering_release"] is False and ledger.checked_json(event).encode() == line
        assert ledger.digest({k: v for k, v in event.items() if k != "sha256"}) == event["sha256"]
        previous = event["sha256"]
        rows.append(event)
    head = json.loads(file.with_suffix(".head").read_bytes())
    assert head["sha256"] == previous and head["lines"] == len(rows)
    return rows


@pytest.fixture(scope="module")
def experiment(folder, study):
    path = folder / "v43_cross10.jsonl"
    prompts = []

    def observe(prompt):
        prompts.append(prompt)
        return mock_proposal(prompt)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(trials, "mock_proposal", observe)
        interrupted = runner.run_study(study, folder, max_api_calls=8, mock_llm=True)
        assert interrupted["status"] == "budget_exhausted" and interrupted["contrasts"] == []
        assert interrupted["pending"]["arm"] == "M_Causal"
        assert len(interrupted["pending"]["calls"]) == 1
        prefix = path.read_bytes()
        full = runner.run_study(study, folder, max_api_calls=1000, mock_llm=True)
        complete = path.read_bytes()
        assert complete.startswith(prefix)
        assert full["budget"]["calls_this_run"] == 92
        replay = runner.run_study(study, folder, max_api_calls=100, mock_llm=True)
        assert len(prompts) == 100 and path.read_bytes() == complete
        assert replay["budget"]["calls_this_run"] == 0
        assert full["trials"] == replay["trials"] and full["contrasts"] == replay["contrasts"]
        assert full["budget"]["ledger_sha256"] == replay["budget"]["ledger_sha256"]
    calls = [r for r in events(path) if r["event"] == "response"]
    return replay, list(zip(calls, prompts, strict=True))


def test_action_schema_has_no_implicit_repairs():
    for key, action in ACTIONS.items():
        assert normalize({"action_id": key}, [key]) == key
        assert normalize({"action_id": key}, []) is None
        assert len(action.recipe) == len(menu()[key]["set_from_baseline"])
        for token in action.recipe:
            _, field, value = T3_ACTIONS[token]
            assert menu()[key]["set_from_baseline"][field] == value
    for raw in (None, {}, "A01", {"action_id": "a01"}, {"action_id": ANCHOR},
                {"action_id": "A01", "extra": 0}, {"action_id": ["A01"]}, {"action_id": True},
                {"action_id": "A01 "}, {"action_id": "A00"}, {"action_id": "A99"}):
        assert normalize(raw, ACTIONS) is None


def test_hard_cutoff_and_replay_fail_closed(tmp_path):
    dispatches = []

    def invoke(guard, turn):
        return guard.call("M_None", "C01", turn, system="test", prompt={"index": turn},
                          mock=lambda p: dispatches.append(p) or {"action_id": "A01"},
                          normalize=lambda obj: normalize(obj, ACTIONS))

    with ledger.BudgetGuard(tmp_path, max_api_calls=runner.MAX_CALLS, mock_llm=True, model="offline") as guard:
        for i in range(100):
            assert invoke(guard, i) == "A01"
        with pytest.raises(ledger.BudgetExhaustedError):
            invoke(guard, 100)
        path = guard.path
    with ledger.BudgetGuard(tmp_path, max_api_calls=100, mock_llm=True, model="offline") as guard:
        assert invoke(guard, 99) == "A01"
        with pytest.raises(ledger.BudgetExhaustedError):
            invoke(guard, 101)
        assert len(dispatches) == guard.calls_used == 100
        assert guard.summary()["http_attempts"] == 0
    assert len(events(path)) == 201
    path.write_bytes(path.read_bytes().replace(b'"turn":0', b'"turn":1', 1))
    with pytest.raises(ledger.LedgerError):
        with ledger.BudgetGuard(tmp_path, max_api_calls=100, mock_llm=True, model="offline"):
            pytest.fail("Broken chain reopened")


def test_interrupted_reservation_is_charged_once(tmp_path):
    dispatched = []

    def stop(_):
        dispatched.append(1)
        raise KeyboardInterrupt

    args = dict(system="test", prompt={"turn": 1}, mock=stop, normalize=lambda obj: normalize(obj, ACTIONS))
    with pytest.raises(KeyboardInterrupt):
        with ledger.BudgetGuard(tmp_path, max_api_calls=1, mock_llm=True, model="offline") as guard:
            guard.call("M_None", "C01", 1, **args)
    with ledger.BudgetGuard(tmp_path, max_api_calls=1, mock_llm=True, model="offline") as guard:
        assert guard.call("M_None", "C01", 1, **args) is None
        assert guard.summary()["statuses"] == {"interrupted": 1}
        assert guard.summary()["http_attempts"] == 0
        with pytest.raises(ledger.BudgetExhaustedError):
            guard.call("M_None", "C01", 2, **args)
        with pytest.raises(ledger.LedgerError):
            guard.call("M_None", "C01", 1, **dict(args, prompt={"turn": 2}))
    assert dispatched == [1]
    assert [r["event"] for r in events(guard.path)] == ["protocol", "reserve", "response"]


def test_cli_requires_explicit_mode_and_fixed_parameters(tmp_path, capsys):
    base = ["--output-dir", str(tmp_path)]
    for args in ([], ["--mock-llm", "--eval-budget", "5"],
                 ["--mock-llm", "--seed", "20261230"], ["--mock-llm", "--invalid", "private-input"]):
        with pytest.raises(SystemExit):
            runner.main([*base, *args])
        assert "private-input" not in capsys.readouterr().err
    with pytest.raises(ValueError):
        runner.run(tmp_path, max_api_calls=-1)
    assert not list(tmp_path.iterdir())


def test_exact_paired_inference_small_samples():
    assert stats.mcnemar([(True, False)] * 10)["p_value"] == 2 / 1024
    assert stats.mcnemar([(True, True)] * 10)["p_value"] == 1
    assert stats.exact_sign_flip([1] * 10)["p_value"] == 2 / 1024
    assert stats.signed_rank([1] * 10) == 2 / 1024
    assert stats.signed_rank([0, -2, 2, 0]) == 1.
    assert stats.signed_rank([1, 1, 1, 0]) == .25
    assert stats.wilson(10, 10)[0] == pytest.approx(.7224672)
    assert stats.registration()["min_exact_two_sided_p"] < stats.registration()["holm_first_threshold"]


def test_real_qualification_and_no_aliases(study, folder):
    assert tuple(s.case.spec.name for s in study.sites) == TEST_IDS
    assert {s.case.mesh["stratum"] for s in study.sites} == set(STRATA)
    assert {s.case.envelope.rails for s in study.sites} == {2, 3, 4}
    assert len({frozenset(s.receipt["initial_failures"]) for s in study.sites}) > 1
    assert len(study.screening) > len(study.sites)
    assert sum(q["selected"] for q in study.screening) == 10
    seen = set()
    for s in study.sites:
        assert s.read(ANCHOR)["hard_gates_passed"] is False and s.receipt["initial_failures"]
        assert 26000 <= s.case.spec.bridge.span <= 46000
        options = [q for q in study.screening if q["bridge_id"] == s.case.spec.name and q["eligible"]]
        assert [q for q in options if q["selected"]] == [s.receipt]
        if any(2 <= q["feasible_pool_count"] <= 6 for q in options):
            assert 2 <= s.receipt["feasible_pool_count"] <= 6
        solutions = []
        for key in RECIPES:
            row = s.read(key)
            validate_measurement(row)
            assert row["engineering_release"] is False
            assert row["states"] == len(row["kg_by_state"]) == 216
            assert row["clearance_states"] == 217 and row["kg_method"] == "full_dof_signed_kg"
            assert row["physics_sha256"] not in seen
            seen.add(row["physics_sha256"])
            assert row["recipe"] == list(RECIPES[key])
            assert row["hard_gates_passed"] is row["verified"] is (not row["failures"])
            if row["verified"]:
                assert all(row["flags"].values()) and max(row["ratios"].values()) <= 1.
                assert row["zero_clash"] and row["lambda_cr"] >= 2.2
                assert max(row["acc_z"], row["acc_y"]) <= 6.
                solutions.append(row["physics_sha256"])
        assert len(solutions) == s.receipt["feasible_pool_count"] >= 1
        assert sorted(solutions) == s.receipt["feasible_physics_sha256"]
    assert len(seen) == 10 * len(RECIPES)
    journal = events(folder / "v43_physics.jsonl")
    assert set(e["event"] for e in journal) == {"protocol", "measurement"}
    assert seen <= {e["result"]["physics_sha256"] for e in journal[1:]}
    included = {s["envelope_sha256"] for s in study.screening}
    included.update(c.envelope.envelope_sha256 for c in study.development)
    actual = [e["result"] for e in journal[1:] if e["result"]["envelope_sha256"] in included]
    total = (len(study.screening) + len(study.development)) * len(RECIPES)
    assert len(actual) == total == len({r["physics_sha256"] for r in actual})


def test_public_edits_compile_to_the_declared_graph(study):
    for rails in (2, 3, 4):
        base = next(s.case.spec for s in study.sites if s.case.envelope.rails == rails)
        for key, entry in menu().items():
            changed = SubgraphActionGrammar.compile(base, RECIPES[key])
            assert changed.name == base.name and changed.bridge == base.bridge
            assert changed.interface_lock and changed.access == base.access
            assert changed.rails.positions == base.rails.positions
            assert changed.operating_load_kn == base.operating_load_kn
            altered = {f.name for f in fields(base) if getattr(changed, f.name) != getattr(base, f.name)}
            assert altered <= {"rails" if k == "kn_mm" else k for k in entry["set_from_baseline"]}
            for field, value in entry["set_from_baseline"].items():
                if field == "kn_mm":
                    assert changed.rails.kn_mm == value and changed.rails.error == .4
                else:
                    assert getattr(changed, field) == value


def test_independent_full_solver_readback(study):
    # Even with a local qualification journal, execute an uncached real gate evaluation.
    s = study.sites[0]
    key = next(k for k in ACTIONS if s.read(k)["verified"])
    fresh = verify(s.case, key, measure((s.case, key)))
    actual = s.read(key)
    assert fresh["hard_gates_passed"] and fresh["physics_sha256"] == actual["physics_sha256"]
    assert fresh["kg_by_state"] == pytest.approx(actual["kg_by_state"], rel=1e-6)
    for field in ("mass_kg", "stress_mpa", "acc_z", "acc_y", "rail_kn", "seat_kn"):
        assert fresh[field] == pytest.approx(actual[field], rel=1e-6)


def test_prefix_guard_checks_names_spans_seals_and_physical_contours(study, folder):
    dev = study.development
    tests = tuple(s.case for s in study.sites)
    assert tuple(c.spec.name for c in dev) == DEV_IDS
    assert_disjoint(dev, tests)
    for attr in (lambda c: c.spec.name, lambda c: c.spec.bridge.span,
                 lambda c: c.envelope.envelope_sha256, lambda c: geometry_id(c.envelope)):
        assert not set(map(attr, dev)).intersection(map(attr, tests))
    source, target = dev[0], tests[0]
    changed_span = replace(target.spec.bridge, span=source.spec.bridge.span)
    for clone in (source, replace(target, spec=replace(target.spec, name=source.spec.name)),
                  replace(target, spec=replace(target.spec, bridge=changed_span)),
                  replace(target, envelope=replace(target.envelope, envelope_sha256=source.envelope.envelope_sha256)),
                  replace(target, envelope=replace(target.envelope, polyline=source.envelope.polyline,
                          rail_seats_mm=source.envelope.rail_seats_mm, obstacles=source.envelope.obstacles))):
        with pytest.raises(causal.PrefixLeakageError):
            assert_disjoint(dev, [clone])
    with pytest.raises(causal.PrefixLeakageError):
        Prior.fit(folder, dev, tests, {"C01": {}})
    with pytest.raises(causal.PrefixLeakageError):
        study.prior.deck(tests[0], study.sites[1].read(ANCHOR))
    assert not (folder / "experience_store.json").exists()


def test_measured_causal_graph_coverage_and_frozen_prior(study):
    bank = study.prior
    audit = bank.audit()
    assert audit["blind_isolation"] and not audit["persisted"]
    assert {r["bridge_id"] for r in audit["observation_index"]} == set(DEV_IDS)
    assert audit["bank_size"] == bank.screener.surrogate.bank_size
    assert bank.graph.cards and bank.graph.breaker.list_boundaries()
    assert audit["positive_count"] + audit["boundary_count"] == len(DEV_IDS) * len(ACTIONS)
    for item in (*bank.graph.cards, *bank.graph.breaker.list_boundaries()):
        source = audit["evidence"][item.source_physics_sha256]
        assert item.source_bridge_id == source["source_id"] == DEV_IDS[item.arrival_index]
        assert source["source_passed"] == isinstance(item, causal.CausalSkillCard)
        if isinstance(item, causal.CausalSkillCard):
            assert item.source_passed and item.verified_zero_clash and item.after_violation == 0
    hits = 0
    for s in study.sites:
        found = bank.graph.retrieve(query_regime=fingerprint(s.case), query_diagnosis=diagnosis(s.read(ANCHOR)),
                                    top_k=len(bank.graph.cards), strict_prefix=True,
                                    current_arrival_index=len(DEV_IDS), exclude_bridge_id=s.case.spec.name)
        eligible = {r.skill_id for r in found}
        sources = {c.source_physics_sha256 for c in bank.graph.cards if c.skill_id in eligible}
        real, _, info = s.deck
        matched = {source for card, source in zip(real, info["source_physics_sha256"], strict=True)
                   if card["condition"]["use"] == "consider"}
        assert matched <= sources and len(matched) == info["displayed_positive"]
        assert len(sources) == info["eligible"]
        hits += bool(matched)
        assert set(s.screens) == set(ACTIONS)
        for screen in s.screens.values():
            assert screen["full_physics_required"] and not screen["observation_admitted"]
            if screen["action"] == "ABSTAIN_OOD":
                assert screen["p_safe"] is None
    assert hits == study.hits >= 7
    assert any(g["action"] == "ABSTAIN_OOD" for s in study.sites for g in s.screens.values())
    assert bank.audit()["bank_sha256"] == audit["bank_sha256"]
    with pytest.raises(causal.PrefixLeakageError):
        replace(bank, evidence={}).audit()


def test_invalid_actions_cannot_receive_credit(study, tmp_path, monkeypatch):
    site = study.sites[0]
    actual = []

    def read(key):
        actual.append(key)
        return site.read(key)

    monkeypatch.setattr(trials, "mock_proposal", lambda _: {"action_id": "untrusted-output"})
    with ledger.BudgetGuard(tmp_path, max_api_calls=3, mock_llm=True, model="offline") as guard:
        trial = trials.run_trial(site.case, "M_None", read, guard)
        assert guard.calls_used == 3 and guard.summary()["statuses"] == {"invalid_action": 3}
        assert "untrusted-output" not in guard.path.read_text("utf-8")
        guard.complete("M_None", site.case.spec.name, trial)
        runner._validate_trials(study, guard)
        guard.trials["M_None", site.case.spec.name] = dict(trial, feasible_mass_kg=0)
        with pytest.raises(ledger.LedgerError):
            runner._validate_trials(study, guard)
    assert actual == [ANCHOR] and trial["direct_proposal_rate"] == 0
    assert trial["invalid_actions"] == 3 and trial["evaluated_designs"] == 1
    assert all(not s["evaluated"] and s["invalid_action"] and s["mass_kg"] is None
               for s in trial["trace"][1:])
    assert not trial["feasible"] and trial["selected_slot"] is None
    assert trial["selected_mass_kg"] is trial["feasible_mass_kg"] is None
    assert trial["violation_reduction"] == 0 and trial["capped_evals_to_feasible"] == 5


def test_duplicate_and_error_consume_turns(study, tmp_path, monkeypatch):
    site = study.sites[0]
    correct = next(k for k in ACTIONS if site.read(k)["verified"])
    calls = []

    def stub(p):
        calls.append(p)
        if len(calls) == 1:
            raise OSError("private-diagnostic")
        return {"action_id": correct}

    monkeypatch.setattr(trials, "mock_proposal", stub)
    with ledger.BudgetGuard(tmp_path, max_api_calls=3, mock_llm=True, model="offline") as guard:
        r = trials.run_trial(site.case, "M_None", site.read, guard)
        assert "private-diagnostic" not in guard.path.read_text("utf-8")
        assert guard.summary()["statuses"] == {"transport_error": 1, "ok": 1, "invalid_action": 1}
    assert [s["action_id"] for s in r["trace"]] == [ANCHOR, None, correct, None]
    assert r["selected_slot"] == r["first_feasible"] == r["capped_evals_to_feasible"] == 3
    assert r["feasible_mass_kg"] == site.read(correct)["mass_kg"]
    assert r["direct_proposal_rate"] == 1 / 3
    assert correct not in calls[-1]["response_schema"]["properties"]["action_id"]["enum"]


def test_placebo_parity_survives_different_invalid_histories(study, tmp_path, monkeypatch):
    s = study.sites[0]
    treatment = dict(deck=s.deck, screens=s.screens)
    with ledger.BudgetGuard(tmp_path, max_api_calls=6, mock_llm=True, model="offline") as guard:
        control = trials.run_trial(s.case, "M_Shuffled", s.read, guard, **treatment)
        monkeypatch.setattr(trials, "mock_proposal", lambda _: {})
        causal_trial = trials.run_trial(s.case, "M_Causal", s.read, guard, **treatment)
    assert causal_trial["invalid_actions"] == 3 and control["invalid_actions"] == 0
    assert trials.check_parity([control, causal_trial]) == (1, 3)
    causal_trial["prompt_counts"][1]["protocol_tokens"] -= 1
    with pytest.raises(ValueError):
        trials.check_parity([control, causal_trial])


def test_token_allowance_covers_longest_real_feedback(study):
    def size(obj):
        return ledger.count_tokens(ledger.checked_json(obj))

    for s in study.sites:
        rows = [s.read(k) for k in RECIPES]
        # Bound each contribution separately, even allowing repetitions and the
        # full menu. A legal, non-repeated history is no larger than this.
        latest = max(rows, key=lambda row: size(diagnostic(row)))
        options = [dict(slot=1, action_id=row["action_id"], failures=row["failures"], mass_kg=row["mass_kg"],
                        violation=row["violation"], hard_gates_passed=row["hard_gates_passed"]) for row in rows]
        maximum = max([*options, dict(slot=1, invalid_action=True)], key=size)
        for length in (2, 3):
            history = [dict(maximum, slot=i + 1) for i in range(length)]
            a, b = [prompt_for(s.case, latest, history, list(ACTIONS), memory=deck, screens=s.screens)
                    for deck in s.deck[:2]]
            assert size(a) == size(b)


def test_clean_six_arm_accounting(experiment, study):
    r, requests = experiment
    assert r["status"] == "complete" and r["mode"] == "mock"
    assert r["budget"]["calls_used"] == r["budget"]["max_api_calls"] == 100
    assert r["budget"]["http_attempts"] == 0 and r["budget"]["statuses"] == {"ok": 100}
    assert Counter(c["arm"] for c, _ in requests) == {
        "SingleShot_LLM": 10, "M_None": 30, "M_Causal": 30, "M_Shuffled": 30}
    assert r["completed_evaluations"] == 220 and r["direct_proposal_rate"] == 1.
    assert all(r["summary"][a]["screened"] == (30 if a in ARMS[-2:] else 0) for a in ARMS)
    screening = r["prior_screening"]
    assert screening["total"] == sum(screening["actions"].values()) == len(TEST_IDS) * len(ACTIONS)
    assert screening["abstentions"] == screening["actions"]["ABSTAIN_OOD"]
    assert r["applicable_causal_card_hit_rate"] == study.hits / 10
    assert len(r["trials"]) == len({(t["case_id"], t["arm"]) for t in r["trials"]}) == 60
    responses = {(c["case_id"], c["arm"], c["turn"]): c for c, _ in requests}
    sites = {s.case.spec.name: s for s in study.sites}
    for t in r["trials"]:
        site, arm = sites[t["case_id"]], t["arm"]
        expected = 2 if arm == "SingleShot_LLM" else 4
        assert t["eval_budget"] == 4 and t["evaluated_designs"] == len(t["trace"]) == expected
        assert len({s["physics_sha256"] for s in t["trace"]}) == expected
        assert not t["trace"][0]["hard_gates_passed"] and t["trace"][0]["action_id"] == ANCHOR
        assert t["trace"][0]["physics_sha256"] == site.receipt["baseline_physics_sha256"]
        for step in t["trace"]:
            row = site.read(step["action_id"])
            assert step["hard_gates_passed"] is row["verified"]
            assert step["physics_sha256"] == row["physics_sha256"]
            assert step["mass_kg"] == row["mass_kg"]
            if arm in ARMS[2:] and step["slot"] > 1:
                assert step["source"] == "direct_model"
                assert responses[t["case_id"], arm, step["slot"] - 1]["output"] == row["action_id"]
        passed = [s for s in t["trace"] if s["hard_gates_passed"]]
        assert bool(passed) is t["feasible"]
        assert t["capped_evals_to_feasible"] == (passed[0]["slot"] if passed else 5)
        assert t["feasible_mass_kg"] == min((s["mass_kg"] for s in passed), default=None)
        if arm == "NSGA_II":
            assert all(len(s["parents"]) == 2 for s in t["trace"][2:])


def test_no_oracle_data_in_prompts_and_matched_turns(experiment):
    report, requests = experiment
    by_id = {}
    for call, prompt in requests:
        assert call["prompt_sha256"] == ledger.digest([SYSTEM, ledger.checked_json(prompt)])
        assert call["protocol_prompt_tokens"] == ledger.count_tokens(SYSTEM) + ledger.count_tokens(
            ledger.checked_json(prompt))
        assert set(prompt) <= {"site", "stratum", "polyline_mm", "initial", "actions", "engineering_release",
                               "memory", "screening", "padding", "diagnosis", "history", "response_schema"}
        assert prompt["actions"] == causal.canonical_normalize(menu())
        assert prompt["history"][0]["hard_gates_passed"] is False
        assert len(prompt["history"]) == call["turn"]
        tested = {v.get("action_id") for v in prompt["history"]}
        legal = prompt["response_schema"]["properties"]["action_id"]["enum"]
        assert set(legal) == set(ACTIONS) - tested and call["output"] in legal
        if call["arm"] in ARMS[-2:]:
            assert set(prompt["screening"].values()) <= {"ABSTAIN_OOD", "SAFE_PASS", "SAFE_PRUNE"}
        else:
            assert not {"memory", "screening", "padding"}.intersection(prompt)
        by_id[call["case_id"], call["arm"], call["turn"]] = call, prompt
    assert trials.check_parity(report["trials"]) == (10, 30)
    for bid in TEST_IDS:
        assert by_id[bid, "SingleShot_LLM", 1][1] == by_id[bid, "M_None", 1][1]
        for turn in (1, 2, 3):
            c, real = by_id[bid, "M_Causal", turn]
            s, placebo = by_id[bid, "M_Shuffled", turn]
            assert c["protocol_prompt_tokens"] == s["protocol_prompt_tokens"]
            assert real["screening"] == placebo["screening"]
            x, y = real["memory"], placebo["memory"]
            assert len(x) == len(y) > 0
            assert ledger.count_tokens(ledger.checked_json(x)) == ledger.count_tokens(ledger.checked_json(y))
            assert [i["condition"] for i in x] == [i["condition"] for i in y]
            assert sorted(ledger.digest(i["intervention"]) for i in x) == sorted(
                ledger.digest(i["intervention"]) for i in y)
            assert all(i["intervention"]["mechanism"] != j["intervention"]["mechanism"]
                       for i, j in zip(x, y, strict=True))


def test_three_primaries_only_and_paired_missingness(experiment, folder):
    report, _ = experiment
    registration = json.loads((folder / "v43_cross10_preregistration.json").read_bytes())
    assert ledger.digest(registration) == report["budget"]["protocol_sha256"]
    assert registration["graph_sha256"] == report["prior"]["graph_sha256"]
    assert set(registration["treatments"]) == set(TEST_IDS)
    for trial in report["trials"]:
        if trial["memory"]:
            seal = registration["treatments"][trial["case_id"]]
            key = "real_sha256" if trial["arm"] == "M_Causal" else "shuffled_sha256"
            assert seal[key] == trial["memory"]["memory_sha256"]
            assert seal["card_count"] == trial["memory"]["card_count"]
            assert seal["local_memory_tokens"] == trial["memory"]["tokens"]
    assert report["holm_family_size"] == len(registration["primary_hypotheses"]) == 3
    assert report["bootstrap_samples"] == 20_000 and report["bootstrap_seed"] == SEED == 20261231
    assert len(report["contrasts"]) == 5
    primary = [c["primary"] for c in report["contrasts"] if c["primary"]]
    assert [p["hypothesis"] for p in primary] == ["H1", "H2", "H3"]
    assert [p["holm_p"] for p in primary] == causal.holm_bonferroni([p["p_value"] for p in primary])
    assert [c["arm_b"] for c in report["contrasts"] if not c["primary"]] == ["Strong_Rule", "NSGA_II"]
    for c in report["contrasts"]:
        for key, m in c["metrics"].items():
            if key != "feasible_mass_kg":
                assert m["n_pairs"] == 10
            if m["n_pairs"]:
                x = m["paired_deltas"]
                assert m["sign_flip"] == stats.exact_sign_flip(x)["p_value"]
                assert m["wilcoxon"] == stats.signed_rank(x)
                assert m["bootstrap_95"] == list(causal.paired_bootstrap_ci(x, n_bootstrap=20000, rng_seed=SEED))
    assert stats.contrasts(report["trials"][:-1]) == []
    with pytest.raises(causal.PseudoreplicationError):
        stats.contrasts([*report["trials"], report["trials"][0]])
    both_missing = stats.paired_metric([("C01", {"x": 100}, {"x": None})], "x")
    assert both_missing["n_pairs"] == 0 and both_missing["delta"] is None


def test_reports_and_sources_are_neutral(experiment, folder):
    report, _ = experiment
    assert report["engineering_release"] is False and ledger.checked_json(report)
    assert json.loads((folder / "v43_cross10_results.json").read_bytes()) == report
    md = (folder / "v43_cross10_report.md").read_text("utf-8")
    assert "engineering_release: false" in md and "离线模拟" in md and "20,000" in md
    assert all(t in md for t in ("H1", "H2", "H3", "麦克内马尔", "威尔科克森", "威尔逊"))
    assert "开发桥序号" in md and all(f"| {bid} |" in md for bid in TEST_IDS)
    for block in md.split("\n\n"):
        if block.startswith("|"):
            assert len({line.count("|") for line in block.splitlines()}) == 1
    assert not any(arm in md for arm in ARMS)
    module = Path(runner.__file__)
    files = [module, Path(__file__), *(module.parent / "v43").glob("*.py"),
             ROOT / "docs/v4_wave2_llm/v43_cross10/README.md", *folder.glob("v43*.*")]
    for path in files:
        assert not ledger.find_vendor_markers(path.read_text("utf-8"))
