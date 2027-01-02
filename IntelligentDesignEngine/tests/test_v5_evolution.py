"""Offline V5 protocol acceptance. No solver stubs and no model/network transport.

Only the two pure measurement journal files are eligible for acceleration.
Set V5_PHYSICS_CACHE_DIR to a previously qualified V5 run. On an empty
workstation the same tests fill their private store with the actual V4 solver.
"""
from __future__ import annotations

from collections import Counter
import csv
from dataclasses import asdict, replace
import json
import math
import os
from pathlib import Path
import shutil
import socket
import sys

import pytest

from IntelligentDesignEngine.deep_span.l4_benchmark import llm_budget_guard as ledger
from IntelligentDesignEngine.deep_span.l4_benchmark.evaluation_book import validate_measurement
from IntelligentDesignEngine.deep_span.l4_causal import PrefixLeakageError
from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.m1_physics.clash_guard import _aabb_bounds
from IntelligentDesignEngine.deep_span.v5_unified import cohort15 as cohort
from IntelligentDesignEngine.deep_span.v5_unified import dual_loop as loop
from IntelligentDesignEngine.deep_span.v5_unified import run_v5_evolution as runner
from IntelligentDesignEngine.deep_span.v5_unified import objectives_intent as oi
from IntelligentDesignEngine.deep_span.v5_unified.online_causal import (
    CardDeck, CHANNELS, OnlineCausalEvolutionEngine, measured_controls,
)


@pytest.fixture(scope="module", autouse=True)
def offline():
    def denied(*args, **kwargs):
        pytest.fail("Transport invoked in offline V5 test")

    with pytest.MonkeyPatch.context() as patch:
        for owner, key in ((socket, "create_connection"), (socket.socket, "connect"),
                           (socket.socket, "connect_ex"), (ledger, "_request_once")):
            patch.setattr(owner, key, denied)
        yield


def _seed_physics_cache(source, root):
    """Only a protocol match is eligible. The private guard still replays every seal."""
    journal = source/"v5_physics_cache.jsonl"
    marker = journal.with_suffix(".head")
    if not journal.exists() and not marker.exists():
        return False
    try:
        with journal.open("rb") as stream:
            header = json.loads(stream.readline())
        protocol = header["config"]["protocol_sha256"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ledger.LedgerError("Invalid external physics cache header") from exc
    if protocol != ledger.digest(cohort._cache_protocol()):
        return False
    if not marker.is_file():
        raise ledger.LedgerError("Missing external physics cache head")
    for path in (marker, journal):
        shutil.copyfile(path, root/path.name)
    return True


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    root = tmp_path_factory.mktemp("v5")
    runs = Path(sys.executable).resolve().parents[2]/"runs"
    source = Path(os.environ.get("V5_PHYSICS_CACHE_DIR", runs/"v5_physics_cache_merged"))
    _seed_physics_cache(source, root)
    return root


def test_external_cache_protocol_change_rebuilds_privately_and_tamper_fails_closed(tmp_path):
    old, current, private = (tmp_path/name for name in ("old", "current", "private"))
    private.mkdir()
    with ledger.BudgetGuard(old, study="v5_physics_cache", max_api_calls=0, model="offline",
                            mock_llm=True, protocol={"version": "previous"}) as previous:
        original = previous.path.read_bytes()
    assert not _seed_physics_cache(old, private)
    assert not list(private.iterdir())
    with cohort.PhysicsCache(private, workers=1) as cache:
        assert not cache.guard.measurements
        assert cache.guard.config["protocol_sha256"] == ledger.digest(cohort._cache_protocol())
    assert previous.path.read_bytes() == original
    current.mkdir()
    assert _seed_physics_cache(private, current)
    journal = current/"v5_physics_cache.jsonl"
    raw = journal.read_bytes()
    journal.write_bytes(raw.replace(b'"seq":0', b'"seq":2', 1))
    assert journal.read_bytes() != raw
    with pytest.raises(ledger.LedgerError):
        with cohort.PhysicsCache(current):
            pytest.fail("Damaged external cache accepted")


def test_evolution_protocol_tracks_content_but_not_crlf(tmp_path, monkeypatch):
    engine = tmp_path/"engine"
    package = engine/"deep_span"/"v5_unified"
    package.mkdir(parents=True)
    monkeypatch.setattr(cohort, "__file__", str(package/"cohort15.py"))
    monkeypatch.setattr(runner, "__file__", str(package/"run_v5_evolution.py"))
    monkeypatch.setattr(ledger, "__file__", str(package.parent/"l4_benchmark"/"llm_budget_guard.py"))
    paths = (package/"dual_loop.py", package.parent/"mfg"/"stock.py",
             engine/"section_geometry_parser.py", engine/"normative_hierarchy.py")
    for path in paths:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"first \r\nsecond\r\n")
    original = runner._protocol((), ())
    for path in paths:
        path.write_bytes(b"first \nsecond\n")
    assert runner._protocol((), ()) == original
    paths[0].write_bytes(b"first \nsecond")
    changed = runner._protocol((), ())
    assert changed["module_sha256"] != original["module_sha256"]
    assert changed["evaluator"] == original["evaluator"]
    paths[1].write_bytes(b"first\nsecond\n")
    assert runner._protocol((), ())["evaluator"] != original["evaluator"]


@pytest.fixture(scope="module")
def surveys():
    return cohort.cohort()


@pytest.fixture(scope="module")
def evidence(folder, surveys):
    dev, test = surveys
    with cohort.PhysicsCache(folder, workers=2) as cache:
        receipts = cohort.qualification(cache, test[:4])
        pairs = cohort.development_pairs(cache, dev)
        cases = []
        for c in (test[0], test[2], test[3]):
            item = cohort._compiled(c, cohort._qualification_edits(c))
            before, after = cache.measure_many(((c, c.spec), (c, item.graph)))
            cases.append((c, item, before, after))
    return receipts, pairs, cases


def _events(file):
    previous, rows = ledger.ZERO, []
    for i, line in enumerate(file.read_bytes().splitlines()):
        event = json.loads(line)
        assert ledger.checked_json(event).encode() == line
        assert event["seq"] == i and event["previous"] == previous
        assert event["engineering_release"] is False
        previous = ledger.digest({k: v for k, v in event.items() if k != "sha256"})
        assert previous == event["sha256"]
        rows.append(event)
    head = json.loads(file.with_suffix(".head").read_bytes())
    assert (head["lines"], head["sha256"]) == (len(rows), previous)
    return rows


def test_complete_cohort_and_no_leakage(surveys):
    dev, test = surveys
    assert tuple(c.spec.name for c in dev) == tuple(f"V5-DEV{i:02}" for i in range(1, 5))
    assert tuple(c.spec.name for c in test) == tuple(f"V5-B{i:02}" for i in range(1, 16))
    assert {c.mesh["stratum"] for c in test} == set(cohort.STRATA)
    assert {len(c.spec.rails.positions) for c in test} == {2, 3, 4}
    assert (min(c.envelope.span_m for c in test), max(c.envelope.span_m for c in test)) == (24., 46.5)
    assert sum(bool(c.obstacles) for c in test) >= 4
    for key in (lambda c: c.spec.name, lambda c: c.spec.bridge.span, lambda c: c.envelope.envelope_sha256,
                lambda c: cohort.surveys.geometry_id(c.envelope)):
        assert len({key(c) for c in (*dev, *test)}) == 19
    for c in (*dev, *test):
        assert c.engineering_release is c.envelope.engineering_release is False
        assert c.spec.interface_lock and c.spec.framing_mode == "uniform"
        assert c.spec.web_topology == ("warren",)*3
        assert c.spec.rails.positions == c.envelope.rail_seats_mm
        assert all(isinstance(o, loop.ObstacleBox3D) for o in c.obstacles)
    with pytest.raises(PrefixLeakageError):
        cohort.assert_disjoint(dev, [*test, replace(test[0], envelope=dev[0].envelope)])
    with pytest.raises(PrefixLeakageError):
        cohort.assert_disjoint(dev, [replace(test[0], spec=replace(test[0].spec, name=dev[0].spec.name))])


def test_fast_survey_matches_stock_and_compiler_selection(surveys):
    c = surveys[1][3]
    assert vars(c) == vars(cohort.surveys.survey(cohort.TEST[3]))
    assert loop.GRAMMAR_SOURCE == "v5_unified.grammar"
    assert loop.grammar.__name__.endswith(".v5_unified.grammar")
    assert loop.obstacle_reconfig.__name__.endswith(".v5_unified.obstacle_reconfig")
    assert loop.compile_edit_program is loop.grammar.compile_edit_program
    assert loop.evaluate_3d_obstacles is loop.obstacle_reconfig.evaluate_3d_obstacles
    assert loop.synthesize_obstacle_avoidance_ops is loop.obstacle_reconfig.synthesize_obstacle_avoidance_ops
    assert loop.__package__ + "._track2_fallback" not in sys.modules
    assert len(set(loop.grammar.ALL_27_WEB_TOPOLOGIES)) == 27


