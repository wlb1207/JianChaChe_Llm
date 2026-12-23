"""Bounded design negotiation, hard local locks and evidence-only transfer."""
from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Mapping

from jsonschema import ValidationError

from ._step2b_loads import knowledge, section
from .contract_and_negotiation import DesignContract
from .contract_schema import STR, array, closed, nullable
from .llm_adapter import DeterministicMockProvider, ModelAgnosticLlmAdapter, StructuredOutputError, strict_loads
from .normative_hierarchy import NormativeAdjudicationReceipt
from .skeleton_model import (GROUPS, WEB_GROUPS, SPEC_SCHEMA, Json, StructureSkeleton,
                             build_skeleton, canonical, design_spec, digest)
from .whole_vehicle_diagnostics import (DIRECT, VERIFIED, MechanicsDiagnosticReport, audit_whole_vehicle,
                                         estimate_fast_diagnostics, replay_ansys_11case_diagnostics)

ACCEPT, REJECT = "CRITIC_ACCEPTED", "CRITIC_REJECTED"
OPTIONAL_DESIGN = ("sway_bracing","tower_backstay")
# A strict chat schema requires every property to appear. Null means the
# optional brace was omitted in the original compact skeleton exchange.
_PROPOSED = closed({k:nullable(v) if k in OPTIONAL_DESIGN else v for k,v in SPEC_SCHEMA["properties"].items()})
PROPOSAL_SCHEMA = closed({"design": _PROPOSED, "rationale": STR, "targets":array(STR),
                          "engineering_release":{"const":False}})


def _locks(raw: Mapping | None) -> Json:
    output = {}
    def add(key,value):
        if key in output and output[key]!=value:
            raise ValueError(f"conflicting locks on {key}")
        output[key] = value
    for k, v in strict_loads(canonical(dict(raw or {}))).items():
        if k in ("sections","materials"):
            if not isinstance(v,dict) or not v:
                raise ValueError("expected group locks")
            for name, value in v.items():
                add(f"{k}.{name}",value)
        elif k.removesuffix("_mm") in GROUPS:
            add("sections."+k.removesuffix("_mm"),v)
        elif k == "material":
            for name in (*GROUPS,"plate"):
                add("materials."+name,v)
        elif k == "chord_mm":
            add("sections.upper_chord",v)
            add("sections.lower_chord",v)
        elif k in SPEC_SCHEMA["properties"] and k!="engineering_release":
            add(k,v)
        elif k.startswith(("materials.","sections.")):
            add(k,v)
        else:
            raise ValueError("unknown hard lock "+k)
    for key in output:
        if "." in key:
            family,name=key.split(".",1)
            if name not in SPEC_SCHEMA["properties"][family]["properties"]:
                raise ValueError("unknown group lock "+key)
    return output


def _get(spec, path):
    value = spec
    for key in path.split("."):
        value = value.get(key)
    return value


def _apply(spec, locks):
    result = deepcopy(spec)
    for k,v in locks.items():
        if "." in k:
            top,sub = k.split(".")
            result[top][sub] = deepcopy(v)
        else:
            result[k] = deepcopy(v)
    return result


def _imposed(contract, locks):
    data = contract.to_dict()
    hard = data["hard_locks"]
    fixed = {"topology":hard["topology"]}
    if hard["angle_deg"] is not None:
        fixed["angle_deg"] = hard["angle_deg"]
    if hard["chord_mm"]:
        fixed.update(_locks({"chord_mm":hard["chord_mm"]}))
    if hard["material"]:
        fixed.update(_locks({"material":hard["material"]}))
    if not data["proposal_permissions"]["wheel_count"]:
        fixed["wheel_count"] = hard["wheel_count"]
    if not data["proposal_permissions"]["material"] and not hard["material"]:
        fixed.update(_locks({"material":"Q355B"}))
    if any(key in fixed and fixed[key]!=v for key,v in locks.items()):
        raise ValueError("local lock conflicts with the immutable contract")
    return {**fixed,**locks}


def _source(name):
    return knowledge().get(name).SourceId


