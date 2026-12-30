"""Fixed Wave 1B protocol, shared by execution, reporting and replay checks."""
from __future__ import annotations

from collections import Counter
import csv
import io
from pathlib import Path

from .schema import (RESPONSE_CHANNELS, DEFAULT_SAFETY_LIMITS,
                     canonical_sha256, require)
from .study_data import BRIDGES, DOE_NAME, N_WALKING, digest

SEED = 20261228
MODELS = ("RawSpectralPriorModel", "DirectPIGPModel", "PureGPModel",
          "RidgePolyModel", "RandomForestModel", "ModalSpacePIGP")
BENCH = dict(benchmark_id="wave1b_real_bridge_lobo", seed=SEED, calibrate_inner=True,
             calibrate_prior=True, n_mc_samples=256, inner_n_mc_samples=128,
             max_lbfgs_iter=35, inner_max_lbfgs_iter=24, rf_estimators=64,
             max_inner_groups=4, p_safe_threshold=0.95, sigma_ood_threshold=0.30)
ONLINE = dict(n_modes=N_WALKING, mc_seed=SEED, n_mc_samples=BENCH["n_mc_samples"],
              max_lbfgs_iter=BENCH["max_lbfgs_iter"], calibrate_prior=True,
              damping_ratios=[0.02], refit_every=100)
POLICY = dict(p_safe_pass_threshold=0.95, p_unsafe_prune_threshold=0.99,
              sigma_ood_threshold=0.30, prune_sigma_multiplier=2.25,
              support_distance_threshold=1.85, abstention_window=5,
              evolved_abstention_cap=0.65, min_bank_for_decision=5)
FILES = dict(doe=DOE_NAME, lobo="l4_b_lobo_benchmark.csv", ablation="l4_b_screening_ablation.csv",
             events="l4_b_evolution_events.json", evidence="l4_b_surrogate_evidence.json",
             report="l4_b_surrogate_report.md")
TARGETS = dict(min_savings=0.25, max_unsafe_false_pass_rate=0., exclusive_false_reject_limit=0.02)


def source_hashes():
    """Bind the evidence to the numerical implementation and run-only adapter."""
    root = Path(__file__).resolve().parent
    paths = [*root.glob("*.py"), *(root/"experiments").glob("*.py")]
    for name in ("l4_physics/consistent_buckling.py", "l4_physics/run_l4_physics_verify.py",
                 "l4_physics/generative_grammar.py", "l4_physics/custom_envelope.py",
                 "m1_physics/graph_dsl.py", "m1_physics/reconstruct.py", "m1_physics/clash_guard.py",
                 "m2_core/mechanics.py", "m2_core/envelope_and_schemes.py", "m2_core/active_mf_agent.py",
                 "m3_blind/t3_physics.py", "m3_blind/screen.py",
                 "m3_blind/protocol.py", "m4_facade/unified_facade.py"):
        paths.append(root.parent / name)
    return {p.relative_to(root.parent).as_posix(): digest(p.read_bytes()) for p in paths}


def protocol_hash(sources, *, limits=None):
    """Commit to modeling and decision logic independently of outcomes and clocks."""
    names = ("baselines.py", "lobo_benchmark.py", "modal_pigp.py", "schema.py",
             "screening_active.py", "spectral_prior.py", "protocol.py")
    if "l4_surrogate/modal_tracking.py" in sources:
        names += ("modal_tracking.py",)
    logic = {name: sources["l4_surrogate/" + name] for name in names}
    return canonical_sha256([logic, BRIDGES, MODELS, BENCH, ONLINE, POLICY, TARGETS,
                             DEFAULT_SAFETY_LIMITS.to_dict() if limits is None else limits])


def stream_split(observations, bridge):
    """Order by opaque pre-solve ID, reserving two different probe designs.

    Probe truths only score telemetry. They never enter the decision stream,
    seed bank, calibration folds or any online update for this bridge.
    """
    train = [o for o in observations if o.bridge_id != bridge]
    held = [o for o in observations if o.bridge_id == bridge]
    held.sort(key=lambda o: canonical_sha256([SEED, "stream", o.observation_id]))
    return train, held[:-2], held[-2:]


def trial_name(bridge):
    return "wave1b_" + bridge


def policy(n_train):
    # Earning an evolved badge requires local evidence, even with a large seed bank.
    return dict(POLICY, min_bank_for_evolved=n_train+2)


