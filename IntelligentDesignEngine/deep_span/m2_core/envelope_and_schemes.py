"""T3-A inspection envelopes, lineage receipts, and topology seeds.

The module is deliberately independent from the publication layer.  It imports
the section inference and Level-3 constructors as read-only dependencies, and
returns immutable contracts that can be hashed before a solver is called.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields as dataclass_fields, replace
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from ..ansys_compiler import require
from ..m1_physics import graph_dsl as dsl
from ..m1_physics import reconstruct
from ..mfg.auto_envelope import inferred_section, section_layout


ENGINEERING_RELEASE = False
TOPOLOGY_FAMILIES = (
    "vertical_portal_warren",
    "haunched_aframe_spatial_stay",
    "fishbelly_lower_tie_hybrid",
)


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return value.item()
        except (TypeError, ValueError):
            pass
    return value


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(_jsonable(value), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha256(value: Any) -> str:
    if isinstance(value, (bytes, bytearray)):
        return hashlib.sha256(bytes(value)).hexdigest()
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _polyline_from_section(section: Any) -> tuple[tuple[float, float], ...]:
    points: list[tuple[float, float]] = []
    for contour in getattr(section, "contours", ()):
        vertices = tuple(getattr(contour, "vertices", ()))
        zones = tuple(getattr(contour, "zones", ()))
        for i, zone in enumerate(zones):
            if zone not in {"soffit", "wing_soffit", "web"} or not vertices:
                continue
            a = vertices[i]
            b = vertices[(i + 1) % len(vertices)]
            points.extend(((float(a[0]), float(a[1])),
                           (float(b[0]), float(b[1]))))
    unique = sorted({(round(x, 6), round(y, 6)) for x, y in points})
    return tuple(unique)


@dataclass(frozen=True)
class InspectionEnvelope:
    """Frozen, JSON-safe bridge cross-section and locked access contract."""

    bridge_id: str
    span_mm: float
    bottom_mm: float
    height_mm: float
    web_top_mm: float
    rail_positions_mm: tuple[float, ...]
    offset_mm: float
    barriers_mm: tuple[float, float]
    slope_pct: float
    underside_clearance_polyline: tuple[tuple[float, float], ...]
    boarding_interface_constraints: tuple[tuple[str, float], ...]
    interface_lock: bool = True
    gauge_mm: float = 0.0
    operating_load_kn: float = 15.0
    rated_capacity_kn: float = 15.0
    work_pa: float = 250.0
    park_pa: float = 800.0
    wheel_kn: float = 18.0
    material_regime: str = "steel"

    def __post_init__(self) -> None:
        require(bool(self.bridge_id), "bridge id")
        require(self.interface_lock is True, "boarding interface must be locked")
        require(len(self.rail_positions_mm) in (2, 3, 4), "rail count")
        require(self.span_mm > self.bottom_mm > 0 and self.height_mm > 450,
                "section geometry")
        require(len(self.barriers_mm) == 2 and min(self.barriers_mm) >= 0,
                "barrier geometry")
        require(all(math.isfinite(float(x)) for x in self.rail_positions_mm),
                "rail coordinates")
        require(self.gauge_mm >= 0 and self.operating_load_kn > 0 and
                self.rated_capacity_kn >= self.operating_load_kn, "load contract")
        require(all(len(pair) == 2 and all(math.isfinite(float(x)) for x in pair)
                    for pair in self.underside_clearance_polyline),
                "underside polyline")

    @classmethod
    def from_fields(cls, bridge_id: str, fields: Mapping[str, Any], section=None) -> "InspectionEnvelope":
        """Build from the read-only mfg envelope inference."""
        raw = dict(fields)
        raw.setdefault("left_barrier_mm", raw.get("left_mm", 0.0))
        raw.setdefault("right_barrier_mm", raw.get("right_mm", 0.0))
        section = section or inferred_section(raw)
        # Calling section_layout here validates that the locked interface can be
        # synthesized for this surveyed section before any graph is created.
        section_layout(raw, section)
        rails = tuple(np.linspace(-float(raw["gauge_mm"]) / 2,
                                  float(raw["gauge_mm"]) / 2,
                                  int(raw["rails"])).tolist())
        constraints = (
            ("boarding_height_mm", 1950.0),
            ("pitch_min_mm", 240.0),
            ("pitch_max_mm", 270.0),
            ("rise_min_mm", 140.0),
            ("rise_max_mm", 195.0),
            ("landing_clearance_mm", 2040.0),
        )
        return cls(
            bridge_id=str(bridge_id),
            span_mm=float(raw["span_mm"]),
            bottom_mm=float(raw["bottom_mm"]),
            height_mm=float(raw["height_mm"]),
            web_top_mm=float(raw.get("web_top_mm") or 0.0),
            rail_positions_mm=rails,
            offset_mm=float(raw.get("offset_mm", 0.0)),
            barriers_mm=(float(raw.get("left_barrier_mm", 0.0)),
                         float(raw.get("right_barrier_mm", 0.0))),
            slope_pct=float(raw.get("slope_pct", 0.0)),
            underside_clearance_polyline=_polyline_from_section(section),
            boarding_interface_constraints=constraints,
            gauge_mm=float(raw["gauge_mm"]),
            operating_load_kn=float(raw.get("rated_kn", 15.0)),
            rated_capacity_kn=float(raw.get("rated_kn", 15.0)),
            work_pa=float(raw.get("wind_pa", 250.0)),
            park_pa=float(raw.get("storm_pa", 800.0)),
            wheel_kn=float(raw.get("wheel_kn", 18.0)),
            material_regime=str(raw.get("material_regime", "steel")),
        )

    @classmethod
    def from_section(cls, bridge_id: str, fields: Mapping[str, Any]) -> "InspectionEnvelope":
        return cls.from_fields(bridge_id, fields)

    def to_dict(self) -> dict[str, Any]:
        value = _jsonable(asdict(self))
        value["engineering_release"] = ENGINEERING_RELEASE
        return value

    def json_bytes(self) -> bytes:
        return canonical_bytes(self.to_dict())

    @property
    def envelope_sha256(self) -> str:
        return hashlib.sha256(self.json_bytes()).hexdigest()

    @property
    def boarding_interface(self) -> dict[str, float]:
        return {key: float(value) for key, value in self.boarding_interface_constraints}


@dataclass(frozen=True)
class DesignLineageReceipt:
    """Per-vehicle provenance, including every stage's content hash."""

    bridge_id: str
    envelope_sha256: str
    topology_family: str
    structural_graph_sha256: str
    physics_sha256: str
    surrogate_status: str
    evolution_event_ids: tuple[str, ...]
    diagnosis_trace_sha256: str
    l2_verdict: str
    l3_native_target: str
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering release lock")
        require(bool(self.topology_family), "topology family")
        require(self.l2_verdict in {"PASS", "FAIL", "ABSTAIN_OOD", "UNVERIFIED"},
                "L2 verdict")

    def to_dict(self) -> dict[str, Any]:
        value = _jsonable(asdict(self))
        value["engineering_release"] = False
        return value

    @property
    def receipt_sha256(self) -> str:
        return sha256(self.to_dict())


