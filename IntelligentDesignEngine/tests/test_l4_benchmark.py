"""Blind24-L4 protocol and evidence checks. Never start a response solve here."""
import ast
from collections import Counter, defaultdict
import csv
from dataclasses import asdict, replace
from datetime import datetime
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
from types import SimpleNamespace

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span import l4_causal as causal
from IntelligentDesignEngine.deep_span.l4_benchmark import ENGINEERING_RELEASE
from IntelligentDesignEngine.deep_span.l4_benchmark import analysis, blind24_generator as gen
from IntelligentDesignEngine.deep_span.l4_benchmark import continuation as amend
from IntelligentDesignEngine.deep_span.l4_benchmark import deterministic_baselines as baseline
from IntelligentDesignEngine.deep_span.l4_benchmark import evaluation_book as ledger
from IntelligentDesignEngine.deep_span.l4_benchmark import measurements as fe
from IntelligentDesignEngine.deep_span.l4_benchmark import run_l4_benchmark_prep as prep
from IntelligentDesignEngine.deep_span.l4_benchmark.causal_adapter import (
    SIX_ZONES, SUBSYSTEMS, SubgraphActionGrammar as Grammar,
    normalize_mse, to_bridge_fingerprint, to_failure_diagnosis,
)
from IntelligentDesignEngine.deep_span.l4_delivery import find_vendor_markers
from IntelligentDesignEngine.deep_span.l4_physics.generative_grammar import GenerativeGraphGrammar
from IntelligentDesignEngine.deep_span.m1_physics import deformed_clearance as dc
from IntelligentDesignEngine.deep_span.m1_physics import graph_dsl as dsl
from IntelligentDesignEngine.deep_span.m2_core.active_mf_agent import T3_ACTIONS


@pytest.fixture(scope="module")
def spec():
    return causal.PreregistrationSpec(**json.loads(prep.PLAN.read_bytes()))


@pytest.fixture(scope="module")
def cohort(spec):
    gen.verify_spec(spec)
    data = ledger.unseal(json.loads(prep.COHORT.read_bytes()))
    assert data["preregistration_sha256"] == spec.preregistration_sha256
    return data["bridges"]


@pytest.fixture(scope="module")
def sample(cohort):
    return gen._case(0, cohort[0]["geometry_attempt"])


@pytest.fixture(scope="module")
def evidence():
    return ledger.unseal(json.loads(prep.EVIDENCE.read_bytes()))


@pytest.fixture(scope="module")
def records(evidence):
    return [causal.TrialOutcomeRecord(**log["trial"]) for log in evidence["trials"]]


def test_bridge_not_vehicle_slenderness_and_signed_offset(sample):
    s = sample.spec
    for sign in (-1, 1):
        b = replace(s.bridge, offset=sign * 205, barriers=(900, 1250), work_pa=375)
        fp = to_bridge_fingerprint(replace(s, bridge=b, depth=1700), sample.envelope)
        assert fp.span_to_depth_ratio == b.span / b.height != b.span / 1700
        assert fp.asymmetry_ratio == sign * 205 / b.bottom
        assert fp.rail_count == len(s.rails.positions)
        assert fp.slope_pct == b.slope and fp.barrier_height_ratio == 1250 / b.height
        assert fp.wind_exposure_ratio == 1.25 and fp.section_kind == "polyline"
        assert fp.material_regime == "steel"
        with pytest.raises(ValueError):
            replace(fp, engineering_release=True)


@pytest.mark.parametrize("lam, ratio", [(4.4, .5), (2.2, 1), (1.1, 2), (0, 2.2e6), (-2, 2.2e6)])
def test_signed_buckling_inversion_and_independent_axes(lam, ratio):
    row = dict(broadband_frf_z=3.0, broadband_frf_y=7.2, lambda_cr=800, framing_mode="uniform",
               portal_stays="none", live_arm_ratio=.84, live_bay_ratio=.95, stress_mpa=200,
               metrics={"frf": {"Z": {"drive": 1.55}, "Y": {"drive": 2.45}}})
    diag = to_failure_diagnosis(row, [15, 30, 20, 10, 5, 20], lam)
    assert isinstance(diag, causal.FailureDiagnosisVector)
    assert diag.buckling_ratio == pytest.approx(ratio)
    assert (diag.buckling_ratio > 1) == (lam < 2.2)
    assert diag.broadband_z_ratio == .5 and diag.broadband_y_ratio == pytest.approx(1.2)
    assert diag.governing_freq_hz == 2.45 and diag.deflection_ratio == .95
    assert diag.stress_ratio == .8
    assert diag.failure_regime == "topological_switch_required"
    assert diag.to_dict()["failure_regime"] == diag.failure_regime
    changed = to_failure_diagnosis(dict(row, portal_stays="spatial_xz"), [15, 30, 20, 10, 5, 20], lam)
    assert changed.failure_regime == "parametric"
    assert changed.content_sha256() != diag.content_sha256()


def test_broadband_exact_limit_and_anti_aliasing():
    m = dict(acc_z=6, acc_y=6, governing_freq_hz=2, framing_mode="uniform", portal_stays="none")
    d = to_failure_diagnosis(m, [15, 30, 20, 10, 5, 20], 2.2)
    assert d.failure_regime == "parametric" and d.governing_violation_score() == 0
    with pytest.raises(ValueError):
        replace(d, failure_regime="unclassified")
    with pytest.raises(ValueError):
        replace(d, engineering_release=True)
    with pytest.raises(ValueError):
        to_failure_diagnosis(m, [15, 30, 20, 10, 5, 20], float("nan"))


def test_six_zone_normalization_and_sparse_member_ledger():
    assert SUBSYSTEMS == ("root_chord", "mid_outer_chord", "web_diagonals", "portal_legs",
                          "portal_stays", "deck_walkway", "splice_joints")
    zones = dict(zip(SIX_ZONES, [17, 19, 25, 16, 8, 15], strict=True))
    w = normalize_mse(zones)
    assert set(w) == set(SUBSYSTEMS) and sum(w.values()) == pytest.approx(1)
    assert w["splice_joints"] == 0 and w["web_diagonals"] == pytest.approx(.25)
    assert all(w[k] == pytest.approx(v / 100) for k, v in zones.items())
    raw = dict(root_chord=17, mid_chord=14, outer_chord=5, web=15, sway=10, portal_leg=11,
               rail_equalizer=2, tower=3, portal_stay=8, other=15)
    assert normalize_mse({"strain_energy_pct": raw}) == pytest.approx(w)
    assert normalize_mse(dict(root_chord=95, splice_joint=5))["splice_joints"] == pytest.approx(.05)


@pytest.mark.parametrize("bad", [[0] * 6, [-1] + [1] * 5, [1, 2], [45] * 6,
                                 {"unknown": 10}, {"web": float("nan")}])
def test_reject_corrupt_energy(bad):
    with pytest.raises(ValueError):
        normalize_mse(bad)


