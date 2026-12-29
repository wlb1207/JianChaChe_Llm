"""Matched six-design trials under a stricter twelve-solve *site-wide* cap.

Controllers may request only the physics of a fully specified design on their
current bridge. They never receive the evaluation registry, donor outcomes,
other controllers' recipes, timings, or cache status.
"""
from __future__ import annotations

from dataclasses import dataclass
import random

from .. import l4_causal as causal
from ..m2_core.active_mf_agent import T3_ACTIONS
from ..m2_core.pilot_bench import ranking
from .blind24_generator import ARMS, IDS, ORDER_SEED, TRIAL_SIZE
from .causal_adapter import SubgraphActionGrammar as Grammar, to_bridge_fingerprint
from .evaluation_book import PhysicalBudgetExhausted
from .measurements import diagnosis

# All arms independently request the same three fixed starting designs.
STARTS = (
    (),
    ("framing_haunched_root", "root_depth_delta_180", "web_topology_warren",
     "root_140", "mid_100", "web_4", "tie_80", "leg_100", "outer_100"),
    ("framing_fish_belly", "root_depth_delta_300", "web_topology_x_brace",
     "root_180", "mid_140", "outer_120", "web_8", "leg_140",
     "portal_stays_longitudinal_z", "stay_section_40x40x4"),
)
GENES = {
    "root": ("root_120", "root_140_5", "root_140", "root_160", "root_180", "root_200"),
    "mid": ("mid_100_4", "mid_100", "mid_120", "mid_140", "mid_180"),
    "outer": ("outer_100", "outer_100_5", "outer_120", "outer_160"),
    "web": ("web_4", "web_8", "web_10"), "leg": ("leg_100", "leg_120", "leg_140", "leg_160"),
    "tie": ("tie_60", "tie_80", "tie_100"), "kn_mm": ("seat_10", "seat_25", "seat_50", "seat_80"),
    "deck_walkway": ("deck_Q355B", "deck_6082-T6"), "root_truss": ("grade_Q355B", "grade_Q460C"),
    "web_topology": ("web_topology_warren", "web_topology_w_x_k", "web_topology_k_x_w",
                     "web_topology_x_brace"),
    "portal_stays": ("portal_stays_none", "portal_stays_longitudinal_z", "portal_stays_spatial_xz"),
    "framing_mode": ("framing_portal_straight", "framing_fish_belly", "framing_haunched_root"),
    "root_depth_delta_mm": ("root_depth_delta_180", "root_depth_delta_300", "root_depth_delta_350"),
    "stay_section": ("stay_section_40x40x4", "stay_section_20x20x2"),
    "sway_bays": ("sway_0", "sway_4", "sway_12"),
}


def _loci(keys):
    return {T3_ACTIONS[key][1]: key for key in keys}


def combine(*recipes):
    genes = _loci(key for recipe in recipes for key in recipe)
    return tuple(genes[k] for k in sorted(genes))


@dataclass(frozen=True)
class Candidate:
    index: int
    recipe: tuple
    row: dict

    def rank(self):
        r = self.row
        return (not r["verified"], r["violation"], r["mass_kg"],
                max(r["acc_z"], r["acc_y"]), self.index)

    def nsga(self):
        r = self.row
        return dict(index=self.index, feasible=r["verified"], r={"total": r["violation"]},
                    objectives=[r["mass_kg"], r["stress_mpa"], max(r["acc_z"], r["acc_y"])])


def _fallbacks():
    # Deterministic geometry-only fallback. No retry of a charged solve.
    for root in GENES["root"]:
        for leg in GENES["leg"]:
            yield (root, leg, "web_8" if root == "root_180" else "web_4")


