"""Independent readback of the sealed CNC, A3 drawing and material inventories."""
from __future__ import annotations

from collections import Counter
import csv
from hashlib import sha256
import io
import json
import math
import re
from xml.etree import ElementTree

from .fabrication import MITER_TRIM_MM, SQUARE_TRIM_MM
from .hierarchy import require
from .schema import canonical_json, canonical_sha256
from .shop_drawing import number


TABLES = ("cut_list.csv", "purchased_bom.csv", "drawing_index.json", "drawing_index.csv")
DIRECTORIES = ("plates_cnc", "part_drawings", "plates_fab")


def table_digest(data):
    return canonical_sha256({k: sha256(data[k]).hexdigest() for k in TABLES})


def read_json(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "duplicate JSON key")
        return result
    return json.loads(raw, object_pairs_hook=unique)


def geometry_digest(loops, drills):
    def pt(point):
        return [round(float(v), 9) for v in point]
    return canonical_sha256([[list(map(pt, loop)) for loop in loops], list(map(pt, drills))])


def _records(raw):
    """Read only the tightly specified R12 subset. NEVER ignore unknown geometry."""
    lines = raw.decode("ascii").splitlines()
    require(len(lines) % 2 == 0 and lines[-2:] == ["0","EOF"], "truncated DXF")
    pairs = [(int(k), v) for k, v in zip(lines[::2], lines[1::2])]
    require((1,"AC1009") in pairs and pairs.count((2,"ENTITIES")) == 1, "invalid DXF header")
    begin = pairs.index((2,"ENTITIES")) + 1
    require(pairs.count((9,"$INSUNITS")) == 1 and
            pairs[pairs.index((9,"$INSUNITS"))+1] == (70,"4"), "DXF drawing units must be mm")
    require(pairs[-2] == (0,"ENDSEC"), "invalid DXF sections")
    entities = []
    for k, value in pairs[begin:-2]:
        if k == 0:
            entities.append({})
        require(entities and k not in entities[-1], "invalid or duplicate DXF tag")
        entities[-1][k] = value
    return pairs[:begin], entities


def _point(entity, code=10):
    x,y,z = (float(entity[code+i]) for i in (0,10,20))
    require(math.isfinite(x) and math.isfinite(y) and z == 0, "non-planar DXF point")
    return x,y


def _check_loop(points):
    require(len(set(points)) == len(points) >= 3, "degenerate or repeated vertex")
    segments = list(zip(points, points[1:]+points[:1]))
    area = math.fsum(x*Y-X*y for (x,y),(X,Y) in segments)
    require(abs(area) > 1.e-8, "zero-area cutting path")
    def turn(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1])
    for i,(a,b) in enumerate(segments):
        for c,d in segments[i+2:]:
            if a == d or any(max(a[k],b[k]) < min(c[k],d[k]) or
                             min(a[k],b[k]) > max(c[k],d[k]) for k in (0,1)):
                continue
            require(turn(a,b,c)*turn(a,b,d) > 0 or turn(c,d,a)*turn(c,d,b) > 0,
                    "self-intersecting cutting path")


