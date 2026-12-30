"""Research gates. The four binary batches and SSE records must already exist."""
import pytest
from IntelligentDesignEngine.deep_span.elevation_v1.run_elevation_v1_verify import (
    consistency, NORM, REG, joint_kit, MaterialRegistry, ZoneMaterialMap, resolve_joint_rule,
    deck_plate_gate, diagnose, clearance, JOBS, DOC, read, EVIDENCE, frf, study,
    graph, base, BRIDGES, ZMAP, adjoint, solve, replace, offline, ll, np,
    table, tables, RUN, sha, seal, vehicle, deck, prepare, ac, audit)
from IntelligentDesignEngine.deep_span.elevation_v1.settlement_study import unilateral

@pytest.mark.parametrize('row',consistency(),ids=lambda r:r['material']+r['measure'])
def test_four_paths(row):
    expected=row['expected']
    assert row['ratios']==[expected]*5
    if row['material'].startswith('Q') and row['measure']=='arm_ratio':
        assert expected==1.20

def test_mixed_and_wind():
    g=dict(nodes=np.array([[-5000,0,0],[0,0,0],[5000,0,0],[10000,0,0]]),
           families=['aluminum','steel'],rails=[0,5000],arms=[5000,5000])
    a=np.array([15.,0,0,0])
    r=NORM.measure(g,{'0/LC1':a,'0/LC2R-':2*a,'0/LC5+':3*a,'0/LC5_live':a})
    assert r['0/LC2R-']['live']['arm_ratio']==1.2
    assert r['0/LC2R-']['total']['arm_ratio']==1.5
    assert 'live' not in r['0/LC5+']
    assert r['0/LC5_live']['live']['arm_ratio']==1.2

def test_portal():
    assert diagnose()['gap_mm']==45 and not diagnose()['passed']
    assert diagnose(380)['passed'] and not diagnose(381)['passed']
    assert not diagnose(380,2201)['passed']


def test_v4_elevation_shop_checks_actual_mounts_and_bores():
    from copy import deepcopy
    from IntelligentDesignEngine.deep_span.elevation_v1.headroom_reconfig import build_parts
    from IntelligentDesignEngine.deep_span.mfg.safety_modules import safety_preflight
    from IntelligentDesignEngine.deep_span.mfg.norm_gates import audit_geometry
    layout,m=build_parts(BRIDGES[1],*vehicle(1))
    rows=m["parts"]
    n=len(layout["rails"])
    result=safety_preflight(rows,layout)
    assert result==m["safety_preflight"]
    assert result["parts_checked"]==result["seated_interfaces"]==48*n
    assert result["hook_clearance_mm"]==10.
    assert result["minimum_free_mm"]>0
    assert all(min(c.values())>0 for c in result["clearance_mm"].values())
    assert {key:row["rail"] for key,row in result["clearance_mm"].items()}=={
        "anti_derail_hooks":10.,"wind_lock_clamps":4.,"drive_motor_mounts":95.,
        "end_buffers_and_limits":10.}
    assert audit_geometry(layout,rows)["min_guard_height_mm"]>=1200
    assert clearance(rows)["normative_status"]=="PASS"
    def alter(kind):
        modified=list(rows)
        i=next(i for i,p in enumerate(rows) if p["kind"]==kind)
        modified[i]=deepcopy(rows[i])
        return modified,modified[i]
    with pytest.raises(ValueError,match="incomplete safety"):
        safety_preflight([p for p in rows if p["kind"]!="anti_derail_hook"],layout)
    bad,part=alter("wind_lock_clamp")
    part["longitudinal_bores"]=[]
    with pytest.raises(ValueError,match="misaligned lock"):
        safety_preflight(bad,layout)
    bad,part=alter("rail_end_rubber_buffer")
    part["mate_parent_id"]=next(p["id"] for p in rows if p["kind"]=="truck cheek")
    with pytest.raises(ValueError,match="invalid safety parent"):
        safety_preflight(bad,layout)
    bad,part=alter("drive_motor_envelope")
    part["shape"][1]=[(x,y-1,z) for x,y,z in part["shape"][1]]
    with pytest.raises(ValueError,match="interference"):
        safety_preflight(bad,layout)
    bad,part=alter("anti_derail_hook")
    part["rail_x_mm"]+=1000
    with pytest.raises(ValueError,match="incomplete safety"):
        safety_preflight(bad,layout)


