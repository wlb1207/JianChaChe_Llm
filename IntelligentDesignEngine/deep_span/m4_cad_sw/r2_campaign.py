"""Two-vehicle R2 orchestration, independent replay and publication. No WPF or fleet entry."""
from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

from .bundle import digest,prepare,read
from .hierarchy import require
from .r2_worker import (VEHICLES, DOCS, SW_PYTHON, ROOT, SCIENCE, bundle_for,
                        serialized_gate, PROBE)
from .session import check_idle,lock_temp
from .schema import canonical_json


def run():
    """A new SW instance per stage also tests cold reload across process boundaries."""
    lock_temp()
    serialized_gate()
    for key in ("smoke","control","compound","fish","custom"):
        b=prepare(key)
        stages=(["pilot"] if key=="fish" else [])+["build"]
        if key in VEHICLES:
            stages.extend(["step","views"])
        for stage in stages:
            check_idle()
            subprocess.run([SW_PYTHON,"-B","-u",str(Path(__file__).with_name("r2_worker.py")),stage,key],
                           cwd=ROOT,check=True)
            check_idle()
        print("R2 native CAD",key,b.root,flush=True)
    return 0


def validate_control(key):
    from .proof import verify_node
    b=bundle_for(key)
    name=b.model.design_id
    rec=b.load(name,b.paths[name])
    info=verify_node(b,b.nodes[-1],rec)
    data=rec["evidence"]
    mm3=data["interference"]["volume_mm3"]["vehicle"]
    expected=8000. if key=="control" else 0.
    require(abs(mm3-expected)<.01 and len(data["interference"]["all_pairs"])==int(expected>0),
            "detector control result")
    for p in b.model.parts:
        b.load(p.part_key,Path(p.part_path))
    info.update(volume_mm3=mm3,expected_volume_mm3=expected,
                max_pose_error_mm=max(r["translation_mm"] for r in data["leaves"].values()),
                native_templates=data["templates"],interferences=data["interference"]["all_pairs"])
    if key=="smoke":
        info["regeneration_tests"]=[]
        for path in sorted((b.folder/"diagnostics").glob("regeneration_*.json")):
            sample=read(path)
            require(sample["source"]==rec["sha256"] and len(sample["trials"])==6 and all(
                r["rebuild"]["clean"] and r["after"]["needs"]==0 for r in sample["trials"]),
                "incomplete regeneration test")
            info["regeneration_tests"].append(dict(record=sample,path=str(path),sha256=digest(path)))
    if key=="compound":
        from .planes import measure
        part,=b.model.parts
        leaf,=data["leaves"].values()
        info["compound_planes"]=measure(
            part,leaf["transform"],data["templates"][part.part_key]["end_planes"],
            [([0.,0.,-150.],[.25,-.38,-1.]),([0.,0.,150.],[.42,-.18,1.])])
    return info


def write_doc(name,value):
    from ..l4_delivery.schema import find_vendor_markers
    data=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,allow_nan=False,
                                                            indent=2,sort_keys=True)+"\n"
    require(not find_vendor_markers(data),"vendor marker in "+name)
    path=DOCS/name
    require(path.resolve()==path and path.parent==DOCS,"document path")
    tmp=path.with_suffix(".partial")
    tmp.write_text(data,encoding="utf8",newline="\n")
    tmp.replace(path)
    return dict(relative_path=name,sha256=digest(path),bytes=path.stat().st_size)


def check_engineering_release(obj):
    if isinstance(obj,dict):
        if "engineering_release" in obj:
            require(obj["engineering_release"] is False or obj["engineering_release"]=="false",
                    "release flag drift")
        for value in obj.values():
            check_engineering_release(value)
    elif isinstance(obj,(list,tuple)):
        for v in obj:
            check_engineering_release(v)


