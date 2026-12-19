"""Bound the projected clearance to the given constant bridge section.

Each observed point on a solid gives an upper bound. Each separating projection
of a convex bridge cell and a containing solid envelope gives a lower bound.
Neither the CAD nor the bridge dimensions are modified. No swept motion claim.
"""
from pathlib import Path
import math,hashlib

def require(test,text):
    if not test:raise ValueError(text)

def diff(a,b):return (a[0]-b[0],a[1]-b[1])
def dot(a,b):return a[0]*b[0]+a[1]*b[1]
def perp(a):return (-a[1],a[0])
def norm(a):return math.hypot(*a)
def edges(q):return zip(q,q[1:]+q[:1])
def unit(a):
    n=norm(a)
    require(n>1e-10,'Degenerate normal')
    return (a[0]/n,a[1]/n)
def project(q,u):
    values=[dot(x,u) for x in q]
    return min(values),max(values)
def nearest(p,a,b):
    d=diff(b,a)
    t=max(0.,min(1.,dot(diff(p,a),d)/dot(d,d)))
    return (a[0]+t*d[0],a[1]+t*d[1])

def bridge_cells(half):
    if isinstance(half,dict):
        require(half.get("axis")=="hanger_midpoint_P35_top_mm" and 0<len(half["cells"])<=1024,"Invalid measured profile")
        for cell in half["cells"]:
            require(3<=len(cell)<=4 and all(len(pt)==2 and all(math.isfinite(x) for x in pt) for pt in cell),"Invalid cell")
            corners=[diff(b,a)for a,b in edges(cell)]
            require(all(a[0]*b[1]-a[1]*b[0]>0 for a,b in edges(corners)),"Invalid convex strip")
        return half["cells"]
    require(len(half) in (5,6) and all(len(p)==2 and all(math.isfinite(v) for v in p) for p in half),'Invalid bridge coordinates')
    require(half[0][0]==half[-1][0]==0 and half[-2][1]==half[-1][1] and half[-2][0]==half[-3][0],'Check bridge edges')
    top=half[-1][1]
    # A sharp outer tip can lie exactly on the deck. Its last strip is
    # triangular. An upright web is an edge shared by adjacent strips,
    # never a separate zero-width cell with an undefined normal.
    require(half[1][0]>0 and half[1][1]==half[0][1] and
            all(p[1]<top for p in half[:-3]) and half[-3][1]<=top,'Nonpositive depth')
    sections=[]
    for sign in (-1,1):
        for a,b in zip(half[:-3],half[1:-2]):
            require(b[0]>=a[0],'Nonmonotone bridge')
            if b[0]==a[0]:
                require(b[1]>=a[1],'Self-overlapping vertical edge')
                continue
            lo,hi=sorted([(sign*a[0],a[1]),(sign*b[0],b[1])])
            cell=[lo,hi]
            if hi[1]<top:cell.append((hi[0],top))
            if lo[1]<top:cell.append((lo[0],top))
            require(len(cell)>=3 and all(norm(diff(x,y))>1e-10 for x,y in edges(cell)),'Degenerate bridge cell')
            sections.append(tuple(cell))
    return sections

def witness(points,cell):
    best=math.inf
    ext=list(edges(cell))
    planes=[(a,perp(diff(b,a))) for a,b in ext]
    for p in points:
        if all(dot(diff(p,a),v)>=0 for a,v in planes):return (0.,p,p)
        for a,b in ext:
            q=nearest(p,a,b)
            dist=math.dist(p,q)
            if dist<best:best,x,y=dist,p,q
    return best,x,y

