"""V4 adjudication boundary. The frozen fallback is only for pre-merge checkouts."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
import hashlib
from importlib import import_module
import inspect
import json
from pathlib import Path
import re

from .schema import (canonical_json, canonical_sha256, enforce_non_release, enforce_research_tree, find_vendor_markers,
                     require, require_positive, to_plain, verify_payload_seal)

SCHEMA = "V4-NORM-CONTRACT-1"
PROVIDER = "IntelligentDesignEngine.deep_span.v4_norms"
LOCAL = "VERIFIED_FROM_LOCAL_PDF"
PUBLIC = "VERIFIED_PUBLIC_CATALOG"
CATALOG_SHA = "c25fae5d1097e7ea15d5d922c2d559518dd8a15aa045a7e45b839b3add7dc81f"
CATALOG_REF = "阶段 0 公开目录参数，条号待核"
DEFAULT_REQUEST = dict(span_m=35.4, rail_count=3, work_wind_m_s=13.8, park_wind_m_s=30.0,
                       corrosion_env="inland", headroom_mm=2180.0, owner_overrides={})
DEFAULT_QUERY = "净高 护栏高度 防脱轨 1.25倍动载 1.5倍静载 10.9S 高强螺栓 焊接"
# Baseline metadata only. Rule text and counts are always read from the verified KB.
BASELINE_METADATA = {
    "GB_4053_2_2009": ("2009-12-01", "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=B7F718E146FD63BA10C30637AB0E2686"),
    "GB_50017_2017": ("2018-07-01", "https://jncc.jinan.gov.cn/attach/0/c24799cca3194d3ba1d87c72caa1c3ef.pdf#page=2"),
    "GB_50429_2007": ("2008-03-01", "https://prpq.nea.gov.cn/uploads/file1/20240911/66e1071abaa30.pdf#page=27"),
    "GB_50661_2011": ("2012-08-01", "https://www.mohurd.gov.cn/gongkai/zc/wjk/art/2012/art_17339_208377.html"),
    "GB_T_1591_2018": ("2019-02-01", "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=D03B384873BCBA464E179A11EE14A89E"),
    "GB_T_3811_2008": ("2009-06-01", "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4F6CEE797EBFF2A3E3B96DC198AE18DA"),
    "GB_T_6728_2025": ("2026-03-01", "https://std.samr.gov.cn/gb/search/gbDetailed?id=3DBA2132869D0D16E06397BE0A0A8119"),
    "GB_T_DRAWING_SPEC": (None, "https://openstd.samr.gov.cn/"),
    "JT_T_1430_2022": ("2022-09-09", "https://std.samr.gov.cn/hb/search/stdHBDetailed?id=E3D422193A516ACDE05397BE0A0A1120"),
}


def validate_contract(contract):
    """Check the portable receipt without importing or re-running any provider."""
    if hasattr(contract, "to_dict"):
        contract = contract.to_dict()
    require(isinstance(contract, Mapping) and contract.get("schema") == SCHEMA, "invalid norm_contract schema")
    enforce_non_release(contract.get("engineering_release"), SCHEMA)
    enforce_research_tree(contract, SCHEMA)
    require(verify_payload_seal(contract, "contract_sha256"), "invalid contract_sha256")

    def records(name, keys):
        rows = contract.get(name)
        required = set(keys.split())
        require(isinstance(rows, (tuple, list)) and
                all(isinstance(row, Mapping) and required <= row.keys() for row in rows),
                "invalid norm_contract " + name)
        return rows

    packs = records("standard_packs", "pack_id code title layer status effective_date superseded_by "
                                      "catalog_url provenance_tier rule_count")
    records("clause_traceability", "item_id category parameter standard_code clause_ref rule_id limit_text provenance_tier")
    records("rag_hits", "rule_id pack_id standard_code clause_ref topic score provenance_tier snippet")
    records("conflicts", "code key requested_value governing_value requested_tier governing_tier "
                         "governing_source_id standard_code clause_ref reason")
    records("waivers", "code key reason")
    require(len(packs) == 18 and
            len({p["pack_id"] for p in packs}) == 18 and
            Counter(p["layer"] for p in packs) == {"baseline_v1_readonly": 9, "v4_incremental": 9},
            "expected 9 + 9 distinct standard packs")
    require(all(p["provenance_tier"] == (LOCAL if p["layer"] == "baseline_v1_readonly" else PUBLIC)
                and p["code"] and p["title"] and p["status"] and type(p["rule_count"]) is int
                and p["rule_count"] >= 0 for p in packs),
            "invalid standard metadata")
    require(Counter(p["provenance_tier"] for p in packs) == contract.get("provenance_tiers") ==
            {LOCAL: 9, PUBLIC: 9}, "invalid pack provenance tiers")
    require(isinstance(contract.get("request"), Mapping) and isinstance(contract.get("governing_limits"), Mapping),
            "incomplete norm_contract")
    keys = {"key", "governing_value", "unit", "direction", "governing_tier", "governing_source_id",
            "standard_code", "clause_ref", "provenance_tier", "overridden_clauses"}
    require(DEFAULT_REQUEST.keys() <= contract["request"].keys() and contract["clause_traceability"] and
            contract["governing_limits"] and all(
                isinstance(row, Mapping) and keys <= row.keys() and row["key"] == k and
                row["direction"] in ("min", "max", "required", "eq", "gt", "lt") and
                row["governing_tier"] in ("owner_contract", "enterprise_internal", "national_standard", "historical_case")
                and isinstance(row["overridden_clauses"], (tuple, list)) and
                type(row["governing_value"]) in (int, float, bool)
                for k, row in contract["governing_limits"].items()), "invalid contract request or governing limits")
    status = "CONFLICT_BLOCKED" if contract["conflicts"] else "WAIVER_REQUIRED" if contract["waivers"] else "PASS"
    require(contract.get("status") == status, "inconsistent norm_contract status")
    require(not find_vendor_markers(canonical_json(contract)), "non-neutral norm_contract")
    return contract


def adjudicate_normative_contract(request=None, **fields):
    """Accept either a JSON mapping or named inputs, as used by the CLI and both book writers."""
    require(request is None or isinstance(request, Mapping), "expected a normative request object")
    payload = dict(request or {})
    require(not set(payload).intersection(fields), "duplicate normative input")
    payload.update(fields)
    enforce_research_tree(payload, "norm request")
    enforce_non_release(payload.pop("engineering_release", False), "norm request")
    require(not find_vendor_markers(canonical_json(payload)), "non-neutral normative input")
    try:
        module = import_module(PROVIDER)
    except ImportError as exc:
        # A broken dependency in an installed provider must never activate the fallback.
        if exc.name != PROVIDER:
            raise
        result = _compatibility_contract(payload)
    else:
        fn = module.adjudicate_normative_contract
        params = inspect.signature(fn).parameters
        if "request" in params and "span_m" not in params:
            query = {"query": payload.pop("query")} if "query" in params and "query" in payload else {}
            result = fn(request=payload, **query)
        elif len(params) == 1 and next(iter(params.values())).kind in (
                inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
            result = fn(payload)
        else:
            result = fn(**payload)
        result = to_plain(result.to_dict() if hasattr(result, "to_dict") else result)
    return validate_contract(result)


def contract_for_bundle(bundle, norm_contract=None, **options):
    fixed = dict(span_m=bundle.span_mm / 1000., rail_count=len(bundle.rail_positions_mm),
                 headroom_mm=bundle.clear_headroom_mm)
    if norm_contract is not None:
        require(not options, "supply norm_contract or normative inputs")
        contract = validate_contract(norm_contract)
    else:
        require(all(options[k] == fixed[k] for k in fixed.keys() & options.keys()),
                "norm request cannot replace modeled geometry")
        contract = adjudicate_normative_contract({**fixed, "query": DEFAULT_QUERY, **options})
    for key, value in fixed.items():
        require(contract["request"].get(key) == value, f"norm_contract does not match bundle.{key}")
    return contract


def _knowledge():
    """Read through the unchanged KB verifier, including Windows text=auto checkouts."""
    from ... import ROOT
    from ...normative_hierarchy import KnowledgeBase
    try:
        return KnowledgeBase.load()
    except ValueError as exc:
        if str(exc) != "Wave 4B receipt mismatch" and not str(exc).startswith("knowledge source changed:"):
            raise
    ledger = ROOT / "docs/wave4b_kb_evidence.json"
    hashes = json.loads(ledger.read_bytes())["source_sha256"]

    class ReceiptPath(type(ROOT)):
        def read_bytes(self):
            raw = super().read_bytes()
            expected = hashes.get(self.relative_to(ROOT).as_posix())
            if self == ledger:
                return raw.replace(b"\r\n", b"\n")
            lf = raw.replace(b"\r\n", b"\n")
            return next((data for data in (raw, lf, lf.replace(b"\n", b"\r\n"))
                         if hashlib.sha256(data).hexdigest() == expected), raw)

    return KnowledgeBase.load(ReceiptPath(ROOT))


def _catalog():
    raw = Path(__file__).with_name("v4_stage0_catalog.json").read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha256(raw).hexdigest() == CATALOG_SHA, "stage 0 catalog SHA-256 mismatch")
    return json.loads(raw)


def _inventory(kb, catalog):
    from ... import ROOT
    from ...normative_hierarchy import PACK_COUNTS
    packs, rules = [], {}
    require(set(PACK_COUNTS) == set(catalog["existing_9_packs_readonly"]), "wrong baseline catalog")
    for pack_id in catalog["existing_9_packs_readonly"]:
        path, = (ROOT / "LlmWpfPrototype/KnowledgeBase" / pack_id).glob("*_key_rules.json")
        raw = path.read_bytes()
        lf = raw.replace(b"\r\n", b"\n")
        expected = kb.source_sha256[path.relative_to(ROOT).as_posix()]
        require(any(hashlib.sha256(x).hexdigest() == expected for x in (lf, lf.replace(b"\n", b"\r\n"))),
                "standard index changed after KB load")
        index = json.loads(raw)
        code = re.sub(r"-(\d{4})$", r"—\1", index["standard"])
        transition = pack_id == "GB_4053_2_2009"
        date, url = BASELINE_METADATA[pack_id]
        status = "TRANSITION_SUPERSEDED_2027_01_01" if transition else "CURRENT"
        if pack_id == "GB_T_DRAWING_SPEC":
            code, status = "GB/T 制图规范组合包", "BASELINE_COMPOSITE"
        packs.append(dict(pack_id=pack_id, code=code, title=index["name"].split("（")[0],
                          layer="baseline_v1_readonly", status=status, effective_date=date,
                          superseded_by="GB 4053.2—2025" if transition else None,
                          catalog_url=url, provenance_tier=LOCAL, rule_count=PACK_COUNTS[pack_id]))
        for rule in index["rules"]:
            rid = rule["id"]
            record = kb.get(rid)
            # Use the neutral index, never a workstation path or a raw drawing excerpt.
            snippet = rule.get("summary") or record.Title
            if pack_id == "GB_T_DRAWING_SPEC":
                snippet = rule["topic"]
            rules[rid] = dict(rule_id=rid, pack_id=pack_id, standard_code=code, clause_ref=rule["clause"],
                              topic=rule["topic"], provenance_tier=LOCAL, snippet=snippet[:230])
    for pack in catalog["incremental_9_packs_v4"]:
        pid, code = pack["pack_id"], pack["primary_code"]
        limits = pack["public_engineering_limits"]
        packs.append(dict(pack_id=pid, code=code, title=pack["title"], layer="v4_incremental",
                          status=pack["status"], effective_date=pack["effective_date"],
                          superseded_by=pack.get("superseded_by"), catalog_url=pack["catalog_url"],
                          provenance_tier=PUBLIC, rule_count=len(limits)))
        rules[pid] = dict(rule_id=pid, pack_id=pid, standard_code=code, clause_ref=CATALOG_REF,
                          topic=pack["title"], provenance_tier=PUBLIC,
                          snippet="，".join(f"{k}={v}" for k, v in limits.items()))
    return packs, rules


def _retrieve(rules, query):
    """Deterministic keyword and CJK bigram retrieval across both provenance tiers."""
    terms = set(re.findall(r"[a-z0-9]+(?:\.[0-9]+)*[a-z]*", query.casefold()))
    for word in re.findall(r"[\u4e00-\u9fff]+", query):
        terms.update(word[i:i+2] for i in range(len(word)-1))
        terms.add(word)
    hits = []
    for rule in rules.values():
        title = (rule["standard_code"] + " " + rule["topic"]).casefold()
        body = (rule["snippet"] + " " + rule["clause_ref"] + " " + rule["rule_id"]).casefold()
        score = sum((3 if t in title else 0) + (1 if t in body else 0) for t in terms)
        if score:
            hits.append(dict(rule, score=float(score)))
    return sorted(hits, key=lambda row: (-row["score"], row["rule_id"]))


def _compatibility_contract(payload):
    from ...normative_hierarchy import INDEXED_LIMITS, MAXIMA, Tier

    query = payload.get("query", "")
    require(isinstance(query, str), "query must be text")
    for tier, key in ((Tier.HISTORY, "historical_overrides"), (Tier.NATIONAL, "national_overrides"),
                      (Tier.ENTERPRISE, "enterprise_overrides"), (Tier.OWNER, "owner_overrides")):
        if tier.value in payload:
            require(key not in payload, "duplicate normative layer")
            payload[key] = payload.pop(tier.value)
    require(not set(payload) - set(DEFAULT_REQUEST) - {"enterprise_overrides", "historical_overrides",
            "national_overrides", "historical_case_id", "allow_historical_waiver", "historical_compatibility",
            "query", "top_k", "clear_width_mm"},
            "unsupported normative input")
    request = to_plain({**DEFAULT_REQUEST, **payload})
    for key in ("historical_compatibility", "allow_historical_waiver"):
        require(type(request.get(key, False)) is bool, key + " must be a boolean")
    depth = request.get("top_k", 8)
    require(type(depth) is int and depth >= 0, "invalid top_k")
    for key in ("span_m", "headroom_mm", "work_wind_m_s", "park_wind_m_s"):
        request[key] = require_positive(request[key], key)
    require(type(request["rail_count"]) is int and 2 <= request["rail_count"] <= 4, "rail_count must be 2, 3 or 4")
    env = request["corrosion_env"]
    require(isinstance(env, str), "invalid corrosion_env")
    env = {"沿海": "coastal", "内陆": "inland", "工业": "industrial"}.get(env, env.lower().strip())
    request["corrosion_env"] = env
    require(env in ("inland", "coastal", "industrial"), "unsupported corrosion_env")
    kb, catalog = _knowledge(), _catalog()
    packs, rules = _inventory(kb, catalog)
    limits, conflicts, waivers = {}, [], []
    priority = list(Tier)

    def add(key, val, source, tier=Tier.NATIONAL, clause=None, *, proposal=False):
        prior = limits.get(key)
        boolean = (prior and prior["direction"] == "required") or (not prior and type(val) is bool)
        if boolean:
            require(type(val) is bool, "expected boolean safety requirement")
            value = val
        else:
            if key.endswith("_ip_min") and isinstance(val, str):
                require(re.fullmatch(r"(?:IP)?[0-6][0-9]", val.upper()), "invalid IP code")
                val = int(val[-2:])
            value = require_positive(val, key)
        unit = next((u for suffix, u in (("_mm", "mm"), ("_kn", "kN"), ("_m_s", "m/s"), ("_pa", "Pa"),
                                        ("_um", "μm"), ("_mpa", "MPa"), ("_n_per_m", "N/m"), ("_n", "N"))
                     if key.endswith(suffix)), "—")
        maximum = key in MAXIMA or "_max_" in key or key.endswith("_max") or key == "cage_required_height_mm"
        direction = "max" if maximum else "min"
        if boolean:
            direction, unit = "required", ""
        elif key in ("m20_10_9s_pretension_kn", "m20_hole_diameter_mm"):
            direction = "eq"
        elif key.endswith("_ip_min"):
            require(value.is_integer() and value <= 69, "invalid IP code")
            unit = "IP"
        elif key == "guard_gap_max_mm":
            direction = "lt"
        elif key == "bolt_grade_exclusive_min":
            direction = "gt"
        elif key.endswith("_d0"):
            unit = "d0"
        elif key == "static_hold_minutes":
            unit = "min"
        elif key == "dynamic_cycles":
            require(value.is_integer(), "dynamic_cycles must be an integer")
            unit = "次"
        elif key == "fatigue_fillet_grade_max":
            require(value in (1, 2, 3), "weld quality grade must be 1, 2 or 3")
            unit = "级"
        rule = rules.get(source, prior)
        code = rule["standard_code"] if rule else "项目内控"
        ref = clause or (rule["clause_ref"] if rule else source)
        row = dict(key=key, governing_value=value, unit=unit, direction=direction, governing_tier=tier.value,
                   governing_source_id=source, standard_code=code, clause_ref=ref,
                   provenance_tier=rule["provenance_tier"] if rule else "PROJECT_INPUT", overridden_clauses=[])
        if prior:
            old = prior["governing_value"]
            delta = (value - old) * (-1 if direction in ("max", "lt") else 1)
            if direction == "eq" or (unit == "IP" and
                    (value // 10 < old // 10 or value % 10 < old % 10)):
                delta = -abs(value - old)
            if proposal and delta < 0:
                conflicts.append(dict(code="CONFLICT_ILLEGAL_RELAXATION", key=key, requested_value=value,
                                      requested_tier=tier.value, reason="拟放宽已生效的限值，保留原限值。",
                                      **{k: prior[k] for k in ("governing_value", "governing_tier",
                                                              "governing_source_id", "standard_code", "clause_ref")}))
            if delta < 0 or (delta == 0 and priority.index(tier) >= priority.index(prior["governing_tier"])):
                row, prior = prior, row
            row["overridden_clauses"].extend(prior["overridden_clauses"])
            row["overridden_clauses"].append(dict(source_id=prior["governing_source_id"],
                tier=prior["governing_tier"], value=prior["governing_value"],
                reason="同值按层级优先。" if not delta else "从严执行生效限值。"))
        limits[key] = row

    for rid, tier, values in INDEXED_LIMITS:
        for key, value in values.items():
            ref = {"JT1430-01": "4.3 表2", "JT1430-05": "6.2"}.get(rid)
            if rid == "JT1430-02":
                ref = ("5.1.4" if key == "work_wind_m_s" else "5.1.3" if key.endswith("_kn") else "5.1.2 表3")
            add(key, value, rid, tier, ref)
    add("m20_10_9s_pretension_kn", 155, "GB50017-08", clause="表11.4.2-2")
    add("m20_hole_diameter_mm", 22, "GB50017-08", clause="表11.5.1")
    for key, ratio in (("bolt_end_dist_ratio_d0", 2.), ("bolt_edge_dist_ratio_d0", 1.5),
                       ("bolt_pitch_min_ratio_d0", 3.)):
        add(key, ratio, "GB50017-08", clause="表11.5.2")
    add("clear_width_min_mm", 800, "JT1430-01", clause="4.3 表2")
    add("clear_width_max_mm", 3000, "JT1430-01", clause="4.3 表2")
    for key, value in (("kickplate_height_mm", 150), ("entrance_kickplate_height_mm", 100),
                       ("guard_gap_max_mm", 550)):
        add(key, value, "JT1430-05", clause="6.2.2")
    for key, value in (("bolt_grade_exclusive_min", 8.8), ("bolt_coating_required", True),
                       ("zinc_chromate_required", True)):
        add(key, value, "JT1430-03", clause="5.3.3.2")
    for key, value in (("control_cabinet_ip_min", 54), ("button_box_ip_min", 54), ("motor_ip_min", 65)):
        add(key, value, "JT1430-04", clause="5.4.4")
    for key, ref in (("emergency_recovery_required", "6.1.1"), ("independent_brake_required", "6.1.2"),
                     ("rail_brake_required", "6.1.4")):
        add(key, True, "JT1430-05", clause=ref)
    add("fillet_min_mm", 3, "GB50661-04", clause="表5.4.2")
    add("fillet_min_mm", 3, "GB50017-07", clause="表11.3.5")
    add("fatigue_fillet_grade_max", 2, "GB50661-01", clause="5.1.5")
    add("dynamic_cycles", 3, "JT1430-06", clause="附录A A.4.3")
    add("no_residual_deformation", True, "JT1430-06", clause="附录A A.4.4")
    for key, ref in (("anti_derail_hooks", "6.1.4"), ("wind_lock_clamps", "6.1.3"),
                     ("drive_motor_mounts", "6.1.2"), ("end_buffers_and_limits", "6.3、6.4")):
        add(key, True, "JT1430-05", Tier.ENTERPRISE, ref)
    add("dynamic_load_factor", 1.25, "JT1430-06", clause="附录A A.4.3")
    add("static_load_factor", 1.5, "JT1430-06", clause="附录A A.4.4")
    add("static_hold_minutes", 15, "JT1430-06", clause="附录A A.4.4")
    aliases = {"park_wind_m_s_baseline": "park_wind_m_s", "park_wind_pa_baseline": "park_wind_pa",
               "guard_height_min_mm": "guard_height_mm", "kickplate_height_min_mm": "kickplate_height_mm",
               "dynamic_test_factor": "dynamic_load_factor", "static_test_factor": "static_load_factor",
               "dynamic_factor": "dynamic_load_factor", "static_factor": "static_load_factor",
               "coating_dft_min_um": "coating_dft_um", "min_fillet_mm": "fillet_min_mm",
               "guard_height_general_mm": "guard_height_mm",
               "guard_height_elevated_mm": "guard_height_mm", f"coating_dft_{env}_um": "coating_dft_um"}
    for pack in catalog["incremental_9_packs_v4"]:
        for key, value in pack["public_engineering_limits"].items():
            if type(value) not in (float, int, bool) or (key.startswith("coating_dft_") and key not in aliases):
                continue
            if "typical" in key:
                continue
            tier = Tier.ENTERPRISE if key.startswith(("coating_", "park_wind", "hanger_", "wrench_",
                                                     "cage_required", "guard_horizontal_")) else Tier.NATIONAL
            add(aliases.get(key, key), value, pack["pack_id"], tier)
            if key == "guard_horizontal_load_n_per_m":
                add("guard_load_n_per_m", value, pack["pack_id"], tier)

    design_wind = {key: limits[key]["governing_value"] for key in ("work_wind_m_s", "park_wind_m_s")}
    for name, tier in (("historical_overrides", Tier.HISTORY), ("national_overrides", Tier.NATIONAL),
                       ("enterprise_overrides", Tier.ENTERPRISE), ("owner_overrides", Tier.OWNER)):
        inputs = request.get(name, {})
        require(isinstance(inputs, Mapping), f"{name} must be an object")
        if tier == Tier.OWNER:
            for key, base in design_wind.items():
                if key in payload and request[key] != base:
                    add(key, request[key], "request." + key, tier, proposal=True)
        canonical = {}
        for key, value in sorted(inputs.items()):
            if key in ("headroom_mm", "clear_width_mm", "case_id") and tier == Tier.HISTORY:
                canonical[key] = value
                continue
            key = aliases.get(key, key)
            require(key in limits, "unknown normative limit")
            require(key not in canonical, "duplicate normative limit alias")
            canonical[key] = value
            add(key, value, f"{tier.value}.{key}", tier, proposal=True)
        if name in request:
            request[name] = canonical
    for mode in ("work", "park"):
        speed = limits[mode + "_wind_m_s"]["governing_value"]
        add(mode + "_wind_pa", .625 * speed ** 2, "GB3811-05", clause="4.2 风压换算")
    for dim in ("headroom", "clear_width", "ladder_width", "ladder_rung_pitch", "cage_start_height", "cage_diameter"):
        low, high = (limits[f"{dim}_{side}_mm"] for side in ("min", "max"))
        lo, hi = low["governing_value"], high["governing_value"]
        if lo > hi:
            conflicts.append(dict(high, code="CONFLICT_EMPTY_INTERVAL", requested_value=lo,
                                  requested_tier=low["governing_tier"], reason="上下限无交集。"))
            continue
        if dim == "headroom" and "headroom_mm" not in payload:
            request["headroom_mm"] = min(hi, max(lo, request["headroom_mm"]))
        for values, tier in ((request, Tier.OWNER), (request.get("historical_overrides", {}), Tier.HISTORY)):
            if dim + "_mm" not in values:
                continue
            actual = require_positive(values[dim + "_mm"], dim)
            if lo <= actual <= hi:
                continue
            row = low if actual < lo else high
            detail = {k: row[k] for k in ("key", "governing_value", "governing_tier", "governing_source_id",
                                           "standard_code", "clause_ref")}
            if (dim == "headroom" and actual > 2200 and request.get("allow_historical_waiver")
                    and request.get("historical_compatibility", True)):
                waivers.append(dict(detail, requested_value=actual, code="HISTORICAL_HEADROOM",
                                    requires_human_signoff=True, reason="历史净高超限，须人工签审。"))
            else:
                conflicts.append(dict(detail, code="CONFLICT_ILLEGAL_RELAXATION", requested_value=actual,
                                      requested_tier=tier.value, reason="申报尺寸超出有效区间。"))
    trace = []
    for key, row in sorted(limits.items()):
        category = "geometry" if key.endswith("_mm") else "loads" if key.endswith(("_kn", "_pa", "_m_s")) else "design"
        op = {"max": "≤", "min": "≥", "eq": "=", "lt": "<", "gt": ">", "required": "必需"}[row["direction"]]
        trace.append(dict(item_id="TR-" + key.removesuffix("_mm").replace("_", "-").upper(), category=category,
                          parameter=key, rule_id=row["governing_source_id"],
                          limit_text=f"{op} {row['governing_value']:g} {row['unit']}",
                          **{k: row[k] for k in ("standard_code", "clause_ref", "provenance_tier")}))
    result = dict(schema=SCHEMA, engineering_release=False, request=request, standard_packs=packs,
                  governing_limits=limits, clause_traceability=trace, rag_hits=_retrieve(rules, query)[:depth],
                  conflicts=conflicts, waivers=waivers, provenance_tiers={LOCAL: 9, PUBLIC: 9},
                  status="CONFLICT_BLOCKED" if conflicts else "WAIVER_REQUIRED" if waivers else "PASS")
    result["contract_sha256"] = canonical_sha256(result)
    return result
