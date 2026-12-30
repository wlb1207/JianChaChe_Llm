"""Offline tests. Never request a solver, a license, CAD, network or WLB readback."""

import csv
import io
import json
import math
from collections import Counter
from dataclasses import replace
from itertools import product

import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from IntelligentDesignEngine.deep_span.m1_governance import identities as I
from IntelligentDesignEngine.deep_span.m1_governance.data_audit import (
    audit_dataset,
)
from IntelligentDesignEngine.deep_span.m1_governance.integrity_guard import (
    audit_design_and_receipt as guard,
)
from IntelligentDesignEngine.deep_span.m1_governance.integrity_guard import topology
from IntelligentDesignEngine.deep_span.m1_governance.recompute_dag import (
    STAGES,
    plan_recompute,
)
from IntelligentDesignEngine.deep_span.m1_governance.surrogate_gate import (
    ABSTAIN,
    ESCALATE,
    FALLBACK,
    METRICS,
    Domain,
    SurrogateGatekeeper,
    loo,
)
from IntelligentDesignEngine.deep_span.m1_governance.verdict_engine import (
    JT,
    LEGACY,
    Check,
    SolvedBundle,
    aggregate,
    dual_norm,
    rated_capacity,
)
from IntelligentDesignEngine.deep_span.m1_governance.verdict_engine import (
    VerdictState as V,
)
from IntelligentDesignEngine.deep_span.m1_governance.verification_cases import (
    edit_member,
    historical_receipt,
    norm_example,
    plan_examples,
    sabotage,
)


@pytest.fixture(scope="module")
def history():
    return historical_receipt()


@pytest.fixture(scope="module")
def gate():
    return SurrogateGatekeeper()


@pytest.fixture
def small():
    req = I.RequirementVersion(
        {
            "operating_load_kn": I.RequirementField(12, "kN", "brief"),
            "rated_capacity_kn": I.RequirementField(15, "kN", "clause"),
        }
    )
    phys = I.PhysicalDesignVersion(
        {"span_mm": 4000},
        [(-1000, 0, 0), (0, 0, 0), (1000, 0, 0), (2000, 0, 0), (3000, 0, 0)],
        [
            I.Member(str(i), "main chord", str(i), (i, i + 1), (150, 80, 5), 0, "Q355B")
            for i in range(1, 5)
        ],
        [I.Support(2, 0, ("UX", "UY", "UZ")), I.Support(4, 2000, ("UY",))],
        {},
    )
    comp = I.ComputationVersion(
        "L1_FAST_BEAM",
        "WALKING_SINGLE_UZ",
        {"LC1": {}, "LC2": {"rated_test_kn": 15}},
        "test",
        "nodal UY",
        JT,
    )
    return req, phys, comp


def issue(q, p, c, **overrides):
    values = {
        "receipt_id": "test",
        "solver_exit_code": 0,
        "force_residual_n": 0.01,
        "moment_residual_nmm": 1,
        "margins": {k: 0 for k in c.mandatory_margins},
        "rated_test_kn": 15,
        "artifact_sha256": {"output": "a" * 64},
        "unverified_items": (),
        "human_sign_off": {"status": "test only"},
    }
    return I.ResultReceipt.issue(q, p, c, **dict(values, **overrides))


def test_approval_chain(small):
    q, _, _ = small
    key = Ed25519PrivateKey.generate()
    a = q.signed("actor", "change", "2026-12-25T12:00Z", key)
    b = a.signed("actor", "approve", "2026-12-25T13:00Z", key)
    trusted = {"actor": key.public_key()}
    assert b.verify_log(trusted) and not b.verify_log({})
    assert not replace(b, change_log=b.change_log[1:]).verify_log(trusted)
    assert not replace(b, entries={"rated_capacity_kn": q.entries["rated_capacity_kn"]}).verify_log(
        trusted
    )
    assert b.requirement_sha256 != q.requirement_sha256
    assert b.normalized_constraints_sha256 == q.normalized_constraints_sha256


def test_immutable_roundtrip(small):
    q, p, c = small
    for v, constructor in [
        (q, I.RequirementVersion.from_dict),
        (p, I.PhysicalDesignVersion.from_dict),
        (c, lambda d: I.ComputationVersion(**d)),
        (issue(*small), lambda d: I.ResultReceipt(**d)),
    ]:
        assert constructor(json.loads(v.to_json())) == v
    with pytest.raises(TypeError):
        c.load_case_schema["LC2"]["rated_test_kn"] = 1
    with pytest.raises(AttributeError):
        p.members[0].panel = "x"
    source = {"a": [1, 2]}
    copy = replace(p, joint_details=source)
    source["a"][0] = 0
    assert copy.joint_details["a"] == (1, 2)
    assert p.physics_sha256 == replace(p, members=p.members[::-1]).physics_sha256


