"""Independent linear 3-D Euler-Bernoulli frame on the same nodes. No native data in the low solver."""
import numpy as np
from scipy.sparse import coo_matrix,diags
from scipy.sparse.linalg import eigsh,splu
from .mfg_ansys_bridge import BASE,JOBS,read,require,seal,obj
from ..p2.residual_gp import ResidualGPStore,values
from ..p4.flagship_e2e import GP_PATH

STORE=GP_PATH.with_name("stage_a_mfg_ansys_anchors.json")


def section(s):
    typ,w,h,*v=s
    if typ=="RECT":
        a,b=sorted([w,h])
        return w*h,w*h**3/12,h*w**3/12,b*a**3*(1/3-.21*a/b*(1-a**4/(12*b**4)))
    if typ=="I":
        h,t=v[:2]
        return (2*w*t+(h-2*t)*t,(w*h**3-(w-t)*(h-2*t)**3)/12,
                (2*t*w**3+(h-2*t)*t**3)/12,(2*w+h-2*t)*t**3/3)
    t=v[0]
    a,b=w-2*t,h-2*t
    return (w*h-a*b,(w*h**3-a*b**3)/12,(h*w**3-b*a**3)/12,
            2*t*(w-t)**2*(h-t)**2/(w+h-2*t))


def low(g):
    xyz=np.asarray(g["nodes"])
    rigid=dict(g["rigid"])
    masters=sorted(set(range(1,len(xyz)+1))-set(rigid))
    idx={i:j for j,i in enumerate(masters)}
    offsets=[]
    for i,p in enumerate(xyz,1):
        master=rigid.get(i,i)
        x,y,z=p-xyz[master-1]
        R=np.eye(6)
        R[:3,3:]=[[0,z,-y],[-z,0,x],[y,-x,0]]
        offsets.append((idx[master],R))
    n=6*len(masters)
    dofs=np.array([6*i+np.arange(6) for i,r in offsets])
    I,J,V=[],[],[]
    mass=np.array(g["masses"])
    for b in g["beams"]:
        i,j=b["i"]-1,b["j"]-1
        x=xyz[j]-xyz[i]
        L=np.linalg.norm(x)
        x=x/L
        z=np.array(b["z"])
        T=np.kron(np.eye(2),np.array([x,np.cross(z,x),z]))
        B=np.zeros((12,12))
        B[:6,:6]=T@offsets[i][1]
        B[6:,6:]=T@offsets[j][1]
        A,Iy,Iz,Jt=section(b["section"])
        m=L*A*7.85e-6
        mass[[i,j]]+=m/2
        k=np.zeros_like(B)
        for a,c in ((0,A),(3,Jt/2.6)):
            k[np.ix_([a,a+6],[a,a+6])]=np.array([[1,-1],[-1,1]])*206000*c/L
        for a,d,h,inertia in ((1,5,L,Iz),(2,4,-L,Iy)):
            ix=[a,d,a+6,d+6]
            k[np.ix_(ix,ix)]=np.array([[12,6*h,-12,6*h],[6*h,4*h*h,-6*h,2*h*h],
                [-12,-6*h,12,-6*h],[6*h,2*h*h,-6*h,4*h*h]])*206000*inertia/L**3
        ix=np.r_[dofs[i],dofs[j]]
        I.extend(np.repeat(ix,12))
        J.extend(np.tile(ix,12))
        V.extend((B.T@k@B).ravel())
    K=coo_matrix((V,(I,J)),shape=(n,n)).tocsc()
    constrained=[dofs[i-1,j] for i in g["supports"] for j in (0,1)]+[dofs[g["supports"][0]-1,2]]
    free=np.setdiff1d(np.arange(n),constrained)
    R=np.array([r for i,r in offsets])
    F=np.zeros((n,12))
    np.add.at(F,dofs,R.transpose(0,2,1)@np.stack(list(g["cases"].values()),axis=2))
    U=np.zeros_like(F)
    A=K[free][:,free]
    U[free]=splu(A).solve(F[free])
    y=(R@U[dofs])[:,1]
    wheel=(K@U-F)[dofs[np.array(g["supports"])-1,1]].max()*1.15/4
    require(abs(mass.sum()-g["kg"])<.01,"low mass")
    # Lump translations at master nodes. Small rotary inertia regularizes massless rotations.
    lump=np.zeros(n)
    np.add.at(lump,dofs[:,:3],mass[:,None]/1000)
    M=diags(np.maximum(lump[free],1.e-10))
    lam=eigsh(A,M=M,sigma=0,k=2,v0=np.ones(len(free)),return_eigenvectors=False)
    freq=np.sqrt(lam)/(2*np.pi)
    result=np.r_[freq,abs(y[abs(xyz[:,0])>g["span"]/2]).max(),
                  abs(y[abs(xyz[:,0])<g["span"]*.05]).max(),wheel]
    require(np.isfinite(result).all() and min(result)>0,"low frame")
    return result.round(6).tolist()


def calibrate(live):
    gp=ResidualGPStore.load(GP_PATH)
    for job in JOBS:
        folder=BASE/job
        g=read(folder/"graph.json")
        a=read(folder/"audit.json")
        require(seal(g)==a["graph_sha256"],"anchor graph")
        y=low(g)
        span=g["span"]
        rails=g["rails"]
        x=np.array(g["nodes"])[:,0]
        features=obj(span_m=span/1000,cantilever_ratio=max(rails[0]-min(x),max(x)-rails[-1])/span,
            depth_to_span=1650/span,rail_count=len(rails),box_fraction=0,chs_fraction=0,
            grating_flag=1,stay_flag=0,py_f1_hz=y[0],py_tip_mm=y[2],py_mid_mm=y[3],wheel_n=y[4])
        gp.anchors.append(obj(label=job,features=features,graph_sha256=seal(g),python=y,
                              ansys=values(a),anchor_sha256=seal(a)))
    require(len({a["graph_sha256"] for a in gp.anchors})==len(gp.anchors)==26,"GP duplicate")
    if live:
        gp.save(STORE)
    require(seal(gp.record())==seal(ResidualGPStore.load(STORE).record()),"GP seal")
    return obj(sha256=gp.record()["sha256"],loo=gp.loo(),targets=gp.record()["targets"],
               actual=[a["ansys"] for a in gp.anchors])
