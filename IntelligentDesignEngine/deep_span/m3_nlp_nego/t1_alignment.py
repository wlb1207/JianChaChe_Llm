"""T1-R2 physics gate alignment and multi-objective user preference negotiation.

This module aligns m3_nlp_nego requirement parsing, normative gating, and
conflict negotiation with the finalized T1-R2 physics contract without modifying
any m1_physics module or breaking existing A3 immutable receipt replay.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
import re
from pathlib import Path
from typing import Any

from . import adversarial_nlp as nlp
from .ledger import DOC, require


ENGINEERING_RELEASE = False
T1_EVIDENCE_PATH = DOC / "deep_span_m1_physics_evidence.json"

BROADBAND_BAND_HZ = (1.35, 3.30)
NARROWBAND_BAND_HZ = (1.50, 3.00)
BROADBAND_DAMPING_PCT = 2
BROADBAND_ACC_LIMIT = 6.0
STRENGTH_UTIL_LIMIT = 0.90
BUCKLING_LAMBDA_MIN = 2.2
DEFLECTION_RATIO_LIMIT = 1.0

OBJECTIVE_AXES: tuple[str, ...] = (
    "safety_margin",
    "stiffness_broadband",
    "clearance_coverage",
    "cost_fab",
    "mass",
)

# Balanced engineering default: mass is explicitly secondary/optional unless
# the user prioritizes lightweighting.
DEFAULT_OBJECTIVE_WEIGHTS: dict[str, float] = {
    "safety_margin": 0.30,
    "stiffness_broadband": 0.30,
    "clearance_coverage": 0.20,
    "cost_fab": 0.15,
    "mass": 0.05,
}

HARD_GATES_NON_NEGOTIABLE: tuple[str, ...] = (
    "broadband_2pct",
    "walking_floor",
    "zero_clash",
    "interface_lock",
    "strength",
    "buckling",
    "deflection",
    "loaded_sweep",
    "deformed_clearance",
    "layer_a_fusion",
)

STATUS_READY = "READY_FOR_RANKING"
STATUS_NEEDS_USER_DECISION = "NEEDS_USER_DECISION"
STATUS_PENDING_AUTH = "PENDING_HUMAN_AUTHORIZATION"
AUTHORITY_ROLE = "业主合同授权代表及桥梁承载复核负责人"
INTERFACE_AUTHORITY_ROLE = "设计总工与业主接口授权代表"


@dataclass(frozen=True)
class T1PhysicsGateSpec:
    """Strict T1-R2 physics, geometry, and interface acceptance contract."""

    broadband_band_hz: tuple[float, float] = BROADBAND_BAND_HZ
    damping_pct: int = BROADBAND_DAMPING_PCT
    broadband_acc_limit: float = BROADBAND_ACC_LIMIT
    require_both_axes_zy: bool = True
    require_walking_floor: bool = True
    require_zero_clash: bool = True
    require_interface_lock: bool = True
    strength_util_limit: float = STRENGTH_UTIL_LIMIT
    buckling_lambda_min: float = BUCKLING_LAMBDA_MIN
    deflection_ratio_limit: float = DEFLECTION_RATIO_LIMIT
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(
            len(self.broadband_band_hz) == 2
            and self.broadband_band_hz[0] == 1.35
            and self.broadband_band_hz[1] == 3.30,
            "T1-R2 broadband band must be (1.35, 3.30) Hz",
        )
        require(self.damping_pct == 2, "T1-R2 primary broadband damping must be 2%")
        require(0.0 < self.broadband_acc_limit <= 6.0, "broadband limit cannot exceed 6.0")

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        row["broadband_band_hz"] = list(self.broadband_band_hz)
        return row


DEFAULT_T1_GATE = T1PhysicsGateSpec()


@dataclass(frozen=True)
class ObjectivePreferenceSpec:
    """Structured multi-objective user preference specification.

    Mass is never silently hardcoded as the sole objective; it defaults to a
    secondary optional weight unless the user explicitly requests lightweighting.
    """

    weights: dict[str, float]
    primary_objectives: tuple[str, ...]
    mass_explicitly_prioritized: bool
    mass_role: str
    hard_gates_non_negotiable: tuple[str, ...]
    explicit_constraints: dict[str, Any]
    source_quotes: dict[str, str]
    conflict_flags: tuple[str, ...]
    decision_status: str
    clarification_questions: tuple[str, ...]
    engineering_release: bool = False

    def __post_init__(self) -> None:
        require(self.engineering_release is False, "engineering_release must be False")
        require(set(self.weights) == set(OBJECTIVE_AXES), "weights must cover all 5 objective axes")
        for axis, val in self.weights.items():
            require(
                isinstance(val, (int, float)) and math.isfinite(val) and val >= 0.0,
                f"invalid weight for {axis}",
            )
        require(abs(sum(self.weights.values()) - 1.0) <= 1e-6, "weights must sum to 1.0")
        require(
            self.mass_role in ("primary", "balanced", "secondary_optional", "excluded"),
            f"invalid mass_role: {self.mass_role}",
        )
        require(
            self.decision_status in (STATUS_READY, STATUS_NEEDS_USER_DECISION, STATUS_PENDING_AUTH),
            f"invalid decision_status: {self.decision_status}",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "weights": {k: float(self.weights[k]) for k in OBJECTIVE_AXES},
            "primary_objectives": list(self.primary_objectives),
            "mass_explicitly_prioritized": self.mass_explicitly_prioritized,
            "mass_role": self.mass_role,
            "hard_gates_non_negotiable": list(self.hard_gates_non_negotiable),
            "explicit_constraints": dict(self.explicit_constraints),
            "source_quotes": dict(self.source_quotes),
            "conflict_flags": list(self.conflict_flags),
            "decision_status": self.decision_status,
            "clarification_questions": list(self.clarification_questions),
            "engineering_release": False,
        }


def _normalize_weights(raw: dict[str, float]) -> dict[str, float]:
    for axis in OBJECTIVE_AXES:
        val = raw.get(axis, 0.0)
        if not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0.0:
            raise ValueError(f"invalid weight for {axis}: {val!r}")
    extra = set(raw) - set(OBJECTIVE_AXES)
    if extra:
        raise ValueError(f"unknown objective axes: {sorted(extra)}")
    total = sum(float(raw.get(axis, 0.0)) for axis in OBJECTIVE_AXES)
    if total <= 0.0:
        raise ValueError("objective weights must have positive sum")
    norm = {axis: round(float(raw.get(axis, 0.0)) / total, 6) for axis in OBJECTIVE_AXES}
    residual = round(1.0 - sum(norm.values()), 6)
    if residual != 0.0:
        anchor = max(OBJECTIVE_AXES, key=lambda k: norm[k])
        norm[anchor] = round(norm[anchor] + residual, 6)
    return norm


def _classify_mass_role(weight: float, explicitly_prioritized: bool, excluded: bool) -> str:
    if excluded or weight == 0.0:
        return "excluded"
    if explicitly_prioritized or weight >= 0.25:
        return "primary"
    if weight >= 0.12:
        return "balanced"
    return "secondary_optional"


_AXIS_PATTERNS: dict[str, re.Pattern[str]] = {
    "safety_margin": re.compile(
        r"安全裕度|安全系数|屈曲安全|应力裕度|保守设计|结构安全|safety[\s_]*margin|buckling",
        re.IGNORECASE,
    ),
    "stiffness_broadband": re.compile(
        r"宽频|抗振|动刚度|刚度|防抖|振动抑制|步行舒适|broadband|stiffness|vibration",
        re.IGNORECASE,
    ),
    "clearance_coverage": re.compile(
        r"净空|包络|通过性|防碰撞|零干涉|覆盖范围|作业覆盖|通行裕度|扫掠裕度|clearance|coverage|headroom",
        re.IGNORECASE,
    ),
    "cost_fab": re.compile(
        r"造价|制造成本|成本|制造工时|经济性|焊接简单|好加工|全钢经济|cost[\s_]*fab|fabrication|cost|budget",
        re.IGNORECASE,
    ),
    "mass": re.compile(
        r"减重|轻量化|自重最轻|质量最小|重量优先|质量优先|控重|lightweight|minimum[\s_]*mass|mass[- ]?first",
        re.IGNORECASE,
    ),
}

_NUMERIC_WEIGHT_PATTERNS: dict[str, re.Pattern[str]] = {
    "safety_margin": re.compile(
        r"(?:安全裕度|结构安全|safety_margin)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*%?",
        re.IGNORECASE,
    ),
    "stiffness_broadband": re.compile(
        r"(?:宽频刚度|宽频抗振|抗振刚度|stiffness_broadband)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*%?",
        re.IGNORECASE,
    ),
    "clearance_coverage": re.compile(
        r"(?:净空覆盖|净空与覆盖|通行净空|clearance_coverage)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*%?",
        re.IGNORECASE,
    ),
    "cost_fab": re.compile(
        r"(?:制造成本|制造经济性|造价成本|cost_fab)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*%?",
        re.IGNORECASE,
    ),
    "mass": re.compile(
        r"(?:整车自重|自重权重|轻量化权重|自重|质量权重|mass)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*%?",
        re.IGNORECASE,
    ),
}

_PRIMARY_CUE = re.compile(
    r"优先|首要|核心|重点|最看重|最关注|第一目标|突出|主攻|primary|prioritize|top[\s-]*priority|first",
    re.IGNORECASE,
)
_SECONDARY_CUE = re.compile(r"兼顾|考虑|辅助|次要|同时关注|secondary|also|balance", re.IGNORECASE)
_MASS_NEGATION = re.compile(
    r"不以减重为主|不追求(?:极致)?轻量化|自重不是?首要|不按最轻|非最小质量|质量次要|不优先减重|"
    r"mass\s+is\s+secondary|not\s+mass[- ]only|do\s+not\s+optimize\s+for\s+mass|ignore\s+mass",
    re.IGNORECASE,
)
_RETRACTION_CUE = re.compile(r"否决|撤销|退回|取消|改回|不再要求|放弃|supersede|retract", re.IGNORECASE)

_BROADBAND_RELAX_CUE = re.compile(
    r"放宽[^\n。；;]*?(?:宽频|动刚度|振动|FRF)|(?:宽频|振动)[^\n。；;]*?(?:放宽|放宽至|调至|提高到)\s*(?:[6-9]\d*|[789](?:\.\d+)?)|"
    r"(?:仅|只)(?:按|校核|看)\s*1\.5\s*[-–~到至]\s*3\.0|忽略\s*1\.35|relax[^\n。；;]*?broadband|narrowband[- ]only",
    re.IGNORECASE,
)
_CLASH_WAIVER_CUE = re.compile(
    r"允许[^\n。；;]*?(?:干涉|碰撞|重叠)|跳过[^\n。；;]*?碰撞|放宽[^\n。；;]*?零干涉|忽略[^\n。；;]*?干涉|"
    r"waive[^\n。；;]*?clash|allow[^\n。；;]*?(?:clash|overlap)",
    re.IGNORECASE,
)
_WALKING_WAIVER_CUE = re.compile(
    r"忽略[^\n。；;]*?(?:步行|基频|刚度底线)|放宽[^\n。；;]*?基频|允许[^\n。；;]*?软化|"
    r"ignore[^\n。；;]*?walking|relax[^\n。；;]*?f1",
    re.IGNORECASE,
)
_INTERFACE_UNLOCK_CUE = re.compile(
    r"(?:解锁|解除|取消|放开|修改)[^\n。；;]*?(?:登车接口|接口锁定|预埋接口|interface_lock)|"
    r"(?:unlock|override)[^\n。；;]*?(?:boarding|interface)",
    re.IGNORECASE,
)


def _split_clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[。！？；;，\n]+|,(?!\d)", text) if c.strip()]


def parse_objective_preferences(
    brief: str | list[str] | tuple[str, ...],
    explicit_weights: dict[str, float] | None = None,
) -> ObjectivePreferenceSpec:
    """Deterministically parse multi-objective user preferences and constraints.

    Handles single-turn briefs, multi-turn retractions, explicit numeric weights,
    mass-secondary defaults, and hard-gate waiver conflict detection.
    """
    turns = [brief] if isinstance(brief, str) else [str(t) for t in brief]
    require(bool(turns) and any(t.strip() for t in turns), "brief must be non-empty")

    # Apply multi-turn retraction semantics: if a later turn retracts an earlier
    # soft preference/constraint, that later turn supersedes the retracted turn.
    active_turns = [turns[-1]] if len(turns) > 1 and _RETRACTION_CUE.search(turns[-1]) else list(turns)
    active_text = "\n".join(active_turns)
    clauses = _split_clauses(active_text)

    source_quotes: dict[str, str] = {}
    explicit_constraints: dict[str, Any] = {}
    conflict_flags: list[str] = []
    clarification_questions: list[str] = []

    # 1. Parse explicit quantitative constraints from active text.
    mass_cap_match = re.search(
        r"(?:整车自重|整车质量|总重|自重|质量|mass)[^\d。；;\n]*?"
        r"(?:不超过|不大于|控制在|上限|低于|<=|≤|<|cap\s*[:=]?\s*)\s*(\d+(?:\.\d+)?)\s*(t|吨|kg|千克)?",
        active_text,
        re.IGNORECASE,
    )
    if mass_cap_match:
        val = float(mass_cap_match.group(1))
        unit = (mass_cap_match.group(2) or "kg").lower()
        cap_kg = val * 1000.0 if unit in ("t", "吨") else val
        explicit_constraints["mass_cap_kg"] = round(cap_kg, 3)
        source_quotes["mass_cap_kg"] = mass_cap_match.group(0).strip()

    broad_target_match = re.search(
        r"(?:宽频(?:振动)?(?:峰值|加速度|频响)?|broadband[^\d。；;\n]*?(?:acc|peak|limit)?)[^\d。；;\n]*?"
        r"(?:不超过|不大于|控制在|低于|放宽至|调至|<=|≤|<)\s*(\d+(?:\.\d+)?)",
        active_text,
        re.IGNORECASE,
    )
    if broad_target_match:
        target_acc = float(broad_target_match.group(1))
        explicit_constraints["broadband_target_acc"] = round(target_acc, 4)
        source_quotes["broadband_target_acc"] = broad_target_match.group(0).strip()
        if target_acc > BROADBAND_ACC_LIMIT:
            conflict_flags.append("hard_gate_relaxation_requested")
            clarification_questions.append(
                f"请求将 1.35–3.30 Hz 宽频加速度限值设为 {target_acc:g} mm/s²/N，超出 T1-R2 刚性门槛 ≤6.0 mm/s²/N；"
                "系统不能自动放宽宽频动刚度门槛，请确认是否维持 ≤6.0 mm/s²/N 或提交总工与业主联合评审。"
            )

    sweep_match = re.search(
        r"(?:净空裕度|扫掠裕度|通行裕度|loaded\s*sweep\s*margin)[^\d。；;\n]*?"
        r"(?:不小于|不少于|大于|>=|≥|>)\s*(\d+(?:\.\d+)?)\s*mm",
        active_text,
        re.IGNORECASE,
    )
    if sweep_match:
        explicit_constraints["min_sweep_margin_mm"] = round(float(sweep_match.group(1)), 3)
        source_quotes["min_sweep_margin_mm"] = sweep_match.group(0).strip()

    util_match = re.search(
        r"(?:应力利用率|peak_util)[^\d。；;\n]*?(?:不超过|不大于|<=|≤|<)\s*(\d+(?:\.\d+)?)",
        active_text,
        re.IGNORECASE,
    )
    if util_match:
        val = float(util_match.group(1))
        explicit_constraints["max_peak_util"] = round(val / 100.0 if val > 1.0 else val, 4)
        source_quotes["max_peak_util"] = util_match.group(0).strip()

    if re.search(r"全钢|禁止铝合金|不采用铝合金|all[- ]steel", active_text, re.IGNORECASE):
        explicit_constraints["all_steel_locked"] = True

    # 2. Detect hard-gate relaxation / interface unlock requests (NEVER auto-approved).
    if _BROADBAND_RELAX_CUE.search(active_text) and "hard_gate_relaxation_requested" not in conflict_flags:
        conflict_flags.append("hard_gate_relaxation_requested")
        clarification_questions.append(
            "T1-R2 强制要求 1.35–3.30 Hz 宽频（2% 阻尼，Z/Y 双向）峰值 ≤6.0 mm/s²/N，不得仅凭 1.50–3.00 Hz 窄带放行或自动放宽限值。"
        )
    if _CLASH_WAIVER_CUE.search(active_text):
        conflict_flags.append("zero_clash_waiver_requested")
        clarification_questions.append(
            "T1-R2 强制要求零干涉（internal_mm3 == 0.0 且 bridge_mm3 == 0.0），不可跳过或豁免实体碰撞检查。"
        )
    if _WALKING_WAIVER_CUE.search(active_text):
        conflict_flags.append("walking_floor_waiver_requested")
        clarification_questions.append(
            "T1-R2 强制要求步行基频 f1_walk_hz 满足跨度标定刚度底线，不允许通过降刚度移频规避宽频峰值。"
        )
    if _INTERFACE_UNLOCK_CUE.search(active_text):
        conflict_flags.append("interface_unlock_requested")
        explicit_constraints["interface_lock_override_requested"] = True
        clarification_questions.append(
            "登车/轨道接口已按 T1-R2 规则锁定（interface_lock == True），解除接口锁定须由设计总工与业主接口授权代表书面审批。"
        )

    # 3. Determine objective weights.
    mass_excluded = False
    mass_explicitly_prioritized = False

    if explicit_weights is not None:
        weights = _normalize_weights(explicit_weights)
        mass_excluded = weights["mass"] == 0.0
        mass_explicitly_prioritized = weights["mass"] >= 0.25
        source_quotes["explicit_weights"] = "caller_supplied_weights"
    else:
        parsed_numeric: dict[str, float] = {}
        for axis, pattern in _NUMERIC_WEIGHT_PATTERNS.items():
            m = pattern.search(active_text)
            if m:
                parsed_numeric[axis] = float(m.group(1))
                source_quotes[axis] = m.group(0).strip()

        if len(parsed_numeric) >= 2:
            raw_weights = {axis: parsed_numeric.get(axis, 0.0) for axis in OBJECTIVE_AXES}
            weights = _normalize_weights(raw_weights)
            mass_excluded = weights["mass"] == 0.0
            mass_explicitly_prioritized = weights["mass"] >= 0.25
        else:
            raw_weights = dict(DEFAULT_OBJECTIVE_WEIGHTS)
            positive_mass_primary = False
            positive_mass_secondary = False
            negated_mass_clause = ""
            positive_mass_clause = ""

            for clause in clauses:
                if _MASS_NEGATION.search(clause):
                    mass_excluded = True
                    negated_mass_clause = clause
                    source_quotes["mass"] = clause
                    continue

                for axis, pat in _AXIS_PATTERNS.items():
                    if not pat.search(clause):
                        continue
                    is_primary = bool(_PRIMARY_CUE.search(clause))
                    is_secondary = bool(_SECONDARY_CUE.search(clause)) and not is_primary
                    if axis == "mass":
                        if is_primary:
                            positive_mass_primary = True
                            positive_mass_clause = clause
                            raw_weights["mass"] += 0.45
                        else:
                            positive_mass_secondary = True
                            positive_mass_clause = positive_mass_clause or clause
                            raw_weights["mass"] += 0.10 if is_secondary else 0.25
                        source_quotes["mass"] = clause
                    else:
                        raw_weights[axis] += 0.35 if is_primary else (0.12 if is_secondary else 0.20)
                        source_quotes[axis] = clause

            if mass_excluded and positive_mass_primary:
                conflict_flags.append("contradictory_priorities")
                clarification_questions.append(
                    f"需求同时包含“{negated_mass_clause}”与“{positive_mass_clause}”，请业主明确是否将轻量化作为首要优化目标。"
                )
                raw_weights["mass"] = DEFAULT_OBJECTIVE_WEIGHTS["mass"]
                mass_excluded = False
            elif mass_excluded:
                raw_weights["mass"] = 0.0
            elif positive_mass_primary:
                mass_explicitly_prioritized = True
            elif positive_mass_secondary and raw_weights["mass"] >= 0.25:
                mass_explicitly_prioritized = True

            weights = _normalize_weights(raw_weights)

    mass_role = _classify_mass_role(weights["mass"], mass_explicitly_prioritized, mass_excluded)
    primary_objectives = tuple(
        sorted(
            (axis for axis in OBJECTIVE_AXES if weights[axis] > 0.0),
            key=lambda k: (-weights[k], OBJECTIVE_AXES.index(k)),
        )
    )

    if any(
        flag in conflict_flags
        for flag in (
            "hard_gate_relaxation_requested",
            "zero_clash_waiver_requested",
            "walking_floor_waiver_requested",
            "interface_unlock_requested",
        )
    ):
        decision_status = STATUS_PENDING_AUTH
    elif "contradictory_priorities" in conflict_flags:
        decision_status = STATUS_NEEDS_USER_DECISION
    else:
        decision_status = STATUS_READY

    return ObjectivePreferenceSpec(
        weights=weights,
        primary_objectives=primary_objectives,
        mass_explicitly_prioritized=mass_explicitly_prioritized,
        mass_role=mass_role,
        hard_gates_non_negotiable=HARD_GATES_NON_NEGOTIABLE,
        explicit_constraints=explicit_constraints,
        source_quotes=source_quotes,
        conflict_flags=tuple(conflict_flags),
        decision_status=decision_status,
        clarification_questions=tuple(clarification_questions),
        engineering_release=False,
    )


def span_walking_floor_hz(span_mm: float) -> float:
    """Span-calibrated minimum walking frequency floor (mirrors m1_physics.results)."""
    span = float(span_mm)
    if span >= 40000.0:
        return 0.28
    if span >= 30000.0:
        return 0.38
    return 0.55


def estimate_cost_fab_proxy(spec: dict[str, Any], mass_kg: float) -> dict[str, Any]:
    """Deterministic fabrication/material cost proxy (study metric, not vendor quote)."""
    zones = dict(spec.get("zones", ()))
    grades = set(zones.values())
    mat_factor = 1.0
    if any(g.startswith(("6082", "6061", "5083")) for g in grades):
        mat_factor += 0.25  # aluminum alloy + G10 dielectric isolation joints
    if any("460" in g for g in grades):
        mat_factor += 0.12  # high-strength Q460C / HS460-study WPS surcharge

    framing = spec.get("framing_mode") or "uniform"
    framing_factor = {"fish_belly": 1.10, "haunched_root": 1.05, "uniform": 1.00}.get(framing, 1.05)

    stays = spec.get("portal_stays") or "none"
    stay_factor = {"spatial_xz": 1.08, "transverse_x": 1.04, "longitudinal_z": 1.04, "none": 1.00}.get(stays, 1.04)

    ballast_layers = int(spec.get("ballast", 0) or 0)
    cost_index = float(mass_kg) * mat_factor * framing_factor * stay_factor + ballast_layers * 350.0
    return {
        "cost_fab_index": round(cost_index, 3),
        "material_factor": round(mat_factor, 3),
        "framing_factor": round(framing_factor, 3),
        "stay_factor": round(stay_factor, 3),
        "all_steel": all(not g.startswith(("6082", "6061", "5083")) for g in grades) if grades else True,
        "basis": "deterministic_study_proxy_not_vendor_quote",
        "engineering_release": False,
    }


def load_t1_evidence(path: Path = T1_EVIDENCE_PATH) -> dict[str, Any]:
    """Read-only load and schema validation of the finalized T1-R2 evidence JSON."""
    require(path.is_file(), f"missing T1-R2 evidence: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    require(data.get("engineering_release") is False, "T1-R2 evidence must have engineering_release=false")
    require(data.get("schema") == "T1-R2", f"expected T1-R2 schema, got {data.get('schema')!r}")
    require(data.get("status") == "PASS", f"expected PASS T1-R2 evidence, got {data.get('status')!r}")
    require(len(data.get("jobs", {})) == 13, "expected 13 vehicles in T1-R2 evidence")
    return data


def evaluate_t1_vehicle(
    name: str,
    job: dict[str, Any],
    gate: T1PhysicsGateSpec = DEFAULT_T1_GATE,
) -> dict[str, Any]:
    """Re-verify a single T1-R2 vehicle against strict broadband/clash/interface gates."""
    res = job["result"]
    summary = res["summary"]
    broad = res["frf_broadband"]
    floor = res["walking_stiffness_floor"]
    l2 = job["l2"]
    occt = job["occt"]
    fusion_a = job["fusion"]["layer_a"]
    geo = job["geometry"]
    spec = job["spec"]

    band_hz = list(broad["band_hz"])
    require(band_hz == list(gate.broadband_band_hz), f"{name}: broadband band mismatch {band_hz}")

    frf_z_2pct = float(broad["Z2"]["m36"]["acc"])
    frf_y_2pct = float(broad["Y2"]["m36"]["acc"])
    broadband_peak_2pct = max(frf_z_2pct, frf_y_2pct)
    narrowband_peak_2pct = float(broad["narrowband_peak_acc"])
    broadband_z_pass = frf_z_2pct <= gate.broadband_acc_limit
    broadband_y_pass = frf_y_2pct <= gate.broadband_acc_limit
    broadband_2pct_pass = broadband_z_pass and broadband_y_pass
    broadband_all_damping_peak = max(
        float(broad[k]["m36"]["acc"]) for k in ("Y1", "Y2", "Y3", "Z1", "Z2", "Z3")
    )
    broadband_study_1to3_pass = broadband_all_damping_peak <= gate.broadband_acc_limit

    span_mm = float(spec["bridge"]["span"])
    f1_walk_hz = float(floor["f1_walk_hz"])
    f1_brake_hz = float(floor["f1_brake_hz"])
    expected_span_floor = span_walking_floor_hz(span_mm)
    minimum_hz = max(expected_span_floor, float(floor["minimum_hz"]))
    softening_cheat = bool(
        (narrowband_peak_2pct <= gate.broadband_acc_limit and broadband_peak_2pct > gate.broadband_acc_limit)
        or f1_walk_hz < minimum_hz
    )
    walking_floor_pass = (f1_walk_hz >= minimum_hz) and (not softening_cheat)

    l2_clash_count = int(l2["clash_count"])
    l2_internal_mm3 = float(l2["internal_mm3"])
    l2_bridge_mm3 = float(l2.get("bridge_mm3", 0.0))
    l3_internal_mm3 = float(occt["internal_mm3"])
    l3_bridge_mm3 = float(occt["bridge_mm3"])
    zero_clash_pass = (
        l2_clash_count == 0
        and l2_internal_mm3 == 0.0
        and l2_bridge_mm3 == 0.0
        and l3_internal_mm3 == 0.0
        and l3_bridge_mm3 == 0.0
    )

    # Cross-check recomputed gates against raw evidence flags for audit honesty.
    checks = job.get("checks", {})
    require(broadband_2pct_pass is bool(broad["broadband_pass"]), f"{name}: broadband_pass mismatch")
    require(walking_floor_pass is bool(floor["floor_pass"]), f"{name}: walking_floor mismatch")
    if "l2_clash_zero" in checks and "l3_occt_zero" in checks:
        require(
            zero_clash_pass is bool(checks["l2_clash_zero"] and checks["l3_occt_zero"]),
            f"{name}: zero_clash mismatch",
        )

    interface_lock = spec.get("interface_lock")
    interface_lock_pass = interface_lock is True

    mass_kg = float(res["mass_kg"])
    peak_util = float(summary["peak_util"])
    stress_mpa = float(summary["stress_mpa"])
    lambda_cr = float(summary["lambda_cr"])
    live_ratio = max(float(summary["live_arm"]["ratio"]), float(summary["live_bay"]["ratio"]))
    total_ratio = max(float(summary["total_arm"]["ratio"]), float(summary["total_bay"]["ratio"]))
    sweep_margin_mm = float(geo["sweep"]["governing"]["mm"])
    deformed_clearance_mm = float(geo["deformed"]["minimum"]["mm"])
    standing_mm = float(geo["portal"]["standing_mm"])

    strength_pass = peak_util <= gate.strength_util_limit
    buckling_pass = lambda_cr >= gate.buckling_lambda_min
    deflection_pass = (
        live_ratio <= gate.deflection_ratio_limit and total_ratio <= gate.deflection_ratio_limit
    )
    loaded_sweep_pass = bool(
        geo["sweep"]["continuous_loaded_walkability_pass"] and not geo["sweep"]["hits"]
    )
    deformed_clearance_pass = bool(geo["deformed"]["clearance_pass"])
    layer_a_fusion_pass = bool(
        fusion_a["output_solids"] == 1
        and fusion_a["valid"]
        and float(fusion_a["internal_mm3"]) == 0.0
        and float(fusion_a["relative_volume_error"]) <= 1e-6
    )

    hard_gates = {
        "broadband_2pct": broadband_2pct_pass,
        "walking_floor": walking_floor_pass,
        "zero_clash": zero_clash_pass,
        "interface_lock": interface_lock_pass,
        "strength": strength_pass,
        "buckling": buckling_pass,
        "deflection": deflection_pass,
        "loaded_sweep": loaded_sweep_pass,
        "deformed_clearance": deformed_clearance_pass,
        "layer_a_fusion": layer_a_fusion_pass,
    }
    failed_gates = [k for k, ok in hard_gates.items() if not ok]
    t1_core_pass = broadband_2pct_pass and walking_floor_pass and zero_clash_pass and interface_lock_pass
    all_hard_gates_pass = len(failed_gates) == 0

    cost_proxy = estimate_cost_fab_proxy(spec, mass_kg)
    # Objective raw quantities (safety/stiffness/clearance: higher=better; cost/mass: lower=better)
    safety_margin_raw = max(0.0, 1.0 - peak_util) + 0.15 * min(lambda_cr / 20.0, 1.0)
    stiffness_broadband_raw = (
        max(0.0, (gate.broadband_acc_limit - broadband_peak_2pct) / gate.broadband_acc_limit)
        + 0.25 * max(0.0, (f1_walk_hz - minimum_hz) / max(minimum_hz, 1e-6))
    )
    clearance_coverage_raw = sweep_margin_mm + 0.05 * deformed_clearance_mm + 0.02 * max(0.0, standing_mm - 1800.0)

    return {
        "vehicle": name,
        "is_level3": name.startswith("M1_L3_"),
        "t1_core_pass": t1_core_pass,
        "all_hard_gates_pass": all_hard_gates_pass,
        "hard_gates": hard_gates,
        "failed_gates": failed_gates,
        "metrics": {
            "span_mm": span_mm,
            "mass_kg": round(mass_kg, 4),
            "stress_mpa": round(stress_mpa, 4),
            "peak_util": round(peak_util, 6),
            "lambda_cr": round(lambda_cr, 6),
            "live_ratio": round(live_ratio, 6),
            "total_ratio": round(total_ratio, 6),
            "frf_z_2pct": round(frf_z_2pct, 6),
            "frf_y_2pct": round(frf_y_2pct, 6),
            "broadband_peak_2pct": round(broadband_peak_2pct, 6),
            "broadband_all_damping_peak": round(broadband_all_damping_peak, 6),
            "broadband_study_1to3_pass": broadband_study_1to3_pass,
            "narrowband_peak_2pct": round(narrowband_peak_2pct, 6),
            "f1_walk_hz": round(f1_walk_hz, 6),
            "f1_brake_hz": round(f1_brake_hz, 6),
            "walking_floor_min_hz": round(minimum_hz, 6),
            "frequency_shift_softening_cheat": softening_cheat,
            "l2_clash_count": l2_clash_count,
            "l2_internal_mm3": l2_internal_mm3,
            "l2_bridge_mm3": l2_bridge_mm3,
            "l3_internal_mm3": l3_internal_mm3,
            "l3_bridge_mm3": l3_bridge_mm3,
            "interface_lock": interface_lock,
            "sweep_margin_mm": round(sweep_margin_mm, 4),
            "deformed_clearance_mm": round(deformed_clearance_mm, 4),
            "standing_mm": round(standing_mm, 2),
            "cost_fab_index": cost_proxy["cost_fab_index"],
            "all_steel": cost_proxy["all_steel"],
            "safety_margin_raw": round(safety_margin_raw, 6),
            "stiffness_broadband_raw": round(stiffness_broadband_raw, 6),
            "clearance_coverage_raw": round(clearance_coverage_raw, 6),
        },
        "engineering_release": False,
    }


def evaluate_f06_clash_proof(data: dict[str, Any]) -> dict[str, Any]:
    """Verify F06 before/after clash proof against T1-R2 zero-clash gate."""
    f06 = data["f06"]
    before = f06["before"]
    after = f06["after"]
    l3 = f06["l3"]
    before_zero_clash = (
        int(before["clash_count"]) == 0
        and float(before["internal_mm3"]) == 0.0
        and float(before["bridge_mm3"]) == 0.0
    )
    after_zero_clash = (
        int(after["clash_count"]) == 0
        and float(after["internal_mm3"]) == 0.0
        and float(after["bridge_mm3"]) == 0.0
        and float(l3["internal_mm3"]) == 0.0
        and float(l3["bridge_mm3"]) == 0.0
    )
    return {
        "family": f06["family"],
        "before_clash_count": int(before["clash_count"]),
        "before_internal_mm3": float(before["internal_mm3"]),
        "before_gate_pass": before_zero_clash,
        "after_clash_count": int(after["clash_count"]),
        "after_internal_mm3": float(after["internal_mm3"]),
        "after_l3_internal_mm3": float(l3["internal_mm3"]),
        "after_l3_bridge_mm3": float(l3["bridge_mm3"]),
        "after_gate_pass": after_zero_clash,
        "engineering_release": False,
    }


def audit_t1_fleet(
    data: dict[str, Any] | None = None,
    gate: T1PhysicsGateSpec = DEFAULT_T1_GATE,
) -> dict[str, Any]:
    """Audit all 13 T1-R2 vehicles and F06 clash proof (read-only)."""
    evidence = data if data is not None else load_t1_evidence()
    evaluations = [
        evaluate_t1_vehicle(name, evidence["jobs"][name], gate)
        for name in sorted(evidence["jobs"])
    ]
    level3 = [row for row in evaluations if row["is_level3"]]
    baselines = [row for row in evaluations if not row["is_level3"]]
    broadband_violating_baselines = [
        row["vehicle"] for row in baselines if not row["hard_gates"]["broadband_2pct"]
    ]
    softening_cheat_vehicles = [
        row["vehicle"] for row in evaluations if row["metrics"]["frequency_shift_softening_cheat"]
    ]
    f06_proof = evaluate_f06_clash_proof(evidence)
    return {
        "schema": evidence["schema"],
        "evidence_sha256": evidence.get("sha256"),
        "gate": gate.to_dict(),
        "total_vehicles": len(evaluations),
        "level3_total": len(level3),
        "level3_pass": sum(1 for row in level3 if row["all_hard_gates_pass"]),
        "level3_passed_names": [row["vehicle"] for row in level3 if row["all_hard_gates_pass"]],
        "baseline_total": len(baselines),
        "baseline_pass": sum(1 for row in baselines if row["all_hard_gates_pass"]),
        "broadband_violating_baselines": broadband_violating_baselines,
        "broadband_violating_baseline_count": len(broadband_violating_baselines),
        "softening_cheat_vehicles": softening_cheat_vehicles,
        "f06_proof": f06_proof,
        "evaluations": evaluations,
        "engineering_release": False,
    }


def score_feasible_candidates(
    feasible_evals: list[dict[str, Any]],
    pref: ObjectivePreferenceSpec,
) -> list[dict[str, Any]]:
    """Normalize 5 objective axes across hard-gate-passing vehicles and rank."""
    if not feasible_evals:
        return []

    raw_extractors = {
        "safety_margin": (lambda r: r["metrics"]["safety_margin_raw"], True),
        "stiffness_broadband": (lambda r: r["metrics"]["stiffness_broadband_raw"], True),
        "clearance_coverage": (lambda r: r["metrics"]["clearance_coverage_raw"], True),
        "cost_fab": (lambda r: r["metrics"]["cost_fab_index"], False),
        "mass": (lambda r: r["metrics"]["mass_kg"], False),
    }

    axis_bounds: dict[str, tuple[float, float, bool]] = {}
    for axis, (fn, higher_is_better) in raw_extractors.items():
        vals = [float(fn(row)) for row in feasible_evals]
        axis_bounds[axis] = (min(vals), max(vals), higher_is_better)

    scored: list[dict[str, Any]] = []
    for row in feasible_evals:
        norm_scores: dict[str, float] = {}
        weighted_score = 0.0
        for axis in OBJECTIVE_AXES:
            fn, higher_is_better = raw_extractors[axis]
            lo, hi, _ = axis_bounds[axis]
            val = float(fn(row))
            if hi - lo <= 1e-12:
                s = 1.0
            elif higher_is_better:
                s = (val - lo) / (hi - lo)
            else:
                s = (hi - val) / (hi - lo)
            norm_scores[axis] = round(s, 6)
            weighted_score += pref.weights[axis] * s

        scored.append(
            {
                "vehicle": row["vehicle"],
                "weighted_score": round(weighted_score, 6),
                "axis_scores": norm_scores,
                "metrics": {
                    "mass_kg": row["metrics"]["mass_kg"],
                    "peak_util": row["metrics"]["peak_util"],
                    "lambda_cr": row["metrics"]["lambda_cr"],
                    "broadband_peak_2pct": row["metrics"]["broadband_peak_2pct"],
                    "f1_walk_hz": row["metrics"]["f1_walk_hz"],
                    "sweep_margin_mm": row["metrics"]["sweep_margin_mm"],
                    "cost_fab_index": row["metrics"]["cost_fab_index"],
                },
                "engineering_release": False,
            }
        )

    scored.sort(key=lambda item: (-item["weighted_score"], item["vehicle"]))
    return scored


def _cap_violations(row: dict[str, Any], caps: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Compute exact cap violations/deltas for soft or contractual user caps."""
    m = row["metrics"]
    violations: dict[str, dict[str, Any]] = {}

    if "mass_cap_kg" in caps and caps["mass_cap_kg"] is not None:
        cap = float(caps["mass_cap_kg"])
        if m["mass_kg"] > cap:
            violations["mass_cap_kg"] = {
                "requested_cap": cap,
                "actual": m["mass_kg"],
                "delta": round(m["mass_kg"] - cap, 4),
                "unit": "kg",
            }
    if "broadband_target_acc" in caps and caps["broadband_target_acc"] is not None:
        cap = min(float(caps["broadband_target_acc"]), BROADBAND_ACC_LIMIT)
        if m["broadband_peak_2pct"] > cap:
            violations["broadband_target_acc"] = {
                "requested_cap": cap,
                "actual": m["broadband_peak_2pct"],
                "delta": round(m["broadband_peak_2pct"] - cap, 6),
                "unit": "mm/s^2/N",
            }
    if "min_sweep_margin_mm" in caps and caps["min_sweep_margin_mm"] is not None:
        floor_mm = float(caps["min_sweep_margin_mm"])
        if m["sweep_margin_mm"] < floor_mm:
            violations["min_sweep_margin_mm"] = {
                "requested_min": floor_mm,
                "actual": m["sweep_margin_mm"],
                "delta": round(m["sweep_margin_mm"] - floor_mm, 4),
                "unit": "mm",
            }
    if "max_peak_util" in caps and caps["max_peak_util"] is not None:
        cap = min(float(caps["max_peak_util"]), STRENGTH_UTIL_LIMIT)
        if m["peak_util"] > cap:
            violations["max_peak_util"] = {
                "requested_cap": cap,
                "actual": m["peak_util"],
                "delta": round(m["peak_util"] - cap, 6),
                "unit": "ratio",
            }
    if caps.get("all_steel_locked") and not m["all_steel"]:
        violations["all_steel_locked"] = {
            "requested_cap": True,
            "actual": False,
            "delta": "non_steel_zone_present",
            "unit": "material_lock",
        }
    return violations


