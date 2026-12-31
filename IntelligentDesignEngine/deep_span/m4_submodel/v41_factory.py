"""Reproduce the two V4 factory checks from sealed inputs and native splice readbacks.

No solver or CAD session is used here. The station-specific decision and a
vehicle-wide sensitivity calculation are kept separate.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from ..l4_delivery import factory_checks as factory
from ..l4_delivery.schema import canonical_sha256, find_vendor_markers
from ..m4_facade import factory_evidence as proof
from . import evidence, global_frames as frames, rst_audit, solver
from .joints import SPLICE
from .r2_readback import checked_bytes
from .solver import require, sha

RECEIPT = "v41_multi_fidelity_factory_checks.json"
REPORT = "v41_multi_fidelity_report.md"
BOLT = "bolt_group_gb50017"
WELD = "weld_gb50661"
HANGER = "hanger_interface_envelope"
THREAD_KEYS = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS")
COMPONENTS = (("axial", "axial_kn"), ("shear", "shear_kn"), ("my", "secondary_moment_knm"),
              ("mz", "moment_knm"), ("torsion", "torsion_knm"))
FORMULA = (
    "dF_i = (F_i,2 - F_i,1) / 1000 kN. dF = max(0, max_i dF_i). "
    "Subtract the preload reactions from step 2 at each cut, moments about the flange centre. "
    "T_rigid = max_cuts(|dFx|/4 + |dMy|/320 + |dMz|/240) / 1000 kN "
    "(forces N, moments N mm, four bolts at y = +/-60 mm and z = +/-80 mm). "
    "k = max(1, dF / T_rigid)."
)


def _matches(original, current, path=""):
    """Replay every previously recorded value, permitting only numerical roundoff and added keys."""
    if isinstance(original, dict):
        require(isinstance(current, dict) and original.keys() <= current.keys(), f"missing fields at {path}")
        for name, value in original.items():
            _matches(value, current[name], f"{path}/{name}")
    elif isinstance(original, list):
        require(isinstance(current, list) and len(original) == len(current), f"changed count at {path}")
        for i, (a, b) in enumerate(zip(original, current, strict=True)):
            _matches(a, b, f"{path}/{i}")
    elif type(original) is float:
        require(type(current) in (int, float) and math.isclose(original, current, rel_tol=1e-8, abs_tol=1e-8),
                f"numerical drift at {path}: {original} vs {current}")
    else:
        require(type(current) is type(original) and current == original, f"changed value at {path}")


def _tied_settlements(labels, values, observed, archived, peak):
    """Allow only the same service action at a different support offset, tied at the actual peak."""
    qa, _, a = archived.partition("/")
    qb, _, b = observed.partition("/")
    require(a == b and a and qa != qb and math.isfinite(float(qa)) and math.isfinite(float(qb))
            and labels.count(observed) == labels.count(archived) == 1, "different controlling load case")
    differences = [abs(float(value) - peak) for value in
                   (values[labels.index(archived)], values[labels.index(observed)], np.max(values))]
    require(all(d <= 1e-9 for d in differences), "archived settlement does not attain the peak")
    return max(differences)


def _sweep(spec, data, contract, extra, original):
    """Observe the facade's original force arrays without modifying its solver or global state."""
    reference = {r["station_id"]: r["controlling_cases"] for r in original[BOLT]["locations"]}
    tied = {}

    def observe(graph, items, forces, twist, labels):
        groups, welds = proof._connections(graph, items, forces, twist, labels)
        for joint, group in zip(graph["splices"], groups, strict=True):
            station = group["station_id"]
            observed, sealed = group["controlling_cases"], reference[station]
            if observed == sealed:
                continue
            left, right = joint["elements"]
            actions = np.maximum(proof._flange_actions(graph, left, 1, forces, twist),
                                 proof._flange_actions(graph, right, 0, forces, twist))
            for values, (name, field) in zip(actions, COMPONENTS, strict=True):
                if observed[name] != sealed[name]:
                    tied[station, name] = _tied_settlements(
                        labels, values, observed[name], sealed[name], group[field])
        return groups, welds

    # The same private binding mechanism is used in the facade for material
    # selection. The observer returns every force and moment unchanged.
    sweep = proof.dsl.h.bind(proof.extract_proof_inputs, _connections=observe)
    inputs = sweep(spec, data, contract, extra, reaction_gate=None)
    if tied:
        print(f"{spec.name} | {len(tied)} tied settlement labels verified | "
              f"max deviation {max(tied.values()):.4g} kN or kN m", flush=True)
        for row in inputs["bolt_groups"]:
            station = row["station_id"]
            for name in row["controlling_cases"]:
                if (station, name) in tied:
                    row["controlling_cases"][name] = reference[station][name]
    return inputs


