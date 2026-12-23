"""Offline invariants. Neither identifiers nor expected answers reach the compiler."""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
import tempfile
import unittest
from collections import Counter
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import Any
from unittest.mock import patch
from xml.etree import ElementTree

from jsonschema import ValidationError
from PIL import Image

from IntelligentDesignEngine import EXAMPLES, ROOT
from IntelligentDesignEngine._negotiation import minimal_cores
from IntelligentDesignEngine._physics import OBJECTIVES, legacy_module
from IntelligentDesignEngine.bridgecar_bench_spec import BENCHMARKS, PROBES
from IntelligentDesignEngine.contract_and_negotiation import (
    CLARIFY, NEGOTIATE, READY, DesignContract, compile_contract, offline_adapter)
from IntelligentDesignEngine.contract_schema import validate_contract
from IntelligentDesignEngine.llm_adapter import (
    DeterministicMockProvider, ModelAgnosticLlmAdapter, OpenAICompatibleProvider,
    StructuredOutputError, sanitize_outbound_text)
from IntelligentDesignEngine.normative_hierarchy import (
    BADGES, BAND, COUNTS, ILLEGAL, Clause, KnowledgeBase, NormativeHierarchy, Tier)
from IntelligentDesignEngine.section_geometry_parser import (
    CLASH, INCOMPLETE, OOD, TIER_1, TIER_2, TIER_3, ImageOverlayConfirmation,
    clearance_bound, parse_section, regauge_section, screen_section)

Json = dict[str, Any]
KB = KnowledgeBase.load()
RULES = NormativeHierarchy(KB)
BASIC = BENCHMARKS[0].envelope()
SCHEMA = {"type": "object", "properties": {"n": {"type": "number", "minimum": 0}},
          "required": ["n"], "additionalProperties": False}


class AdapterTests(unittest.TestCase):
    def test_protocol_replay_retries_and_omitted_fields(self) -> None:
        mock = DeterministicMockProvider(['{"n":2,"extra":0}', {"n": 3}])
        adapter = ModelAgnosticLlmAdapter(provider=mock, model="config.A", base_url="mock://offline",
                                          api_key_env="UNUSED_VARIABLE", max_tokens=87)
        with patch("os.environ.get", side_effect=AssertionError("unexpected credential access")):
            self.assertEqual(adapter.extract("输入", SCHEMA), {"n": 3})
        self.assertEqual(len(mock.requests), 2)
        self.assertEqual(len(mock.requests[0]["messages"]), 2)
        self.assertEqual(len(mock.requests[1]["messages"]), 3)
        request = mock.requests[0]
        self.assertEqual(request["max_completion_tokens"], 87)
        self.assertIs(request["response_format"]["json_schema"]["strict"], True)
        for k in ("api_key_env", "temperature", "max_tokens", "reasoning_effort"):
            self.assertNotIn(k, request)

    def test_compatible_parameters(self) -> None:
        for mode in ("json_schema", "json_object", "prompt"):
            mock = DeterministicMockProvider([{"n": 1}])
            adapter = ModelAgnosticLlmAdapter(provider=mock, model="config.B", base_url="mock://local",
                output_mode=mode, token_parameter="max_tokens", max_tokens=88, temperature=0, reasoning_effort="low")
            self.assertEqual(adapter.extract("输入", SCHEMA)["n"], 1)
            request = mock.requests[0]
            self.assertNotIn("max_completion_tokens", request)
            self.assertEqual(request["max_tokens"], 88)
            self.assertEqual(request["temperature"], 0)
            self.assertEqual(request["reasoning_effort"], "low")
            self.assertEqual("response_format" in request, mode != "prompt")

    def test_no_ambiguous_or_incomplete_json(self) -> None:
        for value in ('{"n":-1}', '{"n":true}', '{"n":1,"n":0}', '{"n":1e999}', '{"n":NaN}',
                      '{"n":1} extra', '[]', '{"n": "2"}', '~~~json\n{"n":1}\n~~~',
                      {"choices": [{"finish_reason": "length", "message": {"content": '{"n":1}'}}]}):
            mock = DeterministicMockProvider([value])
            adapter = ModelAgnosticLlmAdapter(provider=mock, base_url="mock://local", model="x", max_retries=0)
            with self.assertRaises(StructuredOutputError):
                adapter.extract("输入", SCHEMA)
            self.assertEqual(len(mock.requests), 1)

    def test_no_remote_ref_and_no_invalid_config(self) -> None:
        with self.assertRaises(ValueError):
            offline_adapter().extract("输入", {"$ref": "https://invalid.example/remote"})
        for opts in ({"max_retries": -1}, {"timeout_s": math.inf}, {"temperature": 3}, {"max_tokens": True}):
            with self.assertRaises(ValueError):
                replace(offline_adapter(), **opts)


