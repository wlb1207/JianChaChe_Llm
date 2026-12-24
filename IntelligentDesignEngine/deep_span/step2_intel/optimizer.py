from .chief import *
from functools import lru_cache

@lru_cache(None)
def has_mid(name):
    from ..mfg.mfg_assembly import modules
    l=ALL[name].layout
    return any(not steps and b>l['sides']['left']['toe'] and a<l['sides']['right']['toe']
               and not any(a<=r<=b for r in l['rails']) for a,_,b,_,steps in modules(l))

def identities(c,code):
    code=tuple(code)
    if has_mid(c.name):return {code}
    return {(*code[:2],t,*code[3:]) for t in WALL}

def result_path(name,i,seed):
    return RUN/('runs' if has_mid(name) else 'distinct')/f'{name}_{i}_{seed}.json'

def survivor(rows,n=12):
    """Deb constrained dominance, then normalized NSGA-II crowding."""
    good=[r for r in rows if r['feasible']]
    keep=[]
    while good:
        layer=front(good)
        ids={r['id'] for r in layer}
        good=[r for r in good if r['id'] not in ids]
        x=np.array([r['axes'] for r in layer])
        crowd=np.zeros(len(x))
        for a in x.T:
            order=a.argsort()
            crowd[order[[0,-1]]]=np.inf
            crowd[order[1:-1]]+=(a[order[2:]]-a[order[:-2]])/max(np.ptp(a),1.e-12)
        keep.extend(layer[i] for i in (-crowd).argsort())
        if len(keep)>=n:break
    return (keep+sorted([r for r in rows if not r['feasible']],key=lambda r:r['cv']))[:n]

@lru_cache(640)
def tangent(name,code):
    c=ALL[name]
    g,_,_=graph(vehicle(c,code),c)
    a=fs.linear(g)
    D=fs.sensitivity(g,a)
    return dict(freq=a['freq'][:3].tolist(),uy=float(fs.responses(a,fs.active(a))[3]),
        wall=D['wall']['analytic'].tolist(),depth=D['depth']['analytic'].tolist())

def direction(row,der):
    # Signed local loss derivative. Active constraints receive an extra penalty.
    grad=np.array([der['wall'],der['depth']])
    slope=(grad[:,5]/235+np.sign(der['uy'])*grad[:,3]/50+grad[:,4]/30000)
    for i,f in enumerate(der['freq']):
        if (not i or row['empf'][i]>=10) and 1.35<f<3.15:
            slope+=grad[:,i]*(1 if f<2.25 else -1)*4
    return 1 if slope[0]<0 else -1

def variation(c,elite,rng,seen,guided,gen,log,backend=None):
    # Same stochastic parent selection and budget for both sensitivity arms.
    top=elite[gen%min(3,len(elite))]
    if guided:
        der=(backend(tangent,tuple(top['code'])).result() if backend else tangent(c.name,tuple(top['code'])))
        sign=direction(top,der)
        log.append(dict(generation=gen+1,parent=top['id'],direction=sign,**der))
    pool=[]
    for attempt in range(800):
        j=len(pool)
        parent=top if guided and j<4 and attempt<30 else elite[min(rng.randrange(len(elite)),rng.randrange(len(elite)))]
        code=list(parent['code'])
        other=rng.choice(elite)['code']
        if not guided:
            if rng.random()<.22:code[0]=rng.choice(permitted(c))
            if rng.random()<.65:
                i=rng.randint(1,5)
                code[i]=other[i]
            i=rng.randint(1,5)
            code[i]=rng.choice(GAUGES[i-1])
        else:
            # Local catalog step only. No architecture or material flips.
            def step(i,s):
                options=GAUGES[i-1]
                idx=options.index(code[i])
                code[i]=options[max(0,min(len(options)-1,idx+s))]
            if j<4 and attempt<30:
                step(1,sign)
                if j or attempt:step(rng.randint(2,5),rng.choice([-1,1]))
            else:
                i=rng.randint(1,5)
                step(i,int(np.sign(other[i]-code[i])) if other[i]!=code[i] else rng.choice([-1,1]))
                if rng.random()<.5:step(rng.randint(1,5),rng.choice([-1,1]))
                if attempt>80:step(rng.randint(1,5),rng.choice([-2,2]))
        key=tuple(code)
        if key not in seen and not identities(c,key).intersection(pool):pool.append(key)
        if len(pool)==12:return pool
    raise RuntimeError('neighborhood exhausted')

