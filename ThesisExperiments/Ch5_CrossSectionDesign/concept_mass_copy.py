"""Mass-only G04 concept. No MAPDL launch, no CAD-domain promotion and no bearing file.

Build a separate SolidWorks take-off: preserve both portals and all P17/P18
lugs, extend seven families of long parts, translate the outer geometry, and
insert three transverse frames plus three diagonal pairs and plan ties on
each side. Placement is fixed and its joints have no fabrication approval.
"""
from collections import Counter
import json
from pathlib import Path
import shutil
import sys

from design_contract import design_bytes, design_hash
from interference_diff import compare_files, DEFAULT_BASELINE
from native_edit_audit import _bind, _verify_dependencies, cad_files
from solver_execution_lock import solver_execution_lock
from wave2c_native import ROOT, STUDY, design_for
from wave2_native import TOP, TRUSS1, adapter, owned, folder_for, save, digest


def center(r):
    b=r["bounds_mm"]
    return [(b[k]+b[k+3])/2 for k in range(3)]


def positioned(r,z,*,filename=None,bb=None,scale=1.):
    """Place the local solid centre, not the arbitrary part origin, on the new station."""
    from continuous_midspan import rotate_plan_diagonal_matrix
    m=r["matrix"]
    target=center(r)
    local=[sum((target[j]-m[9+j]*1000)*m[3*i+j] for j in range(3)) for i in range(3)]
    R=[m[3*i:3*i+3] for i in range(3)]
    if filename and Path(filename).name.startswith("21-方管-flat"):
        R=rotate_plan_diagonal_matrix(m[:9],scale)
    if bb:
        local=[(bb[k]+bb[k+3])/2 for k in range(3)]
    target[2]=z
    translation=[(target[j]-sum(local[i]*R[i][j] for i in range(3)))/1000 for j in range(3)]
    return dict(source_name=r["name"],path=str(filename or r["path"]),
                matrix=[*R[0],*R[1],*R[2],*translation,1.,0.,0.,0.])


def extend(sw,g,root,d,ev):
    from native_inner_bays import (adjust_long_part,adjust_side_diagonal,adjust_plan_diagonal,top_layout,
                                  _capture_assembly,_rebuild_assembly_from_placements,_save_doc,_open_part_rw)
    from native_feature_audit import feature_audit
    length=d["custom_outer_flat_mm"]
    pitch=length/3.
    scale=pitch/1050.
    sw.CloseAllDocuments(True)
    _verify_dependencies(sw,g,root,TOP)
    top=_bind(sw,g,root/TOP)
    roots,parts=_capture_assembly(sw,top,ev,"top_before")
    placements=top_layout(roots,parts,length)
    for item in placements:
        if "门架图" in item["source_name"]:
            item["matrix"][11]-=item["shift_z_mm"]/1000
            item["shift_z_mm"]=0.
    sw.CloseAllDocuments(True)
    t1=_bind(sw,g,root/TRUSS1)
    _,parts=_capture_assembly(sw,t1,ev,"t1_before")
    sw.CloseAllDocuments(True)
    z0,=[center(row)[2] for row in parts if Path(row["path"]).name.startswith("35-花")]
    bounds={}
    changes=[]
    for rel,dims in g.TRUSS1_PARTS:
        path=root/rel
        if path.resolve()!=path:
            raise ValueError("External part")
        doc=_open_part_rw(sw,path)
        row=adjust_long_part(doc,rel,dims,length)
        _save_doc(doc)
        bounds[path.name]=row["after_bounds_mm"]
        changes.append(row)
        sw.CloseDoc(str(g._get(doc,"GetTitle")))
    derived={}
    for number in (7,21):
        r=next(v for v in parts if Path(v["path"]).name.startswith(f"{number}-方管"))
        src=Path(r["path"]).resolve()
        dst=root/"桁架1"/f"{number}-方管-flat.SLDPRT"
        if not src.is_relative_to(root) or dst.exists():
            raise ValueError("Use a new concept target")
        shutil.copy2(src,dst)
        doc=_open_part_rw(sw,dst)
        row=(adjust_side_diagonal(doc,dst,scale,d["web_mm"]) if number==7 else
             adjust_plan_diagonal(doc,dst,r["matrix"],scale))
        _save_doc(doc)
        changes.append(row)
        derived[number]=(dst,row["after_bounds_mm"])
        sw.CloseDoc(str(g._get(doc,"GetTitle")))
    shifted=[]
    counts=Counter()
    for r in parts:
        filename=Path(r["path"]).name
        number=int(filename.split("-")[0])
        z=center(r)[2]
        dist=abs(z-z0)
        sign=1 if z>z0 else -1
        if filename in bounds:
            shifted.append(positioned(r,z,bb=bounds[filename]))
        else:
            move=dist>2100.5 and number not in (17,18)
            shifted.append(positioned(r,z+sign*length if move else z))
        if number in (6,15,20) and abs(dist-2100)<.1:
            for k in (1,2,3):
                shifted.append(positioned(r,z+sign*k*pitch))
                counts[number]+=1
        if number in derived and dist<2100:
            outer=dist>1050
            dst,bb=derived[number]
            mid=1575. if outer else 525.
            for k in ((1,3) if outer else (2,)):
                station=2100.+pitch*(k-.5)+(dist-mid)*scale
                shifted.append(positioned(r,z0+sign*station,filename=dst,bb=bb,scale=scale))
                counts[number]+=1
    if counts!={6:12,15:6,20:6,7:12,21:6}:
        raise RuntimeError(("Unexpected transverse frame count",counts))
    save(ev/"change_plan.json",dict(pitch_mm=pitch,additions=dict(counts),parts=changes,top=placements,truss=shifted))
    t1=_bind(sw,g,root/TRUSS1)
    _rebuild_assembly_from_placements(sw,t1,root,ev,"truss",shifted)
    sw.CloseAllDocuments(True)
    top=_bind(sw,g,root/TOP)
    _rebuild_assembly_from_placements(sw,top,root,ev,"top",placements)
    sw.CloseAllDocuments(True)
    _verify_dependencies(sw,g,root,TOP)
    top=_bind(sw,g,root/TOP)
    if not top.ForceRebuild3(False):
        raise RuntimeError("Concept rebuild failed")
    check=feature_audit(sw,top,ev,"reopen")
    if check["red_errors"] or check["yellow_warnings"] or check["features_checked"]<=0:
        raise RuntimeError(("Concept feature error",check))
    inter=g.run_interference(top,root.name+"/concept")
    save(ev/"interference.json",inter)
    compare_files(DEFAULT_BASELINE,ev/"interference.json",root/"interference_diff.json")
    from layout_metrology import MACRO
    from native_feature_audit import run
    from portal_interface import frame
    readback=frame(run(sw,top,ev,"concept_extrema",MACRO))
    sw.CloseAllDocuments(True)
    if abs(readback["gauge_mm"]-4200.)>.01 or abs(readback["groups"]["truss_35"][2][1]-5120.)>.01:
        raise RuntimeError(("Unverified gauge or deck extension",readback["gauge_mm"],readback["groups"]["truss_35"]))
    return dict(features=check,frame=readback,added_instances=sum(counts.values()),pitch_mm=pitch)


