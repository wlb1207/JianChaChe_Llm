"""Five read-only engineering observations. No benchmark or search dependency."""
from __future__ import annotations

import math
import re
from copy import deepcopy
from dataclasses import replace
from jsonschema import ValidationError

from . import skeleton_model as sm, triad_closed_loop as triad
from . import ROOT
from .contract_and_negotiation import DesignContract
from .llm_adapter import sanitize_outbound_text
from .section_geometry_parser import regauge_section
from .step3b_physics import (audit_clearance_v3b, diagnose_v3b, knowledge, review_v3b,
                             width_errors)

def _catalog():
    """Only integer stock from the existing WPF verified Table 1/2 inventory."""
    file = ROOT/"LlmWpfPrototype/Services/Design/GbT6728SectionCatalogService.cs"
    body = file.read_text("utf-8-sig").split("VerifiedCatalogSpecs =",1)[1].split("];",1)[0]
    triples = re.findall(r"new\((\d+),\s*(\d+),\s*(\d+)(?:\.0+)?m[,)]",body)
    stock = {(int(b),int(h),int(t)) for h,b,t in triples}
    if not {tuple(v) for v in sm.DEFAULT_SECTIONS.values()} <= stock:
        raise ValueError("section catalogue drift")
    return tuple(sorted(stock))


TUBES = _catalog()
TOOLS = ("query_catalog", "check_geometry_clearance", "run_fast_diagnosis",
         "probe_relaxation", "submit_verified_proposal")


def _failure(code, **values):
    return dict(passed=False, violations=[dict(code=code, **values)], engineering_release=False)


def _peak(values):
    group = max(values, key=values.get)
    return dict(group=group, pct=values[group])


def _clinical(sk, r, verdict):
    a = r.whole_vehicle
    mode = _peak(r.modal["strain_energy_share_pct"])
    energy = _peak(r.strain_energy_share_pct)
    sizes = len({m.tube for m in sk.members})
    beta = a["joints"]["beta_range"]
    errors = [{k: v for k, v in row.items() if k in
               ("code","actual","limit","gap","unit","sense","node_id","member_id")}
              for row in verdict["violations"]]
    gaps = list(dict.fromkeys(f"{e['code']} 缺口{e['gap']:.8g}{e['unit']}（{e['sense']}）" for e in errors))
    axes = "、".join(f"{k} {v:.4f}" for k, v in r.objectives.items())
    sentences = [
        "十一工况预筛"+("未过，"+"，".join(gaps) if errors else "通过，仍需实算复核")+"。",
        f"自重{a['mass_kg']:.3f} kg，Kq {a['kq']:.5f}，峰值轮压{a['wheel_max_kn']:.3f} kN，净距{a['clearance_mm']:.3f} mm。",
        f"{r.governing_load_case}静态应变能以{sm.GROUP_NAMES[energy['group']]}最高（{energy['pct']:.2f}%），"
        f"一阶{r.f1_hz:.5f} Hz，{sm.GROUP_NAMES[mode['group']]}占模态能量{mode['pct']:.2f}%。",
        f"七项最小化指标为{axes}，加权值{r.score:.5f}。",
        f"制造需{sizes}种管截面，建议核对同规合并，管节点β范围为{beta[0]:.4f}至{beta[1]:.4f}。"]
    metrics = {k: a[k] for k in ("mass_kg","kq","wheel_max_kn","f1_hz","clearance_mm",
        "stress_utilization","buckling_utilization","wheel_factor","wind_arm_m","adhesion_kn",
        "required_brake_kn","fabrication_rmb","checked_crossfall_pct","lc10_sensitivity_3pct")}
    return dict(passed=verdict["passed"], status=verdict["status"], violations=errors,
                advisories=verdict["advisories"], sentences=sentences, metrics=metrics,
                governing=r.governing_constraint, sene_peak=energy, modal_peak=mode, objectives=r.objectives,
                score=r.score, dfm_count=sizes, beta_range=beta, cases=len(r.cases), badge=r.badge,
                skeleton_sha256=sk.skeleton_sha256, contract_sha256=r.contract_sha256, engineering_release=False)


