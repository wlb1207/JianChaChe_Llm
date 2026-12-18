"""Native portal #7 motion and bearing-interface metrology. Millimetres, Y up."""
from collections import defaultdict
from pathlib import Path
import math

from layout_metrology import MACRO

PLATE = Path("桁架1/17-连接板20×120×180.SLDPRT")
DRIVER = "D1@凸台-拉伸1"


def offset_for(height):
    """Preserve the h=85 contact witness. Recover 5 mm of projection gap only after crossing."""
    if type(height) not in (float, int) or not math.isfinite(height) or height <= 0:
        raise ValueError("Invalid chord depth")
    from design_space_contract import NATIVE, PORTAL_Y
    return 0. if height <= PORTAL_Y else float(height-PORTAL_Y+NATIVE["portal7_linked_gap_mm"])


def projected_gaps(height, offset):
    from design_space_contract import NATIVE, PORTAL_Y
    return [y-height+offset for y in (PORTAL_Y, NATIVE["portal7_moving_y_mm"])]


def interface_dimensions(sw, g, top, t1, plate):
    def measure(obj, dimension):
        return 1000.*g._get(obj.Parameter(dimension),"SystemValue")
    return dict(connector_mm=measure(plate, DRIVER), seat_reference_mm=measure(t1,"D1@距离37"),
                portal_seat_mm=measure(top,"D1@距离3"), rail_mate_mm=measure(top,"D1@距离1"),
                moving_drop_mm=measure(top,"D1@距离2"))


def _datum_name(n):
    if n.startswith("桁架1"):
        for k in ("34-方管","35-花","17-连接板","18-筋板"):
            if "/"+k in n:
                return "truss_"+k.split("-")[0]
    if "门架图总装配" in n:
        for k in ("1-吊板","12-连接板","7-型钢","14-支撑板","5-型钢","3-板-20"):
            if "/"+k in n:
                return ("fixed_" if n.startswith("固定") else "moving_")+k.split("-")[0]


def frame(lines):
    """Record both portal beam faces and all mating interfaces relative to the same P35 datum."""
    points = defaultdict(list)
    for line in lines:
        row = line.split("\t")
        if row[0] == "EXTREME" and _datum_name(row[1]):
            points[row[1]].append(tuple(map(float,row[-3:])))
    def box(pts):
        return [[min(x),max(x)] for x in zip(*pts)]
    boxes = {k:box(v) for k,v in points.items()}
    all_groups = defaultdict(list)
    for name, pts in points.items():
        all_groups[_datum_name(name)].extend(pts)
    groups = {k:box(v) for k,v in all_groups.items()}
    y = groups["truss_35"][1][1]
    s = sum(groups["truss_35"][2])/2.
    for bounds in [*groups.values(),*boxes.values()]:
        for axis,value in ((1,y),(2,s)):
            bounds[axis] = [x-value for x in bounds[axis]]
    rail = [sum(groups[k+"_1"][2])/2. for k in ("fixed","moving")]
    gaps = {k:groups["truss_34"][1][0]-groups[k+"_7"][1][1] for k in ("fixed","moving")}
    return dict(groups=groups, local_boxes=boxes, gaps_mm=gaps, hanger_centers_mm=rail,
                gauge_mm=abs(rail[0]-rail[1]), p17_to_7_mm=groups["truss_17"][1][0]-groups["fixed_7"][1][1])


def inspect(sw, g, root, top, t1, plate, folder, label):
    from native_feature_audit import run
    from wave2_native import save
    doc = top
    doc.Visible = True
    state = frame(run(sw, doc, folder, label, MACRO))
    state.update(drivers=interface_dimensions(sw,g,top,t1,plate))
    state["plate_volume_mm3"] = sum(body.GetMassProperties(1.)[3] for body in plate.GetBodies2(0,False))*1.e9
    state["holes"] = hole_axes(g, top)
    save(folder/(label+".json"),state)
    print("INTERFACE",label,state["drivers"],state["gaps_mm"],state["groups"]["truss_17"][1],
          state["plate_volume_mm3"],flush=True)
    return state