def initial(c,rng):
    allowed=permitted(c)
    rng.shuffle(allowed)
    return [(0,8,6,5,5,8)]+[(allowed[j%len(allowed)],*(rng.choice(t) for t in GAUGES)) for j in range(17)]

def optimize(c,arm,seed,memory=None,flat=False,live=False,backend=None):
    rng=random.Random(seed+7919*c.fields['span_mm'])
    rows=[]
    seen=set()
    receipts=[]
    inher=[]
    events=[]
    gradients=[]
    coop=arm==ARMS[3]
    guided=arm!=ARMS[1]
    base=initial(c,rng)
    def charge(code,origin):
        code=tuple(code)
        require(code not in seen,'duplicate')
        seen.update(identities(c,code))
        if code==base[0]:
            r=read(RUN/'baseline'/(c.name+'.json'))
        elif backend:
            rows.append(dict(future=backend(evaluate_code,code),origin=origin,code=code))
            return
        else:r=evaluate_code(c.name,code)
        rows.append(dict(r,origin=origin,code=code))
    def barrier():
        if backend:
            for r in rows:
                if 'future' in r:r.update(r.pop('future').result())
    if arm==ARMS[0]:
        a=read(RUN/'fixed'/(c.name+'.json'))
        rng.shuffle(a)
        rows=[dict(r,origin='scale') for r in a]
    else:
        charge(base[0],'probe')
        if coop:
            codes,rr=request(c,seed,memory,live)
            receipts+=rr
            for code in codes:charge(code,'warm')
        elif memory:
            selected,errors=memory.recall(c,flat)
            for w,rule in selected:
                code=tuple(rule.code)
                if code in seen or code[0] not in permitted(c):continue
                if any(tuple(e.trigger['code'])==code for e in errors):continue
                charge(code,'transfer')
                inher.append(dict(source=rule.source,score=w,index=len(rows)-1))
        for code in base[1:]:
            if len(rows)==12:break
            if code not in seen:charge(code,'stratified')
        barrier()
        elite=survivor(rows)
        history=[hv(c,rows)]
        for gen in range(1,8):
            offspring=variation(c,elite,rng,seen,guided,gen,gradients,backend)
            start=len(rows)
            while len(rows)<start+12:
                stalled=len(history)>=3 and max(np.diff(history[-3:]))<.002
                if coop and not events and ((len(rows)==32 and not any(r['feasible'] for r in rows)) or
                       (len(rows)==start and stalled)):
                    rescue=dict(used=[r['code'] for r in rows],elite=[{k:r[k] for k in ('code','axes','violations','critical','margin')} for r in elite[:4]])
                    if not has_mid(c.name):rescue['ignore_mid_wall']=True
                    codes,rr=request(c,seed,memory,live,rescue=rescue)
                    events.append(dict(at=len(rows),reason='zero32' if len(rows)==32 else 'stall',references=rr))
                    receipts+=rr
                    for code in codes:charge(code,'rescue')
                else:
                    while offspring[0] in seen:offspring.pop(0)
                    charge(offspring.pop(0),'offspring')
            barrier()
            elite=survivor(elite+rows[start:])
            history.append(hv(c,rows))
    require(len(rows)==len({r['id'] for r in rows})==len({tuple(r['axes']) for r in rows})==96,'budget')
    checkpoints=[dict(evals=n,**score(c,rows[:n])) for n in range(12,97,12)]
    return dict(case=c.name,arm=arm,seed=seed,rows=rows,checkpoints=checkpoints,
        events=events,receipts=receipts,transfer=inher,gradients=gradients,engineering_release=False)

def ablation(name):
    import traceback
    c=ALL[name]
    for seed in range(3):
        for i,arm in enumerate(ARMS):
            p=result_path(name,i,seed)
            p.parent.mkdir(exist_ok=True)
            if not p.exists():
                try:
                    result=optimize(c,arm,seed,prior(c) if i==3 else None,live=True)
                    put(p,result)
                    print(p.stem,result['checkpoints'][-1],flush=True)
                except Exception:
                    traceback.print_exc()
    topology.cache_clear()

if __name__=='__main__':
    import concurrent.futures as cf
    with cf.ProcessPoolExecutor(7) as pool:
        list(pool.map(ablation,[c.name for c in CORE_16]))

