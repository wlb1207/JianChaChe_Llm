"""Offline inventory, retrieval and two-revision publication contracts for Wave 4B."""
from __future__ import annotations

from copy import deepcopy
import json
import sqlite3
import unittest
from unittest.mock import patch

import knowledge_layer as kb
import wave4b_kb_evidence as evidence


class Wave4BKnowledgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = kb.UnifiedEngineeringKnowledgeService(include_user_data=False)
        cls.rows = cls.service.inventory()

    def first(self, question, store):
        result = self.service.Query(question, stores=[store], topK=1)
        self.assertEqual(result["unavailable_stores"], [])
        self.assertEqual(result["hit_count"], 1, question)
        return result["hits"][0]

    def test_manifest_includes_original_47_and_7_new_rules_with_real_digests(self):
        counts, files = evidence.standards()
        self.assertEqual((len(counts), sum(counts.values())), (9, 54))
        self.assertEqual(counts["GB_T_DRAWING_SPEC"], 4)
        self.assertEqual(counts["GB_4053_2_2009"], 3)
        self.assertEqual(sum(n.endswith(".md") for n in files), 54)

    def test_ladder_pitch_formula_and_table(self):
        hit = self.first("GB 4053.2-2009 钢斜梯优选倾角 踏步公式", "standards")
        self.assertTrue(hit["SourceId"].endswith("/01_inclination_and_step_formula.md"))
        for value in ("30°–75°", "30°–35°", "38°", "42°", "550 ≤ g + 2r ≤ 700", "线性插值"):
            self.assertIn(value, hit["Snippet"])
        for angle, rise, going in ((30, 160, 280), (35, 175, 250), (40, 185, 230), (45, 200, 200)):
            self.assertIn(f"| {angle}° | {rise} | {going} |", hit["Snippet"])
            self.assertEqual(going + 2 * rise, 600)

    def test_ladder_treads_and_handrails_are_distinct(self):
        for question, name, details in (
            ("钢斜梯踏板防滑重叠", "02_treads_and_slip_resistance", ("80 mm", "10–35 mm", "25 mm")),
            ("GB 4053.2 扶手高度集中载荷", "03_handrails_and_loads",
             ("860–960 mm", "890 N", "L/250", "GB 4053.3", "5.6.7")),
        ):
            hit = self.first(question, "standards")
            self.assertTrue(hit["SourceId"].endswith(name + ".md"))
            for value in details:
                self.assertIn(value, hit["Snippet"])

    def test_drawing_search_and_version_warning(self):
        for query in ("图幅 制图", "S01 尺寸链", "剖视图"):
            self.assertIn("/GB_T_DRAWING_SPEC/", self.first(query, "standards")["SourceId"])
        for item in self.rows["standards"]:
            if "/GB_4053_2_2009/" in item["SourceId"]:
                source = (kb.ROOT / item["SourceId"]).read_text(encoding="utf-8")
                self.assertIn("基于 GB 4053.2-2009 公开现行国标条文整理", source)
                self.assertIn("2027-01-01", source)

    def test_full_inventory_is_independent_of_top_k(self):
        self.assertEqual(tuple(self.rows), kb.STORE_IDS)
        self.assertEqual([len(self.rows[key]) for key in kb.STORE_IDS], [54, 46, 23, 121, 13, 15])
        self.assertEqual(len({r["SourceId"] for rows in self.rows.values() for r in rows}), 272)
        for store, items in self.rows.items():
            for row in items:
                self.assertEqual(set(row), set(kb.FIELDS))
                self.assertEqual(row["StoreId"], store)
                self.assertTrue(all(row.values()))

    def test_shared_catalog_all_entries_are_retrievable(self):
        path = kb.ROOT / kb.ENGINEERING_CATALOG
        self.assertEqual(evidence.digest(path.read_bytes()), kb.CATALOG_SHA256)
        entries = json.loads(path.read_bytes())["entries"]
        for row in entries:
            with self.subTest(source=row["SourceId"]):
                self.assertIn(row, self.rows[row["StoreId"]])
                self.assertEqual(self.first(row["SourceId"], row["StoreId"]), row)
        for store in kb.STORE_IDS[4:]:
            self.assertGreaterEqual(sum(r["StoreId"] == store for r in entries), 12)

    def test_query_ranking_topologies_and_diagnostics(self):
        for question, identity in (
            ("吊轨 H150 支座", "module.h150"), ("FRXFR", "module.frxfr"),
            ("K_BRACE", "module.k-brace"), ("X_BRACE", "module.x-brace"),
            ("P16 踩踏 网格", "sim.p16"), ("电偶腐蚀 DFM", "sim.dfm"),
            ("6-DOF 平衡", "sim.balance"), ("Goodman", "sim.fatigue"),
            ("自定义材料", "sim.material"), ("Wall6 Partial6", "sim.mapping"),
        ):
            store = "simulation_knowledge" if identity.startswith("sim.") else "functional_modules"
            self.assertEqual(self.first(question, store)["SourceId"], identity)

    def test_no_filler_rows_for_missing_topics_or_empty_subsets(self):
        for query in ("", "GB/T 999999-2099 的火星磁流体规范如何定义？", "气凝胶隔热规范", "nonexistent_unrelated"):
            result = self.service.Query(query)
            self.assertEqual(result["hits"], [], query)
            self.assertEqual(result["unavailable_stores"], [])
            self.assertFalse(any(result["store_counts"].values()))
        self.assertEqual(self.service.Query("桥梁", stores=[])["hits"], [])
        with self.assertRaises(ValueError):
            self.service.Query("anything", stores=["online"])

    def test_catalog_digest_mismatch_fails_closed_without_disk_changes(self):
        with patch.object(kb, "CATALOG_SHA256", "0" * 64):
            result = self.service.Query("H150", ["functional_modules"])
            self.assertEqual(result["unavailable_stores"], ["functional_modules"])
            self.assertEqual(result["hit_count"], 0)
            with self.assertRaises(ValueError):
                self.service.inventory()

    def test_case_audit_and_negative_leak_probe(self):
        _, audit = evidence.validate_inventory(self.rows)
        self.assertEqual(audit, dict(clean=42, repair_controls=4, quarantined=217, quarantined_leak_count=0))
        altered = deepcopy(self.rows)
        altered["cases"][0]["SourceId"] = "legacy#BI_Asym_A1_v1"
        with self.assertRaisesRegex(ValueError, "Quarantined"):
            evidence.validate_inventory(altered)

    def test_legacy_ids_are_filtered_from_cad_and_unmarked_database_cases(self):
        points = {r["copy"] for r in json.loads((kb.ROOT / kb.SPACE).read_bytes())["cad_verified_domain"]["verified"]}
        eligible = {r["Title"] for r in self.rows["mother_vehicle"]
                    if r["Provenance"].startswith("cad_verified_domain / design SHA-256")}
        self.assertEqual(len(eligible), 14)
        self.assertEqual(points - eligible,
                         {"Phase2_G4000_N45", "Phase2_G4400_N45", "Phase2_G5000_N55", "Phase2_P0_G2900_N34"})
        # The fixture is strictly in-memory. The only on-disk check uses this test's own path.
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.executescript("""
            CREATE TABLE design_cases (id INTEGER PRIMARY KEY, case_code TEXT, gates_passed_count INT,
                title TEXT, scene_tags TEXT, release_tag TEXT, notes TEXT, is_official_release INT);
            INSERT INTO design_cases VALUES
            (1, 'KB_ALLOWED_4B', 6, '', '', '', '', 1),
            (2, ' bi_asym_a1_V1 ', 6, '', '', '', '', 1),
            (3, 'KB_ISOLATED_4B', 6, '', '', '', 'Quarantined', 1),
            (4, 'KB_DRAFT_4B', 6, '', '', '', '', 0);
        """)
        service = kb.UnifiedEngineeringKnowledgeService(database_path=__file__)
        with patch.object(kb.sqlite3, "connect", return_value=connection) as opened:
            result = service.Query("KB_ALLOWED_4B BI_Asym_A1_v1 KB_ISOLATED_4B KB_DRAFT_4B", ["cases"])
            self.assertIn("mode=ro", opened.call_args.args[0])
        self.assertEqual([r["SourceId"] for r in result["hits"]], ["design_cases#KB_ALLOWED_4B"])

    def test_h150_contact_vs_proposed_gap_are_explicit(self):
        native = json.loads((kb.ROOT / kb.SPACE).read_bytes())["native_copy"]
        snippet = self.first("H150", "functional_modules")["Snippet"]
        self.assertIn(f"h-{native['portal7_y_mm']}+{native['portal7_linked_gap_mm']}", snippet)
        self.assertIn("h-85+20 mm 属待复核", snippet)
        self.assertEqual(100 - native["portal7_y_mm"] + native["portal7_linked_gap_mm"], 20)


