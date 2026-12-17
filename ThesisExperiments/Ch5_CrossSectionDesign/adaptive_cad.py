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
    spec, tag = sys.argv[1:]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",tag):
        raise ValueError("Invalid variant ID")
    design = normalize_design(json.loads(Path(spec).read_bytes()))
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
        audit = g.generate_single_car(sw,n1,n2,tag,check_intf=True,chord_bht=tuple(design["chord_mm"]),
                                      web_t=design["web_mm"],col70_t=design["col70_mm"],
                                      p16_mm=design.get("material_profile",{}).get("p16_mm"),
                                      inner_delta_mm=design.get("fixed_span",{}).get("inner_delta_mm",0.0),arm_delta_mm=arm)
        (folder/"component_schedule.json").write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding="utf8")
        if audit.get("outside_sandbox")!=0: raise RuntimeError("Component paths outside variant")
        from layout_metrology import readback
        data = readback(sw, folder, plan, bridge=design["bridge"],outline=design.get("outline"))
        path = Path(g.EXPORTS_DIR)/(tag+"_audit.json")
        audit["brep_metrology"] = data
        audit["arm_delta_mm"] = arm
        audit["section_clearance_required"] = True
        audit["saved_stair_required"] = True
        path.write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")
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
