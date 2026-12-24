"""Paired budgets and replay. Frozen controls use the same owner map and archive."""
import os
from concurrent.futures import ProcessPoolExecutor,as_completed
import numpy as np
from .chief_v2 import Chief, ROOT, skills_for, decision, WALKABLE_BRACE
from ..ansys_compiler import require, seal, read, put, encode
from ..p3.semantic_contract import obj, Session, intake
from ..p3.blind_wide_bench import grid,ALL
from ..p3 import chief_engineer_agent as old
from ..p4.causal_ablation import IDS,SEEDS,BUDGET,PAIRS,paired,pe
from ..p4.flagship_e2e import FLAGSHIP_34M, l3

ARMS=("FixedTemplate","NoLLM_Unguided","NoLLM_SensNSGA2","LLM_Bilevel_Chief_V2")
POLICIES=("cold","ungated","gated")
GRID={f"phase_{n}_{int(round(100*r))}":q for n,r,q in grid()}
CACHE=ROOT/"search"


class PhaseSearch(Chief):
    """Span independent tapered seeds in addition to the open sampler."""
    def initial(self,i):
        from dataclasses import replace
        s=super().initial(i)
        if i<8:
            return s
        sec=dict(s.sections,portal_frame=pe.PORTAL[6],transverse_tie=pe.TIES[int(i>=12)],
                 tower=pe.RHS[5],vertical_web=pe.RHS[6 if i>=12 else 4],
                 diag_web=pe.CHS[4],plan=pe.RHS[3])
        for k in sec:
            if k.endswith("_chord"):
                sec[k]=pe.RHS[(5,7,10,12,7,10,11,13)[i-8]]
        panels=self.base.segment_topology
        if i>=12:
            panels={k:(v[0],"x_brace") for k,v in panels.items()}
        return replace(s,sections=sec,segment_topology=panels,
            depth_profile_mm=dict(mid=2600,shoulder=2800,tip_left=1750,tip_right=1750),
            horizontal_bracing="bottom_x",portal_style="vertical",deck_type="aluminum_checkered",
            car_width_mm=2500 if i<12 else 2800,materials={"tower":"6061-T6"},
            rail_positions_mm=self.base.rail_positions_mm,stays=())


def compute(tag,case,arm,seed,policy,budget,live,locked=False,online=False):
    skills=skills_for(tag.split("__")[0],case,policy)
    session=Session(tag,live,ROOT) if online else None
    def run():
        stream=ROOT/"events"
        stream.mkdir(exist_ok=True)
        with (stream/(tag+".ndjson")).open("wb",buffering=0) as out:
            engine=PhaseSearch if tag.startswith("taper_") else Chief
            return engine(case,seed,arm,skills,locked).run(budget,session,skills,out.write)
    key=[case.record(),arm,seed,skills,budget,locked,online]
    r=old.cached(CACHE,tag,key,run,live)
    require((ROOT/"events"/(tag+".ndjson")).read_bytes()==b"".join(
        encode(e)+b"\n" for e in r["events"]),"event stream")
    if online:
        check=Session(tag,False,ROOT)
        require([j["step"] for j in r["plans"]]==[0,80,160],"schedule")
        for j in r["plans"]:
            require(decision(check,j["step"],j["data"],case.owner)==j["answer"],"SSE mismatch")
        require(check.receipts==r["receipts"],"provider audit")
    ledger=r["ledger"]
    require(len(ledger)==len({j[0] for j in ledger})==budget and all(
        j[3] in WALKABLE_BRACE for j in ledger),"budget/brace")
    rows=[dict(id=j[0],axes=j[2]) for j in ledger if j[1]==0]
    require(len(rows)==r["count"] and {x["id"] for x in pe.envelope(rows)}==
            {x["id"] for x in r["front"]},"archive")
    require(abs(r["hv"]-pe.hv(r["front"],pe.reference(case.bridge)))<1e-12 and
            min(np.diff([0]+[p[1] for p in r["trajectory"]]))>=-1.e-12,"HV")
    for i,(step,value,total) in enumerate(r["trajectory"]):
        feasible=[dict(id=x[0],axes=x[2]) for x in ledger[:step] if not x[1]]
        require(total==len(feasible) and step==min((i+1)*16,budget),"progress")
        if step in (80,160,budget):
            require(abs(value-pe.hv(pe.envelope(feasible),pe.reference(case.bridge)))<1.e-12,"checkpoint HV")
    require(r["trajectory"][-1][0]==budget and r["trajectory"][-1][1]==r["hv"],"final progress")
    return r


def tasks():
    for seed in SEEDS:
        for arm in (3,2,1,0):
            for name in IDS:
                yield name,arm,seed,"gated" if arm==3 else "cold",BUDGET,arm==3
    for name in GRID:
        yield name,2,17,"cold",144,False
    for name in GRID:
        yield "taper_"+name,2,17,"cold",144,False
    for pol in POLICIES:
        for name in IDS:
            yield name,2,17,pol,BUDGET,False


