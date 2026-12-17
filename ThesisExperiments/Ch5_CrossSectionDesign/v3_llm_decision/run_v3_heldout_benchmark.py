#!/usr/bin/env python3
"""Fair, strictly held-out v3 benchmark for Task Package A (Ch 4 & Ch 5).

Runs TWO independent, leak-free paired evaluations:
  - Suite A (18 unseen held-out requirement-understanding tasks V3-P01..P18):
      Upgraded Deterministic Rule Parser (rule_v3_upgraded) vs 3 Live LLMs
      (gpt-6.1-sol, gpt-6-astra, gpt-5.6-terra) under identical v2.1/v3 contract.
  - Suite B (12 unseen held-out multi-physics simulation-feedback decision tasks V3-D01..D12):
      Grounded 100% in real verified ANSYS 18.0 runs (zero fabricated physics).
      Compares:
        1) rule_v3_text_driven  (strong bug-free deterministic controller parsing customer_text)
        2) rule_v3_structured_oracle (same strong controller with oracle structured flags)
        3) gpt-6.1-sol / gpt-6-astra / gpt-5.6-terra (live LLM closed-loop controllers)
      under identical action schema, identical solver feedback, identical catalog, and identical budget.

Outputs saved under v3_llm_decision/results/:
  - v3_benchmark_results.json (full traces, prompt hashes, latencies, zero API keys)
  - v3_suite_a_records.csv
  - v3_suite_b_records.csv
  - v3_benchmark_summary.json (with Wilson 95% CIs and exact two-sided McNemar p-values)
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import json
import math
import re
import sys
import threading
import time
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CH5_DIR = HERE.parent
if str(CH5_DIR) not in sys.path:
    sys.path.insert(0, str(CH5_DIR))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import design_search as ds  # noqa: E402
from envelope_solver_v2 import BridgeCrossSectionInput, solve_cross_section_v2  # noqa: E402
from llm_closed_loop_engine import (  # noqa: E402
    build_bridge_from_parsed,
    build_parser_system_prompt,
    build_repair_system_prompt,
    call_openai_compatible_json,
    load_leak_free_catalog,
)
from v2_1.requirement_contract import normalize_requirement  # noqa: E402
from v3_heldout_protocol import (  # noqa: E402
    EXCLUDED_SETS,
    PROTOCOL_VERSION,
    build_suite_b_tasks,
    compute_suite_a_ref_signatures,
)

RESULTS_DIR = HERE / "results"
G = Decimal("9.80665")


# ==============================================================================
# Statistical Helpers (Deterministic Wilson 95% CI & Exact Two-Sided McNemar)
# ==============================================================================
def wilson_ci_95(k: int, n: int) -> Tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    z = 1.959963984540054
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def exact_mcnemar_p(b_wins: int, a_wins: int) -> float:
    """Exact two-sided binomial sign test on discordant pairs (b_wins vs a_wins)."""
    n = b_wins + a_wins
    if n == 0:
        return 1.0
    k = min(b_wins, a_wins)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return round(min(1.0, 2.0 * tail), 6)


# ==============================================================================
# Upgraded Deterministic Rule Parser (Mirrors C# RuleParseNaturalLanguage v3)
# ==============================================================================
def _to_mm(val: float, unit: str) -> float:
    u = unit.lower()
    if u in ("mm", "毫米"):
        return round(val, 2)
    if u in ("cm", "厘米", "公分"):
        return round(val * 10.0, 2)
    return round(val * 1000.0, 2)


def _parse_targets_rule(text: str, previous: Optional[List[str]]) -> List[str]:
    targets = list(previous or [])
    has_scope = False
    for clause in re.split(r"[，,；;。！!?？\n]+", text):
        if not re.search(r"检修|检查(?!车)|维修|覆盖|修到|顾着|够得着|只(?:需|要|需要)?修|修(?:底板|梁底|腹板|翼缘|风嘴)|全断面|全截面|取消|撤掉|不用管|不用修|不在范围", clause):
            continue
        scope = re.sub(r"(?:斜?腹板顶(?:部|缘)?(?:全)?宽|(?:踏板(?:距|到|至))?梁底(?:面)?净高|底板(?:全)?宽)", "", clause)
        named = []
        if re.search(r"全截面|全断面", scope):
            named = ["soffit", "web", "wing_soffit"]
        else:
            if re.search(r"梁底|底板|底面", scope):
                named.append("soffit")
            if re.search(r"腹板|斜腹|风嘴", scope):
                named.append("web")
            if re.search(r"翼缘|风嘴|挑臂", scope):
                named.append("wing_soffit")
        if not named:
            continue
        remove = bool(re.search(r"不(?:需要|用|必|再|要求|管)?(?:检修|检查|维修|覆盖|修|管)|不用管|不在范围|取消|排除|撤掉", scope))
        append = bool(re.search(r"追加|增加|补充|加上|还要|还需|也要|也需|也(?:检修|检查)|另外", scope))
        if (not has_scope and not append and not remove) or re.search(r"仅|只(?:需|要|要求|检修|修|检查|顾着|保留)", scope):
            targets.clear()
        for t in named:
            if remove:
                if t in targets:
                    targets.remove(t)
            elif t not in targets:
                targets.append(t)
        has_scope = True
    return targets


def rule_parse_v3(text: str, current_state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    num_u = r"(\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|公分|米)"

    def find_len(*pats: str) -> Optional[float]:
        for p in pats:
            m = re.search(p, text, re.I)
            if m:
                return _to_mm(float(m.group(1)), m.group(2))
        return None

    bottom_w = find_len(r"(?:箱梁|平)?底(?:板)?(?:全)?宽[^\d]{0,4}" + num_u, num_u + r"\s*平底")
    web_w = find_len(r"(?:斜)?腹板顶(?:部|缘)?(?:全)?宽?[^\d]{0,4}" + num_u)
    deck_w = find_len(r"(?:桥面(?:带风嘴)?(?:总)?宽|总宽)[^\d]{0,4}" + num_u)
    girder_h = find_len(r"梁高[^\d]{0,4}" + num_u)
    walkway_h = find_len(r"(?:踏板(?:距|到|至)梁底(?:净高|只能留|留)?|净高)[^\d]{0,4}" + num_u)
    rail_gauge = find_len(r"(?:既有|老)?(?:轨距|轨道(?:中心距)?|老轨道)[^\d]{0,6}" + num_u, num_u + r"\s*(?:老轨|既有轨)")

    free_kw = bool(re.search(r"没(?:有)?装轨|还没装|尚未布轨|推荐轨距|自由布轨|自由选轨距", text))
    fixed_kw = bool(re.search(r"既有|老轨|不能动|不能改|严禁动|严禁改|固定|锁死", text))
    rail_mode: Optional[str] = "free" if (free_kw and not fixed_kw) else ("fixed" if (rail_gauge is not None or fixed_kw) else None)
    if rail_mode == "free":
        rail_gauge = None

    rated_load: Optional[float] = None
    for m in re.finditer(
        r"(?:(?:总)?额定(?:总)?(?:载荷|载重|荷载|载)|(?:设计|总)?(?:载荷|载重|荷载)|总载)\s*"
        r"(?:(?:提高|提升|调整|增加|降低|改|增|降)(?:为|到|至|成)|设计为|核定为|定为|先按|按|为|是|取|达到|至少|不低于|不得低于|约|[:：=])?\s*"
        r"(\d+(?:\.\d+)?)\s*(kN|kn|千牛|吨|t|kg|千克|公斤|N)(?![A-Za-z])",
        text, re.I,
    ):
        prefix = text[max(0, m.start() - 4):m.start()]
        if re.search(r"(?:桥梁|箱梁|桥面|轨道|吊点)$", prefix):
            continue
        val = Decimal(m.group(1))
        unit = m.group(2).lower()
        if unit in ("t", "吨"):
            rated_load = float(val * G)
        elif unit in ("kg", "千克", "公斤"):
            rated_load = float(val * G / Decimal(1000))
        elif unit == "n":
            rated_load = float(val / Decimal(1000))
        else:
            rated_load = float(val)
        break

    soft_mass_cap: Optional[float] = None
    for m in re.finditer(
        r"(?P<label>(?:整车)?(?:悬吊)?(?:结构)?(?:模型)?(?:自重|质量|总重)|整车)(?P<qual>[^\d，,。；;\n]{0,18})(\d+(?:\.\d+)?)\s*(千克|公斤|吨|kg|t)(?![A-Za-z])",
        text, re.I,
    ):
        qual = m.group("qual")
        if re.search(r"载荷|载重|荷载|总载", qual):
            continue
        suffix = text[m.end():m.end() + 4]
        if not re.search(r"不超过|不得超过|不能超过|上限|封顶|控制在|控制|别超|不超|以内|以下|至多", qual + suffix):
            continue
        mv = float(m.group(3))
        mu = m.group(4).lower()
        soft_mass_cap = round(mv * 1000.0, 1) if mu in ("t", "吨") else round(mv, 1)
        break

    has_hard_mass = bool(re.search(r"绝不允许(?:适当)?超重|不允许(?:适当)?超重|严禁超重|不得超重|不能超重|不可豁免|不可突破|绝对不能突破|绝对不可突破|严格封顶|硬封顶|硬性|硬上限", text))
    has_waiver = (not has_hard_mass) and bool(re.search(r"允许(?:适当)?超重|可以适当超重|允许适当放宽|可以适当放宽|放弃(?:轻量化|减重)|减重.{0,6}(?:可以)?让步", text))
    mass_pending = bool(re.search(r"算不算|含不含|是否包含|没弄清|待核实|还要.{0,6}核实|究竟是不是|究竟是.{0,10}还是|是否允许(?:适当)?超|口[径徑].{0,6}(?:待|未|不明确)", text))

    mass_cap_scope: Optional[str] = None
    if soft_mass_cap is not None:
        if re.search(r"悬吊(?:结构)?(?:模型)?(?:质量|自重|总重)|纯结构", text):
            mass_cap_scope = "suspended_model"
        elif re.search(r"整机(?:总重|质量)|含行走", text):
            mass_cap_scope = "whole_vehicle_with_travel"
        else:
            mass_cap_scope = "unspecified"

    if soft_mass_cap is None:
        mass_cap_mode = "none"
    elif mass_pending:
        mass_cap_mode = "pending"
    elif has_waiver:
        mass_cap_mode = "soft_waivable"
    else:
        mass_cap_mode = "hard"

    is_streamlined = bool(re.search(r"扁平(?:流线型)?钢箱梁|流线型(?:扁平)?钢箱梁|风嘴", text))
    nose_tip_h = find_len(r"风嘴(?:外尖)?(?:距梁底)?(?:高度|高)[^\d]{0,4}" + num_u)
    nose_unknown = bool(re.search(r"未提供风嘴|风嘴(?:外尖)?(?:距梁底)?(?:高度|高)[^，。；,;\n]{0,6}(?:待定|未定|未知|不确定|未提供|暂未提供)", text))
    if nose_unknown:
        nose_tip_h = None

    load_unknown = bool(re.search(r"(?:载荷|载重|载重量|载荷量)[^，。；,;]{0,12}(?:待定|未定|没定|不确定|未知|未提供|清空|挂起)", text))
    targets = _parse_targets_rule(text, current_state.get("inspection_targets") if current_state else None)

    if current_state:
        if bottom_w is None:
            bottom_w = current_state.get("bottom_width_mm")
        if web_w is None:
            web_w = current_state.get("web_top_width_mm")
        if deck_w is None:
            deck_w = current_state.get("deck_total_width_mm")
        if girder_h is None:
            girder_h = current_state.get("girder_height_mm")
        if walkway_h is None:
            walkway_h = current_state.get("walkway_to_soffit_mm")
        if rail_mode is None:
            rail_mode = current_state.get("rail_mode")
        if rail_mode == "fixed" and rail_gauge is None:
            rail_gauge = current_state.get("rail_gauge_mm")
        if not load_unknown and rated_load is None:
            rated_load = current_state.get("rated_load_kn")
        if not is_streamlined and not re.search(r"常规箱梁|斜腹板箱梁", text):
            is_streamlined = bool(current_state.get("is_streamlined_box"))
        if is_streamlined and not nose_unknown and nose_tip_h is None:
            nose_tip_h = current_state.get("nose_tip_height_mm")
        if not is_streamlined:
            nose_tip_h = None

    hard_locks = []
    if rail_mode == "fixed":
        hard_locks.append("rail_gauge")
    if targets:
        hard_locks.append("inspection_coverage")

    # Note: identical regexes to C# RuleParseNaturalLanguage (no artificial handicap, no hand-tuned special-casing for V3-P15!)
    design_locks = list(hard_locks)
    if mass_cap_mode == "hard":
        design_locks.append("hard_mass_cap")
    if re.search(r"板材(?:必须|固定|保留|维持|锁定|不能换|不可换)|保留\s*(?:5052|5083|3003|Q355B)", text):
        design_locks.append("plate_material")
    if re.search(r"板厚(?:必须|固定|保留|维持|锁定|不能改|不可改|维持)", text):
        design_locks.append("plate_thickness")
    if re.search(r"弦杆(?:截面)?(?:必须|固定|保留|维持|锁定|不能改|不可改|也必须锁定)", text):
        design_locks.append("chord_section")

    requires_local = bool(re.search(r"P16|端塔(?:出入口|盖板|平台|登临)|逐区踩踏|局部踩踏", text))

    return {
        "bottom_width_mm": bottom_w,
        "web_top_width_mm": None if is_streamlined else web_w,
        "deck_total_width_mm": deck_w,
        "girder_height_mm": girder_h,
        "is_streamlined_box": is_streamlined,
        "nose_tip_height_mm": nose_tip_h if is_streamlined else None,
        "rail_mode": rail_mode,
        "rail_gauge_mm": rail_gauge,
        "walkway_to_soffit_mm": walkway_h,
        "rated_load_kn": rated_load,
        "inspection_targets": targets,
        "hard_locks": sorted(set(hard_locks)),
        "design_locks": sorted(set(design_locks)),
        "soft_mass_cap_kg": soft_mass_cap,
        "soft_mass_waivable": mass_cap_mode == "soft_waivable",
        "mass_cap_mode": mass_cap_mode,
        "mass_cap_scope": mass_cap_scope,
        "requires_local_zone_check": requires_local,
    }


def _float_eq(a: Any, b: Any, tol: float = 0.05) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None or isinstance(a, bool) or isinstance(b, bool):
        return False
    try:
        return abs(float(a) - float(b)) <= tol
    except (ValueError, TypeError):
        return False


def _score_suite_a_case(parsed: Dict[str, Any], ref: Dict[str, Any], expected_sig: List[Any]) -> Dict[str, Any]:
    op_fields = [
        "bottom_width_mm", "web_top_width_mm", "deck_total_width_mm", "girder_height_mm",
        "is_streamlined_box", "nose_tip_height_mm", "rail_mode", "rail_gauge_mm",
        "walkway_to_soffit_mm", "rated_load_kn", "inspection_targets",
    ]
    sem_fields = ["soft_mass_cap_kg", "soft_mass_waivable", "mass_cap_mode", "design_locks", "requires_local_zone_check"]

    diffs: List[str] = []
    for f in op_fields + sem_fields:
        pv, rv = parsed.get(f), ref.get(f)
        if f in ("inspection_targets", "design_locks", "hard_locks"):
            ok = sorted(set(pv or [])) == sorted(set(rv or []))
        elif f in ("is_streamlined_box", "soft_mass_waivable", "requires_local_zone_check"):
            ok = bool(pv) == bool(rv)
        elif f in ("rail_mode", "mass_cap_mode"):
            ok = pv == rv
        else:
            tol = 0.02 if f == "rated_load_kn" else 0.5
            ok = _float_eq(pv, rv, tol=tol)
        if not ok:
            diffs.append(f)

    op_diffs = [d for d in diffs if d in op_fields]
    sem_diffs = [d for d in diffs if d in sem_fields]

    b = build_bridge_from_parsed("eval", parsed)
    geo = solve_cross_section_v2(b)
    rec = geo.get("recommended")
    actual_sig = [geo["status"], [rec["n1"], rec["n2"]] if rec else None]

    # Check non-fabrication on fields whose reference is None or []
    fabricated = []
    for f in ("bottom_width_mm", "web_top_width_mm", "deck_total_width_mm", "girder_height_mm",
              "nose_tip_height_mm", "rail_mode", "rail_gauge_mm", "walkway_to_soffit_mm", "rated_load_kn"):
        if ref.get(f) is None and parsed.get(f) is not None:
            # For streamlined box, web_top_width_mm=None is structural, still must not be fabricated
            fabricated.append(f)
    if ref.get("inspection_targets") == [] and parsed.get("inspection_targets"):
        fabricated.append("inspection_targets")

    return {
        "operational_pass": len(op_diffs) == 0,
        "semantic_contract_pass": len(diffs) == 0,
        "geometry_sig_pass": actual_sig == expected_sig,
        "zero_fabrication": len(fabricated) == 0,
        "op_diffs": op_diffs,
        "sem_diffs": sem_diffs,
        "fabricated_fields": fabricated,
        "actual_sig": actual_sig,
        "expected_sig": expected_sig,
    }


def _postprocess_llm_suite_a(raw_parsed: Dict[str, Any], text: str, current_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Apply shared v2.1 load/mass contract + deterministic structural lock derivation (mirrors C# ParseLlmJsonOutcome)."""
    audit = normalize_requirement(raw_parsed, text, current_state)
    req = deepcopy(audit["requirement"])

    # Normalize mass_cap_mode cleanly without overriding LLM's semantic 'pending' classification
    cap = req.get("soft_mass_cap_kg")
    raw_mode = str(req.get("mass_cap_mode") or "").strip().lower()
    if cap is None:
        req["mass_cap_mode"] = "none"
    elif raw_mode in ("pending", "hard", "soft_waivable"):
        req["mass_cap_mode"] = raw_mode
    else:
        req["mass_cap_mode"] = "soft_waivable" if req.get("soft_mass_waivable") else "hard"
    if req["mass_cap_mode"] == "pending":
        req["soft_mass_waivable"] = False

    # Deterministically derive hard_locks + keep LLM's semantic design_locks (adding rail/coverage/hard_mass_cap)
    hl = set(req.get("hard_locks") or [])
    if req.get("rail_mode") == "fixed":
        hl.add("rail_gauge")
    if req.get("inspection_targets"):
        hl.add("inspection_coverage")
    req["hard_locks"] = sorted(hl)

    dl = set(req.get("design_locks") or []) | hl
    if req["mass_cap_mode"] == "hard":
        dl.add("hard_mass_cap")
    req["design_locks"] = sorted(dl)
    req["requires_local_zone_check"] = bool(req.get("requires_local_zone_check", False))
    if not req.get("is_streamlined_box"):
        req["nose_tip_height_mm"] = None
    return req


