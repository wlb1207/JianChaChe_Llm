#!/usr/bin/env python3
"""Live two-turn parsing and bounded catalogue search through the shared controller.

The final feasible candidate is the lightest among those actually evaluated.
CAD correspondence and assembly interference review are separate evidence gates.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from envelope_solver import solve_cross_section  # noqa: E402
from llm_closed_loop_engine import (  # noqa: E402
    ROBUSTNESS_MARGIN_MM,
    RUNS_ROOT,
    build_bridge_from_parsed,
    evaluate_apdl_calibrated,
    freeze_design_json,
    llm_parse_requirement,
    llm_propose_decision,
    load_leak_free_catalog,
)

STEP3_RUNS_ROOT = RUNS_ROOT / "step3_goal_search"
SW_AUDIT_46_25KN = Path(r"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1\oem_test1_4_6_25kN_audit.json")
STEP1_CAL_JSON = BASE_DIR / "step1_cad_calibration.json"
TRACE_OUT_JSON = BASE_DIR / "step3_goal_search_trace_v2.json"
LLM_MODEL = "gpt-6.1-sol"


def main() -> None:
    STEP3_RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    catalog = load_leak_free_catalog()
    spec_by_id = {c["spec_id"]: c for c in catalog}

    trace: Dict[str, Any] = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "task_id": "STEP3_LIVE_LLM_MIN_MASS_WIDE_BOX_25KN",
        "llm_model": LLM_MODEL,
        "objective": "由真实 gpt-6.1-sol（严格零泄题）主导需求解析、缺项追问、跨层故障归因、候选修正与方案取舍；全部几何与力学裁决由冻结 2D 包络求解器、ANSYS 18.0 全口径实算（含实测斜拉 B-Rep 门控）与 SolidWorks 2018 实体核验完成。",
        "zero_leakage_declaration": "传给 gpt-6.1-sol 的系统提示词仅包含本地 JT/T 1430-2022 摘要、GB/T 6728 型钢几何参数表 (A, Ix, b0/t, CAD H<=85mm 门架净空分级) 与通用空间桁架设计原则，严格不含任何算例实算挠度或降幅百分比。",
    }

    # ------------------------------------------------------------------
    # Stage 1: Live gpt-6.1-sol Two-Turn NL Parsing & Clarification
    # ------------------------------------------------------------------
    turn0_text = (
        "有一座宽幅斜腹板单箱单室箱梁桥：底板宽 7.4 米，斜腹板顶宽 11.0 米，桥面总宽 17.6 米，梁高 3.4 米；"
        "桥底既有 4.20 米轨道严禁改动；要求梁底、两侧腹板与翼缘底面全断面必须覆盖检修；"
        "额定总载荷 25 kN；希望整车尽量轻（软目标：有限元悬挂质量尽量控制在 6.7 吨以内），"
        "但如果与结构刚度安全冲突，减重目标可适度让步。"
    )
    print(f"[Stage 1 Turn 0] Calling live {LLM_MODEL} parser ...", flush=True)
    t0_parsed, t0_meta = llm_parse_requirement(turn0_text, prev_state=None, model_override=LLM_MODEL)
    bridge_t0 = build_bridge_from_parsed("Step3_Turn0", t0_parsed)
    solver_t0 = solve_cross_section(bridge_t0)
    print(
        f"  -> LLM status: missing={t0_parsed.get('missing_fields')}, solver_status={solver_t0['status']}, "
        f"latency={t0_meta['latency_s']}s",
        flush=True,
    )
    assert solver_t0["status"] == "INPUT_INCOMPLETE", f"Expected INPUT_INCOMPLETE on Turn 0, got {solver_t0['status']}"

    turn1_text = "踏板距梁底净高按 2.0 米控制。"
    print(f"[Stage 1 Turn 1] Calling live {LLM_MODEL} parser with clarification reply ...", flush=True)
    t1_parsed, t1_meta = llm_parse_requirement(turn1_text, prev_state=t0_parsed, model_override=LLM_MODEL)
    bridge = build_bridge_from_parsed("T2", t1_parsed)
    geom_res = solve_cross_section(bridge)
    print(
        f"  -> Merged: walkway={t1_parsed.get('walkway_to_soffit_mm')}mm, load={t1_parsed.get('rated_load_kn')}kN, "
        f"solver_status={geom_res['status']}, feasible={geom_res.get('feasible_count')}, latency={t1_meta['latency_s']}s",
        flush=True,
    )
    assert geom_res["status"] == "CANDIDATES_FOUND", f"Expected CANDIDATES_FOUND, got {geom_res}"

    trace["stage1_live_llm_requirement_parsing"] = {
        "turn0_customer_input": turn0_text,
        "turn0_llm_parsed": t0_parsed,
        "turn0_llm_meta": t0_meta,
        "turn0_solver_verdict": solver_t0["status"],
        "turn1_customer_reply": turn1_text,
        "turn1_llm_parsed": t1_parsed,
        "turn1_llm_meta": t1_meta,
    }

    # ------------------------------------------------------------------
    # Stage 2: Frozen 30-Topology 2D Geometric Enumeration
    # ------------------------------------------------------------------
    solver_sha = hashlib.sha256((BASE_DIR / "envelope_solver.py").read_bytes()).hexdigest().upper()
    feasible_2d = geom_res["candidates"]
    n1_best = feasible_2d[0]["n1"]
    n2_best = feasible_2d[0]["n2"]
    assert (n1_best, n2_best) == (4, 6), f"Unexpected best 2D layout: {(n1_best, n2_best)}"

    trace["stage2_geometry_2d_filtering"] = {
        "solver_sha256": solver_sha,
        "total_topologies_evaluated": geom_res["evaluated_total"],
        "rejected_total": geom_res["evaluated_total"] - geom_res["feasible_count"],
        "rejected_breakdown": None,  # Solver does not export all rejected records.
        "feasible_candidates_ranked_by_mass": [
            {
                "n1": c["n1"],
                "n2": c["n2"],
                "rail_gauge_mm": c["rail_gauge_mm"],
                "true_width_mm": c["true_width_mm"],
                "cantilever_brep_mm": c["cantilever_len_mm"],
                "min_clearance_mm": c["min_clearance_mm"],
                "worst_reach_mm": c["worst_reach_mm"],
                "est_sw_mass_kg": c["est_mass_kg"],
                "cad_status": "AWAITING_CURRENT_ASSEMBLY_EVIDENCE",
            }
            for c in feasible_2d
        ],
        "selected_layout": {"n1": n1_best, "n2": n2_best},
    }

    from design_search import run_search
    from design_contract import find_joint_evidence
    shared = run_search(bridge, n1_best, n2_best, "S0", STEP3_RUNS_ROOT,
                        "shared_step3", llm_propose_decision, evaluation_budget=7,
                        mass_cap=t1_parsed.get("soft_mass_cap_kg"),
                        mass_waivable=t1_parsed.get("soft_mass_waivable",False),
                        customer_text=turn0_text+" "+turn1_text, progress=print)
    trace["method_version"] = 2
    trace["scope"] = shared["scope"]
    trace["stage3_shared_search"] = shared
    if shared["best"]:
        trace["stage4_joint_cad_cae_acceptance"] = find_joint_evidence(
            shared["frozen_design"]["payload"], RUNS_ROOT)
    else:
        trace["stage4_joint_cad_cae_acceptance"] = {"status":"NO_FEASIBLE_CANDIDATE"}
    TRACE_OUT_JSON.write_text(json.dumps(trace,ensure_ascii=False,indent=2),encoding="utf-8")
    print("SAVED SHARED CONTROLLER TRACE:",TRACE_OUT_JSON,flush=True)


if __name__ == "__main__":
    main()
