"""V4-MFG-PACK-1. Standard library only, no CAD session or geometry kernel.

Paths in the manifest are relative to its parent. pack_sha256 covers the
canonical manifest without that one field, including every payload digest.

There is one cut row per fabrication ID. The legacy CSV length_mm and
stock_length_mm both mean the saw blank, including 2 mm total trim on
square stock or 6 mm total on a mitered member. Native part.length_mm
retains its historical geometric meaning. In the purchased BOM, qty counts
commercial units while model_quantity counts the actual 3D occurrences.

plates_cnc contains model-space templates only. For members and formed
parts consult cnc_mode and the associated sheet before interpreting a path.
All sheets are review documents. A nominal bend development requires shop
tooling data and never authorizes production.
"""
from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
import io
import math
from pathlib import Path
from xml.etree import ElementTree
from tempfile import TemporaryDirectory

if __name__=="__main__" and not __package__:
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    __package__="m4_cad_sw"

from .hierarchy import journal_pairs, require
from . import drawing_formats
from .fabrication import (MITER_TRIM_MM, SQUARE_TRIM_MM, drawing_id, drawing_rotation,
                          drawing_signature, part_cut)
from .manufacturing import A4, BOUGHT, BOLT, IP, M20, M20_PARTS, STAINLESS, catalogue, norm_gates
from .schema import SwAssemblyManifest, SwPartSpec, canonical_bytes, canonical_json, canonical_sha256
from .shop_drawing import Text, drawing
from .shop_audit import DIRECTORIES, geometry_digest, read_json, readback, table_digest

MODULES = catalogue.MODULES
DRAWING_PLATES = norm_gates.DRAWING_PLATES
SCHEMA = "V4-MFG-PACK-1"
MANIFEST = "manufacturing_pack_manifest.json"
AUDIT = "consistency_audit.json"
CUT_FIELDS = ("part_key,part_no,zone,section_spec,standard_code,material_grade,length_mm,"
              "cut_angle_start_deg,cut_angle_end_deg,qty,unit_mass_kg,total_mass_kg,"
              "weld_grade,coating_spec,clause_ids,mfg_drawing_id,kind,quantity,instance_ids,part_keys,"
              "axis_length_mm,finished_overall_length_mm,miter_orientation,saw_blank_length_mm,"
              "stock_length_mm,trim_allowance_mm,corrosion_env,start_sx,start_sy,end_sx,end_sy").split(",")
PURCHASED_FIELDS = ("item_code,name,category,spec_model,standard_code,grade_or_rating,qty,"
                    "unit,unit_mass_kg,total_mass_kg,clause_ids,notes,model_quantity,instance_ids").split(",")
INDEX_FIELDS = ("mfg_drawing_id,category,kind,quantity,instance_ids,part_keys,template_to_representative_xyz,"
                "cnc_mode,cnc_dxf,"
                "part_drawing_dxf,part_drawing_pdf,part_drawing_svg,engineering_release").split(",")
REQUIRED_DRAWINGS = {v[0] for v in DRAWING_PLATES.values()}-{"rail_end_buffer_bracket"}


def _csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream,lineterminator="\r\n")
    writer.writerow(fields)
    for row in rows:
        require(len(row)==len(fields),"shop row column count")
        writer.writerow(row)
    return stream.getvalue().encode("utf-8-sig")


@dataclass(frozen=True)
class _Group:
    part: SwPartSpec
    templates: tuple
    ids: tuple
    signature: str

    @property
    def keys(self):
        return tuple(q.part_key for q in self.templates)


def _groups(parts):
    groups = defaultdict(list)
    for p in parts:
        if p.kind not in BOUGHT:
            require(p.mfg_drawing_id == drawing_id(p) and
                    all(getattr(p,k) == v for k,v in part_cut(p).items()),
                    "inconsistent fabrication properties "+p.part_key)
            groups[p.mfg_drawing_id].append(p)
    for key, templates in sorted(groups.items()):
        templates.sort(key=lambda q: q.part_key)
        p = templates[0]
        signature = drawing_signature(p)
        require(all(drawing_signature(q) == signature and abs(q.unit_mass_kg-p.unit_mass_kg) < 1.e-6
                    for q in templates), "fabrication ID collision "+key)
        ids = tuple(sorted(i for q in templates for i in q.instance_ids))
        yield _Group(p, tuple(templates), ids, signature)


