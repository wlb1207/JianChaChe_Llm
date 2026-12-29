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
    spec=fleet[4]
    _,l,items=d.cad(spec)
    return spec,l,model(spec,l,items)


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
    assert (dims['standing_mm'],dims['width_mm'],dims['guide_mm'],dims['hook_mm'])==(1830,880,14,6)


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
    assert q.framing_mode=='haunched_root' and a['changes']['root_depth_delta_mm']==(350,250.0)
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
    proof=f06_proof()
    assert proof['before']['clash_count']>0
    assert proof['before']['internal_mm3']>0
    assert proof['after']['clash_count']==0 and proof['after']['internal_mm3']==0
    assert len(proof['source_rows'])==proof['before']['clash_count']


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
    spec,audit=d.rewrite_anti_sway_z(base,("mid","outer"),stay_section=(100,70,8))
    assert spec.sway_zones==("mid","outer") and spec.sway_section==(70,60,6)
    assert spec.portal_stays=="spatial_xz" and spec.stay_section==(100,70,8)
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
