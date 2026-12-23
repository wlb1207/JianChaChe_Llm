"""Reproduce the Ch. 5 Step 1 experiment or run two new MAPDL batches.

--offline recomputes all statistics and reads both binary results. It never
starts the launcher, writes solver receipts, or refreshes a training pool.
--run-mpp-ansys freezes every corner before calling the existing v180 CLI.
No call to register_case/run_parametric_apdl: their standard finalizers
automatically submit to WLB, explicitly excluded for this experiment.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

import pigp_calibrated_v4 as gp
from pigp_calibrated_v4 import TARGETS, CONSTRAINTS, MATERIALS, Row, v3
import wave3a_cases as cases
import wave3a_evidence as legacy
import dynamic_case_registry as registry
from design_space_contract import mapping_review
from fea_post_audit import audit_rst, bridge_contours
from solver_execution_lock import solver_execution_lock
from solver_storage import nt, solver_environment

ap = registry.ap
ROOT = gp.HERE.parents[1]
DOCS = ROOT / "docs"
STUDY = cases.RUN_ROOT / "wave5_step1_mpp_20261222"
PYTHON = Path(r"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe")
EXE = Path(r"E:\ANSYS18\ANSYS18.0\Ansys18\ANSYS Inc\v180\ANSYS\bin\winx64\ANSYS180.exe")
EVIDENCE = DOCS / "wave5_step1_pigp_v4_evidence.json"
REPORT = DOCS / "wave5_step1_pigp_v4_report.md"
FIGURE = DOCS / "fig_wave5_step1_pigp_v4_calibration"
FROZEN = {
    "clean_pigp_v3.py": "e6f9b3ea88016562f0ac1795b8e8138a5a757e7c777579357d47559ac04344ab",
    "clean_pigp_v3_dataset.csv": "90b428a550fecea827d89870667275f92c0b6b8f690387b08713c4fd1097579f",
    "wave4c_clean_dataset.csv": "1c7a5a99debc02eb15f4c3d4efd4c392dfc727b6aa2f27ae7b8c309bcdcf8e15",
    "pigp_legacy_217_audit.csv": "05189bc9576d3a75f0640868a597ee4a429409c599a11d3458390d711c5f7d70",
    "design_space_contract.json": "ffcfefea65db578c08747a868c9a9c6a0bdfd377dccd31f8ad0aa7af27d1375f",
    "cross_layout_pigp.py": "87d517a8564ed1a5bb12853df21cd94696f8841381bb93c34a80396831ba7237",
    "wave3a_cases.py": "15b8b6d00e6b8e98bbd89b21f6a096c23dc924975ec47b73a88ce3e175e3b4b3",
    "build_parametric_apdl.py": "e400861a7562a970516f862e64d063a9ac4243e1a594bbc3b3e933c891b5812a",
    "wave4c_cases.py": "c6f0089bd26d92c036a9aaf29289ecffd60c9cb48b60fe79b6b4bb09289aa32a",
    "wave4c_dataset_builder.py": "ddf09494fa8690e7a2d1dcc329e97750bb3473fe206298fc1253b79cad2ee910",
    "wave3c_evidence.json": "8a5acddbb20154cf0128cf7ebe6e96b21d7dcb8dfcbfc5f5ce3264899fd11008",
    "wave4a_evidence.json": "f84a7253e5735a2ec2c5f020ee1ae324a1ce593ca8572c11ea42f4be23d318d1",
    "wave4b_kb_evidence.json": "7f0ef692869aaa7be1eddd3507e61749d2748568386e269fc9b6783bfebd3de2",
    "wave4c_evidence.json": "8736a1eba250c298e1fd31dd8b4bed3f1af46e8c0c58fbb55ccabb07c4f2c56f",
    "physics_convention_lock.json": "b152010cac4c20a4a1a2f7c9c03ef48548431c9c281042cb38eda20ac0b8488c",
    "physics_convention_lock.md": "5dae4d305f34a00d983b76e2684618f017d13e447e063b89ff1e2db7d2b319a7",
}
STEPS = {k: i for i, k in enumerate("LC1 LC2 LC3 LC4 LC5 LC6 LC7_P35 LC7_P17 LC8 LC9 LC10".split(), 1)}
P35_RESELECT = re.compile(r"CMSEL,S,ND_BM_MID\s+NSEL,R,LOC,Z,20\.0,100\.0\s+"
                          r"\*GET,NBM1,NODE,0,NUM,MIN\s+NSEL,R,LOC,Z,1250\.0,1330\.0\s+"
                          r"\*GET,NBM2,NODE,0,NUM,MIN")
INPUT_FILES = ("design.json", "analysis.json", registry.TSV, "case.mac")
RESULT_FILES = ("runner.json", "case.out", "case.err", "case.rst", "metrics.csv", "roof.csv",
                "p16_uy.csv", "wind_faces.csv", "stair_nodes.csv")
NAMES = ("质量", "LC2 梁挠度", "LC2 全局挠度", "LC2 主域应力", "LC5 端位移", "控制下挠", "组合 B 字段")
UNITS = ("kg", "mm", "mm", "MPa", "mm", "mm", "MPa")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def encode(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def sha(path: Path) -> str:
    return registry.sha256(path)


def create(path: Path, data: bytes):
    with path.open("xb") as out:
        out.write(data)


def sealed_inputs() -> dict[str, str]:
    current = {}
    for name, expected in FROZEN.items():
        p = (DOCS if name.startswith(("wave3c_", "wave4a_", "wave4b_", "wave4c_evidence",
                                      "physics_convention_")) else gp.HERE) / name
        current[p.relative_to(ROOT).as_posix()] = value = sha(p)
        check(value == expected, f"Sealed source drift: {name}")
    return current


def macro_inputs(x, folder=None, *, solver="pcg4"):
    """Run the same 3A geometry/section and load mapping without a WLB submission."""
    spec = cases.design(n1=x["n1"], n2=x["n2"], b=x["upper_b"], h=x["upper_h"], t=x["upper_t"],
                        material=x["material"], inner_delta=x["inner_delta_mm"], arm_delta=x["arm_delta_mm"])
    content, design, settings, source = registry._inputs(spec, cases.analysis(linear_solver=solver))
    registry._check_supports(design)
    check(mapping_review(design)["apdl_geometry_passed"], "Geometry mapping rejected")
    ok, errors = legacy.exact_unified_physics(design, settings)
    check(ok, str(errors))
    bridge = dict(design["bridge"], outline=design.get("outline"))
    bridge_contours(bridge, 0.)
    check(source.name == registry.TSV and sha(source) ==
          "de188510d4ede0176e9fccfcbf9f08183f8b14fe2913917f4f3bffb4a5d11d58", "P16 datum changed")
    params = registry._params(design, settings, folder or source.parent)
    cmd, meta = ap.render_apdl_macro(params)
    macro = cmd.replace("\n", os.linesep).encode("ascii")
    check(meta["convention_version"] == "0A-3A" and meta["step_map"] == STEPS
          and params.keypoint_decimals == 9 and params.equilibrium_moment_tol_nmm == 2.
          and not params.do_modal and not params.do_fatigue and not params.do_png,
          "Changed static protocol")
    keys = ("n1 n2 upper_b upper_h upper_t lower_b lower_h lower_t web_t col70_t tower_t "
            "inner_delta_mm arm_delta_mm live_total_n wind_q_pa arm_angle_deg material "
            "measured_web_override").split()
    check(all(getattr(params, key) == x[key] for key in keys), "Registry/proxy disagreement")
    expected = dict(N1_BAYS=x["n1"], N2_BAYS=x["n2"], UPPER_T=x["upper_t"], LOWER_T=x["lower_t"],
                    WEB_T=x["web_t"], ARM_RESID_MM=x["arm_delta_mm"], TRUSS_E=206000.,
                    L_SPAN_MM=1050*x["n1"] + 2*x["inner_delta_mm"],
                    WIND_Q_PA=125., WIND_CX=1.30, LIVE_MID_N=10000., LIVE_END_N=5000.)
    actual = {}
    for key, value in expected.items():
        tokens = re.findall(rf"^{key} = ([-+.0-9Ee]+)$", cmd, re.M)
        check(len(tokens) == 1 and float(tokens[0]) == value, f"APDL {key} mismatch")
        actual[key] = float(tokens[0])
    for zone in ("UPPER", "LOWER"):
        check("SECDATA," + ",".join(zone+"_"+k for k in "HBTTTT") in cmd, "HREC order mismatch")
    lc2 = meta["load_plan"]["steps"]["LC2"]
    check(lc2["zones_n"] == {"mid": 10000., "L": 10000.} and lc2["mode"] == "plate",
          "LC2 did not receive the full eccentric load")
    proof = dict(macro_sha256=digest(macro), tokens=actual, arm_offset_xy_mm=meta["arm_offset_xy_mm"],
                 pin_x_mm=[meta["x_pin_l_mm"], meta["x_pin_r_mm"]], l_cant_mm=meta["l_cant_mm"],
                 wind_anet_m2=meta["wind_anet_m2"], lc2=lc2, geometry_passed=True,
                 linear_solver=solver, step_map=meta["step_map"], p16_source_sha256=sha(source))
    return (content, encode(settings), source.read_bytes(), macro), params, meta, bridge, proof


def freeze_search(rows):
    model = gp.CalibratedPiGp.fit(rows)
    searches = gp.search_mpp(model, rows)
    for search in searches:
        for corner in search["corners"]:
            corner["apdl"] = macro_inputs(corner["inputs"])[-1]
    return dict(dataset_sha256=sha(gp.DATASET), training_n=len(rows),
                selection="argmin over box vertices and four constraints of 1 - UCB95 / limit",
                searches=searches)


def run_solver(folder: Path, blobs):
    """Only invocation of the launcher. Never use a folder containing an old job."""
    check(Path(sys.executable) == PYTHON and EXE.is_file(), "Expected project Python and v180")
    nt.real_directory(folder.parent)
    folder.mkdir()
    nt.real_directory(folder)
    ap._check_job_directory(folder, "case")
    for name, blob in zip(INPUT_FILES, blobs, strict=True):
        create(folder / name, blob)
    env = solver_environment(folder)
    cmd = [str(PYTHON), "-B", "-X", "utf8", str(ap.MAPDL_RUNNER), "run", str(folder/"case.mac"),
           "--jobname", "case", "--workdir", str(folder), "--np", "2", "--tmp-dir", env["TEMP"],
           "--ansys-exe", str(EXE), "--timeout", "86400", "--json"]
    proc = subprocess.run(cmd, cwd=folder, env=env, capture_output=True, stdin=subprocess.DEVNULL,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    check(proc.stdout, f"No MAPDL report in {folder}; launcher exit {proc.returncode}")
    report = json.loads(proc.stdout)
    keys = ("ok", "exit_code", "elapsed_seconds", "executable", "version_tag", "script_path",
            "workdir", "tmp_dir", "jobname", "out_path")
    record = {k: report[k] for k in keys}
    record.update(launcher_exit=proc.returncode, executable_sha256=sha(EXE),
                  launcher_sha256=sha(ap.MAPDL_RUNNER),
                  error_count=report["err_report"]["error_count"],
                  warning_count=report["err_report"]["warning_count"])
    create(folder/"runner.json", encode(record))
    check(proc.returncode == 0, f"MAPDL launcher exit {proc.returncode}, see {folder}")


def check_log(folder: Path) -> Row:
    record = json.loads((folder / "runner.json").read_bytes())
    check(record["ok"] is True and record["version_tag"] == "v180"
          and Path(record["executable"]) == EXE and Path(record["workdir"]) == folder
          and Path(record["script_path"]) == folder/"case.mac" and record["jobname"] == "case"
          and record["exit_code"] == record["launcher_exit"] == record["warning_count"] == record["error_count"] == 0
          and not os.path.lexists(folder/"case.lock"), "MAPDL log or exit failure")
    out, err = ((folder/name).read_text("ascii", errors="replace") for name in ("case.out", "case.err"))
    check("ANSYS RUN COMPLETED" in out and re.search(r"Release:\s+Release 18\.0\s+Build:\s+18\.0", out)
          and not re.search(r"\*\*\*\s*(ERROR|FATAL|WARNING)\s*\*\*\*", out + err, re.I),
          "Expected a completed 18.0 batch without errors or warnings")
    for kind in ("ERROR", "WARNING"):
        counts = re.findall(rf"NUMBER OF {kind}\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)", out, re.I)
        check(counts and all(int(n) == 0 for n in counts), f"Unclean {kind} count")
    return record


def check_metrics(folder, params, meta, bridge):
    metrics = {}
    with (folder/"metrics.csv").open(encoding="ascii", newline="") as f:
        for r in csv.DictReader(f):
            key = r["metric"].strip()
            check(key not in metrics and math.isfinite(float(r["value"])), "Invalid metric " + key)
            metrics[key] = float(r["value"])
    check({"mass_tot_kg", "lc2_beam_uymin_mm", "lc2_global_uymin_mm", "lc5_uytip_mm",
           "lc2_smain_mpa"}.issubset(metrics), "Missing target")
    audit = ap.evaluate_apdl_metrics(metrics, params)
    check(audit["sup_ok"] and audit["eq_ok"] and audit["lc7_status"] == "SPLIT_VERIFIED"
          and audit["evidence_status"] != "MISSING_RESULT", "Incomplete APDL audit")
    p16 = ap.audit_p16_results(folder, meta, metrics, params)
    check(p16["roof_csv"]["ok"], "P16 bearing failure")
    post = audit_rst(folder/"case.rst", meta, metrics, params, bridge)
    check({name: step["index"] for name, step in post["steps"].items()} == STEPS, "RST step order")
    gap = abs(metrics["lc2_beam_uymin_mm"] - metrics["lc2_global_uymin_mm"])
    status = dict(max_force_error_n=post["max_force_error_n"], max_moment_error_nmm=post["max_moment_error_nmm"],
                  global_beam_gap_mm=gap, max_abs_residual=post["max_abs_residual"])
    check(post["ok"] and not post["failures"] and status["max_force_error_n"] <= .01
          and status["max_moment_error_nmm"] <= 2. and gap <= 5.,
          f"Failed independent RST audit: {status}, {post['failures']}")
    for sec in ("11", "12"):
        section = post["beam_properties"][sec]
        check(section["passed"] and abs(section["rst_area_mm2"] -
              gp._area(params.upper_b, params.upper_h, params.upper_t)) < .001, "Wrong wall in RST")
    check(abs(metrics["l_span_mm"] - meta["l_span_mm"]) < .01
          and abs(metrics["l_cant_mm"] - meta["l_cant_mm"]) < .01, "Incorrect realized span")
    values = legacy._target_values(metrics)
    raw = {k: values[k] for k in TARGETS}
    truth = dict(zip(TARGETS, gp.observations(raw).tolist(), strict=True))
    envelope = {lc: metrics[lc.lower()+"_smain_mpa"] for lc in ("LC2", "LC8", "LC9", "LC10")}
    signed_down = {lc: metrics[lc.lower()+"_global_uymin_mm"] for lc in envelope}
    details = dict(status, step_map=STEPS, support_verified=True, p16_bearing_verified=True,
                   lc7=audit["lc7_status"], rst_mass_error_kg=post["mass"]["error_kg"],
                   rst_sections=post["beam_properties"], max_ems_error_mpa=post["max_ems_error_mpa"],
                   rst_residuals={k: {a: step[a] for a in ("residual", "incremental_residual", "live_and_wind")}
                                  for k, step in post["steps"].items()},
                   rst_contrasts=post["contrasts"], lc2_beam_gap_definition="abs(LC2_global_UYmin - LC2_beam_UYmin)",
                   raw_targets=raw, truth=truth, combination_steps_mpa=envelope,
                   actual_combination_b_mpa=max(envelope.values()), combination_uymin_mm=signed_down,
                   actual_combination_down_mm=-min(signed_down.values()),
                   min_support_rfy_n=min(pin["reactions"][1] for step in post["steps"].values()
                                         for pin in step["supports"]),
                   clearance_min_mm=post["clearance"]["minimum"]["clearance_mm"],
                   engineering_release=False, violations=audit["violations"])
    return details


def read_case(batch: Path, search: Row) -> Row:
    """Regenerate the input, read raw APDL metrics and audit the binary, also offline."""
    corner = search["corners"][0]
    solver = corner["apdl"]["linear_solver"]
    folder = batch / search["case_id"]
    nt.real_directory(folder)
    for name in (*INPUT_FILES, *RESULT_FILES):
        nt.plain(folder / name)
    check(not os.path.lexists(folder/"archive_receipt.json"), "Expected local research storage")
    runner = check_log(folder)
    blobs, params, meta, bridge, proof = macro_inputs(corner["inputs"], folder, solver=solver)
    for name, blob in zip(INPUT_FILES, blobs, strict=True):
        check((folder / name).read_bytes() == blob, f"Input changed: {name}")
    check(proof == corner["apdl"], "Frozen macro changed")
    details = check_metrics(folder, params, meta, bridge)
    hashes = {k: sha(folder/k) for k in (*INPUT_FILES, *RESULT_FILES)}
    return dict(case_id=search["case_id"], case_dir=str(folder), solver=solver, runner=runner,
                status="VERIFIED_LOCAL_ONLY", convention="0A-3A", files_sha256=hashes,
                rst_sha256=hashes["case.rst"], rst_bytes=(folder/"case.rst").stat().st_size,
                plan_sha256=sha(batch/"plan.json"), inputs=corner["inputs"], apdl=proof,
                structure_fingerprint=corner["structure_fingerprint"], **details)


def comparison(receipt: Row, search: Row) -> Row:
    pairs = {}
    for name, p in search["corners"][0]["responses"].items():
        y = receipt["truth"][name]
        pairs[name] = dict(p, ansys=y, signed_error_pct=100*(p["mean"]/y - 1),
                           covered95=p["lower95"] <= y <= p["upper95"], under_ucb95=y <= p["ucb95"])
    return dict(receipt, control=search["target"], comparisons=pairs)


def new_batch():
    nt.check_volume("E:\\", nt.SOURCE)
    nt.real_directory(STUDY, create=True)
    for i in range(1, 10000):
        folder = STUDY / f"batch_{i:04d}"
        if not os.path.lexists(folder):
            folder.mkdir()
            nt.real_directory(folder)
            return folder
    raise FileExistsError("No unused batch ID")


def mpp_experiment(plan: Row, *, live: bool, batch_name=None):
    """Two serial jobs; offline strictly authenticates the published batch."""
    with solver_execution_lock(cases.RUN_ROOT, read_only=True):
        if live:
            batch = new_batch()
            create(batch/"plan.json", encode(plan))
        else:
            check(isinstance(batch_name, str) and re.fullmatch(r"batch_[0-9]{4}", batch_name),
                  "Missing local MAPDL batch ID")
            batch = STUDY/batch_name
            nt.real_directory(batch)
            nt.plain(batch/"plan.json")
        check((batch/"plan.json").read_bytes() == encode(plan), "Selection or prediction drift")
        results = []
        for search in plan["searches"]:
            corner = search["corners"][0]
            folder = batch/search["case_id"]
            if live:
                print(f"MAPDL 18.0 {folder} | {search['target']} | g={corner['min_margin']:.6f}", flush=True)
                blobs, *_, proof = macro_inputs(corner["inputs"])
                check(proof == corner["apdl"], "Pre-launch macro mismatch")
                run_solver(folder, blobs)
            receipt = read_case(batch, search)
            path = folder/"step1_receipt.json"
            if live:
                create(path, encode(receipt))
            nt.plain(path)
            check(path.read_bytes() == encode(receipt), "Receipt differs from MAPDL read-back")
            record = comparison(receipt, search)
            record["receipt_sha256"] = sha(path)
            record["p35_diagnostic"] = p35_check(folder)
            results.append(record)
            focus = record["comparisons"][search["target"]]
            print(f"{search['case_id']} | 11 steps | F={receipt['max_force_error_n']:.8g} N "
                  f"M={receipt['max_moment_error_nmm']:.8g} Nmm gap={receipt['global_beam_gap_mm']:.4f} mm "
                  f"| mean={focus['mean']:.4f} ansys={focus['ansys']:.4f} "
                  f"UCB={focus['ucb95']:.4f} | RST {receipt['rst_sha256']}", flush=True)
        mpp = dict(batch=batch.name, path=str(batch), plan=plan, cases=results)
        mpp["excluded_attempts"] = earlier_attempts(mpp)
        return mpp


def calibration_record(model):
    n = len(model.fingerprints)
    k = gp.rank95(n)
    scores = model.signed
    finite = k <= n
    return dict(n_train=n, rank=k, level=k/n, finite=finite, inner_refits=n, omitted=list(model.fingerprints),
                target_order=list(TARGETS), loo_log_residual_mean=model.loo_mean.tolist(),
                loo_sigma=model.loo_sigma.tolist(), signed_scores=scores.tolist(),
                absolute_scores=np.abs(scores).tolist(),
                q_absolute=gp._order(abs(scores), k).tolist() if finite else None,
                q_signed=gp._order(scores, k).tolist() if finite else None)


def predict_fold(train, test, label):
    """Fit both algorithms on identical cases, predict from whitelisted inputs."""
    for key in ("case_id", "structure_fingerprint"):
        check({r[key] for r in train}.isdisjoint(r[key] for r in test), f"Outer overlap in {key}")
    baseline = v3.CleanPiGpModel.fit(train)
    model = gp.CalibratedPiGp.fit(train)
    calibration = calibration_record(model)
    records = []
    for row in test:
        x = gp.project(row)
        pair = {}
        for name, predictor in (("v3", baseline), ("v4", model)):
            raw = predictor.predict(x)["responses"]
            pair[name] = {t: {k: p[k] if math.isfinite(p[k]) else None
                              for k in ("mean", "lower95", "upper95", "ucb95")}
                          for t, p in raw.items()}
            if name == "v4" and not calibration["finite"]:
                for p in pair[name].values():
                    p.update(lower95=None, upper95=None, ucb95=None)
        records.append(dict(fold=label, case_id=row["case_id"], fingerprint=row["structure_fingerprint"],
                            material=row["material"], predictions=pair))
    return records, calibration


def evaluate_split(rows, ids, label):
    held = set(ids)
    train = [r for i, r in enumerate(rows) if i not in held]
    test = [rows[i] for i in ids]
    predicted, cal = predict_fold(train, test, label)
    for row, rec in zip(test, predicted, strict=True):
        rec["actual"] = dict(zip(TARGETS, gp.observations(row).tolist(), strict=True))
    return predicted, dict(fold=label, test_indices=list(ids), test_ids=[r["case_id"] for r in test],
                           train_ids=[r["case_id"] for r in train], calibration=cal)


def metrics(records, name):
    result = {}
    for target in TARGETS:
        actual = np.array([rec["actual"][target] for rec in records])
        p = [rec["predictions"][name][target] for rec in records]
        err = np.array([v["mean"] for v in p]) - actual
        row = dict(n=len(p), rmse=float(np.sqrt(np.mean(err**2))),
                   mape_pct=float(100*np.mean(abs(err)/actual)), bias=float(err.mean()))
        if all(v["upper95"] is not None for v in p):
            lo, hi, ucb = (np.array([v[k] for v in p]) for k in ("lower95", "upper95", "ucb95"))
            inside = (lo <= actual) & (actual <= hi)
            row.update(covered95=int(sum(inside)), picp95_pct=float(100*inside.mean()),
                       mpiw=float(np.mean(hi-lo)), mpiw_pct=float(100*np.mean((hi-lo)/actual)),
                       covered_ucb95=int(sum(actual <= ucb)),
                       ucb95_coverage_pct=float(100*(actual <= ucb).mean()),
                       missed_ids=[a["case_id"] for a, ok in zip(records, inside) if not ok],
                       exceeded_ucb95_ids=[a["case_id"] for a, ok in zip(records, actual <= ucb) if not ok])
        else:
            row.update(covered95=None, picp95_pct=None, mpiw=None, mpiw_pct=None, covered_ucb95=None,
                       ucb95_coverage_pct=None, missed_ids=None, exceeded_ucb95_ids=None)
        result[target] = row
    return result


def safety(records, name):
    entries = []
    for row in records:
        for target, limit in CONSTRAINTS.items():
            actual, point = row["actual"][target], row["predictions"][name][target]
            unsafe, passed = actual > limit, point["ucb95"] <= limit
            entries.append(dict(case_id=row["case_id"], fold=row["fold"], target=target, limit=limit,
                                actual=actual, mean=point["mean"], ucb95=point["ucb95"],
                                exceeded=unsafe, screened_safe=passed, false_safe=unsafe and passed,
                                false_alarm=not unsafe and not passed, mean_false_safe=unsafe and point["mean"] <= limit))
    count = sum(e["false_safe"] for e in entries)
    return dict(count=count, checked=len(entries), rate_pct=100*count/len(entries),
                true_exceedances=sum(e["exceeded"] for e in entries),
                unique_cases_exceeding=len({e["case_id"] for e in entries if e["exceeded"]}),
                screened_safe=sum(e["screened_safe"] for e in entries),
                false_alarm=sum(e["false_alarm"] for e in entries),
                mean_false_safe=sum(e["mean_false_safe"] for e in entries), decisions=entries)


def invariance(rows):
    typed = [dict(row, **gp.native(row)) for row in rows]
    aa, bb = (gp.CalibratedPiGp.fit(pool) for pool in (rows, typed))
    feature_diff = float(abs(aa.features-bb.features).max())
    byte_equal = aa.features.tobytes() == bb.features.tobytes()
    prediction_diff = 0.
    for row, num in zip(rows, typed, strict=True):
        raw = aa.predict(gp.project(row))
        for val in (aa.predict(gp.project(num)), bb.predict(gp.project(num))):
            byte_equal &= encode(raw) == encode(val)
            for t in TARGETS:
                for k in raw["responses"][t]:
                    prediction_diff = max(prediction_diff, abs(raw["responses"][t][k]-val["responses"][t][k]))
    pos = v3.FEATURE_NAMES.index("half_section_flag")
    v3_mismatch = sum(v3.physics_prior(x)["features"][pos] != v3.physics_prior(y)["features"][pos]
                      for x, y in zip(rows, typed))
    return dict(n=len(rows), v3_half_bay_mismatches=v3_mismatch, byte_equal=byte_equal,
                feature_max_abs_diff=feature_diff, prediction_max_abs_diff=prediction_diff,
                max_abs_diff=max(feature_diff, prediction_diff))


def ood_check(rows):
    from wave4a_ablation_runner import _custom_material_card, _custom_sample
    model = gp.CalibratedPiGp.fit(rows)
    base = gp.project(rows[0])
    records = []
    with _custom_material_card():
        for name, sample in (
            ("angle_45_deg", dict(base, arm_angle_deg=45.)),
            ("custom_new_material", _custom_sample([base])),
            ("multi_zone_material", dict(base, material_profile=dict(truss="Q355B", plate="5052-H32",
                                                                    portal="Q355B", guard="Q355B"))),
            ("span_8x8", dict(base, n1=8, n2=8)),
            ("upper_h_150", dict(base, upper_h=150.)),
            ("live_total_30000_n", dict(base, live_total_n=30000.)),
        ):
            gate = model.gate(sample)
            rejected = (gate["status"] == gp.OOD and not gate["allow_surrogate_decision"]
                        and gate["requires_direct_ansys"] and gate["prediction"] is None)
            records.append(dict(probe_id=name, rejected=rejected, inputs=sample, gate=gate))
    return dict(rejected=sum(r["rejected"] for r in records), checked=len(records),
                probes=records, in_domain_control=model.gate(gp.project(rows[0]))["status"])


def mass_ledger_review(ledger, lomo):
    """Post-prediction diagnostics only. Pair by ID, never by order."""
    grade = lomo["6061-T6"]
    rows = grade["out_of_fold"]
    parts = [ledger[r["case_id"]] for r in rows]
    measured = np.array([r["actual"]["mass_kg"] for r in rows])
    design = np.array([v["m_prior"] for v in parts])
    mapped = design*np.exp([v["apdl_log_offset"] for v in parts])
    return dict(grade="6061-T6", n=len(parts), density_kg_m3=[2700, 7850],
                switched_design=list(gp.BEAM_GROUPS[:5]), fixed_design=list(parts[0]["steel_components_kg"])[5:],
                additional_switched_in_macro=["tower", "flanges", "guard", "portal_seat"],
                material_card_3a=cases.material_profile("6061-T6"),
                wireframe_geometry_sha256=sha(ap.BASELINE_CSV),
                exogenous_coefficients_kg=dict(groups=list(gp.BEAM_GROUPS), base=gp.REFERENCE.tolist(),
                                                mid_bay=gp.MID_BAY.tolist(), arm_pair=gp.ARM_PAIR.tolist(),
                                                arm_per_mm=gp.ARM_PER_MM.tolist()),
                design_prior_vs_apdl_mape_pct=float(100*np.mean(abs(design/measured-1))),
                mapped_prior_vs_apdl_mape_pct=float(100*np.mean(abs(mapped/measured-1))),
                steel_only_fit_mape_pct=grade["v4"]["mass_kg"]["mape_pct"],
                independent_weighing=False, fitted_aluminium_coefficients=False)


def historical_diagnostics(rows):
    """Post hoc source cross-check on E only. No access to archived RST files.

    The GP and its scores have already been computed from the CSV. These
    additional output fields never determine folds, weights, kernels or bounds.
    """
    records, groups = [], {}
    for row in rows:
        key = row["case_id"]
        check(re.fullmatch(r"[\w-]+/[\w.-]+", key) and not key.endswith(("/.", "/..")), "Unexpected case path")
        folder = cases.RUN_ROOT/key
        nt.real_directory(folder)
        mac, csv_path = folder/"case.mac", folder/"metrics.csv"
        nt.plain(mac)
        nt.plain(csv_path)
        text = mac.read_text("ascii")
        metrics = legacy.read_metrics(csv_path)
        derived = legacy._target_values(metrics)
        check(all(float(row[t]) == derived[t] for t in TARGETS), f"Historical target mismatch {key}")
        nested = P35_RESELECT.search(text) is not None
        independent = "NBM2 = NODE(3277.5,454.0,1290.0)" in text
        check(nested != independent, "Unclassified P35 selection in " + key)
        method = re.search(r"^EQSLV,(\w+)", text, re.M)
        eqslv = method[1] if method else "UNSPECIFIED"
        values = {step: metrics[step.lower()+"_global_usum_mm"] for step in STEPS}
        check(all(math.isfinite(v) and v >= 0. for v in values.values()), "Invalid global displacement")
        peak = max(values, key=values.get)
        record = dict(case_id=key, macro_sha256=sha(mac), metrics_sha256=sha(csv_path),
                      target_fields_matched=len(TARGETS), nested_disjoint_z_reselections=nested,
                      eqslv=eqslv, global_usum_mm=values, peak_step=peak, peak_usum_mm=values[peak])
        if row["material"] == "6061-T6":
            source = folder/"design.json"
            nt.plain(source)
            profile = json.loads(source.read_bytes())["material_profile"]
            macro_tokens = ("TRUSS_RHO = 2.700000E-09", "GUARD_RHO = 2.700000E-09",
                            "DK_RHO = 7.850000000E-09", "M_G4_KG = V_TMP*TRUSS_RHO*1000.0",
                            "M_FLG_KG = V_TMP*TRUSS_RHO*1000.0", "M_GRD_KG = V_TMP*GUARD_RHO*1000.0")
            check(all(token in text for token in macro_tokens), "Different aluminium material assignment")
            record.update(design_sha256=sha(source), card=profile, density_and_component_tokens=list(macro_tokens))
        records.append(record)
        groups.setdefault(("successive" if nested else "independent", eqslv), []).append(values[peak])
    counts = [dict(selection=k[0], eqslv=k[1], n=len(v), over_1m=sum(a > 1000 for a in v),
                   min_peak_mm=min(v), max_peak_mm=max(v)) for k, v in sorted(groups.items())]
    return dict(n=len(records), total_fields=len(records)*len(TARGETS), root=str(cases.RUN_ROOT),
                diagnostic_threshold_mm=1000., use_in_gp=False, historical_binary_attribution=False,
                successive=sum(s["nested_disjoint_z_reselections"] for s in records),
                peak_above_1m=sum(s["peak_usum_mm"] > 1000. for s in records),
                lc2_above_1m=sum(s["global_usum_mm"]["LC2"] > 1000. for s in records),
                groups=counts, records=records)


def offline_statistics(rows):
    folds, records = [], []
    for label, ids in enumerate(v3.stratified_folds(rows, 5), 1):
        sample, split = evaluate_split(rows, ids, label)
        records.extend(sample)
        folds.append(split)
    check(sorted(i for f in folds for i in f["test_indices"]) == list(range(len(rows))), "Fold partition")
    models = ("v3", "v4")
    cv = {m: metrics(records, m) for m in models}
    baseline = v3.evaluate_cv(rows)
    for t in TARGETS:
        for k in ("rmse", "mape_pct", "picp95_pct"):
            check(math.isclose(baseline[t][k], cv["v3"][t][k], rel_tol=1e-12), "Different v3 baseline")
    stratified, lomo = {}, {}
    for mat in MATERIALS:
        sample = [r for r in records if r["material"] == mat]
        stratified[mat] = {m: metrics(sample, m) for m in models}
        held = [i for i, r in enumerate(rows) if r["material"] == mat]
        preds, split = evaluate_split(rows, held, mat)
        lomo[mat] = dict(n=len(held), split=split, out_of_fold=preds, **{m: metrics(preds, m) for m in models})
    safe = {m: safety(records, m) for m in models}
    eq, ood = invariance(rows), ood_check(rows)
    check(all(cv["v4"][t]["picp95_pct"] >= 95. for t in TARGETS), "Coverage criterion failed")
    check(safe["v4"]["checked"] == 224 and not safe["v4"]["count"], "Unsafe UCB screen")
    check(eq["byte_equal"] and eq["max_abs_diff"] == 0 and ood["rejected"] == 6, "Encoding or OOD failure")
    ledger = {r["case_id"]: gp.mass_components(r) for r in rows}
    return dict(cv5=dict(n=len(records), folds=folds, strata=stratified, out_of_fold=records, **cv),
                lomo=lomo, false_safe=safe, ood=ood, invariance=eq,
                full_calibration=calibration_record(gp.CalibratedPiGp.fit(rows)),
                mass_ledger=ledger, mass_review=mass_ledger_review(ledger, lomo),
                historical_diagnostics=historical_diagnostics(rows),
                aliases=dict(combo_equals_lc2=sum(r[TARGETS[3]] == r[TARGETS[6]] for r in rows),
                             governing_equals_lc2_global=sum(abs(float(r[TARGETS[2]])) == float(r[TARGETS[5]])
                                                            for r in rows)))


def _check_layout(fig, qa):
    """Native text and plot box audit; keep the optional PDF diagnostics off-repo."""
    from matplotlib.text import Text
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    rectangles = [np.array(ax.get_window_extent(renderer).bounds)*72/fig.dpi for ax in fig.axes]
    a, b, c, d = rectangles
    deviations = [np.ptp(np.stack(rectangles)[:, k]) for k in (2, 3)]
    deviations.extend([abs(a[0]-c[0]), abs(b[0]-d[0]), abs(a[1]-b[1]), abs(c[1]-d[1])])
    check(max(deviations) <= 1.5, "Panel alignment drift")
    boxes = []
    for obj in fig.findobj(Text):
        if not obj.get_visible() or not obj.get_text().strip():
            continue
        bb = obj.get_window_extent(renderer)
        check(bb.x0 >= 0 and bb.x1 <= fig.bbox.width and bb.y0 >= 0 and bb.y1 <= fig.bbox.height,
              f"Clipped text {obj.get_text()}")
        for text, box in boxes:
            check(not bb.overlaps(box), f"Overlapping labels {text}, {obj.get_text()}")
        boxes.append((obj.get_text(), bb))
    if qa:
        nt.real_directory(qa, create=True)
        scripts = Path.home()/".codex"/"skills"/"nature-figure"/"scripts"
        if (scripts/"audit_panel_alignment.py").is_file():
            sys.path.insert(0, str(scripts))
            try:
                from audit_panel_alignment import require_matplotlib_panel_alignment
                require_matplotlib_panel_alignment(fig, panel_ids=list("abcd"), tolerance_pt=1.5,
                    gutter_tolerance_pt=1.5, strict=True, json_out=qa/"alignment.json")
            finally:
                sys.path.pop(0)
        fig.savefig(qa/"calibration.pdf", metadata={"CreationDate": None})
    return dict(text_boxes=len(boxes), overlapping_boxes=0, clipped_boxes=0,
                axes_pt=[np.round(r, 3).tolist() for r in rectangles], max_alignment_error_pt=float(max(deviations)))


def figure(data, qa=None):
    """Material transfer, marginal calibration, case-level errors, external FE challenge."""
    import xml.etree.ElementTree as ET
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from PIL import Image

    ink, muted, teal, red, gold = "#172F42", "#62788C", "#006F79", "#BE3838", "#B76013"
    font = "Microsoft YaHei"
    settings = {"font.family": "sans-serif", "font.sans-serif": [font, "SimHei", "Arial", "DejaVu Sans"],
                "font.size": 7.4, "text.color": ink,
                "axes.labelcolor": ink, "axes.edgecolor": muted, "axes.linewidth": .65,
                "axes.spines.right": False, "axes.spines.top": False, "axes.unicode_minus": False,
                "xtick.color": ink, "ytick.color": ink, "xtick.major.size": 2.8, "ytick.major.size": 0,
                "legend.frameon": False, "legend.fontsize": 7., "legend.handletextpad": .5,
                "legend.handlelength": 1.55, "legend.columnspacing": 1.35, "legend.borderaxespad": 0.,
                "svg.fonttype": "none", "svg.hashsalt": "pigp-0a3a-v4", "pdf.fonttype": 42,
                "savefig.bbox": None, "savefig.facecolor": "white"}
    with mpl.rc_context(settings):
        fig = Figure(figsize=(7.2, 6.6), dpi=300)
        FigureCanvasAgg(fig)
        ((a, b), (c, d)) = fig.subplots(2, 2)
        fig.subplots_adjust(left=.153, right=.974, top=.887, bottom=.085, hspace=.59, wspace=.49)
        cv = data["cv5"]
        for ax, letter, title in zip((a, b, c, d), "abcd",
                ("材料分层与留一材料外推", "五折折外覆盖率", "LC2 全局挠度的折外预测", "最不利角点的实算核验")):
            ax.text(-.38, 1.24, letter, transform=ax.transAxes, ha="left", va="center",
                    fontsize=11, weight="bold", color=teal)
            ax.text(-.28, 1.24, title, transform=ax.transAxes, ha="left", va="center",
                    fontsize=9.3, weight="bold")
            ax.set_axisbelow(True)
            ax.grid(axis="both" if ax is c else "x", color="#DDE5EA", lw=.48)
            ax.tick_params(axis="y", pad=5)
        old = Line2D([], [], ls="", marker="s", markersize=4.1, markerfacecolor="white",
                     markeredgewidth=1., color=muted, label="v3")
        new = Line2D([], [], ls="", marker="o", markersize=4.5, color=teal, label="v4")
        rule = Line2D([], [], ls="--", color=red, lw=1., label="名义 95%")

        def legend(ax, handles):
            ax.legend(handles=handles, ncol=len(handles), loc="lower left",
                      bbox_to_anchor=(-.15, 1.045), borderpad=0.)

        def paired(ax, y, start, end):
            ax.plot([start, end], [y, y], color="#A1B1BC", lw=1.35, zorder=2)
            ax.plot(start, y, "s", ms=4.1, markerfacecolor="white", markeredgewidth=1., color=muted, zorder=3)
            ax.plot(end, y, "o", ms=4.5, color=teal, zorder=4)

        legend(a, [old, new])
        labels, positions = [], []
        for group, (title, source) in enumerate((("五折", cv["strata"]), ("留一", data["lomo"]))):
            for j, grade in enumerate(MATERIALS):
                for q, (name, target) in enumerate((("质量", TARGETS[0]), ("挠度", TARGETS[2]))):
                    yy = 11.6 - (6.6*group + 2*j + q)
                    positions.append(yy)
                    labels.append(f"{title}  {grade}  {name}" if q == 0 else name)
                    values = [source[grade][model][target]["mape_pct"] for model in ("v3", "v4")]
                    check(min(values) > 0, "Log axis needs strictly positive MAPE")
                    paired(a, yy, *values)
        a.axhline(5.8, color="#A9BBC6", lw=.6)
        a.set(ylim=(-.65, 12.25), xscale="log", xlim=(.22, 40))
        a.set_yticks(positions, labels, fontsize=6.65)
        a.set_xticks([.3, 1, 3, 10, 30], ["0.3", "1", "3", "10", "30"])
        a.minorticks_off()
        a.set_xlabel("平均绝对百分比误差 MAPE（%，对数轴）", labelpad=5)
        legend(b, [old, new, rule])
        for i, t in enumerate(TARGETS):
            paired(b, 6-i, cv["v3"][t]["picp95_pct"], cv["v4"][t]["picp95_pct"])
        b.set_yticks(range(6, -1, -1), NAMES)
        b.set(xlim=(77.5, 101.8), ylim=(-.55, 6.55), xticks=[80, 85, 90, 95, 100])
        b.axvline(95, color=red, ls="--", lw=1.)
        b.set_xlabel("双侧区间覆盖率 PICP95（%，n = 56）", labelpad=5)

        key = TARGETS[2]
        x = np.array([r["actual"][key] for r in cv["out_of_fold"]])
        points = [r["predictions"]["v4"][key] for r in cv["out_of_fold"]]
        y, lo, hi = (np.array([p[k] for p in points]) for k in ("mean", "lower95", "upper95"))
        limit = math.ceil((max(max(x), max(hi))+2)/10)*10
        band = Line2D([], [], color=teal, marker="o", markersize=3.4, lw=1., label="v4 均值与 95% 区间")
        diag, = c.plot([0, limit], [0, limit], ls="--", lw=.9, color=muted, label="等值线")
        legend(c, [band, diag])
        check(np.all(lo <= y) and np.all(y <= hi), "Prediction outside the plotted error bars")
        c.errorbar(x, y, yerr=(y-lo, hi-y), fmt="none", ecolor="#72AEB5", elinewidth=.85, zorder=2)
        c.scatter(x, y, s=10, color=teal, ec="white", lw=.27, zorder=3)
        failed = (x < lo) | (x > hi)
        c.scatter(x[failed], y[failed], s=25, fc="none", ec=red, lw=.8, zorder=4)
        c.set(xlim=(0, limit), ylim=(0, limit), xlabel="ANSYS 实算值（mm）", ylabel="v4 预测值（mm）")
        c.set_xticks(np.arange(0, limit+1, 20))
        c.set_yticks(np.arange(0, limit+1, 20))
        c.tick_params(axis="y", length=2.8)

        legend(d, [Line2D([], [], color=teal, marker="o", markersize=3.5, label="v4 均值与 95% 区间"),
                   Line2D([], [], ls="", color=gold, marker="^", markersize=4., label="UCB95"),
                   Line2D([], [], ls="", color=ink, marker="D", markersize=3.6, label="ANSYS 18.0")])
        labels = []
        d.axvline(100., color=red, ls="--", lw=1.)
        d.axhline(1.5, color="#A9BBC6", lw=.6)
        ratios = []
        for j, rec in enumerate(data["mpp"]["cases"]):
            for q, (name, t) in enumerate((("挠度", TARGETS[2]), ("应力", TARGETS[3]))):
                yy = 3 - (j*2 + q)
                labels.append(f"{'DS'[j]}   {name}")
                point = rec["comparisons"][t]
                mean, low, high, top, actual = [100*point[k]/CONSTRAINTS[t] for k in
                                                ("mean", "lower95", "upper95", "ucb95", "ansys")]
                ratios.extend((low, high, top, actual))
                d.hlines(yy, low, high, color=teal, lw=1.3)
                d.vlines([low, high], yy-.06, yy+.06, color=teal, lw=.9)
                d.plot(mean, yy, "o", color=teal, ms=4.5)
                d.plot(top, yy+.22, "^", color=gold, ms=4.6)
                d.plot(actual, yy-.22, "D", color=ink, ms=4.)
        d.set_yticks([3, 2, 1, 0], labels)
        d.set(ylim=(-.52, 3.52), xlim=(10*math.floor((min(ratios)-3)/10), 10*math.ceil((max(ratios)+3)/10)))
        d.set_xlabel("响应值 / 专项筛选限值（%）", labelpad=5)
        layout = _check_layout(fig, qa)
        svg, png = io.BytesIO(), io.BytesIO()
        fig.savefig(svg, format="svg", metadata={"Date": None})
        fig.savefig(png, format="png", dpi=300)
    tree = ET.fromstring(svg.getvalue())
    text_count = len(tree.findall(".//{*}text"))
    check(text_count >= 40 and not tree.findall(".//{*}image"), "Raster or outlined SVG text")
    with Image.open(io.BytesIO(png.getvalue())) as im:
        check(all(abs(dpi-300.) < .01 for dpi in im.info["dpi"]), "PNG is not 300 dpi")
        layout.update(width_px=im.width, height_px=im.height, dpi=300, svg_text_count=text_count,
                      font=font, svg_image_count=0)
    return {FIGURE.with_suffix(".svg"): svg.getvalue(), FIGURE.with_suffix(".png"): png.getvalue()}, layout


def table(header, rows):
    return "\n".join("| " + " | ".join(map(str, row)) + " |" for row in
                     (header, ["---"]*len(header), *rows))


def report_markdown(data):
    cv, lomo, fs = data["cv5"], data["lomo"], data["false_safe"]
    cases_out = data["mpp"]["cases"]
    eq = data["invariance"]
    grade = lomo["6061-T6"]

    def pair(source, t, k="mape_pct", digits=2):
        return " → ".join(f"{source[m][t][k]:.{digits}f}" for m in ("v3", "v4"))

    cv_table = table(["响应（RMSE 单位）", "RMSE", "MAPE / %", "PICP95 / %", "相对 MPIW / %", "v4 命中"],
        [[f"{name}（{u}）", pair(cv, t, "rmse", 3), pair(cv, t), pair(cv, t, "picp95_pct"),
          pair(cv, t, "mpiw_pct"), f"{cv['v4'][t]['covered95']}/56"]
         for name, u, t in zip(NAMES, UNITS, TARGETS)])
    transfer = table(["材料", "n", "划分", "质量 / %", "全局挠度 / %", "LC2 主域应力 / %", "LC5 端位移 / %"],
        [[mat, lomo[mat]["n"], label, *(pair(src[mat], TARGETS[j]) for j in (0, 2, 3, 4))]
         for mat in MATERIALS for label, src in (("五折分层", cv["strata"]), ("留一材料", lomo))])
    safety_table = table(["版本", "筛为安全", "真实超限", "均值假安全", "UCB95 假安全", "UCB95 误报"],
        [[m, fs[m]["screened_safe"], fs[m]["true_exceedances"], fs[m]["mean_false_safe"],
          f"{fs[m]['count']}/{fs[m]['checked']}", fs[m]["false_alarm"]] for m in ("v3", "v4")])
    pts = []
    for rec in cases_out:
        for t, name, unit in zip(TARGETS, NAMES, UNITS):
            p = rec["comparisons"][t]
            pts.append([rec["case_id"][0], f"{name}（{unit}）", f"{p['mean']:.3f}",
                        f"[{p['lower95']:.3f}, {p['upper95']:.3f}]", f"{p['ucb95']:.3f}",
                        f"{p['ansys']:.3f}", f"{p['signed_error_pct']:+.2f}",
                        "是" if p["covered95"] else "否", "是" if p["under_ucb95"] else "否"])
    challenge = table(["点", "响应", "预测", "双侧 95% 区间", "UCB95", "实算", "偏差 / %", "区间内", "未超上界"], pts)
    balances = table(["点", "步数", "错误 / 警告", "最大力残差 / N", "最大力矩残差 / (N·mm)",
                      "梁与全局差 / mm", "质量复算差 / kg"],
        [[r["case_id"][0], len(r["step_map"]), f"{r['runner']['error_count']} / {r['runner']['warning_count']}",
          f"{r['max_force_error_n']:.7f}", f"{r['max_moment_error_nmm']:.6f}", f"{r['global_beam_gap_mm']:.4f}",
          f"{r['rst_mass_error_kg']:+.6f}"] for r in cases_out])
    envelope = table(["点", "四步最大下挠 / mm", "四步最大应力 / MPa", "最小支反力 / N", "最小净距 / mm"],
        [[r["case_id"][0], f"{r['actual_combination_down_mm']:.4f}", f"{r['actual_combination_b_mpa']:.4f}",
          f"{r['min_support_rfy_n']:.2f}", f"{r['clearance_min_mm']:.2f}"] for r in cases_out])
    p35_rows = []
    for r in cases_out:
        p35 = r["p35_diagnostic"]
        counts = p35["beam_candidate_counts"]
        p35_rows.append([r["case_id"][0], p35["nodes"], counts["second_if_reselected"],
                         counts["second_as_written"], f"{p35['steps']['LC2']['max_usum_mm']:.4f}",
                         f"{p35['peak_step']} / {p35['peak_usum_mm']:.4f}", f"{p35['max_fit_error_mm']:.3e}"])
    plate_table = table(["点", "板节点数", "从全组筛选", "按宏连续筛选", "LC2 板上最大 USUM / mm",
                         "峰值步 / USUM (mm)", "面内刚体拟合最大残差 / mm"], p35_rows)
    failed = []
    for trial in data["mpp"]["excluded_attempts"]:
        accepted = next(r for r in cases_out if r["case_id"] == trial["case_id"])
        if (trial["max_moment_error_nmm"] > 2 and trial["predictions_unchanged"]
                and trial["raw_targets"] == accepted["raw_targets"]):
            failed.append(f"{trial['case_id'][0]} 点另有一次 {trial['solver'].upper()} 试算，"
                          f"最大力矩残差 {trial['max_moment_error_nmm']:.4f} N·mm 超过门槛，未计入两例。"
                          f"相同构型、载荷和冻结预测改用 3A 默认 PCG4 后，七个响应在输出精度内一致，"
                          f"但 LC2 的 P35 最大合位移从 {trial['p35_diagnostic']['steps']['LC2']['max_usum_mm']:.4f} mm"
                          f" 变为 {accepted['p35_diagnostic']['steps']['LC2']['max_usum_mm']:.4f} mm。"
                          "这一差异说明该自由度对数值求解方式敏感。")
        else:
            failed.append(f"{trial['case_id']} 有一份未通过独立核验的结果，原因和原始数据见排除记录。")
    excluded_text = "\n\n".join(failed)
    all_points = [p for r in cases_out for p in r["comparisons"].values()]
    hit_count = sum(p["covered95"] for p in all_points)
    upper_count = sum(p["under_ucb95"] for p in all_points)
    ucb_hits = [cv["v4"][t]["covered_ucb95"] for t in TARGETS]
    ucb_range = str(min(ucb_hits)) if min(ucb_hits) == max(ucb_hits) else f"{min(ucb_hits)}–{max(ucb_hits)}"
    stress_case = cases_out[1]
    hist = data["historical_diagnostics"]
    history_table = table(["第二处梁节点定位", "宏中 EQSLV", "样本数", "全局合位移峰值范围 / mm", "超过 1 m"],
        [["连续筛选" if g["selection"] == "successive" else "独立坐标定位",
          g["eqslv"] if g["eqslv"] != "UNSPECIFIED" else "未显式指定", g["n"],
          f"{g['min_peak_mm']:.2f}–{g['max_peak_mm']:.2f}", g["over_1m"]] for g in hist["groups"]])
    trace = "\n".join(f"- {r['case_id']} 的 RST SHA-256 为 {r['rst_sha256']}。" for r in cases_out)
    d, s = [r["comparisons"][r["control"]] for r in cases_out]
    focus = [d, s]
    interpretation = []
    for name, p, limit, unit in zip(("D 点挠度", "S 点应力"), focus, (48., 239.9), ("mm", "MPa")):
        actual = "超过" if p["ansys"] > limit else "未超过"
        predicted = "触发复核" if p["ucb95"] > limit else "未触发超限拦截"
        interpretation.append(f"{name}实算为 {p['ansys']:.3f} {unit}，{actual} {limit:g} {unit} 专项线，"
                              f"相应 UCB95 为 {p['ucb95']:.3f} {unit}，{predicted}。")
    summary = "".join(interpretation)
    review = data["mass_review"]
    coverage = min(cv["v4"][k]["picp95_pct"] for k in TARGETS)
    return rf"""# 第 5 章　跨构型 PI-GP 的区间校准与公差角点验证

