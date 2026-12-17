"""Native registration invariants. No COM access, no ANSYS execution, no network."""
import unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace
from build_parametric_apdl import (stair_mapping, ApdlDesignParams, build_spliced_wireframe, BASELINE_CSV,
    run_parametric_apdl, generate_apdl_macro)
from native_support_replay import read_measurement, ReopenedStair, remap_native, read_reference


class SupportMappingTests(unittest.TestCase):
    def setUp(self):
        self.p = ApdlDesignParams(n1=3, n2=4).resolved()
        self.base = a = stair_mapping(self.p)
        self.kp, self.lines, _, _ = build_spliced_wireframe(
            a.n1, a.n2, BASELINE_CSV, measured_web_override=self.p.measured_web_override, chord_bh=a.chord_bh)
        self.new = ReopenedStair(a.n1, a.n2, a.chord_bh, 0., tuple(a.rungs()), tuple(a.transition_beams()),
                                 tuple(a.p18()), moved_count=8*len(a.rungs())+8)

    def remap(self, measurement, kps=None):
        with patch("native_support_replay.read_reference", return_value=measurement):
            return remap_native(None, self.p, self.base, self.kp if kps is None else kps, self.lines)

    def test_exact_identity_and_mirror(self):
        mapping, result, supports = self.remap(self.new)
        self.assertEqual(len(result),len(self.kp))
        self.assertLess(max(abs(x-y) for a,b in zip(result,self.kp) for x,y in zip(a,b)),.012)
        shifted=replace(self.new, p13_xy=tuple((x+.25,y-.3) for x,y in supports))
        _, moved, _=self.remap(shifted)
        changes=[(b[0]-a[0],b[1]-a[1]) for a,b in zip(result,moved) if a!=b]
        self.assertEqual(len(changes),8*len(supports))
        self.assertAlmostEqual(sum(x for x,y in changes),0)
        self.assertTrue(all(abs(y+.3)<1e-8 for x,y in changes))
        self.assertEqual([p for p in moved if p[1]==0],[p for p in self.kp if p[1]==0])
        self.assertEqual(mapping.audit()["reference"],"SAME_VARIANT_BREP_SENSITIVITY")

    def test_reject_mismatch(self):
        for change in [dict(n2=5),dict(inner_delta_mm=1),dict(p13_xy=self.new.p13_xy[1:]),
                       dict(p18_xy=()),dict(p20_xy=()),dict(moved_count=1)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.remap(replace(self.new, **change))
        with self.assertRaises(ValueError):
            self.remap(self.new,self.kp+self.kp)

    def test_trace_guards(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t)
            doc=base/'copy'/'asm'/'model.SLDASM'
            loc=base/'copy'/'part.SLDPRT'
            f=base/'read.tsv'
            body=['DOCUMENT\t'+str(doc),'TOTAL\t1','COMPONENT\tA\t'+str(loc),'BODY\tA\t0']
            pt='EXTREME\tA\t0\t0\t1\t2'
            for lines in [[],body,body+['TOTAL\t1'],body+['BODY\tA\t0'],body+[pt]*5,
                          body+[pt]*7,body+['EXTREME\tA\t9\t0\t1\t2'],body+[pt.replace('\t2','\tnan')],
                          body+['COMPONENT\tB\t'+str(base/'external')]]:
                f.write_text('\n'.join(lines+['COMPLETE\t1']),encoding='utf-16')
                with self.assertRaises(ValueError):
                    read_measurement(f,doc,{})
            f.write_text('\n'.join(body+[pt]*6+['COMPLETE\t1']),encoding='utf-16')
            with patch("native_support_replay.summarize",return_value={"ok":1}):
                self.assertEqual(read_measurement(f,doc,{})[0],{"ok":1})
            f.write_text('{"design_file":"not_a_native_assembly/design.json"}',encoding='utf8')
            with self.assertRaises(ValueError):read_reference(f,self.p)

    def test_no_unrequested_remap_or_cache(self):
        with tempfile.TemporaryDirectory() as t:
            a,b=Path(t)/'A.mac',Path(t)/'B.mac'
            with patch("native_support_replay.read_reference",side_effect=AssertionError):
                generate_apdl_macro(self.p,a)
                generate_apdl_macro(self.p,b,native_stair=None)
            self.assertEqual(a.read_bytes(),b.read_bytes())
        for path,job in [(r"E:\ANSYS_APDL_Workspace\runs\blocked","test"),
                         (r"E:\ANSYS_APDL_Workspace\research_checks\blocked","../job"),
                         (r"E:\ANSYS_APDL_Workspace\research_checks","test")]:
            with self.assertRaises(ValueError):
                run_parametric_apdl(self.p,Path(path),job,native_stair="invalid")


if __name__=="__main__":
    unittest.main()