def test_unified_stock_roundtrip_and_locked_evolution_fields(surveys):
    g = surveys[1][0].spec
    catalog = loop.grammar.SURVEY_CATALOG
    assert set(catalog) == set(loop.PRIMITIVE_CATALOG)
    for layer, fields in catalog.items():
        for field, values in fields.items():
            for value in values:
                op = loop.GraphEditOp(layer, field, value)
                program = loop.GraphEditProgram((op,))
                assert loop.parse_edit_program(json.loads(ledger.checked_json(asdict(program)))) == program
    for layer, fields in loop.PRIMITIVE_CATALOG.items():
        for field, values in fields.items():
            assert set(values) <= set(catalog[layer][field])
            assert loop.primitive(field, values[0]).layer == layer
            loop.graph_value(g, field)
    for op in (loop.GraphEditOp("obstacle_clearance", "arm_extension_mm", 150),
               loop.GraphEditOp("obstacle_clearance", "tower_raise_mm", 120),
               loop.GraphEditOp("section_material", "root", (100, 80, 4))):
        result, reason = loop.compile_and_screen(g, loop.GraphEditProgram((op,)))
        assert result is None and reason == "outside_locked_survey_catalog"
    # The flattened primitive belongs to the nested portal. A measured
    # leave-one-out comparison must restore only its width.
    width = next(w for w in catalog["support_path"]["portal_width"] if w != g.portal.width)
    edited = replace(g, portal=replace(g.portal, width=width))
    op = loop.primitive("portal_width", width)
    assert loop.graph_value(edited, op.field) == width
    assert loop._measured_counterfactuals(g, edited, [op], [(g, "prior")]) == {"portal_width": "prior"}


def test_real_gates_and_compositional_repairs(evidence):
    receipts, _, cases = evidence
    assert len(receipts) == 4 and all(r["witness_hard_gates_passed"] for r in receipts)
    seen = set()
    for c, item, before, after in cases:
        assert not before["hard_gates_passed"] and after["hard_gates_passed"]
        assert 2 <= len(item.applied_ops) <= 8 and item.cad_preflight_ok
        assert item.graph.bridge == c.spec.bridge and item.graph.rails.positions == c.spec.rails.positions
        assert loop.norm_screen(item.graph)["packs"] == 18
        for row in (before, after):
            validate_measurement(row)
            assert row["states"] == len(row["kg_by_state"]) == 216
            assert row["clearance_states"] == 217 and row["kg_method"] == "full_dof_signed_kg"
            assert row["lambda_cr"] == min(row["kg_by_state"].values())
            assert row["engineering_release"] is False and row["physics_sha256"] not in seen
            seen.add(row["physics_sha256"])
            for axis in "ZY":
                assert row["peak_2pct"][axis]["acc"] == row["acc_"+axis.lower()]
        assert loop.metrics(c, item.graph, after)["hard_gates_passed"]
    assert {"FRF_Z", "FRF_Y", "strength", "arm", "rail", "seat", "walking_floor"} <= set(cases[1][2]["failures"])


def test_all_fifteen_qualify_and_all_five_ducts_hit_real_stock(folder, surveys):
    dev, test = surveys
    with cohort.PhysicsCache(folder, workers=2) as cache:
        receipts = cohort.qualification(cache, test)
        assert tuple(r["bridge_id"] for r in receipts) == cohort.TEST_IDS
        for receipt in receipts:
            assert receipt["initial_failures"] and not receipt["hard_gates_passed"]
            assert receipt["witness_hard_gates_passed"] and 2 <= receipt["witness_ops"] <= 8
            assert receipt["states"] == 216 and receipt["clearance_states"] == 217
            assert receipt["grammar"] == "grammar" and receipt["engineering_release"] is False
            if receipt["obstacles_3d"]:
                assert "obstacle_clash" in receipt["initial_failures"]
                assert receipt["baseline_obstacle_margin_mm"] < 0 <= receipt["witness_obstacle_margin_mm"]
    ducts = [q for q in (*dev, *test) if q.mesh["stratum"] == "obstacle_duct"]
    assert [q.spec.name for q in ducts] == ["V5-DEV04", "V5-B04", "V5-B07", "V5-B12", "V5-B15"]
    for q in ducts:
        initial = loop.evaluate_3d_obstacles(q.spec, q.obstacles)
        contact, = initial["per_obstacle"]
        assert not initial["all_clear"] and not contact["passed"]
        assert contact["intersects"] and contact["nearest_part_kind"] == "tower post"
        ops = loop.synthesize_obstacle_avoidance_ops(q.spec, q.obstacles)
        assert ops
        repaired = loop.preflight(q.spec, loop.GraphEditProgram(tuple(ops)), q.obstacles)
        assert repaired and repaired.cad_preflight_ok and repaired.graph.interface_lock
        assert cohort._bound(q, repaired.graph).obstacles == q.obstacles
        after = loop.evaluate_3d_obstacles(repaired.graph, q.obstacles)
        assert after == repaired.obstacle_audit and after["all_clear"]
        assert all(a["passed"] and a["clearance_mm"] >= b.clearance_margin_mm
                   for a, b in zip(after["per_obstacle"], q.obstacles, strict=True))


def test_obstacle_is_additional_gate_and_uses_z(evidence):
    c, item, before, after = evidence[2][-1]
    a, b = loop.metrics(c, c.spec, before), loop.metrics(c, item.graph, after)
    assert a["obstacle_margin_mm"] < 0 < b["obstacle_margin_mm"]
    assert "obstacle_clash" in a["failures"] and "obstacle_clash" not in before["failures"]
    o = c.obstacles[0]
    assert loop.obstacle_check(c.spec, (replace(o, z_min_mm=6000, z_max_mm=6300),))["passed"]
    failed = loop.program(c.spec, {"leg": (120, 80, 8)}, "提高门架刚度")
    assert loop.preflight(c.spec, failed, c.obstacles) is None


def test_duct_against_fabricated_parts(evidence):
    """Check both verdicts independently against the actual V4 shop parts."""
    c, item, before, after = evidence[2][-1]
    o = c.obstacles[0]
    low, high = (o.x_min_mm, o.y_min_mm, o.z_min_mm), (o.x_max_mm, o.y_max_mm, o.z_max_mm)

    def clearance(part):
        lo, hi = _aabb_bounds(part)
        gaps = [max(lo[i]-high[i], low[i]-hi[i]) for i in range(3)]
        return math.hypot(*(max(g, 0) for g in gaps)) - o.clearance_margin_mm

    for graph, row in ((c.spec, before), (item.graph, after)):
        _, data = cohort.physics.compile_design(cohort._bound(c, graph), ())
        assert data[4] == row["physics_sha256"]
        closest = min(data[1]["parts"], key=clearance)
        actual = clearance(closest)
        audit = loop.obstacle_check(graph, c.obstacles)
        assert (actual >= 0) == audit["passed"] == (graph == item.graph)
        if graph == c.spec:
            assert actual < 0 and closest["kind"] == "tower post"
        else:
            assert actual > 0


def test_cache_two_workers_dedup_replay_and_seals(folder, evidence):
    c, item, before, after = evidence[2][0]
    file = folder/"v5_physics_cache.jsonl"
    prefix = file.read_bytes()
    with cohort.PhysicsCache(folder, workers=2) as book:
        batch = book.measure_many([(c, c.spec), (c, item.graph), (c, c.spec)])
        assert batch == [before, after, before]
        assert book.hits == 3 and book.computed == 0 and book.pool is None
        batch[0]["ratios"].clear()
        assert book.read(c, c.spec)["ratios"] == before["ratios"]
        with pytest.raises(ValueError):
            book.read(c, replace(c.spec, operating_load_kn=15.5))
    assert prefix == file.read_bytes()
    with pytest.raises(ValueError):
        cohort.verify(c, c.spec, after)
    with pytest.raises(ValueError):
        cohort.verify(c, c.spec, dict(before, states=215))
    with pytest.raises(ValueError):
        cohort.verify(c, c.spec, dict(before, observation=after["observation"]))
    with pytest.raises(ValueError):
        cohort.verify(c, c.spec, dict(before, hard_gates_passed=True))
    timing_change = dict(before, measurement_seconds=1234., stage_seconds={})
    assert cohort.numerical_sha256(timing_change) == cohort.numerical_sha256(before)
    assert cohort.numerical_sha256(after) != cohort.numerical_sha256(before)


def test_automatic_switch_and_vectorized_screen(folder, evidence):
    _, pairs, cases = evidence
    c, item, before, after = cases[0]
    _, gps = runner._seed(pairs)
    controller = loop.UncertaintyDualLoopController(gp=gps[runner.NO_MEMORY])
    a, b = loop.metrics(c, c.spec, before), loop.metrics(c, item.graph, after)
    controller.observe(c.spec, a)
    decisions = []
    def outer():
        decisions.append("outer")
        return None
    assert controller.propose(c.spec, a, outer)[1]["loop_mode"] == loop.OUTER_LOOP_LLM_CAUSAL
    assert "unanchored_topology" in controller.switch(item.graph, b)["switch_reason"]
    untrained = loop.UncertaintyDualLoopController()
    assert untrained.local_champion(item.graph)[0] is None
    assert not loop._weld_compatible(replace(item.graph, leg=(160, 80, 12)))
    controller.observe(item.graph, b, item.applied_ops)
    times, previews = [], []
    for _ in range(3):
        proposal, choice = controller.propose(item.graph, b, outer)
        assert choice["loop_mode"] == loop.INNER_LOOP_PIGP_LOCAL
        assert choice["p_safe"] >= 1-controller.alpha and choice["sigma"] <= controller.tau_sigma
        assert choice["ood_distance"] <= controller.tau_ood
        screen = choice["screen"]
        assert 30 <= screen["neighbors"] <= 60 and screen["eligible"] > 0
        assert screen["champion"]["p_safe"] >= 1-controller.alpha
        assert screen["champion_transfer_ratio"] <= 1
        assert screen["probability_rejections"] <= screen["neighbors"]-screen["eligible"]
        assert proposal is not None and all(op.field in (*loop.SECTIONS, *loop.GRADES) for op in proposal.ops)
        assert screen["pred_utility"] < screen["current_utility"] - screen["min_improvement_eps"]
        previews.append(proposal)
        times.append(screen["screen_ms"])
    assert sorted(times)[1] < 50
    assert previews[0] == previews[1] == previews[2]
    committed, _ = controller.propose(item.graph, b, outer, reserve=True)
    assert committed == previews[0]
    next_candidate, _ = controller.propose(item.graph, b, outer)
    assert next_candidate != committed
    assert decisions == ["outer"] and controller.gp.observation_count == 10
    # The second mode moves closer to the lower edge of the excitation
    # band. Even the same anchored topology must return to outer diagnosis.
    proposal = loop.program(item.graph, {"root": (160, 80, 10)}, "验证根部截面对行走向响应的影响")
    changed = loop.preflight(item.graph, proposal)
    with cohort.PhysicsCache(folder, workers=2) as cache:
        later = loop.metrics(c, changed.graph, cache.read(c, changed.graph))
    assert b["acc_z"] < 6 < later["acc_z"] and "FRF_Z" in later["failures"]
    assert b["peak_2pct"]["Z"]["hz"] < later["peak_2pct"]["Z"]["hz"] < 1.35
    controller.observe(changed.graph, later, changed.applied_ops)
    next_op, back = controller.propose(changed.graph, later, outer)
    assert next_op is None and decisions == ["outer", "outer"]
    assert back["loop_mode"] == loop.OUTER_LOOP_LLM_CAUSAL and back["topology_anchored"]
    assert "hard_gate_failure" in back["switch_reason"] and controller.gp.observation_count == 11
    gp = loop.PhysicsInformedGP()
    gp.observe(c.spec, a)
    distant = gp.predict(cases[1][1].graph)
    assert distant.ood_mahalanobis > controller.tau_ood and distant.sigma > controller.tau_sigma
    # An isolated feasible point is not its own evidence of being in domain.
    isolated = loop.UncertaintyDualLoopController()
    isolated.observe(item.graph, b)
    decision = isolated.switch(item.graph, b)
    assert decision["topology_anchored"] and "outside_domain" in decision["switch_reason"]
    assert decision["loop_mode"] == loop.OUTER_LOOP_LLM_CAUSAL
    with pytest.raises(ValueError):
        isolated.switch(item.graph, a)