在 56 个结构指纹互异的样本上，v4 将质量、LC2 全局挠度和 LC2 主域应力的五折 MAPE 分别由 {cv['v3'][TARGETS[0]]['mape_pct']:.2f}%、{cv['v3'][TARGETS[2]]['mape_pct']:.2f}% 和 {cv['v3'][TARGETS[3]]['mape_pct']:.2f}% 降至 {cv['v4'][TARGETS[0]]['mape_pct']:.2f}%、{cv['v4'][TARGETS[2]]['mape_pct']:.2f}% 和 {cv['v4'][TARGETS[3]]['mape_pct']:.2f}%。七个响应字段的折外覆盖率最低为 {coverage:.2f}%。在四项研究约束下，单侧上界将误报由 {fs['v3']['false_alarm']} 项降至 {fs['v4']['false_alarm']} 项，两版均未出现假安全。

两例新增构型通过规定的力、力矩和梁节点下挠差核验，{hit_count}/{len(all_points)} 个实算响应落入双侧区间，{upper_count}/{len(all_points)} 个未超过单侧上界。**结论限于封存模型的指定响应。** 两例的 P35 中走道板均存在面内约束缺失迹象，S 点另有应力超限、净距不足和支反力反向。两例均不作为整车设计放行依据。

![材料外推、折外覆盖和两例 ANSYS 角点核验](fig_wave5_step1_pigp_v4_calibration.svg)

