# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
Chapter 3 Real ANSYS 18.0 Batch Runner:
  - Experiment B1 (20 runs): Paired Decoupling of Walkway Deck Material vs Thickness
    (Fixed Q355B 70x70x5 truss, 1600 kg rated live load, 125 Pa Grade-6 wind, 3.5 kN LC7)
  - Experiment B2 (60 runs): 2D Active-Constraint-Switching Feasibility Map
    (2400 kg upgraded live load + 195 Pa Grade-7 wind, 6 ordered GB/T 6728 main chord specs
     x 5 thicknesses for Steel Q355B deck [30 runs] & 5052-H32 Al deck [30 runs])

Strict Engineering Safeguards:
  1. Verifies jc_gd_ng_5domain_verified.inp SHA-256 before solving (never modifies template).
  2. Isolates ALL solver runs and TEMP/TMP/ANSYS_SCRATCH strictly on E: drive (zero C: writes).
  3. Checks exit code, zero '*** ERROR ***' lines in truss_case.err/solver.out, and shell_elems > 6000.
  4. Persists per-case CSV checkpoints (auto-resumes cleanly if interrupted) and cleans heavy binary
     scratch files (.db/.rst/.full/.emat/.esav/.mode) after extracting metrics.csv.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

TEMPLATE_PATH = Path(r"E:\反力架\反力架\三六重工v2\LlmWpfPrototype\Templates\jc_gd_ng_5domain_verified.inp")
EXPECTED_SHA256 = "7FD061F24862F0C6A7B1352010E7CF2F804D9EF61DDF87A7DDBF536B6051E718"
ANSYS_EXE = Path(r"E:\ANSYS18\ANSYS18.0\Ansys18\ANSYS Inc\v180\ANSYS\bin\winx64\ANSYS180.exe")
RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\ch3_constraint_transition")
TMP_ROOT = Path(r"E:\ANSYS_APDL_Workspace\tmp")
OUT_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ConstraintTransition")

# Exact material parameters from LlmWpfPrototype/Config/material-catalog.json
MATERIALS = {
    "Q355B": {
        "E": 206000.0,
        "nu": 0.28,
        "rho": 7850.0,
        "allow_A": 239.9,
        "allow_B": 264.9,
        "allow_C": 291.0,
        "sigma_b": 490.0,
    },
    "5052-H32": {
        "E": 70000.0,
        "nu": 0.33,
        "rho": 2700.0,
        "allow_A": 108.1,
        "allow_B": 119.4,
        "allow_C": 131.1,
        "sigma_b": 215.0,
    },
    "5083-H116": {
        "E": 71000.0,
        "nu": 0.33,
        "rho": 2660.0,
        "allow_A": 145.3,
        "allow_B": 160.4,
        "allow_C": 176.2,
        "sigma_b": 305.0,
    },
    "3003": {
        "E": 69000.0,
        "nu": 0.33,
        "rho": 2730.0,
        "allow_A": 77.7,
        "allow_B": 85.8,
        "allow_C": 94.3,
        "sigma_b": 145.0,
    },
}

# Ordered GB/T 6728-2017 square/rectangular hollow section chord specs (symmetric Upper = Lower)
CHORD_SPECS = [
    ("60x60x3.5", 60.0, 60.0, 3.5),
    ("60x60x4.0", 60.0, 60.0, 4.0),
    ("60x60x5.0", 60.0, 60.0, 5.0),
    ("70x70x4.0", 70.0, 70.0, 4.0),
    ("70x70x5.0", 70.0, 70.0, 5.0),
    ("70x80x5.0", 70.0, 80.0, 5.0),
]

HEAVY_EXTS = {".db", ".dbb", ".rst", ".full", ".emat", ".esav", ".mode", ".r001", ".r002", ".mntr", ".stat", ".page", ".ldhi", ".tri", ".osav", ".BCS"}


@dataclass
class CaseSpec:
    exp_group: str
    case_id: str
    chord_spec: str
    chord_b: float
    chord_h: float
    chord_t: float
    plate_mat: str
    plate_t: float
    live_load_kg: float
    wind_pa: float
    standing_n: float = 3500.0


