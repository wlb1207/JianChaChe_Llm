"""Read active solid extrema in assembly coordinates after a native, read-only reopen."""
from pathlib import Path
import json, math

MACRO=r'''Sub main()
Dim app As Object, doc As Object, fs As Object, output As Object
Dim components As Variant, comp As Object, bodies As Variant, body As Object
Dim vertices As Variant, vertex As Object, xf As Object, a As Variant, p As Variant
Dim i As Long,j As Long,k As Long,axis As Long,sign As Long
Dim vx As Double,vy As Double,vz As Double,value As Double,ok As Boolean
Dim line As String,name As String
Set app=Application.SldWorks
Set doc=app.ActiveDoc
Set fs=CreateObject("Scripting.FileSystemObject")
Set output=fs.CreateTextFile("DESTINATION",True,True)
On Error GoTo failed
output.WriteLine "DOCUMENT" & vbTab & doc.GetPathName
components=doc.GetComponents(False)
output.WriteLine "TOTAL" & vbTab & CStr(UBound(components)-LBound(components)+1)
For i=LBound(components) To UBound(components)
Set comp=components(i)
If comp.GetSuppression <> 0 Then
name=comp.Name2
Set xf=comp.Transform2
a=xf.ArrayData
output.WriteLine "COMPONENT" & vbTab & name & vbTab & comp.GetPathName
bodies=comp.GetBodies2(0)
If Not IsEmpty(bodies) Then
For j=LBound(bodies) To UBound(bodies)
Set body=bodies(j)
output.WriteLine "BODY" & vbTab & name & vbTab & CStr(j)
' Capture exact extrema as well; vertices alone miss tangent extrema of arcs.
For sign=-1 To 1 Step 2
For axis=0 To 2
ok=body.GetExtremePoint(sign*a(axis),sign*a(3+axis),sign*a(6+axis),vx,vy,vz)
If Not ok Then Err.Raise 513, , "Missing extreme point"
line="EXTREME" & vbTab & name & vbTab & CStr(j)
line=line & vbTab & CStr((a(0)*vx+a(3)*vy+a(6)*vz+a(9))*1000)
line=line & vbTab & CStr((a(1)*vx+a(4)*vy+a(7)*vz+a(10))*1000)
line=line & vbTab & CStr((a(2)*vx+a(5)*vy+a(8)*vz+a(11))*1000)
output.WriteLine line
Next axis
Next sign
Next j
End If
Else
output.WriteLine "SUPPRESSED" & vbTab & comp.Name2 & vbTab & comp.GetPathName
End If
Next i
output.WriteLine "COMPLETE" & vbTab & "1"
output.Close
Exit Sub
failed:
output.WriteLine "ERROR" & vbTab & CStr(Err.Number) & vbTab & Err.Description
output.Close
End Sub
'''

