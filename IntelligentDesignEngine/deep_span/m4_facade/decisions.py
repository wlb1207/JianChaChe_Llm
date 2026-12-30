"""Validated L4 telemetry and human-in-the-loop decisions. No solver imports at module load."""
from __future__ import annotations

from dataclasses import fields
import json
import re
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


def evolution(facade, *, surrogate_events_path=None, evolution_events=None, persistent_store_path=None):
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
    if persistent_store_path is not None:
        import hashlib
        from ..l4_surrogate.study_data import DOE_NAME
        from .envelopes import WAVE1
        from .model_cache import local_file, read_observations
        store = local_file(persistent_store_path)
        digest = hashlib.sha256((WAVE1 / DOE_NAME).read_bytes()).hexdigest()
        result["persistent_sample_count"] = len(read_observations(store, digest))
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
                extra_obstacles=obstacles)


def _material_scope(text):
    """Give the shared compiler canonical zone names for bilingual grade edits."""
    from ..l4_steering.compiler import _detect_material_in_clause, _unknown_grade
    clauses = re.split(r"([,，。；;])", text)
    for i, clause in enumerate(clauses):
        if _unknown_grade(clause):
            continue
        if not (_detect_material_in_clause(clause.lower()) or re.search(
                r"材质|材料|钢材|\bmaterial\b|\bgrade\b", clause, re.I)):
            continue
        for zone, pattern in (
            ("root_truss", r"根部(?:主桁|桁架|弦杆)?|\broot[ -]truss\b"),
            ("mid_truss", r"跨中(?:主桁|桁架|弦杆)?|\bmid[ -]truss\b"),
            ("outer_truss", r"外侧主桁|外段主桁|\bouter[ -]truss\b"),
        ):
            clause = re.sub(pattern, " " + zone + " ", clause, flags=re.I)
        clauses[i] = clause
    return "".join(clauses).strip()


def _scope_grade_locks(text):
    """Lock a requested grade via its substitution constraint, not the old section."""
    from ..l4_steering.compiler import _unknown_grade
    clauses = re.split(r"([,，。；;])", text)
    for i, clause in enumerate(clauses):
        if _unknown_grade(clause):
            continue
        if (re.search(r"材料|材质|钢材|\bmaterial\b|\bgrade\b", clause, re.I)
                and not re.search(r"截面|登车|接口|轮距|外形|拓扑|解锁|取消|\b(section|interface|unlock|topology)\b",
                                  clause, re.I)):
            clauses[i] = re.sub(r"锁定|固定|保持|\block\b|\bfix\b", "指定", clause, flags=re.I)
    return "".join(clauses)


def _extra_entries(text, baseline, material_zones, blacklisted_sections):
    from ..l4_steering import (CatalogBlacklistEntry, M1_CANONICAL_ZONES,
                               map_steering_zones_to_m1_zones)
    from ..l4_steering.compiler import _detect_material_in_clause, _matches_zone_keywords, _unknown_grade
    if not isinstance(blacklisted_sections, (list, tuple)):
        raise ValueError("blacklisted_sections must be a list")
    entries = []
    for code in blacklisted_sections:
        if not isinstance(code, str) or not re.fullmatch(r"(?i)(RHS|SHS|BOX)_\d+(?:[x×]\d+){0,2}", code):
            raise ValueError("invalid section code")
        entries.append(CatalogBlacklistEntry("section", code, reason="explicit_ban"))
    if material_zones is not None and not isinstance(material_zones, Mapping):
        raise ValueError("material_zones must be an object")
    materials = map_steering_zones_to_m1_zones(material_zones or {}, strict=True)
    sources = {}
    for original in re.split(r"[,，。；;]", text):
        clause = original.lower()
        if _unknown_grade(clause):
            continue
        if not (re.search(r"锁定|固定|保持|\block\b|\bfix\b", clause)
                and re.search(r"材质|材料|钢材|material|grade", clause)
                and not re.search(r"解锁|取消|unlock", clause)):
            continue
        grade = _detect_material_in_clause(clause)
        targets = map_steering_zones_to_m1_zones(_matches_zone_keywords(clause)) or M1_CANONICAL_ZONES
        for zone in targets:
            value = grade or baseline.get("material_zones", {}).get(zone)
            if value and zone not in materials:
                materials[zone] = value
                sources[zone] = _scope_grade_locks(original).strip()
    for zone, grade in materials.items():
        if not isinstance(grade, str) or not grade.strip():
            raise ValueError("Material grade must be a non-empty identifier")
        entries.append(CatalogBlacklistEntry(
            "material", "NON_" + grade, affected_zones=(zone,), preferred_substitutes=(grade,),
            reason="material_substitution", source_quote=sources.get(zone, "material_zones")))
    return entries


def decide(text, baseline, candidates, weights=None, explicit_weights=None, *, previous=None,
           material_zones=None, blacklisted_sections=(), llm_parser=None):
    from ..l4_steering import compile_steering_instruction, apply_steering_to_candidates
    require_research_only([baseline, candidates])
    text = _material_scope(neutral_copy(text))
    extra = _extra_entries(text, baseline, material_zones, blacklisted_sections)
    if any(e.target_kind == "material" for e in extra):
        text = _scope_grade_locks(text)
    contract = compile_steering_instruction(
        text, baseline_design=baseline, baseline_weights=steering_weights(weights),
        extra_blacklist=extra, llm_parser=llm_parser,
        explicit_weights=steering_weights(explicit_weights) if explicit_weights is not None else None)
    if previous is not None and contract.decision_status != "UNRECOGNIZED_CLAUSES":
        carry = _carry(previous, contract)
        if any(carry.values()):
            carry["extra_blacklist"].extend(extra)
            # The current weights already reflect prior preference boosts.
            contract = compile_steering_instruction(
                text, baseline_design=baseline, baseline_weights=steering_weights(weights),
                explicit_weights=contract.objective_weights, llm_parser=llm_parser, **carry)
    card = apply_steering_to_candidates(contract, baseline, candidates)
    if not (contract.verify_seal() and card.verify_seal()):
        raise ValueError("steering receipt did not verify")
    return dict(schema="M4-STEERING-1", decision_status=card.decision_status,
                unrecognized_clauses=list(contract.unrecognized_clauses),
                has_unrecognized_clauses=contract.has_unrecognized_clauses, warning_zh=contract.warning_zh,
                steering_contract=contract.to_dict(), facade_request_patch=contract.to_facade_request_patch(),
                steering_diff_card=card.to_dict(), weights=universal_weights(card.objective_weights),
                selected_design_id=card.selected_design_id, engineering_release=False)