**图 5-1　材料迁移、预测区间与角点验证。** a，五折内按材料汇总及整种材料留出时的质量与 LC2 全局挠度 MAPE，对数横轴。b，每项均含 56 个折外预测，红虚线对应 95%。c，横坐标为 ANSYS 下挠幅值，圆点为预测值，竖线为双侧区间，红圈标记未覆盖样本，虚线为等值线。d，两种新构型的挠度与应力按各自专项限值归一化，红线为 100%，三角形为单侧上界。图中同横坐标的记录均参与统计。

## 5.1　物理先验与材料外推

### 样本和可比性

固定使用 Wave 4C 清洁池原有 42 行及新增 14 行。复用 v3 的来源、结构指纹、静力平衡和健康度检查。沿用封存的指纹分组顺序，依次分配至 5 折，测试折大小为 12、11、11、11、11。两版在相同训练行上拟合，测试输入只保留几何、材料及工况字段。案例名称、求解结果、文件路径和审计数值均不进入预测器。材料外推另外整组留出 6061-T6、Q460C、Q355B，重新拟合。

以 CSV 原始字符串复现 v3。半节字段用字符串真值时有 {eq['v3_half_bay_mismatches']}/56 行与原生布尔输入不一致。v4 显式解析二值和数值。将全部输入改成原生类型，分别复用模型和重新训练后，特征与预测逐字节相同，最大绝对差均为 {eq['max_abs_diff']:.1f}。

