"""Private v26 STA. Serial controls, first factory module, then one vehicle at a time."""
from __future__ import annotations

import argparse
import gc
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if __name__=="__main__" and not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    __package__="m4_cad_sw"

from . import builder
from .bundle import Bundle, digest, read, write
from .com_driver import SolidWorks2018ComBackend
from .hierarchy import require
from .schema import SW_PYTHON, DEFAULT_EXPORTS_DIR
from .session import check_idle, exclusive_session, lock_temp, wait_stopped

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT/"docs/l4_wave2/r2_flagships"
SCIENCE = Path(r"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe")
RUN_ID = "r2r3"
PROBE = "SubAsm_07_Splice_Bolts_J01"
VEHICLES = {"fish":"M1_L3_FISHBELLY_35_4M","custom":"C02_DEEP_TWIN_OBS_38M"}
IDS = dict(smoke="SMOKE_3",control="INTERFERENCE_CONTROL",compound="COMPOUND_CAP",**VEHICLES)


def absolute_gates(item):
    """Check absolute engineering targets independently of relative agreement."""
    m=item["summary"]
    target=5.5 if item.get("vehicle")==VEHICLES["fish"] else 6.
    require(0.<m["stress_mpa"]<=250. and 0.<m["peak_util"]<=1. and
            all(0.<=m[k]["ratio"]<=1. for k in ("live_arm","live_bay","total_arm","total_bay")) and
            m["rail_kn"]>=6. and m["seat_kn"]>0. and m["lambda_cr"]>=2.2
            and min(m["f1_walk_hz"],m["f1_brake_hz"])>0. and m["broadband_pass"] and
            item["frf"]["band_hz"]==[1.35,3.3] and
            0.<m["broadband_peak_acc"]==max(item["frf"][a+"2"]["m36"]["acc"] for a in "YZ")<=target,
            "native absolute response limits")


def serialized_gate():
    from .r2_interfaces import verify as verify_faces
    require(Path(sys.executable).resolve()==SCIENCE,"ANSYS interpreter")
    state = check_idle()
    audit = ROOT/"LlmWpfPrototype/Research/Storage/archive_results.py"
    status = json.loads(subprocess.check_output([str(SCIENCE),"-I","-B","-S","-X","utf8",
                                                str(audit),"--status"],cwd=ROOT))
    require(status["wlb"] and status["pending"]==0, "WLB not ready")
    input_hashes = {}
    for key, design in VEHICLES.items():
        q = read(DOCS/(key+"_m2.json"))
        require(not q["failures"] and q["vehicle"]==design and q["run_id"]==RUN_ID
                and q["dfm"]["passed"] and q["dfm"]["min_weld_angle_deg"]>=30.
                and not q["angles_below_30"] and q["stock"]["passed"]
                and q["metrics"]["support"]["passed"] and q["metrics"]["stability"]["passed"]
                and q["metrics"]["stability"]["slenderness"]["passed"],
                "M2 qualification")
        verify_faces(key,q,read(DOCS/(key+"_occt.json")))
        for suffix in ("_native", "_paired", "_integrated"):
            rec = read(DOCS/(key+suffix+".json"))
            absolute_gates(rec)
            log = rec["log"]
            archive = rec["archive"]
            root = Path(rec["folder"])
            require(rec["vehicle"]==design and rec["engineering_release"] is False and
                    rec["physics_sha256"]==q["physics_sha256"] and
                    log["exit_code"]==log["error_count"]==log["warning_count"]==0 and
                    rec["input_sha256"]==digest(root/"frame.inp") and
                    digest(root/"frame.err")==rec["files_sha256"]["frame.err"] and
                    read(root/"archive.json")==archive and archive["pending"]==0 and archive["files"] and
                    all(row["readback"] and (root/row["file"]).is_symlink() and
                        (root/row["file"]).stat().st_size==row["bytes"] for row in archive["files"]),
                    "native log, graph or archive verification "+design)
            require(rec["run_id"]==RUN_ID and rec["deck_loads"]["passed"]
                    and len(rec["paired"])==13 and len(rec["signed_buckling"])==216
                    and all(s["error_pct"]<10. for s in rec["signed_buckling"])
                    and rec["all_passed"] and all(r["passed"] and r["error_pct"]<r["limit_pct"]
                                                  for r in rec["paired"].values()),"native gate "+suffix)
            if suffix=="_integrated":
                require(rec["modal_basis"]=="M2_integrated_RHS" and len(rec["signed_buckling"])==216
                        and rec["all_passed"] and all(r["passed"] and r["error_pct"]<r["limit_pct"]
                                                      for r in rec["paired"].values()),
                        "missing independent matched run "+design)
            input_hashes[key+suffix] = rec["input_sha256"]
    # A rejected sensitivity study is never a production input. Require an archive
    # receipt for every completed local job before a native CAD worker can start.
    for folder in (Path(status["runs"])/"r2_flagships").iterdir():
        if not folder.is_dir() or not (folder/"frame.inp").exists():
            continue
        proof=read(folder/"archive.json")
        require(not (folder/"frame.lock").exists() and proof["pending"]==0 and
                all(r["readback"] for r in proof["files"]), "unarchived run "+folder.name)
    return dict(processes=state, pending=status["pending"], wlb=status["wlb"], decks=input_hashes)


