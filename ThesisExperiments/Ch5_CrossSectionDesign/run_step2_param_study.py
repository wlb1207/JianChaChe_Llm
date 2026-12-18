#!/usr/bin/env python3
"""Step 2 Parametric Sensitivity Study & Verified Candidate Specification Catalog.

Executes a clean, zero-confounding orthogonal design study on the calibrated Step 1 baseline:
  - Part A: Complete 30-topology (N1 in [2..7], N2 in [3..7]) 2D geometric sensitivity using
    frozen envelope_solver.py (SHA-256 verified).
  - Part B: 16 full-physics ANSYS 18.0 runs (LC1..LC7 5-zone SHELL181, LC1 PSTRES,ON prestressed
    modal, 8-corner same-element signed E4 fatigue, strict B-Rep L'/400 limit):
      * Sweep A (Mid-span N1): N1 in {3, 4, 5, 6} at N2=5, S0 (70x70x5/w5/c5), 15.69 kN
      * Sweep B (Arm N2, fixed G=4.20m): N2 in {3, 4, 5, 6, 7} at N1=4, S0, 15.69 kN (+ S5 rescue on 4,7)
      * Sweep C (GB/T 6728 Member Catalog): S0..S6 at (4,6), 25.0 kN heavy load (isolates chord H, B, t & web_t)

Outputs (in Ch5_CrossSectionDesign/):
  - step2_param_study_results.json
  - step2_candidate_spec_catalog.json
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import build_parametric_apdl as apdl  # noqa: E402
import envelope_solver as es  # noqa: E402

FROZEN_SOLVER_SHA256 = "12DEBA699D074EA6C4824335C02545375A9276B073804A47B7FE8A7A564DF90C"
RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\step2_param_study")
STEP1_CAL_45 = Path(r"E:\ANSYS_APDL_Workspace\runs\step1_cal_4_5_baseline\apdl_audit.json")
STEP1_CAL_46N = Path(r"E:\ANSYS_APDL_Workspace\runs\step1_cal_4_6_25kN_nominal\apdl_audit.json")

# Verified Q355B GB/T 6728-2025 candidate member specification catalog
SPEC_CATALOG: List[Dict[str, Any]] = [
    {
        "spec_id": "S0", "label": "70×70×5 / w5 / c5",
        "chord_b": 70.0, "chord_h": 70.0, "chord_t": 5.0, "web_t": 5.0, "col70_t": 5.0,
        "cad_portal_clearance": "zero_contact (OEM baseline H=70<=85mm)",
        "role": "原厂基准规格（常规 15 kN 载荷）",
    },
    {
        "spec_id": "S1", "label": "80×80×5 / w5 / c5",
        "chord_b": 80.0, "chord_h": 80.0, "chord_t": 5.0, "web_t": 5.0, "col70_t": 5.0,
        "cad_portal_clearance": "zero_contact (H=80<=85mm, red_tube=1270mm)",
        "role": "轻幅扩廓方管（薄壁提刚度）",
    },
    {
        "spec_id": "S2", "label": "80×80×6 / w5 / c6",
        "chord_b": 80.0, "chord_h": 80.0, "chord_t": 6.0, "web_t": 5.0, "col70_t": 6.0,
        "cad_portal_clearance": "zero_contact (H=80<=85mm, red_tube=1270mm)",
        "role": "加厚主弦杆与端柱（腹杆维持 5 mm，用于分离腹杆效应）",
    },
    {
        "spec_id": "S3", "label": "80×80×6 / w6 / c6",
        "chord_b": 80.0, "chord_h": 80.0, "chord_t": 6.0, "web_t": 6.0, "col70_t": 6.0,
        "cad_portal_clearance": "zero_contact (H=80<=85mm, red_tube=1270mm)",
        "role": "全桁架加厚方管（与 S2 对比精确分离腹杆 5->6mm 剪切贡献）",
    },
    {
        "spec_id": "S4", "label": "80×85×6 / w6 / c6",
        "chord_b": 80.0, "chord_h": 85.0, "chord_t": 6.0, "web_t": 6.0, "col70_t": 6.0,
        "cad_portal_clearance": "zero_contact (H=85mm SW 零门架碰触上限)",
        "role": "强轴矩形管轻量重载推荐规格（H=85mm 兼顾三维零冲突）",
    },
    {
        "spec_id": "S5", "label": "80×100×6 / w6 / c6",
        "chord_b": 80.0, "chord_h": 100.0, "chord_t": 6.0, "web_t": 6.0, "col70_t": 6.0,
        "cad_portal_clearance": "portal_check_required (H=100>85mm, 需核门架/法兰净空)",
        "role": "深强轴矩形管高刚度储备规格（重载/大悬臂主力）",
    },
    {
        "spec_id": "S6", "label": "100×100×6 / w6 / c6",
        "chord_b": 100.0, "chord_h": 100.0, "chord_t": 6.0, "web_t": 6.0, "col70_t": 6.0,
        "cad_portal_clearance": "portal_check_required (H=100>85mm, red_tube=1250mm)",
        "role": "重型大方管上限规格（用于评估增宽 B vs 增高 H 的比刚度效率）",
    },
]


def rect_section_props(b: float, h: float, t: float) -> Dict[str, float]:
    """Exact theoretical HREC section properties (strong axis bending about horizontal axis -> height h)."""
    bi, hi = b - 2.0 * t, h - 2.0 * t
    area_mm2 = b * h - bi * hi
    ix_mm4 = (b * h**3 - bi * hi**3) / 12.0  # Strong axis (in-plane vertical bending!)
    iy_mm4 = (h * b**3 - hi * bi**3) / 12.0  # Weak axis (out-of-plane lateral wind)
    wx_mm3 = ix_mm4 / (h * 0.5)
    # GB 50017-2017 Table 7.3.2 axial compression plate b0/t <= 40 * eps_k (Q355: eps_k = sqrt(235/355) = 0.8136 -> 32.54)
    b0_over_t = (max(b, h) - 2.0 * t) / t
    return {
        "area_mm2": round(area_mm2, 1),
        "linear_mass_kg_m": round(area_mm2 * 7.85e-3, 3),
        "Ix_cm4": round(ix_mm4 / 1e4, 2),
        "Iy_cm4": round(iy_mm4 / 1e4, 2),
        "Wx_cm3": round(wx_mm3 / 1e3, 2),
        "b0_over_t": round(b0_over_t, 2),
        "gb50017_local_buckling_pass": b0_over_t <= 32.54,
    }


def _evaluate_2d_single(bridge: es.BridgeCrossSectionInput, n1: int, n2: int) -> Dict[str, Any]:
    poly, segs = es.build_bridge_half_polygon(bridge)
    car = es.build_car_half_geometry(n1, n2)
    min_clr, _, clr_pt = es._signed_clearance_car_to_bridge(car["inner_steel_polyline"], poly)
    worst_reach, reach_zone, reach_pt, per_zone = es._check_inspection_reach(
        segs, bridge.inspection_targets, car["standing_segments"]
    )
    tow_in_s = car["inner_steel_polyline"][-1][0]
    tow_y_lo = car["inner_steel_polyline"][-2][1]
    tow_y_hi = car["inner_steel_polyline"][-1][1]
    deck_half = float(bridge.deck_total_width_mm) * 0.5
    deck_top_y = float(bridge.walkway_to_soffit_mm) + float(bridge.girder_height_mm)
    tow_gap = round(tow_in_s - deck_half, 1)

    viol_codes = []
    if bridge.rail_mode == "fixed" and abs(car["rail_gauge_mm"] - float(bridge.rail_gauge_mm)) > es.JT1430_RAIL_GAUGE_TOL_MM:
        viol_codes.append("RAIL_GAUGE_MISMATCH")
    if bridge.rail_mode == "free" and car["rail_gauge_mm"] > float(bridge.bottom_width_mm) - 2.0 * es.DEFAULT_RAIL_EDGE_MARGIN_MM:
        viol_codes.append("RAIL_GAUGE_EXCEEDS_SOFFIT")
    if min_clr < bridge.min_clearance_mm:
        viol_codes.append("BRIDGE_COLLISION")
    if worst_reach > bridge.max_reach_mm:
        viol_codes.append("INSPECTION_UNREACHABLE")
    if tow_gap > es.DEFAULT_TOWER_EDGE_MAX_GAP_MM or not (tow_y_lo - 500.0 <= deck_top_y <= tow_y_hi):
        viol_codes.append("TOWER_EDGE_MISALIGNED")

    return {
        "n1": n1, "n2": n2,
        "rail_gauge_mm": car["rail_gauge_mm"],
        "true_width_mm": car["true_width_mm"],
        "true_height_mm": car["true_height_mm"],
        "cantilever_brep_mm": car["cantilever_len_mm"],
        "est_sw_mass_kg": car["est_mass_kg"],
        "min_clearance_mm": min_clr,
        "worst_reach_mm": worst_reach,
        "worst_reach_zone": reach_zone,
        "per_zone_reach_mm": per_zone,
        "tower_edge_gap_mm": tow_gap,
        "feasible_2d": len(viol_codes) == 0,
        "violations": viol_codes,
    }


def run_2d_geometry_study() -> Dict[str, Any]:
    sha = hashlib.sha256((BASE_DIR / "envelope_solver.py").read_bytes()).hexdigest().upper()
    assert sha == FROZEN_SOLVER_SHA256, f"Frozen solver hash mismatch: {sha}"

    # Full 30-topology intrinsic vehicle geometry grid
    from design_space_contract import cad_record
    grid30 = []
    for n1 in es.ALLOWED_N1:
        for n2 in es.ALLOWED_N2:
            g = es.build_car_half_geometry(n1, n2)
            grid30.append({
                "n1": n1, "n2": n2,
                "rail_gauge_mm": g["rail_gauge_mm"],
                "true_width_mm": g["true_width_mm"],
                "true_height_mm": g["true_height_mm"],
                "l_cant_brep_mm": g["cantilever_len_mm"],
                "lim_mid_steel_mm": round(g["rail_gauge_mm"] / 800.0, 2),
                "lim_cant_steel_mm": round(g["cantilever_len_mm"] / 400.0, 2),
                "est_sw_mass_kg": g["est_mass_kg"],
                "cad_hw_verified_tier": bool(cad_record(n1, n2, 0., 0., (70., 70., 5., 5., 5.))),
            })

    dev1 = es.BridgeCrossSectionInput(
        name="Dev-1_15m", bottom_width_mm=6800, web_top_width_mm=9000, deck_total_width_mm=15000,
        girder_height_mm=2600, wing_root_thick_mm=400, wing_tip_thick_mm=220,
        rail_mode="fixed", rail_gauge_mm=4200, walkway_to_soffit_mm=2000, rated_load_kn=15.0,
        inspection_targets=["soffit", "web", "wing_soffit"],
    )
    t1a = es.BridgeCrossSectionInput(
        name="Test-1A_17.6m", bottom_width_mm=7400, web_top_width_mm=11000, deck_total_width_mm=17600,
        girder_height_mm=3400, wing_root_thick_mm=450, wing_tip_thick_mm=250,
        rail_mode="fixed", rail_gauge_mm=4200, walkway_to_soffit_mm=2000, rated_load_kn=15.0,
        inspection_targets=["soffit", "web", "wing_soffit"],
    )
    t1b_free = es.BridgeCrossSectionInput(
        name="Test-1B_17.6m_Free", bottom_width_mm=7400, web_top_width_mm=11000, deck_total_width_mm=17600,
        girder_height_mm=3400, wing_root_thick_mm=450, wing_tip_thick_mm=250,
        rail_mode="free", rail_gauge_mm=None, walkway_to_soffit_mm=2000, rated_load_kn=25.0,
        inspection_targets=["soffit", "web", "wing_soffit"],
    )

    return {
        "solver_sha256": sha,
        "grid30_vehicle_geometry": grid30,
        "dev1_n2_sweep_fixed_n1_4": [_evaluate_2d_single(dev1, 4, n2) for n2 in es.ALLOWED_N2],
        "test1a_n2_sweep_fixed_n1_4": [_evaluate_2d_single(t1a, 4, n2) for n2 in es.ALLOWED_N2],
        "test1b_free_n1_sweep_fixed_n2_6": [_evaluate_2d_single(t1b_free, n1, 6) for n1 in es.ALLOWED_N1],
    }


def _extract_apdl_row(tag: str, sweep: str, spec_id: str, params: apdl.ApdlDesignParams, audit_path: Path, data: dict) -> Dict[str, Any]:
    aud = data["audit"]
    kr = aud["key_responses"]
    lims = aud["limits"]
    fat = aud["fatigue_e4_gb3811"]
    eq_max = max(aud["eq_err_pct"].values())
    lc7_max = max(kr["lc7_p35_mpa"], kr["lc7_p17_mpa"], kr["lc7_p11_mpa"], kr["lc7_p18_mpa"], kr["lc7_p16_mpa"])
    stiffness = aud.get("static_stiffness")
    # Historical CSVs have LC5 windows only. Never substitute a combined LC2 value.
    cant, mid = ((stiffness["cant_mm"], stiffness["mid_mm"]) if stiffness else
                 (abs(kr["lc5_uytip_mm"]), abs(kr["lc5_uymid_mm"])))
    util_cant = round(cant / (stiffness["cant_limit_mm"] if stiffness else lims["lim_cant_mm"]), 4)
    util_mid = round(mid / (stiffness["mid_limit_mm"] if stiffness else lims["lim_mid_mm"]), 4)
    combos = aud.get("stress_combinations")
    util_stress = round(max(v["peak_mpa"]/v["limit_mpa"] for v in combos.values()) if combos else
                        kr["lc2_smain_mpa"] / lims["s_allow_lc2_mpa"], 4)
    util_lc7 = round(lc7_max / lims["dk_allow_mpa"], 4)
    util_fat = round(1.0 / max(0.01, fat["nf_k4"]), 4)
    util_modal = round(1.0 / max(0.01, kr["f_mode1_hz"]), 4) if kr["f_mode1_hz"] > 0 else 0.0
    utils = {
        "cant_deflection": util_cant,
        "mid_deflection": util_mid,
        "primary_stress": util_stress,
        "lc7_walkway_shell": util_lc7,
        "fatigue_e4_k4": util_fat,
        "modal_f1_1hz": util_modal,
    }
    governing = max(utils.items(), key=lambda kv: kv[1])
    return {
        "tag": tag,
        "sweep": sweep,
        "spec_id": spec_id,
        "n1": params.n1,
        "n2": params.n2,
        "chord": f"{int(params.upper_b)}x{int(params.upper_h)}x{int(params.upper_t)}",
        "web_t": params.web_t,
        "col70_t": params.col70_t,
        "live_kn": round(params.live_total_n / 1000.0, 2),
        "ansys_errors": data["ansys_errors"],
        "ansys_warnings": data["ansys_warnings"],
        "eq_err_max_pct": round(eq_max, 4),
        "mass_suspended_kg": kr["mass_tot_kg"],
        "l_span_mm": data["metrics"]["l_span_mm"],
        "l_cant_brep_mm": data["metrics"]["l_cant_mm"],
        "lc2_uytip_mm": kr["lc2_uytip_mm"],
        "lim_cant_brep_mm": lims["lim_cant_mm"],
        "lim_cant_nom_mm": lims["lim_cant_nom_mm"],
        "lc2_uymid_mm": kr["lc2_uymid_mm"],
        "lim_mid_mm": lims["lim_mid_mm"],
        "lc5_uytip_mm": kr["lc5_uytip_mm"],
        "stiffness_basis": "LC5_FIXED" if stiffness else "LEGACY_LC5_WINDOW",
        "lc5_cant_mm": cant, "lc5_mid_mm": mid,
        "lc2_smain_mpa": kr["lc2_smain_mpa"],
        "lc4_smain_mpa": kr["lc4_smain_mpa"],
        "lc7_max_mpa": round(lc7_max, 2),
        "lc7_p35_mpa": kr["lc7_p35_mpa"],
        "lc7_p17_mpa": kr["lc7_p17_mpa"],
        "lc7_p16_mpa": kr["lc7_p16_mpa"],
        "f_mode1_hz": kr["f_mode1_hz"],
        "f_mode2_hz": kr["f_mode2_hz"],
        "f_mode3_hz": kr["f_mode3_hz"],
        "fat_nf_k3": fat["nf_k3"],
        "fat_nf_k4": fat["nf_k4"],
        "fat_max_ds_mpa": fat.get("max_delta_s_mpa", 0.0),
        "fat_ctrl_dom": fat.get("ctrl_dom", 0),
        "fat_life_k4_1e4": fat["life_k4_1e4_cycles"],
        "utilizations": utils,
        "governing_constraint": governing[0],
        "governing_utilization": governing[1],
        "overall_pass": aud["overall_pass"],
        "violations": aud["violations"],
        "audit_path": str(audit_path),
    }


def run_or_reuse_apdl(
    tag: str, sweep: str, spec_id: str, params: apdl.ApdlDesignParams, reuse_audit: Path | None = None
) -> Dict[str, Any]:
    if reuse_audit is not None and reuse_audit.exists():
        data = json.loads(reuse_audit.read_text(encoding="utf-8"))
        print(f"  [REUSE] {tag:24s} -> mass={data['audit']['key_responses']['mass_tot_kg']:.1f}kg, UY={data['audit']['key_responses']['lc2_uytip_mm']:.3f}mm, F1={data['audit']['key_responses']['f_mode1_hz']:.3f}Hz, nfK4={data['audit']['fatigue_e4_gb3811']['nf_k4']:.2f}, pass={data['audit']['overall_pass']}", flush=True)
        return _extract_apdl_row(tag, sweep, spec_id, params, reuse_audit, data)

    workdir = RUNS_ROOT / tag
    audit_path = workdir / "apdl_audit.json"
    if audit_path.exists():
        data = json.loads(audit_path.read_text(encoding="utf-8"))
        if data.get("ok") and data.get("audit", {}).get("fatigue_e4_gb3811", {}).get("method") == "8_corner_signed_same_element_apdl":
            print(f"  [CACHE] {tag:24s} -> mass={data['audit']['key_responses']['mass_tot_kg']:.1f}kg, UY={data['audit']['key_responses']['lc2_uytip_mm']:.3f}mm, F1={data['audit']['key_responses']['f_mode1_hz']:.3f}Hz, nfK4={data['audit']['fatigue_e4_gb3811']['nf_k4']:.2f}, pass={data['audit']['overall_pass']}", flush=True)
            return _extract_apdl_row(tag, sweep, spec_id, params, audit_path, data)

    t0 = time.perf_counter()
    print(f"  [ANSYS] {tag:24s} ({params.n1},{params.n2}) {int(params.upper_b)}x{int(params.upper_h)}x{int(params.upper_t)} w={params.web_t:g} c={params.col70_t:g} @ {params.live_total_n/1000:.2f}kN ...", flush=True)
    res = apdl.run_parametric_apdl(params, workdir, jobname=f"s2_{params.n1}{params.n2}")
    dt = time.perf_counter() - t0
    if not res.get("ok") or res.get("ansys_errors", 1) != 0:
        raise RuntimeError(f"ANSYS failed on {tag}: errors={res.get('ansys_errors')}, stdout={res.get('stdout','')[-500:]}")
    kr = res["audit"]["key_responses"]
    fat = res["audit"]["fatigue_e4_gb3811"]
    print(f"    -> DONE {dt:.1f}s | 0Err/{res['ansys_warnings']}Warn | mass={kr['mass_tot_kg']:.1f}kg | LC5 UY={res['audit']['static_stiffness']['cant_mm']:.3f}/{res['audit']['limits']['lim_cant_mm']:.3f}mm | S={kr['lc2_smain_mpa']:.1f}MPa | F1={kr['f_mode1_hz']:.3f}Hz | nfK4={fat['nf_k4']:.2f} | pass={res['audit']['overall_pass']}", flush=True)
    return _extract_apdl_row(tag, sweep, spec_id, params, audit_path, res)


def main() -> None:
    print("=== Step 2A: Running Frozen 2D Geometric Sensitivity Study (30 Topologies) ===", flush=True)
    geom_study = run_2d_geometry_study()

    spec_map = {s["spec_id"]: s for s in SPEC_CATALOG}

    def _mk(n1: int, n2: int, sid: str, live_kn: float) -> apdl.ApdlDesignParams:
        s = spec_map[sid]
        return apdl.ApdlDesignParams(
            n1=n1, n2=n2,
            upper_b=s["chord_b"], upper_h=s["chord_h"], upper_t=s["chord_t"],
            lower_b=s["chord_b"], lower_h=s["chord_h"], lower_t=s["chord_t"],
            web_t=s["web_t"], col70_t=s["col70_t"],
            material="Q355B", live_total_n=live_kn * 1000.0,
            do_modal=1, modal_prestress=1, do_fatigue=1, fat_work_class=4,
        )

    plan: List[Tuple[str, str, str, apdl.ApdlDesignParams, Path | None]] = [
        # Sweep A: Pure N1 sweep (N2=5, S0, 15.69 kN)
        ("swA_n1_3_n2_5", "SweepA_N1", "S0", _mk(3, 5, "S0", 15.69064), None),
        ("swA_n1_4_n2_5", "SweepA_N1", "S0", _mk(4, 5, "S0", 15.69064), STEP1_CAL_45),
        ("swA_n1_5_n2_5", "SweepA_N1", "S0", _mk(5, 5, "S0", 15.69064), None),
        ("swA_n1_6_n2_5", "SweepA_N1", "S0", _mk(6, 5, "S0", 15.69064), None),
        # Sweep B: Pure N2 sweep at fixed rail gauge G=4.20m (N1=4, S0, 15.69 kN) + S5 rescue at (4,7)
        ("swB_n1_4_n2_3", "SweepB_N2", "S0", _mk(4, 3, "S0", 15.69064), None),
        ("swB_n1_4_n2_4", "SweepB_N2", "S0", _mk(4, 4, "S0", 15.69064), None),
        ("swB_n1_4_n2_6", "SweepB_N2", "S0", _mk(4, 6, "S0", 15.69064), None),
        ("swB_n1_4_n2_7", "SweepB_N2", "S0", _mk(4, 7, "S0", 15.69064), None),
        ("swB_n1_4_n2_7_S5", "SweepB_N2_Rescue", "S5", _mk(4, 7, "S5", 15.69064), None),
        # Sweep C: GB/T 6728 Member Section Catalog on (4,6) @ 25.0 kN heavy load
        ("swC_46_25kN_S0", "SweepC_Section", "S0", _mk(4, 6, "S0", 25.0), None),
        ("swC_46_25kN_S1", "SweepC_Section", "S1", _mk(4, 6, "S1", 25.0), None),
        ("swC_46_25kN_S2", "SweepC_Section", "S2", _mk(4, 6, "S2", 25.0), None),
        ("swC_46_25kN_S3", "SweepC_Section", "S3", _mk(4, 6, "S3", 25.0), None),
        ("swC_46_25kN_S4", "SweepC_Section", "S4", _mk(4, 6, "S4", 25.0), STEP1_CAL_46N),
        ("swC_46_25kN_S5", "SweepC_Section", "S5", _mk(4, 6, "S5", 25.0), None),
        ("swC_46_25kN_S6", "SweepC_Section", "S6", _mk(4, 6, "S6", 25.0), None),
    ]

    print(f"\n=== Step 2B: Running {len(plan)} Full-Physics Calibrated ANSYS 18.0 Orthogonal Cases ===", flush=True)
    apdl_rows: List[Dict[str, Any]] = []
    for tag, sweep, sid, prm, reuse in plan:
        apdl_rows.append(run_or_reuse_apdl(tag, sweep, sid, prm, reuse))

    # Build verified candidate specification catalog enriched with theoretical props & Sweep C efficiency
    by_tag = {r["tag"]: r for r in apdl_rows}
    s0_c = by_tag["swC_46_25kN_S0"]
    s0_props = rect_section_props(70.0, 70.0, 5.0)
    catalog_out = []
    for s in SPEC_CATALOG:
        props = rect_section_props(s["chord_b"], s["chord_h"], s["chord_t"])
        r = by_tag[f"swC_46_25kN_{s['spec_id']}"]
        dm = round(r["mass_suspended_kg"] - s0_c["mass_suspended_kg"], 2)
        duy = round(s0_c["lc2_uytip_mm"] - r["lc2_uytip_mm"], 3)
        eff_mm_per_100kg = round(duy / (dm / 100.0), 3) if dm > 1.0 else 0.0
        ix_ratio = round(props["Ix_cm4"] / s0_props["Ix_cm4"], 3)
        beta_eff = round(math.log(s0_c["lc2_uytip_mm"] / r["lc2_uytip_mm"]) / math.log(ix_ratio), 3) if ix_ratio > 1.01 else 0.0
        catalog_out.append({
            **s,
            "section_props": props,
            "Ix_ratio_vs_S0": ix_ratio,
            "benchmark_4_6_25kN": {
                "mass_suspended_kg": r["mass_suspended_kg"],
                "delta_mass_kg": dm,
                "lc2_uytip_mm": r["lc2_uytip_mm"],
                "lim_cant_brep_mm": r["lim_cant_brep_mm"],
                "deflection_reduction_mm": duy,
                "deflection_reduction_pct": round(duy / s0_c["lc2_uytip_mm"] * 100.0, 2),
                "stiffness_efficiency_mm_per_100kg": eff_mm_per_100kg,
                "effective_Ix_exponent_beta": beta_eff,
                "lc2_smain_mpa": r["lc2_smain_mpa"],
                "f_mode1_hz": r["f_mode1_hz"],
                "fat_nf_k4": r["fat_nf_k4"],
                "overall_pass": r["overall_pass"],
            },
        })

    # Compute pure web_t (5 -> 6 mm) isolation effect from S3 vs S2
    s2_c, s3_c = by_tag["swC_46_25kN_S2"], by_tag["swC_46_25kN_S3"]
    web_isolation = {
        "comparison": "S3 (80x80x6, web=6, col70=6) vs S2 (80x80x6, web=5, col70=6) on (4,6) @ 25kN",
        "delta_mass_kg": round(s3_c["mass_suspended_kg"] - s2_c["mass_suspended_kg"], 2),
        "delta_lc2_uytip_mm": round(s3_c["lc2_uytip_mm"] - s2_c["lc2_uytip_mm"], 3),
        "delta_lc2_smain_mpa": round(s3_c["lc2_smain_mpa"] - s2_c["lc2_smain_mpa"], 2),
        "delta_f_mode1_hz": round(s3_c["f_mode1_hz"] - s2_c["f_mode1_hz"], 3),
        "delta_fat_nf_k4": round(s3_c["fat_nf_k4"] - s2_c["fat_nf_k4"], 2),
    }

    study_out = {
        "baseline_calibration_note": "All ANSYS runs use Step 1 unified physics: B-Rep L'/400, LC1 PSTRES,ON prestressed modal, 8-corner signed E4 fatigue, 5-zone LC7 SHELL181.",
        "geometry_2d_study": geom_study,
        "apdl_orthogonal_sweeps": apdl_rows,
        "web_thickening_isolation": web_isolation,
    }
    (BASE_DIR / "step2_param_study_results.json").write_text(json.dumps(study_out, indent=2, ensure_ascii=False), encoding="utf-8")
    (BASE_DIR / "step2_candidate_spec_catalog.json").write_text(json.dumps(catalog_out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSAVED: {BASE_DIR / 'step2_param_study_results.json'}", flush=True)
    print(f"SAVED: {BASE_DIR / 'step2_candidate_spec_catalog.json'}", flush=True)


if __name__ == "__main__":
    main()
