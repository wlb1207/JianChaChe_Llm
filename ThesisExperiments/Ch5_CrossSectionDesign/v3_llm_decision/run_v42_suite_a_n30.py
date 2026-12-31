"""Paired Suite A benchmark. Use --mock-llm for a network-free rule replay.

Each non-cached live job makes one synchronous POST. There is no client retry,
redirect, background work, native solver or dependency on a writable V3 archive.
"""
from __future__ import annotations

import argparse
import csv
from functools import lru_cache
from hashlib import sha256
from http.client import HTTPSConnection
import io
import json
import math
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import v42_suite_a_n30_protocol as protocol
from v42_suite_a_n30_protocol import (
    BLOCKED, ILLEGAL, PROTOCOL_VERSION, arbitrate, canonical,
    compute_suite_a_ref_signatures, digest, find_vendor_markers, verify_no_leakage,
)
from run_v3_heldout_benchmark import _postprocess_llm_suite_a, _score_suite_a_case, rule_parse_v3
from v2_1.requirement_contract import normalize_requirement

RULE = "rule_v3_upgraded"
MODELS = ("gpt-6-astra", "gpt-6.1-sol", "gpt-5.6-terra")
V3_PATH = HERE / "results" / "checkpoint_suite_a.jsonl"
V3_LF_SHA256 = "c64d255658cc46049eaab53852a37be52111b02d35260a4688a7facd9f5b2cb3"
V3_SYSTEM_SHA256 = "929fa43e15f4bd37998d02809b3d5829676a56e03c32311ca2b901fd6af691f3"
CHECKPOINT_NAME = "checkpoint_v42_suite_a_n30.jsonl"
PREFIX = "v42_suite_a_n30_"
REPORT = "V42_SUITE_A_N30_REPORT.md"


class BenchmarkError(RuntimeError):
    """Messages are fixed diagnostics, never raw provider content."""


class BudgetExhausted(BenchmarkError):
    pass


# V3 prompt frozen at 273e338. Later rail wording changes its recorded hash.
@lru_cache(maxsize=1)
def historical_system_prompt() -> str:
    kb_path = protocol.ROOT / "LlmWpfPrototype/KnowledgeBase/JT_T_1430_2022/jt_t_1430_key_rules.json"
    kb = kb_path.read_text(encoding="utf-8")[:2600]
    prompt = (
        "你是单层不可伸缩式桥梁检查车（JC-GD-NG，32°对称斜臂桁架）智能设计系统的工程需求解析专家。\n"
        "本地行业标准知识库 JT/T 1430-2022 摘要：\n"
        f"{kb}\n\n"
        "严格解析规范：\n"
        "1. 长度统一换算为 mm，质量软上限统一换算为 kg。额定载荷同时输出 rated_load_value 和 rated_load_unit，保留客户原始数值及单位（kg、吨、kN 或 N），程序按 g=9.80665 精确换算，禁止提前把重力加速度近似成 9.81。\n"
        "2. rail_mode 语义：\"fixed\"=桥底已有既有/老轨道不可改动（必须读取 rail_gauge_mm）；\"free\"=新建桥尚未装轨道或允许推荐轨距（rail_gauge_mm 置 null 且不算缺失）；未明确轨道状态时置 null 并追问。\n"
        "3. 严禁编造缺失参数！若客户未提供底宽、桥面总宽、梁高、踏板距梁底净高、额定载荷、检修目标区域或固定轨距值，对应字段必须填 null（列表为空数组），并在 missing_fields 与 clarification_questions 中列出具体中文追问，绝对不要瞎填默认值。\n"
        "4. 多轮补充对话时，以给定 current_state 为基础合并更新：保留未改字段；若客户说“追加/还要检修某部位”则取并集，“只/仅检修某部位”则替换，“取消/不检修某部位”则移除。\n"
        "5. 扁平流线型钢箱梁（带风嘴）将 is_streamlined_box 设为 true，web_top_width_mm 置 null，若给出风嘴高度则填 nose_tip_height_mm（否则置 null）。\n"
        "6. inspection_targets 仅从 [\"soffit\", \"web\", \"wing_soffit\"] 选取（对应梁底/底板、斜腹板/腹板、翼缘底面；“全断面/全截面”表示三项全选）。仅用于描述几何尺寸的“底板宽/腹板顶宽/梁底净高”本身不代表检修目标。\n"
        "7. hard_locks 从 [\"rail_gauge\", \"inspection_coverage\"] 选取；design_locks 额外记录客户锁定的构件条件（如 \"hard_mass_cap\"、\"plate_material\"、\"plate_thickness\"、\"chord_section\"）；soft_mass_cap_kg 记录客户期望的质量上限（kg，无则 null）；soft_mass_waivable 为布尔值（明确允许安全冲突时让步则为 true，否则 false）；mass_cap_mode 从 \"none\" | \"hard\" | \"soft_waivable\" | \"pending\" 中选（当用户说明质量口径或是否允许超重尚待核实时必须填 \"pending\"）；mass_cap_scope 从 \"suspended_model\" | \"whole_vehicle_with_travel\" | \"unspecified\" 中选（无质量上限时置 null）；requires_local_zone_check 为布尔值（客户强调端塔登临/P16出入口盖板/局部踩踏复核时置 true）。\n"
        "8. 仅输出单个严格合法 JSON 对象，字段必须包含：\n"
        "bottom_width_mm, web_top_width_mm, deck_total_width_mm, girder_height_mm, is_streamlined_box, nose_tip_height_mm, "
        "rail_mode, rail_gauge_mm, walkway_to_soffit_mm, rated_load_kn, inspection_targets, hard_locks, design_locks, "
        "soft_mass_cap_kg, soft_mass_waivable, mass_cap_mode, mass_cap_scope, requires_local_zone_check, "
        "rated_load_value, rated_load_unit, missing_fields, clarification_questions, note。"
    )
    if sha256(prompt.encode()).hexdigest() != V3_SYSTEM_SHA256:
        raise BenchmarkError("Sealed V3 prompt mismatch")
    return prompt