class RedTeamCritic:
    """The provider cannot declare a pass. Every verdict is computed here."""
    def __init__(self, contract: DesignContract, receipt: NormativeAdjudicationReceipt, locked_specs=None):
        self.contract, self.receipt = contract, receipt
        data = contract.to_dict()
        if (receipt.status != "OK" or receipt.conflicts or len(knowledge().records)!=272 or
                digest(receipt.to_dict()) != data["evidence"]["receipt_sha256"] or
                canonical({k:r.governing_value for k,r in receipt.decisions.items()})!=canonical(data["hard_locks"]["limits"]) or
                {k:r.governing_source_id for k,r in receipt.decisions.items()} !=
                {r["key"]:r["governing_source_id"] for r in data["evidence"]["rules"]}):
            raise ValueError("unbound 2A adjudication")
        self.locks = _imposed(contract, _locks(locked_specs))

    def review(self, sk: StructureSkeleton, report: MechanicsDiagnosticReport) -> Json:
        a = audit_whole_vehicle(sk,self.contract,report)
        data = self.contract.to_dict()
        s, hard = data["section"],data["hard_locks"]
        lim = hard["limits"]
        rows = []
        def check(code, actual, bound, source, mode="max", unit="", badge=DIRECT):
            if mode=="equal":
                gap = 0 if actual==bound else 1
                ok = actual==bound
            else:
                gap = actual-bound if mode in ("max","below") else bound-actual
                ok = gap < 0 if mode in ("positive","below") else gap<=0
                gap = max(0.,gap)
            rows.append(dict(code=code, SourceId=source, actual=actual, limit=bound, unit=unit,
                             gap=gap, sense=mode, passed=bool(ok), badge=badge))
        for key, value in self.locks.items():
            check("LOCK."+key,_get(sk.design,key),value,"DesignContract/locked_specs","equal")
        check("rail_gauge_mm",sk.bridge_section_envelope["rail_gauge_mm"],hard["rail_gauge_mm"],
              "DesignContract/hard_locks","equal","mm")
        check("minimum_arm_mm",min(sk.layout["left_arm_mm"],sk.layout["right_arm_mm"]),
              hard["minimum_arm_mm"],"DesignContract/hard_locks","min","mm")
        if hard["self_mass_cap_kg"] is not None:
            check("mass",a["mass_max_kg"],hard["self_mass_cap_kg"],"DesignContract/hard_locks","max","kg")
        for k in ("kq_case1","kq_case2","kq_park"):
            check(k,a[k],1.,_source("GB3811-11"),"positive")
        check("uplift",a["r_min_kn"],0.,_source("GB3811-11"),"positive","kN")
        if "bogie_uplift" in a["margins"]:
            check("bogie_uplift",a["margins"]["bogie_uplift"]*a["symmetric_rail_kn"]/2,
                  0.,_source("GB3811-11"),"positive","kN",VERIFIED)
        if a["point_compliance"]:
            check("tip_load_point",a["point_compliance"]["utilization"],1.,
                  self.receipt.decisions["cantilever_divisor"].governing_source_id,"max","",VERIFIED)
        check("adhesion",a["required_brake_kn"],a["adhesion_kn"],_source("GB3811-11"),"max","kN")
        check("joint",a["joints"]["eta"],1.,_source("GB50017-09"))
        for error in a["joints"]["violations"]:
            check(error["code"],error["actual"],error["limit"],_source("GB50017-09"))
            rows[-1].update(node_id=error["node_id"],member_id=error["member_id"])
        check("displacement_sanity",report.max_usum_mm,500.,_source("sim.balance"),"below","mm",
              report.metric_badges["max_usum_mm"])
        # Nominal guard line and concentrated handrail load are separate checks.
        b,h,t = sk.design["sections"]["guardrail"]
        mat = knowledge().materials[sk.design["materials"]["guardrail"]]
        w = min(2*section(b,h,t)[1]/h,2*section(b,h,t)[2]/b)
        length = max(sk.length(m) for m in sk.members if m.group=="guardrail")
        capacity = w*mat["allowableComboAMpa"]
        al_truss = any(not sk.design["materials"][g].startswith("Q") for g in ("upper_chord","lower_chord"))
        al_deck = not sk.design["materials"]["plate"].startswith("Q")
        tip_div = min(sk.layout[side+"_arm_mm"]/max(.000001,a["tip_mm"][side]) for side in ("left","right"))
        mid_div = hard["rail_gauge_mm"]/max(.000001,a["midspan_mm"])
        values = dict(rated_payload_min_kn=hard["rated_payload_kn"], point_load_min_kn=report.cases["LC7"]["live_n"]/1000,
                      cantilever_divisor=tip_div,midspan_divisor=mid_div,
                      al_cantilever_divisor=tip_div,al_midspan_divisor=mid_div,
                      stress_utilization=a["stress_utilization"]*lim["stress_utilization"],
                      stability_utilization=a["buckling_utilization"]*lim["stability_utilization"],
                      min_kq=a["kq"],min_clearance_mm=a["clearance_mm"],wheel_limit_kn=a["wheel_max_kn"],
                      headroom_min_mm=sk.layout["portal_headroom_mm"],headroom_max_mm=-sk.layout["walkway_y_mm"],
                      guard_height_mm=min(sk.layout["truss_guard_height_mm"],sk.layout["tower_guard_height_mm"]),guard_load_n_per_m=capacity*8.e3/length**2,
                      stair_handrail_n=capacity*4/length, work_wind_pa=lim["work_wind_pa"],
                      park_wind_pa=lim["park_wind_pa"],work_wind_m_s=math.sqrt(lim["work_wind_pa"]/.625),
                      park_wind_m_s=math.sqrt(lim["park_wind_pa"]/.625),steel_stair_mm=sk.design["plate_mm"],
                      steel_plate_mm=sk.design["plate_mm"],al_plate_mm=sk.design["plate_mm"],
                      allowable_stress_mpa=report.stress_hotspots[0]["stress_mpa"])
        from .normative_hierarchy import MAXIMA
        for key,d in self.receipt.decisions.items():
            source = d.governing_source_id
            if key=="frequency_avoid_hz":
                f = a["f1_hz"]
                for lo,hi in lim[key]:
                    check("frequency",f,[lo,hi],source,"equal","Hz",report.metric_badges["f1_hz"])
                    rows[-1].update(sense="outside",passed=not lo<=f<=hi,gap=max(0.,min(f-lo,hi-f)))
                continue
            if ((key in ("al_cantilever_divisor","al_midspan_divisor") and not al_truss) or
                    (key=="al_plate_mm" and not al_deck) or (key in ("steel_plate_mm","steel_stair_mm") and al_deck)):
                rows.append(dict(code=key, SourceId=source, passed=True, applicable=False,
                                 reason="material scope",badge=DIRECT))
                continue
            metric = {"cantilever_divisor":"tip","al_cantilever_divisor":"tip",
                      "midspan_divisor":"midspan","al_midspan_divisor":"midspan",
                      "stress_utilization":"stress","allowable_stress_mpa":"stress"}.get(key)
            check(key,values[key],lim[key],source,"max" if key in MAXIMA else "min",
                  key.rsplit("_",1)[-1] if key.endswith(("_kn","_mm","_mpa","_pa")) else "",
                  report.metric_badges.get(metric,DIRECT))
        errors = [r for r in rows if not r["passed"]]
        if not a["passed"] and not errors:
            raise ValueError("coupled audit/critic disagreement")
        return dict(status=REJECT if errors else ACCEPT, checks=rows, violations=errors,
                    receipt_sha256=data["evidence"]["receipt_sha256"], kb_count=len(knowledge().records),
                    engineering_release=False)


