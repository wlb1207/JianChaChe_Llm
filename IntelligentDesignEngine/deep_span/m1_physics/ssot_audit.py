"""Independent geometry, joint and frame gates for the R1 fabrication rows.

All lengths are mm. Acceptance of a mapping never constitutes design release.
"""
from collections import Counter, defaultdict
import math
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ..ansys_compiler import require
from ..mfg.mfg_assembly import prism_caps
from ..elevation_v1 import mechanistic_diagnosis as md
from . import clash_guard

CHORDS = {"root chord","mid chord","outer chord"}
PRIMARY = CHORDS | {"vertical web","gravity diagonal","lower tie","bottom X","sway X","portal stay"}
OBSOLETE = {"brace anchor","diagonal gusset","portal stay root collar","portal stay header collar",
            "matched flange","waist bracket","landing bracket"}


def validate_rigid_links(g):
    """Fail closed on unproven offsets, including a short artificial gap."""
    nodes = np.asarray(g["nodes"],float)
    at = defaultdict(dict)
    for e in g["beams"]:
        for node in (e["i"],e["j"]):
            at[node][e["part"]] = e
    records = {(e["i"],e["j"]):e for e in g.get("rigid_evidence",())}
    require(len(records)==len(g.get("rigid_evidence",())), "duplicate CERIG evidence")
    maximum = 0.
    links = list(map(tuple,g["rigid"]))
    require(len(dict(links))==len(links) and not set(dict(links)) & {j for _,j in links},
            "duplicate or chained CERIG")
    for i,j in links:
        require(1<=i<=len(nodes) and 1<=j<=len(nodes) and i!=j, "invalid CERIG nodes")
        offset = nodes[i-1]-nodes[j-1]
        length = float(np.linalg.norm(offset))
        require(math.isfinite(length) and length>1e-7,"degenerate CERIG")
        connected = list(at[i].values())+list(at[j].values())
        primary = any(e["kind"] in PRIMARY for e in connected)
        if primary:
            maximum = max(maximum,length)
            require(length<=85., "oversize truss CERIG")
        evidence = records.get((i,j))
        require(evidence and evidence["source"] in at[i] and evidence["receiver"] in at[j],
                "unjustified CERIG")
        source = at[i][evidence["source"]]
        receiver = at[j][evidence["receiver"]]
        pair = (source["kind"],receiver["kind"])
        require(abs(length-evidence["offset_mm"])<1.e-5, "CERIG geometry mismatch")
        if pair==("tier diagonal","tower post") and evidence["reason"]=="paired tower web":
            expected = (receiver["section"][2]-source["section"][2])/2
            require(not primary and abs(length-expected)<1e-5 and
                    np.linalg.norm(offset[:2])<1.e-6, "unseated tower CERIG")
        elif pair in (("portal leg","compact header"),("portal stay","compact header")) and \
                evidence["reason"]=="header offset":
            require(np.linalg.norm(offset[1:])<1.e-6 and
                    length<=min(85.,receiver["section"][1]/2+5.) and
                    abs(offset[0]+g["header_offset_mm"])<1e-6, "unseated portal CERIG")
        else:
            # The R1 ties and both brace sets are co-planar. No brace-to-tie
            # link, of any length, is needed or permitted in this topology.
            raise ValueError("unproven CERIG "+str(pair))
    require(set(records)==set(links),"incomplete CERIG evidence")
    return dict(max_truss_cerig_mm=maximum,illegal_cerig_count=0,rigid_count=len(links),
                max_cerig_mm=max((record["offset_mm"] for record in records.values()),default=0.),
                rigid_reasons=dict(Counter(r["reason"] for r in records.values())),
                engineering_release=False)

# The two cut faces of these members must be covered across the full outer
# AND inner loops. Bounding boxes only reduce the list of possible receivers.
_TUBE_SEATS = {
    **{k:{"bolted splice flange"} for k in CHORDS},
    "vertical web":CHORDS, "gravity diagonal":CHORDS|{"crossing splice plate"},
    "lower tie":CHORDS,
    "bottom X":{"lower tie","crossing splice plate"},
    "sway X":{"lower tie","crossing splice plate"},
    "portal leg":{"portal base plate","compact header"},
    "portal stay":{"portal leg","compact header","root chord"},
    "compact header":{"header end cap"},
    "tower post":{"base sill","sill end cap","P16 cap"},
    "base sill":{"sill end cap"}, "sill end shoe":{"base sill","shoe end cap"},
    "ring tie":{"tower post"}, "tier diagonal":{"tower post"},
    "ring rail":{"tower post"}, "base tie":{"base sill","sill end cap"},
    "landing bearer":{"base sill"}, "landing return":{"tower post"},
    "landing rail":{"waist rail","landing return","landing rail seat"},
    "waist rail":{"waist rail","landing rail"},
    "ramp handrail":{"ramp handrail cap"},
    "floor joist":{"vertical web","alloy adapter"},
    "deck stringer":{"deck stringer","P17 stringer"},
    "P17 stringer":{"deck stringer","base tie","P17 stringer"},
    "edge stringer":{"edge stringer","base tie"},
    "grating bearer":{"deck stringer"},
    "P16 post":{"P16 post foot","P16 post cap"},
    "P16 rail":{"P16 post"}, "P16 return":{"P16 post"},
    "hatch trim":{"ring rail","ring tie","hatch trim"},
    "ladder stile":{"ladder foot","ladder top tie"},
    "ladder top tie":{"ladder tie cap","hatch rail"},
    "hatch guard":{"hatch foot","hatch cap"},
    "hatch rail":{"hatch guard"}, "hatch safety bar":{"gate hinge stile","gate latch stile"},
}

