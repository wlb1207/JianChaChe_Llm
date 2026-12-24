"""Stage A contracts. No network requests, native launches or file edits."""
from dataclasses import replace
import hashlib
import itertools
from pathlib import Path
import tempfile
import unittest
import numpy as np
from PIL import Image

from IntelligentDesignEngine.deep_span.stage_a import run_stage_a_verify as v
from IntelligentDesignEngine.deep_span.stage_a.chief_v2 import Chief, skills_for, WALKABLE_BRACE, old
from IntelligentDesignEngine.deep_span.stage_a.stage_a_experiments import (
    ARMS, IDS, ALL, SEEDS, CACHE, paired, pe, l3, FLAGSHIP_34M)
from IntelligentDesignEngine.deep_span.p4.flagship_e2e import LOCK
from IntelligentDesignEngine.deep_span.stage_a._stage_a_publication import report


class Scheduler(unittest.TestCase):
    def test_walkable_after_every_move(self):
        self.assertEqual(WALKABLE_BRACE,("bottom_x","k_plan","none"))
        for name in IDS:
            agent=Chief(ALL[name],0)
            for i in range(16):
                s=agent.constrain(agent.initial(i))
                self.assertIn(s.horizontal_bracing,WALKABLE_BRACE)
                self.assertLessEqual(len(s.rail_positions_mm),agent.owner.max_rails)
                self.assertEqual(s.wheel_limit_kn,agent.owner.wheel_kn)
                self.assertIn(agent.mutate(s,pe.Trial(s,{})).horizontal_bracing,WALKABLE_BRACE)
            with self.assertRaises(ValueError):
                agent.trial(replace(s,horizontal_bracing="top_bottom_x"))

    def test_owner_wall_and_locks(self):
        agent=Chief(FLAGSHIP_34M,0)
        for i in range(12):
            s=agent.constrain(agent.initial(i))
            self.assertEqual(len(s.rail_positions_mm),2)
            self.assertFalse(s.stays)
            self.assertEqual({p.family for p in s.sections.values()},{"RHS"})
        q=l3.hypothetical(FLAGSHIP_34M,["relax_wheel_cap","allow_topology_upgrade"])
        agent=Chief(q,17,locked=True)
        s=agent.constrain(agent.initial(4))
        self.assertTrue(all(s.sections[k]==p for k,p in LOCK.items()))
        self.assertEqual(s.deck_type,"steel_grating")
        self.assertEqual(FLAGSHIP_34M.owner.wheel_kn,11)

    def test_real_derivative_changes_priority(self):
        agent=Chief(ALL[IDS[0]],0)
        t=agent.trial(agent.constrain(agent.initial(0)))
        self.assertIsNotNone(t.sens)
        prior=t.s.sha256
        changes=[]
        for op in old.OPS:
            agent.rng.seed(5)
            agent.weights={k:5 if k==op else 1 for k in old.OPS}
            q=agent.directed(t)
            self.assertEqual((q.deck_type,q.horizontal_bracing,q.wheel_count),
                (t.s.deck_type,t.s.horizontal_bracing,t.s.wheel_count))
            changes.append(q.sha256)
        self.assertEqual(prior,t.s.sha256)
        self.assertGreater(len(set(changes)),1)

    def test_gate_excludes_self_and_overhead(self):
        for name in IDS:
            for mode in ("cold","ungated","gated"):
                for s in skills_for(name,ALL[name],mode):
                    self.assertNotEqual(name,s["source"])
                    self.assertIn(s["recipe"]["brace"],WALKABLE_BRACE)
                    if mode=="gated":
                        self.assertTrue(s["gate"]["admit"])

    def test_exact_ties(self):
        r=paired([0,-2,2])
        self.assertEqual((r["permutation"],r["wilcoxon"]),(1.,1.))
        r=paired([1,2,2])
        self.assertEqual((r["permutation"],r["wilcoxon"]),(.25,.25))


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=v.read(v.EVIDENCE)
        cls.study=cls.data["study"]
        cls.q=cls.data["qualification"]

    def test_seal_and_report(self):
        body=self.data.copy()
        self.assertEqual(body.pop("sha256"),v.seal(body))
        self.assertEqual(v.files(),body["files"])
        self.assertEqual(v.REPORT.read_text(encoding="utf8"),report(body))
        self.assertEqual([x[:8] for x in body["parents"].values()],
                         ["12adc301","373b2533","fa0d0437","1445b845"])
        self.assertEqual(body["pending"],0)

    def test_no_release_or_secret(self):
        def check(tree):
            if isinstance(tree,list):
                for x in tree:
                    check(x)
            if isinstance(tree,dict):
                if "engineering_release" in tree:
                    self.assertIs(tree["engineering_release"],False)
                for x in tree.values():
                    check(x)
        check(self.data)
        v.ll.check_public(v.encode(self.data))

    def test_lf(self):
        with tempfile.TemporaryDirectory(dir=v.ROOT) as tmp:
            p=Path(tmp)/"x.py"
            p.write_bytes(b"a\r\nb\r\n")
            self.assertEqual(v.digest(p),hashlib.sha256(b"a\nb\n").hexdigest())

    def test_equal_charges_and_elites(self):
        rows=self.study["ablation"]
        self.assertEqual(len(rows),72)
        self.assertEqual(set(itertools.product(IDS,ARMS,SEEDS)),
                         {(r["name"],r["arm"],r["seed"]) for r in rows})
        events=set()
        for r in rows:
            c=v.read(CACHE/(r["tag"]+".json"))["result"]
            self.assertEqual(len({j[0] for j in c["ledger"]}),240)
            self.assertEqual(len(c["ledger"]),240)
            self.assertTrue(all(x[3] in WALKABLE_BRACE for x in c["ledger"]))
            self.assertTrue(np.all(np.diff(np.array(c["trajectory"])[:,1])>=-1.e-12))
            self.assertEqual(c["count"],sum(j[1]==0 for j in c["ledger"]))
            self.assertEqual(r["sha256"],v.seal(c))
            if r["arm"]==ARMS[3]:
                self.assertEqual([j["step"] for j in c["plans"]],[0,80,160])
                self.assertTrue(1<=len(c["plans"][0]["answer"]["concepts"])<=2)
                self.assertTrue(all(j["data"]["current"]["jacobian"] for j in c["plans"]))
                self.assertTrue(all(t["chunks"]>0 for t in c["receipts"]))
                self.assertEqual(sum(t["accepted"] for t in c["receipts"]),3)
                events.update(j["event"] for j in c["events"])
            else:
                self.assertFalse(c["receipts"])
                if r["arm"]!=ARMS[2]:
                    self.assertEqual(c["directed"],0)
        self.assertEqual(events,set(old.EVENTS))
        self.assertEqual(self.data["model"],"gpt-6.1-sol")

    def test_statistics_and_memory(self):
        for t in self.study["tests"]:
            self.assertEqual(sum(t["wtl"]),18)
            self.assertEqual(t["paired"]["flips"],262144)
            self.assertEqual(t["bridge_paired"]["flips"],64)
            self.assertEqual(sum(row[0] for row in t["bybridge"].values()),t["wtl"][0])
        self.assertEqual(len(self.study["memory"]),18)
        self.assertTrue(all(x["budget"]==240 for x in self.study["memory"]))
        for r in self.study["transfer"]:
            self.assertAlmostEqual(r["mean"],np.mean(r["values"]))
            self.assertEqual(sum(r["wtl"]),6)

    def test_unfiltered_phase(self):
        for k in ("phase","pilot"):
            rows=self.study[k]
            self.assertEqual(len(rows),27)
            self.assertTrue(all(r["budget"]==144 for r in rows))
        self.assertTrue(all(r["count"] for r in self.study["phase"][:12]))

    def test_flagship(self):
        f=self.data["flagship"]
        self.assertFalse(f["approved"])
        self.assertEqual(f["options"][0]["count"],0)
        self.assertGreaterEqual(len(f["front"]),8)
        self.assertEqual(len(f["preferences"]),4)
        self.assertGreaterEqual(len({x["id"] for x in f["preferences"].values()}),3)
        self.assertLess(f["hv_after"],f["hv_before"])
        self.assertGreater(f["hv_after"],0.)
        for row in f["locked"]:
            s=pe.spec_from(row["spec"])
            self.assertTrue(all(s.sections[k]==p for k,p in LOCK.items()))
            self.assertEqual(s.deck_type,"steel_grating")
        self.assertEqual(f["manufacturing"]["step"],self.q["vehicles"][2]["step"])
        self.assertFalse(f["manufacturing"]["identical_design"])

    def test_batches_and_reactions(self):
        self.assertEqual([r["batch"] for r in self.q["vehicles"]],v.bridge.JOBS)
        for r in self.q["vehicles"]+self.q["shell"]:
            self.assertEqual(r["warning_count"]+r["error_count"],0)
            self.assertEqual(len(r["cases"]),12)
            self.assertEqual(r["archive"]["pending"],0)
            self.assertTrue(all(p["readback"] for p in r["archive"]["files"]))
        for r in self.q["vehicles"]:
            self.assertEqual(len(r["frequencies_hz"]),6)
            self.assertEqual(len(r["lambda_cr"]),4)
            self.assertGreater(min(r["lambda_cr"]),0)
            self.assertLess(r["max_force_n"],.1)
            self.assertLess(r["max_moment_nmm"],50)
            self.assertGreater(r["min_contact_kn"],0)
            self.assertLessEqual(r["wheel_n"],r["wheel_limit_kn"]*1000)
            if not r["batch"].endswith("MPP"):
                self.assertLess(abs(r["delta_pct"]),.5)
            for c in r["cases"]:
                self.assertGreaterEqual(min(c["rail_kn"]),max(6,.08*np.mean(c["rail_kn"])))
                self.assertEqual(len(c["rail_kn"]),3 if "MULTIRAIL" in r["batch"] else 2)

    def test_source_mapping(self):
        for r in self.q["vehicles"]:
            g=v.read(v.bridge.BASE/r["batch"]/"graph.json")
            self.assertEqual(v.seal(g),r["graph_sha256"])
            self.assertAlmostEqual(sum(x["kg"] for x in g["ledger"]),r["mass_kg"],places=4)
            self.assertTrue(all(abs(sum(w for i,w in x["distribution"])-1)<1.e-10 for x in g["ledger"]))
            kinds={b["kind"] for b in g["beams"]}
            self.assertTrue({"vertical web","gravity diagonal","bottom X","H160 header","portal leg",
                "knee","P16 post","tower post","tier diagonal","root chord","lower tie"}<=kinds)
            self.assertEqual(len({b["part"] for b in g["beams"] if b["kind"]=="tower post"}),8)

    def test_mesh_and_fatigue(self):
        q=self.q
        self.assertEqual(len(q["shell"]),4)
        self.assertTrue(all(r["shell181"]>=20000 for r in q["shell"]))
        self.assertTrue(all(abs(x)<1 for x in q["mesh_change_pct"]))
        a,b=q["shell"][-2:]
        self.assertAlmostEqual(100*(1-b["hotspot_mpa"]/a["hotspot_mpa"]),q["reduction_pct"])
        self.assertAlmostEqual(q["added_kg"],240*75*5*7.85e-6)
        for x in (a,b):
            self.assertEqual(x["fatigue"],v.shell_patch.ref.fatigue(x["history"]))
        self.assertEqual(q["rejected_pilot"]["warning_count"],1)

    def test_residual_gp(self):
        gp=self.q["gp"]
        loo=gp["loo"]
        self.assertEqual(loo["n"],26)
        y=np.array(gp["actual"])
        np.testing.assert_allclose(loo["rmse"],np.sqrt(((y-loo["pred"])**2).mean(0)))
        np.testing.assert_allclose(loo["picp95"],((y>=loo["lower"])&(y<=loo["upper"])).mean(0))

    def test_figures(self):
        for k in v.FIGS:
            with Image.open(v.DOCS/(k+".png")) as f:
                self.assertAlmostEqual(f.info["dpi"][0],300,places=1)
                self.assertEqual(f.size,(3840,2460))
            self.assertIn("<svg",(v.DOCS/(k+".svg")).read_text(encoding="utf8"))


if __name__=="__main__":
    unittest.main()
