"""Six-arm, paired, sequential V5 experiment. Run using python -m ...run_v5_evolution.

Only normalized, bounded proposals cross the write-ahead call ledger. Offline
proposals see exactly the prompt. No observation is awarded for an invalid turn.
"""
from __future__ import annotations

from collections import Counter
import csv
from dataclasses import asdict, replace
from hashlib import sha256
from io import StringIO
from itertools import combinations, product
import json
from math import isfinite
from pathlib import Path
import random
import re
from statistics import mean

from ..l4_benchmark import llm_budget_guard as ledger
from ..l4_benchmark.llm_budget_guard import BudgetExhaustedError, BudgetGuard, checked_json, digest
from ..l4_benchmark.v42.statistics import mcnemar, signed_rank, wilson
from ..l4_causal import holm_bonferroni, paired_bootstrap_ci
from ..m1_physics import graph_dsl as dsl
from ..m2_core.envelope_and_schemes import graph_sha256
from ..m2_core.pilot_bench import ranking
from . import cohort15 as cohort
from . import dual_loop as loop
from .cohort15 import DEV_IDS, TEST_IDS, PhysicsCache
from .dual_loop import EVAL_BUDGET, INNER_LOOP_PIGP_LOCAL, OUTER_LOOP_LLM_CAUSAL
from .objectives_intent import INTENT_CONTRACT, INTENT_AXES, INTENT_PRESETS, intent_utility, objective_vector, resolve_intent
from .online_causal import (
    OnlineCausalEvolutionEngine, TARGET, _context, _gain, attribution_summary, measured_controls,
)

SEED = 20261231
V5_API_HARD_CAP = 480
MAX_OUTER_CALLS = 4
ARMS = ("Strong_Rule", "Hybrid_NSGA_II", "FreeForm_NoGrammar_LLM", "V5_NoMemory_DualLoop",
        "V5_ShuffledMemory_DualLoop", "V5_OnlineCausal_DualLoop")
RULE, NSGA, FREE, NO_MEMORY, SHUFFLED, ONLINE = ARMS
CALL_CAP = {RULE: 0, NSGA: 0, FREE: EVAL_BUDGET-1, **dict.fromkeys(ARMS[3:], MAX_OUTER_CALLS)}
MAX_CALLS = len(TEST_IDS)*sum(CALL_CAP.values())
STANDARDIZED = "Standardized_NoMemory_LLM"
COLLAB = "V52_NeuroSymbolic_Collab"
LOCAL_REPAIR = "LOCAL_MINIMAL_REPAIR"
V52_ARMS = (RULE, NSGA, FREE, STANDARDIZED, ONLINE, COLLAB)
V52_CALL_CAP = {RULE: 0, NSGA: 0, FREE: 5, STANDARDIZED: 5, ONLINE: 5, COLLAB: 5}
V52_MAX_CALLS = len(TEST_IDS) * sum(V52_CALL_CAP.values())
CONTROL_BUDGET = 3
PRIMARY = (("H1", FREE, "feasible", "mcnemar_exact"),
           ("H2", NO_MEMORY, "first_feasible_score", "wilcoxon_exact"),
           ("H3", SHUFFLED, "first_feasible_score", "wilcoxon_exact"))
STUDY = "v5_evolution"
SECTIONS = (*loop.SECTIONS, "stay_section")


def registration(protocol="v5", intent=None):
    if protocol not in ("v5", "v52"):
        raise ValueError("Unknown experiment protocol")
    thresholds = loop.UncertaintyDualLoopController()
    modern = protocol == "v52"
    return dict(schema=INTENT_CONTRACT if modern else "V5-UNIFIED-CONTRACT-1",
                protocol=protocol, intent=asdict(resolve_intent(intent)), axes=INTENT_AXES,
                bridge_ids=TEST_IDS, development_ids=DEV_IDS, arms=V52_ARMS if modern else ARMS,
                eval_budget=EVAL_BUDGET, failed_score=EVAL_BUDGET+1,
                call_caps=V52_CALL_CAP if modern else CALL_CAP,
                hard_cap=V5_API_HARD_CAP, max_calls=V52_MAX_CALLS if modern else MAX_CALLS, seed=SEED,
                counterfactual_budget_per_learning_arm=CONTROL_BUDGET if modern else 0,
                local_screen="fixed-force axial area and two-axis Euler inertia loss, utilization <= 1",
                switching=dict(tau_ood=thresholds.tau_ood, tau_sigma=thresholds.tau_sigma,
                               alpha=thresholds.alpha, transfer_sigma=thresholds.gp.TRANSFER_SIGMA,
                               safety_limit=1., neighbor_count=48, exclude_own_point_from_ood=True),
                primary=[] if modern else [
                    dict(id=h, arm_a=ONLINE, arm_b=b, endpoint=k, test=t) for h, b, k, t in PRIMARY],
                secondary={} if modern else {"H1": "first_feasible_score", "H2": "best_feasible_mass_kg_both_pass"},
                exploratory=list(V52_ARMS) if modern else [RULE, NSGA, "first_five_vs_last_five"],
                family="Holm-Bonferroni", family_alpha=.05, holm_first_threshold=.05/3,
                min_exact_two_sided_p=2/2**15, two_sided=True, bootstrap_samples=20000,
                inferential_unit="bridge", n=15, first_score="first feasible slot including shared baseline",
                memory="跨桥力学经验更新与迁移。每桥开始前冻结历史，新增证据仅用于后续桥梁。",
                placebo=None if modern else "same-use derangement, half-deck condition cap where supported by the prefix",
                attribution="post-trial controls excluded from search" if modern else "within-trial controls only",
                invalid_actions="consume one slot and receive zero evaluation credit",
                hardest="most failed baseline gates, then violation, then ascending bridge ID",
                engineering_release=False)


def _single_line(text):
    return text.replace("\r\n", " ").replace("\n", " ")


def _safe_text(text):
    # Keep only bounded engineering prose. A bare CR or other control is invalid.
    if type(text) is not str:
        return False
    text = _single_line(text)
    if (not text.strip() or len(text) > 400
            or re.search(r"[a-zA-Z0-9_-]{32,}|(?i:https?://|sk-)", text)
            or not re.fullmatch(r"""[\w ,:：;；!！?？\[\]()（）{}→←−~±'"“”‘’.，。、/+%×·=<>≥≤Δαμσλ°⁻²-]+""", text)):
        return False
    try:
        checked_json(text)
    except ValueError:
        return False
    return True


def normalize_program(raw):
    if (type(raw) is not dict or raw.keys() - {"ops", "rationale", "engineering_release"}
            or not _safe_text(raw.get("rationale")) or raw.get("engineering_release", False) is not False
            or type(raw.get("ops")) is not list or not 1 <= len(raw["ops"]) <= 8):
        return None
    for op in raw["ops"]:
        if (type(op) is not dict or op.keys() - {"layer", "field", "value", "reason"}
                or op.get("reason", "") != "" and not _safe_text(op["reason"])):
            return None
    parsed = loop.parse_edit_program(raw, max_ops=8)
    # The shared parser also knows stock reserved for negotiation. This trial
    # accepts only the layer/field/value domains actually shown in its prompt.
    if (parsed is None or parsed.engineering_release is not False or len(parsed.ops) != len(raw["ops"])
            or any(op.value not in loop.PRIMITIVE_CATALOG.get(op.layer, {}).get(op.field, ())
                   for op in parsed.ops)):
        return None
    result = asdict(parsed)
    result["rationale"] = _single_line(parsed.rationale)
    for op in result["ops"]:
        op["reason"] = _single_line(op["reason"])
    return result


def normalize_freeform(raw):
    """Transport and physical type checks only. No V5 menu, pruning, repair or implicit rounding."""
    if (type(raw) is not dict or raw.keys() - {"changes", "rationale", "engineering_release"}
            or raw.get("engineering_release", False) is not False or not _safe_text(raw.get("rationale"))
            or type(raw.get("changes")) is not dict or not raw["changes"]):
        return None
    out = {}
    for key, value in raw["changes"].items():
        if key in SECTIONS:
            if (not isinstance(value, (tuple, list)) or len(value) != 3
                    or not all(type(x) in (int, float) and 0 < x <= 1000 and isfinite(x) for x in value)
                    or 2*value[2] >= min(value[:2])):
                return None
        elif key in ("web_topology", "bottom_zones", "sway_zones"):
            if (not isinstance(value, (tuple, list)) or len(value) > 3
                    or key == "web_topology" and len(value) != 3
                    or not all(type(x) is str and re.fullmatch("[a-z_]{1,24}", x) for x in value)):
                return None
        elif key in ("framing_mode", "portal_stays", "bottom", *loop.GRADES):
            if type(value) is not str or not re.fullmatch("[A-Za-z0-9_-]{1,24}", value):
                return None
        elif key in ("kn_mm", "root_depth_delta_mm", "tower_width_mm", "portal_width",
                     "depth", "ramp_pitch_mm", "sway_bays"):
            if type(value) not in (int, float) or not 0 <= value <= 5000 or not isfinite(value):
                return None
        else:
            return None
        out[key] = value
    result = dict(changes=out, rationale=_single_line(raw["rationale"]))
    if "engineering_release" in raw:
        result["engineering_release"] = False
    return result