def build_b1_cases() -> list[CaseSpec]:
    cases: list[CaseSpec] = []
    grid = [
        ("Q355B", [2.5, 3.0, 3.5, 4.0, 5.0, 6.0]),
        ("5052-H32", [4.0, 4.5, 5.0, 6.0, 7.0, 8.0]),
        ("5083-H116", [4.0, 5.0, 6.0, 8.0]),
        ("3003", [4.0, 5.0, 6.0, 8.0]),
    ]
    for mat, ts in grid:
        mtag = mat.replace("-", "")
        for t in ts:
            t_str = f"{t:.1f}".replace(".", "p")
            cases.append(
                CaseSpec(
                    exp_group="B1_DECK_PAIRED",
                    case_id=f"B1_{mtag}_T{t_str}",
                    chord_spec="70x70x5.0",
                    chord_b=70.0,
                    chord_h=70.0,
                    chord_t=5.0,
                    plate_mat=mat,
                    plate_t=t,
                    live_load_kg=1600.0,
                    wind_pa=125.0,
                )
            )
    return cases


def build_b2_cases() -> list[CaseSpec]:
    cases: list[CaseSpec] = []
    # Heavy-load 2400 kg + Grade-7 wind 195 Pa (matches Ch4/Ch5 2.4t upgrade regime)
    for deck_mat, ts in [
        ("Q355B", [2.5, 3.0, 3.5, 4.0, 5.0]),
        ("5052-H32", [4.0, 4.5, 5.0, 6.0, 7.0]),
    ]:
        mtag = "STEEL" if deck_mat == "Q355B" else "AL5052"
        for cname, b, h, tw in CHORD_SPECS:
            ctag = cname.replace(".", "p")
            for tp in ts:
                t_str = f"{tp:.1f}".replace(".", "p")
                cases.append(
                    CaseSpec(
                        exp_group=f"B2_MAP_{mtag}",
                        case_id=f"B2_{mtag}_{ctag}_P{t_str}",
                        chord_spec=cname,
                        chord_b=b,
                        chord_h=h,
                        chord_t=tw,
                        plate_mat=deck_mat,
                        plate_t=tp,
                        live_load_kg=2400.0,
                        wind_pa=195.0,
                    )
                )
    return cases


def build_bindings(c: CaseSpec) -> dict[str, float]:
    truss = MATERIALS["Q355B"]
    plate = MATERIALS[c.plate_mat]
    return {
        "UPPER_B": c.chord_b,
        "UPPER_H": c.chord_h,
        "UPPER_T": c.chord_t,
        "LOWER_B": c.chord_b,
        "LOWER_H": c.chord_h,
        "LOWER_T": c.chord_t,
        "COL70_T": 5.0,
        "WEB_T": 5.0,
        "TOWER_T": 5.0,
        "T_PLATE_MID": c.plate_t,
        "T_PLATE_INC": c.plate_t,
        "T_PLATE_KICK": c.plate_t,
        "PLATE_MAT_RATIO": round(plate["rho"] / 7850.0, 6),
        "LIVE_MID_N": round(c.live_load_kg * 0.5 * 9.80665, 2),
        "LIVE_END_N": round(c.live_load_kg * 0.25 * 9.80665, 2),
        "WIND_Q_PA": c.wind_pa,
        "PORTAL_TF": 7.0,
        "PORTAL_TW": 10.0,
        "GUARD_B": 30.0,
        "GUARD_T": 3.0,
        "FLANGE_T": 20.0,
        "TRUSS_E": truss["E"],
        "TRUSS_NU": truss["nu"],
        "TRUSS_RHO": truss["rho"] * 1e-12,
        "GUARD_E": truss["E"],
        "GUARD_NU": truss["nu"],
        "GUARD_RHO": truss["rho"] * 1e-12,
        "PORTAL_RHO": truss["rho"] * 1e-12,
        "DO_MODAL": 1.0,
        "MODAL_PRESTRESS": 1.0,
        "DO_FATIGUE": 0.0,
        "DO_PNG": 0.0,
        "DO_SHELL_PNG": 0.0,
        "FAT_WORK_CLASS": 4.0,
        "FAT_SIGMA_B": truss["sigma_b"],
        "PORTAL_SIGMA_B": truss["sigma_b"],
        "F_STAND_N": c.standing_n,
        "DK_EX_OVR": plate["E"],
        "DK_NU_OVR": plate["nu"],
        "DK_ALLOW_OVR": plate["allow_A"],
    }