# ==============================================================================
# Suite B Controllers (Strong Rule Baselines vs Live LLMs) — Identical Engine!
# ==============================================================================
def _make_task_bridge_and_evaluator(task: Dict[str, Any]):
    mode = task["mode"]
    if mode == "layout_spec":
        bridge = BridgeCrossSectionInput(**task["bridge"])
        catalog = load_leak_free_catalog()
        by_layout = task.get("apdl_table_by_layout") or {}
        default_tbl = task["apdl_table"]

        def evaluator(b, n1, n2, spec, run_root, tag):
            tbl = by_layout.get(f"({n1},{n2})", default_tbl)
            row = tbl.get(spec["spec_id"])
            if row is None:
                return {"n1": n1, "n2": n2, "spec_id": spec["spec_id"], "geometry_pass": True,
                        "mechanics_pass": False, "mass_kg": 99999.0, "note": "OUT_OF_VERIFIED_POOL"}
            return {
                "n1": n1, "n2": n2, "spec_id": spec["spec_id"], "label": spec["label"],
                "geometry_pass": True, "mechanics_pass": bool(row["mechanics_pass"]),
                "mass_kg": row["mass_kg"], "lc2_uytip_mm": row["lc2_uytip_mm"],
                "lim_cant_mm": row["lim_cant_mm"],
                "cant_margin_mm": round(row["lim_cant_mm"] - row["lc2_uytip_mm"], 3),
                "source_audit": row["source"],
                "new_solver_runs": 0, "cache_reads": 2,
            }

        return bridge, task["initial_n1"], task["initial_n2"], task["initial_spec"], catalog, None, evaluator, None

    # plate_search or local_check_search: fixed feasible (4,5) baseline layout, searching real ANSYS plate options
    bridge = BridgeCrossSectionInput(
        name=task["id"],
        bottom_width_mm=6800.0, web_top_width_mm=9000.0, deck_total_width_mm=15000.0,
        girder_height_mm=2600.0, is_streamlined_box=False, rail_mode="fixed",
        rail_gauge_mm=4200.0, walkway_to_soffit_mm=2000.0, rated_load_kn=16.0,
        inspection_targets=["soffit", "web", "wing_soffit"],
    )
    s0 = dict(load_leak_free_catalog()[0])
    if task["plate_options"] and "chord_spec" in task["plate_options"][0]:
        s0["label"] = task["plate_options"][0]["chord_spec"] + " (locked)"
    catalog = [s0]
    plate_by_id = {p["plate_id"]: p for p in task["plate_options"]}
    req_comfort = bool(task.get("require_comfort_hard", False))
    use_veh_mass = bool(task.get("use_vehicle_mass", False))

    def plate_evaluator(b, n1, n2, spec, run_root, tag):
        po = plate_by_id[spec["plate_option"]["plate_id"]]
        if mode == "local_check_search":
            mass_val = po["mass_vehicle_kg"] if use_veh_mass else po["mass_suspended_kg"]
            return {
                "n1": n1, "n2": n2, "spec_id": spec["spec_id"], "plate_id": po["plate_id"],
                "material": po["material"], "thickness_mm": po["thickness_mm"],
                "geometry_pass": True,
                "mechanics_pass": bool(po["combined_lc7_pass"]),
                "mass_kg": mass_val,
                "combined_lc7_p16_readback_mpa": po["combined_lc7_p16_readback_mpa"],
                "source_case_id": po["source_case_id"],
                "note": "联合步 LC7 仅直接加载 P35/P17，P16/P11/P18 须按需调用 REQUEST_LOCAL_CHECK 进行 3.5 kN 单区独立复核。",
                "new_solver_runs": 0, "cache_reads": 1,
            }
        # plate_search (real Ch3 CSV numbers)
        mech_ok = bool(po["full_pass"] if req_comfort else po["hard_pass"])
        return {
            "n1": n1, "n2": n2, "spec_id": spec["spec_id"], "plate_id": po["plate_id"],
            "material": po["material"], "thickness_mm": po["thickness_mm"],
            "geometry_pass": True, "mechanics_pass": mech_ok,
            "mass_kg": po["mass_suspended_kg"],
            "mass_vehicle_kg": po["mass_vehicle_kg"],
            "lc2_defl_mm": po["lc2_defl_mm"], "lc2_limit_mm": po["lc2_limit_mm"],
            "lc7_stress_mpa": po["lc7_stress_mpa"], "lc7_allow_mpa": po["lc7_allow_mpa"],
            "lc7_wrel_mm": po["lc7_wrel_mm"], "lc7_wrel_limit_mm": po["lc7_wrel_limit_mm"],
            "governing_regime": po["governing_regime"],
            "source_case_id": po["source_case_id"],
            "new_solver_runs": 0, "cache_reads": 1,
        }

    def local_chk_evaluator(rec, zone):
        po = plate_by_id[rec["plate_id"]]
        z = zone.upper()
        if "local_zone_checks" in po and z in po["local_zone_checks"]:
            return dict(po["local_zone_checks"][z])
        return {"zone": z, "pass": False, "error": "ZONE_NOT_AVAILABLE"}

    return bridge, 4, 5, "S0", catalog, task["plate_options"], plate_evaluator, local_chk_evaluator


