"""Offline V5-UNIFIED-CONTRACT-1 checks using the real Level 3 shop and CAD IR."""

from dataclasses import asdict, replace
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path

import pytest

from IntelligentDesignEngine.deep_span import v4_norms, v5_unified as v5
from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.m1_physics import clash_guard, graph_dsl as dsl, reconstruct
from IntelligentDesignEngine.deep_span.m4_cad_sw import compiler
from IntelligentDesignEngine.deep_span.v5_unified import (
    ALL_27_WEB_TOPOLOGIES, PRIMITIVE_CATALOG, CompiledEditResult, GraphEditOp,
    GraphEditProgram, ObstacleBox3D, compile_edit_program, evaluate_3d_obstacles,
    parse_edit_program, program_canonical_id, space_cardinality,
    synthesize_obstacle_avoidance_ops, verify_sw_compiler_ready,
)

PATTERNS = ("warren", "x_brace", "k_brace")


@pytest.fixture(scope="module")
def vehicle():
    # This vehicle has real web panels in all three zones.
    return dsl.level3_fleet()[0]


@pytest.fixture(scope="module")
def tower_box(vehicle):
    layout = dsl.layout(vehicle, vehicle.bindings()[0])
    side = layout["sides"]["right"]
    x = side["base_x"] + side["width"] - 40
    y = side["base_y"] + side["height"] / side["tiers"] - 30
    return ObstacleBox3D("temporary beam", "right_tower_under", x - 30, x + 20,
                         y - 22.5, y - 2.5, -25, 25)


def test_catalog_stock_matches_all_native_actions():
    from IntelligentDesignEngine.deep_span.m2_core.active_mf_agent import ACTIONS

    assert set(PRIMITIVE_CATALOG) == {"topology", "support_path", "section_material", "obstacle_clearance"}
    assert ALL_27_WEB_TOPOLOGIES == tuple(product(PATTERNS, repeat=3))
    assert PRIMITIVE_CATALOG["topology"]["web_topology"] == ALL_27_WEB_TOPOLOGIES
    for field in ("root", "mid", "outer", "leg", "tie", "web"):
        expected = {value for _, key, value in ACTIONS.values() if key == field}
        assert set(PRIMITIVE_CATALOG["section_material"][field]) == expected
    size = math.prod(len(set(choices)) for layer in PRIMITIVE_CATALOG.values()
                     for choices in layer.values())
    assert space_cardinality() == size == 644_972_544_000_000
    assert size >= 10**6


def test_complete_catalog_json_round_trip_and_unique_ids():
    ids = set()
    for layer, fields in PRIMITIVE_CATALOG.items():
        for field, values in fields.items():
            for value in values:
                op = GraphEditOp(layer, field, value, "test")
                program = GraphEditProgram((op,))
                raw = json.loads(json.dumps(asdict(program)))
                parsed = parse_edit_program(raw)
                assert parsed == program
                digest = program_canonical_id(parsed)
                assert len(digest) == 64 and digest not in ids
                ids.add(digest)
                assert digest == program_canonical_id(
                    GraphEditProgram((replace(op, reason="different"),), rationale="alternative wording"))


@pytest.mark.parametrize("web", ALL_27_WEB_TOPOLOGIES, ids=lambda web: "-".join(web))
def test_every_zonal_web_compiles_into_real_members_and_connected_ir(vehicle, web):
    op = GraphEditOp("topology", "web_topology", web)
    result = compile_edit_program(vehicle, GraphEditProgram((op,)))
    assert result.valid, result.pruned_reason
    assert result.cad_preflight_ok and result.engineering_release is False
    assert result.applied_ops == (op,) and result.pruned_reason is None
    assert isinstance(result.graph, dsl.Level3Graph) and result.graph.web_topology == web
    assert result.norm_audit["pack_count"] == 18 and result.norm_audit["physics_cost"] == 0
    assert result.norm_audit["clash"]["clash_count"] == 0
    cad = result.norm_audit["cad"]
    assert cad["connected_components"] == 1 and cad["error_count"] == 0
    assert cad["mate_count"] == cad["instance_count"] > cad["part_count"] > 0
    assert cad["mate_counts"] == {"Fix": 1, "Lock": cad["instance_count"] - 1}
    contacts = result.norm_audit["contacts"]
    assert contacts["checked_parts"] == cad["instance_count"]
    assert contacts["contact_coverage_pct"] == 100. and contacts["max_end_gap_mm"] <= 0.5
    assert result.norm_audit["running_gear"]["hanger_swept_clearance_mm"] > 0
    # Independently read back the patterns from the two fabricated side planes.
    _, stock = dsl.fabricate(result.graph)
    rows = [row for row in stock["parts"] if row["kind"] == "gravity diagonal"]
    for zone, pattern in zip(("root", "mid", "outer"), web):
        diagonals = [p for p in rows if p["structural_zone"] == zone + "_truss"]
        assert {p["web_pattern"] for p in diagonals} == {pattern}
        assert {p["fea_axis"][0][2] for p in diagonals} == {-650., 650.}


