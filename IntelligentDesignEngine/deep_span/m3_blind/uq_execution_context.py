"""Post-study check of execution context sensitivity in the signed-load replay.

Run the existing replay method in one spawned worker. Compare to both the
original study and its in-process replay. Never refit, rerank, select the
more favourable response or replace any of the three observations.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime,timezone
import multiprocessing as mp
import os
from pathlib import Path

from . import RUN, DOC, EVIDENCE, ac, require, protocol, t3_campaign
from . import native_t3 as nt, t3_uq, nominee_uq, uq_recheck as first, physical_recheck as nominal
from ..m2_core.t3_artifacts import put, publish, table

ROOT=RUN/'uq_execution_context'
PLAN=ROOT/'plan.json'


def checked(p):
    nt.immutable(p)
    d=ac.read(p)
    digest=d.pop('sha256')
    require(digest==ac.seal(d) and d['engineering_release'] is False,'unsealed '+p.name)
    return dict(d,sha256=digest)


def subject(name):
    old=checked(first.ROOT/name)
    group=old['cohort']
    require(group in ('post_lock','A_UQ'),'unknown cohort')
    file=(t3_uq if group=='A_UQ' else nominee_uq).path(old['bridge_id'])
    source=checked(file)
    i=old['design_index']
    design=[source['nominal'],*source['alternatives']][i]
    recipe=design['recipe'] if i else source['nominal_recipe']
    require(source['sha256']==old['trace_sha256'] and recipe==old['recipe'] and
            design['physics_sha256']==old['physics_sha256'] and old['plan_sha256']==ac.sha(first.PLAN),
            'source identity changed')
    return old,source,design,recipe


def measure(name):
    require(mp.parent_process() is not None and mp.get_start_method()=='spawn','spawned context required')
    old,t,design,recipe=subject(name)
    start=datetime.now(timezone.utc).isoformat()
    fresh=first.replay(t,design,recipe,old['cohort'],old['design_index'])
    result=dict(name=name,plan_sha256=ac.sha(PLAN),original_replay_sha256=old['sha256'],
                measured_by_same_method=fresh,worker_pid=os.getpid(),started_utc=start,
                finished_utc=datetime.now(timezone.utc).isoformat(),engineering_release=False)
    result['sha256']=ac.seal(result)
    put(RUN,ROOT/'subjects'/name,result)
    return name


def compare(name):
    old,t,design,recipe=subject(name)
    current=checked(ROOT/'subjects'/name)
    fresh=current['measured_by_same_method'].copy()
    digest=fresh.pop('sha256')
    require(current['plan_sha256']==ac.sha(PLAN) and current['original_replay_sha256']==old['sha256']
            and current['name']==name and ac.seal(fresh)==digest and fresh['perturbed_solves']==40
            and fresh['engineering_release'] is False and fresh['L3']==fresh['total_tokens']==0,
            'worker replay receipt')
    for k in ('plan_sha256','trace_sha256','physics_sha256','bridge_id','role','recipe','design_index','cohort'):
        require(fresh[k]==old[k],'changed replay field '+k)
    rows=[]
    for k,(ref,a,b) in enumerate(zip(design['samples'],old['observations'],fresh['observations'],strict=True)):
        require(a['sample']==b['sample']==k and a['point']==b['point']==ref['point']
                and a['recorded_hash']==b['recorded_hash']==ref['response_sha256']
                and a['recorded']==b['recorded']==ref['passed'] and a['physics_sha256']==b['physics_sha256']==design['physics_sha256'],
                'misaligned perturbation')
        rows.append(dict(cohort=old['cohort'],bridge_id=t['bridge_id'],design_index=old['design_index'],
            physics_sha256=design['physics_sha256'],sample=k,point=ref['point'],original_response=ref['response_sha256'],
            main_response=a['measured_hash'],spawn_response=b['measured_hash'],
            main_equals_original=a['measured_hash']==ref['response_sha256'],
            spawn_equals_original=b['measured_hash']==ref['response_sha256'],
            spawn_equals_main=a['measured_hash']==b['measured_hash'],load_identity=a['load_hash_matches'] and b['load_hash_matches'],
            original_pass=ref['passed'],main_pass=a['measured'],spawn_pass=b['measured'],
            same_decision=ref['passed']==a['measured']==b['measured'],
            main_differences=a['changed'],spawn_differences=b['changed'],spawn_deltas=b['deltas'],
            receipt_sha256=current['sha256'],engineering_release=False))
    require(len(rows)==40 and sum(q['original_pass'] for q in rows)==design['passed'],'size or decision count')
    return rows,dict(subject=name,elapsed_s=fresh['elapsed_s'],pid=current['worker_pid'],
                     started=current['started_utc'],finished=current['finished_utc'],
                     nominal_L1=fresh['nominal_L1'],nominal_L2=fresh['nominal_L2'],perturbations=len(rows),
                     native=fresh['L3'],total_tokens=fresh['total_tokens'],receipt_sha256=current['sha256'],
                     engineering_release=False)


def summary(rows,group):
    fields=('main_equals_original','spawn_equals_original','spawn_equals_main','load_identity','same_decision')
    return dict(cohort=group,cases=len(rows),**{k:sum(r[k] for r in rows) for k in fields},
                main_discrepancies=sum(bool(r['main_differences']) for r in rows),
                spawn_discrepancies=sum(bool(r['spawn_differences']) for r in rows),
                other_spawn_differences=sum(any(k!='governing' for k in r['spawn_differences']) for r in rows),
                max_spawn_deltas={k:max(r['spawn_deltas'][k] for r in rows) for k in rows[0]['spawn_deltas']},
                engineering_release=False)


def verify(collect):
    index=first.ROOT/'index.json'
    prior=checked(index)
    design=ac.read(first.PLAN)['design']
    names=[f'{group}_{bridge}_{i}.json' for group,bridge,i,_,_ in design['subjects']]
    require(prior['plan_sha256']==ac.sha(first.PLAN) and prior['protocol']==protocol.frozen()
            and prior['evidence_sha256']==ac.sha(EVIDENCE) and prior['designs']==len(names)==len(set(names))
            and design['source_sha256']==ac.sha(Path(first.__file__))
            and design['comparison_source_sha256']==ac.sha(Path(nominal.__file__))
            and ac.sha(index)==ac.sha(DOC/'offline_uq_recheck.json'),'prior replay drift')
    plan=dict(protocol=prior['protocol'],evidence_sha256=ac.sha(EVIDENCE),first_replay_sha256=ac.sha(index),
              method_plan_sha256=ac.sha(first.PLAN),source_sha256=ac.sha(Path(__file__)),
              first_readbacks={n:ac.sha(first.ROOT/n) for n in names},spawn_workers=1,
              comparison='Retain every point from both cohorts and compare all three response digests. No native jobs.',
              engineering_release=False)
    if collect and not PLAN.exists():
        require(not ROOT.exists(),'fresh destination')
        put(RUN,PLAN,dict(plan=plan,started_utc=datetime.now(timezone.utc).isoformat(),engineering_release=False))
    nt.immutable(PLAN)
    require(plan==ac.read(PLAN)['plan'],'frozen context check')
    rows=[]
    costs=[]
    if collect:
        with ProcessPoolExecutor(max_workers=1,mp_context=mp.get_context('spawn')) as pool:
            for i,name in enumerate(names,1):
                if not (ROOT/'subjects'/name).exists():
                    require(pool.submit(measure,name).result()==name,'worker subject mismatch')
                observations,_=compare(name)
                print(i,'of',len(names),name,'matches original',sum(r['spawn_equals_original'] for r in observations),
                      'matches main',sum(r['spawn_equals_main'] for r in observations),flush=True)
    for name in names:
        block,cost=compare(name)
        rows.extend(block)
        costs.append(cost)
    require(len(rows)==prior['cases'] and sum(r['main_equals_original'] for r in rows)==prior['raw_response_hash_matches']
            and sum(bool(r['main_differences']) for r in rows)==prior['mismatches'],'first replay discrepancy count')
    groups=[summary([r for r in rows if r['cohort']==g],g) for g in ('A_UQ','post_lock')]
    raw=table(rows)
    result=dict(groups=groups,plan_sha256=ac.sha(PLAN),evidence_sha256=ac.sha(EVIDENCE),
        rows_sha256=ac.hashlib.sha256(raw).hexdigest(),first_replay_sha256=ac.sha(index),costs=costs,
        purpose='Supplemental repeat only. Different responses across contexts are retained independently.',
        engineering_release=False)
    result['sha256']=ac.seal(result)
    dest=ROOT/'index.json'
    if collect:
        put(RUN,dest,result)
        publish(RUN,DOC/'uq_execution_context.csv',raw)
        publish(RUN,DOC/'uq_execution_context.json',result)
    require(checked(dest)==result and ac.sha(dest)==ac.sha(DOC/'uq_execution_context.json') and
            ac.sha(DOC/'uq_execution_context.csv')==result['rows_sha256'],'worker comparison publication drift')
    for group in groups:
        print(group)
    require(all(g['cases']==g['load_identity']==g['same_decision'] and g['other_spawn_differences']==0
                for g in groups),'the context affects a decision, load or measured quantity')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    choice=parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--collect',action='store_true')
    choice.add_argument('--offline',action='store_true')
    if parser.parse_args().collect:
        with t3_campaign.exclusive():
            verify(True)
    else:
        verify(False)

