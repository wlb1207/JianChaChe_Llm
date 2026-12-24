"""One steady archive. All live decisions use already charged trials."""
from dataclasses import replace
from pathlib import Path
import numpy as np
from ..ansys_compiler import require, encode
from ..p2 import pareto_engine as pe
from ..p3 import chief_engineer_agent as old
from ..p3.semantic_contract import schema, enum, array, obj, ll
from ..p3.persistent_memory import Memory, vector
from ..p4.regime_gated_extrapolation import similarity_gate, regime, FOLDER

ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_stage_a_20261224")
WALKABLE_BRACE = ("bottom_x","k_plan","none")
OPS = old.OPS


def skills_for(name,case,policy):
    if policy=="cold":
        return []
    skills=[]
    for s in Memory(FOLDER).retrieve(vector(case)):
        if s["source"]==name or s["taboo"]:
            continue
        gate=similarity_gate(s["regime"],regime(case))
        if policy=="gated" and not gate["admit"]:
            continue
        rec=s["recipe"].copy()
        if rec["family"] not in old.allowed(case.owner):
            continue
        if rec["brace"] not in WALKABLE_BRACE:
            rec["brace"]="bottom_x"
        skills.append(obj(source=s["source"],recipe=rec,taboo=False,gate=gate,
                          prior_delta=s["delta_hv"],proof=s["evidence"]))
    return skills


def summary(t):
    r=t.row
    if not t.sens:
        return obj(error="no gradient")
    a=t.sens
    J=np.asarray(a.conflicts["jacobian"])
    ix=np.argsort(-abs(J[[0,1,6,7,8,9]]).max(axis=0))[:10]
    return obj(family=old.recipe(t.s)["family"],responses=r["py"],cv=r["cv"],
               axes=r["axes"],diagnostics=r["diagnostics"],margin=r["margin"],
               columns=["df1_K","df1_M","df2_K","df2_M","tip","mid","wheel","mass"],
               jacobian={a.parameters[i]:np.r_[a.stiffness_term[:2,i],a.mass_term[:2,i]][[0,2,1,3]].tolist()
                         +a.total[6:,i].tolist() for i in ix})


def decision(session,step,data,owner):
    arch=old.architecture(owner)
    arch["properties"]["brace"]=enum(*WALKABLE_BRACE)
    weights=schema(**{k:enum("1","2","3","4","5") for k in OPS})
    rule=(schema(concepts=array(arch,1,2),weights=weights) if not step else
          schema(action=enum("refine","jump"),target=arch,weights=weights))
    prompt=("Choose 1-2 mechanics-matched concepts and relative mutation priorities." if not step else
            "Refine winning family or jump to a different family given front and bottlenecks. "
            "For refine, specify deck/portal/bracing improvements. For jump use another family.")
    return session.ask("plan"+str(step),prompt+" Minimize mass, cost, wheel load, loss. Avoid 1.5-3 Hz. "
        "Use the Fox-Kapoor and adjoint derivatives. No safety or owner relaxation.",data,rule)