def _inputs(manifest, key, recorded=None):
    """Recompute every load, reaction and connection action. Preserve archived detail assumptions."""
    entry = manifest["vehicles"][key]
    contract = frames.v4_json(manifest, f"{key}_norm_contract.json")
    original = frames.v4_json(manifest, f"{key}_factory_checks.json")
    native = frames.v4_json(manifest, f"{key}_proof_125_150.json")
    factory.validate_factory_checks(original, contract)
    summary = entry["proof_125_150"]
    proof_folder = Path(native["folder"])
    require(entry["factory_checks"]["factory_checks_sha256"] == original["factory_checks_sha256"]
            and entry["factory_checks"]["checks"] == {c: original[c]["passed"] for c in factory.CHECKS}
            and entry["factory_checks"]["overall_pass"] is original["overall_pass"]
            and entry["norm_contract"]["contract_sha256"] == contract["contract_sha256"]
            and native["run_id"] == "v4prod" and native["vehicle"] == frames.FLAGSHIPS[key]
            and native["error_count"] == native["warning_count"] == native["wlb_pending"]
            == summary["error_count"] == summary["warning_count"] == native["archive"]["pending"] == 0
            and native["archive"]["files"] and all(f["readback"] for f in native["archive"]["files"])
            and proof_folder.name == f"{native['vehicle']}_proof125_150_{native['input_sha256'][:12]}"
            and native["engineering_release"] is False, "invalid V4 proof lineage")
    for name, criterion in (("dynamic_1_25x", "allow_util"), ("static_1_5x", "yield_util")):
        controlling = native[name]["governing"]
        require(native[name]["passed"] and native[name]["cases_checked"] > 0
                and controlling["factor"] == original[name]["factor"]
                and controlling["max_stress_mpa"] == summary[name + "_mpa"]
                and controlling[criterion] == summary[name + "_util"], f"V4 proof mismatch for {name}")
    spec, data, m2, archive, _ = frames.v4_inputs(key)
    require(proof_folder.parent == Path(archive["folder"]).parent, "foreign proof directory")
    # Only non-force inputs come from the old receipt. Invert the checker’s
    # effective-length convention to recover the gross weld length.
    welds = [dict(station_id=w["station_id"], fillet_mm=w["fillet_mm"],
                  length_mm=w["effective_length_mm"] + 2 * w["fillet_mm"], weld_count=w["weld_count"],
                  strength_mpa=w["strength_mpa"], quality_grade=w["quality_grade"])
             for w in original[WELD]["locations"]]
    hanger = {name: original[HANGER][name] for name in
              ("hangers_per_rail", "wind_resisting_hangers", "pullout_capacity_kn")}
    extra = dict(welds=welds, hanger=hanger, dynamic_cycles=original["dynamic_1_25x"]["cycles"])
    static = original["static_1_5x"]
    if static["hold_minutes"] != static["required_hold_minutes"]:
        extra["hold_minutes"] = static["hold_minutes"]
    inputs = _sweep(spec, data, contract, extra, original)
    inputs.update(rail_positions_mm=m2["rails"], wheel_kn=m2["metrics"]["wheel_kn"],
                  wheel_limit_kn=spec.bridge.wheel_kn, park_wind_pa=spec.bridge.park_pa)
    if recorded is not None:
        # Recompute before using the exact recorded floats. Thread counts may
        # affect the last few bits of the sparse linear algebra.
        _matches(inputs, recorded)
        _matches(recorded, inputs)
        inputs = recorded
    before = factory.evaluate_factory_checks(inputs, contract)
    factory.validate_factory_checks(before, contract)
    _matches({k: v for k, v in original.items() if k != "factory_checks_sha256"}, before)
    return inputs, contract, before, native, archive


def _rigid_plane(loaded, initial, centres):
    """Four symmetric holes. Resolve the two *actual* cuts independently.

    Like factory_evidence._flange_actions, the factory demand is an absolute
    envelope. Keep the signed tensile-only solution as a separate diagnostic.
    Both moment resultants in the RST are already about the physical joint.
    """
    require(len(centres) == 4 and set(map(tuple, centres)) == {
        (y, z) for y in (-60, 60) for z in (-80, 80)}, "unverified four-hole layout")
    require(set(loaded) == set(initial) == {"CM_CUT_CHORD_L", "CM_CUT_CHORD_R"}, "cut identity")
    by_cut = {}
    yy = sum(y*y for y, z in centres)
    zz = sum(z*z for y, z in centres)
    for name, sign in (("CM_CUT_CHORD_L", -1), ("CM_CUT_CHORD_R", 1)):
        def increment(field):
            return [sign * (a - b) for a, b in zip(loaded[name][field], initial[name][field], strict=True)]

        f = increment("force_n")
        m = increment("moment_nmm")
        require(len(f) == len(m) == 3 and all(map(math.isfinite, f + m)), "invalid cut resultant")
        axial, my, mz = f[0], m[1], m[2]
        signed = [(axial/4 + my*z/zz - mz*y/yy)/1000 for y, z in centres]
        nominal = max((abs(axial)/4 + abs(my*z)/zz + abs(mz*y)/yy)/1000 for y, z in centres)
        by_cut[name] = dict(oriented_force_increment_n=f, oriented_moment_increment_nmm=m,
                            signed_rigid_bolt_kn=signed, nominal_rigid_plane_bolt_tension_kn=nominal)
    reference = max(v["nominal_rigid_plane_bolt_tension_kn"] for v in by_cut.values())
    require(reference > 0 and math.isfinite(reference), "no nominal bolt demand")
    return reference, by_cut


