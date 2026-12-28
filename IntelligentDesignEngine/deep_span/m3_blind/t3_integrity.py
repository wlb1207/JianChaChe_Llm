"""Fail closed on drift of any experimental arm, tool input, admission or measured outcome."""
from datetime import datetime
import sys
from pathlib import Path
from collections import Counter
from types import SimpleNamespace
import math
import numpy as np
from . import RUN,ac,require,protocol,screen,t3_physics,t3_live,t3_search
from .t3_memory import ORDER,MODES
from ..m2_core.active_mf_agent import apply_t3,promote_t3
from ..m2_core.pigp_active_learning import ActiveLearningLoop,CHANNELS
from ..m2_core.envelope_and_schemes import graph_sha256,topology_family
from ..m2_core.objectives_v2 import utilization
from ..m2_core import diagnostic_tools as diag


def equivalent(actual,expected,label):
    require(ac.seal(actual)==ac.seal(expected),label)


def close(a,b):
    return bool(math.isclose(a,b,rel_tol=1.e-9,abs_tol=1.e-10))


def release_lock(value):
    if isinstance(value,dict):
        if 'engineering_release' in value:
            require(value['engineering_release'] is False,'release flag')
        for v in value.values():
            release_lock(v)
    elif isinstance(value,(list,tuple)):
        for item in value:
            release_lock(item)
    elif isinstance(value,float):
        require(math.isfinite(value),'nonfinite output')


def hypervolume(rows):
    """Independent cuboid union via a coordinate grid and the smallest dominated z."""
    points=np.asarray([r['objectives'] for r in rows if r['verified']]).reshape(-1,3)
    if len(points)==0:
        return 0.
    p=points/np.asarray(protocol.HV_REF_T3)
    require((p>0).all() and (p<1).all(),'reference does not bound feasible points')
    x,y=[np.unique(np.r_[p[:,j],1.]) for j in (0,1)]
    upper=np.ones((len(x)-1,len(y)-1))
    for a,b,c in p:
        left=np.searchsorted(x,a)
        bottom=np.searchsorted(y,b)
        upper[left:,bottom:]=np.minimum(upper[left:,bottom:],c)
    return float(((1-upper)*np.outer(np.diff(x),np.diff(y))).sum())


