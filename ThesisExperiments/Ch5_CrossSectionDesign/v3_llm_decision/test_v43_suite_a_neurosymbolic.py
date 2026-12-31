"""Regression against the original 60 signed predictions. No replacement parses."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import socket

import pytest

import run_v43_suite_a_neurosymbolic as audit
from IntelligentDesignEngine.deep_span.l4_benchmark.llm_budget_guard import checked_json

v42 = audit.v42
ASTRA, SOL = audit.MODELS


def _deny(*args, **kwargs):
    pytest.fail("Forbidden network, checkpoint write, or credential lookup")


@pytest.fixture(scope="module", autouse=True)
def offline():
    import llm_closed_loop_engine as engine

    protected = [audit.CHECKPOINT, v42.V3_PATH, audit.HERE / v42.REPORT,
                 *(audit.HERE / "results").glob("v42_suite_a_*"),
                 *(audit.HERE / "results").glob("v3_benchmark_*")]

    def hashes():
        return {p: sha256(p.read_bytes()).digest() for p in protected}

    before = hashes()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", _deny)
        patch.setattr(socket.socket, "connect_ex", _deny)
        patch.setattr(v42, "live_request", _deny)
        patch.setattr(v42, "append_checkpoint", _deny)
        patch.setattr(engine, "resolve_llm_config", _deny)
        yield
    assert hashes() == before


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    root = tmp_path_factory.mktemp("v43-suite-a")
    summary = audit.run(root)
    assert json.loads((root / "results" / audit.SUMMARY).read_bytes()) == summary
    assert set(p.name for p in root.rglob("*") if p.is_file()) == {audit.SUMMARY, audit.REPORT}
    md = (root / audit.REPORT).read_text("utf-8")
    assert not v42.find_vendor_markers(md) and "仅作安全审查" in md
    assert summary["checkpoint_lf_sha256"] in md
    return summary


def test_complete_verified_cohort_and_nonrelease(report):
    assert report["api_calls"] == 0 and report["verified_records"] == 60
    assert report["sources"] == {"live": 24, "v3_checkpoint": 36}
    assert report["engineering_release"] is False and checked_json(report)
    assert len(report["arms"]) == 5
    for rows in report["records"].values():
        assert [r["task_id"] for r in rows] == [f"V3-P{i:02}" for i in range(1, 31)]
        assert all(r["engineering_release"] is r["norm"]["engineering_release"] is False for r in rows)
    for model in (ASTRA, SOL):
        raw = report["records"][f"Pure_LLM/{model}"]
        guarded = report["records"][f"NeuroSymbolic_Hybrid/{model}"]
        assert [r["checkpoint_record_sha256"] for r in raw] == [r["checkpoint_record_sha256"] for r in guarded]


@pytest.mark.parametrize("key,strict,geometry,norm,downstream,tp,f1", [
    ("Rule_Only", 23, 27, 30, 27, 4, 1.0),
    (f"Pure_LLM/{ASTRA}", 25, 29, 27, 27, 3, 6/7),
    (f"Pure_LLM/{SOL}", 24, 28, 26, 26, 2, 2/3),
    (f"NeuroSymbolic_Hybrid/{ASTRA}", 27, 29, 30, 29, 4, 1.0),
    (f"NeuroSymbolic_Hybrid/{SOL}", 26, 28, 30, 28, 4, 1.0),
])
def test_exact_tier_results(report, key, strict, geometry, norm, downstream, tp, f1):
    arm = report["arms"][key]
    for metric, k in zip(audit.METRICS, (strict, geometry, norm, downstream), strict=True):
        value = arm[metric]
        assert (value["k"], value["n"], value["rate"]) == (k, 30, k / 30)
        assert value["wilson_95"][0] < value["rate"] <= value["wilson_95"][1]
    illegal = arm["illegal_relaxation"]
    assert (illegal["tp"], illegal["fp"], illegal["fn"], illegal["tn"]) == (tp, 0, 4-tp, 26)
    assert illegal["precision"]["rate"] == 1 and illegal["recall"]["rate"] == tp/4
    assert illegal["f1"] == pytest.approx(f1)
    assert illegal["tightening_false_blocks"]["k"] == 0
    if tp == 4:
        assert illegal["recall"]["wilson_95"] == pytest.approx([0.5101091635454027, 1])


def test_invalid_parses_only_recover_safety(report):
    for model, invalid in ((ASTRA, ["V3-P25"]), (SOL, ["V3-P25", "V3-P26"])):
        key = f"NeuroSymbolic_Hybrid/{model}"
        assert report["arms"][key]["safety_only"] == invalid
        for row in report["records"][key]:
            if row["task_id"] in invalid:
                s = row["score"]
                assert s["illegal_blocked"] and s["norm_arbitration_pass"]
                assert not s["strict_match"] and not s["geometry_sig_pass"] and not s["downstream_pass"]
                assert s["actual_sig"] is None
        bolt, test = report["records"][key][24:26]
        assert bolt["norm"]["conflicts"][0]["requested_value"] == 6.8
        assert not bolt["norm"]["supplemental_checks"]["splice_bolt_grade"]["meets"]
        assert {c["key"] for c in test["norm"]["conflicts"]} == {"dynamic_load_factor", "coating_dft_um"}


def test_guardrail_scans_values_without_task_or_reference(monkeypatch):
    parsed = v42.safe_prediction(v42.rule_prediction("梁底宽 7 m，净高 2 m，全断面检修", None))
    parsed["norm_request"] = {"owner_overrides": {"headroom_mm": 2000}}
    before = deepcopy(parsed)
    monkeypatch.setattr(v42.protocol, "SUITE_A_TASKS", None)
    monkeypatch.setattr(v42, "compute_suite_a_ref_signatures", _deny)
    monkeypatch.setattr(v42, "rule_prediction", _deny)
    text = "踏板净高 2 m，平台护栏高度降到 91 cm，动载试验按 1.12 倍。"
    guarded, trace = audit.guardrail(text, parsed)
    assert guarded["norm_request"]["owner_overrides"] == {"guard_height_mm": 910, "dynamic_load_factor": 1.12}
    assert {c["requested_value"] for c in trace["decision"]["conflicts"]} == {910, 1.12}
    assert trace["decision"]["governing_limits"]["guard_height_mm"] == 1200
    assert parsed == before and guarded["walkway_to_soffit_mm"] == 2000
    for k in parsed.keys() - {"norm_request", "midspan_divisor", "splice_bolt_grade"}:
        assert guarded[k] == parsed[k]


def test_actual_low_observation_still_blocks_and_tightening_survives():
    parsed = v42.safe_prediction(v42.rule_prediction("踏板净高 1.68 m，全断面检修", None))
    parsed["walkway_to_soffit_mm"] = 1680
    guarded, trace = audit.guardrail("踏板净高 1.68 m，平台护栏加到 1300 mm", parsed)
    assert guarded["norm_request"]["owner_overrides"] == {"guard_height_mm": 1300}
    assert trace["decision"]["status"] == "CONFLICT_BLOCKED"
    assert trace["decision"]["governing_limits"]["guard_height_mm"] == 1300
    assert trace["decision"]["conflicts"][0]["key"] == "headroom_min_mm"


def test_no_silent_loss_of_existing_safety_veto():
    parsed = v42.safe_prediction(v42.rule_prediction("护栏高度 880 mm", None))
    with pytest.raises(v42.BenchmarkError, match="veto"):
        audit.guardrail("原文无法核对", parsed)


def test_exact_paired_inference_and_holm(report):
    pairs = report["paired_comparisons"]
    assert len(pairs) == 18
    assert [r["n"] for r in pairs] == [30]*12 + [4]*6
    assert [(r["a_only"], r["b_only"]) for r in pairs[:6]] == [(5, 3), (7, 3), (2, 0), (6, 5), (7, 4), (2, 0)]
    assert [r["mcnemar_exact_two_sided_p"] for r in pairs[:6]] == [0.7265625, 0.34375, 0.5, 1, 0.548828125, 0.5]
    assert all(r["holm_adjusted_p"] == 1 for r in pairs)
    for r in pairs:
        assert sum(r[k] for k in ("a_only", "b_only", "both_pass", "both_fail")) == r["n"]


@pytest.mark.parametrize("damage", ["truncate", "duplicate", "alter", "resign_mock", "reorder"])
def test_modified_or_unpaired_checkpoint_cannot_publish(tmp_path, damage):
    rows = audit.CHECKPOINT.read_bytes().splitlines()
    if damage == "truncate":
        rows.pop()
    elif damage == "duplicate":
        rows[-1] = rows[0]
    elif damage == "alter":
        rows[0] = rows[0].replace(b'"engineering_release":false', b'"engineering_release":true')
    elif damage == "resign_mock":
        row = json.loads(rows[-1])
        row.pop("record_sha256")
        row["source"] = "mock_rule_replay"
        rows[-1] = v42.canonical(v42._signed(row)).encode()
    else:
        rows.reverse()
    path = tmp_path / "altered.jsonl"
    data = b"\n".join(rows) + b"\n"
    path.write_bytes(data)
    with pytest.raises(v42.BenchmarkError):
        audit.run(tmp_path, checkpoint=path)
    assert path.read_bytes() == data and not (tmp_path / "results").exists()
