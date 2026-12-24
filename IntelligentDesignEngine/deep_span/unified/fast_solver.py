"""Independent linear 3-D Timoshenko frame on the same nodes. No native data in the low solver."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import eigsh,splu,LinearOperator
from ..ansys_compiler import require
from .ansys_verifier import limits


def section(s):
    typ,w,h,*v=s
    if typ=="CTUBE":
        moment=np.pi*(h**4-w**4)/4
        return np.pi*(h*h-w*w),moment,moment,2*moment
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


def frame(g,wall=0.,depth=0.):
    """Fixed-connectivity design tangent. Carry the bottom joints down with depth.
    Re-evaluate beam weight at the element ends, maintaining nominal fabrication
    forces and the fixed equipment ledger at the expansion point."""
    dtype=np.result_type(float,wall,depth)
    xyz=np.array(g["nodes"],dtype=dtype)
    bottom={b[k]-1 for b in g["beams"] if b["kind"] in
            ("lower tie","bottom X","base sill","base tie","tray joist","tray stringer") for k in ("i","j")}
    # The lower runs can climb above the soffit on the ramp. Identify
    # each lower run by its matching upper chord at the same cut plane.
    runs={}
    for beam in g["beams"]:
        if beam["kind"].endswith(" chord"):
            runs.setdefault(beam["part"],[]).extend([beam["i"]-1,beam["j"]-1])
    lower_parts=set()
    faces={}
    for part,ends in runs.items():
        left=xyz[ends[0]].real
        faces.setdefault((left[0],left[2]),[]).append((left[1],part))
    for pair in faces.values():
        require(len(pair)==2,"unpaired chord run")
        lower_parts.add(min(pair)[1])
    for b in g["beams"]:
        if b["part"] in lower_parts:
            bottom.update([b["i"]-1,b["j"]-1])
    rigid=dict(g["rigid"])
    moving={rigid.get(i+1,i+1) for i in bottom}
    xyz[[i-1 for i in range(1,len(xyz)+1) if rigid.get(i,i) in moving],1]-=depth
    masters=sorted(set(range(1,len(xyz)+1))-set(rigid))
    idx={i:j for j,i in enumerate(masters)}
    n=len(masters)*6
    rows=np.array([rigid.get(i,i) for i in range(1,len(xyz)+1)])
    dofs=6*np.array([idx[i] for i in rows])[:,None]+np.arange(6)
    R=np.tile(np.eye(6,dtype=dtype),(len(xyz),1,1))
    x,y,z=(xyz-xyz[rows-1]).T
    R[:,:3,3:]=np.stack([0*x,z,-y,-z,0*y,x,y,-x,0*z],1).reshape(-1,3,3)
    beams=g["beams"]
    i,j=np.array([(b["i"]-1,b["j"]-1) for b in beams]).T
    delta=xyz[j]-xyz[i]
    norm=lambda x:np.sqrt((x*x).sum(1))
    L=norm(delta)
    X=delta/L[:,None]
    Z=np.array([b["z"] for b in beams])
    Y=np.cross(Z,X)
    Y/=norm(Y)[:,None]
    T=np.stack([X,Y,np.cross(X,Y)],1)
    B=np.zeros((len(L),12,12),dtype=dtype)
    for r,ends in ((0,i),(6,j)):
        for a in (0,3):
            B[:,r+a:r+a+3,r:r+6]=T@R[ends,a:a+3]
    properties=[]
    base=[]
    for b in beams:
        s=b["section"]
        base.append(section(s)[0])
        if b["kind"]=="root chord" and s[0]=="HREC":
            s=[*s[:3],*([s[3]+wall]*4)]
        elif b["kind"]=="root chord" and s[0]=="CTUBE":
            s=[s[0],s[1]-wall,*s[2:]]
        w,h=s[1:3]
        if s[0]=="I":
            h=s[3]
        if s[0]=="CTUBE":
            w=h=2*h
        properties.append((*section(s),w,h))
    A,Iy,Iz,Jt,w,h=np.array(properties).T
    al=np.array([b["mat"]==2 for b in beams])
    E=np.where(al,69000.,206000.)
    G=E/np.where(al,2.66,2.6)
    rho=np.where(al,2.70e-6,7.85e-6)
    mass=np.array(g["masses"],dtype=dtype)
    kg=L*A*rho
    basekg=norm(g["nodes"][j]-g["nodes"][i])*base*rho
    loads=np.stack(list(g["cases"].values()),axis=2).astype(dtype)
    slope=np.array([v["slope_rad"] for v in g["info"].values()])
    for ends in (i,j):
        np.add.at(mass,ends,kg/2)
        np.add.at(loads[:,0],ends,(kg-basekg)[:,None]*4.903325*np.sin(slope))
        np.add.at(loads[:,1],ends,-(kg-basekg)[:,None]*4.903325*np.cos(slope))
    k=np.zeros_like(B)
    for a,c in ((0,E*A),(3,G*Jt)):
        k[:,a,a]=k[:,a+6,a+6]=c/L
        k[:,a+6,a]=k[:,a,a+6]=-c/L
    # Open H sections carry transverse shear mainly in the web (local z)
    # or paired flanges (local y). Keep half-area approximation for tubes.
    shear=np.full((2,len(beams)),.5)
    for e,beam in enumerate(beams):
        if beam["section"][0]=="I":
            _,width,_,height,t,*_=beam["section"]
            shear[:,e]=np.array([2*width,height-2*t])/(2*width+height-2*t)
    for a,b,length,I in ((1,5,L,Iz),(2,4,-L,Iy)):
        phi=12*E*I/(shear[a-1]*G*A*L**2)
        r,s,t,p=(E*I/(1+phi)/L**3*v for v in (12,6*length,(4+phi)*L**2,(2-phi)*L**2))
        ix=np.array([a,b,a+6,b+6])
        k[:,ix[:,None],ix]=np.array([[r,s,-r,s],[s,t,-s,p],[-r,-s,r,-s],[s,p,-s,t]]).transpose(2,0,1)
    ix=np.c_[dofs[i],dofs[j]]
    def sparse(t,q):
        return coo_matrix((t.ravel(),(np.repeat(q,q.shape[1],axis=1).ravel(),
               np.tile(q,(1,q.shape[1])).ravel())),shape=(n,n)).tocsc()
    end=k@B
    K=sparse(B.transpose(0,2,1)@end,ix)
    M=sparse((R[:,:3].transpose(0,2,1)@R[:,:3])*mass[:,None,None]/1000,dofs)
    supp=dofs[np.array(g["supports"])-1]
    free=np.setdiff1d(np.arange(n),np.r_[supp[:,:2].ravel(),supp[0,2]])
    F=np.zeros((n,loads.shape[2]),dtype=dtype)
    np.add.at(F,dofs,R.transpose(0,2,1)@loads)
    stress=end[:,[0,4,5,6,10,11]].reshape(-1,2,3,12)*np.stack([1/A,h/2/Iy,w/2/Iz],1)[:,None,:,None]
    return K,M,F,free,ix,stress,supp[:,1],R,dofs


def linear(g,wall=0.,depth=0.,modes=12):
    K,M,F,free,ix,stress,supp,R,dofs=frame(g,wall,depth)
    A=K[free][:,free]
    lu=splu(A)
    U=np.zeros_like(F)
    U[free]=lu.solve(F[free])
    y=(R@U[dofs])[:,1]
    reaction=(K@U-F)[supp]
    stress_values=np.einsum("easj,ejc->easc",stress,U[ix])
    nominal=abs(stress_values).sum(2)
    lam,V=eigsh(A,M=M[free][:,free],sigma=0,k=modes,v0=np.ones(len(free)),OPinv=
        LinearOperator(A.shape,matvec=lu.solve))
    require(min(lam)>0,"mechanism")
    freq=np.sqrt(lam)/(2*np.pi)
    D=np.tile(np.eye(6)[:,:3],(K.shape[0]//6,1))
    emf=100*(V.T@(M@D)[free])**2/np.diag(D.T@(M@D))
    return locals()


def evaluate(g,solution=None):
    a=solution or linear(g)
    y=a["y"]
    z=a["nominal"]
    x=g["nodes"][:,0]
    cases={}
    for j,label in enumerate(g["cases"]):
        b,c=np.unravel_index(np.argmax(z[:,:,j]),z.shape[:2])
        contact=a["reaction"][:,j]/1000
        rail=contact.reshape(-1,2).sum(1)
        cases[label]=dict(g["info"][label],rail_kn=rail,peak_wheel_kn=max(contact)*1.15/4,
            min_contact_kn=min(contact),min_rail_kn=min(rail),contact_floor_kn=max(6.,.08*rail.mean()),
            stress_mpa=z[b,c,j],critical=g["beams"][b]["kind"],uy_mm=abs(y[:,j]).max(),
            **limits(y[:,j],g))
    return dict(cases=cases,frequencies_hz=a["freq"],empf_pct=a["emf"],mass_kg=g["kg"],
        stress_mpa=z.max(),wheel_n=a["reaction"].max()*1.15/4,
        tip_mm=abs(y[abs(x)>g["span"]/2]).max(),mid_mm=abs(y[abs(x)<g["span"]*.05]).max(),
        arm_ratio=max(v["arm_ratio"] for v in cases.values()),bay_ratio=max(v["bay_ratio"] for v in cases.values()))


def active(a):
    i,j=np.unravel_index(abs(a["y"]).argmax(),a["y"].shape)
    w,k=np.unravel_index(a["reaction"].argmax(),a["reaction"].shape)
    b,t,l=np.unravel_index(a["nominal"].argmax(),a["nominal"].shape)
    return i,j,w,k,b,t,l


def responses(a,index):
    i,j,w,k,b,t,l=index
    return np.r_[a["freq"][:3],a["y"][i,j],a["reaction"][w,k]*1.15/4,a["nominal"][b,t,l]]


def sensitivity(g,a=None,verify=False):
    """Fox-Kapoor and static adjoints. Differentiate element operators by
    complex-step arithmetic only, never perturb an eigenpair or LU in the adjoint.
    Evaluate FD checks on the same active branches (including symmetric ties)."""
    a=a or linear(g)
    index=active(a)
    i,j,w,k,b,t,l=index
    free,V,U,ix=[a[key] for key in ("free","V","U","ix")]
    W=np.zeros((len(U),3))
    W[a["dofs"][i],0]=a["R"][i,1]
    r=a["supp"][w]
    W[:,1]=a["K"][r,:].toarray().ravel()*1.15/4
    signs=np.sign(a["stress_values"][b,t,:,l])
    np.add.at(W[:,2],ix[b],signs@a["stress"][b,t])
    adj=np.zeros_like(W)
    adj[free]=a["lu"].solve(W[free],trans="T")
    out={}
    for name,h in (("wall",.015),("depth",1.5)):
        dK,dM,dF,_,_,dS,_,dR,_=frame(g,**{name:1.e-20j})
        K,M,F,S,R=[x.imag/1.e-20 for x in (dK,dM,dF,dS,dR)]
        residual=F-K@U
        direct=[R[i,1]@U[a["dofs"][i],j],-residual[r,k]*1.15/4,
                signs@S[b,t]@U[ix[b],l]]
        stat=direct+(adj*residual[:,[j,k,l]]).sum(0)
        modal=(V*(K[free][:,free]@V-(M[free][:,free]@V)*a["lam"])).sum(0)
        modal*=a["freq"]/(2*a["lam"])
        analytic=np.r_[modal[:3],stat]
        out[name]=dict(analytic=analytic)
        if verify:
            def central(step):
                return (responses(linear(g,**{name:step}),index)-
                        responses(linear(g,**{name:-step}),index))/(2*step)
            fd=(4*central(h)-central(2*h))/3
            out[name].update(central_fd=fd,relative=abs(analytic-fd)/np.maximum(abs(fd),1.e-12))
    return out
