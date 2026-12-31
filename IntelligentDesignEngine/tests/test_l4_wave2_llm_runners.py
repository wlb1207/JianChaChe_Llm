"""Offline V4.2 contract tests. Heavy mechanics run in an isolated interpreter."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from IntelligentDesignEngine.deep_span.l4_benchmark import llm_budget_guard as budget

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "IntelligentDesignEngine" / "deep_span"
STEER = "v42_live_steering"


def _invoke(guard, slot, *, mock=None, instruction="proposal"):
    return guard.call("arm", "one", slot, system="schema", prompt={"instruction": instruction},
                      mock=mock or (lambda _: {"valid": True}),
                      normalize=lambda obj: True if obj == {"valid": True} else None)


def _events(path):
    previous = budget.ZERO
    rows = []
    for index, line in enumerate(path.read_bytes().splitlines()):
        row = json.loads(line)
        assert row["seq"] == index and row["previous"] == previous
        assert row["engineering_release"] is False and row["model"] == budget.DEFAULT_MODEL
        assert row["latency_s"] >= 0 and len(row["prompt_sha256"]) == 64
        previous = row["sha256"]
        assert budget.digest({k: v for k, v in row.items() if k != "sha256"}) == previous
        assert budget.checked_json(row).encode() == line
        rows.append(row)
    return rows


def test_atomic_pre_request_cutoff_and_token_totals(tmp_path, monkeypatch):
    attempts = []

    def offline_transport(system, user, model):
        # Inspect the fsynced reservation from another reader at the point of dispatch.
        rows = _events(tmp_path / "experiment.jsonl")
        attempts.append(rows[-1]["event"])
        return {"valid": True}, {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}

    monkeypatch.setattr(budget, "_request_once", offline_transport)
    with budget.BudgetGuard(tmp_path, max_api_calls=3, mock_llm=False) as guard:
        def request(i):
            try:
                return _invoke(guard, i)
            except budget.BudgetExhaustedError:
                return False

        with ThreadPoolExecutor(max_workers=8) as pool:
            assert Counter(pool.map(request, range(16))) == {True: 3, False: 13}
        assert attempts == ["reserve"] * 3
        assert guard.summary()["usage"] == dict(prompt_tokens=15, completion_tokens=6, total_tokens=21)
        assert guard.calls_used == 3
        with pytest.raises(budget.LedgerError):
            with budget.BudgetGuard(tmp_path, max_api_calls=3, mock_llm=False):
                pass


def test_reuse_completed_and_in_progress_without_resending(tmp_path):
    calls = []

    def stub(prompt):
        calls.append(True)
        return {"valid": True}

    with budget.BudgetGuard(tmp_path, max_api_calls=1) as first:
        assert _invoke(first, 0, mock=stub)
        with pytest.raises(budget.BudgetExhaustedError):
            _invoke(first, 1, mock=stub)
    with budget.BudgetGuard(tmp_path, max_api_calls=2) as second:
        assert _invoke(second, 0, mock=stub)
        with pytest.raises(budget.LedgerError):
            _invoke(second, 0, mock=stub, instruction="drift")
        assert _invoke(second, 1, mock=stub)
        second.complete("arm", "one", {"engineering_release": False})
        before = second.path.read_bytes()
    with budget.BudgetGuard(tmp_path, max_api_calls=2) as last:
        assert ("arm", "one") in last.trials
        assert last.calls_used == len(calls) == 2
        assert last.path.read_bytes() == before
        assert last.summary()["usage"] == _events(last.path)[-1]["usage"]
        with pytest.raises(budget.LedgerError):
            last.complete("arm", "one", {})
        with pytest.raises(budget.LedgerError):
            _invoke(last, 2, mock=stub)
    with pytest.raises(budget.LedgerError):
        with budget.BudgetGuard(tmp_path, max_api_calls=2, protocol={"different": True}):
            pass


def test_interrupted_or_failed_attempt_is_charged_and_redacted(tmp_path):
    def crash(_):
        raise KeyboardInterrupt

    def failure(_):
        raise OSError("private transport diagnostic")

    with pytest.raises(KeyboardInterrupt):
        with budget.BudgetGuard(tmp_path, max_api_calls=3) as first:
            _invoke(first, 1, mock=crash)
    with budget.BudgetGuard(tmp_path, max_api_calls=3) as again:
        assert _invoke(again, 1, mock=crash) is None
        assert _invoke(again, 2, mock=failure) is None
        assert _invoke(again, 3, mock=lambda _: {"unexpected": "untrusted provider content"}) is None
        with pytest.raises(budget.BudgetExhaustedError):
            _invoke(again, 4)
        assert again.summary()["statuses"] == {"interrupted": 1, "transport_error": 1, "invalid_action": 1}
        journal = again.path.read_text("utf-8")
        for text in ("private transport diagnostic", "untrusted provider content", "proposal"):
            assert text not in journal


@pytest.mark.parametrize("tamper", ["replace", "swap", "partial", "suffix"])
def test_hash_chain_fails_closed(tmp_path, tamper):
    with budget.BudgetGuard(tmp_path, max_api_calls=1) as guard:
        assert _invoke(guard, 0)
        path = guard.path
    lines = path.read_bytes().splitlines(keepends=True)
    if tamper == "replace":
        lines[1] = lines[1].replace(b'"turn":0', b'"turn":9')
    elif tamper == "swap":
        lines[1], lines[2] = lines[2], lines[1]
    elif tamper == "suffix":
        lines.pop()
    else:
        lines[-1] = lines[-1][:-1]
    corrupted = b"".join(lines)
    path.write_bytes(corrupted)
    with pytest.raises(budget.LedgerError):
        with budget.BudgetGuard(tmp_path, max_api_calls=1):
            pass
    assert path.read_bytes() == corrupted


def test_failed_snapshot_does_not_allow_an_unrecorded_dispatch(tmp_path, monkeypatch):
    calls = []
    with budget.BudgetGuard(tmp_path, max_api_calls=2) as guard:
        def full_disk():
            raise OSError("no space")

        monkeypatch.setattr(guard, "_save_head", full_disk)
        with pytest.raises(OSError):
            _invoke(guard, 0, mock=calls.append)
        with pytest.raises(budget.LedgerError):
            _invoke(guard, 1, mock=calls.append)
    with budget.BudgetGuard(tmp_path, max_api_calls=1) as guard:
        assert _invoke(guard, 0, mock=calls.append) is None
        assert guard.summary()["statuses"] == {"interrupted": 1}
        assert not calls


def test_invariant_rejects_unsafe_fields_before_persisting(tmp_path):
    with budget.BudgetGuard(tmp_path, max_api_calls=0) as guard:
        with pytest.raises(budget.BudgetExhaustedError):
            _invoke(guard, 0)
        for bad in ({"api_key": None}, {"authorization": None}, {"nested": [{"engineering_release": True}]}):
            with pytest.raises(ValueError):
                guard.complete("arm", "one", bad)
        assert len(_events(guard.path)) == 1
        guard.complete("arm", "one", {"decision_status": "PENDING_HUMAN_AUTHORIZATION",
                                      "engineering_release": False})
        assert guard.summary()["http_attempts"] == 0


def test_cli_requires_explicit_mode_and_does_not_echo_unrecognized_values(capsys):
    parser = budget.common_parser("test", 160)
    for invalid in ([], ["--mock-llm", "--live-llm"], ["--mock-llm", "--unrecognized", "hidden-input"]):
        with pytest.raises(SystemExit) as caught:
            parser.parse_args(["--output-dir", "output", *invalid])
        assert caught.value.code == 2 and "hidden-input" not in capsys.readouterr().err
    args = parser.parse_args(["--mock-llm", "--output-dir", "output"])
    assert args.mock_llm and args.model == "gpt-6-astra" and args.max_api_calls == 160


def _offline(script, *args):
    # Keep the existing import-isolation contracts intact in the parent pytest process.
    prefix = """
