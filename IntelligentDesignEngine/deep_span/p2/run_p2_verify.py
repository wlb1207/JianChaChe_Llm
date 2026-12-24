"""P2 campaign. Native and CAD execution require --online explicitly."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed, ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    __package__ = "IntelligentDesignEngine.deep_span.p2"

from .. import ansys_compiler as ac, run_p1_verify as p1
from ..ansys_compiler import DOCS, REPO, encode, read, require, put, seal
from . import pareto_engine as pe

ROOT = ac.ROOT.with_name("deep_span_p2_20261223")
P1 = "12adc30196251ebf82f000c523def76e90a72b44c5fb776d8f537b2c12956496"
EVIDENCE = DOCS/"deep_span_p2_evidence.json"
CASES = pe.CANONICAL_P1_CASES
METHODS = (pe.FixedTemplateBaseline,pe.UnguidedNSGA2,pe.SensNSGA2)
SEEDS = (17,41,83)
BUDGET = 240
LOCKS = {"DS_24_WIND_CHS":{"rhs":True},
         "DS_32_STAYED_VAR":{"sections":{z+"."+k:pe.RHS[10] for z in ("mid","root")
                                         for k in pe.CHORDS},"steel_tower":True}}


def job(key):
    name,idx,seed = key
    opt = METHODS[min(2,idx)](*CASES[name],seed,LOCKS[name] if idx==3 else None)
    return opt.run(BUDGET)


def runs(live):
    folder = ROOT/"search"
    if live:
        ac.prior.storage().nt.real_directory(folder,create=True)
    paths = {(name,i,s):folder/f"{name}_{i}_{s}.json" for name in CASES
             for i in ([2,1,0,3] if name in LOCKS else [2,1,0]) for s in SEEDS}
    missing = [k for k,p in paths.items() if not p.exists()]
    if live and missing:
        for key in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS"):
            os.environ[key] = "1"
        with ProcessPoolExecutor(max_workers=8) as pool:
            tasks = {pool.submit(job,k):k for k in missing}
            for fut in as_completed(tasks):
                key = tasks[fut]
                r = fut.result()
                put(paths[key],r)
                print(key,r["feasible"],round(r["hv"],5),round(r["seconds"],2),flush=True)
    return {k:read(p) for k,p in paths.items()}


from types import FunctionType
import subprocess
import numpy as np
from .. import step_exporter as step, evaluate, build_graph
from .residual_gp import STORE, ResidualGPStore, evaluate_mpp_robustness, features


def native(label,g,r,live):
    folder = ROOT/"batches"/label
    # Preserve pre-solve license failures. Never re-solve an existing result.
    for retry in range(1,4):
        if not (folder/"launch.json").exists() or read(folder/"launch.json")["exit_code"]!=7:
            break
        require(not list(folder.glob("*.rst")) and "ANSYS license not available" in
                (folder/"frame.out").read_text("ascii",errors="replace"),"non-license failure")
        folder = folder.parent/(label+"_RETRY"+str(retry))
    if live and not os.path.lexists(folder):
        # Bind the unchanged P1 launcher's path guard to the new root privately.
        f = ac.launch
        launch = FunctionType(f.__code__,dict(f.__globals__,ROOT=ROOT),f.__name__)
        print("MAPDL",label,flush=True)
        launch(folder,g,r)
    report = ac.audit(folder,g,r)
    ticket = ac.archive(folder,report,live)
    require(report["buckling_pass"] and not report["error_count"] and not report["warning_count"]
            and report["max_sene_relative_l1"]<1e-12,"failed solver gate "+label)
    pair = ac.anchor(label,g,r,report)
    if live:
        put(folder/"anchor.json",pair)
    require(seal(read(folder/"anchor.json"))==seal(pair),"anchor mismatch")
    return report,ticket,pair,folder


def cad(name,g,live):
    folder = ROOT/"cad"/(name+"_knee")
    if live and not os.path.lexists(folder):
        ac.prior.storage().nt.real_directory(folder.parent,create=True)
        folder.mkdir()
        temp = folder/"tmp"
        temp.mkdir()
        put(folder/"graph.json",g.to_json().encode())
        cmd = [str(step.UV),"run","--offline","--no-project","--python",
               str(step.UV.parents[1]/"python.exe"),"--script",str(step.WORKER),str(folder)]
        proc = subprocess.run(cmd,cwd=folder,env=step.environment(temp),stdin=subprocess.DEVNULL,
                              capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        put(folder/"worker.log",proc.stdout+proc.stderr)
        require(proc.returncode==0,"OCCT failure "+name)
    receipt = read(folder/"occt.json")
    require(receipt["case"]==folder.name and ac.sha(folder/"graph.json")==g.sha256,"OCCT graph")
    source = folder/step.step_name(folder.name)
    target = DOCS/"cad_step"/("deep_span_p2_"+folder.name+".step")
    step.check_step(source,g,receipt)
    if live:
        put(target,source.read_bytes())
    step.check_step(target,g,receipt)
    return receipt


def summarize(cache):
    summary,fronts,locks,knees = {},{},{},{}
    for name,(bridge,spec) in CASES.items():
        ref = pe.reference(bridge)
        sets = []
        for i,method in enumerate(METHODS):
            samples = [cache[name,i,s] for s in SEEDS]
            for run in samples:
                require(run["budget"]==BUDGET and run["method"]==method.__name__ and
                        run["trace"][-1]==run["feasible"] and
                        abs(pe.hv(run["front"],ref)-run["hv"])<1e-12,"search replay")
            front = pe.envelope([x for sample in samples for x in sample["front"]])
            projections = [pe.project_preferences(v) for v in [front]+[r["front"] for r in samples] if v]
            require(all(not p["inverted"] for pref in projections for p in pref.values()),"preference path")
            sets.append(dict(preference_checks=28*len(projections),method=method.__name__,samples=[{k:v for k,v in s.items() if k!="front"}
                              for s in samples],pooled_hv=pe.hv(front,ref),
                              points=[x["axes"] for x in front],engineering_release=False))
        require(front and all(x["cv"]==0 and x["margin"]>0 for x in front),"no feasible front")
        fronts[name] = front
        pref = pe.project_preferences(front)
        require(not any(p["inverted"] for p in pref.values()),"preference inversion")
        knee = next(x for x in front if x["id"]==pref[pe.PREF[-1]]["id"])
        knees[name] = build_graph(bridge,pe.spec_from(knee["spec"]))
        require(knees[name].spec.sha256==knee["id"],"spec readback")
        summary[name] = dict(methods=sets,reference=ref,preferences=pref,knee=knee,engineering_release=False)
        if name in LOCKS:
            samples = [cache[name,3,s] for s in SEEDS]
            locked = pe.envelope([x for run in samples for x in run["front"]])
            for rs in [locked]+[run["front"] for run in samples]:
                require(all(not x["inverted"] for x in pe.project_preferences(rs).values()),"locked path")
            locks[name] = pe.lock_and_resolve_pareto(bridge,spec,front,LOCKS[name],runs=samples)
            locks[name].update(preference_checks=28*(1+len(samples)),
                               samples=[{k:v for k,v in run.items() if k!="front"} for run in samples],
                               locked_knee=next(r for r in locked if r["id"]==locks[name]["after"]))
    return summary,fronts,locks,knees


def seed_gp():
    gp = ResidualGPStore()
    for rec in read(p1.EVIDENCE)["cases"]:
        name = rec["case"]
        gp.add(name,build_graph(*CASES[name]),rec["anchor"])
    return gp


def acquire(fronts,knees,gp):
    # One candidate per bridge, then the three highest scores (batch diversity).
    pool = []
    for name,front in fronts.items():
        scores = []
        for row in front:
            if row["id"]==knees[name].spec.sha256:
                continue
            g = build_graph(CASES[name][0],pe.spec_from(row["spec"]))
            score = gp.acquisition(features(g,row["py"]),row["diagnostics"]["clearance_mm"],
                                   g.spec.wheel_limit_kn*1000)
            scores.append((score,row["id"],name,g))
        pool.append(max(scores))
    return sorted(pool,reverse=True)[:3]


def batches(fronts,knees,live):
    gp = seed_gp()
    stages = [gp.loo()]
    records,corners = [],{}
    def solve(label,name,g,r,score=None):
        report,ticket,pair,folder = native(label,g,r,live)
        gp.add(label,g,pair)
        row = {k:report[k] for k in ("max_force_n","max_moment_nmm","max_sene_relative_l1",
               "error_count","warning_count","lambda_cr","frequencies_hz","participation","wheel_n","tip_mm")}
        from .residual_gp import native_constraints
        row["native"] = native_constraints(folder,g,r,report)
        row["python"] = pe.score(g,r)
        row.update(batch=folder.name,label=label,case=name,acquisition=score,archive=ticket,anchor_sha256=seal(pair),
                   audit_sha256=seal(report),spec=g.spec.to_dict(),engineering_release=False)
        row["margin"] = pe.band_margin(report["frequencies_hz"],report["participation"])
        records.append(row)
        if live:
            print(label,round(row["margin"],4),round(row["lambda_cr"][0],3),flush=True)
        return row
    for name,g in knees.items():
        solve("KNEE_"+name,name,g,evaluate(g,sensitivities=False))
    stages.append(gp.loo())
    for score,_,name,g in acquire(fronts,knees,gp):
        solve("ACTIVE_"+name,name,g,evaluate(g,sensitivities=False),score)
    for name in ("DS_32_STAYED_VAR","DS_44_MULTIRAIL"):
        g,r,corner = evaluate_mpp_robustness(knees[name])
        row = solve("MPP_"+name,name,g,r)
        corner["both_pass"] = bool(corner["python_pass"] and row["native"]["pass"])
        corners[name] = corner
    stages.append(gp.loo())
    return records,corners,stages,gp


FIGS = ("fig_deep_span_p2_pareto_and_ablation","fig_deep_span_p2_residual_gp_and_robustness")


def digest(path):
    raw = path.read_bytes()
    if path.suffix.lower() in (".py",".md",".svg",".json"):
        raw = raw.replace(b"\r\n",b"\n")
    return hashlib.sha256(raw).hexdigest()


def bindings():
    folder = Path(__file__).resolve().parent
    paths = [*sorted(folder.glob("*.py")),folder.parents[1]/"tests/test_p2_pareto_and_gp.py",
             STORE,DOCS/"deep_span_p2_report.md"]
    paths.extend(DOCS/(title+"."+ext) for title in FIGS for ext in ("png","svg"))
    paths.extend(DOCS/"cad_step"/("deep_span_p2_"+name+"_knee.step")
                 for name in ("DS_32_STAYED_VAR","DS_44_MULTIRAIL"))
    return [(p.relative_to(REPO).as_posix(),digest(p)) for p in paths]


def campaign(live):
    require(p1.campaign(False)["sha256"]==P1,"changed P1")
    cache = runs(live)
    summary,fronts,locks,knees = summarize(cache)
    with ThreadPoolExecutor(1) as pool:
        jobs = {name:pool.submit(cad,name,knees[name],live)
                for name in ("DS_32_STAYED_VAR","DS_44_MULTIRAIL")}
        records,corners,stages,gp = batches(fronts,knees,live)
        steps = {k:v.result() for k,v in jobs.items()}
    if live and not STORE.exists():
        gp.save()
    require(seal(ResidualGPStore.load().record())==seal(gp.record()),"GP readback")
    ac.status()
    require(all(row["native"]["pass"] and row["python"]["cv"]==0 for row in records),
            "native or Python constraint failed")
    require(len(records)==10 and len(gp.anchors)==15
            and all(c["both_pass"] for c in corners.values()),"knee or MPP constraint")
    archived = sum(len(r["archive"]["files"]) for r in records)
    require(all(a["readback"] for r in records for a in r["archive"]["files"]),"WLB readback")
    retries = []
    for row in records:
        if row["batch"]!=row["label"]:
            f = ROOT/"batches"/row["label"]
            retries.append(dict(label=row["label"],exit_code=read(f/"launch.json")["exit_code"],
                                log_sha256=ac.sha(f/"frame.out"),engineering_release=False))
    data = dict(stage="P2",p1_sha256=P1,search=summary,locks=locks,loo=stages,
                corners=corners,batches=records,steps=steps,archived=archived,axes=pe.AXES,
                cache=[(k,seal(run)) for k,run in sorted(cache.items())],startup_failures=retries,
                anchor_store_sha256=seal(gp.record()),pending=0,engineering_release=False)
    if live and not EVIDENCE.exists():
        from ._p2_publication import publish
        publish(ROOT,data,gp.anchors)
    data["bindings"] = bindings()
    data["sha256"] = seal(data)
    if live and not EVIDENCE.exists():
        put(EVIDENCE,data)
    require(encode(read(EVIDENCE))==encode(data),"P2 evidence, cache or artifact drift")
    return dict(status="PASS",pending=0,archived=archived,anchors=len(gp.anchors),
                batches=len(records),sha256=data["sha256"],p1_sha256=P1,engineering_release=False)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--online",action="store_true")
    group.add_argument("--offline",action="store_true")
    print(encode(campaign(parser.parse_args().online)).decode("utf8"))

