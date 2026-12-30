"""An optional single-model transport. Only validated edits reach the stock compiler."""
from __future__ import annotations

from .contracts import canonical_json
from .rewrites import DEPTHS, LOCK_FIELDS, STAYS, STOCK_ACTIONS, WALLS, WEBS, _edit, grammar_actions, recipe_key

MODEL = "gpt-6.1-sol"


def _vocabulary(req, choice):
    from ..m2_core.active_mf_agent import T3_ACTIONS
    moves = STOCK_ACTIONS | {"web_topology_" + w for w in WEBS} | {"portal_stays_" + s for s in STAYS}
    moves |= {"depth_" + str(d) for d in DEPTHS} | {"web_" + str(w) for w in WALLS}
    moves |= {"framing_portal_straight", "framing_haunched_root", "framing_fish_belly"}
    locked = {LOCK_FIELDS.get(k, k) for k in choice["steering_contract"]["zone_lock_mask"]["locked_zones"]}
    if req.web_topology or req.brace_topology:
        locked.add("web_topology")
    for k in ("framing_mode", "portal_stays"):
        if getattr(req, k):
            locked.add(k)
    loci = {op: T3_ACTIONS[op][1] for op in moves if op in T3_ACTIONS}
    loci.update({"depth_" + str(d): "depth_mm" for d in DEPTHS})
    loci["web_topology_pratt"] = "web_topology"
    return {op: locus for op, locus in loci.items() if locus not in locked}


def _decode(reply):
    from .cli import _read_json
    if isinstance(reply, dict) and "choices" in reply:
        if reply.get("model", MODEL) != MODEL or len(reply["choices"]) != 1:
            raise ValueError("unexpected completion")
        reply = reply["choices"][0]["message"]["content"]
    if isinstance(reply, str) and len(reply) <= 4096:
        reply = _read_json(reply)
    return reply


def propose(transport, req, parent, choice, diagnosis, seen):
    allowed = _vocabulary(req, choice)
    mode = diagnosis["failure_mode"]
    schema = dict(type="object", additionalProperties=False, required=["diagnosis", "actions"],
                  properties=dict(diagnosis=dict(type="string", enum=[mode]),
                                  actions=dict(type="array", minItems=1, maxItems=4,
                                               items=dict(type="string", enum=sorted(allowed)))))
    payload = dict(diagnosis=mode, metrics=parent.get("metrics", {}),
                   obstacle_checks=parent.get("obstacle_checks", []), weights=choice["weights"],
                   current=grammar_actions(parent["recipe"]), attempts=[])
    attempts = []
    for _ in range(3):
        message = dict(model=MODEL, messages=[
            dict(role="system", content="根据诊断选择一到四个不同部位的允许操作。保留锁定项。禁止修改载荷、判据和接口。"),
            dict(role="user", content=canonical_json(payload))],
            response_format=dict(type="json_schema", json_schema=dict(
                name="level3_rewrite", strict=True, schema=schema)))
        reason = "transport_error"
        try:
            reply = transport(message)
            reason = "invalid_schema"
            obj = _decode(reply)
            if (not isinstance(obj, dict) or set(obj) != {"diagnosis", "actions"} or obj["diagnosis"] != mode
                    or not isinstance(obj["actions"], list) or not 1 <= len(obj["actions"]) <= 4):
                raise ValueError
            actions = obj["actions"]
            reason = "forbidden_or_conflicting_action"
            if (not all(isinstance(op, str) and op in allowed for op in actions)
                    or len({allowed[op] for op in actions}) != len(actions)):
                raise ValueError
            child = _edit(req, parent, choice["facade_request_patch"],
                          choice["steering_contract"]["blacklist_entries"], actions)
            grammar_actions(child)
            reason = "duplicate_recipe"
            if recipe_key(child) in seen:
                raise ValueError
        except Exception:
            # Keep neither free text nor transport exceptions in the trace.
            attempts.append(dict(model=MODEL, accepted=False, reason=reason))
            payload["attempts"].append(reason)
        else:
            attempts.append(dict(model=MODEL, accepted=True, actions=list(actions)))
            return child, attempts
    return None, attempts
