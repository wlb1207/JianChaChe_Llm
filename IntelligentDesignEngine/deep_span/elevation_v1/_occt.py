# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "manifold3d==3.3.2"]
# ///
"""Run only with uv. Isolated, local AP214 compiler and independent OCCT readback."""
from pathlib import Path
import gc
import sys
import json
import math
import hashlib
import re
import numpy as np
import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.gp import gp_Pln, gp_Dir, gp_Pnt
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_Writer

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"mfg"))
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from contacts import planes,separate
from _cadquery_step_worker import prism,product_readback,check

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(path,**fields):
    path.write_text(json.dumps(dict(fields,engineering_release=False),allow_nan=False,
                               ensure_ascii=False,sort_keys=True),encoding="utf8")


def cylinder(a,d,r):
    return cq.Solid.makeCylinder(r,float(np.linalg.norm(d)),cq.Vector(*a),cq.Vector(*d))


def mitered_prism(row):
    """Overrun the blank, then remove the two exterior OCCT half-spaces."""
    _, base, length, holes = row["shape"]
    base = np.asarray(base, float)
    d = np.asarray(length, float)
    direction = d/np.linalg.norm(d)
    planes = row["end_planes"]
    check(len(planes)==2, "cut plane count")
    stations = []
    for sign,(point,normal) in zip((-1,1),planes):
        n = np.asarray(normal,float)
        check(sign*(n@direction)>1.e-9,"inverted cut "+row["id"])
        stations.append(((np.array(point)-base)@n)/(direction@n))
    check(min(stations[1]-stations[0])>0.,"crossing cuts "+row["id"])
    start,end = min(stations[0])-2.,max(stations[1])+2.
    part = prism(base+start*direction,(end-start)*direction,
                 [np.asarray(loop)+start*direction for loop in holes])
    for anchor,normal in planes:
        face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*anchor),gp_Dir(*normal))).Face()
        outside = gp_Pnt(*(np.array(anchor)+np.array(normal)))
        tool = BRepPrimAPI_MakeHalfSpace(face,outside).Solid()
        cut = BRepAlgoAPI_Cut(part.wrapped,tool)
        check(cut.IsDone(),"half-space cut "+row["id"])
        part = cq.Shape.cast(cut.Shape())
    return part


def solid(row):
    kind,a,d,*extra=row["shape"]
    if "end_planes" in row:
        part=mitered_prism(row)
    elif kind=="block":
        part=cq.Solid.makeBox(*d,cq.Vector(*a))
    elif kind=="pipe":
        n=np.array(d)/np.linalg.norm(d)
        start=np.array(a)-300*n
        L=np.array(d)+600*n
        part=cylinder(start,L,extra[0]).cut(cylinder(start,L,extra[1]))
        slab=cq.Solid.makeBox(d[0],abs(d[1])+600,600,cq.Vector(a[0],a[1]+min(0,d[1])-300,a[2]-300))
        part=part.intersect(slab)
    elif kind=="round":
        part=cylinder(a,d,extra[0])
        if extra[1]:
            part=part.cut(cylinder(a,d,extra[1]))
    else:
        part=prism(a,d,extra[0])
    for x,y,z,w,r in row.get("bores",[]):
        part=part.cut(cylinder((x,y,z),(w,0,0),r))
    for x,y,z,w,r in row.get("vertical_bores",[]):
        part=part.cut(cylinder((x,y,z),(0,w,0),r))
    solids=part.Solids()
    check(len(solids)==1 and solids[0].isValid(),"invalid body "+row["id"])
    return solids[0]


def box(s):
    b=s.BoundingBox()
    return [[b.xmin,b.ymin,b.zmin],[b.xmax,b.ymax,b.zmax]]


def compile_step(folder,rows,path):
    groups=[]
    assembly=cq.Assembly(name=path.stem)
    for name in sorted({r["group"] for r in rows}):
        group=[r for r in rows if r["group"]==name]
        solids=[]
        for row in group:
            s=solid(row)
            row["volume"]=s.Volume()
            row["box"]=box(s)
            solids.append(s)
        color="#E8EBEE" if name.startswith("11") else "#5B6770" if name[:2] in ("03","08","10") else "#C2CDD8"
        assembly.add(cq.Compound.makeCompound(solids),name=name,
                     color=cq.Color(*(v/255 for v in bytes.fromhex(color[1:]))))
        groups.append(dict(name=name,color=color,solids=len(solids),engineering_release=False))
    STEPControl_Writer()
    check(Interface_Static.SetCVal_s("write.step.schema","AP214IS"),"schema")
    assembly.export(str(path),"STEP",mode="default",write_pcurves=False)
    labels=iter((r["id"]+"_"+r["kind"].replace(" ","_")).encode("ascii") for r in rows)
    data,n=re.subn(rb"MANIFOLD_SOLID_BREP\(\s*''",lambda _:b"MANIFOLD_SOLID_BREP('"+next(labels)+b"'",
                   path.read_bytes())
    check(n==len(rows) and b"AUTOMOTIVE_DESIGN" in data[:1024],"AP214 labels")
    path.write_bytes(data)
    save(folder/"index.json",rows=rows,groups=groups,step=sha(path),input=sha(folder/"parts.json"))
    print("export",len(rows),flush=True)


