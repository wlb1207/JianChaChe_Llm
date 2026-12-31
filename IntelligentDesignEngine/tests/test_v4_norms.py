"""Offline Track 1 regression. No desktop application, solver, network or file mutation."""

from collections import Counter
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

from IntelligentDesignEngine import ROOT
from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.v4_norms import (
    ENGINEERING_RELEASE, SCHEMA, NormativeDesignContract, OfflineRAG,
    adjudicate_normative_contract as decide, audit_design_against_contract as audit,
    benchmark, load_baseline, load_registry, normalize_corrosion_env, search_rules,
    verify_contract, verify_contract_sha256,
)
from IntelligentDesignEngine.deep_span.v4_norms.limits import bind_limits
from IntelligentDesignEngine.deep_span.v4_norms.registry import (
    BASELINE, CATALOG_PATH, CATALOG_SHA256, INCREMENTAL, KB_PATH, LOCAL, PUBLIC, RECEIPT,
)
from IntelligentDesignEngine.normative_hierarchy import COUNTS, ILLEGAL, PACK_COUNTS, KnowledgeBase

KB = ROOT / KB_PATH
DOCS = ROOT / "docs/v4_norms"
CLI_REQUEST = {
    "span_m": 35.4, "rail_count": 3, "work_wind_m_s": 13.8, "park_wind_m_s": 30.0,
    "corrosion_env": "inland", "headroom_mm": 2180.0, "owner_overrides": {"guard_height_mm": 1300.0},
    "query": "护栏高度 防脱轨 1.5倍静载 10.9S高强螺栓", "engineering_release": False,
}


@pytest.fixture(scope="module")
def registry():
    return load_registry()


@pytest.fixture(scope="module")
def index(registry):
    return OfflineRAG(registry)


@pytest.fixture(scope="module")
def contract(registry):
    return decide(CLI_REQUEST, registry=registry)


@pytest.fixture
def vehicle():
    return json.loads((DOCS / "example_design.json").read_bytes())


