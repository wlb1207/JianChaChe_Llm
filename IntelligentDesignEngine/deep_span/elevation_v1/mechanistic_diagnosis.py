"""Timoshenko assembly adapted from unified. Explicit per-element constitutive data."""
from .headroom_reconfig import *
from ..unified.ansys_verifier import CHORD,KINDS
from ..unified.loads_gb3811 import projection,FAMILY,G
from ..unified.fast_solver import section
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix,diags
from scipy.sparse.linalg import splu,eigsh,LinearOperator
KINDS=KINDS+('compact header','portal stay','sill end shoe')

def _prism_integral(row, loop):
    """Signed triangular fan extruded between planes, including first moment.

    Splitting each ruled wedge into three tetrahedra also works for a concave
    sheet. Negative fan triangles must cancel before taking the absolute value.
    """
    lo, hi = ma.prism_caps(row, loop)
    if len(lo)==4 and "end_planes" not in row and np.allclose(
            lo[0]+lo[2], lo[1]+lo[3], rtol=0., atol=1.e-9):
        vol = abs(np.cross(lo[1]-lo[0],lo[3]-lo[0])@(hi[0]-lo[0]))
        return vol, vol*(lo[0]+hi[2])/2
    a = np.broadcast_to(lo[0], lo[1:-1].shape)
    A = np.broadcast_to(hi[0], a.shape)
    b,c,B,C = lo[1:-1],lo[2:],hi[1:-1],hi[2:]
    blocks = np.concatenate([np.stack(v,axis=1) for v in
                             ((a,b,c,C),(a,b,C,B),(a,B,C,A))])
    dv = np.linalg.det(blocks[:,1:]-blocks[:,:1])/6.
    vol = dv.sum()
    return abs(vol), np.sign(vol)*(dv @ blocks.mean(1))


def _drilling(row):
    """Net removal of through holes and concentric counterbores, clipped to stock."""
    volume, moment = 0., np.zeros(3)
    for axis,key in enumerate(("bores","vertical_bores","longitudinal_bores")):
        holes = {}
        for x,y,z,travel,radius in row.get(key,()):
            p = np.array([x,y,z],float)
            lo,hi = bounds(row)
            i,j = max(lo[axis],p[axis]),min(hi[axis],p[axis]+travel)
            require(i<j and radius>0,"invalid drill interval")
            p[axis] = 0.
            holes.setdefault(tuple(p),[]).append((i,j,radius))
        for center, steps in holes.items():
            limits = sorted({x for low,high,_ in steps for x in (low,high)})
            for low,high in zip(limits,limits[1:]):
                radius = max((r for i,j,r in steps if i<=low and j>=high),default=0.)
                removed = np.pi*radius**2*(high-low)
                volume += removed
                moment += removed*(np.array(center)+np.eye(3)[axis]*(low+high)/2)
    return volume,moment


def solid_properties(p):
    typ,a,d,*extra=p["shape"]
    if typ=="block":
        volume=np.prod(d)
        moment=volume*(np.asarray(a)+np.asarray(d)/2)
    elif typ in ("round","pipe"):
        volume=np.pi*np.linalg.norm(d)*(extra[0]**2-extra[1]**2)
        moment=volume*(np.asarray(a)+np.asarray(d)/2)
    else:
        volume,moment=_prism_integral(p,a)
        for loop in extra[0]:
            hole,first=_prism_integral(p,loop)
            volume-=hole
            moment-=first
    removed,first=_drilling(p)
    volume-=removed
    require(volume>0 and np.isfinite(volume),"invalid solid "+p["id"])
    return float(volume),(moment-first)/volume


def takeoff(parts):
    out=[]
    for p in sorted(parts,key=lambda p:p["group"]):
        if p["group"][:2] in ("10","11"):
            continue
        if "shape" not in p:
            p = dict(p,shape=p["cut_geometry"])
        vol,centroid = solid_properties(p)
        out.append(dict(p,cut_geometry=p["shape"],centroid_mm=centroid,
                        total_mass_kg=vol*p["rho_t_mm3"]*1000,volume_mm3=vol))
    return out


def line(p,mpp):
    k=p["kind"]
    if p["section"].startswith("CHS"):
        _,a,v,r,ri=p["cut_geometry"]
        a=np.array(a)
        ri+=.3*mpp
        kg=np.linalg.norm(v)*np.pi*(r*r-ri*ri)*7.85e-6
        return obj(id=p["id"],kind=k,a=a,b=a+v,z=[0.,0.,1.],section=["CTUBE",ri,r,64],mass=kg,mat=1)
    _,pts,v,_=p["cut_geometry"]
    a=np.mean(pts,axis=0)
    b=a+v
    orient=np.subtract(pts[-1],pts[0])
    if p["section"].startswith(("RHS","BOX")):
        w,h,t=map(float,p["section"].split()[1].split("x"))
        t-=.3*mpp
        kind,dims="HREC",[w,h,t,t,t,t]
    elif k=="knee":
        x,y,z=pts[0]
        a=np.array([pts[2][0]+v[0]/2,y-350,z])
        b=np.array([x+v[0]/2,y,pts[1][2]])
        orient=np.array([1.,(a[0]-b[0])/350,0])
        dims=[p["volume_mm3"]/12/np.linalg.norm(b-a),12.]
        kind="RECT"
    elif p["section"].startswith(("flat","FB")):
        kind="RECT"
        th=float(p["section"].split()[1].split("x")[-1])
        dims=[p["volume_mm3"]/th/np.linalg.norm(b-a),th]
    else:
        raise ValueError("unsupported beam stock "+p["section"])
    L=np.linalg.norm(b-a)
    n=(b-a)/L
    z=orient-(orient@n)*n
    z/=np.linalg.norm(z)
    if kind=="HREC":
        area=w*h-(w-2*t)*(h-2*t)
    elif kind=="I":
        area=2*w*t+(h-2*t)*t
    else:
        area=np.prod(dims)
    mat=p["mat"]
    kg=L*area*p["rho_t_mm3"]*1000
    require(mpp or abs(kg-p["total_mass_kg"])<.001,"member mass "+p["id"])
    return obj(id=p["id"],kind=k,a=a,b=b,z=z,section=[kind,*dims],mass=kg,mat=mat)


