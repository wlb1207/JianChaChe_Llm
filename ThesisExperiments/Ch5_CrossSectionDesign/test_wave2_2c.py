"""Portable 2C contract checks. No SW or MAPDL launch."""
import copy
import json
import math
from pathlib import Path
import unittest

import blindzone
from bridge_design import SPECS, solve
from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
import design_space_contract as space
from design_contract import normalize_design, design_hash
import dynamic_case_registry as reg
from interference_diff import diff
from load_cases import evaluate_layers
from mass_accounts import cad_ledger, reconcile
from portal_interface import offset_for, plan
from section_library import library, section_screen, strong_axis
from section_materials import material_limits, normalize_profile
from wave2c_native import design_for, DOCS


class ResearchDomain(unittest.TestCase):
    def test_arm_protocol_does_not_imply_acceptance(self):
        self.assertTrue(space.native_trial(4,7,0.)["supplementary_pattern"])
        self.assertTrue(space.native_trial(6,5,0.)["supplementary_pattern"])
        self.assertTrue(space.native_trial(4,5,-150.,75.,save_floating=True)["save_floating"])
        for args in ((4,5,-151.),(4,5,150.1),(6,7,0.)):
            with self.assertRaises(ValueError):
                space.native_trial(*args)
        with self.assertRaises(ValueError):
            space.native_trial(4,5,0.,save_floating=True)

    def test_51_includes_four_joint_witnesses(self):
        rows=json.loads((DOCS/"wave2_2b_sw_blindzone.json").read_bytes())["replay_212"]["blindzone_rows"]
        self.assertEqual(len(rows),111)
        report=blindzone.reconcile_hits(rows)
        q=report["reconciliation"]
        self.assertEqual((q["first_hit_total"],q["independent_union"],q["flat_at_100_first"],
                          q["flat_walkway_first"]),(51,47,42,0))
        self.assertEqual(q["additional_joint_cases"],["B07","B19","B31","B43"])
        for row in rows:
            if row["name"] in q["additional_joint_cases"]:
                self.assertEqual(row["first"],"flat_extended_arm")
                c=row["attempts"][row["first"]]["candidate"]
                self.assertGreater(abs(c["arm_delta_mm"]),100.)
                self.assertNotEqual(c["custom_outer_flat_mm"],0.)
                self.assertFalse(row["flat_only"]["hit"] or row["walkway_only"]["hit"])

    def test_concept_cannot_use_measured_bearing(self):
        d=design_for("G04_4200")
        self.assertTrue(space.mapping_review(d)["apdl_concept_passed"])
        with self.assertRaises(ValueError):
            reg.register_case(d,"refused","refused",research_concept=True,dry_run=False,p16_mode="bearing")
        with self.assertRaises(ValueError):
            normalize_design(dict(d,portal7_offset_mm=20.))

    def test_library_and_search(self):
        table=library()
        self.assertEqual((min(r[0] for r in table.values()),max(r[1] for r in table.values())),(40.,200.))
        self.assertTrue(set(table)<=SPECS.keys())
        for dims in table.values():
            self.assertEqual(space.validate_section(dims),dims)
        bridge=design_for("H100")["bridge"]
        for flag in (True,False):
            r=solve(dict(bridge=bridge,options=dict(spec="RHS-80x100x6",link_portal7=flag,n1=4,n2=5,arm_mm=0)))
            if flag:
                self.assertEqual(r["selected"]["design"]["portal7_offset_mm"],20.)
                self.assertEqual(r["mapping"]["portal7_gap_mm"],5.)
            else:
                self.assertIn("PORTAL7_OFFSET_REQUIRED",[v["code"] for v in r["nearest"]["errors"]])
        self.assertFalse(space.mapping_review(normalize_design(dict(design_for("H100"),web_mm=5.001)))["cad_verified_domain"])

    def test_local_buckling_and_connections(self):
        d=section_screen((80.,100.,6.,5.,5.),offset_mm=20.)
        self.assertAlmostEqual(d["limit"],40.*math.sqrt(235./355.))
        self.assertEqual(d["portal7_gaps_mm"],[5.,25.])
        self.assertTrue(d["screen_passed"])
        self.assertIn("BOX_WALL_SLENDERNESS",section_screen((200,200,4,5,5))["reasons"])
        self.assertIn("PIN_EDGE_REVIEW",section_screen((70,70,5,5,5),bore_diameter_mm=88.)["reasons"])
        self.assertIn("INSUFFICIENT_FLAT_SEAT",section_screen((40,40,4,5,5))["reasons"])
        self.assertIn("WALL_BELOW_CARD_MINIMUM",section_screen((70,70,3,5,5))["reasons"])
        for w,h,t in ((10,40,5),(40,10,5),(5,5,3),(80,100,0)):
            with self.assertRaises(ValueError):
                section_screen((w,h,t,5,5))

    def test_joint_outside_ratio_is_independent_of_flat_wall_check(self):
        point=section_screen((120,200,6,5,5),offset_mm=120.)
        self.assertTrue(point["local_passed"])
        self.assertFalse(point["tubular_joint"]["ratio_passed"])
        self.assertIn("TUBE_JOINT_SLENDERNESS",point["search_blockers"])
        self.assertNotIn("BOX_WALL_SLENDERNESS",point["search_blockers"])
        self.assertAlmostEqual(point["tubular_joint"]["outside_ratio"],200./6.)
        review=section_screen((70,70,5,6,5))
        self.assertEqual(review["tubular_joint"]["direct_weld_review"],["CHORD_THINNER_THAN_WEB"])
        self.assertIn("CHORD_THINNER_THAN_WEB",review["search_blockers"])
        self.assertFalse(review["screen_passed"])
        self.assertTrue(review["tubular_joint"]["ratio_passed"])
        alum=section_screen((80,85,5,5,5),design_for("AlH85")["material_profile"])
        self.assertIsNone(alum["tubular_joint"]["ratio_passed"])

    def test_shifted_datum_and_physical_mass(self):
        self.assertEqual([offset_for(x) for x in (70.,85.,100.,200.)],[0.,0.,20.,120.])
        d=design_for("H100")
        self.assertNotEqual(design_hash(d),design_hash(dict(d,portal7_offset_mm=0.)))
        with self.assertRaises(ValueError):
            normalize_design(dict(d,portal7_offset_mm=15.))
        settings=reg._params(d,reg.OPTIONS,None)
        macro,meta=render_apdl_macro(settings)
        self.assertTrue(strong_axis(macro))
        self.assertFalse(strong_axis(macro.replace("UPPER_H,UPPER_B","UPPER_B,UPPER_H")))
        self.assertEqual(meta["portal7"]["supports_mm"],[[x,-20.,z] for z in (0.,1350.) for x in (1177.5,5377.5)])
        self.assertEqual(sum(t.startswith("E,PI") for t in macro.splitlines()),4)
        self.assertIn("ET,4,MASS21",macro)
        self.assertIn("R,27,0,0,0,0,0,0",macro)
        self.assertEqual(sum(t.startswith("CERIG,PI") for t in macro.splitlines()),4)
        self.assertEqual(sum(t.startswith("E,PMN") for t in macro.splitlines()),4)
        self.assertAlmostEqual(4*meta["portal7"]["increment_kg_each"],12.5899773149)
        normal,unlinked=render_apdl_macro(reg._params(design_for("H85"),reg.OPTIONS,None))
        self.assertNotIn("CERIG,PI",normal)
        self.assertNotIn("portal7",unlinked)

    def test_zones_and_allowable_stresses(self):
        for code,guard,fy,mid,cant in (("Q355B","Q355B",355,800,400),("Q460D","Q355B",460,800,400),
                                        ("6061-T6","6061-T6",240,500,250)):
            profile=normalize_profile(dict(truss=code,guard=guard,plate="Q355B",portal="Q355B",plate_mm=[4,4,4]))
            limits=material_limits(profile)
            self.assertEqual(limits["zones"]["truss"]["yield_mpa"],fy)
            self.assertEqual(limits["factors"],{"A":1.48,"B":1.34,"C":1.22})
            self.assertEqual((limits["mid_divisor"],limits["cant_divisor"]),(mid,cant))
            p=ApdlDesignParams(4,5,material_profile=profile).resolved()
            self.assertAlmostEqual(p.truss_rho*1.e12,limits["zones"]["truss"]["density_kg_m3"])
            metrics=dict(l_span_mm=4200.,l_cant_mm=7500.,lc5_uymid_mm=2.,lc5_uytip_mm=5.,
                         lc2_uytip_mm=10.,lc2_usum_mm=12.,lc1_smain_mpa=1.,lc2_smain_mpa=2.,
                         lc3_smain_mpa=3.,lc4_smain_mpa=4.)
            proof=evaluate_layers(metrics,p)
            self.assertEqual(proof["static_stiffness"]["mid_limit_mm"],4200./mid)
            self.assertEqual(proof["static_stiffness"]["cant_limit_mm"],7500./cant)
            self.assertEqual(proof["stress_combinations"]["A"]["limit_mpa"],limits["zones"]["truss"]["allowable_mpa"]["A"])
            if code=="6061-T6":
                self.assertEqual(limits["zones"]["truss"]["haz_mpa"],120.)
                self.assertIsNone(section_screen((80,100,6,5,5),profile,offset_mm=20.)["local_passed"])
            with self.assertRaises(ValueError):
                normalize_profile(dict(profile,cards_sha256="0"*64))


    def test_strength_reference_keeps_historical_card_and_welded_aluminium_separate(self):
        from section_materials import strength_reference, material_cards
        cards=material_cards()
        for code,basis in (("Q355B",342.), ("Q460C",422.5), ("Q460D",422.5),
                           ("Q235B",235.), ("6061-T6",120.)):
            card=cards[code]
            old=copy.deepcopy(card)
            review=strength_reference(card)
            self.assertEqual(card,old)
            self.assertFalse(review["catalogue_overridden"] or review["engineering_release"])
            self.assertEqual(review["basis_mpa"],basis)
            self.assertAlmostEqual(review["allowable_mpa"]["B"],basis/1.34)
            self.assertEqual("Eq. (28)" in review["rule"],code in {"Q355B","Q460C","Q460D"})
        with self.assertRaises(ValueError):
            strength_reference(dict(cards["Q355B"],tensileStrengthMpa=0.))

    def test_manifest_reports_every_spec_and_only_renderable_points(self):
        from section_library import audit_catalog, catalog_manifest
        data=audit_catalog()
        search,apdl=catalog_manifest(data)
        self.assertEqual(search,space.SEARCH["catalogue"])
        self.assertEqual(apdl,space.APDL["catalogue"])
        self.assertEqual(set(search["ids"]),set(SPECS))
        self.assertEqual(len(search["ids"]),98)
        self.assertEqual(len(apdl["ids"]),43)
        self.assertEqual(len(apdl["also_screened"]),29)
        self.assertIn("SHS-100x100x4",apdl["ids"])
        self.assertNotIn("SHS-100x100x4",apdl["also_screened"])
        self.assertIn("RHS-80x100x6",apdl["ids"])
        self.assertNotIn("SHS-200x200x12",apdl["ids"])
        self.assertEqual(data["rows"]["SHS-200x200x12"]["reason"],"P12_STATION_REVIEW_REQUIRED")
        self.assertEqual(data["rows"]["SHS-40x40x3"]["reason"],"CHORD_GUARD_REQUIRED")
        self.assertFalse(apdl["real_solve_implied"])
        data["rows"][apdl["ids"][0]]["h_before_b"]=False
        with self.assertRaises(ValueError):
            catalog_manifest(data)

    def test_mixed_material_search_and_tower_seat(self):
        for case,expected in (("AlH85",69000.),("Q460CH85",206000.),("Q460H85",206000.)):
            d=design_for(case)
            opts=dict(spec_ids=["ENG-80x85x5"],material_profile=d["material_profile"],n1=4,n2=5,arm_mm=0)
            winner=solve(dict(bridge=d["bridge"],options=opts))["selected"]["design"]
            self.assertEqual(winner,d)
            p=reg._params(winner,reg.OPTIONS,None)
            macro,meta=render_apdl_macro(p)
            self.assertEqual(p.truss_e,expected)
            self.assertIn("DK_EX = 206000.000",macro)
            self.assertIn("MP,EX,3,DK_EX",macro)
            self.assertIn("TRUSS_E = %.2f"%expected,macro)
            self.assertEqual(meta["p16_roof"]["thickness_mm"],5.)
            self.assertAlmostEqual(meta["p16_roof"]["geometry"]["L"]["y_plate_mm"],7102.3,places=2)
            self.assertEqual(meta["p16_roof"]["section_motion"]["tower_dy_mm"],30.)
            self.assertEqual(meta["p16_roof"]["section_motion"]["seat_dy_mm"],22.5)
        custom=solve(dict(bridge=design_for("H100")["bridge"],options=dict(n1=4,n2=5,
                           arm_mm=0,chord_mm=[82.,96.,5.5],web_mm=5.,col70_mm=5.)))
        self.assertEqual(custom["selected"]["design"]["portal7_offset_mm"],16.)
        self.assertEqual(custom["selected"]["design"]["chord_mm"],[82.,96.,5.5])

    def test_flange_and_hanger_projection(self):
        d=section_screen((80.,100.,6.,5.,5.),offset_mm=20.)
        self.assertEqual(d["hanger_lateral_gap_mm"],[125.,123.257])
        self.assertAlmostEqual(d["hanger_edge_margin_mm"],29.)
        self.assertIn("PIN_EDGE_REVIEW",section_screen((80,85,5,5,5),hanger_bore_mm=135.)["reasons"])
        self.assertIn("HANGER_PROJECTION_REVIEW",section_screen((200,200,12,5,5),offset_mm=120.)["reasons"])
        for name in ("H100","N47H100"):
            p=reg._params(design_for(name),reg.OPTIONS,None)
            _,meta=render_apdl_macro(p)
            data=meta["p16_roof"]["section_motion"]["end_posts"]
            self.assertEqual(len(data["seat_axes_mm"]),8)
            self.assertEqual(data["length_mm"],1222.)
            for z in (0.,1350.):
                for sign in (1,-1):
                    ends=sorted(x for x,y,u in data["endpoints_mm"] if sign*(x-3277.5)>0 and u==z)
                    self.assertEqual(len(ends),2)
                    self.assertAlmostEqual(ends[1]-ends[0],1222.)
                    seats=[x for x,_,u in data["seat_axes_mm"] if u==z and sign*(x-3277.5)>0]
                    self.assertEqual(len(seats),2)
                    self.assertGreater(min(min(seats)-ends[0],ends[1]-max(seats)),95.)

    def test_same_height_distinct_offsets_and_frozen_design(self):
        from adaptive_layout import BridgeCrossSectionInput
        from joint_candidates import geometry_matrix
        from llm_closed_loop_engine import freeze_design_json
        from project_loads import candidate_params
        from unittest.mock import patch
        d=design_for("H100")
        bridge=BridgeCrossSectionInput(**d["bridge"])
        catalog=[dict(spec_id=key,portal7_offset_mm=off,**dict(zip(space.DIM_KEYS,(80,100,6,5,5))))
                 for key,off in [("control",0.),("linked",20.)]]
        for items in (catalog,catalog[::-1]):
            result=geometry_matrix(bridge,items,search_options={"n1":4,"n2":5})
            row,=result["candidates"]
            self.assertEqual(row["by_spec"]["linked"]["portal7_offset_mm"],20.)
            self.assertNotIn("portal7_offset_mm",row["by_spec"]["control"])
        with patch("design_contract.freeze_design",side_effect=lambda payload,folder:normalize_design(payload)):
            self.assertEqual(freeze_design_json(bridge,4,5,catalog[1]),d)
        self.assertEqual(candidate_params(4,5,catalog[1],20.,True).portal7_offset_mm,20.)


