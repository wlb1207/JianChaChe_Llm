"""A1 offline mechanics and adversarial contract tests. No solve or cloud access."""
from dataclasses import replace,asdict
from itertools import product
import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.m1_physics import graph_dsl as d
from IntelligentDesignEngine.deep_span.m1_physics.deformed_clearance import closest,prisms,evaluate
from IntelligentDesignEngine.deep_span.m1_physics.dual_boundary import match,model,modes
from IntelligentDesignEngine.deep_span.m1_physics.mother_and_norms import canonical,references,rated_evidence,dual_norm
from IntelligentDesignEngine.deep_span.m1_physics.results import frf,frf_broadband,walking_stiffness_floor
from IntelligentDesignEngine.deep_span.m1_physics.clash_guard import f06_proof
from IntelligentDesignEngine.deep_span.m1_physics.reconstruct import (
    validate_level3,rewrite_framing_and_haunch,rewrite_portal_stays,
    rewrite_zonal_web_topology,rewrite_zonal_bracing,rewrite_tower_clash_clearance,
    level3_part_rows)
from IntelligentDesignEngine.deep_span.m1_physics.native import states,deck,anchors
from IntelligentDesignEngine.deep_span.m1_physics.walkway_swept import path,portal
from IntelligentDesignEngine.deep_span.m1_physics.run_m1_physics_verify import EVIDENCE,integrity
from IntelligentDesignEngine.deep_span.m1_physics.publication import joints


@pytest.fixture(scope='module')
def fleet():
    return d.fleet()


@pytest.fixture(scope='module')
def frame(fleet):
    from IntelligentDesignEngine.deep_span.m1_physics.reconstruct import analysis_takeoff
    spec=fleet[4]
    l,stock=d.fabricate(spec)
    return spec,l,model(spec,l,analysis_takeoff(stock["parts"]))


def test_v4_safety_nodal_masses_dead_load_and_eccentric_moments(frame):
    from IntelligentDesignEngine.deep_span.m1_physics.loads_extended import (
        G, PHI4, load_book, safety_weight_audit)
    from IntelligentDesignEngine.deep_span.m1_physics.reconstruct import analysis_takeoff
    from IntelligentDesignEngine.deep_span.mfg.catalogue import BY_KIND
    spec,layout,g=frame
    _,shop=d.fabricate(spec)
    items=analysis_takeoff(shop["parts"])
    kits={p["id"]:p for p in items if p["kind"] in BY_KIND}
    n=len(layout["rails"])
    mass=sum(p["total_mass_kg"] for p in kits.values())
    assert g["safety_weight"]["parts"]==len(kits)==48*n
    assert mass==pytest.approx(g["safety_weight"]["mass_kg"])
    # Independent stock calculation, with the two lips on the released
    # fork, two M20 sets, four base holes and both motor chamfers.
    steel,rubber,hole=7.85e-6,1.15e-6,np.pi*11**2
    each={
        "anti_derail_hooks":steel*((164*158-2*hole)*10+(164*178+38*14-2*hole)*16),
        "wind_lock_clamps":steel*((164*168+16*4+26*4-2*hole)*16+
                                  2*np.pi*(10**2*76+(17**2-10**2)*31)),
        "drive_motor_mounts":steel*(10*16*236+(160*286-4*hole)*16+(180*138-38**2)*140),
        "end_buffers_and_limits":steel*(94*176*10+(240*246-4*hole)*16)+rubber*np.pi*44**2*120}
    assert set(g["safety_modules_summary"])==set(each)
    for key,row in g["safety_modules_summary"].items():
        count=n*(4 if key in ("anti_derail_hooks","wind_lock_clamps") else 2)
        assert row["count"]==count and row["mass_kg"]==pytest.approx(each[key]*count,abs=1.e-7)
    assert g["safety_weight"]["gravity_n"]==pytest.approx(G*mass)
    assert g["safety_weight"]["rail_fixed_mass_kg"]==pytest.approx(
        sum(p["total_mass_kg"] for p in kits.values() if p["rail_fixed"]))
    assert g["kg"]==pytest.approx(sum(r["total_mass_kg"] for r in items))
    assert not set(kits).intersection(b["part"] for b in g["beams"])
    assert {p["id"] for p in items}=={p["id"] for p in g["ledger"]}
    nonkit=[p for p in g["ledger"] if p["id"] not in kits]
    base=dict(g,ledger=nonkit,kg=g["kg"]-mass)
    base_loads,_=load_book(spec,base,layout,[p for p in items if p["id"] not in kits])
    nodal=np.zeros_like(g["masses"])
    for p in nonkit:
        if not p["beam"]:
            for i,w in p["distribution"]:
                nodal[i-1]+=p["kg"]*w
    expected=np.zeros_like(g["cases"]["D"])
    for p in kits.values():
        cg=np.asarray(p["centroid_mm"])
        i,=[j-1 for j in g["supports"] if abs(g["nodes"][j-1,0]-p["rail_x_mm"])<100
            and np.sign(g["nodes"][j-1,2])==np.sign(cg[2])]
        nodal[i]+=p["total_mass_kg"]
        force=np.array([0.,-G*PHI4*p["total_mass_kg"],0.])
        expected[i]+=np.r_[force,np.cross(cg-g["nodes"][i],force)]
    np.testing.assert_allclose(g["masses"],nodal,rtol=0,atol=1.e-7)
    np.testing.assert_allclose(g["cases"]["D"]-base_loads["D"],expected,rtol=0,atol=1.e-6)
    assert np.max(abs(expected[:,3:]))>1.
    from IntelligentDesignEngine.deep_span.m1_physics.deformed_clearance import motions
    displacement=np.zeros((1,len(g["nodes"]),6))
    displacement[:,:,1]=3.
    for part,(_,delta) in zip(kits.values(),motions(kits.values(),g,displacement),strict=True):
        assert np.all(delta[:,:,1]==(0. if part["rail_fixed"] else 3.))
    with pytest.raises(ValueError,match="nodal mass"):
        safety_weight_audit(dict(g,masses=g["masses"]+1.),items)
    with pytest.raises(ValueError,match="duplicate ledger"):
        safety_weight_audit(dict(g,ledger=[*g["ledger"],g["ledger"][0]]),items)


