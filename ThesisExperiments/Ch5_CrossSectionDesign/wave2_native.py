"""SOLIDWORKS 2018 research batch. Independent PID, fresh OEM copies and saved evidence only."""
import argparse
from contextlib import contextmanager
import gc
import hashlib
import json
from pathlib import Path
import re
import sys

from adaptive_layout import component_schedule
from design_contract import check_cad_evidence, design_bytes, design_hash, normalize_design, native_datum_review
from native_station_audit import check_stations

MODELS = Path(r"E:\SolidWorks_CAD_Workspace\models")
ROOT = MODELS / "wave2_2b_20261218"
MEASURED_BATCHES = ("wave2_2c_20261218", "wave2_2e_20261219")
OEM = MODELS / "oem_span_v1"
TOP = Path("总装配/总装配体.SLDASM")
TRUSS1 = Path("桁架1/桁架1-2分之1.SLDASM")
TRUSS2 = Path("桁架2/桁架2(3-3).SLDASM")
PROTECTED = {17684, 21980, 27432, 38352, 44652}
CASES = {
    # n1, n2, gauge, axial residual, bottom / web at top / deck / depth (mm).
    "N65": (6, 5, 6300, 0, 9500, 13100, 17700, 3400),
    "N47": (4, 7, 4200, 0, 7400, 15000, 20100, 4650),
    "G4350": (4, 5, 4350, 0, 7400, 11000, 15750, 3400),
    "G4450": (4, 5, 4450, 0, 7400, 11000, 15850, 3400),
    "G4200p5": (4, 5, 4200.5, 0, 7400, 11000, 15600, 3400),
    "A150": (4, 5, 4200, 150, 7400, 11000, 15850, 3500),
}


