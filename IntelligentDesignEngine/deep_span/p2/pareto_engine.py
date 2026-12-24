"""Discrete constrained NSGA-II on P1 graphs. No native solver dependency."""
from dataclasses import dataclass, replace
import random
import time
import numpy as np
from .. import CANONICAL_P1_CASES, DeepSpanSpec, Profile, build_graph, evaluate

ZONES = ("mid", "root", "outer")
CHORDS = ("upper_chord", "lower_chord")
KNOTS = ("mid", "shoulder", "tip_left", "tip_right")
RATIOS = ("max_stress_ratio", "max_compression_ratio", "max_local_ratio", "max_joint_ratio", "wheel_ratio")
AXES = ("mass_kg","cost_rmb","wheel_kn","loss","dfm","utilization","band_loss")
PREF = ("经济快交","高刚度高安全","低轮压护桥","均衡膝点")
# Positive weights, including the last three tie-breaking engineering objectives.
WEIGHTS = np.array([[2,8,1,1,4,1,1],[1,1,1,8,1,5,4],[1,1,12,1,1,1,1],[2,2,2,2,1,1,2]])
RHS = tuple(Profile("RHS",*p) for p in (
    (48,48,3),(60,60,4),(70,70,5),(80,80,5),(90,90,6),(100,100,6),
    (100,120,6),(120,130,6),(120,150,8),(140,160,8),(140,180,8),
    (160,180,10),(180,200,10),(200,200,12)))
CHS = tuple(Profile("CHS",d=d,t=t) for d,t in (
    (42,3),(48,4),(60,5),(76,5),(89,6),(100,6),(114,6),(140,8),(168,8),(194,10),(219,10)))
PORTAL = tuple(Profile("RHS",w,h,t) for w,h,t in (
    (90,100,6),(120,120,8),(150,140,8),(180,160,10),(200,160,12),(240,160,12),(260,180,12)))
TIES = RHS[4:10]+(Profile("RHS",120,180,8),Profile("RHS",120,150,10))
HOLLOW = RHS[4:]+CHS[5:]+tuple(Profile(f,b,h,tw=t,tf=t+2) for f in ("I","BOX")
    for b,h,t in ((120,180,8),(160,220,8),(180,250,10)))
STOCK = dict(portal_frame=PORTAL, transverse_tie=TIES, tower=RHS[2:6]+CHS[2:6],
             guardrail=RHS[:2]+CHS[:2], plan=RHS[:5]+CHS[1:5],
             diag_web=RHS[2:8]+CHS[3:7],vertical_web=RHS[2:7]+CHS[2:6],
             **{k:HOLLOW for k in CHORDS})


def spec_from(data):
    kw = {k:v for k,v in data.items() if k!="engineering_release"}
    kw["sections"] = {k:Profile(**v) for k,v in kw["sections"].items()}
    return DeepSpanSpec(**kw)


def reference(bridge):
    metres = bridge.deck_total_width_mm/1000
    return np.array([1000*metres,45000*metres,40.,10.])


def non_dominated_sort(points, violations=None):
    """Deb constraint domination. Equal nonzero violations are incomparable."""
    x = np.asarray(points,float)
    if not len(x):
        return []
    v = np.zeros(len(x)) if violations is None else np.array(violations)
    dom = (x[:,None]<=x).all(2) & (x[:,None]<x).any(2)
    dom = (dom & (v[:,None]==0) & (v==0)) | (v[:,None]<v)
    count = dom.sum(0)
    layers = []
    while len(ids:=np.flatnonzero(count==0)):
        layers.append(ids.tolist())
        count[ids] = -1
        count -= dom[ids].sum(0)
    return layers


def hypervolume(points, ref):
    """Exact union of [point,ref] boxes, using slabs and a 2-D staircase."""
    r = np.asarray(ref,float)
    a = np.asarray(points,float).reshape(-1,len(r))
    def sweep(x,d):
        if not len(x):
            return 0.
        if d==1:
            return r[0]-x.min()
        x = x[x[:,d-1].argsort()]
        if d==2:
            return np.diff(x[:,1],append=r[1]) @ (r[0]-np.minimum.accumulate(x[:,0]))
        return sum(width*sweep(x[:i+1,:-1],d-1)
                   for i,width in enumerate(np.diff(x[:,-1],append=r[d-1])) if width)
    return float(sweep(a[(a<r).all(1)],len(r)))


