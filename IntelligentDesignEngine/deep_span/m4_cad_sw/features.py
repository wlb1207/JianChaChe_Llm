"""Feature-level SolidWorks 2018 operations in SI, driven solely by the sealed part spec."""
from __future__ import annotations

from contextlib import contextmanager
import math
from pathlib import Path

from .schema import DEFAULT_MODELS_DIR, MATERIALS, SwPartSpec, cad_path


def get(obj, name):
    # A returned IDispatch is itself callable in pywin32. Invoking its default member loses it.
    value = getattr(obj, name)
    return value() if callable(value) and not hasattr(value, "_oleobj_") else value


def ref(kind=3, value=0):
    from win32com.client import VARIANT
    import pythoncom
    return VARIANT(pythoncom.VT_BYREF | kind, value)


def null_dispatch():
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_DISPATCH, None)


def checked(value, context):
    if value is None or value is False:
        raise RuntimeError(f"SolidWorks failed: {context}")
    return value


# E, Poisson ratio, tensile strength and yield/proof limit in SI. Structural
# values share the mechanics registry. The two brittle grades carry explicit
# equivalent limits, never a steel yield criterion or a release certificate.
GRADE_DATA = {
    "Q355B":     (206e9,.28,470e6,355e6,"SteelPlainCarbon","89949D"),
    "Q460C":     (206e9,.28,550e6,460e6,"satinfinishstainlesssteel","77848F"),
    "6082-T6":   (70e9,.33,310e6,260e6,"brushedaluminum","D2D9DF"),
    "6061-T6":   (69e9,.33,260e6,240e6,"satinfinishaluminum","C3CDD3"),
    "304_SS":    (193e9,.30,515e6,205e6,"PolishedSteel","A8B4C0"),
    "G10":       (20e9,.20,276e6,200e6,"GlassFibre","E18A23"),
    "EPDM":      (6.1e6,.49,10e6,5e6,"Rubber","606870"),
    "reference": (33e9,.20,2.9e6,2e6,"concrete","C4C6C8"),
}

def material_database(directory: Path):
    target = cad_path(directory / "structural_grades.sldmat", DEFAULT_MODELS_DIR, ".sldmat")
    if set(MATERIALS)!=set(GRADE_DATA):
        raise ValueError("Incomplete structural grade registry")
    rows = ['<?xml version="1.0" encoding="utf-16"?>',
            '<mstns:materials xmlns:mstns="http://www.solidworks.com/sldmaterials" '
            'xmlns:msdata="urn:schemas-microsoft-com:xml-msdata" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:sldcolorswatch="http://www.solidworks.com/sldcolorswatch" version="2008.03">',
            '<curves id="curve0"><point x="1" y="1"/><point x="2" y="1"/><point x="3" y="1"/></curves>',
            '<classification name="Structural grades">']
    for idx, (grade, density) in enumerate(MATERIALS.items()):
        ex,nu,ultimate,proof,shader,color = GRADE_DATA[grade]
        gloss = (.68,.42) if grade in ("6082-T6","6061-T6","304_SS") else (.49,.34)
        desc = grade
        if grade=="EPDM":
            desc = "EPDM buffer, density only. No strength or stiffness qualification"
            gloss = (.20,.18)
        elif grade=="G10":
            desc = "G10 isotropic equivalent. SIGYLD is a registry limit"
            gloss = (.24,.22)
        elif grade=="reference":
            desc = "C30/37 reference only. SIGYLD is the lower tensile fractile"
            gloss = (.08,.12)
        rows += [f'<material name="{grade}" matid="{5001+idx}" description="{desc}" envdata="0">',
                 '<physicalproperties>',
                 f'<EX displayname="Elastic modulus" value="{ex:.12g}"/>',
                 f'<NUXY displayname="Poisson ratio" value="{nu:.12g}"/>',
                 f'<DENS displayname="Mass density" value="{density}"/>',
                 f'<SIGXT displayname="Tensile strength" value="{ultimate:.12g}"/>',
                 f'<SIGYLD displayname="Yield or equivalent limit" value="{proof:.12g}"/>',
                 '</physicalproperties>',
                 f'<shaders><cgshader2 name="{shader}"/></shaders>',
                 f'<swatchcolor RGB="{color}">',
                 f'<sldcolorswatch:Optical Ambient="0.43" Transparency="{.65 if grade=="reference" else 0}" '
                 f'Diffuse="0.80" Specularity="{gloss[0]}" Shininess="{gloss[1]}" Emission="0"/>',
                 '</swatchcolor></material>']
    rows += ['</classification></mstns:materials>']
    data = ("\n".join(rows)+"\n").encode("utf-16")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.read_bytes() != data:
            raise FileExistsError(f"Unexpected material database at {target}")
    else:
        target.write_bytes(data)
    return target