def test_compression_length_check_uses_the_same_reduced_member_resistance():
    from IntelligentDesignEngine.deep_span.m1_physics.stability_checks import slenderness_screen
    high=dict(part="through",family="steel",compression_n=110.,column_ratio=.50001,slenderness=150.1)
    low=dict(high,part="low",column_ratio=.5,slenderness=200.)
    tension=dict(high,part="tie",compression_n=0.,column_ratio=0.,slenderness=210.)
    result=slenderness_screen([low,high,tension])
    assert not result["passed"] and result["failed_parts"]==["through"]
    assert result["critical"]["slenderness_limit"]==150. and result["maximum"]["slenderness_limit"]==200.
    assert result["excluded"]==1
    assert slenderness_screen([low,dict(high,slenderness=150.)])["passed"]
    assert not slenderness_screen([dict(low,slenderness=200.01)])["passed"]


def test_spatial_initial_stress_matches_exact_rod_second_variation():
    from scipy.linalg import expm_frechet
    from IntelligentDesignEngine.deep_span.m1_physics import spatial_stability as ss
    rng=np.random.default_rng(101)
    for _ in range(5):
        d,t,w,f,m=rng.standard_normal((5,3))
        H=ss.stress_hessian(f,m)
        assert np.array_equal(H,H.T)
        x=np.concatenate((d,t,w))
        axis=np.array([1.,0.,0.])
        def work(q):
            R,Rp=expm_frechet(ss.cross_matrix(q*t),ss.cross_matrix(q*w))
            C=R.T@Rp
            return f@(R.T@(axis+q*d)-axis)+m@np.array([C[2,1],C[0,2],C[1,0]])
        def second(h):
            return (work(h)+work(-h)-2*work(0.))/h**2
        exact=(4*second(.001)-second(.002))/3.
        assert x@H@x==pytest.approx(exact,rel=1.e-7,abs=1.e-8)


