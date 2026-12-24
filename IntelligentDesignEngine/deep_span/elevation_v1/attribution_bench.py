"""Budgeted constrained selection. All calls and evaluations charged to the generating arm."""
from .free_repair_agent import *
from ..p2.pareto_engine import hypervolume
from scipy.stats import spearmanr
import random
from concurrent.futures import ProcessPoolExecutor

BR=(CORE_16[1],CORE_16[4],CORE_16[9],CORE_16[14],
    case('U01_26M_ASYM_TWIN',26000,12400,3600,8400,265,16,34,x=450,kind='双箱阶梯底'),
    case('U02_39M_3RAIL_BARRIER',39000,26900,4300,24200,280,19,34,3,R=1800))
ARMS=('Pure_LLM_Direct','Numerical_NoLLM','RulePrior_Plus_Numerical','LLM_Mechanistic_Coop')
SEEDS=(31,73)
BUDGET=12
TIES=sorted(SPACE['lower_tie'])
OPTIONS=[[100,120,140,160,180,200],[4,6,8,10,12,14,16],list(range(4)),list(range(6)),[0,1,2],[0,1]]
def evaluate(c,code,source):
    try:
        h,t,b,n,z,j=code
        require(all(type(x)==int and x in opt for x,opt in zip(code,OPTIONS)) and
                (not c.fields['q355_only'] or z==0),'stock or owner')
        v=VehicleDesign(c.fields,c.fields['rails'],truss_depth_mm=1900,bottom_bays='landing',
             root_chord=(h,80,t),lower_tie=TIES[b],ballast_layers=n,joint_details=JointDetails(12*j,12*j))
        zones=[ZoneMaterialMap(),COAST,FLAG][z]
        g=graph(c,v,zones,spatial=False)
        r=metrics(g,summary(g,solve(g)))
        return dict(code=code,source=source,**compact(r))
    except (ValueError,TypeError,KeyError,StopIteration) as e:
        return dict(code=code,source=source,passed=False,cv=1e6,error=str(e))

def axes(r):
    return [r['kg']/30000,r['rmb']/500000,-r['robust']]

def select(rows,size):
    # Deb feasibility first, non-dominated fronts then crowding distance.
    pool=[r for r in rows if r['passed']]
    elite=[]
    while pool and len(elite)<size:
        x=np.array([axes(r) for r in pool])
        dom=(x[:,None]<=x).all(2)&(x[:,None]<x).any(2)
        ids=np.where(~dom.any(0))[0]
        d=np.zeros(len(ids))
        for col in x[ids].T:
            ix=col.argsort()
            d[ix[[0,-1]]]=np.inf
            d[ix[1:-1]]+=(col[ix[2:]]-col[ix[:-2]])/max(np.ptp(col),1e-12)
        elite.extend(pool[ids[i]] for i in (-d).argsort())
        pool=[r for i,r in enumerate(pool) if i not in ids]
    return (elite+sorted((r for r in rows if not r['passed']),key=lambda r:r['cv']))[:size]

def proposals(c,seed,count,feedback,live):
    prompt=dict(bridge=c.fields,section_kind=c.kind,experiment_seed=seed,options=OPTIONS,
        order=['root height','root wall','tie index','ballast layers','material index','joint reinforcement flag'],
        tie_sizes=TIES,material_maps=[asdict(z) for z in (ZMAP[0],COAST,FLAG)],
        criteria='compact 2180/1800, rated steel L/400 arm, L/800 bay, total arm L/250, rail >=6 kN both signs 0.4mm multi-rail, both accelerances <=6 mm/s2/N, element stress and wheel and overturning. Minimize mass, fabrication cost and negative reserve. Owner Q355-only requires material index zero.',
        request=f'Propose exactly {count} distinct integer arrays with 6 entries each from respective options. JSON codes array and one sentence diagnosis.'+
        (' Diagnose active constraints and use the measured member sensitivities.' if feedback else ' Direct proposals without tools.'),
        **(dict(observations=feedback) if feedback else {}))
    reply,key=ask(('coop' if feedback else 'direct')+c.name+str(seed),prompt,live)
    codes=reply.get('codes',[])
    return (codes+[None]*count)[:count],key