def freeform_graph(base, raw):
    values, zones = {}, dict(base.zones)
    for k, v in raw["changes"].items():
        if k == "kn_mm":
            values["rails"] = replace(base.rails, kn_mm=v, error=.4 if v else 0.)
        elif k == "portal_width":
            values["portal"] = replace(base.portal, width=v)
        elif k in zones:
            zones[k] = v
        else:
            values[k] = tuple(v) if isinstance(v, list) else v
    graph = replace(base, **values, zones=tuple(zones.items()))
    if graph.zones != base.zones:
        graph = replace(graph, joints=dsl.schedule(graph))
    dsl.grammar(graph)
    return graph


def _memory_suggestions(prompt, edits):
    """Rank transfer evidence against the current deficits, identically for both decks."""
    diagnostic, cards = prompt["diagnosis"], prompt["memory"]
    margins, failures = diagnostic["margins"], set(diagnostic["failures"])
    graph = prompt["current"]
    context = _context(dict(span_mm=graph["bridge"]["span"], rail_count=len(graph["rails"]["positions"])))
    warnings, ranked = [], []
    for card in cards:
        condition, evidence = card["condition"], card["intervention"]
        if condition["use"] == "avoid":
            if (condition["context"] == context and set(condition["before_failures"]) == failures):
                warnings.append({o["field"]: o["value"] for o in evidence["op"]})
            continue
        mode, op = condition["failure"], evidence["op"]
        if mode not in failures or op["field"] in edits:
            continue
        # An action transferred from a different survey must not reverse a
        # verified tower clearance just to address a different failure mode.
        if (op["field"] == "tower_width_mm" and prompt["obstacles"]
                and margins["obstacle_mm"] is not None and margins["obstacle_mm"] >= 0):
            continue
        channel = TARGET.get(mode, mode)
        margin = margins.get("obstacle_mm" if mode == "obstacle_clash" else mode)
        # A joint measurement is useful context, but its estimated share
        # cannot justify adding an isolated stock change in the offline client.
        if evidence["method"] == "measured_joint" or margin is None:
            continue
        delta = evidence["delta"]
        if channel not in delta or _gain(channel, delta[channel]) < max(1.e-8, -margin):
            continue
        if any(value is not None and value >= 0 and key not in failures
               and value + _gain(TARGET.get(key, key), delta[TARGET.get(key, key)]) < 0
               for key, value in margins.items() if TARGET.get(key, key) in delta):
            continue
        rank = (evidence["context"] != context, bool(evidence["introduced"]),
                -condition["weight"], evidence.get("intent_utility_delta", 0.))
        ranked.append((rank, mode, op))
    selected = set()
    for _, mode, op in sorted(ranked, key=lambda item: item[0]):
        field = op["field"]
        if mode in selected or field in edits:
            continue
        proposal = dict(edits, **{field: op["value"]})
        if any(ledger.canonical(proposal) == ledger.canonical(w) for w in warnings):
            continue
        selected.add(mode)
        yield field, op["value"]


def mock_proposal(prompt):
    """Offline prompt-only client. It has no site table, oracle, bridge index or arm ID."""
    g, diagnostic = prompt["current"], prompt["diagnosis"]
    failures = set(diagnostic["failures"])
    turn = sum(s["slot"] > 1 for s in prompt["history"])
    free = "primitives" not in prompt
    edits = {}
    weights = prompt["intent"]["weights"]
    priority = max(("mass_kg", "cost_rmb", "fab_hours", "safety_reserve", "clearance_reserve"),
                   key=weights.get)
    if max(weights.values()) - min(weights.values()) < 1.e-8:
        priority = "balanced"
    economy = priority in ("cost_rmb", "fab_hours")
    wind = priority == "safety_reserve"
    light = priority == "mass_kg"

    def set_field(k, v):
        current = (g["rails"]["kn_mm"] if k == "kn_mm" else dict(g["zones"])[k]
                   if k in loop.GRADES else g["portal"]["width"] if k == "portal_width" else g[k])
        if ledger.canonical(current) != ledger.canonical(v):
            edits[k] = v

    if "obstacle_clash" in failures:
        set_field("tower_width_mm", 1160 if free else 1150)
    if failures & {"rail", "seat"}:
        # Excessive support softening can make deflection or lateral
        # vibration govern. Try the nearest softer stock under every
        # objective, then reassess the measured reactions.
        stiffness = g["rails"]["kn_mm"]
        if not free and stiffness > 10:
            stock = prompt["primitives"]["support_path"]["kn_mm"]
            set_field("kn_mm", max(k for k in stock if 0 < k < stiffness))
        else:
            set_field("kn_mm", 12.5 if free else 10)
    support_only = bool(turn and "kn_mm" in edits and failures <= {"rail", "seat"})
    if "dfm" in failures:
        set_field("ramp_pitch_mm", 1250)
    if light and turn == 0 and failures & {"FRF_Y", "arm"}:
        # Increase root depth before increasing wall thickness throughout the span.
        set_field("framing_mode", "haunched_root")
        set_field("root_depth_delta_mm", 350)
    elif failures & {"FRF_Y", "arm", "bay", "strength", "stress", "buckling"} or wind and failures and not support_only:
        set_field("root", (160, 80, 8) if free else (160, 80, 10))
        set_field("outer", (120, 80, 6))
    vibration = failures & {"FRF_Z", "walking_floor", "FRF_Y"}
    if vibration:
        # For fabrication efficiency, first strengthen the existing tie
        # line. A lateral deficit needs bracing immediately. If vibration
        # persists, measure the stays before changing the web as well.
        if not economy or turn or "FRF_Y" in vibration:
            set_field("portal_stays", "transverse_x")
            set_field("stay_section", (40, 40, 4))
        set_field("tie", (80, 80, 6))
        bracing_unchanged = {"portal_stays", "tie"}.isdisjoint(edits)
        if not (economy or light) or turn and (light or bracing_unchanged):
            set_field("web_topology", ("x_brace", "warren", "warren") if light else ("x_brace",)*3)
    if turn == 0 and failures:
        if light and "root" not in edits:
            # A low density deck can have a heavier complete joint and insulation
            # inventory. Try a narrow portal and retain the slender root section
            # in a higher strength grade. Its price and weld time are still charged.
            set_field("portal_width", 200)
            set_field("root_truss", "Q460C")
        elif not free and "root" not in edits and not wind:
            set_field("root", (140, 80, 5) if economy else (140, 80, 6))
    if support_only:
        # A failed reaction check alone does not justify changing chord/web
        # stock or re-opening a clearance repair from a different survey.
        why = "仅调整支承刚度，复核最小轨道和支座反力，保留已通过的构型与净空"
    elif failures:
        if turn == 0 and not (light or economy):
            set_field("leg", (120, 80, 8))
        elif turn and light:
            # Isolate the next stiffness change instead of thickening unrelated
            # members alongside a vibration repair.
            if not edits:
                for k, v in (("leg", (120, 80, 8)), ("tie", (100, 80, 8)), ("root", (140, 80, 6))):
                    set_field(k, v)
                    if edits:
                        break
        elif turn and not (economy and vibration and "portal_stays" in edits):
            for k, v in (("mid", (120, 80, 6)), ("web", (50, 80, 8)), ("leg", (140, 80, 10)),
                         ("root", (160, 80, 10)), ("kn_mm", 25), ("sway_bays", 12)):
                if k not in edits:
                    set_field(k, v)
                if len(edits) >= 3:
                    break
        why = "按反力和振动裕度调整支承、腹杆与薄弱截面，核对净距并兼顾给定五维偏好"
    else:
        alternatives = {
            "mass_kg": (("portal_width", 200), ("root", (120, 80, 5)), ("leg", (100, 80, 6)),
                        ("tie", (60, 50, 4)), ("web", (50, 80, 4))),
            "economy": (("deck_walkway", "Q355B"), ("root_truss", "Q355B"),
                        ("web_topology", ("warren",)*3), ("tie", (60, 50, 4))),
            "safety_reserve": (("root", (160, 80, 10)), ("leg", (140, 80, 10)),
                               ("root_truss", "Q460C"), ("outer", (120, 80, 6))),
            "clearance_reserve": (("tower_width_mm", 1150), ("root", (140, 80, 6))),
            "balanced": (("web_topology", ("x_brace", "warren", "warren")),
                         ("root", (140, 80, 6)), ("tie", (60, 50, 4)), ("leg", (100, 80, 6))),
        }
        for k, v in alternatives["economy" if economy else priority]:
            if any(ledger.canonical(h.get("changes", {}).get(k)) == ledger.canonical(v)
                   for h in prompt["history"]):
                continue
            set_field(k, v)
            if edits:
                break
        why = "按给定工程偏好考察可行域中的新组合，重新核验安全性和制造装配条件"
    if free:
        # The offline client also consumes the same rejection history seen
        # by a live client. Do not blindly resubmit a rejected raw dimension.
        rejected = [h["changes"] for h in prompt["history"] if "status" in h and "changes" in h]
        for old in rejected:
            if "root" in edits and ledger.canonical(edits["root"]) == ledger.canonical(old.get("root")):
                edits["root"] = (140, 80, 6)
        return dict(changes=edits, rationale=why, engineering_release=False)
    if failures and not support_only and prompt.get("memory"):
        # Preserve the required diagnostic edits before spending any spare
        # capacity on transferable actions. Never let a card displace a repair.
        for field, value in _memory_suggestions(prompt, edits):
            if len(edits) >= prompt["max_ops"]:
                break
            set_field(field, value)
    ops = [asdict(loop.primitive(k, v)) for k, v in list(edits.items())[:8]]
    return dict(ops=ops, rationale=why, engineering_release=False)


def _avoidance(case, g):
    return {op.field: op.value for op in loop.synthesize_obstacle_avoidance_ops(g, case.obstacles)}