def normalized_mae(means, observation):
    limits = DEFAULT_SAFETY_LIMITS.as_channel_dict(observation.stress_limit_mpa)
    truth = observation.response_dict()
    errors = [abs(means[k]-truth[k])/(limits[k] or 1.) for k in RESPONSE_CHANNELS
              if k in truth and k in means]
    return sum(errors) / len(errors)


def probe_error(predicted, probes):
    require(set(predicted) == {o.observation_id for o in probes}, "probe inventory mismatch")
    return sum(normalized_mae(predicted[o.observation_id], o) for o in probes) / len(probes)


def panel_summary(events):
    from ..m4_facade import UnifiedChiefFacade
    panel = UnifiedChiefFacade().build_evolution_panel(events, strict=True)
    require(panel.rejected_count == 0 and panel.accepted_count == len(events) > 0, "facade ingress")
    return {k: getattr(panel, k) for k in (
        "total_ingested", "accepted_count", "rejected_count", "overall_status", "status_counts",
        "mean_sigma_before", "mean_sigma_after", "mean_sigma_reduction_pct",
        "mean_mae_before", "mean_mae_after", "mean_mae_reduction_pct", "engineering_release")}


def summarize_doe(payload, worst):
    rows = payload["records"]
    by_bridge = {}
    for b in BRIDGES:
        group = [r for r in rows if r["bridge_id"] == b]
        by_bridge[b] = dict(n=len(group), mechanically_safe=sum(r["mechanically_safe"] for r in group),
                            t3_verified=sum(r["t3_verified"] for r in group),
                            distinct_frames=len({r["spec"]["framing_mode"] for r in group}),
                            distinct_webs=len({tuple(r["spec"]["web_topology"]) for r in group}),
                            distinct_stays=len({r["spec"]["portal_stays"] for r in group}))
    return dict(count=len(rows), exclusions=len(payload["exclusions"]), by_bridge=by_bridge,
                unique_physics=len({r["physics_sha256"] for r in rows}),
                n_mechanically_safe=sum(r["mechanically_safe"] for r in rows),
                n_t3_verified=sum(r["t3_verified"] for r in rows),
                topology_counts={name: dict(Counter(
                    "/".join(r["spec"][name]) if name == "web_topology" else r["spec"][name]
                    for r in rows)) for name in ("framing_mode", "web_topology", "portal_stays")},
                grades=dict(Counter(g for r in rows for g in r["beam_grades"])),
                distinct_sections={k: len({tuple(r["spec"][k]) for r in rows})
                                   for k in ("root", "mid", "outer", "leg")},
                seat_kn_mm=sorted({r["spec"]["rails"]["kn_mm"] for r in rows}),
                nominal_depth_mm=sorted({r["spec"]["depth"] for r in rows}),
                depth_delta_mm=sorted({r["spec"]["root_depth_delta_mm"] for r in rows}),
                rail_counts=sorted({len(r["spec"]["rails"]["positions"]) for r in rows}),
                damping_max_relative_error=worst, evaluated_kg_states=24*len(rows),
                transfer_checks=len(rows)*6, strict=True, allow_prior_fallback=False,
                engineering_release=False)


def _ratio(n, d):
    return n/d if d else None


def decision_counts(actions, safe):
    unsafe = len(safe)-sum(safe)
    fp = sum(a == "SAFE_PASS" and not s for a, s in zip(actions, safe, strict=True))
    fr = sum(a == "SAFE_PRUNE" and s for a, s in zip(actions, safe, strict=True))
    return dict(safe_pass=actions.count("SAFE_PASS"), safe_prune=actions.count("SAFE_PRUNE"),
                abstain=actions.count("ABSTAIN_OOD"), feasible=sum(safe), unsafe=unsafe,
                unsafe_false_pass_count=fp, unsafe_false_pass_rate=_ratio(fp, unsafe),
                feasible_false_reject_count=fr, feasible_false_reject_rate=_ratio(fr, sum(safe)))


