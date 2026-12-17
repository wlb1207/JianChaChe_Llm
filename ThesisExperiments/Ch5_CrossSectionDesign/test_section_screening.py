"""Regression tests for explicit material cards and evidence scope. No licensed solver required."""
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace

from build_parametric_apdl import ApdlDesignParams, evaluate_apdl_metrics, generate_apdl_macro
from section_materials import normalize_profile


class ScreeningChecks(unittest.TestCase):
    def setUp(self):
        self.card = dict(truss="Q355B", portal="Q355B", guard="Q355B", plate="5083-H116", plate_mm=[5,5,4])
        self.p = ApdlDesignParams(n1=4, n2=6, do_modal=1, do_fatigue=1, live_total_n=20000,
                                  material_profile=self.card).resolved()
        # Synthetic data exercise the evaluator only, never used as solver evidence.
        self.results = dict(l_span_mm=4200, l_cant_mm=8000, mass_tot_kg=1000, n_plat_left=11,
            n_plat_right=11, n_shell_elems=5000, lc1_rfy_n=29806.65, lc2_rfy_n=24806.65,
            lc5_rfy_n=20000, lc6_rfy_n=9806.65, lc1_uytip_mm=-8, lc2_uytip_mm=-12,
            lc2_uymid_mm=-1, lc2_usum_mm=16, lc5_uytip_mm=-4, lc5_uymid_mm=-0.5,
            lc7_p35_wrel_mm=3, lc7_p17_wrel_mm=2, fat_min_nf_k3=3, fat_min_nf_k4=2,
            fat_ctrl_dom=1, fat_ctrl_life4_1e4=400, fat_max_ds_mpa=20)
        self.results.update({f"n_sup{i}": 1 for i in range(1,5)})
        self.results.update({f"lc{i}_smain_mpa": 90 for i in (1,2,4,5,6)})
        self.results.update({f"lc7_p{i}_mpa": 105 for i in (35,17,11,16,18)})
        self.results.update({f"f_mode{i}_hz": 1.25*i for i in range(1,4)})
        self.results.update({f"fat_dom{i}_nfk4": 2 for i in range(1,6)})

    def test_joint_load_does_not_imply_local_or_vehicle_verification(self):
        a = evaluate_apdl_metrics(self.results,self.p)
        self.assertTrue(a["overall_pass"],a)
        self.assertFalse(a["whole_vehicle_verified"])
        self.assertEqual(a["lc7_direct_load_zones"],["p35","p17"])
        self.assertEqual(a["independent_footprint_status"]["p16"],"NOT_RUN")

    def test_sentinel_missing_and_unrounded_failure(self):
        for name,value in [("lc7_p11_mpa",None),("lc2_rfy_n",float("nan")),("fat_min_nf_k4",999),
                           ("fat_min_nf_k4",0.99999),("f_mode1_hz",0.99999),("lc7_p17_mpa",145.3001)]:
            with self.subTest(name=name,value=value):
                self.assertFalse(evaluate_apdl_metrics({**self.results,name:value},self.p)["overall_pass"])
        for key in ("do_modal","do_fatigue"):
            self.assertFalse(evaluate_apdl_metrics(self.results,replace(self.p,**{key:0}))["overall_pass"])

    def test_material_profile_keeps_separate_end_cover(self):
        with tempfile.TemporaryDirectory() as scratch:
            file = Path(scratch)/"test.mac"
            generate_apdl_macro(self.p,file)
            macro = file.read_text(encoding="ascii")
            self.assertIn("T_PLATE_END = 4.0",macro)
            self.assertNotIn("T_PLATE_END = T_PLATE_MID",macro)
            self.assertIn("T_PLATE_INC = 5.000",macro)
            self.assertIn("DK_ALLOW = 145.300",macro)

    def test_unregistered_or_inconsistent_card_rejected(self):
        for edit in ({"plate":"5083-UNKNOWN"},{"plate_mm":[5,True,4]},{"cards_sha256":"bad"},{"truss":"6061-T6"}):
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                normalize_profile({**self.card,**edit})


if __name__ == "__main__":
    unittest.main()
