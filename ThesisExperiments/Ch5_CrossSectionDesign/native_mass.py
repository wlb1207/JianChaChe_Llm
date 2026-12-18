"""Closed-copy SolidWorks mass metrology and local material assignment for Wave 2C."""
from collections import defaultdict
from pathlib import Path
import json
import math
from xml.etree import ElementTree as ET

from mass_accounts import cad_ledger, material_for, native_cards
from section_materials import material_cards
from wave2_native import TOP, digest, save

BODIES = r'''Sub main()
Dim sw As Object, doc As Object, fs As Object, output As Object
Dim components As Variant, c As Object, bodies As Variant, body As Object, part As Object
Dim i As Long, j As Long, name As String, config As String, db As String, mat As String
Dim m As Variant, a As Variant, x As Double, y As Double, z As Double, p As Variant
Dim face As Object, surface As Object, k As Long
Set sw=Application.SldWorks
Set doc=sw.ActiveDoc
Set fs=CreateObject("Scripting.FileSystemObject")
Set output=fs.CreateTextFile("DESTINATION",True,True)
On Error GoTo failed
output.WriteLine "DOCUMENT" & vbTab & doc.GetPathName
components=doc.GetComponents(False)
For i=LBound(components) To UBound(components)
Set c=components(i)
If c.GetSuppression <> 0 Then
bodies=c.GetBodies2(0)
If Not IsEmpty(bodies) Then
Set part=c.GetModelDoc2
config=c.ReferencedConfiguration
db=""
mat=part.GetMaterialPropertyName2(config,db)
name=c.Name2
a=c.Transform2.ArrayData
output.WriteLine "PART" & vbTab & name & vbTab & c.GetPathName & vbTab & config & vbTab & mat & vbTab & db
For j=LBound(bodies) To UBound(bodies)
Set body=bodies(j)
m=body.GetMassProperties(1#)
x=a(0)*m(0)+a(3)*m(1)+a(6)*m(2)+a(9)
y=a(1)*m(0)+a(4)*m(1)+a(7)*m(2)+a(10)
z=a(2)*m(0)+a(5)*m(1)+a(8)*m(2)+a(11)
output.WriteLine "BODY" & vbTab & CStr(j) & vbTab & CStr(m(3)*1000000000#) & vbTab & CStr(x*1000) & vbTab & CStr(y*1000) & vbTab & CStr(z*1000)
If InStr(name,ChrW(33457) & ChrW(32441) & ChrW(26495))>0 Then
Set face=body.GetFirstFace
Do While Not face Is Nothing
Set surface=face.GetSurface
If surface.IsPlane And face.GetArea > 0.005 Then
p=surface.PlaneParams
output.WriteLine "PLANE" & vbTab & CStr(p(0)) & vbTab & CStr(p(1)) & vbTab & CStr(p(2)) & vbTab & CStr((p(0)*p(3)+p(1)*p(4)+p(2)*p(5))*1000) & vbTab & CStr(face.GetArea*1000000#)
End If
Set face=face.GetNextFace
Loop
End If
Next j
End If
End If
Next i
output.WriteLine "COMPLETE" & vbTab & CStr(UBound(components)-LBound(components)+1)
output.Close
Exit Sub
failed:
output.WriteLine "ERROR" & vbTab & CStr(Err.Number) & vbTab & Err.Description & vbTab & name
output.Close
End Sub
'''


def parse_rows(lines, root):
    rows=[]
    for line in lines[1:-1]:
        kind, *data = line.split("\t")
        if kind=="PART":
            name,raw,cfg,material,db=data
            path=Path(raw).resolve()
            if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower()!=".sldprt":
                raise ValueError("Missing local part")
            rows.append(dict(name=name,file=path.relative_to(root).as_posix(),configuration=cfg,
                             material=material,database=db,bodies=[],volume_mm3=0.,flats=[]))
        elif kind=="BODY":
            i,vol,x,y,z=data
            rows[-1]["volume_mm3"]+=float(vol)
            rows[-1]["bodies"].append(dict(id=int(i),volume_mm3=float(vol),centroid_mm=list(map(float,(x,y,z)))))
        elif kind=="PLANE":
            rows[-1]["flats"].append(list(map(float,data)))
        else:
            raise ValueError("Incomplete B-rep mass records")
    return rows


