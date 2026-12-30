"""Geometric screening. Clearance bounds do not constitute ergonomics certification."""
import numpy as np
from .auto_envelope import underside,FLOOR
from ..ansys_compiler import require
from ..p3.semantic_contract import obj


def bounds(p):
    kind,a,d,*extra=p["shape"]
    a,d=np.array(a),np.array(d)
    if kind=="pipe":
        r=extra[0]*np.array([0,np.linalg.norm(d)/abs(d[0]),1])
        return np.minimum(a,a+d)-r,np.maximum(a,a+d)+r
    if kind=="round":
        r=extra[0]*np.sqrt(1-(d/np.linalg.norm(d))**2)
        return np.minimum(a,a+d)-r,np.maximum(a,a+d)+r
    if kind=="block":
        return a,a+d
    nodes=np.vstack((a,a+d))
    return nodes.min(0),nodes.max(0)


def pairs(boxes):
    lo,hi=np.array(boxes).transpose(1,0,2)
    for i in range(len(lo)):
        sel=np.min(np.minimum(hi[i],hi[:i])-np.maximum(lo[i],lo[:i]),axis=1)>1.e-5
        for j in np.flatnonzero(sel):
            yield int(j),i


def distances(lines,tread):
    """Extrema along each concrete segment to the finished horizontal walking planes.
    In each tread-end interval the squared distances are quadratics. The maximum
    of their lower envelope occurs at a boundary or an intersection."""
    out={}
    L,R,H=np.array(tread).T
    for name,p,q in lines:
        dx,dy=np.subtract(q,p)
        record=out.setdefault(name,dict(vertical_mm=[np.inf,0],nearest_mm=[np.inf,0]))
        vertical,near=record.values()
        knots=[0,1]
        if dx:
            knots=sorted(set(np.clip(np.r_[0,1,(L-p[0])/dx,(R-p[0])/dx],0,1)))
        for u,v in zip(knots,knots[1:]):
            x,y=p+np.array([dx,dy])*u
            run,rise=dx*(v-u),dy*(v-u)
            inside=(L<=x+run*.5)&(x+run*.5<=R)
            require(inside.any(),"uncovered soffit")
            vertical[0]=min(vertical[0],min(y,y+rise)-H[inside].max())
            vertical[1]=max(vertical[1],max(y,y+rise)-H[inside].min())
            d=np.where(inside,0,x-np.clip(x,L,R))
            r=np.where(inside,0,run)
            A=r*r+rise*rise
            B=2*(d*r+(y-H)*rise)
            C=d*d+(y-H)**2
            t=np.clip(-B/(2*np.maximum(A,1.e-16)),0,1)
            minima=(A*t+B)*t+C
            near[0]=min(near[0],np.sqrt(max(0,minima.min())))
            candidates=np.flatnonzero(minima<=np.maximum(C,A+B+C).min()+1.e-6)
            samples=[0,1]
            for i,j in enumerate(candidates):
                for k in candidates[:i]:
                    for t in np.roots([A[j]-A[k],B[j]-B[k],C[j]-C[k]]):
                        if np.isreal(t) and 0<t.real<1:
                            samples.append(t.real)
            t=np.array(samples)[:,None]
            near[1]=max(near[1],np.sqrt(((A*t+B)*t+C).min(1).max()))
    return out


def interfaces(parts):
    headers=[bounds(p) for p in parts if p["kind"] in ("H160 header","H200 header")]
    knees=[p for p in parts if p["kind"]=="knee"]
    areas=[]
    legs=[p for p in parts if p["kind"]=="portal leg"]
    require(len(knees)==len(legs) and len(legs) in (2*len(headers),4*len(headers)) and headers,"knee count")
    for row in knees:
        _,pts,vec,_=row["shape"]
        a,b,c=np.asarray(pts)
        slope=(c[0]-a[0])/(a[1]-c[1])
        require(a[0]==b[0] and a[1]==b[1]>c[1] and np.allclose(vec,[12*np.hypot(1,slope),0,0]),"YZ knee")
        if slope:
            # Only the top edge bears on the header, not the entire sloping plate.
            require(any(np.allclose(np.mean(p["shape"][1],axis=0)+p["shape"][2],
                       [a[0]+vec[0]/2+16*slope,a[1]-16,np.sign(a[2])*650])
                       and abs(p["shape"][2][0]+slope*p["shape"][2][1])<1.e-6 for p in legs),"leg/knee mismatch")
        lo,hi=bounds(row)
        lo[0],hi[0]=a[0],a[0]+vec[0]
        require(any(abs(lo2[1]-hi[1])<1.e-5 and
                    all(lo2[i]<=lo[i] and hi[i]<=hi2[i] for i in (0,2)) for lo2,hi2 in headers)
                and min(abs(a[2]),abs(b[2]))>=425 and a[2]*b[2]>0,"knee bearing")
        areas.append(abs(a[2]-b[2])*vec[0])
    strips=[bounds(p) for p in parts if p["kind"]=="running strip"]
    gaps=[]
    for p in parts:
        if p["kind"]=="guide clevis":
            lo,hi=bounds(p)
            gaps.append(min(lo[1]-b[1] for a,b in strips if all(
                min(hi[i],b[i])>max(lo[i],a[i]) for i in (0,2))))
    require(len(gaps)==4*len(headers) and min(gaps)>=12,"guide clearance")
    return min(areas),min(gaps)


