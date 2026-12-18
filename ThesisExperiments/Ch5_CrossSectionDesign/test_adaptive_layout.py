"""Public desktop contract. No network, CAD mutation or solver launch in this suite."""
import copy, json, unittest
from adaptive_layout import adaptive_layout, cad_blockers, component_schedule
from design_contract import design_hash, native_datum_review
from build_parametric_apdl import StairMapping


def request(**changes):
    bridge=dict(name='section-regression',bottom_width_mm=7400,web_top_width_mm=11000,
        deck_total_width_mm=16420,girder_height_mm=3400,
        wing_root_thick_mm=450,wing_tip_thick_mm=250,is_streamlined_box=False,
        nose_tip_height_mm=None,rail_mode="fixed",rail_gauge_mm=4200,
        walkway_to_soffit_mm=2000,rated_load_kn=15,
        inspection_targets=['soffit','web','wing_soffit'],
        min_clearance_mm=150., max_reach_mm=3300.)
    bridge.update(changes)
    return dict(design=dict(schema=2,n1=4,n2=5,chord_mm=[70,70,5],
        material="Q355B",web_mm=5,col70_mm=5,bridge=bridge,
        material_profile=dict(truss="Q355B",portal="Q355B",guard="Q355B",plate="Q355B",
            plate_mm=[4,4,4],p16_mm=None)))


