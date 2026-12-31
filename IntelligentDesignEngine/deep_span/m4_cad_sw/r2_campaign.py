"""Two-vehicle R2 orchestration, independent replay and publication. No WPF or fleet entry."""
from __future__ import annotations

import json
import math
from pathlib import Path
import subprocess
import sys

from .bundle import digest,matches_repo_text,prepare,read
from .hierarchy import require
from .r2_worker import (VEHICLES, DOCS, SW_PYTHON, ROOT, SCIENCE, bundle_for,
                        serialized_gate, PROBE, RUN_ID)
from .session import check_idle,lock_temp
from .schema import canonical_json


def run():
    """A new SW instance per stage also tests cold reload across process boundaries."""
    lock_temp()
    serialized_gate()
    for key in ("smoke","control","compound","fish","custom"):
        b=prepare(key,RUN_ID)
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
    from .r2_comparison import summary, guide_summary, tower_summary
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
            dfm["passed"] and dfm["min_weld_angle_deg"]>=30. and not m["angles_below_30"],"DFM summary")
    for suffix in ("native","paired","integrated"):
        row=read(DOCS/(key+"_"+suffix+".json"))
        modal = projected["studies"][suffix]
        failures=verify_native(row,m,verify_files=verify_files,response=modal["response"])
        require(modal["modal_sha256"] == row["files_sha256"]["modal.rst"]
                and modal["hz"] == [row["paired"][k]["native"] for k in ("f1","f2","f3")],
                "modal projection provenance")
        require(all(modal["nat"+modes]==row["native_on_m2_grid"][modes] for modes in ("18","36")),
                "unverified modal projection")
        if suffix=="integrated":
            require(max(abs(r-1.) for r in modal["modal_stiffness_ratio"])<.001,
                    "integrated stiffness projection")
        damping = {str(p):max(row["frf"][a+str(p)]["m36"]["acc"] for a in "YZ")
                   for p in (1,2,3)}
        roots = row["signed_buckling"]
        by_state = dict(m2_min=min(roots,key=lambda s:s["m2"]),
                        native_min=min(roots,key=lambda s:s["native"]),
                        max_error=max(roots,key=lambda s:s["error_pct"]),
                        outside_10_pct=[s for s in roots if s["error_pct"]>=10.])
        require(not by_state["outside_10_pct"] and len(roots)==216,"signed buckling mismatch")
        extension={str(p):max(row["extended_frf"][a+str(p)]["m36"]["acc"] for a in "YZ")
                   for p in (1,2,3)}
        grid=modal["response"]
        require(len(grid)==921 and all(len(r)==4 and r[0]==round(1.20+j*.0025,4)
                and all(math.isfinite(q) and q>=0. for q in r[1:]) for j,r in enumerate(grid))
                and all(abs(max(r[p] for r in grid)/extension[str(p)]-1)<.01 for p in (1,2,3)),
                "plot sample range or units")
        tests[suffix]=dict(basis=row.get("modal_basis","RATED_prestress"),paired=row["paired"],folder=row["folder"],
                           log=row["log"],archive=row["archive"],wlb_after=row["wlb_after"],
                           seat_check=row["seat_check"],
                           total_deflection={a:row["summary"]["total_"+a] for a in ("arm","bay")},
                           f1_brake_hz=row["summary"]["f1_brake_hz"],
                           input_sha256=row["input_sha256"],signed_states=len(row["signed_buckling"]),
                           directional_peaks={a:row["frf"][a+"2"]["m36"] for a in "YZ"},
                           modal_grid=row.get("native_on_m2_grid"),
                            response=grid,extended_peaks=extension,extended_band=row["extended_frf"]["band_hz"],
                            deck_loads=row["deck_loads"],static_maxima=row["signed_static"]["maxima"],
                            tower_park=row.get("section_force_check",{}).get("tower_park"),
                           damping_pct_peaks=damping,material_cards=row["material_cards"],buckling=by_state,
                           graph_sha256=row["graph_sha256"],audit_sha256=digest(Path(row["folder"])/"audit.json"),
                           failed_comparisons=failures,all_passed=row["all_passed"],engineering_release=False)
    require(all(run["all_passed"] and run["paired"]["peak"]["native"]<=(5.5 if key=="fish" else 6.)
                for run in tests.values()),"matched and geometric HREC comparison")
    result=dict(physics_sha256=m["physics_sha256"],parts_sha256=m["parts_sha256"],recipe=m["recipe"],
                metrics={k:v for k,v in m["metrics"].items() if k in (
                    "kg","peak","rail_kn","seat_kn","stress_mpa","peak_util","live_arm","live_bay",
                    "arm_mm","bay_mm","lambda_cr","k_nom","k_105","k_park","kg_state","hz","frf",
                    "peak_1pct","tower_park","hotspot","support","spatial_stability","wind_attribution")},
                baseline=read(DOCS/"b787360_baseline.json")["vehicles"][key],
                run_id=m["run_id"],stock=m["stock"],connections=m["connections"],
                stability={k:v for k,v in m["metrics"]["stability"].items() if k!="members"},
                wind=m["metrics"]["wind"],splices=m["splices"],splice_kg=m["splice_kg"],
                r1=m["ssot"],structural_gates=m["ratios"],deck=m["deck"],clearance=m["loaded_clearance"],
                occt=occt,dfm_passed=m["dfm"]["passed"],dfm_acute=m["angles_below_30"],
                min_weld_angle_deg=m["dfm"]["min_weld_angle_deg"],
                max_wall_thickness_ratio=m["dfm"]["max_wall_thickness_ratio"],
                dissimilar_material_checks=len(insulated),
                dfm_splices_mm=[s["x_mm"] for s in dfm["splice_stations"]],
                cuts=m["cuts"],dfm_splices=dfm["splice_stations"],
                governing_weld=dfm["governing_weld_joint"],segment_lengths_mm=dfm["segment_lengths_mm"],
                studies=tests,engineering_release=False)
    result["bracing"]=summary(key,m,replay=verify_files)
    result["tower_envelopes"]=tower_summary(key,m,replay=verify_files)
    from .r2_interfaces import verify as verify_faces
    result["tube_faces"]=verify_faces(key,m,occt)
    if key=="custom":
        from .r2_sections import verify as section_choices
        result["web_study"]=section_choices(m,replay=verify_files)
    else:
        from .r2_band import verify as frequency_choices
        study,initial=frequency_choices(m,replay=verify_files)
        result["band_study"]=study
        require(all(s["extended_peaks"]["2"]<=5.5 and s["extended_band"]==[1.2,3.5]
                    for s in tests.values()),"M1 extended-band resonance")
    old=read(DOCS/"axial_only_diagnostic.json")
    prior=old["vehicles"][key]
    roots=prior["roots"]
    require(old["run_id"]==RUN_ID and old["accepted"] is False and
            prior["physics_sha256"]==(initial["physics_sha256"] if key=="fish"
                                    else result["web_study"]["trials"][0]["physics_sha256"]) and
            len(roots)==216 and {r["state"] for r in roots}==set(m["metrics"]["kg_states"]) and
            all(r["error_pct"]==100.*abs(r["m2"]/r["native"]-1.) for r in roots) and
            prior["maximum_pct"]==max(r["error_pct"] for r in roots) and
            prior["outside_10_pct"]==sum(r["error_pct"]>=10. for r in roots),
            "axial-only study history")
    result["axial_only"]={k:v for k,v in prior.items() if k!="roots"}
    if key=="custom":
        rejected=read(DOCS/"custom_seat_rejected.json")
        verify_archive(rejected,verify_files=verify_files)
        require(rejected["accepted"] is False and rejected["run_id"]==RUN_ID and
                rejected["physics_sha256"]==prior["physics_sha256"]!=m["physics_sha256"] and
                rejected["files_sha256"]["frame.inp"]==prior["input_sha256"]!=tests["native"]["input_sha256"] and
                rejected["warning_count"]==prior["warning_count"]>0 and
                [t["roots"][0] for t in rejected["cases"]]==[t["native"] for t in roots],
                "conditioning trial included in qualified runs")
        result["seat_trial"]={k:rejected[k] for k in ("accepted","warning_count","coefficients",
                                                       "archive","folder","engineering_release")}
        result["guide_study"]=guide_summary(m,replay=verify_files)
        result["raw_seed"]=dict(metrics={k:v for k,v in raw["metrics"].items() if k in result["metrics"]},
                                failures=raw["failures"],physics_sha256=raw["physics_sha256"],
                                bridge=raw["spec"]["bridge"],rails=raw["rails"],contours=raw["contours"],
                                engineering_release=False)
        # Preserve the previous R2 search and rejected run as historical records.
        # Their mesh, mass and input hash differ from this revision.
        result["prior_revision"]=dict(
            files={p:digest(DOCS/p) for p in ("C02_candidate_screen.csv","custom_cubic_rejected.json")},
            physics_sha256=read(DOCS/"custom_cubic_rejected.json")["physics_sha256"],
            accepted=False,engineering_release=False)
        require(result["prior_revision"]["physics_sha256"]!=m["physics_sha256"],
                "historical diagnostic mistaken for this model")
    else:
        require(prior["input_sha256"]==initial["input_sha256"]!=tests["native"]["input_sha256"] and
                prior["outside_10_pct"]>0 and prior["warning_count"]==0 and
                [(t["state"],t["native"]) for t in roots]==[(t["state"],t["native"]) for t in
                    initial["signed_buckling"]],"rated M1 trial provenance")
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


