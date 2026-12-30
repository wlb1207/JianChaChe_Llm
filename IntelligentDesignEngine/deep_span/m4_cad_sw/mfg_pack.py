"""V4-MFG-PACK-1. Standard library only, no CAD session or geometry kernel.

Paths in the manifest are relative to its parent. pack_sha256 covers the
canonical manifest without that one field, including every payload digest.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__=="__main__" and not __package__:
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    __package__="m4_cad_sw"

from .hierarchy import journal_pairs, require
from .manufacturing import A4, BOUGHT, BOLT, IP, M20, M20_PARTS, STAINLESS, catalogue, norm_gates
from .schema import SwAssemblyManifest, canonical_bytes, canonical_sha256

MODULES = catalogue.MODULES
DRAWING_PLATES = norm_gates.DRAWING_PLATES
SCHEMA = "V4-MFG-PACK-1"
MANIFEST = "manufacturing_pack_manifest.json"
CUT_FIELDS = ("part_key,part_no,zone,section_spec,standard_code,material_grade,length_mm,"
              "cut_angle_start_deg,cut_angle_end_deg,qty,unit_mass_kg,total_mass_kg,"
              "weld_grade,coating_spec,clause_ids").split(",")
PURCHASED_FIELDS = ("item_code,name,category,spec_model,standard_code,grade_or_rating,qty,"
                    "unit,unit_mass_kg,total_mass_kg,clause_ids,notes").split(",")
REQUIRED_DRAWINGS = {v[0] for v in DRAWING_PLATES.values()}-{"rail_end_buffer_bracket"}


def _csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream,lineterminator="\r\n")
    writer.writerow(fields)
    for row in rows:
        require(len(row)==len(fields),"shop row column count")
        writer.writerow(row)
    return stream.getvalue().encode("utf-8-sig")


def _cut_rows(parts):
    for p in parts:
        if p.kind not in BOUGHT:
            yield (p.part_key,p.part_no,p.zone,p.section_spec,p.standard_code,p.material_grade,
                   f"{p.stock_length_mm:.6f}",*(f"{v:.6f}" for v in p.cut_angles_deg),
                   p.instance_count,f"{p.unit_mass_kg:.10f}",f"{p.unit_mass_kg*p.instance_count:.10f}",
                   p.weld_grade,p.coating_spec," | ".join(p.norm_clause_ids))


def _bolt_sets(parts, instances):
    """Each shank owns one coaxial head and nut. Retain the two different grip lengths."""
    index = {k:p for p in parts if p.kind in M20_PARTS for k in p.instance_ids}
    hardware = [i for i in instances if i.instance_id in index]
    positions = {i.instance_id:i.world_bounds_mm for i in hardware}
    by_shank = defaultdict(list)
    for child,shaft in journal_pairs(hardware).items():
        by_shank[shaft].append(child)
    sets = Counter()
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
        sets[lock,round(grip,6),mass] += 1
    require(3*sum(sets.values())==len(index),"unassigned M20 geometry")
    for i,((lock,grip,mass),n) in enumerate(sorted(sets.items()),1):
        clause = MODULES["wind_lock_clamps"][0] if lock else "GB 50017—2017 第11章"
        yield (f"M20-{i:02d}","M20 高强螺栓连接副","驻车锁座" if lock else "拼接法兰",
               f"M20 夹持厚度 {grip:g} mm",BOLT,M20,n,"套",f"{mass:.10f}",f"{mass*n:.10f}",
               clause+" | "+BOLT,"按杆、头、螺母净实体计重。订货长度、配套垫圈及预拉力待确认")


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
               " | ".join(p.norm_clause_ids),note or p.part_key)
    def boundary(code,name,category,spec,standard,grade,count,clause,unit="套"):
        return (code,name,category,spec,standard,grade,count,unit,"","",clause,
                "采购接口，未建模质量留空。数量及规格须在订货前确认")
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


def _plate_dxf(p):
    """Closed AC1009 polyline in the native sketch frame. No scale or mirror."""
    loop = p.contours_mm[0]
    gate = norm_gates.drilled_plate_gate(p.kind,loop,p.holes_mm,p.extrusion_mm,p.plate_end_axis)
    x0,y0 = min(x for x,y in loop), min(y for x,y in loop)
    w,h = max(x for x,y in loop)-x0, max(y for x,y in loop)-y0
    text = (f"{p.part_no}   {DRAWING_PLATES[p.kind][0].upper()}   {p.material_grade}   PL {p.extrusion_mm:g} MM",
            f"BLANK {w:g} X {h:g} X {p.extrusion_mm:g} MM    QTY {p.instance_count}",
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


def _payload(manifest):
    body = manifest.to_dict()
    seal = body.pop("manifest_sha256")
    require(manifest.engineering_release is False and canonical_sha256(body)==seal,
            "unsealed fabrication inventory")
    parts = [p for p in manifest.parts if not p.ref_only and not p.bom_exclude]
    require(len(parts)==len(manifest.parts) and bool(parts),"use a vehicle-only manifest")
    stock = Counter(i.part_key for i in manifest.instances)
    require(stock==Counter({p.part_key:p.instance_count for p in parts}) and
            len({p.part_no for p in parts})==len(parts),"inconsistent part inventory")
    summary = {}
    for key,(clause,kinds) in MODULES.items():
        rows = [p for p in parts if p.kind in kinds]
        count = sum(p.instance_count for p in rows if p.kind==kinds[0])
        kg = math.fsum(p.instance_count*p.unit_mass_kg for p in rows)
        require(count>0 and all(sum(p.instance_count for p in rows if p.kind==kind)==
                count*(2 if kind.startswith("lock ") else 1) for kind in kinds),
                "incomplete safety module "+key)
        summary[key] = dict(count=count,mass_kg=round(kg,9),clause=clause)
    cuts = list(_cut_rows(parts))
    purchased = list(_purchase_rows(parts,manifest.instances,summary))
    kg_cut = math.fsum(float(r[11]) for r in cuts)
    kg_buy = math.fsum(float(r[9]) for r in purchased if r[9]!="")
    require(abs(kg_cut+kg_buy-manifest.expected_mass_kg)<1.e-6,"shop and model mass differ")
    data = {"cut_list.csv":_csv(CUT_FIELDS,cuts),
            "purchased_bom.csv":_csv(PURCHASED_FIELDS,purchased)}
    drawings = {}
    for p in parts:
        if p.kind in DRAWING_PLATES:
            family = DRAWING_PLATES[p.kind][0]
            name = f"plates_fab/{family}_{p.part_no}.dxf"
            data[name],limits = _plate_dxf(p)
            drawings[name] = dict(family=family,part_no=p.part_no,part_key=p.part_key,
                                  qty=p.instance_count,through_holes=p.bore_count,**limits)
    require(REQUIRED_DRAWINGS<={d["family"] for d in drawings.values()},"missing fabrication drawings")
    source = manifest.preflight_summary["source_details"]
    pack = dict(schema=SCHEMA,engineering_release=False,design_id=manifest.design_id,
                manifest_sha256=seal,physics_sha256=manifest.physics_sha256,
                cut_list_csv="cut_list.csv",purchased_bom_csv="purchased_bom.csv",
                plates_fab_dir="plates_fab",plates_fab_dxf_files=sorted(drawings),
                safety_modules_summary=summary,plate_details=drawings,
                normative_waivers=source["normative_waivers"],normative_status=source["norm_gates"]["normative_status"],
                safety_preflight=source["safety_preflight"],
                bridge_reference=source["bridge_reference"],
                mass_balance_kg=dict(cut=round(kg_cut,9),purchased_modelled=round(kg_buy,9),
                                     assembly=manifest.expected_mass_kg),
                cut_rows=len(cuts),purchased_rows=len(purchased),
                unmodelled_item_codes=[r[0] for r in purchased if r[9]==""],
                file_sha256={name:sha256(buf).hexdigest() for name,buf in data.items()})
    if "safety_weight" in source:
        proof = source["safety_weight"]
        require(proof["engineering_release"] is False and abs(proof["mass_kg"]-
                math.fsum(d["mass_kg"] for d in summary.values()))<1.e-6,"FEA safety weight mismatch")
        pack["safety_weight"]=proof
    pack["pack_sha256"] = canonical_sha256(pack)
    data[MANIFEST] = canonical_bytes(pack)+b"\n"
    return pack,data


def _folder(output_dir):
    path = Path(output_dir)
    if path.name==MANIFEST:
        path = path.parent
    if path.name!="manufacturing":
        path = path/"manufacturing"
    require(path.is_absolute() and path.drive.upper()=="E:" and ".." not in path.parts
            and path.resolve()==path and "初始模型" not in path.parts,
            "manufacturing output requires a direct E: directory")
    return path


def _verify(folder):
    path = folder/MANIFEST
    require(path.resolve()==path and path.is_file(),"missing or redirected manufacturing manifest")
    pack = json.loads(path.read_text("utf8"))
    body = dict(pack)
    seal = body.pop("pack_sha256",None)
    require(pack.get("schema")==SCHEMA and pack.get("engineering_release") is False
            and canonical_sha256(body)==seal,"invalid manufacturing pack seal")
    expected = set(pack["file_sha256"])
    drawings = set(pack["plates_fab_dxf_files"])
    require(pack["cut_list_csv"]=="cut_list.csv" and pack["purchased_bom_csv"]=="purchased_bom.csv"
            and pack["plates_fab_dir"]=="plates_fab" and set(pack["plate_details"])==drawings
            and expected=={"cut_list.csv","purchased_bom.csv"}|drawings
            and all(name.startswith("plates_fab/") and name.endswith(".dxf") for name in drawings),
            "inconsistent manufacturing inventory")
    require((folder/"plates_fab").resolve()==folder/"plates_fab","redirected DXF folder")
    actual = {f.name for f in folder.iterdir()}-{"plates_fab",MANIFEST}
    actual.update("plates_fab/"+f.name for f in (folder/"plates_fab").iterdir())
    require(expected==actual,"missing or additional manufacturing files")
    for name in sorted(expected):
        path = folder/name
        require(path.resolve()==path and path.is_file() and
                sha256(path.read_bytes()).hexdigest()==pack["file_sha256"][name],
                "manufacturing digest mismatch "+name)
    return pack


def verify_manufacturing_pack(output_dir):
    """Read back every file, reject missing, extra, redirected or changed payloads."""
    return _verify(_folder(output_dir))


def export_manufacturing_pack(manifest: SwAssemblyManifest, output_dir):
    """Publish once by directory rename. Identical replay is read-only."""
    folder = _folder(output_dir)
    pack,data = _payload(manifest)
    if folder.exists() and any(folder.iterdir()):
        require(_verify(folder)==pack,"different manufacturing package already exists")
        return pack
    folder.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(prefix=".v4-mfg-",dir=folder.parent) as tmp:
        stage = Path(tmp)/"manufacturing"
        (stage/"plates_fab").mkdir(parents=True)
        for name,buf in data.items():
            path = stage/name
            require(path.resolve()==path and path.is_relative_to(stage),"unsafe shop filename")
            with path.open("xb") as fh:
                fh.write(buf)
        require(_verify(stage)==pack,"staged manufacturing pack mismatch")
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()
        stage.rename(folder)
    require(_verify(folder)==pack,"manufacturing publication mismatch")
    return pack


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Export a sealed vehicle manifest without a CAD session")
    parser.add_argument("manifest",type=Path)
    parser.add_argument("output_dir",type=Path)
    args=parser.parse_args()
    model=SwAssemblyManifest.from_json(args.manifest.read_text(encoding="utf-8-sig"))
    print(export_manufacturing_pack(model,args.output_dir)["pack_sha256"])
