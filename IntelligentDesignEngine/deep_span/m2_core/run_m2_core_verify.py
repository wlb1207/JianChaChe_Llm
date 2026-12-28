"""Measure the matched T3-R1 prescreen comparison once and verify sealed data offline."""
import argparse
import json
import time
from pathlib import Path
import numpy as np
from . import DOC,EVIDENCE,REPORT,RUN
from . import envelope_and_schemes as es, pigp_active_learning as gp, mechanics as m
from .t3_artifacts import put,publish,table
from ..m3_blind import t3_physics as phy,protocol,screen,ac,require

SCHEMA='C2-T3-R1'
FAMILIES=es.TOPOLOGY_FAMILIES


def source_map():
    paths=[Path(mod.__file__) for mod in (gp,es,m,phy,screen)]
    return {p.name:ac.sha(p) for p in paths}


def measured(fid,family):
    path=RUN/'measurements'/f'{fid}_{family}.json'
    if path.is_file():
        raw=ac.read(path)
        require(raw['sources']==source_map(),'measurement source drift')
        return raw
    env=phy.envelope(fid)
    spec,attempts=es.connected_scheme(env,family)
    require(spec.interface_lock and spec.name==fid,'envelope identity')
    start=time.perf_counter()
    data=screen.prepare(spec)
    basis=m.factor(spec,data[3])
    features=gp.feature_vector(spec,dict(arms=data[3]['arms'],kg=data[3]['kg'],hz=basis['walking'][2]))
    row,_=phy.evaluate(spec,data,protocol.brief(fid)[1],basis=basis,adjoint=False,exact_gap=True)
    elapsed=time.perf_counter()-start
    require(row['topology_family']==family,'label does not match graph')
    record=dict(bridge_id=fid,topology_family=family,features=features,observation=row,
                envelope_sha256=env.envelope_sha256,assembly_retries=attempts,
                root_depth_delta_mm=spec.root_depth_delta_mm,seconds=elapsed,sources=source_map(),
                engineering_release=False)
    put(RUN,path,record)
    print('OFF',fid,family,row['failures'],round(elapsed,2),flush=True)
    return ac.read(path)


def measure():
    return [measured(fid,family) for fid in protocol.IDS for family in FAMILIES]


def prescreen(record):
    row=record['observation']
    gate=row['l2']
    flags=gate['flags']
    p=gate['portal']
    guard=gate['clash_guard']
    def flag(k):
        return 'PASS' if flags[k] else 'FAIL'
    failures=row['failures']
    return dict(bridge_id=row['bridge_id'],topology_family=row['topology_family'],
                physics_sha256=row['physics_sha256'],structural_graph_sha256=row['structural_graph_sha256'],
                envelope_sha256=record['envelope_sha256'],mass_t=row['mass_t'],
                root_depth_delta_mm=record['root_depth_delta_mm'],assembly_retries=record['assembly_retries'],
                min_soffit_gap_mm=gate['clearance']['structure']['mm'],
                min_truck_gap_mm=gate['clearance']['truck']['mm'],
                boarding_standing_clearance_mm=p['standing_mm'],boarding_width_clearance_mm=p['width_mm'],
                interface_lock=row['interface_lock'],clash_guard=flag('clash_guard'),
                internal_mm3=guard['internal_mm3'],bridge_mm3=guard['bridge_mm3'],
                l2_zero_clash=flag('clash_guard'),deck_plate=flag('deck_plate'),
                loaded_clearance=flag('loaded_clearance'),l2_verdict=gate['verdict'],
                f1_walk_hz=row['f1_walk_hz'],f2_hz=row['f2_hz'],**{k:row[k] for k in gp.CHANNELS},
                frf_z=row['broadband_frf_z'],frf_y=row['broadband_frf_y'],
                initial_dominant_failure_mode=failures[0] if failures else 'none',
                failures=failures,verified=row['verified'],analysis_status='PASS',engineering_release=False)


