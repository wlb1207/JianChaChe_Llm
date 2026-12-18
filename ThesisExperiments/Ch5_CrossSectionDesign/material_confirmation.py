"""Independent native mass check on a fresh, carded clone of an unassigned assembly.

Only the cloned CAD files are edited. The original measurements, saved assemblies,
historical studies and solver links stay unchanged. A clone does not establish
a new design point. No solver is launched.
"""
import json
import math
from pathlib import Path
import shutil

from design_contract import design_bytes, design_hash
from interference_diff import compare_files, DEFAULT_BASELINE
from legacy_mass_evidence import compare_bounds, TSV
from mass_accounts import validate_cad
from native_edit_audit import _verify_dependencies, cad_files
from native_mass import collect_open, measurement_directory, replay, set_materials
from solver_execution_lock import solver_execution_lock
from wave2_native import TOP, adapter, digest, folder_for, owned, save
from wave2c_native import ROOT


def load(p):
    return json.loads(p.read_bytes())


def original(tag):
    src=folder_for(tag,ROOT)
    ev=src/"placement_evidence"
    location=measurement_directory(ev)
    d=load(src/"design.json")
    table=ev/("concept/concept_extrema.tsv" if d.get("custom_outer_flat_mm") else TSV)
    cad=replay(src,d,location)
    if (d.get("material_profile") or cad!=load(location/"cad_mass.json") or any(
            row["material"] for row in cad["instances"])):
        raise ValueError("Only complete, unassigned copy measurements are eligible")
    validate_cad(cad,d,table)
    return src,d,table,cad


def comparison(previous,current):
    old={r["name"]:r for r in previous["instances"]}
    new={r["name"]:r for r in current["instances"]}
    if old.keys()!=new.keys() or not current["material_readback_verified"]:
        raise ValueError("Material confirmation requires all original instances")
    mass_error=abs(previous["cad_total_kg"]-current["native_assembly_mass_kg"])
    net_error=abs(previous["suspended_net_kg"]-current["suspended_net_kg"])
    if not all(math.isfinite(x) and x<.002 for x in (mass_error,net_error)):
        raise ValueError("Measured native mass differs from first take-off")
    max_error=0.
    for name,a in old.items():
        b=new[name]
        if (any(a[k]!=b[k] for k in ("file","configuration","assigned_code","group","exclusion"))
                or b["material"]!=a["assigned_code"] or len(a["bodies"])!=len(b["bodies"])):
            raise ValueError(("Changed instance, material or solid count",name))
        error=abs(a["mass_kg"]-b["mass_kg"])
        if not math.isfinite(error) or error>1.e-5:
            raise ValueError(("Mass changed on material confirmation",name,error))
        max_error=max(max_error,error)
    return dict(instances=len(old),raw_unassigned_sw_kg=previous["native_assembly_mass_kg"],
                assigned_native_sw_kg=current["native_assembly_mass_kg"],
                sum_declared_kg=previous["cad_total_kg"],suspended_net_kg=current["suspended_net_kg"],
                absolute_difference_kg=mass_error,net_difference_kg=net_error,max_instance_difference_kg=max_error)


