"""Offline regression tests. Run with python -B -m unittest -v test_profile_lab.

Only read the supplied example requests. The pipeline tests stub out solver,
native CAD, run directories and writes. They do not validate real FE or CAD.
"""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from bridge_design import poly_gap, solve, verified_selection
from profile_import import import_profile
from profile_report import dxf_text
from profile_requirements import extract
import research_pipeline as pipeline


EXAMPLES = Path(__file__).resolve().parent / "examples"


def case(number):
    path, = EXAMPLES.glob(f"{number:02d}_*.json")
    return json.loads(path.read_bytes())


class LayoutTests(unittest.TestCase):
    def test_nearby_widths_can_use_the_same_segments(self):
        for number, extension in [(2, 0), (1, 10)]:
            with self.subTest(number=number):
                result = solve(case(number))
                self.assertEqual(result["status"], "GEOMETRY_CANDIDATE")
                self.assertFalse(result["whole_vehicle_verified"])
                self.assertEqual(result["mechanics"], "NOT_RUN")
                self.assertEqual(result["cad_status"], "NOT_RUN")
                choice = result["selected"]
                self.assertEqual((choice["n1"], choice["n2"]), (4, 5))
                self.assertEqual(choice["arm_mm"], extension)
                self.assertEqual(choice["plan"]["arm_extension_each_mm"], extension)
                self.assertGreaterEqual(choice["clearance_mm"], 150)
                self.assertLessEqual(choice["worst_reach_mm"], 3300)

    def test_fixed_gauge_matches_generated_plan_and_load(self):
        for number, load in [(4, 20), (5, 25)]:
            with self.subTest(load=load):
                choice = solve(case(number))["selected"]
                self.assertEqual(choice["inner_delta_mm"], 200)
                self.assertEqual(choice["rail_mm"], 4600)
                self.assertEqual(choice["plan"]["rail_generated_mm"], 4600)
                self.assertEqual(choice["design"]["bridge"]["rated_load_kn"], load)

    def test_free_gauge_with_nose(self):
        choice = solve(case(3))["selected"]
        self.assertEqual(choice["n1"], 5)
        self.assertEqual(choice["rail_mm"], 5250)

    def test_range_allows_recovery_but_does_not_move_fixed_height(self):
        self.assertEqual(solve(case(6))["status"], "NO_LAYOUT")
        request = case(8)
        original = deepcopy(request)
        choice = solve(request)["selected"]
        self.assertEqual(request, original)
        self.assertEqual(choice["installation_mm"], 2010)
        self.assertEqual(choice["arm_mm"], 50)
        self.assertEqual((choice["critical_side"], choice["reach_side"]), ("right", "left"))
        outline = request["outline"]
        outline["left"], outline["right"] = outline["right"], outline["left"]
        outline["deck_edges_mm"].reverse()
        mirror = solve(request)["selected"]
        self.assertEqual((mirror["critical_side"], mirror["reach_side"]), ("left", "right"))
        for key in ("installation_mm", "arm_mm", "clearance_mm", "worst_reach_mm"):
            self.assertAlmostEqual(mirror[key], choice[key])

    def test_hard_constraints_do_not_silently_relax(self):
        for number, bridge, options, status in [
            (7, {}, {}, "NO_LAYOUT"),
            (1, {}, {"n2": 5, "allow_arm": False}, "NO_LAYOUT"),
            (1, {"rail_gauge_mm": 4200.5}, {"n1":5}, "NO_LAYOUT"),
            (1, {"rated_load_kn": 12}, {}, "OUT_OF_SCOPE"),
            (1, {"walkway_to_soffit_mm": 2201}, {}, "OUT_OF_SCOPE"),
            (1, {}, {"arm_mm": True}, "INPUT_REQUIRED"),
            (1, {}, {"max_width_mm": float("nan")}, "INPUT_REQUIRED"),
        ]:
            with self.subTest(number=number, bridge=bridge, options=options):
                request = case(number)
                request["bridge"].update(bridge)
                request["options"] = options
                result = solve(request)
                self.assertEqual(result["status"], status)
                self.assertFalse(result.get("selected"))

    def test_obstacle_only_on_right(self):
        request = case(1)
        request["options"] = {"n2": 5, "arm_mm": 10, "spec": "S1"}
        request["outline"] = {"obstacles": [[8400, 3100, 8600, 3400]]}
        result = solve(request)
        self.assertEqual(result["status"], "NO_LAYOUT")
        errors = [(e["side"], e["code"]) for e in result["nearest"]["errors"]]
        self.assertEqual(errors, [("right", "obstacle")])

    def test_custom_outline_rejects_conflicts_and_invalid_geometry(self):
        for issue in ("width", "duplicate", "edge", "missing_side", "obstacle"):
            with self.subTest(issue=issue):
                request = case(8)
                outline = request["outline"]
                if issue == "width":
                    request["bridge"]["deck_total_width_mm"] = 9990
                elif issue == "duplicate":
                    outline["left"].insert(2, outline["left"][1][:])
                elif issue == "edge":
                    outline["deck_edges_mm"][0] = 100
                elif issue == "missing_side":
                    del outline["right"]
                elif issue == "obstacle":
                    outline["obstacles"] = [[500, 500, 100, 100]]
                result = solve(request)
                self.assertEqual(result["status"], "INPUT_REQUIRED")
                self.assertFalse(result.get("selected"))

    def test_polygon_gap_includes_edge_crossings_and_containment(self):
        a = [(0, 0), (4, 0), (4, 2), (0, 2)]
        for b, gap in [
            ([(1, -1), (2, -1), (2, 3), (1, 3)], 0),
            ([(1, 1), (2, 1), (2, 1.5)], 0),
            ([(7, 0), (8, 0), (8, 1)], 3),
        ]:
            self.assertAlmostEqual(poly_gap(a, b)[0], gap)
            self.assertAlmostEqual(poly_gap(b, a)[0], gap)

    def test_reject_stale_request_even_when_geometry_unchanged(self):
        req = case(4)
        result = solve(req)
        ids = result["selected"]["design_sha256"], result["request_sha256"]
        req["options"] = {"deflection_reserve_pct": 5}
        self.assertEqual(solve(req)["selected"]["design_sha256"], ids[0])
        with self.assertRaises(ValueError):
            verified_selection(req, *ids)


