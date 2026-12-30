"""Quadratic 3-D Timoshenko initial-stress pencil for the R1 beam graph.

The elastic Schur complement at the two ends is exactly M2's Timoshenko
matrix. Retain the interior quadratic amplitudes for buckling. The second
variation is evaluated at the undeformed axis with the six work-conjugate
section resultants from the matching static solution. No RST data enter.
"""
from __future__ import annotations

import math
import numpy as np
from scipy.sparse import block_diag, coo_matrix, diags
from scipy.sparse.linalg import LinearOperator, eigsh

from ..ansys_compiler import require
from ..elevation_v1 import mechanistic_diagnosis as md
from ..l4_physics import consistent_buckling as cb
from ..l4_physics.dfm_logistics import master_displacements
from .native import states


def cross_matrix(v):
    """The skew matrix with [v]w = v cross w."""
    x,y,z=np.moveaxis(v,-1,0)
    blank=np.zeros_like(x)
    return np.stack((blank,-z,y,z,blank,-x,-y,x,blank),axis=-1).reshape(v.shape[:-1]+(3,3))


def stress_hessian(force,moment):
    """Hessian in (translation gradient d, rotation t, rotation gradient w).

    For R = exp([t]), the exact strains are R.T (e1+d) - e1 and
    axial(R.T R'). Their second variations at zero are
    -2 t x d + t x (t x e1) and -t x w, respectively.
    """
    A=cross_matrix(force)
    B=cross_matrix(moment)*.5
    H=np.zeros(force.shape[:-1]+(9,9))
    H[...,3:6,:3]=A
    H[...,:3,3:6]=-A
    H[...,3:6,6:]=B
    H[...,6:,3:6]=-B
    H[...,3:6,3:6]=-force[...,0,None,None]*np.eye(3)
    H[...,3,3:6]+=.5*force
    H[...,3:6,3]+=.5*force
    return H


def operators(length,xi):
    """Quadratic interpolation, end I, end J, then the local midpoint."""
    count=len(length)
    shape=[.5*xi*(xi-1.),.5*xi*(xi+1.),1.-xi*xi]
    grad=[(2*xi-1.)/length,(2*xi+1.)/length,-4.*xi/length]
    Q=np.zeros((count,9,18))
    for a in range(3):
        i=6*a
        Q[:,:3,i:i+3]=grad[a][:,None,None]*np.eye(3)
        Q[:,3:6,i+3:i+6]=shape[a]*np.eye(3)
        Q[:,6:,i+3:i+6]=grad[a][:,None,None]*np.eye(3)
    B=np.concatenate((Q[:,:3]+cross_matrix(np.array([1.,0.,0.]))@Q[:,3:6],Q[:,6:]),axis=1)
    return Q,B


def quadratic_member(length,properties):
    """Bring the linear stiffness to block-diagonal form by congruence."""
    require(np.isfinite(length).all() and min(length)>0. and properties.shape==(len(length),6)
            and np.min(properties)>0.,"invalid quadratic beam")
    k=np.zeros((len(length),18,18))
    points=[]
    for xi in (-1./math.sqrt(3.),1./math.sqrt(3.)):
        Q,B=operators(length,xi)
        forces=properties[:,:,None]*B
        k+=B.transpose(0,2,1)@forces*(.5*length[:,None,None])
        points.append((Q,forces))
    mid=k[:,12:,12:]
    diag=np.diagonal(mid,axis1=1,axis2=2)
    require(np.min(diag)>0. and np.allclose(mid,np.eye(6)*diag[:,None,:],atol=1.e-5),
            "unexpected midpoint coupling")
    P=-k[:,12:,:12]/diag[:,:,None]
    return points,P,diag,k[:,:12,:12]+k[:,:12,12:]@P