def physics(key, verify_files):
    from .proof import qualification,verify_native,verify_archive
    from .r2_physics import RUN
    m=read(DOCS/(key+"_m2.json"))
    occt=read(DOCS/(key+"_occt.json"))
    raw=read(DOCS/"raw_m2.json")
    qualification(key,m,occt,raw)
    projected = read(DOCS/(key+"_projections.json"))
    require(projected["physics_sha256"] == m["physics_sha256"], "modal model mismatch")
    tests={}
    dfm=m["dfm"]
    insulated=dfm["insulated_joint_checks"]
    require(all(c["insulated"] and c["bolt_pitch_mm"]>=c["required_bolt_pitch_mm"]
                and c["end_plate_clearance_mm"]>=c["required_end_plate_clearance_mm"] for c in insulated)
            and (key!="fish" or insulated) and dfm["max_wall_thickness_ratio"]<=2.5
            and max(dfm["segment_lengths_mm"])<=12500. and
            dfm["passed"]==(dfm["min_weld_angle_deg"]>=30.), "DFM summary")
    for suffix in ("native","paired","integrated"):
        if suffix=="paired" and key=="custom":
            continue
        row=read(DOCS/(key+"_"+suffix+".json"))
        failures=verify_native(row,m,verify_files=verify_files)
        modal = projected["studies"][suffix]
        require(modal["modal_sha256"] == row["files_sha256"]["modal.rst"]
                and modal["hz"] == [row["paired"][k]["native"] for k in ("f1","f2","f3")],
                "modal projection provenance")
        if suffix=="integrated":
            require(max(abs(r-1.) for r in modal["modal_stiffness_ratio"]) < .001 and
                    all(modal["nat"+modes] == row["native_on_m2_grid"][modes] for modes in ("18","36")),
                    "unverified modal projection")
        damping = {str(p):max(row["frf"][a+str(p)]["m36"]["acc"] for a in "YZ")
                   for p in (1,2,3)}
        roots = row["signed_buckling"]
        by_state = dict(m2_min=min(roots,key=lambda s:s["m2"]),
                        native_min=min(roots,key=lambda s:s["native"]),
                        max_error=max(roots,key=lambda s:s["error_pct"]),
                        outside_10_pct=[s for s in roots if s["error_pct"]>=10.])
        tests[suffix]=dict(basis=row.get("modal_basis","RATED_prestress"),paired=row["paired"],folder=row["folder"],
                           log=row["log"],archive=row["archive"],wlb_after=row["wlb_after"],
                           input_sha256=row["input_sha256"],signed_states=len(row["signed_buckling"]),
                           directional_peaks={a:row["frf"][a+"2"]["m36"] for a in "YZ"},
                           modal_grid=row.get("native_on_m2_grid"),
                           damping_pct_peaks=damping,material_cards=row["material_cards"],buckling=by_state,
                           graph_sha256=row["graph_sha256"],audit_sha256=digest(Path(row["folder"])/"audit.json"),
                           failed_comparisons=failures,all_passed=row["all_passed"],engineering_release=False)
    require(tests["integrated"]["all_passed"],"matched section-property comparison")
    result=dict(physics_sha256=m["physics_sha256"],parts_sha256=m["parts_sha256"],recipe=m["recipe"],
                metrics={k:v for k,v in m["metrics"].items() if k in (
                    "kg","peak","rail_kn","seat_kn","stress_mpa","peak_util","live_arm","live_bay",
                    "arm_mm","bay_mm","lambda_cr","k_nom","k_105","k_park","kg_state","hz","frf")},
                r1=m["ssot"],structural_gates=m["ratios"],deck=m["deck"],clearance=m["loaded_clearance"],
                occt=occt,dfm_passed=m["dfm"]["passed"],dfm_acute=m["angles_below_30"],
                min_weld_angle_deg=m["dfm"]["min_weld_angle_deg"],
                max_wall_thickness_ratio=m["dfm"]["max_wall_thickness_ratio"],
                dissimilar_material_checks=len(insulated),
                dfm_proposed_splices_mm=[s["x_mm"] for s in dfm["splice_stations"]],
                studies=tests,engineering_release=False)
    if key=="custom":
        screen_file=RUN/"candidate_screen.ndjson"
        screened=[json.loads(s) for s in screen_file.read_text("utf8").splitlines() if s.strip()]
        selected,=[(i,v) for i,v in enumerate(screened,1) if set(v["recipe"])==set(m["recipe"])]
        require(selected[1]["physics"]==m["physics_sha256"] and
                abs(selected[1]["peak"]-m["metrics"]["peak"])<1.e-6,"recipe provenance")
        result["raw_seed"]=dict(metrics={k:v for k,v in raw["metrics"].items() if k in result["metrics"]},
                                failures=raw["failures"],physics_sha256=raw["physics_sha256"],
                                bridge=raw["spec"]["bridge"],rails=raw["rails"],contours=raw["contours"],
                                engineering_release=False)
        result["screen"]=dict(records=len(screened),selected_row=selected[0],initial=screened[0],
                              preliminary_clear=sum(not s["failures"] for s in screened),
                              preliminary_lower_mass_and_peak=[j for j,s in enumerate(screened,1)
                                if not s["failures"] and s["kg"]<selected[1]["kg"]
                                and s["peak"]<selected[1]["peak"]],
                              location=str(screen_file),sha256=digest(screen_file),engineering_release=False)
        diagnostic=read(DOCS/"custom_cubic_rejected.json")
        verify_archive(diagnostic, verify_files=verify_files)
        actual=read(Path(diagnostic["folder"])/"audit.json")
        require(dict(actual,archive=diagnostic["archive"],wlb_after=diagnostic["wlb_after"])==diagnostic
                and actual["physics_sha256"]==m["physics_sha256"], "rejected run provenance")
        require(diagnostic["accepted"] is False and not diagnostic["all_passed"] and
                diagnostic["error_count"]==diagnostic["exit_code"]==0 and
                diagnostic["warning_count"]>0 and diagnostic["archive"]["pending"]==0 and
                all(f["readback"] for f in diagnostic["archive"]["files"]),"mislabelled diagnostic")
        result["rejected_cubic"]={k:v for k,v in diagnostic.items()
                                  if k not in ("cases","files_sha256","modal")}
    return result