def test_local_truss_transfer_uses_actual_utilization(evidence):
    c, item, _, raw = evidence[2][1]
    graph = item.graph
    row = loop.metrics(c, graph, raw)
    ratios = row["ratios"]
    nominal = max(ratios[k] for k in ("stress", "strength", "arm", "bay", "buckling"))
    assert loop._transfer_utilization(graph, graph, row) == nominal <= 1.
    light = replace(graph, root=c.spec.root)

    def section(rect):
        h, b, t = rect
        return (h*b - (h-2*t)*(b-2*t), b*h**3 - (b-2*t)*(h-2*t)**3,
                h*b**3 - (h-2*t)*(b-2*t)**3)

    area, major, minor = (a/b for a, b in zip(section(graph.root), section(light.root), strict=True))
    expected = max(area*max(ratios[k] for k in ("stress", "strength", "arm", "bay")),
                   max(major, minor)*ratios["buckling"])
    assert loop._transfer_utilization(graph, light, row) == pytest.approx(expected)
    assert expected > 1


def test_online_effects_prefix_and_placebo(evidence):
    _, pairs, cases = evidence
    engine = OnlineCausalEvolutionEngine()
    assert engine.active_causal_edges == 0
    for g, a, cand, b, ops in pairs:
        update = engine.update(a, b, ops)
        assert len(ops) == 1 and update["atomic_attributions"][0]["method"] == "measured_single"
        assert update["atomic_attributions"][0]["delta"] == update["delta"]
        for key, field in CHANNELS.items():
            assert update["delta"][key] == pytest.approx((b[field] or 0) - (a[field] or 0))
    assert engine.active_causal_edges > 0 and engine.anti_pattern_count > 0
    assert all(e["support"] >= e["positive_support"] and 0 < e["confidence"] < 1 for e in engine.edges.values())
    original, shuffled = engine.view(), engine.shuffled_view(231)
    assert shuffled == engine.shuffled_view(231)
    assert shuffled.cards != original.cards
    assert shuffled.card_count == original.card_count
    assert (shuffled.tokens, shuffled.byte_count) == (original.tokens, original.byte_count)
    assert [v["condition"] for v in shuffled.cards] == [v["condition"] for v in original.cards]
    for host, donor in enumerate(shuffled.permutation):
        assert original.cards[host]["condition"]["use"] == original.cards[donor]["condition"]["use"]
        if original.cards[host]["condition"]["use"] == "consider":
            assert original.cards[host]["condition"]["failure"] != original.cards[donor]["condition"]["failure"]
    for mode in ("walking_floor", "FRF_Z", "rail", "strength"):
        deck = engine.view([mode])
        control = deck.shuffled_view(103)
        labels = [card["condition"]["failure"] for card in deck.cards]
        assert (deck.tokens, deck.card_count) == (control.tokens, control.card_count)
        for i, donor in enumerate(control.permutation):
            if deck.cards[i]["condition"]["use"] == "consider":
                assert labels[i] != labels[donor]
    with pytest.raises(ValueError):
        engine.view(limit=-1)
    def bag(deck):
        return Counter(ledger.digest(x["intervention"]) for x in deck.cards)
    assert bag(original) == bag(shuffled)
    c, item, before, after = cases[0]
    a, b = loop.metrics(c, c.spec, before), loop.metrics(c, item.graph, after)
    old = engine.export()
    event = engine.update(a, b, item.applied_ops)
    assert engine.export()["sha256"] != old["sha256"] and old["source_ids"] == list(cohort.DEV_IDS)
    for key, change in event["delta"].items():
        assert sum(x["delta"][key] for x in event["atomic_attributions"]) == pytest.approx(change)
        for part in event["atomic_attributions"]:
            assert part["without_op"][key]+part["delta"][key] == pytest.approx(b[CHANNELS[key]] or 0)
    assert all(x["method"] == "conditional_additive_estimate" for x in event["atomic_attributions"])
    with pytest.raises(ValueError):
        engine.update(a, b, item.applied_ops)
    c, item, before, after = cases[1]
    with pytest.raises(ValueError):
        engine.update(loop.metrics(c, c.spec, before), loop.metrics(c, item.graph, after), item.applied_ops)


def test_cards_report_measured_effects_and_regressions_without_field_bans(evidence):
    _, pairs, cases = evidence
    engine, _ = runner._seed(pairs)
    # The spring improves the failing reactions but introduces other failures.
    _, a, _, b, ops = pairs[2]
    assert "rail" in a["failures"] and b["rail_kn"] > a["rail_kn"]
    adverse = [w for w in engine.anti_patterns if w["bridge_id"] == a["bridge_id"]]
    assert adverse and not any(w["failure"] in ("rail", "seat") for w in adverse)
    assert set(b["failures"]) - set(a["failures"]) <= {w["failure"] for w in adverse}
    for warning in adverse:
        assert warning["ops"] == [dict(layer=o.layer, field=o.field, value=o.value) for o in ops]
        assert warning["before_failures"] == sorted(a["failures"])
    deck = engine.view(["walking_floor"])
    positive = [c for c in deck.cards if c["condition"]["use"] == "consider"]
    assert positive
    for card in positive:
        condition, intervention = card["condition"], card["intervention"]
        assert 0 < condition["confidence"] < 1 and condition["direct"] > 0
        assert intervention["method"] == "measured_single"
        op = intervention["op"]
        transition = next(x for x in engine.transitions if x["atomic_attributions"][0]["op"] == op)
        for channel in ("stress", "FRF_Z", "FRF_Y", "f_walk", "lambda_cr", "mass_kg"):
            assert intervention["delta"][channel] == pytest.approx(transition["delta"][channel], abs=5.e-7)
    c, item, before, after = cases[0]
    baseline = loop.metrics(c, c.spec, before)
    prompt = loop.prompt_for(c, c.spec, baseline, [], deck=deck)
    placebo = loop.prompt_for(c, c.spec, baseline, [], deck=deck.shuffled_view(runner.SEED+1))
    assert ledger.count_tokens(ledger.checked_json(prompt)) == ledger.count_tokens(ledger.checked_json(placebo))
    assert "witness" not in ledger.checked_json(prompt) and "qualification" not in ledger.checked_json(prompt)
    assert prompt["memory"] == deck.cards and "measured_joint" in prompt["memory_guide"]
    with pytest.raises(ValueError):
        replace(deck, engineering_release=True)
    # Both historical interventions raised f_walk. Only one supplied enough
    # improvement for this deficit. No additional section is warranted.
    assert list(runner._memory_suggestions(prompt, {})) == [("portal_stays", "transverse_x")]
    assert not engine.transitions[0]["boundaries"] and not engine.transitions[1]["boundaries"]
    assert not any(w["bridge_id"] in cohort.DEV_IDS[:2] for w in engine.anti_patterns)
    # A combination's changes cannot be advertised as isolated measurements.
    joint = OnlineCausalEvolutionEngine()
    event = joint.update(baseline, loop.metrics(c, item.graph, after), item.applied_ops)
    cards = joint.view().cards
    assert cards
    for card in cards:
        intervention = card["intervention"]
        assert intervention["method"] == "measured_joint" and "estimated_delta" in intervention
        assert intervention["delta"]["mass_kg"] == pytest.approx(event["delta"]["mass_kg"], abs=5.e-7)