def common(a,b):
    op=BRepAlgoAPI_Common(a.wrapped,b.wrapped)
    check(op.IsDone(),"Common failure")
    return math.fsum(abs(v.Volume()) for v in cq.Shape.cast(op.Shape()).Solids())


def inspect(folder,path):
    index=json.loads((folder/"index.json").read_bytes())
    check(index["input"]==sha(folder/"parts.json") and index["step"]==sha(path),"index")
    rows=index["rows"]
    xcaf=product_readback(path,index["groups"])
    gc.collect()
    shapes=cq.importers.importStep(str(path)).solids().vals()
    check(len(rows)==len(shapes),"solid count")
    bom=[]
    boxes=[]
    vertices=[]
    normals=[]
    mesh=[]
    for i,(r,s) in enumerate(zip(rows,shapes)):
        b=box(s)
        vol=s.Volume()
        check(s.isValid() and np.allclose(r["box"],b,atol=.0001,rtol=0)
              and math.isclose(vol,r["volume"],rel_tol=2.e-7),r["id"]+" import")
        boxes.append(b)
        vertices.append(np.asarray([v.toTuple() for v in s.Vertices()]) if r["shape"][0]=="prism"
                        else np.array(np.meshgrid(*np.array(b).T)).reshape(3,-1).T)
        axes = planes(r)
        if "end_planes" in r:
            axes = np.vstack((axes,[n for _,n in r["end_planes"]]))
        normals.append(axes)
        if not r["group"].startswith(("10","11")):
            mass=vol*r["rho_t_mm3"]*1000
            item={k:v for k,v in r.items() if k not in ("box","shape","volume")}
            item.update(quantity=1,unit_mass_kg=mass,total_mass_kg=mass,volume_mm3=vol,
                        centroid_mm=list(s.Center().toTuple()),cut_geometry=r["shape"])
            bom.append(item)
        if path.stem=="mfg_34_0m_flagship":
            vv,tt=s.tessellate(.35,.25)
            mesh.append(np.column_stack((np.full(len(tt),i),np.asarray([v.toTuple() for v in vv])[tt].reshape(-1,9))))
    if mesh:
        np.save(folder/"facets.npy",np.vstack(mesh))
    refs=[]
    for r,s in zip(rows[len(bom):],shapes[len(bom):]):
        row={k:v for k,v in r.items() if k not in ("box","shape","volume")}
        mass=s.Volume()*7.85e-6 if r["group"].startswith("10") else None
        row.update(quantity=1,unit_mass_kg=mass,total_mass_kg=mass,volume_mm3=s.Volume(),
                   centroid_mm=list(s.Center().toTuple()),cut_geometry=r["shape"])
        refs.append(row)
    save(folder/"cut.json",design_sha256=json.loads((folder/"parts.json").read_bytes())["design_sha256"],items=bom,references=refs,step_sha256=index["step"])
    print("reimport",len(shapes),flush=True)
    low,high=np.array(boxes).transpose(1,0,2)
    checked=0
    allgap=gap=1.e9
    barrier=1.e9
    internal,external,reference_pairs=[],[],[]
    for j,s in enumerate(shapes):
        if rows[j]["group"].startswith("11"):
            # Test actual imported references against rails, hangers and
            # other reference bodies, including the recessed crown inserts.
            for i in range(len(bom),j):
                if (np.minimum(high[i],high[j])-np.maximum(low[i],low[j])).min()>1.e-5:
                    vol=common(shapes[i],s)
                    if vol>0.:
                        reference_pairs.append([rows[i]["id"],rows[j]["id"],vol])
            for i,r in enumerate(rows[:len(bom)]):
                delta=np.maximum(low[i]-high[j],low[j]-high[i])
                if rows[j]["kind"]=="sound screen" and min(high[j,1],high[i,1])>=max(low[i,1],low[j,1]):
                    barrier=min(barrier,float(max(0,delta[0])))
                if max(delta)>=gap:
                    continue
                dist=BRepExtrema_DistShapeShape(shapes[i].wrapped,s.wrapped)
                check(dist.IsDone(),"distance query")
                allgap=min(allgap,dist.Value())
                if not r["group"].startswith("03") or r["kind"] in ("compact header","H200 header","knee","portal leg","header rib"):
                    gap=min(gap,dist.Value())
                if max(delta)<0:
                    vol=common(shapes[i],s)
                    if vol>0:
                        external.append([r["id"],rows[j]["id"],vol])
            continue
        delta=np.minimum(high[j],high[:j])-np.maximum(low[j],low[:j])
        for i in np.flatnonzero(delta.min(1)>1.e-5):
            if separate(vertices,normals,i,j):
                continue
            checked+=1
            vol=common(shapes[i],s)
            if vol>0:
                internal.append([rows[i]["id"],rows[j]["id"],rows[i]["kind"],rows[j]["kind"],vol])
    save(folder/"occt.json",groups=index["groups"],xcaf=xcaf,solids=len(rows),internal=internal,
         internal_mm3=math.fsum(x[-1] for x in internal),common_tests=checked,
         reference_reference_mm3=math.fsum(x[-1] for x in reference_pairs),reference_pairs=reference_pairs,
         bridge_mm3=math.fsum(x[-1] for x in external),external=external,clearance_mm=gap,including_bogie_mm=allgap,
         barrier_mm=barrier if barrier<1.e9 else None,cut_sha256=sha(folder/"cut.json"),
         step_sha256=index["step"],parts_sha256=index["input"])
    print("done",len(internal),len(external),gap,barrier,flush=True)
    contact_audit(folder,shapes)
    if (folder/"walk.json").is_file():
        static_access(folder,rows,shapes,low,high)