def _level3_from_base(base: Any) -> dsl.Level3Graph:
    values = {f.name: getattr(base, f.name)
              for f in dataclass_fields(dsl.StructuralGraph)}
    values.update(interface_lock=True, interface_override_reason="")
    return dsl.Level3Graph(**values)


def _base_graph(envelope: InspectionEnvelope) -> dsl.Level3Graph:
    bridge = dsl.Bridge(
        envelope.span_mm, envelope.bottom_mm, envelope.height_mm,
        envelope.offset_mm, tuple(envelope.barriers_mm), envelope.slope_pct,
        envelope.work_pa, envelope.park_pa, envelope.wheel_kn,
        envelope.web_top_mm,
    )
    rails = dsl.Rails(tuple(envelope.rail_positions_mm),
                      40.0 if len(envelope.rail_positions_mm) > 2 else 0.0,
                      0.4 if len(envelope.rail_positions_mm) > 2 else 0.0)
    graph = dsl.Level3Graph(
        envelope.bridge_id, bridge, rails, envelope.operating_load_kn,
        envelope.rated_capacity_kn, ballast=0, interface_lock=True,
        framing_mode="uniform", root_depth_delta_mm=0.0,
        portal_stays="none", stay_section=(80, 80, 6),
        web_topology=("warren", "warren", "warren"),
        sway_zones=(), bottom_zones=(), clash_clear_tower=True,
    )
    if envelope.material_regime != "steel":
        graph,_=dsl.rewrite_zone_material_and_joints(graph,"deck_walkway","6082-T6")
    if envelope.material_regime == "custom_hybrid":
        graph,_=dsl.rewrite_zone_material_and_joints(graph,"root_truss","C1-HS-study",
                            replace(dsl.REG["Q460C"],haz_factor=.87,E_mpa=203000))
    return graph


