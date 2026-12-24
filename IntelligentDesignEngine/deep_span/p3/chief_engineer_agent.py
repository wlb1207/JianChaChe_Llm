"""Open-space NSGA-II and stateless, budgeted supervisory search."""
from dataclasses import replace, asdict
import json
import numpy as np

from .. import build_graph, evaluate
from ..ansys_compiler import encode, seal, read, put, require
from ..p2 import pareto_engine as pe
from ..p2.residual_gp import features, ResidualGPStore
from .semantic_contract import Session, ROOT, schema, enum, array, obj, NUM, TEXT, ll
from .persistent_memory import vector

FAMILIES = ("rhs","aero","mixed","box","stayed","i_section","continuous")
OPS = ("stiffen","lighten","wind","balance")
BRACE = ("bottom_x","top_bottom_x","k_plan","none")
PORTALS = ("vertical","a_frame","portal_knees")
DECKS = ("steel_grating","aluminum_checkered","steel_checkered")
EVENTS = ("thinking","causal_graph","hypothesis_plan","pareto_progress","topology_jump",
          "conflict_probe","pareto_pick","memory_update","credibility_badge","delivery_ready")


def allowed(owner):
    return tuple(k for k in FAMILIES if (not owner.rhs_only or k in ("rhs","continuous"))
                 and (owner.hybrid or k not in ("box","stayed","i_section"))
                 and (owner.max_rails>=3 or k!="continuous"))


def recipe(s,op="balance"):
    profiles = {p.family for k,p in s.sections.items() if k.endswith("_chord")}
    family = ("stayed" if s.stays else "continuous" if len(s.rail_positions_mm)>2 else
              "box" if "BOX" in profiles else "i_section" if "I" in profiles else
              "aero" if profiles=={"CHS"} else "rhs" if profiles=={"RHS"} else "mixed")
    return obj(family=family,rails=len(s.rail_positions_mm),op=op,deck=s.deck_type,
               portal=s.portal_style,brace=s.horizontal_bracing)


def architecture(owner):
    return schema(family=enum(*allowed(owner)),rails=enum(*map(str,range(2,owner.max_rails+1))),
                  op=enum(*OPS),deck=enum(*(DECKS if owner.aluminum and not owner.q355_only
                                            else DECKS[::2])),portal=enum(*PORTALS),brace=enum(*BRACE))


def causal(case,s=None):
    try:
        graph = build_graph(case.bridge,s or case.base)
        r = evaluate(graph)
    except (ValueError,RuntimeError):
        if s is not None:
            raise
        graph = build_graph(case.bridge,replace(case.base,depth_profile_mm=1600.,stays=(),
                             portal_style="vertical",sections={},materials={},horizontal_bracing="bottom_x"))
        r = evaluate(graph)
    a = r.sensitivity
    j = a.conflicts
    moves = []
    for i in np.argsort(-abs(np.array(j["jacobian"])[0]))[:4]:
        moves.append([a.parameters[i],*np.round([a.stiffness_term[0,i],a.mass_term[0,i],
                        *a.total[6:,i]],6).tolist()])
    return obj(frequencies=r.frequencies.round(4).tolist(),flagged=list(r.diagnostics["avoidance_modes"]),
               contact_n=round(float(r.diagnostics["min_contact_n"])),adjoint=moves,
               conflicts=[list(t[:3]) for t in j["conflict_pairs"][:3]],
               levers=[list(t[:2]) for t in j["win_win"][:3]],graph_sha256=graph.sha256)


def sample_recipe(owner,rng):
    return obj(family=rng.choice(allowed(owner)),rails=rng.randint(2,owner.max_rails),
               op=rng.choice(OPS),portal=rng.choice(PORTALS),brace=rng.choice(BRACE),
               deck=rng.choice(DECKS))