def read_mass(doc):
    doc.ClearSelection2(True)
    mp = checked(get(get(doc, "Extension"), "CreateMassProperty"), "CreateMassProperty")
    mp.UseSystemUnits = True
    mass = float(get(mp, "Mass"))
    volume = float(get(mp, "Volume"))
    if not all(math.isfinite(v) and v > 0 for v in (mass, volume)):
        raise RuntimeError(f"Invalid physical properties: {mass} kg / {volume} m3")
    return {"mass_kg": mass, "volume_mm3": volume * 1e9, "density_kg_m3": mass / volume}


def inspect_part(doc, part):
    database = ref(8, "")
    grade = doc.GetMaterialPropertyName2("", database)
    physical = read_mass(doc)
    if grade != part.material_grade or not math.isclose(
            physical["density_kg_m3"], part.density_kg_m3, rel_tol=1e-6):
        raise RuntimeError(f"Material readback {grade}, {database.value}, {physical} for {part.part_key}")
    if not math.isclose(physical["volume_mm3"], part.volume_mm3, rel_tol=2e-5):
        raise RuntimeError(f"Volume of {part.part_key} measured {physical}, target {part.volume_mm3} mm3")
    dims = {}
    for fullname, expected, _ in part.semantic_dimensions:
        dim = checked(doc.Parameter(fullname), f"Missing parameter {fullname} of {part.part_key}")
        value = float(get(dim, "SystemValue"))*1000
        if str(get(dim, "Name")) != fullname.split("@")[0] or abs(value-expected) > .001:
            raise RuntimeError(f"Parameter {fullname} read {get(dim,'FullName')}={value}, expected {expected}")
        dims[fullname] = value
    return dict(physical, grade=grade, database=Path(database.value).name, dimensions_mm=dims)


@contextmanager
def suppressed_prompts(sw):
    # swconst.tlb on v26 exposes swDisplayTemporaryAxes=7 and swInputDimValOnCreate=10.
    saved = {key: bool(sw.GetUserPreferenceToggle(key)) for key in (7, 10)}
    try:
        sw.SetUserPreferenceToggle(7, False)
        sw.SetUserPreferenceToggle(10, False)
        if bool(sw.GetUserPreferenceToggle(10)):
            raise RuntimeError("Dimension entry prompt is still enabled")
        yield
    finally:
        try:
            sw.SetUserPreferenceToggle(10, saved[10])
        finally:
            sw.SetUserPreferenceToggle(7, saved[7])
        if any(bool(sw.GetUserPreferenceToggle(key)) != value for key, value in saved.items()):
            raise RuntimeError("Failed to restore sketch preferences")


def _begin(doc, plane_index):
    doc.ClearSelection2(True)
    # Default part datums occur in Front, Top, Right order in both localized templates.
    node = get(doc, "FirstFeature")
    while node is not None:
        if get(node, "GetTypeName2") == "RefPlane":
            if plane_index == 0:
                checked(node.Select2(False, 0), "select reference plane")
                break
            plane_index -= 1
        node = get(node, "GetNextFeature")
    if node is None:
        raise RuntimeError("Missing template datum plane")
    sm = get(doc, "SketchManager")
    sm.InsertSketch(True)
    checked(get(sm, "ActiveSketch"), "enter sketch")
    return sm


@contextmanager
def _direct(sketch):
    old = sketch.AddToDB
    try:
        sketch.AddToDB = True
        yield
    finally:
        sketch.AddToDB = old


def _outline(sm, loop):
    edges = []
    for a, b in zip(loop, (*loop[1:], loop[0])):
        edge = checked(sm.CreateLine(a[0]/1000, a[1]/1000, 0., b[0]/1000, b[1]/1000, 0.),
                       f"outline segment {a} -> {b}")
        dx, dy = b[0]-a[0], b[1]-a[1]
        edges.append((edge, (a[0]+b[0])/2 + .2*dy, (a[1]+b[1])/2 - .2*dx))
    return edges


