# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "manifold3d==3.3.2"]
# ///
"""Isolated solid compiler. Executed by uv only. Units are millimetres."""
from collections import defaultdict
from importlib.metadata import version
import hashlib
import json
import math
from pathlib import Path
import sys

import cadquery as cq
import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_Writer

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from _cadquery_step_worker import prism, bbox, product_readback, check

STEEL,BRIDGE = "#C2CDD8","#E8EBEE"


def unit(v):
    return v/np.linalg.norm(v)


def rectangle(c,y,z,h,b):
    return np.array([c+i*h*y/2+j*b*z/2 for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))])


def tube(a,vec,outer,inner=0.):
    def ring(d):
        return cq.Wire.makeCircle(d/2,cq.Vector(*a),cq.Vector(*unit(vec)))
    return cq.Solid.extrudeLinear(ring(outer),[ring(inner)] if inner else [],cq.Vector(*vec))


def frame(a,b,p):
    vec = b-a
    x = unit(vec)
    y = np.cross([0.,0.,1.],x)
    y = unit(y) if np.linalg.norm(y)>1.e-12 else np.array([0.,1.,0.])
    z = np.cross(x,y)
    typ = p["family"]
    h,w,d = p["h"],p["b"],p["d"]
    tw,tf = p["tw"] or p["t"],p["tf"] or p["t"]
    if typ in ("RHS","BOX"):
        solid = prism(rectangle(a,y,z,h,w),vec,[rectangle(a,y,z,h-2*tf,w-2*tw)])
    elif typ=="I":
        side = [(-h/2,w/2),(-h/2+tf,w/2),(-h/2+tf,tw/2),(h/2-tf,tw/2),(h/2-tf,w/2),(h/2,w/2)]
        solid = prism([a+i*y+j*z for i,j in side+[(i,-j) for i,j in reversed(side)]],vec)
    else:
        check(typ in ("CHS","CSOLID"),"section")
        solid = tube(a,vec,d,d-2*p["t"] if typ=="CHS" else 0)
    return solid,x,y,z


def build(g):
    pts = {n["id"]:np.array([n[c+"_mm"] for c in "xyz"],float) for n in g["nodes"]}
    pieces = defaultdict(list)
    def add(group,shape):
        check(shape.isValid() and shape.Volume()>0,group)
        pieces[group].append(shape)

    for m in g["members"]:
        a,b = pts[m["ni"]],pts[m["nj"]]
        p = m["profile"]
        solid,x,y,z = frame(a,b,p)
        group = "_".join((m["group"],m["zone"],p["family"],m["material"]))
        add(group,solid)
        if p["family"]=="BOX":
            count = math.ceil(np.linalg.norm(b-a)/p["diaphragm_spacing_mm"])
            for j in range(1,count):
                centre = a+(b-a)*j/count
                add("BOX_internal_diaphragm",prism(rectangle(centre-4*x,y,z,p["h"]-2*p["tf"],
                                                              p["b"]-2*p["tw"]),8*x))
        if m["group"].endswith("_chord"):
            for cut,length,alpha in g["layout"]["splices"]:
                if a[0]<=cut<b[0]:
                    centre = a+(b-a)*(cut-a[0])/(b[0]-a[0])
                    for edge in (-12.,0.):
                        c = centre+edge*x
                        if p["d"]:
                            flange = tube(c,12*x,p["d"]+85,p["d"])
                        else:
                            flange = prism(rectangle(c,y,z,p["h"]+85,p["b"]+85),12*x,
                                            [rectangle(c,y,z,p["h"],p["b"])])
                        add("splice_flange",flange)
    for p in g["plates"]:
        top = np.array([pts[i] for i in p["corner_node_ids"]])+[0.,100.,0.]
        a,b,_,d = top
        normal = unit(np.cross(b-a,d-a))
        check(normal[1]>0,"plate normal")
        thickness = p["thickness_mm"]
        if p["deck_type"]=="steel_grating":
            # 30% solid plan fraction. Match the P1 equivalent areal mass.
            n = math.ceil(np.linalg.norm(b-a)/50)
            pitch = (b-a)/n
            for j in range(n):
                start = a+(j+.35)*pitch
                add("grating_bars",prism([start,start+.3*pitch,start+.3*pitch+d-a,start+d-a],
                                         -normal*thickness*.78/.30))
        else:
            add(p["deck_type"],prism(top,-normal*thickness))
        n = math.ceil(np.linalg.norm(d-a)/p["spacing_mm"])
        for j in range(1,n):
            c = a+j*(d-a)/n-normal*(20+thickness*(2.6 if p["deck_type"]=="steel_grating" else 1.))
            add("deck_rib",frame(c,c+b-a,dict(family="RHS",b=30,h=40,t=3,d=0,tw=0,tf=0))[0])

    def block(c,dims):
        return cq.Solid.makeBox(*dims,cq.Vector(*(c-np.array(dims)/2)))

    transitions = []
    for joint in g["joints"]:
        idx,kind = joint["node_id"],joint["kind"]
        c = pts[idx]
        if kind=="splice":
            continue  # collars materialised at the actual x, not the mass interpolation nodes
        neighbors = [m for m in g["members"] if idx in (m["ni"],m["nj"])]
        half = max((m["profile"]["b"] or m["profile"]["d"])/2 for m in neighbors)
        if kind=="doubler":
            spec = next(q for q in g["spec"]["local_reinforcements"]
                        if q.get("node_id")==idx or q.get("x_mm")==c[0])
            t = spec["thickness_mm"]
            for sign in (-1,1):
                add(kind,block(c+[0,0,sign*(half+t/2)],(spec.get("width_mm",240),spec.get("height_mm",300),t)))
        elif kind=="bolted_insulated":
            transitions.append(idx)
            sign = 1 if c[2]>0 else -1
            add("isolating_pad",block(c+[0,0,sign*(half+2)],(140,130,4)))
            add("bolted_insulated_adapter",block(c+[0,0,sign*(half+10)],(140,130,12)))
            for dx in (-45.,45.):
                for dy in (-40.,40.):
                    add("insulated_bolt",tube(c+[dx,dy,sign*half],np.array([0.,0.,sign*25]),16.))
        elif kind=="end_diaphragm":
            m = next(m for m in neighbors if m["profile"]["family"]=="BOX")
            p = m["profile"]
            other = pts[m["nj"] if m["ni"]==idx else m["ni"]]
            x = unit(other-c)
            y = unit(np.cross([0.,0.,1.],x)) if abs(x[2])<.999999 else np.array([0.,1.,0.])
            add(kind,prism(rectangle(c,y,np.cross(x,y),p["h"]-2*p["tf"],p["b"]-2*p["tw"]),8*x))
    z = g["spec"]["car_width_mm"]/2+1000
    for contour in g["bridge"]["contours"]+g["bridge"]["obstacles"]:
        add("bridge",prism([(x,y,-z) for x,y in contour["vertices"]],(0.,0.,2*z)))
    return pieces,transitions