def _rule_moves(parent, turn):
    """Rank local edits using measured modal-energy concentration and hard gates."""
    row = parent.row
    d = diagnosis(row)
    r = row["ratios"]
    w = d.mse_subsystem_weights
    zones = sorted(w, key=lambda z: (-w[z], z))
    chord = "root_180" if w["root_chord"] >= w["mid_outer_chord"] else "outer_120"
    portal = "leg_140" if w["portal_legs"] >= w["portal_stays"] else "stay_section_40x40x4"
    failures = set(row["failures"])
    if "clash_guard" in failures or "loaded_clearance" in failures:
        yield ("portal_stays_none", "web_topology_warren", "leg_100", "sway_0")
        yield ("web_topology_w_x_k", "portal_stays_longitudinal_z", "stay_section_20x20x2")
    if "portal" in failures:
        yield ("leg_100", "header_200", "portal_stays_none")
    if "deck_plate" in failures:
        yield ("deck_Q355B",)
    if "dfm" in failures:
        yield ("root_140", "mid_120", "outer_100_5", "web_4", "leg_100", "web_topology_warren")
    if max(r["rail"], r["wheel"], r["seat"]) > 1:
        for k in ("seat_10", "seat_25", "seat_80"):
            yield (k, "mid_140", chord, "web_8") if r["rail"] > 1 else (k, "deck_6082-T6")
    if max(r["overturn"], r["overload"], r["park"]) > 1:
        yield ("mid_180", "root_180", "web_8", "deck_Q355B")
    if row["verified"]:
        # Remove stock first from the less energetic groups.
        trim = {"root_chord": ("root_120",), "mid_outer_chord": ("mid_100_4", "outer_100"),
                "web_diagonals": ("web_4", "tie_60"), "portal_legs": ("leg_100",)}
        if turn == 0:
            light = "mid_100_4" if w["root_chord"] >= w["mid_outer_chord"] else "root_140_5"
            yield ("deck_6082-T6", light, "web_4", "tie_60")
        for zone in reversed(zones):
            if zone in trim:
                yield (*trim[zone], "deck_6082-T6")
        yield ("root_120", "mid_100_4", "web_4", "outer_100", "leg_100", "tie_60")
    if d.failure_regime == "topological_switch_required":
        yield ("framing_haunched_root", "root_depth_delta_180", "web_topology_w_x_k",
               "portal_stays_longitudinal_z", "stay_section_20x20x2", "web_4")
    if max(r["FRF_Z"], r["FRF_Y"]) > 1:
        if d.broadband_z_ratio >= d.broadband_y_ratio:
            yield ("sway_12", "bottom_all", portal, "tie_100", "web_8")
        else:
            yield ("framing_fish_belly", "root_depth_delta_350", chord, "web_8")
    if max(r["stress"], r["strength"]) > 1:
        yield ("root_180", "grade_Q460C", "mid_140", "web_8", "leg_140")
    stiffen = {"root_chord": ("root_180", "web_8", "root_depth_delta_350", "framing_haunched_root"),
               "mid_outer_chord": ("outer_120", "mid_140", "web_8"),
               "portal_legs": ("leg_140", "header_280", "portal_stays_longitudinal_z",
                               "stay_section_40x40x4"),
               "portal_stays": ("portal_stays_spatial_xz", "stay_section_40x40x4"),
               "web_diagonals": ("web_topology_x_brace", "web_8", "tie_100"),
               "deck_walkway": ("deck_6082-T6", "outer_120")}
    for zone in zones:
        if zone in stiffen and w[zone] > 0:
            yield stiffen[zone]
    yield from _fallbacks()


def _offspring(population, rng):
    """Steady-state NSGA-II with binary tournaments, uniform crossover and locus mutation."""
    views = [p.nsga() for p in population]
    rank = ranking(views)  # stock constrained fronts and crowding distances
    def tournament():
        return min(rng.sample(views, 2), key=rank)["index"]
    a, b = tournament(), tournament()
    by_index = {p.index: _loci(p.recipe) for p in population}
    child = {}
    for locus in sorted(set(by_index[a]) | set(by_index[b])):
        value = by_index[rng.choice((a, b))].get(locus)
        if value:
            child[locus] = value
    for locus in rng.sample(sorted(GENES), rng.randint(2, 5)):
        child[locus] = rng.choice([k for k in GENES[locus] if k != child.get(locus)])
    return tuple(child.values()), [a, b]