def _cut_rows(groups):
    for g in groups:
        p, qty = g.part, len(g.ids)
        mass = math.fsum(q.unit_mass_kg*q.instance_count for q in g.templates)
        clauses = sorted({c for q in g.templates for c in q.norm_clause_ids})
        zones = sorted({q.zone for q in g.templates})
        yield (p.part_key,p.part_no," | ".join(zones),p.section_spec,p.standard_code,p.material_grade,
               f"{p.stock_length_mm:.6f}",*(f"{v:.6f}" for v in p.cut_angles_deg),
               qty,f"{mass/qty:.10f}",f"{mass:.10f}",p.weld_grade,p.coating_spec," | ".join(clauses),
               p.mfg_drawing_id,p.kind,qty,canonical_json(g.ids),canonical_json(g.keys),
               f"{p.axis_length_mm:.6f}",f"{p.finished_overall_length_mm:.6f}",p.miter_orientation,
               f"{p.saw_blank_length_mm:.6f}",f"{p.stock_length_mm:.6f}",
               f"{p.saw_blank_length_mm-p.finished_overall_length_mm:.6f}",p.corrosion_env,
               *(v for end in zip(p.miter_slopes,p.miter_slopes_y) for v in end))


def _bolt_sets(parts, instances):
    """Each shank owns one coaxial head and nut. Retain the two different grip lengths."""
    index = {k:p for p in parts if p.kind in M20_PARTS for k in p.instance_ids}
    hardware = [i for i in instances if i.instance_id in index]
    positions = {i.instance_id:i.world_bounds_mm for i in hardware}
    by_shank = defaultdict(list)
    for child,shaft in journal_pairs(hardware).items():
        by_shank[shaft].append(child)
    sets = defaultdict(list)
    for key,p in index.items():
        if p.kind not in ("M20 shank","lock bolt shank"):
            continue
        lock = p.kind=="lock bolt shank"
        ids = sorted(by_shank[key],key=lambda i:index[i].kind)
        pair = [index[i] for i in ids]
        expected = ["lock bolt head","lock nut"] if lock else ["bolt head","hex nut"]
        require([r.kind for r in pair]==expected,"incomplete M20 set "+key)
        # The analytical shank spans the full head. State the grip, not a
        # fabricated standard purchase length or a fictitious washer weight.
        a,b = (positions[i] for i in ids)
        axis = 2 if lock else 0
        grip = max(a[0][axis]-b[1][axis],b[0][axis]-a[1][axis])
        require(grip>0,"invalid grip "+key)
        mass = math.fsum(r.unit_mass_kg for r in (p,*pair))
        sets[lock,round(grip,6),mass].extend((key, *ids))
    require(sum(map(len,sets.values()))==len(index),"unassigned M20 geometry")
    for i,((lock,grip,mass),ids) in enumerate(sorted(sets.items()),1):
        n = len(ids)//3
        clause = MODULES["wind_lock_clamps"][0] if lock else "GB 50017—2017 第11章"
        yield (f"M20-{i:02d}","M20 高强螺栓连接副","驻车锁座" if lock else "拼接法兰",
               f"M20 夹持厚度 {grip:g} mm",BOLT,M20,n,"套",f"{mass:.10f}",f"{mass*n:.10f}",
               clause+" | "+BOLT,"按杆、头、螺母净实体计重。订货长度、配套垫圈及预拉力待确认",
               len(ids),canonical_json(sorted(ids)))