def hole_axes(g, top):
    """Read cylindrical faces in assembly coordinates, including hanger pin bores."""
    items = {}
    for c in top.GetComponents(False) or ():
        name = str(g._get(c, "Name2"))
        if _datum_name(name) not in ("fixed_1","moving_1","truss_17","fixed_12","moving_12"):
            continue
        a = list(g._get(g._get(c,"Transform2"),"ArrayData"))
        rows = []
        for body in c.GetBodies2(0) or ():
            for face in g._get(body,"GetFaces") or ():
                surface = g._get(face,"GetSurface")
                if not g._get(surface,"IsCylinder"):
                    continue
                cyl = g._get(surface,"CylinderParams")
                center = [1000*(sum(a[3*i+j]*cyl[i] for i in range(3))+a[9+j]) for j in range(3)]
                axis = [sum(a[3*i+j]*cyl[3+i] for i in range(3)) for j in range(3)]
                rows.append(dict(center_mm=center, direction=axis, radius_mm=cyl[6]*1000))
        items[name] = sorted(rows, key=lambda x:(round(x["radius_mm"],4),*[round(v,4) for v in x["center_mm"]]))
    return items


def set_mm(g, doc, name, value):
    dim = doc.Parameter(name)
    if dim is None or g._get(dim,"DrivenState")==1 or dim.SetSystemValue3(value/1000.,1,None)!=0:
        raise RuntimeError(("Rejected portal dimension",name,value))
    if abs(1000*g._get(dim,"SystemValue")-value)>.0001:
        raise RuntimeError(("Readback of portal dimension",name,value))


def rebuild(sw, g, plate, t1, top, directory, name):
    from native_edit_audit import _activate
    from native_feature_audit import feature_audit
    for tag,doc in [("plate",plate),("truss",t1),("assembly",top)]:
        _activate(sw,g,doc)
        ok=doc.ForceRebuild3(False)
        audit=feature_audit(sw,doc,directory,name+"_"+tag)
        if not ok or audit["red_errors"] or audit["yellow_warnings"]:
            raise RuntimeError((tag,name,audit))


def experiment(tag, trial):
    """Reversible measurement. Already verified local files only, never save an edit."""
    from native_edit_audit import _bind, _activate, _verify_dependencies, cad_files
    from wave2c_native import ROOT
    from wave2_native import TOP, TRUSS1, owned, folder_for, adapter
    from solver_execution_lock import solver_execution_lock
    root=folder_for(tag,ROOT)
    evidence=root/"placement_evidence"/("trial_"+trial)
    if not trial.isalnum() or evidence.resolve()!=evidence:
        raise ValueError(trial)
    with solver_execution_lock(ROOT):
        evidence.mkdir()
        hashes=cad_files(root)
        g=adapter(ROOT)
        with owned(root,g) as sw:
            _verify_dependencies(sw,g,root,TOP)
            plate,t1,top=(_bind(sw,g,root/rel) for rel in (PLATE,TRUSS1,TOP))
            for stage,thick,seat in (("ref",20.,130.),("extra",40.,130.),("seat",40.,150.),("restored",20.,130.)):
                _activate(sw,g,plate)
                set_mm(g,plate,DRIVER,thick)
                _activate(sw,g,t1)
                set_mm(g,t1,"D1@距离37",seat)
                rebuild(sw,g,plate,t1,top,evidence,stage)
                inspect(sw,g,root,top,t1,plate,evidence,stage)
            sw.CloseAllDocuments(True)
        if hashes!=cad_files(root):
            raise RuntimeError("Nonpersistent experiment changed files")


if __name__=="__main__":
    import sys
    experiment(*sys.argv[1:])


def plan(height, width, offset, pin_x, density, *, walkway_top=483.):
    """Differential eccentricity relative to the four ideal 2B support axes.

    Fixed P17 has two obround through slots. Each is an 18 x 22 rectangle
    and two semicircular ends. No assumed mass is assigned to the external frame.
    """
    if not offset or offset != offset_for(height) or min(width,density)<=0:
        raise ValueError("Unsupported portal adjustment")
    area=120.*180.-2.*(18.*22.+math.pi*11.**2)
    top0=-518.+(height-70.)
    z_off=700.+width
    centers=[[pin_x+dx,walkway_top+top0-offset/2.,675.+z] for z in (-z_off,z_off) for dx in (-325.,325.)]
    return dict(portal7_offset_mm=offset, interface_translation_mm=[0.,-offset,0.],
                gap_before_mm=projected_gaps(height,0.),gap_after_mm=projected_gaps(height,offset),
                post_length_mm=1202.+offset,connector_thickness_mm=20.+offset,increment_area_mm2=area,
                increment_kg_each=area*offset*density*1.e-9,increment_centers_mm=centers,
                fixed_support_x_mm=pin_x, support_delta_y_mm=-offset,
                assumption="Differential rigid offset of 2B supports. External portal excluded. Added P17 metal only.")


