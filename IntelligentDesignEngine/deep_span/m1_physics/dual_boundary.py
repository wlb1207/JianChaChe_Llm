"""Independent constrained Timoshenko system and common-mass modal comparisons."""
import numpy as np
from scipy.sparse import diags,coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu,eigsh,LinearOperator
from scipy.optimize import linear_sum_assignment
from .graph_dsl import Level3Graph,h,require
from ..elevation_v1 import mechanistic_diagnosis as md
from ..unified.fast_solver import section as beam_section
from .loads_extended import load_book
from .splices import compile_joints, connections


def extend_network(spec,g,items):
    """Lower user graph to BEAM188, retaining local axes, mass and eccentric end links."""
    if not hasattr(spec,'network'):
        return
    net=spec.network
    known={tuple(np.round(p,7)):j+1 for j,p in enumerate(g['nodes'])}
    master=dict(g['rigid'])
    ids={}
    points=list(g['nodes'])
    for node in net.ports:
        key=tuple(np.round(node.xyz,7))
        if key not in known:
            points.append(node.xyz)
            known[key]=len(points)
        idx=known[key]
        ids[node.name]=idx
        if node.anchor_mm:
            target=known.get(tuple(np.round(node.anchor_mm,7)))
            require(target and target<=len(g['nodes']) and np.linalg.norm(np.subtract(node.xyz,node.anchor_mm))<=150,
                    'attachment outside parent')
            if idx!=target:
                require(idx>len(g['nodes']) and idx not in master,'redundant attachment')
                master[idx]=master.get(target,target)
    g['nodes']=np.array(points)
    g['rigid']=sorted(master.items())
    g['masses']=np.pad(g['masses'],(0,len(points)-len(g['masses'])))
    ledger={p['id']:p for p in g['ledger']}
    for p in items.values():
        if 'endpoints' not in p:
            continue
        i,j=[ids[k] for k in p['endpoints']]
        require(i!=j,'collapsed link')
        row=ledger[p['id']]
        for k,w in row['distribution']:
            g['masses'][k-1]-=w*row['kg']
        row.update(beam=True,distribution=[(i,.5),(j,.5)])
        line=md.line(p,False)
        g['beams'].append(dict(i=i,j=j,kind=p['kind'],part=p['id'],section=line['section'],z=line['z'],mat=p['mat']))
        g['members']+=1
    g['masses'][abs(g['masses'])<1.e-10]=0


def _cut_envelopes(items):
    """Supply the existing wind union with the true extremes of each cut.

    The projection routine accepts just the historical four-field extrusion.
    Pass the actual support bounds as temporary envelopes for that calculation
    only. The mass, centre of gravity, axes and beam stock are unchanged.
    """
    from ..mfg.mfg_assembly import prism_caps
    envelopes=[]
    for p in items:
        if "end_planes" in p:
            points=np.vstack(prism_caps(p))
            p=dict(p,cut_geometry=["block",points.min(0),np.ptp(points,axis=0)])
        envelopes.append(p)
    return envelopes


