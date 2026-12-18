"""A reversible free-position gauge edit of an existing continuous SW copy.

The original placements are recovered from the exact pre-compensation assembly
measurements. Change the seven long parts and both oblique diagonals, then set
the existing components' transforms. No reinsertion, fixed mates or Save call.
"""
import json
import math
from pathlib import Path

from fixed_span import check_delta
from native_edit_audit import _activate, _bind, pose_status
from native_station_audit import check_stations, extrema


def _inputs(root, label):
    """Recover the assembly-language source IDs and their SW insertion names."""
    base = root/"placement_evidence"/"continuous_midspan"
    def lines(name):
        path = base/name
        if not path.resolve().is_relative_to(root):
            raise ValueError("External assembly data")
        data = path.read_text("utf16").splitlines()
        if data[-1] != "COMPLETE":
            raise ValueError("Incomplete placement record")
        return [s.split("\t") for s in data[:-1]]
    roots,leaves = [],[]
    for r in lines(label+"_before.tsv"):
        if r[0] not in ("ROOT","LEAF") or not Path(r[2]).resolve().is_relative_to(root):
            raise ValueError("Invalid source placement")
        part = dict(name=r[1],path=r[2],matrix=list(map(float,r[4:20])))
        if r[0] == "ROOT":
            roots.append(part)
        else:
            part["bounds_mm"] = list(map(float,r[20:26]))
            leaves.append(part)
    rows = lines("insert_"+label+"_out.tsv")
    names = [r[2:] for r in rows if r[0]=="INSERTED"]
    if len(names) != len(roots) or len({i for i,p in names}) != len(names):
        raise ValueError("Ambiguous SW name mapping")
    return roots,leaves,names


def _targets(names, layout):
    result = {}
    for (name,path), item in zip(names,layout,strict=True):
        if Path(path) != Path(item["path"]) or not all(map(math.isfinite,item["matrix"])):
            raise ValueError("Changed instance order")
        result[name] = item["matrix"]
    return result


def _verify(roots, targets):
    actual = {r["name"]:r["matrix"] for r in roots}
    if actual.keys()!=targets.keys():
        raise RuntimeError("Component set changed during free edit")
    diff = max(abs(a-b) for key,m in targets.items() for a,b in zip(actual[key],m,strict=True))
    if not math.isfinite(diff) or diff > 1.e-7:
        raise RuntimeError(("Unexpected component pose",diff))
    return diff


def _float(sw, g, doc):
    _activate(sw,g,doc)
    before = pose_status(g,doc)
    if not before["components"] or before["fixed_count"] != before["components"]:
        raise RuntimeError("Expected the coordinate-fixed continuous assembly")
    doc.ClearSelection2(True)
    g._get(doc.Extension, "SelectAll")
    g._get(doc, "UnfixComponent")
    doc.ClearSelection2(True)
    if not doc.ForceRebuild3(False):
        raise RuntimeError("Cannot release native placements")
    after = pose_status(g,doc)
    print("FLOAT", g._get(doc,"GetTitle"), before["fixed_count"],after["fixed_count"],flush=True)
    if before["components"] != after["components"] or after["fixed_count"]:
        raise RuntimeError("A fixed component was left behind")
    return dict(components=before["components"],fixed_before=before["fixed_count"],fixed_after=after["fixed_count"])


def _position(sw,g,doc,targets,folder,label):
    import pythoncom
    import win32com.client
    from native_feature_audit import feature_audit
    from continuous_midspan import _capture_assembly
    _activate(sw,g,doc)
    moved = 0
    for c in doc.GetComponents(True):
        if g._get(c,"GetSuppression") == 0:
            continue
        name = g._get(c,"Name2")
        if g._get(c,"IsFixed"):
            raise RuntimeError("Unexpectedly fixed: "+name)
        transform = g._get(c,"Transform2")
        data = targets[name]
        if max(abs(a-b) for a,b in zip(data,g._get(transform,"ArrayData"),strict=True)) > 1.e-10:
            transform.ArrayData = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, data)
            c.Transform2 = transform
            moved += 1
    ok = doc.ForceRebuild3(False)
    audit = feature_audit(sw,doc,folder,label)
    if (not moved or not ok or audit["features_checked"] <= 0
            or audit["red_errors"] or audit["yellow_warnings"]):
        raise RuntimeError(("Free position rebuild failed",label,audit))
    rows,_ = _capture_assembly(sw,doc,folder,label+"_post")
    return dict(rebuilt=True, moved=moved, features=audit, transform_max_abs_error=_verify(rows,targets))


