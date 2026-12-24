"""Multi-turn agent with JSON tool dispatch. A patch never acquires companion fields."""
import json
from .mechanistic_diagnosis import *
from ... import live_llm_provider as ll
from ..unified.genome import CATALOG

def ask(label,prompt,live):
    request=ll.outbound(dict(model='gpt-6.1-sol',stream=True,messages=[
        dict(role='system',content='Research simulation only. Reply with one compact JSON object. No certification.'),
        dict(role='user',content=encode(prompt).decode())]))
    key=label+'_'+ll.digest(request)[:20]
    path=RUN/'receipts'/(key+'.json')
    if live and not path.exists():
        path.parent.mkdir(exist_ok=True,parents=True)
        ll.transmit(request,key,path,timeout=150)
    rec=ll.read_record(path,key,request)
    require(rec['finish_reason']=='stop','truncated reply')
    return json.loads(ll.strip_fence(rec['raw'])),key

def patch(v,z,p):
    p=p.copy()
    zones=replace(z,**p.pop('zone_materials',{})).validate()
    if 'joint_details' in p:p['joint_details']=replace(v.joint_details,**p['joint_details'])
    require(set(p)<=set(SPACE),'action')
    return replace(v,**p),zones

SPACE={k:sorted(CATALOG[k]) for k in ('root_chord','lower_tie','ballast_bearer')}
SPACE.update(ballast_layers='integer 0..12',joint_details=dict(portal_diaphragm_mm=[0,10,12],
    portal_cheek_doubler_mm=[0,8,10,12],length_mm='420..600',sway_frame_bays='nonnegative int'),
    zone_materials=dict(keys=ZONES,choices=list(REG)))

def simulate_patch(p):
    v,z=patch(base(0),ZMAP[0],p)
    g=graph(BRIDGES[0],v,z,spatial=False)
    r=summary(g,solve(g))
    return metrics(g,r)

def metrics(g,r):
    plate=deck_plate_gate(g['zones']['deck_walkway'],g['thickness'])
    ratios=dict(stress=r['util'],live_arm=r['arm'][0],live_bay=r['bay'][0],
        total_arm=r['total'][0],total_bay=r['totalbay'][0],longitudinal=r['frf'][1][0]/6,
        vertical=r['frf'][2][0]/6,rail=1+(6-r['rail'])/6,overturn=r['ot'],plate=plate['ratio'],
        wheel=r['wheel']/g['design']['fields']['wheel_kn'])
    cv=sum(max(0,x-1) for x in ratios.values())
    return dict(kg=r['kg'],rmb=r['rmb'],stress=r['stress'],part=r['part'],rail=r['rail'],
        live_mm=r['arm'][1],frf_Z=r['frf'][1][0],frf_Y=r['frf'][2][0],hz=r['hz'],ratios=ratios,
        cv=cv,robust=1-max(ratios.values()),passed=bool(cv==0 and diagnose(380)['passed']))

def compact(x):
    if isinstance(x,dict):return {k:compact(v) for k,v in x.items()}
    if isinstance(x,(list,tuple)):return [compact(i) for i in x]
    return round(float(x),6) if isinstance(x,float) else x

def rank_member_sensitivity(p):
    base_result=simulate_patch(p)
    options=dict(root_chord=[(120,80,6),(140,80,8),(160,80,10),(180,80,12),(200,80,14)],
        lower_tie=SPACE['lower_tie'],ballast_layers=[0,1,2,3],ballast_bearer=SPACE['ballast_bearer'],
        joint_details=[dict(portal_cheek_doubler_mm=12),dict(sway_frame_bays=100)],
        zone_materials=[dict(root_truss='Q460C'),dict(end_tower='6082-T6',deck_walkway='5052-H32')])
    rows=[]
    for key,values in options.items():
        for x in values:
            q={**p,key:x}
            try:r=simulate_patch(q)
            except ValueError:continue
            dm=r['kg']-base_result['kg']
            dc=r['rmb']-base_result['rmb']
            row=dict(change={key:x},S_i=(base_result['cv']-r['cv'])/(1+abs(dm)+abs(dc)/10),
                dkg=dm,drmb=dc,worse=[k for k,v in r['ratios'].items() if v>base_result['ratios'][k]+.001],
                ratios=r['ratios'],hz=r['hz'])
            rows.append(row)
    return sorted(rows,key=lambda r:-r['S_i'])

