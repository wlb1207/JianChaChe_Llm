"""Finite-domain diagnosis, inclusion-minimal cores and approval-only offers."""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from ._physics import Candidate, GRADES, SPECS, ScreenInputs, evaluate
from .normative_hierarchy import KnowledgeBase, NormativeAdjudicationReceipt
from .section_geometry_parser import BridgeSectionEnvelope, regauge_section

Json = dict[str, Any]
READY = "CONTRACT_READY"
NEGOTIATE = "CONFLICT_NEGOTIATION_REQUIRED"
GAUGE_GRID_MM = (3150, 3675, 4200, 4725, 5250, 5775, 6300)
LOCKS = ("material_lock", "rail_gauge", "wheel_count")
LABELS = {
    "material_lock": "现货材料锁", "rail_gauge": "固定轨距", "wheel_count": "原轮组数量",
    "mass": "自重硬上限", "wheel": "单轮轮压上限", "kq": "抗倾覆系数下限",
    "factored_moment": "分工况抗倾覆力矩", "uplift": "轨道正反力",
    "clearance": "越障净距", "frequency": "人行激励避让", "stress": "许用应力",
    "gauge_layout": "中跨节数与轨距补偿边界",
    "stability": "弦杆稳定", "midspan": "中跨挠度", "cantilever": "悬臂挠度",
}


@dataclass(frozen=True, slots=True)
class Trial:
    design: Candidate
    changes: tuple[str, ...]
    cost: float
    section: BridgeSectionEnvelope

    @property
    def failures(self) -> frozenset[str]:
        return frozenset((*self.design.screening_failures, *self.changes))


def minimal_cores(violations: Iterable[frozenset[str]]) -> list[Json]:
    """Minimal hitting sets of failed predicates across the entire finite domain.

    A subset is infeasible iff it intersects every row of the violation table.
    The deletion witnesses prove inclusion minimality, conditional on this grid.
    """
    masks = list(violations)
    if not masks or frozenset() in masks:
        return []
    cores: set[frozenset[str]] = {frozenset()}
    for mask in sorted(set(masks), key=lambda v: (len(v), sorted(v))):
        extended: set[frozenset[str]] = set()
        for core in cores:
            if mask & core:
                extended.add(core)
            else:
                extended.update(core | {k} for k in mask)
        cores = {c for c in extended if not any(other < c for other in extended)}
    output: list[Json] = []
    for core in sorted(cores, key=lambda v: (len(v), sorted(v))):
        recoveries = {k: sum(not (row & (core-{k})) for row in masks) for k in sorted(core)}
        if not all(recoveries.values()) or not all(core & row for row in masks):
            raise AssertionError("invalid irreducibility witness")
        output.append({"keys": sorted(core), "labels": [LABELS[k] for k in sorted(core)],
                       "feasible_count": 0, "feasible_count_if_removed": recoveries,
                       "scope": "有限目录及允许变更集合，固定几何、额定载荷、工况与截面锁"})
    return output


def _layouts(section: BridgeSectionEnvelope, req: ScreenInputs) -> Iterable[BridgeSectionEnvelope]:
    yield section
    if not req.allow_gauge_proposals or section.source_kind != "parametric" or section.kind != "box":
        return
    # Never move a support on a drawing or extrapolate a rail into a girder gap.
    for gauge in GAUGE_GRID_MM:
        if gauge <= float(section.rail_gauge_mm):
            continue
        other = regauge_section(section, gauge)
        if other.status == "OK":
            yield other


def _trials(section: BridgeSectionEnvelope, req: ScreenInputs, rules: NormativeAdjudicationReceipt,
            kb: KnowledgeBase, weights: Mapping[str, float], *, expand: bool) -> Iterable[Trial]:
    layouts = _layouts(section, req) if expand else (section,)
    grades = GRADES if (not req.material_lock or (expand and req.allow_material_proposals)) else (req.material_lock,)
    wheel_counts = range(req.wheel_count, 9, 2) if expand and req.allow_wheel_proposals else (req.wheel_count,)
    specs = (req.chord_lock,) if req.chord_lock else SPECS
    for s in layouts:
        for material in grades:
            for wheels in wheel_counts:
                changes = tuple(k for k, changed in (
                    ("material_lock", req.material_lock and material != req.material_lock),
                    ("rail_gauge", s.rail_gauge_mm != section.rail_gauge_mm),
                    ("wheel_count", wheels != req.wheel_count)) if changed)
                if expand and not changes:
                    continue
                change = abs(float(s.rail_gauge_mm)/float(section.rail_gauge_mm)-1) + wheels/req.wheel_count-1
                for spec in specs:
                    c = evaluate(s, req, rules, kb, material, spec, wheels, weights)
                    yield Trial(c, changes, c.objective_score+change, s)


