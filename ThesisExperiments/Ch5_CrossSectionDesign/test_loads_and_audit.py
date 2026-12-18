"""Offline checks of the load plan, APDL commands and independent postprocessing."""
import copy
import json
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import numpy as np

import build_parametric_apdl as ap
import fea_post_audit as post
import wind_distribution as wind
from load_cases import evaluate_layers, step_map


def static(p):
    cmd, meta = ap.render_apdl_macro(p)
    return cmd.split("! --- [8]")[1].split("! --- [9]")[0], meta


class Loads(unittest.TestCase):
    def test_legacy_seven_solves_with_exclusive_substeps(self):
        cmd, meta = ap.render_apdl_macro(ap.ApdlDesignParams())
        steps = cmd.split("! --- [8]")[1].split("! --- [9]")[0]
        self.assertEqual(steps.splitlines().count("SOLVE"), 7)
        self.assertEqual(meta["static_result_times"], [1, 2, 3, 4, 5, 6, 6.5, 7])
        self.assertIsNone(meta["wind_plan"])
        self.assertIn("NSUBST,2,2,2", steps)
        for part, values in ((35, ("P_STAND_MPA", "0.")), (17, ("0.", "P_STAND_MPA"))):
            for j, value in enumerate(values, 2):
                self.assertIn(f"FP{part}({j},1)={value}\n", steps)
            self.assertIn(f"SFE,ALL,2,PRES,1,%FP{part}%", steps)
        self.assertIn("SET,7,2", cmd)
        self.assertIn("MAX(SH_LC7_P35,SH_LC7_P17)", cmd)

    def test_full_order_and_zone_balance(self):
        for n1, n2, mode in ((4, 5, "plate"), (3, 4, "feet"), (5, 6, "nodes"), (4, 7, "plate")):
            with self.subTest(shape=(n1, n2)):
                p = ap.ApdlDesignParams(n1=n1, n2=n2, full_envelope=True, live_total_n=20000.,
                                        eccentric_ratio=1., end_load_mode=mode)
                cmd, meta = static(p)
                plan = meta["load_plan"]["steps"]
                self.assertEqual(cmd.splitlines().count("SOLVE"), 11)
                self.assertEqual(list(plan), "LC1 LC2 LC3 LC4 LC5 LC6 LC7_P35 LC7_P17 LC8 LC9 LC10".split())
                self.assertEqual(meta["step_map"], step_map(True))
                self.assertEqual(meta["wind_plan"]["method"], "tributary")
                self.assertFalse(plan["LC5"]["gravity"])
                self.assertEqual(plan["LC6"]["live_n"], 0)
                self.assertEqual(meta["p12_backward_segments"], 0)
                for step, side, factors in (("LC2", "L", [1, .7]), ("LC8", "R", [1, .7]),
                                            ("LC9", "L", [-.7, -1]), ("LC10", "R", [-.7, -1])):
                    self.assertEqual(plan[step]["zones_n"], {"mid": 10000, side: 10000})
                    self.assertEqual(plan[step]["wind_weights"], factors)
                    block = cmd.split("! === "+step+" ===")[1].split("SOLVE")[0]
                    for plane, value in enumerate(factors, 1):
                        self.assertIn(f"FZ_WIND_TOT*({value:.2f}/1.70)*WRAW(IWN,{plane})", block)
                    if mode == "plate":
                        self.assertIn("EL_P16_"+side, block)
                        self.assertIn("2.0*LIVE_END_N/731900.0", block)

    def test_footprints_are_separate_and_mesh_fitted(self):
        for size in (100., 200.):
            p = ap.ApdlDesignParams(full_envelope=True, lc7_footprint_mm=size)
            cmd, meta = ap.render_apdl_macro(p)
            self.assertIn(f"P_STAND_MPA = F_STAND_N/{size**2:.1f}", cmd)
            self.assertIn(f"ST_Z(1) = 75.0, {675-size/2:.1f}, {675+size/2:.1f},", cmd)
            for part in (35, 17):
                name = f"LC7_P{part}"
                block = cmd.split(f"! === {name} ===")[1].split("SOLVE")[0]
                self.assertIn(f"CMSEL,S,EL_DK{part}_PATCH", block)
                self.assertEqual(block.count("SFE,ALL,2,PRES"), 1)
                self.assertIn("SFEDELE,ALL,ALL,PRES", block)
                self.assertEqual(meta["load_plan"]["steps"][name]["zones_n"], {f"P{part}": 3500.})

    def test_factored_test_loads_and_explicit_wind(self):
        p = ap.ApdlDesignParams(full_envelope=True, test_load_split="jtt1430_split",
                                wind_q_pa=150., wind_cx=1.7, live_total_n=20000.)
        cmd, meta = static(p)
        loads = meta["load_plan"]
        self.assertAlmostEqual(loads["steps"]["LC9"]["wind_fz_n"], -150*1.7*loads["wind_anet_m2"])
        for case, factor in (("LC3", 1.25), ("LC4", 1.5)):
            values = loads["steps"][case]
            point = values["point"]
            self.assertAlmostEqual(point["force_n"], 3500*factor)
            self.assertAlmostEqual(sum(values["zones_n"].values()), 16500*factor)
            self.assertAlmostEqual(values["live_n"], 20000*factor)
            self.assertAlmostEqual(point["pressure_mpa"]*sum(point["uniform_area_mm2"].values()), 16500*factor)
            self.assertIn(f"F,NTEST,FY,-{3500*factor:.6f}", cmd)
        self.assertIn("CMSEL,A,EL_DK_P16", cmd)

    def test_reject_bad_physical_inputs(self):
        for bad in (dict(wind_cx=0), dict(lc7_footprint_mm=150), dict(wind_distribution_mode="guess"),
                    dict(full_envelope=1), dict(wind_q_pa=float("nan")), dict(task_limit_mm=-1),
                    dict(test_load_split="unknown"), dict(test_load_split="jtt1430_split", live_total_n=3000)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ap.ApdlDesignParams(**bad).resolved()


class Wind(unittest.TestCase):
    def test_arbitrary_subdivision_preserves_first_moments(self):
        p = ap.ApdlDesignParams()
        lines = [(1, 2, 11, 0), (3, 4, 13, 0)]
        kps = [(0, 0, 0), (300, 400, 0), (900, 100, 1350), (600, 500, 1350)]
        plan = wind.schedule(p, kps, lines)
        self.assertEqual(wind.face_factors(-1), (-.7, -1.))
        self.assertIn("ESLL,S", wind.apdl_table(plan))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"wind_faces.csv"
            for cuts in ([0., 1.], [0., .02, .14, .97, 1.], np.linspace(0., 1., 39)):
                rows = []
                for plane, (i, j, sec, _) in enumerate(lines, 1):
                    a, b = np.asarray(kps[i-1]), np.asarray(kps[j-1])
                    weights = np.zeros(len(cuts))
                    half = np.diff(cuts)*np.linalg.norm(a-b)*wind.nominal_widths(p)[sec]/2
                    weights[1:] += half
                    weights[:-1] += half
                    for t, weight in zip(cuts, weights):
                        rows.append([plane, len(rows)+1, *(a+t*(b-a)), weight])
                np.savetxt(path, rows, fmt="%.9f", delimiter=",")
                result = wind.check_wind_faces(path, plan)
                self.assertTrue(all(x["centroid_error_mm"] < .001 for x in result))
                self.assertEqual([round(x["weight_mm2"]) for x in result], [35000, 25000])
            for index, change in ((1, -1), (2, 2.), (4, 1.), (5, 10.)):
                bad = copy.deepcopy(rows)
                bad[1][index] += change
                np.savetxt(path, bad, fmt="%.9f", delimiter=",")
                with self.assertRaises(ValueError):
                    wind.check_wind_faces(path, plan)

    def test_unknown_or_degenerate_members_fail_closed(self):
        pts = [(0., 0., 0.), (0., 0., 0.), (0., 1., 0.)]
        for j, sec in ((2, 11), (3, 999)):
            with self.assertRaisesRegex(ValueError, "Invalid wind member"):
                wind.schedule(ap.ApdlDesignParams(), pts, [(1, j, sec, 0)])


class Evaluation(unittest.TestCase):
    def setUp(self):
        self.p = ap.ApdlDesignParams(full_envelope=True, task_limit_mm=48.)
        self.metrics = dict(l_span_mm=4000, l_cant_mm=8000, lc5_uymid_mm=-7, lc5_uytip_mm=-29,
                            lc5_mid_fixed_mm=-4, lc5_left_fixed_mm=-10, lc5_right_fixed_mm=-16)
        for step in step_map(True):
            for suffix, value in (("smain_mpa", 100.), ("uytip_mm", -35.), ("usum_mm", 42.),
                                  ("global_uymin_mm", -40.), ("global_usum_mm", 44.)):
                self.metrics[step.lower()+"_"+suffix] = value
        self.metrics.update(lc1_smain_mpa=239.9, lc8_smain_mpa=260., lc3_smain_mpa=291.,
                            lc9_global_uymin_mm=-47., lc10_global_usum_mm=53.)

    def test_three_layers_and_independent_combination_limits(self):
        ev = evaluate_layers(self.metrics, self.p)
        self.assertTrue(ev["static_stiffness"]["ok"])
        self.assertEqual(ev["static_stiffness"]["cant_mm"], 16)
        self.assertEqual(ev["combined_response"]["global_down_mm"]["step"], "LC9")
        self.assertEqual(ev["combined_response"]["global_usum_mm"]["step"], "LC10")
        self.assertTrue(ev["task_specific"]["ok"])
        self.assertIsNone(evaluate_layers(self.metrics, replace(self.p, task_limit_mm=None))["task_specific"]["ok"])
        self.assertFalse(ev["combo_a_conservative_screen_ok"])
        for code, key, cap in (("A", "lc1_smain_mpa", 239.9), ("B", "lc10_smain_mpa", 264.9),
                               ("C", "lc4_smain_mpa", 291.)):
            self.assertTrue(ev["stress_combinations"][code]["ok"])
            self.assertEqual(ev["stress_combinations"][code]["limit_mpa"], cap)
            altered = evaluate_layers({**self.metrics, key: cap+.001}, self.p)
            self.assertFalse(altered["stress_combinations"][code]["ok"])
        self.metrics.update(lc5_mid_fixed_mm=-7., lc5_left_fixed_mm=-31., lc2_global_uymin_mm=-49.)
        steel = evaluate_layers(self.metrics, self.p)
        self.assertFalse(steel["static_stiffness"]["ok"])
        self.assertFalse(steel["task_specific"]["ok"])
        al = evaluate_layers(self.metrics, replace(self.p, material="AL6061"))
        self.assertEqual(al["static_stiffness"]["cant_limit_mm"], 32.)
        self.assertEqual(al["static_stiffness"]["mid_limit_mm"], 8.)
        self.assertTrue(al["static_stiffness"]["ok"])

    def test_missing_step_cannot_be_accepted_as_full_envelope(self):
        missing = ap.missing_apdl_evidence(self.metrics, self.p)
        self.assertIn("lc7_p17_delta_rfy_n", missing)
        del self.metrics["lc9_smain_mpa"]
        self.assertIn("lc9_smain_mpa", ap.missing_apdl_evidence(self.metrics, self.p))


class RecordedResults(unittest.TestCase):
    """Replay only the checked-in scalar data. No CAD model, WLB drive or solver required."""
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).resolve().parents[2]/"docs"
        cls.record = json.loads((folder/"wave1_1c_loads_audit.json").read_bytes())
        cls.lock = json.loads((folder/"physics_convention_lock.json").read_bytes())

    def test_33_steps_match_the_lock_and_solver_metrics(self):
        lock = self.lock["wave1_1c"]
        self.assertEqual("0A-1C", self.record["convention_version"])
        self.assertEqual(ap.CONVENTION_VERSION, self.lock["convention_version"])
        self.assertEqual(lock["step_map"], step_map(True))
        self.assertEqual(len(self.record["cases"]), 3)
        for i, case in enumerate(self.record["cases"]):
            p = ap.ApdlDesignParams(**case["params"])
            metrics = case["metrics"]
            audit = ap.evaluate_apdl_metrics(metrics, p)
            self.assertEqual(audit["lc7_status"], "SPLIT_VERIFIED")
            for key in ("combined_response", "task_specific", "stress_combinations", "static_stiffness"):
                self.assertEqual(audit[key], case[key])
            self.assertEqual(case["lc7_max"], lock["lc7_max_mpa"][i])
            self.assertEqual(case["combined_response"]["global_down_mm"]["value"], lock["global_down_mm"][i])
            rst = case["fea_post_audit"]
            self.assertEqual(rst["clearance"]["ok"], lock["clearance_ok"][i])
            self.assertAlmostEqual(rst["clearance"]["minimum"]["clearance_mm"], lock["clearance_mm"][i], places=4)
            self.assertEqual(len(rst["steps"]), 11)
            for name, step in rst["steps"].items():
                self.assertEqual(step["index"], lock["step_map"][name])
                self.assertLess(max(map(abs, step["residual"][:3])), post.FORCE_TOL_N)
                self.assertLess(max(map(abs, step["residual"][3:])), post.MOMENT_TOL_NMM)
                self.assertAlmostEqual(step["ems"]["peak_mpa"], metrics[name.lower()+"_smain_mpa"], delta=.0001)
            for part in ("P35", "P17"):
                self.assertAlmostEqual(rst["steps"]["LC7_"+part]["delta_rfy_n"], 3500., delta=.01)
            self.assertEqual(case["archive_receipt"]["case_archived"], len(case["archive_files"]))
            self.assertTrue(case["archived_rst_rechecked"])

    def test_double_force_wrong_footprint_and_wrong_max_are_rejected(self):
        case = self.record["cases"][-1]
        p = ap.ApdlDesignParams(**case["params"])
        for key, wrong in (("lc7_p17_delta_rfy_n", 7000.), ("lc7_p35_area_mm2", 40000.), ("lc7_max", 0.)):
            with self.subTest(key=key):
                result = ap.evaluate_apdl_metrics({**case["metrics"], key: wrong}, p)
                self.assertEqual(result["lc7_status"], "INVALID")
                self.assertIn("LC7_MAX_MISMATCH" if key == "lc7_max" else "LC7_AREA_OR_FORCE_MISMATCH",
                              result["violations"])