def model(spec,l,items):
    reg=spec.registry()
    from .reconstruct import analysis_takeoff
    items=analysis_takeoff(items)
    grades=sorted(set(p['material'] for p in items))
    byid={p['id']:dict(p,mat=grades.index(p['material'])+1) for p in items}
    rails=[x+spec.portal.offset for x in l['rails']]
    has_axes = any("fea_axis" in p for p in items)
    r1 = isinstance(spec,Level3Graph) or bool(l.get("ssot")) or has_axes
    if r1:
        from .ssot_audit import PRIMARY, validate_rigid_links
        require(l.get("ssot") and has_axes and all("fea_axis" in p for p in items
                if p["kind"] in PRIMARY), "missing structural axes or R1 datum")
        require(len(byid)==len(items),"duplicate stock id")
        g=md.mesh(list(byid.values()),rails,False)
        require(g.get("geometry_revision")=="R1","invalid joint compiler")
    else:
        # Imported pre-R1 stock used the original header datum and pitch.
        dy=60-spec.portal.depth/2
        def centreline(p,mpp):
            row=md.line(p,mpp)
            if row['kind']=='compact header':
                for key in ('a','b'):
                    row[key][1]=-320.
            return row
        g=h.bind(md.mesh,line=centreline)(list(byid.values()),rails,False)
        headers={e[k]-1 for e in g['beams'] if e['kind']=='compact header' for k in ('i','j')}
        g['nodes'][list(headers),1]+=dy
    extend_network(spec,g,byid)
    if r1:
        # Inspect raw links before legacy flattening can discard a cycle or
        # collapse two conflicting assignments to the same slave node.
        g["header_offset_mm"] = spec.portal.offset
        validate_rigid_links(g)
    # md.mesh may retain a station node that has no beam after the T1 split.
    # Remove only genuinely unused nodes and reindex all graph references.
    used=set(g.get('supports',[]))
    for beam in g['beams']:
        used.update((beam['i'],beam['j']))
    for i,j in g.get('rigid',[]):
        used.update((i,j))
    keep=sorted(used)
    if len(keep) != len(g['nodes']):
        remap={old:new for new,old in enumerate(keep,1)}
        g['nodes']=g['nodes'][np.asarray(keep)-1]
        g['masses']=g['masses'][np.asarray(keep)-1]
        for item in g["ledger"]:
            item["distribution"]=[(remap[i],w) for i,w in item["distribution"]]
        g['supports']=[remap[x] for x in g.get('supports',[])]
        g['rigid']=[(remap[i],remap[j]) for i,j in g.get('rigid',[])]
        for beam in g['beams']:
            beam['i']=remap[beam['i']]
            beam['j']=remap[beam['j']]
    # A disconnected graph is a hard error. No artificial rigid bridge is
    # introduced at this layer.
    links=[(beam['i'],beam['j']) for beam in g['beams']]+list(g['rigid'])
    if links:
        aa,bb=np.asarray(links,dtype=int).T-1
        components=connected_components(coo_matrix((np.ones(len(aa)),(aa,bb)),
                                      shape=(len(g['nodes']),)*2), directed=False)[0]
        require(components==1,'disconnected load path')
    # Flatten the one-way weld ties so md.frame receives a direct master for
    # every slave node.
    raw_rigid=dict(g.get('rigid',[]))
    def master(node):
        seen=set()
        while node in raw_rigid and node not in seen:
            seen.add(node)
            node=raw_rigid[node]
        return node
    g['rigid']=sorted((slave,master(slave)) for slave in raw_rigid
                      if slave != master(slave))
    for e in g['beams']:
        p=byid[e['part']]
        mat=reg[p['material']]
        e.update(grade=p['material'],limit=mat.limit(p['joint']=='weld'),
                 E_mpa=mat.E_mpa,nu=mat.nu,G_mpa=mat.E_mpa/(2*(1+mat.nu)),
                 rho_t_mm3=mat.rho_t_mm3,zone=p.get('zone',''),
                 original_kind=p.get('original_kind',p.get('kind')),
                 level3_kind=p.get('level3_kind',p.get('kind')))
    x=g['nodes'][:,0]
    g.update(rails=l['rails'],arms=[min(l['rails'])-min(x),max(x)-max(l['rails'])],
             grades=grades,span=spec.bridge.span,job=spec.name,engineering_release=False,
             families=[reg[dict(spec.zones)[z]].family for z in ('root_truss','mid_truss','outer_truss')],
             spring=spec.rails.kn_mm*500,settlement=spec.rails.error)
    if r1:
        validate_rigid_links(g)
        compile_joints(g,l,items,reg)
    loads = _cut_envelopes(items) if r1 else items
    if any(item.get("safety_module") for item in items):
        from .loads_extended import safety_weight_audit
        g["safety_weight"] = safety_weight_audit(g,items)
        g["safety_modules_summary"] = g["safety_weight"]["safety_modules_summary"]
        g["normative_waivers"] = l.get("normative_waivers",[])
    g['cases'],g['info']=load_book(spec,g,l,loads)
    if r1:
        # M2 retains existing proof states. Build them from the same envelope
        # here so the 105% case cannot revert to a square-ended wind shadow.
        from ..m2_core.mechanics import add_proof_cases
        add_proof_cases(spec,g,l,loads)
    return g