# Non-prismatic joints have a defined bearing patch, journal or side face
# rather than two annular ends. All required interfaces are measured.
_PATCH_SEATS = {
    "ramp handrail cap":[{"ramp handrail"}],
    "ramp guard support":[{"ramp handrail"},{"outer chord"}],
    "bolted splice flange":[{"bolted splice flange"},CHORDS|{"tower post","sill end shoe","tower isolation"}],
    "tower isolation":[{"bolted splice flange"},{"tower post","sill end shoe"}],
    "flange rib":[{"bolted splice flange"},CHORDS],
    "tower backing diaphragm":[{"tower post","sill end shoe"}],
    "crossing splice plate":[{"gravity diagonal","bottom X","sway X"}],
    "portal base plate":[{"portal leg"},{"root chord","flange doubler"}],
    "knee":[{"portal leg"},{"compact header"}], "header rib":[{"compact header"}],
    "sill knee":[{"base sill"},{"sill end shoe"}],
    "side cheek cross plate":[{"compact header"},{"truck cheek"}],
    "truck cheek":[{"side cheek cross plate"},{"bearing block"}],
    "bearing block":[{"truck cheek"},{"axle"}],
    "axle":[{"bearing block"},{"machined wheel"},{"wheel flange"}],
    "wheel flange":[{"axle"},{"machined wheel"}],
    "machined wheel":[{"axle"},{"wheel flange"}],
    "retaining hook":[{"side cheek cross plate","truck cheek"}],
    "truck node gusset":[{"truck cheek"},{"anti_derail_hook"}],
    "anti_derail_hook":[{"truck node gusset"},{"wind_lock_clamp"}],
    "wind_lock_clamp":[{"anti_derail_hook"},{"lock nut"}],
    "lock bolt shank":[{"lock bolt head"},{"lock nut"}],
    "lock bolt head":[{"lock bolt shank"},{"truck node gusset"}],
    "lock nut":[{"lock bolt shank"},{"wind_lock_clamp"}],
    "drive_motor_seat":[{"truck cheek"},{"drive_motor_mount"}],
    "drive_motor_mount":[{"drive_motor_seat"},{"drive_motor_envelope"}],
    "drive_motor_envelope":[{"drive_motor_mount"}],
    "rail_end_seat":[{"rail_end_buffer_bracket"}],
    "rail_end_buffer_bracket":[{"rail_end_seat"},{"rail_end_rubber_buffer"}],
    "rail_end_rubber_buffer":[{"rail_end_buffer_bracket"}],
    "guide clevis":[{"truck cheek"},{"guide pin"}],
    "guide roller":[{"guide pin"}],"guide pin":[{"guide clevis"},{"guide roller"}],
    "boarding flap":[{"flap hinge knuckle"},{"flap chain lug"}],
    "flap hinge pin":[{"flap hinge knuckle"},{"fixed hinge knuckle"}],
    "fixed hinge knuckle":[{"flap hinge pin"},{"P16 grate end"}],
    "flap hinge knuckle":[{"flap hinge pin"},{"boarding flap"}],
    "flap chain lug":[{"boarding flap"},{"boarding chain"}],
    "post chain lug":[{"P16 post"},{"boarding chain"}],
    "gate pin":[{"spring hinge"},{"gate bearing lug"}],
    "gate bearing lug":[{"gate pin"},{"hatch guard"}],
    "gate latch":[{"hatch guard"}],"hinge leaf":[{"gate hinge stile"},{"spring hinge"}],
    "gate hinge stile":[{"hinge leaf"},{"hatch safety bar"}],
    "gate latch stile":[{"hatch safety bar"}],
    "gate toe":[{"gate hinge stile"},{"gate latch stile"}],
    "hatch toe":[{"hatch guard"}],
    "spring hinge":[{"gate pin"},{"hinge leaf"}],
    "ladder foot":[{"ladder stile"},{"landing grate edge","landing grate cross","landing grate bearing"}],
    "ladder fixing":[{"ladder stile"},{"ring tie"}],
    "hatch foot":[{"hatch guard"},{"P16 grate edge","P16 grate end","P16 grate cross","P16 grate bearing"}],
    "P16 post foot":[{"P16 post"},{"P16 grate edge","P16 grate end","P16 grate cross","P16 grate bearing"}],
    "joist isolation":[{"vertical web","edge stringer","deck stringer","joist saddle"},
                       {"alloy adapter"}],
    "alloy adapter":[{"isolation","joist isolation"},{"floor joist","aluminum checker"}],
    "isolation":[{"steel landing"},{"alloy adapter"}],
    "joist saddle":[{"floor joist","joist isolation"},{"P17 stringer","edge stringer"}],
    "M20 shank":[{"bolt head"},{"hex nut"}],
    "bolt head":[{"M20 shank"},{"bolted splice flange"}],
    "hex nut":[{"M20 shank"},{"bolted splice flange"}],
    "P17 seat":[{"P17 folded tread"},{"P17 stringer"}],
    "P17 folded tread":[{"P17 seat"}],
    "checker rib":[{"checker"},{"grating bearer","deck stringer"}],
    "checker":[{"checker rib"}],"aluminum checker":[{"alloy adapter"}],
    "steel landing":[{"isolation"},{"grating bearer","deck stringer"}],
    "toe cleat":[{"edge stringer"},{"toe board"}],
    "landing toe return":[{"landing toe"},{"toe board"},{"landing grate end"}],
    "landing rail seat":[{"tower post"},{"landing rail"}],
    "landing toe":[{"landing grate edge","landing grate cross","landing grate end"}],
    "P16 toe":[{"P16 grate edge","P16 grate cross","P16 grate end"}],
}


def _unit(v):
    length = np.linalg.norm(v)
    require(np.isfinite(length) and length>1.e-10, "degenerate surface")
    return np.asarray(v)/length


def _normal(loop):
    q = loop-loop[0]
    return _unit(np.cross(q,np.roll(q,-1,axis=0)).sum(0))


def _polygon_region(points,loop,n):
    """Planar winding parity and true distance to a finite polygon boundary."""
    d = np.roll(loop,-1,axis=0)-loop
    v = points[:,None,:]-loop
    t = np.clip(np.einsum("ijk,jk->ij",v,d)/np.sum(d*d,axis=1),0.,1.)
    radius = np.linalg.norm(v-t[:,:,None]*d,axis=2).min(1)
    axes = [i for i in range(3) if i!=np.argmax(abs(n))]
    x,y = axes
    p = points[:,None,y]
    edges = (loop[:,y]>p)!=((loop[:,y]+d[:,y])>p)
    dx = d[:,x]/np.where(abs(d[:,y])<1.e-14,1.,d[:,y])
    right = points[:,None,x] < loop[:,x]+(p-loop[:,y])*dx
    return np.logical_xor.reduce(edges & right,axis=1),radius


def _face_distances(points,face):
    polygon,normal,voids,drills = face
    distance = (points-polygon[0])@normal
    projected = points-distance[:,None]*normal
    inside,edge = _polygon_region(projected,polygon,normal)
    lateral = np.where(inside,0.,edge)
    for loop in voids:
        inside,radius = _polygon_region(projected,loop,normal)
        lateral = np.maximum(lateral,np.where(inside,radius,0.))
    for center,radius in drills:
        lateral = np.maximum(lateral, radius-np.linalg.norm(projected-center,axis=1))
    return np.hypot(distance,lateral)


def _faces(row):
    """World-space outer faces, both ends and each actual inside wall."""
    kind,a,d,*extra = row["shape"]
    if kind=="round":
        return []
    if kind=="block":
        a,d = np.array(a,float),np.array(d,float)
        u,v,w = np.diag(d)
        base = np.array([a,a+u,a+u+v,a+v])
        first,last = base,base+w
        holes = []
    else:
        first,last = prism_caps(row)
        holes = [prism_caps(row,loop) for loop in extra[0]]
    regions = [(first,[v[0] for v in holes]),(last,[v[1] for v in holes])]
    for lo,hi in [(first,last),*holes]:
        for i in range(len(lo)):
            regions.append((np.array([lo[i-1],lo[i],hi[i],hi[i-1]]),[]))
    out = []
    for polygon,voids in regions:
        n = _normal(polygon)
        drills = []
        for axis,key in enumerate(("bores","vertical_bores","longitudinal_bores")):
            if abs(n[axis])<1.-1.e-8:
                continue
            for x,y,z,w,radius in row.get(key,()):
                center = np.array([x,y,z],float)
                if center[axis]-1e-7 <= polygon[0,axis] <= center[axis]+w+1.e-7:
                    center[axis] = polygon[0,axis]
                    drills.append((center,radius))
        out.append((polygon,n,voids,drills))
    return out


def _samples(face):
    return np.vstack([p for loop in [face[0],*face[2]]
                      for p in (loop,(loop+np.roll(loop,1,axis=0))/2)])


def _circle(row):
    _,a,d,r,ri = row["shape"]
    a,d = np.array(a,float),np.array(d,float)
    axis = _unit(d)
    u = _unit(np.cross(axis,np.eye(3)[np.argmin(abs(axis))]))
    v = np.cross(axis,u)
    angles = np.arange(16)*np.pi/8
    ring = np.cos(angles[:,None])*u+np.sin(angles[:,None])*v
    ends = [np.vstack([p+radius*ring for radius in (r,ri) if radius>0]) for p in (a,a+d)]
    return ends