def test_quadratic_timoshenko_pinned_column_converges_with_shear():
    """At pinned ends d_y=(1+P/k)theta_z, hence P(1+P/k)=pi^2 EI/L^2."""
    from scipy.linalg import eigh
    from IntelligentDesignEngine.deep_span.m1_physics import spatial_stability as ss
    L,EI,k=4.,2.,30.
    ref=.5*k*(np.sqrt(1+4*np.pi**2*EI/(k*L**2))-1)
    def root(n):
        # Local order is end I, end J and quadratic midpoint.
        K=np.zeros((4*n+2,4*n+2))
        G=np.zeros_like(K)
        props=np.diag([100.,k,k,1.,EI,EI])
        sel=[1,5,7,11,13,17]
        H=ss.stress_hessian(np.array([-1.,0.,0.]),np.zeros(3))
        for xi in (-1./np.sqrt(3.),1./np.sqrt(3.)):
            Q,B=ss.operators(np.array([L/n]),xi)
            Q,B=Q[0][:,sel],B[0][:,sel]
            for i in range(n):
                ids=4*i+np.array([0,1,4,5,2,3])
                K[np.ix_(ids,ids)]+=B.T@props@B*(L/(2*n))
                G[np.ix_(ids,ids)]+=Q.T@H@Q*(L/(2*n))
        free=np.delete(np.arange(len(K)),[0,4*n])
        ix=np.ix_(free,free)
        return 1./eigh(-G[ix],K[ix],eigvals_only=True)[-1]
    coarse,fine=root(2),root(16)
    assert abs(fine-ref)<abs(coarse-ref)/100.
    assert fine==pytest.approx(ref,rel=1.e-5)


def test_deformed_outer_tighter_than_nodes():
    # A 20 high cheek moves 3 upward below an obstacle over the middle of its span.
    # End nodes at x=0,100 cannot see either the soffit projection or the outer fibre.
    row=dict(id='bracket',kind='bracket',group='03',shape=['block',[0,-10,-4],[100,20,8]])
    cheek=dict(id='truck',kind='truck cheek',group='03',shape=['block',[20,-20,-5],[5,5,10]])
    obs=dict(id='bridge',kind='rib',group='11',shape=['prism',
        [[44,20,-10],[56,20,-10],[56,40,-10],[44,40,-10]],[0,0,20],[]])
    g=dict(nodes=np.array([[0.,0,0],[100.,0,0]]),beams=[],supports=[1,2])
    U=np.zeros((2,2,6))
    U[1,:,1]=3
    answer,_=evaluate([row,cheek,obs],g,U,['unloaded','loaded'])
    a=answer['structure']
    assert a['mm']==pytest.approx(7) and a['case']=='loaded'
    assert a['mm']<np.hypot(44,17)
    assert 44-1e-5<=a['p_bridge_mm'][0]<=56+1e-5
    assert np.linalg.norm(a['p_bridge_mm']-a['p_vehicle_mm'])==pytest.approx(7)


@pytest.mark.parametrize('offset,expected', [((0,0,0),0),((2,0,0),0),((0,0,5),3),((5,6,14),13)])
def test_finite_solid_distances(offset,expected):
    v=np.array(list(product((-1,1),repeat=3)),float)
    distance,p,q=closest(v,v+offset)
    assert distance==pytest.approx(expected,abs=1e-7)
    assert np.linalg.norm(p-q)==pytest.approx(distance)


def test_reentrant_soffit():
    parts=list(prisms([(0,0),(5,0),(5,2),(2,2),(2,5),(0,5)],-5,5))
    assert len(parts)==4
    assert min(closest([[3,3,0]],p)[0] for p in parts)==pytest.approx(1)


def test_atomic_rewrites_and_custom_grade(fleet):
    g=fleet[4]
    initial=d.seal(asdict(g))
    stock=replace(d.REG['Q460C'],haz_factor=.78)
    chain=[(d.rewrite_asymmetric_arms_and_towers,((11000,12000),(2200,4100)),{}),
           (d.rewrite_portal_header_clearance,(d.Portal(260,85,10,4),),{}),
           (d.rewrite_lateral_bracing_topology,(4,'all'),{}),
           (d.rewrite_rail_equalizer_system,((-6800,0,6800),40,.4),{}),
           (d.rewrite_zone_material_and_joints,('web8','mine',stock,('vertical web',-5000,5000)),{}),
           (d.rewrite_local_stiffening,(),dict(root=(180,80,12)))]
    for fn,args,kw in chain:
        q,diff=fn(g,*args,**kw)
        assert diff['before']==d.seal(asdict(g)) and diff['after']==d.seal(asdict(q)) and diff['changes']
        g=q
    assert initial==d.seal(asdict(fleet[4])) and len(g.zones)==8 and 'mine' not in d.REG
    assert g.registry()['mine'].limit(True)==pytest.approx(stock.allowable_mpa*.78)
    with pytest.raises(ValueError):
        d.grammar(replace(g,joints=()))
    with pytest.raises(ValueError):
        d.rewrite_zone_material_and_joints(g,'web8','mine',stock)


