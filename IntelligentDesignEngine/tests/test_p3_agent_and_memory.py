"""P3 acceptance. No solver launch, credential lookup, network or STEP generation."""
import json
from dataclasses import asdict, replace
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from IntelligentDesignEngine.deep_span.p3 import run_p3_verify as p3
from IntelligentDesignEngine.deep_span.p3 import chief_engineer_agent as agent
from IntelligentDesignEngine.deep_span.p3 import pareto_negotiation as negotiation
from IntelligentDesignEngine.deep_span.p3 import semantic_contract as sem
from IntelligentDesignEngine.deep_span.p3.persistent_memory import (
    Memory, TRAINING, COLD, VALIDATION, PRODUCTION, vector)


class SemanticTests(unittest.TestCase):
    def test_unit_and_owner(self):
        q = p3.BLIND["H_WIDE_38"]
        answer = dict(**asdict(q.owner),scope="single",regime="wide")
        result = sem.intake(sem.MockSession(answer),q.text(),q.owner,q.bridge)
        self.assertEqual(result["sources"],272)
        self.assertEqual(result["contract"]["gauge_mm"],10800)
        with self.assertRaises(ValueError):
            sem.intake(sem.MockSession(dict(answer,span_mm=38.)),q.text())
        with self.assertRaises(ValueError):
            sem.verify_units("桥宽38米，禁止加轨",q.owner)

    def test_hierarchy(self):
        q = p3.TRAIN["DS_16_MOTHER"]
        h = sem.hierarchy()
        self.assertEqual(len(h.knowledge.records),272)
        c = sem.Clause("headroom_min_mm",1950,sem.Tier.OWNER,"owner.headroom")
        r = h.adjudicate([c])
        self.assertEqual(r.limit("headroom_min_mm"),1950)
        self.assertEqual(r.decisions[c.key].governing_tier,"owner_contract")
        for change in [dict(payload_kn=8.),dict(clearance_mm=100.),dict(wind_pa=80.)]:
            with self.assertRaises(ValueError):
                replace(q.owner,**change).lock()

    def test_ood_and_missing(self):
        for text in ("无截面信息","telescopic bridge 32 m","折叠车 30 米","双层 25 米","double-deck 24 m"):
            with self.assertRaises(ValueError):
                sem.intake(sem.MockSession(),text)

    def test_outbound_filter_and_sse_integrity(self):
        request = sem.ll.outbound(dict(messages=[dict(role="user",content="C:\\private\\example.txt")]))
        self.assertNotIn("private",str(request))
        self.assertTrue(request["stream"])
        with patch.object(sem.ll,"transmit",side_effect=AssertionError), \
             patch.object(sem.ll,"resolve_credential",side_effect=AssertionError):
            row = p3.parse("H_WIDE_28",False)
        self.assertTrue(row["receipts"][-1]["accepted"])


class MemoryTests(unittest.TestCase):
    def test_three_stores_roundtrip_and_tampering(self):
        with tempfile.TemporaryDirectory(dir=p3.ROOT) as tmp:
            folder = Path(tmp)/"sandbox"
            m = Memory(folder,create=True)
            self.assertEqual(len(m.gp.anchors),15)
            self.assertEqual(len(list(folder.glob("*.json"))),3)
            m.skills.update(Memory(TRAINING).skills)
            m.save()
            again = Memory(folder)
            self.assertEqual(m.skills,again.skills)
            self.assertTrue(again.retrieve(vector(p3.BLIND["H_WIDE_28"])))
            again.files[1].write_text('{"rows":{},"engineering_release":false,"sha256":"bad"}')
            with self.assertRaises(ValueError):
                Memory(folder)
        with self.assertRaises(ValueError):
            Memory(PRODUCTION)
        self.assertFalse(Memory(COLD).skills)
        self.assertEqual(len(Memory(VALIDATION).gp.anchors),19)
        self.assertEqual(len(Memory(VALIDATION).cases),4)
        self.assertEqual(len(p3.ResidualGPStore.load().anchors),15)

    def test_reject_unverified_infeasible_and_zero_gain(self):
        q = p3.TRAIN["DS_16_MOTHER"]
        run = p3.one(("agent","DS_16_MOTHER",17),False)
        m = Memory(COLD)
        winner = run["winner"]
        d = agent.recipe(p3.pe.spec_from(winner["spec"]))
        def propose(row,gain,verified):
            proof = p3.obj(verified=verified,trial=row,trial_sha256=p3.seal(row),
                           delta_hv=gain,delta_mass_pct=0.)
            return m.admit("trial",vector(q),d,proof)
        self.assertFalse(propose(winner,.1,False))
        self.assertFalse(propose(winner,0.,True))
        self.assertFalse(propose(run["witnesses"][0],.1,True))
        self.assertFalse(propose(winner,float("nan"),True))
        self.assertTrue(propose(winner,.01,True))

    def test_poison_and_positive_feedback(self):
        trace = p3.immunity(False)
        self.assertEqual(trace["poison"]["posterior"][-1],.25)
        self.assertEqual(trace["poison"]["status"],"archived")
        self.assertEqual(trace["verified"]["status"],"promoted")
        self.assertEqual(trace["verified"]["posterior"][-1],.8)
        sandbox = Memory(p3.ROOT/"fault_injection")
        self.assertEqual([x["id"] for x in sandbox.retrieve(vector(p3.BLIND["H_WIDE_28"]))],["verified"])
        self.assertFalse(any(x["status"]=="archived" for x in Memory(TRAINING).skills.values()))

    def test_independent_channels(self):
        for n in p3.BLIND:
            cold,hot = [p3.one((mode,n,17),False) for mode in ("cold","evolved")]
            for r in (cold,hot):
                self.assertEqual(r["prior_turns"],0)
                self.assertEqual(len(set(r["ids"])),240)
                self.assertEqual(r["budget"],240)
                self.assertFalse(any(x["inverted"] for x in r["preferences"].values()))
            self.assertFalse(cold["warm_seeds"])
            self.assertGreater(hot["warm_seeds"],0)
            self.assertGreater(sum(hot["weights"].values()),sum(cold["weights"].values()))
            self.assertEqual(set(x["source"] for x in Memory(TRAINING).skills.values()),
                             {"DS_16_MOTHER","DS_24_WIND_CHS"})
            self.assertTrue(hot["events"][2]["data"]["skills"])
            self.assertFalse(cold["events"][2]["data"]["skills"])