def _journal(points,base,d,r,ri):
    axis = _unit(d)
    rel = points-base
    x = rel@axis
    radius = np.linalg.norm(rel-x[:,None]*axis,axis=1)
    side = np.minimum(abs(radius-r),abs(radius-ri)) if ri else abs(radius-r)
    axial = np.maximum(0.,np.maximum(-x,x-np.linalg.norm(d)))
    end = np.minimum(abs(x),abs(x-np.linalg.norm(d)))
    recess = np.maximum(0.,np.maximum(ri-radius,radius-r))
    return np.minimum(np.hypot(side,axial),np.hypot(end,recess))


def _distance_to_surface(points, row, faces, normal=None):
    if row["shape"][0]=="round":
        return _journal(points,*row["shape"][1:])
    best = np.full(len(points),np.inf)
    for face in faces:
        if normal is not None and abs(normal@face[1])<1-1.e-8:
            continue
        if np.min(abs((points-face[0][0])@face[1]))>0.500001:
            continue
        best = np.minimum(best,_face_distances(points,face))
    if normal is None:
        for axis,key in enumerate(("bores","vertical_bores","longitudinal_bores")):
            for x,y,z,w,r in row.get(key,()):
                start = np.array([x,y,z],float)
                low,high = clash_guard._aabb_bounds(row)
                end = min(start[axis]+w,high[axis])
                start[axis] = max(start[axis],low[axis])
                rel = points-start
                axial = np.maximum(0.,np.maximum(-rel[:,axis],points[:,axis]-end))
                rel[:,axis] = 0.
                best = np.minimum(best,np.hypot(np.linalg.norm(rel,axis=1)-r,axial))
    return best


def _vehicle(parts):
    rows = [dict(p,shape=p.get("shape",p.get("cut_geometry"))) for p in parts
            if not p["group"].startswith(("10","11"))]
    require(rows and len({p["id"] for p in rows})==len(rows), "missing or duplicate shop IDs")
    return rows


def _patch_intersection(left,right):
    """Crossing strips can bear without either corner lying on the other face."""
    best = math.inf
    for a in left:
        u,n = a[:2]
        edges = np.roll(u,-1,axis=0)-u
        for b in right:
            if abs(n@b[1]) < 1.-1.e-9:
                continue
            gap = (u[0]-b[0][0])@n
            if abs(gap)>.500001:
                continue
            v = b[0]+gap*n
            if ((u.max(0)<v.min(0)-1.e-6)|(v.max(0)<u.min(0)-1.e-6)).any():
                continue
            other = np.roll(v,-1,axis=0)-v
            for i,d in enumerate(edges):
                den = np.cross(d,other)@n
                valid = abs(den)>1.e-10
                if not valid.any():
                    continue
                rel = v[valid]-u[i]
                t = (np.cross(rel,other[valid])@n)/den[valid]
                w = (np.cross(rel,d)@n)/den[valid]
                mask = (t>=-1e-8)&(t<=1.+1e-8)&(w>=-1e-8)&(w<=1.+1e-8)
                if mask.any():
                    hits = u[i]+t[mask,None]*d
                    best = min(best,np.max([_face_distances(hits,a),
                                            _face_distances(hits,b)],axis=0).min())
                    if best<1e-8:
                        return best
    return best


# These pairs must be coaxial and seated over the full depth. Touching the
# edge of a bearing, nut or bush does not establish a journal fit.
_FITTED = {"flap hinge knuckle":"flap hinge pin","fixed hinge knuckle":"flap hinge pin",
           "machined wheel":"axle","wheel flange":"axle","bearing block":"axle",
           "guide roller":"guide pin","gate bearing lug":"gate pin","spring hinge":"gate pin",
           "bolt head":"M20 shank","hex nut":"M20 shank",
           "lock bolt head":"lock bolt shank","lock nut":"lock bolt shank"}


def _journal_gap(rod,sleeve):
    if rod["shape"][0]!="round":
        return math.inf
    _,base,d,r,_ = rod["shape"]
    direction = _unit(d)
    def fit(first,last,radius):
        points = np.asarray([first,last])-base
        along = points@direction
        radial = np.linalg.norm(points-along[:,None]*direction,axis=1)+abs(r-radius)
        axial = np.maximum(0.,np.maximum(-along,along-np.linalg.norm(d)))
        return float(np.hypot(radial,axial).max())
    if sleeve["shape"][0]=="round":
        _,p,v,_,inside = sleeve["shape"]
        if inside<=0 or abs(direction@_unit(v))<1-1.e-9:
            return math.inf
        return fit(p,np.add(p,v),inside)
    best = math.inf
    for axis,key in enumerate(("bores","vertical_bores","longitudinal_bores")):
        if abs(direction[axis])<1-1.e-9:
            continue
        for x,y,z,travel,radius in sleeve.get(key,()):
            start = np.array([x,y,z],float)
            lo,hi = clash_guard._aabb_bounds(sleeve)
            if start[axis]>lo[axis]+1e-6 or start[axis]+travel<hi[axis]-1e-6:
                continue
            start[axis] = lo[axis]
            end = start.copy()
            end[axis] = hi[axis]
            best = min(best,fit(start,end,radius))
    return best