def _purchase_rows(parts, instances, summary):
    yield from _bolt_sets(parts,instances)
    names = {"drive_motor_envelope":("驱动减速电机","行走驱动","IP65","钢等效包络，采购后复核质量与重心"),
             "rail_end_rubber_buffer":("轨端橡胶缓冲器","缓冲限位","EPDM","按模型密度计重，待确认吸能特性"),
             "machined wheel":("行走轮","行走机构",None,""),
             "wheel flange":("轮缘","行走机构",None,""),
             "bearing block":("轴承座","行走机构",None,""),
             "guide roller":("导向滚轮","行走机构",None,""),
             "spring hinge":("自闭弹簧铰链","出入口",None,"")}
    for p in parts:
        if p.kind not in BOUGHT or p.kind in M20_PARTS:
            continue
        name,category,grade,note = names.get(p.kind,(p.kind,"外购件",None,""))
        yield (p.part_no,name,category,f"{p.section_callout} L={p.stock_length_mm:g} mm",
               p.standard_code,grade or (A4 if p.fastener_grade==A4 else p.material_grade),
               p.instance_count,"件",f"{p.unit_mass_kg:.10f}",f"{p.unit_mass_kg*p.instance_count:.10f}",
               " | ".join(p.norm_clause_ids),note or p.part_key,
               p.instance_count,canonical_json(sorted(p.instance_ids)))
    if not summary:
        return  # isolated geometry coupons have no vehicle procurement interfaces
    def boundary(code,name,category,spec,standard,grade,count,clause,unit="套"):
        return (code,name,category,spec,standard,grade,count,unit,"","",clause,
                "采购接口，未建模质量留空。数量及规格须在订货前确认",0,"[]")
    qty = {key:s["count"] for key,s in summary.items()}
    fixings = sum(p.instance_count*p.fixing_count for p in parts)
    if not any(p.kind=="M12 bolt" for p in parts):
        yield boundary("SS-A4","不锈钢紧固件","紧固件","M12 绝缘套筒、螺栓及垫圈" if fixings else "接口安装附件",
                       STAINLESS,A4,fixings or 1,STAINLESS,"套" if fixings else "批")
    for key,code,name,spec in (
            ("anti_derail_hooks","HOOK","防脱钩防松件","钩板与锁座共用连接副，板件另见下料表"),
            ("wind_lock_clamps","LOCK","防风夹轨执行件","松开运行，锁紧力待核验"),
            ("drive_motor_mounts","DRIVE","减速电机安装附件","四孔底座，电机另列"),
            ("end_buffers_and_limits","LIMIT","行程限位开关","轨端触发，支架另见下料表")):
        yield boundary(code,name,"安全机构附件",spec,"JT/T 1430—2022","待选型",qty[key],MODULES[key][0])
    yield boundary("CTRL","控制柜","电气","户外控制柜",IP,"IP54",1,IP+" IP54")
    yield boundary("WIND","风速仪","电气","风速监测与联锁","JT/T 1430—2022","量程待确认",
                   1,"JT/T 1430—2022 6.1.3")


def _plate_dxf(p, quantity):
    """Closed AC1009 polyline in the native sketch frame. No scale or mirror."""
    loop = p.contours_mm[0]
    gate = norm_gates.drilled_plate_gate(p.kind,loop,p.holes_mm,p.extrusion_mm,p.plate_end_axis)
    x0,y0 = min(x for x,y in loop), min(y for x,y in loop)
    w,h = max(x for x,y in loop)-x0, max(y for x,y in loop)-y0
    text = (f"{p.mfg_drawing_id}   {p.part_no}   {DRAWING_PLATES[p.kind][0].upper()}   {p.material_grade}   PL {p.extrusion_mm:g} MM",
            f"BLANK {w:g} X {h:g} X {p.extrusion_mm:g} MM    QTY {quantity}",
            f"{len(p.holes_mm)} X DIA 22 THRU    END AXIS {'XY'[p.plate_end_axis]}    UNITS MM    SCALE 1:1",
            f"END {gate['end_mm']:g} (MIN 44)    EDGE {gate['edge_mm']:g} (MIN 33)    PITCH {gate['pitch_mm']:g} (MIN 66)",
            "HOLE CENTRES FROM LOWER LEFT OF BLANK (X,Y) MM",
            *(f"H{i}   X {x-x0:.4f}   Y {y-y0:.4f}" for i,(x,y,_,_) in enumerate(p.holes_mm,1)),
            "GB 50017-2017 CH.11    GB/T 1804-2000 m/K    GB/T 19804-2005 B/F",
            "DEBURR BOTH FACES. CHECK HOLE CENTRES BEFORE COATING. NO FLAME CUT HOLES.",
            "OUTLINE AND DRILL ONLY FOR MACHINING. REVIEW REQUIRED. ENGINEERING_RELEASE FALSE.")
    tags = []
    def put(*pairs):
        for code,value in pairs:
            tags.extend((str(code),f"{value:.8f}" if isinstance(value,float) else str(value)))
    put((0,"SECTION"),(2,"HEADER"),(9,"$ACADVER"),(1,"AC1009"),(9,"$LUNITS"),(70,2),
        (9,"$LUPREC"),(70,4),(0,"ENDSEC"),(0,"SECTION"),(2,"TABLES"),
        (0,"TABLE"),(2,"LTYPE"),(70,1),(0,"LTYPE"),(2,"CONTINUOUS"),(70,0),
        (3,"Solid line"),(72,65),(73,0),(40,0.),(0,"ENDTAB"),(0,"TABLE"),(2,"LAYER"),(70,4))
    for layer,color in (("0",7),("OUTLINE",7),("DRILL",3),("NOTES",2)):
        put((0,"LAYER"),(2,layer),(70,0),(62,color),(6,"CONTINUOUS"))
    put((0,"ENDTAB"),(0,"ENDSEC"),(0,"SECTION"),(2,"BLOCKS"),(0,"ENDSEC"),
        (0,"SECTION"),(2,"ENTITIES"),(0,"POLYLINE"),(8,"OUTLINE"),(66,1),
        (10,0.),(20,0.),(30,0.),(70,1))
    for x,y in loop:
        put((0,"VERTEX"),(8,"OUTLINE"),(10,x),(20,y),(30,0.),(70,0))
    put((0,"SEQEND"),(8,"OUTLINE"))
    for x,y,d,_ in p.holes_mm:
        put((0,"CIRCLE"),(8,"DRILL"),(10,x),(20,y),(30,0.),(40,d/2))
    for j,note in enumerate(text):
        put((0,"TEXT"),(8,"NOTES"),(10,x0),(20,y0-12.-j*7.),(30,0.),(40,3.5),(1,note))
    put((0,"ENDSEC"),(0,"EOF"))
    return ("\r\n".join(tags)+"\r\n").encode("ascii"),gate


