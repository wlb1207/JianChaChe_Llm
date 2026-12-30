"""Vector PDF pre-parser and explicit human-to-L4 confirmation boundary.

The longitudinal design span and rail count are confirmed inputs. A labelled
cross-section width only calibrates the geometry. No OCR, default deck, or
unconfirmed path can produce an envelope.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Mapping
import unicodedata

from ._labels import neutral_label
from ._pdf_stream import read_page
from .dxf_parser import (UNIT_TO_MM, _cavity, _rectangular_frame, is_polygon_self_intersecting, parse_dxf,
                         polygon_signed_area, write_ascii_dxf)
from .envelope_adapter import (EnvelopeValidationError, _canonical_sha256,
                               _extract_soffit_support_segments, _select_rail_seats,
                               build_dxf_envelope, verify_l4_envelope_sha256)

VECTOR_EXTRACTED = "VECTOR_EXTRACTED"
PARTIAL_VECTOR_NEEDS_REVIEW = "PARTIAL_VECTOR_NEEDS_REVIEW"
RASTER_ONLY_MANUAL_REQUIRED = "RASTER_ONLY_MANUAL_REQUIRED"

_DIMENSION = re.compile(
    r"(?<![\d.])(\d{1,3}(?:[ ,]\d{3})+|\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|米)(?![a-z])", re.I)
_SCALE = re.compile(r"(?<![\d.])1\s*[:：]\s*(\d+(?:\.\d+)?)\b")
_MEASURE = re.compile(r"(桥面全宽|全宽|桥宽|总宽|桥面宽|梁宽|梁高|梁体高度|跨度|width|depth|height|span)"
                      r"\s*(?:为|[=:])?\s*(\d{1,3}(?:[ ,]\d{3})+|\d+(?:\.\d+)?)", re.I)


def _bounds(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def _annotations(texts, hint):
    result = []
    for text in texts:
        text = unicodedata.normalize("NFKC", text)
        labelled = set()
        for match in _DIMENSION.finditer(text):
            labelled.add(match.start())
            units = match[2].lower()
            unit = {"毫米": "mm", "厘米": "cm", "米": "m"}.get(units, units)
            value = float(match[1].replace(",", "").replace(" ", "")) * UNIT_TO_MM[unit]
            context = text[max(0, match.start()-18):match.start()].lower().strip(" :=：为")
            kind = ("width" if context.endswith(("width", "deck", "全宽", "桥宽", "总宽", "桥面宽", "梁宽", "b"))
                    else "depth" if context.endswith(("depth", "height", "梁高", "梁体高度", "h"))
                    else "span" if context.endswith(("span", "跨度")) else "dimension")
            if 0 < value < 1.e8:
                result.append(dict(kind=kind, value_mm=round(value, 6), unit=unit))
        if hint:
            for match in _MEASURE.finditer(text):
                if match.start(2) in labelled or re.match(r"\s*[a-zA-Z%°]", text[match.end():]):
                    continue
                key = match[1].lower()
                kind = ("depth" if key in ("depth", "height", "梁高", "梁体高度")
                        else "span" if key in ("跨度", "span") else "width")
                value = float(match[2].replace(",", "").replace(" ", "")) * UNIT_TO_MM[hint]
                if 0 < value < 1.e8:
                    result.append(dict(kind=kind, value_mm=round(value, 6), unit=hint))
        if hint and re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", text):
            value = float(text) * UNIT_TO_MM[hint]
            if 0 < value < 1.e8:
                result.append(dict(kind="dimension", value_mm=round(value, 6), unit=hint))
    return result


def _calibration(texts, dimensions, width, height, hint):
    widths = {d["value_mm"] for d in dimensions if d["kind"] == "width"}
    depths = {d["value_mm"] for d in dimensions if d["kind"] == "depth"}
    scales = {float(v) * 25.4 / 72 for text in texts for v in _SCALE.findall(text)
              if 0 < float(v) < 1.e6}
    if len(widths) > 1 or len(depths) > 1 or len(scales) > 1:
        return None, "conflicting_dimensions"
    candidates = [v / width for v in widths] + [v / height for v in depths] + list(scales)
    if candidates:
        if not all(math.isclose(v, candidates[0], rel_tol=.02) for v in candidates):
            return None, "conflicting_dimensions"
        return candidates[0], "dimension" if widths or depths else "drawing_scale"
    # Large unlabelled dimensions are suggestions, never a substitute for review.
    large = {d["value_mm"] for d in dimensions if d["kind"] in ("span", "dimension")
             and 15000 <= d["value_mm"] <= 50000}
    if len(large) == 1:
        return next(iter(large)) / width, "overall_dimension_candidate"
    if not large and hint:
        return UNIT_TO_MM[hint], "unit_hint"
    return None, "ambiguous_dimensions" if large else "missing_scale"


def _paths(page):
    """Recognize closed subpaths and unbranched chains of separate strokes."""
    rings, strokes = [], []
    for points, closed in page.paths:
        p = []
        for x, y in points:
            point = round(x, 6), round(y, 6)
            if not p or p[-1] != point:
                p.append(point)
        if len(p) < 2:
            continue
        if p[-1] == p[0]:
            p.pop()
            closed = True
        if closed and len(p) >= 3:
            rings.append(p)
        else:
            strokes.append(p)
    endpoints = {}
    for i, stroke in enumerate(strokes):
        for end in (stroke[0], stroke[-1]):
            endpoints.setdefault(end, []).append(i)
    used, open_paths = set(), []
    for i, stroke in enumerate(strokes):
        if i in used:
            continue
        used.add(i)
        p = stroke[:]
        while len(endpoints[p[-1]]) == 2 and p[-1] != p[0]:
            following = [j for j in endpoints[p[-1]] if j not in used]
            if not following:
                break
            j = following[0]
            used.add(j)
            q = strokes[j]
            p.extend((q if q[0] == p[-1] else q[::-1])[1:])
        if len(p) >= 4 and p[0] == p[-1]:
            rings.append(p[:-1])
        else:
            open_paths.append(p)
    valid, seen = [], set()
    for p in rings:
        x, y, u, v = _bounds(p)
        if (len(set(i for i, _ in p)) == 2 and len(set(j for _, j in p)) == 2
                and u-x >= .70*page.width and v-y >= .55*page.height):
            continue  # Border of the sheet.
        area = polygon_signed_area(p)
        if abs(area) > 1.e-8 and len(p) <= 2000:
            p = p if area > 0 else p[::-1]
            i = p.index(min(p))
            key = tuple(p[i:]+p[:i])
            if key not in seen:
                valid.append(p)
                seen.add(key)
        else:
            page.incomplete = True
    return valid, open_paths


def _section_outlines(page, rings):
    """Exclude detached rectangular title panels in the outer sheet margins.

    A service inside the obstacle search band is never dropped by this rule.
    A rectangular girder without a more central profiled section stays eligible.
    """
    choices = []
    for ring in rings:
        x, y, u, v = _bounds(ring)
        if u - x >= 1.6 * (v - y) > 0:
            choices.append((abs(polygon_signed_area(ring)), ring))
    choices.sort(reverse=True)
    for _, shape in choices:
        left, bottom, right, top = _bounds(shape)
        if (len(shape) <= 4 or right - left < .35 * page.width or
                not .25 * page.height <= (bottom + top) / 2 <= .75 * page.height):
            continue
        depth = top - bottom

        def is_stamp(ring):
            if not _rectangular_frame(ring):
                return False
            _, y, _, v = _bounds(ring)
            return (v < min(.25 * page.height, bottom - depth)
                    or y > max(.75 * page.height, top + depth))

        return [(area, p) for area, p in choices if not is_stamp(p)]
    return choices


@dataclass(frozen=True)
class PdfSectionDraft:
    parse_mode: str
    page_index: int
    page_width_pt: float
    page_height_pt: float
    source_sha256: str
    guidance: str
    deck_polygon_pt: tuple = ()
    deck_polygon_mm: tuple = ()
    soffit_span_mm: float | None = None
    girder_depth_mm: float | None = None
    cantilever_bounds_mm: tuple = ()
    parapet_bounds_mm: tuple = ()
    obstacles_mm: tuple = ()
    rail_markers_x_mm: tuple = ()
    dimension_annotations: tuple = ()
    mm_per_point: float | None = None
    scale_source: str | None = None
    extraction_backend: str = "python"
    interior_voids_mm: tuple = ()
    requires_human_confirmation: bool = True
    engineering_release: bool = False

    def __post_init__(self):
        if self.engineering_release is not False or self.requires_human_confirmation is not True:
            raise ValueError("PDF drafts always require human confirmation and cannot be released")

    @property
    def mode(self):
        return self.parse_mode

    @property
    def page_dimensions_pt(self):
        return self.page_width_pt, self.page_height_pt

    @property
    def proposed_envelope(self):
        if not self.deck_polygon_mm:
            return None
        return dict(polyline=self.deck_polygon_mm, obstacles=self.obstacles_mm,
                    rail_seats_mm=self.rail_markers_x_mm or None)

    def to_dict(self):
        data = dict(asdict(self), schema="L4-PDF-DRAFT-1", page_dimensions_pt=self.page_dimensions_pt,
                    proposed_envelope=self.proposed_envelope, confirmed_envelope=None)
        return json.loads(json.dumps(data, allow_nan=False))

    def confirm(self, *, human_confirmed: bool, span_m=None, rail_count=None,
                rails=None, name="Bridge", confirmed_envelope=None):
        return confirm_pdf_envelope(self, human_confirmed=human_confirmed, span_m=span_m,
                                    rail_count=rail_count, rails=rails, name=name,
                                    confirmed_envelope=confirmed_envelope)


def parse_bridge_pdf(pdf_path, *, page_index=0, unit_hint=None) -> PdfSectionDraft:
    """Extract a review-only section. All geometry uses x-right, y-up axes.

    A unit hint applies to otherwise unscaled drawing coordinates or bare
    dimension numbers. A labelled dimension or explicit drawing scale wins.
    Coordinates in mm are relative to deck mid-width and lowest soffit.
    """
    if unit_hint is not None:
        unit_hint = str(unit_hint).strip().lower()
        if unit_hint not in UNIT_TO_MM:
            raise ValueError("unit_hint must be mm, cm or m")
    path = Path(pdf_path)
    if path.suffix.lower() != ".pdf" or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Expected a PDF of at most 32 MiB")
    data = path.read_bytes()
    try:
        page = read_page(data, page_index)
    except (IndexError, KeyError, OverflowError) as exc:
        raise ValueError("Invalid PDF page structure") from exc
    base = dict(source_sha256=hashlib.sha256(data).hexdigest(), page_index=page_index,
                page_width_pt=page.width, page_height_pt=page.height, extraction_backend=page.backend)
    rings, lines = _paths(page)
    if not rings and not lines and not page.incomplete:
        return PdfSectionDraft(RASTER_ONLY_MANUAL_REQUIRED, **base,
                               guidance="未检测到可用矢量线条。请提供矢量 PDF、DXF 或手工录入实测断面和轨位。")
    annotations = _annotations(page.texts, unit_hint)
    base["dimension_annotations"] = tuple(annotations)
    choices = _section_outlines(page, rings)
    if not choices or is_polygon_self_intersecting(choices[0][1]):
        return PdfSectionDraft(PARTIAL_VECTOR_NEEDS_REVIEW, **base,
                               guidance="未识别出有效闭合主梁轮廓。请手工校核断面或导入实测折线。")
    area, deck = choices[0]
    base["deck_polygon_pt"] = tuple(deck)
    left, lower, right, top = _bounds(deck)
    width, height = right-left, top-lower
    scale, source = _calibration(page.texts, annotations, width, height, unit_hint)
    if scale is None:
        return PdfSectionDraft(PARTIAL_VECTOR_NEEDS_REVIEW, **base, scale_source=source,
                               guidance="缺少可靠比例或标注冲突。请核实图纸单位，按毫米补录轮廓和障碍物。")

    def mm(p):
        return tuple((round((x-(left+right)/2)*scale, 6), round((y-lower)*scale, 6)) for x, y in p)

    profile = mm(deck)
    depth = round(height*scale, 6)
    segments, lo, hi, _ = _extract_soffit_support_segments(profile, 0, depth)
    measured = all(any(a == x and b == u for (x, _), (u, _) in zip(profile, profile[1:] + profile[:1]))
                   for a, b, _ in segments)
    xmin, _, xmax, _ = _bounds(profile)
    obstacles, parapets, markers, voids = [], [], set(), []
    ambiguous = (page.incomplete or not measured
                 or not 15000 <= xmax - xmin <= 50000)
    for p in rings:
        if p is deck or p == deck:
            continue
        points = mm(p)
        a, b, c, d = _bounds(points)
        if a > xmax or c < xmin or b > depth*2 or d < -depth:
            continue
        if _cavity(p, deck):
            voids.append(points)
            continue
        # Small round rail symbols and short vertical ticks terminate at the soffit.
        if (len(p) >= 8 and .7 <= (c-a)/max(d-b, 1.e-6) <= 1.4
                and c-a < depth*.15 and abs((d+b)/2) < depth*.12 and lo < (a+c)/2 < hi):
            markers.add(round((a+c)/2, 6))
            continue
        if b >= depth - .01 and (a-xmin < .15*(xmax-xmin) or xmax-c < .15*(xmax-xmin)):
            parapets.append((a, b, c, d))
        if len(p) != 4 or polygon_signed_area(p) > area*.4:
            ambiguous = True
        obstacles.append(points)
    for p in lines:
        a, b, c, d = _bounds(mm(p))
        if (c-a < .01 and lo < a < hi and 0 < d-b <= .5*depth and b <= .01
                and -.1*depth <= d <= .25*depth):
            markers.add(a)
    if markers and len(markers) not in (2, 3, 4):
        ambiguous = True
    return PdfSectionDraft(
        PARTIAL_VECTOR_NEEDS_REVIEW if ambiguous else VECTOR_EXTRACTED, **base,
        guidance=("存在不完整或歧义图形，请逐项校核。" if ambiguous else "") +
                 "请核实比例、梁底、悬臂、障碍物和轨位，确认跨度及轨道数后再设计。",
        deck_polygon_mm=profile, soffit_span_mm=round(hi-lo, 6) if measured else None,
        girder_depth_mm=depth, cantilever_bounds_mm=((xmin, lo), (hi, xmax)) if measured else (),
        parapet_bounds_mm=tuple(parapets), obstacles_mm=tuple(obstacles), interior_voids_mm=tuple(voids),
        rail_markers_x_mm=tuple(sorted(markers)), mm_per_point=scale, scale_source=source)


def _points(values, minimum):
    if not isinstance(values, (list, tuple)) or not minimum <= len(values) <= 2000:
        raise EnvelopeValidationError("Invalid number of coordinates")
    for pair in values:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not all(
                type(x) in (float, int) and math.isfinite(x) for x in pair):
            raise EnvelopeValidationError("Expected finite coordinate pairs in mm")
    return values


def confirm_pdf_envelope(draft: PdfSectionDraft, *, human_confirmed: bool, span_m=None,
                         rail_count=None, rails=None, name="Bridge", confirmed_envelope=None) -> dict:
    """Rebuild every derived field from reviewed points. Never accept a caller's seal."""
    if not isinstance(draft, PdfSectionDraft) or human_confirmed is not True:
        raise EnvelopeValidationError("Explicit human confirmation of the PDF draft is required")
    if draft.parse_mode == RASTER_ONLY_MANUAL_REQUIRED:
        raise EnvelopeValidationError("Raster scans require a separately entered manual section")
    if confirmed_envelope is None:
        confirmed_envelope = {}
    allowed = {"polyline", "obstacles", "rail_seats_mm", "name", "span_m", "rails", "rail_count",
               "soffit_clearance_mm"}
    if not isinstance(confirmed_envelope, Mapping) or set(confirmed_envelope) - allowed:
        raise EnvelopeValidationError("Only editable envelope fields are accepted")
    fields = {**(draft.proposed_envelope or {}), **confirmed_envelope}
    counts = [i for i in (rail_count, rails, fields.get("rail_count"), fields.get("rails")) if i is not None]
    if not counts or any(type(n) is not int or n != counts[0] or n not in (2, 3, 4) for n in counts):
        raise EnvelopeValidationError("Confirm one consistent rail count (2, 3 or 4)")
    spans = [v for v in (span_m, fields.get("span_m")) if v is not None]
    if not spans or any(type(v) not in (int, float) or v != spans[0] or not 15 <= v <= 50 for v in spans):
        raise EnvelopeValidationError("Confirm one consistent span in [15, 50] m")
    name = fields.get("name", name)
    if (not isinstance(name, str) or not 0 < len(name.strip()) <= 96 or name != neutral_label(name)
            or re.search(r"[\x00-\x1f]", name)):
        raise EnvelopeValidationError("Invalid bridge name")
    rings = [dict(layer="BRIDGE_SECTION", vertices=_points(fields.get("polyline"), 3), closed=True)]
    obstacles = fields.get("obstacles", ())
    if not isinstance(obstacles, (list, tuple)) or len(obstacles) > 256:
        raise EnvelopeValidationError("Expected an array of obstacle polygons")
    for polygon in obstacles:
        rings.append(dict(layer="OBSTACLE", vertices=_points(polygon, 3), closed=True))
    parsed = parse_dxf(write_ascii_dxf(lwpolylines=rings), strict=True)
    # A manually redrawn exterior can change the datum or the scale. Retain
    # extracted cells for drawings only while the surveyed exterior is intact.
    if draft.interior_voids_mm and tuple(map(tuple, fields["polyline"])) == draft.deck_polygon_mm:
        parsed = replace(parsed, interior_voids_mm=tuple(sorted(draft.interior_voids_mm)))
    seats = fields.get("rail_seats_mm")
    if seats is not None:
        if (not isinstance(seats, (list, tuple)) or len(seats) != counts[0] or
                not all(type(x) in (int, float) and math.isfinite(x) for x in seats)):
            raise EnvelopeValidationError("Review all explicit rail seats")
        parsed = replace(parsed, rail_markers_x_mm=tuple(sorted(seats)))
    options = dict(name=name, span_m=spans[0], rails=counts[0])
    env = build_dxf_envelope(parsed, **options).to_l4_envelope_dict()
    strips = env["vehicle_placement_region"]["support_segments_mm"]
    free = env["accessible_region"]["free_rail_intervals_mm"]
    intervals = sorted((max(a+135, lo), min(b-135, hi))
                       for a, b, _ in strips for lo, hi in free if max(a+135, lo) <= min(b-135, hi))
    if not all(any(a <= x <= b for a, b in intervals) for x in env["rail_seats_mm"]):
        valid = _select_rail_seats(intervals, counts[0], env["support_domain"]["min_rail_spacing_mm"],
                                   parsed.rail_markers_x_mm)
        env = build_dxf_envelope(replace(parsed, rail_markers_x_mm=valid), **options).to_l4_envelope_dict()
    if "soffit_clearance_mm" in fields:
        height = fields["soffit_clearance_mm"]
        if type(height) not in (float, int) or not math.isfinite(height) or height < env["access"][1]:
            raise EnvelopeValidationError("Invalid reviewed soffit_clearance_mm")
        env["soffit_clearance_mm"] = float(height)
    env["pdf_source"] = dict(source_sha256=draft.source_sha256, page_index=draft.page_index,
                             parse_mode=draft.parse_mode, human_confirmed=True,
                             reviewed_geometry_sha256=_canonical_sha256({
                                 key: env[key] for key in ("polyline", "obstacles", "interior_voids_mm", "rail_seats_mm",
                                                           "soffit_clearance_mm") if key in env}),
                             engineering_release=False)
    del env["envelope_sha256"]
    env["envelope_sha256"] = _canonical_sha256(env)
    if not verify_l4_envelope_sha256(env):
        raise EnvelopeValidationError("Invalid PDF envelope seal")
    return json.loads(json.dumps(env, allow_nan=False))
