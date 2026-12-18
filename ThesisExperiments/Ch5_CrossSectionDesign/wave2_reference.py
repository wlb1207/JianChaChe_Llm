"""Read the untouched OEM geometry in a new isolated, byte-checked copy."""
import argparse
from itertools import combinations
import math
from pathlib import Path

from native_edit_audit import cad_files
from wave2_native import OEM, TOP, TRUSS2, adapter, digest, folder_for, owned, save


def support_angle(vertices):
    edges = []
    for a,b in combinations(sorted(set(vertices)),2):
        dx, dy = b[0]-a[0], b[1]-a[1]
        if dx > 34 and dy > 0 and abs(math.hypot(dx,dy)-44) < .001:
            edges.append(dict(start=a, end=b, dx_mm=dx, dy_mm=dy, angle_deg=math.degrees(math.atan2(dy,dx))))
    if not edges or max(abs(e["angle_deg"]-32.) for e in edges) >= .1:
        raise ValueError("Cannot identify 44 mm facet of P13 in the inclined truss")
    return edges[0]


def measure_reference(tag):
    g = adapter()
    from assembly_placement_audit import dump
    from stair_variant import measure, local_part, TREAD, FLOOR
    root = folder_for(tag)
    if root.exists():
        raise FileExistsError(tag)
    baseline = cad_files(OEM)
    with owned(root,g) as app:
        g.copy_and_rebind(app,str(root))
        if cad_files(root) != baseline:
            raise ValueError("OEM copy changed before read-only observation")
        evidence = root/"placement_evidence"
        evidence.mkdir()
        report = dict(pid=g._get(app,"GetProcessID"), revision=g._get(app,"RevisionNumber"),
                      original=str(OEM), files_sha256=baseline, read_only=True, dimensions={}, axes=[])
        for filename in (TOP,TRUSS2):
            err,warn = g.int_ref(),g.int_ref()
            doc = app.OpenDoc6(str(root/filename),2,67,"",err,warn)
            if (doc is None or err.value or not g._get(doc,"IsOpenedReadOnly")
                    or Path(g._get(doc,"GetPathName")).resolve() != root/filename):
                raise RuntimeError("Incorrect read-only OEM observation")
            g.fully_resolve(doc)
            if filename == TOP:
                rows = dump(app,doc,evidence,"assembly")
                for r in rows:
                    name = r["name"]
                    if r["suppression_state"] and name.startswith("桁架2") and ("/" not in name or "/5-方管" in name):
                        m = r["matrix"]
                        a = m[:3] if "/" not in name else m[3:6]
                        angle = math.degrees(math.atan2(abs(a[1]),abs(a[2])))
                        report["axes"].append(dict(name=name, axis=a, deg=angle))
            else:
                tubes, vertices, _, _ = measure(app,doc,root,"reference")
                report["p13"] = {name:support_angle(vertices[name]) for name in tubes}
                for part, names in [(TREAD,("D1@草图1","D2@草图1")),(FLOOR,("D3@草图2","D4@草图2","D5@草图2"))]:
                    comp,model = local_part(doc,root,part)
                    dims = report["dimensions"][part] = {}
                    for name in names:
                        value = float(g._get(model.Parameter(name),"SystemValue"))
                        angle = name == "D5@草图2"
                        dims[name] = dict(value=math.degrees(value) if angle else value*1000, unit="deg" if angle else "mm")
                    del comp,model
                report["p13_pitch_mm"] = [1000*g._get(doc.Parameter(f"D3@局部线性阵列{i}"),"SystemValue") for i in (9,11)]
            app.CloseDoc(str(g._get(doc,"GetTitle")))
            del doc
        if g._get(app,"GetDocumentCount") or cad_files(root) != baseline or cad_files(OEM) != baseline:
            raise RuntimeError("Unstable source or observation")
        report["assembly_readback_sha256"] = digest(evidence/"assembly.json")
        report["stair_extrema_sha256"] = digest(evidence/"stair_reference.tsv")
        save(evidence/"reference.json",report)
        print("OEM_COPY_VERIFIED",len(baseline),report["axes"][0],report["dimensions"],report["p13_pitch_mm"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    measure_reference(parser.parse_args().tag)
