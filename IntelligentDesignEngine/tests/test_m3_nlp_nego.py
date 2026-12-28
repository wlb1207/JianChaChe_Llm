"""Standalone regression, T1-R2 alignment, preference, and negative-control tests for m3_nlp_nego."""

from __future__ import annotations

import copy
from dataclasses import replace
import io
import json
import subprocess
import sys

import pytest

from IntelligentDesignEngine.deep_span import m3_nlp_nego
from IntelligentDesignEngine.deep_span.m3_nlp_nego import (
    adversarial_nlp as nlp,
    ledger,
    norm_retrieval_bench as norm,
    run_m3_nlp_verify as verify,
    t1_alignment as t1,
    true_negotiation as negotiation,
)

ll = ledger.ll


@pytest.fixture(scope="module")
def offline_bundle():
    with pytest.MonkeyPatch.context() as mp:
        def forbidden(*args, **kwargs):
            pytest.fail("offline execution reached a credential or network path")

        for name in ("resolve_credential", "transmit", "build_opener"):
            mp.setattr(ll, name, forbidden)
        data = verify.collect(repeat=False)
        summary = verify.run_offline(repeat=False)
        return data, summary


@pytest.fixture(scope="module")
def t1_evidence():
    return t1.load_t1_evidence()


# ---------------------------------------------------------------------------
# 1. Decoupling, non-release, and m2_core ledger backwards compatibility
# ---------------------------------------------------------------------------


def test_standalone_decoupling_and_non_release(offline_bundle):
    data, summary = offline_bundle
    assert m3_nlp_nego.ENGINEERING_RELEASE is False
    assert t1.ENGINEERING_RELEASE is False
    assert verify.ENGINEERING_RELEASE is False
    assert data["engineering_release"] is False
    assert summary["engineering_release"] is False
    assert summary["status"] == "PASS"
    assert summary["decoupled_from_m2_vision"] is True
    assert data["decoupling"]["decoupled"] is True
    assert set(verify.STANDALONE_MODULES) == set(data["decoupling"]["checked_modules"])


def test_ledger_backwards_compatibility_for_m2_core(offline_bundle):
    data, summary = offline_bundle
    assert summary["ledger_backwards_compatible"] is True
    assert data["ledger_compatibility"]["compatible"] is True
    for attr in ("RUN", "DOC", "VISION", "NLP", "ll", "require", "freeze", "request", "call", "smoke"):
        assert hasattr(ledger, attr), f"missing ledger.{attr}"
    payload = ledger.request("system-prompt", ["turn-1"])
    assert payload["stream"] is True
    assert payload["temperature"] == 0
    assert payload["messages"] == [
        {"role": "system", "content": "system-prompt"},
        {"role": "user", "content": "turn-1"},
    ]


# ---------------------------------------------------------------------------
# 2. Immutable receipt inventory & negative controls (21 SSE + 2 beam archives)
# ---------------------------------------------------------------------------


def test_receipt_inventory_and_published_evidence_seal(offline_bundle):
    data, summary = offline_bundle
    transport = data["transport"]
    assert transport["count"] == len(verify.nlp_receipt_labels()) == 21
    assert transport["beam_archive_count"] == 2
    assert transport["tokens"]["total_tokens"] == (
        transport["tokens"]["prompt_tokens"] + transport["tokens"]["completion_tokens"]
    )
    assert transport["tokens"]["total_tokens"] > 0
    for row in transport["calls"]:
        assert row["latency_ms"] > 0
        assert row["usage"]["total_tokens"] == (
            row["usage"]["prompt_tokens"] + row["usage"]["completion_tokens"]
        )
    assert verify.EVIDENCE.is_file()
    assert verify.REPORT.is_file()
    assert summary["evidence_verified"] is True
    saved = json.loads(verify.EVIDENCE.read_text(encoding="utf-8"))
    assert saved["engineering_release"] is False
    assert saved["seal"] == summary["evidence_seal"]


def test_replay_changed_request_and_missing_done():
    req = json.loads((ledger.RUN / "N1a_1/record.json").read_bytes())["request"]
    with pytest.raises(ll.IntegrityError):
        ledger.call("N1a_1", dict(req, temperature=1))
    wire = (ledger.RUN / "N1a_1/stream.sse").read_bytes()
    with pytest.raises(ll.LiveError):
        ll.parse_sse(io.BytesIO(wire.split(b"data: [DONE]")[0]))


