"""P1-A graph. IDs are one based. X across bridge, Y up, Z along bridge.
Arm knots are (fraction from rail, rise above the level floor in mm).
Section and material overrides use 'zone.group', then 'group'. No hidden
selection by span. A splice is an interval centred on x_mm.
"""
from dataclasses import dataclass, field, asdict
import hashlib
import json
import math
import itertools
import numpy as np
from ..section_geometry_parser import BridgeSectionEnvelope, _support, _inside, _intersects, edges
from .profiles import Profile

MATERIALS = ("Q355B","Q460C","6061-T6")


class Canonical:
    engineering_release = False

    def to_dict(self):
        return dict(asdict(self),engineering_release=False)

    def to_json(self):
        return json.dumps(self.to_dict(),ensure_ascii=False,sort_keys=True,
                          separators=(",",":"),allow_nan=False)

    @property
    def sha256(self):
        return hashlib.sha256(self.to_json().encode()).hexdigest()


@dataclass(frozen=True)
class DeepSpanSpec(Canonical):
    rail_positions_mm: tuple = ()
    wheel_count: int = 4
    depth_profile_mm: object = 1600.
    arm_profiles: dict = field(default_factory=dict)
    arm_lengths_mm: dict = field(default_factory=dict)
    arm_panel_fractions: dict = field(default_factory=dict)
    end_towers: dict = field(default_factory=dict)
    segment_topology: dict = field(default_factory=dict)
    portal_style: str = "vertical"
    horizontal_bracing: str = "none"
    car_width_mm: float = 2330.
    stays: tuple = ()
    sections: dict = field(default_factory=dict)
    materials: dict = field(default_factory=dict)
    root_fraction: float = .32
    deck_type: str = "steel_checkered"
    plate_mm: float = 4.
    rib_spacing_mm: float = 600.
    local_reinforcements: tuple = ()
    splice_joints: object = "auto"
    counterweights: tuple = ()
    crossfall_pct: float = 2.
    rated_payload_kn: float = 15.
    point_load_min_kn: float = 3.5
    work_wind_pa: float = 125.
    park_wind_pa: float = 562.5
    settlement_mm: float = 4.
    bridge_length_m: float = 1000.
    wheel_limit_kn: float = 33.
    dual_drive: bool = False

    def __post_init__(self):
        if (self.wheel_count not in (4,6,8,12) or not 1800<=self.car_width_mm<=2800
                or self.portal_style not in ("vertical","a_frame","portal_knees")
                or self.horizontal_bracing not in ("none","bottom_x","top_bottom_x","k_plan")
                or self.deck_type not in ("steel_checkered","steel_grating","aluminum_checkered")
                or not 0<self.root_fraction<1
                or any(v not in MATERIALS for v in self.materials.values())
                or any(k not in ("left","right") or v not in ("standard","tapered","none")
                       for k,v in self.end_towers.items())
                or min(self.plate_mm,self.rib_spacing_mm,self.settlement_mm,self.bridge_length_m,
                       self.wheel_limit_kn,self.rated_payload_kn,self.point_load_min_kn)<=0):
            raise ValueError("invalid product specification")
        for item in self.stays:
            if (item["side"] not in ("left","right") or item["mode"] not in ("tension_only","rigid_strut")
                    or not 0<item["arm_frac"]<=1 or item["material"] not in MATERIALS):
                raise ValueError("invalid stay")
        self.to_json()


@dataclass(frozen=True)
class GraphNode(Canonical):
    id: int
    x_mm: float
    y_mm: float
    z_mm: float
    depth_weights: tuple = ()

    @property
    def xyz(self):
        return self.x_mm,self.y_mm,self.z_mm


@dataclass(frozen=True)
class GraphMember(Canonical):
    id: int
    ni: int
    nj: int
    group: str
    zone: str
    profile: Profile
    material: str
    alpha_j: float = 1.
    mode: str = "frame"
    buckling_length_mm: float = 0.
    design_key: str = ""