def _element_stiffness_timoshenko(e, xyz):
    """Return the exact local 12-DOF matrix used by md.frame."""
    i, j = e['i']-1, e['j']-1
    delta=np.asarray(xyz[j]-xyz[i],dtype=float)
    L=float(np.linalg.norm(delta))
    require(L>0., 'zero length beam')
    X=delta/L
    Z=np.asarray(e['z'],dtype=float)
    Y=np.cross(Z,X)
    yn=float(np.linalg.norm(Y))
    require(yn>1.e-12, 'parallel beam local axes')
    Y/=yn
    T=np.stack((X,Y,np.cross(X,Y)),axis=0)
    A,Iy,Iz,Jt=beam_section(e['section'])
    E=float(e.get('E_mpa',206000.))
    nu=float(e.get('nu',.28))
    G=float(e.get('G_mpa',E/(2.*(1.+nu))))
    K=np.zeros((12,12),dtype=float)
    for a,c in ((0,E*A),(3,G*Jt)):
        K[a,a]=K[a+6,a+6]=c/L
        K[a+6,a]=K[a,a+6]=-c/L
    shear=np.full(2,.5,dtype=float)
    if e['section'][0]=='I':
        _,width,_,height,t,*_=e['section']
        shear[:]=np.array([2.*width,height-2.*t])/(2.*width+height-2.*t)
    for a,b,length,I in ((1,5,L,Iz),(2,4,-L,Iy)):
        psi=12.*E*I/(shear[a-1]*G*A*L**2)
        r,s,t,p=(E*I/(1.+psi)/L**3*v
                 for v in (12.,6.*length,(4.+psi)*L**2,(2.-psi)*L**2))
        ix=np.array([a,b,a+6,b+6])
        K[np.ix_(ix,ix)]=np.array([[r,s,-r,s],[s,t,-s,p],
                                    [-r,-s,r,-s],[s,p,-s,t]])
    return K,T,L


def _local_modal_dofs(e, xyz, phi):
    i,j=e['i']-1,e['j']-1
    _,T,_=_element_stiffness_timoshenko(e,xyz)
    q=np.empty(12,dtype=float)
    q[:3]=T@phi[i,:3]
    q[3:6]=T@phi[i,3:6]
    q[6:9]=T@phi[j,:3]
    q[9:12]=T@phi[j,3:6]
    return q


