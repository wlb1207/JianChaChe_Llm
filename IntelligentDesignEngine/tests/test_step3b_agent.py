"""Offline acceptance. No credential lookup, transport or external solver required."""
import base64
import io
import json
import math
import subprocess
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from jsonschema import ValidationError

from IntelligentDesignEngine import ROOT, skeleton_model as sm, triad_closed_loop as triad
from IntelligentDesignEngine import live_llm_provider as ll, step3b_physics as p
from IntelligentDesignEngine.bridgecar_bench_spec import BENCHMARKS
from IntelligentDesignEngine.llm_adapter import DeterministicMockProvider, ModelAgnosticLlmAdapter
from IntelligentDesignEngine.normative_hierarchy import Tier
from IntelligentDesignEngine.step3b_blind_bench import (
    BLIND, FROZEN_SHA256, blind_digest, compare_routes, direct_prompt, preference_contracts)
from IntelligentDesignEngine.step3b_causal_reflexion import CausalMemory, ROOTS, dominant
from IntelligentDesignEngine.step3b_react_agent import EVENTS, ToolAgent, VALIDATOR, delivery_route
from IntelligentDesignEngine.step3b_runner import check_safe, double_smoke, paired_statistics, trial, run_case
from IntelligentDesignEngine.step3b_tools import EngineeringTools
from IntelligentDesignEngine.step3b_visual_critic import (
    visual_review, vision_payload, vision_status, reference_images)

GOOD = dict(sections=dict(upper_chord=[100,100,6],lower_chord=[100,100,6]),
            plate_mm=5,dual_drive=True,wheel_count=8,sway_bracing="combined")


@lru_cache(None)
def compiled(index):
    return p.compile_case(BENCHMARKS[index])


def command(action, **kwargs):
    return dict(thought="核对设计边界",action=action,arguments=kwargs)


def submit(spec):
    return command("submit_verified_proposal",spec=spec,rationale="核对刚度和轮压",targets=["刚度"])


def adapter(*commands):
    return ModelAgnosticLlmAdapter(model="offline",base_url="offline",output_mode="prompt",
        max_retries=0,provider=DeterministicMockProvider(commands))


def fake_sse(content):
    return dict(raw=ll.encode(content).decode(),finish_reason="stop",response_model=ll.MODEL,chunk_count=3)