def test_material_and_joint():
    reg=MaterialRegistry()
    zones=reg.parse_brief('material A77: family=aluminum E_mpa=71200 nu=.32 rho_t_mm3=2.75e-9 fy_mpa=210 allowable_mpa=150 price_rmb_per_kg=36 haz_factor=.6; end_tower uses A77')
    assert zones.end_tower=='A77'
    kit=joint_kit('Q355B','A77',1000,(80,100),reg)
    assert kit['cut_mm']==996 and kit['items'][1]['plate_mm']==[8,80,100]
    assert 'M12' in kit['items'][2]['item']
    assert resolve_joint_rule('A77','A77',reg)['allowable_mpa']==90
    with pytest.raises(ValueError,match='Q355B'):ZoneMaterialMap(portal='G10').validate()
    assert 'filler' in resolve_joint_rule('Q460C','Q355B')['shop_callout']
    for name,m in reg.items():
        if m.family!='steel':continue
        for alloy in ('5052-H32','6061-T6','6082-T6','A77'):
            r=resolve_joint_rule(name,alloy,reg)
            assert not r['weld'] and (r['pad_mm'],r['adapter_mm'],r['trim_steel_mm'])==(4,8,4)

@pytest.mark.parametrize('name',['6061-T6','5052-H32','6082-T6'])
def test_plate(name):
    assert not any(deck_plate_gate(name,t)['passed'] for t in [4,5])
    assert deck_plate_gate(name,6)['passed'] and deck_plate_gate('Q355B',4)['passed']

@pytest.mark.parametrize('i',range(4))
def test_native_ledger(i):
    x=read(EVIDENCE)['vehicles'][i]
    report=x['report']
    assert report['error_count']==report['warning_count']==0
    assert x['metrics']['passed'] and x['contacts']==1 and x['occt']['internal_mm3']==x['occt']['bridge_mm3']==0
    assert x['clearance']['hook_mm']>=6 and x['clearance']['guide_mm']>=12
    assert (x['clearance']['tread'],x['clearance']['clear'])==(2180,1800)
    assert len(report['cases'])==(46 if i==3 else 16)
    assert all(row[-1]<=1 and row[-1]==pytest.approx(row[3]/row[4]) for row in report['beam_checks'])
    assert x['archive']['pending']==0 and all(r['readback'] for r in x['archive']['files'])
    if i in (1,2):
        cut=read(DOC/(JOBS[i]+'.json'))
        assert sum(p['kind']=='tower isolation' for p in cut['items'])==8
        assert sum(p['kind']=='tower adapter' for p in cut['items'])==8
        assert len(cut['purchased_joint_sets'])==8
        if i==2:
            assert {p['material'] for p in cut['items'] if p['kind']=='vertical web'}=={'Q355B','Q460C'}
        assert {'G10','Q355B'}<=set(cut['material_data'])
        assert len({row[2] for row in report['beam_checks']})>=3
    for c in report['cases']:
        if 'live' not in c['case']:assert min(c['rail_kn'])>=6

def test_contact():
    C=np.array([[1.,-1.],[-1.,1.]])*1e4
    r=unilateral(C,np.array([1000.,1000.]),np.array([-1.,1.]),np.inf)
    assert np.allclose(r,[0,2])
    rows=read(EVIDENCE)['settlement']
    assert len(rows)==55
    assert {x['k_kn_mm'] for x in rows if x['offset_mm']==1 and x['passed']}=={20,40}

def test_sensitivity():
    g=graph(BRIDGES[0],base(0),ZMAP[0])
    a=solve(g)
    q=graph(BRIDGES[0],replace(base(0),root_chord=(100,80,5)),ZMAP[0])
    d=adjoint(g,a,q)
    assert d['stress_mpa']<0 and d['live_arm']<0 and len(d['modes_hz'])==12
    assert d['plate_sag_per_mm']<0 and np.isfinite(d['frf_Z'])
    assert frf(g,a['modes'],a['freq'],.01)[0][0]>frf(g,a['modes'],a['freq'],.03)[0][0]
    ranked=read(EVIDENCE)['initial']['history'][1]['result']
    assert ranked[0]['S_i']>0 and any(r['worse'] for r in ranked)

def test_experiment():
    d=read(EVIDENCE)
    assert len(d['factorial'])==64 and len(d['interactions'])==168
    assert len(d['runs'])==48 and d['pooled']['n']==576 and abs(d['pooled']['rho'])<.95
    assert all(r['n']==144 and r['runs']==12 for r in d['statistics'].values())
    assert d['comparison'][2]['mass_kg']<d['comparison'][1]['mass_kg']
    assert d['agent']['result']['passed'] and d['agent']['finish']['tool']=='finish'

def test_offline_no_credentials(monkeypatch):
    def deny(*args,**kwargs):raise AssertionError('network or credential access')
    monkeypatch.setattr(ll,'resolve_credential',deny)
    monkeypatch.setattr(ll,'transmit',deny)
    with pytest.raises(ValueError,match="artifact signature"):
        offline(full=True)
    replay=offline(full=True,historical=True)
    assert replay['status']=='PASS' and replay['historical'] and replay['native']==4
    assert not replay["binding"]["matches_current_sources"]
