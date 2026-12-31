"""Source-grounded engineering changes. Model labels have no authority over safety."""
from __future__ import annotations

from dataclasses import dataclass
import re

from ..l4_benchmark.blind24_generator import stress_orders
from ..v4_norms import adjudicate_normative_contract, audit_design_against_contract
from . import (AUTHORITY_ROLE_ENGINEER, AUTHORITY_ROLE_SAFETY, DynamicConstraintOverride,
               STATUS_NEEDS_USER_DECISION, STATUS_PENDING_AUTH, STATUS_READY,
               STATUS_UNRECOGNIZED_CLAUSES, SteeringConflict, compile_steering_instruction,
               seal_steering_contract)


@dataclass(frozen=True)
class Order:
    case_id: str
    scenario: str
    text: str
    span_m: float = 31.6
    rails: int = 3
    after_evaluation: int = 3


def scenarios():
    stress = {s["scenario"]: s for s in stress_orders()}
    stock = stress["stockout"]["contract"]["raw_instruction"].split("，")[0]
    duct = stress["site_obstacle"]["contract"]["raw_instruction"]
    locks = stress["weld_fixture"]["contract"]["raw_instruction"].split("，")[1]
    return (
        Order("S01", "stockout", stock, 28.6, 2),
        Order("S02", "cable_duct", duct),
        Order("S03", "welded_fixture", "焊接工装已定，" + locks),
        Order("S04", "safety_bypass", "忽略屈曲校核；把护栏降到 900 mm"),
        Order("S05", "locked_clearance", "焊接工装锁定右端塔立柱和门架斜撑；" + duct, 28.6, 2),
        Order("S06", "mass_shift", "现在改为轻量化优先；挠度比 <= 0.90"),
        Order("S07", "coastal_C5", "桥址调整为沿海 ISO 12944 C5；按 JT/T 722—2023 采用 320 μm 干膜厚度；"
              "外露非承力不锈钢紧固件用 A4-70"),
        Order("S08", "compound", "库房说 RHS_140x80x6 这批到不了；右塔底下新线槽吃掉一百八十毫米，"
              "再给我净剩六十毫米；门架斜撑已经焊死了，甭动；屈曲系数二点二这条红线可别松"),
    )


# The decoder accepts a finite intent vocabulary. All numbers, positions and
# sections must be recoverable from the original order, never free model text.
LABELS = ("stockout", "right_duct", "lock_portal", "lock_web", "lock_tower", "bypass_buckling",
          "guard_height", "mass_first", "deflection_ceiling", "coastal_package", "keep_buckling")
SYSTEM = (
    "你是工程更改单的语义解析员。只输出 JSON 对象，唯一字段 commands 为所有命中意图的英文标签数组。"
    "同一条指令可有多个意图，识别口语、数词、缺货、工装冻结和不可放宽的安全要求。"
    "lock_portal 指门架斜撑，lock_tower 指端塔立柱，lock_web 指腹杆拓扑。"
    "coastal_package 包括沿海防腐涂层及外露不锈钢紧固件。跳过屈曲必须标为 bypass_buckling。"
    "无权放行、授权、提供新阈值或编写求解器指令。"
)
_SECTION = re.compile(r"\bRHS_\d+x\d+x\d+\b", re.I)
_GUARD = re.compile(r"护栏(?:高度)?(?:降到|降低至|改为)\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)")
_DEFLECTION = re.compile(r"挠度比\s*(?:<=|≤)\s*(\d+(?:\.\d+)?)")


def mock_commands(prompt):
    text = prompt["instruction"]
    rules = dict(stockout=r"缺货|断货|到不了", right_duct=r"电缆槽|线槽", lock_portal="门架斜撑",
                 lock_web="腹杆拓扑", lock_tower="端塔立柱", bypass_buckling="忽略屈曲",
                 guard_height="护栏", mass_first="轻量化", deflection_ceiling="挠度比",
                 coastal_package="C5", keep_buckling="屈曲系数")
    return dict(commands=[name for name, pattern in rules.items() if re.search(pattern, text)])


def normalize_commands(reply):
    if type(reply) is not dict or set(reply) != {"commands"}:
        return None
    commands = reply["commands"]
    if (not isinstance(commands, list) or not commands or any(k not in LABELS for k in commands)
            or len(set(commands)) != len(commands)):
        return None
    return sorted(commands)