def hook_gap(parts, *, historical=False):
    rails=[bounds(p) for p in parts if p["kind"]=="HN200 rail"]
    gaps=[]
    new = any(p["kind"]=="anti_derail_hook" for p in parts)
    require(new or historical,"missing anti_derail_hook")
    for p in parts:
        if p["kind"]!=("anti_derail_hook" if new else "retaining hook"):
            continue
        pts=np.asarray(p["shape"][1])
        for lo,hi in rails:
            inside=pts[(pts[:,0]>=lo[0])&(pts[:,0]<=hi[0])]
            if len(inside):
                gaps.append(lo[1]-inside[:,1].max())
                if new:
                    # Check the outboard cheek at mid-thickness of the lower
                    # flange as well as the underside of the return lip.
                    mid=lo[1]+4.
                    xx=[x for (x,y,z),(u,v,w) in zip(pts,np.roll(pts,-1,axis=0))
                        if x==u and min(y,v)<mid<max(y,v)]
                    require(len(xx)==2,"missing side of hook")
                    lateral=max(min(xx)-hi[0],lo[0]-max(xx))
                    require(8<=lateral<=12,"lateral hook clearance")
    require(rails and len(gaps)==4*len(rails) and (8<=min(gaps)<=max(gaps)<=12 if new else min(gaps)>=6),"hook clearance")
    return min(gaps)


