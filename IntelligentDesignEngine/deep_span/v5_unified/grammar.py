"""V5-UNIFIED-CONTRACT-1. Offline, compositional Level 3 design screening.

The a_frame mode uses the existing haunched-root action. Level 3 places
braces by zone, while bottom and sway_bays retain their legacy bindings.
Ballast specifies a minimum trim mass in kg, realized as whole tray layers.
Interface distances are increments applied only to obstructed sides. Tower
width is an absolute stock dimension and does not move the boarding datum.

Validity covers the implemented static gates and manufacturing IR. See the
returned norm audit for unresolved requirements before any downstream analysis.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
from itertools import product
import json
import math
from typing import Any

from .. import v4_norms
from ..ansys_compiler import encode
from ..l4_delivery.schema import enforce_non_release, find_vendor_markers, require
from ..m1_physics import clash_guard, graph_dsl as dsl, reconstruct
from ..m1_physics.graph_dsl import Level3Graph

ALL_27_WEB_TOPOLOGIES = tuple(product(("warren", "x_brace", "k_brace"), repeat=3))
_ZONE_PREFIXES = tuple(reconstruct.ZONE_NAMES[:n] for n in range(4))

# Include the additional T3 stock as well as the original stock. The vocabulary
# is independent of the search agent, its mutable action map and its providers.
PRIMITIVE_CATALOG = {
    "topology": {
        "framing_mode": ("uniform", "haunched_root", "fish_belly", "a_frame"),
        "root_depth_delta_mm": (0, 180, 300, 350, 450, 550),
        "web_topology": ALL_27_WEB_TOPOLOGIES,
        "portal_stays": ("none", "transverse_x", "longitudinal_z", "spatial_xz"),
        "stay_section": ((20, 20, 2), (40, 40, 4), (60, 60, 5), (70, 50, 5), (79, 59, 5)),
        "sway_zones": _ZONE_PREFIXES,
        "bottom_zones": _ZONE_PREFIXES,
        "sway_bays": (0, 4, 12, 100),
        "bottom": ("landing", "all", "alternate", "ramps", "portal"),
        "clash_clear_tower": (False, True),
    },
    "support_path": {
        "kn_mm": (0, 10, 25, 50, 80),
        "portal_width": (200, 280, 340),
        "ballast": (0, 1500, 3000),
    },
    "section_material": {
        "root": ((140, 80, 6), (160, 80, 10), (180, 80, 12), (200, 80, 16),
                 (140, 80, 5), (120, 80, 5)),
        "mid": ((100, 80, 5), (140, 80, 10), (180, 80, 14), (120, 80, 6), (100, 80, 4)),
        "outer": ((100, 80, 4), (120, 80, 6), (160, 80, 12), (180, 80, 16), (100, 80, 5)),
        "leg": ((100, 80, 6), (160, 80, 12), (120, 80, 8), (140, 80, 10)),
        "tie": ((60, 50, 4), (80, 80, 6), (100, 80, 8)),
        "web": ((50, 80, 4), (50, 80, 8), (50, 80, 10)),
        "diaphragm": (0, 10),
        "doubler": (0, 8),
        "deck_walkway": ("Q355B", "6082-T6"),
        "root_truss": ("Q355B", "Q460C"),
    },
    "obstacle_clearance": {
        "arm_extension_mm": (0, 150, 300, 450),
        "tower_raise_mm": (0, 120, 250, 400, 600),
    },
}

# Keep the registered T3 Cartesian space and its stock ordering intact. The
# fixed surveys also specify two fabrication dimensions and the 36 m study's
# additional section stock. All are discrete and use the same strict parser,
# Level 3 validation, physical gates and CAD IR as the original vocabulary.
SURVEY_CATALOG = {
    **PRIMITIVE_CATALOG,
    "topology": dict(PRIMITIVE_CATALOG["topology"], ramp_pitch_mm=(1250, 1500)),
    "obstacle_clearance": dict(PRIMITIVE_CATALOG["obstacle_clearance"],
                               tower_width_mm=(1200, 1150, 1500)),
    "section_material": {
        field: choices + {
            "root": ((160, 80, 6), (120, 80, 4), (100, 80, 4)),
            "outer": ((120, 80, 5), (160, 80, 8)),
            "tie": ((80, 60, 5),),
            "web": ((50, 80, 5),),
        }.get(field, ())
        for field, choices in PRIMITIVE_CATALOG["section_material"].items()
    },
}


def space_cardinality() -> int:
    """Size of the registered T3 product, excluding survey-specific stock."""
    return math.prod(len(values) for layer in PRIMITIVE_CATALOG.values() for values in layer.values())


@dataclass(frozen=True)
class GraphEditOp:
    layer: str
    field: str
    value: Any
    reason: str = ""

    def __post_init__(self):
        if type(self.value) is list:
            object.__setattr__(self, "value", tuple(self.value))


@dataclass(frozen=True)
class GraphEditProgram:
    ops: tuple[GraphEditOp, ...]
    rationale: str = ""
    engineering_release: bool = False

    def __post_init__(self):
        enforce_non_release(self.engineering_release, "V5 edit program")
        if type(self.ops) is list:
            object.__setattr__(self, "ops", tuple(self.ops))


@dataclass(frozen=True)
class CompiledEditResult:
    valid: bool
    graph: Level3Graph | None
    applied_ops: tuple[GraphEditOp, ...]
    pruned_reason: str | None
    norm_audit: dict
    obstacle_audit: dict
    cad_preflight_ok: bool
    engineering_release: bool = False

    def __post_init__(self):
        enforce_non_release(self.engineering_release, "V5 compilation")


def _neutral(value: str) -> bool:
    return type(value) is str and not find_vendor_markers(value)


def _normalize(ops: tuple[GraphEditOp, ...]) -> tuple[GraphEditOp, ...]:
    """Use the same allowlist for decoded JSON and directly constructed programs."""
    require(type(ops) is tuple and bool(ops), "empty or malformed ops")
    seen = set()
    for op in ops:
        require(isinstance(op, GraphEditOp) and type(op.layer) is str and type(op.field) is str
                and _neutral(op.reason), "invalid edit op")
        choices = SURVEY_CATALOG.get(op.layer, {}).get(op.field)
        require(choices is not None, "unknown edit layer or field")
        require(op.field not in seen, f"duplicate edit field {op.field}")
        seen.add(op.field)
        value = op.value
        # Python equality alone lets True pass as 1 and False pass as 0.
        if type(value) is tuple:
            require(all(type(v) in (int, str) for v in value), f"invalid stock or zone {op.field}")
        require(type(value) is type(choices[0]) and value in choices,
                f"invalid catalog value for {op.field}")
    return ops


def parse_edit_program(raw: dict, *, max_ops: int = 8) -> GraphEditProgram | None:
    """Decode a JSON object, failing the whole transaction on any invalid op."""
    if (type(max_ops) is not int or type(raw) is not dict
            or raw.keys() - {"ops", "rationale", "engineering_release"}
            or raw.get("engineering_release", False) is not False
            or not _neutral(raw.get("rationale", ""))
            or type(raw.get("ops")) is not list or not 1 <= len(raw["ops"]) <= max_ops):
        return None
    ops = []
    for row in raw["ops"]:
        if (type(row) is not dict or not {"layer", "field", "value"} <= row.keys()
                or row.keys() - {"layer", "field", "value", "reason"}
                or type(row["value"]) not in (str, int, bool, list, tuple)):
            return None
        ops.append(GraphEditOp(**row))
    try:
        return GraphEditProgram(_normalize(tuple(ops)), raw.get("rationale", ""))
    except ValueError:
        return None


def program_canonical_id(program: GraphEditProgram) -> str:
    """Hash the ordered edits. Changing explanatory text does not change the ID."""
    enforce_non_release(program.engineering_release, "V5 edit program")
    body = [dict(layer=op.layer, field=op.field, value=op.value) for op in _normalize(program.ops)]
    data = json.dumps(body, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return sha256(data.encode("utf-8")).hexdigest()


def _validate_graph(graph: Level3Graph) -> None:
    require(isinstance(graph, Level3Graph), "expected Level3Graph")
    require(graph.interface_lock is True, "boarding interface lock must stay enabled")
    require(_neutral(graph.name) and _neutral(graph.interface_override_reason)
            and not find_vendor_markers(encode(dsl.stock_record(graph)).decode("utf-8")), "non-neutral graph")
    require(type(graph.clash_clear_tower) is bool, "invalid tower clearance flag")
    # The legacy constructor falls back to Pratt on a malformed sequence.
    web = graph.web_topology
    if isinstance(web, dict):
        require(set(web) <= set(reconstruct.ZONE_NAMES), "unknown web zone")
    elif not isinstance(web, str):
        require(isinstance(web, (tuple, list)) and len(web) in (0, 3), "expected three web zones")
    for section in (graph.stay_section, graph.x_web_section):
        require(len(section) == 3 and all(type(x) is int for x in section)
                and 0 < 2 * section[2] < min(section[:2]), "invalid stock section")
    dsl.grammar(graph)  # Includes validate_level3, schedule, material and stock bindings.


def _apply_edit(graph: Level3Graph, op: GraphEditOp, obstacles) -> Level3Graph:
    field, value = op.field, op.value
    if field in PRIMITIVE_CATALOG["obstacle_clearance"]:
        from .obstacle_reconfig import _move_interface
        return _move_interface(graph, field, value, obstacles)
    if field == "kn_mm":
        return replace(graph, rails=replace(graph.rails, kn_mm=value, error=0.4 if value else 0.0))
    if field == "portal_width":
        return replace(graph, portal=replace(graph.portal, width=value))
    if field == "ballast":
        return _with_ballast(graph, value)
    if field in ("deck_walkway", "root_truss"):
        return dsl.rewrite_zone_material_and_joints(graph, field, value)[0]
    if field == "framing_mode" and value == "a_frame":
        # The T3 a_frame action has this exact native Level 3 realization.
        return replace(graph, framing_mode="haunched_root",
                       root_depth_delta_mm=graph.root_depth_delta_mm or 350)
    if field == "sway_zones" and not value:
        return replace(graph, sway_zones=(), sway_section=())
    return replace(graph, **{field: value})


def _trim_mass(parts) -> float:
    from ..elevation_v1.mechanistic_diagnosis import solid_properties
    return math.fsum(solid_properties(p)[0] * p["rho_t_mm3"] * 1000
                     for p in parts if p["kind"] == "trim ballast")


def _with_ballast(graph: Level3Graph, target_kg: int) -> Level3Graph:
    """Realize a minimum trim mass with identical whole layers at each tray."""
    if not target_kg:
        return replace(graph, ballast=0)
    _, shop = dsl.fabricate(replace(graph, ballast=1))
    kg_per_layer = _trim_mass(shop["parts"])
    require(kg_per_layer > 0, "missing ballast tray stock")
    return replace(graph, ballast=math.ceil(target_kg / kg_per_layer))


# Invalid stock, malformed contracts and failed native geometry gates must not
# promote a candidate to a solver. Dependency/import errors are not design data.
_PREFLIGHT_ERRORS = (ValueError, TypeError, ArithmeticError, KeyError, IndexError,
                     AttributeError, AssertionError, StopIteration, OSError)


def _contract_for(graph: Level3Graph, supplied, audit: dict) -> dict:
    from ..mfg.auto_envelope import floor_datum

    # Level3Graph has no editable floor. The standalone obstacle and CAD
    # consumers must reconstruct the very same datum as the normative shop.
    identity = dict(span_m=float(graph.bridge.span / 1000), rail_count=len(graph.rails.positions),
                    headroom_mm=floor_datum(graph.bindings()[0])["walkway_to_soffit_mm"])
    if supplied is None:
        contract = v4_norms.adjudicate_normative_contract(**identity)
    else:
        # Replay even a dataclass instance. A digest alone does not authenticate
        # a caller who changed the limits and then recomputed the digest.
        contract = v4_norms.NormativeDesignContract.from_dict(supplied)
    data = contract.to_dict()
    audit.update(contract_status=contract.status, contract_sha256=contract.contract_sha256,
                 pack_count=len(contract.standard_packs), standard_packs=data["standard_packs"],
                 conflicts=data["conflicts"], waivers=data["waivers"])
    if contract.status != "PASS":
        blocked = contract.conflicts or contract.waivers
        raise ValueError(f"{contract.status} " + ", ".join(
            f"{row['key']} ({row['code']})" for row in blocked))
    for key, actual in identity.items():
        require(contract.request[key] == actual, f"norm contract mismatch for {key}")
    return data


def _audit_stock(graph, layout, shop, contract, audit):
    """Compare measured values only. Factory and performance evidence stays unverified."""
    from ..m1_physics import ssot_audit
    from ..m1_physics.walkway_swept import portal
    from ..m4_facade.factory_evidence import measured_dimensions
    from ..mfg.walkability_gate import tray_audit

    parts = shop["parts"]
    gates = shop["norm_gates"]
    require(gates["normative_status"] == "PASS", "normative waiver required")
    passage = portal(parts)
    dimensions = measured_dimensions(parts, gates)
    transport = ssot_audit.audit_transport(parts, layout)
    flanges = ssot_audit.audit_flanges(parts)
    spacing = gates["minimum_bolt_spacing_mm"]
    params = dict(
        span_m=float(graph.bridge.span / 1000), rail_count=len(graph.rails.positions),
        rated_payload_kn=float(graph.rated_capacity_kn), park_wind_pa=float(graph.bridge.park_pa),
        headroom_mm=float(gates["walkway_to_soffit_mm"]),
        clear_width_min_mm=dimensions["clear_width_min_mm"],
        clear_width_max_mm=dimensions["clear_width_max_mm"],
        guard_height_mm=float(gates["min_guard_height_mm"]),
        kickplate_height_mm=float(gates["min_kickplate_mm"]),
        entrance_kickplate_height_mm=float(gates["min_entrance_kickplate_mm"]),
        guard_gap_mm=float(gates["max_midrail_gap_mm"]),
        bolt_hole_diameter_mm=next(2 * float(p["bores"][0][-1]) for p in parts
                                   if p["kind"] == "bolted splice flange"),
        bolt_end_distance_mm=float(spacing["end_mm"]), bolt_edge_distance_mm=float(spacing["edge_mm"]),
        bolt_pitch_mm=float(spacing["pitch_mm"]),
        wrench_clearance_mm=float(flanges["minimum_rib_to_wrench_gap_mm"]),
        transport_segments=transport["segment_lengths_mm"],
        safety_modules_summary=shop["safety_modules_summary"], engineering_release=False,
    )
    if dict(graph.zones)["deck_walkway"] == "6082-T6":
        params["al_checker_plate_mm"] = shop["thickness"]
    # Never combine the height of one ladder with the cage of the other.
    # The V4 trigger is inclusive, even at the exact threshold height.
    require(len(gates["ladders"]) == len(layout["sides"]) == 2, "incomplete ladder evidence")
    reports = {}
    for side, ladder in zip(layout["sides"], gates["ladders"]):
        observed = dict(params, ladder_present=True, ladder_height_mm=ladder["climb_mm"],
                        ladder_width_mm=ladder["width_mm"], ladder_rung_pitch_mm=ladder["rung_pitch_mm"],
                        cage_present=ladder["cage_start_mm"] is not None,
                        cage_start_height_mm=ladder["cage_start_mm"], cage_diameter_mm=ladder["cage_diameter_mm"])
        reports[side] = v4_norms.audit_design_against_contract(observed, contract)
    # Keep the native single-design audit intact, and retain both ladder traces.
    controlling = max(reports, key=lambda side: len(reports[side]["violations"]))
    audit.update(reports[controlling])
    audit.update(geometry=gates, transport=transport, portal=passage, dimensions=dimensions,
                 audited_side=controlling,
                 ladder_checks={side: [c for c in report["checks"] if c["key"].startswith(("ladder_", "cage_"))]
                                for side, report in reports.items()})
    require(not audit["request_mismatches"], "norm request identity mismatch")
    if audit["violations"]:
        raise ValueError("norm violations " + ", ".join(v["key"] for v in audit["violations"]))
    if graph.ballast:
        tray_audit(parts, layout["floor_mm"])
        audit.update(ballast_layers=graph.ballast, trim_mass_kg=_trim_mass(parts))
    audit["norm_preflight_ok"] = True


@lru_cache(maxsize=16384)
def _intersection_volume(first: bytes, second: bytes, depth: float):
    """Memoize the native operation on two exact, immutable world-space cuts."""
    return clash_guard._pair_volume(json.loads(first), json.loads(second), depth)


def _stock_clashes(parts):
    # Adjacent web edits renumber thousands of unchanged shop rows. Only the
    # inventory ID is irrelevant to the intersection volume. Rebuild the sweep,
    # scope and clash IDs every time. No geometry rounding or global patching.
    cuts = {}

    def cut(part):
        key = id(part)
        if key not in cuts:
            cuts[key] = encode({k: v for k, v in part.items() if k != "id"})
        return cuts[key]

    def volume(a, b, depth):
        return _intersection_volume(cut(a), cut(b), depth)

    return dsl.h.bind(clash_guard.check, _pair_volume=volume)(parts)


def _end_contacts(parts):
    from ..m1_physics import ssot_audit as sa

    # Native Level 3 lists the base vehicle. Extend the contact table locally
    # for the optional diaphragms, doublers and complete ballast assemblies.
    bearing = {
        "portal diaphragm": [{"root chord"}],
        "flange doubler": [{"root chord"}, {"portal base plate"}],
        "cheek doubler": [{"root chord"}],
        "tray stringer": [{"lower tie"}, {"ballast tray"}],
        "ballast tray": [{"tray stringer"}, {"trim ballast"}],
        "trim ballast": [{"trim ballast", "ballast tray"}, {"end stop"}, {"retainer angle web"}],
        "end stop": [{"ballast tray"}, {"trim ballast"}],
        "retainer angle web": [{"ballast tray"}, {"retainer angle cap"}],
        "retainer angle cap": [{"trim ballast"}, {"retainer angle web"}, {"hold down nut"}],
        "hold down bolt": [{"hold down head"}, {"hold down nut"}],
        "hold down head": [{"hold down bolt"}, {"ballast tray"}],
        "hold down nut": [{"hold down bolt"}, {"retainer angle cap"}],
    }
    if not any(p["kind"] in bearing for p in parts):
        return sa.audit_end_contacts(parts)

    class Contacts(sa._Contacts):
        check = dsl.h.bind(sa._Contacts.check, _PATCH_SEATS=sa._PATCH_SEATS | bearing,
                           _TUBE_SEATS=sa._TUBE_SEATS | {"tray joist": sa.CHORDS})

    return dsl.h.bind(sa.audit_end_contacts, _Contacts=Contacts)(parts)


def _geometry_preflight(graph, layout, parts, boxes, audit):
    from ..m1_physics import ssot_audit
    from .obstacle_reconfig import _physical_scene

    parts, site = _physical_scene(graph, layout, parts, boxes)
    ssot_audit.audit_crowding_and_artifacts(parts)
    ssot_audit.audit_stays(graph, layout, parts)
    ssot_audit.tower_finish(layout, parts)
    audit["access"] = ssot_audit.audit_access(graph, layout, parts + site)
    clash = audit["clash"] = _stock_clashes(parts)
    require(clash["zero_clash"], f"interference {clash['clashes'][:5]}")
    audit["running_gear"] = ssot_audit.running_gear(parts)
    audit["contacts"] = _end_contacts(parts)


def _cad_preflight(graph, layout=None, parts=None, contract=None, *, include_mates=False) -> dict:
    from ..m4_cad_sw.compiler import compile_level3_graph_to_sw_ir

    manifest = compile_level3_graph_to_sw_ir(graph, layout, parts, norm_contract=contract)
    summary = manifest.preflight_summary
    n = len(manifest.instances)
    # The native compiler builds a spanning tree. Verify that the emitted
    # edges themselves reach every instance from the one grounded datum.
    parents = {}
    for mate in manifest.mates:
        if mate.mate_type == "Fix":
            require(not parents and mate.component_a == manifest.datum_anchor_id, "invalid CAD datum")
            parents[mate.component_a] = None
        else:
            require(mate.mate_type == "Lock" and mate.component_a in parents
                    and mate.component_b not in parents, "disconnected CAD mate graph")
            parents[mate.component_b] = mate.component_a
    require(parents.keys() == {i.instance_id for i in manifest.instances}
            and summary["mate_counts"] == {"Fix": 1, "Lock": n - 1}
            and summary["connected_components"] == 1 and summary["zero_length_parts"] == 0
            and summary["interface_lock_verified"] and manifest.engineering_release is False
            and manifest.physics_sha256 is None, "invalid CAD manifest")
    result = dict(ok=True, valid=True, cad_preflight_ok=True, errors=[], error_count=0,
                  part_count=len(manifest.parts), instance_count=n, mate_count=len(manifest.mates),
                  mate_counts=summary["mate_counts"], connected_components=summary["connected_components"],
                  datum_anchor_id=manifest.datum_anchor_id, manifest_sha256=manifest.manifest_sha256,
                  cut_list_sha256=manifest.cut_list_sha256,
                  structural_graph_sha256=manifest.structural_graph_sha256,
                  mate_graph_sha256=sha256(encode(parents)).hexdigest(), engineering_release=False)
    if include_mates:
        result["mate_graph"] = parents
    return result


def _message(exc: Exception) -> str:
    detail = str(exc) or type(exc).__name__
    return detail if not find_vendor_markers(detail) else "non-neutral design input"


def verify_sw_compiler_ready(graph: Level3Graph) -> dict:
    """Compile offline. mate_graph maps each instance to its parent, with one null datum."""
    try:
        _validate_graph(graph)
        return _cad_preflight(graph, include_mates=True)
    except _PREFLIGHT_ERRORS as exc:
        return dict(ok=False, valid=False, cad_preflight_ok=False, errors=[_message(exc)], error_count=1,
                    part_count=0, instance_count=0, mate_count=0, mate_graph={}, connected_components=0,
                    engineering_release=False)


def compile_edit_program(base_graph: Level3Graph, program: GraphEditProgram, *,
                         norm_contract=None, obstacles=()) -> CompiledEditResult:
    """Compile atomically. A valid result is eligible for subsequent physics only."""
    from .obstacle_reconfig import _active_boxes, _evaluate_parts, _violations

    audit = dict(physics_cost=0, norm_preflight_ok=False, preflight_ok=False, engineering_release=False)
    obstacle_audit = dict(evaluated=False, engineering_release=False)
    applied = []
    stage = "program"
    try:
        require(isinstance(program, GraphEditProgram) and _neutral(program.rationale), "invalid program")
        enforce_non_release(program.engineering_release, "V5 edit program")
        ops = _normalize(program.ops)
        stage = "base graph"
        _validate_graph(base_graph)
        boxes = _active_boxes(base_graph, obstacles)
        stage = "norm contract"
        contract = _contract_for(base_graph, norm_contract, audit)
        graph = base_graph
        targets = None
        for op in ops:
            if op.field in PRIMITIVE_CATALOG["obstacle_clearance"] and op.value and targets is None:
                stage = "boarding interface lock"
                targets = _violations(graph, boxes)
            stage = f"edit {op.field}"
            graph = _apply_edit(graph, op, targets or ())
            applied.append(op)

        stage = "Level3 geometry"
        _validate_graph(graph)
        audit["interface"] = reconstruct.interface_audit(base_graph, graph)
        require(audit["interface"]["passed"], "boarding interface lock")
        stage = "norm and fabrication preflight"
        layout, shop = dsl.fabricate(graph, norm_contract=contract)
        _audit_stock(graph, layout, shop, contract, audit)
        for op in ops:
            if op.field == "ballast" and op.value:
                audit["ballast_target_kg"] = op.value
                require(audit["trim_mass_kg"] >= op.value, "insufficient trim mass")

        stage = "3D obstacle clearance"
        parts = shop["parts"]
        obstacle_audit = _evaluate_parts(parts, boxes)
        require(obstacle_audit["all_clear"], "clash in " + ", ".join(obstacle_audit["violating_zones"]))
        stage = "physical geometry"
        _geometry_preflight(graph, layout, parts, boxes, audit)
        stage = "CAD preflight"
        audit["cad"] = _cad_preflight(graph, layout, parts, contract)
        require(audit["contacts"]["checked_parts"] == audit["cad"]["instance_count"],
                "physical contact and CAD inventories differ")
        audit["preflight_ok"] = True
    except _PREFLIGHT_ERRORS as exc:
        return CompiledEditResult(False, None, tuple(applied), f"{stage}: {_message(exc)}",
                                  audit, obstacle_audit, False)
    return CompiledEditResult(True, graph, tuple(applied), None, audit, obstacle_audit, True)
