"""V4-NORM-CONTRACT-1. A decision cannot relax an active bound or release a design."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from hashlib import sha256
import json
from typing import Any

from IntelligentDesignEngine.normative_hierarchy import ILLEGAL, Tier

from .limits import INTERVALS, Bound, bind_limits, corrosion_profile, number, parse_value
from .rag import OfflineRAG
from .registry import (
    NormativeRegistry, find_vendor_markers, freeze_value, load_registry, require, to_plain,
)

SCHEMA = "V4-NORM-CONTRACT-1"
ENGINEERING_RELEASE = False
_LAYERS = (
    ("historical_overrides", Tier.HISTORY), ("national_overrides", Tier.NATIONAL),
    ("enterprise_overrides", Tier.ENTERPRISE), ("owner_overrides", Tier.OWNER),
)
_REQUEST_ALIASES = {
    **{t.value: name for name, t in _LAYERS},
    "allow_historical_headroom_waiver": "allow_historical_waiver",
    "historical_compatibility_waiver": "allow_historical_waiver",
    "historical_mode": "historical_compatibility",
}
_LIMIT_ALIASES = {
    "guard_height_min_mm": "guard_height_mm", "kickplate_height_min_mm": "kickplate_height_mm",
    "toe_board_height_mm": "kickplate_height_mm", "guard_load_n_per_m": "guard_horizontal_load_n_per_m",
    "static_test_factor": "static_load_factor", "dynamic_test_factor": "dynamic_load_factor",
    "static_factor": "static_load_factor", "dynamic_factor": "dynamic_load_factor",
    "coating_dft_min_um": "coating_dft_um", "motor_ip": "motor_ip_min",
    "control_cabinet_ip": "control_cabinet_ip_min", "cabinet_ip_min": "control_cabinet_ip_min",
    "bolt_end_distance_ratio_d0": "bolt_end_dist_ratio_d0",
    "bolt_edge_distance_ratio_d0": "bolt_edge_dist_ratio_d0",
    "bolt_pitch_ratio_d0": "bolt_pitch_min_ratio_d0",
    "transport_length_max_mm": "highway_transport_length_max_mm",
    "transport_width_max_mm": "highway_transport_width_max_mm",
    "transport_height_max_mm": "highway_transport_height_max_mm",
    "wrench_clearance_mm": "wrench_clearance_min_mm", "min_fillet_mm": "fillet_min_mm",
    "anti_derail_required": "anti_derail_hooks", "parking_lock_required": "wind_lock_clamps",
    "end_limits_required": "end_buffers_and_limits",
}


def normalize_corrosion_env(value: str) -> dict:
    """Map a requested ISO 12944 class or environment to the project coating profile.

    Named environments carry no inferred ISO grade. The specification retains the
    manufacturing package's existing DFT syntax, including the ASCII unit.
    """
    env, iso_class, dft = corrosion_profile(value)
    standard = "JT/T 722—2023"
    return {"corrosion_env": env, "iso_class": iso_class, "dft_min_um": dft,
            "coating_standard": standard, "coating_spec": f"{standard} / {env} DFT {dft} um"}


def _canonical(value) -> str:
    return json.dumps(to_plain(value), ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":"))


def _digest(payload: Mapping) -> str:
    body = {k: v for k, v in payload.items() if k != "contract_sha256"}
    return sha256(_canonical(body).encode("utf-8")).hexdigest()


def _status(conflicts, waivers) -> str:
    return "CONFLICT_BLOCKED" if conflicts else "WAIVER_REQUIRED" if waivers else "PASS"


@dataclass(frozen=True, slots=True)
class NormativeDesignContract(Mapping[str, Any]):
    schema: str
    engineering_release: bool
    status: str
    request: Mapping
    standard_packs: tuple
    governing_limits: Mapping
    clause_traceability: tuple
    rag_hits: tuple
    conflicts: tuple
    waivers: tuple
    provenance_tiers: Mapping
    contract_sha256: str

    def __post_init__(self):
        for f in fields(self):
            object.__setattr__(self, f.name, freeze_value(getattr(self, f.name)))
        require(verify_contract_sha256(self), "invalid or altered normative contract")

    def __iter__(self):
        return (f.name for f in fields(self))

    def __len__(self):
        return len(fields(self))

    def __getitem__(self, key):
        if key not in self.__dataclass_fields__:
            raise KeyError(key)
        return getattr(self, key)

    def to_dict(self) -> dict:
        return to_plain(self)

    def to_json(self) -> str:
        return _canonical(self)

    def limit(self, key: str):
        return self.governing_limits[_LIMIT_ALIASES.get(key, key)]["governing_value"]

    def verify(self) -> bool:
        return verify_contract(self)

    @classmethod
    def from_dict(cls, payload: Mapping) -> NormativeDesignContract:
        return _replay(payload, load_registry())


def verify_contract_sha256(contract: Mapping) -> bool:
    """Check canonical bytes, required top-level fields and permanent invariants."""
    try:
        return (
            isinstance(contract, Mapping)
            and set(contract) == set(NormativeDesignContract.__dataclass_fields__)
            and contract["schema"] == SCHEMA and contract["engineering_release"] is False
            and len(contract["standard_packs"]) == 18
            and contract["status"] == _status(contract["conflicts"], contract["waivers"])
            and all(w["requires_human_signoff"] is True for w in contract["waivers"])
            and contract["contract_sha256"] == _digest(contract)
        )
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def _replay(contract: Mapping, registry: NormativeRegistry) -> NormativeDesignContract:
    # Replaying against the sealed rules also catches a modified limit followed by a new hash.
    require(verify_contract_sha256(contract), "invalid contract SHA-256 or invariants")
    expected = adjudicate_normative_contract(contract["request"], registry=registry)
    require(expected.contract_sha256 == contract["contract_sha256"], "contract replay mismatch")
    return expected


def verify_contract(contract: Mapping) -> bool:
    try:
        _replay(contract, load_registry())
        return True
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def _rename(data, aliases: dict) -> dict:
    require(isinstance(data, Mapping), "expected a mapping")
    result = {}
    for name, value in data.items():
        require(isinstance(name, str), "invalid field name")
        key = aliases.get(name, name)
        require(key not in result, f"duplicate field: {key}")
        result[key] = value
    return result


def _normalize(raw: dict, registry: NormativeRegistry):
    raw = _rename(raw, _REQUEST_ALIASES)
    require(raw.pop("engineering_release", False) is False, "engineering_release must be false")
    require(not find_vendor_markers(_canonical(raw)), "non-neutral request")
    coating = normalize_corrosion_env(raw.pop("corrosion_env", "inland"))
    env, grade = coating["corrosion_env"], coating["iso_class"]
    if "iso_class" in raw:
        # A sealed ISO request replays with a canonical environment and an explicit class.
        recorded = normalize_corrosion_env(raw.pop("iso_class"))
        require(recorded["iso_class"] and recorded["corrosion_env"] == env
                and grade in (None, recorded["iso_class"]), "iso_class contradicts corrosion_env")
        grade = recorded["iso_class"]
    bounds = bind_limits(registry, env)
    span = number(raw.pop("span_m", 35.4), "span_m")
    rails = raw.pop("rail_count", 3)
    require(span > 0 and type(rails) is int and rails > 0, "invalid span or rail count")
    req = {"span_m": span, "rail_count": rails, "corrosion_env": env}
    if grade is not None:  # Leave pre-ISO requests and their digests byte-for-byte intact.
        req["iso_class"] = grade
    for key in ("work_wind_m_s", "park_wind_m_s"):
        req[key] = number(raw.pop(key, bounds[key].baseline), key)
    for key in ("query", "historical_case_id"):
        if key in raw:
            value = raw.pop(key)
            require(isinstance(value, str), f"expected text: {key}")
            if value.strip():
                req[key] = value.strip()
    if "top_k" in raw:
        k = raw.pop("top_k")
        require(type(k) is int and k >= 0, "invalid top_k")
        req["top_k"] = k
    for flag in ("historical_compatibility", "allow_historical_waiver"):
        if flag in raw:
            req[flag] = raw.pop(flag)
            require(type(req[flag]) is bool, f"expected boolean: {flag}")

    observations = {key: number(raw.pop(key), key) for key in ("headroom_mm", "clear_width_mm")
                    if key in raw}
    for name, tier in _LAYERS:
        proposals = _rename(raw.pop(name, {}), _LIMIT_ALIASES)
        if tier == Tier.HISTORY and "case_id" in proposals:
            case = proposals.pop("case_id")
            require(isinstance(case, str) and case.strip() and "historical_case_id" not in req,
                    "invalid historical case ID")
            req["historical_case_id"] = case.strip()
        if tier == Tier.OWNER:
            # Flat numeric limit keys are accepted for direct Python callers as well.
            for key, value in _rename(raw, _LIMIT_ALIASES).items():
                require(key not in proposals, f"duplicate proposal: {key}")
                proposals[key] = value
        normalized = {}
        for key in sorted(proposals):
            value = proposals[key]
            if key in ("headroom_mm", "clear_width_mm"):
                recorded = number(value, key)
                require(tier in (Tier.OWNER, Tier.HISTORY)
                        and observations.get(key, recorded) == recorded
                        and key not in req.get("historical_overrides", {}),
                        f"ambiguous observation: {key}")
                observations[key] = normalized[key] = recorded
                continue
            require(key in bounds, f"unknown normative limit: {key}")
            normalized[key] = parse_value(bounds[key], value)
            if bounds[key].direction in ("max", "lt"):
                require(normalized[key] > 0, f"non-positive upper bound: {key}")
        if normalized or tier == Tier.OWNER:
            req[name] = normalized
    req.update(observations)
    return req, bounds


def _conflict(decision: dict, value, tier: Tier, reason: str, code=ILLEGAL) -> dict:
    return {
        "code": code, "key": decision["key"], "requested_value": value,
        "requested_tier": tier.value, "reason": reason,
        **{k: decision[k] for k in ("governing_value", "governing_tier", "governing_source_id",
                                    "standard_code", "clause_ref")},
    }


def _decide(bound: Bound, req: dict, conflicts: list, registry: NormativeRegistry) -> dict:
    key = bound.key
    value, tier, source = bound.baseline, bound.tier, bound.rule_id
    overridden = []
    decision = {
        "key": key, "unit": bound.unit, "direction": bound.direction,
        "standard_code": bound.standard_code, "clause_ref": bound.clause_ref,
        "provenance_tier": bound.provenance_tier, "overridden_clauses": overridden,
    }

    def update():
        decision.update(governing_value=value, governing_tier=tier.value, governing_source_id=source)

    update()
    if key == "guard_height_mm":
        # A weaker general rule is contextual evidence, not an attempted relaxation.
        general = registry.get("GB3811-16")["numeric_limits"][key]
        overridden.append({"source_id": "GB3811-16", "tier": Tier.NATIONAL.value, "value": general,
                           "reason": "通用栏杆与检查车专用栏杆从严取值。"})
    proposals = []
    for layer, candidate_tier in _LAYERS:
        if candidate_tier == Tier.OWNER and key in ("work_wind_m_s", "park_wind_m_s"):
            if req[key] != bound.baseline:
                proposals.append((req[key], Tier.OWNER, f"request.{key}"))
        if key in req.get(layer, {}):
            proposals.append((req[layer][key], candidate_tier, f"{candidate_tier.value}.{key}"))

    for candidate, candidate_tier, candidate_source in proposals:
        if not bound.accepts(candidate, value, proposal=True):
            reason = "拟放宽当前受保护的限制，拒绝替换。"
            conflicts.append(_conflict(decision, candidate, candidate_tier, reason))
        elif candidate == value and list(Tier).index(candidate_tier) >= list(Tier).index(tier):
            reason = "限值相同，保留优先级较高的依据。"
        else:
            reason = "同值按层级优先。" if candidate == value else "按更严限值执行。"
            overridden.append({"source_id": source, "tier": tier.value, "value": value, "reason": reason})
            value, tier, source = candidate, candidate_tier, candidate_source
            update()
            continue
        overridden.append({"source_id": candidate_source, "tier": candidate_tier.value,
                           "value": candidate, "reason": reason})
    return decision


def _check_dimensions(req, bounds, decisions, conflicts, waivers):
    for name in INTERVALS:
        lo = decisions[f"{name}_min_mm"]
        hi = decisions[f"{name}_max_mm"]
        if lo["governing_value"] > hi["governing_value"]:
            conflicts.append(_conflict(hi, lo["governing_value"], Tier(lo["governing_tier"]),
                                       "上下限无交集。", "CONFLICT_EMPTY_INTERVAL"))

    history = req.get("historical_overrides", {})
    waiver_enabled = (req.get("allow_historical_waiver", False)
                      and req.get("historical_compatibility", True))
    for field in ("headroom_mm", "clear_width_mm"):
        if field not in req:
            continue
        name = field.removesuffix("_mm")
        tier = Tier.HISTORY if field in history else Tier.OWNER
        actual = req[field]
        for side in ("min", "max"):
            key = f"{name}_{side}_mm"
            decision = decisions[key]
            if bounds[key].accepts(actual, decision["governing_value"]):
                continue
            if (key == "headroom_max_mm" and actual > bounds[key].baseline
                    and waiver_enabled and field not in req["owner_overrides"]):
                waivers.append({
                    "code": "HISTORICAL_HEADROOM", "key": key, "requested_value": actual,
                    "governing_value": decision["governing_value"],
                    "case_id": req.get("historical_case_id"), "requested_tier": Tier.HISTORY.value,
                    "standard_code": decision["standard_code"], "clause_ref": decision["clause_ref"],
                    "requires_human_signoff": True, "reason": "历史净高超出表2，保留上限并提交人工复核。",
                })
            else:
                conflicts.append(_conflict(decision, actual, tier, "申报尺寸超出有效区间。"))

    if "headroom_mm" not in req and "headroom_mm" not in history:
        # Only an omitted dimension may take a default. Never clamp a recorded observation.
        lo, hi = (decisions[f"headroom_{s}_mm"]["governing_value"] for s in ("min", "max"))
        if lo <= hi:
            req["headroom_mm"] = max(lo, min(2180.0, hi))


def adjudicate_normative_contract(request: Mapping | None = None, *,
                                   registry: NormativeRegistry | None = None,
                                   **kwargs) -> NormativeDesignContract:
    """Resolve a frozen CLI request or equivalent keyword arguments. No external calls."""
    require(request is None or isinstance(request, Mapping), "request must be a mapping")
    raw = dict(request or {})
    require(not (raw.keys() & kwargs.keys()), "duplicate request keys")
    raw.update(kwargs)
    registry = registry or load_registry()
    req, bounds = _normalize(raw, registry)
    conflicts, waivers = [], []
    decisions = {k: _decide(b, req, conflicts, registry) for k, b in sorted(bounds.items())}
    _check_dimensions(req, bounds, decisions, conflicts, waivers)
    trace = [bounds[k].trace(d["governing_value"]) for k, d in decisions.items()]
    hits = OfflineRAG(registry).search(req["query"], req.get("top_k", 8)) if req.get("query") else []
    payload = {
        "schema": SCHEMA, "engineering_release": False, "status": _status(conflicts, waivers),
        "request": req, "standard_packs": registry.standard_packs, "governing_limits": decisions,
        "clause_traceability": trace, "rag_hits": hits, "conflicts": conflicts, "waivers": waivers,
        "provenance_tiers": registry.catalog["provenance_tiers"],
    }
    return NormativeDesignContract(**payload, contract_sha256=_digest(payload))