def strong_rule(case, graph, row, turn, seen):
    """Deterministic load-path repair, then trim low-energy groups."""
    failures = set(row["failures"])
    edits = _avoidance(case, graph)
    if failures & {"rail", "seat"}:
        edits["kn_mm"] = 10
    if "dfm" in failures:
        edits["ramp_pitch_mm"] = 1250
    if failures & {"arm", "strength", "stress", "bay", "buckling", "FRF_Y"}:
        edits.update(root=(160, 80, 10), outer=(120, 80, 6))
    if failures & {"walking_floor", "FRF_Z", "FRF_Y"}:
        edits.update(portal_stays="transverse_x", stay_section=(40, 40, 4),
                     web_topology=("x_brace",)*3, tie=(80, 80, 6))
    if failures:
        for k, v in (("root", (140, 80, 6)), ("leg", (120, 80, 8)), ("web", (50, 80, 8)),
                     ("mid", (120, 80, 6)), ("leg", (140, 80, 10)), ("sway_bays", 12)):
            if k not in edits and loop.graph_value(graph, k) != v:
                edits[k] = v
            if len(edits) >= (7 if turn == 1 else 3):
                break
    else:
        channel = {"root": "root_chord", "mid": "mid_outer_chord", "outer": "mid_outer_chord",
                   "tie": "web_diagonals", "leg": "portal_legs", "web": "web_diagonals"}
        for k in sorted(channel, key=lambda f: row["mse_6zone_pct"][channel[f]]):
            v = getattr(case.spec, k)
            if getattr(graph, k) != v and graph_sha256(replace(graph, **{k: v})) not in seen:
                edits[k] = v
                break
    return loop.program(graph, dict(list(edits.items())[:8]), "按反力、模态能量和截面刚度依次调整")


def _ranked(population):
    views = [dict(index=i, feasible=r["hard_gates_passed"], r={"total": r["violation"]},
                  objectives=objective_vector(r))
             for i, _, r in population]
    rank = ranking(views)
    return {v["index"]: rank(v) for v in views}


def evolutionary(case, population, rng):
    """Steady-state constrained NSGA-II with mixed genes, elitism and binary tournaments."""
    ranks = _ranked(population)
    survivors = sorted(population, key=lambda p: ranks[p[0]])[:3]

    def tournament(pool):
        return min(rng.sample(pool, min(2, len(pool))), key=lambda p: ranks[p[0]])

    first = tournament(survivors)
    second = tournament([p for p in survivors if p[0] != first[0]] or survivors)
    base = first[1]
    genes = ("root", "mid", "outer", "leg", "web", "tie", "web_topology", "kn_mm")
    changes = _avoidance(case, base)
    for key in genes:
        val = loop.graph_value(second[1], key)
        if rng.random() < .5 and val != loop.graph_value(base, key) and (key != "kn_mm" or val > 0):
            changes[key] = val
    mutation = ["web_topology", *rng.sample(list(loop.SECTIONS), 2)]
    if len(population) == 1:
        mutation += ["kn_mm", "portal_stays", "stay_section"]
    for k in mutation:
        choices = next(fields[k] for fields in loop.PRIMITIVE_CATALOG.values() if k in fields)
        if k == "portal_stays":
            choices = ["transverse_x"]
        elif k == "stay_section":
            choices = [(40, 40, 4)]
        options = [v for v in choices if v != loop.graph_value(base, k)]
        if options:
            changes[k] = rng.choice(options)
    proposal = loop.program(base, dict(list(changes.items())[:8]), "约束非支配排序、锦标赛交叉和混合基因变异")
    return first, proposal, [first[0], second[0]]


def _rank(candidate, *, intent=None, baseline_metrics=None):
    index, _, r = candidate
    loss = (r["intent_utility"] if intent is None and "intent_utility" in r else
            intent_utility(r, baseline_metrics or r["intent_baseline"], resolve_intent(intent)))
    return not r["hard_gates_passed"], r["violation"], loss, index


_LOCAL_FIELDS = {
    "arm": ("root", "outer"), "bay": ("mid", "tie"), "buckling": ("root", "leg"),
    "strength": ("root", "outer", "leg"), "stress": ("root", "outer", "leg"),
    "FRF_Z": ("leg", "tie", "web"), "FRF_Y": ("root", "outer", "tie"),
    "walking_floor": ("root", "leg", "tie"), "wheel": ("leg", "outer", "mid"),
    "rail": ("kn_mm",), "seat": ("kn_mm",),
}


def local_repair(graph, row, *, repeated=False, near_cap=False, seen=()):
    """Choose the smallest catalog perturbation covering one or two residual failures.

    Only stiffness or registered section fields are writable. The normal
    compiler, complete survey lock and physical gates still apply afterward.
    """
    failures = tuple(row["failures"])
    if not 1 <= len(failures) <= 2 or any(k not in _LOCAL_FIELDS for k in failures):
        return None
    maximum = max(row["ratios"].values())
    if maximum > 1.12 and not (repeated or near_cap):
        return None
    fields = [_LOCAL_FIELDS[k] for k in failures]
    choices = {}
    for field in dict.fromkeys(k for group in fields for k in group):
        old = loop.graph_value(graph, field)
        domain = next(d[field] for d in loop.PRIMITIVE_CATALOG.values() if field in d)
        if field == "kn_mm":
            moves = [(abs(v-old)/max(10, old), v) for v in domain if v and (not old or v < old)]
        else:
            moves = []
            for value in domain:
                if value == old:
                    continue
                scale = loop._area(value)/loop._area(old)
                stiffness = loop._inertia(value)/loop._inertia(old)
                if (scale < 1 and "wheel" in failures) or (stiffness > 1 and scale >= 1 and "wheel" not in failures):
                    moves.append((abs(scale-1) + .1*abs(stiffness-1), value))
        choices[field] = sorted(moves)[:2]
    proposals = []
    for selected in product(*fields):
        keys = tuple(dict.fromkeys(selected))
        for variants in product(*(choices[field] for field in keys)):
            edits = {field: item[1] for field, item in zip(keys, variants, strict=True)}
            projected = graph
            proposal = loop.program(graph, edits, "锁定主构型，仅就残余超限微调 " + "、".join(failures))
            for op in proposal.ops:
                projected = loop.grammar._apply_edit(projected, op, ())
            if graph_sha256(projected) in seen or not loop._weld_compatible(projected):
                continue
            proposals.append(((len(keys), sum(v[0] for v in variants), keys), proposal))
    return min(proposals, key=lambda p: p[0])[1] if proposals else None


def _event(slot, mode, parent, before):
    return dict(slot=slot, parent_slot=parent, loop_mode=mode, status="pending", evaluated=False,
                ood_distance=None, sigma=None, p_safe=None, switch_reason=None, llm_rationale=None,
                applied_ops=[], metrics_before=before, metrics_after=None, engineering_release=False)


def _effective_id(graph):
    """Ignore dormant stay stock, which produces no member until stays are activated."""
    if graph.portal_stays == "none":
        graph = replace(graph, stay_section=())
    return graph_sha256(graph)


def _route_seal(graph):
    """Everything except the six stock sections and equalizer stiffness is immutable."""
    locked = asdict(graph)
    for key in loop.SECTIONS:
        del locked[key]
    for key in ("kn_mm", "error"):
        del locked["rails"][key]
    return digest(locked)