@pytest.mark.parametrize('change',[dict(rails=d.Rails((0,0))),dict(rails=d.Rails((-500,500),0,.4)),
    dict(portal=d.Portal(200,120,10)),dict(portal=d.Portal(200,90,46)),
    dict(rated_capacity_kn=12),dict(rated_capacity_kn=np.inf),dict(arms=(0,11000)),
    dict(access=d.Access(body=(200,1799,500)))])
def test_reject_invalid_physics(change,fleet):
    with pytest.raises(ValueError):
        d.grammar(replace(fleet[4],**change))


def test_subgraph_requires_two_anchors(fleet):
    a=d.Port('a',(0,0,0),(0,-10,0))
    b=d.Port('b',(1200,0,0))
    e=d.Link('new','a','b','mid_truss',(82,62,4))
    reg=fleet[0].registry()
    zones=dict(fleet[0].zones)
    with pytest.raises(ValueError):
        d.Subgraph((a,b),(e,)).compile(reg,zones)
    b=replace(b,anchor_mm=(1200,-10,0))
    assert d.Subgraph((a,b),(e,)).compile(reg,zones)[0]['section']=='RHS 82x62x4'
    with pytest.raises(ValueError):
        d.Subgraph((a,b),(e,e)).compile(reg,zones)


def test_reject_uninsulated(fleet):
    p=[dict(id='a',material='Q355B'),dict(id='b',material='6082-T6')]
    with pytest.raises(ValueError,match='uninsulated'):
        joints(fleet[7],p,[['a','b','Q355B','6082-T6']])


@pytest.mark.parametrize('q',[12,13,14.99])
def test_operating_is_not_rated(fleet,q):
    with pytest.raises(ValueError):
        canonical('bad',16,7,11,3,4,q,q,2,'m')
    g=replace(fleet[4],operating_load_kn=q,rated_capacity_kn=15)
    assert not rated_evidence(g,[dict(live_kn=q,proof=False)])['rated_load_exercised']


def test_adapter_preserves_geometry():
    old,new=references()
    assert old['support_x_mm']==new['support_x_mm']==(-2100,2100)
    assert old['width_mm']-new['width_mm']==pytest.approx(30)
    assert old['bottom_mm']!=new['bottom_mm']


def test_tare_at_same_state():
    g=dict(nodes=np.array([[-4000,0,0],[0,0,0],[4000,0,0],[8000,0,0],[12000,0,0]]),
           info={'work':dict(baseline='tare')},families=['steel'],arms=(4000,4000),rails=(0,8000))
    f=np.zeros((5,6))
    f[0,1]=12
    y=f.copy()
    y[2,1]=10
    y[0,1]=16
    r=dual_norm(g,{(.4,'tare'):f,(.4,'work'):y},.4,'work')
    assert r['total']['arm_ratio']==1 and r['live']['arm_ratio']==.4 and r['live']['bay_ratio']==1


def test_signed_states_and_modal_constraints(frame):
    spec,l,g=frame
    rows=[v for v in g['info'].values() if v['kind']=='LC6R']
    assert {(np.sign(x['wind_n']),np.sign(x['slope_rad'])) for x in rows}==set(product((-1,1),repeat=2))
    for v in rows:
        tare=g['info'][v['baseline']]
        assert (tare['slope_rad'],tare['wind_n'])==(v['slope_rad'],v['wind_n'])
    assert abs(g['cases']['ASYNC+1'][:,2].sum())<1e-6
    assert g['cases']['BRAKE+1'][:,2].sum()>0
    assert g['info']['PATCH']['live_kn']==3.5
    inp=deck(g,spec)
    assert inp.count(b'BUCOPT')==len(states(g)) and b'MODOPT,LANB,36' in inp
    fast=modes(g,spec)
    assert fast['walking']['hz'][0]<fast['braking']['hz'][0]
    assert fast['walking']['min_scaled_pivot']>0
    with pytest.raises(ValueError,match='disconnected'):
        modes(dict(g,nodes=np.vstack((g['nodes'],[99999,0,0]))),spec)


