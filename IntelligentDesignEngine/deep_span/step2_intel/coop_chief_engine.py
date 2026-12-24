"""Discrete VehicleDesign search. Only wall changes share a compiled geometry."""
import numpy as np
import random
from dataclasses import replace
from functools import lru_cache
from .receipts import *
from .bridge_suite_22 import ALL,CORE_16
from .native import bind
from ..unified import fast_solver as fs,loads_gb3811 as gb
from ..unified.search import VehicleDesign,JointDetails,assembly,takeoff,mesh,build,trial
from ..mfg.walkability_gate import walkability_gate
from ..p2.pareto_engine import hypervolume

ARMS=('FixedMotherTemplate','NoLLM_Unguided_NSGA2','NoLLM_Sens_NSGA2','LLM_BayesianChief_Coop')
WALL=(4,5,6,8,10,12,14,16,18,20)
GAUGES=(WALL,WALL,WALL,(4,5,6,8,10),(6,8,10,12))
ATTR=('root_chord','mid_chord','outer_chord','web_section','portal_leg')
KINDS={'root chord':0,'mid chord':1,'outer chord':2,'vertical web':3,'gravity diagonal':3,'portal leg':4}
# Geometries define the interface contract. All five gauges vary independently.
# portal, family, zoning, depth, chord heights, lower tie index, bracing, ballast, joint, sway
FRAMES=(
 ('vertical','RHS','all_steel',1900,(140,120,100),0,'landing',1,0,0),
 ('a_frame','RHS','all_steel',1900,(100,100,100),0,'staggered',1,0,0),
 ('vertical','RHS','all_steel',1650,(180,120,140),2,'all',0,0,100),
 ('vertical','RHS','all_steel',1900,(180,120,100),0,'landing',0,12,0),
 ('vertical','RHS','all_steel',1850,(120,100,100),1,'ramps',0,0,0),
 ('a_frame','RHS','all_steel',1900,(120,100,100),0,'landing',0,0,0),
 ('vertical','RHS','hybrid_al',1850,(140,120,100),1,'alternate',0,0,0),
 ('vertical','CHS','all_steel',1800,(120,120,100),1,'portal',0,0,0),
 ('vertical','RHS','all_steel',1900,(180,120,100),3,'landing',3,12,0))
TIES=((60,50,4),(80,60,5),(80,80,6),(100,80,8))

def vehicle(c,code):
    k,*ts=code
    require(len(ts)==5 and all(type(t)==int and t in allowed for t,allowed in zip(ts,GAUGES)),'stock')
    if k>=10:
        a,b,z,d,H,t,layout,count,j,s='vertical','RHS','all_steel',1650,(100+20*(k-10),)*3,1,'all',0,0,0
        rails=2
    else:
        a,b,z,d,H,t,layout,count,j,s=FRAMES[k]
        rails=c.fields['rails']
    return VehicleDesign(dict(c.fields,rails=rails),rails,a,b,z,d,
        **{key:(h,80,w) for key,h,w in zip(ATTR,(*H,50,100),ts)},
        lower_tie=TIES[t],bottom_bays=layout,ballast_layers=count,
        ballast_bearer=(140,100,8) if t==3 else (120,80,8),joint_details=JointDetails(j,j,540,s))

