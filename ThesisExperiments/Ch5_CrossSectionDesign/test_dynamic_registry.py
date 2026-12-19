"""Only local fixtures and dry runs. No MAPDL, CAD process or archive writes."""
from dataclasses import asdict
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import dynamic_case_registry as registry
from test_p16_roof_support import fixture


class DynamicRegistration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=registry.ap.DEFAULT_RUNS)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.design = dict(n1=6, n2=5, rated_load_kn=20., wind_q_pa=150., chord=[80., 100., 6.],
                           web=5., material="Q355B", inner_delta_mm=25., arm_delta_mm=20.)
        self.real_runner = registry.ap.run_parametric_apdl
        self.runner = patch.object(registry.ap, "run_parametric_apdl", side_effect=AssertionError("offline"))
        self.solve = self.runner.start()
        self.addCleanup(self.runner.stop)

    def dry(self, name="sample", **changes):
        return registry.register_case({**self.design, **changes}, "dry", name, runs_root=self.root)

    def test_dynamic_shapes_and_run_root(self):
        with patch.dict(os.environ, {"JC_APDL_RUNS_ROOT": str(self.root)}):
            for n1, n2 in ((6, 5), (4, 7)):
                design = dict(self.design, n1=n1, n2=n2, end_load_mode="plate", wind_cx=1.7)
                folder = registry.register_case(design, "dry", f"n{n1}_{n2}", dry_run=True)
                reg = registry.verify_registration(folder)
                self.assertEqual(folder.parent.parent, self.root)
                self.assertEqual(reg["convention_version"], registry.ap.CONVENTION_VERSION)
                self.assertEqual(reg["step_map"], registry.ap.step_map(True))
                self.assertEqual((reg["solves"], reg["status"], reg["archive_receipt"]), (0, "DRY_RUN", None))
                self.assertFalse(reg["registered_only_8_cars"] or reg["engineering_release"])
                self.assertEqual(reg["macro_sha256"], registry.sha256(folder/"case.mac"))
                self.assertEqual(reg["design_sha256"], registry.sha256(folder/"design.json"))
                self.assertNotIn("Codex", (folder/"registration.json").read_text())
                self.assertNotIn("Codex", Path(registry.__file__).read_text(encoding="utf-8"))
                params = registry._params(registry._read(folder/"design.json"), registry._read(folder/"analysis.json"), folder)
                self.assertEqual((params.n1, params.n2, params.arm_delta_mm, params.inner_delta_mm,
                                  params.wind_q_pa, params.wind_cx, params.upper_h), (n1, n2, 20., 25., 150., 1.7, 100.))
        self.solve.assert_not_called()

    def test_changed_macro_field_even_with_new_sidecar(self):
        folder = self.dry()
        manifest = folder/"registration.json"
        reg = registry._read(manifest)
        reg["macro_sha256"] = "0"*64
        registry._store(manifest, reg)
        with self.assertRaisesRegex(ValueError, "Registration SHA"):
            registry.verify_registration(folder)
        (folder/"registration.sha256").write_text(registry.sha256(manifest))
        with self.assertRaisesRegex(ValueError, "output SHA"):
            registry.verify_registration(folder)

    def test_modified_files_and_external_pin(self):
        folder = self.dry(full_envelope=False)
        self.assertEqual(len(registry.verify_registration(folder)["step_map"]), 8)
        with self.assertRaises(ValueError):
            registry.verify_registration(folder, "0"*64)
        for name in ("design.json", "case.mac", "summary.json", "analysis.json"):
            path = folder/name
            original = path.read_bytes()
            path.write_bytes(original+b" ")
            with self.assertRaises(ValueError):
                registry.verify_registration(folder)
            path.write_bytes(original)
        (folder/"archive_receipt.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            registry.verify_registration(folder)

    def test_freeze_tsv_not_a_live_reference(self):
        source = self.root/"fixture.tsv"
        source.write_text(fixture(), encoding="utf-16")
        folder = registry.register_case(dict(n1=4, n2=5, live_total_n=20000), "dry", "bearing",
                 runs_root=self.root, p16_mode="bearing", p16_extremes_tsv=source)
        source_hash = registry.sha256(source)
        source.write_text("fixture changed")
        self.assertEqual(registry.verify_registration(folder)["cad_extremes_sha256"], source_hash)
        (folder/registry.TSV).write_bytes(b"")
        with self.assertRaises(ValueError):
            registry.verify_registration(folder)

    def test_asymmetric_bridge_and_detached_obstacle(self):
        import numpy as np
        from fea_post_audit import ORIGIN, bridge_contours, _clearance_envelope
        from test_profile_lab import case
        inputs = case(6)
        inputs["outline"]["obstacles"] = [[9000, 50, 9200, 200]]
        folder = registry.register_case(dict(n1=4, n2=6, bridge=inputs["bridge"], outline=inputs["outline"]),
                                        "custom", "n46", runs_root=self.root)
        design = registry._read(folder/"design.json")
        bridge = dict(design["bridge"], outline=design["outline"])
        loops = bridge_contours(bridge, 483.)
        self.assertEqual(len(loops), 2)
        self.assertEqual(loops[0][0], loops[0][-1])
        self.assertEqual(min(x for x, _ in loops[0]), ORIGIN[0]-7800)
        self.assertEqual(max(x for x, _ in loops[0]), ORIGIN[0]+8250)
        xyz = np.array([[ORIGIN[0]+8970, 2600., 0.]])
        result = _clearance_envelope(loops, [7], xyz, [20.], {"LC8": np.zeros_like(xyz)})
        self.assertEqual(result["minimum"]["contour"], 1)
        self.assertEqual(result["minimum"]["clearance_mm"], 10.)

    def test_macro_mismatch_stops_before_process_or_archive(self):
        # Call the generator with a deliberately stale pre-registration. Never launch MAPDL.
        from build_parametric_apdl import ApdlDesignParams
        with patch.object(registry.ap.subprocess, "run") as start, patch.object(registry.ap, "archive_completed_results") as archive:
            with self.assertRaisesRegex(ValueError, "changed after registration"):
                self.real_runner(ApdlDesignParams(n1=6, n2=5), self.root/"guard", expected_macro_sha256="0"*64)
            start.assert_not_called()
            archive.assert_not_called()

    def test_mismatched_fixed_span_cannot_be_registered(self):
        with self.assertRaisesRegex(ValueError, "fixed rail gauge"):
            self.dry(inner_delta_mm=0, bridge=dict(rail_mode="fixed", rail_gauge_mm=4200))

    def test_no_overwrite_or_escape(self):
        folder = self.dry()
        with self.assertRaises(FileExistsError):
            self.dry()
        for name in ("..", r"..\other", "x/y", "NUL", "x:fake"):
            with self.assertRaises(ValueError):
                self.dry(name)
        self.assertEqual(registry.verify_registration(folder)["status"], "DRY_RUN")

    def test_reject_ambiguous_load_and_nonstatic_run(self):
        for change in (dict(bridge=dict(wind_q_pa=125)), dict(live_total_n=15000), dict(do_modal=1),
                       dict(chord=[10, 20, 5]), dict(wind_cx=float("nan")), dict(wind_distribution_mode="node_equal")):
            with self.assertRaises(ValueError):
                self.dry(**change)
        self.solve.assert_not_called()

    def test_checked_in_run_matches_lock_and_archive(self):
        docs = Path(__file__).resolve().parents[2]/"docs"
        lock = registry._read(docs/"physics_convention_lock.json")
        wave = lock["wave1_1d"]
        example = registry._read(docs/wave["evidence"])
        reg = example["registration"]
        self.assertEqual(example["registration_sha256"], wave["registration_sha256"])
        self.assertEqual("0A-1D", reg["convention_version"])  # sealed historical record
        self.assertEqual(lock["convention_version"], registry.ap.CONVENTION_VERSION)
        self.assertEqual(reg["design_sha256"], example["original_design_sha256"])
        self.assertEqual(reg["cad_extremes_sha256"], example["original_cad_extremes_sha256"])
        self.assertFalse(any(example["design_hash_occurrences"].values()))
        self.assertEqual((reg["solves"], reg["ansys_errors"], reg["ansys_warnings"]), (1, 0, 0))
        self.assertFalse(reg["engineering_release"] or reg["registered_only_8_cars"])
        self.assertEqual(reg["step_map"], {k: v["index"] for k, v in example["fea_post_audit"]["steps"].items()})
        self.assertTrue(example["archived_rst_rechecked"] and example["fea_post_audit"]["ok"])
        self.assertEqual(wave["global_down_mm"], example["combined_response"]["global_down_mm"]["value"])
        self.assertAlmostEqual(wave["clearance_mm"], example["fea_post_audit"]["clearance"]["minimum"]["clearance_mm"], places=4)
        self.assertEqual(reg["archive_receipt"]["case_archived"], len(example["archive_files"]))
        for item in example["archive_files"]:
            self.assertEqual(reg["files_sha256"][Path(item["source"]).name], item["sha256"])

    def test_simulated_receipt_and_audit_binding(self):
        # Replay a checked-in offline fixture to exercise evidence packaging only.
        doc = Path(__file__).resolve().parents[2]/"docs/wave1_1c_loads_audit.json"
        # Keep the same c2 fixture and supply its independently reconstructed
        # 3D paths and original bridge, required by the current registration.
        original = registry._read(doc)
        example = original["cases"][1]
        replay = registry._read(doc.with_name("wave2_2d_complex_profiles.json"))["historical_1c"]["c2"]
        example["fea_post_audit"]["clearance_3d"] = replay["fea_post_audit"]["clearance_3d"]
        receipt = dict(case_registered=0, case_archived=0, case_pending=0, case_unconfirmed=0)
        def fake(params, folder, jobname, np_cores, bridge, expected_macro_sha256):
            self.assertEqual((jobname, np_cores), ("case", 2))
            meta = registry.ap.generate_apdl_macro(params, folder/"case.mac")
            self.assertEqual(meta["mac_sha256"], expected_macro_sha256)
            for name in registry.OUTPUTS:
                (folder/name).write_bytes(b"mock")
            result = dict(ok=True, returncode=0, ansys_errors=0, ansys_warnings=0, meta=meta,
                          params=asdict(params), p16_support_verified=False, p16_weld_verified=False,
                          fea_post_audit=example["fea_post_audit"], p16=example["p16"],
                          audit=registry.ap.evaluate_apdl_metrics(example["metrics"], params))
            result["p16"]["roof_csv"]["sha256"] = registry.sha256(folder/"roof.csv")
            registry._store(folder/"apdl_audit.json", result)
            registry._store(folder/"archive_receipt.json", receipt)
            return dict(result, archive_receipt=receipt)

        self.solve.side_effect = fake
        bridge = original["cad"]["bridge_geometry_source"]
        folder = registry.register_case(dict(n1=4, n2=5, bridge=bridge), "mock", "offline", dry_run=False,
                                        runs_root=self.root, end_load_mode="plate", task_limit_mm=48.)
        self.solve.assert_called_once()
        self.assertEqual(registry.verify_registration(folder)["archive_receipt"], receipt)
        self.assertEqual(registry._read(folder/"summary.json")["level_c"]["reason_codes"],
                         ["LOADED_CLEARANCE_DEFICIT"])
        for name in ("case.out", "apdl_audit.json", "case.rst", "wind_faces.csv", "roof.csv", "archive_receipt.json"):
            path = folder/name
            data = path.read_bytes()
            path.write_bytes(data+b" ")
            with self.assertRaises(ValueError):
                registry.verify_registration(folder)
            path.write_bytes(data)


if __name__ == "__main__":
    unittest.main()
