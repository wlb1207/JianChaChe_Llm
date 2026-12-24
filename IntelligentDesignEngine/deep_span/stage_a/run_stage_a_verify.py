"""Replay sealed numerical receipts. Offline never invokes a solver, provider or CAD."""
import argparse
import hashlib
from pathlib import Path
import numpy as np
from . import mfg_ansys_bridge as bridge, shell_patch, calibration
from .chief_v2 import ROOT, ll
from .stage_a_experiments import results,flagship,launch,ARMS,IDS,CACHE
from ..ansys_compiler import DOCS,REPO,require,put,read,encode,seal,sha,status
from ..p3.semantic_contract import obj
from ..mfg import run_mfg_v2_showcase as mfg

REPORT=DOCS/"deep_span_stage_a_report.md"
EVIDENCE=REPORT.with_name("deep_span_stage_a_evidence.json")
FIGS=("fig_stage_a_ablation_and_phase_map","fig_stage_a_flagship34_pareto_and_lock",
      "fig_stage_a_mfg_ansys_and_submodel")
PACKAGE=Path(__file__).resolve().parent
TEST=PACKAGE.parents[1]/"tests/test_stage_a_unified.py"


def digest(p):
    raw=p.read_bytes()
    if p.suffix in (".svg",".md",".py",".json",".csv",".ndjson"):
        raw=raw.replace(b"\r\n",b"\n")
    return hashlib.sha256(raw).hexdigest()


def files():
    paths=[*PACKAGE.glob("*.py"),TEST,REPORT,mfg.EVIDENCE,calibration.STORE]
    paths.extend(DOCS/(f+"."+ext) for f in FIGS for ext in ("png","svg"))
    return {p.relative_to(REPO).as_posix():digest(p) for p in paths}


def receipt(folder,raw,metadata):
    bridge.solve(folder.name,raw,metadata,False)
    a=read(folder/"audit.json")
    ticket=read(folder/"archive.json")
    require(a["files_sha256"]==bridge.hashes(folder) and ticket["audit_sha256"]==seal(a)
            and ticket["pending"]==a["warning_count"]==a["error_count"]==0,"audit chain")
    for f in ticket["files"]:
        p=folder/f["file"]
        require(p.is_symlink() and f["readback"] and sha(p)==f["sha256"],"WLB readback")
    require(len(a["cases"])==12 and all(c["sene_nmm"]>0 for c in a["cases"]),"load cases")
    return obj(**{k:v for k,v in a.items() if k not in ("engineering_release","hotspot_tensors")},
               archive=ticket)


def qualification(live):
    global_rows=[]
    for j in bridge.JOBS:
        folder=bridge.BASE/j
        if live and not (folder/"archive.json").exists():
            bridge.audit(j,True)
        m=bridge.compile_model(j)
        a=receipt(folder,bridge.deck(m),m)
        require(a["graph_sha256"]==seal(m) and a["step"]==m["step"] and a["bom"]==m["bom"]
                and a["min_contact_kn"]>0 and a["wheel_n"]<=1000*m["wheel_limit_kn"]
                and len(a["lambda_cr"])==4 and len(a["frequencies_hz"])==6,"FE contract")
        global_rows.append(a)
    b=shell_patch.boundary()
    rows=[]
    for h in (5.,3.5):
        for extra in (0,5):
            folder,x,e,edges,u,added=shell_patch.run(h,extra,live)
            if live and not (folder/"archive.json").exists():
                shell_patch.audit(h,extra,True)
            a=receipt(folder,shell_patch.deck(x,e,edges,u,extra),dict(b,h=h,extra=extra))
            require(a["shell181"]==len(e)>=20000 and a["added_kg"]==added,"local model")
            rows.append(a)
    a,c=rows[2:]
    def safety(r,k):
        return r["fatigue"][k]["safety_factor"]
    pilot=bridge.BASE/"MFG_34_0M_FLAGSHIP_SHELL_50_PL5"
    excluded=read(pilot/"audit.json")
    require(not excluded["accepted"] and excluded["warning_count"]==1 and
            read(pilot/"archive.json")["audit_sha256"]==seal(excluded),"pilot disposition")
    return obj(vehicles=global_rows,shell=rows,cuts=b["cuts"],origin=b["origin"],
        rejected_pilot=obj(batch=pilot.name,warning_count=1,reason=excluded["reason"],sha256=seal(excluded)),
        mesh_change_pct=[100*(j["hotspot_mpa"]/i["hotspot_mpa"]-1) for i,j in zip(rows,rows[2:])],
        reduction_pct=100*(1-c["hotspot_mpa"]/a["hotspot_mpa"]),
        gains_pct={k:100*(safety(c,k)/safety(a,k)-1) for k in ("K3","K4","Z14")},
        added_kg=c["added_kg"]-a["added_kg"],gp=calibration.calibrate(live))


def collect(live):
    prior=read(mfg.EVIDENCE)
    require(mfg.fingerprints()==prior["bindings"] and seal({k:v for k,v in prior.items() if k!="sha256"})
            ==prior["sha256"],"manufacturing seal")
    for k,expected in prior["parents"].items():
        p=read(DOCS/f"deep_span_{k}_evidence.json")
        require(p.pop("sha256")==expected==seal(p),"parent "+k)
    if live:
        launch()
    study=results()
    flag=flagship(live)
    require(len(flag["front"])>=8 and len({x["id"] for x in flag["preferences"].values()})>=3
            and 0<flag["hv_after"]<=flag["hv_before"],"flagship")
    q=qualification(live)
    flag["manufacturing"]=obj(case="mfg_34_0m_flagship",step=q["vehicles"][2]["step"],
        bom=q["vehicles"][2]["bom"],batches=[v["batch"] for v in q["vehicles"][2:4]+q["shell"]],
        identical_design=False)
    require(all(j["count"] for j in study["phase"][:12]),"short-span cells")
    streams=sorted((ROOT/"transcripts").glob("*.json"))
    return obj(parents=prior["parents"],manufacturing=prior["sha256"],study=study,
        flagship=flag,qualification=q,model=ll.MODEL,streams=len(streams),
        transcripts={p.name:digest(p) for p in streams},pending=status()["pending"])


def verify(live=False,publish=False):
    data=collect(live)
    if publish:
        from ._stage_a_publication import publish_all
        publish_all(data)
    data["files"]=files()
    data["sha256"]=seal(data)
    ll.check_public(encode(data))
    if publish:
        EVIDENCE.write_bytes(encode(data))
    require(encode(read(EVIDENCE))==encode(data),"Stage A evidence drift")
    return obj(status="PASS",sha256=data["sha256"],manufacturing=data["manufacturing"],
        parents=data["parents"],streams=data["streams"],pending=data["pending"],batches=9,
        paired=len(data["study"]["ablation"]),engineering_qualified=False)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    flags=cli.add_mutually_exclusive_group(required=True)
    for arg in ("offline","publish","online"):
        flags.add_argument("--"+arg,action="store_true")
    args=cli.parse_args()
    print(encode(verify(args.online,not args.offline)).decode())
