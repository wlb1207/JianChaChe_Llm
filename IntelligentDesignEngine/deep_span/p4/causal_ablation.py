"""Paired P4 experiment. Pair on bridge and seed, never pool fronts for inference."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from dataclasses import replace
import os
import numpy as np
from scipy.stats import rankdata

from ..ansys_compiler import require, seal, read, put, prior
from ..p2 import pareto_engine as pe
from ..p3 import chief_engineer_agent as chief
from ..p3.blind_wide_bench import ALL
from ..p3.semantic_contract import Session, obj

ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_p4_20261223")
CACHE = ROOT/"search"
IDS = ("DS_24_WIND_CHS","H_WIDE_28","DS_32_STAYED_VAR","DS_36_BOX_TRUSS",
       "H_WIDE_38","DS_44_MULTIRAIL")
ARMS = ("FixedTemplate","NoLLM_Unguided","NoLLM_SensNSGA2","LLM_Bilevel_Chief")
SEEDS = (0,1,2)
BUDGET = 240
PAIRS = ((3,0),(3,1),(3,2),(2,1))


class Fixed(pe.FixedTemplateBaseline):
    search = chief.OpenSearch.search
    warm_seeds = 0
    weights = {}


class Search(chief.OpenSearch):
    """Canonicalize rail and attachment coordinates before counting distinct trials."""
    def constrain(self,s):
        s = super().constrain(s)
        rails = tuple(round(x,7) for x in s.rail_positions_mm)
        joints = tuple(dict(j,x_mm=round(j["x_mm"],7)) if "x_mm" in j else j
                       for j in s.local_reinforcements)
        return replace(s,rail_positions_mm=rails,local_reinforcements=joints)


def memo(tag,inputs,fn,live):
    return chief.cached(CACHE,tag,inputs,fn,live)


def parallel(fn,keys,live):
    if not live:
        return {k:fn(k,False) for k in keys}
    for var in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","OMP_NUM_THREADS"):
        os.environ[var] = "1"
    output,failed = {},[]
    with ProcessPoolExecutor(max_workers=7) as pool:
        tasks = {pool.submit(fn,k,True):k for k in keys}
        for f in as_completed(tasks):
            k = tasks[f]
            try:
                output[k] = f.result()
                print(k,"done",flush=True)
            except Exception as ex:
                print(k,type(ex).__name__,str(ex)[:92],flush=True)
                failed.append(k)
    require(not failed,"incomplete tasks "+str(failed))
    return output


def paired(values):
    """Two-sided exact randomization of mean and signed-rank sum.
    Drop zero differences only for ranks. Midranks, including tied magnitudes.
    """
    x = np.asarray(values,dtype=float)
    n = len(x)
    require(0<n<=20 and np.isfinite(x).all(),"invalid paired differences")
    ranks = np.zeros(n)
    ranks[x!=0] = rankdata(abs(x[x!=0]))
    target = abs(float(x.sum()))
    rank_target = abs(float(np.sign(x)@ranks))
    left,right = np.zeros(1),np.zeros(1)
    for v,r in zip(x,ranks):
        left = np.r_[left+v,left-v]
        right = np.r_[right+r,right-r]
    return obj(n=n,flips=2**n,nonzero=int(np.count_nonzero(x)),mean=float(np.mean(x)),
               median=float(np.median(x)),wins=int(sum(x>0)),
               permutation=float(np.mean(abs(left)>=target-1.e-13)),
               wilcoxon=float(np.mean(abs(right)>=rank_target)),
               signed_rank=float((ranks.sum()-rank_target)/2))


def validate_run(r,case):
    require(len(set(r["ids"]))==len(r["ids"])==BUDGET,"distinct budget")
    require(abs(pe.hv(r["front"],pe.reference(case.bridge))-r["hv"])<1e-12
            and all(x["cv"]==0 and x["id"] in r["ids"] for x in r["front"]),"front audit")
    return obj(hv=r["hv"],feasible=r["count"],rate=r["count"]/BUDGET,
               first=r["first"],budget=len(r["ids"]),digest=seal(r))


def baseline(key,live):
    name,i,seed = key
    case = ALL[name]
    engine = Fixed(case.bridge,case.base,seed,population=12) if i==0 else Search(case,seed,guided=i==2)
    r = memo(f"{name}_{i}_{seed}",[case.record(),ARMS[i],seed,BUDGET],
             lambda:engine.search(BUDGET),live)
    require(i==2 or not r["directed"],"unexpected sensitivity")
    return validate_run(r,case)


def guided(name,live):
    case = ALL[name]
    session = Session("cold_P4_"+name,live,ROOT)
    plan = chief.concept_plan(session,case,chief.causal(case),[])["hypotheses"]
    budgets = chief.allocate(plan,120)
    runs = {}
    for seed in SEEDS:
        used,parts = [],[]
        def launch(i,design,n,start=None):
            engine = Search(case,seed+101*i,design,start=start)
            r = memo(f"{name}_3_{seed}_{i}",[case.record(),seed,design,n,used,
                     start.sha256 if start else None],lambda:engine.search(n,used),live)
            used.extend(r["ids"])
            parts.append(r)
        for i,hypothesis in enumerate(plan):
            launch(i,hypothesis["design"],budgets[i])
        half = chief.merge(parts,case)
        if seed==0:
            from ..p2.residual_gp import ResidualGPStore
            from ..p3.semantic_contract import schema,enum
            gp = ResidualGPStore.load()
            choices = [obj(index=str(i),design=plan[i]["design"],
                result=chief.overview(chief.merge([r],case),case,gp)) for i,r in enumerate(parts)]
            state = chief.causal(case,pe.spec_from(half["winner"]["spec"])) if half["winner"] else chief.causal(case)
            jump = session.ask("jump","Retain one parent. For the last 120 trials change its family. "
              "Respect the support envelope and avoid the 1.5-3 Hz band. Target high feasible HV.",
              obj(brief=case.text(),hypotheses=choices,active_mechanics=state),
              schema(retain=enum(*(str(i) for i in range(len(parts)))),design=chief.architecture(case.owner)),
              lambda r: r["design"]["family"]!=plan[int(r["retain"])]["design"]["family"])
        source = parts[int(jump["retain"])]["front"]
        launch(len(parts),jump["design"],120,pe.spec_from(chief.knee(source)["spec"]) if source else None)
        full = chief.merge(parts,case)
        runs[seed] = dict(validate_run(full,case),mid_hv=half["hv"],gain=full["hv"]-half["hv"])
    return obj(plan=plan,allocation=budgets,jump=jump,representative=0,runs=runs,receipts=session.receipts)


def ablate(live):
    keys = [(name,i,s) for s in SEEDS for name in IDS for i in range(3)]
    raw = parallel(baseline,keys,live)
    supervised = parallel(guided,IDS,live)
    rows = {}
    for name in IDS:
        rows[name] = {}
        for i,arm in enumerate(ARMS):
            samples = [raw[name,i,s] if i!=3 else supervised[name]["runs"][s] for s in SEEDS]
            rows[name][arm] = obj(samples=samples,hv=np.mean([r["hv"] for r in samples]),
                                  rate=np.mean([r["rate"] for r in samples]))
    tests = {}
    for i,j in PAIRS:
        a,b = ARMS[i],ARMS[j]
        dif = np.array([[rows[n][a]["samples"][k]["hv"]-rows[n][b]["samples"][k]["hv"]
                         for k in range(len(SEEDS))] for n in IDS])
        tests[f"{i+1}-{j+1}"] = obj(run=paired(dif.ravel()),bridge=paired(dif.mean(1)))
    return obj(arms=ARMS,seeds=SEEDS,rows=rows,supervision=supervised,tests=tests)

