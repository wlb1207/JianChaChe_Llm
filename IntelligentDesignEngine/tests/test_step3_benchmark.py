"""Offline-only Step 3 regression tests. No credential, HTTP, solve or queue access."""
from __future__ import annotations

import ctypes
import io
import json
import math
import os
import tempfile
import unittest
from contextlib import ExitStack
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from IntelligentDesignEngine import live_llm_provider as live
from IntelligentDesignEngine import step3_baselines as arms
from IntelligentDesignEngine import step3_benchmark_runner as run
from IntelligentDesignEngine import step3_stats as stats
from IntelligentDesignEngine import _step3_publication as pub
from IntelligentDesignEngine.llm_adapter import StructuredOutputError


def stream(text, model=live.MODEL):
    for fragment in (text[:4], text[4:]):
        yield b"data: " + live.encode(dict(model=model, choices=[dict(delta=dict(content=fragment))])) + b"\n"
    yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n'
    yield b'data: {"choices":[],"usage":{"completion_tokens":5}}\n'
    yield b"data: [DONE]\n"


class StreamingTests(unittest.TestCase):
    def test_dpapi_entropy_and_release(self):
        buf = ctypes.create_string_buffer(b" placeholder ")
        def decrypt(cipher, desc, extra, reserved, prompt, flags, target):
            salt = extra._obj
            self.assertEqual(ctypes.string_at(salt.ptr, salt.length), live.ENTROPY)
            self.assertEqual(flags, 1)
            self.assertIsNone(desc)
            self.assertEqual(ctypes.string_at(cipher._obj.ptr, cipher._obj.length), b"opaque")
            target._obj.ptr = ctypes.addressof(buf)
            target._obj.length = len(buf.value)
            return True
        free = Mock()
        dll = SimpleNamespace(crypt32=SimpleNamespace(CryptUnprotectData=decrypt),
                              kernel32=SimpleNamespace(LocalFree=free))
        with patch.object(ctypes, "windll", dll, create=True):
            self.assertTrue(live._dpapi(b"opaque") == "placeholder")
            self.assertFalse(any(buf.raw))
            free.assert_called_once()
            dll.crypt32.CryptUnprotectData = Mock(return_value=0)
            with self.assertRaises(live.LiveError):
                live._dpapi(b"opaque")

    def test_credential_resolution_order_no_windows_store_reads(self):
        with (patch.dict(os.environ, {live.ENV: " process "}),
              patch.object(live, "_registry", side_effect=["user", "", "machine", "", ""]) as reg,
              patch.object(live, "_dpapi", return_value="local") as dpapi,
              patch.object(Path, "is_file", return_value=True),
              patch.object(Path, "read_bytes", return_value=b"opaque")):
            self.assertTrue(live.resolve_credential() == "process")
            reg.assert_not_called()
            os.environ.pop(live.ENV)
            self.assertTrue(live.resolve_credential() == "user")
            self.assertTrue(live.resolve_credential() == "machine")
            self.assertTrue(live.resolve_credential() == "local")
            self.assertEqual([r.args[0] for r in reg.call_args_list], [True, True, False, True, False])
            dpapi.assert_called_once_with(b"opaque")

    def test_sse_aggregate_usage_and_fences(self):
        obj = live.parse_sse([b": ping\n", b"\n", *stream("\x60\x60\x60json\n{\"值\":1}\n\x60\x60\x60")])
        self.assertEqual(live.strip_fence(obj["raw"]), '{"值":1}')
        self.assertEqual(obj["chunk_count"], 4)
        self.assertEqual(obj["usage"], {"completion_tokens": 5})
        self.assertEqual(obj["finish_reason"], "stop")
        with self.assertRaises(live.LiveError):
            live.parse_sse(list(stream("{}"))[:-1])
        with self.assertRaises(live.LiveError):
            live.parse_sse([b'data: {"error":{ "code": 1 }}'])

    def test_prompt_schema_no_credentials_on_replay(self):
        with tempfile.TemporaryDirectory(dir=live.ROOT) as tmp:
            path = Path(tmp)
            fake = "not-a-real-credential"
            def transport(body, timeout, token):
                self.assertFalse(fake.encode() in body)
                data = json.loads(body)
                self.assertNotIn("response_format", data)
                self.assertTrue(data["stream"])
                self.assertEqual(data["temperature"], .2)
                self.assertEqual(timeout, 180.)
                self.assertIn("[REDACTED_PATH]", data["messages"][1]["content"])
                self.assertIn("[REDACTED_SECRET]", data["messages"][1]["content"])
                return live.parse_sse(stream('\x60\x60\x60json\n{"value":3}\n\x60\x60\x60'))
            schema = arms.closed({"value": {"type": "integer"}})
            message = r"保持 20 kN，C:\Users\Example\data.txt，" + "sk" + "-synthetictext"
            provider = live.StreamingOpenAICompatibleProvider("sample", root=path, transport=transport)
            with patch.object(live, "resolve_credential", return_value=fake):
                self.assertEqual(provider.adapter().extract(message, schema), {"value": 3})
            audit = path/"transcripts"/"sample_01.json"
            self.assertNotIn(fake.encode(), audit.read_bytes())
            with patch.object(live, "resolve_credential", side_effect=AssertionError("credential read")):
                repeat = live.StreamingOpenAICompatibleProvider("sample", root=path, live=False)
                self.assertEqual(repeat.adapter().extract(message, schema), {"value": 3})
                resumed = live.StreamingOpenAICompatibleProvider("sample", root=path, live=True)
                self.assertEqual(resumed.adapter().extract(message, schema), {"value": 3})
            row = run.read_json(audit)
            row["raw"] = "{}"
            audit.write_bytes(live.encode(row))
            with self.assertRaises(live.IntegrityError):
                live.StreamingOpenAICompatibleProvider("sample", root=path, live=False).adapter().extract(message, schema)

    def test_response_format_stripped_and_secondary_validation(self):
        req = live.outbound({"messages": [{"role": "user", "content": "abc"}],
                             "response_format": {"type": "json_schema"}, "stream": False})
        self.assertTrue(req["stream"])
        self.assertNotIn("response_format", req)
        with (tempfile.TemporaryDirectory(dir=live.ROOT) as tmp,
              patch.object(live, "resolve_credential", return_value="placeholder")):
            p = live.StreamingOpenAICompatibleProvider("invalid", root=Path(tmp),
                transport=lambda *args: live.parse_sse(stream('{"value":false}')))
            with self.assertRaises(StructuredOutputError):
                p.adapter().extract("hello", arms.closed({"value": {"type": "integer"}}))
            self.assertEqual(len(p.records), 1)

    def test_only_transient_retry_and_safe_error(self):
        def error(code):
            return HTTPError(live.BASE, code, "protected-message", {}, io.BytesIO(b"private"))
        with (tempfile.TemporaryDirectory(dir=live.ROOT) as tmp, patch.object(live.time, "sleep") as pause,
              patch.object(live, "resolve_credential", return_value="placeholder")):
            path = Path(tmp)/"result.json"
            transport = Mock(side_effect=[error(429), error(503), TimeoutError(), live.parse_sse(stream("{}"))])
            result = live.transmit(live.SMOKE, "trial", path, transport=transport)
            self.assertEqual(len(result["previous_errors"]), 3)
            self.assertEqual([r.args[0] for r in pause.call_args_list], [2, 4, 8])
            transport = Mock(side_effect=error(401))
            with self.assertRaises(live.LiveError) as info:
                live.transmit(live.SMOKE, "next", Path(tmp)/"next.json", transport=transport)
            self.assertEqual(str(info.exception), "HTTP 401 after 1 attempt(s)")
            self.assertEqual(transport.call_count, 1)
            self.assertFalse((Path(tmp)/"next.json").exists())

    def test_secret_echo_and_endpoint_rejected(self):
        with (tempfile.TemporaryDirectory(dir=live.ROOT) as tmp,
              patch.object(live, "resolve_credential", return_value="placeholder")):
            path = Path(tmp)/"blocked.json"
            with self.assertRaises(live.IntegrityError):
                live.transmit(live.SMOKE, "bad", path,
                              transport=lambda *args: live.parse_sse(stream("placeholder")))
            self.assertFalse(path.exists())
            provider = live.StreamingOpenAICompatibleProvider("sample", root=Path(tmp))
            with self.assertRaises(live.LiveError):
                provider.complete(live.SMOKE, base_url="http://invalid.invalid/v1")
        for sample in ["bear" + "er synthetic", "sk" + "-madeup123", "api" + "_key=placeholder"]:
            with self.assertRaises(live.IntegrityError):
                live.check_public(sample.encode())

    def test_child_whitelist(self):
        with patch.dict(os.environ, {live.ENV: "placeholder", "OTHER_SERVICE_TOKEN": "placeholder"}):
            env = run.isolated_env(live.ROOT)
        self.assertNotIn(live.ENV, env)
        self.assertNotIn("OTHER_SERVICE_TOKEN", env)
        self.assertNotIn("placeholder", env.values())
        self.assertEqual(env["ANSYS_SCRATCH"], str(live.ROOT))


