"""Data-only, DOE-bound modal seed cache and an opt-in observation journal."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import inspect
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from ..l4_surrogate import ModalSpacePIGP, ModalStateObservation
from ..l4_surrogate.lobo_benchmark import training_signature
from ..l4_surrogate.protocol import FILES, ONLINE
from ..l4_surrogate.schema import verify_seal
from ..l4_surrogate.study_data import DOE_NAME
from .contracts import canonical_json, canonical_sha256, require_research_only
from .envelopes import WAVE1, output_folder

DEFAULT_CACHE = Path(r"E:\SolidWorks_CAD_Workspace\cache\m4_facade_surrogate_cache.json")
CACHE_SCHEMA = "M4-MODAL-SEED-1"
STORE_SCHEMA = "M4-MODAL-OBSERVATIONS-1"


def seed_surrogate():
    options = dict(ONLINE)
    # Wave 1B fitted and calibrated each mode in measured index order. Track C
    # also supports MAC tracking, which would permute these sealed targets.
    if "mode_tracking" in inspect.signature(ModalSpacePIGP).parameters:
        options.setdefault("mode_tracking", "index")
    return ModalSpacePIGP(**options)


def local_file(path):
    raw = Path(path)
    if raw.suffix.lower() != ".json" or raw.is_symlink() or raw.is_dir():
        raise ValueError("expected a local JSON file without links")
    # Validate the filename too, including NTFS alternate streams.
    return output_folder(raw)


@contextmanager
def exclusive(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = path.open("x", encoding="ascii")
    except FileExistsError:
        raise RuntimeError("workspace is busy (exclusive lock)") from None
    try:
        with handle:
            handle.write(str(os.getpid()))
        yield
    finally:
        path.unlink(missing_ok=True)


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(body, payload_sha256=canonical_sha256(body))
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(canonical_json(data))
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path, schema):
    if path.stat().st_size > 32 * 1024**2:
        raise ValueError("excessive local cache size")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or data.get("schema") != schema:
        raise ValueError("unexpected local store schema")
    if data.pop("payload_sha256", None) != canonical_sha256(data) or data.get("engineering_release") is not False:
        raise ValueError("invalid local store seal")
    return data


def seed_record(raw, digest, path):
    """The sealed Wave 1B stream holds training-only ARD parameters and LOBO calibration."""
    evidence_bytes = (WAVE1 / FILES["evidence"]).read_bytes()
    identity = dict(schema=CACHE_SCHEMA, doe_sha256=digest, online=ONLINE, engineering_release=False,
                    evidence_sha256=hashlib.sha256(evidence_bytes).hexdigest())
    hit = None
    if path and path.exists():
        try:
            saved = _read(path, CACHE_SCHEMA)
            if all(saved.get(k) == v for k, v in identity.items()):
                hit = saved
        except (ValueError, TypeError, OSError):
            pass
    evidence = json.loads(evidence_bytes)
    # Text checkouts may use CRLF. Keep the byte-exact local hash for invalidation.
    if (hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != evidence["artifacts_sha256"][DOE_NAME]
            or evidence["online"] != ONLINE or evidence["engineering_release"] is not False
            or not hit and not verify_seal(evidence)):
        raise ValueError("DOE/calibration evidence mismatch")
    return identity, evidence["streams"], hit


def fold_for(streams, train, probes):
    trial = next((s for s in streams if s["bridge_id"] == probes[0].bridge_id), None)
    if (not trial or not verify_seal(trial) or trial["engineering_release"] is not False
            or trial["probe_ids"] != [p.observation_id for p in probes]
            or trial["seed_fit"]["input_sha256"] != training_signature(train)
            or trial["n_train"] != len(train)):
        raise ValueError("foreign or invalid calibration fold")
    return trial


def _restore_ard(model, train, parameters):
    """Rebuild factors from verified responses. No pickle or hyperparameter optimization."""
    from ..l4_surrogate import modal_pigp as modal
    paired = train[0].side_participation_z is not None
    if hasattr(model, "_configure_outputs") and hasattr(modal, "_index_entry"):
        # Track C binds each measured observation to its own payload. The
        # historical five-channel DOE contains no calibrated support priors.
        model._configure_outputs(paired, ())
        model._observation_index = [modal._index_entry(obs) for obs in train]
    elif paired:
        from ..l4_surrogate.modal_pigp import ARDMatern52GP
        model._contrast_gps = [ARDMatern52GP(prior_std=.14, min_y_std=1.e-3,
                               max_lbfgs_iter=model.max_lbfgs_iter, refit_every=model.refit_every)
                               for _ in range(2 * model.n_modes)]
    model._mc_Z = modal._antithetic_normals(model.n_mc_samples, len(model.state_gps), model.mc_seed)
    x, targets = model._extract_state_targets(train)
    residuals = targets - model.prior_scale.fit(model._prior_matrix(x), targets)
    for gp, col, hp in zip(model.state_gps, residuals.T, parameters, strict=True):
        gp.fit(x, col, optimize_hyperparams=False)
        # fit() clips warm starts to a narrower interval than the optimizer.
        gp._lengthscales = np.array(hp["lengthscales"], dtype=float)
        gp._signal_std, gp._noise_std = hp["signal"], hp["noise"]
        gp._fit_factorization()
    model._X_train = x.copy()
    model._refresh_support_stats()


def _native_io(fn, path, digest, bank_digest, receipt=None):
    keys = inspect.signature(fn).parameters
    kwargs = {k: digest for k in ("doe_sha256", "expected_doe_sha256", "doe_hash", "expected_doe_hash") if k in keys}
    kwargs.update({k: bank_digest for k in ("bank_sha256", "expected_bank_sha256") if k in keys})
    if receipt and "expected_payload_sha256" in keys:
        kwargs["expected_payload_sha256"] = receipt
    for name in ("path", "cache_path", "file_path"):
        if name in keys and keys[name].kind == inspect.Parameter.KEYWORD_ONLY:
            return fn(**{name: path}, **kwargs)
    return fn(path, **kwargs)


def _owned_cache(path):
    """Never replace a different document supplied via a misconfigured cache path."""
    if not path.exists():
        return not path.is_symlink()
    if path.is_symlink() or path.stat().st_size > 32 * 1024**2:
        return False
    try:
        data = json.loads(path.read_bytes())
        return isinstance(data, dict) and data.get("schema") == CACHE_SCHEMA
    except (ValueError, OSError):
        return False


def _owned_native(path, native_path):
    if native_path.is_symlink() or not native_path.exists():
        return not native_path.is_symlink()
    try:
        # A replaced DOE invalidates the contents, but the previous manifest
        # can still establish ownership of the sibling model file.
        saved = _read(path, CACHE_SCHEMA)
        return (native_path.is_file() and native_path.stat().st_size <= 128 * 1024**2
                and hashlib.sha256(native_path.read_bytes()).hexdigest() == saved.get("model_sha256"))
    except (OSError, ValueError, TypeError):
        return False


def restore(screener, train, trial, identity, hit, path):
    model = screener.surrogate
    params = trial["seed_fit"]["ard"]
    if hit and (hit.get("ard") != params or hit.get("multipliers") != trial["multipliers"]):
        hit = None
    digest = identity["doe_sha256"]
    native_path = path.with_suffix(".model.json") if path else None
    native = native_path and callable(getattr(model, "save_cache", None)) and callable(getattr(model, "load_cache", None))
    training_hash = getattr(model, "training_hash", None)
    bank_digest = training_hash(train) if native and callable(training_hash) else digest
    if native and hit and hit.get("training_bank_sha256", bank_digest) != bank_digest:
        hit = None
    loaded = False
    if native and hit and hit.get("model_sha256") and not native_path.is_symlink():
        try:
            if (native_path.stat().st_size <= 128 * 1024**2 and
                    hashlib.sha256(native_path.read_bytes()).hexdigest() == hit["model_sha256"]):
                target = seed_surrogate()
                result = _native_io(target.load_cache, native_path, digest, bank_digest, hit.get("native_payload_sha256"))
                candidate = result if isinstance(result, ModalSpacePIGP) else target
                if (result is not False and candidate.bank_size == len(train)
                        and getattr(candidate, "mode_tracking", "index") == getattr(model, "mode_tracking", "index")
                        and getattr(candidate, "training_bank_sha256", bank_digest) == bank_digest):
                    from ..l4_surrogate.lobo_benchmark import training_receipt
                    training_receipt(candidate, train)
                    for gp, hp in zip(candidate.state_gps, params, strict=True):
                        if not (np.allclose(gp._lengthscales, hp["lengthscales"], rtol=1e-10, atol=1e-11)
                                and gp._signal_std == hp["signal"] and gp._noise_std == hp["noise"]):
                            raise ValueError("foreign native cache calibration fold")
                    model = screener.surrogate = candidate
                    loaded = True
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
            loaded = False
    if not loaded:
        _restore_ard(model, train, hit["ard"] if hit else params)
    screener._ingested_hashes.update(o.physics_sha256 for o in train)
    if len(screener._ingested_hashes) != len(train) or model.bank_size != len(train):
        raise ValueError("incomplete screening bank")
    model.set_calibration_multipliers(trial["multipliers"])
    if any(model.calibration_multipliers.get(k) != v for k, v in trial["multipliers"].items()):
        raise ValueError("incomplete modal calibration")
    status = "NATIVE_HIT" if loaded else "ARD_HIT" if hit else "SEALED_FOLD"
    if path and (not hit or native and not loaded):
        record = dict(identity, ard=params, multipliers=trial["multipliers"])
        try:
            with exclusive(path.with_suffix(".lock")):
                if not _owned_cache(path):
                    return "READ_ONLY_FOLD"
                if native and _owned_native(path, native_path):
                    try:
                        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                            tmp = Path(folder) / native_path.name
                            receipt = _native_io(model.save_cache, tmp, digest, bank_digest)
                            record["training_bank_sha256"] = bank_digest
                            if isinstance(receipt, str) and len(receipt) == 64:
                                record["native_payload_sha256"] = receipt
                            record["model_sha256"] = hashlib.sha256(tmp.read_bytes()).hexdigest()
                            tmp.replace(native_path)
                    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
                        status = "NATIVE_UNAVAILABLE_ARD"
                _write(path, record)
        except (OSError, RuntimeError):
            status = "READ_ONLY_FOLD"
    return status if path else "ISOLATED_FOLD"


def read_observations(path, digest):
    if path is None or not path.exists():
        return []
    data = _read(path, STORE_SCHEMA)
    require_research_only(data)
    if data["doe_sha256"] != digest:
        raise ValueError("experience journal belongs to a different DOE")
    observations = []
    seen = set()
    for item in data["observations"]:
        o = ModalStateObservation(**item)
        if (o.zero_clash_verified is not True or o.solver_converged is not True
                or not o.is_admissible_for_training() or not o.bridge_id.startswith("L4_")
                or o.observation_id != "M4-" + o.physics_sha256[:24] or o.physics_sha256 in seen
                or not o.prescription_id):
            raise ValueError("invalid persistent observation")
        observations.append(o)
        seen.add(o.physics_sha256)
    return observations


def append_observation(path, digest, observation):
    if path is None:
        return
    with exclusive(path.with_suffix(".lock")):
        previous = read_observations(path, digest)
        if any(o.physics_sha256 == observation.physics_sha256 for o in previous):
            return
        if (not observation.is_admissible_for_training() or not observation.bridge_id.startswith("L4_")
                or observation.zero_clash_verified is not True or observation.solver_converged is not True
                or not observation.prescription_id
                or observation.observation_id != "M4-" + observation.physics_sha256[:24]):
            raise ValueError("unverified observation")
        _write(path, dict(schema=STORE_SCHEMA, doe_sha256=digest, engineering_release=False,
                          observations=[o.to_dict() for o in [*previous, observation]]))
