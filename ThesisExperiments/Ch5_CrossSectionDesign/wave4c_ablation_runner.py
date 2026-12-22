"""Wave 4C-2 offline ablations. Computation and figure rendering never publish files."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path

import clean_pigp_v3 as gp
from wave4a_ablation_runner import _custom_material_card, _custom_sample
from wave4a_stats import fisher_exact_two_sided, rate_record
from wave4c_kb_benchmark import (LAB, LABELS, ROOT, STORE_IDS, lf_bytes, paired_tests,
                                 quarantine_tags, require, run_a2, sha256)

BASELINE = LAB / "clean_pigp_v3_dataset.csv"
EXPANDED = LAB / "wave4c_clean_dataset.csv"
QA_DIR = Path(r"E:\ANSYS_APDL_Workspace\runs\wave4_4c_fig_qa")
FIG_NAMES = ("fig_wave4_4c_a2_kb_attribution", "fig_wave4_4c_a3_pigp_upgrade")
POOLS = ("baseline_42", "wave4c_56")
FOCUS = ("mass_kg", "lc2_global_uymin_mm", "combo_b_peak_mpa")
STRATA = {"material": ("6061-T6", "Q460C", "Q355B"),
          "brace_topology": ("K_BRACE", "X_BRACE", "FRXFR", "standard")}
SLICES = {"LOCO": "leave_one_configuration", "LOMO": "leave_one_material", "LOTO": "leave_one_topology"}
OOD = "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY"
# Explicit feature projection: no responses, audit errors, file paths or IDs can
# reach the candidate predictor. Preserve the sealed evaluator's CSV strings.
INPUTS = ("n1 n2 n2_left n2_right inner_delta_mm arm_delta_mm upper_b upper_h upper_t "
          "lower_b lower_h lower_t web_t col70_t tower_t t_plate_mid t_plate_inc t_plate_kick "
          "plate_mat_ratio material live_total_n wind_q_pa measured_web_override arm_angle_deg "
          "brace_topology half_bay_left half_bay_right portal7_offset_mm").split()


def read_pools() -> tuple[list[dict], list[dict]]:
    pools = []
    tags = quarantine_tags(ROOT)
    for path, count in ((BASELINE, 42), (EXPANDED, 56)):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        require(len(rows) == len({r["case_id"] for r in rows}) == count, "Unexpected case counts")
        gp.validate_clean_rows(rows)
        for r in rows:
            receipt = json.loads(r["archive_receipt"])
            require(r["classification"] == "CLEAN_0A_3A" and r["archive_status"] == "ARCHIVED"
                    and receipt["case_pending"] == receipt["case_unconfirmed"] == 0
                    and r["case_id"].casefold() not in tags and re.fullmatch("[a-fA-F0-9]{64}", r["rst_sha256"])
                    and r["engineering_release"] == r["cad_verified_domain"] == "False",
                    "Unverified training row: " + r["case_id"])
            require(all(math.isfinite(float(r[t])) for t in gp.TARGETS), "Invalid response")
        pools.append(rows)
    old, new = pools
    require(list(new[0]) == [*old[0], "wave_batch"] and
            new[:len(old)] == [dict(r, wave_batch="CLEAN_0A_3A") for r in old],
            "The 42-row historical prefix drifted")
    require(all(r["source_convention_version"] == "0A-4C" and r["wave_batch"] == "CLEAN_4C"
                for r in new[len(old):]), "Invalid expansion label")
    require(sha256(lf_bytes(EXPANDED)) == "1e6ca5c5f4203120ec4f38301312fa59f7bf8c619cb5b0b089472fc7e9b6e8c8",
            "The audited Wave 4C-1 pool changed")
    return old, new


def features_only(row: dict) -> dict:
    return {k: row[k] for k in INPUTS}


def predict_fold(training: list[dict], candidates: list[dict]) -> list[dict]:
    """Only the training partition can set scales, neighbors and residuals."""
    for field in ("case_id", "structure_fingerprint"):
        require({r[field] for r in training}.isdisjoint(r[field] for r in candidates),
                "Fold leakage: " + field)
    model = gp.CleanPiGpModel.fit(training)
    predictions = []
    for row in candidates:
        gate = model.gate(features_only(row))
        points = gate["prediction"]["responses"]
        worst = max(max(0.0, points[t]["ucb95"] / limit - 1.0) for t, limit in gp.CONSTRAINTS.items())
        predictions.append(dict(case_id=row["case_id"], gate_status=gate["status"],
                                allow_surrogate_decision=gate["allow_surrogate_decision"],
                                predicted_mass_kg=points["mass_kg"]["mean"],
                                proxy_ucb_feasible=worst == 0.0, max_exceedance_ratio=worst,
                                responses={t: {k: p[k] for k in ("mean", "lower95", "upper95", "ucb95")}
                                           for t, p in points.items()}))
    return predictions


def proxy_order(predictions: list[dict], *, violation_first: bool = False) -> list[str]:
    def key(row):
        mass, excess = row["predicted_mass_kg"], row["max_exceedance_ratio"]
        primary, secondary = (excess, mass) if violation_first and excess else (mass, excess)
        return not row["proxy_ucb_feasible"], primary, secondary, row["case_id"]
    return [row["case_id"] for row in sorted(predictions, key=key)]


def search_fold(number, train, test, predictions):
    # Freeze both orderings BEFORE accessing the held-out response fields.
    ranked = proxy_order(predictions)
    sensitivity = proxy_order(predictions, violation_first=True)
    alphabetical = sorted(ranked)
    require(alphabetical == sorted(r["case_id"] for r in test), "Candidate identity drift")
    feasible = [r for r in test if all(gp._target_value(r, t) <= lim for t, lim in gp.CONSTRAINTS.items())]
    require(bool(feasible), "No true feasible candidate")
    best = min(feasible, key=lambda r: float(r["mass_kg"]))
    require(sum(float(r["mass_kg"]) == float(best["mass_kg"]) for r in feasible) == 1,
            "Random expectation requires a unique optimum")
    target = best["case_id"]
    return dict(fold=number, train_n=len(train), candidate_n=len(test), true_feasible_n=len(feasible),
                proxy_ucb_feasible_n=sum(p["proxy_ucb_feasible"] for p in predictions),
                lightest_feasible_case_id=target, lightest_mass_kg=float(best["mass_kg"]),
                proxy_order=ranked, alphabetical_order=alphabetical,
                proxy_calls=ranked.index(target)+1, alphabetical_calls=alphabetical.index(target)+1,
                random_expected_calls=(len(test)+1)/2, violation_first_calls=sensitivity.index(target)+1,
                training_ids=[r["case_id"] for r in train])


def search_summary(folds: list[dict]) -> dict:
    n = len(folds)
    sums = {k: sum(f[k] for f in folds) for k in
            ("proxy_calls", "alphabetical_calls", "random_expected_calls", "violation_first_calls")}
    for policy in ("proxy", "alphabetical"):
        for k in (1, 3):
            sums[f"{policy}_top{k}"] = rate_record(sum(f[policy + "_calls"] <= k for f in folds), n)
    for k in (1, 3):
        sums[f"random_top{k}_expected_rate"] = statistics.fmean(min(1, k/f["candidate_n"]) for f in folds)
    return dict(folds=folds, **sums, saving_vs_random=1 - sums["proxy_calls"]/sums["random_expected_calls"],
                saving_vs_alphabetical=1 - sums["proxy_calls"]/sums["alphabetical_calls"],
                violation_first_saving_vs_random=1 - sums["violation_first_calls"]/sums["random_expected_calls"],
                actual_solver_calls=0)


def _false_safe_rates(items: list[dict]) -> dict:
    gated = [r["three_state_false_safe"] for r in items]
    raw = [r["raw_mean_false_safe"] for r in items]
    return dict(three_state_ucb95=rate_record(sum(gated), len(items)),
                raw_mean_proxy=rate_record(sum(raw), len(items)),
                ucb95_only=rate_record(sum(r["ucb95"] <= r["limit"] and r["exceeded"] for r in items), len(items)),
                tests=paired_tests(gated, raw))


def false_safe(oof: list[dict]) -> dict:
    checks = []
    for r in oof:
        for target, limit in gp.CONSTRAINTS.items():
            actual = r["actual"][target]
            p = r["responses"][target]
            exceeded = actual > limit
            checks.append(dict(fold=r["fold"], case_id=r["case_id"], target=target,
                               actual=actual, limit=limit, mean=p["mean"], ucb95=p["ucb95"],
                               gate_status=r["gate_status"], exceeded=exceeded,
                               three_state_false_safe=exceeded and r["allow_surrogate_decision"]
                               and p["ucb95"] <= limit, raw_mean_false_safe=exceeded and p["mean"] <= limit))
    excess = [row for row in checks if row["exceeded"]]
    n = len(checks)
    threshold = next(k for k in range(1, n+1) if fisher_exact_two_sided(0, n, k, n-k) < 0.05)
    return dict(all_constraints=_false_safe_rates(checks), actual_exceedances=_false_safe_rates(excess),
                distinct_exceeded_cases=len({r["case_id"] for r in excess}), exceedance_records=excess,
                distinct_raw_false_safe_cases=len({r["case_id"] for r in excess if r["raw_mean_false_safe"]}),
                fisher_sensitivity=dict(N_per_arm=n, first_k_below_005=threshold,
                                        previous_p=fisher_exact_two_sided(0, n, threshold-1, n-threshold+1),
                                        threshold_p=fisher_exact_two_sided(0, n, threshold, n-threshold)))


def _mape(records, target) -> float:
    return 100 * statistics.fmean(abs(r["responses"][target]["mean"] - r["actual"][target])
                                  / r["actual"][target] for r in records)


def _strata(oof: list[dict]) -> dict:
    groups = {}
    for field, names in STRATA.items():
        groups[field] = {}
        for name in names:
            subset = [r for r in oof if r[field] == name]
            groups[field][name] = dict(n=len(subset), mape_pct={t: _mape(subset, t) for t in FOCUS})
        require(sum(r["n"] for r in groups[field].values()) == len(oof), "Stratum missing")
    return groups


def evaluate_pool(rows: list[dict], path: Path) -> dict:
    folds, oof = [], []
    partition = gp.stratified_folds(rows, n_splits=5)
    require(sorted(i for group in partition for i in group) == list(range(len(rows))), "Not a partition")
    for number, indices in enumerate(partition, 1):
        train = [r for i, r in enumerate(rows) if i not in indices]
        test = [rows[i] for i in indices]
        predictions = predict_fold(train, test)
        folds.append(search_fold(number, train, test, predictions))
        for row, prediction in zip(test, predictions, strict=True):
            oof.append(dict(**prediction, fold=number, material=row["material"], brace_topology=row["brace_topology"],
                            actual={t: gp._target_value(row, t) for t in gp.TARGETS}))
    # Compare the independent, label-free prediction path against the original evaluator.
    cv = gp.evaluate_cv(rows, n_splits=5)
    for t in gp.TARGETS:
        rmse = math.sqrt(statistics.fmean((r["actual"][t] - r["responses"][t]["mean"])**2 for r in oof))
        picp = 100 * statistics.fmean(r["responses"][t]["lower95"] <= r["actual"][t]
                                     <= r["responses"][t]["upper95"] for r in oof)
        for metric, result in (("rmse", rmse), ("picp95_pct", picp), ("mape_pct", _mape(oof, t))):
            require(math.isclose(cv[t][metric], result, rel_tol=1e-12), "CV mismatch: " + t + " " + metric)
    fs = false_safe(oof)
    require(cv["false_safe"]["count"] == fs["all_constraints"]["ucb95_only"]["k"], "UCB audit mismatch")
    return dict(dataset=path.relative_to(ROOT).as_posix(), n=len(rows), cv=cv, strata=_strata(oof),
                zero_shot=gp.evaluate_zero_shot(rows), false_safe=fs, search=search_summary(folds),
                gate_counts=dict(Counter(r["gate_status"] for r in oof)), out_of_fold=oof)


def ood_probes(rows: list[dict]) -> dict:
    model = gp.CleanPiGpModel.fit(rows)
    base = features_only(rows[0])
    probes = {
        "angle_45_deg": {"arm_angle_deg": 45.0},
        "custom_new_material": {"custom_material": True},
        "multi_zone_material": {"material_profile": {"truss": "Q355B", "plate": "5052-H32",
                                                      "portal": "Q355B", "guard": "Q355B"}},
        "span_8x8": {"n1": 8, "n2": 8},
        "upper_h_150": {"upper_h": 150.0},
        "live_total_30000_n": {"live_total_n": 30000.0},
    }
    records = []
    with _custom_material_card():
        for name, change in probes.items():
            sample = _custom_sample([base]) if name == "custom_new_material" else dict(base, **change)
            gate = model.gate(sample)
            records.append(dict(probe_id=name, changes=change, gate_status=gate["status"],
                                reason=gate.get("reason", "DOMAIN_OR_KERNEL_THRESHOLD"),
                                requires_direct_ansys=gate["requires_direct_ansys"],
                                rejected=gate["status"] == OOD and not gate["allow_surrogate_decision"]
                                and gate["requires_direct_ansys"], raw_mean_proxy_intercepted=False))
    gated = [r["rejected"] for r in records]
    raw = [r["raw_mean_proxy_intercepted"] for r in records]
    return dict(probes=records, training_n=len(rows), three_state_gate=rate_record(sum(gated), len(records)),
                raw_mean_proxy=rate_record(sum(raw), len(records)), tests=paired_tests(gated, raw))


def run_a3() -> dict:
    old, new = read_pools()
    # Only the static cohort identifiers and the builder's diagnostic CV are
    # relevant. Never carry a checkout path or a live WLB counter into 4C-2.
    batch_path = "docs/wave4c_1_ansys_batch.json"
    batch = json.loads((ROOT / batch_path).read_bytes())
    require((batch["historical_rows"], batch["new_archived_rows"], batch["total_rows"]) ==
            (len(old), len(new)-len(old), len(new)), "4C-1 batch counts changed")
    require(batch["dataset_sha256"] == sha256(lf_bytes(EXPANDED).replace(b"\n", b"\r\n")),
            "4C-1 CSV does not match its archived receipt")
    builder = dict(report=batch_path, archived_dataset_sha256=batch["dataset_sha256"],
                   mixed_input_mass_mape_pct=batch["verification"]["cv"]["mass_kg"]["mape_pct"])
    baseline, expanded = evaluate_pool(old, BASELINE), evaluate_pool(new, EXPANDED)
    original_folds = {r["case_id"]: r["fold"] for r in baseline["out_of_fold"]}
    common = [r for r in expanded["out_of_fold"] if r["case_id"] in original_folds]
    require({r["case_id"]: r["fold"] for r in common} == original_folds, "Historical fold drift")
    common_mape = {t: _mape(common, t) for t in gp.TARGETS}
    reductions = {}
    for field, names in STRATA.items():
        for name in names:
            a, b = (p["strata"][field][name]["mape_pct"] for p in (baseline, expanded))
            reductions[name] = {t: 100 * (1 - b[t]/a[t]) for t in FOCUS}
    return dict(baseline_42=baseline, wave4c_56=expanded, constraints=gp.CONSTRAINTS,
                builder_diagnostic=builder,
                historical_42_same_fold_mape_after_expansion_pct=common_mape,
                relative_mape_reduction_pct=reductions, ood=ood_probes(new),
                historical_prefix_equal=True, historical_rows=42, added_rows=len(new)-len(old),
                folds="clean_pigp_v3.stratified_folds, fingerprint groups in CSV order, five folds",
                proxy_sort=["ucb_infeasible", "predicted_mass_kg", "max_exceedance_ratio", "case_id"],
                feature_projection=INPUTS)



# Native text throughout. Rectangles keep even the heatmap vector-editable.
INK, MUTED, GRID = "#192F40", "#485F6F", "#D6E0E5"
TEAL, BLUE, ORANGE = "#087F79", "#57789A", "#D6793A"
LABEL_BG = {"boxstyle": "square,pad=0.06", "facecolor": "white", "edgecolor": "none"}
SIZE = (14.0, 6.4)
DPI = 300


def _new_figure():
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    fig = Figure(figsize=SIZE, dpi=DPI, facecolor="white")
    FigureCanvasAgg(fig)
    return fig


def _heading(fig, x, letter, title):
    fig.text(x, .94, letter, fontsize=15, weight="bold", ha="left", va="center", color=TEAL)
    fig.text(x + .026, .94, title, fontsize=14, weight="bold", ha="left", va="center")


def _notes(fig, line1, line2):
    from matplotlib.lines import Line2D
    fig.add_artist(Line2D([.026, .978], [.148, .148], transform=fig.transFigure, lw=.9, color=GRID))
    for y, line in zip((.102, .050), (line1, line2)):
        fig.text(.032, y, line, fontsize=10, ha="left", va="center", color=MUTED)


def _bar_axis(ax, xmax, ymax, ticks, ylabel):
    ax.set(xlim=(-.55, xmax+.55), ylim=(0, ymax))
    ax.set_yticks(ticks)
    ax.set_ylabel(ylabel, fontsize=10.8, labelpad=8)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color=GRID, linewidth=.65)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.tick_params(axis="both", length=0, pad=7)


def _rate_bar(ax, x, metric, color, suffix="", width=.65):
    value = 100 * metric["rate"]
    lo, hi = (100 * metric["wilson95"][end] for end in ("low", "high"))
    ax.bar(x, value, width=width, color=color, zorder=2)
    if not value:
        ax.plot([x-width/2, x+width/2], [0, 0], color=color, lw=3, zorder=3, clip_on=False)
    ax.errorbar(x, value, yerr=[[max(0, value-lo)], [max(0, hi-value)]], fmt="none",
                ecolor=INK, lw=1.15, capsize=4, capthick=1.15, zorder=4)
    ax.text(x, hi+2.1, f"{value:.1f}%{suffix}\n({metric['k']}/{metric['N']})",
            ha="center", va="bottom", fontsize=9.3, linespacing=1.24, bbox=LABEL_BG)


def _attribution_figure(a2):
    from matplotlib.patches import Rectangle
    fig = _new_figure()
    _heading(fig, .025, "a", "六库消融的全证据任务通过率")
    _heading(fig, .587, "b", "各库专属题的通过率")
    ax = fig.add_axes([.065, .282, .493, .565])
    _bar_axis(ax, 7, 123, range(0, 101, 20), "全证据通过率（%）")
    variants = a2["variants"]
    labels = ["完整\n六库", "无\n知识库"] + ["移除\n"+LABELS[s] for s in STORE_IDS]
    ax.set_xticks(range(len(labels)), labels)
    for tick in ax.get_xticklabels():
        tick.set_linespacing(1.25)
    for j, name in enumerate(a2["variant_order"]):
        v = variants[name]
        p = v["comparison_to_full"]["mcnemar_p_two_sided"] if v["comparison_to_full"] else 1.
        stars = " **" if p < .01 else " *" if p < .05 else ""
        _rate_bar(ax, j, v["full_evidence_pass"], TEAL if j == 0 else ORANGE if j == 1 else BLUE, stars)

    grid = fig.add_axes([.663, .282, .315, .565])
    grid.set(xlim=(0, 6), ylim=(6, 0))
    grid.set_xticks([i+.5 for i in range(6)], [LABELS[s] for s in STORE_IDS])
    grid.set_yticks([i+.5 for i in range(6)], ["移除"+LABELS[s] for s in STORE_IDS])
    grid.tick_params(length=0, pad=7, labelsize=9.7)
    grid.spines[:].set_visible(False)
    for i, removed in enumerate(STORE_IDS):
        for j, target in enumerate(STORE_IDS):
            rate = a2["attribution_matrix"]["drop_"+removed][target]
            shade = tuple((1-rate)*lo + rate*hi for lo, hi in zip((1., .887, .777), (.035, .40, .428)))
            grid.add_patch(Rectangle((j, i), 1, 1, facecolor=shade, edgecolor="white", lw=2.0))
            grid.text(j+.5, i+.5, f"{100*rate:.0f}%", ha="center", va="center", weight="bold",
                      color="white" if rate > .6 else "#7D370A", fontsize=10.5)
    _notes(fig, "每组 36 题，含 24 道单库题和 12 道综合题。每库取前 3 条，所有必需库均须命中指定来源且出处完整。误差棒为 Wilson 95% 置信区间。",
           "双侧精确 McNemar 检验以完整六库为参照，* p < 0.05，** p < 0.01。右图每列含 4 道专属题，行表示移除的知识库，列表示所需证据库。")
    return fig


def _group_label(ax, left, right, caption):
    transform = ax.get_xaxis_transform()
    ax.plot([left-.41, right+.41], [-.107, -.107], transform=transform, lw=.9, color=GRID, clip_on=False)
    ax.text((left+right)/2, -.135, caption, transform=transform, fontsize=10, va="top", ha="center",
            weight="bold", color=MUTED)


def _upgrade_figure(a3):
    from matplotlib.patches import Rectangle
    fig = _new_figure()
    _heading(fig, .025, "a", "稀疏分层的五折预测误差")
    _heading(fig, .548, "b", "安全门控与五折搜索效率")
    ax = fig.add_axes([.065, .305, .446, .545])
    bx = fig.add_axes([.583, .305, .395, .545])
    for x, color, label in ((.331, BLUE, "42 行基线"), (.425, TEAL, "56 行扩容")):
        fig.add_artist(Rectangle((x, .929), .014, .021, transform=fig.transFigure, facecolor=color))
        fig.text(x+.019, .94, label, va="center", ha="left", fontsize=10)
    positions = [0, 1, 2, 3.26, 4.26, 5.26]
    _bar_axis(ax, positions[-1], 36, range(0, 31, 5), "平均绝对百分比误差 MAPE（%）")
    ax.set_xticks(positions, ["质量", "挠度", "应力"]*2)
    for group, (field, name) in enumerate((("material", "6061-T6"), ("brace_topology", "K_BRACE"))):
        old, new = (a3[p]["strata"][field][name] for p in POOLS)
        for j, t in enumerate(FOCUS):
            x = positions[group*3+j]
            vals = [d["mape_pct"][t] for d in (old, new)]
            for dx, color, value in zip((-.2, .2), (BLUE, TEAL), vals):
                ax.bar(x+dx, value, width=.363, color=color)
                ax.text(x+dx, value+.55, f"{value:.2f}", ha="center", va="bottom", fontsize=8.8, bbox=LABEL_BG)
            delta = a3["relative_mape_reduction_pct"][name][t]
            ax.text(x, max(vals)+3.05, f"{'↓' if delta >= 0 else '↑'} {abs(delta):.1f}%",
                    fontsize=9.7, ha="center", va="bottom", weight="bold", color=TEAL if delta >= 0 else ORANGE,
                    bbox=LABEL_BG)
        _group_label(ax, positions[group*3], positions[group*3+2], f"{name}  (n = {old['n']} → {new['n']})")
    fs = a3["wave4c_56"]["false_safe"]["actual_exceedances"]
    ood = a3["ood"]
    xp = [0, 1, 2.4, 3.4, 4.8, 5.8]
    _bar_axis(bx, xp[-1], 123, range(0, 101, 20), "比例（%）")
    bx.set_xticks(xp, ["三态+UCB95", "原始均值", "三态门控", "无门控", "42 行", "56 行"], fontsize=9.3)
    for i, metric in enumerate((fs["three_state_ucb95"], fs["raw_mean_proxy"],
                                ood["three_state_gate"], ood["raw_mean_proxy"])):
        _rate_bar(bx, xp[i], metric, TEAL if i % 2 == 0 else ORANGE, width=.64)
    for x, pool, color in zip(xp[4:], POOLS, (BLUE, TEAL)):
        search = a3[pool]["search"]
        value = search["saving_vs_random"]*100
        bx.bar(x, value, width=.64, color=color)
        bx.text(x, value+2.1, f"{value:.2f}%", va="bottom", ha="center", fontsize=9.4, bbox=LABEL_BG)
    for j, text in enumerate(("超限集假安全率", "域外拦截率", "调用节省率")):
        _group_label(bx, xp[2*j], xp[2*j+1], text)
    _notes(fig, "左图标注 MAPE 相对降幅，挠度取 LC2 全局值，应力取组合 B 峰值。假安全率采用 56 行折外预测，域外探针采用 56 行全量拟合。误差棒为 Wilson 95% 置信区间。",
           "6 项超限观测来自 5 个算例，两次误判来自同一算例。调用节省率按首次找到折内最轻可行解的次数相对随机期望计算，不适用二项区间。")
    return fig


def _text_qa(fig):
    from matplotlib.text import Text
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    boxes = []
    for text in fig.findobj(Text):
        if not text.get_visible() or not text.get_text().strip():
            continue
        box = text.get_window_extent(renderer)
        require(fig.bbox.contains(box.x0, box.y0) and fig.bbox.contains(box.x1, box.y1),
                "Figure text clipped: " + text.get_text())
        for previous, label in boxes:
            require(not previous.overlaps(box), f"Figure text overlaps: {label!r} / {text.get_text()!r}")
        boxes.append((box, text.get_text()))
    return len(boxes)


def render_figures(a2: dict, a3: dict) -> tuple[dict[str, bytes], dict]:
    """Render both formats to memory. Reject clipped or overlapping labels."""
    import warnings
    import matplotlib as mpl
    from matplotlib import font_manager
    available = {font.name for font in font_manager.fontManager.ttflist}
    font = next((f for f in ("Noto Sans SC", "Microsoft YaHei", "SimHei") if f in available), None)
    require(font is not None, "Chinese font not available")
    settings = {"font.family": font, "font.size": 10, "text.color": INK, "axes.labelcolor": INK,
                "xtick.color": MUTED, "ytick.color": MUTED, "axes.unicode_minus": False,
                "svg.fonttype": "none", "svg.hashsalt": "wave4c", "savefig.bbox": None,
                "savefig.transparent": False, "text.usetex": False}
    result, qa = {}, {}
    with mpl.rc_context(settings), warnings.catch_warnings():
        warnings.filterwarnings("error", message="Glyph .* missing from font.*")
        for name, build, data in zip(FIG_NAMES, (_attribution_figure, _upgrade_figure), (a2, a3)):
            fig = build(data)
            count = _text_qa(fig)
            for fmt, metadata in (("svg", {"Date": None, "Creator": "Wave 4C"}),
                                  ("png", {"Software": "Wave 4C"})):
                out = io.BytesIO()
                fig.savefig(out, format=fmt, dpi=DPI, metadata=metadata)
                result[name + "." + fmt] = out.getvalue()
            qa[name] = dict(font=font, text_boxes=count, overlapping_boxes=0, clipped_boxes=0)
            fig.clear()
    return result, qa
