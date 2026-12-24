"""Stage P2. No solver, CAD worker or network access required for replay."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

import numpy as np
from IntelligentDesignEngine.deep_span.p2 import pareto_engine as pe
from IntelligentDesignEngine.deep_span.p2 import residual_gp as rg
from IntelligentDesignEngine.deep_span.p2 import run_p2_verify as campaign


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = campaign.runs(False)
        cls.summary,cls.fronts,cls.locks,cls.knees = campaign.summarize(cls.cache)

    def test_layers(self):
        a = [[0,2],[1,1],[2,0],[2,2],[3,3]]
        self.assertEqual(pe.non_dominated_sort(a),[[0,1,2],[3],[4]])
        self.assertEqual(pe.non_dominated_sort(a,[.4,.4,.1,0,0]),[[3],[4],[2],[0,1]])

    def test_exact_union(self):
        r = [3]*4
        a,b = [0,1,1,1],[1,0,1,1]
        self.assertEqual(pe.hypervolume([],r),0)
        self.assertEqual(pe.hypervolume([a],r),24)
        self.assertEqual(pe.hypervolume([a,b],r),24+24-16)
        self.assertEqual(pe.hypervolume([a,b,b,[2]*4,[4]*4],r),32)
        self.assertEqual(pe.hypervolume([a,b,[0]*4],r),81)

    def test_directed_frequency_repair(self):
        bridge,s = campaign.CASES["DS_16_MOTHER"]
        engine = pe.SensNSGA2(bridge,s)
        engine.initial(0)
        parent = engine.trial(engine.initial(1))
        self.assertEqual(parent.row["diagnostics"]["avoidance_modes"],(1,))
        self.assertTrue(np.any(parent.sens.stiffness_term))
        self.assertTrue(np.any(parent.sens.mass_term))
        for seed in campaign.SEEDS:
            guided = pe.SensNSGA2(bridge,s,seed)
            plain = pe.UnguidedNSGA2(bridge,s,seed)
            a = guided.trial(guided.directed(parent))
            b = plain.trial(plain.mutate(parent.s,parent))
            self.assertIsNone(b.sens)
            self.assertEqual(a.row["cv"],0.)
            self.assertGreater(b.row["cv"],a.row["cv"])

    def test_control_and_template(self):
        for (name,index,seed),r in self.cache.items():
            self.assertEqual((seed,r["budget"]),(r["seed"],240))
            self.assertEqual(len(r["trace"]),15)
            self.assertTrue(all(np.diff(r["trace"])>=0))
            self.assertEqual(index>=2,r["directed"]>0)
            for x in r["front"]:
                self.assertGreater(x["margin"],0)
                self.assertEqual(x["cv"],0)
                s = pe.spec_from(x["spec"])
                self.assertEqual(s.sha256,x["id"])
                if index==0:
                    self.assertEqual(s.depth_profile_mm,1600.)
                    self.assertFalse(s.stays)
                    self.assertEqual(len(s.rail_positions_mm),2)
                    self.assertEqual(s.sections["upper_chord"],s.sections["lower_chord"])
                    self.assertTrue(all(p.family=="RHS" for p in s.sections.values()))
                if index==3:
                    self.assertNotEqual(s.materials.get("tower"),"6061-T6")
                    self.assertEqual(pe.SensNSGA2(*campaign.CASES[name],locks=campaign.LOCKS[name])
                                     .constrain(s).sha256,s.sha256)

    def test_preferences(self):
        for front in self.fronts.values():
            self.assertTrue(front)
            picks = pe.project_preferences(front)
            self.assertEqual(tuple(picks),pe.PREF)
            for x in picks.values():
                self.assertTrue(np.all(np.diff(x["trace"])<=1.e-10))
                self.assertEqual(x["inverted"],0)
                self.assertIn(x["id"],{r["id"] for r in front})

    def test_lock_shift(self):
        for name,row in self.locks.items():
            self.assertLessEqual(row["hv_locked"],row["hv_unlocked"])
            self.assertAlmostEqual(row["delta_hv"],row["hv_locked"]-row["hv_unlocked"])
            self.assertEqual(row["before"],self.knees[name].spec.sha256)
            self.assertNotEqual(row["before"],row["after"])

    def test_simultaneous_corner(self):
        for name in ("DS_32_STAYED_VAR","DS_44_MULTIRAIL"):
            g = self.knees[name]
            c,r,out = rg.evaluate_mpp_robustness(g)
            self.assertTrue(out["python_pass"])
            for a,b in zip(g.members,c.members):
                for k in ("tw","tf","t"):
                    if getattr(a.profile,k):
                        self.assertAlmostEqual(getattr(a.profile,k)-getattr(b.profile,k),.3)
            self.assertAlmostEqual(c.spec.rated_payload_kn/g.spec.rated_payload_kn,1.05)
            self.assertAlmostEqual(out["extra_kg"],.05*r.takeoff.plate_kg.sum())
            self.assertEqual(c.spec.settlement_mm,5 if "44" in name else 4)


class ResidualTests(unittest.TestCase):
    def test_studentized_holdout(self):
        gp = rg.ResidualGPStore.load()
        self.assertEqual(len(gp.anchors),15)
        results = gp.loo()
        self.assertTrue(np.all(results["picp95"]>=.8))
        self.assertTrue(np.all(results["picp95"]<1))
        for i,item in enumerate(gp.anchors):
            smaller = rg.ResidualGPStore(gp.anchors[:i]+gp.anchors[i+1:])
            p = smaller.predict(item["features"])
            predicted = np.asarray(item["python"])*np.exp(p["delta_mean"])
            np.testing.assert_allclose(predicted,results["pred"][i],rtol=1e-11)
            np.testing.assert_allclose(predicted*np.exp(p["half_log95"]),results["upper"][i])
            self.assertTrue(np.all(p["delta_std"]>0))

    def test_acquisition(self):
        gp = campaign.seed_gp()
        f = gp.anchors[0]["features"]
        self.assertGreater(gp.acquisition(f,150,f["wheel_n"]),gp.acquisition(f,300,100000))
        distant = dict(f,span_m=100.)
        self.assertTrue(np.all(gp.predict(distant)["delta_std"]>gp.predict(f)["delta_std"]))

    def test_text_normalization(self):
        for suffix in (".py",".md",".json",".svg",".step"):
            path = Mock(spec=Path,suffix=suffix)
            path.read_bytes.return_value = b"a\r\nb\r\n"
            raw = b"a\r\nb\r\n" if suffix==".step" else b"a\nb\n"
            self.assertEqual(campaign.digest(path),hashlib.sha256(raw).hexdigest())

    def test_full_offline(self):
        cmd = [sys.executable,"-B","-X","utf8",campaign.__file__,"--offline"]
        out = subprocess.run(cmd,check=True,stdout=subprocess.PIPE)
        self.assertEqual(len(out.stdout.splitlines()),1)
        data = json.loads(out.stdout)
        self.assertEqual((data["status"],data["pending"],data["anchors"]),("PASS",0,15))
        self.assertFalse(data["engineering_release"])
        self.assertEqual(data["p1_sha256"],campaign.P1)


if __name__=="__main__":
    unittest.main()