def exercise(sw,g,root,d,directory,top,t1,target_gauge):
    """Edit opened and verified documents only. Leave the session unsaved."""
    from continuous_midspan import _capture_assembly
    from layout_metrology import MACRO,summarize
    from native_feature_audit import run
    from native_inner_bays import (adjust_long_part,adjust_side_diagonal,adjust_plan_diagonal,
                                    inner_parts,top_layout,truss_layout)
    from wave2_native import component_schedule
    n = d["n1"]
    original = d["fixed_span"]["inner_delta_mm"]
    changed = (target_gauge-1050*n)/2
    check_delta(n,d["n2"],changed)
    if abs(changed-original)<.01:
        raise ValueError("Expect a measurable gauge change")
    top0,desc,top_names = _inputs(root,"top")
    _,parts,t1_names = _inputs(root,"truss1")
    seed = inner_parts(parts,n)[2][0]["matrix"]
    info = json.loads((root/"placement_evidence/continuous_midspan/continuous_midspan_summary.json").read_bytes())
    bounds = {item["part"]:item["after_bounds_mm"] for item in info["edited_parts"]}
    old = dict(top=_targets(top_names,top_layout(top0,desc,original)),
               truss1=_targets(t1_names,truss_layout(root,n,original,parts,bounds)))
    proof = dict(freedom={}, stages=[], native_mates_added=False, saved_floating=info.get("saved_floating",False))
    for label,doc in (("truss1",t1),("top",top)):
        _activate(sw,g,doc)
        actual,_ = _capture_assembly(sw,doc,directory,"fixed_"+label)
        _verify(actual,old[label])
        if proof["saved_floating"]:
            status = pose_status(g,doc)
            if status["fixed_count"] or status["components"] != len(old[label]):
                raise RuntimeError("Open document did not retain floating positions")
            proof["freedom"][label] = dict(components=status["components"],fixed_before=0,fixed_after=0)
            print("REOPEN_FLOAT",label,status["components"],status["fixed_count"],flush=True)
        else:
            proof["freedom"][label] = _float(sw,g,doc)
    # Both truss and top are still the original components. The driver changes
    # are incremental, but target transforms come from the saved OEM frames.
    docs = {}
    direction = original
    for stage,delta in (("gauge_edit",changed),("gauge_restore",original)):
        records = []
        for sub in [Path(r) for r,_ in g.TRUSS1_PARTS]+[Path("桁架1")/(k+"-central-bay.SLDPRT") for k in ("7","21")]:
            if sub not in docs:
                docs[sub] = _bind(sw,g,root/sub)
            doc = docs[sub]
            _activate(sw,g,doc)
            if sub.name.startswith("7-central"):
                rec = adjust_side_diagonal(doc,sub,(1050+delta)/(1050+direction),d["web_mm"])
            elif sub.name.startswith("21-central"):
                rec = adjust_plan_diagonal(doc,sub,seed,(1050+delta)/1050.)
            else:
                rec = adjust_long_part(doc,str(sub),dict(g.TRUSS1_PARTS)[str(sub)],delta-direction)
            records.append(rec)
        after = {item["part"]:item["after_bounds_mm"] for item in records}
        p1 = _targets(t1_names,truss_layout(root,n,delta,parts,after))
        pt = _targets(top_names,top_layout(top0,desc,delta))
        entry = dict(driver_changes=records,rail_target_mm=1050*n+2*delta)
        entry["truss1"] = _position(sw,g,t1,p1,directory,stage+"_truss1")
        entry["top"] = _position(sw,g,top,pt,directory,stage+"_top")
        if stage=="gauge_restore":
            for label,poses in (("top",pt),("truss1",p1)):
                _verify([dict(name=k,matrix=v) for k,v in poses.items()],old[label])
        design = {k:v for k,v in d.items() if k!="fixed_span"}
        design["bridge"] = dict(d["bridge"],rail_gauge_mm=entry["rail_target_mm"])
        schedule = component_schedule(design)
        run(sw,top,directory,stage,MACRO)
        tsv = directory/(stage+".tsv")
        met = summarize(extrema(tsv),schedule)
        entry.update(rail_actual_mm=met["portal_gauge_mm"], stations=check_stations(tsv,schedule),
                     delta_gauge_mm=met["delta_gauge_vs_layout_mm"])
        print("FLOAT_READBACK", stage, entry["rail_actual_mm"],entry["stations"]["issues"],flush=True)
        if (entry["stations"]["issues"] or abs(entry["delta_gauge_mm"])>.01
                or abs(entry["rail_actual_mm"]-entry["rail_target_mm"])>.01):
            raise RuntimeError(("Free edit did not propagate", stage,entry["rail_actual_mm"]))
        direction=delta
        proof["stages"].append(entry)
    return dict(proof, passed=True)
