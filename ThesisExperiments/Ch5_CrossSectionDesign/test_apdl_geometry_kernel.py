"""Offline checks of emitted commands, physical inputs and cooperative stop boundaries."""
from collections import defaultdict
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import patch

import apdl_geometry_kernel as kernel
import build_parametric_apdl as apdl
import closed_loop_runner as runner
import llm_closed_loop_engine as engine
import run_section_design as section
from design_contract import normalize_design
from project_loads import candidate_params
from solver_execution_lock import SearchCancelled, cancel_requested
from test_profile_lab import case, solve


class OfflineCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=apdl.DEFAULT_RUNS)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.macro = self.root / "test.mac"


class GeometryTests(OfflineCase):
    def test_all_nominal_commands(self):
        for n1 in range(2, 8):
            for n2 in range(3, 8):
                with self.subTest(n1=n1, n2=n2):
                    meta = apdl.generate_apdl_macro(apdl.ApdlDesignParams(n1, n2), self.macro)
                    text = self.macro.read_text(encoding="ascii")
                    for chord in ("UPPER", "LOWER"):
                        self.assertIn(f"SECDATA,{chord}_H,{chord}_B,{chord}_T,", text)
                    points, lines = kernel.parse_beams(text)
                    self.assertEqual((len(points), len(lines)), (meta["kps"], meta["lines"]))
                    edges, rails, treads, links = set(), defaultdict(list), [], defaultdict(set)
                    for i, j, sec, _ in lines:
                        a, b = points[i], points[j]
                        self.assertNotEqual(a, b)
                        edge = frozenset((a, b))
                        self.assertNotIn(edge, edges)
                        edges.add(edge)
                        if {a[2], b[2]} == {50, 1300} and a[:2] == b[:2]:
                            treads.extend((i, j))
                        if sec != 19 or a[2] != b[2] or a[2] not in (50, 1300):
                            continue
                        if a[0] == b[0]:
                            links[i].add(j)
                            links[j].add(i)
                        elif min(a[1], b[1]) > 650:
                            sign = -1 if a[0] < 3277.5 else 1
                            rail = rails[sign, a[2]]
                            self.assertGreater(sign*(b[0]-a[0]), 0)
                            if rail:
                                self.assertEqual(rail[-1], i)
                            else:
                                rail.append(i)
                            rail.append(j)
                    self.assertEqual(len(rails), 4)
                    self.assertEqual(len(treads), 4*(meta["n_steps_per_side"]+1))
                    stations = set().union(*rails.values())
                    self.assertTrue(all(len(links[k] & stations) == 1 for k in treads))
                    self.assertEqual(len(meta["p12_stringers"]), 4)
                    self.assertEqual(meta["p12_backward_segments"], 0)
                    self.assertEqual(meta["chord_guard"]["paths"], 8)
                    self.assertTrue(meta["chord_guard"]["ok"])
                    self.assertIs(meta["p16_support_verified"], False)
                    self.assertEqual(meta["convention_version"], kernel.CONVENTION_VERSION)

    def test_registered_and_premerged_links(self):
        for h, arm, field in [(80, 80.01, "registered_stations"), (70, 63.29, "shared_ties")]:
            p = apdl.ApdlDesignParams(arm_delta_mm=arm, upper_b=h, upper_h=h, lower_b=h, lower_h=h)
            meta = apdl.generate_apdl_macro(p, self.macro)
            seats = meta["p12_seats"]
            self.assertEqual(len(seats[field]), 4)
            self.assertEqual(seats["link_count"], 48)
            points, lines = kernel.parse_beams(self.macro.read_text("ascii"))
            for record in seats.get("registered_stations", []):
                self.assertLessEqual(record["projected_separation_mm"], .05)
                self.assertNotIn(record["temporary"], points)
                self.assertTrue(any({i,j} == {record["retained"], record["tread"]} for i,j,_,_ in lines))

    def test_reject_fold_duplicate_zero_and_detached_link(self):
        p = apdl.ApdlDesignParams()
        apdl.generate_apdl_macro(p, self.macro)
        points, lines = kernel.parse_beams(self.macro.read_text("ascii"))
        link = next(e for e in lines if e[2] == 19 and points[e[0]][2] == points[e[1]][2] == 50
                    and points[e[0]][0] == points[e[1]][0])
        for bad in (lines+[lines[0]], lines+[(1, 1, 19, 0)], [e for e in lines if e != link]):
            with self.assertRaises(ValueError):
                kernel.audit_beams(points, bad, 12)
        k, edges, _, _ = apdl.build_spliced_wireframe(4, 5)
        # Move an internal frame tie past its neighbour without tilting any tread link.
        i, j, _, _ = next(e for e in edges if kernel._stringer_id(k[e[0]-1], k[e[1]-1], e[2])
                          and k[e[0]-1][0] < -1200 and any(
                              e[0] in link[:2] and abs(k[link[0]-1][2]-k[link[1]-1][2]) == 50
                              for link in edges))
        k[i-1] = (k[j-1][0]-1, *k[i-1][1:])
        with self.assertRaisesRegex(RuntimeError, "Folded"):
            kernel.audit_stringers(k, edges)
        # A finite change of station order is mapped. A sub-0.6 mm
        # residual at the transverse seat still requires explicit review.
        p = apdl.ApdlDesignParams(arm_delta_mm=-75.6)
        with self.assertRaisesRegex(ValueError, "P20 and first upright"):
            apdl.generate_apdl_macro(p, self.root / "rejected.mac")
        self.assertFalse((self.root / "rejected.mac").exists())

    def test_audit_persists_geometry_evidence(self):
        def finish(*args, **kwargs):
            (self.root/"metrics.csv").write_text("metric,value\nmass_tot_kg,6000\n", encoding="ascii")
            (self.root/"mock.out").write_text("ANSYS RUN COMPLETED", encoding="ascii")
            return apdl.subprocess.CompletedProcess([], 0, "", "")
        with patch.object(apdl.subprocess, "run", side_effect=finish), \
                patch.object(apdl, "archive_completed_results"):
            result = apdl.run_parametric_apdl(apdl.ApdlDesignParams(), self.root, jobname="mock")
        meta = json.loads((self.root/"apdl_audit.json").read_bytes())["meta"]
        for key in ("p12_stringers","p12_backward_segments","chord_guard","convention_version","p16_support_verified"):
            self.assertEqual(meta[key], result["meta"][key])

    def test_convention_and_hashes(self):
        root = Path(__file__).resolve().parents[2]
        lock = json.loads((root / "docs/physics_convention_lock.json").read_bytes())
        self.assertEqual(lock["convention_version"], kernel.CONVENTION_VERSION)
        models = lock["models"]
        template = models["v3_template_current"]
        self.assertEqual(sha256((root/template["path"]).read_bytes()).hexdigest().upper(), template["sha256"])
        for path in models["ch3_historical"]["bindings"]:
            self.assertIn(models["ch3_historical"]["sha256"], (root/path).read_text("utf-8"))
        self.assertIsNone(models["v4_clean_target"]["sha256"])
        self.assertEqual(len(lock["level_c"]), 6)
        for row in lock["live_load"]["cases"]:
            self.assertEqual([v*20 for v in row["rated_fractions"]], row["zones_kn"])
            self.assertEqual(sum(row["zones_kn"]), row["resultant_kn"])