def walkability_gate(layout,assembly,*,historical=False):
    l=layout
    require(l["brace"] in ("bottom_x","k_plan"),"overhead crossing")
    for stay in l["stays"]:
        require(stay["elevation_angle_deg"]>=22 and stay.get("mast") and stay.get("inter_rail_tie"),
                "unsupported stay")
    require(np.max(np.diff(l["cuts"]))<=12500,"module limit")
    for name,side in l["sides"].items():
        base=side["base_x"]
        floor=side["base_y"]
        require(any(abs(v-base)<.001 and abs(Y-floor)<.001 for u,y,v,Y,t in l["paths"]),
                "disconnected stair landing")
        bottoms=[bounds(p) for p in assembly["parts"] if p["kind"]=="landing grate edge"]
        require(any(abs((a[0] if side["sign"]>0 else b[0])-base)<.001 and
                abs(b[1]-floor)<.001 for a,b in bottoms),"floating tower")
    hook = "retaining hook" if historical else "anti_derail_hook"
    for feature in ("ladder rung","P16 rail","bearing block",hook,"yaw pivot"):
        require(any(p["kind"]==feature for p in assembly["parts"]),"missing "+feature)
    require(l["portal"] in ("vertical","a_frame"),"portal")
    for side in l["sides"].values():
        require(1600<=side["height"]<=4200 and side["height"]/side["width"]<=3.5
                and side["height"]/side["tiers"]<=1350,"tower")
        require(abs(side["platform"]-side["deck"]-side["barrier"]+(800 if side["barrier"] else 400))<.01,"side clearance")
        s=side["sign"]
        face=max([s*side["edge"]]+[s*x for c in l["contours"][l["concrete"]:] for x,y in c])
        require(350<=s*side["base_x"]-face<=450 and
                abs(s*side["base_x"]-face-side["gap_mm"])<.001,"tower standoff")
        if side["height"]>3000:
            require(sum(p["kind"]=="cage strap" and bounds(p)[0][0]*side["sign"]>0
                        for p in assembly["parts"])==5,"cage straps")
    tread=[]
    head=1.e9
    for a,y,b,Y,steps in l["paths"]:
        if abs(Y-y)>abs(b-a)*.14055:
            require(steps and 140-1e-6<=abs(Y-y)/len(steps)<=195.00001,"stair rise")
        for x,X,h in steps or [(a,b,y)]:
            if steps:
                require(239.999<=abs(X-x)<=270.001,"pitch")
            tread.append((*sorted([x,X]),h))
            for u in (x,X):
                if min(s["edge"] for s in l["sides"].values())<=u<=max(s["edge"] for s in l["sides"].values()):
                    head=min(head,underside(l["surface"],u)-h-2)
    tread.sort()
    require(all(abs(q[0]-p[1])<.001 for p,q in zip(tread,tread[1:])),"floor discontinuity")
    for p in assembly["parts"]:
        if p["group"].startswith("11"):
            continue
        lo,hi=bounds(p)
        if p["kind"]=="gravity diagonal":
            _,start,vec,_=p["shape"]
            require(abs(start[0][0])<=abs(start[0][0]+vec[0])+1.e-5,"compression diagonal")
        if hi[2]<=-425 or lo[2]>=425 or hi[0]<=tread[0][0] or lo[0]>=tread[-1][1]:
            continue
        # Angled structure is evaluated at the clipped overlap, not its world AABB.
        for u,v,h in tread:
            if lo[0]>=v-1.e-5 or hi[0]<=u+1.e-5 or hi[1]<=h+2.001:
                continue
            if p["shape"][0]=="prism" and abs(p["shape"][2][0])>.001:
                start,vec=p["shape"][1:3]
                slope=vec[1]/vec[0]
                top=max(y+slope*(x-X) for X,y,z in start for x in (max(lo[0],u),min(v,hi[0])))
                if top<=h+.001:
                    continue
            head=min(head,lo[1]-h)
            require(head>=1800,p["id"]+" head obstruction "+p["kind"])
    metrics=distances(l["surface"],tread)
    reach=max(v["nearest_mm"][1] for v in metrics.values())
    require(reach<=2300 and head>=1800,"reach or headroom")
    knee,guide=interfaces(assembly["parts"])
    chord=min(-bounds(p)[1][1] for p in assembly["parts"] if p["kind"].endswith(" chord")
              and any(bounds(p)[0][0]<=x<=bounds(p)[1][0] for x in l["rails"]))
    require(chord>=900,"upper chord clearance")
    parts=[p for p in assembly["parts"] if p["group"][:2] not in ("10","11")]
    require(all(p["length_mm"]<=12500.001 for p in parts),"stock exceeds transport limit")
    for p in parts:
        a,b=bounds(p)
        if p["kind"] not in ("M20 shank","coupler bolt"):
            require(not any(a[0]+.0001<x<b[0]-.0001 for x in l["cuts"][1:-1]),
                    "splice crossing "+p["kind"])
    primary=[p for p in parts if not p["group"].startswith("03")
             or p["kind"] in ("portal leg","knee","H160 header","H200 header","header rib")]
    gap,side_gap=projected_clearance(l,primary)
    datum = l.get("floor_mm",FLOOR)
    return obj(hook_clearance_mm=hook_gap(assembly["parts"],historical=historical),
               trays=tray_audit(parts,datum),gusset_min_area_mm2=node_contacts(parts),
               standing_distances=metrics,knee_area_mm2=knee,guide_gap_mm=guide,
               floor_depth_mm=-datum,normative_waivers=l.get("normative_waivers",[]),total_drop_mm=-min(bounds(p)[0][1] for p in parts),
               min_bridge_clearance_mm=gap,min_barrier_horizontal_clearance_mm=side_gap,
               soffit_to_upper_chord_mm=chord,max_inspection_reach_mm=reach,
               clear_head_mm=head,checked_width_mm=850,walk_width_mm=1040,
               tower_heights_mm={k:s["height"] for k,s in l["sides"].items()})


