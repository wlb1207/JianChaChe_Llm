"""Credential-free receipt, budget and non-leakage checks."""
from pathlib import Path
from dataclasses import asdict
import json
import numpy as np
from . import RUN
from .active_mf_agent import ac,ledger,dsl,four_cell,sensitivity,verdict,require,OPS,ACTIONS
from .mechanics import prepare,states
from .objectives_v2 import f1_procurement_transport_rmb,f2_fab_maint_hours,utilization,f3_disturbance_risk
from . import causal_playbook as play,pilot_bench as bench
from .high_fidelity import publication,attempt
from ..m1_physics import results


def transport():
    """Replay the provider parser. A failed stream can have usage even in an error event."""
    rows=[]
    ll=ledger.ll
    for folder in sorted((RUN/'sse').iterdir()):
        require(folder.is_dir() and folder.resolve()==folder,'SSE folder')
        f=folder/'record.json'
        error=folder/'error.json'
        require(f.exists()!=error.exists(),'unresolved SSE attempt')
        saved=f if f.exists() else error
        ll.check_public(saved.read_bytes())
        obj=ll.strict_loads(saved.read_text('utf8'))
        payload=obj['request']
        require(payload['model']==ll.MODEL=='gpt-6.1-sol' and payload['stream'] is True
                and payload['stream_options']['include_usage'] is True,'transport contract')
        wire=folder/'stream.sse'
        usage=None
        status='error'
        if f.exists():
            answer,obj=dsl.h.bind(ledger.call,RUN=RUN/'sse')(folder.name,payload,False)
            usage=obj['usage']
            status='valid_json' if isinstance(answer,dict) else 'invalid_json'
            require(obj['finish_reason']=='stop' and usage,'missing usage or model stop')
        else:
            sealed=obj.pop('seal')
            require(ll.digest(obj)==sealed and obj['call_id']==folder.name and obj['latency_ms']>0
                    and not obj['engineering_release'],'error binding')
            obj['seal']=sealed
            if wire.exists():
                messages=[]
                for line in wire.read_bytes().splitlines():
                    if line.startswith(b'data:') and line[5:].strip() not in (b'',b'[DONE]'):
                        event=ll.strict_loads(line[5:].decode())
                        messages.append(event)
                        usage=event.get('usage') or usage
                require(any(m.get('error') for m in messages) or b'[DONE]' not in wire.read_bytes(),'error stream')
        if wire.exists():
            ll.check_public(wire.read_bytes())
        counts={k:usage[k] if usage else None for k in ('prompt_tokens','completion_tokens','total_tokens')}
        if usage:
            require(counts['total_tokens']==counts['prompt_tokens']+counts['completion_tokens']>0,'usage mismatch')
        rows.append(dict(id=folder.name,status=status,latency_ms=obj['latency_ms'],seal=obj['seal'],
            sha256={p.name:ac.sha(p) for p in folder.iterdir()},**counts))
    return rows


def tally(rows):
    return dict(calls=len(rows),errors=sum(r['status']=='error' for r in rows),
            unparsed=sum(r['status']=='invalid_json' for r in rows),
            latency_ms=round(sum(r['latency_ms'] for r in rows),3),
            total_tokens=sum(r['total_tokens'] or 0 for r in rows),
            prompt_tokens=sum(r['prompt_tokens'] or 0 for r in rows),
            completion_tokens=sum(r['completion_tokens'] or 0 for r in rows),
            unknown_usage=sum(r['total_tokens'] is None for r in rows))