def _name_dimension(dd, name, target):
    dim = checked(dd.GetDimension2(0), f"GetDimension2({name})")
    dim.Name = name
    actual = float(get(dim, "SystemValue"))*1000.
    if get(dim, "Name") != name or not math.isclose(actual, target, abs_tol=.001):
        raise RuntimeError(f"Dimension {name} wanted {target} mm, got {get(dim,'Name')} {actual} mm")


def _finish(doc, sm, name):
    doc.ClearSelection2(True)
    sm.InsertSketch(True)
    sketch = checked(get(get(doc, "Extension"), "GetLastFeatureAdded"), "finished sketch")
    if get(sketch, "GetTypeName2") != "ProfileFeature":
        raise RuntimeError(f"Expected sketch, found {get(sketch,'GetTypeName2')}")
    sketch.Name = name
    if get(sketch, "Name") != name:
        raise RuntimeError(f"Sketch name rejected: {name}")
    doc.ClearSelection2(True)
    checked(sketch.Select2(False, 0), f"reselect {name}")


def _base_boss(doc, part, log):
    sm = _begin(doc, 0)
    dims = part.semantic_dimensions
    targets = []
    with _direct(sm):
        if part.section_profile == "ROUND":
            for _, diameter, _ in dims[:-1]:
                seg = checked(sm.CreateCircleByRadius(0., 0., 0., diameter/2000.), "round profile")
                targets.append((seg, diameter*.8, diameter*.6))
        else:
            for loop in part.contours_mm:
                targets.extend(_outline(sm, loop)[:2])
    log("sketch_dimensions", part=part.part_key)
    for (entity, x, y), (fullname, expected, _) in zip(targets, dims[:-1]):
        doc.ClearSelection2(True)
        checked(entity.Select4(False, null_dispatch()), f"select {fullname}")
        dd = checked(doc.AddDimension2(x/1000, y/1000, 0.), f"AddDimension2 {fullname}")
        _name_dimension(dd, fullname.split("@")[0], expected)
    _finish(doc, sm, dims[0][0].split("@")[1])
    (parameter, feature), depth = dims[-1][0].split("@"), dims[-1][1]
    log("extrude", part=part.part_key, depth_mm=depth)
    fm = get(doc, "FeatureManager")
    # Every instance uses a centroidal mid-plane frame, including plates and beams.
    boss = checked(fm.FeatureExtrusion2(
        True, False, False, 6, 0, depth / 1000, 0.,
        False, False, False, False, 0., 0., False, False, False, False,
        True, True, True, 0, 0., False), f"extrude {part.part_key}")
    boss.Name = feature
    dd = checked(get(boss, "GetFirstDisplayDimension"), "extrusion dimension")
    _name_dimension(dd, parameter, depth)


def _cut(doc, name, depth, offset=0., symmetric=False):
    fm = get(doc, "FeatureManager")
    feat = checked(fm.FeatureCut3(
        True, False, False, 6 if symmetric else 0, 0, depth/1000, 0.,
        False, False, False, False, 0., 0., False, False, False, False,
        False, True, True, False, False, False,
        3 if offset else 0, offset/1000, False), name)
    feat.Name = name
    dd = get(feat, "GetFirstDisplayDimension")
    index = 0
    while dd is not None:
        dim = checked(dd.GetDimension2(0), f"{name} dimension")
        index += 1
        dim.Name = f"{name}Extent{index}"
        dd = feat.GetNextDisplayDimension(dd)


