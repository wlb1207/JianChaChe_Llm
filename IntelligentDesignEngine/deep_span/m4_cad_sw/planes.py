"""Measure both oriented manufacturing end planes independently of the compiler's slopes."""
from __future__ import annotations

import math
from pathlib import Path

from .builder import validate_caps, get, checked
from .bundle import digest, read, write
from .hierarchy import require


def source(b,occt):
    path = Path(occt["step"]).parent/"parts.json"
    require(digest(path)==occt["occt"]["parts_sha256"]==
            b.model.preflight_summary["source_details"]["parts_sha256"], "stale R1 planes")
    return {p["id"]:p["end_planes"] for p in read(path)["parts"] if "end_planes" in p}


def measure(part, raw, ends, original):
    """Intersect the native cap with each inner and outer profile vertex and compare in R1 space."""
    def rotate(v):
        return [sum(raw[3*j+i]*x for j,x in enumerate(v)) for i in range(3)]
    def world(v):
        return [x+1000.*t for x,t in zip(rotate(v),raw[9:12])]
    def unit(v):
        return [x/math.hypot(*v) for x in v]
    require(len(ends)==len(original)==2 and part.contours_mm, "missing end planes "+part.part_key)
    result = []
    for k,(face,(origin,nominal)) in enumerate(zip(ends,original)):
        p = face["point_mm"]
        n = unit(face["normal"])
        if n[2]*(2*k-1)<0.:
            n = [-x for x in n]
        require(abs(n[2])>1.e-6, "transverse face in end plane set")
        actual = unit(rotate(n))
        normal = unit(nominal)
        points = [world([x,y,p[2]-(n[0]*(x-p[0])+n[1]*(y-p[1]))/n[2]])
                  for loop in part.contours_mm for x,y in loop]
        residual = max(abs(sum((x-y)*z for x,y,z in zip(v,origin,normal))) for v in points)
        delta = math.dist(normal,actual)
        require(residual<.001 and delta<1.e-7,
                f"End plane drift {part.part_key} {k}: {residual} mm, direction {delta}")
        result.append(dict(normal=actual, point_mm=world(p), direction_error=delta,
                           max_vertex_error_mm=residual, vertex_count=len(points)))
    return result


def capture(driver, doc, b, receipt):
    """A second cold load also checks the square RHS ends from the original 3D records."""
    from .r2_worker import VEHICLES, DOCS
    key, = [k for k,v in VEHICLES.items() if v==b.model.design_id]
    expected = source(b, read(DOCS/(key+"_occt.json")))
    leaves = receipt["evidence"]["leaves"]
    targets = {leaves[k]["component"]:k for k in expected}
    templates, measured = {}, {}
    for comp in doc.GetComponents(False):
        name = str(get(comp,"Name2"))
        if name not in targets:
            continue
        k = targets.pop(name)
        part = b.parts[b.instances[k].part_key]
        require(Path(get(comp,"GetPathName")).resolve()==b.paths[k], "R1 plane path "+k)
        if part.part_key not in templates:
            obj = checked(get(comp,"GetModelDoc2"),"reopened datum part")
            templates[part.part_key] = validate_caps(obj,part,include_square=True)
        raw = list(get(get(comp,"Transform2"),"ArrayData"))
        require(math.dist(raw,leaves[k]["transform"])<1.e-8, "pose changed on second open "+k)
        measured[k] = measure(part,raw,templates[part.part_key],expected[k])
    require(not targets and set(measured)==set(expected),"R1 plane omission")
    driver.log("measured_faces",parts=len(measured),templates=len(templates))
    write(b.folder/"native_planes.json",dict(assembly_sha256=receipt["sha256"],ends=measured,
          templates=templates,engineering_release=False))


def verify(b,occt,pure):
    data = read(b.folder/"native_planes.json")
    expected = source(b,occt)
    require(data["assembly_sha256"]==digest(b.model.assembly_file) and
            data["engineering_release"] is False and set(data["ends"])==set(expected)
            and set(data["templates"])=={b.instances[k].part_key for k in expected}, "plane coverage")
    nonparallel, compound = 0,0
    for k, planes in expected.items():
        part = b.parts[b.instances[k].part_key]
        ends = data["templates"][part.part_key]
        replay = measure(part,pure["leaves"][k]["transform"],ends,planes)
        for a,d in zip(replay,data["ends"][k]):
            require(math.dist(a["normal"],d["normal"])<1.e-7 and
                    math.dist(a["point_mm"],d["point_mm"])<.001 and d["direction_error"]<1.e-7
                    and d["max_vertex_error_mm"]<.001 and d["vertex_count"]==a["vertex_count"],
                    "cap readback drift "+k)
        nonparallel += int(math.dist(replay[0]["normal"],[-x for x in replay[1]["normal"]])>1.e-7)
        compound += int(any(abs(e["normal"][0])>1.e-7 and abs(e["normal"][1])>1.e-7 for e in ends))
    faces = [e for pair in data["ends"].values() for e in pair]
    data.update(face_count=len(faces),occurrences=len(expected),nonparallel_members=nonparallel,
                two_local_slope_members=compound,max_vertex_error_mm=max(e["max_vertex_error_mm"] for e in faces),
                max_direction_error=max(e["direction_error"] for e in faces))
    return data
