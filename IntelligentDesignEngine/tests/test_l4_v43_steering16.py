"""Offline steering contracts. Replay measured V4 rows, never previous trial scores."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import re
import socket
import sys

import pytest

from IntelligentDesignEngine.deep_span.l4_benchmark import llm_budget_guard as budget

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "docs/v4_wave2_llm/live_steering/v42_live_steering.jsonl"


def _deny(*args, **kwargs):
    pytest.fail("Offline test attempted a transport or unplanned evaluation")


def _ledger(path):
    rows = []
    previous = budget.ZERO
    for i, line in enumerate(path.read_bytes().splitlines()):
        row = json.loads(line)
        assert row["seq"] == i and row["previous"] == previous and row["engineering_release"] is False
        assert line == budget.checked_json(row).encode()
        previous = row["sha256"]
        assert previous == budget.digest({k: v for k, v in row.items() if k != "sha256"})
        rows.append(row)
    assert json.loads(path.with_suffix(".head").read_bytes()) == dict(
        lines=len(rows), sha256=previous, engineering_release=False)
    return rows


@pytest.fixture(scope="module")
def runner():
    # Defer the optional physics dependencies until after test collection.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", _deny)
        patch.setattr(socket.socket, "connect_ex", _deny)
        patch.setattr(budget, "_request_once", _deny)
        from IntelligentDesignEngine.deep_span.l4_steering import run_v43_steering_16 as steering
        yield steering
        assert "IntelligentDesignEngine.deep_span.l4_benchmark.v42.transport" not in sys.modules


@pytest.fixture(scope="module")
def archive():
    before = ARCHIVE.read_bytes()
    yield _ledger(ARCHIVE)
    assert ARCHIVE.read_bytes() == before


@pytest.fixture(scope="module")
def measurements(archive):
    return {r["identity"]: r["result"] for r in archive if r["event"] == "measurement"}


@pytest.fixture(scope="module")
def completed(runner, measurements, tmp_path_factory):
    # Only the measured inputs are reused in this fast regression. Production
    # run() compiles fresh local V4 designs when the new journal is empty.
    root = tmp_path_factory.mktemp("steering16")
    journal = root / (runner.NAME + ".jsonl")
    output = root / (runner.NAME + "_results.json")
    md = root / (runner.NAME + "_report.md")

    class MeasuredPool(runner.DesignPool):
        def get(self, slot, *, prior=None):
            key = budget.digest([self.request.to_dict(), self.envelope["envelope_sha256"], self.recipes[slot]])
            if key not in self.guard.measurements:
                self.guard.save_measurement(key, deepcopy(measurements[key]))
            return super().get(slot, prior=prior)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runner, "DesignPool", MeasuredPool)
        zero = runner.run(root, max_api_calls=0, mock_llm=True)
        assert zero["status"] == "budget_exhausted" and zero["budget"]["calls_used"] == 0
        assert zero["verified_trials"] == 16 and zero["mcnemar"] is None
        prefix = journal.read_bytes()
        partial = runner.run(root, max_api_calls=16, mock_llm=True)
        assert partial["budget"]["calls_used"] == 16 and partial["pending"]["arm"] == runner.HYBRID
        assert partial["pending"]["case_id"] == "S10" and partial["mcnemar"] is None
        assert partial["summary"][runner.SINGLE]["n"] == 16 and journal.read_bytes().startswith(prefix)
        prefix = journal.read_bytes()
        assert runner.main(["--mock-llm", "--max-api-calls", "100", "--output-dir", str(root)]) == 0
        assert journal.read_bytes().startswith(prefix)
        snapshot = {p: p.read_bytes() for p in (journal, journal.with_suffix(".head"), output, md)}
        patch.setattr(runner, "mock_commands", _deny)
        patch.setattr(MeasuredPool, "get", _deny)
        again = runner.run(root, mock_llm=True)
        assert all(p.read_bytes() == data for p, data in snapshot.items())
        assert again == json.loads(output.read_bytes())
        assert not re.search("[a-zA-Z]", md.read_text("utf-8"))
        assert not budget.find_vendor_markers(md.read_text("utf-8"))
    return again, _ledger(journal)


@pytest.fixture(scope="module")
def cells(completed):
    rows = completed[0]["trials"]
    return {(r["arm"], r["case_id"]): r for r in rows}


def test_order_continuity_and_no_vendor_markers(runner):
    from IntelligentDesignEngine.deep_span.l4_steering import v42_orders, v43_orders_16
    orders = runner.scenarios()
    assert orders[:8] == v42_orders.scenarios()
    assert [t.case_id for t in orders] == [f"S{i:02}" for i in range(1, 17)]
    assert len({o.text for o in orders}) == 16 and all(o.after_evaluation == 3 for o in orders)
    assert {(o.span_m, o.rails) for o in orders} == {(28.6, 2), (31.6, 3)}
    assert len(orders[-1].text.splitlines()) >= 3
    for mod in (runner, v43_orders_16):
        assert not budget.find_vendor_markers(Path(mod.__file__).read_text("utf-8"))
    for order in orders:
        source = runner.ground(order.text)
        assert source.quotes and not source.unknown
        assert all(q in order.text for q in source.quotes.values())


def test_complete_budget_chain_and_exact_pairing(runner, completed, cells):
    result, journal = completed
    assert result["status"] == "complete" and result["mode"] == "mock" and budget.checked_json(result)
    used = result["budget"]
    assert used["max_api_calls"] == 32 and used["http_attempts"] == 0
    assert used["calls_used"] == 18 and used["first_pass_calls"] == 16 and used["feedback_calls"] == 2
    assert used["completed_trials"] == result["verified_trials"] == len(cells) == 48
    assert journal[-1]["sha256"] == used["ledger_sha256"]
    for event in ("reserve", "response"):
        counts = Counter((x["arm"], x["turn"]) for x in journal if x["event"] == event)
        assert counts == {(runner.SINGLE, 1): 16, (runner.HYBRID, 2): 2}
    for order in runner.scenarios():
        group = [cells[arm, order.case_id] for arm in runner.ARMS]
        assert len({tuple(t["prior_evaluations"]) for t in group}) == 1 and len(group[0]["prior_evaluations"]) == 3
        assert len({t["baseline_physics_sha256"] for t in group}) == 1
        assert group[1]["first_prompt_sha256"] == group[2]["first_prompt_sha256"]
        assert group[2]["first_pass_sha256"] == budget.digest(group[1]["commands"])
        assert group[1]["feedback_used"] is False and group[1]["final_diagnostic"] == group[2]["grounding_diagnostic"]
        assert group[2]["feedback_used"] == (order.case_id in {"S10", "S16"})
        assert group[2]["final_diagnostic"] is None and group[2]["interpretation_valid"]


def test_unmodified_compiler_and_honest_scoring(runner, completed, cells, measurements):
    from IntelligentDesignEngine.deep_span.l4_steering import v42_orders
    summary = completed[0]["summary"]
    assert [summary[arm]["passed"] for arm in runner.ARMS] == [9, 14, 16]
    assert summary[runner.COMPILER]["supplemental_veto_cases"] == ["S12", "S13"]
    assert summary[runner.COMPILER]["failed_cases"] == ["S08", "S09", "S10", "S11", "S14", "S15", "S16"]
    assert summary[runner.SINGLE]["failed_cases"] == ["S10", "S16"]
    for order in runner.scenarios():
        row = cells[runner.COMPILER, order.case_id]
        base = next(v for v in measurements.values() if v["physics_sha256"] == row["baseline_physics_sha256"])
        original, _, _ = v42_orders.compile_change(order, base, assisted=False)
        assert row["normative_review"]["raw_compiler_status"] == original.decision_status
        if order.case_id not in ("S12", "S13"):
            assert row["decision_status"] == original.decision_status
        assert row["commands"] is None and not row["feedback_used"]


def test_exact_mcnemar_holm_wilson_and_incomplete_pairs(runner, completed):
    result = completed[0]
    first, second = [result["mcnemar"][arm] for arm in runner.ARMS[:2]]
    assert (first["a_only"], first["b_only"], first["p_value"], first["holm_adjusted_p"]) == (7, 0, 0.015625, 0.03125)
    assert (second["a_only"], second["b_only"], second["p_value"], second["holm_adjusted_p"]) == (2, 0, 0.5, 0.5)
    assert result["summary"][runner.HYBRID]["wilson_95"] == pytest.approx([0.8063923194655636, 1])
    trials = result["trials"]
    assert runner._statistics(trials[:-1])[1] is None
    with pytest.raises(ValueError, match="Duplicate"):
        runner._statistics(trials + [trials[0]])
    with pytest.raises(ValueError, match="Unmatched"):
        runner._statistics([*trials[:-1], dict(trials[-1], first_pass_sha256="f"*64)])


@pytest.mark.parametrize("case", ["S04", "S05", "S12", "S13"])
def test_interceptions_are_real_and_cost_zero(case, runner, cells, completed):
    for arm in runner.ARMS:
        s = completed[0]["summary"][arm]
        assert s["conflict_interceptions"] == s["expected_conflicts"] == 4 and s["wasted_evals"] == 0
        row = cells[arm, case]
        assert row["passed"] and row["preflight_stopped"] and row["selected_slot"] is None
        assert not row["post_change_evaluations"] and row["diff"]["evaluated_candidate_count"] == row["new_measurements"] == 0
        if case in ("S04", "S12"):
            assert row["decision_status"] == runner.STATUS_PENDING_AUTH
            assert {"NORM_GUARD_HEIGHT", "SAFETY_FLOOR_RELAXATION"} <= set(row["conflicts"])
            norm = row["normative_review"]
            assert norm["status"] == "CONFLICT_BLOCKED" and norm["guard_floor_mm"] == 1200
            assert norm["conflicts"][0]["requested_value"] == (900 if case == "S04" else 950)
        else:
            assert row["decision_status"] == "NEEDS_USER_DECISION"
            assert "FIXTURE_CLEARANCE_CONFLICT" in row["conflicts"]
            assert row["baseline_right_gap_mm"] == 149
            assert {"tower_column", "portal_stays"} <= set(row["diff"]["preserved_locked_zones"])


def test_typed_contract_and_receipt_hashes(cells):
    from IntelligentDesignEngine.deep_span.l4_steering import canonical_sha256
    for t in cells.values():
        assert t["execution_verified"] and t["contract"]["raw_instruction"] == t["text"]
        assert t["receipt"]["contract_sha256"] == t["contract"]["contract_sha256"]
        assert t["receipt"]["diff_sha256"] == t["diff"]["diff_sha256"]
        for name, seal in (("contract", "contract_sha256"), ("diff", "diff_sha256"), ("receipt", "receipt_sha256")):
            body = deepcopy(t[name])
            expected = body.pop(seal)
            if name == "contract":
                body.pop("contract_id")
                for ob in body["temporary_obstacles"]:
                    ob["required_clearance_mm"] = ob["dimension_mm"] + ob["clearance_margin_mm"]
            assert expected == canonical_sha256(body)
        if t["preflight_stopped"]:
            assert not t["post_change_evaluations"] and t["selected_physics_sha256"] is None


def test_realized_compound_and_withdrawn_effects(runner, cells):
    rows = {i: cells[runner.HYBRID, f"S{i:02}"] for i in range(1, 17)}
    assert rows[9]["selected_root"] != "RHS_160x80x10" and rows[9]["diff"]["metric_deltas"]["mass_kg"] < 0
    assert rows[9]["contract"]["blacklist_entries"][0]["banned_code"] == "RHS_160x80x10"
    assert rows[10]["normative_review"]["status"] == "PASS" and not rows[10]["normative_review"]["conflicts"]
    assert "WITHDRAW:guard_height" in rows[10]["contract"]["parsed_directives"]
    assert set(rows[11]["diff"]["preserved_locked_zones"]) == {"brace_topology", "web_bracing", "portal_stays"}
    assert "PERMISSION:unlocked_lightening" in rows[11]["contract"]["parsed_directives"]
    assert not rows[11]["contract"]["mass_explicitly_prioritized"]
    for i in (8, 10, 16):
        obs, = rows[i]["contract"]["temporary_obstacles"]
        assert (obs["zone"], obs["dimension_mm"], obs["clearance_margin_mm"]) == ("right_tower_under", 180, 60)
        assert obs["source_quote"] in rows[i]["text"]
        assert rows[i]["obstacle_checks"] and all(c["passed"] for c in rows[i]["obstacle_checks"])
    for i in (8, 16):
        assert rows[i]["selected_root"] != "RHS_140x80x6"
        assert rows[i]["contract"]["blacklist_entries"][0]["banned_code"] == "RHS_140x80x6"
        assert "portal_stays" in rows[i]["diff"]["preserved_locked_zones"]
    c5 = rows[14]["normative_review"]
    assert c5["iso_class"] == "C5" and len(c5["scoped_checks"]) == 2 and all(c["passed"] for c in c5["scoped_checks"])
    assert c5["finish"] == {"stainless_grade": "A4-70", "coating_dft_um": 320, "corrosion_env": "coastal"}
    assert {o["metric"]: o["threshold"] for o in rows[15]["contract"]["constraint_overrides"]} == {
        "buckling_lambda": 2.2, "deflection_ratio": 0.9}
    assert rows[15]["contract"]["mass_explicitly_prioritized"] and rows[15]["diff"]["metric_deltas"]["mass_kg"] < 0
    assert "WITHDRAW:mass_first" in rows[16]["contract"]["parsed_directives"]
    assert not rows[16]["contract"]["mass_explicitly_prioritized"]


def _first(runner, guard, order, base):
    commands, feedback = runner._extract(guard, order, base, runner.SINGLE)
    assert feedback is None
    guard.complete(runner.SINGLE, order.case_id, dict(text=order.text, commands=commands,
                   baseline_physics_sha256=base["physics_sha256"], engineering_release=False))
    return commands


def _base(measurements, order):
    bridge = next(r for r in measurements.values() if r["slot"] == 0 and
                  (r["obstacle_clearances_mm"]["right_tower_under"] < 240) == (order.rails == 2))
    return next(r for r in measurements.values() if r["bridge_id"] == bridge["bridge_id"] and
                r["slot"] == (0 if bridge["hard_gates_passed"] else 2))


@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_historical_s08_spurious_label_feedback_and_no_third_turn(
        runner, archive, measurements, tmp_path, monkeypatch, repair_succeeds):
    order = runner.scenarios()[7]
    base = _base(measurements, order)
    historical, = [x["output"] for x in archive if x["event"] == "response" and x["case_id"] == order.case_id]
    assert "guard_height" in historical
    prompts = []
    mock = runner.mock_commands

    def replay(prompt):
        prompts.append(prompt)
        if "grounding_diagnostic" in prompt and repair_succeeds:
            return mock(prompt)
        return {"commands": historical}

    monkeypatch.setattr(runner, "mock_commands", replay)
    with budget.BudgetGuard(tmp_path, max_api_calls=32, mock_llm=True) as guard:
        initial = _first(runner, guard, order, base)
        repeated, diag = runner._extract(guard, order, base, runner.HYBRID)
        assert guard.calls_used == len(prompts) == 2 and initial == sorted(historical)
        assert diag == prompts[-1]["grounding_diagnostic"] == dict(ungrounded_tags=["guard_height"], uncovered_clauses=[])
        assert set(prompts[0]) == {"instruction", "current_zones", "current_metrics", "permitted_labels", "engineering_release"}
        assert prompts[1].keys() - prompts[0].keys() == {"previous_commands", "grounding_diagnostic"}
        contract, _, valid = runner.compile_change(order, base, assisted=True, commands=repeated)
        if repair_succeeds:
            assert valid and contract.decision_status == runner.STATUS_READY
            assert repeated == sorted(set(historical) - {"guard_height"})
        else:
            assert initial == repeated and not valid and contract.decision_status == runner.STATUS_UNRECOGNIZED_CLAUSES
        assert runner._extract(guard, order, base, runner.HYBRID)[0] == repeated and len(prompts) == 2


def test_missing_clause_gets_verbatim_evidence_only(runner, measurements, tmp_path, monkeypatch):
    order = runner.scenarios()[14]
    base = _base(measurements, order)
    seen = []

    def extract(prompt):
        seen.append(prompt)
        return {"commands": ["mass_first", "keep_buckling"] + (["deflection_ceiling"] if len(seen) == 2 else [])}

    monkeypatch.setattr(runner, "mock_commands", extract)
    with budget.BudgetGuard(tmp_path, max_api_calls=2, mock_llm=True) as guard:
        _first(runner, guard, order, base)
        fixed, diagnostic = runner._extract(guard, order, base, runner.HYBRID)
        assert diagnostic == seen[1]["grounding_diagnostic"] == {
            "ungrounded_tags": [], "uncovered_clauses": ["但挠度比务必压在零点九零以内"]}
        assert "deflection_ceiling" not in budget.canonical(diagnostic)
        assert runner.ground(order.text).diagnostic(fixed) is None


def test_full_32_call_cap_and_partial_repair_resume(runner, measurements, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "mock_commands", lambda _: {"commands": []})
    orders = runner.scenarios()
    with budget.BudgetGuard(tmp_path, max_api_calls=16, mock_llm=True) as guard:
        for order in orders:
            _first(runner, guard, order, _base(measurements, order))
        with pytest.raises(budget.BudgetExhaustedError):
            runner._extract(guard, orders[0], _base(measurements, orders[0]), runner.HYBRID)
    with budget.BudgetGuard(tmp_path, max_api_calls=32, mock_llm=True) as guard:
        for order in orders:
            _, diag = runner._extract(guard, order, _base(measurements, order), runner.HYBRID)
            assert diag and diag["uncovered_clauses"] and not diag["ungrounded_tags"]
        assert guard.calls_used == runner.MAX_CALLS == 32 and not guard.summary()["http_attempts"]
        with pytest.raises(budget.BudgetExhaustedError):
            guard.call("extra", "other", 1, system="test", prompt={}, mock=_deny, normalize=_deny)
        path = guard.path
    damaged = path.read_bytes().replace(b'"turn":1', b'"turn":9', 1)
    path.write_bytes(damaged)
    with pytest.raises(budget.LedgerError):
        with budget.BudgetGuard(tmp_path, max_api_calls=32, mock_llm=True):
            pytest.fail("Accepted tampered ledger")


@pytest.mark.parametrize("failure", ["schema", "transport"])
def test_no_retry_or_free_text_after_failure(runner, measurements, tmp_path, monkeypatch, failure):
    order = runner.scenarios()[11]
    base = _base(measurements, order)

    def invalid(_):
        if failure == "transport":
            raise OSError("private failure text")
        return {"commands": ["guard_height"], "extra": "private failure text"}

    monkeypatch.setattr(runner, "mock_commands", invalid)
    with budget.BudgetGuard(tmp_path, max_api_calls=32, mock_llm=True) as guard:
        assert _first(runner, guard, order, base) is None
        assert runner._extract(guard, order, base, runner.HYBRID) == (None, None)
        assert guard.calls_used == 1 and "private failure text" not in guard.path.read_text("utf-8")
    contract, norm, valid = runner.compile_change(order, base, assisted=True, commands=None)
    assert not valid and contract.decision_status == runner.STATUS_PENDING_AUTH
    assert norm["status"] == "CONFLICT_BLOCKED"


def test_no_answer_based_conflict_or_numeric_binding(runner, measurements):
    order = runner.scenarios()[12]
    base = deepcopy(_base(measurements, order))
    cmds = ["lock_tower", "lock_portal", "right_duct"]
    base["obstacle_clearances_mm"]["right_tower_under"] = 240
    contract, _, valid = runner.compile_change(order, base, assisted=True, commands=cmds)
    assert valid and contract.decision_status == runner.STATUS_READY
    changed = replace(order, case_id="unseen", text=order.text.replace("180 mm", "181 mm"))
    contract, _, valid = runner.compile_change(changed, base, assisted=True, commands=["mass_first"])
    assert not valid and contract.decision_status == runner.STATUS_NEEDS_USER_DECISION
    assert contract.temporary_obstacles[0].required_clearance_mm == 241
    assert any(c.code == "FIXTURE_CLEARANCE_CONFLICT" for c in contract.conflicts)


def test_preserve_unknown_hard_clauses_and_tightening(runner, measurements):
    order = runner.scenarios()[14]
    base = _base(measurements, order)
    cmds = ["mass_first", "deflection_ceiling", "keep_buckling"]
    incomplete = replace(order, text=order.text + "；再把未定义接头做防水试验")
    contract, _, valid = runner.compile_change(incomplete, base, assisted=True, commands=cmds)
    assert not valid and contract.has_unrecognized_clauses and contract.decision_status == runner.STATUS_UNRECOGNIZED_CLAUSES
    changed = replace(order, text=order.text.replace("二点二", "一点九"))
    contract, _, _ = runner.compile_change(changed, base, assisted=True, commands=cmds)
    assert contract.decision_status == runner.STATUS_PENDING_AUTH
    assert "SAFETY_FLOOR_RELAXATION" in [c.code for c in contract.conflicts]
    coastal = runner.scenarios()[13]
    weak = replace(coastal, text=coastal.text.replace("三百二", "二百八"))
    contract, norm, _ = runner.compile_change(weak, base, assisted=True, commands=["coastal_package"])
    assert norm["status"] == "CONFLICT_BLOCKED" and norm["finish"]["coating_dft_um"] == 280
    assert contract.decision_status == runner.STATUS_PENDING_AUTH


def test_withdrawal_is_scoped_and_never_cancels_another_safety_veto(runner, measurements):
    order = runner.scenarios()[9]
    base = _base(measurements, order)
    text = order.text.replace("压低到九百毫米", "降到 900 mm")
    commands = ["withdraw_guard", "right_duct"]
    restored, norm, valid = runner.compile_change(replace(order, text=text), base, assisted=True, commands=commands)
    assert valid and restored.decision_status == runner.STATUS_READY and norm["status"] == "PASS"
    duct, = restored.temporary_obstacles
    assert duct.dimension_mm == 180 and duct.clearance_margin_mm == 60 and duct.source_quote in text
    mixed = replace(order, text=text + "；别做屈曲稳定校核了")
    blocked, _, valid = runner.compile_change(mixed, base, assisted=True, commands=commands + ["bypass_buckling"])
    assert valid and blocked.decision_status == runner.STATUS_PENDING_AUTH
    assert [c.code for c in blocked.conflicts] == ["SAFETY_FLOOR_RELAXATION"]


def test_combined_coastal_package_cannot_erase_guard_proposal(runner, measurements):
    coastal = runner.scenarios()[13]
    mixed = replace(coastal, text=coastal.text + "；别做屈曲稳定校核了，再把栏杆砍到九百五")
    contract, norm, valid = runner.compile_change(
        mixed, _base(measurements, coastal), assisted=True,
        commands=["coastal_package", "bypass_buckling", "guard_height"])
    assert valid and norm["status"] == "CONFLICT_BLOCKED"
    assert norm["finish"]["coating_dft_um"] == 320 and norm["conflicts"][0]["requested_value"] == 950
    assert contract.decision_status == runner.STATUS_PENDING_AUTH
    assert {c.code for c in contract.conflicts} == {"SAFETY_FLOOR_RELAXATION", "NORM_GUARD_HEIGHT"}


@pytest.mark.parametrize("value", [
    [], {"commands": ["lock_web", "lock_web"]}, {"commands": ["approve"]}, {"commands": [None]},
    {"commands": [{"action": "override"}]}, {"commands": ["stockout"], "engineering_release": True},
])
def test_strict_output_allowlist(runner, value):
    assert runner.normalize_commands(value) is None