def physical_row(row,base,cap,index,trial):
    require(row['index']==index and row['bridge_id']==base.name and row['solver_converged']
            and row['interface_lock'] and len(row['physics_sha256'])==64,'candidate identity')
    spec=apply_t3(base,row['recipe'])
    require(graph_sha256(spec)==row['structural_graph_sha256'] and spec.access==base.access
            and spec.arms==base.arms and spec.towers==base.towers and topology_family(spec)==row['topology_family'],
            'graph/boarding identity')
    m=row['metrics']
    require(all(row[k]==v for k,v in t3_physics.scalars(m).items()),'physical observables')
    require(m['wide']==m['frf'] and m['hz'][-1]>3.3 and
            all(1.35<=peak['drive']<=3.30 and peak['damping_pct']==2.
                and peak['hz']==m['hz'][peak['mode']-1] for peak in m['frf'].values()),'band or mode identity')
    require(screen.strict_broadband_gate(m['frf'])==m['strict_broadband'],'broadband acceptance')
    require(0<m['compression_work']['work_share']<=1.00000001 and m['compression_work']['axial_n']<0 and
            m['hotspot']['part'] and m['governing']['buckling'],'mechanism evidence')
    ratios=utilization(spec,m,cap)
    floor=.28 if spec.bridge.span>=40000 else .38 if spec.bridge.span>=30000 else .55
    ratios.update(stress=m['stress_mpa']/250.,walking_floor=floor/m['hz'][0])
    require(set(ratios)==set(row['ratios']) and all(close(v,row['ratios'][k]) for k,v in ratios.items()),
            'omitted hard constraint')
    l2=row['l2']
    guard=l2['clash_guard']
    access=l2['interface']
    portal=l2['portal']
    require(l2['physics_sha256']==row['physics_sha256'] and guard['clash_count']==len(guard['clashes'])
            and guard['zero_clash']==guard['pass_']==(not guard['clashes'])
            and guard['zero_clash']==(guard['internal_mm3']==guard['bridge_mm3']==0.),'clash evidence')
    clearance=l2['clearance']
    gap=clearance.get('certified_lower_mm')
    if gap is None:
        gap={k:clearance[k]['mm'] for k in ('truck','structure')}
    require(clearance['cases']==m['states']+1,'missing loaded cases')
    flags=dict(clash_guard=guard['zero_clash'],deck_plate=l2['plate']['passed'],
               portal=portal['standing_mm']>=1825 and portal['width_mm']>=880
                   and min(portal['guide_mm'],portal['hook_mm'])>0,
               interface_lock=access['passed'] and access['interface_lock'] and not access['changed']
                   and access['access_unchanged'] and not access['reason'],
               loaded_clearance=gap['structure']>=150. and gap['truck']>0)
    verified=all(flags.values()) and max(ratios.values())<=1.
    require(flags==l2['flags'] and l2['verdict']==('PASS' if all(flags.values()) else 'FAIL')
            and clearance['clearance_pass']==flags['loaded_clearance']
            and row['verified']==row['feasible']==verified==(not row['failures']),'verification drift')
    expected={k for k,v in ratios.items() if v>1.}|{k for k,v in flags.items() if not v}
    require(set(row['failures'])==expected and
            row['objectives']==[row['mass_t'],row['stress_mpa'],max(row['broadband_frf_z'],row['broadband_frf_y'])],
            'objective or failure drift')
    lineage=row['lineage']
    diagnosis=trial['turns'][row['turn']-1]['diagnostics'] if row['turn'] and 'pigp' in row else row['failures']
    require(lineage['physics_sha256']==row['physics_sha256'] and
            lineage['structural_graph_sha256']==row['structural_graph_sha256'] and
            lineage['envelope_sha256']==t3_physics.envelope(base.name).envelope_sha256 and
            lineage['diagnosis_trace_sha256']==ac.seal(diagnosis) and
            lineage['l2_verdict']==l2['verdict'] and lineage['engineering_release'] is False,'lineage drift')
    return spec


def check_gp(trial,graphs):
    from ..m2_core.pigp_active_learning import feature_vector
    loop=ActiveLearningLoop(trial['trial_id'])
    for row,spec in zip(trial['rows'],graphs,strict=True):
        x=feature_vector(spec,row['metrics'])
        p=row['pigp']
        require(np.allclose(x,p['feature_vector'],rtol=1.e-12,atol=1.e-12),'feature identity')
        local=dict(row)
        loop.observe(local,x,loop.model.predict(x))
        equivalent(local['pigp'],p,'posterior drift')
        require(p['admitted']==(row['l2']['verdict']=='PASS' and row['solver_converged']),'bank poisoning')
        if p['admitted']:
            require(row['lineage']['evolution_event_ids']==[p['event_id']],'unlinked assimilation')
        else:
            require(p['bank_before']==p['bank_after'] and not row['lineage']['evolution_event_ids'],
                    'rejected observation in GP bank')
    equivalent(loop.events,trial['evolution_events'],'assimilation drift')
    for e in loop.events:
        require(e['zero_clash_verified'] and e['solver_converged'] and
                e['status']==('CALIBRATING' if e['post_update']['ood'] else 'EVOLVED_IN_DOMAIN')
                and all(math.isfinite(e[k+'_'+when]) for k in ('sigma','mae','p_safe')
                        for when in ('before','after')),'invalid online event')


