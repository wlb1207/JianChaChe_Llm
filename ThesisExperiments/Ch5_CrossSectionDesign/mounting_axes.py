"""Read cylindrical axes on hanger plates, at the measured mid-thickness station.

This measures this CAD's 8 bores, not the missing travel gear. All distances in mm.
Do not infer a track-to-pin link or move the car to force both pins to coincide.
"""
from pathlib import Path
import hashlib,math
from collections import defaultdict
BORES=r'''Sub main()
Dim app As Object,doc As Object,fs As Object,needed As Object,prop As Object,output As Object
Dim components As Variant,comp As Object,bodies As Variant,body As Object
Dim faces As Variant,fc As Object,srf As Object,spec As Variant
Dim i As Long,j As Long,k As Long,m As Long,r As Long
Dim a As Variant,nm As String,entry As String
Dim p(5) As Double
Set app=Application.SldWorks
Set doc=app.ActiveDoc
Set fs=CreateObject("Scripting.FileSystemObject")
Set needed=CreateObject("Scripting.Dictionary")
Set prop=fs.OpenTextFile("INPUT_TABLE",1,False,-1)
Do While Not prop.AtEndOfStream
needed.Add prop.ReadLine,1
Loop
prop.Close
Set output=fs.CreateTextFile("DESTINATION",True,True)
On Error GoTo failed
output.WriteLine "DOCUMENT" & vbTab & doc.GetPathName
components=doc.GetComponents(False)
m=0
For i=LBound(components) To UBound(components)
Set comp=components(i)
nm=comp.Name2
If needed.Exists(nm) Then
a=comp.Transform2.ArrayData
If Abs(a(12)-1)>0.000001 Then Err.Raise 513, , "Unexpected instance scale"
bodies=comp.GetBodies2(0)
For j=LBound(bodies) To UBound(bodies)
Set body=bodies(j)
faces=body.GetFaces
For k=LBound(faces) To UBound(faces)
Set fc=faces(k)
Set srf=fc.GetSurface
If srf.IsCylinder Then
spec=srf.CylinderParams
For r=0 To 2
p(r)=1000*(a(r)*spec(0)+a(3+r)*spec(1)+a(6+r)*spec(2)+a(9+r))
p(3+r)=a(r)*spec(3)+a(3+r)*spec(4)+a(6+r)*spec(5)
Next r
entry="CYL" & vbTab & nm & vbTab & CStr(j) & vbTab & CStr(k) & vbTab & CStr(1000*spec(6))
For r=0 To 5
entry=entry & vbTab & CStr(p(r))
Next r
output.WriteLine entry
End If
Next k
Next j
m=m+1
End If
Next i
output.WriteLine "COMPLETE" & vbTab & CStr(m)
output.Close
Exit Sub
failed:
output.WriteLine "ERROR" & vbTab & CStr(Err.Number) & vbTab & Err.Description
output.Close
End Sub
'''
def require(cond,msg):
    if not cond:raise ValueError(msg)
def targets(parts):
    names=sorted(k for k in parts if '/1-吊板-' in k and k.startswith(('固定门架图','活动门架图')))
    require(len(names)==8 and all(parts[k] for k in names),'Expected eight active hanger plates')
    return names