class OpenSearch(pe.SensNSGA2):
    """One shared genotype and enforcement map for all arms of the experiment."""
    def __init__(self,case,seed,concept=None,skills=(),guided=True,start=None):
        super().__init__(case.bridge,case.base,seed,population=12)
        self.owner,self.concept,self.guided,self.start = case.owner,concept,guided,start
        self.skills = [x["recipe"] for x in skills if not x["taboo"]]
        self.avoid = {x["recipe"]["family"] for x in skills if x["taboo"]}
        self.weights = {k:1 for k in OPS}
        if concept:
            self.weights[concept["op"]] += 4
        for skill in self.skills:
            self.weights[skill["op"]] += 2
        self.attempts = 0
        self.warm_seeds = 0

    def constrain(self,s):
        o = self.owner
        sections = s.sections.copy()
        for key,p in sections.items():
            if ((o.rhs_only and p.family!="RHS") or
                    (not o.hybrid and p.family in ("BOX","I"))):
                sections[key] = min(pe.RHS,key=lambda q:abs(q.h-(p.d or p.h)))
        deck = s.deck_type
        if o.q355_only or not o.aluminum:
            if deck=="aluminum_checkered":
                deck = "steel_grating"
        mats = {k:v for k,v in s.materials.items() if not o.q355_only and
                (o.aluminum or v!="6061-T6")}
        stays = s.stays if o.hybrid and not o.rhs_only else ()
        if o.q355_only:
            stays = tuple(dict(st,material="Q355B") for st in stays)
        count = min(o.max_rails,len(s.rail_positions_mm))
        rails = tuple(map(float,np.linspace(-o.gauge_mm/2,o.gauge_mm/2,count)))
        return replace(s,rail_positions_mm=rails,materials=mats,sections=sections,stays=stays,
                       deck_type=deck,plate_mm=max(s.plate_mm,5 if deck=="aluminum_checkered" else 3.5),
                       wheel_count=max(2*count,s.wheel_count),wheel_limit_kn=o.wheel_kn,
                       work_wind_pa=o.wind_pa,rated_payload_kn=o.payload_kn,crossfall_pct=o.slope_pct)

    def architecture_move(self,s,d):
        c = self.rng.choice
        family = d["family"]
        count = max(int(d["rails"]),3 if family=="continuous" else 2)
        sec = s.sections.copy()
        for z in pe.ZONES:
            fam = {"box":"BOX","aero":"CHS","i_section":"I","rhs":"RHS"}.get(family)
            if fam in ("I","BOX") and z=="outer":
                fam = "RHS"
            if fam:
                options = [q for q in pe.HOLLOW if q.family==fam]
                q = c(options)
                for group in pe.CHORDS:
                    sec[z+"."+group] = q
        stays = ()
        depth = s.depth_profile_mm.copy()
        if family=="stayed":
            depth["shoulder"] = min(depth["shoulder"],self.cap-250)
            stays = tuple(dict(side=side,arm_frac=.8,mast_height_mm=self.cap-390,
                     material="Q460C",profile=pe.Profile("CSOLID",d=c([24.,32.,40.])),
                     mode="tension_only") for side in ("left","right"))
        if d["op"]=="stiffen":
            sec["portal_frame"] = c(pe.PORTAL[-3:])
        if d["op"]=="lighten":
            sec["tower"] = c(pe.CHS[3:5])
        if d["op"]=="wind":
            sec.update(guardrail=pe.CHS[0],diag_web=c(pe.CHS[3:6]))
        return replace(s,rail_positions_mm=tuple(np.linspace(-self.owner.gauge_mm/2,
                       self.owner.gauge_mm/2,count)),deck_type=d["deck"],portal_style=d["portal"],
                       horizontal_bracing=d["brace"],sections=sec,depth_profile_mm=depth,stays=stays)

    def initial(self,i):
        s = super().initial(i)
        d = sample_recipe(self.owner,self.rng)
        if not self.skills and not self.concept and i%3==0:
            # Include P2's mechanics-stratified sampler alongside unrestricted draws.
            return s
        if self.skills and i<len(self.skills):
            d = self.skills[i]
            self.warm_seeds += 1
        elif self.concept and self.rng.random()<.65:
            d = self.concept
        elif i%3==0:
            return s
        elif d["family"] in self.avoid:
            d = sample_recipe(self.owner,self.rng)
        if i==0 and self.start:
            s = self.start
            d = self.concept or d
        return self.architecture_move(s,d)

    def child(self,pop):
        if self.rng.random()<.16:
            a = min(self.rng.sample(pop,2),key=lambda p:p.order)
            return self.architecture_move(a.s,sample_recipe(self.owner,self.rng))
        return super().child(pop)

    def mutate(self,s,parent):
        if self.guided and self.rng.random()<.35:
            op = self.rng.choices(list(OPS),weights=list(self.weights.values()))[0]
            if op=="balance":
                return replace(s,wheel_count=12)
            if op=="wind":
                return replace(s,deck_type="steel_grating")
            if op=="stiffen":
                return replace(s,horizontal_bracing="top_bottom_x" if min(s.depth_profile_mm.values())>=2300
                               else "bottom_x",portal_style="vertical")
            return replace(s,materials={"tower":"6061-T6"},deck_type="aluminum_checkered")
        return super().mutate(s,parent)

    def trial(self,s):
        # Stale joint positions after a rail-count mutation do not define a graph.
        if any("x_mm" in j and round(float(j["x_mm"]),7) not in
               tuple(round(float(x),7) for x in s.rail_positions_mm) for j in s.local_reinforcements):
            return pe.Trial(s,obj(cv=1e6,axes=[1.e9]*7,error="stale joint after rail change"))
        if s.local_reinforcements:
            s = replace(s,local_reinforcements=tuple({**j,"x_mm":round(float(j["x_mm"]),7)}
                        if "x_mm" in j else j for j in s.local_reinforcements))
        t = super().trial(s)
        row = t.row
        if "error" not in row:
            o = self.owner
            for v,limit in zip(row["axes"],(o.mass_kg,o.cost_rmb)):
                if limit:
                    row["cv"] += max(0.,v/limit-1)
            row["cv"] += max(0.,(o.clearance_mm-row["diagnostics"]["clearance_mm"])/150)
        return t

    def search(self,budget,exclude=()):
        pop,front,trajectory,ids = [],[],[],[]
        seen = set(exclude)
        count,first,failed,best = 0,None,None,None
        while len(ids)<budget:
            batch = []
            for i in range(min(self.n,budget-len(ids))):
                for attempt in range(100):
                    s = self.initial(i) if not pop or attempt>8 else self.child(pop)
                    s = self.constrain(s)
                    key = s.sha256
                    if key not in seen:
                        break
                else:
                    raise RuntimeError("design space exhausted")
                seen.add(key)
                ids.append(key)
                t = self.trial(s)
                batch.append(t)
                if t.row["cv"]==0:
                    first = first or len(ids)
                    count += 1
                    front.append(t.row)
                elif "error" not in t.row:
                    if failed is None or failed["cv"]>t.row["cv"]:
                        failed = t.row
                if best is None or t.row["cv"]<best["cv"]:
                    best = t.row
            pop = pe.select(pop+batch,self.n,self.ref)
            front = pe.envelope(front)
            trajectory.append([len(ids),float(pe.hv(front,self.ref)),count])
        return obj(ids=ids,front=front,first=first,count=count,hv=trajectory[-1][1],
                   trajectory=trajectory,closest=failed or best,warm_seeds=self.warm_seeds,
                   weights=self.weights,directed=self.count)