class TestPhysics(unittest.TestCase):
    def test_all_routes_and_272(self):
        self.assertEqual(len(p.knowledge().records),272)
        for i, case in enumerate(BENCHMARKS):
            self.assertEqual(compiled(i).status,case.expected_status)

    def test_paired_baselines(self):
        text = "国标要求悬臂静挠度 L'/400，企业内控要求悬臂静挠度 L'/450，业主合同要求悬臂静挠度 L'/500"
        res = p.compile_contract_v3b("额定载荷20 kN，"+text, BENCHMARKS[0].envelope())
        self.assertEqual(res.status,"CONTRACT_READY")
        self.assertEqual([(c.tier,c.request) for c in res.receipt.clauses],
                         [(Tier.NATIONAL,False),(Tier.ENTERPRISE,False),(Tier.OWNER,True)])
        rule = res.receipt.decisions["cantilever_divisor"]
        self.assertEqual((rule.governing_tier,rule.governing_value),(Tier.OWNER,500))
        self.assertTrue(any(v.get("value")==450 for v in rule.overridden_clauses))

    def test_relaxation_blocked(self):
        for verb in ("改按","放宽至","替代","沿用历史案例降至"):
            res = p.compile_contract_v3b("额定载荷20 kN，业主要求悬臂 L'/500，企业"+verb+" L'/350",
                                        BENCHMARKS[0].envelope())
            self.assertEqual(res.status,"CONFLICT_ILLEGAL_RELAXATION")

    def test_width_classification(self):
        t = EngineeringTools(compiled(6))
        for b in (160,180):
            v = t.check_geometry_clearance(dict(portal_frame=[b,b,8]))
            self.assertEqual([r["code"] for r in v["violations"]],["portal_passage_width_exceeded"])
            self.assertIn("160",v["violations"][0]["message"])
        self.assertEqual(t.check_geometry_clearance(dict(tower=[150,150,8]))["violations"][0]["code"],
                         "tower_width_exceeded")

    def test_clearance_static_dynamic_and_guard(self):
        t = EngineeringTools(compiled(6))
        sk = sm.build_skeleton(t.contract,GOOD)
        self.assertEqual(t.check_geometry_clearance(GOOD)["shoulder_portal_clearance"],153.)
        audit = p.audit_clearance_v3b(sk)
        self.assertEqual(audit["shoulder_portal_clearance"],153.)
        z = {r["zone"]:r for r in audit["zones"]}
        self.assertIn("guardrail",z)
        u = np.zeros((len(sk.nodes),3))
        u[z["portal_frame"]["node"]-1,1] = 4.
        raw = {"LC10":dict(displacement=u,metrics=dict(max_usum_mm=4.))}
        a = p.audit_clearance_v3b(sk,raw)
        self.assertEqual(a["shoulder_portal_clearance"],149.)
        self.assertEqual(a["violations"][0]["code"],"shoulder_portal_clearance")
        self.assertIn("bridge_crossing_clearance",[e["code"] for e in
                      p.audit_clearance_v3b(sk,raw,minimum_mm=500)["violations"]])

    def test_local_pipe_separates_from_only_intersecting_stay(self):
        t = EngineeringTools(compiled(2))
        v = t.check_geometry_clearance(GOOD)
        self.assertAlmostEqual(v["shoulder_portal_clearance"],149.517013,places=5)
        self.assertEqual(v["violations"][0]["code"],"shoulder_portal_clearance")
        self.assertTrue(t.check_geometry_clearance(dict(GOOD,sway_bracing="cross_frames"))["passed"])

    def test_mixed_membrane(self):
        t = EngineeringTools(compiled(6))
        sk = sm.build_skeleton(t.contract,GOOD)
        xyz = np.array([n.xyz for n in sk.nodes])
        other = replace(sk,plates=sk.plates[:-1]+(replace(sk.plates[-1],material="6061-T6"),))
        _, k, stress = p.membrane_v3b(sk,xyz)
        _, m, new = p.membrane_v3b(other,xyz)
        np.testing.assert_allclose(k[:-1],m[:-1])
        self.assertLess(np.linalg.norm(m[-1]),.5*np.linalg.norm(k[-1]))
        self.assertFalse(np.allclose(stress[:,-1],new[:,-1]))
        raw, modal = p.screen_frame_v3b(other,t.data,p.inventory(other))
        self.assertEqual(len(raw),11)
        self.assertGreater(modal["f1_hz"],0)

    def test_lc10_book_deck_and_sensitivity(self):
        for index in (0,2):
            t = EngineeringTools(compiled(index))
            sk,r,_ = t.evaluate(dict(GOOD,sway_bracing="cross_frames"))
            model,_,details = p.build_ansys_v3b(sk,t.contract)
            self.assertEqual(details["lc10_floor_pct"],0)
            self.assertAlmostEqual(r.cases["LC10"]["slope_rad"],model.loads[9]["slope_rad"])
            self.assertAlmostEqual(r.whole_vehicle["checked_crossfall_pct"],t.data["crossfall_pct"])
            aux = r.whole_vehicle["lc10_sensitivity_3pct"]
            self.assertAlmostEqual(aux["checked_crossfall_pct"],3)
            if not index:
                self.assertLess(aux["kq"],r.whole_vehicle["kq"])

    def test_p17_conservation_deck_and_replay_guard(self):
        t = EngineeringTools(compiled(6))
        sk = sm.build_skeleton(t.contract,GOOD)
        mass = p.p17_mass(sk)
        self.assertAlmostEqual(sum(mass.values()),609.136,places=9)
        for sign in (1,-1):
            self.assertGreater(sum(v for i,v in mass.items() if sk.node(i).x_mm*sign>0),200)
        plain,old,_ = p.build_ansys_v3b(sk,t.contract)
        model,deck,meta = p.build_ansys_v3b(sk,t.contract,p17=True)
        self.assertEqual(meta["tread_counts"],[26,31])
        self.assertEqual(deck.count(b"\nREAL,")-old.count(b"\nREAL,"),len(mass))
        self.assertAlmostEqual(plain.loads[0]["applied"][1]-model.loads[0]["applied"][1],
                               609.136*p.loads.G,places=6)
        with self.assertRaises((RuntimeError,ValueError)):
            p.replay_ansys_v3b(sk,t.contract,ROOT,p17=True)

    def test_mechanisms_and_steel(self):
        reports = {}
        for i in (0,6):
            sk,r,o = EngineeringTools(compiled(i)).evaluate(GOOD)
            self.assertTrue(o["passed"])
            self.assertNotIn("aluminum_checked",r.whole_vehicle["joints"])
            self.assertIn("face_plastification",r.whole_vehicle["joints"]["peak_by_mode"])
            reports[str(i)] = r
        m = p.summarize_mechanisms(reports)
        self.assertAlmostEqual(sum(m["transitions"][0]["delta_pct_points"].values()),0,places=6)

    def test_aluminum_proposal(self):
        t = EngineeringTools(compiled(4))
        sec = dict(upper_chord=[80,100,6],lower_chord=[60,60,5],vertical_web=[35,35,4],
                   diag_web=[40,40,4],tower=[40,40,4],transverse_tie=[60,100,5],guardrail=[35,35,4])
        spec = dict(sections=sec,sway_bracing="combined",dual_drive=True,wheel_count=6,
                    plate_mm=8,counterweight=dict(mass_kg=838,x_mm=0))
        obs = t.probe_relaxation(["material","wheel_count"],dict(value=["6061-T6",6],spec=spec))
        self.assertTrue(obs["passed"],obs["violations"][:2])
        self.assertIn("GB50429_ALUMINUM_JOINT_DETAIL_REVIEW",obs["advisories"])
        proposed = t.proposed_context(obs["changes"])
        sk,r,verified = proposed.evaluate(spec)
        self.assertEqual(verified["metrics"],obs["metrics"])
        self.assertTrue(r.whole_vehicle["joints"]["aluminum_checked"])
        self.assertEqual(sk.design["depth_mm"],1600)
        self.assertGreaterEqual(obs["metrics"]["kq"],1.5)
        self.assertLess(obs["metrics"]["lc10_sensitivity_3pct"]["kq"],1.5)
        self.assertEqual(t.data["hard_locks"]["material"],"Q355B")
        self.assertFalse(t.probe_relaxation("rail_gauge",6000)["passed"])
        self.assertFalse(t.probe_relaxation("min_kq",1)["passed"])

    def test_gauge_proposal(self):
        t = EngineeringTools(compiled(5))
        spec = dict(sections=dict(upper_chord=[80,100,5],lower_chord=[80,100,5],guardrail=[30,30,3],
                     tower=[50,50,4],vertical_web=[40,40,4],diag_web=[40,40,4]),
                     dual_drive=True,wheel_count=6,plate_mm=5,sway_bracing="cross_frames")
        cmd = command("probe_relaxation",constraint_key="rail_gauge",candidate_value=dict(value=5700,spec=spec))
        result=ToolAgent(adapter(cmd),t).run_negotiation()
        self.assertEqual(result["pending"]["status"],"PENDING_APPROVAL")
        self.assertIsNone(result["delivery_route"])
        self.assertEqual(result["steps"],1)
        obs = t.probe_relaxation("rail_gauge",dict(value=5700,spec=spec))
        self.assertTrue(obs["passed"],obs["violations"][:2])
        self.assertEqual(obs["metrics"]["wind_arm_m"],2.6)
        self.assertEqual(obs["metrics"]["wheel_factor"],1.15)
        self.assertIn("改造",obs["question"])
        self.assertTrue(obs["requires_approval"])
        probe = command("probe_relaxation",constraint_key="rail_gauge",candidate_value=dict(value=5700,spec=spec))
        agent = ToolAgent(adapter(submit(spec)),t)
        with self.assertRaises(ValueError):
            agent.resume_approved(probe,{"rail_gauge":5800})
        self.assertTrue(agent.resume_approved(probe,{"rail_gauge":5700})["passed"])
        self.assertEqual(t.data["hard_locks"]["rail_gauge_mm"],2700)
        self.assertEqual(t.proposed_context(obs["changes"]).run_fast_diagnosis(spec)["metrics"],obs["metrics"])


