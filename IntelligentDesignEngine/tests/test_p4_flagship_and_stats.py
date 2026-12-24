"""Unmocked P4 evidence replay plus independent numerical checks."""
import itertools
import subprocess
import sys
import unittest

import numpy as np
from PIL import Image
from IntelligentDesignEngine.deep_span.p4 import run_p4_verify as run
from IntelligentDesignEngine.deep_span.p4 import causal_ablation as arms
from IntelligentDesignEngine.deep_span.p4 import regime_gated_extrapolation as transfer
from IntelligentDesignEngine.deep_span.p4 import submodel_p4 as local
from IntelligentDesignEngine.deep_span.p4.flagship_e2e import NOMINAL,MPP


class P4Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = run.read(run.EVIDENCE)

    def test_exact_ties(self):
        d = [1.,-1.,0.,2.]
        p = arms.paired(d)
        self.assertEqual(p["flips"],16)
        self.assertEqual(p["signed_rank"],1.5)
        self.assertEqual(p["permutation"],sum(abs(np.dot(s,d))>=2
                         for s in itertools.product([-1,1],repeat=4))/16)
        self.assertEqual(p["wilcoxon"],.75)
        self.assertEqual(arms.paired([0,0])["wilcoxon"],1.)
        self.assertEqual(arms.paired([1]*6)["permutation"],2/64)

    def test_budget_and_pairs(self):
        a = self.data["ablation"]
        for name in arms.IDS:
            for arm in arms.ARMS:
                rows = a["rows"][name][arm]["samples"]
                self.assertEqual([r["budget"] for r in rows],[240]*3)
        for i,j in arms.PAIRS:
            ds = [a["rows"][name][arms.ARMS[i]]["hv"]-a["rows"][name][arms.ARMS[j]]["hv"]
                  for name in arms.IDS]
            p = a["tests"][f"{i+1}-{j+1}"]
            self.assertEqual(p["run"]["flips"],262144)
            self.assertEqual(p["bridge"]["permutation"],arms.paired(ds)["permutation"])

    def test_similarity_boundary(self):
        self.assertTrue(transfer.similarity_gate([0]*4,[0,135,0,0])["admit"])
        self.assertFalse(transfer.similarity_gate([0]*4,[0,136,0,0])["admit"])
        self.assertFalse(set(transfer.TARGETS)&set(transfer.SOURCES))

    def test_neutral_fallback(self):
        rows = self.data["transfer"]["rows"]
        cold,raw,gate = transfer.MODES
        for n in ("H_WIDE_38","H_42_HEAVY_BOX","H_WIDE_46"):
            self.assertFalse(rows[n][gate]["sources"])
            self.assertEqual(rows[n][cold]["digest"],rows[n][gate]["digest"])
        self.assertTrue(rows["H_WIDE_46"][raw]["adverse"])
        self.assertTrue(rows["H_WIDE_28"][gate]["adverse"])

    def test_owner_and_preferences(self):
        f = self.data["flagship"]
        self.assertEqual(f["contract"]["contract"]["wheel_kn"],11)
        self.assertTrue(f["requires_approval"] and not f["approved"])
        self.assertFalse(f["discussion"]["original"]["winner"])
        self.assertEqual(len(f["preferences"]),4)
        self.assertFalse(any(p["inverted"] for p in f["preferences"].values()))
        self.assertFalse(f["gate"]["flag"])
        self.assertIn(f["chosen"]["id"],[q["id"] for q in f["locked"]])

    def test_native_and_gp(self):
        r = self.data["native"]
        self.assertEqual(r["loo"]["n"],21)
        for name in (NOMINAL,MPP):
            row = r["batches"][name]
            self.assertTrue(row["diagnostics"]["pass"])
            self.assertGreaterEqual(row["anchor"]["ansys"]["lambda_cr_1"],4.)
        self.assertEqual(r["step"]["common_mm3"],0.)
        self.assertTrue(r["corner"]["python_pass"])

    def test_shoulder_extrapolation(self):
        sub = self.data["submodel"]
        for name in (local.BASE,local.REINFORCED):
            r = sub["rows"][name]
            self.assertTrue(all(c["post1_error_mpa"]<1.e-5 for c in r["cases"]))
            for path in r["paths"].values():
                sx = path["profile"]
                self.assertAlmostEqual(abs(1.67*sx[0]-.67*sx[2]),path["peak_mpa"])
                self.assertAlmostEqual(36/np.ptp(list(path["signed"].values())),
                                       path["fatigue"]["Z14"]["safety_factor"])
        self.assertGreater(sub["reduction_pct"],0)
        self.assertAlmostEqual(sub["rows"][local.REINFORCED]["added_kg"],480*188*8*7.85e-6)

    def test_resultant_closure(self):
        for row in self.data["submodel"]["parent"]["cases"].values():
            residual = np.sum([row[k] for k in ("left","right","branch","other")],axis=0)
            self.assertLess(np.max(abs(residual[:3])),.01)
            self.assertLess(np.max(abs(residual[3:])),1.)

    def test_publication(self):
        self.assertEqual(run.bindings(),self.data["bindings"])
        for name in run.FIGS:
            with Image.open(run.DOCS/(name+".png")) as img:
                self.assertEqual(img.size,(2580,1800))
                self.assertAlmostEqual(img.info["dpi"][0],300,places=1)

    def test_offline(self):
        raw = subprocess.check_output([sys.executable,"-B","-X","utf8",run.__file__,"--offline"],
                                      cwd=run.REPO)
        import json
        self.assertEqual(len(raw.splitlines()),1)
        status = json.loads(raw)
        print(raw.decode("utf8").strip(),flush=True)
        self.assertEqual(status["status"],"PASS")
        self.assertEqual(status["pending"],0)
        self.assertEqual(status["sha256"],self.data["sha256"])


if __name__=="__main__":
    unittest.main()