def clearance_interval(points,cell,extra=()):
    # Axis-aligned bounds, plus the section normals and corner-to-box directions.
    # The gap on any unit axis is a lower bound, even for concave solids.
    xs,ys=zip(*points)
    lo,hi=min(xs),max(xs)
    low,high=min(ys),max(ys)
    rect=[(lo,low),(hi,low),(hi,high),(lo,high)]
    axes=[(1,0),(0,1)]
    axes.extend(unit(perp(diff(b,a))) for a,b in edges(cell))
    for p in cell:
        axis=diff(p,(min(max(p[0],lo),hi),min(max(p[1],low),high)))
        if norm(axis)>1e-8:axes.append(unit(axis))
    lower=0.
    for v in axes:
        a,b=project(cell,v)
        c,d=project(rect,v)
        lower=max(lower,a-d,c-b)
    observed=list(points)
    for v,x in extra:
        # x belongs to the solid and maximises dot(x,v) in a verified query.
        v=unit(v)
        require(all(dot(p,v)<=dot(x,v)+.001 for p in points),'Contradictory support point')
        lower=max(lower,project(cell,v)[0]-dot(x,v))
        observed.append(x)
    upper,pt,q=witness(observed,cell)
    require(lower<=upper+.001,'Invalid distance interval')
    return min(lower,upper),upper,pt,q

def bodies_from_tsv(path,expected,metrology):
    rows=Path(path).read_text(encoding='utf16').splitlines()
    require(rows[0]=='DOCUMENT\t'+str(expected) and rows[-1]=='COMPLETE\t1','Unconfirmed document')
    origin=metrology['assembly_origin']
    y0=origin['midplate_y']
    s0=origin['midplane_z']+sum(metrology['hanger_centers_mm'])/2
    groups={}
    for ln in rows:
        v=ln.split('\t')
        if v[0]=='BODY':
            require((v[1],v[2]) not in groups,'Duplicate solid')
            groups[v[1],v[2]]=[]
        if v[0]=='EXTREME':
            require(len(v)==6,'Incomplete point')
            p=float(v[5])-s0,float(v[4])-y0
            require(all(math.isfinite(x) for x in p),'Nonfinite point')
            groups[v[1],v[2]].append(p)
    require(len(groups)==metrology['body_count'] and groups and all(len(ps)==6 for ps in groups.values()),'Incomplete solids')
    for ps in groups.values():
        require(abs(ps[1][1]-min(v[1] for v in ps))<.001 and abs(ps[4][1]-max(v[1] for v in ps))<.001 and
                abs(ps[2][0]-min(v[0] for v in ps))<.001 and abs(ps[5][0]-max(v[0] for v in ps))<.001,'Axes inconsistent')
    return groups,(s0,y0)

def bound(groups,half,limit,extra=None):
    cells=bridge_cells(half)
    require(limit>=0 and math.isfinite(limit) and groups,'Missing or invalid data')
    rows=[]
    for k,ps in groups.items():
        details=[clearance_interval(ps,cell,(extra or {}).get(k,())) for cell in cells]
        lo=min(t[0] for t in details)
        _,hi,p,b=min(details,key=lambda r:r[1])
        rows.append(dict(component=k[0],body=k[1],lower_mm=lo,upper_mm=hi,car_mm=p,bridge_mm=b))
    low=min(rows,key=lambda c:c['lower_mm'])
    high=min(rows,key=lambda c:c['upper_mm'])
    uncertain=[x for x in rows if x['lower_mm']<limit+.001 and x['upper_mm']>=limit-.001]
    below=[x for x in rows if x['upper_mm']<limit-.001]
    status='POINT_BELOW_LIMIT' if below else ('BOUNDS_STRADDLE' if uncertain else 'LOWER_BOUND_AT_LEAST_LIMIT')
    return dict(status=status,limit_mm=limit,body_count=len(groups),lower_mm=low['lower_mm'],upper_mm=high['upper_mm'],
                critical_envelope=low,closest_observation=high,uncertain_count=len(uncertain),below_count=len(below),
                reference='S=two hanger groups midpoint; Y=P35 upper surface; static uniform bridge projection',
                full_3d_verified=False,rows=rows)

