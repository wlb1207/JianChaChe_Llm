"""R1 offline regressions on real fabrication rows. No native CAD or solver launch."""
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
import json
import math

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.elevation_v1 import mechanistic_diagnosis as md
from IntelligentDesignEngine.deep_span.l4_physics.custom_envelope import stock_custom_profile
from IntelligentDesignEngine.deep_span.m1_physics import (
    clash_guard, dual_boundary, graph_dsl as dsl, ssot_audit as audit,
)
from IntelligentDesignEngine.deep_span.m1_physics.reconstruct import analysis_takeoff
from IntelligentDesignEngine.deep_span.m2_core import mechanics
from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import vehicle_inputs
from IntelligentDesignEngine.deep_span.mfg.mfg_assembly import Shop, prism_caps


@pytest.fixture(scope="module")
def profiles():
    return vehicle_inputs()


@pytest.fixture(scope="module", params=range(4), ids=("short","wide","fish","custom"))
def built(request,profiles):
    spec,env,_ = profiles[request.param]
    with stock_custom_profile(env) if env is not None else nullcontext():
        data = mechanics.prepare(spec)
    return spec,data


def test_full_vehicle_ssot(built):
    spec,data = built
    result = audit.audit_vehicle(spec,data)
    assert result["engineering_release"] is False
    assert result["unique_parts"] < result["total_parts"] == len(data[2])
    assert result["ends"]["max_end_gap_mm"] <= .5
    assert result["ends"]["checked_parts"] == len(data[2])
    assert result["ends"]["contact_coverage_pct"] == 100.
    assert result["access"]["segments"] > 100
    assert result["truck"]["open_top"] and result["truck"]["hanger_swept_clearance_mm"]==24.
    assert result["truck"]["wheels"]==8*len(spec.rails.positions)
    assert result["truck"]["wheel_strip_gap_mm"]==0. and result["truck"]["flange_gap_per_side_mm"]==2.
    assert result["finish"]["handrail_starts_mm"]==[100.]*4
    assert result["finish"]["shank_tip_to_seat_mm"]>=50.
    assert result["finish"]["rear_toe_offsets_mm"]==[0.]*4
    assert result["clash"]["clash_count"] == 0
    assert result["clash"]["bridge_mm3"] == result["clash"]["internal_mm3"] == 0
    issues = result["artifacts"]
    posts = sum(p["kind"]=="vertical web" for p in data[2])
    assert issues["waist_brackets"]==issues["landing_brackets"]==0
    assert issues["waist_clear_width_mm"]==1160.
    assert issues["landing_toe_returns"]==4
    assert result["ends"]["waist_post_seats"]==2*posts
    assert result["ends"]["rib_seats"]==2*sum(p["kind"]=="flange rib" for p in data[2])
    assert result["ends"]["diaphragm_seats"]==4*result["flanges"]["tower_backing_count"]==64
    assert result["flanges"]["minimum_rib_to_wrench_gap_mm"]>=50.
    assert issues["min_vertical_web_spacing_mm"] >= 350
    assert issues["min_post_spacing_mm"] >= 350 and issues["min_brace_mm"] >= 350
    for key in ("floating_gusset_count","brace_anchor_count","extra_landing_microbox_count",
                "empty_subfloor_tower_cage_mm","x_brace_z_protrusion_mm","junk_mass_kg"):
        assert issues[key] == 0
    frame = result["mapping"]
    assert frame["connected_components"] == 1
    assert frame["max_truss_cerig_mm"] == frame["rhs_to_rect_count"] == frame["illegal_cerig_count"] == 0
    assert max(frame["mass_error_kg"],frame["inertia_error_kg"]) < 1.e-3
    for key in ("frequencies_hz","braking_hz"):
        assert np.isfinite(frame[key]).all() and min(frame[key])>0
    assert result["flanges"]["m20"] == 2*result["flanges"]["flanges"]
    assert result["transport"]["max_segment_mm"]<=12500.
    assert all(len(row["removable_shanks"])==16 for row in result["transport"]["splits"])
    assert frame["max_cerig_mm"]==20.
    assert frame["rigid_reasons"]=={"paired tower web":frame["rigid_count"]}


