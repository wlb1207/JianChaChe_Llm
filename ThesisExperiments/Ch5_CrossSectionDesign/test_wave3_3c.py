from __future__ import annotations

import csv
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import clean_pigp_v3
import closed_loop_protocol as protocol
import decision_v4
from knowledge_layer import STORE_IDS, UnifiedEngineeringKnowledgeService
from section_materials import material_cards


ROOT = Path(__file__).resolve().parents[2]


def custom_card(code: str = "W3C-X1") -> dict:
    return {
        "code": code,
        "family": "Steel",
        "elasticModulusMpa": 198000.0,
        "poissonRatio": 0.29,
        "densityKgPerM3": 7800.0,
        "yieldStrengthMpa": 420.0,
        "tensileStrengthMpa": 530.0,
        "weldedHazStrengthMpa": 390.0,
        "allowableComboAMpa": 280.0,
        "allowableComboBMpa": 310.0,
        "allowableComboCMpa": 340.0,
        "allowedZones": ["Truss", "Portal"],
        "isWeldable": True,
    }


class Wave3CKnowledgeTests(unittest.TestCase):
    def test_all_six_stores_return_structured_provenance(self):
        result = UnifiedEngineeringKnowledgeService(ROOT).Query("桥梁断面 拓扑 倾角 材料 仿真", topK=1)
        self.assertEqual(result["stores"], list(STORE_IDS))
        self.assertEqual(set(result["store_counts"]), set(STORE_IDS))
        self.assertEqual({hit["StoreId"] for hit in result["hits"]}, set(STORE_IDS))
        self.assertEqual(result["hit_count"], 6)
        for hit in result["hits"]:
            self.assertTrue(all(hit[key] for key in ("StoreId", "SourceId", "Title", "Snippet", "Provenance")))

    def test_custom_material_missing_file_preserves_builtin_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing-custom-materials.json"
            with patch.dict(os.environ, {"JC_CUSTOM_MATERIALS_PATH": str(missing)}, clear=False):
                first = json.dumps(material_cards(), sort_keys=True, ensure_ascii=False)
                second = json.dumps(material_cards(), sort_keys=True, ensure_ascii=False)
            self.assertEqual(first, second)
            self.assertIn("Q460D", material_cards())

    def test_custom_material_is_strictly_validated_and_flagged(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "custom-materials.json"
            payload = {
                "materials": [
                    custom_card(),
                    custom_card("Q355B"),
                    {**custom_card("W3C-BAD"), "densityKgPerM3": 0},
                ]
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            with patch.dict(os.environ, {"JC_CUSTOM_MATERIALS_PATH": str(path)}, clear=False):
                cards = material_cards()
            self.assertIn("W3C-X1", cards)
            self.assertTrue(cards["W3C-X1"]["isCustomAiRetrieved"])
            self.assertTrue(cards["W3C-X1"]["custom_material_source"])
            self.assertTrue(cards["W3C-X1"]["native_sw_material_review_required"])
            self.assertNotIn("W3C-BAD", cards)
            self.assertEqual(cards["Q355B"]["family"], "Steel")

    def test_custom_material_uses_real_physics_and_direct_ansys_gate(self):
        with (ROOT / "ThesisExperiments/Ch5_CrossSectionDesign/clean_pigp_v3_dataset.csv").open(
            encoding="utf-8-sig"
        ) as handle:
            row = next(csv.DictReader(handle))
        for key, value in list(row.items()):
            try:
                row[key] = float(value)
            except (TypeError, ValueError):
                pass
        row["material"] = "W3C-X1"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "custom-materials.json"
            path.write_text(json.dumps({"materials": [custom_card()]}, ensure_ascii=False), encoding="utf-8")
            with patch.dict(os.environ, {"JC_CUSTOM_MATERIALS_PATH": str(path)}, clear=False):
                prior, _ = clean_pigp_v3._base_prior(row)
                self.assertNotEqual(prior["mass_kg"], float(row["mass_kg"]))
                self.assertNotEqual(prior["lc2_peak_stress_mpa"], float(row["lc2_peak_stress_mpa"]))

                class DummyModel:
                    features = list(range(42))

                    @staticmethod
                    def gate(_row):
                        return {
                            "status": protocol.IN_DOMAIN_HIGH_CONFIDENCE,
                            "max_ard_distance": 0.1,
                            "max_kernel_correlation": 0.9,
                            "relative_prediction_uncertainty": 0.1,
                            "prediction": {"responses": {"mass_kg": {"mean": 6000.0}}},
                        }

                design = {
                    "bridge": {"wind_q_pa": 125.0, "rated_load_kn": 20.0},
                    "chord_mm": [70.0, 70.0, 5.0],
                    "web_mm": 5.0,
                    "col70_mm": 5.0,
                    "material": "W3C-X1",
                    "material_profile": {"truss": "W3C-X1", "plate": "Q355B", "guard": "Q355B", "p16_mm": 4.0},
                    "fixed_span": {},
                }
                with patch.object(protocol, "clean_model", return_value=DummyModel()):
                    routed = protocol.clean_route(design)
                self.assertEqual(routed["status"], protocol.OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY)
                self.assertTrue(routed["direct_ansys_required"])

    def test_topology_and_relaxation_actions_are_guarded(self):
        topology_answer = {
            "action": "PROPOSE_TOPOLOGY",
            "topology": "K_BRACE",
            "arm_angle_deg": 37.5,
            "basis": "在受控拓扑和连续倾角范围内提出概念方案",
        }
        topology = decision_v4.interpret(topology_answer, {"permitted_actions": ["PROPOSE_TOPOLOGY"]})
        self.assertEqual(topology["action"], "PROPOSE_TOPOLOGY")
        guarded = protocol.validate_topology_proposal(topology)
        self.assertTrue(guarded["ok"])
        self.assertEqual(guarded["concept_scope"], "APDL_CONCEPT")
        self.assertFalse(guarded["cad_verified_domain"])

        relax_answer = {
            "action": "RELAX_CONSTRAINT",
            "field": "min_clearance_mm",
            "current_value": 150.0,
            "proposed_value": 140.0,
            "reason": "仅提出待用户确认的约束变更",
            "requires_user_confirmation": True,
            "basis": "需要用户明确确认后才能继续",
        }
        relaxation = decision_v4.interpret(relax_answer, {"permitted_actions": ["RELAX_CONSTRAINT"]})
        self.assertEqual(relaxation["controller_status"], protocol.CLARIFICATION_REQUIRED)
        checked = protocol.validate_constraint_relaxation(relaxation)
        self.assertTrue(checked["ok"])
        self.assertFalse(checked["solver_started"])
        self.assertFalse(checked["hard_locks_modified"])
        self.assertFalse(protocol.validate_constraint_relaxation({**relax_answer, "requires_user_confirmation": False})["ok"])


if __name__ == "__main__":
    unittest.main()
