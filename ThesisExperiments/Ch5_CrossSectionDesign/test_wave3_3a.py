import csv
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


class Wave3AEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.evidence = json.loads((ROOT / "docs" / "wave3a_evidence.json").read_text(encoding="utf-8"))

    def test_legacy_217_is_hard_quarantined(self):
        audit = json.loads((HERE / "pigp_legacy_217_audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit["counts"], {"total": 217, "clean": 0, "quarantined": 217})
        self.assertTrue(all(row["classification"] == "QUARANTINED" for row in audit["rows"]))
        self.assertTrue(all(row["hard_isolation"] for row in audit["rows"]))

    def test_clean_rows_have_archive_binding(self):
        with (HERE / "clean_pigp_v3_dataset.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertGreaterEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(row["classification"], "CLEAN_0A_3A")
            self.assertEqual(row["archive_status"], "ARCHIVED")
            self.assertTrue(row["rst_sha256"] and len(row["rst_sha256"]) == 64)
            self.assertIn("case_archived", row["archive_receipt"])
            self.assertEqual(row["modal_f1"], "MODAL_NOT_RUN")

    def test_plate100_conclusion_is_mesh_sensitive(self):
        plate = self.evidence["plate100"]
        baseline = plate["global_response_baseline"]
        self.assertAlmostEqual(baseline["lc2_beam_uymin_mm"], -26.0, delta=1.0)
        self.assertAlmostEqual(baseline["lc2_global_uymin_mm"], -26.0, delta=1.0)
        self.assertAlmostEqual(baseline["lc2_peak_stress_mpa"], 157.0, delta=3.0)
        self.assertAlmostEqual(plate["local_p16"][0]["peak_mpa"], 42.6946, places=4)
        self.assertAlmostEqual(plate["local_p16"][1]["peak_mpa"], 38.0242, places=4)
        self.assertAlmostEqual(plate["local_p16"][2]["peak_mpa"], 34.5095, places=4)
        self.assertLess(plate["relative_change_25_to_15_pct"], -3.0)
        self.assertEqual(plate["mesh10"]["archive_status"], "NOT_ARCHIVED")

    def test_three_ood_states_are_observed(self):
        states = {row["gate"]["status"] for row in self.evidence["ood_pressure_tests"]}
        self.assertEqual(states, {
            "IN_DOMAIN_HIGH_CONFIDENCE",
            "BORDERLINE_ACTIVE_VERIFY_REQUIRED",
            "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY",
        })

    def test_active_learning_is_deterministic_and_has_top_k(self):
        selected = self.evidence["active_learning"]["top_k"]
        self.assertGreaterEqual(len(selected), 4)
        self.assertLessEqual(len(selected), 6)
        self.assertEqual(selected, sorted(selected, key=lambda row: (-row["score"], row["case_id"])))
        self.assertGreaterEqual(self.evidence["active_learning"]["verified_count"], 4)
        comparison = self.evidence["active_learning"]["round0_to_round1"]
        self.assertEqual(comparison["active_learning_status"], "EXECUTED")
        self.assertGreater(comparison["round1"]["sample_count"], comparison["round0"]["sample_count"])
        for target in ("mass_kg", "lc2_peak_stress_mpa", "lc5_uytip_mm"):
            for metric in ("rmse", "mape_pct", "picp95_pct"):
                self.assertIn(metric, comparison["round0"]["validation"][target])
                self.assertIn(metric, comparison["round1"]["validation"][target])
        self.assertEqual(comparison["round1"]["validation"]["false_safe"]["count"], 0)

    def test_zero_shot_extrapolation_and_conformal_calibration_are_recorded(self):
        self.assertEqual(set(self.evidence["zero_shot"]), {
            "leave_one_configuration", "leave_one_material", "leave_one_topology",
        })
        for item in self.evidence["zero_shot"].values():
            self.assertGreater(item["holdout_count"], 0)
            self.assertEqual(item["validation"]["false_safe"]["count"], 0)
        hyper = json.loads((HERE / "clean_pigp_v3_hyperparams.json").read_text(encoding="utf-8"))
        for target in ("mass_kg", "lc2_peak_stress_mpa", "lc5_uytip_mm"):
            self.assertIn("conformal_scale", hyper["targets"][target])
            self.assertGreaterEqual(hyper["targets"][target]["conformal_scale"], 1.0)

    def test_canonical_evidence_outputs_are_single_source(self):
        canonical = ROOT / "docs" / "wave3a_evidence.json"
        report = ROOT / "docs" / "wave3_3a_pigp_recalibration.json"
        markdown = ROOT / "docs" / "wave3_3a_pigp_recalibration.md"
        self.assertTrue(canonical.is_file())
        self.assertTrue(report.is_file())
        self.assertTrue(markdown.is_file())
        self.assertFalse((ROOT / "docs" / "wave3a_evidence_offline.json").exists())
        self.assertFalse((ROOT / "docs" / "wave3a_evidence_online.json").exists())
        self.assertFalse((ROOT / "docs" / "wave3a_pigp_recalibration.json").exists())
        self.assertFalse((ROOT / "docs" / "wave3a_pigp_recalibration.md").exists())
        self.assertEqual(len(hashlib.sha256(canonical.read_bytes()).hexdigest()), 64)

    def test_clean_pool_health_and_structure_fingerprint_deduplication(self):
        with (HERE / "clean_pigp_v3_dataset.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len({row["structure_fingerprint"] for row in rows}), len(rows))
        self.assertLessEqual(max(float(row["global_beam_gap_mm"]) for row in rows), 5.0)
        self.assertLessEqual(max(float(row["max_moment_error_nmm"]) for row in rows), 2.0)
        thick_rows = [row for row in rows if "angle_42_steep_p17_6mm_r4_2e" in row["case_id"]
                      or "angle_42_steep_p17_6mm_r4_2e" in row["deduplicated_aliases"]]
        if thick_rows:
            self.assertEqual(float(thick_rows[0]["t_plate_mid"]), 6.0)

    def test_csharp_strict_gate_and_fallback_block(self):
        gate = (ROOT / "LlmWpfPrototype" / "Services" / "Design" / "CleanPiGpGateService.cs").read_text(encoding="utf-8")
        physics = (ROOT / "LlmWpfPrototype" / "Services" / "Design" / "PhysicsInformedGaussianProcessService.cs").read_text(encoding="utf-8")
        database = (ROOT / "LlmWpfPrototype" / "Services" / "Database" / "EngineeringDatabaseService.cs").read_text(encoding="utf-8")
        for token in ("IN_DOMAIN_HIGH_CONFIDENCE", "BORDERLINE_ACTIVE_VERIFY_REQUIRED",
                      "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY", "AllowSurrogateDecision", "RequiresDirectAnsys"):
            self.assertIn(token, gate)
        self.assertIn("SelectStrictCleanTrainingPool", physics)
        self.assertIn("ComputeCleanPiGpParameterFingerprint", database)
        self.assertIn("Clean PI-GP requires an explicit template identity", database)
        self.assertIn("The legacy Ch3 template cannot enter clean PI-GP", database)


if __name__ == "__main__":
    unittest.main()