def _sort_key(t: Trial) -> tuple[Any, ...]:
    c = t.design
    return len(t.changes), t.cost, c.material, c.gauge_mm, c.wheels, c.chord_mm


def _option(t: Trial, req: ScreenInputs, original: BridgeSectionEnvelope,
            rules: NormativeAdjudicationReceipt) -> Json:
    c = t.design
    if c.screening_failures or not t.changes:
        raise ValueError("a compromise must pass every safety gate and require approval")
    changes: list[str] = []
    tradeoffs: list[str] = []
    if "material_lock" in t.changes:
        changes.append(f"{req.material_lock} → {c.material}")
        if c.material == "6061-T6":
            tradeoffs.append("铝主桁减少轮压，弹性模量降低，须复核热影响区、异材绝缘、造价与采购期")
        else:
            tradeoffs.append("变更供货牌号，须重新核验焊接、重量和交期")
    if "rail_gauge" in t.changes:
        changes.append(f"轨距 {original.rail_gauge_mm:g} → {c.gauge_mm:g} mm")
        tradeoffs.append("增大抗倾覆力臂，需复核吊点、桥底局部承载及移轨施工条件")
    if "wheel_count" in t.changes:
        changes.append(f"{req.wheel_count} → {c.wheels} 轮")
        tradeoffs.append("均衡轮组分摊轮压，增加行走机构质量，须核验均载与接触疲劳")
    keep = ["rated_payload_kn", "minimum_arm_mm", "brace_topology", *sorted(rules.decisions)]
    keep.extend(k for k in LOCKS if k not in t.changes and (k != "material_lock" or req.material_lock))
    if req.hard_mass_cap_kg is not None:
        keep.append("self_mass_cap_kg")
    if req.chord_lock:
        keep.append("chord_mm")
    if original.locked_angle_deg is not None:
        keep.append("angle_deg")
    return {"preserved_constraints": keep, "relaxed_constraint": "，".join(changes),
            "changed_keys": list(t.changes), "engineering_tradeoff": "。".join(tradeoffs)+"。",
            "requires_engineer_approval": True, "engineering_release": False,
            "approval_applied": False, "cost_index": t.cost, "changed_lock_count": len(t.changes),
            "applicability_tier": t.section.applicability_tier, "cad_route": t.section.cad_route,
            "candidate": c.to_dict()}


def _gaps(c: Candidate, req: ScreenInputs, r: NormativeAdjudicationReceipt) -> list[Json]:
    m = c.indicators
    terms = [("kq", m["kq"], r.limit("min_kq"), "min", "1"),
             ("clearance", m["screened_clearance_mm"], r.limit("min_clearance_mm"), "min", "mm"),
             ("cantilever", m["cantilever_mm"], m["cantilever_limit_mm"], "max", "mm"),
             ("midspan", m["midspan_mm"], m["midspan_limit_mm"], "max", "mm"),
             ("stress", m["stress_mpa"], m["allowable_mpa"]*r.limit("stress_utilization"), "max", "MPa"),
             ("stability", m["stress_mpa"], m["stability_limit_mpa"]*r.limit("stability_utilization"), "max", "MPa"),
             ("uplift", m["min_rail_reaction_kn"], 0, "min", "kN"),
             ("factored_moment", m["factored_reserve_knm"], 0, "min", "kN·m")]
    if req.hard_mass_cap_kg is not None:
        terms.append(("mass", m["comparison_mass_kg"], req.hard_mass_cap_kg, "max", "kg"))
    if "wheel_limit_kn" in r.decisions:
        terms.append(("wheel", m["wheel_kn"], r.limit("wheel_limit_kn"), "max", "kN"))
    gaps = [{"key": k, "label": LABELS[k], "value": v, "limit": limit, "unit": unit,
             "direction": direction, "gap": abs(v-limit)} for k, v, limit, direction, unit in terms
            if k in c.screening_failures]
    if "frequency" in c.screening_failures:
        gaps.append({"key": "frequency", "label": LABELS["frequency"], "unit": "Hz",
                     "range": [m["estimated_loaded_hz"], m["estimated_empty_hz"]],
                     "forbidden": r.decisions["frequency_avoid_hz"].governing_value})
    if "gauge_layout" in c.screening_failures:
        gaps.append({"key": "gauge_layout", "label": LABELS["gauge_layout"], "unit": "mm",
                     "value": c.gauge_mm, "limit": 2625, "direction": "min", "gap": 2625-c.gauge_mm})
    return gaps