class Audit(unittest.TestCase):
    def test_hrec_walls_follow_outer_and_inner_projection(self):
        from wave2_geometry import archived_text,END_NODES,LEGACY_NODES
        for delta,wall in ((0.,5.),(75.,6.)):
            p=ApdlDesignParams(4,5,upper_b=80.,upper_h=85.,upper_t=5.,
                 lower_b=80.,lower_h=85.,lower_t=5.,web_t=wall,
                 inner_delta_mm=delta,measured_web_override=True,do_fatigue=0)
            command,meta=render_apdl_macro(p)
            self.assertEqual(meta["oblique_web_basis"],"HREC_projected_outer_and_inner_v2")
            self.assertTrue(strong_axis(command))
            lines=command.splitlines()
            expected={21:math.cos(math.radians(27)),22:math.cos(math.radians(12))}
            if delta:
                expected[23]=1./math.hypot(1.,.781771640551496*(1+delta/1050.)/1.53431323465237)
            for sec,co in expected.items():
                line=lines[lines.index(f"SECTYPE,{sec},BEAM,HREC")+1]
                w1,w2,t1,t2,t3,t4=map(float,line.split(",")[1:])
                self.assertAlmostEqual(w1,50.*co)
                self.assertAlmostEqual(w2,50.)
                self.assertAlmostEqual(w1-t1-t2,(50.-2*wall)*co)
                self.assertAlmostEqual(w2-t3-t4,50.-2*wall)
                self.assertAlmostEqual(w1*w2-(w1-t1-t2)*(w2-t3-t4),co*(50**2-(50.-2*wall)**2),places=5)
            historical=archived_text(command)
            self.assertIn(END_NODES,command)
            self.assertIn(LEGACY_NODES,historical)
            self.assertNotIn(LEGACY_NODES,command)
            if not delta:
                self.assertIn("SECDATA,44.550,50.000,5.000,5.000,4.455,4.455",historical)
            with self.assertRaises(ValueError):
                archived_text(historical)

    def test_independent_rst_check_detects_wall_swap_even_with_right_area(self):
        import numpy as np
        from fea_post_audit import beam_properties
        p=reg._params(design_for("H100"),reg.OPTIONS,None).resolved()
        mesh=dict(beams=np.array([[0,1,1,i] for i in (11,12,21,22)]),secs={})
        for k,values in ((11,(2016.,1960832.,2804992.)),(12,(2016.,1960832.,2804992.)),
                         (21,(801.90587177,273984.50618642,217514.27913732)),
                         (22,(880.33284069,300780.38723075,287778.47187646))):
            mesh["secs"][k]=np.zeros(14)
            mesh["secs"][k][[6,11,13]]=values
        self.assertTrue(all(x["passed"] for x in beam_properties(mesh,p).values()))
        for key,slot in ((11,13),(12,11),(21,6),(21,11),(22,13)):
            altered=copy.deepcopy(mesh)
            altered["secs"][key][slot]*=1.01
            self.assertFalse(beam_properties(altered,p,enforce=False)[str(key)]["passed"])
            with self.assertRaisesRegex(ValueError,"SEC"+str(key)):
                beam_properties(altered,p)

    def test_stair_contact_requires_seven_same_copy_surfaces(self):
        from build_parametric_apdl import frozen_p18_contact
        from unittest.mock import patch
        import hashlib
        names=["13-方管50×50×5-1200-86","20-下-方管70×70×5-1280-2",
               *(f"21-方管50×50×5-120-{i}" for i in range(1,6))]
        top=["DOCUMENT\tcopy/top/assembly.SLDASM",
             *("BODY\t桁架2-1/"+n+"\t0" for n in names),"COMPLETE\t1"]
        stair=["DOCUMENT\tcopy/member/stair.SLDASM",
               *("D\t18-花纹板-4×400×1200-1\t"+n+"\t0" for n in names),"COMPLETE\tcopy/member/stair.SLDASM"]
        def verify(tsv,other=top,forced=None):
            content="\n".join(tsv).encode("utf16")
            digest=hashlib.sha256(content).hexdigest()
            with patch.object(Path,"read_text",return_value="\n".join(other)),patch.object(Path,"read_bytes",return_value=content):
                return frozen_p18_contact("frozen/table.tsv",forced or digest)==digest
        self.assertTrue(verify(stair))
        for data in (stair[:-1],stair[:2]+stair[3:],stair[:-1]+[stair[2],stair[-1]],
                     [item.replace("\t0","\t0.011") for item in stair]):
            with self.assertRaises(ValueError):
                verify(data)
        for data in (top[:-1],top[:1]+top[2:],[item.replace("copy/","other/") for item in top]):
            with self.assertRaises(ValueError):
                verify(stair,data)
        with self.assertRaises(ValueError):
            verify(stair,forced="1"*64)

    def test_bound_witness_is_specific_to_material_geometry_and_files(self):
        from unittest.mock import patch
        spec=(80.,100.,6.,5.,5.)
        r=dict(copy="wave2_2c_20261218/unit",parameters=[4,5,0,0,*spec],
               portal7_offset_mm=20.,engineering_release=False,gauge_mm=4200.,
               identity_verified=True,material_profile=None)
        keys=("design","audit","saved","diff","mass","registration","rst","mass_accounts","assembly",
              "level1","level2","metrology","extremes","mass_bodies","measurement","readback","portal7","offset_diff")
        r.update({key+"_sha256":"b"*64 for key in keys})
        r["binding_sha256"]=space.record_digest(r)
        def check(**kwargs):
            return space.cad_record(4,5,0.,0.,spec,**kwargs)
        with patch.dict(space.CAD,verified=[r]):
            self.assertIs(check(offset=20.),r)
            self.assertIsNone(check())
            self.assertIsNone(check(offset=20.,profile=design_for("AlH85")["material_profile"]))
            for key in keys:
                with patch.dict(r,{key+"_sha256":"c"*64}):
                    self.assertIsNone(check(offset=20.))
                with patch.dict(r,{key+"_sha256":""}):
                    r["binding_sha256"]=space.record_digest(r)
                    self.assertIsNone(check(offset=20.))
            with patch.dict(r,engineering_release=True):
                r["binding_sha256"]=space.record_digest(r)
                self.assertIsNone(check(offset=20.))

    def test_historical_pairing_refuses_missing_or_moved_body(self):
        from legacy_mass_evidence import compare_bounds
        from unittest.mock import patch
        lines=["EXTREME\ttruss/foo\t1\t0\t1\t2","EXTREME\ttruss/foo\t1\t3\t4\t5"]
        original="\n".join(lines*3)
        def compare(other):
            with patch.object(Path,"read_text",side_effect=[original,other]):
                return compare_bounds(Path("before"),Path("after"))
        self.assertEqual(compare(original)["maximum_bound_difference_mm"],0.)
        for other in (original.replace("foo","bar"),lines[0],original.replace("\t4\t","\t4.01\t")):
            with self.assertRaises(RuntimeError):
                compare(other)

    def test_multiple_bodies_match_once_within_same_occurrence(self):
        from legacy_mass_evidence import compare_bounds
        from unittest.mock import patch
        def payload(rows):
            return "\n".join(f"EXTREME\t{name}\t{i}\t{x}\t1\t2" for name,i,x in rows for _ in range(6))
        def compare(other):
            original=[("a",0,0),("a",1,43.5),("b",0,5)]
            with patch.object(Path,"read_text",side_effect=[payload(original),payload(other)]):
                return compare_bounds(Path("before"),Path("after"))
        result=compare([("a",0,43.5),("a",1,0),("b",0,5)])
        self.assertEqual(result["body_count"],3)
        self.assertEqual(result["reindexed"][0]["after"],["1","0"])
        for other in ([("a",0,0),("a",1,0),("b",0,5)],[("a",0,5),("a",1,43.5),("b",0,0)]):
            with self.assertRaises(RuntimeError):
                compare(other)

    def test_material_readback_tracks_approved_plate_and_layout(self):
        from adaptive_layout import BridgeCrossSectionInput
        from joint_candidates import plate_choices,profile_for
        from dataclasses import replace
        d=design_for("Q460CH85")
        bridge=BridgeCrossSectionInput(**d["bridge"])
        spec=dict(spec_id="Q460",material_profile=d["material_profile"],
                  **dict(zip(space.DIM_KEYS,(80,85,5,5,5))))
        lookup=lambda s:space.material_witness(bridge,4,5,s)
        self.assertTrue(lookup(spec).endswith("/Q460CH85a"))
        for p in plate_choices(d["material_profile"]):
            self.assertEqual(bool(lookup(profile_for(spec,p))),p["plate_id"]=="CURRENT")
        self.assertIsNone(space.material_witness(bridge,4,7,spec))
        self.assertIsNone(space.material_witness(replace(bridge,rail_gauge_mm=4201),4,5,spec))
        self.assertIsNone(lookup(dict(spec,arm_delta_mm=10.)))
        self.assertIsNone(lookup(dict(spec,material_profile=design_for("Q460H85")["material_profile"])))

    def test_portal_minimum_distinct_from_design_margin(self):
        from design_status import suggestions
        action,=suggestions(dict(portal7_gap_mm=-15.),["PORTAL7_OFFSET_REQUIRED"])
        self.assertEqual((action["minimum_offset_mm"],action["design_offset_mm"]),(15.,20.))

    def test_material_database_and_parallel_plate_faces(self):
        from native_mass import plate_thickness,match_database
        from unittest.mock import patch
        from xml.etree.ElementTree import fromstring, ElementTree
        d=design_for("AlH85")
        fields=dict(EX=69.e9,NUXY=.33,DENS=2700,SIGYLD=240.e6,SIGXT=290.e6)
        from section_materials import material_cards
        fields["SIGXT"]=material_cards()["6061-T6"]["tensileStrengthMpa"]*1.e6
        def verify(properties):
            payload="".join(f'<{k} value="{v}"/>' for k,v in properties.items())
            xml=fromstring('<materials><material name="6061-T6"><physicalproperties>'+payload+
                           '</physicalproperties></material></materials>')
            with patch("native_mass.ET.parse",return_value=ElementTree(xml)):
                match_database(None,{"6061-T6"})
        verify(fields)
        for k in fields:
            with self.assertRaises(ValueError):
                verify(dict(fields,**{k:0.}))
        row=dict(name="桁架3-1/16-花纹板",flats=[[1,0,0,25,50000],[-1,0,0,-30,50000],[1,0,0,10,10000]])
        self.assertTrue(plate_thickness([row],d)[0]["ok"])
        row["flats"][1][3]=-29.97
        self.assertFalse(plate_thickness([row],d)[0]["ok"])

    def test_mass21_cannot_attach_to_auxiliary_beam_nodes(self):
        import numpy as np
        from fea_post_audit import mass_attachments,_ledger
        beam=np.array([[0]*10+[101,102,103,104]])
        def sample(ids):
            return dict(beams=beam,masses=np.array([[0,2,24]+[0]*7+[k] for k in ids]))
        self.assertEqual(mass_attachments(sample([101,102]))["24"]["off_beam"],[])
        self.assertEqual(mass_attachments(sample([101,104]))["24"]["off_beam"],[104])
        for ids in ([104],[102,102]):
            with self.assertRaisesRegex(ValueError,"MASS21"):
                _ledger(sample(ids),None)
        macro,_=render_apdl_macro(reg._params(design_for("N47H100"),reg.OPTIONS,None))
        self.assertIn("NSLE,S,POS,1\nNSLE,A,POS,2\nCM,ND_BEAM_ALL,NODE",macro)

    def test_rigid_support_rotation_cannot_be_omitted(self):
        import numpy as np
        from portal_fea import check_displacement
        vec=np.array([0.,20.,0.])
        pins=np.array([30,80])
        sample=np.array([[0.,0.,0.,0.,0.,.003],[-.06,0.,0.,0.,0.,.003]])
        q,=check_displacement([(30,80,vec)],pins,sample)
        self.assertAlmostEqual(q["max_translation_error_mm"],0.)
        sample[1,0]=0.
        with self.assertRaises(ValueError):
            check_displacement([(30,80,vec)],pins,sample)

    def test_renumbered_occurrences_require_explicit_one_to_one_trace(self):
        from interference_diff import align_occurrences
        old=[dict(pair=["A-1/chord-2","B-2/web-1"],vol_mm3=10)]
        shifted=[dict(pair=["B-4/web-3","A-3/chord-4"],vol_mm3=10)]
        ids={"B-4/web-3":"B-2/web-1","A-3/chord-4":"A-1/chord-2"}
        self.assertEqual(diff(old,shifted)["counts"]["added"],1)
        matched=align_occurrences(shifted,ids)
        self.assertEqual(diff(old,matched)["counts"]["retained"],1)
        self.assertEqual(shifted[0]["pair"][0],"B-4/web-3")
        for invalid in ({"B-4/web-3":"A-3/chord-4"},dict.fromkeys(ids,"A-1/chord-2")):
            with self.assertRaises(ValueError):
                align_occurrences(shifted,invalid)

    def test_mass_preserves_signed_residual(self):
        rows=[dict(name=name,volume_mm3=1.e6) for name in ("固定门架图总装配-1/7-型钢-1",
               "桁架1-1/34-方管-1","电机-1/驱动-1","平台-1/配重-1","平台-1/铭牌-1")]
        cad=cad_ledger(rows,design_for("H85"))
        self.assertAlmostEqual(cad["cad_total_kg"],39.25)
        self.assertAlmostEqual(cad["suspended_net_kg"],7.85)
        fe=dict(fea_kg=9.,by_section={"12":dict(domain="G2_LOWER",mass_kg=5.),
                 "R26":dict(domain="MASS21",mass_kg=1.),"31":dict(domain="SHELL181",mass_kg=3.)})
        q=reconcile(cad,fe)
        self.assertAlmostEqual(q["unmapped_residual_kg"],-1.15)
        self.assertFalse(q["residual_applied_to_fea"])
        self.assertLess(q["max_closure_error_kg"],1.e-8)
        with self.assertRaises(ValueError):
            reconcile(cad,dict(fe,fea_kg=10.))
        with self.assertRaises(ValueError):
            cad_ledger(rows+rows[:1],design_for("H85"))
        with self.assertRaises(ValueError):
            cad_ledger(rows,design_for("H85"),require_written=True)

    def test_ledger_rebuild_refuses_compensating_errors_and_duplicate_exclusions(self):
        from mass_accounts import study_accounts, validate_accounts
        from wave2c_evidence import DOC
        data=json.loads(DOC.read_bytes())
        ledgers=study_accounts(data)
        self.assertEqual(len(ledgers),12+data["archive"]["verified_cases"])
        self.assertEqual(sum(k.startswith("1") for k in ledgers),11)
        x=ledgers["2C/h100_axes"]
        self.assertAlmostEqual(x["unmapped_residual_kg"],46.985602,places=5)
        self.assertTrue(validate_accounts(x))
        for label in ("group","element","section","exclusion","load"):
            changed=copy.deepcopy(x)
            if label=="group":
                for family,delta in (("bearing_plates",1.),("chords",-1.)):
                    changed["by_group"][family]["residual_kg"]+=delta
            if label=="element":
                changed["by_element_kg"]["MASS21"]+=1.
                changed["by_element_kg"]["SHELL181"]-=1.
            if label=="section":
                changed["by_section"]["11"]["mass_kg"]+=1.
                changed["by_section"]["21"]["mass_kg"]-=1.
            if label=="exclusion":
                parts=changed["exclusions"]["external_portal"]
                parts[1]["name"]=parts[0]["name"]
            if label=="load":
                changed["residual_applied_to_fea"]=True
            with self.subTest(label=label), self.assertRaises(ValueError):
                validate_accounts(changed)

    def test_member_map_tracks_the_misnamed_transition_columns_in_sec18(self):
        from mass_accounts import instance_index, role_budget
        from wave2c_evidence import DOC
        report=json.loads(DOC.read_bytes())
        idx=instance_index(report)
        self.assertEqual(report["instance_accounts"],idx)
        self.assertEqual(len(idx["by_sha256"]),11)
        item=idx["cases"]["2C/h100_axes"]
        column=item["by_role"]["end_columns_70"]
        self.assertEqual(column["fe_sections"],["18"])
        self.assertAlmostEqual(column["cad_kg"],177.7554)
        self.assertAlmostEqual(column["residual_kg"],-6.93484858)
        self.assertNotIn("18",item["by_role"]["webs_posts_and_transverses"]["fe_sections"])
        rows=idx["by_sha256"][item["cad_sha256"]]
        self.assertEqual(len(rows),708)
        account=report["cases"]["H100"]["mass"]["accounting"]
        column_row=next(row for row in rows if "/32-筋板70" in row["file"])
        original=column_row.copy()
        for field,value in (("file","桁架2/其他筋板.SLDPRT"),("name",rows[0]["name"]),
                            ("density_kg_m3",2700.),("mass_kg",0.),("volume_mm3",0.)):
            column_row[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                role_budget(account,rows,idx["column_inventory"])
            column_row.update(original)

    def test_region_and_pair_multiplicities(self):
        def row(i,v,swap=False):
            pair=["桁架2-1/10-方管-1",f"桁架2-1/7-方管-{i}"]
            return dict(pair=pair[::-1] if swap else pair,vol_mm3=v)
        old=[row(1,3),row(1,9),row(2,7)]
        after=[row(1,12),row(1,3,True),row(3,7)]
        r=diff(old,after)
        self.assertEqual(r["counts"],dict(added=1,removed=1,changed=1,retained=1))
        self.assertEqual(r["distinct_pair_counts"],dict(added=1,removed=1,changed=1,retained=0))
        self.assertEqual(r["causes"]["repeated_interface_same_volume"],1)
        self.assertAlmostEqual(r["delta_mm3"],3.)
        self.assertEqual(len(r["groups"]),1)
        with self.assertRaises(ValueError):
            diff({"count":4,"all_pairs_vol":old},after)
        with self.assertRaises(ValueError):
            diff({"top20":old},after)
        with self.assertRaises(ValueError):
            diff(old,[row(1,float("nan"))])


class MainEntryTests(unittest.TestCase):
    def test_frozen_inputs_pass_eccentricity_and_cards_to_both_solvers(self):
        from envelope_solver import BridgeCrossSectionInput
        from project_loads import physical_spec, candidate_params
        from run_section_design import analysis_spec
        from variant_native import params_for, model_path
        from wave2c_native import ROOT
        from adaptive_layout import cad_blockers
        for case in ("Aminus","AminusS0","H85","H100","N47H100","Q460CH85","AlH85"):
            with self.subTest(case=case):
                d=design_for(case)
                br=BridgeCrossSectionInput(**d["bridge"])
                spec=physical_spec(br,d["n1"],d["n2"],analysis_spec(d))
                p=candidate_params(d["n1"],d["n2"],spec,br.rated_load_kn,True)
                self.assertEqual(p,params_for(d,True).resolved())
                self.assertEqual(p.portal7_offset_mm,d.get("portal7_offset_mm",0.))
                self.assertEqual(p.material_profile,d.get("material_profile"))
                self.assertEqual(model_path(d,"BI_entry").parent,ROOT)
                self.assertFalse(cad_blockers(d))
                self.assertTrue(space.mapping_review(d)["cad_verified_domain"])
        wrong=dict(design_for("N47H100"),web_mm=6.)
        self.assertFalse(space.mapping_review(wrong)["cad_verified_domain"])
        self.assertIn("PORTAL7_LINKAGE_READBACK_REQUIRED",cad_blockers(wrong))
        self.assertIn("PORTAL7_OFFSET_REQUIRED",cad_blockers(dict(design_for("H100"),portal7_offset_mm=0.)))

    def test_standard_negative_arm_uses_exact_main_entry_witness(self):
        from adaptive_layout import cad_blockers
        d=design_for("AminusS0")
        result=solve(dict(bridge=d["bridge"],options=dict(n1=4,n2=5,spec="S0",arm_delta_mm=-150)))
        self.assertEqual(result["selected"]["design"],d)
        self.assertEqual(result["selected"]["design_sha256"],design_hash(d))
        self.assertFalse(cad_blockers(d))
        self.assertEqual(result["mapping"]["cad_parameter_witness"],"wave2_2c_20261218/BI_AminusS0C")
        self.assertFalse(result["engineering_release"])
        self.assertTrue(result["mapping"]["section_screen"]["screen_passed"])
        older=design_for("Aminus")
        self.assertEqual(dict(d,web_mm=6.),older)
        self.assertEqual(space.mapping_review(older)["section_screen"]["search_blockers"],
                         ["CHORD_THINNER_THAN_WEB"])
        self.assertEqual(space.mapping_review(older)["cad_parameter_witness"],"wave2_2c_20261218/AminusB")
        for arm in (-149.99,-150.01,-151.):
            self.assertFalse(space.mapping_review(dict(d,arm_delta_mm=arm))["cad_verified_domain"])
        self.assertIsNone(space.cad_record(4,5,0.,-150.,(70,70,5,5.001,5)))

    def test_five_mm_gap_belongs_to_the_measured_shifted_layout(self):
        from adaptive_layout import adaptive_layout
        d=design_for("N47H100")
        opts=dict(spec_ids=["RHS-80x100x6"],hard_locks=["layout"],fixed_min_mm=5.)
        self.assertEqual(adaptive_layout(dict(opts,design=d))["selected"]["portal_reference_gap_mm"],5.)
        self.assertIsNone(adaptive_layout(dict(opts,design=d,fixed_min_mm=5.01))["selected"])
        self.assertIsNone(adaptive_layout(dict(opts,design=d,spec_ids=["RHS-80x100x5"]))["selected"])

    def test_explicit_joint_menu_enforces_cards_and_connection_limits(self):
        from closed_loop_runner import search_catalog
        from joint_candidates import run_joint_search, attach_desktop_geometry_reviews
        from envelope_solver import BridgeCrossSectionInput
        d=design_for("AlH85")
        catalog,initial=search_catalog(d,dict(spec_ids=["ENG-80x85x5","SHS-40x40x3","RHS-80x100x6"]))
        self.assertEqual(initial,"ENG-80x85x5")
        self.assertAlmostEqual(catalog[0]["chord_linear_mass_kg_m"],4.185)
        self.assertEqual(catalog[-1]["portal7_offset_mm"],20.)
        result=run_joint_search(BridgeCrossSectionInput(**d["bridge"]),4,5,initial,Path("."),"offline",
            self.fail,candidate_catalog=catalog,hard_locks=["layout"],replay_only=True)
        self.assertEqual(result["new_solver_runs"],0)
        self.assertIn("INSUFFICIENT_FLAT_SEAT",result["section_screen"]["exclusions"])
        view=dict(sections={r["spec_id"]:r for r in catalog})
        attach_desktop_geometry_reviews(view,result["geometry"]["candidates"],[])
        self.assertEqual(view["sections"]["RHS-80x100x6"]["linked_portal_projection_mm"]["fixed"],5.)
        for ids in (["SHS-40x40x3"],["bad"],[],["INITIAL","INITIAL"]):
            with self.assertRaises(ValueError):
                search_catalog(d,dict(spec_ids=ids))
        with self.assertRaises(ValueError):
            search_catalog(design_for("H100"),dict(link_portal7=False))

    def test_report_rejects_dropped_offsets_concept_promotion_and_mass_drift(self):
        from wave2c_evidence import DOC,check_summary
        report=json.loads(DOC.read_bytes())
        self.assertTrue(check_summary(report))
        for row,key,value in ((report["cases"]["G04_4200"],"cad_verified",True),
                (report["cases"]["H100"]["linkage"]["compatibility"],"checked",43),
                (report["cases"]["N47H100"]["mass"]["accounting"],"fea_kg",1.),
                (report["negative_arm_entry"],"selected","S1"),
                (report["archive"],"pending_at_verification",1)):
            before=row[key]
            row[key]=value
            with self.assertRaises(ValueError):
                check_summary(report)
            row[key]=before

    def test_physics_lock_and_both_reports_bind_current_inputs(self):
        import hashlib
        from wave2c_evidence import DOC,CONTRACT,verified_sources,validate_domain
        lock=json.loads((DOCS/"physics_convention_lock.json").read_bytes())
        self.assertEqual(lock["wave2_2c"]["convention_version"],"0A-2C")
        for batch in ("wave2_2b","wave2_2c"):
            item=lock[batch]
            for kind in ("report","evidence","contract"):
                path=DOCS.parent/item[kind] if kind=="contract" else DOCS/item[kind]
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),item[kind+"_sha256"])
            self.assertEqual(DOCS.parent/item["contract"],CONTRACT)
            self.assertFalse(item["engineering_release"])
        data=json.loads(DOC.read_bytes())
        # The sealed 2C working tree lives at the 2D base commit. Assert both
        # that tree and every active replacement without editing either 2C report.
        from wave2d_evidence import baseline_sources, DOC as CURRENT
        self.assertEqual(data["implementation_sha256"],baseline_sources())
        active=json.loads(CURRENT.read_bytes())["implementation_sha256"]
        self.assertEqual(verified_sources(),{name:active[name] for name in data["implementation_sha256"]})
        self.assertEqual(data["domain"],validate_domain(list(data["cases"].values())))
        self.assertEqual(lock["wave2_2c"]["domain"],data["domain"])
        self.assertEqual(lock["wave2_2c"]["archive"],data["archive"])
        self.assertEqual(lock["wave2_2c"]["evidence"],DOC.name)

    def test_corrected_domain_retains_each_original_analysis_and_rejects_substitution(self):
        from wave2c_evidence import DOC
        from unittest.mock import patch
        report=json.loads(DOC.read_bytes())
        for key,first in report["initial_cases"].items():
            row=report["cases"][key]
            self.assertTrue(row["response"]["section_check"]["projected_walls_verified"])
            self.assertFalse(first["response"]["section_check"]["projected_walls_verified"])
            ref=row["binding"]
            self.assertEqual(space.previous_analysis(ref),first["binding"])
            self.assertIn(ref,space.CAD["verified"])
            n1,n2,delta,arm,*dims=ref["parameters"]
            edited=copy.deepcopy(ref)
            edited["initial_analysis"]["rst_sha256"]=ref["rst_sha256"]
            edited["binding_sha256"]=space.record_digest(edited)
            with patch.dict(space.CAD,verified=[edited]):
                self.assertIsNone(space.cad_record(n1,n2,delta,arm,dims,ref["material_profile"],
                                                    offset=ref["portal7_offset_mm"]))
        self.assertNotIn(report["control_4x7_s0"]["binding"],space.CAD["verified"])
        self.assertEqual(report["cases"]["G04_4200"]["run"],"g04_flat1150")
        self.assertFalse(report["cases"]["G04_4200"]["response"]["section_check"]["projected_walls_verified"])

    def test_saved_model_path_requires_a_local_bound_design(self):
        from variant_native import bound_model, MODELS
        from wave2c_native import ROOT
        from design_contract import isolated_model
        self.assertTrue(isolated_model(ROOT/"BI_check"))
        self.assertFalse(isolated_model(ROOT))
        self.assertFalse(isolated_model(MODELS/"oem_span_v1"))
        for file in (ROOT/"BI_wrong"/"design.json",MODELS/"oem_span_v1"/"design.json",
                     ROOT/"BI_check"/"placement_evidence"/"design.json",ROOT/"BI_check"/"receipt.json"):
            with self.subTest(file=file), self.assertRaises(ValueError):
                bound_model("BI_check",dict(design_file=str(file),design_sha256="0"*64))

    def test_floating_trial_is_explicit_and_cannot_replace_a_domain_point(self):
        from wave2_native import design_for as old
        from variant_native import model_path, MODELS
        d=old("G4350")
        self.assertFalse(space.study_native(d))
        self.assertEqual(model_path(d,"BI_locked").parent,MODELS)
        self.assertTrue(space.native_trial(4,5,0.,d["fixed_span"]["inner_delta_mm"],save_floating=True)["save_floating"])
        self.assertTrue(space.study_native(old("N65")))
        self.assertTrue(space.study_native(old("N47")))
        with self.assertRaises(ValueError):
            space.native_trial(4,5,0.,0.,save_floating=True)


if __name__=="__main__":
    unittest.main()
