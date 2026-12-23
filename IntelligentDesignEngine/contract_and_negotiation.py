"""Chinese engineering brief → closed design contract → auditable finite screen."""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Mapping

from ._negotiation import NEGOTIATE, READY, negotiate
from ._physics import GRADES, OBJECTIVES, SPECS, ScreenInputs, Spec, legacy_module
from .contract_schema import DESIGN_CONTRACT_SCHEMA, INTENT_SCHEMA, validate_contract
from .llm_adapter import DeterministicMockProvider, ModelAgnosticLlmAdapter, strict_loads
from .normative_hierarchy import Clause, KnowledgeBase, NormativeAdjudicationReceipt, NormativeHierarchy, Tier
from .section_geometry_parser import (CLASH, INCOMPLETE, OOD, BridgeSectionEnvelope, box_section,
                                      reject_ood, screen_section)

Json = dict[str, Any]
__all__ = ["CLARIFY", "NEGOTIATE", "READY", "CompilationResult", "DesignContract",
           "compile_contract", "offline_adapter", "validate_contract"]
CLARIFY = "CLARIFICATION_REQUIRED"
PRIORITY_CUES = {"mass": "质量|自重|减重", "stiffness": "刚度|挠度", "wheel_pressure": "轮压",
                 "overturning_safety": "抗倾覆|抗风", "obstacle_reach": "越障|可达|净距",
                 "cost": "造价|成本", "stock_lead_time": "交期|现货|交货"}
OOD_REASONS = {"telescopic": "要求折叠或伸缩，超出单层不伸缩构型",
               "cable_interference": "斜拉索穿行干扰，需重新设计通行构型",
               "tight_curve_torsion": "小半径强扭转弯桥，等断面母型不适用"}
DIMENSIONS = {
    "deck_total_width_mm": r"桥面(?:带风嘴)?(?:总)?宽(?:度)?|桥宽|总宽",
    "bottom_width_mm": r"(?:平)?底板(?:总)?宽(?:度)?",
    "girder_height_mm": r"梁高(?:度)?",
    "rail_gauge_mm": r"轨距|轨道中心距",
    "walkway_to_soffit_mm": r"梁底净高|踏板净高|踏板(?:距|到|至)梁底(?:净高)?",
    "obstacle_height_mm": r"障碍物高(?:度)?|声屏障高(?:度)?|障碍高(?:度)?",
    "minimum_arm_mm": r"悬臂(?:伸展|长(?:度)?)?|悬长",
}
FIELD_NAMES = {"deck_total_width_mm": "桥面总宽", "bottom_width_mm": "底板宽", "girder_height_mm": "梁高",
               "rail_gauge_mm": "轨距", "walkway_to_soffit_mm": "踏板至梁底净高",
               "obstacle_height_mm": "障碍物高度", "minimum_arm_mm": "悬臂伸展"}
NUM = r"([+-]?\d+(?:\.\d+)?)"
ASSIGN = (r"\s*(?:(?:(?:不得|不能|不)?(?:超过|大于|小于|低于|高于)|至少|不超|至多|限值|"
          r"上限|下限|最大|最小|取|按|约|为|是|<=|>=|[≤≥=:])\s*)*")
MATERIAL_LOCK = re.compile(
    r"(?:只[准用许能]|仅[限用准许]|锁定|必须|限定|仅允许|材料为|只允许)"
    r"(?:采用|使用|用|选|主桁|材料|现货|为|\s)*(Q\d{3}[A-Z]*|\d{4}-[A-Z]\d+)(?![-A-Za-z0-9])", re.I)


def _canonical(data: Json) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class DesignContract:
    """Immutable JSON representation. All consumers get their own validated tree."""
    serialized: str

    def __post_init__(self) -> None:
        validate_contract(self.to_dict())

    def to_dict(self) -> Json:
        return strict_loads(self.serialized)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.serialized.encode()).hexdigest()

    @staticmethod
    def json_schema() -> Json:
        return json.loads(_canonical(DESIGN_CONTRACT_SCHEMA))