def test_units_locks_and_absence(small):
    q, _, _ = small

    def version(field):
        return replace(q, entries=dict(q.entries, operating_load_kn=field))

    f = I.RequirementField(12000, "N", "drawing J1")
    assert version(f).normalized_constraints_sha256 == q.normalized_constraints_sha256
    assert version(f).requirement_sha256 != q.requirement_sha256
    assert (
        version(replace(f, locked_by="owner")).normalized_constraints_sha256
        != q.normalized_constraints_sha256
    )
    variants = [
        version(replace(f, value=0 if a == "ATTACHMENT_ZERO" else None, absence=a)) for a in I.Absence
    ]
    assert len({v.normalized_constraints_sha256 for v in variants}) == 3
    with pytest.raises(ValueError):
        replace(f, value=None)
    with pytest.raises(ValueError):
        replace(f, absence="ATTACHMENT_ZERO")
    with pytest.raises(ValueError):
        version(replace(f, unit="kg"))


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), True, -1])
def test_invalid_load(small, bad):
    with pytest.raises(ValueError):
        replace(small[0], entries={"operating_load_kn": I.RequirementField(bad, "kN", "input")})


@pytest.mark.parametrize(
    "case", ["DS_16_MOTHER", "DS_24_WIND_CHS", "DS_32_STAYED_VAR", "DS_36_BOX_TRUSS", "DS_44_MULTIRAIL"]
)
def test_canonical_graph(case):
    p = I.PhysicalDesignVersion.from_canonical_case(case)
    assert p.members and not topology(p, None)


def test_direct_vehicle_adapter(history):
    from IntelligentDesignEngine.deep_span.m1_governance.data_audit import ROOT
    from IntelligentDesignEngine.deep_span.unified.genome import VehicleDesign

    d = json.loads((ROOT / "docs/deep_span_unified_step1_evidence.json").read_bytes())
    v = VehicleDesign(**d["vehicles"]["mfg_16_4m_mother"]["design"])
    a = I.PhysicalDesignVersion.from_vehicle_design(v)
    b = I.PhysicalDesignVersion.from_vehicle_design(
        replace(v, fields=dict(v.fields, constraints="paraphrase", wheel_kn=24))
    )
    assert len(history[1].members) == 650 and len(a.members) == 712 and a.physics_sha256 == b.physics_sha256


def test_all_four_state_triples():
    for triple in product(V, repeat=3):
        checks = [Check(str(i), s, reason="fixture") for i, s in enumerate(triple)]
        expected = (
            V.FAIL
            if V.FAIL in triple
            else V.UNVERIFIED
            if V.UNVERIFIED in triple
            else V.PASS
            if V.PASS in triple
            else V.N_A
        )
        assert aggregate(checks + [Check("optional", V.FAIL, False)]) == expected
    assert aggregate([]) == V.N_A
    with pytest.raises(ValueError):
        Check("x", V.N_A)


@pytest.mark.parametrize(
    "target,load,state",
    [
        (14, 20, V.FAIL),
        (15, None, V.UNVERIFIED),
        (15, 12, V.UNVERIFIED),
        (15, 15, V.PASS),
        (18, 15, V.UNVERIFIED),
        (18, 18, V.PASS),
    ],
)
def test_rated_capacity(small, target, load, state):
    q = small[0]
    q = replace(q, entries=dict(q.entries, rated_capacity_kn=I.RequirementField(target, "kN", "test")))
    assert rated_capacity(q, load).state == state


def test_dual_norm_signed_fields(small):
    q, p, c = small
    y = {"LC1": [-3, 0, -1, 0, 0], "LC2": [0, 0, -4, 0, 0]}
    b = SolvedBundle(p.physics_sha256, c.computation_sha256, y, ("LC2",), "LC2")
    r = dual_norm(q, p, c, b)
    assert r["contracts"][JT]["arm"]["ratio"] == 1.2
    assert r["contracts"][LEGACY]["bay"]["ratio"] == 0.8
    assert r["flips"] == ["arm", "bay", "overall"]
    al = replace(p, members=[replace(m, material_grade="6061-T6") for m in p.members])
    a = dual_norm(q, al, c, replace(b, physics_sha256=al.physics_sha256))["contracts"][JT]
    assert (a["arm"]["divisor"], a["bay"]["divisor"], a["overall"]) == (250, 500, V.PASS)
    with pytest.raises(ValueError):
        dual_norm(q, al, c, b)
    with pytest.raises(ValueError):
        dual_norm(q, p, c, replace(b, eligible_live_cases=("LC5+",)))
    assert (
        dual_norm(q, p, c, replace(b, displacements_mm={"LC2": y["LC2"]}))["contracts"][JT]["overall"]
        == V.UNVERIFIED
    )