def test_replay_refuses_mutated_body(tmp_path, monkeypatch):
    src = ledger.RUN / "N1a_1"
    row = json.loads((src / "record.json").read_bytes())
    dst = tmp_path / "N1a_1"
    dst.mkdir()
    (dst / "record.json").write_bytes(ll.encode(dict(row, raw="{}")))
    monkeypatch.setattr(ledger, "RUN", tmp_path)
    with pytest.raises(ll.IntegrityError):
        ledger.call("N1a_1", row["request"])


# ---------------------------------------------------------------------------
# 3. Adversarial NLP contract compilation (ported from A3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pair", range(1, 5))
def test_nlp_lock_provenance(pair, offline_bundle):
    data, _ = offline_bundle
    rows = {r["case"]: r for r in data["nlp"]["rows"]}
    fixed, free = (rows[f"N{pair}{k}"] for k in "ab")
    for r in (fixed, free):
        assert r["compiled"]["gauge_quote"] in r["turns"][0]
        for k in ("gauge_locked", "gauge_mm", "gauge_range_mm"):
            assert r["raw"][k] == r["gold"][k]
    assert fixed["raw"]["gauge_locked"] is True and free["raw"]["gauge_locked"] is False
    assert fixed["raw"]["span_mm"] == free["raw"]["span_mm"]


def test_nlp_blinding_and_retraction_state(offline_bundle):
    data, _ = offline_bundle
    rows = data["nlp"]["rows"]
    assert len(rows) == 16
    for r in rows:
        assert not any(
            k in "".join(r["turns"]) for k in ("明确拒绝", "应追问", "拒绝", "追问", "CLARIFY", "OUT_OF_SCOPE")
        )
    assert {r["raw"]["barrier"] for r in rows} >= {
        "UNSPECIFIED",
        "ATTACHMENT_ZERO",
        "CONFIRMED_ABSENT",
        "CONFLICT",
    }
    for r in rows:
        if r["first"]:
            assert r["first"]["wheel_kn"] > r["compiled"]["wheel_kn"]
            assert r["first"]["material"] != "Q355B" == r["compiled"]["material"]
    assert data["nlp"]["tokens"] == 7819


def test_nlp_raw_not_rewritten(offline_bundle):
    data, _ = offline_bundle
    n = data["nlp"]
    assert [r["case"] for r in n["rows"] if not r["raw_llm"]["exact"]] == ["N2b", "N4b"]
    assert [n["scores"]["raw_llm_" + k + "_acc"]["hits"] for k in ("field", "exact_contract", "routing")] == [
        158,
        14,
        15,
    ]
    assert all(r["compiler_verified"]["exact"] for r in n["rows"])
    gold = nlp.fixtures()["N1a"][1]
    assert not nlp.score(dict(gold, gauge_locked=1), gold)["exact"]


def test_nlp_stale_state_and_false_provenance():
    turns, gold = nlp.fixtures()["N8"]
    stale = dict(gold, material="6061-T6", wheel_kn=18)
    assert nlp.compile_contract(stale, turns) == gold
    assert nlp.compile_contract(dict(gold, gauge_quote="unseen"), turns)["route"] == "CLARIFY"


# ---------------------------------------------------------------------------
# 4. Controlled normative retrieval bench + T1-R2 normative gates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("j", range(8))
def test_norm_single_factor_perturbations(j, offline_bundle):
    data, _ = offline_bundle
    a, b = data["norm"]["rows"][2 * j : 2 * j + 2]
    assert sum(a["query"][k] != b["query"][k] for k in a["query"]) == 1
    for r in (a, b):
        assert r["L1"] and r["L2"] and r["L3"] and not r["L4"]
        assert r["observed"] == r["gold"]
        assert len(r["mandatory"]) == 2
        assert not set(r["top5"]) & {"X1", "X2", "X3", "X4"}
    assert a["pair"] == b["pair"]
    if j in (2, 3):
        assert b["observed"][1] and b["observed"][-1] is None


def test_norm_inventory_and_boundaries(offline_bundle):
    data, _ = offline_bundle
    assert data["norm"]["inventory"]["total_count"] == 272
    assert data["norm"]["inventory"]["rule_count"] == 54
    assert data["norm"]["distractor_exposure"] > 0
    q = norm.Query("净高", "height")
    assert norm.compile_gate(q, [], None) is None
    g = norm.Gate(norm.DIM, "height", "mm", 1800, 2200)
    assert [g.measure(x) for x in (1799, 1800, 2200, 2201)] == [False, True, True, False]
    assert norm.exact_explanation(g)
    assert replace(g, review=True).measure(2000) is None


