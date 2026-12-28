"""LOBO fits and paired, freshly solved screening trials. No cost-per-call surrogate."""
from __future__ import annotations

from pathlib import Path
import json
import platform
from time import perf_counter

import numpy as np
import scipy

from ..lobo_benchmark import (run_lobo_benchmark, training_receipt, training_signature,
                              validate_lobo_split)
from ..modal_pigp import ModalSpacePIGP
from ..protocol import (BENCH, FILES, MODELS, ONLINE, POLICY, TARGETS, ablation_rows, csv_bytes,
                        lobo_rows, panel_summary, policy, probe_error, protocol_hash, source_hashes, stream_split,
                        summarize_doe, summarize_streams, trial_name)
from ..schema import (DEFAULT_SAFETY_LIMITS, canonical_sha256, require, seal_payload,
                      verify_seal)
from ..screening_active import TwoStageSafetyScreener
from ..study_data import BRIDGES, HEAD, digest, json_bytes, pack_repeat, publish, verify_doe


def _fit_receipt(model, train):
    """Record the actual training scaler and verify each optimizer's input matrix."""
    receipt = training_receipt(model, train)
    if hasattr(model, "prior_scale"):
        receipt.update(prior_gain=model.prior_scale.gain.tolist(), prior_offset=model.prior_scale.offset.tolist())
    gps = list(model.state_gps if isinstance(model, ModalSpacePIGP) else getattr(model, "_gps", []))
    if gps:
        receipt["ard"] = [dict(lengthscales=gp.lengthscales.tolist(), signal=gp._signal_std,
                               noise=gp._noise_std, loo_scale=gp._loo_scale) for gp in gps]
    if hasattr(model, "_trees"):
        receipt.update(bagged_cart_trees=len(model._trees), bootstrap_seed=model.seed)
    if hasattr(model, "selected_alpha"):
        receipt["ridge_alpha"] = model.selected_alpha
    if hasattr(model, "_residual_rmse"):
        receipt["training_rmse"] = model._residual_rmse.tolist()
    return receipt


def benchmark(observations):
    traces = []
    def record(fold, model, train, preds, inner, ev, calibration_s):
        trace = dict(model_name=fold.model_name, bridge_id=fold.held_out_bridge_id,
                     fit=_fit_receipt(model, train), inner=inner, calibration_s=calibration_s,
                     predictions=[p.to_dict() for p in preds], channel_safety=ev["channel_safety"],
                     engineering_release=False)
        traces.append(trace)
        print(f"LOBO {len(traces)}/{len(BRIDGES)*len(MODELS)} {fold.held_out_bridge_id} "
              f"{fold.model_name} n_train={len(train)}", flush=True)
    started = perf_counter()
    report = run_lobo_benchmark(observations, model_names=MODELS, fold_recorder=record, **BENCH)
    return dict(settings=BENCH, report=report.to_dict(), traces=traces,
                wall_s=perf_counter()-started, engineering_release=False)


def _receipt(rec, obs):
    """The second arm never receives the first arm's solution or a cached observation."""
    return dict(observation_id=obs.observation_id, physics_sha256=obs.physics_sha256,
                load_sha256=rec["load_sha256"], structural_graph_sha256=rec["structural_graph_sha256"],
                descriptors_sha256=canonical_sha256(obs.descriptors), record_sha256=rec["payload_sha256"],
                fresh_record_zlib_b64=pack_repeat(rec),
                solver_converged=obs.solver_converged, zero_clash_verified=obs.zero_clash_verified,
                internal_mm3=rec["clash_guard"]["internal_mm3"], bridge_mm3=rec["clash_guard"]["bridge_mm3"],
                responses=obs.response_dict(), t3_verified=rec["t3_verified"],
                governing_state=rec["modal_state"]["governing_state"], solve_seconds=rec["solve_seconds"],
                engineering_release=False)


def _run_off(bridge, obs_id, recipe):
    from . import doe
    start = perf_counter()
    prepared = doe.prepare(bridge, recipe)
    rec, obs = doe.solve(prepared, recipe, obs_id)
    return _receipt(rec, obs), perf_counter()-start


