"""A bridge is the unit of inference. The primary family has exactly three tests."""
from __future__ import annotations

from itertools import product
from statistics import mean

from ...l4_causal import PseudoreplicationError, holm_bonferroni, paired_bootstrap_ci
from ..analysis import exact_sign_flip
from ..v42.statistics import avg, mcnemar, rate, signed_rank, wilson
from . import ARMS, EVAL_BUDGET, SEED, TEST_IDS

RESAMPLES = 20_000
ALPHA = .05
PRIMARY = (
    ("H1", "SingleShot_LLM", "feasible", "mcnemar"),
    ("H2", "M_None", "capped_evals_to_feasible", "wilcoxon"),
    ("H3", "M_Shuffled", "capped_evals_to_feasible", "wilcoxon"),
)
EXPLORATORY = ("Strong_Rule", "NSGA_II")
METRICS = ("feasible", "capped_evals_to_feasible", "violation_reduction",
           "selected_mass_kg", "feasible_mass_kg")


def registration():
    objectives = {"H1": "closed_loop_feedback", "H2": "causal_memory_and_screening",
                  "H3": "causal_pairing_vs_shuffled_placebo"}
    return dict(
        primary_hypotheses=[dict(hypothesis=h, objective=objectives[h], arm_a="M_Causal", arm_b=b,
                                 endpoint=m, test=t)
                            for h, b, m, t in PRIMARY],
        exploratory_controls=list(EXPLORATORY), paired_metrics=list(METRICS),
        adjustment="Holm-Bonferroni", holm_family_size=len(PRIMARY), family_alpha=ALPHA,
        holm_first_threshold=ALPHA / len(PRIMARY), min_exact_two_sided_p=2 / 2**len(TEST_IDS),
        two_sided=True, unit="bridge", n=len(TEST_IDS), failure_score=EVAL_BUDGET + 1,
        bootstrap_seed=SEED, bootstrap_samples=RESAMPLES, bootstrap_method="paired_percentile_mean",
        selected_mass_pairs="both_directly_evaluated", feasible_mass_pairs="both_feasible",
        engineering_release=False)


def summarize(trials):
    summary = {}
    for arm in ARMS:
        rows = [t for t in trials if t["arm"] == arm]
        n = len(rows)
        successes = sum(t["feasible"] for t in rows)
        proposals = sum(t["proposals"] for t in rows)
        direct = sum(t["direct_proposals"] for t in rows)
        invalid = sum(t["invalid_actions"] for t in rows)
        if invalid + direct != proposals:
            raise ValueError("Inconsistent proposal accounting")
        screened = [s["screen"] for t in rows for s in t["trace"] if s.get("screen")]
        summary[arm] = dict(
            n=n, feasible=successes, pass_rate=rate(successes, n), wilson_95=wilson(successes, n),
            evaluations=sum(t["evaluated_designs"] for t in rows), slots=sum(t["slots_used"] for t in rows),
            mean_capped_evals_to_feasible=avg([t["capped_evals_to_feasible"] for t in rows]),
            mean_violation_reduction=avg([t["violation_reduction"] for t in rows]),
            mean_selected_mass_kg=avg([t["selected_mass_kg"] for t in rows if t["selected_mass_kg"] is not None]),
            mean_feasible_mass_kg=avg([t["feasible_mass_kg"] for t in rows if t["feasible"]]),
            proposals=proposals, direct_proposals=direct, direct_proposal_rate=rate(direct, proposals),
            invalid_actions=invalid, invalid_action_rate=rate(invalid, proposals),
            screened=len(screened), abstentions=sum(s["action"] == "ABSTAIN_OOD" for s in screened),
            engineering_release=False)
    return summary


def paired_metric(pairs, metric):
    deltas = {bid: a[metric] - b[metric] for bid, a, b in pairs
              if a[metric] is not None and b[metric] is not None}
    x = list(deltas.values())
    item = dict(n_pairs=len(x), n_nonzero=sum(v != 0 for v in x), bridge_ids=list(deltas),
                paired_deltas=x, delta=mean(x) if x else None,
                bootstrap_95=None, sign_flip=None, wilcoxon=None)
    if x:
        item.update(bootstrap_95=list(paired_bootstrap_ci(x, n_bootstrap=RESAMPLES, rng_seed=SEED)),
                    sign_flip=exact_sign_flip(x)["p_value"], wilcoxon=signed_rank(x))
    return item


def contrasts(trials):
    cells = {(t["arm"], t["case_id"]): t for t in trials}
    expected = set(product(ARMS, TEST_IDS))
    if len(cells) != len(trials) or not set(cells) <= expected:
        raise PseudoreplicationError("Unknown or duplicate bridge/arm pair")
    if set(cells) != expected:
        return []
    if any(t["eval_budget"] != EVAL_BUDGET for t in trials):
        raise ValueError("Unequal evaluation caps")
    results = []
    for control in (*[h[1] for h in PRIMARY], *EXPLORATORY):
        pairs = [(bid, cells["M_Causal", bid], cells[control, bid]) for bid in TEST_IDS]
        mc = mcnemar([(a["feasible"], b["feasible"]) for _, a, b in pairs])
        metrics = {key: paired_metric(pairs, key) for key in METRICS}
        results.append(dict(arm_a="M_Causal", arm_b=control, n_pairs=len(pairs), metrics=metrics,
                            mcnemar=mc, primary=None, engineering_release=False))
    # No selection of the smallest p among outcomes, methods, or controls.
    family = []
    for row, (name, control, metric, method) in zip(results[:len(PRIMARY)], PRIMARY, strict=True):
        if row["arm_b"] != control:
            raise ValueError("Changed control order")
        p = row["mcnemar"]["p_value"] if method == "mcnemar" else row["metrics"][metric][method]
        effective = row["metrics"][metric]["n_nonzero"]
        row["primary"] = dict(hypothesis=name, endpoint=metric, test=method, p_value=p,
                              effective_pairs=effective, min_exact_two_sided_p=min(1., 2 / 2**effective))
        family.append(p)
    for row, adjusted in zip(results[:len(PRIMARY)], holm_bonferroni(family), strict=True):
        row["primary"].update(holm_p=adjusted, reject=adjusted <= ALPHA)
    return results
