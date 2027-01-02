"""Request-scoped V5 adapters. No persistent cache, native process or shared mutable graph."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os

from ..l4_benchmark import llm_budget_guard as budget
from ..m1_physics import graph_dsl as dsl
from ..v4_norms import adjudicate_normative_contract, normalize_corrosion_env, verify_contract
from ..v5_unified import negotiation, objectives_intent, obstacle_reconfig
from .contracts import UniversalDesignRequest, _to_plain, canonical_sha256, require_research_only
from .envelopes import standard_profile


def _one(label, *values, default=None):
    supplied = [item for item in values if item is not None]
    if len(supplied) > 1:
        raise ValueError(f"duplicate {label}")
    return supplied[0] if supplied else default


def validate_request(data):
    require_research_only(data)
    budget.checked_json(_to_plain(data))


class OfflineSession:
    """In-memory implementation of the V5 single-request guard protocol.

    Only the language proposal is mocked. V5 owns its prompt, normalizer, physics
    and trial decisions. Offline requests never resolve a provider or create a journal.
    """

    def __init__(self, limit):
        self.limit = limit
        self.calls = {}
        self.measurements = {}
        self.trials = {}

    def call(self, arm, case_id, turn, *, system, prompt, mock, normalize):
        key = (arm, case_id, turn)
        if key in self.calls or len(self.calls) >= self.limit:
            raise ValueError("repeated or over-budget language proposal")
        budget.checked_json(system)
        budget.checked_json(prompt)
        self.calls[key] = budget.digest(prompt)
        raw = mock(prompt)
        validate_request(raw)
        # Mirror BudgetGuard.call's JSON wire boundary. A dataclass tuple of
        # edits is not a JSON array until converted to plain containers.
        proposal = _to_plain(normalize(raw))
        validate_request(proposal)
        return proposal

    def save_measurement(self, identity, result):
        validate_request(result)
        if identity in self.measurements:
            raise ValueError("duplicate measurement")
        self.measurements[identity] = result

    def complete(self, arm, case_id, trial):
        validate_request(trial)
        self.trials[arm, case_id] = trial

    def summary(self):
        return dict(calls_used=len(self.calls), http_attempts=0, mock_llm=True)


@contextmanager
def language_session(offline_mock, live_llm, limit):
    if any(type(flag) is not bool for flag in (offline_mock, live_llm)) or offline_mock and live_llm:
        raise ValueError("choose only one language mode")
    if not live_llm:
        yield OfflineSession(limit)
        return
    if any(os.getenv(k) == "1" for k in ("JC_M4_OFFLINE", "JC_RAG_ISOLATED_CAD", "JC_DISABLE_WEB_FALLBACK")):
        raise PermissionError("live language dispatch is disabled in this isolated session")
    # Explicit live CLI opt-in only. Reuse the engine's budget, redaction and no-retry transport.
    temp = Path(os.environ.get("TEMP", "")).resolve()
    if os.name == "nt" and temp.drive.upper() != "E:":
        raise PermissionError("live proposal ledger requires an E: temporary directory")
    with TemporaryDirectory(dir=temp, prefix="v52-") as folder:
        with budget.BudgetGuard(folder, max_api_calls=limit, mock_llm=False, study="facade_v52") as guard:
            yield guard


def receipt(schema, guard, **fields):
    audit = guard.summary()
    body = _to_plain(dict(schema=schema, **fields, engineering_release=False,
                          mode="offline-mock" if audit["mock_llm"] else "live-llm",
                          llm_calls=audit["calls_used"], http_attempts=audit["http_attempts"],
                          native_sessions=0))
    # A sealed wind-pressure rule ID contains a substring that looks like
    # a credential. Replay the entire contract against the local registry,
    # then scan all user-controlled data, including its full request.
    contract = body["norm_contract"]
    if not verify_contract(contract):
        raise ValueError("unverified response contract")
    require_research_only(contract)
    validate_request(dict(body, norm_contract=contract["request"]))
    body["response_sha256"] = canonical_sha256(body)
    return body


@dataclass(frozen=True)
class Scene:
    graph: dsl.Level3Graph
    section: str
    boxes: tuple
    norms: dict

    def record(self):
        g = self.graph
        return dict(span_m=g.bridge.span / 1000, rail_count=len(g.rails.positions), beam_type=self.section,
                    corrosion_env=self.norms["corrosion_env"], rail_seats_mm=g.rails.positions,
                    bridge=g.bridge, obstacles_3d=self.boxes, engineering_release=False)

    def case(self):
        section = dsl.h.ae.inferred_section(self.graph.bindings()[0])
        return SimpleNamespace(spec=self.graph, obstacles=self.boxes, mesh={"stratum": self.section},
                               corrosion_env=self.norms["corrosion_env"],
                               envelope=SimpleNamespace(polyline=section.contours[0].vertices))

    def contract(self):
        result = adjudicate_normative_contract(**self.norms)
        if not result.verify() or len(result.standard_packs) != 18:
            raise ValueError("unverified 18-pack contract")
        return result.to_dict()


def _boxes(rows):
    if not isinstance(rows, (tuple, list)) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("obstacles_3d must be an array of 3-D survey boxes in mm")
    try:
        boxes = tuple(obstacle_reconfig.ObstacleBox3D(**row) for row in rows)
    except TypeError:
        raise ValueError("each box requires name, zone and x/y/z_min_mm, x/y/z_max_mm") from None
    if len({box.name for box in boxes}) != len(boxes):
        raise ValueError("duplicate obstacle name")
    return boxes


_BEAMS = {
    "box": ("box", "standard", "box_girder", "single_box", "标准箱梁", "单箱梁", "箱梁"),
    "deep_box": ("deep_box", "deep", "deep_girder", "深梁", "深箱梁", "三轨深梁"),
    "vertical_box": ("vertical_box", "直腹板箱梁"),
}


def make_scene(*, span_m=None, rail_count=None, beam_type=None, section=None,
               obstacles_3d=None, obstacles=None, corrosion_env=None, corrosion_grade=None,
               rail_seats_mm=None, work_wind_m_s=None, park_wind_m_s=None, headroom_mm=None,
               owner_overrides=None, query=None, registered=None):
    # The registered section is a source of geometry and stock, never of response data.
    base = registered.base_graph if registered else negotiation._survey()
    reference = base.bridge
    span_m = reference.span / 1000 if span_m is None else span_m
    rail_count = len(base.rails.positions) if rail_count is None else rail_count
    name = _one("beam type", beam_type, section, default="deep_box")
    kind = next((k for k, aliases in _BEAMS.items() if name in aliases), None)
    if not kind:
        raise ValueError("V5 supports box, deep_box and vertical_box sections")
    req = UniversalDesignRequest(span_m=span_m, rail_count=rail_count, rail_seats_mm=rail_seats_mm)
    width = req.span_m * 1000
    if kind == "deep_box":
        # Preserve the V5 deep box's dimensionless ratios at new spans.
        scale = width / reference.span
        bottom = reference.bottom * scale
        height = reference.height * scale
        web = reference.web_top * scale
    else:
        profile = standard_profile(req.span_m, "box")
        bottom = profile[1][0] - profile[0][0]
        height = max(y for _, y in profile)
        web = 2 * profile[2][0] if kind == "box" else bottom
    bridge = replace(reference, span=width, bottom=bottom, height=height, web_top=web)
    gauge = bottom * (base.rails.positions[-1] - base.rails.positions[0]) / reference.bottom
    positions = (tuple(map(float, rail_seats_mm)) if rail_seats_mm is not None else
                 tuple(-gauge / 2 + gauge * i / (rail_count - 1) for i in range(rail_count)))
    if abs(positions[0] + positions[-1]) > 1.e-6:
        raise ValueError("V5 survey coordinates must use the midpoint of the outer rails as X=0")
    # The signed reaction ledger requires the measured elastic seat model
    # even when the requested survey has just two rails.
    rails = replace(base.rails, positions=positions)
    graph = replace(base, bridge=bridge, rails=rails)
    if graph != base:
        graph = replace(graph, name="V52_" + canonical_sha256(graph)[:16])
    else:
        graph = base
    values = _one("obstacles", obstacles_3d, obstacles)
    boxes = _boxes(values) if values is not None else (registered.obstacles if registered else ())
    boxes = objectives_intent.minimum_boxes(graph, boxes)
    corrosion = _one("corrosion environment", corrosion_env, corrosion_grade, default="inland")
    normalize_corrosion_env(corrosion)
    norms = dict(span_m=req.span_m, rail_count=rail_count, corrosion_env=corrosion)
    for key, value in (("work_wind_m_s", work_wind_m_s), ("park_wind_m_s", park_wind_m_s),
                       ("headroom_mm", headroom_mm), ("owner_overrides", owner_overrides), ("query", query)):
        if value is not None:
            norms[key] = value
    dsl.grammar(graph)
    return Scene(graph, kind, boxes, norms)
