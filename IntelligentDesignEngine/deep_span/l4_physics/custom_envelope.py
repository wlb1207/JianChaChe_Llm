"""Arbitrary cross-section envelopes wired into the stock graph layout."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace, asdict
import hashlib
import json
import math
from typing import Iterable
import numpy as np

from ..m1_physics import graph_dsl as dsl
from ..m1_physics.graph_dsl import Level3Graph, Bridge
from ..m1_physics import reconstruct
from ..mfg.auto_envelope import floor_datum
from ..m2_core import active_mf_agent as agent
from ...section_geometry_parser import parse_section

SCHEMA = "L4-ENVELOPE-1"


def _polygon(points):
    value = tuple((float(x), float(y)) for x, y in points)
    if len(value) < 3:
        raise ValueError("cross-section polygons need at least three vertices")
    if not all(np.isfinite(value).all() for value in (np.asarray(value),)):
        raise ValueError("non-finite cross-section polygon")
    area = sum(value[i][0] * value[(i + 1) % len(value)][1] -
               value[(i + 1) % len(value)][0] * value[i][1]
               for i in range(len(value))) / 2.0
    if abs(area) <= 1e-9:
        raise ValueError("degenerate cross-section polygon")
    return value if area > 0 else tuple(reversed(value))


def _sha(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False,
                     separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class Envelope:
    name: str
    span_m: float
    rails: int
    section_kind: str
    polyline: tuple
    obstacles: tuple
    interface_lock: bool
    access: tuple
    bounds: dict
    rail_seats_mm: tuple
    tower_bounds_mm: dict
    cantilever_bounds_mm: dict
    vertical_clearance_mm: dict
    support_domain: dict
    clearance_boundary: dict
    accessible_region: dict
    forbidden_region: dict
    vehicle_placement_region: dict
    topologies: tuple
    envelope_sha256: str
    walkway_to_soffit_mm: float
    normative_waivers: tuple
    norm_contract: dict | None = None
    engineering_release: bool = False

    def record(self):
        value = asdict(self)
        value["schema"] = SCHEMA
        return value


def build_envelope(name: str, span_m: float, rails: int, section="box",
                   obstacles=(), polyline=None, interface_lock=True,
                   access=(500.0, 1800.0, 320.0), *, walkway_to_soffit_mm=None,
                   floor_mm=None, norm_contract=None) -> Envelope:
    """Derive a deterministic envelope contract from a real 2-D profile."""
    datum = floor_datum(dict(walkway_to_soffit_mm=walkway_to_soffit_mm,
                             floor_mm=floor_mm, norm_contract=norm_contract))
    span_m = float(span_m)
    if not 15.0 <= span_m <= 50.0:
        raise ValueError("span must be between 15 and 50 m")
    if rails not in (2, 3, 4):
        raise ValueError("rails must be 2, 3, or 4")
    section_input = section
    standard_input = polyline is None
    standard = {"box", "五肋T梁", "双箱阶梯底"}
    if polyline is None:
        if section not in standard:
            raise ValueError("unknown standard section")
        defaults = {
            "box": ((-2500, 0), (2500, 0), (2500, 2600), (-2500, 2600)),
            "五肋T梁": ((-4600, 0), (4600, 0), (4600, 3180), (-4600, 3180)),
            "双箱阶梯底": ((-4200, 0), (4200, 0), (4200, 3450), (-4200, 3450)),
        }
        polyline = defaults[section]
    profile = _polygon(polyline)
    obstacle_polys = tuple(_polygon(p) for p in obstacles)
    points = np.asarray(profile, dtype=float)
    all_points = np.vstack([points, *(np.asarray(p, dtype=float) for p in obstacle_polys)])
    xmin, ymin = all_points.min(axis=0)
    xmax, ymax = all_points.max(axis=0)
    width = xmax - xmin
    if width < 1000 or ymax - ymin < 450:
        raise ValueError("cross-section envelope is too small")
    clearance = float(access[0]) + 2.0 * float(access[2])
    bottom = [(float(a[0]), float(b[0])) for a, b in zip(profile, profile[1:] + profile[:1])
              if abs(float(a[1]) - ymin) <= 1e-8 and abs(float(b[1]) - ymin) <= 1e-8]
    support_lo = min((min(a, b) for a, b in bottom), default=xmin)
    support_hi = max((max(a, b) for a, b in bottom), default=xmax)
    seat_lo = support_lo + clearance
    seat_hi = support_hi - clearance
    if seat_hi <= seat_lo:
        raise ValueError("locked boarding envelope leaves no rail seat")
    seats = tuple(np.linspace(seat_lo, seat_hi, rails).tolist())
    span_mm = span_m * 1000.0
    overhang_min = max(250.0, clearance / 2.0)
    overhang_max = max(overhang_min, width / 2.0 - 135.0)
    tower_min = max(1950.0, float(access[1]) + 150.0)
    tower_max = max(tower_min, tower_min + max(450.0, ymax - ymin))
    support_domain = {
        "vehicle_family": "single_layer_non_telescopic_rail_vehicle",
        "span_range_m": [15.0, 50.0],
        "rails_supported": [2, 3, 4],
        "section_inputs": ["box", "五肋T梁", "双箱阶梯底",
                           "closed_2d_polyline_plus_obstacles"],
    }

    def rectangle(x0, y0, x1, y1):
        return ((float(x0), float(y0)), (float(x1), float(y0)),
                (float(x1), float(y1)), (float(x0), float(y1)))

    obstacle_clearance = tuple(
        rectangle(min(p[0] for p in obstacle) - clearance,
                  min(p[1] for p in obstacle) - clearance,
                  max(p[0] for p in obstacle) + clearance,
                  max(p[1] for p in obstacle) + clearance)
        for obstacle in obstacle_polys)
    accessible_region = {
        "polygon": rectangle(seat_lo, ymin + float(access[1]),
                             seat_hi, ymax),
        "rail_seat_interval_mm": [float(seat_lo), float(seat_hi)],
        "vertical_interval_mm": [float(ymin + access[1]), float(ymax)],
        "derived_from": ["polyline", "rail_seats_mm", "access"],
    }
    forbidden_region = {
        "obstacle_clearance_polygons": obstacle_clearance,
        "outside_profile_boundary": profile,
        "clearance_mm": clearance,
        "derived_from": ["polyline", "obstacles", "access"],
    }
    clearance_boundary = {
        "profile_polygon": profile,
        "obstacle_clearance_polygons": obstacle_clearance,
        "clearance_mm": clearance,
        "bounds_mm": {"xmin": float(xmin - clearance),
                      "xmax": float(xmax + clearance),
                      "ymin": float(ymin - clearance),
                      "ymax": float(ymax + clearance)},
        "derived_from": ["polyline", "obstacles", "access"],
    }
    vehicle_placement_region = {
        "polygon": rectangle(seat_lo - overhang_max, ymin,
                             seat_hi + overhang_max, ymax),
        "rail_seats_mm": seats,
        "support_interval_mm": [float(support_lo), float(support_hi)],
        "vertical_clearance_mm": [float(access[1]), float(ymax - ymin)],
        "interface_lock": bool(interface_lock),
        "derived_from": ["polyline", "rail_seats_mm", "access",
                          "cantilever_bounds_mm"],
    }
    topologies = (
        {"name": "uniform_pratt", "framing_mode": "uniform", "web_topology": ("pratt",) * 3,
         "portal_stays": "none"},
        {"name": "haunched_warren", "framing_mode": "haunched_root", "web_topology": ("warren",) * 3,
         "portal_stays": "spatial_xz"},
        {"name": "fishbelly_xbrace", "framing_mode": "fish_belly", "web_topology": ("x_brace",) * 3,
         "portal_stays": "transverse_x"},
    )
    core = dict(schema=SCHEMA, name=name, span_m=span_m, rails=rails,
                section_kind=section_input if standard_input else "polyline",
                polyline=profile, obstacles=obstacle_polys,
                interface_lock=bool(interface_lock), access=tuple(map(float, access)),
                bounds={"xmin_mm": xmin, "xmax_mm": xmax, "ymin_mm": ymin, "ymax_mm": ymax},
                rail_seats_mm=seats,
                tower_bounds_mm={"min": tower_min, "max": tower_max},
                cantilever_bounds_mm={"min": overhang_min, "max": overhang_max},
                vertical_clearance_mm={"min": float(access[1]), "max": ymax - ymin},
                support_domain=support_domain,
                clearance_boundary=clearance_boundary,
                accessible_region=accessible_region,
                forbidden_region=forbidden_region,
                vehicle_placement_region=vehicle_placement_region,
                topologies=topologies, engineering_release=False, norm_contract=norm_contract,
                walkway_to_soffit_mm=datum["walkway_to_soffit_mm"],
                normative_waivers=tuple(datum["normative_waivers"]))
    contract = dict(core)
    core.pop("schema")
    return Envelope(**core, envelope_sha256=_sha(contract))


def _custom_layout(original, profile, obstacles):
    layout = original
    contours = list(layout.get("contours", ()))
    if not contours:
        raise ValueError("stock layout did not provide bridge contours")
    contours[0] = np.asarray(profile, dtype=float)
    contours.extend(np.asarray(p, dtype=float) for p in obstacles)
    layout["contours"] = contours
    return layout


@contextmanager
def stock_custom_profile(envelope: Envelope):
    """Temporarily route stock ``dsl.layout`` through the supplied profile.

    The protected modules remain unchanged on disk.  Every fabricator call in
    this context still uses the stock `headroom_reconfig` and `clash_guard`
    implementations.
    """
    original = dsl.layout
    inferred = dsl.h.ae.inferred_section
    if len(envelope.polyline) == 6:
        zones = ["soffit", "web", "wing_soffit", "skip", "wing_soffit", "web"]
    elif len(envelope.polyline) == 8:
        zones = ["soffit", "web", "wing_soffit", "skip", "wing_soffit",
                 "skip", "wing_soffit", "web"]
    else:
        zones = ["soffit"] + ["wing_soffit"] * (len(envelope.polyline) - 2) + ["web"]
    custom = parse_section({
        "source_kind": "vector", "kind": "custom", "unit": "mm", "soffit_y": 0.0,
        "rail_mid_x": float((max(envelope.rail_seats_mm) + min(envelope.rail_seats_mm)) / 2.0),
        "rail_gauge_mm": float(max(envelope.rail_seats_mm) - min(envelope.rail_seats_mm)),
        "walkway_to_soffit_mm": envelope.walkway_to_soffit_mm,
        "contours": [{"id": f"{envelope.name}_profile",
                      "vertices": envelope.polyline, "zones": zones}],
        "obstacles": [{"id": f"{envelope.name}_obstacle_{i}", "vertices": poly}
                      for i, poly in enumerate(envelope.obstacles)]})
    if not custom.contours or not custom.bottom_segments_mm:
        raise ValueError(f"custom cross-section rejected by stock section parser: {custom.reasons}")

    def layout(g, fields):
        dsl.h.ae.inferred_section = lambda _fields: custom
        args = dict(fields)
        if envelope.norm_contract is not None:
            if args.get("norm_contract",envelope.norm_contract)!=envelope.norm_contract:
                raise ValueError("conflicting profile and fabrication norm contracts")
            args["norm_contract"] = envelope.norm_contract
        if ((args.get("norm_contract") or {}).get("request",{}).get("headroom_mm") is None and
                not any(args.get(k) is not None for k in ("walkway_to_soffit_mm","floor_mm","headroom_mm"))):
            args["walkway_to_soffit_mm"] = envelope.walkway_to_soffit_mm
        elif envelope.normative_waivers:
            # Never discard an outstanding sign-off from a custom section.
            if floor_datum(args)["walkway_to_soffit_mm"] != envelope.walkway_to_soffit_mm:
                raise ValueError("explicit floor conflicts with profile waiver")
        return original(g, args)

    dsl.layout = layout
    try:
        yield
    finally:
        dsl.h.ae.inferred_section = inferred
        dsl.layout = original


def base_level3_spec(envelope: Envelope, base_spec) -> Level3Graph:
    """Bind an envelope to the existing locked Level-3 graph contract."""
    bridge = replace(base_spec.bridge, span=envelope.span_m * 1000.0,
                     obstacles=tuple(envelope.obstacles))
    support_half = float(bridge.bottom) / 2.0 - 135.0
    lo = float(bridge.offset) - support_half
    hi = float(bridge.offset) + support_half
    requested = np.asarray(envelope.rail_seats_mm, dtype=float)
    seats_lo = max(lo, float(requested.min()))
    seats_hi = min(hi, float(requested.max()))
    if seats_hi - seats_lo < 500.0 * (envelope.rails - 1):
        raise ValueError("custom cross-section cannot fit the locked support span")
    seats = tuple(np.linspace(seats_lo, seats_hi, envelope.rails).tolist())
    rails = dsl.Rails(seats, base_spec.rails.kn_mm, base_spec.rails.error)
    values = {field.name: getattr(base_spec, field.name)
              for field in __import__("dataclasses").fields(dsl.StructuralGraph)}
    values.update(name=envelope.name, bridge=bridge, rails=rails,
                  arms=tuple(base_spec.arms), towers=tuple(base_spec.towers),
                  interface_lock=True)
    spec = Level3Graph(**values)
    reconstruct.validate_level3(spec)
    dsl.grammar(spec)
    return spec


def compile_initial_schemes(envelope: Envelope, base_spec):
    """Create three real Level3Graph candidates and leave physical gating to M2/M3."""
    out = []
    for topology in envelope.topologies:
        candidate = base_level3_spec(envelope, base_spec)
        framing = {"uniform": "framing_portal_straight",
                   "haunched_root": "framing_haunched_root",
                   "fish_belly": "framing_fish_belly"}[topology["framing_mode"]]
        web = {"pratt": "web_topology_warren",
               "warren": "web_topology_warren",
               "x_brace": "web_topology_x_brace"}[topology["web_topology"][0]]
        stays = {"none": "portal_stays_none",
                 "spatial_xz": "portal_stays_spatial_xz",
                 "transverse_x": "portal_stays_transverse_x"}[topology["portal_stays"]]
        candidate = agent.apply_t3(candidate, [
            framing,
            web,
            stays,
            "tower_clash_clearance_on",
        ])
        out.append(candidate)
    return tuple(out)


def write_contract(path, envelope: Envelope):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(envelope.record(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