def plate_thickness(rows, design):
    """Read the largest opposed parallel broad faces, including the folded tread."""
    profile=design.get("material_profile",{})
    mid,stair,kick=profile.get("plate_mm",[4.,4.,4.])
    values=[]
    for row in rows:
        name = row["name"]
        if "花纹板" not in name:
            continue
        check=mid if "/35-花纹板" in name else profile.get("p16_mm",stair) if (
            name.startswith("桁架3") and "/16-花纹板" in name) else stair if (
            name.startswith("桁架2") and any("/"+str(k)+"-花纹板" in name for k in (11,17,18))) else kick
        flats=row["flats"]
        pairs=[]
        for j,a in enumerate(flats):
            for b in flats[:j]:
                sign=sum(x*y for x,y in zip(a[:3],b[:3]))
                if abs(abs(sign)-1.)<1e-7:
                    t=abs(a[3]-sign*b[3])
                    if t>.05:
                        pairs.append((min(a[4],b[4]),t))
        area,mm=max(pairs,default=(0.,-1.))
        values.append(dict(name=name,measured_mm=mm,nominal_mm=check,witness_mm2=area,ok=abs(mm-check)<.01))
    if not values:
        raise ValueError("No active plate instances")
    return values


def database(root,codes):
    """Match SolidWorksMaterialLibraryService SI properties, without editing user search paths."""
    target=root/"Wave2C.sldmat"
    if target.exists() or target.resolve()!=target:
        raise FileExistsError(target)
    xml=ET.Element("mstns:materials",{"xmlns:mstns":"http://www.solidworks.com/sldmaterials",
                 "xmlns:msdata":"urn:schemas-microsoft-com:xml-msdata","xmlns:xsi":"http://www.w3.org/2001/XMLSchema-instance",
                 "xmlns:sldcolorswatch":"http://www.solidworks.com/sldcolorswatch","version":"2008.03"})
    curves=ET.SubElement(xml,"curves",id="curve0")
    for x in ("1.0","2.0","3.0"):
        ET.SubElement(curves,"point",x=x,y="1.0")
    group=ET.SubElement(xml,"classification",name="Wave2C")
    catalog=material_cards()
    for i,code in enumerate(sorted(codes),5001):
        card=catalog[code]
        item=ET.SubElement(group,"material",name=code,matid=str(i),description=card["standardRef"],envdata="0")
        props=ET.SubElement(item,"physicalproperties")
        E=card["elasticModulusMpa"]*1.e6
        nu=card["poissonRatio"]
        values=dict(EX=E,NUXY=nu,GXY=E/(2*(1+nu)),DENS=card["densityKgPerM3"],
                    SIGXT=card["tensileStrengthMpa"]*1.e6,SIGYLD=card["yieldStrengthMpa"]*1.e6)
        for k,value in values.items():
            ET.SubElement(props,k,displayname=k,value=f"{value:.9f}")
        shaders=ET.SubElement(item,"shaders")
        path=(r"\metal\aluminum\satin finish aluminum.p2m" if card["family"]=="Aluminum" else
              r"\metal\steel\matte steel.p2m")
        ET.SubElement(shaders,"pwshader2",path=path,name=Path(path).stem,isNewShader="1")
        ET.SubElement(shaders,"cgshader2",name="defaultplastic")
        swatch=ET.SubElement(item,"swatchcolor",RGB="C6CFD8")
        ET.SubElement(swatch,"sldcolorswatch:Optical",Ambient="1.000000",Transparency="0.000000",
                      Diffuse="1.000000",Specularity="0.650000",Shininess="0.350000",Emission="0.000000")
        ET.SubElement(item,"xhatch",name="ANSI32",angle="0.0",scale="1.0")
    ET.indent(xml)
    with target.open("xb") as f:
        f.write(('<?xml version="1.0" encoding="utf-16"?>\r\n'+ET.tostring(xml,encoding="unicode")).encode("utf16"))
    return target


def match_database(path,codes):
    """Check a registered library against all applicable mechanical properties in SI."""
    catalog=material_cards()
    remaining=set(codes)
    for item in ET.parse(path).getroot().iter("material"):
        code=item.get("name")
        if code not in codes:
            continue
        card=catalog[code.upper()]
        values={p.tag:float(p.attrib["value"]) for p in item.find("physicalproperties")}
        target=dict(EX=card["elasticModulusMpa"]*1.e6,NUXY=card["poissonRatio"],DENS=card["densityKgPerM3"],
                    SIGYLD=card["yieldStrengthMpa"]*1.e6,SIGXT=card["tensileStrengthMpa"]*1.e6)
        if code not in remaining or not all(math.isclose(values.get(k,-1.),v,rel_tol=1.e-9) for k,v in target.items()):
            raise ValueError(("Duplicate or conflicting registered material",code))
        remaining.remove(code)
    if remaining:
        raise ValueError(("Missing exact registered grade",sorted(remaining)))