def test_direct_ramp_and_closed_flange_inventory(built):
    spec,(layout,shop,stock,g,_) = built
    assert len(layout["paths"]) == 3 and max(np.diff(layout["cuts"])) <= 12500.
    for side in layout["sides"].values():
        end = side["base_x"]
        flight, = [p for p in layout["paths"] if p[4] and p[2]==end]
        assert flight[4][-1][1] == end and flight[4][-1][2] == pytest.approx(side["base_y"])
        assert side["stair_headroom_reserve_mm"]>=0.
        ramp = [p for p in stock if p["kind"]=="outer chord" and end in p["module_mm"]]
        assert len(ramp)==4 and all(abs(p["shape"][2][1])>0 for p in ramp)
    hardware = [p for p in stock if p["kind"]=="bolted splice flange"]
    assert all(p["thickness_mm"]==(20. if p["tower_interface"] else p["shape"][2][0])
               and len(p["bores"])==4 for p in hardware)
    assert len(hardware)==8*(len(list(dsl.h.modules(layout)))+1)
    assert all(p["kind"] not in audit.OBSOLETE for p in stock)
    assert all(p["length_mm"]<=12500. for p in stock)
    assert all(p["shape"][2][-1]==8 for p in stock if p["kind"]=="header rib")
    assert sum(p["kind"]=="header rib" for p in stock)==6*len(layout["rails"])
    assert len(g["supports"])==2*len(layout["rails"])
    assert shop["geometry_revision"]=="R1"
    if spec.bridge.obstacles:
        profile = np.asarray(layout["contours"][0])
        assert len(profile)>=8 and len(spec.bridge.obstacles)==2
        shift = layout["obstacle_translation_mm"]
        assert len(layout["contours"])==3 and len(shift)==2
        expected = np.asarray(spec.bridge.obstacles)+shift
        np.testing.assert_allclose(layout["contours"][1:],expected,rtol=0,atol=1.e-7)
        from IntelligentDesignEngine.deep_span.mfg.auto_envelope import reference_contours
        from IntelligentDesignEngine.deep_span.m4_cad_sw.proof import rectangle_intersection_area
        concrete,*inserts = reference_contours(layout)
        def area(poly):
            x,y=np.array(poly).T
            return .5*abs(x@np.roll(y,1)-y@np.roll(x,1))
        assert len(inserts)==2 and all(area(r)==350000. for r in inserts)
        np.testing.assert_array_equal(concrete,profile)
        assert area(concrete)==pytest.approx(area(profile))
        assert sum(p["kind"]=="suspended duct" for p in shop["parts"])==2
        assert sum(p["kind"]=="duct hanger" for p in shop["parts"])==8
        margins=audit.audit_access(spec,layout,shop["parts"])["duct_over_body_mm"]
        assert len(margins)==2 and min(margins)>0.
        assert all(rectangle_intersection_area(concrete,r)==0. for r in inserts)
        assert rectangle_intersection_area(*inserts)==0.


def test_centerline_not_stock_extension_mass(built):
    spec,(_,_,stock,g,_) = built
    edges = {e["part"]:e for e in g["beams"]}
    n = 0
    for p in stock:
        if p["kind"] not in audit.PRIMARY:
            continue
        edge = edges[p["id"]]
        assert edge["kind"]==p["kind"]
        h,w,t = map(float,p["section"].split()[1].split("x"))
        assert edge["section"]==["HREC",h,w,t,t,t,t]
        assert p["volume_mm3"]==pytest.approx((h*w-(h-2*t)*(w-2*t))*p["length_mm"],rel=1e-9)
        if p["kind"] in ("vertical web","gravity diagonal","lower tie","portal stay"):
            assert 0<edge["mass_scale"]<1
            n += 1
    assert n>0
    assert all(q["reason"]=="paired tower web" and q["offset_mm"]==20. for q in g["rigid_evidence"])
    # A uniform translation in any axis must recover the exact assembled mass.
    frame = dsl.h.bind(md.frame,REG=spec.registry())
    _,M,*_,dofs = frame(g)
    for a in range(3):
        vector=np.zeros(M.shape[0])
        vector[dofs[:,a]]=1.
        assert 1000*(vector@M@vector)==pytest.approx(g["kg"],abs=1.e-3)


