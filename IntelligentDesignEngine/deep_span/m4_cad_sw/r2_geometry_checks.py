"""Serial B-Rep witnesses needed by the R1 regression and the optional short tower."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
import gc
from pathlib import Path

from . import r2_physics as rp
from .session import check_idle, exclusive_session, lock_temp

ac, dsl = rp.ac, rp.dsl


def configurations():
    raw, env = rp.profile("raw")
    yield "raw",raw,env
    yield "f06",dsl.level3_fleet()[3],None
    fish,_ = rp.profile("fish")
    yield "prototype",replace(fish,tower_width_mm=950.,boarding_flap=True),None
    yield "legacy",dsl.fleet()[4],None


def witness(label,spec,envelope,live=False):
    with rp.stock_custom_profile(envelope) if envelope else nullcontext():
        layout,shop=dsl.fabricate(spec)
    folder=dsl.cad_folder(shop)
    ac.require(folder.resolve()==folder and folder.is_relative_to(rp.RUN.parent),"auxiliary path")
    route=dict(route=rp.walk_path(layout,spec),body=spec.access.body,
           tolerance=spec.access.fabrication_mm,sides=layout["sides"],paths=layout["paths"],
           cuts=layout["cuts"],engineering_release=False)
    if live:
        folder.mkdir(parents=True,exist_ok=True)
        print("OCCT",label,folder,flush=True)
        ac.put(folder/"parts.json",shop)
        ac.put(folder/"walk.json",route)
        check_idle()
        rp.run_occt_worker(folder,Path(dsl.h.__file__).with_name("_occt.py"))
        check_idle()
    ac.require(ac.sha(folder/"walk.json")==dsl.seal(route),"walk replay "+label)
    proof,contacts,cut,access=(ac.read(folder/(i+".json")) for i in ("occt","contacts","cut","access"))
    step=folder/(spec.name+".step")
    ac.require(proof["parts_sha256"]==dsl.seal(shop)==ac.sha(folder/"parts.json")
               and proof["step_sha256"]==ac.sha(step)==contacts["step"]==cut["step_sha256"]==access["step"]
               and ac.sha(folder/"cut.json")==proof["cut_sha256"]
               and access["walk_sha256"]==ac.sha(folder/"walk.json")
               and proof["internal_mm3"]==proof["bridge_mm3"]==proof["reference_reference_mm3"]==0.
               and contacts["sizes"]==[len(cut["items"])] and not contacts["isolated"]
               and all(access["endpoint_checks"]) and not access["hits"],"auxiliary OCCT "+label)
    return dict(path=str(folder),vehicle=spec.name,occt=proof,components=contacts["sizes"],
                endpoints=access["endpoint_checks"],hits=access["hits"],tower_width_mm=layout["sides"]["left"]["width"],
                boarding_flap=getattr(spec,"boarding_flap",False),engineering_release=False)


def verify():
    report=ac.read(rp.DOCS/"additional_occt.json")
    actual={label:witness(label,spec,env) for label,spec,env in configurations()}
    ac.require(report==dict(cases=actual,engineering_release=False),"additional STEP witnesses")
    return report


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels",nargs="*")
    selected=parser.parse_args().labels
    ac.require(set(selected)<={k for k,*_ in configurations()},"unknown case")
    lock_temp()
    with exclusive_session():
        check_idle()
        result={}
        for label,spec,env in configurations():
            result[label]=witness(label,spec,env,live=not selected or label in selected)
            gc.collect()
        rp.save(rp.DOCS/"additional_occt.json",dict(cases=result,engineering_release=False))