def summarize(parts, schedule):
    all_points = [(n,p) for n,points in parts.items() for p in points]
    def bounds(selector,axis):
        pts = [v[axis] for n,points in parts.items() if selector(n) for v in points]
        if not pts or any(not math.isfinite(x) for x in pts):
            raise ValueError("Missing, invalid or nonfinite datum points")
        return min(pts),max(pts)
    def extrema(axis):
        edge=[f(all_points,key=lambda r:r[1][axis]) for f in (min,max)]
        return edge[1][1][axis]-edge[0][1][axis], [r[0] for r in edge]
    def mid(pair):return sum(pair)/2
    mid_plate=lambda n: "/35-花" in n and n.startswith("桁架1")
    y0=bounds(mid_plate,1)[1]
    s0=mid(bounds(mid_plate,2))
    width,ends=extrema(2)
    height,levels=extrema(1)
    def beam(k,axis):return bounds(lambda n:n.startswith(k+"门架图总装配-") and "/7-型钢" in n,axis)
    def hanger(k):return mid(bounds(lambda n:n.startswith(k+"门架图总装配-") and "/1-吊板" in n,2))
    fixed,moving=hanger("固定"),hanger("活动")
    gauge=abs(fixed-moving)
    gap0=bounds(lambda n:n.startswith("桁架1") and "/34-方管" in n,1)[0]
    gaps={k:gap0-beam(k,1)[1] for k in ("固定","活动")}
    y_bottom=min(beam(k,1)[0] for k in ("固定","活动"))-y0
    towers=[]
    def side_plan(sign):
        return schedule.get("sides_2e",{}).get("left" if sign>0 else "right",schedule)
    for sign in (-1,1):
        def by_side(n):return n.startswith('桁架3') and sign*(mid(bounds(lambda x:x==n,2))-s0)>0
        yy=bounds(lambda n:'/16-花' in n and by_side(n),1)
        ss=bounds(lambda n:'3370' in n and by_side(n),2)
        inside=min(abs(v-s0) for v in ss)
        towers.append(dict(sign=sign,platform_y_mm=yy[1]-y0,p16_mm=yy[1]-yy[0],tower_inner_s_mm=inside,
            platform_error_mm=yy[1]-y0-side_plan(sign)["platform_y_reference_mm"],
            tower_error_mm=inside-side_plan(sign)["tower_inner_s_mm"]))
    # Compare support centres in the APDL P35 frame, both wings independently.
    from build_parametric_apdl import StairMapping
    b,h,_=schedule["chord_width_height_wall_mm"]
    stair=StairMapping(schedule["n1"],schedule["n2"],(b,h,b,h),schedule.get("inner_delta_mm",0.0),arm_delta_mm=schedule.get("arm_delta_mm",0.0))
    ym=mid(bounds(mid_plate,1))
    stair_data=[]
    for side in (-1,1):
        if schedule.get("sides_2e"):
            side_data=side_plan(side)
            stair=StairMapping(schedule["n1"],side_data["n2"],(b,h,b,h),
                               arm_delta_mm=side_data.get("arm_delta_mm",0.))
        def centers(fragment):
            answer=[]
            for name,pts in parts.items():
                if not name.startswith("桁架2") or fragment not in name or not pts: continue
                def extent(i):
                    v=[pt[i] for pt in pts]
                    return (min(v)+max(v))/2
                length=side*(extent(2)-s0)
                if length>0:answer.append([3277.5-length,481.+extent(1)-ym])
            return sorted(answer,key=lambda xy:xy[0],reverse=True)
        def compare(actual,target):
            return dict(actual=actual,planned=target,count_matches=len(actual)==len(target),
                max_offset_mm=max((math.dist(u,v) for u,v in zip(actual,target)),default=None) if len(actual)==len(target) else None)
        stair_data.append(dict(side=side,
            p13=compare(centers("/13-方管50×50×5-1200"),stair.rungs()),
            p20=compare(centers("/20-下-方管"),stair.transition_beams())))
    predicted_height=schedule.get("estimated_overall_height_mm",schedule["height_mm"]-(schedule["chord_width_height_wall_mm"][1]-70.))
    # Geometric differences only. No manufacturing tolerances inferred from these numbers.
    return dict(source="NATIVE_ACTIVE_SOLID_EXTREMA",units="mm",parts_with_solids=sum(bool(v) for v in parts.values()),
        assembly_origin=dict(midplate_y=y0,midplane_z=s0),overall_width_mm=width,
        overall_height_mm=height,portal_gauge_mm=gauge,portal_gauge_basis="separation of hanger plate group centres",
        fixed_platform_y_mm=sum(t["platform_y_mm"] for t in towers)/2,
        portal_beam_centers_mm=[mid(beam(k,2))-s0 for k in ("固定","活动")],
        hanger_centers_mm=[fixed-s0,moving-s0],portal_vertical_projection_gap_mm=gaps,
        lower_beam_y_mm=y_bottom,width_components=ends,height_components=levels,
        stair_to_apdl=stair_data,stair_basis="P35 centre = (3277.5,481). Tube centres from transformed extrema, two sides reflected.",
        delta_width_vs_envelope_mm=width-schedule["width_mm"],delta_height_vs_envelope_mm=height-schedule["height_mm"],
        delta_height_vs_moving_base_mm=height-predicted_height,
        delta_gauge_vs_layout_mm=gauge-schedule["rail_generated_mm"],towers=towers,
        gate="GEOMETRY_EVIDENCE_ONLY",whole_vehicle_verified=False)


def saved_arm_dimensions(sw,doc,folder):
    """Read nine real driving dimensions from referenced parts in the reopened top."""
    import generate_car as g
    measured=[]
    for rel,dims in g.TRUSS2_PARTS:
        expected=(folder/rel).resolve()
        part=sw.GetOpenDocumentByName(str(expected))
        if part is None:
            for c in doc.GetComponents(False) or []:
                if str(g._get(c,"GetPathName")).casefold()==str(expected).casefold():
                    part=g._get(c,"GetModelDoc2")
                    if part is not None:break
        if (not expected.is_relative_to(folder) or part is None or
                Path(g._get(part,"GetPathName")).resolve()!=expected):
            raise RuntimeError("Missing or external arm part: "+rel)
        for name,_ in dims:
            value=float(g._get(part.Parameter(name),"SystemValue"))*1000.
            if not math.isfinite(value):raise ValueError("Dimension not finite")
            measured.append(dict(part=expected.name,dimension=name,measured_mm=value))
    return measured