def test_matched_prompt_allowance_covers_five_slots_without_future_data(surveys, evidence):
    engine, _ = runner._seed(evidence[1])
    c, _, before, _ = evidence[2][-1]
    baseline = loop.metrics(c, c.spec, before)
    deck = engine.view(baseline["failures"])
    # Exercise a long rejected-history payload without creating a measurement.
    moves = {k: max(v, key=lambda option: ledger.count_tokens(ledger.checked_json(option)))
             for fields in loop.PRIMITIVE_CATALOG.values() for k, v in fields.items()}
    changes = dict(sorted(moves.items(), key=lambda item: -ledger.count_tokens(ledger.checked_json(item)))[:8])
    history = [dict(slot=1, failures=baseline["failures"], changes={}, mass_kg=baseline["mass_kg"])]
    history.extend(dict(slot=i, status="preflight_rejection", stage="physical geometry", changes=changes)
                   for i in range(2, 6))
    a = loop.prompt_for(c, c.spec, baseline, history, deck=deck)
    b = loop.prompt_for(c, c.spec, baseline, history[:1], deck=deck.shuffled_view(runner.SEED))
    assert ledger.count_tokens(ledger.checked_json(a)) == ledger.count_tokens(ledger.checked_json(b))
    for prompt in (a, b):
        text = ledger.checked_json(prompt)
        assert not any(q.spec.name in text for q in surveys[1] if q != c)
        assert not any(key in text for key in ("witness", "qualification", "physics_cache"))
        assert not find_vendor_markers(text) and prompt["engineering_release"] is False


def test_placebo_rebuild_with_mixed_json_and_native_section_values():
    labels = ("arm", "FRF_Y", "FRF_Y", "arm", "FRF_Y", "arm")
    repairs = (("root", (160, 80, 10)), ("root", [160, 80, 10]), ("outer", [120, 80, 6]),
               ("outer", [120, 80, 6]), ("mid", [120, 80, 6]), ("mid", [120, 80, 6]))
    cards = tuple(dict(condition=dict(use="consider", failure=label),
                       intervention=dict(op=dict(field=field, layer="section", value=value)))
                  for label, (field, value) in zip(labels, repairs, strict=True))
    native = CardDeck(cards, tuple(range(len(cards))))
    wire = CardDeck(tuple(json.loads(ledger.checked_json(cards))), native.permutation)
    for seed in range(runner.SEED, runner.SEED+16):
        a, b = native.shuffled_view(seed), wire.shuffled_view(seed)
        assert a.permutation == b.permutation and ledger.digest(a.cards) == ledger.digest(b.cards)
        for i, j in enumerate(a.permutation):
            assert labels[i] != labels[j] and repairs[i][0] != repairs[j][0]


def test_measured_leave_one_out_and_anti_pattern_boundary(folder, evidence):
    _, _, cases = evidence
    c, item, before, after = cases[0]
    edits = cohort._qualification_edits(c)
    del edits["root"]
    comparison = cohort._compiled(c, edits)
    a, b = loop.metrics(c, c.spec, before), loop.metrics(c, item.graph, after)
    c3, _, raw3, _ = cases[1]
    base3 = loop.metrics(c3, c3.spec, raw3)
    candidate, moves = runner._Trial(runner.NSGA, c3, base3, None).propose(2)
    with cohort.PhysicsCache(folder, workers=2) as cache:
        without, heavy = cache.measure_many([(c, comparison.graph), (c3, candidate)])
    ref = loop.metrics(c, comparison.graph, without)
    memory = OnlineCausalEvolutionEngine()
    controller = loop.UncertaintyDualLoopController(memory=memory)
    controller.observe(c.spec, a)
    controller.observe(comparison.graph, ref, comparison.applied_ops)
    change = controller.observe(item.graph, b, item.applied_ops, parent=(c.spec, a))
    measured = [p for p in change["atomic_attributions"] if p["method"] == "measured_leave_one_out"]
    assert len(measured) == 1 and measured[0]["op"]["field"] == "root"
    effect = measured[0]
    assert effect["reference_sha256"] == ref["physics_sha256"]
    assert effect["delta"]["mass_kg"] == b["mass_kg"] - ref["mass_kg"]
    assert effect["without_op"]["FRF_Z"] == ref["acc_z"]
    for field, delta in effect["delta"].items():
        assert delta == pytest.approx((b[CHANNELS[field]] or 0)-(ref[CHANNELS[field]] or 0))
    for idx in (1, 2):
        memory.snapshot(idx, steps_to_feasible=2 if idx == 1 else None,
                        best_feasible_mass_kg=min(ref["mass_kg"], b["mass_kg"]) if idx == 1 else None,
                        inner_loop_triggers=0, outer_loop_triggers=2 if idx == 1 else 0)
    adverse = loop.metrics(c3, candidate, heavy)
    event = memory.update(base3, adverse, moves)
    unresolved = set(base3["failures"]).intersection(adverse["failures"])
    assert event["delta"]["mass_kg"] > 2500 and unresolved
    # Residual failures and added material do not identify an adverse effect.
    assert {p["failure"] for p in event["boundaries"]} == set(adverse["failures"]) - set(base3["failures"])
    assert all(p["warnings"] == ["secondary_failure"] for p in event["boundaries"])


def test_invalid_outputs_get_no_repair_credit(monkeypatch, tmp_path, evidence):
    c, _, before, _ = evidence[2][0]
    baseline = loop.metrics(c, c.spec, before)
    monkeypatch.setattr(runner, "mock_proposal", lambda p: {"rationale": "无有效操作", "ops": []})
    with ledger.BudgetGuard(tmp_path, max_api_calls=12, model="offline", mock_llm=True) as guard:
        for arm in (runner.FREE, runner.NO_MEMORY):
            gp = loop.PhysicsInformedGP() if arm != runner.FREE else None
            trial = runner._Trial(arm, c, baseline, guard, gp=gp)
            for slot in range(2, 7):
                assert trial.propose(slot) is None
            with pytest.raises(ValueError):
                trial.propose(7)
            result = trial.result()
            assert result["evaluated_designs"] == 1 and result["selected_mass_kg"] is None
            assert result["first_feasible_score"] == 7 and not result["feasible"]
            assert result["invalid_actions"] == runner.CALL_CAP[arm]
            assert all(step["metrics_after"] is None for step in result["trace"][1:])
        assert guard.summary()["http_attempts"] == 0


def test_inactive_member_charged_without_solver_or_fallback(monkeypatch, tmp_path, evidence):
    c, _, before, _ = evidence[2][0]
    baseline = loop.metrics(c, c.spec, before)
    assert c.spec.portal_stays == "none"
    inactive = dict(stay_section=(40, 40, 4))
    changed = replace(c.spec, **inactive)
    _, physical = cohort.physics.compile_design(cohort._bound(c, changed), ())
    assert physical[4] == before["physics_sha256"]
    assert loop.graph_sha256(changed) != loop.graph_sha256(c.spec)
    why = "减小未安装的撑杆截面"

    def propose(p):
        if "primitives" in p:
            proposal = loop.program(c.spec, inactive, why)
            return json.loads(ledger.checked_json(asdict(proposal)))
        return {"changes": inactive, "rationale": why}

    monkeypatch.setattr(runner, "mock_proposal", propose)
    with ledger.BudgetGuard(tmp_path, max_api_calls=2, mock_llm=True) as guard:
        for arm in (runner.FREE, runner.NO_MEMORY):
            gp = loop.PhysicsInformedGP() if arm == runner.NO_MEMORY else None
            trial = runner._Trial(arm, c, baseline, guard, gp=gp)
            assert trial.propose(2) is None
            assert trial.trace[-1]["status"] in ("inactive_or_alias", "preflight_rejection", "invalid_action")
            assert not trial.trace[-1]["evaluated"] and len(trial.records) == 1
            assert trial.trace[-1]["metrics_after"] is None and trial.calls == 1
            if gp:
                assert gp.observation_count == 1
        assert guard.calls_used == 2 and not guard.measurements


@pytest.mark.parametrize("workers", [1, 2])
def test_alias_stops_before_solver_and_is_arm_local(tmp_path, evidence, workers):
    c, _, raw, _ = evidence[2][0]
    changed = replace(c.spec, stay_section=(40, 40, 4))
    trial = runner._Trial(runner.RULE, c, loop.metrics(c, c.spec, raw), None)
    excluded = {raw["physics_sha256"]}
    with cohort.PhysicsCache(tmp_path, workers=workers) as cache:
        # Empty journal. Only the V4 mesh compiler may run on an alias.
        rejected, = cache.measure_many([(c, changed)], exclude_physics=[excluded])
        assert isinstance(rejected, cohort.PhysicalAlias) and rejected.physics_sha256 in excluded
        assert cache.computed == 0 and not cache.guard.measurements and not cache.accessed
        trial.current = runner._event(2, runner.RULE, 1, trial.trace[0]["metrics_after"])
        trial.accept(changed, rejected, ())
        assert trial.trace[-1]["status"] == "physical_alias"
        assert trial.trace[-1]["metrics_after"] is None and not trial.trace[-1]["evaluated"]
        assert len(trial.records) == 1
        cache.guard.save_measurement(cohort.identity(c, c.spec), raw)
        one, two = cache.measure_many([(c, c.spec)]*2, exclude_physics=[excluded, set()])
        assert isinstance(one, cohort.PhysicalAlias) and two == raw
        assert cache.computed == 0 and len(cache.accessed) == 1
        with pytest.raises(ValueError):
            cache.measure_many([(c, c.spec)], exclude_physics=[])


def test_cli_requires_explicit_mode_and_cap(tmp_path):
    with pytest.raises(SystemExit):
        runner.main(["--output-dir", str(tmp_path)])
    with pytest.raises(SystemExit):
        runner.main(["--output-dir", str(tmp_path), "--mock-llm", "--live-llm"])
    for cap in (-1, 481, True):
        with pytest.raises(ValueError):
            runner.run(tmp_path, max_api_calls=cap)
    assert runner.MAX_CALLS <= 300 < runner.V5_API_HARD_CAP == 480
    assert not list(tmp_path.iterdir())


