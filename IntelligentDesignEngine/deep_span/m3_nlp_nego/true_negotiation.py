"""Finite, auditable contract relaxation. No transition to authorized exists here."""
from decimal import Decimal, ROUND_CEILING
from dataclasses import replace

from .ledger import RUN, call, freeze, ll, request, require
from ..step2_intel import coop_chief_engine as engine
from ..step2_intel.bridge_suite_22 import BLIND_6

CASES = BLIND_6[3:5]
PENDING = "PENDING_HUMAN_AUTHORIZATION"
EMPTY = "NOT_FOUND_IN_CATALOG_AND_BUDGET"


def spec(c):
    mass = bool(c.fields["mass_cap"])
    return dict(H=dict(material="all_steel", portal="vertical" if mass else "any",
                       gates="stress arm bay modal bearing contact overturn walk rails".split()
                             + (["wheel"] if mass else [])),
                C=dict(key="mass" if mass else "wheel", unit="kg" if mass else "kN",
                       cap=c.fields["mass_cap"] or c.fields["wheel_kn"], weight=1,
                       authority="业主合同授权代表及桥梁承载复核负责人", named_signatory=None),
                P=["mass", "cost_proxy", "wheel_utilization", "arm+bay+stress"])


def allowed(c, code):
    arch, _, material = engine.FRAMES[code[0]][:3]
    locks = spec(c)["H"]
    return material == locks["material"] and locks["portal"] in ("any", arch)


def ceiling(n):
    return float(Decimal(str(n)).quantize(Decimal("0.01"), rounding=ROUND_CEILING))


def priced(row, contract):
    need = row["kg"] if contract["key"] == "mass" else row["peak"]
    delta = max(0, need-contract["cap"])
    return dict(need=need, cap=ceiling(max(need, contract["cap"])), delta=delta,
                loss=contract["weight"]*delta/contract["cap"])


def seeds(c):
    # Read genotypes only for search. Recompute every locked phenotype and all gates.
    rows, sources = {}, {}
    for i in range(3):
        path = engine.RUN / f"{c.name}_probe{i}.json"
        sources[path.name] = ll.sha(path.read_bytes())
        for r in engine.read(path)["rows"]:
            rows[tuple(r["code"])] = r
    return rows, sources


def solve_one(c, code, cap):
    v = engine.vehicle(c, code)
    require(allowed(c, code), "hard lock")
    g, walk, cost = engine.graph(v, c)
    key = "mass_cap" if c.fields["mass_cap"] else "wheel_kn"
    # The contractual limit changes only the gate, never the service loads.
    contract = replace(c, fields=dict(c.fields, **{key: cap}))
    a = engine.fs.linear(g)
    r = engine.assess(v, contract, g, walk, cost, a)
    return dict(id=r["id"], code=list(code), kg=r["axes"][0], peak=r["peak"],
                axes=r["axes"], violations=r["violations"], feasible=r["feasible"],
                stress=r["stress"], f1=r["frequencies"][0], critical=r["critical"],
                walk=r["walk"], cap=cap, beams=len(g["beams"]))


def minimum(c, rows):
    con = spec(c)["C"]
    valid = [r for r in rows if allowed(c, r["code"]) and
             set(r["violations"]) <= {con["key"]}]
    if not valid:
        return dict(status=EMPTY)
    r = min(valid, key=lambda x: (priced(x, con)["loss"], x["axes"][1], x["id"]))
    return dict(id=r["id"], code=r["code"], valid=len(valid), **priced(r, con))


def neighbors(c, elite, seen):
    for row in elite:
        for axis, stock in enumerate(engine.GAUGES, 1):
            code = row["code"]
            idx = stock.index(code[axis])
            for t in [idx-1, idx+1]:
                if 0 <= t < len(stock):
                    key = tuple([*code[:axis], stock[t], *code[axis+1:]])
                    if key not in seen and allowed(c, key):
                        seen.add(key)
                        yield key


