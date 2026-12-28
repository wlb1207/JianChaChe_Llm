"""Investigate non-unique governing load labels on an additional read-only solver replay.

The first repeat records the names of discrepant fields. Its hashes and flags
are retained unchanged. This separate analysis reports the set of co-extreme
cases, including the original choice and the additional repeat's choice.
"""
from datetime import datetime,timezone
from pathlib import Path
import argparse
from collections import Counter
import time

from . import RUN, DOC, EVIDENCE, ac, require, protocol, screen, t3_physics as phy, t3_campaign
from . import governing_cases as cases, native_t3 as nt, t3_uq, nominee_uq, uq_recheck
from ..m2_core import mechanics as m, active_mf_agent as agent
from ..m2_core.t3_artifacts import put,publish,table

ROOT=RUN/'load_label_audit'
PLAN=ROOT/'plan.json'


def per_ensemble(first,source,design,recipe):
    start=time.perf_counter()
    fid=source['bridge_id']
    spec=agent.apply_t3(protocol.brief(fid)[0],recipe)
    data=screen.prepare(spec)
    require(data[-1]==design['physics_sha256']==first['physics_sha256'],'frozen subject')
    basis=m.factor(spec,data[3])
    rows=[]
    for sample,repeat in zip(design['samples'],first['observations'],strict=True):
        if repeat['matching']:
            continue
        require(repeat['point']==sample['point'] and repeat['recorded_hash']==sample['response_sha256'],
                'different perturbed subject')
        p=sample['point']
        s,g=m.perturbed(spec,data,p['wind_factor'],p['live_factor'],p['rail_settlement_mm'])
        metrics,U,modal=m.analyze(s,g,basis=basis,damping_pct=p['damping_pct'],band_response=screen.widened)
        actual=ac.seal(metrics)
        require(ac.seal([g['info'],g['settlement']])==sample['load_sha256'],'signed loads changed')
        evidence=cases.compare(g,basis,U,modal,sample,metrics,channels=sorted(sample['governing']))
        possible=[e['channel'] for e in evidence if len(e['co_governing'])>1]
        require(all(k in ('arm','bay','rail','strength','buckling') for k in possible),'channel')
        matches=all(abs(value-sample[k])<=uq_recheck.ATOL+abs(sample[k])*uq_recheck.RTOL
                    for k,value in phy.scalars(metrics).items())
        first_fields=repeat['changed']
        rows.append(dict(bridge_id=fid,cohort=first['cohort'],design_index=first['design_index'],
                         physics_sha256=data[-1],point=p,sample=repeat['sample'],
                         first_discrepant_fields=first_fields,first_hash=repeat['measured_hash'],
                         new_hash=actual,original_hash=sample['response_sha256'],
                         matches_first_hash=actual==repeat['measured_hash'],matches_recorded_hash=actual==sample['response_sha256'],
                         reference_is_extreme=all(e['equivalent'] for e in evidence),
                         original_alone=not possible,nonunique_channels=possible,
                         label_changes=[e['channel'] for e in evidence if not e['same_label']],
                         recorded_outcome=repeat['recorded'],first_outcome=repeat['measured'],
                         first_decision_match=repeat['recorded']==repeat['measured'],
                         numeric_repeat=bool(matches),evidence=evidence,
                         status='CO_EXTREME_PRESENT' if (first_fields==['governing'] and possible and matches
                         and all(e['equivalent'] for e in evidence)) else 'REVIEW',
                         engineering_release=False))
    return dict(trace_sha256=source['sha256'],first_sha256=first['sha256'],plan_sha256=ac.sha(PLAN),
                perturbed_solves=len(rows),elapsed_s=time.perf_counter()-start,rows=rows,
                engineering_release=False)


