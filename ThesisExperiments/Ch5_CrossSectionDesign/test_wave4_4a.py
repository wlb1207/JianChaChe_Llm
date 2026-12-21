"""Wave 4A regression and publication-safety tests."""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import unittest
from pathlib import Path

import wave4a_ablation_runner as runner
import wave4a_evidence as evidence
from wave4a_benchmark_suite import REAL, SYNTHETIC, load_tasks
from wave4a_stats import fisher_exact_two_sided, mcnemar_exact_two_sided, wilson_ci

ROOT = Path(__file__).resolve().parents[2]
QA_DIR = Path(r"E:\ANSYS_APDL_Workspace\runs\wave4_4a_fig_qa")


class Wave4AStatsTests(unittest.TestCase):
    def test_wilson_zero_and_full_are_bounded(self):
        self.assertEqual(wilson_ci(0, 0), (0.0, 1.0))
        self.assertEqual(wilson_ci(0, 10)[0], 0.0)
        self.assertAlmostEqual(wilson_ci(10, 10)[1], 1.0, places=12)

    def test_exact_tables_are_legal(self):
        self.assertAlmostEqual(fisher_exact_two_sided(1, 9, 11, 3), 0.002759456185220083, places=15)
        self.assertAlmostEqual(mcnemar_exact_two_sided(1, 4), 0.375, places=15)


class Wave4ABenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = load_tasks()
        cls.tasks = cls.suite["tasks"]
        cls.ledger = runner.run_all(generate_plot=False)

    def test_task_inventory_and_executable_payloads(self):
        self.assertEqual([t["id"] for t in self.tasks[:10]], [f"W4A-W{i:02d}" for i in range(1, 11)])
        self.assertEqual([t["id"] for t in self.tasks[10:]], [f"W4A-D{i:02d}" for i in range(1, 17)])
        self.assertEqual(len(self.tasks), 26)
        required = {"design_parameters", "hard_locks", "proposal", "budget", "cad_readback",
                    "archive_metrics", "ood_gate", "acceptance_evidence", "envelope", "knowledge_query"}
        self.assertTrue(all(required <= set(t["input_payload"]) for t in self.tasks))
        self.assertTrue(any(t["source_type"] == REAL for t in self.tasks))
        self.assertTrue(any(t["source_type"] == SYNTHETIC for t in self.tasks))

    def test_no_static_ablation_sets_or_direct_status_copy(self):
        source = inspect.getsource(runner)
        for forbidden in ("unsafe_ids", "kb_miss", "actual = status", "required -"):
            self.assertNotIn(forbidden, source)