def test_miter_envelopes_for_all_wind_and_proof_states(built):
    _,(_,_,stock,g,_) = built
    # Reconstruct the elevation intervals directly from the two finite caps.
    spans=[]
    for p in stock:
        if "end_planes" in p:
            points=np.vstack(prism_caps(p))
            lo,hi=points.min(0),points.max(0)
        else:
            lo,hi=md.bounds(p)
        spans.append(dict(cut_geometry=["block",lo,hi-lo]))
    area,cp=md.projection(spans)
    assert any(info["proof"] for info in g["info"].values())
    assert g["silhouette"]==pytest.approx((area,cp),abs=1.e-7)
    from IntelligentDesignEngine.deep_span.m1_physics.loads_extended import PHI4,G
    assert PHI4==pytest.approx(1.1116)
    # The M2 entry point also appends all 105% cases. Generate a complete
    # zero-pressure companion rather than subtracting the base load book.
    spec,data=built
    _,calm=mechanics.perturbed(spec,data,0.,1.,g["settlement"])
    calm_cases=calm["cases"]
    assert list(calm_cases)==list(g["cases"])
    assert all(row["wind_n"]==0. for row in calm["info"].values())
    assert all(g["info"][k]["proof"]==calm["info"][k]["proof"] for k in calm_cases)
    for key,info in g["info"].items():
        assert info["impact"]==(1. if info["kind"]=="LC5" else PHI4)
        if info["baseline"]:
            tare=g["info"][info["baseline"]]
            assert tare["wind_n"]==info["wind_n"] and tare["impact"]==info["impact"]
        loads=g["cases"][key]
        assert loads[:,1].sum()==pytest.approx(
            -info["impact"]*(g["kg"]*G+1000.*info["live_kn"])*np.cos(info["slope_rad"]),abs=1.e-6)
        if not info["wind_n"]:
            continue
        screen=g["wind_screens"][str(int(np.sign(info["wind_n"])))]
        assert info["wind_nodes"]==len(screen["nodes"])>20
        assert screen["max_node_fraction"]<.1
        assert all(screen["zone_fractions"][z]>0 for z in ("left tower","span","right tower"))
        assert sum(screen["zone_fractions"].values())==pytest.approx(1.)
        assert info["wind_n"]==pytest.approx(info["wind_pa"]*1.7*sum(
            p["gross_m2"]*p["solidity"]*p["factor"] for p in screen["planes"]))
        assert all(0<p["factor"]<=1. for p in screen["planes"])
        # Remove the separate guide couple to recover the actual incident wind.
        F=loads-calm_cases[key]
        seated=np.array(g["supports"])-1
        F[seated,5]-=(-206-g["nodes"][seated,1])*info["wind_n"]/len(seated)
        assert np.count_nonzero(abs(F[:,0])>1.e-8)==info["wind_nodes"]
        np.testing.assert_allclose(F[:,:3].sum(0),[info["wind_n"],0,0],atol=1.e-6)
        np.testing.assert_allclose((F[:,3:]+np.cross(g["nodes"],F[:,:3])).sum(0),
            [0,info["wind_n"]*info["cp_z"],-info["wind_n"]*info["cp_y"]],atol=1.e-5)