def _read_dxf(raw, record, cut, *, cnc):
    prefix, entities = _records(raw)
    if cnc:
        require(not any(code == 0 and value not in {"SECTION","ENDSEC","TABLE","ENDTAB","LTYPE","LAYER"}
                        for code,value in prefix), "unexpected CNC block or text")
    loops, drills, dimensions, notes = [], [], [], []
    points = None
    for e in entities:
        typ, layer = e[0], e[8]
        if points is not None:
            require(layer == "OUTLINE" and typ in ("VERTEX","SEQEND"), "open outline")
            if typ == "VERTEX":
                require(set(e) == {0,8,10,20,30,70} and int(e[70]) == 0, "unexpected vertex or bulge")
                points.append(_point(e))
            else:
                _check_loop(points)
                loops.append(points)
                points = None
        elif typ == "POLYLINE":
            require(layer == "OUTLINE" and int(e[70]) == 1 and int(e[66]) == 1 and
                    set(e) == {0,8,66,10,20,30,70}, "open or invalid OUTLINE polyline")
            points = []
        elif typ == "CIRCLE":
            require(layer == "DRILL" and set(e) == {0,8,10,20,30,40} and
                    0 < float(e[40]) < math.inf, "invalid drill")
            drills.append((*_point(e), 2*float(e[40])))
        elif cnc:
            raise ValueError("prohibited CNC entity "+typ)
        elif typ == "DIMENSION":
            require(layer == "DIMENSIONS" and int(e[70]) == 32 and e[1] == "<>" and
                    (2,e[2]) in prefix, "invalid dimension or missing display block")
            dimensions.append(e)
        elif typ == "TEXT":
            notes.append(e[1])
        else:
            require(typ == "LINE" and layer in ("CENTER","TITLE","DETAIL"), "unexpected drawing entity")
    require(points is None and loops and geometry_digest(loops, drills) == record["cut_geometry_sha256"],
            "cut geometry differs from 3D")
    # Measure the published outline independently of both the geometry
    # digest and the dimension labels. Axial templates run along drawing X.
    x,y = zip(*loops[0])
    finished = max(x)-min(x)
    if record["category"] == "plate" and cut["miter_orientation"] == "NONE":
        finished = max(finished, max(y)-min(y))
        if record["section_profile"] == "CONTOUR_PLATE":
            finished = max(finished, record["extrusion_mm"])
    require(abs(finished - float(cut["finished_overall_length_mm"])) <= 1.e-6,
            "2D envelope differs from finished length")
    if not cnc:
        require(len(dimensions) == len(record["dimensions"]) >= 2, "missing DIMENSION entities")
        blocks = [i for i,v in enumerate(prefix) if v == (0,"BLOCK")]
        ends = [i for i,v in enumerate(prefix) if v == (0,"ENDBLK")]
        require(len(blocks) == len(ends) == len(dimensions), "dimension block count")
        for i, (e, expected) in enumerate(zip(dimensions,record["dimensions"])):
            require(float(e[50]) == 90*expected["axis"] and
                    math.dist(_point(e,13), expected["start"]) < 1.e-6 and
                    math.dist(_point(e,14), expected["end"]) < 1.e-6,
                    "dimension witness differs from 3D")
            block = prefix[blocks[i]:ends[i]]
            axis = expected["axis"]
            value = number(abs(expected["start"][axis]-expected["end"][axis]))
            require(e[2] == f"*D{i+1}" and (2,e[2]) in block and block.count((0,"LINE")) >= 5 and
                    [text for code,text in block if code == 1] == [value],
                    "dimension display differs from measured value")
        require(canonical_sha256(notes) == record["drawing_notes_sha256"],
                "drawing callouts or process notes differ from 3D")
        require(record["mfg_drawing_id"] in notes and "engineering_release=false" in notes and
                any(s.endswith("QTY   "+str(record["quantity"])) for s in notes) and
                any(s.startswith("WELD ") for s in notes) and any(s.startswith("COATING ") for s in notes),
                "fabrication title block mismatch")
    return len(dimensions), len(loops), len(drills)


def _rows(data, name):
    stream = io.StringIO(data[name].decode("utf-8-sig"), newline="")
    reader = csv.DictReader(stream, strict=True)
    require(reader.fieldnames and len(reader.fieldnames) == len(set(reader.fieldnames)),
            "missing or duplicate columns "+name)
    rows = list(reader)
    require(all(None not in r and None not in r.values() for r in rows), "incomplete row "+name)
    return rows