def test_four_layers_and_measured_local_tower_repair(vehicle, tower_box, monkeypatch):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    boxes = (tower_box,)
    before = evaluate_3d_obstacles(vehicle, boxes)
    assert not before["all_clear"] and before["violating_zones"] == ["right_tower_under"]
    assert before["min_clearance_mm"] == 0 and before["min_margin_mm"] == -60
    assert before["per_obstacle"][0]["nearest_part_kind"] == "ring tie"
    repair = synthesize_obstacle_avoidance_ops(vehicle, boxes)
    assert [(op.field, op.value) for op in repair] == [("arm_extension_mm", 150)]
    assert repair == synthesize_obstacle_avoidance_ops(vehicle, boxes)
    ops = (
        GraphEditOp("topology", "framing_mode", "haunched_root"),
        GraphEditOp("topology", "root_depth_delta_mm", 300),
        GraphEditOp("topology", "web_topology", ("x_brace", "warren", "k_brace")),
        GraphEditOp("support_path", "kn_mm", 25),
        GraphEditOp("section_material", "root_truss", "Q460C"),
        GraphEditOp("section_material", "deck_walkway", "6082-T6"),
        *repair,
    )
    program = parse_edit_program(json.loads(json.dumps(asdict(GraphEditProgram(ops)))))
    result = compile_edit_program(vehicle, program, obstacles=boxes)
    assert isinstance(result, CompiledEditResult)
    assert result.valid and result.cad_preflight_ok, result.pruned_reason
    assert result.applied_ops == ops and result.engineering_release is False
    graph = result.graph
    assert graph.rails.kn_mm == 25 and graph.rails.positions == vehicle.rails.positions
    assert graph.framing_mode == "haunched_root" and graph.root_depth_delta_mm == 300
    assert dict(graph.zones)["deck_walkway"] == "6082-T6"
    assert dict(graph.zones)["root_truss"] == "Q460C" and graph.joints == dsl.schedule(graph)
    assert graph.arms[0] is None and graph.towers == vehicle.towers
    assert graph.interface_lock and reconstruct.interface_audit(vehicle, graph)["override"]
    assert graph.bridge.obstacles == (tower_box.footprint,)
    assert vehicle.arms == (None, None) and vehicle.bridge.obstacles == ()
    assert result.norm_audit["preflight_ok"] and not result.norm_audit["violations"]
    assert result.norm_audit["unverified"] and not result.norm_audit["overall_pass"]
    assert result.norm_audit["dimensions"]["width_sections_mm"] == {
        "knee": 880., "toe board": 1040., "waist rail": 1160.}
    after = evaluate_3d_obstacles(graph, boxes)
    assert result.obstacle_audit == after
    assert after["all_clear"] and after["min_margin_mm"] == pytest.approx(40)
    assert after["min_clearance_mm"] == pytest.approx(100)
    assert after["engineering_release"] is False and after["violating_zones"] == []
    cad = verify_sw_compiler_ready(graph)
    assert cad["ok"] and cad["error_count"] == 0 and cad["errors"] == []
    assert cad["connected_components"] == 1 and cad["part_count"] > 0
    assert cad["mate_count"] == cad["instance_count"] > 1000
    assert cad["mate_counts"] == {"Fix": 1, "Lock": cad["instance_count"] - 1}
    assert cad["engineering_release"] is False
    parents = cad["mate_graph"]
    assert len(parents) == cad["instance_count"]
    assert [node for node, parent in parents.items() if parent is None] == [cad["datum_anchor_id"]]
    seen = set()
    for node, parent in parents.items():
        assert parent is None or parent in seen
        seen.add(node)
    assert cad["mate_graph_sha256"] == result.norm_audit["cad"]["mate_graph_sha256"]
    assert cad["cut_list_sha256"] == result.norm_audit["cad"]["cut_list_sha256"]
    assert not find_vendor_markers(json.dumps(cad, ensure_ascii=False, allow_nan=False))
    assert not find_vendor_markers(json.dumps(asdict(result), ensure_ascii=False, allow_nan=False))


VALID_ROW = {"layer": "support_path", "field": "kn_mm", "value": 25}