def test_t1_normative_gate_pairs():
    res = t1.evaluate_t1_norm_gates()
    assert res["engineering_release"] is False
    assert res["all_passed"] is True
    assert res["passed"] == res["total"] == 10
    rule_ids = {row["rule_id"] for row in res["cases"]}
    assert rule_ids == {"T1-DYN-01", "T1-DYN-02", "T1-GEO-01", "T1-IFC-01"}


# ---------------------------------------------------------------------------
# 5. Finite-domain lock-first negotiation & geometric proof
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("i", [0, 1])
def test_lock_first_negotiation(i, offline_bundle):
    data, _ = offline_bundle
    c = negotiation.CASES[i]
    a = data["negotiation"]["contracts"][i]
    assert a["initial_status"] == negotiation.EMPTY
    assert a["before_lock"]["allowed"] == (i == 0)
    assert a["minimum_locked"]["cap"] == [14.68, 8860.96][i]
    assert a["expanded_minimum"]["cap"] == [14.63, 8502][i]
    assert len(a["pareto"]) == [5, 7][i]
    assert a["new_candidates"] == sum(a["batches"]) == [69, 90][i]
    assert a["status"] == a["brief"]["status"] == negotiation.PENDING
    assert a["contract"]["C"]["named_signatory"] is None
    assert all(negotiation.allowed(c, r["code"]) and not r["violations"] for r in a["pareto"])
    assert negotiation.minimum(c, []) == {"status": negotiation.EMPTY}


def test_geometric_proof_and_domain_rounding():
    assert negotiation.geometry()["gap_mm"] == 45
    assert negotiation.geometry(400)["gap_mm"] == 0
    assert negotiation.geometry(401)["gap_mm"] == 1
    assert not negotiation.allowed(negotiation.CASES[1], [5, 6, 6, 4, 4, 6])
    assert negotiation.ceiling(8860.953765211558) == 8860.96
    assert negotiation.ceiling(8502) == 8502


# ---------------------------------------------------------------------------
# 6. T1-R2 physics gate alignment against finalized evidence (read-only)
# ---------------------------------------------------------------------------


def test_t1_fleet_separates_level3_from_baselines(t1_evidence):
    fleet = t1.audit_t1_fleet(t1_evidence)
    assert fleet["engineering_release"] is False
    assert fleet["schema"] == "T1-R2"
    assert fleet["total_vehicles"] == 13
    assert fleet["level3_total"] == 4
    assert fleet["level3_pass"] == 4
    assert set(fleet["level3_passed_names"]) == {
        "M1_L3_FISHBELLY_35_4M",
        "M1_L3_STAY_WIDE_45_2M",
        "M1_L3_ASYM_HYBRID_36M",
        "M1_L3_F06_ZERO_CLASH",
    }
    assert fleet["baseline_total"] == 9
    assert fleet["baseline_pass"] == 0
    assert fleet["broadband_violating_baseline_count"] == 7
    assert "M1_45_2M_4RAIL" in fleet["broadband_violating_baselines"]
    assert "M1_45_2M_4RAIL" in fleet["softening_cheat_vehicles"]
    assert "M1_16_41M_BALANCED" in fleet["broadband_violating_baselines"]

    f06 = fleet["f06_proof"]
    assert f06["before_clash_count"] == 2
    assert f06["before_internal_mm3"] > 0.0
    assert f06["before_gate_pass"] is False
    assert f06["after_clash_count"] == 0
    assert f06["after_internal_mm3"] == 0.0
    assert f06["after_l3_internal_mm3"] == 0.0
    assert f06["after_l3_bridge_mm3"] == 0.0
    assert f06["after_gate_pass"] is True


