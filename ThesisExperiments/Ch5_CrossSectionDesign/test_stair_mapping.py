"""Regression checks for CAD upper-seed array mapping and report evidence."""
from dataclasses import asdict
from pathlib import Path
import json
import math
import tempfile
import unittest
from unittest.mock import patch

from build_parametric_apdl import (ApdlDesignParams, build_spliced_wireframe,
                                   generate_apdl_macro, stair_mapping)


def t4():
    return ApdlDesignParams(n1=4, n2=6, upper_b=80., upper_h=80., lower_b=80., lower_h=80.,
                            measured_web_override=True)


class StairMappingChecks(unittest.TestCase):
    def test_saved_adaptive_rungs_and_independent_upper_seed(self):
        sm = stair_mapping(t4())
        r = sm.rungs()
        self.assertEqual(len(r), 14)
        self.assertAlmostEqual(sm.pitch, 526.28891667, places=5)
        for actual, expected in [(r[0], (-878.06535, 809.41537)), (r[-2], (-6240.254, 4145.889)),
                                 (r[-1], (-6673.771, 4415.457))]:
            self.assertLess(math.dist(actual, expected), .002)
        self.assertAlmostEqual(math.dist(r[0], r[1]), 526.2889, places=3)
        self.assertGreater(math.dist(r[-2], r[-1]), 510.)
        self.assertAlmostEqual(sm.p18()[-1][1], 824.3635, places=2)
        self.assertEqual(stair_mapping(ApdlDesignParams(n2=6)).audit()["reference"], "nominal_unmeasured")

    def test_full_grid_transverse_members_and_fold_count(self):
        cases = [ApdlDesignParams(n1=i,n2=j) for i in range(2,8) for j in range(3,8)] + [t4()]
        for p in cases:
            with self.subTest(n1=p.n1, n2=p.n2, height=p.upper_h):
                sm = stair_mapping(p)
                k, lines, r, n = build_spliced_wireframe(p.n1, p.n2, chord_bh=sm.chord_bh)
                self.assertEqual(n, {3:6, 4:8, 5:11, 6:13, 7:15}[p.n2])
                self.assertAlmostEqual((n - 1)*sm.pitch-10*509.5467, (p.n2-5)*1220.)
                if (p.n1,p.n2) in ((3,4),(5,6)):
                    target = -345.91292 if p.n2==4 else -1395.91292
                    self.assertLess(math.dist(r[0],(target,802.12318)),.002)
                beams = [k[i-1][:2] for i,j,_,_ in lines if
                         {k[i-1][2], k[j-1][2]} == {50.,1300.} and k[i-1][:2] == k[j-1][:2]]
                self.assertEqual(len(beams), 2*(n+1))
                for x,y in r:
                    for u in (x, 6555-x):
                        self.assertEqual(sum(math.dist(q, (u,y)) < .01 for q in beams), 1)

    def test_script_anchors_and_no_false_upper_tie(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder)/"test.mac"
            record = generate_apdl_macro(t4(),f)
            s = f.read_text(encoding="ascii")
            self.assertIn("SBX(1) = -878.07",s)
            self.assertIn("Y16_PL = 7736.35",s)
            self.assertIn("X11_LO = -7117.459",s)
            self.assertIn("XFD_L = XF_L - 423.0",s)
            self.assertIn("stair_nodes,csv",s)
            self.assertIn("XBM_18B",s)
            self.assertIn("XFD_L = XF_L - 437.19820",s)
            self.assertFalse(record["stair_mapping"]["p18_connection_pending"])
            record = generate_apdl_macro(ApdlDesignParams(n2=6),f)
            self.assertNotIn("XBM_18B",f.read_text(encoding="ascii"))
            self.assertTrue(record["stair_mapping"]["p18_connection_pending"])
            generate_apdl_macro(ApdlDesignParams(),f)
            s = f.read_text(encoding="ascii")
            self.assertIn("SBX(9) = -4332.05",s)
            self.assertIn("XBM_18B",s)
            self.assertNotIn("10877.05",s)

    def test_joint_acceptance_blocks_stale_and_gap_cases(self):
        from design_contract import joint_acceptance
        from test_shared_design import design
        with patch("design_contract.check_cad_evidence",return_value={"evidence_complete":True,
                  "issues":[], "interference_count":0}), patch("design_contract.evidence_design_matches",
                  return_value=True), patch("build_parametric_apdl.evaluate_apdl_metrics",
                  return_value={"overall_pass":True}):
            for params in (t4(), ApdlDesignParams(measured_web_override=True)):
                d = design()
                d.update(n2=params.n2, chord_mm=[params.upper_b,params.upper_h,5], web_mm=5,col70_mm=5)
                params.live_total_n = d["bridge"]["rated_load_kn"]*1000.
                params.do_modal=params.modal_prestress=params.do_fatigue=1
                data={"params":asdict(params.resolved()),"metrics":{}, "ok":True,"ansys_errors":0,
                      "audit":{"overall_pass":True}}
                self.assertFalse(joint_acceptance(d,{},data)["cad_cae_correspondence_verified"])
                data["meta"]={"stair_mapping":json.loads(json.dumps(stair_mapping(params).audit()))}
                self.assertFalse(joint_acceptance(d,{},data)["p16_cutout_current"])
                with tempfile.TemporaryDirectory() as td:
                    path=Path(td)/"new.mac"
                    data["meta"]=generate_apdl_macro(params,path)
                    verdict=joint_acceptance(d,{},data)
                    self.assertTrue(verdict["p16_cutout_current"])
                    path.write_text(path.read_text(encoding="ascii").replace("Z16_M = 690.0","Z16_M = 710.5"),encoding="ascii")
                    self.assertFalse(joint_acceptance(d,{},data)["cad_cae_correspondence_verified"])
                self.assertTrue(verdict["stair_mapping_current"])
                self.assertEqual(verdict["stair_cad_readback_match"],params.n2==5)
                # Nominal geometry cannot authenticate the measured roof connections.
                self.assertEqual(verdict["p16_status"], "CONTROL_ONLY")
                self.assertFalse(verdict["cad_cae_correspondence_verified"])

    def test_calibrated_chord_height_kinematics_80_and_85(self):
        # Verify linear chord-height stair kinematics match live 80x80 and 80x85 B-Reps within 0.05 mm
        # and build single-component wireframes for N2=5 with chord_h != 70.
        for ch, d, exp_r0, exp_p20_0 in (
            (80.0, 200.0, (-1078.065, 809.415), (-1081.053, 544.915)),
            (85.0, 0.0, (-881.613, 813.048), (-885.921, 546.425)),
        ):
            p = ApdlDesignParams(n1=4, n2=5, upper_b=80., upper_h=ch, lower_b=80., lower_h=ch, inner_delta_mm=d, measured_web_override=True)
            sm = stair_mapping(p)
            self.assertLess(math.dist(sm.rungs()[0], exp_r0), 0.05)
            self.assertLess(math.dist(sm.transition_beams()[0], exp_p20_0), 0.05)
            self.assertNotEqual(sm.audit()["reference"], "nominal_unmeasured")
            with tempfile.TemporaryDirectory(dir=r"E:\ANSYS_APDL_Workspace\runs") as td:
                meta = generate_apdl_macro(p, Path(td) / "t.mac")
                self.assertEqual(meta["stair_mapping"]["extra_steps"], 0)

    def test_old_result_directory_is_protected_across_job_names(self):
        import build_parametric_apdl as apdl
        with tempfile.TemporaryDirectory(dir=apdl.DEFAULT_RUNS) as td, \
                patch.object(apdl.subprocess, "run") as runner:
            wd = Path(td)
            for previous in ("old.rst", "old.FULL", "old.rst.wlb-original", "metrics.csv", "apdl_audit.json",
                             "stair_nodes.csv", "old.lock"):
                with self.subTest(previous=previous):
                    evidence = wd / previous
                    evidence.write_bytes(b"preserve")
                    with self.assertRaises(FileExistsError):
                        apdl.run_parametric_apdl(ApdlDesignParams(), wd, jobname="different")
                    self.assertEqual(evidence.read_bytes(), b"preserve")
                    self.assertFalse((wd / "different.mac").exists())
                    evidence.unlink()
            runner.assert_not_called()

    def test_macro_only_command_preserves_completed_run_and_allocates_fresh_default(self):
        import build_parametric_apdl as apdl
        with tempfile.TemporaryDirectory(dir=apdl.DEFAULT_RUNS) as td, \
                patch.object(apdl, "DEFAULT_RUNS", Path(td)), patch("builtins.print"), \
                patch.object(apdl.subprocess, "run") as runner:
            old = Path(td) / "ch5_n4_n5_case"
            old.mkdir()
            (old / "case.mac").write_bytes(b"original")
            (old / "metrics.csv").write_bytes(b"prior metrics")
            with patch("sys.argv", ["build_parametric_apdl.py", "--workdir", str(old)]):
                with self.assertRaises(FileExistsError):
                    apdl.main()
            with patch("sys.argv", ["build_parametric_apdl.py"]):
                apdl.main()
            (fresh,) = Path(td).glob("ch5_n4_n5_case_*")
            self.assertGreater((fresh / "case.mac").stat().st_size, 1000)
            self.assertEqual((old / "case.mac").read_bytes(), b"original")
            self.assertEqual((old / "metrics.csv").read_bytes(), b"prior metrics")
            runner.assert_not_called()

    def test_ansys_warning_exit_code_1_accepted_when_completed_cleanly(self):
        from build_parametric_apdl import run_parametric_apdl
        with tempfile.TemporaryDirectory(dir=r"E:\ANSYS_APDL_Workspace\runs") as td:
            wd = Path(td)
            def finish(*args, **kwargs):
                (wd / "metrics.csv").write_text("metric,value\nmass_tot_kg,6000.0\n", encoding="utf-8")
                (wd / "jtest.err").write_text("*** WARNING *** elapsed time exceeds CPU\n", encoding="utf-8")
                (wd / "jtest.out").write_text("ANSYS RUN COMPLETED\n", encoding="utf-8")
                return type("P", (), {"returncode": 1, "stdout": "done", "stderr": ""})()
            with patch("build_parametric_apdl.subprocess.run", side_effect=finish), \
                    patch("build_parametric_apdl.archive_completed_results"):
                res = run_parametric_apdl(ApdlDesignParams(), wd, jobname="jtest")
            self.assertTrue(res["ok"])
            self.assertEqual(res["returncode"], 1)
            self.assertEqual(res["ansys_errors"], 0)
            self.assertEqual(res["ansys_warnings"], 1)


if __name__ == "__main__":
    unittest.main()
