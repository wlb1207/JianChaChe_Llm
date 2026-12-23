"""Read-only regression checks for the isolated P35 paired experiment."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import run_p35_sensitivity_audit as audit


class SingleInsertionTests(unittest.TestCase):
    def test_byte_conservation(self):
        for newline in (b"\n", b"\r\n"):
            original = newline.join([b"! before", *audit.WINDOW, b"ALLSEL,ALL", b"! no final EOL"])
            modified, lineno = audit.patch_macro(original)
            self.assertEqual(lineno, 5)
            self.assertEqual(modified, original.replace(audit.SECOND, audit.RESET+newline+audit.SECOND))
            record = audit.verify_patch(original, modified)
            self.assertEqual(record["added_bytes"], len(audit.RESET+newline))
            self.assertNotEqual(record["original_sha256"], record["patched_sha256"])

    def test_reject_ambiguous_or_unrelated_change(self):
        blob = b"\r\n".join([*audit.WINDOW, b"ALLSEL,ALL"])
        patched, _ = audit.patch_macro(blob)
        for bad in (b"", blob+b"\r\n"+blob, blob.replace(b"NBM1", b"TEST"), patched):
            with self.assertRaises(ValueError):
                audit.patch_macro(bad)
        for changed in (blob, patched.replace(b"\r\n", b"\n"), patched+b"\r\n", patched+b"!"):
            with self.assertRaises(ValueError):
                audit.verify_patch(blob, changed)

    def test_deltas_retain_sign_and_zero_baseline(self):
        old = dict.fromkeys(audit.step.TARGETS, -2.)
        new = dict.fromkeys(audit.step.TARGETS, -2.5)
        old["mass_kg"] = 0.
        rows = audit.differences(old, new)
        self.assertIsNone(rows["mass_kg"]["relative_pct"])
        row = rows["lc2_global_uymin_mm"]
        self.assertEqual((row["delta"], row["abs_delta"], row["relative_pct"]), (-.5, .5, 25.))
        new["mass_kg"] = float("nan")
        with self.assertRaises(ValueError):
            audit.differences(old, new)


class PairedEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(audit.EVIDENCE.read_bytes())
        cls.rows = cls.data["cases"]

    def test_population_and_ranking(self):
        selection, choices = audit.select_cases()
        self.assertEqual(selection, self.data["selection"])
        self.assertEqual(selection["materials"], {"Q355B": 35, "Q460C": 3, "6061-T6": 4})
        self.assertEqual([s.name for s, _, _ in choices],
                         ["clean40_sec_70x70x6", "w4c_al_4x6_100x100x6", "D_4x7"])
        self.assertEqual([c["source"] for c in self.rows], [str(s) for s, _, _ in choices])
        self.assertEqual([c["material"] for c in self.rows], ["Q355B", "6061-T6", "Q355B"])

    def test_macro_hashes_and_saved_capture(self):
        for row in self.rows:
            folder = audit.WORK/row["case_id"]
            self.assertEqual(folder, Path(row["patched_dir"]))
            original = (Path(row["source"])/"case.mac").read_bytes()
            self.assertEqual(original, (folder/audit.COPY).read_bytes())
            self.assertEqual(audit.verify_patch(original, (folder/"case.mac").read_bytes()), row["patch"])
            self.assertEqual(audit.sha(folder/audit.CAPTURE), row["capture_sha256"])
            self.assertEqual(audit.sha(folder/"case.rst"), row["patched_sha256"]["case.rst"])
            self.assertNotEqual(row["patched_sha256"]["case.rst"], row["original_sha256"]["case.rst"])
            for name in audit.step.INPUT_FILES[:-1]:
                self.assertEqual(row["patched_sha256"][name], row["original_sha256"][name])
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                audit.verify_hashes(folder, {"case.mac": row["patch"]["original_sha256"]})

    def test_two_independent_constraint_witnesses(self):
        for row, expected in zip(self.rows, (1139, 1349, 1381), strict=True):
            a, b = row["before"], row["after"]
            self.assertEqual((a["NBM2"], b["NBM2"]), (0, expected))
            self.assertEqual((a["cerig_created"], b["cerig_created"]), (False, True))
            for side, folder in ((a, Path(row["source"])), (b, Path(row["patched_dir"]))):
                self.assertEqual(side["first_db_ux"]["count"], 1)
                db = (folder/"case.db").read_bytes()
                self.assertEqual(audit.connection_record(db, side["NLOC2"], expected), side["second_db_ux"])
                self.assertEqual(list(side["steps"]), list(audit.step.STEPS))
            self.assertGreater(a["second_max_abs_ux_gap_mm"], 1000.)
            self.assertLess(b["second_max_abs_ux_gap_mm"], 1.e-6)

    def test_real_runs_and_reactions(self):
        for c in self.rows:
            r = audit.step.check_log(Path(c["patched_dir"]))
            self.assertEqual(r, c["runner"])
            self.assertEqual((r["version_tag"], r["exit_code"], r["error_count"], r["warning_count"]),
                             ("v180", 0, 0, 0))
            for key in ("before", "after"):
                self.assertLessEqual(c[key]["max_force_error_n"], .01)
                self.assertLessEqual(c[key]["max_moment_error_nmm"], 2.)
                self.assertEqual(len(c[key]["rst_residuals"]), 11)
                self.assertIs(c[key]["engineering_release"], False)

    def test_peak_drift_and_internal_nodes(self):
        expected = [(124436.5248, 40.4266), (126726.9489, 110.0862), (96421.1445, 70.0415)]
        for c, pair in zip(self.rows, expected, strict=True):
            self.assertEqual((c["before"]["max_USUM_mm"], c["after"]["max_USUM_mm"]), pair)
            self.assertAlmostEqual(c["before"]["p35_peak_mm"], pair[0], places=3)
            self.assertLess(c["after"]["max_rst_including_internal_mm"], 500.)
            self.assertLess(c["after"]["p35_peak_mm"], 20.)
            for side in ("before", "after"):
                for step in c[side]["steps"].values():
                    self.assertLess(abs(step["global_usum_mm"]-step["rst_global_usum_mm"]), .000051)
        self.assertEqual(self.rows[2]["before"]["lc2_global_usum_mm"], 3837.5386)
        self.assertAlmostEqual(self.rows[1]["after"]["steps"]["LC10"]["rst_including_internal_mm"],
                               97.31611487, places=7)

    def test_step1_extractor_and_resolution(self):
        self.assertEqual(self.data["target_order"], list(audit.step.TARGETS))
        for c in self.rows:
            for side, field in (("before", "source"), ("after", "patched_dir")):
                metrics = audit.step.legacy.read_metrics(Path(c[field])/"metrics.csv")
                values = audit.step.legacy._target_values(metrics)
                for k in audit.step.TARGETS:
                    self.assertEqual(c["responses"][k][side], values[k])
                    self.assertEqual(c[side]["truth"][k], abs(values[k]))
                    self.assertEqual(c["responses"][k]["abs_delta"], 0.)
                    self.assertEqual(c["responses"][k]["relative_pct"], 0.)
            changes = [v["abs_delta"] for v in c["unrounded_rst_check"].values()]
            self.assertGreater(max(changes), 0.)
            self.assertLess(max(changes), .00005)

    def test_json_and_report_tampering(self):
        original = audit.EVIDENCE.read_bytes()
        report = audit.REPORT.read_bytes()
        audit.verify_publication(self.data, original, report)
        changed = copy.deepcopy(self.data)
        changed["cases"][1]["after"]["NBM2"] = 0
        with self.assertRaisesRegex(ValueError, "Evidence JSON mismatch"):
            audit.verify_publication(changed, original, report)
        with self.assertRaisesRegex(ValueError, "Report mismatch"):
            audit.verify_publication(self.data, original, report+b"!")
        self.assertIs(self.data["engineering_release"], False)

    def test_offline_orchestration_and_exclusive_live_gate(self):
        with patch.object(audit, "run_pairs", side_effect=AssertionError("solver")), \
             patch.object(audit, "create", side_effect=AssertionError("write")), \
             patch("builtins.print"), \
             patch.object(audit, "reconstruct", return_value=self.data) as replay:
            self.assertEqual(audit.main(["--offline"]), 0)
            replay.assert_called_once()
            with self.assertRaisesRegex(ValueError, "Already published"):
                audit.main(["--run-ansys"])
        with patch.object(audit.step, "run_solver", side_effect=AssertionError("solver")):
            with self.assertRaisesRegex(ValueError, "Existing audit directory"):
                audit.run_pairs([])


if __name__ == "__main__":
    unittest.main()