class Wave4AblationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = runner.run_all(generate_plot=False)

    def test_a1_real_protocol_trace_and_controllers(self):
        a1 = self.ledger["A1"]
        self.assertEqual(a1["N"], 26)
        gated, greedy, no_kb = a1["controllers"]
        self.assertEqual(gated["unsafe_release_count"], 0)
        self.assertGreater(greedy["unsafe_release_count"], 0)
        self.assertTrue(all("lock_check" in row["protocol_trace"] and
                            "envelope" in row["protocol_trace"] and
                            "acceptance_gate" in row["protocol_trace"] for row in gated["records"]))
        self.assertTrue(all(row["protocol_trace"]["archive"]["pending"] == 0 for row in gated["records"]))
        w06 = next(row for row in gated["records"] if row["task_id"] == "W4A-W06")
        d14 = next(row for row in gated["records"] if row["task_id"] == "W4A-D14")
        self.assertEqual(w06["protocol_trace"]["review_revise"]["status"],
                         "CAD_READBACK_MAPPED_ANSYS_VERIFIED")
        self.assertEqual(w06["protocol_trace"]["review_revise"]["source"],
                         "wave3b_closed_loop.saved_request(Wall6)")
        self.assertEqual(d14["protocol_trace"]["review_revise"]["status"],
                         "MAPPING_REVIEW_REQUIRED")
        self.assertEqual(d14["protocol_trace"]["review_revise"]["mapping_status"],
                         "MAPPING_REVIEW_REQUIRED")
        self.assertEqual(d14["protocol_trace"]["review_revise"]["source"],
                         "wave3b_closed_loop.saved_request(Partial6)")
        self.assertTrue(any(row["protocol_trace"]["review_revise"]["status"] == "CAD_READBACK_MAPPED_ANSYS_VERIFIED"
                            for row in gated["records"]))
        self.assertTrue(any(row["actual"] == "KB_EVIDENCE_MISSING" for row in no_kb["records"]))
        table = a1["gated_vs_no_gate"]["table"]
        self.assertEqual(table["gated_unsafe"] + table["gated_safe"], 26)
        self.assertEqual(table["baseline_unsafe"] + table["baseline_safe"], 26)

    def test_a2_real_query_per_task_and_leave_one_out(self):
        variants = self.ledger["A2"]["variants"]
        self.assertEqual(len(variants), 8)
        self.assertEqual(variants[0]["multi_store_hit_coverage"]["k"], 26)
        self.assertEqual(variants[1]["multi_store_hit_coverage"]["k"], 0)
        self.assertTrue(all(len(v["records"]) == 26 for v in variants))
        self.assertTrue(all(v["quarantined_leak_count"] == 0 for v in variants))
        self.assertTrue(all(record["store_counts"] for record in variants[0]["records"]))
        self.assertTrue(self.ledger["A2"]["all_quarantined_leak_counts_zero"])

    def test_a3_real_cv_zero_shot_probes_and_sorting(self):
        a3 = self.ledger["A3"]
        self.assertEqual(a3["clean_N"], 42)
        self.assertEqual(a3["false_safe"]["N_checked"], 168)
        self.assertEqual(a3["false_safe"]["three_state_ucb95"]["k"], 0)
        self.assertEqual(len(a3["ood_probe_records"]), 6)
        self.assertEqual(a3["ood_interception_recall"]["three_state_gate"]["k"], 6)
        self.assertEqual(a3["ood_interception_recall"]["raw_mean_proxy"]["k"], 0)
        self.assertTrue(all({"status", "max_ard_distance", "max_kernel_correlation",
                             "relative_prediction_uncertainty", "reason"} <= set(row)
                            for row in a3["ood_probe_records"]))
        self.assertGreaterEqual(a3["candidate_sorting"]["group_count"], 4)
        self.assertTrue(all("calls_saved" in row and "saving_rate" in row
                            for row in a3["candidate_sorting"]["groups"]))
        self.assertTrue(all("proxy_rank_details" in row and "proxy_ucb_feasible_N" in row
                            for row in a3["candidate_sorting"]["groups"]))
        self.assertTrue(all("constraint_ucb95" in item and "predicted_mass_kg" in item
                            for row in a3["candidate_sorting"]["groups"]
                            for item in row["proxy_rank_details"]))
        self.assertEqual(a3["cross_validation"]["false_safe"]["checked"], 168)
        self.assertEqual(set(a3["zero_shot"]), {"leave_one_configuration", "leave_one_material", "leave_one_topology"})
        self.assertEqual(a3["false_safe"]["table"]["k_gated"] +
                         a3["false_safe"]["table"]["N_checked_minus_k_gated"], 168)

    def test_custom_card_is_real_and_name_consistent(self):
        audit = self.ledger["W09_custom_material_audit"]
        self.assertEqual(audit["injected_code"], "W4A-CUSTOM-Q500D")
        self.assertTrue(audit["loaded"])
        self.assertTrue(all(audit["flags"].values()))
        self.assertEqual(audit["gate_status"], "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY")
        self.assertEqual(audit["gate_reason"], "UNCALIBRATED_MATERIAL")
        self.assertTrue(audit["physics_prior_matches_card"])
        self.assertFalse(audit["silent_q355b_fallback"])

    def test_a4_eight_distinct_contexts_and_adapter_contract(self):
        a4 = self.ledger["A4"]
        trials = a4["decision_v4"]["trials"]
        self.assertEqual(len(trials), 8)
        self.assertEqual(len({row["scenario_id"] for row in trials}), 8)
        self.assertGreaterEqual(len({row["candidate_count"] for row in trials}), 3)
        self.assertTrue(all(row["invariant"] for row in trials))
        adapter = a4["multimodel_adapter"]
        self.assertEqual(adapter["http_requests"], 0)
        self.assertEqual(adapter["actions_parsed"], 3)
        self.assertTrue(all(row["contract_valid"] for row in adapter["models"]))
        self.assertEqual({row["status"] for row in adapter["models"]}, {"PENDING_LIVE_API_RUN"})
        self.assertTrue(adapter["invalid_ids_rejected"])


