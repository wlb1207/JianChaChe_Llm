"""Paired, fixed-layout finite-catalogue benchmark with a separately computed FEA reference."""
from dataclasses import asdict
from datetime import datetime
import hashlib
import json
from pathlib import Path

from design_contract import normalize_requirement_load
from design_search import evaluate_candidate, run_search
from llm_closed_loop_engine import (RUNS_ROOT, build_bridge_from_parsed, build_repair_system_prompt,
                                    llm_propose_decision, load_leak_free_catalog)

BASE = Path(__file__).resolve().parent
RESULT = BASE / "step4_fair_search_results_v2.json"


def save(result):
    temp = RESULT.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(RESULT)


def cases():
    tasks = json.loads((BASE / "step5_multitask_results.json").read_bytes())["tasks"]
    step3 = json.loads((BASE / "step3_goal_search_trace.json").read_bytes())
    definitions = [
        ("T4", tasks[3]["llm_parse"]["parsed"], tasks[3]["customer_input"], 4, 6),
        ("T2", step3["stage1_live_llm_requirement_parsing"]["turn1_llm_parsed"],
         step3["stage1_live_llm_requirement_parsing"]["turn0_customer_input"], 4, 6),
        ("T3A", tasks[2]["phase_a_soffit_only"]["llm_parse"]["parsed"],
         tasks[2]["phase_a_soffit_only"]["customer_input"], 5, 6),
        ("T1", tasks[0]["llm_parse"]["parsed"], tasks[0]["customer_input"], 3, 4),
        ("T5", normalize_requirement_load(tasks[4]["turn1_completed"]["llm_parse"],
         tasks[4]["turn1_completed"]["reply"]), tasks[4]["turn0_incomplete"]["input"] + tasks[4]["turn1_completed"]["reply"], 4, 4),
    ]
    return [{"id": name, "parsed": parsed, "text": text, "n1": n1, "n2": n2}
            for name, parsed, text, n1, n2 in definitions]


def budget_metrics(trajectory, reference):
    rows = []
    for budget in (1, 2, 3, 4, 5, 6, 7):
        feasible = [r for r in trajectory["evaluations"][:budget] if r["feasible"]]
        best = min((r["mass_kg"] for r in feasible), default=None)
        rows.append({"budget_candidates": budget, "success": best is not None, "best_mass_kg": best,
                     "gap_percent": 100*(best-reference)/reference if best is not None else None})
    return rows


def main():
    catalog = load_leak_free_catalog()
    definitions = cases()
    prompt = build_repair_system_prompt(catalog)
    protocol = {"created": datetime.now().isoformat(timespec="seconds"),
                "scope": "FIXED_LAYOUT_FINITE_CATALOGUE_MEASURED_SECTION_FEA",
                "dataset_role": "Previously demonstrated cases, paired method validation; external generalization requires independent data",
                "cases": definitions, "catalog": catalog, "prompt": prompt,
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "seeds": [17, 43, 89], "policies": ["ascending_catalogue", "random", "llm"],
                "candidate_budget": 7, "physical_evaluations_per_candidate": 2,
                "mass_basis": "Measured-section suspended-body FEA mass", "cad_scope": "FEA reference; final assembly evidence is audited separately"}
    path = BASE / "step4_fair_search_protocol_v2.json"
    if not path.exists():
        path.write_text(json.dumps(protocol, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        existing = json.loads(path.read_bytes())
        for key in ("cases", "catalog", "prompt_sha256", "seeds", "policies", "candidate_budget"):
            if existing[key] != protocol[key]:
                raise ValueError(f"Frozen benchmark protocol changed: {key}")
    result = json.loads(RESULT.read_bytes()) if RESULT.exists() else {"protocol_file":str(path), "cases":[]}
    run_root = RUNS_ROOT / "gap_benchmark"
    for definition in definitions:
        ident = definition["id"]
        case = next((c for c in result["cases"] if c["id"] == ident), None)
        if case is None:
            case = {"id":ident, "reference_evaluations":[], "trajectories":[]}
            result["cases"].append(case)
        bridge = build_bridge_from_parsed(ident, definition["parsed"])
        print("CASE", ident, flush=True)
        for spec in catalog:
            if any(r["spec_id"] == spec["spec_id"] for r in case["reference_evaluations"]):
                continue
            evaluated = evaluate_candidate(bridge, definition["n1"], definition["n2"], spec,
                run_root, f"reference_{ident}_{spec['spec_id']}")
            cap = definition["parsed"].get("soft_mass_cap_kg")
            allowed = definition["parsed"].get("soft_mass_waivable", False)
            evaluated["feasible"] = evaluated["mechanics_pass"] and (cap is None or allowed or evaluated["mass_kg"] <= cap)
            case["reference_evaluations"].append(evaluated)
            save(result)
        reference = min((r for r in case["reference_evaluations"] if r["feasible"]), key=lambda r:r["mass_kg"])
        case["reference_best"] = reference
        for policy in protocol["policies"]:
            for seed in protocol["seeds"]:
                if policy == "ascending_catalogue" and seed != protocol["seeds"][0]:
                    continue
                if any(t["policy"]==policy and t["seed"]==seed for t in case["trajectories"]):
                    continue
                print("SEARCH",ident,policy,seed,flush=True)
                trajectory = run_search(bridge, definition["n1"], definition["n2"], "S0", run_root,
                    f"{ident}_{policy}_{seed}", llm_propose_decision if policy=="llm" else None,
                    policy=policy, seed=seed, evaluation_budget=7, customer_text=definition["text"],
                    mass_cap=definition["parsed"].get("soft_mass_cap_kg"),
                    mass_waivable=definition["parsed"].get("soft_mass_waivable",False))
                trajectory["seed"] = seed
                trajectory["budget_metrics"] = budget_metrics(trajectory,reference["mass_kg"])
                case["trajectories"].append(trajectory)
                save(result)
    result["completed"] = True
    save(result)
    print("BENCHMARK_COMPLETE",flush=True)


if __name__ == "__main__":
    main()