def _survive(population):
    views = [p.nsga() for p in population]
    rank = ranking(views)
    return sorted(population, key=lambda p: rank(p.nsga()))[:len(STARTS)]


def _trial(case, arm, index, graph, evaluate):
    """Evaluate returns only the current requested design or a geometry rejection."""
    rows, trace = [], []
    seen, physical = set(), set()

    def propose(recipe, kind, parents=()):
        keys = combine(recipe)
        if keys in seen:
            return None
        seen.add(keys)
        result = evaluate(keys)
        if result is None or result["physics_sha256"] in physical:
            return None
        if result["bridge_id"] != case.spec.name:
            raise causal.PrefixLeakageError("Foreign bridge measurement")
        physical.add(result["physics_sha256"])
        child = Candidate(len(rows), keys, result)
        trace.append(dict(kind=kind, parents=parents, recipe=keys, physics_sha256=result["physics_sha256"]))
        rows.append(child)
        return child

    for seed in STARTS:
        if propose(seed, "fixed_start") is None:
            if not seed:
                raise ValueError("Uncompilable initial design")
            if not any(propose(x, "geometry_fallback") for x in _fallbacks()):
                raise ValueError("No distinct start")
    transfer, recs = None, ()
    fp = to_bridge_fingerprint(case.spec, case.envelope)
    if arm == ARMS[1]:
        rng = random.Random(f"{ORDER_SEED}|{case.spec.name}|NSGA_II")
        pop = rows.copy()
        for _ in range(TRIAL_SIZE - len(rows)):
            for _attempt in range(60):
                keys, parents = _offspring(pop, rng)
                child = propose(keys, "crossover_mutation", parents)
                if child:
                    pop = _survive([*pop, child])
                    trace[-1]["survivors"] = [p.index for p in pop]
                    break
            else:
                raise ValueError("Exhausted distinct legal offspring")
    else:
        for turn in range(TRIAL_SIZE - len(rows)):
            if graph is not None and len(rows) == TRIAL_SIZE - 1:
                recs = graph.retrieve(query_regime=fp, query_diagnosis=diagnosis(rows[0].row),
                                      top_k=max(1, len(graph.cards)), current_arrival_index=index,
                                      exclude_bridge_id=case.spec.name, strict_prefix=True)
                for rec in recs:
                    try:
                        child = propose(Grammar.lower(case.spec, rec.operator_sequence), "prefix_transfer", (0,))
                    except PhysicalBudgetExhausted:
                        # Stop retrieval. The same local sixth proposal was
                        # already measured in the corresponding rule stream.
                        trace[0]["capacity_refusal"] = rec.skill_id
                        break
                    if child:
                        # Score this trial even if the transferred design loses to the incumbent.
                        transfer = (rec, child)
                        break
                if transfer:
                    continue
            parent = min(rows, key=Candidate.rank)
            for move in _rule_moves(parent, turn):
                child = propose(combine(parent.recipe, move), "mse_repair", (parent.index,))
                if child:
                    trace[-1]["dominant_mse"] = diagnosis(parent.row).dominant_mse_subsystem
                    break
            else:
                raise ValueError("Exhausted distinct repairs")
    if len(rows) != TRIAL_SIZE:
        raise ValueError("Unmatched trial size")
    return rows, trace, fp, recs, transfer