@pytest.mark.parametrize("raw", [
    None, [], "text", {}, {"ops": []}, {"ops": VALID_ROW}, {"ops": [None]},
    {"ops": [VALID_ROW, VALID_ROW]}, {"ops": [VALID_ROW], "rationale": None},
    {"ops": [VALID_ROW], "extra": 0}, {"ops": [VALID_ROW], "engineering_release": True},
    {"ops": [VALID_ROW], "engineering_release": 0}, {"ops": [VALID_ROW], "engineering_release": None},
    {"ops": [VALID_ROW], "engineering_release": "false"},
    {"ops": [dict(VALID_ROW, engineering_release=False)]},
    {"ops": [dict(VALID_ROW, reason=42)]}, {"ops": [dict(VALID_ROW, value=25.0)]},
    {"ops": [dict(VALID_ROW, value="25")]}, {"ops": [dict(VALID_ROW, value=False)]},
    {"ops": [dict(VALID_ROW, value=26)]}, {"ops": [dict(VALID_ROW, value=math.nan)]},
    {"ops": [dict(VALID_ROW, value={})]}, {"ops": [dict(VALID_ROW, value=None)]},
    {"ops": [dict(VALID_ROW, field="missing")]}, {"ops": [dict(VALID_ROW, layer="topology")]},
    {"ops": [dict(VALID_ROW, layer=[])]}, {"ops": [dict(VALID_ROW, field=[])]},
    {"ops": [{"layer": "support_path", "field": "kn_mm"}]},
    {"ops": [{"layer": "topology", "field": "clash_clear_tower", "value": 1}]},
    {"ops": [{"layer": "topology", "field": "sway_zones", "value": ["mid"]}]},
    {"ops": [{"layer": "section_material", "field": "root", "value": [140., 80, 6]}]},
    {"ops": [{"layer": "section_material", "field": "root", "value": [140, 80, 60]}]},
    {"ops": [{"layer": "topology", "field": "web_topology", "value": ["warren"]}]},
    {"ops": [{"layer": "topology", "field": "web_topology", "value": ["pratt"] * 3}]},
    {"ops": [{"layer": "topology", "field": "web_topology", "value": [["warren"]] * 3}]},
])
def test_strict_parser_rejects_invalid_programs(raw):
    assert parse_edit_program(raw) is None


def test_program_order_budget_and_release_lock():
    rows = [dict(layer="topology", field=key, value=values[0])
            for key, values in PRIMITIVE_CATALOG["topology"].items()]
    rows = json.loads(json.dumps(rows))
    assert parse_edit_program({"ops": rows[:8]}) is not None
    assert parse_edit_program({"ops": rows[:9]}) is None
    assert parse_edit_program({"ops": rows[:9]}, max_ops=9) is not None
    assert parse_edit_program({"ops": [VALID_ROW]}, max_ops=True) is None
    assert parse_edit_program({"ops": [VALID_ROW]}, max_ops=0) is None
    ordered = parse_edit_program({"ops": rows[:2], "engineering_release": False})
    data = json.dumps(rows[:2], sort_keys=True, separators=(",", ":")).encode()
    assert program_canonical_id(ordered) == sha256(data).hexdigest()
    assert program_canonical_id(ordered) != program_canonical_id(GraphEditProgram(ordered.ops[::-1]))
    for flag in (True, 0, None, "false"):
        with pytest.raises(ValueError):
            replace(ordered, engineering_release=flag)
        with pytest.raises(ValueError):
            CompiledEditResult(False, None, (), "invalid", {}, {}, False, flag)


def test_program_snapshots_mutable_json_arrays():
    values = ["warren", "k_brace", "x_brace"]
    edits = [GraphEditOp("topology", "web_topology", values)]
    program = GraphEditProgram(edits)
    digest = program_canonical_id(program)
    edits.clear()
    values.clear()
    assert program.ops[0].value == ("warren", "k_brace", "x_brace")
    assert program_canonical_id(program) == digest


def _forbidden(*args, **kwargs):
    pytest.fail("pruned program reached a forbidden stage")


def _contract(vehicle, **kw):
    return v4_norms.adjudicate_normative_contract(
        span_m=vehicle.bridge.span / 1000, rail_count=len(vehicle.rails.positions), **kw)