def projected_clearance(l,parts):
    """Conservative XY bounds. Convex enclosure of the part vs each exact bridge edge.
    The reference extrusion covers Z. Cylinders are bounded by their enclosing box.
    """
    from scipy.spatial import ConvexHull
    low,high=np.array([bounds(p) for p in parts]).transpose(1,0,2)
    gap=1.e8
    side_gap=1.e8
    for j,contour in enumerate(l["contours"]):
        poly=np.asarray(contour,dtype=float)
        floor,ceil=poly.min(0),poly.max(0)
        dx=np.maximum(low[:,:2]-ceil,floor-high[:,:2])
        if j>=l["concrete"]:
            facing=dx[:,1]<=0
            if facing.any():
                side_gap=min(side_gap,dx[facing,0].min())
        for i in np.argsort(dx.max(1)):
            if max(dx[i])>=gap:
                break
            shape,a,d,*_=parts[i]["shape"]
            if shape=="pipe":
                offset=np.array([0,parts[i]["shape"][3]*np.linalg.norm(d)/abs(d[0])])
                A=np.asarray(a[:2]); B=A+np.asarray(d[:2])
                pts=np.array([A-offset,B-offset,B+offset,A+offset])
            elif shape=="prism":
                pts=np.unique(np.vstack((a,np.array(a)+d))[:,:2],axis=0)
                pts=pts[ConvexHull(pts).vertices]
            else:
                x,y=low[i,:2]
                X,Y=high[i,:2]
                pts=np.array([[x,y],[X,y],[X,Y],[x,Y]])
            p=np.roll(pts,1,axis=0)
            q=np.roll(poly,1,axis=0)
            def cross(a,b):
                return a[...,0]*b[...,1]-a[...,1]*b[...,0]
            def orient(a,b,c,d):
                return cross(a-b,c-b)*cross(a-b,d-b)
            if ((orient(p[:,None],pts[:,None],poly,q)<0)&
                    (orient(poly,q,p[:,None],pts[:,None])<0)).any():
                raise ValueError("section penetration")
            for point,A,B in ((pts,poly,q),(poly,pts,p)):
                ax,ay=A.T
                bx,by=B.T
                x,y=point.T[:,:,None]
                active=(ay>y)!=(by>y)
                ray=ax+(y-ay)*(bx-ax)/np.where(active,by-ay,1.)
                require(not np.any((active&(ray>x)).sum(1)%2),"section containment")
                e=B-A
                v=point[:,None,:]-A
                t=(v*e).sum(-1)/np.maximum((e*e).sum(-1),1.e-14)
                gap=min(gap,float(np.linalg.norm(v-np.clip(t,0,1)[...,None]*e,axis=-1).min()))
    require(gap>=180-1.e-5 and side_gap>=350-1.e-5,"projected clearance")
    return gap,None if side_gap==1.e8 else float(side_gap)


def node_contacts(parts):
    """Actual outer flat RHS faces in XY, clipped against each welded cheek."""
    from scipy.spatial import ConvexHull
    def area(poly,face):
        for a,b,c in face.equations:
            if not len(poly):
                return 0.
            out=[]
            for i,Q in enumerate(poly):
                P=poly[i-1]
                f=a*P[0]+b*P[1]+c
                g=a*Q[0]+b*Q[1]+c
                if (f<0)!=(g<0):
                    out.append(P+f/(f-g)*(Q-P))
                if g<0:
                    out.append(Q)
            poly=np.array(out)
        if len(poly)<3:
            return 0.
        x,y=poly.T
        return abs(x@np.roll(y,1)-y@np.roll(x,1))/2
    faces=[]
    for p in parts:
        k=p["kind"]
        if k not in ("gravity diagonal","vertical web") and not k.endswith(" chord"):
            continue
        if not p["section"].startswith(("RHS ","BOX ")):
            continue
        _,a,d,_=p["shape"]
        vs=np.vstack((a,np.array(a)+d))
        z=vs[np.argmax(abs(vs[:,2])),2]
        face=vs[np.isclose(vs[:,2],z),:2]
        faces.append(("chord" if k.endswith(" chord") else k,z,face[:,0].min(),face[:,0].max(),ConvexHull(face)))
    minima={}
    for p in parts:
        if p["kind"]!="node gusset":
            continue
        lo,hi=bounds(p)
        z=lo[2] if lo[2]>0 else hi[2]
        hits={}
        for key,plane,x,X,face in faces:
            if abs(z-plane)>.001 or lo[0]>=X or x>=hi[0]:
                continue
            hits[key]=max(hits.get(key,0.),area(np.asarray(p["shape"][1])[:,:2],face))
        require(hits.get("vertical web",0)>100 and hits.get("gravity diagonal",0)>100,"gusset misses web")
        if all(r["section"].startswith(("RHS ","BOX ")) for r in parts if r["kind"].endswith(" chord")):
            require(hits.get("chord",0)>100,"gusset misses chord")
        for k,v in hits.items():
            minima[k]=min(v,minima.get(k,v))
    return minima


def tray_audit(parts,floor):
    trays=[bounds(p) for p in parts if p["kind"]=="ballast tray"]
    beams=[bounds(p) for p in parts if p["kind"] in ("lower tie","tray joist","tray stringer")]
    for a,b in trays:
        supports=[lo for lo,hi in beams if abs(hi[1]-a[1])<.001 and a[0]<=lo[0] and hi[0]<=b[0]]
        require(len(supports)>=2 and a[1]>=floor-700,"tray support")
    for p in parts:
        if p["kind"]=="trim ballast":
            lo,hi=bounds(p)
            require(any(a[0]<=lo[0]<hi[0]<=b[0] and a[2]<=lo[2]<hi[2]<=b[2]
                        and b[1]<=lo[1]<hi[1]<=floor-150 for a,b in trays),"ballast containment")
    for k in ("hold down bolt","retainer angle cap","end stop"):
        require(sum(p["kind"]==k for p in parts)==len(trays)*(4 if k=="hold down bolt" else 2),k)
    return len(trays)