### 分项质量与观测口径

以 4×5 母型的梁长、HREC 空心截面积和 7850 kg/m³ 钢密度形成分组基重。用 5×5、4×6 无求解线框之差计算中跨与两侧斜臂的节间增量，连续微调按水平构件和端节长度修正。中走道按 1270 mm 宽板计，踏板与平台采用跨构型先验的参考分项，踢板及端盖沿用 MASS21 的分项表达式。截面、节数与板厚变化后重新计算体积。

$$m_{{\rm prior}}=m_{{\rm truss,steel}}\,\rho/\rho_s + m_{{\rm fixed,steel}}.$$

设计先验仅对上下弦、立柱和腹杆组 G1、G2、G2C、G3、G3F 乘密度比。铝材取 $2700/7850$。塔架、门架支座附加量、法兰、护栏和钢走道在该式中保留钢基重。计量范围为悬挂有限元结构，不含未建模的整车总装质量。

**设计先验与锁定求解器的材料分区存在差别。** 0A-3A 宏将塔架 SEC14、法兰 SEC16/17 和偏移附加质量 R26 映射到主桁密度。铝车的 SEC15 护栏使用铝材卡，SHELL181 走道仍为钢。预测封存有限元质量时，把这些额外切换组的钢基重记作 $m_e$，在对数残差均值中加入已知观测项