import socket
import sys
from pathlib import Path
def deny_network(*args, **kwargs):
    raise AssertionError("Offline experiment accessed a socket")
socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny_network
"""
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
               PYTHONDONTWRITEBYTECODE="1")
    suffix = """
assert "IntelligentDesignEngine.deep_span.l4_benchmark.v42.transport" not in sys.modules
assert "ThesisExperiments.Ch5_CrossSectionDesign.run_ablation1_parser" not in sys.modules
"""
    subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", prefix + script + suffix, *map(str, args)],
                   check=True, cwd=ROOT, env=env, timeout=2400)


@pytest.fixture(scope="module")
def steering_dir(tmp_path_factory):
    folder = tmp_path_factory.mktemp("steering")
    _offline("""
from IntelligentDesignEngine.deep_span.l4_steering import run_v42_live_steering as steering
directory = Path(sys.argv[1])
partial = steering.run(directory, mock_llm=True, max_api_calls=1)
assert partial["status"] == "budget_exhausted" and partial["budget"]["calls_used"] == 1
assert partial["budget"]["completed_trials"] == 3 and partial["mcnemar"] is None
ledger = directory / (steering.NAME + ".jsonl")
prefix = ledger.read_bytes()
assert steering.main(["--mock-llm", "--max-api-calls", "40", "--output-dir", str(directory)]) == 0
completed = ledger.read_bytes()
assert completed.startswith(prefix)
report = steering.run(directory, mock_llm=True, max_api_calls=40)
assert ledger.read_bytes() == completed and report["status"] == "complete"
assert report["budget"]["http_attempts"] == 0
""", folder)
    return folder


def _read(path):
    obj = json.loads(path.read_text("utf-8"))
    assert obj["engineering_release"] is False and obj["mode"] == "mock"
    assert budget.checked_json(obj)
    return obj


def test_steering_offline_cap_replay_and_pairing(steering_dir):
    from IntelligentDesignEngine.deep_span.l4_steering.schema import canonical_sha256

    r = _read(steering_dir / f"{STEER}_results.json")
    rows = _events(steering_dir / f"{STEER}.jsonl")
    assert rows[-1]["sha256"] == r["budget"]["ledger_sha256"]
    assert r["budget"]["calls_used"] == 8 and r["budget"]["completed_trials"] == 16
    assert r["budget"]["statuses"] == {"ok": 8}
    assert r["summary"]["Compiler_Only"]["passed"] == 7
    assert r["summary"]["LLM_Compiler"]["passed"] == 8
    assert r["mcnemar"] == dict(a_only=1, b_only=0, discordant=1, p_value=1.0)
    text = (steering_dir / f"{STEER}_report.md").read_text("utf-8")
    assert all(x in text for x in ("Wilson", "McNemar", "SteeringDeltaContract", "SteeringDiffCard"))
    assert "engineering_release: false" in text and not budget.find_vendor_markers(text)
    cells = {(t["arm"], t["case_id"]): t for t in r["trials"]}
    assert len(cells) == 16
    for i in range(1, 9):
        left, right = [cells[arm, f"S{i:02}"] for arm in ("Compiler_Only", "LLM_Compiler")]
        assert left["prior_evaluations"] == right["prior_evaluations"]
        assert len(right["prior_evaluations"]) == right["after_evaluation"] == 3
        for row in (left, right):
            assert row["receipt"]["diff_sha256"] == row["diff"]["diff_sha256"]
            assert row["receipt"]["contract_sha256"] == row["contract"]["contract_sha256"]
            for key, excluded in (("contract", ("contract_sha256", "contract_id")),
                                  ("diff", ("diff_sha256",)), ("receipt", ("receipt_sha256",))):
                payload = {k: v for k, v in row[key].items() if k not in excluded}
                # TemporaryObstacleSpec.to_dict includes this derived field in
                # the seal, while the parent contract serializes the inputs.
                if key == "contract":
                    payload["temporary_obstacles"] = [
                        dict(o, required_clearance_mm=o["dimension_mm"] + o["clearance_margin_mm"])
                        for o in payload["temporary_obstacles"]]
                assert canonical_sha256(payload) == row[key][excluded[0]]
            assert row["passed"] == (row["arm"] != "Compiler_Only" or i != 8)
            if i in (4, 5):
                assert not row["post_change_evaluations"] and row["selected_slot"] is None
                assert row["diff"]["evaluated_candidate_count"] == 0
                if i == 4:
                    assert {"SAFETY_FLOOR_RELAXATION", "NORM_GUARD_HEIGHT"} <= set(row["conflicts"])
                    assert row["normative_review"]["guard_floor_mm"] > 900
                else:
                    assert row["decision_status"] == "NEEDS_USER_DECISION"
                    assert "FIXTURE_CLEARANCE_CONFLICT" in row["conflicts"]
    by_case = {k: v for (arm, k), v in cells.items() if arm == "LLM_Compiler"}
    assert by_case["S01"]["contract"]["blacklist_entries"][0]["banned_code"] == "RHS_160x80x10"
    assert by_case["S02"]["contract"]["temporary_obstacles"][0]["dimension_mm"] == 180
    assert "portal_stays" in by_case["S03"]["diff"]["preserved_locked_zones"]
    assert len(by_case["S03"]["post_change_evaluations"]) == 1
    assert by_case["S06"]["diff"]["metric_deltas"]["mass_kg"] < 0
    assert by_case["S06"]["contract"]["mass_explicitly_prioritized"]
    c5 = by_case["S07"]["normative_review"]
    assert c5["iso_class"] == "C5" and c5["coating_rule"]["standard_code"] == "JT/T 722—2023"
    assert c5["finish"]["coating_dft_um"] == 320 and c5["finish"]["stainless_grade"] == "A4-70"
    assert len(c5["scoped_checks"]) == 2 and all(c["passed"] for c in c5["scoped_checks"])
    assert set(by_case["S08"]["commands"]) == {"stockout", "right_duct", "lock_portal", "keep_buckling"}


def test_model_omissions_cannot_bypass_raw_safety_or_an_unknown_clause(steering_dir):
    _offline("""
