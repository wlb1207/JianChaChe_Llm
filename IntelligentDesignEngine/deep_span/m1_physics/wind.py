"""Transverse X wind on fabricated YZ silhouettes, in mm and N/Pa.

GB/T 3811-2008 4.2.2.3, Tables 16/17 and Eq. 14. Unequal, stepped
frames are a strip-wise engineering approximation to parallel screens.
"""
from collections import defaultdict
import math
import numpy as np
from ..ansys_compiler import require
from ..mfg.mfg_assembly import prism_caps
from ..mfg.walkability_gate import bounds

DRAG = 1.70  # single plane truss, straight-sided sections
RATIOS = (.5,1.,2.,4.,5.,6.)
SOLIDITY = (.1,.2,.3,.4,.5,.6)
SHIELD = np.array([[.75,.40,.32,.21,.15,.10],
                   [.92,.75,.59,.43,.25,.10],
                   [.95,.80,.63,.50,.33,.20],
                   [1.,.88,.76,.66,.55,.45],
                   [1.,.95,.88,.81,.75,.68],
                   [1.,1.,1.,1.,1.,1.]])


def shielding(phi,ratio):
    require(0.<phi<=1.+1.e-9 and 0.<ratio<math.inf,"invalid wind screen")
    if phi<.1:
        return 1.  # no discount for an unusually sparse screen
    # Hold the nearest tabulated spacing below a/b=.5. No extrapolation.
    return float(np.interp(ratio,RATIOS,[np.interp(phi,SOLIDITY,r) for r in SHIELD]))


def _outline(part):
    """Convex outer projection of each cut, including actual compound caps.

    Closed ends occlude voids and drilling. Round fittings use their outside
    envelopes. A tilted tube is never replaced by its full YZ bounding box.
    """
    shape=part.get("shape") or part["cut_geometry"]
    if shape[0]!="prism":
        lo,hi=bounds(dict(shape=shape))
        y,z=lo[1:]
        Y,Z=hi[1:]
        return [(y,z),(Y,z),(Y,Z),(y,Z)]
    pts=sorted(set(map(tuple,np.round(np.vstack(prism_caps(dict(part,shape=shape)))[:,1:],7))))
    def chain(seq):
        out=[]
        for y,z in seq:
            while len(out)>1:
                (a,b),(c,d)=out[-2:]
                if (c-a)*(z-b)>(d-b)*(y-a):
                    break
                out.pop()
            out.append((y,z))
        return out[:-1]
    return chain(pts)+chain(reversed(pts))


def _union(parts):
    """Sweep exterior polygons and integrate occupied intervals, once per screen."""
    outlines=[_outline(p) for p in parts]
    yz=np.asarray([pt for loop in outlines for pt in loop])
    extent=np.r_[yz.min(0),yz.max(0)]
    events=defaultdict(list)
    for i,poly in enumerate(outlines):
        for j,((y,z),(Y,Z)) in enumerate(zip(poly,poly[1:]+poly[:1])):
            if abs(Y-y)<1.e-8:
                continue
            k=(Z-z)/(Y-y)
            events[min(y,Y)].append(((i,j),(k,z-y*k)))
            events[max(y,Y)].append(((i,j),None))
    active={}
    slices=[]
    ys=sorted(events)
    for y,Y in zip(ys,ys[1:]):
        for key,line in events[y]:
            if line is None:
                del active[key]
            else:
                active[key]=line
        if not active:
            continue
        # Break the sweep where two slanted boundaries exchange order.
        lines=list(set(active.values()))
        cuts={y,Y}
        for j,(a,b) in enumerate(lines):
            for c,d in lines[:j]:
                if abs(a-c)>1.e-12:
                    u=(d-b)/(a-c)
                    if y+1.e-8<u<Y-1.e-8:
                        cuts.add(u)
        levels=sorted(cuts)
        for start,stop in zip(levels,levels[1:]):
            for xi in (-.5773502691896258,.5773502691896258):
                height=(start+stop+xi*(stop-start))/2
                segments=defaultdict(list)
                for (i,_),(a,b) in active.items():
                    segments[i].append(a*height+b)
                right=-math.inf
                for lo,hi in sorted((min(v),max(v)) for v in segments.values()):
                    lo=max(lo,right)
                    if hi>lo:
                        slices.append((height,(lo+hi)/2,(hi-lo)*(stop-start)*.5e-6))
                    right=max(hi,right)
    return extent,np.asarray(slices)


def _stations(g,l):
    nodes=g["nodes"]
    ends=defaultdict(set)
    for e in g["beams"]:
        if e["kind"] in ("vertical web","tower post","P16 post","portal leg"):
            for j in (e["i"],e["j"]):
                ends[round(float(nodes[j-1,0]),5)].add(j-1)
    if not ends:  # older imported lattices use a different member taxonomy
        for i,x in enumerate(nodes[:,0]):
            ends[round(float(x),5)].add(i)
    return ends