$$b_m=\log\!\left[1+(\rho/\rho_s-1)m_e/m_{{\rm prior}}\right].$$

五个铝样本的原始设计先验相对于有限元质量的 MAPE 为 {review['design_prior_vs_apdl_mape_pct']:.2f}%，只加材料映射后为 {review['mapped_prior_vs_apdl_mape_pct']:.2f}%，再用纯钢样本拟合残差后为 {review['steel_only_fit_mape_pct']:.2f}%。该分解只依据线框、几何和材料卡，未用留出铝车拟合系数。固定钢塔架铝车的实体质量仍需同口径模型或称重验证。

历史铝车 alh85_a 的原始设计记录给出 P16 板厚 5 mm。清洁表没有独立的 P16 板厚列，预测时不按案例编号补值。该差异属于质量先验未解释的几何变异。

### 挠度、应力和残差模型

以跨构型钢车先验为基准，弹性模量比对铝车取 $69000/206000$。将一侧悬臂的分布自重和塔端集中重量分离。等合力均布载荷相对端部集中载荷的挠度、根部弯矩系数依次为 3/8 和 1/2。按换材前后的等效端载比修正 LC2，LC5 单独保留活载柔度。轨距 $S$、悬长 $C$、总自重 $G$、额定载荷 $F$ 对受载侧反力的近似为 $R(S)=(G+F)/2+F(1/2+C/S)/2$，应力先验乘 $R(S)/R(4200)$。该近似用于趋势建模。