class _Trial:
    """No access to qualification tables, other arms' rows, or the measurement store."""
    def __init__(self, arm, case, baseline, guard, gp=None, memory=None, deck=None, *,
                 intent=None, protocol="v5"):
        self.arm, self.case, self.guard, self.deck = arm, case, guard, deck
        self.name = case.spec.name
        self.intent = resolve_intent(intent)
        self.protocol = protocol
        self.environment = getattr(case, "corrosion_env", "inland")
        self.call_cap = (V52_CALL_CAP if protocol == "v52" or arm in (STANDARDIZED, COLLAB) else CALL_CAP)[arm]
        self.baseline = {k: baseline[k] for k in (*INTENT_AXES[:-1], "clearance_reserve_mm")}
        self.incumbent = None
        self.has_model_design = False
        self.rng = random.Random(f"{SEED}|{self.name}|{arm}")
        self.controller = (loop.UncertaintyDualLoopController(
            gp=gp, memory=memory, intent=self.intent, obstacles=case.obstacles, corrosion_env=self.environment,
            lock_materials=arm == COLLAB) if gp is not None or arm == COLLAB else None)
        self.records, self.seen, self.hashes, self.effective = [], set(), set(), set()
        self.trace = self.controller.trace if self.controller else []
        self.history = []
        self.calls = 0
        self.current = _event(1, "BASELINE", None, None)
        self.accept(case.spec, baseline, ())

    def _model(self, graph, row, free=False):
        if self.calls >= self.call_cap:
            self.current["status"] = "outer_call_cap"
            return None
        prompt = loop.prompt_for(self.case, graph, row, self.history, deck=self.deck,
                                 freeform=free, intent=self.intent)
        self.calls += 1
        data = self.guard.call(self.arm, self.name, self.calls, system=loop.SYSTEM, prompt=prompt,
                               mock=mock_proposal, normalize=normalize_freeform if free else normalize_program)
        receipt = self.guard.calls[self.arm, self.name, self.calls]
        self.current.update(llm_turn=self.calls, prompt_sha256=receipt["prompt_sha256"],
                            prompt_tokens=receipt["protocol_prompt_tokens"])
        if data is None:
            self.current["status"] = receipt["status"]
            return None
        self.current["llm_rationale"] = data["rationale"]
        self.current["requested_ops"] = data["changes"] if free else data["ops"]
        return data if free else loop.parse_edit_program(data, max_ops=8)

    def reject(self, reason):
        event = self.current
        if event["status"] == "pending":
            event["status"] = reason
        self.trace.append(event)
        feedback = dict(slot=event["slot"], status=event["status"])
        if event.get("pruned_reason"):
            feedback["stage"] = event["pruned_reason"].split(":", 1)[0]
        if isinstance(event.get("requested_ops"), dict):
            feedback["changes"] = dict(event["requested_ops"])
        elif isinstance(event.get("requested_ops"), (list, tuple)):
            feedback["changes"] = {op["field"]: op["value"] for op in event["requested_ops"]}
        self.history.append(feedback)

    def propose(self, slot):
        if slot != len(self.trace)+1 or not 2 <= slot <= EVAL_BUDGET:
            raise ValueError("Out-of-order or over-budget proposal")
        if self.arm == NSGA:
            parent, proposed, parents = evolutionary(self.case, self.records, self.rng)
        elif self.arm == RULE:
            parent = min(self.records, key=_rank)
            proposed = strong_rule(self.case, parent[1], parent[2], slot-1, self.seen)
        else:
            parent = self.incumbent
        index, graph, row = parent
        self.current = _event(slot, self.arm, index, row)
        self.parent = (graph, row)
        event = self.current
        if self.arm == NSGA:
            event["parent_slots"] = parents
        proposed_repair = None
        if self.arm == COLLAB and self.has_model_design and not row["hard_gates_passed"]:
            recent = [r.get("changes") for r in self.history if r.get("changes")]
            repeated = len(recent) >= 2 and ledger.canonical(recent[-1]) == ledger.canonical(recent[-2])
            near_cap = self.calls >= self.call_cap - 1 or slot == EVAL_BUDGET
            proposed_repair = local_repair(graph, row, repeated=repeated, near_cap=near_cap, seen=self.seen)
        if proposed_repair:
            proposed = proposed_repair
            event.update(loop_mode=LOCAL_REPAIR, switch_reason=(
                "repeated_proposal" if repeated else "near_cap" if near_cap else "minor_residual"),
                residual_failures=row["failures"], maximum_utilization=max(row["ratios"].values()),
                locked_route_sha256=_route_seal(graph))
        elif self.controller:
            proposed, decision = self.controller.propose(graph, row, lambda: self._model(graph, row), reserve=True)
            event.update(decision)
        elif self.arm in (FREE, STANDARDIZED):
            proposed = self._model(graph, row, free=self.arm == FREE)
        if proposed is None:
            self.reject("no_improving_neighbor" if event["loop_mode"] == INNER_LOOP_PIGP_LOCAL else "invalid_action")
            return None
        try:
            if self.arm == FREE:
                candidate = freeform_graph(graph, proposed)
                ops = tuple(loop.GraphEditOp("raw", k, v) for k, v in proposed["changes"].items()
                            if loop.graph_value(graph, k) != (tuple(v) if isinstance(v, list) else v))
            else:
                event["rationale"] = proposed.rationale
                event["requested_ops"] = [asdict(op) for op in proposed.ops]
                result, reason = loop.compile_and_screen(graph, proposed, self.case.obstacles,
                                                         corrosion_env=self.environment)
                if result is None:
                    event["pruned_reason"] = reason
                    self.reject("preflight_rejection")
                    return None
                candidate = result.graph
                ops = tuple(op for op in result.applied_ops
                            if loop.graph_value(graph, op.field) != loop.graph_value(candidate, op.field))
                contract = loop.contract_for(candidate, self.environment)
                event.update(cad_preflight_ok=result.cad_preflight_ok, norm_screen=loop.norm_screen(candidate, contract),
                             program_sha256=loop.grammar.program_canonical_id(proposed))
            cohort.identity(self.case, candidate)
        except (ValueError, KeyError, IndexError, TypeError, AssertionError, AttributeError, OverflowError):
            self.reject("invalid_geometry")
            return None
        if self.arm == COLLAB and event["loop_mode"] in (LOCAL_REPAIR, INNER_LOOP_PIGP_LOCAL):
            if (_route_seal(graph) != _route_seal(candidate)
                    or any(op.field not in (*loop.SECTIONS, "kn_mm") for op in ops)
                    or event["loop_mode"] == LOCAL_REPAIR and len(ops) > 2):
                raise ValueError("Local edit changed the model-selected route")
            event["locked_route_sha256"] = _route_seal(candidate)
        if not ops or graph_sha256(candidate) in self.seen:
            self.reject("empty_or_duplicate")
            return None
        if _effective_id(candidate) in self.effective:
            self.reject("inactive_or_alias")
            return None
        return candidate, ops

    def accept(self, graph, row, ops):
        event = self.current
        if row is None:
            self.reject("mesh_rejection")
            return
        if isinstance(row, cohort.PhysicalAlias):
            if row.physics_sha256 not in self.hashes:
                raise ValueError("Alias must refer to a previously charged physical observation")
            if self.controller:
                self.controller.note_alias(graph, row.physics_sha256)
            key = graph_sha256(graph)
            self.seen.add(key)
            self.effective.add(_effective_id(graph))
            event.update(alias_physics_sha256=row.physics_sha256, alias_graph_sha256=key)
            self.reject("physical_alias")
            return
        if (len(self.records) >= EVAL_BUDGET or row["bridge_id"] != self.name
                or row["structural_graph_sha256"] != graph_sha256(graph)
                or row["envelope_sha256"] != self.case.envelope.envelope_sha256
                or row["engineering_release"] is not False):
            raise ValueError("Budget overflow or foreign evidence")
        # A novel spelling of a previously compiled structure cannot count
        # twice or abort an otherwise valid live trial.
        if row["physics_sha256"] in self.hashes:
            return self.accept(graph, cohort.PhysicalAlias(row["physics_sha256"]), ops)
        if row["structural_graph_sha256"] in self.seen:
            raise ValueError("Inconsistent compilation of an identical graph")
        if row["hard_floor_passed"] is not row["hard_gates_passed"]:
            raise ValueError("Inconsistent eligibility")
        row = dict(row, intent_baseline=self.baseline,
                   intent_utility=intent_utility(row, self.baseline, self.intent))
        accepted = True
        if event["loop_mode"] == INNER_LOOP_PIGP_LOCAL:
            delta = row["intent_utility"] - event["metrics_before"]["intent_utility"]
            accepted = bool(row["hard_gates_passed"] and delta < -self.controller.min_improvement_eps)
            event.update(strict_improvement=accepted, actual_utility_delta=delta)
        if event["loop_mode"] == LOCAL_REPAIR:
            accepted = row["hard_gates_passed"] or row["violation"] < event["metrics_before"]["violation"]
        if "llm_turn" in event:
            self.has_model_design = True
        if self.controller:
            attribution = self.controller.observe(graph, row, ops, parent=getattr(self, "parent", None))
            if attribution:
                event["causal_update"] = attribution
        self.records.append((event["slot"], graph, row))
        if accepted:
            self.incumbent = self.records[-1]
        self.hashes.add(row["physics_sha256"])
        self.seen.add(row["structural_graph_sha256"])
        self.effective.add(_effective_id(graph))
        event.update(evaluated=True, accepted=accepted,
                     status="measured" if accepted else "measured_rejected", metrics_after=row,
                     applied_ops=[asdict(op) for op in ops])
        self.trace.append(event)
        self.history.append(dict(slot=event["slot"], failures=row["failures"], accepted=accepted,
                                 utility=row["intent_utility"], objectives={k: row[k] for k in self.baseline},
                                 changes={op.field: op.value for op in ops}))

    def result(self):
        if len(self.trace) != EVAL_BUDGET:
            raise ValueError("Incomplete trial")
        # Keep the first measured success independent of the preference ranking.
        # Infeasible exploration steps belong only in the diagnostic trace.
        admissible = [r for r in self.records[1:] if r[2]["hard_floor_passed"]]
        first = admissible[0][0] if admissible else None
        best = min((r for r in admissible if self.trace[r[0]-1]["accepted"]), key=_rank, default=None)
        if admissible and best is None:
            raise ValueError("Feasible trial without an accepted design")
        chosen = best[2] if best is not None else None
        memory = None
        if self.deck is not None:
            memory = dict(cards=self.deck.cards, permutation=self.deck.permutation,
                          card_count=self.deck.card_count, tokens=self.deck.tokens,
                          bytes=self.deck.byte_count, sha256=digest(self.deck.cards))
        modes = Counter(t["loop_mode"] for t in self.trace)
        confirmations = [s for s in self.trace if "strict_improvement" in s]
        improved = sum(s["strict_improvement"] for s in confirmations)
        return dict(arm=self.arm, case_id=self.name, eval_budget=EVAL_BUDGET, slots_used=len(self.trace),
                    intent=asdict(self.intent), protocol=self.protocol, local_repairs=modes[LOCAL_REPAIR],
                    inner_loop_confirmations=len(confirmations), inner_loop_improvements=improved,
                    inner_loop_strict_improvement_rate=improved/len(confirmations) if confirmations else None,
                    best_feasible_utility=chosen["intent_utility"] if first else None,
                    selected_graph=asdict(best[1]) if first else None,
                    selected_metrics=chosen if first else None,
                    evaluated_designs=len(self.records), unevaluated_slots=EVAL_BUDGET-len(self.records),
                    invalid_actions=sum("llm_turn" in t and not t["evaluated"] for t in self.trace),
                    llm_calls=self.calls, first_feasible=first, first_feasible_score=first or EVAL_BUDGET+1,
                    feasible=first is not None, best_feasible_mass_kg=chosen["mass_kg"] if first else None,
                    selected_slot=best[0] if best else None, selected_mass_kg=chosen["mass_kg"] if chosen else None,
                    inner_loop_triggers=modes[INNER_LOOP_PIGP_LOCAL], outer_loop_triggers=modes[OUTER_LOOP_LLM_CAUSAL],
                    trace=self.trace, memory=memory, engineering_release=False)