def test_live_only_and_parked_wind(small):
    q, p, c = small
    c = replace(c, load_case_schema={"LC1": {}, "LC5_live": {"rated_test_kn": 15}, "LC5+": {}})
    y = {"LC1": [-1, 0, 0, 0, 0], "LC5_live": [-2, 0, 0, 0, 0], "LC5+": [-6, 0, 0, 0, 0]}
    b = SolvedBundle(p.physics_sha256, c.computation_sha256, y, ("LC5_live",), "LC5_live")
    out = dual_norm(q, p, c, b)["contracts"]
    assert out[JT]["arm"]["ratio"] == 0.8 and out[JT]["overall"] == V.PASS
    assert out[LEGACY]["arm"]["ratio"] == 1.5 and out[LEGACY]["overall"] == V.FAIL
    with pytest.raises(ValueError):
        replace(c, load_case_schema={"LC5+": {"rated_test_kn": 15}})


def test_missing_combination_never_passes(small):
    q, p, c = small
    c = replace(c, load_case_schema=dict(c.load_case_schema, LC3={}))
    y = {"LC1": [0] * 5, "LC2": [0] * 5}
    b = SolvedBundle(p.physics_sha256, c.computation_sha256, y, ("LC2",), "LC2")
    assert all(t["overall"] == V.UNVERIFIED for t in dual_norm(q, p, c, b)["contracts"].values())


def test_real_graph_counterfactuals(history):
    q, p, c, r = history
    assert r.valid_seal and r.solver_exit_code == 0
    assert guard(q, p, c, r)["verdict"] == V.UNVERIFIED
    tests = sabotage(*history)
    a, b, s = [t["findings"][0] for t in tests.values()]
    assert a["member_id"] and a["panel"] and a["group"] == "gravity diagonal"
    assert b["old"]["I_projected_mm4"] == 21163392 and b["new"]["I_projected_mm4"] == 5396992
    assert s["mismatches"]["computation_sha256"]["stale"] == c.computation_sha256
    assert norm_example(q, p)["with_rated"]["jt_minus_legacy"] == pytest.approx(
        {"arm": 0.37, "bay": 0.48}
    )


def test_swap_and_rewire(small):
    q, p, c = small
    m = p.members[0]
    for kw, code in [
        ({"section_H_B_t": (80, 150, 5)}, "ORIENTATION_TAMPERING"),
        ({"end_nodes": (1, 3)}, "REWIRED_MEMBER"),
        ({"end_nodes": (1, 9)}, "INVALID_EDGE"),
    ]:
        current = edit_member(p, m, **kw)
        result = guard(q, current, c, issue(*small), p)
        assert result["verdict"] == V.FAIL and code in result["codes"]


@pytest.mark.parametrize(
    "kw,state",
    [
        ({}, V.PASS),
        ({"solver_exit_code": 1}, V.UNVERIFIED),
        ({"force_residual_n": None}, V.UNVERIFIED),
        ({"moment_residual_nmm": 50}, V.UNVERIFIED),
        ({"force_residual_n": 0.1}, V.UNVERIFIED),
        ({"moment_residual_nmm": -1}, V.UNVERIFIED),
        ({"margins": {}}, V.UNVERIFIED),
        ({"artifact_sha256": {}}, V.UNVERIFIED),
        ({"artifact_sha256": {"x": "bad"}}, V.UNVERIFIED),
        ({"margins": {"bay": -0.1}}, V.FAIL),
        ({"unverified_items": ("brakes",)}, V.UNVERIFIED),
        ({"rated_test_kn": None}, V.UNVERIFIED),
        ({"rated_test_kn": 16}, V.UNVERIFIED),
    ],
)
def test_exit_code_does_not_release(small, kw, state):
    r = issue(*small, **kw)
    out = guard(*small, r, artifact_digests={"output": "a" * 64})
    assert out["verdict"] == state and not out["engineering_release"]


def test_unsigned_and_untrusted_receipts(small):
    q, p, c = small
    assert guard(q, p, c, None)["verdict"] == V.UNVERIFIED
    key = Ed25519PrivateKey.generate()
    signed = q.signed("owner", "approve", "2026-12-25T11:00Z", key)
    receipt = issue(signed, p, c)
    digests = {"output": "a" * 64}
    assert guard(signed, p, c, receipt, artifact_digests=digests)["verdict"] == V.UNVERIFIED
    assert (
        guard(signed, p, c, receipt, artifact_digests=digests, trusted_keys={"owner": key.public_key()})[
            "verdict"
        ]
        == V.PASS
    )


def test_cache_revert(history):
    from IntelligentDesignEngine.deep_span.m1_governance.verification_cases import (
        multi_turn,
    )

    rows = multi_turn(*history[:3])
    assert rows[0]["keys"] == rows[-1]["keys"] and rows[-1]["hits"] == 9
    assert rows[1]["hits"] == 9 and not rows[1]["parse_hit"]
    assert [r["misses"] for r in rows] == [9, 0, 2, 7, 4, 2, 0]


