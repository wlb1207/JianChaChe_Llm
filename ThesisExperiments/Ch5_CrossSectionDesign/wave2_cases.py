"""Recheck a 2B saved SW copy before one explicit serial MAPDL run or archival replay."""
import argparse
import json
import math
from pathlib import Path
import re

import dynamic_case_registry as reg
from design_contract import check_cad_evidence, design_bytes, design_hash, native_datum_review
from fea_post_audit import audit_rst
from native_edit_audit import cad_files
from native_station_audit import check_stations
from wave2_native import CASES, ROOT, TOP, design_for, digest, folder_for, save

STUDY = ROOT.name
OPTIONS = dict(p16_mode="bearing", p16_mesh_mm=40., end_load_mode="plate", eccentric_ratio=1.,
               task_limit_mm=48., test_load_split="legacy_scaled", full_envelope=True,
               wind_cx=1.30, lc7_footprint_mm=200.)


def require(test, reason):
    if not test:
        raise ValueError(reason)


def read(file):
    return json.loads(file.read_bytes())


def side_contact(evidence,audit,plan):
    """Check measured face distances on reopening, separately from P17 clearance."""
    table = evidence/"stair_saved.tsv"
    rows = [s.split("\t") for s in table.read_text("utf16").splitlines()]
    seat = audit["truss2"]["stair"]["reopen"]
    first = seat["first_tube"]
    targets = {first, "20-下-方管70×70×5-1280-2",
               *(f"21-方管50×50×5-120-{i}" for i in range(1,6))}
    readings = [(r[2],float(r[3])) for r in rows if len(r)==4 and r[0]=="D" and
                r[1]=="18-花纹板-4×400×1200-1" and r[2] in targets]
    gaps = dict(readings)
    require(rows[-1][0]=="COMPLETE" and Path(rows[-1][1]).resolve().is_relative_to(evidence.parent)
            and len(readings)==len(gaps)==7 and gaps.keys()==targets and first.startswith("13-方管50")
            and seat["tread_count"]==plan["stair_intervals"]+1 and seat["seat_status"]==3
            and not seat["features"]["red_errors"] and not seat["features"]["yellow_warnings"]
            and all(math.isfinite(v) and 0<=v<=.01 and abs(v-seat["support_distances_mm"][k])<1e-9
                    for k,v in gaps.items()), "Unconfirmed side contact on the saved P18 landing")
    return dict(stair_saved_sha256=digest(table),first_tube=first,contact_count=len(gaps),
                max_gap_mm=max(gaps.values()), first_tube_gap_mm=gaps[first], weld_verified=False)