def _offline_policy(request):
    msg = strict_loads(request["messages"][1]["content"])
    cfg = deepcopy(msg["current"])
    locks = msg["locks"]
    prev, memory, contract = msg["diagnosis"], msg["memory"], msg["contract"]
    reasons,targets = [], []
    if not prev:
        if memory:
            prior = memory["design"]
            for key in ("sway_bracing","dual_drive","tower_backstay","plate_mm","wheel_count"):
                if key in prior:
                    cfg[key] = prior[key]
            for g in ("transverse_tie","portal_frame","upper_chord","lower_chord","guardrail",*WEB_GROUPS):
                cfg["sections"][g] = prior["sections"][g]
            reasons.append("迁移近邻审计方案的支撑、踏板与制动措施，按新桥型重新建模")
            targets.extend(memory["pathologies"])
        else:
            reasons.append("承接合同初筛截面，按本桥实际伸展和轨距建立空间骨架")
            targets.append("baseline")
    else:
        a, mode = prev["whole_vehicle"],prev["modal"]
        mode = mode["modes"][0] if "modes" in mode else mode
        r = a["margins"]
        weights = contract["objective_weights"]
        limits = contract["hard_locks"]["limits"]
        for k in ("frequency","stress","adhesion","wheel","kq","joint","tip","midspan","clearance","buckling"):
            if r.get(k,1)<0:
                targets.append(k)
        if not a["anti_slip_passed"]:
            cfg["dual_drive"] = True
            reasons.append("黏着力有缺口，双侧驱动制动")
        if a["f1_hz"]<=3.1:
            share = mode["strain_energy_share_pct"].get("portal_frame",0.)
            if cfg.get("sway_bracing")=="portal_knees":
                cfg["sway_bracing"] = "combined"
                reasons.append("已迁移的肩部门架未避频，补强板下剪力联结和肩部肋节点")
            else:
                cfg["sway_bracing"] = "portal_knees"
                reasons.append(f"{mode['dominant_axis']} 向主摆，门架模态能量占 {share:.1f}%，先加强限宽内角隅和肩部框架")
        b,h,t = cfg["sections"]["upper_chord"]
        if h<100.:
            cfg["sections"]["upper_chord"] = [b,100.,t]
            targets.append("guard_height_mm")
            reasons.append("保持弦轴标高，按上缘实高补足 1200 mm 围护")
        peak = prev["stress_hotspots"][0]
        if peak["group"]=="plate" and peak["utilization"]>.7:
            cfg["plate_mm"] = max(5.,math.ceil(cfg["plate_mm"]*math.sqrt(peak["utilization"]/.9)))
            reasons.append("按局部弯曲应力与板厚平方成反比重定板厚")
        if min(r["tip"],r["midspan"],r["buckling"])<0 or a["joints"]["violations"]:
            for g in ("upper_chord","lower_chord"):
                b,h,t = cfg["sections"][g]
                cfg["sections"][g] = [max(b,90),max(h,100),max(t,6,max(cfg["sections"][w][2] for w in WEB_GROUPS))]
            reasons.append("增强主弦并匹配腹杆壁厚")
        if r["clearance"]<0 and "angle_deg" not in locks:
            cfg["angle_deg"] = max(contract["section"]["angle_range_deg"][0],cfg["angle_deg"]-1)
            reasons.append("回调倾角增加净距")
        if r.get("wheel",1)<.05 or (r.get("wheel",1)<.15 and weights["wheel_pressure"]>weights["cost"]):
            cfg["wheel_count"] = min(8,cfg["wheel_count"]+2)
            reasons.append("按轮压余度增轮均载")
        if r["kq"]<0:
            # First-order trim at centre. Re-evaluate both tipping axes after the change.
            deficit = max(0.,limits["min_kq"]/max(a["kq"],.01)-1)
            cfg["counterweight"] = {"mass_kg":25*math.ceil(a["mass_kg"]*deficit/25),"x_mm":0.}
            reasons.append("按两侧倾覆矩缺口估配重，重算后回收多余质量")
        if peak["group"] in WEB_GROUPS and peak["utilization"]>1 and not contract["hard_locks"]["material"]:
            for g in (*WEB_GROUPS,"upper_chord","lower_chord"):
                cfg["materials"][g] = "Q460C"
            reasons.append("将高应力桁架区改为高强钢并复核连接")
    for key in OPTIONAL_DESIGN:
        cfg.setdefault(key,None)
    return dict(design=_apply(cfg,locks),rationale="，".join(reasons) or "锁定可行域，交由数值微调",
                targets=targets,engineering_release=False)