class StatisticalTests(unittest.TestCase):
    def test_exact_two_sided(self):
        self.assertEqual(stats.fisher_exact(1, 9, 11, 3), Fraction(41, 14858))
        self.assertAlmostEqual(float(stats.fisher_exact(1, 9, 11, 3)), .00275945618522)
        self.assertEqual(stats.fisher_exact(18, 0, 0, 18), Fraction(2, math.comb(36, 18)))
        self.assertEqual(stats.fisher_exact(0, 6, 0, 6), 1)
        self.assertEqual(stats.mcnemar_exact(0, 0), 1)
        self.assertEqual(stats.mcnemar_exact(3, 9), Fraction(299, 2048))
        self.assertEqual(stats.mcnemar_exact(12, 0), Fraction(1, 2048))
        with self.assertRaises(ValueError):
            stats.fisher_exact(-1, 0, 0, 0)

    def test_wilson_and_sample_sd(self):
        self.assertAlmostEqual(stats.wilson(0, 18)[1], .175879223647)
        self.assertAlmostEqual(stats.wilson(18, 18)[0], .824120776353)
        self.assertAlmostEqual(stats.wilson(5, 10)[0], .236593090513)
        self.assertEqual(stats.mean_std([1, 2, 3]), {"mean": 2., "sd": 1., "n": 3})
        with self.assertRaises(ValueError):
            stats.wilson(0, 0)

    def test_matched_keys_and_task_clustering(self):
        a = [dict(case=c, repeat=r, ok=True) for r in arms.REPS for c in ("a", "b")]
        b = [dict(row, ok=False) for row in reversed(a)]
        p = stats.compare(a, b, "ok")
        self.assertEqual(p["mcnemar"], .03125)
        self.assertEqual(p["task_majority"]["mcnemar"], .5)
        self.assertEqual(p["task_block_signflip_p"], .5)
        with self.assertRaises(ValueError):
            stats.compare(a, b[1:], "ok")
        with self.assertRaises(ValueError):
            stats.compare(a+a[:1], b, "ok")