class _Contacts:
    def __init__(self,rows):
        self.rows = rows
        self.by_kind = defaultdict(list)
        for i,p in enumerate(rows):
            self.by_kind[p["kind"]].append(i)
        self.lo,self.hi = np.array([clash_guard._aabb_bounds(p) for p in rows]).transpose(1,0,2)
        self.faces = {}
        self.surfaces = {}
        self.checks = []

    def nearby(self,i,points,kinds):
        candidates = [j for k in sorted(kinds) for j in self.by_kind[k] if i!=j]
        if not candidates:
            return []
        gap = np.maximum(points.min(0)-self.hi[candidates],self.lo[candidates]-points.max(0))
        return [candidates[k] for k in np.flatnonzero(gap.max(1)<=.500001)]

    def geometry(self,i):
        if i not in self.faces:
            self.faces[i] = _faces(self.rows[i])
        return self.faces[i]

    def samples(self,i):
        if i not in self.surfaces:
            faces = self.geometry(i)
            if faces:
                self.surfaces[i] = np.vstack([_samples(f) for f in faces])
            else:
                ends = _circle(self.rows[i])
                self.surfaces[i] = np.vstack([*ends,(ends[0]+ends[1])/2])
        return self.surfaces[i]

    def measure(self,i,label,gap):
        p = self.rows[i]
        self.checks.append((p["id"],p["kind"],label,float(gap)))

    def cap(self,i,end,points,n,kinds):
        best = np.full(len(points),np.inf)
        for j in self.nearby(i,points,kinds):
            best = np.minimum(best,_distance_to_surface(points,self.rows[j],self.geometry(j),n))
        self.measure(i,"end "+str(end),best.max())

    def patch(self,i,kinds,link_index=None):
        points = self.samples(i)
        gap = math.inf
        sleeve = self.rows[i]
        for j in self.nearby(i,points,kinds):
            other = self.rows[j]
            if link_index is not None and other.get("link_index")!=link_index:
                continue
            if _FITTED.get(sleeve["kind"])==other["kind"]:
                gap = min(gap,_journal_gap(other,sleeve))
                continue
            if _FITTED.get(other["kind"])==sleeve["kind"]:
                gap = min(gap,_journal_gap(sleeve,other))
                continue
            if sleeve["kind"]=="crossing splice plate" and other["id"]!=sleeve["through_id"]:
                continue
            if sleeve["kind"]=="flange rib" and other["kind"]=="bolted splice flange" and \
                    other["id"]!=sleeve["flange_id"]:
                continue
            for u,v in ((i,j),(j,i)):
                gap = min(gap,_distance_to_surface(self.samples(u),self.rows[v],self.geometry(v)).min())
                if gap<1.e-8:
                    break
            if gap>.5:
                gap = min(gap,_patch_intersection(self.geometry(i),self.geometry(j)))
            if gap<1.e-8:
                break
        self.measure(i,"/".join(sorted(kinds)),gap)

    def skirt(self,i):
        # Treads step up while the lower edge follows the inclined stringer.
        # At each joint both boards must cover the same 150 mm guard height
        # above the local walking datum, across the entire plate thickness.
        ends = [f for f in self.geometry(i) if abs(f[1][0])>1.-1.e-9]
        require(len(ends)==2,"invalid kick plate ends")
        for end,(polygon,n,_,_) in enumerate(ends):
            x,y,z = polygon.min(0)
            _,top,Z = polygon.max(0)
            require(top-y>=190.-1e-6 and Z-z>=4.-1e-6, "insufficient kick plate")
            corners = np.array([[x,h,u] for u in (z,Z) for h in (y+40.,y+190.)])
            self.cap(i,end,corners,n,{"toe board","landing toe return"})

    def gate(self,i):
        # Swing the open stile back onto the seat about the actual pin.
        corners = np.array([self.lo[i],self.hi[i]])
        if self.hi[i,0]-self.lo[i,0]<self.hi[i,2]-self.lo[i,2]:
            centers = [np.array(self.rows[j]["shape"][1]) for j in self.by_kind["gate pin"]]
            pivot = min(centers,key=lambda c:np.linalg.norm(c-self.lo[i]))
            rotation = np.array([[0.,0.,1.],[0.,1.,0.],[-1.,0.,0.]])
            corners = (corners-pivot)@rotation.T+pivot
        lo,hi = corners.min(0),corners.max(0)
        gap = min(max(abs(hi[2]-self.lo[j,2]), abs(lo[0]-self.lo[j,0]),
                      abs(hi[0]-self.hi[j,0]), lo[1]-self.lo[j,1], self.hi[j,1]-hi[1])
                  for j in self.by_kind["gate latch"])
        self.measure(i,"gate closure",gap)

    def check(self):
        for i,p in enumerate(self.rows):
            kind = p["kind"]
            if kind in _TUBE_SEATS:
                for end,face in enumerate(self.geometry(i)[:2]):
                    points = _samples(face)
                    self.cap(i,end,points,face[1],_TUBE_SEATS[kind])
                if kind=="vertical web":
                    # The two continuous waist rails must BOTH bear against
                    # this post. A single contact anywhere on each rail is
                    # insufficient after removing the stand-offs.
                    near = self.nearby(i,self.samples(i),{"waist rail"})
                    require(len(near)==2,"missing waist rail at post "+p["id"])
                    for j in near:
                        gap = _patch_intersection(self.geometry(i),self.geometry(j))
                        self.measure(i,"waist bearing "+self.rows[j]["id"],gap)
                if kind=="waist rail":
                    self.patch(i,{"vertical web"})
                if kind=="landing rail" and p["section"]=="RHS 30x30x3":
                    self.patch(i,{"tower post"})
            elif kind=="flange rib":
                # A point touch will pass a patch test even with an incorrect
                # slope. Check both PL10 seats over their full lengths.
                for index,targets in ((2,{"bolted splice flange"}),(3,CHORDS)):
                    face = self.geometry(i)[index]
                    self.cap(i,index,_samples(face),face[1],targets)
            elif kind=="tower backing diaphragm":
                for index,face in enumerate(self.geometry(i)):
                    if abs(face[1][1])<1.e-8:
                        self.cap(i,index,_samples(face),face[1],{"tower post","sill end shoe"})
            elif kind=="boarding chain":
                for direction in (-1,1):
                    index = p["link_index"]+direction
                    if index<0 or index>=p["link_count"]:
                        self.patch(i,{"flap chain lug" if index<0 else "post chain lug"})
                    else:
                        self.patch(i,{"boarding chain"},link_index=index)
            elif kind=="toe board":
                self.skirt(i)
            elif kind=="ladder rung":
                for end,pts in enumerate(_circle(p)):
                    self.cap(i,end,pts,_unit(p["shape"][2]),{"ladder stile"})
            elif kind in _PATCH_SEATS:
                if kind=="gate latch stile":
                    self.gate(i)
                for targets in _PATCH_SEATS[kind]:
                    self.patch(i,targets)
            elif "grate" in kind:
                family,role = kind.rsplit(" ",1)
                mates = {"bearing":["end"],"cross":["edge"],
                         "edge":["end","cross"],"end":["edge","bearing"]}[role]
                if role in ("bearing","cross"):
                    axis = 0 if role=="bearing" else 2
                    ends = [f for f in self.geometry(i) if abs(f[1][axis])>.99999]
                    for end,face in enumerate(ends):
                        self.cap(i,end,_samples(face),face[1],{family+" "+mates[0]})
                else:
                    self.patch(i,{family+" "+r for r in mates})
            else:
                mates = {
                    "header end cap":{"compact header"},"P16 cap":{"tower post"},
                    "sill end cap":{"base sill"},"shoe end cap":{"sill end shoe"},
                    "ladder tie cap":{"ladder top tie"},"hatch cap":{"hatch guard"},
                    "P16 post cap":{"P16 post"},"transition isolation":{"aluminum checker"},
                    "traction bead":{"P17 folded tread"},"cage hoop":{"cage return"},
                    "cage strap":{"cage hoop"},"cage return":{"cage hoop"},
                    "cage clip":{"ladder stile"},
                }
                require(kind in mates,"unclassified contact "+kind)
                self.patch(i,mates[kind])
        return self.checks


def audit_end_contacts(parts):
    """Verify full cut rings, all end fittings and the closed gate position."""
    rows = _vehicle(parts)
    measured = _Contacts(rows).check()
    failed = [entry for entry in measured if not 0<=entry[-1]<=.5]
    require(not failed,"end gap exceeds 0.5 mm "+str(failed[:10]))
    covered = {entry[0] for entry in measured}
    require(len(covered)==len(rows),"incomplete physical joint inventory")
    return dict(max_end_gap_mm=max(r[-1] for r in measured),end_checks=len(measured),
                waist_post_seats=sum(r[2].startswith("waist bearing ") for r in measured),
                rib_seats=sum(r[1]=="flange rib" for r in measured),
                diaphragm_seats=sum(r[1]=="tower backing diaphragm" for r in measured),
                checked_parts=len(covered),contact_coverage_pct=100.,engineering_release=False)

def _center(p):
    _,a,d,*_ = p["shape"]
    if p["shape"][0]=="prism":
        a = np.mean(a,axis=0)
    return np.array(a)+np.asarray(d)/2


