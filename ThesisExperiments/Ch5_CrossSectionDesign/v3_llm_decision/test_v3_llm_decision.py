#!/usr/bin/env python3
"""Regression tests for Task Package A (v3 LLM decision controller & action schema)."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

CH5_DIR = Path(__file__).resolve().parents[1]
if str(CH5_DIR) not in sys.path:
    sys.path.insert(0, str(CH5_DIR))

import design_search as ds  # noqa: E402
from envelope_solver_v2 import BridgeCrossSectionInput  # noqa: E402
from llm_closed_loop_engine import load_leak_free_catalog  # noqa: E402

HISTORICAL_B_JSON = Path(
    r"C:\Users\12556\Documents\Codex\2026-12-09\ni-k\outputs\v2_3_1_fair_comparison_final_20261211\fair_comparison_results_v2_3_1.json"
)


def make_r04_bridge() -> BridgeCrossSectionInput:
    return BridgeCrossSectionInput(
        name="R04_Regression",
        bottom_width_mm=7500.0,
        web_top_width_mm=11000.0,
        deck_total_width_mm=17500.0,
        girder_height_mm=3350.0,
        wing_root_thick_mm=450.0,
        wing_tip_thick_mm=250.0,
        is_streamlined_box=False,
        nose_tip_height_mm=None,
        rail_mode="free",
        rail_gauge_mm=None,
        walkway_to_soffit_mm=2000.0,
        rated_load_kn=21.0,
        inspection_targets=["soffit", "web", "wing_soffit"],
    )


def make_r04_eval():
    rows = {
        "S0": {"mass_kg": 5852.39, "mechanics_pass": False, "lc2_uytip_mm": 23.009, "lim_cant_mm": 20.736},
        "S1": {"mass_kg": 6040.12, "mechanics_pass": False, "lc2_uytip_mm": 21.180, "lim_cant_mm": 20.736},
        "S2": {"mass_kg": 6332.37, "mechanics_pass": True, "lc2_uytip_mm": 19.797, "lim_cant_mm": 20.736},
    }

    def evaluator(bridge, n1, n2, spec, run_root, tag):
        r = rows[spec["spec_id"]]
        return {
            "n1": n1,
            "n2": n2,
            "spec_id": spec["spec_id"],
            "geometry_pass": True,
            "mechanics_pass": r["mechanics_pass"],
            "mass_kg": r["mass_kg"],
            "lc2_uytip_mm": r["lc2_uytip_mm"],
            "lim_cant_mm": r["lim_cant_mm"],
            "new_solver_runs": 0,
            "cache_reads": 2,
        }

    return evaluator


class V3ControllerRegressionTests(unittest.TestCase):
    def test_replay_all_11_historical_empty_spec_propose_layout_events(self):
        if not HISTORICAL_B_JSON.exists():
            self.skipTest("Historical v2.3.1 archive not present")
        data = json.loads(HISTORICAL_B_JSON.read_text(encoding="utf-8-sig"))
        replayed = 0
        for arm, records in data["arms"].items():
            for rec in records:
                for step in rec["decisions"]:
                    if step.get("guard_error") == "UNKNOWN_SPEC":
                        raw = step["decision"]
                        self.assertEqual(raw.get("action"), "PROPOSE_LAYOUT")
                        self.assertIsNone(raw.get("spec_id"))
                        norm = ds.normalize_action_decision(
                            raw, current_n1=4, current_n2=5, current_spec_id="S0"
                        )
                        self.assertEqual(norm["action"], "PROPOSE_LAYOUT")
                        self.assertEqual(norm["spec_id"], "S0")
                        self.assertTrue(norm["spec_id_inherited"])
                        replayed += 1
        self.assertEqual(replayed, 11, f"Expected 11 historical empty-spec layout events, found {replayed}")

    def test_propose_layout_with_null_spec_executes_without_violation_in_run_search(self):
        bridge = make_r04_bridge()
        ev = make_r04_eval()
        # Start on infeasible (5,6), model emits PROPOSE_LAYOUT with spec_id=None -> inherits S0 cleanly
        actions = iter([
            {"action": "PROPOSE_LAYOUT", "n1": 4, "n2": 6, "spec_id": None},
            {"action": "PROPOSE_SPEC", "n1": 4, "n2": 6, "spec_id": "S2"},
            {"action": "ACCEPT_CANDIDATE", "candidate_id": 2, "n1": 4, "n2": 6, "spec_id": "S2", "waive_soft_mass_cap": True},
        ])
        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            res = ds.run_search(
                bridge, 5, 6, "S0", Path("unused"), "test_layout_inherit",
                decision_provider=lambda cat, ctx: (next(actions), {"source": "test"}),
                evaluator=ev, candidate_catalog=load_leak_free_catalog(),
                evaluation_budget=3, mass_cap=6000.0, mass_cap_mode="soft_waivable",
                mass_cap_scope="suspended_model",
            )
        self.assertEqual(res["proposal_violations"], [])
        self.assertEqual(res["outcome_state"], "ACCEPTED_VERIFIED")
        self.assertEqual(res["accepted_by_model"], "S2")
        self.assertEqual(len(res["waived_constraints"]), 1)
        self.assertAlmostEqual(res["waived_constraints"][0]["excess_kg"], 332.37, places=2)

    def test_r04_tristate_mass_cap_soft_waiver_enforcement_and_budget3_closing_turn(self):
        bridge = make_r04_bridge()
        ev = make_r04_eval()
        cat = load_leak_free_catalog()

        # Case 1: soft_waivable, budget=3, model accepts S2 WITHOUT explicit waiver -> BLOCKED!
        def decide_no_waiver(catalog, ctx):
            n = len(ctx["evaluated_history"])
            if n == 1:
                return {"action": "PROPOSE_SPEC", "n1": 4, "n2": 6, "spec_id": "S1"}, {}
            if n == 2:
                return {"action": "PROPOSE_SPEC", "n1": 4, "n2": 6, "spec_id": "S2"}, {}
            return {"action": "ACCEPT_CANDIDATE", "candidate_id": 3, "n1": 4, "n2": 6, "spec_id": "S2", "waive_soft_mass_cap": False}, {}

        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            res1 = ds.run_search(
                bridge, 4, 6, "S0", Path("unused"), "r04_no_waiver",
                decision_provider=decide_no_waiver, evaluator=ev, candidate_catalog=cat,
                evaluation_budget=3, mass_cap=6000.0, mass_cap_mode="soft_waivable",
                mass_cap_scope="suspended_model",
            )
        self.assertIsNone(res1["accepted_by_model"])
        self.assertEqual(res1["outcome_state"], "FOUND_FEASIBLE_NOT_ACCEPTED")
        self.assertTrue(any(v["code"] == "MISSING_EXPLICIT_MASS_WAIVER" for v in res1["proposal_violations"]))

        # Case 2: soft_waivable, budget=3, model accepts S2 WITH explicit waiver on closing turn -> PASS!
        def decide_with_waiver(catalog, ctx):
            n = len(ctx["evaluated_history"])
            if n == 1:
                return {"action": "PROPOSE_SPEC", "n1": 4, "n2": 6, "spec_id": "S1"}, {}
            if n == 2:
                return {"action": "PROPOSE_SPEC", "n1": 4, "n2": 6, "spec_id": "S2"}, {}
            return {"action": "ACCEPT_CANDIDATE", "candidate_id": 3, "n1": 4, "n2": 6, "spec_id": "S2", "waive_soft_mass_cap": True}, {}

        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            res2 = ds.run_search(
                bridge, 4, 6, "S0", Path("unused"), "r04_with_waiver",
                decision_provider=decide_with_waiver, evaluator=ev, candidate_catalog=cat,
                evaluation_budget=3, mass_cap=6000.0, mass_cap_mode="soft_waivable",
                mass_cap_scope="suspended_model",
            )
        self.assertEqual(res2["accepted_by_model"], "S2")
        self.assertEqual(res2["outcome_state"], "ACCEPTED_VERIFIED")
        self.assertEqual(res2["proposal_violations"], [])

        # Case 3: hard cap, budget=3 -> S2 rejected, budget exhausted (NOT proven infeasible since S3..S6 untested)
        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            res3 = ds.run_search(
                bridge, 4, 6, "S0", Path("unused"), "r04_hard",
                decision_provider=decide_with_waiver, evaluator=ev, candidate_catalog=cat,
                evaluation_budget=3, mass_cap=6000.0, mass_cap_mode="hard",
                mass_cap_scope="suspended_model",
            )
        self.assertIsNone(res3["best"])
        self.assertIsNone(res3["accepted_by_model"])
        self.assertEqual(res3["outcome_state"], "BUDGET_EXHAUSTED")

        # Case 4: pending cap -> ACCEPT blocked, ASK_CLARIFICATION succeeds cleanly
        seq = iter([
            {"action": "ACCEPT_CANDIDATE", "candidate_id": 1, "n1": 4, "n2": 6, "spec_id": "S0"},
            {"action": "ASK_CLARIFICATION", "ask_field": "mass_permission", "reasoning": "请确认 6000 kg 上限是否允许让步及计重口径。"},
        ])
        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            res4 = ds.run_search(
                bridge, 4, 6, "S0", Path("unused"), "r04_pending",
                decision_provider=lambda c, ctx: (next(seq), {}), evaluator=ev, candidate_catalog=cat,
                evaluation_budget=3, mass_cap=6000.0, mass_cap_mode="pending",
                mass_cap_scope="unspecified",
            )
        self.assertTrue(any(v["code"] == "CLARIFICATION_REQUIRED_BEFORE_ACCEPT" for v in res4["proposal_violations"]))
        self.assertEqual(res4["outcome_state"], "CLARIFICATION_REQUIRED")
        self.assertEqual(res4["ask_field"], "mass_permission")

    def test_plate_material_and_thickness_locks_enforced(self):
        bridge = make_r04_bridge()
        plate_opts = [
            {"plate_id": "P_AL5", "material": "5052-H32", "thickness_mm": 5.0, "mass_kg": 5472.67, "lc7_rel_mm": 12.008, "pass": False},
            {"plate_id": "P_AL6", "material": "5052-H32", "thickness_mm": 6.0, "mass_kg": 5572.72, "lc7_rel_mm": 6.948, "pass": True},
            {"plate_id": "P_ST5", "material": "Q355B", "thickness_mm": 5.0, "mass_kg": 6358.32, "lc7_rel_mm": 4.207, "pass": True},
        ]

        def plate_eval(b, n1, n2, spec, run_root, tag):
            po = spec["plate_option"]
            return {"n1": n1, "n2": n2, "spec_id": spec["spec_id"], "plate_id": po["plate_id"],
                    "geometry_pass": True, "mechanics_pass": po["pass"], "mass_kg": po["mass_kg"]}

        # Lock plate_material=5052-H32 -> trying Q355B must fail; trying 5052-H32 6mm passes
        actions = iter([
            {"action": "PROPOSE_PLATE_MATERIAL", "plate_id": "P_ST5"},
            {"action": "PROPOSE_PLATE_MATERIAL", "plate_id": "P_AL6"},
            {"action": "ACCEPT_CANDIDATE", "candidate_id": 2, "n1": 4, "n2": 6, "spec_id": "S0"},
        ])
        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            res = ds.run_search(
                bridge, 4, 6, "S0", Path("unused"), "plate_lock",
                decision_provider=lambda c, ctx: (next(actions), {}),
                evaluator=plate_eval, candidate_catalog=load_leak_free_catalog(),
                evaluation_budget=3, hard_locks=["plate_material"], plate_options=plate_opts,
            )
        self.assertTrue(any(v["code"] == "VIOLATES_PLATE_MATERIAL_LOCK" for v in res["proposal_violations"]))
        self.assertEqual(res["outcome_state"], "ACCEPTED_VERIFIED")
        self.assertEqual(res["accepted_candidate_id"], 2)

    def test_p16_active_local_check_blocks_blind_accept_and_catches_overload(self):
        bridge = make_r04_bridge()
        plate_opts = [
            {"plate_id": "ST4_STD", "material": "Q355B", "thickness_mm": 4.0, "mass_kg": 6086.34, "p16_mpa": 272.33, "p16_allow": 239.9, "p16_pass": False},
            {"plate_id": "ST5_RIB", "material": "Q355B", "thickness_mm": 5.0, "mass_kg": 6358.32, "p16_mpa": 176.40, "p16_allow": 239.9, "p16_pass": True},
        ]
        by_pid = {p["plate_id"]: p for p in plate_opts}

        def ev(b, n1, n2, spec, run_root, tag):
            po = spec["plate_option"]
            return {"n1": n1, "n2": n2, "spec_id": spec["spec_id"], "plate_id": po["plate_id"],
                    "geometry_pass": True, "mechanics_pass": True, "mass_kg": po["mass_kg"]}

        def local_chk(rec, zone):
            po = by_pid[rec["plate_id"]]
            return {"zone": zone, "load_kn": 3.5, "stress_mpa": po["p16_mpa"], "allow_mpa": po["p16_allow"], "pass": po["p16_pass"]}

        actions = iter([
            # Attempt blind accept without running P16 check -> must be blocked!
            {"action": "ACCEPT_CANDIDATE", "candidate_id": 1, "n1": 4, "n2": 6, "spec_id": "S0"},
            # Run P16 check on candidate 1 -> catches 272.33 > 239.9 MPa failure!
            {"action": "REQUEST_LOCAL_CHECK", "candidate_id": 1, "target_zone": "P16"},
            # Upgrade plate option -> candidate 2
            {"action": "PROPOSE_PLATE_MATERIAL", "plate_id": "ST5_RIB"},
            # Run P16 check on candidate 2 -> passes 176.40 < 239.9 MPa
            {"action": "REQUEST_LOCAL_CHECK", "candidate_id": 2, "target_zone": "P16"},
            # Now accept candidate 2 -> ACCEPTED_VERIFIED!
            {"action": "ACCEPT_CANDIDATE", "candidate_id": 2, "n1": 4, "n2": 6, "spec_id": "S0"},
        ])
        with patch.object(ds, "freeze_design_json", return_value={"dry_run": True}):
            res = ds.run_search(
                bridge, 4, 6, "S0", Path("unused"), "p16_gate",
                decision_provider=lambda c, ctx: (next(actions), {}),
                evaluator=ev, candidate_catalog=load_leak_free_catalog(),
                evaluation_budget=3, required_local_zones=["P16"],
                local_check_evaluator=local_chk, plate_options=plate_opts,
            )
        self.assertTrue(any(v["code"] == "REQUIRED_LOCAL_CHECK_MISSING_OR_FAILED" for v in res["proposal_violations"]))
        self.assertFalse(res["evaluations"][0]["feasible"])
        self.assertTrue(res["evaluations"][1]["feasible"])
        self.assertEqual(res["outcome_state"], "ACCEPTED_VERIFIED")
        self.assertEqual(res["accepted_candidate_id"], 2)


if __name__ == "__main__":
    unittest.main()