def _inventory(manifest):
    body = manifest.to_dict()
    seal = body.pop("manifest_sha256")
    require(manifest.engineering_release is False and canonical_sha256(body) == seal,
            "unsealed fabrication inventory")
    parts = sorted((p for p in manifest.parts if not (p.ref_only or p.bom_exclude or
                    p.group.startswith(("10_", "11_")))), key=lambda p: p.part_key)
    keys = {p.part_key for p in parts}
    instances = [i for i in manifest.instances if i.part_key in keys]
    occurrences = {i.instance_id: i.part_key for i in instances}
    require(bool(parts) and len({p.part_no for p in parts}) == len(parts) and
            len(occurrences) == len(instances) == sum(p.instance_count for p in parts) and
            occurrences == {i:p.part_key for p in parts for i in p.instance_ids},
            "inconsistent part inventory")
    source = manifest.preflight_summary["source_details"]
    coupon = manifest.topology_tags.get("framing_mode") == "fixture" and "coupon" in source
    summary = {}
    for key, (clause, kinds) in (() if coupon else MODULES.items()):
        rows = [p for p in parts if p.kind in kinds]
        count = sum(p.instance_count for p in rows if p.kind == kinds[0])
        kg = math.fsum(p.instance_count*p.unit_mass_kg for p in rows)
        require(count > 0 and all(sum(p.instance_count for p in rows if p.kind == kind) ==
                count*(2 if kind.startswith("lock ") else 1) for kind in kinds),
                "incomplete safety module "+key)
        summary[key] = dict(count=count,mass_kg=round(kg,9),clause=clause)
    groups = list(_groups(parts))
    cuts = list(_cut_rows(groups))
    purchased = list(_purchase_rows(parts, instances, summary))
    kg_cut = math.fsum(float(r[CUT_FIELDS.index("total_mass_kg")]) for r in cuts)
    kg_buy = math.fsum(float(r[9]) for r in purchased if r[9] != "")
    mass = math.fsum(p.unit_mass_kg*p.instance_count for p in parts)
    require(abs(kg_cut+kg_buy-mass) < 1.e-6 and
            (abs(mass-manifest.expected_mass_kg) < 1.e-6 or
             (len(parts) < len(manifest.parts) and abs(math.fsum(
                 p.unit_mass_kg*p.instance_count for p in manifest.parts)-manifest.expected_mass_kg) < 1.e-6)),
            "shop and model mass differ")
    data = {"cut_list.csv": _csv(CUT_FIELDS,cuts),
            "purchased_bom.csv": _csv(PURCHASED_FIELDS,purchased)}
    legacy, sheets, index = {}, {}, []
    for g in groups:
        p, qty = g.part, len(g.ids)
        ident = p.mfg_drawing_id
        sheet = sheets[ident] = drawing(p, qty)
        record = dict(mfg_drawing_id=ident, category="plate" if ident.startswith("FAB-PL-") else "member",
                      kind=p.kind, quantity=qty, instance_ids=list(g.ids), part_keys=list(g.keys),
                      section_profile=p.section_profile, extrusion_mm=p.extrusion_mm,
                      template_to_representative_xyz={q.part_key:drawing_rotation(q,p) for q in g.templates},
                      part_nos=[q.part_no for q in g.templates], signature_sha256=g.signature,
                      cnc_mode=sheet.cut.mode, cnc_dxf=f"plates_cnc/{ident}.dxf",
                      part_drawing_dxf=f"part_drawings/{ident}.dxf",
                      part_drawing_pdf=f"part_drawings/{ident}.pdf",
                      part_drawing_svg=f"part_drawings/{ident}.svg",
                      cut_geometry_sha256=geometry_digest(sheet.cut.loops, sheet.cut.drills),
                      drawing_notes_sha256=canonical_sha256(
                          [drawing_formats.dxf_text(m.text) for m in sheet.marks if isinstance(m, Text)]),
                      dimensions=[dict(role=d.role,axis=d.axis,start=d.start,end=d.end) for d in sheet.dimensions],
                      engineering_release=False)
        index.append(record)
        if p.kind in DRAWING_PLATES:
            require(p.plate_end_axis in (0,1), "ambiguous drawing datum "+p.part_key)
            family = DRAWING_PLATES[p.kind][0]
            name = f"plates_fab/{family}_{ident}.dxf"
            data[name], limits = _plate_dxf(p, qty)
            legacy[name] = dict(family=family,part_no=p.part_no,part_key=p.part_key,
                                mfg_drawing_id=ident,qty=qty,through_holes=p.bore_count,**limits)
    require(coupon or REQUIRED_DRAWINGS <= {d["family"] for d in legacy.values()},
            "missing fabrication drawings")
    data["drawing_index.json"] = canonical_bytes(dict(manifest_sha256=seal, drawings=index,
                                                      engineering_release=False))+b"\n"
    data["drawing_index.csv"] = _csv(INDEX_FIELDS, (
        [value if isinstance(value, str) else canonical_json(value) for value in
         (row[k] for k in INDEX_FIELDS)] for row in index))
    pack = dict(schema=SCHEMA,engineering_release=False,design_id=manifest.design_id,
                manifest_sha256=seal,physics_sha256=manifest.physics_sha256,
                cut_list_csv="cut_list.csv",purchased_bom_csv="purchased_bom.csv",
                drawing_index_json="drawing_index.json",drawing_index_csv="drawing_index.csv",
                consistency_audit_json=AUDIT,plates_cnc_dir="plates_cnc",part_drawings_dir="part_drawings",
                plates_fab_dir="plates_fab",plates_fab_dxf_files=sorted(legacy),
                safety_modules_summary=summary,plate_details=legacy,
                trim_policy_mm=dict(square_per_blank=SQUARE_TRIM_MM, miter_per_blank=MITER_TRIM_MM,
                                    aliases_of_saw_blank_length_mm=["stock_length_mm","length_mm"]),
                mass_balance_kg=dict(cut=round(kg_cut,9),purchased_modelled=round(kg_buy,9),
                                     assembly=round(mass,6)),
                cut_rows=len(cuts),purchased_rows=len(purchased),vehicle_instances=len(instances),
                excluded_instances=len(manifest.instances)-len(instances),
                instance_ids_sha256=canonical_sha256(sorted(occurrences)),
                source_tables_sha256=table_digest(data),
                unmodelled_item_codes=[r[0] for r in purchased if r[9]==""])
    if not coupon:
        pack.update(normative_waivers=source["normative_waivers"],
                    normative_status=source["norm_gates"]["normative_status"],
                    safety_preflight=source["safety_preflight"],bridge_reference=source["bridge_reference"])
    if "safety_weight" in source:
        proof = source["safety_weight"]
        require(proof["engineering_release"] is False and abs(proof["mass_kg"]-
                math.fsum(d["mass_kg"] for d in summary.values()))<1.e-6,"FEA safety weight mismatch")
        pack["safety_weight"]=proof
    return pack, data, sheets