@dataclass(frozen=True)
class GraphPlate(Canonical):
    id: int
    corner_node_ids: tuple
    thickness_mm: float
    material: str
    deck_type: str
    zone: str
    spacing_mm: float


@dataclass(frozen=True)
class GraphSupport(Canonical):
    node_id: int
    rail: int
    restraints: tuple
    edge: tuple
    wheel_share: float


@dataclass(frozen=True)
class GraphJoint(Canonical):
    node_id: int
    kind: str
    mass_kg: float
    fee_rmb: float
    capacity_factor: float = 1.


@dataclass(frozen=True)
class DeepSpanLayout(Canonical):
    rail_positions_mm: tuple
    stations: tuple
    floor: tuple
    mid_nodes: tuple
    left_tip: tuple
    right_tip: tuple
    depth_parameters: tuple
    splices: tuple
    # Each panel retains its designed load paths for the topology audit.
    web_paths: tuple


@dataclass(frozen=True)
class StructuralGraph(Canonical):
    spec: DeepSpanSpec
    bridge: BridgeSectionEnvelope
    nodes: tuple[GraphNode,...]
    members: tuple[GraphMember,...]
    plates: tuple[GraphPlate,...]
    supports: tuple[GraphSupport,...]
    joints: tuple[GraphJoint,...]
    layout: DeepSpanLayout

    def node(self,i):
        return self.nodes[i-1]

    def length(self,m):
        return math.dist(self.node(m.ni).xyz,self.node(m.nj).xyz)


def rail_edge(bridge,x):
    label,index,y = _support(bridge.contours,x,None)
    if not any(a<x<b for a,b in bridge.bottom_segments_mm):
        raise ValueError("rail outside soffit")
    return (label,index),y


def interfaces(members,plates):
    mats,box = {},{}
    for m in members:
        for i in (m.ni,m.nj):
            mats.setdefault(i,set()).add(m.material=="6061-T6")
            box.setdefault(i,set()).add(m.profile.family=="BOX")
    for p in plates:
        for i in p.corner_node_ids:
            mats.setdefault(i,set()).add(p.material=="6061-T6")
    for table,kind in ((mats,"bolted_insulated"),(box,"end_diaphragm")):
        for i,v in table.items():
            if len(v)>1:
                yield i,kind


def axes(delta):
    length = np.linalg.norm(delta,axis=1)
    x = delta/length[:,None]
    y = np.cross([0.,0.,1.],x)
    y[np.linalg.norm(y,axis=1)<1.e-12] = [0.,1.,0.]
    y /= np.linalg.norm(y,axis=1)[:,None]
    return length,np.stack((x,y,np.cross(x,y)),axis=1)



def _distance(centre,half,round_bar,other):
    """GJK distance between a swept section and a convex set. In XY,
    z-invariant bridge extrusion makes projection exact. Round bars use
    the support of a flat-ended cylinder, including inclined end faces.
    """
    n = other.shape[1]
    h = half[:,:n]
    points = other-centre[:n]
    simplex = []
    v = -points.mean(axis=0)
    for _ in range(96):
        vv = v@v
        if vv<1.e-14:
            return 0.
        dot = h@v
        scale = -np.sign(dot)
        if round_bar:
            scale[1:] = -dot[1:]/max(math.hypot(*dot[1:]),1.e-30)
        a = scale@h-points[np.argmax(points@v)]
        if vv-a@v <= 1.e-10*max(1.,vv):
            return math.sqrt(vv)
        simplex.append(a)
        # Closest point of convex hull lies on a face with nonnegative
        # barycentrics. Tiny simplexes (<=4 vertices) only after AABB cull.
        best = math.inf
        for k in range(1,min(n+1,len(simplex))+1):
            for face in itertools.combinations(simplex,k):
                q = face[0]
                if k>1:
                    b = np.array(face[1:])-q
                    try:
                        w = np.linalg.solve(b@b.T,-b@q)
                    except np.linalg.LinAlgError:
                        continue
                    if w.min() < -1.e-10 or w.sum()>1+1.e-10:
                        continue
                    q = q+w@b
                if q@q<best:
                    best,v,active = q@q,q,face
        simplex = list(active)
    raise ValueError("clearance distance did not converge")