def verify_diagnostics(trial,turn):
    tools=turn['diagnostics']
    require(set(tools)==set(diag.TOOLS) and turn['patient_index']<turn['before'],'diagnostic identity')
    patient=trial['rows'][turn['patient_index']]
    modal=tools[diag.TOOLS[0]]
    require(modal['peaks']==patient['metrics']['frf'] and modal['band_hz']==[1.35,3.30] and
            modal['damping_pct']==2. and modal['modes'],'broadband diagnosis')
    modes={p['mode'] for p in modal['modes']}
    require(modes==({i+1 for i,f in enumerate(patient['metrics']['hz']) if 1.35<=f<=3.3}|
                    {v['mode'] for v in modal['peaks'].values()}),'diagnosed mode inventory')
    for mode in modal['modes']:
        require(mode['total_strain_energy_nmm']>0 and mode['top_zones'] and
                mode['hz']==patient['metrics']['hz'][mode['mode']-1],'unmeasured modal energy')
    switch=(max(v['acc'] for v in modal['peaks'].values())>6 and
            patient['framing_mode']=='uniform' and patient['portal_stays']=='none')
    require(modal['failure_regime']==('topological_switch_required' if switch else 'parametric'),'failure regime')
    require(tools[diag.TOOLS[1]]['compression_work']==patient['metrics']['compression_work'] and
            tools[diag.TOOLS[1]]['hotspot']==patient['metrics']['hotspot'] and
            tools[diag.TOOLS[2]]['k_105']==patient['k_105'] and
            tools[diag.TOOLS[3]]['clash_guard_sha256']==ac.seal(patient['l2']['clash_guard']),
            'foreign diagnosis')
    equivalent(tools[diag.TOOLS[4]],diag.probe_coupled_interaction(dict(row=patient),trial['rows'][:4]),
               'non-physical interaction')
    corner=tools[diag.TOOLS[5]]['uq_corner']
    require(corner['point']==dict(rail_settlement_mm=.8,damping_pct=1.5,wind_factor=1.15,live_factor=1.1)
            and corner['states']>0 and len(corner['load_sha256'])==len(corner['response_sha256'])==64,
            'UQ diagnostic')



def receipts(trial,base,cap):
    blind=trial['arm']=='A3'
    chief=trial['ledger']=='B' or trial['arm']=='A4'
    turns=trial['turns']
    require((3<=len(turns)<=5) if chief else len(turns)==int(blind),'turn count')
    rows=trial['rows']
    previous=4 if chief else 0
    if chief:
        require(turns[0]['patient_index']==0 and all(x['source']=='factorial_probe' for x in rows[:4]),
                'missing baseline experiment')
    ids=[]
    for i,turn in enumerate(turns,1):
        rec=turn['receipt']
        key=rec['call_id']
        require(key==trial['trial_id']+f'_turn_{i}' and turn['turn']==i and turn['before']==previous
                and turn['before']<=turn['after']<=24,'turn time order')
        if blind:
            require(not turn['diagnostics'] and not trial['priors'] and not turn['feedback'],'blind LLM leakage')
            request=t3_live.prompt(base,cap,trial['seed'])
        else:
            verify_diagnostics(trial,turn)
            patient=rows[turn['patient_index']]
            errors=[dict(slot=x['slot'],recipe=x['recipe'],reason=x['category'],detail=x['detail'])
                    for x in trial['hallucinations'] if x['turn']==i-1]
            errors.extend(dict(slot=x['slot'],recipe=x['recipe'],reason='duplicate')
                    for x in trial['proposals'] if x['source']=='LLM' and x['turn']==i-1 and x['outcome']=='duplicate')
            require(turn['feedback']==errors,'interception not fed to next turn')
            request=t3_live.prompt(base,cap,trial['seed'],turn=i,diagnostics=turn['diagnostics'],
                    patient=t3_search.summary_row(patient),
                    history=[t3_search.summary_row(r) for r in rows[:previous]],feedback=errors,priors=trial['priors'])
        data=t3_live.receipt(key,request)
        folder=RUN/'sse'/key
        require(rec['record_sha256']==ac.sha(folder/'record.json') and rec['wire_sha256']==ac.sha(folder/'stream.sse')
                and rec['seal']==data['seal'] and rec['usage']==data['usage'] and rec['timestamp_utc']==data['timestamp_utc']
                and rec['request_sha256']==data['request_sha256'] and data['response_model']==protocol.MODEL,
                'wire evidence mismatch')
        answer=t3_live.decode_answer(data['raw'])
        recipes=answer.get('recipes',[])
        require(len(recipes)==turn['received'],'unreported recipe')
        proposed={a['slot']:a for a in trial['proposals'] if a['source']=='LLM' and a['turn']==i}
        for j,recipe in enumerate(recipes,1):
            require((j in proposed and proposed[j]['recipe']==recipe) or j in turn.get('unbudgeted',[]),
                    'missing live action')
        live_indices=[x['index'] for x in proposed.values() if x['outcome']=='evaluated']
        require(live_indices==list(range(previous,turn['after'])),'unattributed evaluation')
        for j in live_indices:
            row=rows[j]
            require(row['recipe']==recipes[row['slot']-1] and row['source']=='LLM' and row['turn']==i,
                    'unverified live provenance')
        previous=turn['after']
        ids.append(key)
    if turns:
        from .t3_ancestry import evidence
        genealogy=evidence(trial)
        require(genealogy['direct_live']+genealogy['additional_evaluations']+(4 if chief else 0)==protocol.N,
                'missing live budget ancestry')
        if not genealogy['direct_live']:
            require(blind and genealogy['method']=='single_shot_fragments'
                    and len(genealogy['ancestry'])==protocol.N and
                    all(link['live_slot'] is not None for link in genealogy['ancestry']),
                    'missing validated live fragment ancestry')
    return ids


