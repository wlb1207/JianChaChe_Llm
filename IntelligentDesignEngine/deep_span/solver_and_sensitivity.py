"""Offline elastic research model. No finite differences. Beam strains are
relative displacements, twist, two rotation differences and two shear/bending
coordinates. K = B.T diag(k) B, also used in the virtual work derivatives.
Lumped translations (tonnes), massless rotations, no geometric prestress.
"""
from dataclasses import dataclass
import math
import numpy as np
from scipy.sparse import coo_matrix
from scipy.optimize import nnls
from scipy.sparse.linalg import LinearOperator, eigsh, splu
from .schema import _check
from .loads_and_cost import inventory, load_book, materials, wheel_factor, G, BRAKE
from .profiles import buckling_phi,local_stability


def _beam_basis(axes,l,da=None,dl=None):
    """Global deformation operator or its exact directional derivative."""
    x,y,z = (axes if da is None else da).transpose(1,0,2)
    b = np.zeros((len(l),6,12))
    b[:,0,:3] = -x
    b[:,4,:3] = -y
    b[:,5,:3] = -z
    b[:,1:4,3:6] = -(axes if da is None else da)
    b[:,:,6:] = -b[:,:,:6]
    mean = np.stack((-z,y),axis=1)*l[:,None,None]/2
    if da is not None:
        mean += np.stack((-axes[:,2],axes[:,1]),axis=1)*dl[:,None,None]/2
    b[:,4:,3:6] = b[:,4:,9:] = mean
    return b


def _membranes(g,v):
    """Four-node planar bilinear membrane, full 2x2 Gauss quadrature."""
    a,b,_,d = v.xyz[v.corners].transpose(1,0,2)
    l = np.linalg.norm(d-a,axis=1)
    width = np.linalg.norm(b-a,axis=1)
    u = ((d-a)/l[:,None])[:,None,:]
    z = np.array([0.,0.,1.])
    mat = materials()[g.plates[0].material]
    nu = mat["poissonRatio"]
    modulus = mat["elasticModulusMpa"]*(.28 if g.spec.deck_type=="steel_grating" else 1.)
    D = modulus/(1-nu**2)*np.array([[1,nu,0],[nu,1,0],[0,0,(1-nu)/2]])
    ax,az = np.array([-1,-1,1,1]),np.array([-1,1,1,-1])
    operators = []
    root = np.linalg.cholesky(D).T
    for xi in (-1/math.sqrt(3),1/math.sqrt(3)):
        for eta in (-1/math.sqrt(3),1/math.sqrt(3)):
            dx = (ax*(1+az*eta)/(2*l[:,None]))[:,:,None]
            dz = (az*(1+ax*xi)/(2*width[:,None]))[:,:,None]
            B = np.stack((dx*u,dz*z,dx*z+dz*u),axis=1).reshape(-1,3,12)
            operators.append(root@B)
    # Factored energy form limits cancellation for near rigid deck motion.
    return np.concatenate(operators,axis=1)*np.sqrt(g.spec.plate_mm*l*width/4)[:,None,None]


def _dofs(ids,n):
    return (6*ids[:,:,None]+np.arange(n)).reshape(-1,12)


