"""Read-only, digest-bound Wave 4B inventory and monotone constraint adjudication."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from . import ROOT

Json = dict[str, Any]
COUNTS = {"standards": 54, "cases": 46, "mother_vehicle": 23,
          "parameter_constraints": 121, "functional_modules": 13, "simulation_knowledge": 15}
PACK_COUNTS = {"GB_4053_2_2009": 3, "GB_50017_2017": 10, "GB_50429_2007": 4,
               "GB_50661_2011": 4, "GB_T_1591_2018": 3, "GB_T_3811_2008": 16,
               "GB_T_6728_2025": 4, "GB_T_DRAWING_SPEC": 4, "JT_T_1430_2022": 6}
CONFIG = "LlmWpfPrototype/Config/"
MATERIAL_CATALOG = CONFIG + "material-catalog.json"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class KnowledgeRecord:
    StoreId: str
    SourceId: str
    Title: str
    Snippet: str
    Provenance: str


@dataclass(frozen=True, slots=True)
class KnowledgeBase:
    records: tuple[KnowledgeRecord, ...]
    rule_ids: Mapping[str, str]
    materials: Mapping[str, Mapping[str, float]]
    store_sha256: Mapping[str, str]
    source_sha256: Mapping[str, str]
    evidence_sha256: str

    @classmethod
    def load(cls, root: Path = ROOT) -> KnowledgeBase:
        """Join live catalogue rows with exact serialized entries from the offline replay.

        The ten named source files do not by themselves contain 272 rows. The
        additional 178 entries and original 54 excerpts are pinned to the sealed
        six-store JSON digests. No access to a solver pool, desktop DB or WPF.
        """
        evidence = (root / "docs/wave4b_kb_evidence.json").read_bytes()
        ledger = json.loads(evidence)
        supplement = json.loads(Path(__file__).with_name("wave4b_knowledge_supplement.json").read_bytes())
        if (_sha(evidence) != supplement["wave4b_evidence_sha256"] or ledger["store_counts"] != COUNTS
                or ledger["quarantined_leak_count"] != 0 or ledger["total_count"] != 272
                or supplement["engineering_release"] is not False):
            raise ValueError("Wave 4B receipt mismatch")
        inputs: dict[str, str] = {}

        def read(path: Path) -> Json:
            key = path.relative_to(root).as_posix()
            data = path.read_bytes()
            inputs[key] = _sha(data)
            if inputs[key] != ledger["source_sha256"].get(key):
                raise ValueError(f"knowledge source changed: {key}")
            return json.loads(data)

        catalog = read(root / CONFIG / "engineering-knowledge-catalog.json")["entries"]
        if len(catalog) != 40:
            raise ValueError("catalog count mismatch")
        rules: dict[str, str] = {}
        packs: dict[str, int] = {}
        for path in sorted((root / "LlmWpfPrototype/KnowledgeBase").glob("*/*_key_rules.json")):
            pack = read(path)
            if pack["verified"] is not True or path.parent.name in packs:
                raise ValueError("unverified or duplicate standard pack")
            packs[path.parent.name] = len(pack["rules"])
            for rule in pack["rules"]:
                source_id = (path.parent / rule["file"]).relative_to(root).as_posix()
                rules[rule["id"]] = source_id
        if packs != PACK_COUNTS or len(rules) != 54:
            raise ValueError("standard pack or rule count mismatch")
        records: list[KnowledgeRecord] = []
        hashes: dict[str, str] = {}
        for store, count in COUNTS.items():
            rows = supplement["stores"][store] + [r for r in catalog if r["StoreId"] == store]
            canonical = json.dumps(rows, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
            hashes[store] = _sha(canonical.encode())
            if (len(rows) != count or hashes[store] != ledger["store_sha256"][store]
                    or any(r["StoreId"] != store or not r["Provenance"] for r in rows)):
                raise ValueError(f"inventory mismatch: {store}")
            records.extend(KnowledgeRecord(**row) for row in rows)
        if (len({r.SourceId for r in records}) != 272
                or set(rules.values()) != {r.SourceId for r in records if r.StoreId == "standards"}):
            raise ValueError("unresolved or duplicated source identifiers")
        materials = {m["code"]: MappingProxyType({k: v for k, v in m.items()
                                                  if type(v) in (int, float)})
                     for m in read(root / MATERIAL_CATALOG)["materials"]}
        return cls(tuple(records), MappingProxyType(rules), MappingProxyType(materials),
                   MappingProxyType(hashes), MappingProxyType(inputs), _sha(evidence))

    def query(self, text: str = "", *, store_id: str | None = None,
              source_id: str | None = None) -> tuple[KnowledgeRecord, ...]:
        source = self.rule_ids.get(source_id, source_id) if source_id else source_id
        return tuple(r for r in self.records if (store_id is None or r.StoreId == store_id)
                     and (source is None or r.SourceId == source)
                     and text.casefold() in " ".join((r.Title, r.Snippet, r.SourceId, r.Provenance)).casefold())

    def get(self, source_id: str) -> KnowledgeRecord:
        hits = self.query(source_id=source_id)
        if len(hits) != 1:
            raise KeyError(source_id)
        return hits[0]

    def audit(self) -> Json:
        return {"engineering_release": False, "total_count": len(self.records),
                "unique_sources": len({r.SourceId for r in self.records}),
                "store_counts": {k: len(self.query(store_id=k)) for k in COUNTS},
                "pack_count": len(PACK_COUNTS), "rules_per_pack": dict(PACK_COUNTS),
                "rule_count": len(self.rule_ids), "catalog_count": 40,
                "supplemental_count": len(self.records) - 40 - len(self.rule_ids),
                "verified_store_sha256": dict(self.store_sha256), "input_sha256": dict(self.source_sha256),
                "wave4b_evidence_sha256": self.evidence_sha256, "quarantined_leak_count": 0}


class Tier(StrEnum):
    OWNER = "owner_contract"
    ENTERPRISE = "enterprise_internal"
    NATIONAL = "national_standard"
    HISTORY = "historical_case"


BADGES = MappingProxyType({
    "NORM_DIRECT": "直接规则或已声明条款，适用范围见来源",
    "CALIBRATED_SURROGATE": "仅限带校准区间及适用域记录的代理预测",
    "ANSYS_VERIFIED": "仅限同构型、同工况并持有求解验收回执的响应",
})
ILLEGAL = "CONFLICT_ILLEGAL_RELAXATION"
# The direction of a deflection denominator is opposite to that of a displacement.
MINIMA = frozenset({
    "cantilever_divisor", "midspan_divisor", "al_cantilever_divisor", "al_midspan_divisor",
    "min_clearance_mm", "work_wind_pa", "park_wind_pa", "work_wind_m_s", "park_wind_m_s",
    "min_kq", "steel_plate_mm", "steel_stair_mm", "al_plate_mm", "guard_height_mm",
    "guard_load_n_per_m", "stair_handrail_n", "rated_payload_min_kn", "point_load_min_kn",
    "headroom_min_mm",
})
MAXIMA = frozenset({"wheel_limit_kn", "stress_utilization", "stability_utilization",
                   "allowable_stress_mpa", "headroom_max_mm"})
BAND = "frequency_avoid_hz"
ScalarOrBand = float | tuple[float, float]
INDEXED_LIMITS = (
    ("JT1430-01", Tier.NATIONAL, dict(headroom_min_mm=1800, headroom_max_mm=2200)),
    ("JT1430-02", Tier.NATIONAL, dict(cantilever_divisor=400, midspan_divisor=800,
         al_cantilever_divisor=250, al_midspan_divisor=500, work_wind_m_s=13.8,
         rated_payload_min_kn=15, point_load_min_kn=3.5)),
    ("JT1430-05", Tier.NATIONAL, dict(guard_height_mm=1200)),
    ("GB3811-16", Tier.NATIONAL, dict(guard_height_mm=1000, guard_load_n_per_m=300)),
    ("GB4053-2-03", Tier.NATIONAL, dict(stair_handrail_n=890)),
    ("GB4053-2-02", Tier.NATIONAL, dict(steel_stair_mm=4)),
    ("GB50429-03", Tier.NATIONAL, dict(al_plate_mm=5)),
    ("GB3811-07", Tier.NATIONAL, dict(stress_utilization=1)),
    ("GB50017-05", Tier.NATIONAL, dict(stability_utilization=1)),
    ("constraint.plate", Tier.ENTERPRISE, dict(steel_plate_mm=3.5, al_plate_mm=5)),
    ("sim.clearance", Tier.ENTERPRISE, dict(min_clearance_mm=150)),
    ("sim.wind", Tier.ENTERPRISE, dict(work_wind_pa=125)),
)
STUDY_LIMITS = (
    ("min_kq", 1.5, "研究预筛比值，另验 GB3811-11 分工况力矩"),
    ("frequency_avoid_hz", (1.5, 3.0), "任务约定的人行激励避让带，待模态复核"),
    ("park_wind_m_s", 30, "研究驻车抗风能力基线，现场须高于桥址设计基准风速"),
)


@dataclass(frozen=True, slots=True)
class Clause:
    key: str
    value: ScalarOrBand
    tier: Tier | str
    source_id: str
    provenance: str = ""
    # Historical observations and baselines do not petition for a waiver.
    request: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "tier", Tier(self.tier))
        if not self.source_id.strip() or type(self.request) is not bool:
            raise ValueError("invalid source or request flag")
        if self.key not in MINIMA | MAXIMA | {BAND}:
            raise ValueError(f"unknown normative quantity: {self.key}")
        values = self.value if isinstance(self.value, (list, tuple)) else (self.value,)
        if any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in values):
            raise ValueError("limits must be positive and finite")
        if self.key == BAND:
            if len(values) != 2 or values[0] >= values[1]:
                raise ValueError("expected an ordered frequency interval")
            object.__setattr__(self, "value", tuple(values))
        elif type(self.value) not in (int, float):
            raise ValueError("expected a scalar")


@dataclass(frozen=True, slots=True)
class NormativeDecision:
    key: str
    governing_value: float | tuple[tuple[float, float], ...]
    governing_tier: str
    governing_source_id: str
    provenance: str
    direction: str
    overridden_clauses: tuple[Json, ...]
    contributing_sources: tuple[str, ...]
    badge: str = "NORM_DIRECT"


@dataclass(frozen=True, slots=True)
class NormativeAdjudicationReceipt:
    decisions: Mapping[str, NormativeDecision]
    conflicts: tuple[Json, ...]
    clauses: tuple[Clause, ...]
    status: str
    engineering_release: bool = field(default=False, init=False)

    def limit(self, key: str) -> float:
        return float(self.decisions[key].governing_value)

    def to_dict(self) -> Json:
        return {"status": self.status, "engineering_release": False, "badges": dict(BADGES),
                "decisions": {k: asdict(v) for k, v in self.decisions.items()},
                "conflicts": list(self.conflicts), "clauses": [asdict(c) for c in self.clauses]}


def _priority(c: Clause) -> tuple[int, str, str]:
    return list(Tier).index(Tier(c.tier)), c.source_id, str(c.value)


def _bands(rows: list[Clause]) -> tuple[tuple[float, float], ...]:
    merged: list[tuple[float, float]] = []
    for lo, hi in sorted(c.value for c in rows if isinstance(c.value, tuple)):
        if not merged or lo > merged[-1][1]:
            merged.append((lo, hi))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
    return tuple(merged)


class NormativeHierarchy:
    """Tier decides ties and authority. A higher tier cannot waive safety floors."""

    def __init__(self, knowledge: KnowledgeBase | None = None) -> None:
        self.knowledge = knowledge or KnowledgeBase.load()

    def baseline(self) -> tuple[Clause, ...]:
        rows: list[Clause] = []

        for source, tier, limits in INDEXED_LIMITS:
            r = self.knowledge.get(source)
            for key, value in limits.items():
                rows.append(Clause(key, value, tier, r.SourceId, f"{source} · {r.Provenance}", False))
        # Explicit study settings, never attributed to a national standard.
        for key, value, detail in STUDY_LIMITS:
            rows.append(Clause(key, value, Tier.ENTERPRISE, "study." + key, detail, False))
        return tuple(rows)

    def adjudicate(self, clauses: Iterable[Clause] = ()) -> NormativeAdjudicationReceipt:
        inputs = tuple(clauses)
        rows = [*self.baseline(), *inputs]
        for mode in ("work", "park"):
            speeds = [c for c in rows if c.key == mode + "_wind_m_s"]
            for speed in speeds:
                rows.append(Clause(mode + "_wind_pa", 0.625 * float(speed.value) ** 2, speed.tier,
                                   speed.source_id, speed.provenance + " · GB3811-05 p=0.625v²", False))
        decisions: dict[str, NormativeDecision] = {}
        conflicts: list[Json] = []
        for key in sorted({c.key for c in rows}):
            group = sorted((c for c in rows if c.key == key), key=_priority)
            is_band = key == BAND
            sign = 1 if key in MINIMA else -1
            winner = group[0] if is_band else max(group, key=lambda c: sign * float(c.value))
            value = _bands(group) if is_band else float(winner.value)
            direction = "avoid_union" if is_band else ("min" if sign == 1 else "max")
            overrides: list[Json] = []
            for c in group:
                # A proposed replacement may not cut into a protected interval.
                for bound in group:
                    if not c.request or bound is c:
                        continue
                    protected = (bound.tier != Tier.HISTORY and
                                 (bound.tier == Tier.NATIONAL or not bound.request
                                  or _priority(bound)[0] < _priority(c)[0]))
                    if not protected:
                        continue
                    if is_band:
                        lo, hi = c.value
                        a, b = bound.value
                        weaker = max(lo, a) <= min(hi, b) and (lo > a or hi < b)
                    else:
                        weaker = sign * (float(c.value) - float(bound.value)) < 0
                    if weaker:
                        conflicts.append({"code": ILLEGAL, "key": key, "source_id": c.source_id,
                                          "requested": c.value, "protected_source_id": bound.source_id,
                                          "protected": bound.value, "reason": "拟放宽受保护的上级条款或安全底线，拒绝替换。"})
                        break
                if c is winner or is_band:
                    continue
                reason = ("数值相同，按规范层级及来源编号确定主控依据。" if c.value == value else
                          f"从严取{'较高下限' if sign == 1 else '较低上限'} {value:g}，不采用 {c.value:g}。")
                overrides.append({**asdict(c), "reason": reason})
            decisions[key] = NormativeDecision(
                key, value, str(winner.tier), winner.source_id, winner.provenance, direction,
                tuple(overrides), tuple(c.source_id for c in group if is_band or c.value == value))
        if decisions["headroom_min_mm"].governing_value > decisions["headroom_max_mm"].governing_value:
            conflicts.append({"code": "EMPTY_INTERVAL", "key": "headroom_mm", "reason": "净高上下限无交集。"})
        status = ILLEGAL if any(c["code"] == ILLEGAL for c in conflicts) else (
            "CONFLICT_EMPTY_INTERVAL" if conflicts else "OK")
        return NormativeAdjudicationReceipt(MappingProxyType(decisions), tuple(conflicts), inputs, status)