class RequirementTests(unittest.TestCase):
    def test_quantity_conversion_and_provenance(self):
        text = "轨距 4.2米，额定载荷1.6吨，梁高315厘米"
        model = {"facts": [{"key": "rail_gauge_mm", "quote": "轨距 4.2米"}]}
        result = extract(text, model)
        self.assertFalse(result["review"])
        self.assertEqual(result["source"], "LLM_WITH_LOCAL_CHECKS")
        self.assertEqual(result["bridge"]["rail_mode"], "fixed")
        self.assertEqual(result["bridge"]["rail_gauge_mm"], 4200)
        self.assertEqual(result["bridge"]["girder_height_mm"], 3150)
        self.assertAlmostEqual(result["bridge"]["rated_load_kn"], 15.69064)
        for fact in result["evidence"]:
            self.assertIn(fact["quote"], text)

    def test_percentage_before_or_after_deflection_has_same_effect(self):
        for phrase in ("保留5%挠度余量", "至少预留5％的悬臂挠度裕量", "挠度余量不低于 5%", "悬臂挠度留出5%"):
            v=extract("固定轨距4.6m，载荷20kN，"+phrase)
            self.assertEqual(v["review"], [], phrase)
            self.assertEqual(v["options"]["deflection_reserve_pct"],5)
            self.assertEqual(v["bridge"]["rail_gauge_mm"],4600)
    def test_unresolved_or_reversed_percentages_stop_writeback(self):
        for phrase in ("挠度余量不超过5%", "取消5%挠度余量", "挠度余量-5%", "调大5%", "挠度余量5%以下", "预留110%的挠度余量"):
            v=extract("载荷20kN，"+phrase)
            self.assertTrue(v["review"],phrase)
            self.assertNotIn("deflection_reserve_pct",v["options"])
    def test_height_bounds_and_deflection_preference(self):
        result = extract("安装高度可在2米至2.1米，悬臂挠度留出 8%")
        self.assertEqual(result["options"]["walkway_range_mm"], [2000, 2100])
        self.assertEqual(result["options"]["deflection_reserve_pct"], 8)

    def test_ambiguous_or_missing_dimensions(self):
        for text in ["轨距4200mm，轨距4600mm", "轨距4200", "自由布轨，轨距4200mm"]:
            with self.subTest(text=text):
                result = extract(text)
                self.assertTrue(result["review"])
                self.assertNotIn("rail_gauge_mm", result["bridge"])
        for text in ["桥宽-15m", "梁高15kN", "载荷20米"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                extract(text)

    def test_model_must_quote_the_right_field_and_exactly_one_measurement(self):
        text = "桥宽16.44m，梁高3.4米"
        for source, key, quote in [
            (text, "deck_total_width_mm", "桥宽16.45m"),
            (text, "deck_total_width_mm", text),
            ("桥宽16.44m", "girder_height_mm", "桥宽16.44m"),
            ("桥宽16.44m", "girder_height_mm", "16.44m"),
        ]:
            with self.subTest(key=key, quote=quote):
                try:
                    result = extract(source, {"facts": [{"key": key, "quote": quote}]})
                except ValueError:
                    continue
                self.assertTrue(result["review"])

    def test_negations_cannot_be_silently_inverted(self):
        for phrase, group, key in [
            ("不要求登临", "options", "require_corner"),
            ("不允许调长", "options", "allow_arm"),
            ("禁止调长", "options", "allow_arm"),
            ("不得斜臂微调", "options", "allow_arm"),
            ("斜臂不可调长", "options", "allow_arm"),
            ("不采用风嘴", "bridge", "is_streamlined_box"),
            ("不用风嘴", "bridge", "is_streamlined_box"),
            ("无风嘴箱梁", "bridge", "is_streamlined_box"),
            ("不设风嘴", "bridge", "is_streamlined_box"),
        ]:
            with self.subTest(phrase=phrase):
                result = extract(phrase)
                if not result["review"]:
                    self.assertIs(result[group].get(key), False)

    def test_reach_lower_bound_cannot_become_upper_bound(self):
        result = extract("检修距离至少3500mm")
        self.assertTrue(result["review"])

    def test_wing_underside_is_one_target(self):
        self.assertEqual(extract("检修翼缘底面")["bridge"]["inspection_targets"], ["wing_soffit"])

    def test_side_specific_targets_must_not_be_applied_to_both_sides(self):
        for text in ["只检修左侧腹板", "左侧检修腹板，右侧仅避让", "仅检查右翼缘",
                     "左侧翼缘需要检查", "单侧检修腹板", "不要求梁底检修，仅翼缘"]:
            with self.subTest(text=text):
                result = extract(text)
                self.assertTrue(result["review"])
                self.assertNotIn("inspection_targets", result["bridge"])

    def test_bilateral_inspection_preserves_targets_and_positive_intents(self):
        for phrase in ["两侧", "双侧", "左右侧", "左右两侧"]:
            with self.subTest(phrase=phrase):
                result = extract(f"带风嘴的流线型箱梁，允许调长，检查梁底和{phrase}斜腹板及翼缘底面")
                self.assertFalse(result["review"])
                self.assertTrue(result["bridge"]["is_streamlined_box"])
                self.assertTrue(result["options"]["allow_arm"])
                self.assertEqual(result["bridge"]["inspection_targets"], ["soffit", "web", "wing_soffit"])

    def test_prohibition_affects_actual_selection(self):
        req = case(1)
        req["options"] = {"n2": 5}
        parsed = extract("普通箱梁不用风嘴，禁止调长")
        self.assertFalse(parsed["review"])
        self.assertIs(parsed["bridge"]["is_streamlined_box"], False)
        req["options"].update(parsed["options"])
        self.assertEqual(solve(req)["status"], "NO_LAYOUT")


class ImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = solve(case(8))
        cls.dxf = dxf_text(result["geometry"], result["selected"])

    def test_csv_both_sides_and_sequential_indices(self):
        csv = "侧别,点号,向外距离_mm,相对梁底高度_mm,到达该点的段名,桥缘相对梁底高度_mm\n"
        rows = ("左侧,0,0,0,起点,3400\n左侧,1,3700,0,梁底,3400\n"
                "左侧,2,5500,2950,腹板,3400\n左侧,3,8220,3150,翼缘底,3400\n")
        both = csv + rows + rows.replace("左侧", "右侧")
        profile = import_profile(both, ".csv")["outline"]
        self.assertEqual(profile["left"], profile["right"])
        self.assertEqual(profile["left"][1], [3700, 0, "梁底"])
        request = case(8)
        request["outline"] = profile
        request["options"] = {}
        self.assertEqual(solve(request)["selected"]["arm_mm"], 10)
        for invalid in [csv + rows, both.replace("右侧,1", "右侧,2"),
                        both.replace("梁底,3400", "梁底,3500")]:
            with self.subTest(csv=invalid), self.assertRaises(ValueError):
                import_profile(invalid, ".csv")

    def test_dxf_preserves_asymmetric_vertices_and_target_labels(self):
        parsed = import_profile(self.dxf, ".dxf")
        self.assertEqual(parsed["pending"], 0)
        self.assertEqual(parsed["girder_height_mm"], 3400)
        self.assertEqual(parsed["outline"], case(8)["outline"])

    def test_dxf_unknown_units_bulge_and_unsupported_obstacle(self):
        for old, new in [
            ("$INSUNITS\n70\n4", "$INSUNITS\n70\n0"),
            ("BRIDGE\n100\nAcDbPolyline", "BRIDGE\n100\nAcDbPolyline\n42\n0.2"),
            ("0\nENDSEC\n0\nEOF", "0\nCIRCLE\n8\nOBSTACLE\n10\n0\n20\n0\n40\n100\n0\nENDSEC\n0\nEOF"),
        ]:
            with self.subTest(edit=new):
                self.assertIn(old, self.dxf)
                with self.assertRaises(ValueError):
                    import_profile(self.dxf.replace(old, new), ".dxf")


def fake_fe(response, passed=True):
    return {
        "audit": {
            "limits": {"lim_cant_mm": 18.146},
            "static_stiffness": {"step": "LC5", "cant_limit_mm": 18.146, "cant_mm": response},
            "key_responses": {"lc2_uytip_mm": 35.0},
            "overall_pass": passed, "checks": {}, "violations": [] if passed else ["挠度超限"],
        },
        "runs": {"nominal": {"status": passed}, "calibrated": {"status": passed}},
    }


class OfflinePipelineTests(unittest.TestCase):
    def test_deflection_preference_uses_absolute_response(self):
        for response in (17.839, -17.839):
            trial = {"violations": []}
            audit = fake_fe(response)["audit"]
            self.assertTrue(pipeline.postcheck(trial, audit, {}))
            self.assertFalse(pipeline.postcheck(trial, audit, {"deflection_reserve_pct": 5}))
            self.assertEqual(trial["status"], "PREFERENCE_REJECTED")
            self.assertAlmostEqual(trial["required_limit_mm"], 18.146 * .95)

    def test_nonfinite_response_cannot_pass(self):
        result, solver = self.run_stubbed(case(4), [fake_fe(float("nan"))])
        self.assertEqual(result["status"], "SOLVER_ERROR")
        self.assertNotIn("final_selection", result)
        solver.assert_called_once()

    def test_readback_can_only_tighten_search(self):
        result = solve(case(1))
        req, choice = result["request"], result["selected"]
        snapshot = deepcopy(req)
        ok = {"lower_mm": 155, "status": "LOWER_BOUND_AT_LEAST_LIMIT"}
        low = {"lower_mm": 148, "status": "BOUNDS_STRADDLE"}
        self.assertIsNone(pipeline.adjust_from_readback(req, choice, ok, choice["width_mm"]))
        retry = pipeline.adjust_from_readback(req, choice, low, choice["width_mm"])
        self.assertEqual(req, snapshot)
        self.assertGreater(retry["request"]["options"]["min_reserve_mm"], 0)
        self.assertNotEqual(retry["selected"]["design_sha256"], choice["design_sha256"])
        self.assertEqual(retry["selected"]["spec"], choice["spec"])

    def run_stubbed(self, request, responses):
        first = solve(request)
        runs = MagicMock()
        (runs / "BI_test01").exists.return_value = False
        with (patch.object(pipeline, "RUNS", runs), patch.object(pipeline, "save"),
              patch.object(pipeline, "solve_fe", side_effect=responses) as solver,
              patch.object(pipeline, "generate_native") as cad, patch("builtins.print")):
            result = pipeline.execute(request, first["selected"]["design_sha256"],
                                      first["request_sha256"], series="BI_test01", native=False)
        cad.assert_not_called()
        self.assertFalse(result["whole_vehicle_verified"])
        self.assertEqual(result["cad_status"], "NOT_RUN")
        return result, solver

    def test_retry_section_without_changing_load_or_gauge(self):
        result, solver = self.run_stubbed(case(4), [fake_fe(20.08, False), fake_fe(18)])
        self.assertEqual(result["status"], "FE_PASSED_REVIEW")
        self.assertEqual([(t["spec"], t["status"]) for t in result["trials"]],
                         [("S0", "MECHANICS_REJECTED"), ("S1", "MECHANICS_PASSED")])
        self.assertEqual(solver.call_count, 2)
        for call in solver.call_args_list:
            bridge = call.args[0]["bridge"]
            self.assertEqual(bridge["rated_load_kn"], 20)
            self.assertEqual(bridge["rail_gauge_mm"], 4600)

    def test_locked_section_cannot_upgrade_itself(self):
        req = dict(case(4), options={"spec": "S0"})
        result, solver = self.run_stubbed(req, [fake_fe(20.08, False)])
        self.assertEqual(result["status"], "NO_FE_PASS")
        solver.assert_called_once()

    def test_solver_failure_is_not_a_structural_rejection(self):
        result, solver = self.run_stubbed(case(4), RuntimeError("solver unavailable"))
        self.assertEqual(result["status"], "SOLVER_ERROR")
        self.assertEqual(result["trials"][0]["status"], "SOLVER_ERROR")
        solver.assert_called_once()


if __name__ == "__main__":
    unittest.main()
