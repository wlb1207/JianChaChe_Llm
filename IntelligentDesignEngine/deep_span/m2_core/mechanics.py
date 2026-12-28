"""Signed force recovery, constrained modal reduction and compression-work screening."""
from dataclasses import replace, asdict
import numpy as np
from scipy.sparse import diags
from scipy.sparse.linalg import splu, eigsh, LinearOperator
from ..m1_physics import dual_boundary as db, loads_extended as le, graph_dsl as dsl
from ..m1_physics.native import states, h, ac
from ..m1_governance.identities import PhysicalDesignVersion, Member, Support, require
from ..m1_governance.adapters import unpack
from ..elevation_v1 import mechanistic_diagnosis as md
from ..elevation_v1.norm_compiler import NORM


def system(spec, layout, items):
    """Add matched +5% working cases to the A1 load book. Preserve K from applied moments."""
    g=db.model(spec,layout,items)
    add_proof_cases(spec,g,layout,items)
    g['settlement']=max(.4,spec.rails.error)
    return g


def add_proof_cases(spec,g,layout,items):
    proof=replace(spec,rated_capacity_kn=1.05*spec.rated_capacity_kn)
    cases,info=le.load_book(proof,g,layout,items)
    for key,m in info.items():
        if m['proof'] or m['live_kn']!=proof.rated_capacity_kn or not m['baseline']:
            continue
        tag='105'+key
        if tag not in g['cases']:
            g['cases'][tag]=cases[key]
            g['info'][tag]=dict(m,proof=True)


def perturbed(spec,data,wind_factor,live_factor,rail_settlement_mm):
    """Rebuild signed load cases, including proof/tare and both wind polarities."""
    from ..m1_physics.reconstruct import analysis_takeoff
    layout,_,items,g,_=data
    b=spec.bridge
    s=replace(spec,bridge=replace(b,work_pa=b.work_pa*wind_factor,park_pa=b.park_pa*wind_factor),
              rated_capacity_kn=spec.rated_capacity_kn*live_factor,
              operating_load_kn=spec.operating_load_kn*live_factor)
    changed=dict(g,settlement=float(rail_settlement_mm))
    changed['cases'],changed['info']=le.load_book(s,changed,layout,analysis_takeoff(items))
    add_proof_cases(s,changed,layout,items)
    return s,changed


def identity(spec,g,items):
    """Use actual compiled cuts. Alias names, budgets and wheel limits do not define physics."""
    profile=asdict(spec.bridge)
    for k in ('work_pa','park_pa','wheel_kn'):
        del profile[k]
    members=[]
    for n,e in enumerate(g['beams']):
        family,dims=unpack(e['section'])
        members.append(Member(f"{e['part']}/{n}", e['kind'],e['part'],(int(e['i']),int(e['j'])),
                              dims,0,e['grade'],family,local_z=tuple(map(float,e['z']))))
    support=[Support(int(i),float(g['nodes'][i-1,0]),('UX','UY','UZ') if not j else ('UX','UY'))
             for j,i in enumerate(g['supports'])]
    # Retain the six-DOF connection offsets and all nonstructural stock, including cutouts.
    reg=spec.registry()
    details=dict(seat_n_mm=g['spring'],access=asdict(spec.access),
                 grades={z:asdict(reg[z]) for z in g['grades']},
                 cuts=ac.seal([{k:v for k,v in p.items() if k not in ('zone','shop_callout')} for p in items]))
    return PhysicalDesignVersion(profile,g['nodes'].tolist(),members,support,details,g['rigid'])


def prepare(spec):
    layout,shop=dsl.fabricate(spec)
    items=md.takeoff(shop['parts'])
    g=system(spec,layout,items)
    return layout,shop,items,g,identity(spec,g,items).physics_sha256


def eigen(A,M,lu,n):
    while True:
        vals,V=eigsh(A,k=n,M=M,sigma=0,v0=np.ones(A.shape[0]),OPinv=LinearOperator(A.shape,matvec=lu.solve))
        require(vals.min()>0,'nonpositive frequency')
        hz=vals**.5/(2*np.pi)
        if hz[-1]>3.30:
            return hz,V
        n*=2
        require(n<A.shape[0],'unresolved response band')


