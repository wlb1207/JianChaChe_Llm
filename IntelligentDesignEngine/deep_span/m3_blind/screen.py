"""One cold cache per search. No surrogate predictions or native observations in search."""
from types import SimpleNamespace
import time
import numpy as np
from . import ac, require
from .protocol import a, b, dsl, layout, N, HV_REF_T3
from ..m2_core import mechanics as m
from ..m1_physics import deformed_clearance as dc

bind=dsl.h.bind
fabricate=bind(dsl.fabricate,layout=layout)
prepare=bind(m.prepare,dsl=SimpleNamespace(fabricate=fabricate))


def eigen(A,M,lu,n):
    hz,v=m.eigen(A,M,lu,n)
    while hz[-1]<=3.30:
        n*=2
        require(n<A.shape[0],'unresolved wide band')
        hz,v=m.eigen(A,M,lu,n)
    return hz,v


def widened(g,hz,phi,damping_pct=2.0):
    grid=np.unique(np.r_[np.linspace(1.35,3.30,7801),hz[(hz>=1.35)&(hz<=3.30)]])
    w=grid[:,None]
    zeta=float(damping_pct)/100.0
    H=-w*w/(hz**2-w*w+2j*zeta*w*hz)
    out={}
    for label,axis in [('Z',2),('Y',1)]:
        p=np.array([phi[i,axis].mean(0) for i in m.md.platform(g)])
        r=abs(H@(p*p).T)
        k,j=np.unravel_index(r.argmax(),r.shape)
        mode=int(np.argmax(abs(H[k])*p[j]**2))
        out[label]=dict(acc=r[k,j],drive=grid[k],side=['left','right'][j],
                        mode=mode+1,hz=hz[mode])
    for value in out.values():
        value['damping_pct']=float(damping_pct)
    return out


def strict_broadband_gate(wide):
    """C2-T3 hard gate at 2% damping over 1.35--3.30 Hz on both axes."""
    z=float(wide['Z']['acc'])
    y=float(wide['Y']['acc'])
    passed=bool(z<=6.0 and y<=6.0)
    return dict(schema='C2-T3-R1', band_hz=[1.35,3.30], damping_pct=2.0,
                limit=6.0, Z=z, Y=y, passed=passed,
                engineering_release=False)


def clearance(rows,g,U,labels):
    # A support-plane lower bound for every moving vertex against every triangular prism.
    # Reuse A1 motions (including rotations). Independent component extrema enlarge the set.
    refs=[p for p in rows if p['group'].startswith('11')]
    axes=[]
    for p in refs:
        _,a0,d,_=p['shape']
        require(d[0]==d[1]==0 and d[2]>0,'extrusion')
        for shape in dc.prisms(np.array(a0)[:,:2],a0[0][2],a0[0][2]+d[2]):
            normals=np.cross(np.roll(shape[:3],-1,0)-shape[:3],[0,0,1])
            normals/=np.linalg.norm(normals,axis=1)[:,None]
            T=np.vstack([np.eye(3),-np.eye(3),normals,-normals]).T
            axes.append((shape,T,(shape@T).max(0)))
    require(axes,'missing solid')
    bounds={}
    for key,truck in [('truck',True),('structure',False)]:
        parts=[p for p in rows if p['group'][:2] not in ('10','11') and (p['kind'] in dc.TRUCK)==truck]
        chunks=list(dc.motions(parts,g,U))
        v=np.vstack([base for base,_ in chunks])
        offsets=np.r_[0,np.cumsum([len(base) for base,_ in chunks])[:-1]]
        lo=np.array([shift.min((0,1)) for _,shift in chunks])
        hi=np.array([shift.max((0,1)) for _,shift in chunks])
        limit=1.e-6 if truck else 150.000001
        bound=np.inf
        for shape,T,s in axes:
            lower=(np.minimum.reduceat(v@T,offsets,axis=0)+
                   lo@np.maximum(T,0)+hi@np.minimum(T,0)-s).max(1)
            # A separating plane through the nearest points often certifies a
            # diagonal corner whose Cartesian bounds overlap. Test every vertex
            # against its actual support plane, never assume GJK convergence.
            for i in np.flatnonzero(lower<limit):
                base,shift=chunks[i]
                dist,p,q=dc.closest(base,shape)
                if dist<=limit:
                    return dc.evaluate(rows,g,U,labels)
                n=p-q
                n=n/np.linalg.norm(n)
                lower[i]=((base+shift)@n).min()-(shape@n).max()
                if lower[i]<limit:
                    return dc.evaluate(rows,g,U,labels)
            bound=min(bound,lower.min())
        bounds[key]=float(bound)
    return dict(certified_lower_mm=bounds,clearance_pass=True,cases=len(labels),
                algorithm='T1 motions and convex support planes'),None


def solve(s,data,cap,adjoint):
    from .t3_physics import evaluate
    return evaluate(s,data,cap,adjoint=adjoint)[0]


class Search(a.Chief):
    def __init__(self,base,cap,policy=None,memo=None):
        super().__init__(base,cap)
        self.policy=policy
        self.memo=memo
        self.recall={}
        self.counts.update(replayed=0)

    def propose(self,recipe,adjoint=False):
        recipe=list(recipe)
        self.counts['L0']+=1
        require(self.counts['L0']<=1100 and len(self.rows)<N,'search budget')
        self.tried.update(a.ACTIONS[k][0] for k in recipe)
        try:
            s=a.apply_t3(self.base,recipe)
            dsl.grammar(s)
            key=a.signature(s,self.cap)
            cached=self.memo.get(key) if self.memo is not None else None
            if cached:
                self.alias[key]=cached['physics_sha256']
            if key not in self.alias:
                data=prepare(s)
                self.alias[key]=data[-1]
            sha=self.alias[key]
        except (ValueError,StopIteration,IndexError,KeyError,AssertionError) as e:
            self.events.append(dict(recipe=recipe,rejected=str(e)))
            return None
        if sha in self.cache:
            self.counts['duplicates']+=1
            hit=self.cache[sha]
            self.events.append(dict(recipe=recipe,hit=hit['index'],solver_cost=0))
            return hit
        if cached:
            self.counts['replayed']+=1
            row=dict(cached)
        else:
            row=solve(s,data,self.cap,adjoint)
            if self.memo is not None:
                self.memo[key]=dict(row)
        self.counts['L1']+=1
        self.counts['L2']+=1
        row.update(index=len(self.rows),recipe=recipe,seconds=time.monotonic()-self.start)
        self.cache[sha]=row
        self.rows.append(row)
        if not row['index'] and self.policy:
            self.recall=self.policy(self.base,row)
        return row

    def snapshot(self):
        return dict(super().snapshot(),recall=self.recall,summary=summary(self.rows))


def summary(rows):
    ok=[r for r in rows if r['verified']]
    pts=[r['objectives'] for r in ok]
    return dict(solved=int(bool(ok)),first25=ok[0]['index']+1 if ok else 25,
                first_s=ok[0]['seconds'] if ok else None,rate=len(ok)/N,verified=len(ok),
                hv=b.hypervolume(pts,ref=HV_REF_T3),front=len(a.frontier(pts)),
                wide_exceed=sum(max(w['acc'] for w in r['metrics']['wide'].values())>6 for r in ok))