def _derive(run, group, bundle_sha256):
    joint, audit = run["joint"], run["independent"]
    plate = next(p["part"] for p in joint["plates"] if p["kind"] == "bolted splice flange" and p["side"] == -1)
    require(joint["joint_kind"] == SPLICE and group["station_id"] == plate
            and run["binary"]["sets"] == 3 and run["binary"]["bolt_groups"] == 4
            and run["binary"]["washer_surfaces"] == 8 and len(joint["bolt_parts"]) == 4
            and run["launch"]["error_count"] == run["launch"]["warning_count"] == run["launch"]["exit_code"] == 0
            and run["assessment"]["reaction_equilibrium"]["equilibrium_ok"]
            and run["source"]["native_rst_verified"] is True, "missing splice proof")
    clamp = audit["clamp"]
    initial, loaded, tare = clamp
    target = joint["bolt_preload_n"]
    require(target == 1000 * group["pretension_kn"] and
            all(len(r["axial_n"]) == 4 and min(r["axial_n"]) > 0 and r["max_pressure_mpa"] > 0
                and 0 <= r["max_penetration_mm"] <= 0.01 and r["max_reported_gap_mm"] >= 0
                for r in clamp) and all(math.isclose(n, target, rel_tol=.02) for n in initial["axial_n"]),
            "preload/contact qualification failed")
    delta = [(b - a)/1000 for a, b in zip(initial["axial_n"], loaded["axial_n"], strict=True)]
    measured = max(0., *delta)
    nominal, cuts = _rigid_plane(audit["sets"][0]["reactions"], audit["preload_reactions"],
                                 joint["bolt_centers_mm"])
    raw = measured/nominal
    factor = max(1., raw)
    signed_max = max(max(c["signed_rigid_bolt_kn"]) for c in cuts.values())
    controls = group["controlling_cases"]
    case = run["source"]["states"][0]["load_case_id"]
    details = dict(
        station_id=plate, formula=FORMULA, bolt_order=joint["bolt_parts"], bolt_centres_yz_mm=joint["bolt_centers_mm"],
        flange_hwt_mm=joint["branch_section_mm"], ribs=[p["part"] for p in joint["plates"] if p["kind"] == "flange rib"],
        target_preload_kn=target/1000, step_1_preload_kn=[v/1000 for v in initial["axial_n"]],
        step_2_bolt_axial_kn=[v/1000 for v in loaded["axial_n"]], step_3_tare_kn=[v/1000 for v in tare["axial_n"]],
        step_2_minus_step_1_kn=delta, max_signed_increment_kn=max(delta), measured_bolt_axial_delta_kn=measured,
        step_2_max_gap_mm=loaded["max_reported_gap_mm"], step_2_max_penetration_mm=loaded["max_penetration_mm"],
        step_2_max_slide_mm=loaded["max_reported_slide_mm"], step_2_max_pressure_mpa=loaded["max_pressure_mpa"],
        shell_friction_coefficient=joint["friction_coefficient"], factory_slip_factor=group["slip_factor"],
        nominal_rigid_plane_bolt_tension_kn=nominal, signed_max_rigid_bolt_kn=signed_max, cuts=cuts,
        raw_ratio=raw, prying_factor=factor, minimum_factor_active=raw < 1.,
        load_case=case, matched_tare_case=run["source"]["states"][1]["load_case_id"],
        tensile_rigid_demand_present=signed_max > 0, positive_bolt_increment_present=max(delta) > 0,
        pure_prying_isolated=False, all_envelope_states_solved_locally=False,
        factory_controls_matching_load_case=sorted(k for k, control in controls.items() if control == case),
        envelope_max_bolt_tension_kn=group["max_bolt_tension_kn"],
        envelope_controlling_cases=controls, rst_sha256=audit["rst_sha256"],
        result_sha256=bundle_sha256, engineering_release=False,
    )
    require(len(details["ribs"]) == 4 and group["plate_thickness_mm"] == joint["flange_thickness_mm"],
            "stiffened flange detail mismatch")
    receipt = dict(submodel_id=run["job"] + "/" + plate, station_id=plate,
                   result_sha256=bundle_sha256, prying_factor=factor,
                   max_bolt_tension_kn=max(loaded["axial_n"])/1000,
                   ansys_zero_error=True, shell181_contact_verified=True, engineering_release=False,
                   stiffened_flange_note=(
                       f"{joint['design_id']} {plate}, four PL10 ribs, four M20 shanks. "
                       f"Measured axial response at {case} relative to locked preload. "
                       f"Max signed rigid demand {signed_max:.9g} kN. Max bolt increment {max(delta):.9g} kN. "
                       "The factor has a lower bound of one. It does not isolate prying or verify other stations."))
    return details, receipt


