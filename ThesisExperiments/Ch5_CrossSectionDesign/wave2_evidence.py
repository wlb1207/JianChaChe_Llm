"""Build or check the 2B evidence ledger without starting SW, MAPDL or an archive submission.

Requires the original E: case folders and mounted WLB. Input bridge profiles
are never written. The historical 2A table is always read-only.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

import design_space_contract as space
import dynamic_case_registry as reg
from native_edit_audit import cad_files
from native_station_audit import centres, check_stations, extrema
from wave2_cases import STUDY, native_witness, read, replay, require
from wave2_geometry import archived_text, grid, proposal
from wave2_native import CASES, OEM, ROOT, TOP, design_for, digest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DOCS = REPO / "docs"
LOGS = ROOT / "logs"
RUNS = reg.ap.DEFAULT_RUNS / STUDY
ACCEPTED = {
    "N65": ("N65b", "four", "n65", {}),
    "N47": ("N47b", "one", "n47_guard_pcg", dict(pcg=True, exact=True)),
    "G4350": ("G4350a", "one", "g4350", {}),
    "A150": ("A150a", "one", "a150_pcg", dict(pcg=True)),
    "G4200p5": ("G4200p5a", "one", None, {}),
    "G4450": ("G4450a", "one", None, {}),
}
# Dimensions are the original thin-wall extrusions and sketch lengths, not the part labels.
LENGTHS = {5:[6000.], 10:[6375.], 12:[6187.], 15:[6189.,6251.],
           16:[6051.,6158.], 8:[6650.], 9:[6705.]}


def pick(obj, keys):
    return {k:obj[k] for k in keys.split()}


def file_info(path):
    return dict(path=str(path), bytes=path.stat().st_size, sha256=digest(path))


def compact(features):
    return dict(checked=features.get("features_checked"), errors=len(features["red_errors"]),
                warnings=len(features["yellow_warnings"]))


def unchanged_sources():
    prior = read(LOGS / "readonly_before.json")
    counts = Counter()
    for filename, (size, mtime, checksum) in prior.items():
        path = Path(filename)
        require(path.is_relative_to(REPO) or path.is_relative_to(OEM), "Unexpected protected path")
        counts["OEM" if path.is_relative_to(OEM) else path.relative_to(REPO).parts[0]] += 1
        stat = path.stat()
        require(size == stat.st_size and mtime == stat.st_mtime_ns and checksum == digest(path),
                f"Changed protected source {path}")
    return dict(snapshot=file_info(LOGS / "readonly_before.json"), files=len(prior),
                size_mtime_sha256_identical=True, counts=dict(counts))


def reference(source):
    folder = ROOT / "OEMview1"
    ev = folder / "placement_evidence"
    ref = read(ev / "reference.json")
    require(ref["read_only"] and ref["revision"] == "26.0.0" and
            ref["files_sha256"] == cad_files(OEM) == cad_files(folder) and
            ref["assembly_readback_sha256"] == digest(ev / "assembly.json") and
            ref["stair_extrema_sha256"] == digest(ev / "stair_reference.tsv"),
            "Different native source")
    angle = math.degrees(math.atan2(28,45))
    require(len(ref["axes"]) == 6 and all(abs(a["deg"]-angle)<1.e-7 for a in ref["axes"])
            and len(ref["p13"]) == 12 and all(abs(a["angle_deg"]-32)<1.e-7 for a in ref["p13"].values())
            and all(abs(p-509.5467)<1.e-6 for p in ref["p13_pitch_mm"]), "OEM angular datum")
    ref["native_files"] = len(ref.pop("files_sha256"))
    ref.update(evidence=file_info(ev / "reference.json"), chord_deg=angle, tread_deg=32.,
               angle_difference_deg=32-angle, pitch_projection=[45/53,28/53],
               nominal_bay_exact_mm=[1220*45/53,1220*28/53],
               apdl_csv_pitch_mm=[reg.ap.DX_ARM,reg.ap.DY_ARM])
    files = [source.parent / "左右协同设计/固定角复核与三组实测/index.html",
             OEM.parent / "stair_variant.py", OEM.parent / "continuous_midspan.py",
             OEM.parent / "generate_car.py", reg.ap.BASELINE_CSV]
    return dict(reference=ref, inputs=[file_info(f) for f in files])


def measured_stations(ev, delta, plan=None):
    """Measure translation from B-rep extrema, never from APDL stations."""
    tsv = ev / reg.TSV
    met = read(ev / "adaptive_metrology.json")
    require(met["static_projection"]["tsv_sha256"] == digest(tsv), "Stale extrema")
    z0 = met["assembly_origin"]["midplane_z"]
    parts = centres(extrema(tsv))
    result = []
    for sign in (-1,1):
        def group(prefix):
            return sorted((abs(z-z0)-delta,y) for k,(_,y,z) in parts.items()
                          if k.startswith("桁架2") and "/"+prefix in k and sign*(z-z0)>0)
        web = group("7-方管")[0]
        seat = group("20-下")[0]
        mark = dict(sign=sign, P7_nearest_body_center_mm=web, P20_lower_body_center_mm=seat,
                    P7_minus_P20_horizontal_mm=web[0]-seat[0])
        if plan:
            tubes = group("13-方管")
            intervals = [dict(angle_deg=math.degrees(math.atan2(b[1]-a[1],b[0]-a[0])),pitch_mm=math.dist(a,b))
                         for a,b in zip(tubes,tubes[1:])]
            # The top independent landing is not part of the repeated array.
            last = intervals.pop()
            require(len(intervals)==plan["stair_intervals"] and all(
                abs(i["angle_deg"]-math.degrees(math.atan2(28,45)))<1.e-6 and
                abs(i["pitch_mm"]-plan["stair_pitch_mm"])<.001 for i in intervals),
                "P13 inclination or repeated pitch inconsistent")
            mark.update(p13_array=intervals, independent_upper=last)
        result.append(mark)
    return result


def historical_comparison():
    """Negative arm evidence is displacement only. No CAD eligibility promotion."""
    rows = []
    for prior in space.CONTRACT["native_readback_only"]:
        n1,n2,delta,arm,*dims = prior["parameters"]
        if (n1,n2,delta) != (4,5,100.) or dims != [70,70,5,5,5] or arm not in (-70.,-100.,10.):
            continue
        tag = prior["copy"]
        root = OEM.parent/tag
        ev = root/"placement_evidence"
        audit = OEM.parents[1]/"exports"/"oem_span_v1"/(tag+"_audit.json")
        require(not prior["identity_verified"] and digest(audit)==prior["audit_sha256"] and
                digest(ev/"saved_readback.json")==prior["saved_sha256"] and
                digest(root/"design.json")==prior["design_sha256"], "Historical input changed")
        rows.append(dict(arm_mm=arm, copy=tag, source=file_info(ev/reg.TSV),
                         stations=measured_stations(ev,delta), cad_verified=False))
    rows.sort(key=lambda r:r["arm_mm"])
    require([r["arm_mm"] for r in rows] == [-100.,-70.,10.], "Historical motion samples missing")
    for i in range(2):
        seats = [r["stations"][i]["P20_lower_body_center_mm"] for r in rows]
        webs = [r["stations"][i]["P7_nearest_body_center_mm"] for r in rows]
        for j in (1,2):
            length = rows[j]["arm_mm"]-rows[0]["arm_mm"]
            require(math.dist(seats[0],seats[j])<.001 and
                    math.dist([b-a for a,b in zip(webs[0],webs[j])],[45*length/53,28*length/53])<.001,
                    "Unexpected root motion")
    return rows


def arm_errors(met, design):
    shift = 1220*(design["n2"]-5) + design.get("arm_delta_mm",0.)
    expected = sorted((part,x+shift) for part,lengths in LENGTHS.items() for x in lengths)
    actual = sorted(met["arm_dimensions"],key=lambda r:(int(r["part"].split("-")[0]),r["measured_mm"]))
    out = []
    for (part,length), item in zip(expected,actual,strict=True):
        error = item["measured_mm"]-length
        require(int(item["part"].split("-")[0]) == part and abs(error)<.02, "Incorrect saved arm")
        out.append(dict(**item, target_mm=length, error_mm=error))
    return out


def native(case):
    tag, edit, _, _ = ACCEPTED[case]
    design, ev, row = native_witness(case,tag,edit)
    n1,n2,delta,arm,*dims = row["parameters"]
    require(row == space.cad_record(n1,n2,delta,arm,dims), "Unbound CAD record "+tag)
    one = read(ev/"level1.json")
    two = read(ev/("edit_"+edit)/"level2.json")
    a = read(ev/"cad_audit.json")
    m = a["brep_metrology"]
    plan = read(ev.parent/"component_schedule.json")
    issues = compact(m["feature_recheck"])
    require(not m["open_warnings"] and not issues["errors"] and not issues["warnings"]
            and m["static_projection"]["tsv_sha256"] == row["extremes_sha256"]
            and a["placement_audit"]["all_instances_checked"], "Native reopen failed")
    stages = []
    for item in two["stages"]:
        data = pick(item, "stage wall_target_mm wall_actual_mm top_volume_mm3 solid")
        data["set_status"] = item.get("set_status")
        data["features"] = {key:compact(value) for key,value in item["features"].items()}
        stages.append(data)
    second = pick(two, "pid revision driver part passed saved_cad_hashes_unchanged")
    second.update(stages=stages, saved_files=len(two["file_sha256"]),
                  volume_change_mm3=stages[1]["top_volume_mm3"]-stages[0]["top_volume_mm3"],
                  placements={k:pick(v,"components fixed_count") for k,v in two["placements"].items()})
    if "floating_edit" in two:
        motion = two["floating_edit"]
        second["gauge_edit"] = pick(motion,"passed freedom native_mates_added")
        second["gauge_edit"]["saved_floating"] = bool(motion.get("saved_floating"))
        second["gauge_edit"]["stages"] = [
            dict(**pick(x,"rail_target_mm rail_actual_mm delta_gauge_mm"), drivers=len(x["driver_changes"]),
                 stations=x["stations"]["issues"], **{k: x[k] for k in ("top","truss1")})
            for x in motion["stages"]]
    steps = pick(plan,"stair_intervals stair_pitch_mm stair_run_mm stair_rise_mm")
    errors = arm_errors(m,design)
    first = dict(**pick(one,"solidworks_pid revision identity stations"),
                 datum=pick(one["datum"],"gauge_error_mm p13_max_offset_mm p20_max_offset_mm status issues"),
                 schedule=pick(plan,"rail_target_mm rail_bays_mm arm_extension_each_mm"), stairs=steps,
                 measured=pick(m,"body_count all_instances active_instances overall_width_mm overall_height_mm "
                                 "portal_gauge_mm towers delta_width_vs_envelope_mm delta_height_vs_envelope_mm "
                                 "delta_gauge_vs_layout_mm force_rebuild_all open_warnings read_only"),
                 features=issues, initial_top=compact(a["top_audit"]),
                 station_extrema=measured_stations(ev,delta,plan),
                 static_projection=pick(m["static_projection"],"status lower_mm upper_mm limit_mm full_3d_verified"),
                 arm_dimensions=errors, max_abs_arm_error_mm=max(abs(v["error_mm"]) for v in errors),
                 outside_sandbox=a["outside_sandbox"], placement=a["placement_audit"]["status"],
                 interference=pick(a["interference_top"],"count total_vol_mm3 top20"), assembly_release=one["identity"]["assembly_release"])
    index = int({"one":1,"four":4}[edit])
    return dict(record=row, design=design, assembly=str(ev.parent/TOP), evidence=str(ev), level1=first,
                level2=second, logs=[file_info(LOGS/name) for name in (tag+".log", f"{tag}_edit{index}.log")],
                screenshots=[file_info(ROOT / (tag+ext)) for ext in ("_iso.bmp","_side.bmp")],
                whole_vehicle_verified=False, engineering_release=False)


def rejected_trials():
    invalid = {}
    for tag in ("N65a","N47a"):
        folder = ROOT/tag
        ev = folder / "placement_evidence"
        tsv = ev / reg.TSV
        audit = read(ev / "cad_audit.json")
        stations = check_stations(tsv,read(folder/"component_schedule.json"))
        require(stations["issues"], "Original station failure missing")
        invalid[tag] = dict(accepted=False, station_check=stations, source=file_info(tsv),
                            log=file_info(LOGS/(tag+".log")), image=file_info(ROOT/(tag+"_side.bmp")),
                            interference=pick(audit["interference_top"],"count total_vol_mm3"))
    errors = []
    for i in range(1,4):
        log = LOGS / f"N65b_edit{i}.log"
        text = log.read_text("utf-8-sig")
        fail = next(v for v in text.splitlines() if v.startswith(("pywintypes.com_error:", "RuntimeError:")))
        errors.append(dict(log=file_info(log), failure=fail, accepted=False))
    return dict(saved_variants=invalid, edit_attempts=errors)


def verified_case(case, row):
    _, _, name, options = ACCEPTED[case]
    folder = RUNS/name
    record = row["record"]
    fresh = replay(folder,record,**options)
    saved = folder / "archive_readback.json"
    require(read(saved) == json.loads(reg._encode(fresh)), "Different archived result")
    params = reg._params(row["design"],read(folder/"analysis.json"), folder)
    text, meta = reg.ap.render_apdl_macro(params)
    require(fresh["registration"]["convention_version"]=="0A-2B" and
            archived_text(text) == (folder/"case.mac").read_text("ascii"),
            "Cannot reproduce the sealed 2B command stream")
    raw = read(folder/"apdl_audit.json")
    post,summary = fresh["fea_post_audit"],fresh["summary"]
    require(raw["ok"] and raw["p16_support_verified"] and raw["p16"]["roof_csv"]["ok"]
            and post["clearance"]["ok"] and len(post["steps"]) == 11 and not post["failures"]
            and not summary["engineering_release"], "Insufficient 11-step evidence")
    metrics = pick(summary,"returncode ansys_errors ansys_warnings step_map p16_support_verified p16_weld_verified "
                           "min_rfy_n min_rfy_step static_stiffness combined_response task_specific stress_combinations "
                           "lc7_max overall_pass violations modal_status fatigue_status max_abs_residual "
                           "max_force_error_n max_moment_error_nmm max_ems_error_mpa roof_pairs archive_receipt")
    metrics["max_u_error_mm"] = max(s["max_u_error_mm"] for s in post["steps"].values())
    metrics["fea_mass_kg"] = post["mass"]["fea_kg"]
    metrics["loaded_clearance"] = pick(post["clearance"], "minimum required_mm ok")
    metrics["component_order"] = post["component_order"]
    metrics["steps"] = {key:pick(s,"residual incremental_residual max_u_error_mm ems")
                        for key,s in post["steps"].items()}
    metrics["contrasts"] = post["contrasts"]
    return dict(case_id=name, folder=str(folder), design_sha256=record["design_sha256"],
                measured_tsv_sha256=record["extremes_sha256"], engineering_release=False,
                independent_audit_ok=True, archived_rst_rechecked=True, command_stream_reproduced=True,
                apdl_ascii=True, settings=read(folder/"analysis.json"), live_n=params.live_total_n,
                wind_pa=params.wind_q_pa, cx=params.wind_cx,
                p18_connection=meta["stair_mapping"]["p18_connection"],
                guard_stubs=meta["guard_stub_registration"],
                registration=file_info(folder/"registration.json"), readback=file_info(saved),
                file_sha256=fresh["registration"]["files_sha256"], archive=fresh["archive"], results=metrics)


def failed_solves(success):
    """Preserve negative audits. Storage's parametric contract requires ok == true."""
    accepted = {r["case_id"] for r in success.values()}
    out = {}
    from solver_storage import nt
    for folder in sorted(RUNS.iterdir()):
        if not folder.is_dir() or folder.name in accepted:
            continue
        reg_data = read(folder/"registration.json")
        audit = read(folder/"apdl_audit.json")
        require(reg_data["status"] == "AUDIT_FAILED" and not audit["ok"]
                and not (folder/"archive_receipt.json").exists(), "Unaccounted for study folder")
        files = [file_info(f) for f in sorted(folder.iterdir())
                 if f.suffix in nt.FORMATS and f.stat().st_size >= nt.MIN_BYTES]
        out[folder.name] = dict(status=reg_data["status"], folder=str(folder),
             archive_eligible=False, queued=False, preserved_local=files,
             registration=file_info(folder/"registration.json"), audit=file_info(folder/"apdl_audit.json"),
             settings=read(folder/"analysis.json"), **pick(audit,"returncode ansys_errors ansys_warnings post_error"),
             p18_connection=audit["meta"]["stair_mapping"]["p18_connection"],
             max_abs_residual=audit["fea_post_audit"]["max_abs_residual"])
    return out