class ArchitectAgent:
    def __init__(self,adapter: ModelAgnosticLlmAdapter | None=None):
        self.adapter = adapter or ModelAgnosticLlmAdapter(model="step2b-physics-offline",
            base_url="mock://physics",provider=DeterministicMockProvider(_offline_policy),max_retries=0)

    def propose(self, contract, current, previous=None, memory=None, locked_specs=None):
        locks = _imposed(contract,_locks(locked_specs))
        diagnosis = None
        if previous:
            report = previous.report
            diagnosis = {k:getattr(report,k) for k in ("badge","governing_load_case","governing_constraint",
                        "stress_hotspots","buckling_critical_groups","modal","whole_vehicle",
                        "redundant_low_util_groups","actionable_prescriptions","strain_energy_share_pct")}
            diagnosis["rejections"] = previous.review["violations"]
        prompt = canonical(dict(task="仅提案，保持硬锁，优先消除违规并按合同七项权重优化，禁止宣称通过。",
                                contract=contract.to_dict(),current=current,diagnosis=diagnosis,
                                locks=locks,memory=memory))
        proposal = self.adapter.extract(prompt,PROPOSAL_SCHEMA,name="structural_remedy")
        for key in OPTIONAL_DESIGN:
            if proposal["design"][key] is None:
                del proposal["design"][key]
        if any(_get(proposal["design"],k)!=v for k,v in locks.items()):
            raise StructuredOutputError("provider changed locked fields")
        return proposal


@dataclass
class DesignCard:
    version: str
    skeleton: StructureSkeleton
    report: MechanicsDiagnosticReport
    review: Json
    actor: str
    rationale: str
    targets: list
    evaluations: int = 1
    prior_screen: Json | None = None
    skeleton_json: str | None = None

    @property
    def passed(self):
        return self.review["status"]==ACCEPT and self.report.whole_vehicle["passed"]

    def compact(self):
        a = self.report.whole_vehicle
        return dict(version=self.version,actor=self.actor,status=self.review["status"],badge=self.report.badge,
                    mass_kg=a["mass_kg"],kq=a["kq"],wheel_kn=a["wheel_max_kn"],f1_hz=a["f1_hz"],
                    max_usum_mm=self.report.max_usum_mm,stress_utilization=a["stress_utilization"],
                    buckling_utilization=a["buckling_utilization"],joint_utilization=a["joints"]["eta"],
                    clearance_mm=a["clearance_mm"],margins=a["margins"],objective_score=self.report.score,
                    skeleton_sha256=self.report.skeleton_sha256,engineering_release=False)

    def to_dict(self):
        return {**self.compact(),"design":self.skeleton.design,"review":self.review,"targets":self.targets,
                "rationale":self.rationale,"evaluations":self.evaluations,"diagnostics":self.report.to_dict(),
                "prior_screen":self.prior_screen,"skeleton_json":self.skeleton_json}