def test_norm_blocked_waiver_bad_digest_and_resealed_relaxation(vehicle, monkeypatch):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    monkeypatch.setattr(dsl, "fabricate", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    op = GraphEditOp("support_path", "kn_mm", 50)
    program = GraphEditProgram((op,))
    conflict = _contract(vehicle, owner_overrides={"guard_height_mm": 1100})
    waiver = _contract(vehicle, headroom_mm=2300, allow_historical_waiver=True)
    forged = _contract(vehicle).to_dict()
    forged["governing_limits"]["headroom_min_mm"]["governing_value"] = 1
    forged.pop("contract_sha256")
    resealed = sha256(json.dumps(forged, ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":")).encode()).hexdigest()
    for contract, reason in (
        (conflict, "guard_height_mm"), (waiver, "WAIVER_REQUIRED"),
        (dict(forged, contract_sha256="0" * 64), "SHA-256"),
        (dict(forged, contract_sha256=resealed), "replay"),
        (v4_norms.adjudicate_normative_contract(rail_count=4), "rail_count"),
        (_contract(vehicle, headroom_mm=2200), "headroom_mm"),
    ):
        result = compile_edit_program(vehicle, program, norm_contract=contract)
        assert not result.valid and result.graph is None and not result.applied_ops
        assert not result.cad_preflight_ok and result.norm_audit["physics_cost"] == 0
        assert reason in result.pruned_reason
    assert len(conflict.standard_packs) == 18


@pytest.mark.parametrize("kwargs,field", [
    ({"owner_overrides": {"clear_width_min_mm": 1000}}, "clear_width_min_mm"),
    ({"owner_overrides": {"clear_width_max_mm": 1100}}, "clear_width_max_mm"),
    ({"owner_overrides": {"highway_transport_length_max_mm": 10000}}, "highway_transport_length_max_mm"),
    ({"owner_overrides": {"bolt_edge_dist_ratio_d0": 2.0}}, "bolt_edge_dist_ratio_d0"),
    ({"owner_overrides": {"rated_payload_min_kn": 30}}, "rated_payload_min_kn"),
])
def test_measured_geometry_and_payload_are_checked_before_cad(vehicle, monkeypatch, kwargs, field):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    contract = _contract(vehicle, **kwargs)
    assert contract.status == "PASS"
    result = compile_edit_program(vehicle, GraphEditProgram((GraphEditOp(**VALID_ROW),)),
                                  norm_contract=contract.to_dict())
    assert not result.valid and field in result.pruned_reason
    assert not result.cad_preflight_ok and result.graph is None
    assert result.norm_audit["physics_cost"] == 0
    assert field in {v["key"] for v in result.norm_audit["violations"]}


def test_cage_threshold_is_inclusive_and_ladder_evidence_is_side_specific(monkeypatch):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    asymmetric = dsl.level3_fleet()[2]
    contract = _contract(asymmetric, owner_overrides={"cage_required_height_mm": 2250})
    assert contract.status == "PASS"
    result = compile_edit_program(asymmetric, GraphEditProgram((GraphEditOp(**VALID_ROW),)),
                                  norm_contract=contract)
    assert not result.valid and "cage_required_height_mm" in result.pruned_reason
    assert result.norm_audit["physics_cost"] == 0
    ladders = result.norm_audit["ladder_checks"]
    cases = {side: next(c for c in checks if c["key"] == "cage_required_height_mm")
             for side, checks in ladders.items()}
    assert cases["left"]["actual"] == 2250 and cases["left"]["status"] == "FAIL"
    assert cases["right"]["actual"] == 4080 and cases["right"]["status"] == "PASS"


def test_parking_wind_below_floor_prunes_an_otherwise_clash_free_graph(monkeypatch):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    base = dsl.level3_fleet()[3]
    result = compile_edit_program(base, GraphEditProgram((GraphEditOp(**VALID_ROW),)))
    assert not result.valid and "park_wind_pa" in result.pruned_reason
    actual = next(v for v in result.norm_audit["violations"] if v["key"] == "park_wind_pa")
    assert actual["actual"] == 455 and actual["governing_value"] == 800
    assert result.norm_audit["physics_cost"] == 0 and result.engineering_release is False