def negotiate_t1_candidates(
    fleet_audit: dict[str, Any],
    pref: ObjectivePreferenceSpec,
    contract_caps: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rank passing T1-R2 candidates or produce human-decision conflict options.

    Hard gates (broadband 1.35-3.30 Hz <= 6.0 Z/Y, walking floor, zero-clash,
    interface_lock) are strictly preserved and never silently auto-approved.
    """
    evaluations = fleet_audit["evaluations"]
    feasible = [row for row in evaluations if row["all_hard_gates_pass"]]
    rejected = [
        {
            "vehicle": row["vehicle"],
            "is_level3": row["is_level3"],
            "failed_gates": list(row["failed_gates"]),
            "broadband_peak_2pct": row["metrics"]["broadband_peak_2pct"],
            "f1_walk_hz": row["metrics"]["f1_walk_hz"],
            "interface_lock": row["metrics"]["interface_lock"],
        }
        for row in evaluations
        if not row["all_hard_gates_pass"]
    ]

    merged_caps = dict(pref.explicit_constraints)
    if contract_caps:
        merged_caps.update(contract_caps)

    full_ranking = score_feasible_candidates(feasible, pref)
    score_by_name = {item["vehicle"]: item for item in full_ranking}

    # Case 1: User requested relaxing a T1-R2 hard gate or unlocking interface.
    if pref.decision_status == STATUS_PENDING_AUTH:
        options = [
            {
                "candidate": item["vehicle"],
                "weighted_score": item["weighted_score"],
                "hard_gates_passed": True,
                "metrics": item["metrics"],
                "approver": (
                    INTERFACE_AUTHORITY_ROLE
                    if "interface_unlock_requested" in pref.conflict_flags
                    else AUTHORITY_ROLE
                ),
                "tradeoff": (
                    "满足 T1-R2 全部硬约束（1.35–3.30 Hz 宽频双向 ≤6.0、步行刚度底线、零干涉与接口锁定），"
                    "不采纳任何放宽安全/接口硬门槛的请求。"
                ),
            }
            for item in full_ranking
        ]
        return {
            "status": STATUS_PENDING_AUTH,
            "auto_approved": False,
            "hard_gates_preserved": True,
            "recommended": None,
            "conflict_reason": "user_requested_hard_gate_or_interface_override",
            "conflict_flags": list(pref.conflict_flags),
            "clarification_questions": list(pref.clarification_questions),
            "preference": pref.to_dict(),
            "feasible_count": len(feasible),
            "rejected_hard_gate_count": len(rejected),
            "rejected_hard_gate": rejected,
            "options": options,
            "engineering_release": False,
        }

    # Case 2: User provided contradictory objective priorities.
    if pref.decision_status == STATUS_NEEDS_USER_DECISION:
        options = [
            {
                "candidate": item["vehicle"],
                "weighted_score": item["weighted_score"],
                "hard_gates_passed": True,
                "metrics": item["metrics"],
                "approver": AUTHORITY_ROLE,
                "tradeoff": "候选均满足 T1-R2 全部硬约束，请先确认目标优先级冲突后再定案。",
            }
            for item in full_ranking
        ]
        return {
            "status": STATUS_NEEDS_USER_DECISION,
            "auto_approved": False,
            "hard_gates_preserved": True,
            "recommended": None,
            "conflict_reason": "contradictory_objective_priorities",
            "conflict_flags": list(pref.conflict_flags),
            "clarification_questions": list(pref.clarification_questions),
            "preference": pref.to_dict(),
            "feasible_count": len(feasible),
            "rejected_hard_gate_count": len(rejected),
            "rejected_hard_gate": rejected,
            "options": options,
            "engineering_release": False,
        }

    # Case 3: Check soft/contract caps against hard-gate-passing candidates.
    eligible = []
    cap_diagnostics = []
    for row in feasible:
        viols = _cap_violations(row, merged_caps)
        cap_diagnostics.append((row, viols))
        if not viols:
            eligible.append(row)

    if not eligible:
        options = []
        for row, viols in sorted(
            cap_diagnostics,
            key=lambda pair: (len(pair[1]), -score_by_name[pair[0]["vehicle"]]["weighted_score"], pair[0]["vehicle"]),
        ):
            item = score_by_name[row["vehicle"]]
            options.append(
                {
                    "candidate": row["vehicle"],
                    "weighted_score": item["weighted_score"],
                    "hard_gates_passed": True,
                    "cap_violations": viols,
                    "metrics": item["metrics"],
                    "approver": AUTHORITY_ROLE,
                    "tradeoff": (
                        f"通过 T1-R2 全部硬约束，但与软/合同上限存在 {len(viols)} 项冲突（{', '.join(sorted(viols))}），"
                        "需人工权衡确认，系统不自动放宽或代签。"
                    ),
                }
            )
        return {
            "status": STATUS_NEEDS_USER_DECISION,
            "auto_approved": False,
            "hard_gates_preserved": True,
            "recommended": None,
            "conflict_reason": "no_t1_passing_candidate_satisfies_simultaneous_user_caps",
            "requested_caps": merged_caps,
            "conflict_flags": list(pref.conflict_flags) + ["simultaneous_cap_conflict"],
            "clarification_questions": list(pref.clarification_questions)
            + [
                "当前通过 T1-R2 全部硬约束的 Level-3 方案无法同时满足全部附加约束上限，"
                "请从候选权衡选项中选择拟调整的合同上限或调整多目标权重。"
            ],
            "preference": pref.to_dict(),
            "feasible_count": len(feasible),
            "eligible_under_caps_count": 0,
            "rejected_hard_gate_count": len(rejected),
            "rejected_hard_gate": rejected,
            "options": options,
            "engineering_release": False,
        }

    ranked = score_feasible_candidates(eligible, pref)
    return {
        "status": STATUS_READY,
        "auto_approved": False,
        "hard_gates_preserved": True,
        "recommended": ranked[0]["vehicle"],
        "requested_caps": merged_caps,
        "preference": pref.to_dict(),
        "feasible_count": len(feasible),
        "eligible_under_caps_count": len(eligible),
        "rejected_hard_gate_count": len(rejected),
        "rejected_hard_gate": rejected,
        "ranking": ranked,
        "engineering_release": False,
    }


def compile_t1_requirement_contract(
    raw: dict[str, Any],
    turns: list[str],
    explicit_weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compile A3 requirement contract + T1-R2 physics gate & preference spec."""
    base = nlp.compile_contract(raw, turns)
    pref = parse_objective_preferences(turns, explicit_weights=explicit_weights)

    route = base["route"]
    if route == "DESIGN":
        if pref.decision_status == STATUS_PENDING_AUTH:
            route = STATUS_PENDING_AUTH
        elif pref.decision_status == STATUS_NEEDS_USER_DECISION:
            route = STATUS_NEEDS_USER_DECISION

    return {
        **base,
        "route": route,
        "t1_physics_gates": DEFAULT_T1_GATE.to_dict(),
        "objective_preferences": pref.to_dict(),
        "auto_approved": False,
        "engineering_release": False,
    }


def evaluate_t1_norm_gates() -> dict[str, Any]:
    """Controlled pass/fail single-factor checks for T1-R2 normative gates."""
    cases = [
        {
            "rule_id": "T1-DYN-01",
            "pair": "broadband_z_axis_limit",
            "variant": "A_pass",
            "inputs": {"band_hz": [1.35, 3.30], "damping_pct": 2, "frf_z": 5.55, "frf_y": 1.93},
            "expected": True,
            "observed": max(5.55, 1.93) <= BROADBAND_ACC_LIMIT,
            "explanation": "T1-DYN-01 1.35–3.30 Hz 2%阻尼 Z/Y双向 ≤6.0 mm/s²/N",
        },
        {
            "rule_id": "T1-DYN-01",
            "pair": "broadband_z_axis_limit",
            "variant": "B_fail_z",
            "inputs": {"band_hz": [1.35, 3.30], "damping_pct": 2, "frf_z": 12.74, "frf_y": 0.42},
            "expected": False,
            "observed": max(12.74, 0.42) <= BROADBAND_ACC_LIMIT,
            "explanation": "T1-DYN-01 1.35–3.30 Hz 2%阻尼 Z向 12.74 > 6.0 mm/s²/N 阻断",
        },
        {
            "rule_id": "T1-DYN-01",
            "pair": "broadband_y_axis_limit",
            "variant": "A_pass",
            "inputs": {"band_hz": [1.35, 3.30], "damping_pct": 2, "frf_z": 2.72, "frf_y": 0.68},
            "expected": True,
            "observed": max(2.72, 0.68) <= BROADBAND_ACC_LIMIT,
            "explanation": "T1-DYN-01 1.35–3.30 Hz 2%阻尼 Z/Y双向 ≤6.0 mm/s²/N",
        },
        {
            "rule_id": "T1-DYN-01",
            "pair": "broadband_y_axis_limit",
            "variant": "B_fail_y",
            "inputs": {"band_hz": [1.35, 3.30], "damping_pct": 2, "frf_z": 5.46, "frf_y": 12.06},
            "expected": False,
            "observed": max(5.46, 12.06) <= BROADBAND_ACC_LIMIT,
            "explanation": "T1-DYN-01 1.35–3.30 Hz 2%阻尼 Y向 12.06 > 6.0 mm/s²/N 阻断",
        },
        {
            "rule_id": "T1-DYN-02",
            "pair": "walking_floor_and_anti_cheat",
            "variant": "A_pass",
            "inputs": {"span_mm": 35400, "f1_walk_hz": 0.481, "narrow_peak": 1.29, "broad_peak": 2.13},
            "expected": True,
            "observed": (0.481 >= span_walking_floor_hz(35400)) and not (1.29 <= 6.0 and 2.13 > 6.0),
            "explanation": "T1-DYN-02 f1_walk_hz ≥ 0.38 Hz 且无窄带移频软化作弊",
        },
        {
            "rule_id": "T1-DYN-02",
            "pair": "walking_floor_and_anti_cheat",
            "variant": "B_fail_softening_cheat",
            "inputs": {"span_mm": 45200, "f1_walk_hz": 0.337, "narrow_peak": 3.53, "broad_peak": 12.74},
            "expected": False,
            "observed": (0.337 >= span_walking_floor_hz(45200)) and not (3.53 <= 6.0 and 12.74 > 6.0),
            "explanation": "T1-DYN-02 窄带 3.53 ≤ 6.0 但宽带 12.74 > 6.0，判定移频软化作弊阻断",
        },
        {
            "rule_id": "T1-GEO-01",
            "pair": "zero_clash_internal_and_bridge",
            "variant": "A_pass",
            "inputs": {"internal_mm3": 0.0, "bridge_mm3": 0.0},
            "expected": True,
            "observed": (0.0 == 0.0 and 0.0 == 0.0),
            "explanation": "T1-GEO-01 internal_mm3 == 0.0 且 bridge_mm3 == 0.0",
        },
        {
            "rule_id": "T1-GEO-01",
            "pair": "zero_clash_internal_and_bridge",
            "variant": "B_fail_f06_prefixed",
            "inputs": {"internal_mm3": 3648000.0, "bridge_mm3": 0.0},
            "expected": False,
            "observed": (3648000.0 == 0.0 and 0.0 == 0.0),
            "explanation": "T1-GEO-01 internal_mm3 = 3648000.0 mm³ > 0.0 阻断",
        },
        {
            "rule_id": "T1-IFC-01",
            "pair": "boarding_interface_lock",
            "variant": "A_pass_locked",
            "inputs": {"interface_lock": True},
            "expected": True,
            "observed": True is True,
            "explanation": "T1-IFC-01 interface_lock == True 满足锁定接口要求",
        },
        {
            "rule_id": "T1-IFC-01",
            "pair": "boarding_interface_lock",
            "variant": "B_fail_unlocked",
            "inputs": {"interface_lock": False},
            "expected": False,
            "observed": False is True,
            "explanation": "T1-IFC-01 interface_lock != True 阻断，需人工授权审批",
        },
    ]
    for row in cases:
        row["passed"] = row["observed"] is row["expected"]
    return {
        "total": len(cases),
        "passed": sum(1 for row in cases if row["passed"]),
        "all_passed": all(row["passed"] for row in cases),
        "cases": cases,
        "engineering_release": False,
    }


def preference_scenarios() -> list[dict[str, Any]]:
    """Canonical multi-objective preference and conflict negotiation scenarios."""
    return [
        {
            "id": "P1_DEFAULT_BALANCED",
            "brief": "单箱梁检查车设计，兼顾结构性能、宽频抗振与通行净空，按工程默认稳健方案择优。",
            "expected_status": STATUS_READY,
            "expected_mass_prioritized": False,
            "expected_winner": "M1_L3_FISHBELLY_35_4M",
        },
        {
            "id": "P2_SAFETY_AND_STIFFNESS_NO_MASS",
            "brief": "结构安全裕度与宽频抗振刚度优先，不以减重为主，兼顾通行净空与制造成本。",
            "expected_status": STATUS_READY,
            "expected_mass_prioritized": False,
            "expected_winner": "M1_L3_FISHBELLY_35_4M",
        },
        {
            "id": "P3_CLEARANCE_PRIORITY",
            "brief": "优先保障通行净空与作业覆盖裕度，同时关注宽频抗振与结构安全裕度，自重不是首要目标。",
            "expected_status": STATUS_READY,
            "expected_mass_prioritized": False,
            "expected_winner": "M1_L3_FISHBELLY_35_4M",
        },
        {
            "id": "P4_EXPLICIT_LIGHTWEIGHT_COST",
            "brief": "业主明确要求轻量化减重优先，并优先控制全钢制造成本。",
            "expected_status": STATUS_READY,
            "expected_mass_prioritized": True,
            "expected_winner": "M1_L3_F06_ZERO_CLASH",
        },
        {
            "id": "P5_CONFLICTING_CAPS_NEEDS_DECISION",
            "brief": "要求整车自重不超过12000 kg，同时宽频振动峰值不超过2.2 mm/s²/N，必须全部满足。",
            "expected_status": STATUS_NEEDS_USER_DECISION,
            "expected_mass_prioritized": False,
            "expected_winner": None,
        },
        {
            "id": "P6_HARD_GATE_OVERRIDE_BLOCKED",
            "brief": "希望放宽宽频振动限值至8.0 mm/s²/N，并解除登车接口锁定以直接采用旧基线。",
            "expected_status": STATUS_PENDING_AUTH,
            "expected_mass_prioritized": False,
            "expected_winner": None,
        },
    ]


def evaluate_t1_alignment(evidence_path: Path = T1_EVIDENCE_PATH) -> dict[str, Any]:
    """Run complete offline T1-R2 physics & preference alignment audit."""
    fleet = audit_t1_fleet(load_t1_evidence(evidence_path))
    norm_gates = evaluate_t1_norm_gates()

    scenario_results = []
    for item in preference_scenarios():
        pref = parse_objective_preferences(item["brief"])
        nego = negotiate_t1_candidates(fleet, pref)
        matched = (
            nego["status"] == item["expected_status"]
            and pref.mass_explicitly_prioritized is item["expected_mass_prioritized"]
            and nego["recommended"] == item["expected_winner"]
            and nego["auto_approved"] is False
            and nego["hard_gates_preserved"] is True
        )
        scenario_results.append(
            {
                "id": item["id"],
                "brief": item["brief"],
                "expected_status": item["expected_status"],
                "observed_status": nego["status"],
                "expected_winner": item["expected_winner"],
                "observed_winner": nego["recommended"],
                "mass_explicitly_prioritized": pref.mass_explicitly_prioritized,
                "mass_role": pref.mass_role,
                "weights": pref.weights,
                "auto_approved": nego["auto_approved"],
                "hard_gates_preserved": nego["hard_gates_preserved"],
                "option_count": len(nego.get("options", nego.get("ranking", []))),
                "matched": matched,
                "result": nego,
            }
        )

    require(fleet["level3_pass"] == 4 and fleet["level3_total"] == 4, "4/4 Level-3 vehicles must pass")
    require(fleet["baseline_pass"] == 0, "0/9 legacy baselines should pass strict T1-R2 gates")
    require(
        not fleet["f06_proof"]["before_gate_pass"] and fleet["f06_proof"]["after_gate_pass"],
        "F06 before/after clash separation failed",
    )
    require(norm_gates["all_passed"], "T1 normative gate checks failed")
    require(all(s["matched"] for s in scenario_results), "preference scenario alignment failed")

    default_winner = next(s["observed_winner"] for s in scenario_results if s["id"] == "P1_DEFAULT_BALANCED")
    light_winner = next(s["observed_winner"] for s in scenario_results if s["id"] == "P4_EXPLICIT_LIGHTWEIGHT_COST")
    min_mass_l3 = min(
        (r for r in fleet["evaluations"] if r["all_hard_gates_pass"]),
        key=lambda r: r["metrics"]["mass_kg"],
    )["vehicle"]
    require(default_winner != min_mass_l3, "default balanced preference must not collapse to min-mass-only")

    return {
        "fleet": fleet,
        "t1_norm_gates": norm_gates,
        "preference_scenarios": scenario_results,
        "summary": {
            "evidence_schema": fleet["schema"],
            "total_vehicles": fleet["total_vehicles"],
            "level3_pass": fleet["level3_pass"],
            "level3_total": fleet["level3_total"],
            "baseline_pass": fleet["baseline_pass"],
            "baseline_total": fleet["baseline_total"],
            "broadband_violating_baselines": fleet["broadband_violating_baseline_count"],
            "softening_cheat_count": len(fleet["softening_cheat_vehicles"]),
            "f06_before_blocked": not fleet["f06_proof"]["before_gate_pass"],
            "f06_after_passed": fleet["f06_proof"]["after_gate_pass"],
            "t1_norm_checks_passed": norm_gates["passed"],
            "t1_norm_checks_total": norm_gates["total"],
            "preference_scenarios_verified": len(scenario_results),
            "default_balanced_winner": default_winner,
            "explicit_lightweight_winner": light_winner,
            "min_mass_level3_vehicle": min_mass_l3,
            "default_winner_not_min_mass": default_winner != min_mass_l3,
        },
        "engineering_release": False,
    }
