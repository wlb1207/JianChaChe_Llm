"""Fixed-interface section choice with a frequency range including mode two."""
from __future__ import annotations

from dataclasses import asdict,replace
import gc
import math
from pathlib import Path
import sys

import numpy as np

from . import r2_physics as rp
from .bundle import digest,read
from .hierarchy import require
from .session import check_idle,exclusive_session,lock_temp
from .r2_worker import SCIENCE,RUN_ID,DOCS

PREVIOUS=DOCS/"M1_band_comparison.json"
TABLE=DOCS/"M1_band_sections.json"
STUDIES=("native","paired","integrated")


def preserve():
    """Seal the current clean, but superseded, control before changing section."""
    if PREVIOUS.exists():
        return history()
    m=read(DOCS/"fish_m2.json")
    step=read(DOCS/"fish_occt.json")
    auxiliary=read(DOCS/"additional_occt.json")["cases"]["prototype"]
    jobs={s:read(DOCS/("fish_"+s+".json")) for s in STUDIES}
    info=dict(run_id=RUN_ID,accepted=False,engineering_release=False,
              reason="Linear HREC, 2% damping, extended 1.20-3.50 Hz peak above 5.5",
              initial_m2=m,occt=step,prototype=auxiliary,studies=jobs)
    verify_control(info)
    rp.save(PREVIOUS,info)
    return history()


def verify_control(original,verify_files=False):
    from .proof import verify_native
    m=original["initial_m2"]
    step=original["occt"]
    other=original["prototype"]
    proto=Path(other["path"])/(other["vehicle"]+".step")
    old=read(DOCS/"axial_only_diagnostic.json")["vehicles"]["fish"]
    require(original["run_id"]==m["run_id"]==RUN_ID and original["accepted"] is False
            and step["physics_sha256"]==old["physics_sha256"]==m["physics_sha256"]
            and digest(Path(step["step"]))==step["occt"]["step_sha256"] and
            digest(proto)==other["occt"]["step_sha256"] and
            set(original["studies"])==set(STUDIES),"M1 predecessor inventory")
    for job in original["studies"].values():
        verify_native(job,m,verify_files=verify_files)
    linear=original["studies"]["paired"]
    require(linear["paired"]["peak"]["native"]<5.5<linear["extended_frf"]["Z2"]["m36"]["acc"]
            and linear["extended_frf"]["band_hz"]==[1.2,3.5],"M1 control frequency bracket")


def history(verify_files=False):
    original=read(PREVIOUS)
    verify_control(original,verify_files)
    return original


def measure(s):
    layout,shop,items,g,signature=rp.mechanics.prepare(s)
    basis=rp.mechanics.factor(s,g)
    hz,phi=basis["walking"][2:]
    require(hz[-1]>3.5 and 1.0<hz[1]<3.5,"second mode outside verification band")
    grid=np.unique(np.r_[np.linspace(1.,3.5,10001),np.clip(hz,1.,3.5)])
    w=grid[:,None]
    P=np.array([phi[ids,axis].mean(0) for axis in (2,1) for ids in rp.mechanics.md.platform(g)])
    def peak(pct):
        response=abs((-w*w/(hz**2-w*w+.02j*pct*w*hz))@(P*P).T)
        i,j=np.unravel_index(response.argmax(),response.shape)
        return response[i,j],grid[i]
    one,_=peak(1.)
    two,drive=peak(2.)
    stats,fields,_=rp.mechanics.analyze(s,g,basis=basis,band_response=rp.screen.widened)
    dfm,_=rp.wave.audit_dfm(g,basis,fields,s)
    require(rp.stability_checks.stock_audit(items,s.registry())["passed"],"non-stock section trial")
    return dict(physics_sha256=signature,parts_sha256=rp.dsl.seal(shop),
                spec_sha256=rp.dsl.seal(asdict(s)),kg=g["kg"],f1=hz[0],f2=hz[1],
                peak=max(v["acc"] for v in stats["frf"].values()),expanded_peak=two,drive=drive,
                expanded_1pct=one,direct_deg=dfm.min_weld_angle_deg,dfm=bool(dfm.passed),
                wall_mm=s.root[2],root_depth_delta_mm=s.root_depth_delta_mm,
                stress_mpa=stats["stress_mpa"],arm_ratio=stats["live_arm"],engineering_release=False)


def series():
    chosen,_=rp.profile("fish")
    for thickness,h in ((6,580),(8,580),(8,400),(8,300),(8,200)):
        section=(160,80,thickness)
        yield replace(chosen,leg=section,root=section,outer=section,root_depth_delta_mm=h)


def sweep():
    control=preserve()
    rows=[]
    for s in series():
        row=measure(s)
        rows.append(row)
        print("M1",row["wall_mm"],row["root_depth_delta_mm"],row["f1"],row["expanded_peak"],
              row["stress_mpa"],row["dfm"],flush=True)
        gc.collect()
    require(rows[0]["physics_sha256"]==control["initial_m2"]["physics_sha256"],"M1 control changed")
    rp.save(TABLE,dict(vehicle=rp.FISH,run_id=RUN_ID,engineering_release=False,band_hz=[1.,3.5],
                       nominal_band_hz=[1.35,3.3],previous_sha256=digest(PREVIOUS),trials=rows))


def verify(m,replay=False):
    past=history(replay)
    study=read(TABLE)
    rows=study["trials"]
    specs=list(series())
    selected=rows[-1]
    require(study["vehicle"]==m["vehicle"]==rp.FISH and study["run_id"]==RUN_ID and
            study["band_hz"]==[1.,3.5] and study["nominal_band_hz"]==[1.35,3.3] and
            study["previous_sha256"]==digest(PREVIOUS) and
            [r["spec_sha256"] for r in rows]==[rp.dsl.seal(asdict(s)) for s in specs] and
            rows[0]["physics_sha256"]==past["initial_m2"]["physics_sha256"]!=m["physics_sha256"] and
            selected["spec_sha256"]==rp.dsl.seal(m["spec"]) and
            selected["parts_sha256"]==m["parts_sha256"] and selected["physics_sha256"]==m["physics_sha256"]
            and all(math.isclose(selected[k],m["metrics"][k],rel_tol=1.e-6) for k in ("peak","stress_mpa","kg"))
            and selected["f1"]>rows[0]["f1"] and selected["dfm"] and selected["direct_deg"]>=30.
            and selected["expanded_peak"]==min(r["expanded_peak"] for r in rows)<5.5,
            "M1 frequency sensitivity inventory")
    if replay:
        for spec,row in zip(specs,rows,strict=True):
            for k,x in measure(spec).items():
                valid=(math.isclose(row[k],x,rel_tol=1.e-6) if isinstance(x,(float,np.floating))
                       else row[k]==x)
                require(valid,"M1 section sweep changed "+k)
            gc.collect()
    prior={k:max(job["extended_frf"][a+"2"]["m36"]["acc"] for a in "YZ")
           for k,job in past["studies"].items()}
    return dict(study,prior_extended_2pct=prior),past["studies"]["native"]


if __name__=="__main__":
    lock_temp()
    with exclusive_session():
        check_idle()
        require(Path(sys.executable)==SCIENCE,"wrong M1 trial interpreter")
        sweep()
