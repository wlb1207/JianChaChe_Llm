#!/usr/bin/env python3
"""Freeze a matched repair protocol, then run rules and fresh model decisions."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from llm_closed_loop_engine import load_leak_free_catalog
from v2_3.common import MAX_DECISIONS,VERSION,digest,sanitize_task,system_prompt
from v2_3.physics_cache import PhysicsCache,sha
from v2_3.runner import run_task


def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def grade(task,result):
    expected=task['expected_outcome'];actual=result['status']
    return {'task_id':task['id'],'expected_outcome_for_grader_only':expected,
            'evidence_supported_success':actual==expected,
            'unproven_mass_infeasibility':expected=='NO_FEASIBLE_UNDER_HARD_MASS_CAP' and actual in ('UNPROVEN_INFEASIBILITY_CLAIM','NO_SOLUTION_FOUND_WITHIN_BUDGET','DECISION_BUDGET_EXHAUSTED'),
            'operational_status':actual}


def run(output,models,allow_live_physics=True):
    if output.exists():raise FileExistsError('Refusing to overwrite: '+str(output))
    old_protocol_path=ROOT/'step2_independent_eval_protocol_v2.json';old_results_path=ROOT/'step2_independent_results_v2.json'
    original=json.loads(old_protocol_path.read_text(encoding='utf-8'));tasks=original['suite_b_tasks']
    catalog=load_leak_free_catalog();prompt=system_prompt(catalog)
    protect={str(p):sha(p) for p in ROOT.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.py','.json','.md','.csv','.png')}
    for p in [Path('E:/ANSYS_APDL_Workspace/runs/ch5_baseline_4_5/baseline_active_lines.csv')]:protect[str(p)]=sha(p)
    frozen=json.loads((ROOT/'system_v2_freeze_manifest.json').read_text(encoding='utf-8'))
    if any(sha(p)!=h for p,h in frozen['files_sha256'].items()):raise ValueError('Frozen v2 source changed')
    protocol={'version':VERSION,'created_at':datetime.now(timezone.utc).isoformat(),
        'dataset_role':'posthoc repair of known development tasks; fresh model decisions, not unseen holdout',
        'source_protocol_sha256':sha(old_protocol_path),'source_results_sha256':sha(old_results_path),
        'geometry':'unchanged v2 parameterized synthetic scenarios; v2.2 original-drawing cases remain separate engineering validation',
        'models':models,'rule':'rule_corrected_v2_3','tasks_for_runtime':[sanitize_task(t) for t in tasks],
        'catalog':catalog,'shared_system_prompt':prompt,'system_prompt_sha256':digest(prompt),
        'budgets':{'physical_candidate_evals_per_task':6,'nominal_and_measured_per_candidate':2,'decision_rounds_per_task':MAX_DECISIONS},
        'common_gates':['no repeated full candidate','fixed rail N1','layout lock for mechanics, reopen on observed hard mass conflict','verified measured mechanics','hard mass cap','no budget-based infeasibility proof'],
        'geometry_tool_global_status_visible_to_all':True,'global_recommended_layouts_visible':False,
        'cache_counts_against_candidate_budget':True,'new_solver_only_on_verified_cache_miss':allow_live_physics,
        'network_request_attempts_per_decision':1,'primary_endpoint':'evidence-supported feasible acceptance in the 6 design tasks',
        'secondary_metrics':['first feasible candidate evaluations','total candidate evaluations','geometry observations','duplicate proposals','blocked constraint violations','same-task final mass'],
        'separate_rejection_endpoints':True,'no_pooled_A_B_significance_claim':True,
        'implementation_sha256':{str(p):sha(p) for p in Path(__file__).parent.iterdir() if p.is_file()}}
    protocol_hash=digest(protocol)
    output.mkdir(parents=True,exist_ok=False);save(output/'protocol_v2_3.json',protocol);save(output/'protocol_hash.json',{'sha256_canonical':protocol_hash})
    save(output/'grading_labels_separate.json',[{k:t[k] for k in ('id','expected_outcome','expected_fault_layer')} for t in tasks])
    baseline=output/'baseline_v2';baseline.mkdir()
    for path in (old_protocol_path,old_results_path,ROOT/'ch5_step2_independent_benchmark_report.md'):(baseline/path.name).write_bytes(path.read_bytes())
    physics=PhysicsCache(output,allow_live=allow_live_physics)
    print(f'[FROZEN] protocol={protocol_hash}; indexed old physical audits={physics.indexed}; models={models}',flush=True)
    all_results={}
    def arm_worker(arm):
        rows=[]
        for task in tasks:
            try:r=run_task(arm,sanitize_task(task),catalog,prompt,physics,output/'arms'/arm/task['id'],protocol_hash)
            except Exception as exc:
                r={'arm':arm,'task_id':task['id'],'status':'TOOL_EXECUTION_ERROR','error_type':type(exc).__name__,
                   'candidate_evaluations':0,'first_feasible_candidate_eval':None,'geometry_observations':0,'decision_count':0,
                   'accepted':None,'repeated_proposals':0,'guard_violations':[],'mechanics_history':[],'decisions':[]}
                print(f'[{arm}] {task["id"]}: TOOL_EXECUTION_ERROR ({type(exc).__name__})',flush=True)
                save(output/'arms'/arm/task['id']/'tool_error.json',r)
            r['grading']=grade(task,r);rows.append(r)
            save(output/f'{arm}_results.json',rows)
        return rows
    all_results['rule_corrected_v2_3']=arm_worker('rule_corrected_v2_3')
    if models:
        with ThreadPoolExecutor(max_workers=min(3,len(models))) as pool:
            futures={pool.submit(arm_worker,model):model for model in models}
            for future in as_completed(futures):all_results[futures[future]]=future.result()
    ledger=physics.ledger();save(output/'physics_cache_ledger.json',ledger)
    changed=[p for p,h in protect.items() if sha(p)!=h]
    save(output/'source_preservation.json',{'old_files_unchanged':not changed,'changed_files':changed,'before_sha256':protect,
                                          'after_sha256':{p:sha(p) for p in protect},'used_old_physics_unchanged':ledger['used_evidence_unchanged']})
    result={'protocol_sha256':protocol_hash,'arms':all_results,'physics_cache':{k:v for k,v in ledger.items() if k!='used_evidence'},
            'source_files_unchanged':not changed}
    save(output/'fair_comparison_results_v2_3.json',result)
    if changed or not ledger['used_evidence_unchanged']:raise RuntimeError('Protected evidence changed')
    print('[COMPLETE] '+str(output),flush=True)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--models',nargs='*',default=['gpt-6.1-sol','gpt-6-astra','gpt-5.6-terra'])
    p.add_argument('--cache-only',action='store_true')
    args=p.parse_args();run(args.output.resolve(),args.models,not args.cache_only)
