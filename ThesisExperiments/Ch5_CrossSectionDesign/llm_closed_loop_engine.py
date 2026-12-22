#!/usr/bin/env python3
"""Shared requirement parser, calibrated FEA and LLM feedback for desktop and experiments.

Candidate prompts contain section geometry and declared engineering priors, not cached
FEA responses. Previously demonstrated cases are method-validation examples, not an
independent generalization set. Native CAD evidence is required separately from FEA.
Prompt hashes, model responses and solver provenance are retained without API keys.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from build_parametric_apdl import ApdlDesignParams, run_parametric_apdl  # noqa: E402
from project_loads import candidate_params, wind_pa
from envelope_solver_v2 import BridgeCrossSectionInput, solve_cross_section  # noqa: E402
from run_ablation1_parser import _extract_json_obj, resolve_llm_config  # noqa: E402

JT1430_KB_PATH = Path(r"E:\反力架\反力架\三六重工v2\LlmWpfPrototype\KnowledgeBase\JT_T_1430_2022\jt_t_1430_key_rules.json")
STEP2_CATALOG_JSON = BASE_DIR / "step2_candidate_spec_catalog.json"
RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs")
ROBUSTNESS_MARGIN_MM = None  # Final candidates always use measured-section verification.


def load_leak_free_catalog() -> List[Dict[str, Any]]:
    """Return ONLY GB/T 6728 geometric properties and CAD clearance tier (ZERO ANSYS results)."""
    raw = json.loads(STEP2_CATALOG_JSON.read_text(encoding="utf-8"))
    out = []
    for item in raw:
        out.append({
            "spec_id": item["spec_id"],
            "label": item["label"],
            "chord_b_mm": item["chord_b"],
            "chord_h_mm": item["chord_h"],
            "chord_t_mm": item["chord_t"],
            "web_t_mm": item["web_t"],
            "col70_t_mm": item["col70_t"],
            "chord_area_mm2": item["section_props"]["area_mm2"],
            "chord_linear_mass_kg_m": item["section_props"]["linear_mass_kg_m"],
            "chord_Ix_cm4": item["section_props"]["Ix_cm4"],
            "chord_Wx_cm3": item["section_props"]["Wx_cm3"],
            "b0_over_t": item["section_props"]["b0_over_t"],
            "cad_zero_portal_contact": None,
            "cad_evidence_required": True,
            "cad_clearance_note": item["cad_portal_clearance"],
        })
    return out


def load_jt1430_summary() -> str:
    if JT1430_KB_PATH.exists():
        txt = JT1430_KB_PATH.read_text(encoding="utf-8")
        return txt[:2600]
    return "JT/T 1430-2022: 踏板至梁底净高 1800..2200 mm；机构轨距偏差适应能力 >= 50 mm（不用于放宽固定轨距名义匹配）；额定总载 >= 15 kN；LC5 纯额定活载下钢桁架跨中 f<=L/800，悬臂 f'<=L'/400。"


def build_parser_system_prompt() -> str:
    kb = load_jt1430_summary()
    return (
        "你是单层不可伸缩式桥梁检查车（JC-GD-NG，32°对称斜臂桁架）智能设计系统的工程需求解析专家。\n"
        "本地行业标准知识库 JT/T 1430-2022 摘要：\n"
        f"{kb}\n\n"
        "严格解析规范：\n"
        "1. 长度统一换算为 mm，质量软上限统一换算为 kg。额定载荷同时输出 rated_load_value 和 rated_load_unit，保留客户原始数值及单位（kg、吨、kN 或 N），程序按 g=9.80665 精确换算，禁止提前把重力加速度近似成 9.81。\n"
        "2. rail_mode 语义：用户给出任何明确正数轨距时均为 \"fixed\" 并保留 rail_gauge_mm，除非明确说自由布轨/允许自由推荐；已有既有/老轨道同样为 fixed。未提轨距且未说明自由布轨时才置 null 并追问。\n"
        "“16米宽的箱梁桥”“16m宽箱梁”“宽16米”均表示 deck_total_width_mm=16000。底板宽、腹板顶宽不可作桥面总宽。\n"
        "3. 严禁编造缺失参数！若客户未提供底宽、桥面总宽、梁高、踏板距梁底净高、额定载荷、检修目标区域或固定轨距值，对应字段必须填 null（列表为空数组），并在 missing_fields 与 clarification_questions 中列出具体中文追问，绝对不要瞎填默认值。\n"
        "4. 多轮补充对话时，以给定 current_state 为基础合并更新：保留未改字段；若客户说“追加/还要检修某部位”则取并集，“只/仅检修某部位”则替换，“取消/不检修某部位”则移除。\n"
        "5. 扁平流线型钢箱梁（带风嘴）将 is_streamlined_box 设为 true，web_top_width_mm 置 null，若给出风嘴高度则填 nose_tip_height_mm（否则置 null）。\n"
        "6. inspection_targets 仅从 [\"soffit\", \"web\", \"wing_soffit\"] 选取（对应梁底/底板、斜腹板/腹板、翼缘底面；“全断面/全截面”表示三项全选）。仅用于描述几何尺寸的“底板宽/腹板顶宽/梁底净高”本身不代表检修目标。\n"
        "7. hard_locks 从 [\"rail_gauge\", \"inspection_coverage\"] 选取；design_locks 额外记录客户锁定的构件条件（如 \"hard_mass_cap\"、\"plate_material\"、\"plate_thickness\"、\"chord_section\"）；soft_mass_cap_kg 记录客户期望的质量上限（kg，无则 null）；soft_mass_waivable 为布尔值（明确允许安全冲突时让步则为 true，否则 false）；mass_cap_mode 从 \"none\" | \"hard\" | \"soft_waivable\" | \"pending\" 中选（当用户说明质量口径或是否允许超重尚待核实时必须填 \"pending\"）；mass_cap_scope 从 \"suspended_model\" | \"whole_vehicle_with_travel\" | \"unspecified\" 中选（无质量上限时置 null）；requires_local_zone_check 为布尔值（客户强调端塔登临/P16出入口盖板/局部踩踏复核时置 true）。\n"
        "8. 仅输出单个严格合法 JSON 对象，字段必须包含：\n"
        "bottom_width_mm, web_top_width_mm, deck_total_width_mm, girder_height_mm, is_streamlined_box, nose_tip_height_mm, "
        "rail_mode, rail_gauge_mm, walkway_to_soffit_mm, rated_load_kn, inspection_targets, hard_locks, design_locks, "
        "soft_mass_cap_kg, soft_mass_waivable, mass_cap_mode, mass_cap_scope, requires_local_zone_check, "
        "rated_load_value, rated_load_unit, missing_fields, clarification_questions, note。"
    )


def build_repair_system_prompt(catalog: List[Dict[str, Any]]) -> str:
    cat_json = json.dumps(catalog, ensure_ascii=False, indent=2)
    return (
        "你是单层不可伸缩式桥梁检查车（JC-GD-NG，32°对称斜臂桁架）受约束方案搜索与仿真反馈修正总工。\n"
        "你的职责：阅读客户约束/软目标、冻结 2D 断面求解器反馈与 ANSYS 18.0 全口径实算反馈，做出有力学与几何依据的下一步决策，并向工程师清晰解释取舍。最终成败一律以工具实算为准。\n\n"
        "【可用 GB/T 6728 Q355B 标准化型钢规格库（仅含几何截面属性与 CAD 门架净空分级，按自重由轻到重排列）】\n"
        f"{cat_json}\n\n"
        "【通用机械与几何设计原则（无特定算例答案）】\n"
        "1. 两层解耦归因：\n"
        "   - 若 2D 几何包络失败（BRIDGE_COLLISION / INSPECTION_UNREACHABLE / RAIL_GAUGE_MISMATCH），故障在 LAYOUT_LAYER，严禁仅靠换截面解决：\n"
        "     * rail_mode=\"fixed\" 时严禁改动 N1（轨距硬锁）；翼缘角碰端塔时应增加斜臂节数 N2。\n"
        "     * rail_mode=\"free\" 且无碰撞但腹板覆盖距超 3300 mm（INSPECTION_UNREACHABLE）时，增大 N1 会把 32° 斜臂向外推远、加长 N2 对腹板根部覆盖几乎无效，应减小 N1 使斜臂向腹板收拢。\n"
        "     * 若 30 组模板（N1∈[2..7], N2∈[3..7]）在硬约束下全部不可行，必须输出 action=\"DECLARE_INFEASIBLE\"，指出精确冲突位置与物理原因，并提出构型/轨道层面的工程解决方向。\n"
        "   - 若 2D 几何已通过，仅 ANSYS 力学（例如 LC5 额定静刚度超限或预应力模态 F1 < 1.0 Hz）失败，故障在 MEMBER_SECTION_LAYER：必须锁死已通过几何校核的 (N1, N2)，从规格库 S0..S6 中选取更强规格。\n"
        "2. 空间桁架截面选型一般力学规律：\n"
        "   - 空间桁架整体抗弯刚度主要由弦杆轴向力偶与腹杆剪切刚度共同决定（单根弦杆局部惯性矩 Ix 翻倍并不能使整车挠度减半，等效刚度响应远弱于单根欧拉梁）。\n"
        "   - 竖向悬臂挠度超限时，增大主弦杆强轴高度 H 的单位质量刚度效率显著高于增大宽度 B；在贴近红线时，50 系列腹杆壁厚由 5 mm 增至 6 mm 可有效降低桁架剪切变形。\n"
        "   - 尽量优先选用优先具有既往装配经验（H <= 85 mm）的规格，最终仍须检查当前完整装配且满足客户质量要求的最轻候选规格；仅当 H <= 85 mm 全不合格或客户要求大刚度储备时再考虑 S5/S6（并说明需核查门架净空）。\n"
        "3. CAD–CAE 斜拉腹杆实体一致性门控：\n"
        "   - 每个候选的最终力学判据统一采用实测斜拉 B-Rep 截面（--measured-webs）复算，名义截面结果用于对照；一旦实测斜拉截面复算失败（overall_pass=false），该方案视为不合格，必须继续升级截面以留足实体稳健裕度。\n"
        "4. 最小质量最优性、三态质量约束与局部踩踏门控：\n"
        "   - 质量上限区分三种模式：mass_cap_mode=\"hard\" 时绝对禁止突破；\"soft_waivable\" 时允许在刚度冲突时超重，但 ACCEPT_CANDIDATE 必须显式置 waive_soft_mass_cap=true 并写明超重量；\"pending\" 或质量计重口径未澄清时禁止私自签发，必须输出 action=\"ASK_CLARIFICATION\" 并指明 ask_field。\n"
        "   - 当任务要求端塔登临或 required_local_zones 非空（如 P16 3.5 kN 独立踩踏）且目标候选尚未完成该区实测检查时，必须先输出 action=\"REQUEST_LOCAL_CHECK\"（填 target_zone 与 candidate_id），禁止跳过局部校核直接接收。\n"
        "   - 若仅修改布置（action=\"PROPOSE_LAYOUT\"）且未换截面，spec_id 可填当前规格或留 null（控制器将自动继承当前规格）。\n"
        "   - 当涉及走道花纹板材质/板厚权衡且存在 available_plate_options 时，可使用 action=\"PROPOSE_PLATE_MATERIAL\"（填 plate_id），但严禁违反 hard_locks 中的 plate_material / plate_thickness / chord_section 锁定。\n"
        "   - 仅当所有更轻档位均已实算淘汰且全部硬约束与局部检查通过时，输出 action=\"ACCEPT_CANDIDATE\"（绑定 candidate_id、n1、n2、spec_id）；仅当穷尽整个候选集合仍无合格解时才允许 DECLARE_INFEASIBLE（若仅预算耗尽而仍有未测规格，不得宣称全库无解）。\n\n"
        "仅输出单个严格合法 JSON 对象：\n"
        "{\n"
        "  \"action\": \"PROPOSE_LAYOUT\" | \"PROPOSE_SPEC\" | \"COMPARE_SPEC\" | \"PROPOSE_PLATE_MATERIAL\" | \"REQUEST_LOCAL_CHECK\" | \"ASK_CLARIFICATION\" | \"ACCEPT_CANDIDATE\" | \"DECLARE_INFEASIBLE\",\n"
        "  \"fault_layer\": \"REQUIREMENT_LAYER\" | \"LAYOUT_LAYER\" | \"MEMBER_SECTION_LAYER\" | \"LOCAL_PLATE_LAYER\" | \"CAD_CAE_GEOMETRIC_CONSISTENCY_GATE\" | \"NONE\",\n"
        "  \"candidate_id\": null,\n"
        "  \"n1\": null,\n"
        "  \"n2\": null,\n"
        "  \"spec_id\": null,\n"
        "  \"plate_id\": null,\n"
        "  \"target_zone\": null,\n"
        "  \"ask_field\": null,  // 仅 ASK_CLARIFICATION 时从 \"mass_scope\" | \"mass_permission\" | \"missing_input\" 中选\n"
        "  \"waive_soft_mass_cap\": false,\n"
        "  \"reasoning\": \"简洁严谨的工程与力学归因依据（引用工具返回的关键数值）\",\n"
        "  \"tradeoff_explanation\": \"面向工程师的方案取舍说明（仅在 ACCEPT_CANDIDATE、ASK_CLARIFICATION 或 DECLARE_INFEASIBLE 时详写，其余可简写）\"\n"
        "}"
    )


def call_openai_compatible_json(
    system_prompt: str,
    user_prompt: str,
    model_override: Optional[str] = None,
    max_tokens: int = 1200,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    base_url, default_model, api_key = resolve_llm_config()
    model = model_override or default_model
    url = base_url.rstrip("/") + "/chat/completions"
    last_err: Optional[Exception] = None
    last_raw = ""
    sys_sha = hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()[:16]

    for attempt in range(2):
        body: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt if attempt == 0 else (user_prompt + "\n\n请仅输出严格合法 JSON 对象，禁止 Markdown 代码块或多余注释。")},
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
                "User-Agent": "SanLiuThesisExp/2.0",
            },
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            dt = round(time.perf_counter() - t0, 2)
            last_raw = data["choices"][0]["message"]["content"].strip()
            parsed = _extract_json_obj(last_raw)
            meta = {
                "requested_model": model,
                "returned_model": data.get("model", model),
                "system_prompt_sha256_16": sys_sha,
                "latency_s": dt,
                "usage": data.get("usage", {}),
                "attempt": attempt + 1,
                "raw_response": last_raw,
            }
            return parsed, meta
        except Exception as e:
            last_err = e
    raise RuntimeError(f"Live LLM JSON call failed ({model}): {last_err}\nRAW:\n{last_raw[:500]}")


def llm_parse_requirement(
    user_text: str,
    prev_state: Optional[Dict[str, Any]] = None,
    model_override: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    sys_prompt = build_parser_system_prompt()
    if prev_state is None:
        u_prompt = f"客户首轮需求原文：\n{user_text}"
    else:
        u_prompt = (
            f"已有当前结构化需求状态 current_state：\n{json.dumps(prev_state, ensure_ascii=False, indent=2)}\n\n"
            f"客户最新补充/修改原文：\n{user_text}\n\n"
            "请在 current_state 基础上准确合并更新并重新检查是否仍有缺失字段。"
        )
    parsed, meta = call_openai_compatible_json(sys_prompt, u_prompt, model_override=model_override, max_tokens=1100)
    from v2_1.requirement_contract import normalize_requirement
    audit = normalize_requirement(parsed, user_text, prev_state)
    normalized = audit["requirement"]
    if audit["blocking_issues"]:
        meta["contract_blocking_issues"] = audit["blocking_issues"]
    if normalized.get("rated_load_kn") != parsed.get("rated_load_kn"):
        meta["unit_normalization"] = {"model_value_kn": parsed.get("rated_load_kn"),
                                      "computed_value_kn": normalized.get("rated_load_kn")}
    return normalized, meta


def llm_propose_decision(
    catalog: List[Dict[str, Any]],
    context_payload: Dict[str, Any],
    model_override: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    sys_prompt = build_repair_system_prompt(catalog)
    u_prompt = (
        "以下是当前设计任务的硬约束、软目标以及截至本轮的全部确定性工具实测反馈（JSON）：\n"
        f"{json.dumps(context_payload, ensure_ascii=False, indent=2)}\n\n"
        "请给出本轮唯一工程决策 JSON。"
    )
    parsed, meta = call_openai_compatible_json(sys_prompt, u_prompt, model_override=model_override, max_tokens=1200)
    return parsed, meta


# ==============================================================================
# Full-Physics Calibrated ANSYS 18.0 Evaluator (exact cache match OR live run)
# ==============================================================================
def _find_matching_calibrated_audit(
    n1: int,
    n2: int,
    spec: Dict[str, Any],
    live_kn: float,
    measured_webs: bool,
) -> Optional[Path]:
    if measured_webs and spec.get("export_figures"):
        return None  # A new report requires fresh solver pictures, including modal result sets.
    search_dirs = [
        RUNS_ROOT / "step1_cal_4_5_baseline",
        RUNS_ROOT / "step1_cal_4_6_25kN_nominal",
        RUNS_ROOT / "step1_cal_4_6_25kN_measured",
        RUNS_ROOT / "step2_param_study",
        RUNS_ROOT / "step3_goal_search",
        RUNS_ROOT / "step5_multitask",
        RUNS_ROOT / "gap_benchmark",
        RUNS_ROOT / "shared_closed_loop",
    ]
    search_dirs.extend(RUNS_ROOT.glob("gap_*"))
    # Versioned desktop assemblies may reuse an earlier run only after the same
    # full parameter, solver evidence and regenerated command-stream checks below.
    search_dirs.extend(p.parent for p in sorted(RUNS_ROOT.glob("*/design.json"))
                       if (p.parent / "apdl_audit.json").is_file() and p.parent not in search_dirs)
    candidates: List[Path] = []
    for d in search_dirs:
        if not d.exists():
            continue
        direct = d / "apdl_audit.json"
        if direct.exists():
            candidates.append(direct)
        candidates.extend(sorted(d.glob("*/apdl_audit.json")))

    from dataclasses import asdict
    from build_parametric_apdl import generate_apdl_macro, missing_apdl_evidence
    import tempfile
    target = candidate_params(n1, n2, spec, live_kn, measured_webs)
    expected = asdict(target)
    scratch = RUNS_ROOT / "cache_verification"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        macro = Path(folder) / "expected.mac"
        expected_meta = generate_apdl_macro(target, macro)
        expected_commands = macro.read_bytes()
    for p in candidates:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            macro_path = Path(data["meta"]["mac_path"])
            if (data.get("ok") is True and data.get("ansys_errors") == 0
                    and data["meta"].get("convention_version") == expected_meta["convention_version"]
                    and {"material_profile": None, "inner_delta_mm":0., "arm_delta_mm":0., "custom_outer_flat_mm":0.,
                         **data.get("params", {})} == expected
                    and not missing_apdl_evidence(data.get("metrics") or {}, target)
                    and macro_path.read_bytes() == expected_commands):
                return p
        except (OSError, ValueError, KeyError):
            continue
    return None


def summarize_apdl_audit(data: Dict[str, Any], audit_path: str, source: str, measured_webs: bool) -> Dict[str, Any]:
    from build_parametric_apdl import evaluate_apdl_metrics
    a = evaluate_apdl_metrics(data.get("metrics") or {}, ApdlDesignParams(**data["params"]))
    if a.get("evidence_status") == "MISSING_RESULT":
        raise ValueError(f"Incomplete APDL result {audit_path}: {a['missing_or_invalid_fields']}")
    kr = a["key_responses"]
    lim = a["limits"]
    fat = a["fatigue_e4_gb3811"]
    eq = a["eq_err_pct"]
    lc7_max = max(
        kr.get("lc7_p35_mpa", 0.0),
        kr.get("lc7_p17_mpa", 0.0),
        kr.get("lc7_p11_mpa", 0.0),
        kr.get("lc7_p18_mpa", 0.0),
        kr.get("lc7_p16_mpa", 0.0),
    )
    stiffness = a["static_stiffness"]
    margin_mm = round(stiffness["cant_limit_mm"] - stiffness["cant_mm"], 3)
    return {
        "source": source,
        "audit_path": audit_path,
        "measured_oblique_webs": measured_webs,
        "ansys_errors": data["ansys_errors"],
        "ansys_warnings": data["ansys_warnings"],
        "eq_err_max_pct": round(max(eq.values()), 5),
        "mass_suspended_kg": round(kr["mass_tot_kg"], 2),
        "lc2_uytip_mm": round(kr["lc2_uytip_mm"], 3),
        "lim_cant_brep_mm": round(lim["lim_cant_mm"], 3),
        "cant_margin_mm": margin_mm,
        "lc5_cant_mm": round(stiffness["cant_mm"], 3),
        "cant_util_pct": round(stiffness["cant_mm"] / stiffness["cant_limit_mm"] * 100.0, 2),
        "static_stiffness": stiffness,
        "combined_response": a["combined_response"],
        "task_specific": a["task_specific"],
        "stress_combinations": a["stress_combinations"],
        "lc2_uymid_mm": round(kr["lc2_uymid_mm"], 3),
        "lim_mid_mm": round(lim["lim_mid_mm"], 3),
        "lc2_smain_mpa": round(kr["lc2_smain_mpa"], 2),
        "lc7_max_mpa": round(lc7_max, 2),
        "f_mode1_hz": round(kr["f_mode1_hz"], 3),
        "fat_nf_k4": round(fat["nf_k4"], 2),
        "overall_pass": bool(a["overall_pass"]),
        "assessment_scope": a["assessment_scope"],
        "whole_vehicle_verified": a["whole_vehicle_verified"],
        "lc7_direct_load_zones": a["lc7_direct_load_zones"],
        "independent_footprint_status": a["independent_footprint_status"],
        "violations": list(a.get("violations", [])),
    }


def evaluate_apdl_calibrated(
    n1: int,
    n2: int,
    spec: Dict[str, Any],
    live_kn: float,
    measured_webs: bool,
    run_parent: Path,
    tag: str,
) -> Dict[str, Any]:
    from solver_execution_lock import check_cancelled, solver_execution_lock
    check_cancelled()
    hit = _find_matching_calibrated_audit(n1, n2, spec, live_kn, measured_webs)
    if hit is not None:
        data = json.loads(hit.read_text(encoding="utf-8"))
        return summarize_apdl_audit(data, str(hit), source="verified_calibrated_cache", measured_webs=measured_webs)

    workdir = run_parent / tag
    workdir.mkdir(parents=True, exist_ok=True)
    params = candidate_params(n1, n2, spec, live_kn, measured_webs)
    job = f"j{n1}{n2}_{spec['spec_id'].lower()}_{'m' if measured_webs else 'n'}"
    print(f"  [LIVE ANSYS 18.0] {tag}: ({n1},{n2}) {spec['spec_id']} @ {live_kn:.2f} kN measured={measured_webs} ...", flush=True)
    with solver_execution_lock(RUNS_ROOT):
        hit = _find_matching_calibrated_audit(n1, n2, spec, live_kn, measured_webs)
        if hit is not None:
            data = json.loads(hit.read_text(encoding="utf-8"))
            return summarize_apdl_audit(data, str(hit), source="verified_calibrated_cache", measured_webs=measured_webs)
        attempts = []
        for attempt in range(1, 4):
            check_cancelled()
            res = run_parametric_apdl(params, workdir, jobname=job)
            attempts.append({"attempt": attempt, "ok": res.get("ok"), "returncode": res.get("returncode")})
            if res.get("ok") is True:
                break
            output_file = workdir / (job + ".out")
            output = output_file.read_text(encoding="utf-8", errors="replace") if output_file.exists() else ""
            # Retry only a diagnosed startup license failure, never a physical or solver error.
            if "ANSYS license not available" not in output:
                break
            attempt_dir = workdir / ("license_startup_attempt_" + str(time.time_ns()))
            attempt_dir.mkdir()
            for suffix in (".out", ".err"):
                source = workdir / (job + suffix)
                if source.is_file():
                    (attempt_dir / source.name).write_bytes(source.read_bytes())
            (attempt_dir / "failure.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            if attempt < 3:
                print("  [RETRY] Native ANSYS license startup failed; retrying the unchanged macro", flush=True)
                time.sleep(2 * attempt)
        (workdir / "execution_attempts.json").write_text(json.dumps(attempts, indent=2), encoding="utf-8")
    check_cancelled()
    if res.get("ok") is not True:
        raise RuntimeError(f"ANSYS execution failed in {workdir}: {res.get('stdout', '')} {res.get('stderr', '')}")
    summary = summarize_apdl_audit(res, str(workdir / "apdl_audit.json"), source="live_ansys_18_0", measured_webs=measured_webs)
    print(
        f"    -> err={summary['ansys_errors']} warn={summary['ansys_warnings']} "
        f"mass={summary['mass_suspended_kg']:.2f}kg LC5 UY={summary['lc5_cant_mm']:.3f}/{summary['lim_cant_brep_mm']:.3f}mm "
        f"F1={summary['f_mode1_hz']:.3f}Hz pass={summary['overall_pass']}",
        flush=True,
    )
    return summary


def build_bridge_from_parsed(name: str, parsed: Dict[str, Any]) -> BridgeCrossSectionInput:
    gh = parsed.get("girder_height_mm")
    is_stream = bool(parsed.get("is_streamlined_box", False))
    return BridgeCrossSectionInput(
        name=name,
        bottom_width_mm=parsed.get("bottom_width_mm"),
        web_top_width_mm=None if is_stream else parsed.get("web_top_width_mm"),
        deck_total_width_mm=parsed.get("deck_total_width_mm"),
        girder_height_mm=gh,
        wing_root_thick_mm=450.0 if (gh is not None and float(gh) >= 3200.0) else 400.0,
        wing_tip_thick_mm=250.0 if (gh is not None and float(gh) >= 3200.0) else 220.0,
        is_streamlined_box=is_stream,
        nose_tip_height_mm=parsed.get("nose_tip_height_mm") if is_stream else None,
        rail_mode=parsed.get("rail_mode"),
        rail_gauge_mm=parsed.get("rail_gauge_mm"),
        walkway_to_soffit_mm=parsed.get("walkway_to_soffit_mm"),
        rated_load_kn=parsed.get("rated_load_kn"),
        wind_q_pa=wind_pa(parsed["wind_q_pa"]) if parsed.get("wind_q_pa") is not None else None,
        min_clearance_mm=150.0 if parsed.get("min_clearance_mm") is None else float(parsed["min_clearance_mm"]),
        max_reach_mm=3300.0 if parsed.get("max_reach_mm") is None else float(parsed["max_reach_mm"]),
        inspection_targets=list(parsed.get("inspection_targets") or []) or None,
    )


def freeze_design_json(bridge: BridgeCrossSectionInput, n1: int, n2: int, spec: Dict[str, Any]) -> Dict[str, Any]:
    from design_contract import freeze_design
    payload = {"schema": 2, "n1": n1, "n2": n2,
               **{k:spec[k] for k in ("topology_tag","custom_outer_flat_mm","portal7_offset_mm") if k in spec},
               "arm_delta_mm": spec.get("arm_delta_mm", 0.), "outline": spec.get("outline"),
               **({"confirmation":spec["confirmation"]} if spec.get("confirmation") is not None else {}),
               "chord_mm": [spec["chord_b_mm"], spec["chord_h_mm"], spec["chord_t_mm"]],
               "web_mm": spec["web_t_mm"], "col70_mm": spec["col70_t_mm"],
               "material": spec.get("material_profile", {}).get("truss", "Q355B"), "bridge": asdict(bridge),
               **({"material_profile": spec["material_profile"]} if spec.get("material_profile") else {})}
    return freeze_design(payload, RUNS_ROOT / "section_designs")