def _safety_seat(part, supports, xyz):
    """One lump at the owning truck station. Retain actual CG for r cross F."""
    x = part["rail_x_mm"]
    z = math.copysign(845.,part["centroid_mm"][2])
    seat = min(supports,key=lambda k:math.hypot(xyz[k-1,0]-x,xyz[k-1,2]-z))
    require(abs(xyz[seat-1,2]-z)<1.e-5 and abs(xyz[seat-1,0]-x)<100.,
            "missing safety equipment support "+part["id"])
    return [(seat,1.)]


def _ssot_mesh(items,rails,mpp):
    """Intersect uncut structural axes, then distribute *cut* stock mass.

    Endpoints are set by the shop, including the continuation through a
    plate or a hollow receiver. Only a specified real eccentricity may
    create a constraint. No tolerance-based nearest-member attachment.
    """
    require(not mpp, "R1 requires nominal shop stock")
    stock = [p for p in items if "fea_axis" in p]
    members = [line(p,False) for p in stock]
    first,last = np.array([p["fea_axis"] for p in stock],float).transpose(1,0,2)
    vectors = last-first
    lengths = np.linalg.norm(vectors,axis=1)
    require(np.isfinite(lengths).all() and min(lengths)>1e-5,"invalid structural axis")
    units = vectors/lengths[:,None]
    cuts = [[0.,1.] for _ in members]
    links, seats = [], []
    tol = 1.e-5

    def station(i,t):
        t = float(np.clip(t,0.,1.))
        for u in cuts[i]:
            if abs(u-t)*lengths[i] < tol:
                return i,u
        cuts[i].append(t)
        return i,t

    def connect(point, kinds=None):
        rel = point-first
        along = np.einsum("ij,ij->i",rel,units)
        error = np.linalg.norm(rel-along[:,None]*units,axis=1)
        hits = np.flatnonzero((error<tol) & (along>=-tol) & (along<=lengths+tol))
        return [station(int(j),along[j]/lengths[j]) for j in hits
                if kinds is None or members[j]["kind"] in kinds]

    for i,(p,m) in enumerate(zip(stock,members)):
        for key in ("a","b"):
            require(np.linalg.norm(np.cross(m[key]-first[i],units[i])) < tol,
                    "off-axis fabrication "+p["id"])
        for end,point in enumerate((first[i],last[i])):
            hits = connect(point)
            if "post_offset_mm" in p:
                offset = p["post_offset_mm"]
                q = point-np.array([0.,0.,offset])
                target = connect(q,("tower post",))
                require(len(target)==1, "unseated tower diagonal")
                links.append(((i,float(end)),target[0],"paired tower web",abs(offset)))
            elif len(hits)==1 and m["kind"] in ("portal leg","portal stay") and end==1:
                x = min(rails,key=lambda x:abs(point[0]-x))
                target = connect([x,*point[1:]],("compact header",))
                require(len(target)==1,"unseated portal")
                links.append(((i,1.),target[0],"header offset",abs(point[0]-x)))
            elif len(hits)==1 and (m["kind"] in CHORD or m["kind"] in (
                    "vertical web","gravity diagonal","lower tie","bottom X",
                    "sway X","portal stay","portal leg","floor joist","sill end shoe")):
                raise ValueError("unshared structural joint "+p["id"]+" "+m["kind"]+" "+str(point))
        if p["kind"]=="compact header":
            for z in p["support_stations"]:
                seats.append(station(i,(z-first[i,2])/vectors[i,2]))

    nodes, index, beams = {}, {}, []
    for i,(p,m) in enumerate(zip(stock,members)):
        stations = sorted(cuts[i])
        for t in stations:
            xyz = tuple(np.round(first[i]+t*vectors[i],7))
            index[i,t] = nodes.setdefault(xyz,len(nodes)+1)
        # Extending the centreline creates stiffness up to the structural
        # joint. Use the cut/axis length ratio only on the inertia term.
        nominal = section(m["section"])[0]*lengths[i]*p["rho_t_mm3"]*1000
        ratio = p["total_mass_kg"]/nominal
        for a,b in zip(stations,stations[1:]):
            ni,nj = index[i,a],index[i,b]
            require(ni!=nj, "zero mesh element")
            beams.append(obj(i=ni,j=nj,part=m["id"],kind=m["kind"],section=m["section"],
                             z=m["z"],mat=m["mat"],mass_scale=ratio))
    rigid, evidence = {}, []
    for a,b,reason,value in links:
        i,j = index[a],index[b]
        if i==j:
            continue
        require(i not in rigid and j not in rigid, "dependent eccentricity")
        rigid[i]=j
        evidence.append(dict(i=i,j=j,reason=reason,offset_mm=float(value),
                             source=stock[a[0]]["id"],receiver=stock[b[0]]["id"]))
    xyz = np.array(list(nodes))
    supports = [index[p] for p in seats]
    require(len(supports)==2*len(rails) and not set(supports)&set(rigid), "support stations")
    masters = sorted(set(nodes.values())-set(rigid))
    tree = cKDTree(xyz[np.array(masters)-1])
    masses = np.zeros(len(nodes))
    ledger = []
    points = {p["id"]:i for i,p in enumerate(stock)}
    for p in items:
        pos,kg = p["centroid_mm"],p["total_mass_kg"]
        beam = p["id"] in points
        if beam:
            i = points[p["id"]]
            allocation = []
            for t,u in zip(sorted(cuts[i]),sorted(cuts[i])[1:]):
                allocation.extend([(index[i,r],(u-t)/2) for r in (t,u)])
        else:
            if p.get("safety_module"):
                allocation = _safety_seat(p,supports,xyz)
            else:
                dist,ids = tree.query(pos,k=4)
                weights = 1./np.maximum(dist,1.)**2
                allocation = [(masters[i],float(w)) for i,w in zip(ids,weights/weights.sum())]
            for node,w in allocation:
                masses[node-1] += w*kg
        ledger.append(obj(id=p["id"],beam=beam,kg=kg,pos=pos,distribution=allocation))
    return obj(nodes=xyz,beams=beams,rigid=sorted(rigid.items()),supports=supports,
               rigid_evidence=evidence,masses=masses,ledger=ledger,
               kg=sum(p["kg"] for p in ledger),members=len(members),geometry_revision="R1")