def _run_summary(r):
    per_state = {}
    for state in ("peak", "tare"):
        values = {n: p[state]["governing_sigma_hs_mpa"] for n, p in r["paths"].items()}
        path = max(values, key=lambda n: abs(values[n]))
        per_state[state] = dict(path=path, signed_mpa=values[path], absolute_mpa=abs(values[path]))
    worst = max(per_state, key=lambda s: per_state[s]["absolute_mpa"])
    parsed, binary, audit, log = r["parsed"], r["binary"], r["independent"], r["launch"]
    clamps = audit["clamp"]
    require(log["error_count"] == log["warning_count"] == log["exit_code"] == 0
            and r["assessment"]["reaction_equilibrium"]["equilibrium_ok"]
            and all(s["closure_pct"] < 1 for s in parsed["steps"])
            and r["lint"]["passed"] and r["source"]["native_rst_verified"], "failed native run")
    return dict(
        job=r["job"], design_id=r["joint"]["design_id"], kind=frames.CASES[r["joint"]["joint_kind"]],
        origin=r["source"]["origin"], global_beam188_rst_sha256=r["source"]["native_rst_sha256"],
        working_case=r["source"]["states"][0]["load_case_id"], tare_case=r["source"]["states"][1]["load_case_id"],
        workdir=log["workdir"], started_utc=log["started_utc"], finished_utc=log["finished_utc"],
        wall_time_s=log["wall_time_s"], process_count=1, smp_threads=2,
        errors=log["error_count"], warnings=log["warning_count"], shells=binary["outward_quads"],
        sets=binary["sets"], max_absolute_hotspot_mpa=per_state[worst]["absolute_mpa"],
        hotspot_state=worst, hotspot_by_state=per_state,
        max_raw_seqv_mpa=max(s["peak_seqv_mpa"] for s in parsed["steps"]),
        max_force_residual_pct=max(s["force_residual_pct"] for s in parsed["steps"]),
        max_moment_residual_pct=max(s["moment_residual_pct"] for s in parsed["steps"]),
        equilibrium_passed=True, contact_preload="PASS" if clamps else "NOT_APPLICABLE",
        preload_kn=[v/1000 for v in clamps[0]["axial_n"]] if clamps else None,
        peak_tension_kn=max(max(s["axial_n"]) for s in clamps)/1000 if clamps else None,
        max_penetration_mm=max((s["max_penetration_mm"] for s in clamps), default=None),
        max_gap_mm=max((s["max_reported_gap_mm"] for s in clamps), default=None),
        rst_sha256=binary["rst_sha256"], rst_check="PASS", rst_differences=audit["differences"],
        max_cut_du_mm=binary["max_cut_du_mm"], max_cut_drot_rad=binary["max_cut_drot_rad"],
        archived_file_count=len(r["archive"]["files"]), engineering_release=False,
    )


def _verdict(checks):
    b = checks[BOLT]
    statuses = {name: checks[name]["passed"] for name in factory.CHECKS}
    return dict(passed_count=sum(statuses.values()), overall_pass=checks["overall_pass"], checks=statuses,
                station_id=b["station_id"], controlling_utilization=b["governing_util"],
                failed_stations=[r["station_id"] for r in b["locations"] if not r["passed"]],
                escalation=checks["multi_fidelity_escalation_summary"], engineering_release=False)


def _apply(inputs, contract, before, receipt):
    """Use the native station ID in the decision. Default scope is a sensitivity case only."""
    station = receipt["station_id"]
    default = {k: v for k, v in receipt.items() if k != "station_id"}
    default["stiffened_flange_note"] += " Conditional vehicle-wide transfer for sensitivity only."

    def evaluate(evidence_by_id):
        result = factory.evaluate_factory_checks(dict(inputs, submodel_prying_evidence=evidence_by_id), contract)
        factory.validate_factory_checks(result, contract)
        require(all(result[k] == before[k] for k in factory.CHECKS if k != BOLT),
                "non-bolt checks changed during escalation")
        return result

    matched = evaluate({station: receipt})
    source = next(r for r in before[BOLT]["locations"] if r["station_id"] == station)
    target = next(r for r in matched[BOLT]["locations"] if r["station_id"] == station)
    require(all(r == s for r, s in zip(before[BOLT]["locations"], matched[BOLT]["locations"], strict=True)
                if r["station_id"] != station), "unmeasured station changed")
    conditional = evaluate({"default": default})
    # For these friction groups, U = U_shear + k * U_tension. This limit
    # describes the existing interaction rule, not a measured upper bound.
    limits = {}
    for row in before[BOLT]["locations"]:
        if not row["passed"]:
            require(row["connection_type"] == "friction" and row["friction_tension_util"] > 0
                    and row["bearing_util"] <= 1 and row["spacing_ok"] and row["bolt_spec_ok"]
                    and row["connection_allowed"], "another independent bolt limit governs")
            limits[row["station_id"]] = (1 - row["friction_shear_util"]) / row["friction_tension_util"]
    return dict(
        before=before, after=matched, before_summary=_verdict(before), after_summary=_verdict(matched),
        measured_station=dict(station_id=station, before_utilization=source["governing_util"],
                              after_utilization=target["governing_util"],
                              before_factor=source["prying_factor"], after_factor=target["prying_factor"],
                              friction_shear_util=source["friction_shear_util"],
                              friction_tension_util=source["friction_tension_util"],
                              bearing_util=source["bearing_util"],
                              status=target["multi_fidelity_escalation"]["status"],
                              evidence_used=target["multi_fidelity_escalation"]["evidence_used"],
                              engineering_release=False),
        vehicle_wide_sensitivity=dict(verified_for_all_stations=False,
            assumption="Apply the measured station factor to all initially over-limit groups on this vehicle.",
            limit_formula="k_limit = (1 - friction_shear_util) / friction_tension_util",
            station_factor_limits=limits, common_factor_limit=min(limits.values(), default=None),
            submodel_prying_evidence={"default": default}, summary=_verdict(conditional),
            factory_checks=conditional, engineering_release=False),
    )


def _controls(splice, recorded):
    """Read the control DOFs when publishing. Offline replay uses the sealed raw values."""
    if recorded is None:
        from ansys.mapdl import reader
        solver.require_idle()
        root = Path(splice["launch"]["workdir"])
        path = root / (splice["job"] + ".rst")
        require(root.resolve(strict=True) == root and root.parent.parent == solver.RUNS
                and solver.fem.file_sha(path) == splice["binary"]["rst_sha256"], "wrong local splice RST")
        history = rst_audit.pretension_controls(reader.read_binary(str(path)))
    else:
        history = recorded["pretension_controls"]["history"]
    return rst_audit.compare_pretension_controls(history, splice["binary"], splice["independent"]["clamp"])