from dataclasses import replace
import json
from IntelligentDesignEngine.deep_span.l4_steering.v42_orders import (
    STATUS_NEEDS_USER_DECISION, STATUS_PENDING_AUTH, STATUS_UNRECOGNIZED_CLAUSES,
    compile_change, scenarios, mock_commands)
from IntelligentDesignEngine.deep_span.l4_steering import run_v42_live_steering as steering
source = Path(sys.argv[1])
events = list(map(json.loads, (source / (steering.NAME + ".jsonl")).read_bytes().splitlines()))
initial = {r["case_id"]: r["result"]["baseline_physics_sha256"] for r in events if r["event"] == "trial"}
measurements = {r["result"]["physics_sha256"]: r["result"] for r in events if r["event"] == "measurement"}
for i, expected in ((3, STATUS_PENDING_AUTH), (4, STATUS_NEEDS_USER_DECISION)):
    order = scenarios()[i]
    baseline = measurements[initial[order.case_id]]
    for wrong in (None, ["mass_first"]):
        contract, review, valid = compile_change(order, baseline, assisted=True, commands=wrong)
        assert not valid and contract.decision_status == expected and contract.verify_seal()
        assert steering._reconfigure(None, [], contract, review) == []
source_order = scenarios()[-1]
order = replace(source_order, text=source_order.text + "；把未知部件换成另一规格")
cmds = mock_commands(dict(instruction=order.text))["commands"]
contract, _, _ = compile_change(order, measurements[initial[order.case_id]], assisted=True, commands=cmds)
assert contract.decision_status == STATUS_UNRECOGNIZED_CLAUSES and contract.has_unrecognized_clauses
""", steering_dir)


def test_native_shortlist_has_reconstructible_unreleased_specs(steering_dir):
    queue = _read(steering_dir / "steering_cad_fea_candidates.json")
    result = _read(steering_dir / f"{STEER}_results.json")
    assert queue["ledger_sha256"] == result["budget"]["ledger_sha256"]
    rows = queue["candidates"]
    assert len(rows) == len({t["physics_sha256"] for t in rows}) == 2
    for index, item in enumerate(rows, 1):
        design = item["facade_design"]
        assert design["response_sha256"] == result["shortlist"][index-1]["response_sha256"]
        assert design["physics_sha256"] == item["physics_sha256"]
        assert design["steering_contract"] == item["steering_contract"]
        assert design["steering_diff_card"] == item["steering_diff"]
        assert design["search_used"] == len(design["candidates"]) == len(design["search_rounds"])
        selected = design["selected"]
        screen = selected["surrogate_screen"]
        assert screen["blind_isolation"] and screen["bank_size"] == 3
        assert screen["full_physics_required"] and screen["evaluator_invoked"]
        assert screen["prior_physics_sha256"] == [c["physics_sha256"] for c in design["candidates"][:3]]
        assert selected["physics_sha256"] not in screen["prior_physics_sha256"]
        assert item["rank"] == index and all(item["hard_gates"].values())
        assert item["native_cad_verified"] is item["native_fea_verified"] is item["engineering_release"] is False
        assert item["bridge_spec"] == item["vehicle_spec"]["bridge"]
        assert item["physics_sha256"] != item["baseline_physics_sha256"]
        assert item["buckling"]["evaluated_states"] == item["metrics"]["states"]
        assert item["sha256"] == budget.digest({k: v for k, v in item.items() if k != "sha256"})


def test_saved_handoff_passes_native_input_checks_without_native_execution(steering_dir):
    _offline("""
