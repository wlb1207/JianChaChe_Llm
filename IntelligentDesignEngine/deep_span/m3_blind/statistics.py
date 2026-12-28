"""Family is the sampling unit. Neither seeds, orders nor candidates increase n."""
from itertools import product
from statistics import mean, median
from math import sqrt
import numpy as np
from . import require,ac
from .protocol import IDS,SEEDS,PAIRS,SECONDARY,ORDERS,LAYERS,ARMS
from ..m2_core.objectives_v2 import audit

SIGNS=np.array(list(product((-1,1),repeat=12)),float)
DRAWS=np.random.default_rng(20261225).integers(0,12,size=(30000,12))


def wilson(k,n):
    require(type(n) is int and type(k) is int and 0<=k<=n,'binomial counts')
    if not n:
        return dict(k=k,n=n,rate=None,ci=None)
    z=1.959963984540054
    phat=k/n
    center=(k+z*z/2)/(n+z*z)
    r=z*sqrt(k*(1-phat)+z*z/4)/(n+z*z)
    return dict(k=k,n=n,rate=phat,ci=[0. if not k else center-r,1. if k==n else center+r])


def paired(d):
    require(len(d)==12,'independent families only')
    if None in d:
        return dict(estimate=None,p=None,ci=None,extreme=None,n=12-d.count(None),delta=d)
    x=np.asarray(d,float)
    require(np.isfinite(x).all(),'nonfinite pair')
    extreme=int(np.count_nonzero(abs(SIGNS@x/12)>=abs(x.mean())-1e-12))
    return dict(estimate=float(x.mean()),p=extreme/4096,extreme=extreme,n=12,delta=d,
                ci=np.quantile(x[DRAWS].mean(1),[.025,.975]).tolist())


def holm(records):
    running=0.
    ranked=sorted(records,key=lambda r:1. if r['p'] is None else r['p'])
    for i,r in enumerate(ranked):
        running=max(running,min(1,(len(records)-i)*(1 if r['p'] is None else r['p'])))
        r['holm']=running if r['p'] is not None else None
    return records


def difference(x,y):
    return x-y if x is not None and y is not None else None


def trade(group,unique=True):
    rows=[r for t in group for r in t['rows'] if r['verified']]
    if unique:
        rows=list({r['physics_sha256']:r for r in rows}.values())
    if not rows:
        from ..m2_core.objectives_v2 import NAMES
        return dict(n=0,front=0,rho=[[None]*3 for _ in range(3)],
                    drops=[dict(dropped=k,retained=0,fraction=None) for k in NAMES])
    return audit([r['objectives'] for r in rows])


def conditional(x):
    measured=[v for v in x if v is not None]
    return median(measured) if measured else None


def blocks(trials,shadows):
    count=true=0
    recalls=0
    for t in trials:
        recalls+=len(t['recall'].get('anti',{}))
        for sha in t['vetoes']:
            outcome=shadows[(tag(t),sha)]
            count+=1
            true+=int(not outcome['verified'])
    return dict(recalled=recalls,true_blocks=true,false_blocks=count-true,blocks=count,
                requests=sum(t['counts']['veto_requests'] for t in trials))


def tag(t):
    stem='A'+str(t['arm']) if 'arm' in t else t['order']+'_M'+str(t['layer'])
    return f"{stem}_{t['family']}_{t['seed']}"