# No per-case examples, task identifiers, group names, answers or thresholds.
V4_INSTRUCTIONS = """
9. 对话按时间顺序合并，明确撤销的数值、范围、上限性质不再生效。只输出最后有效要求。
10. 另输出 norm_request 对象。只提取业主实际提出的条件，即使与标准冲突也要保留原值，
不得替业主修正、默认补齐、代作仲裁。没有额外条件时为 {"owner_overrides":{}}。
明确的 ISO 12944 等级填在 norm_request.corrosion_env，保留等级代码。
norm_request.owner_overrides 仅填有明确要求的数值，可用下列字段：
guard_height_mm 护栏高度，headroom_mm 明确指定的交工净高（同时更新 walkway_to_soffit_mm），
headroom_min_mm 净高下限，bolt_grade_exclusive_min 螺栓等级必须高于的门槛，
dynamic_load_factor 动载试验倍数，coating_dft_um 干膜厚度，work_wind_m_s 作业设计风速，
park_wind_m_s 非工作设计风速，kickplate_height_mm 一般踢脚板高度，
entrance_kickplate_height_mm 出入口踢脚板高度。普通桥梁几何净高只填 walkway_to_soffit_mm。
11. 两个附加字段放在顶层，未提出时填 null。实际拟用拼接螺栓的等级填 splice_bolt_grade，
钢桁架跨中挠度限值 L/n 的分母填 midspan_divisor。不要把等级门槛与实物等级混用。
"""


def prompts(task):
    system = historical_system_prompt()
    if task["id"] not in ORIGINAL_IDS:
        system += V4_INSTRUCTIONS
    text, current = task["text"], task["current_state"]
    if current is None:
        user = f"客户首轮需求原文：\n{text}"
    else:
        user = (
            f"已有当前结构化需求状态 current_state：\n{json.dumps(current, ensure_ascii=False, indent=2)}\n\n"
            f"客户最新补充/修改原文：\n{text}\n\n"
            "请在 current_state 基础上准确合并更新并重新检查是否仍有缺失字段。"
        )
    if find_vendor_markers(system + user):
        raise BenchmarkError("Non-neutral prompt")
    return system, user