class Chief(old.OpenSearch):
    def __init__(self,case,seed,arm=3,skills=(),locked=False):
        super().__init__(case,seed,skills=skills,guided=arm>=2)
        self.n=16
        self.fixed=arm==0
        self.locked=locked
        self.case=case
        self.focus=[]
        self.inject=[]
        self.events=[]
        self.sink=None

    def emit(self,event,**data):
        require(event in old.EVENTS,"event")
        row=obj(event=event,data=data)
        ll.check_public(encode(row))
        self.events.append(row)
        if self.sink:
            self.sink(encode(row)+b"\n")

    def constrain(self,s):
        s=super().constrain(s)
        rails=tuple(round(x,7) for x in s.rail_positions_mm)
        def align(js):
            return tuple(dict(j,x_mm=round(float(j["x_mm"]),7)) for j in js if round(float(j["x_mm"]),7) in rails)
        s=replace(s,rail_positions_mm=rails,local_reinforcements=align(s.local_reinforcements),
                  counterweights=align(s.counterweights),horizontal_bracing=s.horizontal_bracing
                  if s.horizontal_bracing in WALKABLE_BRACE else "bottom_x")
        if self.locked:
            from ..p4.flagship_e2e import LOCK
            s=replace(s,sections={**s.sections,**LOCK},portal_style="vertical",deck_type="steel_grating")
        return s

    def apply_concept(self,s,d,refine=False):
        # Match each zone to the nearest available depth, preserving its sizing.
        if not refine:
            sec=s.sections.copy()
            family=d["family"]
            for k,p in sec.items():
                if k.split(".")[-1] not in pe.CHORDS:
                    continue
                fam={"rhs":"RHS","aero":"CHS","box":"BOX","i_section":"I",
                     "mixed":"CHS" if k.startswith("outer") else "RHS"}.get(family)
                if fam:
                    sec[k]=min((q for q in pe.HOLLOW if q.family==fam),
                               key=lambda q:abs((q.d or q.h)-(p.d or p.h)))
            rails=max(int(d["rails"]),3 if family=="continuous" else 2)
            stays=()
            if family=="stayed":
                stays=tuple(dict(side=k,arm_frac=.8,mast_height_mm=self.cap-390,
                    material="Q460C",profile=pe.Profile("CSOLID",d=32.),mode="tension_only")
                    for k in ("left","right"))
            s=replace(s,sections=sec,stays=stays,rail_positions_mm=tuple(
                np.linspace(-self.owner.gauge_mm/2,self.owner.gauge_mm/2,rails)))
        return replace(s,deck_type=d["deck"],portal_style=d["portal"],horizontal_bracing=d["brace"])

    def initial(self,i):
        s=pe.UnguidedNSGA2.initial(self,i)
        if self.fixed:
            return s
        s=replace(s,horizontal_bracing=WALKABLE_BRACE[i%3] if i%4 else "bottom_x")
        if 1<=i<=len(self.skills):
            self.warm_seeds+=1
            return self.apply_concept(s,self.skills[i-1])
        if i>=10 and self.focus:
            return self.apply_concept(s,self.focus[i%len(self.focus)])
        if i in (6,8,11,13,15):
            d=old.sample_recipe(self.owner,self.rng)
            d["brace"]=self.rng.choice(WALKABLE_BRACE)
            return self.apply_concept(s,d)
        return s

    def mutate(self,s,parent):
        trial=pe.UnguidedNSGA2.mutate(self,s,parent)
        if trial.horizontal_bracing not in WALKABLE_BRACE:
            trial=replace(trial,horizontal_bracing="bottom_x")
        return trial

    def trial(self,s):
        require(s.horizontal_bracing in WALKABLE_BRACE,"overhead crossing")
        return super().trial(s)

    def directed(self,t):
        self.count+=1
        a,s,r=t.sens,t.s,t.row
        d=r["diagnostics"]
        st,lt,wi,ba=[self.weights[k] for k in OPS]
        w=np.zeros(10)
        w[6:]=[st+wi*.4,st,ba+wi*.5+10*max(d["wheel_ratio"]-.85,0),lt]
        if d["min_contact_n"]<=0 or d["kq"]<1.5 or d["adhesion_reserve_n"]<0:
            w[9]=-ba
        f=np.asarray(r["py"][:6])
        for j in d["avoidance_modes"] or (1,):
            w[j-1]=(10 if d["avoidance_modes"] else .6)*st*(1 if f[j-1]>2.25 else -1)
        J=np.array(a.conflicts["jacobian"])
        J[:6]=-(a.stiffness_term+a.mass_term)*a.values/f[:,None]
        grad={}
        for key,v in zip(a.parameters,(w@J)/a.values):
            if "." not in key:
                continue
            k,u=key.rsplit(".",1)
            if k!="depth" and k not in s.sections:
                k=k.split(".")[-1]
            group=grad.setdefault(k,{})
            group[u]=group.get(u,0.)+v
        moves=[]
        for k,p in s.sections.items():
            for q in pe.STOCK[k.split(".")[-1]]:
                if q.family==p.family and p!=q and k in grad:
                    delta=sum(v*(getattr(q,u)-getattr(p,u)) for u,v in grad[k].items())
                    moves.append((delta,k,q))
        for k,v in grad.get("depth",{}).items():
            h=s.depth_profile_mm[k]
            h2=min(self.cap,max(1400,h+(-150 if v>0 else 150)))
            if h!=h2:
                moves.append(((h2-h)*v,"depth."+k,h2))
        if not moves:
            return self.size(s)
        _,k,q=self.rng.choice(sorted(moves,key=lambda x:x[0])[:5])
        if k.startswith("depth."):
            return replace(s,depth_profile_mm={**s.depth_profile_mm,k[6:]:q})
        return replace(s,sections={**s.sections,k:q})

    def run(self,budget=240,session=None,skills=(),sink=None):
        self.sink=sink
        pop,archive,ledger,trajectory,plans=[],{},[],[],[]
        seen=set()
        count=0
        first=None
        self.emit("thinking",budget=budget,seed=self.seed)
        def plan(step,p):
            jac=summary(p)
            self.emit("causal_graph" if not step else "conflict_probe",step=step,**jac)
            data=obj(brief=self.case.text(),skills=skills,current=jac,step=step,
                     front=[x.row["axes"][:4] for x in archive.values()])
            answer=decision(session,step,data,self.owner)
            plans.append(obj(step=step,data=data,answer=answer))
            self.weights={k:int(answer["weights"][k])+sum(q["op"]==k for q in self.skills) for k in OPS}
            if not step:
                self.focus=answer["concepts"]
                self.emit("hypothesis_plan",**answer)
            else:
                d=answer["target"].copy()
                refine=answer["action"]=="refine"
                winner=old.recipe(p.s)["family"]
                if not refine and d["family"]==winner:
                    other=[k for k in old.allowed(self.owner) if k!=winner]
                    if other:
                        d["family"]=self.rng.choice(other)
                    else:
                        refine=True
                self.inject=[(p,d,refine)]*(4 if refine else 6)
                self.emit("topology_jump",step=step,action="refine" if refine else "jump",
                          previous=winner,target=winner if refine else d["family"],count=len(self.inject))
        while len(ledger)<budget:
            if session and len(ledger) in (80,160):
                best=(archive[old.knee([p.row for p in archive.values()])["id"]] if archive else
                      min(pop,key=lambda t:t.row["cv"]))
                plan(len(ledger),best)
            batch=[]
            for i in range(min(self.n,budget-len(ledger))):
                inject=self.inject.pop() if self.inject else None
                for attempt in range(120):
                    if inject and attempt<12:
                        p,d,refine=inject
                        s=self.apply_concept(self.size(p.s) if attempt else p.s,d,refine)
                    elif not pop or attempt>15:
                        s=self.initial(i)
                    else:
                        s=pe.UnguidedNSGA2.child(self,pop)
                    s=self.constrain(s)
                    key=s.sha256
                    if key not in seen:
                        break
                else:
                    raise ValueError("search exhausted")
                seen.add(key)
                t=self.trial(s)
                batch.append(t)
                r=t.row
                ledger.append([key,r["cv"],r["axes"][:4],s.horizontal_bracing,r.get("error")])
                if not r["cv"]:
                    first=first or len(ledger)
                    count+=1
                    archive[key]=t
                if session and not plans and t.sens:
                    plan(0,t)
            pop=pe.select(pop+batch,self.n,self.ref)
            front=pe.envelope([p.row for p in archive.values()])
            archive={r["id"]:archive[r["id"]] for r in front}
            trajectory.append([len(ledger),float(pe.hv(front,self.ref)),count])
            self.emit("pareto_progress",point=trajectory[-1],elite=list(archive))
        winner=old.knee(front) if front else None
        self.emit("pareto_pick",winner=winner and winner["id"])
        self.emit("memory_update",sources=[s["source"] for s in skills],writeback=False)
        self.emit("credibility_badge",level="screening")
        self.emit("delivery_ready",feasible=count)
        return obj(ledger=ledger,front=front,count=count,first=first,trajectory=trajectory,
                   hv=trajectory[-1][1],directed=self.count,plans=plans,events=self.events,
                   warm_seeds=self.warm_seeds,receipts=session.receipts if session else [])