def directions(half):
    normals=[(math.cos(math.radians(i)),math.sin(math.radians(i))) for i in range(0,181,3)]
    normals.extend([unit((s*t,1.))for t in (28./45.,math.tan(math.radians(32.))) for s in (-1.,1.)])
    for cell in bridge_cells(half):
        for a,b in edges(cell):
            u=unit(perp(diff(b,a)))
            if u[1]>=0:normals.append(u)
    return sorted(set((round(u[0],12),round(u[1],12)) for u in normals))

DIRECTIONAL=r'''Sub main()
Dim app As Object,doc As Object,fs As Object,needed As Object,prop As Object,output As Object
Dim components As Variant,comp As Object,bodies As Variant,body As Object
Dim i As Long,j As Long,k As Long,m As Long,n As Long
Dim p As Variant,a As Variant,u As Double,v As Double,s As Double,y As Double
Dim vx As Double,vy As Double,vz As Double,ok As Boolean,key As String
Dim ds(256) As Double,dy(256) As Double
Set app=Application.SldWorks
Set doc=app.ActiveDoc
Set fs=CreateObject("Scripting.FileSystemObject")
Set needed=CreateObject("Scripting.Dictionary")
Set prop=fs.OpenTextFile("INPUT_TABLE",1,False,-1)
n=0
Do While Not prop.AtEndOfStream
p=Split(prop.ReadLine,vbTab)
If p(0)="A" Then
ds(n)=CDbl(p(1))
dy(n)=CDbl(p(2))
n=n+1
Else
needed.Add p(1) & vbTab & p(2),1
End If
Loop
prop.Close
Set output=fs.CreateTextFile("DESTINATION",True,True)
On Error GoTo Failed
output.WriteLine "DOCUMENT" & vbTab & doc.GetPathName
components=doc.GetComponents(False)
m=0
For i=LBound(components) To UBound(components)
Set comp=components(i)
If comp.GetSuppression <> 0 Then
a=comp.Transform2.ArrayData
bodies=comp.GetBodies2(0)
If Not IsEmpty(bodies) Then
For j=LBound(bodies) To UBound(bodies)
key=comp.Name2 & vbTab & CStr(j)
If needed.Exists(key) Then
Set body=bodies(j)
For k=0 To n-1
u=ds(k)
v=dy(k)
ok=body.GetExtremePoint(u*a(2)+v*a(1),u*a(5)+v*a(4),u*a(8)+v*a(7),vx,vy,vz)
If Not ok Then Err.Raise 513, , "Missing support point"
s=(a(2)*vx+a(5)*vy+a(8)*vz+a(11))*1000
y=(a(1)*vx+a(4)*vy+a(7)*vz+a(10))*1000
output.WriteLine "POINT" & vbTab & key & vbTab & CStr(k) & vbTab & CStr(s) & vbTab & CStr(y)
Next k
m=m+1
End If
Next j
End If
End If
Next i
output.WriteLine "COMPLETE" & vbTab & CStr(m)
output.Close
Exit Sub
Failed:
output.WriteLine "ERROR" & vbTab & CStr(Err.Number) & vbTab & Err.Description
output.Close
End Sub
'''

def choose_targets(base):
    return sorted((r['component'],r['body']) for r in base['rows'] if r['lower_mm']<=base['upper_mm']+.01)
def parse_support(lines,assembly,keys,axes,groups,origin):
    require(lines[0]=='DOCUMENT\t'+str(assembly) and lines[-1]=='COMPLETE\t'+str(len(keys)), 'Invalid support trace endpoints')
    support={k:[] for k in keys}
    for line in lines[1:-1]:
        z=line.split('\t')
        require(len(z)==6 and z[0]=='POINT','Invalid support trace')
        pair=z[1],z[2]
        require(pair in support and int(z[3])==len(support[pair])<len(axes),'Wrong body or direction')
        v=axes[int(z[3])]
        x=float(z[4])-origin[0],float(z[5])-origin[1]
        require(all(math.isfinite(p) for p in x),'Invalid native support')
        observed=groups[pair]
        require(all(min(q[i] for q in observed)-.002<=x[i]<=max(q[i] for q in observed)+.002 for i in (0,1)),
                'Support inconsistent with previous body bounds')
        if v in ((1.,0.),(-1.,0.),(0.,1.)):
            require(abs(project(observed,v)[1]-dot(v,x))<.002,'Absolute reference drift')
        support[pair].append((v,x))
    require(all(len(a)==len(axes) for a in support.values()),'Missing query responses')
    return support