def test_action_vocabulary_is_bijective():
    keys = [*T3_ACTIONS, *Grammar.primitives]
    encoded = [Grammar.canonical(k) for k in keys]
    assert len(set(encoded)) == len(keys)
    assert all(k.count(":") == 1 and k == Grammar.canonical(k) for k in encoded)
    assert list(map(Grammar.decode, encoded)) == keys
    assert Grammar.canonical("root_depth_delta_350") == "root_depth_delta:350"
    assert Grammar.canonical("web_topology_k_x_w") == "web_topology:k_x_w"
    assert Grammar.canonical("root_140_5") == "root:140_5"
    for bad in ("extend_150", "subgraph:invent", "root:140:5", "raise_400"):
        with pytest.raises(ValueError):
            Grammar.canonical(bad)


def test_primitive_lowering_and_free_member_network(sample):
    base = sample.spec
    assert set(Grammar.primitives) == {"subgraph:" + s for s in
        ("haunch_delta", "fish_belly", "zonal_web_swap", "spatial_stay_toggle",
         "zonal_material_upgrade", "dfm_splice_rebalance")}
    for token in Grammar.primitives[:-1]:
        recipe = Grammar.lower(base, [token])
        assert Grammar.encode_recipe(base, recipe) == (token,)
        design = Grammar.compile(base, token)
        assert design == GenerativeGraphGrammar(base).generate(recipe)
        assert design != base and design.interface_lock and design.access == base.access
    graph = dsl.Subgraph((dsl.Port("a", (0, 0, 0), (0, 0, 0)),
                          dsl.Port("b", (900, 0, 0), (900, 0, 0))),
                         (dsl.Link("free", "a", "b", "root_truss", (60, 50, 4)),))
    result = Grammar.compile(base, ["subgraph:haunch_delta"], network=graph)
    assert isinstance(result, dsl.Composition) and isinstance(result, dsl.Level3Graph)
    assert result.network is graph and result.root_depth_delta_mm > 0
    assert len(graph.compile(result.registry(), dict(result.zones))) == 1
    with pytest.raises(ValueError):
        Grammar.compile(base, (), network=replace(graph, ports=graph.ports[:1]))


def test_splice_operation_uses_real_station_and_moment():
    g = dict(nodes=[[0, 0, 0], [9000, 0, 0], [11000, 0, 0], [20000, 0, 0]],
             beams=[dict(zone="root_truss", i=i, j=i + 1) for i in (1, 2, 3)])
    x = np.array([0., 9000., 11000., 20000.])
    for moments, wanted in (([20, 1, 5, 10], 9000), ([20, 5, 1, 10], 11000)):
        stations, lengths = Grammar.rebalance_splices("subgraph:dfm_splice_rebalance", g, x,
                                                    np.array(moments))
        assert stations[0].x_mm == wanted and max(lengths) <= 12500
    with pytest.raises(ValueError, match="moments"):
        Grammar.lower(None, ["subgraph:dfm_splice_rebalance"])


def test_preregistration_regenerates_and_seals_all_arms(spec):
    integrity = gen.verify_spec(spec)
    assert integrity["passed"] and integrity["continuation"]["passed"]
    assert spec == replace(gen.seal_preregistration(spec.sealed_utc), code_hashes=spec.code_hashes,
                           preregistration_sha256=spec.preregistration_sha256)
    assert spec.n_bridges_planned == 24 and spec.total_budget_cap == 288
    assert spec.budget_cap_per_bridge == 12
    assert spec.arrival_orders == causal.generate_counterbalanced_orders(gen.IDS, seed=gen.ORDER_SEED)
    assert spec.arrival_orders["Order_B"] == spec.arrival_orders["Order_A"][::-1]
    assert len(set(spec.arrival_orders.values())) == 3
    assert spec.action_grammar_hash == Grammar.content_sha256()
    assert spec.bridge_generator_spec_hash == causal.sha256_canonical(gen.generator_spec())
    assert set(spec.arms) == {"Strong_Rule", "NSGA_II", "Causal_Rule_Heuristic", "M_Causal",
                              "M_Shuffled", "M_None", "SingleShot_LLM"}
    assert {h["family_group"] for h in spec.hypothesis_family} == {"primary", "secondary"}
    assert {h["arm_a"] for h in spec.hypothesis_family} | {
        h["arm_b"] for h in spec.hypothesis_family} == set(spec.arms)
    doc = ledger.unseal(json.loads(amend.CONTINUATION.read_bytes()))
    current = causal.PreregistrationSpec(**doc["continuation_spec"])
    before = ledger.unseal(doc["before_repair"])
    assert spec.preregistration_sha256 == amend.ORIGINAL == before["preregistration_sha256"]
    assert before["original_plan_file_sha256"] == causal.sha256_file(prep.PLAN)
    assert current.preregistration_sha256 == integrity["continuation"]["preregistration_sha256"]
    assert current.continuation_script_hashes == {"continuation.py": causal.sha256_file(amend.__file__)}
    assert set(current.code_hashes) == set(spec.code_hashes) | {"l4_benchmark/continuation.py"}
    for name, path in gen.code_files().items():
        assert current.code_hashes[name] == causal.sha256_file(path)
        if name in before["original_sources"]:
            assert spec.code_hashes[name] == sha256(before["original_sources"][name].encode()).hexdigest()
        elif name in spec.code_hashes:
            assert current.code_hashes[name] == spec.code_hashes[name]


def test_continuation_does_not_reseal_the_original_or_change_scoring(spec):
    doc = ledger.unseal(json.loads(amend.CONTINUATION.read_bytes()))
    before = ledger.unseal(doc["before_repair"])
    active = causal.PreregistrationSpec(**doc["continuation_spec"])
    assert datetime.fromisoformat(spec.sealed_utc) < datetime.fromisoformat(before["receipt_utc"])
    assert datetime.fromisoformat(before["receipt_utc"]) < datetime.fromisoformat(active.sealed_utc)
    for k in ("budget_cap_per_bridge", "total_budget_cap", "hypothesis_family", "action_grammar_hash",
              "bridge_generator_spec_hash", "arms", "arrival_orders", "alpha_fwer", "protocol_version"):
        assert getattr(active, k) == getattr(spec, k)
    for name, functions in (("measurements", ("verdict", "_energy", "diagnosis")),
                            ("analysis", ("analyze", "exact_sign_flip")),
                            ("blind24_generator", ("_case", "generate_blind24", "generator_spec")),
                            ("deterministic_baselines", ("_rule_moves", "_offspring", "_update_graph"))):
        def selected(source):
            return {f.name: ast.dump(f) for f in ast.parse(source).body
                    if isinstance(f, ast.FunctionDef) and f.name in functions}
        before_functions = selected(before["original_sources"][f"l4_benchmark/{name}.py"])
        assert set(before_functions) == set(functions)
        assert before_functions == selected((gen.HERE / f"{name}.py").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="receipt"):
        altered = ledger.seal(dict(before, persisted_responses=51))
        amend.verify_continuation(spec, document=ledger.seal(dict(doc, before_repair=altered)))
    with pytest.raises(causal.PreregistrationIntegrityError):
        changed = replace(active, budget_cap_per_bridge=13)
        amend.verify_continuation(spec, document=ledger.seal(dict(doc, continuation_spec=changed)))
    with pytest.raises(causal.PreregistrationIntegrityError):
        causal.verify_preregistration_integrity(active, executed_continuation_hashes={
            "continuation.py": "a" * 64})


