"""Explicit, private SW 2018 probes. No document is opened from a previous batch."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import json
import math
from pathlib import Path

import wave2_native as native
from native_edit_audit import _activate, _bind, _verify_dependencies, cad_files
from solver_execution_lock import solver_execution_lock
from wave2_cases import read, require

ROOT = native.MODELS / "wave2_2e_20261219"
BASE = ROOT / "Base45"
TOP = native.TOP
T1, T2 = native.TRUSS1, native.TRUSS2
EV = "placement_evidence"


def _closed(sw, g):
    sw.CloseAllDocuments(True)
    require(not g._get(sw, "GetDocumentCount"), "Private documents still open")


@contextmanager
def session(tag, *, clone=False):
    root = native.folder_for(tag, ROOT)
    with solver_execution_lock(ROOT):
        g = native.adapter(ROOT)
        if clone:
            if root.exists():
                raise FileExistsError(root)
            before = cad_files(BASE)
            require(before == read(BASE/EV/"edit_L2A/level2.json")["file_sha256"],
                    "Baseline CAD has changed")
        else:
            require(root.is_dir() and (root/EV).resolve() == root/EV, "Missing isolated root")
        with native.owned(root, g) as sw:
            if clone:
                g.copy_and_rebind(sw, str(root), str(BASE))
                (root/EV).mkdir()
                require(before == cad_files(BASE), "Source changed on copy")
            yield sw, g, root


def _store_doc(g, doc, root):
    name = Path(g._get(doc, "GetPathName"))
    require(name.resolve() == name and name.is_relative_to(root) and not g._get(doc, "IsOpenedReadOnly"),
            "Refuse external or redirected save")
    err, warn = g.int_ref(), g.int_ref()
    require(doc.Save3(1, err, warn) and not err.value, f"Save failed {name} {err.value}")
    return dict(file=name.relative_to(root).as_posix(), warning=warn.value)


def rebuild(sw, g, doc, root, label, *, save=False, strict=True):
    from native_feature_audit import feature_audit
    _activate(sw, g, doc)
    ok = doc.ForceRebuild3(False)
    a = feature_audit(sw, doc, root/EV, label)
    a.update(rebuild_ok=bool(ok), document=Path(g._get(doc, "GetPathName")).relative_to(root).as_posix())
    native.save(root/EV/(label+".json"), a)
    if strict:
        require(ok and a["features_checked"] and not a["red_errors"] and not a["yellow_warnings"],
                str((label, a)))
    if save:
        a.update(saved=_store_doc(g, doc, root))
    return a


def _part(g, sw, top, path):
    doc = sw.GetOpenDocumentByName(str(path))
    if doc is None:
        for c in top.GetComponents(False) or ():
            if Path(g._get(c, "GetPathName")) == path:
                doc = g._get(c, "GetModelDoc2")
                if doc is not None:
                    break
    require(doc is not None and Path(g._get(doc, "GetPathName")).resolve() == path,
            f"Missing or external part {path}")
    return doc


def direct_refs(g, top, root):
    rows = []
    for c in top.GetComponents(True):
        path = Path(g._get(c, "GetPathName")).resolve()
        require(path.is_relative_to(root), "External top-level reference")
        rows.append(dict(instance=g._get(c, "Name2"), file=path.relative_to(root).as_posix(),
                         transform=list(g._get(g._get(c, "Transform2"), "ArrayData")),
                         fixed=bool(g._get(c, "IsFixed")), state=g._get(c, "GetSuppression")))
    return sorted(rows, key=lambda r: r["instance"])


def open_readonly(sw, g, root):
    path = root/TOP
    err, warn = g.int_ref(), g.int_ref()
    top = sw.OpenDoc6(str(path), 2, 67, "", err, warn)
    require(top is not None and not err.value and Path(g._get(top, "GetPathName")).resolve() == path
            and g._get(top, "IsOpenedReadOnly"), "Reopen must be local and read-only")
    top.Visible = True
    g.fully_resolve(top)
    require(all(Path(g._get(c, "GetPathName")).resolve().is_relative_to(root)
                for c in top.GetComponents(False)), "External component on reopen")
    return top


def _dimensions(g, sw, doc, root):
    # The source list supplies feature names only. Every value comes from this reopened assembly.
    evidence = []
    for old in read(BASE/"section_readback.json"):
        path = root/old["rel"]
        source = _part(g, sw, doc, path)
        dims = {}
        for name in old["readback_mm"]:
            dim = source.Parameter(name)
            require(dim is not None, f"Missing {path.name} {name}")
            value = float(g._get(dim, "SystemValue"))*1000
            require(math.isfinite(value), "Non-finite SW driver")
            dims[name] = round(value, 7)
        row = dict(file=path.relative_to(root).as_posix(), dimensions_mm=dims)
        if path.name.startswith("34-方管"):
            row["solid"] = g.measure_tube_walls(source, dims["D1@草图1"], dims["D5@拉伸-薄壁1"])
        evidence.append(row)
    return evidence


def _set_dim(g, part, name, target, scale=1000.):
    dim = part.Parameter(name)
    require(dim is not None and g._get(dim, "DrivenState") != 1, "Missing or driven "+name)
    before = float(g._get(dim, "SystemValue"))*scale
    status = dim.SetSystemValue3(target/scale, 1, None)
    after = float(g._get(dim, "SystemValue"))*scale
    require(status == 0 and abs(after-target) < 1e-6, f"{name} rejected {status} {after}")
    return dict(dimension=name, before=before, after=after, status=status)


def edit_wall(tag, *, partial=False):
    """Simulate editing the nine related SW part features, with no design file write."""
    with session(tag, clone=True) as (sw, g, root):
        _verify_dependencies(sw, g, root, TOP)
        rows = []
        for row in read(BASE/"section_readback.json")[:9]:
            file = Path(row["rel"])
            if partial and not file.name.startswith("34-方管"):
                continue
            part = _bind(sw, g, root/file)
            drivers = [k for k, v in row["readback_mm"].items() if v in (5., 60.)]
            require(len(drivers) in (1, 2), "Missing wall or paired cavity")
            changes = [_set_dim(g, part, key, 6. if len(drivers) == 1 else 58.) for key in drivers]
            check = rebuild(sw, g, part, root, f"part_{len(rows)}", save=True)
            rows.append(dict(file=file.as_posix(), changes=changes, audit=check))
            sw.CloseDoc(g._get(part, "GetTitle"))
        require(len(rows) == (1 if partial else 9), "Incomplete intervention")
        stages = {}
        for label, path in (("truss1", T1), ("truss2", T2), ("top", TOP)):
            doc = _bind(sw, g, root/path)
            stages[label] = rebuild(sw, g, doc, root, "save_"+label, save=True)
        _closed(sw, g)
        require((root/"design.json").read_bytes() == (BASE/"design.json").read_bytes(),
                "The simulated SW edit must not update the source design")
        native.save(root/EV/"intervention.json", dict(pid=g._get(sw, "GetProcessID"),
                    revision=g._get(sw, "RevisionNumber"), closed=True, changes=rows, stages=stages,
                    pre_design_sha256=native.digest(root/"design.json")))


# Output is UTF-16. Display dimensions include assembly mate angles and pattern distances.
DIMENSIONS = r'''Sub main()
Dim app As Object, doc As Object, fs As Object, output As Object
Dim features As Variant, f As Object, i As Long, dd As Object, d As Object
Set app = Application.SldWorks
Set doc = app.ActiveDoc
Set fs = CreateObject("Scripting.FileSystemObject")
Set output = fs.CreateTextFile("DESTINATION",True,True)
output.WriteLine "DOCUMENT" & vbTab & doc.GetPathName
features = doc.FeatureManager.GetFeatures(False)
For i = LBound(features) To UBound(features)
Set f = features(i)
output.WriteLine "F" & vbTab & f.Name & vbTab & f.GetTypeName2
Set dd = f.GetFirstDisplayDimension
Do While Not dd Is Nothing
Set d = dd.GetDimension2(0)
If Not d Is Nothing Then
output.WriteLine "D" & vbTab & d.FullName & vbTab & CStr(d.SystemValue) & vbTab & CStr(d.DrivenState)
End If
Set dd = f.GetNextDisplayDimension(dd)
Loop
Next i
output.WriteLine "COMPLETE" & vbTab & CStr(UBound(features)+1)
output.Close
End Sub
'''


def inventory(tag):
    with session(tag, clone=True) as (sw, g, root):
        from native_feature_audit import run
        top = open_readonly(sw, g, root)
        native.save(root/EV/"references.json", direct_refs(g, top, root))
        print("REFERENCES", [r["file"] for r in direct_refs(g, top, root)])
        native.save(root/EV/"dimensions.json", _dimensions(g, sw, top, root))
        sources = [("top", TOP), ("arm", T2), ("main", T1)]
        for k in (5, 10, 13, 17, 18, 1, 2, 19, 22, 24):
            sources.append(("p"+str(k), next((root/T2.parent).glob(f"{k}-*.SLDPRT")).relative_to(root)))
        for key, path in sources:
            doc = _part(g, sw, top, root/path)
            doc.Visible = True
            out = run(sw, doc, root/EV, "inventory_"+key, DIMENSIONS)
            print("DIMS", key, sum(row.startswith("D\t") for row in out))
        _closed(sw, g)


def _ir(root, dimensions, met, mass, scan, capture):
    from native_station_audit import centres, extrema
    from sw_interactive_readback import digest, make_ir, section_candidates
    coords = centres(extrema(root/EV/"adaptive_body_extremes.tsv"))
    (x0, y0, z0), = [pt for key, pt in coords.items() if key.startswith("桁架1") and "/35-花" in key]
    centers = {name: [3277.5+z-z0, 481.+y-y0, 675.-x+x0] for name,(x,y,z) in coords.items()}
    roles = section_candidates(dimensions)
    require(len(roles) == 9 and len(dimensions) == 37, "Incomplete section schedule")
    sections = [dict(row, role="main_chord", bhtt_mm=roles[row["file"]]) if row["file"] in roles
                else dict(row, role="secondary") for row in dimensions]
    instances = {r["name"]: dict(file=r["file"], configuration=r["configuration"], material=r["material"],
                                  assigned_code=r["assigned_code"], body_count=len(r["bodies"]),
                                  volume_mm3=r["volume_mm3"]) for r in mass["instances"]}
    require(instances.keys() == centers.keys() and scan["count"] == len(scan["all_pairs_vol"]),
            "Incomplete metrology or interference scan")
    key = dict(rail_gauge=met["portal_gauge_mm"], width=met["overall_width_mm"], height=met["overall_height_mm"])
    for x in met["arm_dimensions"]:
        key[x["part"]+"/"+x["dimension"]] = x["measured_mm"]
    for t in met["towers"]:
        for k in ("platform_y_mm", "tower_inner_s_mm", "p16_mm"):
            key[str(t["sign"])+"/"+k] = t[k]
    pairs = sorted([sorted(r["pair"]) for r in scan["all_pairs_vol"]])
    interference = dict(count=scan["count"], volume_mm3=scan["total_vol_mm3"], pair_digest=digest(pairs))
    return make_ir(evidence=capture, nodes=centers, sections=sections, instances=instances, dimensions=key,
                   mass=mass, interference=interference, features=dict(met["feature_recheck"],
                                                                    rebuild_ok=met["force_rebuild_all"]))


def capture(tag):
    """Read native drivers from referenced documents after an independent process restart."""
    from adaptive_layout import component_schedule
    from design_contract import normalize_design, design_bytes
    from interference_diff import compare_files, DEFAULT_BASELINE
    from layout_metrology import readback
    from native_mass import collect_open
    from native_station_audit import check_stations
    from sw_interactive_readback import section_candidates
    with session(tag) as (sw, g, root):
        ev = root/EV
        require(not (ev/"capture.json").exists(), "Do not replace a saved measurement")
        before = cad_files(root)
        top = open_readonly(sw, g, root)
        refs = direct_refs(g, top, root)
        require(top.ForceRebuild3(False), "Cannot rebuild saved assembly")
        dims = _dimensions(g, sw, top, root)
        native.save(ev/"observed_sections.json", dims)
        _closed(sw, g)
        design = read(root/"design.json")
        # Associate material and plate observations with measured dimensions, not the requested edit.
        proposed = set(tuple(x) for x in section_candidates(dims).values())
        if len(proposed) == 1:
            width, height, wall, wall2 = proposed.pop()
            require(wall == wall2, "Unequal walls")
            design = normalize_design(dict(design, chord_mm=[width, height, wall]))
        plan = component_schedule(design)
        if root != BASE:
            native.save(ev/"measurement_basis.json", design)
            intervention = read(ev/"intervention.json")
            require(intervention["closed"] and intervention["pid"] != g._get(sw,"GetProcessID")
                    and intervention["pre_design_sha256"] == native.digest(root/"design.json"),
                    "Reopen in a fresh process with the frozen design")
            loc = ev/"mass_one"
            loc.mkdir()
            readback(sw, root, plan, bridge=design["bridge"], outline=design["outline"], force_rebuild=True,
                     measure=lambda doc: collect_open(sw, g, doc, root, design, loc))
            _closed(sw, g)
        met = read(ev/"adaptive_metrology.json")
        mass = read(ev/"mass_one/cad_mass.json")
        top = open_readonly(sw, g, root)
        gen = rebuild(sw, g, top, root, "closed_copy_top")
        scan = g.run_interference(top, tag+"/reopened")
        native.save(ev/"reopened_scan.json", scan)
        _closed(sw, g)
        require(before == cad_files(root), "Readback modified native files")
        record = dict(assembly_sha256=native.digest(root/TOP), source="oem_native",
                      files=before, revision=g._get(sw,"RevisionNumber"), pid=g._get(sw,"GetProcessID"),
                      read_only=True, refs=refs, top=gen, stations=check_stations(ev/"adaptive_body_extremes.tsv", plan),
                      design_sha256=native.digest(root/"design.json"),
                      scan_sha256=native.digest(ev/"reopened_scan.json"))
        native.save(ev/"capture.json", record)
        compare_files(DEFAULT_BASELINE, ev/"reopened_scan.json", ev/"reopened_diff.json")
        if root != BASE:
            compare_files(BASE/EV/"reopened_scan.json", ev/"reopened_scan.json", ev/"edit_diff.json")
        ir = _ir(root, dims, met, mass, scan, record)
        native.save(ev/"structure_ir.json", ir)
        print("SAVED_READBACK", tag, len(ir["nodes"]), ir["ir_sha256"])
        return ir


def remap(tag):
    """Reconstruct both IRs from the measured files before accepting a wall edit."""
    from design_contract import design_bytes, design_hash
    from mass_accounts import validate_cad
    from native_mass import replay
    from sw_interactive_readback import compare_ir, load_saved_ir
    root = native.folder_for(tag, ROOT)
    require(root != BASE and (BASE/"design.json").read_bytes() == (root/"design.json").read_bytes(),
            "Changed source design")
    design = read(root/"design.json")

    def reopen(folder):
        ev = folder/EV
        ir = load_saved_ir(ev/"structure_ir.json")
        record = read(ev/"capture.json")
        require(record["files"] == cad_files(folder) and record["read_only"] and record["revision"] == "26.0.0"
                and record["assembly_sha256"] == native.digest(folder/TOP)
                and record["design_sha256"] == native.digest(folder/"design.json")
                and record["scan_sha256"] == native.digest(ev/"reopened_scan.json"),
                "Changed saved source, scan or design")
        met = read(ev/"adaptive_metrology.json")
        measured = design if folder == BASE else read(ev/"measurement_basis.json")
        mass = replay(folder, measured, ev/"mass_one")
        rebuilt = _ir(folder, read(ev/"observed_sections.json"), met, mass, read(ev/"reopened_scan.json"), record)
        require(mass == read(ev/"mass_one/cad_mass.json") and ir == rebuilt, "IR replay mismatch")
        return ir

    src, dst = reopen(BASE), reopen(root)
    result = compare_ir(design, src, dst)
    if result["status"] == "MAPPED":
        mapped = result["remapped_design"]
        ev = root/EV
        require(not dst["evidence"]["stations"]["issues"]
                and design_hash(mapped) == read(ev/"adaptive_metrology.json")["design_sha256"]
                and read(ev/"measurement_basis.json") == mapped, "Station or measurement mismatch")
        validate_cad(read(ev/"mass_one/cad_mass.json"), mapped, ev/"adaptive_body_extremes.tsv")
        result["mapped_design_sha256"] = design_hash(mapped)
    return result


def record_mapping(tag):
    from design_contract import design_bytes
    root = native.folder_for(tag, ROOT)
    result = remap(tag)
    native.save(root/EV/"mapping.json", result)
    print(tag, result["status"], len(result["changes"]), len(result["diagnostics"]), result["diagnostics"][:2])
    if result["status"] == "MAPPED":
        with (root/EV/"remapped_design.json").open("xb") as f:
            f.write(design_bytes(result["remapped_design"]))
    return result


RIGHT_ARM = Path("桁架2_R6/桁架2独立右.SLDASM")


def mate_table(g, doc):
    report = []
    for f in g._get(doc, "FeatureManager").GetFeatures(False) or ():
        kind = str(g._get(f,"GetTypeName2"))
        if not kind.startswith("Mate") or kind == "MateGroup":
            continue
        row = dict(name=g._get(f,"Name"), kind=kind, entities=[])
        report.append(row)
        try:
            m = g._get(f,"GetSpecificFeature2")
            row["suppressed"] = list(f.IsSuppressed2(2,None))
            if m is None:
                continue
            for i in range(g._get(m,"GetMateEntityCount")):
                ent = m.MateEntity(i)
                ref = g._get(ent,"ReferenceComponent")
                row["entities"].append(dict(component=g._get(ref,"Name2") if ref else "",
                                            params=list(g._get(ent,"EntityParams"))))
        except Exception as exc:
            row["read_error"] = str(exc)
    return report


def _copy_arm(sw, root, source):
    """Change names as well as directories. SW keys open documents by leaf name."""
    import shutil
    target = root/RIGHT_ARM
    require(not target.parent.exists() and target.parent.resolve()==target.parent,
            "New subassembly directory required")
    target.parent.mkdir()
    before = cad_files(source)
    require(read(source/EV/"edit_L2A/level2.json")["passed"] and
            read(source/EV/"edit_L2A/level2.json")["file_sha256"] == before, "Unverified donor")
    shutil.copyfile(source/T2, target)
    dependencies = sw.GetDocumentDependencies2(str(target),False,False,False)
    files = set(Path(q) for q in dependencies[1::2])
    require(files and all(f.suffix.upper()==".SLDPRT" for f in files), "Unexpected donor assembly tree")
    report = []
    for f in sorted(files):
        p = source/T2.parent/f.name
        require(p.resolve()==p and p.is_file(), "Missing donor part "+str(f))
        dst = target.parent/(p.stem+"_R6"+p.suffix)
        shutil.copyfile(p,dst)
        ok = sw.ReplaceReferencedDocument(str(target),str(f),str(dst))
        row = dict(replaced=bool(ok),old=str(f),new=str(dst),source_sha256=native.digest(p))
        report.append(row)
        require(ok or str(dst) in sw.GetDocumentDependencies2(str(target),False,True,False)[1::2], str(row))
    after = sw.GetDocumentDependencies2(str(target),False,True,False)[1::2]
    require({Path(q).resolve() for q in after}=={Path(row["new"]) for row in report}
            and cad_files(source)==before, "Donor reference isolation failed")
    native.save(root/EV/"donor_rebind.json", report)
    return target


def _scan(sw, g, root, top, label):
    from interference_diff import compare_files, DEFAULT_BASELINE
    src = root/EV/(label+"_interference.json")
    scan = g.run_interference(top, root.name+"/"+label)
    native.save(src,scan)
    compare_files(DEFAULT_BASELINE,src,root/EV/(label+"_diff.json"))
    return dict(count=scan["count"],volume_mm3=scan["total_vol_mm3"],scan_sha256=native.digest(src))


def asym_probe(tag):
    with session(tag, clone=True) as (sw,g,root):
        data = dict(pid=g._get(sw,"GetProcessID"),revision=g._get(sw,"RevisionNumber"),
                    level1=False,engineering_release=False)
        try:
            dest = _copy_arm(sw,root,ROOT/"Donor46")
            _verify_dependencies(sw,g,root,TOP)
            top = _bind(sw,g,root/TOP)
            data["before"] = direct_refs(g,top,root)
            data["mates_before"] = mate_table(g,top)
            instances = [c for c in top.GetComponents(True) if Path(g._get(c,"GetPathName"))==root/T2]
            require(len(instances)==2, "Expected a pair of shared subassemblies")
            right, = [c for c in instances if g._get(c,"Name2")=="桁架2(3-3)-1"]
            top.ClearSelection2(True)
            require(right.Select4(False,g.NULL_DISP,False), "Cannot select just the right arm")
            data["replace_ok"] = bool(top.ReplaceComponents2(str(dest),"",False,0,True))
            print("INDEPENDENT_REPLACE",data["replace_ok"],flush=True)
            top = g._get(sw,"ActiveDoc")
            require(top is not None and Path(g._get(top,"GetPathName"))==root/TOP, "Top lost during replacement")
            top.ClearSelection2(True)
            g.fully_resolve(top)
            data["rebuild"] = rebuild(sw,g,top,root,"asym_top",strict=False)
            data["after"] = direct_refs(g,top,root)
            data["mates_after"] = mate_table(g,top)
            paths = [q["file"] for q in data["after"]]
            require(data["replace_ok"] and paths.count(T2.as_posix())==paths.count(RIGHT_ARM.as_posix())==1,
                    "Independent occurrences not installed")
            audit = data["rebuild"]
            if not audit["rebuild_ok"] or audit["red_errors"] or audit["yellow_warnings"]:
                native.save(root/EV/"asym_failed_rebuild.json",data)
                data["scan"] = _scan(sw,g,root,top,"asym_rejected")
                raise ValueError("Saved mate graph cannot accept replacement with automatic reattachment")
            data["save"] = _store_doc(g,top,root)
            _closed(sw,g)
            _verify_dependencies(sw,g,root,TOP)
            data["saved_sha256"] = native.digest(root/TOP)
            reopened = open_readonly(sw,g,root)
            data["reopened_audit"] = rebuild(sw,g,reopened,root,"asym_saved",strict=False)
            data["saved_refs"] = direct_refs(g,reopened,root)
            data["mates_saved"] = mate_table(g,reopened)
            data["scan"] = _scan(sw,g,root,reopened,"asym_saved")
            _closed(sw,g)
        except Exception as exc:
            data["failure"] = str(exc)
            raise
        finally:
            native.save(root/EV/"asym_probe.json", data)


def asymmetric_design():
    from design_contract import normalize_design
    # SW occurrence -1 has positive SW Z. It is the LEFT arm of the established P16/FE axes.
    return normalize_design(dict(read(BASE/"design.json"), n2=6, n2_left=6,n2_right=5))


def asym_level1(tag):
    from layout_metrology import readback
    from native_mass import collect_open
    from native_station_audit import check_stations
    from design_contract import design_hash
    from p16_roof_support import read_p16_from_extremes
    from wave2_cases import side_contact
    with session(tag) as (sw,g,root):
        ev = root/EV
        probe = read(ev/"asym_probe.json")
        require(probe.get("saved_sha256")==native.digest(root/TOP), "Missing saved replacement")
        before = cad_files(root)
        design = asymmetric_design()
        donor = ROOT/"Donor46"
        sources = dict(left=donor,right=BASE)
        plans = {k: read(s/"component_schedule.json") for k,s in sources.items()}
        plan = dict(plans["right"],sides_2e=plans,design_sha256=design_hash(design))
        plan["width_mm"] = sum(s["width_mm"] for s in plans.values())/2
        plan["height_mm"] = max(s["height_mm"] for s in plans.values())
        native.save(ev/"asymmetric_design.json",design)
        native.save(ev/"asymmetric_schedule.json",plan)
        loc = ev/"mass_one"
        loc.mkdir()
        met = readback(sw, root, plan, bridge=design["bridge"], outline=design["outline"], force_rebuild=True,
                       measure=lambda doc: collect_open(sw, g, doc, root, design, loc))
        _closed(sw,g)
        table = ev/"adaptive_body_extremes.tsv"
        stations = check_stations(table,plan)
        towers = read_p16_from_extremes(table, independent=True)[1]
        native.save(ev/"asym_stations.json",dict(stations=stations,towers=towers))
        print("TOWERS",met["towers"], "STATIONS",stations["issues"])
        top = open_readonly(sw,g,root)
        refs = direct_refs(g, top, root)
        drivers = {}
        audits = {}
        for k,path in (("truss1", T1), ("left",RIGHT_ARM), ("right",T2), ("top",TOP)):
            doc = _part(g,sw,top,root/path)
            audits[k] = rebuild(sw,g,doc,root,"level1_"+k)
            if k in sources:
                checks = []
                for rel,dimensions in g.TRUSS2_PARTS:
                    basefile = Path(rel)
                    name = basefile.stem+"_R6"+basefile.suffix if k=="left" else basefile.name
                    part = _part(g, sw, top, root/path.parent/name)
                    for dim,_ in dimensions:
                        value = float(g._get(part.Parameter(dim),"SystemValue"))*1000.
                        checks.append(dict(part=basefile.name,dimension=dim,measured_mm=value))
                drivers[k] = checks
        _closed(sw,g)
        require(cad_files(root)==before,"Asym readback modified CAD")
        contact = {k:side_contact(source/EV,read(source/EV/"cad_audit.json"),plans[k])
                   for k,source in sources.items()}
        evidence = dict(solidworks_pid=g._get(sw,"GetProcessID"),revision=g._get(sw,"RevisionNumber"),
                        design_sha256=design_hash(design),stations=stations,drivers=drivers,towers=towers,
                        refs=refs,audits=audits,donor_contact=contact,files=before)
        native.save(ev/"level1_observed.json",evidence)
    return evidence


def level2(tag, label):
    from native_edit_audit import exercise
    with session(tag) as (sw,g,root):
        ev = root/EV
        if (ev/"asym_probe.json").is_file():
            check = verify_asym(root)
            design = asymmetric_design()
            second = RIGHT_ARM
        else:
            check = remap(tag)
            require(check["status"]=="MAPPED" and check==read(ev/"mapping.json"), "Level 1 mapping refused")
            design = check["remapped_design"]
            second = None
        path = ev/("edit_"+label)
        require(path.parent==ev and path.resolve()==path,"Invalid edit path")
        path.mkdir()
        exercise(sw,g,root,design,path,native.save,other_arm=second)


def verify_asym(root):
    """One-to-one geometry replay, including the renumbered patterns of the independent occurrence."""
    import re
    from native_station_audit import check_stations, extrema
    from interference_diff import compare_files, DEFAULT_BASELINE
    from design_contract import design_hash
    from mass_accounts import validate_cad
    from native_mass import replay
    from p16_roof_support import read_p16_from_extremes
    from wave2_cases import side_contact
    require(root==native.folder_for(root.name,ROOT),"Unexpected CAD root")
    donor = ROOT/"Donor46"
    ev = root/EV
    data, level = read(ev/"asym_probe.json"), read(ev/"level1_observed.json")
    met = read(ev/"adaptive_metrology.json")
    plan = read(ev/"asymmetric_schedule.json")
    table = ev/"adaptive_body_extremes.tsv"
    d = asymmetric_design()
    require(read(ev/"asymmetric_design.json")==d and level["files"]==cad_files(root)
            and data["saved_sha256"]==native.digest(root/TOP)==met["static_projection"]["assembly_sha256"]
            and level["revision"]==data["revision"]=="26.0.0" and data["replace_ok"]
            and level["design_sha256"]==design_hash(d)==met["design_sha256"]
            and level["stations"]==check_stations(table,plan) and not level["stations"]["issues"]
            and met["read_only"] and met["force_rebuild_all"] and abs(met["portal_gauge_mm"]-4200.)<.01
            and met["static_projection"]["proof_sha256"]==native.digest(ev/"projection.json")
            and abs(met["overall_width_mm"]-sum(read(f/EV/"adaptive_metrology.json")["overall_width_mm"]
                                                for f in (BASE,donor))/2)<.01
            and abs(met["delta_height_vs_envelope_mm"]) < .1
            and all(max(abs(t["tower_error_mm"]),abs(t["platform_error_mm"])) < .1 for t in met["towers"])
            and all(row[k]["count_matches"] and row[k]["max_offset_mm"] < .1
                    for row in met["stair_to_apdl"] for k in ("p13","p20")),
            "Asymmetric design, placement or gauge mismatch")
    for check in [*level["audits"].values(),data["rebuild"],data["reopened_audit"],met["feature_recheck"]]:
        require(check.get("rebuild_ok",True) and check["features_checked"]>0
                and not check["red_errors"] and not check["yellow_warnings"], "Rebuild issue")
    require([r["file"] for r in data["before"]].count(T2.as_posix())==2
            and all([r["file"] for r in level["refs"]].count(p.as_posix())==1 for p in (T2,RIGHT_ARM))
            and len(data["mates_saved"])==len(data["mates_before"])==18
            and all(r.get("entities") and not any(r["suppressed"]) and not r.get("read_error")
                    for r in data["mates_saved"]), "Insufficient mate evidence")
    for side,folder in (("left",donor),("right",BASE)):
        evidence=folder/EV
        expected=read(evidence/"adaptive_metrology.json")["arm_dimensions"]
        require(len(expected)==9 and level["drivers"][side]==expected
                and level["donor_contact"][side]==side_contact(evidence,read(evidence/"cad_audit.json"),
                                                               read(folder/"component_schedule.json")),
                "Arm driver or landing transfer mismatch")
    def box(folder):
        return {k:tuple(fn(a) for fn in (min,max) for a in zip(*pts))
                for k,pts in extrema(folder/EV/"adaptive_body_extremes.tsv").items()}
    def family(name):
        return re.sub(r"-[0-9]+$","",name.replace("桁架2独立右-1","桁架2(3-3)-1").replace("_R6-","-"))
    expected=defaultdict(list)
    for folder,left in ((donor,True),(BASE,False)):
        for name,v in box(folder).items():
            if name.startswith(("桁架2(3-3)-1/","桁架3-1/"))==left:
                expected[family(name)].append((name,v))
    matches={}
    maximum=0.
    for name,v in box(root).items():
        errors=[(key,max(abs(x-y) for x,y in zip(v,xyz))) for key,xyz in expected[family(name)]]
        (target,err),=[pair for pair in errors if pair[1]<.01]
        maximum=max(maximum,err)
        matches[name]=target
    require(len(set(matches.values()))==len(matches)==sum(map(len,expected.values()))==met["parts_with_solids"],
            "Missing or ambiguous occurrence")
    replacement={k:v for k,v in matches.items() if k!=v}
    path=ev/"asym_saved_interference.json"
    raw=compare_files(DEFAULT_BASELINE,path)
    aligned=compare_files(DEFAULT_BASELINE,path,occurrences=replacement)
    require(raw==read(ev/"asym_saved_diff.json") and data["scan"]["scan_sha256"]==native.digest(path)
            and level["towers"]==read_p16_from_extremes(table,independent=True)[1], "Changed assembly proof")
    mass=replay(root,d,ev/"mass_one")
    validate_cad(mass,d,table)
    require(mass==read(ev/"mass_one/cad_mass.json"), "Mass replay mismatch")
    return dict(identity_verified=True, pid=level["solidworks_pid"],assembly_sha256=data["saved_sha256"],
                drivers=18, mates=18, files=level["files"], reference_error_mm=maximum,
                one_to_one=len(matches), raw=raw["counts"], aligned=aligned["counts"],
                replacements=replacement, engineering_release=False)


def _rotate(g,sw,comp,delta,axes,pivot):
    import pythoncom
    from win32com.client import VARIANT
    x,y=axes
    mat=list(g._get(g._get(comp,"Transform2"),"ArrayData"))
    proposal=mat[:]
    c,s=math.cos(delta),math.sin(delta)
    for j in (0,3,6,9):
        u,v=pivot if j==9 else (0.,0.)
        a,b=mat[j+x]-u,mat[j+y]-v
        proposal[j+x],proposal[j+y]=u+a*c-b*s,v+a*s+b*c
    transform=g._get(comp,"Transform2")
    transform.ArrayData=VARIANT(pythoncom.VT_ARRAY|pythoncom.VT_R8,proposal)
    comp.Transform2=transform
    accepted=bool(comp.SetTransformAndSolve2(transform))
    return dict(component=g._get(comp,"Name2"),before=mat,requested=proposal,solver_return=accepted,
                immediate=list(g._get(g._get(comp,"Transform2"),"ArrayData")),
                method="Transform2.ArrayData")


def _angle_measure(rows):
    result={}
    for r in rows:
        t=r["transform"]
        if r["file"]==T2.as_posix():
            result[r["instance"]]=math.degrees(math.atan2(abs(t[1]),abs(t[2])))
    return result


def angle_probe(tag, angle=36., *, bevel=True):
    """Two real trials on the same isolated occurrence graph. Preserve every failed feature."""
    from wave2e_geometry import BASE_ANGLE, stairs
    from native_station_audit import centres, extrema
    plan=stairs(angle)
    with session(tag,clone=True) as (sw,g,root):
        ev=root/EV
        data=dict(pid=g._get(sw,"GetProcessID"),revision=g._get(sw,"RevisionNumber"),
                  target=plan,status="MAPPING_REVIEW_REQUIRED",changes=[],engineering_release=False,
                  baseline_deg=BASE_ANGLE,tread_reference_deg=32.)
        def record():
            (ev/"angle_probe.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
        def try_pose(top,label):
            refs=direct_refs(g,top,root)
            state=dict(before=refs,angles_before=_angle_measure(refs),moves=[],mates_before=mate_table(g,top))
            data[label]=state
            coords=centres(extrema(BASE/EV/"adaptive_body_extremes.tsv"))
            for r in refs:
                if r["file"]!=T2.as_posix():
                    continue
                name=r["instance"]
                seed=min([q for k,q in coords.items() if k.startswith(name+"/20-下-方管")], key=lambda q:q[1])
                signed=math.copysign(math.radians(angle-BASE_ANGLE),r["transform"][2])
                arm=top.GetComponentByName(name)
                state["moves"].append(_rotate(g,sw,arm,signed,(1,2),(seed[1]/1000,seed[2]/1000)))
                record()
            state["features"]=rebuild(sw,g,top,root,label,strict=False)
            state["after"]=direct_refs(g,top,root)
            state["angles_after"]=_angle_measure(state["after"])
            state["mates_after"]=mate_table(g,top)
            record()
            print(label,state["angles_after"],flush=True)
        try:
            _verify_dependencies(sw,g,root,TOP)
            top=_bind(sw,g,root/TOP)
            try_pose(top,"original_mates")
            _closed(sw,g)
            changes=[(17,[("D2@草图1",plan["g_mm"],1000.),("D1@草图1",plan["r_mm"],1000.)]),
                     (18,[("D5@草图2",90+angle,180/math.pi)])]
            if bevel:
                # Test the complementary 16 and 74 deg cuts as a candidate joint. No presumed mate success.
                changes.extend([(5,[("D1@草图2",angle/2,180/math.pi)]),
                                (2,[("D1@草图2",90-angle/2,180/math.pi)])])
            for part,drivers in changes:
                path=next((root/T2.parent).glob(f"{part}-*.SLDPRT"))
                doc=_bind(sw,g,path)
                row=dict(part=path.name,drivers=[])
                data["changes"].append(row)
                for name,value,scale in drivers:
                    row["drivers"].append(_set_dim(g,doc,name,value,scale))
                check=rebuild(sw,g,doc,root,"angle_p"+str(part),strict=False)
                row["features"]=check
                if check["rebuild_ok"] and not check["red_errors"] and not check["yellow_warnings"]:
                    row["save"]=_store_doc(g,doc,root)
                record()
                _closed(sw,g)
            doc=_bind(sw,g,root/T2)
            data["arm_before"]=rebuild(sw,g,doc,root,"arm_before_pattern",strict=False)
            data["pattern"]=[]
            for index,count in ((9,plan["count"]-1),(11,plan["count"])):
                for name,value,scale in ((f"D3@局部线性阵列{index}",plan["pitch_mm"],1000.),
                                         (f"D1@局部线性阵列{index}",count,1.)):
                    data["pattern"].append(_set_dim(g,doc,name,value,scale))
            record()
            c=doc.GetComponentByName("13-方管50×50×5-1200-1")
            t=list(g._get(g._get(c,"Transform2"),"ArrayData"))
            data["p13"]=_rotate(g,sw,c,math.radians(angle-32),(0,1),tuple(t[9:11]))
            data["arm_after"]=rebuild(sw,g,doc,root,"arm_after_pattern",strict=False)
            data["p13"]["after"]=list(g._get(g._get(c,"Transform2"),"ArrayData"))
            data["arm_mates"]=mate_table(g,doc)
            record()
            top=_bind(sw,g,root/TOP)
            try_pose(top,"linked_top")
            data["scan"]=_scan(sw,g,root,top,"angle_linked")
            data["scan_state"]="resolved in memory after linked rebuild"
            record()
            _closed(sw,g)
        except Exception as exc:
            data["failure"]=str(exc)
            raise
        finally:
            record()