def validate_trace(t,s):
    rows=t['rows']
    counts=t['counts']
    require(len(rows)==counts['L1']==len(set(v['physics_sha256'] for v in rows))
            and counts['L0']==len(rows)+len(t['events']),'cache accounting')
    require(counts['duplicates']==sum(e.get('solver_cost')==0 for e in t['events']),'hit accounting')
    for e in t['events']:
        if 'hit' in e:
            require(e['solver_cost']==0 and 0<=e['hit']<len(rows) and 'Untried' in e['nudge'],'nudge')
    for i,v in enumerate(rows):
        require(i==v['index'] and all(a in ACTIONS for a in v['recipe']),'rewrite provenance')
        metrics=v['metrics']
        require(metrics['states']>=132 and metrics['modes']==len(metrics['hz']) and
                metrics['hz'][-1]>3 and min(metrics['hz'])>0,'band')
        ratios=utilization(s,metrics,t.get('cap'))
        require(v['ratios']==ratios and v['r']=={k:max(0,y-1) for k,y in ratios.items()},'risk vector')
        expected=[sum(v['components'].values()),v['labor']['shop_h']+v['labor']['service_h'],
                  f3_disturbance_risk(ratios)]
        require(np.allclose(v['objectives'],expected,rtol=1e-12) and v['feasible']==(expected[2]<=1),'objective')
        if 'sensitivity' in v:
            require(sensitivity(rows[0],v)==v['sensitivity'],'marginal')
    for cell in t['interactions']:
        base,a,b,ab=[rows[j] for j in cell['indices']]
        require(len(set(cell['indices']))==4 and a['recipe']+b['recipe']==ab['recipe'] and
                cell['effect']==four_cell(base,a,b,ab),'interaction evidence')
    if t['assessment']:
        l=t['assessment']
        require(l['verdict']==verdict(l['flags']) and l['gate']['engineering_release'] is False,'L2 state')
        require(l['gate']['action']=='ABSTAIN_REQUIRE_HIGH_FIDELITY' and l['gate']['reasons'],'OOD')
    if t['interactions']:
        operators={ACTIONS[r['recipe'][0]][0] for r in rows if 'sensitivity' in r}
        require(operators==set(OPS),'missing probe class')


def response(data):
    q=data['summary']
    return dict(kg=data['mass_kg'],**{k:q[k] for k in ('peak_util','stress_mpa','rail_kn','seat_kn','wheel_kn','lambda_cr')},
        live_arm=q['live_arm']['ratio'],live_bay=q['live_bay']['ratio'],
        frf={k:data['frf'][k+'2']['m36'] for k in 'ZY'},
        k_nom=min(r['k_ot'] for r in data['cases'] if r['live_kn'] and not r['proof'] and r['k_ot']),
        k_105=min((r['k_ot'] for r in data['cases'] if r['live_kn'] and r['proof'] and r['k_ot']),default=None))


def bind_receipts(t,traces):
    if t['arm']<2:
        require(not traces,'control calls')
        return
    good=[v for v in traces if v['seal']==t['meta']['receipt'] and v['status']=='valid_json']
    require(len(good)==1 and good[0]['total_tokens']==t['counts']['tokens'],'unverified pilot call')
    saved=ac.read(RUN/'sse'/good[0]['id']/'record.json')
    p=json.loads(saved['request']['messages'][1]['content'])
    s,cap=bench.bridges()[t['number']]
    expected=play.recall(s,t['rows'][0]['active']) if t['arm']==3 else []
    require(p['rules']==expected and p['seed']==t['seed'] and p['cap']==cap and
            p['allowed']==list(ACTIONS) and p['interactions']==t['interactions'],'pilot injection')
    require(all(r['source_bridge_family']!=t['family'] for r in p['rules']),'leakage')
    generated=ledger.ll.strict_loads(ledger.ll.strip_fence(saved['raw']))['recipes']
    require(t['meta']['used'] and all(t['rows'][i]['recipe'] in generated for i in t['meta']['used']),'unused agent')