class NoLlmPureOpenNSGA2(OpenSearch):
    def __init__(self,case,seed):
        super().__init__(case,seed,guided=False)


def knee(rows,preference=pe.PREF[-1]):
    picks = pe.project_preferences(rows)
    require(not any(x["inverted"] for x in picks.values()),"preference inversion")
    return next(x for x in rows if x["id"]==picks[preference]["id"])


def cached(folder,label,signature,fn,live):
    path = folder/(label+".json")
    digest = seal(signature)
    if live and not path.exists():
        path.parent.mkdir(parents=True,exist_ok=True)
        result = fn()
        put(path,obj(input_sha256=digest,result=result,sha256=seal(result)))
    data = read(path)
    require(data["input_sha256"]==digest and seal(data["result"])==data["sha256"],"cache mismatch "+label)
    return data["result"]


def merge(runs,case):
    rows,ids,trace = [],[],[[0,0.,0]]
    first,count = None,0
    for r in runs:
        if first is None and r["first"]:
            first = len(ids)+r["first"]
        ids.extend(r["ids"])
        count += r["count"]
        rows = pe.envelope(rows+r["front"])
        trace.append([len(ids),float(pe.hv(rows,pe.reference(case.bridge))),count])
    require(len(ids)==len(set(ids)),"repeated design within budget")
    return obj(hv=trace[-1][1],count=count,first=first,trajectory=trace,
               front=rows,ids=ids,budget=len(ids),winner=knee(rows,case.owner.preference) if rows else None)