def _payload(manifest):
    pack, data, sheets = _inventory(manifest)
    for ident, sheet in sheets.items():
        data[f"plates_cnc/{ident}.dxf"] = drawing_formats.dxf(sheet.cut)
        data[f"part_drawings/{ident}.dxf"] = drawing_formats.dxf(sheet.cut, sheet)
        data[f"part_drawings/{ident}.svg"] = drawing_formats.svg(sheet)
        data[f"part_drawings/{ident}.pdf"] = drawing_formats.pdf(sheet)
    return pack, data


def _folder(output_dir, *, source=False):
    path = Path(output_dir)
    if path.name==MANIFEST:
        path = path.parent
    # A relocated input is identified by its own manifest. Writers always
    # publish under manufacturing/, even if a parent holds another manifest.
    if path.name!="manufacturing" and not (source and (path/MANIFEST).is_file()):
        path = path/"manufacturing"
    require(path.is_absolute() and path.drive.upper()=="E:" and ".." not in path.parts
            and path.resolve()==path and "初始模型" not in path.parts,
            "manufacturing output requires a direct E: directory")
    return path


def _files(folder, directories):
    """Enumerate on disk before following any names supplied by a manifest."""
    require(folder.is_dir() and folder.resolve() == folder, "missing or redirected manufacturing folder")
    data = {}
    def read_one(path):
        require(path.is_file() and not path.is_symlink() and path.resolve() == path,
                "missing or redirected manufacturing file "+path.name)
        data[path.relative_to(folder).as_posix()] = path.read_bytes()
    for path in folder.iterdir():
        if path.name in directories:
            require(path.is_dir() and path.resolve() == path, "redirected DXF folder")
            for file in path.iterdir():
                read_one(file)
        else:
            read_one(path)
    require(all((folder/name).is_dir() for name in directories), "missing manufacturing directory")
    require(MANIFEST in data, "missing manufacturing manifest")
    return data


