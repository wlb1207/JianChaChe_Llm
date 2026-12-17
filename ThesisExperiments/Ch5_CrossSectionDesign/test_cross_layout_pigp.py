"""Unit & parity tests for Cross-Layout Continuous-Gauge Residual PI-GP (Thesis Ch 5.1–5.2)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cross_layout_pigp import (
    CrossLayoutPiGpEnsemble,
    FEATURE_NAMES,
    compute_cross_layout_physics_and_features,
)

HYPER_PATH = Path(__file__).resolve().parent / "cross_layout_pigp_hyperparams.json"


class CrossLayoutPiGpTests(unittest.TestCase):
    def test_physics_prior_cantilever_and_continuous_gauge_monotonicity(self):
        base = {
            "n1": 4, "n2": 5, "inner_delta_mm": 0.0, "arm_delta_mm": 0.0,
            "upper_b": 70.0, "upper_h": 70.0, "upper_t": 5.0,
            "lower_b": 70.0, "lower_h": 70.0, "lower_t": 5.0,
            "web_t": 5.0, "col70_t": 5.0, "material": "Q355B",
            "live_total_n": 15690.0, "measured_web_override": False,
        }
        p45, f45 = compute_cross_layout_physics_and_features(base)
        p46, f46 = compute_cross_layout_physics_and_features({**base, "n2": 6})
        p_g46, _ = compute_cross_layout_physics_and_features({**base, "inner_delta_mm": 200.0})
        p_arm, _ = compute_cross_layout_physics_and_features({**base, "arm_delta_mm": 10.0})
        p_cal, _ = compute_cross_layout_physics_and_features({**base, "measured_web_override": True})

        self.assertEqual(len(f45), len(FEATURE_NAMES))
        self.assertAlmostEqual(p45["mass"], 5587.65, delta=60.0)
        self.assertGreater(p46["lc2_defl"], p45["lc2_defl"] * 1.35)
        self.assertLess(p46["modal_f1"], p45["modal_f1"])
        self.assertAlmostEqual(p_g46["l_span_mm"], 4600.0, places=2)
        self.assertGreater(p_arm["l_cant_mm"], p45["l_cant_mm"])
        self.assertGreater(p_cal["lc2_defl"], p45["lc2_defl"])
        self.assertGreater(f46[11], f45[11])  # ln_r_cant increases for n2=6

    def test_saved_ensemble_loads_and_matches_live_e2e_cases(self):
        if not HYPER_PATH.is_file():
            self.skipTest("Run run_ch5_cross_layout_pigp_benchmark.py first")
        ens = CrossLayoutPiGpEnsemble.load(HYPER_PATH)
        # Case 1: BI_E2E_G4600_R5_v2 live ANSYS truth: mass=5625.69, defl=15.982, stress=109.30, f1=1.452
        pred1 = ens.predict({
            "n1": 4, "n2": 5, "inner_delta_mm": 200.0, "arm_delta_mm": 0.0,
            "upper_b": 80.0, "upper_h": 80.0, "upper_t": 5.0,
            "lower_b": 80.0, "lower_h": 80.0, "lower_t": 5.0,
            "web_t": 5.0, "col70_t": 5.0, "material": "Q355B",
            "live_total_n": 20000.0, "measured_web_override": True,
        })
        self.assertLess(abs(pred1["responses"]["mass"]["mean"] - 5625.69) / 5625.69, 0.015)
        self.assertLess(abs(pred1["responses"]["lc2_defl"]["mean"] - 15.982) / 15.982, 0.04)
        self.assertTrue(pred1["chance_constrained"]["ucb95_all_pass"])

        # Case 2: BI_E2E_W16440_A10_v1 live ANSYS truth: mass=5581.21, defl=13.395, stress=99.47, f1=1.458
        pred2 = ens.predict({
            "n1": 4, "n2": 5, "inner_delta_mm": 0.0, "arm_delta_mm": 10.0,
            "upper_b": 80.0, "upper_h": 80.0, "upper_t": 5.0,
            "lower_b": 80.0, "lower_h": 80.0, "lower_t": 5.0,
            "web_t": 5.0, "col70_t": 5.0, "material": "Q355B",
            "live_total_n": 15000.0, "measured_web_override": True,
        })
        self.assertLess(abs(pred2["responses"]["mass"]["mean"] - 5581.21) / 5581.21, 0.015)
        self.assertLess(abs(pred2["responses"]["lc2_defl"]["mean"] - 13.395) / 13.395, 0.04)
        self.assertTrue(pred2["chance_constrained"]["ucb95_all_pass"])

        # Unseen unsafe 4x6 S0 @ 25kN (live ANSYS = 24.90 mm > 20.736 mm) MUST be rejected by UCB95!
        pred_bad = ens.predict({
            "n1": 4, "n2": 6, "inner_delta_mm": 0.0, "arm_delta_mm": 0.0,
            "upper_b": 70.0, "upper_h": 70.0, "upper_t": 5.0,
            "lower_b": 70.0, "lower_h": 70.0, "lower_t": 5.0,
            "web_t": 5.0, "col70_t": 5.0, "material": "Q355B",
            "live_total_n": 25000.0, "measured_web_override": True,
        })
        self.assertFalse(pred_bad["chance_constrained"]["ucb95_defl_pass"])


if __name__ == "__main__":
    unittest.main()