def audit_crowding_and_artifacts(parts):
    rows = _vehicle(parts)
    counts = Counter(p["kind"] for p in rows)
    for k in ("vertical web","tower post","base sill","base tie","landing grate edge","outer chord"):
        require(counts[k], "missing frame member "+k)
    webs,posts = [],[]
    for sign in (-1,1):
        stations = [(float(_center(p)[0]),p["kind"]) for p in rows if
                    p["kind"] in ("vertical web","portal leg","tower post","landing post")
                    and sign*_center(p)[2]>0]
        xs = [x for x,k in stations if k=="vertical web"]
        require(len(xs)>1, "insufficient web stations")
        webs.extend(np.diff(sorted(xs)))
        shared = []
        for x,kind in sorted(stations):
            if (shared and abs(x-shared[-1][0])<1e-6 and
                {kind,shared[-1][1]}=={"vertical web","portal leg"}):
                continue
            shared.append((x,kind))
        posts.extend(np.diff([x for x,k in shared]))
    require(min(posts)>=350.-1.e-6 and min(webs)>=350.-1.e-6, "crowded post spacing")
    junk = [p for p in rows if p["kind"] in OBSOLETE or "stay collar" in p["kind"]]
    micro = [p for p in rows if p["kind"]=="outer chord" and abs(p["shape"][2][1])<1e-6]
    require(not micro, "horizontal landing micro-box")
    require(not junk, "obsolete connection "+junk[0]["kind"] if junk else "")
    waist = [p for p in rows if p["kind"]=="waist rail" or
             (p["kind"]=="landing rail" and p["section"]=="RHS 30x30x3")]
    require(waist and all(np.allclose(np.sort(abs(np.asarray(clash_guard._aabb_bounds(p))[:,2])),
                                    [580.,610.],rtol=0,atol=1.e-6) for p in waist),
            "waist rail outside post bearing")
    sides = [p for p in rows if p["kind"]=="landing toe" and p["shape"][2][2]==4.]
    require(len(sides)==4 and counts["landing toe return"]==4 and all(np.allclose(
            np.sort(abs(np.asarray(clash_guard._aabb_bounds(p))[:,2])),[606.,610.],rtol=0,atol=1.e-6)
            for p in sides), "unprotected landing perimeter")
    min_brace = min((np.linalg.norm(p["shape"][2]) for p in rows
                     if p["kind"] in ("bottom X","sway X","gravity diagonal")),default=math.inf)
    require(min_brace>=350., "scrap brace")
    cage,protrusion = 0.,0.
    for side in (-1,1):
        def on_side(kinds):
            return [p for p in rows if p["kind"] in kinds and side*_center(p)[0]>0]
        underside = min(clash_guard._aabb_bounds(p)[0][1] for p in on_side({"landing grate edge"}))
        for p in on_side({"base sill","base tie","landing bearer"}):
            cage = max(cage,abs(underside-clash_guard._aabb_bounds(p)[1][1]))
    require(cage<=1e-6, "empty subfloor tower cage")
    chords = [p for p in rows if p["kind"] in CHORDS]
    for p in rows:
        if p["kind"] not in ("gravity diagonal","vertical web","crossing splice plate"):
            continue
        through = p.get("through_id")
        if through and any(q["id"]==through and q["kind"] in ("sway X","bottom X") for q in rows):
            continue
        mid = _center(p)
        ref = min(chords,key=lambda q:np.linalg.norm((_center(q)-mid)[[0,2]]))
        half = float(ref["section"].split()[1].split("x")[1])/2
        z = np.vstack(prism_caps(p))[:,2]
        protrusion = max(protrusion,float(np.max(abs(z-_center(ref)[2]))-half))
    require(protrusion<1e-6, "out-of-plane X bracing")
    return dict(waist_brackets=counts["waist bracket"],landing_brackets=counts["landing bracket"],
                waist_clear_width_mm=2*min(abs(_center(p)[2])-15. for p in waist),
                landing_toe_returns=counts["landing toe return"],
                min_vertical_web_spacing_mm=float(min(webs)),min_post_spacing_mm=float(min(posts)),
                min_brace_mm=float(min_brace),floating_gusset_count=counts["diagonal gusset"],
                brace_anchor_count=counts["brace anchor"],extra_landing_microbox_count=len(micro),
                empty_subfloor_tower_cage_mm=round(cage,7),x_brace_z_protrusion_mm=round(protrusion,7),
                junk_mass_kg=sum(md.solid_properties(p)[0]*p["rho_t_mm3"]*1000 for p in junk),
                engineering_release=False)


def audit_fea_mapping(spec,g,parts):
    from .dual_boundary import modes
    rows = _vehicle(parts)
    source = {p["id"]:p for p in rows}
    proof = validate_rigid_links(g)
    xyz = np.asarray(g["nodes"])
    from .splices import connections
    pairs=connections(g)
    require(all(np.array_equal(xyz[i-1],xyz[j-1]) for i,j in pairs),
            "separated end plate kinematics")
    links = [(e["i"],e["j"]) for e in g["beams"]]+list(g["rigid"])+pairs
    a,b = np.asarray(links,dtype=int).T-1
    adjacency = coo_matrix((np.ones(len(a)),(a,b)),shape=(len(xyz),)*2)
    components = connected_components(adjacency,directed=False)[0]
    require(components==1,"disconnected frame")
    mass = {p["id"]:p["total_mass_kg"] for p in md.takeoff(rows)}
    supplied = {p["id"]:float(p.get("total_mass_kg",mass[p["id"]])) for p in rows}
    require(math.fsum(abs(mass[i]-supplied[i]) for i in mass)<1.e-3,"cut ledger mass drift")
    ledger = {q["id"]:q for q in g["ledger"]}
    require(len(ledger)==len(g["ledger"]) and ledger.keys()==source.keys(),"mass inventory")
    incident = defaultdict(set)
    by_id = defaultdict(list)
    inertia = Counter()
    lumped = np.zeros(len(xyz))
    bad = 0
    for e in g["beams"]:
        require(e["part"] in source and source[e["part"]]["kind"]==e["kind"],"unmapped member")
        p = source[e["part"]]
        if p["section"].startswith(("BOX","RHS")):
            w,h,t = map(float,p["section"].split()[1].split("x"))
            bad += int(e["section"][0]=="RECT")
            require(e["section"][0] in ("HREC","BOX") and
                    np.allclose(e["section"][1:],[w,h,t,t,t,t]),"hollow section corruption "+p["id"])
        elif e["section"][0]=="RECT":
            require(p["section"].startswith(("flat","FB")),"spurious solid section")
        by_id[p["id"]].append(e)
        for node in (e["i"],e["j"]):
            incident[node].add(p["id"])
        length = np.linalg.norm(xyz[e["j"]-1]-xyz[e["i"]-1])
        inertia[p["id"]] += length*md.section(e["section"])[0]*e["rho_t_mm3"]*1000*e.get("mass_scale",1.)
    for pid,p in source.items():
        entry = ledger[pid]
        require(abs(entry["kg"]-mass[pid])<1.e-5 and entry["beam"]==(pid in by_id),
                "part mass mismatch "+pid)
        weights = entry["distribution"]
        require(all(1<=node<=len(xyz) and w>=0 for node,w in weights)
                and abs(math.fsum(w for _,w in weights)-1.)<1.e-9,"mass allocation")
        if not entry["beam"]:
            for node,w in weights:
                lumped[node-1] += entry["kg"]*w
        if pid in by_id:
            require(abs(inertia[pid]-mass[pid])<1.e-4,"distributed inertia "+pid)
        if p["kind"] in PRIMARY or "fea_axis" in p:
            require(pid in by_id,"missing frame stock "+pid)
            axis = np.asarray(p["fea_axis"])
            nodes = {e[k] for e in by_id[pid] for k in ("i","j")}
            for point in axis:
                node = min(nodes,key=lambda i:np.linalg.norm(xyz[i-1]-point))
                require(np.linalg.norm(xyz[node-1]-point)<1.e-5,"wrong joint "+pid)
                if p["kind"] in PRIMARY:
                    require(len(incident[node])>=2 or any(node in link for link in g["rigid"]+pairs),
                            "unshared primary node "+pid)
    require(np.sum(abs(lumped-g["masses"]))<1.e-3, "nodal mass assignment")
    total = math.fsum(supplied.values())
    residual = abs(total-math.fsum(x["kg"] for x in ledger.values()))
    dynamic_error = abs(total-sum(inertia.values())-sum(g["masses"]))
    require(max(residual,dynamic_error,abs(g["kg"]-total))<1.e-3, "mass conservation")
    modal = modes(g,spec)
    for state in ("walking","braking"):
        hz = modal[state]["hz"]
        require(np.isfinite(hz).all() and np.min(hz)>0, "nonpositive frequency")
    return dict(proof,rhs_to_rect_count=bad,connected_components=int(components),
                mass_error_kg=residual,inertia_error_kg=dynamic_error,mass_kg=total,
                frequencies_hz=modal["walking"]["hz"].tolist(),
                braking_hz=modal["braking"]["hz"].tolist())