@dataclass(frozen=True, slots=True)
class CompilationResult:
    status: str
    reason: str
    section: BridgeSectionEnvelope | None = None
    receipt: NormativeAdjudicationReceipt | None = None
    contract: DesignContract | None = None
    clarification_questions: tuple[str, ...] = ()
    screen: Json | None = None
    conflicting_constraints: list[Json] = field(default_factory=list)
    quantified_gaps: list[Json] = field(default_factory=list)
    compromise_options: list[Json] = field(default_factory=list)
    engineering_release: bool = field(default=False, init=False)

    def to_dict(self) -> Json:
        return {"status": self.status, "reason": self.reason, "engineering_release": False,
                "applicability_tier": self.section.applicability_tier if self.section else None,
                "cad_route": self.section.cad_route if self.section else None,
                "clarification_questions": list(self.clarification_questions),
                "receipt": self.receipt.to_dict() if self.receipt else None,
                "contract": self.contract.to_dict() if self.contract else None,
                "contract_sha256": self.contract.sha256 if self.contract else None,
                "screen": self.screen, "conflicting_constraints": self.conflicting_constraints,
                "quantified_gaps": self.quantified_gaps, "compromise_options": self.compromise_options}


def _configuration(text: str) -> str:
    positive = re.sub(r"(?:不需要|不需|禁止|无需|不允许|不得|非|不)(?:折叠伸缩|伸缩|折叠)", "", text)
    if re.search(r"折叠|伸缩", positive):
        return "telescopic"
    if re.search(r"斜拉索.{0,10}(?:干扰|穿行|横穿|冲突)|穿越斜拉索", positive):
        return "cable_interference"
    if re.search(r"小半径.{0,10}(?:弯桥|扭转)|强扭转", positive):
        return "tight_curve_torsion"
    return "fixed"


def _explicit_material(text: str) -> str | None:
    match = MATERIAL_LOCK.search(text)
    return match[1].upper() if match and match[1].upper() in GRADES else None


def _topology(text: str) -> str | None:
    match = re.search(r"([KX])\s*(?:_BRACE|型?撑|型?腹杆)|FRXFR", text.upper())
    return (match[1]+"_BRACE" if match[1] else "FRXFR") if match else None


def _offline_intent(request: Json) -> Json:
    """Schema-only mock. It sees the natural brief, never a case ID or expected outcome."""
    text = request["messages"][1]["content"]
    axes = [k for k, labels in PRIORITY_CUES.items()
            if re.search(rf"(?:(?:{labels})(?:优先|为主)|(?:优先|重视|兼顾|重视的是|侧重)[^，,。；;]{{0,15}}(?:{labels}))", text)]
    return {"configuration": _configuration(text), "stock_material": _explicit_material(text),
            "priority_axes": axes, "brace_topology": _topology(text),
            "allow_gauge_proposals": _gauge_request(text)}


def _gauge_request(text: str) -> bool:
    permitted = re.search(r"允许(?:另议|调整|加宽|改动|复核)(?:固定)?轨距|可协商(?:加宽)?轨距|允许移轨", text)
    forbidden = re.search(r"(?:禁止|不可|不得|严禁|不允许)(?:移轨|改轨|(?:加宽|调整|改动)轨距)", text)
    return bool(permitted and not forbidden)


def offline_adapter() -> ModelAgnosticLlmAdapter:
    return ModelAgnosticLlmAdapter(model="offline-replay", base_url="mock://local",
                                   provider=DeterministicMockProvider(_offline_intent))


