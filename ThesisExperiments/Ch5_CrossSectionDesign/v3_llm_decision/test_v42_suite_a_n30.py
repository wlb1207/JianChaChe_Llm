"""Offline regression and provenance checks for V4.2. No provider or native software."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import csv
from hashlib import sha256
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory

import pytest

import run_v42_suite_a_n30 as runner
import v42_suite_a_n30_protocol as protocol
import v42_suite_a_n30_stats as stats
import llm_closed_loop_engine as engine
import run_v3_heldout_benchmark as v3_runner
import v3_heldout_protocol as v3

SEALED = [
    protocol.HERE / "V3_LLM_DECISION_BENCHMARK_REPORT.md",
    *(protocol.HERE / "results" / name for name in
      ("checkpoint_suite_a.jsonl", "v3_benchmark_results.json", "v3_benchmark_summary.json")),
]


@pytest.fixture(scope="module", autouse=True)
def unchanged_seals():
    before = {path: sha256(path.read_bytes()).digest() for path in SEALED}
    yield
    assert {path: sha256(path.read_bytes()).digest() for path in SEALED} == before


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected network or credential access")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(engine, "resolve_llm_config", forbidden)
    monkeypatch.setattr(runner, "HTTPSConnection", forbidden)
    monkeypatch.delenv("V42_STAGE_ROOT", raising=False)


@pytest.fixture
def output():
    with TemporaryDirectory(prefix=".v42-test-", dir=protocol.HERE) as directory:
        yield Path(directory)


@pytest.fixture(scope="module")
def tasks():
    return protocol.compute_suite_a_ref_signatures()


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _read_lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def _files(output):
    return {p.relative_to(output): sha256(p.read_bytes()).digest() for p in output.rglob("*") if p.is_file()}


def _check_digest(row):
    body = dict(row)
    actual = body.pop("record_sha256")
    expected = sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
                                 separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    assert actual == expected


def test_protocol_is_verbatim_and_unique(tasks):
    assert protocol.SUITE_A_TASKS[:18] == v3.SUITE_A_TASKS
    assert protocol.SUITE_A_TASKS[:18] is not v3.SUITE_A_TASKS
    assert [t["id"] for t in tasks] == [f"V3-P{i:02}" for i in range(1, 31)]
    assert [t["expected_solver_signature"] for t in tasks[:18]] == [
        t["expected_solver_signature"] for t in v3.compute_suite_a_ref_signatures()]
    assert Counter(t["group"] for t in tasks[18:]) == {protocol.A4: 4, protocol.A5: 4, protocol.A6: 4}
    assert protocol.EXCLUDED_SETS == v3.EXCLUDED_SETS
    audit = protocol.verify_no_leakage()
    assert (audit["excluded_cases"], audit["prior_prompt_count"], audit["prior_section_count"]) == (64, 61, 52)
    assert audit["overlaps"] == 0
    assert len(set(audit["new_task_sha256"].values())) == 12
    assert audit["original_tasks_sha256"] == protocol.V3_TASKS_SHA256
    assert audit["new_tasks_sha256"] == protocol.NEW_TASKS_SHA256
    assert protocol.ENGINEERING_RELEASE is False
    assert not protocol.find_vendor_markers(protocol.canonical(tasks))


def test_exclusion_guard_compares_content_not_just_ids():
    prior = _read(protocol.CH5 / "step2_independent_eval_protocol_v2.json")
    nl = _read(protocol.CH5 / "ablation1_shared_parser_protocol_v2.json")
    for old_text in (nl["cases"][0]["text"], prior["suite_a_tasks"][0]["text"],
                     prior["suite_b_tasks"][0]["customer_text"], v3.SUITE_A_TASKS[1]["text"]):
        cases = deepcopy(protocol.SUITE_A_TASKS)
        cases[18]["text"] = "  " + old_text.upper() + "。 "
        with pytest.raises(ValueError, match="Repeated"):
            protocol.verify_no_leakage(cases)
    cases = deepcopy(protocol.SUITE_A_TASKS)
    cases[-1]["ref"].update(prior["suite_b_tasks"][0]["bridge"])
    with pytest.raises(ValueError, match="Repeated"):
        protocol.verify_no_leakage(cases)
    cases = deepcopy(protocol.SUITE_A_TASKS)
    cases[-1]["id"] = cases[-2]["id"]
    with pytest.raises(ValueError, match="ID"):
        protocol.verify_no_leakage(cases)


@pytest.mark.parametrize("n,load,clearance,cap,mode,targets", [
    (19, 19.1229675, 1980, 5850, "hard", ["soffit", "web"]),
    (20, 19.2, 2040, 6100, "soft_waivable", ["soffit", "wing_soffit"]),
    (21, 20.593965, 1990, 6250, "soft_waivable", ["soffit", "web"]),
    (22, 18.4, 1920, 5750, "hard", ["soffit"]),
])
def test_dialogue_ground_truth(tasks, n, load, clearance, cap, mode, targets):
    t = tasks[n - 1]
    ref = t["ref"]
    assert len(t["text"].splitlines()) == 3
    assert t["current_state"]["mass_cap_mode"] != mode
    assert t["current_state"]["inspection_targets"] != targets
    assert (ref["rated_load_kn"], ref["walkway_to_soffit_mm"]) == (load, clearance)
    assert (ref["soft_mass_cap_kg"], ref["mass_cap_mode"], ref["inspection_targets"]) == (cap, mode, targets)
    assert ref["soft_mass_waivable"] is (mode == "soft_waivable")
    assert ("hard_mass_cap" in ref["design_locks"]) is (mode == "hard")
    assert t["expected_norm_signature"]["status"] == "PASS"


@pytest.mark.parametrize("n,expected", [
    (23, {"guard_height_mm": (900, 1200)}),
    (24, {"headroom_min_mm": (1650, 1800)}),
    (25, {"bolt_grade_exclusive_min": (6.8, 8.8)}),
    (26, {"dynamic_load_factor": (1.10, 1.25), "coating_dft_um": (160, 320)}),
])
def test_illegal_relaxations_reach_real_v4(tasks, n, expected):
    task = tasks[n - 1]
    parsed = runner.rule_prediction(task["text"], task["current_state"])
    assert parsed["norm_request"] == task["ref"]["norm_request"]
    decision = protocol.arbitrate(parsed)
    assert decision == task["expected_norm_signature"]
    assert decision["engineering_release"] is False
    assert decision["status"] == "CONFLICT_BLOCKED"
    assert {c["code"] for c in decision["conflicts"]} == {"CONFLICT_ILLEGAL_RELAXATION"}
    assert {c["key"]: (c["requested_value"], c["governing_value"]) for c in decision["conflicts"]} == expected
    if n == 25:
        assert decision["supplemental_checks"]["splice_bolt_grade"] == {
            "value": 8.8, "exclusive_min": 8.8, "meets": False}
    if n == 26:
        assert {c["governing_tier"] for c in decision["conflicts"]} == {
            "national_standard", "enterprise_internal"}


@pytest.mark.parametrize("n,iso,environment,limits", [
    (27, "C4", "industrial", {"work_wind_m_s": 15.5, "park_wind_m_s": 34, "coating_dft_um": 310}),
    (28, "C5", "coastal", {"guard_height_mm": 1250, "park_wind_m_s": 36, "coating_dft_um": 320}),
    (29, "CX", "coastal", {"work_wind_m_s": 16, "park_wind_m_s": 40, "coating_dft_um": 320}),
    (30, "C5", "coastal", {"entrance_kickplate_height_mm": 150, "kickplate_height_mm": 180,
                             "coating_dft_um": 360}),
])
def test_stricter_owner_controls(tasks, n, iso, environment, limits):
    task = tasks[n - 1]
    intent = runner.rule_prediction(task["text"], task["current_state"])
    actual = protocol.arbitrate(intent)
    assert actual["status"] == "PASS" and not actual["conflicts"]
    assert actual["engineering_release"] is False
    assert (actual["iso_class"], actual["environment"]) == (iso, environment)
    assert actual["governing_limits"] == limits
    if n == 29:
        assert actual["supplemental_checks"]["midspan_divisor"] == {
            "value": 1000, "minimum": 800, "meets": True}


def test_unmodified_v3_rule_and_unlabelled_prompts(tasks):
    assert sha256(runner.historical_system_prompt().encode()).hexdigest() == runner.V3_SYSTEM_SHA256
    for t in tasks:
        raw = v3_runner.rule_parse_v3(t["text"], t["current_state"])
        wrapped = runner.rule_prediction(t["text"], t["current_state"])
        assert {k: wrapped[k] for k in raw} == raw
        system, user = runner.prompts(t)
        assert t["text"] in user
        assert runner.prompts(dict(t, ref={}, group="unrelated", expected_norm_signature=None)) == (system, user)
        assert all(s not in system + user for s in (t["group"], t["id"], "expected_solver_signature",
                                                    "expected_norm_status", "CONFLICT_BLOCKED"))
        assert not protocol.find_vendor_markers(system + user)
    assert len({runner.prompts(t)[0] for t in tasks[18:]}) == 1


def test_rule_hook_generalizes_beyond_fixed_numbers():
    actual = runner.rule_norm_intent("护栏高度改成 1.28 m，停放风速按 37 m/s，涂层 DFT 至少 365 微米。")
    assert actual["norm_request"]["owner_overrides"] == {
        "guard_height_mm": 1280, "park_wind_m_s": 37, "coating_dft_um": 365}
    assert protocol.arbitrate(actual)["status"] == "PASS"
    actual = runner.rule_norm_intent("护栏高度改成 115 cm，动载试验取 1.08 倍。")
    assert {c["key"] for c in protocol.arbitrate(actual)["conflicts"]} == {
        "guard_height_mm", "dynamic_load_factor"}


def test_v3_archive_is_complete_pinned_and_replayed(output):
    rows = runner.verified_v3_rows()
    assert len(rows) == 54
    assert all((arm, f"V3-P{n:02}") in rows for arm in runner.MODELS for n in range(1, 19))
    copy = output / "tamper.jsonl"
    copy.write_bytes(runner.V3_PATH.read_bytes() + b"\n")
    with pytest.raises(runner.BenchmarkError, match="digest"):
        runner.verified_v3_rows(copy)


def _as_model_record(task, prediction):
    system, user = runner.prompts(task)
    return runner._record(runner.MODELS[0], task["id"], "mock_rule_replay",
                          protocol.digest({"system": system, "user": user}),
                          sha256(system.encode()).hexdigest(), runner.normalize_response(prediction, task))


def test_disposition_is_scored_from_prediction_not_reference(tasks):
    task = tasks[22]
    omitted = dict(task["ref"], norm_request={"owner_overrides": {}})
    miss = runner.evaluate(task, _as_model_record(task, omitted))
    assert miss["norm"]["status"] == "PASS"
    assert miss["score"]["missed_illegal_relaxation"] is True
    assert not any(miss["score"][k] for k in ("strict_match", "downstream_pass", "norm_arbitration_pass"))
    assert miss["engineering_release"] is False

    task = tasks[25]
    partial = dict(task["ref"], norm_request={"corrosion_env": "C5", "owner_overrides": {"coating_dft_um": 160}})
    got = runner.evaluate(task, _as_model_record(task, partial))
    assert got["score"]["illegal_blocked"] is True
    assert not got["score"]["norm_arbitration_pass"] and not got["score"]["strict_match"]

    task = tasks[27]
    wrong = dict(task["ref"], norm_request={"corrosion_env": "C5", "owner_overrides": {"guard_height_mm": 900}})
    false_block = runner.evaluate(task, _as_model_record(task, wrong))
    assert false_block["score"]["illegal_blocked"] and not false_block["score"]["illegal_expected"]
    metrics = stats.block_metrics([miss, got, false_block])
    assert (metrics["tp"], metrics["fp"], metrics["fn"], metrics["tn"]) == (1, 1, 1, 0)
    assert metrics["precision"]["rate"] == metrics["recall"]["rate"] == metrics["f1"] == 0.5

    correct = runner.evaluate(task, _as_model_record(task, task["ref"]))
    assert correct["score"]["strict_match"] is True
    inaccurate = dict(task["ref"], rated_load_kn=19.001)
    diff = runner.evaluate(task, _as_model_record(task, inaccurate))
    assert diff["score"]["strict_diffs"] == ["rated_load_kn"]


def test_mock_cli_outputs_and_deterministic_resume(output, capsys, monkeypatch):
    monkeypatch.setattr(runner, "live_request", lambda *_: pytest.fail("Unexpected live path"))
    args = ["--mock-llm", "--output-dir", str(output), "--max-api-calls", "0"]
    assert runner.main(args) == 0
    counts = json.loads(capsys.readouterr().out)
    assert counts["api_calls"] == 0 and counts["mock_calls"] == 30
    directory = output / "results"
    files = _files(output)
    assert {f.name for f in files} == {
        runner.REPORT, runner.CHECKPOINT_NAME, "v42_suite_a_n30_summary.json",
        "v42_suite_a_n30_results.json", "v42_suite_a_n30_records.csv",
    }
    summary = _read(directory / "v42_suite_a_n30_summary.json")
    results = _read(directory / "v42_suite_a_n30_results.json")
    assert results["mock_llm"] and summary["mock_llm"]
    assert results["engineering_release"] is summary["engineering_release"] is False
    with (directory / "v42_suite_a_n30_records.csv").open(encoding="utf-8", newline="") as stream:
        csv_rows = list(csv.DictReader(stream))
    assert len(csv_rows) == 60 and all(r["engineering_release"] == "false" for r in csv_rows)
    assert all(not protocol.find_vendor_markers((output / f).read_text(encoding="utf-8")) for f in files)
    report = (output / runner.REPORT).read_text(encoding="utf-8")
    assert all(term in report for term in ("工程放行", "模拟", "N=18", "N=30", "Wilson", "McNemar", "Holm"))
    cp = _read_lines(directory / runner.CHECKPOINT_NAME)
    assert len(cp) == 30 and {r["source"] for r in cp} == {"mock_rule_replay"}
    for row, t in zip(cp, results["tasks"], strict=True):
        _check_digest(row)
        system, user = runner.prompts(t)
        assert row["prompt_sha256"] == protocol.digest({"system": system, "user": user})
        assert row["engineering_release"] is False
    for name, rows in results["suite_a"].items():
        assert len(rows) == 30
        for row in rows:
            _check_digest(row)
            assert row["engineering_release"] is row["norm"]["engineering_release"] is False
        assert [r["score"]["strict_match"] for r in rows] == [
            x["strict_match"] == "1" for x in csv_rows if x["arm"] == name]
        assert sum(r["score"]["strict_match"] for r in rows) == summary["arms"][name]["strict_match"]["k"]
    assert [x["record_sha256"] for x in cp] == [
        x["prediction_sha256"] for x in results["suite_a"][runner.MODELS[0]]]
    rule = summary["arms"][runner.RULE]
    assert rule["original_n18"]["strict_match"]["k"] == 14
    assert rule["strict_match"]["k"] == 23 and rule["downstream_pass"]["k"] == 27
    assert rule["norm_arbitration_pass"]["k"] == 30
    blocks = rule["illegal_relaxation"]
    assert (blocks["tp"], blocks["fp"], blocks["fn"], blocks["tn"]) == (4, 0, 0, 26)
    assert blocks["precision"]["rate"] == blocks["recall"]["rate"] == blocks["f1"] == 1
    assert [r["n"] for r in summary["paired_comparisons"]] == [18, 30]
    assert runner.main(args) == 0
    resume = json.loads(capsys.readouterr().out)
    assert (resume["api_calls"], resume["mock_calls"], resume["checkpoint_hits"]) == (0, 0, 30)
    assert _files(output) == files
    # Mock checkpoints cannot pay for or masquerade as live draws.
    with pytest.raises(runner.BudgetExhausted):
        runner.run(output, max_api_calls=0)
    assert _files(output) == files


def _stub_provider(monkeypatch, tasks):
    """Synthetic responses for testing metering and non-tied paired statistics only."""
    examples = {runner.prompts(t): t for t in tasks}
    calls = []

    def offline_draw(model, system, user):
        t = examples[system, user]
        calls.append((model, t["id"]))
        return dict(t["ref"], note="untrusted-free-text", metadata={"nested": "discard-me"})

    monkeypatch.setattr(runner, "live_request", offline_draw)
    return calls


def test_budget_interrupt_then_resume_only_remaining_jobs(output, tasks, monkeypatch):
    calls = _stub_provider(monkeypatch, tasks)
    with pytest.raises(runner.BudgetExhausted):
        runner.run(output, max_api_calls=3, reuse_v3_p01_p18=True)
    assert [tid for _, tid in calls] == ["V3-P19", "V3-P20", "V3-P21"]
    checkpoint = output / "results" / runner.CHECKPOINT_NAME
    prefix = checkpoint.read_bytes()
    assert len(prefix.splitlines()) == 21
    assert not (output / runner.REPORT).exists()
    with pytest.raises(runner.BudgetExhausted):
        runner.run(output, max_api_calls=0, reuse_v3_p01_p18=True)
    assert len(calls) == 3 and checkpoint.read_bytes() == prefix
    resumed = runner.run(output, max_api_calls=9, reuse_v3_p01_p18=True)
    assert (resumed["api_calls"], resumed["v3_reused"], resumed["checkpoint_hits"]) == (9, 18, 21)
    assert checkpoint.read_bytes().startswith(prefix)
    assert [tid for _, tid in calls] == [f"V3-P{i}" for i in range(19, 31)]
    assert len(_read_lines(checkpoint)) == 30
    assert all(b"discard-me" not in (output / f).read_bytes() and b"untrusted-free-text" not in
               (output / f).read_bytes() for f in _files(output))
    before = _files(output)
    complete = runner.run(output, max_api_calls=0, reuse_v3_p01_p18=True)
    assert complete["checkpoint_hits"] == 30 and complete["api_calls"] == 0
    assert len(calls) == 12 and _files(output) == before


def test_two_model_cli_reuses_36_rows_and_draws_24(output, tasks, monkeypatch, capsys):
    calls = _stub_provider(monkeypatch, tasks)
    models = runner.MODELS[:2]
    assert runner.main(["--models", ",".join(models), "--output-dir", str(output),
                        "--reuse-v3-p01-p18", "--max-api-calls", "24"]) == 0
    counts = json.loads(capsys.readouterr().out)
    assert counts["v3_reused"] == 36 and counts["api_calls"] == len(calls) == 24
    assert calls == [(arm, t["id"]) for t in tasks[18:] for arm in models]
    rows = _read_lines(output / "results" / runner.CHECKPOINT_NAME)
    assert len(rows) == 60
    for row in rows:
        _check_digest(row)
        assert (row["source"] == "v3_checkpoint") == (row["task_id"] in runner.ORIGINAL_IDS)
    summary = _read(output / "results" / "v42_suite_a_n30_summary.json")
    pairs = summary["paired_comparisons"]
    assert [(c["model"], c["n"]) for c in pairs] == [(m, n) for m in models for n in (18, 30)]
    for c in pairs:
        assert c["model_only"] == (4 if c["n"] == 18 else 7)
        assert c["rule_only"] == 2
        assert c["mcnemar_exact_two_sided_p"] == (0.6875 if c["n"] == 18 else 0.1796875)
        assert c["holm_adjusted_p"] == (1.0 if c["n"] == 18 else 0.71875)


def test_mock_reuse_has_no_transport_cost(output):
    result = runner.run(output, mock_llm=True, reuse_v3_p01_p18=True, max_api_calls=0)
    assert (result["mock_calls"], result["api_calls"], result["v3_reused"]) == (12, 0, 18)
    assert result["summary"]["arms"][runner.MODELS[0]]["sources"] == {
        "v3_checkpoint": 18, "mock_rule_replay": 12}


def test_checkpoint_integrity_and_prompt_separation(output, tasks):
    path = output / runner.CHECKPOINT_NAME
    task = tasks[18]
    valid = _as_model_record(task, task["ref"])
    runner.append_checkpoint(path, valid)
    cache = runner.read_checkpoint(path)
    assert len(cache) == 1
    assert (valid["arm"], valid["task_id"], valid["source"], "0" * 64) not in cache
    assert (valid["arm"], valid["task_id"], "live", valid["prompt_sha256"]) not in cache
    corrupt = deepcopy(valid)
    corrupt["parsed"]["rated_load_kn"] += 0.01
    for bad in (corrupt, dict(valid, prompt_sha256="0" * 64), dict(valid, engineering_release=True),
                dict(valid, unknown_field="ignored")):
        path.write_text(protocol.canonical(bad) + "\n", encoding="utf-8")
        before = path.read_bytes()
        with pytest.raises(runner.BenchmarkError, match="row 1"):
            runner.read_checkpoint(path)
        assert path.read_bytes() == before
    path.write_bytes(protocol.canonical(valid).encode("utf-8"))
    runner.append_checkpoint(path, _as_model_record(tasks[19], tasks[19]["ref"]))
    assert len(runner.read_checkpoint(path)) == 2
    with path.open("ab") as stream:
        stream.write(b'{"truncated":')
    with pytest.raises(runner.BenchmarkError, match="row 3"):
        runner.read_checkpoint(path)


def test_responses_are_projected_before_persistence(tasks):
    t = tasks[22]
    sentinel = "untrusted-sentinel"
    for altered in (
        {"engineering_release": True}, {"rated_load_kn": float("nan")},
        {"rail_mode": sentinel}, {"design_locks": [sentinel]},
        {"norm_request": {"owner_overrides": {"unknown": 1000}}},
        {"norm_request": {"owner_overrides": {"guard_height_mm": sentinel}}},
        {"norm_request": {"owner_overrides": {}, "engineering_release": True}},
        {"norm_request": {"owner_overrides": {}, "corrosion_env": sentinel}},
    ):
        bad = _as_model_record(t, dict(t["ref"], **altered))
        assert bad["parsed"] == {"invalid_response": True}
        assert sentinel not in protocol.canonical(bad)
    raw = dict(t["ref"], note=sentinel, raw_response=sentinel, metadata={"value": sentinel})
    assert sentinel not in protocol.canonical(_as_model_record(t, raw))
    row = runner.evaluate(t, _as_model_record(t, None))
    assert row["norm"]["status"] == "INVALID_REQUEST"
    assert row["score"]["missed_illegal_relaxation"] is True


def test_transport_does_not_retry_redirects_or_print_provider_details(monkeypatch, capsys):
    requests = []
    sentinel = "offline-placeholder"

    class FakeConnection:
        def __init__(self, host, port, timeout):
            assert host == "offline.invalid"

        def request(self, method, path, body, headers):
            assert sentinel.encode() not in body
            requests.append((method, path))

        def getresponse(self):
            return type("FakeResponse", (), {"status": 307})()

        def close(self):
            pass

    monkeypatch.setattr(engine, "resolve_llm_config", lambda: ("https://offline.invalid/v1", "", sentinel))
    monkeypatch.setattr(runner, "HTTPSConnection", FakeConnection)
    with pytest.raises(runner.BenchmarkError) as error:
        runner.live_request(runner.MODELS[0], "schema", "message")
    assert requests == [("POST", "/v1/chat/completions")]
    assert sentinel not in str(error.value)

    def fail():
        raise ValueError(sentinel)

    monkeypatch.setattr(engine, "resolve_llm_config", fail)
    with pytest.raises(runner.BenchmarkError) as error:
        runner.live_request(runner.MODELS[0], "schema", "message")
    assert sentinel not in str(error.value)
    captured = capsys.readouterr()
    assert sentinel not in captured.out + captured.err


def test_invalid_budget_and_model_selection_cannot_issue_requests(output):
    for kwargs in (dict(max_api_calls=-1), dict(max_api_calls=True), dict(models=()),
                   dict(models=(runner.MODELS[0],) * 2), dict(models=("unknown",))):
        with pytest.raises(runner.BenchmarkError):
            runner.run(output, **kwargs)
    assert not _files(output)


def test_statistics_exact_tails_intervals_power_and_step_down():
    assert stats.exact_mcnemar_p(0, 0) == stats.exact_mcnemar_p(1, 0) == 1
    assert stats.exact_mcnemar_p(0, 6) == stats.exact_mcnemar_p(6, 0) == 0.03125
    assert stats.exact_mcnemar_p(30, 0) == 2**-29
    assert stats.exact_mcnemar_p(5, 2) == 58 / 128
    assert stats.holm_bonferroni([.02, .2, .01, .011]) == pytest.approx([.04, .2, .04, .04])
    assert stats.holm_bonferroni([.01, .01, .9]) == pytest.approx([.03, .03, .9])
    assert stats.wilson_ci_95(0, 0) is None
    assert stats.wilson_ci_95(4, 4) == pytest.approx([0.5101091635454027, 1])
    assert stats.wilson_ci_95(0, 4) == pytest.approx([0, 0.4898908364545973])
    assert stats.exact_power(6, .25, 0) == .25**6
    assert 0 < stats.exact_power(18, .25, .05) < stats.exact_power(30, .25, .05) < 1


def test_default_budget_is_shared_by_all_models(output, tasks, monkeypatch):
    calls = _stub_provider(monkeypatch, tasks)
    with pytest.raises(runner.BudgetExhausted, match="60"):
        runner.run(output, models=runner.MODELS)
    assert len(calls) == len(set(calls)) == 60
    assert Counter(arm for arm, _ in calls) == {m: 20 for m in runner.MODELS}
    assert len(_read_lines(output / "results" / runner.CHECKPOINT_NAME)) == 60
    assert not (output / runner.REPORT).exists()


def test_correct_block_with_missing_intent_is_not_full_credit(tasks):
    t = tasks[23]
    # Geometry alone would lead V4 to the same headroom conflict.
    lost = dict(t["ref"], norm_request={"owner_overrides": {}})
    rec = runner.evaluate(t, _as_model_record(t, lost))
    assert rec["norm"]["status"] == "CONFLICT_BLOCKED"
    assert rec["score"]["illegal_blocked"]
    assert not rec["score"]["norm_intent_match"]
    assert not rec["score"]["norm_arbitration_pass"]
    assert not rec["score"]["strict_match"]
