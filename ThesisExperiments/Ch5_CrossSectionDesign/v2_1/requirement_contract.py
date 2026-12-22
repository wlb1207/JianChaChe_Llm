"""Role-aware load/mass normalization, independent of benchmark answers.

The legacy soft_mass_* names remain an interchange format. Canonical quantities
separate payload force, actual self mass, and mass caps (including their scope).
Total mass is never silently subtracted from or equated with payload/self mass.
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re

GRAVITY = Decimal("9.80665")
NUMBER = r"([+-]?\d+(?:\.\d+)?)"
UNIT = r"(千牛|千克|公斤|吨|kN|kg|N|t)(?![A-Za-z])"
LENGTH_UNIT = r"(mm|cm|m|毫米|厘米|米)(?![A-Za-z])"
LOAD_LABEL = r"(?:(?:总)?额定(?:总)?(?:载荷|载重|荷载|载)|(?:设计|总)?(?:载荷|载重|荷载)|总载)"
ASSIGN = r"\s*(?:(?:提高|提升|调整|增加|降低|改|增|降)(?:为|到|至|成)|设计为|核定为|定为|先按|按|为|是|取|达到|至少|不低于|不得低于|约|[:：=])?\s*"
LOAD_RE = re.compile(LOAD_LABEL + ASSIGN + NUMBER + r"\s*" + UNIT, re.I)
UNKNOWN = r"\s*(?:先|暂时|暂)?\s*(?:待定|未定|未知|不确定|未提供|尚未确定|还没定)"
LOAD_UNKNOWN = re.compile(LOAD_LABEL + UNKNOWN)
MASS_LABEL = r"(?:整车)?(?:悬吊)?(?:自重|质量|总重)|整车"
MASS_RE = re.compile(r"(?P<label>" + MASS_LABEL + r")(?P<qual>[^\d，,。；;\n]{0,18})" + NUMBER + r"\s*(千克|公斤|吨|kg|t)(?![A-Za-z])", re.I)
CAP_WORDS = re.compile(r"不超过|不得超过|不能超过|上限|封顶|控制在|别超|不超|以内|以下|至多")
HARD_WORDS = re.compile(r"绝不允许(?:适当)?超重|不允许(?:适当)?超重|严禁超重|不得超重|不能超重|不可豁免|不可突破|绝对不能突破|绝对不可突破|严格封顶|硬封顶|硬性|硬上限")
WAIVER_WORDS = re.compile(r"允许(?:适当)?超重|可以适当超重|放弃(?:轻量化|减重)|减重.{0,6}(?:可以)?让步")


def _number(value):
    if isinstance(value, bool):
        raise ValueError("Boolean is not a physical quantity")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Invalid physical quantity") from exc
    if not number.is_finite() or number <= 0:
        raise ValueError("Physical quantities must be positive and finite")
    return number


def load_to_kn(value, unit):
    factors = {"kn": Decimal(1), "千牛": Decimal(1), "n": Decimal(".001"),
               "kg": GRAVITY / 1000, "千克": GRAVITY / 1000,
               "公斤": GRAVITY / 1000, "t": GRAVITY, "吨": GRAVITY}
    factor = factors.get(str(unit).strip().lower())
    if factor is None:
        raise ValueError("Unsupported payload unit")
    return float(_number(value) * factor)


def mass_to_kg(value, unit):
    factor = {"kg": Decimal(1), "千克": Decimal(1), "公斤": Decimal(1),
              "t": Decimal(1000), "吨": Decimal(1000)}.get(str(unit).strip().lower())
    if factor is None:
        raise ValueError("Mass must use a mass unit")
    return float(_number(value) * factor)


def _length_to_mm(value, unit):
    factors = {"mm": Decimal(1), "毫米": Decimal(1), "cm": Decimal(10), "厘米": Decimal(10),
               "m": Decimal(1000), "米": Decimal(1000)}
    factor = factors.get(str(unit).strip().lower())
    if factor is None:
        raise ValueError("Unsupported section length unit")
    return float(_number(value) * factor)


def _layout_facts(result, text, current, provenance, issues):
    """Treat a number as a dimension only when tied to its own field."""
    def read(field, *patterns):
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                try:
                    value = _length_to_mm(*match.groups())
                except ValueError:
                    issues.append("INVALID_EXPLICIT_LENGTH:" + field)
                    result[field] = None
                    return None
                provenance.append({"field": field, "source": "explicit_layout", "text": match.group(0)})
                result[field] = value
                return value
        return None

    length = NUMBER + r"\s*" + LENGTH_UNIT
    free = re.search(r"(?<!不允许)(?<!禁止)(?<!不)(?<!不能)(?:自由布轨|自由选轨|允许自由推荐轨距)", text)
    if free:
        result.update(rail_mode="free", rail_gauge_mm=None)
        provenance.append({"field": "rail_mode", "source": "explicit_layout", "text": free.group(0)})
    else:
        gauge = read("rail_gauge_mm", r"(?:轨距|轨道中心距)" + ASSIGN + length,
                     length + r"\s*(?:的)?(?:既有|固定|老|旧)?轨(?:道|距)")
        if gauge is not None:
            result["rail_mode"] = "fixed"
        elif current.get("rail_mode") == "fixed" and not re.search("轨距|轨道|布轨", text):
            result.update(rail_mode="fixed", rail_gauge_mm=current.get("rail_gauge_mm"))
    if free or result.get("rail_mode") == "fixed" and result.get("rail_gauge_mm"):
        for field in ("hard_locks", "design_locks"):
            locks = [x for x in result.get(field) or [] if x != "rail_gauge"]
            if not free:
                locks.append("rail_gauge")
            result[field] = locks

    width = read("deck_total_width_mm",
                 r"(?:桥面(?:带风嘴)?(?:总)?宽|桥宽|总宽)" + ASSIGN + length,
                 length + r"\s*宽(?!\s*(?:的)?(?:底板|腹板|踏板|走道板))",
                 r"(?:^|[，,、。；;\s]|箱梁桥?|桥梁?|有个)宽" + ASSIGN + length)
    if width is None and current.get("deck_total_width_mm") and not result.get("deck_total_width_mm") and not issues:
        result["deck_total_width_mm"] = current["deck_total_width_mm"]
    # A partial model response must not erase another measurement from the
    # same brief. Match named dimensions only; plate thickness is not a width.
    resolved = []
    for field, label, aliases in (
            ("bottom_width_mm", r"(?:平?底(?:板)?(?:全)?宽|底板)", ("底板宽",)),
            ("girder_height_mm", r"梁高", ("梁高",)),
            ("web_top_width_mm", r"腹板顶(?:部)?(?:全)?宽", ("腹板顶宽",)),
            ("walkway_to_soffit_mm", r"(?:踏板(?:距|到)梁底(?:净高)?|踏板净高)", ("踏板净高",))):
        if field == "web_top_width_mm" and result.get("is_streamlined_box"):
            continue
        value = read(field, label + ASSIGN + length)
        if (value is None and result.get(field) is None and current.get(field)
                and "INVALID_EXPLICIT_LENGTH:" + field not in issues):
            result[field] = current[field]
        if result.get(field):
            resolved.extend((field, *aliases))
    if result.get("deck_total_width_mm"):
        resolved.extend(("deck_total_width_mm", "桥面总宽", "桥宽"))
    if free or result.get("rail_mode") == "fixed" and result.get("rail_gauge_mm"):
        resolved.extend(("rail_gauge_mm", "rail_mode", "轨距", "轨道模式"))
    for key in ("missing_fields", "clarification_questions"):
        if isinstance(result.get(key), list):
            result[key] = [entry for entry in result[key] if not any(x in str(entry) for x in resolved)]


def normalize_requirement(parsed, text, current_state=None):
    """Return a new requirement plus provenance/issues; never mutate inputs.

    Explicit quantities must be attached to their own role in the same clause.
    A mass cap cannot become a load, even when a preceding clause says 荷载有限.
    Unchanged payload is inherited from the previous user state, not a nearby
    number. Ambiguous/conflicting quantities block parser acceptance.
    """
    result = deepcopy(parsed)
    current = current_state or {}
    issues, provenance, warnings = [], [], []
    _layout_facts(result, text, current, provenance, issues)
    payload_role_present = any(not re.search(r"(?:桥梁|箱梁|桥面|轨道|吊点)$", text[max(0, m.start()-4):m.start()])
                               for m in re.finditer(LOAD_LABEL + r"|承载(?:能力)?|承重|提载", text))
    load_mentions = []
    for match in LOAD_RE.finditer(text):
        prefix = text[max(0, match.start()-4):match.start()]
        if re.search(r"(?:桥梁|箱梁|桥面|轨道|吊点)$", prefix):
            continue
        try:
            load_mentions.append((load_to_kn(*match.groups()), match.group(0)))
        except ValueError:
            issues.append("INVALID_EXPLICIT_PAYLOAD")
    distinct_loads = {round(value, 9) for value, _ in load_mentions}
    if len(distinct_loads) > 1:
        result["rated_load_kn"] = None
        issues.append("CONFLICTING_EXPLICIT_PAYLOADS")
    elif load_mentions:
        result["rated_load_kn"] = load_mentions[0][0]
        provenance.append({"field": "rated_load_kn", "source": "explicit_payload", "text": load_mentions[0][1]})
    elif LOAD_UNKNOWN.search(text):
        result["rated_load_kn"] = None
        provenance.append({"field": "rated_load_kn", "source": "explicit_unknown"})
    elif "rated_load_kn" in current and not payload_role_present:
        result["rated_load_kn"] = current["rated_load_kn"]
        provenance.append({"field": "rated_load_kn", "source": "previous_state_unchanged"})
    else:
        value, unit = parsed.get("rated_load_value"), parsed.get("rated_load_unit")
        if value is not None and unit:
            try:
                converted = load_to_kn(value, unit)
                existing = parsed.get("rated_load_kn")
                if existing is not None and (isinstance(existing, bool) or abs(float(existing)-converted) > .001):
                    result["rated_load_kn"] = None
                    issues.append("CONFLICTING_MODEL_PAYLOAD_REPRESENTATIONS")
                else:
                    result["rated_load_kn"] = converted
                    provenance.append({"field": "rated_load_kn", "source": "model_value_unit"})
            except (ValueError, TypeError):
                result["rated_load_kn"] = None
                issues.append("INVALID_MODEL_PAYLOAD_UNIT_OR_VALUE")

    mass_mentions, self_mentions = [], []
    for match in MASS_RE.finditer(text):
        label, qualifier = match.group("label"), match.group("qual")
        if re.search(r"载荷|载重|荷载|总载", qualifier):
            continue
        suffix = text[match.end():match.end()+3]
        is_cap = bool(CAP_WORDS.search(qualifier + suffix))
        if not is_cap and "自重" not in label:
            continue
        try:
            value = mass_to_kg(match.group(3), match.group(4))
        except ValueError:
            issues.append("INVALID_EXPLICIT_MASS")
            continue
        scope = "self_mass" if "自重" in label else "total_mass" if "总重" in label or "悬吊" in label else "unspecified_mass"
        record = {"value_kg": value, "scope": scope, "text": match.group(0)}
        (mass_mentions if is_cap else self_mentions).append(record)
    if len({item["value_kg"] for item in mass_mentions}) > 1:
        result["soft_mass_cap_kg"] = None
        issues.append("CONFLICTING_EXPLICIT_MASS_CAPS")
    elif mass_mentions:
        result["soft_mass_cap_kg"] = mass_mentions[0]["value_kg"]
        provenance.append({"field": "soft_mass_cap_kg", "source": "explicit_mass_cap", **mass_mentions[0]})
    elif "soft_mass_cap_kg" in current:
        result["soft_mass_cap_kg"] = current["soft_mass_cap_kg"]
    cap = result.get("soft_mass_cap_kg")
    # A model-supplied value/unit pair is not evidence of a payload when the
    # user only supplied a mass. Keep this rejection separate from conversion.
    if (mass_mentions or self_mentions) and not payload_role_present and "rated_load_kn" not in current and result.get("rated_load_kn") is not None:
        result["rated_load_kn"] = None
        issues.append("MODEL_PAYLOAD_UNSUPPORTED_BY_USER_ROLE")
    hard = bool(HARD_WORDS.search(text))
    positive_waiver = bool(WAIVER_WORDS.search(HARD_WORDS.sub("", text)))
    if hard:
        result["soft_mass_waivable"] = False
        if positive_waiver:
            issues.append("CONFLICTING_MASS_WAIVER_INSTRUCTIONS")
    elif positive_waiver:
        result["soft_mass_waivable"] = True
    elif "soft_mass_waivable" not in result and "soft_mass_waivable" in current:
        result["soft_mass_waivable"] = current["soft_mass_waivable"]

    for field in ("rated_load_kn", "soft_mass_cap_kg"):
        if result.get(field) is not None:
            try:
                result[field] = float(_number(result[field]))
            except ValueError:
                result[field] = None
                issues.append("INVALID_QUANTITY:" + field)
    cap = result.get("soft_mass_cap_kg")
    waiver = result.get("soft_mass_waivable", False)
    if type(waiver) is not bool:
        issues.append("INVALID_MASS_WAIVER_TYPE")
    scope = mass_mentions[0]["scope"] if mass_mentions else current.get("mass_cap_scope", "unspecified_mass")
    if cap is not None and scope != "self_mass":
        warnings.append("MASS_CAP_COMPONENTS_NEED_CONFIRMATION_BEFORE_CAE_COMPARISON")
    if len({item["value_kg"] for item in self_mentions}) > 1:
        issues.append("CONFLICTING_ACTUAL_SELF_MASS")
    quantities = {
        "rated_payload_kn": result.get("rated_load_kn"),
        "actual_self_mass_kg": self_mentions[0]["value_kg"] if len(self_mentions) == 1 else None,
        "mass_cap_kg": cap,
        "mass_cap_scope": scope if cap is not None else None,
        "hard_mass_cap_kg": cap if waiver is False else None,
        "preferred_mass_cap_kg": cap if waiver is True else None,
        "mass_cap_waivable": waiver,
    }
    return {"requirement": result, "physical_quantities": quantities,
            "provenance": provenance, "blocking_issues": sorted(set(issues)),
            "warnings": warnings, "contract_version": "2.1.0"}


def normalize_requirement_load(parsed, text, current_state=None):
    """Compatibility adapter; new callers should keep the full normalization audit."""
    return normalize_requirement(parsed, text, current_state)["requirement"]