def test_split_x_and_true_miters(built):
    spec,(_,_,stock,g,_) = built
    by_id={p["id"]:p for p in stock}
    through=Counter(p["through_id"] for p in stock if p["kind"]=="crossing splice plate")
    halves=Counter(p["splice_id"] for p in stock if p.get("crossing")=="split")
    for p in stock:
        if p["kind"] in (audit.PRIMARY | {"waist rail","edge stringer","deck stringer"}):
            assert len(p["end_planes"])==2
            for loop in (p["shape"][1],*p["shape"][3]):
                for face,(point,n) in zip(prism_caps(p,loop),p["end_planes"]):
                    assert np.max(abs((face-point)@n))<1.e-7
        if p.get("crossing")=="through":
            assert through[p["id"]]==2
        if p["kind"]=="crossing splice plate":
            assert halves[p["id"]]==1 and by_id[p["through_id"]]["crossing"]=="through"
            assert p["length_mm"]==pytest.approx(10.)
        if p["kind"]=="gravity diagonal":
            assert np.max(abs(abs(np.vstack(prism_caps(p))[:,2])-650))<=40.000001
    if "x_brace" in spec.web_topology:
        assert through
    if spec.framing_mode!="uniform":
        assert any(abs(np.dot(p["end_planes"][0][1],p["end_planes"][1][1]))<.999999
                   for p in stock if p["kind"]=="vertical web")
    if spec.portal_stays!="none":
        stays=[p for p in stock if p["kind"]=="portal stay"]
        assert {p["portal_stay_mode"] for p in stays}=={"transverse_x","longitudinal_z"}
        assert all(abs(np.dot(p["end_planes"][0][1],p["end_planes"][1][1]))<1.e-6 for p in stays)


def test_insulation_and_joist_span(built):
    spec,(_,_,stock,_,_) = built
    hybrid=spec.registry()[dict(spec.zones)["deck_walkway"]].family=="aluminum"
    joists=[p for p in stock if p["kind"]=="floor joist"]
    assert len(joists)*2==sum(p["kind"]=="vertical web" for p in stock)
    for row in joists:
        assert row["length_mm"]==(1196. if hybrid else 1220.)
        if hybrid:
            x=audit._center(row)[0]
            ends=[p for p in stock if p["kind"] in ("joist isolation","alloy adapter")
                  and np.isclose(audit._center(p)[0],x,rtol=0,atol=1.e-6)
                  and abs(audit._center(p)[2])>590]
            assert sorted(p["shape"][2][2] for p in ends)==[4,4,8,8]
            assert all(p["material"]=="G10" for p in ends if p["kind"]=="joist isolation")


def test_wide_band_is_evaluated_without_forcing_success(built):
    spec,data = built
    metrics = audit.physics_snapshot(spec,data)
    assert metrics["signed_states"]==len(mechanics.states(data[3]))
    assert metrics["lambda_cr"]>0 and np.isfinite(metrics["lambda_cr"])
    assert metrics["kg_method"] and metrics["kg_state"]
    assert metrics["engineering_release"] is False
    assert len(metrics["frequencies_hz"])==3
    assert metrics["mass_kg"]==pytest.approx(sum(p["total_mass_kg"] for p in data[2]),abs=.001)
    assert metrics["max_live_mm"]>=metrics["arm_mm"]-1.e-6
    assert metrics["stress_mpa"]>0
    gate=metrics["broadband"]
    assert gate["limit"]==6. and gate["damping_pct"]==2.
    assert gate["band_hz"]==[1.35,3.30]
    peak=max(gate["Z"],gate["Y"])
    assert math.isfinite(peak) and peak>0
    assert gate["passed"]==(peak<=6.)
    assert bool({"FRF_Z","FRF_Y"} & set(metrics["failures"]))==(peak>6.)
    assert ("seat" in metrics["failures"])==(metrics["seat_kn"]<=0.)
    assert ("rail" in metrics["failures"])==(metrics["rail_kn"]<6.)
    json.dumps(metrics,allow_nan=False)


def _coupon():
    shop=Shop()
    p=shop.sweep(2,"bottom X",[0,0,0],[500,0,0],[0,60,0],[0,0,40],
                 "RHS",4,end_planes=(([0,0,0],[-1,1,0]),([500,0,0],[1,.5,0])))
    p.update(rho_t_mm3=7.85e-9,mat=1)
    return p


