"""Additive 1B through 1D mass evidence. The two historical CAD sources and all old solves remain read-only."""
from collections import defaultdict
import json
import math
from pathlib import Path

from design_contract import design_hash
from interference_diff import compare_files, DEFAULT_BASELINE
from mass_accounts import reconcile, validate_cad
from native_edit_audit import cad_files, _verify_dependencies
from solver_execution_lock import solver_execution_lock
from wave2_native import MODELS, TOP, digest, save, folder_for, adapter, owned
from wave2c_native import ROOT, DOCS


def read(path):
    return json.loads(path.read_bytes())


TSV="adaptive_body_extremes.tsv"
DOCS_1={"1B":"wave1_1b_p16_sensitivity.json","1C":"wave1_1c_loads_audit.json","1D":"wave1_1d_unregistered_e2e.json"}


def historical_source(series):
    q=read(DOCS/DOCS_1[series])
    if series=="1D":
        model=Path(q["source_cad"])
        design,extremes=q["original_design_sha256"],q["original_cad_extremes_sha256"]
    else:
        old=q["cad"]
        model=Path(old["working_copy" if series=="1B" else "path"])
        design,extremes=old["design_sha256"],old["extremes_sha256" if series=="1B" else "tsv_sha256"]
    table=model/"placement_evidence"/TSV
    if (model.parent!=MODELS or model.resolve()!=model or not model.name.startswith("BI_STUDY_")
            or digest(model/"design.json")!=design or digest(table)!=extremes):
        raise ValueError("Historical source identity mismatch")
    return model,table,design,extremes


def spans(path):
    data=defaultdict(list)
    for line in path.read_text("utf16").splitlines():
        row=line.split("\t")
        if row[0]=="EXTREME":
            data[row[1],row[2]].append(tuple(map(float,row[3:6])))
    if any(len(pts)!=6 or any(len(x)!=3 or not all(map(math.isfinite,x)) for x in pts) for pts in data.values()):
        raise RuntimeError("Six finite extrema required per historical body")
    return {k:tuple(f(coords) for coords in zip(*pts) for f in (min,max)) for k,pts in data.items()}


def compare_bounds(old,new):
    a,b=spans(old),spans(new)
    if not a or a.keys()!=b.keys():
        raise RuntimeError("Historical instance or body keys differ")
    # SolidWorks does not guarantee GetBodies2 enumeration order after a
    # rebuild. Match within the same full occurrence only, with no reuse.
    from itertools import permutations
    groups=defaultdict(list)
    for name,index in a:
        groups[name].append(index)
    difference=0.
    reindexed=[]
    for name,indices in groups.items():
        if len(indices)>6:
            raise RuntimeError("Large multibody occurrence requires explicit pairing")
        def score(order):
            return max(abs(x-y) for i,j in zip(indices,order,strict=True)
                       for x,y in zip(a[name,i],b[name,j],strict=True))
        order=min(permutations(indices),key=score)
        error=score(order)
        if error>.001:
            raise RuntimeError(("Historical extrema differ",name,error))
        difference=max(difference,error)
        if list(order)!=indices:
            reindexed.append(dict(instance=name,before=indices,after=list(order),max_error_mm=error))
    return dict(body_count=len(a),maximum_bound_difference_mm=difference,reindexed=reindexed)


def copy_and_measure(series,tag,*,resume=False):
    from layout_metrology import MACRO
    from native_mass import collect_open
    original,old,design_sha,extreme_sha=historical_source(series)
    root=folder_for(tag,ROOT)
    if resume:
        if (tag!="LegacyBCa" or series!="1B" or (root/"placement_evidence/mass_one").exists()
                or (root/"interference_diff.json").exists() or not (root/"placement_evidence"/TSV).is_file()):
            raise ValueError("No interrupted read-only mass inspection")
        compare_bounds(old,root/"placement_evidence"/TSV)
    elif root.exists():
        raise FileExistsError(root)
    with solver_execution_lock(ROOT):
        before=cad_files(original)
        g=adapter(ROOT)
        from native_feature_audit import run
        with owned(root,g) as sw:
            ev=root/"placement_evidence"
            if not resume:
                g.copy_and_rebind(sw,str(root),source_root=original)
                ev.mkdir()
            local=cad_files(root)
            if local!=before or digest(root/"design.json")!=design_sha:
                raise RuntimeError("Native copy is not byte-identical")
            _verify_dependencies(sw,g,root,TOP)
            e,w=g.int_ref(),g.int_ref()
            top=sw.OpenDoc6(str(root/TOP),2,67,"",e,w)
            if not top or e.value or not g._get(top,"IsOpenedReadOnly") or Path(g._get(top,"GetPathName"))!=root/TOP:
                raise RuntimeError("Expected isolated read-only assembly")
            top.Visible=True
            g.fully_resolve(top)
            if not top.ForceRebuild3(False):
                raise RuntimeError("Failed to rebuild historical copy")
            if resume:
                run(sw,top,ev,"resumed_extremes",MACRO)
                compare_bounds(ev/TSV,ev/"resumed_extremes.tsv")
            else:
                run(sw,top,ev,"adaptive_body_extremes",MACRO)
            proof=compare_bounds(old,ev/TSV)
            print("HISTORICAL_BOUNDS",proof,flush=True)
            folder=ev/"mass_one"
            folder.mkdir()
            collect_open(sw,g,top,root,read(root/"design.json"),folder)
            raw=ev/"interference.json"
            save(raw,g.run_interference(top,tag+"/historical"))
            compare_files(DEFAULT_BASELINE,raw,root/"interference_diff.json")
            sw.CloseAllDocuments(True)
            if cad_files(original)!=before or cad_files(root)!=before:
                raise RuntimeError("Historical or inspected files changed")
            save(ev/"mass_reference.json",dict(series=series,source=str(original),original_extremes_sha256=extreme_sha,
                 original_design_sha256=design_sha,readback_extremes_sha256=digest(ev/TSV),native_sha256=before,
                 bounds=proof,read_only=True,pid=g._get(sw,"GetProcessID"),engineering_release=False))