def _run_on(bridge, obs_id, recipe, screener, probes):
    from . import doe
    start = perf_counter()
    prepared = doe.prepare(bridge, recipe)
    spec, cap, data, descriptors = prepared
    candidate = dict(bridge_id=bridge, observation_id=obs_id, descriptors=descriptors,
                     topology_family=doe.t3_physics.topology_family(spec),
                     over_mass_cap=bool(data[3]["kg"] > cap), stress_limit_mpa=250.)
    calls = []
    def callback(query):
        require(not calls and query is candidate, "unexpected solver request")
        rec, obs = doe.solve(prepared, recipe, obs_id)
        require(obs.physics_sha256 == data[-1] and obs.is_admissible_for_training(), "invalid callback")
        calls.append(_receipt(rec, obs))
        return obs
    telemetry = {}
    decision = screener.screen_and_step(candidate, solver_callback=callback, heldout_probe=probes,
                                       trace=telemetry)
    elapsed = perf_counter()-start
    require(len(calls) == int(decision.solver_invoked) == int(decision.observation_admitted),
            "solver/admission discrepancy")
    step = dict(observation_id=obs_id, decision=decision.to_dict(), on_wall_s=elapsed,
                on=calls[0] if calls else None, bank_size=screener.surrogate.bank_size,
                abstention_rate=screener.current_abstention_rate, telemetry=telemetry,
                query_sha256=canonical_sha256(candidate), engineering_release=False)
    if calls:
        step["event"] = screener.evolution_events[-1].to_m4_facade_dict()
    return step


def _probe_snapshot(model, probes):
    pred = model.predict_batch([o.descriptors for o in probes], include_damping_sensitivity=False)
    return {o.observation_id: p.mean for o, p in zip(probes, pred, strict=True)}


def run_stream(bridge, observations, recipes, calibration):
    """Independent seed bank per bridge. No label enters a decision before its own callback."""
    train, stream, probe = stream_split(observations, bridge)
    train_bridges, test_bridges = validate_lobo_split(train, stream+probe)
    require(test_bridges == (bridge,) and len(train_bridges) == 13, "screening group leakage")
    require(calibration["training_sha256"] == training_signature(train), "foreign calibration")
    start = perf_counter()
    model = ModalSpacePIGP(**ONLINE)
    screener = TwoStageSafetyScreener(surrogate=model, trial_id=trial_name(bridge), **policy(len(train)))
    require(screener.seed_bank(train) == len(train), "ineligible or duplicate seed")
    model.set_calibration_multipliers(calibration["multipliers"])
    fit_s = perf_counter()-start
    fit = _fit_receipt(model, train)
    initial = _probe_snapshot(model, probe)
    # A second, prediction-only control holds the initial bank frozen. Its
    # implied callback count is reported separately from the two timed arms.
    frozen = model.predict_batch([o.descriptors for o in stream])
    frozen_actions = [screener.classify_prediction(p)[0] for p in frozen]
    steps = []
    for idx, item in enumerate(stream):
        oid = item.observation_id
        recipe = recipes[oid]
        # Counterbalance warming and transient machine load. An OFF result
        # is retained by the audit layer and is never passed into _run_on.
        off_first = (idx + BRIDGES.index(bridge)) % 2 == 0
        if off_first:
            off, off_s = _run_off(bridge, oid, recipe)
        step = _run_on(bridge, oid, recipe, screener, probe)
        if not off_first:
            off, off_s = _run_off(bridge, oid, recipe)
        frozen_action = frozen_actions[idx]
        if frozen_action == "SAFE_PASS" and recipes.over_mass(oid):
            frozen_action = "ABSTAIN_OOD"
        step.update(off=off, off_wall_s=off_s, off_first=off_first, frozen_action=frozen_action,
                    frozen_prediction=frozen[idx].to_dict())
        steps.append(step)
        print(f"Paired {bridge} {idx+1}/{len(stream)} {oid} completed", flush=True)
    require(not screener.rejected_observations, "unverified online admission")
    final = _probe_snapshot(model, probe)
    trial = dict(bridge_id=bridge, n_train=len(train), train_bridges=list(train_bridges),
                 seed_fit=fit, seed_fit_s=fit_s, calibration_s=calibration["seconds"],
                 policy=policy(len(train)), multipliers=calibration["multipliers"],
                 probe_ids=[o.observation_id for o in probe], probe_initial=initial, probe_final=final,
                 probe_mae_initial=probe_error(initial, probe), probe_mae_final=probe_error(final, probe),
                 steps=steps, bank_after=model.bank_size, engineering_release=False)
    trial["payload_sha256"] = seal_payload(trial)
    return trial