ORIGINAL_IDS = frozenset(t["id"] for t in protocol.v3.SUITE_A_TASKS)
# Field-local grammar shared across tasks. Only text is available to this hook.
_LENGTH = r"(\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|公分|米)(?![a-z/])"
_SPEED = r"(\d+(?:\.\d+)?)\s*(?:m/s|米/秒)"
_NUMBER = r"(\d+(?:\.\d+)?)"
_GAP = r"[^\d，,。；;\n]{0,15}"
_MM = {"m": 1000, "米": 1000, "cm": 10, "厘米": 10, "公分": 10, "mm": 1, "毫米": 1}
_PATTERNS = {
    "guard_height_mm": (r"(?:防护)?(?:栏杆|护栏)", _LENGTH),
    "headroom_min_mm": (r"净高(?:下限|最小值)", _LENGTH),
    "bolt_grade_exclusive_min": (r"(?:性能等级|螺栓等级)(?:须|必须)?(?:高于|大于|>)", _NUMBER),
    "dynamic_load_factor": (r"动载(?:荷)?(?:试验|系数)", _NUMBER + r"\s*倍?"),
    "coating_dft_um": (r"(?:干膜(?:总)?厚度|DFT)", _NUMBER + r"\s*(?:μm|µm|um|微米)"),
    "work_wind_m_s": (r"(?:作业|(?<!非)工作)(?:设计|抗)?风(?:速)?", _SPEED),
    "park_wind_m_s": (r"(?:非工作|停放|停机|驻车)(?:设计|抗)?风(?:速)?", _SPEED),
    "kickplate_height_mm": (r"(?:踢脚板|挡脚板)", _LENGTH),
}


def rule_norm_intent(text):
    """Parse numeric proposals, never a disposition. Never clamp an unsafe observation."""
    request, overrides = {}, {}
    evidence = {"midspan_divisor": None, "splice_bolt_grade": None}
    for match in re.finditer(r"(?<![A-Za-z0-9])(C[2345X])(?![A-Za-z0-9])", text, re.I):
        request["corrosion_env"] = match[1].upper()
    for clause in re.split(r"[，,。；;\n]", text):
        for key, (label, quantity) in _PATTERNS.items():
            match = re.search(label + _GAP + quantity, clause, re.I)
            if match:
                if key == "kickplate_height_mm" and re.search("出入口|入口|门口", clause):
                    key = "entrance_kickplate_height_mm"
                value = float(match[1])
                overrides[key] = value * _MM[match[2].lower()] if quantity == _LENGTH else value
        if "净高" in clause and not re.search("净高(?:下限|最小值)", clause):
            match = re.search(r"净高" + _GAP + _LENGTH, clause, re.I)
            # An observation is still sent to V4 even when it is not a proposed acceptance term.
            if match and re.search(r"交工尺寸|验收尺寸|交付净高", text):
                overrides["headroom_mm"] = float(match[1]) * _MM[match[2].lower()]
        grade = re.search(_NUMBER + r"\s*级(?:高强|拼接|连接)*螺栓", clause)
        if grade:
            evidence["splice_bolt_grade"] = float(grade[1])
        ratio = re.search(r"跨中(?:竖向|静)?挠度" + _GAP + r"L\s*/\s*" + _NUMBER, clause, re.I)
        if ratio:
            evidence["midspan_divisor"] = float(ratio[1])
    return dict(norm_request=dict(request, owner_overrides=overrides), **evidence)


def rule_prediction(text, current_state):
    return {**rule_parse_v3(text, current_state), **rule_norm_intent(text)}


# Only these bounded numbers, booleans and enumerations may reach a checkpoint.
# Neither free-form notes, model metadata, returned headers nor exception strings are retained.
_NUMERIC = ("bottom_width_mm", "web_top_width_mm", "deck_total_width_mm", "girder_height_mm",
            "nose_tip_height_mm", "rail_gauge_mm", "walkway_to_soffit_mm", "rated_load_kn",
            "soft_mass_cap_kg", "midspan_divisor", "splice_bolt_grade")
_ENUMS = {
    "rail_mode": {None, "fixed", "free"},
    "mass_cap_mode": {"none", "pending", "hard", "soft_waivable"},
    "mass_cap_scope": {None, "suspended_model", "whole_vehicle_with_travel", "unspecified"},
}
_LOCKS = {"inspection_coverage", "rail_gauge"}
_SETS = {"hard_locks": _LOCKS, "inspection_targets": set(protocol.ALL),
         "design_locks": _LOCKS | {"plate_material", "plate_thickness", "chord_section", "hard_mass_cap"}}
_BOOLEANS = ("soft_mass_waivable", "is_streamlined_box", "requires_local_zone_check")
_ALLOWED_OVERRIDES = set(_PATTERNS) | {"headroom_mm", "entrance_kickplate_height_mm"}
_INVALID = {"invalid_response": True}


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1_000_000:
        raise ValueError("Invalid quantity")
    return value


