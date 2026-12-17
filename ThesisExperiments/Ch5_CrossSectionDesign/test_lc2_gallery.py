"""Contract between the desktop APDL template, the variable-bay writer and Word."""
from pathlib import Path
import json
import hashlib
import re
import tempfile
import unittest

from build_parametric_apdl import ApdlDesignParams, generate_apdl_macro
from section_figures import lc2_plot_commands, LC2_PICTURES, PICTURES, bind_figures

APP = Path(__file__).resolve().parents[2] / "LlmWpfPrototype"


class GalleryChecks(unittest.TestCase):
    def test_shared_sequence_and_units(self):
        lines = [c.strip() for c in lc2_plot_commands()]
        self.assertEqual([c for c in lines if c.startswith("PLNSOL,")],
                         ["PLNSOL,"+v+",0" for v in ("U,SUM","S,EQV","U,SUM","S,EQV","U,SUM","S,EQV","S,EQV")])
        selection = "\n".join(lines)
        self.assertIn("ESEL,S,TYPE,,1\nESEL,A,TYPE,,3",selection)
        self.assertIn("ESEL,S,TYPE,,3\nNSLE,S",selection)
        self.assertRegex(selection,r"(?s)/GRAPHICS,FULL.*SHELL,TOP.*PLNSOL,S,EQV,0.*SHELL,BOT.*PLNSOL,S,EQV,0.*GRAPHICS,POWER")
        self.assertNotIn("SOLVE",selection)

    def test_writer_and_desktop_filename_order(self):
        desktop = (APP/"Services/Simulation/Lc2ContourSet.cs").read_text(encoding="utf8")
        self.assertEqual(tuple(re.findall(r'"(ansys_\w+\.png)"',desktop)),LC2_PICTURES)
        self.assertEqual(PICTURES[7],"ansys_lc2_strain.png")
        self.assertEqual(len(PICTURES),11)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"case.mac"
            generate_apdl_macro(ApdlDesignParams(n1=4,n2=6,do_png=1,do_modal=1,do_fatigue=1).resolved(),path)
            text=path.read_text(encoding="ascii")
            self.assertIn("\n".join(lc2_plot_commands()),text)
            self.assertEqual(text.count("PLNSOL,"),11)

    def test_reject_gap_even_with_right_count(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"case.mac"
            for n in range(12):
                if n!=4: (path.parent/f"case{n:03}.png").touch()
            run={"ok":True,"ansys_errors":0,"meta":{"mac_path":str(path)},
                 "params":dict(do_modal=1,modal_prestress=1,do_fatigue=1,do_png=1)}
            with self.assertRaisesRegex(ValueError,"Missing or ambiguous"):
                bind_figures(run, path.parent)

    def test_reviewed_hash(self):
        folder=APP/"Templates"
        study=json.loads((folder/"jc_gd_ng_lightweight_study.json").read_bytes())
        actual=hashlib.sha256((folder/study["templateFile"]).read_bytes()).hexdigest().upper()
        self.assertEqual(actual,study["templateSha256"])
        self.assertIn(actual,(APP/"Services/Simulation/FiveDomainApdlVerificationService.cs").read_text(encoding="utf-8-sig"))


if __name__=="__main__":
    unittest.main()
