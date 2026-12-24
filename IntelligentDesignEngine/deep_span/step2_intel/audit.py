"""Read back evaluations, memory prefix transitions, receipts and native files."""
from .codesign import *
from .statistics import measures,stage_stats,ablation_stats
from .native import BASE,av,mfg,sha,validation
from .bridge_suite_22 import B07_INCOMPLETE_BRIEF
from .receipts import INTAKE
from pathlib import Path
import re
import hashlib
import csv
import io
from collections import Counter

HERE=Path(__file__).resolve().parent
EVIDENCE=DOC/'deep_span_step2_intel_evidence.json'
REPORT=DOC/'deep_span_step2_intel_report.md'
ORIGIN=DOC/'origin_data'
FILES=('fig1_ablation_16bridges','fig2_sequential_learning_20bridges',
       'fig3_flagship34_pareto_and_lock','fig4_ansys_multi_arch_and_gp_evolution',
       'fig5_blind6_codesign_and_repair')
SEALS=dict(p1='12adc301',p2='373b2533',p3='fa0d0437',p4='1445b845',mfg_v2='da889a28',unified_step1='11038430')
JOBS=('REPAIR_BEFORE','REPAIR_AFTER',BLIND_6[0].name,BLIND_6[2].name)
BASE_COMMIT='6acd7f026741a164a0f211c58b09677cde6ba97d'
def digest(p):
    return hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest()

def prior_seals():
    out={}
    for k,prefix in SEALS.items():
        obj=read(DOC/f'deep_span_{k}_evidence.json')
        value=obj.pop('sha256')
        require(value.startswith(prefix) and value==seal(obj),'parent '+k)
        out[k]=value
    return out