def mesh(items,rails,mpp):
    if any("fea_axis" in p for p in items):
        return _ssot_mesh(items,rails,mpp)
    members=[line(p,mpp) for p in items if p["kind"] in KINDS and
             (p["kind"]!="landing rail" or p["section"]=="RHS 60x60x4")]
    # Equivalent equal-volume constant-width strips end at the centroids of
    # the linear thickness ramps. Eccentric plate lines are tied at each station.
    for p in items:
        if p["kind"] not in ("flange doubler","cheek doubler"):
            continue
        _,corners,vec,_=p["cut_geometry"]
        points=np.vstack((corners,np.array(corners)+vec))
        length,h,w=np.ptp(points,axis=0)
        center=(points.min(0)+points.max(0))/2
        dx=np.array([length-3*min(h,w),0.,0.])/2
        require(abs(2*dx[0]*h*w*p["rho_t_mm3"]*1000-p["total_mass_kg"])<.0001,"plate volume")
        members.append(obj(id=p["id"],kind=p["kind"],a=center-dx,b=center+dx,
            z=[0.,0.,1.],section=["RECT",h,w],mass=p["total_mass_kg"],mat=p["mat"]))
    A,B=np.array([[r["a"],r["b"]] for r in members]).transpose(1,0,2)
    D=B-A
    L=np.linalg.norm(D,axis=1)
    tags=[r["kind"] for r in members]
    cuts=[[0.,1.] for _ in members]
    links=[]
    def station(j,t):
        u=min(cuts[j],key=lambda u:abs(t-u))
        if abs(u-t)*L[j]<15:
            return (j,u)
        cuts[j].append(t)
        return (j,t)
    def project(i,end,allowed,tol):
        p=A[i]+end*D[i]
        t=np.clip(np.sum((p-A)*D,axis=1)/L**2,0.,1.)
        ds=np.linalg.norm(A+t[:,None]*D-p,axis=1)
        j=min((j for j,k in enumerate(tags) if j!=i and k in allowed),key=lambda j:ds[j])
        if ds[j]<=tol:
            links.append(((i,end),station(j,t[j])))
        else:
            raise ValueError(f"joint {tags[i]} {end} -> {tags[j]} {ds[j]} {p}")
    for i,k in enumerate(tags):
        if k=="root chord" and A[i,1]==-980:
            for r in rails:
                if A[i,0]+340<r<B[i,0]-340:
                    for delta in (-330,330):
                        station(i,(r+delta-A[i,0])/L[i])
        if k in ("flange doubler","cheek doubler"):
            j=min((j for j,k2 in enumerate(tags) if k2=="root chord"),
                  key=lambda j:np.linalg.norm(A[j]+D[j]*np.clip((A[i]-A[j])@D[j]/L[j]**2,0,1)-A[i]))
            for t in (0.,.5,1.):
                r=(A[i,0]+D[i,0]*t-A[j,0])/D[j,0]
                require(0<r<1,"doubler outside root")
                links.append((station(i,t),station(j,r)))
            continue
        if k=="tray stringer":
            for j,tag in enumerate(tags):
                if tag not in ("lower tie","tray joist"):
                    continue
                t=(A[j,0]-A[i,0])/D[i,0]
                if 0<=t<=1:
                    links.append((station(i,t),station(j,(A[i,2]-A[j,2])/D[j,2])))
            continue
        if k=="sway X":
            project(i,0,("floor joist",),80)
            project(i,1,("floor joist",),80)
            continue
        if k in CHORD:
            for e in (0,1):
                project(i,e,CHORD+("tower post",),120)
        elif k=="base sill":
            for t in (40/1500,1-40/1500):
                station(i,t)
        elif k in ("compact header",):
            for z in (-845,845):
                station(i,(z+1040)/2080)
        elif k=="tower post":
            project(i,0,("base sill",),60)
        elif k=="portal leg":
            project(i,0,CHORD,125)
            project(i,1,("compact header",),205 if D[i,0] else 90)
        elif k=="knee":
            project(i,0,("portal leg",),90)
            project(i,1,("compact header",),205 if D[i,0] else 90)
        else:
            allowed={"vertical web":CHORD,"gravity diagonal":CHORD,
                "bottom X":("lower tie",),"lower tie":CHORD,"tray joist":CHORD,
                "floor joist":("vertical web",),"ring rail":("tower post",),
                "landing rail":("tower post",),"tier diagonal":("tower post",),
                "ring tie":("tower post",),"base tie":("base sill",),
                "landing bearer":("landing rail","tower post"),
                "hatch trim":("ring rail","ring tie","hatch trim"),
                "P16 post":("tower post","ring tie"),"P16 rail":("P16 post",),
                "P16 return":("P16 post",)}[k]
            for e in ((0,) if k=="P16 post" else (0,1)):
                project(i,e,allowed,190)
    nodes={}
    index={}
    beams=[]
    for i,m in enumerate(members):
        ids=[]
        for t in sorted(cuts[i]):
            p=tuple(np.round(A[i]+D[i]*t,7))
            index[i,t]=nodes.setdefault(p,len(nodes)+1)
            ids.append(index[i,t])
        for j,h in zip(ids,ids[1:]):
            beams.append(obj(i=j,j=h,part=m["id"],kind=m["kind"],section=m["section"],z=m["z"],mat=m["mat"]))
    xyz=np.array(list(nodes))
    parent={}
    def root(i):
        while i in parent:
            i=parent[i]
        return i
    for a,b in links:
        i,j=root(index[a]),root(index[b])
        if i!=j:
            parent[i]=j
    rigid={i:root(i) for i in parent}
    supports=[nodes[(round(x,7),-320.,z)] for x in rails for z in (-845.,845.)]
    require(not set(supports)&set(rigid),"dependent support")
    masters=sorted(set(nodes.values())-set(rigid))
    tree=cKDTree(xyz[np.array(masters)-1])
    masses=np.zeros(len(nodes))
    effective={m["id"]:m["mass"] for m in members}
    ledger=[]
    tray_nodes=sorted({root(b[k]) for b in beams if b["kind"]=="tray stringer" for k in ("i","j")})
    for p in items:
        m=effective.get(p["id"],p["total_mass_kg"]*(1.05 if mpp and
            (p["group"][:2] in ("04","05") or "grate" in p["kind"]) else 1))
        pos=p["centroid_mm"]
        dist,ix=tree.query(pos,k=4)
        weights=1/np.maximum(dist,1.)**2
        weights/=weights.sum()
        allocation=[(masters[i],float(w)) for i,w in zip(ix,weights)]
        if p["kind"] in ("trim ballast","ballast tray","end stop","retainer angle web","retainer angle cap"):
            ix=[i for i in tray_nodes if abs(xyz[i-1,0]-pos[0])<=1600]
            require(ix,"unsupported tray")
            allocation=[(i,1/len(ix)) for i in ix]
        if p.get("safety_module"):
            allocation = _safety_seat(p,supports,xyz)
        beam=p["id"] in effective
        if not beam:
            for i,w in allocation:
                masses[i-1]+=w*m
        ledger.append(obj(id=p["id"],beam=beam,kg=m,pos=pos,distribution=allocation))
    return obj(nodes=xyz,beams=beams,rigid=sorted(rigid.items()),supports=supports,
               masses=masses,ledger=ledger,kg=sum(p["kg"] for p in ledger),members=len(members))