class Wave4BPublicationTests(unittest.TestCase):
    def test_historical_knowledge_is_replayed_not_returned_by_default(self):
        original = evidence.sealed_document("3c")["knowledge_query"]
        sealed = evidence.sealed_knowledge_service(kb.ROOT)
        result = sealed.Query("桥梁断面 拓扑 倾角 材料 仿真", topK=1)
        self.assertEqual(result["hits"], original["hits"])
        self.assertEqual(len(sealed.inventory()["standards"]), 47)
        self.assertEqual(evidence.sealed_document("4a")["baseline_3c_evidence_sha256"], evidence.BASELINES["3c"])

    def test_shared_sources_require_both_versions_and_exact_inventory(self):
        key = kb.LAB + "knowledge_layer.py"
        published = {key: evidence.sealed_document("3c")["source_sha256"][key]}
        current = {key: evidence.sha256(key)}
        self.assertNotEqual(published, current)
        self.assertEqual(evidence.verify_shared_sources(current, published, current), published)
        with self.assertRaisesRegex(ValueError, "Unsealed"):
            evidence.verify_shared_sources(current, published, {})
        with patch.object(evidence, "git_blob", return_value=b"changed historical bytes"):
            with self.assertRaisesRegex(ValueError, "Historical source"):
                evidence.verify_shared_sources(current, published, current)
        with self.assertRaisesRegex(ValueError, "inventory"):
            evidence.verify_shared_sources({}, published, current)
        with self.assertRaisesRegex(ValueError, "Unsealed"):
            evidence.verify_shared_sources({"unrelated": "new"}, {"unrelated": "old"}, {"unrelated": "new"})

    def test_git_loader_and_physics_locks_must_match_their_independent_baselines(self):
        for path in evidence.PHYSICS:
            self.assertEqual(evidence.sha256(path), evidence.PHYSICS[path])
        for path in evidence.OTHER_BASELINE_BLOBS:
            self.assertEqual(evidence.digest(evidence.git_blob(path)), evidence.OTHER_BASELINE_BLOBS[path])
        with patch.dict(evidence.PHYSICS, {kb.LOCK: "0" * 64}):
            with self.assertRaisesRegex(ValueError, "physics convention"):
                evidence.build_evidence()

    def test_read_only_replay_and_unpublished_edit_detection(self):
        paths = [evidence.EVIDENCE, *(kb.ROOT / f"docs/wave{k}_evidence.json" for k in evidence.BASELINES)]
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
        data = evidence.verify_publication()
        self.assertEqual(evidence.encode(data), before[evidence.EVIDENCE][0])
        self.assertEqual(data["store_counts"], dict(zip(kb.STORE_IDS, (54, 46, 23, 121, 13, 15))))
        self.assertEqual(data["http_requests"], 0)
        altered = deepcopy(data)
        altered["source_sha256"][kb.LAB + "knowledge_layer.py"] = "0" * 64
        with patch.object(evidence, "build_evidence", return_value=altered):
            with self.assertRaisesRegex(ValueError, "stale"):
                evidence.verify_publication()
        self.assertEqual(before, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths})


if __name__ == "__main__":
    unittest.main()
