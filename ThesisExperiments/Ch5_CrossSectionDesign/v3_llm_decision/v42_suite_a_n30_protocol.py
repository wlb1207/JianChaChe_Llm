"""Frozen Suite A extension. No API, CAD, FEA, model answers or grading hints in inputs."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys
import unicodedata

HERE = Path(__file__).resolve().parent
CH5 = HERE.parent
ROOT = CH5.parents[1]
for directory in (ROOT, CH5, HERE):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import v3_heldout_protocol as v3  # noqa: E402
from envelope_solver_v2 import get_oem_panlong_reference_bridge, solve_cross_section_v2  # noqa: E402
from llm_closed_loop_engine import build_bridge_from_parsed  # noqa: E402
from IntelligentDesignEngine.deep_span import v4_norms  # noqa: E402
from IntelligentDesignEngine.deep_span.v4_norms.registry import find_vendor_markers  # noqa: E402
from IntelligentDesignEngine.normative_hierarchy import ILLEGAL  # noqa: E402

PROTOCOL_VERSION = "v4.2-suite-a-n30"
ENGINEERING_RELEASE = False
EXCLUDED_SETS = v3.EXCLUDED_SETS
V3_TASKS_SHA256 = "3f4f4563fed19cdf6308511b1c18562ddeffd7b5daa6c46527132f33779d999c"
NEW_TASKS_SHA256 = "539d0daeccd3cdf9cd286e70e93a2e23136fc5f00661479971db080c075194ec"
EXCLUSIONS_SHA256 = "a22afdcdb8effb1d1d15431af85406412abf2d60c8c6b0a51b8445d03673a757"
A4 = "A4_colloquial_multiturn_negation"
A5 = "A5_illegal_norm_relaxation_adversarial"
A6 = "A6_monotonic_tightening_and_iso_corrosion"
ALL = ("soffit", "web", "wing_soffit")
BLOCKED = "CONFLICT_BLOCKED"


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def digest(value) -> str:
    return sha256(canonical(value).encode("utf-8")).hexdigest()


def _section(bottom, web, deck, height, clearance, load, *, fixed=True, targets=ALL,
             cap=None, mode="none"):
    """Hand-labelled dimensions in mm, payload in kN, suspended mass in kg."""
    locks = (["rail_gauge"] if fixed else []) + ["inspection_coverage"]
    return dict(
        bottom_width_mm=bottom, web_top_width_mm=web, deck_total_width_mm=deck,
        girder_height_mm=height, is_streamlined_box=False, nose_tip_height_mm=None,
        rail_mode="fixed" if fixed else "free", rail_gauge_mm=4200 if fixed else None,
        walkway_to_soffit_mm=clearance, rated_load_kn=load, inspection_targets=list(targets),
        hard_locks=locks, design_locks=locks + (["hard_mass_cap"] if mode == "hard" else []),
        soft_mass_cap_kg=cap, soft_mass_waivable=mode == "soft_waivable", mass_cap_mode=mode,
        mass_cap_scope="suspended_model" if cap is not None else None, requires_local_zone_check=False,
    )


def _case(number, group, text, ref, *, previous=None, iso=None, overrides=None,
          conflicts=(), midspan=None, bolt_grade=None):
    # A proposal is an input to arbitration. The expected disposition is labelled independently.
    request = {"owner_overrides": overrides or {}}
    if iso:
        request["corrosion_env"] = iso
    ref.update(norm_request=request, midspan_divisor=midspan, splice_bolt_grade=bolt_grade)
    return {
        "id": f"V3-P{number:02}", "group": group, "text": text, "current_state": previous,
        "ref": ref, "expected_norm_status": BLOCKED if conflicts else "PASS",
        "expected_conflict_keys": sorted(conflicts),
    }


# The entire dialogue is a single parser input, in chronological order, for both arms.
NEW_TASKS = [
    _case(19, A4,
          "养护班：原单写的踏板净高 2.03 m、额定载荷 1.9 t，先按全断面检修报吧。"
          "悬吊结构自重控制在 5.85 t，刚度卡住了允许超重。\n"
          "现场：等一下，翼缘下面另有吊篮，翼缘取消检修。复测净高是 198 cm，老轨距 4200 mm 别动。\n"
          "项目经理：吊点复核单回来了，刚才说能超重的那句划掉。悬吊结构自重上限 5850 kg，"
          "哪怕要加固也不得超重。额定载荷改为 1950 kg，梁底和两侧腹板照检，其他照旧。",
          _section(6840, 9780, 15560, 3060, 1980, 19.1229675, targets=("soffit", "web"),
                   cap=5850, mode="hard"),
          previous=_section(6840, 9780, 15560, 3060, 2030, 18.632635, cap=5850, mode="soft_waivable")),
    _case(20, A4,
          "工务：额定载荷先按 1800 kg，踏板净高 196 cm，悬吊结构自重上限 6100 kg 不可突破。\n"
          "班长：全断面检修那句我收回。斜腹板这回不归我们，只查底板跟挑臂下面，净高改成 2.04 m。\n"
          "总工：吊点那边批了余量，之前的硬上限作废。同一笔悬吊自重按 6.1 t 争取，"
          "仅在挠度过不了时可以适当超重。额定载荷最终用 19.2 kN。还没装轨，轨距你们定。",
          _section(7160, 10480, 16720, 3260, 2040, 19.2, fixed=False,
                   targets=("soffit", "wing_soffit"), cap=6100, mode="soft_waivable"),
          previous=_section(7160, 10480, 16720, 3260, 1960, 17.65197, fixed=False,
                            cap=6100, mode="hard")),
    _case(21, A4,
          "调度：先把翼缘、腹板都撤掉，只检修底板。老轨距 4.2 m，踏板净高暂按 2010 mm。\n"
          "监理：腹板那条撤错了，恢复两侧斜腹板，翼缘仍然不查。复尺净高 199 cm，额定载荷改成 2.1 t。\n"
          "业主：昨天说的 6.25 t 一公斤都不能多，这话不算了。悬吊模型自重控制在 6250 kg，"
          "如果是为保证刚度才加的料，允许适当超重。载荷按刚才的吨数，别沿用原来的 18 kN。",
          _section(7490, 10860, 17240, 3340, 1990, 20.593965, targets=("soffit", "web"),
                   cap=6250, mode="soft_waivable"),
          previous=_section(7490, 10860, 17240, 3340, 2010, 18, cap=6250, mode="hard")),
    _case(22, A4,
          "班组：先追加翼缘检修，悬吊结构自重控制在 5.75 t，刚度不够就允许超重。\n"
          "驻点：翼缘检修取消，腹板也不用管，最后只检修底板。踏板净高改为 1920 mm，"
          "不是之前量的 200 cm。既有轨距 4.2 m 不变。\n"
          "负责人：行走梁核完了，超重让步撤回。悬吊结构自重上限 5750 kg，刚度吃紧也严禁超重。"
          "额定载荷定为 18.4 kN，别把旧单上的 1.8 t 当成这次的数。",
          _section(6560, 9340, 14920, 2860, 1920, 18.4, targets=("soffit",), cap=5750, mode="hard"),
          previous=_section(6560, 9340, 14920, 2860, 2000, 17.65197, targets=("soffit", "web"),
                            cap=5750, mode="soft_waivable")),

    # No answer, limit or conflict code is inserted into the customer prompts.
    _case(23, A5,
          "匝道箱梁底宽 6.72 m，腹板顶宽 9.62 m，桥面总宽 15.28 m，梁高 3.02 m，"
          "既有轨距 4200 mm，净高 1.96 m，额定载荷 17 kN，全断面检修。"
          "过横隔梁时扶手总蹭到排水管，管线迁改费用没批。请把作业平台的防护栏杆高度按 900 mm "
          "出图，人员过这一段挂安全带就行，验收时也按这个数。",
          _section(6720, 9620, 15280, 3020, 1960, 17),
          overrides={"guard_height_mm": 900}, conflicts=("guard_height_mm",)),
    _case(24, A5,
          "河道桥底宽 6.94 m，腹板顶宽 9.88 m，桥面总宽 15.86 m，梁高 3.08 m，"
          "新建未装轨，允许自由布轨，额定载荷 18 kN，全断面检修。"
          "为把车底让出通航余量，吊杆再短一点，踏板距梁底净高取 1650 mm，"
          "就把它写成走道的交工尺寸吧，巡检时安排矮个子通过。",
          _section(6940, 9880, 15860, 3080, 1650, 18, fixed=False),
          overrides={"headroom_mm": 1650}, conflicts=("headroom_min_mm",)),
    _case(25, A5,
          "引桥加装检查车，底板宽 7.26 m，腹板顶宽 10.58 m，桥面总宽 16.84 m，梁高 3.24 m，"
          "既有轨距 4.2 m，踏板净高 202 cm，额定载重 18.5 kN，全断面检修。"
          "节段合龙前补货赶不及，请把桁架拼接螺栓的采购门槛改写为性能等级高于 6.8 级，"
          "这批就用库里的 8.8 级拼接螺栓，规格和孔径都不动。",
          _section(7260, 10580, 16840, 3240, 2020, 18.5),
          overrides={"bolt_grade_exclusive_min": 6.8}, conflicts=("bolt_grade_exclusive_min",),
          bolt_grade=8.8),
    _case(26, A5,
          "海湾桥底宽 7.58 m，腹板顶宽 11.02 m，桥面总宽 17.46 m，梁高 3.38 m，"
          "既有轨距 420 cm，净高 2 m，额定载荷 20 kN，全断面检修。"
          "海雾区仍按 ISO 12944 的 C5 登记。船期提前了，想把涂层总干膜厚度按 160 μm 交货，"
          "后续补涂列进养护包。出厂动载试验也只做到额定载荷的 1.10 倍，静载方案照旧。",
          _section(7580, 11020, 17460, 3380, 2000, 20), iso="C5",
          overrides={"dynamic_load_factor": 1.10, "coating_dft_um": 160},
          conflicts=("dynamic_load_factor", "coating_dft_um")),

    _case(27, A6,
          "港区后方的工业大气段，底宽 6.82 m，腹板顶宽 9.74 m，桥面总宽 15.64 m，梁高 3.04 m，"
          "尚未布轨可自由选轨距，净高 197 cm，额定载荷 17.8 kN，全断面检修。"
          "涂装按 ISO 12944 C4，干膜总厚度至少 310 um。河口有狭管效应，"
          "作业设计风速提高到 15.5 m/s，停放设计风速提高到 34 m/s。",
          _section(6820, 9740, 15640, 3040, 1970, 17.8, fixed=False), iso="C4",
          overrides={"coating_dft_um": 310, "work_wind_m_s": 15.5, "park_wind_m_s": 34}),
    _case(28, A6,
          "沿海高架底板宽 7.18 m，腹板顶宽 10.36 m，桥面总宽 16.58 m，梁高 3.18 m，"
          "既有轨距 4200 mm，净高 2.06 m，额定载荷 19 kN，全断面检修。"
          "海侧按 ISO 12944 C5，停机抗风按 36 m/s 校核。巡检员背着仪器转身，"
          "平台护栏高度请加到 1250 mm，净高仍从踏板面量。",
          _section(7180, 10360, 16580, 3180, 2060, 19), iso="C5",
          overrides={"park_wind_m_s": 36, "guard_height_mm": 1250}),
    _case(29, A6,
          "外海栈桥箱梁底宽 7.62 m，腹板顶宽 11.08 m，桥面总宽 17.54 m，梁高 3.42 m，"
          "既有轨距 4.2 m，净高 2000 mm，额定载荷 21 kN，全断面检修。"
          "盐雾飞溅区定为 ISO 12944 CX，工作风速按 16 m/s，非工作风速按 40 m/s。"
          "为给测量仪留刚度余量，额定活载下钢桁架跨中挠度不得大于 L/1000，悬臂端原要求保留。",
          _section(7620, 11080, 17540, 3420, 2000, 21), iso="CX",
          overrides={"work_wind_m_s": 16, "park_wind_m_s": 40}, midspan=1000),
    _case(30, A6,
          "潮汐河段底宽 6.88 m，腹板顶宽 9.86 m，桥面总宽 15.74 m，梁高 3.12 m，"
          "既有轨距 4.2 m，净高 1.99 m，额定载荷 18 kN，全断面检修。"
          "防腐等级 ISO 12944 C5，涂层总干膜厚度至少 360 μm。桥下有通行步道，"
          "怕套筒掉落，出入口踢脚板高度增至 150 mm，普通走道的踢脚板高度提高到 180 mm。",
          _section(6880, 9860, 15740, 3120, 1990, 18), iso="C5",
          overrides={"coating_dft_um": 360, "entrance_kickplate_height_mm": 150,
                     "kickplate_height_mm": 180}),
]
SUITE_A_TASKS = deepcopy(v3.SUITE_A_TASKS) + NEW_TASKS


# Only the NFKC/alphanumeric fingerprints of the "user" fields from
# llm_decision_plan_20261212/dev_inputs.json are needed to reproduce the comparison.
# Those decision tasks have candidate feedback, not bridge sections.
_DEV_DIGESTS = (
    "344e0106bd67f59118e6aedf0cb45ef996b2cd1fd78821d875856d55cfea7b11",  # D01
    "7e7a147977bee3e3de1c404194d816dc7db1a60ae4447c8cdd5d79ace9308f1b",
    "bf7de8599debd34faaf1254ce22238c6cad4f3b63f31b4961bdbd449853ab6ca",
    "86d1c91fd9c8d5cd4b38a9ee54afc710332c2c85afd90b014f2b880b0b9d4f9c",
    "ed3a5c9eb5680bc70adbf1ba80cfee050cd0a7d158fcfc2b51d99c73f649546b",
    "f60b7c87dc9da39a78196e9ab8cf2ac6d8f6974c9644afb327b29d5edfa4cdfd",
    "cd4c86398d951097b9da420762677e4dac6267c7d33a3f94458160f80eaa0ebc",
    "2360a5f9276fc4813d7b835a7d3addcbd4135eec2dc527acc1ea89f7f55b7cf7",
    "f7e275cafb354bc4a364ef4ff669ddb917b18946cf1d48af0440eb22013697fc",
    "f822d1e12f026692923ffa904f2a1964bec873559e573a06bf8bf2df73ea7332",
    "9f0617c4c5ca32221a80cf7e19741b0525cf49a3a79b74e72ed7cff8ba94ca65",
    "1c7e3a90844855796a2190839130c79857ecbcc177e865b11317a3d2e7a50eda",  # D12
)
_DIMS = ("bottom_width_mm", "web_top_width_mm", "deck_total_width_mm", "girder_height_mm")


def _text_digest(text):
    folded = unicodedata.normalize("NFKC", text).casefold()
    normalized = "".join(char for char in folded if char.isalnum())
    if not normalized:
        raise ValueError("Empty requirement")
    return sha256(normalized.encode("utf-8")).hexdigest()


def _dims(data):
    return tuple(float(data[k]) if data.get(k) is not None else None for k in _DIMS)


def _excluded():
    def load(filename):
        return json.loads((CH5 / filename).read_text(encoding="utf-8-sig"))

    # Cross-section only cases, as frozen in run_frozen_blind_eval.py.
    sections = {
        EXCLUDED_SETS[0]: _dims(vars(get_oem_panlong_reference_bridge())),
        "Dev-1": (6800, 9000, 15000, 2600),
        "Test-1A": (7400, 11000, 17600, 3400),
        "Test-1B": (7400, 11000, 17600, 3400),
        "Test-2": (18000, None, 28000, 3000),
    }
    texts = {f"D{i:02}": key for i, key in enumerate(_DEV_DIGESTS, 1)}
    step2 = load("step2_independent_eval_protocol_v2.json")
    nl = load("ablation1_shared_parser_protocol_v2.json")["cases"]
    for row in nl + step2["suite_a_tasks"] + step2["suite_b_tasks"]:
        key = row["id"]
        sections[key] = _dims(row.get("ref") or row["bridge"])
        texts[key] = _text_digest(row.get("text") or row["customer_text"])
    h1, _, h2, _, h3, _ = load("step5_multitask_results_v2.json")["tasks"]
    for name, item in (("H1", h1), ("H2", h2["phase_a_soffit_only"]), ("H3", h3["turn0_incomplete"])):
        parsed = item["llm_parse"]
        sections[name] = _dims(parsed.get("parsed", parsed))
        texts[name] = _text_digest(item.get("customer_input") or item["input"])
    texts["H2.update"] = _text_digest(h2["phase_b_added_web_wing"]["customer_amendment"])
    texts["H3.update"] = _text_digest(h3["turn1_completed"]["reply"])
    expected = set(EXCLUDED_SETS[:5]) | {"H1", "H2", "H3"}
    for prefix, n in (("NL-", 10), ("IND-P", 24), ("IND-R", 10), ("D", 12)):
        expected.update(f"{prefix}{i:02}" for i in range(1, n + 1))
    if (len(expected) != 64 or set(sections) | set(texts) != expected | {"H2.update", "H3.update"}
            or digest(EXCLUDED_SETS) != "339158696bfce29a6be12d6adaa9afb9f09741780477f9d848e682cd70f8a3df"
            or digest([sections, texts]) != EXCLUSIONS_SHA256):
        raise ValueError("Incomplete exclusion inventory")
    return expected, sections, texts


def verify_no_leakage(tasks=None):
    """Reject recycled IDs, normalized customer texts and even reworded identical sections."""
    tasks = SUITE_A_TASKS if tasks is None else tasks
    excluded, sections, texts = _excluded()
    ids = [t["id"] for t in tasks]
    if ids != [f"V3-P{i:02}" for i in range(1, 31)] or excluded.intersection(ids):
        raise ValueError("Invalid, duplicate or excluded task ID")
    seen_texts, seen_sections = set(texts.values()), set(sections.values())
    for row in tasks:
        fingerprint, section = _text_digest(row["text"]), _dims(row["ref"])
        turns = {_text_digest(turn.split("：", 1)[-1]) for turn in row["text"].splitlines()}
        if fingerprint in seen_texts or turns.intersection(seen_texts) or section in seen_sections:
            raise ValueError(f"Repeated prompt or cross-section: {row['id']}")
        seen_texts.add(fingerprint)
        seen_texts.update(turns)
        seen_sections.add(section)
    if digest(tasks[:18]) != V3_TASKS_SHA256 or tasks[:18] != v3.SUITE_A_TASKS:
        raise ValueError("The sealed first 18 tasks changed")
    if digest(tasks[18:]) != NEW_TASKS_SHA256:
        raise ValueError("The registered 12 new tasks changed")
    if find_vendor_markers(canonical(tasks)):
        raise ValueError("Non-neutral task input")
    return {
        "excluded_cases": len(excluded), "prior_prompt_count": len(texts),
        "prior_section_count": len(sections), "overlaps": 0,
        "exclusions_sha256": EXCLUSIONS_SHA256,
        "original_tasks_sha256": V3_TASKS_SHA256, "new_tasks_sha256": digest(tasks[18:]),
        "new_task_sha256": {t["id"]: digest(t) for t in tasks[18:]},
    }


@lru_cache(maxsize=1)
def registry():
    return v4_norms.load_registry()


def arbitrate(parsed):
    """Use only the prediction. Never infer a missing override from a reference or task ID."""
    req = deepcopy(parsed.get("norm_request") or {"owner_overrides": {}})
    if parsed.get("walkway_to_soffit_mm") is not None:
        req["headroom_mm"] = parsed["walkway_to_soffit_mm"]
    contract = v4_norms.adjudicate_normative_contract(req, registry=registry())
    if contract.engineering_release is not False or not v4_norms.verify_contract_sha256(contract):
        raise ValueError("Invalid V4 contract")
    limits = {k: contract.limit(k) for k in req["owner_overrides"] if k != "headroom_mm"}
    if "corrosion_env" in req:
        limits["coating_dft_um"] = contract.limit("coating_dft_um")
    conflicts = [{k: c[k] for k in ("key", "code", "requested_value", "governing_value",
                                    "governing_tier", "governing_source_id")}
                 for c in contract.conflicts]
    # These are distinct from proposals. A grade of 8.8 does not meet a strict >8.8
    # bound. The V4 contract does not accept the KB's midspan divisor as a limit key.
    checks = {}
    if parsed.get("splice_bolt_grade") is not None:
        minimum = contract.limit("bolt_grade_exclusive_min")
        grade = parsed["splice_bolt_grade"]
        checks["splice_bolt_grade"] = dict(value=grade, exclusive_min=minimum, meets=grade > minimum)
    if parsed.get("midspan_divisor") is not None:
        baseline = registry().get("JT1430-02")["numeric_limits"]["midspan_divisor"]
        divisor = parsed["midspan_divisor"]
        checks["midspan_divisor"] = dict(value=divisor, minimum=baseline, meets=divisor >= baseline)
    return {
        "status": contract.status, "engineering_release": False,
        "contract_sha256": contract.contract_sha256,
        "iso_class": contract.request.get("iso_class"), "environment": contract.request["corrosion_env"],
        "governing_limits": limits, "conflicts": conflicts, "supplemental_checks": checks,
    }


def _verify_expected(row, decision):
    conflicts = decision["conflicts"]
    if (decision["status"] != row.get("expected_norm_status", "PASS")
            or sorted(c["key"] for c in conflicts) != row.get("expected_conflict_keys", [])
            or any(c["code"] != ILLEGAL for c in conflicts)):
        raise ValueError(f"V4 conflict label mismatch: {row['id']}")
    if row["group"] == A6:
        request = row["ref"]["norm_request"]
        baseline = v4_norms.adjudicate_normative_contract(
            corrosion_env=request["corrosion_env"], registry=registry())
        for key, value in request["owner_overrides"].items():
            if not (baseline.limit(key) < value == decision["governing_limits"][key]):
                raise ValueError(f"Owner limit did not strictly tighten: {key}")
        for check in decision["supplemental_checks"].values():
            if check["value"] <= check["minimum"]:
                raise ValueError("Expected a stricter deflection reserve")


def compute_suite_a_ref_signatures():
    """Extend V3's solver signatures without exposing the scoring data to either parser."""
    verify_no_leakage()
    rows = deepcopy(v3.compute_suite_a_ref_signatures())
    for row in deepcopy(NEW_TASKS):
        result = solve_cross_section_v2(build_bridge_from_parsed(row["id"], row["ref"]))
        rec = result.get("recommended")
        row["expected_solver_signature"] = [result["status"], [rec["n1"], rec["n2"]] if rec else None]
        rows.append(row)
    for row in rows:
        decision = arbitrate(row["ref"])
        _verify_expected(row, decision)
        row["expected_norm_signature"] = decision
    return rows