def load_book(g,v,l,items,mpp):
    xyz=g["nodes"]
    fields=v.fields
    area,cp=projection(items)
    mass=np.array([r["kg"] for r in g["ledger"]])
    pos=np.array([r["pos"] for r in g["ledger"]])
    cg=np.average(pos,axis=0,weights=mass)
    idx=np.array([i-1 for p in g["ledger"] for i,w in p["distribution"]])
    weights=np.array([w*p["kg"] for p in g["ledger"] for i,w in p["distribution"]])
    arms=np.repeat(pos,[len(p["distribution"]) for p in g["ledger"]],axis=0)-xyz[idx]
    def apply(ii,r,f):
        out=np.zeros((len(xyz),6))
        np.add.at(out,ii,np.c_[f,np.cross(r,f)])
        return out
    def point(p,vec):
        i=np.argmin(np.linalg.norm(xyz-p,axis=1))
        return apply([i],[p-xyz[i]],[vec])
    dead=[apply(idx,arms,weights[:,None]*d) for d in np.eye(3)[:2]]
    wind=np.zeros_like(dead[0])
    # Half of the surface force per truss, distributed vertically between the
    # upstream tower's frame stations. Preserve the projected first moment.
    supports=np.array(g["supports"])-1
    cases={}
    info={}
    rated=fields["payload_kn"]*1000*(1.05 if mpp else 1.)
    for lc,(mid,left,right) in FAMILY.items():
        live=[]
        zsplit=(.8,.2) if lc=="LC4" else (.5,.5)
        for z,frac in zip((-650,650),zsplit):
            if mid:
                for x in np.linspace(-.25,.25,9)*fields["gauge_mm"]:
                    live.append(([x,l.get("floor_mm",FLOOR),z],rated*frac*mid/9))
            for key,fraction in zip(("left","right"),(left,right)):
                if fraction:
                    s=l["sides"][key]
                    for dx in (40,s["width"]-40):
                        live.append(([s["base_x"]+s["sign"]*dx,s["platform"]-70,z],rated*frac*fraction/2))
        for sign in ((0,) if lc=="LC1" else (-1,1)):
            label=lc+({-1:"-",0:"",1:"+"}[sign])
            angle=sign*np.arctan(abs(fields.get("slope_pct",0))/100)
            gravity=np.array([np.sin(angle),-np.cos(angle),0.])
            F=G*(gravity[0]*dead[0]+gravity[1]*dead[1])
            forces=[(cg,gravity*G*g["kg"])]
            for p,w in live:
                F+=point(p,w*gravity)
                forces.append((p,w*gravity))
            hx=sign*1.3*fields["storm_pa" if lc=="LC5" else "wind_pa"]*area
            if sign:
                side=l["sides"]["left" if sign>0 else "right"]
                for z in (-650,650):
                    for height in (side["base_y"]-70,side["platform"]-70):
                        bottom=side["base_y"]-70
                        ratio=(cp-bottom)/side["height"]
                        part=ratio if height>bottom else 1-ratio
                        F+=point([side["base_x"]+side["sign"]*1460,height,z],[hx*part/2,0,0])
            # Transport horizontal guide reaction from header to rail datum.
            F[supports,5]+=F[:,0].sum()*114/len(supports)
            factors=[]
            for r,sense in ((l["rails"][0],1),(l["rails"][-1],-1)):
                moments=np.array([-(p[0]-r)*f[1]+(p[1]+206)*f[0] for p,f in forces]+[(cp+206)*hx])*sense
                factors.append(moments.clip(min=0).sum()/max(1.e-9,-moments.clip(max=0).sum()))
            cases[label]=F
            info[label]=dict(k_ot=min(factors),k_required=1.25 if lc=="LC5" else 1.50,
                live_n=sum(w for p,w in live),wind_n=hx,wind_area_m2=area,wind_cp_y_mm=cp,
                slope_rad=angle,cg_mm=cg)
    require(len(cases)==15,"combination inventory")
    return cases,info