def _read(folder):
    data = _files(folder, DIRECTORIES)
    pack = read_json(data.pop(MANIFEST))
    body = dict(pack)
    seal = body.pop("pack_sha256", None)
    require(pack.get("schema") == SCHEMA and pack.get("engineering_release") is False
            and canonical_sha256(body) == seal, "invalid manufacturing pack seal")
    legacy = set(pack["plates_fab_dxf_files"])
    require(pack["cut_list_csv"] == "cut_list.csv" and pack["purchased_bom_csv"] == "purchased_bom.csv"
            and pack["plates_fab_dir"] == "plates_fab" and set(pack["plate_details"]) == legacy
            and pack["plates_cnc_dir"] == "plates_cnc" and pack["part_drawings_dir"] == "part_drawings"
            and pack["drawing_index_json"] == "drawing_index.json"
            and pack["drawing_index_csv"] == "drawing_index.csv" and pack["consistency_audit_json"] == AUDIT
            and all(name.startswith("plates_fab/") and name.endswith(".dxf") for name in legacy),
            "inconsistent manufacturing inventory")
    return pack, data


def _digests(pack, data):
    require(set(data) == set(pack["file_sha256"]), "missing or additional manufacturing files")
    for name, buf in sorted(data.items()):
        require(sha256(buf).hexdigest() == pack["file_sha256"][name],
                "manufacturing digest mismatch "+name)


def _compare_model(manifest, pack):
    expected, _, _ = _inventory(manifest)
    require(expected == {k:v for k,v in pack.items() if k not in ("pack_sha256","file_sha256")},
            "3D manifest differs from fabrication inventory")


def audit_3d_2d_bom_consistency(manifest: SwAssemblyManifest, output_dir):
    """Audit the files against a freshly projected 3D inventory without CAD.

    A valid sealed report is read-only. If missing, recreate it only when the
    recomputed report matches its original digest. Never overwrite good evidence
    when auditing a damaged pack or when given a different vehicle.
    """
    folder = _folder(output_dir)
    try:
        pack, data = _read(folder)
        _compare_model(manifest,pack)
        stored = data.pop(AUDIT, None)
        report = readback(pack,data)
        raw = canonical_bytes(report)+b"\n"
        data[AUDIT] = raw if stored is None else stored
        _digests(pack,data)
        require(data[AUDIT] == raw, "consistency audit mismatch")
        if stored is None:
            with (folder/AUDIT).open("xb") as stream:
                stream.write(raw)
        return report
    except (ValueError, KeyError, IndexError, TypeError, OSError, ArithmeticError, csv.Error,
            ElementTree.ParseError) as exc:
        return dict(passed=False,status="FAIL",engineering_release=False,errors=[str(exc)])