@dataclass
class DesignEvolutionLedger:
    case_id: str
    contract: DesignContract
    receipt: NormativeAdjudicationReceipt
    locked_specs: Json = field(default_factory=dict)
    versions: list[DesignCard] = field(default_factory=list)
    memory_hit: Json | None = None
    skeleton_json: str | None = None
    comparison: Json | None = None
    attempts: list = field(default_factory=list)
    engineering_release: bool = field(default=False,init=False)

    @property
    def final(self):
        return self.versions[-1]

    @property
    def rounds(self):
        return len(self.versions)

    @property
    def evaluations(self):
        return len(self.attempts)

    @property
    def converged(self):
        return bool(self.versions and self.final.passed and self.rounds <= 3)

    def to_dict(self):
        transitions = []
        for before, after in zip(self.versions,self.versions[1:]):
            old = {v["code"] for v in before.review["violations"]}
            new = {v["code"] for v in after.review["violations"]}
            transitions.append(dict(from_version=before.version,to_version=after.version,
                triggers=before.review["violations"],changes=_compare(before,after)["changes"],
                actor=after.actor,reason=after.rationale,corrected=sorted(old-new),
                remaining=sorted(old & new),introduced=sorted(new-old),engineering_release=False))
        return dict(case_id=self.case_id, contract_sha256=self.contract.sha256,
                    locked_specs=self.locked_specs,versions=[v.to_dict() for v in self.versions],
                    rounds=self.rounds,evaluations=self.evaluations,attempts=self.attempts,
                    converged=self.converged,memory_hit=self.memory_hit,comparison=self.comparison,
                    transitions=transitions,skeleton_json=self.skeleton_json,engineering_release=False)


def _features(contract):
    s = contract.to_dict()["section"]
    w = s["deck_total_width_mm"]
    return [s["rail_gauge_mm"]/w, s["girder_height_mm"]/w, s["bottom_width_mm"]/w,
            (s["right_arm_mm"]-s["left_arm_mm"])/w, s["obstacle_height_mm"]/w,
            (s["right_rail_elevation_mm"]-s["left_rail_elevation_mm"])/w]