def envelope(rows):
    rows = list({x["id"]:x for x in rows}.values())
    if not rows:
        return []
    return [rows[i] for i in non_dominated_sort([x["axes"][:4] for x in rows])[0]]


def hv(rows, ref):
    return hypervolume([x["axes"][:4] for x in rows],ref)/np.prod(ref)


def project_preferences(rows):
    """Increasing the weight t on a positive scalarization cannot worsen it.
    Add the optimality inequalities at t and t' to cancel the base score.
    """
    a = np.array([x["axes"] for x in rows])
    z = (a-a.min(0))/np.maximum(np.ptp(a,axis=0),1e-12)
    base = z.sum(1)
    picks = {}
    for name,w in zip(PREF,WEIGHTS):
        target = z@w if name!=PREF[-1] else np.linalg.norm(z*w,axis=1)+.05*base
        path = [int(np.argmin(base+t*target)) for t in (0,.1,.5,1,2,5,20,100)]
        picks[name] = dict(id=rows[path[-1]]["id"],axes=a[path[-1]].tolist(),
                           inverted=int((np.diff(target[path])>1e-10).sum()),
                           trace=target[path].tolist(),engineering_release=False)
    return picks


def band_margin(freq, participation):
    return min(max(1.5-f,f-3.) for i,f in enumerate(freq) if not i or max(participation[i])>=.1)


def score(g,r,buffer=0.):
    d = r.diagnostics
    m = band_margin(r.frequencies,r.participation)
    util = max(d[k] for k in RATIOS)
    v = sum(max(0.,d[k]-1) for k in RATIOS)
    v += max(0,1.5-d["kq"])+max(0,-d["adhesion_reserve_n"]/1000)
    v += max(0,(1e-6-d["min_contact_n"])/5000)+max(0,(150-d["clearance_mm"])/150)
    if m<=buffer:
        v += .02+buffer-m
    loss = ((r.responses[6]+r.responses[7])/(g.bridge.deck_total_width_mm/1000)
            + d["peak_vertical_m_s2"]/.5 + d["peak_lateral_m_s2"]/.2 + .2/(.1+max(0,m)))
    a = [r.takeoff.mass_kg,r.takeoff.cost_rmb,r.responses[8]/1000,loss,
         r.takeoff.dfm,util,1/(.1+max(0,m))]
    if not np.isfinite([*a,v]).all():
        raise ValueError("non-finite objective")
    return dict(id=g.spec.sha256,spec=g.spec.to_dict(),axes=list(map(float,a)),cv=float(v),
                margin=float(m),diagnostics=d,py=r.responses.tolist(),engineering_release=False)


@dataclass
class Trial:
    s: DeepSpanSpec
    row: dict
    sens: object = None
    splices: tuple = ()
    rank: int = 0
    crowding: float = 0.

    @property
    def order(self):
        return self.rank,-self.crowding


def select(pool,n,ref):
    a = np.array([p.row["axes"][:4] for p in pool])/ref
    chosen = []
    for rank,ids in enumerate(non_dominated_sort(a,[p.row["cv"] for p in pool])):
        x = a[ids]
        dist = np.zeros(len(ids))
        for col in x.T:
            o = col.argsort()
            if col[o[0]]!=col[o[-1]]:
                dist[o[[0,-1]]] = np.inf
                dist[o[1:-1]] += (col[o[2:]]-col[o[:-2]])/np.ptp(col)
        for i,d in zip(ids,dist):
            pool[i].rank,pool[i].crowding = rank,d
        chosen.extend(sorted((pool[i] for i in ids),key=lambda p:p.order))
        if len(chosen)>=n:
            break
    return chosen[:n]