class EngineeringTools:
    def __init__(self, compiled, locks=None):
        self.compiled = compiled
        self.contract, self.receipt = compiled.contract, compiled.receipt
        self.local = triad._locks(locks)
        self.locks = triad._imposed(self.contract, self.local)
        self.data = self.contract.to_dict()

    def query_catalog(self, material, group):
        if material not in sm.GRADES or group not in (*sm.GROUPS, "plate"):
            return _failure("unknown_material_or_group")
        m = knowledge().materials[material]
        wall = m["minWallMildMm"]
        sections = [list(v) for v in TUBES if v[2] >= wall]
        if group == "portal_frame":
            sections = [v for v in sections if v[0] < 160]
        return dict(material=material, group=group, locks=deepcopy(self.locks),
                    reference="GB/T 6728 项目离散子集，铝型材需另核供货" if material.startswith("Q")
                              else "铝挤压候选尺寸，待核供货",
                    sections=sections if group != "plate" else [],
                    plate_min_mm=m["minWalkwayPlateMm"], price_rmb_per_tonne=m["unitPriceRmbPerTonne"],
                    fabrication_multiplier=m["fabricationMultiplier"],
                    lead_tier={"Q355B":"现货档","Q460C":"订货档"}.get(material,"专项采购档"),
                    engineering_release=False)

    def _preflight(self, d):
        """Analytic separating planes. The subsequent full frame also checks every member end."""
        env, locks = self.data["section"], self.data["hard_locks"]
        xs, panels, _, _ = sm._stations(env, d, locks["minimum_arm_mm"])
        deck = -env["walkway_to_soffit_mm"]
        top = deck+sm.UPPER
        a = math.radians(d["angle_deg"])
        y0 = min(env["left_rail_elevation_mm"], env["right_rail_elevation_mm"])
        pts = [v for c in env["contours"]+env["obstacles"] for v in c["vertices"]]
        floor = min(y for c in env["contours"] for x,y in c["vertices"])
        sections = d["sections"]
        shoulder = min(floor-env[side+"_rail_elevation_mm"]+sm.LINTEL_DROP+150
                       for side in ("left","right"))
        if d.get("sway_bracing") in ("combined","portal_knees"):
            shoulder = min(shoulder, floor-(deck+sm.CAP_HEIGHT+sm.DETAILS["portal_cap"][1][1]/2))
        half = env["rail_gauge_mm"]/2
        gap = min(min(y-top,(y-top)*math.cos(a)-(abs(x)-half-sm.SHOULDER_MM)*math.sin(a))
                  for x,y in pts)-sections["upper_chord"][1]/2
        tower = min(min(x-xs[0],xs[-1]-x) for x,y in pts)
        crossing = min(gap,tower-max(sections[g][1] for g in ("tower","guardrail"))/2)
        # Check each suspended object against each side separately. The
        # longitudinal knee runs from the seat to the adjacent upper chord.
        for c in env["obstacles"]:
            vertices = c["vertices"]
            if min(y for x,y in vertices) >= floor:
                continue
            for side, sign in (("left",-1), ("right",1)):
                seat = env[side+"_rail_elevation_mm"]-sm.LINTEL_DROP-150
                local = [(sign*x-half,y) for x,y in vertices]
                horizontal = max(min(x for x,y in local), -max(x for x,y in local))
                post_gap = max(horizontal-sections["portal_frame"][1]/2,min(y-seat for x,y in local))
                shoulder = min(shoulder,post_gap)
                if d.get("sway_bracing") in ("combined","portal_knees"):
                    cap_y = deck+sm.CAP_HEIGHT+sm.DETAILS["portal_cap"][1][1]/2
                    shoulder = min(shoulder,max(-max(x for x,y in local)-40,
                        min(x for x,y in local)-sm.SHOULDER_MM-40,min(y-cap_y for x,y in local)))
                    for dx in (-2*half/panels, sm.SHOULDER_MM/2):
                        length = math.hypot(dx,seat-top)
                        nx,ny = math.copysign(1,dx)*(seat-top)/length,abs(dx)/length
                        distance = min(x*nx+(y-seat)*ny for x,y in local)
                        radius = sm.DETAILS["portal_longitudinal"][1][1]/2
                        shoulder = min(shoulder,max(distance-radius,
                            min(x for x,y in local)-max(0,dx)-radius,
                            min(0,dx)-max(x for x,y in local)-radius))
        limit = locks["limits"]["min_clearance_mm"]
        errors = []
        for code, value, msg in (("shoulder_portal_clearance",shoulder,"肩部门架净距不足"),
                                 ("bridge_crossing_clearance",crossing,"越障净距不足")):
            if value < limit:
                errors.append(dict(code=code, actual=value, limit=limit, gap=limit-value, unit="mm",message=msg))
        if abs(d["counterweight"]["x_mm"]) > half:
            errors.append(dict(code="ballast_outside_rails"))
        if y0-sm.LINTEL_DROP-sections["portal_frame"][1]/2-deck < 1800:
            errors.append(dict(code="portal_headroom"))
        return dict(passed=not errors, violations=errors, shoulder_portal_clearance=shoulder,
                    bridge_crossing_clearance=crossing, clearance_margin_mm=min(shoulder,crossing)-limit,
                    upper_chord_h_growth_mm=2*(gap-limit), engineering_release=False)

    def _geometry(self, spec, *, quick=False):
        try:
            design = sm.design_spec(self.contract, deepcopy(spec))
            errors = width_errors(design)
            for key, value in self.locks.items():
                if triad._get(design, key) != value:
                    errors.append(dict(code="LOCK."+key, expected=deepcopy(value)))
            if errors:
                return None, dict(passed=False, violations=errors, engineering_release=False)
            for g, tube in design["sections"].items():
                if (any(type(d) is not int for d in tube) or tuple(tube) not in TUBES or
                        (tube[2] < knowledge().materials[design["materials"][g]]["minWallMildMm"])):
                    errors.append(dict(code="outside_catalog", group=g))
            if errors:
                return None, dict(passed=False, violations=errors, engineering_release=False)
            brief = self._preflight(design)
            if quick or not brief["passed"]:
                return None, brief
            sk = sm.build_skeleton(self.contract, design)
            minimum = self.data["hard_locks"]["limits"]["min_clearance_mm"]
            audit = audit_clearance_v3b(sk, minimum_mm=minimum)
            chord_gap = min(z["initial_mm"] for z in audit["zones"]
                            if z["zone"].startswith(("mid","arm_","shoulder_")))-minimum
            return sk, dict(passed=not audit["violations"], violations=audit["violations"],
                shoulder_portal_clearance=audit["shoulder_portal_clearance"],
                bridge_crossing_clearance=audit["bridge_crossing_clearance"],
                clearance_margin_mm=audit["clearance_mm"]-minimum,
                upper_chord_h_growth_mm=2*chord_gap, engineering_release=False)
        except (ValueError, KeyError, TypeError, ValidationError, OverflowError) as exc:
            reason = str(exc) if type(exc) is ValueError else ""
            return None, _failure("invalid_geometry_or_spec", reason=sanitize_outbound_text(reason)[:120])

    def check_geometry_clearance(self, spec):
        return self._geometry(spec, quick=True)[1]

    def evaluate(self, spec):
        sk, geometry = self._geometry(spec)
        if not geometry["passed"]:
            return None, None, geometry
        report = diagnose_v3b(sk, self.contract)
        verdict = review_v3b(sk, report, self.contract, self.receipt, self.local)
        return sk, report, _clinical(sk, report, verdict)

    def run_fast_diagnosis(self, spec):
        # Repeated diagnoses are returned by value. Submission always re-runs the judge.
        key = sm.canonical([spec,self.locks,self.contract.sha256])
        previous = getattr(self, "_last_screen", None)
        if previous and previous[0] == key:
            return deepcopy(previous[1])
        result = self.evaluate(spec)[2]
        self._last_screen = (key, deepcopy(result))
        return result

    def with_locks(self, locks):
        more = triad._locks(locks)
        if any(k in self.locks and v != self.locks[k] for k, v in more.items()):
            raise ValueError("inconsistent lock")
        return type(self)(self.compiled, {**self.local, **more})

    def proposed_context(self, changes):
        data = self.contract.to_dict()
        sec = self.compiled.section
        for key, value in changes.items():
            if not data["proposal_permissions"].get(key):
                raise ValueError("protected constraint")
            if key == "rail_gauge":
                sec = regauge_section(sec, value)
                if sec.status != "OK":
                    raise ValueError("unsupported track")
                data.update(section=sec.to_dict(), applicability_tier=sec.applicability_tier)
                data["evidence"]["section_sha256"] = sec.source_sha256
                data["hard_locks"]["rail_gauge_mm"] = sec.rail_gauge_mm
            elif key == "material" and value in ("6061-T6","Q355B","Q460C"):
                data["hard_locks"][key] = value
            elif key == "wheel_count" and value in (4,6,8):
                data["hard_locks"][key] = value
            else:
                raise ValueError("unrecognized proposal")
        contract = DesignContract(sm.canonical(data))
        return type(self)(replace(self.compiled, contract=contract, section=sec), self.local)

    def probe_relaxation(self, constraint_key, candidate_value):
        """A scalar or list of changes, optionally with an explicit model-authored trial design."""
        payload = candidate_value if isinstance(candidate_value, dict) else {"value": candidate_value}
        keys = constraint_key if isinstance(constraint_key, list) else [constraint_key]
        values = payload.get("value")
        if not isinstance(values, list):
            values = [values]
        try:
            if not keys or len(set(keys)) != len(keys) or set(payload)-{"value","spec"}:
                raise ValueError("invalid changes")
            changes = dict(zip(keys, values, strict=True))
            proposed = self.proposed_context(changes)
        except (ValueError, TypeError, KeyError, ValidationError):
            return _failure("protected_or_invalid_change")
        trial = payload.get("spec", {})
        result = proposed.run_fast_diagnosis(trial)
        consequences = {"rail_gauge":"移轨可改变抗倾覆力臂，需复核梁底支承与改造费用",
                        "material":"换材可改变质量与刚度，需复核焊接折减、采购和防腐",
                        "wheel_count":"改变轮组可分摊轮压，也改变自重及不均载系数"}
        question = "，".join(consequences[k] for k in keys)
        if "metrics" in result:
            m = result["metrics"]
            question += f"，试算制造费{m['fabrication_rmb']:.0f}元，轮压{m['wheel_max_kn']:.3f} kN"
            original = sm.build_skeleton(self.contract, triad._apply(sm.design_spec(self.contract), self.locks))
            from .step3b_physics import inventory
            base = inventory(original)
            result["delta_vs_original_design"] = {k: m[k]-base[k] for k in ("mass_kg","fabrication_rmb")}
        result.update(changes=changes, requires_approval=True,
                      question=question+("，是否同意按此变更报审？" if result["passed"] else "，当前仍未通过，是否继续调整？"))
        return result

    def submit_verified_proposal(self, spec, rationale, targets):
        if not isinstance(rationale, str) or not rationale.strip() or not isinstance(targets, list) or not targets:
            return _failure("missing_justification")
        result = self.evaluate(spec)[2]
        return dict(result, rationale=sanitize_outbound_text(rationale),
                    targets=[sanitize_outbound_text(t) for t in targets])

