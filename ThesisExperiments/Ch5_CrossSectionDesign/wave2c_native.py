"""One local Wave 2C native operation per new, empty SOLIDWORKS 2018 process."""
import argparse
import json
from pathlib import Path
import re

import wave2_native as native
from design_contract import design_bytes, design_hash, normalize_design
from design_space_contract import native_trial
from solver_execution_lock import solver_execution_lock

STUDY = "wave2_2c_20261218"
ROOT = native.MODELS / STUDY
DOCS = Path(__file__).resolve().parents[2] / "docs"
SPECS = {"N45": (4, 5, 0, [70, 70, 5]), "Aminus": (4, 5, -150, [70, 70, 5]),
         "AminusS0": (4, 5, -150, [70, 70, 5]),
         "Q460H85": (4, 5, 0, [80, 85, 5]), "Q460CH85": (4, 5, 0, [80, 85, 5]),
         "AlH85": (4, 5, 0, [80, 85, 5]),
         "H85": (4, 5, 0, [80, 85, 5]), "H100": (4, 5, 0, [80, 100, 6]),
         "N47S0": (4, 7, 0, [70, 70, 5]),
         "N47H100": (4, 7, 0, [80, 100, 6]), "N47H85": (4, 7, 0, [80, 85, 6])}


def design_for(case):
    if case in ("G13_4200", "G04_4200"):
        # Reproduce the 15 kN original requests, including their actual bay counts.
        r = json.loads((DOCS/"wave2_2b_sw_blindzone.json").read_bytes())["replay_212"]
        row, = [item for item in r["blindzone_rows"] if item["name"] == case]
        trial = row["attempts"][row["first"]]
        c = trial["candidate"]
        from bridge_design import solve
        req = dict(bridge=r["closure"]["focus"][case]["bridge"],
                   options={k: c[k] for k in ("n1", "n2", "spec", "arm_delta_mm", "custom_outer_flat_mm") if k in c})
        d = solve(req)["selected"]["design"]
        if design_hash(d) != trial["design_sha256"]:
            raise ValueError("Changed 2B witness")
        return d
    n1, n2, arm, chord = SPECS[case]
    d = native.design_for("N47" if n2 == 7 else "A150")
    if n2 == 5:
        # Keep the exact same bridge for the 5 and 6 mm negative-arm web trials.
        bridge_case = "Aminus" if case == "AminusS0" else case
        d["bridge"].update(name="2C_"+bridge_case, girder_height_mm=3400., deck_total_width_mm=15300. if arm else 15600.)
    if case in ("Q460H85","Q460CH85","AlH85"):
        truss={"Q460H85":"Q460D","Q460CH85":"Q460C","AlH85":"6061-T6"}[case]
        guard=truss if case=="AlH85" else "Q355B"
        d.update(material=truss, material_profile=dict(truss=truss,guard=guard,portal="Q355B",
                                                       plate="Q355B",plate_mm=[4.,4.,4.],p16_mm=5.))
    from portal_interface import offset_for
    return normalize_design(dict(d, n1=n1, n2=n2, chord_mm=chord, arm_delta_mm=arm,
                                 portal7_offset_mm=offset_for(chord[1]),
                                 web_mm=6. if case == "Aminus" else 5.))


def saved_trial(folder, design, *, batch=ROOT):
    """Revalidate a saved Level 1 copy before binding it to a separate analysis."""
    from design_contract import check_cad_evidence, native_datum_review
    from native_station_audit import check_stations
    from wave2c_evidence import check_database, replay_diff
    from interference_diff import DEFAULT_BASELINE
    from wave2_cases import read, require
    from native_mass import measurement_directory, replay
    from mass_accounts import validate_cad

    folder = Path(folder)
    d = normalize_design(design)
    ev = folder/"placement_evidence"
    inputs = [folder/"design.json", folder/"component_schedule.json", folder/native.TOP,
              folder/"interference_diff.json", ev/"adaptive_body_extremes.tsv", ev/"projection.json",
              ev/"cad_audit.json", ev/"adaptive_metrology.json", ev/"level1.json"]
    require(folder == native.folder_for(folder.name, batch)
            and all(p.resolve() == p and p.is_file() for p in inputs)
            and (folder/"design.json").read_bytes() == design_bytes(d), "Unexpected native copy or design")
    audit = read(ev/"cad_audit.json")
    met = read(ev/"adaptive_metrology.json")
    level = read(ev/"level1.json")
    plan = read(folder/"component_schedule.json")
    identity = check_cad_evidence(d, audit)
    require(audit["out_folder"] == folder.name and Path(audit["design_file"]) == folder/"design.json"
            and audit["design_sha256"] == plan["design_sha256"] == met["design_sha256"] == design_hash(d)
            and met == audit["brep_metrology"] and met["read_only"] and met["force_rebuild_all"]
            and level["revision"] == "26.0.0" and level["solidworks_pid"] not in native.PROTECTED
            and level["identity"] == identity and identity["evidence_complete"] and identity["identity_match"]
            and not level["datum"]["issues"] and not native_datum_review(d, audit)["issues"]
            and not met["feature_recheck"]["red_errors"] and not met["feature_recheck"]["yellow_warnings"]
            and not level["stations"]["issues"]
            and level["stations"] == check_stations(ev/"adaptive_body_extremes.tsv", plan)
            and met["static_projection"]["assembly_sha256"] == native.digest(folder/native.TOP)
            and met["static_projection"]["proof_sha256"] == native.digest(ev/"projection.json"),
            "Saved Level 1 evidence failed")
    diff = replay_diff(folder/"interference_diff.json", DEFAULT_BASELINE, ev/"cad_audit.json")
    require(diff["variant_count"] == identity["interference_count"], "Unexpected interference count")
    audit["interference_diff_sha256"] = native.digest(folder/"interference_diff.json")
    if d.get("portal7_offset_mm"):
        from portal_interface import verify_motion
        path = ev/"portal7"
        verified = read(path/"verified.json")
        require(verified == met["portal7"] and
                verified["saved"] == verify_motion(read(path/"before.json"), read(path/"saved.json"), verified["plan"]),
                "Stale portal interface readback")
    if d.get("material_profile") or any(ev.glob("mass_*/cad_mass.json")):
        location = measurement_directory(ev)
        ledger = replay(folder, d, location)
        require(ledger == read(location/"cad_mass.json"), "Stale CAD mass evidence")
        validate_cad(ledger, d, ev/"adaptive_body_extremes.tsv")
        if d.get("material_profile"):
            require(ledger["material_readback_verified"]
                    and audit["material_readback_sha256"] == native.digest(location/"cad_mass.json"),
                    "Missing native material and plate readback")
            check_database(folder, ledger)
        audit["cad_total_kg"] = ledger["cad_total_kg"]
        audit["cad_mass_basis"] = ledger["basis"]
    return audit


