"""Level 2 native edit/rebuild test. No saved change to a Level 1 part."""
import hashlib
import json
from pathlib import Path

from design_contract import check_cad_evidence, native_datum_review, design_hash
from native_station_audit import check_stations


def cad_files(root):
    def sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    return {p.relative_to(root).as_posix(): sha(p) for p in sorted(root.rglob("*"))
            if p.suffix.upper() in (".SLDASM", ".SLDPRT") and not p.name.startswith("~$")
            and p.relative_to(root).parts[0] != "placement_evidence"}


def _verify_dependencies(sw, g, root, top):
    """Follow the generator's read-only dependency pass before any write access."""
    for assembly in sorted(root.rglob("*.SLDASM")):
        if assembly.name.startswith("~$"):
            continue
        files = sw.GetDocumentDependencies2(str(assembly), False, True, False) or ()
        for name in files[1::2]:
            if not name or not Path(name).resolve().is_relative_to(root):
                raise RuntimeError(("External dependency", str(assembly), name))
    print("EDIT_CHECK_READONLY", top, flush=True)
    error, warning = g.int_ref(), g.int_ref()
    doc = sw.OpenDoc6(str(root/top), 2, 67, "", error, warning)
    if (doc is None or error.value or Path(g._get(doc,"GetPathName")).resolve() != root/top
            or not g._get(doc, "IsOpenedReadOnly")):
        raise RuntimeError("Cannot inspect the closed saved assembly")
    components = doc.GetComponents(False) or []
    if not components or not all(Path(g._get(c, "GetPathName")).resolve().is_relative_to(root) for c in components):
        raise RuntimeError("External read-only component")
    count = len(components)
    del components
    sw.CloseDoc(str(g._get(doc,"GetTitle")))
    if g._get(sw,"GetDocumentCount"):
        raise RuntimeError("Read-only verification did not close")
    return count


def _bind(sw, g, path):
    error, warning = g.int_ref(), g.int_ref()
    print("EDIT_OPEN", path.name, flush=True)
    assembly = path.suffix.upper() == ".SLDASM"
    doc = sw.OpenDoc6(str(path), 2 if assembly else 1, 65 if assembly else 1, "", error, warning)
    if (not doc or error.value or Path(g._get(doc, "GetPathName")).resolve() != path
            or g._get(doc, "IsOpenedReadOnly")):
        raise RuntimeError(("Cannot bind writable local document", str(path), error.value, warning.value))
    doc.Visible = True
    if path.suffix.upper() == ".SLDASM":
        g.fully_resolve(doc)
        for c in doc.GetComponents(False) or ():
            p = g._get(c, "GetPathName")
            if not p or not Path(p).resolve().is_relative_to(path.parent.parent):
                raise RuntimeError("External assembly reference")
    return doc


def _activate(sw, g, doc):
    target = Path(g._get(doc, "GetPathName"))
    doc.Visible = True
    for name in dict.fromkeys((target.name, str(g._get(doc,"GetTitle")), str(target))):
        error = g.int_ref()
        sw.ActivateDoc2(name, True, error)
        active = g._get(sw,"ActiveDoc")
        current = Path(g._get(active,"GetPathName")) if active is not None else None
        if not error.value and current == target:
            return
        print("ACTIVATION_RETRY", name, error.value, current, flush=True)
    raise RuntimeError(("Unexpected active document", target, current, error.value))


def pose_status(g, doc):
    parts = [p for p in doc.GetComponents(True) or () if g._get(p,"GetSuppression") != 0]
    fixed = [str(g._get(c, "Name2")) for c in parts if g._get(c, "IsFixed")]
    return dict(components=len(parts), fixed_count=len(fixed), fixed=fixed)


def interactive(sw, g, root, design, directory, record, gauge=None):
    """Rebuild a changed thin-wall feature through both native assembly levels."""
    from native_feature_audit import feature_audit
    from wave2_native import TOP, TRUSS1, TRUSS2
    evidence = root/"placement_evidence"
    data = json.loads((evidence/"cad_audit.json").read_bytes())
    schedule = json.loads((root/"component_schedule.json").read_bytes())
    level1 = json.loads((evidence/"level1.json").read_bytes())
    if (not check_cad_evidence(design, data)["evidence_complete"]
            or schedule["design_sha256"] != design_hash(design)
            or native_datum_review(design, data)["issues"]
            or check_stations(evidence/"adaptive_body_extremes.tsv", schedule)["issues"]
            or level1["stations"]["issues"] or not data["brep_metrology"]["force_rebuild_all"]):
        raise RuntimeError("Incomplete saved static evidence")
    return exercise(sw,g,root,design,directory,record,gauge=gauge)