def test_direct_dataclasses_cannot_bypass_preflight(vehicle, monkeypatch):
    monkeypatch.setattr(dsl, "fabricate", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    good = GraphEditOp(**VALID_ROW)
    for base, ops, error in (
        (vehicle, (), "empty"),
        (vehicle, (good, good), "duplicate"),
        (vehicle, (GraphEditOp("section_material", "tie", (100, 80, 41)),), "tie"),
        (vehicle, (GraphEditOp("support_path", "kn_mm", False),), "kn_mm"),
        (vehicle, (GraphEditOp("topology", "interface_lock", False),), "unknown"),
        (replace(vehicle, stay_section=(40, 40, -1)), (good,), "stock"),
        (replace(vehicle, root=(160, 80, 41)), (good,), "catalog"),
        (replace(vehicle, framing_mode="invalid"), (good,), "framing mode"),
        (replace(vehicle, web_topology=("warren",)), (good,), "three web zones"),
        (replace(vehicle, interface_lock=False), (good,), "boarding interface"),
        (vehicle, (GraphEditOp("obstacle_clearance", "arm_extension_mm", 150),), "interface lock"),
    ):
        result = compile_edit_program(base, GraphEditProgram(ops))
        assert not result.valid and result.graph is None and result.norm_audit["physics_cost"] == 0
        assert error in result.pruned_reason
    rejected = verify_sw_compiler_ready(replace(vehicle, interface_lock=False))
    assert not rejected["ok"] and rejected["error_count"] == 1 and rejected["part_count"] == 0


@pytest.mark.parametrize("changes", [
    {"name": ""}, {"zone": "elsewhere"}, {"x_max_mm": 0}, {"y_min_mm": 2},
    {"z_max_mm": math.inf}, {"clearance_margin_mm": -1}, {"z_min_mm": False},
    {"x_min_mm": "0"}, {"clearance_margin_mm": math.nan},
])
def test_invalid_obstacle_fails_closed(changes):
    with pytest.raises(ValueError):
        replace(ObstacleBox3D("insert", "wing_barrier", 0, 1, 0, 1, 0, 1), **changes)


def test_empty_scene_and_far_z_do_not_trigger_edits(vehicle, tower_box):
    empty = evaluate_3d_obstacles(vehicle, ())
    assert empty["all_clear"] and empty["per_obstacle"] == empty["violating_zones"] == []
    json.dumps(empty, allow_nan=False)
    # Identical XY projection as a clashing box. Travel displacement changes the result.
    far = replace(tower_box, name="remote", z_min_mm=2000, z_max_mm=2100)
    touching = replace(tower_box, clearance_margin_mm=0)
    report = evaluate_3d_obstacles(vehicle, (touching, far, tower_box))
    first, second, third = report["per_obstacle"]
    assert first["intersects"] and not first["passed"]
    assert second["passed"] and second["clearance_mm"] > 1000
    assert report["violating_zones"] == ["right_tower_under"]
    assert report["min_margin_mm"] == third["margin_mm"] == -60
    assert not synthesize_obstacle_avoidance_ops(vehicle, (far,))


def test_actual_mitered_diagonal_and_zonal_web_avoidance(vehicle):
    hit = ObstacleBox3D("inspection duct", "midspan_soffit", -8070, -8060, -2100, -2090, 645, 655, 20)
    beside = replace(hit, name="clear pocket", x_min_mm=-7947, x_max_mm=-7937,
                     y_min_mm=-2635.2, y_max_mm=-2625.2)
    first, second = evaluate_3d_obstacles(vehicle, (hit, beside))["per_obstacle"]
    assert first["intersects"] and first["nearest_part_kind"] == "gravity diagonal"
    assert first["nearest_part_id"] == second["nearest_part_id"]
    assert second["passed"] and second["clearance_mm"] > 180
    assert math.dist(second["member_point_mm"], second["obstacle_point_mm"]) == pytest.approx(
        second["clearance_mm"])
    _, shop = dsl.fabricate(vehicle)
    member = next(p for p in shop["parts"] if p["id"] == first["nearest_part_id"])
    low, high = compiler._part_bounds(member)
    assert all(a <= b < c <= d for a, b, c, d in zip(low, *beside.bounds, high))
    repair = synthesize_obstacle_avoidance_ops(vehicle, (hit,))
    assert len(repair) == 1 and repair[0].field == "web_topology"
    assert repair[0].value[0] != vehicle.web_topology[0]
    assert repair[0].value[1:] == vehicle.web_topology[1:]
    changed = replace(vehicle, web_topology=repair[0].value)
    assert evaluate_3d_obstacles(changed, (hit,))["all_clear"]


def test_unresolved_clash_prunes_before_cad(vehicle, tower_box, monkeypatch):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    result = compile_edit_program(vehicle, GraphEditProgram((GraphEditOp(**VALID_ROW),)),
                                  obstacles=(tower_box,))
    assert not result.valid and result.graph is None and "right_tower_under" in result.pruned_reason
    assert result.norm_audit["physics_cost"] == 0
    assert not result.obstacle_audit["all_clear"] and not result.cad_preflight_ok


def test_clear_of_the_steel_but_blocking_the_walkway_is_pruned(vehicle, monkeypatch):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    box = ObstacleBox3D("instrument rail", "midspan_soffit", -100, 100, -1150, -950, -80, 80)
    result = compile_edit_program(vehicle, GraphEditProgram((GraphEditOp(**VALID_ROW),)),
                                  obstacles=(box,))
    assert result.obstacle_audit["all_clear"]
    assert result.obstacle_audit["min_clearance_mm"] == pytest.approx(530.)
    assert not result.valid and "body obstruction" in result.pruned_reason
    assert result.norm_audit["physics_cost"] == 0


def test_combined_haunch_and_left_tower_repair_preserves_right_side(vehicle, tower_box):
    left = ObstacleBox3D("left fitting", "left_tower_under", -19030, -19010, 2732, 2750, -10, 10)
    mid = ObstacleBox3D("central fitting", "midspan_soffit", -550, -520, -3222, -3160, 620, 635)
    clear = replace(tower_box, name="clear side", z_min_mm=3000, z_max_mm=3100)
    obstacles = (left, mid, clear)
    ops = synthesize_obstacle_avoidance_ops(vehicle, obstacles)
    assert [op.field for op in ops] == ["arm_extension_mm", "root_depth_delta_mm"]
    result = compile_edit_program(vehicle, GraphEditProgram(tuple(ops)), obstacles=obstacles)
    assert result.valid, result.pruned_reason
    assert result.obstacle_audit["all_clear"] and result.obstacle_audit["min_margin_mm"] >= 0
    assert result.graph.arms[0] is not None and result.graph.arms[1] == vehicle.arms[1]
    assert result.graph.bridge.obstacles == (left.footprint,)


def test_neutral_source_and_optional_track_boundary():
    package = Path(v5.__file__).parent
    paths = [Path(v5.__file__), package / "grammar.py", package / "obstacle_reconfig.py", Path(__file__)]
    for path in paths:
        assert not find_vendor_markers(path.read_text(encoding="utf-8")), path.name
    assert set(v5.__all__) >= {"compile_edit_program", "evaluate_3d_obstacles"}
    assert not hasattr(v5, "nonexistent_optional_track")


def test_tower_raise_has_real_platform_and_ladder_geometry(vehicle):
    box = ObstacleBox3D("platform bracket", "wing_barrier",
                        18950, 19000, 5790, 5800, 560, 570, 30)
    ops = synthesize_obstacle_avoidance_ops(vehicle, (box,))
    assert [(op.field, op.value) for op in ops] == [("tower_raise_mm", 120)]
    report = compile_edit_program(vehicle, GraphEditProgram(tuple(ops)), obstacles=(box,))
    assert report.valid, report.pruned_reason
    assert report.graph.arms == vehicle.arms and report.graph.towers == (None, 4210.)
    assert report.obstacle_audit["min_margin_mm"] > 0
    assert report.norm_audit["geometry"]["ladders"][1]["climb_mm"] == 4210.


def test_tower_ring_local_repair_needs_no_interface_move(vehicle):
    short = replace(vehicle, towers=(None, 2400))
    obstruction = ObstacleBox3D("ring obstruction", "right_tower_under",
                                20100, 20120, 2851, 2855, -20, 20, 30)
    ops = synthesize_obstacle_avoidance_ops(short, (obstruction,))
    assert [(op.field, op.value) for op in ops] == [("clash_clear_tower", True)]
    report = compile_edit_program(short, GraphEditProgram(tuple(ops)), obstacles=(obstruction,))
    assert report.valid, report.pruned_reason
    assert report.graph.arms == short.arms and report.graph.towers == short.towers
    assert not report.norm_audit["interface"]["override"]
    assert report.obstacle_audit["min_margin_mm"] == pytest.approx(5.)


def test_hatch_clearance_requires_a_coordinated_arm_and_height_change(vehicle):
    bracket = ObstacleBox3D("two-axis bracket", "wing_barrier", 19585, 19595, 5865, 5875, 395, 405)
    before = evaluate_3d_obstacles(vehicle, (bracket,))["per_obstacle"][0]
    assert not before["intersects"] and not before["passed"]
    assert before["clearance_mm"] == pytest.approx(43.)
    ops = synthesize_obstacle_avoidance_ops(vehicle, (bracket,))
    assert [(op.field, op.value) for op in ops] == [("tower_raise_mm", 250), ("arm_extension_mm", 150)]
    result = compile_edit_program(vehicle, GraphEditProgram(tuple(ops)), obstacles=(bracket,))
    assert result.valid and result.obstacle_audit["all_clear"], result.pruned_reason
    assert result.obstacle_audit["min_margin_mm"] == pytest.approx(6.19045557)
    assert result.graph.arms == (None, 11500.) and result.graph.towers == (None, 4340.)
    assert result.graph.bridge.obstacles == (bracket.footprint,)


def test_round_hardware_distance_and_zero_margin_contact(vehicle):
    # An axis-aligned Ø25 ladder rung with constant Z extrusion.
    box = ObstacleBox3D("ladder fitting", "wing_barrier",
                        19790, 19810, 1999, 2010, -10, 10, 17.5)
    above = replace(box, name="above", y_min_mm=2042.142857142857, y_max_mm=2043.)
    exact, corner = evaluate_3d_obstacles(vehicle, (box, above))["per_obstacle"]
    assert exact["passed"] and exact["margin_mm"] == pytest.approx(0)
    assert corner["nearest_part_kind"] == exact["nearest_part_kind"] == "ladder rung"
    assert corner["clearance_mm"] == pytest.approx(math.hypot(30, 40) - 12.5)


def test_concave_shop_profile_keeps_the_open_notch_and_finite_caps():
    from IntelligentDesignEngine.deep_span.mfg.mfg_assembly import Shop
    from IntelligentDesignEngine.deep_span.v5_unified.obstacle_reconfig import _evaluate_parts

    cut = Shop().sheet(7, "angle", [(0, 0), (100, 0), (100, 20), (20, 20), (20, 100), (0, 100)], 0, 10)
    inside = ObstacleBox3D("notch", "wing_barrier", 50, 55, 60, 65, 5, 8, 30)
    above = replace(inside, name="end gap", z_min_mm=50, z_max_mm=60)
    first, second = _evaluate_parts([cut], (inside, above))["per_obstacle"]
    assert first["passed"] and first["clearance_mm"] == pytest.approx(30.)
    assert second["passed"] and second["clearance_mm"] == pytest.approx(math.hypot(30, 40))


def test_ballast_rejects_interference_and_unsupported_trays(vehicle, monkeypatch):
    monkeypatch.setattr(dsl, "physics_guard", _forbidden)
    monkeypatch.setattr(compiler, "compile_level3_graph_to_sw_ir", _forbidden)
    ballast = GraphEditOp("support_path", "ballast", 1500)
    stiffeners = (GraphEditOp("section_material", "diaphragm", 10),
                  GraphEditOp("section_material", "doubler", 8))
    blocked = compile_edit_program(vehicle, GraphEditProgram((
        GraphEditOp("topology", "framing_mode", "uniform"), *stiffeners, ballast)))
    assert not blocked.valid and "interference" in blocked.pruned_reason
    assert blocked.graph is None and not blocked.cad_preflight_ok
    # Cross-check the cached volume calculation against an independent native
    # sweep, including affected inventory IDs and measured penetration.
    uniform = replace(vehicle, framing_mode="uniform", diaphragm=10, doubler=8, ballast=3)
    raw = clash_guard.check(dsl.fabricate(uniform)[1]["parts"])
    assert raw["clash_count"] == 4 and blocked.norm_audit["clash"] == raw
    floating = compile_edit_program(vehicle, GraphEditProgram((
        GraphEditOp("topology", "framing_mode", "a_frame"), *stiffeners, ballast)))
    assert not floating.valid and floating.norm_audit["clash"]["zero_clash"]
    assert "end gap" in floating.pruned_reason and "tray stringer" in floating.pruned_reason
    assert floating.norm_audit["physics_cost"] == 0


@pytest.mark.parametrize("target,layers", [(1500, 3), (3000, 5)])
def test_supported_ballast_realizes_target_with_whole_layers(vehicle, target, layers):
    accepted = compile_edit_program(vehicle, GraphEditProgram((
        GraphEditOp("topology", "framing_mode", "uniform"),
        GraphEditOp("topology", "sway_zones", ()),
        GraphEditOp("topology", "bottom_zones", ()),
        GraphEditOp("section_material", "diaphragm", 10),
        GraphEditOp("section_material", "doubler", 8),
        GraphEditOp("support_path", "ballast", target))))
    assert accepted.valid, accepted.pruned_reason
    graph = accepted.graph
    assert graph.framing_mode == "uniform" and graph.diaphragm == 10 and graph.doubler == 8
    assert graph.ballast == accepted.norm_audit["ballast_layers"] == layers
    assert accepted.norm_audit["contacts"]["checked_parts"] == accepted.norm_audit["cad"]["instance_count"]
    kg = accepted.norm_audit["trim_mass_kg"]
    assert kg * (graph.ballast - 1) / graph.ballast < target <= kg


def test_multiple_conflicts_on_one_side_and_reuse_of_the_repaired_graph(vehicle, tower_box):
    post = ObstacleBox3D("post", "wing_barrier", 18685, 18842, 5140, 5240, 640, 656)
    boxes = (tower_box, post)
    ops = synthesize_obstacle_avoidance_ops(vehicle, boxes)
    assert [(op.field, op.value) for op in ops] == [("arm_extension_mm", 300)]
    first = compile_edit_program(vehicle, GraphEditProgram(tuple(ops)), obstacles=boxes)
    assert first.valid, first.pruned_reason
    assert first.obstacle_audit["min_margin_mm"] > 20
    # The second program only changes rail stiffness. Its source still carries
    # the full XYZ survey and must not treat the projected boxes as long ducts.
    again = compile_edit_program(first.graph, GraphEditProgram((GraphEditOp(**VALID_ROW),)))
    assert again.valid, again.pruned_reason
    assert again.obstacle_audit == first.obstacle_audit
    assert again.graph.arms == first.graph.arms
    assert again.norm_audit["cad"]["cut_list_sha256"] == first.norm_audit["cad"]["cut_list_sha256"]
    bad = replace(first.graph, bridge=replace(first.graph.bridge, obstacles=(post.footprint,)))
    rejected = compile_edit_program(bad, GraphEditProgram((GraphEditOp(**VALID_ROW),)))
    assert not rejected.valid and "footprint" in rejected.pruned_reason


def test_partly_overlapping_xy_projections_preserve_distinct_finite_boxes(vehicle, tower_box):
    other = replace(tower_box, name="farther flange", x_min_mm=20100, x_max_mm=20140,
                    z_min_mm=300, z_max_mm=325)
    boxes = (tower_box, other)
    ops = synthesize_obstacle_avoidance_ops(vehicle, boxes)
    result = compile_edit_program(vehicle, GraphEditProgram(tuple(ops)), obstacles=boxes)
    assert result.valid and result.cad_preflight_ok, result.pruned_reason
    rows = result.obstacle_audit["per_obstacle"]
    assert [row["name"] for row in rows] == [tower_box.name, other.name]
    assert [row["clearance_mm"] for row in rows] == pytest.approx([100, 90])
    contours = result.graph.bridge.obstacles
    assert sum((p[2][0] - p[0][0]) * (p[2][1] - p[0][1]) for p in contours) == 60 * 20
    assert not synthesize_obstacle_avoidance_ops(result.graph, ())


def test_composed_portal_and_zonal_bracing_with_rigid_supports(vehicle):
    spring = replace(vehicle, rails=replace(vehicle.rails, kn_mm=50, error=0.4))
    ops = (
        GraphEditOp("support_path", "kn_mm", 0),
        GraphEditOp("support_path", "portal_width", 280),
        GraphEditOp("topology", "sway_zones", ("root",)),
        GraphEditOp("topology", "bottom_zones", ("root", "mid")),
        GraphEditOp("topology", "sway_bays", 4),
        GraphEditOp("topology", "bottom", "alternate"),
        GraphEditOp("topology", "portal_stays", "longitudinal_z"),
        GraphEditOp("topology", "stay_section", (40, 40, 4)),
    )
    result = compile_edit_program(spring, GraphEditProgram(ops), norm_contract=_contract(vehicle))
    assert result.valid, result.pruned_reason
    graph = result.graph
    assert graph.rails.kn_mm == graph.rails.error == 0 and graph.portal.width == 280
    assert graph.bottom == "alternate" and graph.sway_bays == 4
    assert graph.stay_section == (40, 40, 4)
    parts = dsl.fabricate(graph)[1]["parts"]
    assert {p["portal_stay_mode"] for p in parts if p["kind"] == "portal stay"} == {"longitudinal_z"}
    assert {p["structural_zone"] for p in parts if p["kind"] == "sway X"} == {"root_truss"}
    assert {p["structural_zone"] for p in parts if p["kind"] == "bottom X"} == {"root_truss", "mid_truss"}


def test_a_frame_uses_the_existing_level3_realization(vehicle):
    base = replace(vehicle, framing_mode="uniform", root_depth_delta_mm=0)
    op = GraphEditOp("topology", "framing_mode", "a_frame")
    result = compile_edit_program(base, GraphEditProgram((op,)))
    assert result.valid, result.pruned_reason
    assert result.graph.framing_mode == "haunched_root"
    assert result.graph.root_depth_delta_mm == 350 and result.applied_ops == (op,)


def test_all_six_section_edits_reach_the_fabricated_stock(vehicle):
    stock = {
        "root": ("root chord", (160, 80, 10)), "mid": ("mid chord", (120, 80, 6)),
        "outer": ("outer chord", (160, 80, 12)), "leg": ("portal leg", (160, 80, 12)),
        "tie": ("lower tie", (100, 80, 8)), "web": ("vertical web", (50, 80, 8)),
    }
    ops = tuple(GraphEditOp("section_material", field, rhs) for field, (_, rhs) in stock.items())
    result = compile_edit_program(vehicle, GraphEditProgram(ops))
    assert result.valid, result.pruned_reason
    parts = dsl.fabricate(result.graph)[1]["parts"]
    for field, (kind, rhs) in stock.items():
        assert getattr(result.graph, field) == rhs
        assert {p["section"] for p in parts if p["kind"] == kind} == {"RHS " + "x".join(map(str, rhs))}