def mse_breakdown(g, phi, mode_indices=None, frequencies=None, matrices=None,
                  K=None, M=None):
    """Report member strain energy and an independent modal-energy check.

    Native ANSYS eigenvectors are mass-normalized by the result reader.  Their
    independently assembled Timoshenko stiffness energy is compared with
    ``0.5 * omega**2`` for the unit generalized mass.  A supplied fast-solver
    ``(K, M)`` pair is checked directly from both quadratic forms, without
    reconstructing one value from the other.
    """
    raw_phi=np.asarray(phi)
    if matrices is not None:
        require(K is None and M is None and len(matrices)==2,'modal matrices')
        K,M=matrices
    if (K is None) != (M is None):
        raise ValueError('modal matrices')
    compressed=False
    if K is not None and ((raw_phi.ndim==1 and raw_phi.size==K.shape[0]) or
                          (raw_phi.ndim==2 and raw_phi.shape[0]==K.shape[0] and
                           not (raw_phi.shape[0]==len(g['nodes']) and raw_phi.shape[1]>=6))):
        compressed=True
        vectors=raw_phi.reshape(-1,1) if raw_phi.ndim==1 else raw_phi
        phi=np.zeros((len(g['nodes']),6,vectors.shape[1]),dtype=float)
    else:
        phi=raw_phi
        if phi.ndim==2:
            phi=phi[:,:,None]
        require(phi.ndim==3 and phi.shape[0]==len(g['nodes']) and phi.shape[1]>=6,
                'modal energy shape')
        vectors=None
    modes_to_use=list(range(phi.shape[2])) if mode_indices is None else list(mode_indices)
    kind_zone={'portal leg':'portal_leg','compact header':'compact_header',
               'portal stay':'portal_stay','root chord':'root_chord',
               'mid chord':'mid_chord','outer chord':'outer_chord',
               'vertical web':'web','gravity diagonal':'web','warren web':'web',
               'lower tie':'sway','sway X':'sway','bottom X':'sway',
               'tower post':'tower','landing rail':'tower','ring tie':'tower'}
    if frequencies is not None:
        frequencies=np.asarray(frequencies,dtype=float)
        require(frequencies.ndim==1 and
                len(frequencies)>=max(modes_to_use,default=-1)+1,
                'modal frequency inventory')
    if K is not None:
        require(frequencies is not None,'modal frequencies for matrix check')
    if K is not None:
        require(K.shape[0]==K.shape[1] and M.shape==K.shape,'modal matrix shape')
    xyz=np.asarray(g['nodes'],dtype=float)
    beam_mass=np.zeros(len(xyz),dtype=float)
    beam_kg=[]
    for e in g['beams']:
        _,_,L=_element_stiffness_timoshenko(e,xyz)
        A=beam_section(e['section'])[0]
        kg=L*A*float(e.get('rho_t_mm3',7.85e-9))*1000.*e.get("mass_scale",1.)
        beam_kg.append(kg)
        beam_mass[e['i']-1]+=kg/2.
        beam_mass[e['j']-1]+=kg/2.
    modal_mass=np.asarray(g['masses'],dtype=float)+beam_mass
    def direct_vector(k):
        v=np.asarray(phi[:,:,k],dtype=float).reshape(-1)
        if len(v)==K.shape[0]:
            return v
        from .splices import shared_dofs
        independent=sorted(set(range(1,len(xyz)+1))-set(dict(g.get("rigid",()))))
        dofs=np.zeros((len(xyz),6),dtype=int)
        dofs[np.array(independent)-1]=np.arange(6*len(independent)).reshape(-1,6)
        dofs=shared_dofs(g,dofs)
        require(K.shape[0]==dofs.max()+1,'modal matrix and vector size')
        out=np.empty(K.shape[0])
        indices=np.array(independent)-1
        out[dofs[indices]]=phi[indices,:6,k]
        return out
    all_rows=[]
    for k in modes_to_use:
        strain={}; axial_energy={}; kinetic={}
        if compressed:
            qstiff0=float(vectors[:,k] @ (K @ vectors[:,k]))
            require(qstiff0>0.0,'modal quadratic stiffness')
            strain={'assembled':.5*qstiff0}; axial_energy={'assembled':0.0}; kinetic={'assembled':0.0}
        else:
            kinetic["equipment"]=float(.5*np.dot(g["masses"],np.sum(phi[:,:3,k]**2,axis=1))/1000.)
        for index,e in enumerate(() if compressed else g['beams']):
            i,j=e['i']-1,e['j']-1
            K_e,T,L=_element_stiffness_timoshenko(e,xyz)
            q=_local_modal_dofs(e,xyz,phi[:,:,k])
            se=float(.5*q@K_e@q)
            E=float(e.get('E_mpa',206000.))
            A=beam_section(e['section'])[0]
            ae=float(.5*E*A/L*(q[6]-q[0])**2)
            zone=kind_zone.get(e.get('level3_kind'),
                               kind_zone.get(e.get('kind'),'other'))
            strain[zone]=strain.get(zone,0.)+se
            axial_energy[zone]=axial_energy.get(zone,0.)+ae
            # The endpoint masses are lumped once. Hardware at a many-way
            # node must not acquire one copy per incident element.
            ke=float(.25*beam_kg[index]/1000.*np.sum(phi[[i,j],:3,k]**2))
            kinetic[zone]=kinetic.get(zone,0.)+ke
        # The four-rail equalizer is a real vertical UY spring in the
        # assembled frame.  Its potential energy belongs in phi^T K phi and
        # must be included independently of the member strain-energy ledger.
        if g.get('spring',0.0):
            spring_energy=float(.5*float(g['spring'])*
                                sum(float(phi[s-1,1,k])**2 for s in g['supports']))
            strain['rail_equalizer']=strain.get('rail_equalizer',0.)+spring_energy
        for joint in g.get("splices",()) if not compressed else ():
            rotation=phi[joint["i"]-1,4:6,k]-phi[joint["j"]-1,4:6,k]
            energy=.5*sum(v*v*joint[key] for v,key in zip(rotation,("kry_nmm_rad","krz_nmm_rad")))
            strain["end_plates"]=strain.get("end_plates",0.)+energy
        st=sum(strain.values())
        require(np.isfinite(st) and st>0.0,'modal strain energy')
        kt=sum(kinetic.values()) or 1.
        total_axial=sum(axial_energy.values())
        total_nonaxial=st-total_axial
        expected=None
        conservation_error=None
        modal_generalized_mass=None
        direct_stiffness_energy=None
        if frequencies is not None:
            omega=2.*np.pi*float(frequencies[k])
            if K is None:
                # ANSYS modal.rst stores unit generalized-mass modes.  Keep
                # the physical reference energy independent of the assembled
                # displacement norm and record the real FE-model offset.
                expected=float(.5*omega**2)
                direct_stiffness_energy=float(st)
                modal_generalized_mass=1.0
            else:
                v=vectors[:,k] if compressed else direct_vector(k)
                qmass=float(v @ (M @ v))
                qstiff=float(v @ (K @ v))
                require(qmass>0.0 and qstiff>=0.0,'modal quadratic forms')
                modal_generalized_mass=qmass
                expected=float(.5*omega**2*qmass)
                direct_stiffness_energy=float(.5*qstiff)
            conservation_error=float((direct_stiffness_energy-expected)/
                                     max(abs(expected),1.e-30))
            if K is not None:
                require(abs(conservation_error)<1.e-8,
                        'modal energy conservation')
            else:
                # The ANSYS path is a diagnostic comparison between the
                # assembled Timoshenko energy and the physical unit-mass
                # reference.  Preserve the measured offset in the row and
                # reject only non-finite values.  The fast (K,M) path above
                # remains the strict unit-test conservation gate.
                require(np.isfinite(conservation_error),
                        'modal energy conservation')
        all_rows.append(dict(mode=k+1,
                             strain_energy_pct={z:100*v/st for z,v in strain.items()},
                             kinetic_energy_pct={z:100*v/kt for z,v in kinetic.items()},
                             strain_energy_nmm=strain,
                             strain_energy_axial_nmm=axial_energy,
                             strain_energy_bending_shear_torsion_nmm={
                                 z:strain.get(z,0.)-axial_energy.get(z,0.)
                                 for z in strain},
                             axial_fraction=total_axial/st,
                             bending_shear_torsion_fraction=total_nonaxial/st,
                             total_strain_energy_nmm=st,
                             direct_stiffness_energy_nmm=direct_stiffness_energy,
                             expected_modal_energy_nmm=expected,
                             conservation_relative_error=conservation_error,
                             modal_generalized_mass=modal_generalized_mass,
                             kinetic_energy_kg_mm2_s2=kinetic,
                             modal_mass_tonnes=float(np.sum(modal_mass/1000.)),
                             top_zones=sorted(strain,
                                              key=strain.get,reverse=True)[:3]))
    return dict(modes=all_rows, zone_order=sorted({z for x in all_rows for z in
                                                   (*x['strain_energy_pct'],*x['kinetic_energy_pct'])}),
                engineering_release=False)