def replay_stability(key,spec,data):
    """Rebuild the M2 pencil from the stock graph without reading any RST."""
    from .r2_physics import mechanics, screen, spatial_stability, logistics, stability_checks
    record=read(DOCS/(key+"_m2.json"))
    measured=record["metrics"]
    layout,_,items,g,signature=data
    basis=mechanics.factor(spec,g)
    _,fields,_=mechanics.analyze(spec,g,basis=basis,band_response=screen.widened)
    roots,solver=spatial_stability.all_states(spec,g,basis,fields)
    require(record["physics_sha256"]==signature and
            solver["internal_dofs"]==measured["spatial_stability"]["internal_dofs"] and
            roots.keys()==measured["kg_states"].keys() and
            all(math.isclose(v,measured["kg_states"][k],rel_tol=1.e-6) for k,v in roots.items()),
            "M2 spatial roots do not replay")
    forces=logistics.signed_resultants(g,basis,fields)
    checks=stability_checks.member_checks(spec,layout,items,g,forces,list(roots))
    require(checks["passed"] and checks["cuts"]==measured["stability"]["cuts"] and
            all(math.isclose(a[k],b[k],rel_tol=1.e-7,abs_tol=1.e-8)
                for a,b in zip(checks["members"],measured["stability"]["members"],strict=True)
                for k in ("phi","column_ratio","wall_ratio")),"member checks do not replay")
    import numpy as np
    from .r2_comparison import wind_attribution
    wind=wind_attribution(layout,g,basis,fields)
    require(wind["audit"]==measured["wind_attribution"]["audit"] and
            all(a["state"]==b["state"] and all(math.isclose(a[k],b[k],rel_tol=1.e-7)
                for k in ("wind_n","pair_knm","distributed_knm")) for a,b in
                zip(wind["cases"],measured["wind_attribution"]["cases"],strict=True)),
            "wind attribution does not replay")
    audit=stability_checks.support_audit(g,basis,fields,mechanics.states(g),
                                        record["ssot"]["truck"]["flange_gap_per_side_mm"],detailed=True)
    require(audit["passed"] and audit["seat_node_ids"]==measured["support"]["seat_node_ids"]
            and all(a["state"]==b["state"] and a["gap_mm"]==b["gap_mm"] and
                    all(np.allclose(a[k],b[k],rtol=1.e-7,atol=1.e-6) for k in
                        ("linear_seat_kn","seat_kn","opening_mm","rail_kn","guide_kn","travel_mm"))
                    for a,b in zip(audit["signed"],measured["signed_contacts"],strict=True)),
            "unilateral contact history does not replay")
    print("M2",key,len(roots),"spatial roots,",checks["cuts"],"members,",
          len(audit["signed"]),"contact states replayed",flush=True)