def _lengths(row, record):
    axis, overall, blank, stock, alias, trim = (float(row[k]) for k in (
        "axis_length_mm", "finished_overall_length_mm", "saw_blank_length_mm",
        "stock_length_mm", "length_mm", "trim_allowance_mm"))
    require(0 < axis <= overall <= blank == stock == alias < math.inf, "unsafe blank length")
    sx = tuple(float(row[end+"_sx"]) for end in ("start", "end"))
    sy = tuple(float(row[end+"_sy"]) for end in ("start", "end"))
    for end, x, y in zip(("start", "end"), sx, sy):
        angle = math.degrees(math.atan(math.hypot(x,y)))
        require(math.isfinite(x) and math.isfinite(y) and
                abs(angle-float(row[f"cut_angle_{end}_deg"])) < 1.e-6, "cut angle mismatch")
    # Unsigned angles alone cannot distinguish parallel from opposed end cuts.
    if any(sy):
        orientation = "COMPOUND" if any(sx) else "OUT_OF_PLANE"
    elif any(sx):
        orientation = "IN_PLANE_PARALLEL" if sx[0] == sx[1] else "IN_PLANE_TRAPEZOID"
    else:
        orientation = "NONE"
    require(row["miter_orientation"] == orientation, "miter_orientation differs from signed cuts")
    # The extrusion is the member axis on a miter, but may be sheet thickness
    # on a square plate. The DXF envelope independently checks overall length.
    expected_axis = overall if orientation == "NONE" else round(record["extrusion_mm"], 6)
    require(axis == expected_axis, "axis_length_mm differs from drawing geometry")
    expected = SQUARE_TRIM_MM if orientation == "NONE" else MITER_TRIM_MM
    require(trim == expected and abs(blank-overall-trim) < 1.e-6, "saw allowance mismatch")
    return blank-axis


