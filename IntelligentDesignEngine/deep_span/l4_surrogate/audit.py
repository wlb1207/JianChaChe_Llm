"""Read-only Wave 1B replay. No optimizer, CAD system or structural solver is run."""
from __future__ import annotations

from dataclasses import fields
import json
import math
from pathlib import Path

import numpy as np

from .lobo_benchmark import (_evaluate_predictions, calibration_split, training_signature,
                             validate_lobo_split)
from .protocol import (BENCH, FILES, MODELS, ONLINE, POLICY, TARGETS, ablation_rows, csv_bytes,
                       lobo_rows, panel_summary, policy, probe_error, protocol_hash, source_hashes, stream_split,
                       summarize_doe, summarize_streams, trial_name)
from .schema import (DEFAULT_SAFETY_LIMITS as LIMITS, BASE_RESPONSE_CHANNELS as CHANNELS, SUPPORT_CHANNELS,
                     EvolutionEvent, LoboBenchmarkReport, LoboFoldMetrics, ScreeningDecision,
                     SurrogatePrediction, canonical_sha256, gate_sigma, require,
                     validate_sha256, verify_seal)
from .spectral_prior import (DESCRIPTOR_NAMES, EulerTimoshenkoSpectralPrior,
                             descriptors_to_matrix, prior_response_matrix)
from .study_data import (BRIDGES, DOCS, HEAD, N_WALKING, digest, ingest, json_bytes,
                         recorded_gate, unpack_repeat, verify_doe)

MODAL = "ModalSpacePIGP"

# Published L4-B-REAL-1 campaign. The seal commits to *all* source digests,
# thresholds, observations, predictions, timings and artifact digests. Never
# accept an edited/resealed campaign under the historical replay exception.
_WAVE1B_SEAL = "b9f9c4b2b8189d2fa820d43675b66a6a86c78e45f3715de6970aeccbcc533d53"


def transfer_controls(observations, *, check_reference=False):
    """Two loss-of-information checks on exactly the reference drive grid.

    Neither control supplies a training label, model input or safety decision.
    """
    base = np.linspace(1.35, 3.30, 7801)
    worst = {}
    summary = {k: dict(n=0, above_one_percent=0, max_relative=0., worst=None)
               for k in ("mode_envelope", "six_modes")}
    for o in observations:
        f, z, y = (np.asarray(a) for a in o.transfer_coordinates())
        w = np.unique(np.r_[base, f[(f >= 1.35) & (f <= 3.30)]])[:, None]
        maxima = np.array([o.participation_z, o.participation_y]) ** 2
        residues = np.vstack((z, y)) ** 2
        squared = w*w
        delta = f*f-squared
        for pct in (1., 2., 3.):
            H = -squared / (delta+2j*(pct/100.)*w*f)
            envelope = np.abs(H @ maxima.T).max(0)
            truncated = np.abs(H[:, :6] @ residues[:, :6].T).max(0).reshape(2, 2).max(1)
            if check_reference:
                # Reuse the same transfer array, independently of the public
                # prediction routine tested for each actual solve at run time.
                full = np.abs(H @ residues.T).max(0).reshape(2, 2).max(1)
            for j, axis in enumerate("zy"):
                truth = getattr(o, "broadband_"+axis+"_by_damping")[str(pct)]
                if check_reference:
                    key = axis.upper()+str(pct)
                    error = abs(float(full[j])-truth)/max(1e-12, truth)
                    require(error < 1e-10, o.observation_id + " transfer mismatch " + key)
                    worst[key] = max(worst.get(key, 0.), error)
                for name, values in (("mode_envelope", envelope), ("six_modes", truncated)):
                    err = abs(float(values[j])-truth)/max(1e-12, truth)
                    s = summary[name]
                    s["n"] += 1
                    s["above_one_percent"] += int(err > 0.01)
                    if err > s["max_relative"]:
                        s.update(max_relative=err, worst=[o.observation_id, axis.upper(), pct])
    return (summary, worst) if check_reference else summary