def registered_database(sw,g,root,codes):
    """Use a verified registered project library, leaving application preferences untouched."""
    matches=[]
    for path in g._get(sw,"GetMaterialDatabases") or ():
        candidate=Path(path)
        if candidate.name.lower()!="sanliu_gb_materials.sldmat" or not candidate.is_file():
            continue
        try:
            match_database(candidate,codes)
        except ValueError:
            continue
        matches.append(candidate)
    if len(matches)!=1:
        # SW may support a standalone library on other installations.
        # Assignment is always gated by an actual saved-property reread.
        local=database(root,codes)
        return local,local
    path=matches[0]
    local=root/path.name
    if local.resolve()!=local:
        raise ValueError("External material snapshot")
    with local.open("xb") as stream:
        stream.write(path.read_bytes())
    if digest(path)!=digest(local):
        raise RuntimeError("Material library changed while freezing")
    return path,local


def set_materials(sw,g,root,design):
    """Assign only directly referenced, locally resolved configurations in a fresh study copy."""
    from native_edit_audit import _bind, _verify_dependencies
    import pythoncom
    import win32com.client
    from wave2c_native import ROOT
    if root.parent!=ROOT or root.resolve()!=root or (root/"design.json").exists():
        raise ValueError("Material edits restricted to a new local 2C build")
    _verify_dependencies(sw,g,root,TOP)
    top=_bind(sw,g,root/TOP)
    cards=native_cards(design)
    inputs={}
    for c in top.GetComponents(False) or ():
        if not g._get(c,"GetSuppression"):
            continue
        path=Path(g._get(c,"GetPathName")).resolve()
        if path.suffix.lower()!=".sldprt":
            continue
        doc=g._get(c,"GetModelDoc2")
        name=str(g._get(c,"Name2"))
        cfg=str(g._get(c,"ReferencedConfiguration"))
        if not path.is_relative_to(root) or Path(g._get(doc,"GetPathName")).resolve()!=path:
            raise RuntimeError("Material target outside copy")
        code=material_for(name,cards)[0]
        if inputs.setdefault((path,cfg),(doc,code))[1]!=code:
            raise ValueError("Part configuration shared across incompatible materials")
    db,snapshot=registered_database(sw,g,root,{code for _,code in inputs.values()})
    print("MATERIAL_CONFIGURATIONS",len(inputs),sorted({v[1] for v in inputs.values()}),flush=True)
    saved=[]
    for (path,cfg),(doc,code) in inputs.items():
        out=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BSTR,"")
        doc.SetMaterialPropertyName2(cfg,str(db),code)
        current=doc.GetMaterialPropertyName2(cfg,out)
        if current!=code and len([p for p,c in inputs if p==path])==1 and str(
                g._get(g._get(doc.ConfigurationManager,"ActiveConfiguration"),"Name"))==cfg:
            doc.SetMaterialPropertyName2("",str(db),code)
            current=doc.GetMaterialPropertyName2(cfg,out)
        if current!=code:
            raise RuntimeError(("Material assignment rejected",path,cfg,current,code))
        e,w=g.int_ref(),g.int_ref()
        if not doc.Save3(1,e,w) or e.value:
            raise RuntimeError(("Material save",path,e.value))
        saved.append(dict(file=path.relative_to(root).as_posix(),config=cfg,material=current,database=out.value))
        if len(saved)%20==0:
            print("SAVED_MATERIALS",len(saved),len(inputs),flush=True)
    if digest(db)!=digest(snapshot):
        raise RuntimeError("Material source changed during application")
    save(root/"placement_evidence/material_writes.json",dict(database_sha256=digest(db),source=str(db),
         snapshot=snapshot.name,writes=saved))
    sw.CloseAllDocuments(True)
    if g._get(sw,"GetDocumentCount"):
        raise RuntimeError("Unclosed material documents")


def collect(sw,g,root,design,directory):
    from native_edit_audit import cad_files
    path=root/TOP
    before=cad_files(root)
    # Resolve the sandboxed dependencies before opening the large assembly.
    # Load its two trusses read-only first to avoid an all-at-once SW 2018 load.
    from wave2_native import TRUSS1, TRUSS2
    for assembly in sorted(root.rglob("*.SLDASM")):
        if assembly.name.startswith("~$"):
            continue
        for name in (sw.GetDocumentDependencies2(str(assembly),False,True,False) or ())[1::2]:
            if not name or not Path(name).resolve().is_relative_to(root):
                raise RuntimeError("External CAD reference before mass inspection")
    for rel in (TRUSS1,TRUSS2):
        e,w=g.int_ref(),g.int_ref()
        print("MASS_PRELOAD",rel.name,flush=True)
        sub=sw.OpenDoc6(str(root/rel),2,67,"",e,w)
        if (not sub or e.value or Path(g._get(sub,"GetPathName")).resolve()!=root/rel
                or not g._get(sub,"IsOpenedReadOnly")):
            raise RuntimeError(("Mass readback truss",rel.name,e.value))
        sub.Visible=True
        g.fully_resolve(sub)
    e,w=g.int_ref(),g.int_ref()
    print("MASS_ASSEMBLY",path.name,flush=True)
    doc=sw.OpenDoc6(str(path),2,67,"",e,w)
    if not doc or e.value or Path(g._get(doc,"GetPathName")).resolve()!=path or not g._get(doc,"IsOpenedReadOnly"):
        raise ValueError("A local read-only top assembly is required")
    from native_edit_audit import _activate
    _activate(sw,g,doc)
    g.fully_resolve(doc)
    if not doc.ForceRebuild3(False):
        raise RuntimeError("Mass rebuild")
    ledger=collect_open(sw,g,doc,root,design,directory)
    sw.CloseAllDocuments(True)
    if before!=cad_files(root):
        raise RuntimeError("Read-only inspection changed files")
    return ledger


