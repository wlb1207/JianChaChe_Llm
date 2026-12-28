"""Reconstruct proposal streams against immutable observations, never invoke live transport."""
from datetime import datetime
import random
import re
import numpy as np

from . import ac,require,RUN,PLAN
from .protocol import a,b,ORDERS,IDS,SEEDS,N,brief
from .memory import retrieve,historical,lesson
from .screen import summary
from .statistics import tag
from . import blind_bench_12 as blind, memory_ablation_5layer as local,streams,shadow
from ..m2_core.objectives_v2 import utilization,f3_disturbance_risk


def check_row(row,s,cap):
    m=row['metrics']
    require(re.fullmatch('[0-9a-f]{64}',row['physics_sha256']) and all(k in a.ACTIONS for k in row['recipe']),
            'recipe hash')
    require(m['states']==(216 if s.bridge.slope else 132) and len(m['hz'])==m['modes'] and
            m['hz'][-1]>3.3 and min(m['hz'])>0,'modal support')
    for axis in 'ZY':
        peak=m['frf'][axis]
        wide=m['wide'][axis]
        require(1.5<=peak['drive']<=3 and 1.35<=wide['drive']<=3.3 and
                0<=peak['acc']<=wide['acc']+1e-9,'band consistency')
    ratios=utilization(s,m,cap)
    require(row['ratios']==ratios and row['r']=={k:max(0,x-1) for k,x in ratios.items()} and
            row['active']==max(ratios,key=ratios.get),'governing risk')
    obj=[sum(row['components'].values()),row['labor']['shop_h']+row['labor']['service_h'],
         f3_disturbance_risk(ratios)]
    require(np.allclose(row['objectives'],obj,rtol=1e-12) and row['feasible']==(obj[2]<=1),'objective')
    l=row['l2']
    require(bool(l)==row['feasible'] and row['verified']==bool(l and l['verdict']=='PASS'),'L2 eligibility')
    if l:
        p=l['portal']
        d=l['clearance']
        if 'certified_lower_mm' in d:
            x=d['certified_lower_mm']
            clear=x['truck']>0 and x['structure']>=150
        else:
            clear=d['minimum']['mm']>0 and d['structure']['mm']>=150
        flags=dict(fast=True,clearance=clear,plate=l['plate']['ratio']<=1,
                   access=p['standing_mm']>=1825 and p['width_mm']>=880 and min(p['hook_mm'],p['guide_mm'])>0)
        require(l['gate']['engineering_release'] is False and l['gate']['action']=='ABSTAIN_REQUIRE_HIGH_FIDELITY'
                and d['cases']==m['states'] and d['clearance_pass']==clear and l['flags']==flags
                and l['plate']['passed']==flags['plate'] and l['verdict']==a.verdict(flags),'L2 checks')


class Playback(a.Chief):
    def __init__(self,t):
        super().__init__(*brief(t['family']))
        self.t=t
        self.recall=t['recall']
        self.seen=set()

    def propose(self,recipe,adjoint=False):
        i=len(self.rows)
        row=self.t['rows'][i]
        self.counts['L0']+=1
        key='|'.join(recipe)
        if row['recipe']==recipe:
            require(key not in self.recall.get('anti',{}) and row['physics_sha256'] not in self.t['vetoes'],
                    'veto bypass')
            require(bool(row['metrics']['adjoint'])==adjoint,'adjoint')
            self.rows.append(dict(row))
            return self.rows[-1]
        e=self.t['events'][len(self.events)]
        self.events.append(e)
        require(e['recipe']==recipe,'proposal order')
        if 'hit' in e:
            require(0<=e['hit']<i and e['solver_cost']==0,'hit order')
            return self.rows[e['hit']]
        if 'veto' in e:
            sha=e['veto']
            block=self.t['vetoes'][sha]
            if sha not in self.seen:
                require(block['recipe']==recipe and block['before']==i and
                        block['rule']==self.recall['anti'][key] and block['rule'],'unsubstantiated veto')
                self.seen.add(sha)
            require(e['solver_cost']==0,'billed veto')
        else:
            require('rejected' in e,'unknown event')
        return None