def response(g,hz,phi):
    require(hz[-1]>3,'missing upper bracket')
    f=np.unique(np.r_[np.linspace(1.5,3,6001),hz[(hz>=1.5)&(hz<=3)]])
    w=f[:,None]
    H=-w*w/(hz**2-w*w+.04j*w*hz)
    out={}
    for axis,label in [(2,'Z'),(1,'Y')]:
        p=np.array([phi[i,axis].mean(0) for i in md.platform(g)])
        r=abs(H@(p*p).T)
        k,j=np.unravel_index(r.argmax(),r.shape)
        mode=np.argmax(abs(H[k])*p[j]**2)
        out[label]=dict(acc=r[k,j],drive=f[k],side=['left','right'][j],mode=int(mode+1),hz=hz[mode])
    return out


def buckling(g,phi,hz,compression,detail=None):
    """Ritz projected geometric stiffness for every load, both bending planes.
    Use Hermite derivatives at 3 Gauss points. Drop tensile stabilization. This finite
    subspace can miss short-wave instabilities. Full prestressed extraction is L3 only.
    """
    i,j=np.array([(b['i']-1,b['j']-1) for b in g['beams']]).T
    d=g['nodes'][j]-g['nodes'][i]
    L=np.linalg.norm(d,axis=1)
    t=d/L[:,None]
    # Scale by sqrt(modal stiffness) to reduce the pencil to an ordinary eigenproblem.
    p=(phi/(2*np.pi*hz)).transpose(0,2,1)
    du=p[j,:,:3]-p[i,:,:3]
    du-=(du*t[:,None]).sum(2)[:,:,None]*t[:,None]
    a,b=(np.cross(p[q,:,3:],t[:,None]) for q in (i,j))
    G=0
    for r,w in zip(*np.polynomial.legendre.leggauss(3)):
        x=(1+r)/2
        grad=6*x*(1-x)*du/L[:,None,None]+(1-4*x+3*x*x)*a+(3*x*x-2*x)*b
        G=G+(.5*w*L)[:,None,None]*(grad@grad.transpose(0,2,1))
    B=(compression.T@G.reshape(len(i),-1)).reshape(-1,len(hz),len(hz))
    lam=1/np.maximum(1e-15,np.linalg.eigvalsh(B)[:,-1])
    if detail is not None:
        k=int(lam.argmin())
        vector=np.linalg.eigh(B[k])[1][:,-1]
        shape=(phi/(2*np.pi*hz))@vector
        detail.update(le.governing_member(g,shape,-compression[:,k]))
    return lam


def factor(spec,g):
    """One fixed mesh and two boundary-specific factorizations. Never cache loads as responses."""
    frame=h.bind(md.frame,REG=spec.registry())
    K,M,F,free,ix,S,supp,R,dofs=frame(g)
    A=K
    if g['spring']:
        springs=np.zeros(len(F))
        springs[supp]=g['spring']
        A=K+diags(springs)
        free=np.union1d(free,supp)
    result=dict(nodes=g['nodes'],beams=g['beams'],spring=g['spring'],frame=frame,
                K=K,ix=ix,S=S,supp=supp,R=R,dofs=dofs,F=F,source=g['cases'])
    for state in ('walking','braking'):
        f=free if state=='walking' else np.setdiff1d(free,dofs[np.asarray(g['supports'])-1,2])
        sub=A[f][:,f].tocsc()
        lu=splu(sub)
        hz,V=eigen(sub,M[f][:,f],lu,18 if state=='walking' else 12)
        full=np.zeros((len(F),len(hz)))
        full[f]=V
        result[state]=(f,lu,hz,R@full[dofs])
    return result


