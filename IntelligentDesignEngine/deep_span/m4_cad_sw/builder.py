"""Bottom-up, one datum per document. Every readback uses a cold OpenDoc6."""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path

from . import mates
from .bundle import write, digest
from .com_driver import (_open, _activate, _save, _rebuild, _units, _bulk_insert,
                         _pose, _body_bounds, _max_bounds_drift, _interferences,
                         sw_transform, SW_DOC_PART, SW_DOC_ASSEMBLY)
from .features import checked, get, inspect_part, material_database, null_dispatch, read_mass, ref
from .hierarchy import require, REF

IDENTITY = [1.,0.,0., 0.,1.,0., 0.,0.,1., 0.,0.,0., 1.,0.,0.,0.]
CONCRETE = [196/255.,198/255.,200/255.,.50,.78,.08,.12,.65,0.]

# RGB and optical coefficients are separate from grade, density and mechanics.
STEEL, SILVER, GUARD, TRACK, AMBER = "929BA4","D4DCE2","A1A9B0","173955","78604A"
JOINT, POLISHED = "707B86","DDE3E7"
SCREEN = [184/255.,201/255.,211/255.,.52,.81,.22,.28,.52,0.]
SERVICE = [102/255.,118/255.,132/255.,.42,.78,.46,.34,.12,0.]
COLORS = {
    STEEL: ("root chord","mid chord","outer chord","vertical web","gravity diagonal",
            "portal leg","base sill","sill end shoe","tower post","tier diagonal",
            "ring rail","ring tie","base tie","landing bearer","tower backing diaphragm",
            "sway X","bottom X","lower tie","truck cheek","side cheek cross plate",
            "truck node gusset","drive_motor_seat","drive_motor_envelope","rail_end_seat"),
    SILVER: ("aluminum checker","alloy adapter","P17 folded tread","checker",
             *[k+" grate "+p for k in ("landing","P16") for p in ("edge","end","cross","bearing")]),
    GUARD: ("hatch safety bar","gate latch","hatch guard","hatch rail","hatch cap",
            "gate hinge stile","gate latch stile","gate toe","hatch toe",
            "ramp handrail","ramp handrail cap","ramp guard support",
            "waist rail","P16 rail","P16 post","P16 return","landing rail","landing return",
            "ladder stile","ladder rung","ladder top tie","cage hoop","cage return","cage strap",
            "toe board","landing toe","landing toe return","P16 toe","ladder tie cap","boarding chain"),
    TRACK: ("HN200 rail",), "315B77": ("running strip",),
    AMBER: ("isolation","insulating sleeve","insulating washer","joist isolation",
            "transition isolation","tower isolation"),
    POLISHED: ("hex nut","bolt head","gate pin","guide pin","axle","machined wheel","guide roller",
               "M20 shank","wheel flange","M12 nut","M12 bolt","flap hinge pin",
               "lock bolt shank","lock bolt head","lock nut"),
    "444C54": ("rail_end_rubber_buffer",),
    JOINT: ("flange rib","bolted splice flange","crossing splice plate","header rib","compact header",
            "hanger sole","bearing block","portal base plate","landing rail seat","knee",
            "anti_derail_hook","wind_lock_clamp","drive_motor_mount","rail_end_buffer_bracket"),
}
OPTICAL = {SILVER:(.48,.82,.77,.43), GUARD:(.45,.81,.59,.37),
           STEEL:(.44,.80,.57,.38), JOINT:(.40,.79,.52,.35),
           TRACK:(.34,.74,.51,.39), AMBER:(.48,.81,.26,.22),
           POLISHED:(.48,.85,.88,.57)}
SHADE = {kind:[*(int(rgb[j:j+2],16)/255. for j in (0,2,4)),
               *OPTICAL.get(rgb,(.43,.81,.47,.33)),0.,0.]
         for rgb,kinds in COLORS.items() for kind in kinds}


def appearance(instance, part):
    if instance.group.startswith("11_"):
        if instance.kind=="sound screen":
            return SCREEN
        if instance.kind=="sound barrier post":
            return SHADE["root chord"]
        if instance.kind in ("suspended duct","duct hanger"):
            return SERVICE
        return CONCRETE
    if part.material_grade=="G10":
        return SHADE["isolation"]
    if part.material_grade in ("6082-T6","6061-T6") and instance.group.startswith("04_"):
        return SHADE["aluminum checker"]
    return SHADE.get(instance.kind,SHADE["root chord"])