class Prescriptions(dict):
    """Allowlist only pre-solve information; no truth fields in the query store."""
    def __init__(self, records):
        super().__init__((r["observation_id"], r["recipe"]) for r in records)
        self._over = {r["observation_id"] for r in records if r["mass_kg"] > r["mass_cap_kg"]}

    def over_mass(self, oid):
        return oid in self._over


def _calibrations(lobo):
    # Each entry depends exclusively on the 13 training groups for this fold.
    return {fold["held_out_bridge_id"]: dict(training_sha256=trace["fit"]["input_sha256"],
                                             multipliers=fold["calibration_multipliers"],
                                             seconds=trace["calibration_s"])
            for fold, trace in zip(lobo["report"]["fold_metrics"], lobo["traces"], strict=True)
            if fold["model_name"] == "ModalSpacePIGP"}


def run_study(folder, payload, *, resume):
    from ..report import report_text
    from ..audit import transfer_controls, verify_lobo, verify_offline, verify_streams
    observations, worst = verify_doe(payload)
    recipes = Prescriptions(payload["records"])
    sources = source_hashes()
    numerical_sources = {k: v for k, v in sources.items()
                         if Path(k).name not in {"audit.py", "report.py", "run_l4_surrogate_verify.py"}}
    checkpoint = folder / "l4_b_study.partial.json"
    signature = canonical_sha256([payload["ledger_sha256"], numerical_sources, BENCH, POLICY, ONLINE])
    if resume and checkpoint.is_file():
        stage = json.loads(checkpoint.read_bytes())
        require(stage["study_hash"] == signature and stage["engineering_release"] is False
                and verify_seal(stage), "stale or damaged study checkpoint")
    else:
        stage = dict(study_hash=signature, lobo=benchmark(observations), streams=[], engineering_release=False)
    def save_stage():
        stage["payload_sha256"] = seal_payload(stage)
        publish(checkpoint, json_bytes(stage))
    save_stage()
    lobo, streams = stage["lobo"], stage["streams"]
    require([s["bridge_id"] for s in streams] == list(BRIDGES[:len(streams)]), "stream sequence")
    # Fail at the boundary where a bad receipt is first detectable. Keep the
    # sealed checkpoint so a reporting issue never requires another analysis.
    audits = verify_lobo(lobo, observations)
    print("All held-out prediction and calibration ledgers verified", flush=True)
    cals = _calibrations(lobo)
    if streams:
        verify_streams(streams, observations, payload["records"], audits, bridges=BRIDGES[:len(streams)])
    for b in BRIDGES[len(streams):]:
        streams.append(run_stream(b, observations, recipes, cals[b]))
        save_stage()
        verify_streams(streams[-1:], observations, payload["records"], audits, bridges=(b,))
        print(f"Paired screening verified for {b}", flush=True)
    events = [s["event"] for t in streams for s in t["steps"] if "event" in s]
    summary = summarize_streams(streams, payload["records"])
    evidence = dict(schema="L4-B-REAL-1", head=HEAD, engineering_release=False, sources=sources,
                    protocol_sha256=protocol_hash(sources),
                    runtime=dict(python=platform.python_version(), numpy=np.__version__,
                                 scipy=scipy.__version__, workers=1, native_launches=0),
                    limits=DEFAULT_SAFETY_LIMITS.to_dict(), targets=TARGETS, online=ONLINE, policy=POLICY,
                    doe=summarize_doe(payload, worst), transfer_controls=transfer_controls(observations),
                    lobo=lobo, streams=streams, ablation=summary,
                    panel=panel_summary(events))
    files = dict(lobo=csv_bytes(lobo_rows(lobo)), ablation=csv_bytes(ablation_rows(summary)),
                 events=json_bytes(events), report=report_text(evidence).encode("utf-8"))
    hashes = {FILES[k]: digest(v) for k, v in files.items()}
    hashes[FILES["doe"]] = digest((folder/FILES["doe"]).read_bytes())
    evidence["artifacts_sha256"] = hashes
    evidence["payload_sha256"] = seal_payload(evidence)
    for key, raw in files.items():
        publish(folder/FILES[key], raw)
    publish(folder/FILES["evidence"], json_bytes(evidence))
    result = verify_offline(folder)
    if checkpoint.is_file() and not checkpoint.is_symlink():
        checkpoint.unlink()
    return result