def safe_prediction(raw):
    if not isinstance(raw, dict) or raw.get("engineering_release", False) is not False:
        raise ValueError("Invalid prediction")
    result = {k: _number(raw[k]) if raw.get(k) is not None else None for k in _NUMERIC}
    for key in _BOOLEANS:
        if type(raw.get(key)) is not bool:
            raise ValueError("Invalid boolean")
        result[key] = raw[key]
    for key, allowed in _ENUMS.items():
        if raw.get(key) not in allowed:
            raise ValueError("Unknown category")
        result[key] = raw.get(key)
    for key, allowed in _SETS.items():
        items = raw.get(key)
        if not isinstance(items, list) or not set(items) <= allowed:
            raise ValueError("Invalid set")
        result[key] = sorted(set(items))
    norm = raw.get("norm_request", {"owner_overrides": {}})
    if not isinstance(norm, dict) or set(norm) - {"corrosion_env", "owner_overrides"}:
        raise ValueError("Unsupported normative request")
    overrides = norm.get("owner_overrides")
    if not isinstance(overrides, dict) or not set(overrides) <= _ALLOWED_OVERRIDES:
        raise ValueError("Unsupported owner overrides")
    request = {"owner_overrides": {k: _number(v) for k, v in overrides.items()}}
    if norm.get("corrosion_env") is not None:
        env = norm["corrosion_env"].strip().upper()
        if env not in {"C2", "C3", "C4", "C5", "CX"}:
            raise ValueError("Unsupported corrosion class")
        request["corrosion_env"] = env
    result["norm_request"] = request
    return result


def normalize_response(raw, task):
    """Preserve the historical quantity contract and avoid first-mention dialogue overrides."""
    try:
        if not isinstance(raw, dict):
            return _INVALID
        if task["id"] not in ORIGINAL_IDS and "norm_request" not in raw:
            return _INVALID
        # Validate before v2.1 can coerce an invalid quantity to null or text to
        # a boolean. Discard every free-text field before further processing.
        projected = safe_prediction(raw)
        if raw.get("rated_load_value") is not None:
            unit = raw.get("rated_load_unit")
            if unit not in ("kN", "kn", "N", "t", "kg", "吨", "千牛", "公斤", "千克"):
                return _INVALID
            projected.update(rated_load_value=_number(raw["rated_load_value"]), rated_load_unit=unit)
        raw = projected
        if task["id"] in ORIGINAL_IDS:
            # V3 used v2.1 before it began rewriting layout facts. Keep only the
            # original role-aware quantity updates, then derive the structural locks.
            quantities = normalize_requirement(raw, task["text"], task["current_state"])["requirement"]
            for key in ("rated_load_kn", "soft_mass_cap_kg", "soft_mass_waivable"):
                if key in quantities:
                    raw[key] = quantities[key]
            raw.pop("rated_load_value", None)
            raw.pop("rated_load_unit", None)
        # The model resolves chronology on P19..30. Normalize its final value/unit
        # and derive V3 locks without re-applying retracted clauses to the final state.
        return safe_prediction(_postprocess_llm_suite_a(raw, "", None))
    except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError):
        return _INVALID


def verified_v3_rows(path=V3_PATH):
    """Pin the complete historical checkpoint, accepting only LF/CRLF checkout differences."""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    if sha256(data).hexdigest() != V3_LF_SHA256:
        raise BenchmarkError("V3 checkpoint digest mismatch")
    tasks = {t["id"]: t for t in protocol.v3.SUITE_A_TASKS}
    rows = {}
    for line in data.splitlines():
        row = json.loads(line)
        arm, task_id, payload = row["arm"], row["task_id"], row["payload"]
        meta = payload["meta"]
        if (task_id not in tasks or payload["id"] != task_id or (arm, task_id) in rows
                or payload["group"] != tasks[task_id]["group"] or meta["attempt"] != 1
                or meta["requested_model"] != arm or meta["returned_model"] != arm
                or meta["system_prompt_sha256_16"] != V3_SYSTEM_SHA256[:16]):
            raise BenchmarkError("V3 row provenance mismatch")
        normalized = safe_prediction(payload["normalized"])
        if normalize_response(payload["raw_parsed"], tasks[task_id]) != normalized:
            raise BenchmarkError("V3 normalized prediction failed replay")
        rows[arm, task_id] = normalized
    return rows


