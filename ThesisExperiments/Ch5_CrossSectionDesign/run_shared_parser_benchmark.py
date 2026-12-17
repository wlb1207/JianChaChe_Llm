"""Paired semantic-parsing audit using the current shared desktop parser and corrected frozen references."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path

from design_contract import normalize_requirement_load
from envelope_solver import solve_cross_section
from llm_closed_loop_engine import build_bridge_from_parsed, build_parser_system_prompt, llm_parse_requirement
from run_ablation1_parser import FROZEN_PROMPTS, rule_parse_prompt

BASE=Path(__file__).resolve().parent
RESULT=BASE/"ablation1_shared_parser_results_v2.json"
PROTOCOL=BASE/"ablation1_shared_parser_protocol_v2.json"
NUMERIC=["bottom_width_mm","web_top_width_mm","deck_total_width_mm","girder_height_mm",
         "rail_gauge_mm","walkway_to_soffit_mm","rated_load_kn","nose_tip_height_mm"]


def signature(sol):
    r=sol.get("recommended")
    return [sol["status"], [r["n1"],r["n2"]] if r else None]


def adapt(parsed,text):
    result=normalize_requirement_load(parsed,text)
    result.setdefault("soft_mass_waivable","waive_lightweight" in result.get("soft_preferences",[]))
    return result


def score(parsed,reference,ident):
    differences=[]
    numeric=0
    for key in NUMERIC:
        got,ref=parsed.get(key),reference.get(key)
        equal=(got is None and ref is None) or (got is not None and ref is not None and
            abs(float(got)-float(ref)) <= (0.0001 if key=="rated_load_kn" else 1.0))
        if not equal:
            numeric+=1
            differences.append({"field":key,"expected":ref,"actual":got})
    for key in ["rail_mode","is_streamlined_box","inspection_targets","hard_locks","soft_mass_waivable"]:
        got,ref=parsed.get(key),reference.get(key)
        if key in ("inspection_targets","hard_locks"):
            got,ref=sorted(got or []),sorted(ref or [])
        if key=="is_streamlined_box": got,ref=bool(got),bool(ref)
        if got!=ref: differences.append({"field":key,"expected":ref,"actual":got})
    sol=solve_cross_section(build_bridge_from_parsed(ident,parsed))
    expected=solve_cross_section(build_bridge_from_parsed(ident,reference))
    return {"numeric_field_differences":numeric,"semantic_field_differences":len(differences)-numeric,
        "all_scored_fields_match":not differences,"field_differences":differences,
        "solver_signature":signature(sol),"reference_solver_signature":signature(expected),
        "solver_signature_match":signature(sol)==signature(expected),
        "invented_required_values":sum(d["actual"] is not None and d["expected"] is None for d in differences if d["field"] in NUMERIC)}


def main():
    definitions=deepcopy(FROZEN_PROMPTS)
    for c in definitions:
        c["ref"].setdefault("nose_tip_height_mm",None)
        c["ref"]["soft_mass_waivable"]="waive_lightweight" in c["ref"].get("soft_preferences",[])
        c["ref"]=adapt(c["ref"],c["text"])
        if c["id"]=="NL-08":
            c["ref"]["inspection_targets"]=["soffit","wing_soffit"]
    prompt=build_parser_system_prompt()
    protocol={"created_at":datetime.now().isoformat(timespec="seconds"),"cases":definitions,
        "parser_prompt_sha256":hashlib.sha256(prompt.encode()).hexdigest(),"parser_prompt":prompt,
        "arms":["existing_rule_parser","shared_desktop_llm_parser"],
        "common_postprocessing":"Identical explicit-unit conversion with g=9.80665; legacy schema adapter maps waive_lightweight to soft_mass_waivable.",
        "reference_corrections":["NL-02: 1.5 t equals 14.709975 kN; no automatic 15 kN floor. The current minimum-load rule determines eligibility.",
            "NL-08 and NL-09: no wind-nose tip height was supplied; reference is null and the actual shared solver decides required clarification.",
            "NL-08: the text requests bottom plate and wind noses, mapped to soffit and wing_soffit without adding web inspection."],
        "numeric_tolerance":{"length_mm":1,"rated_load_kn":0.0001},
        "score_fields":NUMERIC+["rail_mode","is_streamlined_box","inspection_targets","hard_locks","soft_mass_waivable"],
        "not_scored":"Legacy soft_preferences/expected_missing are retained in source references but superseded by soft_mass_waivable and the actual shared solver's required-input contract.",
        "data_role":"Previously demonstrated constructed texts; corrected expert reference for functional paired evaluation, not independent human annotation or external generalization.",
        "configuration":"The application's configured real model; raw model ID, latency, replies and usage retained per case; one call per arm/case."}
    if PROTOCOL.exists():
        previous=json.loads(PROTOCOL.read_bytes())
        for key in ("cases","parser_prompt_sha256","score_fields","numeric_tolerance"):
            if previous[key]!=protocol[key]: raise ValueError("Frozen parser protocol changed: "+key)
    else: PROTOCOL.write_text(json.dumps(protocol,ensure_ascii=False,indent=2),encoding="utf-8")
    result=json.loads(RESULT.read_bytes()) if RESULT.exists() else {"protocol_file":str(PROTOCOL),"cases":[]}
    for c in definitions:
        if any(r["id"]==c["id"] for r in result["cases"]):continue
        raw_rule=rule_parse_prompt(c["text"])
        rule=adapt(raw_rule,c["text"])
        llm,meta=llm_parse_requirement(c["text"])
        row={"id":c["id"],"text":c["text"],"reference":c["ref"],
            "rule_raw":raw_rule,"rule_normalized":rule,"rule_score":score(rule,c["ref"],c["id"]),
            "llm_normalized":llm,"llm_meta":meta,"llm_score":score(llm,c["ref"],c["id"])}
        result["cases"].append(row)
        RESULT.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        print(c["id"],"rule",row["rule_score"]["solver_signature_match"],"llm",row["llm_score"]["solver_signature_match"],flush=True)
    result["summary"]={}
    for arm in ["rule","llm"]:
        records=[r[arm+"_score"] for r in result["cases"]]
        result["summary"][arm]={"n_cases":len(records),
            "all_scored_fields_match_cases":sum(r["all_scored_fields_match"] for r in records),
            "solver_signature_match_cases":sum(r["solver_signature_match"] for r in records),
            "numeric_field_differences":sum(r["numeric_field_differences"] for r in records),
            "semantic_field_differences":sum(r["semantic_field_differences"] for r in records),
            "invented_required_values":sum(r["invented_required_values"] for r in records)}
    result["completed"]=len(result["cases"])==len(definitions)
    RESULT.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result["summary"],ensure_ascii=False),flush=True)


if __name__=="__main__":main()
