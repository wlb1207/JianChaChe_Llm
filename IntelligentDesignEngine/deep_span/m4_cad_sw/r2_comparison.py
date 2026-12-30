"""Controlled M2 modal comparisons on the current cut geometry, no native workers."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace, asdict
import gc
import math
from pathlib import Path

from . import r2_physics as rp
from .bundle import read, digest
from .hierarchy import require
from .session import check_idle, exclusive_session, lock_temp

TABLE = rp.DOCS/"bracing_comparison.json"
GUIDES = rp.DOCS/"C02_guide_sensitivity.json"
TOWERS = rp.DOCS/"tower_moments.json"


def measured_towers(folder,sha):
    """Independent BEAM188 end-force envelopes including non-parked cases."""
    import numpy as np
    from ..m1_physics import results
    source=folder/"static0.rst"
    require(folder.parent==rp.RUN and folder.resolve()==folder and digest(source)==sha,
            "unexpected tower result file")
    beams=read(folder/"graph.json")["beams"]
    cases=read(folder/"audit.json")["cases"]
    tower=[i for i,b in enumerate(beams) if b["kind"]=="tower post"]
    rst=results.reader.read_binary(str(source))
    require(tower and len(cases)==216 and np.array_equal(rst.time_values,np.arange(1,217)),
            "tower history length")
    rows=[]
    for j,c in enumerate(cases):
        raw=rp.ac.fem._read_elements(rst,j,"EMS",len(beams))
        # Match the original single-precision SMISC resultant before unit conversion.
        mag,i,offset=max((float(np.hypot(*raw[i][k:k+2])),i,k) for i in tower for k in (1,14))
        my,mz=map(float,raw[i][offset:offset+2])
        rows.append(dict(state=c["case"],kind=c["kind"],part=beams[i]["part"],element=i+1,
                         end="I" if offset==1 else "J",my_nmm=my,mz_nmm=mz,moment_knm=mag/1.e6))
    return dict(folder=str(folder),static_sha256=sha,states=rows,engineering_release=False)


def tower_ledger():
    """Bind the two prior paths to the recorded Git blobs, never to a name search."""
    import hashlib
    import json
    import subprocess
    base=read(rp.DOCS/"b787360_baseline.json")["vehicles"]
    studies={}
    for key in ("fish","custom"):
        name=key+"_integrated.json"
        raw=subprocess.check_output(["git","show","b787360:docs/l4_wave2/r2_flagships/"+name],
                                    cwd=rp.DOCS.parents[2])
        require(hashlib.sha256(raw).hexdigest()==base[key]["source_sha256"][name],"prior evidence hash")
        studies[key]={}
        for label,row in (("b787360",json.loads(raw)),("r2r3",read(rp.DOCS/name))):
            studies[key][label]=measured_towers(Path(row["folder"]),row["files_sha256"]["static0.rst"])
            print("Tower SMISC replay",key,label,len(studies[key][label]["states"]),flush=True)
    rp.save(TOWERS,dict(studies=studies,engineering_release=False))


def tower_summary(key,m,replay=False):
    ledger=read(TOWERS)["studies"][key]
    base=read(rp.DOCS/"b787360_baseline.json")["vehicles"][key]
    final=read(rp.DOCS/(key+"_integrated.json"))
    result={}
    for label,sha,reference in (
        ("b787360",base["integrated_static_sha256"],base["integrated_tower_park"]),
        ("r2r3",final["files_sha256"]["static0.rst"],final["section_force_check"]["tower_park"])):
        s=ledger[label]
        rows=s["states"]
        parked=[t for t in rows if t["kind"]=="LC5"]
        require(s["static_sha256"]==sha and len(rows)==216 and len(parked)==12
                and len({v["state"] for v in rows})==216
                and all(math.isclose(v["moment_knm"],math.hypot(v["my_nmm"],v["mz_nmm"])/1.e6,
                                     rel_tol=1.e-7) for v in rows),"tower step mismatch")
        if replay:
            require(measured_towers(Path(s["folder"]),sha)==s,"tower binary mismatch")
        peak=max(parked,key=lambda v:v["moment_knm"])
        require(peak["moment_knm"]==reference["moment_knm"],"tower parking envelope changed")
        result[label]=dict(parked=peak,all_states=max(rows,key=lambda v:v["moment_knm"]))
    require(ledger["r2r3"]["folder"]==final["folder"] and
            all(a["state"]==b["state"] and math.isclose(a["moment_knm"],b["tower"]["moment_knm"],
                                                        rel_tol=1.e-5,abs_tol=1.e-6)
                for a,b in zip(ledger["r2r3"]["states"],m["metrics"]["signed_static"],strict=True)),
            "integrated and M2 tower envelopes differ")
    return result


def wind_attribution(layout,g,basis,fields):
    """M2-only LC5 difference experiment. The production load book stays immutable.

    Exchange the distributed pressure for a statically equivalent pair at
    the windward end. The correction has zero force and zero first moment,
    so neither the rail datum couple nor the other actions are changed.
    """
    import numpy as np
    xyz=g["nodes"]
    posts=[j for j,b in enumerate(g["beams"]) if b["kind"]=="tower post"]
    points=np.array(sorted({g["beams"][j][end]-1 for j in posts for end in ("i","j")}))
    history=rp.mechanics.states(g)
    parked=[i for i,(_,name) in enumerate(history) if g["info"][name]["kind"]=="LC5"]
    require(len(parked)>0 and all(g["info"][history[i][1]]["boundary"]=="braking" for i in parked),
            "parking attribution needs the parked boundary")
    F=np.zeros((len(xyz),6,2))
    witnesses=[]
    for k,side in enumerate(("left","right")):
        sign=1-2*k
        frame=g["wind_screens"][str(sign)]
        s=layout["sides"][side]
        x=s["base_x"]+s["sign"]*(s["width"]-40.)
        nodes=[]
        for z in (-650.,650.):
            p=np.array([x,frame["cp_y"],z+frame["cp_z"]])
            j=points[np.argmin(np.linalg.norm(xyz[points]-p,axis=1))]
            load=np.array([.5,0.,0.])
            F[j,:,k]+=np.r_[load,np.cross(p-xyz[j],load)]
            nodes.append(int(j+1))
        for t in frame["nodes"]:
            F[t["node"]-1,[0,4,5],k]-=np.array([t["area_m2"],t["my"],t["mz"]])/frame["area_m2"]
        q=F[:,:,k]
        residual=np.r_[q[:,:3].sum(0),(np.cross(xyz,q[:,:3])+q[:,3:]).sum(0)]
        require(len(set(nodes))==2 and all(xyz[i-1,0]*s["sign"]>0 for i in nodes)
                and abs(residual).max()<1.e-8,"counterfactual wind wrench")
        witnesses.append(dict(sign=sign,tower_nodes=nodes,distributed_nodes=frame["node_count"],
                              residual_per_n=residual.tolist()))
    dofs,R=basis["dofs"],basis["R"]
    rhs=np.zeros((basis["K"].shape[0],2))
    np.add.at(rhs,dofs,R.transpose(0,2,1)@F)
    free,lu=basis["braking"][:2]
    delta=np.zeros_like(rhs)
    delta[free]=lu.solve(rhs[free])
    unit=(R@delta[dofs]).transpose(2,0,1)
    loads=np.array([g["info"][history[i][1]]["wind_n"] for i in parked])
    require(set(np.sign(loads))=={-1.,1.},"missing parking direction")
    trial=fields[parked]+unit[(loads<0.).astype(int)]*loads[:,None,None]
    def peaks(u):
        forces=rp.logistics.signed_resultants(g,basis,u)[posts]
        return np.hypot(forces[:,:,1],forces[:,:,2]).max(axis=(0,1))/1.e6
    before,after=peaks(trial),peaks(fields[parked])
    rows=[]
    for i,q,a,b in zip(parked,loads,before,after,strict=True):
        d,name=history[i]
        rows.append(dict(state=f"{d}/{name}",wind_n=q,pair_knm=a,distributed_knm=b))
    return dict(scope="M2 LC5 static superposition at equal wind force and centre of pressure",
                audit=witnesses,cases=rows,pair_knm=max(before),distributed_knm=max(after),
                engineering_release=False)


def guide_trials():
    """Vary only the two equalizer springs under each rail. No native solver."""
    spec,(layout,shop,parts,base,signature)=rp.prepare("custom")
    history=rp.mechanics.states(base)
    trials=[]
    for k in (25.,20.,15.,10.):
        test=replace(spec,rails=replace(spec.rails,kn_mm=k))
        g=dict(base,spring=k*500.)
        basis=rp.mechanics.factor(test,g)
        stats,field,modal=rp.mechanics.analyze(test,g,basis=basis,band_response=rp.screen.widened)
        contact=rp.stability_checks.support_audit(g,basis,field,history,2.)
        ratios=rp.utilization(test,stats,24000.)
        totals=[rp.mechanics.NORM.limits(u[:,1],g,True) for u in field]
        trials.append(dict(kn_mm=k,spring_n_mm=g["spring"],peak=max(t["acc"] for t in stats["frf"].values()),
                           hz=list(stats["hz"][:3]),stress_mpa=stats["stress_mpa"],
                           rail_kn=stats["rail_kn"],seat_kn=stats["seat_kn"],
                           worst_rail_kn=min(u["worst_rail"]["min_rail_kn"] for u in contact["scenarios"]),
                           worst_seat_kn=min(u["worst_seat"]["min_seat_kn"] for u in contact["scenarios"]),
                           max_component_mm=abs(field[:,:,:3]).max(),
                           total_arm_ratio=max(s["arm_ratio"] for s in totals),
                           total_bay_ratio=max(s["bay_ratio"] for s in totals),
                           failed_nominal=[j for j,v in ratios.items() if v>1.],
                           engineering_release=False))
        del basis,stats,field,modal,contact
        gc.collect()
    return dict(parts_sha256=rp.dsl.seal(shop),selected_physics_sha256=signature,
                selected_kn_mm=spec.rails.kn_mm,
                method="M2 guide travel and vertical stiffness sensitivity. Only selected case sent to v180.",
                trials=trials,engineering_release=False)


def guide_summary(m2,replay=False):
    study=read(GUIDES)
    rows=study["trials"]
    require(study["selected_physics_sha256"]==m2["physics_sha256"]
            and study["parts_sha256"]==m2["parts_sha256"]
            and [r["kn_mm"] for r in rows]==[25.,20.,15.,10.],"guide trial provenance")
    selected,=[r for r in rows if r["kn_mm"]==study["selected_kn_mm"]]
    require(m2["spec"]["rails"]["kn_mm"]==selected["kn_mm"] and not selected["failed_nominal"]
            and math.isclose(selected["peak"],m2["metrics"]["peak"],rel_tol=1.e-6)
            and selected["worst_rail_kn"]>=6. and selected["worst_seat_kn"]>0.
            and max(selected["total_arm_ratio"],selected["total_bay_ratio"])<=1.,"guide trial selection")
    if replay:
        actual=guide_trials()
        for measured,saved in zip(actual["trials"],rows,strict=True):
            for k,x in measured.items():
                if k=="hz":
                    ok=all(math.isclose(a,b,rel_tol=1.e-6) for a,b in zip(x,saved[k],strict=True))
                elif k in ("engineering_release","failed_nominal"):
                    ok=x==saved[k]
                else:
                    ok=math.isclose(x,saved[k],rel_tol=1.e-6)
                require(ok,"guide trial changed "+k)
    return study


def variants(key):
    chosen,_ = rp.profile(key)
    standard=replace(chosen,sway_section=())
    stock=replace(standard,stay_section=(80,60,5))
    yield "X pairs only",replace(standard,portal_stays="transverse_x")
    if standard!=stock:
        yield "Spatial 80 x 60 x 5",stock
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
        rp.save(GUIDES,guide_trials())
        tower_ledger()
        guide_summary(read(rp.DOCS/"custom_m2.json"))
        for key in table["vehicles"]:
            summary(key,read(rp.DOCS/(key+"_m2.json")))


if __name__=="__main__":
    run()