def test_artifact_and_content_tamper(small):
    r = issue(*small)
    assert "ARTIFACT_MISMATCH" in guard(*small, r, artifact_digests={"output": "b" * 64})["codes"]
    assert "INVALID_RECEIPT_SEAL" in guard(*small, replace(r, margins={"arm": 10}))["codes"]
    q, p, c = small
    out = guard(q, replace(p, joint_details={"plate": 15}), c, r)
    assert out["verdict"] == V.UNVERIFIED and "STALE_RECEIPT_MISMATCH" in out["codes"]


def test_stage_keys(history, small):
    plans = plan_examples(*history[:3])
    assert [r["misses"] for r in plans.values()] == [0, 2, 7, 7, 9, 4, 2]
    q, p, c = small
    for k, first in [
        ("gauge_mm", 1),
        ("unknown_engineering_input", 1),
        ("material", 3),
        ("wind_pa", 5),
        ("preference", 8),
        ("wheel_load_upper_bound_kn", 8),
    ]:
        new = replace(q, entries=dict(q.entries, **{k: I.RequirementField(12, "1", "x")}))
        r = plan_recompute(q, new, p, p, c, c)
        assert r["invalidated"] == list(STAGES[first:])
        assert r["hits"] + r["misses"] == 9
    assert plan_recompute(q, q, p, p, c, c)["total_key_misses"] == 0


def test_ledger_full_join_and_bom():
    d, buf = audit_dataset()
    rows = list(csv.DictReader(io.StringIO(buf.decode("utf-8-sig"))))
    assert buf.startswith(b"\xef\xbb\xbf") and len(rows) == len({r["case_id"] for r in rows}) == 40
    assert Counter(r["material"] for r in rows) == {"Q355B": 34, "6061-T6": 3, "Q460C": 3}
    assert d["count"] == 56 and d["drift_count"] == 42 and not d["paired"]["C"]["in_dataset"]
    assert d["beam_vs_global_max_abs_mm"] == 0.5571
    assert [r["second_multiplier"] for r in d["target_pairs"]] == [-1, 1]
    for row in rows:
        x = d["rows"][int(row["row_index_0"])]
        assert x["case_id"] == row["case_id"] and x["status"] == "UNVERIFIED_P35_DRIFT"
        assert int(row["csv_line"]) == x["row_index_0"] + 2


def test_bank_reproduction_and_group_exclusion(gate):
    assert len(gate.point["folds"]) == 9 and len(gate.grouped["folds"]) == 7
    assert sorted(f["training_count"] for f in gate.grouped["folds"]) == [7, 7, 8, 8, 8, 8, 8]
    a = gate.truth.copy()
    a[2:4] *= 2
    changed = loo(gate.x, gate.raw, a, gate.labels, True)
    for key in ("predicted", "upper", "lower"):
        np.testing.assert_allclose(changed[key][2:4], gate.grouped[key][2:4], rtol=0, atol=0)
    cs = gate.grouped["channels"]
    assert [cs[k]["covered"] for k in METRICS] == [6, 8, 6, 6, 8, 8]
    assert [cs[k]["gp_rmse"] for k in METRICS] == pytest.approx(
        [0.10898575282, 0.04118152921, 0.0376548958, 0.00425549237, 0.00879898879, 2.26563934339],
        rel=1e-8,
    )


def test_applied_fallback(gate):
    d = Domain(("steel",), 2, "symmetric_truss", False, 16.41)
    r = gate.assess(gate.x[0], d, 0.879999, gate.raw[0])
    assert r["channels"]["mid_mm"]["value"] == gate.raw[0, 2]
    assert r["channels"]["mid_mm"]["policy"] == FALLBACK
    for k in ("stress_mpa", "f1_hz"):
        a = r["channels"][k]
        assert (
            a["review"] == ESCALATE
            and a["review_bounds"][1] - a["review_bounds"][0]
            >= 1.99 * gate.grouped["channels"][k]["max_abs_error"]
        )
    assert gate.assess(gate.x[0], d, 0.88)["action"] == ABSTAIN
    with pytest.raises(ValueError):
        gate.assess(gate.x[0], d, math.nan)
    with pytest.raises(ValueError):
        gate.assess([math.inf] * 8, d, 0.1)


def test_matrix(gate):
    bench = gate.benchmark()
    assert bench["in_domain_accept"] == bench["ood_abstain_recall"] == 1 and bench["false_pass_rate"] == 0
    for row in bench["rows"]:
        assert (row["action"] == ABSTAIN) == (row["kind"] != "in")
        if row["name"] == "mass extrapolation":
            assert {"SUPPORT_DISTANCE", "GP_STD"} <= set(row["reasons"])