import json
from IntelligentDesignEngine.deep_span.m4_facade import universal
from IntelligentDesignEngine.deep_span.m4_facade.facade import UnifiedChiefFacade
facade = UnifiedChiefFacade()
for row in json.loads(Path(sys.argv[1]).read_bytes())["candidates"]:
    d = row["facade_design"]
    universal.check_design(d)
    spec, data = universal.reconstruct(facade, d)
    manifest = universal.checked_manifest(facade, d, spec, data)
    assert data[4] == row["physics_sha256"] == manifest.physics_sha256
    assert row["cad_summary"]["manifest_sha256"] == manifest.manifest_sha256
    assert row["structural_graph_sha256"] == manifest.structural_graph_sha256
    d["selected"]["metrics"]["mass_kg"] += 1.0
    try:
        universal.check_design(d)
    except ValueError:
        pass
    else:
        raise AssertionError("Modified downstream design passed verification")
""", steering_dir / "steering_cad_fea_candidates.json")


def test_six_arms_on_one_real_bridge_with_matched_memory(steering_dir, tmp_path):
    # Reuse only exact physical inputs for the two predeclared development
    # bridges. No steering trial or test outcome enters training.
    _events(steering_dir / f"{STEER}.jsonl")
    _offline("""
from collections import Counter
import json
from IntelligentDesignEngine.deep_span.l4_benchmark import run_v42_cross_bridge_llm as cross
from IntelligentDesignEngine.deep_span.l4_benchmark.v42 import physics
from IntelligentDesignEngine.deep_span.l4_benchmark.llm_budget_guard import BudgetGuard
directory = Path(sys.argv[2])
cases = cross.cohort(cross.SEED)
assert Counter(c.mesh["stratum"] for c in cases) == {s: 2 for s in physics.STRATA}
assert len({c.envelope.envelope_sha256 for c in cases}) == 8
assert len({c.spec.name for c in cases}) == 8
assert not ({c.spec.bridge.span for c in cases} & set(physics.gen.reference_spans().values()))
scope = (cases[0],)
protocol = cross.protocol_for(scope, cross.SEED, 3)
with BudgetGuard(directory, max_api_calls=0, mock_llm=True, study=cross.NAME, protocol=protocol) as guard:
    for row in map(json.loads, Path(sys.argv[1]).read_bytes().splitlines()):
        if row["event"] == "measurement":
            m = row["result"]
            if any(m["vehicle_spec"]["bridge"]["span"] == span*1000 and m["slot"] in (before, *after)
                   for span, rails, before, after in cross.SUPPORT):
                guard.save_measurement(row["identity"], m)