def test_budget_reservation_and_modified_ledger_fail_closed(tmp_path):
    def interrupt(_):
        raise KeyboardInterrupt

    args = dict(system="offline", prompt={"slot": 2}, mock=interrupt, normalize=lambda value: value)
    with pytest.raises(KeyboardInterrupt):
        with ledger.BudgetGuard(tmp_path, max_api_calls=1, mock_llm=True, study="v5_guard") as guard:
            guard.call(runner.ONLINE, "V5-B01", 1, **args)
    with ledger.BudgetGuard(tmp_path, max_api_calls=1, mock_llm=True, study="v5_guard") as guard:
        assert guard.call(runner.ONLINE, "V5-B01", 1, **args) is None
        assert guard.summary()["statuses"] == {"interrupted": 1}
        with pytest.raises(ledger.BudgetExhaustedError):
            guard.call(runner.ONLINE, "V5-B01", 2, **args)
        file = guard.path
    assert [r["event"] for r in _events(file)] == ["protocol", "reserve", "response"]
    file.write_bytes(file.read_bytes().replace(b'"turn":1', b'"turn":2', 1))
    with pytest.raises(ledger.LedgerError):
        with ledger.BudgetGuard(tmp_path, max_api_calls=1, mock_llm=True, study="v5_guard"):
            pytest.fail("Tampered chain accepted")


def test_registered_exact_statistics_no_pseudoreplication():
    # Analytical endpoint vectors only. No mock row can enter the solver cache.
    bound = 2/2**15
    assert runner.mcnemar([(True, False)]*15)["p_value"] == bound
    assert runner.mcnemar([(True, True)]*15)["p_value"] == 1.
    assert runner.signed_rank([1]*15) == bound
    assert runner.signed_rank([0, 0, 1, 1, 1]) == .25
    assert runner.signed_rank([0, -2, 2, 0]) == 1.
    assert runner.holm_bonferroni([.02, .002, .3]) == pytest.approx([.04, .006, .3])
    assert runner.registration()["min_exact_two_sided_p"] == bound
    assert runner.registration()["holm_first_threshold"] == pytest.approx(.05/3)
    rows = []
    for arm in runner.ARMS:
        for bid in cohort.TEST_IDS:
            success = arm != runner.FREE
            rows.append(dict(arm=arm, case_id=bid, eval_budget=6, slots_used=6, feasible=success,
                             first_feasible_score=2 if arm == runner.ONLINE else 3 if success else 7,
                             best_feasible_mass_kg=(100 if arm == runner.ONLINE else 130) if success else None))
    assert runner.contrasts(rows[:-1]) == []
    with pytest.raises(ValueError):
        runner.contrasts([*rows, rows[0]])
    with pytest.raises(ValueError):
        runner.contrasts([*rows[:-1], dict(rows[-1], eval_budget=5)])
    contrasts = runner.contrasts(rows)
    assert len(contrasts) == 5
    assert [c["primary"]["holm_p"] for c in contrasts[:3]] == [3*bound]*3
    assert contrasts[0]["metrics"]["best_feasible_mass_kg"]["n_pairs"] == 0
    assert contrasts[1]["metrics"]["best_feasible_mass_kg"]["bootstrap_95"] == [-30., -30.]
    assert runner.learning_test(rows)["first_score"]["p_two_sided"] == 1
    assert runner._early_late([7]*5+[4]*5+[2]*5)["p_two_sided"] == pytest.approx(2/252)


def test_freeform_and_grammar_have_distinct_validation(surveys):
    c = surveys[1][0]
    value = dict(changes={"root": [139.5, 80, 5.2]}, rationale="调整根部抗弯刚度")
    assert runner.normalize_freeform(value) == value
    # Freeform transport accepts continuous dimensions. The immutable V4
    # constructor still rejects unavailable steel without rounding it to stock.
    with pytest.raises(ValueError, match="catalog root_chord"):
        runner.freeform_graph(c.spec, value)
    direct = dict(value, changes={"kn_mm": 12.5, "root": [160, 80, 8]})
    graph = runner.freeform_graph(c.spec, runner.normalize_freeform(direct))
    assert graph.rails.kn_mm == 12.5 and graph.root == (160, 80, 8)
    assert runner.normalize_program(value) is None
    assert runner.normalize_freeform(dict(value, changes={"operating_load_kn": 10})) is None
    assert runner.normalize_freeform(dict(value, changes={"root": [120, 80, float("nan")]})) is None
    op = asdict(loop.primitive("root", (140, 80, 6)))
    assert runner.normalize_program({"ops": [op], "rationale": "提高根部刚度"})
    for ops in ([], [op]*2, [op]*9, [dict(op, field="bridge")]):
        assert runner.normalize_program({"ops": ops, "rationale": "测试"}) is None
    assert runner.normalize_program({"ops": [op], "rationale": ""}) is None
    assert runner.normalize_program({"ops": [op], "rationale": "测试", "engineering_release": 1}) is None


def test_v51_engineering_prose_roundtrip_and_bounds():
    punctuation = """ ,:：;；!！?？[]()（）{}→←−~±'"“”‘’.，。、/+%×·=<>≥≤Δαμσλ°-_⁻²"""
    message = "截面 [50,80,4]：\r\nΔσ→−2.5 MPa\n复核" + punctuation
    clean = message.replace("\r\n", " ").replace("\n", " ")
    op = dict(layer="section_material", field="web", value=[50, 80, 4])
    for release in ({}, {"engineering_release": False}):
        free = dict(changes={"kn_mm": 12.75, "root": [139.5, 80, 5.2]}, rationale=message, **release)
        assert runner.normalize_freeform(free) == dict(free, rationale=clean)
        for reason in ({}, {"reason": ""}, {"reason": message}):
            raw = dict(ops=[dict(op, **reason)], rationale=message, **release)
            result = runner.normalize_program(raw)
            assert result["rationale"] == clean and result["engineering_release"] is False
            assert result["ops"][0]["reason"] == (clean if reason.get("reason") else "")
            assert loop.parse_edit_program(json.loads(ledger.checked_json(result))) is not None
            assert raw["rationale"] == message and free["rationale"] == message
    assert runner._safe_text("力") and runner._safe_text("力" * 398 + "\r\n力")
    assert runner._safe_text("a" * 31)
    for text in ("", "  ", "力" * 401, "力\r学", "力\t学", "力\x00学", "a" * 32,
                 "项" + "1_-" * 11, "http://x", "HTTPS://x", "Sk-x", None, 7, False):
        assert not runner._safe_text(text)
        assert runner.normalize_freeform(dict(free, rationale=text)) is None
        assert runner.normalize_program(dict(raw, rationale=text)) is None
        if text != "":
            assert runner.normalize_program(dict(raw, ops=[dict(op, reason=text)])) is None


def test_v51_nonrelease_catalog_and_freeform_types():
    free = dict(changes={"kn_mm": 12.75}, rationale="独立提案")
    proposal = dict(ops=[dict(layer="support_path", field="kn_mm", value=10)], rationale="校验")
    for flag in (True, 0, 1, None, "false", [], {}):
        assert runner.normalize_program(dict(proposal, engineering_release=flag)) is None
        assert runner.normalize_freeform(dict(free, engineering_release=flag)) is None
    for field in ("score", "additional_ops"):
        assert runner.normalize_freeform(dict(free, **{field: 0})) is None
        assert runner.normalize_program(dict(proposal, **{field: 0})) is None
    for change in ({"root": [120, 80, 40]}, {"root": [True, 80, 4]}, {"root": [120, 80, 4, 0]},
                   {"kn_mm": False}, {"kn_mm": math.inf}, {"kn_mm": 10**400},
                   {"web_topology": ["warren"] * 4}, {"operating_load_kn": 0}, {}):
        assert runner.normalize_freeform(dict(free, changes=change)) is None
    for layer, field, value in (("section_material", "root", [160, 80, 6]),
                                ("obstacle_clearance", "tower_raise_mm", 120)):
        other = dict(proposal, ops=[dict(layer=layer, field=field, value=value)])
        assert loop.parse_edit_program(other, max_ops=8) is not None
        assert runner.normalize_program(other) is None
    for value in (False, 10.0, 12, "10"):
        assert runner.normalize_program(dict(proposal, ops=[dict(proposal["ops"][0], value=value)])) is None


def test_v51_same_neutral_format_example_for_all_arms(evidence):
    case, _, before, _ = evidence[2][-1]
    row = loop.metrics(case, case.spec, before)
    engine, _ = runner._seed(evidence[1])
    deck = engine.view(row["failures"])
    prompts = [loop.prompt_for(case, case.spec, row, [], deck=d)
               for d in (None, deck, deck.shuffled_view(runner.SEED))]
    blind = loop.prompt_for(case, case.spec, row, [], freeform=True)
    assert prompts[0]["response_schema"] == prompts[1]["response_schema"] == prompts[2]["response_schema"]
    assert "memory" not in prompts[0] and "primitives" not in blind and "memory" not in blind
    for p in [*prompts, blind]:
        example = p["response_schema"]["example"]
        assert len(example.splitlines()) == 1
        assert all(bid not in example for bid in (*cohort.TEST_IDS, *cohort.DEV_IDS))
        assert json.loads(example)["engineering_release"] is False
    free = runner.normalize_freeform(json.loads(blind["response_schema"]["example"]))
    program = runner.normalize_program(json.loads(prompts[0]["response_schema"]["example"]))
    op, = program["ops"]
    assert free["changes"] == {op["field"]: list(op["value"])}
    assert free["rationale"] == program["rationale"]