def _seed(pairs, *, intent=None, arms=ARMS[3:], test_ids=TEST_IDS):
    memory = OnlineCausalEvolutionEngine(intent=intent, test_ids=test_ids)
    gps = {arm: loop.PhysicsInformedGP() for arm in arms}
    for g, before, candidate, after, ops in pairs:
        memory.update(before, after, ops)
        for gp in gps.values():
            gp.observe(g, before)
            gp.observe(candidate, after)
    if tuple(memory.source_ids) != DEV_IDS or any(gp.observation_count != 8 for gp in gps.values()):
        raise ValueError("Invalid development prefix")
    return memory, gps


def check_parity(real, shuffled):
    a, b = real["memory"], shuffled["memory"]
    if any(a[k] != b[k] for k in ("card_count", "tokens", "bytes")):
        raise ValueError("Unequal card treatment")
    if not a["card_count"] or sorted(b["permutation"]) != list(range(a["card_count"])):
        raise ValueError("Broken placebo assignment")
    for i, j in enumerate(b["permutation"]):
        if (a["cards"][i]["condition"] != b["cards"][i]["condition"]
                or a["cards"][j]["condition"]["use"] != a["cards"][i]["condition"]["use"]
                or a["cards"][j]["intervention"] != b["cards"][i]["intervention"]):
            raise ValueError("Drift in paired memory")
    if a["card_count"] > 1 and a["sha256"] == b["sha256"]:
        raise ValueError("Unchanged placebo")
    # The benchmark's four development bridges provide enough support
    # to change the condition of every recommended intervention.
    if any(a["cards"][i]["condition"]["failure"] == a["cards"][j]["condition"]["failure"]
           for i, j in enumerate(b["permutation"]) if a["cards"][i]["condition"]["use"] == "consider"):
        raise ValueError("An intervention stayed under its original failure label")
    prompts = [[s["prompt_tokens"] for s in t["trace"] if "llm_turn" in s] for t in (real, shuffled)]
    if any(x != y for x, y in zip(*prompts)):
        raise ValueError("Unequal matched prompt length")
    return min(map(len, prompts))


def _stable(trial):
    # Timing is evidence, never a controller input or a reason to alter a decision.
    data = json.loads(checked_json(trial))
    for event in data["trace"]:
        if "screen" in event:
            event["screen"].pop("screen_ms")
    return digest(data)


def _drive(case, sessions, cache):
    """One synchronized design slot per arm. No learning probes during search."""
    for slot in range(2, EVAL_BUDGET+1):
        batch = []
        for session in sessions:
            request = session.propose(slot)
            if request:
                batch.append((session, *request))
        # A cache hit still consumes this arm's design slot. No controller
        # learns who else requested it or can read results from later slots.
        responses = cache.measure_many(((case, graph) for _, graph, _ in batch), allow_rejected=True,
                                       exclude_physics=[session.hashes for session, _, _ in batch])
        for (session, graph, ops), raw in zip(batch, responses, strict=True):
            row = loop.metrics(case, graph, raw) if isinstance(raw, dict) else raw
            session.accept(graph, row, ops)


def _learn_after_trial(session, memory, cache, *, budget=CONTROL_BUDGET):
    """Freeze selection first. Allocate a separate, auditable control budget to useful transitions."""
    records = {slot: (graph, row) for slot, graph, row in session.records}
    events = [e for e in session.trace[1:] if e["evaluated"]]
    controls = {}
    remaining = budget

    def priority(event):
        before, after = event["metrics_before"], event["metrics_after"]
        fixed = len(set(before["failures"]) - set(after["failures"]))
        return (-fixed, not after["hard_gates_passed"], after["intent_utility"]-before["intent_utility"],
                event["slot"])

    for event in sorted(events, key=priority):
        slot = event["slot"]
        before, after = event["metrics_before"], event["metrics_after"]
        ops = tuple(loop.GraphEditOp(**op) for op in event["applied_ops"])
        useful = (bool(set(before["failures"]) - set(after["failures"]))
                  or after["violation"] < before["violation"]
                  or after["hard_gates_passed"] and after["intent_utility"] < before["intent_utility"])
        allowed = remaining if useful and len(ops) > 1 else 0
        prior = [pair for index, pair in records.items() if index < slot]
        references, singles, receipt = measured_controls(
            session.case, records[event["parent_slot"]], records[slot], ops, prior, cache, budget=allowed)
        remaining -= receipt["submitted"]
        event["counterfactual_audit"] = receipt
        controls[slot] = (references, singles)
    # Update chronologically regardless of how probe priority was assigned.
    for event in events:
        refs, singles = controls[event["slot"]]
        event["causal_update"] = memory.update(event["metrics_before"], event["metrics_after"],
                                               event["applied_ops"], counterfactuals=refs,
                                               single_controls=singles)
    return budget-remaining


def _persist_trials(guard, sessions):
    # Fresh trials and the same records loaded from JSON must have identical
    # container types, including tuple-valued graph edits and card decks.
    trials = [json.loads(ledger.canonical(session.result())) for session in sessions]
    for trial in trials:
        key = trial["arm"], trial["case_id"]
        if key not in guard.trials:
            guard.complete(*key, trial)
        elif _stable(guard.trials[key]) != _stable(trial):
            raise ledger.LedgerError("Divergent physical or decision replay")
    return trials


def _run_bridge(case, idx, cache, guard, memory, gps, *, protocol="v5", intent=None, collab_memory=None):
    anchor = loop.metrics(case, case.spec, cache.read(case, case.spec))
    if anchor["hard_gates_passed"]:
        raise ValueError("Unexpected feasible baseline")
    modern = protocol == "v52"
    learners = {ONLINE: memory}
    if modern:
        learners[COLLAB] = collab_memory
    decks = {arm: learner.view(anchor["failures"]) for arm, learner in learners.items()}
    if not modern:
        decks[SHUFFLED] = decks[ONLINE].shuffled_view(SEED+idx)
    arms = V52_ARMS if modern else ARMS
    sessions = [_Trial(arm, case, anchor, guard, gps.get(arm), None if modern else learners.get(arm),
                       decks.get(arm), intent=intent, protocol=protocol) for arm in arms]
    _drive(case, sessions, cache)
    if modern:
        for session in sessions:
            if session.arm in learners:
                _learn_after_trial(session, learners[session.arm], cache)
    trials = _persist_trials(guard, sessions)
    matched = 0 if modern else check_parity(trials[-1], trials[-2])
    for full in trials:
        if full["arm"] in learners:
            learners[full["arm"]].snapshot(idx, steps_to_feasible=full["first_feasible"],
                                         best_feasible_mass_kg=full["best_feasible_mass_kg"],
                                         inner_loop_triggers=full["inner_loop_triggers"],
                                         outer_loop_triggers=full["outer_loop_triggers"])
    return matched


def _paired(pairs, field):
    values = {bid: a[field]-b[field] for bid, a, b in pairs if a[field] is not None and b[field] is not None}
    x = list(values.values())
    return dict(bridge_ids=list(values), paired_deltas=x, n_pairs=len(x), n_nonzero=sum(v != 0 for v in x),
                delta=mean(x) if x else None, wilcoxon_exact=signed_rank(x) if x else None,
                bootstrap_95=list(paired_bootstrap_ci(x, rng_seed=SEED)) if x else None)


def _cells(trials):
    cells = {(row["arm"], row["case_id"]): row for row in trials}
    expected = set(product(ARMS, TEST_IDS))
    if (len(cells) != len(trials) or not cells.keys() <= expected
            or any(t["eval_budget"] != EVAL_BUDGET or t["slots_used"] != EVAL_BUDGET for t in trials)):
        raise ValueError("Repeated, unknown or unequal-budget arm/bridge cell")
    return cells if cells.keys() == expected else {}


def contrasts(trials):
    """One prespecified primary endpoint per hypothesis. Mass is paired only on joint successes."""
    cells = _cells(trials)
    if not cells:
        return []
    result = []
    for other in (FREE, NO_MEMORY, SHUFFLED, RULE, NSGA):
        pairs = [(bid, cells[ONLINE, bid], cells[other, bid]) for bid in TEST_IDS]
        success = mcnemar([(a["feasible"], b["feasible"]) for _, a, b in pairs])
        metrics = {key: _paired(pairs, key) for key in ("feasible", "first_feasible_score", "best_feasible_mass_kg")}
        result.append(dict(arm_a=ONLINE, arm_b=other, n_pairs=15, mcnemar=success, metrics=metrics,
                           primary=None, engineering_release=False))
    family = []
    for item, (name, other, field, method) in zip(result[:3], PRIMARY, strict=True):
        if item["arm_b"] != other:
            raise ValueError("Unregistered comparison")
        p = (item["mcnemar"]["p_value"] if method == "mcnemar_exact"
             else item["metrics"][field]["wilcoxon_exact"])
        n = item["metrics"][field]["n_nonzero"]
        item["primary"] = dict(hypothesis=name, endpoint=field, method=method, p_value=p,
                               effective_n=n, min_attainable_p=min(1., 2/2**n))
        family.append(p)
    for item, adjusted in zip(result[:3], holm_bonferroni(family), strict=True):
        item["primary"].update(holm_p=adjusted, reject=adjusted <= .05)
    return result