def frame(g,wall=0.,depth=0.):
    """Fixed-connectivity design tangent. Carry the bottom joints down with depth.
    Re-evaluate beam weight at the element ends, maintaining nominal fabrication
    forces and the fixed equipment ledger at the expansion point."""
    dtype=np.result_type(float,wall,depth)
    xyz=np.array(g["nodes"],dtype=dtype)
    bottom={b[k]-1 for b in g["beams"] if b["kind"] in
            ("lower tie","bottom X","base sill","base tie","tray joist","tray stringer") for k in ("i","j")}
    # The lower runs can climb above the soffit on the ramp. Identify
    # each lower run by its matching upper chord at the same cut plane.
    runs={}
    for beam in g["beams"]:
        if beam["kind"].endswith(" chord"):
            runs.setdefault(beam["part"],[]).extend([beam["i"]-1,beam["j"]-1])
    lower_parts=set()
    faces={}
    for part,ends in runs.items():
        left=xyz[ends[0]].real
        faces.setdefault((left[0],left[2]),[]).append((left[1],part))
    for pair in faces.values():
        require(len(pair)==2,"unpaired chord run")
        lower_parts.add(min(pair)[1])
    for b in g["beams"]:
        if b["part"] in lower_parts:
            bottom.update([b["i"]-1,b["j"]-1])
    rigid=dict(g["rigid"])
    moving={rigid.get(i+1,i+1) for i in bottom}
    xyz[[i-1 for i in range(1,len(xyz)+1) if rigid.get(i,i) in moving],1]-=depth
    masters=sorted(set(range(1,len(xyz)+1))-set(rigid))
    idx={i:j for j,i in enumerate(masters)}
    n=len(masters)*6
    rows=np.array([rigid.get(i,i) for i in range(1,len(xyz)+1)])
    dofs=6*np.array([idx[i] for i in rows])[:,None]+np.arange(6)
    if g.get("splices"):
        from ..m1_physics.splices import shared_dofs
        dofs=shared_dofs(g,dofs)
        n=int(dofs.max())+1
    R=np.tile(np.eye(6,dtype=dtype),(len(xyz),1,1))
    x,y,z=(xyz-xyz[rows-1]).T
    R[:,:3,3:]=np.stack([0*x,z,-y,-z,0*y,x,y,-x,0*z],1).reshape(-1,3,3)
    beams=g["beams"]
    i,j=np.array([(b["i"]-1,b["j"]-1) for b in beams]).T
    delta=xyz[j]-xyz[i]
    norm=lambda x:np.sqrt((x*x).sum(1))
    L=norm(delta)
    X=delta/L[:,None]
    Z=np.array([b["z"] for b in beams])
    Y=np.cross(Z,X)
    Y/=norm(Y)[:,None]
    T=np.stack([X,Y,np.cross(X,Y)],1)
    B=np.zeros((len(L),12,12),dtype=dtype)
    for r,ends in ((0,i),(6,j)):
        for a in (0,3):
            B[:,r+a:r+a+3,r:r+6]=T@R[ends,a:a+3]
    properties=[]
    base=[]
    for b in beams:
        s=b["section"]
        base.append(section(s)[0])
        if b["kind"]=="root chord" and s[0]=="HREC":
            s=[*s[:3],*([s[3]+wall]*4)]
        elif b["kind"]=="root chord" and s[0]=="CTUBE":
            s=[s[0],s[1]-wall,*s[2:]]
        w,h=s[1:3]
        if s[0]=="I":
            h=s[3]
        if s[0]=="CTUBE":
            w=h=2*h
        properties.append((*section(s),w,h))
    A,Iy,Iz,Jt,w,h=np.array(properties).T
    mats=[REG[b["grade"]] for b in beams]
    E=np.array([m.E_mpa for m in mats])
    G=E/np.array([2*(1+m.nu) for m in mats])
    rho=np.array([m.rho_t_mm3*1000 for m in mats])
    mass=np.array(g["masses"],dtype=dtype)
    inertia_factor=np.array([b.get("mass_scale",1.) for b in beams])
    kg=L*A*rho*inertia_factor
    basekg=norm(g["nodes"][j]-g["nodes"][i])*base*rho*inertia_factor
    loads=np.stack(list(g["cases"].values()),axis=2).astype(dtype)
    slope=np.array([v["slope_rad"] for v in g["info"].values()])
    impact=np.array([v.get("impact",1.) for v in g["info"].values()])
    for ends in (i,j):
        np.add.at(mass,ends,kg/2)
        np.add.at(loads[:,0],ends,(kg-basekg)[:,None]*4.903325*impact*np.sin(slope))
        np.add.at(loads[:,1],ends,-(kg-basekg)[:,None]*4.903325*impact*np.cos(slope))
    k=np.zeros_like(B)
    for a,c in ((0,E*A),(3,G*Jt)):
        k[:,a,a]=k[:,a+6,a+6]=c/L
        k[:,a+6,a]=k[:,a,a+6]=-c/L
    # Open H sections carry transverse shear mainly in the web (local z)
    # or paired flanges (local y). Keep half-area approximation for tubes.
    shear=np.full((2,len(beams)),.5)
    for e,beam in enumerate(beams):
        if beam["section"][0]=="I":
            _,width,_,height,t,*_=beam["section"]
            shear[:,e]=np.array([2*width,height-2*t])/(2*width+height-2*t)
    for a,b,length,I in ((1,5,L,Iz),(2,4,-L,Iy)):
        phi=12*E*I/(shear[a-1]*G*A*L**2)
        r,s,t,p=(E*I/(1+phi)/L**3*v for v in (12,6*length,(4+phi)*L**2,(2-phi)*L**2))
        ix=np.array([a,b,a+6,b+6])
        k[:,ix[:,None],ix]=np.array([[r,s,-r,s],[s,t,-s,p],[-r,-s,r,-s],[s,p,-s,t]]).transpose(2,0,1)
    ix=np.c_[dofs[i],dofs[j]]
    def sparse(t,q):
        return coo_matrix((t.ravel(),(np.repeat(q,q.shape[1],axis=1).ravel(),
               np.tile(q,(1,q.shape[1])).ravel())),shape=(n,n)).tocsc()
    end=k@B
    K=sparse(B.transpose(0,2,1)@end,ix)
    M=sparse((R[:,:3].transpose(0,2,1)@R[:,:3])*mass[:,None,None]/1000,dofs)
    if g.get("splices"):
        from ..l4_physics.dfm_logistics import apply_splice_effects
        K=apply_splice_effects(g,dict(unspliced_K=K,M=M,dofs=dofs),None,None)["K"]
    supp=dofs[np.array(g["supports"])-1]
    free=np.setdiff1d(np.arange(n),np.r_[supp[:,:2].ravel(),supp[0,2]])
    F=np.zeros((n,loads.shape[2]),dtype=dtype)
    np.add.at(F,dofs,R.transpose(0,2,1)@loads)
    stress=end[:,[0,4,5,6,10,11]].reshape(-1,2,3,12)*np.stack([1/A,h/2/Iy,w/2/Iz],1)[:,None,:,None]
    return K,M,F,free,ix,stress,supp[:,1],R,dofs