def test_four_layer_program_and_guarded_diagnosis(evidence):
    c, _, before, _ = evidence[2][-1]
    g = c.spec
    edits = dict(web_topology=("warren", "x_brace", "k_brace"), kn_mm=25,
                 root=(160, 80, 10), root_truss="Q460C")
    edits.update({op.field: op.value for op in loop.synthesize_obstacle_avoidance_ops(g, c.obstacles)})
    proposal = loop.program(g, edits, "避让障碍并改善支座反力和根部刚度")
    assert len({op.layer for op in proposal.ops}) == 4
    raw = json.loads(ledger.checked_json(asdict(proposal)))
    normalized = runner.normalize_program(raw)
    assert normalized is not None
    parsed = loop.parse_edit_program(json.loads(ledger.checked_json(normalized)))
    compiled = loop.preflight(g, parsed, c.obstacles)
    assert compiled and compiled.cad_preflight_ok and compiled.valid
    changed = compiled.graph
    assert all(loop.graph_value(changed, field) == value for field, value in edits.items())
    assert changed.joints == loop.dsl.schedule(changed) and loop.features(changed) != loop.features(g)
    assert g == c.spec and g.rails.kn_mm == 0 and dict(g.zones)["root_truss"] == "Q355B"
    with pytest.raises(ValueError):
        replace(proposal, engineering_release=None)
    row = loop.metrics(c, g, before)
    prompt = loop.prompt_for(c, g, row, [])
    blind = loop.prompt_for(c, g, row, [], freeform=True)
    assert prompt["diagnosis"] == blind["diagnosis"]
    assert len(prompt["primitives"]) == 4 and "primitives" not in blind and "memory" not in blind
    assert "obstacle_clash" in prompt["diagnosis"]["failures"]
    assert prompt["diagnosis"]["margins"]["obstacle_mm"] < 0
    assert prompt["diagnosis"]["flags"] == before["flags"]
    assert prompt["diagnosis"]["ratios"] == before["ratios"]
    assert prompt["diagnosis"]["margins"]["rail"] == before["rail_kn"]-6
    assert "witness" not in ledger.checked_json(prompt)


@pytest.fixture(scope="module")
def experiment(folder, evidence):
    options = dict(mock_llm=True, bridge_count=4, workers=2, model="offline")
    journal = folder/"v5_evolution.jsonl"
    interrupted = runner.run(folder, max_api_calls=2, **options)
    assert interrupted["status"] == "budget_exhausted" and interrupted["budget"]["calls_used"] == 2
    assert not interrupted["contrasts"] and interrupted["pending"]["case_id"] == "V5-B01"
    prefix = journal.read_bytes()
    full = runner.run(folder, **options)
    complete = journal.read_bytes()
    assert complete.startswith(prefix) and full["budget"]["calls_this_run"] == full["budget"]["calls_used"]-2
    physical_bytes = (folder/"v5_physics_cache.jsonl").read_bytes()
    replay = runner.run(folder, **options)
    assert replay["budget"]["calls_this_run"] == replay["physics"]["computed_this_run"] == 0
    assert replay["trials"] == full["trials"] and replay["learning_curve"] == full["learning_curve"]
    assert replay["budget"]["ledger_sha256"] == full["budget"]["ledger_sha256"]
    assert replay["physics"]["numerical_sha256"] == full["physics"]["numerical_sha256"]
    assert complete == journal.read_bytes() and physical_bytes == (folder/"v5_physics_cache.jsonl").read_bytes()
    return replay


def test_six_arms_four_bridges_replay(folder, experiment):
    r = experiment
    assert r["status"] == "complete" and len(r["trials"]) == 24
    assert r["budget"]["http_attempts"] == 0
    assert r["budget"]["physical_measurements"] == sum(t["evaluated_designs"] for t in r["trials"])
    assert r["attribution_counts"]["measured_single"] > 0
    assert r["attribution_counts"]["conditional_additive_estimate"] > 0
    assert r["budget"]["calls_used"] <= 4*sum(runner.CALL_CAP.values())
    assert r["contrasts"] == [] and r["early_late"] is None
    assert tuple(r["development_prior"]["source_ids"]) == cohort.DEV_IDS
    assert len(r["development_prior"]["transitions"]) == 4
    assert r["matched_prompts"] >= 4
    for name in cohort.TEST_IDS[:4]:
        trials = {t["arm"]: t for t in r["trials"] if t["case_id"] == name}
        assert set(trials) == set(runner.ARMS)
        assert len({t["trace"][0]["metrics_after"]["physics_sha256"] for t in trials.values()}) == 1
        assert runner.check_parity(trials[runner.ONLINE], trials[runner.SHUFFLED]) >= 1
        assert trials[runner.NO_MEMORY]["memory"] is None
        for arm, trial in trials.items():
            assert trial["eval_budget"] == trial["slots_used"] == 6
            assert [s["slot"] for s in trial["trace"]] == list(range(1, 7))
            assert trial["llm_calls"] <= runner.CALL_CAP[arm]
            evaluations = [s["metrics_after"] for s in trial["trace"] if s["evaluated"]]
            assert len({m["physics_sha256"] for m in evaluations}) == trial["evaluated_designs"] <= 6
            assert all(m["bridge_id"] == name and m["states"] == 216 for m in evaluations)
            if arm in runner.ARMS[3:]:
                assert trial["trace"][1]["loop_mode"] == loop.OUTER_LOOP_LLM_CAUSAL
                for step in trial["trace"][1:]:
                    assert step["switch_reason"] and step["metrics_before"]["bridge_id"] == name
                    if step["loop_mode"] == loop.INNER_LOOP_PIGP_LOCAL:
                        assert step["metrics_before"]["hard_gates_passed"]
                        assert "llm_turn" not in step and step["p_safe"] >= .95
                        assert 30 <= step["screen"]["neighbors"] <= 60
                        if step["evaluated"]:
                            assert step["screen"]["champion"]["p_safe"] >= .95
                            assert step["screen"]["champion_transfer_ratio"] <= 1
                    if not step["evaluated"]:
                        assert step["metrics_after"] is None and not step["applied_ops"]
                    elif arm == runner.ONLINE:
                        assert step["causal_update"]["after_sha256"] == step["metrics_after"]["physics_sha256"]
                assert trial["inner_loop_triggers"]+trial["outer_loop_triggers"] == 5
    assert sum(s["inner"] for s in r["summary"].values()) > 0
    assert sum(s["below_gate_submitted"] for s in r["summary"].values()) == 0
    assert all(s["local_candidates"] == 48*s["inner"] for s in r["summary"].values())
    assert r["learning_curve"][-1]["transitions"] == 4 + sum(
        t["evaluated_designs"]-1 for t in r["trials"] if t["arm"] == runner.ONLINE)
    events = _events(folder/"v5_evolution.jsonl")
    assert events[-1]["sha256"] == r["budget"]["ledger_sha256"]
    assert all(e["arm"] not in runner.ARMS[:2] for e in events if e["event"] == "reserve")


def _check_admissible_selection(trial):
    measured = [e for e in trial["trace"][1:] if e["evaluated"]]
    feasible = [e for e in measured if e["metrics_after"]["hard_floor_passed"]]
    assert trial["feasible"] is bool(feasible)
    if not feasible:
        assert trial["first_feasible_score"] == trial["eval_budget"] + 1
        assert all(trial[name] is None for name in (
            "first_feasible", "selected_slot", "selected_mass_kg", "selected_graph",
            "selected_metrics", "best_feasible_mass_kg", "best_feasible_utility"))
        return
    assert trial["first_feasible"] == trial["first_feasible_score"] == feasible[0]["slot"]
    chosen = trial["trace"][trial["selected_slot"]-1]
    assert chosen in feasible and chosen["accepted"]
    row = chosen["metrics_after"]
    assert row == trial["selected_metrics"] and row["hard_gates_passed"] and not row["failures"]
    assert trial["selected_mass_kg"] == row["mass_kg"] == trial["best_feasible_mass_kg"]
    assert trial["best_feasible_utility"] == row["intent_utility"] == min(
        e["metrics_after"]["intent_utility"] for e in feasible if e["accepted"])


def test_v52_selection_metadata_never_promotes_infeasible_exploration(experiment):
    for trial in experiment["trials"]:
        _check_admissible_selection(trial)


def test_single_walking_deficit_is_not_overridden_by_stacked_memory(experiment):
    trials = {t["arm"]: t for t in experiment["trials"] if t["case_id"] == "V5-B01"}
    for arm in (runner.NO_MEMORY, runner.SHUFFLED, runner.ONLINE):
        t = trials[arm]
        initial, first = t["trace"][:2]
        assert initial["metrics_after"]["failures"] == ["walking_floor"]
        assert t["first_feasible"] == 2 and first["status"] == "measured"
        assert first["metrics_after"]["hard_gates_passed"]
        assert first["metrics_after"]["f1_walk_hz"] >= .55
        assert max(first["metrics_after"][k] for k in ("acc_z", "acc_y")) <= 6
    assert runner.check_parity(trials[runner.ONLINE], trials[runner.SHUFFLED]) >= 1