def intercepts(t):
    rows=t['rows']
    issues=t['hallucinations']
    for a in t['proposals']:
        if a['source']!='LLM':
            continue
        if a['outcome']=='evaluated':
            r=rows[a['index']]
            if r['l2']['verdict']=='PASS':
                continue
            require(not r['verified'] and not r.get('pigp',{}).get('admitted',False),'unsafe acceptance')
        elif a['outcome']=='duplicate':
            continue
        require(any(i['turn']==a['turn'] and i['slot']==a['slot'] and i['recipe']==a['recipe']
                    for i in issues),'missing interception')
    local=SimpleNamespace(rows=rows,turns=t['turns'],issues=[dict(x) for x in issues])
    audit=t3_search.heal(local)
    require(audit==t['audit'] and local.issues==issues and audit['intercepted']==audit['invalid'],
            'interception accounting')


def controller_replay(t):
    """Recompute every A1/A2 decision from its seed and preceding sealed observations."""
    from random import Random
    observed=[]
    proposals=iter(t['proposals'])
    def consume(recipe,source,parents=None):
        attempt=next(proposals,None)
        require(attempt is not None and attempt['recipe']==recipe and attempt['source']==source
                and attempt['parents']==(parents or []),'unreproducible search decision '+t['trial_id'])
        if attempt['outcome']=='evaluated':
            require(attempt['index']==len(observed),'future observation')
            row=t['rows'][len(observed)]
            observed.append(row)
            return row
        return None
    controller=SimpleNamespace(propose=consume,rows=observed,rng=Random(t['seed']))
    if t['arm']=='A1':
        t3_search.nsga2(controller)
    else:
        require(t['arm']=='A2','non-deterministic arm')
        t3_search.heuristic(controller)
    require(len(observed)==protocol.N and next(proposals,None) is None,'unused search proposals')