def test_all_preregistration_tampering_paths(spec):
    for changed in (replace(spec, budget_cap_per_bridge=13), replace(spec, alpha_fwer=.1),
                    replace(spec, hypothesis_family=spec.hypothesis_family[1:])):
        with pytest.raises(causal.PreregistrationIntegrityError):
            causal.verify_preregistration_integrity(changed)
    for update in ({"action_grammar": {"new": "lever"}}, {"bridge_generator_spec": {"seed": 10}},
                   {"current_code_hashes": dict(spec.code_hashes, extra="1" * 64)}):
        with pytest.raises(causal.PreregistrationIntegrityError):
            causal.verify_preregistration_integrity(spec, **update)
    with pytest.raises(ValueError):
        replace(spec, engineering_release=True)


def test_cohort_physical_disjointness_and_strata(cohort):
    assert [x["bridge_id"] for x in cohort] == [f"B{i:02}" for i in range(1, 25)]
    historical = gen.reference_spans()
    assert set(historical) == {f"F{i:02}" for i in range(1, 13)} | {"C01", "C02"}
    spans = {round(b["envelope"]["span_m"] * 1000) for b in cohort}
    assert len(spans) == 24 and (min(spans), max(spans)) == (15500, 48500)
    assert not spans.intersection(historical.values())
    assert {x["bridge_id"] for x in cohort}.isdisjoint(historical)
    assert len({b["mesh"]["physics_sha256"] for b in cohort}) == 24
    assert {min(23, (x - 15500) // 1375) for x in spans} == set(range(24))
    for half in (cohort[:12], cohort[12:]):
        assert {(b["envelope"]["section_kind"], b["envelope"]["rails"]) for b in half} == set(
            product(gen.KINDS, (2, 3, 4)))
    assert len({np.sign(b["regime"]["asymmetry_ratio"]) for b in cohort}) == 2


def test_all_mesh_and_envelope_contracts(cohort):
    ducts = 0
    for b in cohort:
        env = b["envelope"].copy()
        assert env["schema"] == "L4-ENVELOPE-1" and env["interface_lock"]
        assert env.pop("envelope_sha256") == causal.sha256_canonical(env)
        assert b["mesh"]["initial_mesh_compiled"] and b["mesh"]["beams"] > 0
        assert b["initial_scheme"]["rails"]["positions"] == env["rail_seats_mm"]
        assert b["initial_scheme"]["bridge"]["obstacles"] == env["obstacles"]
        ring = b["closed_polyline_mm"]
        assert ring[:-1] == env["polyline"] and ring[0] == ring[-1]
        assert len(list(dc.prisms(ring[:-1], -1850, 1850))) == len(ring) - 3
        ribs = b["section_edge_zones"].count("soffit")
        assert ribs == {"box": 1, "polyline": 1, "五肋T梁": 5, "双箱阶梯底": 2}[env["section_kind"]]
        for seat in env["rail_seats_mm"]:
            assert any(zone == "soffit" and ring[i][0] + 135 <= seat <= ring[i+1][0] - 135
                       for i, zone in enumerate(b["section_edge_zones"]))
        if env["section_kind"] == "polyline":
            offset = b["initial_scheme"]["bridge"]["offset"]
            assert abs(ring[2][0] + ring[-2][0] - 2 * offset) > 0
            assert any(max(y for _, y in p) < b["initial_scheme"]["bridge"]["height"]
                       for p in env["obstacles"])
            ducts += 1
    assert ducts >= 6


def test_seeded_reconstruction_without_solver(sample, cohort, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected response solve during geometry qualification")
    monkeypatch.setattr(fe.mechanics, "factor", forbidden)
    monkeypatch.setattr(fe.mechanics, "analyze", forbidden)
    data = gen.prepare(sample, sample.spec)
    assert data[4] == cohort[0]["mesh"]["physics_sha256"]
    assert len(data[0]["contours"]) == 1 + len(sample.envelope.obstacles)
    assert causal.canonical_normalize(asdict(sample.spec)) == cohort[0]["initial_scheme"]
    # Compile a physical, two-edge free-member path to existing root nodes.
    g = data[3]
    root = [e for e in g["beams"] if e["kind"] == "root chord"]
    a = root[0]["i"]
    b = next(e["j"] for e in root if g["nodes"][e["j"] - 1, 0] - g["nodes"][a - 1, 0] > 700)
    p, q = tuple(g["nodes"][a - 1]), tuple(g["nodes"][b - 1])
    joint = tuple((np.array(p) + q) * .5 + np.array([0, -200, 60]))
    network = dsl.Subgraph((dsl.Port("a", p, p), dsl.Port("b", q, q), dsl.Port("c", joint)),
                           (dsl.Link("br1", "a", "c", "root_truss", (50, 40, 4)),
                            dsl.Link("br2", "c", "b", "root_truss", (50, 40, 4))))
    extended = Grammar.compile(sample.spec, (), network=network)
    new = gen.prepare(sample, extended)
    assert len(new[3]["nodes"]) == len(g["nodes"]) + 1
    assert len(new[3]["beams"]) == len(g["beams"]) + 2
    assert [e["kind"] for e in new[3]["beams"][-2:]] == ["extension br1", "extension br2"]
    assert new[4] != data[4]


def test_eight_steering_orders_are_compiled_and_bound(spec):
    doc = ledger.unseal(json.loads(prep.STRESS.read_bytes()))
    assert doc["preregistration_sha256"] == spec.preregistration_sha256
    orders = doc["orders"]
    assert orders == causal.canonical_normalize(gen.stress_orders())
    assert len({o["scenario"] for o in orders}) == len(orders) == 8
    assert sorted(b for o in orders for b in o["bridge_ids"]) == list(gen.IDS)
    for order in orders:
        c = gen.compile_steering_directive(order["contract"]["raw_instruction"])
        assert c.verify_seal() and c.decision_status == "READY" and c.parsed_directives
        assert order["contract"]["contract_sha256"] == c.contract_sha256
        assert order["after_evaluation"] == 3 and c.engineering_release is False
    by_key = {o["scenario"]: o["contract"] for o in orders}
    assert by_key["stockout"]["blacklist_entries"]
    assert by_key["site_obstacle"]["temporary_obstacles"][0]["dimension_mm"] == 180
    assert by_key["lighter"]["mass_explicitly_prioritized"]
    assert by_key["clearance_lock"]["zone_lock_mask"]["locked_values"]["interface_lock"]
    assert "portal_stays" in by_key["weld_fixture"]["zone_lock_mask"]["locked_zones"]


def test_exact_split_counter_against_brute_force():
    for deltas in ([0] * 8, [1, -1, .25], [-5, -4, 0, 2, -.5], [1/3, 2/3, -1, -1, 0]):
        result = analysis.exact_sign_flip(deltas)
        reference = causal.paired_sign_flip_test(deltas)
        assert result["extreme_count"] == reference["extreme_count"]
        assert result["p_value"] == reference["p_value"]
    assert analysis.exact_sign_flip([1] * 24)["p_value"] == 2 / (2**24)
    for bad in ([], [float("inf")], [1] * 25):
        with pytest.raises(ValueError):
            analysis.exact_sign_flip(bad)


def test_false_only_deep_guard():
    assert ENGINEERING_RELEASE is False
    for bad in (True, 1, 0, "false", None):
        with pytest.raises(ValueError):
            ledger.seal({"records": [{"engineering_release": bad}]})
    doc = ledger.seal({"engineering_release": False, "values": [1, 2]})
    doc["values"][0] += 1
    with pytest.raises(ValueError, match="seal"):
        ledger.unseal(doc)


def test_boundary_sense_for_every_strict_gate():
    # Exercise inclusive limits and strict positivity separately from observed data.
    row = dict(span_mm=33000, stress_mpa=250., peak_util=.90, live_arm_ratio=1., live_bay_ratio=1.,
               lambda_cr=2.2, kg_by_state={"governing": 2.2}, states=1, acc_y=6., acc_z=6.,
               acc_y_1pct=7., acc_z_1pct=12., rail_kn=6., wheel_kn=18., wheel_limit_kn=18.,
               seat_kn=.00001, k_nom=1.5, k_105=1.5, k_park=1.25, f1_walk_hz=.38,
               interface_lock=True, minimum_eigenvalue=1., portal_ok=True, plate_ok=True,
               loaded_clearance=True, structure_min_mm=150., truck_min_mm=.0001, clearance_states=2,
               zero_clash=True, clash_count=0, internal_mm3=0., bridge_mm3=0.,
               dfm_ok=True, weld_angle_deg=30., wall_ratio=2.5, segments_mm=[12500.],
               last_mode_hz=3.30001)
    assert fe.verdict(row)["verified"]
    assert fe.verdict(row)["margin_1pct"] == -6.
    changes = dict(stress_mpa=250.01, peak_util=.90001, live_arm_ratio=1.00001, live_bay_ratio=1.00001,
                   lambda_cr=2.1999, states=2, acc_y=6.00001, acc_z=6.00001, rail_kn=5.9999,
                   seat_kn=0., wheel_kn=18.01, k_nom=1.49, k_105=1.4999, k_park=1.24,
                   f1_walk_hz=.379, minimum_eigenvalue=0., interface_lock=False,
                   portal_ok=False, plate_ok=False, loaded_clearance=False, structure_min_mm=149.99,
                   truck_min_mm=0., clearance_states=1, zero_clash=False, clash_count=1,
                   internal_mm3=1., bridge_mm3=1., dfm_ok=False, weld_angle_deg=29.99,
                   wall_ratio=2.51, segments_mm=[12501], last_mode_hz=3.30)
    for key, bad in changes.items():
        assert not fe.verdict({**row, key: bad})["verified"], key
    assert fe.verdict(dict(row, rail_kn=-5))["ratios"]["rail"] > 1
    assert fe.verdict(dict(row, seat_kn=-1))["ratios"]["seat"] > 1

    # Verify native scalar conversion and exact JSON round-trip on a multi-failure score.
    varied = dict(row, stress_mpa=np.float64(277.13), acc_z=np.float64(9.28),
                  acc_y=np.float64(13.37), live_bay_ratio=np.float64(1.0047),
                  wheel_kn=np.float64(19.13), seat_kn=np.float64(-1.151))
    normalized = causal.canonical_normalize(varied)
    assert all(type(normalized[k]) is float for k in ("stress_mpa", "acc_z", "acc_y", "seat_kn"))
    assert fe.verdict(normalized) == fe.verdict(json.loads(prep._json(varied)))


def test_prefix_transfer_refusal_uses_only_the_original_rule_step(sample):
    # No physics or study data. A proposed seventh unique request would be
    # unaffordable here, even if the hypothetical second donor were cheaper.
    base = dict(bridge_id=sample.spec.name, acc_z=4., acc_y=3., lambda_cr=3.,
                framing_mode="uniform", portal_stays="none", governing_freq_hz=2.,
                mse_6zone_pct=dict(root_chord=55., mid_chord=45.), verified=True,
                violation=0., mass_kg=15000., failures=[],
                ratios={k: .8 for k in ("rail", "seat", "wheel", "overturn", "overload",
                                          "park", "stress", "strength", "FRF_Z", "FRF_Y")})
    requested = []
    def evaluate(tokens):
        requested.append(tokens)
        if tokens == ("root_200",):
            raise ledger.PhysicalBudgetExhausted()
        return dict(base, physics_sha256=causal.sha256_canonical(tokens))
    rule = baseline._trial(sample, gen.ARMS[0], 2, None, evaluate)[0]
    requested.clear()
    graph = SimpleNamespace(cards=[1, 2], retrieve=lambda **kw: [
        SimpleNamespace(operator_sequence=("root:200",), skill_id="primary"),
        SimpleNamespace(operator_sequence=("root:160",), skill_id="other")])
    attempted, trace, _, _, applied = baseline._trial(sample, gen.ARMS[2], 2, graph, evaluate)
    assert attempted == rule and len(attempted) == 6 and applied is None
    assert trace[0]["capacity_refusal"] == "primary" and trace[-1]["kind"] == "mse_repair"
    assert ("root_200",) in requested and ("root_160",) not in requested


def test_scheduler_refuses_foreign_and_uncompleted_records(spec):
    first, second = spec.arrival_orders["Order_A"][:2]
    arm = gen.ARMS[2]
    scheduler = causal.PrefixStreamScheduler(spec.arrival_orders, allowed_arms=gen.ARMS)
    digest = scheduler.prefix_digest(arm, "Order_A", 0)
    a = causal.TrialOutcomeRecord("first", first, "Order_A", 0, arm, "default", 0, (), digest,
                                  False, 0., {}, 6, True)
    with pytest.raises(causal.PrefixLeakageError):
        scheduler.allowed_prefix(arm, "Order_A", 1)
    scheduler.record_completion(a)

    def check(prefix):
        return scheduler.assert_prefix_isolation(arm_id=arm, order_id="Order_A", target_bridge_id=second,
                                                 arrival_index=1, observed_records=prefix)

    assert check([a]) == scheduler.prefix_digest(arm, "Order_A", 1)
    for wrong in ([], [a, a], [replace(a, arm_id=gen.ARMS[0])], [replace(a, order_id="Order_B")],
                  [replace(a, seed=2)], [replace(a, bridge_id=second, arrival_index=1)],
                  [replace(a, bridge_id=spec.arrival_orders["Order_A"][3], arrival_index=3)],
                  [replace(a, primary_metric=99.)]):
        with pytest.raises(causal.PrefixLeakageError):
            check(wrong)
    with pytest.raises(causal.PreregistrationIntegrityError):
        gen.verify_spec(spec, [replace(a, budget_used=13)])


def test_full_ledger_has_only_preregistered_charges(spec, cohort, evidence):
    assert evidence["preregistration_sha256"] == spec.preregistration_sha256
    assert evidence["integrity"]["passed"]
    entries = evidence["evaluation_ledger"]
    previous = spec.preregistration_sha256
    seen, counts, controllers_seen = set(), Counter(), set()
    for event in entries:
        item = ledger.unseal(event)
        assert item["previous"] == previous
        previous = event["sha256"]
        assert datetime.fromisoformat(item["started_utc"]) >= datetime.fromisoformat(spec.sealed_utc)
        arm, order, bid = item["first_request"].split("/")
        assert bid == item["bridge_id"] and arm in gen.ARMS and order in spec.arrival_orders
        controllers_seen.add(arm)
        key = item["physics_sha256"]
        if not key:
            assert ("geometry_rejection" in item) ^ ("capacity_refusal" in item)
            assert "reading" not in item
            continue
        if "reading" not in item:
            assert key in seen
            continue
        assert key not in seen
        counts[bid] += 1
        seen.add(key)
        r = item["reading"]
        assert r["physics_sha256"] == key and r["bridge_id"] == bid
        assert r["measurement_seconds"] >= sum(r["stage_seconds"].values()) > 0
        assert set(r["stage_seconds"]) == {"field_geometry", "dfm", "consistent_kg"}
        assert r["states"] == len(r["kg_by_state"]) == 216 and r["clearance_states"] == 217
        assert r["kg_method"] == "full_dof_signed_kg"
        assert min(r["kg_by_state"].values()) == r["lambda_cr"] == r["kg_by_state"][r["kg_state"]]
        assert r["diagnosis"]["buckling_ratio"] == 2.2 / max(float(r["lambda_cr"]), 1e-6)
        assert r["margin_1pct"] == 6. - max(r["acc_z_1pct"], r["acc_y_1pct"])
        assert r["diagnosis"]["mse_subsystem_weights"] == pytest.approx(normalize_mse(r["mse_raw_pct"]))
        assert r["verified"] == (not r["failures"])
        if r["verified"]:
            assert r["stress_mpa"] <= 250 and r["peak_util"] <= .90
            assert max(r["live_bay_ratio"], r["live_arm_ratio"]) <= 1
            assert r["lambda_cr"] >= 2.2 and max(r["acc_z"], r["acc_y"]) <= 6.
            assert r["rail_kn"] >= 6 and r["seat_kn"] > 0 and r["wheel_kn"] <= r["wheel_limit_kn"]
            assert r["k_nom"] >= 1.5 and r["k_105"] >= 1.5 and r["k_park"] >= 1.25
            assert r["zero_clash"] and r["loaded_clearance"] and r["dfm_ok"] and all(r["flags"].values())
            assert r["structure_min_mm"] >= 150 and r["truck_min_mm"] > 0
    accounts = evidence["accounting"]
    assert accounts["measurement_chain_sha256"] == previous
    lost = evidence["integrity"]["continuation"]["interrupted"]
    assert accounts["lost_readings"] == 1 and lost["bridge_id"] == "B18"
    counts[lost["bridge_id"]] += 1
    assert len(seen) == accounts["validated_evaluations"]
    assert len(seen) + 1 == accounts["real_evaluations"] == sum(counts.values()) <= 288
    assert accounts["per_bridge"] == counts and set(counts) == set(gen.IDS)
    assert 6 <= min(counts.values()) <= max(counts.values()) <= 12
    assert {b["mesh"]["physics_sha256"] for b in cohort} <= seen
    assert {"Strong_Rule", "NSGA_II"} <= controllers_seen
    assert accounts["all_state_pencils"] == 216 * len(seen)
    assert sum(r["new_fea"] for r in evidence["summary"].values()) == len(seen) + 1


def test_original_prefix_and_reserved_identity_survive_replay(evidence):
    audit = evidence["integrity"]["continuation"]
    entries = evidence["evaluation_ledger"]
    n, lost = audit["prior_event_count"], audit["interrupted"]
    prior, after = entries[:n], entries[n:]
    assert sum("reading" in item for item in prior) == audit["persisted_responses"] == 52
    assert sha256(b"".join(causal.canonical_bytes(e) + b"\n" for e in prior)).hexdigest() == (
        audit["previous_ledger_sha256"])
    assert all("continuation_sha256" not in e for e in prior)
    assert all(e["continuation_sha256"] == audit["preregistration_sha256"] for e in after)
    assert datetime.fromisoformat(after[0]["started_utc"]) >= datetime.fromisoformat(audit["sealed_utc"])
    assert all(lost[k] == after[0][k] for k in lost if k != "started_utc")
    assert sum(e["request"] == lost["request"] for e in entries) == 1
    assert after[0]["reading"]["physics_sha256"] == lost["physics_sha256"]
    assert evidence["execution"]["sequential_invocations"] == 2
    assert evidence["elapsed_s"] >= evidence["accounting"]["total_measured_s"]
    assert evidence["accounting"]["capacity_refusals"] == sum("capacity_refusal" in x for x in entries)


def test_ledger_rejects_tampering_and_reordering(spec, evidence):
    entries = evidence["evaluation_ledger"]
    with pytest.raises(ValueError, match="seal"):
        ledger.EvaluationBook(spec, entries=[dict(entries[0], bridge_id="B00")])
    with pytest.raises(ValueError, match="chain"):
        ledger.EvaluationBook(spec, entries=entries[1:2])
    r = entries[0]["reading"]
    with pytest.raises(ValueError, match="buckling|load book"):
        ledger.validate_measurement(dict(r, lambda_cr=r["lambda_cr"] + 1.))
    with pytest.raises(ValueError, match="gate"):
        ledger.validate_measurement(dict(r, verified=not r["verified"]))


def test_full_gate_intersection_and_both_axes_reconstructed_independently(evidence):
    for event in evidence["evaluation_ledger"]:
        if "reading" not in event:
            continue
        r = event["reading"]
        assert sum(r["mse_6zone_pct"].values()) == pytest.approx(100.)
        assert set(r["mse_6zone_pct"]) == set(SIX_ZONES)
        assert all(0 <= value <= 100 for value in r["mse_6zone_pct"].values())
        assert r["diagnosis"]["broadband_z_ratio"] == r["acc_z"] / 6.
        assert r["diagnosis"]["broadband_y_ratio"] == r["acc_y"] / 6.
        for p in (1, 2):
            peaks = r[f"peak_{p}pct"]
            assert set(peaks) == {"Y", "Z"}
            for channel in peaks.values():
                assert 1.35 <= channel["drive"] <= 3.30
                assert channel["damping_pct"] == p and 1 <= channel["mode"] <= r["frequency_count"]
        assert r["margin_1pct"] == 6. - max(channel["acc"] for channel in r["peak_1pct"].values())
        floor = .28 if r["span_mm"] >= 40000 else .38 if r["span_mm"] >= 30000 else .55
        ok = (r["stress_mpa"] <= 250 and r["peak_util"] <= .9 and r["live_arm_ratio"] <= 1
              and r["live_bay_ratio"] <= 1 and r["f1_walk_hz"] >= floor
              and min(r["kg_by_state"].values()) >= 2.2 and len(r["kg_by_state"]) == 216
              and r["acc_z"] <= 6 and r["acc_y"] <= 6 and r["last_mode_hz"] > 3.30
              and r["rail_kn"] >= 6 and r["seat_kn"] > 0 and r["wheel_kn"] <= r["wheel_limit_kn"]
              and r["k_nom"] >= (1.55 if r["span_mm"] == 16410 else 1.50)
              and r["k_105"] >= 1.5 and r["k_park"] >= 1.25 and r["minimum_eigenvalue"] > 0
              and r["dfm_ok"] and r["weld_angle_deg"] >= 30 and r["wall_ratio"] <= 2.5
              and max(r["segments_mm"]) <= 12500.000001 and r["interface_lock"]
              and r["portal_ok"] and r["plate_ok"] and r["loaded_clearance"]
              and r["structure_min_mm"] >= 150 and r["truck_min_mm"] > 0 and r["clearance_states"] == 217
              and r["zero_clash"] and r["clash_count"] == r["internal_mm3"] == r["bridge_mm3"] == 0)
        assert r["verified"] is ok


def test_every_recipe_and_selected_outcome_is_request_bound(spec, cohort, evidence, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Replay must never run live mechanics")
    monkeypatch.setattr(ledger, "prepare", forbidden)
    monkeypatch.setattr(ledger, "measure", forbidden)
    cases = [replace(gen._case(i, site["geometry_attempt"]), mesh=site["mesh"])
             for i, site in enumerate(cohort)]
    by_name = {case.spec.name: case for case in cases}
    entries = evidence["evaluation_ledger"]
    ids = {e["request"]: e["physics_sha256"] for e in entries}
    assert len(entries) == len(ids)
    for item in entries:
        case = by_name[item["bridge_id"]]
        assert ledger.request_id(case, tuple(item["recipe"])) == item["request"]
        if item["physics_sha256"]:
            design = Grammar.compile(case.spec, item["recipe"])
            assert design.interface_lock and design.access == case.spec.access
            assert ledger.graph_sha256(design) == item["graph_sha256"]
    book = ledger.EvaluationBook(spec, entries=entries)
    _, traces, _ = baseline.campaign(spec, cases, book)
    assert traces == evidence["trials"]
    assert book.accounting() == evidence["accounting"]
    for trace in traces:
        trial = trace["trial"]
        case = by_name[trial["bridge_id"]]
        candidates = []
        for action in trace["candidates"]:
            key = ledger.request_id(case, action["recipe"])
            assert ids[key] == action["physics_sha256"]
            candidates.append(book.responses[ids[key]])
        j = min(range(6), key=lambda i: (not candidates[i]["verified"], candidates[i]["violation"],
                candidates[i]["mass_kg"], max(candidates[i]["acc_z"], candidates[i]["acc_y"]), i))
        assert trace["selected"] == j
        assert trial["solved"] is any(r["verified"] for r in candidates)
        assert trial["metrics"]["mass_kg"] == candidates[j]["mass_kg"]


def test_real_streams_replay_all_prefixes_and_breakers(spec, records, evidence):
    assert len(records) == 216
    scheduler = causal.PrefixStreamScheduler(spec.arrival_orders, allowed_arms=gen.ARMS)
    cards = defaultdict(dict)
    applied = negatives = 0
    for t, log in zip(records, evidence["trials"], strict=True):
        arm, order = t.arm_id, t.order_id
        prior = scheduler.completed_records(arm, order)
        scheduler.assert_prefix_isolation(arm_id=arm, order_id=order, arrival_index=t.arrival_index,
                                          target_bridge_id=t.bridge_id, observed_records=prior,
                                          expected_digest=t.prefix_digest_sha256)
        assert t.observed_prefix_bridge_ids == spec.arrival_orders[order][:t.arrival_index]
        actions = log["candidates"]
        assert t.budget_used == len(actions) == len({x["physics_sha256"] for x in actions}) == 6
        assert 0 <= log["selected"] < 6
        if arm == "NSGA_II":
            for i, child in enumerate(actions[3:], 3):
                assert child["kind"] == "crossover_mutation"
                assert len(child["survivors"]) == 3 and max(child["parents"]) < i
        if arm != "Causal_Rule_Heuristic":
            assert not log["recommendations"] and not log["memory"]
        for skill in log["recommendations"]:
            source = cards[order][skill]
            assert source in t.observed_prefix_bridge_ids and source != t.bridge_id
        mem = log["memory"]
        if "applied" in mem:
            applied += 1
            m = mem["applied"]
            assert m["skill_id"] in log["recommendations"]
            assert cards[order][m["skill_id"]] == m["source_bridge_id"]
            assert mem["outcome"]["skill_id"] == m["skill_id"]
            assert actions[-1]["kind"] == "prefix_transfer" and not m["circuit_open"]
            negatives += int(mem["outcome"]["is_negative_transfer"])
        scheduler.record_completion(t)
        if "promoted" in mem:
            c = mem["promoted"]
            assert c["arrival_index"] == t.arrival_index and c["source_bridge_id"] == t.bridge_id
            assert c["verified_zero_clash"] and not c["is_placebo"]
            assert all(len(op.split(":")) == 2 for op in c["operator_sequence"])
            assert c["source_physics_sha256"] in {a["physics_sha256"] for a in actions[3:]}
            cards[order][c["skill_id"]] = t.bridge_id
    assert applied == evidence["memory"]["applied"]
    assert negatives == evidence["memory"]["negative_transfer_events"]
    assert scheduler.audit_schedule_integrity() == evidence["schedule"]
    assert evidence["schedule"]["n_streams"] == 9


def test_clustered_statistics_independent_enumeration_and_bootstrap(spec, evidence, records):
    stats = evidence["statistics"]
    assert stats["n_independent_bridges"] == 24 and stats["pseudoreplication_guard_verified"]
    assert stats["bootstrap_resamples"] == 20000
    assert len(stats["contrasts"]) == 6
    assert analysis.analyze(spec, records) == stats
    expected_ids = {h["contrast_id"] for h in spec.hypothesis_family if h["arm_a"] in gen.ARMS}
    assert {c["contrast_id"] for c in stats["contrasts"]} == expected_ids
    raw = []
    for c in stats["contrasts"]:
        assert c["n_raw_trial_pairs"] == 72 and c["n_independent_bridges"] == 24
        assert c["n_permutations"] == 2**24 and c["permutation_method"] == "exact_sign_flip"
        assert c["wins"] + c["losses"] + c["ties"] == 24
        delta = np.array(c["bridge_deltas"])
        # Independently enumerate all sign pairs in bounded-memory rectangular blocks.
        signs = np.array(list(product((-1, 1), repeat=12)), dtype=float)
        a, b = signs @ delta[:12], signs @ delta[12:]
        n = sum(np.count_nonzero(np.abs(x[:, None] + b[None, :]) >= abs(delta.sum()) - 24e-12)
                for x in np.split(a, 32))
        assert n == c["extreme_count"] and n / 2**24 == c["p_value_raw"]
        raw.append(c["p_value_raw"])
        # Independently sample paired bridge indices once, without order replication.
        tag = "|".join([str(gen.ORDER_SEED), "boot", c["contrast_id"], c["arm_a"],
                        c["arm_b"], c["metric"]])
        rng = np.random.default_rng(int.from_bytes(sha256(tag.encode()).digest()[:8], "little"))
        means = delta[rng.integers(0, 24, size=(20000, 24))].mean(axis=1)
        bounds = np.quantile(means, [.025, .975])
        assert [c["ci_95_low"], c["ci_95_high"]] == pytest.approx(bounds)
        assert c["mean_delta"] == pytest.approx(delta.mean())
    last = 0.
    for j, i in enumerate(sorted(range(len(raw)), key=raw.__getitem__)):
        last = max(last, min(1., (len(raw) - j) * raw[i]))
        assert stats["contrasts"][i]["p_value_holm"] == last
        assert stats["contrasts"][i]["significant_holm"] == (last <= .05)
    for wrong in (records[:-1], [*records[:-1], records[0]], records * 2):
        with pytest.raises(causal.PseudoreplicationError):
            analysis.analyze(spec, wrong)


def test_csv_and_published_digests(evidence):
    hashes = {p.name: causal.sha256_file(p) for p in
              (prep.PLAN, prep.COHORT, prep.STRESS, prep.CSV, prep.REPORT, amend.CONTINUATION)}
    assert evidence["file_hashes"] == hashes
    with prep.CSV.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 216 and sum(int(r["new_fea"]) for r in rows) == evidence["accounting"]["real_evaluations"]
    assert [r["bridge_id"] for r in rows if int(r["lost_readings"])] == ["B18"]
    for arm in gen.ARMS:
        group = [row for row in rows if row["arm_id"] == arm]
        summary = evidence["summary"][arm]
        assert len(group) == summary["cells"] == 72
        assert Counter(r["bridge_id"] for r in group) == {i: 3 for i in gen.IDS}
        assert sum(r["passed"] == "true" for r in group) == summary["passed"]
        assert {r["trial_evals"] for r in group} == {"6"}
        assert {r["engineering_release"] for r in group} == {"false"}
        cold = [float(r["cold_measured_s"]) for r in group]
        assert np.mean(cold) == pytest.approx(summary["mean_cold_measured_s"])
        assert np.mean([float(r["mass_kg"]) for r in group]) == pytest.approx(summary["mean_mass_kg"])
    assert prep.REPORT.read_bytes() == prep._report(evidence)


def test_no_online_or_external_entry_and_vendor_neutrality(evidence):
    audit = evidence["execution"]
    assert audit["audit_guard_enabled"] and audit["process_count"] == 1
    assert audit["threads"] == {k: "1" for k in ("MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS")}
    assert audit["paid_tokens"] == audit["online_calls"] == audit["external_launches"] == 0
    assert audit["future_arms_executed"] == []
    assert all(t["trial"]["arm_id"] in gen.ARMS for t in evidence["trials"])
    brand = re.sub(r"[vV]\d+$", "", gen.ROOT.name)
    sources = sorted(gen.HERE.glob("*.py"))
    for p in [*sources, Path(__file__), prep.PLAN, prep.COHORT, prep.STRESS, prep.CSV,
              prep.EVIDENCE, prep.REPORT, amend.CONTINUATION]:
        text = p.read_text(encoding="utf-8")
        assert not find_vendor_markers(text, extra_forbidden=(brand,) if len(brand) > 2 else ())
        if p.suffix == ".json":
            value = json.loads(text)
            assert value["engineering_release"] is False
            ledger.checked(value)
    for p in sources:
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert set(name.split(".")).isdisjoint({"subprocess", "multiprocessing", "requests",
                    "httpx", "urllib", "socket", "win32com", "pythoncom", "live_llm_provider"})

def _mock_measurement(case, keys):
    """Two synthetic states. No cache, historic measurements or live solvers."""
    z_failure = case.spec.bridge.span == 15500 and "sway_12" not in keys
    weld_failure = case.spec.bridge.span != 15500 and "web_topology_warren" not in keys
    return dict(span_mm=case.spec.bridge.span, bridge_id=case.spec.name, stress_mpa=152.,
                peak_util=.72, live_arm_ratio=.65, live_bay_ratio=.57, lambda_cr=3.5,
                kg_by_state={"a": 3.5, "b": 4.}, states=2, acc_y=3., acc_z=7.5 if z_failure else 5.,
                acc_y_1pct=4., acc_z_1pct=9., rail_kn=18., wheel_kn=15., wheel_limit_kn=case.spec.bridge.wheel_kn,
                seat_kn=3., k_nom=1.8, k_105=1.57, k_park=1.6, f1_walk_hz=1.6,
                interface_lock=True, minimum_eigenvalue=1., portal_ok=True, plate_ok=True,
                loaded_clearance=True, structure_min_mm=250., truck_min_mm=20., clearance_states=3,
                zero_clash=True, clash_count=0, internal_mm3=0., bridge_mm3=0.,
                dfm_ok=not weld_failure, weld_angle_deg=25. if weld_failure else 32., wall_ratio=2.,
                segments_mm=[6700., 8800.], last_mode_hz=4.7, mass_kg=10000.+len(keys),
                mse_6zone_pct=dict(zip(SIX_ZONES, [12, 13, 40, 12, 8, 15])),
                physics_sha256=causal.sha256_canonical([case.spec.name, keys]),
                request_id=ledger.request_id(case, keys), engineering_release=False,
                measurement_seconds=12345., framing_mode="uniform", portal_stays="none",
                verified=True)  # Deliberately untrustworthy. Gates must be recomputed.


def _mock_proposer(context):
    return {"operators": context["recovery_options"][0]["recipe"], "parent_index": None}


@pytest.mark.parametrize("evidence_row,expected", [
    (dict(acc_z=6.00001), "z_broadband_resonance"),
    (dict(failures=["Z_BROADBAND_RESONANCE"]), "z_broadband_resonance"),
    (dict(weld_angle_deg=29.99), "dfm_weld_angle"),
    (dict(rail_kn=5.99), "negative_reaction"),
    (dict(seat_kn=0), "negative_reaction"),
    (dict(k_105=1.49), "negative_reaction"),
    (dict(lambda_cr=2.199999), "stress_buckling"),
    (dict(peak_util=.91), "stress_buckling"),
    (dict(zero_clash=False, rail_kn=-2.), "clash"),
    (dict(acc_z=6., weld_angle_deg=30., rail_kn=6., seat_kn=.01, lambda_cr=2.2,
          peak_util=.9, verified=True), "feasible"),
])
def test_multi_budget_regimes_and_executable_rewrites(evidence_row, expected):
    from IntelligentDesignEngine.deep_span.l4_benchmark.multi_budget import classify_failure, recovery_moves
    assert classify_failure(evidence_row) == expected
    moves = list(recovery_moves(expected))
    assert bool(moves) == (expected != "feasible")
    for _, ops in moves:
        assert all(op in T3_ACTIONS for op in ops)
        assert len(baseline.combine(ops)) == len(ops)


def test_multi_budget_sweep_isolation_statistics_and_hooks():
    from IntelligentDesignEngine.deep_span.l4_benchmark.multi_budget import (
        ARMS, BUDGETS, analyze_sweep, preregister_sweep, run_budget_sweep, verify_sweep)

    cases = [gen._case(i, 0) for i in range(2)]
    plan = preregister_sweep(cases, sealed_utc="2026-12-29T00:00:00+00:00")
    assert BUDGETS == (6, 12, 24, 48)
    specs = verify_sweep(plan, cohort=cases)
    assert len({s.preregistration_sha256 for s in specs.values()}) == 4
    for budget, spec in specs.items():
        assert spec.arms == ARMS and spec.total_budget_cap == budget * len(cases)
        assert spec.budget_cap_per_bridge == budget
        assert "l4_benchmark/multi_budget/policy.py" in spec.code_hashes
        assert "l4_benchmark/multi_budget/policy.py" not in gen.code_files()

    contexts = []
    def propose(context):
        contexts.append(context)
        if context["slot"] == 3:
            # The proposer chooses a legal targeted intervention on its own observations.
            assert all(r["status"] == "measured" for r in context["history"])
            if context["geometry"]["span_m"] == 15.5:
                assert all(not r["outcome"]["verified"] for r in context["history"])
            return _mock_proposer(context)
        if context["slot"] == 4:
            return dict(parent_index=None, operators=["sway_12", "web_topology_warren"])
        return _mock_proposer(context)

    result = run_budget_sweep(cases, _mock_measurement, plan=plan, llm_proposer=propose)
    assert result["plan"] == plan and result["engineering_release"] is False
    assert ledger.unseal(result)["analysis"] == result["analysis"]
    assert len(contexts) == sum(b-3 for b in BUDGETS) * len(cases) * 3
    for c in contexts:
        assert len(c["history"]) == c["slot"] and c["slot"] < c["budget"]
        assert [s["slot"] for s in c["history"]] == list(range(c["slot"]))
        assert all(k not in json.dumps(c) for k in (
            "trial_id", "bridge_id", "order_id", "physics_sha256", "measurement_seconds",
            "preregistration_sha256", "B01", "B02", "NSGA_II", "Strong_Rule"))
    logs, stats = result["trials"], result["analysis"]
    assert len(logs) == len(ARMS) * 3 * len(cases) * len(BUDGETS)
    counts = Counter()
    for entry in logs:
        t, trace = entry["trial"], entry["candidates"]
        assert t["engineering_release"] is False
        assert t["budget_used"] == len(trace) and all(item["evaluator_called"] for item in trace)
        assert [e["recipe"] for e in trace[:3]] == [list(baseline.combine(r)) for r in baseline.STARTS]
        assert len(t["observed_prefix_bridge_ids"]) == t["arrival_index"]
        assert t["bridge_id"] not in t["observed_prefix_bridge_ids"]
        counts[t["arm_id"], t["budget_used"]] += 1
        if t["arm_id"] != "NSGA_II" and t["bridge_id"] == "B01":
            assert trace[3]["kind"] == "z_anti_sway"
            assert {"portal_stays_spatial_xz", "sway_12"} <= set(trace[3]["recipe"])
            assert trace[3]["outcome"]["verified"]
    assert set(counts.values()) == {3*len(cases)} and len(counts) == 16
    contrasts = stats["contrasts"]
    assert len(contrasts) == 24
    assert all(c["arm_a"] == "LLM_Chief_Engineer" for c in contrasts)
    for c in contrasts:
        assert c["n_independent_bridges"] == 2 and c["n_raw_trial_pairs"] == 6
        assert c["n_permutations"] == 4
        values = c["bridge_deltas"]
        assert c["p_value_raw"] == sum(abs(sum(v*s for v, s in zip(values, signs))) >=
                                        abs(sum(values)) - 2.e-12 for signs in product((-1, 1), repeat=2)) / 4
    assert [c["p_value_holm"] for c in contrasts] == causal.holm_bonferroni(
        [c["p_value_raw"] for c in contrasts])
    assert any(c["mean_delta"] != 0 for c in contrasts)
    with pytest.raises(causal.PseudoreplicationError):
        analyze_sweep(plan, logs[:-1])
    with pytest.raises(causal.PseudoreplicationError):
        analyze_sweep(plan, logs + [logs[0]])
    forged = ledger.unseal(logs[0])
    forged["trial"] = dict(forged["trial"], prefix_digest_sha256="a"*64)
    with pytest.raises(causal.PrefixLeakageError):
        analyze_sweep(plan, [ledger.seal(forged), *logs[1:]])


def test_multi_budget_elbow_recovery_and_proposer_refusals():
    from IntelligentDesignEngine.deep_span.l4_benchmark.multi_budget import run_budget_sweep

    case = gen._case(1, 0)
    def angle(case, keys):
        # No fixed start has this pair of elbow-bay edits.
        weld = {"portal_stays_spatial_xz", "web_topology_warren"} <= set(keys)
        return dict(_mock_measurement(case, keys), dfm_ok=weld, weld_angle_deg=33. if weld else 24.)

    def proposer(c):
        if c["slot"] == 3:
            response = _mock_proposer(c)
            c["history"][0]["outcome"]["mass_kg"] = -10  # a deep copy only
            return response
        if c["slot"] == 4:
            return {"parent_index": 9, "operators": ["web_4"]}
        raise RuntimeError("sensitive response omitted")

    result = run_budget_sweep([case], angle, budgets=(6,), llm_proposer=proposer)
    assert "sensitive" not in str(result)
    for log in result["trials"]:
        trace = log["candidates"]
        arm = log["trial"]["arm_id"]
        assert trace[0]["outcome"]["mass_kg"] == 10000.
        if arm != "NSGA_II":
            assert trace[3]["kind"] == "elbow_bay_dfm"
            assert trace[3]["outcome"]["verified"]
        if arm == "LLM_Chief_Engineer":
            assert [t["status"] for t in trace[-2:]] == ["invalid_proposal", "adapter_error"]
            assert sum(t["evaluator_called"] for t in trace) == 4
            assert log["trial"]["budget_used"] == 6


@pytest.mark.parametrize("bad", [(), (12, 12), (4,), (24.,), (True,)])
def test_multi_budget_preregistration_rejects_ambiguous_caps(bad):
    from IntelligentDesignEngine.deep_span.l4_benchmark.multi_budget import preregister_sweep
    with pytest.raises(ValueError):
        preregister_sweep([gen._case(0, 0)], budgets=bad)


def test_multi_budget_fail_closed_before_and_after_first_measurement():
    from IntelligentDesignEngine.deep_span.l4_benchmark.multi_budget import (
        run_budget_sweep, preregister_sweep, verify_sweep)

    cases = [gen._case(0, 0)]
    plan = preregister_sweep(cases, budgets=(6,))
    forged = json.loads(json.dumps(plan))
    forged["specs"]["6"]["code_hashes"]["l4_benchmark/multi_budget/policy.py"] = "a"*64
    with pytest.raises(ValueError):
        verify_sweep(forged)
    with pytest.raises(causal.PreregistrationIntegrityError):
        verify_sweep(ledger.seal(ledger.unseal(plan) | {"specs": forged["specs"]}))
    with pytest.raises(causal.PreregistrationIntegrityError):
        run_budget_sweep(cases, _mock_measurement, plan=plan, llm_proposer=_mock_proposer, budgets=(12,))
    with pytest.raises(TypeError):
        run_budget_sweep(cases, _mock_measurement, llm_proposer=None)
    with pytest.raises(causal.PrefixLeakageError):
        run_budget_sweep(cases, lambda c, r: dict(_mock_measurement(c, r), bridge_id="B02"),
                         plan=plan, llm_proposer=_mock_proposer, budgets=(6,))
    with pytest.raises(ValueError):
        run_budget_sweep(cases, lambda c, r: dict(_mock_measurement(c, r), engineering_release=True),
                         plan=plan, llm_proposer=_mock_proposer, budgets=(6,))
