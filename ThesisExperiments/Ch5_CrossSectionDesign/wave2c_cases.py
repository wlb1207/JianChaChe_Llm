"""Explicit serial 2C cases and independent verification through the original E: links."""
import argparse
import json
import re

import dynamic_case_registry as reg
from design_contract import design_hash
from fea_post_audit import audit_rst
from wave2_cases import archived_files, native_witness, OPTIONS, read, require
from wave2_native import digest, save
from wave2c_native import design_for, ROOT, STUDY


def evidence_for(case, tag, edit):
    if case == "G04_4200":
        require(tag is None and edit is None, "The flat has no native bearing witness")
        d = design_for(case)
        return d, None, dict(concept_only=True, cad_verified=False, engineering_release=False,
                             design_sha256=design_hash(d))
    d, evidence, record = native_witness(case, tag, edit, batch=ROOT, design_factory=design_for)
    difference = evidence.parent/"interference_diff.json"
    require(read(difference)["sources"]["variant"]["sha256"] == record["audit_sha256"], "Diff is stale")
    record.update(diff_sha256=digest(difference), material_profile=d.get("material_profile"),
                  portal7_offset_mm=d.get("portal7_offset_mm",0.))
    from native_mass import measurement_directory
    cad=measurement_directory(evidence)/"cad_mass.json"
    from mass_accounts import validate_cad
    validate_cad(read(cad),d,evidence/reg.TSV)
    require(read(cad)["measurement"]["assembly_sha256"]==record["assembly_sha256"],"Wrong mass assembly")
    record["mass_sha256"]=digest(cad)
    if d.get("portal7_offset_mm"):
        for field,name in (("portal7","verified.json"),("offset_diff","offset_diff.json")):
            record[field+"_sha256"]=digest(evidence/"portal7"/name)
    if d.get("material_profile"):
        require(read(evidence/"cad_audit.json").get("material_readback_sha256")==record["mass_sha256"]
                and read(cad)["material_readback_verified"], "Unverified material or thickness witness")
        record["material_writes_sha256"]=digest(evidence/"material_writes.json")
    return d, evidence, record


def verify(folder, d, record):
    registration = reg.verify_registration(folder)
    r = read(folder/"apdl_audit.json")
    settings = read(folder/"analysis.json")
    concept = bool(d.get("custom_outer_flat_mm"))
    require(registration["status"] == "ARCHIVED" and registration["solves"] == 1
            and registration["design_sha256"] == record["design_sha256"] == design_hash(d)
            and registration["cad_extremes_sha256"] == record.get("extremes_sha256")
            and len(registration["step_map"]) == 11 and (folder/"case.mac").read_bytes().isascii()
            and "ANSYS RUN COMPLETED" in (folder/"case.out").read_text("ascii", errors="ignore")
            and r["params"]["live_total_n"] == 1000*d["bridge"]["rated_load_kn"]
            and r["params"]["wind_q_pa"] == 125. and settings["wind_cx"] == 1.30
            and settings["p16_mode"] == ("perimeter_control" if concept else "bearing")
            and settings["p16_mesh_mm"] == 40. and r["p16_support_verified"] == (not concept)
            and r["returncode"] == r["ansys_errors"] == r["ansys_warnings"] == 0,
            "Unexpected MAPDL identity, status, settings or load")
    if concept:
        require(all(row["concept_only"] and not row["cad_verified"] and not row["engineering_release"]
                    for row in (r, registration, record)), "Concept flag lost")
    files = archived_files(folder, registration)
    post = audit_rst(folder/"case.rst", r["meta"], r["metrics"], reg._params(d, settings, folder),
                     bridge=dict(d["bridge"], outline=d.get("outline")))
    require(post["ok"] and json.loads(reg._encode(post)) == r["fea_post_audit"], "RST reread mismatch")
    return dict(folder=str(folder), registration_sha256=digest(folder/"registration.json"),
                archive=files, archived_rst_rechecked=True, native=record, registration=registration,
                fea_post_audit=post, summary=read(folder/"summary.json"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case")
    p.add_argument("case_id")
    p.add_argument("--tag")
    p.add_argument("--edit")
    p.add_argument("--run", action="store_true")
    p.add_argument("--direct", action="store_true")
    args = p.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,60}", args.case_id), "Invalid case ID")
    d, evidence, record = evidence_for(args.case, args.tag, args.edit)
    folder = reg.ap.DEFAULT_RUNS/STUDY/args.case_id
    require(folder.resolve() == folder, "Redirected case folder")
    if args.run:
        options = dict(OPTIONS, keypoint_decimals=9, linear_solver="default" if args.direct else "pcg4")
        if evidence:
            options["p16_extremes_tsv"] = str(evidence/reg.TSV)
            if d["n2"] != 5:
                options["p18_contact_sha256"]=record["p18_side_contact"]["stair_saved_sha256"]
            from native_mass import measurement_directory
            options["cad_mass_path"] = str(measurement_directory(evidence)/"cad_mass.json")
        else:
            options.update(research_concept=True, p16_mode="perimeter_control")
        print("INPUT", record["design_sha256"], options, flush=True)
        folder = reg.register_case(d, STUDY, args.case_id, runs_root=reg.ap.DEFAULT_RUNS,
                                   dry_run=False, **options)
    proof = verify(folder, d, record)
    if evidence:
        from mass_accounts import reconcile
        ledger = reconcile(read(folder/"cad_mass.json"),proof["fea_post_audit"]["mass"])
        path = folder/"mass_accounts.json"
        if not path.exists():
            save(path, ledger)
        require(read(path)==ledger and digest(folder/"cad_mass.json")==record["mass_sha256"],
                "Mass replay mismatch")
    report = folder/"archive_readback.json"
    if not report.exists():
        save(report, proof)
    require(read(report) == json.loads(reg._encode(proof)), "Replay evidence changed")
    post = proof["fea_post_audit"]
    print("WLB_REREAD", args.case_id, sorted(proof["archive"]), post["max_abs_residual"],
          post["max_ems_error_mpa"], post["clearance"]["minimum"], proof["summary"]["violations"])


if __name__ == "__main__":
    main()