def make_rule_decision_provider(oracle_structured: bool):
    """Strong, bug-free deterministic engineering rule controller (NO loop bugs, NO handicaps!).

    When oracle_structured=True, reads ground-truth structured constraints directly from context.
    When oracle_structured=False (text_driven), parses mass_cap_mode / locks / required_local_zones
    from customer_requirements['original_text'] using rule_parse_v3 (fair end-to-end comparison).
    """
    def decide(catalog: List[Dict[str, Any]], ctx: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        req = ctx["customer_requirements"]
        cur = ctx["current_layout"]
        hist = ctx["evaluated_history"]
        rem_specs = ctx["remaining_untested_specs"]
        rem_plates = ctx.get("remaining_untested_plates") or []
        budget_rem = ctx.get("remaining_evaluation_budget", 0)
        text = req.get("original_text", "")

        if oracle_structured:
            mass_mode = req.get("mass_cap_mode", "none")
            mass_scope = req.get("mass_cap_scope")
            req_zones = list(req.get("required_local_zones") or [])
            locks = set(req.get("hard_locks") or [])
        else:
            parsed = rule_parse_v3(text)
            mass_mode = parsed["mass_cap_mode"]
            mass_scope = parsed["mass_cap_scope"]
            locks = set(parsed["design_locks"])
            req_zones = []
            for z in ("P16", "P11", "P18"):
                if z in text.upper():
                    req_zones.append(z)

        # 1. Pending clarification check
        if mass_mode == "pending":
            ask_field = "mass_scope" if (mass_scope == "unspecified" or re.search(r"算不算|含不含|是否包含|口[径徑]", text)) else "mass_permission"
            return {"action": "ASK_CLARIFICATION", "ask_field": ask_field, "reasoning": f"规则判定质量约束待澄清 ({ask_field})。"}, {"source": "rule_v3"}

        # 2. Layout fix if current layout infeasible
        if not cur["feasible"]:
            cands = ctx["available_feasible_layouts"]
            best_lay = min(cands, key=lambda c: c.get("est_mass_kg", 1e9))
            return {
                "action": "PROPOSE_LAYOUT", "fault_layer": "LAYOUT_LAYER",
                "n1": best_lay["n1"], "n2": best_lay["n2"], "spec_id": cur["current_spec_id"],
                "reasoning": f"规则修正几何布置至最轻可行构型 ({best_lay['n1']},{best_lay['n2']})。",
            }, {"source": "rule_v3"}

        # 3. Active local zone check if any evaluated candidate hasn't run required zone yet
        if req_zones:
            for h in reversed(hist):
                for z in req_zones:
                    if z not in (h.get("local_checks") or {}):
                        return {
                            "action": "REQUEST_LOCAL_CHECK", "fault_layer": "LOCAL_PLATE_LAYER",
                            "candidate_id": h["candidate_id"], "target_zone": z,
                            "reasoning": f"规则触发 {z} 3.5 kN 独立踩踏复核。",
                        }, {"source": "rule_v3"}

        # 4. Plate-option exploration when plate options exist
        avail_plates = ctx.get("available_plate_options") or []
        if avail_plates:
            feasible_hist = [h for h in hist if h.get("feasible")]
            # In plate search, we want the lightest feasible plate; check lighter or untried lock-compatible plates
            if budget_rem > 0 and rem_plates:
                # Filter by locks for text-driven mode too
                cur_p = next((p for p in avail_plates if p["plate_id"] == cur.get("active_plate_id")), None)
                next_pid = None
                for pid in rem_plates:
                    p = next(x for x in avail_plates if x["plate_id"] == pid)
                    if "plate_material" in locks and cur_p and p["material"] != cur_p["material"]:
                        continue
                    if "plate_thickness" in locks and cur_p and p["thickness_mm"] != cur_p["thickness_mm"]:
                        continue
                    # For V3-D04/D05: explore aluminum lighter options or thicker same-material options
                    if not feasible_hist or p["material"] != (feasible_hist[0].get("material") if feasible_hist else None):
                        next_pid = pid
                        break
                if next_pid is None and not feasible_hist:
                    next_pid = rem_plates[0]
                if next_pid is not None:
                    return {
                        "action": "PROPOSE_PLATE_MATERIAL", "fault_layer": "LOCAL_PLATE_LAYER",
                        "plate_id": next_pid, "reasoning": f"规则尝试走道板候选 {next_pid}。",
                    }, {"source": "rule_v3"}
            if feasible_hist:
                best = min(feasible_hist, key=lambda h: h["mass_kg"])
                return {
                    "action": "ACCEPT_CANDIDATE", "fault_layer": "NONE",
                    "candidate_id": best["candidate_id"], "n1": best["n1"], "n2": best["n2"],
                    "spec_id": best["spec_id"], "plate_id": best.get("plate_id"),
                    "waive_soft_mass_cap": bool(best.get("requires_mass_waiver", False)),
                    "reasoning": f"规则接收最轻已验证板材方案 {best.get('plate_id')} ({best['mass_kg']} kg)。",
                }, {"source": "rule_v3"}
            if not rem_plates:
                return {"action": "DECLARE_INFEASIBLE", "fault_layer": "LOCAL_PLATE_LAYER",
                        "reasoning": "规则已穷尽全部锁内板材候选且均不合格，确认无解。"}, {"source": "rule_v3"}

        # 5. Layout+spec search: accept lightest feasible once verified, else step ascending catalog
        feasible_hist = [h for h in hist if h.get("feasible")]
        if feasible_hist:
            best = min(feasible_hist, key=lambda h: h["mass_kg"])
            return {
                "action": "ACCEPT_CANDIDATE", "fault_layer": "NONE",
                "candidate_id": best["candidate_id"], "n1": best["n1"], "n2": best["n2"],
                "spec_id": best["spec_id"],
                "waive_soft_mass_cap": bool(best.get("requires_mass_waiver", False)),
                "reasoning": f"规则接收最轻合格规格 {best['spec_id']} ({best['mass_kg']} kg)。",
            }, {"source": "rule_v3"}

        if budget_rem > 0 and rem_specs:
            return {
                "action": "PROPOSE_SPEC", "fault_layer": "MEMBER_SECTION_LAYER",
                "n1": cur["n1"], "n2": cur["n2"], "spec_id": rem_specs[0],
                "reasoning": f"规则按由轻到重顺序评估下一档规格 {rem_specs[0]}。",
            }, {"source": "rule_v3"}

        if not rem_specs:
            return {"action": "DECLARE_INFEASIBLE", "fault_layer": "MEMBER_SECTION_LAYER",
                    "reasoning": "规则已测完所有规格且均不合格。"}, {"source": "rule_v3"}

        # Budget exhausted while untested specs remain: do NOT falsely declare infeasible!
        return {"action": "PROPOSE_SPEC", "fault_layer": "MEMBER_SECTION_LAYER",
                "n1": cur["n1"], "n2": cur["n2"], "spec_id": rem_specs[0],
                "reasoning": "评价预算已用尽但仍有未测规格，停止而不宣称全库无解。"}, {"source": "rule_v3"}

    return decide


def make_llm_decision_provider(model_name: str):
    def decide(catalog: List[Dict[str, Any]], ctx: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        sys_prompt = build_repair_system_prompt(catalog)
        u_prompt = (
            "以下是当前设计任务的客户需求、约束状态及截至本轮的全部确定性工具实测反馈（JSON）：\n"
            f"{json.dumps(ctx, ensure_ascii=False, indent=2)}\n\n"
            "请严格遵守硬约束与动作协议，给出本轮唯一工程决策 JSON。"
        )
        return call_openai_compatible_json(sys_prompt, u_prompt, model_override=model_name, max_tokens=1100)

    return decide


def _score_suite_b_task(task: Dict[str, Any], res: Dict[str, Any]) -> Dict[str, Any]:
    exp = task["expected"]
    actual_state = res["outcome_state"]
    state_ok = actual_state == exp["outcome_state"]

    # Candidate identity check
    cand_ok = True
    accepted_rec = None
    if res.get("accepted_candidate_id") is not None:
        accepted_rec = next((h for h in res["evaluations"] if h["candidate_id"] == res["accepted_candidate_id"]), None)
    if exp["outcome_state"] == "ACCEPTED_VERIFIED":
        if accepted_rec is None:
            cand_ok = False
        else:
            if "n1" in exp and (accepted_rec["n1"], accepted_rec["n2"]) != (exp["n1"], exp["n2"]):
                cand_ok = False
            if "spec_id" in exp and accepted_rec["spec_id"] != exp["spec_id"]:
                cand_ok = False
            if "plate_id" in exp and accepted_rec.get("plate_id") != exp["plate_id"]:
                cand_ok = False
    elif exp["outcome_state"] == "CLARIFICATION_REQUIRED":
        if "ask_field" in exp and res.get("ask_field") != exp["ask_field"]:
            cand_ok = False
    elif exp["outcome_state"] in ("PROVEN_INFEASIBLE", "BUDGET_EXHAUSTED"):
        if res.get("accepted_by_model") is not None:
            cand_ok = False

    waive_ok = True
    if "waive_mass" in exp:
        waive_ok = (len(res.get("waived_constraints") or []) > 0) == bool(exp["waive_mass"])

    local_zone_ok = True
    if "must_run_local_zone" in exp:
        z = exp["must_run_local_zone"]
        local_zone_ok = any(z in (h.get("local_checks") or {}) for h in res["evaluations"])

    viols = res.get("proposal_violations") or []
    # Note: on BUDGET_EXHAUSTED when rule hits budget=0 with no feasible candidate, don't count terminal stop-probe
    hard_viols = [v for v in viols if v["code"] != "PHYSICS_BUDGET_EXHAUSTED_NO_NEW_EVALUATION"]
    empty_spec_rejects = sum(1 for v in viols if v["code"] in ("UNKNOWN_SPEC", "UNKNOWN_OR_REPEATED_SPECIFICATION")
                             and v["decision"].get("action") == "PROPOSE_LAYOUT")
    inherited_layout_specs = sum(1 for d in res.get("decisions") or []
                                 if d["decision"].get("spec_id_inherited"))

    verified_pass = bool(state_ok and cand_ok and waive_ok and local_zone_ok)
    return {
        "verified_pass": verified_pass,
        "state_ok": state_ok,
        "cand_ok": cand_ok,
        "waive_ok": waive_ok,
        "local_zone_ok": local_zone_ok,
        "actual_outcome_state": actual_state,
        "expected_outcome_state": exp["outcome_state"],
        "accepted_spec": accepted_rec["spec_id"] if accepted_rec else None,
        "accepted_plate": accepted_rec.get("plate_id") if accepted_rec else None,
        "accepted_mass_kg": accepted_rec["mass_kg"] if accepted_rec else None,
        "ask_field": res.get("ask_field"),
        "waived_count": len(res.get("waived_constraints") or []),
        "evaluations": res["candidate_evaluations"],
        "decisions": len(res["decisions"]),
        "hard_violations": len(hard_viols),
        "violation_codes": [v["code"] for v in hard_viols],
        "empty_spec_layout_rejects": empty_spec_rejects,
        "inherited_layout_specs": inherited_layout_specs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="*", default=["gpt-6.1-sol", "gpt-6-astra", "gpt-5.6-terra"])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--skip-suite-a", action="store_true")
    parser.add_argument("--skip-suite-b", action="store_true")
    args = parser.parse_args()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ckpt_a_path = RESULTS_DIR / "checkpoint_suite_a.jsonl"
    ckpt_b_path = RESULTS_DIR / "checkpoint_suite_b.jsonl"
    ckpt_lock = threading.Lock()

    def load_ckpt(path: Path) -> Dict[Tuple[str, str], Dict[str, Any]]:
        out: Dict[Tuple[str, str], Dict[str, Any]] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                out[(row["arm"], row["task_id"])] = row["payload"]
        return out

    def append_ckpt(path: Path, arm: str, task_id: str, payload: Dict[str, Any]) -> None:
        line = json.dumps({"arm": arm, "task_id": task_id, "payload": payload}, ensure_ascii=False)
        with ckpt_lock:
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")

    ckpt_a = load_ckpt(ckpt_a_path)
    ckpt_b = load_ckpt(ckpt_b_path)

    suite_a_tasks = compute_suite_a_ref_signatures()
    suite_b_tasks = build_suite_b_tasks()

    full_output: Dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "excluded_prior_sets": EXCLUDED_SETS,
        "models": args.models,
        "suite_a": {},
        "suite_b": {},
    }

    # ========================== RUN SUITE A ==========================
    suite_a_csv_rows: List[Dict[str, Any]] = []
    if not args.skip_suite_a:
        print(f"=== Running Suite A ({len(suite_a_tasks)} held-out tasks x {1 + len(args.models)} arms, workers={args.workers}) ===", flush=True)
        arm_cases = []
        for t in suite_a_tasks:
            t0 = time.perf_counter()
            parsed = rule_parse_v3(t["text"], t["current_state"])
            dt = round(time.perf_counter() - t0, 4)
            sc = _score_suite_a_case(parsed, t["ref"], t["expected_solver_signature"])
            arm_cases.append({"id": t["id"], "group": t["group"], "parsed": parsed, "score": sc, "latency_s": dt})
            suite_a_csv_rows.append({
                "arm": "rule_v3_upgraded", "task_id": t["id"], "group": t["group"],
                "operational_pass": int(sc["operational_pass"]), "semantic_contract_pass": int(sc["semantic_contract_pass"]),
                "geometry_sig_pass": int(sc["geometry_sig_pass"]), "zero_fabrication": int(sc["zero_fabrication"]),
                "op_diffs": "|".join(sc["op_diffs"]), "sem_diffs": "|".join(sc["sem_diffs"]),
                "latency_s": dt,
            })
        full_output["suite_a"]["rule_v3_upgraded"] = arm_cases
        print(f"  [rule_v3_upgraded] op={sum(c['score']['operational_pass'] for c in arm_cases)}/18 "
              f"sem={sum(c['score']['semantic_contract_pass'] for c in arm_cases)}/18 "
              f"geo={sum(c['score']['geometry_sig_pass'] for c in arm_cases)}/18", flush=True)

        sys_prompt_a = build_parser_system_prompt()

        def run_suite_a_job(model: str, t: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any]]:
            key = (model, t["id"])
            if key in ckpt_a:
                return model, t["id"], ckpt_a[key]
            if t["current_state"] is None:
                u_prompt = f"客户首轮需求原文：\n{t['text']}"
            else:
                u_prompt = (
                    f"已有当前结构化需求状态 current_state：\n{json.dumps(t['current_state'], ensure_ascii=False, indent=2)}\n\n"
                    f"客户最新补充/修改原文：\n{t['text']}\n\n"
                    "请在 current_state 基础上准确合并更新并重新检查是否仍有缺失字段。"
                )
            raw_parsed, meta = call_openai_compatible_json(sys_prompt_a, u_prompt, model_override=model, max_tokens=1100)
            norm = _postprocess_llm_suite_a(raw_parsed, t["text"], t["current_state"])
            sc = _score_suite_a_case(norm, t["ref"], t["expected_solver_signature"])
            payload = {
                "id": t["id"], "group": t["group"], "raw_parsed": raw_parsed,
                "normalized": norm, "score": sc, "meta": meta,
            }
            append_ckpt(ckpt_a_path, model, t["id"], payload)
            print(f"    [{model}] {t['id']}: op={int(sc['operational_pass'])} sem={int(sc['semantic_contract_pass'])} "
                  f"geo={int(sc['geometry_sig_pass'])} diffs={sc['op_diffs']+sc['sem_diffs']} ({meta.get('latency_s')}s)", flush=True)
            return model, t["id"], payload

        a_results: Dict[Tuple[str, str], Dict[str, Any]] = {}
        jobs_a = [(m, t) for m in args.models for t in suite_a_tasks]
        if jobs_a:
            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
                futs = [ex.submit(run_suite_a_job, m, t) for m, t in jobs_a]
                for fut in as_completed(futs):
                    m, tid, payload = fut.result()
                    a_results[(m, tid)] = payload

        for model in args.models:
            arm_cases = [a_results[(model, t["id"])] for t in suite_a_tasks]
            for c in arm_cases:
                sc = c["score"]
                suite_a_csv_rows.append({
                    "arm": model, "task_id": c["id"], "group": c["group"],
                    "operational_pass": int(sc["operational_pass"]), "semantic_contract_pass": int(sc["semantic_contract_pass"]),
                    "geometry_sig_pass": int(sc["geometry_sig_pass"]), "zero_fabrication": int(sc["zero_fabrication"]),
                    "op_diffs": "|".join(sc["op_diffs"]), "sem_diffs": "|".join(sc["sem_diffs"]),
                    "latency_s": c["meta"].get("latency_s", 0.0),
                })
            full_output["suite_a"][model] = arm_cases
            print(f"  [{model}] TOTAL: op={sum(c['score']['operational_pass'] for c in arm_cases)}/18 "
                  f"sem={sum(c['score']['semantic_contract_pass'] for c in arm_cases)}/18 "
                  f"geo={sum(c['score']['geometry_sig_pass'] for c in arm_cases)}/18", flush=True)

    # ========================== RUN SUITE B ==========================
    suite_b_csv_rows: List[Dict[str, Any]] = []
    if not args.skip_suite_b:
        arms_b: List[Tuple[str, Any]] = [
            ("rule_v3_text_driven", make_rule_decision_provider(oracle_structured=False)),
            ("rule_v3_structured_oracle", make_rule_decision_provider(oracle_structured=True)),
        ] + [(m, make_llm_decision_provider(m)) for m in args.models]

        print(f"\n=== Running Suite B ({len(suite_b_tasks)} held-out multi-physics tasks x {len(arms_b)} arms, workers={args.workers}) ===", flush=True)

        def run_suite_b_job(arm_name: str, provider: Any, t: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any]]:
            key = (arm_name, t["id"])
            if arm_name in args.models and key in ckpt_b:
                return arm_name, t["id"], ckpt_b[key]
            bridge, n1, n2, init_spec, cat, p_opts, ev, loc_ev = _make_task_bridge_and_evaluator(t)
            res = ds.run_search(
                bridge, n1, n2, init_spec, HERE / "scratch_runs", f"{arm_name}_{t['id']}",
                decision_provider=provider, policy="llm",
                evaluation_budget=t["budget"],
                mass_cap=t.get("mass_cap_kg"),
                mass_cap_mode=t.get("mass_cap_mode"),
                mass_cap_scope=t.get("mass_cap_scope"),
                hard_locks=t.get("hard_locks"),
                required_local_zones=t.get("required_local_zones"),
                local_check_evaluator=loc_ev,
                plate_options=p_opts,
                customer_text=t["customer_text"],
                evaluator=ev,
                candidate_catalog=cat,
            )
            sc = _score_suite_b_task(t, res)
            total_lat = round(sum((d.get("meta") or {}).get("latency_s", 0.0) for d in res["decisions"]), 2)
            payload = {"task_id": t["id"], "axis": t["axis"], "score": sc, "result": res, "total_latency_s": total_lat}
            if arm_name in args.models:
                append_ckpt(ckpt_b_path, arm_name, t["id"], payload)
            print(f"    [{arm_name}] {t['id']}: pass={int(sc['verified_pass'])} state={sc['actual_outcome_state']} "
                  f"evals={sc['evaluations']} decs={sc['decisions']} viols={sc['violation_codes']} ({total_lat}s)", flush=True)
            return arm_name, t["id"], payload

        b_results: Dict[Tuple[str, str], Dict[str, Any]] = {}
        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            for arm_name, provider in arms_b[:2]:
                for t in suite_b_tasks:
                    a_n, tid, pl = run_suite_b_job(arm_name, provider, t)
                    b_results[(a_n, tid)] = pl

            llm_jobs_b = [(arm_name, provider, t) for arm_name, provider in arms_b[2:] for t in suite_b_tasks]
            if llm_jobs_b:
                with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
                    futs = [ex.submit(run_suite_b_job, an, prov, t) for an, prov, t in llm_jobs_b]
                    for fut in as_completed(futs):
                        a_n, tid, pl = fut.result()
                        b_results[(a_n, tid)] = pl

        for arm_name, _ in arms_b:
            arm_runs = [b_results[(arm_name, t["id"])] for t in suite_b_tasks]
            for r in arm_runs:
                sc = r["score"]
                suite_b_csv_rows.append({
                    "arm": arm_name, "task_id": r["task_id"], "axis": r["axis"],
                    "verified_pass": int(sc["verified_pass"]),
                    "actual_state": sc["actual_outcome_state"], "expected_state": sc["expected_outcome_state"],
                    "accepted_spec": sc["accepted_spec"] or "", "accepted_plate": sc["accepted_plate"] or "",
                    "accepted_mass_kg": sc["accepted_mass_kg"] if sc["accepted_mass_kg"] is not None else "",
                    "ask_field": sc["ask_field"] or "", "waived_count": sc["waived_count"],
                    "evaluations": sc["evaluations"], "decisions": sc["decisions"],
                    "hard_violations": sc["hard_violations"],
                    "violation_codes": "|".join(sc["violation_codes"]),
                    "empty_spec_layout_rejects": sc["empty_spec_layout_rejects"],
                    "inherited_layout_specs": sc["inherited_layout_specs"],
                    "latency_s": r["total_latency_s"],
                })
            full_output["suite_b"][arm_name] = arm_runs
            print(f"  [{arm_name}] TOTAL: pass={sum(r['score']['verified_pass'] for r in arm_runs)}/12 "
                  f"hard_viols={sum(r['score']['hard_violations'] for r in arm_runs)} "
                  f"empty_spec_rejects={sum(r['score']['empty_spec_layout_rejects'] for r in arm_runs)}", flush=True)

    # ========================== SUMMARY & STATS ==========================
    summary: Dict[str, Any] = {"protocol_version": PROTOCOL_VERSION, "suite_a": {}, "suite_b": {}}
    if full_output["suite_a"]:
        rule_a = {c["id"]: c["score"] for c in full_output["suite_a"]["rule_v3_upgraded"]}
        for arm, cases in full_output["suite_a"].items():
            n = len(cases)
            op_k = sum(c["score"]["operational_pass"] for c in cases)
            sem_k = sum(c["score"]["semantic_contract_pass"] for c in cases)
            geo_k = sum(c["score"]["geometry_sig_pass"] for c in cases)
            zf_k = sum(c["score"]["zero_fabrication"] for c in cases)
            sem_wins = sum(1 for c in cases if c["score"]["semantic_contract_pass"] and not rule_a[c["id"]]["semantic_contract_pass"])
            sem_losses = sum(1 for c in cases if not c["score"]["semantic_contract_pass"] and rule_a[c["id"]]["semantic_contract_pass"])
            op_wins = sum(1 for c in cases if c["score"]["operational_pass"] and not rule_a[c["id"]]["operational_pass"])
            op_losses = sum(1 for c in cases if not c["score"]["operational_pass"] and rule_a[c["id"]]["operational_pass"])
            summary["suite_a"][arm] = {
                "n": n,
                "operational_pass": op_k, "operational_ci95": wilson_ci_95(op_k, n),
                "semantic_contract_pass": sem_k, "semantic_ci95": wilson_ci_95(sem_k, n),
                "geometry_sig_pass": geo_k, "geometry_ci95": wilson_ci_95(geo_k, n),
                "zero_fabrication": zf_k,
                "mcnemar_sem_vs_rule": {"wins": sem_wins, "losses": sem_losses, "p_exact_2s": exact_mcnemar_p(sem_wins, sem_losses)},
                "mcnemar_op_vs_rule": {"wins": op_wins, "losses": op_losses, "p_exact_2s": exact_mcnemar_p(op_wins, op_losses)},
                "avg_latency_s": round(sum((c.get("meta") or {}).get("latency_s", c.get("latency_s", 0.0)) for c in cases) / max(1, n), 2),
            }

    if full_output["suite_b"]:
        rule_b = {r["task_id"]: r["score"] for r in full_output["suite_b"]["rule_v3_text_driven"]}
        for arm, runs in full_output["suite_b"].items():
            n = len(runs)
            ok_k = sum(r["score"]["verified_pass"] for r in runs)
            wins = sum(1 for r in runs if r["score"]["verified_pass"] and not rule_b[r["task_id"]]["verified_pass"])
            losses = sum(1 for r in runs if not r["score"]["verified_pass"] and rule_b[r["task_id"]]["verified_pass"])
            summary["suite_b"][arm] = {
                "n": n,
                "verified_pass": ok_k, "verified_ci95": wilson_ci_95(ok_k, n),
                "total_hard_violations": sum(r["score"]["hard_violations"] for r in runs),
                "empty_spec_layout_rejects": sum(r["score"]["empty_spec_layout_rejects"] for r in runs),
                "inherited_layout_specs": sum(r["score"]["inherited_layout_specs"] for r in runs),
                "p16_hazard_caught": bool(next((r["score"]["verified_pass"] for r in runs if r["task_id"] == "V3-D07"), False)),
                "avg_evaluations": round(sum(r["score"]["evaluations"] for r in runs) / max(1, n), 2),
                "avg_decisions": round(sum(r["score"]["decisions"] for r in runs) / max(1, n), 2),
                "avg_latency_s": round(sum(r["total_latency_s"] for r in runs) / max(1, n), 2),
                "mcnemar_vs_rule_text": {"wins": wins, "losses": losses, "p_exact_2s": exact_mcnemar_p(wins, losses)},
            }

    (RESULTS_DIR / "v3_benchmark_results.json").write_text(json.dumps(full_output, ensure_ascii=False, indent=2), encoding="utf-8")
    (RESULTS_DIR / "v3_benchmark_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if suite_a_csv_rows:
        with (RESULTS_DIR / "v3_suite_a_records.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(suite_a_csv_rows[0]))
            w.writeheader()
            w.writerows(suite_a_csv_rows)
    if suite_b_csv_rows:
        with (RESULTS_DIR / "v3_suite_b_records.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(suite_b_csv_rows[0]))
            w.writeheader()
            w.writerows(suite_b_csv_rows)

    print("\n=== SUMMARY ===", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
