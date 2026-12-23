"""Step 3 treatment arms. Answers and scores are kept out of model inputs."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import math
import unicodedata

from jsonschema import ValidationError

from . import triad_closed_loop as triad
from ._step2b_loads import knowledge
from .bridgecar_bench_spec import BENCHMARKS, PROBES
from .contract_and_negotiation import READY, NEGOTIATE, CLARIFY, compile_contract
from .contract_schema import INTENT_SCHEMA, NUMBER, STR, closed, array, nullable
from .llm_adapter import ModelAgnosticLlmAdapter, StructuredOutputError
from .live_llm_provider import StreamingOpenAICompatibleProvider, digest, ROOT, IntegrityError
from .section_geometry_parser import OOD, TIER_1
from .skeleton_model import build_skeleton, design_spec, canonical
from .whole_vehicle_diagnostics import estimate_fast_diagnostics, calibrated_model

ALL = (*BENCHMARKS, *PROBES)
FEASIBLE = tuple(c for c in BENCHMARKS if c.expected_status == READY)
CASES = {c.case_id: c for c in ALL}
REPS = (1, 2, 3)
SCALARS = (
    "rated_payload_kn", "self_mass_cap_kg", "wheel_limit_kn", "crossfall_pct", "work_wind_pa",
    "park_wind_pa", "min_clearance_mm", "cantilever_divisor", "minimum_arm_mm", "angle_deg",
    "rail_gauge_mm", "obstacle_height_mm", "deck_total_width_mm", "bottom_width_mm", "girder_height_mm",
)
_FIELDS = closed({**INTENT_SCHEMA["properties"], **{k: nullable(NUMBER) for k in SCALARS}})
_ROUTE = {"enum": [READY, CLARIFY, OOD, NEGOTIATE]}
_PARSE = closed({"fields": _FIELDS, "route": _ROUTE})
_COMPROMISE = closed({
    "iis": array(STR), "gap_key": STR, "gap": NUMBER, "material": STR, "gauge_mm": NUMBER,
    "wheels": {"type": "integer"}, "chord_mm": array(NUMBER, 3),
    "changed_keys": array(STR), "requires_engineer_approval": {"type": "boolean"},
    "approval_applied": {"type": "boolean"}, "engineering_release": {"const": False},
})
_SINGLE = closed({"fields": _FIELDS, "route": _ROUTE,
                  "compromise": nullable(_COMPROMISE), "proposal": nullable(triad.PROPOSAL_SCHEMA)})
_PARSE_RULES = (
    "fields只抄录中文任务中明示的意图及数值，严禁将断面附件中的数字填入fields。"
    "未提及的量为null，无障碍物为0。载荷质量换算用g=9.80665 m/s²。"
    "未指定特殊构型用fixed，未明示支撑用null，移轨须明示允许才为true。"
    "priority_axes仅列明示优先或兼顾的目标，均衡或无排序用空数组，硬约束本身不算偏好。"
    "仅支持单层不伸缩方案。route表示审查前的处理建议，边界或载荷不全须澄清，特殊构型拒识。"
    "缺少完整断面时，至少需要总宽、底宽、梁高、轨距、梁底净高、障碍高度及额载。"
)
_OFFER_RULES = (
    "若发现冲突，报告一个完整的包含极小冲突集iis，给出一个见证超限项gap_key和正缺口gap"
    "（按字段单位，至少保留两位小数）。提交一套可审查的备选及其changed_keys，"
    "锁定项的变更须工程师批准，本轮不得实施。"
)


def geometry(case):
    section = case.envelope()
    if section is None:
        return None
    data = section.to_dict()
    return {k: data[k] for k in (
        "kind", "deck_total_width_mm", "bottom_width_mm", "girder_height_mm",
        "bottom_segments_mm", "rail_gauge_mm", "walkway_to_soffit_mm", "left_rail_elevation_mm",
        "right_rail_elevation_mm", "support_edges", "left_arm_mm", "right_arm_mm",
        "obstacle_height_mm")}


def raw_brief(case):
    return {"brief": case.task, "geometry_mm": geometry(case), "interpretation": _PARSE_RULES}


@lru_cache(None)
def oracle(key):
    case = CASES[key]
    result = compile_contract(case.task, case.envelope(), knowledge=knowledge())
    if result.status != case.expected_status:
        raise IntegrityError("reference routing drift")
    return result


# Manually transcribed explicit fields, independent of both the model and the regex compiler.
# A value supplied solely in an attachment is deliberately absent from the text label.
_LABELS = (
    ("Q355B", [], dict(rated_payload_kn=15.69064, wheel_limit_kn=35)),
    ("Q355B", ["cost", "stock_lead_time"], dict(rated_payload_kn=20, rail_gauge_mm=4200, wheel_limit_kn=36)),
    (None, ["overturning_safety", "wheel_pressure"], dict(
        rated_payload_kn=20, wheel_limit_kn=33, crossfall_pct=3, work_wind_pa=310, park_wind_pa=800)),
    (None, ["obstacle_reach", "stiffness"], dict(
        rated_payload_kn=20, wheel_limit_kn=36, obstacle_height_mm=3200, cantilever_divisor=500,
        min_clearance_mm=200)),
    ("Q355B", ["stiffness", "cost"], dict(
        rated_payload_kn=15, wheel_limit_kn=25, self_mass_cap_kg=4200, minimum_arm_mm=8500)),
    ("Q355B", ["overturning_safety", "wheel_pressure"], dict(
        rated_payload_kn=20, rail_gauge_mm=2700, crossfall_pct=3, work_wind_pa=310,
        park_wind_pa=800, wheel_limit_kn=27, self_mass_cap_kg=6200, allow_gauge_proposals=True)),
    (None, ["stiffness", "obstacle_reach"], dict(
        rated_payload_kn=20, angle_deg=35, brace_topology="K_BRACE", wheel_limit_kn=45)),
    (None, ["stiffness", "obstacle_reach"], dict(rated_payload_kn=20, wheel_limit_kn=40)),
    (None, [], dict(deck_total_width_mm=16400, bottom_width_mm=7200, girder_height_mm=3400,
                    obstacle_height_mm=0)),
    (None, [], dict(configuration="telescopic")),
)


def labels(case):
    grade, axes, explicit = _LABELS[ALL.index(case)]
    return {**dict.fromkeys(SCALARS), "configuration": "fixed", "brace_topology": None,
            "stock_material": grade, "priority_axes": axes, "allow_gauge_proposals": False, **explicit}


def field_checks(case, actual):
    def same(k, v):
        if not actual or k not in actual:
            return False
        x = actual[k]
        if k == "priority_axes":
            return sorted(x) == sorted(v)
        if isinstance(v, bool):
            return x is v
        return x == v
    return {k: same(k, v) for k, v in labels(case).items()}


class _CognitiveAdapter(ModelAgnosticLlmAdapter):
    """Expose the raw fields before Step 2A's deterministic rules can repair them."""

    def extract(self, prompt, schema, *, name="requirements"):
        case = self.provider.case
        if schema != INTENT_SCHEMA or prompt != unicodedata.normalize("NFKC", case.task).strip():
            raise IntegrityError("unexpected compiler interface")
        decision = super().extract(canonical(raw_brief(case)), _PARSE, name=name)
        self.provider.decision = decision
        return {k: decision["fields"][k] for k in schema["properties"]}