def summarize_streams(streams, records):
    """Score the locked decisions after all predictions have been made."""
    indexed = {r["observation_id"]: r for r in records}
    def aggregate(group):
        steps = [step for trial in group for step in trial["steps"]]
        ids = [step["observation_id"] for step in steps]
        actions = [s["decision"]["action"] for s in steps]
        frozen = [s["frozen_action"] for s in steps]
        safe = [indexed[i]["mechanically_safe"] for i in ids]
        verified = [indexed[i]["t3_verified"] for i in ids]
        off_calls = sum(step["off"] is not None for step in steps)
        on_calls = sum(step["on"] is not None for step in steps)
        off_s = sum(s["off_wall_s"] for s in steps)
        on_s = sum(s["on_wall_s"] for s in steps)
        fit_s = sum(t["seed_fit_s"] for t in group)
        calibration_s = sum(t["calibration_s"] for t in group)
        events = [s["event"] for s in steps if "event" in s]
        def mean_of(values):
            values = list(values)
            return sum(values)/len(values) if values else None
        by_step = [mean_of(t["steps"][i]["abstention_rate"] for t in group if len(t["steps"]) > i)
                   for i in range(max(len(t["steps"]) for t in group))]
        scores = decision_counts(actions, safe)
        t3 = decision_counts(actions, verified)
        cold_s = on_s + fit_s + calibration_s
        return dict(
            candidates=len(steps), off_solver_calls=off_calls, on_solver_calls=on_calls,
            calls_saved=off_calls-on_calls, savings_fraction=1.-on_calls/off_calls,
            off_wall_s=off_s, on_wall_s=on_s, seed_fit_s=fit_s, calibration_s=calibration_s,
            on_with_fit_s=cold_s,
            on_over_off=on_s/off_s, wall_savings_fraction=1.-on_s/off_s,
            wall_savings_including_fit=1.-cold_s/off_s,
            **scores, full_t3=t3, frozen=decision_counts(frozen, safe),
            n_updates=len(events), bank_growth=sum(t["bank_after"]-t["n_train"] for t in group),
            mean_sigma_before=mean_of(e["before_sigma"] for e in events),
            mean_sigma_after=mean_of(e["after_sigma"] for e in events),
            sigma_decreased=sum(e["after_sigma"] < e["before_sigma"] for e in events),
            probe_mae_decreased=sum(e["heldout_mae_after"] < e["heldout_mae_before"] for e in events),
            probe_mae_increased=sum(e["heldout_mae_after"] > e["heldout_mae_before"] for e in events),
            probe_mae_initial=mean_of(t["probe_mae_initial"] for t in group),
            probe_mae_final=mean_of(t["probe_mae_final"] for t in group),
            probe_mae_before=mean_of(e["heldout_mae_before"] for e in events),
            probe_mae_after=mean_of(e["heldout_mae_after"] for e in events),
            abstention_rate_curve=by_step, engineering_release=False)
    return dict(pooled=aggregate(streams), by_bridge={t["bridge_id"]: aggregate([t]) for t in streams})


def csv_bytes(rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def lobo_rows(lobo):
    """Per-holdout and pooled metrics. A missing denominator gives a blank rate."""
    rows = []
    report = lobo["report"]
    def add(name, bridge, metrics, n, train_count, train_ids):
        channels = [k for k in RESPONSE_CHANNELS if k in metrics["channel_mae"]]
        for ch in (*channels, "pooled"):
            if ch == "pooled":
                scores = {k: metrics["pooled_"+k] for k in ("mae", "rmse", "r2", "picp_95")}
                safety = {k: metrics[k] for k in ("unsafe_count", "safe_pass_count",
                                                 "unsafe_false_pass_count", "unsafe_false_pass_rate")}
            else:
                scores = {k: metrics["channel_"+k][ch] for k in ("mae", "rmse", "r2", "picp_95")}
                safety = {k: metrics["channel_safety"][ch][k] for k in ("unsafe_count", "safe_pass_count",
                          "unsafe_false_pass_count", "unsafe_false_pass_rate")}
            if not safety["unsafe_count"]:
                safety = dict(safety, unsafe_false_pass_rate=None)
            rows.append(dict(model=name, held_out_bridge=bridge, channel=ch, n_test=n, n_train=train_count,
                             train_bridges="|".join(train_ids), **scores, **safety, engineering_release=False))
    for name in MODELS:
        add(name, "ALL", report["model_summaries"][name], report["n_observations"], "", [])
    for fold, trace in zip(report["fold_metrics"], lobo["traces"], strict=True):
        add(fold["model_name"], fold["held_out_bridge_id"],
            dict(fold, channel_safety=trace["channel_safety"]), fold["n_test"], fold["n_train"],
            fold["train_bridge_ids"])
    return rows


def ablation_rows(summary):
    rows = []
    for b, s in [("ALL", summary["pooled"]), *sorted(summary["by_bridge"].items())]:
        flat = {k: s[k] for k in sorted(s) if k not in ("full_t3", "frozen", "abstention_rate_curve")}
        for block in ("full_t3", "frozen"):
            flat.update({block+"_"+k: v for k, v in sorted(s[block].items())})
        rows.append(dict(bridge_id=b, **flat, abstention_rate_curve="|".join(
            f"{v:.9g}" for v in s["abstention_rate_curve"])))
    return rows
