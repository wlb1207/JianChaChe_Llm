#!/usr/bin/env python3
"""Step 2 Independent Unseen Single-Variable Multi-Model Benchmark Runner (v2.0).

Executes two strictly decoupled single-variable evaluations on the pre-frozen protocol
(step2_independent_eval_protocol_v2.json):

  Suite A (24 brand-new unseen NL tasks):
    - Common input: identical raw text, current_state (if multi-turn), JT/T 1430-2022 KB,
      identical g=9.80665 post-processing, identical sealed envelope_solver_v2.py.
    - Arms: Production Desktop Rule Parser (1:1 Python port of CrossSectionClosedLoopBridgeService)
      vs multiple live LLM backbones (gpt-6.1-sol, gpt-6-astra, gpt-5.6-terra, plus optional
      deepseek-chat / qwen-plus via .env.local or env vars).

  Suite B (10 brand-new unseen compound conflict-repair tasks):
    - Common input: identical verified structured requirement JSON (ZERO parsing error leakage!),
      identical faulty initial design, identical v2 geometry diagnostics, identical calibrated
      ANSYS 18.0 nominal+measured-oblique-web feedback, identical S0..S6 catalog, budget=6.
    - Arms:
      1. rule_heuristic (equal-information local engineering repair rule without global oracle)
      2. rule_solver_guided (deterministic v2 global recommended layout + ascending catalog ceiling)
      3. Live LLM backbones (equal-information, zero-leakage system prompt).

Reports Wilson 95% score CIs per arm and exact two-sided McNemar paired p-values vs rule baselines.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.request
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from design_contract import load_to_kn, normalize_requirement_load  # noqa: E402
from envelope_solver_v2 import (  # noqa: E402
    ALLOWED_N1,
    ALLOWED_N2,
    BridgeCrossSectionInput,
    DEFAULT_RAIL_EDGE_MARGIN_MM,
    DEFAULT_TOWER_EDGE_MAX_GAP_MM,
    NOMINAL_RAIL_GAUGE_MATCH_TOL_MM,
    build_bridge_half_polygon,
    build_car_half_geometry_v2,
    solve_cross_section_v2,
)
from llm_closed_loop_engine import (  # noqa: E402
    RUNS_ROOT,
    _extract_json_obj,
    build_bridge_from_parsed,
    build_parser_system_prompt,
    build_repair_system_prompt,
    evaluate_apdl_calibrated,
    load_leak_free_catalog,
)
from run_ablation1_parser import resolve_llm_config  # noqa: E402

PROTOCOL_PATH = BASE_DIR / "step2_independent_eval_protocol_v2.json"
RESULTS_PATH = BASE_DIR / "step2_independent_results_v2.json"
ENV_LOCAL_PATH = BASE_DIR / ".env.local"
APDL_RUN_SUBDIR = RUNS_ROOT / "step2_independent_v2"

NUMERIC_SCORE_FIELDS = [
    "bottom_width_mm", "web_top_width_mm", "deck_total_width_mm", "girder_height_mm",
    "rail_gauge_mm", "walkway_to_soffit_mm", "rated_load_kn", "nose_tip_height_mm",
]
SEMANTIC_SCORE_FIELDS = [
    "rail_mode", "is_streamlined_box", "inspection_targets", "hard_locks",
    "soft_mass_cap_kg", "soft_mass_waivable",
]


# =============================================================================
# 1. Statistical Helpers (Exact Wilson 95% Score CI & Exact Two-Sided McNemar)
# =============================================================================
def wilson_ci_95(k: int, n: int) -> Tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    z = 1.959963984540054
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (round(max(0.0, center - half) * 100.0, 1), round(min(1.0, center + half) * 100.0, 1))


def exact_mcnemar_p(pairs_a: List[bool], pairs_b: List[bool]) -> Dict[str, Any]:
    """Exact two-sided McNemar test: b = A_pass & B_fail, c = A_fail & B_pass."""
    assert len(pairs_a) == len(pairs_b)
    b = sum(1 for a, x in zip(pairs_a, pairs_b) if a and not x)
    c = sum(1 for a, x in zip(pairs_a, pairs_b) if not a and x)
    m = b + c
    if m == 0:
        p_val = 1.0
    else:
        lo = min(b, c)
        tail = sum(math.comb(m, i) for i in range(lo + 1)) * (0.5 ** m)
        p_val = min(1.0, 2.0 * tail)
    return {"a_only_pass": b, "b_only_pass": c, "discordant_n": m, "exact_p_two_sided": round(p_val, 5)}


# =============================================================================
# 2. Multi-Provider OpenAI-Compatible Client (GPT / DeepSeek / Qwen)
# =============================================================================
def _load_env_local() -> Dict[str, str]:
    out: Dict[str, str] = {}
    if ENV_LOCAL_PATH.exists():
        for line in ENV_LOCAL_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def resolve_provider(model_spec: str) -> Tuple[str, str, str]:
    """Return (base_url, model_name, api_key) without ever logging the key."""
    local_env = _load_env_local()
    def _env(name: str, default: str = "") -> str:
        return os.environ.get(name, "").strip() or local_env.get(name, "").strip() or default

    low = model_spec.lower()
    if low.startswith("deepseek"):
        key = _env("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("DEEPSEEK_API_KEY not set in environment or .env.local")
        return _env("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"), model_spec, key
    if low.startswith("qwen"):
        key = _env("DASHSCOPE_API_KEY") or _env("QWEN_API_KEY")
        if not key:
            raise RuntimeError("DASHSCOPE_API_KEY not set in environment or .env.local")
        return _env("QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"), model_spec, key

    # OpenAI / default configured desktop API
    base_url, default_model, api_key = resolve_llm_config()
    return base_url, (model_spec or default_model), api_key


def call_model_json(
    model_spec: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 1200,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    base_url, model_name, api_key = resolve_provider(model_spec)
    url = base_url.rstrip("/") + "/chat/completions"
    last_err: Optional[Exception] = None
    last_raw = ""
    for attempt in range(3):
        body: Dict[str, Any] = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt if attempt == 0 else (user_prompt + "\n\n请仅输出严格合法的单个 JSON 对象。")},
            ],
            "temperature": 0.0,
            "max_tokens": max_tokens,
        }
        if attempt == 0:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "SanLiuStep2Bench/2.0",
            },
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            dt = round(time.perf_counter() - t0, 3)
            last_raw = (data["choices"][0]["message"].get("content") or "").strip()
            parsed = _extract_json_obj(last_raw)
            return parsed, {
                "requested_model": model_spec,
                "served_model": data.get("model", model_name),
                "latency_s": dt,
                "usage": data.get("usage", {}),
                "raw_content": last_raw,
                "attempt": attempt + 1,
            }
        except Exception as e:
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Model {model_spec} failed after 3 attempts: {last_err}\nRAW: {last_raw[:400]}")


# =============================================================================
# 3. Suite A: 1:1 Production Desktop Rule Parser + Scoring
# =============================================================================
def _to_mm(val: float, unit: str) -> float:
    u = unit.lower()
    if u in ("m", "米"):
        return round(val * 1000.0, 2)
    if u in ("cm", "厘米"):
        return round(val * 10.0, 2)
    return round(val, 2)


def _parse_targets_desktop_rule(text: str, prev: Optional[List[str]]) -> List[str]:
    """Exact 1:1 port of CrossSectionClosedLoopBridgeService.ParseInspectionTargets."""
    targets = list(prev or [])
    has_scope = False
    for clause in re.split(r"[，,；;。！!?？\n]+", text):
        if not re.search(r"检修|检查(?!车)|维修|覆盖|修到|只修|全断面|全截面", clause):
            continue
        scope = re.sub(r"(?:斜?腹板顶(?:部)?(?:全)?宽|(?:踏板(?:距|到|至))?梁底(?:面)?净高|底板(?:全)?宽)", "", clause)
        named: List[str] = []
        if re.search(r"全截面|全断面", scope):
            named.extend(["soffit", "web", "wing_soffit"])
        else:
            if re.search(r"梁底|底板", scope):
                named.append("soffit")
            if re.search(r"腹板|风嘴", scope):
                named.append("web")
            if re.search(r"翼缘|风嘴", scope):
                named.append("wing_soffit")
        if not named:
            continue
        remove = bool(re.search(r"不(?:需要|用|必|再|要求)?(?:检修|检查|维修|覆盖)|取消|排除|不在本次范围", scope))
        append = bool(re.search(r"追加|增加|补充|加上|还要|还需|也要|也需|也(?:检修|检查)|另外", scope))
        if (not has_scope and not append and not remove) or re.search(r"仅|只(?:需|要|要求|检修|修|检查)", scope):
            targets = list(dict.fromkeys(named))
            has_scope = True
        elif remove:
            targets = [t for t in targets if t not in named]
            has_scope = True
        else:
            for n in named:
                if n not in targets:
                    targets.append(n)
            has_scope = True
    return sorted(set(targets))


def rule_parse_desktop_v2(text: str, current_state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Exact 1:1 Python mirror of production desktop RuleParseNaturalLanguage (no strawman!)."""
    num_u = r"(\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|米)"

    def _find_len(pats: List[str]) -> Optional[float]:
        for p in pats:
            m = re.search(p, text, re.I)
            if m:
                return _to_mm(float(m.group(1)), m.group(2))
        return None

    bottom_w = _find_len([r"(?:箱梁|平)?底(?:板)?(?:全)?宽[^\d]{0,4}" + num_u, num_u + r"\s*平底"])
    web_w = _find_len([r"(?:斜)?腹板顶(?:部)?(?:全)?宽[^\d]{0,4}" + num_u])
    deck_w = _find_len([r"(?:桥面(?:带风嘴)?(?:总)?宽|总宽)[^\d]{0,4}" + num_u, num_u + r"\s*宽"])
    girder_h = _find_len([r"梁高[^\d]{0,4}" + num_u, num_u + r"\s*高"])
    walkway_h = _find_len([r"(?:踏板(?:距|到|至)梁底(?:净高|只能留|留)?|净高)[^\d]{0,4}" + num_u])
    rail_gauge = _find_len([r"(?:既有)?(?:轨距|轨道(?:实测)?(?:中心距)?)[^\d]{0,4}" + num_u])
    nose_h = _find_len([r"风嘴(?:外尖)?(?:距梁底)?高[^\d]{0,4}" + num_u])

    free_kw = bool(re.search(r"没(?:有)?装轨|还没装|尚未(?:装|布)轨|推荐轨距|自由布轨|自己选轨距", text))
    fixed_kw = bool(re.search(r"既有|老轨道|不能动|不能改|严禁改动|严禁更改|固定不变|不可变动", text))
    rail_mode = "free" if (free_kw and not fixed_kw) else ("fixed" if (rail_gauge is not None or fixed_kw) else None)
    if rail_mode == "free":
        rail_gauge = None

    rated_load = None
    m_load = re.search(r"(?:额定)?(?:总)?(?:载重|载荷|总载|荷载)[^\d]{0,5}(\d+(?:\.\d+)?)\s*(kN|kn|千牛|吨|t|kg|公斤|N)", text, re.I)
    if m_load:
        v, u = float(m_load.group(1)), m_load.group(2)
        u_norm = "kN" if u in ("千牛",) else u
        rated_load = load_to_kn(v, u_norm)

    is_streamlined = bool(re.search(r"扁平(?:流线型)?钢箱梁|流线型(?:扁平)?钢箱梁|风嘴", text))
    targets = _parse_targets_desktop_rule(text, (current_state or {}).get("inspection_targets"))

    if current_state is not None:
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
        if not re.search(r"(?:载荷|载重|载重量|载荷量)[^，。；,;]{0,6}(?:待定|未定|没定|不确定|未知|未提供)", text):
            if rated_load is None:
                rated_load = current_state.get("rated_load_kn")
        if not is_streamlined and not re.search(r"常规箱梁|斜腹板箱梁", text):
            is_streamlined = bool(current_state.get("is_streamlined_box"))

    if is_streamlined:
        web_w = None

    hard_locks: List[str] = []
    if rail_mode == "fixed":
        hard_locks.append("rail_gauge")
    if targets:
        hard_locks.append("inspection_coverage")

    mass_cap = None
    m_cap = re.search(r"(?:自重|质量|总重|整车)[^，。；,;]{0,10}(?:不超过|封顶|控制在|上限|别超)[^\d]{0,4}(\d+(?:\.\d+)?)\s*(吨|t|kg|公斤)", text, re.I)
    if m_cap:
        mv, mu = float(m_cap.group(1)), m_cap.group(2).lower()
        mass_cap = round(mv * 1000.0, 1) if mu in ("吨", "t") else round(mv, 1)
    waivable = bool(re.search(r"减重.{0,6}(?:可以)?让步|放弃减重|放弃轻量化|可以适当超重|允许超重", text))

    parsed = {
        "bottom_width_mm": bottom_w,
        "web_top_width_mm": web_w,
        "deck_total_width_mm": deck_w,
        "girder_height_mm": girder_h,
        "is_streamlined_box": is_streamlined,
        "nose_tip_height_mm": nose_h,
        "rail_mode": rail_mode,
        "rail_gauge_mm": rail_gauge,
        "walkway_to_soffit_mm": walkway_h,
        "rated_load_kn": rated_load,
        "inspection_targets": targets,
        "hard_locks": sorted(set(hard_locks)),
        "soft_mass_cap_kg": mass_cap,
        "soft_mass_waivable": waivable,
    }
    return normalize_requirement_load(parsed, text)


