"""Two paired seeds, six synthetic profiles. Fixed search grammar, budgets and HV reference."""
from dataclasses import asdict,replace
from pathlib import Path
import sys
import random
import time
import numpy as np
from . import DOC,RUN,initialize
from .active_mf_agent import Chief,call,ac,dsl,h,apply,require,l2,ACTIONS,frontier
from .objectives_v2 import audit
from ..m1_physics.graph_dsl import StructuralGraph,Bridge,Rails

ARMS=('Unguided_Graph_NSGA2','FlatRecipe_Plus_Rules','LLM_ZeroPlaybook_ActiveMF','LLM_CausalPlaybook_ActiveMF')
SEEDS=(211,977)
BUDGET=24
REF=(650000,1400,1.2)
# family, width, bottom, height, gauge, wind, rated, wheel limit, rails, shift,
# left/right barrier, slope, kg limit, alloy deck, initial sway coverage
PROFILES=(
    ('west_screen',28800,15000,3690,12500,260,17,18,2,-240,1450,0,1.8,13700,True,100),
    ('shallow_delta',24800,12800,3340,9400,220,16,16,2,0,0,0,0,11300,False,0),
    ('offset_cell',33800,19200,4020,15600,310,19,19,2,390,0,1700,2.3,14100,False,100),
    ('inclined_three',38600,24700,4160,20600,260,18,15,3,0,0,0,2.2,15100,True,100),
    ('median_screen',42400,27800,4230,24300,290,19,17,3,-300,1000,0,1.2,16500,False,0),
    ('wide_quad',44800,30700,4320,26600,235,18,14,4,0,0,0,1.6,17800,True,100))


def bridges():
    out=[]
    for name,w,b,H,g,q,P,W,n,x,L,R,slope,cap,mix,sway in PROFILES:
        bridge=Bridge.from_fields(h.case(name,w,b,H,g,q,P,W,n,x,L,R,slope=slope).fields)
        rails=Rails(tuple(np.linspace(-g/2,g/2,n)),40 if n>2 else 0,.4 if n>2 else 0)
        s=StructuralGraph(name,bridge,rails,P,P,sway_bays=sway)
        if mix:
            s=apply(s,['deck_6082-T6'])
        out.append((s,cap))
    return out


def hypervolume(points,ref=REF):
    """Exact union of minimization boxes by x slabs, y strips, suffix minima in z."""
    p=np.asarray(points,float).reshape(-1,3)/ref
    p=p[(p<1).all(1)]
    volume=0.
    for a,b in zip(sorted(set(p[:,0])),sorted(set(p[:,0]))[1:]+[1.]):
        q=p[p[:,0]<=a,1:]
        q=q[q[:,0].argsort()]
        volume+=(b-a)*np.diff(np.r_[q[:,0],1.])@(1-np.minimum.accumulate(q[:,1]))
    return float(volume)


def summarize(rows):
    ok=[r for r in rows if r['feasible']]
    points=[r['objectives'] for r in ok]
    return dict(n=len(rows),feasible=len(ok),first=ok[0]['index']+1 if ok else None,
                hv=hypervolume(points),front=len(frontier(points)))


def ranking(pop):
    """Deb feasibility ordering followed by non-dominated layers and crowding distance."""
    feasible=[r for r in pop if r['feasible']]
    order={}
    layer=0
    while feasible:
        idx=frontier([r['objectives'] for r in feasible])
        front=[feasible[i] for i in idx]
        distance=np.zeros(len(front))
        for v in np.array([r['objectives'] for r in front]).T:
            if np.ptp(v)==0:
                continue
            j=v.argsort()
            distance[j[0]]=distance[j[-1]]=np.inf
            distance[j[1:-1]]+=(v[j[2:]]-v[j[:-2]])/np.ptp(v)
        for r,dist in zip(front,distance):
            order[r['index']]=(layer,-dist)
        feasible=[r for i,r in enumerate(feasible) if i not in idx]
        layer+=1
    for r in pop:
        if not r['feasible']:
            order[r['index']]=(layer,sum(r['r'].values()))
    return lambda row:order[row['index']]


def mutate(a,b,rng):
    # Uniform recombination at member-group loci, then one or two residual mutations.
    fields={}
    for gene in a+b:
        locus=ACTIONS[gene][1]
        if locus not in fields or rng.random()<.5:
            fields[locus]=gene
    for _ in range(1+int(rng.random()<.3)):
        gene=rng.choice(list(ACTIONS))
        fields[ACTIONS[gene][1]]=gene
    return list(fields.values())[-7:]


def nsga(o,rng):
    o.propose([])
    pool=[]
    while len(o.rows)<BUDGET:
        prev=len(o.rows)
        limit=min(BUDGET,8 if not pool else prev+8)
        if pool:
            rank=ranking(pool)
        while len(o.rows)<limit:
            if pool:
                def tournament():
                    return min(rng.sample(pool,2),key=rank)['recipe']
                recipe=mutate(tournament(),tournament(),rng)
            else:
                recipe=rng.sample(list(ACTIONS),rng.randint(1,4))
            o.propose(recipe)
            require(o.counts['L0']<500,'no progress')
        union=pool+o.rows[prev if pool else 0:]
        pool=sorted(union,key=ranking(union))[:8]