def collect_open(sw,g,doc,root,design,directory):
    """Take off the same resolved, rebuilt read-only assembly used for the geometry proof."""
    from native_feature_audit import run
    path=root/TOP
    if (Path(g._get(doc,"GetPathName")).resolve()!=path or not g._get(doc,"IsOpenedReadOnly")
            or directory.resolve()!=directory or not directory.is_relative_to(root/"placement_evidence")):
        raise ValueError("Unexpected measurement target")
    run(sw,doc,directory,"mass_bodies",BODIES)
    mp=g._get(doc.Extension,"CreateMassProperty")
    volume=float(g._get(mp,"Volume"))*1.e9
    mass=float(g._get(mp,"Mass"))
    save(directory/"measured.json",dict(mass_kg=mass,volume_mm3=volume,assembly_sha256=digest(path),
         body_tsv_sha256=digest(directory/"mass_bodies.tsv"),pid=g._get(sw,"GetProcessID"),revision=g._get(sw,"RevisionNumber")))
    return finish(root,design,directory)


def replay(root,design,directory):
    """Independently rebuild the ledger from the read-only mass/face table."""
    from design_contract import design_hash
    measured=json.loads((directory/"measured.json").read_bytes())
    tsv=directory/"mass_bodies.tsv"
    if measured["body_tsv_sha256"]!=digest(tsv) or measured["assembly_sha256"]!=digest(root/TOP):
        raise ValueError("Stale CAD mass source")
    lines=tsv.read_text("utf16").splitlines()
    if lines[0]!="DOCUMENT\t"+str(root/TOP) or not lines[-1].startswith("COMPLETE\t"):
        raise RuntimeError("Unclosed mass table")
    rows=parse_rows(lines,root)
    plates=plate_thickness(rows,design)
    expected=bool(design.get("material_profile")) or (root/"placement_evidence/material_writes.json").is_file()
    ledger=cad_ledger(rows,design,require_written=expected,assembly_volume_mm3=measured["volume_mm3"],
                      native_mass_kg=measured["mass_kg"])
    table=(root/"placement_evidence"/"adaptive_body_extremes.tsv")
    if design.get("custom_outer_flat_mm"):
        table=root/"placement_evidence"/"concept"/"concept_extrema.tsv"
    ledger.update(design_sha256=design_hash(design),measurement=measured,plates=plates,
                  extremes_sha256=digest(table))
    if not all(q["ok"] for q in plates):
        raise RuntimeError(("Plate thickness discrepancy",[q for q in plates if not q["ok"]][:4]))
    return ledger


def finish(root,design,directory):
    ledger = replay(root,design,directory)
    print("MASS",ledger["instance_count"],ledger["native_assembly_mass_kg"],ledger["cad_total_kg"],
          ledger["suspended_net_kg"],"PLATES",len(ledger["plates"]),flush=True)
    save(directory/"cad_mass.json",ledger)
    return ledger


def measurement_directory(ev):
    """Use exactly one completed take-off. Leave interrupted acquisitions untouched."""
    paths=[p for p in Path(ev).glob("mass_*/cad_mass.json")]
    if len(paths)!=1 or paths[0].resolve()!=paths[0]:
        raise ValueError("Need one unambiguous CAD mass readback")
    return paths[0].parent


def standalone(tag, trial):
    from wave2c_native import ROOT
    from wave2_native import owned, folder_for, adapter
    from solver_execution_lock import solver_execution_lock
    root=folder_for(tag,ROOT)
    evidence=root/"placement_evidence"/("mass_"+trial)
    if (not trial.isalnum() or evidence.resolve()!=evidence or tag in ("G13a","AminusA")
            or not (root/"placement_evidence/level1.json").exists()):
        raise ValueError(trial)
    with solver_execution_lock(ROOT):
        design=json.loads((root/"design.json").read_bytes())
        if list(evidence.parent.glob("mass_*/cad_mass.json")):
            raise FileExistsError("Do not repeat a completed take-off")
        evidence.mkdir()
        g=adapter(ROOT)
        with owned(root,g) as sw:
            collect(sw,g,root,design,evidence)


if __name__=="__main__":
    import sys
    standalone(*sys.argv[1:])