def _same(actual, expected, label, *, rtol=1e-10, atol=1e-12):
    """Strict structure and counts. Tolerate floating summation order only."""
    if type(expected) is dict:
        require(type(actual) is dict and actual.keys() == expected.keys(), label + " keys")
        for k, v in expected.items():
            _same(actual[k], v, label + "." + k, rtol=rtol, atol=atol)
    elif isinstance(expected, (list, tuple)):
        require(isinstance(actual, (list, tuple)) and len(actual) == len(expected), label + " length")
        for a, b in zip(actual, expected, strict=True):
            _same(a, b, label, rtol=rtol, atol=atol)
    elif isinstance(expected, (float, np.floating)):
        require(type(actual) in (float, int) and math.isclose(actual, expected, rel_tol=rtol,
                                                           abs_tol=atol), label)
    else:
        require(type(actual) is type(expected) and actual == expected, label)


def _guard(value):
    if isinstance(value, dict):
        if "engineering_release" in value:
            require(value["engineering_release"] is False, "engineering_release must be false")
        for child in value.values():
            _guard(child)
    elif isinstance(value, list):
        for child in value:
            _guard(child)


def _support(X, Q):
    sd = X.std(axis=0)
    scale = np.where(sd > 1e-9, sd, 1.)
    squared = (((Q[:, None] - X[None]) / scale)**2).sum(axis=2)
    return np.sqrt(np.min(squared, axis=1) / max(1, np.count_nonzero(sd > 1e-9)))


def _prior_checks(X, train, *, historical=False):
    """Reconstruct both affine calibrations from the prescribed training set alone."""
    n = len(train[0].hz)
    prior = EulerTimoshenkoSpectralPrior(n_modes=n)
    response = prior_response_matrix(prior, X)
    targets = np.array([[o.response_dict()[k] for k in CHANNELS] for o in train])
    state = prior.predict_batch(X)
    template = np.column_stack((np.log(state.hz), state.participation_z, state.participation_y,
                                np.log(state.stress_mpa), np.log(state.live_deflection_ratio),
                                np.log(state.lambda_cr), np.zeros((len(train), 2*n))))
    if historical:
        coordinates = [o.transfer_coordinates() for o in train]
    else:
        from .modal_tracking import ModalBranchTracker
        tracker = ModalBranchTracker.fit(train, n)
        coordinates = [tracker.align(o) for o in train]
    hz, z, y = zip(*coordinates, strict=True)
    parts = (np.abs(z), np.abs(y))
    modal = np.column_stack((np.log(hz), *(p.mean(axis=1) for p in parts),
                             np.log(targets[:, [0, 1, 4]]), *((p[:, 0]-p[:, 1])/2 for p in parts)))
    values = {"RawSpectralPriorModel": dict(training_rmse=np.sqrt(((targets-response)**2).mean(0)))}
    for name, A, B in (("DirectPIGPModel", response, targets), (MODAL, template, modal)):
        x, y = A-A.mean(0), B-B.mean(0)
        gain = np.maximum(0., (x*y).sum(0)/np.maximum((x*x).sum(0), 1e-12))
        values[name] = dict(prior_gain=gain, prior_offset=B.mean(0)-gain*A.mean(0))
    return values


def _scaler(name, fit, train, X):
    sd = X.std(axis=0)
    require(fit["n_train"] == len(train) and fit["input_sha256"] == training_signature(train)
            and fit["feature_names"] == list(DESCRIPTOR_NAMES), "training inventory")
    _same(fit["feature_mean"], X.mean(0).tolist(), "feature mean")
    _same(fit["feature_scale"], np.where(sd > 1e-9, sd, 1.).tolist(), "feature scale")
    n_support = sum(all(getattr(o, k) is not None for o in train) for k in SUPPORT_CHANNELS)
    n_ard = {MODAL: 5*len(train[0].hz)+3+n_support, "PureGPModel": 5, "DirectPIGPModel": 5}.get(name, 0)
    require(fit["n_ard"] == n_ard, "ARD fit count")