class _System:
    def __init__(self,g):
        self.g = g
        self.v = v = inventory(g)
        self.bd,self.pd = _dofs(v.ends,6),_dofs(v.corners,3)
        self.B = _beam_basis(v.basis,v.length)
        self.C = _membranes(g,v)
        self.P = self.C.transpose(0,2,1)@self.C
        self.E = np.array([m["elasticModulusMpa"]*e.alpha_j for m,e in zip(v.mats,g.members)])
        self.G = self.E/(2*(1+np.array([m["poissonRatio"] for m in v.mats])))
        self.props = np.array([(p.area,p.iy,p.iz,p.j_torsion,p.area*p.shear_ky,p.area*p.shear_kz)
                               for p in v.sec])
        A,Iy,Iz,J,Ay,Az = self.props.T
        l = v.length
        self.shear = 12*self.E[:,None]*self.props[:,[2,1]]/(self.G*l*l)[:,None]/self.props[:,4:]
        k = np.column_stack((self.E*A,self.G*J,self.E*Iy,self.E*Iz,
                             12*self.E*Iz/l**2,12*self.E*Iy/l**2))/l[:,None]
        k[:,4:] /= 1+self.shear
        self.ties = np.array([i for i,m in enumerate(g.members) if m.mode=="tension_only"],int)
        k[self.ties,1:] = 0.
        self.k = k
        coeff = self.B.transpose(0,2,1)@(k[:,:,None]*self.B)
        ids = np.vstack((self.bd,self.pd))
        size = 6*len(v.xyz)
        K = coo_matrix((np.vstack((coeff,self.P)).ravel(),
                        (np.repeat(ids,12,axis=1).ravel(),np.tile(ids,(1,12)).ravel())),
                       shape=(size,size)).tocsc()
        K.eliminate_zeros()
        self.K = K
        fixed = [6*(s.node_id-1)+"XYZ".index(d[-1]) for s in g.supports for d in s.restraints]
        self.fixed = np.array(fixed,int)
        self.free = f = np.delete(np.arange(size),fixed)
        if not fixed or min(K.diagonal()[f])<=0:
            raise ValueError("unrestrained mechanism")
        scale = 1/np.sqrt(K.diagonal()[f])
        reduced = K[f][:,f].tocoo()
        reduced.data *= scale[reduced.row]*scale[reduced.col]
        self.scale = scale
        try:
            self.lu = splu(reduced.tocsc(),permc_spec="MMD_AT_PLUS_A",diag_pivot_thresh=0.,
                           options={"SymmetricMode":True,"Equil":False})
        except RuntimeError as e:
            raise ValueError("singular stiffness") from e
        self.pivot = float(self.lu.U.diagonal().min())
        if self.pivot<1.e-11 or not np.array_equal(self.lu.perm_r,self.lu.perm_c):
            raise ValueError("non-positive or ill-conditioned free stiffness")
        self.mass = np.zeros((len(v.xyz),6))
        self.mass[:,:3] = v.nodal_kg[:,None]/1000
        self.mass = self.mass.ravel()
        self.updates = {}
        if len(self.ties):
            # Unit-extension load vectors scaled by sqrt(EA/L). Woodbury
            # removes exactly one dyad per open tie, preserving the original LU.
            T = np.zeros((size,len(self.ties)))
            T[self.bd[self.ties],np.arange(len(self.ties))[:,None]] = (
                self.B[self.ties,0]*np.sqrt(k[self.ties,:1]))
            self.T = T
            self.H = self.solve(T[f])
            self.D = np.eye(T.shape[1])-T[f].T@self.H

    def solve(self,rhs,slack=()):
        s = self.scale if rhs.ndim==1 else self.scale[:,None]
        out = s*self.lu.solve(s*rhs)
        if slack:
            if slack not in self.updates:
                idx = list(slack)
                matrix = self.D[np.ix_(idx,idx)]
                if np.linalg.eigvalsh(matrix)[0]<1.e-10:
                    raise ValueError("mechanism after tie release")
                self.updates[slack] = self.H[:,idx]@np.linalg.inv(matrix),self.T[self.free][:,idx].T
            H,T = self.updates[slack]
            out += H@(T@out)
        return out

    def internal(self,u,active):
        ub,up = u[self.bd],u[self.pd]
        # Form relative translations before applying B. This preserves
        # rigid translations exactly even in short, stiff splice zones.
        ub[:,6:9] -= ub[:,:3]
        ub[:,:3] = 0.
        strain = self.B@ub
        stress = self.k[:,:,None]*strain*active[:,None,:]
        fe = self.B.transpose(0,2,1)@stress
        up = up.reshape(len(up),4,3,-1)
        up -= up[:,:1].copy()
        pe = self.C.transpose(0,2,1)@(self.C@up.reshape(len(up),12,-1))
        pe[:,:3] = -(pe[:,3:6]+pe[:,6:9]+pe[:,9:])
        total = np.zeros_like(u)
        for dofs,values in ((self.bd,fe),(self.pd,pe)):
            for j in range(u.shape[1]):
                total[:,j] += np.bincount(dofs.ravel(),weights=values[:,:,j].ravel(),minlength=len(u))
        return total,strain,stress,fe,pe

    def statics(self,book):
        F = np.column_stack([c.forces for c in book])
        U = np.column_stack([c.prescribed for c in book])
        f = self.free
        if np.any(U[f]):
            raise ValueError("prescribed free displacement")
        rhs = F[f]-self.K[f]@U
        U[f] = self.solve(rhs)
        active = np.ones((len(self.bd),len(book)),bool)
        states = [()]*len(book)
        for j in range(len(book)) if len(self.ties) else ():
            initial = self.T.T@U[:,j]
            for it in range(5):
                extension = self.T.T@U[:,j]
                slack = tuple(np.flatnonzero(extension<0))
                if slack==states[j]:
                    break
                if it==3:
                    # Resolve coupled releases in tie space before the last
                    # backsolve. D z + initial >= 0, z >= 0, z.T w = 0,
                    # where z is the magnitude of each slack shortening.
                    root = np.linalg.cholesky(self.D)
                    z,_ = nnls(root.T,np.linalg.solve(root,-initial))
                    slack = tuple(np.flatnonzero(z>0))
                if it==4:
                    raise ValueError("unresolved tie complementarity")
                states[j] = slack
                active[self.ties,j] = True
                active[self.ties[list(slack)],j] = False
                correction = self.T[:,list(slack)]@(
                    self.T[self.fixed][:,list(slack)].T@U[self.fixed,j])
                U[f,j] = self.solve(rhs[:,j]+correction[f],slack)
        # One residual correction from element work avoids subtractive loss
        # in short splice elements and long, flexible cantilevers.
        residual = F[f]-self.internal(U,active)[0][f]
        for state in set(states):
            cols = [j for j,q in enumerate(states) if q==state]
            U[np.ix_(f,cols)] += self.solve(residual[:,cols],state)
        return F,U,active,states

    def modes(self,slack):
        f = self.free
        s = np.sqrt(self.mass[f])
        def apply(x):
            return s*self.solve(s*x,slack)
        op = LinearOperator((len(f),len(f)),matvec=apply,dtype=float)
        values,vectors = eigsh(op,k=6,which="LA",tol=1.e-11,ncv=22,
                               v0=np.sin(.53+np.arange(len(f))*1.71))
        if values.min()<=0:
            raise ValueError("nonpositive modes")
        phi = np.zeros((len(self.mass),6))
        phi[f] = self.solve(s[:,None]*vectors[:,::-1],slack)
        phi /= np.sqrt(self.mass@(phi*phi))
        return phi