def optical_matches(actual, expected):
    # SolidWorks 2018 metallic shaders clamp Ambient/Diffuse (indices 3, 4) to 1.0 on readback.
    return (len(actual)==9 and all(abs(actual[j]-expected[j])<1.e-5 for j in (0,1,2,5,6,7,8)) and
            all(abs(actual[j]-expected[j])<1.e-5 or abs(actual[j]-1.)<1.e-5 for j in (3,4)))


def doubles(data):
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, data)


def close_all(sw):
    sw.CloseAllDocuments(True)
    require(get(sw,"GetDocumentCount")==0, "Documents still loaded in private session")


def insert(driver, doc, bundle, node):
    """Insert once and position via IComponent2::Transform2 before creating constraints."""
    util = checked(get(driver.sw, "GetMathUtility"), "math utility")
    util._FlagAsMethod("CreateTransform")
    anchor = node["anchor"]
    ordered = [anchor]+[key for key in node["parts"]+node["children"] if key != anchor]
    components, occurrence = {}, {}
    for key in ordered:
        i = bundle.instances.get(key)
        raw = sw_transform(i) if i else IDENTITY
        comp = checked(doc.AddComponent5(str(bundle.paths[key]),0,"",False,"",*raw[9:12]),
                       "AddComponent5 "+key)
        if get(comp, "IsFixed"):
            checked(comp.Select4(False, null_dispatch(), False), "select auto-fix")
            get(doc, "UnfixComponent")
            doc.ClearSelection2(True)
        comp.Transform2 = checked(util.CreateTransform(doubles(raw)), "transform "+key)
        if key == anchor:
            checked(comp.Select4(False, null_dispatch(), False), "select datum")
            get(doc, "FixComponent")
            doc.ClearSelection2(True)
        if key == REF or (i and bundle.parts[i.part_key].bom_exclude):
            comp.ExcludeFromBOM = True
        if i:
            comp.MaterialPropertyValues = doubles(appearance(i,bundle.parts[i.part_key]))
        occurrence[key] = str(get(comp,"Name2"))
        components[key] = comp
        if len(components) % 100 == 0:
            driver.log("inserted", count=len(components), assembly=node["name"])
    require(len(set(occurrence.values())) == len(ordered), "non-unique component names")
    records = []
    for key in ordered[1:]:
        source = node["journal_pairs"].get(key)
        if source:
            records.extend(mates.journal(doc, components[source], components[key],
                                        bundle.instances[source], bundle.instances[key]))
        elif key in node["children"]:
            # Span-to-span, rail-to-portal and all module interfaces use three
            # independently read front, top and right datums in common R1 space.
            base = components[anchor] if anchor in node["children"] else doc
            records.extend(mates.datums(doc,base,components[key],
                                        anchor if base is not doc else "$assembly", key))
        else:
            base = node["safety_pairs"].get(key,anchor)
            records.append(mates.lock(doc,components[base],components[key],base,key))
        if len(records) % 50 == 0:
            driver.log("mated", count=len(records), assembly=node["name"])
    return occurrence, records


def pose(comp, inst, fixed, *, owner_fixed=None):
    if inst is not None:
        return _pose(comp, inst, fixed, owner_fixed=owner_fixed)
    observed = bool(get(comp,"IsFixed")) if owner_fixed is None else owner_fixed
    raw = list(get(get(comp,"Transform2"),"ArrayData"))
    rotation = max(abs(raw[j]-IDENTITY[j]) for j in (*range(9),12))
    drift = math.dist(raw[9:12], (0.,0.,0.))*1000
    require(all(map(math.isfinite,raw)) and rotation < 1.e-7 and drift<.001 and
            observed==fixed, f"Invalid child pose {get(comp,'Name2')}: {raw}")
    return raw, rotation, drift