def test_turns_and_portals(frame):
    spec,l,g=frame
    steps=path(l,spec)
    assert all(np.allclose(a['end'],b['start']) for a,b in zip(steps,steps[1:]))
    assert {'ladder','riser','turn X','turn Z','portal','working deck'}<={p['zone'] for p in steps}
    for rail in g['rails']:
        assert any(abs(row['end'][0]-rail)<1e-6 for row in steps)
    dims=portal(d.fabricate(spec)[1]['parts'])
    assert (dims['standing_mm'],dims['width_mm'],dims['guide_mm'],dims['hook_mm'])==(1830,880,14,10)


def test_mac_permuted_signed_modes():
    q=np.eye(12)[::-1]*-1
    m=match(q,np.ones(12),np.ones(12))
    assert list(m['assigned_mode'])==list(range(12,0,-1))
    np.testing.assert_allclose(m['assigned_mac'],1)


def test_truncation_detects_high_mode(frame):
    g=frame[2]
    phi=np.ones((len(g['nodes']),6,36))
    phi[:,:,12]=15
    freq=np.linspace(1,25,36)
    a=frf(g,phi,freq)
    assert all(x['complex_linf']>0.01 for x in a.values())
    with pytest.raises(ValueError):
        frf(g,phi[:,:,:12],freq[:12])


def test_guard_on_imported_structure(fleet):
    guard=d.physics_guard(fleet[7])
    assert guard['beams']>0 and min(guard['min_scaled_pivot'].values())>0


def test_actual_evidence_has_no_forced_success():
    a=d.read(EVIDENCE)
    jobs=a['jobs']
    p1=jobs['M1_35_4M_P1_BASE']
    assert not p1['checks']['strength'] and not p1['checks']['live']
    assert any(not x['checks']['broadband_2pct_study'] for x in jobs.values())
    assert all(x['result']['error_count']==x['result']['warning_count']==0 for x in jobs.values())
    for x in jobs.values():
        w=x['geometry']['sweep']
        assert w['endpoint_checks']==[True,True] and w['portal']['remaining_mm']>0 and not w['hits']
        assert len(w['segments'])>100 and w['occt_distances']>0
    for name in ('M1_G1_ASYM_SLOPED_36M','M1_G2_TRIZONE_3RAIL_41M'):
        assert jobs[name]['contact_pairs']>0


def test_reject_tampered_evidence():
    if EVIDENCE.exists():
        data=d.read(EVIDENCE)
        if data.get('status')=='PASS':
            integrity(data)
            data['pending']=1
        else:
            with pytest.raises(ValueError,match='campaign status'):
                integrity(data)
            data=dict(status='PASS',engineering_release=False,sha256='bad')
    else:
        data=dict(sha256='bad')
    with pytest.raises(ValueError,match='evidence seal'):
        integrity(data)


def test_level3_fleet_has_real_reconstruction_members(fleet):
    jobs=d.level3_fleet()
    assert [x.name for x in jobs]==[
        'M1_L3_FISHBELLY_35_4M','M1_L3_STAY_WIDE_45_2M',
        'M1_L3_ASYM_HYBRID_36M','M1_L3_F06_ZERO_CLASH']
    for spec in jobs:
        cfg=validate_level3(spec)
        assert cfg['interface']['passed'] and spec.interface_lock
        _,cut=d.fabricate(spec)
        rows=level3_part_rows(cut['parts'])
        assert len(rows)>0 and any(p['joint']=='weld' for p in rows)
        assert any(p['kind']=='portal stay' for p in rows)
        assert any(p['kind'] in ('gravity diagonal','vertical web','sway X','bottom X') for p in rows)
        assert cut['level3']['zonal_bracing']>=4