def parse(lines,assembly,parts,origin,centres):
    expected=targets(parts)
    require(lines and lines[0]=='DOCUMENT\t'+str(assembly) and lines[-1]=='COMPLETE\t8','Wrong pin evidence document')
    candidates=defaultdict(list)
    where=set()
    for line in lines[1:-1]:
        col=line.split('\t')
        require(len(col)==11 and col[0]=='CYL'and col[1]in expected,'Unexpected hole record')
        index=tuple(col[1:4])
        require(index not in where,'Repeated face evidence')
        where.add(index)
        vals=[float(t) for t in col[4:]]
        require(all(math.isfinite(t) for t in vals),'Nonfinite cylindrical surface')
        radius,x,y,z,u,v,w=vals
        if abs(radius-26.)>.01:continue
        require(abs(math.hypot(u,v,w)-1)<1e-6 and abs(w)>.999999,'Expected transverse pin axis')
        key=col[1];extent=[(min(q),max(q)) for q in zip(*parts[key])]
        require(len(extent)==3 and all(hi>lo for lo,hi in extent),'Missing hanger extents')
        zplate=sum(extent[2])/2
        a=x+(zplate-z)*u/w
        b=y+(zplate-z)*v/w
        require(all(lo+radius-.01<=t<=hi-radius+.01 for (lo,hi),t in zip(extent[:2],(a,b))),'Hole outside hanger')
        candidates[key].append((a,b,zplate,radius,(u,v,w)))
    result=[];centers=defaultdict(list)
    s0=origin['midplane_z']+sum(centres)/2
    y0=origin['midplate_y']
    for key in expected:
        holes=candidates[key]
        require(holes and max(math.dist(q[:4],holes[0][:4]) for q in holes)<.01,'Missing or ambiguous hanger bore')
        x,y,z,r,axis=holes[0]
        kind='fixed' if key.startswith('固定') else 'moving'
        row=dict(component=key,group=kind,x_mm=x,y_mm=y-y0,s_at_plate_mm=z-s0,diameter_mm=2*r,axis=axis,surfaces=len(holes))
        result.append(row)
        centers[kind].append(row)
    pairs=[]
    for group in ('fixed','moving'):
        lst=sorted(centers[group],key=lambda q:q['x_mm'])
        require(len(lst)==4 and lst[2]['x_mm']-lst[1]['x_mm']>100,'Pair grouping failed')
        for station in range(2):
            a,b=lst[2*station:2*station+2]
            dist=math.hypot(a['x_mm']-b['x_mm'],a['y_mm']-b['y_mm'])
            require(dist<.01,'Hole centrelines fail numerical consistency')
            pairs.append(dict(group=group,station=station,axis_y_mm=(a['y_mm']+b['y_mm'])/2,
                          x_mm=(a['x_mm']+b['x_mm'])/2,plate_mid_s_mm=(a['s_at_plate_mm']+b['s_at_plate_mm'])/2,
                          plate_centres_separation_mm=abs(a['s_at_plate_mm']-b['s_at_plate_mm']),axis_offset_xy_mm=dist))
    def midpoint(group,k):return sum(it[k] for it in pairs if it['group']==group)/2
    y_fixed=midpoint('fixed','axis_y_mm');y_moving=midpoint('moving','axis_y_mm')
    gauge=abs(midpoint('fixed','plate_mid_s_mm')-midpoint('moving','plate_mid_s_mm'))
    max_height_diff=max(abs(t['axis_y_mm']-(y_fixed if t['group']=='fixed' else y_moving)) for t in pairs)
    return dict(scope="HANGER_BORES_ONLY",reference="Y=P35 top. S=middle of hanger groups. X=assembly coordinate.",
                fixed_axis_y_mm=y_fixed,moving_axis_y_mm=y_moving,fixed_minus_moving_mm=y_fixed-y_moving,
                hanger_group_separation_mm=gauge,pair_level_residual_mm=max_height_diff,
                pairing_consistency_mm=max(t['axis_offset_xy_mm'] for t in pairs),bores=result,pairs=pairs,track_fit_verified=False)

def survey(assembly,parts,m,directory,sw=None,doc=None):
    names=targets(parts)
    table=directory/'hanger_input.tsv'
    path=directory/'hanger_axes.tsv'
    src=BORES.replace('INPUT_TABLE',str(table))
    contents=''.join(n+'\n' for n in names)
    if sw is not None:
        from native_feature_audit import run
        require(all(ord(c)<128 and c!='"' for c in str(table)),'Unsupported macro path')
        require(not any(p.exists()for p in (table,path,path.with_suffix('.swb'))),'Never replace native evidence')
        table.write_text(contents,encoding='utf16')
        lines=run(sw,doc,directory,'hanger_axes',src)
    else:
        require(table.read_text(encoding='utf16')==contents,'Wrong hanger selection')
        require(path.with_suffix('.swb').read_text(encoding='ascii')==src.replace('DESTINATION',str(path)),'Changed collection script')
        lines=path.read_text(encoding='utf16').splitlines()
    r=parse(lines,assembly,parts,m['assembly_origin'],m['hanger_centers_mm'])
    require(abs(r['hanger_group_separation_mm']-m['portal_gauge_mm'])<.01,'Pin-group and hanger group centres disagree')
    r['receipt_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    return r