def csv_bytes(rows):
    s=io.StringIO(newline='')
    writer=csv.DictWriter(s,fieldnames=sorted(rows[0],key=lambda k:(k not in ('bridge','k','case','n'),k)),lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return s.getvalue().encode('utf-8-sig')

def receipt(path):
    r=read(path)
    row=ll.read_record(path,path.stem,r['request'])
    require(row['request']['stream'] is True and row['request']['model']==ll.MODEL,'provider')
    return row

def arm_paths():
    return [result_path(c.name,i,s) for c in CORE_16 for i in range(4) for s in range(3)]
def curve_paths():
    return [RUN/'sequential'/f'SEQ_{k:02}_{t}.json' for k in range(1,21) for t in TRACKS]

@lru_cache(30000)
def design_id(name,code):
    return vehicle(ALL[name],code).digest()

def verify_budget(r,full=False):
    c=ALL[r['case']]
    rows=r['rows']
    require(len(rows)==len({t['id'] for t in rows})==len({tuple(t['axes']) for t in rows})==96,'physical uniqueness')
    for t in rows:
        require(not t['top_bottom_x'] and t['feasible']==(not t['violations']) and
                design_id(c.name,tuple(t['code']))==t['id'],'vehicle')
        if t['feasible']:
            require(t['walk']=='OK' and t['margin']>0 and t['rails']==c.fields['rails'] and
                    t['stress'][0]<=235 and t['stress'][1]<=160 and
                    max(t['arm'],t['bay'],t['axes'][2])<=1 and t['min_rail']>=6 and
                    t['k_work']>=1.5 and t['k_storm']>=1.25,'gate')
    require([a['evals'] for a in r['checkpoints']]==list(range(12,97,12)),'checkpoints')
    last=0
    for step in r['checkpoints']:
        q=rows[:step['evals']]
        require(step['rate']==sum(t['feasible'] for t in q)/len(q) and
            step['first']==next((i for i,t in enumerate(q,1) if t['feasible']),97)
            and last<=step['hv']+1e-12,'convergence')
        last=step['hv']
        if full:require(abs(hv(c,q)-last)<1.e-12,'HV replay')
    if r['arm'] in ARMS[2:] or 'k' in r:
        require(len(r['gradients'])==7,'sensitivity count')
        for g in r['gradients']:
            require(g['parent'] in {a['id'] for a in rows[:12*(g['generation']-1)]},'uncharged parent')
    if r['arm']==ARMS[3]:
        require(len(r['events'])<=1 and rows[0]['origin']=='probe','probe')
        refs=r['receipts']
        for i,e in enumerate(r['events']):
            n=e['at']
            h=[t['hv'] for t in r['checkpoints'] if t['evals']<=n]
            require((n==32 and not any(t['feasible'] for t in rows[:32])) or
                    (n%12==0 and len(h)>=3 and max(np.diff(h[-3:]))<.002),'rescue trigger')
        for origin,count in [('warm',3),('rescue',2*len(r['events']))]:
            actual=[u['code'] for u in rows if u['origin']==origin]
            require(len(actual)==count,'LLM budget')
            if count:
                ref=[t for t in refs if t.startswith(origin+'_')][-1]
                transcript=receipt(RUN/'receipts'/(ref+'.json'))
                req=json.loads(transcript['request']['messages'][-1]['content'])
                require(req['trial']['id']==rows[0]['id'] and all(x['source']!=c.name for x in req['rules']),'self retrieval')
                require(actual==json.loads(ll.strip_fence(transcript['raw']))['codes'],'charged proposals')
    else:require(not r['receipts'],'control contamination')

def verify_prefix(r,cold):
    k,track=r['k'],r['arm']
    c=STREAM[k-1]
    m=Memory.load(track,k)
    require(r['case']==c.name and r['prefix']==m.history,'stream')
    if track==TRACKS[0]:
        require(not r['transfer'] and not r['active'],'amnesia')
        return
    allowed=[rule.source for w,rule in m.recall(c,track==TRACKS[1])[0]]
    require(all(t['source'] in allowed and t['source']!=c.name for t in r['transfer']),'retrieval')
    updates=learn(c,k,m,r,cold,track==TRACKS[1])
    require(updates==r['updates'] and seal(m.snapshot())==seal(Memory.load(track,k+1).snapshot()),'posterior replay')

def verify_native(job,full=False):
    folder=BASE/job
    raw=read(folder/'verification.json')
    r=raw['native']['result']
    ticket=raw['native']['archive']
    g=read(folder/'graph.json')
    require(seal(g)==r['graph_sha256']==raw['anchor']['graph_sha256'] and
            seal(r)==raw['anchor']['audit_sha256']==ticket['audit_sha256'] and
            ticket['pending']==0 and r['warning_count']==r['error_count']==0 and
            len(r['cases'])==15 and seal(raw['design'])==g['design_sha256'],'native binding')
    av.check_log(folder)
    launch=read(folder/'launch.json')
    require(launch['exit_code']==0 and Path(launch['command'][0])==av.ac.fem.EXE and
            launch['input_sha256']==sha(folder/'frame.inp') and not (folder/'frame.lock').exists(),'launch')
    require(r['step']==sha(RUN/'cad'/job/(job+'.step')) and r['bom']==sha(RUN/'cad'/job/'cut.json')
            and raw['step']['internal_mm3']==raw['step']['bridge_mm3']==0,'STEP')
    if full:
        require(r['files_sha256']==av.hashes(folder),'binary readback')
        require(seal(av.ac.archive(folder,r,False))==seal(ticket),'WLB')
    dominant=[i+1 for i,(f,e) in enumerate(zip(r['frequencies_hz'],r['empf_pct'])) if
              (i==0 or max(e)>=10) and 1.5<=f<=3]
    if job=='REPAIR_BEFORE':
        require(r['stress_mpa']>235 and raw['status']=='nominal stress','failure')
    else:
        labels=[lc+s for lc in gb.FAMILY for s in ([''] if lc=='LC1' else ['-','+'])]
        require(set(g['cases'])==set(labels),'case keys')
        validation.validate(dict(g,cases={k:g['cases'][k] for k in labels}),r)
        require(raw['status']=='PASS' and not dominant,'repair')
    return dict(job=job,case=raw['case'],rails=raw['design']['rails'],status='FAIL' if job==JOBS[0] else 'PASS',
        stress_mpa=r['stress_mpa'],f1_hz=r['frequencies_hz'][0],lambda1=min(r['lambda_cr']),arm=r['tip_ratio'],
        bay=r['mid_ratio'],peak_kn=r['wheel_n']/1000,rail_min_kn=r['min_rail_kn'],dominant_in_band=len(dominant),
        errors=r['error_count'],warnings=r['warning_count'],archived=len(ticket['files']),pending=ticket['pending'],
        rework=int(job=='REPAIR_AFTER'),mass_kg=r['mass_kg'],step_sha256=r['step'],audit_sha256=seal(r))


def tables(a,b,stages,blind,dialogs,native,gp):
    fig1=[dict(bridge=r['case'],span_m=ALL[r['case']].fields['span_mm']/1000,arm=r['arm'],seed=r['seed'],
          evals=s['evals'],HV=s['hv'],E_first=s['first'],feasible_rate=s['rate'])
          for r in a for s in r['checkpoints']]
    fig2=[]
    for r in b:
        k=r['k']
        stage=next(s for s in stages if s['track']==r['arm'] and int(s['stage'][:2])<=k<=int(s['stage'][-2:]))
        fig2.append(dict(k=k,sequence=f'SEQ_{k:02}',bridge=r['case'],track=r['arm'],stage=stage['stage'],**measures(r),
            **{key:r[key] for key in ('active','promoted','archived','failures','positive','adverse')},
            **{'stage_'+key:v for key,v in stage.items() if key not in ('stage','track')}))
    d=dialogs[0]
    fig3=[]
    for phase in ('before','after'):
        for r in d[phase]:
            mass,cost,ratio,loss=r['axes']
            fig3.append(dict(bridge=d['case'],phase=phase,design_id=r['id'],architecture=r['code'][0],
                mass_kg=mass,cost_RMB=cost,wheel_kN=r['peak'],wheel_ratio=ratio,loss=loss,HV=d['hv_'+phase],
                preference=next((k for k,v in d['picks'].items() if phase=='after' and v==r['id']),'')))
    fig4=[]
    for metric in gp['curve']:
        n=metric['n']
        anchor=gp['anchors'][n-1]
        i=list(validation.METRICS).index(metric['metric'])
        job=next((r for r in native if r['job']==anchor['label']),{})
        fig4.append(dict(**metric,anchor=anchor['label'],python=anchor['python'][i],ansys=anchor['ansys'][i],
                  **{k:job.get(k,'') for k in ('rails','status','stress_mpa','lambda1','f1_hz','errors','warnings')}))
    fig5=[]
    for event in blind:
        fig5.append({k:event.get(k,'') for k in ('case','event','status','rails','stress_mpa','lambda1',
            'dominant_in_band','rework','initial','front','option','limit','unit','delta','cost','hv_before','hv_after')})
    return dict(zip(FILES,[fig1,fig2,fig3,fig4,fig5]))

def dialogue():
    out=[]
    for c in BLIND_6[3:5]:
        d=read(RUN/(c.name+'_conversation.json'))
        require(seal(d)==seal(negotiate(c,False)),'dialogue replay')
        require(d['initial']==0 and len(d['options'])==3 and len(d['after'])>=8 and
                len(set(d['picks'].values()))==4 and d['hv_after']<=d['hv_before']+1e-12,'negotiation')
        out.append(d)
    intake={}
    for name,prompt in INTAKE.items():
        reply,rid=ask(name,prompt)
        answer=reply['reply']
        intake[name]=dict(answer=answer,receipt=rid)
        if name.startswith('B07'):
            require('梁高' in answer and '轨距' in answer and not re.search('[0-9]',answer),'clarification')
        else:require('拒绝' in answer and '单层' in answer and '非伸缩' in answer,'scope')
    return out,intake

def produce(full=True):
    a=[read(p) for p in arm_paths()]
    b=[read(p) for p in curve_paths()]
    for j,r in enumerate(a):
        require((r['case'],r['arm'],r['seed'])==(CORE_16[j//12].name,ARMS[(j//3)%4],j%3),'pairing')
        verify_budget(r,full)
    for j,r in enumerate(b):
        require((r['k'],r['arm'])==(j//3+1,TRACKS[j%3]),'sequence key')
        verify_budget(r,full)
        verify_prefix(r,b[j-j%3])
    stages=stage_stats(b,TRACKS)
    gp=read(DATA/'gp_9.json')
    OnlineGPBank.load(DATA/'gp_9.json')
    native=[verify_native(job,full) for job in JOBS]
    for i,job in enumerate(JOBS):
        require(gp['anchors'][i+5]['audit_sha256']==native[i]['audit_sha256'],'anchor order')
    dialogs,intake=dialogue()
    blind=[dict(t,event=t['job']) for t in native]
    for d in dialogs:
        for i,o in enumerate(d['options'],1):
            blind.append(dict(case=d['case'],event='relaxation',status='CONFLICT',initial=d['initial'],option=i,**o))
        blind.append(dict(case=d['case'],event='lock',status='RESOLVED',front=len(d['after']),
            **{k:d[k] for k in ('limit','unit','hv_before','hv_after')}))
    blind.extend([dict(case=k,event='intake',status='CLARIFY' if k.startswith('B07') else 'REJECT') for k in intake])
    data=tables(a,b,stages,blind,dialogs,native,gp)
    hist=Counter(t['walk'] for r in a+b for t in r['rows'])
    calls={p.stem:receipt(p)['seal'] for p in sorted((RUN/'receipts').glob('*.json'))}
    used={t for r in a for t in r['receipts']}
    require(used<=set(calls),'missing SSE')
    summary=[]
    for arm in ARMS:
        group=[r for r in a if r['arm']==arm]
        mm=[measures(r) for r in group]
        summary.append(dict(arm=arm,**{k:float(np.mean([x[k] for x in mm])) for k in mm[0]},
            censored=sum(x['first']==97 for x in mm)))
    catalog=[dict(name=c.name,brief=c.brief,kind=c.kind,z=c.z,fields=c.fields,
        envelope=c.envelope.to_dict(),layout_sha256=seal(c.layout)) for c in ALL.values()]
    return dict(base=BASE_COMMIT,engineering_release=False,parents=prior_seals(),catalog=catalog,
        ablation=summary,statistics=ablation_stats(a),stages=stages,native=native,
        gp=gp['curve'],intake=intake,negotiations=dialogs,immunity=read(DATA/'immunity.json'),
        rescue_runs=sum(bool(r['events']) for r in a),walk=hist,receipts=calls,
        considered_receipts=len(used),tables=data,stream=[c.name for c in STREAM],
        runs=str(RUN),status='PASS')

def manifest():
    files=[*HERE.glob('*.py'),HERE.parents[1]/'tests/test_step2_intelligence.py',
           *DATA.rglob('*.json'),REPORT,*[ORIGIN/(k+'.csv') for k in FILES]]
    raw=[*arm_paths(),*curve_paths(),*(RUN/'receipts').glob('*.json'),*(RUN/'baseline').glob('*.json'),
         *RUN.glob('*_probe*.json'),*RUN.glob('*_conversation.json'),*RUN.glob('*_screen.json')]
    for job in JOBS:
        raw.extend(BASE/job/f for f in ('verification.json','frame.inp','frame.out','graph.json',
                    'archive.json','launch.json','audit.json','metrics.csv','apdl_audit.json'))
        raw.extend(RUN/'cad'/job/f for f in ('occt.json','parts.json','contacts.json','cut.json'))
    return {'repo':{p.relative_to(DOC.parent).as_posix():digest(p) for p in files},
            'run':{p.relative_to(RUN).as_posix():digest(p) for p in raw}}