def benchmark(records):
    eligible=[r for r in records if r['observation']['solver_converged'] and
              r['observation']['l2']['verdict']=='PASS' and r['observation']['l2']['clash_guard']['zero_clash']]
    require({r['bridge_id'] for r in eligible}==set(protocol.IDS),'missing L2-clear LOBO bridge')
    X=np.array([r['features'] for r in eligible])
    Y=np.array([gp.target_vector(r['observation']) for r in eligible])
    ids=np.asarray([r['bridge_id'] for r in eligible])
    comparative,folds,details=gp.grouped_benchmark(X,Y,ids)
    for d in details:
        d['physics_sha256']=eligible[d['row_index']]['observation']['physics_sha256']
    return eligible,X,Y,ids,comparative,folds,details


def route(record,X,Y,ids,scale):
    fid=record['bridge_id']
    family=record['topology_family']
    off=record['observation']
    path=RUN/'routed'/f'{fid}_{family}.json'
    if path.exists():
        r=ac.read(path)
        require(r['sources']==source_map() and r['physics_sha256']==off['physics_sha256'],'router drift')
        return r
    spec,_=es.connected_scheme(phy.envelope(fid),family)
    start=time.perf_counter()
    data=screen.prepare(spec)
    basis=m.factor(spec,data[3])
    x=gp.feature_vector(spec,dict(arms=data[3]['arms'],kg=data[3]['kg'],hz=basis['walking'][2]))
    require(data[-1]==off['physics_sha256'],'unmatched route')
    train=ids!=fid
    mu,sd=gp._gp(X[train],Y[train],x[None,:],True)
    pred=gp._prediction(x,mu[0],np.maximum(sd[0]*scale,gp.FLOOR),X[train])
    # This is a screening ablation only. A screen pass is never a release or a verified design.
    if pred.ood:
        on,_=phy.evaluate(spec,data,protocol.brief(fid)[1],basis=basis,adjoint=False,exact_gap=True)
        verified=on['verified']
        require(verified==off['verified'] and np.allclose(gp.target_vector(on),gp.target_vector(off),
                rtol=1.e-7),'paired solve mismatch')
    else:
        verified=None
    r=dict(bridge_id=fid,topology_family=family,physics_sha256=data[-1],prediction=pred.to_dict(),
           solver_called=pred.ood,seconds=time.perf_counter()-start,verified=verified,off_verified=off['verified'],
           train_bridge_ids=sorted(set(ids[train].tolist())),sources=source_map(),engineering_release=False)
    put(RUN,path,r)
    print('ON',fid,family,r['prediction']['status'],round(r['seconds'],2),flush=True)
    return ac.read(path)



def ablation(records,routed):
    result=[]
    n=len(records)
    baseline=sum(r['observation']['verified'] for r in records)
    for mode in ('OFF','ON'):
        on=mode=='ON'
        calls=sum(r['solver_called'] for r in routed) if on else n
        fp=sum(not r['solver_called'] and not r['off_verified'] for r in routed) if on else 0
        verified=sum(r['verified'] is True for r in routed) if on else baseline
        result.append(dict(prescreen=mode,total=n,modal_basis_calls=n,real_solver_calls=calls,
            l2_calls=calls,pigp_screened=n if on else 0,pigp_abstained=calls if on else 0,
            real_solver_calls_saved=n-calls,wall_seconds=sum(r['seconds'] for r in (routed if on else records)),
            verified_count=verified,reference_verified=baseline,feasibility_preservation=verified/baseline if baseline else None,
            false_pass_count=fp,false_pass_rate=fp/(n-calls) if calls<n else None,
            calibrating=sum(r['prediction']['ood'] for r in routed) if on else 0,
            engineering_release=False))
    return result