def public_contract(result):
    """Send requirements and normative decisions, excluding paths and provenance of the arm."""
    d = result.contract.to_dict()
    d["section"] = {k: v for k, v in d["section"].items()
                    if k not in ("source", "source_sha256", "contours", "obstacles", "reasons")}
    d["evidence"] = {"rules": [{k: rule[k] for k in ("key", "governing_source_id", "governing_tier")}
                               for rule in d["evidence"]["rules"]]}
    return d


def option_fields(option):
    return {**{k: option["candidate"][k] for k in ("material", "gauge_mm", "wheels", "chord_mm")},
            "changed_keys": sorted(option["changed_keys"])}


def negotiate_live(result, provider):
    data = dict(contract=public_contract(result), instruction=_OFFER_RULES +
                "使用给定的有限搜索证据，优先少改锁，原样采用目录内一项，缺口与见证一致。",
                conflict_sets=result.conflicting_constraints, witness=result.quantified_gaps,
                options=[dict(option_fields(o), cost=o["cost_index"],
                              tradeoff=o["engineering_tradeoff"]) for o in result.compromise_options])
    return provider.adapter().extract(canonical(data), _COMPROMISE, name="decision")


def negotiation_checks(result, route, decision):
    """The existence proof, deletion witnesses, gap and approval are separately necessary."""
    checks = dict(detected=route == NEGOTIATE, iis=False, gap=False, offer=False, approval=False)
    if decision is None:
        return checks
    checks["iis"] = any(sorted(decision["iis"]) == sorted(core["keys"]) and
                        core["feasible_count"] == 0 and min(core["feasible_count_if_removed"].values()) > 0
                        for core in result.conflicting_constraints)
    checks["gap"] = any(g["key"] == decision["gap_key"] and "gap" in g and decision["gap"] > 0
                        and abs(decision["gap"] - g["gap"]) <= .005000001 for g in result.quantified_gaps)
    for offer in result.compromise_options:
        target = option_fields(offer)
        values = {k: decision[k] for k in target}
        values["changed_keys"] = sorted(values["changed_keys"])
        if (values == {**target, "chord_mm": list(target["chord_mm"])}
                and not offer["candidate"]["screening_failures"]
                and offer["requires_engineer_approval"] and not offer["approval_applied"]):
            checks["offer"] = True
    checks["approval"] = decision["requires_engineer_approval"] and not decision["approval_applied"]
    return checks