class InputTests(OfflineCase):
    def test_cli_rechecks_exact_profile_before_evaluation(self):
        for number in (1, 8):
            design = solve(case(number))["selected"]["design"]
            design["bridge"]["wind_q_pa"] = 150
            self.invoke(design, str(number), True)
            if number == 1:
                design["outline"] = {"obstacles": [[8400, 3100, 8600, 3400]]}
                self.invoke(design, "blocked", False)

    def invoke(self, design, tag, allowed):
        path = self.root / "input.json"
        path.write_text(json.dumps(design), encoding="utf-8")
        audit = self.root / "mock.json"
        def fake(n1, n2, spec, live, measured, *args):
            self.assertEqual(spec["arm_delta_mm"], design["arm_delta_mm"])
            self.assertEqual(spec["outline"], design.get("outline"))
            self.assertEqual(spec["wind_q_pa"], 150)
            params = candidate_params(n1, n2, spec, live, measured)
            audit.write_text(json.dumps({"params": asdict(params)}), encoding="utf-8")
            return dict(audit_path=str(audit), overall_pass=True, mass_suspended_kg=1, source="mock")
        with patch.object(section, "RUNS_ROOT", self.root), patch("builtins.print"), \
                patch("sys.argv", ["run_section_design.py","apdl","--tag",tag,"--spec",str(path)]), \
                patch("design_search.evaluate_apdl_calibrated", side_effect=fake) as evaluate:
            if allowed:
                section.main()
                self.assertEqual(evaluate.call_count, 2)
                self.assertEqual(json.loads(audit.read_bytes())["params"]["wind_q_pa"], 150)
            else:
                with self.assertRaisesRegex(ValueError, "geometry constraints"):
                    section.main()
                evaluate.assert_not_called()

    def test_joint_screen_cannot_reuse_a_layout_with_an_obstacle(self):
        from joint_candidates import geometry_matrix
        from envelope_solver import BridgeCrossSectionInput
        design = solve(case(1))["selected"]["design"]
        bridge = BridgeCrossSectionInput(**design["bridge"])
        spec = dict(spec_id="test", chord_h_mm=80., arm_delta_mm=10.)
        def layouts(spec):
            return {(row["n1"], row["n2"]) for row in geometry_matrix(bridge, [spec])["candidates"]}
        self.assertIn((4,5), layouts(spec))
        self.assertNotIn((4,5), layouts(dict(spec, outline={"obstacles": [[8400,3100,8600,3400]]})))

    def test_cache_rejects_old_convention_or_changed_project(self):
        spec = dict(engine.load_leak_free_catalog()[0], arm_delta_mm=10., wind_q_pa=150.)
        params = candidate_params(4, 5, spec, 20, True)
        meta = apdl.generate_apdl_macro(params, self.macro)
        text = self.macro.read_text("ascii")
        self.assertIn("WIND_Q_PA = 150.000", text)
        path = self.root/"shared_closed_loop"/"apdl_audit.json"
        path.parent.mkdir()
        def save():
            path.write_text(json.dumps(dict(ok=True, ansys_errors=0, params=asdict(params), meta=meta)),
                            encoding="utf-8")
        def lookup(**changes):
            return engine._find_matching_calibrated_audit(4, 5, dict(spec, **changes), 20, True)
        with patch.object(engine, "RUNS_ROOT", self.root), patch.object(apdl, "missing_apdl_evidence", return_value=[]):
            save()
            self.assertEqual(lookup(), path)
            self.assertIsNone(lookup(wind_q_pa=125.))
            self.assertIsNone(lookup(arm_delta_mm=0.))
            del meta["convention_version"]
            save()
            self.assertIsNone(lookup())

    def test_cache_and_execution_share_inputs(self):
        spec = dict(engine.load_leak_free_catalog()[0], arm_delta_mm=10., wind_q_pa=150.)
        class Stop(Exception):
            pass
        with patch.object(engine, "RUNS_ROOT", self.root), \
                patch.object(apdl, "generate_apdl_macro", wraps=apdl.generate_apdl_macro) as gen, \
                patch.object(engine, "run_parametric_apdl", side_effect=Stop) as run, patch("builtins.print"):
            with self.assertRaises(Stop):
                engine.evaluate_apdl_calibrated(4, 5, spec, 20, True, self.root, "candidate")
            actual = run.call_args.args[0]
            self.assertEqual((actual.arm_delta_mm, actual.wind_q_pa), (10,150))
            self.assertEqual([c.args[0] for c in gen.call_args_list], [actual, actual])
        for pressure, expected in [(None,125), (0,0), (119.025,119.025)]:
            inputs = dict(spec, wind_q_pa=pressure)
            self.assertEqual(candidate_params(4,5,inputs,20,True).wind_q_pa, expected)
        d = solve(case(1))["selected"]["design"]
        self.assertNotIn("wind_q_pa", normalize_design(d)["bridge"])
        for bad in (True, -1, float("nan"), 150.0001):
            with self.assertRaises(ValueError):
                normalize_design(dict(d, bridge=dict(d["bridge"], wind_q_pa=bad)))


class CancellationTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(cancel_requested.clear)
        answers = patch.object(runner, "answers", Queue())
        answers.start()
        self.addCleanup(answers.stop)

    def test_cancel_and_eof_wake_waiting_reader(self):
        for line in ('{"kind":"cancel"}\n', ''):
            cancel_requested.clear()
            runner.read_control(StringIO(line))
            self.assertTrue(cancel_requested.is_set())
            self.assertIsNone(runner.answers.get_nowait())

    def test_cancel_during_first_step_blocks_followup(self):
        def current(*args, **kwargs):
            runner.read_control(StringIO('{"kind":"cancel"}\n'))
            finished.append("step completed")
            return {"ok": True}
        finished = []
        spec = engine.load_leak_free_catalog()[0]
        with patch.object(engine, "RUNS_ROOT", self.root), patch("builtins.print"), \
                patch.object(engine, "_find_matching_calibrated_audit", return_value=None), \
                patch.object(engine, "run_parametric_apdl", side_effect=current) as run:
            for measured in (False, True):
                with self.assertRaises(SearchCancelled):
                    engine.evaluate_apdl_calibrated(4,5,spec,20,measured,self.root,"test")
            self.assertEqual(finished, ["step completed"])
            run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