def _weights(axes: list[str], explicit: Mapping[str, float] | None) -> dict[str, float]:
    raw = dict(explicit) if explicit is not None else {k: 2 if k in axes else 1 for k in OBJECTIVES}
    if (set(raw) != set(OBJECTIVES) or any(type(v) not in (int, float) or v < 0 or not math.isfinite(v)
                                          for v in raw.values()) or math.fsum(raw.values()) <= 0):
        raise ValueError("需要七项非负权重，且总和为正")
    total = math.fsum(raw.values())
    return {k: raw[k]/total for k in OBJECTIVES}


def _dimensions(text: str, audit: list[Json]) -> tuple[dict[str, float], list[str]]:
    dims: dict[str, float] = {}
    conflicts: list[str] = []
    for key, pattern in DIMENSIONS.items():
        regex = f"(?:{pattern})" + ASSIGN + NUM + r"\s*(mm|cm|m|毫米|厘米|米)(?![A-Za-z/])"
        for match in re.finditer(regex, text, re.I):
            v = float(match[1])*{"mm": 1, "cm": 10, "m": 1000, "毫米": 1, "厘米": 10, "米": 1000}[match[2].lower()]
            if (v < 0 or (v == 0 and key != "obstacle_height_mm") or not math.isfinite(v)
                    or (key in dims and dims[key] != v)):
                conflicts.append(FIELD_NAMES[key])
            dims[key] = v
            audit.append(dict(field=key, source="explicit_layout", text=match[0]))
    if re.search("无障碍物|无外部障碍|无声屏障", text):
        if dims.get("obstacle_height_mm"):
            conflicts.append("障碍物高度")
        dims["obstacle_height_mm"] = 0
    return dims, conflicts


def _brief_clauses(text: str) -> list[Clause]:
    length = r"(mm|cm|m|毫米|厘米|米)(?![A-Za-z/])"
    work, park = r"(?<!非)(?:作业|工作)(?:状态)?", r"(?:非作业|非工作|驻车|停车)(?:状态)?"
    units = {"mm": 1, "cm": 10, "m": 1000, "毫米": 1, "厘米": 10, "米": 1000,
             "kn": 1, "千牛": 1, "n": .001, "牛": .001, "pa": 1, "kpa": 1000,
             "m/s": 1, "mpa": 1, "%": .01, "": 1, "n/m": 1, "kn/m": 1000}
    quantities = (
        ("min_clearance_mm", r"越障净空|最小净空|净距|净空", length),
        ("wheel_limit_kn", r"(?:单轮)?轮压(?:限压)?", r"(kN|千牛|N|牛)(?![/a-z])"),
        ("work_wind_pa", work+"风压", r"(k?Pa)"), ("park_wind_pa", park+"风压", r"(k?Pa)"),
        ("work_wind_m_s", work+"风速", r"(m/s)"), ("park_wind_m_s", park+"风速", r"(m/s)"),
        ("min_kq", r"K_?q|抗倾覆(?:稳定)?系数", r"()"),
        ("guard_height_mm", r"护栏高(?:度)?", length),
        ("steel_plate_mm", r"钢(?:平|走道)?板(?:最小)?厚(?:度)?", length),
        ("steel_stair_mm", r"钢斜梯(?:花纹钢)?板厚(?:度)?|钢踏步板厚(?:度)?", length),
        ("al_plate_mm", r"铝(?:合金)?(?:走道)?板(?:最小)?厚(?:度)?", length),
        ("guard_load_n_per_m", r"护栏(?:水平)?(?:载荷|荷载|力)", r"(k?N/m)"),
        ("stair_handrail_n", r"扶手(?:水平)?(?:载荷|荷载|力)", r"(k?N)(?!/)"),
        ("allowable_stress_mpa", r"许用应力", r"(MPa)"),
        ("stress_utilization", r"应力利用率", r"(%?)"),
        ("stability_utilization", r"稳定利用率", r"(%?)"),
    )
    rows: list[Clause] = []

    def record(key: str, value: float | tuple[float, float], match: re.Match[str]) -> None:
        # Determine authority from the same clause. A standard quoted in a brief
        # never gains verified status: direct standard IDs come only from the KB.
        fragment = re.split(r"[,，。;；\n]", text[:match.end()])[-1].strip()
        labels = re.findall(r"业主|合同|企业|内控|历史案例|历史经验|旧案", fragment)
        tier = Tier.OWNER
        if labels and labels[-1] in {"企业", "内控"}:
            tier = Tier.ENTERPRISE
        elif labels and labels[-1] in {"历史案例", "历史经验", "旧案"}:
            tier = Tier.HISTORY
        request = tier == Tier.OWNER or bool(re.search(r"采用|沿用|要求|改按|放宽|替代|照搬|降至", fragment))
        rows.append(Clause(key, value, tier, f"brief.{key}.{len(rows)}", fragment, request))

    for key, name, unit in quantities:
        for match in re.finditer(f"(?:{name})"+ASSIGN+NUM+r"\s*"+unit, text, re.I):
            factor = units[match[2].lower()] * (1000 if key == "stair_handrail_n" else 1)
            record(key, float(match[1])*factor, match)
    for match in re.finditer(r"(?:悬臂[^,，。;；]{0,12}?L[′’']?|L[′’'])\s*/\s*"+NUM, text, re.I):
        record("cantilever_divisor", float(match[1]), match)
    for match in re.finditer(r"(?:跨中|中跨)[^,，。;；]{0,12}?L\s*/\s*"+NUM, text, re.I):
        record("midspan_divisor", float(match[1]), match)
    for match in re.finditer(r"(?:频率避让带|避开|避让)\s*"+NUM+r"\s*[-–~至]\s*"+NUM+r"\s*Hz", text, re.I):
        record("frequency_avoid_hz", (float(match[1]), float(match[2])), match)
    return rows