def test_prefix_rebuild_and_arm_isolation(evidence, experiment):
    """Recover every offered deck and GP count using only prior arm feedback."""
    memory, _ = runner._seed(evidence[1])
    observations = dict.fromkeys(runner.ARMS[3:], 8)
    for i, bid in enumerate(cohort.TEST_IDS[:4], 1):
        cell = {t["arm"]: t for t in experiment["trials"] if t["case_id"] == bid}
        full = cell[runner.ONLINE]
        assert not set(memory.source_ids).intersection(cohort.TEST_IDS[i-1:])
        deck = memory.view(full["trace"][0]["metrics_after"]["failures"])
        assert ledger.digest(deck.cards) == full["memory"]["sha256"]
        assert ledger.digest(deck.shuffled_view(runner.SEED+i).cards) == cell[runner.SHUFFLED]["memory"]["sha256"]
        for arm in observations:
            for e in cell[arm]["trace"]:
                if e["slot"] > 1:
                    assert e["observations"] == observations[arm]
                    eligible = (e["metrics_before"]["hard_gates_passed"] and e["topology_anchored"]
                                and e["sigma"] <= e["tau_sigma"] and e["ood_distance"] <= e["tau_ood"]
                                and e["p_safe"] >= 1-e["alpha"])
                    assert (e["loop_mode"] == loop.INNER_LOOP_PIGP_LOCAL) == eligible
                observations[arm] += e["evaluated"]
        available = {}
        for e in full["trace"]:
            if not e["evaluated"]:
                continue
            if e["slot"] > 1:
                saved = e["causal_update"]
                refs = {part["op"]["field"]: available[part["reference_sha256"]]
                        for part in saved["atomic_attributions"] if part["method"] == "measured_leave_one_out"}
                update = memory.update(e["metrics_before"], e["metrics_after"], e["applied_ops"],
                                       counterfactuals=refs)
                assert ledger.digest(update) == ledger.digest(saved)
            available[e["metrics_after"]["physics_sha256"]] = e["metrics_after"]
        row = memory.snapshot(i, steps_to_feasible=full["first_feasible"],
                              best_feasible_mass_kg=full["best_feasible_mass_kg"],
                              inner_loop_triggers=full["inner_loop_triggers"],
                              outer_loop_triggers=full["outer_loop_triggers"])
        assert row == experiment["learning_curve"][i-1]
    assert memory.export()["sha256"] == experiment["causal_graph"]["sha256"]


def test_artifacts_and_vendor_neutrality(folder, experiment):
    result = json.loads((folder/"v5_evolution_results.json").read_bytes())
    deep = json.loads((folder/"deep_case_traces.json").read_bytes())
    assert result["status"] == "complete" and len(deep["cases"]) == 2
    assert all(set(c["arms"]) == set(runner.ARMS) for c in deep["cases"])
    assert deep["ledger_sha256"] == experiment["budget"]["ledger_sha256"] and deep["mock_llm"]
    for case in deep["cases"]:
        assert case["qualification"]["bridge_id"] == case["survey"]["bridge_id"]
        for arm, entries in case["outer_diagnosis"].items():
            for entry in entries:
                step = case["arms"][arm][entry["slot"]-1]
                assert "llm_turn" in step
                assert entry["diagnosis"] == loop.diagnosis(step["metrics_before"])
    report = (folder/"v5_evolution_report.md").read_text("utf-8")
    assert "工程放行" in report and "逐桥核对" in report
    assert "主检验经 Holm 校正" not in report
    assert sum(line.startswith("| V5-B") for line in report.splitlines()) == 4
    assert all(f"| {bid} |" in report for bid in cohort.TEST_IDS[:4])
    with (folder/"learning_curve.csv").open(encoding="utf-8", newline="") as f:
        curve = list(csv.DictReader(f))
    assert [r["bridge_id"] for r in curve] == list(cohort.TEST_IDS[:4])
    assert all(row["engineering_release"] == "false" for row in curve)
    assert len(_events(folder/"v5_physics_cache.jsonl")) == experiment["physics"]["cache_rows"]+1
    for p in [*folder.glob("*.json*"), *folder.glob("*.md"), *folder.glob("*.csv"), Path(__file__),
              *(Path(loop.__file__).parent/f for f in ("cohort15.py", "online_causal.py", "dual_loop.py",
                                                       "run_v5_evolution.py", "_track2_fallback.py"))]:
        if p.exists():
            assert not find_vendor_markers(p.read_text("utf-8"))


def test_v52_shared_weights_directions_and_nonrelease():
    from IntelligentDesignEngine.deep_span import v5_unified as api
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import UNIVERSAL_AXES
    assert api.INTENT_CONTRACT == "V52-INTENT-CONTRACT-1"
    assert api.INTENT_AXES == ("mass_kg", "cost_rmb", "fab_hours", "safety_reserve", "clearance_reserve")
    assert set(api.INTENT_PRESETS) == {"balanced", "lightweight", "economy_efficiency", "high_wind_reserve"}
    for text, name in (("轻量化与低轮压优先", "lightweight"), ("低造价，提升制造效率", "economy_efficiency"),
                       ("沿海高抗风", "high_wind_reserve"), (None, "balanced")):
        p = api.resolve_intent(text)
        assert p.name == name and math.fsum(p.weights.values()) == pytest.approx(1.)
        facade = api.to_facade_weights(p.weights)
        assert tuple(facade) == UNIVERSAL_AXES
        assert api.to_facade_weights(api.from_facade_weights(facade)) == pytest.approx(facade)
        assert api.from_facade_weights(facade)["safety_reserve"] == pytest.approx(p.weights["safety_reserve"])
    for weights in ({}, {"mass_kg": True}, {"mass_kg": 0}, {"unknown": 5}, {"cost_rmb": -1},
                    {"safety_reserve": math.inf}, {"fab_hours": math.nan}):
        with pytest.raises(ValueError):
            api.resolve_intent(weights=weights)
    with pytest.raises(ValueError):
        replace(p, engineering_release=True)
    point = dict(mass_kg=1200, cost_rmb=4500, fab_hours=54, safety_reserve=0., clearance_reserve_mm=-60.)
    assert api.intent_utility(point, point, p) == 0.
    for k, delta in zip(point, (-1., -1., -1., .01, 1.), strict=True):
        better = dict(point, **{k: point[k]+delta})
        assert api.intent_utility(better, point, p) < 0 and api.pareto_dominates(better, point)
        assert not api.pareto_dominates(point, better)
        assert not api.pareto_dominates(dict(better, hard_floor_passed=False), point)
    assert not api.pareto_dominates(point, point)
    assert not find_vendor_markers(Path(oi.__file__).read_text("utf8"))


def test_v52_same_floor_and_measured_takeoff(evidence):
    case, item, before, after = evidence[2][-1]
    raw = oi.evaluate_five_axis(item.graph, after, case.obstacles)
    assert raw["hard_floor_passed"] and raw["dfm_passed"] and raw["bolt_spacing_passed"]
    assert raw["norms_passed"] and raw["norm_packs"] == 18 and raw["norm_unverified"] > 0
    assert raw["cad_error_count"] == 0 and raw["min_obstacle_clearance_mm"] >= 60
    assert raw["clearance_reserve_mm"] == pytest.approx(raw["min_obstacle_clearance_mm"]-60)
    assert raw["unique_part_families"] > 0 and raw["transport_max_mm"] <= 12500
    assert raw["disturbance_risk"] == oi.objectives.f3_disturbance_risk(after["ratios"])
    assert raw["buckling_lambda"] == min(after["kg_by_state"].values()) >= 2.2
    layout, shop = loop.dsl.fabricate(item.graph)
    items = oi.reconstruct.analysis_takeoff(shop["parts"])
    assert raw["cost_rmb"] == pytest.approx(oi.objectives.f1_procurement_transport_rmb(item.graph, items, layout)["rmb"])
    assert raw["fab_hours"] == pytest.approx(oi.objectives.f2_fab_maint_hours(item.graph, items)["hours"])
    assert not oi.evaluate_five_axis(case.spec, before, case.obstacles)["hard_floor_passed"]
    for corrupt in (dict(after, dfm_ok=False), dict(after, lambda_cr=2.19), dict(after, engineering_release=True),
                    dict(after, structural_graph_sha256="foreign"), dict(after, wheel_kn=1.e9)):
        with pytest.raises(ValueError):
            oi.evaluate_five_axis(item.graph, corrupt, case.obstacles)


def test_v52_freeform_rejection_echoed_to_next_prompt(evidence, tmp_path, monkeypatch):
    case, _, initial, _ = evidence[2][0]
    anchor = loop.metrics(case, case.spec, initial)
    prompts = []
    changes = {"root": [139.5, 80, 5.2], "kn_mm": 12.5, "web_topology": ["x_brace"]*3}

    def submit(prompt):
        prompts.append(json.loads(ledger.checked_json(prompt)))
        return dict(changes=changes, rationale="连续截面试探", engineering_release=False)

    monkeypatch.setattr(runner, "mock_proposal", submit)
    with ledger.BudgetGuard(tmp_path, max_api_calls=2, model="offline", mock_llm=True) as guard:
        trial = runner._Trial(runner.FREE, case, anchor, guard, protocol="v52")
        assert trial.propose(2) is None and trial.propose(3) is None
        assert prompts[1]["history"][-1]["changes"] == changes
        assert prompts[1]["history"][-1]["status"] == "invalid_geometry"
        assert guard.summary()["http_attempts"] == 0 and len(trial.records) == 1


def test_v52_abstention_and_measured_improvement_accounting(evidence, experiment, monkeypatch):
    case, item, _, after = evidence[2][0]
    current = loop.metrics(case, item.graph, after)
    controller = loop.UncertaintyDualLoopController()
    controller.observe(item.graph, current)
    worse = loop.Prediction(.5, .01, .1, .999, current["mass_kg"]+1, current["cost_rmb"]+1,
                            current["fab_hours"]+1, current["safety_reserve"]-.01,
                            current["clearance_reserve_mm"]-1)
    monkeypatch.setattr(controller.gp, "predict_batch", lambda graphs: [worse]*len(graphs))
    monkeypatch.setattr(loop, "preflight", lambda *a, **kw: pytest.fail("Non-improving neighbor submitted"))
    for name in oi.INTENT_PRESETS:
        proposal, screen = controller.local_champion(item.graph, intent=name)
        assert proposal is None and screen["reason"] == "no_improving_neighbor"
        assert screen["champion"] is None and screen["eligible"] == 0
    # Better on a zero-weight axis is Pareto-dominant but gives the owner no utility gain.
    tied = loop.Prediction(.5, .01, .1, .999, current["mass_kg"], current["cost_rmb"]-1,
                           current["fab_hours"], current["safety_reserve"], current["clearance_reserve_mm"])
    assert oi.pareto_dominates(asdict(tied), current)
    controller = loop.UncertaintyDualLoopController()
    controller.observe(item.graph, current)
    monkeypatch.setattr(controller.gp, "predict_batch", lambda graphs: [tied]*len(graphs))
    weight = {axis: float(axis == "mass_kg") for axis in oi.INTENT_AXES}
    proposal, screen = controller.local_champion(item.graph, intent=weight)
    assert proposal is None and screen["neighbors"] > 0 and screen["eligible"] == 0
    local = [s for trial in experiment["trials"] for s in trial["trace"]
             if s["loop_mode"] == loop.INNER_LOOP_PIGP_LOCAL and s["evaluated"]]
    assert local
    for event in local:
        screen = event["screen"]
        assert screen["pred_utility"] < screen["current_utility"]-screen["min_improvement_eps"]
        assert event["accepted"] == (event["metrics_after"]["hard_floor_passed"]
                                     and event["actual_utility_delta"] < -screen["min_improvement_eps"])
    accepted = [s for s in local if s["accepted"]]
    assert accepted and sum(s["strict_improvement"] for s in accepted)/len(accepted) == 1.
    assert experiment["inner_loop_strict_improvement_rate"] == sum(s["strict_improvement"] for s in local)/len(local)