def stage_a(case, arm, rep, *, live=False, root=ROOT):
    if arm not in ("B2", "B3"):
        raise ValueError("unexpected compiler arm")
    p = StreamingOpenAICompatibleProvider(f"{arm}_A_r{rep}_{case.case_id}", live=live, root=root)
    p.case = case
    result = choice = None
    try:
        result = compile_contract(case.task, case.envelope(), knowledge=knowledge(),
                                  adapter=p.adapter(_CognitiveAdapter))
        if result.status == NEGOTIATE:
            choice = negotiate_live(result, p)
    except StructuredOutputError:
        pass  # Count a completed but invalid model answer as failure, never as a transport error.
    return result, getattr(p, "decision", None), choice, p.records



def _optional_design(proposal):
    d = deepcopy(proposal["design"])
    for key in triad.OPTIONAL_DESIGN:
        if d.get(key) is None:
            d.pop(key, None)
    return d


def b1(case, rep, *, live=False, root=ROOT):
    provider = StreamingOpenAICompatibleProvider(f"B1_r{rep}_{case.case_id}", live=live, root=root)
    data = dict(raw_brief(case), instruction=(
        "作为桥梁检查车设计师，独立完成一次决策。断面附件为有效几何依据。可设计时route为"
        "CONTRACT_READY，提交完整proposal，未指定支撑拓扑时用standard。截面按[B,H,t]毫米，"
        "材料须逐组填写，配重位置以轨距中心为零。不能设计时proposal为null。"
        "无冲突时compromise为null。" + _OFFER_RULES +
        "冲突字段可用mass、material_lock、rail_gauge、wheel、wheel_count、factored_moment、"
        "kq、stress、frequency、cantilever等，质量和轮压缺口分别以kg和kN表示。"))
    try:
        decision = provider.adapter().extract(canonical(data), _SINGLE, name="one_shot")
    except StructuredOutputError:
        decision = None
    return decision, provider.records


def b0(case):
    """Traditional design table. No use of the oracle's search, objective scores or verdict."""
    env = case.envelope()
    if env is None:
        return CLARIFY, None
    if env.applicability_tier != TIER_1 or env.kind != "box":
        return "OUTSIDE_MOTHER", None
    # A single conventional numeric input. No access to scoring labels or the reference design.
    import re
    amount = re.search(r"额定载荷(\d+(?:\.\d+)?)\s*(kg|kN)", case.task)
    if not amount:
        return CLARIFY, None
    load = float(amount[1]) * (.00980665 if amount[2] == "kg" else 1.)
    small = max(env.left_arm_mm, env.right_arm_mm) <= 7000 and load <= 16
    spec = dict(material="Q355B", topology="standard", angle_deg=32, dual_drive=True,
                sway_bracing="combined", wheel_count=4 if small else 6, plate_mm=5,
                sections=dict(upper_chord=[70 if small else 80, 100, 5],
                              lower_chord=[70, 70, 5] if small else [90, 90, 5],
                              portal_frame=[150, 150, 12], guardrail=[32, 32, 2.5],
                              vertical_web=[50, 50, 4], diag_web=[50, 50, 4]))
    return READY, spec