def confirm(tag,copy):
    from layout_metrology import MACRO
    root=folder_for(copy,ROOT)
    if not copy.startswith("Cards") or root.exists():
        raise FileExistsError(root)
    with solver_execution_lock(ROOT):
        src,d,table,cad=original(tag)
        before=cad_files(src)
        root.mkdir()
        for name in before:
            path=src/name
            if path.resolve()!=path or not path.is_relative_to(src):
                raise ValueError("External native file")
            dest=root/name
            dest.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(path,dest)
        if before!=cad_files(root):
            raise RuntimeError("Native clone incomplete")
        ev=root/"placement_evidence"
        ev.mkdir()
        g=adapter(ROOT)
        from native_feature_audit import run
        with owned(root,g) as sw:
            set_materials(sw,g,root,d)
            (root/"design.json").write_bytes(design_bytes(d))
            after=cad_files(root)
            if before.keys()!=after.keys() or any(before[k]!=v for k,v in after.items() if k.lower().endswith(".sldasm")):
                raise RuntimeError("Material write modified an assembly")
            _verify_dependencies(sw,g,root,TOP)
            e,w=g.int_ref(),g.int_ref()
            doc=sw.OpenDoc6(str(root/TOP),2,67,"",e,w)
            if not doc or e.value or Path(g._get(doc,"GetPathName")).resolve()!=root/TOP or not g._get(doc,"IsOpenedReadOnly"):
                raise ValueError("Expected an isolated read-only carded copy")
            doc.Visible=True
            g.fully_resolve(doc)
            if not doc.ForceRebuild3(False):
                raise RuntimeError("Read-only rebuild failed")
            loc=ev/"concept" if d.get("custom_outer_flat_mm") else ev
            loc.mkdir(exist_ok=True)
            key="concept_extrema" if loc!=ev else Path(TSV).stem
            run(sw,doc,loc,key,MACRO)
            bounds=compare_bounds(table,loc/(key+".tsv"))
            mass=ev/"mass_one"
            mass.mkdir()
            observed=collect_open(sw,g,doc,root,d,mass)
            check=comparison(cad,observed)
            print("NATIVE_CARD_COMPARISON",check,flush=True)
            raw=ev/"interference.json"
            save(raw,g.run_interference(doc,copy+"/carded"))
            compare_files(DEFAULT_BASELINE,raw,root/"interference_diff.json")
            sw.CloseAllDocuments(True)
            if before!=cad_files(src) or after!=cad_files(root):
                raise RuntimeError("Geometry proof changed")
            save(ev/"confirmation.json",dict(original=str(src),design_sha256=design_hash(d),
                 native_original=before,native_confirmed=after,comparison=check,bounds=bounds,
                 material_source_sha256=digest(ev/"material_writes.json"),cad_sha256=digest(mass/"cad_mass.json"),
                 engineering_release=False,cad_domain_promotion=False))


def verify(tag,copy):
    from wave2c_evidence import check_database, replay_diff, source
    root=folder_for(copy,ROOT)
    src,d,table,cad=original(tag)
    ev=root/"placement_evidence"
    t=ev/("concept/concept_extrema.tsv" if d.get("custom_outer_flat_mm") else TSV)
    mass=measurement_directory(ev)
    proof=load(ev/"confirmation.json")
    new=replay(root,d,mass)
    validate_cad(new,d,t)
    if (load(mass/"cad_mass.json")!=new or proof["original"]!=str(src) or proof["native_original"]!=cad_files(src)
            or proof["native_confirmed"]!=cad_files(root) or proof["bounds"]!=compare_bounds(table,t)
            or proof["design_sha256"]!=design_hash(d) or (root/"design.json").read_bytes()!=design_bytes(d)
            or proof["comparison"]!=comparison(cad,new) or proof["cad_sha256"]!=digest(mass/"cad_mass.json")
            or digest(ev/"material_writes.json")!=proof["material_source_sha256"]):
        raise ValueError("Changed confirmation copy")
    delta=replay_diff(root/"interference_diff.json",DEFAULT_BASELINE,ev/"interference.json")
    actual=compare_files(Path(load(src/"interference_diff.json")["sources"]["variant"]["path"]),ev/"interference.json")
    return dict(copy=str(root),source_copy=str(src),verification=proof["comparison"],bounds=proof["bounds"],
                inputs={p.name:source(p) for p in (ev/"confirmation.json",t,mass/"cad_mass.json",mass/"mass_bodies.tsv",
                        mass/"measured.json",root/"interference_diff.json")},interferences=delta["variant_count"],
                original_to_material=actual["counts"],delta_mm3=actual["delta_mm3"],
                database=check_database(root,new),cad_domain_promotion=False,engineering_release=False)


if __name__=="__main__":
    import sys
    confirm(*sys.argv[1:])