def compare(trials,shadows):
    family=[]
    arms=[]
    trades={fid:trade([t for t in trials if t['family']==fid]) for fid in IDS}
    by_arm={}
    for arm,name in enumerate(ARMS,1):
        group=[t for t in trials if t['arm']==arm]
        parts=[]
        for fid in IDS:
            ts=sorted([t for t in group if t['family']==fid],key=lambda t:t['seed'])
            require([t['seed'] for t in ts]==SEEDS,'seed pair')
            q=trade(ts)
            by_arm[f'A{arm}_{fid}']=q
            ss=[t['summary'] for t in ts]
            v=dict(arm=arm,family=fid,solved=int(any(t['solved'] for t in ss)),
                   runs_solved=sum(t['solved'] for t in ss),verified=sum(t['verified'] for t in ss),
                   L1_pass=sum(t['counts']['L2'] for t in ts),elapsed_s=mean(t['elapsed_s'] for t in ts),
                   first_s=conditional([t['first_s'] for t in ss]),
                   **{k:mean(t[k] for t in ss) for k in ('rate','hv','first25')},
                   **{'rho'+str(i+1)+str(j+1):q['rho'][i][j] for i,j in [(0,1),(0,2),(1,2)]},
                   **{'keep'+str(i+1):d['fraction'] for i,d in enumerate(q['drops'])},**blocks(ts,shadows))
            parts.append(v)
        family+=parts
        ok=[t['summary'] for t in group if t['summary']['solved']]
        arms.append(dict(arm=arm,name=name,solved=sum(v['solved'] for v in parts),
                both=sum(v['runs_solved']==2 for v in parts),runs=len(ok),
                first=conditional([v['first25'] for v in ok]),first_s=conditional([v['first_s'] for v in ok]),
                **{k:mean(v[k] for v in parts) for k in ('rate','hv','first25','elapsed_s')},
                verified=sum(v['verified'] for v in parts),L1_pass=sum(v['L1_pass'] for v in parts),
                wide_exceed=sum(v['wide_exceed'] for v in ok),**blocks(group,shadows),
                used=sum(len(t['meta'].get('used',[])) for t in group),
                first_before_model=sum(t['summary']['first25']<=t.get('probe_count',0) for t in group),
                first_direct=sum(t['summary']['first25']-1 in t['meta'].get('used',[]) for t in group),
                direct_verified=sum(t['rows'][j]['verified'] for t in group for j in t['meta'].get('used',[])),
                cumulative_s=sum(t['elapsed_s'] for t in group)))
    tests=[]
    table={(v['arm'],v['family']):v for v in family}
    for label,metrics in [('primary',['solved']),('secondary',SECONDARY)]:
        records=[]
        for i,j in PAIRS:
            for k in metrics:
                d=[difference(table[i,fid][k],table[j,fid][k]) for fid in IDS]
                records.append(dict(group=label,contrast=f'A{i}-A{j}',metric=k,**paired(d)))
        tests+=holm(records)
    return dict(arms=arms,family=family,comparisons=tests,within=trades,arm_within=by_arm,
                pooled=trade(trials,False),pooled_unique=trade(trials))


def transfer(delta):
    stats=paired(delta)
    x=np.asarray(delta)
    num=float(np.max(abs(x)))
    denom=float(abs(x).sum())
    net=float(abs(x.sum()))
    return dict(wins=int((x>1e-12).sum()),ties=int((abs(x)<=1e-12).sum()),losses=int((x< -1e-12).sum()),
                max_family=IDS[int(abs(x).argmax())] if num>1e-12 else None,
                share=100*num/denom if denom>1e-12 else None,net_share=100*num/net if net>1e-12 else None,
                **stats)


def ablate(trials,shadows):
    require(len(trials)==360,'incomplete layers')
    out=[]
    for order in [*ORDERS,'Pooled']:
        group=[t for t in trials if order in ('Pooled',t['order'])]
        columns={}
        for layer in range(5):
            for k in ('hv','rate','first25'):
                columns[layer,k]=[mean(t['summary'][k] for t in group if t['family']==fid and t['layer']==layer)
                                  for fid in IDS]
        for layer,name in enumerate(LAYERS):
            ts=[t for t in group if t['layer']==layer]
            row=dict(order=order,layer=layer,name=name,
                    **{k:mean(columns[layer,k]) for k in ('hv','rate','first25')},
                    first_solved=conditional_mean([t['summary']['first25'] for t in ts if t['summary']['solved']]),
                    solved_runs=sum(t['summary']['solved'] for t in ts),
                    nominations=sum(len(t['recall']['recipes']) for t in ts),**blocks(ts,shadows))
            for ref in (0,1):
                for k in ('hv','rate','first25'):
                    diff=[x-y for x,y in zip(columns[layer,k],columns[ref,k])]
                    row[f'{k}_vs_M{ref}']=transfer(diff) if k=='hv' else paired(diff)
            out.append(row)
    return out


def conditional_mean(x):
    return mean(x) if x else None