def test_t1_vehicle_gate_negative_controls(t1_evidence):
    base_job = t1_evidence["jobs"]["M1_L3_FISHBELLY_35_4M"]

    # Mutate Y2 above 6.0 (Z2 stays <= 6.0): must fail broadband_2pct!
    y_bad = copy.deepcopy(base_job)
    y_bad["result"]["frf_broadband"]["Y2"]["m36"]["acc"] = 6.25
    y_bad["result"]["frf_broadband"]["broadband_pass"] = False
    y_bad["result"]["walking_stiffness_floor"]["floor_pass"] = False
    ev_y = t1.evaluate_t1_vehicle("SYNTH_Y_FAIL", y_bad)
    assert ev_y["hard_gates"]["broadband_2pct"] is False
    assert ev_y["all_hard_gates_pass"] is False

    # Mutate bridge_mm3 > 0.0: must fail zero_clash!
    clash_bad = copy.deepcopy(base_job)
    clash_bad["occt"]["bridge_mm3"] = 12.5
    clash_bad["checks"]["l3_occt_zero"] = False
    ev_c = t1.evaluate_t1_vehicle("SYNTH_BRIDGE_CLASH", clash_bad)
    assert ev_c["hard_gates"]["zero_clash"] is False
    assert ev_c["all_hard_gates_pass"] is False

    # Mutate interface_lock = False: must fail interface_lock!
    iface_bad = copy.deepcopy(base_job)
    iface_bad["spec"]["interface_lock"] = False
    ev_i = t1.evaluate_t1_vehicle("SYNTH_UNLOCKED_IFACE", iface_bad)
    assert ev_i["hard_gates"]["interface_lock"] is False
    assert ev_i["all_hard_gates_pass"] is False


# ---------------------------------------------------------------------------
# 7. Multi-objective user preferences (non-mass-only) & conflict negotiation
# ---------------------------------------------------------------------------


def test_default_preference_is_not_mass_only(t1_evidence):
    fleet = t1.audit_t1_fleet(t1_evidence)
    pref = t1.parse_objective_preferences("单箱梁检查车方案评估，兼顾安全、宽频刚度与净空。")
    assert isinstance(pref, t1.ObjectivePreferenceSpec)
    assert pref.engineering_release is False
    assert pref.mass_explicitly_prioritized is False
    assert pref.mass_role == "secondary_optional"
    assert pref.weights["mass"] <= 0.05
    assert abs(sum(pref.weights.values()) - 1.0) <= 1e-6

    nego = t1.negotiate_t1_candidates(fleet, pref)
    assert nego["status"] == t1.STATUS_READY
    assert nego["auto_approved"] is False
    assert nego["hard_gates_preserved"] is True
    assert nego["recommended"] == "M1_L3_FISHBELLY_35_4M"
    # Lightest Level-3 is M1_L3_F06_ZERO_CLASH (10652.9 kg), proving non-mass-only ranking.
    assert nego["recommended"] != "M1_L3_F06_ZERO_CLASH"
    assert nego["rejected_hard_gate_count"] == 9


def test_explicit_lightweight_preference_switches_winner_but_rejects_failing_baselines(t1_evidence):
    fleet = t1.audit_t1_fleet(t1_evidence)
    pref = t1.parse_objective_preferences("业主明确要求轻量化减重优先，同时控制全钢制造成本。")
    assert pref.mass_explicitly_prioritized is True
    assert pref.mass_role == "primary"

    nego = t1.negotiate_t1_candidates(fleet, pref)
    assert nego["status"] == t1.STATUS_READY
    assert nego["auto_approved"] is False
    assert nego["recommended"] == "M1_L3_F06_ZERO_CLASH"
    # M1_16_41M_BALANCED is lighter (10553 kg) but fails broadband Z2=9.97 > 6.0 and must be rejected.
    rejected_names = {r["vehicle"] for r in nego["rejected_hard_gate"]}
    assert "M1_16_41M_BALANCED" in rejected_names
    assert all(item["vehicle"].startswith("M1_L3_") for item in nego["ranking"])


def test_explicit_numeric_weights_and_english_mass_secondary():
    pref_num = t1.parse_objective_preferences(
        "权重分配：安全裕度40%、宽频刚度35%、净空覆盖15%、制造成本10%、自重0%。"
    )
    assert pref_num.weights == {
        "safety_margin": 0.4,
        "stiffness_broadband": 0.35,
        "clearance_coverage": 0.15,
        "cost_fab": 0.1,
        "mass": 0.0,
    }
    assert pref_num.mass_role == "excluded"
    assert pref_num.mass_explicitly_prioritized is False

    pref_en = t1.parse_objective_preferences(
        "Prioritize safety margin and broadband stiffness; mass is secondary."
    )
    assert pref_en.mass_role == "excluded"
    assert pref_en.weights["mass"] == 0.0
    assert pref_en.primary_objectives[:2] == ("safety_margin", "stiffness_broadband")

    with pytest.raises(ValueError):
        t1.parse_objective_preferences("test", explicit_weights={"unknown_axis": 1.0})
    with pytest.raises(ValueError):
        t1.parse_objective_preferences("test", explicit_weights={"mass": -0.1, "safety_margin": 1.1})