def base_fingerprint(root):
    import hashlib
    return hashlib.sha256(json.dumps(cad_files(root),sort_keys=True).encode()).hexdigest()


def main(tag,stage,seed=None):
    """Each stage runs in a fresh interpreter, with one new PID and a sealed hand-off."""
    from native_variant import generate
    from native_mass import collect
    d=design_for("G04_4200")
    case=Path(r"E:\ANSYS_APDL_Workspace\runs")/STUDY/"g04_flat1150"
    if (case/"design.json").read_bytes()!=design_bytes(d):
        raise RuntimeError("Not the archived concept")
    root=folder_for(tag,ROOT)
    if not tag.startswith("G04mass"):
        raise ValueError("Separate G04 mass copy required")
    ev=root/"placement_evidence"/"concept"
    with solver_execution_lock(ROOT):
        g=adapter(ROOT)
        if stage=="base":
            if root.exists() or seed:
                raise FileExistsError(root)
            with owned(root,g) as sw:
                audit=generate(sw,g,d["n1"],d["n2"],root.name,chord_bht=tuple(d["chord_mm"]),
                               web_t=d["web_mm"],col70_t=d["col70_mm"],arm_delta_mm=d["arm_delta_mm"])
                ev.mkdir()
                save(ev/"unextended.json",audit)
                (root/"design.json").write_bytes(design_bytes(d))
                save(ev/"seed.json",dict(cad=base_fingerprint(root),audit=digest(ev/"unextended.json")))
                compare_files(DEFAULT_BASELINE,ev/"unextended.json",root/"interference_diff.json")
            return
        if stage=="extend":
            src=folder_for(seed,ROOT)
            if root.exists() or not seed.startswith("G04mass") or src==root:
                raise FileExistsError(root)
            prior=src/"placement_evidence"/"concept"
            seal=(dict(cad="0605994b62baf8f9897dde4fb783540787b79842282510b363e8236e603fee2e",
                       audit="490e3c47b65b881ae5c182f006cf3f2004443482e2b68ac60930140bd1319a50")
                  if seed=="G04massA" else json.loads((prior/"seed.json").read_bytes()))
            if (base_fingerprint(src)!=seal["cad"] or digest(prior/"unextended.json")!=seal["audit"]
                    or (src/"design.json").read_bytes()!=design_bytes(d)):
                raise RuntimeError("Wrong unextended geometry")
            root.mkdir()
            ev.mkdir(parents=True)
            for name in cad_files(src):
                path=src/name
                if path.resolve()!=path or not path.is_relative_to(src):
                    raise ValueError("External source")
                (root/name).parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(path,root/name)
            if base_fingerprint(root)!=seal["cad"]:
                raise RuntimeError("Copy differs from unextended source")
            shutil.copyfile(prior/"unextended.json",ev/"unextended.json")
            compare_files(DEFAULT_BASELINE,ev/"unextended.json",ev/"unextended_diff.json")
            (root/"design.json").write_bytes(design_bytes(d))
            save(ev/"source.json",dict(copy=str(src),**seal))
            with owned(root,g) as sw:
                report=extend(sw,g,root,d,ev)
                if base_fingerprint(src)!=seal["cad"]:
                    raise RuntimeError("Source changed during measurement")
                save(ev/"concept.json",dict(report,design_sha256=design_hash(d),concept_only=True,
                     cad_verified=False,engineering_release=False,scope="mass take-off only, fixed placements",
                     assembly_sha256=digest(root/TOP),files=cad_files(root)))
            return
        if (stage!="measure" or seed is not None or (root/"design.json").read_bytes()!=design_bytes(d)
                or json.loads((ev/"concept.json").read_bytes())["files"]!=cad_files(root)):
            raise ValueError("Need an intact take-off for measurement")
        mass_dir=ev.parent/"mass_one"
        mass_dir.mkdir()
        with owned(root,g) as sw:
            collect(sw,g,root,d,mass_dir)


if __name__=="__main__":
    main(*sys.argv[1:])