def verify_case(key, *, publish=False, verify_files=False):
    from . import proof, occurrences
    from .campaign import r2_manifests
    from .run_m4_cad_sw_verify import _verify_round_trip
    from .r2_physics import prepare as make_model, ssot_audit,occt
    info=physics(key,verify_files)
    b=bundle_for(key)
    m,r,package=r2_manifests(key,RUN_ID)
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
    require(canonical_json(occt(key,spec,data))==canonical_json(info["occt"]),"STEP replay")
    replay_decks(spec, data, info)
    if verify_files:
        replay_stability(key,spec,data)
    sw,detail,gap=proof.document_summary(b,info["occt"])
    sw["inventory"],inventory_csv = occurrences.compare(b,info["occt"],detail["documents"])
    sw["splices"] = {label:occurrences.splice_readback(b,detail["documents"][doc]["leaves"])
                     for label,doc in (("pure",m.design_id),("scene",b.scene))}
    graph = read(Path(info["studies"]["integrated"]["folder"])/"graph.json")
    require(graph["physics_sha256"] == data[4], "DFM source graph mismatch")
    from ..l4_physics.dfm_logistics import member_intersection_angles
    welds=read(DOCS/(key+"_m2.json"))["direct_welds"]
    replay=member_intersection_angles(graph,return_details=True)[1]
    require(list(replay)==welds,"weld evidence does not match graph")
    info["dfm_joint_map"] = occurrences.angle_map(
        graph,welds,detail["documents"][m.design_id]["leaves"],
        info["dfm_splices_mm"],qualified=True)
    require(info["dfm_joint_map"]["distinct_part_pairs"]==info["tube_faces"]["fe_distinct"],
            "STEP and native cut pair inventory")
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


