"""Deterministic research report rendered solely from checked campaign evidence."""
from __future__ import annotations

import base64
from collections import Counter
import json
import math
import zlib

from .protocol import FILES, TARGETS, lobo_rows
from .schema import BASE_RESPONSE_CHANNELS, RESPONSE_CHANNELS
from .study_data import BRIDGES


def _number(value):
    return "n/a" if value is None else f"{value:.8g}"


def _pct(value):
    return "n/a" if value is None else f"{100*value:.3f}%"


def _counts(s):
    return (f'{s["unsafe_false_pass_count"]}/{s["unsafe_count"]} '
            f'({_pct(s["unsafe_false_pass_rate"])})')


def _outcomes(s):
    return (f'{s["unsafe_false_pass_count"]}/{s["unsafe"]} ({_pct(s["unsafe_false_pass_rate"])})',
            f'{s["feasible_false_reject_count"]}/{s["feasible"]} ({_pct(s["feasible_false_reject_rate"])})')


def _target(s):
    if s["unsafe"] == 0 or s["feasible"] == 0:
        return "insufficient class coverage"
    passed = (s["savings_fraction"] >= TARGETS["min_savings"]
              and s["unsafe_false_pass_rate"] <= TARGETS["max_unsafe_false_pass_rate"]
              and s["feasible_false_reject_rate"] < TARGETS["exclusive_false_reject_limit"])
    return "met" if passed else "missed"


def _table(out, columns, rows):
    def line(values):
        out.append("| " + " | ".join(str(v) for v in values) + " |")
    line(columns)
    line(["---"] + ["---:"]*(len(columns)-1))
    for row in rows:
        line(row)
    out.append("")


def _metrics(r):
    return [_number(r[k]) for k in ("mae", "rmse", "r2")] + [_pct(r["picp_95"]),
            r["safe_pass_count"], _counts(r)]


def _pass_rows(steps):
    """Use the independently solved OFF receipt to expose each pass's actual scope."""
    for step in steps:
        decision = step["decision"]
        if decision["action"] != "SAFE_PASS":
            continue
        raw = base64.b64decode(step["off"]["fresh_record_zlib_b64"], validate=True)
        truth = json.loads(zlib.decompress(raw))
        yield [step["observation_id"], _number(decision["p_safe"]), _number(decision["predictive_sigma"]),
               "Pass" if truth["mechanically_safe"] else "Fail",
               "Pass" if truth["t3_verified"] else "Fail", ", ".join(truth["t3_failures"]) or "—"]


