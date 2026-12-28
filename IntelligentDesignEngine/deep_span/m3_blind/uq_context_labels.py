"""Use the same per-case reconstruction for differences observed in a spawned process."""
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from collections import Counter
import argparse
import multiprocessing as mp

from . import ac,require,RUN,DOC,EVIDENCE,t3_campaign,native_t3 as nt,governing_cases
from . import load_label_audit as labels,uq_execution_context as context
from ..m2_core.t3_artifacts import table,put,publish

ROOT=RUN/'uq_context_labels'
PLAN=ROOT/'plan.json'


def worker(record):
    require(mp.parent_process() is not None and mp.get_start_method()=='spawn','worker context')
    _,source,design,recipe=context.subject(record)
    observed=context.checked(context.ROOT/'subjects'/record)
    repeat=observed['measured_by_same_method']
    verification=labels.per_ensemble(repeat,source,design,recipe)
    require(verification['first_sha256']==repeat['sha256'] and verification['plan_sha256']==ac.sha(labels.PLAN),
            'reused method identity')
    result=dict(subject=record,plan_sha256=ac.sha(PLAN),observed_sha256=observed['sha256'],
                case_reconstruction=verification,engineering_release=False)
    result['sha256']=ac.seal(result)
    put(RUN,ROOT/'subjects'/record,result)
    return record


def main(collect):
    report=context.checked(context.ROOT/'index.json')
    require(ac.sha(DOC/'uq_execution_context.json')==ac.sha(context.ROOT/'index.json')
            and report['evidence_sha256']==ac.sha(EVIDENCE),'wrong cohort')
    todo={}
    for row in report['costs']:
        filename=row['subject']
        q=context.checked(context.ROOT/'subjects'/filename)
        record=q['measured_by_same_method']
        missing=[s['sample'] for s in record['observations'] if not s['matching']]
        if missing:
            todo[filename]=dict(samples=missing,receipt=q['sha256'])
    plan=dict(source={p.name:ac.sha(p) for p in
              (Path(__file__),Path(labels.__file__),Path(governing_cases.__file__),Path(context.__file__))},
              evidence_sha256=ac.sha(EVIDENCE),context_sha256=ac.sha(context.ROOT/'index.json'),
              method_plan_sha256=ac.sha(labels.PLAN),targets=todo,workers=1,engineering_release=False)
    require(todo and sum(len(v['samples']) for v in todo.values())==
            sum(g['spawn_discrepancies'] for g in report['groups']),'discrepancy inventory')
    if collect and not PLAN.exists():
        require(not ROOT.exists(),'fresh worker-label audit root')
        put(RUN,PLAN,dict(design=plan,started_utc=datetime.now(timezone.utc).isoformat(),engineering_release=False))
    nt.immutable(PLAN)
    require(ac.read(PLAN)['design']==plan,'worker-label plan drift')
    if collect:
        with ProcessPoolExecutor(max_workers=1,mp_context=mp.get_context('spawn')) as pool:
            for name,target in todo.items():
                if not (ROOT/'subjects'/name).exists():
                    require(pool.submit(worker,name).result()==name,'wrong subject')
                print(name,len(target['samples']),flush=True)
    rows=[]
    costs=[]
    for name,target in todo.items():
        item=context.checked(ROOT/'subjects'/name)
        result=item['case_reconstruction']
        require(item['subject']==name and item['plan_sha256']==ac.sha(PLAN)
                and item['observed_sha256']==target['receipt']
                and [q['sample'] for q in result['rows']]==target['samples'],'worker tie witness identity')
        rows.extend(result['rows'])
        costs.append(dict(name=name,receipt=item['sha256'],perturbations=result['perturbed_solves'],
                          elapsed_s=result['elapsed_s'],engineering_release=False))
    data=table(rows)
    value=dict(engineering_release=False,context_sha256=plan['context_sha256'],plan_sha256=ac.sha(PLAN),
               source='Spawned-worker observations. first_hash denotes this worker response in the reused comparison schema.',
               samples=len(rows),statuses=dict(Counter(r['status'] for r in rows)),
               original_extreme=sum(r['reference_is_extreme'] for r in rows),
               coincident_extremes=sum(not r['original_alone'] for r in rows),
               hash_matches_worker=sum(r['matches_first_hash'] for r in rows),
               max_regret=max(w['recorded_regret'] for q in rows for w in q['evidence']),
               decision_changes=sum(not r['first_decision_match'] for r in rows),costs=costs,
               csv_sha256=ac.hashlib.sha256(data).hexdigest())
    value['sha256']=ac.seal(value)
    if collect:
        put(RUN,ROOT/'index.json',value)
        publish(RUN,DOC/'uq_context_labels.json',value)
        publish(RUN,DOC/'uq_context_labels.csv',data)
    require(value==context.checked(ROOT/'index.json') and ac.sha(ROOT/'index.json')==ac.sha(DOC/'uq_context_labels.json')
            and ac.sha(DOC/'uq_context_labels.csv')==value['csv_sha256'],'context labels publication drift')
    print({k:v for k,v in value.items() if k!='costs'})


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    flags=parser.add_mutually_exclusive_group(required=True)
    flags.add_argument('--collect',action='store_true')
    flags.add_argument('--offline',action='store_true')
    if parser.parse_args().collect:
        with t3_campaign.exclusive():
            main(True)
    else:
        main(False)