def _fit(name, fit, train, X, prior):
    _scaler(name, fit, train, X)
    for key, expected in prior.get(name, {}).items():
        _same(fit[key], expected.tolist(), name + " " + key, rtol=1e-8, atol=1e-10)
    require(len(fit.get("ard", [])) == fit["n_ard"], "ARD output count")
    for gp in fit.get("ard", []):
        require(len(gp["lengthscales"]) == X.shape[1] and min(gp["lengthscales"]) > 0
                and gp["signal"] > 0 and gp["noise"] > 0 and 1 <= gp["loo_scale"] <= 1.85,
                "invalid ARD parameters")
    if name == "RandomForestModel":
        require(fit["bagged_cart_trees"] == BENCH["rf_estimators"] and fit["bootstrap_seed"] == BENCH["seed"],
                "random forest audit")
    elif name == "RidgePolyModel":
        require(fit["ridge_alpha"] in (0.05, 0.25, 1., 4., 16., 64.), "ridge grid")


def _calibration(trace, fold, train):
    """Verify all inner IDs, fit/validation hashes and 95th percentile scaling."""
    require(trace["calibration_s"] > 0, "missing calibration time")
    groups = calibration_split(fold["train_bridge_ids"], BENCH["max_inner_groups"])
    channels = CHANNELS
    if fold["model_name"] == MODAL and all(not o.unobserved_channels for o in train):
        channels += SUPPORT_CHANNELS
    residuals = []
    require(len(groups) == len(trace["inner"]), "inner fold count")
    for inner, group in zip(trace["inner"], groups, strict=True):
        fit = [o for o in train if o.bridge_id not in group]
        valid = [o for o in train if o.bridge_id in group]
        fit_ids, val_ids = validate_lobo_split(fit, valid)
        require(inner["fit_bridges"] == list(fit_ids) and inner["validation_bridges"] == list(val_ids)
                and inner["fit_sha256"] == training_signature(fit)
                and inner["validation_sha256"] == training_signature(valid)
                and fold["held_out_bridge_id"] not in fit_ids+val_ids, "inner group leakage")
        _scaler(fold["model_name"], inner["scaler"], fit,
                descriptors_to_matrix([o.descriptors for o in fit]))
        z = np.asarray(inner["residual_z"], dtype=float)
        means, std = (np.asarray(inner[k], dtype=float) for k in ("validation_mean", "validation_std"))
        truth = np.array([[o.response_dict()[k] for k in channels] for o in valid])
        require(z.shape == means.shape == std.shape == truth.shape and np.min(std) >= 0
                and np.isfinite(z).all() and np.min(z) >= 0
                and np.allclose(z, abs(truth-means) / np.maximum(std, 1e-9), atol=1e-12, rtol=1e-12),
                "calibration residuals")
        residuals.append(z)
    residuals = np.vstack(residuals)
    require(len(residuals) == len(train), "inner validation count")
    q = np.quantile(residuals, 0.95, axis=0, method="higher")
    mult = dict(zip(channels, np.clip(q/1.96, 1., 3.5).tolist(), strict=True))
    _same(fold["calibration_multipliers"], mult, "training-only calibration")


