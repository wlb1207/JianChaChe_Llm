"""Freeze-to-macro regression. No MAPDL, CAD, network or study submission."""
from argparse import Namespace
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_parametric_apdl as apdl
from design_contract import design_bytes, normalize_design
from design_space_contract import mapping_review
import wave4b_layout as desktop
from wave2e_geometry import BASE_ANGLE, TOPOLOGIES, layout_fields
from wave3a_cases import design


def frozen(mode=False, angle=BASE_ANGLE, family="standard"):
    return dict(design(n1=4, n2=6), schema=2, custom_angle_mode=mode,
                arm_angle_deg=angle, brace_topology=family)


class FrozenDesktopLayoutTests(unittest.TestCase):
    def test_mother_keeps_original_normalization_and_macro(self):
        old = dict(design(n1=4, n2=6), schema=2)
        new = frozen()
        self.assertEqual(BASE_ANGLE, 31.890791801845708)
        self.assertEqual(design_bytes(old), design_bytes(new))
        original = desktop.preview(normalize_design(old), None, True)
        locked = desktop.preview(normalize_design(new), None, True)
        self.assertEqual(original, locked)
        self.assertEqual(locked["arm_angle_deg"], BASE_ANGLE)
        self.assertFalse(locked["concept_only"])
        self.assertIsNone(layout_fields(normalize_design(new)))

    def test_custom_32_is_not_locked_or_native(self):
        custom = normalize_design(frozen(True, 32.0))
        mapping = mapping_review(custom)
        self.assertFalse(mapping["cad_verified_domain"])
        self.assertTrue(mapping["native_blockers"])
        self.assertTrue(mapping["apdl_concept_passed"])
        generated = desktop.preview(custom, layout_fields(custom), False)
        self.assertTrue(generated["concept_only"])
        self.assertEqual(generated["arm_angle_deg"], 32.)
        self.assertNotEqual(generated["macro_sha256"],
                            desktop.preview(normalize_design(frozen()), None, False)["macro_sha256"])

    def test_real_frames_differ_for_all_four_brace_families(self):
        hashes = set()
        for family in TOPOLOGIES:
            with self.subTest(family=family):
                request = normalize_design(frozen(True, 37.125, family))
                layout = layout_fields(request)
                self.assertEqual((layout["n2_left"], layout["n2_right"]), (6, 6))
                self.assertFalse(mapping_review(request)["cad_verified_domain"])
                report = desktop.preview(request, layout, False)
                self.assertEqual(report["brace_topology"], family)
                self.assertEqual(report["arm_angle_deg"], 37.125)
                self.assertTrue(report["concept_only"] and report["nodes"] and report["lines"])
                self.assertFalse(report["engineering_release"] or report["whole_vehicle_verified"])
                hashes.add(report["macro_sha256"])
        self.assertEqual(len(hashes), 4)

    def test_reject_uncontrolled_or_ambiguous_geometry(self):
        for invalid in (frozen(False, 32), frozen(True, 29.999), frozen(True, 45.001),
                        frozen(True, float("nan")), frozen(True, True), frozen(1, 33),
                        frozen(True, 34, "K"), dict(frozen(), n2_right=4),
                        dict(frozen(), arm_delta_left_mm=10), dict(frozen(), half_bay_right=1)):
            with self.subTest(arm=invalid["arm_angle_deg"]), self.assertRaises(ValueError):
                normalize_design(invalid)
        for angle in (30., 45.):
            self.assertEqual(normalize_design(frozen(True, angle))["arm_angle_deg"], angle)

    def test_clean_gate_routes_the_same_frozen_request_without_solving(self):
        for n1, n2, kn, status in ((4, 6, 20., "IN_DOMAIN_HIGH_CONFIDENCE"),
                                   (5, 7, 20., "BORDERLINE_ACTIVE_VERIFY_REQUIRED"),
                                   (4, 6, 15., "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY")):
            with self.subTest(pair=(n1, n2), load=kn):
                request = dict(frozen(), n1=n1, n2=n2)
                request["bridge"] = dict(request["bridge"], rated_load_kn=kn)
                raw = json.dumps(request)
                result = desktop.desktop_gate(request)
                self.assertEqual(result["status"], status)
                self.assertEqual(result["clean_training_sample_count"], 42)
                self.assertTrue(result["final_ansys_required"] and result["clean_only"]
                                and result["quarantine_excluded"])
                self.assertEqual(result["allow_surrogate_sort"], status == "IN_DOMAIN_HIGH_CONFIDENCE")
                self.assertEqual(result["direct_ansys_required"], not result["allow_surrogate_sort"])
                self.assertEqual(json.dumps(request), raw)

    def test_prior_replay_rejects_stale_bytes_and_never_seeds_a_lock(self):
        import wave3a_evidence
        from solver_execution_lock import solver_execution_lock
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proof = root / "sealed.txt"
            proof.write_bytes(b"verified\r\n")
            old = proof.stat().st_mtime_ns
            wave3a_evidence._artifact(proof, "verified\n", publish=False)
            with self.assertRaises(ValueError):
                wave3a_evidence._artifact(proof, "wrong\n", publish=False)
            self.assertEqual((proof.read_bytes(), proof.stat().st_mtime_ns), (b"verified\r\n", old))
            missing = root / "unavailable"
            with self.assertRaises(FileNotFoundError), solver_execution_lock(missing, read_only=True):
                self.fail("Read-only verifier must not initialize an absent lock")
            self.assertFalse(missing.exists())
            lock = root / ".shared_mapdl_execution.lock"
            with solver_execution_lock(root):
                self.assertTrue(lock.exists())
            saved = (lock.read_bytes(), lock.stat().st_mtime_ns)
            with solver_execution_lock(root, read_only=True):
                with patch("solver_execution_lock.time.monotonic", side_effect=[0, 1801]), self.assertRaises(TimeoutError):
                    with solver_execution_lock(root, read_only=True):
                        self.fail("Read-only verification must remain exclusive")
            self.assertEqual((lock.read_bytes(), lock.stat().st_mtime_ns), saved)

    def test_4a_material_replay_uses_original_bytes_without_temp_files(self):
        import os
        import wave4a_ablation_runner as runner
        source = runner.LAB / "fixtures/wave4a/custom-materials.json"
        before = (source.read_bytes(), source.stat().st_mtime_ns)
        with patch.dict(os.environ, {"JC_CUSTOM_MATERIALS_PATH": "sentinel"}):
            with patch("tempfile.TemporaryDirectory", side_effect=AssertionError("read-only replay")):
                with runner._custom_material_card() as (card, path):
                    self.assertEqual(path, source)
                    self.assertEqual(os.environ["JC_CUSTOM_MATERIALS_PATH"], str(source))
                    self.assertEqual(json.loads(before[0]), {"materials": [card]})
                    self.assertEqual(card["code"], "W4A-CUSTOM-Q500D")
            self.assertEqual(os.environ["JC_CUSTOM_MATERIALS_PATH"], "sentinel")
            with patch.object(Path, "read_bytes", return_value=b"{}"):
                with self.assertRaises(ValueError), runner._custom_material_card():
                    self.fail("Invalid fixture accepted")
        self.assertEqual(before, (source.read_bytes(), source.stat().st_mtime_ns))

    def test_cli_requires_sha_exact_angle_mode_and_brace(self):
        with tempfile.TemporaryDirectory() as working:
            path = Path(working) / "frozen.json"
            raw = json.dumps(frozen(True, 39.25, "FRXFR")).encode()
            path.write_bytes(raw)
            arguments = dict(spec=path, tag="wave4b_offline", request_sha256=hashlib.sha256(raw).hexdigest(),
                             arm_angle_deg=39.25, brace_topology="FRXFR", custom_angle=True)
            for change in (dict(request_sha256="0" * 64), dict(arm_angle_deg=39.25001),
                           dict(custom_angle=False), dict(brace_topology="standard"), dict(tag="../different")):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    desktop.read_request(Namespace(**(arguments | change)))
            with (patch.object(apdl, "run_parametric_apdl", side_effect=AssertionError("solver forbidden")),
                  patch("dynamic_case_registry.register_case", side_effect=AssertionError("no registration")),
                  redirect_stdout(io.StringIO()) as capture):
                desktop.run_desktop(["--spec", str(path), "--tag", "wave4b_offline", "--request-sha256",
                                     arguments["request_sha256"], "--arm-angle-deg", "39.25", "--brace-topology",
                                     "FRXFR", "--custom-angle"])
            report = json.loads(capture.getvalue())
            self.assertEqual((report["arm_angle_deg"], report["brace_topology"]), (39.25, "FRXFR"))
            self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertEqual(path.read_bytes(), raw)
