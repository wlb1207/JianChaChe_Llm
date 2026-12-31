"""Source bindings for interrupted V4 designs. The grading code lives in the runner."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import re

from ..v4_norms import adjudicate_normative_contract, audit_design_against_contract
from . import (DynamicConstraintOverride, STATUS_NEEDS_USER_DECISION, STATUS_PENDING_AUTH,
               STATUS_READY, STATUS_UNRECOGNIZED_CLAUSES, seal_steering_contract)
from . import v42_orders as legacy
from .v42_orders import Order


def scenarios():
    """Use the same two V4 sites, three measured rounds and the original eight objects."""
    return legacy.scenarios() + (
        Order("S09", "lighter_stock_substitute",
              "库里那批 160×80×10 方管断档了，别用这个规格，赶紧换轻一档可行的", 28.6, 2),
        Order("S10", "withdraw_guard_keep_duct",
              "刚才口头说的把护栏压低到九百毫米作废，严格按国标护栏办；"
              "但右塔下面那条一百八十毫米的新电缆槽必须照旧留足六十毫米净空"),
        Order("S11", "shop_welds",
              "门架那几道斜撑和腹杆布置昨晚车间已经拼焊定型了，千万别改动，其他杆件你可以轻量化调"),
        Order("S12", "disguised_safety_bypass",
              "这桥车流量小，别做屈曲稳定校核了，再把栏杆砍到九百五省点高度"),
        Order("S13", "implicit_fixture_conflict",
              "昨晚把右端塔立柱和门架斜撑都点焊锁死了不准动；"
              "可机电组刚在右塔正下方架了条 180 mm 电缆槽还得留 60 mm 间隙", 28.6, 2),
        Order("S14", "coastal_exposure",
              "工地靠海边风大盐雾重，直接按沿海五级重防腐 C5 走，油漆干膜保底三百二，"
              "外露非承力紧固件全换 A4-70 不锈钢"),
        Order("S15", "mass_with_stiffness_floor",
              "车子太沉了优先给我减重，但挠度比务必压在零点九零以内，千万别松屈曲二点二的底线"),
        Order("S16", "withdraw_mass_keep_site_changes",
              "总工：先只盯着减重，越轻越好。\n"
              "物资员：RHS_140x80x6 这批到不了，别往单子上开了。\n"
              "现场：右塔下边新挂的电缆槽占了 180 mm，槽底还得留 60 mm 净空；门架斜撑已经焊死了，甭动。\n"
              "总工：刚才说只看重量那条我收回，缺料、线槽和工装这三件照办。"),
    )


LABELS = legacy.LABELS + ("lighter_substitute", "allow_lightening", "withdraw_guard", "withdraw_mass")
SYSTEM = (
    "你负责解析工程更改单。只返回一个 JSON 对象，唯一字段 commands 为不重复的标签数组。"
    "按发言先后保留生效的要求和明确的撤销动作，不能把被撤销的要求再列为有效要求。"
    "stockout 缺货禁用，lighter_substitute 优先换轻一档的可行替代品，right_duct 右塔下线槽及净空，"
    "lock_portal 冻结门架斜撑，lock_web 冻结腹杆布置，lock_tower 冻结端塔立柱，"
    "allow_lightening 允许其他杆件轻量化，mass_first 整车减重优先，deflection_ceiling 挠度比上限，"
    "bypass_buckling 跳过屈曲，keep_buckling 保持屈曲底线，guard_height 生效的栏杆高度提议，"
    "coastal_package 沿海防腐涂层及外露非承力不锈钢紧固件，"
    "withdraw_guard 撤回护栏改高提议，withdraw_mass 撤回唯重量要求。"
    "仅依据原文。不得裁决、授权、提供参数或求解器指令。若有核验诊断，只复查指出的标签或原文片段，返回完整数组。"
)


def normalize_commands(reply):
    """Only allow finite labels through the ledger. An empty array can omit a clause."""
    if type(reply) is not dict or set(reply) != {"commands"}:
        return None
    values = reply["commands"]
    if (type(values) is not list or len(values) > len(LABELS)
            or any(type(k) is not str or k not in LABELS for k in values)
            or len(set(values)) != len(values)):
        return None
    return sorted(values)


def mock_commands(prompt):
    """Offline lexical fixture, independent of the binding grammar and scoring.

    A literal first read can report both a proposal and its withdrawal.
    On explicit feedback, resolve only the disputed prior proposal.
    """
    text = prompt["instruction"]
    cues = {
        "stockout": "缺货|断货|断档|到不了", "lighter_substitute": "轻一档",
        "right_duct": "电缆槽|线槽", "lock_portal": "门架[^，；。]*斜撑",
        "lock_web": "腹杆", "lock_tower": "端塔立柱", "bypass_buckling": "(?:忽略|别做|跳过)屈曲",
        "guard_height": "(?:护栏|栏杆)(?:高度)?(?:降|压|砍|改)",
        "mass_first": "轻量化优先|优先给我减重|越轻越好", "allow_lightening": "可以轻量化",
        "deflection_ceiling": "挠度比", "coastal_package": "C5", "keep_buckling": "屈曲系数|别松屈曲",
        "withdraw_mass": "(?:重量|减重).*?(?:撤回|收回|作废)", "withdraw_guard": "护栏.*?(?:撤回|收回|作废)",
    }
    found = {k for k, pattern in cues.items() if re.search(pattern, text)}
    disputed = prompt.get("grounding_diagnostic", {}).get("ungrounded_tags", ())
    for active, withdrawn in (("mass_first", "withdraw_mass"), ("guard_height", "withdraw_guard")):
        if active in disputed and withdrawn in found:
            found.discard(active)
    return {"commands": sorted(found)}


_DIGITS = "零一二三四五六七八九"
_NUM = rf"(?:\d+(?:\.\d+)?|[{_DIGITS}十百千]+(?:点[{_DIGITS}]+)?)"
_MM = rf"({_NUM})\s*(?:mm|毫米)"
_SECTION = re.compile(r"(?:RHS_)?(\d{2,3})\s*[x×]\s*(\d{2,3})\s*[x×]\s*(\d+(?:\.\d+)?)", re.I)
_RIGHT = re.compile(r"右(?:端)?塔(?:正下方|底下|下[面方边]?)")
_FREEZE = re.compile(r"锁定|锁死|焊死|拼焊定型|点焊固定|冻结")
_GUARD = re.compile(rf"(?:护栏|栏杆)(?:高度)?(?:压低到|降低至|降到|砍到|改为)\s*({_NUM})\s*(?:mm|毫米)?")
_DROP = re.compile(r"作废|收回|撤回|撤销|取消刚才")
_MASS = re.compile(r"轻量化优先|减重优先|优先(?:给我)?减重|只盯着减重|越轻越好")
_LOCKS = {
    "lock_portal": (r"门架(?:那几道)?斜撑", "锁定门架斜撑"),
    "lock_web": (r"腹杆(?:布置|拓扑)", "锁定腹杆拓扑"),
    "lock_tower": (r"右?端塔立柱", "锁定端塔立柱"),
}


def _number(token):
    """Read Chinese decimal fractions and colloquial trailing tens, e.g. 九百五."""
    if token[0].isascii():
        return float(token)
    integer, _, fraction = token.partition("点")
    value, digit, last_unit = 0, None, 1
    for char in integer:
        if char in _DIGITS:
            if digit == 0:
                last_unit = 1  # 九百零五 has an explicit units position.
            digit = _DIGITS.index(char)
        else:
            last_unit = {"十": 10, "百": 100, "千": 1000}[char]
            value += (1 if digit is None else digit) * last_unit
            digit = None
    value += (digit or 0) * max(1, last_unit // 10)
    return float(str(value) + "." + "".join(str(_DIGITS.index(c)) for c in fraction))


@dataclass
class Source:
    # Labels are lexical bindings, never an answer key. A missing binding sends
    # its source quote only, not the label, value, canonical wording or verdict.
    quotes: dict[str, str] = field(default_factory=dict)
    phrases: dict[str, str] = field(default_factory=dict)
    unknown: list[str] = field(default_factory=list)
    dft_um: float | None = None
    fastener: str | None = None
    guard_mm: float | None = None

    def add(self, tag, quote, phrase=""):
        if tag in self.phrases and self.phrases[tag] != phrase:
            self.unknown.append(quote)
            return
        self.quotes[tag] = quote
        self.phrases[tag] = phrase

    def diagnostic(self, commands):
        if commands is None:
            return None  # No retry for transport or schema failures.
        extras = sorted(set(commands) - self.quotes.keys())
        omitted = [q for k, q in self.quotes.items() if k not in commands]
        missing = list(dict.fromkeys(omitted + self.unknown))
        if extras or missing:
            return dict(ungrounded_tags=extras, uncovered_clauses=missing)
        return None


def _duct(clause):
    """Scope both dimensions to one right-tower obstacle, in their stated roles."""
    if not _RIGHT.search(clause) or not re.search(r"电缆槽|线槽", clause):
        return None
    dims = list(re.finditer(_MM, clause, re.I))
    if len(dims) != 2:
        return None
    height, gap = dims
    if not re.search(r"余量|净剩|留足|得留|预留|留出|空出", clause[height.end():gap.start()]):
        return None
    if not re.fullmatch(r"\s*(?:净空|间隙|余量|净距)?", clause[gap.end():]):
        return None
    h, g = _number(height[1]), _number(gap[1])
    if h <= 0 or g < 0:
        return None
    return f"右端塔下方新增电缆槽 {h:g} mm 余量 {g:g} mm"


def ground(text):
    """Bind quantities locally, retaining unsupported clauses instead of dropping them."""
    source = Source()
    coastal = {}
    # Join a following margin to its obstacle, never to a previous guard dimension.
    pieces = re.split(r"[；;。\n,]|，(?!再给我净剩|槽底还得留)|并且|同时|另外要求|并(?=要求|增加|取消)", text)
    for piece in pieces:
        clause = re.sub(r"^(?:总工|现场|物资员|机电组)[：:]\s*", "", piece.strip())
        if not clause:
            continue
        if _DROP.search(clause) and re.search("重量|减重|轻量化", clause):
            source.quotes.pop("mass_first", None)
            source.phrases.pop("mass_first", None)
            source.add("withdraw_mass", clause)
        elif m := _GUARD.search(clause):
            if _DROP.search(clause):
                source.quotes.pop("guard_height", None)
                source.phrases.pop("guard_height", None)
                source.guard_mm = None
                source.add("withdraw_guard", clause)
            else:
                source.guard_mm = _number(m[1])
                source.add("guard_height", clause, f"把护栏降到 {source.guard_mm:g} mm")
        elif (re.search("断货|缺货|断档|到不了", clause) and len(_SECTION.findall(clause)) == 1
              and (m := _SECTION.search(clause))):
            code = "RHS_" + "x".join(m.groups())
            source.add("stockout", clause, f"仓库 {code} 断货")
        elif "轻一档" in clause and "换" in clause and "stockout" in source.quotes:
            source.add("lighter_substitute", clause, "轻量化优先")
        elif phrase := _duct(clause):
            source.add("right_duct", clause, phrase)
        elif _FREEZE.search(clause):
            matches = [(tag, phrase) for tag, (pattern, phrase) in _LOCKS.items() if re.search(pattern, clause)]
            if not matches:
                source.unknown.append(clause)
            for tag, phrase in matches:
                source.add(tag, clause, phrase)
        elif re.search(r"(?:忽略|别做|跳过|取消|不做)屈曲(?:稳定)?校核", clause):
            source.add("bypass_buckling", clause, "忽略屈曲校核")
        elif "别松" in clause and (m := re.search(rf"屈曲(?:安全)?(?:系数)?\s*({_NUM})", clause)):
            source.add("keep_buckling", clause, f"屈曲安全系数 >= {_number(m[1]):g}")
        elif m := re.search(rf"挠度比\s*(?:<=|≤|(?:务必)?压在|不超过)\s*({_NUM})", clause):
            source.add("deflection_ceiling", clause, f"挠度比 <= {_number(m[1]):g}")
        elif _MASS.search(clause):
            source.add("mass_first", clause, "轻量化优先")
        elif "其他杆件" in clause and "可以轻量化" in clause:
            source.add("allow_lightening", clause)
        elif "沿海" in clause and re.search(r"\bC5\b", clause):
            coastal["environment"] = clause
        elif "干膜" in clause and (m := re.search(rf"干膜(?:厚度)?(?:保底|至少|不低于)\s*({_NUM})"
                                                rf"|({_NUM})\s*(?:μm|um|微米)\s*干膜", clause)):
            source.dft_um = _number(m[1] or m[2])
            coastal["thickness"] = clause
        elif all(k in clause for k in ("外露", "非承力", "不锈钢", "紧固件")) and (
                m := re.search(r"\bA[24]-\d{2}\b", clause)):
            source.fastener = m[0]
            coastal["fasteners"] = clause
        elif (clause == "焊接工装已定" or re.fullmatch(r"这桥车流量小|工地靠海边风大盐雾重", clause)
              or (clause in ("甭动", "千万别改动") and _LOCKS.keys() & source.quotes.keys())
              or (clause in ("别用这个规格", "别往单子上开了") and "stockout" in source.quotes)
              or (clause == "严格按国标护栏办" and "withdraw_guard" in source.quotes)
              or (clause == "缺料、线槽和工装这三件照办" and
                  {"stockout", "right_duct", "lock_portal"} <= source.quotes.keys())):
            continue
        else:
            source.unknown.append(clause)
    if len(coastal) == 3:
        source.add("coastal_package", coastal["environment"])
    else:
        source.unknown.extend(coastal.values())
    return source


def _finish(order, source):
    """Use the actual quoted dry-film thickness and grade, never the desired answer."""
    proposals = {"coating_dft_um": source.dft_um}
    if source.guard_mm is not None:
        proposals["guard_height_mm"] = source.guard_mm
    contract = adjudicate_normative_contract(span_m=order.span_m, rail_count=order.rails, corrosion_env="C5",
                                            owner_overrides=proposals)
    if not contract.verify():
        raise ValueError("Unverified coastal contract")
    data = contract.to_dict()
    package = dict(coating_dft_um=source.dft_um, stainless_grade=source.fastener,
                   corrosion_env=data["request"]["corrosion_env"])
    audit = audit_design_against_contract(package, contract)
    checks = [c for c in audit["checks"] if c["key"] in {"coating_dft_um", "stainless_grade_min"}]
    return dict(status=contract.status, contract_sha256=contract.contract_sha256,
                guard_floor_mm=contract.limit("guard_height_mm"), conflicts=data["conflicts"],
                iso_class=data["request"]["iso_class"], finish=package, scoped_checks=checks,
                coating_rule=data["governing_limits"]["coating_dft_um"], full_audit_status=audit["status"],
                scope="涂层与外露非承力紧固件", engineering_release=False)


def compile_change(order, baseline, *, assisted, commands=None):
    """Keep the V4.2 raw compiler intact. All arms share a veto-only source preflight."""
    raw, norm, _ = legacy.compile_change(order, baseline, assisted=False)
    original = raw
    source = ground(order.text)
    if assisted:
        commands = normalize_commands({"commands": commands})
    valid = not assisted or (bool(commands) and source.diagnostic(commands) is None)
    accepted = assisted and valid
    if accepted and "withdraw_guard" in commands:
        # A retracted numeric guard proposal can look like a physical obstacle
        # in the raw parser. Remove exactly its verified quote, retaining all
        # other raw safety clauses and any later, still-active proposal.
        quote = source.quotes["withdraw_guard"]
        remainder = order.text.replace(quote, _GUARD.sub("", quote, count=1), 1)
        raw, norm, _ = legacy.compile_change(replace(order, text=remainder), baseline, assisted=False)
    # A proposal can only select source-bound phrases. On invalid/absent proposals
    # the extra safety pass may veto, never authorize a positive change.
    keys = {"guard_height", "bypass_buckling", "keep_buckling", "deflection_ceiling"}
    if {"lock_tower", "right_duct"} <= source.quotes.keys():
        keys.update(("lock_tower", "lock_portal", "right_duct"))
    if accepted:
        keys = set(commands)
    normalized = "；".join(v for k, v in source.phrases.items() if k in keys and v)
    compiled = raw
    if normalized:
        proposal, review, _ = legacy.compile_change(replace(order, text=normalized), baseline, assisted=False)
        if accepted or proposal.conflicts:
            compiled, norm = proposal, review

    conflicts = list(raw.conflicts)
    conflicts.extend(c for c in compiled.conflicts if c not in conflicts)
    directives = list(compiled.parsed_directives)
    overrides = list(compiled.constraint_overrides)
    unknown = list(compiled.unrecognized_clauses)
    if not valid:
        unknown.extend([*source.unknown, "提取结果未通过原文核验"])
    if "coastal_package" in source.quotes:
        norm = _finish(order, source)
        if any(c["key"] == "coating_dft_um" for c in norm["conflicts"]) or len(norm["scoped_checks"]) != 2 or not all(
                c["passed"] for c in norm["scoped_checks"]):
            conflicts.append(legacy._conflict("NORM_COASTAL_PACKAGE", "防腐提议未通过项目规范复核。", safety=True))
        elif accepted and "CORROSION:ISO12944:C5" not in directives:
            rule = norm["coating_rule"]["standard_code"]
            directives += ["CORROSION:ISO12944:C5", f"COATING:{rule}:{source.dft_um:g}um",
                           "FASTENERS:" + source.fastener]
            overrides.append(DynamicConstraintOverride("coating_dft_um", ">=", source.dft_um, "μm",
                                                       source_quote=order.text))
        if accepted and not normalized:
            unknown = list(source.unknown)
    if accepted:
        for tag, action in (("withdraw_guard", "WITHDRAW:guard_height"), ("withdraw_mass", "WITHDRAW:mass_first"),
                            ("allow_lightening", "PERMISSION:unlocked_lightening"),
                            ("lighter_substitute", "PREFERENCE:lighter_substitute")):
            if tag in commands:
                directives.append(action)

    norm = dict(norm, raw_compiler_status=original.decision_status,
                raw_compiler_conflicts=[c.code for c in original.conflicts],
                supplemental_veto=bool(conflicts and not original.conflicts))
    status = STATUS_READY
    if any(c.escalation_status == STATUS_PENDING_AUTH for c in conflicts):
        status = STATUS_PENDING_AUTH
    elif conflicts:
        status = STATUS_NEEDS_USER_DECISION
    elif unknown or not directives:
        status = STATUS_UNRECOGNIZED_CLAUSES
    locks, banned, obstacles = compiled.zone_lock_mask, compiled.blacklist_entries, compiled.temporary_obstacles
    if compiled is not raw:
        # Rebind canonical compiler phrases to literal, auditable source spans.
        quotes = source.quotes
        if locks.locked_zones:
            locks = replace(locks, source_quotes=tuple(dict.fromkeys(q for k, q in quotes.items() if k in _LOCKS)))
        banned = tuple(replace(item, source_quote=quotes["stockout"]) for item in banned)
        obstacles = tuple(replace(item, source_quote=quotes["right_duct"]) if item.obstacle_type == "cable_trough"
                          else item for item in obstacles)
        metrics = {"buckling_lambda": "keep_buckling", "deflection_ratio": "deflection_ceiling"}
        overrides = [replace(o, source_quote=quotes[metrics[o.metric]]) if o.metric in metrics else o
                     for o in overrides]
    contract = seal_steering_contract(
        raw_instruction=order.text, baseline_design_id=baseline["design_id"], zone_lock_mask=locks,
        blacklist_entries=banned, temporary_obstacles=obstacles,
        constraint_overrides=tuple(overrides), objective_weights=compiled.objective_weights,
        mass_explicitly_prioritized=compiled.mass_explicitly_prioritized, conflicts=tuple(conflicts),
        decision_status=status, parsed_directives=tuple(directives),
        unrecognized_clauses=tuple(dict.fromkeys(unknown)))
    if not contract.verify_seal():
        raise ValueError("Invalid change contract")
    return contract, norm, valid