def seal(payload):
    body = {k: v for k, v in payload.items() if k != "contract_sha256"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def test_original_loader_and_all_wave4b_hashes(monkeypatch):
    calls = []
    original = KnowledgeBase.load

    def observe(root):
        calls.append(root)
        return original(root=root)

    monkeypatch.setattr(KnowledgeBase, "load", staticmethod(observe))
    before = {f: sha256(f.read_bytes()).hexdigest() for f in (
        ROOT / RECEIPT, *ROOT.glob("LlmWpfPrototype/KnowledgeBase/*/*_key_rules.json"),
        *ROOT.glob("LlmWpfPrototype/KnowledgeBase/*/verified/*.md"),
    )}
    kb = load_baseline()
    assert len(calls) == 1 and isinstance(kb, KnowledgeBase)
    assert len(kb.records) == len({r.SourceId for r in kb.records}) == 272
    assert Counter(r.StoreId for r in kb.records) == COUNTS
    assert len(kb.rule_ids) == len(kb.query(store_id="standards")) == 54
    assert kb.audit()["rules_per_pack"] == PACK_COUNTS
    assert kb.evidence_sha256 == "7f0ef692869aaa7be1eddd3507e61749d2748568386e269fc9b6783bfebd3de2"
    receipt = json.loads((ROOT / RECEIPT).read_bytes())
    assert kb.store_sha256 == receipt["store_sha256"]
    assert len(kb.source_sha256) == 11
    for path in [*kb.source_sha256, *kb.rule_ids.values()]:
        expected = receipt["source_sha256"][path]
        assert sha256((calls[0] / path).read_bytes()).hexdigest() == expected
        lf = (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
        assert expected in {sha256(lf).hexdigest(), sha256(lf.replace(b"\n", b"\r\n")).hexdigest()}
    assert {f: sha256(f.read_bytes()).hexdigest() for f in before} == before


@pytest.mark.parametrize("target", [
    ROOT / RECEIPT, ROOT / CATALOG_PATH,
    ROOT / "LlmWpfPrototype/KnowledgeBase/GB_50429_2007/gb_50429_key_rules.json",
    ROOT / "LlmWpfPrototype/KnowledgeBase/JT_T_1430_2022/verified/05_safety_requirements.md",
    KB / "V4_GB_4053_1_2009.json", KB / "extensions/GB_50017_2017.json",
])
def test_modified_input_is_blocked_in_memory(monkeypatch, target):
    read = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: read(p) + (b" " if p == target else b""))
    with pytest.raises(ValueError, match="SHA-256"):
        load_registry()


def test_catalog_and_all_rules_are_anchored(registry):
    data = (ROOT / CATALOG_PATH).read_bytes()
    assert sha256(data.replace(b"\r\n", b"\n")).hexdigest() == CATALOG_SHA256
    catalog = registry.to_catalog()
    assert catalog == json.loads(data)
    assert catalog["engineering_release"] is False
    packs = registry.standard_packs
    assert len(packs) == len({p["pack_id"] for p in packs}) == 18
    assert Counter(p["layer"] for p in packs) == {BASELINE: 9, INCREMENTAL: 9}
    assert Counter(p["provenance_tier"] for p in packs) == {LOCAL: 9, PUBLIC: 9}
    assert {p["pack_id"]: p["rule_count"] for p in packs[:9]} == PACK_COUNTS
    assert sum(p["rule_count"] for p in packs[9:]) == catalog["incremental_rule_count"] == 28
    assert catalog["extension_rule_count"] == 17
    assert len(registry.by_id) == len(registry.rules) == catalog["indexed_rule_count"] == 99
    counts = Counter(r["pack_id"] for r in registry.rules)
    assert counts == {p["pack_id"]: p["indexed_rule_count"] for p in catalog["standard_packs"]}
    assert len(list(KB.glob("*.json"))) == 9
    assert len(list((KB / "extensions").glob("*.json"))) == 3
    for p in catalog["standard_packs"]:
        assert p["catalog_url"].startswith("https://")
        if p["layer"] == BASELINE:
            assert registry.knowledge.source_sha256[p["source"]] == p["sha256"]
        else:
            raw = (ROOT / p["source"]).read_bytes()
            assert sha256(raw.replace(b"\r\n", b"\n")).hexdigest() == p["sha256"]
            pack = json.loads(raw)
            assert pack["title"] and pack["title_en"] and pack["revision_notice"]
            assert pack["engineering_release"] is False
            assert {r["standard_code"] for r in pack["rules"]} == {s["code"] for s in pack["standards"]}
            params = {}
            for rule in pack["rules"]:
                assert rule["provenance_tier"] == PUBLIC and rule["clause"].startswith("目录主题")
                assert rule["topic"] and rule["key_limits"] and rule["keywords"] and rule["summary"]
                params.update(rule["numeric_limits"])
                params.update(rule.get("requirements", {}))
            assert params == pack["public_engineering_limits"]
    for rule in registry.rules:
        if rule["provenance_tier"] == LOCAL:
            assert rule["source"] == registry.knowledge.rule_ids[rule["evidence_rule_id"]]
            assert "/verified/" in rule["source"]
            assert (ROOT / rule["source"]).is_file()
    with pytest.raises(TypeError):
        registry.standard_packs[0]["rule_count"] = 0
    with pytest.raises(TypeError):
        registry.by_id["JT1430-01"]["numeric_limits"]["headroom_max_mm"] = 2300


def test_transition_dates_replacements_and_reference_scope(registry):
    packs = registry.catalog["standard_packs"][9:]
    assert all("2027-01-01" in p["superseded_by"] for p in packs[:2])
    assert {"2027-02-01", "2027-04-01"} <= set(
        part[:10] for part in packs[6]["revision_notice"].split("自 ")[1:]
    )
    assert all(str(n) in packs[4]["supersedes_note"] for n in range(1228, 1232))
    assert packs[4]["standards"][0]["effective_date"] == "2025-04-01"
    assert packs[5]["standards"][0]["effective_date"] == "2025-05-01"
    assert "2017" in packs[5]["supersedes_note"]
    assert len(packs[3]["standards"]) == 4
    for rule in registry.rules:
        if rule["pack_id"] == packs[3]["pack_id"]:
            assert (rule["role"], rule["bom"]) == ("Ref_Only", "Exclude")


@pytest.mark.parametrize("query,first", [
    ("1.5倍静载", "JT1430-EXT-STATIC"), ("1.25× 动载", "JT1430-EXT-DYNAMIC"),
    ("防脱轨", "JT1430-EXT-DERAIL"), ("6.1.4", "JT1430-EXT-DERAIL"),
    ("JT/T 1430—2022 A.4.4", "JT1430-EXT-STATIC"), ("A.4.3", "JT1430-EXT-DYNAMIC"),
    ("M20 10.9S", "V4-M20"), ("１０．９Ｓ Ｍ２０", "V4-M20"),
    ("JT/T 722", "V4-DFT"), ("沿海干膜厚度", "V4-DFT"),
    ("GB 4053.1 踏棍间距", "V4-LADDER-PITCH"), ("钢直梯宽度", "V4-LADDER-WIDTH"),
    ("GB 50017 表11.5.2", "GB50017-EXT-SPACING"), ("bolt_end_dist_ratio_d0", "GB50017-EXT-SPACING"),
    ("JT/T 646.2", "V4-BARRIER-PANEL"), ("JT/T 646.4—2025", "V4-BARRIER-CLOSED"),
    ("JTG/T 3360-01—2018", "V4-PARK-WIND"), ("GB/T 3098.6", "V4-STAINLESS"),
    ("HN200×100×5.5×8", "V4-TRACK"), ("headroom_max_mm", "JT1430-01"),
    ("净高", "JT1430-01"), ("工作风速", "JT1430-02"), ("JT1430-01", "JT1430-01"),
    ("GB/T 14689", "DRAW-01"), ("GB 50661 表5.4.2", "GB50661-EXT-FILLET"),
])
def test_bm25_top_hit(index, query, first):
    rows = index.search(query, 3)
    assert rows[0]["rule_id"] == first
    assert rows == sorted(rows, key=lambda x: (-x["score"], x["rule_id"]))
    assert rows[0]["score"] > 0 and rows[0]["snippet"] and len(rows) <= 3


def test_retrieval_boundaries(index, registry):
    hits = search_rules("ＧＢ　４０５３．１", registry=registry)
    assert len(hits) == 4 and {h["standard_code"] for h in hits} == {"GB 4053.1—2009"}
    assert not index.search("GB 4053.1-2025")
    assert not index.search("JT/T 722-1999")
    assert index.search("GB 50661 表5.4.2") == index.search("GB 50661 表 5.4.2")
    assert not index.search("GB 50661 5.4.2.1")
    assert not index.search("GB/T 1231", pack_id="JT_T_1430_2022")
    assert not index.search(" ") and not index.search("unknownxyzzz") and not index.search("净高", 0)
    assert index.search("JT/T 722") == index.search("ＪＴ／Ｔ ７２２")
    assert {r["rule_id"] for r in index.search(CLI_REQUEST["query"])} >= {
        "JT1430-EXT-GUARD", "JT1430-EXT-DERAIL", "JT1430-EXT-STATIC", "V4-M20"
    }
    with pytest.raises(ValueError):
        index.search("净高", -1)


def test_all_standard_codes_include_only_their_own_rules(index, registry):
    for pack in registry.catalog["standard_packs"]:
        if pack["pack_id"] == "GB_T_DRAWING_SPEC":
            continue
        for standard in pack.get("standards", [pack]):
            code = standard["code"]
            expected = {r["id"] for r in registry.rules if r["standard_code"] == code}
            for query in (code, code.rsplit("—", 1)[0]):
                found = {row["rule_id"] for row in index.search(query, 100)}
                assert expected and found == expected, code


def test_schema_and_trace(contract, registry):
    payload = contract.to_dict()
    assert set(payload) == {
        "schema", "engineering_release", "status", "request", "standard_packs", "governing_limits",
        "clause_traceability", "rag_hits", "conflicts", "waivers", "provenance_tiers", "contract_sha256",
    }
    assert payload == json.loads(contract.to_json())
    assert payload["schema"] == SCHEMA == "V4-NORM-CONTRACT-1"
    assert payload["status"] == "PASS" and payload["engineering_release"] is ENGINEERING_RELEASE is False
    assert payload["provenance_tiers"] == {LOCAL: 9, PUBLIC: 9}
    assert len(payload["standard_packs"]) == 18
    assert payload["rag_hits"] and not payload["conflicts"] and not payload["waivers"]
    assert payload["governing_limits"]["headroom_max_mm"] == {
        "key": "headroom_max_mm", "governing_value": 2200, "unit": "mm", "direction": "max",
        "governing_tier": "national_standard", "governing_source_id": "JT1430-01",
        "standard_code": "JT/T 1430—2022", "clause_ref": "4.3 表2",
        "provenance_tier": LOCAL, "overridden_clauses": [],
    }
    trace = contract.clause_traceability
    assert len({item["item_id"] for item in trace}) == len(trace) == len(contract.governing_limits)
    assert {item["parameter"] for item in trace} == set(contract.governing_limits)
    for item in trace:
        rule = registry.get(item["rule_id"])
        assert item["standard_code"] == rule["standard_code"]
        assert item["provenance_tier"] == rule["provenance_tier"]
        assert item["clause_ref"] and item["limit_text"] and item["category"]
    assert contract.limit("guard_height_mm") == 1300
    assert contract["governing_limits"]["guard_height_mm"]["governing_tier"] == "owner_contract"


def test_four_layers_tighten_monotonically(registry):
    c = decide(
        registry=registry, historical_case={"guard_height_mm": 1210},
        national_standard={"guard_height_mm": 1220}, enterprise_internal={"guard_height_mm": 1250},
        owner_contract={"guard_height_mm": 1300, "headroom_max_mm": 2100, "work_wind_m_s": 18,
                        "coating_dft_um": 350, "cage_required_height_mm": 2500, "motor_ip_min": "IP66"},
    )
    assert c.status == "PASS" and c.limit("guard_height_mm") == 1300
    assert c.limit("headroom_max_mm") == c.request["headroom_mm"] == 2100
    assert c.limit("motor_ip_min") == 66 and c.limit("cage_required_height_mm") == 2500
    assert c.limit("work_wind_m_s") == 18 and c.limit("coating_dft_um") == 350
    losers = c.governing_limits["guard_height_mm"]["overridden_clauses"]
    assert [(v["tier"], v["value"]) for v in losers[-3:]] == [
        ("historical_case", 1210), ("national_standard", 1220), ("enterprise_internal", 1250)
    ]
    assert c.verify()


def test_ties_and_enterprise_floor(registry):
    opts = {"enterprise_overrides": {"guard_height_mm": 1350}, "registry": registry}
    tie = decide(owner_overrides={"guard_height_mm": 1350}, **opts)
    assert tie.governing_limits["guard_height_mm"]["governing_tier"] == "owner_contract"
    weaker = decide(owner_overrides={"guard_height_mm": 1300}, **opts)
    assert weaker.limit("guard_height_mm") == 1350 and weaker.status == "CONFLICT_BLOCKED"
    assert weaker.conflicts[0]["governing_tier"] == "enterprise_internal"
    assert weaker.conflicts[0]["code"] == ILLEGAL


@pytest.mark.parametrize("key,value", [
    ("guard_height_mm", 1199), ("headroom_max_mm", 2201), ("headroom_min_mm", 1799),
    ("clear_width_min_mm", 799), ("clear_width_max_mm", 3001), ("kickplate_height_mm", 149),
    ("guard_gap_max_mm", 551), ("work_wind_m_s", 13.799), ("park_wind_m_s", 29.9),
    ("park_wind_pa", 799), ("dynamic_load_factor", 1.24), ("static_load_factor", 1.499),
    ("static_hold_minutes", 14), ("dynamic_cycles", 2), ("motor_ip_min", 64),
    ("control_cabinet_ip_min", "IP60"), ("button_box_ip_min", 53),
    ("bolt_end_dist_ratio_d0", 1.99), ("bolt_edge_dist_ratio_d0", 1.49),
    ("bolt_pitch_min_ratio_d0", 2.99), ("m20_hole_diameter_mm", 24),
    ("m20_10_9s_pretension_kn", 150), ("wrench_clearance_min_mm", 44),
    ("ladder_width_min_mm", 399), ("ladder_width_max_mm", 601),
    ("ladder_rung_pitch_min_mm", 224), ("ladder_rung_pitch_max_mm", 301),
    ("cage_required_height_mm", 3001), ("cage_start_height_min_mm", 2099),
    ("cage_start_height_max_mm", 3001), ("cage_diameter_min_mm", 649),
    ("cage_diameter_max_mm", 801), ("highway_transport_length_max_mm", 12501),
    ("highway_transport_width_max_mm", 2551), ("highway_transport_height_max_mm", 4001),
    ("coating_dft_um", 239), ("hanger_pullout_safety_factor_min", 1.99),
    ("wind_interlock_required", False), ("estop_required_each_station", False),
    ("anti_derail_hooks", False), ("wind_lock_clamps", False), ("drive_motor_mounts", False),
    ("end_buffers_and_limits", False), ("fillet_min_mm", 2), ("fatigue_fillet_grade_max", 3),
    ("entrance_kickplate_height_mm", 99), ("guard_horizontal_load_n_per_m", 999),
    ("rated_payload_min_kn", 14.9), ("point_load_min_kn", 3.4), ("bolt_grade_exclusive_min", 8.7),
    ("independent_brake_required", False), ("rail_brake_required", False),
    ("emergency_recovery_required", False), ("zinc_chromate_required", False),
    ("bolt_coating_required", False), ("no_residual_deformation", False),
])
def test_illegal_relaxation_does_not_mutate_floor(registry, key, value):
    c = decide(registry=registry, owner_overrides={key: value})
    assert c.status == "CONFLICT_BLOCKED" and len(c.conflicts) == 1 and not c.waivers
    conflict = c.conflicts[0]
    assert set(conflict) == {
        "code", "key", "requested_value", "governing_value", "requested_tier", "governing_tier",
        "governing_source_id", "standard_code", "clause_ref", "reason",
    }
    assert conflict["key"] == key and conflict["requested_tier"] == "owner_contract"
    assert conflict["code"] == "CONFLICT_ILLEGAL_RELAXATION"
    assert conflict["governing_value"] == c.limit(key) != conflict["requested_value"]
    assert conflict["standard_code"] and conflict["clause_ref"] and conflict["reason"]


@pytest.mark.parametrize("layer", ["historical_case", "national_standard", "enterprise_internal",
                                   "owner_contract"])
def test_no_layer_can_replace_a_floor(registry, layer):
    c = decide({layer: {"static_test_factor": 1.25, "motor_ip": "IP55"}}, registry=registry)
    assert len(c.conflicts) == 2 and c.status == "CONFLICT_BLOCKED"
    assert all(i["requested_tier"] == layer and i["code"] == ILLEGAL for i in c.conflicts)


@pytest.mark.parametrize("env,expected", [("inland", 240), ("industrial", 280), ("沿海", 320)])
def test_environment(registry, env, expected):
    c = decide(corrosion_env=env, registry=registry, owner_overrides={"coating_dft_min_um": expected - 1})
    assert c.status == "CONFLICT_BLOCKED" and c.limit("coating_dft_um") == expected


def test_waiver_is_explicit_and_never_removes_the_limit(registry, vehicle):
    assert decide(headroom_mm=2200, registry=registry).status == "PASS"
    for opts in ({}, {"historical_compatibility": True},
                 {"historical_compatibility": False, "allow_historical_waiver": True}):
        c = decide(registry=registry, headroom_mm=2250, **opts)
        assert not c.waivers and c.status == "CONFLICT_BLOCKED" and c.conflicts[0]["code"] == ILLEGAL
    hist = {"case_id": "case-21", "headroom_mm": 2275}
    waived = decide(historical_case=hist, allow_historical_waiver=True, registry=registry)
    assert waived.status == "WAIVER_REQUIRED" and not waived.conflicts
    assert waived.waivers[0]["requires_human_signoff"] is True
    assert waived.waivers[0]["case_id"] == "case-21" and waived.waivers[0]["requested_value"] == 2275
    assert waived.limit("headroom_max_mm") == 2200 and waived.verify()
    report = audit(dict(vehicle, headroom_mm=2275), waived)
    assert not report["overall_pass"] and report["status"] == "WAIVER_REQUIRED"
    assert report["violations"][0]["key"] == "headroom_max_mm"
    blocked = decide(headroom_mm=2250, allow_historical_waiver=True, guard_height_mm=1190, registry=registry)
    assert blocked.status == "CONFLICT_BLOCKED" and blocked.conflicts and blocked.waivers
    assert not audit(vehicle, blocked)["overall_pass"]
    for key in ("headroom_mm", "headroom_max_mm"):
        illegal = decide(owner_overrides={key: 2250}, allow_historical_waiver=True, registry=registry)
        assert illegal.conflicts and not illegal.waivers


def test_bounds_are_not_clamped_or_silently_ignored(registry):
    c = decide(registry=registry, headroom_mm=2180, owner_overrides={"headroom_max_mm": 2100},
               work_wind_m_s=12, clear_width_mm=790)
    assert {item["key"] for item in c.conflicts} == {
        "headroom_max_mm", "clear_width_min_mm", "work_wind_m_s"
    }
    assert c.request["headroom_mm"] == 2180 and c.verify()
    impossible = decide(ladder_width_min_mm=550, ladder_width_max_mm=540, registry=registry)
    assert impossible.status == "CONFLICT_BLOCKED"
    assert impossible.conflicts[0]["code"] == "CONFLICT_EMPTY_INTERVAL"
    assert impossible.verify()


@pytest.mark.parametrize("data", [
    {"owner_overrides": {"unknown_rule": 2}}, {"span_m": -1}, {"corrosion_env": "unknown"},
    {"headroom_mm": float("nan")}, {"work_wind_m_s": float("inf")}, {"motor_ip_min": "IP6X"},
    {"rail_count": True}, {"headroom_mm": False}, {"guard_height_mm": "1300"},
    {"allow_historical_waiver": "false"}, {"wind_interlock_required": 1},
    {"guard_height_min_mm": 1000, "guard_height_mm": 1300},
    {"owner_overrides": {"guard_height_mm": 1100}, "guard_height_mm": 1300},
    {"engineering_release": True}, {"engineering_release": 0}, {"engineering_release": None},
])
def test_reject_malformed_or_ambiguous_input(data, registry):
    with pytest.raises(ValueError):
        decide(data, registry=registry)


def test_determinism_replay_and_nested_immutability(registry, contract):
    copy = dict(reversed(list(CLI_REQUEST.items())))
    copy["owner_overrides"] = {"guard_height_mm": 1300}
    result = decide(copy, registry=registry)
    copy["owner_overrides"]["guard_height_mm"] = 990
    assert contract.limit("guard_height_mm") == result.limit("guard_height_mm") == 1300
    assert contract.contract_sha256 == seal(contract.to_dict()) == result.contract_sha256
    assert NormativeDesignContract.from_dict(json.loads(contract.to_json())) == contract
    assert verify_contract_sha256(contract) and contract.verify()
    assert decide(**dict(CLI_REQUEST, query="防脱轨"), registry=registry).contract_sha256 != result.contract_sha256
    with pytest.raises(TypeError):
        contract.governing_limits["guard_height_mm"]["governing_value"] = 900
    with pytest.raises(AttributeError):
        contract.engineering_release = True
    with pytest.raises(ValueError):
        replace(contract, engineering_release=True)


@pytest.mark.parametrize("field", ["governing_limits", "clause_traceability", "standard_packs",
                                   "rag_hits", "engineering_release", "status", "conflicts", "schema"])
def test_tamper_even_after_new_digest(field, contract, vehicle):
    payload = contract.to_dict()
    if field == "governing_limits":
        payload[field]["guard_height_mm"]["governing_value"] = 900
    elif field in ("clause_traceability", "standard_packs", "rag_hits"):
        payload[field].pop()
    else:
        payload[field] = {"engineering_release": True, "status": "OTHER",
                          "conflicts": [{"code": "fake"}], "schema": "bad"}[field]
    assert not verify_contract_sha256(payload)
    payload["contract_sha256"] = seal(payload)
    assert not verify_contract(payload)
    with pytest.raises(ValueError):
        audit(vehicle, payload)
    with pytest.raises(ValueError):
        NormativeDesignContract.from_dict(payload)


def test_complete_vehicle_audit(contract, vehicle):
    before = json.dumps(vehicle, sort_keys=True)
    report = audit(vehicle, contract.to_dict())
    assert report == audit(vehicle, contract)
    assert report["overall_pass"] and report["status"] == "PASS"
    assert report["engineering_release"] is False and report["contract_sha256"] == contract.contract_sha256
    assert not report["violations"] and not report["unverified"]
    assert not report["request_mismatches"] and not report["unassessed_fields"]
    assert report["coverage"]["checked"] == report["coverage"]["total"] == len(contract.governing_limits) + 1
    assert report["clause_coverage"] == 1 and report["coverage"]["covered_clauses"] > 20
    groups = report["coverage"]["by_provenance_tier"]
    assert set(groups) == {LOCAL, PUBLIC}
    assert sum(group["covered_clauses"] for group in groups.values()) == report["coverage"]["total_clauses"]
    assert all(c["standard_code"] and c["clause_ref"] and c["rule_id"] for c in report["checks"])
    assert next(c for c in report["checks"] if c["key"] == "fillet_min_mm")["governing_value"] == 6
    assert next(c for c in report["checks"] if c["key"] == "bolt_end_dist_ratio_d0")["actual"] == 2
    assert before == json.dumps(vehicle, sort_keys=True)
    with pytest.raises(ValueError):
        audit(dict(vehicle, engineering_release=True), contract)


def test_multiple_violations_and_all_segments(contract, vehicle):
    vehicle.update(headroom_mm=2230, clear_width_mm=799, guard_height_mm=1250, guard_gap_mm=550,
                   kickplate_height_mm=140, ladder_width_mm=610, ladder_rung_pitch_mm=224,
                   cage_present=False, cage_start_height_mm=2099, cage_diameter_mm=810,
                   bolt_end_distance_mm=43, bolt_edge_distance_mm=32, bolt_pitch_mm=65,
                   coating_dft_um=230, wind_interlock=False, estop_each_station=False,
                   motor_ip="IP64", control_cabinet_ip="IP60", work_wind_m_s=12,
                   site_reference_wind_m_s=35, static_load_factor=1.25, fillet_weld_mm=5, weld_grade=3,
                   independent_brake=False, rail_brake=False, hanger_pullout_safety_factor=1.9)
    vehicle["transport_segments"][1].update(length_mm=12501, width_mm=2551, height_mm=4001)
    for module in vehicle["safety_modules_summary"].values():
        module["count"] = 0
    report = audit(vehicle, contract)
    assert report["status"] == "FAIL" and not report["overall_pass"]
    assert report["clause_coverage"] == 1 and report["coverage"]["unverified"] == 0
    assert {c["key"] for c in report["violations"]} == {
        "headroom_max_mm", "clear_width_min_mm", "guard_height_mm", "guard_gap_max_mm",
        "kickplate_height_mm", "ladder_width_max_mm", "ladder_rung_pitch_min_mm",
        "cage_required_height_mm", "cage_start_height_min_mm", "cage_diameter_max_mm",
        "bolt_end_dist_ratio_d0", "bolt_edge_dist_ratio_d0", "bolt_pitch_min_ratio_d0",
        "coating_dft_um", "wind_interlock_required",
        "estop_required_each_station", "motor_ip_min", "control_cabinet_ip_min", "work_wind_m_s",
        "park_above_site_m_s", "static_load_factor", "fillet_min_mm", "fatigue_fillet_grade_max",
        "independent_brake_required", "rail_brake_required", "hanger_pullout_safety_factor_min",
        "highway_transport_length_max_mm", "highway_transport_width_max_mm",
        "highway_transport_height_max_mm", *vehicle["safety_modules_summary"],
    }


@pytest.mark.parametrize("thickness,dynamic,minimum", [
    (6, False, 3), (6, True, 5), (6.1, False, 5), (12, True, 5), (12.1, True, 6),
    (20, True, 6), (20.01, True, 8),
])
def test_fillet_table_and_stricter_contract(vehicle, contract, thickness, dynamic, minimum):
    vehicle.update(weld_thickness_mm=thickness, weld_dynamic=dynamic, fillet_weld_mm=minimum)
    assert audit(vehicle, contract)["overall_pass"]
    vehicle["fillet_weld_mm"] -= 0.1
    assert [c["key"] for c in audit(vehicle, contract)["violations"]] == ["fillet_min_mm"]


def test_absence_is_not_success_and_ip_is_not_decimal(contract, vehicle):
    empty = audit({}, contract)
    assert empty["status"] == "UNVERIFIED" and not empty["overall_pass"]
    assert empty["coverage"]["checked"] == 0 and empty["clause_coverage"] == 0
    vehicle["motor_ip"] = "IP67"
    del vehicle["transport_segments"][1]["height_mm"]
    del vehicle["site_reference_wind_m_s"]
    del vehicle["independent_brake"]
    report = audit(vehicle, contract)
    assert report["status"] == "UNVERIFIED" and 0 < report["clause_coverage"] < 1
    assert {c["key"] for c in report["unverified"]} == {
        "motor_ip_min", "highway_transport_height_max_mm", "park_above_site_m_s", "independent_brake_required"
    }
    vehicle.update(motor_ip="IP65/IP67", independent_brake=True, site_reference_wind_m_s=29)
    vehicle["transport_segments"][1]["height_mm"] = 4000
    assert audit(vehicle, contract)["overall_pass"]


def test_trigger_actual_hole_and_wrong_environment(contract, vehicle):
    vehicle["ladder_height_mm"] = 3000
    vehicle["cage_present"] = False
    assert audit(vehicle, contract)["violations"][0]["key"] == "cage_required_height_mm"
    vehicle["ladder_height_mm"] = 2999
    del vehicle["cage_start_height_mm"], vehicle["cage_diameter_mm"]
    low = audit(vehicle, contract)
    assert low["overall_pass"] and low["coverage"]["not_applicable"] == 4
    vehicle.update(bolt_hole_diameter_mm=24, corrosion_env="coastal")
    assert {c["key"] for c in audit(vehicle, contract)["violations"]} == {
        "bolt_end_dist_ratio_d0", "bolt_edge_dist_ratio_d0", "bolt_pitch_min_ratio_d0",
        "m20_hole_diameter_mm", "coating_dft_um"
    }


def test_m20_preload_scope_and_class(contract, vehicle):
    for change in ({"bolt_nominal_diameter_mm": 16}, {"bolt_grade": "12.9S"},
                   {"bolt_nominal_diameter_mm": None}, {"bolt_grade": "9.8"}):
        report = audit(dict(vehicle, **change), contract)
        assert not report["overall_pass"] and report["status"] == "UNVERIFIED"
        assert report["unverified"][0]["key"] == "m20_10_9s_pretension_kn"
    report = audit(dict(vehicle, bolt_grade="8.8"), contract)
    assert report["status"] == "FAIL"
    assert report["violations"][0]["key"] == "bolt_grade_exclusive_min"
    report = audit(dict(vehicle, bolt_end_dist_ratio_d0=4), contract)
    assert report["violations"][0]["key"] == "bolt_end_dist_ratio_d0"


def test_optional_procurement_and_input_identity(contract, vehicle):
    vehicle.update(track_beam_spec="HN200×100×5.5×8", al_extrusion_grade="6082-T6",
                   steel_grating_spec="G325/30/100", stainless_grade="A4-80", al_checker_plate_mm=5,
                   machining_linear_class="m", machining_geom_class="K", welding_linear_class="B",
                   welding_geom_class="F", sound_barrier_ref_bom_exclude=True)
    report = audit(vehicle, contract)
    assert report["overall_pass"] and not report["unassessed_fields"]
    assert report["coverage"]["checked"] == len(contract.governing_limits) + 11
    vehicle.update(stainless_grade="A2-50", al_checker_plate_mm=4, sound_barrier_ref_bom_exclude=False)
    report = audit(vehicle, contract)
    assert {v["key"] for v in report["violations"]} == {
        "stainless_grade_min", "al_checker_plate_min_mm", "sound_barrier_ref_bom_exclude",
    }
    vehicle.update(stainless_grade="A4-70", al_checker_plate_mm=5, sound_barrier_ref_bom_exclude=True,
                   track_beam_spec="other", span_m=36, rail_count=4, extra_measurement=2)
    report = audit(vehicle, contract)
    assert report["status"] == "UNVERIFIED" and not report["overall_pass"]
    assert report["unassessed_fields"] == ["extra_measurement"]
    assert report["unverified"][0]["key"] == "track_beam_spec"
    assert {m["key"] for m in report["request_mismatches"]} == {"span_m", "rail_count"}


def test_standalone_standard_library_reproducible(contract):
    # Exclude site packages. Use a new hash seed and fail on any networking attempt.
    code = """
import sys
sys.path[:0] = ['.', 'IntelligentDesignEngine/deep_span']
def offline(event, args):
    if event.startswith('socket.'):
        raise AssertionError(event)
sys.addaudithook(offline)
from v4_norms import adjudicate_normative_contract
import json
print(adjudicate_normative_contract(json.loads(sys.stdin.buffer.read())).contract_sha256)
"""
    result = subprocess.run([sys.executable, "-B", "-I", "-S", "-X", "utf8", "-c", code],
                            cwd=ROOT, input=json.dumps(CLI_REQUEST).encode(), capture_output=True,
                            check=True, timeout=30)
    assert result.stdout.decode().strip() == contract.contract_sha256


def test_all_outputs_vendor_neutral(contract, registry, vehicle):
    paths = [Path(__file__), *KB.parent.rglob("*"), *DOCS.rglob("*")]
    for p in paths:
        if p.is_file() and p.suffix in (".py", ".md", ".json"):
            assert not find_vendor_markers(p.read_text("utf-8")), p.name
    for data in (contract.to_json(), registry.to_catalog(), audit(vehicle, contract), list(map(str, registry.rules))):
        assert not find_vendor_markers(json.dumps(data, ensure_ascii=False))


@pytest.mark.parametrize("env,grade,dft,label", [
    ("inland", "C2", 240, "c2"), ("inland", "C3", 240, "C3"),
    ("inland", None, 240, "InLaNd"), ("inland", None, 240, "内陆"), ("inland", None, 240, "一般大气"),
    ("industrial", "C4", 280, "c4"), ("industrial", None, 280, "INDUSTRIAL"),
    ("industrial", None, 280, "工业"), ("industrial", None, 280, "工业大气"),
    ("coastal", "C5", 320, "C5"), ("coastal", "C5-M", 320, "c5-M"), ("coastal", "C5-I", 320, "C5-i"),
    ("coastal", "C5M", 320, "C5m"), ("coastal", "C5I", 320, "c5I"), ("coastal", "CX", 320, "cX"),
    ("coastal", None, 320, "Coastal"), ("coastal", None, 320, "沿海"), ("coastal", None, 320, "海洋"),
])
def test_coating_profile_through_contract_and_audit(registry, vehicle, env, grade, dft, label):
    raw = " " + label + " "
    profile = normalize_corrosion_env(raw)
    assert profile == dict(corrosion_env=env, iso_class=grade, dft_min_um=dft,
                           coating_standard="JT/T 722—2023", coating_spec=f"JT/T 722—2023 / {env} DFT {dft} um")
    assert bind_limits(registry, raw)["coating_dft_um"].baseline == dft
    contract = decide(corrosion_env=raw, registry=registry)
    assert contract.request["corrosion_env"] == env and contract.request.get("iso_class") == grade
    assert contract.limit("coating_dft_um") == dft and contract.status == "PASS"
    assert contract.engineering_release is False and len(contract.standard_packs) == 18
    assert not find_vendor_markers(contract.to_json())
    assert NormativeDesignContract.from_dict(json.loads(contract.to_json())) == contract
    design = dict(vehicle, corrosion_env=raw, coating_dft_um=dft)
    assert audit(design, contract)["overall_pass"]
    failed = audit(dict(design, corrosion_env=env, coating_dft_um=dft - 1), contract)
    assert [v["key"] for v in failed["violations"]] == ["coating_dft_um"]


@pytest.mark.parametrize("env,digest", [
    ("inland", "f0b649db8beb75553a10153bbb54f9ecbd13c3214dc8bfdfb7147f27618b006a"),
    ("industrial", "676d09ccb881f95c8f7c6bfa39cdbc9ec5cb7a534dae438b58a9e4067ed43526"),
    ("coastal", "9a0758f0d324ffa836e10b7a1657f655e42b430712dccfabd09dc2733077936d"),
])
def test_pre_iso_default_request_digests(registry, env, digest):
    c = decide(registry=registry, corrosion_env=env)
    assert "iso_class" not in c.request and c.contract_sha256 == digest and verify_contract(c)


@pytest.mark.parametrize("bad", ["C1", "C6", "C5 -M", "", " ", 4, None, True])
def test_unsupported_environment_fails_closed(registry, bad):
    with pytest.raises(ValueError, match="corrosion_env"):
        normalize_corrosion_env(bad)
    with pytest.raises(ValueError, match="corrosion_env"):
        bind_limits(registry, bad)


def test_iso_replay_rejects_conflicting_grade_even_if_resealed(registry):
    c = decide(registry=registry, corrosion_env="C4", owner_overrides={"coating_dft_um": 330})
    assert c.limit("coating_dft_um") == 330 and verify_contract(c)
    wrong = audit({"corrosion_env": "CX", "coating_dft_um": 350}, c)
    assert any(v["key"] == "coating_dft_um" for v in wrong["violations"])
    raw = c.to_dict()
    raw["request"]["iso_class"] = "C5"
    assert not verify_contract_sha256(raw)
    raw["contract_sha256"] = seal(raw)
    assert verify_contract_sha256(raw) and not verify_contract(raw)
    blocked = decide(registry=registry, corrosion_env="CX", owner_overrides={"coating_dft_um": 280})
    assert blocked.conflicts[0]["code"] == "CONFLICT_ILLEGAL_RELAXATION" and verify_contract(blocked)


def test_benchmark_replays_every_rule_and_all_adjudication_controls(registry):
    data = benchmark.run_benchmark()
    assert json.loads((DOCS / "v4_rag_benchmark_results.json").read_bytes()) == data
    report = (DOCS / "v4_rag_benchmark_report.md").read_text("utf-8")
    assert benchmark.render_report(data) == report
    assert not find_vendor_markers(report + json.dumps(data, ensure_ascii=False))
    assert data["engineering_release"] is False and data["api_calls"] == 0
    single = data["single_standard"]
    assert {r["gold_rule_id"] for r in single["cases"]} == set(registry.by_id)
    assert len(single["by_pack"]) == 18 and single["query_count"] == 99
    for name in (benchmark.BASELINE, benchmark.V4):
        for k in (1, 3, 5):
            hits = sum(r["gold_rule_id"] in r[name]["top_5"][:k] for r in single["cases"])
            assert single[name][f"recall_at_{k}"] == hits / len(single["cases"])
        rr = [1 / r[name]["rank"] if r[name]["rank"] else 0 for r in single["cases"]]
        assert single[name]["mrr"] == pytest.approx(sum(rr) / len(rr))
    multi = data["multi_hop"]
    assert multi["matching_contracts"] == multi["query_count"] >= 10
    for row in multi["cases"]:
        assert len({registry.get(c["gold_rule_id"])["pack_id"] for c in row["checks"]}) >= 2
    illegal, stricter = data["illegal_relaxation"], data["tightening"]
    assert illegal["blocked"] == illegal["attempts"] >= 20 and illegal["distinct_bounds"] == 56
    assert all(c["conflict_code"] == "CONFLICT_ILLEGAL_RELAXATION" and c["actual"] == c["expected"]
               for c in illegal["cases"])
    assert stricter["accepted"] == stricter["attempts"] > 0 and stricter["false_block_rate"] == 0
    assert data["bolt_grade_audit"]["status"] == "FAIL"


def test_exact_signed_rank_zero_and_tied_differences():
    assert benchmark._wilcoxon([0, 0])["p_value"] == 1
    assert benchmark._wilcoxon([Fraction(1, 2)] * 6 + [0])["p_value"] == 2 / 64
    result = benchmark._wilcoxon([Fraction(-1, 2), Fraction(1, 2), Fraction(2, 3), 0])
    assert result["statistic"] == 1.5 and result["p_value"] == 6 / 8