def native_witness(case, tag, edit, *, batch=ROOT, design_factory=design_for):
    root = folder_for(tag, batch)
    d = design_factory(case)
    wall = d["chord_mm"][2]
    evidence = root/"placement_evidence"
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,30}", edit), "Invalid edit ID")
    edit_path = evidence/("edit_"+edit)/"level2.json"
    require(edit_path.resolve() == edit_path and (root/"design.json").read_bytes() == design_bytes(d),
            "Unexpected evidence or design")
    plan = read(root/"component_schedule.json")
    audit = read(evidence/"cad_audit.json")
    met = read(evidence/"adaptive_metrology.json")
    one, two = read(evidence/"level1.json"), read(edit_path)
    check = check_cad_evidence(d, audit)
    require(check == one["identity"] and check["evidence_complete"] and check["identity_match"]
            and not one["datum"]["issues"] and not native_datum_review(d, audit)["issues"]
            and plan["design_sha256"] == met["design_sha256"] == design_hash(d)
            and met == audit["brep_metrology"] and met["force_rebuild_all"] and met["read_only"]
            and not met["feature_recheck"]["red_errors"] and not met["feature_recheck"]["yellow_warnings"]
            and not one["stations"]["issues"] and one["stations"] == check_stations(evidence/reg.TSV, plan)
            and met["static_projection"]["assembly_sha256"] == digest(root/TOP)
            and met["static_projection"]["proof_sha256"] == digest(evidence/"projection.json"),
            "Missing or stale Level 1 evidence")
    require(two["passed"] and two["saved_cad_hashes_unchanged"] and two["design_sha256"] == design_hash(d)
            and one["revision"] == two["revision"] == "26.0.0" and two["pid"] != one["solidworks_pid"]
            and two["file_sha256"] == cad_files(root)
            and [s["wall_target_mm"] for s in two["stages"]] == [wall, wall+.5, wall]
            and all(s["solid"]["matches_nominal"] and abs(s["wall_actual_mm"]-s["wall_target_mm"]) < 1e-6
                    and set(s["features"]) == {"tube","truss1","truss2","top"}
                    and all(f["features_checked"] > 0 and not f["red_errors"] and not f["yellow_warnings"]
                            and f["rebuild_ok"] for f in s["features"].values()) for s in two["stages"]),
            "Incomplete native Level 2 edit")
    volumes = [s["top_volume_mm3"] for s in two["stages"]]
    require(volumes[1]-volumes[0] > 1 and abs(volumes[2]-volumes[0]) <= 1, "Assembly did not follow the driver")
    if d.get("fixed_span"):
        motion = two["floating_edit"]
        changed, restored = motion["stages"]
        require(motion["passed"] and abs(restored["rail_actual_mm"]-met["portal_gauge_mm"]) <= .01
                and abs(changed["rail_actual_mm"]-restored["rail_actual_mm"]) > .01
                and all(not s["stations"]["issues"] and abs(s["delta_gauge_mm"]) <= .01
                        and len(s["driver_changes"]) == 9 for s in motion["stages"])
                and set(motion["freedom"]) == {"top","truss1"}
                and all(v["fixed_after"] == 0 and v["components"] == two["placements"][k]["components"] > 0
                        and v["fixed_before"] == two["placements"][k]["fixed_count"]
                        and v["fixed_before"] == (0 if motion.get("saved_floating") else v["components"])
                        for k,v in motion["freedom"].items()), "Gauge edit did not propagate")
    record = dict(parameters=[d["n1"], d["n2"], d.get("fixed_span",{}).get("inner_delta_mm",0.),
                              d.get("arm_delta_mm",0.), *d["chord_mm"], d["web_mm"], d["col70_mm"]],
                  copy=batch.name+"/"+tag, design_sha256=design_hash(d), audit_sha256=digest(evidence/"cad_audit.json"),
                  identity_verified=True, interferences=check["interference_count"], gauge_mm=met["portal_gauge_mm"],
                  saved_sha256=digest(evidence/"saved_readback.json"), assembly_sha256=digest(root/TOP),
                  metrology_sha256=digest(evidence/"adaptive_metrology.json"), extremes_sha256=digest(evidence/reg.TSV),
                  level1_sha256=digest(evidence/"level1.json"), edit_id=edit, level2_sha256=digest(edit_path))
    if d["n2"] != 5:
        record["p18_side_contact"]=side_contact(evidence,audit,plan)
    return d, evidence, record


def archived_files(folder, registration):
    """Read-only receipt, target, link and SHA verification. No manual file movement."""
    from solver_storage import nt, queue
    nt.check_drives()
    receipts = {}
    for receipt in queue.DONE.glob("*.json"):
        item = queue._json(receipt)
        source = Path(item["source"])
        if source.parent != folder:
            continue
        code = item["slot"]
        require(receipt.stem == queue._key(item) and item["kind"] == "parametric", "Invalid local receipt")
        target = queue._slot_path(code, source.suffix)
        index = queue.REGISTRY/code[:2]/(code+".json")
        nt.confirm_link(source, target)
        require(queue._json(index) == item and source.name not in receipts
                and source.stat().st_size == item["bytes"] >= nt.MIN_BYTES
                and digest(source) == item["sha256"] == registration["files_sha256"][source.name],
                "WLB readback or receipt mismatch")
        receipts[source.name] = dict(source=str(source), target=str(target), receipt=str(receipt),
                                     registry=str(index), bytes=item["bytes"], sha256=item["sha256"])
    expected = {n for n in registration["files_sha256"]
                if Path(n).suffix in nt.FORMATS and (folder/n).stat().st_size >= nt.MIN_BYTES}
    require(set(receipts) == expected and "case.rst" in receipts and not any(queue.PENDING.glob("*.json")),
            "Missing WLB receipt or pending archive")
    return receipts