def _prediction(raw, name, distance, obs=None, *, historical=False):
    require(verify_seal(raw), "prediction seal")
    p = SurrogatePrediction(**raw)
    require(p.model_name == name, "prediction model")
    if obs is not None:
        require((p.bridge_id, p.observation_id, p.topology_family)
                == (obs.bridge_id, obs.observation_id, obs.topology_family), "prediction alignment")
    scales = LIMITS.as_channel_dict(obs.stress_limit_mpa if obs is not None else None)
    sigma = max(gate_sigma(k, p.mean[k], p.std[k], scales[k]) for k in p.mean)
    _same(p.normalized_sigma, sigma, "normalized sigma")
    _same(p.support_distance, distance, "training support")
    missing = p.unobserved_channels if name == MODAL and not historical else ()
    expected_flags = [f"UNOBSERVED:{ch}" for ch in missing]
    if distance > 1.85:
        expected_flags.append("support_distance_ood")
    require(list(p.ood_flags) == expected_flags, "OOD flags")
    if name == MODAL:
        require(p.modal_hz_mean and len(p.modal_hz_mean) == len(p.modal_hz_std) == N_WALKING
                and min(p.modal_hz_mean) > 0 and min(p.modal_hz_std) >= 0, "posterior modes")
        if missing:
            require(p.p_safe == 0., "unobserved channel cannot certify safety")
        else:
            require(p.p_safe <= min(p.channel_p_safe.values()) + 1e-12 and
                    p.p_safe >= 1.-sum(1.-v for v in p.channel_p_safe.values())-1e-12, "joint MC probability")
        for v in [*p.channel_p_safe.values(), p.p_safe]:
            require(math.isclose(v*ONLINE["n_mc_samples"], round(v*ONLINE["n_mc_samples"]), abs_tol=1e-9),
                    "MC resolution")
    else:
        _same(p.p_safe, math.prod(p.channel_p_safe.values()), "Gaussian joint probability")
        for k in CHANNELS:
            _same(p.q025[k], p.mean[k]-1.96*p.std[k], "lower interval")
            _same(p.q975[k], p.mean[k]+1.96*p.std[k], "upper interval")
            a = (p.mean[k]-scales[k]) / p.std[k]
            _same(p.channel_p_safe[k], 0.5*math.erfc((-a if k == "lambda_cr" else a)/math.sqrt(2.)),
                  "Gaussian tail")
    return p


def _metrics(observations, predictions, *, historical):
    return _evaluate_predictions(observations, predictions, limits=LIMITS,
                                 historical_five=historical,
                                 p_safe_threshold=BENCH["p_safe_threshold"],
                                 sigma_ood_threshold=BENCH["sigma_ood_threshold"])


def verify_lobo(lobo, observations, *, historical=False):
    report = lobo["report"]
    require(lobo["settings"] == BENCH and lobo["wall_s"] > 0 and verify_seal(report, "report_sha256"),
            "LOBO report settings or seal")
    LoboBenchmarkReport(**report)
    require(report["bridge_ids"] == sorted(BRIDGES) and report["model_names"] == list(MODELS)
            and report["benchmark_id"] == BENCH["benchmark_id"]
            and report["validation_protocol"] == "group_by_bridge_LOBO"
            and report["n_observations"] == len(observations)
            and report["dataset_sha256"] == canonical_sha256([o.physics_sha256 for o in observations]),
            "LOBO dataset or model mismatch")
    folds = report["fold_metrics"]
    require(len(folds) == len(lobo["traces"]) == len(MODELS)*len(BRIDGES), "fold count")
    pooled = {name: [] for name in MODELS}
    actual, calibrations = [], {}
    i = 0
    for bridge in sorted(BRIDGES):
        train = [o for o in observations if o.bridge_id != bridge]
        test = [o for o in observations if o.bridge_id == bridge]
        train_ids, test_ids = validate_lobo_split(train, test)
        require(test_ids == (bridge,) and len(train_ids) == len(BRIDGES)-1, "outer group leakage")
        X = descriptors_to_matrix([o.descriptors for o in train])
        distances = _support(X, descriptors_to_matrix([o.descriptors for o in test]))
        prior = _prior_checks(X, train, historical=historical)
        actual.extend(test)
        for name in MODELS:
            fold, trace = folds[i], lobo["traces"][i]
            i += 1
            LoboFoldMetrics(**fold)
            require(verify_seal(fold) and fold["model_name"] == trace["model_name"] == name
                    and fold["held_out_bridge_id"] == trace["bridge_id"] == bridge
                    and fold["n_train"] == len(train) and fold["n_test"] == len(test)
                    and fold["train_bridge_ids"] == list(train_ids), "outer fold identity")
            _fit(name, trace["fit"], train, X, prior)
            _calibration(trace, fold, train)
            pred = [_prediction(p, name, d, o, historical=historical)
                    for p, d, o in zip(trace["predictions"], distances, test, strict=True)]
            if name == MODAL:
                calibrations[bridge] = (trace, fold)
            pooled[name].extend(pred)
            expected = _metrics(test, pred, historical=historical)
            _same(trace["channel_safety"], expected.pop("channel_safety"), "per-fold channel safety")
            _same({k: fold[k] for k in expected}, expected, "per-fold metrics")
    require(len(actual) == len(observations), "incomplete outer testing")
    for name in MODELS:
        expected = dict(**_metrics(actual, pooled[name], historical=historical),
                        n_observations=len(actual), n_folds=len(BRIDGES),
                        engineering_release=False)
        _same(report["model_summaries"][name], expected, "pooled " + name)
    return calibrations