def _replay_guard_revision(spec, current, occt):
    """Replay the sealed historical input, then account for every current change.

    Old native checks and load results belong to the original geometry only.
    Rebuild its identity from the original shop, fit the guard joints in memory,
    and require byte-canonical equality to the entire newly fabricated shop.
    """
    from ..m1_physics import clash_guard, ssot_audit
    from ..m2_core import mechanics
    from ..mfg.mfg_assembly import finish_guard_joints
    from .r2_physics import ac

    layout, shop, _, _, current_physics = current
    path = Path(occt["step"]).parent / "parts.json"
    archive = read(path)
    original = ac.seal(archive)
    require(original == digest(path) == occt["occt"]["parts_sha256"], "archived shop changed")
    items = mechanics.md.takeoff(archive["parts"])
    graph = mechanics.system(spec, layout, items)
    physics = mechanics.identity(spec, graph, items).physics_sha256
    for side in layout["sides"].values():
        finish_guard_joints(archive["parts"], side)
    require(ac.seal(archive) == ac.seal(shop), "unexpected change outside fitted guard joints")
    require(current_physics != physics, "changed guards reused historical physics ID")
    rows = shop["parts"]
    ssot_audit.audit_transport(rows, layout)
    seats = ssot_audit.audit_end_contacts(rows)
    require(clash_guard.check(rows)["clash_count"] == 0, "revised guard clash")
    print("CURRENT PYTHON", spec.name, len(rows), "including references,",
          seats["end_checks"], "end checks, 0 clashes, no new native qualification", flush=True)
    return original, physics


def _check_current_drawings(spec, data, archived):
    """Recompile and audit the revised shop in memory, keeping the native replay read-only."""
    from ..l4_delivery.schema import find_vendor_markers
    from .compiler import compile_sw_manifest
    from .mfg_pack import _payload
    from .shop_audit import readback

    layout, shop, _, graph, physics = data
    model = compile_sw_manifest(spec, layout, shop["parts"], physics_sha256=physics,
                                source_details={"safety_weight": graph["safety_weight"]})
    pack, files = _payload(model)
    report = readback(pack, files)
    require(report["passed"] and not report["engineering_release"] and
            report["vehicle_instances"] == len(model.instances), "current drawing inventory mismatch")
    def flanges(vehicle):
        return {p.mfg_drawing_id for p in vehicle.parts if p.kind == "bolted splice flange"}
    require(flanges(model) == flanges(archived) and len(flanges(model)) == 4,
            "unchanged splice flange drawings drifted")
    require(not find_vendor_markers(canonical_json(pack)) and all(
            not find_vendor_markers(raw.decode("utf-8-sig")) for raw in files.values()),
            "vendor marker in fabrication package")
    print("CURRENT DRAWINGS", spec.name, report["plate_drawings"], "plates,",
          report["member_drawings"], "members,", report["miter_instances"], "mitered instances,",
          report["dimension_entities"], "dimensions, audit PASS", flush=True)