def static_access(folder,rows,shapes,lo,hi):
    """Sweep the real route and full-yaw turn boxes against imported solids."""
    data = json.loads((folder/"walk.json").read_bytes())
    depth,height,width = data["body"]
    half = np.array([depth/2,0,width/2])
    yaw = np.array([1,0,1])*np.hypot(depth/2,width/2)
    tol = data["tolerance"]
    checks,hits,endpoints = 0,[],[]
    route = data["route"]
    for i,segment in enumerate(route):
        p,q = np.asarray(segment["start"]),np.asarray(segment["end"])
        check(not i or np.allclose(route[i-1]["end"],p),"discontinuous walking route")
        radius = yaw if segment["turn"] else half
        low = np.minimum(p,q)-radius-[tol,0,tol]
        high = np.maximum(p,q)+radius+[tol,height+tol,tol]
        candidates = np.flatnonzero((np.minimum(high,hi)-np.maximum(low,lo)).min(1)>1.e-6)
        if not len(candidates):
            continue
        body = cq.Solid.makeBox(*(high-low),cq.Vector(*low))
        for j in candidates:
            vol = common(body,shapes[j])
            checks += 1
            if vol>0.:
                hits.append([i,rows[j]["id"],rows[j]["kind"],vol])
    for p,kind in ((route[0]["start"],"P16 grate cross"),(route[-1]["end"],"landing grate cross")):
        centers = [(lo[j,0]+hi[j,0])/2 for j,row in enumerate(rows) if row["kind"]==kind
                   and abs(hi[j,1]-p[1])<1.e-5 and lo[j,2]<p[2]-100 and hi[j,2]>p[2]+100
                   and abs((lo[j,0]+hi[j,0])/2-p[0])<depth/2]
        endpoints.append(bool(len(centers)>=2 and min(centers)<p[0]<max(centers)))
    save(folder/"access.json",segments=len(route),common_tests=checks,hits=hits,
         endpoint_checks=endpoints,walk_sha256=sha(folder/"walk.json"),
         step=json.loads((folder/"index.json").read_bytes())["step"])
    check(all(endpoints) and not hits,"static access failure")


def main():
    folder=Path(sys.argv[1])
    data=json.loads((folder/"parts.json").read_bytes())
    path=folder/(data["case"]+".step")
    if not (folder/"index.json").exists():
        compile_step(folder,sorted(data["parts"],key=lambda r:r["group"]),path)
    gc.collect()
    inspect(folder,path)


def contact_audit(folder,existing=None):
    """Connected-component proof on imported solids. Face/line contact is not a weld check."""
    index=json.loads((folder/"index.json").read_bytes())
    path=next(folder.glob("*.step"))
    rows=index["rows"]
    n=sum(r["group"][:2] not in ("10","11") for r in rows)
    shapes=(existing or cq.importers.importStep(str(path)).solids().vals())[:n]
    lo,hi=np.array([box(s) for s in shapes]).transpose(1,0,2)
    vertices=[np.array([v.toTuple() for v in s.Vertices()]) for s in shapes]
    def touches(i,j):
        d=BRepExtrema_DistShapeShape(shapes[i].wrapped,shapes[j].wrapped)
        check(d.IsDone(),"contact check")
        return d.Value()<1.e-4
    cluster=np.arange(n)
    edges=[]
    for j,b in enumerate(shapes):
        delta=np.minimum(hi[:j],hi[j])-np.maximum(lo[:j],lo[j])
        for i in np.flatnonzero(delta.min(1)>-1.e-4):
            if cluster[i]==cluster[j]:
                continue
            if touches(i,j):
                edges.append([rows[i]["id"],rows[j]["id"]])
                cluster[cluster==cluster[j]]=cluster[i]
    groups=sorted(([rows[i]["id"] for i in np.flatnonzero(cluster==c)] for c in set(cluster)),key=len,reverse=True)
    save(folder/"contacts.json",edges=edges,sizes=list(map(len,groups)),isolated=groups[1:],step=sha(path))
    print("components",len(groups),flush=True)


if __name__=="__main__" and len(sys.argv)==2:
    main()
elif __name__=="__main__" and sys.argv[-1]=="--contact":
    contact_audit(Path(sys.argv[1]))

