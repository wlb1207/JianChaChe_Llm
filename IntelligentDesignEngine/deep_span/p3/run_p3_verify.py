"""Isolated P3 research campaign and sealed no-network replay."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import hashlib
import os
import sys
import json

if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    __package__ = "IntelligentDesignEngine.deep_span.p3"

import numpy as np
from ..ansys_compiler import REPO, DOCS, read, require, encode, put, seal
from .. import ansys_compiler as ac, build_graph, evaluate
from ..p2 import run_p2_verify as p2, pareto_engine as pe
from ..p2.residual_gp import ResidualGPStore, native_constraints
from .semantic_contract import ROOT, DATA, Session, obj
from .persistent_memory import Memory, TRAINING, COLD, VALIDATION, vector
from .blind_wide_bench import ALL, TRAIN, BLIND, WALL, freeze, parse, grid
from .chief_engineer_agent import OpenSearch, NoLlmPureOpenNSGA2, cached, session_run, recipe

CACHE = ROOT/"search"
EVIDENCE = DOCS/"deep_span_p3_evidence.json"
P2 = "373b2533ca294b78822775bd69361b768d5e41952dfad74e4eb1fd92b526506d"
A = [(n,seed) for n in TRAIN for seed in ((17,) if n=="DS_16_MOTHER" else (17,41))]


def one(key,live):
    mode,name,seed = key
    tag = mode+"_"+name+"_"+str(seed)
    if mode=="phase":
        span,ratio,case = list(grid())[seed]
        runs = [cached(CACHE,tag+("_"+str(k) if k!=17 else ""),
                       [case.record(),seed,48] if k==17 else [case.record(),seed,48,k],
                       lambda:OpenSearch(case,k).search(48),live) for k in (17,41,83)]
        front = pe.envelope([x for r in runs for x in r["front"]])
        winner = pe.spec_from(pe_knee(dict(front=front))["spec"]) if front else None
        return obj(span=span,ratio=ratio,count=sum(r["count"] for r in runs),budget=144,
                   hv=pe.hv(front,pe.reference(case.bridge)),
                   design=recipe(winner) if winner else None,cache=seal(runs))
    case = ALL[name]
    if mode=="plain":
        result = cached(CACHE,tag,[case.record(),seed,240],
                        lambda:NoLlmPureOpenNSGA2(case,seed).search(240),live)
        require(len(set(result["ids"]))==240 and not result["directed"],"baseline")
        return result
    if mode=="intake":
        return parse(name,live)
    memory = Memory(TRAINING if mode=="evolved" else COLD) if mode in ("evolved","cold") else None
    out = session_run(case,seed,Session(tag,live),memory,folder=CACHE)
    stream = b"".join(encode(e)+b"\n" for e in out["events"])
    path = ROOT/"events"/(tag+".ndjson")
    if live:
        path.parent.mkdir(exist_ok=True)
        put(path,stream)
    require(path.read_bytes()==stream,"event log mismatch")
    return out


def pe_knee(r):
    from .chief_engineer_agent import knee
    return knee(r["front"])


def parallel(keys,live):
    if not live:
        return {k:one(k,False) for k in keys}
    out = {}
    errors = []
    with ProcessPoolExecutor(max_workers=6) as pool:
        tasks = {pool.submit(one,key,live):key for key in keys}
        for task in as_completed(tasks):
            key = tasks[task]
            try:
                r = out[key] = task.result()
                print(*key,r.get("count"),round(r.get("hv",0),5),flush=True)
            except Exception as exc:
                print(*key,type(exc).__name__,str(exc)[:90],flush=True)
                errors.append(key)
    require(not errors,"incomplete jobs "+str(errors))
    return out


def initial(live):
    freeze(live)
    for k in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS"):
        os.environ[k] = "1"
    inputs = {n:parse(n,live) for n in ALL}
    tasks = [(mode,name,s) for name,s in A for mode in ("agent","plain")]
    tasks.extend(("phase","grid",i) for i in range(27))
    return inputs,parallel(tasks,live)


def extract_memory(results,live):
    from .persistent_memory import Memory
    cold = Memory(COLD,create=live)
    require(not cold.skills and not cold.cases,"cold leakage")
    memory = Memory(TRAINING,create=live)
    expected = set()
    for name in ("DS_16_MOTHER","DS_24_WIND_CHS"):
        case = TRAIN[name]
        run = results["agent",name,17]
        winner = run["winner"]
        base = run["first_front"]
        old = pe_knee(dict(front=base))
        delta = run["hv"]-pe.hv(base,pe.reference(case.bridge))
        dm = 100*(winner["axes"][0]/old["axes"][0]-1)
        for negative,row in ((False,winner),(True,next(x for x in run["witnesses"] if "spec" in x))):
            s = pe.spec_from(row["spec"])
            checked = OpenSearch(case,17).trial(s).row
            require(abs(checked["cv"]-row["cv"])<1.e-8 and
                    np.allclose(checked["axes"],row["axes"],rtol=1.e-9),"skill verification")
            diag = checked["diagnostics"]
            failure = ("frequency" if diag["avoidance_modes"] else "contact" if diag["min_contact_n"]<=0
                       else "adhesion" if diag["adhesion_reserve_n"]<0 else "resistance")
            proof = obj(verified=True,trial=row,trial_sha256=seal(row),delta_hv=0. if negative else delta,
                        delta_mass_pct=0. if negative else dm,failure=failure if negative else None)
            op = "wind" if s.deck_type=="steel_grating" else "stiffen"
            key = memory.admit(name,vector(case),recipe(s,op),proof,negative=negative)
            require(key,"unverified training gain")
            require(memory.skills[key]["evidence"]==seal(row),"skill drift")
            expected.add(key)
    require(set(memory.skills)==expected and len(memory.gp.anchors)==15 and not memory.cases,"train contamination")
    if live:
        memory.save()
    require(seal(Memory(TRAINING).skills)==seal(memory.skills),"persisted training mismatch")
    return memory


def transfer(results,live):
    extract_memory(results,live)
    return parallel([(mode,n,17) for n in BLIND for mode in ("cold","evolved")],live)


def wall_job(name,live):
    from .pareto_negotiation import negotiate
    return negotiate(WALL[name],Session("wall_"+name,live),folder=CACHE)


def negotiation(live):
    if not live:
        return {name:wall_job(name,False) for name in WALL}
    with ProcessPoolExecutor(max_workers=3) as pool:
        jobs = {name:pool.submit(wall_job,name,True) for name in WALL}
        return {name:t.result() for name,t in jobs.items()}


def export(g,live):
    from ..step_exporter import UV, WORKER, environment, check_step, step_name
    import subprocess
    name = "H_WIDE_38_final"
    folder = ROOT/"cad"/name
    if live and not folder.exists():
        ac.prior.storage().nt.real_directory(folder.parent,create=True)
        folder.mkdir()
        temp = folder/"tmp"
        temp.mkdir()
        put(folder/"graph.json",g.to_json().encode())
        env = environment(temp)
        require(not any("KEY" in k or "TOKEN" in k for k in env),"CAD environment")
        proc = subprocess.run([str(UV),"run","--offline","--no-project","--python",
               str(UV.parents[1]/"python.exe"),"--script",str(WORKER),str(folder)],
               cwd=folder,env=env,stdin=subprocess.DEVNULL,capture_output=True,
               creationflags=subprocess.CREATE_NO_WINDOW)
        put(folder/"worker.log",proc.stdout+proc.stderr)
        require(proc.returncode==0,"OCCT worker")
    receipt = read(folder/"occt.json")
    require(receipt["case"]==name and ac.sha(folder/"graph.json")==g.sha256,"CAD receipt")
    source = folder/step_name(name)
    target = DOCS/"cad_step"/("deep_span_p3_"+name+".step")
    check_step(source,g,receipt)
    if live:
        put(target,source.read_bytes())
    check_step(target,g,receipt)
    return receipt


def verify_native(b,w,live):
    from concurrent.futures import ThreadPoolExecutor
    from types import FunctionType
    from ..p2.residual_gp import features
    # Private copy binds only the isolated root. Reuse P2's license failure
    # handling, compiler, binary auditor and archive validator without edits.
    f = p2.native
    native = FunctionType(f.__code__,dict(f.__globals__,ROOT=ROOT),f.__name__)
    rows = {n:b["evolved",n,17]["winner"] for n in BLIND}
    label = "L3_EXTREME_38M_2RAIL"
    result = w[label]
    rows[label] = result["options"][result["selected"]]["winner"]
    graphs = {n:build_graph(ALL[n].bridge,pe.spec_from(row["spec"])) for n,row in rows.items()}
    ac.status()
    memory = Memory(VALIDATION,create=live)
    gp = ResidualGPStore.load()
    records = []
    with ThreadPoolExecutor(1) as pool:
        cad = pool.submit(export,graphs["H_WIDE_38"],live)
        for name,g in graphs.items():
            r = evaluate(g,sensitivities=False)
            require(np.allclose(rows[name]["py"],r.responses,rtol=1.e-8),"native input mismatch")
            prediction = gp.predict(features(g,r.responses))
            for attempt in range(3):
                try:
                    report,ticket,pair,folder = native(name,g,r,live)
                    break
                except ValueError as e:
                    if not live or "v180 exit 7" not in str(e) or attempt==2:
                        raise
            diagnostics = native_constraints(folder,g,r,report)
            if live:
                memory.complete(name,g,pair,report,ticket)
                memory.save()
                print(name,report["frequencies_hz"][:3],diagnostics["pass"],report["lambda_cr"][0],flush=True)
            case = memory.cases[name]
            require(case["anchor"]==seal(pair) and seal(case["receipt"])==seal(ticket)
                    and seal(case["design"])==seal(g.spec.to_dict()),"case store")
            gp.add(name,g,pair)
            records.append(obj(name=name,batch=folder.name,anchor=pair,audit=seal(report),
                diagnostics=diagnostics,archive=ticket,prediction=prediction,
                **{k:report[k] for k in ("max_force_n","max_moment_nmm","max_sene_relative_l1",
                   "error_count","warning_count","buckling_pass","participation","files_sha256")}))
        step = cad.result()
    require(len(memory.cases)==4 and len(gp.anchors)==19 and seal(gp.record())==seal(memory.gp.record()),
            "GP memory replay")
    ac.status()
    return records,step,gp


def native_inputs():
    return {("evolved",n,17):one(("evolved",n,17),False) for n in BLIND},negotiation(False)


def immunity(live):
    """An isolated fault injection after admission. Measure real candidate violations."""
    from .persistent_memory import Memory
    from .chief_engineer_agent import recipe
    folder = ROOT/"fault_injection"
    source = Memory(TRAINING)
    case = TRAIN["DS_24_WIND_CHS"]
    good = next(s for s in source.skills.values() if not s["taboo"] and s["source"]=="DS_24_WIND_CHS")
    if live and not folder.exists():
        m = Memory(folder,create=True)
        m.skills["verified"] = dict(good,id="verified")
        # Emulate a compromised operator, without writing to any training snapshot.
        m.skills["poison"] = dict(good,id="poison",recipe=obj(family="box",rails=4,
            portal="portal_knees",deck="aluminum_checkered",brace="none",op="lighten"))
        m.save()
    memory = Memory(folder)
    traces = {}
    for key in ("verified","poison"):
        skill = memory.skills[key]
        operator = skill["recipe"]
        samples = []
        for seed in (17,41,83):
            engine = OpenSearch(case,seed)
            base = pe.SensNSGA2(case.bridge,case.base,seed).initial(0)
            baseline = engine.trial(engine.constrain(replace_deck(base))).row
            candidate = engine.trial(engine.constrain(engine.architecture_move(base,operator))).row
            # A lower violation sum is always a win. Feasible ties use HV.
            def utility(row):
                return -row["cv"] if row["cv"] else float(pe.hv([row],engine.ref))
            samples.append(utility(candidate)-utility(baseline))
        # Replay the posterior from the initial Beta prior.
        skill.update(hits=0,wins=0,regressions=0,confidence=.5,status="active")
        path = [.5]
        for v in samples:
            if skill["status"]!="archived":
                path.append(memory.feedback(key,v))
        traces[key] = obj(gains=samples,posterior=path,status=skill["status"])
    if live:
        memory.save()
    saved = Memory(folder)
    require(seal(saved.skills)==seal(memory.skills) and saved.skills["poison"]["status"]=="archived"
            and saved.skills["verified"]["status"]=="promoted","immune gate")
    return traces


def replace_deck(s):
    from dataclasses import replace
    return replace(s,deck_type="aluminum_checkered")


def paired(d):
    from itertools import product
    mean = float(np.mean(d))
    distribution = [abs(np.mean(np.asarray(d)*signs)) for signs in product((-1,1),repeat=len(d))]
    return obj(mean=mean,p=sum(v>=abs(mean)-1.e-14 for v in distribution)/len(distribution),
               permutations=len(distribution))


def stats(results,b):
    rows = []
    for n,s in A:
        plain,agent = results["plain",n,s],results["agent",n,s]
        require(agent["winner"] and plain["front"],"empty canonical front")
        rows.append(obj(name=n,seed=s,plain_hv=plain["hv"],agent_hv=agent["hv"],
                        plain_count=plain["count"],agent_count=agent["count"],half=agent["mid_hv"],
                        gain=agent["jump_gain"],trace=agent["trajectory"],plain_trace=plain["trajectory"],
                        winner=agent["winner"],plain_winner=pe_knee(plain),jump=agent["jump"],
                        plan=agent["plan"],gate=agent["gate"]))
    differences = [row["agent_hv"]-row["plain_hv"] for row in rows[1:]]
    transfer_rows = []
    for n in BLIND:
        c,e = [b[k,n,17] for k in ("cold","evolved")]
        require(c["warm_seeds"]==0 and e["warm_seeds"]>0 and c["budget"]==e["budget"]==240
                and c["winner"] and e["winner"],"warm-start protocol")
        transfer_rows.append(obj(name=n,cold_hv=c["hv"],evolved_hv=e["hv"],cold_count=c["count"],
                  evolved_count=e["count"],cold_first=c["first"],evolved_first=e["first"],
                  weights=e["weights"],warm_seeds=e["warm_seeds"],gate=e["gate"],winner=e["winner"]))
    return obj(rows=rows,transfer=transfer_rows,paired=paired(differences),
               clustered=paired(np.reshape(differences,(-1,2)).mean(1)))


FIGS = ("fig_deep_span_p3_llm_vs_nollm_and_negotiation",
        "fig_deep_span_p3_cross_span_evolution_and_phase_map")
REPORT = DOCS/"deep_span_p3_report.md"
STEP = DOCS/"cad_step/deep_span_p3_H_WIDE_38_final.step"


def digest(path):
    raw = path.read_bytes()
    if path.suffix.lower() in (".py",".md",".svg",".json"):
        raw = raw.replace(b"\r\n",b"\n")
    return hashlib.sha256(raw).hexdigest()


def bindings():
    folder = Path(__file__).resolve().parent
    paths = [*sorted(folder.glob("*.py")),folder.parents[1]/"tests/test_p3_agent_and_memory.py",
             REPORT,STEP]
    paths.extend(DOCS/(title+"."+ext) for title in FIGS for ext in ("png","svg"))
    paths.extend(p/n for p in (TRAINING,COLD,VALIDATION) for n in Memory.names)
    return [(p.relative_to(REPO).as_posix(),digest(p)) for p in paths]


def gp_audit(gp):
    forecasts = []
    for i in range(15,19):
        a = gp.anchors[i]
        pred = ResidualGPStore(gp.anchors[:15]).predict(a["features"])
        p = np.array(a["python"])*np.exp(pred["delta_mean"])
        forecasts.append(obj(pred=p,error=p-a["ansys"],
                             covered=abs(np.log(p/a["ansys"]))<=pred["half_log95"]))
    return obj(initial=ResidualGPStore(gp.anchors[:15]).loo(),final=gp.loo(),
               holdout_rmse=np.sqrt(np.mean([r["error"]**2 for r in forecasts],0)),
               holdout_picp=np.mean([r["covered"] for r in forecasts],0),forecasts=forecasts)


def research(live):
    inputs,a = initial(live)
    b = transfer(a,live)
    wall = negotiation(live)
    data = stats(a,b)
    require(all(x["requires_approval"] and not x["approved"] and not x["original"]["winner"]
                and x["feasible"] for x in wall.values()),"negotiation or baseline mismatch")
    records = [*inputs.values(),*a.values(),*b.values(),*wall.values()]
    receipts = sorted([r for record in records for r in record.get("receipts",[])],key=lambda r:r["call"])
    require(len({r["call"] for r in receipts})==len(receipts) and
            {r["call"] for r in receipts}=={p.stem for p in (ROOT/"transcripts").glob("*.json")},
            "SSE coverage")
    accepted = [r for r in receipts if r["accepted"]]
    sse = obj(receipts=receipts,streams=len(receipts),accepted=len(accepted),
              tokens=sum(r["tokens"] for r in receipts),accepted_tokens=sum(r["tokens"] for r in accepted),
              input_tokens=sum(r["prompt"] for r in receipts),output_tokens=sum(r["completion"] for r in receipts))
    data.update(intake=inputs,phase=[a["phase","grid",i] for i in range(27)],negotiation=wall,
                immunity=immunity(live),sse=sse,freeze_sha256=freeze(False),sessions=[
                    [k,seal(record)] for k,record in sorted({**a,**b}.items())])
    return data,b,wall


def campaign(live):
    prior = p2.campaign(False)
    require(prior["sha256"]==P2 and prior["p1_sha256"]==p2.P1,"sealed parent mismatch")
    data,b,wall = research(live)
    batches,cad,gp = verify_native(b,wall,live)
    require(all(r["diagnostics"]["pass"] and r["buckling_pass"] and r["archive"]["pending"]==0 and
                r["max_force_n"]<.01 and r["max_moment_nmm"]<2 and r["max_sene_relative_l1"]<1.e-12
                for r in batches),"native verification")
    data.update(stage="P3",p1_sha256=p2.P1,p2_sha256=P2,batches=batches,step=cad,
                gp=gp_audit(gp),archived=sum(len(r["archive"]["files"]) for r in batches),pending=0)
    if live and not EVIDENCE.exists():
        from ._p3_publication import publish
        publish(ROOT,data,gp.anchors)
    data["bindings"] = bindings()
    data["sha256"] = seal(data)
    if live and not EVIDENCE.exists():
        put(EVIDENCE,data)
    require(encode(read(EVIDENCE))==encode(data),"evidence or binding drift")
    return obj(status="PASS",pending=0,archived=data["archived"],anchors=len(gp.anchors),
               batches=len(batches),streams=data["sse"]["streams"],accepted=data["sse"]["accepted"],
               sha256=data["sha256"],p1_sha256=p2.P1,p2_sha256=P2)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--online",action="store_true")
    group.add_argument("--offline",action="store_true")
    print(encode(campaign(parser.parse_args().online)).decode())