def _questions(missing: list[str], payload_missing: bool) -> tuple[str, ...]:
    asks: list[str] = []
    layout = [FIELD_NAMES[k] for k in missing if k not in {"walkway_to_soffit_mm", "obstacle_height_mm"}]
    vertical = [FIELD_NAMES[k] for k in missing if k in {"walkway_to_soffit_mm", "obstacle_height_mm"}]
    if layout == ["轨距"]:
        asks.append("轨距（两条挂轨的中心距）是多少毫米？")
    elif layout:
        asks.append("能否给出带挂轨位置的箱梁断面，或确认"+"、".join(layout)+"（mm）？")
    if vertical or payload_missing:
        if payload_missing:
            vertical.append("额定作业载荷（kN 或载重 t）")
        asks.append("请确认"+"、".join(vertical)+("，无障碍物可填 0" if "障碍物高度" in vertical else "")+"？")
    return tuple(asks)


def _build_contract(task: str, s: BridgeSectionEnvelope, rules: NormativeAdjudicationReceipt,
                    req: ScreenInputs, weights: Mapping[str, float], axes: list[str], audit: list[Json],
                    adapter: ModelAgnosticLlmAdapter, version: str) -> DesignContract:
    return DesignContract(_canonical({
        "version": "2A.1", "task": task, "section": s.to_dict(), "engineering_release": False,
        "applicability_tier": s.applicability_tier, "objective_weights": dict(weights),
        "actual_self_mass_kg": req.actual_self_mass_kg, "crossfall_pct": req.crossfall_pct,
        "hard_locks": {"rated_payload_kn": req.rated_payload_kn, "self_mass_cap_kg": req.hard_mass_cap_kg,
                       "material": req.material_lock, "rail_gauge_mm": s.rail_gauge_mm,
                       "chord_mm": req.chord_lock, "wheel_count": req.wheel_count,
                       "topology": s.brace_topology, "minimum_arm_mm": req.minimum_arm_mm,
                       "angle_deg": s.locked_angle_deg,
                       "limits": {k: v.governing_value for k, v in rules.decisions.items()}},
        "soft_preferences": {"self_mass_target_kg": req.preferred_mass_cap_kg, "priority_axes": axes},
        "proposal_permissions": {"rail_gauge": req.allow_gauge_proposals, "material": req.allow_material_proposals,
                                 "wheel_count": req.allow_wheel_proposals},
        "evidence": {"requirement_contract_version": version, "section_sha256": s.source_sha256,
                     "receipt_sha256": hashlib.sha256(_canonical(rules.to_dict()).encode()).hexdigest(),
                     "intent_provider": type(adapter.provider).__name__, "model": adapter.model,
                     "quantities": [{k: str(row.get(k, "")) for k in ("field", "source", "text")} for row in audit],
                     "rules": [{"key": k, "governing_source_id": v.governing_source_id,
                                "governing_tier": v.governing_tier, "provenance": v.provenance,
                                "badge": v.badge} for k, v in rules.decisions.items()]},
    }))


