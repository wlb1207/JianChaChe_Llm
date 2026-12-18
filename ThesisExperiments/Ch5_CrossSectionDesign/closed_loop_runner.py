"""Desktop bridge to the shared research controller through JSON lines."""
import argparse
import json
from pathlib import Path
import sys
import time
from queue import Queue
from threading import Thread

from solver_execution_lock import SearchCancelled, cancel_requested, check_cancelled

from design_contract import normalize_design
from v2_1.requirement_contract import normalize_requirement
from joint_candidates import run_joint_search
from decision_desktop import search_controls,summarize_decisions
from envelope_solver import BridgeCrossSectionInput
from llm_closed_loop_engine import RUNS_ROOT, build_parser_system_prompt, load_leak_free_catalog


answers = Queue()


def read_control(stream):
    """The sole stdin reader can receive cancellation while the worker waits for MAPDL."""
    try:
        for line in stream:
            message = json.loads(line)
            if message.get("kind") == "cancel":
                break
            answers.put(message)
    finally:
        # A disconnected desktop is also a request to stop. Wake any pending LLM call.
        cancel_requested.set()
        answers.put(None)


def send(payload):
    check_cancelled()
    print(json.dumps(payload, ensure_ascii=False, allow_nan=False), flush=True)


def desktop_decision(catalog, context):
    from decision_v4 import SYSTEM
    from decision_desktop import with_plate_estimates
    context=with_plate_estimates(context)
    if "decision_state" in context:
        SYSTEM += (" 以 decision_state 的当前任务重审为准。objective=edits 先少改字段，clearance 先最大净距，mass 先低质量，同等取轻。"
                   "历史序号仅在本次有效，excluded 永不可接受，accept_id 是当前唯一允许的接收编号，非空仍需你显式确认。"
                   "comparisons_only 是跨层比较建议，可能有误差，不能据此拒绝候选。先对照实际超限项，P16 优先比较平台厚度与许可板材，"
                   "斜梯超限比较斜板，挠度超限比较布置及弦杆截面，质量冲突须联合核验。不允许执行与 option 不一致的文字建议。"
                   "固定门架余量和实际登临为不同要求，不得增设未要求的登临约束。")
    send({"kind":"llm_request", "system":SYSTEM+" 如有 reference_assembly_conflicts，优先比较无已知冲突的选项，并在选择涉及该冲突的截面时指出门架须改型复核。登临信息以桥面外缘作假设落点，负余量仅提示该参考点超出翻板范围，正余量不能证明可登临。若必须确认实际登临而缺少驻车落点或开度资料，应选 ASK。ACCEPT 仅表示接受研究初筛。临界净距请提示核对实测值。本轮仅可输出 permitted_actions 列出的动作，不要附加协议以外的字段。若已有合格修复方案且不再需要比较，请核对后显式 ACCEPT。","user":json.dumps(context,ensure_ascii=False)})
    start = time.perf_counter()
    answer = answers.get()
    check_cancelled()
    raw = answer["raw"]
    try:
        parsed=json.loads(raw)
    except (TypeError,ValueError):
        parsed=None
    return parsed, {"source": "desktop_ILlmService", "raw_response": raw,
                                  "latency_s": round(time.perf_counter()-start, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["search", "parser-prompt", "normalize-requirement", "adaptive-layout"])
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    request = json.loads(args.request.read_bytes())
    if args.stage == "adaptive-layout":
        from adaptive_layout import adaptive_layout
        result = adaptive_layout(request)
        result["trace_path"] = str(args.output)
    elif args.stage == "parser-prompt":
        result = {"system": build_parser_system_prompt()}
    elif args.stage == "normalize-requirement":
        audit = normalize_requirement(request["parsed"], request["text"], request.get("current_state"))
        result = audit["requirement"]
        result["contract_blocking_issues"] = audit["blocking_issues"]
        result["contract_warnings"] = audit["warnings"]
    else:
        # Private stream avoids holding the interpreter's stdin lock during shutdown.
        control = open(sys.stdin.fileno(), "r", encoding="utf-8", closefd=False)
        Thread(target=read_control, args=(control,), daemon=True).start()
        design = normalize_design(request["design"])
        # Restore the explicitly locked project material before enumerating the allowed candidates.
        # It comes from the task snapshot, never from a model-supplied option.
        required_plate=request.get("locked_original_plate")
        if required_plate:
            from section_materials import normalize_profile
            if "plate_material" not in request.get("hard_locks",[]) or "material_profile" not in design:
                raise ValueError("Original plate lock requires a project material profile")
            profile=dict(design["material_profile"],plate=required_plate)
            profile.pop("cards_sha256",None)
            design["material_profile"]=normalize_profile(profile)
        catalog = load_leak_free_catalog()
        b, h, t = design["chord_mm"]
        current = next((s for s in catalog if [s["chord_b_mm"], s["chord_h_mm"], s["chord_t_mm"]] == [b,h,t]
                        and s["web_t_mm"] == design["web_mm"] and s["col70_t_mm"] == design["col70_mm"]), None)
        if current is None:
            from run_step2_param_study import rect_section_props
            properties = rect_section_props(b, h, t)
            current = {"spec_id": "INITIAL", "label": "当前自定义截面", "chord_b_mm": b,
                       "chord_h_mm": h, "chord_t_mm": t, "web_t_mm": design["web_mm"],
                       "col70_t_mm": design["col70_mm"], "section_props": properties,
                       "cad_evidence_required": True}
            catalog.append(current)
        if design.get("material_profile"):
            catalog = [dict(item, material_profile=design["material_profile"]) for item in catalog]
        if design.get("topology_tag"):
            catalog = [dict(item, topology_tag=design["topology_tag"]) for item in catalog]
        if design.get("arm_delta_mm") or design.get("outline"):
            catalog = [dict(item, arm_delta_mm=design.get("arm_delta_mm", 0.),
                            outline=design.get("outline")) for item in catalog]
        from design_memory import ProjectEvidence
        bridge = BridgeCrossSectionInput(**design["bridge"])
        store = ProjectEvidence(args.output.parent.parent,request.get("memory_scope") or args.output.stem,bridge)
        result = run_joint_search(bridge, design["n1"], design["n2"],
            current["spec_id"], RUNS_ROOT / "shared_closed_loop", args.output.stem, desktop_decision,
            autonomous=True, desktop_guard=True, require_cad_copy=request.get("require_cad_copy") is True,
            decision_budget=request.get("decision_budget"),
            evaluation_budget=request.get("evaluation_budget", 7), mass_cap=request.get("mass_cap"),
            mass_waivable=request.get("mass_waivable", False), customer_text=request.get("customer_text", ""),
            progress=lambda text: send({"kind": "progress", "message": text}), candidate_catalog=catalog,
            mass_cap_mode=request.get("mass_cap_mode"), mass_cap_scope=request.get("mass_cap_scope"),
            evidence_store=store, replay_only=request.get("replay_only") is True,
            **search_controls(request,design),
            required_local_zones=request.get("required_local_zones"), require_local_check=bool(request.get("require_local_check", False)))
        summarize_decisions(result)
        result["trace_path"]=str(args.output)
    check_cancelled()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    send({"kind": "completed", "result_path": str(args.output)})


if __name__ == "__main__":
    try:
        main()
    except SearchCancelled:
        sys.exit(2)

