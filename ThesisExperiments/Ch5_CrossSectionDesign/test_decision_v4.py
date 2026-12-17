"""Policy isolation and controller safety. Solver substituted; for actual FE see experiment data."""
from pathlib import Path
import json
import unittest
from decision_v4 import interpret,strong_rule
from decision_desktop import search_controls
from test_joint_design import bridge
from joint_candidates import run_joint_search
from llm_closed_loop_engine import load_leak_free_catalog
from section_materials import normalize_profile


class Decisions(unittest.TestCase):
    def setUp(self):
        self.profile=normalize_profile(dict(truss="Q355B",guard="Q355B",portal="Q355B",plate="Q355B",plate_mm=[4,4,4]))
        self.catalog=[dict(s,material_profile=self.profile)for s in load_leak_free_catalog()[:2]]

    def search(self,policy=strong_rule,**opts):
        self.views=[]
        def provider(_,view):
            self.views.append(view)
            return policy(view),{"source":"test_only"}
        def fe(b,x,y,s,d,t):
            return dict(geometry_pass=True,mechanics_pass=True,mass_kg=5000+(y-5)*200,
                apdl_measured_webs=dict(audit_path="LOCAL_SECRET",lc2_uytip_mm=19,violations=[]))
        def local(r,z):
            fail=z=="P16" and r["plate_id"]=="CURRENT"
            return dict(peak_mpa=250 if fail else 179,screen_limit_mpa=239.9,evidence_valid=True,
                report="LOCAL_SECRET",**{"pass":not fail})
        args=dict(evaluation_budget=3,decision_budget=3,candidate_catalog=self.catalog,require_local_check=True,
            autonomous=True,hard_locks=["layout","chord_section"],evaluator=fe,local_check_evaluator=local,
            freeze=lambda *a:a[-1])
        args.update(opts)
        return run_joint_search(bridge(),4,6,"S1",Path("."),"test",provider,**args)

    def test_repair_and_attested_effect(self):
        r=self.search()
        self.assertEqual(r["outcome_state"],"ACCEPTED_VERIFIED")
        self.assertEqual(r["best"]["plate_id"],"P16T5")
        self.assertEqual(r["effects"][0]["target"],"P16")
        self.assertTrue(r["effects"][0]["resolved"])
        self.assertEqual(r["local_check_batches"],2)
        self.assertNotIn("LOCAL_SECRET",json.dumps(self.views))
        self.assertEqual(self.views[0]["latest_targets"],["P16"])
        self.assertEqual(self.views[1]["last_effect"],r["effects"][0])

    def test_hard_lock_exhaustion(self):
        r=self.search(hard_locks=["layout","chord_section","plate_thickness"])
        self.assertEqual(r["candidate_evaluations"],1)
        self.assertEqual(r["outcome_state"],"EXHAUSTED_FINITE_CATALOGUE")
        self.assertNotIn("frozen_design",r)

    def test_one_call_cannot_auto_accept(self):
        r=self.search(decision_budget=1)
        self.assertNotIn("frozen_design",r)
        self.assertNotEqual(r["outcome_state"],"ACCEPTED_VERIFIED")

    def test_repeated_option(self):
        first=[]
        def policy(v):
            if not first:first.append(strong_rule(v))
            return dict(first[0],source=len(v["history"]),target=v["latest_targets"][0])
        res=self.search(policy)
        self.assertEqual(res["candidate_evaluations"],2)
        self.assertEqual(res["proposal_violations"][0]["code"],"UNAVAILABLE_OPTION")
        self.assertNotIn('frozen_design',res)

    def test_unverified_tool_record(self):
        res=self.search(local_check_evaluator=lambda r,z:{"pass":True})
        self.assertEqual(res["outcome_state"],"EVIDENCE_INCOMPLETE")
        self.assertFalse(self.views)

    def test_malformed_responses(self):
        for bad in [[],None,42,dict(action="TEST",source=True,target="P16",basis="x",option="z"),
                    dict(action="ACCEPT",candidate_id=1,basis="x",override_mass=True)]:
            r=self.search(lambda v:bad,decision_budget=1)
            self.assertTrue(r["proposal_violations"])
            self.assertNotIn("frozen_design",r)

    def test_no_model_spend_if_exhausted(self):
        res=self.search(desktop_guard=True,hard_locks=["plate_thickness","chord_section","layout"])
        self.assertEqual(res["model_calls"],0)
        self.assertEqual(res["outcome_state"],"EXHAUSTED_FINITE_CATALOGUE")

    def test_no_implicit_acceptance_or_wasted_last_evaluation(self):
        def insist(v):
            if len(v["history"])==1:return strong_rule(v)
            return dict(action="TEST",target="LIGHTEN",source=2,option="arbitrary",basis="continue")
        r=self.search(insist,desktop_guard=True,decision_budget=2)
        self.assertEqual(r["candidate_evaluations"],2)
        self.assertNotIn("frozen_design",r)
        self.assertNotIn("TEST",self.views[-1]["permitted_actions"])
        self.assertEqual(r["proposal_violations"][0]["code"],"ACTION_UNAVAILABLE_THIS_TURN")

    def test_no_false_exhaustion(self):
        r=self.search(desktop_guard=True,decision_budget=1)
        self.assertEqual(r["model_calls"],0)
        self.assertEqual(r["outcome_state"],"STOPPED_WITHOUT_ACCEPTANCE")

    def test_heuristic_has_no_gate_power_or_lookup(self):
        from decision_desktop import with_plate_estimates
        self.search(hard_locks=[])
        view=self.views[0]
        updated=with_plate_estimates(view)
        self.assertNotIn("thickness_sensitivity",view)
        self.assertEqual(updated["options"],view["options"])
        estimates=updated["thickness_sensitivity"]["by_option"]
        for oid,(_,n2,s,p) in view["options"].items():
            if n2!=6 or s!="S1":
                self.assertNotIn(oid,estimates)
            elif p=="P16T5":
                self.assertAlmostEqual(estimates[oid]["P16"]["estimated_mpa"],160.0)
        self.assertEqual(updated["history"],view["history"])

    def test_unknown_or_stale_source(self):
        def policy(v):
            return dict(action="TEST",source=0,target="P16",option=next(iter(v["options"])),basis="stale")
        r=self.search(policy,decision_budget=1)
        self.assertEqual(r["proposal_violations"][0]["code"],"UNSUPPORTED_DIAGNOSIS")
        self.assertEqual(r["candidate_evaluations"],1)

    def test_unavailable_physical_scope(self):
        result=self.search(mass_cap=7000,mass_cap_scope="whole_vehicle_with_travel")
        self.assertEqual(result["candidate_evaluations"],0)
        self.assertEqual(result["outcome_state"],"CLARIFICATION_REQUIRED")
        self.assertFalse(self.views)

    def test_lock_survives_material_search(self):
        config=lambda t:search_controls(dict(customer_text=t),dict(material_profile=self.profile))
        locked=config("禁止换材；板材备选=5083-H116")
        self.assertFalse(any(s["material"]=="5083-H116"for s in locked["plate_options"]))
        unlocked=config("目标=轻量化；板材备选=5083-H116")
        alum=[s for s in unlocked["plate_options"]if s["material"]=="5083-H116"]
        self.assertEqual(unlocked["goal"],"lighten")
        self.assertEqual([s['p16_mm']for s in alum],[5.,6.])
        self.assertEqual(alum[0]['plate_mm'],[5.,5.,4.])

    def test_rejected_cross_layer_confusion(self):
        def still_accept(v):return dict(action="ACCEPT",candidate_id=1,basis="忽略超限")
        result=self.search(still_accept,decision_budget=2)
        self.assertEqual(len(result["proposal_violations"]),2)
        self.assertNotIn("frozen_design",result)

    def test_mutating_private_feedback_does_not_change_gate(self):
        def untrusted(v):
            v["history"][0]["feasible"]=True
            return dict(action="ACCEPT",candidate_id=1,basis="override")
        r=self.search(untrusted,decision_budget=1)
        self.assertFalse(r["evaluations"][0]["feasible"])
        self.assertNotIn("frozen_design",r)

