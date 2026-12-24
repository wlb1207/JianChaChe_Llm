"""Counterfactual owner schedules. No decision is applied to the original case."""
from dataclasses import replace
from ..ansys_compiler import require, seal
from ..p2 import pareto_engine as pe
from .semantic_contract import obj, schema, enum, array, TEXT
from .chief_engineer_agent import OpenSearch, knee, cached

ACTIONS = ("regauge","add_rail","allow_material","allow_topology_upgrade",
           "relax_mass_cap","relax_cost_cap","relax_wheel_cap")


def offer(case):
    o = case.owner
    lo,hi = max(case.bridge.bottom_segments_mm,key=lambda pair:pair[1]-pair[0])
    gauge = 2*min(abs(lo),abs(hi))-1000
    choices = {}
    if gauge>o.gauge_mm:
        choices["regauge"] = dict(gauge_mm=gauge)
    if o.max_rails==2:
        choices["add_rail"] = dict(max_rails=3)
    if o.q355_only or not o.aluminum:
        choices["allow_material"] = dict(q355_only=False,aluminum=True)
    if o.rhs_only or not o.hybrid:
        choices["allow_topology_upgrade"] = dict(rhs_only=False,hybrid=True)
    if o.mass_kg:
        choices["relax_mass_cap"] = dict(mass_kg=2*o.mass_kg)
    if o.cost_rmb:
        choices["relax_cost_cap"] = dict(cost_rmb=3*o.cost_rmb)
    if o.wheel_kn<33:
        choices["relax_wheel_cap"] = dict(wheel_kn=33.)
    return choices


def hypothetical(case,actions):
    menu = offer(case)
    require(set(actions)<=set(menu),"unavailable or safety relaxation")
    owner = replace(case.owner,**{k:v for a in actions for k,v in menu[a].items()})
    owner.lock()
    return replace(case,owner=owner)


def probe(case,actions=(),budget=48,seed=17,original=None):
    trial = hypothetical(case,actions)
    result = OpenSearch(trial,seed).search(budget)
    front = result["front"]
    selected = knee(front) if front else None
    nearest = result["closest"]
    row = selected or nearest
    axis = row["axes"] if "id" in row else None
    limits = trial.owner
    delta = None
    if original and axis and original["reference_axes"]:
        delta = [float(v-u) for v,u in zip(axis[:3],original["reference_axes"][:3])]
    out = obj(actions=sorted(actions),feasible=bool(front),count=result["count"],budget=budget,
        min_mass_kg=min((x["axes"][0] for x in front),default=None),
        min_cost_rmb=min((x["axes"][1] for x in front),default=None),
        min_wheel_kn=min((x["axes"][2] for x in front),default=None),
        best_hv=result["hv"],knee_summary=selected["axes"][:4] if selected else None,
        violation=0. if selected else nearest["cv"],reference_axes=axis[:3] if axis else None,
        delta_vs_original=delta,limits=limits.public(),requires_approval=True)
    return obj(envelope=out,winner=selected,search_sha256=seal(result))


def negotiate(case,session,*,folder=None,budget=48,max_rounds=4):
    original = case.owner.public()
    menu = offer(case)
    def run(actions,key,ref=None):
        fn = lambda:probe(case,actions,budget,original=ref)
        return cached(folder,session.prefix+"_"+key,[case.record(),actions,budget,ref],fn,
                      session.live) if folder else fn()
    first = run([],"base")
    options = []
    chosen = None
    for i in range(min(4,max_rounds)):
        result = session.ask("offers"+str(i),"Offer 2 or 3 distinct sets of proposed changes. "
            "All require fresh owner consent. No safety reductions. Include one broad feasibility "
            "test covering all binding caps, and cheaper narrower alternatives. Only action names.",
            obj(brief=case.text(),menu=menu,original=first["envelope"],
                tried=[x["envelope"] for x in options]),schema(options=array(
                array(enum(*menu),1,len(menu)),2,3)))
        for proposed in result["options"]:
            actions = sorted(set(proposed))
            if not any(x["envelope"]["actions"]==actions for x in options):
                options.append(run(actions,"option"+str(len(options)),first["envelope"]))
        available = [str(j) for j,x in enumerate(options) if x["winner"]]
        if len(available)>=2 or (available and i+1>=2):
            recommendation = session.ask("recommend","Select a feasible index. Compare cost, wheel and mass "
                "quantitatively and minimize changes. Use one short comparison with numbers, no approval.",
                obj(results=[dict(index=str(j),**x["envelope"]) for j,x in enumerate(options)]),
                schema(index=enum(*available),comparison=TEXT))
            chosen = int(recommendation["index"])
            break
    require(original==case.owner.public(),"owner mutated")
    return obj(original=first,options=options,rounds=i+1,selected=chosen,feasible=chosen is not None,
               comparison=recommendation["comparison"] if chosen is not None else "No feasible offer",
               receipts=session.receipts,requires_approval=True,approved=False)