class OracleTests(unittest.TestCase):
    def test_fixed_mother_template_and_real_l1_success(self):
        with patch.object(arms, "labels", side_effect=AssertionError("label lookup")):
            for case in arms.ALL[:2]:
                route, spec = arms.b0(case)
                self.assertEqual(spec["angle_deg"], 32)
                self.assertEqual(spec["topology"], "standard")
                self.assertTrue(arms.evaluate_one(case, route, spec, "Rule").passed)
            self.assertIsNone(arms.b0(arms.CASES["L4_01"])[1])
            self.assertIsNotNone(arms.b0(arms.CASES["L2_02"])[1])

    def test_real_negotiation_and_reject_altered_offer(self):
        for case in arms.BENCHMARKS[4:6]:
            ref = arms.oracle(case.case_id)
            result, d, choice, records = arms.stage_a(case, "B3", 1)
            self.assertEqual(result.status, arms.NEGOTIATE)
            self.assertTrue(all(arms.negotiation_checks(ref, result.status, choice).values()))
            for damaged in (dict(choice, iis=["material_lock"]), dict(choice, approval_applied=True),
                            dict(choice, gap=-.1), dict(choice, gauge_mm=1)):
                self.assertFalse(all(arms.negotiation_checks(ref, result.status, damaged).values()))

    def test_v180_multimaterial_and_bad_record(self):
        from ansys.mapdl import reader
        selected = run.read_json(run.EVIDENCE)["representatives"]["L2_02"]["skeleton_sha256"]
        native = next(run.SOLVES.glob("L2_02_"+selected[:20]+"_*"))
        path = native/"static11.rst"
        rst = reader.read_binary(str(path))
        mats = run.v180_materials(path, rst)
        self.assertEqual(len(mats), 2)
        self.assertEqual(mats[1]["EX"], 69000.)
        self.assertEqual(mats[2]["EX"], 206000.)
        self.assertAlmostEqual(mats[2]["DENS"], 7.85e-9, places=16)
        table = rst.read_record(rst._geometry_header["ptrMAT"]).copy()
        table[162] = 0
        bad = SimpleNamespace(_geometry_header=rst._geometry_header, read_record=lambda _: table)
        with self.assertRaises(live.IntegrityError):
            run.v180_materials(path, bad)

    def test_solver_guards(self):
        with self.assertRaises(live.IntegrityError):
            run._launch(Path.cwd()/"bad", None, None)
        with self.assertRaises(live.IntegrityError):
            run.SequentialMemoryStore(1, False).lessons(arms.FEASIBLE[-1])
        with patch.object(run, "_launch", side_effect=AssertionError("launch")):
            with self.assertRaises(live.IntegrityError):
                run._folder(arms.FEASIBLE[0], SimpleNamespace(skeleton_sha256="0"*64), None, False)

    def test_scalar_isolation_and_group_energy(self):
        example = arms.CASES["L1_02"]
        r = arms.oracle(example.case_id)
        card = arms.card_for(r, r.screen["reference"], "initial", "seed")
        data = arms.architecture_input(r, {}, card.skeleton.design, card)
        self.assertNotIn("diagnosis", data)
        self.assertNotIn("memory", data)
        self.assertNotIn("SENE", arms.canonical(data))
        sheet = arms.medical_sheet(card)
        self.assertEqual(len(sheet["cases"]), 11)
        self.assertTrue(sheet["critic_gaps"])
        for case in sheet["cases"].values():
            self.assertAlmostEqual(sum(g[0] for g in case["groups"]), 100., places=2)


class PublishedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = run.read_json(run.EVIDENCE)

    def test_offline_parity_zero_network_and_no_solver(self):
        def stop(*args, **kwargs):
            raise AssertionError("offline side effect")
        with ExitStack() as guard:
            for mod, attr in ((live, "resolve_credential"), (live, "transmit"), (live, "_post"),
                              (run, "_launch"), (run, "_archive_cli"), (run.fem, "_launch"),
                              (run, "write_atomic"), (live, "write_atomic")):
                guard.enter_context(patch.object(mod, attr, stop))
            guard.enter_context(patch("socket.create_connection", stop))
            guard.enter_context(patch("socket.socket.connect", stop))
            result = run.finish(live=False)
        self.assertEqual(live.digest(self.d), live.digest(result))

    def test_coverage_and_statistics(self):
        self.assertTrue(run.verify_evidence(self.d))
        self.assertEqual(len(self.d["observations"]), 138)
        self.assertEqual(len(self.d["representatives"]), 6)
        self.assertEqual(self.d["per_phase"]["smoke"]["completed"], 1)
        self.assertEqual(self.d["per_phase"]["B1"]["completed"], 30)
        self.assertEqual(self.d["per_phase"]["B3_A"]["completed"], 36)
        self.assertEqual(self.d["per_phase"]["B2_A"]["completed"], 36)
        self.assertEqual(self.d["statistics"]["arms"]["B3"]["rates"]["lock3"]["n"], 6)
        self.assertEqual(len(self.d["statistics"]["paired"]), 4)
        self.assertIsNone(self.d["statistics"]["arms"]["B0"]["rates"]["exact_parse"])
        self.assertIsNone(self.d["statistics"]["paired"]["B3_vs_B0"]["raw_routing"])
        by_case = self.d["tasks"]
        for row in self.d["observations"]:
            if row["system3"] is not None:
                self.assertEqual(row["judge_sha256"], by_case[row["case"]]["judge_sha256"])
        for pair in self.d["statistics"]["paired"].values():
            for key in stats.SIX:
                self.assertEqual(pair[key]["n"], 18)
                self.assertEqual(pair[key]["task_majority"]["n"], 6)

    def test_controlled_inputs_and_equal_model_budget(self):
        pairs = self.d["input_comparison"]
        self.assertEqual(len(pairs), 18)
        self.assertTrue(all(q["cold_warm_same_input"] for q in pairs))
        self.assertTrue(all(q["b2_cold_same_input"] ==
                            (q["scalar_input_sha256"] == q["cold_common_sha256"]) for q in pairs))
        observations = self.d["observations"]
        contrasts = self.d["statistics"]["sensitivity"]
        limited = contrasts["b3_vs_b2_model_budget"]
        self.assertEqual(limited["1"], self.d["statistics"]["paired"]["B3_vs_B2"]["direct1"])
        for name, side in [("B3", "left"), ("B2", "right")]:
            counts = sum(any(t["passed"] for t in r["direct"][:2]) for r in observations
                         if r["arm"] == name and r.get("direct"))
            self.assertEqual(limited["2"][side], counts)
        later = contrasts["warm_vs_cold_positions_2_to_6"]["direct1"]
        self.assertEqual(later["n"], 15)
        self.assertEqual(later["left"], sum(r["direct1"] for r in observations
                         if r["arm"] == "Warm" and r["case"] != "L1_01"))

    def test_reject_tamper_resealed_score_memory_and_rst(self):
        for field in ("recorded", "score", "transfer", "rst", "input", "telemetry", "envelope"):
            bad = deepcopy(self.d)
            if field == "recorded":
                bad["calls"][0]["latency_ms"] += 1
            elif field == "score":
                bad["statistics"]["arms"]["B3"]["rates"]["system3"]["k"] += 1
            elif field == "envelope":
                batch = next(iter(bad["ansys_batches"].values()))
                batch["cases"]["LC6"]["max_usum_mm"] = 501.
            elif field == "input":
                bad["input_comparison"][0]["warm_entries"] += 1
            elif field == "telemetry":
                bad["per_phase"]["B3_A"]["completed"] += 1
            elif field == "transfer":
                bad["reflective_memory"]["1"][0]["lesson"]["dual_drive"] = None
            else:
                batch = next(iter(bad["ansys_batches"].values()))
                batch["receipt"]["files_sha256"]["static11.rst"] = "0"*64
            if field != "recorded":
                bad.pop("evidence_sha256")
                bad["evidence_sha256"] = live.digest(bad)
            with self.assertRaises(live.IntegrityError):
                run.verify_evidence(bad)

    def test_no_unbound_memory(self):
        for rep in arms.REPS:
            accepted = self.d["reflective_memory"][str(rep)]
            for i, item in enumerate(accepted):
                self.assertTrue(self.d["ansys_batches"][item["skeleton_sha256"]]["passed"])
                self.assertEqual(item["prefix_sha256"], live.digest(accepted[:i]))
                lesson = arms.canonical(item["lesson"])
                self.assertFalse(any(c.case_id in lesson for c in arms.ALL))
                self.assertNotIn("hard_locks", lesson)
                self.assertNotIn("target", lesson)
            rows = [r for r in self.d["observations"] if r["arm"] == "Warm" and r["repeat"] == rep]
            self.assertEqual(rows[0]["memory_count"], 0)
            self.assertEqual([r["case"] for r in rows], [c.case_id for c in arms.FEASIBLE])

    def test_all_json_md_transcripts_and_figures_safe(self):
        paths = [run.EVIDENCE, run.REPORT]
        count = run.scan_artifacts(paths)
        self.assertGreater(count, len(self.d["calls"]))
        for path in (live.ROOT/"transcripts").glob("*.json"):
            row = run.read_json(path)
            self.assertNotIn("headers", row)
            self.assertNotIn("response_format", row["request"])
            self.assertEqual(live.digest(row["request"]), row["request_sha256"])
            self.assertEqual(live.sha(row["raw"].encode()), row["raw_sha256"])
        from PIL import Image
        for name in (pub.FIG1, pub.FIG2):
            svg = (run.DOCS/(name+".svg")).read_bytes()
            live.check_public(svg)
            self.assertGreater(svg.count(b"<text"), 38)
            with Image.open(run.DOCS/(name+".png")) as im:
                self.assertEqual(im.size, (2220, 1980))
                self.assertTrue(all(abs(dpi-300) < .01 for dpi in im.info["dpi"]))

    def test_archived_binaries_match_report(self):
        for batch in self.d["ansys_batches"].values():
            rec = batch["receipt"]
            run.check_receipt(rec, batch["modal"])
            for item in batch["archive"]["files"]:
                path = Path(rec["root"])/rec["case_id"]/item["file"]
                if item.get("pending"):
                    self.assertEqual(run.fem.file_sha(path), item["sha256"])
                else:
                    self.assertEqual(run._archive_record(path), item)
            with self.assertRaises(live.IntegrityError):
                run.check_receipt(dict(rec, max_force_residual_n=.01), batch["modal"])


if __name__ == "__main__":
    unittest.main()