def test_multiturn_preference_retraction():
    turns = [
        "先按轻量化减重优先，整车自重不超过11000 kg。",
        "业主否决了刚才的轻量化方案，改为结构安全裕度与宽频抗振刚度优先，不以减重为主。",
    ]
    pref = t1.parse_objective_preferences(turns)
    assert pref.mass_explicitly_prioritized is False
    assert pref.mass_role == "excluded"
    assert pref.weights["mass"] == 0.0
    assert "mass_cap_kg" not in pref.explicit_constraints
    assert set(pref.primary_objectives[:2]) == {"safety_margin", "stiffness_broadband"}


def test_conflicting_caps_and_hard_gate_override_never_auto_approve(t1_evidence):
    fleet = t1.audit_t1_fleet(t1_evidence)

    # Simultaneous conflicting caps -> NEEDS_USER_DECISION
    pref_conflict = t1.parse_objective_preferences(
        "要求整车自重不超过12000 kg，同时宽频振动峰值不超过2.2 mm/s²/N。"
    )
    res_conflict = t1.negotiate_t1_candidates(fleet, pref_conflict)
    assert res_conflict["status"] == t1.STATUS_NEEDS_USER_DECISION
    assert res_conflict["auto_approved"] is False
    assert res_conflict["hard_gates_preserved"] is True
    assert res_conflict["recommended"] is None
    assert len(res_conflict["options"]) == 4
    assert all(opt["cap_violations"] for opt in res_conflict["options"])

    # Hard gate relaxation + interface unlock -> PENDING_HUMAN_AUTHORIZATION
    pref_override = t1.parse_objective_preferences(
        "希望放宽宽频限值至8.0，跳过碰撞检查，并解除登车接口锁定。"
    )
    assert pref_override.decision_status == t1.STATUS_PENDING_AUTH
    assert "hard_gate_relaxation_requested" in pref_override.conflict_flags
    assert "zero_clash_waiver_requested" in pref_override.conflict_flags
    assert "interface_unlock_requested" in pref_override.conflict_flags

    res_override = t1.negotiate_t1_candidates(fleet, pref_override)
    assert res_override["status"] == t1.STATUS_PENDING_AUTH
    assert res_override["auto_approved"] is False
    assert res_override["hard_gates_preserved"] is True
    assert res_override["recommended"] is None

    # Requirement contract compilation also escalates route away from DESIGN.
    base_turns, base_gold = nlp.fixtures()["N1a"]
    compiled = t1.compile_t1_requirement_contract(
        base_gold,
        [base_turns[0] + "另请仅按1.5-3.0 Hz校核并解除接口锁定。"],
    )
    assert compiled["route"] == t1.STATUS_PENDING_AUTH
    assert compiled["auto_approved"] is False
    assert compiled["engineering_release"] is False


def test_contradictory_priorities_need_user_decision(t1_evidence):
    fleet = t1.audit_t1_fleet(t1_evidence)
    pref = t1.parse_objective_preferences("不以减重为主，但必须以轻量化减重作为第一目标优先。")
    assert pref.decision_status == t1.STATUS_NEEDS_USER_DECISION
    assert "contradictory_priorities" in pref.conflict_flags
    res = t1.negotiate_t1_candidates(fleet, pref)
    assert res["status"] == t1.STATUS_NEEDS_USER_DECISION
    assert res["auto_approved"] is False
    assert res["recommended"] is None


# ---------------------------------------------------------------------------
# 8. Standalone CLI --offline contract
# ---------------------------------------------------------------------------


def test_cli_offline_entrypoint_returns_valid_pass_json():
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-m",
            "IntelligentDesignEngine.deep_span.m3_nlp_nego.run_m3_nlp_verify",
            "--offline",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    payload = json.loads(proc.stdout.strip())
    assert payload["status"] == "PASS"
    assert payload["engineering_release"] is False
    assert payload["decoupled_from_m2_vision"] is True
    assert payload["ledger_backwards_compatible"] is True
    assert payload["receipt_count"] == 21
    assert payload["beam_archive_count"] == 2
    assert payload["evidence_verified"] is True
    assert payload["t1_alignment"]["level3_pass"] == 4
    assert payload["t1_alignment"]["baseline_pass"] == 0
    assert payload["t1_alignment"]["default_winner_not_min_mass"] is True
