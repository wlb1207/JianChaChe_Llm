"""Bridge-level inference and transparent resource summaries."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from math import isfinite
from statistics import mean

from .. import l4_causal as causal
from .blind24_generator import ARMS, IDS, KINDS, ORDER_SEED, TRIAL_SIZE, VERSION
from .evaluation_book import require


def exact_sign_flip(deltas):
    """Count all 2**N assignments without a 2**N-by-N floating point matrix.

    Scale binary64 observations to exact integers, split into halves and count
    both tails by binary search. Include ties with the stock 1e-12 mean tolerance.
    Zero differences retain both signs and never inflate the effective sample.
    """
    if not 0 < len(deltas) <= 24 or not all(isfinite(v) for v in deltas):
        raise ValueError("Expected one to 24 finite bridge deltas")
    parts = [float(x).as_integer_ratio() for x in deltas]
    unit = max(d for _, d in parts)
    x = [n * (unit // d) for n, d in parts]
    n = len(x)
    target = abs(sum(x)) - (n * unit // 10**12)
    def sums(half):
        terms = [0]
        for a in half:
            terms = [y - a for y in terms] + [y + a for y in terms]
        return terms
    total = 1 << n
    count = total
    if target > 0:
        low = sums(x[:n // 2])
        high = sorted(sums(x[n // 2:]))
        count = sum(bisect_right(high, -target - a) + len(high) - bisect_left(high, target - a)
                    for a in low)
    return dict(extreme_count=count, n_permutations=total, p_value=count / total,
                method="exact_sign_flip", engineering_release=False)


def analyze(spec, records):
    expected = {(arm, order, site) for arm in ARMS for order in spec.arrival_orders for site in IDS}
    if len(records) != len(expected) or {(t.arm_id, t.order_id, t.bridge_id) for t in records} != expected:
        raise causal.PseudoreplicationError("Every deterministic arm x order x bridge must occur once")
    hyps = [h for h in spec.hypothesis_family if h["arm_a"] in ARMS and h["arm_b"] in ARMS]
    stock = causal.analyze_bridge_clustered_contrasts(
        records, hyps, alpha_fwer=spec.alpha_fwer, holm_scope="all",
        n_mc_permutations=25000, n_bootstrap=20000, rng_seed=ORDER_SEED, protocol_version=VERSION)
    require(stock.pseudoreplication_guard_verified and stock.n_independent_bridges == len(IDS)
            and stock.n_orders_observed == 3 and len(stock.contrasts) == 6, "Cluster inventory")
    exact = []
    for c in stock.contrasts:
        require(c.n_independent_bridges == 24 and c.n_raw_trial_pairs == 72
                and c.bridge_ids == IDS, "Incomplete matched bridge set")
        # Independently reduce the three readings before testing either endpoint.
        values = defaultdict(list)
        for t in records:
            values[t.bridge_id, t.arm_id].append(t.metrics[c.metric])
        for bid, delta in zip(c.bridge_ids, c.bridge_deltas, strict=True):
            check = mean(values[bid, c.arm_a]) - mean(values[bid, c.arm_b])
            require(abs(delta - check) < 1e-8, "Incorrect within-bridge reduction")
        p = exact_sign_flip(c.bridge_deltas)
        row = c.to_dict()
        row.update(permutation_method=p["method"], n_permutations=p["n_permutations"],
                   p_value_raw=p["p_value"], extreme_count=p["extreme_count"])
        exact.append(row)
    for item, adjusted in zip(exact, causal.holm_bonferroni([r["p_value_raw"] for r in exact]), strict=True):
        item.update(p_value_holm=adjusted, significant_holm=adjusted <= spec.alpha_fwer)
    return dict(n_independent_bridges=24, n_orders=3, n_records=len(records),
                pseudoreplication_guard_verified=True, bootstrap_resamples=20000,
                alpha_fwer=spec.alpha_fwer, holm_scope="six deterministic tests jointly",
                contrasts=exact, library_monte_carlo_audit=stock.to_dict(), engineering_release=False)


def coverage(cohort):
    rows = []
    for kind in KINDS:
        sites = [c for c in cohort if c.envelope.section_kind == kind]
        spans = [c.envelope.span_m for c in sites]
        counts = Counter(c.envelope.rails for c in sites)
        require(counts == {2: 2, 3: 2, 4: 2}, "Unbalanced section or rail strata")
        rows.append(dict(section_kind=kind, n=len(sites), rails_2=counts[2], rails_3=counts[3],
                         rails_4=counts[4], min_m=min(spans), max_m=max(spans),
                         custom_underside=sum(kind == "polyline" and any(
                             min(y for _, y in poly) < c.spec.bridge.height
                             for poly in c.envelope.obstacles) for c in sites)))
    require(sum(r["custom_underside"] for r in rows) == 6, "Missing underside obstacles")
    return rows


def summarize(logs, book):
    """Charge each physically identical solve once. Compare measured cold workloads separately."""
    records, summary = [], {}
    billed = set()
    for log in logs:
        t = log["trial"]
        ids = [a["physics_sha256"] for a in log["candidates"]]
        require(len(set(ids)) == TRIAL_SIZE, "Duplicated candidate in trial")
        rows = [book.responses[key] for key in ids]
        r = rows[log["selected"]]
        calls = [book.responses[key] for key in ids if key not in billed]
        interrupted = int(bool(book.lost) and t["trial_id"] == book.lost["first_request"])
        billed.update(ids)
        first = next((i + 1 for i, value in enumerate(rows) if value["verified"]), None)
        require(t["solved"] == (first is not None) == r["verified"], "Lost feasible solution")
        records.append(dict(
            arm_id=t["arm_id"], order_id=t["order_id"], bridge_id=t["bridge_id"],
            arrival_index=t["arrival_index"], passed=r["verified"], mass_kg=r["mass_kg"],
            trial_evals=len(rows), new_fea=len(calls) + interrupted, lost_readings=interrupted,
            first_pass_eval=first,
            cold_measured_s=sum(x["measurement_seconds"] for x in rows),
            new_fea_s=sum(x["measurement_seconds"] for x in calls),
            selected_index=log["selected"], failures="|".join(r["failures"]),
            **{k: r[k] for k in ("stress_mpa", "peak_util", "live_arm_ratio", "live_bay_ratio",
                                  "acc_z", "acc_y", "acc_z_1pct", "acc_y_1pct", "margin_1pct",
                                  "lambda_cr", "rail_kn", "seat_kn", "wheel_kn", "wheel_limit_kn",
                                  "k_nom", "k_105", "k_park", "structure_min_mm", "truck_min_mm",
                                  "clearance_mode", "loaded_clearance", "zero_clash", "dfm_ok",
                                  "states", "physics_sha256")},
            prefix_digest_sha256=t["prefix_digest_sha256"],
            source_bridge=log["memory"].get("applied", {}).get("source_bridge_id", ""),
            engineering_release=False))
    require(billed == set(book.responses), "Unreported solve")
    for arm in ARMS:
        group = [r for r in records if r["arm_id"] == arm]
        passed = [r for r in group if r["passed"]]
        counts = Counter(r["bridge_id"] for r in passed)
        summary[arm] = dict(
            passed=len(passed), cells=len(group), pass_rate=len(passed) / len(group),
            all_three_pass=sum(n == 3 for n in counts.values()), any_pass=len(counts),
            by_order=dict(Counter(r["order_id"] for r in passed)),
            mean_mass_kg=mean(r["mass_kg"] for r in group),
            pass_only_mass_kg=mean(r["mass_kg"] for r in passed) if passed else None,
            trial_evals=TRIAL_SIZE, new_fea=sum(r["new_fea"] for r in group),
            new_fea_s=sum(r["new_fea_s"] for r in group),
            mean_cold_measured_s=mean(r["cold_measured_s"] for r in group),
            mean_margin_1pct=mean(r["margin_1pct"] for r in group),
            min_margin_1pct=min(r["margin_1pct"] for r in group),
            strict_and_low_pass=sum(r["margin_1pct"] >= 0 for r in passed),
            gate_failures=dict(Counter(k for r in group for k in r["failures"].split("|") if k)),
            engineering_release=False)
    transfers = [log for log in logs if "outcome" in log["memory"]]
    outcomes = [x["memory"]["outcome"] for x in transfers]
    memory = dict(retrievals=sum(bool(x["recommendations"]) for x in logs),
                  promotions=sum("promoted" in x["memory"] for x in logs),
                  applied=len(transfers),
                  improved=sum(r["violation_delta"] < -1e-9 for r in outcomes),
                  unchanged=sum(abs(r["violation_delta"]) <= 1e-9 for r in outcomes),
                  worsened=sum(r["violation_delta"] > 1e-9 for r in outcomes),
                  negative_transfer_events=sum(r["is_negative_transfer"] for r in outcomes),
                  induced_clashes=sum(r["induced_clash"] for r in outcomes),
                  selected_transfers=sum(log["selected"] == TRIAL_SIZE - 1 for log in transfers),
                  engineering_release=False)
    return records, summary, memory