def _clearance(g,bridge,limit):
    xyz = np.array([n.xyz for n in g.nodes])
    a,b = xyz[np.array([(m.ni-1,m.nj-1) for m in g.members])].transpose(1,0,2)
    length,basis = axes(b-a)
    sizes = np.array([(m.profile.d or m.profile.h,m.profile.d or m.profile.b) for m in g.members])
    centre = (a+b)/2
    half = basis*np.column_stack((length,sizes))[:,:,None]/2
    rounded = [m.profile.family in ("CHS","CSOLID") for m in g.members]
    # Deck bearing nodes lie 100 mm below walking surface. Use actual
    # inclined top and bottom faces for clearance.
    deck = xyz[np.array([p.corner_node_ids for p in g.plates])-1]+[0.,100.,0.]
    u,w = deck[:,3]-deck[:,0],deck[:,1]-deck[:,0]
    normal = np.cross(w,u)
    normal /= np.linalg.norm(normal,axis=1)[:,None]
    t = normal*np.array([p.thickness_mm for p in g.plates])[:,None]
    centre = np.vstack((centre,deck.mean(axis=1)-t/2))
    half = np.concatenate((half,np.stack((u,w,t),axis=1)/2))
    rounded += [False]*len(deck)
    ext = abs(half).sum(axis=1)
    lo,hi = centre-ext,centre+ext
    minimum = math.inf
    for poly in bridge.contours+bridge.obstacles:
        for i in np.flatnonzero((hi[:,1]>=poly.bounds[1]-limit)&(lo[:,1]<=poly.bounds[3]+limit)):
            if _inside(centre[i,:2],poly):
                raise ValueError("bridge interior collision")
        for edge in edges(poly.vertices):
            e = np.array(edge)
            gap = np.maximum(0,np.maximum(e.min(axis=0)-hi[:,:2],lo[:,:2]-e.max(axis=0)))
            normal = (e[1]-e[0])[::-1]*[1.,-1.]
            normal /= np.linalg.norm(normal)
            separation = abs((centre[:,:2]-e[0])@normal)-abs(half[:,:,:2]@normal).sum(axis=1)
            bounds = np.maximum(np.hypot(*gap.T),separation)
            for i in bounds.argsort():
                if bounds[i]>=minimum:
                    break
                minimum = min(minimum,_distance(centre[i],half[i],rounded[i],e))
                if minimum<limit-1.e-7:
                    raise ValueError(f"bridge clearance {minimum:.3f} mm, element {i+1}")
    # Union of inclined swept 800 x 1800 clear prisms. No station sampling.
    n = len(g.members)
    for left,right in zip(deck[:,0],deck[:,3]):
        prism = np.array([(x,y+h,z) for x,y,_ in (left,right) for h in (0.,1800.) for z in (-400.,400.)])
        # The walking prism must also fit below the bridge and any pipes.
        pc = prism.mean(axis=0)
        rect = (left[:2],right[:2],right[:2]+[0.,1800.],left[:2]+[0.,1800.])
        for poly in bridge.contours+bridge.obstacles:
            if (max(left[1],right[1])+1800<=poly.bounds[1] or right[0]<=poly.bounds[0]
                    or left[0]>=poly.bounds[2] or min(left[1],right[1])>=poly.bounds[3]):
                continue
            def in_prism(v):
                floor = left[1]+(right[1]-left[1])*(v[0]-left[0])/(right[0]-left[0])
                return left[0]<=v[0]<=right[0] and floor<=v[1]<=floor+1800
            if (_inside(pc[:2],poly) or any(map(in_prism,poly.vertices))
                    or any(_intersects(a,b) for a in edges(rect) for b in edges(poly.vertices))):
                raise ValueError("pedestrian passage blocked by bridge")
        candidates = ((hi[:n]>prism.min(axis=0)) & (lo[:n]<prism.max(axis=0))).all(axis=1)
        # A single face normal rejects most plan braces on inclined bays.
        slope = (right[1]-left[1])/(right[0]-left[0])
        normal = np.array([-slope,1.,0.])
        height = (centre[:n]-left)@normal
        reach = abs(half[:n]@normal).sum(axis=1)
        candidates &= (height+reach>0)&(height-reach<1800)
        for i in np.flatnonzero(candidates):
            if _distance(centre[i],half[i],rounded[i],prism)<1.e-6:
                raise ValueError(f"pedestrian passage blocked by member {i+1}")
    return minimum