def repair(live=False):
    history=[]
    refs=[]
    state={}
    for i in range(14):
        prompt=dict(deck='checker, grating couplers removed',brief=BRIDGES[0].fields,baseline=base(0).record(),available_actions=SPACE,
            task='Autonomously repair B02 with multiple member changes, minimize mass below 17390 kg. All ratios <=1. 2180/1800 compact portal. Live steel arm L/400. Both FRFs <=6 mm/s2/N. Explain stress, live and longitudinal mechanism. First diagnose, then rank, then simulate your own full patch relative to baseline. Use feedback until feasible, seek FRF margin. Only then finish. Never assume a size helps resonance. Each call returns a tool result.',
            tools=['diagnose_failure','rank_member_sensitivity','simulate_patch','finish'],
            reply='tool (string), reasoning (brief text), patch (object only for simulation, omit fields you do not change). Finish accepts last verified simulation.',
            history=history)
        reply,key=ask('repair'+str(i),prompt,live)
        refs.append(key)
        action=reply.get('tool')
        if live:print(action,reply.get('patch'),flush=True)
        try:
            if action=='diagnose_failure':result=simulate_patch({})
            elif action=='rank_member_sensitivity':result=rank_member_sensitivity(state)
            elif action=='simulate_patch':
                q=reply['patch']
                result=simulate_patch(q)
                state=q
            elif action=='finish' and state:
                r=simulate_patch(state)
                if r['passed'] and r['kg']<17390 and len(state)>=2 and {'diagnose_failure','rank_member_sensitivity'}<={h['call']['tool'] for h in history}:
                    return dict(patch=state,result=r,refs=refs,history=history,finish=reply)
                result='Not verified, continue.'
            else:result='Choose a listed tool'
        except (KeyError,TypeError,ValueError) as e:result=str(e)
        history.append(dict(call=reply,result=compact(result)))
    raise ValueError('repair exhausted')

if __name__=='__main__':
    r=repair(True)
    put(RUN/'repair_final.json',r)
    v,z=patch(base(0),ZMAP[0],r['patch'])
    cad(JOBS[0],BRIDGES[0],v,z,True)

def coupled_sensitivity(code):
    # Probe two interacting members on a mass-removal path. No companion patch is injected.
    h,t,tie,n,s=code
    p=dict(root_chord=(h,80,t),lower_tie=tie,ballast_layers=n,joint_details=dict(sway_frame_bays=s))
    r=simulate_patch(p)
    return dict(action=p,kg=r['kg'],z=r['frf_Z'],y=r['frf_Y'],stress=r['stress'],cv=r['cv'],
                live=r['ratios']['live_arm'],total=r['ratios']['total_arm'],part=r['part'])

def interaction_grid():
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(5) as pool:
        rows=list(pool.map(coupled_sensitivity,[(h,t,tie,n,s) for h,t in [(100,10),(120,8),(140,8),(160,10),(180,12),(200,14)]
                    for tie in SPACE['lower_tie'] for n,s in [(0,0),(1,0),(3,0),(5,0),(0,100),(3,100),(0,8)]]))
    put(RUN/'coupled.json',rows)

def resume(live=False):
    initial=read(RUN/'repair_final.json')
    failed=read(RUN/'ansys'/('EL1_35_4M_AUTO_REPAIR_d085e4dd3e')/'audit.json')
    probes=read(RUN/'coupled.json')
    history=[]
    refs=[]
    for i in range(11):
        prompt=dict(task='Your B02 repair passed fast simulation but failed native longitudinal FRF. Continue autonomous repair. Propose a multi-member patch relative to baseline using measured interaction sensitivities. Minimize mass below 17390 kg and retain substantial FRF margin for native transfer (prefer <4.5 both). Rail >=6. All ratios <=1. Explain tie, stress, incremental live and coupled FRF. JSON tool, patch for simulate_patch only, short justification. Call finish only after successful simulation.',
            baseline=base(0).record(),prior_patch=initial['patch'],native_failure=failed['metrics'],
            tools=['simulate_patch','rank_member_sensitivity','diagnose_failure','finish'],allowed=SPACE,history=history,
            sensitivity_columns='h t tie_index ballast sway_bays kg longitudinal vertical stress live total violation',
            interaction_study=[[a['root_chord'][0],a['root_chord'][2],SPACE['lower_tie'].index(tuple(a['lower_tie'])),
                a['ballast_layers'],a['joint_details']['sway_frame_bays'],*[round(r[k],3) for k in
                ('kg','z','y','stress','live','total','cv')]] for r in probes for a in [r['action']]])
        if i>=8:
            prompt.pop('interaction_study')
            prompt['task']='Choose finish to accept your most recent verified simulation as your proposed patch for native testing, or simulate_patch a NEW alternative. Zero violation means feasible in fast solver. Do not repeat a simulation. JSON tool, justification.'
        reply,key=ask('resume'+str(i),prompt,live)
        refs.append(key)
        tool=reply['tool']
        if live:print(tool,reply.get('patch'),flush=True)
        if tool=='finish' and history and history[-1]['call']['tool']=='simulate_patch':
            p=history[-1]['call']['patch']
            r=simulate_patch(p)
            if r['passed'] and r['kg']<17390 and len(p)>=2:
                return dict(refs=refs,history=history,finish=reply,patch=p,result=r)
        try:
            if tool=='simulate_patch':result=simulate_patch(reply['patch'])
            elif tool=='rank_member_sensitivity':result=rank_member_sensitivity({})
            else:result=failed['metrics']
        except (ValueError,TypeError,KeyError) as e:result=str(e)
        history.append(dict(call=reply,result=compact(result)))
    raise ValueError('no accepted patch')
