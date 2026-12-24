"""Sign-reversed installation errors, eight unilateral seats and four equalizers."""
from .mechanistic_diagnosis import *
from concurrent.futures import ProcessPoolExecutor
from itertools import product

def condensed(g):
    K,_,F,free,_,_,s,*_=frame(g)
    lu=splu(K[free][:,free])
    B=K[free][:,s].toarray()
    C=K[s][:,s].toarray()-B.T@lu.solve(B)
    R=B.T@lu.solve(F[free])-F[s]
    return (C+C.T)/2,R[:,:-1]

def unilateral(C,r,h,k):
    # Reaction positive upward. A released seat must be above the unloaded spring.
    A=np.eye(len(r))
    compliance=0 if np.isinf(k) else 1/(500*k)
    active=np.ones(len(r),bool)
    for _ in range(40):
        H=A+compliance*C
        H[~active]=C[~active]
        rhs=h-compliance*r
        rhs[~active]=-r[~active]
        y=np.linalg.solve(H,rhs)
        reaction=r+C@y
        bad=active&(reaction<-.0001)
        penetrate=(~active)&(y<h-1e-7)
        if not (bad|penetrate).any():return np.maximum(reaction,0)/1000
        active[bad]=False
        active[penetrate]=True
    raise ValueError('contact did not converge')

def study(g):
    C,R=condensed(g)
    cases=list(g['cases'])[:-1]
    out=[]
    def point(k,d):
        h=d*np.repeat((-1.)**np.arange(4),2)
        # Envelope over all signed dead/work/storm cases and both installation polarities
        return np.array([unilateral(C,r,s*h,k).reshape(4,2).sum(1) for s in (-1,1) for r in R.T])
    for k in [np.inf,200,80,40,20]:
        for t in range(11):
            a=point(k,t/10)
            j=a.min(1).argmin()
            out.append(dict(k_kn_mm='rigid' if np.isinf(k) else k,offset_mm=t/10,
                critical_case=cases[j%len(cases)],polarity=-1 if j<len(cases) else 1,
                **{f'rail{i+1}_kn':x for i,x in enumerate(a[j])},min_kn=a.min(),
                **{f'min_rail{i+1}_kn':x for i,x in enumerate(a.min(0))},
                passed=int(a.min()>=NORM.rail_kn)))
    return out

def factorial(bits):
    i,j,k,l,m,n=bits
    v=replace(base(0),root_chord=((100,80,4),(180,80,16))[i],
        lower_tie=((60,50,4),(100,80,8))[j],ballast_bearer=((120,80,8),(140,100,8))[k],
        ballast_layers=(5,3)[l],joint_details=JointDetails(12*m,12*n))
    g=graph(BRIDGES[0],v,ZMAP[0])
    return response(g,'factorial',bits)

def response(g,name,bits=()):
    a=solve(g)
    r=summary(g,a)
    out=dict(series=name,**dict(zip(('root','tie','bearer','trim','diaphragm','doubler'),bits)),
        mass_kg=r['kg'],cost_rmb=r['rmb'],stress_mpa=r['stress'],stress_ratio=r['util'],
        live_arm_mm=r['arm'][1],live_arm_ratio=r['arm'][0],total_ratio=r['total'][0],rail_kn=r['rail'])
    for pct in (1,2,3):
        peak,z,y=frf(g,a['modes'],a['freq'],pct/100)
        out.update({f'frf_{pct}pct':peak[0],f'freq_{pct}pct':peak[1],f'Z_{pct}pct':z[0],f'Y_{pct}pct':y[0]})
    return out

if __name__=='__main__':
    with ProcessPoolExecutor(3) as pool:
        rows=list(pool.map(factorial,product((0,1),repeat=6)))
    put(RUN/'factorial.json',rows)

def stiffness_limits(g):
    """Find the 6 kN crossing, switching to unilateral solves on seat release."""
    from scipy.optimize import brentq
    C,R=condensed(g)
    out={}
    for d in (.5,1.):
        def margin(k):
            h=d*np.repeat((-1.)**np.arange(4),2)
            seats=np.hstack([np.linalg.solve(np.eye(8)+C/(k*500),R+s*(C@h)[:,None]) for s in (-1,1)])
            if seats.min()<0:
                return min(unilateral(C,r,s*h,k).reshape(4,2).sum(1).min()
                           for s in (-1,1) for r in R.T)-NORM.rail_kn
            return seats.reshape(4,2,-1).sum(1).min()/1000-NORM.rail_kn
        root=brentq(margin,1,1e7)
        require(all(margin(k)>0 for k in np.geomspace(1,root*.999,80)), 'nonmonotonic branch')
        out[str(d)]=root
    return out

def native_comparison(folder,series):
    # Archived historical geometries retain their own masses and platform modes.
    from .. import ansys_compiler as ac
    from ansys.mapdl import reader
    report=read(folder/'audit.json')
    for name in ['graph.json','static0.rst','modal.rst']:
        require(sha(folder/name)==report['files_sha256'][name],'historical RST')
    g=read(folder/'graph.json')
    g.update(nodes=np.array(g['nodes']),families=['steel'])
    n=len(g['nodes'])
    rst=reader.read_binary(str(folder/'static0.rst'))
    y={'0/'+row['case']:ac._dof(rst,k,n)[:,1] for k,row in enumerate(report['cases'])}
    measured=NORM.measure(g,y)
    arm=max((r['live']['arm_ratio'],r['live']['arm_mm']) for r in measured.values() if 'live' in r)
    modal=reader.read_binary(str(folder/'modal.rst'))
    modes=np.stack([ac._dof(modal,k,n) for k in range(12)],axis=2)
    out=dict(series=series,mass_kg=report['mass_kg'],stress_mpa=report['stress_mpa'],
             live_arm_mm=arm[1],live_arm_ratio=arm[0],total_ratio=max(r['total']['arm_ratio'] for r in measured.values()))
    for pct in (1,2,3):
        peak,z,y=frf(g,modes,modal.time_values,pct/100)
        out.update({f'frf_{pct}pct':peak[0],f'freq_{pct}pct':peak[1],f'Z_{pct}pct':z[0],f'Y_{pct}pct':y[0]})
    return out