@dataclass
class Result:
    cases: tuple
    displacement: np.ndarray
    reactions: np.ndarray
    residuals: np.ndarray
    axial: np.ndarray
    end_forces: np.ndarray
    active: np.ndarray
    frequencies: np.ndarray
    modes: np.ndarray
    mass_diagonal: np.ndarray
    participation: np.ndarray
    classification: tuple
    sene_shares: np.ndarray
    takeoff: object
    responses: np.ndarray
    governing: tuple
    sensitivity: object
    diagnostics: dict
    engineering_release: bool = False

    @property
    def f1_hz(self):
        return self.frequencies[0]


def _governing(sys,U,R):
    g = sys.g
    layout = g.layout
    wheel = np.array([6*(s.node_id-1)+1 for s in g.supports])
    factor = wheel_factor(g)/np.array([s.wheel_share for s in g.supports])
    records = []
    for ids,A in ((layout.left_tip+layout.right_tip,U),(layout.mid_nodes,U)):
        dofs = 6*(np.array(ids)-1)+1
        i,j = np.unravel_index(abs(A[dofs]).argmax(),(len(ids),A.shape[1]))
        d = dofs[i]
        records.append((d,j,np.sign(A[d,j]),abs(A[d,j])))
    q = R[wheel]*factor[:,None]
    i,j = np.unravel_index(q.argmax(),q.shape)
    records.append((wheel[i],j,factor[i],q[i,j]))
    return records