def _classify(p, over_mass, bank, settings, *, historical=False):
    """Independently replay the two-stage decision *before* looking at a receipt."""
    if not historical and p.unobserved_channels:
        return "ABSTAIN_OOD", [f"UNOBSERVED:{ch}" for ch in p.unobserved_channels]
    ready = bank >= settings["min_bank_for_decision"]
    sigma, distance = settings["sigma_ood_threshold"], settings["support_distance_threshold"]
    if (ready and p.p_safe >= settings["p_safe_pass_threshold"] and p.normalized_sigma <= sigma
            and p.support_distance <= distance):
        if over_mass:
            return "ABSTAIN_OOD", ["presolve_mass_cap_exceeded"]
        return "SAFE_PASS", ["p_safe_ge_threshold", "sigma_within_ood_bound", "in_domain_support"]
    if (ready and p.p_unsafe >= settings["p_unsafe_prune_threshold"]
            and p.normalized_sigma <= settings["prune_sigma_multiplier"]*sigma
            and p.support_distance <= 1.5*distance):
        return "SAFE_PRUNE", ["p_unsafe_ge_prune_threshold", "probabilistic_screen"]
    reasons = []
    if not ready:
        reasons.append("insufficient_bank_size")
    if p.normalized_sigma > sigma:
        reasons.append("predictive_sigma_above_ood_threshold")
    if p.support_distance > distance:
        reasons.append("support_distance_ood")
    if p.p_safe < settings["p_safe_pass_threshold"] and p.p_unsafe < settings["p_unsafe_prune_threshold"]:
        reasons.append("ambiguous_safety_probability")
    return "ABSTAIN_OOD", reasons or ["conservative_abstention_fallback"]


def _receipt(result, r, obs, wall, seen):
    require(result["solver_converged"] is True and result["zero_clash_verified"] is True
            and result["internal_mm3"] == result["bridge_mm3"] == 0.
            and result["t3_verified"] is r["t3_verified"]
            and 0 < result["solve_seconds"] <= wall, "invalid solver receipt")
    for k in ("observation_id", "physics_sha256", "load_sha256", "structural_graph_sha256"):
        require(result[k] == r[k], "foreign solver " + k)
    require(result["descriptors_sha256"] == canonical_sha256(obs.descriptors), "solver descriptors")
    validate_sha256(result["record_sha256"])
    require(result["record_sha256"] not in seen, "duplicate solver receipt or reused DOE solve")
    seen.add(result["record_sha256"])
    fresh = unpack_repeat(result["fresh_record_zlib_b64"], r)
    require(result["record_sha256"] == fresh["payload_sha256"] and verify_seal(fresh)
            and fresh["engineering_release"] is False and fresh["solve_seconds"] == result["solve_seconds"]
            and fresh["clash_guard"] == r["clash_guard"] and fresh["geometry_flags"] == r["geometry_flags"]
            and fresh["t3_verified"] is result["t3_verified"]
            and set(fresh["t3_failures"]) == set(r["t3_failures"])
            and fresh["mechanically_safe"] is r["mechanically_safe"]
            and fresh["stability"]["passed"] and fresh["clearance"]["clearance_pass"],
            "repeat record identity, geometry or timing")
    _guard(fresh)
    _same(fresh["t3_ratios"], r["t3_ratios"], "repeat T3 utilization", rtol=1e-6, atol=1e-8)
    other, = ingest([fresh])
    state = fresh["modal_state"]
    kg = state["consistent_kg_audit"]
    roots, labels = kg["evaluated_lambda_cr"], kg["evaluated_state_labels"]
    require(other.is_admissible_for_training() and other.observation_id == obs.observation_id
            and other.physics_sha256 == obs.physics_sha256 and other.bridge_id == obs.bridge_id
            and fresh["load_sha256"] == r["load_sha256"]
            and fresh["structural_graph_sha256"] == r["structural_graph_sha256"]
            and other.response_dict() == result["responses"] and recorded_gate(other) is r["mechanically_safe"]
            and len(roots) == len(set(labels)) == 24 and other.lambda_cr == min(roots)
            and result["governing_state"] == state["governing_state"] == labels[roots.index(min(roots))],
            "repeat response seal or state mismatch")
    _same(result["responses"], obs.response_dict(), "repeat solve", rtol=1e-6, atol=1e-8)