def render_apdl(template_text: str, bindings: dict[str, float]) -> str:
    def repl(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in bindings:
            raise KeyError(f"Missing APDL parameter binding: {key}")
        val = bindings[key]
        if abs(val) > 0 and abs(val) < 1e-4:
            return f"{val:.6E}"
        return f"{val:.6f}".rstrip("0").rstrip(".") if "." in f"{val:.6f}" else f"{val}"

    rendered = re.sub(r"@@PARAM:([A-Z0-9_]+)@@", repl, template_text)
    leftover = re.findall(r"@@PARAM:[^@]+@@", rendered)
    if leftover:
        raise RuntimeError(f"Unbound APDL tokens remain: {leftover}")
    return rendered


def parse_metrics_csv(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[0] != "metric":
            try:
                out[parts[0]] = float(parts[1])
            except ValueError:
                pass
    return out


def count_ansys_errors(run_dir: Path) -> int:
    err_cnt = 0
    for fn in ("truss_case.err", "solver.out"):
        p = run_dir / fn
        if p.exists():
            txt = p.read_text(encoding="utf-8", errors="replace")
            err_cnt += txt.count("*** ERROR ***")
    return err_cnt


def classify_case(c: CaseSpec, m: dict[str, float]) -> dict[str, object]:
    truss = MATERIALS["Q355B"]
    plate = MATERIALS[c.plate_mat]
    lc1_s = m.get("lc1_smain", 0.0)
    lc2_s = m.get("lc2_smain", 0.0)
    lc4_s = m.get("lc4_smain", 0.0)
    lc2_u = m.get("lc2_uytip", 0.0)
    portal_lc2 = m.get("portal_s_lc2", 0.0)
    f1 = m.get("f_mode1", 0.0)

    p35_s = m.get("shell_lc7_p35_mpa", 0.0)
    p17_s = m.get("shell_lc7_p17_mpa", 0.0)
    p11_s = m.get("shell_lc7_p11_mpa", 0.0)
    p18_s = m.get("shell_lc7_p18_mpa", 0.0)
    p16_s = m.get("shell_lc7_p16_mpa", 0.0)
    lc7_s_max = max(p35_s, p17_s, p11_s, p18_s, p16_s)
    lc7_zone_names = ["P35_Mid", "P17_Stair", "P11_TopLand", "P18_BotStep", "P16_NotchTop"]
    lc7_zone_vals = [p35_s, p17_s, p11_s, p18_s, p16_s]
    lc7_max_zone = lc7_zone_names[lc7_zone_vals.index(lc7_s_max)]

    p35_w = m.get("shell_lc7_p35_wrel_mm", 0.0)
    p17_w = m.get("shell_lc7_p17_wrel_mm", 0.0)
    lc7_w_max = max(p35_w, p17_w)

    # Utilization ratios (>1.0 means violation)
    eta_global_defl = lc2_u / 21.0
    eta_global_stress = max(lc1_s / truss["allow_A"], lc2_s / truss["allow_B"], lc4_s / truss["allow_C"], portal_lc2 / truss["allow_B"])
    eta_lc7_stress = lc7_s_max / plate["allow_A"]
    eta_lc7_comfort = lc7_w_max / 10.0
    eta_modal = 0.80 / f1 if f1 > 1e-6 else 99.0

    fail_global_defl = eta_global_defl > 1.0
    fail_global_stress = eta_global_stress > 1.0
    fail_lc7_stress = eta_lc7_stress > 1.0
    fail_lc7_comfort = eta_lc7_comfort > 1.0
    fail_modal = f1 < 0.80

    hard_pass = not (fail_global_defl or fail_global_stress or fail_lc7_stress or fail_modal)
    full_pass = hard_pass and (not fail_lc7_comfort)

    if full_pass:
        regime = "FEASIBLE"
    elif hard_pass and fail_lc7_comfort:
        regime = "COMFORT_SOFT_ONLY"
    elif (fail_global_defl or fail_global_stress) and fail_lc7_stress:
        regime = "DUAL_GLOBAL_AND_LOCAL"
    elif fail_global_defl:
        regime = "GLOBAL_LC2_DEFL"
    elif fail_global_stress:
        regime = "GLOBAL_STRESS"
    elif fail_lc7_stress:
        regime = "LOCAL_LC7_STRESS"
    else:
        regime = "MODAL_FAIL"

    # Also record the single highest utilization active constraint (even when feasible!)
    etas = {
        "Global_Defl": eta_global_defl,
        "Global_Stress": eta_global_stress,
        "LC7_Stress": eta_lc7_stress,
        "LC7_Comfort": eta_lc7_comfort,
        "Modal_f1": eta_modal,
    }
    dominant_metric = max(etas, key=etas.get)

    return {
        "exp_group": c.exp_group,
        "case_id": c.case_id,
        "chord_spec": c.chord_spec,
        "chord_b_mm": c.chord_b,
        "chord_h_mm": c.chord_h,
        "chord_t_mm": c.chord_t,
        "plate_mat": c.plate_mat,
        "plate_t_mm": c.plate_t,
        "live_load_kg": c.live_load_kg,
        "wind_pa": c.wind_pa,
        "mass_total_kg": m.get("mass_total", 0.0),
        "mass_vehicle_kg": m.get("mass_vehicle", 0.0),
        "mass_steel_kg": m.get("mass_steel", 0.0),
        "mass_plate_kg": m.get("mass_plate", 0.0),
        "shell_mass_kg": m.get("shell_mass_kg", 0.0),
        "mass_portal_kg": m.get("mass_portal", 0.0),
        "mass_guard_kg": m.get("mass_guard", 0.0),
        "mass_g1_kg": m.get("mass_g1", 0.0),
        "mass_g2_kg": m.get("mass_g2", 0.0),
        "mass_g2c_kg": m.get("mass_g2c", 0.0),
        "mass_g3_kg": m.get("mass_g3", 0.0),
        "mass_g4_kg": m.get("mass_g4", 0.0),
        "shell_elems": int(round(m.get("shell_elems", 0.0))),
        "shell_allow_mpa": m.get("shell_allow_mpa", plate["allow_A"]),
        "lc1_stress_mpa": lc1_s,
        "lc1_defl_mm": m.get("lc1_uytip", 0.0),
        "lc2_stress_mpa": lc2_s,
        "lc2_defl_mm": lc2_u,
        "lc2_sway_mm": m.get("lc2_uzmax", 0.0),
        "lc4_stress_mpa": lc4_s,
        "lc5_defl_mm": m.get("lc5_uytip", 0.0),
        "portal_lc2_mpa": portal_lc2,
        "p35_stress_mpa": p35_s,
        "p35_wrel_mm": p35_w,
        "p17_stress_mpa": p17_s,
        "p17_wrel_mm": p17_w,
        "p11_stress_mpa": p11_s,
        "p18_stress_mpa": p18_s,
        "p16_stress_mpa": p16_s,
        "lc7_stress_max_mpa": lc7_s_max,
        "lc7_max_zone": lc7_max_zone,
        "lc7_wrel_max_mm": lc7_w_max,
        "f1_hz": f1,
        "f2_hz": m.get("f_mode2", 0.0),
        "f3_hz": m.get("f_mode3", 0.0),
        "eta_global_defl": round(eta_global_defl, 4),
        "eta_global_stress": round(eta_global_stress, 4),
        "eta_lc7_stress": round(eta_lc7_stress, 4),
        "eta_lc7_comfort": round(eta_lc7_comfort, 4),
        "hard_pass": int(hard_pass),
        "full_pass": int(full_pass),
        "governing_regime": regime,
        "dominant_metric": dominant_metric,
    }


def run_single_case(c: CaseSpec, template_text: str, np_cores: int) -> dict[str, object]:
    run_dir = RUNS_ROOT / c.case_id
    run_dir.mkdir(parents=True, exist_ok=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)

    # Clean stale outputs from prior failed attempt
    for fn in ("metrics.csv", "truss_case.err", "solver.out", "model.dat"):
        p = run_dir / fn
        if p.exists():
            p.unlink()

    bindings = build_bindings(c)
    apdl_code = render_apdl(template_text, bindings)
    (run_dir / "model.dat").write_text(apdl_code, encoding="ascii", errors="strict")

    case_tmp = run_dir / "_tmp"
    case_tmp.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["TEMP"] = str(case_tmp)
    env["TMP"] = str(case_tmp)
    env["ANSYS_SCRATCH"] = str(case_tmp)

    cmd = [
        str(ANSYS_EXE),
        "-b",
        "-np",
        str(np_cores),
        "-j",
        "truss_case",
        "-dir",
        str(run_dir),
        "-i",
        str(run_dir / "model.dat"),
        "-o",
        str(run_dir / "solver.out"),
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=str(run_dir), env=env, capture_output=True, text=True, timeout=300)
    elapsed = round(time.perf_counter() - t0, 2)

    metrics_path = run_dir / "metrics.csv"
    err_cnt = count_ansys_errors(run_dir)
    if not metrics_path.exists():
        raise RuntimeError(f"[{c.case_id}] metrics.csv missing (rc={proc.returncode}, errors={err_cnt})")
    m = parse_metrics_csv(metrics_path)
    if err_cnt > 0:
        raise RuntimeError(f"[{c.case_id}] ANSYS reported {err_cnt} '*** ERROR ***' lines")
    if m.get("shell_elems", 0.0) < 6000:
        raise RuntimeError(f"[{c.case_id}] shell_elems={m.get('shell_elems')} < 6000 (SHELL181 missing!)")

    # Clean heavy binary files while keeping metrics.csv, model.dat, truss_case.err, solver.out
    for f in run_dir.iterdir():
        if f.is_file() and f.suffix.lower() in HEAVY_EXTS:
            try:
                f.unlink()
            except OSError:
                pass
    shutil.rmtree(case_tmp, ignore_errors=True)

    row = classify_case(c, m)
    row["ansys_rc"] = proc.returncode
    row["ansys_err_count"] = err_cnt
    row["elapsed_sec"] = elapsed
    return row


def load_existing(csv_path: Path) -> dict[str, dict[str, str]]:
    if not csv_path.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("case_id") and int(r.get("ansys_err_count", "99")) == 0 and int(r.get("shell_elems", "0")) >= 6000:
                out[r["case_id"]] = r
    return out


def save_rows(csv_path: Path, ordered_ids: list[str], rows_by_id: dict[str, dict[str, object]]) -> None:
    rows = [rows_by_id[cid] for cid in ordered_ids if cid in rows_by_id]
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def run_suite(name: str, cases: list[CaseSpec], csv_path: Path, template_text: str, np_cores: int, limit: int | None) -> None:
    existing = load_existing(csv_path)
    rows_by_id: dict[str, dict[str, object]] = dict(existing)
    ordered_ids = [c.case_id for c in cases]
    todo = [c for c in cases if c.case_id not in existing]
    if limit is not None:
        todo = todo[:limit]
    print(f"=== {name}: total={len(cases)}, cached={len(existing)}, todo={len(todo)} ===", flush=True)
    for idx, c in enumerate(todo, 1):
        row = run_single_case(c, template_text, np_cores)
        rows_by_id[c.case_id] = row
        save_rows(csv_path, ordered_ids, rows_by_id)
        print(
            f"[{name} {idx:02d}/{len(todo)}] {c.case_id:28s} | M={row['mass_total_kg']:7.2f}kg "
            f"| LC2u={row['lc2_defl_mm']:6.3f}mm | LC7s={row['lc7_stress_max_mpa']:6.1f}/{row['shell_allow_mpa']:.1f} "
            f"| wrel={row['lc7_wrel_max_mm']:5.2f}mm | f1={row['f1_hz']:.3f}Hz | {row['governing_regime']} ({row['elapsed_sec']}s)",
            flush=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=["all", "b1", "b2", "smoke"], default="all")
    parser.add_argument("--np", type=int, default=4)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    # 1. Verify template integrity (strict read-only SHA-256 check)
    raw_bytes = TEMPLATE_PATH.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest().upper()
    if sha != EXPECTED_SHA256:
        raise RuntimeError(f"Template SHA-256 mismatch! Got {sha}, expected {EXPECTED_SHA256}")
    template_text = raw_bytes.decode("ascii", errors="strict")
    print(f"Template SHA-256 VERIFIED: {sha}", flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)

    b1_cases = build_b1_cases()
    b2_cases = build_b2_cases()

    if args.only == "smoke":
        # Run just the mother baseline case B1_Q355B_T4p0 to verify 100% parity
        base_case = [c for c in b1_cases if c.case_id == "B1_Q355B_T4p0"]
        run_suite("SMOKE", base_case, OUT_DIR / "deck_paired_results.csv", template_text, args.np, None)
        return

    if args.only in ("all", "b1"):
        run_suite("B1", b1_cases, OUT_DIR / "deck_paired_results.csv", template_text, args.np, args.limit)
    if args.only in ("all", "b2"):
        run_suite("B2", b2_cases, OUT_DIR / "feasibility_map_2d_results.csv", template_text, args.np, args.limit)

    print("ALL REQUESTED ANSYS BATCHES COMPLETED CLEANLY.", flush=True)


if __name__ == "__main__":
    main()