def _modal_info(sys,phi,freq):
    mass = sys.mass.reshape(-1,6)[:,0]
    motion = phi.reshape(-1,6,6)[:,:3]
    part = np.einsum("i,ijk->kj",mass,motion)**2/mass.sum()
    # Cross-section roll produces antisymmetric vertical motion at paired nodes.
    ids = np.array(sys.g.layout.floor)-1
    roll = motion[ids[:,0],1]-motion[ids[:,1],1]
    sway = motion[ids[:,0],1]+motion[ids[:,1],1]
    amp = np.einsum("i,ijk->kj",mass,motion**2)
    types = tuple("torsion" if a>b and amp[k,1]>.15 else
                  "vertical" if amp[k,1]>=max(amp[k,0],amp[k,2]) else "lateral"
                  for k,(a,b) in enumerate(zip((roll**2).sum(0),(sway**2).sum(0))))
    band = tuple(i+1 for i,hz in enumerate(freq) if 1.5<=hz<=3 and (i==0 or max(part[i])>=.10))
    # Single moving pedestrian represented by independent harmonic point
    # excitations at each floor station. 2% viscous damping. N/tonne -> mm/s².
    peak = []
    for axis,force,lo,hi in ((1,280.,1.5,3.),(2,35.,.75,1.5)):
        omega = np.unique(np.r_[np.linspace(lo,hi,81),np.clip(freq,lo,hi)])
        ratio = omega[:,None]/freq
        transfer = ratio**2/(1-ratio**2+.04j*ratio)
        shape = motion[ids,axis].mean(axis=1)
        peak.append(float(abs((shape**2)@transfer.T).max()*force/1000))
    return part,types,band,peak


@dataclass
class Sensitivity:
    parameters: tuple
    values: np.ndarray
    stiffness_term: np.ndarray
    mass_term: np.ndarray
    total: np.ndarray
    conflicts: dict
    engineering_release: bool = False