def graph(c,v,z,cut=None,asymmetric=None,*,spatial=True):
    if cut is None:
        l,m=build_parts(c,v,z,asymmetric,spatial=spatial)
        items=takeoff(m['parts'])
    else:l,m,items=cut
    grades=list(dict.fromkeys([z.portal,z.root_truss,z.mid_truss,z.outer_truss,z.end_tower,z.deck_walkway,z.ballast_cradle]+[p['material'] for p in items]))
    byid={p['id']:dict(p,mat=grades.index(p['material'])+1) for p in items}
    g=mesh(list(byid.values()),l['rails'],False)
    for b in g['beams']:
        p=byid[b['part']]
        b['grade']=p['material']
        b['limit']=REG[b['grade']].limit(p['joint']=='weld')
        require(grades[b['mat']-1]==b['grade'],'MAT')
    x=g['nodes'][:,0]
    rails=l['rails']
    fam=[REG[k].family for k in (z.root_truss,z.mid_truss,z.outer_truss)]
    g.update(rails=rails,arms=[rails[0]-min(x),max(x)-rails[-1]],families=fam,
             grades=grades,design=v.record(),zones=asdict(z),thickness=m['thickness'],span=c.fields['span_mm'])
    cases,info=load_book(g,v,l,items,False)
    # Pure payload at both ends, no wind, crossfall or self weight.
    F=np.zeros_like(cases['LC1'])
    for side in l['sides'].values():
        for dx in (40,side['width']-40):
            for dz in (-650,650):
                p=np.array([side['base_x']+side['sign']*dx,side['platform']-70,dz])
                j=np.linalg.norm(g['nodes']-p,axis=1).argmin()
                f=np.array([0,-v.fields['payload_kn']*125.,0])
                F[j]+=np.r_[f,np.cross(p-g['nodes'][j],f)]
    cases['LC5_live']=F
    info['LC5_live']=dict(slope_rad=0)
    g.update(cases=cases,info=info,cost=cost(items,v.rails))
    return g