def benefit(a,b):
    if 'kg' not in a or 'kg' not in b:return -1
    return (a['cv']-b['cv'])/(1+abs(a['kg']-b['kg'])+abs(a['rmb']-b['rmb'])/10)

def trial(index,arm,seed,live=True):
    c=BR[index]
    path=RUN/'bench'/f'{index}_{arm}_{seed}.json'
    if path.exists():return read(path)
    rows=[]
    rng=random.Random(seed)
    refs=[]
    def add(code,source):
        rows.append(evaluate(c,code,source))
    opts=[list(x) for x in OPTIONS]
    if c.fields['q355_only']:opts[4]=[0]
    if arm==0:
        codes,key=proposals(c,seed,BUDGET,None,live)
        refs.append(key)
        for q in codes:add(q,'model-only')
    else:
        if arm==2:
            wide=c.fields['span_mm']>=30000
            origin=[160 if wide else 120,10 if wide else 6,1,2 if c.fields['rails']==3 else 1,0,int(wide)]
        else:origin=[rng.choice(a) for a in opts]
        add(origin,'rule' if arm==2 else 'random')
        for k in (1,2,3):
            q=origin.copy()
            q[k]=rng.choice([x for x in opts[k] if x!=q[k]])
            add(q,'sensitivity')
        for r in rows[1:]:r['S_i']=benefit(rows[0],r)
        if arm==3:
            codes,key=proposals(c,seed,4,rows,live)
            refs.append(key)
            for q in codes:add(q,'tool-assisted')
        parents=select(rows,4)
        while len(rows)<BUDGET:
            for child in range(4):
                for attempt in range(100):
                    a,b=(parents[min(rng.randrange(4),rng.randrange(4))]['code'] for _ in range(2))
                    q=[rng.choice(pair) for pair in zip(a,b)]
                    if child==0 and attempt==0:
                        q=max(rows[1:4],key=lambda r:r['S_i'])['code'].copy()
                    k=rng.choice([i for i,x in enumerate(opts) if len(x)>1])
                    q[k]=rng.choice(opts[k])
                    if not any(r['code']==q for r in rows):break
                add(q,'NSGA-II')
            parents=select(parents+rows[-4:],4)
    require(len(rows)==BUDGET,'budget')
    rec=dict(bridge=c.name,arm=ARMS[arm],seed=seed,refs=refs,rows=rows)
    path.parent.mkdir(exist_ok=True,parents=True)
    put(path,rec)
    print(c.name,arm,seed,sum(r['passed'] for r in rows),flush=True)
    return rec

def stats(runs):
    rows=[r for run in runs for r in run['rows']]
    good=[r for r in rows if r['passed']]
    valid=[r for r in rows if 'kg' in r]
    rho=spearmanr([r['kg'] for r in valid],[r['rmb'] for r in valid]).statistic if len(valid)>1 else None
    return dict(n=len(rows),valid=len(valid),feasible=len(good),rate=len(good)/len(rows),runs=len(runs),
        solved=sum(any(r['passed'] for r in q['rows']) for q in runs),
        hv=np.mean([hypervolume([axes(r) for r in q['rows'] if r['passed']],[1,1,0]) for q in runs]),
        rho=rho if rho is not None and np.isfinite(rho) else None,
        by_source={s:[sum(int(r['passed']) for r in rows if r['source']==s),sum(1 for r in rows if r['source']==s)]
                   for s in sorted({r['source'] for r in rows})})

def jobs():
    return [(i,a,s) for s in SEEDS for i in range(6) for a in (0,3,1,2)]

if __name__=='__main__':
    with ProcessPoolExecutor(4) as pool:
        fs=[pool.submit(trial,*j) for j in jobs()]
        for f in fs:
            try:f.result()
            except Exception as exc:print(type(exc).__name__,str(exc)[:160],flush=True)
