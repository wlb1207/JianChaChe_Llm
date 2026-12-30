"""Capture the native graphics viewport. No model reconstruction or mock rendering."""
from pathlib import Path

from .schema import DEFAULT_EXPORTS_DIR, cad_path
from .features import checked, get, null_dispatch


def detail_instance(manifest):
    priorities = ("bolted splice flange", "portal stay", "matched flange", "compact header")
    candidates = [inst for inst in manifest.instances if inst.kind in priorities]
    if not candidates:
        raise ValueError("No joint available for close-up")
    return min(candidates, key=lambda i: (priorities.index(i.kind), -i.world_origin_mm[2],
                                          abs(i.world_origin_mm[0]), -i.world_origin_mm[1]))


def capture_views(sw, doc, manifest, log):
    folder = cad_path(Path(manifest.step_export_file).parent / "screenshots", DEFAULT_EXPORTS_DIR)
    folder.mkdir(exist_ok=True)
    old = {key: sw.GetUserPreferenceIntegerValue(key) for key in (305, 99)}
    state, width, height = sw.FrameState, sw.FrameWidth, sw.FrameHeight
    views = {}
    try:
        sw.SetUserPreferenceIntegerValue(305, 0)
        sw.SetUserPreferenceIntegerValue(99, 0xFAF9F6)
        sw.FrameState = 0
        sw.FrameWidth, sw.FrameHeight = 2816, 1650
        view = checked(get(doc, "ActiveView"), "graphics view")
        view.FrameState = 1
        view.EnableGraphicsUpdate = True
        view.DisplayMode = 5
        doc.SetUserPreferenceToggle(198, True)
        for name, orient in (("iso", 7), ("front", 1), ("detail", 7)):
            log("capture", view=name)
            doc.ClearSelection2(True)
            doc.ShowNamedView2("", orient)
            get(doc, "ViewZoomtofit2")
            selected = None
            if name == "detail":
                target = detail_instance(manifest)
                comp = checked(doc.GetComponentByName(target.component_name), "joint component")
                checked(comp.Select4(False, null_dispatch(), False), "joint focus")
                get(doc, "ViewZoomToSelection")
                doc.ClearSelection2(True)
                view.ZoomByFactor(.55)
                selected = target.instance_id
            get(doc, "GraphicsRedraw2")
            log("viewport", frame=[view.FrameWidth, view.FrameHeight],
                box=list(get(view, "GetVisibleBox")), transform=list(get(get(view, "Transform"), "ArrayData")))
            path = cad_path(folder / f"{manifest.design_id}_{name}.bmp", DEFAULT_EXPORTS_DIR, ".bmp")
            checked(doc.SaveBMP(str(path), 2400, 1400), f"SaveBMP {name}")
            if not path.is_file() or path.stat().st_size < 4096:
                raise RuntimeError(f"Missing viewport capture {path}")
            views[name] = {"bmp": str(path), "focus_instance_id": selected}
        return views
    finally:
        for key in reversed(old):
            sw.SetUserPreferenceIntegerValue(key, old[key])
        sw.FrameWidth, sw.FrameHeight, sw.FrameState = width, height, state


# All coordinates for details are derived from the cut list in the rail frame.
R2_VIEWS = ("01_pure_iso", "02_pure_front", "03_bridge_iso", "04_bridge_front",
            "05_closeup_chord_elbow_flange", "06_closeup_ramp_tower_doorway",
            "07_closeup_web_miter_node", "08_closeup_bottom_bracing_seat",
            "09_closeup_portal_bogie", "10_closeup_tower_ladder_hatch")


SCENE_VIEWS = (R2_VIEWS[2], R2_VIEWS[3], R2_VIEWS[8])