class UnguidedNSGA2:
    fixed = guided = False

    def __init__(self,bridge,spec,seed=17,locks=None,buffer=0.,population=16,gp=None):
        self.b,self.base,self.rng = bridge,spec,random.Random(seed)
        self.seed,self.locks,self.buffer,self.n = seed,locks or {},buffer,population
        self.cap = bridge.walkway_to_soffit_mm+100.
        self.ref = reference(bridge)
        self.count = 0
        self.gp = gp

    def constrain(self,s):
        if not self.locks:
            return s
        sections = {**s.sections,**self.locks.get("sections",{})}
        if self.locks.get("rhs"):
            for k,p in sections.items():
                if p.family!="RHS":
                    sections[k] = min(RHS,key=lambda q:abs(q.h-(p.d or p.h)))
            s = replace(s,stays=(),materials={},deck_type="steel_grating",plate_mm=4.)
        if self.locks.get("steel_tower"):
            s = replace(s,materials={**s.materials,"tower":"Q355B"})
        return replace(s,sections=sections)

    def initial(self,i):
        c = self.rng.choice
        if self.fixed:
            p = c(RHS[4:])
            sec = {k:c([p for p in items if p.family=="RHS"]) for k,items in STOCK.items()}
            sec.update(dict.fromkeys(CHORDS,p))
            sec["transverse_tie"] = c(TIES[:3])
            rails = self.base.rail_positions_mm
            return replace(self.base,sections=sec,rail_positions_mm=(rails[0],rails[-1]),
                           wheel_count=12,depth_profile_mm=1600.,horizontal_bracing="bottom_x",
                           materials={},stays=(),deck_type="steel_checkered",plate_mm=4.,
                           local_reinforcements=(),portal_style="vertical")
        # Stratify by accessible headroom, section scale and wind exposure.
        high = i%4!=3
        h = self.cap if high else c([1550.,1750.,self.cap*.85])
        depth = {k:h for k in KNOTS}
        if i%3:
            for k in ("mid","tip_left","tip_right"):
                depth[k] = max(min(2300.,h),h-c([0,100,200,350]))
        heavy = i%4==0
        wind = self.base.work_wind_pa>200
        sec = dict(portal_frame=c(PORTAL[3:] if high else PORTAL),
                   transverse_tie=c((TIES[-2:] if heavy else TIES[2:]) if self.cap>=2900 else TIES[1:3]),
                   tower=c(CHS[4:7]),guardrail=CHS[0],plan=c(CHS[2:5]),
                   diag_web=c(CHS[5:7] if heavy else CHS[3:6]),vertical_web=c(CHS[3:5]))
        for z in ZONES:
            p = c(RHS[9:12] if heavy else RHS[5:9])
            if i%5==3:
                p = c(HOLLOW)
            for group in CHORDS:
                sec[z+"."+group] = p
        deck = "steel_grating" if wind or i%3==2 else "aluminum_checkered"
        return replace(self.base,sections=sec,depth_profile_mm=depth,stays=(),wheel_count=12,
                       materials={"tower":c(["6061-T6","Q355B"]) if i%2 else "6061-T6"},
                       portal_style="vertical",car_width_mm=c([1900.,2100.,2350.,2600.]),
                       horizontal_bracing="top_bottom_x" if h>=2300 else "bottom_x",
                       deck_type=deck,plate_mm=4.,counterweights=())

    def size(self,s):
        c = self.rng.choice
        sec = s.sections.copy()
        k = c(list(sec))
        group = k.split(".")[-1]
        options = [p for p in STOCK[group] if p!=sec[k] and (not self.fixed or p.family=="RHS")]
        sec[k] = c(options)
        if self.fixed and group in CHORDS:
            sec.update(dict.fromkeys(CHORDS,sec[k]))
        return replace(s,sections=sec)

    def cross(self,s,t):
        toss = lambda:self.rng.random()<.5
        sec = {k:v if toss() else t.sections[k] for k,v in s.sections.items()}
        if self.fixed:
            sec["lower_chord"] = sec["upper_chord"]
            return replace(s,sections=sec)
        keys = ("depth_profile_mm","horizontal_bracing","materials","wheel_count",
                "portal_style","car_width_mm","counterweights","local_reinforcements","stays")
        return replace(s,sections=sec,**{k:getattr(t,k) for k in keys if toss()})

    def mutate(self,s,parent):
        c = self.rng.choice
        if self.fixed or self.rng.random()<.48:
            return self.size(s)
        k = self.rng.randrange(10)
        if k==0:
            depth = s.depth_profile_mm.copy()
            key = c(KNOTS)
            depth[key] = min(self.cap,max(1400,depth[key]+c([-300,-150,150,300])))
            return replace(s,depth_profile_mm=depth)
        if k==1:
            return replace(s,portal_style=c(["vertical","a_frame","portal_knees"]))
        if k==2:
            return replace(s,horizontal_bracing=c(["none","k_plan","bottom_x","top_bottom_x"]))
        if k==3:
            return replace(s,deck_type=c(["steel_checkered","steel_grating","aluminum_checkered"]),
                           plate_mm=c([4.,5.,6.]))
        if k==4:
            return replace(s,wheel_count=c([4,6,8,12]))
        if k==5:
            weights = tuple(dict(mass_kg=c([100,250,500]),x_mm=x) for x in s.rail_positions_mm)
            return replace(s,counterweights=() if s.counterweights else weights)
        if k==6:
            joints = tuple(dict(x_mm=x,thickness_mm=c([6.,8.,10.])) for x in s.rail_positions_mm)
            return replace(s,local_reinforcements=() if s.local_reinforcements else joints)
        if k==7:
            cuts = tuple(dict(x_mm=x,length_mm=l,alpha_j=c([.65,.85,.95])) for x,l,_ in parent.splices)
            return replace(s,splice_joints=cuts or "auto")
        if k==8:
            stays = tuple(dict(side=side,arm_frac=.8,mast_height_mm=self.cap-270,material="Q460C",
                               profile=Profile("CSOLID",d=c([24,32,40])),mode="tension_only")
                          for side in ("left","right"))
            return replace(s,stays=() if s.stays else stays)
        return replace(s,materials={"tower":c(["6061-T6","Q355B","Q460C"])})

    def child(self,pop):
        def winner():
            return min(self.rng.sample(pop,2),key=lambda p:p.order)
        a,b = winner(),winner()
        if self.guided and a.sens and self.rng.random()<(.86 if a.row["cv"] else .55):
            return self.directed(a)
        s = self.cross(a.s,b.s) if self.rng.random()<.75 else a.s
        return self.mutate(s,a)

    def trial(self,s):
        try:
            g = build_graph(self.b,s)
            r = evaluate(g,sensitivities=self.guided)
            row = score(g,r,self.buffer)
            if self.gp is not None:
                from .residual_gp import features
                pred = self.gp.predict(features(g,r.responses))
                center = r.frequencies[:2]*np.exp(pred["delta_mean"][:2])
                spread = pred["half_log95"][:2]
                for i,(lo,hi) in enumerate(zip(center*np.exp(-spread),center*np.exp(spread))):
                    if (i==0 or max(r.participation[i])>=.1) and hi>=1.5 and lo<=3.:
                        row["cv"] += .02+min(hi-1.5,3.-lo)
            return Trial(s,row,r.sensitivity,g.layout.splices)
        except (ValueError,np.linalg.LinAlgError,RuntimeError) as e:
            return Trial(s,dict(cv=1e6,axes=[1e9]*7,error=str(e),engineering_release=False))

    def run(self,budget=240):
        start = time.perf_counter()
        pop,feasible,trace,seen = [],[],[],set()
        invalid = 0
        while len(seen)<budget:
            pool = []
            for i in range(min(self.n,budget-len(seen))):
                for attempt in range(100):
                    s = self.initial(i) if not pop or attempt>15 else self.child(pop)
                    s = self.constrain(s)
                    if s.sha256 not in seen:
                        break
                else:
                    raise RuntimeError("exhausted design diversity")
                seen.add(s.sha256)
                p = self.trial(s)
                pool.append(p)
                invalid += int("error" in p.row)
                if p.row["cv"]==0:
                    feasible.append(p.row)
            pop = select(pop+pool,self.n,self.ref)
            trace.append(len(feasible))
        front = envelope(feasible)
        return dict(seed=self.seed,method=type(self).__name__,budget=budget,trace=trace,
                    feasible=len(feasible),invalid=invalid,front=front,hv=hv(front,self.ref),
                    first=next((i+1 for i,v in enumerate(trace) if v),None),directed=self.count,
                    seconds=time.perf_counter()-start,engineering_release=False)