def _compound_plane(doc, idx, along):
    """Sketch in the axial plane containing this cap's in-plane gradient."""
    doc.ClearSelection2(True)
    sm = get(doc, "SketchManager")
    sm.Insert3DSketch(True)
    with _direct(sm):
        pts = [checked(sm.CreatePoint(*xyz), "cut datum") for xyz in (
            (0., 0., 0.), (.1*along[0], .1*along[1], 0.), (0., 0., .1))]
    sm.Insert3DSketch(True)
    sketch = get(get(doc, "Extension"), "GetLastFeatureAdded")
    sketch.Name = f"CapVectors{idx}"
    doc.ClearSelection2(True)
    selection = get(doc, "SelectionManager")
    for mark, p in enumerate(pts):
        attr = get(selection, "CreateSelectData")
        attr.Mark = mark
        checked(p.Select4(mark != 0, attr), "select cap datum")
    plane = checked(get(doc, "FeatureManager").InsertRefPlane(4, 0., 4, 0., 4, 0.),
                    "axial plane through three points")
    feat = get(get(doc, "Extension"), "GetLastFeatureAdded")
    feat.Name = f"CapPlane{idx}"
    doc.ClearSelection2(True)
    checked(feat.Select2(False, 0), "select cut plane")
    get(doc, "BlankRefGeom")
    doc.ClearSelection2(True)
    checked(feat.Select2(False, 0), "select axial plane")
    sm.InsertSketch(True)
    sketch = checked(get(sm, "ActiveSketch"), "start rotated cap sketch")
    xf = get(get(sketch, "ModelToSketchTransform"), "ArrayData")

    def project(x, z):
        xyz = (along[0]*x, along[1]*x, z)
        q = tuple(math.fsum(xyz[j]*xf[3*j+i] for j in range(3))*xf[12]+1000.*xf[9+i]
                  for i in range(3))
        if abs(q[2]) > 1e-5:
            raise RuntimeError("rotated cap sketch is not axial")
        return q[:2]
    return sm, project


def _miter(doc, part):
    if not any(part.miter_slopes+part.miter_slopes_y):
        return
    half = part.extrusion_mm/2
    blank = part.semantic_dimensions[-1][1]/2
    # Top sketch coordinates are (+X,-Z). For a compound cut, rotate this
    # sketch independently for each cap and project into its actual frame.
    for idx, (sign, sx, sy) in enumerate(zip((-1, 1), part.miter_slopes, part.miter_slopes_y), 1):
        if sy:
            slope = math.hypot(sx, sy)
            along = (sx/slope, sy/slope)
            sm, project = _compound_plane(doc, idx, along)
        else:
            slope, along = sx, (1., 0.)
            sm = _begin(doc, 1)
            project = lambda x, z: (x, -z)
        if part.contours_mm:
            x = 1.+max(abs(a*along[0]+b*along[1]) for a,b in part.contours_mm[0])
            y = 1.+max(abs(b*along[0]-a*along[1]) for a,b in part.contours_mm[0])
        else:
            x = y = part.section_height_mm/2 + 1.
        far = sign * (blank + abs(slope)*x + 2.)
        with _direct(sm):
            _outline(sm, tuple(project(a, b) for a, b in (
                (-x, sign*half-slope*x), (x, sign*half+slope*x), (x, far), (-x, far))))
        _finish(doc, sm, f"MiterSketch{idx}")
        _cut(doc, f"MiterCut{idx}", y*2, symmetric=True)


def _drill(doc, part):
    # One true cut per diameter/depth, through holes before their counterbores.
    for index, (depth, diameter) in enumerate(sorted({(d, r) for _, _, r, d in part.holes_mm},
                                                      reverse=True), 1):
        sm = _begin(doc, 0)
        with _direct(sm):
            for x, y, dia, travel in part.holes_mm:
                if (travel, dia) == (depth, diameter):
                    checked(sm.CreateCircleByRadius(x/1000, y/1000, 0., dia/2000), "bolt hole")
        _finish(doc, sm, f"BoreSketch{index}")
        _cut(doc, f"BoreCut{index}", depth, part.extrusion_mm/2)


def model_part(sw, doc, part: SwPartSpec, database, log):
    with suppressed_prompts(sw):
        _base_boss(doc, part, log)
        if any(part.miter_slopes+part.miter_slopes_y):
            log("miter", part=part.part_key)
            _miter(doc, part)
        if part.holes_mm:
            log("drill", part=part.part_key, holes=len(part.holes_mm))
            _drill(doc, part)
    doc.ClearSelection2(True)
    log("material", part=part.part_key, material=part.material_grade)
    config = get(get(get(doc, "ConfigurationManager"), "ActiveConfiguration"), "Name")
    for key in (str(database), database.name, database.stem):
        doc.SetMaterialPropertyName2(config, key, part.material_grade)
        source = ref(8, "")
        if doc.GetMaterialPropertyName2(config, source) == part.material_grade:
            break
        log("material_lookup_retry", part=part.part_key, database=key)
    else:
        raise RuntimeError(f"SetMaterialPropertyName2 rejected {part.material_grade}")