class ReflectiveMemoryStore:
    """Only receipts revalidated against local RST files can enter this store."""
    def __init__(self):
        self._entries = []

    def snapshot(self):
        return deepcopy(self._entries)

    @classmethod
    def from_published_evidence(cls, evidence):
        """Restore the demo memory across Python sessions by reconstructing it.

        Do not admit serialized proposals, model messages, external paths or
        previously assigned badges directly. Re-run the local policy, re-read
        the two binaries and repeat the critic with today's Step 2A contract.
        """
        from ._step2b_fem import ROOT
        from .bridgecar_bench_spec import BENCHMARKS, READY
        from .whole_vehicle_diagnostics import calibrated_model
        if (evidence["engineering_release"] is not False or evidence["schema_version"]!="2B.2"
                or evidence["cloud_calls"]!=0):
            raise ValueError("unexpected memory source")
        ready = {p.case_id:p for p in BENCHMARKS if p.expected_status==READY}
        result = cls()
        for saved in evidence["reflective_memory"]:
            key = saved["case_id"]
            if key not in ready or saved["engineering_release"] is not False:
                raise ValueError("unrecognized case")
            problem = ready[key].run(knowledge=knowledge())
            contract = problem.contract
            job = evidence["jobs"][key+"_final"]
            if (problem.status!=READY or contract.sha256!=saved["contract_sha256"]
                    or job["receipt_sha256"]!=saved["receipt_sha256"]
                    or digest(saved["design"])!=digest(evidence["question_ledgers"][key]["versions"][-1]["design"])):
                raise ValueError("stale or modified transfer entry")
            seed = problem.screen["reference"]
            initial = None
            if key+"_V0" in evidence["jobs"]:
                initial = replay_ansys_11case_diagnostics(build_skeleton(contract,seed),contract,
                                                          ROOT/evidence["jobs"][key+"_V0"]["case_id"])
            ledger = solve_design(key,contract,problem.receipt,seed=seed,pigp_model=calibrated_model(),
                                  initial_report=initial)
            verified = replay_ansys_11case_diagnostics(ledger.final.skeleton,contract,ROOT/job["case_id"])
            if verified.receipt!=job:
                raise ValueError("different verification receipt")
            attach_verification(ledger,verified)
            if result.remember(ledger)!=saved:
                raise ValueError("reconstructed memory mismatch")
        if len(result._entries)!=len(evidence["reflective_memory"]):
            raise ValueError("duplicate verification receipt")
        return result

    def remember(self, ledger: DesignEvolutionLedger):
        from ._step2b_fem import ROOT
        if not ledger.converged:
            raise ValueError("rejected candidate")
        card = ledger.final
        receipt = card.report.receipt
        if not receipt or card.report.badge!=VERIFIED:
            raise ValueError("verified 11-case receipt required")
        card.report.verify_binding(card.skeleton,ledger.contract)
        report = replay_ansys_11case_diagnostics(card.skeleton,ledger.contract,ROOT/receipt["case_id"])
        critic = RedTeamCritic(ledger.contract,ledger.receipt,ledger.locked_specs)
        if (digest(report.to_dict())!=digest(card.report.to_dict()) or
                critic.review(card.skeleton,report)["status"]!=ACCEPT):
            raise ValueError("receipt, lock or critic mismatch")
        for version in ledger.versions:
            version.report.verify_binding(version.skeleton, ledger.contract)
            if critic.review(version.skeleton,version.report)!=version.review:
                raise ValueError("unverified precursor diagnosis")
        changes = _compare(ledger.versions[0],card)
        # Record the measured result and the implemented changes, never free-form
        # provider assertions. A fast V0 remains labelled as such in the delta.
        entry = dict(case_id=ledger.case_id,contract_sha256=ledger.contract.sha256,
                     features=_features(ledger.contract),tier=ledger.contract.to_dict()["applicability_tier"],
                     pathologies=sorted({v["code"] for c in ledger.versions[:-1] for v in c.review["violations"]}),
                     prescriptions=deepcopy(changes["changes"]),observed_delta=changes["delta"],
                     baseline_badge=ledger.versions[0].report.badge,final_badge=report.badge,
                     baseline_mechanics=deepcopy(changes["before"]),verified_mechanics=deepcopy(changes["after"]),
                     design=deepcopy(card.skeleton.design),
                     rounds=ledger.rounds,evaluations=ledger.evaluations,skeleton_sha256=card.skeleton.skeleton_sha256,
                     receipt_sha256=receipt["receipt_sha256"],run_id=receipt["case_id"],engineering_release=False)
        if not any(e["receipt_sha256"]==entry["receipt_sha256"] for e in self._entries):
            self._entries.append(entry)
        return deepcopy(entry)

    def retrieve(self,contract,*,max_distance=.16):
        x = _features(contract)
        candidates = [(math.dist(x,e["features"]),e["receipt_sha256"],e) for e in self._entries
                      if e["contract_sha256"]!=contract.sha256 and e["tier"]==contract.to_dict()["applicability_tier"]]
        if not candidates:
            return None
        dist,_,entry = min(candidates)
        return dict(deepcopy(entry),distance=dist) if dist <=max_distance else None