def _early_late(scores):
    values = scores[:5] + scores[-5:]
    delta = mean(values[:5])-mean(values[-5:])
    permuted = [(2*sum(values[i] for i in group)-sum(values))/5 for group in combinations(range(10), 5)]
    p = sum(abs(x) >= abs(delta)-1e-12 for x in permuted)/len(permuted)
    return dict(early=values[:5], late=values[5:], early_minus_late=delta,
                permutations=len(permuted), p_two_sided=p)


def learning_test(trials):
    cells = _cells(trials)
    if not cells:
        return None
    scores = [cells[ONLINE, bid]["first_feasible_score"] for bid in TEST_IDS]
    gap = [s-cells[NO_MEMORY, bid]["first_feasible_score"] for s, bid in zip(scores, TEST_IDS, strict=True)]
    return dict(first_score=_early_late(scores), gap_to_no_memory=_early_late(gap),
                early_ids=TEST_IDS[:5], late_ids=TEST_IDS[-5:], exploratory=True,
                caveat="Fixed order, different bridges and shared learning history limit exchangeability.",
                engineering_release=False)


def summarize(trials, arms=ARMS):
    summary = {}
    for arm in arms:
        records = [row for row in trials if row["arm"] == arm]
        n = len(records)
        if not n:
            continue
        masses = [r["best_feasible_mass_kg"] for r in records if r["feasible"]]
        events = [s for r in records for s in r["trace"]]
        local = [s for s in events if s.get("screen")]
        attempts = [s for s in local if s["evaluated"]]
        improved = sum(s["strict_improvement"] for s in attempts)
        utilities = [r["best_feasible_utility"] for r in records if r["feasible"]]
        attributions = [s["causal_update"] for s in events if "causal_update" in s]
        summary[arm] = dict(n=n, successes=len(masses), success_rate=len(masses)/n,
                            feasible_utility_mean=mean(utilities) if utilities else None,
                            inner_loop_improvements=improved,
                            inner_loop_strict_improvement_rate=improved/len(attempts) if attempts else None,
                            local_repairs=sum(r["local_repairs"] for r in records),
                            counterfactual_submissions=sum(s.get("counterfactual_audit", {}).get("submitted", 0)
                                                           for s in events),
                            **attribution_summary(attributions),
                            wilson_95=wilson(len(masses), n),
                            first_score_mean=mean(r["first_feasible_score"] for r in records),
                            feasible_mass_mean_kg=mean(masses) if masses else None,
                            llm_calls=sum(r["llm_calls"] for r in records),
                            invalid_actions=sum(r["invalid_actions"] for r in records),
                            evaluated=sum(r["evaluated_designs"] for r in records),
                            unevaluated_slots=sum(r["unevaluated_slots"] for r in records),
                            inner=sum(r["inner_loop_triggers"] for r in records),
                            outer=sum(r["outer_loop_triggers"] for r in records),
                            inner_confirmations=len(attempts),
                            below_gate_submitted=sum(s["screen"]["champion"]["p_safe"] < 1-s["alpha"]
                                                     for s in attempts),
                            local_candidates=sum(s["screen"]["neighbors"] for s in local),
                            screened_out=sum(s["screen"]["neighbors"]-s["screen"]["eligible"] for s in local),
                            inner_false_safe=sum(not s["metrics_after"]["hard_gates_passed"] for s in attempts),
                            screen_max_ms=max((s["screen"]["screen_ms"] for s in local), default=None),
                            status_counts=dict(Counter(s["status"] for s in events)), engineering_release=False)
    return summary


def _case_traces(trials, receipts):
    anchors = {t["case_id"]: t["trace"][0]["metrics_after"] for t in trials if t["arm"] == ONLINE}
    names = sorted(anchors, key=lambda b: (-len(anchors[b]["failures"]), -anchors[b]["violation"], b))[:2]
    return dict(criterion=registration()["hardest"], bridge_ids=names,
                switching=registration()["switching"],
                cases=[dict(qualification=next(r for r in receipts if r["bridge_id"] == bid),
                            memory={t["arm"]: t["memory"] for t in trials if t["case_id"] == bid and t["memory"]},
                            outer_diagnosis={t["arm"]: [dict(slot=e["slot"], diagnosis=loop.diagnosis(e["metrics_before"]))
                                                         for e in t["trace"] if "llm_turn" in e]
                                             for t in trials if t["case_id"] == bid and t["llm_calls"]},
                            arms={t["arm"]: t["trace"] for t in trials if t["case_id"] == bid}) for bid in names],
                engineering_release=False)


def _fmt(value):
    if value is None:
        return "—"
    if isinstance(value, (tuple, list)):
        return "［" + "，".join(map(_fmt, value)) + "］"
    return f"{value:.6g}" if isinstance(value, float) else str(value)


def _line(*values):
    return "| " + " | ".join(map(_fmt, values)) + " |"


def _bridge_table(r):
    """Keep an independent feasibility certificate distinct from the six trial outcomes."""
    rows = {(t["case_id"], t["arm"]): t for t in r["trials"]}
    modern = r["registration"]["protocol"] == "v52"
    names = (("规则", "进化", "自由", "标准化", "双环", "协同") if modern
             else ("规则", "进化", "自由", "无记忆", "乱序", "在线"))
    out = ["", "## 逐桥核对", "",
           "各列依次对应上表的六种方法，数字为首次通过全部硬门槛的槽位。"
           "“失败”表示预算内无可行解，“—”表示试验未完成。"
           "独立修复列仅列出资格校核用的操作数，不计入任何一臂。", "",
           _line("桥号", "跨度（m）", "轨数", "梁型", "初始失效", "独立修复", *names),
           _line("---", "---:", "---:", "---", "---", "---:", *(["---:"]*len(names)))]
    strata = dict(standard_box="标准箱梁", streamlined_wind_nose="流线风嘴",
                  deep_fishbelly="深鱼腹梁", obstacle_duct="管槽障碍")
    for site in r["qualification"]:
        bid = site["bridge_id"]
        cells = [rows.get((bid, arm)) for arm in r["registration"]["arms"]]
        scores = [(t["first_feasible"] or "失败") if t else None for t in cells]
        out.append(_line(bid, site["span_m"], site["rails"], strata[site["stratum"]],
                         "、".join(site["initial_failures"]), site["witness_ops"], *scores))
    return out


def _v52_pairs(trials):
    """Descriptive comparisons only. The old primary hypotheses belong to a different protocol."""
    cells = {(t["arm"], t["case_id"]): t for t in trials}
    if set(cells) != set(product(V52_ARMS, TEST_IDS)):
        return []
    output = []
    for a, b in ((STANDARDIZED, FREE), (ONLINE, STANDARDIZED), (COLLAB, ONLINE),
                 (COLLAB, RULE), (COLLAB, NSGA)):
        pairs = [(cells[a, bid], cells[b, bid]) for bid in TEST_IDS]
        delta = [x["best_feasible_utility"] - y["best_feasible_utility"]
                 for x, y in pairs if x["feasible"] and y["feasible"]]
        output.append(dict(arm_a=a, arm_b=b, n_pairs=len(pairs), both_feasible=len(delta),
                           success_difference=sum(x["feasible"] - y["feasible"] for x, y in pairs),
                           mean_utility_difference=mean(delta) if delta else None,
                           exploratory=True, engineering_release=False))
    return output


def _v52_report(r):
    config = r["registration"]
    lines = [
        "# V5.2 五维工程意图与局部协同", "",
        f"状态为 {r['status']}，工程意图为 {config['intent']['name']}。"
        f"HTTP 尝试 {r['budget']['http_attempts']} 次。仅供研究，工程放行标记为 engineering_release=false。",
        "离线提案只验证实现，不证明在线模型表现。" if r["mock_llm"] else "在线提案由本地物理复核。",
        "全部方案共用安全、动力学、制造装配、18 套规范和三维障碍门槛。"
        "缺证条款保持未核验，CAD 仅为离线编译预检。静态障碍净空至少 60 mm。", "",
        "仅合格方案按同桥初始设计归一化，质量、采购运输费和制造维保工时取正向损耗，"
        "安全与净空储备取负向损耗。综合效用越低越好。", "",
        _line("质量权重", "造价权重", "工时权重", "安全储备权重", "净空余量权重"),
        _line(*(["---:"]*5)), _line(*(config["intent"]["weights"][k] for k in INTENT_AXES)), "",
        "每臂六个槽位含初始设计，各语言模型臂最多五次调用。标准化组使用相同图语法和约束反馈，"
        "不读历史卡片和代理模型。内环先筛预测改进，复算后仅接受合格且效用严格降低的候选。"
        "改善率以全部内环实算为分母，无实算时记作缺测。", "",
        _line("方法", "通过", "合格效用均值", "提案调用", "局部修复", "内环改善/实算", "改善率"),
        _line("---", "---:", "---:", "---:", "---:", "---:", "---:")]
    for arm, s in r["summary"].items():
        lines.append(_line(arm, f"{s['successes']}/{s['n']}", s["feasible_utility_mean"], s["llm_calls"],
                           s["local_repairs"], f"{s['inner_loop_improvements']}/{s['inner_confirmations']}",
                           s["inner_loop_strict_improvement_rate"]))
    lines += _bridge_table(r)
    lines += ["", "## 跨桥力学经验更新与迁移", "",
              f"每桥每个学习臂另有 {CONTROL_BUDGET} 次对照预算。所有臂完成搜索后才允许实测对照，"
              "不得用于当前桥选优、代理拟合或补足失败槽位。各臂独立累计经验。"
              "直接归因包含单动作、单动作对照和留一实测，其他项为条件加性估计。", "",
              _line("方法", "对照送算", "直接归因", "总归因", "直接比例"), _line("---", "---:", "---:", "---:", "---:")]
    for arm in (ONLINE, COLLAB):
        if arm in r["summary"]:
            s = r["summary"][arm]
            lines.append(_line(arm, s["counterfactual_submissions"], s["direct_counterfactual_count"],
                               s["attribution_count"], s["direct_counterfactual_share"]))
    if r["contrasts"]:
        lines += ["", "## 完整十五桥配对描述", "", "效用差取前者减后者，只统计双方均通过的桥。", "",
                  _line("前者", "后者", "通过数差", "共同通过", "平均效用差"),
                  _line("---", "---", "---:", "---:", "---:")]
        for item in r["contrasts"]:
            lines.append(_line(item["arm_a"], item["arm_b"], item["success_difference"],
                               item["both_feasible"], item["mean_utility_difference"]))
    return "\n".join(lines)