def verify_v4_offline():
    """Verify the sealed V4-PROD flagship campaign and historical R2-R3 file integrity without launching solvers/CAD."""
    from ..l4_delivery.factory_checks import validate_factory_checks
    from ..l4_delivery.replay_verifier import verify_replay_manifest
    from ..l4_delivery.schema import find_vendor_markers
    from . import occurrences, proof, r2_interfaces, r2_physics as r2, r2_worker
    from .bundle import Bundle
    v4_docs = ROOT / "docs" / "v4_flagships"
    evidence_path = v4_docs / "v4_flagships_evidence.json"
    raw_text = evidence_path.read_text("utf-8")
    require(not find_vendor_markers(raw_text), "vendor marker in v4_flagships_evidence.json")
    v4 = json.loads(raw_text)
    check_engineering_release(v4)
    require(v4["stage"] == "V4-PROD" and v4["run_id"] == "v4prod" and v4["engineering_release"] is False,
            "unexpected V4 flagship evidence stage")
    for name, sha in v4["file_hashes"].items():
        require(matches_repo_text(v4_docs / name, sha), "V4 artifact changed " + name)

    # Confirm historical R2-R3 published artifacts remain untouched and non-release.
    r2_ref = read(DOCS / "r2_flagships_evidence.json")
    check_engineering_release(r2_ref)
    for name, sha in r2_ref["file_hashes"].items():
        require(matches_repo_text(DOCS / name, sha), "historical R2-R3 artifact mutated " + name)

    audit = ROOT / "LlmWpfPrototype/Research/Storage/archive_results.py"
    status = json.loads(subprocess.check_output(
        [str(SCIENCE), "-I", "-B", "-S", "-X", "utf8", str(audit), "--status"], cwd=ROOT
    ))
    require(status["wlb"] and status["pending"] == 0, "WLB not ready")
    active = sum(p["active"] for p in check_idle())
    require(active == 0, "active CAD/CAE session detected")

    total_views = 0
    for key, design_id in VEHICLES.items():
        entry = v4["vehicles"][key]
        spec, data = r2.prepare(key)
        m_rec = read(v4_docs / f"{key}_m2.json")
        occt_rec = read(v4_docs / f"{key}_occt.json")
        int_rec = read(v4_docs / f"{key}_integrated.json")
        proof_rec = read(v4_docs / f"{key}_proof_125_150.json")
        contract = read(v4_docs / f"{key}_norm_contract.json")
        factory = read(v4_docs / f"{key}_factory_checks.json")
        original, physics_id = _replay_guard_revision(spec, data, occt_rec)
        require(
            physics_id == m_rec["physics_sha256"] == occt_rec["physics_sha256"] == int_rec["physics_sha256"]
            == entry["physics_sha256"]
            and original == m_rec["parts_sha256"] == entry["parts_sha256"]
            and not m_rec["failures"] and m_rec["dfm"]["passed"]
            and occt_rec["occt"]["internal_mm3"] == occt_rec["occt"]["bridge_mm3"]
            == occt_rec["occt"]["reference_reference_mm3"] == 0.0,
            f"V4 physics/OCCT mismatch on {key}",
        )
        orig_idocs, orig_irun = r2_interfaces.DOCS, r2_interfaces.RUN_ID
        try:
            r2_interfaces.DOCS, r2_interfaces.RUN_ID = v4_docs, "v4prod"
            faces = r2_interfaces.verify(key, m_rec, occt_rec)
        finally:
            r2_interfaces.DOCS, r2_interfaces.RUN_ID = orig_idocs, orig_irun
        require(faces["fe_distinct"] == entry["dfm_joint_map_pairs"], f"V4 tube_faces mismatch on {key}")
        require(
            int_rec["all_passed"] and int_rec["log"]["error_count"] == int_rec["log"]["warning_count"] == 0
            and len(int_rec["signed_buckling"]) == 216 and int_rec["wlb_after"]["pending"] == 0
            and proof_rec["error_count"] == proof_rec["warning_count"] == 0
            and proof_rec["dynamic_1_25x"]["passed"] and proof_rec["static_1_5x"]["passed"],
            f"V4 ANSYS 18.0 proof mismatch on {key}",
        )
        require(
            contract["status"] == "PASS" and len(contract["standard_packs"]) == 18
            and contract["engineering_release"] is False,
            f"V4 18-norm contract mismatch on {key}",
        )
        validate_factory_checks(factory, contract)
        b = Bundle(Path(entry["export_folder"]))
        _check_current_drawings(spec, data, b.model)
        orig_wdocs = r2_worker.DOCS
        try:
            r2_worker.DOCS = v4_docs
            sw, detail, _ = proof.document_summary(b, occt_rec)
        finally:
            r2_worker.DOCS = orig_wdocs
        _, inv_csv = occurrences.compare(b, occt_rec, detail["documents"])
        require((v4_docs / f"{design_id}_occurrences.csv").read_text("utf-8") == inv_csv,
                f"V4 occurrences mismatch on {key}")
        for doc_name in (design_id, b.scene):
            occurrences.splice_readback(b, detail["documents"][doc_name]["leaves"])
        step_info = proof.step_evidence(b)
        require(step_info["sha256"] == entry["step"]["sha256"], f"V4 STEP hash drift on {key}")
        require(len(entry["views"]) == 13, f"expected 13 V4 views on {key}")
        for vname, vmeta in entry["views"].items():
            require(digest(Path(vmeta["bmp"])) == vmeta["sha256"], f"V4 view drift {key}:{vname}")
        total_views += len(entry["views"])
        replay_audit = verify_replay_manifest(Path(entry["manufacturing_pack"]["replay_manifest"]))
        require(replay_audit.verified and replay_audit.files_valid == replay_audit.files_checked,
                f"V4 delivery replay verify failed on {key}")
        print(
            "OFFLINE V4", design_id, sw["parts"], "parts", sw["mate_count_scene"], "mates",
            len(entry["views"]), "views", f"replay={replay_audit.files_valid}/{replay_audit.files_checked}",
            flush=True,
        )
    print(
        f"PASS V4-PROD offline (2 flagships, 18 norm packs, {total_views} native views, "
        f"pending {status['pending']}, active {active}, engineering_release=false)"
    )
    return 0