def _derivatives(sys,book,U,phi,active,states,records,freq,responses):
    """Differentiate within a fixed topology, diaphragm count, governing
    DOF/case and unilateral active set. All six frequencies plus three
    static objectives and total mass. Frequency terms in Hz/mm, signed.
    """
    v,g = sys.v,sys.g
    adj = np.zeros((len(U),3))
    cols = []
    for i,(d,c,sign,_) in enumerate(records):
        cols.append(c)
        rhs = np.zeros(len(U))
        if i==2:
            # R_p = K_p u - F_p. Extend the adjoint with -e_p.
            adj[d,i] = -sign
            rhs = sys.K[:,d].toarray().ravel()*sign
        else:
            rhs[d] = sign
        adj[sys.free,i] = sys.solve(rhs[sys.free],states[c])
    X = np.column_stack((phi,U[:,cols]))
    Y = np.column_stack((phi,adj))
    enabled = np.column_stack((np.tile(active[:,:1],6),active[:,cols]))
    xb,yb = X[sys.bd],Y[sys.bd]
    sx,sy = sys.B@xb,sys.B@yb
    work = sx*sy*sys.k[:,:,None]*enabled[:,None,:]
    # d log k_shear = (1-r) d log I + r d log A_s + (-3+2r) d log L
    r = sys.shear/(1+sys.shear)
    weights = work[:,[0,2,3,1,4,5]].copy()
    weights[:,[2,1]] += (1-r[:,:,None])*work[:,4:]
    weights[:,4:] *= r[:,:,None]
    weights /= sys.props[:,:,None]
    # A,Iy,Iz,J,Ay,Az,projected height,diaphragm area,geometry
    n = len(v.ends)
    dk = np.zeros((n,9,9))
    dm = np.zeros((n,9,10))
    dk[:,:6] = weights
    l = v.length
    x,y,z = v.basis.transpose(1,0,2)
    dl = x[:,1]
    dx = (np.array([0.,1.,0.])-x*dl[:,None])/l[:,None]
    dy = np.cross([0.,0.,1.],dx)
    dy -= y*np.sum(y*dy,axis=1)[:,None]
    proj = np.hypot(*x[:,:2].T)
    dy /= np.where(proj>1.e-12,proj,1.)[:,None]
    dz = np.cross(dx,y)+np.cross(x,dy)
    db = _beam_basis(v.basis,l,np.stack((dx,dy,dz),axis=1),dl)
    dk[:,8] = ((db@xb*sy+sx*(db@yb))*sys.k[:,:,None]*enabled[:,None,:]).sum(axis=1)
    dk[:,8] += (dl/l)[:,None]*(-work.sum(axis=1)+
                    ((2*r-2)[:,:,None]*work[:,4:]).sum(axis=1))
    # External work per kg and per m². Includes prescribed reactions,
    # braking and exact crossfall; LC5 has no self-weight.
    lam = adj.reshape(-1,6,3)[:,:3]
    accel = np.array([book[c].acceleration for c in cols]).T
    press = np.array([book[c].pressure for c in cols])
    nodal = np.column_stack(((phi.reshape(-1,6,6)[:,:3]**2).sum(axis=1)/1000,
                             (lam*accel).sum(axis=1),np.ones(len(lam))))
    wind = lam[:,0]*press
    kg = nodal[v.ends].mean(axis=1)
    drag = wind[v.ends].mean(axis=1)
    dm[:,0] = kg*(v.rho*l)[:,None]
    dm[:,7] = kg*(v.rho*v.diaphragm_mm)[:,None]
    dm[:,8] = kg*(v.rho*sys.props[:,0]*dl)[:,None]
    dm[:,6,6:9] = drag*(.65e-6*l*proj*np.array([q.wind_cx for q in v.sec]))[:,None]
    dm[:,8,6:9] += drag*(v.drag*dl/l/np.where(proj>0,proj**2,1))[:,None]
    keys,values,K,M = [],[],[],[]
    groups = {}
    for i,m in enumerate(g.members):
        groups.setdefault(m.design_key,[]).append(i)
    for key,idx in groups.items():
        p = g.members[idx[0]].profile
        grad = v.sec[idx[0]].gradient
        for dim in p.dimensions:
            keys.append(key+"."+dim)
            values.append(getattr(p,dim))
        K.extend(grad.T@dk[idx,:8].sum(axis=0))
        M.extend(grad.T@dm[idx,:8].sum(axis=0))
    for j,(key,value) in enumerate(g.layout.depth_parameters):
        w = np.array([node.depth_weights[j] if node.depth_weights else 0 for node in g.nodes])
        delta = w[v.ends[:,1]]-w[v.ends[:,0]]
        keys.append("depth."+key)
        values.append(value)
        K.append(delta@dk[:,8])
        M.append(delta@dm[:,8])
    # Plate thickness: rib count and bearing offsets held fixed.
    keys.append("plate_mm")
    values.append(g.spec.plate_mm)
    K.append(((sys.C@Y[sys.pd])*(sys.C@X[sys.pd])).sum(axis=(0,1))/g.spec.plate_mm)
    a,b,_,d = v.xyz[v.corners].transpose(1,0,2)
    width = np.linalg.norm(b-a,axis=1)
    grid = g.spec.deck_type=="steel_grating"
    panel = np.linalg.norm(d-a,axis=1)*width*materials()[g.plates[0].material]["densityKgPerM3"]*1.e-9
    m = (panel*(.78 if grid else 1.))@nodal[v.corners].mean(axis=1)
    m[6:9] += (width*1.3e-6*(.30 if grid else 1.))@wind[v.corners].mean(axis=1)
    M.append(m)
    K,M = np.asarray(K).T,np.asarray(M).T
    stiff = K[:6]/(8*math.pi**2*freq[:,None])
    inertia = -freq[:,None]*M[:6]/2
    total = np.vstack((stiff+inertia,M[6:9]-K[6:],M[9]))
    values = np.asarray(values)
    return Sensitivity(tuple(keys),values,stiff,inertia,total,
                       build_causal_conflict_graph(keys,values,total,responses))


RESPONSES = ("f1","f2","f3","f4","f5","f6","tip_mm","mid_mm","wheel_n","mass_kg")