def test_level3_rewrite_operators_and_interface_lock(fleet):
    g=d.level3_fleet()[0]
    q,a=rewrite_framing_and_haunch(g,root_depth_delta_mm=250)
    assert q.framing_mode=='haunched_root' and a['changes']['root_depth_delta_mm']==(g.root_depth_delta_mm,250.0)
    q,a=rewrite_portal_stays(q,'longitudinal_z',(20,14,5))
    assert q.portal_stays=='longitudinal_z' and a['changes']['portal_stays']==('spatial_xz','longitudinal_z')
    q,a=rewrite_zonal_web_topology(q,('warren','k_brace','x_brace'))
    assert q.web_topology==('warren','k_brace','x_brace')
    q,a=rewrite_zonal_bracing(q,('root','mid'),('root','outer'))
    assert q.sway_zones==('root','mid') and q.bottom_zones==('root','outer')
    q,a=rewrite_tower_clash_clearance(q,True)
    assert q.clash_clear_tower and a['changes']['clash_clear_tower']==(False,True)
    with pytest.raises(ValueError,match='boarding interface lock'):
        rewrite_framing_and_haunch(q,arms=(9999,None))
    q2=replace(q,arms=(9999,None),interface_override_reason='obstacle clearance')
    q2=replace(q2,bridge=replace(q2.bridge,obstacles=((0,0,100,100),)))
    assert validate_level3(q2)['interface']['override']


def test_f06_exact_ring_tie_before_after_proof():
    proof=f06_proof(include_native=False)
    assert proof['l3'] is None
    assert proof['before']['clash_count']>0
    assert proof['before']['internal_mm3']>0
    assert proof['after']['clash_count']==0 and proof['after']['internal_mm3']==0
    assert len(proof['source_rows'])==proof['before']['clash_count']


@pytest.mark.parametrize("name,digest,step",[
    ("M1_L3_F06_ZERO_CLASH","dcdd30b0717ffb11835703d4a1ec59fb39feeee8a1561a9e8f6d7e90dcb00927",
     "6baaefe0ad7bf6f4ba5f3b17ae9cc6595b6f8dab127317bc411eb9382ea57cc5"),
    ("M1_35_4M_P5_SWAY_OPT","712cc814dd407cfe32594bed7b0deb34dc27fb606d364f373bb5f95b4be7ad41",
     "df99c805f29e9ba9f661a8686a69be48fd0f23a4ee4ff3f3b9fb471b56e6996d")])
def test_archived_step_is_independent_of_current_geometry(fleet,name,digest,step):
    spec=next(s for s in fleet+d.level3_fleet() if s.name==name)
    archive=d.archived_cad(spec,digest)
    assert archive["historical"] and archive["step_sha256"]==step
    assert archive["internal_mm3"]==archive["bridge_mm3"]==0.
    assert archive["parts_sha256"]!=d.seal(d.fabricate(spec)[1])


def test_broadband_frf_and_stiffness_floor(frame):
    spec,l,g=frame
    phi=np.zeros((len(g['nodes']),6,36))
    ramp=np.linspace(0,1,len(g['nodes']))
    phi[:,1,:]=ramp[:,None]
    phi[:,2,:]=(0.5*ramp+0.1)[:,None]
    hz=np.linspace(1.1,8.0,36)
    out=frf_broadband(g,phi,hz)
    assert out['band_hz']==[1.35,3.30]
    assert set(out)-{'band_hz','damping_pct','broadband_pass','governing'} >= {k+str(x) for k in 'YZ' for x in (1,2,3)}
    floor=walking_stiffness_floor({'walking':{'hz':hz}},out)
    assert floor['frequency_shift_softening_cheat'] is False
    assert floor['f1_walk_hz']==pytest.approx(1.1) and floor['floor_pass']


def test_mse_breakdown_and_blas_tolerant_replay(frame):
    from IntelligentDesignEngine.deep_span.m1_physics.dual_boundary import mse_breakdown
    from IntelligentDesignEngine.deep_span.m1_physics.run_m1_physics_verify import _numerically_equal
    spec,l,g=frame
    phi=np.zeros((len(g['nodes']),6,2)); ramp=g['nodes'][:,0]
    phi[:,0,0]=ramp; phi[:,1,1]=ramp
    mse=mse_breakdown(g,phi)
    assert len(mse['modes'])==2 and all(abs(sum(x['strain_energy_pct'].values())-100)<1e-8 for x in mse['modes'])
    left={'a':np.array([1.0,2.0]),'side':'left','shape':[2,3]}
    right={'a':np.array([1.0+1e-12,2.0]),'side':'left','shape':[2,3]}
    assert _numerically_equal(left,right)
    assert not _numerically_equal(left,{'a':np.array([1.0,2.1]),'side':'left','shape':[2,3]})


