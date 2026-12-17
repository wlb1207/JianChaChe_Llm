"""Desktop decision safeguards. No network, solver or CAD processes."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from test_joint_design import bridge
from section_materials import normalize_profile
from llm_closed_loop_engine import load_leak_free_catalog
from decision_desktop import search_controls
from design_memory import (ProjectEvidence, ZONES, choose, patch_issues, target_layers,
                           proposal_conflict, recheck, check_memory_action)
from joint_candidates import run_joint_search


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.home=Path(self.dir.name)
        self.profile=normalize_profile(dict(truss="Q355B",portal="Q355B",guard="Q355B",
            plate="Q355B",plate_mm=[4,4,4]))
        self.spec=dict(load_leak_free_catalog()[1],material_profile=self.profile)
        self.store=ProjectEvidence(self.home,"a",bridge())

    def checks(self):
        return {key:dict(peak_mpa=145.3,screen_limit_mpa=145.3,evidence_valid=True, **{"pass":True})
                for key in ZONES}

    def test_threshold_and_false_pass(self):
        for zone in ZONES:
            v=self.checks()
            self.assertFalse(patch_issues(v))
            v[zone]["peak_mpa"]+=.000001
            self.assertIn("DATA_"+zone,patch_issues(v))
            v[zone]["pass"]=False
            self.assertEqual([zone],patch_issues(v))

    def test_missing_nan_card(self):
        for x in [None,0,-1,True,float("nan"),float("inf")]:
            v=self.checks();v["P11"]["peak_mpa"]=x
            self.assertIn("DATA_P11",patch_issues(v))
        self.assertTrue(patch_issues(self.checks(),limit=144))
        self.assertTrue(patch_issues({}))

    def test_changed_constraints(self):
        row=dict(local_checks=self.checks(),mass_kg=5850.01,mechanics_pass=True,geometry_pass=True)
        self.assertFalse(recheck(row,5851,"hard",ZONES))
        self.assertIn("MASS",recheck(row,5850,"hard",ZONES))
        self.assertFalse(row["feasible"])
        self.assertFalse(recheck(row,5851,"hard",ZONES))
        row["local_checks"]["P16"]["peak_mpa"]=151
        row["local_checks"]["P16"]["pass"]=False
        self.assertIn("P16",recheck(row,None,"none",ZONES))

    def test_project_scope(self):
        folder=self.store.folder
        for b in [bridge(4600),replace(bridge(),rated_load_kn=16),replace(bridge(),girder_height_mm=3500)]:
            self.assertNotEqual(folder,ProjectEvidence(self.home,"a",b).folder)
        for b in [replace(bridge(),girder_height_mm=3400.),replace(bridge(),min_clearance_mm=220)]:
            self.assertEqual(folder,ProjectEvidence(self.home,"a",b).folder)
        self.assertNotEqual(folder,ProjectEvidence(self.home,"b",bridge()).folder)
        self.assertRaises(ValueError,self.store.file,"../outside.json")

    def test_key_matches_physics_not_option_name(self):
        key=self.store.identity(4,5,self.spec)
        self.assertEqual(key,self.store.identity(4,5,dict(self.spec,spec_id="custom")))
        for change in [dict(chord_h_mm=85),dict(material_profile=dict(self.profile,p16_mm=5))]:
            self.assertNotEqual(key,self.store.identity(4,5,dict(self.spec,**change)))
        self.assertNotEqual(key,self.store.identity(4,6,self.spec))

    def test_tampered_index(self):
        self.store.folder.mkdir(parents=True)
        (self.store.folder/"record_wrong.json").write_text('{"identity":"forged"}')
        other=ProjectEvidence(self.home,"a",bridge())
        self.assertFalse(other.index)
        self.assertEqual(other.discarded,1)

    def test_action_mismatch(self):
        ids={"72a5bc43","1a1da121"}
        d=dict(action="TEST",option="72a5bc43",basis="优先测试尚未试算的 1a1da121。")
        self.assertTrue(proposal_conflict(d,ids))
        self.assertFalse(proposal_conflict(dict(d,basis="参考失败样本 1a1da121，改选 72a5bc43"),ids))
        self.assertFalse(proposal_conflict(dict(d,basis="试算 K3"),ids))

    def test_scope_of_ask_and_recommendation(self):
        v=dict(options={},decision_state=dict(accept_id=2),constraints={})
        self.assertTrue(check_memory_action(dict(action="ASK",basis="请提供登临资料"),v))
        self.assertIsNone(check_memory_action(dict(action="ASK",basis="需明确余量"),v))
        self.assertTrue(check_memory_action(dict(action="ACCEPT",candidate_id=1),v))
        self.assertIsNone(check_memory_action(dict(action="ACCEPT",candidate_id=2),v))

    def test_order(self):
        a=dict(candidate_id=1,mass_kg=5000,geometry_review=dict(min_clearance_mm=150),feasible=True,edit_count=3,baseline=True)
        b=dict(a,candidate_id=2,mass_kg=5100,geometry_review=dict(min_clearance_mm=250),edit_count=1,baseline=False)
        self.assertIs(choose([a,b]),a)
        self.assertIs(choose([a,b],objective="clearance"),b)
        self.assertIs(choose([a,b],objective="edits"),b)
        self.assertIsNone(choose([b,a],goal="lighten"))
        self.assertIsNone(choose([b],goal="lighten"))

    def test_design_layers(self):
        self.assertIn("PLATFORM_THICKNESS",target_layers(["P16"]))
        self.assertIn("LAYOUT",target_layers(["DEFLECTION"]))
        self.assertIn("SECTION",target_layers(["MASS"]))
        p=search_controls({},dict(material_profile=self.profile))["plate_options"]
        self.assertTrue(any(r["plate_mm"][1]==5 and r.get("p16_mm")==6 for r in p))

    def run_empty(self,**kw):
        def fail(*_):
            self.fail("Unexpected paid or solver call")
        return run_joint_search(bridge(),4,5,"S1",self.home,"dry",fail,candidate_catalog=[self.spec],
            autonomous=True,desktop_guard=True,evidence_store=self.store,evaluator=fail,
            freeze=fail,replay_only=True,**kw)

    def test_no_solver_on_replay_miss(self):
        result=self.run_empty()
        self.assertEqual(result["evidence_error"],"NO_EXACT_REPLAY_EVIDENCE")
        self.assertEqual(tuple(result["required_local_zones"]),ZONES)

    def test_landing_needs_real_evidence(self):
        self.assertEqual(self.run_empty(landing_required=True)["ask_field"],"landing")

    def test_fixed_interface_has_no_free_assumption(self):
        result=self.run_empty(fixed_min_mm=6,hard_locks=["layout"])
        self.assertEqual(result["outcome_state"],"NO_GEOMETRY_WITHIN_LOCKS")
        self.assertEqual(result["model_calls"],0)

if __name__=="__main__":
    unittest.main()