def test_v52_repair_never_replaces_model_route(evidence):
    case, item, _, _ = evidence[2][-1]
    graph, _ = loop.dsl.rewrite_zone_material_and_joints(item.graph, "deck_walkway", "6082-T6")
    graph, _ = loop.dsl.rewrite_zone_material_and_joints(graph, "root_truss", "Q460C")
    graph = replace(graph, framing_mode="haunched_root", root_depth_delta_mm=180,
                    web_topology=("warren", "x_brace", "warren"))
    residual = dict(failures=["strength"], ratios={"strength": 1.06})
    edit = runner.local_repair(graph, residual)
    assert edit and 1 <= len(edit.ops) <= 2
    assert all(op.field in loop.SECTIONS for op in edit.ops)
    adjusted = graph
    for op in edit.ops:
        adjusted = loop.grammar._apply_edit(adjusted, op, ())
    assert runner._route_seal(adjusted) == runner._route_seal(graph)
    assert adjusted != graph and adjusted.zones == graph.zones and adjusted.bridge == case.spec.bridge
    assert adjusted.tower_width_mm == graph.tower_width_mm
    large = dict(residual, ratios={"strength": 1.13})
    assert runner.local_repair(graph, large) is None
    assert runner.local_repair(graph, large, repeated=True)
    assert runner.local_repair(graph, dict(residual, failures=["dfm"]), near_cap=True) is None
    assert runner.local_repair(graph, dict(residual, failures=["arm", "bay", "strength"]), repeated=True) is None


def test_v52_measured_controls_stay_outside_search(folder, evidence):
    case, _, before, _ = evidence[2][0]
    g = case.spec
    result = cohort._compiled(case, dict(root=(140, 80, 6), leg=(120, 80, 8)))
    a = loop.metrics(case, g, before)
    with cohort.PhysicsCache(folder, workers=2) as cache:
        b = loop.metrics(case, result.graph, cache.read(case, result.graph))
        history = [(g, a)]
        refs, singles, receipt = measured_controls(case, (g, a), (result.graph, b), result.applied_ops,
                                                   history, cache, budget=1)
    assert history == [(g, a)] and receipt["submitted"] == 1 and len(receipt["controls"]) == 1
    engine = OnlineCausalEvolutionEngine()
    event = engine.update(a, b, result.applied_ops, counterfactuals=refs, single_controls=singles)
    assert {p["method"] for p in event["atomic_attributions"]} == {
        "measured_leave_one_out", "measured_single_control"}
    assert engine.direct_counterfactual_share == event["direct_counterfactual_share"] == 1.
    for p in event["atomic_attributions"]:
        assert p["reference_sha256"] == receipt["controls"][0]["metrics"]["physics_sha256"]


def test_v52_intent_rank_and_adverse_evidence(evidence):
    case, item, _, after = evidence[2][0]
    before = loop.metrics(case, item.graph, after)
    # Analytical perturbations test ranking only. They never enter the physical journal.
    heavy = dict(before, physics_sha256="alternate", mass_kg=before["mass_kg"]*1.06,
                 cost_rmb=before["cost_rmb"]*.76, fab_hours=before["fab_hours"]*.75,
                 safety_reserve=before["safety_reserve"]+.02)
    candidates = [(1, None, before), (2, None, heavy)]
    for name, expected in (("lightweight", 1), ("economy_efficiency", 2), ("high_wind_reserve", 2)):
        best = min(candidates, key=lambda x: runner._rank(x, intent=name, baseline_metrics=before))
        assert best[0] == expected
        engine = OnlineCausalEvolutionEngine(intent=name)
        event = engine.update(before, heavy, item.applied_ops[:1])
        assert event["targets"] == ["intent_utility"]
        assert bool(event["boundaries"]) == (expected == 1)
        assert all(r["failure"] == "intent_utility" for r in event["boundaries"])
    assert not oi.pareto_dominates(heavy, before)
    assert runner._ranked(candidates)[1][0] == runner._ranked(candidates)[2][0] == 0
    assert runner.registration("v52")["arms"] == runner.V52_ARMS
    assert len(set(runner.V52_CALL_CAP[k] for k in runner.V52_ARMS[2:])) == 1


@pytest.mark.parametrize("intent", tuple(oi.INTENT_PRESETS))
def test_support_repair_uses_nearest_softer_stock(surveys, evidence, intent):
    development, _ = surveys
    _, pairs, _ = evidence
    exercised = 0
    for case, (graph, before, *_) in zip(development, pairs, strict=True):
        if not {"rail", "seat"}.intersection(before["failures"]):
            continue
        prompt = loop.prompt_for(case, graph, before, [], intent=intent)
        stocks = prompt["primitives"]["support_path"]["kn_mm"]
        softer = [k for k in stocks if 0 < k < graph.rails.kn_mm]
        proposal = runner.normalize_program(runner.mock_proposal(prompt))
        assert proposal is not None and proposal["engineering_release"] is False
        values = {op["field"]: op["value"] for op in proposal["ops"]}
        assert values["kn_mm"] == max(softer)
        assert values.get("deck_walkway") != "6082-T6"
        exercised += 1
    assert exercised


def test_economy_vibration_repair_measures_existing_ties_before_new_bracing(surveys, evidence):
    development, _ = surveys
    _, pairs, _ = evidence
    exercised = 0
    for case, (graph, row, *_) in zip(development, pairs, strict=True):
        if "FRF_Z" not in row["failures"] or "FRF_Y" in row["failures"]:
            continue
        prompt = loop.prompt_for(case, graph, row, [], intent="economy_efficiency")
        proposal = runner.normalize_program(runner.mock_proposal(prompt))
        assert proposal is not None
        edits = {o["field"] for o in proposal["ops"]}
        assert "tie" in edits and edits.isdisjoint({"portal_stays", "stay_section", "web_topology"})
        exercised += 1
    assert exercised


def test_support_only_followup_does_not_stack_section_or_tower_edits(surveys, evidence):
    development, _ = surveys
    _, pairs, _ = evidence
    memory, _ = runner._seed(pairs)
    exercised = 0
    for case, (_, _, graph, row, ops) in zip(development, pairs, strict=True):
        if not row["failures"] or not set(row["failures"]) <= {"rail", "seat"}:
            continue
        history = [dict(slot=2, changes={o.field: o.value for o in ops}, failures=row["failures"])]
        for name in oi.INTENT_PRESETS:
            prompt = loop.prompt_for(case, graph, row, history, deck=memory.view(row["failures"]), intent=name)
            proposal = runner.normalize_program(runner.mock_proposal(prompt))
            assert proposal is not None and [o["field"] for o in proposal["ops"]] == ["kn_mm"]
            assert 0 < proposal["ops"][0]["value"] < graph.rails.kn_mm
        exercised += 1
    assert exercised


def test_v52_matched_six_arm_protocol_on_one_real_bridge(folder, tmp_path):
    result = runner.run(tmp_path, cache_dir=folder, mock_llm=True, model="offline",
                        workers=2, bridge_count=1, protocol="v52")
    assert result["status"] == "complete" and result["engineering_release"] is False
    assert result["budget"]["http_attempts"] == 0 and not result["contrasts"]
    trials = {trial["arm"]: trial for trial in result["trials"]}
    assert set(trials) == set(runner.V52_ARMS) and len(result["trials"]) == 6
    assert len({trial["trace"][0]["metrics_after"]["physics_sha256"] for trial in trials.values()}) == 1
    for arm, trial in trials.items():
        assert trial["slots_used"] == trial["eval_budget"] == 6
        _check_admissible_selection(trial)
        assert trial["llm_calls"] <= runner.V52_CALL_CAP[arm]
        assert (trial["memory"] is not None) == (arm in (runner.ONLINE, runner.COLLAB))
        if trial["feasible"]:
            assert trial["selected_metrics"]["hard_floor_passed"]
        for event in trial["trace"]:
            if "counterfactual_audit" in event:
                assert arm in (runner.ONLINE, runner.COLLAB) and event["evaluated"]
            if arm == runner.COLLAB and event["evaluated"] and event["loop_mode"] in (
                    runner.LOCAL_REPAIR, loop.INNER_LOOP_PIGP_LOCAL):
                assert event["locked_route_sha256"]
                assert all(op["field"] in (*loop.SECTIONS, "kn_mm") for op in event["applied_ops"])
    for arm in (runner.FREE, runner.STANDARDIZED):
        assert trials[arm]["llm_calls"] == runner.V52_CALL_CAP[arm] == 5
        assert not any("causal_update" in event or "screen" in event for event in trials[arm]["trace"])
    assert result["physics"]["counterfactual_submissions"] <= 2 * runner.CONTROL_BUDGET