def campaign(run):
    index=uq_recheck.ROOT/'index.json'
    nt.immutable(index)
    first=ac.read(index)
    require(first['evidence_sha256']==ac.sha(EVIDENCE) and first['protocol']==protocol.frozen(),
            'UQ recheck belongs to different campaign')
    targets=[]
    for cost in first_costs():
        report=ac.read(cost)
        if any(not row['matching'] for row in report['observations']):
            targets.append(cost)
    plan=dict(first_sha256=ac.sha(index),full_study_sha256=ac.sha(EVIDENCE),
              first_reports={q.name:ac.sha(q) for q in targets},
              sources={p.name:ac.sha(p) for p in (Path(__file__),Path(cases.__file__))},
              absolute_tolerance=cases.ABSOLUTE,relative_tolerance=cases.RELATIVE,
              rule='All labels, all complete load cases of every sample with any original replay discrepancy',
              engineering_release=False)
    if run and not PLAN.exists():
        require(not ROOT.exists(),'fresh label check')
        put(RUN,PLAN,dict(design=plan,started_utc=datetime.now(timezone.utc).isoformat(),engineering_release=False))
    nt.immutable(PLAN)
    require(plan==ac.read(PLAN)['design'],'label audit plan changed')
    measured=[]
    costs=[]
    for k,path in enumerate(targets):
        nt.immutable(path)
        initial=ac.read(path)
        fid=initial['bridge_id']
        source=(t3_uq if initial['cohort']=='A_UQ' else nominee_uq).path(fid)
        receipt=ac.read(source)
        require(receipt['sha256']==initial['trace_sha256'],'original trace')
        i=initial['design_index']
        design=[receipt['nominal'],*receipt['alternatives']][i]
        recipe=design['recipe'] if i else receipt['nominal_recipe']
        dest=ROOT/path.name
        if run and not dest.is_file():
            result=per_ensemble(initial,receipt,design,recipe)
            result['sha256']=ac.seal(result)
            put(RUN,dest,result)
        nt.immutable(dest)
        record=ac.read(dest)
        digest=record.pop('sha256')
        require(ac.seal(record)==digest and record['plan_sha256']==ac.sha(PLAN)
                and record['first_sha256']==initial['sha256'],'label receipt')
        examples=record.pop('rows')
        measured+=examples
        costs.append(dict(record,subject=dest.name,sha256=digest))
        if run:
            print(k+1,'of',len(targets),dest.name,len(examples),Counter(row['status'] for row in examples),flush=True)
    require(len(measured)==first['mismatches'],'not every discrepancy investigated')
    raw=table(measured)
    stats=dict(engineering_release=False,source_sha256=ac.sha(index),plan_sha256=ac.sha(PLAN),
        diagnostic_only=True,total=len(measured),status_counts=dict(Counter(row['status'] for row in measured)),
        original_extreme=sum(row['reference_is_extreme'] for row in measured),
        at_least_one_tie=sum(not row['original_alone'] for row in measured),
        secondary_numeric_matches=sum(row['numeric_repeat'] for row in measured),
        same_as_first_hash=sum(row['matches_first_hash'] for row in measured),
        nonunique_channels=dict(Counter(k for q in measured for k in q['nonunique_channels'])),
        label_changes=dict(Counter(k for q in measured for k in q['label_changes'])),
        first_decision_discrepancies=sum(not q['first_decision_match'] for q in measured),
        largest_regret=max(e['recorded_regret'] for q in measured for e in q['evidence']),
        note='The first repeat did not store alternate labels. Ties support an explanation, not proof of which label it chose. The original results remain unchanged.',
        csv_sha256=ac.hashlib.sha256(raw).hexdigest(),costs=costs)
    stats['sha256']=ac.seal(stats)
    if run:
        put(RUN,ROOT/'audit.json',stats)
        publish(RUN,DOC/'governing_load_labels.csv',raw)
        publish(RUN,DOC/'governing_load_labels.json',stats)
    require(ac.read(ROOT/'audit.json')==ac.read(DOC/'governing_load_labels.json')==stats
            and ac.sha(DOC/'governing_load_labels.csv')==stats['csv_sha256'],'label evidence drift')
    print({k:v for k,v in stats.items() if k!='costs'})


def first_costs():
    return sorted(p for p in uq_recheck.ROOT.glob('*.json') if p.name not in ('plan.json','index.json'))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--run',action='store_true')
    modes.add_argument('--offline',action='store_true')
    if parser.parse_args().run:
        with t3_campaign.exclusive():
            campaign(True)
    else:
        campaign(False)