def bundle_for(key, run_id=RUN_ID):
    folder = Path(DEFAULT_EXPORTS_DIR)/run_id
    path, = folder.glob(IDS[key]+"_????????????")
    bundle = Bundle(path)
    require(bundle.model.design_id==IDS[key], "foreign package")
    return bundle


def prerequisite(key, name=None):
    b = bundle_for(key)
    name = name or b.model.design_id
    result = b.load(name,b.paths[name])["evidence"]
    require(result["fixed_count"]==1 and result["mate_count"]>=2 and result["reopened_from_disk"]
            and result["force_rebuild3"] and result["rebuild"]["clean"], "unqualified prerequisite "+name)
    expected = 8000 if key=="control" else 0
    require(abs(result["interference"]["volume_mm3"]["vehicle"]-expected)<.01,"control failure")


def perform(driver,b,stage,key):
    if stage=="regen":
        from .regeneration import investigate
        return investigate(driver,b)
    if stage=="pilot":
        require(key=="fish","pilot must precede production")
        nodes = [b.by_name[PROBE]]
    elif stage=="references":
        nodes = b.package["reference_tree"]
    else:
        nodes = b.nodes
    if stage in ("pilot","build","parts","references"):
        builder.build_parts(driver,b,b.part_keys(nodes))
        if stage!="parts":
            for node in nodes:
                builder.build_module(driver,b,node,node["name"]==PROBE)
    elif stage in ("views","step"):
        from .views import deliver
        deliver(driver,b,stage)


def run(stage,key,run_id=RUN_ID):
    require(Path(sys.executable).resolve()==Path(SW_PYTHON).resolve(),"dedicated CAD interpreter")
    b = bundle_for(key,run_id)
    if key!="smoke":
        prerequisite("smoke")
    if key in VEHICLES:
        prerequisite("control")
        if stage!="pilot":
            prerequisite("fish",PROBE)
        if key=="custom":
            prerequisite("fish")
    with exclusive_session():
        gate = json.loads(subprocess.check_output([str(SCIENCE),"-B",str(Path(__file__).resolve()),"permit"],
                                                 cwd=ROOT))
        check_idle()
        start = time.monotonic()
        def log(event,**fields):
            entry = dict(event=event,elapsed_s=round(time.monotonic()-start,3),
                         unix_time=time.time(),worker_pid=os.getpid(),stage=stage,**fields)
            with (b.folder/"events.jsonl").open("a",encoding="utf8") as out:
                print(json.dumps(entry,ensure_ascii=False),file=out,flush=True)
            if event in ("connected","launch","new_assembly","audited","interference","parts_ready",
                         "export_step","failure","stopped","capture","regen_test","rebuilding","reopen") or (
                         event=="build_part" and fields["index"]%20==1):
                print(event,fields,flush=True)
        log("serial_gate",**gate)
        driver = SolidWorks2018ComBackend(launch_if_closed=True,log=log)
        try:
            meta = driver.ensure_session()
            perform(driver,b,stage,key)
        except Exception as exc:
            log("failure",message=str(exc)[:1200])
            raise
        finally:
            driver.shutdown()
            gc.collect()
            if driver.process:
                require(wait_stopped(driver.process.pid,90),"private SW process still exiting")
                log("stopped",pid=driver.process.pid,after=check_idle())
        write(b.folder/("session_"+stage+".json"),
              dict(gate=gate,session=meta,stage=stage,exited=True,elapsed_s=time.monotonic()-start,
                   engineering_release=False))


if __name__=="__main__":
    lock_temp()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=["permit","pilot","build","parts","references","views","step","regen"])
    parser.add_argument("key",choices=list(IDS),nargs="?")
    parser.add_argument("--run-id",default=RUN_ID)
    args=parser.parse_args()
    if args.stage=="permit":
        print(json.dumps(serialized_gate()))
    else:
        run(args.stage,args.key,args.run_id)
