"""Offline P16 tests. Synthetic body-0 extrema, no CAD session or solver."""
import csv
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_parametric_apdl as apdl
from design_contract import p16_evidence
from p16_roof_support import (AREA_MM2, audit_p16_roof_csv, emit_p16_bearing_apdl,
                              insert_p16_support_tubes, read_p16_from_extremes)


def fixture():
    rows = []

    def point(name, x, y, z):
        rows.append(f"EXTREME\t{name}\t0\t{x}\t{y}\t{z}")

    def box(name, x, y, z, w, h, d):
        for s in (-.5, .5):
            point(name, x+s*w, y+s*h, z+s*d)

    box("桁架1-1/35-花纹板-1", 675, 0, 0, 1270, 4, 7940)
    for side, sign, lo, cross in (("桁架3-1/", 1, 25, 635), ("桁架3右-1/", -1, 10, 655)):
        def swz(u):
            return sign*(9333.58-u)

        for i in range(4):
            box(side+f"2-方管50×50×5-3370-{i}", 1350*(i%2), 6200, swz(950*(i//2)), 50, 3370, 50)
            box(side+f"12-方管50×50×5-300-{i}", 1175, 6900+337*i, swz(950), 300, 50, 50)
        box(side+"13-方管50×50×5-1354-1", 1000, 7250, swz(950), 50, 1354, 50)
        for k, z in enumerate((650, 950, 1300)):
            box(side+f"17-方管50×50×5-900-{k}", z, 6563.82, swz(475), 50, 50, 900)
        box(side+"20-方管50×50×5-600-1", 325, 6563.82, swz(cross), 600, 50, 50)
        name = side+"16-花纹板4×910×1265-1"
        point(name, lo, 6588.82, swz(925))
        point(name, lo+1265, 6592.82, swz(925))
        point(name, lo+650, 6588.82, swz(15))
        rows.append(f"EXTREME\t{name}\t1\t0\t0\t0")
    return "\n".join(rows)


def pairs(roof):
    rows = []
    for side, code in enumerate(("L", "R"), 1):
        r = roof["plates"][code]
        x, y, sign = r["x_outer_mm"], r["beam_y_mm"], r["sign"]
        for line in range(1, 5):
            for n in range(3):
                if line == 4:
                    u, U = 660, r["short_mm"]
                    z = Z = 100 + 50*n
                else:
                    u = U = 700 + 50*n
                    Z = r["long_mm"][line-1]
                    z = min(Z, 1275)
                i = len(rows) + 1
                rows.append([side, line, i, 100+i, x+u*sign, y+27, z, x+U*sign, y, Z])
    return rows


class RoofChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=apdl.DEFAULT_RUNS)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.tsv = self.root/"adaptive_body_extremes.tsv"
        self.tsv.write_text(fixture(), encoding="utf-16")
        self.params = apdl.ApdlDesignParams(p16_extremes_tsv=self.tsv, p16_mode="bearing",
                                            live_total_n=20000, p16_mesh_mm=40)
        self.csv = self.root/"roof.csv"

    def save(self, rows):
        with self.csv.open("w", encoding="ascii", newline="") as f:
            csv.writer(f).writerows(rows)

    def test_body_zero_datums_and_rejections(self):
        _, towers = read_p16_from_extremes(self.tsv)
        self.assertEqual(towers["L"]["z_limits_mm"], [25, 1290])
        self.assertEqual(towers["R"]["notch_z_mm"], 660)
        self.assertEqual(towers["R"]["p20_u_mm"], 655)
        self.assertEqual(towers["L"]["vertical_gaps_mm"], [0]*4)
        self.assertFalse(towers["L"]["profile_vertices_complete"])
        for old, new in [("13-方管", "99-方管"), ("17-方管", "99-方管"),
                         ("\t675\t6588.82", "\t676\t6588.82"), ("\t25.0\t", "\tNaN\t")]:
            with self.subTest(old=old):
                self.assertIn(old, fixture())
                self.tsv.write_text(fixture().replace(old, new), encoding="utf-16")
                with self.assertRaises(ValueError):
                    read_p16_from_extremes(self.tsv)

        shifted = [line.replace("6538.82", "6539.82").replace("6588.82", "6589.82")
                   if "/17-方管" in line else line for line in fixture().splitlines()]
        self.tsv.write_text("\n".join(shifted), encoding="utf-16")
        with self.assertRaisesRegex(ValueError, "vertical gap"):
            read_p16_from_extremes(self.tsv)

    def test_graph_and_post(self):
        parts, towers = read_p16_from_extremes(self.tsv)
        k, e, *_ = apdl.build_spliced_wireframe(4, 5)
        a, b, roof = insert_p16_support_tubes(parts, towers, k, e)
        self.assertEqual((len(a)-len(k), len(b)-len(e)), (16, 26))
        self.assertEqual(len(b), len({frozenset((i, j)) for i, j, _, _ in b}))
        self.assertEqual(len(roof["line_ids"]), 34)  # measured 4x5 fixture only
        for p in roof["plates"].values():
            self.assertEqual((p["axis_length_mm"], p["clear_length_mm"]), (3500, 3300))
            self.assertEqual(len(p["axis_edges"]), 5)
            self.assertEqual(sum(p["post"] in edge[:2] for edge in b), 3)
        for bad in [e+[e[0]], e+[(1, 1, 14, 0)], e+[(710, 799, 14, 0)]]:
            with self.assertRaises(ValueError):
                insert_p16_support_tubes(parts, towers, k, bad)

    def test_modes_mesh_selection_and_localization(self):
        for mode in ("perimeter_control", "frame_control", "bearing", "translation_control"):
            self.params.p16_mode = mode
            self.params.p16_mesh_mm = 37.5
            commands, meta = apdl.render_apdl_macro(self.params)
            self.assertIn("LESIZE,ALL,37.5000", commands)
            self.assertFalse(meta["p16_support_verified"])
            roof = meta["p16_roof"]
            self.assertEqual(roof["tsv_sha256"], sha256(self.tsv.read_bytes()).hexdigest())
            self.assertFalse(roof["wall_independently_measured"] or roof["weld_verified"])
            self.assertEqual(roof["added_tubes"], 0 if mode == "perimeter_control" else 8)
            if mode in ("bearing", "translation_control"):
                block = "\n".join(emit_p16_bearing_apdl(roof))
                self.assertLess(block.index("Y16_BM-0.03,Y16_BM+0.03"), block.index("N_BM_CAND"))
                self.assertIn("CERIG,BEST_NODE,NSH", block)
                self.assertNotIn("CERIG,NBM,NSH", block)
                self.assertEqual(block.count("CERIG,"), 4 if mode == "bearing" else 1)
                self.assertEqual("CERIG,BEST_NODE,NSH,UXYZ" in block, mode == "translation_control")
        for bad in [dict(p16_mode="bearing"), dict(eccentric_ratio=.8), dict(end_load_mode="tower"),
                    dict(p16_mesh_mm=float("nan")), dict(p16_mode="bad"),
                    dict(eccentric_ratio=1., live_end_n=200)]:
            with self.assertRaises(ValueError):
                apdl.ApdlDesignParams(**bad).resolved()

    def test_mesh_audit_and_corruption(self):
        _, meta = apdl.render_apdl_macro(self.params)
        roof = meta["p16_roof"]
        rows = pairs(roof)
        self.save(rows)
        check = audit_p16_roof_csv(self.csv, roof)
        self.assertEqual(check["nodes"], 24)
        self.assertEqual(check["max_transverse_mm"], 25)
        for column, offset in ((6, 26), (9, .04), (7, 76), (8, 1), (3, .5), (4, float("nan"))):
            bad = pairs(roof)
            bad[0][column] += offset
            self.save(bad)
            with self.assertRaises(ValueError):
                audit_p16_roof_csv(self.csv, roof)
        for bad in (rows[1:], rows+[rows[0]], [[1]*9], []):
            self.save(bad)
            with self.assertRaises(ValueError):
                audit_p16_roof_csv(self.csv, roof)

    def test_load_partition_area_and_winding(self):
        for mode in ("plate", "feet", "nodes"):
            for ratio, factor in ((.75, 1.), (1., 2.)):
                self.params.end_load_mode = mode
                self.params.eccentric_ratio = ratio
                cmd, meta = apdl.render_apdl_macro(self.params)
                cmd.encode("ascii")
                block = cmd.split("! === LC2")[1].split("SOLVE")[0]
                self.assertIn("1.0*P_MID_UNIF", block)
                self.assertEqual(meta["end_load"]["lc2_end_n"] + 10000, ratio*20000)
                self.assertNotIn("EL_P16_R", block)
                self.assertIn("A,KBASE+11,KBASE+21,KBASE+22,KBASE+12", cmd)
                self.assertIn("Z16_A = 1350.0-Z16_A", cmd)
                if mode == "plate":
                    self.assertEqual(AREA_MM2, 731900)
                    self.assertIn(f"SFE,ALL,2,PRES,,{factor}*LIVE_END_N/731900.0", block)
                    self.assertNotIn(",FY,", block)
                    self.assertAlmostEqual(meta["end_load"]["lc2_plate_pressure_mpa"]*AREA_MM2, 5000*factor)
                elif mode == "feet":
                    self.assertEqual(block.count(f",FY,-{factor}*LIVE_END_N/4.0"), 4)
                else:
                    self.assertIn(f",FY,-{factor}*LIVE_END_N/N_PLAT_LEFT", block)

    def test_contract_replays_file_and_measured_pairs(self):
        self.assertEqual(p16_evidence({"meta": {"mac_path": "old.mac"}})["p16_status"], "LEGACY_UNVERIFIED")
        mac = self.root/"test.mac"
        meta = apdl.generate_apdl_macro(self.params, mac)
        roof = meta["p16_roof"]
        self.save(pairs(roof))
        meta["p16_support_verified"] = True
        audit = dict(meta=meta, params=asdict(self.params.resolved()), ok=True, ansys_errors=0, ansys_warnings=0,
                     metrics=dict(p16_mesh_lines=roof["line_count"]),
                     p16=dict(roof_csv=audit_p16_roof_csv(self.csv, roof)))
        audit = json.loads(json.dumps(audit))
        self.assertTrue(p16_evidence(audit)["p16_support_verified"])
        self.save(pairs(roof)[:-1])
        self.assertFalse(p16_evidence(audit)["p16_support_verified"])
        self.save(pairs(roof))
        mac.write_text(mac.read_text(encoding="ascii").replace("1350.0-Z16_A", "1250.0-Z16_A"), encoding="ascii")
        audit["meta"]["mac_sha256"] = sha256(mac.read_bytes()).hexdigest()
        self.assertFalse(p16_evidence(audit)["p16_cutout_current"])

    def test_reaction_sign_and_plate_sag(self):
        from p16_roof_support import audit_p16_results
        self.params.end_load_mode = "plate"
        self.params.eccentric_ratio = 1.
        _, meta = apdl.render_apdl_macro(self.params)
        roof = meta["p16_roof"]
        self.save(pairs(roof))
        metrics = dict(p16_mesh_lines=roof["line_count"], mass_tot_kg=1000, lc2_rfy_n=-29806.65,
                       lc6_rfy_n=-9806.65, **{f"lc2_rfy{i}_n": 29806.65/4 for i in range(1, 5)})
        with (self.root/"p16_uy.csv").open("w", newline="", encoding="ascii") as f:
            writer = csv.writer(f)
            for i, _, nid, _, x, _, z, *_ in pairs(roof):
                writer.writerow([i, 0, nid, x, z, -4])
            for i, side in enumerate(("L", "R"), 1):
                g = roof["geometry"][side]
                for n, (u, z) in enumerate(((0, 0), (950, 0), (0, 1350), (950, 1350)), 1):
                    writer.writerow([i, n, 1000+10*i+n, g["x_outer_mm"]+u*g["sign"], z, -3])
                metrics["p16_"+side.lower()+"_area_mm2"] = AREA_MM2
                for name, value in (("uymin_mm", -4), ("top_mpa", 10), ("bot_mpa", 20)):
                    metrics["lc2_p16_"+side.lower()+"_"+name] = value
        report = audit_p16_results(self.root, meta, metrics, self.params.resolved())
        self.assertAlmostEqual(report["delta_rfy_error_n"], 0)
        self.assertAlmostEqual(report["plates"]["L"]["relative_sag_mm"], 1)
        self.assertEqual(report["plates"]["R"]["stress_mpa"], 20)
        self.assertEqual(report["live_zones_n"], [10000, 10000, 0])
        for bad in (dict(lc6_rfy_n=9806.65), dict(lc2_rfy1_n=10), dict(p16_l_area_mm2=910*1265)):
            with self.assertRaises(ValueError):
                audit_p16_results(self.root, meta, dict(metrics, **bad), self.params.resolved())

    def test_warning_cannot_archive_measured_case(self):
        def finish(*args, **kwargs):
            (self.root/"metrics.csv").write_text("metric,value\nmass_tot_kg,6000.0\n", encoding="ascii")
            (self.root/"case.out").write_text("NUMBER OF WARNING MESSAGES ENCOUNTERED= 1\n"
                 "NUMBER OF ERROR MESSAGES ENCOUNTERED= 0\nANSYS RUN COMPLETED", encoding="ascii")
            return apdl.subprocess.CompletedProcess([], 0, "", "")
        with patch.object(apdl.subprocess, "run", side_effect=finish), patch.object(apdl, "archive_completed_results") as archive:
            self.assertFalse(apdl.run_parametric_apdl(self.params, self.root)["ok"])
            archive.assert_not_called()


if __name__ == "__main__":
    unittest.main()