def test_two_nonparallel_halfspaces_volume_centroid_and_inside_void():
    p=_coupon()
    first,last=prism_caps(p)
    np.testing.assert_allclose(first[:,0],first[:,1])
    np.testing.assert_allclose(last[:,0],500-last[:,1]/2)
    v,n=clash_guard._convex_data(p)
    assert all(clash_guard._inside(x,n) for x in v)
    area=60*40-52*32
    I=(40*60**3-32*52**3)/12
    volume,center=md.solid_properties(p)
    assert volume==pytest.approx(500*area)
    assert center[1]==pytest.approx(-1.5*I/volume)
    assert center[0]==pytest.approx(250-.375*I/volume)
    # The first probe is inside an overhanging miter; the second is in
    # the missing part of the square blank. The third is inside the void.
    for start,expected in [((-24,-29,0),1),((5,27,0),0),((80,2,0),0)]:
        probe=Shop().plate(2,"probe",*start,1,1,1)
        probe["id"]="probe"
        assert clash_guard.check([p,probe])["internal_mm3"]==pytest.approx(expected)
    assert md.line(analysis_takeoff([p])[0],False)["section"]==["HREC",60,40,4,4,4,4]
    p["section"]="BOX 60x40x4"
    assert md.line(analysis_takeoff([p])[0],False)["section"][0]=="HREC"


def test_miter_rejects_bad_planes_and_zero_wall():
    p=_coupon()
    for planes in ([],[([0,0,0],[-1,0,0]),([0,0,0],[0,1,0])],
                   [([10,0,0],[-1,0,0]),([9,0,0],[1,0,0])]):
        with pytest.raises(ValueError):
            prism_caps(dict(p,end_planes=planes))
    with pytest.raises(ValueError):
        Shop().sweep(2,"bad",[0,0,0],[30,0,0],[0,12,0],[0,0,8],"RHS",4)
    for wall in (0,-1):
        with pytest.raises(ValueError,match="wall"):
            Shop().sweep(2,"bad",[0,0,0],[30,0,0],[0,12,0],[0,0,8],"RHS",wall)


def test_drilling_and_counterbore_mass():
    p=Shop().plate(8,"test",0,0,0,20,80,80)
    p["bores"]=[(-1,40,40,22,8),(15,40,40,10,13)]
    volume,center=md.solid_properties(p)
    expected=20*80**2-np.pi*(8**2*15+13**2*5)
    assert volume==pytest.approx(expected)
    assert center[0]<10
    np.testing.assert_allclose(center[1:],[40,40])


def test_real_flat_stock_and_pipe_dimensions():
    row=Shop().sweep(2,"bottom X",[0,0,0],[100,0,0],[0,40,0],[0,0,6],"flat",0)
    row.update(rho_t_mm3=7.85e-9,mat=1)
    section=md.line(md.takeoff([row])[0],False)["section"]
    assert section[0]=="RECT" and section[1:]==pytest.approx([40.,6.])


def test_end_gate_sees_a_skew_gap_despite_overlapping_envelopes():
    p=_coupon()
    # Retain one original vertex and skew the plane away from the seat.
    q=dict(p,end_planes=[([30,30,0],[-1,.95,0]),p["end_planes"][1]])
    pts=prism_caps(q)[0]
    assert min(pts[:,0])<0 and max(pts[:,0])>0
    seat=Shop().sweep(2,"lower tie",[0,0,0],[-40,0,0],[60,60,0],[0,0,40],"flat",0)
    seat["id"]="seat"
    test=audit._Contacts([q,seat])
    test.cap(0,0,pts,audit._normal(pts),{"lower tie"})
    assert test.checks[0][-1]>.5
    valid=audit._Contacts([p,seat])
    pts=prism_caps(p)[0]
    valid.cap(0,0,pts,audit._normal(pts),{"lower tie"})
    assert valid.checks[0][-1]<1e-7