def historical_ledgers(series,tag):
    """Reconstruct section masses from the original results. No solves or registration writes."""
    from ansys.mapdl import reader
    from fea_post_audit import _ledger, _mesh
    from build_parametric_apdl import ApdlDesignParams, DEFAULT_RUNS
    from native_mass import replay
    root=folder_for(tag,ROOT)
    ev=root/"placement_evidence"
    model,old,design_sha,extreme_sha=historical_source(series)
    design=read(root/"design.json")
    record=read(ev/"mass_reference.json")
    if (str(model)!=record["source"] or not record["read_only"] or design_hash(design)!=design_sha
            or digest(root/"design.json")!=design_sha or digest(ev/TSV)!=record["readback_extremes_sha256"]
            or cad_files(model)!=record["native_sha256"] or cad_files(root)!=record["native_sha256"]
            or record["bounds"]!=compare_bounds(old,ev/TSV) or extreme_sha!=record["original_extremes_sha256"]):
        raise ValueError("Stale historical CAD pairing")
    resumed = None
    if (ev/"resumed_extremes.tsv").is_file():
        continued=ev/"resumed_extremes.tsv"
        resumed=dict(sha256=digest(continued),previous=compare_bounds(ev/TSV,continued),
                     original=compare_bounds(old,continued))
    elif tag=="LegacyBCa":
        raise ValueError("Missing resumed measurement of historical 1B/1C copy")
    cad=replay(root,design,ev/"mass_one")
    if cad!=read(ev/"mass_one/cad_mass.json"):
        raise ValueError("Mass records changed")
    validate_cad(cad,design,ev/TSV)
    report=read(DOCS/DOCS_1[series])
    cases={}
    for entry in report.get("cases",[report]):
        folder=Path(entry["case_dir"])
        result=folder/"case.rst"
        archived=entry.get("archived_files",entry.get("archive_files"))
        rec,=[a for a in archived if Path(a.get("file",a.get("source"))).name=="case.rst"]
        files=entry.get("evidence_sha256",entry.get("local_sha256",entry.get("registration",{}).get("files_sha256")))
        if (folder.parent.parent!=DEFAULT_RUNS or folder.name!=entry["case_id"]
                or digest(result)!=rec["sha256"] or result.stat().st_size!=rec["bytes"]
                or digest(folder/"apdl_audit.json")!=files["apdl_audit.json"]
                or digest(folder/"case.mac")!=files["case.mac"]):
            raise ValueError("Stale historical RST, macro or analysis")
        a=read(folder/"apdl_audit.json")
        p=ApdlDesignParams(**a["params"]).resolved()
        if ([p.upper_b,p.upper_h,p.upper_t]!=design["chord_mm"] or [p.lower_b,p.lower_h,p.lower_t]!=design["chord_mm"]
                or [p.n1,p.n2,p.material,p.web_t,p.col70_t]!=[design[k] for k in ("n1","n2","material","web_mm","col70_mm")]
                or p.arm_delta_mm or p.inner_delta_mm or p.material_profile or p.custom_outer_flat_mm):
            raise ValueError("Historical dimensions or material differ")
        rst=reader.read_binary(str(result))
        try:
            fe=_ledger(_mesh(rst),p)
        finally:
            del rst
        if abs(fe["fea_kg"]-a["metrics"]["mass_tot_kg"])>.001:
            raise ValueError("Legacy mass check failed")
        account=reconcile(cad,fe)
        cases[folder.name]=dict(analysis=str(folder),rst_sha256=rec["sha256"],audit_sha256=files["apdl_audit.json"],
              macro_sha256=files["case.mac"],metrics_kg=a["metrics"]["mass_tot_kg"],accounting=account)
    return dict(series=series,source=str(model),copy=str(root),original_evidence_sha256=digest(DOCS/DOCS_1[series]),
                comparison=record["bounds"],resumed=resumed,design_sha256=design_sha,original_extremes_sha256=extreme_sha,
                cad_sha256=digest(ev/"mass_one/cad_mass.json"),body_tsv_sha256=digest(ev/"mass_one/mass_bodies.tsv"),
                reference_sha256=digest(ev/"mass_reference.json"),interference_diff_sha256=digest(root/"interference_diff.json"),
                cases=cases,scope="Supplemental mass replay only. No change to historical results or CAD domain.")


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("series",choices=DOCS_1)
    cli.add_argument("tag")
    cli.add_argument("--measure-copy",action="store_true")
    cli.add_argument("--resume-inspection",action="store_true",help="Resume LegacyBCa using the existing unchanged solids")
    args=cli.parse_args()
    if args.measure_copy or args.resume_inspection:
        copy_and_measure(args.series,args.tag,resume=args.resume_inspection)
    else:
        summary=historical_ledgers(args.series,args.tag)
        for name,value in summary["cases"].items():
            print(name,value["accounting"]["unmapped_residual_kg"])