def trial_integrity(t,digest):
    fid=t['bridge_id']
    require(t['protocol_sha256']==digest and t['schema']==protocol.SCHEMA and t['engineering_release'] is False,
            'trial seal and release')
    release_lock(t)
    base,cap=protocol.brief(fid)
    base=promote_t3(base)
    if t['ledger']=='A':
        require(not t['priors'] and t['seed'] in protocol.SEEDS and t['arm'] in ('A1','A2','A3','A4')
                and t['position'] is None,'Ledger A leakage')
    else:
        require(t['ledger']=='B' and t['arm'] in MODES and t['seed']==313 and ORDER[t['position']]==fid
                and all(x['source_bridge'] in ORDER[:t['position']] and
                        x['recipe_source'] in ORDER[:t['position']] for x in t['priors']),'Ledger B leakage')
    rows=t['rows']
    require(len(rows)==len({r['physics_sha256'] for r in rows})==24 and
            all(0<r['seconds']<=t['elapsed_s'] for r in rows) and
            all(x['seconds']<y['seconds'] for x,y in zip(rows,rows[1:])),'L1 budget and timing')
    s=screen.summary(rows)
    require(close(s['hv'],hypervolume(rows)) and (s['hv']>0)==bool(s['verified']) and
            (s['first_s'] is None)==(not s['verified']),'hypervolume or first time')
    equivalent(s,t['summary'],'summary drift')
    graphs=[physical_row(row,base,cap,i,t) for i,row in enumerate(rows)]
    costs=t['costs']
    require(costs['L0']==len(t['proposals']) and costs['L3']==0,'L0 or L3 accounting')
    for k in ('L1','L2'):
        require(costs[k]==24==sum(a[k] for a in t['proposals']) and all(a[k]==int(a['outcome']=='evaluated')
                for a in t['proposals']),'charged duplicate or grammar exception')
    accepted=[p for p in t['proposals'] if p['outcome']=='evaluated']
    require(all((p['index'],p['recipe'],p['physics_sha256'],p['source'])==
                (r['index'],r['recipe'],r['physics_sha256'],r['source']) for p,r in zip(accepted,rows,strict=True)),
            'proposal to observation drift')
    for p in accepted:
        require(all(0<=i<p['index'] for i in p['parents']),'future parent')
    if t['arm'] in ('A1','A2'):
        controller_replay(t)
    if t['arm']=='A1':
        require([r['source'] for r in rows]==['initial']+['random_population']*7+
                ['tournament_crossover_mutation']*16 and all(len(p['parents'])==2 for p in accepted[8:]),
                'NSGA-II generations')
    if t['arm']=='A2':
        require(rows[0]['source']=='initial' and all(r['source'] in ('mechanistic_neighbour','local_perturbation')
                for r in rows[1:]) and all(len(p['parents'])==1 for p in accepted[1:]),'rule search')
    if t['arm']=='A4' or t['ledger']=='B':
        check_gp(t,graphs)
    else:
        require(not any('pigp' in r for r in rows) and not t['evolution_events'],'undeclared surrogate')
    require(costs['pigp_screened']==sum('pigp' in r for r in rows) and
            costs['pigp_abstained']==sum(r['pigp']['prediction']['ood'] for r in rows if 'pigp' in r) and
            costs['diagnostic_uq_calls']==sum(bool(q['diagnostics']) for q in t['turns']),'PI-GP counts')
    ids=receipts(t,base,cap)
    for name in t3_search.TOKENS:
        require(costs[name]==sum(turn['receipt']['usage'][name] for turn in t['turns']),'usage drift')
    intercepts(t)
    return ids


def trials_integrity(a,b,digest):
    require(len(a)==96 and len(b)==36 and len({t['trial_id'] for t in a+b})==132,'trial inventory')
    ids=[]
    prereg=datetime.fromisoformat(ac.read(protocol.PLAN)['frozen_utc'])
    for number,t in enumerate(a+b,1):
        require(prereg<datetime.fromisoformat(t['received_utc'])<=datetime.fromisoformat(t['completed_utc']),
                'trial before freeze')
        ids.extend(trial_integrity(t,digest))
        if number%12==0:
            print('Verified trials',number,'of',len(a)+len(b),'wire records',len(ids),file=sys.stderr,flush=True)
    require(len(ids)==len(set(ids)) and set(ids)=={p.parent.name for p in (RUN/'sse').glob('*/record.json')}
            =={p.parent.name for p in (RUN/'sse').glob('*/stream.sse')},'shared or missing wire receipt')
    for position in range(1,len(ORDER)):
        previous=[datetime.fromisoformat(t['completed_utc']) for t in b if t['position']==position-1]
        next_start=[datetime.fromisoformat(t['received_utc']) for t in b if t['position']==position]
        require(max(previous)<=min(next_start),'prefix order barrier')
    return ids



def uq_integrity(log,trials,digest):
    from .t3_uq import champions
    fid=log['bridge_id']
    group=[t for t in trials if t['bridge_id']==fid]
    pool=champions(group)
    s=log['summary']
    release_lock(log)
    require(log['protocol_sha256']==digest and len(group)==8,'UQ cohort')
    if not pool:
        require(s['status']=='NO_VERIFIED_NOMINAL' and s['M']==0 and not s['perturbed_solves']
                and 'hardened_p_feasible' not in s,'unsolved UQ not applicable')
        return
    trial,champion=pool[0]
    verify_ensemble(log,trial,champion)