def analyze(spec,g,adjoint=False,basis=None,damping_pct=2.0,band_response=None):
    basis=factor(spec,g) if basis is None else basis
    require(basis['nodes'] is g['nodes'] and basis['beams'] is g['beams'] and
            basis['spring']==g['spring'],'factorization belongs to another structure')
    frame,K,ix,S,supp,R,dofs=(basis[k] for k in ('frame','K','ix','S','supp','R','dofs'))
    known=list(g['cases'])
    if basis['source'] is g['cases']:
        F=basis['F']
    else:
        # Same rigid links as md.frame. At the unperturbed mesh dimensions the
        # differential beam-weight term (kg - basekg) vanishes identically.
        F=np.zeros((K.shape[0],len(known)))
        np.add.at(F,dofs,R.transpose(0,2,1)@np.stack(list(g['cases'].values()),axis=2))
    history=states(g)
    n=len(history)
    paths={}
    U=np.zeros((len(F),n))
    forces=np.zeros((len(supp),n))
    stresses=np.zeros((len(ix),2,n))
    lam=np.zeros(n)
    area=np.array([md.section(e['section'])[0] for e in g['beams']])
    deriv=None
    for state in ('walking','braking'):
        ids=[k for k,(_,key) in enumerate(history) if g['info'][key]['boundary']==state]
        f,lu,hz,phi=basis[state]
        B=F[:,[known.index(history[k][1]) for k in ids]]
        delta=np.repeat((-1.)**np.arange(len(supp)//2),2)[:,None]*[history[k][0] for k in ids]
        u=np.zeros_like(B)
        rhs=B.copy()
        if g['spring']:
            rhs[supp]+=delta*g['spring']
        else:
            u[supp]=delta
            rhs-=K@u
        u[f]=lu.solve(rhs[f])
        U[:,ids]=u
        forces[:,ids]=(K@u-B)[supp]/1000
        # BEAM end-I force positive in compression, at both ends use axial plus biaxial worst corner.
        parts=np.einsum('easj,ejc->easc',S,u[ix],optimize=True)
        stresses[:,:,ids]=abs(parts).sum(2)
        paths[state]={}
        lam[ids]=buckling(g,phi,hz,np.maximum(0,area[:,None]*parts[:,0,0]),paths[state])
        if state=='walking':
            freq,modes=hz,phi
            frf=response(g,hz,phi) if band_response is None else band_response(g,hz,phi,damping_pct)
            if adjoint:
                # Fixed topology derivative of the signed vertical response at the critical rated node.
                # Matched tare cancels self weight. A complex step only differentiates the operator.
                dy=u[:,ids.index(history.index((0,'RATED')))]-u[:,ids.index(history.index((0,'D')))]
                node=int(abs((R@dy[dofs][...,None])[:,1,0]).argmax())
                c=np.zeros(len(F))
                c[dofs[node]]=R[node,1]
                z=lu.solve(c[f],trans='T')
                tangent=frame(g,wall=1e-20j)[0].imag/1e-20
                deriv=dict(node=node+1,y_mm=c@dy,dy_droot_wall=-z@(tangent@dy)[f])
    field=(R@U[dofs]).transpose(2,0,1)
    live=[]
    for k,(delta,tag) in enumerate(history):
        base=g['info'][tag]['baseline']
        if base:
            live.append((k,NORM.limits(field[k,:,1]-field[history.index((delta,base)),:,1],g)))
    ratios={key:max((v[key+'_ratio'],k) for k,v in live) for key in ('arm','bay')}
    def label(k):
        return '%s/%s'%history[k]
    limits=np.array([e['limit'] for e in g['beams']])
    util=stresses.max(1)/limits[:,None]
    rails=forces.reshape(-1,2,n).sum(1)
    stats=dict(kg=g['kg'],peak_util=util.max(),stress_mpa=stresses.max(),rail_kn=rails.min(),
               seat_kn=forces.min(),wheel_kn=forces.max()*1.15/4,lambda_cr=lam.min(),frf=frf,
               live_arm=ratios['arm'][0],live_bay=ratios['bay'][0],hz=freq,arms=g['arms'],
               modes=len(freq),states=n,adjoint=deriv,governing=dict(buckling=label(lam.argmin()),
               rail=label(rails.min(0).argmin()),strength=label(util.max(0).argmax()),
               **{k:label(v[1]) for k,v in ratios.items()}))
    idx,end,case=np.unravel_index(stresses.argmax(),stresses.shape)
    member=g['beams'][idx]
    stats['hotspot']=dict(element=int(idx+1),end='IJ'[end],part=member['part'],
                          kind=member['kind'],zone=member.get('zone',member['kind']),case=label(case))
    stats['compression_work']=paths[g['info'][history[lam.argmin()][1]]['boundary']]
    for proof,key in ((False,'k_nom'),(True,'k_105')):
        stats[key]=min(m['k_ot'] for m in g['info'].values() if m['proof']==proof and m['k_ot'] and m['live_kn'])
    stats['k_park']=min(m['k_ot'] for m in g['info'].values() if m['kind']=='LC5' and m['k_ot'])
    return stats,field,dict(freq=freq,modes=modes,nominal=stresses)