def tower_extremes(parts):
    """Include the outer guard caps above the shorter hatch gate."""
    kinds = {"ladder top tie", "hatch safety bar", "sill end shoe", "base sill",
             "landing grate cross", "P16 grate cross", "sill end cap", "hatch guard",
             "hatch cap", "hatch rail", "P16 post", "P16 post cap", "P16 rail",
             "P16 return", "tower post", "landing toe"}
    return [i for i in parts if i.world_origin_mm[0]>0. and i.kind in kinds]


def detail_plan(model):
    from itertools import product

    stations = model.preflight_summary["source_details"]["transport"]["joint_stations_mm"]
    parts = model.instances
    def choose(kind, priority, valid=lambda p:True):
        return min((i for i in parts if i.kind==kind and valid(i.world_origin_mm)),
                   key=lambda i:priority(i.world_origin_mm))
    def flange(n):
        return choose("bolted splice flange",lambda p:(abs(p[0]-stations[n]),-p[1],-p[2]),
                      lambda p:p[2]>0)
    # On the visible truss, pick the crossing closest to the left support
    # in the first horizontal segment. Include the cut seats below the plate.
    rail = model.preflight_summary["source_details"]["rails_mm"][0]
    web = choose("crossing splice plate", lambda p:abs(p[0]-rail),
                 lambda p:p[2]>500. and stations[1]<p[0]<stations[2])
    deep_plate = web.world_bounds_mm[1][1]-web.world_bounds_mm[0][1] > 350.
    bottom = choose("bottom X",lambda p:abs(p[0]),lambda p:p[1]<-2500 and p[2]>0)
    bogie = choose("machined wheel",lambda p:(p[0],-p[2]), lambda p:p[2]>0)
    gate = choose("hatch safety bar",lambda p:-p[0])
    bogie_center = [rail, bogie.world_origin_mm[1], bogie.world_origin_mm[2]]
    # Frame both flange levels at the left entrance, then the entire height
    # between the sill and the ladder top on the right, using the real cuts.
    doorway = [i for i in parts if i.kind=="bolted splice flange"
               and abs(i.world_origin_mm[0]-stations[0])<60.]
    tower = tower_extremes(parts)

    def framing(pieces, eye, aspect):
        axes = orientation(eye)
        coords = [p for i in pieces for p in product(*zip(*i.world_bounds_mm))]
        center = [(min(d)+max(d))*.5 for d in zip(*coords)]
        # A ramp and a guard have different overhangs. Recenter in the
        # camera plane using the extreme projected corners on each axis.
        extents = []
        for axis in axes[:2]:
            dots = [sum((x-y)*z for x,y,z in zip(p,center,axis)) for p in coords]
            shift = .5*(min(dots)+max(dots))
            center = [x+shift*z for x,z in zip(center,axis)]
            extents.append(max(dots)-min(dots))
        height = max(extents[1],extents[0]/aspect)/.90
        return center, height

    def camera(row,eye,height,offset=(0.,0.,0.),center=None,output=(2880,1728)):
        return dict(focus=row.instance_id,kind=row.kind,eye=list(eye),height_mm=height,
                    output_px=list(output),center_mm=center or
                    [x+d for x,d in zip(row.world_origin_mm,offset)])

    door_eye, tower_eye = (-.60,.34,1.), (.55,.53,1.)
    door_center, door_height = framing(doorway,door_eye,5./3.)
    tower_center, tower_height = framing(tower,tower_eye,.72)
    views = [
        camera(flange(1), (.56,.32,1.), 575.),
        camera(flange(0), door_eye, door_height, center=door_center),
        camera(web, (.26,.13,1.), 1680., (0.,-365. if deep_plate else -425.,0.)),
        # Clear the near bottom chord while looking across the tie and its seat.
        camera(bottom, (.72,-.48,1.), 1440., (190.,0.,-180.)),
        # Keep both wheels visible and separate the front hanger sole
        # from the far cheek in projection over the entire 2640 mm depth.
        camera(bogie, (0.,.0075,1.), 352., center=bogie_center),
        camera(gate, tower_eye, tower_height, center=tower_center, output=(2304,3200))]
    return dict(zip(R2_VIEWS[4:],views))


