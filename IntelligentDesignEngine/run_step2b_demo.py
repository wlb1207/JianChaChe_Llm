"""Step 2B. Run isolated v180 cases or reconstruct publications from signed-off raw files.

    python -B -X utf8 IntelligentDesignEngine/run_step2b_demo.py --run-ansys
    python -B -X utf8 IntelligentDesignEngine/run_step2b_demo.py --offline
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

if __package__ in ("",None):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from IntelligentDesignEngine import ROOT as REPO
from IntelligentDesignEngine._step2b_fem import ROOT, require, file_sha
from IntelligentDesignEngine.bridgecar_bench_spec import BENCHMARKS, READY
from IntelligentDesignEngine.skeleton_model import (StructureSkeleton, build_skeleton, strict_loads,
                                                     member_z_range, P16)
from IntelligentDesignEngine.triad_closed_loop import (ReflectiveMemoryStore, attach_verification,
                                                       lock_and_resolve, solve_design)
from IntelligentDesignEngine.whole_vehicle_diagnostics import (calibrated_model, knowledge,
    replay_ansys_11case_diagnostics, run_ansys_11case_diagnostics)

DOCS = REPO/"docs"
EVIDENCE = "wave5_step2b_closed_loop_evidence.json"
REPORT = "wave5_step2b_closed_loop_report.md"
FIGURE = "fig_wave5_step2b_diagnostics_and_loop"
SK = {k:f"skeleton_{k}_final.json" for k in ("L1_01","L4_01")}
READY_IDS = ("L1_01","L1_02","L2_01","L2_02","L4_01","L4_02")
JOBS = ("L1_01_final","L4_01_V0","L4_01_final","L4_01_V_lock")
QA = ROOT/"_step2b_quality"
CARDS = ROOT/"_step2b_skeletons"


def encode(data):
    return (json.dumps(data,ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2)+"\n").encode()


def _fresh(name):
    for i in range(10000):
        path = ROOT/(name if not i else f"{name}_{i:03}")
        if not os.path.lexists(path):
            return path
    raise FileExistsError(name)


def _lookup():
    source = DOCS/EVIDENCE
    if not source.is_file():
        # A completed solve plan can be recovered after interrupted plotting.
        source = ROOT/"step2b_run_manifest.json"
    require(source.is_file() and source.resolve()==source, "no saved Step 2B manifest")
    obj = strict_loads(source.read_text("utf-8"))
    jobs = obj["jobs"]
    require(set(jobs)==set(JOBS) and obj["engineering_release"] is False, "incomplete Step 2B manifest")
    return jobs


def _diagnosis(key, sk, contract, jobs, *, live):
    if live:
        for attempt in range(3):
            folder = _fresh(key)
            print("MAPDL 18.0 | "+folder.name+" | "+sk.skeleton_sha256[:12],flush=True)
            try:
                report = run_ansys_11case_diagnostics(sk,contract,folder,lc10_floor_pct=3.)
                break
            except ValueError as exc:
                # A license failure before PREP7 produces no RST. Leave its
                # logs intact. Never retry a partially solved or locked batch.
                out = folder/"frame.out"
                if (attempt==2 or not str(exc).startswith("ANSYS exited 7 in ") or
                        not out.is_file() or "ANSYS license not available" not in out.read_text("ascii","replace")
                        or any(folder.glob("*.rst")) or (folder/"frame.lock").exists()):
                    raise
                # Preserve the failed launch without consuming the canonical
                # case path. Only fresh directories created by this call can move.
                failed = _fresh("unstarted_"+folder.name+"_license")
                require(ROOT==folder.parent==failed.parent and folder.resolve()==folder
                        and failed.resolve()==failed, "unexpected startup log path")
                folder.rename(failed)
                print("License unavailable before PREP7. Preserved "+failed.name,flush=True)
        jobs[key]=report.receipt
        count = 1
    else:
        name = jobs[key]["case_id"]
        require(name==key or (name.startswith(key+"_") and name[len(key)+1:].isdigit()),"case identity mismatch")
        report = replay_ansys_11case_diagnostics(sk,contract,ROOT/name)
        require(jobs[key]==report.receipt,"published and recomputed receipts disagree")
        count = 0
    r = report.receipt
    require(r["error_count"]==r["warning_count"]==0 and r["case_count"]==11 and len(report.modal["modes"])==6,"unverified job")
    if key!="L4_01_V0":
        require(r["f1_hz"]>3.,"final mode must clear the upper band")
    print(f"{key} | {r['error_count']} ERROR | {r['warning_count']} WARNING | {r['max_force_residual_n']:.4g} N | "
          f"{r['max_moment_residual_nmm']:.4g} N mm | {r['max_usum_mm']:.3f} mm | "
          f"{report.f1_hz:.4f} Hz | {r['rst_sha256'][:12]}",flush=True)
    return report,count


def _index_skeletons(ledger, *, write):
    """Give every reviewed version a reloadable path without changing any solve."""
    require(ROOT.resolve()==ROOT and CARDS.resolve()==CARDS,"unsafe exchange root")
    for card in ledger.versions:
        sk = card.skeleton
        if card.report.receipt:
            folder = ROOT/card.report.receipt["case_id"]
            require(folder.parent==ROOT and folder.resolve()==folder,"unsafe batch identity")
            path = folder/"skeleton.json"
        else:
            path = CARDS/(sk.skeleton_sha256+".json")
            if write and not os.path.lexists(path):
                CARDS.mkdir(exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(sk.to_json().encode())
        require(path.is_file() and path.resolve()==path and path.stat().st_nlink==1 and
                path.read_bytes()==sk.to_json().encode(),"version exchange differs: "+path.name)
        card.skeleton_json = str(path)
    if ledger.skeleton_json is None:
        ledger.skeleton_json = ledger.final.skeleton_json


def _verification_summary(reports):
    rows = {}
    for name in JOBS:
        report = reports[name]
        r = report.receipt
        cases = report.cases
        row = cases[report.governing_load_case]
        component_max = [max(abs(v["residual_n_nmm"][i]) for v in cases.values()) for i in range(6)]
        distinct = len({tuple(c["applied_n_nmm"]) for c in cases.values()})
        require(distinct==11,
                "unintended degenerate load combination")
        rows[name] = dict(batch=r["case_id"],badge=report.badge,case_count=len(cases),
            distinct_resultant_count=distinct,solver_error_count=r["error_count"],solver_warning_count=r["warning_count"],
            max_abs_residual_fx_fy_fz_mx_my_mz_n_nmm=component_max,
            peak_usum_case=max(cases,key=lambda k:cases[k]["max_usum_mm"]),max_usum_mm=report.max_usum_mm,
            prestress_case=report.modal["preload"],frequencies_hz=report.modal["frequencies_hz"],
            governing_load_case=report.governing_load_case,governing_response=row["governing_response"],
            governing_constraint=report.governing_constraint,
            lc2_energy_pct=cases["LC2"]["strain_energy_share_pct"],
            governing_energy_pct=report.strain_energy_share_pct,
            whole_vehicle_passed=report.whole_vehicle["passed"],
            engineering_release=False)
    return dict(verified_batches=len(rows),static_sets=sum(v["case_count"] for v in rows.values()),
                modes=sum(len(v["frequencies_hz"]) for v in rows.values()),models=rows,engineering_release=False)


def build_evidence(*,live=False,write_exchange=False):
    kb, gp = knowledge(),calibrated_model()
    questions = [b for b in BENCHMARKS if b.expected_status==READY]
    require(tuple(b.case_id for b in questions)==READY_IDS,"benchmark drift")
    jobs = {} if live else _lookup()
    memory = ReflectiveMemoryStore()
    cold, comparison, contracts, reports = {}, [], {}, {}
    calls = 0
    for b in questions:
        result = b.run(knowledge=kb)
        require(result.status==READY and result.receipt.status=="OK",b.case_id+" contract not ready")
        k, contract = b.case_id,result.contract
        contracts[k] = contract.to_dict()
        ref = result.screen["reference"]
        seed = ref
        initial = None
        if k=="L4_01":
            baseline = build_skeleton(contract,seed)
            initial,n = _diagnosis("L4_01_V0",baseline,contract,jobs,live=live)
            calls += n
            reports["L4_01_V0"] = initial
        ledger = solve_design(k,contract,result.receipt,seed=seed,pigp_model=gp,initial_report=initial)
        require(ledger.converged,f"{k}: no feasible design under original constraints")
        hit = memory.retrieve(contract)
        warm = (solve_design(k,contract,result.receipt,seed=seed,pigp_model=gp,memory=memory)
                if hit else None)
        if warm is not None:
            require(warm.converged,"warm start did not pass "+k)
            _index_skeletons(warm,write=live or write_exchange)
        comparison.append(dict(case_id=k,source=hit["case_id"] if hit else None,
            receipt_sha256=hit["receipt_sha256"] if hit else None,distance=hit["distance"] if hit else None,
            cold_rounds=ledger.rounds,cold_evaluations=ledger.evaluations,
            warm_rounds=warm.rounds if warm else None,warm_evaluations=warm.evaluations if warm else None,
            cold_score=ledger.final.report.score,warm_score=warm.final.report.score if warm else None,
            warm_ledger=warm.to_dict() if warm else None,engineering_release=False))
        if k in SK:
            key = k+"_final"
            report,n = _diagnosis(key,ledger.final.skeleton,contract,jobs,live=live)
            calls += n
            reports[key] = report
            attach_verification(ledger,report)
            require(ledger.converged,f"{k}: verified demand rejected {ledger.final.review['violations']}")
            ledger.skeleton_json = "docs/"+SK[k] if k=="L1_01" else str(ROOT/jobs[key]["case_id"]/"skeleton.json")
            memory.remember(ledger)
        _index_skeletons(ledger,write=live or write_exchange)
        cold[k] = ledger
        print(k, "rounds",ledger.rounds,"candidate evaluations",ledger.evaluations,
              "warm", (warm.rounds,warm.evaluations) if warm else "-",flush=True)
    base = cold["L4_01"]
    locked = lock_and_resolve(base,{"upper_chord":[100,100,6]},pigp_model=gp)
    require(locked.converged and locked.final.skeleton.design["sections"]["upper_chord"]==[100,100,6],
            "locked geometry failed")
    report,n = _diagnosis("L4_01_V_lock",locked.final.skeleton,base.contract,jobs,live=live)
    calls += n
    reports["L4_01_V_lock"] = report
    attach_verification(locked,report,original=base.final)
    require(locked.converged,f"locked design rejected {locked.final.review['violations']}")
    locked.skeleton_json = "docs/"+SK["L4_01"]
    _index_skeletons(locked,write=live or write_exchange)
    exported = {"L1_01":cold["L1_01"].final.skeleton,"L4_01":locked.final.skeleton}
    outputs = {SK[k]:sk.to_json().encode() for k,sk in exported.items()}
    for k,sk in exported.items():
        require(StructureSkeleton.from_json(outputs[SK[k]].decode())==sk,"skeleton exchange mismatch")
    require(set(reports)==set(JOBS) and len({r["rst_sha256"] for r in jobs.values()})==4,"four distinct jobs required")
    require(calls==4 if live else calls==0,"unexpected solver count")
    geometry = {}
    for k,sk in exported.items():
        intervals = [member_z_range(sk,m) for m in sk.members]
        zlo = min(min(a for a,b in intervals),min(n.z_mm for n in sk.nodes))
        zhi = max(max(b for a,b in intervals),max(n.z_mm for n in sk.nodes))
        require((zlo,zhi)==(-675.,675.) and sk.layout["portal_headroom_mm"]>=1800,"vehicle envelope")
        geometry[k] = dict(layout=sk.layout,outer_z_mm=[zlo,zhi],support_z_mm=sorted({p.z_mm for p in sk.supports}),
            portal_section_bht_mm=sk.design["sections"]["portal_frame"],
            p16=[dict(zone=p.zone,thickness_mm=p.thickness_mm,surface_node_ids=p.corner_node_ids,
                      bearing_node_ids=p.bearing_node_ids) for p in sk.plates if p.zone in P16],
            engineering_release=False)
    # Seal the actual implementation alongside the four separate binary receipts.
    scripts = ("skeleton_model","whole_vehicle_diagnostics","triad_closed_loop","run_step2b_demo",
               "_step2b_fem","_step2b_frame","_step2b_loads","_step2b_publication")
    hashes = {name+".py":file_sha(Path(__file__).with_name(name+".py")) for name in scripts}
    evidence = dict(source_sha256=hashes,geometry=geometry,schema_version="2B.2", engineering_release=False,
        provider="DeterministicMockProvider / step2b-physics-offline", cloud_calls=0,
        jobs=jobs, verification_summary=_verification_summary(reports),
        benchmark=list(READY_IDS), contracts=contracts, knowledge=kb.audit(),
        adjudications={k:l.receipt.to_dict() for k,l in cold.items()},
        question_ledgers={k:l.to_dict() for k,l in cold.items()}, lock_and_resolve=locked.to_dict(),
        reflective_memory=memory.snapshot(),memory_comparison=comparison,
        exports={k:dict(path="docs/"+SK[k],version=locked.final.version if k=="L4_01" else cold[k].final.version,
                        sha256=hashlib.sha256(outputs[SK[k]]).hexdigest(),skeleton_sha256=sk.skeleton_sha256,
                        engineering_release=False) for k,sk in exported.items()},
        archived=False, storage_policy="Local E only, explicit archive prohibition",
        calibration_dataset_sha256=file_sha(REPO/"ThesisExperiments/Ch5_CrossSectionDesign/wave4c_clean_dataset.csv"),
        calibration_n=len(gp.features), step2a_sha256=file_sha(DOCS/"wave5_step2a_cognition_evidence.json"),
        badges={"ANSYS_VERIFIED":"同骨架的静力与模态二进制已复核",
                "NORM_DIRECT":"直接规则、截面核算或未校准结构解析估算",
                "CALIBRATED_SURROGATE":"仅 Step 1 投影通过门控后的共形上界"})
    return evidence,outputs,calls


def artifacts(evidence, skeletons, *, qa=None):
    from IntelligentDesignEngine._step2b_publication import render, write_report
    svg,png = render(evidence,qa=qa)
    outputs = {**skeletons, FIGURE+".svg":svg,FIGURE+".png":png,REPORT:write_report(evidence).encode()}
    evidence["publication_sha256"] = {k:hashlib.sha256(blob).hexdigest() for k,blob in outputs.items()}
    outputs[EVIDENCE] = encode(evidence)
    return outputs


def publish(outputs,*,live):
    require(set(outputs)=={*SK.values(),EVIDENCE,REPORT,FIGURE+".png",FIGURE+".svg"} and
            DOCS.resolve()==DOCS,"publication boundary")
    missing = []
    for name,blob in outputs.items():
        path = DOCS/name
        if os.path.lexists(path):
            require(path.resolve()==path and path.is_file() and path.stat().st_nlink==1,"unsafe publication path")
            if path.read_bytes()==blob:
                continue
            require(live, "offline byte mismatch: "+name)
        require(live,"missing offline publication "+name)
        missing.append(name)
    if missing and live:
        # Save the pre-refresh bytes on E: before any replacement. Do not
        # touch unrelated documentation or backups from earlier executions.
        backup = _fresh("_step2b_previous")
        backup.mkdir()
        for name in missing:
            src = DOCS/name
            if src.is_file():
                with (backup/name).open("xb") as out:
                    out.write(src.read_bytes())
                require(file_sha(src)==file_sha(backup/name),"backup mismatch "+name)
    for name in missing:  # JSON receipt last
        path = DOCS/name
        stage = backup/(name+"."+os.urandom(8).hex()+".tmp")
        with stage.open("xb") as stream:
            stream.write(outputs[name])
        require(stage.read_bytes()==outputs[name],"staged file mismatch")
        os.replace(stage,path)
    for name,blob in outputs.items():
        require((DOCS/name).read_bytes()==blob,"publication readback failed: "+name)
    return len(missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-ansys",action="store_true")
    mode.add_argument("--offline",action="store_true")
    args = parser.parse_args()
    if args.run_ansys:
        ROOT.mkdir(exist_ok=True)
        QA.mkdir(exist_ok=True)
    require(ROOT.is_dir() and ROOT.resolve()==ROOT and QA.resolve()==QA,"unexpected result directory")
    os.environ["MPLCONFIGDIR"]=str(QA/"mpl")
    data,sk,calls = build_evidence(live=args.run_ansys)
    if args.run_ansys:
        manifest = _fresh_manifest()
        with manifest.open("xb") as stream:
            stream.write(encode(dict(jobs=data["jobs"],engineering_release=False)))
    outputs = artifacts(data,sk,qa=QA if args.run_ansys else None)
    changed = publish(outputs,live=args.run_ansys)
    print(json.dumps(dict(ok=True,engineering_release=False,mode="offline" if args.offline else "run-ansys",
                          new_solver_calls=calls,verified_batches=len(data["jobs"]),verified_files=len(outputs),
                          files_written=changed,evidence_sha256=file_sha(DOCS/EVIDENCE)),ensure_ascii=False))
    return 0


def _fresh_manifest():
    manifest = ROOT/"step2b_run_manifest.json"
    if manifest.exists():
        manifest = ROOT/("step2b_run_manifest_"+os.urandom(5).hex()+".json")
    return manifest


if __name__=="__main__":
    raise SystemExit(main())
