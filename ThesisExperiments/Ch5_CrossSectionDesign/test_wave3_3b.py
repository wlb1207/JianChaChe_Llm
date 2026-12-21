"""Real saved SW, registered 11-step cases and negative protocol contracts. No solver launches."""
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import closed_loop_protocol as protocol
import wave3b_closed_loop as wave
import wave3b_evidence as evidence


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(wave.saved_request(), execute_solver=False)

    def test_canonical_lock_fields_and_nested_aliases(self):
        d = dict(bridge=dict(rail_gauge_mm=4200., min_clearance_mm=150.), n1=4, n2=5, chord_mm=[70, 70, 5],
                 material="Q355B", material_profile={"plate": "Q355B"}, mass_kg=6500., arm_angle_deg=36.)
        locks = dict(wave.LOCKS, plate_material="Q355B", mass_cap_hard=6500., arm_angle_range=[30., 42.])
        self.assertTrue(protocol.validate_hard_locks(d, locks)["ok"])
        changes = dict(rail_gauge=dict(rail_gauge_mm=4300.), n1=dict(n1=5), n2=dict(n2=4),
                       chord_h_max=dict(chord_mm=[70, 101, 5]), truss_material=dict(material="Q460C"),
                       plate_material=dict(material_profile={"plate": "Q460C"}),
                       mass_cap_hard=dict(mass_kg=6500.1), min_clearance_mm=dict(clearance_3d_mm=149.99),
                       arm_angle_range=dict(arm_angle_deg=42.1))
        for key, patch_data in changes.items():
            with self.subTest(field=key):
                result = protocol.validate_hard_locks({**d, **patch_data}, {"fields": [key], "locked_values": {key: locks[key]}})
                self.assertEqual(result["error_code"], "HARD_LOCK_VIOLATION:" + key)

    def test_incomplete_and_invalid_locks(self):
        for d, locks in [({}, {"rail_gauge": 4200}), ({"n1": 4}, {"fields": ["n1"]}),
                         ({"mass_kg": 3}, {"mass_cap_hard": None}),
                         ({"arm_angle_deg": 30}, {"arm_angle_range": [42, 30]})]:
            self.assertEqual(protocol.validate_hard_locks(d, locks)["error_code"], "INPUT_INCOMPLETE")
        self.assertFalse(protocol.validate_hard_locks({"mass_kg": math.nan}, {"mass_cap_hard": 7000})["ok"])

    def test_review_rejects_changed_native_files_even_with_valid_ir(self):
        from sw_interactive_readback import load_saved_ir
        readback = load_saved_ir(self.request["after_ir"])
        with patch.object(wave, "sha256", return_value="0" * 64):
            with self.assertRaises(ValueError):
                wave._sealed_native(readback, self.request["design_snapshot"])

    def test_budget_caps_and_counter_names(self):
        for bad in ((-1, 1, 1), (True, 1, 1), (205, 1, 1), (1, 101, 1), (1, 1, 101)):
            with self.assertRaises(ValueError):
                protocol.BudgetLedger(*bad)
        ledger = protocol.BudgetLedger(1, 1, 1)
        for name in ("decision", "evaluation", "revision"):
            self.assertTrue(ledger.spend(name))
            self.assertTrue(ledger.exhausted(name))
            self.assertFalse(ledger.spend(name))

    def test_bounded_repair_does_not_overspend(self):
        plans = wave.repair_plans(wave.load_inputs(), "c2")
        for decision, evaluation, revision in ((1, 3, 2), (3, 1, 2), (3, 3, 0)):
            result = protocol.bounded_repair(plans, protocol.BudgetLedger(decision, evaluation, revision),
                                             wave.LOCKS, lambda p: wave.audit_case(p), target_clearance_mm=500.)
            self.assertEqual(result["status"], "BUDGET_EXHAUSTED")
            self.assertEqual(result["layer"], "C")
            self.assertEqual(result["evaluated_count"], 1)
            self.assertEqual(result["budget"]["remaining_candidates"], 2)
            self.assertEqual(result["budget"]["best_in_flight"]["case_id"], "sealed_c2_70x70x6")

    def test_joint_search_budget_and_level_c(self):
        from test_joint_design import bridge
        from joint_candidates import run_joint_search
        from llm_closed_loop_engine import load_leak_free_catalog
        no_decision = Mock(side_effect=AssertionError("unnecessary model call"))
        evaluator = Mock(return_value=dict(geometry_pass=True, mechanics_pass=False, mass_kg=5600.))
        result = run_joint_search(bridge(), 4, 6, "S0", Path("."), "offline", no_decision,
                                  candidate_catalog=load_leak_free_catalog()[:2], evaluation_budget=1,
                                  decision_budget=2, revision_budget=1, evaluator=evaluator)
        evaluator.assert_called_once()
        self.assertEqual(result["status"], "BUDGET_EXHAUSTED")
        self.assertEqual(result["level_c"]["status"], "BUDGET_EXHAUSTED")
        self.assertEqual(result["budget"]["evaluations_used"], 1)
        self.assertTrue(result["budget"]["remaining_candidates"])
        self.assertTrue(result["evaluations"][0]["ood_gate"]["direct_ansys_required"])
        no_decision.assert_not_called()

    def test_joint_search_rejects_lock_before_solver(self):
        from test_joint_design import bridge
        from joint_candidates import run_joint_search
        from llm_closed_loop_engine import load_leak_free_catalog
        blocked = Mock(side_effect=AssertionError("hard lock reached solver"))
        r = run_joint_search(bridge(), 4, 6, "S0", Path("."), "offline", blocked,
                             candidate_catalog=load_leak_free_catalog()[:2], hard_lock_values={"n2": 5}, evaluator=blocked)
        self.assertEqual(r["status"], "HARD_LOCK_VIOLATION:n2")
        blocked.assert_not_called()

    def test_clean_pool_and_actual_three_way_routing(self):
        self.assertEqual(protocol.clean_model().features.shape[0], 42)
        c2, c3 = (wave.repair_plans(wave.load_inputs(), key)[0] for key in ("c2", "c3"))
        near = protocol.clean_route(dict(c2["design"], chord_mm=[70, 78, 6]), c2["analysis"])
        for route, expected in [(c2["ood"], protocol.IN_DOMAIN_HIGH_CONFIDENCE),
                                (near, protocol.BORDERLINE_ACTIVE_VERIFY_REQUIRED),
                                (c3["ood"], protocol.OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY)]:
            self.assertEqual(route["status"], expected)
            self.assertTrue(route["final_ansys_required"])
            self.assertEqual(route["ranking_mass_kg"] is None, route["direct_ansys_required"])

    def test_ood_nonfinite_and_incomplete_cannot_prescreen(self):
        flags = dict(convention_version="0A-3A", clean_training_sample_count=42, clean_only=True,
                     quarantine_excluded=True, in_design_domain=True, max_ard_distance=2.,
                     max_kernel_correlation=.8, relative_prediction_uncertainty=.12)
        for change in [dict(clean_only="false"), dict(quarantine_excluded=False),
                       dict(max_ard_distance=None), dict(max_kernel_correlation=math.nan),
                       dict(relative_prediction_uncertainty=math.inf), dict(convention_version="0A-2E")]:
            result = protocol.evaluate_ood_gate({**flags, **change})
            self.assertFalse(result["allow_surrogate_sort"])
            self.assertEqual(result["status"], protocol.OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY)
            json.dumps(result, allow_nan=False)

    def test_missing_model_provenance_has_no_fallback(self):
        p = wave.repair_plans(wave.load_inputs(), "c2")[0]
        with patch.object(protocol, "clean_model", side_effect=ValueError("unsealed pool")):
            gate = protocol.clean_route(p["design"])
        self.assertTrue(gate["direct_ansys_required"])
        self.assertFalse(gate["allow_surrogate_sort"])

    def test_incomplete_conflict_and_noop_never_execute(self):
        for change in (dict(design_snapshot={}), dict(before_ir=None), dict(revision_budget=-1),
                       dict(after_ir=None, before_ir=None, proposed_design={"n1": 4}),
                       dict(after_ir=None, before_ir=None, proposed_design={"n1": 4}, user_instruction="n1=5"),
                       dict(proposed_design={"chord_mm": [80, 85, 5]})):
            with patch.object(wave, "register_case", side_effect=AssertionError("preflight")):
                r = protocol.run_review_revise_request(dict(self.request, **change))
                self.assertEqual(r["status"], "INPUT_INCOMPLETE", change)

    def test_revise_rejects_structured_and_instruction_hard_locks(self):
        for key, change in (("rail_gauge", dict(user_instruction="轨距改为4300 mm", before_ir=None, after_ir=None)),
                            ("rail_gauge", dict(proposed_design={"bridge": {"rail_gauge_mm": 4300}})),
                            ("mass_cap_hard", dict(hard_locks=dict(wave.LOCKS, mass_cap_hard=6400)))):
            with patch.object(wave, "register_case", side_effect=AssertionError("lock")):
                r = protocol.run_review_revise_request(dict(self.request, **change))
                self.assertEqual(r["status"], "HARD_LOCK_VIOLATION:" + key)
                self.assertEqual(r["new_solver_runs"], 0)

    def test_exhausted_review_does_not_map_or_evaluate(self):
        for change in ({"revision_budget": 0}, {"revisions_used": 1}, {"decision_budget": 0}, {"evaluation_budget": 0}):
            with patch.object(protocol, "_map_native", side_effect=AssertionError("budget exhausted")):
                result = protocol.run_review_revise_request(dict(self.request, **change))
                self.assertEqual(result["status"], protocol.BUDGET_EXHAUSTED)
                self.assertEqual(result["budget"]["remaining_candidates"], 1)

    def test_real_partial6_refuses_mapping(self):
        with patch.object(wave, "verify_revision", side_effect=AssertionError("should never reach solver")):
            r = protocol.review_revise(**wave.saved_request("Partial6"), execute_solver=False)
        self.assertEqual(r["status"], protocol.MAPPING_REVIEW_REQUIRED)
        self.assertIn("NONUNIFORM_CHORD_WALL", [d["reason"] for d in r["mapping"]["diagnostics"]])
        self.assertEqual(r["mapping"]["validate_interactive_edit"], protocol.MAPPING_REVIEW_REQUIRED)
        self.assertFalse(r["mapping"]["silent_mapping"])

    def test_corrupt_ir_and_fixture_cannot_claim_native_status(self):
        from sw_interactive_readback import canonical_ir
        raw = wave.read_json(Path(self.request["after_ir"]))
        raw["features"]["rebuild_ok"] = False
        for forged in [raw, canonical_ir(source_kind="saved_readback", design=self.request["design_snapshot"])]:
            result = protocol.review_revise(**dict(self.request, after_ir=forged))
            self.assertEqual(result["status"], protocol.MAPPING_REVIEW_REQUIRED)

    def test_no_proxy_or_unmapped_cad_promotion(self):
        stale = {"apdl_verified": True, "cad_mapped": True, "engineering_release": True}
        for change in (dict(verification=stale), dict(revised_case="sealed_c2_80x85x5"),
                       dict(revised_case="../standard_45"), dict(revised_case="unknown_unverified_case"),
                       dict(before_ir=None, after_ir=None, proposed_design={"chord_mm": [70, 70, 6]})):
            r = protocol.review_revise(**dict(self.request, **change))
            self.assertEqual(r["status"], protocol.MAPPING_REVIEW_REQUIRED)
            self.assertFalse(r["engineering_release"] or r["cad_verified_domain"])

    def test_review_revise_native_end_to_end(self):
        r = protocol.run_review_revise_request(self.request)
        self.assertEqual(r["status"], protocol.CAD_READBACK_MAPPED_ANSYS_VERIFIED, r.get("reason"))
        self.assertEqual(r["level_c"], "VERIFIED_PENDING_REVIEW")
        self.assertEqual(r["mapping"]["validate_interactive_edit"], "MAPPED")
        self.assertEqual(r["revision_diff"]["chord_mm"]["after"], [70., 70., 6.])
        self.assertNotEqual(r["design_hash_before"], r["design_hash_after"])
        self.assertNotEqual(r["baseline_rst_sha256"], r["analysis"]["rst_sha256"])
        self.assertEqual(r["mapping"]["after_ir"], r["final_gate"]["binding"]["ir_sha256"])
        self.assertEqual(r["analysis"]["rst_sha256"], r["final_gate"]["binding"]["rst_sha256"])
        self.assertTrue(r["cad_verified_domain"])
        self.assertFalse(r["engineering_release"] or r["requires_fresh_ansys"])
        self.assertEqual(r["new_solver_runs"], 0)

    def test_review_payload_forbids_conflicting_or_nonfinite_numbers(self):
        from closed_loop_runner import review_payload
        for request in ('{"revision_budget":1,"revision_budget":5}', '{"n1":NaN}', '{"n2":1e400}', 'invalid'):
            with patch("closed_loop_runner.run_review_revise_request", side_effect=AssertionError("invalid JSON")):
                result = review_payload(request)
                self.assertEqual(result["status"], "INPUT_INCOMPLETE")

    def test_stdio_transport_refuses_noop(self):
        cmd = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("closed_loop_runner.py")),
               "review-revise", "--stdio"]
        data = json.dumps(dict(self.request, before_ir=None, after_ir=None)).encode() + b"\n"
        r = subprocess.run(cmd, input=data, check=True, capture_output=True, timeout=60)
        self.assertEqual(json.loads(r.stdout)["result"]["status"], "INPUT_INCOMPLETE")


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = wave.read_json(evidence.OUTPUT)

    def test_preserve_original_load_and_200mm_controls(self):
        for key, q, cx, patch_mm in [("c2", 125, 1.30, 200), ("c3", 150, 1.70, 100),
                                     ("c3_200", 150, 1.70, 200), ("c3_200_matched", 125, 1.30, 200)]:
            r = (self.data["repairs"] | self.data["controls"])[key]
            for row in r["attempts"]:
                p = row["project"]
                self.assertEqual((p["wind_q_pa"], p["wind_cx"], p["lc7_footprint_mm"]), (q, cx, patch_mm))
                self.assertEqual((p["rail_gauge_mm"], p["p16_mesh_mm"], p["rated_load_kn"]), (4200, 40, 20))
            self.assertEqual(r["status"], protocol.APDL_CONCEPT_VERIFIED_PENDING_CAD)
            self.assertFalse(r["attempts"][-1]["gate"]["cad_verified_domain"])

    def test_c2_c3_automatic_repair_and_archive(self):
        for k, old in (("c2", 148.05251571594457), ("c3", 147.8048146134926)):
            self.assertEqual(self.data["baseline"][k]["clearance_3d_mm"], old)
            first, best = self.data["repairs"][k]["attempts"]
            self.assertLess(first["minimum"]["clearance_mm"], 150.)
            self.assertGreaterEqual(best["minimum"]["clearance_mm"], 150.)
            self.assertEqual(best["section"], [80., 85., 5.])
            self.assertEqual(best["lc9"]["element"], 2163)
            self.assertTrue(best["macro_reproduced"])
            self.assertEqual(best["archive_receipt"]["case_archived"], 1)
            self.assertEqual(best["archive_receipt"]["pending"], 0)
            self.assertEqual(self.data["archive"]["rst_sha256_by_case"][best["case_id"]], best["rst_sha256"])
            evidence.check_result(best)

    def test_gate_is_strict_at_every_boundary(self):
        values = self.data["repairs"]["c2"]["attempts"][-1]["metrics"]
        self.assertEqual(protocol.final_acceptance_gate(cad_mapped=False, **values)["status"],
                         protocol.APDL_CONCEPT_VERIFIED_PENDING_CAD)
        for change in (dict(cad_mapped=True), dict(surrogate_only=True), dict(require_cad=True),
                       dict(rst_independent_audit=False), dict(ansys_steps=10), dict(ansys_errors=1),
                       dict(ansys_warnings=1), dict(global_uymin_mm=values["beam_uymin_mm"]+5.01),
                       dict(max_force_error_n=.01001), dict(max_moment_error_nmm=2.00001),
                       dict(max_moment_error_nmm=-1.), dict(max_force_error_n=math.nan),
                       dict(clearance_3d_mm=149.999), dict(support_reactions_positive=[1, 1, 1, 0]),
                       dict(lc5_static_stiffness=False), dict(stress_combinations={})):
            r = protocol.final_acceptance_gate(**({"cad_mapped": False, **values, **change}))
            self.assertEqual(r["status"], protocol.MAPPING_REVIEW_REQUIRED, change)
            self.assertFalse(r["engineering_release"] or r["cad_verified_domain"])
        exact = dict(values, max_force_error_n=.01, max_moment_error_nmm=2., global_uymin_mm=-15.,
                     beam_uymin_mm=-10., clearance_3d_mm=150.)
        self.assertTrue(protocol.final_acceptance_gate(cad_mapped=False, **exact)["mechanics_pass"])

    def test_lock_and_report_are_identical(self):
        for file, blob in evidence.artifacts(self.data).items():
            self.assertEqual(evidence.sealed_bytes(file), blob, file.name)
        self.assertTrue(evidence.sealed_bytes(evidence.LOCK_MD).endswith(evidence.MARKDOWN.read_bytes()))
        lock = wave.read_json(evidence.LOCK)
        self.assertEqual(lock["convention_version"], "0A-2E")
        self.assertEqual(lock["wave3_3b"]["evidence_sha256"], wave.sha256(evidence.OUTPUT))
        self.assertEqual(self.data["source_sha256"], evidence.source_hashes())


if __name__ == "__main__":
    unittest.main()