def offline():
    """Replay all checks from local files without launching any solver, OCCT or CAD."""
    from .chronology import trace
    require(Path(sys.executable).resolve()==SCIENCE,"scientific interpreter required")
    if (ROOT / "docs" / "v4_flagships" / "v4_flagships_evidence.json").is_file():
        return verify_v4_offline()
    state=serialized_gate()
    reference=read(DOCS/"r2_flagships_evidence.json")
    for name,sha in reference["source_hashes"].items():
        require(digest(ROOT/name)==sha,"source changed "+name)
    check_engineering_release(reference)
    from .r2_geometry_checks import verify
    from .r2_report import pytest_record
    require(reference["stage"]=="R2-R3" and reference["run_id"]==RUN_ID and reference["engineering_release"] is False
            and reference["pytest"]==pytest_record() and reference["additional_occt"]==verify(),
            "inspection evidence or test scope")
    require(trace()==read(DOCS/"serial_history.json"), "serial evidence has changed")
    for key in ("smoke","control","compound"):
        data=validate_control(key)
        require(canonical_json(data)==canonical_json(reference["controls"][key]),"control mismatch")
        print("OFFLINE",key,data["volume_mm3"],"mm3",flush=True)
    records={}
    for key in VEHICLES:
        data=verify_case(key,verify_files=True)
        records[key]=data
        require(canonical_json(data)==canonical_json(reference["vehicles"][key]),
                "published summary differs from disk "+key)
        print("OFFLINE",data["vehicle"],data["solidworks"]["parts"],"parts",
              data["solidworks"]["mate_count_scene"],"mates",len(data["views"]),"views",flush=True)
    for name,sha in reference["file_hashes"].items():
        require(digest(DOCS/name)==sha,"artifact changed "+name)
    from .r2_report import inspection_page,detail_tables,signed_table,physics_table,dfm_table
    rebuilt={**detail_tables(records),"signed_buckling.csv":signed_table(records),
             "ansys_vs_m2.csv":physics_table(records),"dfm_joint_map.csv":dfm_table(records)}
    for filename,text in rebuilt.items():
        require((DOCS/filename).read_text("utf8")==text,"audit table does not replay "+filename)
    require((DOCS/"R2_inspection.html").read_text("utf8")==inspection_page(reference["vehicles"]),
            "inspection index and native evidence disagree")
    print("PASS R2-R3 offline, pending",state["pending"],"active",sum(p["active"] for p in check_idle()),
          "engineering_release=false")
    return 0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Read-only replay of the archived flagship campaign")
    parser.add_argument("--offline", action="store_true", required=True)
    parser.parse_args()
    raise SystemExit(offline())
