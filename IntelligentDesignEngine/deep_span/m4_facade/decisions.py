"""Validated L4 telemetry and human-in-the-loop decisions. No solver imports at module load."""
from __future__ import annotations

from dataclasses import fields
import json
from pathlib import Path
from typing import Mapping

from .contracts import (canonical_sha256, neutral_copy, require_research_only, steering_weights, universal_weights)
from .envelopes import DEFAULT_EVENTS


def _events(path, events):
    if events is None:
        events = json.loads(Path(path or DEFAULT_EVENTS).read_text(encoding="utf-8-sig"))
    elif path is not None:
        raise ValueError("choose an events file or an inline stream")
    require_research_only(events)
    if isinstance(events, Mapping):
        events = events.get("evolution_events", events.get("events"))
    if not isinstance(events, (list, tuple)):
        raise ValueError("expected a JSON array of evolution events")

    checked = []
    seen = set()
    for row in events:
        if not isinstance(row, Mapping) or not row.get("event_id") or row["event_id"] in seen:
            raise ValueError("invalid or duplicated evolution event")
        seen.add(row["event_id"])
        if "payload_sha256" in row:
            from ..l4_surrogate.schema import EvolutionEvent, verify_seal
            item = EvolutionEvent(**{f.name: row[f.name] for f in fields(EvolutionEvent) if f.name in row})
            if not verify_seal(item):
                raise ValueError("invalid evolution event seal: " + item.event_id)
            projection = item.to_m4_facade_dict()
            if any(k in row and row[k] != v for k, v in projection.items()):
                raise ValueError("inconsistent evolution telemetry: " + item.event_id)
            row = projection
        elif path is not None or not row.get("verified_physics_sha256") or row.get("solver_converged") is not True:
            raise ValueError("missing verified evolution evidence")
        for key in ("before", "after"):
            if row.get("heldout_mae_" + key, row.get("mae_" + key)) != row.get("mae_" + key):
                raise ValueError("inconsistent held-out error")
        checked.append(dict(row))
    return checked


def evolution(facade, *, surrogate_events_path=None, evolution_events=None):
    rows = _events(surrogate_events_path, evolution_events)
    result = facade.build_evolution_panel(rows, strict=True).to_dict()
    heldout = [r for r in rows if r.get("error_scope") == "heldout_probe_mae"]
    result.update(
        schema="M4-EVOLUTION-1", model="ModalSpacePIGP", events_sha256=canonical_sha256(rows),
        source="stream" if evolution_events is not None else neutral_copy(Path(surrogate_events_path or DEFAULT_EVENTS).name),
        sealed_event_count=sum("payload_sha256" in r for r in rows),
        heldout_mae_curve=[dict(event_id=r["event_id"], before=r["mae_before"], after=r["mae_after"])
                           for r in heldout],
        sigma_curve=[dict(event_id=r["event_id"], before=r["sigma_before"], after=r["sigma_after"])
                     for r in rows],
    )
    return result


def _carry(previous, fresh):
    """Keep accepted obligations. Do not compound a percentage at each new baseline."""
    from ..l4_steering.schema import CatalogBlacklistEntry, DynamicConstraintOverride, TemporaryObstacleSpec

    active = previous["steering_contract"]
    before = previous["steering_diff_card"]["before_metrics"]
    unlocks = fresh.zone_lock_mask.unlocked_zones
    locks = [z for z in active["zone_lock_mask"]["locked_zones"] if z not in unlocks]
    blacklist = []
    for item in active["blacklist_entries"]:
        entry = CatalogBlacklistEntry(**{k: tuple(v) if isinstance(v, list) else v for k, v in item.items()})
        if entry not in fresh.blacklist_entries:
            blacklist.append(entry)
    constraints = []
    for row in active["constraint_overrides"]:
        item = dict(row)
        if item["relative_to_baseline"]:
            metric, unit = {"cost_reduction_pct": ("cost_cny", "CNY"),
                            "mass_reduction_pct": ("mass_kg", "kg")}[item["metric"]]
            operator = {">=": "<=", ">": "<", "<=": ">=", "<": ">", "==": "=="}[item["operator"]]
            item.update(metric=metric, unit=unit, operator=operator, relative_to_baseline=False,
                        threshold=before[metric] * (1 - item["threshold"] / 100))
        limit = DynamicConstraintOverride(**item)
        if limit not in fresh.constraint_overrides:
            constraints.append(limit)
    obstacles = [TemporaryObstacleSpec(**o) for o in active["temporary_obstacles"]]
    return dict(extra_locks=locks, extra_blacklist=blacklist, extra_constraints=constraints,
                extra_obstacles=[o for o in obstacles if o not in fresh.temporary_obstacles])


def decide(text, baseline, candidates, weights=None, explicit_weights=None, *, previous=None):
    from ..l4_steering import compile_steering_instruction, apply_steering_to_candidates
    require_research_only([baseline, candidates])
    text = neutral_copy(text)
    contract = compile_steering_instruction(
        text, baseline_design=baseline, baseline_weights=steering_weights(weights),
        explicit_weights=steering_weights(explicit_weights) if explicit_weights is not None else None)
    if previous is not None:
        carry = _carry(previous, contract)
        if any(carry.values()):
            # The current weights already reflect prior preference boosts.
            contract = compile_steering_instruction(
                text, baseline_design=baseline, baseline_weights=steering_weights(weights),
                explicit_weights=contract.objective_weights, **carry)
    card = apply_steering_to_candidates(contract, baseline, candidates)
    if not (contract.verify_seal() and card.verify_seal()):
        raise ValueError("steering receipt did not verify")
    return dict(schema="M4-STEERING-1", decision_status=card.decision_status,
                steering_contract=contract.to_dict(), facade_request_patch=contract.to_facade_request_patch(),
                steering_diff_card=card.to_dict(), weights=universal_weights(card.objective_weights),
                selected_design_id=card.selected_design_id, engineering_release=False)