def evolution(records):
    events=[]
    receipts=[]
    for fid in protocol.IDS:
        loop=gp.ActiveLearningLoop('M2_'+fid)
        for record in (r for r in records if r['bridge_id']==fid):
            row=dict(record['observation'])
            x=np.asarray(record['features'])
            before=loop.model.predict(x)
            loop.observe(row,x,before)
            event_id=row['pigp'].get('event_id')
            receipt=es.DesignLineageReceipt(fid,record['envelope_sha256'],row['topology_family'],
                row['structural_graph_sha256'],row['physics_sha256'],row['pigp']['status'],
                (event_id,) if event_id else (),ac.seal([row['failures'],row['metrics']['governing']]),
                row['l2']['verdict'],'NOT_PROMOTED')
            receipts.append(receipt.to_dict())
        events.extend(loop.events)
    return events,receipts


def generate():
    records=measure()
    eligible,x,y,ids,comp,folds,details=benchmark(records)
    scale={d['bridge_id']:np.array(d['calibration_multiplier']) for d in details if d['model']=='PI-GP'}
    routes=[route(r,x,y,ids,scale[r['bridge_id']]) for r in records]
    events,receipts=evolution(records)
    tables=dict(initial_topology_prescreen=[prescreen(r) for r in records],
                surrogate_baseline_comparison=comp,pigp_group_by_bridge_loo=folds,
                pigp_prescreen_ablation=ablation(records,routes))
    exports={k+'.csv':publish(RUN,DOC/(k+'.csv'),table(rows)) for k,rows in tables.items()}
    exports['pigp_out_of_fold_predictions.json']=publish(RUN,DOC/'pigp_out_of_fold_predictions.json',
            dict(rows=details,schema=SCHEMA,engineering_release=False))
    summary=dict(schema=SCHEMA,engineering_release=False,status='PASS',sources=source_map(),
        runtime=str(RUN),tables=tables,files=exports,envelopes=[phy.envelope(fid).to_dict() for fid in protocol.IDS],
        feature_names=gp.FEATURE_NAMES,calibration='nested bridge LOBO, per-channel empirical 95th absolute normalized error',
        benchmark_rows=len(eligible),excluded_geometry=len(records)-len(eligible),routes=routes,
        lineage_receipts=receipts,evolution_events=events,
        samples=[dict(physics_sha256=r['observation']['physics_sha256'],x=r['features'],
                      y=gp.target_vector(r['observation']).tolist(),engineering_release=False) for r in eligible],
        measurements={p.name:ac.sha(p) for p in sorted((RUN/'measurements').glob('*.json'))})
    summary['sha256']=ac.seal(summary)
    put(RUN,RUN/'evidence.json',summary)
    publish(RUN,EVIDENCE,summary)
    report=['# C2-T3-R1 initial schemes and held-out surrogate study','',
        'engineering_release = false','',
        f'{len(records)} initial graphs span 12 bridge groups. {len(eligible)} converged, geometrically eligible observations enter the benchmark. The other {len(records)-len(eligible)} do not enter fitting or scoring.',
        'Every outer test bridge is absent from model fitting and from inner bridge-level scale calibration. The residual GP uses a closed-form truss and two-mode prior. The direct GP has a zero mean function.',
        'The aggregate MAE and RMSE pool six channels in their original units. R² uses the sum of within-channel total sums of squares. See the per-channel CSV for physical interpretation.',
        'Conservative false passes require all six one-sided probabilities to reach 0.95. The denominator is the number of unsafe six-channel observations. A blank denominator means the rate is undefined. The full vehicle gate also checks geometry, overturning, reactions and other constraints.',
        '', '| Model | MAE | RMSE | R² | PICP | False passes / unsafe |','|---|---:|---:|---:|---:|---:|']
    for r in comp:
        report.append(f"| {r['model']} | {r['MAE']:.5g} | {r['RMSE']:.5g} | {r['R2']:.5g} | {r['PICP_95']:.5g} | {r['conservative_false_pass_count']} / {r['unsafe_count']} |")
    off,on=tables['pigp_prescreen_ablation']
    report+=['','## Matched screening audit','',
        f"OFF used {off['real_solver_calls']} full static and geometry checks in {off['wall_seconds']:.3f} s. ON used {on['real_solver_calls']} in {on['wall_seconds']:.3f} s and saved {on['real_solver_calls_saved']} calls. Both used {len(records)} compiled modal bases. Timings cover preparation through decision, excluding offline training and scheme generation.",
        f"The gate abstained on {on['pigp_abstained']} designs. OFF verified {off['verified_count']} and ON verified {on['verified_count']}. The online updates below use a fresh bank per bridge. Their before/after errors measure assimilation at the newly observed point. Only LOBO measures generalization.",
        '',f"Full record digest `{summary['sha256']}`."]
    publish(RUN,REPORT,('\n'.join(report)+'\n').encode())