def report_text(e):
    d, bench, ab, panel = e["doe"], e["lobo"], e["ablation"], e["panel"]
    s = ab["pooled"]
    rows = [row for row in lobo_rows(bench) if row["held_out_bridge"] == "ALL"]
    pooled = [r for r in rows if r["channel"] == "pooled"]
    best, runner_up = sorted(pooled, key=lambda r: r["mae"])[:2]
    modal = next(r for r in pooled if r["model"] == "ModalSpacePIGP")
    extended = "min_rail_kn" in e["limits"]
    gates = "eight" if extended else "five"
    channels = RESPONSE_CHANNELS if extended else BASE_RESPONSE_CHANNELS
    matching = "training-only MAC pairing" if extended else "ordinal modes"
    steps = [step for trial in e["streams"] for step in trial["steps"]]
    passes = list(_pass_rows(steps))
    changed = sum(t["decision"]["action"] != t["frozen_action"] for t in steps)
    reasons = Counter(reason for t in steps if t["on"] is not None for reason in t["decision"]["reasons"])
    repeat = max(abs(t["on"]["responses"][ch]-t["off"]["responses"][ch]) /
                 max(1e-12, abs(t["off"]["responses"][ch]))
                 for ch in channels for t in steps if t["on"] is not None)
    fp, fr = _outcomes(s)
    out = [
        "# Wave 1B · Bridge-grouped structural surrogate study", "",
        f'Base revision {e["head"]} · **engineering_release: false**', "",
        f'**{best["model"]} had the lowest pooled MAE** on {d["count"]} designs from '
        f'{len(BRIDGES)} held-out bridges. Its error of {_number(best["mae"])} was '
        f'{_pct(1.-best["mae"]/runner_up["mae"])} below the runner-up, '
        f'{runner_up["model"]} ({_number(runner_up["mae"])}).', "",
        f'**The combined screening target was {_target(s)}.** ON used {s["on_solver_calls"]} solves '
        f'and OFF used {s["off_solver_calls"]}. Screening saved {s["calls_saved"]} calls '
        f'({_pct(s["savings_fraction"])}) against a target of at least '
        f'{math.ceil(TARGETS["min_savings"]*s["off_solver_calls"])}. Under the {gates} nominal gates, '
        f'false passes were {fp} and false rejections were {fr}. '
        f'Of the {len(passes)} automatic passes, {s["full_t3"]["unsafe_false_pass_count"]} failed '
        f'the broader T3 check. Retain the full reaction and stability checks before engineering review.', "",
        f'OFF took {s["off_wall_s"]:.3f} s. With a prepared training bank, ON took '
        f'{s["on_wall_s"]:.3f} s ({_pct(s["wall_savings_fraction"])} saved). Including the 14 '
        f'calibrations and seed fits, ON took {s["on_with_fit_s"]:.3f} s '
        f'({_pct(s["on_with_fit_s"]/s["off_wall_s"]-1.)} change relative to OFF).', "",
        "## Out-of-bridge predictions", "",
        "All six models used the same graphs and test folds. Each outer fit used the other 13 bridges. "
        "The inner calibration split those 13 into four disjoint validation groups. Prediction received "
        "only pre-solve descriptors and prescribed limits. Observation IDs were reattached after prediction. "
        f'The records cover {len(bench["traces"])} outer fits and '
        f'{sum(len(t["inner"]) for t in bench["traces"])} inner calibration fits. '
        f'The benchmark took {bench["wall_s"]:.3f} s.', "",
    ]
    cols = ["Model", "MAE", "RMSE", "R²", "PICP 95", "Passes", "False passes / unsafe"]
    _table(out, cols, [[r["model"], *_metrics(r)] for r in pooled])
    if not any(r["safe_pass_count"] for r in pooled):
        out += ["**None of the six models issued a joint LOBO pass.** The zero pooled false-pass "
                "counts therefore provide no evidence about the reliability of automatic acceptance "
                "on a new bridge. Online decisions below use a different bank after updates.", ""]
    if extended:
        out += ["Pooled error comparisons cover the five shared outputs. Only ModalSpacePIGP predicts "
                "the three additional gates. They require minimum rail reaction ≥ 6 kN, minimum seat "
                "reaction > 0 kN and min(k_nom/1.50, k_105/1.50, k_park/1.25) ≥ 1. "
                "An unobserved gate forces abstention. Five-output comparators cannot grant a pass.", ""]
    out += [
        "Pooled MAE and RMSE use each channel's safety limit to remove units before pooling all errors. "
        "Pooled R² is the mean of defined channel R² values. PICP is the fraction of observations inside "
        "the nominal 95% predictive interval. A negative R² indicates higher squared error than the "
        "corresponding test mean. A zero denominator is shown as n/a. CSV values retain full precision.", "",
        f"The five {'shared' if extended else 'nominal'} gates are stress ≤ 250 MPa, max live arm or bay utilization ≤ 1, "
        "Z and Y accelerance ≤ 6 mm/s²/N each, and consistent buckling factor ≥ 2.2. "
        "For each channel, the false-pass test uses that channel's probability and normalized uncertainty. "
        "The pooled gate requires the joint probability and the worst uncertainty. Both require in-domain "
        "support. The table reports channel errors in MPa, dimensionless ratios or mm/s²/N.", "",
        "### Errors in each channel's own units", "",
    ]
    leaders = []
    for channel in BASE_RESPONSE_CHANNELS:
        group = [r for r in rows if r["channel"] == channel]
        lead = min(group, key=lambda r: r["mae"])
        leaders.append([channel, lead["model"], _number(lead["mae"]),
                        _number(next(r["mae"] for r in group if r["model"] == "ModalSpacePIGP"))])
    _table(out, ["Channel", "MAE leader", "Best MAE", "ModalSpacePIGP MAE"], leaders)
    missed = [r for r in rows if r["model"] == "ModalSpacePIGP" and r["unsafe_false_pass_count"]]
    if missed:
        out += ["ModalSpacePIGP produced false passes when evaluated one channel at a time. "
                + " and ".join(f'{r["channel"]} had {_counts(r)}' for r in missed) + ".", ""]
    if all(r["unsafe_count"] == 0 for r in rows if r["channel"] == "lambda_cr"):
        out += ["No DOE observation violated the buckling threshold. Its false-pass rate is "
                "unidentifiable in these data, even though prediction error can be measured.", ""]
    comparisons = [r for r in pooled if r["model"] in ("DirectPIGPModel", "PureGPModel", "RandomForestModel")]
    if modal["mae"] < min(r["mae"] for r in comparisons):
        out += ["ModalSpacePIGP reduced pooled MAE by "
                + ", ".join(f'{_pct(1-modal["mae"]/r["mae"])} versus {r["model"]}' for r in comparisons)
                + ".", ""]
    buckling = [r for r in rows if r["channel"] == "lambda_cr"]
    best_rmse = min(buckling, key=lambda r: r["rmse"])
    best_r2 = max(buckling, key=lambda r: -math.inf if r["r2"] is None else r["r2"])
    if best_rmse["model"] == best_r2["model"]:
        out += [f'For buckling, {best_rmse["model"]} achieved the lowest RMSE '
                f'({_number(best_rmse["rmse"])}) and the highest R² ({_number(best_r2["r2"])}).', ""]
    _table(out, ["Channel", *cols], [[r["channel"], r["model"], *_metrics(r)]
                                     for ch in channels for r in rows if r["channel"] == ch])
    out += [
        "### Fitting and uncertainty", "",
        "RawSpectralPriorModel leaves the Euler–Timoshenko mean fixed and measures residual RMSE on the "
        "training fold. DirectPIGPModel learns five response residuals including the broadband peaks. "
        "PureGPModel directly learns the same responses. RidgePolyModel selects regularization on its "
        "training data. RandomForestModel uses 64 bootstrap CART trees with randomized feature selection. "
        "Every model has the same 21 available input features. The raw analytic prior uses its original "
        "physical subset.", "",
        "The two physics-informed GPs estimate a nonnegative gain and offset per prior output on their "
        "own training rows. ModalSpacePIGP fits log frequency and the mean and half-difference of absolute "
        f"landing coordinates on each axis for 18 modes, plus three log static outputs. Its {96 if extended else 93} independent "
        "ARD Matérn 5/2 GPs propagate 256 antithetic draws through the complex transfer function using "
        f"a resonant frequency stencil. Predictions use {matching}. Mode crossings and omitted "
        "posterior correlations can affect peak and joint probability estimates.", "",
        "Outer training uses seed 20261228 and up to 35 optimization iterations. The inner approximation "
        "uses 128 draws, up to 24 iterations and 32 trees. Each held-out inner residual divided by its "
        "predicted standard deviation contributes to a channel scale. The higher 95th percentile divided "
        "by 1.96 is clipped to [1, 3.5]. Baselines combine Gaussian marginals by product. The modal model "
        "counts joint sample passes. Coverage and false passes must be read together.", "",
        "## Matched-budget screening and active learning", "",
        "The stream order follows a seeded hash of pre-solve IDs. For each bridge two designs are reserved "
        "only for measuring prediction error. OFF solves the remaining ten designs. ON receives the same ordered "
        "prescriptions and independently rebuilds the pre-solve graph. Each abstention triggers a fresh "
        "analysis. The arms alternate execution order to reduce warm-up bias. No result crosses arms. "
        "Only a converged, zero-clash ON response can update the bank. Every bridge starts again from "
        "its own 13-bridge training set and training-only uncertainty calibration.", "",
        "SAFE_PASS requires joint P_safe ≥ 0.95, maximum normalized σ ≤ 0.30 and nearest standardized "
        "training distance ≤ 1.85. A known mass-cap excess vetoes a pass. SAFE_PRUNE requires P_unsafe "
        "≥ 0.99, σ ≤ 0.675 and distance ≤ 2.775. All other candidates receive ABSTAIN_OOD. "
        "The σ denominator is the limit for upper bounds and max(predicted mean, 2.2) for buckling. "
        "Distances use RMS across varying features. The policy is fixed across all streams.", "",
        "The study targets at least 25% fewer solver calls, zero unsafe false passes and fewer than "
        "2% of feasible candidates incorrectly rejected. False passes divide by all unsafe candidates. "
        "False rejections divide by all feasible candidates. OFF has no automatic triage. The frozen "
        "control predicts the identical stream from the seed bank without updates. Its abstentions are "
        "implied calls only and do not enter the measured timing comparison.", "",
    ]
    _table(out, ["Policy and scoring", "Pass", "Prune", "Abstain", "False passes / unsafe",
                 "False rejects / feasible"], [[label, v["safe_pass"], v["safe_prune"], v["abstain"],
                                                 *_outcomes(v)]
        for label, v in ((f"Frozen · {gates} gates", s["frozen"]), (f"Online · {gates} gates", s),
                         ("Online · full T3", s["full_t3"]))])
    if passes:
        out += ["### Independent OFF results for every automatic pass", ""]
        _table(out, ["Design", "Predicted P_safe", "σ", f"{gates.title()} gates", "Full T3", "Failed T3 checks"], passes)
        if not extended and any("rail" in row[-1] or "seat" in row[-1] for row in passes):
            out += ["T3 requires minimum rail reaction of at least 6 kN and strictly positive seat "
                    "reaction. The five-channel prediction does not include either reaction. The "
                    "underlying rail utilization has a denominator floor of 0.000001 kN. Its capped "
                    "value cannot recover the magnitude of a negative reaction.", ""]
    out += [
        f'Updating the model changed {changed} decisions relative to the frozen bank. The frozen '
        f'policy would have requested {s["frozen"]["abstain"]} analyses. Where both arms solved '
        f'the same graph, the largest relative response difference was {repeat:.5g}.', "",
        "One abstention can have several reasons. High uncertainty and distance describe the "
        "pass gate. The prune gate separately requires the more stringent unsafe probability.", "",
    ]
    _table(out, ["Abstention reason", "Decisions"], sorted(reasons.items(), key=lambda p: (-p[1], p[0])))
    out += [
        "Full T3 is a separate reference verdict. Its checks include the original M2 Ritz estimate, "
        f"mass, component strength, reactions and overturning. A model of the {gates} nominal responses "
        "does not certify these additional requirements.", "",
        f'The warm ON path includes descriptor preparation, prediction, callback verification, '
        f'posterior updates and per-update probe measurements. Seed fitting added {s["seed_fit_s"]:.3f} s. '
        f'Using the corresponding inner calibration took {s["calibration_s"]:.3f} s. The cold equivalent '
        f'is {s["on_with_fit_s"]:.3f} s. Both arms exclude building the common DOE, evaluation-only '
        f'controls and artifact publication. Times are measured on this machine, with one paired run '
        f'per design. Negative savings mean more time was required.', "",
    ]
    def timing(b, v):
        return [b, v["off_solver_calls"], v["on_solver_calls"], _pct(v["savings_fraction"]),
                f'{v["off_wall_s"]:.3f}', f'{v["on_wall_s"]:.3f}', _pct(v["wall_savings_fraction"]),
                _pct(v["wall_savings_including_fit"]), v["unsafe_false_pass_count"],
                v["feasible_false_reject_count"]]
    _table(out, ["Bridge", "OFF calls", "ON calls", "Saved", "OFF s", "Warm ON s", "Warm saved",
                 "Cold saved", "False pass", "False reject"],
           [timing("All", s)] + [timing(b, ab["by_bridge"][b]) for b in BRIDGES])
    counts = panel["status_counts"]
    out += [
        "### What changed during online updates", "",
        f'Across {s["n_updates"]} admissions, mean σ at the newly measured point went from '
        f'{_number(s["mean_sigma_before"])} to {_number(s["mean_sigma_after"])}. It decreased on '
        f'{s["sigma_decreased"]} updates. Mean held-out probe MAE per update went from '
        f'{_number(s["probe_mae_before"])} to {_number(s["probe_mae_after"])}. It improved on '
        f'{s["probe_mae_decreased"]} updates and worsened on {s["probe_mae_increased"]}. '
        f'Giving each bridge equal weight, initial and final probe MAEs were '
        f'{_number(s["probe_mae_initial"])} and {_number(s["probe_mae_final"])}.', "",
        f'Probe error ended lower on {sum(v["probe_mae_final"] < v["probe_mae_initial"] for v in ab["by_bridge"].values())} '
        f'bridges and higher on {sum(v["probe_mae_final"] > v["probe_mae_initial"] for v in ab["by_bridge"].values())} bridges. '
        f'The two probes per stream give limited precision for these individual changes.', "",
        "The rolling abstention rate uses the last five decisions available at each step, then averages "
        "across bridges. The probe pairs remain untouched even when their errors increase. "
        "An uncertainty reduction at an admitted design alone cannot establish better generalization.", "",
    ]
    _table(out, ["Step", *map(str, range(1, len(s["abstention_rate_curve"])+1))],
           [["Abstention", *map(_pct, s["abstention_rate_curve"])]])
    _table(out, ["Bridge", "Frozen abstentions", "ON abstentions", "σ before", "σ after",
                 "Initial probe MAE", "Final probe MAE"],
           [[b, v["frozen"]["abstain"], v["abstain"], _number(v["mean_sigma_before"]),
             _number(v["mean_sigma_after"]), _number(v["probe_mae_initial"]), _number(v["probe_mae_final"])]
            for b in BRIDGES for v in [ab["by_bridge"][b]]])
    out += [
        f'The strict UnifiedChiefFacade evolution panel accepted {panel["accepted_count"]} events '
        f'and rejected {panel["rejected_count"]}. It counted {counts["CALIBRATING"]} CALIBRATING, '
        f'{counts["EVOLVED_IN_DOMAIN"]} EVOLVED_IN_DOMAIN and {counts["ABSTAIN_OOD"]} ABSTAIN_OOD. '
        f'The last badge was {panel["overall_status"]}. The last event describes one bridge stream. '
        f'It is not a fleet-level readiness decision.', "",
        "Post-update σ above 0.30 keeps ABSTAIN_OOD. Otherwise two local admissions and a rolling "
        "abstention fraction of at most 0.65 are required for EVOLVED_IN_DOMAIN. The remaining "
        "events are CALIBRATING. The event IDs identify measured updates within this study. "
        "The WPF panel contract was exercised in Python. No WPF session or persistent causal store "
        "was activated.", "",
        "## Design and solver traceability", "",
        f'The DOE contains {d["unique_physics"]} distinct M2 design hashes. '
        f'{d["n_mechanically_safe"]} meet the {gates} gates and {d["count"]-d["n_mechanically_safe"]} '
        f'fail at least one. T3 accepted {d["n_t3_verified"]}. There were {d["exclusions"]} excluded '
        f'fabrication, identity, geometry or convergence attempts. All accepted rows passed the T3 '
        f'geometry flags with both recorded clash volumes equal to zero. The clearance test uses '
        f'unloaded and displaced bounds. CAD solid intersections were not recomputed.', "",
    ]
    _table(out, ["Bridge", "Graphs", "Frames", "Zonal web patterns", "Stay types", "Five gates", "Full T3"],
           [[b, v["n"], v["distinct_frames"], v["distinct_webs"], v["distinct_stays"],
             v["mechanically_safe"], v["t3_verified"]] for b in BRIDGES for v in [d["by_bridge"][b]]])
    out += [
        "Each bridge uses the same crossed frame and web prescription plan. Alternate recipes are "
        "tried only after geometric, identity or convergence exclusions. The same stock pattern can "
        "appear on several bridges. The two custom envelopes extend the F04 and F06 briefs with "
        "different spans, support layouts and obstacles. This is a test of transfer to held-out bridge "
        "IDs, with no claim of "
        "generalization to unseen material systems or wholly new topology families.", "",
        "The frame, web and stay counts below use the actual graph. A mixed web triple represents three "
        "fabrication zones. The grade counts record presence in a design and can overlap.", "",
        f'The cut lists contain {d["distinct_sections"]["root"]} root chord, '
        f'{d["distinct_sections"]["mid"]} mid chord, {d["distinct_sections"]["outer"]} outer chord '
        f'and {d["distinct_sections"]["leg"]} leg section sizes. Nominal depths in mm span '
        f'{d["nominal_depth_mm"]}. Depth changes in mm span {d["depth_delta_mm"]}. '
        f'Seat stiffnesses in kN/mm are {d["seat_kn_mm"]}. Rail counts are {d["rail_counts"]}.', "",
    ]
    _table(out, ["Factor", "Level", "Graphs"],
           [[k, level, n] for k in ("framing_mode", "web_topology", "portal_stays", "grade")
            for level, n in sorted((d["grades"] if k == "grade" else d["topology_counts"][k]).items())])
    out += [
        "Span/depth uses the horizontal-run-weighted separation of shop chord centrelines. The depth "
        "profile factor divides that separation by nominal depth. Chord/web inertia uses the ratio "
        "of length-weighted means of (Iy + Iz)/2. Stay/leg stiffness sums member axial stiffnesses "
        "after combining subdivisions in series. Mass is divided by 0.4 kg/mm times span. The "
        "volume-weighted modulus is divided by Q355B modulus. Rigid offsets give zero splice "
        "rotational compliance in this mesh. Additional features cover rail spacing and count, "
        "overhang, asymmetry, loads, seat flexibility, lateral bracing, webs, legs and chords.", "",
        f'Each observation carries a compressed physical design, graph and load hashes, actual modal '
        f'coordinates, response channels and the minimum among 24 signed full-DOF geometric-stiffness '
        f'pencils. This totals {d["evaluated_kg_states"]} evaluated states in the DOE. The state shortlist '
        f'uses Ritz and compression information. Other load states could govern. The three separate '
        f'native comparisons in [Wave 1A](l4_a_physics_report.md) do not validate every DOE graph. '
        f'The load_books_xz_b64 entries preserve the exact encoded nodal forces, moments, metadata and '
        f'settlement keyed by observation ID. Offline replay rehashes each decompressed book.', "",
        "Real records pass strict ingestion with prior fallback disabled. For transfer verification, "
        "the platform average preserves each mass-normalized mode and landing. At drive frequency f, "
        "each modal residue p² multiplies −f²/(fₖ² − f² + 2iζffₖ). The common angular-frequency factor "
        "cancels. Sum complex contributions independently for each landing, then take the maximum "
        "magnitude across the two landings and the 7,801 grid points plus in-band eigenfrequencies. "
        "A per-mode envelope can combine incompatible landing coordinates. Exact replay retains both "
        "signed sides for all 18 modes, including out-of-band tails.", "",
        f'Across {d["transfer_checks"]} axis/damping checks over 1.35–3.30 Hz, the largest relative '
        f'difference was {max(d["damping_max_relative_error"].values()):.4g}.', "",
    ]
    _table(out, ["Damping", "Maximum relative error Z", "Maximum relative error Y"],
           [[pct+"%", *[f'{d["damping_max_relative_error"][ax+pct]:.4g}' for ax in "ZY"]]
            for pct in ("1.0", "2.0", "3.0")])
    out += ["Two controls isolate the effect of losing landing information or truncating modes. "
            "They use the same reference frequency grid for every observation and damping. "
            "Only the complete two-landing representation supplies the paired modal training data.", ""]
    _table(out, ["Coordinate control", "Errors > 1%", "Worst relative error", "Design, axis, damping %"],
           [[label, f'{v["above_one_percent"]}/{v["n"]}', _pct(v["max_relative"]),
             ", ".join(map(str, v["worst"] or []))]
            for key, label in (("mode_envelope", "Per-mode maxima, all 18 modes"),
                               ("six_modes", "Both landings, first six modes"))
            for v in [e["transfer_controls"][key]]])
    module = "IntelligentDesignEngine.deep_span.l4_surrogate.run_l4_surrogate_verify"
    out += [
        "## Reproduction and limits", "",
        f'The model and decision protocol has SHA-256 {e["protocol_sha256"]}.', "",
        f'Python {e["runtime"]["python"]}, NumPy {e["runtime"]["numpy"]}, SciPy {e["runtime"]["scipy"]}. '
        f'The single-process campaign uses in-memory beam FEA. It launches no external native solver, '
        f'CAD application or live language model. Research triage never grants engineering release.', "",
        "From the project root set $py to the project Python executable. Offline replay checks "
        "source and artifact digests, design identities, the complex transfer, group splits, prior "
        "coefficients, calibration scales, saved predictions, all metrics, callback receipts, update "
        "events and strict panel ingestion. It cannot independently remeasure elapsed time or prove "
        "optimizer convergence. The --run mode regenerates the study.", "",
        "~~~powershell",
        f'& $py -B -X utf8 -m {module} --offline',
        f'& $py -B -X utf8 -m {module} --run',
        "~~~", "",
    ]
    for k in ("doe", "lobo", "ablation", "events", "evidence"):
        out.append(f'- [{FILES[k]}]({FILES[k]})')
    return "\n".join(out) + "\n"