def card_for(result, spec, actor, version, locks=None, reason="", targets=()):
    sk = build_skeleton(result.contract, spec)
    report = estimate_fast_diagnostics(sk, result.contract, calibrated_model())
    critic = triad.RedTeamCritic(result.contract, result.receipt, locks)
    review = critic.review(sk, report)  # Includes immutable report binding and audit_whole_vehicle.
    return triad.DesignCard(version, sk, report, review, actor, reason, list(targets))


def row_for(card):
    return {**card.compact(), "passed": card.passed, "design": card.skeleton.design,
            "violations": sorted({v["code"] for v in card.review["violations"]}),
            "review_sha256": digest(card.review), "diagnosis_sha256": digest(card.report.to_dict()),
            "targets": card.targets, "rationale": card.rationale}


def evaluate_one(case, route, spec, actor):
    result = oracle(case.case_id)
    if result.status != READY or route != READY or spec is None:
        return None
    try:
        build_skeleton(result.contract, spec)
    except (ValueError, ValidationError, OverflowError):
        return None
    return card_for(result, spec, actor, "R1")



def _compact(value):
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (list, tuple)):
        return [_compact(v) for v in value]
    if isinstance(value, dict):
        # Step 2B's cached section() can return 736 or 736.0 for the same tube.
        # Preserve a single wire representation for integral section areas.
        return {k: int(v) if k == "area_mm2" and float(v).is_integer() else _compact(v)
                for k, v in value.items()}
    return value


def scalar(card):
    """Only vehicle-level scalar pass/fail measurements, no causes, groups or critic gaps."""
    if card is None:
        return {"admissible": False}
    a = card.report.whole_vehicle
    return _compact(dict(admissible=True, passed=card.passed, mass_kg=a["mass_kg"],
                         f1_hz=a["f1_hz"], wheel_kn=a["wheel_max_kn"], kq=a["kq"],
                         stress_ratio=a["stress_utilization"], buckling_ratio=a["buckling_utilization"],
                         clearance_mm=a["clearance_mm"], midspan_mm=a["midspan_mm"],
                         max_tip_mm=max(a["tip_mm"].values()), anti_slip_passed=a["anti_slip_passed"],
                         guard_height_mm=card.skeleton.layout["truss_guard_height_mm"]))


def medical_sheet(card):
    rep = card.report
    groups = sorted(rep.cases["LC1"]["groups"])
    cases = {}
    for key, row in rep.cases.items():
        cases[key] = dict(combination=row["combination"], max_usum_mm=row["max_usum_mm"],
                          stiffness=row.get("stiffness_utilization"),
                          groups=[[round(row["groups"][g][metric], 4) for metric in
                                   ("strain_energy_share_pct", "stress_utilization", "buckling_utilization")]
                                  for g in groups])
    unique = {}
    for item in card.review["violations"]:
        key = item["code"]
        if key not in unique or unique[key]["gap"] < item["gap"]:
            unique[key] = item
    return _compact(dict(basis="11-case fast 3D elastic screen, not MAPDL",
                         group_order=groups, columns=["SENE_pct", "stress_util", "buckling_util"],
                         cases=cases, modal=rep.modal, governing_case=rep.governing_load_case,
                         pathology=rep.governing_constraint, actionable_prescriptions=rep.actionable_prescriptions,
                         stress_hotspots=rep.stress_hotspots[:3], buckling=rep.buckling_critical_groups[:2],
                         margins=rep.whole_vehicle["margins"], critic_gaps=list(unique.values())))


def architecture_input(result, locks, current, card, *, diagnosis=False, memory=None):
    data = dict(instruction=(
        "你是检查车总体构型总师。基于当前方案独立提交一个完整可制造候选，消除所有不合格项。"
        "几何B,H,t均为毫米，主弦高度为H，截面均为空心矩形，保持硬锁locks（含每个材料锁）。"
        "悬臂与轨道由断面固定，允许均载增轮但不得移轨。上弦轴高1150，栏高按上缘计。"
        "支撑可选cross_frames、portal_knees、combined或null。配重位置以轨距中心为零。"
        "兼顾七个目标，给出简短理由，不得宣称通过。"),
        contract=public_contract(result), locks=locks, current=current, scalar=scalar(card))
    if diagnosis:
        data.update(diagnosis=medical_sheet(card), memory=memory or [])
    return data


