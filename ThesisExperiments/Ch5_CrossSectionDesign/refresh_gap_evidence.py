"""Refresh derived evidence and labels without changing any recorded LLM response or FEA metric."""
from datetime import datetime
import json
from pathlib import Path
from design_contract import find_joint_evidence, freeze_design
from llm_closed_loop_engine import RUNS_ROOT
BASE=Path(__file__).resolve().parent


def main():
    stamp=datetime.now().isoformat(timespec="seconds")
    p=BASE/"step3_goal_search_trace_v2.json"
    if p.is_file():
        d=json.loads(p.read_bytes())
        shared=d["stage3_shared_search"]
        if shared.get("best"):
            shared["frozen_design"]=freeze_design(shared["frozen_design"]["payload"],RUNS_ROOT/"section_designs")
            d["stage4_joint_cad_cae_acceptance"]=find_joint_evidence(shared["frozen_design"]["payload"],RUNS_ROOT)
        stage=d["stage2_geometry_2d_filtering"]
        stage["rejected_breakdown"]=None
        for c in stage["feasible_candidates_ranked_by_mass"]:
            c.pop("cad_core_verified_tier",None)
            c["cad_status"]="AWAITING_CURRENT_ASSEMBLY_EVIDENCE"
        d["evidence_refreshed_at"]=stamp
        d["derived_metadata_notes"]=["Rejected-reason breakdown omitted because the solver does not export all rejected records.",
            "Index-range membership does not prove native CAD validation; current matching evidence is in stage4."]
        p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding="utf-8")
    p=BASE/"step5_multitask_results_v2.json"
    if p.is_file():
        d=json.loads(p.read_bytes())
        for task in d["tasks"]:
            task["task_id"]=task["task_id"].replace("UNSEEN","CONSTRUCTED")
            if "unseen_holdout_bridge" in task:
                task["new_constructed_case"]=task.pop("unseen_holdout_bridge")
            for key in ("category","bridge_provenance"):
                if key in task:
                    task[key]=task[key].replace("全新留出未见断面","构造断面").replace("未参与任何开发调试","已用于先前功能演示，不属于独立留出集").replace("未参与调试","已用于先前功能演示")
            task["validation_role"]="构造工况功能验证，独立泛化需另行冻结测试集"
            mechanics=task.get("mechanics_loop") or task.get("layer2_mechanics_repair")
            if mechanics is None and "phase_a_soffit_only" in task:
                mechanics=task["phase_a_soffit_only"]["mechanics_loop"]
            if mechanics:
                trace=mechanics["shared_controller_trace"]
                if trace.get("best"):
                    trace["frozen_design"]=freeze_design(trace["frozen_design"]["payload"],RUNS_ROOT/"section_designs")
                    evidence=find_joint_evidence(trace["frozen_design"]["payload"],RUNS_ROOT)
                    mechanics["joint_evidence"]=evidence
                    task["summary"]["joint_evidence_status"]=evidence["status"]
            if "phase_b_added_web_wing" in task:
                phase=task["phase_b_added_web_wing"]
                task["summary"]["scope_update_status"]=phase.get("geometry_2d",{}).get("status",phase.get("solver_status"))
            if task["task_id"].startswith("T6"):
                geometry=task["geometry_2d"]
                action=task["llm_rejection_report"]["decision"].get("action")
                task["summary"]={"deterministic_status":geometry["status"],
                    "evaluated_layouts":geometry["evaluated_total"],"feasible_layouts":geometry["feasible_count"],
                    "model_action":action,"final_verdict":"DECLARED_TEMPLATE_INFEASIBLE" if action=="DECLARE_INFEASIBLE" else "MODEL_DIAGNOSIS_MISMATCH",
                    "scope":"No feasible solution in the current indexed template and declared constraints; not a proof over all vehicle types."}
            if "linked_joint_evidence" in task:
                latest=json.loads((BASE/"step3_goal_search_trace_v2.json").read_bytes())
                task["linked_joint_evidence"]=latest["stage4_joint_cad_cae_acceptance"]
        d["evidence_refreshed_at"]=stamp
        d["derived_metadata_notes"]=["Constructed-case provenance labels corrected; these tasks were previously demonstrated and are not an independent holdout.",
            "Numeric dimension representations canonicalized before hashing. Only derived metadata and current CAD evidence refreshed; raw LLM replies and native FEA values are unchanged."]
        p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Refreshed current CAD evidence and derived metadata")


if __name__=="__main__":
    main()