def guard_comparison(before,after):
    """Differentiate solver settings from the geometric correction itself."""
    a,b = (RUNS/name for name in (before,after))
    for file in ("design.json","analysis.json",reg.TSV):
        require(digest(a/file) == digest(b/file), "Different numerical comparison")
    def macro(folder):
        return (folder/"case.mac").read_text("ascii").splitlines()
    diffs = []
    for i,(old,new) in enumerate(zip(macro(a),macro(b),strict=True),1):
        if old == new:
            continue
        ka,kb = old.split(","),new.split(",")
        require(ka[0] == "K" and ka[:3]==kb[:3] and ka[4:]==kb[4:]
                and abs(float(ka[3])-float(kb[3])-.002)<1.e-9, "Unexpected command change")
        diffs.append(dict(line=i,before=old,after=new))
    require(len(diffs) == 8, "Unexpected changed stations")
    return dict(before=before, after=after, lines=len(macro(a)), differences=diffs,
                same_settings_design_and_tsv=True)


def rail_grid():
    from fixed_span import fixed_delta, layout_spec, NOMINAL_TOL_MM
    from design_contract import normalize_design
    design = design_for("G4350")
    design.pop("fixed_span")
    rows = []
    for gauge in (2625., 3675., 4199., 4199.2, 4199.5, 4199.999997, 4200., 4200.000003,
                  4200.49, 4200.5, 4200.51, 4200.999, 4201., 4350., 4450., 4450.0001234,
                  4725., 4725.00001, 4999.5001, 5250., 6300., 7875.):
        bridge = dict(design["bridge"],rail_gauge_mm=gauge)
        choices = [(n, fixed_delta(n,5,bridge)) for n in range(3,8)]
        ((n,delta),) = [(a,b) for a,b in choices if abs(1050*a+2*b-gauge) <= NOMINAL_TOL_MM]
        d = normalize_design(dict(design,n1=n,bridge=bridge))
        proof = proposal(d,historical=True)
        rows.append(dict(rail_mm=gauge,n1=n,inner_delta_mm=delta,
                         bays_mm=layout_spec(n,5,delta)["bays_mm"],pins_mm=proof["pins_mm"],
                         ascii_lf_sha256=proof["ascii_lf_sha256"]))
    return rows