def direct(doc, bundle, node, creation):
    ids = {v:k for k,v in creation["occurrence"].items()}
    require(set(ids.values())==set(node["parts"]+node["children"]), "direct ownership changed")
    rows = {}
    for comp in doc.GetComponents(True):
        key = ids[str(get(comp,"Name2"))]
        require(key not in rows and not get(comp,"IsSuppressed"), "duplicate or suppressed "+key)
        require(Path(get(comp,"GetPathName")).resolve()==bundle.paths[key], "external reference "+key)
        fixed = bool(get(comp,"IsFixed"))
        constrained = int(get(comp,"GetConstrainedStatus"))
        inst = bundle.instances.get(key)
        raw, rot, drift = pose(comp, inst, key==node["anchor"])
        optical = None
        if inst:
            optical = list(get(comp,"MaterialPropertyValues") or ())
            expected = appearance(inst,bundle.parts[inst.part_key])
            require(optical_matches(optical,expected),
                    "appearance readback "+key+" "+str(optical))
        excluded = bool(get(comp,"ExcludeFromBOM"))
        require(excluded == (key==REF or node["name"]==REF), "Unexpected BOM exclusion "+key)
        rows[key] = dict(fixed=fixed, constraint_status=constrained, excluded=excluded,
                         optical=optical, rotation_delta=rot, translation_mm=drift, transform=raw)
    require(set(rows)==set(ids.values()) and sum(v["fixed"] for v in rows.values())==1,
            "missing component or extra fixed datum")
    bad = {k:v["constraint_status"] for k,v in rows.items()
           if v["constraint_status"]!=mates.FULLY_CONSTRAINED}
    require(not bad, f"Constraint status {list(bad.items())[:8]}")
    features = mates.actual_mates(doc,creation["records"],creation["occurrence"])
    return dict(components=rows, fixed_count=sum(v["fixed"] for v in rows.values()),
                fully_constrained=len(rows), features=features, mate_count=len(features),
                mate_types=dict(Counter(f["type"] for f in features)))


def properties(bundle, node):
    from .manufacturing import assembly_properties
    def descendants(n):
        for key in n["parts"]:
            yield bundle.parts[bundle.instances[key].part_key]
        for child in n["children"]:
            if child != REF:
                yield from descendants(bundle.by_name[child])
    m = bundle.reference if node["name"]==REF else bundle.model
    values = m.custom_properties_map()
    values.update(assembly_properties(node["name"],list(descendants(node)),node["name"]==REF))
    return dict(values, module=node["name"], datum=node["anchor"],
                r2_package_sha256=bundle.package["sha256"])


