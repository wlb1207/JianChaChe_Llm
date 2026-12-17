"""Regression checks for previously observed contract and acceptance failures."""
from dataclasses import asdict
import unittest
import hashlib
import json
import tempfile
from pathlib import Path

from design_contract import check_cad_evidence, evidence_design_matches, design_hash, joint_acceptance, normalize_design, normalize_requirement_load
from design_search import run_search
from llm_closed_loop_engine import build_bridge_from_parsed, load_leak_free_catalog


def bridge():
    return build_bridge_from_parsed("regression", {"bottom_width_mm":7400,"web_top_width_mm":11000,
        "deck_total_width_mm":17600,"girder_height_mm":3400,"walkway_to_soffit_mm":2000,
        "rated_load_kn":25,"rail_mode":"fixed","rail_gauge_mm":4200,
        "inspection_targets":["soffit","web","wing_soffit"]})


def design():
    return {"schema":1,"n1":4,"n2":6,"chord_mm":[80,85,6],"web_mm":6,"col70_mm":6,
            "material":"Q355B","bridge":asdict(bridge())}


class ContractChecks(unittest.TestCase):
    def test_partial_placement_checklist_cannot_claim_whole_assembly_verification(self):
        audit={'placement_audit':{'status':'VERIFIED','all_instances_checked':True,
            'checks':[{'name':'all_instances_fully_resolved','pass':True}]}}
        self.assertIn('CAD_COMPONENT_PLACEMENT_UNVERIFIED',check_cad_evidence(design(),audit)['issues'])

    def test_missing_drawing_bom_evidence_blocks_cad(self):
        self.assertIn('CAD_DRAWING_BOM_EVIDENCE_MISSING',check_cad_evidence(design(),{})['issues'])

    def test_verified_flag_cannot_hide_an_extra_gusset(self):
        from drawing_bom import load_rules,sha,RULES,check_bom_audit
        rules=load_rules()
        audit={'status':'VERIFIED','rules_sha256':sha(RULES),'source_sha256':rules['source_sha256'],
               'checks':[{'id':r['id'],'expected_quantity_per_group':r['quantity_per_group'],
                          'actual_groups':{str(i):r['quantity_per_group'] for i in range(r['group_count'])}}
                         for r in rules['rules']]}
        self.assertEqual(check_bom_audit(audit),[])
        audit['checks'][0]['actual_groups']['0']=9
        self.assertIn('CAD_DRAWING_BOM_QUANTITY_MISMATCH:T1_C31',check_bom_audit(audit))

    def test_repaired_non_gap_run_is_discovered_even_with_old_failed_evidence(self):
        from unittest.mock import patch
        from design_contract import find_joint_evidence
        import time
        d=design()
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ('placement_t4_repaired','gap_previous_failed'):
                folder=root/name;folder.mkdir()
                (folder/'design.json').write_text(json.dumps(d),encoding='utf8')
                (folder/'apdl_audit.json').write_text('{}',encoding='utf8')
                time.sleep(.01)
            original_read=Path.read_bytes
            def read(p):
                if p.name.endswith('_audit.json') and p.parent.name=='oem_span_v1':
                    return json.dumps({'repaired':p.name.startswith('placement_')}).encode()
                return original_read(p)
            with patch.object(Path,'read_bytes',read),patch('design_contract.joint_acceptance',
                side_effect=lambda d,c,p:{'cad_cae_correspondence_verified':c['repaired'],'status':'checked'}):
                result=find_joint_evidence(d,root)
            self.assertTrue(result['cad_cae_correspondence_verified'])
            self.assertIn('placement_t4_repaired',result['cad_audit_path'])

    def test_pascal_case_and_snake_case_have_same_identity(self):
        other = design()
        other["bridge"] = {"".join(p.capitalize() for p in k.split("_")):v for k,v in other["bridge"].items()}
        self.assertEqual(design_hash(design()), design_hash(other))

    def test_bridge_integer_and_float_dimensions_have_the_same_identity(self):
        integer, floating = design(), design()
        floating["bridge"] = {key:float(value) if isinstance(value,(int,float)) and not isinstance(value,bool)
                              else value for key,value in floating["bridge"].items()}
        self.assertEqual(design_hash(integer),design_hash(floating))

    def test_legacy_identity_requires_original_bytes_and_equal_physical_payload(self):
        legacy = normalize_design(design())
        legacy["bridge"] = {key:int(value) if isinstance(value,float) and value.is_integer() else value
                            for key,value in legacy["bridge"].items()}
        content = json.dumps(legacy,ensure_ascii=False,sort_keys=True,indent=2).encode("utf8")
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"original.json"
            path.write_bytes(content)
            evidence={"design_sha256":hashlib.sha256(content).hexdigest(),"design_file":str(path)}
            self.assertTrue(evidence_design_matches(design(),evidence))
            path.write_bytes(content+b" ")
            self.assertFalse(evidence_design_matches(design(),evidence))

    def test_conflicting_aliases_fail(self):
        other = design()
        other["bridge"]["RatedLoadKn"] = 20
        with self.assertRaises(ValueError): normalize_design(other)

    def test_tonnes_are_converted_before_force_rounding(self):
        actual = normalize_requirement_load({"rated_load_kn":15.7}, "额定载重按1.6吨算")
        self.assertEqual(actual["rated_load_kn"], 15.69064)

    def test_explicit_total_load_never_rounds_up_to_the_standard_minimum(self):
        actual = normalize_requirement_load({"rated_load_kn":15}, "额定总载1.5吨")
        self.assertEqual(actual["rated_load_kn"],14.709975)

    def test_missing_cad_cannot_be_accepted(self):
        result = joint_acceptance(design(), {}, {"ok":True})
        self.assertFalse(result["cad_cae_correspondence_verified"])
        self.assertIn("CAD_SECTION_READBACK_MISSING", result["cad"]["issues"])

    def test_null_interference_count_is_not_a_zero_collision_check(self):
        audit={"interference_top":{"count":None}}
        self.assertIn("CAD_INTERFERENCE_CHECK_MISSING",check_cad_evidence(design(),audit)["issues"])

    def test_zero_feature_errors_never_substitute_for_component_placement_checks(self):
        audit={"top_audit":{"red_errors":[]},"interference_top":{"count":0}}
        self.assertIn("CAD_COMPONENT_PLACEMENT_UNVERIFIED",check_cad_evidence(design(),audit)["issues"])

    def test_wrong_load_is_rejected_despite_a_matching_claimed_hash(self):
        d = design()
        physics = {"design_sha256":design_hash(d), "ok":True, "ansys_errors":0,
            "params":{"n1":4,"n2":6,"upper_b":80,"upper_h":85,"upper_t":6,
                "lower_b":80,"lower_h":85,"lower_t":6,"web_t":6,"col70_t":6,
                "material":"Q355B","live_total_n":20000,"measured_web_override":True,
                "modal_prestress":1,"do_fatigue":1}, "audit":{"overall_pass":True}}
        result = joint_acceptance(d, {}, physics)
        self.assertFalse(result["physics_parameters_match"])
        self.assertFalse(result["measured_mechanics_pass"])

    def test_skipped_modal_cannot_claim_joint_mechanics_verification(self):
        from build_parametric_apdl import ApdlDesignParams
        d=design()
        params=asdict(ApdlDesignParams(n1=4,n2=6,upper_b=80,upper_h=85,upper_t=6,
            lower_b=80,lower_h=85,lower_t=6,web_t=6,col70_t=6,live_total_n=25000,
            do_modal=0,modal_prestress=1,do_fatigue=1,measured_web_override=True).resolved())
        physics={"design_sha256":design_hash(d),"ok":True,"ansys_errors":0,"params":params,
                 "audit":{"overall_pass":True}}
        self.assertFalse(joint_acceptance(d,{},physics)["measured_mechanics_pass"])

    def test_actual_wrong_rail_proposals_are_counted(self):
        def evaluate(*args):
            return {"spec_id":args[3]["spec_id"],"mechanics_pass":False,"mass_kg":6000}
        def decide(*args):
            return {"action":"PROPOSE_SPEC","n1":5,"n2":6,"spec_id":"S1"}, {}
        result = run_search(bridge(),4,6,"S0","unused","regression",decide,evaluation_budget=2,evaluator=evaluate)
        self.assertGreater(len(result["proposal_violations"]),0)
        self.assertIsNone(result["best"])
        self.assertEqual(result["candidate_evaluations"],1)

    def test_accept_requires_evaluated_matching_candidate(self):
        def evaluate(*args):
            return {"spec_id":args[3]["spec_id"],"mechanics_pass":False,"mass_kg":6000}
        def decide(*args):
            return {"action":"ACCEPT","n1":4,"n2":6,"spec_id":"S4"}, {}
        result = run_search(bridge(),4,6,"S0","unused","regression",decide,evaluation_budget=2,evaluator=evaluate)
        self.assertIsNone(result["best"])
        self.assertTrue(all(x["code"]=="ACCEPT_WITHOUT_MATCHING_FEASIBLE_EVIDENCE" for x in result["proposal_violations"]))

    def test_no_false_infeasibility_with_feasible_geometries(self):
        def evaluate(*args):
            return {"spec_id":args[3]["spec_id"],"mechanics_pass":False,"mass_kg":6000}
        def decide(*args):
            return {"action":"DECLARE_INFEASIBLE"}, {}
        result = run_search(bridge(),4,6,"S0","unused","regression",decide,evaluation_budget=2,evaluator=evaluate)
        self.assertEqual(result["status"],"NO_FEASIBLE_CANDIDATE_WITHIN_BUDGET")
        self.assertTrue(any(v["code"]=="UNSUPPORTED_INFEASIBILITY_DECLARATION" for v in result["proposal_violations"]))

    def test_v2_q01_fixed_rail_does_not_misuse_50mm_adaptability_as_gauge_tolerance(self):
        from envelope_solver_v2 import solve_cross_section_v2
        b = bridge()
        b.rail_gauge_mm = 4240.0  # Without inner-bay compensation, must still fail strict nominal lock
        res = solve_cross_section_v2(b, allow_compensation=False)
        self.assertEqual(res["status"], "INFEASIBLE_IN_TEMPLATE")
        self.assertTrue(any(v["code"] == "RAIL_GAUGE_MISMATCH" for v in res["nearest_miss"]["violations"]))
        # With continuous inner-bay compensation enabled, gauge matches 4240.0 mm with 0.0 mm error (no tolerance slack).
        res_comp = solve_cross_section_v2(b, allow_compensation=True)
        self.assertEqual(res_comp["status"], "CANDIDATES_FOUND")
        self.assertEqual(res_comp["recommended"]["rail_gauge_mm"], 4240.0)
        self.assertEqual(res_comp["recommended"]["rail_gauge_err_mm"], 0.0)
        self.assertEqual(res_comp["recommended"]["fixed_span"]["inner_delta_mm"], 20.0)

    def test_v2_q03_chord_height_calibration_matches_native_v3_brep(self):
        from envelope_solver_v2 import build_car_half_geometry_v2
        g_mother = build_car_half_geometry_v2(4, 5, chord_h_mm=70.0)
        self.assertAlmostEqual(g_mother["end_tower_components_mm"]["fixed_platform_16"]["y"], 6590.80, delta=0.05)
        self.assertAlmostEqual(g_mother["inner_steel_polyline"][-1][0], 8358.60, delta=0.05)
        g_v3 = build_car_half_geometry_v2(4, 6, chord_h_mm=80.0)
        self.assertAlmostEqual(g_v3["end_tower_components_mm"]["fixed_platform_16"]["y"], 7255.34, delta=0.05)
        self.assertAlmostEqual(g_v3["inner_steel_polyline"][-1][0], 9401.53, delta=0.05)
        self.assertAlmostEqual(g_v3["portal_bot_y_mm"], -673.0, delta=0.05)
        self.assertAlmostEqual(g_v3["portal_hole_y_mm"], 1353.0, delta=0.05)

    def test_v2_q02_shallow_bridge_emits_access_advisory_without_pseudo_standard_reject(self):
        from envelope_solver_v2 import get_oem_panlong_reference_bridge, solve_cross_section_v2
        res_shallow = solve_cross_section_v2(bridge())
        self.assertEqual(res_shallow["status"], "CANDIDATES_FOUND")
        rec = res_shallow["recommended"]
        self.assertGreater(rec["platform_minus_deck_y_mm"], 1500.0)
        self.assertTrue(any(a["code"] == "ACCESS_ELEVATION_REVIEW_REQUIRED" for a in rec["advisories"]))
        res_oem = solve_cross_section_v2(get_oem_panlong_reference_bridge())
        self.assertEqual(res_oem["status"], "CANDIDATES_FOUND")
        self.assertEqual((res_oem["recommended"]["n1"], res_oem["recommended"]["n2"]), (4, 5))
        self.assertEqual(res_oem["recommended"]["advisories"], [])

    def test_v2_q04_q05_q00_unified_free_rail_margin_exact_load_and_scope(self):
        from envelope_solver_v2 import solve_cross_section_v2
        b_load = bridge()
        b_load.rated_load_kn = normalize_requirement_load({"rated_load_kn": 15}, "额定总载1.5吨")["rated_load_kn"]
        res_load = solve_cross_section_v2(b_load)
        self.assertEqual(res_load["status"], "INFEASIBLE_IN_TEMPLATE")
        self.assertTrue(any(v["code"] == "RATED_LOAD_BELOW_JT1430" for v in res_load["global_violations"]))
        self.assertIn("JT/T 1430-2022", res_load["scope_statement"])
        b_free = bridge()
        b_free.rail_mode = "free"
        b_free.rail_gauge_mm = None
        b_free.bottom_width_mm = 5300.0  # max free gauge = 5300 - 1200 = 4100 < 4200 (N1=4 rejected, N1=3 allowed)
        res_free = solve_cross_section_v2(b_free)
        self.assertTrue(all(c["rail_gauge_mm"] <= 4100.0 for c in res_free.get("candidates", [])))


if __name__ == "__main__":
    unittest.main()