def controls(source):
    from reclassify_212 import SOURCES
    return {f:digest(source / f) for f in SOURCES}


def corrected_replay(comparison):
    """Correct first-hit names only. Leave all historical candidates, scores and hashes intact."""
    from blindzone import reconcile_hits, STAGES
    report = read(comparison)
    rows = report["blindzone_rows"]
    partition = reconcile_hits(rows)
    changes = set(partition["reconciliation"]["flat_extended_arm_cases"])
    for row in rows:
        if row["name"] in changes and row["first"] == "flat":
            row["first"] = "flat_extended_arm"
            row["attempts"]["flat_extended_arm"] = row["attempts"].pop("flat")
    report["closure"].update(partition)
    report["closure"]["controls"]["order"] = list(STAGES)
    return report


def evidence(source, comparison):
    from fea_post_audit import FORCE_TOL_N, MOMENT_TOL_NMM, STRESS_TOL_MPA
    from solver_storage import queue
    ref = reference(source)
    contract = HERE / "design_space_contract.json"
    report = corrected_replay(comparison)
    lock = read(DOCS/"physics_convention_lock.json")["wave2_2b"]
    require(report["convention_version"] == lock["convention_version"] == "0A-2B"
            and report["contract_sha256"] == lock["original_contract_sha256"]
            and lock["contract_sha256"] == digest(contract)
            and report["source_sha256"] == controls(source)
            and report["closure"]["source_2a_sha256"] == digest(DOCS/"wave2_2a_212_reclass.json")
            and report["closure"]["baseline_geometry_reproduced"]
            and len(report["rows"])==212 and len(report["blindzone_rows"])==111, "Stale 212 replay")
    print("Source hashes checked",flush=True)
    baseline = LOGS/"before_189.json"
    scan = grid(baseline,historical=True)
    require(not report["probes"]["failures"] and scan["after_passed"]==189, "Mapping discrepancy")
    print("Reissued 189 command streams",flush=True)
    copies = {case:native(case) for case in ACCEPTED}
    require(set(CASES) == copies.keys() and
            {v["record"]["copy"] for v in copies.values()} ==
            {r["copy"] for r in space.CAD["verified"] if r["copy"].startswith(STUDY+"/")},
            "Mismatch between tested and declared CAD records")
    cases = {}
    for case,row in copies.items():
        if ACCEPTED[case][2] is not None:
            cases[case] = verified_case(case,row)
            print("Verified saved CAD, request, macro, RST and receipts",case,flush=True)
    failed = failed_solves(cases)
    files = [f for r in cases.values() for f in r["archive"].values()]
    require(not any(queue.PENDING.glob("*.json")), "There are pending submissions")
    return dict(convention_version=report["convention_version"], baseline_commit="fbb48581a42599041f390864b08af9443bedab1e",
                branch="feature-intelligent-design-v3", repository=str(REPO), cad_root=str(ROOT), runs_root=str(RUNS),
                engineering_release=False, whole_vehicle_verified=False, physical_infeasibility_proved=False,
                scope="2B static study with independent measured CAD and MAPDL readback. No weld or boarding release.",
                contract_sha256=report["contract_sha256"], readonly=unchanged_sources(), angle=ref,
                historical_motion_only=historical_comparison(),
                scan_before=file_info(baseline), scan_189=scan, gauge_probes=rail_grid(), replay_212=report,
                cad=copies, rejected_cad=rejected_trials(), mapdl=cases, rejected_mapdl=failed,
                guard_comparison=guard_comparison("n47_seat_k9_pcg","n47_guard_pcg"),
                criteria=dict(force_n_lt=FORCE_TOL_N,moment_nmm_lt=MOMENT_TOL_NMM,ems_mpa_lt=STRESS_TOL_MPA,
                              u_error_mm_le=.001, geometry_merge_mm=.6, vertical_link_dx_mm=.05),
                wlb=dict(confirmed_files=len(files),bytes=sum(f["bytes"] for f in files),
                         verified_cases=len(cases), pending=0,
                         unsuccessful_unqueued_cases=len(failed),
                         unsuccessful_unqueued_files=sum(len(f["preserved_local"]) for f in failed.values()),
                         unsuccessful_unqueued_bytes=sum(k["bytes"] for r in failed.values() for k in r["preserved_local"])))