def test_unsupported_edge_contacts_and_short_axles():
    shop=Shop()
    b=shop.plate(3,"bearing block",0,0,0,30,70,66)
    b["bores"]=[(-1,35,33,32,16)]
    wheel=shop.rod(3,"wheel flange",(30,35,33),(5,0,0),70,16)
    good=shop.rod(3,"axle",(35,35,33),(-35,0,0),16)
    short=shop.rod(3,"axle",(35,35,33),(-6,0,0),16)
    shifted=shop.rod(3,"axle",(35,36,33),(-35,0,0),16)
    for sleeve in (b,wheel):
        assert audit._journal_gap(good,sleeve)==0
        assert audit._journal_gap(shifted,sleeve)==pytest.approx(1)
    assert audit._journal_gap(short,b)==pytest.approx(29)
    assert audit._journal_gap(short,wheel)==0
    seat=audit._Contacts([b,short])
    seat.patch(0,{"axle"})
    assert seat.checks[0][-1]>.5


def test_true_joint_inventory_and_transport_tampering(profiles):
    spec=profiles[0][0]
    layout,shop=dsl.fabricate(spec)
    parts=shop["parts"]
    with pytest.raises(ValueError,match="axes"):
        dual_boundary.model(spec,dict(layout,ssot=False),parts)
    web=next(p for p in parts if p["kind"]=="vertical web")
    without_axis=[{k:v for k,v in p.items() if k!="fea_axis"} if p is web else p for p in parts]
    with pytest.raises(ValueError,match="axes"):
        dual_boundary.model(spec,layout,without_axis)
    x=layout["cuts"][1]
    extra=Shop().plate(4,"deck stringer",x-10,0,0,20,50,50)
    extra["id"]="straddling"
    with pytest.raises(ValueError,match="transport split"):
        audit.audit_transport(parts+[extra],layout)
    toe=next(p for p in parts if p["kind"]=="toe board")
    with pytest.raises(ValueError,match="end gap"):
        audit.audit_end_contacts([p for p in parts if p is not toe])


def test_cerig_rejected_at_compile_time(monkeypatch,profiles):
    spec=profiles[0][0]
    l,shop=dsl.fabricate(spec)
    old=md.mesh
    def corrupt(*args,**kwargs):
        g=old(*args,**kwargs)
        e=next(e for e in g["beams"] if e["kind"]=="vertical web")
        g["rigid"].append((e["i"],e["j"]))
        return g
    monkeypatch.setattr(md,"mesh",corrupt)
    with pytest.raises(ValueError,match="CERIG"):
        dual_boundary.model(spec,l,shop["parts"])


def test_unjustified_short_and_oversize_links_both_fail():
    for gap in (.1,40.,85.01,171.):
        graph=dict(nodes=np.array([[0,0,0],[0,gap,0],[500,0,0],[0,500,0]],float),
                   beams=[dict(i=1,j=3,kind="root chord",part="C"),
                          dict(i=2,j=4,kind="vertical web",part="V")],
                   rigid=[(2,1)])
        with pytest.raises(ValueError,match="CERIG"):
            audit.validate_rigid_links(graph)


def test_tampering_rejected(profiles):
    spec=profiles[1][0]
    _,shop,stock,g,_=mechanics.prepare(spec)
    parts=shop["parts"]
    bad=next(e for e in g["beams"] if e["kind"]=="sway X")
    corrupt=dict(g,beams=[dict(e,section=["RECT",60,10]) if e is bad else e for e in g["beams"]])
    with pytest.raises(ValueError,match="section"):
        audit.audit_fea_mapping(spec,corrupt,parts)
    with pytest.raises(ValueError,match="mass"):
        audit.audit_fea_mapping(spec,dict(g,ledger=g["ledger"][:-1]),parts)
    changed_mass=[dict(stock[0],total_mass_kg=stock[0]["total_mass_kg"]+1),*stock[1:]]
    with pytest.raises(ValueError,match="mass"):
        audit.audit_fea_mapping(spec,g,changed_mass)
    misplaced=g["masses"].copy()
    misplaced[0]+=.01
    misplaced[1]-=.01
    with pytest.raises(ValueError,match="nodal mass"):
        audit.audit_fea_mapping(spec,dict(g,masses=misplaced),stock)
    link=g["rigid"][0]
    with pytest.raises(ValueError,match="duplicate"):
        audit.validate_rigid_links(dict(g,rigid=g["rigid"]+[link]))
    with pytest.raises(ValueError,match="CERIG"):
        audit.validate_rigid_links(dict(g,rigid_evidence=g["rigid_evidence"][1:]))
    web=next(p for p in parts if p["kind"]=="vertical web")
    with pytest.raises(ValueError,match="crowded"):
        audit.audit_crowding_and_artifacts(parts+[dict(web,id="duplicate-web")])
    for name in ("diagonal gusset","brace anchor","matched flange"):
        with pytest.raises(ValueError,match="obsolete"):
            audit.audit_crowding_and_artifacts(parts+[dict(web,id="scrap",kind=name)])
    with pytest.raises(ValueError,match="bolt|flange"):
        audit.audit_flanges([p for p in parts if p["kind"]!="hex nut"])
    with pytest.raises(ValueError,match="end gap"):
        audit.audit_end_contacts([p for p in parts if p["kind"]!="ladder top tie"])