def job(task,live):
    name,arm,seed,policy,budget,online=task
    tag=f"{name}__{arm}_{seed}_{policy}"
    q=GRID.get(name.removeprefix("taper_")) or ALL[name]
    r=compute(tag,q,arm,seed,policy,budget,live,online=online)
    winner=old.knee(r["front"]) if r["front"] else None
    return obj(tag=tag,name=name,arm=ARMS[arm],seed=seed,policy=policy,hv=r["hv"],count=r["count"],
        budget=budget,first=r["first"],rate=r["count"]/budget,nd=len(r["front"]),
        streams=len(r["receipts"]),tokens=sum(s["tokens"] or 0 for s in r["receipts"]),
        invalid=sum(x[-1] is not None for x in r["ledger"]),warm=r["warm_seeds"],
        trajectory=r["trajectory"],recipe=old.recipe(pe.spec_from(winner["spec"])) if winner else None,
        sha256=seal(r))


def launch():
    for var in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"):
        os.environ[var]="1"
    failed=[]
    with ProcessPoolExecutor(max_workers=7) as pool:
        fs={pool.submit(job,k,True):k for k in tasks()}
        for f in as_completed(fs):
            try:
                r=f.result()
                print(r["tag"],r["hv"],r["nd"],r["count"],flush=True)
            except Exception as ex:
                failed.append(fs[f])
                print(fs[f],type(ex).__name__,str(ex)[:95],flush=True)
    require(not failed,"incomplete "+str(len(failed)))


def flagship(live):
    from ..p3.semantic_contract import schema,enum,TEXT
    q=FLAGSHIP_34M
    session=Session("wall_A_flagship",live,ROOT)
    contract=intake(session,q.text(),q.owner,q.bridge)
    proposals=[[],["allow_topology_upgrade"],["relax_wheel_cap"],
               ["relax_wheel_cap","allow_topology_upgrade"]]
    options=[]
    for j,actions in enumerate(proposals):
        v=l3.hypothetical(q,actions)
        r=compute("wall_probe_"+str(j),v,2,17,"cold",144,live)
        options.append(obj(actions=actions,hv=r["hv"],count=r["count"],min_cv=min(x[1] for x in r["ledger"]),
            axes=[x["axes"][:4] for x in r["front"]],proof=seal(r)))
    indices=[str(j) for j,r in enumerate(options) if r["count"]]
    require(indices,"no negotiated proposal")
    advice=session.ask("negotiation","Compare alternatives on the Pareto front. Recommend a feasible index with minimal change. No approval.",
        obj(options=options,menu=l3.offer(q)),schema(index=enum(*indices),comparison=TEXT))
    # Only the two-rail, 33 kN manufacturing envelope is studied. Approval remains pending.
    case=l3.hypothetical(q,proposals[-1])
    before,after=[compute("FLAGSHIP_34M__"+tag,case,3,17,"gated",960,live,locked,True)
                  for tag,locked in (("open",False),("locked",True))]
    picks=pe.project_preferences(before["front"])
    return obj(contract=contract,options=options,advice=advice,receipts=session.receipts,
        studied_actions=proposals[-1],approved=False,requires_approval=True,
        front=before["front"],locked=after["front"],preferences=picks,
        trajectories=[before["trajectory"],after["trajectory"]],hv_before=before["hv"],
        hv_after=after["hv"],proof=[seal(before),seal(after)])


def counts(dx):
    a=np.asarray(dx)
    return [int((a>0).sum()),int((a==0).sum()),int((a<0).sum())]


def results():
    rows=[job(k,False) for k in tasks()]
    ablation=rows[:72]
    arms={}
    for arm in ARMS:
        armrows=[r for r in ablation if r["arm"]==arm]
        bybridge={}
        for name in IDS:
            a=[r for r in armrows if r["name"]==name]
            require([r["seed"] for r in a]==list(SEEDS),"unpaired")
            bybridge[name]=obj(hv=np.mean([r["hv"] for r in a]),rate=np.mean([r["rate"] for r in a]),
                successes=sum(r["count"]>0 for r in a))
        arms[arm]=obj(hv=np.mean([r["hv"] for r in armrows]),count=sum(r["count"] for r in armrows),
            successes=sum(r["count"]>0 for r in armrows),invalid=sum(r["invalid"] for r in armrows),
            rate=np.mean([r["rate"] for r in armrows]),bybridge=bybridge)
    tests=[]
    for a,b in PAIRS:
        def vector(i):
            return np.array([r["hv"] for r in ablation if r["arm"]==ARMS[i]])
        diff=vector(a)-vector(b)
        tests.append(obj(a=a,b=b,paired=paired(diff),wtl=counts(diff),
            bridge_paired=paired(diff.reshape(3,6).mean(0)),bybridge={n:counts(v)
            for n,v in zip(IDS,diff.reshape(3,6).T)}))
    transfer=[]
    for pol in POLICIES:
        a=[r for r in rows[-18:] if r["policy"]==pol]
        y=np.array([r["hv"] for r in a])
        if pol=="cold":
            base=y
        transfer.append(obj(policy=pol,values=y,mean=y.mean(),delta=(y-base).mean(),wtl=counts(y-base),
            paired=paired(y-base),warm=sum(r["warm"] for r in a)))
    return obj(ablation=ablation,arms=arms,tests=tests,pilot=rows[72:99],phase=rows[99:126],
               memory=rows[-18:],transfer=transfer,streams=sum(r["streams"] for r in rows),
               tokens=sum(r["tokens"] for r in rows))


if __name__=="__main__":
    launch()