def verify_ensemble(log,trial,champion):
    """Verify UQ measurements after the caller has independently identified a winner."""
    require(trial['bridge_id']==log['bridge_id'] and champion['verified']
            and log['nominal_recipe']==champion['recipe'] and log['nominal_trial_id']==trial['trial_id'],
            'unverified or different UQ subject')
    s=log['summary']
    raw=log['nominal']
    alternatives=log['alternatives']
    require(s['M']==40 and s['nominal_trial']==trial['trial_id'] and log['nominal_index']==champion['index']
            and raw['physics_sha256']==champion['physics_sha256']==s['nominal_physics_sha256'] and
            s['nominal_p_feasible']==raw['p_feasible'] and s['nominal_mass_t']==raw['mass_t'] and
            s['nominal_mass_t']==champion['mass_t'],'UQ nomination mismatch')
    require(s['hardening_triggered']==(raw['p_feasible']<.95)==bool(alternatives),'hardening not attempted')
    require(s['perturbed_solves']==40*(1+len(alternatives)) and s['nominal_solves']==
            1+sum('result' in x for x in log['search'])+log.get('failure_recheck',0),'UQ cost accounting')
    studied=[q['result'] for q in log['search'] if 'result' in q]
    require(len({r['physics_sha256'] for r in studied}|{champion['physics_sha256']})==1+len(studied)
            and len(studied)<=12,'duplicate UQ search')
    for alt in alternatives:
        source=next(r for r in studied if r['physics_sha256']==alt['physics_sha256'])
        require(source['recipe']==alt['recipe'] and source['mass_t']==alt['mass_t'] and
                source['verified']==alt['nominal_verified'],'substituted hardening result')
    for design in [raw,*alternatives]:
        samples=design['samples']
        require(len(samples)==design['M']==40 and [x['point'] for x in samples]==t3_physics.perturbations(),
                'changed perturbation inventory')
        require(design['ensemble_sha256']==ac.seal(samples) and len({s['response_sha256'] for s in samples})>=24,
                'UQ response identity')
        require(sum(q['passed'] for q in samples)==design['passed'] and
                design['p_feasible']==design['passed']/40,'fabricated survival')
        for q in samples:
            require(q['physics_sha256']==design['physics_sha256'] and q['mass_t']==design['mass_t'] and
                    q['states']>0 and q['passed']==(all(q['flags'].values()) and max(q['ratios'].values())<=1.)
                    and q['passed']==(not q['failures']) and len(q['load_sha256'])==64 and
                    close(q['ratios']['FRF_Z'],q['broadband_frf_z']/6) and
                    close(q['ratios']['FRF_Y'],q['broadband_frf_y']/6) and
                    close(q['ratios']['buckling'],2/q['lambda_cr']) and
                    close(q['ratios']['overload'],1.5/q['k_105']),'UQ physical constraint drift')
        # The first sixteen corners form eight exact damping pairs over identical static conditions.
        for i in (0,1,2,3,8,9,10,11):
            a,b=samples[i],samples[i+4]
            require(a['load_sha256']==b['load_sha256'] and a['response_sha256']!=b['response_sha256']
                    and a['stress_mpa']==b['stress_mpa'] and a['lambda_cr']==b['lambda_cr']
                    and (a['broadband_frf_z']!=b['broadband_frf_z'] or a['broadband_frf_y']!=b['broadband_frf_y']),
                    'static and damped perturbation mismatch')
    best=min(alternatives,key=lambda x:(-x['p_feasible'],x['mass_t'],x['physics_sha256'])) if alternatives else raw
    require(s['hardened_p_feasible']==best['p_feasible'] and s['hardened_mass_t']==best['mass_t'] and
            s['hardened_physics_sha256']==best['physics_sha256'] and
            s['mass_delta_t']==best['mass_t']-raw['mass_t'] and
            s['robust_target_met']==(best['p_feasible']>=.95 and s['hardened_nominal_verified']),
            'UQ mass or survival drift')