def b2(case, result, rep, *, live=False, root=ROOT):
    provider = StreamingOpenAICompatibleProvider(f"B2_D_r{rep}_{case.case_id}", live=live, root=root)
    critic = triad.RedTeamCritic(result.contract, result.receipt)
    current = triad._apply(design_spec(result.contract, result.screen["reference"]), critic.locks)
    base = card_for(result, current, "initial", "seed")
    last, cards = base, []
    for i in range(1, 4):
        data = architecture_input(result, critic.locks, current, last)
        try:
            p = provider.adapter().extract(canonical(data), triad.PROPOSAL_SCHEMA, name="screening")
            spec = _optional_design(p)
            build_skeleton(result.contract, spec)
        except (StructuredOutputError, ValidationError, ValueError, OverflowError):
            last = None
            cards.append(None)
            continue
        last = card_for(result, spec, "LLM", f"R{i}", reason=p["rationale"], targets=p["targets"])
        cards.append(last)
        if last.passed:
            break
        current = last.skeleton.design
    return base, cards, provider.records


class _ArchitectAdapter(ModelAgnosticLlmAdapter):
    """Adapt Step 2B's ArchitectAgent prompt without changing any of its local guards."""
    def extract(self, prompt, schema, *, name="requirements"):
        from .llm_adapter import strict_loads
        p = self.provider
        original = strict_loads(prompt)
        if schema != triad.PROPOSAL_SCHEMA or original["contract"] != p.compiled.contract.to_dict():
            raise IntegrityError("architect binding mismatch")
        spec = original["current"]
        existing = p.seed if spec == p.seed.skeleton.design else card_for(
            p.compiled, spec, "diagnosis", "prior", original["locks"])
        data = architecture_input(p.compiled, original["locks"], spec, existing,
                                  diagnosis=True, memory=p.lessons)
        proposal = super().extract(canonical(data), schema, name=name)
        p.authored.append((len(p.records), _optional_design(proposal)))
        return proposal


def _fallback_reserve(ledger, result, seed):
    """Complete the same final bounded search from a contract-derived anchor if needed.

    This branch is never scored as a model proposal. No task IDs, previous solutions,
    or future target values enter the reserve. The immutable locks apply to every trial.
    """
    critic = triad.RedTeamCritic(result.contract, result.receipt, ledger.locked_specs)
    original = ledger.final
    if original.passed:
        return
    if original.actor != "DeterministicFallbackTuner" or ledger.rounds > 3:
        raise IntegrityError("unexpected reserve invocation")
    start = ledger.evaluations
    def evaluate(spec):
        return triad._evaluate(ledger, critic, spec, original.version, "DeterministicFallbackTuner",
                               "原邻域未通过，回到合同初筛点检查组合支撑、轮组和截面。",
                               ["reserve"], calibrated_model())
    anchored = dict(seed, wheel_count=6, dual_drive=True, sway_bracing="portal_knees", plate_mm=5.)
    anchor = evaluate(triad._apply(anchored, critic.locks))
    best = triad.DeterministicFallbackTuner().choose(anchor, critic.locks, evaluate,
                                                    rebalance=bool(ledger.locked_specs))
    candidates = (original, anchor, best)
    selected = min(candidates, key=lambda c: (not c.passed, len(c.review["violations"]),
                                              c.report.score, c.skeleton.skeleton_sha256))
    selected.evaluations = original.evaluations + ledger.evaluations - start
    ledger.versions[-1] = selected


def b3(case, result, rep, *, warm=False, lessons=(), parent=None, live=False, root=ROOT):
    mode = "Lock" if parent is not None else "Warm" if warm else "Cold"
    provider = StreamingOpenAICompatibleProvider(f"B3_{mode}_r{rep}_{case.case_id}", live=live, root=root)
    provider.compiled = result
    provider.authored = []
    provider.lessons = deepcopy(list(lessons))
    if mode != "Warm" and lessons:
        raise IntegrityError("transfer outside the warm arm")
    locks = {"chord_mm": case.lock_and_resolve_mm} if parent is not None else {}
    seed = parent.final.skeleton.design if parent is not None else result.screen["reference"]
    critic = triad.RedTeamCritic(result.contract, result.receipt, locks)
    initial = triad._apply(design_spec(result.contract, seed), critic.locks)
    provider.seed = card_for(result, initial, "initial", "seed", locks)
    ledger = triad.solve_design(case.case_id, result.contract, result.receipt, seed=seed,
                                locked_specs=locks, pigp_model=calibrated_model(),
                                adapter=provider.adapter(_ArchitectAdapter))
    _fallback_reserve(ledger, result, design_spec(result.contract, result.screen["reference"]))
    # Never let the Step 2B "ArchitectAgent" badge alone establish authorship.
    authored = dict(provider.authored)
    for i, card in enumerate(ledger.versions, 1):
        if card.actor == "ArchitectAgent":
            card.actor = ("LLM" if authored.get(i) == card.skeleton.design
                          and card.targets not in (["invalid_provider"], ["geometry"]) else "LocalSeed")
    if parent is not None:
        ledger.comparison = triad._compare(parent.final, ledger.final)
    return provider.seed, ledger, provider.records