def audit_pilot(receipts,emit):
    plan=ac.read(RUN/'pilot_plan.json')
    require(ac.seal(plan['actions'])==ac.seal(ACTIONS) and plan['budget']==bench.BUDGET
        and ac.seal(plan['profiles'])==ac.seal(bench.PROFILES) and plan['ref']==list(bench.REF)
        and plan['arms']==list(bench.ARMS) and plan['seeds']==list(bench.SEEDS),'plan drift')
    trials=bench.records()
    require(len(trials)==len(list((RUN/'pilot').glob('*.json')))==48,'pilot inventory')
    packet=play.evidence()
    frozen=ac.read(play.FROZEN)
    entry=next(r for r in receipts if r['seal']==frozen['receipt'])
    request=ac.read(RUN/'sse'/entry['id']/'record.json')
    require(ac.seal(packet)==frozen['input_sha256']==ac.seal(json.loads(request['request']['messages'][1]['content']))
            and play.compile_rules(packet,json.loads(ledger.ll.strip_fence(request['raw'])))==frozen['rules'],'distillation')
    for rule in frozen['rules']:
        p=rule['applicable_domain']
        family=rule['source_bridge_family']
        descriptor=packet[family]['domain']
        require(not play.compatible(rule,family,descriptor,p['violation'])
                and play.compatible(rule,'shadow family',descriptor,p['violation']),'self exclusion')
    for t in trials:
        s,_=bench.bridges()[t['number']]
        validate_trace(t,s)
        prefix=f"pilot_{t['arm']}_{s.name}_{t['seed']}_"
        bind_receipts(t,[r for r in receipts if r['id'].startswith(prefix)])
    book=play.posterior(trials,not play.BOOK.exists())
    emit('causal_playbook.json',ac.encode(book))
    comparison=bench.comparison(trials)
    for i,name in enumerate(bench.ARMS):
        comparison['arms'][name]['sse']=tally([r for r in receipts if r['id'].startswith(f'pilot_{i}_')])
    selected=bench.champion(trials)
    comparison['champion']={k:selected[k] for k in ('number','arm','family','seed','promoted')}
    return comparison,book



def verify_native(spec,path,emit,export=True,full=True):
    trace=ac.read(path)
    dest=path.with_suffix('.result.json')
    saved=ac.read(dest)
    require(ac.seal(trace['spec'])==ac.seal(asdict(spec)),'spec drift')
    if full:
        attempt(spec,path,False)
    if 'target' not in saved:
        return saved
    target,cad,walk=[Path(saved[k]) for k in ('target','cad','walk')]
    require(all(p.resolve().is_relative_to(RUN) for p in (target,cad,walk)),'foreign run')
    data=ac.read(target/'audit.json')
    native=data['native']
    require(len(native['walking']['hz'])==36 and len(native['braking']['hz'])==12 and
            data['warning_count']==data['error_count']==0 and data['rated']['rated_load_exercised'],'native gate')
    require(data['files_sha256']==saved['files'] and all(saved['metrics'][k]==v for k,v in response(data).items()),'summary')
    require(len(data['cases'])==saved['sets'] and data['summary']['lambda_cr']==min(v['lambda_cr'] for v in data['cases']),'history')
    for case in data['cases']:
        require(case['governing_member']['axial_n']<0 and 0<case['roots'][0]<=case['roots'][1],'buckling')
    solid=ac.read(cad/'occt.json')
    geo=ac.read(walk/'sweep.json')
    deformation=ac.read(walk/'deformed.json')
    contacts=ac.read(cad/'contacts.json')
    ticket=ac.read(target/'archive.json')
    require(len(contacts['sizes'])==1 and solid['bridge_mm3']==solid['internal_mm3']==0,'solid contact')
    require(geo['governing']['mm']==min(v['mm'] for v in geo['segments']) and deformation['cases']==saved['sets'],'walk')
    row=trace['rows'][trace['index']]
    l,m,items,g,sha=prepare(spec)
    require(sha==row['physics_sha256'],'foreign escalation')
    require([r['case'] for r in data['cases']]==[f'{d}/{k}' for d,k in states(g)],'case order')
    if full and not g['spring']:
        rst=results.reader.read_binary(str(target/'static0.rst'))
        idx=np.asarray(g['supports'])-1
        signs=np.repeat((-1.)**np.arange(len(g['rails'])),2)
        for k,(d,_) in enumerate(states(g)):
            require(np.allclose(results.ac._dof(rst,k,len(g['nodes']))[idx,1],d*signs,atol=1e-7),'seat datum')
    if export and saved['passed']:
        require(trace['assessment']['verdict']=='PASS' and all(saved['checks'].values())
                and geo['continuous_loaded_walkability_pass'] and not geo['hits'] and geo['governing']['mm']>0
                and geo['portal']['remaining_mm']>0 and deformation['clearance_pass'],'manufacturing checks')
        native_items=ac.read(cad/'cut.json')['items']
        # OCCT contact forest includes same-grade joints. Add the complete unlike-grade audit.
        grades={v['id']:v['material'] for v in native_items}
        pairs={tuple(sorted((a,b))):(a,b,x,y) for a,b,x,y in geo['interfaces']}
        for a,b in contacts['edges']:
            pairs.setdefault(tuple(sorted((a,b))),(a,b,grades[a],grades[b]))
        publication.publish_cuts(spec,cad,dict(sweep=dict(geo,interfaces=list(pairs.values()))),emit)
        f1=f1_procurement_transport_rmb(spec,native_items,l)
        f2=f2_fab_maint_hours(spec,native_items)
        require(np.isclose(f1_procurement_transport_rmb(spec,items,l)['rmb'],row['objectives'][0],rtol=1e-10)
                and np.isclose(f2_fab_maint_hours(spec,items)['hours'],row['objectives'][1]),'cost replay')
        emit(spec.name+'_objectives.json',ac.encode(dict(procurement=f1,labor=f2,
             risk=max(saved['ratios'].values()),ratios=saved['ratios'],engineering_release=False)))
    return dict(saved,recipe=row['recipe'],physics_sha256=sha,first_counts=dict(trace['counts'],L3=trace['counts']['L3']+1),
                search_s=trace['elapsed_s'],executed_s=trace['elapsed_s']+saved['L3_s'],
                warnings=data['warning_count'],errors=data['error_count'],archived=len(ticket['files']),
                gap_structure=deformation['structure']['mm'],gap_truck=deformation['truck']['mm'],
                solid_components=len(contacts['sizes']),g10=sum('G10' in x[2:] for x in geo['interfaces']),
                hz=native['walking']['hz'],fast=row['metrics'],overturn=data['summary'].get('stability'),
                rst_sha256=data['files_sha256']['modal.rst'])