def _check(g,bridge,min_clearance_mm):
    if not bridge.contours or not g.members or not g.plates:
        raise ValueError("empty geometry")
    xyz = {n.xyz for n in g.nodes}
    if (len(xyz)!=len(g.nodes) or not np.isfinite(list(xyz)).all()
            or any(n.id!=i for i,n in enumerate(g.nodes,1))):
        raise ValueError("degenerate nodes")
    if (len({m.id for m in g.members})!=len(g.members)
            or len({s.node_id for s in g.supports})!=len(g.supports)):
        raise ValueError("duplicate element or support")
    for p in g.plates:
        if (len(set(p.corner_node_ids))!=4 or min(p.corner_node_ids)<1
                or max(p.corner_node_ids)>len(g.nodes) or p.thickness_mm<=0):
            raise ValueError("invalid deck")
    adj = {n.id:set() for n in g.nodes}
    links = set()
    for m in g.members:
        i,j = sorted((m.ni,m.nj))
        if (i not in adj or j not in adj or i==j or (i,j) in links or g.length(m)<1.e-5
                or not .35<m.alpha_j<=1 or m.material not in MATERIALS):
            raise ValueError("duplicate, invalid or degenerate member")
        links.add((i,j))
        adj[i].add(j)
        adj[j].add(i)
    seen,stack = set(),[1]
    while stack:
        i = stack.pop()
        if i not in seen:
            seen.add(i)
            stack.extend(adj[i]-seen)
    if len(seen)!=len(adj):
        raise ValueError("disconnected graph")
    if not set(g.layout.web_paths)<=links:
        raise ValueError("missing web load path")
    rails = g.layout.rail_positions_mm
    if (len(rails) not in (2,3,4) or len(g.supports)!=2*len(rails)
            or any(sum(s.rail==k for s in g.supports)!=2 for k in range(len(rails)))):
        raise ValueError("missing rail")
    for s in g.supports:
        node = g.node(s.node_id)
        if node.x_mm!=rails[s.rail] or s.edge!=rail_edge(bridge,node.x_mm)[0]:
            raise ValueError("invalid support")
    joints = {(j.node_id,j.kind) for j in g.joints}
    for i,kind in interfaces(g.members,g.plates):
        if (i,kind) not in joints or (i,"weld") in joints:
            raise ValueError(f"missing {kind} at node {i}")
    return _clearance(g,bridge,max(150.,min_clearance_mm,bridge.min_clearance_mm))


def validate_structural_graph(graph,bridge_envelope,min_clearance_mm=150.):
    """Raise on failure. Symmetric scaled LDL pivots also checked in solve."""
    from .solver_and_sensitivity import _System
    gap = _check(graph,bridge_envelope,min_clearance_mm)
    system = _System(graph)
    return dict(valid=True,clearance_mm=gap,min_scaled_pivot=system.pivot,engineering_release=False)