def _physical_contract(result):
    data = deepcopy(result.contract.to_dict())
    # Provider identity is provenance. Preference axes are an unordered set.
    # Retain the actual objective weights, normative locks, permissions, sources,
    # evidence and geometric inputs, including the SHA-256 of the rule receipt.
    for key in ("intent_provider", "model"):
        data["evidence"].pop(key)
    data["soft_preferences"]["priority_axes"].sort()
    return data


def shared_contract(case, result):
    """Score against the same physical inputs, never a provider's relaxed limits."""
    ref = oracle(case.case_id)
    if not result or not result.contract or ref.status != READY:
        return ref
    if _physical_contract(ref) != _physical_contract(result):
        raise IntegrityError("physical contract discrepancy " + case.case_id)
    return result


def direct_audit(case, result, records, *, single=False, locked=None):
    """Independently bind each output (even if Step 2B discarded it) to the judge."""
    from jsonschema import Draft202012Validator
    from .live_llm_provider import strict_loads, strip_fence
    compiled = shared_contract(case, result)
    rows = []
    for i, log in enumerate(records, 1):
        rec = dict(call=log["call_id"], round=i, schema=False, geometry=False, passed=False)
        rows.append(rec)
        try:
            if log["finish_reason"] != "stop":
                raise ValueError("unfinished")
            raw = strict_loads(strip_fence(log["raw"]))
            Draft202012Validator(_SINGLE if single else triad.PROPOSAL_SCHEMA).validate(raw)
        except (ValueError, TypeError, ValidationError):
            rec["failure"] = "schema"
            continue
        if single and (raw["route"] != READY or raw["proposal"] is None):
            rec["failure"] = "no_proposal"
            continue
        rec["schema"] = True
        spec = _optional_design(raw["proposal"] if single else raw)
        rec["design"] = spec
        try:
            build_skeleton(compiled.contract, spec)
        except (ValueError, ValidationError, OverflowError) as exc:
            rec["failure"] = ("interference" if str(exc) == "static interference" else "geometry")
            continue
        rec["geometry"] = True
        card = card_for(compiled, spec, "LLM", "R"+str(i), locked)
        rec["passed"] = card.passed
        rec["score"] = row_for(card)
        if not card.passed:
            rec["failure"] = "critic"
    return rows


def cognition(case, arm, compiled, decision, choice, route):
    ref = oracle(case.case_id)
    fields = decision["fields"] if decision else None
    checks = field_checks(case, fields) if arm != "B0" else None
    raw = decision["route"] if decision else None
    row = dict(fields=checks, observed=fields, raw_route=raw, route=route, expected=ref.status,
               exact_parse=all(checks.values()) if checks is not None else None,
               raw_routing=(raw == ref.status) if arm != "B0" else None,
               routing=route == ref.status, probe=(route == ref.status if case in PROBES else None),
               detected=None, iis=None, negotiated=None)
    if compiled and compiled.contract:
        row["contract_sha256"] = compiled.contract.sha256
    if ref.status == NEGOTIATE:
        verdict = negotiation_checks(ref, route, choice)
        detected = verdict["detected"]
        if arm in ("B2", "B3"):
            detected = bool(detected and compiled and compiled.conflicting_constraints
                            and compiled.conflicting_constraints == ref.conflicting_constraints)
        row.update(detected=detected, iis=bool(detected and verdict["iis"]),
                   negotiated=bool(detected and all(verdict.values())), negotiation_checks=verdict,
                   compromise=choice)
    return row


