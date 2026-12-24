"""Replay sealed solver artifacts, or publish after running the native campaign."""
import argparse
from pathlib import Path
import re
import importlib.util
import numpy as np
from ..ansys_compiler import DOCS,REPO,read,seal,sha,encode,require,status
from ..mfg.run_mfg_v2_showcase import campaign as manufacturing,publish as publish_file,EVIDENCE as CAD,BRIEFS,paths
from . import shell,ansys_verifier as native
from .fast_solver import linear,evaluate,sensitivity
from .genome import ROOT,VehicleDesign
from .validation import validate,anchor,calibration,mode_shapes,compare

HERE=Path(__file__).resolve().parent
EVIDENCE=DOCS/"deep_span_unified_step1_evidence.json"
REPORT=DOCS/"deep_span_unified_step1_report.md"
GP=HERE.parent/"data/unified_step1_ansys_anchors.json"


def global_batch(job,full=False):
    folder=native.batch_folder(job)
    g=native.compile_model(job)
    if full:
        native.audit(job,False)
    native.solve(job,native.deck(g),g,False)
    r=read(folder/"audit.json")
    require(r["files_sha256"]==native.hashes(folder),"binary digest "+job)
    ticket=native.ac.archive(folder,r,False)
    validate(g,r)
    a=linear(g)
    low=evaluate(g,a)
    require(abs(a["M"][::6,::6].sum()*1000-g["kg"])<.01 and abs(g["kg"]-r["mass_kg"])<.01,"mass closure")
    row=dict(native=r,fast=low,archive=ticket,design_sha256=g["design_sha256"],
        load_book=g["info"],localization=mode_shapes(g,r,folder),location=str(folder))
    if job==native.JOBS[2]:
        row["sensitivity"]=sensitivity(g,a,True)
        require(max(max(x["relative"]) for x in row["sensitivity"].values())<1.e-4,"central FD")
    pair=anchor(g,r,low)
    if job==native.JOBS[1]:
        require(max(abs(pair["signed_relative_pct"]))<1,"coastal fast/native disagreement")
    return row,pair


def shell_batch(b,h,detail,full=False):
    if full:
        shell.audit(h,detail,False)
    xyz,e,edges,states,added,sections=shell.patch(b,h,detail)
    job=f"MFG_34_0M_FLAGSHIP_SHELL_{round(h*100)}_DETAIL{detail}"
    folder=native.solve(job,shell.deck(xyz,e,edges,states,sections),dict(b,h=h,extra=detail),False)
    r=read(folder/"audit.json")
    require(r["files_sha256"]==native.hashes(folder) and len(e)==r["shell181"] and
            r["added_kg"]==added and r["reinforced"]==bool(detail),"shell replay")
    return dict(result=r,archive=native.ac.archive(folder,r,False),location=str(folder))


def designs():
    cases=read(CAD)["cases"]
    results={}
    for key in BRIEFS:
        r=cases[key]
        f=HERE/"selection"/(key+".json")
        search=read(f)
        v=VehicleDesign(**search["design"])
        winner=min((x for x in search["candidates"] if x["feasible"]),key=lambda x:x["score"])
        require(winner["design"]==v.record() or seal(winner["design"])==v.digest(),"search choice")
        step,bom,table=paths(key)
        cut=read(bom)
        require(v.digest()==cut["design_sha256"]==r["design_sha256"]==seal(r["stock"]) and
                sha(step)==cut["step_sha256"]==r["cad"]["step_sha256"],"single vehicle")
        require(r["gate"]["guide_gap_mm"]>=12 and r["gate"]["hook_clearance_mm"]==6 and
                all(s["gap_mm"]==400 for s in r["layout"]["sides"].values()),"gap")
        for p in cut["items"]:
            if p["section"].startswith(("RHS ","CHS ")):
                require(re.fullmatch(r"RHS [0-9]+x[0-9]+x[0-9]+|CHS [0-9]+x[0-9]+",p["section"]),"fractional stock")
        results[key]=dict(design=v.record(),design_sha256=v.digest(),search_sha256=sha(f),
            step_sha256=sha(step),bom_sha256=sha(bom),csv_sha256=sha(table),
            kg=r["physics"]["dead_mass_kg"],untrimmed_k=r["physics"]["untrimmed_k"],gate=r["gate"],counts=[len(search["candidates"]),
               sum(x["feasible"] for x in search["candidates"])],components=r["components"],
            internal_mm3=r["cad"]["internal_mm3"],bridge_mm3=r["cad"]["bridge_mm3"])
    return results


def bindings():
    files=[*HERE.glob("*.py"),*HERE.glob("selection/*.json"),CAD,GP,REPORT,
           REPO/"IntelligentDesignEngine/tests/test_unified_step1.py"]
    return {f.relative_to(REPO).as_posix():sha(f) for f in files}


def campaign(publish=False,full=False):
    require(importlib.util.find_spec("cadquery") is None,"unexpected CadQuery")
    status()
    cad=manufacturing(False)
    fleet=designs()
    rows=[]
    anchors=[]
    for job in native.JOBS:
        row,pair=global_batch(job,full)
        name=next(k for k in BRIEFS if job.startswith(k.upper()))
        require(row["design_sha256"]==fleet[name]["design_sha256"],"genome drift")
        rows.append(row)
        anchors.append(pair)
        print(job,"verified",flush=True)
    gp=calibration(anchors)
    b=shell.boundary()
    shells=[[shell_batch(b,h,detail,full) for h in shell.LEVELS] for detail in (0,1)]
    comparison=compare([[x["result"] for x in pair] for pair in shells],
                       read(paths(list(BRIEFS)[2])[1])["items"])
    archives=[r["archive"] for r in rows]+[s["archive"] for pair in shells for s in pair]
    require(all(t["pending"]==0 and all(f["readback"] for f in t["files"]) for t in archives),"archive")
    count=sum(len(t["files"]) for t in archives)
    data=dict(status="PASS",engineering_release=False,manufacturing=cad,vehicles=fleet,
        global_batches=rows,cut_boundary=b,shells=shells,comparison=comparison,
        origin=read(ROOT/"origin.json"),gp=gp,archived=count,pending=status()["pending"],
        scope="research gates only; idealized welds, no brake/drive or prototype qualification")
    if publish:
        from .publication import report
        publish_file(GP,gp)
        publish_file(REPORT,report(data).encode("utf8"))
    require(seal(read(GP))==seal(gp),"GP drift")
    data["bindings"]=bindings()
    data["sha256"]=seal(data)
    if publish:
        publish_file(EVIDENCE,data)
    require(encode(data)==encode(read(EVIDENCE)),"unified evidence drift")
    return dict(status="PASS",global_batches=len(rows),shell_batches=4,sha256=data["sha256"],
                archived=count,pending=data["pending"],fatigue=comparison["fatigue"][1],
                engineering_release=False)


if __name__=="__main__":
    cmd=argparse.ArgumentParser()
    mode=cmd.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline",action="store_true")
    mode.add_argument("--publish",action="store_true")
    cmd.add_argument("--full-readback",action="store_true",help="re-extract all element results")
    args=cmd.parse_args()
    print(encode(campaign(args.publish,args.full_readback)).decode())
