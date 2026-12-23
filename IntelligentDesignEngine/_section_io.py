"""Strict readers for Wave 2D polygon annotations and straight ASCII DXF entities."""
from __future__ import annotations

import csv
import io
import math
import re
from collections import defaultdict
from typing import Any, Iterable

Point = tuple[float, float]
Segment = tuple[Point, Point]
Json = dict[str, Any]
Tags = list[tuple[int, str]]
UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0}
SIDES = ("left", "right")
EPS = 1e-6


def number(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError("缺数值或数值类型错误")
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("坐标与尺寸必须有限")
    return x


def positive(value: Any) -> float:
    x = number(value)
    if x <= 0:
        raise ValueError("尺度和长度必须大于零")
    return x


def point(value: Iterable[float]) -> Point:
    x, y = value
    return number(x), number(y)


def near(a: Point, b: Point) -> bool:
    return math.dist(a, b) <= EPS


def edges(points: tuple[Point, ...] | list[Point]) -> list[Segment]:
    return list(zip(points, points[1:] + points[:1], strict=True))


def read_csv(text: str) -> Json:
    """Indices refer to outgoing edges. Never join disjoint contours at x=0."""
    reader = csv.DictReader(io.StringIO(text))
    fields = "kind unit rail_mid_x soffit_y role id index x y zone support".split()
    if not reader.fieldnames or not set(fields).issubset(reader.fieldnames):
        raise ValueError("CSV 缺少逐边标注或基准列")
    groups: dict[tuple[str, str], dict[int, tuple[Point, str]]] = defaultdict(dict)
    supports: Json = {}
    datums: set[tuple[str, str, float, float]] = set()
    for row in reader:
        if None in row or any(row[k] is None for k in fields):
            raise ValueError("CSV 列数异常")
        datums.add((row["kind"], row["unit"], number(row["rail_mid_x"]), number(row["soffit_y"])))
        key = row["role"], row["id"]
        idx = int(row["index"])
        if idx in groups[key] or key[0] not in {"bridge", "obstacle"}:
            raise ValueError("轮廓编号重复或角色未知")
        groups[key][idx] = (point((row["x"], row["y"])), row["zone"])
        for side in filter(None, re.split(r"[|;/]", row["support"])):
            if side not in SIDES or side in supports or key[0] != "bridge":
                raise ValueError("挂轨支承标注冲突")
            supports[side] = {"contour_id": key[1], "edge": idx}
    if len(datums) != 1 or set(supports) != set(SIDES):
        raise ValueError("CSV 应有唯一基准及左右支承")
    kind, unit, mid, y = datums.pop()
    data: Json = dict(kind=kind, unit=unit, rail_mid_x=mid, soffit_y=y,
                      contours=[], obstacles=[], rail_supports=supports)
    for (role, label), group in groups.items():
        if set(group) != set(range(len(group))):
            raise ValueError("轮廓索引必须从零连续编号")
        vertices, zones = zip(*(group[i] for i in range(len(group))), strict=True)
        data["contours" if role == "bridge" else "obstacles"].append(
            dict(id=label, vertices=vertices, zones=zones))
    return data


def _single(tags: Tags, code: int, default: str | None = None) -> str:
    values = [v for k, v in tags if k == code]
    if not values and default is not None:
        return default
    if len(values) != 1:
        raise ValueError(f"DXF 组码 {code} 缺失或重复")
    return values[0]


def _entities(text: str) -> tuple[str, list[tuple[str, Tags]]]:
    lines = text.strip().splitlines()
    if len(lines) % 2:
        raise ValueError("DXF 组码未成对")
    tags = [(int(k), v.strip()) for k, v in zip(lines[::2], lines[1::2], strict=True)]
    unit_ix, = [i for i, pair in enumerate(tags) if pair == (9, "$INSUNITS")]
    code, value = tags[unit_ix + 1]
    if code != 70 or value not in {"4", "5", "6"}:
        raise ValueError("DXF 必须明确 mm、cm 或 m")
    start, = [i + 2 for i in range(len(tags)-1) if tags[i:i+2] == [(0, "SECTION"), (2, "ENTITIES")]]
    stop = tags.index((0, "ENDSEC"), start)
    tracks: list[tuple[str, Tags]] = []
    for k, v in tags[start:stop]:
        if k == 0:
            tracks.append((v.upper(), []))
        elif k != 999:
            tracks[-1][1].append((k, v))
    return {"4": "mm", "5": "cm", "6": "m"}[value], tracks


def _path(name: str, tags: Tags) -> tuple[list[Point], bool]:
    for k, v in tags:
        if k in {30, 31, 38, 39, 40, 41, 42, 43, 210, 220} and number(v) != 0:
            raise ValueError("仅接收零厚度平面直线段，拒绝弧段、宽线及非平面输入")
        if k == 230 and number(v) != 1:
            raise ValueError("DXF 非标准法向")
    if name in {"POINT", "LINE"}:
        return ([(number(_single(tags, 10+i)), number(_single(tags, 20+i)))
                 for i in range(1 if name == "POINT" else 2)], False)
    if name != "LWPOLYLINE":
        raise ValueError(f"尚不支持的 DXF 实体 {name}")
    coords = [(k, number(v)) for k, v in tags if k in {10, 20}]
    count = int(_single(tags, 90))
    if [k for k, _ in coords] != [10, 20] * count or count < 2:
        raise ValueError("DXF 顶点计数或坐标次序错误")
    pts = [(a[1], b[1]) for a, b in zip(coords[::2], coords[1::2], strict=True)]
    closed = bool(int(_single(tags, 70, "0")) & 1)
    if near(pts[0], pts[-1]):
        pts.pop()
        closed = True
    return pts, closed


def _rings(segments: list[Segment]) -> list[list[Point]]:
    """Reconstruct unoriented cycles. Branches, gaps and duplicates are errors."""
    remaining = segments.copy()
    result: list[list[Point]] = []
    while remaining:
        a, b = remaining.pop(0)
        chain = [a, b]
        while not near(chain[-1], chain[0]):
            next_steps = [(i, end) for i, (p, q) in enumerate(remaining)
                          for start, end in ((p, q), (q, p)) if near(start, chain[-1])]
            if len(next_steps) != 1:
                raise ValueError("LINE 轮廓开口、重边或分叉")
            index, nxt = next_steps[0]
            remaining.pop(index)
            chain.append(nxt)
        result.append(chain[:-1])
    return result


def read_dxf(text: str, *, kind: str | None, rail_mid_x: float | None, soffit_y: float | None) -> Json:
    unit, entities = _entities(text)
    datum: tuple[str, Point] | None = None
    markers: list[tuple[str, Segment]] = []
    rings: list[tuple[str, list[Point]]] = []
    segments: dict[str, list[Segment]] = defaultdict(list)
    for name, tags in entities:
        layer = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), _single(tags, 8, "0"))
        upper = layer.upper()
        if name in {"TEXT", "MTEXT", "DIMENSION"} and not upper.startswith(("BRIDGE_", "OBSTACLE_")):
            continue
        points, closed = _path(name, tags)
        if upper.startswith("DATUM_") and name == "POINT" and datum is None:
            datum = (layer[6:].lower(), points[0])
        elif upper.startswith(("SURF_", "RAIL_")):
            if len(points) != 2 or closed:
                raise ValueError("标注必须对应单条出边")
            markers.append((upper, (points[0], points[1])))
        elif name == "POINT":
            raise ValueError("重复基准或未知点")
        elif closed:
            rings.append((layer, points))
        else:
            segments[layer].extend(zip(points[:-1], points[1:], strict=True))
    for layer, lines in segments.items():
        rings.extend((layer, pts) for pts in _rings(lines))
    if datum:
        if ((kind and kind != datum[0]) or (rail_mid_x is not None and number(rail_mid_x) != datum[1][0])
                or (soffit_y is not None and number(soffit_y) != datum[1][1])):
            raise ValueError("外部参数与 DXF 基准冲突")
        kind, (rail_mid_x, soffit_y) = datum
    elif rail_mid_x is None or soffit_y is None:
        raise ValueError("普通 DXF 需明示轨道中线和梁底基准")
    data: Json = dict(unit=unit, kind=kind or "polyline", rail_mid_x=rail_mid_x, soffit_y=soffit_y,
                      contours=[], obstacles=[], rail_supports={})
    annotated = bool(markers or datum)
    for layer, pts in rings:
        obstacle = layer.upper().startswith("OBSTACLE_")
        is_bridge = layer.upper().startswith("BRIDGE_")
        if annotated and not (obstacle or is_bridge):
            raise ValueError("带标注 DXF 的实体缺少角色")
        group = data["obstacles" if obstacle else "contours"]
        label = layer.split("_", 1)[1] if (obstacle or is_bridge) else f"{layer}_{len(group)}"
        group.append(dict(id=label, vertices=pts, zones=["" if annotated else "unclassified"] * len(pts)))
    for marker, (u, v) in markers:
        hits = [(c, i) for c in data["contours"] for i, (a, b) in enumerate(edges(c["vertices"]))
                if (near(u, a) and near(v, b)) or (near(v, a) and near(u, b))]
        if len(hits) != 1:
            raise ValueError("DXF 标注无法唯一匹配实体出边")
        contour, index = hits[0]
        tag = marker[5:].lower()
        if marker.startswith("SURF_") and not contour["zones"][index]:
            contour["zones"][index] = tag
        elif marker.startswith("RAIL_") and tag in SIDES and tag not in data["rail_supports"]:
            data["rail_supports"][tag] = dict(contour_id=contour["id"], edge=index)
        else:
            raise ValueError("DXF 出边或挂轨重复标注")
    if annotated and set(data["rail_supports"]) != set(SIDES):
        raise ValueError("DXF 缺挂轨出边")
    return data