def replay_decks(spec, data, info):
    """Require the archived decks to be exactly reproducible from the verified R1 inputs."""
    from .r2_physics import solver_inputs, dsl
    for label, run in info["studies"].items():
        graph, raw = solver_inputs(spec, data, info["occt"], matched=label=="paired",
                                   integrated=label=="integrated")
        path = Path(run["folder"])/"frame.inp"
        require(run["graph_sha256"]==dsl.seal(graph) and path.read_bytes()==raw and
                len(graph["material_cards"])==run["material_cards"],
                "R1 deck, density, section or load mismatch "+label)


def verify_case(key, *, publish=False, verify_files=False):
    from . import proof, occurrences
    from .campaign import r2_manifests
    from .run_m4_cad_sw_verify import _verify_round_trip
    from .r2_physics import prepare as make_model, ssot_audit
    info=physics(key,verify_files)
    b=bundle_for(key)
    m,r,package=r2_manifests(key)
    require(b.package==package and b.model.manifest_sha256==_verify_round_trip(m).manifest_sha256
            and b.reference.manifest_sha256==_verify_round_trip(r).manifest_sha256,
            "R2 CAD input changed")
    spec,data=make_model(key)
    audit=ssot_audit.audit_vehicle(spec,data)
    require(audit.keys()==info["r1"].keys(), "R1 replay fields")
    for category in audit.keys()-{"mapping"}:
        require(canonical_json(audit[category])==canonical_json(info["r1"][category]),"R1 replay "+category)
    current, stored = audit["mapping"], info["r1"]["mapping"]
    require(current.keys()==stored.keys(), "R1 mapping fields")
    for field,value in current.items():
        if field in ("frequencies_hz","braking_hz"):
            require(len(value)==len(stored[field]) and all(math.isclose(a,b,rel_tol=1.e-6,abs_tol=1.e-8)
                    for a,b in zip(value,stored[field])), "R1 modal basis "+field)
        else:
            require(value==stored[field], "R1 mapping "+field)
    require(data[4]==info["physics_sha256"],"physics drift")
    replay_decks(spec, data, info)
    sw,detail,gap=proof.document_summary(b,info["occt"])
    sw["inventory"],inventory_csv = occurrences.compare(b,info["occt"],detail["documents"])
    sw["splices"] = {label:occurrences.splice_readback(b,detail["documents"][doc]["leaves"])
                     for label,doc in (("pure",m.design_id),("scene",b.scene))}
    graph = read(Path(info["studies"]["integrated"]["folder"])/"graph.json")
    require(graph["physics_sha256"] == data[4], "DFM source graph mismatch")
    info["dfm_joint_map"] = occurrences.angle_map(
        graph, info["dfm_acute"], detail["documents"][m.design_id]["leaves"],
        m.preflight_summary["source_details"]["transport"]["joint_stations_mm"])
    sw["cut_mass_kg"] = info["metrics"]["kg"]
    require(abs(sw["cut_mass_kg"]-sw["r1_net_kg"])<.0001 and
            abs(sw["cut_mass_kg"]-sw["inventory"]["sum_step_vehicle_kg"])<.0001, "cut mass replay")
    shots=proof.screenshots(b,publish=publish)
    step=proof.step_evidence(b)
    detail["session"]=read(b.folder/"session_build.json")
    require(detail["session"]["exited"] and detail["session"]["session"]["revision"]=="26.0.0",
            "wrong native version")
    mate_report=dict(engineering_release=False,documents=sw["documents"],gap=gap,splices=sw["splices"],
                     features={k:v["features"] for k,v in detail["documents"].items()})
    records={}
    csv_name=m.design_id+"_occurrences.csv"
    if publish:
        records["occurrences"]=write_doc(csv_name,inventory_csv)
    else:
        path=DOCS/csv_name
        require(path.read_text("utf8")==inventory_csv, "occurrence ledger changed")
        records["occurrences"]=dict(relative_path=csv_name,sha256=digest(path),bytes=path.stat().st_size)
    for suffix,body in (("sw_readback",detail),("mates_gaps",mate_report)):
        filename=m.design_id+"_"+suffix+".json"
        if publish:
            records[suffix]=write_doc(filename,body)
        else:
            require(canonical_json(read(DOCS/filename))==canonical_json(body),"published readback differs from disk "+filename)
            records[suffix]=dict(relative_path=filename,sha256=digest(DOCS/filename),
                                 bytes=(DOCS/filename).stat().st_size)
    return dict(vehicle=m.design_id,physics=info,solidworks=sw,step=step,views=shots,
                evidence_files=records,package_sha256=b.package["sha256"],engineering_release=False)