def verify():
    data=ac.read(EVIDENCE)
    digest=data.pop('sha256')
    require(ac.seal(data)==digest and ac.sha(EVIDENCE)==ac.sha(RUN/'evidence.json'),'M2 double seal')
    require(data['schema']==SCHEMA and data['sources']==source_map() and data['engineering_release'] is False,
            'source and scope')
    for name,sha in data['files'].items():
        require(ac.sha(DOC/name)==sha,'export changed '+name)
    for name,sha in data['measurements'].items():
        require(ac.sha(RUN/'measurements'/name)==sha,'evidence changed '+name)
    for key,rows in data['tables'].items():
        require(all(r['engineering_release'] is False for r in rows),'release lock')
    initial=data['tables']['initial_topology_prescreen']
    require(len(initial)==36 and len({r['physics_sha256'] for r in initial})==36,'initial physics')
    for fid in protocol.IDS:
        group=[r for r in initial if r['bridge_id']==fid]
        require(set(r['topology_family'] for r in group)==set(FAMILIES),'families')
        require(all(r['interface_lock'] for r in group),'interface records')
    eligible={r['physics_sha256'] for r in initial if r['l2_verdict']=='PASS'}
    require({x['physics_sha256'] for x in data['samples']}==eligible,'GP admission')
    pred=ac.read(DOC/'pigp_out_of_fold_predictions.json')['rows']
    require(len(pred)==5*len(eligible),'held out size')
    for item in pred:
        require(item['bridge_id'] not in item['train_bridge_ids'] and len(item['train_bridge_ids'])==11,
                'leaked bridge')
    a={r['model']:r for r in data['tables']['surrogate_baseline_comparison']}
    require(set(a)==set(gp.MODELS) and a['PI-GP']['RMSE']!=a['Pure_GP_NoPrior']['RMSE'] and
            a['Raw_Analytical_Basis']['RMSE']!=a['Ridge_Poly']['RMSE'],'model alias')
    require(len(data['tables']['pigp_group_by_bridge_loo'])==72,'held-out table')
    require(len(data['evolution_events'])==len(eligible),'event coverage')
    for ev in data['evolution_events']:
        require(ev['zero_clash_verified'] and ev['verified_physics_sha256'] in eligible
                and (ev['status']=='CALIBRATING')==ev['post_update']['ood'],'event integrity')
    for route_row in data['routes']:
        p=RUN/'routed'/(route_row['bridge_id']+'_'+route_row['topology_family']+'.json')
        require(ac.read(p)==route_row and route_row['bridge_id'] not in route_row['train_bridge_ids']
                and route_row['solver_called']==route_row['prediction']['ood'],'prescreen trace')
    return dict(status='PASS',schema=SCHEMA,schemes=len(initial),eligible=len(eligible),sha256=digest,
                engineering_release=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--offline',required=True,action='store_true')
    parser.add_argument('--regenerate',action='store_true')
    args=parser.parse_args()
    if args.regenerate or not (RUN/'evidence.json').exists():
        generate()
    print(json.dumps(verify(),ensure_ascii=False))
