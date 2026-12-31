"""R2 independent face-pair replay, on the same hashed STEP as each deck."""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path
import subprocess
import sys
import time

from .bundle import read,digest,matches_repo_text
from .hierarchy import require
from .session import check_idle,exclusive_session,lock_temp
from .r2_worker import DOCS, ROOT, RUN_ID, VEHICLES, SCIENCE
from .schema import DEFAULT_TMP_DIR

WORKER=Path(__file__).resolve().parents[1]/"elevation_v1"/"_occt.py"


def command_for(uv, target, *, portable=False):
    """Only the script lives in the checkout. Preserve the actual inputs and working directory."""
    script="{repo}/"+WORKER.relative_to(ROOT).as_posix() if portable else str(WORKER)
    return [str(uv),"run","--offline","--no-project","--python",str(SCIENCE),
            "--script",script,str(target.parent),str(target),"--tube-faces"]


def measure(key):
    from .r2_physics import dsl,save,ac
    check_idle()
    status=ac.status()
    record=read(DOCS/(key+"_occt.json"))
    step=Path(record["step"])
    folder=step.parent
    worker_sha=digest(WORKER)
    target=folder/(RUN_ID+"_tube_faces_"+worker_sha[:12]+".json")
    receipt=DOCS/(key+"_tube_faces.json")
    require(Path(sys.executable)==SCIENCE and folder.resolve()==folder and folder.drive=="E:"
            and status["pending"]==0 and status["wlb"] and step.stem==VEHICLES[key] and
            digest(step)==record["occt"]["step_sha256"],"RHS work area")
    if target.exists():
        stored=read(receipt)
        require(Path(stored["raw"])==target and stored["raw_sha256"]==digest(target) and
                stored["worker_sha256"]==worker_sha,"unattributed OCCT result")
        return
    env=dict(dsl.h.show.environment(folder/"tmp"),UV_CACHE_DIR=str(Path(DEFAULT_TMP_DIR)/"uv-cache"),
             OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",OMP_NUM_THREADS="1")
    require(not any("KEY" in k or "TOKEN" in k for k in env),"worker isolation")
    command=command_for(dsl.h.show.UV,target)
    print("OCCT interface readback",key,flush=True)
    start=time.time()
    run=subprocess.run(command,env=env,cwd=folder,stdin=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    end=time.time()
    check_idle()
    require(run.returncode==0 and digest(WORKER)==worker_sha,"RHS readback failed")
    save(receipt,dict(vehicle=step.stem,step=str(step),physics_sha256=record["physics_sha256"],
                      command=command_for(dsl.h.show.UV,target,portable=True),
                      run_id=RUN_ID,start=start,end=end,raw=str(target),
                      raw_sha256=digest(target),worker_sha256=worker_sha,
                      **read(target)))


def verify(key,m,occt):
    from .r2_physics import dsl
    item=read(DOCS/(key+"_tube_faces.json"))
    target=Path(item["raw"])
    path=Path(occt["step"])
    require(item["command"]==command_for(dsl.h.show.UV,target,portable=True)
            and item["run_id"]==RUN_ID and item["vehicle"]==VEHICLES[key] and item["start"]<item["end"]
            and item["physics_sha256"]==m["physics_sha256"]==occt["physics_sha256"]
            and item["step_sha256"]==occt["occt"]["step_sha256"] and
            matches_repo_text(WORKER, item["worker_sha256"]) and Path(item["step"])==path
            and target.parent==path.parent and target.resolve()==target and
            item["raw_sha256"]==digest(target) and item["parts_sha256"]==m["parts_sha256"]
            and item["index_sha256"]==digest(path.parent/"index.json")
            and item["tubes"]==m["stock"]["count"] and item["tested"]>=len(item["pairs"])
            and all(item[k]==v for k,v in read(target).items()),"STEP face witness")
    direct={}
    for r in m["direct_welds"]:
        pair=tuple(sorted((r["part_i"],r["part_j"])))
        require(abs(direct.setdefault(pair,r["weld_access_angle_deg"])-r["weld_access_angle_deg"])<1.e-6,
                "nonparallel physical cut axes")
    def names(row):
        return tuple(sorted((row["a"],row["b"])))
    table={names(p):p for p in item["pairs"]}
    require(len(table)==len(item["pairs"]) and set(direct)<=table.keys(),"missing RHS interface")
    for pair,angle in direct.items():
        contact=table[pair]
        require(contact["angle_deg"]>=30. and abs(contact["angle_deg"]-angle)<1.e-6 and
                any(p["interface"]=="branch" and p["area_mm2"]>0 for p in contact["patches"]),
                "no positive tube end to wall overlap "+str(pair))
    patches=Counter()
    angles=[]
    for row in item["pairs"]:
        require(0<=row["distance_mm"]<=.0001,"distant tube pair")
        for face in row["patches"]:
            mode=face["interface"]
            require(mode in ("branch","side","butt") and math.isfinite(face["area_mm2"])
                    and face["area_mm2"]>0.,"invalid contact area")
            patches[mode]+=1
            if mode=="branch":
                angles.append(row["angle_deg"])
                require(row["angle_deg"]>=30.,"acute end to wall weld "+str(names(row)))
            elif mode=="butt":
                require(30.<=face["end_ray_deg"]<=180.,"acute end pair")
    return dict(sha256=digest(DOCS/(key+"_tube_faces.json")),tubes=item["tubes"],
                tested=item["tested"],contacts=len(table),patches=dict(patches),
                fe_distinct=len(direct),min_branch_deg=min(angles),
                min_primary_contact_mm2=min(sum(p["area_mm2"] for p in table[k]["patches"])
                                            for k in direct),
                max_axis_error_deg=max(abs(table[k]["angle_deg"]-ang) for k,ang in direct.items()),
                line_or_point_pairs=sum(not v["patches"] for v in table.values()),
                engineering_release=False)


if __name__=="__main__":
    lock_temp()
    with exclusive_session():
        for key in VEHICLES:
            measure(key)
        for key in VEHICLES:
            print(key,verify(key,read(DOCS/(key+"_m2.json")),read(DOCS/(key+"_occt.json"))),flush=True)