def _topology_graph(envelope: InspectionEnvelope, family: str) -> dsl.Level3Graph:
    require(family in TOPOLOGY_FAMILIES, "unknown topology family")
    graph = _base_graph(envelope)
    if family == "vertical_portal_warren":
        graph, _ = reconstruct.rewrite_zonal_web_topology(
            graph, ("warren", "warren", "warren"))
        graph, _ = reconstruct.rewrite_zonal_bracing(
            graph, sway_zones=(), bottom_zones=("root",))
        return graph
    if family == "haunched_aframe_spatial_stay":
        graph, _ = reconstruct.rewrite_framing_and_haunch(
            graph, framing_mode="haunched_root", root_depth_delta_mm=180.0)
        graph, _ = reconstruct.rewrite_portal_stays(
            graph, portal_stays="spatial_xz", stay_section=(20, 20, 2))
        graph, _ = reconstruct.rewrite_zonal_web_topology(
            graph, ("x_brace", "warren", "x_brace"))
        graph, _ = reconstruct.rewrite_zonal_bracing(
            graph, sway_zones=("root", "mid"), bottom_zones=("root", "mid"))
        return graph
    graph, _ = reconstruct.rewrite_framing_and_haunch(
        graph, framing_mode="fish_belly", root_depth_delta_mm=180.0)
    graph, _ = reconstruct.rewrite_portal_stays(
        graph, portal_stays="spatial_xz", stay_section=(20, 20, 2))
    graph, _ = reconstruct.rewrite_zonal_web_topology(
        graph, ("warren", "x_brace", "k_brace"))
    graph, _ = reconstruct.rewrite_zonal_bracing(
        graph, sway_zones=("root", "mid", "outer"),
        bottom_zones=("root", "mid", "outer"))
    return graph


def graph_sha256(graph: Any) -> str:
    return sha256(dsl.stock_record(graph))


def generate_initial_schemes(envelope: InspectionEnvelope) -> tuple[dsl.Level3Graph, ...]:
    """Return three physically distinct T1 Level-3 graph topologies."""
    schemes = tuple(connected_scheme(envelope, family)[0] for family in TOPOLOGY_FAMILIES)
    require(len({graph_sha256(x) for x in schemes}) == 3,
            "topology generator collapsed to section scaling")
    require(all(getattr(x, "interface_lock", False) for x in schemes),
            "boarding interface unlocked")
    return schemes


def topology_family(graph: Any) -> str:
    mode = getattr(graph, "framing_mode", "uniform")
    stays = getattr(graph, "portal_stays", "none")
    web = tuple(getattr(graph, "web_topology", ()) or ())
    if mode == "fish_belly":
        return "fishbelly_lower_tie_hybrid"
    if mode == "haunched_root" and stays == "spatial_xz":
        return "haunched_aframe_spatial_stay"
    if mode=="uniform" and stays=="none" and web and all(w=="warren" for w in web):
        return "vertical_portal_warren"
    return "/".join((mode,stays,"+".join(web or ("pratt",))))



def connected_scheme(envelope,family):
    """A geometry-only retry is permitted when a haunch disconnects a joint."""
    from ..m1_physics import dual_boundary as db
    from ..elevation_v1 import mechanistic_diagnosis as md
    graph=_topology_graph(envelope,family)
    attempts=[]
    for depth in ([180.,90.,45.,20.] if graph.root_depth_delta_mm else [0.]):
        s=replace(graph,root_depth_delta_mm=depth)
        try:
            layout,shop=dsl.fabricate(s)
            db.model(s,layout,md.takeoff(shop['parts']))
        except ValueError as error:
            if 'joint' not in str(error):
                raise
            attempts.append(dict(depth_mm=depth,reason=str(error)))
            continue
        return s,attempts
    raise ValueError("Disconnected T1 joint after depth reduction "+str(attempts))