class WorkflowTests(unittest.TestCase):
    def test_streaming_mock(self):
        def design(family):
            return dict(family=family,rails="2",op="stiffen",portal="vertical",
                        brace="top_bottom_x",deck="steel_grating")
        session = sem.MockSession(dict(hypotheses=[dict(design=design(k),weight=1)
                                                   for k in ("rhs","aero")]),
                                  dict(retain="0",design=design("box"),bottleneck="wheel"))
        lines = []
        out = agent.session_run(p3.BLIND["H_WIDE_28"],17,session,budget=24,stream=lines.append)
        self.assertEqual(set(e["type"] for e in out["events"]),set(agent.EVENTS))
        self.assertEqual(out["budget"],24)
        for line in lines:
            self.assertEqual(line.count(b"\n"),1)
            self.assertFalse(json.loads(line)["engineering_release"])
            sem.ll.check_public(line)

    def test_approval_only_probe(self):
        case = p3.WALL["L3_EXTREME_38M_2RAIL"]
        ops = [["allow_material","allow_topology_upgrade","regauge","add_rail"],
               ["allow_topology_upgrade","regauge"]]
        session = sem.MockSession(dict(options=ops),dict(index="1",comparison="Two changes"))
        result = negotiation.negotiate(case,session,budget=24,max_rounds=1)
        self.assertTrue(result["requires_approval"])
        self.assertFalse(result["approved"])
        self.assertTrue(result["feasible"])
        self.assertEqual(case.owner.gauge_mm,6400)
        self.assertEqual(case.owner.max_rails,2)
        self.assertGreater(result["options"][1]["envelope"]["best_hv"],0)
        with self.assertRaises(ValueError):
            negotiation.hypothetical(case,["reduce_clearance"])

    def test_statistics_and_coverage(self):
        self.assertEqual(p3.paired([1,-1])["p"],1)
        self.assertEqual(p3.paired([1,1,1])["p"],.25)
        self.assertEqual(p3.gp_audit(Memory(VALIDATION).gp)["final"]["n"],19)
        for n,r in p3.negotiation(False).items():
            self.assertTrue(r["feasible"] and r["requires_approval"])
            self.assertFalse(r["original"]["envelope"]["feasible"])
            self.assertLessEqual(r["rounds"],4)

    def test_lf_seals(self):
        with tempfile.TemporaryDirectory(dir=p3.ROOT) as tmp:
            for ext in ("py","md","svg","json","png"):
                f = Path(tmp)/("file."+ext)
                f.write_bytes(b"a\r\nb")
                first = p3.digest(f)
                f.write_bytes(b"a\nb")
                self.assertEqual(first==p3.digest(f),ext!="png")

    def test_full_replay(self):
        cmd = [sys.executable,"-B","-X","utf8",p3.__file__,"--offline"]
        result = subprocess.run(cmd,check=True,capture_output=True)
        self.assertEqual(len(result.stdout.splitlines()),1)
        r = json.loads(result.stdout)
        self.assertEqual((r["status"],r["anchors"],r["batches"],r["pending"]),("PASS",19,4,0))
        self.assertEqual(r["p1_sha256"],p3.p2.P1)
        self.assertEqual(r["p2_sha256"],p3.P2)
        self.assertFalse(r["engineering_release"])


if __name__=="__main__":
    unittest.main()