def cost(items,n):
    from collections import Counter
    stock=set()
    base=Counter()
    weld=over=flanges=isol=0
    for p in items:
        mat=REG[p['material']]
        kg=p['total_mass_kg']
        base[p['zone']]+=kg*mat.price_rmb_per_kg
        stock.add(p['section'] if p['section'].startswith('RHS') else p['kind'])
        difficulty=1.85 if mat.family=='aluminum' else 1.45 if mat.fy_mpa>=460 else 1
        seam=2*min(p['length_mm'],300) if p['joint']=='weld' else 0
        weld+=seam*.042*difficulty
        over+=kg*(difficulty-1)*5
        flanges+=310*(p['kind']=='matched flange')
        isol+=110*(p['kind'] in ('tower isolation','isolation'))
    costs=dict(material=sum(base.values()),labor=weld,setup=450*len(stock),flange=flanges,
               isolation=isol,overhead=over,bogies=n*12500)
    return dict(zones=dict(base),components=costs,rmb=sum(costs.values()))

def solve(g,k=None,offsets=None):
    K,M,F,free,ix,S,supp,R,dofs=frame(g)
    nrail=len(supp)//2
    if k is None:k=40 if nrail>2 else np.inf
    if offsets is None:offsets=[0,.4,-.4] if nrail>2 else [0]
    labels=[f'{d}/{lc}' for d in offsets for lc in g['cases'] if not d or lc!='LC5_live']
    loads=np.column_stack([F[:,list(g['cases']).index(label.split('/')[1])] for label in labels])
    height=np.array([float(s.split('/')[0]) for s in labels])[None,:]*np.repeat((-1.)**np.arange(nrail),2)[:,None]
    A=K
    rhs=loads.copy()
    U=np.zeros_like(rhs)
    if np.isfinite(k):
        springs=np.zeros(len(U))
        springs[supp]=k*500
        A=K+diags(springs)
        free=np.union1d(free,supp)
        rhs[supp]+=k*500*height
    else:
        U[supp]=height
        rhs-=K@U
    Af=A[free][:,free].tocsc()
    lu=splu(Af)
    U[free]=lu.solve(rhs[free])
    y=(R@U[dofs])[:,1]
    reaction=(K@U-loads)[supp]
    parts=np.einsum('easj,ejc->easc',S,U[ix])
    nominal=abs(parts).sum(2)
    lam,V=eigsh(Af,M=M[free][:,free],sigma=0,k=12,v0=np.ones(len(free)),OPinv=
        LinearOperator(Af.shape,matvec=lu.solve))
    require(min(lam)>0,'mechanism')
    freq=np.sqrt(lam)/(2*np.pi)
    full=np.zeros((len(U),12))
    full[free]=V
    modes=R@full[dofs]
    return locals()

def platform(g):
    ids=sorted({b[e]-1 for b in g['beams'] if b['kind']=='landing bearer' for e in ('i','j')})
    xyz=g['nodes']
    return [np.array([i for i in ids if sign*xyz[i,0]>0]) for sign in (-1,1)]

def frf(g,modes,freq,damp=.02):
    # Unit resultant over landing bearers. Collocated average acceleration, mm/s^2/N.
    grid=np.unique(np.r_[np.linspace(1.5,3,601),np.clip(freq,1.5,3)])
    w=grid[:,None]
    H=-w*w/(freq**2-w*w+2j*damp*w*freq)
    hits=[]
    for side,ids in enumerate(platform(g)):
        for axis in (2,1):
            p=modes[ids,axis].mean(0)
            r=abs(H@(p*p))
            hits.append((r.max(),grid[r.argmax()],axis,side))
    return max(hits),max(x for x in hits if x[2]==2),max(x for x in hits if x[2]==1)

def fast_solver(g,Y):
    return NORM.measure(g,Y)

def summary(g,a,measure=fast_solver):
    z=a['nominal']
    ratio=z/np.array([b['limit'] for b in g['beams']])[:,None,None]
    b,t,l=np.unravel_index(ratio.argmax(),ratio.shape)
    labels=a['labels']
    y=measure(g,dict(zip(labels,a['y'].T)))
    def extreme(k,key):
        return max((r[k][key+'_ratio'],r[k][key+'_mm'],lc) for lc,r in y.items() if k in r)
    real=[i for i,s in enumerate(labels) if 'live' not in s]
    rail=a['reaction'][:,real].reshape(-1,2,len(real)).sum(1)/1000
    return dict(kg=g['kg'],rmb=g['cost']['rmb'],stress=z.max(),util=ratio.max(),part=g['beams'][b]['kind'],
        arm=extreme('live','arm'),bay=extreme('live','bay'),total=extreme('total','arm'),totalbay=extreme('total','bay'),
        frf=frf(g,a['modes'],a['freq']),hz=a['freq'].tolist(),rail=rail.min(),wheel=a['reaction'].max()*.0002875,
        ot=max(v['k_required']/v['k_ot'] for v in g['info'].values() if 'k_ot' in v))