def _vehicle(doc, manifest, key, bundle_hash, manifest_hash, recorded=None):
    selected = [r for r in doc["runs"] if r["source"]["key"] == key]
    require(len(selected) == 3 and {r["joint"]["joint_kind"] for r in selected} == set(frames.CASES),
            "expected three joints per V4 vehicle")
    inputs, contract, before, native, archive = _inputs(
        manifest, key, recorded["proof_inputs"] if recorded is not None else None)
    for r in selected:
        source = r["source"]
        require(source["manifest_sha256"] == manifest_hash and source["case"] == "working_peak"
                and source["global_folder"] == archive["folder"] and source["physics_sha256"] == archive["physics_sha256"]
                and source["parts_sha256"] == archive["parts_sha256"]
                and source["input_sha256"] == archive["input_sha256"]
                and source["native_graph_sha256"] == archive["graph_sha256"]
                and source["native_rst_sha256"] == archive["files_sha256"]["static0.rst"]
                and all(manifest["file_hashes"][n] == digest
                        for n, digest in source["cad_readback"]["files_sha256"].items()), "global source mismatch")
    splice = next(r for r in selected if r["joint"]["joint_kind"] == SPLICE)
    controls = _controls(splice, recorded)
    details, receipt = _derive(splice, before[BOLT], bundle_hash)
    group = next(g for g in inputs["bolt_groups"] if g["station_id"] == receipt["station_id"])
    require(group["flange_dims_mm"] == details["flange_hwt_mm"]
            and sorted((y, z) for z, y in group["bolt_positions_mm"])
            == sorted(map(tuple, details["bolt_centres_yz_mm"])), "factory flange and submodel differ")
    results = _apply(inputs, contract, before, receipt)
    hashes = manifest["file_hashes"]
    return dict(design_id=frames.FLAGSHIPS[key], engineering_release=False,
                source_files_sha256={n: hashes[n] for n in sorted(hashes)
                                     if n.startswith((key + "_", frames.FLAGSHIPS[key] + "_"))},
                archived_factory_checks_sha256=manifest["vehicles"][key]["factory_checks"]["factory_checks_sha256"],
                archived_baseline_reproduced=True, norm_contract_sha256=contract["contract_sha256"],
                native_proof=native, proof_inputs=inputs, proof_inputs_sha256=canonical_sha256(inputs),
                derivation=details, pretension_controls=controls,
                submodel_prying_evidence={receipt["station_id"]: receipt}, **results)


def build(base, recorded=None):
    """Check the package and source hashes before reading any response as prying evidence."""
    require(all(os.environ.get(k) == "1" for k in THREAD_KEYS), "use single-thread BLAS for V4 factory replay")
    doc = evidence.verify(base, verbose=False)
    require(doc["schema"] == evidence.V4_FORMAT and len(doc["runs"]) == 6, "requires the V4 six-job campaign")
    seal = (base / evidence.SEAL).read_text("ascii").split()[0]
    bundle = checked_bytes(base / evidence.BUNDLE, seal)
    require(sha(bundle) == seal, "invalid result file SHA-256")
    manifest = frames.v4_manifest()
    manifest_hash = sha((frames.V4 / frames.V4_MANIFEST).read_bytes())
    runs = [_run_summary(r) for r in doc["runs"]]
    vehicles = {}
    for key in frames.FLAGSHIPS:
        previous = recorded["vehicles"][key] if recorded is not None else None
        vehicles[key] = _vehicle(doc, manifest, key, seal, manifest_hash, previous)
        print(key, vehicles[key]["measured_station"], flush=True)
    for row in runs:
        key = frames.vehicle_key(row["design_id"])
        row["prying_factor"] = vehicles[key]["derivation"]["prying_factor"] if row["kind"] == "w2_splice" else None
    receipt = dict(schema="V4.1-MULTI-FIDELITY-FACTORY-CHECKS-1", run_id=manifest["run_id"],
                   engineering_release=False, reference_screening_only=True, vendor_neutral=True,
                   scope="Only the station-specific evaluation is counted as after. The default is a sensitivity.",
                   global_manifest="docs/v4_flagships/" + frames.V4_MANIFEST, global_manifest_sha256=manifest_hash,
                   submodel_evidence=evidence.BUNDLE, submodel_evidence_sha256=seal,
                   factory_threads={k: os.environ[k] for k in THREAD_KEYS},
                   formula=FORMULA, runs=runs, vehicles=vehicles)
    evidence._check_release(receipt)
    receipt["receipt_sha256"] = canonical_sha256(receipt)
    return receipt


