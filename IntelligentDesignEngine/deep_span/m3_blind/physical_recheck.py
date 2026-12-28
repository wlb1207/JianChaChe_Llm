"""Independent post-study repeat of stored recipes. No new candidates, live requests or native jobs.

The bridge, action list and fixed inputs alone select the solve. The recorded
observations are read for comparison after that solve. Nothing here can enter
a trial, change a ranking or provide new model training data.
"""
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
import argparse
import json
import time

import numpy as np
from . import RUN,DOC,EVIDENCE,ac,protocol,require,screen,t3_physics as physics,t3_campaign as campaign
from . import native_t3 as native, t3_integrity as integrity
from ..m2_core import active_mf_agent as agent, diagnostic_tools as diagnostics
from ..m2_core.t3_artifacts import put,publish,table

ROOT=RUN/'offline_physical_recheck'
PLAN=ROOT/'plan.json'
RTOL=1.e-7
ATOL=1.e-9


def utc():
    return datetime.now(timezone.utc).isoformat()


def inputs():
    """Nominal evaluations only. Exclude the distinct UQ and native evidence streams."""
    return [campaign.path_a(*job) for job in campaign.jobs_a()]+[
        campaign.path_b(fid,mode) for fid in campaign.ORDER for mode in campaign.MODES]


def expected():
    ev=ac.read(EVIDENCE)
    digest=ev.pop('sha256')
    require(ac.seal(ev)==digest and ev['status']=='PASS' and ev['protocol_sha256']==protocol.frozen(),
            'sealed study required before independent audit')
    files=inputs()
    require(set(ev['trial_sha256'])=={p.stem for p in files},'missing or additional trial')
    return dict(protocol=ev['protocol_sha256'],evidence_sha256=ac.sha(EVIDENCE),
                source_sha256=ac.sha(Path(__file__)),trial_sha256=ev['trial_sha256'],
                relative_tolerance=RTOL,absolute_tolerance=ATOL,
                clearance='exact deformed distance on every originally verified design',
                hash_policy='Input hashes exact. Floating result digests compared separately from numeric tolerances.',
                workers_upper_bound=2,engineering_release=False)


def compare_tree(actual, expected):
    """Only measurement roundoff is tolerated. Check every label and boolean exactly."""
    if isinstance(expected,dict):
        return (isinstance(actual,dict) and set(actual)==set(expected)
                and all(compare_tree(actual[k],v) for k,v in expected.items()))
    if isinstance(expected,list):
        return (isinstance(actual,list) and len(actual)==len(expected)
                and all(compare_tree(x,y) for x,y in zip(actual,expected)))
    if type(expected) is float:
        return type(actual) in (float,int) and np.isclose(actual,expected,rtol=RTOL,atol=ATOL).item()
    return type(actual)==type(expected) and actual==expected