对幅值 $y>0$ 拟合 $r=\log(y/y_{{\rm prior}})$。残差核为常数核与 Matérn 5/2 核之和，噪声比 0.04，物理量纲归一尺度随证据公开。质量核区分转角，力学核区分侧向独立建模与常规构架，支撑型式采用分类编码。每次拟合仅由当前训练样本计算信号尺度。预测栏沿用 v3 的回变换 $y_{{\rm prior}}\exp(\hat r)$，即对数域后验均值对应的几何中心。

下表与后文的箭头均由 v3 指向 v4。分层误差取同一批折外点，LOMO 误差取整种材料未参与训练时的预测。

{transfer}

铝车留出时质量与挠度改善，主域应力 MAPE 由 {grade['v3'][TARGETS[3]]['mape_pct']:.2f}% 增至 {grade['v4'][TARGETS[3]]['mape_pct']:.2f}%。留出 Q355B 后仅余 9 行，拓扑覆盖有限，不能据此宣称任意材料均可外推。此时 95% 修正秩为 10，有限区间无法估计，证据中相应指标记为空值。

## 5.2　嵌套留一校准与最不利角点实算

### 双侧区间和单侧上界

对每个外折内的 $n$ 个训练点依次剔除第 $i$ 点，独立重建残差均值和预测标准差，含观测噪声。令 $z_i=[r_i-\hat r_{{-i}}(x_i)]/\hat\sigma_{{-i}}(x_i)$，双侧分数 $s_i=|z_i|$。对新输入 $x$，令 $a_i=\log y_{{\rm prior}}(x)+\hat r_{{-i}}(x)$、$b_i=\hat\sigma_{{-i}}(x)$。使用 Jackknife+ 的逐模型端点，$k=\lceil(n+1)0.95\rceil$，$Q_k$ 为第 $k$ 个升序值，对应经验分位水平 $k/n$，不插值。

