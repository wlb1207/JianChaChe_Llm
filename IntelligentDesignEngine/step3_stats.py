"""Small, deterministic statistics for Step 3, with explicit analysis units."""
from __future__ import annotations

import math
from fractions import Fraction
from itertools import product
from statistics import NormalDist, mean, stdev, median

Z95 = NormalDist().inv_cdf(.975)
ARMS = ("B0", "B1", "B2", "B3", "Warm")
LEVELS = ("L1", "L2", "L3", "L4")
# All six are scored without an LLM judge. Direct refers to the rule output for B0.
SIX = ("schema", "geometry", "direct1", "direct3", "system1", "system3")
COGNITIVE = ("exact_parse", "raw_routing", "routing", "probe", "detected", "iis", "negotiated")


def mean_std(xs):
    xs = list(xs)
    if not xs or not all(map(math.isfinite, xs)):
        raise ValueError("expected a nonempty finite sample")
    return {"mean": float(mean(xs)), "sd": stdev(xs) if len(xs) > 1 else 0., "n": len(xs)}


def wilson(k, n):
    if type(n) is not int or type(k) is not int or not 0 <= k <= n or n < 1:
        raise ValueError("invalid binomial counts")
    z = Z95
    p = k/n
    center = (p + z*z/(2*n))/(1 + z*z/n)
    offset = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))/(1 + z*z/n)
    return [center-offset if k else 0., center+offset if k < n else 1.]


def _counts(*args):
    if any(type(x) is not int or x < 0 for x in args):
        raise ValueError("expected nonnegative integer counts")


def fisher_exact(a, b, c, d):
    """Two-sided conditional hypergeometric test. Compare integer weights exactly."""
    _counts(a, b, c, d)
    row, yes, no = a+b, a+c, b+d
    def weight(k):
        return math.comb(yes, k)*math.comb(no, row-k)
    observed = weight(a)
    mass = sum(w for i in range(max(0, row-no), min(row, yes)+1)
               if (w := weight(i)) <= observed)
    return Fraction(mass, math.comb(yes+no, row))


def mcnemar_exact(left_only, right_only):
    _counts(left_only, right_only)
    n = left_only+right_only
    tail = sum(math.comb(n, i) for i in range(min(left_only, right_only)+1))
    return min(Fraction(1), Fraction(2*tail, 2**n))


def rate(k, n):
    return dict(k=k, n=n, p=k/n, ci95=wilson(k, n))


def summarise_rate(rows, metric):
    selected = [row for row in rows if row.get(metric) is not None]
    if not selected:
        return None
    by_repeat = [mean(int(row[metric]) for row in selected if row["repeat"] == r) for r in (1, 2, 3)]
    return dict(rate(sum(int(row[metric]) for row in selected), len(selected)),
                by_repeat=by_repeat, repeat_stats=mean_std(by_repeat))


def _indexed(rows, metric):
    result = {}
    for row in rows:
        if row.get(metric) is None:
            continue
        key = row["case"], row["repeat"]
        if key in result or not isinstance(row[metric], bool):
            raise ValueError("duplicate or non-Boolean outcome")
        result[key] = row[metric]
    return result


def _tests(left, right):
    if not left or left.keys() != right.keys():
        raise ValueError("unmatched pairs")
    n = len(left)
    a, b = sum(left.values()), sum(right.values())
    x = sum(v and not right[k] for k, v in left.items())
    y = sum(v and not left[k] for k, v in right.items())
    f = fisher_exact(a, n-a, b, n-b)
    m = mcnemar_exact(x, y)
    return dict(n=n, left=a, right=b, left_only=x, right_only=y, both=a-x, neither=n-a-y,
                fisher=float(f), mcnemar=float(m), fisher_fraction=str(f), mcnemar_fraction=str(m))


def compare(left_rows, right_rows, metric):
    left, right = _indexed(left_rows, metric), _indexed(right_rows, metric)
    if not left and not right:
        return None
    data = _tests(left, right)

    def majority(values):
        return {c: sum(values[c, r] for r in (1, 2, 3)) >= 2 for c, _ in values}

    # A second analysis collapses each task's three correlated observations.
    data["task_majority"] = _tests(majority(left), majority(right))
    delta = [sum(int(left[c, r])-int(right[c, r]) for r in (1, 2, 3)) for c in sorted({k[0] for k in left})]
    mass = sum(abs(sum(s*x for s, x in zip(sign, delta))) >= abs(sum(delta))
               for sign in product((-1, 1), repeat=len(delta)))
    data["task_block_signflip_p"] = mass / (2**len(delta))
    return data


def _performance(rows):
    selected = [r for r in rows if r["system3"] is not None]
    if not selected:
        return {}
    result = {}
    for key in ("rounds", "evaluations", "design_calls", "design_latency_ms", "wire_attempts",
                "total_calls", "total_latency_ms", "system1", "direct1", "system3", "direct3"):
        by_repeat = [mean(float(row[key]) for row in selected if row["repeat"] == rep)
                     for rep in (1, 2, 3)]
        result[key] = dict(mean_std(by_repeat), by_repeat=by_repeat)
    result["convergence_rounds_if_passed"] = (
        mean_std(row["rounds"] for row in selected if row["system3"])
        if any(row["system3"] for row in selected) else None)
    return result