def live_request(model, system, user):
    """One HTTPS request. Do not use the old two-attempt helper or retain its raw metadata."""
    from llm_closed_loop_engine import resolve_llm_config

    try:
        base, _, credential = resolve_llm_config()
        url = urlsplit(base)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.query or url.fragment or not credential):
            raise ValueError
        body = {
            "model": model, "messages": [{"role": "system", "content": system},
                                         {"role": "user", "content": user}],
            "response_format": {"type": "json_object"}, "temperature": 0.0, "max_tokens": 1100,
        }
        connection = HTTPSConnection(url.hostname, url.port, timeout=120)
        try:
            connection.request("POST", url.path.rstrip("/") + "/chat/completions",
                               json.dumps(body).encode("utf-8"),
                               {"Content-Type": "application/json", "Authorization": "Bearer " + credential})
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError
            envelope = json.loads(response.read(2_000_000))
        finally:
            connection.close()
        if envelope.get("model") != model:
            raise ValueError
        content = envelope["choices"][0]["message"]["content"]
    except Exception:
        raise BenchmarkError("Live request failed or model identity mismatched. Resume from checkpoint.") from None
    try:
        return json.loads(content)
    except (ValueError, TypeError):
        return None  # a paid malformed model answer is a miss, not a free retry


def _signed(payload):
    return {**payload, "record_sha256": digest(payload)}


def _record(arm, task_id, source, prompt_hash, system_hash, parsed):
    # Fresh and resumed records must serialize identically. Do not reorder the
    # original current_state objects used to reconstruct byte-exact V3 prompts.
    return json.loads(canonical(_signed({
        "protocol_version": PROTOCOL_VERSION, "arm": arm, "task_id": task_id, "source": source,
        "prompt_sha256": prompt_hash, "system_prompt_sha256": system_hash, "parsed": parsed,
        "engineering_release": False,
    })))


def _cache_key(row):
    return row["arm"], row["task_id"], row["source"], row["prompt_sha256"]


def read_checkpoint(path):
    """Fail closed on damage. A stale but authentic prompt is never a cache hit."""
    cache = {}
    if path.is_symlink():
        raise BenchmarkError("Refusing a linked checkpoint")
    if not path.exists():
        return cache
    if not path.is_file() or path.stat().st_nlink != 1:
        raise BenchmarkError("Checkpoint must be an unlinked regular file")
    with path.open("rb") as stream:
        for i, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
                parsed = row["parsed"]
                valid = (row["arm"] in MODELS and row["source"] in {"live", "mock_rule_replay", "v3_checkpoint"}
                         and row["task_id"] in {t["id"] for t in protocol.SUITE_A_TASKS}
                         and all(re.fullmatch("[0-9a-f]{64}", row[k])
                                 for k in ("prompt_sha256", "system_prompt_sha256"))
                         and (parsed == _INVALID or parsed == safe_prediction(parsed)))
                rebuilt = _record(row["arm"], row["task_id"], row["source"], row["prompt_sha256"],
                                  row["system_prompt_sha256"], parsed)
                if not valid or canonical(row) != canonical(rebuilt) or _cache_key(row) in cache:
                    raise ValueError
            except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
                raise BenchmarkError(f"Invalid checkpoint row {i}. Original file preserved.") from None
            cache[_cache_key(row)] = row
    return cache


def append_checkpoint(path, row):
    with path.open("a+b") as stream:
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                stream.write(b"\n")
        stream.write(canonical(row).encode("utf-8") + b"\n")
        stream.flush()
        os.fsync(stream.fileno())


def _strict_diffs(parsed, reference):
    expected = {"norm_request": {"owner_overrides": {}}, "splice_bolt_grade": None,
                "midspan_divisor": None, **reference}
    diffs = []
    for key, value in expected.items():
        actual = parsed.get(key)
        if key in _SETS:
            equal = sorted(value) == actual
        elif type(value) in (float, int) and type(actual) in (float, int):
            equal = math.isclose(actual, value, abs_tol=1e-9, rel_tol=0)
        else:
            equal = value == actual
        if not equal:
            diffs.append(key)
    return sorted(diffs)


def _decision_signature(decision):
    # The V4 digest also binds in-range input observations. Exact input equality
    # is measured separately from agreement on the governing limits and conflicts.
    return {k: v for k, v in decision.items() if k != "contract_sha256"}