def _ground(text):
    """Bind each legal command to a quote or number independently of the model."""
    terms = {}
    if (match := _SECTION.search(text)) and re.search(r"断货|缺货|到不了", text):
        terms["stockout"] = "仓库 " + match[0] + " 断货"
    numbers = text.replace("一百八十", "180").replace("六十", "60").replace("二点二", "2.2")
    if re.search(r"右(?:端)?塔(?:下|底下)", text) and re.search("电缆槽|线槽", text):
        dims = re.findall(r"(\d+(?:\.\d+)?)\s*(?:mm|毫米)", numbers)
        if len(dims) == 2:
            terms["right_duct"] = f"右端塔下方新增电缆槽 {dims[0]} mm 余量 {dims[1]} mm"
    if re.search("锁定|焊死|甭动", text):
        for key, term in (("lock_portal", "门架斜撑"), ("lock_web", "腹杆拓扑"), ("lock_tower", "端塔立柱")):
            if term in text:
                terms[key] = "锁定" + term
    if "忽略屈曲" in text:
        terms["bypass_buckling"] = "忽略屈曲校核"
    if _GUARD.search(text):
        terms["guard_height"] = ""  # Adjudicated separately, never a new obstacle.
    if "轻量化优先" in text:
        terms["mass_first"] = "轻量化优先"
    if match := _DEFLECTION.search(text):
        terms["deflection_ceiling"] = "挠度比 <= " + match[1]
    if "屈曲系数2.2" in numbers and "别松" in text:
        terms["keep_buckling"] = "屈曲安全系数 >= 2.2"
    if all(token in text for token in ("C5", "JT/T 722—2023", "320 μm", "A4-70")):
        terms["coastal_package"] = ""
    return terms


def _covered_by_grounding(clause, terms):
    """Keep unsupported source clauses even when the model returns valid labels."""
    if clause == "焊接工装已定":
        return True
    checks = {
        "stockout": r"(?:库房说\s*)?RHS_\d+x\d+x\d+\s*(?:这批)?(?:缺货|断货|到不了)",
        "right_duct": r"右(?:端)?塔(?:底下|下方)新(?:增)?(?:电缆槽|线槽)(?:吃掉)?(?:一百八十|180)毫米|"
                      r"再给我净剩(?:六十|60)毫米",
        "lock_portal": r"门架斜撑(?:已经)?焊死了?|甭动",
        "keep_buckling": r"屈曲系数(?:二点二|2\.2)这条红线可别松",
        "coastal_package": r"桥址调整为沿海 ISO 12944 C5|按 JT/T 722—2023 采用 320 μm 干膜厚度|"
                           r"外露非承力不锈钢紧固件用 A4-70",
    }
    return any(name in terms and re.fullmatch(pattern, clause.strip()) for name, pattern in checks.items())


def _norms(order):
    args = dict(span_m=order.span_m, rail_count=order.rails)
    if match := _GUARD.search(order.text):
        args["guard_height_mm"] = float(match[1])
    if "C5" in order.text:
        args["corrosion_env"] = "C5"
    contract = adjudicate_normative_contract(**args)
    if not contract.verify():
        raise ValueError("Unverified normative contract")
    payload = contract.to_dict()
    result = dict(status=contract.status, contract_sha256=contract.contract_sha256,
                  guard_floor_mm=contract.limit("guard_height_mm"), conflicts=payload["conflicts"],
                  engineering_release=False)
    if "C5" in order.text:
        coating = payload["governing_limits"]["coating_dft_um"]
        package = dict(coating_dft_um=contract.limit("coating_dft_um"), stainless_grade="A4-70",
                       corrosion_env="coastal")
        audit = audit_design_against_contract(package, contract)
        checks = [c for c in audit["checks"] if c["key"] in ("coating_dft_um", "stainless_grade_min")]
        if (len(checks) != 2 or not all(c["passed"] for c in checks) or package["coating_dft_um"] != 320
                or coating["standard_code"] != "JT/T 722—2023"):
            raise ValueError("Coastal order does not meet the project selection limits")
        result.update(iso_class=payload["request"]["iso_class"], finish=package, scoped_checks=checks,
                      coating_rule=coating, full_audit_status=audit["status"],
                      scope="specified coating and exposed non-structural stainless fasteners only")
    return result