def replay_search(t,history,receipts):
    o=Playback(t)
    arm=t.get('arm')
    seed=t['seed']
    rng=random.Random(seed+1000*int(t['family'][1:]))
    layer=4 if arm==4 else t.get('layer')
    expected={} if layer is None else retrieve(history,o.base,t['rows'][0],layer,arm==4)
    require(ac.seal(expected)==ac.seal(t['recall']),'prefix contamination '+tag(t))
    if arm==1:
        b.nsga(o,rng)
    elif arm==2:
        original=o.propose
        def flat_step(recipe):
            return original(b.mutate([],[],rng) if o.counts['L0']>=322 else recipe)
        o.propose=flat_step
        require(b.flat(o,rng)==t['meta']['neighbor'],'flat source')
    elif arm in (3,4):
        o.probe(7,2)
        require(len(o.interactions)==2 and o.interactions==t['interactions'],'interaction')
        request=streams.payload(o,seed)
        m=t['meta']
        require(streams.ll.digest(request)==m['request_sha256'] and 1<=len(m['attempts'])<=12,'payload')
        for i,r in enumerate(m['attempts']):
            name=f"{tag(t)}_{i:02}"
            recipes,x=streams.replay(name,request)
            require(x==r and (x['status']=='accepted')==(i==len(m['attempts'])-1),'first legal answer')
            receipts.append(x)
        require(t['counts']['tokens']==sum(x['total_tokens'] or 0 for x in m['attempts']),'cost')
        used=[]
        for k in recipes:
            if len(o.rows)==N:
                break
            prev=len(o.rows)
            o.propose(k)
            if len(o.rows)>prev:
                used.append(prev)
        require(m['used']==used,'model contribution')
        # Derived only after authenticating the exact packet. Never included in an online prompt.
        t['probe_count']=len(streams.ll.strict_loads(request['messages'][1]['content'])['evaluations'])
        while len(o.rows)<N:
            leaders=sorted(o.rows,key=b.ranking(o.rows))[:6]
            x,y=rng.sample(leaders,2)
            o.propose(b.mutate(x['recipe'],y['recipe'],rng))
    else:
        proposals=local.stream(o.base,seed)
        o.propose(next(proposals))
        for v in expected['recipes']:
            o.propose(v['recipe'])
        while len(o.rows)<N:
            o.propose(next(proposals))
    require(o.seen==set(t['vetoes']) and len(o.rows)==N and o.events==t['events']
            and o.counts['L0']==t['counts']['L0'],'proposal coverage')


def validate(t,digest,history,receipts):
    s,cap=brief(t['family'])
    r=t['rows']
    c=t['counts']
    require(datetime.fromisoformat(t['utc'])>=datetime.fromisoformat(ac.read(PLAN)['utc']) and
            t['protocol_sha256']==digest and cap==t['cap'],'unregistered')
    require(c['L1']==len(r)==len({q['physics_sha256'] for q in r})==N and c['L0']==N+len(t['events']) and
            c['L2']==sum(q['feasible'] for q in r) and c['L3']==0 and
            c['duplicates']==sum('hit' in e for e in t['events']) and
            c['veto_requests']==sum('veto' in e for e in t['events']),'accounting')
    if 'arm' in t:
        require(c['replayed']==0,'cross-run reuse')
    if t.get('arm',0)<3:
        require(c['tokens']==0 and not t.get('meta',{}).get('attempts'),'control model')
    last=0
    for i,q in enumerate(r):
        require(q['index']==i and last<=q['seconds']<=t['elapsed_s'],'chronology')
        last=q['seconds']
        check_row(q,s,cap)
        if 'sensitivity' in q:
            require(a.sensitivity(r[0],q)==q['sensitivity'],'signed intervention')
    require(t['summary']==summary(r),'trial statistics')
    replay_search(t,history,receipts)


def read_all(digest):
    trials=[]
    receipts=[]
    prior={seed:historical() for seed in SEEDS}
    shadows={}
    covered=set()
    def audit_blocks(t,p):
        for sha,block in t['vetoes'].items():
            f=shadow.file(t,sha)
            record=ac.read(f)
            require(record['protocol_sha256']==digest and record['trial_sha256']==ac.sha(p)
                    and record['block']==block and record['counts']['L1']==1 and
                    datetime.fromisoformat(record['utc'])>=datetime.fromisoformat(t['utc']),'shadow seal')
            q=record['row']
            check_row(q,*brief(t['family']))
            require(q['physics_sha256']==sha and q['recipe']==block['recipe'],'wrong counterfactual')
            shadows[tag(t),sha]=q
            covered.add(f)
    for job in blind.jobs():
        arm,fid,seed=job
        p=blind.path(*job)
        t=ac.read(p)
        require((t['arm'],t['family'],t['seed'])==job,'trial key')
        validate(t,digest,prior[seed] if arm==4 else [],receipts)
        if arm==4:
            prior[seed].append(lesson(t))
        audit_blocks(t,p)
        trials.append(t)
    require(len(trials)==len(list((RUN/'blind').glob('*.json')))==96,'orphan trial')
    require(len(receipts)==len(set(r['id'] for r in receipts)) and
            set(r['id'] for r in receipts)=={p.name for p in (RUN/'sse').iterdir()},'unreported SSE')
    ablations=[]
    memo={}
    for order,ids in ORDERS.items():
        for layer in range(5):
            for seed in SEEDS:
                history=[]
                for j,fid in enumerate(ids):
                    p=local.loc(order,layer,seed,fid)
                    t=ac.read(p)
                    require((t['order'],t['layer'],t['seed'],t['position'],t['family'])==(order,layer,seed,j,fid),
                            'trajectory key')
                    validate(t,digest,history,[])
                    if layer:
                        history.append(lesson(t))
                    for q in t['rows']:
                        key=fid,q['physics_sha256']
                        measured=ac.seal({k:q[k] for k in ('metrics','objectives','verified','l2')})
                        require(memo.setdefault(key,measured)==measured,'nondeterministic replay')
                    audit_blocks(t,p)
                    ablations.append(t)
    require(len(ablations)==len(list((RUN/'ablation').glob('*.json')))==360 and
            covered==set((RUN/'shadow').glob('*.json')),'missing or extra records')
    return trials,ablations,receipts,shadows