def compile_contract(task: str, section: BridgeSectionEnvelope | None = None,
                     receipt: NormativeAdjudicationReceipt | None = None, *,
                     adapter: ModelAgnosticLlmAdapter | None = None, knowledge: KnowledgeBase | None = None,
                     objective_weights: Mapping[str, float] | None = None,
                     locked_chord_mm: Spec | None = None) -> CompilationResult:
    """Compile with a local mock by default. An offer never mutates the input locks."""
    if section is not None and section.status in {INCOMPLETE, OOD}:
        return CompilationResult(section.status, "；".join(section.reasons), section)
    if receipt is not None and receipt.status != "OK":
        return CompilationResult(receipt.status, "规范冲突未消解，阻止生成候选", section, receipt)
    adapter = adapter or offline_adapter()
    text = unicodedata.normalize("NFKC", task).strip()
    intent = adapter.extract(text, INTENT_SCHEMA, name="structural_intent")
    config = _configuration(text)
    if config == "fixed":
        config = intent["configuration"]
    if config != "fixed":
        reason = OOD_REASONS[config]
        return CompilationResult(OOD, reason, reject_ood(reason))
    kb = knowledge or KnowledgeBase.load()
    hierarchy = NormativeHierarchy(kb)

    def ask(reason: str, *questions: str) -> CompilationResult:
        return CompilationResult(CLARIFY, reason, section, receipt, clarification_questions=questions[:2])

    try:
        clauses = _brief_clauses(text)
    except ValueError:
        return ask("条款数值无效", "请核对净空、轮压或风载限值及单位？")
    if section:
        for key in ("min_clearance_mm", "guard_height_mm"):
            if getattr(section, key) > (150 if key == "min_clearance_mm" else 1200):
                clauses.append(Clause(key, getattr(section, key), Tier.OWNER, "section."+key,
                                      "确认断面的附加约束", request=False))
    # Never treat an unparsed numeric safety boundary as an omitted preference.
    for label, key in (("轮压", "wheel_limit_kn"), ("净空", "min_clearance_mm"),
                       ("护栏高度", "guard_height_mm"), ("作业风压", "work_wind_pa"),
                       ("非作业风压", "park_wind_pa"), ("作业风速", "work_wind_m_s"),
                       ("非作业风速", "park_wind_m_s")):
        stated = re.search(r"(?<!非)"+label+r"(?:限值|上限|下限|不得|[≤≥=]|[ ]*[-+0-9])", text)
        if stated and not any(c.key == key and c.source_id.startswith("brief.") for c in clauses):
            return ask("限值或单位未识别", f"请确认{label}的数值和单位？")
    if clauses or receipt is None:
        receipt = hierarchy.adjudicate([*(receipt.clauses if receipt else ()), *clauses])
    if receipt.status != "OK":
        return CompilationResult(receipt.status, "拒绝降低受保护的控制值", section, receipt)
    payload_text = re.sub(r"(?:护栏|扶手|水平|集中|单轮)(?:水平)?(?:载荷|荷载)", "局部作用", text)
    normalized = (payload_text.replace("硬卡", "硬上限").replace("硬性控制在", "硬上限")
                  .replace("自重不得高于", "自重不得超过").replace("额载", "额定载荷")
                  .replace("自重不大于", "自重不超过").replace("自重不得大于", "自重不得超过")
                  .replace("自重不高于", "自重不超过").replace("自重硬限", "自重硬上限")
                  .replace("自重≤", "自重上限").replace("自重<=", "自重上限")
                  .replace("自重软限", "自重上限").replace("限重", "质量上限"))
    normalized = re.sub(r"自重\s*(?:≤|<=)", "自重上限", normalized)
    raw = legacy_module("requirement_contract").normalize_requirement({}, normalized)
    q = raw["physical_quantities"]
    audit = raw["provenance"]
    dims, inconsistent = _dimensions(text, audit)
    if raw["blocking_issues"]:
        return ask("、".join(raw["blocking_issues"]), "额定载荷与自重各按哪个数值和单位锁定？")
    if q["mass_cap_kg"] is not None and q["mass_cap_scope"] != "self_mass":
        return ask("质量边界口径待定", "限重指设备自重，还是含额定载荷的悬吊总重？")
    if re.search(r"(?:质量|自重|总重)\s*(?:硬上限|上限|硬卡|不超过|≤|不得超过)", normalized) and q["mass_cap_kg"] is None:
        return ask("缺有效质量单位", "设备自重上限是多少 kg 或 t？")
    payload = q["rated_payload_kn"]
    if section is not None:
        for key, v in dims.items():
            if key != "minimum_arm_mm" and getattr(section, key) is not None and abs(getattr(section, key)-v) > 1e-6:
                inconsistent.append(FIELD_NAMES[key])
    if inconsistent:
        return ask("断面与文字存在矛盾", "请确认"+"、".join(dict.fromkeys(inconsistent))+"的唯一有效数值及单位？")
    missing = [k for k in DIMENSIONS if k != "minimum_arm_mm" and k not in dims
               and (section is None or getattr(section, k) is None)]
    if missing or payload is None:
        return ask("构型边界或额定载荷缺失", *_questions(missing, payload is None))
    if payload < receipt.limit("rated_payload_min_kn"):
        return CompilationResult("CONFLICT_ILLEGAL_RELAXATION", "额定载荷低于 JT1430-02 基线", section, receipt)
    angle_match = re.search(r"(?:倾角|斜角)" + ASSIGN + NUM + r"\s*(?:°|度)", text)
    angle = float(angle_match[1]) if angle_match else None
    topology = _topology(text) or intent["brace_topology"]
    if section is not None and ((section.locked_angle_deg is not None and angle is not None
                                 and angle != section.locked_angle_deg)
                                or (section.brace_topology != "standard" and topology is not None
                                    and topology != section.brace_topology)):
        return ask("角度或腹杆锁定冲突", "请确认锁定的倾角与腹杆形式？")
    if section is None:
        section = box_section(**{k: v for k, v in dims.items() if k != "minimum_arm_mm"})
    if section.status == INCOMPLETE:
        return CompilationResult(INCOMPLETE, "；".join(section.reasons), section, receipt)
    if dims.get("minimum_arm_mm", 0) > max(float(section.left_arm_mm), float(section.right_arm_mm)) + 1e-6:
        return ask("伸展需求超出已确认的端塔边界", "请确认延长悬臂后的端塔位置及其外侧障碍物包络？")
    if angle is not None and not 30 <= angle <= 45:
        return CompilationResult(CLASH, "锁定倾角超出 30°–45° 筛查域", section, receipt)
    section = screen_section(section, walkway_to_soffit_mm=dims.get("walkway_to_soffit_mm"),
                             min_clearance_mm=max(section.min_clearance_mm, receipt.limit("min_clearance_mm")),
                             guard_height_mm=max(section.guard_height_mm, receipt.limit("guard_height_mm")),
                             angle_deg=angle, brace_topology=topology)
    if section.status != "OK":
        return CompilationResult(section.status, "；".join(section.reasons), section, receipt)
    if not receipt.limit("headroom_min_mm") <= float(section.walkway_to_soffit_mm) <= receipt.limit("headroom_max_mm"):
        return CompilationResult(CLASH, "踏板至梁底净高不满足控制区间", section, receipt)
    slope_match = (re.search("横坡"+ASSIGN+NUM+r"\s*%", text)
                   or re.search(NUM+r"\s*%\s*(?:的)?横坡", text))
    slope = abs(float(slope_match[1])) if slope_match else 0.0
    if "横坡" in text and not slope_match and "无横坡" not in text:
        return ask("缺少横坡百分数", "横坡是多少百分比？")
    if slope_match:
        audit.append(dict(field="crossfall_pct", source="explicit_load_case", text=slope_match[0]))
    wheel_match = re.search(r"(\d+)\s*轮(?!压|距)", text)
    wheels = int(wheel_match[1]) if wheel_match else 4
    if wheels not in {4, 6, 8} or ("轮压限" in text and "wheel_limit_kn" not in receipt.decisions):
        return ask("缺少有效轮组边界", "请给出轮组数量及单轮允许轮压（kN）？")
    chord_match = re.search(r"(?:锁定|固定)(?:主弦|弦杆|截面|规格|\s)*(\d+)[x×*](\d+)[x×*](\d+)", text, re.I)
    if chord_match:
        chord = tuple(map(int, chord_match.groups()))
        if locked_chord_mm is not None and locked_chord_mm != chord:
            return ask("规格锁冲突", "请确认唯一的主弦 B×H×t（mm）？")
        locked_chord_mm = chord
    if locked_chord_mm is not None and locked_chord_mm not in SPECS:
        return ask("锁定规格不在受控目录，未替换为邻近规格", "是否另行核定该主弦规格和节点构造？")
    grades = {grade.upper() for grade in MATERIAL_LOCK.findall(text)}
    if len(grades) > 1:
        return ask("材料硬锁冲突", "主桁必须采用哪个牌号，还是允许在多个牌号中选择？")
    if grades - set(GRADES):
        return ask("材料超出已接入的质量先验", "请核定材料牌号、弹性模量和焊接折减依据？")
    material = _explicit_material(text) or intent["stock_material"]
    if material is not None and material.lower() not in text.lower():
        return ask("缺少材料锁定依据", "请确认是否需要限定主桁材料牌号？")
    if re.search(r"(?:只准|仅限|必须使用|锁定材料)\s*(?:用|采用)?(?:Q\d|[567]\d{3})", text, re.I) and not material:
        return ask("材料超出已接入的质量先验", "请核定材料牌号、弹性模量和焊接折减依据？")
    hard_mass = bool(re.search("硬卡|硬上限|硬限|硬性|绝对不超|不得超重|不得超过|不可突破", text))
    soft_mass = not hard_mass and (q["mass_cap_waivable"] or "自重软限" in text)
    gauge_ok = bool(intent["allow_gauge_proposals"] and _gauge_request(text))
    req = ScreenInputs(payload, slope, q["actual_self_mass_kg"],
                       None if soft_mass else q["mass_cap_kg"], q["mass_cap_kg"] if soft_mass else None,
                       material, locked_chord_mm, dims.get("minimum_arm_mm", 0), wheels,
                       gauge_ok, not bool(re.search("禁止换材|不可协商换材", text)),
                       not bool(re.search("不得增轮|锁定轮数|禁止增轮", text)))
    axes = list(dict.fromkeys(intent["priority_axes"]))
    weights = _weights(axes, objective_weights)
    contract = _build_contract(task, section, receipt, req, weights, axes, audit, adapter, raw["contract_version"])
    analysis = negotiate(section, req, receipt, kb, weights)
    return CompilationResult(section=section, receipt=receipt, contract=contract, **analysis)
