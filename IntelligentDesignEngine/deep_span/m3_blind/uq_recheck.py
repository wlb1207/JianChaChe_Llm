"""Independent perturbation replay from the source design and the sealed LHS/corner coordinates."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import time
import json
import numpy as np

from . import RUN, DOC, EVIDENCE, ac, require, protocol, screen, t3_physics as physics
from . import t3_campaign, t3_uq, nominee_uq, native_t3 as nt
from .physical_recheck import compare_tree, RTOL, ATOL
from ..m2_core import active_mf_agent as agent
from ..m2_core.t3_artifacts import put,publish,table

ROOT=RUN/'offline_uq_recheck'
PLAN=ROOT/'plan.json'


def replay(t, design, recipe, group, i):
    started=time.perf_counter()
    spec,cap=protocol.brief(t['bridge_id'])
    s=agent.apply_t3(spec,recipe)
    data=screen.prepare(s)
    require(data[-1]==design['physics_sha256'], 'UQ replay graph')
    row,context=physics.evaluate(s,data,cap,adjoint=False)
    require(row['verified']==design.get('nominal_verified',True), 'different nominal decision')
    require(physics.perturbations()==[q['point'] for q in design['samples']], 'coordinates changed')
    require(design['ensemble_sha256']==ac.seal(design['samples']), 'original UQ ensemble drift')
    # Read all channels, calculate relative deviations and compare the actual
    # one-sided feasibility checks. A SHA of numerical output is recorded separately.
    observations=[]
    for j,(expected,point) in enumerate(zip(design['samples'],physics.perturbations(),strict=True)):
        value=json.loads(ac.encode(physics.perturbed_solve(context,point)))
        hashes_equal=expected['response_sha256']==value['response_sha256']
        deltas={k:abs(v-value[k]) for k,v in expected.items() if type(v) is float}
        checks={k:compare_tree(value[k],v) for k,v in expected.items() if k!='response_sha256'}
        observations.append(dict(sample=j,point=point,physics_sha256=data[-1],measured=value['passed'],
            recorded=expected['passed'],matching=all(checks.values()) and expected.keys()==value.keys(),
            changed=[k for k,v in checks.items() if not v],deltas=deltas,
            recorded_hash=expected['response_sha256'],measured_hash=value['response_sha256'],
            bitwise=hashes_equal,load_hash_matches=expected['load_sha256']==value['load_sha256'],
            engineering_release=False))
    record=dict(bridge_id=t['bridge_id'],cohort=group,design_index=i,
        role='nominal' if not i else 'hardening_alternative',
        physics_sha256=data[-1],recipe=recipe,plan_sha256=ac.sha(PLAN),
        trace_sha256=t['sha256'],observations=observations,elapsed_s=time.perf_counter()-started,
        nominal_L1=1,nominal_L2=1,perturbed_solves=len(observations),L3=0,total_tokens=0,
        engineering_release=False)
    record['sha256']=ac.seal(record)
    return record


def verify(run):
    data=ac.read(EVIDENCE)
    digest=data.pop('sha256')
    require(ac.seal(data)==digest and data['status']=='PASS' and data['protocol_sha256']==protocol.frozen(),
            'invalid study')
    catalog=[]
    for group,name,path in [('A_UQ','ledger_a_uq_robustness',t3_uq.path),
                            ('post_lock','native_nominee_uq',nominee_uq.path)]:
        for summary in data['tables'][name]:
            if not summary['M']:
                continue
            traced=path(summary['bridge_id'])
            nt.immutable(traced)
            t=ac.read(traced)
            seal=t.pop('sha256')
            require(seal==ac.seal(t)==summary['trace_sha256'], 'UQ subject drift')
            t['sha256']=seal
            for i,d in enumerate([t['nominal'],*t['alternatives']]):
                recipe=d['recipe'] if i else t['nominal_recipe']
                catalog.append((t,d,recipe,group,i))
    from . import physical_recheck as check
    plan=dict(source_sha256=ac.sha(Path(__file__)),comparison_source_sha256=ac.sha(Path(check.__file__)),
              evidence_sha256=ac.sha(EVIDENCE),absolute_tolerance=ATOL,relative_tolerance=RTOL,
              subjects=[[g,t['bridge_id'],i,d['physics_sha256'],d['ensemble_sha256']] for t,d,r,g,i in catalog],
              comparison='All numerical fields and decisions. Raw response hash agreement reported separately.',
              engineering_release=False)
    if run and not PLAN.exists():
        require(not ROOT.exists(),'unexpected UQ replay root')
        put(RUN,PLAN,dict(design=plan,started_utc=datetime.now(timezone.utc).isoformat(),engineering_release=False))
    nt.immutable(PLAN)
    require(ac.read(PLAN)['design']==plan,'UQ replay plan drift')
    rows=[]
    costs=[]
    for number,(t,d,recipe,group,i) in enumerate(catalog,1):
        p=ROOT/(group+'_'+t['bridge_id']+'_'+str(i)+'.json')
        if run and not p.is_file():
            put(RUN,p,replay(t,d,recipe,group,i))
        nt.immutable(p)
        report=ac.read(p)
        seal=report.pop('sha256')
        require(ac.seal(report)==seal and report['plan_sha256']==ac.sha(PLAN) and
                report['trace_sha256']==t['sha256'] and report['physics_sha256']==d['physics_sha256']
                and report['recipe']==recipe and report['cohort']==group and report['design_index']==i and
                report['bridge_id']==t['bridge_id'], 'UQ replay identity')
        samples=report.pop('observations')
        require(len(samples)==d['M']==40 and sum(r['recorded'] for r in samples)==d['passed'] and
                all(a['recorded_hash']==b['response_sha256'] and a['point']==b['point']
                    for a,b in zip(samples,d['samples'],strict=True)), 'UQ replay sample alignment')
        changes=sum(not q['matching'] for q in samples)
        costs.append(dict(report,receipt_sha256=seal,discrepancies=changes,
                          measured_probability=sum(q['measured'] for q in samples)/len(samples),
                          recorded_probability=d['p_feasible']))
        rows.extend(dict(q,bridge_id=t['bridge_id'],cohort=group,design_index=i) for q in samples)
        if run:
            print('rechecked UQ',number,'of',len(catalog),group,t['bridge_id'],i,'discrepancies',changes,flush=True)
    csv={'offline_uq_rows.csv':table(rows),'offline_uq_costs.csv':table(costs)}
    n=sum(not row['matching'] for row in rows)
    result=dict(status='DISCREPANCY' if n else 'PASS',engineering_release=False,protocol=protocol.frozen(),
                plan_sha256=ac.sha(PLAN),evidence_sha256=ac.sha(EVIDENCE),cases=len(rows),designs=len(costs),
                sum_seconds=sum(row['elapsed_s'] for row in costs),mismatches=n,
                raw_response_hash_matches=sum(row['bitwise'] for row in rows),
                load_hash_matches=sum(row['load_hash_matches'] for row in rows),
                changed_decisions=sum(row['recorded']!=row['measured'] for row in rows),
                largest_deltas={k:max(row['deltas'][k] for row in rows) for k in rows[0]['deltas']},
                exports={k:ac.hashlib.sha256(raw).hexdigest() for k,raw in csv.items()})
    result['sha256']=ac.seal(result)
    if run:
        put(RUN,ROOT/'index.json',result)
        for k,raw in csv.items():
            publish(RUN,DOC/k,raw)
        publish(RUN,DOC/'offline_uq_recheck.json',result)
    nt.immutable(ROOT/'index.json')
    require(ac.read(ROOT/'index.json')==ac.read(DOC/'offline_uq_recheck.json')==result and
            all(ac.sha(DOC/k)==sha for k,sha in result['exports'].items()), 'UQ replay receipt')
    print(json.dumps(result))
    require(not n,'review perturbation discrepancies')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--repeat',action='store_true')
    mode.add_argument('--offline',action='store_true')
    opts=parser.parse_args()
    if opts.repeat:
        with t3_campaign.exclusive():
            verify(True)
    else:
        verify(False)
