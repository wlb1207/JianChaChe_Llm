"""Post-trial checks of unused suggestions and the online surrogate's prospective calls.

No exposure to trial order, no new search, no L1 budget, no training and no
changes to the frozen rejections or acceptance decisions. The static geometry
checks below are limited to the unused tail of final live responses.
"""
import argparse
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import time
import json
import numpy as np

from . import RUN,DOC,ac,require,protocol,screen,t3_campaign,t3_physics as phy,t3_reports
from . import native_t3 as nt
from ..m2_core import active_mf_agent as agent,pigp_active_learning as gp
from ..m2_core.t3_artifacts import put,table,publish

ROOT=RUN/'supplementary_audit'
PLAN=ROOT/'plan.json'


def start_point(row):
    return ROOT/'geometry'/(row['call_id']+'_'+str(row['slot'])+'.json')


def static_check(item):
    recipe=item['recipe']
    begin=time.perf_counter()
    info={k:item[k] for k in ('ledger','trial_id','bridge_id','arm','turn','slot','call_id','wire_sha256','recipe')}
    info.update(analysis='after budget exhaustion, never presented for acceptance',engineering_release=False,
                L1=0,full_L2=0,L3=0,accepted=False,feedback_sent=False,plan_sha256=ac.sha(PLAN))
    require(item['budget_exhausted'] and not item['charged_L1'] and not item['charged_L2'],
            'in-budget design in supplemental check')
    try:
        require(isinstance(recipe,list) and 1<=len(recipe)<=18 and
                all(isinstance(k,str) and k in agent.T3_ACTIONS for k in recipe),'illegal vocabulary')
        s=agent.apply_t3(protocol.brief(item['bridge_id'])[0],recipe)
        data=screen.prepare(s)
    except (ValueError,IndexError,StopIteration,AssertionError,KeyError) as exc:
        info.update(status='grammar_or_fabrication_error',reason=str(exc),static_geometry_calls=0)
    else:
        geo=phy.geometry(s,data)
        category=('clash' if not geo['flags']['clash_guard'] else 'other_geometry_failure'
                  if not all(geo['flags'].values()) else 'static_clear_only')
        info.update(static_geometry_calls=1,status=category,physics_sha256=data[-1],
                    interface_lock=geo['flags']['interface_lock'],portal=geo['flags']['portal'],
                    deck_plate=geo['flags']['deck_plate'],clash_count=geo['clash_guard']['clash_count'],
                    internal_mm3=geo['clash_guard']['internal_mm3'],bridge_mm3=geo['clash_guard']['bridge_mm3'],
                    geometry_sha256=ac.seal(geo))
    info.update(elapsed_s=time.perf_counter()-begin)
    info['sha256']=ac.seal(info)
    return info


def prospective(trials):
    """The pre-update decision, with six fitted targets and full mechanical outcomes distinguished."""
    calls=[]
    totals=[]
    for arm in ('A4',*t3_campaign.MODES):
        records=[t for t in trials if t['arm']==arm]
        counted=unsafe=failures=0
        for trial in records:
            for row in trial['rows']:
                point=row['pigp']
                pred=point['prediction']
                y=gp.target_vector(row)
                limit=gp.limits(np.asarray(point['feature_vector']))
                ok=y<=limit
                ok[gp.LOWER]=y[gp.LOWER]>=limit[gp.LOWER]
                failures+=int(not row['verified'])
                unsafe+=int(not ok.all())
                counted+=1
                if pred['ood']:
                    continue
                require(min(pred['p_safe'].values())>=.95,'unsafe predicted probability was passed')
                calls.append(dict(ledger=trial['ledger'],arm=arm,trial_id=trial['trial_id'],index=row['index'],
                    bridge_id=trial['bridge_id'],physics_sha256=row['physics_sha256'],model_status=pred['status'],
                    probability_min=min(pred['p_safe'].values()),bank_before=point['bank_before'],
                    predicted_mean=pred['mean'],predicted_std=pred['std'],actual=dict(zip(gp.CHANNELS,y.tolist())),
                    failed_channels=[key for key,passed in zip(gp.CHANNELS,ok) if not passed],
                    six_channel_pass=bool(ok.all()),full_gate_pass=row['verified'],real_failures=row['failures'],
                    admitted_after_solve=point['admitted'],engineering_release=False))
        group=[r for r in calls if r['arm']==arm]
        wrong=sum(not q['full_gate_pass'] for q in group)
        channel_wrong=sum(not q['six_channel_pass'] for q in group)
        require(counted==sum(t['costs']['pigp_screened'] for t in records) and
                counted-len(group)==sum(t['costs']['pigp_abstained'] for t in records),'PI-GP bookkeeping')
        totals.append(dict(ledger=records[0]['ledger'],arm=arm,predictions=counted,abstained=counted-len(group),
            prescreen_positive=len(group),unsafe_six_channel=unsafe,unsafe_full_gate=failures,
            six_channel_false_passes=channel_wrong,full_gate_false_passes=wrong,
            six_channel_false_positive_rate=channel_wrong/unsafe if unsafe else None,
            full_gate_false_positive_rate=wrong/failures if failures else None,
            full_gate_error_given_positive=wrong/len(group) if group else None,
            solver_calls=sum(t['costs']['L1'] for t in records),engineering_release=False))
    return calls,totals