def create(driver, bundle, node):
    name = node["name"]
    path = bundle.paths[name]
    sw = driver.sw
    require(not path.exists(), "Will not replace "+str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    require(get(sw,"GetDocumentCount")==0, "New assembly needs a clean session")
    driver.log("new_assembly", name=name, parts=len(node["parts"]), children=node["children"])
    doc = checked(sw.NewDocument(driver.templates[SW_DOC_ASSEMBLY],0,0.,0.), "new assembly")
    _units(doc, True)
    open_masks = {}
    preload = list(dict.fromkeys(bundle.paths[k] for k in node["parts"]+node["children"]))
    try:
        sw.DocumentVisible(False,SW_DOC_PART)
        sw.DocumentVisible(False,SW_DOC_ASSEMBLY)
        for item in preload:
            child, warning = _open(sw,item,SW_DOC_PART if item.suffix==".SLDPRT" else SW_DOC_ASSEMBLY)
            if warning:
                open_masks[item.name] = warning
            del child
    finally:
        sw.DocumentVisible(True,SW_DOC_ASSEMBLY)
        sw.DocumentVisible(True,SW_DOC_PART)
    doc = _activate(sw,doc)
    with _bulk_insert(doc):
        occurrence, records = insert(driver,doc,bundle,node)
    driver._set_custom_properties(doc,properties(bundle,node))
    driver.log("rebuilding", name=name, add_mate5=len(records))
    audit = _rebuild(doc)
    creation = dict(occurrence=occurrence, records=records, rebuild=audit,
                    preload_warnings=open_masks, engineering_release=False)
    direct(doc,bundle,node,creation)
    get(doc,"ViewZoomtofit2")
    driver.log("assembly_save", name=name)
    saved = _save(doc,path)
    creation["save"] = saved
    # Rebuild by the final file name, so native references and mate caches are
    # serialized after SaveAs has replaced the provisional assembly title.
    creation["post_save_rebuild"] = _rebuild(doc)
    get(doc,"SetSaveFlag")
    errors,warnings = ref(),ref()
    ok = doc.Save3(1,errors,warnings)
    require(ok and not errors.value and not warnings.value,"final assembly save "+name)
    creation["final_save"] = dict(errors=errors.value,warnings=warnings.value,
                                  needs_rebuild=get(get(doc,"Extension"),"NeedsRebuild2"))
    creation["sha256"] = digest(path)
    write(bundle.folder/"creation"/(name+".json"),creation,True)
    close_all(sw)
    return creation


def validate_caps(doc, part, *, include_square=False):
    """Inspect the true analytic faces at ALL contour vertices, including inner loops."""
    if not include_square and not any(part.miter_slopes+part.miter_slopes_y):
        return []
    body, = doc.GetBodies2(0, False)
    faces = []
    for face in get(body,"GetFaces"):
        surface = get(face,"GetSurface")
        if surface is None or not get(surface,"IsPlane"):
            continue
        params = list(get(surface,"PlaneParams"))
        if abs(params[2])>1.e-6:
            faces.append((params[:3],[1000*x for x in params[3:]]))
    ends = []
    for k,(sx,sy) in enumerate(zip(part.miter_slopes,part.miter_slopes_y)):
        z = (k-.5)*part.extrusion_mm
        pts = [(x,y,z+sx*x+sy*y) for loop in part.contours_mm for x,y in loop]
        def residual(plane):
            normal, p = plane
            return max(abs(sum((x-y)*v for x,y,v in zip(q,p,normal))) for q in pts)
        plane = min(faces,key=residual)
        err = residual(plane)
        require(err<.001,f"R1 end plane {part.part_key}/{k}, residual {err} mm")
        ends.append(dict(normal=plane[0],point_mm=plane[1],vertices=len(pts),max_error_mm=err))
    return ends


def inspect_template(driver, comp, part):
    doc = checked(get(comp,"GetModelDoc2"), "loaded part "+part.part_key)
    _units(doc)
    expected = part.custom_properties_map()
    props = driver._read_custom_properties(doc, tuple(expected))
    require(props==expected,
            "part signature changed "+part.part_key)
    values = inspect_part(doc, part)
    values.update(path=part.part_path, part_sha256=part.part_sha256, net_mm3=part.volume_mm3, properties=props,
                  relative_error=abs(values["volume_mm3"]/part.volume_mm3-1.),
                  end_planes=validate_caps(doc,part))
    return values


def resolved(bundle, name, creation):
    """Map full occurrence paths through each saved local assembly."""
    from .bundle import read
    result = {}
    def visit(parent, prefix, data):
        for key, instance in data["occurrence"].items():
            path = prefix+instance
            require(path not in result,"non-unique path "+path)
            result[path] = (key, key==bundle.by_name[parent]["anchor"],parent)
            if key in bundle.by_name:
                child = read(bundle.folder/"creation"/(key+".json"))
                visit(key,path+"/",child)
    visit(name,"",creation)
    return result


def owner_flags(comp, full, owner, bundle, cache):
    """IsFixed is scoped to a document. Query direct children of the loaded owner itself."""
    if owner not in cache:
        parent = checked(get(comp,"GetParent"),"missing assembly context "+full)
        local = checked(get(parent,"GetModelDoc2"),"unresolved parent "+full)
        require(Path(get(local,"GetPathName")).resolve()==bundle.paths[owner], "foreign parent "+full)
        saved = bundle.load(owner,bundle.paths[owner])["evidence"]
        mapping = {v:k for k,v in saved["creation"]["occurrence"].items()}
        flags = {}
        for item in local.GetComponents(True):
            short = str(get(item,"Name2"))
            k = mapping[short]
            fixed = bool(get(item,"IsFixed"))
            require(short not in flags and fixed==saved["components"][k]["fixed"] and
                    fixed==(k==bundle.by_name[owner]["anchor"]) and
                    Path(get(item,"GetPathName")).resolve()==bundle.paths[k],
                    "owner fixed flag or reference changed "+owner+"/"+short)
            flags[short] = fixed
        require(set(flags)==set(mapping) and sum(flags.values())==1,"owner datum "+owner)
        cache[owner] = flags
    return cache[owner][full.rsplit("/",1)[-1]]


def leaves(driver, doc, bundle, name, creation, seen=None):
    expected = resolved(bundle,name,creation)
    seen = {} if seen is None else seen
    rows, aliases, templates, flags = {}, {}, {}, {}
    for index, comp in enumerate(doc.GetComponents(False),1):
        full = str(get(comp,"Name2"))
        key, fixed, owner = expected.pop(full)
        require(Path(get(comp,"GetPathName")).resolve()==bundle.paths[key], "unresolved "+full)
        context = bool(get(comp,"IsFixed"))
        local = context if owner==name else owner_flags(comp,full,owner,bundle,flags)
        require(local==fixed, "wrong datum in owning document "+full)
        if key not in bundle.instances:
            pose(comp,None,fixed,owner_fixed=local)
            continue
        inst = bundle.instances[key]
        raw, rot, drift = pose(comp,inst,fixed,owner_fixed=local)
        bounds = _body_bounds(comp,raw)
        extent = _max_bounds_drift(inst.world_bounds_mm,bounds)
        require(extent<=.05,f"Extreme point drift {key} {extent} mm: {bounds} / {inst.world_bounds_mm}")
        require(key not in rows and not get(comp,"IsSuppressed"), "missing/extra "+full)
        part = bundle.parts[inst.part_key]
        if part.part_key not in seen:
            seen[part.part_key] = inspect_template(driver,comp,part)
        templates[part.part_key] = seen[part.part_key]
        aliases[full] = key
        rows[key] = dict(component=full,kind=inst.kind,part=part.part_key,owner=inst.group,
                         document=owner,owner_fixed=local,root_context_fixed=context,
                         transform=raw, rotation_delta=rot, translation_mm=drift,
                         box_mm=bounds, extent_error_mm=extent)
        if index%250==0:
            driver.log("leaf_readback",index=index,name=name)
    require(not expected, "omitted component "+str(list(expected)[:2]))
    return rows,aliases,templates


def classify(hits,aliases,reference_ids):
    totals = {"vehicle":0., "vehicle_bridge":0., "reference_reference":0.}
    classified = []
    for hit in hits:
        ids = [aliases[n] for n in hit["pair"]]
        group = tuple(totals)[sum(k in reference_ids for k in ids)]
        classified.append(dict(hit,ids=ids,group=group))
        totals[group] += hit["volume_mm3"]
    return dict(treat_subassemblies_as_components=False,ignore_hidden_bodies=False,
                treat_coincidence_as_interference=False,all_pairs=classified,volume_mm3=totals)


def rail_contacts(rows):
    def by_kind(kind):
        return {k:v["box_mm"] for k,v in rows.items() if v["kind"]==kind}
    def x(box):
        return (box[0][0]+box[1][0])/2
    wheels, strips, rails = (by_kind(k) for k in ("machined wheel","running strip","HN200 rail"))
    soles,concrete=by_kind("hanger sole"),by_kind("concrete")
    require(len(wheels)>0 and len(rails)*2==len(strips) and len(soles)==3*len(rails)
            and len(concrete)==1,"missing running surfaces")
    soffit, = concrete.values()
    require(abs(soffit[1][2]-soffit[0][2]-3700.)<.01,"bridge reference extrusion")
    result = []
    for rail,bounds in rails.items():
        plates=[(k,b) for k,b in soles.items() if abs(x(b)-x(bounds))<.01]
        require(len(plates)==3 and abs(bounds[1][1]-bounds[0][1]-200.)<.01
                and all(abs(p[0][1]-bounds[1][1])<.01 and abs(soffit[0][1]-p[1][1])<.01
                        for _,p in plates),"unseated hanger "+rail)
        track = [(k,b) for k,b in strips.items() if abs(x(b)-x(bounds))<50.]
        require(len(track)==2 and abs(sum(x(b) for _,b in track)/2-x(bounds))<.01,
                "asymmetric running strips "+rail)
        for strip,t in track:
            require(abs(t[0][1]-(bounds[0][1]+8.))<.01,"strip to HN200 gap "+strip)
            group = [(k,w) for k,w in wheels.items() if abs(x(w)-x(t))<.01]
            require(group, "no wheel on strip "+strip)
            for wheel,w in group:
                gap = w[0][1]-t[1][1]
                require(abs(gap)<.01 and t[0][2]<=w[0][2]<w[1][2]<=t[1][2],"off rail "+wheel)
                result.append(dict(wheel=wheel,strip=strip,rail=rail,gap_mm=gap,
                                   transverse_offset_mm=x(w)-x(t),rail_x_mm=x(bounds),surface_y_mm=t[1][1],
                                   hangers=sorted(k for k,_ in plates),soffit_y_mm=soffit[0][1]))
    require(Counter(r["wheel"] for r in result)==Counter(wheels.keys()), "unpaired wheel")
    return sorted(result,key=lambda r:r["wheel"])


def interference(driver, doc, bundle, name, aliases):
    doc.ClearSelection2(True)
    driver.log("interference_start",name=name,count=len(aliases))
    hits = _interferences(doc)
    refs = {i.instance_id for i in bundle.reference.instances} if bundle.reference else set()
    proof = classify(hits,aliases,refs)
    volumes = proof["volume_mm3"]
    driver.log("interference",name=name,pairs=len(hits),**volumes)
    if name=="INTERFERENCE_CONTROL":
        require(len(hits)==1 and abs(volumes["vehicle"]-8000)<.01,"positive control")
    else:
        if any(volumes.values()) or hits:
            write(bundle.folder/"diagnostics"/(name+"_interferences.json"), proof)
        require(volumes["vehicle"]==volumes["vehicle_bridge"]==volumes["reference_reference"]==0. and not hits,
                f"{name} interference {volumes}, {hits[:2]}")
    return proof


def build_parts(driver, bundle, keys):
    from . import part_cache
    database = material_database(bundle.root)
    driver.register_material(database)
    context = part_cache.cache_context(database,driver.templates[SW_DOC_PART])
    hits = built = resumed = 0
    for key in sorted(keys):
        spec = bundle.parts[key]
        path = Path(spec.part_path)
        if path.exists():
            existing = bundle.load(key,path)["evidence"]
            require(existing["cache"]["key"]==part_cache.cache_key(spec,context),
                    "part factory or material changed "+key)
            resumed+=1
            continue
        hit = part_cache.restore(spec,context,path)
        if hit:
            detail = part_cache.read_restored(driver,spec,path,hit)
            hits+=1
        else:
            driver.build_part(spec,path)
            detail = driver.details["parts"][key]
            detail["cache"] = part_cache.store(spec,context,path,detail)
            built+=1
        bundle.seal(key,path,dict(detail, part_sha256=spec.part_sha256,engineering_release=False))
    driver.log("parts_ready", requested=len(keys), built=built,cache_hits=hits,resumed=resumed)


def build_module(driver, bundle, node, probe=False):
    from .bundle import read
    name = node["name"]
    path = bundle.paths[name]
    if bundle.receipt(name).exists():
        return bundle.load(name,path)
    for child in node["children"]:
        bundle.load(child,bundle.paths[child])
    if not path.exists():
        creation = create(driver,bundle,node)
    else:
        creation = read(bundle.folder/"creation"/(name+".json"))
    result = readback(driver,bundle,node,creation,probe=probe)
    return bundle.seal(name,path,result)


def readback(driver, bundle, node, creation, *, probe=False):
    name, sw = node["name"], driver.sw
    path = bundle.paths[name]
    require(get(sw,"GetDocumentCount")==0 and creation["sha256"]==digest(path),
            "cold reopen requires no cached documents and an unchanged file")
    driver.log("reopen",name=name)
    sw.CommandInProgress = False
    try:
        opened, warning = _open(sw,path,SW_DOC_ASSEMBLY)
        doc = _activate(sw,opened)
    finally:
        sw.CommandInProgress = True
    initial_status = get(get(doc,"Extension"),"NeedsRebuild2")
    _units(doc)
    audit = _rebuild(doc)
    attrs = properties(bundle,node)
    props = driver._read_custom_properties(doc,tuple(attrs))
    require(props==attrs, "missing assembly properties "+str(set(attrs.items())-set(props.items())))
    proof = direct(doc,bundle,node,creation)
    proof.update(name=name, anchor=node["anchor"], children=node["children"],
                 reopened_from_disk=True, force_rebuild3=True, rebuild=audit,
                 rebuild_error_count=audit["error_count"],rebuild_warning_count=audit["warning_count"],
                 open_warning_mask=warning, properties=props, creation=creation,
                 engineering_release=False)
    # Every occurrence is measured in root space. Also exercise the pilot module
    # in isolation before authorizing any further production module.
    if probe or name in (bundle.model.design_id,bundle.scene,REF):
        rows,aliases,templates = leaves(driver,doc,bundle,name,creation)
        proof.update(leaves=rows,templates=templates,physical=read_mass(doc))
        proof["interference"] = interference(driver,doc,bundle,name,aliases)
        if name == bundle.scene:
            require(set(rows)==set(bundle.instances),"scene inventory mismatch")
            proof["contacts"] = rail_contacts(rows)
        elif name == bundle.model.design_id:
            require(set(rows)=={i.instance_id for i in bundle.model.instances},"pure inventory mismatch")
            require(abs(proof["physical"]["mass_kg"]/bundle.model.expected_mass_kg-1.)<1.e-4,
                    "net mass mismatch "+str(proof["physical"]))
    proof["needs_rebuild_before"] = initial_status
    proof["needs_rebuild_after"] = get(get(doc,"Extension"),"NeedsRebuild2")
    require(proof["needs_rebuild_after"]==0,"outstanding regeneration "+name)
    driver.log("audited",name=name,fixed=proof["fixed_count"],mates=proof["mate_count"],
               warnings=warning, types=proof["mate_types"])
    close_all(sw)
    return proof