def verify_motion(before, after, spec, *, tolerance=.01):
    delta=spec["portal7_offset_mm"]
    errors=[]
    def check(name,value,expected):
        if not math.isfinite(value) or abs(value-expected)>tolerance:
            errors.append((name,value,expected))
    for label,val in (("before",before),("after",after)):
        for side,target in zip(("fixed","moving"),spec["gap_"+label+"_mm"]):
            check(label+" "+side,val["gaps_mm"][side],target)
        check("P17 to P7",val["p17_to_7_mm"],15.)
        check("connector reference",val["drivers"]["seat_reference_mm"],130.)
        check("cross-level mate",val["drivers"]["moving_drop_mm"],20.)
        check("seat mate",val["drivers"]["portal_seat_mm"],15.)
        check("plate driver",val["drivers"]["connector_mm"],20.+(delta if label=="after" else 0.))
    check("gauge",after["gauge_mm"],before["gauge_mm"])
    check("increment_volume",after["plate_volume_mm3"]-before["plate_volume_mm3"],spec["increment_area_mm2"]*delta)
    # Every subordinate part stays in position relative to its own carrier.
    if before["local_boxes"].keys()!=after["local_boxes"].keys():
        raise RuntimeError("Changed set of portal interfaces")
    for name,box in before["local_boxes"].items():
        key=_datum_name(name)
        for axis in range(3):
            for i in (0,1):
                shift=-delta if axis==1 and (key.startswith(("fixed_","moving_")) or key=="truss_17" and i==0) else 0.
                check(name,after["local_boxes"][name][axis][i],box[axis][i]+shift)
    count=0
    for name,holes in before["holes"].items():
        is_pin=_datum_name(name) in ("fixed_1","moving_1")
        actual=after["holes"][name]
        if len(actual)!=len(holes):
            raise RuntimeError("Changed cylinder count")
        for a,b in zip(holes,actual):
            check(name+" radius",b["radius_mm"],a["radius_mm"])
            # A cylinder's origin can move along its own axis.
            axis=a["direction"]
            check("parallel bores",abs(sum(x*y for x,y in zip(axis,b["direction"]))),1.)
            v=[new-old+(delta if i==1 else 0.) for i,(old,new) in enumerate(zip(a["center_mm"],b["center_mm"]))]
            along=sum(x*y for x,y in zip(v,axis))
            check(name+" bore offset",math.sqrt(sum((x-along*y)**2 for x,y in zip(v,axis))),0.)
            count+=int(is_pin and abs(a["radius_mm"]-26.)<.001)
    check("hanger bores",count,8)
    if errors:
        raise RuntimeError(("Portal linkage mismatch",errors[:6]))
    return dict(verified=True,pin_bores=count,tracked_interfaces=len(after["local_boxes"]),
                diameter_mm=52.,tolerance_mm=tolerance,gaps_mm=after["gaps_mm"],rail_gauge_mm=after["gauge_mm"])