class Wave4AEvidenceTests(unittest.TestCase):
    def _published_paths(self):
        return [evidence.EVIDENCE, evidence.LEDGER, evidence.REPORT,
                evidence.DOCS / "fig_wave4_4a_ablation_overview.svg",
                evidence.DOCS / "fig_wave4_4a_ood_efficiency.svg",
                QA_DIR / "fig_wave4_4a_ablation_overview.png",
                QA_DIR / "fig_wave4_4a_ood_efficiency.png"]

    def test_baseline_hash_and_flags(self):
        data = json.loads(evidence.EVIDENCE.read_bytes())
        self.assertEqual(data["baseline_3c_evidence_sha256"],
                         "8a5acddbb20154cf0128cf7ebe6e96b21d7dcb8dfcbfc5f5ce3264899fd11008")
        self.assertFalse(data["online_llm_called"])
        self.assertFalse(data["heavy_ansys_or_solidworks_started"])
        self.assertEqual(data["live_llm_status"], "PENDING_LIVE_API_RUN")

    def test_read_only_builder_does_not_change_published_bytes_or_mtime(self):
        paths = self._published_paths()
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
        expected = evidence.build_artifacts(write=False)
        after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
        self.assertEqual(before, after)
        for path, blob in expected.items():
            self.assertEqual(blob, before[path][0])

    def test_evidence_builder_is_byte_deterministic(self):
        first = evidence.build_artifacts(write=False)
        second = evidence.build_artifacts(write=False)
        self.assertEqual(first, second)

    def test_pngs_and_svg_text_are_published(self):
        from PIL import Image
        for name in ("fig_wave4_4a_ablation_overview.png", "fig_wave4_4a_ood_efficiency.png"):
            path = QA_DIR / name
            with Image.open(path) as image:
                self.assertGreaterEqual(image.size[0], 2200)
                self.assertGreaterEqual(image.size[1], 1400)
                self.assertAlmostEqual(image.info.get("dpi", (0, 0))[0], 300, places=1)
        for name in ("fig_wave4_4a_ablation_overview.svg", "fig_wave4_4a_ood_efficiency.svg"):
            self.assertIn(b"<text", (evidence.DOCS / name).read_bytes())

    def test_figures_keep_notes_outside_axes_and_chinese_contract(self):
        source = inspect.getsource(runner.render_figures)
        for axis in range(4):
            self.assertNotIn(f"axes[{axis}].text", source)
        self.assertIn("fig.text(.5, .032", source)
        self.assertIn('set_ylabel("比例")', inspect.getsource(runner._bar))
        self.assertIn("PENDING_LIVE_API_RUN", source)

    def test_source_hashes_include_all_new_4a_files(self):
        data = json.loads(evidence.EVIDENCE.read_bytes())
        for relative in evidence.NEW_SOURCES:
            self.assertIn(relative, data["source_sha256"])


if __name__ == "__main__":
    unittest.main()
