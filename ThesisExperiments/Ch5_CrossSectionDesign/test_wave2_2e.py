"""Wave 2E offline contract tests. No CAD, solver, or network is started."""

import unittest
from pathlib import Path

from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
from sw_interactive_readback import canonical_ir, compare_ir, validate_interactive_edit
from wave2e_cases import design_cases
from wave2e_solver import SOURCE_TSV
from wave2e_geometry import (
    ANGLE_RANGE_DEG,
    TOPOLOGIES,
    boundary_audit,
    brace_layout,
    canonical_design,
    controlled_clearance_screen,
    mapping_layers,
    stair_linkage,
    topology_audit,
    validate_asymmetric_layout,
)


class Wave2EGeometryTests(unittest.TestCase):
    def test_all_controlled_topologies_are_connected_and_angle_safe(self):
        for topology in TOPOLOGIES:
            with self.subTest(topology=topology):
                audit = topology_audit(topology, 6)
                self.assertTrue(audit["connected"])
                self.assertTrue(audit["brace_angle_ok"])
                self.assertGreaterEqual(audit["min_brace_angle_deg"], 30.0)

    def test_asymmetric_and_half_bays_are_independent(self):
        row = validate_asymmetric_layout(4, 5, 6, -40.0, 50.0, 1, 0, 36.0, "FRXFR")
        self.assertNotEqual(row["n2_left"], row["n2_right"])
        self.assertEqual(row["half_bay_left"], 1)
        self.assertEqual(row["brace_topology"], "FRXFR")

    def test_stair_linkage_is_inside_criterion_at_range_edges(self):
        for angle in ANGLE_RANGE_DEG:
            row = stair_linkage(angle)
            self.assertTrue(row["criterion_ok"])
            self.assertTrue(550.0 <= row["g_plus_2r_mm"] <= 700.0)
            self.assertTrue(row["horizontal_tread"])

    def test_boundary_layers_keep_n1_2_and_n1_8_distinct(self):
        rows = {row["n1"]: row for row in boundary_audit()}
        self.assertTrue(rows[2]["search_domain"])
        self.assertTrue(rows[2]["apdl_supported_domain"])
        self.assertFalse(rows[2]["cad_verified_domain"])
        self.assertTrue(rows[8]["search_domain"])
        self.assertFalse(rows[8]["apdl_supported_domain"])
        self.assertFalse(rows[8]["cad_verified_domain"])

    def test_cad_domain_is_not_promoted_for_new_2e_layout(self):
        design = canonical_design()
        mapping = mapping_layers(design)
        self.assertTrue(mapping["apdl_supported_domain"])
        self.assertFalse(mapping["cad_verified_domain"])
        self.assertEqual(mapping["mapping_status"], "MAPPING_REVIEW_REQUIRED")

    def test_screen_is_explicitly_not_3d_rst(self):
        self.assertFalse(controlled_clearance_screen(canonical_design())["three_d_rst_bound"])


class Wave2ESolidWorksReadbackTests(unittest.TestCase):
    def test_positive_ir_diff_is_structured(self):
        design = canonical_design()
        before = canonical_ir(source_kind="saved_readback", design=design,
                              dimensions={"main_chord_h_mm": 70.0}, mass_kg=100.0)
        after = canonical_ir(source_kind="saved_readback", design=design,
                             dimensions={"main_chord_h_mm": 70.0}, mass_kg=100.5)
        diff = compare_ir(before, after)
        self.assertTrue(diff["changed"])
        self.assertIn("mass_kg", diff["changes"])

    def test_unlinked_large_chord_is_rejected(self):
        design = canonical_design()
        ir = canonical_ir(source_kind="saved_readback", design=design,
                          dimensions={"main_chord_h_mm": 110.0})
        result = validate_interactive_edit(before_design=design, after_ir=ir,
                                           linked_components=["P13", "P17", "P18", "portal7"])
        self.assertEqual(result["status"], "MAPPING_REVIEW_REQUIRED")
        self.assertFalse(result["silent_mapping"])
        self.assertEqual(result["mapping_layer"], "C")

    def test_removed_main_component_is_rejected(self):
        design = canonical_design()
        ir = canonical_ir(source_kind="saved_readback", design=design)
        result = validate_interactive_edit(before_design=design, after_ir=ir,
                                           removed_components=["main_chord"],
                                           linked_components=["P13", "P17", "P18", "portal7"])
        self.assertEqual(result["status"], "MAPPING_REVIEW_REQUIRED")
        self.assertEqual(result["diagnostics"][0]["component"], "main_chord")

    def test_missing_links_are_listed(self):
        design = canonical_design()
        ir = canonical_ir(source_kind="saved_readback", design=design)
        result = validate_interactive_edit(before_design=design, after_ir=ir,
                                           linked_components=["P13"])
        self.assertEqual(result["status"], "MAPPING_REVIEW_REQUIRED")
        self.assertIn("P17", result["diagnostics"][-1]["missing"])


class Wave2EApdlBindingTests(unittest.TestCase):
    def test_asymmetric_measured_p16_datum_survives_side_splice(self):
        design = design_cases()["asymmetric_half_x"]
        self.assertTrue(Path(SOURCE_TSV).is_file())
        params = ApdlDesignParams(
            n1=design["n1"], n2=design["n2_left"],
            upper_b=70.0, upper_h=70.0, upper_t=5.0,
            lower_b=70.0, lower_h=70.0, lower_t=5.0,
            web_t=5.0, col70_t=5.0, live_total_n=20000.0,
            wind_q_pa=125.0, wind_cx=1.30, p16_mode="bearing",
            p16_mesh_mm=40.0, p16_extremes_tsv=str(SOURCE_TSV),
            end_load_mode="plate", eccentric_ratio=1.0, full_envelope=True,
            measured_web_override=True, keypoint_decimals=9,
        )
        macro, meta = render_apdl_macro(params, layout_2e=design)
        self.assertTrue(macro.isascii())
        self.assertEqual(len(meta["step_map"]), 11)
        self.assertGreaterEqual(meta["frame_2e"]["web_audit"]["min_deg"], 30.0)
        self.assertEqual(meta["p16_roof"]["tsv_sha256"],
                         "de188510d4ede0176e9fccfcbf9f08183f8b14fe2913917f4f3bffb4a5d11d58")


if __name__ == "__main__":
    unittest.main()