def _verify(folder, manifest=None):
    pack, data = _read(folder)
    _digests(pack,data)
    if manifest is not None:
        _compare_model(manifest,pack)
    require(AUDIT in data, "missing consistency audit")
    stored = data.pop(AUDIT)
    require(stored == canonical_bytes(readback(pack,data))+b"\n", "consistency audit mismatch")
    return pack


def verify_manufacturing_pack(output_dir, manifest=None):
    """Verify the seal, all files, semantic readback and optionally the original 3D source."""
    try:
        return _verify(_folder(output_dir, source=True),manifest)
    except (KeyError, IndexError, TypeError, csv.Error, ElementTree.ParseError) as exc:
        raise ValueError(f"malformed manufacturing pack: {exc}") from exc


def export_manufacturing_pack(manifest: SwAssemblyManifest, output_dir):
    """Publish the complete, sealed fabrication pack, including its audit."""
    folder = _folder(output_dir)
    pack, data = _payload(manifest)
    data[AUDIT] = canonical_bytes(readback(pack,data))+b"\n"
    return _publish(folder, pack, data, DIRECTORIES, _verify)


def export_legacy_manufacturing_pack(manifest: SwAssemblyManifest, source_dir, output_dir):
    """Project an audited pack into a separate directory for the V4 delivery importer.

    Its strict inventory accepts only two CSVs and plates_fab. Retain exactly
    those bytes, the full pack's identity and the corrected blank lengths.
    """
    source, target = _folder(source_dir, source=True), _folder(output_dir)
    require(not source.is_relative_to(target) and not target.is_relative_to(source),
            "legacy and full manufacturing folders must be disjoint")
    full = verify_manufacturing_pack(source, manifest)
    require(full["plates_fab_dxf_files"], "no V4 plate drawings")
    omit = {"file_sha256", "pack_sha256", "source_tables_sha256", "drawing_index_csv",
            "drawing_index_json", "consistency_audit_json", "plates_cnc_dir", "part_drawings_dir"}
    pack = {k:v for k,v in full.items() if k not in omit}
    pack["full_pack_sha256"] = full["pack_sha256"]
    names = ["cut_list.csv", "purchased_bom.csv", *full["plates_fab_dxf_files"]]
    data = {k:(source/k).read_bytes() for k in names}
    require(all(sha256(buf).hexdigest() == full["file_sha256"][k] for k,buf in data.items()),
            "source changed during legacy export")
    def verify(folder):
        require(_files(folder, ("plates_fab",)) == data, "legacy projection differs from source")
        return pack
    return _publish(target, pack, data, ("plates_fab",), verify)


def _publish(folder, pack, data, directories, verify):
    """Publish once by directory rename. Identical replay is read-only."""
    pack["file_sha256"] = {name:sha256(buf).hexdigest() for name,buf in data.items()}
    pack["pack_sha256"] = canonical_sha256(pack)
    data[MANIFEST] = canonical_bytes(pack)+b"\n"
    if folder.exists() and any(folder.iterdir()):
        require(verify(folder) == pack, "different manufacturing package already exists")
        return pack
    folder.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(prefix=".v4-mfg-",dir=folder.parent) as tmp:
        stage = Path(tmp)/"manufacturing"
        for directory in directories:
            (stage/directory).mkdir(parents=True)
        for name,buf in data.items():
            path = stage/name
            require(path.resolve()==path and path.is_relative_to(stage),"unsafe shop filename")
            with path.open("xb") as fh:
                fh.write(buf)
        require(verify(stage)==pack,"staged manufacturing pack mismatch")
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()
        stage.rename(folder)
    require(verify(folder)==pack,"manufacturing publication mismatch")
    return pack


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Export a sealed vehicle manifest without a CAD session")
    parser.add_argument("manifest",type=Path)
    parser.add_argument("output_dir",type=Path)
    args=parser.parse_args()
    model=SwAssemblyManifest.from_json(args.manifest.read_text(encoding="utf-8-sig"))
    print(export_manufacturing_pack(model,args.output_dir)["pack_sha256"])
