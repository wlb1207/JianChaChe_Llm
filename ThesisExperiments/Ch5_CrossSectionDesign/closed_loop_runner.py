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
from closed_loop_protocol import INPUT_INCOMPLETE, refusal, run_review_revise_request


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


def search_catalog(design, request):
    """Keep the original benchmark menu by default. An explicit spec_ids list selects the larger menu."""
    import design_space_contract as space
    from portal_interface import offset_for
    from section_library import library
    from section_materials import material_limits
    catalog = load_leak_free_catalog()
    dims = (*design["chord_mm"],design["web_mm"],design["col70_mm"])
    options = request.get("spec_ids")
    if options is not None:
        extra = library()
        menu = {s["spec_id"]:s for s in catalog}
        if (not isinstance(options,list) or not options or not all(isinstance(k,str) and
                (k in menu or k in extra or k=="INITIAL") for k in options) or len(set(options))!=len(options)):
            raise ValueError("Choose distinct section IDs from the design-space catalogue")
        catalog = [menu[k] if k in menu else dict(spec_id=k,label=k,cad_evidence_required=True,
                   **dict(zip(space.DIM_KEYS,dims if k=="INITIAL" else extra[k]))) for k in options]
    def dimensions(s):
        return tuple(s[k] for k in space.DIM_KEYS)
    current = next((s for s in catalog if dimensions(s)==dims),None)
    if current is None:
        if options is not None:
            raise ValueError("Include the current section in spec_ids (INITIAL for a custom input)")
        current = dict(spec_id="INITIAL",label="当前自定义截面",cad_evidence_required=True,
                       **dict(zip(space.DIM_KEYS,dims)))
        catalog.append(current)
    profile = design.get("material_profile")
    card = material_limits(profile)["zones"]["truss"]
    linked = request.get("link_portal7",bool(design.get("portal7_offset_mm") or options))
    if type(linked) is not bool or (not linked and design.get("portal7_offset_mm")):
        raise ValueError("Inconsistent frozen portal shift")
    for item in catalog:
        for key in ("material_profile","topology_tag","custom_outer_flat_mm","arm_delta_mm","outline"):
            if key in design:
                item[key]=design[key]
        b,h,t,_,_=dimensions(item)
        if linked and not design.get("custom_outer_flat_mm"):
            item["portal7_offset_mm"]=offset_for(h)
        if item is current and item.get("portal7_offset_mm",0.)!=design.get("portal7_offset_mm",0.):
            raise ValueError("Portal linkage must be frozen before comparing a shifted baseline")
        if options is not None or item["spec_id"]=="INITIAL" or linked:
            item["require_section_screen"]=True
        area=b*h-(b-2*t)*(h-2*t)
        inertia=(b*h**3-(b-2*t)*(h-2*t)**3)/12.
        item.update(chord_area_mm2=area, chord_linear_mass_kg_m=area*card["density_kg_m3"]*1.e-6,
                    chord_Ix_cm4=inertia/1.e4,chord_Wx_cm3=2*inertia/h/1000.,
                    b0_over_t=(max(b,h)-2*t)/t)
    return catalog,current["spec_id"]


def review_payload(blob):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Conflicting review fields")
        return obj

    def invalid_number(_):
        raise ValueError("Non-finite review field")

    try:
        request = json.loads(blob, object_pairs_hook=unique, parse_constant=invalid_number)
        json.dumps(request, allow_nan=False)
    except (ValueError, UnicodeError):
        return refusal(INPUT_INCOMPLETE, reason="Malformed or conflicting review fields")
    return run_review_revise_request(request)


def preflight(request):
    """Read-only WPF preview. No model, solver, project database or CAD write."""
    from closed_loop_protocol import BudgetLedger, clean_route, validate_topology_proposal
    from wave2e_geometry import stair_linkage
    try:
        design = normalize_design(request["design"])
        budget = BudgetLedger(**request["budget"])
        proposal = validate_topology_proposal(request["proposal"], request["hard_locks"],
                                              candidate=design, ledger=budget)
        if not proposal["ok"]:
            return refusal(proposal["error_code"], budget=budget.snapshot(), lock=proposal.get("hard_lock"))
        candidate = normalize_design(proposal["design"])
        route = clean_route(candidate)
        return dict(status="PREFLIGHT_ONLY", concept_scope="APDL_CONCEPT",
                    budget=budget.snapshot(), hard_lock=proposal["hard_lock"], ood_gate=route,
                    stairs=stair_linkage(candidate["arm_angle_deg"]), design=candidate,
                    cad_verified_domain=False, engineering_release=False, new_solver_runs=0)
    except (KeyError, ValueError, TypeError, IndexError, ArithmeticError, OSError, AttributeError):
        return refusal(INPUT_INCOMPLETE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["search", "parser-prompt", "normalize-requirement", "adaptive-layout", "review-revise", "preflight"])
    parser.add_argument("--request", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--stdio", action="store_true")
    args = parser.parse_args()
    if args.stdio:
        if args.stage not in ("review-revise", "preflight") or args.request or args.output:
            parser.error("--stdio requires review-revise or preflight")
        raw = sys.stdin.buffer.readline()
        result = review_payload(raw) if args.stage == "review-revise" else preflight(json.loads(raw))
        send({"kind": "review_result", "result": result})
        return
    if args.stage == "preflight":
        parser.error("preflight requires --stdio")
    if not args.request or not args.output:
        parser.error("--request and --output are required for file transport")
    blob = args.request.read_bytes()
    request = {} if args.stage == "review-revise" else json.loads(blob)
    if args.stage == "review-revise":
        # Rebind and re-audit the revised case. Never accept caller-supplied solve flags.
        result = review_payload(blob)
        result["trace_path"] = str(args.output)
    elif args.stage == "adaptive-layout":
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
        catalog, current_id = search_catalog(design,request)
        from design_memory import ProjectEvidence
        bridge = BridgeCrossSectionInput(**design["bridge"])
        store = ProjectEvidence(args.output.parent.parent,request.get("memory_scope") or args.output.stem,bridge)
        result = run_joint_search(bridge, design["n1"], design["n2"],
            current_id, RUNS_ROOT / "shared_closed_loop", args.output.stem, desktop_decision,
            knowledge_stores=request.get("knowledge_stores"),
            autonomous=True, desktop_guard=True, require_cad_copy=request.get("require_cad_copy") is True,
            decision_budget=request.get("decision_budget"),
            evaluation_budget=request.get("evaluation_budget", 7), mass_cap=request.get("mass_cap"),
            revision_budget=request.get("revision_budget"),
            hard_lock_values=request.get("hard_lock_values", request["hard_locks"] if isinstance(request.get("hard_locks"),dict) else None),
            mass_waivable=request.get("mass_waivable", False), customer_text=request.get("customer_text", ""),
            progress=lambda text: send({"kind": "progress", "message": text}), candidate_catalog=catalog,
            mass_cap_mode=request.get("mass_cap_mode"), mass_cap_scope=request.get("mass_cap_scope"),
            evidence_store=store, replay_only=request.get("replay_only") is True,
            **search_controls(request,design),
            required_local_zones=request.get("required_local_zones"), require_local_check=bool(request.get("require_local_check", False)))
        # Early lock refusals still carry the desktop's normal empty trace shape.
        result.setdefault("design_memory", dict(restored=0, discarded=0, newly_evaluated=0, states=[]))
        for key in ("effects", "proposal_violations", "decisions"):
            result.setdefault(key, [])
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