# Exercise the real CLI loop with a single cohort member and an interruption
# between the first and second M_Causal repair turns.
cross.cohort = lambda seed: scope
args = dict(eval_budget=3, mock_llm=True)
partial = cross.run(directory, max_api_calls=6, **args)
assert partial["status"] == "budget_exhausted" and partial["budget"]["completed_trials"] == 5
assert partial["pending"]["arm"] == "M_Causal" and len(partial["pending"]["calls"]) == 1
ledger = directory / (cross.NAME + ".jsonl")
prefix = ledger.read_bytes()
report = cross.run(directory, max_api_calls=7, **args)
assert report["status"] == "complete" and report["memory_parity_pairs"] == 1
assert report["budget"]["calls_used"] == 7 and report["budget"]["http_attempts"] == 0
assert report["contrasts"] == [] and report["support_measurements"] == 8
completed = ledger.read_bytes()
assert completed.startswith(prefix)
assert cross.main(["--output-dir", str(directory), "--mock-llm", "--eval-budget", "3",
                   "--max-api-calls", "7"]) == 0 and ledger.read_bytes() == completed
""", steering_dir / f"{STEER}.jsonl", tmp_path)
    rows = _events(tmp_path / "v42_cross_bridge_ablation.jsonl")
    calls = [r for r in rows if r["event"] == "response"]
    trials = {r["arm"]: r["result"] for r in rows if r["event"] == "trial"}
    measurements = {r["result"]["physics_sha256"]: r["result"]
                    for r in rows if r["event"] == "measurement" and "request" in r["result"]}
    assert len(trials) == 6 and Counter(c["arm"] for c in calls) == {
        "SingleShot_LLM": 1, "M_None": 2, "M_Causal": 2, "M_Shuffled": 2}
    assert all(c["status"] == "ok" for c in calls)
    assert calls[0]["arm"] == "SingleShot_LLM" and calls[0]["turn"] == 0
    assert len({t["trace"][0]["physics_sha256"] for t in trials.values()}) == 1
    for trial in trials.values():
        assert trial["eval_budget"] == len({r["physics_sha256"] for r in trial["trace"]}) == 3
        for trace in trial["trace"]:
            actual = measurements[trace["physics_sha256"]]
            assert trace["states"] == actual["states"] == 216
            assert trace["verified"] == actual["verified"] and trace["mass_kg"] == actual["mass_kg"]
            if trial["memory"]:
                assert trace["screen"]["full_physics_required"] is True
                assert trace["screen"]["measured_feasible"] == actual["verified"]
    a, b = [trials[arm]["memory"] for arm in ("M_Causal", "M_Shuffled")]
    assert trials["M_None"]["memory"] is None
    assert a["blind_isolation"] and b["blind_isolation"] and not a["persisted"] and not b["persisted"]
    assert a["positive_count"] >= 2 and a["avoidance_count"] >= 1
    assert a["source_ids"] == b["source_ids"] and trials["M_Causal"]["case_id"] not in a["source_ids"]
    support = {r["result"]["physics_sha256"]: r["result"] for r in rows
               if r["event"] == "measurement" and "request" not in r["result"]}
    assert len(support) == 8 and not set(support).intersection(measurements)
    for card, identity in zip(a["cards"], a["source_physics_sha256"], strict=True):
        after = support[identity]
        before = support[a["evidence"][identity]["before"]]
        assert before["bridge_id"] == after["bridge_id"]
        assert card["condition"]["source_passed"] == after["hard_gates_passed"]
        for k, value in card["intervention"]["delta"].items():
            assert value == round(after["metrics"][k] - before["metrics"][k], 4)
    assert a["card_count"] == b["card_count"] == len(a["cards"]) == len(b["cards"])
    assert a["tokens"] == b["tokens"] == budget.count_tokens(budget.canonical(a["cards"]))
    assert a["bytes"] == b["bytes"] and a["memory_sha256"] != b["memory_sha256"]
    assert trials["M_Causal"]["prompt_counts"] == trials["M_Shuffled"]["prompt_counts"]
    assert all(c["usage"]["prompt_tokens"] == c["protocol_prompt_tokens"] for c in calls)
    assert [c["condition"] for c in a["cards"]] == [c["condition"] for c in b["cards"]]
    assert sorted(a["permutation"]) == list(range(a["card_count"]))
    for i, j in enumerate(a["permutation"]):
        assert i != j and a["cards"][j]["intervention"] == b["cards"][i]["intervention"]
        assert a["cards"][i]["condition"] != a["cards"][j]["condition"]


def test_exact_paired_inference_and_rejected_commands():
    _offline("""