def modal_strain_energy(g, phi, mode_indices=None, frequencies=None):
    return mse_breakdown(g, phi, mode_indices, frequencies)


def modes(g,spec):
    xyz=g['nodes']
    link=[(b['i'],b['j']) for b in g['beams']]+list(g['rigid'])+connections(g)
    a,b=np.array(link).T-1
    require(connected_components(coo_matrix((np.ones(len(a)),(a,b)),shape=(len(xyz),)*2),directed=False)[0]==1,
            'disconnected load path')
    K,M,F,free,ix,S,supp,R,dofs=h.bind(md.frame,REG=spec.registry())(g)
    if g['spring']:
        d=np.zeros(K.shape[0])
        d[supp]=g['spring']
        K=K+diags(d)
        free=np.union1d(free,supp)
    out={}
    for state in ('walking','braking'):
        if state=='braking':
            free=np.setdiff1d(free,dofs[np.array(g['supports'])-1,2])
        A=K[free][:,free].tocsc()
        # Symmetric no-pivot LDL via SuperLU. Positive inertia over all free DOFs.
        scale=diags(1/np.sqrt(A.diagonal()))
        B=(scale@A@scale).tocsc()
        require(np.max(abs(B-B.T))<1e-10,'nonsymmetric stiffness')
        lu=splu(B,permc_spec='MMD_AT_PLUS_A',diag_pivot_thresh=0,options=dict(SymmetricMode=True,Equil=False))
        pivots=lu.U.diagonal()
        require(np.array_equal(lu.perm_r,lu.perm_c) and pivots.min()>1e-12,'mechanism')
        inv=LinearOperator(A.shape,matvec=lambda v:scale@lu.solve(scale@v))
        lam,V=eigsh(A,M=M[free][:,free],k=12,sigma=0,v0=np.ones(len(free)),OPinv=inv)
        require(lam.min()>0,'free mode')
        full=np.zeros((len(F),12))
        full[free]=V
        node_phi=np.einsum('nij,njk->nik',R,full[dofs])
        D=np.zeros((len(F),3))
        D[dofs[:,:3]]=np.eye(3)
        eff=(full.T@(M@D))**2/np.diag(D.T@(M@D))
        out[state]=dict(hz=np.sqrt(lam)/(2*np.pi),Y=eff[:,1],Z=eff[:,2],
                        min_scaled_pivot=min(pivots),_phi=node_phi)
        if state=='walking':
            first=full
        else:
            out['MAC']=match(first.T@(M@full),np.diag(first.T@(M@first)),np.diag(full.T@(M@full)))
    return out