def negotiate(section: BridgeSectionEnvelope, req: ScreenInputs, rules: NormativeAdjudicationReceipt,
              kb: KnowledgeBase, weights: Mapping[str, float]) -> Json:
    original = list(_trials(section, req, rules, kb, weights, expand=False))
    feasible = [t for t in original if not t.failures]
    trials = original if feasible else original + list(_trials(section, req, rules, kb, weights, expand=True))
    # A diagnostic witness is never a selectable design.
    reference = min(feasible, key=_sort_key) if feasible else min(original, key=lambda t: (
        len(t.failures), math.fsum(max(v-1, 0) for v in t.design.utilization.values()), t.design.mass_kg))
    floors: Json = {}
    for grade in ("Q355B", "6061-T6", "Q460C"):
        members = [t.design for t in trials if t.design.material == grade
                   and t.design.gauge_mm == section.rail_gauge_mm and t.design.wheels == req.wheel_count
                   and t.design.utilization["cantilever"] <= 1 and t.design.utilization["midspan"] <= 1]
        if members:
            light = min(members, key=lambda c: c.mass_kg)
            floors[grade] = {"min_mass_kg": light.mass_kg, "mass_prior_kg": light.mass_prior_kg,
                             "chord_mm": light.chord_mm, "wheel_kn": light.indicators["wheel_kn"],
                             "cantilever_mm": light.indicators["cantilever_mm"],
                             "cantilever_limit_mm": light.indicators["cantilever_limit_mm"],
                             "other_failures": light.screening_failures}
    offers = sorted((t for t in trials if t.changes and not t.design.screening_failures), key=_sort_key)
    selected: list[Trial] = []
    signatures: set[tuple[Any, ...]] = set()
    for t in offers:
        # Cheapest gauge/spec for each distinct intervention, not three nearby gauges.
        key = (t.changes, t.design.material, t.design.wheels)
        if key not in signatures:
            signatures.add(key)
            selected.append(t)
            if len(selected) == 3:
                break
    if len(selected) == 1 and len(offers) > 1:
        selected.append(offers[1])
    counts = Counter(t.design.screening_failures for t in original)
    return {
        "status": READY if feasible else NEGOTIATE,
        "screen": {"evaluated": len(trials), "original_count": len(original),
                   "original_feasible_count": len(feasible), "eligible_offer_count": len(offers),
                   "basis": "有限规格集的力学初筛，非实称总质量或全域不可行证明",
                   "mass_floors_at_original_layout": floors,
                   "failure_histogram": {"|".join(row) or "pass": n for row, n in sorted(counts.items())},
                   "reference_kind": "selected_screen" if feasible else "infeasible_witness",
                   "reference": reference.design.to_dict(), "engineering_release": False},
        "conflicting_constraints": minimal_cores(t.failures for t in trials),
        "quantified_gaps": _gaps(reference.design, req, rules),
        "compromise_options": [_option(t, req, section, rules) for t in selected],
        "reason": ("可进入下一步研究筛查" if feasible else
                   "原锁定域无通过项，变更仅供工程师审批" if selected else
                   "限定搜索集未找到守住全部安全线的方案，拒绝放宽安全条件"),
    }