def _tributary(g,ids,points):
    """Interpolate the resultant onto adjacent elevations and the two truss planes.

    A real overhang outside the extreme station is carried by a local end
    couple. Internal strips reproduce both first moments by force alone.
    """
    xyz=g["nodes"]
    y,z,area=points.T
    output=np.zeros((len(xyz),6))
    groups=[sorted((i for i in ids if xyz[i,2]*s>0),key=lambda i:xyz[i,1]) for s in (-1,1)]
    if not all(groups):
        groups=[sorted(ids,key=lambda i:xyz[i,1])]
    def elevation(nodes):
        heights=xyz[nodes,1]
        high=np.searchsorted(heights,y).clip(0,len(nodes)-1)
        low=(high-1).clip(0)
        span=heights[high]-heights[low]
        ratio=np.divide(y-heights[low],span,out=np.zeros_like(y),where=span>1.e-8).clip(0,1)
        a,b=np.asarray(nodes)[low],np.asarray(nodes)[high]
        return a,b,ratio,xyz[a,2]*(1-ratio)+xyz[b,2]*ratio
    columns=[elevation(group) for group in groups]
    if len(columns)==2:
        left,right=columns[0][-1],columns[1][-1]
        r=((z-left)/(right-left)).clip(0,1)
        factors=(1-r,r)
        dz=z-(left*(1-r)+right*r)
    else:
        factors=(1.,)
        dz=z-columns[0][-1]
    for (a,b,t,_),f in zip(columns,factors):
        dy=y-(xyz[a,1]*(1-t)+xyz[b,1]*t)
        for ids,w in ((a,1-t),(b,t)):
            loads=f*w*area
            for axis,v in ((0,loads),(4,loads*dz),(5,-loads*dy)):
                np.add.at(output[:,axis],ids,v)
    return output


def exposure(g,l,items):
    """Use one set of cut screens for all signed, proof and parked states."""
    stations=_stations(g,l)
    xs=np.asarray(sorted(stations))
    faces=defaultdict(list)
    for p in items:
        x=p["centroid_mm"][0]
        faces[float(xs[np.argmin(abs(xs-x))])].append(p)
    left,right=l["sides"]["left"],l["sides"]["right"]
    screens=[]
    for x,parts in sorted(faces.items()):
        extent,points=_union(parts)
        y,z,Y,Z=extent
        gross=(Y-y)*(Z-z)*1.e-6
        solid=float(points[:,2].sum())
        require(0.<solid<=gross+1.e-7,"nonphysical wind area")
        zone=("left tower" if x<left["base_x"] else "right tower" if x>right["base_x"]
              else "left ramp" if x<left["toe"] else "right ramp" if x>right["toe"] else "span")
        screens.append((x,zone,extent,points,gross,solid))
    results={}
    for wind in (1,-1):
        previous=None
        forces=np.zeros((len(g["nodes"]),6))
        planes=[]
        for x,zone,extent,points,gross,solid in screens[::wind]:
            y,z,Y,Z=extent
            ratio=None
            eta=factor=1.
            overlap=0.
            if previous is not None and previous["zone"]==zone:
                a,b,A,B=previous["bounds_yz_mm"]
                ratio=abs(x-previous["x_mm"])/(B-b)
                eta=shielding(previous["solidity"],ratio)
                # Apply the series only to the common frame envelope. New
                # exposure on a rising ramp sees full incident pressure.
                overlap=max(0.,min(Y,A)-max(y,a))*max(0.,min(Z,B)-max(z,b))*1.e-6/gross
                factor=1.-overlap+overlap*eta*previous["factor"]
            area=solid*factor
            forces+=factor*_tributary(g,stations[x],points)
            yc,zc=np.average(points[:,:2],axis=0,weights=points[:,2])
            previous=dict(x_mm=x,zone=zone,bounds_yz_mm=list(extent),gross_m2=gross,
                          solid_m2=solid,solidity=solid/gross,spacing_ratio=ratio,eta=eta,
                          overlap=overlap,factor=factor,area_m2=area,cp_y=yc,cp_z=zc)
            planes.append(previous)
        A=math.fsum(p["area_m2"] for p in planes)
        cp=[math.fsum(p["area_m2"]*p[k] for p in planes)/A for k in ("cp_y","cp_z")]
        moment=(np.cross(g["nodes"],forces[:,:3])+forces[:,3:]).sum(0)
        require(abs(forces[:,0].sum()-A)<1.e-8 and
                np.allclose(moment,[0,A*cp[1],-A*cp[0]],atol=1.e-6,rtol=0.),
                "wind resultant or pressure centre")
        ids=np.flatnonzero(forces[:,0]>1.e-12)
        zones={name:math.fsum(p["area_m2"] for p in planes if p["zone"]==name)/A
               for name in sorted({p["zone"] for p in planes})}
        if g.get("geometry_revision")=="R1":
            require(len(ids)>4 and all(zones.get(z,0.)>0 for z in ("span","left tower","right tower")),
                    "incomplete transverse wind path")
        results[str(wind)]=dict(area_m2=A,cp_y=cp[0],cp_z=cp[1],drag=DRAG,
            planes=planes,zone_fractions=zones,node_count=len(ids),max_node_fraction=max(forces[:,0])/A,
            nodes=[dict(node=int(i+1),area_m2=forces[i,0],my=forces[i,4],mz=forces[i,5]) for i in ids])
    return results