def apply_portal(sw,g,root,d):
    """Thicken P17 downwards. Stock assembly mates carry both portals, without a pose override."""
    from native_edit_audit import _activate,_bind,_verify_dependencies
    from wave2_native import TOP, TRUSS1, save
    from wave2c_native import ROOT
    from mass_accounts import native_cards
    offset=d["portal7_offset_mm"]
    if root.parent!=ROOT or root.resolve()!=root or (root/"design.json").exists():
        raise ValueError("Fresh isolated native study required")
    sw.CloseAllDocuments(True)
    ev=root/"placement_evidence"/"portal7"
    ev.mkdir()
    _verify_dependencies(sw,g,root,TOP)
    plate,t1,top=(_bind(sw,g,root/rel) for rel in (PLATE,TRUSS1,TOP))
    width,height,_=d["chord_mm"]
    spec=plan(height,width,offset,3277.5-525*d["n1"]-d.get("fixed_span",{}).get("inner_delta_mm",0.),
              native_cards(d)["truss"]["densityKgPerM3"])
    rebuild(sw,g,plate,t1,top,ev,"before")
    before=inspect(sw,g,root,top,t1,plate,ev,"before")
    # SW 2018 can block on a second full interference scan in the same PID.
    # The reversible Level 2 check reproduces this geometry in a fresh process.
    _activate(sw,g,plate)
    set_mm(g,plate,DRIVER,20.+offset)
    rebuild(sw,g,plate,t1,top,ev,"after")
    after=inspect(sw,g,root,top,t1,plate,ev,"after")
    check=verify_motion(before,after,spec)
    for doc in (plate,t1,top):
        _activate(sw,g,doc)
        e,w=g.int_ref(),g.int_ref()
        if not doc.Save3(1,e,w) or e.value:
            raise RuntimeError(("Portal save",e.value,w.value))
    sw.CloseAllDocuments(True)
    save(ev/"motion.json",dict(plan=spec,check=check,driver=DRIVER))


def saved_portal(sw,g,top,root):
    from wave2_native import save,TRUSS1
    import json
    ev=root/"placement_evidence"/"portal7"
    def read(name):
        return json.loads((ev/name).read_bytes())
    doc={}
    for c in top.GetComponents(False) or ():
        p=Path(g._get(c,"GetPathName")).resolve()
        if p in (root/PLATE,root/TRUSS1):
            doc[p]=g._get(c,"GetModelDoc2")
    motion=read("motion.json")
    after=inspect(sw,g,root,top,doc[root/TRUSS1],doc[root/PLATE],ev,"saved")
    motion["saved"]=verify_motion(read("before.json"),after,motion["plan"])
    from end_flange import seats
    bearing=seats(g,top)
    if any(abs(r["length_mm"]-motion["plan"]["post_length_mm"])>.01
           or min(r["margins_mm"])<0. for r in bearing):
        raise RuntimeError(("Tower flange outside P2 post",bearing))
    motion["end_bearings"]=bearing
    print("P19_BEARING_MIN",min(min(r["margins_mm"]) for r in bearing),flush=True)
    save(ev/"verified.json",motion)
    return motion


def reversible_control(sw, g, root, edit_dir):
    """Take an unshifted interference reading without saving the restored or trial edit."""
    import json
    from interference_diff import compare_files, DEFAULT_BASELINE
    from native_edit_audit import _activate, _bind, _verify_dependencies, cad_files
    from wave2_native import TOP, TRUSS1, save
    folder = root/"placement_evidence"/"portal7"
    def read(name):
        return json.loads((folder/name).read_bytes())
    before = cad_files(root)
    spec = read("verified.json")["plan"]
    _verify_dependencies(sw,g,root,TOP)
    plate,t1,top = (_bind(sw,g,root/p) for p in (PLATE,TRUSS1,TOP))
    _activate(sw,g,plate)
    set_mm(g,plate,DRIVER,20.)
    rebuild(sw,g,plate,t1,top,edit_dir,"control")
    ref = inspect(sw,g,root,top,t1,plate,edit_dir,"control")
    verify_motion(ref,read("saved.json"),spec)
    print("UNSHIFTED_INTERFERENCE_START",root.name,flush=True)
    unshifted = g.run_interference(top,root.name+"/unshifted")
    _activate(sw,g,plate)
    set_mm(g,plate,DRIVER,spec["connector_thickness_mm"])
    rebuild(sw,g,plate,t1,top,edit_dir,"linked")
    restored = inspect(sw,g,root,top,t1,plate,edit_dir,"linked")
    verify_motion(ref,restored,spec)
    sw.CloseAllDocuments(True)
    if g._get(sw,"GetDocumentCount") or cad_files(root)!=before:
        raise RuntimeError("Portal control modified saved files")
    path = folder/"before_interference.json"
    save(path,unshifted)
    compare_files(DEFAULT_BASELINE,path,folder/"unshifted_diff.json")
    compare_files(path,folder.parent/"cad_audit.json",folder/"offset_diff.json")
