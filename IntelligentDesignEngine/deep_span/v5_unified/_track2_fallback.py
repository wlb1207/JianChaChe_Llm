"""Stage-one subset of V5-UNIFIED-CONTRACT-1 for an isolated checkout only.

No substitute physics. Writes go to immutable Level3Graph copies. The temporary
obstacle model is a conservative end-tower envelope for the surveyed cable runs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from itertools import product
from math import dist, isfinite, prod
from types import SimpleNamespace
from typing import Any

from ..l4_benchmark.llm_budget_guard import checked_json, digest
from ..m1_physics import graph_dsl as dsl
from ..m2_core.active_mf_agent import T3_ACTIONS
from ..m4_facade import UnifiedChiefFacade

ALL_27_WEB_TOPOLOGIES = tuple(product(("warren", "x_brace", "k_brace"), repeat=3))
SECTIONS = ("root", "mid", "outer", "leg", "tie", "web", "stay_section")
PRIMITIVE_CATALOG = {
    "topology": dict(framing_mode=("uniform", "haunched_root", "fish_belly"),
                     web_topology=ALL_27_WEB_TOPOLOGIES, root_depth_delta_mm=(0, 180, 300, 350),
                     portal_stays=("none", "transverse_x", "longitudinal_z", "spatial_xz"),
                     ramp_pitch_mm=(1050, 1200, 1250, 1350, 1500),
                     bottom=("landing", "all"), sway_bays=(0, 4, 12, 100),
                     sway_zones=((), ("root", "mid", "outer")),
                     bottom_zones=((), ("root", "mid", "outer"))),
    "support": dict(kn_mm=(10, 15, 25, 40, 50, 80), tower_width_mm=(1050, 1150, 1200, 1300, 1500)),
    "section": {k: tuple(sorted({v for _, field, v in T3_ACTIONS.values() if field == k}))
                for k in SECTIONS},
    "material": dict(root_truss=("Q355B", "Q460C"), deck_walkway=("Q355B", "6082-T6")),
}


@dataclass(frozen=True)
class GraphEditOp:
    layer: str
    field: str
    value: Any
    reason: str = ""


@dataclass(frozen=True)
class GraphEditProgram:
    ops: tuple[GraphEditOp, ...]
    rationale: str = ""
    engineering_release: bool = False


@dataclass(frozen=True)
class ObstacleBox3D:
    name: str
    zone: str
    x_min_mm: float
    x_max_mm: float
    y_min_mm: float
    y_max_mm: float
    z_min_mm: float
    z_max_mm: float
    clearance_margin_mm: float = 60.


def space_cardinality():
    return prod(len(v) for fields in PRIMITIVE_CATALOG.values() for v in fields.values())


def program_canonical_id(program):
    return digest(sorted((op.layer, op.field, op.value) for op in program.ops))


def parse_edit_program(raw, *, max_ops=8):
    try:
        if (type(raw) is not dict or raw.keys() - {"ops", "rationale", "engineering_release"}
                or raw.get("engineering_release", False) is not False
                or not isinstance(raw["ops"], (list, tuple)) or not 1 <= len(raw["ops"]) <= max_ops):
            return None
        checked_json(raw)
        ops = []
        for item in raw["ops"]:
            op = GraphEditOp(**item)
            options = PRIMITIVE_CATALOG[op.layer][op.field]
            value = tuple(op.value) if isinstance(op.value, list) else op.value
            if (type(value) is bool or value not in options or not isinstance(op.reason, str)
                    or any(prev.field == op.field for prev in ops)):
                return None
            ops.append(replace(op, value=value))
        if isinstance(raw.get("rationale", ""), str):
            return GraphEditProgram(tuple(ops), raw.get("rationale", ""))
    except (TypeError, KeyError, ValueError):
        pass
    return None


def evaluate_3d_obstacles(graph, obstacles):
    b, hits = graph.bridge, []
    for o in obstacles:
        # Surveyed ducts occupy the outer post's elevation on one truss plane.
        # The tower footprint starts 400 mm beyond the outermost surveyed edge.
        if o.zone not in ("right_tower_under", "left_tower_under"):
            raise ValueError("Unsupported isolation obstacle zone")
        side = 1 if o.zone.startswith("right") else -1
        face = max([side*b.offset + b.span/2] + [side*x for ring in b.obstacles for x, _ in ring])
        x = side*(face + 400)
        lo, hi = sorted((x, x + side*graph.tower_width_mm))
        tube = ((lo, hi), (b.height-3000, b.height+max(b.barriers)+1200), (-750, 750))
        box = ((o.x_min_mm, o.x_max_mm), (o.y_min_mm, o.y_max_mm), (o.z_min_mm, o.z_max_mm))
        if (not all(isfinite(a) and isfinite(d) and a < d for a, d in box)
                or not isfinite(o.clearance_margin_mm) or o.clearance_margin_mm < 0):
            raise ValueError("Invalid surveyed obstacle")
        gaps = [max(a-d, c-bb) for (a, bb), (c, d) in zip(tube, box, strict=True)]
        gap = dist([max(0, v) for v in gaps], (0, 0, 0)) if max(gaps) > 0 else max(gaps)
        margin = gap - o.clearance_margin_mm
        hits.append(dict(name=o.name, margin_mm=margin, passed=margin >= 0))
    return dict(passed=all(h["passed"] for h in hits), checks=hits, method="static_tower_envelope_3d",
                min_margin_mm=min((h["margin_mm"] for h in hits), default=None), engineering_release=False)


def synthesize_obstacle_avoidance_ops(graph, obstacles):
    if not evaluate_3d_obstacles(graph, obstacles)["passed"]:
        for width in (1150, 1050):
            if evaluate_3d_obstacles(replace(graph, tower_width_mm=width), obstacles)["passed"]:
                return (GraphEditOp("support", "tower_width_mm", width, "缩短端塔外伸，避让电缆槽"),)
    return ()


def compile_edit_program(base_graph, program, *, norm_contract=None, obstacles=()):
    from .dual_loop import norm_screen
    out = SimpleNamespace(valid=False, graph=None, applied_ops=(), pruned_reason="invalid_program",
                          norm_audit={}, obstacle_audit={}, cad_preflight_ok=False, engineering_release=False)
    if not isinstance(program, GraphEditProgram) or parse_edit_program(asdict(program)) is None:
        return out
    try:
        values, zones = {}, dict(base_graph.zones)
        for op in program.ops:
            k, v = op.field, tuple(op.value) if isinstance(op.value, list) else op.value
            if k == "kn_mm":
                values["rails"] = replace(base_graph.rails, kn_mm=v, error=.4)
            elif op.layer == "material":
                zones[k] = v
            else:
                values[k] = v
        g = replace(base_graph, **values, zones=tuple(zones.items()))
        if g.zones != base_graph.zones:
            g = replace(g, joints=dsl.schedule(g))
        if g == base_graph or (g.framing_mode == "uniform") != (g.root_depth_delta_mm == 0):
            return out
        out.norm_audit = norm_screen(g, norm_contract)
        out.obstacle_audit = evaluate_3d_obstacles(g, obstacles)
        out.cad_preflight_ok = UnifiedChiefFacade().assess_cad_support_domain(g).supported_by_sw_compiler
        if not (out.norm_audit["admissible"] and out.obstacle_audit["passed"] and out.cad_preflight_ok):
            out.pruned_reason = "norm_obstacle_or_geometry"
            return out
        out.valid, out.graph, out.applied_ops, out.pruned_reason = True, g, program.ops, ""
    except (ValueError, KeyError, TypeError, AssertionError):
        out.pruned_reason = "invalid_geometry"
    return out