def orientation(eye):
    import math
    def unit(vec):
        return tuple(x/math.hypot(*vec) for x in vec)
    ez = unit(eye)
    ex = unit((ez[2],0.,-ez[0]))
    ey = (ez[1]*ex[2],ez[2]*ex[0]-ez[0]*ex[2],-ez[1]*ex[0])
    return ex,ey,ez


def projected_bounds(instances,axes):
    """Conservative world extrema mapped to the two model-view axes, in metres."""
    bounds=[]
    for axis in axes[:2]:
        low=min(sum(min(a*d,b*d) for a,b,d in zip(*i.world_bounds_mm,axis)) for i in instances)
        high=max(sum(max(a*d,b*d) for a,b,d in zip(*i.world_bounds_mm,axis)) for i in instances)
        bounds.append(((high+low)/2000., (high-low)/1000.))
    return bounds


def focus_region(sw,doc,view,detail,instances,iso=False):
    """v26 ViewZoomTo2 uses view-space metres. Verify the result with the screen transform."""
    from .builder import doubles
    from .hierarchy import require
    eye = detail["eye"] if detail else ((1.,1.,1.) if iso else (0.,0.,1.))
    axes = orientation(eye)
    if detail:
        rotation = [v[j] for j in range(3) for v in axes]
        math_api = get(sw,"GetMathUtility")
        math_api._FlagAsMethod("CreateTransform")
        view.Orientation3 = math_api.CreateTransform(doubles(rotation+[0.,0.,0.,1.,0.,0.,0.]))
        get(doc,"ViewZoomtofit2")
        x,y,z = [sum(c*d for c,d in zip(detail["center_mm"],axis))/1000. for axis in axes]
        height = detail["height_mm"]/1000.
        portrait = detail["output_px"][0] < detail["output_px"][1]
    else:
        (x,dx),(y,dy) = projected_bounds(instances,axes)
        z,portrait = 0.,False
        # Ramp bounding boxes enclose empty space below the inclined trusses.
        if iso:
            y += dy*.052
        height = max(dx*.60, dy)/(.998 if iso else .927)
    left,top,right,bottom = get(view,"GetVisibleBox")
    h = float(bottom-top)
    # SaveBMP uses the complete graphics surface, while zoom uses the window
    # beside the feature tree. Project the requested centre after every zoom.
    target = (right*.50-3.5, h*.5)
    # v26 SaveBMP maps the portrait canvas through the landscape graphics
    # surface. Scale by the measured visible height, including on a desktop
    # that caps FrameHeight. A constant pixel count crops both tower ends.
    target_scale = h*(1.75 if portrait else 1.)/height
    cx,cy=x,y
    region=h/target_scale
    for _ in range(3):
        doc.ViewZoomTo2(cx-region*.53,cy-.5*region,z,cx+region*.53,cy+.5*region,z)
        tr = list(get(get(view,"Transform"),"ArrayData"))
        scale = tr[12]
        dx,dy = (tr[9]+x*scale-target[0],tr[10]-y*scale-target[1])
        if max(abs(dx),abs(dy))<.25 and abs(scale/target_scale-1)<.001:
            break
        cx+=dx/scale
        cy-=dy/scale
        region*=scale/target_scale
    require(max(abs(dx),abs(dy))<1. and abs(scale/target_scale-1)<.002, "unverified camera centre")
    return dict(view_xyz_m=[x,y,z],device_delta_px=[dx,dy],pixels_per_m=scale,field_height_m=height)