def query(sw,doc,assembly,out,groups,origin,base,axes):
    from native_feature_audit import run
    require(Path(out).is_dir() and all(ord(c)<128 and c!='"' for c in str(out)),'Invalid staging directory')
    selected=choose_targets(base)
    inputs=out/'direction_input.tsv'
    require(not any((out/(n+'.'+k)).exists()for n in ('direction_input','bridge_extra')for k in ('tsv','swb')),'No overwriting')
    inputs.write_text(''.join('A\t%.13f\t%.13f\n'%v for v in axes)+''.join('B\t%s\t%s\n'%k for k in selected),encoding='utf16')
    lines=run(sw,doc,out,'bridge_extra',DIRECTIONAL.replace('INPUT_TABLE',str(inputs)))
    return parse_support(lines,assembly,selected,axes,groups,origin)

def package_projection(data,base,origin,axes,extra):
    return {**data,'axes_per_queried_body':len(axes),'additional_bodies':len(extra),
            'initial_lower_mm':base['lower_mm'],'initial_upper_mm':base['upper_mm'],
            'initial_uncertain':base['uncertain_count'],'origin_zy_mm':origin,
            'omissions':['moving path','real bridge attachments','bearing and boarding','mechanism outside supplied CAD'],
            'basis':'axis extrema for all bodies, additional directional support planes for near bodies only'}

def evaluate_saved(tsv,assembly,metrology,half,limit,directory,*,sw=None,doc=None):
    groups,origin=bodies_from_tsv(tsv,assembly,metrology)
    base=bound(groups,half,limit)
    axes=directions(half)
    if sw is not None:
        extra=query(sw,doc,assembly,directory,groups,origin,base,axes)
    else:
        lines=(directory/'bridge_extra.tsv').read_text(encoding='utf16').splitlines()
        extra=parse_support(lines,assembly,choose_targets(base),axes,groups,origin)
    # No need to repeat queries for far bodies.
    refine=bound({k:groups[k] for k in extra},half,limit,extra)
    corrected=[r for r in base['rows'] if (r['component'],r['body']) not in extra]+refine['rows']
    # Non-selected bodies are beyond the earlier upper bound. They may still
    # need enumeration when the design has already failed the required limit.
    low=min(corrected,key=lambda z:z['lower_mm'])
    high=min(corrected,key=lambda z:z['upper_mm'])
    uncertain=sum(r['lower_mm']<limit+.001 and r['upper_mm']>=limit-.001 for r in corrected)
    below=sum(r['upper_mm']<limit-.001 for r in corrected)
    require(len(corrected)==len(groups) and low['lower_mm']>=base['lower_mm']-.002 and high['upper_mm']<=base['upper_mm']+.002,'Failed refinement')
    status='POINT_BELOW_LIMIT' if below else ('BOUNDS_STRADDLE' if uncertain else 'LOWER_BOUND_AT_LEAST_LIMIT')
    report=package_projection(dict(base,status=status,lower_mm=low['lower_mm'],upper_mm=high['upper_mm'],uncertain_count=uncertain,
        below_count=below,critical_envelope=low,closest_observation=high,rows=corrected),base,origin,axes,extra)
    report.update(tsv_sha256=hashlib.sha256(Path(tsv).read_bytes()).hexdigest(),
        directional_sha256=hashlib.sha256((directory/'bridge_extra.tsv').read_bytes()).hexdigest())
    return report