def build_causal_conflict_graph(keys,values,total,responses):
    """Local elasticities of minimization objectives (-f, |u|, wheel, mass).
    Frequency maximization is distinct from the exclusion-band audit.
    """
    J = total*values/np.maximum(abs(responses[:,None]),1.e-12)
    J[:6] *= -1
    wins,conflicts = [],[]
    for key,row in zip(keys,J.T):
        for direction in (1,-1):
            better = tuple(RESPONSES[i] for i in np.flatnonzero(direction*row<-.001))
            worse = tuple(RESPONSES[i] for i in np.flatnonzero(direction*row>.001))
            if len(better)>1:
                wins.append((key,direction,better,worse))
        for i in np.flatnonzero(row<-.01):
            for j in np.flatnonzero(row>.01):
                conflicts.append((key,RESPONSES[i],RESPONSES[j],float(-row[i]*row[j])))
    efficiency = [(key,float(row[0]/row[-1]),float(row[6]/row[-1]))
                  for key,row in zip(keys,total.T) if abs(row[-1])>1.e-10]
    return dict(parameters=tuple(keys),constraints=RESPONSES,jacobian=J.tolist(),
                win_win=wins,conflict_pairs=sorted(conflicts,key=lambda x:-x[-1]),
                hz_per_kg=sorted(efficiency,key=lambda x:-x[1]),
                tip_mm_per_kg=sorted(efficiency,key=lambda x:x[2]),engineering_release=False)


def _rail_audit(g,v,R,book):
    """Step 2B adverse work/park levers about the two outermost rails.
    For three or four rails the actual contact check uses all solved
    reactions including every nonuniform support-displacement pattern.
    """
    s = g.spec
    rails = g.layout.rail_positions_mm
    dead = G*v.mass_kg
    live = s.rated_payload_kn*1000
    slope = max(abs(s.crossfall_pct),3.)/100
    cx,cy,_ = v.nodal_kg@v.xyz/v.mass_kg
    wind = v.nodal_drag.sum()
    work,park = wind*s.work_wind_pa,wind*s.park_wind_pa
    hw = max(2600.,abs(v.nodal_drag@v.xyz[:,1]/wind))
    hg = max(2000.,abs(cy))
    ratios = []
    for direction,rail in ((-1,rails[0]),(1,rails[-1])):
        arm = max(direction*(n.x_mm-rail) for n in g.nodes)
        m_live = live*arm/2
        restoring = dead*direction*(rail-cx)
        working = restoring+live*(rails[-1]-rails[0])/4
        overturn = m_live+work*hw+(live+dead)*(slope+BRAKE/G)*hg
        ratios.extend((working/overturn,restoring/(park*hw+dead*slope*hg)))
    rail_loads = np.zeros((len(rails),len(book)))
    for support in g.supports:
        rail_loads[support.rail] += R[(support.node_id-1)*6+1]
    service = [i for i,c in enumerate(book) if c.name not in ("LC5","LC11")]
    light = rail_loads[:,service].min()
    normal = dead if s.dual_drive else max(0.,min(dead/len(rails),light))
    demand = max(0.,1.1*work+(dead+live)*(BRAKE/G-.006))
    return dict(kq=float(min(ratios)),adhesion_reserve_n=float(.14*normal-demand),
                engineering_release=False)