def readback(sw,folder,plan,*,bridge=None,outline=None,force_rebuild=False,measure=None):
    import generate_car as g
    from native_feature_audit import run,feature_audit
    folder=Path(folder).resolve()
    expected=(folder/"总装配"/"总装配体.SLDASM").resolve()
    evidence=folder/"placement_evidence"
    if not expected.is_relative_to(folder) or not expected.is_file():
        raise ValueError("Invalid assembly location")
    e,w=g.int_ref(),g.int_ref()
    doc=sw.OpenDoc6(str(expected),2,67,"",e,w)
    if doc is None or e.value or Path(g._get(doc,"GetPathName")).resolve()!=expected:
        raise RuntimeError("Read-only native check failed to open this assembly")
    try:
        if not g._get(doc,"IsOpenedReadOnly"):
            raise RuntimeError("CAD document did not reopen read-only")
        doc.Visible=True
        doc.ResolveAllLightWeightComponents(False)
        if force_rebuild:
            g.fully_resolve(doc)
            if not doc.ForceRebuild3(False):
                raise RuntimeError(("Reopen rebuild failed", feature_audit(sw,doc,evidence,"failed_rebuild")))
        lines=run(sw,doc,evidence,"adaptive_body_extremes",MACRO)
        parts={}; bodies=0; read=0; total=None; suppressed=[]
        for line in lines[1:-1]:
            row=line.split("\t")
            if row[0]=="TOTAL": total=int(row[1])
            elif row[0]=="SUPPRESSED":
                if not row[2] or not Path(row[2]).resolve().is_relative_to(folder): raise RuntimeError("External suppressed component")
                suppressed.append(row[1])
            elif row[0]=="COMPONENT":
                if not row[2] or not Path(row[2]).resolve().is_relative_to(folder): raise RuntimeError("External component")
                if row[1] in parts: raise RuntimeError("Duplicate component name")
                parts[row[1]]=[]
            elif row[0]=="BODY": bodies+=1
            elif row[0]=="EXTREME":
                parts[row[1]].append(tuple(map(float,row[3:6])))
                read+=1
            else: raise ValueError("Unexpected metrology row")
        if total!=len(parts)+len(suppressed): raise RuntimeError("Incomplete assembly enumeration")
        if not bodies or read!=6*bodies:raise RuntimeError("Incomplete native body extrema")
        data=summarize(parts,plan)
        if force_rebuild:
            data["force_rebuild_all"] = True
        if plan.get("portal7_offset_mm"):
            from portal_interface import saved_portal
            data["portal7"]=saved_portal(sw,g,doc,folder)
        data['arm_dimensions']=saved_arm_dimensions(sw,doc,folder)
        print("ARM_READBACK",len(data['arm_dimensions']),flush=True)
        data.update(body_count=bodies,all_instances=total,suppressed_instances=suppressed,
                    active_instances=len(parts),read_only=True,open_warnings=w.value,
                    feature_recheck=feature_audit(sw,doc,evidence,"adaptive_reopen"),
                    design_sha256=plan["design_sha256"])
        if bridge is not None:
            from section_body_audit import evaluate_saved
            from envelope_solver import BridgeCrossSectionInput, build_bridge_half_polygon
            from hashlib import sha256
            from bridge_outline import projection_source
            half=projection_source(bridge,outline)
            if plan.get("sides_2e"):
                # Native extrema use +SW Z, P16 and the FE frame use -SW Z.
                half["cells"]=[[[-x,y] for x,y in reversed(cell)] for cell in half["cells"]]
            static=evaluate_saved(evidence/'adaptive_body_extremes.tsv',expected,data,half,
                                  bridge['min_clearance_mm'],evidence,sw=sw,doc=doc)
            static.update(design_sha256=plan['design_sha256'],source_bridge_half=half,
                          assembly_sha256=sha256(expected.read_bytes()).hexdigest())
            proof=evidence/'projection.json'
            if proof.exists():raise FileExistsError(proof)
            proof.write_text(json.dumps(static,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
            data['static_projection']={k:v for k,v in static.items() if k!='rows'}
            data['static_projection'].update(proof_sha256=sha256(proof.read_bytes()).hexdigest())
            print('STATIC_CAD_CLEARANCE_MM',static['status'],static['lower_mm'],static['upper_mm'],flush=True)
        if measure is not None:
            measure(doc)
        (evidence/"adaptive_metrology.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
        return data
    finally:
        sw.CloseDoc(str(g._get(doc,'GetTitle')))



def clearance_regions(bridge, walkway_top_y, axis_x):
    """Preserve independent closed rings when changing from P35 to the global FEA frame."""
    from bridge_outline import section_geometry
    data = dict(bridge)
    shape = data.pop("outline", None)
    data["inspection_targets"] = data.get("inspection_targets") or []
    geometry = section_geometry(data, shape)
    bodies = geometry.get("contours")
    if bodies is None:
        right, left = (geometry["sides"][side]["poly"] for side in ("right", "left"))
        bodies = [dict(id="bridge", vertices_mm=right+[(-x, y) for x, y in reversed(left[:-1])])]
    regions = []
    for body in bodies:
        regions.append(("bridge", body["id"], body["vertices_mm"]))
    for i, points in enumerate(geometry["obstacles"]):
        ids = geometry.get("obstacle_ids")
        regions.append(("obstacle", ids[i] if ids else f"obstacle_{i}", points))
    result = []
    for kind, label, points in regions:
        xy = [[axis_x+x, walkway_top_y+y] for x,y in points]
        if xy[0] != xy[-1]:
            xy.append(xy[0])
        result.append(dict(kind=kind, id=label, xy_mm=xy))
    return result