def design_search(c):
    rows, sources = seeds(c)
    con = spec(c)["C"]
    locked = [solve_one(c, code, con["cap"]) for code in sorted(rows) if allowed(c, code)]
    bound = minimum(c, locked)
    require("cap" in bound, EMPTY)
    # Search at the smallest representable locked sample cap. Rerun incumbent too.
    cap = bound["cap"]
    seen = set(rows)
    fresh = [solve_one(c, tuple(bound["code"]), cap)]
    pool = locked
    batches = []
    for _ in range(3):
        safe = [r for r in pool if set(r["violations"]) <= {con["key"]}]
        elite = sorted(safe, key=lambda r: (priced(r, con)["loss"], r["axes"][3]))[:6]
        batch = list(neighbors(c, elite, seen))
        batches.append(len(batch))
        pool = [solve_one(c, k, cap) for k in batch]
        fresh.extend(pool)
        if not pool:
            break
    return dict(case=c.name, inputs=sources, locked=locked, fresh=fresh, batches=batches,
                engineering_release=False)


def archive_search(c):
    path = RUN / (c.name[:3]+".beam.json")
    if not path.exists():
        data = design_search(c)
        freeze(path, ll.encode(dict(data, seal=ll.digest(data))))
    return path


if __name__ == "__main__":
    for case in CASES:
        print(archive_search(case), flush=True)


def geometry(header=445):
    from ..elevation_v1.norm_compiler import NORM
    lo,hi=NORM.tread
    lower=max(lo,NORM.clear+header)
    return dict(H=dict(tread=[lo,hi],standing=NORM.clear,header=header),
                required_drop=lower,maximum_drop=hi,gap_mm=max(0,lower-hi),
                inequality="max(tread_min, standing + header) <= tread_max",
                status="PROVED_INFEASIBLE_UNDER_STATED_ASSUMPTIONS" if lower>hi else "INTERVAL_NONEMPTY",
                scope="Fixed soffit datum, simultaneous tread band and separate unobstructed standing envelope")