def report(r):
    if r["registration"]["protocol"] == "v52":
        return _v52_report(r)
    b, physical = r["budget"], r["physics"]
    mock = b["mock_llm"]
    method = "离线模拟提议" if mock else "在线模型提议"
    status = "已完成" if r["status"] == "complete" else "调用预算已用尽，本次结果不作推断"
    effects = r["attribution_counts"]
    gate = r["registration"]["switching"]
    cells = list(r["summary"].values())
    statuses = Counter(e["status"] for t in r["trials"] for e in t["trace"])
    labels = dict(physical_alias="同一物理模型", empty_or_duplicate="重复或空修改", inactive_or_alias="未生效修改",
                  preflight_rejection="预检拒绝", invalid_action="提案无效", invalid_geometry="几何无效",
                  outer_call_cap="达到外环调用上限", no_safe_neighbor="无合格邻居", mesh_rejection="网格拒绝",
                  interrupted="调用中断", transport_error="通信失败")
    unavailable = [f"{labels.get(k, k)} {n} 次" for k, n in sorted(statuses.items()) if k != "measured"]
    completed = sum(t["slots_used"] for t in r["trials"])
    skipped = sum(t["inner"]-t["inner_confirmations"] for t in cells)
    rejected = [c["primary"]["hypothesis"] for c in r["contrasts"] if c["primary"] and c["primary"]["reject"]]
    conclusion = (("经 Holm 校正后，达到显著性阈值的假设为 " + "、".join(rejected) + "。") if rejected
                  else "三个主检验经 Holm 校正均未达到显著性阈值，未观察到在线记忆具有统计显著优势。")
    out = [
        "# V5 跨桥修复与双环切换试验", "",
        f"**{method}，{status}。** 已完成 {len(r['trials'])} 个桥梁与算法组合。"
        "本报告仅供研究，工程放行标记为 `engineering_release: false`。", "",
        "离线提议仅检验程序与实验设计，不能据此推断在线模型或跨桥力学经验更新与迁移的实际收益。" if mock else
        "所有有效设计均须经过独立物理测量。无效输出占用轮次，不补方案、不计可行。",
        "初轮离线联调后补充了局部截面缩减预筛、重复设计排除和跨失效类型的乱序核验。"
        "六臂、桥序、预算和主检验保持不变。"
        "这些桥已用于程序验证，正式外推仍需独立样本。", "",
        f"本次使用 `{r['grammar']}`。每个组合固定六个机会，含初始基线。"
        "候选未通过预检、重复、模型调用受限或内环没有安全候选时，该轮没有物理成绩。", "",
        "采用统一组合语法，按制造件实体外廓和障碍盒的有限三维范围计算静态净距。", "",
        "## 数据与证据", "",
        f"开发桥仅有四座，各使用一次原子操作。测试组有 {len(r['qualification'])} 座桥，"
        "初始设计全部失败且均有独立实算的组合修复。资格核验的答案不提供给控制器。"
        "该样本按难度与可修复性选取，结论限于本组桥梁。", "",
        f"已完成组合共有 {completed} 个槽位，{physical['charged_designs']} 个有实测结果，"
        f"涉及 {physical['unique_trial_designs']} 个不同物理设计。"
        f"本次全流程新增 {physical['computed_this_run']} 次计算，命中缓存 {physical['cache_hits_this_run']} 次。"
        "每个物理设计均校核 216 个有符号工况、双轴宽带响应和 217 个净空状态。"
        "三维障碍为另行判定的静态净距。18 套规范中的缺证条款保持未核验，不代表工程验收。", "",
        ("未计入物理成绩的原因为" + "、".join(unavailable) + "。") if unavailable
        else ("已完成组合的所有槽位均有实测结果。" if completed else "尚无已完成的组合。"), "",
        f"累计模型调用 {b['calls_used']} 次，其中网络请求 {b['http_attempts']} 次。"
        f"匹配核对覆盖 {r['matched_prompts']} 对提示，长度按本地分词器计算。内环不调用模型。", "",
        f"仅当方案可行、拓扑已有同桥可行记录、马氏距离不超过 {gate['tau_ood']}、"
        f"预测标准差不超过 {gate['tau_sigma']} 且安全概率至少为 {1-gate['alpha']:.0%} 时进入内环。"
        f"每次筛选 {gate['neighbor_count']} 个邻域设计，最多提交一个实算。"
        "局部预筛按轴力不变估计截面积缩减的影响，按两轴惯性矩折减估计屈曲风险。"
        "任一估计利用率大于 1 时剔除该邻域设计。此近似无法保证重新分配的内力或振动响应。", "",
        "## 六臂结果", "",
        _line("方法", "修复数", "首次可行均分", "可行质量均值（kg）", "核验数", "调用数", "内环", "外环", "内环复核未通过"),
        _line("---", "---:", "---:", "---:", "---:", "---:", "---:", "---:", "---:")]
    for arm, s in r["summary"].items():
        out.append(_line(arm, f"{s['successes']}/{s['n']}", s["first_score_mean"], s["feasible_mass_mean_kg"],
                         s["evaluated"], s["llm_calls"], s["inner"], s["outer"], s["inner_false_safe"]))
    out += ["", "首次可行按槽位计分，含基线，失败记 7 分，越低越好。质量只对可行设计计算。"
            "安全概率是代理模型估计，任何被推荐的候选仍须实算确认。", "",
            f"内环累计筛选 {sum(s['local_candidates'] for s in cells)} 个邻域候选，"
            f"其中 {sum(s['screened_out'] for s in cells)} 个未达到全部筛选条件。"
            f"共实算复核 {sum(s['inner_confirmations'] for s in cells)} 个内环推荐，"
            f"低于安全概率门槛送算 {sum(s['below_gate_submitted'] for s in cells)} 个，"
            f"高置信但复核未通过 {sum(s['inner_false_safe'] for s in cells)} 个。"
            f"另有 {skipped} 次内环未送算。"
            f"单轮最长筛选时间为 {_fmt(max((s['screen_max_ms'] or 0 for s in cells), default=0))} 毫秒。", "",
            "## 配对统计", ""]
    if r["contrasts"]:
        out += [f"**{conclusion}**", "", "以桥为配对单位。三个主检验按 Holm 方法控制家族错误率 0.05。"
                "H1 使用成功率的双侧精确 McNemar 检验，H2 和 H3 使用首次可行分数的双侧精确 Wilcoxon 检验。"
                "差值为在线双环臂减去对照臂，质量限双方均可行的桥。区间采用两万次配对自助重采样。"
                "在线记忆共享早期桥梁的结果，跨桥独立和可交换的假设可能不满足，区间和检验只作条件性描述。", "",
                _line("假设或探索", "对照", "有效非零对", "主检验 p", "校正 p", "首次分差及 95% 区间", "首次 p", "配对质量差（kg）及 95% 区间", "质量 p", "质量配对数"),
                _line("---", "---", "---:", "---:", "---:", "---", "---:", "---", "---:", "---:")]
        for item in r["contrasts"]:
            p = item["primary"] or {}
            a, m = (item["metrics"][field] for field in ("first_feasible_score", "best_feasible_mass_kg"))
            out.append(_line(p.get("hypothesis", "探索"), item["arm_b"], p.get("effective_n"),
                             p.get("p_value"), p.get("holm_p"), _fmt(a["delta"])+_fmt(a["bootstrap_95"]),
                             a["wilcoxon_exact"], _fmt(m["delta"])+_fmt(m["bootstrap_95"]),
                             m["wilcoxon_exact"], m["n_pairs"]))
        early = r["early_late"]["first_score"]
        adjusted = r["early_late"]["gap_to_no_memory"]
        out += ["", f"前五桥减去后五桥的均分差为 {_fmt(early['early_minus_late'])}，"
                f"252 种分组的双侧置换 p 值为 {_fmt(early['p_two_sided'])}。"
                f"扣除无记忆臂同期分数后的差为 {_fmt(adjusted['early_minus_late'])}，"
                f"双侧置换 p 值为 {_fmt(adjusted['p_two_sided'])}。"
                "桥型难度和历史学习状态随顺序变化，此比较仅供探索。"
                "并列或一致结果会减少有效样本数，理论最小 p 值不能保证检验功效。"]
    else:
        out.append("仅完整的十五桥六臂数据进入预注册推断。")
    out += _bridge_table(r)
    out += ["", "## 跨桥力学经验更新与迁移", "",
            f"直接实测归因比例为 {_fmt(r['direct_counterfactual_share'])}。"
            f"内环实测严格改进率为 {_fmt(r['inner_loop_strict_improvement_rate'])}。",
            "每个实测转移均记录各指标的有符号差值。有同桥单操作对照时记录实测效应，"
            "其余组合采用带证据折扣的条件加性估计。组合各分量无法由一次前后对比独立识别。"
            f"测试阶段记录了 {effects.get('measured_single', 0)} 次单项实测、"
            f"{effects.get('measured_leave_one_out', 0)} 次实测留一对照和 "
            f"{effects.get('conditional_additive_estimate', 0)} 次条件估计。"
            "两种记忆在每座桥开始时锁定同一历史记录。乱序组只在同类卡片内置换干预，"
            "每张正向建议都须来自另一类失效，条件同类的卡片数量原则上不超过该组一半。", "",
            "深度案例按初始失效项数、违约量、桥号排序选取前两座。逐轮诊断、修复理由和复算结果见 "
            "`deep_case_traces.json`。学习曲线见 `learning_curve.csv`。", "",
            f"决策账本末端 SHA-256 为 `{b['ledger_sha256']}`。", "",
            f"本次访问的物理数值 SHA-256 为 `{physical['numerical_sha256']}`，不含计时信息。"]
    if r["learning_curve"]:
        latest = r["learning_curve"][-1]
        initial = sum(e["positive_support"] > 0 for e in r["development_prior"]["edges"])
        out += ["", f"开发桥提供 {initial} 条正向边。完成 {latest['bridge_id']} 后共记录 "
                f"{latest['active_causal_edges']} 条正向边和 {latest['anti_pattern_count']} 条反例记录。"
                "图中边数增加反映积累的经验量，其效果由逐桥配对结果评估。"]
    return "\n".join(out)