$$L=\exp[-Q_k(-a_i+b_i s_i)],\quad U=\exp[Q_k(a_i+b_i s_i)],\quad UCB_{{95}}=\exp[Q_k(a_i+b_i z_i)].$$

训练折大小 44、45 分别取第 43、44 位，全池 56 行取第 55 位。单侧使用有符号误差，未由双侧区间等比例缩放。折外标签仅在生成预测后参与评分。这里的 95% 是名义水平，实测 PICP 是同池开发验证结果。定向选样、重复响应和材料迁移不满足直接推断独立同分布的前提，不能把经验覆盖率解释成新结构失效概率或同时覆盖保证。方法参考 [Barber 等的 Jackknife+](https://arxiv.org/abs/1905.02928)。

{cv_table}

相对 MPIW 为 $100\,\mathrm{{mean}}[(U-L)/y]$，以每点的真实响应幅值归一化，绝对 MPIW 与未覆盖样本编号见机读证据。LC2 梁挠度与全局挠度按各自测点取绝对值。沿用封存提取函数，{data['aliases']['governing_equals_lc2_global']}/56 行控制下挠等于 LC2 全局幅值，{data['aliases']['combo_equals_lc2']}/56 行组合 B 字段等于 LC2 主域应力。七项为数据字段数，组合 B 字段不可替代四步包络。

### 安全筛查与域外拒判

取 LC2 全局挠度 48 mm、LC5 端位移 18.2 mm、两个应力字段各 239.9 MPa 为同折专项筛选阈值。真值超限而上界未超限计为假安全，真值未超限而上界超限计为误报。下表不依赖 OOD 拒判抵消错误。

{safety_table}

七个响应的单侧 UCB95 折外覆盖数为每项 {ucb_range}/56。224 项由 56 行乘 4 个约束字段组成。保留重复的应力字段后，{fs['v4']['true_exceedances']} 项真实超限对应 {fs['v4']['unique_cases_exceeding']} 个构型。六个域外探针为 45°、新材料、分区异材、8×8、上弦高 150 mm 和活载 30 kN。v4 拒绝 {data['ood']['rejected']}/6，均要求直接实算。有限样本内零假安全不能推导失效率为零。

### 有界公差盒搜索

以 $g_j=1-UCB_{{95,j}}/L_j$ 表示第 $j$ 个约束的归一化余量，在每个构型的全部角点上求 $\min_j g_j$ 的最小值。本文以 MPP 指该离散最不利角点，未给定概率分布，未估计 FORM 设计点、可靠指标或盒内连续全局极值。

两车均为 Q355B。上下弦厚度联动取 5.7 或 6.0 mm，模拟 0.3 mm 负公差。每侧沿臂调长取 ±50 mm，腹杆保持 5 mm。D 为 4×7、70×70×6，内跨补偿取 ±25 mm，轨距为 4150 或 4250 mm，共 8 个角点。S 为 2×5、60×60×6，内跨补偿要求至少 3 节，故固定 2100 mm，共 4 个角点。这些取值是研究情景，不代表已测得的偏差分布。

材料卡固定弹性模量。构建器可处理其他载荷，但清洁池限定 20 kN、125 Pa 和风阻系数 1.30，本次不外推载荷。LC2 中部和受载端各 10 kN。所有角点均预先检查几何、支承与宏参数，结构指纹与 56 行无交集。先冻结排序及预测，再运行本机 ANSYS 18.0。两点均选中壁厚 5.7 mm、臂长增量 +50 mm，D 点轨距 4250 mm。P16 使用实测承压支承、40 mm 网格和板面加载。静力全包络包括 LC1–6、LC7 两个独立脚印以及 LC8–10。

{challenge}

偏差按 $100(\hat y/y-1)$ 计算。{summary}

{balances}

从 RST 独立重建梁截面、质量、风力、支反力、位移和主域应力。以各步、增量及正反风差分的六分量残差最大绝对值核验，阈值为 0.01 N、2.0 N·mm，LC2 全局与梁节点下挠差不超过 5 mm。

{envelope}

上表单独列出 LC2、LC8、LC9、LC10 四步实算包络及全部静力步的支反力和梁外廓净距。S 点在本桥形下的最小净距为 {stress_case['clearance_min_mm']:.2f} mm，低于 150 mm 要求，最小竖向支反力为 {stress_case['min_support_rfy_n']:.2f} N，需核查支座抗拔。该点用于检验上界能否发现超限，不宜作为设计方案。专项阈值只用于同口径比较，不能替代构件强度与稳定性验算。

### 中走道板面内约束复核

封存宏在 P35 的两个壳节点位置均能找到定位点。选中中跨梁节点组 ND_BM_MID 后，宏连续使用 NSEL,R 将 Z 坐标先限于 20–100 mm，再限于 1250–1330 mm。两区间无交集，第二处梁节点集为空，无法建立第二个 UX 约束。下表两列候选数按 RST 中的梁节点坐标重建，均指第二处定位所需节点。命令含义参见 Ansys 的 [NSEL](https://ansyshelp.ansys.com/public/views/secured/corp/v252/en/ans_cmd/Hlp_C_NSEL.html) 与 [CERIG](https://ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/ans_cmd/Hlp_C_CERIG.html) 说明，节点与位移证据均取自本机 18.0 结果。

{plate_table}

对 11 步中每个壳节点的面内位移按 $(u_x,u_z)=(a,b)+c(z-\bar z,-x+\bar x)$ 作最小二乘拟合。表内残差为所有节点、所有步的最大二范数。两例异常合位移几乎完全由面内刚体分量解释。这里的 $c$ 仅为线性基底系数，不能解释成实际大转角。梁和全局下挠差只比较竖向分量 UY，无法识别这类异常。

{excluded_text}

### 历史样本的适用范围

在完成折外预测后，逐例核对 E 盘原始宏和指标表。按封存提取规则重算的 {hist['total_fields']} 个响应值均与训练表一致。另取各例 11 步的全局合位移最大值，以 1 m 标记数量级异常。该标记只用于诊断，未参与筛选、拟合或校准。

{history_table}

{hist['successive']}/{hist['n']} 份宏使用相同的连续筛选。{hist['peak_above_1m']} 例的全局合位移峰值超过 1 m，其中 {hist['lc2_above_1m']} 例仅看 LC2 即超过 1 m。异常集中在连续筛选且显式指定 PCG 的组内。历史核对使用宏和指标表，尚未逐例从历史 RST 定位峰值节点，不能将所有异常都归因于 P35，也不能由相关性断定 PCG 为唯一原因。

**现有覆盖率衡量代理对封存数值响应的复现能力。** 两例新构型的异常合位移不能作为真实变形。后续应恢复第二处定位并独立重算，复核载荷传递、位移和应力对约束的敏感性，再决定是否重建样本池。当前两例保留封存宏和原始位移，未回填训练池，亦未验证焊缝、模态、疲劳或整车适用性。

### 证据索引

[逐折分数、原始响应、角点排序及文件摘要](wave5_step1_pigp_v4_evidence.json) · [可编辑矢量图](fig_wave5_step1_pigp_v4_calibration.svg) · [300 DPI 位图](fig_wave5_step1_pigp_v4_calibration.png)

本批次保留于 {data['mpp']['path']}。每例的 step1_receipt.json 绑定求解输入、运行日志、实算指标和二进制结果。原始结果仅保存在本机 E 盘。

{trace}
"""


def p35_check(folder):
    """Detect the in-plane null mode independently; never modify or 'correct' U."""
    from ansys.mapdl import reader
    from fea_post_audit import _mesh, _indices

    text = (folder/"case.mac").read_text("ascii")
    nested = P35_RESELECT.search(text) is not None
    rst = reader.read_binary(str(folder/"case.rst"))
    try:
        mesh = _mesh(rst)
        shells = mesh["shells"]
        nodes = np.unique(shells[shells[:, 3] == 31, 10:14])
        x, y, z = mesh["xyz"][_indices(mesh["ids"], nodes)].T
        check(np.max(abs(y-481.)) < 1.e-5, "P35 shell plane changed")
        locators = [nodes[(abs(x-3277.5) < 1.) & (abs(z-z0) < 1.)].tolist() for z0 in (60., 1290.)]
        # Reconstruct the two beam selections from the actual RST coordinates.
        # A second R selection intersects the previous set, unlike CMSEL,S.
        bounds = re.search(r"NSEL,R,LOC,Y,448\.0,460\.0\s+NSEL,R,LOC,X,([-.\d]+),([-.\d]+)\s+"
                           r"NSEL,R,LOC,Z,55\.0,1295\.0\s+CM,ND_BM_MID,NODE", text)
        check(nested and bounds and all(len(v) == 1 for v in locators), "Changed P35 connection pattern")
        xmin, xmax = map(float, bounds.groups())
        beam_ids = np.unique(mesh["beams"][:, 10:12])
        bx, by, bz = mesh["xyz"][_indices(mesh["ids"], beam_ids)].T
        mid = (by >= 448) & (by <= 460) & (bx >= xmin) & (bx <= xmax) & (bz >= 55) & (bz <= 1295)
        first = mid & (bz >= 20) & (bz <= 100)
        second = mid & (bz >= 1250) & (bz <= 1330)
        choices = dict(first=int(first.sum()), second_if_reselected=int(second.sum()),
                       second_as_written=int((first & second).sum()))
        check(first.any() and second.any() and not (first & second).any(), "Unexpected P35 beam selection")
        # Small-displacement rigid basis for yaw about Y, plus translations.
        mode = np.column_stack((z-z.mean(), x.mean()-x))
        rows = {}
        for step, index in STEPS.items():
            ids, vals = rst.nodal_solution(index-1)
            displ = vals[_indices(ids, nodes), :3]
            in_plane = displ[:, [0, 2]]
            linear = in_plane-in_plane.mean(axis=0)
            yaw = np.sum(linear*mode) / np.sum(mode**2)
            residual = linear-yaw*mode
            norm = np.linalg.norm(displ, axis=1)
            j = int(np.argmax(norm))
            rows[step] = dict(node=int(nodes[j]), u_mm=displ[j].tolist(), max_usum_mm=float(norm[j]),
                             max_abs_uy_mm=float(np.max(abs(displ[:, 1]))),
                             linear_yaw_coefficient=float(yaw),
                             max_rigid_fit_error_mm=float(np.max(np.linalg.norm(residual, axis=1))))
        peak = max(rows, key=lambda k: rows[k]["max_usum_mm"])
        metrics = legacy.read_metrics(folder/"metrics.csv")
        for step, item in rows.items():
            glob = metrics[step.lower()+"_global_usum_mm"]
            check(item["max_usum_mm"] <= glob + .001, "P35 displacement exceeds the global maximum")
            item.update(global_usum_mm=glob, p35_is_global_peak=abs(item["max_usum_mm"]-glob) < .001)
        return dict(nodes=len(nodes), shell_sec=31, nested_disjoint_z_reselections=nested,
                    beam_candidate_counts=choices, status="UNRESOLVED_IN_PLANE_RIGID_MOTION",
                    lc2_global_usum_mm=metrics["lc2_global_usum_mm"],
                    shell_locators=locators, steps=rows, amplitude_accepted=False, peak_step=peak,
                    peak_usum_mm=rows[peak]["max_usum_mm"],
                    max_fit_error_mm=max(v["max_rigid_fit_error_mm"] for v in rows.values()))
    finally:
        del rst


def earlier_attempts(mpp):
    """Retain excluded numerical trials outside the two independent checks."""
    attempts = []
    for index in range(1, int(mpp["batch"].split("_")[-1])):
        batch = STUDY / f"batch_{index:04d}"
        if not batch.is_dir():
            continue
        nt.real_directory(batch)
        for group in mpp["plan"]["searches"]:
            folder = batch/group["case_id"]
            if not folder.is_dir() or (folder/"step1_receipt.json").exists():
                continue
            nt.real_directory(folder)
            if not all((folder/f).is_file() for f in (*INPUT_FILES, *RESULT_FILES)):
                continue
            for name in (*INPUT_FILES, *RESULT_FILES):
                nt.plain(folder/name)
            nt.plain(batch/"plan.json")
            saved = json.loads((batch/"plan.json").read_bytes())
            old_group = next(s for s in saved["searches"] if s["case_id"] == group["case_id"])
            x = old_group["corners"][0]
            if x["structure_fingerprint"] != group["selected_fingerprint"]:
                continue
            method = x["apdl"]["linear_solver"]
            blobs, params, meta, bridge, proof = macro_inputs(x["inputs"], folder, solver=method)
            check(proof == x["apdl"] and all((folder/key).read_bytes() == value
                  for key, value in zip(INPUT_FILES, blobs, strict=True)), "Changed prior inputs")
            metrics = legacy.read_metrics(folder/"metrics.csv")
            post = audit_rst(folder/"case.rst", meta, metrics, params, bridge)
            if post["ok"]:
                continue
            attempts.append(dict(batch=batch.name, case_id=group["case_id"], solver=method,
                                 status="EXCLUDED_NUMERICAL_AUDIT", structure_fingerprint=x["structure_fingerprint"],
                                 predictions_unchanged=x["responses"] == group["corners"][0]["responses"],
                                 log=check_log(folder), rst_sha256=sha(folder/"case.rst"),
                                 macro_sha256=proof["macro_sha256"], failures=post["failures"],
                                 raw_targets={t: legacy._target_values(metrics)[t] for t in TARGETS},
                                 p35_diagnostic=p35_check(folder),
                                 lc2_global_usum_mm=metrics["lc2_global_usum_mm"],
                                 max_force_error_n=post["max_force_error_n"],
                                 max_moment_error_nmm=post["max_moment_error_nmm"]))
    return attempts


def artifacts(stats, mpp, sealed, *, qa=None):
    import matplotlib
    data = dict(schema="wave5.step1.pigp.v4", dataset=gp.DATASET.relative_to(ROOT).as_posix(),
                dataset_sha256=sha(gp.DATASET), target_order=list(TARGETS), target_units=dict(zip(TARGETS, UNITS)),
                limits=CONSTRAINTS, frozen_sha256=sealed, engineering_release=False,
                protocol=dict(model="PI-GP v4, standardized inner-LOO Jackknife+",
                              alpha=.05, rank="ceil((n_train+1)*0.95)", quantile="k-th, no interpolation",
                              two_sided="abs(z_i)", one_sided="signed z_i", prior="fixed steel + switched truss",
                              mass_observation="log(1+(rho_ratio-1)*apdl_extra_switched_steel_kg/m_prior)",
                              scores="(log(y/prior) - loo_log_residual_mean) / loo_sigma",
                              mean="prior * exp(full GP mean log residual)", noise_ratio=gp.NOISE,
                              features=list(gp.FEATURE_NAMES), input_fields=list(gp.INPUTS),
                              lengthscales={key: [v if math.isfinite(v) else None for v in values.tolist()]
                                            for key, values in (("mass", gp.VOLUME_LENGTHS),
                                                                ("mechanics", gp.RESPONSE_LENGTHS))},
                              inactive_lengthscale=None, mpiw_pct="100*mean((upper95-lower95)/abs(actual))",
                              fold_assignment="clean_pigp_v3.stratified_folds in CSV order",
                              seed=None, development_cv=True, new_corners_in_training=False,
                              references=["https://arxiv.org/abs/1905.02928",
                                          "https://ansyshelp.ansys.com/public/views/secured/corp/v252/en/ans_cmd/Hlp_C_NSEL.html",
                                          "https://ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/ans_cmd/Hlp_C_CERIG.html"]),
                environment=dict(python=sys.version.split()[0], numpy=np.__version__, matplotlib=matplotlib.__version__),
                code_sha256={p.name: sha(p) for p in (Path(__file__), Path(gp.__file__), Path(registry.__file__),
                                                      gp.HERE/"fea_post_audit.py", Path(legacy.__file__))},
                mpp=mpp, **stats)
    outputs, layout = figure(data, qa)
    outputs[REPORT] = report_markdown(data).encode("utf-8")
    data["figure"] = layout
    data["artifacts_sha256"] = {p.name: digest(blob) for p, blob in outputs.items()}
    outputs[EVIDENCE] = encode(data)
    return outputs


def publish(outputs):
    allowed = {FIGURE.with_suffix(".svg"), FIGURE.with_suffix(".png"), REPORT, EVIDENCE}
    check(set(outputs) == allowed, "Unexpected publication set")
    nt.real_directory(DOCS)
    for p in allowed:
        if os.path.lexists(p):
            nt.plain(p)
    # Stage on the same local volume. Publish the JSON receipt last.
    staging = STUDY/"qa"
    nt.real_directory(staging, create=True)
    for path, blob in outputs.items():
        if path.is_file() and path.read_bytes() == blob:
            continue
        tmp = staging/(path.name+"."+os.urandom(8).hex()+".tmp")
        create(tmp, blob)
        check(sha(tmp) == digest(blob), "Staging verification")
        os.replace(tmp, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true", help="Read and verify the published run without MAPDL")
    mode.add_argument("--run-mpp-ansys", action="store_true", help="Start two new isolated ANSYS 18.0 batches")
    args = parser.parse_args()
    sealed = sealed_inputs()
    rows = gp.load_rows()
    stats = offline_statistics(rows)
    for t in TARGETS:
        a, b = (stats["cv5"][name][t] for name in ("v3", "v4"))
        print(f"{t} | MAPE {a['mape_pct']:.3f}->{b['mape_pct']:.3f}% "
              f"PICP95 {a['picp95_pct']:.3f}->{b['picp95_pct']:.3f}% "
              f"MPIW {a['mpiw_pct']:.3f}->{b['mpiw_pct']:.3f}%", flush=True)
    plan = freeze_search(rows)
    batch_name = json.loads(EVIDENCE.read_bytes())["mpp"]["batch"] if args.offline else None
    mpp = mpp_experiment(plan, live=args.run_mpp_ansys, batch_name=batch_name)
    outputs = artifacts(stats, mpp, sealed, qa=STUDY/"qa" if args.run_mpp_ansys else None)
    check(sealed_inputs() == sealed, "Source drift")
    if args.run_mpp_ansys:
        publish(outputs)
    for path, blob in outputs.items():
        check(path.read_bytes() == blob, f"Offline byte comparison failed: {path.name}")
    print(json.dumps(dict(ok=True, mode="offline" if args.offline else "run-mpp-ansys",
                         new_solver_calls=0 if args.offline else len(mpp["cases"]), batch=mpp["batch"],
                         checked=stats["false_safe"]["v4"]["checked"], false_safe=stats["false_safe"]["v4"]["count"],
                         rejected=stats["ood"]["rejected"], max_abs_diff=stats["invariance"]["max_abs_diff"],
                         files_verified=len(outputs), evidence_sha256=sha(EVIDENCE)), ensure_ascii=False))


if __name__ == "__main__":
    main()