def band_check(target,data):
    """Post-selection diagnostic only. Broaden both band edges by 10% to expose peak migration."""
    from ..elevation_v1.mechanistic_diagnosis import platform
    graph=ac.read(target/'graph.json')
    graph['nodes']=np.array(graph['nodes'])
    path=target/'modal.rst'
    require(ac.sha(path)==data['files_sha256']['modal.rst'],'modal binding')
    rst=results.reader.read_binary(str(path))
    hz=rst.time_values
    require(len(hz)==36 and hz[-1]>3.30,'modal coverage')
    phi=np.stack([ac._dof(rst,k,len(graph['nodes'])) for k in range(36)],axis=2)
    rows={}
    for label,axis in [('Z',2),('Y',1)]:
        p=np.array([phi[idx,axis].mean(0) for idx in platform(graph)]).T
        def curve(lo,hi):
            grid=np.unique(np.r_[np.linspace(lo,hi,round((hi-lo)*4000)+1),hz[(hz>=lo)&(hz<=hi)]])
            f=grid[:,None]
            H=-f*f/(hz*hz-f*f+.04j*f*hz)
            response=abs(H@(p*p))
            i,j=np.unravel_index(response.argmax(),response.shape)
            return dict(acc=response[i,j],hz=grid[i],side=('left','right')[j])
        nominal=curve(1.5,3.)
        require(abs(nominal['acc']-data['frf'][label+'2']['m36']['acc'])<1.e-9,'modal reconstruction')
        rows[label]=dict(nominal=nominal,expanded=curve(1.35,3.3),
                         relative_12_36=data['frf'][label+'2']['relative_peak'])
    return rows


def matched_effects(trials):
    """One paired comparison per bridge, average across seeds. No pseudo-replication."""
    rows=[]
    for num,profile in enumerate(bench.PROFILES):
        pair=[[t for t in trials if (t['number'],t['arm'])==(num,arm)] for arm in (2,3)]
        def delta(field):
            a,b=[np.mean([x['summary'][field] for x in arm]) for arm in pair]
            return b-a
        recalled=sum(bool(t['meta']['rules']) for t in pair[1])
        rows.append(dict(family=profile[0],recalled=recalled,delta_hv=delta('hv'),
                         delta_feasible=delta('feasible')/bench.BUDGET))
    return rows