def run(d, tag, *, edit=None, save_floating=False, float_gauge=None, batch=ROOT):
    if batch not in [native.MODELS/name for name in native.MEASURED_BATCHES] or batch.resolve() != batch:
        raise ValueError("Redirected CAD batch")
    batch.mkdir(exist_ok=True)
    root = native.folder_for(tag, batch)
    if d.get("topology_tag", "single_fixed") != "single_fixed":
        raise ValueError("Concept has no native CAD")
    native_trial(d["n1"], d["n2"], d.get("arm_delta_mm", 0.), d.get("fixed_span", {}).get("inner_delta_mm", 0.),
                 save_floating=save_floating)
    if (edit and save_floating) or (float_gauge is not None and (not edit or not d.get("fixed_span"))):
        raise ValueError("Unexpected edit options")
    with solver_execution_lock(batch):
        if edit:
            if (not re.fullmatch(r"[A-Za-z0-9_-]{1,30}", edit)
                    or (root/"design.json").read_bytes() != design_bytes(d)):
                raise ValueError("Invalid edit or wrong native design")
            target = root/"placement_evidence"/("edit_"+edit)
            if target.resolve() != target:
                raise ValueError("External edit target")
            target.mkdir()
        elif root.exists() or (batch/(tag+"_audit.json")).exists():
            raise FileExistsError(root)
        g = native.adapter(batch)
        with native.owned(root, g) as sw:
            if edit:
                from native_edit_audit import interactive
                interactive(sw, g, root, d, target, native.save, float_gauge)
                mass_folder=root/"placement_evidence"/"mass_one"
                if not mass_folder.exists() and not list(mass_folder.parent.glob("mass_*/cad_mass.json")):
                    from native_mass import collect
                    mass_folder.mkdir()
                    collect(sw,g,root,d,mass_folder)
                # Opening another assembly after the interference manager
                # can disconnect SW 2018. Always run the control last.
                if d.get("portal7_offset_mm") and not (root/"placement_evidence/portal7/offset_diff.json").exists():
                    from portal_interface import reversible_control
                    reversible_control(sw,g,root,target)
            else:
                # Retain the full raw scan even if the subsequent placement
                # or identity check refuses to issue a top assembly audit.
                from native_variant import _cad_function
                scan = g.run_interference
                raw = root/"placement_evidence"/"interference_scan.json"
                def capture(doc, label):
                    result = scan(doc,label)
                    if label == tag+"/top":
                        native.save(raw,result)
                    return result
                try:
                    with _cad_function(g,"run_interference",capture):
                        native.build(sw, g, root, d, save_floating=save_floating)
                finally:
                    from interference_diff import compare_files, DEFAULT_BASELINE
                    audit = root/"placement_evidence"/"cad_audit.json"
                    if not audit.exists():
                        audit = batch/(tag+"_audit.json")
                    if not audit.exists():
                        audit = raw
                    if audit.is_file():
                        compare_files(DEFAULT_BASELINE, audit, root/"interference_diff.json")
                        previous=root/"placement_evidence"/"portal7"/"before_interference.json"
                        if previous.is_file():
                            compare_files(previous,audit,previous.parent/"offset_diff.json")
    return root


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=[*SPECS, "G13_4200"])
    parser.add_argument("tag")
    parser.add_argument("--edit")
    parser.add_argument("--float-gauge", type=float)
    parser.add_argument("--save-floating", action="store_true")
    args = parser.parse_args()
    run(design_for(args.case), args.tag, edit=args.edit, save_floating=args.save_floating,
        float_gauge=args.float_gauge)