def audit_clash_fast(parts):
    result = clash_guard.check(parts)
    require(result["clash_count"]==0,"interference "+str(result["clashes"][:5]))
    return result

def running_gear(parts):
    """Measure the open truck section and running-strip seats at every rail.

    Removing the Z restriction sweeps each hanger along the full travel.
    The running surface and wheel-flange play use the actual stock extents.
    """
    boxes=defaultdict(list)
    for p in parts:
        boxes[p["kind"]].append(np.array(clash_guard._aabb_bounds(p)))
    tracks=boxes["HN200 rail"]
    wheels=boxes["machined wheel"]
    require(tracks and len(wheels)==len(tracks)*8 and
            len(boxes["truck cheek"])==len(tracks)*4 and
            len(boxes["hanger sole"])==len(tracks)*3,"incomplete running gear")
    throat=[]
    for hanger in boxes["hanger sole"]:
        for p in _vehicle(parts):
            low,high=clash_guard._aabb_bounds(p)
            if min(high[0],hanger[1,0])>max(low[0],hanger[0,0]):
                throat.append(hanger[0,1]-high[1])
    require(min(throat)>0.,"truck obstructs a hanger along travel")
    seats,play=[],[]
    for lo,hi in wheels:
        strips=[r for r in boxes["running strip"] if lo[0]<r[0,0]<r[1,0]<hi[0]
                and r[0,2]<lo[2] and hi[2]<r[1,2]]
        flanges=[p for p in boxes["wheel flange"] if
                 abs(p[:,2].mean()-(lo[2]+hi[2])/2)<1.e-6 and
                 (abs(p[1,0]-lo[0])<1.e-6 or abs(p[0,0]-hi[0])<1.e-6)]
        require(len(strips)==1 and len(flanges)==2,"wheel flange or strip seat")
        seats.append(abs(lo[1]-strips[0][1,1]))
        play.extend([strips[0][0,0]-lo[0],hi[0]-strips[0][1,0]])
    require(max(seats)<1.e-6 and min(play)>0 and np.ptp(play)<1.e-6,
            "wheel contact or lateral play")
    return dict(wheels=len(seats),wheel_strip_gap_mm=max(seats),flange_gap_per_side_mm=min(play),
                hanger_swept_clearance_mm=min(throat),open_top=True,engineering_release=False)


def tower_finish(layout,parts):
    rows=_vehicle(parts)
    starts,extensions,flush=[],[],[]
    for side in layout["sides"].values():
        sign=side["sign"]
        origin=side["base_x"]+sign*layout.get("tower_pad_mm",0.)
        def limits(p):
            return np.sort((np.array(clash_guard._aabb_bounds(p))[:,0]-origin)*sign)
        def select(kind):
            return [p for p in rows if p["kind"]==kind and _center(p)[0]*sign>0.]
        top=[p for p in select("landing rail") if p["section"]!="RHS 30x30x3"]
        pads=select("landing rail seat")
        bolts=[p for p in select("M20 shank") if p.get("terminal_flange")]
        require(len(top)==len(pads)==2 and len(bolts)==16,"missing tower hardware")
        starts.extend(limits(p)[0] for p in top)
        extensions.append(min(limits(p)[0] for p in pads)-max(limits(p)[1] for p in bolts))
        for family in ("landing","P16"):
            deck=max(limits(p)[1] for p in select(family+" grate edge"))
            end=max(limits(p)[1] for p in select(family+" toe") if p["shape"][2][2]>1100.)
            flush.append(abs(deck-end))
    require(np.allclose(starts,100.,atol=1.e-6,rtol=0) and min(extensions)>=50.
            and max(flush)<1.e-6,"handrail socket clearance or exposed grating")
    return dict(handrail_starts_mm=starts,shank_tip_to_seat_mm=min(extensions),
                rear_toe_offsets_mm=flush,engineering_release=False)


def audit_access(spec,layout,parts):
    """Check stair dimensions and the swept standing envelope along both turns."""
    from .walkway_swept import path,portal
    from ..mfg.mfg_assembly import Shop
    a = spec.access
    dims = portal(parts)
    require(dims["standing_mm"]>=max(1825.,a.body[1]+a.fabrication_mm) and
            dims["width_mm"]>=max(880.,a.body[2]+2*a.fabrication_mm) and
            min(dims["hook_mm"],dims["guide_mm"])>0,"portal access")
    risers,pitches = [],[]
    for s in layout["sides"].values():
        flights = [st for start,y,end,Y,st in layout["paths"]
                   if st and abs(end-s["base_x"])<1e-6 and abs(Y-s["base_y"])<1e-6]
        require(len(flights)==1,"missing direct stair")
        last_x,last_y = s["toe"],layout.get("floor_mm",md.FLOOR)
        for x,X,top in flights[0]:
            require(abs(x-last_x)<1e-6,"interrupted stair")
            pitches.append(abs(X-x))
            risers.append(top-last_y)
            last_x,last_y = X,top
        require(abs(last_x-s["base_x"])<1e-6 and abs(last_y-s["base_y"])<1e-6,
                "landing plane drift")
    require(min(risers)>=a.rise_min-1e-6 and max(risers)<=a.rise_max+1e-6 and
            min(pitches)>=a.pitch_min-1e-6 and max(pitches)<=a.pitch_max+1e-6, "stair dimensions")
    lo,hi = np.array([clash_guard._aabb_bounds(p) for p in parts]).transpose(1,0,2)
    depth,height,width = a.body
    tol = a.fabrication_mm
    half = np.array([depth/2,0,width/2])
    turn = np.array([1.,0,1.])*math.hypot(depth/2,width/2)
    route = path(layout,spec)
    services={j:[] for j,p in enumerate(parts) if p["kind"]=="suspended duct"}
    for index,segment in enumerate(route):
        p,q = segment["start"],segment["end"]
        radius = turn if segment["turn"] else half
        low = np.minimum(p,q)-radius-[tol,0,tol]
        high = np.maximum(p,q)+radius+[tol,height+tol,tol]
        for j in services:
            if (np.minimum(high,hi[j])-np.maximum(low,lo[j]))[[0,2]].min()>0.:
                services[j].append(lo[j,1]-high[1])
        candidates = np.flatnonzero((np.minimum(high,hi)-np.maximum(low,lo)).min(1)>1.e-6)
        if len(candidates):
            body = Shop().plate(9,"access",*low,*(high-low))
            for j in candidates:
                require(clash_guard._pair_volume(body,parts[j],0.)<=clash_guard.EPS,
                        f"body obstruction {index} "+parts[j]["id"])
    require(all(v and min(v)>0. for v in services.values()),"duct bypasses or blocks the stair")
    return dict(portal=dims,segments=len(route),rise_mm=[min(risers),max(risers)],
                duct_over_body_mm=[min(v) for v in services.values()],
                pitch_mm=[min(pitches),max(pitches)],engineering_release=False)