def _event(step, obs, before, bank, rate, probes, last_probe, settings, *, historical):
    ev = step["event"]
    obj = EvolutionEvent(**{f.name: ev[f.name] for f in fields(EvolutionEvent)})
    require(verify_seal(obj) and ev == obj.to_m4_facade_dict(), "evolution event seal/projection")
    telemetry = step["telemetry"]
    after = _prediction(telemetry["posterior"], MODAL, 0., historical=historical)
    _same(telemetry["probe_before"], last_probe, "probe continuity")
    key = canonical_sha256([trial_name(obs.bridge_id), obs.physics_sha256, bank])[:16]
    status = "EVOLVED_IN_DOMAIN"
    if (not historical and after.unobserved_channels) or after.normalized_sigma > settings["sigma_ood_threshold"]:
        status = "ABSTAIN_OOD"
    elif bank < settings["min_bank_for_evolved"] or rate > settings["evolved_abstention_cap"]:
        status = "CALIBRATING"
    require(obj.status == status and obj.error_scope == "heldout_probe_mae"
            and obj.bridge_id == obs.bridge_id and obj.topology_family == obs.topology_family
            and obj.verified_physics_sha256 == obs.physics_sha256
            and obj.trigger_reason == step["decision"]["reasons"]
            and obj.zero_clash_verified and obj.solver_converged
            and obj.event_id == step["decision"]["evolution_event_id"] == "EV_"+key
            and obj.new_causal_memory_id == "CM_"+key and obj.bank_size_after == bank,
            "posterior admission or badge")
    def assimilation(prediction):
        limits = LIMITS.as_channel_dict(obs.stress_limit_mpa)
        truth = step["on"]["responses"]
        errors = [abs(prediction.mean[k]-truth[k])/(limits[k] or 1.) for k in CHANNELS+SUPPORT_CHANNELS
                  if k in prediction.mean and k in truth]
        return sum(errors)/len(errors)
    expected = dict(before_sigma=before.normalized_sigma, after_sigma=after.normalized_sigma,
                    p_safe_before=before.p_safe, p_safe_after=after.p_safe, abstention_rate=rate,
                    heldout_mae_before=probe_error(telemetry["probe_before"], probes),
                    heldout_mae_after=probe_error(telemetry["probe_after"], probes),
                    assimilated_mae_before=assimilation(before), assimilated_mae_after=assimilation(after))
    _same({k: ev[k] for k in expected}, expected, "evolution telemetry")
    return telemetry["probe_after"]


def _check_seed_prediction(pred, reference):
    # Same seed bank and MC seed in LOBO and frozen screening. Only the
    # sensitivity sweep and query metadata differ in the online arm.
    for key in ("mean", "std", "q025", "q975", "channel_p_safe", "p_safe",
                "modal_hz_mean", "modal_hz_std", "normalized_sigma"):
        _same(getattr(pred, key), reference[key], "pre-update " + key, rtol=1e-7, atol=1e-9)