def test_modal_fallback_density_is_tonnes_per_cubic_mm(frame):
    from IntelligentDesignEngine.deep_span.m1_physics.dual_boundary import mse_breakdown,beam_section
    g=frame[2]
    e=dict(g["beams"][0])
    e.pop("rho_t_mm3",None)
    scale=e.get("mass_scale",1.)
    one=dict(nodes=g["nodes"],masses=np.zeros(len(g["nodes"])),beams=[e])
    q=np.zeros((len(g["nodes"]),6))
    q[e["j"]-1,0]=1.
    length=np.linalg.norm(g["nodes"][e["i"]-1]-g["nodes"][e["j"]-1])
    mass=mse_breakdown(one,q)["modes"][0]["modal_mass_tonnes"]
    assert mass==pytest.approx(length*beam_section(e["section"])[0]*scale*7.85e-9)


@pytest.mark.parametrize("width,offset,lengths",[(200,0,{25.}),(220,10,{25.,30.}),(300,0,{30.})])
def test_open_truck_bearing_seat_and_flange_clearance(width,offset,lengths):
    from IntelligentDesignEngine.deep_span.elevation_v1 import headroom_reconfig as h
    shop=h.Shop()
    h._compact_bogie(shop,0.,d.Portal(width,90,12,offset))
    blocks=[p for p in shop.parts if p["kind"]=="bearing block"]
    assert len(blocks)==8 and {p["shape"][2][0] for p in blocks}==lengths
    for part in blocks:
        _,(x,_,z),(dx,_,dz)=part["shape"]
        assert min(abs(x),abs(x+dx))-47.>=8.
        assert max(abs(x-offset),abs(x+dx-offset))+20.<=width/2
        assert part["bores"]==[(x-1.,-144.,z+dz/2,dx+2.,16.)]
    with pytest.raises(ValueError,match="insufficient header seat"):
        h._compact_bogie(h.Shop(),0.,d.Portal(200,90,12,1))


def test_shielding_interpolation_and_outside_table():
    from IntelligentDesignEngine.deep_span.m1_physics.wind import shielding
    assert shielding(.2,1.)==pytest.approx(.75)
    assert shielding(.25,1.5)==pytest.approx((.75+.59+.8+.63)/4)
    assert shielding(.7,6.)==1.
    assert shielding(.02,1.)==1.
    with pytest.raises(ValueError):
        shielding(0.,1.)


@pytest.mark.parametrize("zone",("end_tower","outer_truss"))
def test_mixed_end_tower_seat_shares_fea_axis(zone):
    from IntelligentDesignEngine.deep_span.m2_core.mechanics import prepare
    from IntelligentDesignEngine.deep_span.m1_physics import ssot_audit
    spec,_=d.rewrite_zone_material_and_joints(d.level3_fleet()[0],zone,"6082-T6")
    layout,shop,parts,g,_=prepare(spec)
    assert layout["tower_pad_mm"]==8. and g["geometry_revision"]=="R1"
    assert sum(p["kind"]=="tower isolation" for p in parts)==8
    assert ssot_audit.audit_fea_mapping(spec,g,parts)["connected_components"]==1
    for side in layout["sides"].values():
        sign=side["sign"]
        ends=[p for p in parts if p["kind"]=="outer chord" and side["base_x"] in p["module_mm"]]
        assert len(ends)==4
        for p in ends:
            node=p["fea_axis"][int(sign>0)]
            assert node[0]==pytest.approx(side["base_x"]+sign*68.)
            i,=np.flatnonzero(np.linalg.norm(g["nodes"]-node,axis=1)<1.e-6)+1
            assert any(e["kind"] in ("tower post","sill end shoe") and i in (e["i"],e["j"])
                       for e in g["beams"])


def test_isolated_fusion_audit_is_explicit_and_honest():
    data=d.read(EVIDENCE)['t1']['fusion_audit']
    assert len(data)==4
    for row in data.values():
        assert row['engineering_release'] is False
        assert 'diagnosis' in row and 'solid_attribution' in row['diagnosis']
        assert row['welded_primary_solids']==1
        assert row['welded_primary_internal_mm3']==0
        assert row['welded_primary_relative_volume_error']<=1e-6


@pytest.mark.parametrize("mode,count,z_count",[
    ("none",0,0),("transverse_x",4,0),("longitudinal_z",0,2),("spatial_xz",4,2)])