def exercise(sw, g, root, design, directory, record, *, gauge=None, other_arm=None):
    """Shared P34 edit test after the caller has verified the appropriate Level 1 measurements."""
    from native_feature_audit import feature_audit
    from wave2_native import TOP, TRUSS1, TRUSS2
    before = cad_files(root)
    partfile = Path(g.TRUSS1_PARTS[0][0])
    if not partfile.name.startswith("34-方管70"):
        raise ValueError("Unexpected P34")
    driver = "D5@拉伸-薄壁1"
    report = dict(pid=g._get(sw, "GetProcessID"), revision=g._get(sw, "RevisionNumber"),
                  driver=driver, part=partfile.as_posix(), design_sha256=design_hash(design),
                  stages=[], file_sha256=before, passed=False)
    try:
        report["local_dependencies"] = _verify_dependencies(sw, g, root, TOP)
        tube = _bind(sw, g, root/partfile)
        t1 = _bind(sw, g, root/TRUSS1)
        t2 = _bind(sw, g, root/TRUSS2)
        extra = [("other_arm",_bind(sw,g,root/other_arm))] if other_arm else []
        top = _bind(sw, g, root/TOP)
        dim = tube.Parameter(driver)
        report["placements"] = dict(top=pose_status(g, top), truss1=pose_status(g,t1))
        width, height, original = design["chord_mm"]
        if dim is None or g._get(dim, "DrivenState") == 1 or abs(g._get(dim,"SystemValue")*1000-original) > 1.e-6:
            raise RuntimeError("Missing P34 wall driver")

        for stage, wall in (("baseline",original), ("edit",original+.5), ("restore",original)):
            row = dict(stage=stage, wall_target_mm=wall, features={})
            report["stages"].append(row)
            _activate(sw,g,tube)
            if stage != "baseline":
                row["set_status"] = dim.SetSystemValue3(wall/1000, 1, None)
                if row["set_status"] != 0:
                    raise RuntimeError(("P34 edit rejected", row["set_status"]))
            for label, doc in (("tube",tube),("truss1",t1),("truss2",t2),*extra,("top",top)):
                _activate(sw,g,doc)
                ok = doc.ForceRebuild3(False)
                audit = feature_audit(sw,doc,directory,stage+"_"+label)
                row["features"][label] = dict(audit, rebuild_ok=bool(ok))
                if not ok or audit["red_errors"] or audit["yellow_warnings"] or audit["features_checked"] <= 0:
                    raise RuntimeError((stage, label, audit))
            row["wall_actual_mm"] = float(g._get(dim, "SystemValue"))*1000
            solid = g.measure_tube_walls(tube, width, wall)
            # The workstation helper assumes a square. Check BOTH orthogonal
            # flats and all four actual wall thicknesses of a rectangular tube.
            axes = sorted(solid["axes"], key=lambda x: x["outer_mm"])
            solid.update(nominal_outer_mm=[width, height], matches_nominal=(
                len(axes) == 2 and all(abs(a["outer_mm"]-outer) <= .03
                and abs(a["inner_mm"]-(outer-2*wall)) <= .03
                and len(a["walls_mm"]) == 2 and all(abs(v-wall) <= .03 for v in a["walls_mm"])
                for a, outer in zip(axes, sorted([width,height])))))
            row["solid"] = solid
            row["top_volume_mm3"] = float(g._get(g._get(top.Extension,"CreateMassProperty"),"Volume"))*1.e9
            print("EDIT_READBACK", stage, row["wall_actual_mm"], row["top_volume_mm3"], row["solid"], flush=True)
            if abs(row["wall_actual_mm"]-wall) > 1.e-6 or not row["solid"]["matches_nominal"]:
                raise RuntimeError("Driver and B-rep did not agree")
        baseline, edited, restored = [s["top_volume_mm3"] for s in report["stages"]]
        if edited-baseline < 1 or abs(restored-baseline) > 1:
            raise RuntimeError(("Assembly volume propagation failed",baseline,edited,restored))
        if gauge is not None:
            from native_gauge_audit import exercise
            report["floating_edit"] = exercise(sw,g,root,design,directory,top,t1,gauge)
        sw.CloseAllDocuments(True)
        if g._get(sw,"GetDocumentCount") or cad_files(root) != before:
            raise RuntimeError("Unexpected saved edit or open documents")
        report.update(passed=True, saved_cad_hashes_unchanged=True)
    except Exception as exc:
        report["failure"] = str(exc)
        raise
    finally:
        record(directory/"level2.json", report)
    return report