def format_evidence(obj, depth=0):
    """Keep one line per scan or replay record and indent the shorter summaries."""
    if isinstance(obj,dict) and obj:
        margin = "  "*depth
        pairs = [margin+"  "+json.dumps(k,ensure_ascii=False)+": "+format_evidence(v,depth+1)
                 for k,v in obj.items()]
        return "{\n"+",\n".join(pairs)+"\n"+margin+"}"
    if isinstance(obj,list) and obj and isinstance(obj[0],dict):
        margin = "  "*depth
        rows = [margin+"  "+json.dumps(r,ensure_ascii=False,allow_nan=False) for r in obj]
        return "[\n"+",\n".join(rows)+"\n"+margin+"]"
    return json.dumps(obj,ensure_ascii=False,allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path,help="Read-only 212 profile directory")
    parser.add_argument("comparison",type=Path,help="Original sealed 2B replay2b_3.json")
    parser.add_argument("--write",action="store_true",help="Create the 2B JSON only when it does not exist")
    args = parser.parse_args()
    target = DOCS/"wave2_2b_sw_blindzone.json"
    if args.write and target.exists():
        raise FileExistsError(target)
    proof = evidence(args.source,args.comparison)
    text = format_evidence(proof)+"\n"
    if args.write:
        with target.open("x",encoding="utf8",newline="\n") as stream:
            stream.write(text)
    require(read(target) == json.loads(text), "Published ledger differs from original evidence")
    print("Verified",target,digest(target),proof["wlb"])


if __name__=="__main__":
    main()
