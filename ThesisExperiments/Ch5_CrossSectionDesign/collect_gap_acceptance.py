"""Recompute deliverable metrics from native evidence and the frozen paired benchmark."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path

from design_contract import joint_acceptance
from llm_closed_loop_engine import RUNS_ROOT

BASE = Path(__file__).resolve().parent


def read(path, default=None):
    return json.loads(path.read_bytes()) if path.is_file() else default


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path, rows):
    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer=csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def first_optimal(trajectory, reference_mass):
    return next((i+1 for i,r in enumerate(trajectory["evaluations"])
                 if r["feasible"] and r["mass_kg"] <= reference_mass+.01), None)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args=parser.parse_args()
    out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=True)
    benchmark=read(BASE/"step4_fair_search_results_v2.json", {"cases":[]})
    parser_result=read(BASE/"ablation1_shared_parser_results_v2.json", {})
    progress=read(out/"CAD任务进度.json", [])
    cad=[]
    for item in progress:
        if "design_file" not in item:
            cad.append(item)
            continue
        d=read(Path(item["design_file"]), {})
        physical_path=RUNS_ROOT/item["tag"]/"apdl_audit.json"
        physics=read(physical_path,{})
        audit=read(Path(item["audit_file"]),{})
        verdict=joint_acceptance(d,audit,physics)
        save(physical_path.parent/"joint_acceptance.json",verdict)
        cad.append({**item,**verdict,"section_part_count":len(audit.get("section_upgrades",[])),
                    "instances":audit.get("instances"), "feature_errors":len(audit.get("top_audit",{}).get("red_errors",[]))})
    save(out/"CAD_CAE联合核验.json",cad)

    references=[]
    trajectories=[]
    budgets=[]
    counterfactuals=[]
    for case in benchmark["cases"]:
        if "reference_best" not in case:
            continue
        ref=case["reference_best"]
        references.append({"task":case["id"],"reference_spec":ref["spec_id"],"mass_kg":ref["mass_kg"],
            "deflection_mm":ref["apdl_measured_webs"]["lc2_uytip_mm"],
            "limit_mm":ref["apdl_measured_webs"]["lim_cant_brep_mm"],
            "margin_mm":ref["apdl_measured_webs"]["cant_margin_mm"],
            "reference_candidates":len(case["reference_evaluations"])})
        for r in case["reference_evaluations"]:
            n,m=r["apdl_nominal"],r["apdl_measured_webs"]
            counterfactuals.append({"task":case["id"],"spec_id":r["spec_id"],
                "nominal_mass_kg":n["mass_suspended_kg"],"measured_mass_kg":m["mass_suspended_kg"],
                "nominal_deflection_mm":n["lc2_uytip_mm"],"measured_deflection_mm":m["lc2_uytip_mm"],
                "limit_mm":m["lim_cant_brep_mm"],"nominal_pass":n["overall_pass"],"measured_pass":m["overall_pass"]})
        for t in case["trajectories"]:
            trajectories.append({"task":case["id"],"policy":t["policy"],"run_label":t["seed"],
                "first_feasible_budget":t["first_feasible_evaluation"],
                "first_reference_optimal_budget":first_optimal(t,ref["mass_kg"]),
                "evaluated_candidates":t["candidate_evaluations"],"best_mass_kg":t["best"]["mass_kg"] if t["best"] else None,
                "reference_gap_percent":100*(t["best"]["mass_kg"]-ref["mass_kg"])/ref["mass_kg"] if t["best"] else None,
                "model_calls":t["model_calls"],"proposal_violations":len(t["proposal_violations"]),
                "physical_evaluation_requests":t["physical_evaluation_requests"],
                "new_native_solves":t["new_solver_runs"],"verified_cache_reads":t["cache_reads"],
                "status":t["status"]})
            for metric in t["budget_metrics"]:
                budgets.append({"task":case["id"],"policy":t["policy"],"run_label":t["seed"],**metric})
    write_csv(out/"固定布置规格库参考解.csv",references)
    write_csv(out/"公平搜索逐次指标.csv",trajectories)
    write_csv(out/"公平搜索预算曲线.csv",budgets)
    write_csv(out/"名义与实测截面对照.csv",counterfactuals)
    summary={"generated_at":datetime.now().isoformat(timespec="seconds"),
        "benchmark_complete":benchmark.get("completed",False),"cad_tasks_recorded":len(cad),
        "cad_correspondence_verified":sum(r.get("cad_cae_correspondence_verified",False) for r in cad),
        "cad_unreviewed_interferences":{r["task"]:r.get("cad",{}).get("interference_count") for r in cad},
        "reference_cases_complete":len(references),"paired_trajectories_complete":len(trajectories),
        "reference_evaluations":sum(len(c["reference_evaluations"]) for c in benchmark["cases"]),
        "nominal_pass_measured_fail":[r for r in counterfactuals if r["nominal_pass"] and not r["measured_pass"]],
        "reference_solutions":references}
    if parser_result.get("completed"):
        summary["shared_parser_comparison"]=parser_result["summary"]
        parser_rows=[]
        for c in parser_result["cases"]:
            for arm in ("rule","llm"):
                score=c[arm+"_score"]
                parser_rows.append({"case":c["id"],"arm":arm,
                    "numeric_field_differences":score["numeric_field_differences"],
                    "semantic_field_differences":score["semantic_field_differences"],
                    "all_fields_match":score["all_scored_fields_match"],
                    "solver_signature_match":score["solver_signature_match"],
                    "invented_required_values":score["invented_required_values"],
                    "field_difference_details":json.dumps(score["field_differences"],ensure_ascii=False)})
        write_csv(out/"当前解析器逐案对照.csv",parser_rows)
    save(out/"验收摘要.json",summary)
    manifest={}
    for name in ["design_contract.py","drawing_bom.py","drawing_bom_rules.json","design_search.py","closed_loop_runner.py","llm_closed_loop_engine.py",
        "run_section_design.py","run_gap_benchmark.py","build_parametric_apdl.py","envelope_solver.py",
        "step4_fair_search_protocol_v2.json","step4_fair_search_results_v2.json",
        "step3_goal_search_trace_v2.json","step5_multitask_results_v2.json",
        "run_shared_parser_benchmark.py","ablation1_shared_parser_protocol_v2.json","ablation1_shared_parser_results_v2.json"]:
        path=BASE/name
        if path.is_file(): manifest[name]=hashlib.sha256(path.read_bytes()).hexdigest()
    save(out/"源文件与结果SHA256.json",manifest)

    lines=["# 智能设计缺口修复与验证报告", "", "本报告由原始日志与当前验收函数重新计算。未完成运行不会计为通过。", "",
        "> 2026-12-10装配复核：用户指出生成车体存在穿模及构件位置异常。旧版尺寸回读与特征检查不能证明装配正确；已增加全实例位置证据的强制要求。此前生成的CAD结果暂停用于证明正确装配，当前联合通过数以新增校核后的状态为准。", "",
        "## 已实现的修改", "",
        "1. 桌面入口、命令行和论文实验共用需求单位换算、候选评价、LLM反馈搜索与设计冻结逻辑。1.6吨按标准重力换算为15.69064 kN，原模型响应保留。",
        "2. 每个候选均做名义截面和实测斜腹杆截面两次有限元评价，以实测截面的全工况结论和悬吊车体质量判断最终力学可行性。",
        "3. CAD验收逐项核对设计哈希、布置、截面尺寸、隔离引用、保存后重开回读和三类实体内腔，并强制要求全实例放置检查及四类固定构件二维BOM数量证据；联合验收还校对有限元实际载荷、材料、上下弦、壁厚及模态/疲劳设置。",
        "4. 错轨距、擅自改布置、重复规格、无证据接受和虚假无解声明会被拦截，并记录实际发生次数。没有当前CAD证据时只报告力学合格。",
        "5. 公平对照采用同一初始S0、同一规格库、同一力学校核和最多7个候选预算；另穷举规格库计算参考解。新增原生求解数与验证缓存读取数分别记录。", "",
        "## 运行状态", "",
        f"固定布置参考算例已完成 {len(references)}/5，搜索轨迹完成 {len(trajectories)}/35；公平试验完整结束标记：{benchmark.get('completed',False)}。",
        f"CAD任务已有 {len(cad)} 项结束记录，其中 {summary['cad_correspondence_verified']} 项通过参数对应核验。同一任务的旧版与修复版分别留档，不计为新增独立案例。", "",
        "| CAD任务 | 回读零件数 | 装配实例 | 干涉项数 | 当前结论 |", "|---|---:|---:|---:|---|"]
    for r in cad:
        lines.append(f"| {r['task']} | {r.get('section_part_count','待核')} | {r.get('instances','待核')} | {r.get('cad',{}).get('interference_count','待核')} | {r.get('status','失败')} |")
    lines.append("")
    for r in cad:
        if r.get("cad",{}).get("issues"):
            lines.append(r["task"]+" 未通过项："+"、".join(r["cad"]["issues"])+"。\n")
    lines += ["装配修复原因、原生位置证据和剩余节点问题见[CAD装配修复报告](CAD装配修复报告.md)。", ""]
    lines += ["", "## 相同预算下的实测截面参考解", "", "| 算例 | 最轻规格 | 悬吊车体质量/kg | 悬臂挠度/mm | 限值/mm | 余量/mm |", "|---|---|---:|---:|---:|---:|"]
    for r in references:
        lines.append(f"| {r['task']} | {r['reference_spec']} | {r['mass_kg']:.2f} | {r['deflection_mm']:.3f} | {r['limit_mm']:.3f} | {r['margin_mm']:.3f} |")
    lines += ["", "| 算例 | 顺序搜索首次达到参考解的预算 | LLM各次预算 | LLM最终相对参考解差距/% |", "|---|---:|---|---|"]
    for r in references:
        group=[t for t in trajectories if t["task"]==r["task"]]
        rule=next((t for t in group if t["policy"]=="ascending_catalogue"),{})
        llms=[t for t in group if t["policy"]=="llm"]
        lines.append(f"| {r['task']} | {rule.get('first_reference_optimal_budget','运行中')} | "+", ".join(str(t['first_reference_optimal_budget']) for t in llms)+" | "+", ".join(f"{t['reference_gap_percent']:.3f}" if t['reference_gap_percent'] is not None else '无合格解' for t in llms)+" |")
    if parser_result.get("completed"):
        lines += ["", "## 当前桌面解析器的单变量对照", "",
            "采用同一10条已展示构造文本、同一单位后处理和同一几何求解器。修正了旧参考中1.5吨被上调为15 kN、未给风嘴高度却填入默认值、风嘴检修被额外扩展为腹板检修的问题；参考与评分规则单独冻结。", "",
            "| 方法 | 全部评分字段一致/10 | 求解状态与推荐布置一致/10 | 数值字段差异数 | 语义字段差异数 | 编造缺失数值数 |", "|---|---:|---:|---:|---:|---:|"]
        for arm,label in [("rule","现有规则解析器"),("llm","桌面共用大模型解析器")]:
            r=parser_result["summary"][arm]
            lines.append(f"| {label} | {r['all_scored_fields_match_cases']} | {r['solver_signature_match_cases']} | {r['numeric_field_differences']} | {r['semantic_field_differences']} | {r['invented_required_values']} |")
        lines += ["", "大模型未达到全字段完全可靠：NL-03遗漏hard_locks，另有数项soft_mass_waivable输出null而参考为false。后者在当前控制器中都表现为不允许豁免，但仍按冻结的严格字段评分保留差异，没有事后改分。固定轨距由几何求解器依据rail_mode及实际轨距执行，不能因模型未列出hard_locks而自动解锁。",
            "数值字段和检修范围的改进可作为这10条文本中的需求理解证据；单次调用、小规模已展示文本不支持稳定泛化或模型优越性推断。当前不是独立工程师时间测量，字段差异数也不能换算成人工节省时间。"]
    lines += ["", "## 论文中可以成立的结论与边界", "",
        "- 参考解仅覆盖给定布置与冻结的7种规格，不代表全部可行布置或连续尺寸空间的全局最优。几何求解器支持的布置范围也不等于已经完成了所有原生CAD变型验证。",
        "- 检测到干涉时，CAD–CAE参数对应通过仍不等于可制造性或装配工程验收通过。不能用旧模型的干涉数直接替代当前方案，也不能把数量相近解释为没有新增碰撞。",
        "- 本轮CAD对应核验覆盖几何布置参数、截面、持久化回读及隔离引用；未把CAD原生材料元数据一致性计为已验证。局部支撑坐标修正未另建APDL节点/连接映射算例，既有整体力学记录不能替代修复节点的局部验证。二维桥车净空初筛与三维车体内部干涉也属于不同检查对象。",
        "- 表中的质量统一采用实测截面有限元悬吊车体质量。整装CAD体积乘钢密度属于不同边界；原图纸混合材料4473 kg与4500 kg对比也不能用于校准本轮Q355B模型。",
        "- 搜索前建立了共享有限元参考库，因此不能用缓存命中后的墙钟耗时宣称求解加速。主要比较相同候选预算下的成功率、参考解差距、首次可行与首次达到参考解的预算。",
        "- 顺序规则在前缀预算已找到同一解时，不能把它后续穷举而LLM提前停止的次数差异直接归因于智能增益。",
        "- 净距150 mm、人工可达3300 mm及模态1 Hz等属于当前冻结试验使用的工程判据，不能仅因它们写进程序便统称为已核验规范条款。本轮结果不是整机规范符合性认证。",
        "- 提示词已经包含检修覆盖方向、截面升级规律和装配经验等工程先验；所得效果不能归因于大模型自主发现了这些规律。历史提示中的稳健一词在本轮仅表示实测截面模型通过，不代表制造误差、载荷不确定性或可靠度分析。T4仅有0.084 mm确定性挠度余量，不能称为具有充分稳健储备。",
        "- 三次LLM运行是同一提示和配置下的重复调用，标签17/43/89只用于轨迹配对，并非对远端模型随机种子的控制。这里只作描述性比较，不作小样本显著性推断。",
        "- 五项任务均为已展示过的构造工况，适合验证功能与方法差异；当前不提供严格独立测试集的泛化结论。",
        "- 尚无不同大模型的同任务公平比较，不能据此宣称GPT最优。论文可把当前模型作为实现载体，报告实际版本、配置与适用限制。若将模型选择列为研究结论，仍需另做对照。", "",
        "建议论文把智能设计的作用写成：在明确的研究对象和受约束候选空间内，通过需求理解与有限元反馈提出下一步设计修改，再由确定性求解器和原生模型证据决定是否接受。是否优于规则搜索，应以本轮公平结果逐项判断，不能预设。", "",
        "## 复核材料", "",
        "WPF实际入口验证、CAD_CAE联合核验、逐次搜索CSV、预算曲线CSV、名义与实测截面对照CSV及SHA256清单均与本报告同目录。桌面入口检查使用真实配置的大模型与统一校核，CAD适配器在该项界面检查中为测试替身；原生CAD证据由独立批量任务提供。", ""]
    (out/"修复与验证报告.md").write_text("\n".join(lines),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False))


if __name__ == "__main__":
    main()
