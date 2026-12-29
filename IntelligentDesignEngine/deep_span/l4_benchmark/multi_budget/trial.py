"""One isolated stream cell. No imports of HTTP clients or solver launchers."""
from __future__ import annotations

from itertools import product
import random
import re

from ... import l4_causal as causal
from ...m2_core.active_mf_agent import T3_ACTIONS
from .. import deterministic_baselines as base
from .. import evaluation_book as ledger
from ..blind24_generator import ORDER_SEED
from ..causal_adapter import SubgraphActionGrammar as Grammar, to_bridge_fingerprint
from ..measurements import diagnosis, verdict
from . import ARMS
from .policy import classify_failure, failure_regimes, recovery_moves

# These are the only current-trial fields an external proposer can receive.
_PUBLIC = ("verified", "mass_kg", "violation", "stress_mpa", "peak_util", "acc_z", "acc_y",
           "lambda_cr", "rail_kn", "seat_kn", "wheel_kn", "k_nom", "k_105", "k_park",
           "weld_angle_deg", "regime", "failure_strategy", "failures", "mse_6zone_pct")
_GEOMETRY = ("span_m", "rail_seats_mm", "polyline", "obstacles", "access", "interface_lock")


def _measurement(case, raw, recipe):
    ledger.checked(raw)
    if raw["bridge_id"] != case.spec.name or raw["span_mm"] != case.spec.bridge.span:
        raise causal.PrefixLeakageError("Measurement belongs to another bridge")
    if ("request_id" in raw and raw["request_id"] != ledger.request_id(case, recipe)):
        raise causal.PrefixLeakageError("Measurement belongs to another proposal")
    if (raw.get("engineering_release") is not False or raw["mass_kg"] <= 0 or
            not re.fullmatch("[0-9a-f]{64}", raw["physics_sha256"])):
        raise ValueError("Invalid measurement identity")
    row = causal.canonical_normalize(raw)
    # No callback-supplied feasibility, ranking score or diagnosis is trusted.
    row.update(verdict(row))
    row.pop("failure_regime", None)
    row["diagnosis"] = diagnosis(row).to_dict()
    row["failure_strategy"] = row["diagnosis"]["failure_regime"]
    row["regime"] = classify_failure(row)
    return row


def _repairs(parent, turn):
    for regime in failure_regimes(parent.row):
        for label, moves in recovery_moves(regime):
            yield label, base.combine(parent.recipe, moves)
    for moves in base._rule_moves(parent, turn):
        yield "mse_repair", base.combine(parent.recipe, moves)
    # More than 48 independent combinations even if every local move repeats.
    for moves in product(*(base.GENES[k] for k in ("root", "leg", "web", "tie"))):
        yield "stock_exploration", base.combine(parent.recipe, moves)


def _llm_choice(propose, case, budget, index, trace, parent, suggestions, transfers):
    # A deep JSON copy, never a handle to the case object, graph or registry.
    env = case.envelope.record()
    history = [dict(slot=t["slot"], recipe=t["recipe"], status=t["status"],
                    outcome={k: t["outcome"][k] for k in _PUBLIC} if "outcome" in t else None)
               for t in trace]
    context = causal.canonical_normalize(dict(
        budget=budget, slot=index, geometry={k: env[k] for k in _GEOMETRY},
        loads=dict(wind_pa=case.spec.bridge.work_pa, park_pa=case.spec.bridge.park_pa,
                   slope_pct=case.spec.bridge.slope, wheel_limit_kn=case.spec.bridge.wheel_kn),
        parent_index=parent.index, history=history, allowed_operators=sorted(T3_ACTIONS),
        recovery_options=[dict(kind=label, recipe=keys) for label, keys in suggestions],
        prefix_options=[list(keys) for keys in transfers], engineering_release=False))
    # External exceptions and invalid payloads must never leak raw service text.
    try:
        reply = propose(context)
    except Exception:
        return None, (), "adapter_error"
    try:
        if isinstance(reply, dict):
            ledger.checked(reply)
            if set(reply) - {"operators", "parent_index", "engineering_release"}:
                raise ValueError
            at = reply.get("parent_index", parent.index)
            ops = reply["operators"]
        else:
            at, ops = parent.index, reply
        if not isinstance(ops, (tuple, list)) or not 1 <= len(ops) <= len(T3_ACTIONS):
            raise ValueError
        edits = Grammar.lower(case.spec, ops)
        if (any(k not in T3_ACTIONS for k in edits) or len(base.combine(edits)) != len(edits)
                or (at is not None and (type(at) is not int or at not in range(index)
                                        or "outcome" not in trace[at]))):
            raise ValueError
        parents = () if at is None else (at,)
        keys = base.combine(() if at is None else trace[at]["recipe"], edits)
        kind = next((label for label, recipe in suggestions if keys == recipe), "llm_proposal")
        return keys, parents, kind
    except (KeyError, TypeError, ValueError):
        return None, (), "invalid_proposal"