class SectionTests(unittest.TestCase):
    def solve(self,req,expected):
        original=copy.deepcopy(req)
        r=adaptive_layout(req)
        self.assertEqual(req,original)
        self.assertEqual(r["status"],expected,r["message"])
        json.dumps(r,allow_nan=False)
        self.assertFalse(r["whole_vehicle_verified"])
        if r["design"]:
            plan=r["component_schedule"]
            self.assertEqual(r["design_sha256"],design_hash(r["design"]))
            self.assertEqual(r["design_sha256"],plan["design_sha256"])
            self.assertTrue(plan["final_checks_require_apdl"])
            self.assertEqual(bool(cad_blockers(r["design"])),expected=="ANALYSIS_ONLY")
            self.assertEqual(plan["native_blockers"],r["selected"]["cad_blockers"])
            self.assertEqual(r["selected"]["boarding_review"]["status"],"PENDING")
        else:
            self.assertIsNone(r["selected"])
        return r

    def test_multiple_heights(self):
        b=self.solve(request(),"MODEL_CANDIDATE")
        c=b["selected"]
        self.assertEqual((4,5,"S1"),(c["n1"],c["n2"],c["spec_id"]))
        self.assertEqual(b["component_schedule"]["legacy_pi_gp_scope"],"REFERENCE_ONLY")
        self.assertAlmostEqual(b["component_schedule"]["apdl_cantilever_mm"],7258.60)
        self.assertEqual(b["auto_pairs"],9)
        self.assertEqual(len(b["by_height"]),4)
        self.assertGreaterEqual(c["min_clearance_mm"],150.)
        self.assertLessEqual(c["worst_reach_mm"],3300.)

    def test_variant_and_plate(self):
        b=self.solve(request(deck_total_width_mm=16440),"MODEL_CANDIDATE")
        p=b["component_schedule"]
        self.assertEqual((4,6),(p["n1"],p["n2"]))
        self.assertAlmostEqual(p["apdl_cantilever_mm"],8294.45)
        self.assertLess(b['selected']['boarding_review']['radial_margin_mm'],0)
        self.assertEqual(p["legacy_pi_gp_scope"],"OUTSIDE_FIXED_TEMPLATE")
        q=request()
        q["design"]["material_profile"]["plate_mm"]=[4,5,4]
        self.assertIn("PLATE_NOT_MAPPED",self.solve(q,"ANALYSIS_ONLY")['selected']['cad_blockers'])
        q["design"]["material_profile"].update(plate_mm=[4,4,4],p16_mm=5)
        p=self.solve(q,"MODEL_CANDIDATE")["component_schedule"]
        self.assertEqual(p["floor_thickness_mm"]["P16"],5)
        self.assertEqual(p["legacy_pi_gp_scope"],"OUTSIDE_FIXED_TEMPLATE")

    def test_rail(self):
        p=self.solve(request(rail_gauge_mm=4600),"MODEL_CANDIDATE")["component_schedule"]
        self.assertEqual(p["rail_bays_mm"],[1050,1250,1250,1050])
        self.assertEqual(p["rail_centers_s_mm"],[-2300,2300])
        self.assertEqual(p["inner_delta_mm"],200.0)
        self.assertEqual(p["legacy_pi_gp_scope"],"OUTSIDE_FIXED_TEMPLATE")
        p44=self.solve(request(rail_gauge_mm=4400),"MODEL_CANDIDATE")["component_schedule"]
        self.assertEqual(p44["rail_bays_mm"],[1050,1150,1150,1050])
        self.assertEqual(p44["inner_delta_mm"],100.0)
        p40=self.solve(request(rail_gauge_mm=4000),"MODEL_CANDIDATE")["component_schedule"]
        self.assertEqual(p40["rail_bays_mm"],[1050,950,950,1050])
        self.assertEqual(p40["inner_delta_mm"],-100.0)
        p435=self.solve(request(rail_gauge_mm=4350),"MODEL_CANDIDATE")["component_schedule"]
        self.assertEqual(p435["rail_bays_mm"],[1050,1125,1125,1050])
        r=self.solve(request(rail_gauge_mm=4200.5),"MODEL_CANDIDATE")
        self.assertEqual(r["component_schedule"]["rail_target_mm"],4200.5)
        self.assertEqual(r["component_schedule"]["inner_delta_mm"],.25)
        self.assertEqual(r["component_schedule"]["rail_generated_mm"],4200.5)
        self.assertNotIn("GAUGE_CONFIRMATION",r["selected"]["cad_blockers"])
        self.solve(request(rail_gauge_mm=2200),"INFEASIBLE_IN_TEMPLATE")
        self.solve(request(rail_mode="free"),"INPUT_INCOMPLETE")

    def test_non_diagonal(self):
        a=self.solve(request(rail_mode='free',rail_gauge_mm=None,bottom_width_mm=6400,
            web_top_width_mm=9300,deck_total_width_mm=14300,girder_height_mm=3100),"MODEL_CANDIDATE")
        p=a["component_schedule"]
        self.assertEqual((4,4),(p["n1"],p["n2"]))
        self.assertIsNone(p["rail_target_mm"])
        self.assertAlmostEqual(p["rail_generated_mm"],4200)
        self.assertEqual(p["stair_intervals"],7)
        self.assertAlmostEqual(p["stair_pitch_mm"],(5095.467-1220)/7)

    def test_projection_compatible_outline(self):
        denied=self.solve(request(web_top_width_mm=7400),"INFEASIBLE_IN_TEMPLATE")
        self.assertIn("web",denied["message"])
        r=self.solve(request(web_top_width_mm=7400,inspection_targets=["soffit"]),"MODEL_CANDIDATE")
        self.solve(request(web_top_width_mm=None,is_streamlined_box=True,nose_tip_height_mm=3400),"MODEL_CANDIDATE")
        self.solve(request(web_top_width_mm=16420,wing_tip_thick_mm=450,inspection_targets=["web"]),"MODEL_CANDIDATE")
        self.assertEqual(r["bridge_half_mm"][1][0],r["bridge_half_mm"][2][0])
        self.solve(request(web_top_width_mm=7399),"OUT_OF_SCOPE")
        self.assertIn("OUTLINE_NOT_VERIFIED",cad_blockers(request(web_top_width_mm=7399)['design']))
        self.solve(request(web_top_width_mm=16420,wing_tip_thick_mm=450),"INPUT_INCOMPLETE")
        self.solve(request(web_top_width_mm=16420),"INPUT_INCOMPLETE")
        self.solve(request(web_top_width_mm=None,is_streamlined_box=True,
                           bottom_width_mm=16420,nose_tip_height_mm=3200),"INPUT_INCOMPLETE")

    def test_input(self):
        for k,v in [('wing_root_thick_mm',None),('wing_tip_thick_mm',0),('web_top_width_mm',None),
                    ('inspection_targets',[]),('nose_tip_height_mm',22),('rated_load_kn','15'),
                    ('rail_gauge_mm',None),('min_clearance_mm',float('inf')),('max_reach_mm',False)]:
            with self.subTest(field=k):self.solve(request(**{k:v}),"INPUT_INCOMPLETE")
        self.solve(dict(request(),assumed_fields=["wing_tip_thick_mm"]),"INPUT_INCOMPLETE")
        self.solve(request(BottomWidthMm=7200),"INPUT_INCOMPLETE")
        self.solve(request(hanging_angle=20),"INPUT_INCOMPLETE")
        self.solve(dict(request(),section_type="asymmetric"),"OUT_OF_SCOPE")
        self.solve(dict(request(),landing_required=True),"CLARIFICATION_REQUIRED")
        self.solve(dict(request(),mass_cap=5000),"CLARIFICATION_REQUIRED")
        b=self.solve(dict(request(),mass_cap=5000,mass_cap_scope='suspended_model'),"MODEL_CANDIDATE")
        self.assertEqual(b["mass_review"],"FE_REQUIRED")
        self.assertEqual(b["design"]["bridge"]["rated_load_kn"],15.)
        self.solve(request(web_top_width_mm=None,is_streamlined_box=True,nose_tip_height_mm=2400,
            bottom_width_mm=18000,deck_total_width_mm=28000,girder_height_mm=3000),"INFEASIBLE_IN_TEMPLATE")

    def test_locks(self):
        self.solve(dict(request(),locked_n2=4),"LOCK_CONFLICT")
        self.solve(dict(request(),locked_n1=3),"LOCK_CONFLICT")
        self.solve(dict(request(),locked_n1=True),"INPUT_INCOMPLETE")
        self.solve(dict(request(),locked_original_plate="5083-H116"),"LOCK_CONFLICT")
        b=self.solve(dict(request(),hard_locks=['chord_section']),"MODEL_CANDIDATE")
        self.assertTrue(all(r["chord_mm"]==[70,70,5] for r in b["candidates"]))
        self.assertEqual(b["selected"]["n2"],6)
        self.solve(dict(request(),hard_locks=['chord_section','layout']),"LOCK_CONFLICT")

    def test_identity_and_residual_not_trusted(self):
        r=self.solve(dict(request(),hard_locks=["section"]),"MODEL_CANDIDATE")
        d=r["design"]
        stair=StairMapping(d["n1"],d["n2"],(70.,)*4)
        side=lambda i:dict(side=i,p13=dict(actual=list(stair.rungs())),p20=dict(actual=list(stair.transition_beams())))
        b=dict(source="NATIVE_ACTIVE_SOLID_EXTREMA",read_only=True,design_sha256=r["design_sha256"],
            feature_recheck=dict(red_errors=[],features_checked=5),body_count=2,parts_with_solids=2,
            active_instances=2,all_instances=3,suppressed_instances=["x"],portal_gauge_mm=4200,
            overall_width_mm=19000,overall_height_mm=9500,towers=[dict(sign=q,p16_mm=4) for q in (-1,1)],
            stair_to_apdl=[side(-1),side(1)])
        def verify():
            return native_datum_review(d,dict(native_datum_required=True,brep_metrology=b,instances=3))
        self.assertFalse(verify()["issues"])
        b["stair_to_apdl"][0]["p13"]["actual"][0]=(0,0)
        b["stair_to_apdl"][0]["p13"]["max_offset_mm"]=0
        self.assertIn("P13_CENTRES",verify()["issues"])
        b["portal_gauge_mm"]=4199.
        self.assertIn("NATIVE_RAIL_GAUGE",verify()["issues"])
        b["design_sha256"]="foreign"
        self.assertIn("REOPEN_DATUM_INCOMPLETE",verify()["issues"])
        self.assertTrue(native_datum_review(d,dict(native_datum_required=True))["issues"])

if __name__=="__main__": unittest.main()