def test_serialized_occt_ledger_matches_fabrication(profiles):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import r2_physics as rp
    for spec,env in [*(item[:2] for item in profiles[2:]),rp.profile("custom")]:
        with stock_custom_profile(env) if env is not None else nullcontext():
            _,shop=dsl.fabricate(spec)
        v4_folder = rp.EXPORTS.parent / "v4_flagships" / "occt" / (spec.name + "_" + dsl.seal(shop)[:12])
        folder=(v4_folder if (v4_folder / "occt.json").is_file()
                else rp.EXPORTS/"occt"/(spec.name+"_"+dsl.seal(shop)[:12])
                if spec.sway_section else dsl.cad_folder(shop))
        assert (folder/"occt.json").is_file(),folder
        def read(name):
            return json.loads((folder/(name+".json")).read_bytes())
        result,contact,cut,access=map(read,("occt","contacts","cut","access"))
        assert result["engineering_release"] is False
        assert result["internal_mm3"]==result["bridge_mm3"]==result["reference_reference_mm3"]==0.
        assert min(result["clearance_mm"],result["including_bogie_mm"])>0.
        assert contact["sizes"]==[len(cut["items"])] and not contact["isolated"]
        assert not access["hits"] and all(access["endpoint_checks"])
        assert result["parts_sha256"]==dsl.seal(shop)==dsl.h.sha(folder/"parts.json")
        assert result["step_sha256"]==contact["step"]==access["step"]==dsl.h.sha(folder/(spec.name+".step"))
        assert result["cut_sha256"]==dsl.h.sha(folder/"cut.json")
        assert access["walk_sha256"]==dsl.h.sha(folder/"walk.json")
        calculated={p["id"]:p for p in analysis_takeoff(shop["parts"])}
        assert len(calculated)==len(cut["items"])
        for p in cut["items"]:
            q=calculated[p["id"]]
            assert p["volume_mm3"]==pytest.approx(q["volume_mm3"],rel=2.e-7)
            assert p["centroid_mm"]==pytest.approx(q["centroid_mm"],abs=.0001)
            if "end_planes" in q:
                np.testing.assert_allclose(q["end_planes"],p["end_planes"],atol=1.e-12)


def test_pratt_all_bays_without_stays(profiles):
    spec=replace(profiles[0][0],web_topology=("pratt",)*3)
    layout,shop=dsl.fabricate(spec)
    parts=shop["parts"]
    assert {p["web_pattern"] for p in parts if p["kind"]=="gravity diagonal"}=={"pratt"}
    assert audit.audit_end_contacts(parts)["max_end_gap_mm"]<=.5
    assert audit.audit_clash_fast(parts)["zero_clash"]
    assert len(layout["paths"])==3