def export(folder):
    raw = (folder/"graph.json").read_bytes()
    g = json.loads(raw)
    check(g["engineering_release"] is False,"release flag")
    pieces,transitions = build(g)
    assembly = cq.Assembly(name=folder.name)
    expected,ordered = [],[]
    for name,solids in pieces.items():
        color = BRIDGE if name=="bridge" else STEEL
        assembly.add(cq.Compound.makeCompound(solids),name=name,
                     color=cq.Color(*(v/255 for v in bytes.fromhex(color[1:]))))
        ordered.extend(solids)
        expected.append(dict(name=name,color=color,solids=len(solids),engineering_release=False))
    STEPControl_Writer()
    check(Interface_Static.SetCVal_s("write.step.schema","AP214IS"),"AP214")
    path = folder/("deep_span_p1_"+folder.name+".step")
    check(not path.exists(),"output exists")
    assembly.export(str(path),"STEP",mode="default",write_pcurves=False)
    doc = product_readback(path,expected)
    solids = cq.importers.importStep(str(path)).solids().vals()
    check(len(solids)==len(ordered),"solid count")
    for i,(shape,ref) in enumerate(zip(solids,ordered)):
        check(shape.isValid() and math.isclose(shape.Volume(),ref.Volume(),rel_tol=1.e-7)
              and np.allclose(bbox(shape),bbox(ref),atol=1.e-4,rtol=0),f"STEP geometry {i}")
    nb = len(pieces["bridge"])
    bridge = cq.Compound.makeCompound(solids[-nb:])
    gap = math.inf
    common = 0.
    # No wheel-rail contact hardware is included. Audit *all* actual members
    # including portal steel. Pairwise checks avoid self-boolean of welded joints.
    for shape in solids[:-nb]:
        dist = BRepExtrema_DistShapeShape(shape.wrapped,bridge.wrapped)
        check(dist.IsDone(),"OCCT distance")
        gap = min(gap,dist.Value())
        op = BRepAlgoAPI_Common(shape.wrapped,bridge.wrapped)
        check(op.IsDone(),"OCCT intersection")
        common += math.fsum(abs(s.Volume()) for s in cq.Shape.cast(op.Shape()).Solids())
    check(common==0 and gap>=max(150,g["bridge"]["min_clearance_mm"])-1.e-5,
          f"clash={common} clearance={gap}")
    report = dict(case=folder.name,graph_sha256=hashlib.sha256(raw).hexdigest(),
                  step_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  packages=[(k,version(k)) for k in ("cadquery","cadquery-ocp","manifold3d")],
                  solids=len(solids),vehicle_solids=len(solids)-nb,bridge_solids=nb,
                  interface_exclusions=0,transition_nodes=transitions,groups=expected,xcaf=doc,
                  common_mm3=common,min_clearance_mm=gap,engineering_release=False)
    with (folder/"occt.json").open("x",encoding="utf8") as f:
        json.dump(report,f,allow_nan=False,sort_keys=True)


if __name__=="__main__":
    export(Path(sys.argv[1]))