def replay(folder, record, *, beam_mm=None, deck_mm=None, pcg=False, exact=False):
    registration = reg.verify_registration(folder)
    r = read(folder/"apdl_audit.json")
    d, settings = read(folder/"design.json"), read(folder/"analysis.json")
    expected = {**reg.OPTIONS, **OPTIONS, "p16_extremes_tsv": reg.TSV}
    if beam_mm is not None:
        expected.update(mesh_esize=beam_mm)
    if deck_mm is not None:
        expected.update(deck_esize=deck_mm)
    if pcg:
        expected.update(linear_solver="pcg4")
    if exact:
        expected.update(keypoint_decimals=9)
    require(registration["status"] == "ARCHIVED" and registration["solves"] == 1
            and registration["design_sha256"] == record["design_sha256"]
            and registration["cad_extremes_sha256"] == record["extremes_sha256"]
            and len(registration["step_map"]) == 11 and (folder/"case.mac").read_bytes().isascii()
            and "ANSYS RUN COMPLETED" in (folder/"case.out").read_text("ascii", errors="ignore")
            and settings == expected
            and r["params"]["live_total_n"] == 20000. and r["params"]["wind_q_pa"] == 125.,
            "Unexpected MAPDL identity, status, settings or load")
    files = archived_files(folder, registration)
    post = audit_rst(folder/"case.rst", r["meta"], r["metrics"], reg._params(d, settings, folder),
                     bridge=dict(d["bridge"], outline=d.get("outline")))
    require(post["ok"] and json.loads(reg._encode(post)) == r["fea_post_audit"], "RST reread mismatch")
    return dict(folder=str(folder), registration_sha256=digest(folder/"registration.json"),
                archive=files, archived_rst_rechecked=True, native=record, registration=registration,
                fea_post_audit=post, summary=read(folder/"summary.json"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("tag")
    parser.add_argument("edit")
    parser.add_argument("case_id")
    parser.add_argument("--beam-mm", type=float, help="Optional beam mesh refinement, bearing remains 40 mm")
    parser.add_argument("--deck-mm", type=float, help="Optional deck shell refinement, bearing remains 40 mm")
    parser.add_argument("--pcg", action="store_true", help="Independent PCG solve with unchanged physical inputs")
    parser.add_argument("--fine-coordinates",action="store_true",help="Retain nine decimal places in beam coordinates")
    parser.add_argument("--run", action="store_true", help="Explicit one-time solve. Default is read-only.")
    args = parser.parse_args()
    d, evidence, record = native_witness(args.case, args.tag, args.edit)
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,60}", args.case_id), "Invalid case ID")
    folder = reg.ap.DEFAULT_RUNS/STUDY/args.case_id
    require(folder.resolve() == folder, "Redirected case folder")
    if args.run:
        print("NATIVE_VERIFIED", args.tag, record["extremes_sha256"], flush=True)
        options = dict(OPTIONS)
        if args.beam_mm is not None:
            options.update(mesh_esize=args.beam_mm)
        if args.deck_mm is not None:
            options.update(deck_esize=args.deck_mm)
        if args.pcg:
            options.update(linear_solver="pcg4")
        if args.fine_coordinates:
            options.update(keypoint_decimals=9)
        folder = reg.register_case(d, STUDY, args.case_id, runs_root=reg.ap.DEFAULT_RUNS, dry_run=False,
                                   p16_extremes_tsv=str(evidence/reg.TSV), **options)
    proof = replay(folder, record, beam_mm=args.beam_mm, deck_mm=args.deck_mm, pcg=args.pcg,
                   exact=args.fine_coordinates)
    report = folder/"archive_readback.json"
    if not report.exists():
        save(report, proof)
    require(read(report) == json.loads(reg._encode(proof)), "Replay evidence changed")
    post = proof["fea_post_audit"]
    print("WLB_REREAD", args.case_id, sorted(proof["archive"]), post["max_abs_residual"],
          post["max_ems_error_mpa"], post["clearance"]["minimum"], proof["summary"]["violations"])


if __name__ == "__main__":
    main()
