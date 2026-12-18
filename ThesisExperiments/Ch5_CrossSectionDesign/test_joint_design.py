"""Regressions for joint search. No network, CAD or solver required."""
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace,asdict
from unittest.mock import patch

from build_parametric_apdl import ApdlDesignParams,generate_apdl_macro
from envelope_solver_v2 import get_oem_panlong_reference_bridge
from design_contract import normalize_design,design_hash
from llm_closed_loop_engine import load_leak_free_catalog
from section_materials import normalize_profile
from joint_candidates import geometry_matrix,run_joint_search
from design_search import evaluate_candidate

def bridge(g=4200):
    return replace(get_oem_panlong_reference_bridge(),name="boundary",
        bottom_width_mm=7400,web_top_width_mm=11000,deck_total_width_mm=16420,
        girder_height_mm=3400,wing_root_thick_mm=450,wing_tip_thick_mm=250,
        walkway_to_soffit_mm=2000,rated_load_kn=15,rail_mode="fixed",rail_gauge_mm=g)

class JointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile=normalize_profile(dict(truss="Q355B",portal="Q355B",plate="Q355B",guard="Q355B",plate_mm=[4,4,4]))
        cls.catalog=[dict(item,material_profile=cls.profile) for item in load_leak_free_catalog()]

    def test_no_seed_pruning(self):
        old=geometry_matrix(bridge(),self.catalog,seed_only=True)
        full=geometry_matrix(bridge(),self.catalog)
        self.assertEqual((old["geometry_pair_count"],full["geometry_pair_count"]),(7,13))
        self.assertNotIn("S0",next(c for c in full["candidates"] if c["n2"]==5)["compatible_specs"])

    def test_gauge_support(self):
        self.assertGreater(geometry_matrix(bridge(4400),self.catalog)["geometry_pair_count"],0)
        self.assertGreater(geometry_matrix(bridge(4600),self.catalog)["geometry_pair_count"],0)
        self.assertGreater(geometry_matrix(bridge(4000),self.catalog)["geometry_pair_count"],0)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"t.mac"
            for n1, n2, delta, exp_bays in (
                (4, 5, 200.0, [1050.0, 1250.0, 1250.0, 1050.0]),
                (4, 5, 100.0, [1050.0, 1150.0, 1150.0, 1050.0]),
                (4, 5, -100.0, [1050.0, 950.0, 950.0, 1050.0]),
                (4, 6, 100.0, [1050.0, 1150.0, 1150.0, 1050.0]),
                (5, 5, -125.0, [1050.0, 925.0, 1050.0, 925.0, 1050.0]),
                (3, 5, 125.0, [1175.0, 1050.0, 1175.0]),
            ):
                p=ApdlDesignParams(n1=n1, n2=n2, inner_delta_mm=delta, measured_web_override=True)
                meta=generate_apdl_macro(p,path)
                self.assertAlmostEqual(meta["x_pin_r_mm"]-meta["x_pin_l_mm"], sum(exp_bays), places=4)
                self.assertEqual(meta["fixed_span"]["bays_mm"], exp_bays)
                self.assertIn("SECTYPE,23,BEAM,HREC", path.read_text(encoding="ascii"))
            # Out-of-bounds delta (>262.5 mm) or n1=2 with delta!=0 must still raise ValueError.
            self.assertRaises(ValueError, generate_apdl_macro, ApdlDesignParams(n1=4, n2=5, inner_delta_mm=300.0), path)
            self.assertRaises(ValueError, generate_apdl_macro, ApdlDesignParams(n1=2, n2=5, inner_delta_mm=50.0), path)

    def test_apdl_uses_compensation(self):
        def fake(n1,n2,spec,*args):
            self.assertEqual(spec["inner_delta_mm"],200)
            return dict(mass_suspended_kg=5300,source="test",overall_pass=True)
        with patch("design_search.evaluate_apdl_calibrated",side_effect=fake) as fn:
            evaluate_candidate(bridge(4600),4,5,self.catalog[0],Path("."),"test")
            self.assertEqual(fn.call_count,2)

    def test_hashes_and_native_platform(self):
        d=dict(schema=2,bridge=asdict(bridge(4600)),material="Q355B",material_profile=self.profile,n1=4,n2=5,chord_mm=[70,70,5],web_mm=5,col70_mm=5)
        p=normalize_profile(dict(self.profile,p16_mm=5))
        self.assertNotEqual(design_hash(d),design_hash(dict(d,material_profile=p)))
        self.assertRaises(ValueError,normalize_design,dict(d,inner_delta_mm=0))
        self.assertRaises(ValueError,normalize_profile,dict(p,p16_mm=-5))
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"t.mac"
            generate_apdl_macro(ApdlDesignParams(material_profile=p),path)
            text=path.read_text(encoding="ascii")
            self.assertIn("DK_TOP16\nSECDATA,5.000,3,0,5",text)
            self.assertIn("Z16_M = 690.0",text)
            self.assertIn("Z16_M = 675.0",text)
            self.assertLess(text.index("Z16_M = 675.0"), text.index("Z16_M = 690.0"))
            self.assertIn("Z16_M = 1350.0-Z16_M", text)
            self.assertIn("DK_LAND11\nSECDATA,T_PLATE_INC",text)

    def search(self,actions,**kw):
        def provider(cat,ctx):
            return actions.pop(0) if actions else dict(action="DECLARE_INFEASIBLE"),{}
        def fe(b,x,y,s,*args):
            return dict(mass_kg=5000+100*(y-5),geometry_pass=True,mechanics_pass=True)
        def check(r,z):
            return {"pass":z!="P16" or r["plate_id"]=="P16T5","evidence_valid":True}
        return run_joint_search(bridge(),4,6,"S0",Path("."),"fake",provider,
            candidate_catalog=self.catalog,evaluator=fe,local_check_evaluator=check,freeze=lambda *args:args[-1],
            evaluation_budget=2,**kw)

    def test_rejection_retry_and_selected_id(self):
        out=self.search([dict(action="PROPOSE_SPEC",spec_id="S0"),
             dict(action="PROPOSE_LAYOUT",n1=4,n2=5,spec_id="S0"),
             dict(action="PROPOSE_LAYOUT",n1=4,n2=5,spec_id="S1"),
             dict(action="ACCEPT_CANDIDATE",candidate_id=1),
             dict(action="ACCEPT_CANDIDATE",candidate_id=2)])
        self.assertEqual(len(out["proposal_violations"]),3)
        self.assertEqual(out["accepted_candidate_id"],2)
        self.assertEqual(out["best"]["n2"],5)

    def test_ambiguous_mass_and_whole_vehicle(self):
        for scope in ["unspecified","whole_vehicle_with_travel",None]:
            out=self.search([],mass_cap=6000,mass_cap_scope=scope)
            self.assertEqual(out["candidate_evaluations"],0)
            self.assertEqual(out["outcome_state"],"CLARIFICATION_REQUIRED")

    def test_unaccepted_never_frozen(self):
        out=self.search([dict(action="ACCEPT_CANDIDATE",candidate_id=1,spec_id="S6")])
        self.assertIsNotNone(out["best"])
        self.assertNotIn("frozen_design",out)

    def test_lock_across_actions(self):
        out=self.search([dict(action="PROPOSE_LAYOUT",n1=4,n2=5,spec_id="S1"),
             dict(action="PROPOSE_SPEC",spec_id="S0",plate_id="P16T5")],hard_locks=["chord_section","plate_thickness"])
        self.assertEqual(out["candidate_evaluations"],1)
        self.assertEqual(out["eligible_count"],1)

    def test_p16_cannot_borrow_other_cad(self):
        from design_contract import check_cad_evidence
        profile=normalize_profile(dict(self.profile,p16_mm=5))
        d=dict(schema=2,bridge=asdict(bridge()),material="Q355B",material_profile=profile,n1=4,n2=6,
               chord_mm=[70,70,5],web_mm=5,col70_mm=5)
        self.assertIn("P16_CAD_THICKNESS_UNVERIFIED",check_cad_evidence(d,{})["issues"])

    def test_bad_mass(self):
        self.assertRaises(ValueError,self.search,[],mass_cap=-1)

    def test_local_gate(self):
        out=self.search([dict(action="REQUEST_LOCAL_CHECK",candidate_id=1,target_zone="P16"),
             dict(action="ACCEPT_CANDIDATE",candidate_id=1),dict(action="PROPOSE_PLATE_MATERIAL",plate_id="P16T5"),
             dict(action="REQUEST_LOCAL_CHECK",candidate_id=2,target_zone="P16"),
             dict(action="ACCEPT_CANDIDATE",candidate_id=2)],require_local_check=True)
        self.assertEqual(out["frozen_design"]["material_profile"]["p16_mm"],5)
        self.assertEqual(out["local_check_batches"],2)
        self.assertFalse(out["evaluations"][0]["feasible"])
        self.assertEqual(len(out["proposal_violations"]),1)

