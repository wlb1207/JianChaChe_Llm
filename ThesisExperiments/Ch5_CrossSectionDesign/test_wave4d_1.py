"""Offline controller and WPF wire contract. No paid API, solver, or publication."""
import copy
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import closed_loop_protocol as protocol
import decision_v4 as decisions
import test_decision_v4 as fixtures
from test_wave4b_layout import frozen
from design_contract import normalize_design
from project_loads import bridge_wind
import wave4b_layout as desktop
import wave4d_screening as screen

HERE = Path(__file__).resolve().parent
LEGACY = ("status", "allow_surrogate_sort", "direct_ansys_required", "final_ansys_required",
          "clean_training_sample_count", "clean_only", "quarantine_excluded", "reason", *screen.METRICS)


def invoke(mode, request):
    # Audit the actual entry point before its first import. There is no pass
    # through to a solver, a data file, a subprocess, or an HTTP client.
    guard = """
import os, runpy, sys
def audit(event, args):
    if (event in ('subprocess.Popen', 'os.system', 'os.mkdir', 'os.rename', 'os.remove', 'socket.connect')
        or event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
        raise RuntimeError('Unexpected CLI side effect: ' + event)
sys.addaudithook(audit)
sys.argv[0] = 'wave4b_layout.py'
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", guard, mode],
                            input=json.dumps(request), capture_output=True, encoding="utf-8", cwd=HERE, timeout=35)
    if result.returncode:
        raise AssertionError(result.stderr[-1000:])
    return json.loads(result.stdout)


class SectionLanguage(unittest.TestCase):
    def test_explicit_gauge_and_deck_width_override_bad_model(self):
        from v2_1.requirement_contract import normalize_requirement
        bad = {"rail_mode": "free", "rail_gauge_mm": None, "deck_total_width_mm": None,
               "hard_locks": ["inspection_coverage"], "design_locks": ["plate_material"],
               "missing_fields": ["rail_gauge_mm", "deck_total_width_mm", "web_top_width_mm"],
               "clarification_questions": ["轨距多少？", "桥宽多少？", "请补充腹板顶宽"]}
        snapshot = copy.deepcopy(bad)
        for width in ("我们有个16米宽的箱梁桥", "16m宽箱梁", "宽16米", "桥面总宽16米"):
            for gauge in ("轨距4.2米", "轨距 4200 mm", "轨距为420厘米", "4.2 米老轨道不能改"):
                with self.subTest(width=width, gauge=gauge):
                    audit = normalize_requirement(bad, f"{width}、底板宽7.4米、{gauge}、载重2吨")
                    r = audit["requirement"]
                    self.assertEqual((r["deck_total_width_mm"], r["rail_mode"], r["rail_gauge_mm"]), (16000, "fixed", 4200))
                    self.assertAlmostEqual(r["rated_load_kn"], 19.6133)
                    self.assertIn("rail_gauge", r["hard_locks"])
                    self.assertIn("plate_material", r["design_locks"])
                    self.assertEqual(r["missing_fields"], ["web_top_width_mm"])
                    self.assertEqual(r["clarification_questions"], ["请补充腹板顶宽"])
                    self.assertFalse(audit["blocking_issues"])
        self.assertEqual(bad, snapshot)

    def test_user_free_rail_vs_fixed_and_unrelated_width(self):
        from v2_1.requirement_contract import normalize_requirement
        current = {"rail_mode": "fixed", "rail_gauge_mm": 4200, "deck_total_width_mm": 18000,
                   "hard_locks": ["rail_gauge", "inspection_coverage"]}
        for detail in ("底板宽7.4米", "腹板顶宽11米", "踏板宽600毫米"):
            updated = normalize_requirement({}, detail, current)["requirement"]
            self.assertEqual(updated["rail_gauge_mm"], 4200)
            self.assertEqual(updated["deck_total_width_mm"], 18000)
            self.assertIsNone(normalize_requirement({}, detail)["requirement"].get("deck_total_width_mm"))
        free = normalize_requirement(current, "原轨距4200mm，现在允许自由布轨")["requirement"]
        self.assertEqual((free["rail_mode"], free["rail_gauge_mm"]), ("free", None))
        self.assertEqual(free["hard_locks"], ["inspection_coverage"])
        self.assertEqual(normalize_requirement({}, "轨距4200mm，不允许自由布轨")["requirement"]["rail_mode"], "fixed")
        self.assertIn("INVALID_EXPLICIT_LENGTH:rail_gauge_mm", normalize_requirement({}, "轨距-4.2米")["blocking_issues"])

    def test_engine_stub_no_http_and_desktop_contract(self):
        import llm_closed_loop_engine as engine
        question = "桥宽18米、底板宽7.4米、梁高3.4米、轨距4.2米、载重2吨，全断面检修且需要过墩"
        bad = {"rail_mode": None, "rail_gauge_mm": None, "deck_total_width_mm": None}
        with patch.object(engine, "call_openai_compatible_json", return_value=(bad, {})) as fake:
            parsed, meta = engine.llm_parse_requirement(question)
            fake.assert_called_once()
            self.assertEqual(parsed["rail_gauge_mm"], 4200)
            self.assertEqual(parsed["deck_total_width_mm"], 18000)
            self.assertEqual((parsed["bottom_width_mm"], parsed["girder_height_mm"]), (7400, 3400))
            self.assertAlmostEqual(meta["unit_normalization"]["computed_value_kn"], 19.6133)
        with tempfile.TemporaryDirectory() as sandbox:
            request, output = Path(sandbox) / "input.json", Path(sandbox) / "output.json"
            request.write_text(json.dumps({"parsed": bad, "text": question}), encoding="utf-8")
            subprocess.run([sys.executable, "-B", "-X", "utf8", "closed_loop_runner.py", "normalize-requirement",
                            "--request", str(request), "--output", str(output)],
                           capture_output=True, encoding="utf-8", cwd=HERE, timeout=30, check=True)
            actual = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual([actual[k] for k in parsed], list(parsed.values()))

    def test_partial_detail_followup_never_loses_measured_fields(self):
        from v2_1.requirement_contract import normalize_requirement
        first = normalize_requirement({}, "桥宽18米、底板7.4米、梁高3.4米、轨距4.2米、载重2吨")["requirement"]
        updated = normalize_requirement({"rail_mode": "free"}, "腹板顶宽11米，踏板净高2米。", first)["requirement"]
        for field in ("bottom_width_mm", "girder_height_mm", "rail_gauge_mm", "rated_load_kn", "deck_total_width_mm"):
            self.assertEqual(updated[field], first[field])
        self.assertEqual((updated["web_top_width_mm"], updated["walkway_to_soffit_mm"]), (11000, 2000))
        self.assertNotIn("bottom_width_mm", normalize_requirement({}, "底板厚250毫米")["requirement"])


class Screening(unittest.TestCase):
    def test_cli_batch_order_pool_and_actual_posterior(self):
        designs = [dict(frozen(), n1=x, n2=y, candidate_id=i) for i, (x, y) in enumerate([(4, 6), (5, 7), (4, 5)])]
        result = invoke("--screen-candidates", designs)
        self.assertEqual(result["training_pool_size"], 56)
        self.assertEqual(result["training_pool_source"], "wave4c_clean_dataset.csv")
        self.assertEqual([r["candidate_id"] for r in result["candidates"]], [0, 1, 2])
        self.assertEqual([r["ood_status"] for r in result["candidates"]],
                         [screen.INSIDE, screen.BORDERLINE, screen.INSIDE])
        model, _ = screen.load_model()
        for spec, row in zip(designs, result["candidates"]):
            self.assertEqual(row["training_pool_size"], 56)
            self.assertFalse(row["surrogate_rejected"])
            self.assertEqual(row["surrogate_advisory"], screen.ADVISORY)
            raw = model.gate(screen.model_row(normalize_design(spec)))
            for name in screen.METRICS:
                self.assertAlmostEqual(row[name], raw[name])
            self.assertEqual(set(row["prediction"]), set(screen.TARGETS))
            for target in screen.TARGETS:
                p = row["prediction"][target]
                self.assertEqual(set(p), {"mean", "std", "ucb95"})
                for field in p:
                    self.assertAlmostEqual(p[field], raw["prediction"]["responses"][target][field])
                self.assertTrue(0 < p["mean"] < p["ucb95"] <= row["intervals95"][target][1])
                self.assertGreater(p["std"], 0)

    def test_unchanged_eleven_fields_and_separate_distances(self):
        spec = frozen()
        for n1, n2, load in [(4, 6, 20), (5, 7, 20), (4, 6, 15)]:
            spec.update(n1=n1, n2=n2)
            spec["bridge"]["rated_load_kn"] = load
            old = normalize_design(spec)
            old["bridge"]["wind_q_pa"] = bridge_wind(old["bridge"])
            expected = protocol.clean_route(old)
            actual = desktop.desktop_gate(spec)
            self.assertEqual(len(LEGACY), 11)
            self.assertEqual({k: actual[k] for k in LEGACY}, {k: expected.get(k) for k in LEGACY})
            self.assertEqual(actual["training_pool_size"], 56)
            self.assertEqual(set(actual["screening_metrics"]), set(screen.METRICS))
            self.assertEqual(actual["prediction"] is None, load == 15)
        self.assertEqual(actual, invoke("--gate", spec))

    def test_absent_expansion_only_uses_audited_42(self):
        with patch.object(screen, "EXPANDED", HERE / "nonexistent-wave4d.csv"):
            result = screen.screen_candidates([frozen()])
        self.assertEqual(result["training_pool_size"], 42)
        self.assertEqual(result["training_pool_source"], "clean_pigp_v3_dataset.csv")
        self.assertIn("mass_kg", result["candidates"][0]["prediction"])
        with patch.object(screen, "EXPANDED", Path(__file__)):
            with self.assertRaisesRegex(ValueError, "changed"):
                screen.screen_candidates([frozen()])

    def test_ood_no_prior_no_predictions_even_if_injected(self):
        heavy = frozen()
        heavy["bridge"]["rated_load_kn"] = 25
        heavy["prediction"] = {"mass_kg": 1}
        heavy["ood_status"] = screen.INSIDE
        profile = dict(truss="Q355B", portal="Q355B", guard="Q355B", plate="5083-H116", plate_mm=[5., 5., 5.])
        rows = invoke("--screen-candidates", [heavy, dict(frozen(), material_profile=profile),
            dict(frozen(), material_profile=dict(profile, plate="Q355B", p16_mm=6.)), frozen(True, 45),
            dict(frozen(), analysis={"full_envelope": False}), None, {"n1": 4, "n2": 5}, frozen()])["candidates"]
        self.assertEqual(len(rows), 8)
        for item in rows[:-1]:
            self.assertEqual(item["ood_status"], screen.OOD)
            self.assertTrue(item["surrogate_rejected"])
            self.assertIsNone(item["prediction"])
            self.assertTrue(set(screen.METRICS) <= item.keys())
            self.assertFalse(set(item) & {"physics_prior", "ranking_mass_kg", "intervals95", "mass_kg"})
        self.assertIsNotNone(rows[-1]["prediction"])

    def test_all_clean_rows_and_direct_analysis_overrides(self):
        import csv
        samples = list(csv.DictReader(screen.EXPANDED.read_text(encoding="utf-8-sig").splitlines()))
        # This is a wire-format and coverage check, not an out-of-sample accuracy estimate.
        rows = invoke("--screen-candidates", samples)["candidates"]
        self.assertEqual(len(rows), 56)
        for row in rows:
            self.assertEqual(row["ood_status"], screen.INSIDE)
            self.assertTrue(all(field["ucb95"] >= field["mean"] for field in row["prediction"].values()))
        malformed = [dict(samples[0], measured_web_override="False"), dict(samples[0], full_envelope=1),
                     dict(samples[0], p16_mesh_mm=99), dict(samples[0], t_plate_mid=-3),
                     dict(samples[0], lower_t="nan"), dict(frozen(), wind_cx=2)]
        for row in screen.screen_candidates(malformed)["candidates"]:
            self.assertTrue(row["surrogate_rejected"])
            self.assertIsNone(row["prediction"])

    def test_empty_invalid_nonfinite_and_read_only(self):
        spec = frozen()
        before = copy.deepcopy(spec)
        with patch.object(screen, "load_model", wraps=screen.load_model) as fit:
            rows = screen.screen_candidates([spec, dict(spec, chord_mm=[math.inf, 70, 5]), spec])["candidates"]
            self.assertEqual(fit.call_count, 1)
        self.assertEqual(before, spec)
        self.assertEqual(rows[0], rows[2])
        self.assertIsNone(rows[1]["prediction"])
        self.assertEqual(screen.screen_candidates([])["candidates"], [])
        with self.assertRaises(ValueError):
            screen.screen_candidates({"bad": []})


class Hints(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.Decisions()
        self.f.setUp()

    def test_controller_attaches_only_unmeasured_options_and_preserves_verification(self):
        old = self.f.search()
        self.assertNotIn("surrogate_hints", self.f.views[0])
        new = self.f.search(surrogate_hints=True)
        self.assertTrue(self.f.views[0]["surrogate_hints"])
        for view in self.f.views:
            self.assertLessEqual(set(view.get("surrogate_hints", {})), set(view["options"]))
        for field in ("outcome_state", "candidate_evaluations", "effects", "local_check_batches"):
            self.assertEqual(old[field], new[field])
        self.assertIn("绝不可作为 ACCEPT 依据或替代实算", decisions.SYSTEM)

    def test_desktop_prompt_and_proposals_through_real_controller(self):
        from queue import Queue
        import closed_loop_runner as desktop_runner
        from decision_desktop import summarize_decisions
        actions = [
            dict(action="PROPOSE_TOPOLOGY", topology="K_BRACE", arm_angle_deg=33.5, basis="调整腹杆"),
            dict(action="RELAX_CONSTRAINT", field="n2", current_value=6, proposed_value=5,
                 reason="调整斜臂后复核覆盖", basis="比较悬臂刚度", requires_user_confirmation=True),
            dict(action="RELAX_CONSTRAINT", field="soft_mass_cap_kg", current_value=6000, proposed_value=6300,
                 reason="为提高截面刚度保留质量余量", basis="复核挠度", requires_user_confirmation=True)
        ]
        for action in actions:
            seen = []
            def fake_desktop_reply(message):
                self.assertEqual(message["kind"], "llm_request")
                self.assertIn("绝不可作为 ACCEPT", message["system"])
                view = json.loads(message["user"])
                self.assertTrue(view["engineering_knowledge"])
                self.assertTrue(view["surrogate_hints"])
                self.assertLessEqual(view["surrogate_hints"].keys(), view["options"].keys())
                self.assertIn(action["action"], view["permitted_actions"])
                self.assertNotIn("LOCAL_SECRET", message["user"])
                seen.append(view)
                desktop_runner.answers.put({"raw": json.dumps(action)})

            def provider(view):
                answer, _ = desktop_runner.desktop_decision(self.f.catalog, view)
                return answer
            with patch.object(desktop_runner, "send", side_effect=fake_desktop_reply), patch.object(desktop_runner, "answers", Queue()):
                result = self.f.search(provider, desktop_guard=True, surrogate_hints=True,
                    knowledge_stores=None, mass_cap=6000., mass_waivable=True,
                    mass_cap_mode="soft_waivable", mass_cap_scope="suspended_model")
            self.assertEqual(len(seen), 1)
            self.assertEqual(summarize_decisions(result)["decision_summary"], [action["action"] + " · " + action["basis"]])
            self.assertFalse(result["engineering_release"] or result["whole_vehicle_verified"] or result["solver_started"])
            self.assertIsNone(result["best"])
            self.assertNotIn("frozen_design", result)
            if action["action"] == "PROPOSE_TOPOLOGY":
                self.assertEqual(result["outcome_state"], "APDL_CONCEPT_PROPOSAL")
                self.assertIn("status", result["concept_result"]["ood_gate"])
                self.assertFalse(result["concept_result"]["cad_verified_domain"])
            else:
                self.assertEqual(result["outcome_state"], "CLARIFICATION_REQUIRED")
                proposal = result["constraint_relaxation_proposal"]
                self.assertEqual(proposal["field"], action["field"])
                self.assertEqual(proposal["current_value"], seen[0]["constraints"]["locked_values"][action["field"]])
                self.assertTrue(proposal["requires_user_confirmation"])
                self.assertFalse(result["hard_locks_modified"])

    def test_supplied_hints_sanitized_by_current_option(self):
        self.f.search()
        keys = list(self.f.views[0]["options"])
        self.assertGreaterEqual(len(keys), 2)
        first, second = keys[:2]
        hint = screen.screen_candidates([frozen()])["candidates"][0]
        raw = {first: dict(hint, instruction="DO_NOT_COPY"), second: dict(hint, ood_status=screen.OOD),
               "unknown": dict(hint, source="/private")}
        before = copy.deepcopy(raw)
        self.f.search(surrogate_hints=raw)
        readback = self.f.views[0]["surrogate_hints"]
        self.assertEqual(before, raw)
        self.assertEqual(set(readback), {first, second})
        self.assertIn("mass_kg", readback[first])
        self.assertEqual(readback[first]["training_pool_size"], 56)
        self.assertGreater(readback[first]["ucb95_risk"]["mass_kg"], readback[first]["mass_kg"]["mean"])
        self.assertNotIn("mass_kg", readback[second])
        self.assertNotIn("ucb95_risk", readback[second])
        self.assertNotIn("DO_NOT_COPY", json.dumps(self.f.views))

    def test_hints_cannot_authorize_an_unmeasured_acceptance(self):
        def forged(_):
            return dict(action="ACCEPT", candidate_id=999, waive_soft_mass_cap=False, basis="仅凭预筛")
        result = self.f.search(forged, surrogate_hints=True)
        self.assertNotEqual(result["outcome_state"], "ACCEPTED_VERIFIED")
        self.assertNotIn("frozen_design", result)
        self.assertTrue(result["proposal_violations"])

    def test_soft_cap_confirmation_is_a_proposal_not_a_waiver(self):
        data = dict(field="soft_mass_cap_kg", current_value=6000., proposed_value=6200.,
                    reason="在独立复核后保留必要刚度", requires_user_confirmation=True)
        limits = {"soft_mass_cap_kg": 6000.}
        reply = decisions.checked_relaxation(data, limits)
        self.assertTrue(reply["ok"])
        self.assertFalse(reply["solver_started"] or reply["hard_locks_modified"] or reply["engineering_release"])
        self.assertEqual(reply["field"], "soft_mass_cap_kg")
        self.assertFalse(decisions.checked_relaxation(dict(data, current_value=123), limits)["ok"])
        self.assertFalse(decisions.checked_relaxation(dict(data, requires_user_confirmation=False), limits)["ok"])
        self.assertEqual(limits, {"soft_mass_cap_kg": 6000.})


class PublicationBindings(unittest.TestCase):
    def test_historical_and_working_bytes_are_independently_checked(self):
        import wave4b_kb_evidence as historical
        import wave4d_source_binding as binding
        published = historical.sealed_document("3c")["source_sha256"]
        sources = binding.verify_versions(historical.ROOT, published)
        self.assertIn(historical.LAB + "decision_v4.py", sources)
        self.assertIn("LlmWpfPrototype/MainWindow.xaml", sources)
        name = historical.LAB + "wave4b_layout.py"
        revised, original = sources[name]
        self.assertNotEqual(revised, original)
        self.assertEqual(binding.replay_sources({name: revised}, sources), {name: original})
        with self.assertRaisesRegex(ValueError, "during replay"):
            binding.replay_sources({name: "0" * 64}, sources)
        with patch.dict(binding.CURRENT, {name: "0" * 64}):
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                binding.verify_versions(historical.ROOT, published)
        git = binding._release_blob
        with patch.object(binding, "_release_blob", side_effect=lambda root, path:
                          b"invalid" if path == name else git(root, path)):
            with self.assertRaisesRegex(ValueError, "Historical source"):
                binding.verify_versions(historical.ROOT, published)
        with patch.object(binding, "_release_blob", return_value=b"invalid"):
            with self.assertRaisesRegex(ValueError, "4B receipt"):
                binding.verify_versions(historical.ROOT, published)


if __name__ == "__main__":
    unittest.main()
