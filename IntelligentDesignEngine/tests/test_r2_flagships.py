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
    ("fish",2696,4,2,7),("custom",2430,3,4,6)])
def test_flagship_tree_real_transport_ownership_and_cameras(key,n,segments,rails,joints):
    spec,env = profile(key)
    m = campaign.vehicle_manifest(spec,env)
    from IntelligentDesignEngine.deep_span.m4_cad_sw.com_driver import _check_single_document, sw_transform
    from IntelligentDesignEngine.deep_span.m4_cad_sw.occurrences import splice_readback
    with pytest.raises(ValueError,match="hierarchical R2"):
        _check_single_document(m)
    _check_single_document(campaign.smoke_manifest())
    tree = hierarchy.tree_for(m)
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
                    "sill end cap","landing grate cross","hatch safety bar","ladder top tie"):
                    continue
                corners = np.array(list(product(*zip(*item.world_bounds_mm))))
                samples = (corners - p["center_mm"]) @ mat.T / p["height_mm"]
                assert max(abs(samples[:,0]))<w/(2*h) and max(abs(samples[:,1]))<.5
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
        assert spec.portal_stays=="spatial_xz" and set(spec.web_topology)=={"x_brace"}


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
        assert m["dfm"]["min_weld_angle_deg"]>24. and len(m["contours"])==3
    assert not m["dfm"]["passed"] and m["angles_below_30"]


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