def measure(source,base,cap,chief,trial):
    spec=agent.apply_t3(base,source['recipe'])
    data=screen.prepare(spec)
    exact=bool(source['verified'])
    result,context=physics.evaluate(spec,data,cap,adjoint=chief,exact_gap=exact)
    scalar=physics.scalars(result['metrics'])
    fields={k:float(v) for k,v in scalar.items()}
    fields['peak_util']=float(result['metrics']['peak_util'])
    ref={k:source[k] for k in scalar}
    ref['peak_util']=source['metrics']['peak_util']
    differences={k:abs(v-ref[k]) for k,v in fields.items()}
    ratio=max(v/(ATOL+RTOL*abs(ref[k])) for k,v in differences.items())
    l2=result['l2']
    original=source['l2']
    guard=l2['clash_guard']
    checks=dict(compiled_hash=(data[-1]==source['physics_sha256']),
                structural_hash=(result['structural_graph_sha256']==source['structural_graph_sha256']),
                interface=bool(result['interface_lock'] and spec.access==base.access),
                scalar_thresholds=bool(np.isfinite(ratio) and ratio<=1),
                frequencies=bool(np.allclose(result['metrics']['hz'],source['metrics']['hz'],rtol=RTOL,atol=ATOL)),
                flags=(l2['flags']==original['flags']),
                collisions=(ac.seal(guard)==ac.seal(original['clash_guard'])),
                status=(bool(result['verified'])==source['verified']),
                failures=(sorted(result['failures'])==sorted(source['failures'])),
                cases=(result['metrics']['states']==source['metrics']['states']))
    probes=[turn for turn in trial['turns'] if chief and turn['patient_index']==source['index']]
    matches=[]
    if probes:
        # Rebuild the actual six tools for this patient from the recovered field and
        # modal basis. Every member of the factorial contrast is also solved above.
        actual=json.loads(ac.encode(diagnostics.all_diagnostics(context,trial['rows'][:4])))
        for turn in probes:
            original_tools=turn['diagnostics']
            def comparable_tools(record):
                # SHA-256 is byte-sensitive even to a one-ULP change. The wire, graph,
                # load book and geometry identity are checked exactly. The result digest
                # is reported alongside, independently of the physical channel comparison.
                values=json.loads(ac.encode(record))
                digest=values['query_norm_dfm_and_uq']['uq_corner'].pop('response_sha256')
                return values,digest
            a,ha=comparable_tools(actual)
            b,hb=comparable_tools(original_tools)
            hkey='query_norm_dfm_and_uq'
            before=b[hkey]['uq_corner']
            after=a[hkey]['uq_corner']
            delta={k:abs(after[k]-v) for k,v in before.items() if type(v) is float}
            matches.append(dict(turn=turn['turn'], tools={name:compare_tree(a[name],b[name])
                               for name in diagnostics.TOOLS}, fresh_sha256=ac.seal(actual),
                               saved_sha256=ac.seal(original_tools),fresh_corner_sha256=ha,saved_corner_sha256=hb,
                               corner_byte_match=ha==hb,corner_abs_deltas=delta,engineering_release=False))
    checks['diagnostics']=all(all(q['tools'].values()) for q in matches)
    clearance=l2['clearance']
    return dict(index=source['index'],physics_sha256=data[-1],structural_graph_sha256=result['structural_graph_sha256'],
        action_sha256=ac.seal(source['recipe']),verified=bool(result['verified']),checks=checks,
        comparable=all(checks.values()),tool_comparisons=matches,recomputed=fields,deltas=differences,maximum_tolerance_fraction=ratio,
        states=result['metrics']['states'],exact_distance=exact,
        min_truck_mm=float(clearance['truck']['mm']) if exact else None,
        min_structure_mm=float(clearance['structure']['mm']) if exact else None,
        internal_mm3=guard['internal_mm3'],bridge_mm3=guard['bridge_mm3'],
        metrics_sha256=ac.seal(result['metrics']),l2_sha256=ac.seal(l2),engineering_release=False)


def readback(p,trace,plan):
    native.immutable(p)
    report=ac.read(p)
    seal=report.pop('sha256')
    require(ac.seal(report)==seal and report['trial_sha256']==trace['sha256'] and
            report['plan_sha256']==ac.sha(PLAN) and trace['sha256']==plan['trial_sha256'][trace['trial_id']],
            'repeat receipt mismatch')
    require(len(report['rows'])==protocol.N and report['trial_id']==trace['trial_id'],'incomplete repeat')
    require(sorted(q['turn'] for row in report['rows'] for q in row['tool_comparisons'])
            ==[p['turn'] for p in trace['turns'] if p['diagnostics']], 'missing tool repeat')
    for row,obs in zip(report['rows'],trace['rows'],strict=True):
        require(row['action_sha256']==ac.seal(obs['recipe']) and row['index']==obs['index'] and
                row['comparable']==all(row['checks'].values()) and row['exact_distance']==obs['verified'],
                'wrong repeat row')
        require(row['checks']['compiled_hash']==(row['physics_sha256']==obs['physics_sha256']) and
                row['checks']['status']==(obs['verified']==row['verified']), 'comparison mismatch')
    integrity.release_lock(report)
    return dict(report,sha256=seal)


def repeat(path):
    plan=ac.read(PLAN)['design']
    t=campaign.checked(path,plan['protocol'])
    dest=ROOT/'trials'/path.name
    require(plan['trial_sha256'][t['trial_id']]==t['sha256'], 'changed trial')
    if not dest.exists():
        start=time.monotonic()
        before=utc()
        base,cap=protocol.brief(t['bridge_id'])
        base=agent.promote_t3(base)
        chief=t['ledger']=='B' or t['arm']=='A4'
        rows=[measure(r,base,cap,chief,t) for r in t['rows']]
        report=dict(ledger=t['ledger'],trial_id=t['trial_id'],trial_sha256=t['sha256'],
                    plan_sha256=ac.sha(PLAN),before=before,after=utc(),elapsed_s=time.monotonic()-start,
                    rows=rows,engineering_release=False)
        report['sha256']=ac.seal(report)
        put(RUN,dest,report)
    verified=readback(dest,t,plan)
    return t['trial_id'],sum(not r['comparable'] for r in verified['rows']),verified['elapsed_s']