def execute(run):
    digest=protocol.frozen()
    trials=t3_campaign.load_a(digest)+t3_campaign.load_b(digest)
    nt.native_records(nt.load_lock(digest,[t for t in trials if t['ledger']=='A']))
    slots=t3_reports.live_slots(trials)
    surplus=[q for q in slots if q['budget_exhausted']]
    design=dict(protocol_sha256=digest,promotion_sha256=ac.sha(nt.LOCK),
                source_sha256=ac.sha(Path(__file__)),trial_digests={t['trial_id']:t['sha256'] for t in trials},
                all_slots_sha256=ac.seal(slots),n_surplus=len(surplus),engineering_release=False)
    if run and not PLAN.is_file():
        require(not ROOT.exists(),'unrecognized supplemental audit root')
        put(RUN,PLAN,dict(design=design,started_utc=datetime.now(timezone.utc).isoformat(),engineering_release=False))
    nt.immutable(PLAN)
    require(ac.read(PLAN)['design']==design,'scope mismatch')
    results=[]
    for i,item in enumerate(surplus,1):
        path=start_point(item)
        if run and not path.is_file():
            put(RUN,path,static_check(item))
        nt.immutable(path)
        record=ac.read(path)
        seal=record.pop('sha256')
        require(ac.seal(record)==seal and record['plan_sha256']==ac.sha(PLAN)
                and all(record[k]==item[k] for k in ('trial_id','slot','wire_sha256','recipe','call_id'))
                and not record['accepted'] and record['L1']==record['full_L2']==record['L3']==0,'tail audit drift')
        results.append(dict(record,sha256=seal))
        if run and i%16==0:
            print('unused static checks',i,'of',len(surplus),flush=True)
    calls,summary=prospective(trials)
    tables={'surplus_static_geometry':results,'pigp_prospective_positives':calls,'pigp_prospective_summary':summary}
    exports={k+'.csv':table(v) for k,v in tables.items()}
    document=dict(schema=protocol.SCHEMA,plan_sha256=ac.sha(PLAN),protocol_sha256=digest,
                  source_sha256=ac.sha(Path(__file__)),engineering_release=False,tables=tables,
                  note='Post-lock audit. These checks never trained a model or entered a search ledger.',
                  csv_sha256={k:ac.hashlib.sha256(v).hexdigest() for k,v in exports.items()},
                  additional_static_calls=sum(q['static_geometry_calls'] for q in results),
                  tail_status=dict(Counter(q['status'] for q in results)),
                  supplemental_seconds=sum(q['elapsed_s'] for q in results))
    document['sha256']=ac.seal(document)
    if run:
        put(RUN,ROOT/'audit.json',document)
        for name,raw in exports.items():
            publish(RUN,DOC/name,raw)
        publish(RUN,DOC/'supplementary_audit.json',document)
    nt.immutable(ROOT/'audit.json')
    require(ac.sha(ROOT/'audit.json')==ac.sha(DOC/'supplementary_audit.json')
            and ac.seal(ac.read(ROOT/'audit.json'))==ac.seal(document)
            and all(ac.sha(DOC/k)==v for k,v in document['csv_sha256'].items()),'audit readback')
    print(json.dumps({k:v for k,v in document.items() if k!='tables'}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--run',action='store_true')
    mode.add_argument('--offline',action='store_true')
    execute(parser.parse_args().run)
