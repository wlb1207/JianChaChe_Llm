"""Offline regression checks for the published Wave 4C-2 experiment."""
from __future__ import annotations

import contextlib
import io
import json
import re
import unittest
from collections import Counter
from pathlib import Path, PurePosixPath
from unittest.mock import patch

import clean_pigp_v3 as gp
import wave4c_ablation_runner as runner
import wave4c_evidence as evidence
import wave4c_kb_benchmark as bench
from wave4a_stats import fisher_exact_two_sided, wilson_ci


def snapshot():
    return {p: (p.stat().st_mtime_ns, bench.sha256(p.read_bytes())) for p in evidence.OUTPUTS}


class Wave4CRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        with patch("sqlite3.connect", side_effect=AssertionError("No desktop data")), \
             patch("socket.socket.connect", side_effect=AssertionError("No network")), \
             patch("subprocess.Popen", side_effect=AssertionError("No process launch")):
            cls.blobs = evidence.build_artifacts()
        cls.after = snapshot()
        cls.receipt = json.loads(cls.blobs[evidence.EVIDENCE])
        ledger = json.loads(cls.blobs[evidence.LEDGER])
        cls.a2, cls.a3 = ledger["a2"], ledger["a3"]
        cls.old, cls.new = (cls.a3[key] for key in runner.POOLS)
        cls.rows42, cls.rows56 = runner.read_pools()
        _, cls.inventory, cls.tags, _ = bench.public_service()

    def test_01_batch_paths_and_prefix(self):
        batch = json.loads((bench.ROOT / "docs/wave4c_1_ansys_batch.json").read_bytes())
        self.assertEqual(batch["historical_dataset"], self.old["dataset"])
        self.assertEqual(batch["output_dataset"], self.new["dataset"])
        self.assertEqual(self.rows56[:42], [dict(r, wave_batch="CLEAN_0A_3A") for r in self.rows42])
        self.assertTrue(all(r["wave_batch"] == "CLEAN_4C" and r["source_convention_version"] == "0A-4C"
                            for r in self.rows56[42:]))
        self.assertEqual(len({r["structure_fingerprint"] for r in self.rows56}), 56)

    def test_02_verified_public_inventory_only(self):
        info = self.a2["inventory"]
        self.assertFalse(info["include_user_data"])
        self.assertEqual(info["store_counts"], bench.COUNTS)
        self.assertEqual(info["total_count"], 272)
        self.assertEqual((info["clean_cases"], info["repair_controls"], len(self.tags)), (42, 4, 217))
        sealed = json.loads((bench.ROOT / bench.SEAL).read_bytes())
        self.assertEqual(info["store_sha256"], sealed["store_sha256"])

    def test_03_cannot_hide_content_changes_as_eol(self):
        original = bench.lf_bytes

        def altered(path):
            raw = original(path)
            return raw + b" " if path.name == "knowledge_layer.py" else raw

        with patch.object(bench, "lf_bytes", side_effect=altered), self.assertRaisesRegex(ValueError, "Content mismatch"):
            bench.public_service()

    def test_04_task_coverage_real_unique_gold(self):
        balance = bench.validate_tasks(self.a2["tasks"], self.inventory)
        self.assertEqual(balance["single_by_store"], dict.fromkeys(bench.STORE_IDS, 4))
        self.assertEqual(balance["required_task_count"], dict.fromkeys(bench.STORE_IDS, 9))
        self.assertEqual(Counter(len(t["required_stores"]) for t in self.a2["tasks"]), {1: 24, 2: 6, 3: 6})
        self.assertEqual(balance["required_slots"], 54)
        self.assertEqual(self.a2["tasks"], bench.load_tasks())

    def test_05_invented_and_ambiguous_sources_are_invalid(self):
        for fake in ("unpublished_source", "verified/"):
            tasks = bench.load_tasks()
            tasks[0]["gold_source_patterns"]["standards"] = [fake]
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                bench.validate_tasks(tasks, self.inventory)

    def test_06_missing_required_store_cannot_be_waived(self):
        task = self.a2["tasks"][24]
        hit = next(h for h in self.inventory["standards"]
                   if task["gold_source_patterns"]["standards"][0] in h["SourceId"])
        score = bench.score_query(task, [hit], self.tags)
        self.assertFalse(score["full_evidence_pass"])
        self.assertEqual(score["missing_required_stores"], ["parameter_constraints"])

    def test_07_provenance_source_rank_and_store_are_required(self):
        task = self.a2["tasks"][0]
        hit = next(h for h in self.inventory["standards"]
                   if task["gold_source_patterns"]["standards"][0] in h["SourceId"])
        self.assertTrue(bench.score_query(task, [hit], self.tags)["full_evidence_pass"])
        other = dict(hit, SourceId="wrong")
        for hits in ([dict(hit, Provenance=" ")], [dict(hit, SourceId="")], [hit, dict(hit, Provenance=None)],
                     [dict(hit, StoreId="cases")], [other, other, other, hit]):
            self.assertFalse(bench.score_query(task, hits, self.tags)["full_evidence_pass"])

    def test_08_quarantine_is_a_hard_failure(self):
        task = self.a2["tasks"][4]
        clean = next(h for h in self.inventory["cases"]
                     if task["gold_source_patterns"]["cases"][0] in h["SourceId"])
        self.assertIn("QUARANTINED excluded", clean["Provenance"])
        self.assertTrue(bench.score_query(task, [clean], self.tags)["full_evidence_pass"])
        for bad in (dict(clean, SourceId="fixture#"+next(iter(self.tags))), dict(clean, Title="QUARANTINED"),
                    dict(clean, SourceId="pigp_legacy_217_audit.csv#unlisted")):
            score = bench.score_query(task, [clean, bad], self.tags)
            self.assertEqual(score["quarantined_leak_count"], 1)
            self.assertFalse(score["full_evidence_pass"])

    def test_09_all_288_queries_have_traceable_scopes(self):
        self.assertEqual(self.a2["query_count"], 288)
        self.assertEqual(self.a2["quarantined_leak_count"], 0)
        self.assertEqual(len(self.a2["variants"]), 8)
        for name, variant in self.a2["variants"].items():
            self.assertEqual(len(variant["queries"]), 36)
            for task, record in zip(self.a2["tasks"], variant["queries"]):
                self.assertEqual(task["id"], record["task_id"])
                self.assertEqual(set(record["matched"]), set(task["required_stores"]))
                self.assertEqual(len(record["returned_source_ids"]), record["hit_count"])
                self.assertEqual(sum(record["store_counts"].values()), record["hit_count"])
                self.assertEqual(record["untraceable_hit_count"], 0)
                self.assertLessEqual(record["hit_count"], 3*len(variant["active_stores"]))
                for store, hits in record["matched"].items():
                    for hit in hits:
                        self.assertIn(store, variant["active_stores"])
                        self.assertIn(hit["SourceId"], record["returned_source_ids"])
                        self.assertTrue(1 <= hit["rank"] <= 3 and hit["Provenance"].strip())
                        self.assertTrue(any(p in hit["SourceId"] for p in task["gold_source_patterns"][store]))
                if name == "no_kb":
                    self.assertEqual(record["hit_count"], 0)

    def test_10_full_and_no_kb_rates_pairs_and_wilson(self):
        for name, k in (("full_6_stores", 36), ("no_kb", 0)):
            v = self.a2["variants"][name]
            self.assertEqual(v["full_evidence_pass"]["k"], k)
            self.assertEqual(v["required_clause_recall_at_3"]["k"], 54 if k else 0)
            self.assertEqual(v["full_evidence_pass"]["wilson95"], dict(zip(("low", "high"), wilson_ci(k, 36))))
        tests = self.a2["variants"]["no_kb"]["comparison_to_full"]
        self.assertEqual(tests["mcnemar_p_two_sided"], 2**-35)
        self.assertEqual(tests["fisher_table"], [[36, 0], [0, 36]])

    def test_11_all_drop_tests_use_full_denominator(self):
        for s in bench.STORE_IDS:
            v = self.a2["variants"]["drop_"+s]
            self.assertEqual(v["full_evidence_pass"]["k"], 27)
            self.assertEqual(v["required_clause_recall_at_3"]["N"], 54)
            self.assertEqual(v["required_clause_recall_at_3"]["k"], 45)
            stats = v["comparison_to_full"]
            self.assertEqual((stats["first_only"], stats["second_only"]), (9, 0))
            self.assertEqual(stats["mcnemar_p_two_sided"], .00390625)
            self.assertAlmostEqual(stats["fisher_p_two_sided"], .002212194948757086)
            for target, rate in v["recall_at_3_by_store"].items():
                self.assertEqual((rate["k"], rate["N"]), (0 if target == s else 9, 9))

    def test_12_attribution_uses_four_exclusive_tasks_per_column(self):
        matrix = self.a2["attribution_matrix"]
        self.assertEqual(len(matrix), 6)
        for s in bench.STORE_IDS:
            key = "drop_" + s
            self.assertEqual(matrix[key], {k: float(s != k) for k in bench.STORE_IDS})
            self.assertTrue(all(v["N"] == 4 for v in self.a2["variants"][key]["single_store_tasks"].values()))

    def test_13_cv_matches_sealed_evaluator_for_both_csv_pools(self):
        for rows, result in ((self.rows42, self.old), (self.rows56, self.new)):
            self.assertEqual(result["cv"], gp.evaluate_cv(rows, 5))
            self.assertEqual(set(result["cv"]), set(gp.TARGETS) | {"false_safe"})
            self.assertEqual(len(result["out_of_fold"]), len(rows))
            self.assertEqual(result["cv"]["false_safe"]["checked"], len(rows)*4)
        self.assertAlmostEqual(self.new["cv"]["mass_kg"]["mape_pct"], 4.8856599057)

    def test_14_sparse_strata_sizes_and_honest_regressions(self):
        pairs = {"6061-T6": (1, 5), "Q460C": (2, 4), "Q355B": (39, 47), "K_BRACE": (2, 4),
                 "X_BRACE": (3, 4), "FRXFR": (2, 3), "standard": (35, 45)}
        for field, names in runner.STRATA.items():
            for name in names:
                self.assertEqual(tuple(d["strata"][field][name]["n"] for d in (self.old, self.new)), pairs[name])
        changes = self.a3["relative_mape_reduction_pct"]
        self.assertAlmostEqual(changes["6061-T6"]["lc2_global_uymin_mm"], 36.576855, places=5)
        self.assertTrue(all(changes["K_BRACE"][t] > 0 > changes["Q460C"][t] for t in runner.FOCUS))
        self.assertLess(changes["FRXFR"]["combo_b_peak_mpa"], 0)

    def test_15_zero_shot_untuned_and_disjoint(self):
        for pool, sizes in ((self.old, [1, 1, 2]), (self.new, [1, 5, 4])):
            for key, size in zip(runner.SLICES.values(), sizes):
                item = pool["zero_shot"][key]
                self.assertEqual(item["holdout_count"], size)
                self.assertTrue(all(item["validation"][t]["n"] == size for t in gp.TARGETS))
            ids = pool["zero_shot"]["leave_one_material"]["holdout_case_ids"]
            self.assertEqual(set(ids), {r["case_id"] for r in pool["out_of_fold"] if r["material"] == "6061-T6"})
        self.assertAlmostEqual(self.new["zero_shot"]["leave_one_material"]["validation"]["mass_kg"]["mape_pct"],
                               25.955609, places=5)

    def test_16_all_and_exceedance_false_safe_tables(self):
        for pool, n, m, raw in ((self.old, 168, 1, 0), (self.new, 224, 6, 2)):
            for key, total in (("all_constraints", n), ("actual_exceedances", m)):
                item = pool["false_safe"][key]
                self.assertEqual(item["tests"]["fisher_table"], [[0, total], [raw, total-raw]])
                self.assertEqual(item["tests"]["mcnemar_p_two_sided"], .5 if raw else 1.)
                self.assertEqual(item["tests"]["fisher_p_two_sided"],
                                 fisher_exact_two_sided(0, total, raw, total-raw))
                self.assertEqual(item["three_state_ucb95"]["k"], 0)
                self.assertEqual(item["raw_mean_proxy"]["k"], raw)
                self.assertEqual(item["raw_mean_proxy"]["N"], total)

    def test_17_two_stress_misses_are_one_case(self):
        fs = self.new["false_safe"]
        self.assertEqual((fs["distinct_exceeded_cases"], fs["distinct_raw_false_safe_cases"]), (5, 1))
        misses = [x for x in fs["exceedance_records"] if x["raw_mean_false_safe"]]
        self.assertEqual([round(x["mean"], 2) for x in misses], [233.11, 233.40])
        for x in misses:
            self.assertTrue(x["case_id"].endswith("/w4c_crit_2x5_60x60x5"))
            self.assertTrue(x["mean"] < x["limit"] < x["actual"] < x["ucb95"])
            self.assertEqual(x["gate_status"], runner.OOD)
            self.assertFalse(x["three_state_false_safe"])

    def test_18_fisher_threshold_does_not_overstate_significance(self):
        fs = self.new["false_safe"]
        self.assertAlmostEqual(fs["all_constraints"]["tests"]["fisher_p_two_sided"], .4988814317673378)
        sensitivity = fs["fisher_sensitivity"]
        self.assertEqual(sensitivity["first_k_below_005"], 6)
        self.assertTrue(sensitivity["previous_p"] > .05 > sensitivity["threshold_p"])

    def test_19_six_ood_probes_are_real_gate_decisions(self):
        d = self.a3["ood"]
        self.assertEqual(d["training_n"], 56)
        self.assertEqual({r["probe_id"] for r in d["probes"]}, {
            "angle_45_deg", "custom_new_material", "multi_zone_material", "span_8x8", "upper_h_150", "live_total_30000_n"})
        self.assertTrue(all(r["requires_direct_ansys"] and r["rejected"] for r in d["probes"]))
        self.assertEqual(d["tests"]["fisher_table"], [[6, 0], [0, 6]])
        self.assertAlmostEqual(d["tests"]["fisher_p_two_sided"], .0021645021645)
        self.assertEqual(d["tests"]["mcnemar_p_two_sided"], .03125)


    def test_20_fold_integrity_and_candidate_disjointness(self):
        for rows, result, sizes in ((self.rows42, self.old, [9, 9, 8, 8, 8]),
                                    (self.rows56, self.new, [12, 11, 11, 11, 11])):
            lookup = {r["case_id"]: r["structure_fingerprint"] for r in rows}
            folds = result["search"]["folds"]
            self.assertEqual([f["candidate_n"] for f in folds], sizes)
            self.assertEqual(sorted(i for f in folds for i in f["proxy_order"]), sorted(lookup))
            for fold in folds:
                train = {lookup[k] for k in fold["training_ids"]}
                test = {lookup[k] for k in fold["proxy_order"]}
                self.assertTrue(train.isdisjoint(test))
                self.assertEqual(len(train | test), len(rows))
                self.assertEqual(len(train), fold["train_n"])
                self.assertEqual(fold["alphabetical_order"], sorted(fold["proxy_order"]))
                self.assertEqual(fold["random_expected_calls"], (len(test)+1)/2)
        for field in ("case_id", "structure_fingerprint"):
            bad = dict(self.rows56[-1], **{field: self.rows56[0][field]})
            with self.assertRaisesRegex(ValueError, "Fold leakage"):
                runner.predict_fold(self.rows56[:44], [bad])

    def test_21_hidden_labels_cannot_change_predictions_or_ranks(self):
        train, test = self.rows56[:44], self.rows56[44:]
        poisoned = [dict(r, **{k: "UNAVAILABLE" for k in gp.TARGETS}) for r in test]
        self.assertTrue(set(gp.TARGETS).isdisjoint(runner.features_only(test[0])))
        clean = runner.predict_fold(train, test)
        blind = runner.predict_fold(train, poisoned)
        self.assertEqual(clean, blind)
        self.assertEqual(runner.proxy_order(clean), runner.proxy_order(blind))

    def test_22_proxy_priority_and_sensitivity(self):
        items = [dict(case_id=str(i), proxy_ucb_feasible=e == 0, predicted_mass_kg=m, max_exceedance_ratio=e)
                 for i, (m, e) in enumerate([(90, 0), (30, .5), (40, .1), (30, .4), (70, 0)])]
        self.assertEqual(runner.proxy_order(items), ["4", "0", "3", "1", "2"])
        self.assertEqual(runner.proxy_order(items, violation_first=True), ["4", "0", "2", "3", "1"])

    def test_23_first_true_optimum_and_totals(self):
        for rows, pool, ranks, fixed, random in ((self.rows42, self.old, [1, 7, 1, 1, 1], 24, 23.5),
                                                 (self.rows56, self.new, [1, 1, 10, 1, 1], 33, 30.5)):
            search = pool["search"]
            self.assertEqual([f["proxy_calls"] for f in search["folds"]], ranks)
            for fold in search["folds"]:
                feasible = [r for r in rows if r["case_id"] in fold["proxy_order"]
                            and all(abs(float(r[key])) <= limit for key, limit in gp.CONSTRAINTS.items())]
                best = min(feasible, key=lambda r: float(r["mass_kg"]))["case_id"]
                self.assertEqual(best, fold["lightest_feasible_case_id"])
                self.assertEqual(fold["proxy_order"].index(best)+1, fold["proxy_calls"])
            self.assertEqual(search["proxy_calls"], sum(ranks))
            self.assertEqual(search["alphabetical_calls"], fixed)
            self.assertEqual(search["random_expected_calls"], random)
            self.assertAlmostEqual(search["saving_vs_random"], 1 - sum(ranks)/random)
            self.assertEqual((search["proxy_top1"]["k"], search["proxy_top3"]["k"]), (4, 4))
            self.assertEqual(search["actual_solver_calls"], 0)

    def test_24_native_svg_and_300_dpi_png(self):
        for name in runner.FIG_NAMES:
            svg = self.blobs[evidence.DOCS / (name + ".svg")]
            png = self.blobs[evidence.QA_DIR / (name + ".png")]
            info = evidence.validate_figure(svg, png)
            self.assertEqual(info["dpi"], 300)
            self.assertGreater(info["svg_text_count"], 60)
            self.assertNotIn(b"<image", svg)
            self.assertNotIn(b"<dc:date>", svg)
            self.assertEqual(self.receipt["figures"][name]["clipped_boxes"], 0)
            self.assertEqual(self.receipt["figures"][name]["overlapping_boxes"], 0)

    def test_25_repeat_render_is_identical(self):
        figures, _ = runner.render_figures(self.a2, self.a3)
        for path in evidence.FIGURE_PATHS:
            self.assertEqual(figures[path.name], self.blobs[path])

    def test_26_publication_hashes_and_relative_paths(self):
        for p, blob in self.blobs.items():
            if p != evidence.EVIDENCE:
                self.assertEqual(self.receipt["artifacts"][evidence._path(p)]["sha256"], bench.sha256(blob))
            if p.suffix in (".md", ".json"):
                self.assertNotRegex(blob.decode(), r"[A-Za-z]:[/\\]")
        for name, digest in self.receipt["source_sha256"].items():
            self.assertEqual(PurePosixPath(name).as_posix(), name)
            self.assertFalse(Path(name).is_absolute() or "\\" in name or ".." in Path(name).parts)
            self.assertEqual(digest, bench.sha256(bench.lf_bytes(bench.ROOT / name)))

    def test_27_no_writes_and_byte_comparison_all_seven(self):
        self.assertEqual(self.before, self.after)
        self.assertEqual(len(self.blobs), 7)
        evidence.compare_bytes(self.blobs)
        for p in self.blobs:
            tampered = {**self.blobs, p: self.blobs[p] + b" "}
            with self.assertRaisesRegex(ValueError, re.escape(p.name)):
                evidence.compare_bytes(tampered)
        self.assertEqual(self.before, snapshot())

    def test_28_default_and_offline_never_publish(self):
        with patch.object(evidence, "build_artifacts", return_value=self.blobs), \
             patch.object(evidence, "_publish", side_effect=AssertionError("publish disabled")), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(evidence.main([]), 0)
            self.assertEqual(evidence.main(["--offline"]), 0)
        self.assertEqual(self.before, snapshot())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            evidence.main(["--offline", "--write"])

    def test_29_cli_denies_network_solver_and_unauthorized_writes(self):
        import os
        for event in ("socket.connect", "http.client.send", "urllib.Request", "subprocess.Popen",
                      "os.system", "os.remove", "os.rename"):
            with self.assertRaises(PermissionError):
                evidence._read_only_audit(event, ())
        with self.assertRaises(PermissionError):
            evidence._read_only_audit("open", (str(runner.BASELINE), "w", os.O_WRONLY))
        self.assertEqual(self.receipt["http_requests"], 0)
        for key in ("engineering_release", "whole_vehicle_verified", "online_llm_called",
                    "heavy_ansys_or_solidworks_started"):
            self.assertFalse(self.receipt[key])

    def test_30_report_discloses_dependence_and_uncertainty(self):
        report = self.blobs[evidence.REPORT].decode()
        for text in ("0.499", "同一辆车", "233.11", "233.40", "至少要有 6 次", "未达 0.05",
                     "LOCO", "LOMO", "LOTO", "Q460C 三项均退化", "54.10%", "53.19%", "命中次数"):
            self.assertIn(text, report)
        for item in self.new["false_safe"]["exceedance_records"]:
            self.assertIn(f"{item['ucb95']:.4f}", report)


if __name__ == "__main__":
    unittest.main()