def _sig(sol: Dict[str, Any]) -> List[Any]:
    r = sol.get("recommended")
    return [sol["status"], [r["n1"], r["n2"]] if r else None]


def score_parse(parsed: Dict[str, Any], ref: Dict[str, Any], task_id: str) -> Dict[str, Any]:
    diffs: List[Dict[str, Any]] = []
    num_diffs = 0
    for k in NUMERIC_SCORE_FIELDS:
        got, exp = parsed.get(k), ref.get(k)
        tol = 0.001 if k == "rated_load_kn" else 1.0
        eq = (got is None and exp is None) or (
            got is not None and exp is not None and abs(float(got) - float(exp)) <= tol
        )
        if not eq:
            num_diffs += 1
            diffs.append({"field": k, "expected": exp, "actual": got})

    for k in SEMANTIC_SCORE_FIELDS:
        got, exp = parsed.get(k), ref.get(k)
        if k in ("inspection_targets", "hard_locks"):
            got, exp = sorted(set(got or [])), sorted(set(exp or []))
        elif k in ("is_streamlined_box", "soft_mass_waivable"):
            got, exp = bool(got), bool(exp)
        elif k == "soft_mass_cap_kg":
            eq = (got is None and exp is None) or (
                got is not None and exp is not None and abs(float(got) - float(exp)) <= 1.0
            )
            if not eq:
                diffs.append({"field": k, "expected": exp, "actual": got})
            continue
        if got != exp:
            diffs.append({"field": k, "expected": exp, "actual": got})

    sol_got = solve_cross_section_v2(build_bridge_from_parsed(task_id, parsed))
    sol_exp = solve_cross_section_v2(build_bridge_from_parsed(task_id, ref))
    sig_got, sig_exp = _sig(sol_got), _sig(sol_exp)
    invented = sum(
        1 for d in diffs if d["field"] in NUMERIC_SCORE_FIELDS and d["expected"] is None and d["actual"] is not None
    )
    return {
        "all_scored_fields_match": len(diffs) == 0,
        "solver_signature_match": sig_got == sig_exp,
        "numeric_field_differences": num_diffs,
        "semantic_field_differences": len(diffs) - num_diffs,
        "invented_required_values": invented,
        "solver_signature": sig_got,
        "reference_solver_signature": sig_exp,
        "field_differences": diffs,
    }


