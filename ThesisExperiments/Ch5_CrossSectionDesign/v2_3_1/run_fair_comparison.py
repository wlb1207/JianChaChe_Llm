#!/usr/bin/env python3
"""Recover the E-drive tool error without tuning policy or discarding model draws."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from llm_closed_loop_engine import load_leak_free_catalog
from v2_3.common import MAX_DECISIONS,digest,sanitize_task,system_prompt
from v2_3.physics_cache import sha
import v2_3.runner as controller
from v2_3.run_fair_comparison import grade
from v2_3_1.recovery import EDrivePhysicsCache,ExactRequestMemo

VERSION='2.3.1-fair-repair-edrive'


def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


def run(output,previous):
    if output.exists():raise FileExistsError('Refusing to overwrite '+str(output))
    source=json.loads((previous/'protocol_v2_3.json').read_text(encoding='utf-8'))
    tasks=json.loads((ROOT/'step2_independent_eval_protocol_v2.json').read_text(encoding='utf-8'))['suite_b_tasks']
    catalog=load_leak_free_catalog();prompt=system_prompt(catalog)
    if prompt!=source['shared_system_prompt'] or catalog!=source['catalog']:raise ValueError('Policy knowledge changed; exact recovery is not valid')
    memo=ExactRequestMemo(previous,controller.live_decision)
    protect={str(p):sha(p) for p in ROOT.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.py','.json','.md','.csv','.png')}
    protect[str(previous/'fair_comparison_results_v2_3.json')]=sha(previous/'fair_comparison_results_v2_3.json')
    original_manifest=json.loads((ROOT/'system_v2_freeze_manifest.json').read_text(encoding='utf-8'))
    if any(sha(p)!=h for p,h in original_manifest['files_sha256'].items()):raise ValueError('Original v2 seal changed')
    protocol=dict(source)
    protocol.update({'version':VERSION,'created_at':datetime.now(timezone.utc).isoformat(),
        'recovery_of_protocol':digest(source),'recovery_reason':'first trial physical cache misses were blocked before solver launch by the existing E-drive storage guard',
        'policy_feedback_budget_changed':False,'solver_storage_drive':'E',
        'model_response_reuse':'entire request body equality and hash; previous failures retained; no best-of selection',
        'implementation_sha256':{str(p):sha(p) for name in ('v2_3','v2_3_1') for p in (ROOT/name).iterdir() if p.is_file()}})
    protocol_hash=digest(protocol)
    output.mkdir(parents=True);save(output/'protocol_v2_3_1.json',protocol)
    save(output/'grading_labels_separate.json',[{k:t[k] for k in ('id','expected_outcome','expected_fault_layer')} for t in tasks])
    save(output/'protocol_hash.json',{'sha256_canonical':protocol_hash})
    physics=EDrivePhysicsCache(output,allow_live=True)
    controller.live_decision=memo
    print(f'[FROZEN RECOVERY] {protocol_hash}; solver files on E; exact response library={len(memo.entries)}',flush=True)
    all_results={}
    def worker(arm):
        rows=[]
        for task in tasks:
            row=controller.run_task(arm,sanitize_task(task),catalog,prompt,physics,output/'arms'/arm/task['id'],protocol_hash)
            row['grading']=grade(task,row);rows.append(row);save(output/f'{arm}_results.json',rows)
        return rows
    all_results['rule_corrected_v2_3']=worker('rule_corrected_v2_3')
    with ThreadPoolExecutor(max_workers=3) as pool:
        fs={pool.submit(worker,m):m for m in source['models']}
        for future in as_completed(fs):all_results[fs[future]]=future.result()
    ledger=physics.ledger();save(output/'physics_cache_ledger.json',ledger);save(output/'model_request_reuse.json',memo.ledger())
    changed=[p for p,h in protect.items() if sha(p)!=h]
    save(output/'source_preservation.json',{'old_files_unchanged':not changed,'changed_files':changed,'before_sha256':protect,
        'after_sha256':{p:sha(p) for p in protect},'used_old_physics_unchanged':ledger['used_evidence_unchanged']})
    result={'protocol_sha256':protocol_hash,'arms':all_results,'physics_cache':{k:v for k,v in ledger.items() if k!='used_evidence'},
            'model_request_reuse':memo.ledger(),'source_files_unchanged':not changed,'solver_root':str(physics.output)}
    save(output/'fair_comparison_results_v2_3_1.json',result)
    if changed or not ledger['used_evidence_unchanged']:raise RuntimeError('Protected source changed')
    print('[COMPLETE RECOVERY] '+str(output),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True,type=Path);p.add_argument('--previous',required=True,type=Path)
    args=p.parse_args();run(args.output.resolve(),args.previous.resolve())