def risk(gp,case,row):
    g = build_graph(case.bridge,pe.spec_from(row["spec"]))
    est = gp.predict(features(g,row["py"]))
    mid = np.asarray(row["py"][:2])*np.exp(est["delta_mean"][:2])
    lo,hi = [mid*np.exp(sign*est["half_log95"][:2]) for sign in (-1,1)]
    return obj(low=lo.tolist(),high=hi.tolist(),flag=bool(((lo<=3)&(hi>=1.5)).any()),
               wheel95_n=float(row["py"][8]*np.exp(est["delta_mean"][4]+est["half_log95"][4])))


def overview(result,case,gp):
    row = result["winner"]
    return obj(hv=round(result["hv"],7),feasible=result["count"],evals=len(result["ids"]),
               objectives=np.round(row["axes"][:4],4).tolist() if row else [],
               gp=risk(gp,case,row) if row else None)


def event(kind,**data):
    require(kind in EVENTS,"event")
    record = obj(type=kind,data=obj(**data))
    ll.check_public(encode(record))
    return record


def concept_plan(session,case,mechanics,skills,budget=120):
    item = architecture(case.owner)
    return session.ask("plan","As chief engineer allocate relative weights to 2 or 3 distinct mechanisms. "
        "rhs=rectangular chords, aero=round chords, mixed=zone sizing, box=hybrid, stayed=tension rods, "
        "continuous=interior rails. Respect owner and avoid taboos. Optimize feasible HV, mass, cost, wheel "
        "and comfort. Dominant frequencies must avoid 1.5 to 3 Hz. Adjoint columns are parameter, stiffness "
        "and mass terms for f1, tip, mid, wheel, mass. Use positive weights. No extra fields.",
        obj(brief=case.text(),soffit_mm=case.bridge.walkway_to_soffit_mm,mechanics=mechanics,
            skills=skills,budget=budget),schema(hypotheses=array(schema(design=item,weight=NUM),2,3)),
        lambda r: len({h["design"]["family"] for h in r["hypotheses"]})==len(r["hypotheses"]))


def allocate(plan,budget):
    weights = np.array([max(.01,float(p["weight"])) for p in plan])
    n = len(plan)
    require(budget>=n*4,"short budget")
    quotas = (budget-4*n)*weights/weights.sum()
    counts = quotas.astype(int)+4
    for j in np.argsort(-(quotas-np.floor(quotas)))[:budget-sum(counts)]:
        counts[j] += 1
    return list(map(int,counts))