def replay_standard(c, spec, rec):
    """Read the original APDL and every binary result using the stock T1 extractor."""
    import json
    from ..m1_physics import native, results
    from ..m1_physics.run_m1_physics_verify import _numerically_equal
    from ..m2_core import high_fidelity as hf
    from . import native_t3 as nt
    prepare=screen.bind(native.prepare, RUN=RUN, cad=nt.audited_cad, fabricate=screen.fabricate,
                        model=nt.normalized_system, deck=hf.deck)
    g,layout,folder,target,fast=prepare(spec, False)
    require(target==Path(rec['target']) and folder==Path(rec['cad'])
            and hf.deck(g,spec)==(target/'frame.inp').read_bytes(), 'native APDL or CAD drift')
    data,_,_=results.extract(spec,g,target,fast)
    audit=ac.read(target/'audit.json')
    require(data['job']==c['bridge_id'] and g['spring'] and _numerically_equal(json.loads(ac.encode(data)),audit),
            'T1 binary audit drift '+c['bridge_id'])
    require(ac.archive(target,audit,False)==ac.read(target/'archive.json'),'archive receipt drift')


def native_integrity(records,lock,trials):
    from . import native_t3, native_recovery, native_accounting
    require(len(records)==len(lock['champions'])==4 and lock['max_workers']==native_t3.MAX_WORKERS==1,
            'four locked serialized native evaluations required')
    require(ac.sha(native_t3.LOCK)==ac.sha(native_t3.DOC/'promotions.json'),'public lock')
    native_t3.immutable(native_t3.DOC/'promotions.json')
    finish=datetime.fromisoformat(lock['locked_utc'])
    rejected=[]
    for rec,c in zip(records,lock['champions'],strict=True):
        print('Re-extracting stored native files',c['bridge_id'],file=sys.stderr,flush=True)
        start=datetime.fromisoformat(rec['started_utc'])
        require(start>=finish,'overlapping heavy jobs')
        previous_finish=finish
        finish=datetime.fromisoformat(rec['finished_utc'])
        require(finish>start,'native elapsed time')
        require(c==rec['champion'] and rec['physics_sha256']==c['physics_sha256'],'changed native design')
        source=next(t for t in trials if t['trial_id']==c['trial_id'])
        require(source['rows'][c['index']]['verified'],'unverified promotion')
        path=RUN/'native'/(c['bridge_id']+'.json')
        result=path.with_suffix('.result.json')
        native_t3.immutable(path)
        require(ac.sha(path)==rec['input_sha256'] and ac.sha(result)==rec['result_sha256'],'native seal')
        for name,digest in rec['sources'].items():
            require(Path(name).is_relative_to(RUN) and ac.sha(Path(name))==digest,'native raw file drift')
        spec,cap=native_t3.spec_for(c)
        trace=ac.read(path)
        require(cap==trace['cap'] and trace['champion']==c and trace['promotion_sha256']==ac.sha(native_t3.LOCK)
                and all(trace['assessment']['flags'].values()) and trace['assessment']['verdict']=='PASS'
                and ac.read(result)['trace']==ac.sha(path), 'trace nomination')
        measured=native_t3.fusion(Path(rec['cad']))
        fields=native_t3.check_native(c,spec,trace,ac.read(result),measured)
        equivalent(fields,{k:rec[k] for k in fields},'native checks drift')
        require(rec['native_ansys_pass']==all(rec['native_checks'].values()) and rec['archive_readback']
                and rec['pending']==0,'native verdict drift')
        release_lock(rec)
        if 'conditioning_plan_sha256' in rec:
            old=native_recovery.check_proof(c,spec,rec,full=True)
            require(old and previous_finish<datetime.fromisoformat(old[0]['start_utc'])
                    and datetime.fromisoformat(old[-1]['end_utc'])<start,'overlapping retries')
            rejected.extend(old)
        else:
            replay_standard(c,spec,rec)
        require(previous_finish<datetime.fromisoformat(native_recovery.utc(Path(rec['cad']).stat().st_ctime)),
                'overlapping stock CAD')
        print('Binary and archive readback complete',c['bridge_id'],file=sys.stderr,flush=True)
    native_accounting.validate_inventory(records,rejected)
    release_lock(rejected)
    return rejected