def _update_graph(graph, fp, rows, index, transfer, base):
    """Update the breaker after completion and promote only measured improvements."""
    initial = rows[0].row
    before = diagnosis(initial)
    update = {}
    if transfer:
        rec, child = transfer
        outcome = graph.record_transfer_outcome(
            skill_id=rec.skill_id, target_bridge_id=fp.bridge_id, arrival_index=index,
            target_regime=fp, before_diagnosis=before, after_diagnosis=diagnosis(child.row))
        update.update(applied=rec.to_dict(), outcome=outcome)
    # Fixed starts cannot be useful recommendations, since every target already has them.
    best = min(rows[len(STARTS):], key=Candidate.rank)
    final = best.row
    if not (final["zero_clash"] and final["loaded_clearance"] and final["flags"]["interface_lock"]):
        return update
    mass_improved = initial["verified"] and final["verified"] and final["mass_kg"] < initial["mass_kg"]
    metric = "mass_kg" if mass_improved else "violation"
    if initial[metric] - final[metric] <= 1e-9:
        return update
    card = graph.ingest_completed_bridge(
        fp.bridge_id, index, regime_fingerprint=fp, failure_diagnosis=before,
        operator_sequence=Grammar.encode_recipe(base, best.recipe),
        expected_delta_vector={k: final[k] - initial[k] for k in
                               ("acc_z", "acc_y", "lambda_cr", "mass_kg", "violation")},
        verified_zero_clash=True, source_physics_sha256=final["physics_sha256"],
        before_violation=initial[metric], after_violation=final[metric],
        mechanism_signature=dict(promotion_metric=metric, failure_regime=before.failure_regime,
                                 source_pass=final["verified"], dominant_mse=before.dominant_mse_subsystem))
    update["promoted"] = card.to_dict()
    return update


def campaign(spec, cohort, oracle):
    """Run or replay all 9 streams with a fresh graph and breaker for each order."""
    cases = {c.spec.name: c for c in cohort}
    if set(cases) != set(IDS) or len(cohort) != len(IDS):
        raise ValueError("Incomplete cohort")
    scheduler = causal.PrefixStreamScheduler(spec.arrival_orders, allowed_arms=ARMS)
    records, logs = [], []
    for order in spec.arrival_orders:
        for arm in ARMS:
            graph = (causal.CausalSkillGraph(breaker=causal.NegativeTransferBreaker())
                     if arm == ARMS[2] else None)
            while (target := scheduler.next_bridge(arm, order)) is not None:
                index, name = target
                observed = scheduler.completed_records(arm, order)
                prefix = scheduler.allowed_prefix(arm, order, index)
                digest = scheduler.assert_prefix_isolation(
                    arm_id=arm, order_id=order, target_bridge_id=name, arrival_index=index,
                    observed_records=observed)
                if graph is not None and any(c.source_bridge_id not in prefix
                                             or prefix[c.arrival_index] != c.source_bridge_id
                                             for c in graph.cards):
                    raise causal.PrefixLeakageError("Card source does not belong to this prefix")
                trial_id = f"{arm}/{order}/{name}"
                case = cases[name]
                rows, trace, fp, recs, transfer = _trial(
                    case, arm, index, graph, lambda keys: oracle.request(case, keys, trial_id))
                chosen = min(rows, key=Candidate.rank)
                r = chosen.row
                record = causal.TrialOutcomeRecord(
                    trial_id=trial_id, bridge_id=name, order_id=order, arrival_index=index,
                    arm_id=arm, backbone_id="default", seed=0, observed_prefix_bridge_ids=prefix,
                    prefix_digest_sha256=digest, solved=r["verified"], primary_metric=float(r["verified"]),
                    metrics={k: r[k] for k in ("mass_kg", "margin_1pct", "violation", "lambda_cr")},
                    budget_used=len(rows), verified_zero_clash=r["zero_clash"])
                scheduler.record_completion(record)
                records.append(record)
                update = (_update_graph(graph, fp, rows, index, transfer, case.spec)
                          if graph is not None else {})
                logs.append(dict(trial=record.to_dict(), candidates=trace, selected=chosen.index,
                                 recommendations=[c.skill_id for c in recs], memory=update,
                                 engineering_release=False))
    audit = scheduler.audit_schedule_integrity()
    if audit["n_streams"] != 9 or audit["n_records"] != 216:
        raise ValueError("Incomplete streams")
    return records, causal.canonical_normalize(logs), audit
