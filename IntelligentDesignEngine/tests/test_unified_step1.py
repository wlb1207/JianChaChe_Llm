"""Physical and evidence tests, using only the existing native results."""
import copy
from dataclasses import replace
import unittest
import numpy as np
from IntelligentDesignEngine.deep_span.unified import ansys_verifier as n
from IntelligentDesignEngine.deep_span.unified.fast_solver import linear,sensitivity
from IntelligentDesignEngine.deep_span.unified.run_step1_verify import (
    EVIDENCE,GP,bindings,designs,read,seal,compare,validate,VehicleDesign)
from IntelligentDesignEngine.deep_span.unified.search import trial,seeds
from IntelligentDesignEngine.deep_span.mfg.mfg_assembly import assembly
from IntelligentDesignEngine.deep_span.mfg.walkability_gate import walkability_gate


class UnifiedChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fleet=designs()
        cls.graph=n.compile_model(n.JOBS[2])

    def test_owner_and_catalog(self):
        v=seeds()[0]
        for values in (dict(material_zoning="hybrid_al"),dict(root_chord=(100,80,6.1)),
                       dict(root_chord=(119,80,6)),dict(truss_depth_mm=1901),
                       dict(rails=4),dict(portal_style="floating")):
            with self.subTest(values=values),self.assertRaises(ValueError):
                replace(v,**values)

    def test_architectures(self):
        _,v,_,large=seeds()
        for variant in (replace(v,chord_family="CHS"),replace(v,material_zoning="hybrid_al"),
                        replace(large,rails=4,fields=dict(large.fields,rails=4),ballast_layers=0)):
            with self.subTest(variant=variant.digest()):
                g=trial(variant)
                self.assertEqual(len(g["supports"]),2*variant.rails)
                self.assertGreater(min(linear(g)["freq"]),0)
                self.assertGreaterEqual(walkability_gate(variant.layout(),assembly(variant))["clear_head_mm"],1800)
                if variant.chord_family=="CHS":
                    self.assertIn(b"BEAM,CTUBE",n.deck(g))
                if variant.material_zoning=="hybrid_al":
                    self.assertIn(b"MAT,2",n.deck(g))
                    self.assertTrue(any(p["material"]=="G10" for p in assembly(variant)["parts"]))

    def test_coastal_portal_cut_and_mesh(self):
        g=n.compile_model(n.JOBS[1])
        items=read(n.paths("mfg_23_5m_coastal")[1])["items"]
        legs=[p for p in items if p["kind"]=="portal leg"]
        self.assertEqual(len(legs),4*len(g["rails"]))
        expected={(rail,z,side) for rail in g["rails"] for z in (-650,650) for side in (-1,1)}
        for p in legs:
            line=n.line(p,False)
            a,b=line["a"],line["b"]
            rail=min(g["rails"],key=lambda x:abs(x-b[0]))
            side=np.sign(a[0]-rail)
            expected.remove((rail,a[2],side))
            self.assertEqual(a[2],b[2])
            self.assertTrue(360<=side*(a[0]-rail)<=420)
            self.assertTrue(60<=side*(b[0]-rail)<=80)
            self.assertGreaterEqual(abs(a[0]-b[0]),200)
            self.assertTrue(30<=np.degrees(np.arctan2(abs(a[0]-b[0]),b[1]-a[1]))<=35)
            segments=[e for e in g["beams"] if e["part"]==p["id"]]
            self.assertGreater(len(segments),1)
            start=a
            for e in segments:
                np.testing.assert_allclose(g["nodes"][e["i"]-1],start)
                start=g["nodes"][e["j"]-1]
                np.testing.assert_allclose(np.cross(start-a,b-a),0,atol=1e-4)
            np.testing.assert_allclose(start,b)
        self.assertFalse(expected)
        self.assertIn("禁止盲焊",n.paths("mfg_34_0m_flagship")[2].read_text(encoding="utf-8-sig"))

    def test_same_vehicle(self):
        for k,r in self.fleet.items():
            v=VehicleDesign(**r["design"])
            self.assertEqual(assembly(v)["design_sha256"],r["design_sha256"])
            self.assertEqual(r["components"],1)
            self.assertEqual(r["bridge_mm3"]+r["internal_mm3"],0)
        self.assertTrue(all(np.diff([r["kg"] for r in self.fleet.values()])>0))

    def test_live_force_and_centroid(self):
        g=self.graph
        self.assertEqual(len(g["cases"]),15)
        for key,F in g["cases"].items():
            v=g["info"][key]
            self.assertAlmostEqual(-F[:,1].sum(),(g["kg"]*9.80665+v["live_n"])*np.cos(v["slope_rad"]),places=5)
            self.assertAlmostEqual(v["live_n"],0 if key.startswith(("LC1","LC5")) else 22000)
        diff=g["cases"]["LC6R+"]-g["cases"]["LC6L+"]
        self.assertEqual(np.count_nonzero(abs(diff[:,1])>.01),8)
        for sign in (-1,1):
            rows=g["nodes"][:,0]*sign>0
            self.assertAlmostEqual(abs(diff[rows,1].sum()),22000*np.cos(g["info"]["LC6R+"]["slope_rad"]))

    def test_fox_kapoor_and_adjoint(self):
        for direction,result in sensitivity(self.graph,verify=True).items():
            with self.subTest(direction=direction):
                self.assertEqual(len(result["relative"]),6)
                self.assertLess(max(result["relative"]),1.e-4)

    def test_native_inventory_and_negative_controls(self):
        e=read(EVIDENCE)
        for j,row in enumerate(e["global_batches"]):
            r=row["native"]
            g=n.compile_model(n.JOBS[j])
            validate(g,r)
            self.assertEqual(len(r["frequencies_hz"]),12)
            self.assertEqual(row["archive"]["pending"],0)
            self.assertTrue(all(x["readback"] for x in row["archive"]["files"]))
            for k,value in (("stress_mpa",235.01),("tip_ratio",1.01),("lambda_cr",[5.99])):
                with self.assertRaises(ValueError):
                    validate(g,dict(r,**{k:value}))
            bad=copy.deepcopy(r)
            bad["frequencies_hz"][0]=2.
            with self.assertRaises(ValueError):
                validate(g,bad)
            if r["in_band"]:
                bad=copy.deepcopy(r)
                bad["empf_pct"][r["in_band"][0]-1][1]=10
                with self.assertRaises(ValueError):
                    validate(g,bad)

    def test_shell_history_and_binding(self):
        e=read(EVIDENCE)
        self.assertEqual(e["cut_boundary"]["parent"],e["global_batches"][2]["native"]["files_sha256"]["static0.rst"])
        shells=[[x["result"] for x in pair] for pair in e["shells"]]
        self.assertEqual(len(e["cut_boundary"]["states"]),15)
        items=read(n.paths(list(n.BRIEFS)[2])[1])["items"]
        self.assertEqual(compare(shells,items),e["comparison"])
        self.assertGreaterEqual(e["comparison"]["fatigue"][1]["Z14"],1)
        shells[1][1]["shell181"]=34999
        with self.assertRaises(ValueError):
            compare(shells,items)

    def test_seals(self):
        e=read(EVIDENCE)
        self.assertFalse(e["engineering_release"])
        self.assertEqual(e.pop("sha256"),seal(e))
        self.assertEqual(bindings(),e["bindings"])
        self.assertEqual(len(e["gp"]["anchors"]),5)
        self.assertEqual(read(GP),e["gp"])
        self.assertEqual(e["pending"],0)


if __name__=="__main__":
    unittest.main()
