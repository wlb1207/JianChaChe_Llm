"""Offline numerical, provenance, solver readback, and publication regressions."""
from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pigp_calibrated_v4 as gp
import run_step1_pigp_v4 as run


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = gp.load_rows()
        cls.stats = run.offline_statistics(cls.rows)
        cls.full = gp.CalibratedPiGp.fit(cls.rows)

    def test_sealed_inputs_and_clean_fingerprints(self):
        self.assertEqual(len(run.sealed_inputs()), len(run.FROZEN))
        self.assertEqual(len(self.rows), 56)
        self.assertEqual(len({gp.fingerprint(r) for r in self.rows}), 56)
        for r in self.rows:
            self.assertEqual(gp.fingerprint(r), r["structure_fingerprint"])
        with self.assertRaises(ValueError):
            gp.CalibratedPiGp.fit([*self.rows, self.rows[0]])
        for field, value in (("archive_status", "PENDING"), ("max_force_error_n", .02),
                             ("global_beam_gap_mm", 6.), ("max_moment_error_nmm", 2.1),
                             ("max_force_error_n", "nan"), ("max_moment_error_nmm", -1.),
                             ("mass_kg", float("inf")), ("rst_sha256", "XYZ"),
                             ("structure_fingerprint", "0"*64)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                gp.CalibratedPiGp.fit([dict(self.rows[0], **{field: value}), *self.rows[1:]])

    def test_binary_parser(self):
        for v in ("0", 0, 0., "0.0", "false", " FALSE ", False, ""):
            self.assertEqual(gp.flag(v), 0.)
        for v in ("1", 1, 1., "true", True, "1.0", " TRUE "):
            self.assertEqual(gp.flag(v), 1.)
        for v in (-1, 2, "no", None, "nan", "0.1", math.inf):
            with self.subTest(value=v), self.assertRaises(ValueError):
                gp.flag(v)

    def test_protected_source_trees(self):
        # Content + relative name (not local timestamps or generated bin/obj).
        baseline = {
            "LlmWpfPrototype": (365, "0145cd4222fdd284a43a908257df4fd257bdaa624dc89b1f43672d9adf5cd93d"),
            "Tests": (19, "9faea7fe3c65435f8367b495bea2e95f5d828e55c8e81a38a4274b6e6d278c67"),
            "ThesisExperiments/Ch3_ConstraintTransition": (23, "1672de2d042f9b070ad2f4a3fecaecc5ecb69900dbd981211bd76212e6a52448"),
            "ThesisExperiments/Ch3_DataFoundation": (38, "a550b1b22b2e52db27e3be69bb7ed07966daa5bf358c9f54864b4a49d25ba648"),
            "ThesisExperiments/Ch3_ExtendedVV": (99, "726c7bb56efdbf36f91ae4ab44384069544e8cabd0359d4b7716433faf033de9"),
            "ThesisExperiments/Ch3_SurrogateBenchmark": (16, "80eb425c8c8e211c33a17131f70872a14d1dfe02dbe964c53c76c5225433b5f7"),
        }
        for relative, expected in baseline.items():
            root = run.ROOT / relative
            sha, count = hashlib.sha256(), 0
            for p in sorted(root.rglob("*")):
                if {"bin", "obj", "__pycache__"}.intersection(p.relative_to(root).parts) or not p.is_file():
                    continue
                sha.update(p.relative_to(root).as_posix().encode("utf-8") + b"\0")
                with p.open("rb") as stream:
                    sha.update(hashlib.file_digest(stream, "sha256").digest())
                count += 1
            self.assertEqual((count, sha.hexdigest()), expected, relative)

    def test_string_numeric_byte_identity(self):
        results = self.stats["invariance"]
        self.assertEqual(results["v3_half_bay_mismatches"], 54)
        self.assertTrue(results["byte_equal"])
        self.assertEqual(results["max_abs_diff"], 0.)
        j = gp.FEATURE_NAMES.index("half_section_flag")
        for r in self.rows:
            numeric = gp.native(r)
            integer = {**numeric, **{k: int(numeric[k]) for k in gp.FLAGS}}
            sample = self.full.predict(r)
            self.assertEqual(sample["features"][j], max(int(r[k]) for k in gp.FLAGS[:2]))
            self.assertEqual(run.encode(sample), run.encode(self.full.predict(integer)))
            self.assertEqual(run.encode(sample), run.encode(self.full.predict(numeric)))

    def test_beam_inventory_from_geometry_only(self):
        ap = run.ap
        self.assertEqual(run.sha(ap.BASELINE_CSV), "0f02afad263efda3e245a7ab5a15c97d464f079c1900848964eb557e3774484b")
        areas = {11: 1300., 12: 1300., 13: 900., 14: 900., 15: 324., 16: 230**2,
                 17: 210*190, 18: 1300., 19: 900., 21: 900*ap.COS_27, 22: 900*ap.COS_12}
        for n1, n2, kg in [(4, 5, gp.REFERENCE), (5, 5, gp.REFERENCE+gp.MID_BAY),
                           (4, 6, gp.REFERENCE+gp.ARM_PAIR)]:
            nodes, lines, *_ = ap.build_spliced_wireframe(n1, n2, measured_web_override=True)
            mass = {k: 0. for k in areas}
            for i, j, sec, _ in lines:
                mass[sec] += math.dist(nodes[i-1], nodes[j-1]) * areas[sec] * 7.85e-6
            actual = [mass[11], mass[12], mass[13]+mass[21]+mass[22], mass[18], mass[19],
                      mass[14], mass[15], mass[16]+mass[17]]
            np.testing.assert_allclose(actual, kg, rtol=0., atol=2e-6)

    def test_prior_material_and_wall_monotonicity(self):
        def parts(material, **other):
            return gp.mass_components(dict(material=material, **other))
        steel, high, al = (parts(k) for k in ("Q355B", "Q460C", "6061-T6"))
        self.assertEqual(steel, high)
        self.assertEqual(steel["m_fixed_steel"], al["m_fixed_steel"])
        self.assertEqual(steel["steel_components_kg"], al["steel_components_kg"])
        self.assertAlmostEqual(al["m_prior"], al["m_fixed_steel"] + 2700/7850*al["m_switched_truss"])
        self.assertLess(steel["m_prior"]*2700/7850, al["m_prior"])
        self.assertLess(al["m_prior"], steel["m_prior"])
        self.assertEqual(steel["apdl_log_offset"], 0.)
        self.assertLess(al["apdl_log_offset"], 0.)
        for key in ("upper_t", "lower_t", "web_t", "tower_t", "t_plate_mid"):
            ds = parts("Q355B", **{key: 6.})["m_prior"] - steel["m_prior"]
            da = parts("6061-T6", **{key: 6.})["m_prior"] - al["m_prior"]
            self.assertGreater(ds, 0)
            self.assertAlmostEqual(da/ds, 1 if key in ("tower_t", "t_plate_mid") else 2700/7850)
        self.assertEqual(gp.physics_prior(self.rows[3]), gp.physics_prior(gp.project(self.rows[3])))


    def test_known_3a_material_cards_and_measurement_equation(self):
        for grade in gp.MATERIALS[:2]:
            card = run.cases.material_profile(grade)
            a, b = (dict(material=grade), dict(material=grade, material_profile=card))
            self.assertEqual(gp.mass_components(a), gp.mass_components(b))
            self.assertEqual(run.encode(self.full.predict(a)), run.encode(self.full.predict(b)))
            unknown = dict(b, material_profile=dict(card, guard="Q460C"))
            self.assertEqual(self.full.gate(unknown)["status"], gp.OOD)
        review = self.stats["mass_review"]
        self.assertFalse(review["fitted_aluminium_coefficients"])
        self.assertFalse(review["independent_weighing"])
        self.assertEqual(review["n"], 5)
        self.assertLess(review["mapped_prior_vs_apdl_mape_pct"], review["design_prior_vs_apdl_mape_pct"])
        self.assertLess(review["steel_only_fit_mape_pct"], review["mapped_prior_vs_apdl_mape_pct"])
        for r in self.rows:
            ledger = self.stats["mass_ledger"][r["case_id"]]
            components = ledger["steel_components_kg"]
            steel = set(review["fixed_design"]) - set(review["additional_switched_in_macro"])
            mapped = sum(m if key in steel else m*ledger["rho_ratio"] for key, m in components.items())
            self.assertAlmostEqual(mapped, ledger["m_prior"] * math.exp(ledger["apdl_log_offset"]))

    def test_no_test_outcome_in_prediction_or_calibration(self):
        folds = gp.v3.stratified_folds(self.rows)
        folds += [[i for i, r in enumerate(self.rows) if r["material"] == g] for g in gp.MATERIALS]
        for fold in folds:
            train = [r for i, r in enumerate(self.rows) if i not in fold]
            test = [self.rows[i] for i in fold]
            # Remove every outcome, path and receipt. Identity keys only
            # survive for the split assertions and are projected away.
            blind = [dict(gp.project(r), case_id=r["case_id"], structure_fingerprint=r["structure_fingerprint"])
                     for r in test]
            self.assertEqual(run.encode(run.predict_fold(train, test, "blind")),
                             run.encode(run.predict_fold(train, blind, "blind")))
            with self.assertRaisesRegex(ValueError, "overlap"):
                run.predict_fold(train, [train[0]], "bad")

    def test_inner_holdout_is_not_used_for_location_or_scale(self):
        base = self.rows[:45]
        model = gp.CalibratedPiGp.fit(base)
        for i in (0, 3, 17, 44):
            changed = list(base)
            changed[i] = dict(changed[i], **{k: float(changed[i][k])*10 for k in gp.TARGETS})
            altered = gp.CalibratedPiGp.fit(changed)
            np.testing.assert_array_equal(model.loo_mean[i], altered.loo_mean[i])
            np.testing.assert_array_equal(model.loo_sigma[i], altered.loo_sigma[i])
            np.testing.assert_allclose((altered.signed[i] - model.signed[i])*model.loo_sigma[i],
                                       math.log(10), atol=1e-12)
            direct = gp.CalibratedPiGp.fit(base[:i]+base[i+1:]).predict(gp.project(base[i]))["responses"]
            prior = gp.physics_prior(base[i])["responses"]
            np.testing.assert_allclose([math.log(direct[k]["mean"]/prior[k]) for k in gp.TARGETS],
                                       model.loo_mean[i], atol=1e-10)
            np.testing.assert_allclose([direct[k]["sigma_log"] for k in gp.TARGETS],
                                       model.loo_sigma[i], atol=1e-10)

    def test_jackknife_endpoints_against_independent_refits(self):
        self.assertEqual([gp.rank95(n) for n in (9, 19, 44, 45, 56)], [10, 19, 43, 44, 55])
        rows, candidate = self.rows[:44], self.rows[54]
        model = gp.CalibratedPiGp.fit(rows)
        predicted = model.predict(candidate)["responses"]
        lo, hi, upper = [], [], []
        for i, left in enumerate(rows):
            refit = gp.CalibratedPiGp.fit(rows[:i]+rows[i+1:])
            hold = refit.predict(left)["responses"]
            test = refit.predict(candidate)["responses"]
            def entries(data, key):
                return np.array([data[k][key] for k in gp.TARGETS])
            signed = np.log(gp.observations(left)/entries(hold, "mean")) / entries(hold, "sigma_log")
            np.testing.assert_allclose(signed, model.signed[i], atol=1e-9)
            mean, err = entries(test, "mean"), entries(test, "sigma_log") * signed
            lo.append(mean*np.exp(-abs(err)))
            hi.append(mean*np.exp(abs(err)))
            upper.append(mean*np.exp(err))
        for key, seq, pos in [("lower95", lo, 1), ("upper95", hi, 42), ("ucb95", upper, 42)]:
            np.testing.assert_allclose(entries(predicted, key), np.sort(seq, axis=0)[pos], rtol=1e-9)
        self.assertTrue(any(predicted[t]["ucb95"] < predicted[t]["upper95"] for t in gp.TARGETS))

    def test_cv5_fixed_partition_calibration_and_width(self):
        cv = self.stats["cv5"]
        self.assertEqual([f["test_indices"] for f in cv["folds"]], gp.v3.stratified_folds(self.rows))
        self.assertEqual(len({r["fingerprint"] for r in cv["out_of_fold"]}), 56)
        for f in cv["folds"]:
            cal = f["calibration"]
            self.assertEqual(set(cal["omitted"]), {r["structure_fingerprint"] for r in self.rows
                                                   if r["case_id"] in f["train_ids"]})
            self.assertFalse(set(f["test_ids"]) & set(f["train_ids"]))
            self.assertEqual(len(cal["signed_scores"]), cal["n_train"])
            self.assertEqual(cal["rank"], math.ceil(.95*(cal["n_train"]+1)))
        for t in gp.TARGETS:
            a, b = cv["v3"][t], cv["v4"][t]
            self.assertGreaterEqual(b["picp95_pct"], 95.)
            self.assertGreaterEqual(b["covered95"], 54)
            self.assertGreaterEqual(b["covered_ucb95"], 54)
            self.assertEqual(b["covered_ucb95"] + len(b["exceeded_ucb95_ids"]), 56)
            self.assertLess(b["mpiw_pct"], a["mpiw_pct"])
            self.assertGreater(b["mpiw"], 0.)
            self.assertLess(b["rmse"], a["rmse"])
            self.assertLess(b["mape_pct"], a["mape_pct"])
            self.assertTrue(all(math.isfinite(b[k]) for k in ("rmse", "mape_pct", "mpiw", "picp95_pct")))

    def test_lomo_disjoint_materials_and_actual_improvement(self):
        lomo = self.stats["lomo"]
        for mat, count in zip(gp.MATERIALS, (5, 4, 47)):
            r = lomo[mat]
            self.assertEqual(r["n"], count)
            self.assertEqual(set(r["split"]["train_ids"]), {s["case_id"] for s in self.rows if s["material"] != mat})
            self.assertEqual({sample["material"] for sample in r["out_of_fold"]}, {mat})
            self.assertLess(r["v4"]["mass_kg"]["mape_pct"], r["v3"]["mass_kg"]["mape_pct"])
        self.assertLess(lomo["6061-T6"]["v4"]["mass_kg"]["mape_pct"], 1.)
        self.assertLess(lomo["6061-T6"]["v4"]["lc2_global_uymin_mm"]["mape_pct"],
                        lomo["6061-T6"]["v3"]["lc2_global_uymin_mm"]["mape_pct"])
        self.assertFalse(lomo["Q355B"]["split"]["calibration"]["finite"])
        self.assertIsNone(lomo["Q355B"]["v4"]["mass_kg"]["picp95_pct"])
        small = gp.CalibratedPiGp.fit([s for s in self.rows if s["material"] != "Q355B"])
        decision = small.gate(self.rows[0])
        self.assertFalse(decision["allow_surrogate_decision"])
        self.assertEqual(decision["reason"], "INSUFFICIENT_FINITE_CALIBRATION_RANK")

    def test_historical_crosscheck_is_independent_of_training(self):
        history = self.stats["historical_diagnostics"]
        self.assertEqual(history["total_fields"], 392)
        self.assertFalse(history["use_in_gp"])
        self.assertFalse(history["historical_binary_attribution"])
        self.assertEqual({v["case_id"] for v in history["records"]}, {r["case_id"] for r in self.rows})
        self.assertEqual(history["successive"], 45)
        self.assertEqual(history["peak_above_1m"], 42)
        self.assertEqual(history["lc2_above_1m"], 39)
        self.assertEqual(sum("card" in v for v in history["records"]), 5)
        for v in history["records"]:
            self.assertEqual(v["target_fields_matched"], len(gp.TARGETS))
            self.assertEqual(set(v["global_usum_mm"]), set(run.STEPS))
            self.assertEqual(max(v["global_usum_mm"].values()), v["peak_usum_mm"])
        # Even a wildly different diagnostic cannot change the feature vector or prediction.
        for r in self.rows:
            inputs = dict(r, lc2_global_usum_mm=1.e9, eqslv="unknown", nested_disjoint_z_reselections=False)
            self.assertEqual(gp.project(r), gp.project(inputs))
        with patch.object(run, "historical_diagnostics", side_effect=AssertionError("Used auxiliary results")):
            model = gp.CalibratedPiGp.fit(self.rows)
            self.assertEqual(model.predict(self.rows[0]), self.full.predict(self.rows[0]))

    def test_ungated_224_and_nontrivial_ood(self):
        rows = self.stats["cv5"]["out_of_fold"]
        counts = [(r["actual"][t] > limit, r["predictions"]["v4"][t]["ucb95"] <= limit)
                  for r in rows for t, limit in gp.CONSTRAINTS.items()]
        self.assertEqual(len(counts), 224)
        self.assertEqual(sum(e for e, _ in counts), 6)
        self.assertEqual(sum(e and s for e, s in counts), 0)
        self.assertGreater(sum(s for _, s in counts), 0)
        self.assertEqual(len(self.stats["false_safe"]["v4"]["decisions"]), len(counts))
        self.assertEqual(self.stats["false_safe"]["v4"]["unique_cases_exceeding"], 5)
        self.assertEqual(self.stats["ood"]["rejected"], 6)
        self.assertEqual(self.stats["ood"]["checked"], 6)
        self.assertEqual(self.stats["ood"]["in_domain_control"], "IN_DOMAIN_HIGH_CONFIDENCE")
        for r in self.stats["ood"]["probes"]:
            self.assertTrue(r["gate"]["requires_direct_ansys"])
            self.assertIsNone(r["gate"]["prediction"])
            self.assertFalse(r["gate"]["allow_surrogate_decision"])


class PhysicalVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = gp.load_rows()
        cls.evidence = json.loads(run.EVIDENCE.read_bytes())
        cls.result = cls.evidence["mpp"]

    def test_search_is_prospective_and_exhaustive(self):
        original = {r["structure_fingerprint"] for r in self.rows}
        plan = run.freeze_search(self.rows)
        self.assertEqual(plan, self.result["plan"])
        self.assertEqual((Path(self.result["path"])/"plan.json").read_bytes(), run.encode(plan))
        all_seen = set()
        for group, count, key in zip(plan["searches"], (8, 4), (gp.TARGETS[2], gp.TARGETS[3]), strict=True):
            self.assertNotIn(group["nominal_fingerprint"], original)
            self.assertEqual(len(group["corners"]), count)
            self.assertEqual(group["selected_fingerprint"], group["corners"][0]["structure_fingerprint"])
            self.assertEqual(group["corners"][0]["control"], key)
            margins = []
            for c in group["corners"]:
                fp = gp.fingerprint(c["inputs"])
                self.assertEqual(fp, c["structure_fingerprint"])
                self.assertNotIn(fp, original | all_seen)
                all_seen.add(fp)
                self.assertNotEqual(c["gate"]["status"], gp.OOD)
                margins.append(min(1-c["responses"][t]["ucb95"]/limit for t, limit in gp.CONSTRAINTS.items()))
                tokens = c["apdl"]["tokens"]
                self.assertEqual(tokens["UPPER_T"], tokens["LOWER_T"])
                self.assertEqual(tokens["UPPER_T"], c["inputs"]["upper_t"])
                self.assertEqual(tokens["ARM_RESID_MM"], c["inputs"]["arm_delta_mm"])
                self.assertEqual(tokens["L_SPAN_MM"], 1050*c["inputs"]["n1"]+2*c["inputs"]["inner_delta_mm"])
                self.assertEqual(c["apdl"]["step_map"], run.STEPS)
                self.assertTrue(c["apdl"]["geometry_passed"])
            self.assertEqual(margins, sorted(margins))
        self.assertEqual(len(all_seen), 12)

    def test_replay_actual_binary_and_receipts_without_solver(self):
        before = {p: p.stat().st_mtime_ns for p in (run.EVIDENCE, run.REPORT, gp.DATASET)}
        with patch.object(run, "run_solver", side_effect=AssertionError("Unexpected solve")), \
             patch.object(run, "create", side_effect=AssertionError("Unexpected write")):
            actual = run.mpp_experiment(self.result["plan"], live=False, batch_name=self.result["batch"])
        self.assertEqual(actual, self.result)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in before})
        self.assertEqual(len({r["rst_sha256"] for r in actual["cases"]}), 2)
        for record in actual["cases"]:
            folder = Path(record["case_dir"])
            self.assertEqual(folder.parent.parent, run.STUDY)
            self.assertEqual(run.sha(folder/"case.rst"), record["rst_sha256"])
            self.assertEqual(run.sha(folder/"step1_receipt.json"), record["receipt_sha256"])
            self.assertFalse((folder/"archive_receipt.json").exists())
            self.assertGreater(record["rst_bytes"], 16*1024**2)
            self.assertEqual(record["runner"]["version_tag"], "v180")
            self.assertEqual(record["runner"]["exit_code"], 0)
            self.assertEqual(record["runner"]["error_count"], 0)
            self.assertEqual(record["runner"]["warning_count"], 0)
            self.assertEqual(len(record["rst_residuals"]), 11)
            self.assertLessEqual(record["max_force_error_n"], .01)
            self.assertLessEqual(record["max_moment_error_nmm"], 2.)
            self.assertLessEqual(record["global_beam_gap_mm"], 5.)
            self.assertLess(abs(record["rst_mass_error_kg"]), .001)
            self.assertFalse(record["engineering_release"])
            self.assertTrue(record["p16_bearing_verified"])
            self.assertEqual(set(record["comparisons"]), set(gp.TARGETS))
            for key, point in record["comparisons"].items():
                y = record["truth"][key]
                self.assertEqual(point["ansys"], y)
                self.assertEqual(point["covered95"], point["lower95"] <= y <= point["upper95"])
                self.assertEqual(point["under_ucb95"], y <= point["ucb95"])

    def test_p35_unresolved_rigid_motion_and_exclusions(self):
        for record in self.result["cases"]:
            diag = record["p35_diagnostic"]
            self.assertFalse(diag["amplitude_accepted"])
            self.assertTrue(diag["nested_disjoint_z_reselections"])
            self.assertEqual(len(diag["shell_locators"]), 2)
            self.assertTrue(all(len(a) == 1 for a in diag["shell_locators"]))
            self.assertEqual(diag["beam_candidate_counts"]["second_as_written"], 0)
            self.assertGreater(diag["beam_candidate_counts"]["second_if_reselected"], 0)
            self.assertEqual(set(diag["steps"]), set(run.STEPS))
            self.assertLess(diag["max_fit_error_mm"], 1.e-6)
            self.assertEqual(diag["peak_step"], max(diag["steps"], key=lambda k: diag["steps"][k]["max_usum_mm"]))
            for entry in diag["steps"].values():
                self.assertAlmostEqual(math.hypot(*entry["u_mm"]), entry["max_usum_mm"], delta=1.e-7)
                self.assertLessEqual(entry["max_usum_mm"], entry["global_usum_mm"] + .001)
            self.assertFalse(record["engineering_release"])
        for trial in self.result["excluded_attempts"]:
            self.assertEqual(trial["status"], "EXCLUDED_NUMERICAL_AUDIT")
            self.assertTrue(trial["failures"])
            self.assertNotIn(trial["rst_sha256"], {r["rst_sha256"] for r in self.result["cases"]})
            if trial["batch"] == "batch_0001":
                self.assertEqual(trial["solver"], "sparse")
                self.assertGreater(trial["max_moment_error_nmm"], 2.)
                self.assertTrue(trial["predictions_unchanged"])

    def test_corner_decisions_and_actual_combination(self):
        d, s = self.result["cases"]
        for case in (d, s):
            self.assertEqual(case["actual_combination_down_mm"], -min(case["combination_uymin_mm"].values()))
            self.assertEqual(case["actual_combination_b_mpa"], max(case["combination_steps_mpa"].values()))
            self.assertTrue(all(p["covered95"] and p["under_ucb95"] for p in case["comparisons"].values()))
        self.assertLess(d["comparisons"][d["control"]]["ucb95"], gp.CONSTRAINTS[d["control"]])
        self.assertGreater(s["comparisons"][s["control"]]["ansys"], gp.CONSTRAINTS[s["control"]])
        self.assertGreater(s["comparisons"][s["control"]]["ucb95"], gp.CONSTRAINTS[s["control"]])
        self.assertLess(s["min_support_rfy_n"], 0.)
        self.assertLess(s["clearance_min_mm"], run.cases.BRIDGE["min_clearance_mm"])

    def test_immutable_input_and_reported_evidence(self):
        self.assertEqual(self.evidence["frozen_sha256"], run.sealed_inputs())
        for name, expected in self.evidence["code_sha256"].items():
            self.assertEqual(expected, run.sha(HERE/name))
        for name, expected in self.evidence["artifacts_sha256"].items():
            self.assertEqual(expected, run.sha(run.DOCS/name))
        self.assertEqual(self.evidence["dataset_sha256"], run.sha(gp.DATASET))
        self.assertEqual(run.report_markdown(self.evidence).encode(), run.REPORT.read_bytes())
        self.assertEqual(len(self.evidence["cv5"]["out_of_fold"]), 56)
        self.assertEqual(self.evidence["false_safe"]["v4"]["count"], 0)
        self.assertFalse(self.evidence["engineering_release"])

    def test_editable_figure_and_dpi(self):
        from PIL import Image
        fig = self.evidence["figure"]
        tree = ET.fromstring(run.FIGURE.with_suffix(".svg").read_bytes())
        texts = tree.findall(".//{*}text")
        self.assertGreater(len(texts), 40)
        self.assertEqual(len(texts), fig["svg_text_count"])
        self.assertFalse(tree.findall(".//{*}image"))
        self.assertIn("最不利角点", "".join(tree.itertext()))
        self.assertEqual(fig["overlapping_boxes"], 0)
        self.assertEqual(fig["clipped_boxes"], 0)
        self.assertLessEqual(fig["max_alignment_error_pt"], 1.5)
        with Image.open(io.BytesIO(run.FIGURE.with_suffix(".png").read_bytes())) as im:
            self.assertEqual(im.size, (fig["width_px"], fig["height_px"]))
            for value in im.info["dpi"]:
                self.assertAlmostEqual(value, 300., delta=.01)
            im.verify()


if __name__ == "__main__":
    unittest.main()