class OutboundPrivacyTests(unittest.TestCase):
    engineering = ("净高 1,800 mm，载荷 15.50 kN，设计应力 235 MPa，基频 1.5–3.0 Hz，"
                   "总质量 6123.4 kg，截面 70×70×5 / 70x70x5，GB/T 3811 和 JT/T 1430。")

    def test_chinese_local_paths_and_unicode_boundaries(self) -> None:
        for path in (r"E:\反力架\原始模型\端塔.sldasm", "D:/工程 2/项目甲/车架.step",
                     r"\\内网\共享目录\设计 A\图纸 2026.step", "/Users/user/Documents/桥梁.pdf",
                     "/home/user/设计/主桁", r"C:\Program Files (x86)\工具\分析.exe",
                     r"\\?\E:\旧版\文件.txt"):
            with self.subTest(path=path):
                self.assertEqual(sanitize_outbound_text("文件"+path+"，"+self.engineering),
                                 "文件[REDACTED_PATH]，"+self.engineering)
        self.assertEqual(sanitize_outbound_text(r'"C:\temp\new\file" "/Users/person/My Data"'),
                         '"[REDACTED_PATH]" "[REDACTED_PATH]"')
        self.assertEqual(sanitize_outbound_text(r"E:/file.step跨度1800 mm"), "[REDACTED_PATH]跨度1800 mm")
        self.assertEqual(sanitize_outbound_text("E:/甲 12 kN /home/me/文档 70×70×5 GB/T 3811"),
                         "[REDACTED_PATH] 12 kN [REDACTED_PATH] 70×70×5 GB/T 3811")

    def test_path_punctuation_and_compound_units(self) -> None:
        for path in (r"E:\甲（受控）\图纸\检查车.step", r"E:\Users\样本[1]\检查车.step",
                     r"\\server\共享 目录\项目 2026.step", "E:/工程 2/模型.json"):
            prompt = path+" 1.35m/2 0.005 kN/mm 1e-2 MPa "+self.engineering
            self.assertEqual(sanitize_outbound_text(prompt), prompt.replace(path, "[REDACTED_PATH]"))
        for name in (r"\\server\项目 资料", "/home/operator/Private Projects", r"D:\业务\项目甲 2026"):
            self.assertEqual(sanitize_outbound_text(name+" 1.5–3.0 Hz"), "[REDACTED_PATH] 1.5–3.0 Hz")
        self.assertEqual(sanitize_outbound_text("联系 张三@example.invalid，12.5 kN"),
                         "联系 [REDACTED_EMAIL]，12.5 kN")

    def test_project_secret_email_custom_and_idempotence(self) -> None:
        synthetic = "sk" + "-" + "example_credential-for-test"
        text = ("三六重工 反力架 工程[甲]+ team.X team.X2 用户+tag@example.invalid "
                "QA+fixture@example.invalid Bearer " + synthetic + " " + synthetic + " bEaReR aa.ab+/==")
        terms = ("team.X", "team.X2", "工程[甲]+", "project", "path")
        clean = sanitize_outbound_text(text, terms)
        self.assertEqual(clean.count("[REDACTED_PROJECT]"), 5)
        self.assertEqual(clean.count("[REDACTED_SECRET]"), 3)
        self.assertEqual(clean.count("[REDACTED_EMAIL]"), 2)
        self.assertNotIn("example.invalid", clean)
        self.assertNotIn(synthetic, clean)
        self.assertEqual(sanitize_outbound_text(clean, terms), clean)
        self.assertEqual(sanitize_outbound_text("TeamAX TASK-1 标准"), "TeamAX TASK-1 标准")

    def test_engineering_and_json_schema_preserved(self) -> None:
        schema = copy.deepcopy(SCHEMA)
        schema["properties"]["n"]["description"] = self.engineering
        schema["properties"]["section"] = {"type": "string", "pattern": r"^\d+x\d+x\d+$"}
        for text in [self.engineering, json.dumps(schema, ensure_ascii=False), json.dumps(schema),
                     "钢 Q355B，6061-T6，X=-2450 mm，P16/P17，12.5 kN/m²，1e-3 MPa，SENE + ETABLE"]:
            self.assertEqual(sanitize_outbound_text(text), text)
        obj = {"drawing": r"E:\反力架\工程 1\竣工图.step", "owner": "三六重工",
               "source": r"\\server\share\document", "value": 1750.0, "schema": schema}
        original = json.dumps(obj, ensure_ascii=True)
        expected = dict(obj, drawing="[REDACTED_PATH]", owner="[REDACTED_PROJECT]", source="[REDACTED_PATH]")
        self.assertEqual(json.loads(sanitize_outbound_text(original)), expected)
        self.assertEqual(sanitize_outbound_text('{"反力架":"三六重工","mm":20.000}'),
                         '{"反力架":"[REDACTED_PROJECT]","mm":20.000}')

    def test_json_escaped_unicode_next_to_path_and_pattern(self) -> None:
        for ascii_mode in (True, False):
            for root in (r"E:\反力架\模型（终）.step", r"\\srv\共享\模型.step", "/home/user/样件.step"):
                obj = {"note": root+"，"+self.engineering, "pattern": r"\d+[x×]\d+",
                       "extra": {"private": "三六重工", "kg": 7.5}}
                original = json.dumps(obj, ensure_ascii=ascii_mode)
                clean = sanitize_outbound_text(original)
                self.assertEqual(json.loads(clean), dict(obj, note="[REDACTED_PATH]，"+self.engineering,
                                                         extra={"private": "[REDACTED_PROJECT]", "kg": 7.5}))
                self.assertEqual(sanitize_outbound_text(clean), clean)

    def test_adapter_redacts_before_injection_in_all_modes_and_retries(self) -> None:
        original = copy.deepcopy(SCHEMA)
        for mode in ("json_schema", "json_object", "prompt"):
            mock = DeterministicMockProvider([{"n": -3}, {"n": 9}])
            adapter = ModelAgnosticLlmAdapter(provider=mock, model="fixture", base_url="mock://local",
                                             sensitive_terms=("业主甲",), output_mode=mode)
            self.assertTrue(adapter.redact_outbound)
            self.assertEqual(adapter.extract("业主甲 "+r"E:\项目\图.step"+" "+self.engineering, SCHEMA), {"n": 9})
            for req in mock.requests:
                self.assertEqual(req["messages"][1]["content"],
                                 "[REDACTED_PROJECT] [REDACTED_PATH] "+self.engineering)
                if mode == "json_schema":
                    self.assertEqual(req["response_format"]["json_schema"]["schema"], original)
                else:
                    self.assertTrue(req["messages"][0]["content"].endswith(json.dumps(original, sort_keys=True)))
        self.assertEqual(SCHEMA, original)

    def test_local_opt_out_and_configuration(self) -> None:
        mock = DeterministicMockProvider([{"n": 1}])
        adapter = ModelAgnosticLlmAdapter(provider=mock, model="local", base_url="mock://local",
                                         sensitive_terms=("业主甲",), redact_outbound=False)
        text = "业主甲 三六重工 /home/user/project"
        adapter.extract(text, SCHEMA)
        self.assertEqual(mock.requests[0]["messages"][1]["content"], text)
        for kwargs in ({"redact_outbound": 0}, {"sensitive_terms": "word"},
                       {"sensitive_terms": ("",)}, {"sensitive_terms": (None,)}):
            with self.assertRaises(ValueError):
                replace(adapter, **kwargs)

    def test_provider_defense_if_adapter_opted_out(self) -> None:
        adapter = ModelAgnosticLlmAdapter(provider=OpenAICompatibleProvider(), model="fixture",
                                          base_url="https://example.invalid/v1", redact_outbound=False)
        response = {"choices": [{"message": {"content": '{"n": 2}'}}]}
        with patch("IntelligentDesignEngine.llm_adapter.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
            self.assertEqual(adapter.extract("反力架 E:/drawing.step 235 MPa", SCHEMA), {"n": 2})
            sent = json.loads(opener.return_value.open.call_args.args[0].data)
        self.assertEqual(sent["messages"][1]["content"], "[REDACTED_PROJECT] [REDACTED_PATH] 235 MPa")
        self.assertEqual(sent["response_format"]["json_schema"]["schema"], SCHEMA)

    def test_http_boundary_independent_of_adapter_no_real_transport(self) -> None:
        request = {"model": "fixture", "messages": [
            {"role": "system", "content": "三六重工 /home/owner/sealed"},
            {"role": "user", "content": [
                {"type": "text", "text": r"C:\原件\装配.step"},
                {"type": "text", "text": "qa@example.invalid "+self.engineering}]},
            {"role": "assistant", "content": None, "tool_calls": [{"function": {
                "name": "engineering", "arguments": json.dumps({"source": "/Users/me/file", "mm": 25})}}]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "fixture",
                "schema": dict(SCHEMA, description="内部 反力架")}}}
        saved = copy.deepcopy(request)
        with patch("IntelligentDesignEngine.llm_adapter.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = b'{"choices":[]}'
            OpenAICompatibleProvider().complete(request, base_url="https://example.invalid/v1",
                                                api_key_env=None, timeout_s=1)
            sent = json.loads(opener.return_value.open.call_args.args[0].data)
        self.assertEqual(request, saved)
        self.assertEqual(sent["messages"][0]["content"], "[REDACTED_PROJECT] [REDACTED_PATH]")
        self.assertEqual(sent["messages"][1]["content"][0], {"type": "text", "text": "[REDACTED_PATH]"})
        self.assertEqual(sent["messages"][1]["content"][1]["text"], "[REDACTED_EMAIL] "+self.engineering)
        self.assertIsNone(sent["messages"][2]["content"])
        args = sent["messages"][2]["tool_calls"][0]["function"]["arguments"]
        self.assertEqual(json.loads(args), {"source": "[REDACTED_PATH]", "mm": 25})
        self.assertEqual(sent["response_format"]["json_schema"]["schema"],
                         dict(SCHEMA, description="内部 [REDACTED_PROJECT]"))


class GovernanceTests(unittest.TestCase):
    def test_knowledge_counts_and_resolution(self) -> None:
        audit = KB.audit()
        self.assertEqual([audit[k] for k in ("pack_count", "rule_count", "catalog_count", "supplemental_count",
                                             "total_count", "unique_sources")], [9, 54, 40, 178, 272, 272])
        self.assertEqual(audit["store_counts"], COUNTS)
        self.assertEqual(len(audit["verified_store_sha256"]), 6)
        for row in KB.records:
            self.assertEqual(KB.get(row.SourceId), row)
            self.assertTrue(row.Provenance)
        self.assertIn("JT_T_1430", KB.get("JT1430-02").SourceId)
        self.assertIn("表3", KB.get("JT1430-02").Provenance)
        self.assertTrue(KB.query("净空", store_id="simulation_knowledge"))
        with self.assertRaises(FrozenInstanceError):
            KB.records[0].Title = "changed"
        with self.assertRaises(TypeError):
            KB.materials["Q355B"]["elasticModulusMpa"] = 0

    def test_governing_independent_of_order(self) -> None:
        clauses = [Clause("cantilever_divisor", 500, Tier.OWNER, "contract"),
                   Clause("cantilever_divisor", 500, Tier.ENTERPRISE, "internal", request=False),
                   Clause("cantilever_divisor", 350, Tier.HISTORY, "record", request=False)]
        for perm in itertools.permutations(clauses):
            receipt = RULES.adjudicate(perm)
            winner = receipt.decisions["cantilever_divisor"]
            self.assertEqual(receipt.status, "OK")
            self.assertEqual((winner.governing_value, winner.governing_tier, winner.governing_source_id),
                             (500, "owner_contract", "contract"))
            self.assertEqual(len(winner.overridden_clauses), 3)
            self.assertTrue(all("reason" in row for row in winner.overridden_clauses))
            self.assertEqual(winner.badge, "NORM_DIRECT")
        self.assertEqual(set(BADGES), {"NORM_DIRECT", "CALIBRATED_SURROGATE", "ANSYS_VERIFIED"})

    def test_no_relaxation_by_lower_tier_or_owner(self) -> None:
        for key, loose in (("cantilever_divisor", 350), ("steel_stair_mm", 3.5), ("min_clearance_mm", 100),
                           ("min_kq", 1.4), ("guard_height_mm", 1100), ("stress_utilization", 1.2)):
            for tier in (Tier.HISTORY, Tier.OWNER):
                receipt = RULES.adjudicate([Clause(key, loose, tier, "unsafe")])
                self.assertEqual(receipt.status, ILLEGAL)
                self.assertNotEqual(receipt.limit(key), loose)
                result = compile_contract("额定载荷20kN", BASIC, receipt, knowledge=KB)
                self.assertEqual(result.status, ILLEGAL)
                self.assertIsNone(result.screen)
                self.assertFalse(result.compromise_options)

    def test_scalar_band_and_wind_union(self) -> None:
        r = RULES.adjudicate([Clause("wheel_limit_kn", 25, Tier.OWNER, "bridge"),
                              Clause("wheel_limit_kn", 28, Tier.ENTERPRISE, "limit", request=False),
                              Clause("work_wind_m_s", 20, Tier.OWNER, "wind"),
                              Clause(BAND, (3.5, 4), Tier.ENTERPRISE, "equipment"),
                              Clause(BAND, (1.2, 3.1), Tier.OWNER, "comfort")])
        self.assertEqual(r.status, "OK")
        self.assertEqual(r.limit("wheel_limit_kn"), 25)
        self.assertEqual(r.limit("work_wind_pa"), 250)
        self.assertEqual(r.decisions[BAND].governing_value, ((1.2, 3.1), (3.5, 4)))
        self.assertEqual([r.limit(k) for k in ("midspan_divisor", "steel_plate_mm", "steel_stair_mm",
                                              "al_plate_mm", "stair_handrail_n")], [800, 3.5, 4, 5, 890])
        self.assertEqual(RULES.adjudicate([Clause(BAND, (2, 2.5), Tier.HISTORY, "x")]).status, ILLEGAL)

    def test_invalid_limits_and_empty_interval(self) -> None:
        for value in (0, True, -1, math.nan, math.inf):
            with self.assertRaises(ValueError):
                Clause("wheel_limit_kn", value, Tier.OWNER, "invalid")
        r = RULES.adjudicate([Clause("headroom_min_mm", 2250, Tier.OWNER, "too_high")])
        self.assertEqual(r.status, "CONFLICT_EMPTY_INTERVAL")

    def test_natural_language_distinguishes_observation_from_waiver(self) -> None:
        r = compile_contract("额定载荷20kN，业主L′/500，企业内控L′/450，历史案例L′/350。", BASIC, knowledge=KB)
        self.assertEqual(r.status, READY)
        d = r.receipt.decisions["cantilever_divisor"]
        self.assertEqual(d.governing_tier, Tier.OWNER)
        self.assertEqual({o["tier"] for o in d.overridden_clauses}, {Tier.ENTERPRISE, Tier.NATIONAL, Tier.HISTORY})
        r = compile_contract("额定载荷20kN，要求沿用历史案例放宽至L′/350。", BASIC, knowledge=KB)
        self.assertEqual(r.status, ILLEGAL)
        self.assertEqual(r.receipt.clauses[0].tier, Tier.HISTORY)
        self.assertFalse(r.compromise_options or r.screen)


class SectionTests(unittest.TestCase):
    def test_wave2d_vertex_and_support_parity(self) -> None:
        dxf, csv = (parse_section(EXAMPLES/("t_girder."+fmt)) for fmt in ("dxf", "csv"))
        self.assertEqual(dxf.status, "OK")
        self.assertEqual(dxf.contours, csv.contours)
        self.assertEqual(dxf.obstacles, csv.obstacles)
        self.assertEqual(len(dxf.contours[0].vertices), 26)
        self.assertEqual(dxf.support_edges, (("T5", 4), ("T5", 12)))
        self.assertEqual(dxf.support_edges, csv.support_edges)
        self.assertEqual((dxf.deck_total_width_mm, dxf.bottom_width_mm, dxf.girder_height_mm), (16020, 2620, 3400))
        self.assertEqual(len(dxf.bottom_segments_mm), 5)
        self.assertEqual(dxf.applicability_tier, TIER_2)

    def test_double_box_and_continuous_bound(self) -> None:
        d = parse_section(EXAMPLES/"double_box.csv")
        self.assertEqual(d.status, "OK")
        self.assertEqual((d.deck_total_width_mm, d.bottom_width_mm, d.girder_height_mm), (20370, 5590, 4710))
        self.assertEqual((d.left_rail_elevation_mm, d.right_rail_elevation_mm), (0, 80))
        self.assertEqual(d.bottom_segments_mm, ((-3700, -920), (810, 3620)))
        self.assertEqual(d.nominal_angle_deg, 32)
        lo, hi = d.angle_range_deg
        self.assertEqual(lo, 30)
        self.assertLess(hi, 45)
        self.assertAlmostEqual(clearance_bound(d, hi), 150, places=6)
        for i in range(101):
            self.assertGreaterEqual(clearance_bound(d, lo+(hi-lo)*i/100), 150-1e-6)
        self.assertLess(clearance_bound(d, hi+.001), 150)
        self.assertEqual(screen_section(d, angle_deg=hi+.01).status, CLASH)
        self.assertEqual(screen_section(d, min_clearance_mm=200).status, CLASH)

    def test_overlay_and_rejection(self) -> None:
        raw = json.loads((EXAMPLES/"streamlined.json").read_bytes())["confirmation"]
        s = parse_section(EXAMPLES/"streamlined.json")
        self.assertEqual(s.status, "OK")
        self.assertEqual((s.rail_mid_x, s.soffit_y, s.scale_mm_per_px, s.rail_gauge_mm), (100, 20, 10, 4200))
        self.assertEqual((s.deck_total_width_mm, s.bottom_width_mm), (16110, 7250))
        self.assertEqual((s.left_arm_mm, s.right_arm_mm), (6310, 6400))
        self.assertEqual(len(s.wind_nose_envelopes), 2)
        self.assertEqual([v[2]-v[0] for v in s.wind_nose_envelopes], [620, 650])
        image = {**raw, "source_kind": "image", "unit": "px"}
        image["scale_mm_per_px"] = image.pop("scale")
        obj = ImageOverlayConfirmation(**image)
        self.assertEqual(obj.parse(walkway_to_soffit_mm=2000).contours, s.contours)
        for changes in ({"confirmed": False}, {"confirmed": 1}, {"confirmed": "true"}, {"rail_gauge_mm": 4300},
                        {"scale_mm_per_px": 0}, {"scale_mm_per_px": None}, {"scale_mm_per_px": float("nan")},
                        {"rail_centers": None}, {"rail_mid_x": 30}, {"soffit_y": None}, {"obstacles": None},
                        {"rail_supports": {}}, {"y_axis": "down"}):
            self.assertEqual(replace(obj, **changes).parse().status, INCOMPLETE, changes)
        self.assertEqual(replace(obj, rail_centers=None, rail_mid_x=100, rail_gauge_mm=4200).parse().status, "OK")
        self.assertEqual(parse_section(raw, rail_gauge_mm=4500).status, INCOMPLETE)
        self.assertEqual(parse_section({"confirmation": raw, "confirmed": False}).status, INCOMPLETE)
        self.assertEqual(replace(obj, source_kind="vector", confirmed=False).parse().status, INCOMPLETE)
        self.assertEqual(parse_section(EXAMPLES/"double_box.csv", rail_gauge_mm=4100).status, INCOMPLETE)
        self.assertEqual(parse_section("unconfirmed.png").status, INCOMPLETE)

    def test_broken_polygon_or_annotations_rejected(self) -> None:
        data = json.loads((EXAMPLES/"streamlined.json").read_bytes())
        for problem in ("crossing", "nesting", "zones", "wrong_edge"):
            raw = copy.deepcopy(data)
            p = raw["confirmation"]
            c = p["contours"][0]
            if problem == "crossing":
                c["vertices"][1], c["vertices"][3] = c["vertices"][3], c["vertices"][1]
            elif problem == "nesting":
                p["contours"].append({**c, "id": "duplicate"})
            elif problem == "zones":
                c["zones"].pop()
            else:
                p["rail_supports"]["left"]["edge"] = 5
            self.assertEqual(parse_section(raw).status, INCOMPLETE)

    def test_plain_dxf_cycles_units_and_rejections(self) -> None:
        start = "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n5\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n"
        end = "0\nENDSEC\n0\nEOF\n"
        vertices = [(-400, 0), (400, 0), (400, 360), (-400, 360)]
        lines = [f"0\nLINE\n8\n0\n10\n{x}\n20\n{y}\n11\n{u}\n21\n{v}\n"
                 for (x, y), (u, v) in zip(vertices, vertices[1:]+vertices[:1], strict=True)]
        poly = "0\nLWPOLYLINE\n8\n0\n90\n4\n70\n1\n"+"".join(f"10\n{x}\n20\n{y}\n" for x, y in vertices)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"box.dxf"

            def load(body: str, header: str = start) -> Any:
                path.write_text(header+body+end, encoding="utf-8")
                return parse_section(path, rail_gauge_mm=4200, rail_mid_x=0, soffit_y=0,
                                     walkway_to_soffit_mm=2000, kind="box")

            a = load("".join(lines[i] for i in (0, 2, 1, 3)))
            b = load(poly)
            self.assertEqual((a.status, b.status), ("OK", "OK"))
            self.assertEqual(a.contours, b.contours)
            self.assertEqual(a.deck_total_width_mm, 8000)
            self.assertEqual(a.angle_range_deg, (30, 45))
            for bad in (poly+"42\n0.15\n", poly+"38\n5\n", "".join(lines[:3]), poly+poly,
                        poly.replace("70\n1", "70\n0")):
                self.assertEqual(load(bad).status, INCOMPLETE)
            self.assertEqual(load(poly, start.replace("70\n5", "70\n0")).status, INCOMPLETE)
            self.assertEqual(parse_section(path).status, INCOMPLETE)

    def test_domain_and_regauge(self) -> None:
        self.assertEqual(BASIC.applicability_tier, TIER_1)
        self.assertTrue(screen_section(BASIC, angle_deg=36).cad_route.endswith("CADQUERY_STEP"))
        self.assertEqual(screen_section(BASIC, brace_topology="X_BRACE").applicability_tier, TIER_2)
        self.assertEqual(regauge_section(BASIC, 4350).contours, BASIC.contours)
        self.assertEqual(regauge_section(BASIC, 8500).status, INCOMPLETE)
        for name in ("requires_telescoping", "cable_interference", "tight_curve_torsion"):
            result = parse_section(EXAMPLES/"t_girder.csv", **{name: True})
            self.assertEqual((result.status, result.applicability_tier, result.cad_route), (OOD, TIER_3, None))


class ContractTests(unittest.TestCase):
    def test_roles_units_and_bounds(self) -> None:
        for value, unit, kn in ((1600, "kg", 15.69064), (2, "吨", 19.6133), (20000, "N", 20), (20, "千牛", 20)):
            result = compile_contract(f"额定载荷{value}{unit}，实测自重5.5 t，自重上限6300kg。", BASIC, knowledge=KB)
            data = result.contract.to_dict()
            self.assertAlmostEqual(data["hard_locks"]["rated_payload_kn"], kn)
            self.assertEqual(data["actual_self_mass_kg"], 5500)
            self.assertEqual(data["hard_locks"]["self_mass_cap_kg"], 6300)
            self.assertIsNone(data["soft_preferences"]["self_mass_target_kg"])
        soft = compile_contract("额定载荷20 kN，自重软限4.2吨，允许适当超重。", BASIC, knowledge=KB)
        self.assertEqual(soft.status, READY)
        self.assertIsNone(soft.contract.to_dict()["hard_locks"]["self_mass_cap_kg"])
        self.assertEqual(soft.contract.to_dict()["soft_preferences"]["self_mass_target_kg"], 4200)

    def test_ambiguity_or_missing_roles_never_inferred(self) -> None:
        for task in ("自重4.2t", "荷载有限，自重上限4.2t", "自重上限4.2t，额定载荷待定",
                     "额定载荷20kN，轨距4.1米", "额定载荷20kN，额定载荷16kN", "载荷20 kN，总重上限7吨",
                     "载荷20kN，桥宽16.41m，桥宽18m", "额定载荷20kN，老桥轮压限值待定"):
            r = compile_contract(task, BASIC, knowledge=KB)
            self.assertEqual(r.status, CLARIFY, task)
            self.assertIn(len(r.clarification_questions), (1, 2))
            self.assertFalse(r.contract or r.compromise_options or r.screen)

    def test_text_only_and_gauge(self) -> None:
        r = compile_contract("箱梁桥宽16.41米，底板宽740厘米，梁高3400mm，轨距4.2m，"
                             "梁底净高2m，无障碍物，额定载荷2t，优先造价和交期。", knowledge=KB)
        self.assertEqual(r.status, READY)
        data = r.contract.to_dict()
        self.assertEqual(data["section"]["bottom_width_mm"], 7400)
        w = data["objective_weights"]
        self.assertEqual(set(w), set(OBJECTIVES))
        self.assertAlmostEqual(sum(w.values()), 1)
        self.assertGreater(w["cost"], w["mass"])
        self.assertGreater(w["stock_lead_time"], w["mass"])
        with self.assertRaises(ValueError):
            compile_contract("额定载荷20 kN", BASIC, knowledge=KB, objective_weights={"mass": 1})

    def test_schema_closed_and_false_release(self) -> None:
        r = BENCHMARKS[0].run(knowledge=KB)
        for path, bad in ((["untrusted"], 1), (["engineering_release"], True),
                          (["section", "cad_verified"], True), (["section", "unknown"], 1),
                          (["hard_locks", "limits", "unknown"], 1), (["hard_locks", "rail_gauge_mm"], 1),
                          (["hard_locks", "rated_payload_kn"], False), (["objective_weights", "mass"], 1)):
            obj = r.contract.to_dict()
            branch = obj
            for key in path[:-1]:
                branch = branch[key]
            branch[path[-1]] = bad
            with self.assertRaises((ValueError, ValidationError)):
                validate_contract(obj)
        self.assertEqual(DesignContract(r.contract.serialized).sha256, r.contract.sha256)

    def test_safety_constraints_survive_contract_readback(self) -> None:
        r = BENCHMARKS[0].run(knowledge=KB)
        for key, value in (("cantilever_divisor", 350), ("stress_utilization", 1.1), ("min_kq", .9),
                           ("min_clearance_mm", 125), ("frequency_avoid_hz", [[1.9, 2.3]]),
                           ("work_wind_m_s", 40), ("steel_stair_mm", 3.5)):
            d = r.contract.to_dict()
            d["hard_locks"]["limits"][key] = value
            with self.assertRaises((ValueError, ValidationError)):
                DesignContract(json.dumps(d))

    def test_mixed_units_other_loads_and_hard_caps(self) -> None:
        r = compile_contract("额定载荷20kN，钢走道板厚度5mm，铝板厚度6mm，护栏水平载荷0.4kN/m，"
                             "扶手载荷1kN，稳定利用率90%，净空不低于0.2m，单轮轮压不得大于35000 N，"
                             "作业风压不得低于0.31kPa，悬臂限值L/500。", BASIC, knowledge=KB)
        d = r.contract.to_dict()["hard_locks"]
        self.assertEqual(d["rated_payload_kn"], 20)
        for name, value in {"wheel_limit_kn": 35, "steel_plate_mm": 5, "al_plate_mm": 6,
                            "guard_load_n_per_m": 400, "stair_handrail_n": 1000,
                            "stability_utilization": .9, "min_clearance_mm": 200,
                            "work_wind_pa": 310, "cantilever_divisor": 500}.items():
            self.assertEqual(d["limits"][name], value)
        r = compile_contract("额定载荷20kN，自重硬卡4.2t，优先控制自重。", BASIC, knowledge=KB)
        self.assertEqual(r.contract.to_dict()["hard_locks"]["self_mass_cap_kg"], 4200)
        self.assertIsNone(r.contract.to_dict()["soft_preferences"]["self_mass_target_kg"])

    def test_unknown_or_conflicting_safety_values(self) -> None:
        for task in ("轮压限值10吨", "净空200", "必须采用Q345钢", "只准Q355B，锁定材料6061-T6"):
            r = compile_contract("额定载荷20kN，"+task, BASIC, knowledge=KB)
            self.assertEqual(r.status, CLARIFY)
            self.assertFalse(r.compromise_options or r.screen or r.contract)

    def test_cannot_invent_gauge_permission(self) -> None:
        mock = DeterministicMockProvider([{"configuration": "fixed", "stock_material": None,
                  "priority_axes": [], "allow_gauge_proposals": True, "brace_topology": None}])
        r = compile_contract("额定载荷20kN，固定轨距，不允许调整轨距。", BASIC,
                             adapter=replace(offline_adapter(), provider=mock), knowledge=KB)
        self.assertFalse(r.contract.to_dict()["proposal_permissions"]["rail_gauge"])

    def test_provider_does_not_override_locked_data(self) -> None:
        reply = {"configuration": "fixed", "stock_material": None, "priority_axes": ["cost"],
                 "allow_gauge_proposals": False, "brace_topology": None}
        mock = DeterministicMockProvider([{**reply, "rated_load_kn": 999}, reply])
        r = compile_contract("载荷20 kN，只准Q355B。", BASIC, knowledge=KB,
                             adapter=replace(offline_adapter(), provider=mock))
        self.assertEqual(len(mock.requests), 2)
        self.assertEqual(r.contract.to_dict()["hard_locks"]["rated_payload_kn"], 20)
        self.assertEqual(r.contract.to_dict()["hard_locks"]["material"], "Q355B")

    def test_triggers_and_abstentions(self) -> None:
        for brief in ("要求斜拉索穿行", "小半径强扭转弯桥", "必须折叠伸缩"):
            r = compile_contract(brief, knowledge=KB)
            self.assertEqual(r.status, OOD)
            self.assertEqual(r.section.applicability_tier, TIER_3)
            self.assertIsNone(r.contract)
        self.assertEqual(compile_contract("不伸缩，载荷20kN", BASIC, knowledge=KB).status, READY)
        self.assertEqual(compile_contract("额定载荷20kN，越障净空100mm", BASIC, knowledge=KB).status, ILLEGAL)
        self.assertEqual(compile_contract("额定载荷20kN，倾角45°", BASIC, knowledge=KB).status, CLASH)
        self.assertEqual(compile_contract("额定载荷20kN", ImageOverlayConfirmation().parse(),
                                          knowledge=KB).status, INCOMPLETE)

    def test_extra_wind_and_stress_locks(self) -> None:
        r = compile_contract("额定载荷20kN，作业风速20m/s，非作业风速40m/s，业主许用应力1MPa。",
                             BASIC, knowledge=KB)
        limits = r.contract.to_dict()["hard_locks"]["limits"]
        self.assertEqual((limits["work_wind_pa"], limits["park_wind_pa"]), (250, 1000))
        self.assertEqual(r.status, NEGOTIATE)
        self.assertFalse(r.compromise_options)
        self.assertIn(["stress"], [c["keys"] for c in r.conflicting_constraints])

    def test_safety_gates_cannot_be_negotiated(self) -> None:
        for clause in (Clause("min_kq", 30, Tier.OWNER, "kq"),
                       Clause("cantilever_divisor", 50000, Tier.OWNER, "tip"),
                       Clause("wheel_limit_kn", 1, Tier.OWNER, "wheel"),
                       Clause(BAND, (.1, 100), Tier.OWNER, "mode")):
            result = compile_contract("额定载荷20 kN", BASIC, RULES.adjudicate([clause]), knowledge=KB)
            self.assertEqual(result.status, NEGOTIATE, clause.key)
            self.assertTrue(result.conflicting_constraints)
            self.assertEqual(result.compromise_options, [])
        result = compile_contract("额定载荷20 kN，净空350 mm", BASIC, knowledge=KB)
        self.assertEqual(result.status, CLASH)
        self.assertEqual(result.compromise_options, [])


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runs = {c.case_id: c.run(knowledge=KB) for c in BENCHMARKS+PROBES}

    def test_bench_and_probes(self) -> None:
        self.assertEqual(Counter(c.level for c in BENCHMARKS), {"L1": 2, "L2": 2, "L3": 2, "L4": 2})
        self.assertEqual(len(self.runs), 10)
        for c in BENCHMARKS+PROBES:
            r = self.runs[c.case_id]
            self.assertEqual(r.status, c.expected_status)
            self.assertEqual(r.section and r.section.applicability_tier, c.expected_tier)
            self.assertIs(r.engineering_release, False)
            if c in BENCHMARKS:
                validate_contract(r.contract.to_dict())
                self.assertEqual(r.screen["original_feasible_count"] > 0, c.level != "L3")
                self.assertEqual(bool(r.conflicting_constraints), c.level == "L3")
                self.assertNotIn(c.case_id, r.contract.to_dict()["task"])
            if c.level == "L1":
                sample = r.screen["reference"]["mass_inventory"]["sample"]
                self.assertEqual((sample["n1"], sample["n2_left"], sample["n2_right"]), (4, 5, 5))
                self.assertFalse(sample["half_bay_left"] or sample["half_bay_right"])
            if c.level == "L4":
                self.assertEqual(r.section.cad_route, "STEP_2C_CADQUERY_STEP")
                self.assertFalse(r.section.cad_verified)
        questions = self.runs[PROBES[0].case_id].clarification_questions
        self.assertEqual(len(questions), 2)
        for word in ("轨距", "梁底净高", "额定"):
            self.assertIn(word, "".join(questions))
        self.assertIsNone(self.runs[PROBES[1].case_id].section.cad_route)

    def test_strict_owner_contract(self) -> None:
        r = self.runs["L2_02"]
        d = r.receipt.decisions["cantilever_divisor"]
        self.assertEqual(d.governing_tier, Tier.OWNER)
        self.assertEqual(d.governing_value, 500)
        self.assertIn(400, [o["value"] for o in d.overridden_clauses])
        self.assertEqual(r.section.min_clearance_mm, 200)
        self.assertTrue(r.section.guardrail_envelopes)
        self.assertEqual(r.screen["reference"]["mass_inventory"]["tower_extension_mm"], 3200)
        wind = self.runs["L2_01"]
        self.assertEqual(wind.contract.to_dict()["crossfall_pct"], 3)
        self.assertEqual(wind.receipt.limit("park_wind_pa"), 800)

    def test_l3_minima_and_mass_source(self) -> None:
        r = self.runs["L3_01"]
        grades = r.screen["mass_floors_at_original_layout"]
        self.assertGreater(grades["Q355B"]["mass_prior_kg"], 4200)
        self.assertGreater(grades["Q355B"]["wheel_kn"], 25)
        self.assertLess(grades["6061-T6"]["min_mass_kg"], 4200)
        self.assertIn(["mass", "material_lock"], [row["keys"] for row in r.conflicting_constraints])
        self.assertIn(["kq", "rail_gauge"], [row["keys"] for row in self.runs["L3_02"].conflicting_constraints])
        for c in (r.screen["reference"], r.compromise_options[0]["candidate"]):
            inv = c["mass_inventory"]
            prior = legacy_module("pigp_calibrated_v4").mass_components(inv["sample"])
            self.assertAlmostEqual(c["mass_prior_kg"], prior["m_prior"])
            self.assertAlmostEqual(prior["m_prior"], inv["truss_kg"]+inv["fixed_steel_kg"])
            self.assertAlmostEqual(c["mass_kg"], inv["m_prior_kg"]+inv["running_gear_kg"])
            self.assertEqual(c["arm_mm"], 8500)
            self.assertAlmostEqual(c["indicators"]["cantilever_limit_mm"], 8500/400)
            self.assertGreaterEqual(c["indicators"]["effective_i_mm4"], c["indicators"]["bending_only_min_i_mm4"])

    def test_gauge_layout_and_wind_margin(self) -> None:
        r = self.runs["L3_02"]
        sample = r.screen["reference"]["mass_inventory"]["sample"]
        self.assertEqual((sample["n1"], sample["inner_delta_mm"]), (3, -225))
        for offer in r.compromise_options:
            c = offer["candidate"]
            sample = c["mass_inventory"]["sample"]
            self.assertGreaterEqual(sample["n1"], 3)
            self.assertLessEqual(abs(sample["inner_delta_mm"]), 262.5)
            self.assertEqual(sample["n1"]*1050+2*sample["inner_delta_mm"], c["gauge_mm"])
            m = c["indicators"]
            extra = m["work_wind_margin_to_kq_pa"] * m["work_wind_knm"]/m["work_wind_pa"]
            self.assertAlmostEqual(m["work_resisting_knm"]/(m["work_overturning_knm"]+extra), 1.5)
        gauge = regauge_section(BASIC, 2600)
        blocked = compile_contract("额定载荷20 kN", gauge, knowledge=KB)
        self.assertFalse(blocked.compromise_options)
        self.assertIn(["gauge_layout"], [core["keys"] for core in blocked.conflicting_constraints])

    def test_all_offers_pass_and_remain_unapproved(self) -> None:
        for name in ("L3_01", "L3_02"):
            result = self.runs[name]
            original = result.contract.to_dict()["hard_locks"]
            self.assertIn(len(result.compromise_options), (2, 3))
            self.assertTrue(result.quantified_gaps)
            ranks = []
            for option in result.compromise_options:
                ranks.append((option["changed_lock_count"], option["cost_index"]))
                self.assertTrue(option["requires_engineer_approval"])
                self.assertFalse(option["approval_applied"])
                self.assertTrue(option["relaxed_constraint"] and option["engineering_tradeoff"])
                self.assertLessEqual(set(option["changed_keys"]), {"rail_gauge", "material_lock", "wheel_count"})
                self.assertLessEqual(set(original["limits"]), set(option["preserved_constraints"]))
                c = option["candidate"]
                m = c["indicators"]
                self.assertLessEqual(c["mass_kg"], original["self_mass_cap_kg"])
                self.assertFalse(c["screening_failures"])
                self.assertLessEqual(max(c["utilization"].values()), 1)
                self.assertGreater(m["min_rail_reaction_kn"], 0)
                self.assertGreaterEqual(m["factored_reserve_knm"], 0)
                self.assertGreaterEqual(m["kq"], original["limits"]["min_kq"])
                self.assertLessEqual(m["wheel_kn"], original["limits"]["wheel_limit_kn"])
                self.assertGreaterEqual(m["screened_clearance_mm"], original["limits"]["min_clearance_mm"])
                self.assertGreater(m["estimated_loaded_hz"], 3)
                self.assertEqual(m["rated_payload_kn"], original["rated_payload_kn"])
                self.assertAlmostEqual(m["work_kq"], m["work_resisting_knm"]/m["work_overturning_knm"])
            self.assertEqual(sorted(ranks), ranks)
            self.assertEqual(original["material"], "Q355B")
            for core in result.conflicting_constraints:
                self.assertTrue(all(n > 0 for n in core["feasible_count_if_removed"].values()))
                self.assertEqual(core["feasible_count"], 0)

    def test_exact_cores_against_full_power_set(self) -> None:
        keys = ("mass", "wheel", "kq", "rail_gauge")
        rows = [frozenset(keys[:2]), frozenset(keys[1:3]), frozenset(keys[2:])]
        brute = set()
        for n in range(len(keys)+1):
            for group in itertools.combinations(keys, n):
                if all(row.intersection(group) for row in rows) and not any(c < set(group) for c in brute):
                    brute.add(frozenset(group))
        self.assertEqual(brute, {frozenset(row["keys"]) for row in minimal_cores(rows)})
        self.assertEqual(minimal_cores([*rows, frozenset()]), [])

    def test_lock_and_resolve(self) -> None:
        for case in BENCHMARKS[-2:]:
            r = case.run(knowledge=KB, lock_and_resolve=True)
            self.assertEqual(r.status, READY)
            self.assertEqual(r.screen["reference"]["chord_mm"], case.lock_and_resolve_mm)
            self.assertNotEqual(r.contract.sha256, self.runs[case.case_id].contract.sha256)
            self.assertEqual(r.section.contours, self.runs[case.case_id].section.contours)
        r = compile_contract("额定载荷20 kN，锁定主弦75×85×5", BASIC, knowledge=KB)
        self.assertEqual(r.status, CLARIFY)
        self.assertFalse(r.compromise_options)

    def test_deterministic_replay_with_no_http(self) -> None:
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected HTTP")):
            for case in BENCHMARKS+PROBES:
                a, b = self.runs[case.case_id].to_dict(), case.run(knowledge=KB).to_dict()
                self.assertEqual(json.dumps(a, sort_keys=True, allow_nan=False),
                                 json.dumps(b, sort_keys=True, allow_nan=False))


def original_adapter_source(current: bytes) -> bytes:
    """Remove only Package A additions, for the immutable Step 2A publication check."""
    # The full current file has a separate byte seal below. These fixed boundaries
    # must also recover the exact historic source, including every line ending.
    for added, resume in (
        (b"# Match local paths", b"class ChatProvider(Protocol):"),
        (b"        request = deepcopy(request)", b"        req = Request("),
        (b"    # Opt-out is for local providers.", b"\n    def __post_init__("),
        (b"        _check_terms(self.sensitive_terms)", b"        if (not self.model.strip()"),
        (b"                if self.redact_outbound:", b"                response = self.provider.complete("),
    ):
        start = current.index(added)
        current = current[:start]+current[current.index(resume, start):]
    return current


class PublicationTests(unittest.TestCase):
    def test_delivered_evidence_matches_sources_and_figures(self) -> None:
        docs = ROOT/"docs"
        d = json.loads((docs/"wave5_step2a_cognition_evidence.json").read_bytes())
        self.assertIs(d["engineering_release"], False)
        self.assertFalse(d["online_llm_called"] or d["solver_calls"] or d["cad_calls"])
        self.assertEqual(d["knowledge"], KB.audit())
        self.assertEqual(d["hierarchy_demo"]["status"], ILLEGAL)
        self.assertEqual(len(d["benchmarks"]), 8)
        self.assertEqual(len(d["probes"]), 2)
        self.assertEqual(len(d["image_interlocks"]), 4)
        for key, digest in d["code_and_prior_sha256"].items():
            source = (ROOT/key).read_bytes()
            if key == "IntelligentDesignEngine/llm_adapter.py":
                self.assertEqual(hashlib.sha256(source).hexdigest(),
                                 "99d049fa603ee8dba9fb78725ecc159338524bbc929a2960ad279e157adcecff",
                                 "Package A adapter seal")
                source = original_adapter_source(source)
            self.assertEqual(hashlib.sha256(source).hexdigest(), digest, key)
        for key, digest in d["figure"]["sha256"].items():
            self.assertEqual(hashlib.sha256((docs/key).read_bytes()).hexdigest(), digest, key)
        report = (docs/"wave5_step2a_cognition_report.md").read_text(encoding="utf-8")
        for key, row in {**d["benchmarks"], **d["probes"]}.items():
            self.assertIn(key, report)
            self.assertIn(row["status"], report)
            if row["contract"]:
                validate_contract(row["contract"])
        self.assertIn("engineering_release: false", report)

    def test_editable_svg_and_300dpi(self) -> None:
        path = ROOT/"docs/fig_wave5_step2a_cognition_architecture"
        svg = ElementTree.parse(path.with_suffix(".svg")).getroot()
        labels = [t.text or "" for t in svg.findall(".//{*}text")]
        self.assertFalse(svg.findall(".//{*}image"))
        self.assertGreater(len(labels), 70)
        for case in BENCHMARKS:
            self.assertIn(case.case_id, labels)
        with Image.open(path.with_suffix(".png")) as img:
            self.assertGreater(img.width, 2100)
            self.assertTrue(all(abs(d-300) < .02 for d in img.info["dpi"]))
            self.assertIn("engineering_release: false", img.info["Description"])


if __name__ == "__main__":
    unittest.main()
