"""Vector-first bridge profiles in mm. Coordinates are positive right/up about the rail datum."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from ._section_io import EPS, SIDES, UNITS, Point, Segment, edges, near, number, point, positive, read_csv, read_dxf

Json = dict[str, Any]
TIER_1 = "TIER_1_MOTHER_FAMILY"
TIER_2 = "TIER_2_CUSTOM_STEP_NONSTANDARD"
TIER_3 = "TIER_3_OUT_OF_FAMILY_OOD"
OOD = "OOD_REJECTED"
INCOMPLETE = "INPUT_INCOMPLETE"
CLASH = "GEOMETRY_INFEASIBLE_WITHIN_SCOPE"
# Only these exact research profiles inherit gauge and P35 datum from the 2D report.
WAVE2D = {
    "b0c2d13e5f6ca183ad702ae7ff7a095895caf83511906cde2764535c2bd45dc7",
    "5972873169844702165e0293b78146e2ded4cc72ac556dfdebf72721d870a13d",
    "627acd0b35155abaa8b45bc73bcb5cb91d94268f957e5af931d59dfe75381f47",
    "231b54d3a1b3f226929361fb9faf923adfca045ce3303ebd4095dd3425bb16fb",
}
SHOULDER_MM = 1870.0  # (7940 - 4200)/2 from the P35 plan
TOWER_OUTSET_MM = 400.0  # 2D study layout, including a 100 mm half-width
TOWER_HALF_MM = 100.0
NOMINAL_ANGLE = 32.0
ANGLE_DOMAIN = (30.0, 45.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class ImageOverlayConfirmation:
    source_kind: str = "image"
    confirmed: bool = False
    scale_mm_per_px: float | None = None
    soffit_y: float | None = None
    rail_centers: tuple[float, float] | None = None
    rail_gauge_mm: float | None = None
    rail_mid_x: float | None = None
    kind: str = ""
    contours: Sequence[Json] = ()
    rail_supports: Mapping[str, Json] = field(default_factory=dict)
    obstacles: Sequence[Json] | None = None
    unit: str = "px"
    y_axis: str = "up"

    def parse(self, **kwargs: Any) -> BridgeSectionEnvelope:
        return parse_section(self, **kwargs)


@dataclass(frozen=True, slots=True)
class Contour:
    id: str
    vertices: tuple[Point, ...]
    zones: tuple[str, ...]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        xs, ys = zip(*self.vertices, strict=True)
        return min(xs), min(ys), max(xs), max(ys)


@dataclass(frozen=True, slots=True)
class BridgeSectionEnvelope:
    status: str
    reasons: tuple[str, ...] = ()
    source: str = ""
    source_sha256: str = ""
    source_kind: str = ""
    kind: str = ""
    datum_basis: str = ""
    scale_mm_per_px: float | None = None
    soffit_y: float | None = None
    rail_mid_x: float | None = None
    deck_total_width_mm: float | None = None
    bottom_width_mm: float | None = None
    bottom_segments_mm: tuple[tuple[float, float], ...] = ()
    girder_height_mm: float | None = None
    rail_gauge_mm: float | None = None
    walkway_to_soffit_mm: float | None = None
    left_rail_elevation_mm: float | None = None
    right_rail_elevation_mm: float | None = None
    support_edges: tuple[tuple[str, int], ...] = ()
    left_arm_mm: float | None = None
    right_arm_mm: float | None = None
    obstacle_height_mm: float | None = None
    contours: tuple[Contour, ...] = ()
    obstacles: tuple[Contour, ...] = ()
    obstacle_envelopes: tuple[tuple[float, ...], ...] = ()
    guardrail_envelopes: tuple[tuple[float, ...], ...] = ()
    wind_nose_envelopes: tuple[tuple[float, ...], ...] = ()
    angle_range_deg: tuple[float, float] | None = None
    nominal_angle_deg: float = NOMINAL_ANGLE
    recommended_angle_deg: float | None = None
    locked_angle_deg: float | None = None
    clearance_mm: float | None = None
    min_clearance_mm: float = 150
    guard_height_mm: float = 1200
    brace_topology: str = "standard"
    applicability_tier: str | None = None
    cad_route: str | None = None
    cad_verified: bool = field(default=False, init=False)
    engineering_release: bool = field(default=False, init=False)

    def to_dict(self) -> Json:
        return asdict(self)


def _cross(a: Point, b: Point, c: Point) -> float:
    return (b[0]-a[0]) * (c[1]-a[1]) - (b[1]-a[1]) * (c[0]-a[0])


def _intersects(s: Segment, t: Segment) -> bool:
    a, b = s
    c, d = t
    return (all(max(min(a[j], b[j]), min(c[j], d[j])) <= min(max(a[j], b[j]), max(c[j], d[j])) + EPS
                for j in (0, 1))
            and _cross(a, b, c) * _cross(a, b, d) <= 0
            and _cross(c, d, a) * _cross(c, d, b) <= 0)


def _inside(p: Point, poly: Contour) -> bool:
    x, y = p
    return sum((a[1] > y) != (b[1] > y) and
               x < (b[0]-a[0]) * (y-a[1]) / (b[1]-a[1]) + a[0]
               for a, b in edges(poly.vertices)) % 2 == 1


def _contour(raw: Json, mid: float, y: float, scale: float, obstacle: bool) -> Contour:
    pts = tuple(((x-mid)*scale, (h-y)*scale) for x, h in map(point, raw["vertices"]))
    if len(pts) > 1 and near(pts[0], pts[-1]):
        pts = pts[:-1]
    zones = ("",)*len(pts) if obstacle else tuple(raw["zones"])
    if (not isinstance(raw["id"], str) or not raw["id"].strip() or len(pts) < 3 or len(zones) != len(pts)
            or (not obstacle and any(z not in {"soffit", "web", "wing_soffit", "skip", "unclassified"}
                                     for z in zones))):
        raise ValueError("轮廓标识、顶点数或逐边分区不完整")
    segs = edges(pts)
    area = sum(_cross((0, 0), a, b) for a, b in segs)
    if not math.isfinite(area) or abs(area) <= EPS or any(near(a, b) for a, b in segs):
        raise ValueError("轮廓退化或含零长边")
    for i, seg in enumerate(segs):
        if any(_intersects(seg, segs[j]) for j in range(i+2, len(segs)) if i or j != len(segs)-1):
            raise ValueError("闭合轮廓自交")
    return Contour(raw["id"], pts, zones)


def _support(polys: tuple[Contour, ...], x: float, ref: Json | None) -> tuple[str, int, float]:
    hits: list[tuple[str, int, float]] = []
    for poly in polys:
        for i, (a, b) in enumerate(edges(poly.vertices)):
            if min(a[0], b[0])+EPS < x < max(a[0], b[0])-EPS:
                y = a[1] + (b[1]-a[1])*(x-a[0])/(b[0]-a[0])
                hits.append((poly.id, i, y))
    if not hits:
        raise ValueError("挂轨竖线未穿过可用支承边内部")
    label, index, y = min(hits, key=lambda hit: hit[2])
    if ref is not None and (type(ref["edge"]) is not int or (ref["contour_id"], ref["edge"]) != (label, index)):
        raise ValueError("标注支承边与轨距或梁底不一致")
    poly = next(p for p in polys if p.id == label)
    if poly.zones[index] not in {"soffit", "unclassified"}:
        raise ValueError("支承边不在梁底面")
    return label, index, y


def _consistent(*values: Any) -> float:
    numbers = [number(v) for v in values if v is not None]
    if not numbers or max(numbers) - min(numbers) > EPS:
        raise ValueError("轨距、尺度或基准缺失或冲突")
    return numbers[0]


def _wind_noses(poly: Contour) -> tuple[tuple[float, float, float, float], ...]:
    """Clip overhanging lips outside the two endpoints of the highest deck edge."""
    top = poly.bounds[3]
    deck = [x for x, y in poly.vertices if abs(y-top) <= EPS]
    result = []
    for sign, cut in ((-1, min(deck)), (1, max(deck))):
        lip = [(x, y) for x, y in poly.vertices if sign*(x-cut) > EPS]
        if not lip:
            continue
        for (x, y), (u, v) in edges(poly.vertices):
            if (x-cut)*(u-cut) <= 0 and abs(x-u) > EPS:
                lip.append((cut, y+(v-y)*(cut-x)/(u-x)))
        xs, ys = zip(*lip, strict=True)
        result.append((min(xs), min(ys), max(xs), max(ys)))
    return tuple(result)


def _profile(data: Json, source_kind: str, source: str, digest: str,
             gauge: float | None, height: float | None) -> BridgeSectionEnvelope:
    overlay = source_kind in {"drawing", "image"}
    if overlay and (data.get("confirmed") is not True or data.get("y_axis", "up") != "up"
                    or not data.get("kind") or data.get("obstacles") is None
                    or set(data.get("rail_supports", {})) != set(SIDES)):
        raise ValueError("叠图须人工确权桥型、向上纵轴、障碍物清单与左右支承")
    if source_kind not in {"drawing", "image", "dxf", "csv", "parametric", "vector"}:
        raise ValueError("未知的断面来源")
    unit = data.get("unit", "px" if overlay else "mm")
    if unit not in (set(UNITS) | ({"px"} if overlay else set())):
        raise ValueError("未知坐标单位")
    scale = positive(_consistent(data.get("scale_mm_per_px"), data.get("scale"))) if overlay else UNITS[unit]
    soffit = number(data["soffit_y"])
    centers = data.get("rail_centers")
    mid, measured = data.get("rail_mid_x"), None
    if centers is not None:
        left, right = point(centers)
        measured = positive((right-left)*scale)
        mid = _consistent(mid, (left+right)/2)
    if overlay and measured is None and data.get("rail_gauge_mm") is None:
        raise ValueError("叠图缺少已确认的轨距与中线或两轨中心")
    mid = number(mid)
    known = digest in WAVE2D
    gauge = positive(_consistent(gauge, measured, data.get("rail_gauge_mm"), 4200 if known else None))
    h = [v for v in (height, data.get("walkway_to_soffit_mm"), 2000 if known else None) if v is not None]
    walkway = positive(_consistent(*h)) if h else None
    contours = tuple(_contour(c, mid, soffit, scale, False) for c in data["contours"])
    obstacles = tuple(_contour(c, mid, soffit, scale, True) for c in data["obstacles"])
    if not contours or len({c.id for c in contours + obstacles}) != len(contours + obstacles):
        raise ValueError("桥体缺失或轮廓编号重复")
    for i, poly in enumerate(contours):
        for other in contours[i+1:]:
            if (_inside(poly.vertices[0], other) or _inside(other.vertices[0], poly)
                    or any(_intersects(s, t) for s in edges(poly.vertices) for t in edges(other.vertices))):
                raise ValueError("桥体交叠或嵌套")
    refs = data.get("rail_supports", {})
    if refs and set(refs) != set(SIDES):
        raise ValueError("左右挂轨支承缺项")
    supports = [_support(contours, sign*gauge/2, refs.get(side))
                for side, sign in zip(SIDES, (-1, 1), strict=True)]
    bottoms: list[tuple[float, float]] = []
    for c in contours:
        for (a, b), zone in zip(edges(c.vertices), c.zones, strict=True):
            if zone == "soffit" or (zone == "unclassified" and abs(a[1]-c.bounds[1]) < EPS
                                    and abs(b[1]-a[1]) < EPS):
                bottoms.append((min(a[0], b[0]), max(a[0], b[0])))
    if not bottoms:
        raise ValueError("缺少底板或肋底边")
    x0, y0 = min(c.bounds[0] for c in contours), min(c.bounds[1] for c in contours)
    x1, y1 = max(c.bounds[2] for c in contours), max(c.bounds[3] for c in contours)
    outer = contours + obstacles
    guards = tuple(c.bounds for c in obstacles if any(s in c.id.lower()
                    for s in ("guard", "rail", "barrier", "护栏", "屏障")))
    noses = tuple(box for c in contours if data["kind"] == "streamlined" or "nose" in c.id.lower()
                  or "风嘴" in c.id for box in _wind_noses(c))
    noses += tuple(c.bounds for c in obstacles if any(k in c.id.lower() for k in ("nose", "lip", "风嘴")))
    return BridgeSectionEnvelope(
        "OK", source=source, source_sha256=digest, source_kind=source_kind, kind=data["kind"],
        datum_basis="docs/wave2_2d_complex_profiles.md" if known else "explicit",
        scale_mm_per_px=scale if overlay else None, rail_mid_x=mid, soffit_y=soffit,
        deck_total_width_mm=x1-x0, bottom_width_mm=sum(b-a for a, b in bottoms),
        bottom_segments_mm=tuple(sorted(bottoms)), girder_height_mm=y1-y0, rail_gauge_mm=gauge,
        walkway_to_soffit_mm=walkway, left_rail_elevation_mm=supports[0][2],
        right_rail_elevation_mm=supports[1][2], support_edges=tuple((s[0], s[1]) for s in supports),
        left_arm_mm=-min(c.bounds[0] for c in outer)-gauge/2+TOWER_OUTSET_MM,
        right_arm_mm=max(c.bounds[2] for c in outer)-gauge/2+TOWER_OUTSET_MM,
        obstacle_height_mm=max((c.bounds[3]-c.bounds[1] for c in obstacles), default=0.0),
        contours=contours, obstacles=obstacles, obstacle_envelopes=tuple(c.bounds for c in obstacles),
        guardrail_envelopes=guards, wind_nose_envelopes=noses)


def clearance_bound(section: BridgeSectionEnvelope, angle_deg: float) -> float:
    """Lower bound to the top of the guarded walkway and outboard towers.

    Every solid must lie above the horizontal plane AND the two inclined
    supporting lines. A linear functional attains its minimum at a vertex,
    including for nonconvex polygons. This is a static 2D sufficient test.
    """
    if section.walkway_to_soffit_mm is None or section.rail_gauge_mm is None:
        raise ValueError("缺踏板至梁底净高或轨距")
    a = math.radians(angle_deg)
    shoulder = section.rail_gauge_mm/2 + SHOULDER_MM
    gap = TOWER_OUTSET_MM - TOWER_HALF_MM
    for poly in section.contours + section.obstacles:
        for x, y in poly.vertices:
            h = y + section.walkway_to_soffit_mm - section.guard_height_mm
            gap = min(gap, h, h*math.cos(a) - (abs(x)-shoulder)*math.sin(a))
    return gap


def mother_layout(section: BridgeSectionEnvelope) -> tuple[int, int, float] | None:
    """Smallest standard reach that covers the edge, with ≤100 mm arm adjustment."""
    gauge = float(section.rail_gauge_mm)
    reach = max(float(section.left_arm_mm), float(section.right_arm_mm))
    for n1, n2 in ((4, 5), (4, 7), (6, 5)):
        extension = (reach-SHOULDER_MM)*53/45 - (6375+1220*(n2-5))
        if abs(gauge-1050*n1) <= 525 and -1000 <= extension <= 100:
            return n1, n2, max(0.0, extension)
    return None


def classify(section: BridgeSectionEnvelope) -> tuple[str, str, tuple[str, ...]]:
    """Conservative family routing window, not an extension of cad_verified_domain."""
    reasons: list[str] = []
    left, right = float(section.left_arm_mm), float(section.right_arm_mm)
    if section.kind not in {"box", "box_girder", "single_box"} or len(section.contours) != 1:
        reasons.append("复杂断面需独立分段构造")
    if abs(left-right) > EPS or abs(float(section.left_rail_elevation_mm) -
                                    float(section.right_rail_elevation_mm)) > EPS:
        reasons.append("左右伸展或支承标高不对称")
    if len(section.contours) == 1:
        points = section.contours[0].vertices
        if any(not any(near((-x, y), other) for other in points) for x, y in points):
            reasons.append("腹板或翼缘相对轨道中线不对称")
    if section.brace_topology != "standard":
        reasons.append("非母型腹杆拓扑")
    if section.recommended_angle_deg is not None and abs(section.recommended_angle_deg-NOMINAL_ANGLE) > EPS:
        reasons.append("倾角偏离母型名义值")
    # JC-GD-NG 4×5, 4×7 and 6×5 only. Unbound combinations require fresh review.
    if mother_layout(section) is None:
        reasons.append("超出母型节间组合的初筛窗口")
    if reasons:
        return TIER_2, "STEP_2C_CADQUERY_STEP", tuple(reasons)
    return TIER_1, "JC_GD_NG_SOLIDWORKS_8_DOMAIN", ("母型谱系候选，仍需逐点绑定与回读",)


def screen_section(section: BridgeSectionEnvelope, *, walkway_to_soffit_mm: float | None = None,
                   min_clearance_mm: float = 150, guard_height_mm: float = 1200,
                   brace_topology: str | None = None, angle_deg: float | None = None) -> BridgeSectionEnvelope:
    if section.status in {INCOMPLETE, OOD}:
        return section
    lock = section.locked_angle_deg if angle_deg is None else positive(angle_deg)
    topology = brace_topology or section.brace_topology
    if topology not in {"standard", "FRXFR", "K_BRACE", "X_BRACE"}:
        raise ValueError("未定义的腹杆拓扑")
    candidate = replace(section, status="OK", min_clearance_mm=max(150, section.min_clearance_mm, positive(min_clearance_mm)),
                        guard_height_mm=max(1200, section.guard_height_mm, positive(guard_height_mm)), locked_angle_deg=lock,
                        brace_topology=topology, clearance_mm=None, angle_range_deg=None,
                        recommended_angle_deg=None, cad_route=None,
                        walkway_to_soffit_mm=(positive(walkway_to_soffit_mm)
                                              if walkway_to_soffit_mm is not None else section.walkway_to_soffit_mm))
    if candidate.walkway_to_soffit_mm is not None:
        lo, hi = ANGLE_DOMAIN
        limit = candidate.min_clearance_mm
        if clearance_bound(candidate, lo) < limit:
            return replace(candidate, status=CLASH, reasons=("30° 起即不满足静态净距，禁止生成结构候选",),
                           clearance_mm=clearance_bound(candidate, lo))
        if clearance_bound(candidate, hi) < limit:
            # Each positive-height vertex has a single right-hand cutoff.
            good = lo
            for _ in range(48):
                trial = (good+hi)/2
                if clearance_bound(candidate, trial) >= limit:
                    good = trial
                else:
                    hi = trial
            hi = good
        angle = min(NOMINAL_ANGLE, hi) if lock is None else lock
        candidate = replace(candidate, angle_range_deg=(lo, hi), clearance_mm=clearance_bound(candidate, angle))
        if not lo <= angle <= hi:
            return replace(candidate, status=CLASH, reasons=("锁定角不在连续净距可行区间内",))
        candidate = replace(candidate, recommended_angle_deg=angle)
    tier, route, reasons = classify(candidate)
    return replace(candidate, applicability_tier=tier, cad_route=route, reasons=reasons)


def regauge_section(section: BridgeSectionEnvelope, gauge_mm: float) -> BridgeSectionEnvelope:
    """Propose a new pair of supports without changing any polygon or its datum."""
    if section.source_kind != "parametric" or section.kind != "box" or section.status != "OK":
        raise ValueError("仅允许参数化单箱梁提出移轨方案")
    gauge = positive(gauge_mm)
    try:
        left, right = (_support(section.contours, sign*gauge/2, None) for sign in (-1, 1))
    except ValueError as exc:
        return BridgeSectionEnvelope(INCOMPLETE, (str(exc),))
    delta = (gauge-float(section.rail_gauge_mm))/2
    changed = replace(section, rail_gauge_mm=gauge, left_rail_elevation_mm=left[2],
                      right_rail_elevation_mm=right[2], support_edges=(left[:2], right[:2]),
                      left_arm_mm=float(section.left_arm_mm)-delta, right_arm_mm=float(section.right_arm_mm)-delta)
    return screen_section(changed, min_clearance_mm=section.min_clearance_mm,
                          guard_height_mm=section.guard_height_mm)


def reject_ood(*reasons: str) -> BridgeSectionEnvelope:
    return BridgeSectionEnvelope(OOD, reasons, applicability_tier=TIER_3)


def parse_section(source: Path | str | Mapping[str, Any] | ImageOverlayConfirmation, *,
                  rail_gauge_mm: float | None = None, walkway_to_soffit_mm: float | None = None,
                  rail_mid_x: float | None = None, soffit_y: float | None = None, kind: str | None = None,
                  min_clearance_mm: float = 150, guard_height_mm: float = 1200,
                  angle_deg: float | None = None, brace_topology: str = "standard",
                  requires_telescoping: bool = False, cable_interference: bool = False,
                  tight_curve_torsion: bool = False) -> BridgeSectionEnvelope:
    """Parse an annotated file, confirmed overlay, or normalized parameter profile."""
    label = "explicit"
    try:
        digest = ""
        if isinstance(source, (str, Path)):
            path = Path(source)
            label, fmt = path.name, path.suffix.lower().lstrip(".")
            if fmt not in {"csv", "dxf", "json"}:
                raise ValueError("位图须先人工叠图确权，不能直接推测尺寸")
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            text = raw.decode("utf-8-sig")
            if fmt == "dxf":
                data = read_dxf(text, kind=kind, rail_mid_x=rail_mid_x, soffit_y=soffit_y)
            elif fmt == "csv":
                data = read_csv(text)
            else:
                data = json.loads(text)
        else:
            data = asdict(source) if isinstance(source, ImageOverlayConfirmation) else dict(source)
            if isinstance(source, ImageOverlayConfirmation) and source.source_kind not in {"drawing", "image"}:
                raise ValueError("叠图只接受 drawing 或 image 来源")
            fmt = "vector"
            digest = hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()
        bridge = data.get("bridge", {})
        profile = data.get("confirmation", data)
        sk = profile.get("source_kind", data.get("source_kind", fmt if fmt != "json" else "vector"))
        if data.get("source_kind", sk) != sk or ("confirmation" in data and sk not in {"image", "drawing"}):
            raise ValueError("输入来源与确权记录冲突")
        if sk in {"drawing", "image"} and data.get("confirmed", True) is not True:
            raise ValueError("缺少人工确认")
        if profile is not data:
            for key in ("rail_gauge_mm", "walkway_to_soffit_mm", "rail_mid_x", "soffit_y", "scale_mm_per_px"):
                if data.get(key) is not None:
                    profile = {**profile, key: _consistent(data[key], profile.get(key))}
        for key in ("rail_gauge_mm", "walkway_to_soffit_mm"):
            if bridge.get(key) is not None:
                profile = {**profile, key: _consistent(bridge[key], profile.get(key))}
        if bridge.get("min_clearance_mm") is not None:
            min_clearance_mm = max(positive(min_clearance_mm), positive(bridge["min_clearance_mm"]))
        flags = {"requires_telescoping": (requires_telescoping, "需折叠或伸缩机构"),
                 "cable_interference": (cable_interference, "斜拉索穿越作业通道"),
                 "tight_curve_torsion": (tight_curve_torsion, "小半径弯桥强扭转")}
        reasons = [msg for key, (flag, msg) in flags.items() if flag or data.get(key) or bridge.get(key)]
        if reasons and sk not in {"image", "drawing"}:
            return reject_ood(*reasons)
        envelope = _profile(profile, sk, label, digest, rail_gauge_mm, walkway_to_soffit_mm)
        if reasons:
            return reject_ood(*reasons)
        return screen_section(envelope, min_clearance_mm=min_clearance_mm, guard_height_mm=guard_height_mm,
                              angle_deg=angle_deg, brace_topology=brace_topology)
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, OSError, OverflowError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "断面文件、支承标注或必需边界不完整"
        return BridgeSectionEnvelope(INCOMPLETE, (reason,), source=label)


def box_section(*, deck_total_width_mm: float, bottom_width_mm: float, girder_height_mm: float,
                rail_gauge_mm: float, walkway_to_soffit_mm: float, obstacle_height_mm: float,
                center_offset_mm: float = 0, web_top_width_mm: float | None = None,
                wing_root_thick_mm: float = 450, wing_tip_thick_mm: float = 250,
                **options: Any) -> BridgeSectionEnvelope:
    """Explicit single-box study boundary. Nonzero obstacle is an edge sound barrier."""
    try:
        w, b, h = (positive(v) for v in (deck_total_width_mm, bottom_width_mm, girder_height_mm))
        offset, obstacle = number(center_offset_mm), number(obstacle_height_mm)
        if b > w or obstacle < 0:
            raise ValueError("底板宽或障碍物高度无效")
        l, r = offset-w/2, offset+w/2
        vertices = [(offset-b/2, 0), (offset+b/2, 0), (r, h*0.9), (r, h), (l, h), (l, h*0.9)]
        zones = ["soffit", "web", "skip", "skip", "skip", "web"]
        if web_top_width_mm is not None:
            top, root, tip = map(positive, (web_top_width_mm, wing_root_thick_mm, wing_tip_thick_mm))
            if not b <= top < w or not tip <= root < h:
                raise ValueError("腹板或翼缘尺寸错误")
            vertices = [*vertices[:2], (offset+top/2, h-root), (r, h-tip), (r, h), (l, h),
                        (l, h-tip), (offset-top/2, h-root)]
            zones = ["soffit", "web", "wing_soffit", "skip", "skip", "skip", "wing_soffit", "web"]
        guards = [{"id": "barrier_R", "vertices": [(r-100, h), (r, h),
                   (r, h+obstacle), (r-100, h+obstacle)]}] if obstacle else []
        return parse_section({"source_kind": "parametric", "kind": "box", "unit": "mm",
                              "soffit_y": 0, "rail_mid_x": 0, "rail_gauge_mm": rail_gauge_mm,
                              "walkway_to_soffit_mm": walkway_to_soffit_mm,
                              "contours": [{"id": "box", "vertices": vertices, "zones": zones}],
                              "obstacles": guards}, **options)
    except (TypeError, ValueError):
        return BridgeSectionEnvelope(INCOMPLETE, ("箱梁边界不完整",))
