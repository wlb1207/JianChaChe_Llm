"""Controlled M2 modal comparisons on the current cut geometry, no native workers."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace, asdict
import gc
import math

from . import r2_physics as rp
from .bundle import read, digest
from .hierarchy import require
from .session import check_idle, exclusive_session, lock_temp

TABLE = rp.DOCS/"bracing_comparison.json"


def variants(key):
    chosen,_ = rp.profile(key)
    standard=replace(chosen,sway_section=())
    stock=replace(standard,stay_section=(79,59,5))
    yield "X pairs only",replace(standard,portal_stays="transverse_x")
    if standard!=stock:
        yield "Spatial 79 x 59 x 5",stock
    yield "Spatial, standard lower braces",standard
    yield "Selected",chosen


def measure(key,name,spec):
    _,env = rp.profile(key)
    with rp.stock_custom_profile(env) if env else nullcontext():
        layout,shop,_,g,signature=rp.mechanics.prepare(spec)
    basis=rp.mechanics.factor(spec,g)
    response=rp.screen.widened(g,*basis["walking"][2:])
    return dict(case=key,label=name,spec_sha256=rp.dsl.seal(asdict(spec)),
                physics_sha256=signature,parts_sha256=rp.dsl.seal(shop),
                frames=rp.ssot_audit.audit_stays(spec,layout,shop["parts"]),
                portal_stays=spec.portal_stays,stay_section=list(spec.stay_section),
                sway_zones=list(spec.sway_zones),sway_section=list(spec.sway_section),
                kg=float(g["kg"]),hz=list(map(float,basis["walking"][2][:3])),
                frf=response,peak=max(float(a["acc"]) for a in response.values()),
                engineering_release=False)


def summary(key,m2,replay=False):
    study=read(TABLE)
    rows=study["vehicles"][key]
    specs=list(variants(key))
    require([r["label"] for r in rows]==[label for label,_ in specs] and
            study["band_hz"]==[1.35,3.3] and study["damping_pct"]==2. and
            study["engineering_release"] is False,"bracing comparison scope")
    for row,(label,spec) in zip(rows,specs):
        require(row["spec_sha256"]==rp.dsl.seal(asdict(spec)) and
                row["engineering_release"] is False and row["case"]==key and
                set(row["frf"])=={"Y","Z"} and row["peak"]==max(r["acc"] for r in row["frf"].values())
                and all(r["damping_pct"]==2. for r in row["frf"].values()),"bracing comparison")
        if replay:
            actual=measure(key,label,spec)
            for k,v in actual.items():
                if k=="frf":
                    for axis,r in v.items():
                        for metric,val in r.items():
                            found=row[k][axis][metric]
                            require(found==val if isinstance(val,str) else math.isclose(found,val,rel_tol=1.e-6),
                                    "bracing FRF drift "+metric)
                elif k=="hz":
                    require(len(v)==len(row[k]) and all(math.isclose(a,b,rel_tol=1.e-6)
                            for a,b in zip(v,row[k])),"frequency drift")
                elif k in ("peak","kg"):
                    require(math.isclose(row[k],v,rel_tol=1.e-6),"comparison drift "+k)
                else:
                    require(row[k]==v,"bracing provenance drift "+k)
            gc.collect()
    selected=rows[-1]
    require(selected["physics_sha256"]==m2["physics_sha256"] and
            selected["parts_sha256"]==m2["parts_sha256"] and
            math.isclose(selected["kg"],m2["metrics"]["kg"],rel_tol=1.e-9) and
            math.isclose(selected["peak"],m2["metrics"]["peak"],rel_tol=1.e-6),
            "chosen recipe does not replay")
    delta=selected["frf"]["Z"]["acc"]-rows[-2]["frf"]["Z"]["acc"]
    return dict(rows=rows,lower_brace_delta_z=delta,relative_change_pct=100*delta/rows[-2]["frf"]["Z"]["acc"],
                sha256=digest(TABLE),engineering_release=False)


def run():
    lock_temp()
    with exclusive_session():
        check_idle()
        table=dict(band_hz=[1.35,3.30],damping_pct=2.,vehicles={},engineering_release=False)
        for key in ("fish","custom"):
            rows=table["vehicles"][key]=[]
            for name,spec in variants(key):
                row=measure(key,name,spec)
                print(key,name,f'{row["kg"]:.2f} kg    peak {row["peak"]:.6f}',flush=True)
                rows.append(row)
                gc.collect()
        rp.save(TABLE,table)
        for key in table["vehicles"]:
            summary(key,read(rp.DOCS/(key+"_m2.json")))


if __name__=="__main__":
    run()