def _transfers(case, graph, fp, first, arrival):
    if graph is None or first.index != 0 or not graph.cards:
        return {}
    result = {}
    for rec in graph.retrieve(query_regime=fp, query_diagnosis=diagnosis(first.row),
                              top_k=3, current_arrival_index=arrival,
                              exclude_bridge_id=fp.bridge_id, strict_prefix=True):
        if not rec.circuit_open and not rec.is_placebo:
            result[base.combine(Grammar.lower(case.spec, rec.operator_sequence))] = rec
    return result


def run_trial(case, budget, arm, arrival, graph, evaluator, propose):
    rows, population, trace = [], [], []
    seen, measured = set(), set()
    transfer = None
    rng = random.Random(f"{ORDER_SEED}|{case.spec.name}|NSGA_II")
    fp = to_bridge_fingerprint(case.spec, case.envelope)
    starts = len(base.STARTS)
    for slot in range(budget):
        parents, suggestions, offers = (), [], {}
        if slot < starts:
            keys, kind = base.combine(base.STARTS[slot]), "fixed_start"
        else:
            if not rows:
                raise ValueError("No measurable start. Refusing to invent a mass for inference")
            parent = min(rows, key=base.Candidate.rank)
            if arm == "NSGA_II" and len(population) >= 2:
                for _ in range(60):
                    child, parents = base._offspring(population, rng)
                    keys, kind = base.combine(child), "crossover_mutation"
                    if keys not in seen:
                        break
            else:
                for label, keys in _repairs(parent, slot - starts):
                    if keys not in seen and all(keys != k for _, k in suggestions):
                        suggestions.append((label, keys))
                        if len(suggestions) >= 3:
                            break
                kind, keys = suggestions[0]
                parents = (parent.index,)
                if graph is not None and transfer is None and len(rows) >= starts and rows[starts-1].index == starts-1:
                    offers = {k: v for k, v in _transfers(case, graph, fp, rows[0], arrival).items()
                              if k not in seen}
                if arm == ARMS[-1]:
                    keys, parents, kind = _llm_choice(propose, case, budget, slot, trace, parent,
                                                      suggestions, offers)
                elif offers and slot == budget - 1:
                    keys, parents = next(iter(offers)), (rows[0].index,)
                if keys in offers:
                    kind = "prefix_transfer"
        entry = dict(slot=slot, recipe=keys, kind=kind, parents=list(parents),
                     proposer_called=arm == ARMS[-1] and slot >= starts,
                     evaluator_called=False, engineering_release=False)
        trace.append(entry)
        if keys is None or keys in seen:
            entry["status"] = kind if keys is None else "duplicate_proposal"
            continue
        seen.add(keys)
        entry["evaluator_called"] = True
        raw = evaluator(case, keys)
        if raw is None:
            entry["status"] = "geometry_refusal"
            continue
        row = _measurement(case, raw, keys)
        physical = row["physics_sha256"]
        if physical in measured:
            entry["status"] = "duplicate_physics"
            continue
        measured.add(physical)
        child = base.Candidate(slot, keys, row)
        rows.append(child)
        entry.update(status="measured", outcome={k: row[k] for k in
                     (*_PUBLIC, "physics_sha256", "zero_clash", "margin_1pct")},
                     measurement_sha256=causal.sha256_canonical(row))
        if arm == "NSGA_II":
            population = base._survive([*population, child]) if len(population) >= starts else [*population, child]
        if keys in offers:
            transfer = (offers[keys], child)
            entry["prefix_skill_id"] = transfer[0].skill_id

    def finish():
        if graph is None or len(rows) <= starts or rows[starts - 1].index != starts - 1:
            return {}
        return base._update_graph(graph, fp, rows, arrival, transfer, case.spec)

    return min(rows, key=base.Candidate.rank), trace, finish