def _diagnostics(sys,fe,axial,R,book):
    g,v = sys.g,sys.v
    compression = np.maximum(0,-axial.min(axis=1))
    moment = v.basis@fe[:,3:6]
    other = v.basis@fe[:,9:]
    stress = (abs(axial)/sys.props[:,0,None]+
              np.maximum(abs(moment[:,1]),abs(other[:,1]))/np.array([p.wy for p in v.sec])[:,None]+
              np.maximum(abs(moment[:,2]),abs(other[:,2]))/np.array([p.wz for p in v.sec])[:,None])
    capacity = {j.node_id:j.capacity_factor for j in g.joints if j.kind=="doubler"}
    utilization,local,stability,joint = [],[],[],[]
    for i,(m,p,mat) in enumerate(zip(g.members,v.sec,v.mats)):
        fy = mat["yieldStrengthMpa"]
        allow = min(mat["allowableComboAMpa"],mat["weldedHazStrengthMpa"]/1.48)
        mu = .9 if m.group.endswith("_chord") else .8 if m.group in (
            "diag_web","vertical_web","x_brace","k_brace") else 1.
        slender = mu*(m.buckling_length_mm or v.length[i])/min(p.ry,p.rz)
        phi = buckling_phi(m.profile,slender,mat["elasticModulusMpa"],fy,m.material)
        stability.append(compression[i]/(p.area*allow*phi))
        local.append(local_stability(m.profile,fy,slender)["utilization"])
        utilization.append(stress[i].max()/allow)
        # Node bearing proxy only. A doubler cannot raise member resistance.
        joint.append(tuple(abs(axial[i]).max()/(.6*p.area*allow*capacity.get(j,1.)) for j in (m.ni,m.nj)))
    ids = [6*(s.node_id-1)+1 for s in g.supports]
    service = [j for j,c in enumerate(book) if c.name!="LC5"]
    return dict(max_stress_ratio=max(utilization),max_compression_ratio=max(stability),
                max_local_ratio=max(local),max_joint_ratio=np.max(joint),
                min_contact_n=R[np.ix_(ids,service)].min(),engineering_release=False)


def evaluate(graph,extra_cases=(),*,sensitivities=True):
    """Full gated evaluation. Columns of responses/derivatives use RESPONSES.
    SENE rows are beams then membranes, columns static cases then modes.
    """
    gap = _check(graph,graph.bridge,150.)
    sys = _System(graph)
    v = sys.v
    book = load_book(graph,v)+list(extra_cases)
    F,U,active,states = sys.statics(book)
    phi = sys.modes(states[0])
    n = len(book)
    enabled = np.column_stack((active,np.tile(active[:,:1],6)))
    X = np.column_stack((U,phi))
    internal,strain,stress,fe,pe = sys.internal(X,enabled)
    R = np.zeros_like(U)
    R[sys.fixed] = internal[sys.fixed,:n]-F[sys.fixed]
    # Recover support tractions with the free residual projected out.
    # This limits roundoff when a prescribed translation is much larger
    # than the local elastic shortening of a portal.
    for state in set(states):
        cols = [j for j,q in enumerate(states) if q==state]
        correction = sys.solve((F-internal[:,:n])[sys.free][:,cols],state)
        inc = sys.K[sys.fixed][:,sys.free]@correction
        if state:
            inc -= sys.T[sys.fixed][:,list(state)]@(sys.T[sys.free][:,list(state)].T@correction)
        R[np.ix_(sys.fixed,cols)] += inc
    loads = (F+R).reshape(-1,6,n)
    net = loads[:,:3].sum(axis=0)
    torques = np.cross(v.xyz[:,:,None],loads[:,:3],axis=1)+loads[:,3:]
    residual = np.vstack((net,torques.sum(axis=0)))
    up = X[sys.pd].reshape(len(sys.pd),4,3,-1)
    up -= up[:,:1].copy()
    energies = np.vstack(((strain*stress).sum(axis=1),((sys.C@up.reshape(pe.shape))**2).sum(axis=1)))
    totals = energies.T.copy().sum(axis=1)
    freq = np.sqrt(totals[n:])/(2*math.pi)
    part,types,band,peak = _modal_info(sys,phi,freq)
    records = _governing(sys,U,R)
    responses = np.r_[freq,[q[-1] for q in records],v.mass_kg]
    sens = _derivatives(sys,book,U,phi,active,states,records,freq,responses) if sensitivities else None
    axial = stress[:,0,:n]
    diag = _diagnostics(sys,fe[:,:,:n],axial,R,book)
    diag.update(_rail_audit(graph,v,R,book))
    diag.update(clearance_mm=gap,min_scaled_pivot=sys.pivot,avoidance_modes=band,
                peak_vertical_m_s2=peak[0],peak_lateral_m_s2=peak[1],
                wheel_ratio=responses[8]/(1000*graph.spec.wheel_limit_kn))
    return Result(tuple(book),U,R,residual,axial,fe[:,:,:n],active,freq,phi,sys.mass,part,types,
                  energies/np.where(totals>0,totals,1),v,responses,tuple(records),sens,diag)

