"""Reproduce the native campaign (--online), or audit it without solvers (--offline)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
if __package__ in ("",None):
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    __package__ = "IntelligentDesignEngine.deep_span"

from . import CANONICAL_P1_CASES,build_graph,evaluate
from .ansys_compiler import (ROOT,DOCS,REPO,anchor,encode,native,prior,put,read,require,seal,sha,status)
from .step_exporter import export_step,step_name

EVIDENCE = DOCS/"deep_span_p1_evidence.json"
REPORT = DOCS/"deep_span_p1_report.md"
FIGS = ("fig_deep_span_p1_validation_and_sensitivity","fig_deep_span_p1_span_mechanics_and_stiffness_mass")
CASES = tuple(CANONICAL_P1_CASES)


def baseline():
    for args in (["merge-base","--is-ancestor","532fb00","HEAD"],["diff","--exit-code","HEAD"]):
        subprocess.run(["git",*args],cwd=REPO,check=True,capture_output=True)


def _digest(path):
    raw = path.read_bytes()
    return hashlib.sha256(raw.replace(b"\r\n",b"\n") if path.suffix in {".py",".md",".svg"} else raw).hexdigest()


def bindings():
    folder = Path(__file__).parent
    paths = [*sorted(folder.glob("*.py")),folder.parent/"tests/test_p1_deep_span.py",
             folder.parent/"_cadquery_step_worker.py",REPORT]
    paths.extend(DOCS/(name+"."+ext) for name in FIGS for ext in ("svg","png"))
    paths.extend(DOCS/"cad_step"/step_name(name) for name in CASES)
    return [(p.relative_to(REPO).as_posix(),_digest(p)) for p in paths]


def _cad(name,g,live):
    parent = ROOT/"cad"
    if live:
        prior.storage().nt.real_directory(parent,create=True)
    return export_step(parent/name,g,live)


def _measure(graphs,results):
    from ..tests.test_p1_deep_span import finite_differences
    values = []
    for g,r in zip(graphs,results):
        s = r.sensitivity
        fd = finite_differences(g,r)
        scale = s.values/r.responses[:,None]
        err = abs(s.total-fd)*scale/np.maximum(abs(fd)*scale,1.e-4)
        require(err.max()<1.e-5,"sensitivity validation")
        t = time.perf_counter()
        for _ in range(8):
            evaluate(g)
        values.append(dict(parameters=s.parameters,fd=fd,errors=err,
                           mean_ms=125*(time.perf_counter()-t),engineering_release=False))
    return values


def _validate_measurement(values,results):
    count = 0
    for v,r in zip(values,results,strict=True):
        s = r.sensitivity
        fd = np.array(v["fd"])
        scale = s.values/r.responses[:,None]
        error = abs(s.total-fd)*scale/np.maximum(abs(fd)*scale,1.e-4)
        require(tuple(v["parameters"])==s.parameters and error.max()<1.e-5 and
                np.allclose(v["errors"],error,atol=1.e-10,rtol=1.e-6),"FD replay")
        count += error.size
    require(count==3640 and 0<np.mean([v["mean_ms"] for v in values])<=80,"performance or coverage")


def campaign(live):
    baseline()
    status()
    if live:
        prior.storage().nt.real_directory(ROOT,create=True)
    else:
        prior.storage().nt.real_directory(ROOT)
    graphs = [build_graph(*CANONICAL_P1_CASES[n]) for n in CASES]
    results = [evaluate(g) for g in graphs]
    records = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        workers = [pool.submit(_cad,name,g,True) for name,g in zip(CASES,graphs)] if live else []
        for name,g,r in zip(CASES,graphs,results):
            if live:
                print("v180",name,flush=True)
            # The first settlement deck was rejected for two v180 warnings.
            # Keep it immutable. The revised bearing deck has a fresh run directory.
            folder = ROOT/("incremental_batches" if len(g.layout.rail_positions_mm)>=3 else "batches")/name
            report,ticket = native(folder,g,r,live)
            paired = anchor(name,g,r,report)
            if live:
                put(folder/"anchor.json",paired)
            require(read(folder/"anchor.json")==paired,"anchor replay")
            records.append(dict(case=name,batch=folder.parent.name,batch_sha256=seal(report),
                error_count=report['error_count'],warning_count=report['warning_count'],
                solver=report['solver'],exe_sha256=report['executable_sha256'],archive=ticket,
                files_sha256=report["files_sha256"],anchor=paired,anchor_sha256=seal(paired),
                max_force_n=report["max_force_n"],max_moment_nmm=report["max_moment_nmm"],
                max_sene_relative_l1=report["max_sene_relative_l1"],buckling_pass=report["buckling_pass"],
                participation=report["participation"],cases=report["cases"],engineering_release=False))
        for j,(name,g) in enumerate(zip(CASES,graphs)):
            cad = workers[j].result() if live else _cad(name,g,False)
            records[j].update(cad=cad,cad_sha256=seal(cad))
    measured = ROOT/"measurements.json"
    if live and not measured.exists():
        print("FD and timing",flush=True)
        put(measured,dict(values=_measure(graphs,results),engineering_release=False))
    values = read(measured)["values"]
    _validate_measurement(values,results)
    if live:
        from ._p1_publication import publish
        publish(records,graphs,results,values)
    evidence = dict(version="P1-B",baseline="532fb00",cases=records,
        measurements=values,files=bindings(),pending=status()["pending"],engineering_release=False)
    evidence["sha256"] = seal(evidence)
    if live:
        put(EVIDENCE,evidence)
    require(encode(read(EVIDENCE))==encode(evidence),"evidence, source or publication mismatch")
    baseline()
    passed = all(row["buckling_pass"] for row in records)
    return dict(status="PASS" if passed else "BUCKLING_REJECTED",cases=len(records),
                archived=sum(len(row["archive"]["files"]) for row in records),
                pending=evidence["pending"],fd_count=3640,sha256=evidence["sha256"],engineering_release=False)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--online",action="store_true")
    mode.add_argument("--offline",action="store_true")
    outcome = campaign(parser.parse_args().online)
    print(encode(outcome).decode())
    sys.exit(0 if outcome["status"]=="PASS" else 1)

