"""Stage R2 offline regressions. Never start a solver or CAD session here."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from types import SimpleNamespace as NS
from dataclasses import replace
import math

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.m1_physics import native
from IntelligentDesignEngine.deep_span.m4_cad_sw import (
    builder, campaign, hierarchy, mates, proof, views,
)
from IntelligentDesignEngine.deep_span.m4_cad_sw.evidence import integrate_stock
from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_physics import profile, LIMITS


def tube_graph():
    common = dict(i=1, j=2, z=[0.,0.,1.], section=["HREC",80.,60.,5.,5.,5.,5.])
    return dict(geometry_revision="R1",grades=["Q355B","6082-T6"],
                beams=[dict(common,mat=1,grade="Q355B"),
                       dict(common,mat=1,grade="Q355B",mass_scale=.875),
                       dict(common,mat=1,grade="Q355B",mass_scale=.87500000001),
                       dict(common,mat=2,grade="6082-T6",mass_scale=.875)],
                nodes=np.array([[0.,0.,0.],[500.,0.,0.]]), rigid=[], supports=[1,2],
                masses=[1.,1.],spring=0.,settlement=.4,
                cases={"RATED":np.zeros((2,6))},info={"RATED":{"boundary":"walking"}})


def test_native_response_samples_cover_both_landings_and_have_the_correct_damping_units():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.crosscheck import response_grid
    g=dict(nodes=np.array([[-3.,0,0],[-2.,0,0],[2.,0,0],[3.,0,0]]),
           beams=[dict(i=i,j=i+1,kind="landing bearer") for i in (1,3)])
    hz=np.arange(2.,38.)
    phi=np.zeros((4,6,36))
    # Unit modal amplitude averaged at the right landing. At resonance
    # |a/F| = P²/(2*zeta). Average the nodes before squaring the projection.
    phi[2:,1,0]=(.75,1.25)
    data=np.asarray(response_grid(g,hz,phi))
    assert data.shape==(921,4)
    assert data[0,0]==1.2 and data[-1,0]==3.5
    np.testing.assert_allclose(data[320],[2.,50.,25.,50./3.])
    phi[:2,2,0]=2.
    np.testing.assert_allclose(response_grid(g,hz,phi)[320],[2.,200.,100.,200./3.])
    with pytest.raises(ValueError,match="modal plot range"):
        response_grid(g,hz[:18],phi[:,:,:18])


def test_subdivided_seat_has_the_original_compliance_and_no_internal_constraint():
    g=dict(tube_graph(),spring=7500.,seat_segments=2)
    mid=native.seat_midpoints(g)
    assert mid=={7:9,8:10}
    lines=native.deck(g,profile("custom")[0]).decode("ascii").splitlines()
    stiffness,=[float(s.split(",")[2]) for s in lines if s.startswith("R,9000,")]
    assert stiffness/2.==g["spring"]
    for i,j in zip(g["supports"],native.anchors(g)):
        assert lines.count(f"E,{i},{mid[j]}")==lines.count(f"E,{mid[j]},{j}")==1
        assert f"E,{i},{j}" not in lines
        assert not any(s.startswith(f"D,{mid[j]},") for s in lines)
    with pytest.raises(ValueError,match="seat subdivision"):
        native.deck(dict(g,seat_segments=0),profile("custom")[0])


def test_card_identity_and_deck_preserve_material_and_r1_density():
    g = tube_graph()
    before = deepcopy(g["beams"])
    cards, ids = native.beam_materials(g)
    assert ids==[1,3,3,4] and cards=={("Q355B",1.):1,("6082-T6",1.):2,
                                      ("Q355B",.875):3,("6082-T6",.875):4}
    out = native.solver_graph(g)
    assert g["beams"]==before and [b["mat"] for b in out["beams"]]==ids
    assert native.beam_materials(out)==(cards,ids)
    spec = profile("fish")[0]
    raw = native.deck(g,spec).decode()
    lines = raw.splitlines()
    assert [int(line.split(",")[1]) for line in lines if line.startswith("MAT,")]==ids
    for (grade,scale),mid in cards.items():
        m = spec.registry()[grade]
        assert f"MP,EX,{mid},{m.E_mpa}" in lines and f"MP,PRXY,{mid},{m.nu}" in lines
        assert f"MP,DENS,{mid},{m.rho_t_mm3*scale:.13E}" in lines
    assert raw.count("ANTYPE,BUCKLE,NEW")==3 and "D,1,UY,-0.4" in lines
    assert raw.count("BEAM,HREC")==1 and "BEAM,RECT" not in raw and "ASEC" not in raw
    assert native.solver_graph(dict(g,beams=before[:1]))["beams"]==before[:1]


@pytest.mark.parametrize("bad",[0,-1,1.e-12,float("inf"),float("nan")])
def test_invalid_mass_scales_fail_closed(bad):
    g = tube_graph()
    g["beams"][0]["mass_scale"]=bad
    with pytest.raises(ValueError,match="mass_scale"):
        native.solver_graph(g)


def test_native_pairing_does_not_trust_a_self_consistent_summary():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_physics import paired_metrics
    metrics = dict.fromkeys(LIMITS,1.)
    metrics["hz"] = [1.,2.,3.]
    frf = dict(band_hz=[1.35,3.30],Y2={"m36":{"acc":.5}},Z2={"m36":{"acc":1.}})
    summary = dict(broadband_peak_acc=1.,stress_mpa=1.,rail_kn=1.,seat_kn=1.,lambda_cr=1.,
                   live_arm={"ratio":1.,"mm":1.},live_bay={"ratio":1.,"mm":1.})
    actual = dict(mass_kg=1.,exit_code=0,native={"walking":{"hz":list(range(1,37))},
                  "braking":{"hz":list(range(1,13))}},cases=[{"lambda_cr":1.}],
                  frf_broadband=frf,summary=summary)
    item = dict(log={"exit_code":0},frf=frf,summary=summary,paired=paired_metrics(metrics,actual))
    record = {"metrics":metrics}
    proof.audit_values(item,record,actual)
    # Recalculating errors from a changed response must not bypass the retained RST audit.
    modified = dict(item,paired=paired_metrics(metrics,dict(actual,mass_kg=1.0000001)))
    with pytest.raises(ValueError,match="RST extraction"):
        proof.audit_values(modified,record,actual)
    frf["Y2"]["m36"]["acc"]=1.2
    with pytest.raises(ValueError,match="RST summary"):
        proof.audit_values(item,record,actual)


def test_serial_history_rejects_overlapping_workers_and_reversed_times():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.chronology import ordered
    checks = [dict(id="worker",start_utc="09:21",end_utc="09:40"),
              dict(id="archive",start_utc="09:10",end_utc="09:20")]
    assert [r["id"] for r in ordered(checks)]==["archive","worker"]
    with pytest.raises(ValueError,match="overlap"):
        ordered(checks+[dict(id="collision",start_utc="09:19",end_utc="09:21")])
    with pytest.raises(ValueError,match="negative"):
        ordered([dict(id="clock",start_utc="09:22",end_utc="09:18")])


def test_both_stiffness_verifications_preserve_hollow_properties_and_buckling():
    spec = profile("fish")[0]
    g = tube_graph()
    props = native.rhs_constants(g["beams"][0]["section"])
    assert props[:6]==pytest.approx((1300.,(80*60**3-70*50**3)/12,0.,
                                    (60*80**3-50*70**3)/12,0.,10*75**2*55**2/130))
    assert props[10:]==(60,80,.5,.5)
    for case in ("M2_linear_HREC","M2_integrated_RHS"):
        code = native.deck(dict(g,modal_basis=case),spec).decode()
        assert code.count("ANTYPE,BUCKLE,NEW")==3 and code.count("PSTRES,ON")==3
        assert code.count("ANTYPE,MODAL,NEW\nPSTRES,OFF")==2 and "BEAM,RECT" not in code
        if case=="M2_linear_HREC":
            assert code.count("BEAM,HREC")==code.count("SECCONTROL,")==2
        else:
            assert code.count("BEAM,ASEC")==code.count("! HREC ")==code.count("SECCONTROL,")==2
            assert all(line.count(",")==12 for line in code.splitlines() if line.startswith("SECDATA,"))
            assert "KEYOPT,1,3,2" in code
    with pytest.raises(ValueError):
        native.rhs_constants(["RECT",80,60,5,5,5,5])
    with pytest.raises(ValueError):
        native.rhs_constants(["HREC",80,60,5,4,5,5])
    assert LIMITS["peak"]==5. and LIMITS["lambda_cr"]==10. and LIMITS["kg"]==.0001


def test_compound_plane_witness_both_local_gradients_and_hollow_integration():
    m=campaign.compound_manifest()
    p,=m.parts
    assert p.miter_slopes==(.25,-.42) and p.miter_slopes_y==(-.38,.18)
    assert p.volume_mm3==1300*300
    assert integrate_stock(p)==pytest.approx((p.volume_mm3,0.))
    assert np.allclose(m.instances[0].world_bounds_mm,((-40,-30,-171.4),(40,30,172.2)))
    assert p.semantic_dimensions[-1][1] > 343.6


def test_3d_cap_replay_catches_wrong_end_and_wrong_gradient():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.planes import measure
    p,=campaign.compound_manifest().parts
    a,b=[0.,0.,-150.],[0.,0.,150.]
    planes = [(a,[.25,-.38,-1.]),(b,[.42,-.18,1.])]
    ends = [dict(normal=[-x for x in n],point_mm=point) for point,n in planes]
    result = measure(p,builder.IDENTITY,ends,planes)
    assert len(result)==2 and max(r["max_vertex_error_mm"] for r in result)<1.e-10
    with pytest.raises(ValueError,match="End plane drift"):
        measure(p,builder.IDENTITY,ends[::-1],planes)
    ends[0]["normal"][1]=0.
    with pytest.raises(ValueError,match="End plane drift"):
        measure(p,builder.IDENTITY,ends,planes)


@pytest.mark.parametrize(("key","n","segments","rails","joints"),[
    ("fish",3234,4,2,7),("custom",2809,3,4,6)])
def test_flagship_tree_real_transport_ownership_and_cameras(key,n,segments,rails,joints):
    spec,env = profile(key)
    m,r,package = campaign.r2_manifests(key)
    from IntelligentDesignEngine.deep_span.m4_cad_sw.com_driver import _check_single_document, sw_transform
    from IntelligentDesignEngine.deep_span.m4_cad_sw.occurrences import splice_readback
    with pytest.raises(ValueError,match="hierarchical R2"):
        _check_single_document(m)
    _check_single_document(campaign.smoke_manifest())
    tree = hierarchy.tree_for(m)
    assert tree==package["tree"]
    assert hierarchy.verify_tree(m,tree)==n
    assert tree[-1]["anchor"]=="SubAsm_01_MainSpan_Seg1" and len(tree[-1]["children"])==10
    assert len([s for s in tree if s["name"].startswith(hierarchy.SPANS)])==segments
    assert len([s for s in tree if "_Portal_Rail" in s["name"]])==rails
    splices=[s for s in tree if "_Splice_Bolts" in s["name"]]
    assert len(splices)==joints
    assert all(len(s["parts"])==48 and len(s["journal_pairs"])==32 for s in splices)
    assert all(node["anchor"] not in node["journal_pairs"] for node in tree)
    by_id = {i.instance_id:i for i in m.instances}
    assert sum(i.kind=="bolted splice flange" for i in by_id.values())==8*joints
    test_bundle=NS(model=m, nodes=tree, parts={p.part_key:p for p in m.parts})
    leaves={k:dict(kind=by_id[k].kind, part=by_id[k].part_key, box_mm=by_id[k].world_bounds_mm,
                   document=n["name"], transform=sw_transform(by_id[k])) for n in tree for k in n["parts"]}
    seats=splice_readback(test_bundle,leaves)
    assert len(seats)==joints and sum(d["stacks"] for d in seats)==16*joints
    assert max(d["max_bore_offset_mm"] for d in seats)<1.e-5
    first_shank=next(iter(seats[0]["sides"][0]["seats"]))
    leaves[first_shank]["transform"][10]+=.0002
    with pytest.raises(ValueError,match="alignment"):
        splice_readback(test_bundle,leaves)
    for tower,child in zip(hierarchy.TOWERS,hierarchy.LADDERS):
        assert child in next(s for s in tree if s["name"]==tower)["children"]
        kinds = {by_id[i].kind for i in next(s for s in tree if s["name"]==child)["parts"]}
        assert {"gate pin","ladder stile","hatch guard","ladder rung","hatch safety bar"}<=kinds
    plan=views.detail_plan(m)
    assert tuple(plan)==views.R2_VIEWS[4:] and len({d["focus"] for d in plan.values()})==6
    detail=plan["07_closeup_web_miter_node"]
    web=by_id[detail["focus"]]
    joints_x=m.preflight_summary["source_details"]["transport"]["joint_stations_mm"]
    assert joints_x[1]<web.world_origin_mm[0]<joints_x[2]
    assert web.kind=="crossing splice plate" and web.world_origin_mm[2]>500.
    candidates = [i for i in m.instances if i.kind==web.kind and i.world_origin_mm[2]>500.
                  and joints_x[1]<i.world_origin_mm[0]<joints_x[2]]
    rail=m.preflight_summary["source_details"]["rails_mm"][0]
    assert web==min(candidates,key=lambda i:abs(i.world_origin_mm[0]-rail))
    if key=="custom":
        assert all(i.world_origin_mm[0]>joints_x[1]+600. for i in candidates)
        p=np.array(web.world_origin_mm)-detail["center_mm"]
        assert max(abs(np.array(views.orientation(detail["eye"]))[:2]@p))<.4*detail["height_mm"]
    bottom=plan["08_closeup_bottom_bracing_seat"]
    ex,ey,ez=bottom["eye"]
    assert ex>.5 and -.65<ey<-.25 and ez==1.
    key9="09_closeup_portal_bogie"
    assert set(views.SCENE_VIEWS)=={*views.R2_VIEWS[2:4],key9}
    camera=plan[key9]
    assert camera["center_mm"][0]==rail and camera["height_mm"]<=600.
    leading=1820.-camera["center_mm"][2]
    assert abs(camera["eye"][0])*leading<4.  # web stays between the inner flanges
    assert 0.<camera["eye"][1]*leading<40.  # upper flange stays above both wheels
    visible=[i for i in by_id.values() if i.kind=="machined wheel" and
             abs(i.world_origin_mm[0]-rail)<50 and
             i.world_origin_mm[2]==camera["center_mm"][2]]
    assert len(visible)==2
    cheeks=[i for i in by_id.values() if i.kind=="truck cheek" and abs(i.world_origin_mm[0]-rail)<200]
    soles=[i for i in r.instances if i.kind=="hanger sole" and abs(i.world_origin_mm[0]-rail)<200]
    assert len(cheeks)==4 and len(soles)==3
    axis=views.orientation(camera["eye"])
    a,b=views.projected_bounds(cheeks,axis)[1]
    c,d=views.projected_bounds(soles,axis)[1]
    assert c-d/2-(a+b/2)>.020
    for wheel in visible:
        delta=np.array(wheel.world_origin_mm)-camera["center_mm"]
        assert max(abs(np.array(views.orientation(camera["eye"]))[:2]@delta))+70 < .45*camera["height_mm"]
    for name,p in plan.items():
        assert p["focus"] in by_id and 0<p["height_mm"]<(6500 if name.startswith("10") else 2400)
        mat = np.array(views.orientation(p["eye"]))
        assert np.allclose(mat@mat.T,np.eye(3)) and np.linalg.det(mat)==pytest.approx(1.)
        w,h=p["output_px"]
        assert w>=2000 and h>=1200
        if name.startswith("10"):
            from itertools import product
            assert w<h
            for item in m.instances:
                if item.world_origin_mm[0]<0 or item.kind not in (
                    "sill end cap","landing grate cross","hatch safety bar","ladder top tie",
                    "P16 post cap","P16 post","P16 rail","hatch rail","tower post"):
                    continue
                corners = np.array(list(product(*zip(*item.world_bounds_mm))))
                samples = (corners - p["center_mm"]) @ mat.T / p["height_mm"]
                assert max(abs(samples[:,0]))<.47*w/h and max(abs(samples[:,1]))<.47
    damaged=deepcopy(tree)
    damaged[0]["parts"].append(damaged[1]["parts"][0])
    with pytest.raises(ValueError, match="inventory"):
        hierarchy.verify_tree(m,damaged)
    moved=deepcopy(tree)
    moved[-1]["children"].pop()
    with pytest.raises(ValueError, match="tree"):
        hierarchy.verify_tree(m,moved)
    if key=="custom":
        seed,original = profile("raw")
        assert env.record()==original.record() and spec.bridge==seed.bridge and spec.interface_lock
        assert spec.rails.kn_mm==15. and spec.rails.error==.4
        assert spec.portal_stays=="spatial_xz" and set(spec.web_topology)=={"x_brace"}


@pytest.mark.parametrize("key",["fish","custom"])
def test_native_framing_covers_the_tower_caps_and_shows_an_open_truck(key):
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_worker import bundle_for
    bundle=bundle_for(key)
    frames=read(bundle.folder/"captures.json")
    plan=views.detail_plan(bundle.model)
    for name,defined in plan.items():
        frame=frames[name]
        assert frame["focus"]==defined
        info=proof.detail_framing(bundle,name,frame)
        x,y,u,v=info["normalized_bounds"]
        assert .02<x<u<.98 and .02<y<v<.98
        if name.startswith("09"):
            assert info["projected_opening_mm"]>20.
    portrait=deepcopy(frames[views.R2_VIEWS[-1]])
    portrait["transform"][12]*=1.25
    with pytest.raises(ValueError,match="native detail transform"):
        proof.detail_framing(bundle,views.R2_VIEWS[-1],portrait)


def test_dfm_map_retains_multiple_elements_on_same_pair_and_validates_angles():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.occurrences import angle_map
    angle=math.degrees(math.atan(.25))
    graph=dict(nodes=[[0.,0.,0.],[4.,1.,0.],[2.,0.,0.],[-2.,0.,0.]],
               beams=[dict(i=1,j=2,part="D",kind="diagonal"),
                      dict(i=1,j=3,part="C",kind="chord"),dict(i=4,j=1,part="C",kind="chord")])
    flags=[dict(node_i=1,node_j=1,beam_i=0,beam_j=j,kind_i="diagonal",kind_j="chord",
                weld_access_angle_deg=angle) for j in (1,2)]
    leaves={row["part"]:dict(component=row["part"]+"-1",kind=row["kind"],document="owner")
            for row in graph["beams"]}
    result=angle_map(graph,flags,leaves,[0.])
    assert result["fe_pairs"]==result["at_transport_station"]==2
    assert result["distinct_part_pairs"]==1
    assert [a["replay_deg"] for a in result["rows"]]==pytest.approx([angle]*2)
    with pytest.raises(ValueError,match="angle"):
        angle_map(graph,[dict(flags[0],weld_access_angle_deg=19.)],leaves,[])
    with pytest.raises(ValueError,match="mapping"):
        angle_map(graph,flags,{"C":leaves["C"]},[])


def test_step_structure_preserves_duplicate_stock_and_checks_the_parent():
    from pathlib import Path
    b=NS(paths=dict(module=Path("module.SLDASM"),A=Path("bar.SLDPRT"),B=Path("bar.SLDPRT")),
         package=dict(tree=[dict(name="root",children=["module"],parts=[]),
                            dict(name="module",children=[],parts=["A","B"])]),
         model=NS(parts=["bar"],instances=["A","B"]))
    text=""
    for i,key in enumerate(("root","module","bar"),1):
        text+=f"#{i}=PRODUCT('{key}','{key}','',());"
        text+=f"#{i+3}=PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE('','',#{i},.MADE.);"
        text+=f"#{i+6}=PRODUCT_DEFINITION('','',#{i+3},#20);"
    text+="#10=MANIFOLD_SOLID_BREP('',#21);"
    for i,(p,c) in enumerate(((7,8),(8,9),(8,9)),11):
        text+=f"#{i}=NEXT_ASSEMBLY_USAGE_OCCURRENCE('','','',#{p},#{c},$);"
    assert proof.step_structure(b,text.encode())["links"]==3
    for bad in (text.split("#13=")[0],text.replace("#8,#9","#7,#9",1)):
        with pytest.raises(ValueError,match="structure"):
            proof.step_structure(b,bad.encode())


def test_journal_selection_fails_on_displaced_or_duplicate_pin():
    m=campaign.smoke_manifest()
    b=replace(m.instances[0],kind="M20 shank")
    h=replace(b,instance_id="N",kind="hex nut")
    assert hierarchy.journal_pairs([b,h])=={"N":b.instance_id}
    with pytest.raises(ValueError,match="shaft"):
        hierarchy.journal_pairs([h])
    with pytest.raises(ValueError,match="shaft"):
        hierarchy.journal_pairs([h,b,replace(b,instance_id="B")])


def test_scene_classification_keeps_all_interference_pairs_including_reference_pairs():
    names={"V/Part-1":"V","V/Part-2":"P","Ref/Part-1":"R","Ref/Part-2":"S"}
    hits=[dict(pair=pair,volume_mm3=vol) for pair,vol in
          [(["V/Part-1","V/Part-2"],1.),(["Ref/Part-1","V/Part-1"],2.),
           (["Ref/Part-1","Ref/Part-2"],3.)]]
    proof=builder.classify(hits,names,{"R","S"})
    assert proof["volume_mm3"]=={"vehicle":1.,"vehicle_bridge":2.,"reference_reference":3.}
    assert all("group" not in h and "ids" not in h for h in hits)
    assert len(proof["all_pairs"])==3 and not proof["treat_subassemblies_as_components"]
    with pytest.raises(KeyError):
        builder.classify([dict(pair=["X","Y"],volume_mm3=.1)],names,set())


def test_reference_comparison_counts_overlap_but_never_coincident_faces():
    polygon=[(0.,0.),(8.,0.),(10.,2.),(10.,6.),(0.,6.)]
    clip=proof.rectangle_intersection_area
    assert clip(polygon,[(1,6),(3,6),(3,7),(1,7)])==0.
    assert clip(polygon,[(8,0),(10,0),(10,2),(8,2)])==pytest.approx(2.)
    assert clip(polygon[::-1],[(1,2),(4,2),(4,6),(1,6)])==pytest.approx(12.)
    assert clip(polygon,[(11,0),(12,0),(12,1),(11,1)])==0.
    with pytest.raises(ValueError,match="rectangular"):
        clip(polygon,[(1,0),(3,0),(2,2),(1,2)])


def test_datum_mate_accepts_only_the_actual_document_or_a_true_root():
    ids = {"bar-1":"P00001"}
    assert mates.endpoint(None,ids)=="$assembly"
    assert mates.endpoint(NS(Name2="temporary-title",IsRoot=True),ids)=="$assembly"
    assert mates.endpoint(NS(Name2="bar-1",IsRoot=False),ids)=="P00001"
    with pytest.raises(KeyError):
        mates.endpoint(NS(Name2="temporary-title",IsRoot=False),ids)


def test_nested_fixed_state_is_validated_inside_the_actual_owner():
    from pathlib import Path
    paths={k:Path(k).resolve() for k in ("owner","pin","bar")}
    pin=NS(Name2="pin-1",IsFixed=True,GetPathName=str(paths["pin"]))
    bar=NS(Name2="bar-1",IsFixed=False,GetPathName=str(paths["bar"]))
    local=NS(GetPathName=str(paths["owner"]),GetComponents=lambda direct:[pin,bar] if direct else [])
    nested=NS(GetParent=NS(GetModelDoc2=local),IsFixed=False)
    saved=dict(creation=dict(occurrence={"pin":"pin-1","bar":"bar-1"}),
               components={"pin":dict(fixed=True),"bar":dict(fixed=False)})
    b=NS(paths=paths,by_name={"owner":dict(anchor="pin")},load=lambda name,path:dict(evidence=saved))
    cache={}
    assert builder.owner_flags(nested,"owner-1/pin-1","owner",b,cache)
    assert not builder.owner_flags(nested,"owner-1/bar-1","owner",b,cache)
    bar.IsFixed=True
    with pytest.raises(ValueError,match="owner fixed flag"):
        builder.owner_flags(nested,"owner-1/pin-1","owner",b,{})
    bar.IsFixed=False
    pin.IsFixed=False
    with pytest.raises(ValueError,match="owner fixed flag"):
        builder.owner_flags(nested,"owner-1/pin-1","owner",b,{})


@pytest.mark.parametrize("status",[0,2,3,4,5,6])
def test_failed_addmate5_never_counts(monkeypatch,status):
    events=[]
    def insert(*params):
        params[-1].value=status
        return NS(Type=16)
    doc=NS(AddMate5=insert,ClearSelection2=events.append)
    monkeypatch.setattr(mates,"ref",lambda:NS(value=0))
    with pytest.raises(RuntimeError,match="AddMate5"):
        mates.add(doc,16,"a","b",interface="probe")
    assert events==[True]


@pytest.mark.parametrize("key",["fish","custom"])
def test_r2_gates_fail_closed_and_reject_legacy_fleet(key):
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    m = read(proof.DOCS/(key+"_m2.json"))
    raw = read(proof.DOCS/"raw_m2.json")
    occ = read(proof.DOCS/(key+"_occt.json"))
    proof.qualification(key,m,occ,raw)
    for label,k,val in (("ends","max_end_gap_mm",.5001),("mapping","illegal_cerig_count",1),
                        ("mapping","rhs_to_rect_count",1),("artifacts","min_post_spacing_mm",349.999),
                        ("clash","clash_count",1)):
        bad=deepcopy(m)
        bad["ssot"][label][k]=val
        with pytest.raises(ValueError,match="R1 gates"):
            proof.qualification(key,bad,occ,raw)
    with pytest.raises(ValueError,match="M2 gates"):
        proof.qualification(key,raw,occ,raw)
    occ["occt"]["bridge_mm3"]=.0001
    with pytest.raises(ValueError,match="OCCT"):
        proof.qualification(key,m,occ,raw)


def test_reopened_mate_identity_does_not_depend_on_counts():
    model=campaign.smoke_manifest()
    node=hierarchy.tree_for(model)[0]
    anchor=node["anchor"]
    movable=[k for k in node["parts"] if k!=anchor]
    records=[dict(endpoints=[anchor,k],method="AddMate5",type="Lock",status=1) for k in movable]
    components={k:dict(fixed=k==anchor,translation_mm=0.,rotation_delta=0.,constraint_status=3,
                       excluded=False) for k in node["parts"]}
    evidence=dict(name=node["name"],anchor=anchor,engineering_release=False,children=[],
                  creation=dict(sha256="native",rebuild={"clean":True},records=records,save={"warning_mask":0}),
                  features=deepcopy(records),reopened_from_disk=True,force_rebuild3=True,
                  rebuild={"clean":True},rebuild_warning_count=0,rebuild_error_count=0,
                  properties={"engineering_release":"false"},components=components,fully_constrained=3,
                  fixed_count=1,mate_count=2,mate_types={"Lock":2},open_warning_mask=0)
    receipt=dict(evidence=evidence,sha256="native",path=model.assembly_file)
    proof.verify_node(None,node,receipt)
    evidence["features"][0]["endpoints"]=[anchor,movable[-1]]
    with pytest.raises(ValueError,match="AddMate5 parity"):
        proof.verify_node(None,node,receipt)
    evidence["features"]=deepcopy(records)
    components[movable[0]]["fixed"]=True
    with pytest.raises(ValueError,match="constraint gate"):
        proof.verify_node(None,node,receipt)
    components[movable[0]]["fixed"]=False
    components[movable[0]]["constraint_status"]=2
    with pytest.raises(ValueError,match="constraint gate"):
        proof.verify_node(None,node,receipt)
    receipt["sha256"]="changed"
    with pytest.raises(ValueError,match="reopen gate"):
        proof.verify_node(None,node,receipt)


def test_wheel_seating_uses_actual_centres_and_hanger_elevations(monkeypatch):
    rows={}
    def part(key,kind,x,y,w,h):
        rows[key]=dict(kind=kind,box_mm=((x-w/2,y,-1850.),(x+w/2,y+h,1850.)))
    part("deck","concrete",0.,0.,400,500)
    part("H","HN200 rail",0.,-226.,100,200)
    for i in range(3):
        part("s"+str(i),"hanger sole",0.,-26.,250,26)
    for i,x in enumerate((-27.,27.)):
        part("t"+str(i),"running strip",x,-218.,26,12)
        part("w"+str(i),"machined wheel",x,-206.,30,124)
    contacts=builder.rail_contacts(rows)
    assert len(contacts)==2
    vertices=[[-150,0,-1850],[150,0,-1850],[200,500,-1850],[-200,500,-1850]]
    concrete=dict(kind="concrete",shape=["prism",vertices,[0,0,3700],[]])
    monkeypatch.setattr(proof,"read",lambda path:{"parts":[concrete]})
    scene=dict(contacts=contacts,leaves=rows)
    seats=proof.hanger_seats({"step":"part.step"},scene)
    assert len(seats)==3 and all(r["transverse_margin_mm"]==25. for r in seats)
    # The overall girder bounds still contain all hangers. The flat seat no longer does.
    vertices[1][0]=120
    with pytest.raises(ValueError,match="outside soffit"):
        proof.hanger_seats({"step":"part.step"},scene)
    part("w1","machined wheel",27.,-205.,30,124)
    with pytest.raises(ValueError,match="off rail"):
        builder.rail_contacts(rows)
    part("w1","machined wheel",27.,-206.,30,124)
    part("s1","hanger sole",0.,-25.,250,26)
    with pytest.raises(ValueError,match="unseated"):
        builder.rail_contacts(rows)


def test_face_receipt_uses_a_resolvable_repo_script_without_the_checkout_name():
    from pathlib import Path
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
    from IntelligentDesignEngine.deep_span.m4_cad_sw import r2_interfaces as faces
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    from IntelligentDesignEngine.deep_span.m4_cad_sw.r2_physics import dsl
    for key in ("fish", "custom"):
        path=proof.DOCS/(key+"_tube_faces.json")
        assert not find_vendor_markers(path.read_text("utf8"))
        item=read(path)
        cmd=list(item["command"])
        i=cmd.index("--script")+1
        assert cmd[i].startswith("{repo}/")
        cmd[i]=str(faces.ROOT/cmd[i].removeprefix("{repo}/"))
        assert cmd==faces.command_for(dsl.h.show.UV,Path(item["raw"]))
        assert Path(cmd[i]).resolve()==faces.WORKER


@pytest.mark.parametrize("key",["fish","custom"])
def test_every_primary_weld_has_a_step_end_to_wall_patch_and_all_branch_angles_pass(key):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import r2_interfaces
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    v4_docs = proof.DOCS.parents[1] / "v4_flagships"
    use_v4 = (v4_docs / f"{key}_tube_faces.json").is_file()
    docs_dir = v4_docs if use_v4 else proof.DOCS
    m=read(docs_dir/(key+"_m2.json"))
    occt=read(docs_dir/(key+"_occt.json"))
    orig_docs, orig_run = r2_interfaces.DOCS, r2_interfaces.RUN_ID
    try:
        if use_v4:
            r2_interfaces.DOCS, r2_interfaces.RUN_ID = v4_docs, "v4prod"
        result=r2_interfaces.verify(key,m,occt)
        assert result["min_branch_deg"]>=30. and result["min_primary_contact_mm2"]>0.
        assert result["fe_distinct"]==len({tuple(sorted((r["part_i"],r["part_j"]))) for r in m["direct_welds"]})
        assert result["max_axis_error_deg"]<1.e-6
        bad=deepcopy(m)
        bad["direct_welds"][0]["weld_access_angle_deg"]=29.9
        with pytest.raises(ValueError):
            r2_interfaces.verify(key,bad,occt)
    finally:
        r2_interfaces.DOCS, r2_interfaces.RUN_ID = orig_docs, orig_run


@pytest.mark.parametrize("key",["fish","custom"])
def test_both_hrec_models_and_integrated_section_use_the_current_stock(key):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import r2_worker
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    expected={"native":"RATED_prestress","paired":"M2_linear_HREC","integrated":"M2_integrated_RHS"}
    m=read(proof.DOCS/(key+"_m2.json"))
    hashes=set()
    for tag,mode in expected.items():
        rec=read(proof.DOCS/(key+"_"+tag+".json"))
        assert rec["modal_basis"]==mode and rec["engineering_release"] is False
        assert rec["parts_sha256"]==m["parts_sha256"] and rec["physics_sha256"]==m["physics_sha256"]
        assert rec["log"]["exit_code"]==rec["log"]["error_count"]==rec["log"]["warning_count"]==0
        assert len(rec["signed_buckling"])==216 and rec["all_passed"]
        assert max(s["error_pct"] for s in rec["signed_buckling"])<10.
        assert len(rec["paired"])==13 and all(r["passed"] for r in rec["paired"].values())
        assert rec["signed_static"]["states"]==216 and rec["deck_loads"]["blocks"]==434
        assert rec["deck_loads"]["max_nodal_abs_n_or_nmm"]<=1.01e-9
        assert rec["run_id"]==r2_worker.RUN_ID=="r2r3"
        if key=="custom":
            seat=rec["seat_check"]
            assert seat["n_seats"]==8 and seat["k_each_n_mm"]/2.==seat["equivalent_n_mm"]==7500.
            assert [r["case"] for r in seat["cases"]]==[r["state"] for r in rec["signed_buckling"]]
            assert max(v["max_force_error_n"] for v in seat["cases"])<.01
            assert max(v["max_motion_error_mm"] for v in seat["cases"])<1.e-7
        assert rec["summary"]["broadband_peak_acc"]<=(5.5 if key=="fish" else 6.)
        assert rec["extended_frf"]["band_hz"]==[1.2,3.5]
        if key=="fish":
            assert max(rec["extended_frf"][axis+"2"]["m36"]["acc"] for axis in "YZ")<=5.5
        for name,metric in (("seat","seat_kn"),("stress","stress_mpa")):
            assert rec["signed_static"]["maxima"][name+"_error_pct"]<LIMITS[metric]
        assert rec["paired"]["kg"]["error_pct"]<.0001
        assert rec["archive"]["pending"]==rec["wlb_after"]["pending"]==0
        assert rec["archive"]["files"] and all(x["readback"] for x in rec["archive"]["files"])
        r2_worker.absolute_gates(rec)
        for change in (dict(peak_util=1.001),dict(rail_kn=5.999),dict(lambda_cr=2.19),
                       dict(broadband_peak_acc=6.001),dict(total_arm={"ratio":1.001})):
            with pytest.raises(ValueError,match="absolute response"):
                r2_worker.absolute_gates(dict(rec,summary=dict(rec["summary"],**change)))
        hashes.add(rec["input_sha256"])
    assert len(hashes)==3
    if key=="custom":
        assert len(m["contours"])==3
    assert m["dfm"]["passed"] and not m["angles_below_30"]
    assert m["dfm"]["min_weld_angle_deg"]>=30.
    assert m["stock"]["passed"] and not m["stock"]["unlisted"]
    assert m["metrics"]["stability"]["passed"] and m["metrics"]["support"]["passed"]
    assert not m["metrics"]["stability"]["slenderness"]["failed_parts"]
    effect=m["metrics"]["wind_attribution"]
    assert len(effect["cases"])==12 and effect["pair_knm"]>effect["distributed_knm"]
    assert effect["distributed_knm"]==pytest.approx(m["metrics"]["tower_park"]["moment_knm"])
    for side in effect["audit"]:
        assert len(set(side["tower_nodes"]))==2 and side["distributed_nodes"]>100
        assert max(map(abs,side["residual_per_n"]))<1.e-8
    history=m["metrics"]["signed_contacts"]
    assert len(history)==864
    for gap in (0.,.5,1.,2.):
        states=[row for row in history if row["gap_mm"]==gap]
        assert len(states)==216 and min(min(s["rail_kn"]) for s in states)>=6.
        assert max(max(s["opening_mm"]) for s in states)<1.e-6
        assert max(max(map(abs,s["travel_mm"])) for s in states)<=gap+1.e-7
        assert max(abs(sum(s["linear_seat_kn"])-sum(s["seat_kn"])) for s in states)<1.e-5
    if key=="custom":
        from IntelligentDesignEngine.deep_span.m4_cad_sw import r2_sections
        study=r2_sections.verify(m)
        assert study["trials"][0]["outside"]==8 and len(study["rejected"]["failed_parts"])==8
        selected,=[t for t in study["trials"] if t["size"]==m["spec"]["x_web_section"]]
        assert selected["robust"] and not selected["outside"] and not selected["challenge_outside"]
    else:
        from IntelligentDesignEngine.deep_span.m4_cad_sw import r2_band
        study,prior=r2_band.verify(m)
        assert prior["physics_sha256"]!=m["physics_sha256"]
        assert study["prior_extended_2pct"]["paired"]>5.5
        first,last=study["trials"][0],study["trials"][-1]
        assert last["f1"]>first["f1"] and last["expanded_peak"]<first["expanded_peak"]
        assert last["expanded_peak"]<=5.5 and last["expanded_1pct"]>5.5
    eigen=m["metrics"]["spatial_stability"]
    assert eigen["states"]==len(eigen["root_residuals"])==216
    assert eigen["condensation_error"]<1.e-6
    assert max(eigen["root_residuals"].values())<1.e-5
    assert all(v>0 for v in m["metrics"]["kg_states"].values())
    assert all(p["connection"]!="direct tube weld" for p in m["transitions_below_30"])
    assert [p["x_mm"] for p in m["dfm"]["splice_stations"]]==m["cuts"][1:-1]


def test_current_profiles_reject_reintroduced_stubs_and_scene_overlap():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    m,occ,raw=(read(proof.DOCS/name) for name in ("custom_m2.json","custom_occt.json","raw_m2.json"))
    for label,k,val in (("ends","diaphragm_seats",63),("artifacts","waist_brackets",1),
                        ("stays","a_frames",7),("artifacts","landing_toe_returns",3),
                        ("flanges","minimum_rib_to_wrench_gap_mm",49.)):
        bad=deepcopy(m)
        bad["ssot"][label][k]=val
        with pytest.raises(ValueError,match="R1 gates"):
            proof.qualification("custom",bad,occ,raw)
    occ["occt"]["reference_reference_mm3"]=1.e-8
    with pytest.raises(ValueError,match="OCCT"):
        proof.qualification("custom",m,occ,raw)


@pytest.mark.parametrize("key,n",[("fish",20),("custom",16)])
def test_nominal_bolt_and_two_elastic_plates_reproduce_both_angular_springs(key,n):
    from IntelligentDesignEngine.deep_span.l4_physics.dfm_logistics import plate_flexibility
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    rows=read(proof.DOCS/(key+"_m2.json"))["splices"]
    assert len(rows)==n and {p["thickness_mm"] for j in rows for p in j["strips"]}=={20.,25.}
    for j in rows:
        grip=sum(p["thickness_mm"] for p in j["strips"])
        bolt_compliance=(grip+20.)/(206000.*245.)
        plate_compliance=[]
        for strip in j["strips"]:
            inertia=strip["width_mm"]*strip["thickness_mm"]**3/12
            plate_compliance.append(strip["reach_mm"]**3/(3.*206000.*inertia))
        total=bolt_compliance+sum(plate_compliance)
        # The actual four M20 holes are located at y=±60 and z=±80 mm.
        assert j["kry_nmm_rad"]==pytest.approx(4.*80.**2/total)
        assert j["krz_nmm_rad"]==pytest.approx(4.*60.**2/total)
        shares=plate_flexibility(j)
        assert shares["ratio_to_rigid_plates"]==pytest.approx(bolt_compliance/total)
        assert sum(shares.values())==pytest.approx(1.)
        with pytest.raises(ValueError,match="compliance"):
            plate_flexibility(dict(j,series_k_n_mm=1.02/total))


def test_chord_spring_only_adds_two_rotational_pairs_and_never_duplicates_mass():
    from scipy.sparse import diags
    from IntelligentDesignEngine.deep_span.m1_physics import splices
    from IntelligentDesignEngine.deep_span.l4_physics.dfm_logistics import apply_splice_effects
    joint=dict(i=1,j=2,kry_nmm_rad=1234.,krz_nmm_rad=5678.,mass_kg=22.,elements=[0,2])
    g=dict(transport_cuts_mm=[-500.,0.,500.],splices=[joint],
           beams=[dict(kind=k) for k in ("mid chord","gravity diagonal","outer chord","base tie")])
    dofs=splices.shared_dofs(g,np.arange(24).reshape(4,6))
    n=dofs.max()+1
    K=diags(np.arange(1,n+1,dtype=float),format="csc")
    M=diags(np.arange(2,n+2,dtype=float),format="csc")
    basis=dict(dofs=dofs,unspliced_K=K,M=M)
    effects=apply_splice_effects(g,basis,None,[dict(x_mm=0.)])
    assert "stiffness_factor" not in effects
    assert effects["hardware_mass_kg"]==22. and effects["affected_elements"]==(0,2)
    assert effects["M"] is M
    delta=(effects["K"]-K).toarray()
    assert np.count_nonzero(delta)==8 and np.array_equal(delta,delta.T)
    for axis,k in ((4,1234.),(5,5678.)):
        ids=dofs[:2,axis]
        assert np.array_equal(delta[np.ix_(ids,ids)],[[k,-k],[-k,k]])
    assert np.allclose(delta@np.ones(n),0.)
    assert np.allclose((apply_splice_effects(g,basis,None,None,compliance=2.)["K"]-K).toarray(),
                       delta/2.)
    rows=splices.apdl(g)
    assert [s.split(",")[2] for s in rows if s.startswith("CP,")]==["UX","UY","UZ","ROTX"]
    assert "KEYOPT,4,2,5" in rows and "KEYOPT,5,2,6" in rows and rows.count("E,1,2")==2
    with pytest.raises(ValueError,match="non-CAD"):
        apply_splice_effects(g,basis,None,[dict(x_mm=1.)])
    joint["elements"]=[0,1]
    with pytest.raises(ValueError,match="non-chord"):
        apply_splice_effects(g,basis,None,None)


def test_dfm_does_not_exempt_direct_acute_weld_or_infer_an_absent_flange():
    from IntelligentDesignEngine.deep_span.l4_physics import dfm_logistics as dfm
    spec=profile("custom")[0]
    beam=dict(i=1,zone="outer_truss",grade="Q355B",section=["HREC",80.,60.,5.,5.,5.,5.])
    g=dict(geometry_revision="R1",nodes=[[0.,0.,0.],[1000.,0.,0.],[1000.,500.,0.]],
           beams=[dict(beam,j=2,kind="outer chord",part="A"),
                  dict(beam,j=3,kind="gravity diagonal",part="B")],
           transport_cuts_mm=[0.,1000.],splices=[])
    def audit():
        return dfm.audit_dfm(g,None,np.zeros((1,3,6)),spec,resultants=np.ones((2,1,3,2)))[0]
    assert not audit().passed and audit().min_weld_angle_deg==pytest.approx(math.degrees(math.atan(.5)))
    g["beams"][1]["kind"]="outer chord"
    assert not audit().passed
    g["nodes"][2][1]=800.
    assert audit().passed
    g["transport_cuts_mm"].insert(1,500.)
    with pytest.raises(ValueError,match="four-chord"):
        audit()


def test_wall_limit_weak_axis_curve_and_a_real_open_seat():
    from IntelligentDesignEngine.deep_span.m1_physics.stability_checks import box_limits,solve_stops
    material=profile("custom")[0].registry()["Q355B"]
    def plate(h,L):
        return box_limits(["HREC",h,60.,3.,3.,3.,3.],material,L,231.1)
    short,long,thin=plate(100.,900.),plate(100.,2900.),plate(120.,900.)
    assert short["wall_limit"]==pytest.approx(40.*math.sqrt(235./355.))
    assert short["wall_ratio"]<1.<thin["wall_ratio"]
    assert 0.<long["phi"]<short["phi"]<1. and long["curve"]=="c"
    assert long["capacity_n"]==pytest.approx(long["phi"]*long["area_mm2"]*231.1)
    wide=box_limits(["HREC",100.,80.,3.,3.,3.,3.],material,2650.,231.1)
    x=wide["slenderness"]/math.pi*math.sqrt(355./material.E_mpa)
    a=.965+.300*x+x*x
    assert wide["curve"]=="b" and x>.215
    assert wide["phi"]==pytest.approx((a-math.sqrt(a*a-4*x*x))/(2*x*x))
    u,reaction=solve_stops(np.eye(4),np.array([-3.,.5,4.,-2.]),np.zeros(2),2.)
    assert u==pytest.approx([-2.,.5,4.,0.])
    assert reaction==pytest.approx([1.,0.,0.,2.])


def test_signed_load_replay_rejects_redistributed_resultant_and_restraint_changes():
    from IntelligentDesignEngine.deep_span.m1_physics.signed_audit import deck_loads,force_digest
    g=tube_graph()
    g["cases"]["RATED"][:,0]=[2.,3.]
    static=[dict(state=f"{d}/{key}",force_sha256=force_digest(g["cases"][key]))
            for d,key in native.states(g)]
    raw=native.deck(g,profile("fish")[0])
    assert deck_loads(g,raw,static)["blocks"]==8
    swapped=raw.replace(b"F,1,FX,",b"F,3,FX,",1).replace(b"F,2,FX,",b"F,1,FX,",1)
    swapped=swapped.replace(b"F,3,FX,",b"F,2,FX,",1)
    with pytest.raises(ValueError,match="force or moment mismatch"):
        deck_loads(g,swapped,static)
    with pytest.raises(ValueError,match="restraint or settlement"):
        deck_loads(g,raw.replace(b"D,1,UY,-0.4",b"D,1,UY,-0.5",1),static)


@pytest.mark.parametrize("key",["fish","custom"])
def test_qualification_rejects_silent_dfm_stock_stability_and_contact_bypasses(key):
    from IntelligentDesignEngine.deep_span.m4_cad_sw.bundle import read
    m,occ,raw=(read(proof.DOCS/name) for name in (key+"_m2.json",key+"_occt.json","raw_m2.json"))
    for obj,field,bad in ((m["dfm"],"passed",False),(m["splices"][0],"kry_nmm_rad",0.),
                          (m["dfm"]["splice_stations"][0],"x_mm",99.),
                          (m["direct_welds"][0],"weld_access_angle_deg",29.999),
                          (m["stock"]["schedule"][0],"listed",False),
                          (m["stock"]["schedule"][-1],"size_mm",[79.,59.,5.]),
                          (m["metrics"]["stability"]["members"][0],"wall_ratio",1.01),
                          (m["metrics"]["support"]["scenarios"][-1]["worst_rail"],"min_rail_kn",5.99),
                          (m["metrics"]["support"]["scenarios"][-1],"open_states",1)):
        original=obj[field]
        obj[field]=bad
        with pytest.raises(ValueError,match="gates"):
            proof.qualification(key,m,occ,raw)
        obj[field]=original
    proof.qualification(key,m,occ,raw)
