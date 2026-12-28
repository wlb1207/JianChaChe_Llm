"""Ranked causal lessons with no hard candidate veto."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import Any, Iterable, Mapping

from .envelope_and_schemes import canonical_bytes


@dataclass(frozen=True)
class SoftLesson:
    memory_id: str
    bridge_id: str
    topology_family: str
    diagnosis: Mapping[str, Any]
    verified: bool
    rank_weight: float
    engineering_release: bool = False

    def to_dict(self) -> dict[str, Any]:
        return dict(memory_id=self.memory_id, bridge_id=self.bridge_id,
                    topology_family=self.topology_family,
                    diagnosis=dict(self.diagnosis), verified=self.verified,
                    rank_weight=self.rank_weight, hard_veto=False,
                    engineering_release=False)


class SoftCausalMemory:
    """Retrieval returns ranked priors and cautions for the prompt only."""

    def __init__(self, lessons: Iterable[Mapping[str, Any]] = ()):
        self._lessons: list[SoftLesson] = []
        for row in lessons:
            self.add(row)

    def add(self, row: Mapping[str, Any]) -> SoftLesson:
        memory_id = str(row.get("memory_id") or "CM_" + hashlib.sha256(
            canonical_bytes(row)).hexdigest()[:16])
        lesson = SoftLesson(
            memory_id=memory_id,
            bridge_id=str(row.get("bridge_id", "")),
            topology_family=str(row.get("topology_family", "")),
            diagnosis=dict(row.get("diagnosis", {})),
            verified=bool(row.get("verified", row.get("zero_clash_verified", False))),
            rank_weight=float(row.get("rank_weight", 1.0)),
        )
        self._lessons.append(lesson)
        return lesson

    def retrieve(self, *, bridge_id: str, topology_family: str,
                 limit: int = 4) -> dict[str, Any]:
        eligible = (item for item in self._lessons if item.verified and item.bridge_id != bridge_id)
        chosen = sorted(eligible,key=lambda item:(item.rank_weight,
                         item.topology_family==topology_family,item.memory_id),reverse=True)[:limit]
        return dict(priors=[item.to_dict() for item in chosen],
                    cautions=[dict(memory_id=item.memory_id,
                                   mechanism=item.diagnosis.get("failure_mode",
                                   item.diagnosis.get("failure_regime", "")),
                                   rank_weight=item.rank_weight,
                                   hard_veto=False) for item in chosen],
                    candidate_vetoes=[], hard_kill_vetoes=False,
                    engineering_release=False)