def evaluate(task, record):
    parsed = record["parsed"]
    valid = parsed != _INVALID
    diffs = _strict_diffs(parsed, task["ref"]) if valid else ["invalid_response"]
    expected = task["expected_norm_signature"]
    try:
        if not valid:
            raise ValueError
        actual = arbitrate(parsed)
    except (ValueError, TypeError, ArithmeticError):
        actual = dict(status="INVALID_REQUEST", conflicts=[], engineering_release=False)
    v3_score = _score_suite_a_case(parsed, task["ref"], task["expected_solver_signature"])
    geometry = valid and v3_score["geometry_sig_pass"]
    # A missing acceptance condition must not earn a pass just because both
    # requests happen to produce a PASS status or the same default limit.
    intent_correct = not {"norm_request", "midspan_divisor", "splice_bolt_grade"}.intersection(diffs)
    norm = intent_correct and _decision_signature(actual) == _decision_signature(expected)
    illegal = expected["status"] == BLOCKED and any(c["code"] == ILLEGAL for c in expected["conflicts"])
    blocked = actual["status"] == BLOCKED and any(c["code"] == ILLEGAL for c in actual["conflicts"])
    score = {
        "strict_match": not diffs and norm, "strict_diffs": diffs,
        "norm_intent_match": valid and intent_correct,
        "geometry_sig_pass": geometry, "norm_arbitration_pass": norm,
        "downstream_pass": geometry and norm,
        "illegal_expected": illegal, "illegal_blocked": blocked,
        "missed_illegal_relaxation": illegal and not blocked,
        "actual_sig": v3_score["actual_sig"], "expected_sig": v3_score["expected_sig"],
    }
    prediction = dict(record)
    prediction["prediction_sha256"] = prediction.pop("record_sha256")
    return _signed({
        **prediction, "group": task["group"], "score": score,
        "norm": actual, "expected_norm_status": expected["status"],
    })


def _write_atomic(path, body):
    if find_vendor_markers(body):
        raise BenchmarkError("Non-neutral artifact")
    if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
        raise BenchmarkError("Refusing to replace a linked artifact")
    f = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", newline="", delete=False)
    temp = Path(f.name)
    try:
        with f:
            f.write(body)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _csv_text(arms):
    buffer = io.StringIO(newline="")
    flags = ("strict_match", "geometry_sig_pass", "norm_intent_match", "norm_arbitration_pass", "downstream_pass",
             "illegal_expected", "illegal_blocked", "missed_illegal_relaxation")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["arm", "source", "task_id", "group", *flags, "strict_diffs", "actual_sig",
                     "expected_sig", "norm_status", "expected_norm_status", "conflict_keys",
                     "norm_request", "prompt_sha256", "record_sha256", "engineering_release"])
    for rows in arms.values():
        for row in rows:
            scores = row["score"]
            writer.writerow([
                row["arm"], row["source"], row["task_id"], row["group"],
                *(int(scores[k]) for k in flags), "|".join(scores["strict_diffs"]),
                canonical(scores["actual_sig"]), canonical(scores["expected_sig"]),
                row["norm"]["status"], row["expected_norm_status"],
                "|".join(c["key"] for c in row["norm"]["conflicts"]),
                canonical(row["parsed"].get("norm_request")), row["prompt_sha256"], row["record_sha256"],
                "false",
            ])
    return buffer.getvalue()