def render_set(driver,doc,b,keys):
    from .hierarchy import require
    sw = driver.sw
    folder = b.folder/"screenshots"
    folder.mkdir(exist_ok=True)
    old = {key:sw.GetUserPreferenceIntegerValue(key) for key in (305,99)}
    state,width,height = sw.FrameState,sw.FrameWidth,sw.FrameHeight
    plan = detail_plan(b.model) if b.reference else {}
    results = {}
    try:
        sw.SetUserPreferenceIntegerValue(305,0)
        sw.SetUserPreferenceIntegerValue(99,0xFAF9F6)
        sw.FrameState = 0
        sw.FrameWidth,sw.FrameHeight = 3136,1900
        view = checked(get(doc,"ActiveView"),"graphics view")
        view.FrameState = 1
        view.EnableGraphicsUpdate = True
        doc.SetUserPreferenceToggle(198,True)
        for name in keys:
            driver.log("capture",name=name)
            w,h = plan[name]["output_px"] if name in plan else (3840,2304)
            sw.FrameWidth,sw.FrameHeight = (2560,3372) if w<h else (3136,1900)
            doc.ClearSelection2(True)
            doc.ShowNamedView2("",7 if name.endswith("_iso") else 1)
            view.DisplayMode = 5
            get(doc,"ViewZoomtofit2")
            instances = list(b.instances.values()) if name in SCENE_VIEWS else b.model.instances
            framing=focus_region(sw,doc,view,plan.get(name),instances,name.endswith("_iso"))
            get(doc,"GraphicsRedraw2")
            require(int(get(view,"DisplayMode"))==5,"Shaded with edges required")
            path = cad_path(folder/f"{b.model.design_id}_{name}.bmp",DEFAULT_EXPORTS_DIR,".bmp")
            stage = cad_path(folder/("frame_"+name+".bmp"),DEFAULT_EXPORTS_DIR,".bmp")
            checked(doc.SaveBMP(str(stage),w,h),"SaveBMP "+name)
            require(stage.exists() and stage.stat().st_size>4096,"blank frame")
            stage.replace(path)
            results[name] = dict(bmp=str(path),focus=plan.get(name),framing=framing,source=str(get(doc,"GetPathName")),
                                 mode=5,background=0xFAF9F6,frame=[view.FrameWidth,view.FrameHeight],
                                 box=list(get(view,"GetVisibleBox")),
                                 transform=list(get(get(view,"Transform"),"ArrayData")),
                                 scale=float(get(view,"Scale2")),engineering_release=False)
    finally:
        for key in reversed(old):
            sw.SetUserPreferenceIntegerValue(key,old[key])
        sw.FrameWidth,sw.FrameHeight,sw.FrameState = width,height,state
    return results


def deliver(driver,b,stage):
    """Render the two cold-reopened native documents and export the pure assembly only."""
    from .builder import close_all, material_database
    from .bundle import write, read, digest
    from .com_driver import _activate, _open, _rebuild, SW_DOC_ASSEMBLY
    from .hierarchy import require
    driver.register_material(material_database(b.root))
    jobs = [(b.model.design_id, tuple(k for k in R2_VIEWS if k not in SCENE_VIEWS))]
    if stage=="views" and b.reference:
        jobs.append((b.scene, SCENE_VIEWS))
    results = {}
    for name,views in jobs:
        target = b.paths[name]
        receipt = b.load(name,target)
        doc,mask = _open(driver.sw,target,SW_DOC_ASSEMBLY)
        _activate(driver.sw,doc)
        audit = _rebuild(doc)
        if stage=="step":
            if b.reference:
                from .planes import capture
                capture(driver,doc,b,receipt)
            path = Path(b.model.step_export_file)
            if path.exists():
                record = read(b.folder/"step.json")
                require(record["sha256"]==digest(path) and record["source"]==receipt["sha256"],
                        "changed STEP")
            else:
                info = driver.export_step(target,path)
                write(b.folder/"step.json",dict(save=info,sha256=digest(path),source=receipt["sha256"],
                                                engineering_release=False),True)
        else:
            captured = render_set(driver,doc,b,views)
            for entry in captured.values():
                entry.update(source_sha256=receipt["sha256"],rebuild=audit,open_mask=mask)
            results.update(captured)
            write(b.folder/"captures.json",results)
        close_all(driver.sw)