def fixed():
    # One common stock scale, with root rounding up half steps and outer rounding down.
    for h in range(6):
        for i in range(16):
            yield (10+h,WALL[(i+1)//2],WALL[i//2],WALL[i//2],GAUGES[3][i//4],GAUGES[4][i//4])

def compile_geometry(v,c):
    layout=v.layout(c.envelope)
    m=assembly(v,layout)
    require(layout['brace']=='bottom_x','overhead')
    try:
        walkability_gate(layout,m)
        walk='OK'
    except ValueError as e:
        walk=str(e)
    items=takeoff(m['parts'])
    g=mesh(items,layout['rails'],False)
    projection=gb.projection(items)
    # Wall edits leave every exterior projection, node and mass allocation invariant.
    book=bind(gb.load_book,projection=lambda _:projection)
    model=bind(build,load_book=book)
    lengths={}
    groups=[[] for _ in ATTR]
    for i,b in enumerate(g['beams']):
        if b['kind'] in KINDS:
            groups[KINDS[b['kind']]].append(i)
    index={p['id']:i for i,p in enumerate(g['ledger'])}
    for i,p in enumerate(items):
        if p['kind'] in KINDS:
            lengths[index[p['id']]]=(KINDS[p['kind']],p['length_mm'])
    al=sum(p['total_mass_kg'] for p in items if p['material']=='6061-T6')
    weld=sum(p['joint']=='weld' for p in items)
    price=al*24+weld*16+v.rails*12500+sum('doubler' in p['kind'] for p in items)*165
    dia=[i for i,p in enumerate(items) if p['kind']=='portal diaphragm']
    def rebuild(u):
        beams=g['beams'].copy()
        ledger=g['ledger'].copy()
        area=[]
        for key,indices in zip(ATTR,groups):
            h,w,t=getattr(u,key)
            sec=['CTUBE',40-t,40,64] if u.chord_family=='CHS' and key.endswith('chord') else ['HREC',float(h),float(w),*([float(t)]*4)]
            area.append(fs.section(sec)[0])
            for i in indices:
                beams[i]=dict(beams[i],section=sec)
        for i,(idx,length) in lengths.items():
            ledger[i]=dict(ledger[i],kg=length*area[idx]*7.85e-6)
        masses=g['masses'].copy()
        for i in dia:
            h,w,t=u.root_chord
            kg=u.joint_details.portal_diaphragm_mm*(h-2*t)*(w-2*t)*7.85e-6
            for node,frac in ledger[i]['distribution']:
                masses[node-1]+=(kg-ledger[i]['kg'])*frac
            ledger[i]=dict(ledger[i],kg=kg)
        kg=sum(p['kg'] for p in ledger)
        graph=model(dict(g,kg=kg,ledger=ledger,beams=beams,masses=masses),u,layout,[],'trial')
        graph['cad_kg']=kg
        return graph,walk,price
    return rebuild

@lru_cache(14)
def topology(name,base):
    return compile_geometry(VehicleDesign(**json.loads(base)),ALL[name])

def graph(v,c):
    # Dimensions that move a node or an interface are always in the cache key.
    require(v.fields==dict(c.fields,rails=v.rails) and c.fields['scope']=='single','contract')
    normalized=replace(v,**{k:(*getattr(v,k)[:2],options[0]) for k,options in zip(ATTR,GAUGES)})
    return topology(c.name,encode(normalized.record()))(v)

def assess(v,c,g,walk,cost,a):
    low=fs.evaluate(g,a)
    cases=low['cases']
    al=np.array([b['mat']==2 for b in g['beams']])
    stress=[float(a['nominal'][sel].max(initial=0)) for sel in (~al,al)]
    sr=max(stress[0]/235,stress[1]/160)
    mass=g['kg']
    wheel=low['wheel_n']/1000
    freq=low['frequencies_hz']
    emp=low['empf_pct'].max(1)
    margin=min(max(1.5-f,f-3) for i,f in enumerate(freq) if i==0 or emp[i]>=10)
    minrail=min(t['min_rail_kn'] for t in cases.values())
    arm,bay=low['arm_ratio'],low['bay_ratio']
    ratio=wheel/c.fields['wheel_kn']
    gates=dict(stress=sr-1,arm=arm-1,bay=bay-1,wheel=ratio-1,
        mass=mass/(c.fields['mass_cap'] or np.inf)-1,
        modal=0 if margin>0 else .05-margin,
        bearing=max(p['contact_floor_kn']/max(.01,p['min_rail_kn'])-1 for p in cases.values()),
        contact=1 if min(p['min_contact_kn'] for p in cases.values())<=0 else 0,
        overturn=max(p['k_required']/p['k_ot']-1 for p in cases.values()),
        walk=int(walk!='OK'),rails=int(v.rails!=c.fields['rails']))
    violations={k:float(x) for k,x in gates.items() if x>0}
    return dict(id=v.digest(),axes=[mass,7.6*mass+cost,ratio,arm+bay+sr],
        stress=stress,peak=wheel,arm=arm,bay=bay,min_rail=minrail,walk=walk,
        k_work=min(x['k_ot'] for k,x in cases.items() if not k.startswith('LC5')),
        k_storm=min(x['k_ot'] for k,x in cases.items() if k.startswith('LC5')),
        frequencies=freq.tolist(),empf=emp.tolist(),margin=margin,
        critical=max(cases.values(),key=lambda x:x['stress_mpa'])['critical'],
        violations=violations,cv=sum(violations.values()),feasible=not violations,
        top_bottom_x=False,rails=v.rails)

def eval_design(v,bridge_case):
    g,walk,cost=graph(v,bridge_case)
    return assess(v,bridge_case,g,walk,cost,fs.linear(g))

def reference(c):
    m=8000+c.fields['span_mm']*.72
    return np.array([m,16*m+130000,1.25,3.5])

def front(rows):
    good=[r for r in rows if r['feasible']]
    if not good:return []
    a=np.array([r['axes'] for r in good])
    return [r for i,r in enumerate(good) if not ((a<=a[i]).all(1)&(a<a[i]).any(1)).any()]

def hv(c,rows):
    return hypervolume([np.array(r['axes'])/reference(c) for r in front(rows)],np.ones(4))

def benchmark():
    import time
    for c in (CORE_16[1],CORE_16[9],CORE_16[-1]):
        for i in (0,3,6,7,1):
            if c.fields['q355_only'] and i==6:continue
            try:
                v=vehicle(c,[i,10,8,6,5,8])
                t=time.perf_counter()
                g,w,_=graph(v,c)
                t1=time.perf_counter()
                r=eval_design(v,c)
                t2=time.perf_counter()
                q=fs.evaluate(trial(v))
                print(c.name,i,w,round(t1-t,3),round(t2-t1,3),g['kg']-q['mass_kg'],max(r['stress'])-q['stress_mpa'],r['violations'],flush=True)
            except Exception as ex:print(c.name,i,str(ex),flush=True)

@lru_cache(3600)
def evaluate_code(name,code):
    c=ALL[name]
    return dict(eval_design(vehicle(c,code),c),code=code)

def score(c,rows):
    return dict(hv=hv(c,rows),rate=sum(r['feasible'] for r in rows)/len(rows),
                first=next((i for i,r in enumerate(rows,1) if r['feasible']),97))

def fixed_run(name):
    c=ALL[name]
    path=RUN/'fixed'/(name+'.json')
    if not path.exists():
        rows=[evaluate_code(name,code) for code in fixed()]
        put(path,rows)
    print(name,'fixed',flush=True)

def baseline(name):
    c=ALL[name]
    path=RUN/'baseline'/(name+'.json')
    if not path.exists():
        row=evaluate_code(name,(0,8,6,5,5,8))
        put(path,row)

def start_fixed(name):
    try:
        baseline(name)
        if name[0]=='C':fixed_run(name)
    except Exception as ex:
        import traceback
        traceback.print_exc()

if __name__=='__main__':
    import concurrent.futures as cf
    for k in ('fixed','baseline','runs'):
        (RUN/k).mkdir(exist_ok=True)
    with cf.ProcessPoolExecutor(6) as pool:
        list(pool.map(start_fixed,[k for k in ALL if k[:3]!='B06']))