def summarize(assemble):
    native.immutable(PLAN)
    plan=ac.read(PLAN)['design']
    require(plan==expected(),'frozen recheck plan drift')
    rows=[]
    costs=[]
    for path in inputs():
        trial=campaign.checked(path,plan['protocol'])
        q=readback(ROOT/'trials'/path.name,trial,plan)
        common=dict(ledger=q['ledger'],trial_id=q['trial_id'],bridge_id=trial['bridge_id'],
                    arm=trial['arm'],seed=trial['seed'],trace_sha256=q['trial_sha256'],
                    receipt_sha256=q['sha256'],engineering_release=False)
        rows.extend([dict(common,**{k:v for k,v in x.items() if k!='engineering_release'}) for x in q['rows']])
        costs.append(dict(common,diagnostic_patients=sum(bool(r['tool_comparisons']) for r in q['rows']),
                     diagnostic_turns=sum(len(r['tool_comparisons']) for r in q['rows']),offline_L1=len(q['rows']),offline_L2=len(q['rows']),L3=0,total_tokens=0,
                     elapsed_s=q['elapsed_s'],start=q['before'],stop=q['after'],
                     exact_distance_count=sum(r['exact_distance'] for r in q['rows']),
                     mismatches=sum(not r['comparable'] for r in q['rows'])))
    bad=[(q['trial_id'],q['index']) for q in rows if not q['comparable']]
    evaluated=[q for q in rows if q['exact_distance']]
    pairs=[t for q in rows for t in q['tool_comparisons']]
    document=dict(schema=protocol.SCHEMA,source_sha256=plan['source_sha256'],
                  bitwise_corner_match=sum(q['corner_byte_match'] for q in pairs),
                  bitwise_tool_match=sum(q['fresh_sha256']==q['saved_sha256'] for q in pairs),
                  max_corner_abs_delta={k:max(q['corner_abs_deltas'][k] for q in pairs)
                                        for k in pairs[0]['corner_abs_deltas']},
                  status='DISCREPANCY' if bad else 'PASS',engineering_release=False,
                  purpose='Offline repeat only, outside the search ledgers. No effect on the frozen decisions.',
                  plan_sha256=ac.sha(PLAN),evidence_sha256=plan['evidence_sha256'],
                  trials=len(costs),rows=len(rows),distinct_compiled_hashes=len({r['physics_sha256'] for r in rows}),
                  diagnostic_patients=sum(c['diagnostic_patients'] for c in costs),
                  diagnostic_turns=sum(c['diagnostic_turns'] for c in costs),
                  exact_distance_count=len(evaluated),summed_elapsed_s=sum(x['elapsed_s'] for x in costs),
                  max_difference={k:max(q['deltas'][k] for q in rows) for k in rows[0]['deltas']},
                  minimum_checked_structure_mm=min(x['min_structure_mm'] for x in evaluated),
                  minimum_checked_truck_mm=min(x['min_truck_mm'] for x in evaluated),
                  mismatch_count=len(bad),mismatches=bad,trial_costs=costs,
                  row_table_sha256=ac.hashlib.sha256(table(rows)).hexdigest(),
                  cost_table_sha256=ac.hashlib.sha256(table(costs)).hexdigest())
    document['sha256']=ac.seal(document)
    if assemble:
        put(RUN,ROOT/'summary.json',document)
        publish(RUN,DOC/'offline_recheck_rows.csv',table(rows))
        publish(RUN,DOC/'offline_recheck_costs.csv',table(costs))
        publish(RUN,DOC/'offline_recheck.json',document)
    native.immutable(ROOT/'summary.json')
    require(ac.sha(ROOT/'summary.json')==ac.sha(DOC/'offline_recheck.json')
            and ac.seal(document)==ac.seal(ac.read(ROOT/'summary.json'))
            and document['row_table_sha256']==ac.sha(DOC/'offline_recheck_rows.csv')
            and document['cost_table_sha256']==ac.sha(DOC/'offline_recheck_costs.csv'),'recheck publication drift')
    print(json.dumps({k:v for k,v in document.items() if k not in ('trial_costs','mismatches')}),flush=True)
    require(not bad,'physical discrepancies, inspect receipts')


def run(workers):
    require(workers in (1,2),'CPU/RAM budget')
    with campaign.exclusive():
        plan=expected()
        if not PLAN.exists():
            require(not ROOT.exists(),'unexpected previous audit root')
            put(RUN,PLAN,dict(design=plan,begin=utc(),engineering_release=False))
        require(ac.read(PLAN)['design']==plan,'audit drift')
        native.immutable(PLAN)
        paths=inputs()
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for i in range(0,len(paths),workers):
                futures=[pool.submit(repeat,p) for p in paths[i:i+workers]]
                for j,job in enumerate(futures):
                    print(i+j+1,'of',len(paths),*job.result(),flush=True)
        summarize(True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--repeat',type=int,choices=(1,2))
    mode.add_argument('--offline',action='store_true')
    opts=parser.parse_args()
    if opts.offline:
        summarize(False)
    else:
        run(opts.repeat)