def _report(doc, json_hash):
    # JSON keys are sorted at publication. Preserve the campaign order on reread.
    vehicles = [doc["vehicles"][key] for key in frames.FLAGSHIPS]
    rows = [
        "# V4.1 拼接法兰子模型与工厂检查", "",
        "`engineering_release: false` · `reference_screening_only: true` · `v4prod`", "",
        "## 逐站结论", "",
    ]
    for v in vehicles:
        station, after = v["measured_station"], v["after_summary"]
        projected = v["vehicle_wide_sensitivity"]["summary"]
        conclusion = (f"**{v['design_id']} 逐站复核后为 {after['passed_count']}/5。** "
                      f"{station['station_id']} 的状态为 `{station['status']}`。")
        if after["failed_stations"]:
            conclusion += (f"仍有 {len(after['failed_stations'])} 站超限，控制站为 {after['station_id']}。"
                           f"若整车共用 {station['station_id']} 的系数，条件性推算为 {projected['passed_count']}/5。")
        elif not station["evidence_used"]:
            conclusion += "简化法已全部通过，未触发系数替换。"
        if not v["derivation"]["tensile_rigid_demand_present"]:
            conclusion += "该次实算为受压工况，不能据此确认受拉时的撬力放大。"
        rows += [conclusion, ""]
    rows += ["| 车辆 | 评价范围 | 通过项 | 控制站 | 螺栓组合利用率 | 已解决组数 | 待核组数 | 复算仍超限 |",
             "|---|---|---:|---|---:|---:|---:|---:|"]
    for v in vehicles:
        for label, summary in (("原简化法", v["before_summary"]), ("仅实算站", v["after_summary"]),
                               ("整车共用系数的假设", v["vehicle_wide_sensitivity"]["summary"])):
            e = summary["escalation"]
            rows.append(f"| {v['design_id']} | {label} | {summary['passed_count']}/5 | {summary['station_id']} "
                        f"| {summary['controlling_utilization']:.12f} | {e['resolved_count']} "
                        f"| {e['pending_count']} | {e['still_failed_count']} |")
    rows += ["", "逐站结论只把证据交给同一零件编号。整车共用系数是条件性推算，未实算站仍需核查。"
             "仅当简化利用率大于 1 时，工厂检查才采用子模型系数。", "",
             "| 车辆 | 工厂检查 | 简化法 | 仅实算站 | 整车共用系数的假设 |",
             "|---|---|---|---|---|"]
    for v in vehicles:
        for check in factory.CHECKS:
            statuses = ["PASS" if s["checks"][check] else "FAIL" for s in
                        (v["before_summary"], v["after_summary"], v["vehicle_wide_sensitivity"]["summary"])]
            rows.append(f"| {v['design_id']} | {check} | " + " | ".join(statuses) + " |")
    rows += ["", "## V4 全局输入", "",
             "原生证明试算与工厂检查的工况集合不同。前者按封存证据读回，后者由整车模型重算。", "",
             "| 车辆 | 检查 | 原生证明工况数 | 原生峰值 MPa | 工厂扫描状态数 | 工厂峰值 MPa |",
             "|---|---|---:|---:|---:|---:|"]
    for v in vehicles:
        for name in ("dynamic_1_25x", "static_1_5x"):
            proof, sweep = v["native_proof"][name], v["before"][name]
            rows.append(f"| {v['design_id']} | {name} | {proof['cases_checked']} "
                        f"| {proof['governing']['max_stress_mpa']:.3f} | {sweep['states']} "
                        f"| {sweep['max_stress_mpa']:.9f} |")
    rows += ["", "## 六个原生算例", "",
             "每次启动一个 MAPDL 求解进程、两个 SMP 线程。热点取两外载状态所有焊趾路径的最大绝对外推正应力。"
             "原始 SEQV 峰值、疲劳损伤控制路径和热点最大值分别统计。栓力峰值和穿透取全部结果步的最大值。"
             "根部和斜撑为焊接节点，无预紧螺栓和法兰接触。算例名中的 `_f_` 对应 M1，`_c_` 对应 C02。", "",
             "六案的反力平衡与 RST 读回均通过。两处法兰接触与预紧通过数值检查，"
             "预紧容差为 ±2%，穿透上限为 0.01 mm。间隙为接触检测点报告的最大张开量，未用于判定连接承载力。", "",
             "| 算例 | 壳单元 | 结果步 | 热点 MPa | 路径及状态 | 原始 SEQV MPa | 单栓峰值 kN | 穿透 mm | 撬力系数 |",
             "|---|---:|---:|---:|---|---:|---:|---:|---:|"]
    for r in doc["runs"]:
        state = r["hotspot_state"]
        path = r["hotspot_by_state"][state]["path"]
        bolt = ("— | — | —" if r["peak_tension_kn"] is None else
                f"{r['peak_tension_kn']:.9f} | {r['max_penetration_mm']:.10g} | {r['prying_factor']:.9g}")
        rows.append(f"| {r['job']} | {r['shells']} | {r['sets']} | {r['max_absolute_hotspot_mpa']:.9f} "
                    f"| {path} / {state} | {r['max_raw_seqv_mpa']:.6f} | {bolt} |")
    rows += ["", "| 算例 | 错误/警告 | 力残差 % | 矩残差 % | 焊趾误差 MPa | 峰值误差 MPa | 合力/矩相对差 | 位移误差 mm | 转角误差 rad | 归档文件 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in doc["runs"]:
        d = r["rst_differences"]
        rows.append(f"| {r['job']} | {r['errors']}/{r['warnings']} | {r['max_force_residual_pct']:.7g} "
                    f"| {r['max_moment_residual_pct']:.7g} | {d['max_toe_difference_mpa']:.7g} "
                    f"| {d['max_peak_difference_mpa']:.7g} | {d['max_resultant_relative_difference']:.7g} "
                    f"| {r['max_cut_du_mm']:.7g} | {r['max_cut_drot_rad']:.7g} | {r['archived_file_count']} |")
    rows += ["", "## 撬力系数的计算与适用范围", "",
             "四根 M20 螺杆分别由 BEAM188 与 PRETS179 建立预紧，法兰采用 SHELL181、CONTA174 和 TARGE170。"
             "第 1 步固定切口施加预紧，第 2 步锁定预紧伸长并施加工作峰值位移，第 3 步回到匹配空载。"
             "螺杆轴力由 RST 的 BEAM188 轴力记录独立读取，与 APDL 逐栓对照。", "",
             "每栓轴力以 N 计。将第 2 步与预紧步之差换算为 kN，取最大正增量。", "",
             "- `ΔF = max(0, max_i(Fᵢ₂ − Fᵢ₁)) / 1000`",
             "- `T刚 = max_左右切口(|ΔFx|/4 + |ΔMy|/320 + |ΔMz|/240) / 1000`，力以 N 计，力矩以 N·mm 计",
             "- `k = max(1, ΔF / T刚)`", "",
             "对称栓群孔心距中线分别为 60 和 80 mm。取切口关于法兰中心的力矩，先扣除预紧反力，再按工厂检查的绝对值包络计算。"
             "分母采用同一步、同一站的增量作用。回执另存带符号分配值，以区分整体受压和受拉。"
             "系数下限 1 表示保留全部名义拉力。螺栓增量同时包含直接受力、夹紧卸载和可能的撬力，无法单独识别纯撬力。", "",
             "工厂检查的摩擦型连接采用 `U = max(U承压, U剪 + k × U拉)`。逐站复算保留工厂多工况包络，"
             "只在简化法超限时替换 k。通过状态是该规则下的计算结论，局部试算没有覆盖所有包络工况。", ""]
    for v in vehicles:
        d, station = v["derivation"], v["measured_station"]
        controls = v["pretension_controls"]
        rows += [f"### {v['design_id']} · {station['station_id']}", "",
                 f"工作峰值为 `{d['load_case']}`，匹配空载为 `{d['matched_tare_case']}`。"
                 f"板高、宽、厚为 {' × '.join(map(str, d['flange_hwt_mm']))} mm，"
                 f"加劲肋为 {', '.join(d['ribs'])}。目标预紧力为每栓 {d['target_preload_kn']:g} kN。", "",
                 "| 螺杆 | y / z mm | 第 1 步 kN | 第 2 步 kN | 增量 kN | 第 3 步 kN |",
                 "|---|---|---:|---:|---:|---:|"]
        for i, part in enumerate(d["bolt_order"]):
            y, z = d["bolt_centres_yz_mm"][i]
            rows.append(f"| {part} | {y:g} / {z:g} | {d['step_1_preload_kn'][i]:.9f} "
                        f"| {d['step_2_bolt_axial_kn'][i]:.9f} | {d['step_2_minus_step_1_kn'][i]:.9f} "
                        f"| {d['step_3_tare_kn'][i]:.9f} |")
        rows += ["", f"PRETS179 控制节点的预紧伸长最大漂移为 {controls['max_lock_drift_mm']:.9g} mm。"
                 f"锁定后的控制反力与 BEAM188 轴力最大差为 {controls['max_beam188_difference_n']:.9g} N。", "",
                 f"第 2 步最大间隙 {d['step_2_max_gap_mm']:.12g} mm，穿透 {d['step_2_max_penetration_mm']:.12g} mm，"
                 f"滑移 {d['step_2_max_slide_mm']:.12g} mm，接触压力 {d['step_2_max_pressure_mpa']:.9g} MPa。", "",
                 "下表为两切口按同一截面方向换算的第 2 步减第 1 步反力。", "",
                 "| 切口 | ΔFx N | ΔMy N·mm | ΔMz N·mm | 最大带符号栓力 kN | 绝对值包络 kN |",
                 "|---|---:|---:|---:|---:|---:|"]
        for cut, result in d["cuts"].items():
            fx = result["oriented_force_increment_n"][0]
            my, mz = result["oriented_moment_increment_nmm"][1:]
            rows.append(f"| {cut} | {fx:.9f} | {my:.6f} | {mz:.6f} "
                        f"| {max(result['signed_rigid_bolt_kn']):.9f} "
                        f"| {result['nominal_rigid_plane_bolt_tension_kn']:.9f} |")
        names = {"axial": "轴力", "shear": "剪力", "my": "绕 y 轴弯矩", "mz": "绕 z 轴弯矩", "torsion": "扭矩"}
        cases = "，".join(f"{name}由 `{d['envelope_controlling_cases'][key]}` 控制" for key, name in names.items())
        if station["evidence_used"]:
            decision = (f"工厂检查采用的 k 从 {station['before_factor']:.12g} 变为 {station['after_factor']:.12g}，"
                        f"利用率从 {station['before_utilization']:.12f} 变为 {station['after_utilization']:.12f}。")
        else:
            decision = (f"工厂检查保留原 k = {station['before_factor']:.12g}，"
                        f"利用率保持 {station['after_utilization']:.12f}。")
        rows += ["",
                 f"最大正增量 {d['measured_bolt_axial_delta_kn']:.10g} kN，刚性平面参考拉力 "
                 f"{d['nominal_rigid_plane_bolt_tension_kn']:.12g} kN，原始比值 {d['raw_ratio']:.12g}，"
                 f"采用系数 **{d['prying_factor']:.12g}**。工厂多工况包络名义拉力为 "
                 f"{d['envelope_max_bolt_tension_kn']:.12g} kN。{cases}。", "",
                 f"U剪 = {station['friction_shear_util']:.12f}，U拉 = {station['friction_tension_util']:.12f}，"
                 f"U承压 = {station['bearing_util']:.12f}。{decision}"
                 f"状态为 `{station['status']}`。接触摩擦系数 {d['shell_friction_coefficient']:.2f}，"
                 f"工厂抗滑系数 {d['factory_slip_factor']:.2f}。", ""]
        if not d["positive_bolt_increment_present"]:
            rows += [f"四栓相对预紧均未增载，最大带符号增量为 {d['max_signed_increment_kn']:.9f} kN。"
                     "系数 1 来自规定下限，不能据此排除其他工况的撬力。", ""]
        if d["signed_max_rigid_bolt_kn"] <= 0:
            rows += ["带符号刚性分配下四栓均无正向名义拉力。该受压工况只能给出绝对值包络的响应比，"
                     "不能验证受拉工况的撬力放大。", ""]
        failed = [r for r in v["after"][BOLT]["locations"] if not r["passed"]]
        if failed:
            sensitivity = v["vehicle_wide_sensitivity"]
            rows += ["在承压和构造条件已满足时，`k上限 = (1 − U剪) / U拉`。"
                     f"原超限组中最严格的共用系数上限为 {sensitivity['common_factor_limit']:.12f}。"
                     "这是简化公式允许的上限，尚未得到其他站点的实测系数。", "",
                     "| 仍超限站 | 板厚 mm | 组合利用率 | k 上限 | 状态 |", "|---|---:|---:|---:|---|"]
            for r in sorted(failed, key=lambda row: -row["governing_util"]):
                rows.append(f"| {r['station_id']} | {r['plate_thickness_mm']:g} | {r['governing_util']:.12f} "
                            f"| {sensitivity['station_factor_limits'][r['station_id']]:.9f} "
                            f"| {r['multi_fidelity_escalation']['status']} |")
            rows.append("")
        rows += [f"拼接 RST SHA-256 为 `{d['rst_sha256']}`。", ""]
    rows += ["## 证据与复验", "",
             "本次按 V4.0 封存护栏构型重建，未验证后续护栏改型。两车使用各自原有规范合同、焊缝及吊挂参数。"
             "工厂检查采用单线程矩阵运算，重新扫描动、静载及服役工况，核对原回执全部既有字段。"
             "若控制沉降标签因舍入改变，仅在相同载荷下逐项核实两个位置的内力均与峰值相差不超过 "
             "1e−9 kN 或 1e−9 kN·m 后保留原标签。"
             "局部实算只覆盖各车一对工作峰值与匹配空载，"
             "并未重演工厂包络的每一个载荷组合。1.25 倍及 1.5 倍原生证明试算保留在 JSON 的 native_proof 中。"
             "本结果不构成实物卸载试验、无损检测、全寿命评定或工程放行。", "",
             f"- [全局清单](../{frames.V4_MANIFEST}) SHA-256 `{doc['global_manifest_sha256']}`",
             f"- [子模型证据](./{evidence.BUNDLE}) SHA-256 `{doc['submodel_evidence_sha256']}`",
             f"- [工厂检查回执](./{RECEIPT}) SHA-256 `{json_hash}`", "",
             "从仓库根目录执行以下只读复验命令。", "", "```powershell",
             r"$py = 'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe'",
             r"& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --offline --output-dir docs/v4_flagships/submodel_v4",
             r"& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel.v41_factory --verify",
             "```", "",
             "连接 WLB 且求解器空闲时可再读原路径，复核 RST、原始输出和所有归档票据。", "",
             "```powershell",
             r"& $py -B -X utf8 -m IntelligentDesignEngine.deep_span.m4_submodel --verify-native --output-dir docs/v4_flagships/submodel_v4",
             "```", ""]
    return "\n".join(rows).encode("utf-8")


def _outputs(doc):
    data = (json.dumps(doc, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n").encode()
    result = {RECEIPT: data, REPORT: _report(doc, sha(data))}
    for raw in result.values():
        require(not find_vendor_markers(raw.decode()), "non-neutral factory report")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="publish once beside the verified evidence")
    mode.add_argument("--verify", action="store_true", help="read-only replay from original inputs")
    parser.add_argument("--output-dir", type=Path, default=evidence.OUTPUT)
    args = parser.parse_args(argv)
    base = evidence.output_location(args.output_dir)
    if args.write and any(os.path.lexists(base / n) for n in (RECEIPT, REPORT)):
        raise FileExistsError("existing receipt or report, use --verify")
    recorded = None
    if args.verify:
        recorded = json.loads((base / RECEIPT).read_bytes())
        digest = recorded.pop("receipt_sha256")
        require(canonical_sha256(recorded) == digest, "factory receipt seal mismatch")
    doc = build(base, recorded)
    outputs = _outputs(doc)
    if args.write:
        require(_outputs(json.loads(outputs[RECEIPT])) == outputs, "report depends on unsaved state")
        with tempfile.TemporaryDirectory(dir=base, prefix=".v41_") as stage:
            for name, raw in outputs.items():
                (Path(stage) / name).write_bytes(raw)
            for name in outputs:
                (Path(stage) / name).rename(base / name)
    for name, raw in outputs.items():
        require(checked_bytes(base / name, sha(raw)) == raw, "factory replay mismatch")
        print(f"PASS {name} SHA-256 {sha(raw)}")
    print("PASS 2 V4 factory replays, engineering_release=False")


if __name__ == "__main__":
    # Importing the package already initializes BLAS. Set thread counts before
    # Python startup to reproduce the V4 labels on nearly tied settlements.
    if any(os.environ.get(k) != "1" for k in THREAD_KEYS):
        env = dict(os.environ, **dict.fromkeys(THREAD_KEYS, "1"))
        cmd = [sys.executable, "-B", "-X", "utf8", "-m", __spec__.name, *sys.argv[1:]]
        raise SystemExit(subprocess.run(cmd, env=env).returncode)
    main()