def test_symmetric_portal_operator_and_finite_seats(mode,count,z_count):
    from IntelligentDesignEngine.deep_span.m1_physics import ssot_audit as sa
    base=d.level3_fleet()[0]
    spec=replace(base,portal_stays=mode)
    layout,shop=d.fabricate(spec)
    stays=[p for p in shop["parts"] if p["kind"]=="portal stay"]
    n=len(layout["rails"])
    audit=sa.audit_stays(spec,layout,stays)
    assert audit["a_frames"]==n*count//2
    assert audit["transverse_x"]==n*count and audit["longitudinal_z"]==n*z_count
    for rail in layout["rails"]:
        pair=[p for p in stays if p["fea_axis"][1][0]==rail and
              p["portal_stay_mode"]=="transverse_x"]
        if not count:
            assert not pair
            continue
        assert sorted(p["fea_axis"][0][2] for p in pair)==[-650.,-650.,650.,650.]
        arms=np.array([p["fea_axis"][0][0]-rail for p in pair])
        assert min(abs(arms))>300 and max(abs(arms))<=620.000001
        np.testing.assert_allclose(abs(arms),abs(arms[0]),rtol=0,atol=1.e-7)
        with pytest.raises(ValueError,match="missing portal stay"):
            sa.audit_stays(spec,layout,[p for p in stays if p is not pair[0]])
    if mode=="transverse_x":
        assert sa.audit_end_contacts(shop["parts"])["max_end_gap_mm"]<=.5
        assert sa.audit_clash_fast(shop["parts"])["zero_clash"]


def test_spatial_rewrite_acts_only_on_requested_zones():
    base=replace(d.level3_fleet()[0],portal_stays="none",sway_section=())
    spec,audit=d.rewrite_anti_sway_z(base,("mid","outer"),stay_section=(100,80,5))
    assert spec.sway_zones==("mid","outer") and spec.sway_section==(80,60,5)
    assert spec.portal_stays=="spatial_xz" and spec.stay_section==(100,80,5)
    assert audit["changes"]["portal_stays"]==("none","spatial_xz")
    assert base.bridge==spec.bridge and base.rails==spec.rails and base.arms==spec.arms
    assert base.portal_stays=="none" and not base.sway_section
    for change in (dict(section=(70,60,30)),dict(section=(70,90,5)),dict(zones=("xyz",))):
        with pytest.raises(ValueError):
            d.rewrite_anti_sway_z(base,**change)


@pytest.mark.parametrize("width",[950.,1500.])
def test_optional_inward_flaps_and_real_link_chains(width):
    from collections import Counter
    from IntelligentDesignEngine.deep_span.m1_physics import ssot_audit as sa
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_physics import profile
    base=profile("fish")[0]
    assert base.tower_width_mm==1500. and base.boarding_flap is False
    spec=replace(base,tower_width_mm=width,boarding_flap=True)
    layout,shop=d.fabricate(spec)
    rows=shop["parts"]
    counts=Counter(p["kind"] for p in rows)
    assert counts["boarding flap"]==counts["flap hinge pin"]==2
    assert counts["fixed hinge knuckle"]==8 and counts["flap hinge knuckle"]==6
    assert counts["post chain lug"]==counts["flap chain lug"]==4
    chains=[p for p in rows if p["kind"]=="boarding chain"]
    assert Counter(p["link_index"] for p in chains)=={j:4 for j in range(21)}
    for side in layout["sides"].values():
        assert side["width"]==width and side["boarding_flap"]
        sign=side["sign"]
        flap,=[p for p in rows if p["kind"]=="boarding flap" and sign*sa._center(p)[0]>0]
        lo,hi=sa.clash_guard._aabb_bounds(flap)
        assert min(sign*(x-side["edge"]) for x in (lo[0],hi[0]))>=80.-1.e-7
        assert max(sign*(x-side["base_x"]) for x in (lo[0],hi[0]))<0.
        assert hi[1]==pytest.approx(side["platform"])
    assert sa.audit_end_contacts(rows)["max_end_gap_mm"]<=.5
    clash=sa.audit_clash_fast(rows)
    assert clash["internal_mm3"]==clash["bridge_mm3"]==0 and clash["zero_clash"]
    assert sa.audit_access(spec,layout,rows)["segments"]>100
    for bad in (dict(tower_width_mm=949.),dict(tower_width_mm=1501.),dict(boarding_flap="yes")):
        with pytest.raises(ValueError,match="tower options"):
            validate_level3(replace(spec,**bad))