def offline():
    """Replay all checks from local files without launching any solver, OCCT or CAD."""
    from .chronology import trace
    lock_temp()
    require(Path(sys.executable).resolve()==SCIENCE,"scientific interpreter required")
    state=serialized_gate()
    reference=read(DOCS/"r2_flagships_evidence.json")
    for name,sha in reference["source_hashes"].items():
        require(digest(ROOT/name)==sha,"source changed "+name)
    check_engineering_release(reference)
    require(trace()==read(DOCS/"serial_history.json"), "serial evidence has changed")
    for key in ("smoke","control","compound"):
        data=validate_control(key)
        require(canonical_json(data)==canonical_json(reference["controls"][key]),"control mismatch")
        print("OFFLINE",key,data["volume_mm3"],"mm3",flush=True)
    for key in VEHICLES:
        data=verify_case(key,verify_files=True)
        require(canonical_json(data)==canonical_json(reference["vehicles"][key]),
                "published summary differs from disk "+key)
        print("OFFLINE",data["vehicle"],data["solidworks"]["parts"],"parts",
              data["solidworks"]["mate_count_scene"],"mates",len(data["views"]),"views",flush=True)
    for name,sha in reference["file_hashes"].items():
        require(digest(DOCS/name)==sha,"artifact changed "+name)
    from .r2_report import inspection_page
    require((DOCS/"R2_inspection.html").read_text("utf8")==inspection_page(reference["vehicles"]),
            "inspection index and native evidence disagree")
    print("PASS R2 offline, pending",state["pending"],"active",sum(p["active"] for p in check_idle()),
          "engineering_release=false")
    return 0
