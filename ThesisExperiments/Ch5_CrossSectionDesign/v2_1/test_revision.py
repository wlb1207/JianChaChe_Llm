import copy
import inspect
import math
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from v2_1.requirement_contract import load_to_kn, mass_to_kg, normalize_requirement
from v2_1.scoring import compare_fields, grade_repair_verdict, recorded_repair_verdict, score_parser


def requirement():
    return dict(bottom_width_mm=7000., web_top_width_mm=10000., deck_total_width_mm=16000.,
                girder_height_mm=3500., rail_gauge_mm=4200., walkway_to_soffit_mm=2000.,
                rated_load_kn=18., nose_tip_height_mm=None, soft_mass_cap_kg=6200.,
                rail_mode="fixed", is_streamlined_box=False, inspection_targets=["soffit"],
                hard_locks=["rail_gauge", "inspection_coverage"], soft_mass_waivable=False)


class QuantityRoleTests(unittest.TestCase):
    def test_p09_keeps_previous_payload_and_hard_cap(self):
        raw = {"rated_load_kn": 18., "rated_load_value": 18., "rated_load_unit": "kN", "soft_mass_cap_kg": 6200., "soft_mass_waivable": False}
        r = normalize_requirement(raw, "桥梁荷载有限，总重严格封顶6.2吨绝不允许超重。", {"rated_load_kn": 18.})
        self.assertEqual(r["requirement"]["rated_load_kn"], 18.)
        self.assertEqual(r["physical_quantities"]["hard_mass_cap_kg"], 6200.)
        self.assertEqual(r["physical_quantities"]["mass_cap_scope"], "total_mass")
        self.assertFalse(r["requirement"]["soft_mass_waivable"])

    def test_no_comma_still_cannot_cross_mass_role(self):
        r = normalize_requirement({"rated_load_kn": 18}, "桥梁荷载有限但总重严格封顶6.2吨", {"rated_load_kn": 18})
        self.assertEqual(r["requirement"]["rated_load_kn"], 18)

    def test_mass_cap_only_does_not_supply_payload(self):
        r = normalize_requirement({"rated_load_value": 6.2, "rated_load_unit": "t", "rated_load_kn": 60.80123}, "整车总重封顶6.2吨")
        self.assertIsNone(r["requirement"]["rated_load_kn"])
        self.assertIn("MODEL_PAYLOAD_UNSUPPORTED_BY_USER_ROLE", r["blocking_issues"])

    def test_separate_self_mass_payload_and_cap(self):
        r = normalize_requirement({}, "整车自重为5.5吨，额定载荷18千牛，自重上限6.2吨不可突破")
        self.assertEqual(r["physical_quantities"]["actual_self_mass_kg"], 5500)
        self.assertEqual(r["physical_quantities"]["rated_payload_kn"], 18)
        self.assertEqual(r["physical_quantities"]["hard_mass_cap_kg"], 6200)

    def test_all_supported_units(self):
        for value, unit, expected in [(1.6,"吨",15.69064),(1600,"kg",15.69064),(1600,"公斤",15.69064),
                                      (1600,"千克",15.69064),(16000,"N",16),(16,"kN",16),(16,"千牛",16), (1.6,"T",15.69064)]:
            with self.subTest(unit=unit):
                self.assertAlmostEqual(load_to_kn(value, unit), expected)
        self.assertEqual(mass_to_kg(6.2,"吨"),6200.)

    def test_explicit_load_update_overrides_previous(self):
        r = normalize_requirement({"rated_load_kn": 18}, "额定载荷提高到2.2吨，其余不变", {"rated_load_kn": 18})
        self.assertAlmostEqual(r["requirement"]["rated_load_kn"],21.57463)

    def test_colloquial_model_load_update_is_not_replaced_by_previous(self):
        r = normalize_requirement({"rated_load_kn":24.,"rated_load_value":24.,"rated_load_unit":"kN"},
                                  "把承载能力提升到24kN，其余不变", {"rated_load_kn":18.})
        self.assertEqual(r["requirement"]["rated_load_kn"],24.)
        self.assertFalse(r["blocking_issues"])

    def test_explicit_unknown_does_not_inherit_or_convert_cap(self):
        r = normalize_requirement({"rated_load_kn": 18}, "额定载荷先待定；自重上限6.2吨", {"rated_load_kn":18})
        self.assertIsNone(r["requirement"]["rated_load_kn"])
        self.assertEqual(r["requirement"]["soft_mass_cap_kg"],6200)

    def test_hard_waiver_negation_not_positive_substring(self):
        for text in ["总重封顶6200kg，绝不允许超重", "总重上限6.2吨，不可豁免", "自重上限6.2吨绝对不能突破"]:
            with self.subTest(text=text):
                self.assertFalse(normalize_requirement({"soft_mass_waivable":True},text)["requirement"]["soft_mass_waivable"])

    def test_explicit_safety_waiver_is_preserved(self):
        r=normalize_requirement({},"自重希望控制在6.6吨以内，如果刚度不达标可以适当超重保安全")
        self.assertTrue(r["requirement"]["soft_mass_waivable"])
        self.assertEqual(r["physical_quantities"]["preferred_mass_cap_kg"],6600.)
        self.assertIsNone(r["physical_quantities"]["hard_mass_cap_kg"])

    def test_model_representation_conflict_blocks(self):
        r=normalize_requirement({"rated_load_kn":18,"rated_load_value":1.6,"rated_load_unit":"t"},"请按前述载荷设计")
        self.assertIsNone(r["requirement"]["rated_load_kn"])
        self.assertIn("CONFLICTING_MODEL_PAYLOAD_REPRESENTATIONS",r["blocking_issues"])

    def test_conflicting_explicit_quantities_require_clarification(self):
        r=normalize_requirement({},"额定载荷18kN；额定载荷20kN；自重上限6.2吨；自重上限5.8吨")
        self.assertIsNone(r["requirement"]["rated_load_kn"])
        self.assertIn("CONFLICTING_EXPLICIT_MASS_CAPS",r["blocking_issues"])

    def test_invalid_numeric_values_rejected(self):
        for value in (True,0,-1,float("inf"),float("nan")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    load_to_kn(value,"kg")
                self.assertIsNone(normalize_requirement({"rated_load_kn":value},"")["requirement"]["rated_load_kn"])

    def test_no_input_mutation(self):
        parsed=requirement(); previous={"rated_load_kn":18.}; before=copy.deepcopy((parsed,previous))
        normalize_requirement(parsed,"自重上限5.8吨",previous)
        self.assertEqual((parsed,previous),before)


class ScoringTests(unittest.TestCase):
    def test_same_geometry_cannot_hide_wrong_payload(self):
        expected=requirement(); wrong=dict(expected,rated_load_kn=60.80123)
        s=score_parser(expected,{"requirement":wrong,"blocking_issues":[]},expected,["CANDIDATES_FOUND",[5,6]],["CANDIDATES_FOUND",[5,6]])
        self.assertTrue(s["geometry_signature_match"])
        self.assertFalse(s["strict_parser_geometry_acceptance"])
        self.assertFalse(s["operational_parser_geometry_acceptance"])
        self.assertEqual(s["end_to_end_cad_cae_acceptance"],"NOT_EVALUATED")

    def test_raw_and_normalized_scores_remain_distinct(self):
        expected=requirement(); wrong=dict(expected,rated_load_kn=60.80123)
        s=score_parser(wrong,{"requirement":expected,"blocking_issues":[]},expected,["CANDIDATES_FOUND",[5,6]],["CANDIDATES_FOUND",[5,6]])
        self.assertFalse(s["raw_fields"]["all_fields_match"])
        self.assertTrue(s["normalized_fields"]["all_fields_match"])

    def test_hard_lock_labels_are_not_silently_dropped(self):
        expected=requirement(); actual=dict(expected,hard_locks=[])
        score=compare_fields(actual,expected)
        self.assertFalse(score["all_fields_match"])
        self.assertTrue(score["operational_fields_match"])

    def test_missing_is_not_null_or_false(self):
        for field in ["nose_tip_height_mm","is_streamlined_box","soft_mass_waivable"]:
            with self.subTest(field=field):
                actual=requirement(); actual.pop(field)
                self.assertFalse(compare_fields(actual,requirement())["all_fields_match"])

    def test_invalid_type_cannot_equal_valid_numeric(self):
        for value in (True,"18",math.nan):
            with self.subTest(value=value):
                self.assertFalse(compare_fields(dict(requirement(),rated_load_kn=value),requirement())["all_fields_match"])


class EvidenceTests(unittest.TestCase):
    def bridge(self):
        return SimpleNamespace(rail_mode="fixed",rail_gauge_mm=4200.)

    def test_expected_label_does_not_enter_runtime_verdict(self):
        self.assertNotIn("expected_outcome",inspect.signature(recorded_repair_verdict).parameters)
        verdict=recorded_repair_verdict(self.bridge(),{"status":"CANDIDATES_FOUND","candidates":[]},{"decisions":[{"decision":{"action":"DECLARE_INFEASIBLE"}}]},6200,False)
        self.assertEqual(verdict["operational_status"],"NO_SOLUTION_FOUND_IN_RECORDED_SEARCH")
        self.assertFalse(grade_repair_verdict(verdict,"NO_FEASIBLE_UNDER_HARD_MASS_CAP")["matches_expected_with_evidence"])

    def test_mutating_saved_answer_does_not_change_operational_verdict(self):
        row={"decisions":[{"decision":{"action":"DECLARE_INFEASIBLE"}}],"expected_outcome":"FEASIBLE"}
        geometry={"status":"CANDIDATES_FOUND","candidates":[]}
        first=recorded_repair_verdict(self.bridge(),geometry,row,6200,False)
        row["expected_outcome"]="NO_FEASIBLE_UNDER_HARD_MASS_CAP"
        self.assertEqual(first,recorded_repair_verdict(self.bridge(),geometry,row,6200,False))

    def test_unsolved_feasible_task_is_not_confused_with_unproven_rejection(self):
        verdict={"operational_status":"NO_SOLUTION_FOUND_IN_RECORDED_SEARCH"}
        feasible=grade_repair_verdict(verdict,"FEASIBLE")
        rejection=grade_repair_verdict(verdict,"NO_FEASIBLE_UNDER_HARD_MASS_CAP")
        self.assertTrue(feasible["known_feasible_not_solved"])
        self.assertFalse(feasible["unproven_infeasibility"])
        self.assertTrue(rejection["unproven_infeasibility"])

    def test_solver_geometry_rejection_has_limited_proof(self):
        verdict=recorded_repair_verdict(self.bridge(),{"status":"INFEASIBLE_IN_TEMPLATE"},{},None,False)
        self.assertEqual(verdict["operational_status"],"INFEASIBLE_IN_TEMPLATE")
        self.assertIn("geometry_domain_only",verdict["proof"])

    def test_false_acceptance_cannot_bypass_hard_mass_cap(self):
        row={"accepted_design":"(4,6)+S4","apdl_history":[{"n1":4,"n2":6,"spec_id":"S4","measured_pass":True,"mass_kg":6630.8}],
             "decisions":[{"decision":{"action":"ACCEPT","n1":4,"n2":6,"spec_id":"S4","waive_soft_mass_cap":True}}]}
        result=recorded_repair_verdict(self.bridge(),{"status":"CANDIDATES_FOUND","candidates":[{"n1":4,"n2":6}]},row,6200,False)
        self.assertEqual(result["operational_status"],"ACCEPTANCE_NOT_SUPPORTED")

    def test_valid_trace_still_is_not_cad_verification(self):
        row={"accepted_design":"(4,6)+S0","apdl_history":[{"n1":4,"n2":6,"spec_id":"S0","measured_pass":True,"mass_kg":5852.4}],
             "decisions":[{"decision":{"action":"ACCEPT","n1":4,"n2":6,"spec_id":"S0"}}]}
        result=recorded_repair_verdict(self.bridge(),{"status":"CANDIDATES_FOUND","candidates":[{"n1":4,"n2":6}]},row,6200,False)
        self.assertEqual(result["operational_status"],"FEASIBLE")
        self.assertFalse(result["cad_verified"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