class FixedTemplateBaseline(UnguidedNSGA2):
    fixed = True


class SensNSGA2(UnguidedNSGA2):
    guided = True

    def directed(self,p):
        """Rank admissible stock moves by first-order change. Re-solve every move."""
        self.count += 1
        s,d,a = p.s,p.row["diagnostics"],p.sens
        if d["wheel_ratio"]>1 and s.wheel_count<12:
            return replace(s,wheel_count=12)
        if d["clearance_mm"]<155 and s.portal_style!="vertical":
            return replace(s,portal_style="vertical")
        if d["adhesion_reserve_n"]<0 and s.deck_type!="steel_grating":
            return replace(s,deck_type="steel_grating")
        J = np.asarray(a.conflicts["jacobian"])
        freq = np.array(p.row["py"][:6])
        w = np.zeros(10)
        w[6:] = self.rng.choices([.2,.5,1.,2.],k=4)
        w[8] += 5*max(0,d["wheel_ratio"]-.8)
        if d["adhesion_reserve_n"]<0 or d["kq"]<1.5:
            w[9] = -6.
        for i in d["avoidance_modes"] or (1,):
            w[i-1] = (12 if d["avoidance_modes"] else 2)*(1 if freq[i-1]>2.25 else -1)
        # Fox-Kapoor signed elasticity. Preserve the two contributions before summing.
        J[:6] = -(a.stiffness_term+a.mass_term)*a.values/freq[:,None]
        grad = (w@J)/a.values
        groups = {}
        for key,val in zip(a.parameters,grad):
            if "." not in key:
                continue
            group,dim = key.rsplit(".",1)
            if group not in s.sections and group!="depth":
                group = group.split(".")[-1]
            dg = groups.setdefault(group,{})
            dg[dim] = dg.get(dim,0)+val
        moves = []
        for k,item in s.sections.items():
            for q in STOCK[k.split(".")[-1]]:
                if item.family!=q.family or item==q:
                    continue
                change = sum(v*(getattr(q,u)-getattr(item,u)) for u,v in groups.get(k,{}).items())
                moves.append((change,k,q))
        for k,v in groups.get("depth",{}).items():
            h = s.depth_profile_mm[k]
            q = min(self.cap,max(2300 if s.horizontal_bracing=="top_bottom_x" else 1400,
                                  h+(-200 if v>0 else 200)))
            if h!=q:
                moves.append((v*(q-h),"depth."+k,q))
        moves.sort(key=lambda x:x[0])
        if not moves:
            return self.size(s)
        _,k,q = self.rng.choice(moves[:4])
        if k.startswith("depth."):
            return replace(s,depth_profile_mm={**s.depth_profile_mm,k[6:]:q})
        return replace(s,sections={**s.sections,k:q})


def lock_and_resolve_pareto(bridge,spec,unlocked,locks,seeds=(17,),budget=240,runs=None):
    if runs is None:
        runs = [SensNSGA2(bridge,spec,seed,locks).run(budget) for seed in seeds]
    locked = envelope([x for run in runs for x in run["front"]])
    ref = reference(bridge)
    # The relaxed problem also admits every locked solution. Report both comparisons.
    union = envelope(unlocked+locked)
    def knee(front):
        key = project_preferences(front)[PREF[-1]]["id"]
        return next(r for r in front if r["id"]==key)
    a,b = knee(unlocked),knee(locked)
    old,new = (np.array(x["axes"][:3]+[x["margin"]]) for x in (a,b))
    return dict(hv_locked=hv(locked,ref),hv_unlocked=hv(unlocked,ref),
                delta_hv=hv(locked,ref)-hv(unlocked,ref),nested_delta_hv=hv(locked,ref)-hv(union,ref),
                shift_pct=(100*(new/old-1)).tolist(),before=a["id"],after=b["id"],
                engineering_release=False)