def verify_streams(streams, observations, records, calibrations, *, bridges=BRIDGES, historical=False):
    require([s["bridge_id"] for s in streams] == list(bridges), "screening bridge inventory")
    indexed = {r["observation_id"]: r for r in records}
    seen = {r["payload_sha256"] for r in records}
    events = []
    for bridge, trial in zip(bridges, streams, strict=True):
        require(verify_seal(trial), "trial seal")
        train, stream, probes = stream_split(observations, bridge)
        training_bridges, held = validate_lobo_split(train, stream+probes)
        require(held == (bridge,) and trial["train_bridges"] == list(training_bridges)
                and len(training_bridges) == len(BRIDGES)-1 and trial["n_train"] == len(train)
                and trial["probe_ids"] == [o.observation_id for o in probes] and len(probes) == 2
                and len(trial["steps"]) == len(stream), "online train/query/probe split")
        settings = policy(len(train))
        trace, fold = calibrations[bridge]
        require(trial["policy"] == settings and trial["multipliers"] == fold["calibration_multipliers"]
                and trial["calibration_s"] == trace["calibration_s"] and trial["seed_fit_s"] > 0,
                "foreign policy or seed calibration")
        _same(trial["seed_fit"], trace["fit"], "seed fit", rtol=1e-7, atol=1e-9)
        reference = {p["observation_id"]: p for p in trace["predictions"]}
        last_probe = trial["probe_initial"]
        _same(last_probe, {p.observation_id: reference[p.observation_id]["mean"] for p in probes},
              "initial probes", rtol=1e-7, atol=1e-9)
        _same(trial["probe_mae_initial"], probe_error(last_probe, probes), "initial probe MAE")
        seed = descriptors_to_matrix([o.descriptors for o in train])
        bank, history = seed, []
        for i, (step, o) in enumerate(zip(trial["steps"], stream, strict=True), 1):
            oid, rec = o.observation_id, indexed[o.observation_id]
            over_mass = rec["mass_kg"] > rec["mass_cap_kg"]
            query = dict(bridge_id=bridge, observation_id=oid, descriptors=o.descriptors,
                         topology_family=o.topology_family, over_mass_cap=over_mass,
                         stress_limit_mpa=o.stress_limit_mpa)
            require(step["observation_id"] == oid and step["query_sha256"] == canonical_sha256(query)
                    and step["off_first"] is ((i-1+BRIDGES.index(bridge)) % 2 == 0)
                    and step["on_wall_s"] > 0, "paired candidate order or pre-solve query")
            x = descriptors_to_matrix([o.descriptors])
            frozen = _prediction(step["frozen_prediction"], MODAL, _support(seed, x)[0], historical=historical)
            _check_seed_prediction(frozen, reference[oid])
            require(step["frozen_action"] == _classify(frozen, over_mass, len(seed), settings, historical=historical)[0],
                    "frozen decision")
            d = step["decision"]
            pred = _prediction(d["prediction"], MODAL, _support(bank, x)[0], o, historical=historical)
            if len(bank) == len(seed):
                _check_seed_prediction(pred, reference[oid])
            decision = ScreeningDecision(**dict(d, prediction=pred))
            action, reasons = _classify(pred, over_mass, len(bank), settings, historical=historical)
            abstain = action == "ABSTAIN_OOD"
            history.append(abstain)
            window = history[-settings["abstention_window"]:]
            rate = sum(window)/len(window)
            key = canonical_sha256([trial_name(bridge), i, oid, action])[:16]
            require(verify_seal(decision) and decision.decision_id == "DEC_"+key
                    and decision.action == action and decision.reasons == reasons
                    and decision.observation_id == oid and decision.bridge_id == bridge
                    and decision.topology_family == o.topology_family and decision.rejection_reason is None
                    and decision.p_safe == pred.p_safe and decision.p_unsafe == pred.p_unsafe
                    and decision.predictive_sigma == pred.normalized_sigma
                    and decision.sigma_ood_threshold == settings["sigma_ood_threshold"]
                    and decision.solver_invoked is decision.observation_admitted is abstain
                    and (step["on"] is not None) == ("event" in step) == abstain
                    and step["abstention_rate"] == rate, "screening replay")
            _receipt(step["off"], rec, o, step["off_wall_s"], seen)
            if abstain:
                _receipt(step["on"], rec, o, step["on_wall_s"], seen)
                bank = np.vstack((bank, x))
                last_probe = _event(step, o, pred, len(bank), rate, probes, last_probe, settings,
                                    historical=historical)
                events.append(step["event"])
            else:
                require(decision.evolution_event_id is None and step["telemetry"] == {},
                        "update without a solve")
            require(step["bank_size"] == len(bank), "posterior bank count")
        require(trial["bank_after"] == len(bank), "final bank size")
        _same(trial["probe_final"], last_probe, "final probe continuity")
        _same(trial["probe_mae_final"], probe_error(last_probe, probes), "final probe MAE")
    require(len({e["event_id"] for e in events}) == len(events), "duplicate event")
    return events