def _export(directory, result):
    deep = _case_traces(result["trials"], result["qualification"])
    for case in deep["cases"]:
        bid = case["qualification"]["bridge_id"]
        case["survey"] = next(s for s in result["surveys"] if s["bridge_id"] == bid)
    deep.update(ledger_sha256=result["budget"]["ledger_sha256"], mock_llm=result["mock_llm"],
                grammar=result["grammar"])
    fields = ("bridge_idx", "bridge_id", "active_causal_edges", "anti_pattern_count", "steps_to_feasible",
              "best_feasible_mass_kg", "inner_loop_triggers", "outer_loop_triggers", "transitions",
              "engineering_release")
    csv_text = StringIO(newline="")
    writer = csv.DictWriter(csv_text, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in result["learning_curve"]:
        writer.writerow(dict(row, engineering_release="false"))
    ledger.write_report(directory/"learning_curve.csv", csv_text.getvalue())
    ledger.write_report(directory/"deep_case_traces.json", deep)
    ledger.write_report(directory/"v5_evolution_report.md", report(result))
    ledger.write_report(directory/"v5_evolution_results.json", result)


def _protocol(cases, development, *, protocol="v5", intent=None):
    sources = {p.name: sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
               for p in Path(__file__).parent.glob("*.py")}
    return dict(registration=registration(protocol, intent), cases=[c.spec.name for c in cases],
                materials_sha256=digest(sorted((k, repr(v)) for k, v in cases[0].spec.registry().items()))
                if cases else None,
                surveys=[(c.envelope.envelope_sha256, graph_sha256(c.spec), c.zones,
                          [asdict(o) for o in c.obstacles]) for c in (*development, *cases)],
                evaluator=cohort.evaluator_digest(), module_sha256=sources,
                implementation_sha256=ledger.implementation_digest_lf(), grammar_source=loop.GRAMMAR_SOURCE,
                primitive_sha256=digest(loop.PRIMITIVE_CATALOG), engineering_release=False)


def run(output_dir, *, mock_llm=True, model=ledger.DEFAULT_MODEL, max_api_calls=None,
        workers=2, bridge_count=15, cache_dir=None, protocol="v5", intent=None):
    """Use a new directory per protocol. A higher cap resumes a charged interruption."""
    if type(bridge_count) is not int or not 1 <= bridge_count <= len(TEST_IDS):
        raise ValueError("Only leading prefixes of the fixed survey are allowed")
    profile = resolve_intent(intent)
    config = registration(protocol, profile)
    modern = protocol == "v52"
    if max_api_calls is None:
        max_api_calls = config["max_calls"]
    if type(max_api_calls) is not int or not 0 <= max_api_calls <= V5_API_HARD_CAP:
        raise ValueError("V5 API hard cap exceeded")
    directory = Path(output_dir)
    development, tests = cohort.cohort()
    cases = tests[:bridge_count]
    manifest = _protocol(cases, development, protocol=protocol, intent=profile)
    guard = BudgetGuard(directory, study=STUDY, max_api_calls=max_api_calls, model=model,
                        mock_llm=mock_llm, protocol=manifest)
    with guard, PhysicsCache(cache_dir or directory, workers=workers) as cache:
        first_calls = guard.calls_used
        if first_calls > max_api_calls:
            raise BudgetExhaustedError("Existing calls exceed requested cap")
        ledger.write_report(directory/"preregistration.json", manifest)
        receipts = cohort.qualification(cache, cases)
        pairs = cohort.development_pairs(cache, development)
        memory, gps = _seed(pairs, intent=profile, arms=(ONLINE, COLLAB) if modern else ARMS[3:])
        collab_memory = _seed(pairs, intent=profile, arms=())[0] if modern else None
        prior = memory.export()
        matched, pending = 0, None
        for idx, case in enumerate(cases, start=1):
            try:
                matched += _run_bridge(case, idx, cache, guard, memory, gps, protocol=protocol,
                                       intent=profile, collab_memory=collab_memory)
            except BudgetExhaustedError:
                pending = dict(case_id=case.spec.name, charged_calls=guard.calls_used,
                               completed_bridges=idx-1, engineering_release=False)
                break
            print(f"V5 {case.spec.name}  {idx}/{len(cases)}  calls={guard.calls_used}  "
                  f"new_measurements={cache.computed}  hits={cache.hits}", flush=True)
        trials = list(guard.trials.values())
        cells = {(t["arm"], t["case_id"]) for t in trials}
        if pending is None and cells != set(product(config["arms"], (c.spec.name for c in cases))):
            raise ValueError("Missing experiment cells")
        if guard.calls_used > min(max_api_calls, bridge_count*sum(config["call_caps"].values())):
            raise ValueError("Call accounting mismatch")
        physical = [e["metrics_after"] for t in trials for e in t["trace"] if e["evaluated"]]
        budget = dict(guard.summary(), calls_this_run=guard.calls_used-first_calls)
        # The decision guard contains no solver records. Those are isolated
        # in a different, arm-independent measurement guard.
        budget["decision_ledger_measurements"] = budget.pop("physical_measurements")
        budget["physical_measurements"] = len(physical)
        physics = dict(charged_designs=len(physical), unique_trial_designs=len({m["physics_sha256"] for m in physical}),
                       computed_this_run=cache.computed, cache_hits_this_run=cache.hits,
                       accessed_rows=len(cache.accessed), numerical_sha256=digest(cache.accessed),
                       cache_rows=len(cache.guard.measurements), cache_sha256=cache.guard.summary()["ledger_sha256"],
                       cache_file=cache.guard.path.name, engineering_release=False)
        summary = summarize(trials, config["arms"])
        confirmed = sum(s["inner_confirmations"] for s in summary.values())
        improved = sum(s["inner_loop_improvements"] for s in summary.values())
        physics["counterfactual_submissions"] = sum(s["counterfactual_submissions"] for s in summary.values())
        result = dict(status="budget_exhausted" if pending else "complete", pending=pending,
                      mock_llm=mock_llm, grammar=loop.grammar.__name__.rsplit(".", 1)[-1],
                      registration=config, qualification=receipts, development_prior=prior,
                      surveys=[case.record() for case in (*development, *cases)],
                      budget=budget, physics=physics, matched_prompts=matched, trials=trials, summary=summary,
                      learning_curve=memory.learning_curve, causal_graph=memory.export(),
                      collab_graph=collab_memory.export() if modern else None,
                      **attribution_summary(s["causal_update"] for t in trials for s in t["trace"]
                                            if "causal_update" in s),
                      inner_loop_strict_improvement_rate=improved/confirmed if confirmed else None,
                      contrasts=(_v52_pairs(trials) if modern else contrasts(trials)) if not pending else [],
                      early_late=learning_test(trials) if not pending and not modern else None,
                      engineering_release=False)
        _export(directory, result)
        return result


def main(argv=None):
    parser = ledger.common_parser("Paired V5 bridge evolution experiment", None)
    parser.add_argument("--protocol", choices=("v5", "v52"), default="v5")
    parser.add_argument("--intent", choices=tuple(INTENT_PRESETS), default="balanced")
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    parser.add_argument("--bridge-count", type=int, choices=range(1, 16), default=15,
                        help="Leading test prefix. Only all 15 support registered inference.")
    parser.add_argument("--cache-dir", type=Path, help="Separate V5 pure physics journal")
    options = vars(parser.parse_args(argv))
    result = run(**options)
    print(checked_json(dict(status=result["status"], budget=result["budget"], physics=result["physics"],
                            engineering_release=False)))
    return 0 if result["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