def test_direct_layout_and_legacy_landing_are_distinct():
    from IntelligentDesignEngine.deep_span.mfg import auto_envelope as ae
    fields,_=dsl.level3_fleet()[0].bindings()
    legacy=ae.section_layout(fields)
    direct=ae.section_layout(fields,direct_ramp_to_tower=True,tower_width_mm=950.,boarding_flap=True)
    assert len(legacy["paths"])==5 and len(direct["paths"])==3
    assert all(s["width"]==1500. for s in legacy["sides"].values())
    for side in direct["sides"].values():
        assert side["width"]==950. and side["boarding_flap"]
        end,=[p for p in direct["paths"] if p[4] and p[2]==side["base_x"]]
        assert end[4][-1][1:]==pytest.approx((side["base_x"],side["base_y"]))
        assert not any(p[2]==side["base_x"] and not p[4] for p in direct["paths"])
    assert len([p for p in direct["paths"] if not p[4]])==1


def test_trimmed_chord_stiffeners_and_tower_backing(built):
    spec,(_,_,rows,_,_)=built
    parts={p["id"]:p for p in rows}
    ribs=[p for p in rows if p["kind"]=="flange rib"]
    backing=[p for p in rows if p["kind"]=="tower backing diaphragm"]
    assert len(backing)==16 and len(ribs)==4*sum(p["kind"] in audit.CHORDS for p in rows)
    for p in ribs:
        flange=parts[p["flange_id"]]
        a,b,c=np.array(p["shape"][1])
        np.testing.assert_allclose(p["shape"][2],[0,0,10])
        assert a[0]==c[0] and a[2]==b[2]==c[2]
        assert np.linalg.norm(b-a)==pytest.approx(75.)
        # The two 10 mm wide edges rest fully on the named flange and a chord.
        for idx,targets in ((2,[flange]),(3,[q for q in rows if q["kind"] in audit.CHORDS])):
            face=audit._faces(p)[idx]
            samples=audit._samples(face)
            assert any(max(audit._distance_to_surface(samples,q,audit._faces(q),face[1]))<1.e-5
                       for q in targets)
        for x,y,z,length,radius in flange["bores"]:
            assert abs(z-(a[2]+5.))-5.-25.>=50.-1.e-7
    for p in backing:
        flange=parts[p["flange_id"]]
        assert flange["structural_zone"]=="end_tower"
        lo,hi=clash_guard._aabb_bounds(p)
        z=audit._center(flange)[2]
        assert min(lo[2]-(z-40),z+40-hi[2])==pytest.approx(p["backing_wall_mm"])
    rib=ribs[0]
    broken=[q if q is not rib else dict(q,shape=[*q["shape"][:2],[0.,10.,0.],[]]) for q in rows]
    with pytest.raises(ValueError,match="skewed"):
        audit.audit_flanges(broken)
    with pytest.raises(ValueError,match="reinforcement"):
        audit.audit_flanges([p for p in rows if p is not backing[0]])


def test_perimeter_waist_and_return_geometry(built):
    _,(layout,_,rows,_,_)=built
    kinds=Counter(p["kind"] for p in rows)
    assert not kinds["waist bracket"] and not kinds["landing bracket"]
    for p in rows:
        if p["kind"]=="waist rail" or (p["kind"]=="landing rail" and p["section"]=="RHS 30x30x3"):
            z=np.vstack(prism_caps(p))[:,2]
            assert (min(abs(z)),max(abs(z)))==pytest.approx((580.,610.))
            assert p["section"]=="RHS 30x30x3"
    for side in layout["sides"].values():
        x=side["base_x"]
        for sign in (-1,1):
            toes=[p for p in rows if p["kind"]=="landing toe" and
                  sign*audit._center(p)[2]>500 and np.sign(audit._center(p)[0])==side["sign"]]
            toe,=toes
            lo,hi=clash_guard._aabb_bounds(toe)
            np.testing.assert_allclose(sorted(abs(z) for z in (lo[2],hi[2])),[606.,610.])
            end,=[p for p in rows if p["kind"]=="landing toe return" and
                  sign*audit._center(p)[2]>500 and abs(audit._center(p)[0]-x)<5]
            assert end["shape"][2]==pytest.approx([4,150,90])
            assert audit._patch_intersection(audit._faces(end),audit._faces(toe))<1.e-6
