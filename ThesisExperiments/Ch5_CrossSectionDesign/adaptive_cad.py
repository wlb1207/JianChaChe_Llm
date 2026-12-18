"""Build one validated variant in a fresh, owned native session. No state inherited from open CAD."""
from pathlib import Path
import json, sys, re
from adaptive_layout import cad_blockers, component_schedule
from design_contract import normalize_design


def main():
    import pythoncom, win32com.client, win32process
    sys.path.insert(0, r"E:\SolidWorks_CAD_Workspace\models")
    import generate_car as g
    from stair_variant import layout
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("spec")
    cli.add_argument("tag")
    cli.add_argument("--native-trial", action="store_true", help="Run the 2C isolated placement protocol including 6x5/4x7")
    cli.add_argument("--save-floating", action="store_true", help="Keep continuous gauge components unfixed")
    args = cli.parse_args()
    spec, tag = args.spec, args.tag
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",tag):
        raise ValueError("Invalid variant ID")
    design = normalize_design(json.loads(Path(spec).read_bytes()))
    from design_space_contract import study_native
    if args.native_trial or args.save_floating or study_native(design):
        # Trials can establish a new point. Ordinary entries retain the exact design gate.
        if not (args.native_trial or args.save_floating) and (reasons:=cad_blockers(design)):
            raise ValueError(reasons)
        from wave2c_native import run
        run(design, tag, save_floating=args.save_floating)
        return
    blockers = cad_blockers(design)
    if blockers:
        raise ValueError(blockers)
    folder = Path(g.MODELS_ROOT)/tag
    if folder.exists() or (Path(g.EXPORTS_DIR)/(tag+"_audit.json")).exists():
        raise FileExistsError("Existing variant or audit")
    n1,n2 = design["n1"],design["n2"]
    arm = design.get("arm_delta_mm",0.)
    stairs = layout(n2-5,arm)
    plan = component_schedule(design)
    if stairs["intervals"]!=plan["stair_intervals"] or any(
        abs(stairs[k]-plan["stair_"+k+"_mm"])>1e-6 for k in ("pitch","rise","run")):
        raise ValueError("Stair mapping disagreement before CAD")
    pythoncom.CoInitialize()
    own = None
    try:
        # Only start an independent PID, never attach to or shut down a user session.
        old = set(win32process.EnumProcesses())
        from owned_solidworks import new_application
        sw = new_application(old)
        pid = g._get(sw,"GetProcessID")
        if pid in old or g._get(sw,"GetDocumentCount")!=0:
            raise RuntimeError("No independent, empty CAD instance. User session not touched.")
        own = sw
        sw.Visible = False
        sw.UserControl = False
        sw.CommandInProgress = True
        print("PRIVATE_SOLIDWORKS",pid,g._get(sw,"RevisionNumber"),flush=True)
        from native_variant import generate
        audit = generate(sw,g,n1,n2,tag,chord_bht=tuple(design["chord_mm"]),
                                      web_t=design["web_mm"],col70_t=design["col70_mm"],
                                      p16_mm=design.get("material_profile",{}).get("p16_mm"),
                                      inner_delta_mm=design.get("fixed_span",{}).get("inner_delta_mm",0.0),arm_delta_mm=arm)
        (folder/"component_schedule.json").write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding="utf8")
        if audit.get("outside_sandbox")!=0: raise RuntimeError("Component paths outside variant")
        from layout_metrology import readback
        data = readback(sw, folder, plan, bridge=design["bridge"],outline=design.get("outline"),force_rebuild=True)
        from native_station_audit import check_stations
        stations = check_stations(folder/"placement_evidence"/"adaptive_body_extremes.tsv", plan)
        if stations["issues"]:
            raise RuntimeError(("Missing or displaced bay diagonals", stations["issues"]))
        audit["diagonal_stations"] = stations
        path = Path(g.EXPORTS_DIR)/(tag+"_audit.json")
        audit["brep_metrology"] = data
        audit["arm_delta_mm"] = arm
        audit["section_clearance_required"] = True
        audit["saved_stair_required"] = True
        path.write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
        from interference_diff import compare_files, DEFAULT_BASELINE
        compare_files(DEFAULT_BASELINE,path,folder/"interference_diff.json")
        print("NATIVE_EXTREMA", data["overall_width_mm"], data["overall_height_mm"], data["portal_gauge_mm"],flush=True)
    finally:
        if own is not None:
            try:
                if (not g._get(own,"UserControl") and g._get(own,"GetProcessID")==pid and pid not in old):
                    docs = g._get(own,"GetDocuments") or ()
                    # Opening a component for a mate makes the batch document visible.
                    # Only release documents from our own newly created, isolated assembly.
                    if all((p:=g._get(d,"GetPathName")) and Path(p).resolve().is_relative_to(folder) for d in docs):
                        own.CloseAllDocuments(True)
                        own.CommandInProgress=False
                        if not g._get(own,"GetDocumentCount") and not g._get(own,"UserControl"):
                            own.Visible=False
                            if not g._get(own,"Visible"): own.ExitApp()
                    else: own.CommandInProgress=False
                else: own.CommandInProgress=False
            except Exception as exc:
                print("Private instance cleanup:",type(exc).__name__,flush=True)
        pythoncom.CoUninitialize()


if __name__=="__main__":
    main()