def _sensitivity(by_arm):
    # Restrict the scalar and diagnostic arms to an equal model budget before
    # any local search. This is a descriptive secondary analysis on saved proposals.
    def budget(arm, maximum):
        return [dict(case=r["case"], repeat=r["repeat"],
                     success=any(x["passed"] for x in r["direct"][:maximum]))
                for r in by_arm[arm] if r["system3"] is not None]

    limited = {str(k): compare(budget("B3", k), budget("B2", k), "success") for k in (1, 2)}
    # The first position is an independent empty-bank control in both sequences.
    # Exclude that position, irrespective of what happened at later positions.
    later = {k: [r for r in by_arm[k] if r["case"] != "L1_01" and r["system3"] is not None]
             for k in ("Warm", "B3")}
    transfer = {k: compare(later["Warm"], later["B3"], k) for k in SIX}
    return dict(b3_vs_b2_model_budget=limited, warm_vs_cold_positions_2_to_6=transfer)


def stats(rows):
    by_arm = {name: [r for r in rows if r["arm"] == name] for name in ARMS}
    results = {}
    metrics = (*SIX, *COGNITIVE, "graded1", "graded3", "lock1", "lock3", "lock_direct3")
    for arm, observations in by_arm.items():
        fields = [v for row in observations for v in (row.get("fields") or {}).values()]
        results[arm] = dict(
            rates={key: summarise_rate(observations, key) for key in metrics},
            fields=rate(sum(fields), len(fields)) if fields else None,
            field_detail={key: rate(sum(row["fields"][key] for row in observations), len(observations))
                          for key in (observations[0].get("fields") or {})},
            by_level={level: {key: summarise_rate([r for r in observations if r["level"] == level], key)
                              for key in (*SIX, "graded1", "graded3", "exact_parse", "negotiated", "routing")}
                      for level in (*LEVELS, "PROBE") if any(r["level"] == level for r in observations)},
            performance=_performance(observations),
            by_task={c: _performance([r for r in observations if r["case"] == c])
                     for c in sorted({r["case"] for r in observations if r["system3"] is not None})})
    pairs = {}
    for left, right in (("B3", "B0"), ("B3", "B1"), ("B3", "B2"), ("Warm", "B3")):
        a, b = by_arm[left], by_arm[right]
        if left == "Warm":
            b = [r for r in b if r["system3"] is not None]
        compare_keys = SIX if left == "Warm" else (*SIX, *COGNITIVE, "graded1", "graded3")
        # B0 has no natural language extractor. Do not code a missing model
        # judgment as an incorrect model response or compute a p-value for it.
        pairs[left+"_vs_"+right] = {
            key: None if right == "B0" and key in ("exact_parse", "raw_routing") else compare(a, b, key)
            for key in compare_keys}
        pairs[left+"_vs_"+right]["by_level"] = {
            level: {key: compare([r for r in a if r["level"] == level],
                                 [r for r in b if r["level"] == level], key)
                    for key in ((*SIX, "graded1", "graded3") if left != "Warm" else SIX)}
            for level in LEVELS if any(r["level"] == level for r in a)}
    cold, warm = (results[k]["performance"] for k in ("B3", "Warm"))
    change = {}
    for metric in ("rounds", "evaluations", "design_calls", "design_latency_ms", "wire_attempts",
                   "total_calls", "total_latency_ms"):
        x, y = cold[metric], warm[metric]
        by_rep = [1-b/a for a, b in zip(x["by_repeat"], y["by_repeat"], strict=True)]
        change[metric] = dict(mean_std(by_rep), by_repeat=by_rep, aggregate=1-y["mean"]/x["mean"])
    indexed = {k: {(r["case"], r["repeat"]): r for r in by_arm[k] if r.get("system3") is not None}
               for k in ("B3", "Warm")}
    clean = [(x, indexed["Warm"][key]) for key, x in indexed["B3"].items()
             if x["wire_attempts"] == x["design_calls"]
             and indexed["Warm"][key]["wire_attempts"] == indexed["Warm"][key]["design_calls"]]
    timing = dict(n=len(clean), excluded=len(indexed["B3"])-len(clean))
    if clean:
        a_ms, b_ms = (math.fsum(pair[i]["design_latency_ms"] for pair in clean) for i in (0, 1))
        timing.update(cold_ms=a_ms/len(clean), warm_ms=b_ms/len(clean), reduction=1-b_ms/a_ms)
    return dict(arms=results, paired=pairs, relative_reduction=change, endpoints=list(SIX),
                retry_free_pairs=timing, sensitivity=_sensitivity(by_arm))


def telemetry(rows):
    """Latency is wall time for the logical request, including transient retries."""
    times = sorted(r["latency_ms"] for r in rows)
    retries = sum(len(r["previous_errors"]) for r in rows)
    groups = {}
    for r in rows:
        groups.setdefault(r["request_sha256"], set()).add(r["raw_sha256"])
    reported = [r["usage"] for r in rows if r["usage"]]
    tokens = {k: sum(u[k] for u in reported) for k in ("prompt_tokens", "completion_tokens", "total_tokens")
              if reported and all(type(u.get(k)) is int for u in reported)}
    clean = [r["latency_ms"] for r in rows if not r["previous_errors"]]
    return dict(completed=len(times), attempts=len(times)+retries, retries=retries,
                unique_requests=len(groups), varying_requests=sum(len(v) > 1 for v in groups.values()),
                unique_responses=len({r["raw_sha256"] for r in rows}), token_totals=tokens,
                mean_no_retry_ms=mean(clean) if clean else None, completed_no_retry=len(clean),
                retry_codes={s: sum(r["previous_errors"].count(s) for r in rows)
                             for s in sorted({s for r in rows for s in r["previous_errors"]})},
                mean_ms=mean(times), sd_ms=stdev(times) if len(times) > 1 else 0.,
                p50_ms=median(times), p95_ms=times[math.ceil(.95*len(times))-1],
                min_ms=times[0], max_ms=times[-1], sum_ms=math.fsum(times),
                with_usage=sum(bool(r["usage"]) for r in rows))