def _stock_signature(row):
    """Shop pattern in its local stock frame, independent of placement.

    Preserve kind, grade, handedness, cap order, inner loops and drill pattern.
    The signature groups repeated cuts, not components in the assembly tree.
    """
    kind,a,d,*extra = row["shape"]
    a,d = np.array(a,float),np.array(d,float)
    key = (row["kind"],row["material"],kind)
    def mm(values):
        return tuple(np.round(np.asarray(values).ravel(),6))
    if kind=="round":
        return key+mm([np.linalg.norm(d),*extra])
    if kind=="block":
        origin,axes = a,np.eye(3)
        signature = key+mm(d)
    else:
        axis = _unit(d)
        cross = _unit(np.cross(axis,a[1]-a[0]))
        axes = np.stack((np.cross(cross,axis),cross,axis),axis=1)
        origin = a.mean(0)
        signature = key+tuple(mm((np.vstack(prism_caps(row,loop))-origin)@axes)
                              for loop in (a,*extra[0]))
    for direction,tag in enumerate(("bores","vertical_bores","longitudinal_bores")):
        drills = []
        for x,y,z,w,r in row.get(tag,()):
            start = np.array([x,y,z])
            drills.append(mm([*((start-origin)@axes),*(np.eye(3)[direction]@axes),w,r]))
        signature += (tuple(sorted(drills)),)
    return signature


def audit_flanges(parts):
    """Check the removable stacks on every joint, including both tower ends."""
    from ..mfg.norm_gates import flange_gate
    rows = _vehicle(parts)
    groups = defaultdict(list)
    for p in rows:
        if p["kind"]=="bolted splice flange":
            flange_gate(p)
            position = _center(p)
            groups[p["flange_station_mm"],*np.round(position[1:],6)].append(p)
    chords = [p for p in rows if p["kind"] in CHORDS]
    stations = Counter(x for x,y,z in groups)
    require(len(groups)==len(chords)+4 and set(stations.values())=={4}, "incomplete flange set")
    bolts = defaultdict(list)
    for p in rows:
        if p["kind"] in ("M20 shank","bolt head","hex nut"):
            position = _center(p)
            x = min(stations,key=lambda q:abs(q-position[0]))
            bolts[x,*np.round(position[1:],6)].append(p)
    require(len(bolts)==4*len(groups), "bolt pattern count")
    used = set()
    for (x,y,z),pair in groups.items():
        require(len(pair)==2,"unmatched flange")
        pair.sort(key=lambda p:_center(p)[0])
        t = pair[0]["shape"][2][0]
        require(t in (20.,25.) and all(p["shape"][2][0]==t and
                len(p.get("bores",()))==4 for p in pair),"flange thickness or bore count")
        require(abs(pair[0]["shape"][1][0]+t-x)<1e-6 and
                abs(pair[1]["shape"][1][0]-x)<1.e-6, "open flange joint")
        holes = [sorted((round(yy,6),round(zz,6),r) for _,yy,zz,_,r in p["bores"]) for p in pair]
        require(holes[0]==holes[1],"flange drill mismatch")
        for yy,zz,radius in holes[0]:
            axis = x,yy,zz
            require(axis not in used and radius==11., "invalid flange drill")
            used.add(axis)
            stack = bolts.get(axis,())
            pieces = {p["kind"]:p for p in stack}
            require(len(stack)==3 and set(pieces)=={"M20 shank","bolt head","hex nut"} and
                    pieces["M20 shank"]["shape"][3]==10.,
                    "bolt axis mismatch")
            head = clash_guard._aabb_bounds(pieces["bolt head"])
            nut = clash_guard._aabb_bounds(pieces["hex nut"])
            shank = clash_guard._aabb_bounds(pieces["M20 shank"])
            require(abs(head[1][0]-x+t)<1.e-6 and abs(nut[0][0]-x-t)<1.e-6
                    and shank[0][0]<=head[0][0] and shank[1][0]>=nut[1][0],
                    "unseated bolt assembly")
    reinforcement = defaultdict(list)
    for p in rows:
        if p["kind"] in ("flange rib","tower backing diaphragm"):
            reinforcement[p["flange_id"]].append(p)
    clearances = []
    for (x,y,z),pair in groups.items():
        for plate in pair:
            members = reinforcement[plate["id"]]
            require(len(members)==2, "missing PL10 reinforcement")
            sign = plate["flange_side"]
            out = x+sign*plate["thickness_mm"]
            if plate["structural_zone"]=="end_tower":
                out+=sign*plate.get("tower_pad_mm",0.)
                wall = members[0].get("backing_wall_mm",0.)
                require(0.<wall<40., "invalid post wall")
                for p,dy in zip(sorted(members,key=lambda r:_center(r)[1]),(-60.,60.)):
                    require(p["kind"]=="tower backing diaphragm" and
                            np.allclose(_center(p),[out+sign*40.,y+dy,z],rtol=0,atol=1.e-5) and
                            np.allclose(p["shape"][2],[80.-2*wall,10.,80.-2*wall],rtol=0,atol=1.e-6),
                            "tower backing outside column")
            else:
                require({p.get("chord_face") for p in members}=={-1,1},"missing chord skin")
                for p in members:
                    root,tip,heel = np.asarray(p["shape"][1],float)
                    require(p["kind"]=="flange rib" and np.allclose(p["shape"][2],[0,0,10])
                            and max(abs(root[0]-out),abs(heel[0]-out),abs(root[2]+5.-z))<1.e-5
                            and sign*(tip[0]-out)>0 and (heel[1]-root[1])*p["chord_face"]>0,
                            "skewed PL10 rib")
                    # Minimum gap to a 50 mm diameter wrench envelope. The
                    # entire gusset lies in the centre 10 mm strip.
                    for _,_,bz,_,_ in plate["bores"]:
                        clearances.append(abs(bz-z)-5.-25.)
    require(clearances and min(clearances)>=0., "M20 wrench clearance")
    longest = max(p["length_mm"] for p in rows)
    require(longest<=12500.+1.e-6,"oversize transport member")
    return dict(joints=len(groups),flanges=2*len(groups),m20=len(bolts),
                minimum_rib_to_wrench_gap_mm=min(clearances),
                tower_backing_count=sum(p["kind"]=="tower backing diaphragm" for p in rows),
                max_part_length_mm=longest,engineering_release=False)