class DeterministicFallbackTuner:
    """A finite neighbourhood in one review round. Always return the least
    penalized design or an explicit rejection, never relax constraints."""
    def proposals(self, current, locks, *, rebalance=False):
        a = current.report.whole_vehicle
        base = deepcopy(current.skeleton.design)
        base.update(dual_drive=True, plate_mm=max(5.,base["plate_mm"]))
        if a["f1_hz"]<3.15 or base.get("sway_bracing")=="portal_knees":
            base["sway_bracing"] = "combined"
        if base.get("sway_bracing")=="combined":
            # Bias stock towards the suspension and the closed floor box;
            # avoid a large mass penalty at the extremities.
            base["sections"].update(portal_frame=[150,150,12],vertical_web=[50,50,4],
                                    diag_web=[50,50,4],guardrail=[32,32,2.5])
        b,h,t = base["sections"]["upper_chord"]
        base["sections"]["upper_chord"] = [b,max(100,h),max(5,t)]
        trim = base["counterweight"]["mass_kg"]
        # Select the next 25 kg module for the least favourable tipping line.
        deficit = max(0.,1/max(.05,1+a["margins"]["kq"])-1)
        extra = 25*math.ceil((deficit*a["mass_kg"]+25)/25)
        delta = -1 if a["governing_side"]=="right" else 1
        gauge = current.skeleton.bridge_section_envelope["rail_gauge_mm"]
        base["counterweight"] = {"mass_kg":0.,"x_mm":0.}
        variants = [base]
        if rebalance:
            variants.insert(0,current.skeleton.design)
        for upper,lower in (([80,100,5],[90,90,5]),([90,100,5],[100,100,6]),
                            ([90,100,5],[120,100,6]),([100,100,6],[120,100,6])):
            sections = dict(base["sections"],upper_chord=upper,lower_chord=lower)
            variants.append(dict(base,sections=sections))
        if current.skeleton.bridge_section_envelope["obstacle_height_mm"]>2000 and "materials.tower" not in locks:
            # High barrier. Keep the trusses in steel and try lighter secondary
            # work above the wing. Re-screen the handrail with its own grade.
            for post in ([60,60,5],[60,60,3],[50,50,4]):
                sections = dict(base["sections"],tower=post,guardrail=[40,40,3])
                variants.append(dict(base,sections=sections,
                                     materials=dict(base["materials"],tower="6061-T6",guardrail="6061-T6")))
        if rebalance:
            for rail in ([35,35,3],[32,32,2.5]):
                variants.append(dict(base,sections=dict(base["sections"],guardrail=rail)))
        if a["margins"]["kq"]<.12 or trim:
            for mass,x in ((trim,0.),(trim+extra,0.),(extra,delta*gauge*.30),(extra+100.,0.)):
                variants.append(dict(base,counterweight=dict(mass_kg=mass,x_mm=x)))
        if a["margins"]["clearance"]<0 and "angle_deg" not in locks:
            variants.append(dict(base,angle_deg=max(base["angle_deg"]-2,30.)))
        # Only evaluate extra bogies when a rail is tight or sections have grown.
        n = base["wheel_count"]
        if n<8 and (a["margins"].get("wheel",1)<.15 or trim or base.get("sway_bracing")=="combined" or rebalance):
            variants += [dict(v,wheel_count=n+2) for v in variants]
            if a["margins"].get("wheel",1)<0 and n==4:
                variants.append(dict(base,wheel_count=8))
        seen = set()
        for v in variants:
            spec = _apply(v,locks)
            key = digest(spec)
            if key not in seen:
                seen.add(key)
                yield spec

    def choose(self,current,locks,evaluate,*,rebalance=False):
        best = None
        for spec in self.proposals(current,locks,rebalance=rebalance):
            try:
                candidate = evaluate(spec)
            except (ValueError, ValidationError) as exc:
                # A proposed angle/section can be outside the bridge envelope.
                # Only skip it for geometric reasons. Audit and evidence errors
                # must propagate and must never be interpreted as infeasibility.
                if not isinstance(exc,ValidationError) and str(exc) not in {
                        "static interference","invalid hollow section","angle outside the confirmed envelope"}:
                    raise
                continue
            if not candidate:
                continue
            r = candidate.report
            rank = (not candidate.passed,len(candidate.review["violations"]),
                    -min(0.,*r.whole_vehicle["margins"].values()),r.score,r.skeleton_sha256)
            if best is None or rank<best[0]:
                best = rank,candidate
        if best is None:
            raise ValueError("no geometrically admissible candidate under locks")
        return best[1]


def _compare(before, after):
    a, b = before.compact(),after.compact()
    delta = {k:b[k]-a[k] for k in a if type(a[k]) in (int,float)}
    left,right = before.skeleton.design, after.skeleton.design
    def flatten(s):
        return {**{k:v for k,v in s.items() if k not in ("materials","sections")},
                **{f"{k}.{g}":v for k in ("materials","sections") for g,v in s[k].items()}}
    l,r = flatten(left),flatten(right)
    return dict(before=a,after=b,delta=delta,
                changes={k:dict(before=l.get(k),after=r.get(k)) for k in sorted(l.keys()|r.keys()) if l.get(k)!=r.get(k)},
                engineering_release=False)


def _evaluate(ledger, critic, spec, version, actor, rationale, targets, pigp_model, initial=None):
    sk = build_skeleton(ledger.contract,spec)
    if initial is not None and initial.skeleton_sha256 != sk.skeleton_sha256:
        raise ValueError("wrong initial verification")
    report = initial or estimate_fast_diagnostics(sk,ledger.contract,pigp_model)
    review = critic.review(sk,report)
    card = DesignCard(version,sk,report,review,actor,rationale,targets)
    ledger.attempts.append(dict(version=version,skeleton_sha256=report.skeleton_sha256,actor=actor,
                                score=report.score,status=review["status"],badge=report.badge,
                                design=deepcopy(sk.design),objectives=report.objectives,
                                violations=[v["code"] for v in review["violations"]],engineering_release=False))
    return card