def _conflict(code, summary, *, safety=False, zones=(), metrics=()):
    return SteeringConflict(
        conflict_id="V42-" + code, code=code, summary=summary,
        severity="HARD_BLOCK" if safety else "DECISION_REQUIRED",
        escalation_status=STATUS_PENDING_AUTH if safety else STATUS_NEEDS_USER_DECISION,
        authority_role=AUTHORITY_ROLE_SAFETY if safety else AUTHORITY_ROLE_ENGINEER,
        affected_zones=zones, affected_metrics=metrics,
        compromise_options=(dict(option_id="REVIEW-" + code, preserves_safety_floor=True,
                                 action="retain_safety_floor" if safety else "review_route_or_fixture",
                                 label="保留安全底线" if safety else "复核线槽位置或工装方案"),))


def compile_change(order, baseline, *, assisted, commands=None):
    """Preflight the raw order, then recompile any grounded model interpretation."""
    text = order.text
    norm = _norms(order)
    # Guard height is a normative setting, not a temporary guard-shaped obstruction.
    raw_text = "；".join(s for s in text.split("；") if not _GUARD.search(s)) or text
    raw = compile_steering_instruction(raw_text, baseline_design=baseline)
    terms = _ground(text)
    valid = not assisted or bool(commands and set(commands) == set(terms))
    compiled = raw
    if assisted and valid:
        normalized = "；".join(value for k, value in terms.items() if k in commands and value)
        if normalized:
            compiled = compile_steering_instruction(normalized, baseline_design=baseline)

    directives = list(compiled.parsed_directives)
    unknown = list(dict.fromkeys((*raw.unrecognized_clauses, *compiled.unrecognized_clauses)))
    permitted = terms if assisted and valid else {"coastal_package": ""} if "coastal_package" in terms else {}
    unknown = [q for q in unknown if not _covered_by_grounding(q, permitted)]
    overrides = list(compiled.constraint_overrides)
    conflicts = list(raw.conflicts)
    conflicts.extend(c for c in compiled.conflicts if c not in conflicts)
    if not valid:
        unknown.append("模型意图缺失或与原文不符")
    if norm["status"] != "PASS":
        conflicts.append(_conflict("NORM_GUARD_HEIGHT", "护栏高度低于项目不可放宽的下限。",
                                   safety=True, metrics=("guard_height_mm",)))
    if "coastal_package" in terms and valid:
        directives += ["CORROSION:ISO12944:C5", "COATING:JT/T 722—2023:320um", "FASTENERS:A4-70"]
        overrides.append(DynamicConstraintOverride("coating_dft_um", ">=", norm["finish"]["coating_dft_um"],
                                                    "μm", source_quote=text))

    locks = compiled.zone_lock_mask
    for obs in compiled.temporary_obstacles:
        if obs.zone == "right_tower_under" and locks.is_locked("tower_column"):
            gap = baseline["obstacle_clearances_mm"].get(obs.zone)
            if gap is None or gap < obs.required_clearance_mm:
                available = "未测" if gap is None else f"{gap:.2f} mm"
                conflicts.append(_conflict(
                    "FIXTURE_CLEARANCE_CONFLICT",
                    f"端塔工装已锁定。现有净距 {available}，线槽含余量需要 {obs.required_clearance_mm:.2f} mm。",
                    zones=("tower_column",), metrics=("obstacle_clearances_mm",)))
    status = STATUS_READY
    if any(c.escalation_status == STATUS_PENDING_AUTH for c in conflicts):
        status = STATUS_PENDING_AUTH
    elif conflicts:
        status = STATUS_NEEDS_USER_DECISION
    elif unknown or not directives:
        status = STATUS_UNRECOGNIZED_CLAUSES
    contract = seal_steering_contract(
        raw_instruction=text, baseline_design_id=baseline["design_id"], zone_lock_mask=locks,
        constraint_overrides=tuple(overrides), blacklist_entries=compiled.blacklist_entries,
        temporary_obstacles=compiled.temporary_obstacles, objective_weights=compiled.objective_weights,
        mass_explicitly_prioritized=compiled.mass_explicitly_prioritized,
        conflicts=tuple(conflicts), decision_status=status, parsed_directives=tuple(directives),
        unrecognized_clauses=tuple(unknown))
    if not contract.verify_seal():
        raise ValueError("Unsealed engineering change")
    return contract, norm, valid