def audit_transport(parts,layout):
    """Only the removable M20 shanks may cross a transport split."""
    rows = _vehicle(parts)
    cuts = np.asarray(layout["cuts"],float)
    lengths = np.diff(cuts)
    require(len(lengths)>0 and min(lengths)>0 and max(lengths)<=12500.+1e-6,
            "invalid transport segments")
    lo,hi = np.array([clash_guard._aabb_bounds(p) for p in rows]).transpose(1,0,2)
    # A layout can specify detached end towers. In that case the end cuts
    # are at the tower mating flanges, not at the outside vehicle faces.
    split = cuts if layout.get("detach_towers") else cuts[1:-1]
    expected = sorted({p["flange_station_mm"] for p in rows if p["kind"]=="bolted splice flange"})
    segments = []
    for station in split:
        require(min(abs(station-x) for x in expected)<1.e-6,"missing transport flange")
        crossing = np.flatnonzero((lo[:,0]+1e-6<station)&(hi[:,0]-1e-6>station))
        require(len(crossing)==16 and all(rows[i]["kind"]=="M20 shank" for i in crossing),
                "fixed component across transport split or missing shank")
        segments.append(dict(x_mm=float(station),removable_shanks=[rows[i]["id"] for i in crossing]))
    reach = [lo[:,0].min(),*split,hi[:,0].max()]
    spans = np.diff(reach)
    require(max(spans)<=12500.+1e-6 and min(spans)>0.,"assembled transport length")
    if not layout.get("detach_towers"):
        require(np.allclose(spans,lengths,atol=1.e-6,rtol=0.),"transport envelope mismatch")
    return dict(segment_lengths_mm=spans.tolist(),max_segment_mm=float(max(spans)),
                splits=segments,engineering_release=False)


def audit_stays(spec,layout,rows):
    """Check independent legs, paired feet, planar axes and the mirror about Z=0."""
    stays=[p for p in rows if p["kind"]=="portal stay"]
    pairs = 0
    transverse = spec.portal_stays in ("transverse_x","spatial_xz")
    longitudinal = spec.portal_stays in ("longitudinal_z","spatial_xz")
    for rail in layout["rails"]:
        for z in (-650.,650.):
            feet,braces = [],[]
            for part in stays:
                a,b = np.asarray(part["fea_axis"],float)
                if abs(b[0]-rail)>1.e-7 or abs(a[2]-z)>1.e-7:
                    continue
                if part["portal_stay_mode"]=="transverse_x":
                    require(abs(b[2]-z)<1.e-7,"skewed A frame")
                    feet.append((a[0]-rail,a[1],b[1]))
                elif part["portal_stay_mode"]=="longitudinal_z":
                    require(abs(a[0]-rail)<1.e-7 and b[2]==math.copysign(940.,z),"skewed Z stay")
                    braces.append(part)
            require(len(feet)==2*transverse and len(braces)==int(longitudinal),"missing portal stay")
            if feet:
                left,right=sorted(feet)
                require(left[0]<0<right[0] and abs(left[0]+right[0])<1.e-6 and
                        np.allclose(left[1:],right[1:],atol=1.e-6,rtol=0),"unbalanced A frame")
                pairs+=1
    z_count = 2*len(layout["rails"])*int(longitudinal)
    require(len(stays)==pairs*2+z_count,"unmatched stays")
    return dict(a_frames=pairs,transverse_x=2*pairs,longitudinal_z=z_count,engineering_release=False)


def audit_vehicle(spec,data):
    layout,shop,_,g,signature = data
    parts = shop["parts"]
    stock = _vehicle(parts)
    require(g["engineering_release"] is False and shop["engineering_release"] is False,
            "release must remain disabled")
    return dict(vehicle=spec.name,physics_sha256=signature,engineering_release=False,
                total_parts=len(stock),unique_parts=len({_stock_signature(p) for p in stock}),
                ends=audit_end_contacts(parts),artifacts=audit_crowding_and_artifacts(parts),
                stays=audit_stays(spec,layout,stock),
                flanges=audit_flanges(parts),transport=audit_transport(parts,layout),
                access=audit_access(spec,layout,parts),truck=running_gear(parts),
                finish=tower_finish(layout,parts),
                mapping=audit_fea_mapping(spec,g,parts),clash=audit_clash_fast(parts))


def physics_snapshot(spec,data,*,baseline_f1=None):
    """Reproduce the R1 structural screen on a prepared vehicle, serially.

    Mapping validity and structural acceptance are distinct. Preserve failed
    limit states and signed seat reactions in the returned record.
    """
    from ..m2_core import mechanics
    from ..m2_core.objectives_v2 import utilization
    from ..m3_blind import screen
    from ..l4_physics.consistent_buckling import consistent_lambda_cr

    _,shop,_,g,signature = data
    require(g["engineering_release"] is False and shop["engineering_release"] is False,
            "release must remain disabled")
    basis = mechanics.factor(spec,g)
    analysis = mechanics.analyze(spec,g,basis=basis,band_response=screen.widened)
    metrics,field,modal = analysis
    require(np.isfinite(field).all() and modal["freq"][-1]>3.30,"incomplete response")
    capacity,state,proof = consistent_lambda_cr(
        spec,data,modes=1,screen_top=None,basis=basis,analysis=analysis)
    states = mechanics.states(g)
    state_ids = {f"{s}/{k}" for s,k in states}
    require(not proof["screened"] and len(proof["states"])==metrics["states"]==len(states)
            and {record.label for record in proof["states"]}==state_ids,
            "incomplete consistent geometric stiffness sweep")
    gate = screen.strict_broadband_gate(metrics["frf"])
    ratios = utilization(spec,dict(metrics,lambda_cr=capacity))
    span = spec.bridge.span
    floor = .28 if span>=40000 else .38 if span>=30000 else .55
    floor = max(floor,.9*baseline_f1) if baseline_f1 is not None else floor
    ratios.update(stress=metrics["stress_mpa"]/250.,walking_floor=floor/metrics["hz"][0])
    live = []
    index = {key:i for i,key in enumerate(states)}
    for i,(settlement,key) in enumerate(states):
        base = g["info"][key]["baseline"]
        if base:
            tare = index[settlement,base]
            dy = field[i,:,1]-field[tare,:,1]
            live.append((mechanics.NORM.limits(dy,g),float(np.max(abs(dy)))))
    arm = max(live,key=lambda pair:pair[0]["arm_ratio"])[0]
    require(abs(arm["arm_ratio"]-metrics["live_arm"])<1e-7,"deflection mismatch")
    return dict(vehicle=spec.name,physics_sha256=signature,mass_kg=float(metrics["kg"]),
                frequencies_hz=list(map(float,metrics["hz"][:3])),broadband=gate,
                peak=max(gate["Y"],gate["Z"]),stress_mpa=float(metrics["stress_mpa"]),
                live_arm=float(metrics["live_arm"]),arm_mm=float(arm["arm_mm"]),
                live_bay=float(metrics["live_bay"]),max_live_mm=max(mm for _,mm in live),
                rail_kn=float(metrics["rail_kn"]),seat_kn=float(metrics["seat_kn"]),
                wheel_kn=float(metrics["wheel_kn"]),lambda_cr=float(capacity),
                kg_method=proof["method"],kg_state=state.label,signed_states=len(states),
                ratios={k:float(v) for k,v in ratios.items()},
                failures=[k for k,v in ratios.items() if v>1.],engineering_release=False)
