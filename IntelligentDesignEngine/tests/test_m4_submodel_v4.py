"""Offline checks for V4 provenance, load resolution and the scope of escalation."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from IntelligentDesignEngine.deep_span.m4_submodel import evidence, global_frames, solver, v41_factory
from IntelligentDesignEngine.deep_span.m4_submodel import run_m4_submodel_verify as runner
from IntelligentDesignEngine.deep_span.m4_submodel.r2_readback import checked_bytes


def test_cli_fixed_threads_and_explicit_control_station(monkeypatch):
    seen = []

    def compile_preview(**kwargs):
        seen.append(kwargs)
        return []

    monkeypatch.setattr(runner, "compile_flagships", compile_preview)
    runner.main(["--compile-only", "--factory-governing", "--preload-n", "155000", "--np", "2"])
    assert seen[0]["factory_governing"] is True and seen[0]["bolt_preload_n"] == 155000
    with pytest.raises(SystemExit):
        runner.main(["--run", "--np", "4"])
    assert len(seen) == 1
    cmd = solver.command(solver.RUNS / "preview", "w2_root")
    assert cmd[cmd.index("-np") + 1] == "2" and "-smp" in cmd
    assert all(Path(solver._environment()[k]) == solver.TMP for k in solver.SCRATCH_KEYS)


def test_no_live_fallback_or_write_into_old_campaigns(monkeypatch, tmp_path):
    for location in (evidence.HISTORICAL, evidence.HISTORICAL / "new", evidence.SEALED,
                     evidence.SEALED.parent / "r2_flagships" / "new"):
        with pytest.raises(ValueError):
            evidence.output_location(location)
    assert global_frames.active_docs("custom") == global_frames.V4
    with pytest.raises(ValueError, match="V4 physics"):
        global_frames.active_docs("fish", "0" * 64)
    frozen = global_frames.v4_manifest()
    monkeypatch.setattr(global_frames, "V4", tmp_path)
    with pytest.raises(FileNotFoundError):
        global_frames.v4_inputs("custom")
    for field, value in (("run_id", "r2r3"), ("stage", "R2-R3"), ("engineering_release", True)):
        (tmp_path / global_frames.V4_MANIFEST).write_text(json.dumps(dict(frozen, **{field: value})), "utf-8")
        with pytest.raises(ValueError, match="V4-PROD"):
            global_frames.v4_inputs("fish")


def test_default_offline_stays_historical_and_explicit_v4_is_read_only(monkeypatch):
    def unexpected_job(*args, **kwargs):
        pytest.fail("an offline command attempted a live operation")

    calls = []
    monkeypatch.setattr(runner, "run", unexpected_job)
    monkeypatch.setattr(solver, "launch", unexpected_job)
    monkeypatch.setattr(solver, "archive", unexpected_job)
    monkeypatch.setattr(evidence, "verify", calls.append)
    runner.main(["--offline"])
    runner.main(["--offline", "--output-dir", str(evidence.OUTPUT)])
    assert len(calls) == 2 and calls[0].parent == evidence.HISTORICAL and calls[1] == evidence.OUTPUT
    assert evidence._bundle(calls[0])["schema"] == evidence.FORMAT
    assert evidence._bundle(calls[1])["schema"] == evidence.V4_FORMAT


def test_incremental_resultants_with_nonzero_clamp_and_two_bending_axes():
    # Analytic free body, with equal and opposite end reactions. The initial
    # clamp contributes to both cuts and must cancel in the increment.
    holes = [(y, z) for y in (-60., 60.) for z in (-80., 80.)]

    def reactions(n, my, mz):
        return {f"CM_CUT_CHORD_{side}": dict(force_n=[sign*n, 0., 0.],
                                            moment_nmm=[0., sign*my, sign*mz])
                for side, sign in (("L", -1), ("R", 1))}

    preload = reactions(1200., 25000., 31000.)
    loaded = reactions(41200., 345000., 511000.)
    reference, ends = v41_factory._rigid_plane(loaded, preload, holes)
    assert reference == pytest.approx(10. + 1. + 2.)
    for cut in ends.values():
        bolt_forces = cut["signed_rigid_bolt_kn"]
        assert sum(bolt_forces) == pytest.approx(40.)
        assert sum(t*z for t, (_, z) in zip(bolt_forces, holes)) == pytest.approx(320.)
        assert sum(-t*y for t, (y, _) in zip(bolt_forces, holes)) == pytest.approx(480.)
    compressive, ends = v41_factory._rigid_plane(reactions(-38800., 345000., 511000.), preload, holes)
    assert compressive == pytest.approx(reference)
    assert all(max(cut["signed_rigid_bolt_kn"]) == pytest.approx(-7.) for cut in ends.values())
    with pytest.raises(ValueError, match="no nominal"):
        v41_factory._rigid_plane(preload, preload, holes)
    with pytest.raises(ValueError, match="four-hole"):
        v41_factory._rigid_plane(loaded, preload, holes[:3])
    with pytest.raises(ValueError, match="invalid cut"):
        v41_factory._rigid_plane(reactions(float("nan"), 0, 0), preload, holes)


def test_settlement_roundoff_requires_both_actions_at_the_same_real_peak():
    labels = ["0/caseA", "-0.4/caseA", "0.4/caseA", "0.4/caseB"]
    values = [90., 90. - 1e-10, 89.5, 90.]
    check = v41_factory._tied_settlements
    assert 0. < check(labels, values, labels[0], labels[1], 90.) < 1e-9
    with pytest.raises(ValueError, match="different controlling"):
        check(labels, values, labels[0], labels[3], 90.)
    with pytest.raises(ValueError, match="does not attain"):
        check(labels, values, labels[0], labels[2], 90.)
    with pytest.raises(ValueError, match="does not attain"):
        check(labels, [90., 90., 90.5, 87.], labels[0], labels[1], 90.)


def test_v4_package_scope_and_independent_receipt_replay():
    base = evidence.OUTPUT
    bundle = evidence._bundle(base)
    assert bundle["schema"] == evidence.V4_FORMAT and len(bundle["runs"]) == 6
    seal = (base / evidence.SEAL).read_text("ascii").split()[0]
    assert solver.sha(checked_bytes(base / evidence.BUNDLE, seal)) == seal
    report = json.loads((base / v41_factory.RECEIPT).read_bytes())
    assert report["submodel_evidence_sha256"] == seal
    assert report["engineering_release"] is False and report["reference_screening_only"] is True
    assert v41_factory.canonical_sha256({k: v for k, v in report.items() if k != "receipt_sha256"}) == report["receipt_sha256"]
    for name, data in v41_factory._outputs(report).items():
        assert checked_bytes(base / name, solver.sha(data)) == data
    manifest = global_frames.v4_manifest()
    for key, design in global_frames.FLAGSHIPS.items():
        vehicle = report["vehicles"][key]
        selected = [r for r in bundle["runs"] if r["joint"]["design_id"] == design]
        assert len(selected) == 3 and all(r["source"]["run_id"] == "v4prod" for r in selected)
        assert all(r["source"]["origin"] == f"docs/v4_flagships/{key}_m2.json" for r in selected)
        splice = next(r for r in selected if r["joint"]["bolt_parts"])
        before = vehicle["before"]
        group = before[v41_factory.BOLT]
        details, receipt = v41_factory._derive(splice, group, seal)
        assert details == vehicle["derivation"]
        assert vehicle["submodel_prying_evidence"] == {group["station_id"]: receipt}
        assert details["target_preload_kn"] == group["pretension_kn"] == 155.
        controls = v41_factory._controls(splice, vehicle)
        assert controls == vehicle["pretension_controls"]
        assert controls["max_lock_drift_mm"] <= 1e-9 and controls["max_beam188_difference_n"] <= .01
        for name in ("extensions_mm", "locked_reactions_n"):
            modified = deepcopy(controls)
            modified["history"][name][-1][0] += 1.
            with pytest.raises(ValueError, match="PRETS179"):
                v41_factory._controls(splice, {"pretension_controls": modified})
        contract = global_frames.v4_json(manifest, key + "_norm_contract.json")
        inputs = vehicle["proof_inputs"]
        assert v41_factory.factory.evaluate_factory_checks(inputs, contract) == before
        replay = v41_factory._apply(inputs, contract, before, receipt)
        assert all(replay[k] == vehicle[k] for k in replay)
        assert receipt["result_sha256"] == seal
        delta = [loaded - initial for loaded, initial in
                 zip(details["step_2_bolt_axial_kn"], details["step_1_preload_kn"], strict=True)]
        assert delta == pytest.approx(details["step_2_minus_step_1_kn"])
        assert receipt["prying_factor"] == pytest.approx(
            max(1., max(delta) / details["nominal_rigid_plane_bolt_tension_kn"]))
        assert not details["pure_prying_isolated"] and not details["all_envelope_states_solved_locally"]
        summary = vehicle["after_summary"]["escalation"]
        assert summary["pending_count"] == max(0, group["failed_count"] - 1)
        assert vehicle["vehicle_wide_sensitivity"]["verified_for_all_stations"] is False
        assert vehicle["measured_station"]["evidence_used"] is (group["governing_util"] > 1.)
        assert set(vehicle["after_summary"]["failed_stations"]) - {group["station_id"]} == (
            set(vehicle["before_summary"]["failed_stations"]) - {group["station_id"]})
        bad = deepcopy(splice)
        bad["launch"]["error_count"] = 1
        with pytest.raises(ValueError, match="splice proof"):
            v41_factory._derive(bad, group, seal)
        with pytest.raises(ValueError, match="splice proof"):
            v41_factory._derive(splice, dict(group, station_id="other"), seal)
        bad = deepcopy(splice)
        bad["independent"]["clamp"][1]["max_penetration_mm"] = .011
        with pytest.raises(ValueError, match="contact qualification"):
            v41_factory._derive(bad, group, seal)