class TestAgent(unittest.TestCase):
    def setUp(self):
        self.t = EngineeringTools(compiled(6))
        block = patch.object(triad.DeterministicFallbackTuner,"__init__",side_effect=AssertionError("fallback"))
        block.start()
        self.addCleanup(block.stop)

    def test_schema_recovery(self):
        model=adapter({"action":"bogus"},submit(GOOD))
        row=ToolAgent(model,self.t).run()
        self.assertTrue(row["passed"])
        self.assertEqual((row["steps"],row["submissions"]),(2,1))
        self.assertEqual(row["agent_trace"][0]["action"],"schema_error")
        with self.assertRaises(ValueError):
            ToolAgent(model,self.t).run_negotiation()

    def test_negative_control(self):
        from IntelligentDesignEngine.step3b_visual_critic import geometric_review,negative_control
        sk=sm.build_skeleton(self.t.contract,GOOD)
        broken=negative_control(sk)
        self.assertNotEqual(sk.skeleton_sha256,broken.skeleton_sha256)
        self.assertFalse(any(geometric_review(broken)["checks"].values()))
        self.assertTrue(geometric_review(sk)["passed"])

    def test_tools_readonly(self):
        t = self.t
        saved = deepcopy((GOOD,t.locks,t.data))
        cat = t.query_catalog("Q355B","portal_frame")
        self.assertTrue(all(all(type(x) is int for x in s) and s[0]<160 for s in cat["sections"]))
        cat["locks"].clear()
        self.assertFalse(t.check_geometry_clearance(dict(tower=[60.5,60,5]))["passed"])
        self.assertFalse(t.check_geometry_clearance(dict(tower=[61,61,5]))["passed"])
        d = t.run_fast_diagnosis(GOOD)
        self.assertEqual(len(d["sentences"]),5)
        self.assertEqual((len(d["objectives"]),d["cases"]),(7,11))
        self.assertEqual(t.submit_verified_proposal(GOOD,"核验",["轮压"])["metrics"],d["metrics"])
        self.assertFalse(t.probe_relaxation("wheel_limit_kn",500)["passed"])
        self.assertNotIn(BENCHMARKS[6].case_id,json.dumps([d,cat]))
        self.assertEqual((GOOD,t.locks,t.data),saved)

    def test_memory_rechecks_and_filters(self):
        store = CausalMemory()
        failed = dict(GOOD,plate_mm=4)
        self.assertFalse(store.learn(self.t,GOOD,failed))
        self.assertTrue(store.learn(self.t,failed,GOOD))
        notes = store.retrieve(self.t.run_fast_diagnosis(failed))
        self.assertIn("板厚增加",notes[0]["prescription"])
        self.assertNotRegex(json.dumps(notes),r"\d+\.\d+")
        self.assertFalse(store.retrieve(self.t.run_fast_diagnosis(GOOD)))
        for tag in ROOTS-{"stress"}:
            item = dict(violations=[dict(code=tag)])
            self.assertEqual(dominant(item),tag)
            self.assertFalse(store.retrieve(item))

    def test_warm_injects_only_after_diagnosis(self):
        memory = CausalMemory()
        bad = dict(GOOD,plate_mm=4)
        cmds = [command("run_fast_diagnosis",spec=bad),submit(GOOD)]
        for warm in (False,True):
            model = adapter(*cmds)
            self.assertTrue(ToolAgent(model,self.t,memory).run()["passed"])
            prompts = [req["messages"][-1]["content"] for req in model.provider.requests]
            self.assertNotIn("板厚增加",prompts[0])
            self.assertEqual("板厚增加" in prompts[1],warm)

    def test_react_and_ndjson(self):
        events = []
        commands = [command("query_catalog",material="Q355B",group="upper_chord"),
                    command("check_geometry_clearance",spec=GOOD),
                    command("probe_relaxation",constraint_key="wheel_count",candidate_value=8),
                    command("run_fast_diagnosis",spec=GOOD),submit(GOOD)]
        r = ToolAgent(adapter(*commands),self.t,callback=events.append).run()
        self.assertTrue(r["passed"])
        self.assertEqual(r["attribution"],"B4-PureAgent")
        self.assertEqual(len(r["agent_trace"]),5)
        self.assertEqual({json.loads(e)["event"] for e in events},set(EVENTS))
        self.assertTrue(all(e.count("\n")==1 for e in events))
        self.assertEqual(r["delivery_route"]["tier"],"TIER_2_CADQUERY_STEP")
        self.assertEqual(r["delivery_route"]["color"],"#C2CDD8")
        self.assertEqual(r["delivery_route"]["assembly"]["skeleton_sha256"],
                         r["agent_trace"][-1]["observation"]["skeleton_sha256"])
        check_safe(r)

    def test_mother(self):
        sk = sm.build_skeleton(compiled(0).contract,GOOD)
        route = delivery_route(sk)
        self.assertEqual(route["tier"],"TIER_1_SW_8DOMAIN")
        self.assertEqual(len(route["domains"]),8)
        self.assertEqual(route["domains"]["G1_G2_EXISTING"]["upper_chord"]["cavity"]["D4@草图2"],88)
        self.assertFalse(route["cad_verified"])

    def test_budget_and_schema(self):
        for cmd in (command("execute",path="x"),dict(submit(GOOD),extra=True),
                    submit({"depth_mm":1200}),command("query_catalog",material="Q355B")):
            with self.assertRaises(ValidationError):
                VALIDATOR.validate(cmd)
        for cmd,n in [(submit(dict(sections=dict(portal_frame=[160,160,8]))),3),
                      (command("query_catalog",material="Q355B",group="tower"),8)]:
            r = ToolAgent(adapter(*[cmd]*9),self.t).run()
            self.assertFalse(r["passed"])
            self.assertEqual(r["steps"],n)
            self.assertIsNone(r["delivery_route"])

    def test_lock_and_resolve_both_directions(self):
        for locks in (dict(upper_chord=[100,100,6]),dict(materials={"tower":"6061-T6"}),
                      dict(upper_chord=[100,100,6],materials={"tower":"6061-T6"})):
            proposal = triad._apply(sm.design_spec(self.t.contract,GOOD),triad._locks(locks))
            t = self.t.with_locks(locks)
            self.assertFalse(t.check_geometry_clearance({})["passed"])
            result = ToolAgent(adapter(submit(proposal)),self.t).resolve(locks,{})
            self.assertTrue(result["passed"])
            for k,v in triad._locks(locks).items():
                self.assertEqual(triad._get(result["delivery_route"]["design"],k),v)
        with self.assertRaises(ValueError):
            EngineeringTools(compiled(0)).with_locks(dict(materials={"tower":"6061-T6"}))

    def test_blind_solvability_and_fair_prompt(self):
        self.assertEqual(blind_digest(),FROZEN_SHA256)
        for case in BLIND:
            c = p.compile_case(case)
            self.assertEqual(c.status,"CONTRACT_READY")
            self.assertNotIn(case.case_id,direct_prompt(case))
            self.assertIn(case.task,direct_prompt(case))
            t = EngineeringTools(c)
            witness = deepcopy(GOOD)
            witness["sections"].update(guardrail=[40,40,4],transverse_tie=[60,80,5])
            witness.update(materials=dict(tower="6061-T6",guardrail="6061-T6"))
            self.assertTrue(t.check_geometry_clearance(witness)["passed"])
            o = t.run_fast_diagnosis(witness)
            self.assertTrue(o["passed"],o["violations"][:2])

    def test_preferences_routes_and_stats(self):
        contracts = [c.contract.to_dict() for c in preference_contracts().values()]
        self.assertEqual(len({ll.digest(c["section"]) for c in contracts}),1)
        self.assertEqual(len({ll.digest(c["objective_weights"]) for c in contracts}),3)
        routes = [self.t.run_fast_diagnosis(dict(GOOD,plate_mm=i)) for i in (4,5)]
        decision = compare_routes(routes,contracts[0]["objective_weights"])
        self.assertEqual(decision["recommended"],routes[1]["skeleton_sha256"])
        stats = paired_statistics([(True,False)]*5+[(False,False)])
        self.assertAlmostEqual(stats["mcnemar"],.0625)
        self.assertAlmostEqual(stats["fisher"],12/792)
        self.assertEqual(stats["ci95"][1][0],0)

    def test_visual_fallback(self):
        sk = sm.build_skeleton(self.t.contract,GOOD)
        self.assertTrue(visual_review(sk)["passed"])
        broken = replace(sk,members=tuple(m for m in sk.members if m.zone!="tower_post_left"))
        self.assertFalse(visual_review(broken)["passed"])
        self.assertFalse(vision_status(fake_sse(dict(colors=["blue","green","yellow","red"]))))
        self.assertTrue(all(path.is_file() for path in reference_images()))

    def test_safety_and_two_calls(self):
        for value in ("x"+":"+chr(92)+"private","sk-"+"example"*3,"/"+"home"+"/"+"secret"):
            with self.assertRaises(ll.IntegrityError):
                check_safe(dict(note=value))
        with self.assertRaises(ll.IntegrityError):
            check_safe(dict(engineering_release=True))
        calls = []
        def transport(body, timeout, token):
            req = ll.strict_loads(body.decode())
            self.assertIs(req["stream"],True)
            calls.append(req["model"])
            if len(calls)==1:
                return fake_sse(command("query_catalog",material="Q355B",group="upper_chord"))
            img = req["messages"][0]["content"][1]["image_url"]["url"]
            with Image.open(io.BytesIO(base64.b64decode(img.split(",")[1]))) as pic:
                self.assertEqual(pic.size,(128,32))
            return fake_sse(dict(colors=["blue","red","green","yellow"]))
        with tempfile.TemporaryDirectory() as tmp, patch.object(ll,"resolve_credential",return_value="unit-only-sentinel"):
            folder = Path(tmp)
            r = double_smoke(root=folder,live=True,transport=transport)
            self.assertEqual(calls,[ll.MODEL,ll.MODEL])
            self.assertTrue(r["image_url"])
            self.assertEqual(double_smoke(root=folder,live=True,transport=transport)["calls"],0)
            record = folder/"transcripts"/"smoke_text.json"
            self.assertNotIn(b"unit-only-sentinel",record.read_bytes())
            record.write_bytes(record.read_bytes()+b" ")
            with self.assertRaises(ll.IntegrityError):
                double_smoke(root=folder)
            self.assertEqual(len(calls),2)

    def test_agent_transcript_replay(self):
        def transport(body,timeout,token):
            return fake_sse(submit(GOOD))
        with tempfile.TemporaryDirectory() as tmp, patch.object(ll,"resolve_credential",return_value="unit-only-sentinel"), \
                patch.object(ll,"_post",side_effect=transport) as mock:
            args = dict(compiled=compiled(0),prefix="unit",root=Path(tmp))
            a = trial(**args,live=True)
            self.assertEqual(a,trial(**args))
            self.assertTrue(a["passed"])
            self.assertEqual(mock.call_count,1)

    def test_direct_protocol_one_request_and_readonly_replay(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ll,"resolve_credential",return_value="unit-only-sentinel"), \
                patch.object(ll,"_post",return_value=fake_sse(submit(GOOD)["arguments"])) as fake:
            result = run_case("L1_01","B1-Direct",1,live=True,root=Path(tmp))
            self.assertTrue(result["observation"]["passed"])
            self.assertEqual(result,run_case("L1_01","B1-Direct",1,root=Path(tmp)))
            self.assertEqual(fake.call_count,1)
            self.assertNotIn("L1_01",fake.call_args.args[0].decode())

    def test_followup_attempt_is_spent_even_on_failure(self):
        from IntelligentDesignEngine import step3b_runner as runner
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner,"SUP_TX",Path(tmp)), \
                patch.object(ll,"resolve_credential",return_value="unit-only-sentinel"), \
                patch.object(ll,"_post",side_effect=TimeoutError()) as post:
            for live in (True,True,False):
                row=runner._single_attempt("rail",8,runner.TEXT,live)
                self.assertEqual(row["error"],"transport_error")
            self.assertEqual(post.call_count,1)
            with self.assertRaises(ValueError):
                runner._single_attempt("rail",9,runner.TEXT,True)
            with self.assertRaises(ll.IntegrityError):
                runner._single_attempt("rail",8,dict(runner.TEXT,temperature=.4),True)
            self.assertEqual(post.call_count,1)

    def test_followup_unfinished_attempt_stays_reserved(self):
        from IntelligentDesignEngine import step3b_runner as runner
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner,"SUP_TX",Path(tmp)), \
                patch.object(ll,"transmit",side_effect=AssertionError("network")) as tx:
            (Path(tmp)/"supplement_rail_01.attempt").write_bytes(b"{}")
            with self.assertRaises(ll.IntegrityError):
                runner._single_attempt("rail",1,runner.TEXT,True)
            tx.assert_not_called()

    def test_bad_transmission_does_not_retry(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ll,"resolve_credential",return_value="unit-only-sentinel"), \
                patch.object(ll,"_post",side_effect=TimeoutError()) as post:
            result = double_smoke(live=True,root=Path(tmp))
            self.assertEqual(post.call_count,2)
            self.assertFalse(result["image_url"])
            self.assertEqual(result["vision_mode"],"geometric_topology")
            self.assertEqual(double_smoke(root=Path(tmp))["calls"],0)

    def test_report_tampering_and_cache_copy(self):
        original = self.t.run_fast_diagnosis(GOOD)
        original["metrics"]["kq"] = 0
        self.assertGreater(self.t.run_fast_diagnosis(GOOD)["metrics"]["kq"],1.5)
        sk,r,_ = self.t.evaluate(GOOD)
        r.whole_vehicle["kq"] = 0
        with self.assertRaises(ValueError):
            p.review_v3b(sk,r,self.t.contract,self.t.receipt)

    def test_protected_baseline(self):
        def git(*args):
            return subprocess.check_output(["git",*args],cwd=ROOT).strip()
        git("merge-base","--is-ancestor","532fb00edb163f08f814149403c4a5835a1caed3","HEAD")
        self.assertFalse(git("diff","--stat","HEAD"))


if __name__ == "__main__":
    unittest.main()