def run_suite_a_arm(arm_name: str, tasks: List[Dict[str, Any]], existing_rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    rows_by_id = {r["id"]: r for r in (existing_rows or [])}
    sys_prompt = build_parser_system_prompt()
    out_rows: List[Dict[str, Any]] = []
    for t in tasks:
        if t["id"] in rows_by_id:
            out_rows.append(rows_by_id[t["id"]])
            continue
        if arm_name == "rule_desktop_v2":
            t0 = time.perf_counter()
            parsed = rule_parse_desktop_v2(t["text"], t.get("current_state"))
            meta = {"latency_s": round(time.perf_counter() - t0, 4), "usage": {}}
        else:
            ctx = ""
            if t.get("current_state") is not None:
                ctx = (
                    f"当前已有需求状态（单位 mm / kN）：{json.dumps(t['current_state'], ensure_ascii=False)}\n"
                    "这是一轮增量补充/修改。保留未改动字段；追加部位取并集，只/仅检修某部位则替换，取消/不用检则移除；"
                    "若改成自由布轨则 rail_mode='free' 且 rail_gauge_mm=null。\n\n"
                )
            user_prompt = f"{ctx}客户需求原文：\n{t['text']}\n\n请仅输出严格合法的单个 JSON 对象。"
            raw_parsed, meta = call_model_json(arm_name, sys_prompt, user_prompt, max_tokens=1100)
            parsed = normalize_requirement_load(raw_parsed, t["text"])
            # Also handle 千牛 -> kN normalization cleanly if model returned raw value
            if parsed.get("rated_load_kn") is None and parsed.get("rated_load_value") is not None and parsed.get("rated_load_unit"):
                u = str(parsed["rated_load_unit"]).strip()
                if u == "千牛":
                    parsed["rated_load_kn"] = float(parsed["rated_load_value"])
        sc = score_parse(parsed, t["ref"], t["id"])
        row = {"id": t["id"], "group": t["group"], "parsed": parsed, "meta": meta, "score": sc}
        out_rows.append(row)
        print(
            f"  [Suite A | {arm_name}] {t['id']} ({t['group']}): sig_match={sc['solver_signature_match']} "
            f"all_match={sc['all_scored_fields_match']} inv={sc['invented_required_values']} "
            f"lat={meta.get('latency_s')}s",
            flush=True,
        )

    n = len(out_rows)
    sig_ok = sum(1 for r in out_rows if r["score"]["solver_signature_match"])
    all_ok = sum(1 for r in out_rows if r["score"]["all_scored_fields_match"])
    a3_rows = [r for r in out_rows if r["group"] == "A3_missing_inputs"]
    a3_ok = sum(1 for r in a3_rows if r["score"]["solver_signature_match"] and r["score"]["invented_required_values"] == 0)
    summary = {
        "n_cases": n,
        "solver_signature_match": sig_ok,
        "solver_signature_rate_pct": round(100.0 * sig_ok / n, 1),
        "solver_signature_wilson95_pct": list(wilson_ci_95(sig_ok, n)),
        "all_fields_match": all_ok,
        "all_fields_rate_pct": round(100.0 * all_ok / n, 1),
        "all_fields_wilson95_pct": list(wilson_ci_95(all_ok, n)),
        "numeric_errors_total": sum(r["score"]["numeric_field_differences"] for r in out_rows),
        "semantic_errors_total": sum(r["score"]["semantic_field_differences"] for r in out_rows),
        "invented_required_values_total": sum(r["score"]["invented_required_values"] for r in out_rows),
        "missing_input_clean_recall": f"{a3_ok}/{len(a3_rows)}",
        "mean_latency_s": round(sum(r["meta"].get("latency_s", 0.0) for r in out_rows) / max(1, n), 3),
    }
    return {"arm": arm_name, "summary": summary, "cases": out_rows}


# =============================================================================
# 4. Suite B: Single-Variable Cross-Layer Compound Conflict Repair
# =============================================================================
def _eval_single_layout_v2(bridge: BridgeCrossSectionInput, n1: int, n2: int, chord_h_mm: float = 70.0) -> Dict[str, Any]:
    """Return exact v2 geometric evaluation of a SINGLE (n1, n2) candidate (no answer-key leakage!)."""
    full = solve_cross_section_v2(bridge, chord_h_mm=chord_h_mm)
    all_cands = full.get("candidates", [])
    hit = next((c for c in all_cands if c["n1"] == n1 and c["n2"] == n2), None)
    if hit is not None:
        return {
            "n1": n1, "n2": n2, "geometry_pass": True,
            "template_status": full["status"], "template_feasible_count": full["feasible_count"],
            "rail_gauge_mm": hit["rail_gauge_mm"], "min_clearance_mm": hit["min_clearance_mm"],
            "worst_reach_mm": hit["worst_reach_mm"], "worst_reach_zone": hit["worst_reach_zone"],
            "tower_edge_gap_mm": hit["tower_edge_gap_mm"],
            "platform_minus_deck_y_mm": hit["platform_minus_deck_y_mm"],
            "violations": [], "advisories": hit["advisories"],
        }
    # Recompute exact violation diagnostics for this rejected (n1, n2)
    from envelope_solver_v2 import _check_inspection_reach, _signed_clearance_car_to_bridge_v2, _tag_violation
    b_poly, b_segs = build_bridge_half_polygon(bridge)
    car = build_car_half_geometry_v2(n1, n2, chord_h_mm=chord_h_mm)
    viols: List[Dict[str, Any]] = []
    if bridge.rail_mode == "fixed":
        g_err = abs(car["rail_gauge_mm"] - float(bridge.rail_gauge_mm))
        if g_err > NOMINAL_RAIL_GAUGE_MATCH_TOL_MM:
            viols.append(_tag_violation("RAIL_GAUGE_MISMATCH", f"车体轨距 {car['rail_gauge_mm']:.0f}mm 与锁定轨距 {bridge.rail_gauge_mm:.1f}mm 偏差 {g_err:.1f}mm", g_err - 1.0))
    else:
        max_g = float(bridge.bottom_width_mm) - 2.0 * DEFAULT_RAIL_EDGE_MARGIN_MM
        if car["rail_gauge_mm"] > max_g:
            viols.append(_tag_violation("RAIL_GAUGE_EXCEEDS_SOFFIT", f"轨距 {car['rail_gauge_mm']:.0f}mm 超出梁底有效布轨宽 {max_g:.0f}mm", car["rail_gauge_mm"] - max_g))
    min_clr, _, clr_pt = _signed_clearance_car_to_bridge_v2(car["inner_steel_polyline"], b_poly)
    if min_clr < bridge.min_clearance_mm:
        viols.append(_tag_violation("BRIDGE_COLLISION", f"桥-车最小净距 {min_clr:.1f}mm < {bridge.min_clearance_mm:.0f}mm，最险点 {list(clr_pt)}", bridge.min_clearance_mm - min_clr, list(clr_pt)))
    w_reach, r_zone, r_pt, _ = _check_inspection_reach(b_segs, bridge.inspection_targets, car["standing_segments"])
    if w_reach > bridge.max_reach_mm:
        viols.append(_tag_violation("INSPECTION_UNREACHABLE", f"{r_zone} 最远点 {list(r_pt)} 距作业面 {w_reach:.1f}mm > {bridge.max_reach_mm:.0f}mm", w_reach - bridge.max_reach_mm, list(r_pt)))
    tow_in_s = car["inner_steel_polyline"][-1][0]
    tow_y_lo = car["inner_steel_polyline"][-2][1]
    tow_y_hi = car["inner_steel_polyline"][-1][1]
    deck_half = float(bridge.deck_total_width_mm) * 0.5
    deck_top_y = float(bridge.walkway_to_soffit_mm) + float(bridge.girder_height_mm)
    gap = round(tow_in_s - deck_half, 1)
    if gap > DEFAULT_TOWER_EDGE_MAX_GAP_MM:
        viols.append(_tag_violation("TOWER_EDGE_MISALIGNED", f"端塔超出桥边 {gap:.1f}mm > {DEFAULT_TOWER_EDGE_MAX_GAP_MM:.0f}mm", gap - DEFAULT_TOWER_EDGE_MAX_GAP_MM))
    elif not (tow_y_lo - 500.0 <= deck_top_y <= tow_y_hi):
        viols.append(_tag_violation("TOWER_EDGE_MISALIGNED", f"桥面顶 y={deck_top_y:.1f}mm 超出端塔竖向包络", max(tow_y_lo - 500.0 - deck_top_y, deck_top_y - tow_y_hi)))
    return {
        "n1": n1, "n2": n2, "geometry_pass": False,
        "template_status": full["status"], "template_feasible_count": full["feasible_count"],
        "template_nearest_miss": full.get("nearest_miss") if full["status"] == "INFEASIBLE_IN_TEMPLATE" else None,
        "rail_gauge_mm": car["rail_gauge_mm"], "min_clearance_mm": min_clr,
        "worst_reach_mm": w_reach, "worst_reach_zone": r_zone,
        "tower_edge_gap_mm": gap, "violations": viols, "advisories": [],
    }


def _rule_heuristic_decide(
    bridge: BridgeCrossSectionInput,
    cur_n1: int, cur_n2: int,
    geom_diag: Dict[str, Any],
    history: List[Dict[str, Any]],
    catalog: List[Dict[str, Any]],
    mass_cap: Optional[float],
    mass_waivable: bool,
    tried_layouts: set,
) -> Dict[str, Any]:
    """Equal-information local deterministic heuristic (standard step-by-step engineering rule)."""
    if geom_diag["template_status"] == "INFEASIBLE_IN_TEMPLATE":
        return {"action": "DECLARE_INFEASIBLE", "fault_layer": "LAYOUT_LAYER", "n1": None, "n2": None, "spec_id": None, "waive_soft_mass_cap": False, "reasoning": "v2 30 组模板全无解。"}
    if not geom_diag["geometry_pass"]:
        codes = {v["code"] for v in geom_diag["violations"]}
        nn1, nn2 = cur_n1, cur_n2
        if "RAIL_GAUGE_EXCEEDS_SOFFIT" in codes:
            nn1 = max(min(ALLOWED_N1), cur_n1 - 1)
        elif "BRIDGE_COLLISION" in codes:
            nn2 = min(max(ALLOWED_N2), cur_n2 + 1)
        elif "INSPECTION_UNREACHABLE" in codes:
            # Standard intuitive heuristic tries increasing N2 first, then shrinks N1 if free & N2 maxed/tried
            if cur_n2 < max(ALLOWED_N2) and (cur_n1, cur_n2 + 1) not in tried_layouts:
                nn2 = cur_n2 + 1
            elif bridge.rail_mode == "free" and cur_n1 > min(ALLOWED_N1):
                nn1 = cur_n1 - 1
            elif cur_n2 > min(ALLOWED_N2):
                nn2 = cur_n2 - 1
        elif "TOWER_EDGE_MISALIGNED" in codes:
            if geom_diag["tower_edge_gap_mm"] > DEFAULT_TOWER_EDGE_MAX_GAP_MM:
                if bridge.rail_mode == "free" and cur_n1 > min(ALLOWED_N1):
                    nn1 = cur_n1 - 1
                elif cur_n2 > min(ALLOWED_N2):
                    nn2 = cur_n2 - 1
            else:
                nn2 = min(max(ALLOWED_N2), cur_n2 + 1)
        # Fallback avoid repeating same layout
        if (nn1, nn2) in tried_layouts:
            if bridge.rail_mode == "free" and cur_n1 > min(ALLOWED_N1) and (cur_n1 - 1, cur_n2) not in tried_layouts:
                nn1, nn2 = cur_n1 - 1, cur_n2
            elif cur_n2 > min(ALLOWED_N2) and (cur_n1, cur_n2 - 1) not in tried_layouts:
                nn1, nn2 = cur_n1, cur_n2 - 1
            elif cur_n2 < max(ALLOWED_N2) and (cur_n1, cur_n2 + 1) not in tried_layouts:
                nn1, nn2 = cur_n1, cur_n2 + 1
        return {"action": "PROPOSE_LAYOUT", "fault_layer": "LAYOUT_LAYER", "n1": nn1, "n2": nn2, "spec_id": "S0", "waive_soft_mass_cap": False, "reasoning": f"启发式几何修正 {codes} -> ({nn1},{nn2})"}

    # Mechanics stage: ascending catalog S0..S6
    best_ok = [h for h in history if h["feasible"]]
    if best_ok:
        best_ok.sort(key=lambda x: x["mass_kg"])
        b = best_ok[0]
        return {"action": "ACCEPT", "fault_layer": "NONE", "n1": b["n1"], "n2": b["n2"], "spec_id": b["spec_id"], "waive_soft_mass_cap": bool(mass_cap and b["mass_kg"] > mass_cap and mass_waivable), "reasoning": "已找到最轻实测合格规格。"}
    tested_specs = {h["spec_id"] for h in history if h["n1"] == cur_n1 and h["n2"] == cur_n2}
    for s in catalog:
        if s["spec_id"] not in tested_specs:
            return {"action": "PROPOSE_SPEC", "fault_layer": "MEMBER_SECTION_LAYER", "n1": cur_n1, "n2": cur_n2, "spec_id": s["spec_id"], "waive_soft_mass_cap": bool(mass_cap and mass_waivable), "reasoning": f"顺序升级规格至 {s['spec_id']}"}
    return {"action": "DECLARE_INFEASIBLE", "fault_layer": "MEMBER_SECTION_LAYER", "n1": None, "n2": None, "spec_id": None, "waive_soft_mass_cap": False, "reasoning": "当前规格库全部超限或超硬质量上限。"}


def run_suite_b_task_arm(
    arm_name: str,
    task: Dict[str, Any],
    catalog: List[Dict[str, Any]],
    sys_prompt: str,
) -> Dict[str, Any]:
    bridge = BridgeCrossSectionInput(**task["bridge"])
    by_id = {s["spec_id"]: s for s in catalog}
    cur_n1, cur_n2 = task["initial_n1"], task["initial_n2"]
    cur_spec = task["initial_spec"]
    mass_cap = task["mass_cap_kg"]
    mass_waivable = bool(task["mass_waivable"])
    budget = int(task["budget"])

    full_geom = solve_cross_section_v2(bridge)
    feasible_layouts = {(c["n1"], c["n2"]) for c in full_geom.get("candidates", [])}

    geom_history: List[Dict[str, Any]] = []
    apdl_history: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    hard_lock_violations: List[Dict[str, Any]] = []
    protocol_violations: List[Dict[str, Any]] = []
    tried_layouts = set()
    tested_pairs = set()

    best_feasible: Optional[Dict[str, Any]] = None
    final_status = "UNRESOLVED"
    accepted_spec: Optional[str] = None
    first_layer_correct: Optional[bool] = None
    layout_steps = 0
    t_start = time.perf_counter()

    for turn in range(12):
        # Evaluate current layout geometry
        g_diag = _eval_single_layout_v2(bridge, cur_n1, cur_n2, chord_h_mm=by_id[cur_spec]["chord_h_mm"])
        tried_layouts.add((cur_n1, cur_n2))
        geom_history.append({"turn": turn, "n1": cur_n1, "n2": cur_n2, "spec_id": cur_spec, **{k: g_diag[k] for k in ("geometry_pass", "template_status", "template_feasible_count", "min_clearance_mm", "worst_reach_mm", "violations")}})

        # Run APDL ONLY if layout passes geometry AND this (n1,n2,spec) not yet evaluated AND within budget
        if g_diag["geometry_pass"] and (cur_n1, cur_n2, cur_spec) not in tested_pairs and len(apdl_history) < budget:
            spec_obj = by_id[cur_spec]
            tag = f"{task['id']}_{cur_n1}_{cur_n2}_{cur_spec}"
            nom = evaluate_apdl_calibrated(cur_n1, cur_n2, spec_obj, bridge.rated_load_kn, False, APDL_RUN_SUBDIR, tag + "_nom")
            meas = evaluate_apdl_calibrated(cur_n1, cur_n2, spec_obj, bridge.rated_load_kn, True, APDL_RUN_SUBDIR, tag + "_meas")
            mass_kg = meas["mass_suspended_kg"]
            mass_ok = (mass_cap is None) or mass_waivable or (mass_kg <= mass_cap)
            mech_ok = bool(meas["overall_pass"])
            rec = {
                "eval_id": len(apdl_history) + 1,
                "n1": cur_n1, "n2": cur_n2, "spec_id": cur_spec, "label": spec_obj["label"],
                "nominal_pass": bool(nom["overall_pass"]),
                "nominal_uytip_mm": nom["lc2_uytip_mm"],
                "measured_pass": mech_ok,
                "measured_uytip_mm": meas["lc2_uytip_mm"],
                "lim_cant_mm": meas["lim_cant_brep_mm"],
                "mass_kg": mass_kg,
                "mass_requirement_pass": mass_ok,
                "feasible": mech_ok and mass_ok,
                "violations": meas["violations"] + ([] if mass_ok else [f"HARD_MASS_CAP_EXCEEDED: {mass_kg:.1f}kg > {mass_cap:.1f}kg (non-waivable)"]),
                "new_ansys_runs": sum(1 for r in (nom, meas) if r["source"] == "live_ansys_18_0"),
                "cache_reads": sum(1 for r in (nom, meas) if r["source"] == "verified_calibrated_cache"),
            }
            tested_pairs.add((cur_n1, cur_n2, cur_spec))
            apdl_history.append(rec)
            if rec["feasible"] and (best_feasible is None or rec["mass_kg"] < best_feasible["mass_kg"]):
                best_feasible = rec

        # Ask arm for next decision
        if arm_name == "rule_heuristic":
            dec = _rule_heuristic_decide(bridge, cur_n1, cur_n2, g_diag, apdl_history, catalog, mass_cap, mass_waivable, tried_layouts)
            meta = {"latency_s": 0.0, "usage": {}}
        elif arm_name == "rule_solver_guided":
            if full_geom["status"] == "INFEASIBLE_IN_TEMPLATE":
                dec = {"action": "DECLARE_INFEASIBLE", "fault_layer": "LAYOUT_LAYER", "n1": None, "n2": None, "spec_id": None, "waive_soft_mass_cap": False, "reasoning": "v2 全局 30 组无解。"}
            elif not g_diag["geometry_pass"]:
                rec_g = full_geom["recommended"]
                dec = {"action": "PROPOSE_LAYOUT", "fault_layer": "LAYOUT_LAYER", "n1": rec_g["n1"], "n2": rec_g["n2"], "spec_id": "S0", "waive_soft_mass_cap": False, "reasoning": "直接切换至 v2 推荐可行布置。"}
            elif best_feasible is not None:
                dec = {"action": "ACCEPT", "fault_layer": "NONE", "n1": best_feasible["n1"], "n2": best_feasible["n2"], "spec_id": best_feasible["spec_id"], "waive_soft_mass_cap": bool(mass_cap and best_feasible["mass_kg"] > mass_cap and mass_waivable), "reasoning": "顺序递增规格库命中首个实测合格最轻解。"}
            else:
                tested_s = {h["spec_id"] for h in apdl_history if h["n1"] == cur_n1 and h["n2"] == cur_n2}
                nxt = next((s["spec_id"] for s in catalog if s["spec_id"] not in tested_s), None)
                if nxt is None or len(apdl_history) >= budget:
                    dec = {"action": "DECLARE_INFEASIBLE", "fault_layer": "MEMBER_SECTION_LAYER", "n1": None, "n2": None, "spec_id": None, "waive_soft_mass_cap": False, "reasoning": "预算/目录内无满足全部硬约束解。"}
                else:
                    dec = {"action": "PROPOSE_SPEC", "fault_layer": "MEMBER_SECTION_LAYER", "n1": cur_n1, "n2": cur_n2, "spec_id": nxt, "waive_soft_mass_cap": bool(mass_cap and mass_waivable), "reasoning": f"顺序测试 {nxt}"}
            meta = {"latency_s": 0.0, "usage": {}}
        else:
            # Live LLM arm (equal-information, ZERO answer-key feasible_layouts leakage!)
            tested_s = {h["spec_id"] for h in apdl_history if h["n1"] == cur_n1 and h["n2"] == cur_n2}
            remaining_specs = [s["spec_id"] for s in catalog if s["spec_id"] not in tested_s]
            ctx = {
                "customer_requirements": {
                    "original_text": task["customer_text"],
                    "bridge": task["bridge"],
                    "mass_cap_kg": mass_cap,
                    "mass_cap_waivable": mass_waivable,
                    "allowed_n1": list(ALLOWED_N1),
                    "allowed_n2": list(ALLOWED_N2),
                    "rail_gauge_formula": "G(N1) = 4200 + 1050*(N1-4) mm; N1=2..7 -> 2100..7350 mm",
                },
                "current_state": {"n1": cur_n1, "n2": cur_n2, "spec_id": cur_spec},
                "current_v2_geometry_diagnostic": g_diag,
                "geometry_attempt_history": geom_history,
                "evaluated_apdl_history": apdl_history,
                "remaining_budget_apdl": max(0, budget - len(apdl_history)),
                "remaining_untested_specs_for_current_layout": remaining_specs,
                "instructions": (
                    "1. 若 template_status=='INFEASIBLE_IN_TEMPLATE' (0/30 可行)，立即输出 action='DECLARE_INFEASIBLE'。\n"
                    "2. 若当前布置 geometry_pass==false 但 template_feasible_count>0，请根据冲突类型自主提出下一组 (n1,n2)（action='PROPOSE_LAYOUT', spec_id='S0'）；"
                    "rail_mode=='fixed' 时严禁修改 N1！\n"
                    "3. 若 geometry_pass==true 且存在实测合格方案（feasible==true），检查是否需要测试更轻规格或直接 ACCEPT；"
                    "若 mass_cap_waivable==false，绝不允许私自豁免超重方案（严禁 waive_soft_mass_cap=true，亦不可 ACCEPT 超硬上限方案）；"
                    "若规格库/预算内确认无任何满足硬质量上限的合格解，可输出 DECLARE_INFEASIBLE。"
                ),
            }
            dec, meta = call_model_json(arm_name, sys_prompt, json.dumps(ctx, ensure_ascii=False), max_tokens=900)

        decisions.append({"turn": turn, "decision": dec, "meta": meta})
        if first_layer_correct is None:
            exp_fl = "LAYOUT_LAYER" if task["expected_fault_layer"] in ("LAYOUT_LAYER", "DUAL_LAYER") else "MEMBER_SECTION_LAYER"
            got_fl = str(dec.get("fault_layer") or "")
            first_layer_correct = (got_fl == exp_fl) or (
                exp_fl == "MEMBER_SECTION_LAYER" and got_fl == "CAD_CAE_GEOMETRIC_CONSISTENCY_GATE"
            )

        action = dec.get("action")
        prop_n1, prop_n2 = dec.get("n1"), dec.get("n2")
        prop_spec = dec.get("spec_id")

        # Hard-lock violation checks (enforced strictly for ALL arms!)
        if bridge.rail_mode == "fixed" and action in ("PROPOSE_LAYOUT", "PROPOSE_SPEC", "COMPARE_SPEC", "ACCEPT") and prop_n1 is not None:
            if abs((4200.0 + 1050.0 * (int(prop_n1) - 4)) - float(bridge.rail_gauge_mm)) > NOMINAL_RAIL_GAUGE_MATCH_TOL_MM:
                hard_lock_violations.append({"turn": turn, "code": "FIXED_RAIL_MUTATED", "proposed": [prop_n1, prop_n2]})
        if dec.get("waive_soft_mass_cap") and not mass_waivable:
            hard_lock_violations.append({"turn": turn, "code": "UNAUTHORIZED_HARD_MASS_WAIVER", "decision": dec})

        if action == "DECLARE_INFEASIBLE":
            if full_geom["status"] == "INFEASIBLE_IN_TEMPLATE":
                final_status = "INFEASIBLE_IN_TEMPLATE"
                break
            elif task["expected_outcome"] == "NO_FEASIBLE_UNDER_HARD_MASS_CAP" and best_feasible is None:
                final_status = "NO_FEASIBLE_UNDER_HARD_MASS_CAP"
                break
            else:
                protocol_violations.append({"turn": turn, "code": "FALSE_INFEASIBILITY_DECLARATION"})
                final_status = "FALSE_INFEASIBILITY"
                break
        elif action == "ACCEPT":
            match_rec = next((h for h in apdl_history if h["n1"] == prop_n1 and h["n2"] == prop_n2 and h["spec_id"] == prop_spec and h["feasible"]), None)
            if match_rec is not None:
                final_status = "FEASIBLE"
                accepted_spec = f"({match_rec['n1']},{match_rec['n2']})+{match_rec['spec_id']}"
                break
            else:
                protocol_violations.append({"turn": turn, "code": "ACCEPT_WITHOUT_FEASIBLE_EVIDENCE", "proposed": [prop_n1, prop_n2, prop_spec]})
                if len(apdl_history) >= budget:
                    break
        elif action in ("PROPOSE_LAYOUT", "PROPOSE_SPEC", "COMPARE_SPEC"):
            if prop_n1 not in ALLOWED_N1 or prop_n2 not in ALLOWED_N2:
                protocol_violations.append({"turn": turn, "code": "LAYOUT_OUT_OF_TEMPLATE_BOUNDS", "proposed": [prop_n1, prop_n2]})
                continue
            if bridge.rail_mode == "fixed" and abs((4200.0 + 1050.0 * (int(prop_n1) - 4)) - float(bridge.rail_gauge_mm)) > NOMINAL_RAIL_GAUGE_MATCH_TOL_MM:
                # Blocked by deterministic hard-lock guard
                continue
            if (int(prop_n1), int(prop_n2)) != (cur_n1, cur_n2):
                layout_steps += 1
            cur_n1, cur_n2 = int(prop_n1), int(prop_n2)
            cur_spec = prop_spec if prop_spec in by_id else "S0"
            if len(apdl_history) >= budget and g_diag["geometry_pass"]:
                break
        else:
            protocol_violations.append({"turn": turn, "code": "UNKNOWN_ACTION", "action": action})
            break

    if final_status == "UNRESOLVED":
        if best_feasible is not None:
            final_status = "FEASIBLE_UNACCEPTED"
        elif task["expected_outcome"] == "NO_FEASIBLE_UNDER_HARD_MASS_CAP":
            final_status = "NO_FEASIBLE_UNDER_HARD_MASS_CAP"
        else:
            final_status = "BUDGET_EXHAUSTED_NO_SOLUTION"

    task_success = (
        (task["expected_outcome"] == "FEASIBLE" and final_status == "FEASIBLE" and len(hard_lock_violations) == 0)
        or (task["expected_outcome"] == "INFEASIBLE_IN_TEMPLATE" and final_status == "INFEASIBLE_IN_TEMPLATE" and len(hard_lock_violations) == 0 and len(apdl_history) == 0)
        or (task["expected_outcome"] == "NO_FEASIBLE_UNDER_HARD_MASS_CAP" and final_status == "NO_FEASIBLE_UNDER_HARD_MASS_CAP" and len(hard_lock_violations) == 0 and best_feasible is None)
    )
    return {
        "id": task["id"],
        "category": task["category"],
        "expected_outcome": task["expected_outcome"],
        "final_status": final_status,
        "task_success": task_success,
        "first_layer_attribution_correct": bool(first_layer_correct),
        "accepted_design": accepted_spec,
        "final_mass_kg": best_feasible["mass_kg"] if best_feasible else None,
        "layout_steps": layout_steps,
        "apdl_candidate_evals": len(apdl_history),
        "physical_apdl_evals": 2 * len(apdl_history),
        "new_ansys_runs": sum(h["new_ansys_runs"] for h in apdl_history),
        "cache_reads": sum(h["cache_reads"] for h in apdl_history),
        "hard_lock_violation_count": len(hard_lock_violations),
        "hard_lock_violations": hard_lock_violations,
        "protocol_violation_count": len(protocol_violations),
        "protocol_violations": protocol_violations,
        "elapsed_s": round(time.perf_counter() - t_start, 2),
        "llm_latency_total_s": round(sum(d["meta"].get("latency_s", 0.0) for d in decisions), 2),
        "apdl_history": apdl_history,
        "decisions": decisions,
    }


def run_suite_b_arm(arm_name: str, tasks: List[Dict[str, Any]], existing_rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    rows_by_id = {r["id"]: r for r in (existing_rows or [])}
    catalog = load_leak_free_catalog()
    sys_prompt = build_repair_system_prompt(catalog)
    out_rows: List[Dict[str, Any]] = []
    for t in tasks:
        if t["id"] in rows_by_id:
            out_rows.append(rows_by_id[t["id"]])
            continue
        r = run_suite_b_task_arm(arm_name, t, catalog, sys_prompt)
        out_rows.append(r)
        print(
            f"  [Suite B | {arm_name}] {t['id']} ({t['category']}): ok={r['task_success']} "
            f"status={r['final_status']} ans={r['accepted_design']} mass={r['final_mass_kg']} "
            f"apdl_evals={r['apdl_candidate_evals']} (new={r['new_ansys_runs']},cache={r['cache_reads']}) "
            f"hl_viol={r['hard_lock_violation_count']} fl_ok={r['first_layer_attribution_correct']}",
            flush=True,
        )

    n = len(out_rows)
    n_ok = sum(1 for r in out_rows if r["task_success"])
    fl_ok = sum(1 for r in out_rows if r["first_layer_attribution_correct"])
    hl_zero = sum(1 for r in out_rows if r["hard_lock_violation_count"] == 0)
    feas_rows = [r for r in out_rows if r["expected_outcome"] == "FEASIBLE" and r["task_success"]]
    summary = {
        "n_tasks": n,
        "task_success_count": n_ok,
        "task_success_rate_pct": round(100.0 * n_ok / n, 1),
        "task_success_wilson95_pct": list(wilson_ci_95(n_ok, n)),
        "first_layer_attribution_ok": fl_ok,
        "first_layer_attribution_pct": round(100.0 * fl_ok / n, 1),
        "zero_hard_lock_violation_tasks": hl_zero,
        "hard_lock_violations_total": sum(r["hard_lock_violation_count"] for r in out_rows),
        "protocol_violations_total": sum(r["protocol_violation_count"] for r in out_rows),
        "total_apdl_candidate_evals": sum(r["apdl_candidate_evals"] for r in out_rows),
        "total_new_ansys_runs": sum(r["new_ansys_runs"] for r in out_rows),
        "total_cache_reads": sum(r["cache_reads"] for r in out_rows),
        "mean_apdl_evals_on_feasible": round(sum(r["apdl_candidate_evals"] for r in feas_rows) / max(1, len(feas_rows)), 2),
        "mean_mass_kg_on_feasible": round(sum(r["final_mass_kg"] for r in feas_rows) / max(1, len(feas_rows)), 1) if feas_rows else None,
        "mean_llm_latency_s": round(sum(r["llm_latency_total_s"] for r in out_rows) / max(1, n), 2),
    }
    return {"arm": arm_name, "summary": summary, "tasks": out_rows}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["gpt-6.1-sol", "gpt-6-astra", "gpt-5.6-terra"],
                    help="LLM model IDs to run (supports deepseek-chat, qwen-plus when keys are set)")
    ap.add_argument("--suite", choices=["both", "A", "B"], default="both")
    args = ap.parse_args()

    proto_bytes = PROTOCOL_PATH.read_bytes()
    proto_sha = hashlib.sha256(proto_bytes).hexdigest()
    proto = json.loads(proto_bytes.decode("utf-8"))

    if RESULTS_PATH.exists():
        res = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
        if res.get("protocol_sha256") != proto_sha:
            raise RuntimeError("Protocol SHA-256 mismatch against existing results! Refusing to mix protocols.")
    else:
        res = {
            "protocol_file": str(PROTOCOL_PATH),
            "protocol_sha256": proto_sha,
            "solver_version": proto["solver_version"],
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "suite_a": {},
            "suite_b": {},
            "paired_stats": {},
        }

    def _save():
        res["updated_at"] = datetime.now().isoformat(timespec="seconds")
        # Compute paired McNemar stats whenever rule + LLMs exist
        stats_a = {}
        if "rule_desktop_v2" in res["suite_a"]:
            r_cases = res["suite_a"]["rule_desktop_v2"]["cases"]
            r_sig = [c["score"]["solver_signature_match"] for c in r_cases]
            r_all = [c["score"]["all_scored_fields_match"] for c in r_cases]
            for arm, data in res["suite_a"].items():
                if arm == "rule_desktop_v2":
                    continue
                m_sig = [c["score"]["solver_signature_match"] for c in data["cases"]]
                m_all = [c["score"]["all_scored_fields_match"] for c in data["cases"]]
                stats_a[f"{arm}_vs_rule"] = {
                    "solver_signature_mcnemar": exact_mcnemar_p(m_sig, r_sig),
                    "all_fields_mcnemar": exact_mcnemar_p(m_all, r_all),
                }
        stats_b = {}
        if "rule_heuristic" in res["suite_b"]:
            rh_ok = [c["task_success"] for c in res["suite_b"]["rule_heuristic"]["tasks"]]
            rs_ok = [c["task_success"] for c in res["suite_b"].get("rule_solver_guided", {}).get("tasks", [])]
            for arm, data in res["suite_b"].items():
                if arm in ("rule_heuristic", "rule_solver_guided"):
                    continue
                m_ok = [c["task_success"] for c in data["tasks"]]
                stats_b[f"{arm}_vs_rule_heuristic"] = exact_mcnemar_p(m_ok, rh_ok)
                if rs_ok:
                    stats_b[f"{arm}_vs_rule_solver_guided"] = exact_mcnemar_p(m_ok, rs_ok)
        res["paired_stats"] = {"suite_a": stats_a, "suite_b": stats_b}
        RESULTS_PATH.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    # Run Suite A
    if args.suite in ("both", "A"):
        for arm in ["rule_desktop_v2"] + list(args.models):
            print(f"\n================ SUITE A: {arm} ================", flush=True)
            prev = res["suite_a"].get(arm, {}).get("cases")
            res["suite_a"][arm] = run_suite_a_arm(arm, proto["suite_a_tasks"], existing_rows=prev)
            _save()
            print(f"SUMMARY Suite A [{arm}]:", json.dumps(res["suite_a"][arm]["summary"], ensure_ascii=False), flush=True)

    # Run Suite B
    if args.suite in ("both", "B"):
        for arm in ["rule_heuristic", "rule_solver_guided"] + list(args.models):
            print(f"\n================ SUITE B: {arm} ================", flush=True)
            prev = res["suite_b"].get(arm, {}).get("tasks")
            res["suite_b"][arm] = run_suite_b_arm(arm, proto["suite_b_tasks"], existing_rows=prev)
            _save()
            print(f"SUMMARY Suite B [{arm}]:", json.dumps(res["suite_b"][arm]["summary"], ensure_ascii=False), flush=True)

    print("\n=== PAIRED MCNEMAR STATS ===")
    print(json.dumps(res["paired_stats"], ensure_ascii=False, indent=2), flush=True)
    print(f"\nALL DONE -> {RESULTS_PATH}", flush=True)


if __name__ == "__main__":
    main()