def adjoint(g,a,trial):
    """Tangent along a secant in assembled operators, for matching topology.

    For a topology change use full reanalysis instead. Each modal bordered
    solve includes the normalization derivative and out-of-band shape change.
    """
    from scipy.sparse import bmat,csc_matrix
    K,M,F,_,ix,S,supp,R,dofs=frame(trial)
    require(np.array_equal(ix,a['ix']) and np.array_equal(dofs,a['dofs']) and
            np.array_equal(supp,a['supp']),'topology change: re-solve')
    free,U,V,lam=[a[k] for k in ('free','U','V','lam')]
    dK=K-a['K']
    dM=M-a['M']
    labels=a['labels']
    loads=np.column_stack([F[:,list(g['cases']).index(s.split('/')[1])] for s in labels])
    residual=loads-a['loads']-dK@U
    def gradient(w,r):
        return a['lu'].solve(w[free],trans='T')@r[free]
    def node(i):
        w=np.zeros(len(U))
        w[dofs[i]]=a['R'][i,1]
        return w
    limit=np.array([b['limit'] for b in g['beams']])
    util=a['nominal']/limit[:,None,None]
    b,t,j=np.unravel_index(util.argmax(),util.shape)
    signs=np.sign(a['parts'][b,t,:,j])
    w=np.zeros(len(U))
    np.add.at(w,ix[b],signs@a['S'][b,t])
    ds=gradient(w,residual[:,j])+signs@(S[b,t]-a['S'][b,t])@U[ix[b],j]
    result=dict(stress_mpa=ds,stress_ratio=(ds-util[b,t,j]*(trial['beams'][b]['limit']-limit[b]))/limit[b])
    x=g['nodes'][:,0]
    rails=g['rails']
    measure=NORM.measure(g,dict(zip(labels,a['y'].T)))
    for kind in ('live','total'):
        for key in ('arm','bay'):
            ratio,label=max((r[kind][key+'_ratio'],s) for s,r in measure.items() if kind in r)
            j=labels.index(label)
            vec=np.eye(len(labels))[j]
            if kind=='live' and 'LC5_live' not in label:vec[labels.index(label.split('/')[0]+'/LC1')]-=1
            y=a['y']@vec
            if key=='arm':
                weight=np.where(x<rails[0],1/g['arms'][0],np.where(x>rails[-1],1/g['arms'][1],0))
            else:
                weight=np.maximum.reduce([((x>=l)&(x<=r))/(r-l) for l,r in zip(rails,rails[1:])])
            i=(abs(y)*weight).argmax()
            dy=gradient(node(i),residual@vec)+(R[i,1]-a['R'][i,1])@(U[dofs[i]]@vec)
            result[kind+'_'+key]=ratio*dy/y[i]
    re=a['reaction'].reshape(-1,2,len(labels)).sum(1)
    re[:,labels.index('0/LC5_live')]=np.inf
    i,j=np.unravel_index(re.argmin(),re.shape)
    seats=supp[2*i:2*i+2]
    result['rail_kn']=(gradient(np.asarray(a['K'][seats].sum(0)).ravel(),residual[:,j])
                       -residual[seats,j].sum())/1000
    # Derivative of |sum_i -omega^2 p_i^2 / D_i| at the active frequency.
    peaks=frf(g,a['modes'],a['freq'])[1:]
    M0=a['M'][free][:,free]
    dm=dM[free][:,free]
    dk=dK[free][:,free]
    vectors=[]
    direct=[]
    for _,f,axis,side in peaks:
        ids=platform(g)[side]
        q=np.zeros(len(U))
        dq=q.copy()
        np.add.at(q,dofs[ids],a['R'][ids,axis]/len(ids))
        np.add.at(dq,dofs[ids],(R[ids,axis]-a['R'][ids,axis])/len(ids))
        vectors.append(q[free])
        direct.append(dq[free])
    P=np.array(vectors)@V
    dp=np.array(direct)@V
    dl=[]
    for i,v in enumerate(V.T):
        mv=M0@v
        rhs=(dk-lam[i]*dm)@v
        dl.append(v@rhs)
        col=csc_matrix(mv[:,None])
        bordered=bmat([[a['Af']-lam[i]*M0,col],[col.T,None]],format='csc')
        adj=splu(bordered).solve(np.vstack([np.array(vectors).T,np.zeros(2)]),trans='T')
        dp[:,i]-=adj.T@np.r_[rhs,.5*v@(dm@v)]
    result['modes_hz']=np.array(dl)/(4*np.pi*np.sqrt(lam))
    for i,(value,f,axis,side) in enumerate(peaks):
        w=2*np.pi*f
        D=lam-w*w+.04j*w*np.sqrt(lam)
        dD=np.array(dl)*(1+.02j*w/np.sqrt(lam))
        H=-w*w*(P[i]**2/D).sum()
        dH=-w*w*(2*P[i]*dp[i]/D-P[i]**2*dD/D**2).sum()
        result['frf_'+('Z' if axis==2 else 'Y')]=(H.conjugate()*dH).real/abs(H)
    def ot(m):return max(r['k_required']/r['k_ot'] for r in m['info'].values() if 'k_ot' in r)
    result['overturn_direct_delta']=ot(trial)-ot(g)
    def plate(m):return deck_plate_gate(m['zones']['deck_walkway'],m['thickness'])['sag_mm']
    result['plate_sag_direct_delta']=plate(trial)-plate(g)
    result['plate_sag_per_mm']=-3*plate(g)/g['thickness']
    return result