def fast_broadband_screen(g, analysis, damping_pct=2, band=(1.35,3.30)):
    """Screen the reduced model before CAD using its actual mode shapes."""
    row=analysis['walking']; phi=np.asarray(row['_phi']); hz=np.asarray(row['hz'])
    grid=np.linspace(float(band[0]),float(band[1]),6001)
    w=grid[:,None]; zeta=float(damping_pct)/100.
    H=-w*w/(hz[None,:]**2-w*w+2j*zeta*w*hz[None,:])
    peaks={}
    for axis,name in ((1,'Y'),(2,'Z')):
        P=np.array([phi[ids,axis].mean(0) for ids in md.platform(g)]).T
        response=H@(P**2)
        flat=np.unravel_index(np.argmax(np.abs(response)),response.shape)
        peaks[name]=dict(acc=float(abs(response[flat])),hz=float(grid[flat[0]]),
                         side=['left','right'][flat[1]])
    peak=max(peaks.values(),key=lambda x:x['acc'])
    return dict(band_hz=[float(band[0]),float(band[1])],damping_pct=damping_pct,
                Y=peaks['Y'],Z=peaks['Z'],peak_acc=float(peak['acc']),
                governing_axis='Y' if peaks['Y']['acc']>=peaks['Z']['acc'] else 'Z',
                broadband_pass=bool(peak['acc']<=5.2),screen_limit=5.2)


def match(cross,x,y):
    mat=abs(cross)**2/np.outer(x,y)
    require(np.isfinite(mat).all() and mat.max()<=1+1e-8,'MAC normalization')
    i,j=linear_sum_assignment(-mat)
    return dict(matrix=mat,assigned_mode=j+1,assigned_mac=mat[i,j])


def mass_mac(g,u,q,v,count=12):
    # Fixed physical observables on the common part set. Sample each beam at
    # identical normalized arc coordinates, even after remeshing or ID changes.
    def samples(model,U):
        lines={}
        for e in model['beams']:
            lines.setdefault((e['kind'],e['part']),[]).append((e['i']-1,e['j']-1))
        rows={}
        for (kind,part),edges in lines.items():
            ids=[edges[0][0]]+[b for a,b in edges]
            xyz=model['nodes'][ids]
            t=np.r_[0,np.cumsum(np.linalg.norm(np.diff(xyz,axis=0),axis=1))]
            key=(part,kind,*np.round(xyz[[0,-1]].mean(0),3))
            if key in rows:
                raise ValueError('ambiguous MAC station')
            # Two-point Gauss quadrature in each eighth of the cut length.
            p=((np.arange(8)[:,None]+.5+np.array([-1,1])/(2*np.sqrt(3)))/8).ravel()*t[-1]
            j=np.searchsorted(t,p)
            a=((p-t[j-1])/(t[j]-t[j-1]))[:,None,None]
            w=U[ids,:3,:count]
            rows[key]=((1-a)*w[j-1]+a*w[j],part)
        return rows
    def weights(m):
        return {e['id']:e['kg'] for e in m['ledger']}
    A,B=samples(g,u),samples(q,v)
    common=sorted(A.keys()&B.keys())
    x,y=weights(g),weights(q)
    w=np.array([(x[A[k][1]]+y[B[k][1]])/2 for k in common])
    def array(data):
        return (np.stack([data[k][0] for k in common])*np.sqrt(w[:,None,None,None]/16)).reshape(-1,count)
    X,Y=array(A),array(B)
    return dict(**match(X.T@Y,(X**2).sum(0),(Y**2).sum(0)),shared_cuts=len(w),shared_kg=w.sum())