class Readback(unittest.TestCase):
    def test_wrench_includes_restrained_rotations(self):
        x, y, z = post.ORIGIN
        np.testing.assert_allclose(post.wrench([x+3, y+4, z+5], [0, -6, 7], [1, 2, 3]),
                                   [0, -6, 7, 59, -19, -15])

    def test_ems_checks_both_ends_and_excludes_guard(self):
        class Fake:
            def element_solution_data(self, step, kind):
                if kind != "EMS":
                    raise AssertionError(kind)
                fields = np.zeros((2, 40))
                fields[0, list(post.EMS)] = [1, -3, 1, -7, -6, 5]
                fields[1, 30] = 900.
                return np.array([31, 60]), fields, None
        beams = np.zeros((2, 12), int)
        beams[:, 8] = (31, 60)
        beams[:, 3] = (21, 15)
        check = post._main_stress(Fake(), 0, beams, 18.)
        self.assertEqual((check["element"], check["section"], check["end"], check["abs_error_mpa"]),
                         (31, 21, "J", 0))

    def test_fixed_stations_survive_a_shift_of_the_governing_node(self):
        p = dict(node=91, xyz_mm=[1, 2, 3], reference="l_cant_mm", reference_mm=4000)
        points = dict(midspan=p, left_cantilever_tip=p, right_cantilever_tip=p, end_tower_top={"L": p, "R": p})
        nodes = np.array([35, 91])
        u = {"LC5": np.array([[0, 2, 0], [0, -4, 0]]), "LC9": np.array([[0, -6, 0], [0, 3, 0]])}
        tracks = post._fixed_stations({"LC5": {"points": points}}, nodes, u)
        self.assertEqual(tracks["left_cantilever_tip"]["uy_mm"], {"LC5": -4., "LC9": 3.})

    def test_open_and_solid_clearances_across_steps(self):
        ids = [924, 87]
        xyz = np.array([[30., 10., 33.], [74., 0., 11.]])
        disp = {"a": np.zeros_like(xyz), "b": np.array([[0, 0, 0], [-9, 0, 4]])}
        profile = [[40, -20], [60, -20], [60, 20], [40, 20], [40, -20]]
        audit = post.loaded_clearance(profile, ids, xyz, [2., 3.], disp, axis_x=50.)
        ctrl = audit["minimum"]
        self.assertEqual((ctrl["step"], ctrl["side"], ctrl["node"], ctrl["clearance_mm"]), ("b", "R", 87, 2.))
        self.assertEqual(ctrl["loaded_xyz_mm"], [65., 0., 15.])
        disp["b"][1, 0] = -20
        self.assertEqual(post.loaded_clearance(profile, ids, xyz, [2., 3.], disp)["minimum"]["clearance_mm"], -9.)
        self.assertEqual(post.loaded_clearance(profile[1:3], ids, xyz, [2., 3.], disp)["minimum"]["clearance_mm"], 3.)

    def test_ascii_copy_is_temporary_even_after_reader_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"中文.rst"
            src.write_bytes(b"fixture")
            with self.assertRaisesRegex(RuntimeError, "bad result"):
                with post.ascii_result(src, tmp) as path:
                    self.assertTrue(str(path).isascii())
                    self.assertEqual(path.read_bytes(), src.read_bytes())
                    raise RuntimeError("bad result")
            self.assertFalse(path.exists())
            self.assertEqual(src.read_bytes(), b"fixture")


if __name__ == "__main__":
    unittest.main()