def verify_offline(folder=DOCS, *, require_current_sources=False):
    """Verify published evidence. Report source drift separately from historical replay."""
    from .report import report_text
    folder = Path(folder)
    files = {k: (folder/name).read_bytes() for k, name in FILES.items()}
    evidence = json.loads(files["evidence"])
    require(evidence["schema"] == "L4-B-REAL-1" and evidence["head"] == HEAD
            and evidence["engineering_release"] is False and verify_seal(evidence), "evidence seal or origin")
    historical = evidence["payload_sha256"] == _WAVE1B_SEAL
    limits = LIMITS.to_dict()
    if historical:
        # Git text=auto may have checked out the LF artifacts as CRLF.
        # Restore only uniform line endings, then verify every original hash.
        for k, raw in files.items():
            if raw.count(b"\n") == raw.count(b"\r\n"):
                files[k] = raw.replace(b"\r\n", b"\n")
        limits = {k: v for k, v in limits.items() if k not in SUPPORT_CHANNELS}
    require(evidence["artifacts_sha256"] == {FILES[k]: digest(v) for k, v in files.items() if k != "evidence"},
            "artifact SHA-256 mismatch")
    sources = source_hashes()
    if historical:
        root = Path(__file__).resolve().parent.parent
        sources = {name: digest((root / name).read_bytes().replace(b"\r\n", b"\n")) for name in sources}
    changed = sorted(k for k in sources.keys() | evidence["sources"].keys()
                     if sources.get(k) != evidence["sources"].get(k))
    require(not changed or (historical and not require_current_sources), "implementation changed since campaign")
    require(evidence["protocol_sha256"] == protocol_hash(evidence["sources"], limits=limits), "model protocol changed")
    require(evidence["limits"] == limits and evidence["online"] == ONLINE
            and evidence["targets"] == TARGETS and evidence["policy"] == POLICY
            and evidence["runtime"]["workers"] == 1 and evidence["runtime"]["native_launches"] == 0,
            "protocol drift")
    payload = json.loads(files["doe"])
    _guard(evidence)
    _guard(payload)
    obs, _ = verify_doe(payload, transfer=False)
    controls, worst = transfer_controls(obs, check_reference=True)
    _same(evidence["doe"], summarize_doe(payload, worst), "DOE")
    _same(evidence["transfer_controls"], controls, "transfer controls")
    lobo = evidence["lobo"]
    if not historical:
        require(all(not o.unobserved_channels for o in obs), "eight-channel evidence required for new campaigns")
    calibrations = verify_lobo(lobo, obs, historical=historical)
    require(files["lobo"] == csv_bytes(lobo_rows(lobo)), "LOBO CSV mismatch")
    streams = evidence["streams"]
    events = verify_streams(streams, obs, payload["records"], calibrations, historical=historical)
    require(files["events"] == json_bytes(events), "event ledger mismatch")
    panel = panel_summary(json.loads(files["events"]))
    _same(evidence["panel"], panel, "facade panel")
    summary = summarize_streams(streams, payload["records"])
    _same(evidence["ablation"], summary, "ablation")
    require(files["ablation"] == csv_bytes(ablation_rows(summary)), "ablation CSV mismatch")
    require(files["report"] == report_text(evidence).encode("utf-8"), "report mismatch")
    return dict(designs=len(obs), groups=len(BRIDGES), models=len(MODELS),
                historical_replay=historical, current_sources_match=not changed, changed_sources=changed,
                outer_folds=len(lobo["traces"]), transfer_checks=len(obs)*6,
                off_calls=summary["pooled"]["off_solver_calls"], on_calls=summary["pooled"]["on_solver_calls"],
                events=len(events), rejected=panel["rejected_count"], engineering_release=False)