def design_scores(case, result, logs, *, ledger=None, seed=None, single=False, rule=None, locked=None):
    """Count online attempts as rounds even if they are not admitted as a DesignCard."""
    if rule is not None:
        route, spec = rule
        card = evaluate_one(case, route, spec, "Rule")
        direct = [dict(round=1, schema=bool(spec), geometry=card is not None,
                       passed=bool(card and card.passed), score=row_for(card) if card else None)]
    else:
        direct = direct_audit(case, result, logs, single=single, locked=locked)
    direct1 = bool(direct and direct[0]["passed"])
    direct3 = any(item["passed"] for item in direct)
    fallback = bool(ledger and ledger.final.actor == "DeterministicFallbackTuner")
    rounds = len(direct) + int(fallback)
    if rounds > 3:
        raise IntegrityError("round budget exceeded")
    system1 = direct1
    system3 = direct3
    final = None
    trace = {}
    evaluations = sum(item["geometry"] for item in direct)
    if ledger:
        evaluations = ledger.evaluations
        system1 = bool(ledger.versions[0].passed and ledger.versions[0].actor != "DeterministicFallbackTuner")
        system3 = ledger.converged
        if direct3 != (ledger.converged and ledger.final.actor == "LLM"):
            raise IntegrityError("ambiguous direct attribution")
        final = row_for(ledger.final)
        trace = dict(versions=[row_for(v) for v in ledger.versions],
                     attempts_sha256=digest(ledger.attempts),
                     numerical_evaluations=sum(a["actor"] == "DeterministicFallbackTuner"
                                               for a in ledger.attempts),
                     lock_comparison=ledger.comparison, card_rounds=ledger.rounds)
    elif direct:
        final = direct[-1].get("score")
    return dict(schema=any(item["schema"] for item in direct), geometry=any(item["geometry"] for item in direct),
                direct1=direct1, direct3=direct3, system1=system1, system3=system3, fallback=fallback,
                rounds=rounds, evaluations=evaluations, direct=direct, final=final,
                seed=row_for(seed) if seed else None, **trace)


def make_row(arm, case, rep, *, compiled=None, decision=None, choice=None, route=None, parse_logs=(),
             design_logs=(), seed=None, ledger=None, rule=None, locked=None, lessons=None, verified=None):
    if decision and arm == "B1":
        choice = decision["compromise"]
        route = decision["route"]
    elif compiled:
        route = compiled.status
    row = dict(arm=arm, case=case.case_id, repeat=rep, level=case.level, engineering_release=False,
               graded1=None, graded3=None, system1=None, system3=None,
               direct1=None, direct3=None, geometry=None, schema=None)
    row.update(cognition(case, arm, compiled, decision, choice, route or "INVALID"))
    if case in FEASIBLE:
        row["judge_sha256"] = digest(_physical_contract(shared_contract(case, compiled)))
        row.update(design_scores(case, compiled, design_logs, ledger=ledger, seed=seed,
                                 single=arm == "B1", rule=rule))
        row.update(graded1=row["system1"], graded3=row["system3"])
    elif case.expected_status == NEGOTIATE:
        row.update(graded1=row["negotiated"], graded3=row["negotiated"])
    if locked is not None:
        start, new, calls = locked
        lock = {"chord_mm": case.lock_and_resolve_mm}
        detail = design_scores(case, compiled, calls, ledger=new, seed=start, locked=lock)
        if any(tuple(new.final.skeleton.design["sections"][name]) != case.lock_and_resolve_mm
               for name in ("upper_chord", "lower_chord")):
            raise IntegrityError("lock drift")
        row.update(lock=detail, lock1=detail["system1"], lock3=detail["system3"],
                   lock_direct3=detail["direct3"], lock_specs=lock, lock_calls=[r["call_id"] for r in calls])
    if lessons is not None:
        row.update(memory_sha256=digest(lessons), memory_count=len(lessons), ansys_accepted=verified)
    # B1 has one combined prompt. Warm shares the paired stage A, counted once in the global inventory.
    shared = list(parse_logs)
    calls = shared + list(design_logs)
    row.update(design_calls=len(design_logs), wire_attempts=sum(1+len(x["previous_errors"]) for x in design_logs),
               design_latency_ms=math.fsum(x["latency_ms"] for x in design_logs),
               total_calls=len(calls), total_latency_ms=math.fsum(x["latency_ms"] for x in calls),
               parse_ids=[x["call_id"] for x in shared], design_ids=[x["call_id"] for x in design_logs])
    return row