def readback(pack, data):
    """Read every published byte, independent of the exporter and its row order."""
    require(pack["engineering_release"] is False, "release flag drift")
    cuts, buy, rows = (_rows(data,k) for k in ("cut_list.csv","purchased_bom.csv","drawing_index.csv"))
    require(len(cuts) == pack["cut_rows"] and len(buy) == pack["purchased_rows"], "BOM row count")
    doc = read_json(data["drawing_index.json"])
    require(doc["engineering_release"] is False and doc["manifest_sha256"] == pack["manifest_sha256"],
            "wrong source drawing index")
    records = doc["drawings"]
    ids = [r["mfg_drawing_id"] for r in records]
    require(len(set(ids)) == len(ids) == len(rows) == len(cuts), "duplicate or missing fabrication ID")
    require(all(re.fullmatch(r"FAB-(PL|MB)-[0-9A-F]{8}", ident) for ident in ids), "unsafe drawing ID")
    by_id = {r["mfg_drawing_id"]:r for r in cuts}
    require(set(by_id) == set(ids), "drawing index and cut list disagree")
    files = set(TABLES) | set(pack["plates_fab_dxf_files"])
    instances, deltas, counts = [], [], Counter()
    for record,row in zip(records,rows):
        key = record["mfg_drawing_id"]
        family = "plate" if key.startswith("FAB-PL-") else "member"
        require(record["category"] == family and key[-8:] == record["signature_sha256"][:8].upper(),
                "drawing ID and signature differ "+key)
        require(record["engineering_release"] is False and all(
            (record[k] if isinstance(record[k],str) else canonical_json(record[k])) == v
            for k,v in row.items()), "CSV drawing index mismatch "+key)
        cut = by_id[key]
        rotations = record["template_to_representative_xyz"]
        require(set(rotations) == set(record["part_keys"]) and
                rotations[cut["part_key"]] == [1,1,1] and
                all(len(r) == 3 and all(x in (-1,1) for x in r) and math.prod(r) == 1
                    for r in rotations.values()), "invalid template orientation "+key)
        qty = record["quantity"]
        require(0 < qty == int(cut["qty"]) == int(cut["quantity"]) == len(record["instance_ids"]) and
                json.loads(cut["instance_ids"]) == record["instance_ids"] and
                json.loads(cut["part_keys"]) == record["part_keys"] and
                cut["part_key"] in record["part_keys"] and cut["kind"] == record["kind"],
                "instance assignment or quantity mismatch "+key)
        instances.extend(record["instance_ids"])
        delta = _lengths(cut, record)
        if cut["miter_orientation"] != "NONE":
            deltas.extend([delta]*qty)
        counts[record["category"]] += 1
        counts[family+"_instances"] += qty
        counts[family+"_templates"] += len(record["part_keys"])
        counts["cut"] += qty
        for attr,folder,suffix in (("cnc_dxf","plates_cnc","dxf"),
                                   ("part_drawing_dxf","part_drawings","dxf"),
                                   ("part_drawing_pdf","part_drawings","pdf"),
                                   ("part_drawing_svg","part_drawings","svg")):
            name = record[attr]
            require(name == f"{folder}/{key}.{suffix}" and name in data, "missing or misnamed "+attr+" "+key)
            files.add(name)
            raw = data[name]
            if suffix == "dxf":
                try:
                    n, loops, drills = _read_dxf(raw, record, cut, cnc=attr=="cnc_dxf")
                except (ValueError,KeyError,IndexError) as exc:
                    raise ValueError(f"{name}: {exc}") from exc
                counts["dimensions"] += n
                if attr == "cnc_dxf":
                    counts["loops"] += loops
                    counts["drills"] += drills
            elif suffix == "svg":
                require(key in ElementTree.fromstring(raw).itertext(), "wrong SVG companion")
            else:
                require(raw.startswith(b"%PDF-") and raw.endswith(b"%%EOF\n") and key.encode() in raw,
                        "wrong PDF companion")
    require(set(data) == files, "unindexed or missing manufacturing files")
    for row in buy:
        members = json.loads(row["instance_ids"])
        count = int(row["model_quantity"])
        require(count == len(members), "purchase occurrence count")
        if row["total_mass_kg"] == "":
            require(not members and row["item_code"] in pack["unmodelled_item_codes"],
                    "procurement allowance counted as geometry")
        else:
            factor = 3 if row["item_code"].startswith("M20-") else 1
            require(count == int(row["qty"])*factor > 0, "purchase set quantity")
        instances.extend(members)
    require(len(set(instances)) == len(instances) == pack["vehicle_instances"] and
            canonical_sha256(sorted(instances)) == pack["instance_ids_sha256"],
            "vehicle occurrences missing, double-counted or excluded")
    mass = math.fsum(float(r["total_mass_kg"] or 0.) for r in cuts+buy)
    require(abs(mass-pack["mass_balance_kg"]["assembly"]) < 1.e-6, "BOM total mass")
    require(table_digest(data) == pack["source_tables_sha256"], "source projection mismatch")
    return dict(passed=True,status="PASS",engineering_release=False,errors=[],
                manifest_sha256=pack["manifest_sha256"],source_tables_sha256=pack["source_tables_sha256"],
                vehicle_instances=len(instances),cut_instances=counts["cut"],
                purchased_instances=len(instances)-counts["cut"],excluded_instances=pack["excluded_instances"],
                unique_drawings=len(records),plate_drawings=counts["plate"],member_drawings=counts["member"],
                plate_instances=counts["plate_instances"],member_instances=counts["member_instances"],
                plate_templates=counts["plate_templates"],member_templates=counts["member_templates"],
                cnc_files=len(records),dimensioned_files=len(records),cnc_text_entities=0,
                closed_outlines=counts["loops"],through_drills=counts["drills"],
                dimension_entities=counts["dimensions"],mass_kg=round(mass,6),
                miter_instances=len(deltas),miter_blank_minus_axis_mm=dict(
                    minimum=round(min(deltas,default=0.),6),maximum=round(max(deltas,default=0.),6),
                    mean=round(math.fsum(deltas)/len(deltas),6) if deltas else 0.,
                    total=round(math.fsum(deltas),6)))