def session_run(case,seed,session,memory=None,budget=240,stream=None,folder=None):
    """Stream public observations only. Each solver invocation is budgeted once."""
    events = []
    def emit(kind,**data):
        e = event(kind,**data)
        events.append(e)
        if stream:
            stream(encode(e)+b"\n")
    skills = memory.retrieve(vector(case)) if memory else []
    gp = memory.gp if memory else ResidualGPStore.load()
    case.owner.lock()
    emit("thinking",phase="mechanics",budget=budget,prior_turns=0)
    base = causal(case)
    emit("causal_graph",**{k:v for k,v in base.items() if k!="engineering_release"})
    plan = concept_plan(session,case,base,skills,budget//2)["hypotheses"]
    require(len({seal(h["design"]) for h in plan})==len(plan),"duplicate hypotheses")
    sizes = allocate(plan,budget//2)
    emit("hypothesis_plan",plan=plan,allocation=sizes,skills=[s["id"] for s in skills])
    runs,briefs,used = [],[],[]
    def run(idx,concept,total,start=None):
        engine = OpenSearch(case,seed+idx*101,concept,skills,start=start)
        fn = lambda:engine.search(total,used)
        sig = [case.record(),seed,idx,concept,skills,total,used,start.sha256 if start else None]
        result = cached(folder,session.prefix+"_"+str(idx),sig,fn,session.live) if folder else fn()
        require(len(result["ids"])==total,"evaluation budget")
        used.extend(result["ids"])
        runs.append(result)
        merged = merge([result],case)
        stats = overview(merged,case,gp)
        if not result["front"]:
            near = result["closest"]
            diag = near.get("diagnostics",{})
            stats.update(violation=round(near["cv"],5),flagged=diag.get("avoidance_modes",[]),
                         rejection=near.get("error",""),contact_n=round(float(diag.get("min_contact_n",0))))
        emit("pareto_progress",evals=len(used),summary=stats)
        return stats
    for i,(h,n) in enumerate(zip(plan,sizes)):
        briefs.append(obj(design=h["design"],index=str(i),stats=run(i,h["design"],n)))
    half = merge(runs,case)
    lead = half["winner"]
    bottleneck = causal(case,pe.spec_from(lead["spec"])) if lead else base
    emit("conflict_probe",results=briefs,mechanics=bottleneck)
    directive = session.ask("jump","Select one index to retain, prune the others. Propose a distinct "
        "mechanism to improve normalized HV under the original schedule. Inspect clearance, support contact, "
        "wheel and frequency risk. Use a different family than retained. Give only a short observed bottleneck.",
        obj(brief=case.text(),fronts=briefs,mechanics=bottleneck,skills=skills,remaining=budget-len(used)),
        schema(retain=enum(*[str(i) for i in range(len(plan))]),design=architecture(case.owner),bottleneck=TEXT),
        lambda r: plan[int(r["retain"])]["design"]["family"]!=r["design"]["family"])
    retained = int(directive["retain"])
    old = plan[retained]["design"]
    design = directive["design"]
    require(any(old[k]!=design[k] for k in ("family","brace","portal","rails","deck")),"no mechanism jump")
    emit("topology_jump",directive=directive,before=half["hv"])
    previous = runs[retained]["front"]
    start = pe.spec_from(knee(previous)["spec"]) if previous else None
    run(len(plan),design,budget-len(used),start)
    out = merge(runs,case)
    require(out["budget"]==budget,"budget mismatch")
    best = out["winner"]
    gate = risk(gp,case,best) if best else None
    picks = pe.project_preferences(out["front"]) if best else {}
    emit("pareto_pick",picks=picks,gate=gate)
    emit("memory_update",status="pending_verification",retrieved=len(skills))
    emit("credibility_badge",source="CALIBRATED_SURROGATE",native_required=True)
    emit("delivery_ready",feasible=bool(best),requires_approval=True)
    out.update(events=events,receipts=session.receipts,plan=plan,jump=directive,mid_hv=half["hv"],
               jump_gain=out["hv"]-half["hv"],gate=gate,preferences=picks,
               warm_seeds=sum(r["warm_seeds"] for r in runs),weights=runs[0]["weights"],
               witnesses=[r["closest"] for r in runs],first_front=runs[0]["front"],
               seed=seed,prior_turns=0)
    return out



def design_brief(brief,bridge,base,session,*,owner=None,seed=17,memory=None,budget=240,stream=None):
    """Intake and a complete independent search for an externally supplied envelope."""
    from .semantic_contract import intake, Contract
    from .blind_wide_bench import Brief
    receipt = intake(session,brief,owner,bridge)
    contract = Contract(**{k:v for k,v in receipt["contract"].items() if k!="engineering_release"})
    base = replace(base,work_wind_pa=contract.wind_pa,rated_payload_kn=contract.payload_kn,
                   wheel_limit_kn=contract.wheel_kn,crossfall_pct=contract.slope_pct,
                   rail_positions_mm=(-contract.gauge_mm/2,contract.gauge_mm/2))
    case = Brief(bridge,base,contract,bridge.obstacle_height_mm or 0.)
    result = session_run(case,seed,session,memory,budget,stream)
    return obj(intake=receipt,search=result)