def design_for(case):
    n1, n2, gauge, arm, bottom, web, deck, depth = CASES[case]
    bridge = dict(name="2B_" + case, rail_mode="fixed", rail_gauge_mm=gauge,
                  rated_load_kn=20., wind_q_pa=125., bottom_width_mm=bottom, web_top_width_mm=web,
                  deck_total_width_mm=deck, girder_height_mm=depth, wing_root_thick_mm=450.,
                  wing_tip_thick_mm=250., walkway_to_soffit_mm=2000., is_streamlined_box=False,
                  nose_tip_height_mm=None, inspection_targets=["soffit", "web", "wing_soffit"],
                  min_clearance_mm=150., max_reach_mm=3300.)
    return normalize_design(dict(schema=2, n1=n1, n2=n2, arm_delta_mm=arm, bridge=bridge,
                                 material="Q355B", chord_mm=[70., 70., 5.], web_mm=5., col70_mm=5.))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, data):
    with path.open("x", encoding="utf8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)


def folder_for(tag, batch=ROOT):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", tag) or Path(tag).is_reserved():
        raise ValueError(tag)
    root = batch / tag
    from design_contract import isolated_model
    if not isolated_model(root) or batch.resolve() != batch or not batch.is_dir():
        raise ValueError("Unverified batch path")
    return root


def adapter(batch=ROOT):
    if batch not in (ROOT, *(MODELS/name for name in MEASURED_BATCHES)) or batch.resolve() != batch or not batch.is_dir():
        raise ValueError("Not a local Wave 2 CAD batch")
    sys.path.insert(0, str(MODELS))
    import generate_car as g
    if Path(g.__file__).resolve() != MODELS/"generate_car.py" or Path(g.SRC_BASELINE).resolve() != OEM:
        raise RuntimeError("Wrong CAD source")
    for name in ("diagonal_placement_reference", "assembly_placement_reference", "end_platform_placement_reference"):
        src = MODELS/(name+".json")
        dst = batch/src.name
        if not dst.exists():
            with dst.open("xb") as stream:
                stream.write(src.read_bytes())
        if dst.resolve() != dst or digest(src) != digest(dst):
            raise ValueError("Stale reference matrices")
    g.MODELS_ROOT = g.EXPORTS_DIR = str(batch)
    return g


@contextmanager
def owned(root, g):
    import pythoncom
    import win32process
    from owned_solidworks import new_application
    pythoncom.CoInitialize()
    app = None
    prior = set(win32process.EnumProcesses()) | PROTECTED
    try:
        sw = new_application(prior)
        pid = g._get(sw, "GetProcessID")
        if pid in prior or g._get(sw, "GetDocumentCount"):
            raise RuntimeError("Unowned or occupied process")
        app = sw
        sw.Visible = False
        sw.UserControl = False
        sw.CommandInProgress = True
        revision = g._get(sw, "RevisionNumber")
        print("PRIVATE", pid, revision, flush=True)
        if str(revision).split(".")[0] != "26":
            raise RuntimeError("SOLIDWORKS 2018 required")
        yield sw
    finally:
        original_error = sys.exc_info()[1]
        if app is not None:
            try:
                bound = g._get(app, "GetProcessID")
            except Exception:
                # Preserve the original COM error if the private server has crashed.
                print("PRIVATE_PROCESS_DISCONNECTED", pid, flush=True)
                app = None
                if original_error is None:
                    raise
        if app is not None:
            if bound != pid or pid in prior or g._get(app, "UserControl"):
                raise RuntimeError("Lost private process ownership")
            docs = g._get(app, "GetDocuments") or ()
            paths = [g._get(doc, "GetPathName") for doc in docs]
            if not all(path and Path(path).resolve().is_relative_to(root) for path in paths):
                raise RuntimeError("External documents detected")
            del docs
            sw.CloseAllDocuments(True)
            sw.CommandInProgress = False
            sw.Visible = False
            if g._get(sw, "GetDocumentCount") or g._get(sw, "Visible"):
                raise RuntimeError("Unexpected document or visible session")
            sw.ExitApp()
            app = sw = None
            gc.collect()
            print("EXIT_REQUESTED", pid, flush=True)
        pythoncom.CoUninitialize()


def build(sw, g, root, d, *, save_floating=False):
    from stair_variant import layout
    from layout_metrology import readback
    n1, n2 = d["n1"], d["n2"]
    arm = d.get("arm_delta_mm", 0.)
    delta = d.get("fixed_span", {}).get("inner_delta_mm", 0.)
    plan = component_schedule(d)
    stairs = layout(n2-5, arm)
    if plan["stair_intervals"] != stairs["intervals"] or any(
            abs(plan["stair_"+k+"_mm"] - stairs[k]) > 1e-6 for k in ("pitch", "run", "rise")):
        raise ValueError("CAD/APDL tread mismatch")
    if root.parent != Path(g.MODELS_ROOT) or root.exists() or (root.parent/(root.name+"_audit.json")).exists():
        raise FileExistsError(root)
    from native_variant import generate
    audit = generate(sw, g, n1, n2, root.name, chord_bht=tuple(d["chord_mm"]),
                     web_t=d["web_mm"], col70_t=d["col70_mm"], inner_delta_mm=delta, arm_delta_mm=arm,
                     save_floating=save_floating, p16_mm=d.get("material_profile", {}).get("p16_mm"),
                     study_design=d if root.parent.name in MEASURED_BATCHES else None)
    (root/"design.json").write_bytes(design_bytes(d))
    save(root/"component_schedule.json", plan)
    if audit["outside_sandbox"]:
        raise RuntimeError("External CAD references")
    sw.CloseAllDocuments(True)
    if g._get(sw, "GetDocumentCount"):
        raise RuntimeError("Close before readback failed")
    evidence = root/"placement_evidence"
    mass = None
    measure = None
    if root.parent.name in MEASURED_BATCHES:
        from native_mass import collect_open
        from native_edit_audit import cad_files
        before=cad_files(root)
        location=evidence/"mass_one"
        location.mkdir()
        def measure(doc):
            nonlocal mass
            mass=collect_open(sw,g,doc,root,d,location)
    data = readback(sw, root, plan, bridge=d["bridge"], outline=d.get("outline"), force_rebuild=True,measure=measure)
    audit.update(brep_metrology=data, arm_delta_mm=arm, design_sha256=design_hash(d),
                 design_file=str(root/"design.json"), section_clearance_required=True, saved_stair_required=True)
    if measure is not None:
        if cad_files(root)!=before:
            raise RuntimeError("Material inspection altered saved CAD files")
        if len(mass["instances"])!=data["parts_with_solids"]:
            raise RuntimeError("Incomplete mass coverage after native reopening")
        if d.get("material_profile") and mass["material_readback_verified"]:
            audit.update(verified_material_profile=d["material_profile"],
                         material_readback_sha256=digest(location/"cad_mass.json"))
    check = check_cad_evidence(d, audit)
    save(evidence/"cad_audit.json", audit)
    save(evidence/"identity.json", check)
    print("SAVED_AUDIT", check, "GAUGE", data["portal_gauge_mm"], flush=True)
    datum = native_datum_review(d, audit)
    stations = check_stations(evidence/"adaptive_body_extremes.tsv", plan)
    save(evidence/"level1.json", dict(solidworks_pid=g._get(sw,"GetProcessID"), revision=g._get(sw,"RevisionNumber"),
                                     identity=check, datum=datum, stations=stations))
    if not check["evidence_complete"] or datum["issues"] or stations["issues"] or data["feature_recheck"]["yellow_warnings"]:
        raise RuntimeError((check, datum["issues"], stations["issues"], data["feature_recheck"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("tag")
    parser.add_argument("--edit", metavar="CHECK_ID", help="Reopen the saved Level 1 copy for a reversible edit")
    parser.add_argument("--float-gauge", type=float, metavar="MM", help="Also release positions, change gauge and restore")
    parser.add_argument("--save-floating",action="store_true",help="Leave both continuous assemblies floating in a new copy")
    args = parser.parse_args()
    root = folder_for(args.tag)
    d = design_for(args.case)
    if args.save_floating and (args.edit or not d.get("fixed_span")):
        raise ValueError("Save floating is only for a new continuous variant")
    if args.float_gauge is not None and (not args.edit or not d.get("fixed_span")):
        raise ValueError("Free positioning requires an existing continuous variant")
    if args.edit:
        from native_edit_audit import interactive
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,30}", args.edit) or not root.is_dir():
            raise ValueError("Expected a saved independent trial")
        if (root/"design.json").read_bytes() != design_bytes(d):
            raise ValueError("Wrong CAD design")
        directory = root/"placement_evidence"/("edit_"+args.edit)
        if directory.resolve() != directory:
            raise ValueError("Redirected evidence directory")
        directory.mkdir()
        g = adapter()
        with owned(root,g) as sw:
            interactive(sw,g,root,d,directory,save,args.float_gauge)
        return
    if root.exists():
        raise FileExistsError(root)
    g = adapter()
    with owned(root, g) as sw:
        build(sw, g, root, d,save_floating=args.save_floating)


if __name__ == "__main__":
    main()