def solve_design(case_id, contract, receipt, *, seed=None, locked_specs=None, memory=None,
                 pigp_model=None, adapter=None, initial_report=None):
    """At most two structured proposals and one bounded deterministic search."""
    locks = _locks(locked_specs)
    critic = RedTeamCritic(contract,receipt,locks)
    ledger = DesignEvolutionLedger(case_id,contract,receipt,locks)
    architect = ArchitectAgent(adapter)
    tuner = DeterministicFallbackTuner()
    prior = memory.retrieve(contract) if memory is not None else None
    if prior:
        ledger.memory_hit = {k:prior[k] for k in ("case_id","receipt_sha256","distance")}
    current = _apply(design_spec(contract,seed),critic.locks)
    for i in range(2):
        label = "V"+str(i)
        prev = ledger.versions[-1] if ledger.versions else None
        try:
            p = architect.propose(contract,current,prev,prior,locks)
            if prev and digest(p["design"]) in {digest(v.skeleton.design) for v in ledger.versions}:
                raise StructuredOutputError("proposal cycle")
        except StructuredOutputError:
            if prev:
                break
            p = dict(design=current,rationale="提案无效，沿用合同基线并逐项复核",targets=["invalid_provider"])
        try:
            build_skeleton(contract,p["design"])
        except (ValueError,ValidationError):
            if prev:
                break
            p = dict(design=current,rationale="几何提案被拒，返回合同基线",targets=["geometry"])
        card = _evaluate(ledger,critic,p["design"],label,"ArchitectAgent",p["rationale"],
                         p["targets"],pigp_model,initial_report if i==0 else None)
        ledger.versions.append(card)
        current = card.skeleton.design
        if card.passed:
            return ledger
    prev = ledger.final
    target = [v["code"] for v in prev.review["violations"]]
    start = ledger.evaluations
    label = "V"+str(ledger.rounds)
    def evaluate(spec):
        return _evaluate(ledger,critic,spec,label,"DeterministicFallbackTuner",
                         "冻结硬锁，比较支撑、截面、轮组及配重，按违规数和七目标加权值择优",target,pigp_model)
    card = tuner.choose(prev,critic.locks,evaluate)
    card.evaluations = ledger.evaluations-start
    ledger.versions.append(card)
    return ledger


def lock_and_resolve(ledger: DesignEvolutionLedger, locked_specs, *, version=None,pigp_model=None):
    """Return a new ledger for a nominated card, preserving the original history."""
    old = ledger.final if version is None else next((c for c in ledger.versions if c.version==version),None)
    if not old:
        raise ValueError("unknown design version")
    locks = _locks(ledger.locked_specs)
    for k,v in _locks(locked_specs).items():
        if k in locks and v!=locks[k]:
            raise ValueError("cannot change a prior manual lock")
        locks[k]=v
    result = DesignEvolutionLedger(ledger.case_id,ledger.contract,ledger.receipt,locks)
    critic = RedTeamCritic(ledger.contract,ledger.receipt,locks)
    def evaluate(spec):
        return _evaluate(result,critic,spec,"V_lock","DeterministicFallbackTuner",
                         "工程师硬锁后重新分配其余构件，按原七项目标和整机约束选择",sorted(locks),pigp_model)
    initial = evaluate(_apply(old.skeleton.design,critic.locks))
    def reuse(spec):
        return initial if spec==initial.skeleton.design else evaluate(spec)
    card = DeterministicFallbackTuner().choose(initial,critic.locks,reuse,rebalance=True)
    card.evaluations = result.evaluations
    result.versions.append(card)
    result.comparison = _compare(old,card)
    return result


def attach_verification(ledger, report, *, original=None):
    """Keep the pre-solve screen and re-adjudicate the exact same candidate."""
    card = ledger.final
    if (report.badge!=VERIFIED or not report.receipt or report.skeleton_sha256!=card.skeleton.skeleton_sha256
            or report.contract_sha256!=ledger.contract.sha256):
        raise ValueError("unbound final verification")
    critic = RedTeamCritic(ledger.contract,ledger.receipt,ledger.locked_specs)
    verdict = critic.review(card.skeleton,report)
    card.prior_screen = dict(card.compact(),review=card.review)
    card.prior_screen.update(stress_hotspot=deepcopy(card.report.stress_hotspots[0]),
                             metric_badges=deepcopy(card.report.metric_badges))
    card.report,card.review = report,verdict
    for trial in ledger.attempts:
        if trial["skeleton_sha256"]==report.skeleton_sha256:
            trial["verification"] = dict(status=verdict["status"],badge=report.badge,
                                         receipt_sha256=report.receipt["receipt_sha256"],engineering_release=False)
    if original:
        ledger.comparison = _compare(original,card)
    return ledger
