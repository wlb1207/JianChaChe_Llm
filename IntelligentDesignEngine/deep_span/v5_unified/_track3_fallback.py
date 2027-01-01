"""Small Stage 1 adapter for an isolated checkout without the shared grammar."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np

from ..m1_physics import graph_dsl as dsl
from ..m4_cad_sw.compiler import _part_bounds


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
    clearance_margin_mm: float = 60.0


_FIELDS = {
    "material": {"root_truss", "deck_walkway"},
    "section": {"root", "outer", "web", "tie"},
    "topology": {"framing_mode", "root_depth_delta_mm", "web_topology", "portal_stays"},
    "clearance": {"clash_clear_tower", "tower_width_mm"},
}


def parse_edit_program(raw, *, max_ops=8):
    if (not isinstance(raw, dict) or raw.get("engineering_release", False) is not False
            or not isinstance(raw.get("ops"), (tuple, list)) or len(raw["ops"]) > max_ops):
        return None
    try:
        ops = tuple(GraphEditOp(**op) for op in raw["ops"])
        if (len({op.field for op in ops}) != len(ops)
                or any(op.field not in _FIELDS[op.layer] for op in ops)):
            return None
        return GraphEditProgram(ops, raw.get("rationale", ""))
    except (TypeError, KeyError):
        return None


def compile_edit_program(base_graph, program, *, norm_contract=None, obstacles=()):
    if program.engineering_release is not False or (norm_contract and norm_contract["status"] != "PASS"):
        raise ValueError("blocked edit")
    graph, changes = base_graph, {}
    for op in program.ops:
        if op.field not in _FIELDS[op.layer]:
            raise ValueError("unsupported edit")
        if op.layer == "material":
            graph, _ = dsl.rewrite_zone_material_and_joints(graph, op.field, op.value)
        else:
            changes[op.field] = tuple(op.value) if isinstance(op.value, list) else op.value
    graph, _ = dsl.rewrite(graph, "stage1", **changes)
    return dict(graph=graph, passed=evaluate_3d_obstacles(graph, obstacles)["passed"],
                engineering_release=False)


@lru_cache(maxsize=64)
def _bounds(graph):
    _, shop = dsl.fabricate(graph)
    parts = [p for p in shop["parts"] if p["group"][:2] not in ("10", "11")]
    lo, hi = np.array([_part_bounds(p) for p in parts]).transpose(1, 0, 2)
    return lo, hi, [(p["id"], p["kind"]) for p in parts]


def evaluate_3d_obstacles(graph, obstacles):
    """Conservative distances to individual 3D part boxes, including trimmed ends."""
    checks = []
    for box in obstacles:
        a = np.array([box.x_min_mm, box.y_min_mm, box.z_min_mm])
        b = np.array([box.x_max_mm, box.y_max_mm, box.z_max_mm])
        if (not np.isfinite([*a, *b, box.clearance_margin_mm]).all()
                or (a >= b).any() or box.clearance_margin_mm < 0):
            raise ValueError("invalid obstacle box")
        lo, hi, ids = _bounds(graph)
        axes = np.maximum(a - hi, lo - b)
        gaps = np.linalg.norm(np.maximum(axes, 0), axis=1)
        i = int(gaps.argmin())
        checks.append(dict(name=box.name, zone=box.zone, nearest_part=ids[i][0], kind=ids[i][1],
                           clearance_mm=float(gaps[i]), required_mm=box.clearance_margin_mm,
                           passed=bool(gaps[i] >= box.clearance_margin_mm and not (axes[i] < 0).all())))
    return dict(passed=all(c["passed"] for c in checks), checks=checks,
                method="per_part_aabb_lower_bound", engineering_release=False)


def synthesize_obstacle_avoidance_ops(graph, obstacles):
    conflicts = {c["zone"] for c in evaluate_3d_obstacles(graph, obstacles)["checks"] if not c["passed"]}
    ops = []
    if conflicts & {"right_tower_under", "left_side"}:
        if graph.tower_width_mm > 1200.:
            ops.append(GraphEditOp("clearance", "tower_width_mm", 1200.0))
        if not graph.clash_clear_tower:
            ops.append(GraphEditOp("clearance", "clash_clear_tower", True))
    if "midspan_under" in conflicts and graph.portal_stays != "none":
        ops.append(GraphEditOp("topology", "portal_stays", "none"))
    return tuple(ops)