def flat(o,rng):
    from .causal_playbook import training
    # Same measured sources as the causal arm, with no mechanism or interaction retrieval.
    sources=training()
    b=o.base
    def descriptor(s):
        return np.array([s.bridge.span/40000,(s.rails.positions[-1]-s.rails.positions[0])/25000,
                         len(s.rails.positions)/2,s.rated_capacity_kn/20,s.bridge.slope/3])
    eligible=[r for r in sources if r['family']!=b.name]
    nearest=min(eligible,key=lambda r:np.linalg.norm(descriptor(b)-descriptor(r['base'])))
    o.propose([])
    recipe=nearest['recipe']
    o.propose(recipe)
    fixed={'FRF_Z':['bottom_all','sway_0','outer_160','web_10','tie_100'],
           'FRF_Y':['root_180','mid_180','leg_160'],'wheel':['root_140','web_4','sway_0','deck_6082-T6'],
           'rail':['seat_10','seat_25','seat_50'],'mass':['sway_0','web_4','tie_60','outer_100'],
           'strength':['root_180','grade_Q460C','doubler_8'],'buckling':['root_180','web_8','bottom_all']}
    cycle=0
    while len(o.rows)<BUDGET:
        pool=sorted(o.rows,key=lambda r:r['objectives'][2])
        parent=pool[cycle%min(4,len(pool))]
        choices=fixed.get(parent['active'],['root_180','outer_160','leg_160'])
        gene=choices[cycle%len(choices)] if cycle%4!=3 else rng.choice(list(ACTIONS))
        prefix=recipe if cycle%3==0 else parent['recipe']
        o.propose((prefix+[gene])[-7:])
        cycle+=1
        require(cycle<400,'no progress')
    return nearest['family']


PROMPT="""You are a constrained bridge vehicle design agent. Return JSON only
{"mechanism":"one sentence","recipes":[["bottom_all","outer_160"], ...]}.
Give 10 DISTINCT coupled recipes of 1-5 strings from the allowed action names, applied from the
original each time. No other fields. Minimize f = purchase/haul RMB, fabrication/maintenance hours
and maximum normalized demand, feasibility f[2]<=1. Z and Y limit 6 at 2% damping in 1.5-3 Hz.
Use the active constraint, signed improvement S, adjoint and 4-cell interactions (negative
interaction favors the combination). Improve the front while respecting mass, contact and wheel
limits. Avoid duplicate designs. Only use supplied knowledge. This is a research screen."""


def guided(o,arm,seed,rng):
    o.probe(7,2)
    packet=o.packet()
    packet['allowed']=list(ACTIONS)
    packet['seed']=seed
    packet['allowed_semantics']='root/mid/outer/tie/leg depths mm, web thickness mm, seat kN/mm, extend/raise mm, sway bay count, bottom brace coverage, deck and grade substitution'
    rules=[]
    if arm==3:
        from .causal_playbook import recall
        rules=recall(o.base,o.rows[0]['active'])
    packet['rules']=rules
    out,row=call(f'pilot_{arm}_{o.base.name}_{seed}',PROMPT,packet)
    o.counts['tokens']+=row['usage']['total_tokens']
    proposals=out.get('recipes',[])
    require(isinstance(proposals,list),'invalid actions')
    blocks=[]
    used=[]
    def propose(recipe):
        return o.propose(recipe)
    for recipe in proposals:
        if len(o.rows)==BUDGET:
            break
        if isinstance(recipe,list) and 0<len(recipe)<=7 and all(isinstance(k,str) and k in ACTIONS for k in recipe):
            before=len(o.rows)
            r=propose(recipe)
            if r and len(o.rows)>before:
                used.append(r['index'])
    while len(o.rows)<BUDGET:
        leaders=sorted(o.rows,key=ranking(o.rows))[:6]
        a,b=rng.sample(leaders,2)
        propose(mutate(a['recipe'],b['recipe'],rng))
        require(o.counts['L0']+len(blocks)<500,'no progress')
    return dict(receipt=row['seal'],rules=[r['rule_id'] for r in rules],blocks=blocks,used=used)


def priority(row):
    # Predeclared across families. HV is computed per task, never merged across unlike briefs.
    a,b,c=np.array(row['objectives'])/REF
    return .15*a+.15*b+.70*c


def trial(job):
    arm,num,seed=job
    s,cap=bridges()[num]
    path=RUN/'pilot'/f'{arm}_{num}_{seed}.json'
    if path.exists():
        return ac.read(path)['summary']
    o=Chief(s,cap)
    rng=random.Random(seed+num*1000)
    meta={}
    if arm==0:
        nsga(o,rng)
    elif arm==1:
        meta['neighbor']=flat(o,rng)
    else:
        meta=guided(o,arm,seed,rng)
    require(len(o.cache)==len(o.rows)==BUDGET,'budget')
    best=min((r for r in o.rows if r['feasible']),key=priority,default=None)
    assessment=None
    if best:
        o.counts['L2']+=1
        assessment=l2(apply(s,best['recipe']),best)
    summary=summarize(o.rows)
    trace=dict(o.snapshot(),arm=arm,seed=seed,number=num,family=s.name,cap=cap,meta=meta,
               summary=summary,promoted=best['index'] if best else None,assessment=assessment)
    ac.put(path,trace)
    print(job,summary,round(trace['elapsed_s'],1),flush=True)
    return summary


