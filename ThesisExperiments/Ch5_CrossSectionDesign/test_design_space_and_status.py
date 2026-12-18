"""Offline 2A contracts. Only render command streams. Solver and CAD are forbidden."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
from hashlib import sha256

import design_space_contract as space
import design_status as level
import design_search
from adaptive_layout import adaptive_layout
from bridge_design import assess, solve
from design_contract import normalize_design
from dynamic_case_registry import register_case
from test_joint_design import bridge
from test_profile_lab import case

DOCS = Path(__file__).resolve().parents[2]/"docs"


def extreme():
    return dict(name="Test-2", bottom_width_mm=18000, web_top_width_mm=None,
                deck_total_width_mm=28000, girder_height_mm=3000, is_streamlined_box=True,
                nose_tip_height_mm=2400, rail_mode="fixed", rail_gauge_mm=4200,
                walkway_to_soffit_mm=2000, rated_load_kn=15, min_clearance_mm=150,
                max_reach_mm=3300, inspection_targets=["soffit","web","wing_soffit"])


def design(n1, n2, **kw):
    return normalize_design(dict(schema=2, bridge=dict(extreme(), rail_mode="free", rail_gauge_mm=None),
                                 n1=n1, n2=n2, chord_mm=[70,70,5], web_mm=5, col70_mm=5,
                                 material="Q355B", **kw))


class DesignSpaceTests(TestCase):
    def test_search_window_is_not_an_acceptance_rectangle(self):
        for a,b,state in ((1,1,level.MAPPING_REVIEW_REQUIRED), (6,7,"READY_FOR_APDL_ONLY"),
                          (8,8,level.MAPPING_REVIEW_REQUIRED), (5,7,"READY_FOR_APDL_ONLY"),
                          (6,6,"READY_FOR_APDL_ONLY"), (15,12,level.MAPPING_REVIEW_REQUIRED)):
            with self.subTest(pair=(a,b)):
                result=space.mapping_review(design(a,b))
                self.assertEqual(result["mapping_status"],state)
                self.assertFalse(result["cad_verified_domain"] or result["whole_vehicle_verified"])
        for a,b in ((6,5),(4,7)):
            witness=space.mapping_review(design(a,b))
            self.assertTrue(witness["cad_verified_domain"])
            self.assertFalse(witness["whole_vehicle_verified"])
            self.assertIn("FREE_RAIL_MOUNTING_REVIEW",witness["reason_codes"])
            neighbour=space.mapping_review(design(a,b,arm_delta_mm=10))
            self.assertEqual(neighbour["mapping_status"],"READY_FOR_APDL_ONLY")
            self.assertFalse(neighbour["cad_verified_domain"])
        self.assertEqual(list(space.window(dict(n1_range=[8,10]))[0]),[8,9,10])
        self.assertEqual(assess(dict(case(1),options=dict(n1=8,n2=8)))["status"],level.MAPPING_REVIEW_REQUIRED)

    def test_exact_readback_binding(self):
        self.assertTrue(space.cad_record(4,5,100,0,(70,70,5,5,5)))
        for delta,arm,dims in ((100,1,(70,70,5,5,5)), (100,0,(70,70,6,5,5)), (0,0,(70,70,5,5,5))):
            self.assertIsNone(space.cad_record(4,5,delta,arm,dims))
        self.assertTrue(all(row["identity_verified"] for row in space.CAD["verified"]))
        self.assertFalse(any(row["identity_verified"] for row in space.CONTRACT["native_readback_only"]))

    def test_arm_search_and_custom_shape(self):
        for arm in (-200,200):
            r=solve(dict(case(1),options=dict(arm_delta_mm=arm,chord_mm=[100,80,6])))
            self.assertEqual(r["selected"]["design"]["arm_delta_mm"],arm)
            self.assertTrue(r["mapping"]["apdl_geometry_passed"])
            self.assertIn("NATIVE_ARM_MAPPING_REQUIRED",r["reason_codes"])
            self.assertFalse(r["mapping"]["cad_verified_domain"])
        for dims in ([40,40,3],[80,100,6],[200,120,8],[220,90,7]):
            self.assertEqual(space.validate_section([*dims,5,5])[:3],tuple(dims))
        for dims in ([10,30,5],[50,60,-1],[60,60,float("nan")]):
            with self.assertRaises(ValueError):
                space.validate_section([*dims,5,5])

    def test_input_and_budget_are_not_infeasibility(self):
        for options in (dict(n1=True),dict(n1=0),dict(n2=1.5),dict(arm_mm=float("inf")),
                        dict(topology_tag="unknown"),dict(chord_mm=[60,60,30])):
            r=assess(dict(case(1),options=options))
            self.assertEqual(r["status"],level.INPUT_INCOMPLETE)
            self.assertFalse(r["physical_infeasibility_proved"])
        r=assess(dict(case(1),options=dict(n2_range=[1,1000000])))
        self.assertEqual(r["status"],level.BUDGET_EXHAUSTED)
        self.assertIsNone(r["nearest_candidate"])

    def test_unmapped_topology_never_requests_a_run_directory(self):
        with patch("dynamic_case_registry.batch_path") as create:
            for item in (design(8,8),design(4,5,arm_delta_mm=-300),design(4,5,topology_tag="custom_outer_flat")):
                with self.assertRaises(level.MappingRequired) as ctx:
                    register_case(item,"unused","unused",dry_run=True)
                self.assertEqual(ctx.exception.decision["status"],level.MAPPING_REVIEW_REQUIRED)
            create.assert_not_called()

    def test_free_rail_streamlined_and_pin_evidence(self):
        r=solve(case(3))
        self.assertEqual(r["geometry"]["kind"],"nose")
        self.assertIn("FREE_RAIL_MOUNTING_REVIEW",r["reason_codes"])
        self.assertLessEqual(r["selected"]["rail_mm"],r["request"]["bridge"]["bottom_width_mm"]-1200)
        positioned=solve(dict(case(3),options=dict(rail_mounting_x_mm=[-2625,2625])))
        self.assertEqual(positioned["selected"]["rail_mm"],5250)
        self.assertNotIn("FREE_RAIL_MOUNTING_REVIEW",positioned["reason_codes"])
        self.assertFalse(positioned["whole_vehicle_verified"])

    def test_both_profiles_survive_adaptive_selection(self):
        q=solve(case(8))["selected"]["design"]
        snapshot=deepcopy(q)
        r=adaptive_layout(dict(design=q, section_type="asymmetric", hard_locks=["layout","chord_section"]))
        self.assertEqual(q,snapshot)
        self.assertEqual(r["design"]["outline"],q["outline"])
        self.assertNotEqual(q["outline"]["left"],q["outline"]["right"])
        self.assertEqual(r["nearest_candidate"]["critical_side"],"right")
        self.assertGreater(r["nearest_candidate"]["critical_bridge_xy_mm"][0],0)
        self.assertEqual(r["component_schedule"]["arm_delta_mm"],50)
        self.assertEqual(r["mapping_status"],"READY_FOR_NATIVE_CHECK")

    def test_obstacle_on_right_does_not_reflect(self):
        q=dict(case(1),outline=dict(obstacles=[[8400,3100,8600,3400]]))
        self.assertEqual(assess(q)["nearest_candidate"]["n2"],6)
        r=assess(dict(q,options=dict(n2=5,arm_mm=10,spec="S1")))
        self.assertEqual(r["status"],level.GEOMETRY_INFEASIBLE_WITHIN_SCOPE)
        self.assertIn("OBSTACLE",r["reason_codes"])
        self.assertEqual(r["nearest_candidate"]["critical_side"],"right")
        self.assertGreater(r["nearest_candidate"]["critical_bridge_xy_mm"][0],0)

    def test_nonstandard_gauge_is_not_rounded(self):
        req=case(1)
        req["bridge"]["rail_gauge_mm"]=4200.5
        r=solve(req)
        self.assertEqual(r["selected"]["rail_mm"],4200.5)
        self.assertEqual(r["selected"]["inner_delta_mm"],.25)
        self.assertNotIn("GAUGE_CONFIRMATION",r["reason_codes"])

    def test_portal_and_material_evidence_remain_independent(self):
        profile=dict(truss="6061-T6",guard="6061-T6",portal="Q355B",plate="Q355B",plate_mm=[4,4,4])
        options=dict(spec="S5",n1=4,n2=6,arm_mm=20,material_profile=profile)
        r=solve(dict(case(1),options=options))
        self.assertEqual(r["mapping_status"],"READY_FOR_APDL_ONLY")
        self.assertEqual(r["mapping"]["portal7_gap_mm"],-15)
        self.assertIn("PORTAL7_OFFSET_REQUIRED",r["reason_codes"])
        self.assertIn("CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED",r["reason_codes"])
        self.assertEqual(r["selected"]["design"]["material"],"6061-T6")
        self.assertEqual(solve(dict(case(1),options=dict(spec="S4")))["mapping"]["portal7_gap_mm"],0)

    def test_guarded_variants(self):
        for height,arm in ((70,-80),(70,40),(85,90)):
            d=design(4,6,arm_delta_mm=arm)
            d["chord_mm"]=[min(height,80),height,5]
            result=space.mapping_review(d)
            self.assertTrue(result["apdl_geometry_passed"])
            self.assertFalse(result["cad_verified_domain"])


class VerdictTests(TestCase):
    def test_extreme_and_signed_coordinate(self):
        r=assess(dict(bridge=extreme(), options=dict(n1_range=[1,10],n2_range=[1,10])))
        self.assertEqual(r["status"],level.GEOMETRY_INFEASIBLE_WITHIN_SCOPE)
        self.assertFalse(r["physical_infeasibility_proved"])
        self.assertEqual(r["searched_scope"]["evaluated"],420)
        near=r["nearest_candidate"]
        self.assertEqual((near["n1"],near["n2"],near["min_clearance_mm"]),(4,9,0))
        self.assertAlmostEqual(near["critical_bridge_xy_mm"][0],-7277.53126,places=4)
        self.assertAlmostEqual(near["critical_bridge_xy_mm"][1],2000)
        self.assertTrue(any(a.get("horizontal_change_mm",0)>1582 for a in r["relaxation_suggestions"]))

    def test_template_rejection_cannot_prove_physical_infeasibility(self):
        b=replace(bridge(),**extreme())
        with patch.object(design_search,"evaluate_apdl_calibrated") as start:
            r=design_search.run_search(b,4,5,"S0","unused","offline")
            start.assert_not_called()
        self.assertEqual(r["geometry"]["status"],"INFEASIBLE_IN_TEMPLATE")
        self.assertEqual(r["status"],level.GEOMETRY_INFEASIBLE_WITHIN_SCOPE)
        self.assertEqual(r["outcome_state"],r["status"])
        self.assertFalse(r["physical_infeasibility_proved"])
        self.assertTrue(r["nearest_candidate"]["critical_bridge_xy_mm"])

    def test_catalogue_evidence_vs_budget(self):
        catalog=design_search.load_leak_free_catalog()
        for good,size,state in ((False,1,level.MECHANICS_FAILED),(False,2,level.BUDGET_EXHAUSTED),
                                (True,1,level.VERIFIED_PENDING_REVIEW)):
            with patch.object(design_search,"freeze_design_json",return_value={}):
                r=design_search.run_search(bridge(),4,6,"S0","unused","offline",policy="ascending_catalogue",
                    evaluation_budget=1,candidate_catalog=catalog[:size],
                    evaluator=lambda *_:dict(geometry_pass=True,mechanics_pass=good,mass_kg=6000.))
            self.assertEqual(r["status"],state)
            self.assertFalse(r["physical_infeasibility_proved"] or r["engineering_release"])
            self.assertTrue(r["reason_codes"] and r["searched_scope"] and r["relaxation_suggestions"])

    def test_mapping_precedes_memory_and_solver(self):
        from joint_candidates import run_joint_search
        spec=dict(design_search.load_leak_free_catalog()[0],arm_delta_mm=301.)
        cache=Mock(discarded=0)
        start=Mock(side_effect=AssertionError("No solver or model allowed"))
        r=run_joint_search(bridge(),4,6,"S0",Path("."),"unused",start,candidate_catalog=[spec],
                           autonomous=True,desktop_guard=True,evidence_store=cache,evaluator=start)
        self.assertEqual(r["level_c"]["status"],level.MAPPING_REVIEW_REQUIRED)
        self.assertIn("APDL_ARM_MAPPING_REQUIRED",r["reason_codes"])
        cache.identity.assert_not_called()
        start.assert_not_called()
        r=design_search.run_search(bridge(),8,8,"S0","unused","offline",evaluator=start)
        self.assertEqual(r["status"],level.MAPPING_REVIEW_REQUIRED)
        self.assertIsNotNone(r["nearest_candidate"]["critical_bridge_xy_mm"])
        start.assert_not_called()

    def test_sensitivity_expands_the_search_only(self):
        r=solve(dict(case(1),options=dict(spec_ids=["S4","S5"],max_arm_mm=200)))
        self.assertEqual(r["searched_scope"]["sections"],["S4","S5"])
        self.assertEqual(r["tried"],5*41*2)
        self.assertIn(r["selected"]["spec"],["S4","S5"])
        self.assertFalse(r["engineering_release"])
        invalid=assess(dict(case(1),options=dict(spec_ids=["S4","S4"])))
        self.assertEqual(invalid["status"],level.INPUT_INCOMPLETE)

    def test_comparison_reconciles(self):
        lock=json.loads((DOCS/"physics_convention_lock.json").read_bytes())
        report=json.loads((DOCS/"wave2_2a_212_reclass.json").read_bytes())
        self.assertEqual(set(lock["level_c"]),set(level.STATES))
        self.assertEqual(report["convention_version"],"0A-2A")
        meta=lock["wave2_2a"]
        self.assertEqual(meta["contract_sha256"],report["contract_sha256"])
        self.assertEqual(lock["wave2_2b"]["contract_sha256"],sha256((DOCS.parent/meta["contract"]).read_bytes()).hexdigest())
        original=json.loads((DOCS/lock["wave2_2b"]["evidence"]).read_bytes())
        self.assertEqual(lock["wave2_2b"]["original_contract_sha256"],original["contract_sha256"])
        self.assertEqual(lock["wave2_2c"]["contract_sha256"],sha256((DOCS.parent/lock["wave2_2c"]["contract"]).read_bytes()).hexdigest())
        self.assertEqual(meta["evidence_sha256"],sha256((DOCS/meta["evidence"]).read_bytes()).hexdigest())
        self.assertEqual(report["legacy_differences"],[])
        self.assertEqual(report["sensitivity"]["totals"]["layouts"],105)
        self.assertEqual(len(report["sensitivity"]["new_hits"]),4)
        self.assertTrue(all(not row["expanded"]["physical_infeasibility_proved"] for row in report["rows"]))
        self.assertEqual([r["index"] for r in report["rows"]],list(range(1,213)))
        for key,total in report["totals"].items():
            self.assertEqual(sum(total["level_c"].values()),212)
            self.assertEqual(sum(total["admission"].values()),212)
            self.assertTrue(all(r[key]["status"] in level.STATES for r in report["rows"]))
        self.assertEqual(report["totals"]["legacy"]["geometry"],report["old"]["status"])
        self.assertEqual(report["transitions"]["FREE"]["count"],25)
        self.assertEqual(report["transitions"]["FIXED_OTHER"]["count"],11)
        self.assertEqual(len(report["probes"]["nominal"]),30)
        self.assertTrue(all(x[-1]=="PASS" for x in report["probes"]["nominal"]))
        self.assertEqual(len(report["probes"]["failures"]),38)