def verify_search(c, repeat=False):
    path=RUN/(c.name[:3]+".beam.json")
    data=ll.strict_loads(path.read_text("utf8"))
    seal=data.pop("seal")
    seeds_by_code,sources=seeds(c)
    require(data["case"]==c.name and ll.digest(data)==seal and sources==data["inputs"],"beam seal")
    pool,fresh=data["locked"],data["fresh"]
    require([tuple(r["code"]) for r in pool]==[k for k in sorted(seeds_by_code) if allowed(c,k)],"coverage")
    con=spec(c)["C"]
    bound=minimum(c,pool)
    seen=set(seeds_by_code)
    require(fresh[0]["id"]==bound["id"] and fresh[0]["feasible"],"incumbent")
    start=1
    prev=pool
    for size in data["batches"]:
        elite=sorted([r for r in prev if set(r["violations"])<={con["key"]}],
                     key=lambda r:(priced(r,con)["loss"],r["axes"][3]))[:6]
        batch=list(neighbors(c,elite,seen))
        prev=fresh[start:start+size]
        require(len(batch)==size and batch==[tuple(r["code"]) for r in prev],"adaptive proposals")
        start+=size
    require(start==len(fresh) and len(data["batches"])==3,"budget")
    for group,cap in [(pool,con["cap"]),(fresh,bound["cap"])]:
        for r in group:
            v=engine.vehicle(c,r["code"])
            require(allowed(c,r["code"]) and v.digest()==r["id"] and
                    r["cap"]==cap and r["feasible"]==bool(not r["violations"])
                    and (con["key"] in r["violations"])==(priced(r,con)["need"]>cap),"gate")
    front=sorted(engine.front(fresh),key=lambda r:priced(r,con)["need"])
    best=minimum(c,pool+fresh)
    if repeat:
        for r in [next(x for x in pool if x["id"]==bound["id"]),*front]:
            check=solve_one(c,tuple(r["code"]),r["cap"])
            require(engine.np.allclose(check["axes"],r["axes"],rtol=1e-9,atol=1e-9)
                    and check["violations"].keys()==r["violations"].keys(),"repeat")
    prior=[dict(r,kg=r["axes"][0]) for r in seeds_by_code.values()
           if set(r["violations"])<={con["key"]}]
    early=min(prior,key=lambda r:priced(r,con)["need"])
    if repeat and not allowed(c,early["code"]):
        trial=engine.eval_design(engine.vehicle(c,early["code"]),c)
        require(set(trial["violations"])=={con["key"]} and
                engine.np.allclose(trial["axes"],early["axes"],rtol=1e-9),"before lock witness")
    require(not any(r["feasible"] for r in pool),"original cap")
    options=[]
    for r in [front[0],front[len(front)//2],front[-1]]:
        v=engine.vehicle(c,r["code"])
        options.append(dict(candidate=r["id"][:12], cap=priced(r,con)["cap"],
            sections={k:list(getattr(v,k)) for k in engine.ATTR},
            proxy_cost=round(r["axes"][1],2),performance_loss=round(r["axes"][3],6)))
    return dict(case=c.name,contract=spec(c),beam_seal=seal,sources=sources,
        before_lock=dict(code=early["code"],allowed=allowed(c,early["code"]),**priced(early,con)),
        initial_status=EMPTY,locked_count=len(pool),minimum_locked=bound,
        resolve_cap=bound["cap"],recomputed_incumbent=1,new_candidates=len(fresh)-1,
        feasible=sum(r["feasible"] for r in fresh),batches=data["batches"],pareto=front,
        expanded_minimum=best,options=options,status=PENDING,engineering_release=False)


def briefing(result,live=False):
    sys=("研究候选协商，未获任何授权。只返回JSON，status必须为PENDING_HUMAN_AUTHORIZATION，"
         "options数组逐案列candidate原编号、delta数值（备选上限减原合同值）、unit、affected_members非空英文构件名数组、"
         "approver原权限角色、tradeoff中文分析。说明权衡而不代签，不改动安全门槛。")
    fact=dict(contract=result["contract"],options=result["options"])
    out,row=call(result["case"][:3],request(sys,[ll.encode(fact).decode()]),live)
    con=fact["contract"]["C"]
    require(out["status"]==PENDING and len(out["options"])==len(fact["options"]),"status")
    require({o["candidate"] for o in out["options"]}=={o["candidate"] for o in fact["options"]},"IDs")
    for r in out["options"]:
        cap=next(o["cap"] for o in fact["options"] if o["candidate"]==r["candidate"])
        require(abs(r["delta"]-(cap-con["cap"]))<1e-6 and r["unit"]==con["unit"]
                and r["approver"]==con["authority"] and r["affected_members"] and r["tradeoff"],"brief")
    return dict(result,brief=out,receipt=row["seal"])


def evaluate(live=False,repeat=False):
    return dict(contracts=[briefing(verify_search(c,repeat),live) for c in CASES],
                fixed_header=geometry(),redesign=geometric_brief(live),engineering_release=False)


def geometric_brief(live=False):
    proof=geometry()
    # H cannot be priced away. Redesigns leave the fixed-header problem.
    alternatives=[dict(candidate=f"GEOM-{h}",header_mm=h,drop_mm=t)
                  for h,t in [(380,2180),(400,2200)]]
    message=dict(fixed=proof["H"],redesigns=alternatives,authority="设计总工与业主接口授权代表")
    sys=("仅返回JSON。研究几何可行性，不得放宽安全要求、代签或声称工程通过。给出原固定构型缺口gap_mm数值。"
         "另列新构型options数组，每项含candidate、delta_mm（新横梁下缘深度减原深度）、affected_members构件数组、"
         "approver原权限角色、tradeoff。总状态status为PENDING_HUMAN_AUTHORIZATION。")
    obj,row=call("geometry",request(sys,[ll.encode(message).decode()]),live)
    require(obj["status"]==PENDING and obj["gap_mm"]==proof["gap_mm"],"geometry")
    require(len(obj["options"])==len(alternatives),"redesigns")
    for case in alternatives:
        proposal=next(o for o in obj["options"] if o["candidate"]==case["candidate"])
        require(proposal["delta_mm"]==case["header_mm"]-proof["H"]["header"]
                and proposal["approver"]==message["authority"] and proposal["affected_members"]
                and proposal["tradeoff"],"redesign")
    return dict(brief=obj,inputs=message,seal=row["seal"])


def reproduce():
    """Optional full replay rather than the default witness and Pareto recomputation."""
    for c in CASES:
        actual=design_search(c)
        original=ll.strict_loads((RUN/(c.name[:3]+".beam.json")).read_text("utf8"))
        for group in ("locked","fresh"):
            require(len(original[group])==len(actual[group]),"cardinality")
            for a,b in zip(original[group],actual[group]):
                require(a["id"]==b["id"] and set(a["violations"])==set(b["violations"]) and
                        engine.np.allclose(a["axes"],b["axes"],rtol=1e-9,atol=1e-9),"replay failed")
        print(c.name,len(actual["locked"])+len(actual["fresh"]),"PASS",flush=True)