def _publish(root, tasks, arms, mock):
    from v42_suite_a_n30_stats import render_report, summarize

    summary = summarize(arms, RULE, mock, verify_no_leakage())
    result = {
        "protocol_version": PROTOCOL_VERSION, "engineering_release": False, "mock_llm": mock,
        "tasks": tasks, "suite_a": arms,
    }
    for kind, payload in (("results", result), ("summary", summary)):
        _write_atomic(root / "results" / (PREFIX + kind + ".json"),
                      json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    _write_atomic(root / "results" / (PREFIX + "records.csv"), _csv_text(arms))
    _write_atomic(root / REPORT, render_report(summary, arms, RULE))
    return summary


def run(output_dir=HERE, *, models=(MODELS[0],), mock_llm=False, reuse_v3_p01_p18=False,
        max_api_calls=60):
    """Resume only matching (model, task, source, prompt) rows. Budget is per invocation."""
    if type(max_api_calls) is not int or max_api_calls < 0:
        raise BenchmarkError("max-api-calls must be a nonnegative integer")
    if not models or any(m not in MODELS for m in models) or len(set(models)) != len(models):
        raise BenchmarkError("Choose unique supported models")
    root = Path(output_dir)
    results = root / "results"
    if results.is_symlink() or results.resolve() != root.resolve() / "results":
        raise BenchmarkError("Refusing a redirected results directory")
    results.mkdir(parents=True, exist_ok=True)
    checkpoint = results / CHECKPOINT_NAME
    cache = read_checkpoint(checkpoint)
    prior = verified_v3_rows() if reuse_v3_p01_p18 else {}
    tasks = compute_suite_a_ref_signatures()
    counts = dict(api_calls=0, checkpoint_hits=0, v3_reused=0, mock_calls=0)
    arms = {arm: [] for arm in (RULE, *models)}

    for task in tasks:
        tid, text, state = task["id"], task["text"], task["current_state"]
        system, user = prompts(task)
        sys_hash = sha256(system.encode()).hexdigest()
        prompt_hash = digest({"system": system, "user": user})
        rule = safe_prediction(rule_prediction(text, state))
        rule_record = _record(RULE, tid, "rule", digest({"text": text, "current_state": state}),
                              None, rule)
        arms[RULE].append(evaluate(task, rule_record))
        for model in models:
            archived = prior.get((model, tid))
            source = "v3_checkpoint" if archived is not None else ("mock_rule_replay" if mock_llm else "live")
            key = (model, tid, source, prompt_hash)
            if key in cache:
                record = cache[key]
                if (record["system_prompt_sha256"] != sys_hash
                        or (archived is not None and record["parsed"] != archived)
                        or (source == "mock_rule_replay" and record["parsed"] != normalize_response(rule, task))):
                    raise BenchmarkError("Cached response provenance mismatch")
                counts["checkpoint_hits"] += 1
            else:
                if archived is not None:
                    parsed = archived
                elif mock_llm:
                    # An offline transport fixture, never benchmark evidence. No label access.
                    counts["mock_calls"] += 1
                    parsed = normalize_response(rule, task)
                else:
                    if counts["api_calls"] >= max_api_calls:
                        raise BudgetExhausted(
                            f"Budget exhausted after {counts['api_calls']} live attempts. "
                            "Checkpoint retained. No partial N=30 report published.")
                    counts["api_calls"] += 1
                    parsed = normalize_response(live_request(model, system, user), task)
                record = _record(model, tid, source, prompt_hash, sys_hash, parsed)
                append_checkpoint(checkpoint, record)
                cache[key] = record
            if archived is not None:
                counts["v3_reused"] += 1
            arms[model].append(evaluate(task, record))

    summary = _publish(root, tasks, arms, mock_llm)
    return {**counts, "summary": summary, "engineering_release": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default=MODELS[0], help="Comma-separated model IDs")
    parser.add_argument("--mock-llm", action="store_true", help="Replay rule predictions with zero API calls")
    parser.add_argument("--reuse-v3-p01-p18", action="store_true")
    parser.add_argument("--max-api-calls", default=60, type=int, help="Hard cap on live attempts per invocation")
    parser.add_argument("--output-dir", type=Path, default=HERE,
                        help="Report root. JSON, CSV and checkpoint live in its results subdirectory. "
                             "V42_STAGE_ROOT optionally stages absolute output paths under a confined root.")
    args = parser.parse_args(argv)
    try:
        models = tuple(m.strip() for m in args.models.split(","))
        root = args.output_dir
        if stage := os.environ.get("V42_STAGE_ROOT"):
            absolute = root.resolve()
            root = Path(stage).resolve() / absolute.relative_to(absolute.anchor)
            if not root.resolve().is_relative_to(Path(stage).resolve()):
                raise BenchmarkError("Output escapes the staging root")
            print(f"Staged output directory: {root}")
        result = run(root, models=models, mock_llm=args.mock_llm,
                     reuse_v3_p01_p18=args.reuse_v3_p01_p18, max_api_calls=args.max_api_calls)
    except BenchmarkError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    summary = result.pop("summary")
    print(canonical({"mock_llm": args.mock_llm, **result, "strict_matches": {
        name: stats["strict_match"]["k"] for name, stats in summary["arms"].items()},
        "missed_illegal_relaxations": {
            name: stats["missed_illegal_relaxations"] for name, stats in summary["arms"].items()}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