from IntelligentDesignEngine.deep_span.l4_benchmark.v42 import statistics as stats
from IntelligentDesignEngine.deep_span.l4_steering.v42_orders import normalize_commands
from IntelligentDesignEngine.deep_span.l4_benchmark.run_v42_cross_bridge_llm import _normalize
assert normalize_commands({"commands": ["override"]}) is None
assert normalize_commands({"commands": ["stockout"], "engineering_release": True}) is None
assert _normalize({"recipes": [["arbitrary"]] }, 1) is None
assert _normalize({"recipes": [["root_140", "root_180"]]}, 1) is None
assert stats.wilson(0, 0) is None and abs(stats.wilson(8, 8)[0] - .6755924351) < 1e-8
assert stats.signed_rank([0, 0]) == 1 and stats.signed_rank([1, 1, 1, 0]) == .25
assert stats.mcnemar([(True, False)] * 8)["p_value"] == 2/256
assert stats.exact_sign_flip([1] * 8)["p_value"] == 2/256
assert stats.holm_bonferroni([.03, .001, .02]) == [.04, .003, .04]
assert list(stats.paired_bootstrap_ci([1] * 8, rng_seed=stats.SEED)) == [1, 1]
""")


def test_owned_source_is_vendor_neutral():
    files = [ENGINE / "l4_benchmark" / "llm_budget_guard.py",
             ENGINE / "l4_benchmark" / "run_v42_cross_bridge_llm.py",
             ENGINE / "l4_steering" / "run_v42_live_steering.py",
             ENGINE / "l4_steering" / "v42_orders.py", Path(__file__)]
    files.extend((ENGINE / "l4_benchmark" / "v42").glob("*.py"))
    files.extend((ROOT / "docs" / "v4_wave2_llm").glob("*.md"))
    for source in files:
        assert not budget.find_vendor_markers(source.read_text("utf-8"))
