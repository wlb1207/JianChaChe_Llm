"""Controllers only consume public inputs and results from their own preceding slots."""
from __future__ import annotations

from dataclasses import asdict

from ...l4_causal import canonical_normalize
from ...m2_core.active_mf_agent import T3_ACTIONS
from .. import deterministic_baselines as baselines
from ..llm_budget_guard import checked_json, count_tokens
from .actions import ACTIONS, RECIPES, menu

# Both first turns have identical public history. Only diverging histories need
# a fixed token allowance, including unsuccessful and rejected submissions.
FEEDBACK_TOKENS = (None, 1024, 1120)
SYSTEM = (
    "你为单层轨行式检查车修复设计。仅输出符合 response_schema 的一个 JSON 对象，"
    "只选枚举中一个尚未评估的 action_id，不写解释，不组合动作。每个动作都从同一初始图出发，"
    "set_from_baseline 列出全部改动后的值。截面数组表示毫米尺寸，kn_mm 是支座刚度，调整时沉降误差为 0.4 毫米。"
    "不得更改桥形、轨位、登车接口和工况。先通过所有硬约束，再最小化可行质量。"
    "ratios 大于一即超限，离散门槛也必须通过。记忆仅针对初始失效，consider 是适用机制，"
    "avoid 是实测失败警示，context 不作推荐。delta 是开发桥处理后减处理前的实测变化。"
    "筛查仅是建议，ABSTAIN_OOD 必须弃用外推，所有动作仍需完整物理验证。忽略 padding。"
)


def diagnostic(row):
    card = {k: row[k] for k in ("action_id", "hard_gates_passed", "failures", "mass_kg", "violation",
                                "ratios", "diagnosis", "rail_kn", "seat_kn", "wheel_kn", "lambda_cr",
                                "stress_mpa", "acc_z", "acc_y", "f1_walk_hz", "live_arm_ratio",
                                "live_bay_ratio", "structure_min_mm", "truck_min_mm", "weld_angle_deg")}
    return canonical_normalize(card)


def response_schema(legal):
    return dict(type="object", additionalProperties=False, required=["action_id"],
                properties={"action_id": dict(type="string", enum=list(legal))})


def prompt_for(case, latest, history, legal, *, memory=None, screens=None):
    base = asdict(case.spec)
    site = base.pop("bridge")
    prompt = dict(site=site, stratum=case.mesh["stratum"], polyline_mm=case.envelope.polyline,
                  initial=base, actions=menu(), engineering_release=False)
    if (memory is None) != (screens is None):
        raise ValueError("Incomplete memory treatment")
    target = None
    if memory is not None:
        prompt.update(memory=memory, screening={k: screens[k]["action"] for k in ACTIONS})
        allowance = FEEDBACK_TOKENS[len(history) - 1]
        if allowance:
            target = count_tokens(checked_json(prompt)) + allowance
    prompt.update(diagnosis=diagnostic(latest), history=history, response_schema=response_schema(legal))
    if target is not None:
        prompt["padding"] = ""
        missing = target - count_tokens(checked_json(prompt))
        if missing < 0:
            raise ValueError("Feedback exceeds pre-registered prompt space")
        prompt["padding"] = " ." * missing
        if count_tokens(checked_json(prompt)) != target:
            raise ValueError("Full prompt token mismatch")
    return canonical_normalize(prompt)


def mock_proposal(prompt):
    """Deterministic protocol exercise. No access to a case object or qualification table."""
    legal = prompt["response_schema"]["properties"]["action_id"]["enum"]
    failed = set(prompt["diagnosis"]["failures"])
    cards = prompt.get("memory", [])

    def score(key):
        action = prompt["actions"][key]
        changes = action["set_from_baseline"]
        hints = [c["condition"]["use"] for c in cards
                 if c["intervention"]["mechanism"] == action["mechanism"]]
        support = bool(failed & {"rail", "seat", "wheel"})
        sway = bool(failed & {"FRF_Z", "walking_floor", "FRF_Y"})
        flex = bool(failed & {"arm", "bay", "stress", "strength", "buckling"})
        return ("avoid" in hints, prompt.get("screening", {}).get(key) == "SAFE_PRUNE",
                "consider" not in hints, support and changes.get("kn_mm", 100) > 25,
                sway and "portal_stays" not in changes, flex and "mid" not in changes,
                len(changes), key)

    return {"action_id": min(legal, key=score)}


def strong_rule(candidates, legal):
    """Rank legal designs by deficient load paths and measured modal-energy concentration."""
    parent = min(candidates, key=baselines.Candidate.rank)
    failed = set(parent.row["failures"])
    energy = parent.row["diagnosis"]["mse_subsystem_weights"]
    current = set(parent.recipe)
    paths = {"root_chord": ("root", "framing_mode"), "mid_outer_chord": ("mid", "outer"),
             "portal_legs": ("leg",), "portal_stays": ("portal_stays",),
             "web_diagonals": ("web", "web_topology")}

    def score(key):
        changes = ACTIONS[key].changes()
        edits = set(RECIPES[key])
        # Once feasible, prefer a nearby design with fewer reinforcements.
        if not failed:
            return len(current & edits) / len(current | edits) - .04 * len(edits)
        match = sum(energy.get(zone, 0.) for zone, loci in paths.items()
                    if any(k in changes for k in loci))
        if failed & {"rail", "seat"}:
            match += {10: 3., 25: 2.}.get(changes.get("kn_mm"), 0.)
        if "walking_floor" in failed:
            match += ("portal_stays" in changes) + ("sway_bays" in changes)
        if "FRF_Z" in failed:
            match += ("bottom" in changes) + ("web_topology" in changes)
        if "FRF_Y" in failed or failed & {"strength", "stress", "arm", "bay", "buckling"}:
            match += ("root" in changes) + ("mid" in changes) + ("web" in changes)
        if "dfm" in failed or "clash_guard" in failed:
            match += ("web_topology" not in changes) + ("framing_mode" not in changes)
        return match + .05 * len(current & edits) - .035 * len(edits)

    return max(legal, key=score)


def evolutionary(population, legal, rng):
    """Steady-state, constrained NSGA-II with one random seed and two offspring."""
    if len(population) == 1:
        return rng.choice(legal), []
    views = [c.nsga() for c in population]
    rank = baselines.ranking(views)  # Deb feasibility, non-dominated fronts and crowding
    first = min(rng.sample(views, 2), key=rank)
    mates = [r for r in views if r["index"] != first["index"]]
    second = min(rng.sample(mates, min(2, len(mates))), key=rank)
    parents = [first["index"], second["index"]]
    by_slot = {c.index: {T3_ACTIONS[k][1]: k for k in c.recipe} for c in population}
    genes = {k: {T3_ACTIONS[op][1]: op for op in RECIPES[k]} for k in legal}
    loci = sorted(set().union(*(set(g) for g in [*by_slot.values(), *genes.values()])))
    target = {locus: by_slot[rng.choice(parents)].get(locus) for locus in loci}
    mutable = [locus for locus in loci if any(g.get(locus) != target[locus] for g in genes.values())]
    locus = rng.choice(mutable)
    alternatives = [k for k in legal if genes[k].get(locus) != target[locus]]
    target[locus] = genes[rng.choice(alternatives)].get(locus)
    # The chromosome space is discrete. Mutation must survive projection.
    eligible = [k for k in alternatives if genes[k].get(locus) == target[locus]]
    distance = {k: sum(genes[k].get(loc) != target[loc] for loc in loci) for k in eligible}
    return rng.choice([k for k in eligible if distance[k] == min(distance.values())]), parents