def jobs(arms):
    return [(a,i,seed) for seed in SEEDS for i in range(len(PROFILES)) for a in arms]


def start(arms,n):
    from concurrent.futures import ProcessPoolExecutor,as_completed
    initialize()
    (RUN/'pilot').mkdir(exist_ok=True)
    ac.put(RUN/'pilot_plan.json',dict(profiles=PROFILES,arms=ARMS,actions=ACTIONS,ref=REF,
          budget=BUDGET,seeds=SEEDS,priority=[.15,.15,.70],level='L1 feasible, one L2 nominee per solved run'))
    with ProcessPoolExecutor(n) as executor:
        tasks=[executor.submit(trial,j) for j in jobs(arms)]
        for task in as_completed(tasks):
            task.result()


if __name__=='__main__':
    start([int(v) for v in sys.argv[2:]],int(sys.argv[1]))



def records():
    traces=[]
    for arm,num,seed in jobs(range(4)):
        t=ac.read(RUN/'pilot'/f'{arm}_{num}_{seed}.json')
        require((t['arm'],t['number'],t['seed'])==(arm,num,seed),'wrong trial')
        require(t['family']==PROFILES[num][0] and t['cap']==PROFILES[num][13],'wrong brief')
        require(t['counts']['L1']==len(t['rows'])==len({r['physics_sha256'] for r in t['rows']})==BUDGET,'budget')
        require(summarize(t['rows'])==t['summary'],'trial metrics')
        winner=min((r for r in t['rows'] if r['feasible']),key=priority,default=None)
        require(t['promoted']==(winner['index'] if winner else None),'nomination')
        if arm<2:
            require(t['counts']['tokens']==0 and 'receipt' not in t['meta'],'control contamination')
        else:
            require(t['counts']['tokens']>0 and t['interactions'] and t['rows'][0]['metrics']['adjoint'],
                    'missing active evidence')
        traces.append(t)
    return traces


def champion(trials):
    nominees=[t for t in trials if t['assessment'] and t['assessment']['verdict']=='PASS']
    require(nominees,'no L2 finalist')
    return min(nominees,key=lambda t:priority(t['rows'][t['promoted']]))


def check_champion(before=False,live=True):
    from .high_fidelity import attempt
    t=champion(records())
    s,cap=bridges()[t['number']]
    idx=0 if before else t['promoted']
    name='M2_PILOT_CONTROL' if before else 'M2_PILOT_CHAMPION'
    row=t['rows'][idx]
    spec=replace(apply(s,row['recipe']),name=name)
    path=RUN/'traces'/(name+'.json')
    if live and not path.exists():
        assessment=l2(spec,row,True)
        require(assessment['gate']['reasons'] or idx==t['promoted'],'escalation outside policy')
        ac.put(path,dict(t,index=idx,assessment=assessment,spec=asdict(spec),origin=s.name))
    saved=ac.read(path)
    require(saved['index']==idx and saved['rows']==t['rows'] and saved['origin']==s.name,'wrong pilot')
    return attempt(spec,path,live)


def comparison(trials):
    import statistics
    def distinct(group):
        points={r['physics_sha256']:r['objectives'] for t in group for r in t['rows'] if r['feasible']}
        return audit(list(points.values()))
    scores={}
    for i,arm in enumerate(ARMS):
        group=[t for t in trials if t['arm']==i]
        summary=[t['summary'] for t in group]
        counts=[s['first'] for s in summary if s['first']]
        n=sum(t['feasible'] for t in summary)
        total=sum(t['n'] for t in summary)
        scores[arm]=dict(feasible=n,total=total,rate=n/total,solved=len(counts),
            median_first=statistics.median(counts) if counts else None,first=[s['first'] for s in summary],
            mean_hv=statistics.mean(s['hv'] for s in summary),summed_seconds=sum(t['elapsed_s'] for t in group),
            duplicates=sum(t['counts']['duplicates'] for t in group),
            vetoes=sum(len(t['meta'].get('blocks',[])) for t in group),
            L2_pass=sum(bool(t['assessment'] and t['assessment']['verdict']=='PASS') for t in group),
            per_family={p[0]:[t['summary'] for t in group if t['number']==j] for j,p in enumerate(PROFILES)},
            unique=distinct(group))
    by_family={p[0]:distinct([t for t in trials if t['number']==i]) for i,p in enumerate(PROFILES)}
    obs=[r['objectives'] for t in trials for r in t['rows'] if r['feasible']]
    return dict(arms=scores,all_observations=audit(obs),unique=distinct(trials),by_family=by_family,
        family_stratified=[dict(retained=sum(t['drops'][i]['retained'] for t in by_family.values()),
            front=sum(t['front'] for t in by_family.values())) for i in range(3)])
