"""One immutable P4 campaign. Online resumes verified checkpoints; offline replays only."""
import argparse
import hashlib
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    __package__ = "IntelligentDesignEngine.deep_span.p4"

from ..p3 import run_p3_verify as p3
from ..ansys_compiler import REPO,DOCS,encode,seal,require,read,put,status
from .causal_ablation import ROOT,ablate,validate_run
from .regime_gated_extrapolation import experiment,freeze,FOLDER
from .flagship_e2e import STEP,GP_PATH,design,global_runs,ResidualGPStore,obj,FLAGSHIP_34M
from .submodel_p4 import compare

P3 = "fa0d0437341387c383b70fb3c99e0c6bd0a62b7aaa5facc21712ad742bbbafac"
EVIDENCE = DOCS/"deep_span_p4_evidence.json"
REPORT = DOCS/"deep_span_p4_report.md"
MASTER = DOCS/"deep_span_master_summary.md"
FIGS = ("fig_deep_span_p4_four_arm_and_extrapolation","fig_deep_span_p4_flagship_e2e_and_submodel")
TEST = REPO/"IntelligentDesignEngine/tests/test_p4_flagship_and_stats.py"


def digest(path):
    raw = path.read_bytes()
    if path.suffix.lower() in (".py",".md",".svg",".json"):
        raw = raw.replace(b"\r\n",b"\n")
    return hashlib.sha256(raw).hexdigest()


def bindings():
    files = [*Path(__file__).resolve().parent.glob("*.py"),TEST,GP_PATH,*FOLDER.glob("*.json"),
             REPORT,MASTER,STEP,*(DOCS/(name+"."+ext) for name in FIGS for ext in ("png","svg"))]
    return {p.relative_to(REPO).as_posix():digest(p) for p in sorted(files)}


def streams(a,d):
    sources = [*a["supervision"].values(),d["discussion"],d["contract"],d["plan"]]
    rows = sorted((r for s in sources for r in s["receipts"]),key=lambda r:r["call"])
    ids = {r["call"] for r in rows}
    require(len(rows)==len(ids) and ids=={p.stem for p in (ROOT/"transcripts").glob("*.json")}
            and all(r["chunks"]>0 for r in rows),"transcript coverage")
    return obj(receipts=rows,count=len(rows),accepted=sum(r["accepted"] for r in rows),
               tokens=sum(r["tokens"] for r in rows),input_tokens=sum(r["prompt"] for r in rows),
               output_tokens=sum(r["completion"] for r in rows))


def rejected():
    # Preserve and seal the rejected v180 output-label trial separately.
    result = {}
    for folder in (ROOT/"batches").iterdir():
        if folder.name=="FLAGSHIP_34M_SUBMODEL_BASE":
            require("VENG" in (folder/"frame.err").read_text("ascii"),"unknown rejected run")
            result[folder.name] = obj(reason="unsupported OUTRES VENG",files={
                f.name:digest(f) for f in folder.iterdir() if f.suffix in (".inp",".rst",".out",".err",".json")})
    return result


def research(live):
    protocol = freeze(live)
    a = ablate(live)
    transfer = experiment(live)
    d = design(live)
    validate_run(d["plan"],FLAGSHIP_34M)
    native,parent = global_runs(d,live)
    local = compare(parent,live)
    require(native["corner"]["python_pass"] and not d["gate"]["flag"] and
            native["step"]["common_mm3"]==0 and native["loo"]["n"]==21,"flagship acceptance")
    require(all(x["diagnostics"]["pass"] and x["buckling_pass"] and x["max_force_n"]<.01
            and x["max_moment_nmm"]<2 and x["max_sene_relative_l1"]<1.e-12
            for x in native["batches"].values()),"native acceptance")
    batches = [*native["batches"].values(),*local["rows"].values()]
    require(len(batches)==4 and all(not x["error_count"] and not x["warning_count"] and
            x["archive"]["pending"]==0 for x in batches),"batch logs and archival")
    gp = ResidualGPStore.load(GP_PATH)
    truth = {r["label"]:obj(ansys=r["ansys"],prediction=native["loo"]["pred"][i],
             lower=native["loo"]["lower"][i],upper=native["loo"]["upper"][i])
             for i,r in enumerate(gp.anchors)}
    require(len(truth)==21,"anchor ids")
    return obj(stage="P4",protocol=protocol,ablation=a,transfer=transfer,sse=streams(a,d),
               flagship=d,native=native,submodel=local,parity=truth,rejected=rejected(),
               archived=sum(len(x["archive"]["files"]) for x in batches),pending=status()["pending"])


def campaign(live):
    parent = p3.campaign(False)
    require(parent["sha256"]==P3 and parent["p1_sha256"]==p3.p2.P1 and
            parent["p2_sha256"]==p3.P2 and parent["status"]=="PASS","P1-P3 replay")
    data = research(live)
    data.update(p1_sha256=p3.p2.P1,p2_sha256=p3.P2,p3_sha256=P3)
    data["results_sha256"] = seal(data)
    if live and not EVIDENCE.exists():
        from ._p4_publication import publish
        publish(data)
    data["bindings"] = bindings()
    data["sha256"] = seal(data)
    if live and not EVIDENCE.exists():
        put(EVIDENCE,data)
    require(encode(read(EVIDENCE))==encode(data),"P4 evidence drift")
    return obj(status="PASS",sha256=data["sha256"],pending=0,archived=data["archived"],
               streams=data["sse"]["count"],batches=4,anchors=len(data["parity"]),
               p1_sha256=p3.p2.P1,p2_sha256=p3.P2,p3_sha256=P3)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--online",action="store_true")
    mode.add_argument("--offline",action="store_true")
    print(encode(campaign(parser.parse_args().online)).decode())

