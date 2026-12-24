"""Independent disk snapshots. Each store is sealed before atomic publication."""
from pathlib import Path
import math

from ... import live_llm_provider as ll
from ..ansys_compiler import seal, read, require, encode
from ..p2.residual_gp import ResidualGPStore
from .semantic_contract import DATA, obj

FIELDS = dict(span_m=30.,cantilever_ratio=.3,depth_to_span=.1,wind_pa=300.,
              obstacle_ratio=.1,rail_count=3.,wheel_limit_kn=30.)
PRODUCTION = DATA/"p3_production_memory"
TRAINING = DATA/"p3_train_memory"
COLD = DATA/"p3_cold_memory"
VALIDATION = DATA/"p3_validation_memory"


def vector(case):
    s,b = case.owner,case.bridge
    return obj(span_m=s.span_mm/1000,cantilever_ratio=(1-s.gauge_mm/s.span_mm)/2,
               depth_to_span=b.walkway_to_soffit_mm/s.span_mm,wind_pa=s.wind_pa,
               obstacle_ratio=case.obstacle/s.span_mm,rail_count=len(case.base.rail_positions_mm),
               wheel_limit_kn=s.wheel_kn)


def distance(a,b):
    return math.sqrt(sum(((a[k]-b[k])/scale)**2 for k,scale in FIELDS.items()))


class Memory:
    names = ("residual_gp_anchors.json","causal_skill_store.json","verified_case_graph.json")

    def __init__(self,folder,*,production=False,create=False):
        self.folder = Path(folder).absolute()
        require(self.folder.resolve()==self.folder and
                (production==(self.folder==PRODUCTION)) and PRODUCTION not in self.folder.parents,
                "store isolation")
        self.files = [self.folder/n for n in self.names]
        if not self.folder.exists():
            require(create,"missing memory")
            self.folder.mkdir(parents=True)
            self.gp = ResidualGPStore.load()
            self.skills,self.cases = {},{}
            self.save()
        else:
            require(all(f.is_file() and not f.is_symlink() and f.stat().st_nlink==1 for f in self.files),
                    "store missing, linked or redirected")
            self.gp = ResidualGPStore.load(self.files[0])
            self.skills,self.cases = [self.restore(p) for p in self.files[1:]]

    @staticmethod
    def restore(path):
        data = read(path)
        require(data["engineering_release"] is False and seal(data["rows"])==data["sha256"],"store seal")
        return data["rows"]

    def save(self):
        for path,data in zip(self.files,[self.gp.record()]+[obj(rows=d,sha256=seal(d))
                                                          for d in (self.skills,self.cases)]):
            require(path.resolve()==path and not path.is_symlink(),"store redirection")
            raw = encode(data)
            ll.check_public(raw)
            if not path.exists() or read(path)!=ll.strict_loads(raw.decode()):
                ll.write_atomic(path,raw)

    def admit(self,source,context,recipe,proof,*,negative=False):
        """Admission requires a checked trial and a reproducible comparator."""
        if proof.get("verified") is not True or proof.get("trial_sha256")!=seal(proof.get("trial")):
            return False
        trial = proof["trial"]
        if (not trial or trial.get("engineering_release") is not False or
                "spec" not in trial or seal(trial["spec"])!=trial.get("id") or
                not math.isfinite(trial.get("cv",math.nan)) or
                not all(math.isfinite(context.get(k,math.nan)) for k in FIELDS)):
            return False
        if not all(math.isfinite(proof[k]) for k in ("delta_hv","delta_mass_pct")):
            return False
        if negative:
            if trial["cv"]<=0 or not proof.get("failure"):
                return False
        elif (trial.get("cv")!=0 or trial.get("margin",0)<=0 or
              (proof["delta_hv"]<=0 and proof["delta_mass_pct"]>=0)):
            return False
        key = seal([source,recipe,negative])[:20]
        if key not in self.skills:
            self.skills[key] = obj(id=key,source=source,features=context,recipe=recipe,
                taboo=negative,failure=proof.get("failure"),delta_hv=proof["delta_hv"],
                delta_mass_pct=proof["delta_mass_pct"],evidence=proof["trial_sha256"],
                hits=0,wins=0,regressions=0,confidence=.5,status="active")
        return key

    def feedback(self,key,gain):
        skill = self.skills[key]
        require(skill["status"]!="archived" and math.isfinite(gain),"inactive or invalid observation")
        skill["hits"] += 1
        skill["wins"] += int(gain>1e-9)
        skill["regressions"] += int(gain< -1e-9)
        # Beta(1,1) with abstention for ties.
        p = (1+skill["wins"])/(2+skill["wins"]+skill["regressions"])
        skill.update(confidence=p,status="archived" if p<=.25 and skill["regressions"]>=2
                     else "promoted" if p>=.75 else "active")
        return p

    def retrieve(self,context,k=4):
        eligible = (s for s in self.skills.values() if s["status"]!="archived")
        return sorted(eligible,key=lambda s:(distance(context,s["features"])/s["confidence"],s["id"]))[:k]

    def complete(self,name,g,pair,report,ticket):
        require(report["buckling_pass"] and not ticket["pending"] and not report["error_count"]
                and not report["warning_count"] and seal(report)==ticket["audit_sha256"]
                and pair["native_audit_sha256"]==seal(report) and pair["graph_sha256"]==g.sha256
                and report["graph_sha256"]==g.sha256 and all(f["readback"] for f in ticket["files"]),
                "unverified native receipt")
        case = obj(graph_sha256=g.sha256,design=g.spec.to_dict(),receipt=ticket,anchor=seal(pair))
        if name in self.cases:
            require(seal(case)==seal(self.cases[name]),"changed verified case")
        else:
            self.gp.add(name,g,pair)
            self.cases[name] = case