def kernel(spec,g,basis,fields):
    """Use the actual rigid offsets, chord releases and support constraints."""
    require(basis["nodes"] is g["nodes"] and basis["source"] is g["cases"]
            and len(fields)==len(states(g)),"foreign displacement solution")
    beams=g["beams"]
    require(all(e["section"][0]=="HREC" for e in beams),"R1 RHS required")
    i,j=np.array([(b["i"]-1,b["j"]-1) for b in beams]).T
    length=np.linalg.norm(g["nodes"][j]-g["nodes"][i],axis=1)
    registry=spec.registry()
    mat=[registry[b["grade"]] for b in beams]
    E=np.array([m.E_mpa for m in mat])
    G=E/np.array([2.*(1.+m.nu) for m in mat])
    A,Iy,Iz,J=np.array([md.section(e["section"]) for e in beams]).T
    props=np.column_stack((E*A,.5*G*A,.5*G*A,G*J,E*Iy,E*Iz))
    points,P,diag,condensed=quadratic_member(length,props)
    T=np.array([cb._element_transform(g,basis,e) for e in beams])
    expected=np.array([cb.local_elastic_tangent_12x12(e,L,registry) for e,L in zip(beams,length)])
    residual=np.max(abs(condensed-expected)/np.maximum(1.,abs(expected)))
    require(residual<1.e-6,"quadratic element does not condense to M2")
    U=master_displacements(basis,fields)
    # u_mid = P @ u_ends + z. z is a true internal displacement for the
    # stability pencil, zero only in the linear reference solution.
    C=np.zeros((len(beams),18,18))
    C[:,:12,:12]=T
    C[:,12:,:12]=P@T
    C[:,12:,12:]=np.eye(6)
    stress=[]
    for Q,F in points:
        result=(F@C[:,:,:12])@U[basis["ix"]]
        stress.append((Q@C,result))
    N=-np.einsum("ei,eic->ec",basis["S"][:,0,0],U[basis["ix"]],optimize=True)*A[:,None]
    require(all(np.allclose(s[:,0],N,rtol=1.e-7,atol=1.e-4) for _,s in stress),
            "section force sign or elastic condensation mismatch")
    n=basis["K"].shape[0]
    dofs=np.c_[basis["ix"],np.arange(n,n+diag.size).reshape(-1,6)]
    rows=np.repeat(dofs,18,axis=1).ravel()
    cols=np.tile(dofs,(1,18)).ravel()
    return dict(length=length,diag=diag.ravel(),stress=stress,assembly=(rows,cols),n=n,
                condensed_error=float(residual))


def geometric(k,index):
    n=k["n"]+k["diag"].size
    kg=0.
    for Q,results in k["stress"]:
        H=stress_hessian(results[:,:3,index],results[:,3:,index])
        kg=kg+Q.transpose(0,2,1)@H@Q
    kg*=.5*k["length"][:,None,None]
    matrix=coo_matrix((kg.ravel(),k["assembly"]),shape=(n,n)).tocsc()
    matrix.eliminate_zeros()
    return (matrix+matrix.T)*.5


def pencil(k,g,basis,mode):
    n=k["n"]
    diag=k["diag"]
    ff,lu=basis[mode][:2]
    free=np.r_[ff,np.arange(n,n+len(diag))]
    K=block_diag((cb._effective_stiffness(g,basis)[ff][:,ff],diags(diag)),format="csc")
    def solve(x):
        return np.r_[lu.solve(x[:len(ff)]),x[len(ff):]/diag]
    return free,K,LinearOperator(K.shape,matvec=solve,dtype=float)


def first_root(system,kg):
    free,K,inverse=system
    A=-kg[free][:,free].tocsc()
    # Dissimilar deterministic starting components excite both parities.
    start=np.random.default_rng(3811).standard_normal(len(free))
    vals,V=eigsh(A,k=1,M=K,Minv=inverse,v0=start,which="LA",tol=1.e-9)
    mu=float(vals[0])
    u=V[:,0]
    a,b=A@u,mu*(K@u)
    residual=float(np.linalg.norm(a-b)/(np.linalg.norm(a)+np.linalg.norm(b)))
    require(math.isfinite(mu) and mu>0. and residual<1.e-5,"unstable eigenpair extraction")
    return 1./mu,residual


def all_states(spec,g,basis,fields):
    k=kernel(spec,g,basis,fields)
    systems={mode:pencil(k,g,basis,mode) for mode in ("walking","braking")}
    roots,residuals={},{}
    for idx,(d,tag) in enumerate(states(g)):
        label=f"{d}/{tag}"
        system=systems[g["info"][tag]["boundary"]]
        roots[label],residuals[label]=first_root(system,geometric(k,idx))
    return roots,dict(method="spatial quadratic Timoshenko, six section resultants, two Gauss points",
                      internal_dofs=len(k["diag"]),condensation_error=k["condensed_error"],
                      root_residuals=residuals,states=len(roots),engineering_release=False)
