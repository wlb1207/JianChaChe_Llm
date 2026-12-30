"""Compositional vehicle specification. X transverse, Y up, Z travel, mm, N, tonne."""
from dataclasses import dataclass, replace, asdict, fields as dataclass_fields
from itertools import combinations
from pathlib import Path
import math
import numpy as np
from . import RUN
from ..elevation_v1 import headroom_reconfig as h
from ..elevation_v1.materials_and_joints import Material, MaterialRegistry, REG, ZONES
from ..ansys_compiler import require, seal, put, read
from ..mfg.walkability_gate import bounds, hook_gap


@dataclass(frozen=True)
class Bridge:
    span: float
    bottom: float
    height: float
    offset: float
    barriers: tuple
    slope: float
    work_pa: float
    park_pa: float
    wheel_kn: float
    web_top: float = 0
    obstacles: tuple = ()  # additional XY polygons extruded along Z

    @classmethod
    def from_fields(cls, f):
        return cls(f['span_mm'], f['bottom_mm'], f['height_mm'], f['offset_mm'],
                   (f['left_barrier_mm'], f['right_barrier_mm']), f['slope_pct'],
                   f['wind_pa'], f['storm_pa'], f['wheel_kn'], f['web_top_mm'])


@dataclass(frozen=True)
class Rails:
    positions: tuple
    kn_mm: float = 0  # per rail, zero denotes rigid seats
    error: float = 0


@dataclass(frozen=True)
class Portal:
    width: int = 240
    depth: int = 90
    wall: int = 12
    offset: int = 0  # transverse axis offset from track
    style: str = 'RHS'


@dataclass(frozen=True)
class Access:
    pitch_min: float = 240
    pitch_max: float = 270
    rise_min: float = 140
    rise_max: float = 195
    landing_gap: float = 2040
    fabrication_mm: float = 6
    body: tuple = (200, 1800, 500)


@dataclass(frozen=True)
class StructuralGraph:
    name: str
    bridge: Bridge
    rails: Rails
    operating_load_kn: float
    rated_capacity_kn: float
    portal: Portal = Portal()
    access: Access = Access()
    # Absolute distances from outer rails to tower inner faces and deck-to-deck heights
    arms: tuple = (None, None)
    towers: tuple = (None, None)
    root: tuple = (160,80,10)
    mid: tuple = (120,80,6)
    outer: tuple = (100,80,5)
    tie: tuple = (100,80,8)
    web: tuple = (50,80,5)
    leg: tuple = (120,80,8)
    depth: int = 1900
    ballast: int = 0
    sway_bays: int = 100
    bottom: str = 'landing'
    diaphragm: int = 0
    doubler: int = 0
    zones: tuple = tuple((k,'Q355B') for k in ZONES)
    # additional zones bind member kind and centroid interval, highest priority last
    selectors: tuple = ()
    materials: tuple = ()
    joints: tuple = ()

    def registry(self):
        reg = MaterialRegistry()
        for name, mat in self.materials:
            reg.register_custom_material(name, **asdict(mat))
        return reg

    def bindings(self):
        b, r = self.bridge, self.rails.positions
        f = h.case(self.name,b.span,b.bottom,b.height,r[-1]-r[0],b.work_pa,self.operating_load_kn,
                   b.wheel_kn,len(r),b.offset,*b.barriers,slope=b.slope).fields
        f.update(web_top_mm=b.web_top,storm_pa=b.park_pa,deck='checkered')
        v = h.VehicleDesign(f,len(r),truss_depth_mm=self.depth,root_chord=self.root,mid_chord=self.mid,
            outer_chord=self.outer,web_section=self.web,lower_tie=self.tie,ballast_layers=self.ballast,
            portal_leg=self.leg,bottom_bays=self.bottom,
            tower_post=(80,80,getattr(self,"tower_wall_mm",4)),
            joint_details=h.JointDetails(self.diaphragm,self.doubler,sway_frame_bays=self.sway_bays))
        return f,v


@dataclass(frozen=True)
class Port:
    name: str
    xyz: tuple
    # Eccentric attachment to a parent beam node. None means a free internal joint.
    anchor_mm: tuple = ()


@dataclass(frozen=True)
class Link:
    name: str
    start: str
    end: str
    zone: str
    rhs_mm: tuple
    up: tuple = (0,1,0)


@dataclass(frozen=True)
class Subgraph:
    ports: tuple
    edges: tuple

    def compile(self,reg,zones):
        ports={node.name:node for node in self.ports}
        require(len(ports)==len(self.ports) and len({e.name for e in self.edges})==len(self.edges),'duplicate ID')
        linked={name:set() for name in ports}
        for e in self.edges:
            require(e.start in ports and e.end in ports and e.zone in zones,'unbound edge')
            require(e.start!=e.end and e.end not in linked[e.start],'duplicate edge')
            linked[e.start].add(e.end)
            linked[e.end].add(e.start)
        unvisited=set(ports)
        while unvisited:
            stack=[next(iter(unvisited))]
            component=set()
            while stack:
                i=stack.pop()
                if i not in component:
                    component.add(i)
                    stack.extend(linked[i])
            unvisited-=component
            anchors={ports[i].anchor_mm for i in component if ports[i].anchor_mm}
            require(len(anchors)>=2,'open load path')
        shop=h.Shop()
        for e in self.edges:
            a=np.array(ports[e.start].xyz,float)
            d=np.subtract(ports[e.end].xyz,a)
            w,b,t=e.rhs_mm
            require(np.isfinite(d).all() and np.linalg.norm(d)>0 and 0<2*t<min(w,b),'invalid member')
            z=np.cross(d,e.up)
            require(np.linalg.norm(z)>1e-6,'collinear orientation')
            z/=np.linalg.norm(z)
            y=np.cross(z,d)/np.linalg.norm(d)
            mat=zones[e.zone]
            row=shop.sweep(2,'extension '+e.name,a,d,w*y,b*z,'RHS',t,mat=mat)
            row.update(zone=e.zone,rho_t_mm3=reg[mat].rho_t_mm3,shop_callout=detail(reg,mat,mat)[2],
                       endpoints=[e.start,e.end])
        return shop.parts


@dataclass(frozen=True)
class Composition(StructuralGraph):
    network: Subgraph = Subgraph((),())


@dataclass(frozen=True)
class Level3Graph(StructuralGraph):
    """Level-3 extensions kept out of the A1 StructuralGraph contract."""
    framing_mode: str = 'uniform'
    root_depth_delta_mm: float = 0.0
    portal_stays: str = 'none'
    stay_section: tuple = (80, 80, 6)
    web_topology: tuple = ()
    sway_zones: tuple = ()
    bottom_zones: tuple = ()
    interface_lock: bool = True
    interface_override_reason: str = ''
    clash_clear_tower: bool = False
    tower_width_mm: float = 1500.
    boarding_flap: bool = False
    sway_section: tuple = ()  # optional RHS for Z restraint in enabled zones
    x_web_section: tuple = (50,40,4)
    ramp_pitch_mm: float = 1500.
    tower_wall_mm: int = 4


def detail(reg,a,b):
    x,y = reg[a],reg[b]
    isolate = x.family!=y.family or ('304_SS' in (a,b) and a!=b)
    return (a,b,'G10 + sleeved M12 + insulating washers' if isolate else 'WPS match weaker parent',
            4 if isolate else 0,8 if isolate else 0,4 if isolate else 0,
            min(x.limit(not isolate),y.limit(not isolate)))


def stock_record(g):
    """Serialize the graph without compatibility field surgery."""
    return asdict(g)


def schedule(g):
    reg = g.registry()
    return tuple(detail(reg,a,b) for a,b in combinations(sorted(set(dict(g.zones).values())),2))


def rewrite(g,op,**kw):
    if any(key in kw for key in ('arms', 'towers')) and getattr(g, 'interface_lock', False):
        reason = str(kw.get('interface_override_reason',
                            getattr(g, 'interface_override_reason', ''))).strip()
        obstacles = getattr(getattr(g, 'bridge', None), 'obstacles', ())
        if not reason or not obstacles:
            raise ValueError('boarding interface lock')
    new = replace(g,**kw)
    new = replace(new,joints=schedule(new))
    grammar(new)
    before,after=asdict(g),asdict(new)
    return new,dict(operator=op,before=seal(before),after=seal(after),
                    changes={k:(v,after[k]) for k,v in before.items() if v!=after[k]})


def rewrite_asymmetric_arms_and_towers(g,arms,towers):
    return rewrite(g,'arms_and_towers',arms=tuple(arms),towers=tuple(towers))


def rewrite_portal_header_clearance(g,header):
    return rewrite(g,'portal',portal=header)


def rewrite_lateral_bracing_topology(g,bays,bottom='landing',web=None):
    return rewrite(g,'bracing',sway_bays=bays,bottom=bottom,web=tuple(web or g.web))


def rewrite_rail_equalizer_system(g,positions,kn_mm,error):
    return rewrite(g,'equalizers',rails=Rails(tuple(positions),kn_mm,error))


def rewrite_zone_material_and_joints(g,zone,grade,custom=None,selector=None):
    records=g.materials+(((grade,custom),) if custom else ())
    rules=g.selectors+(((zone,*selector),) if selector else ())
    return rewrite(g,'material',zones=tuple(dict(g.zones,**{zone:grade}).items()),materials=records,selectors=rules)


def rewrite_local_stiffening(g,**changes):
    require(changes and set(changes)<=set('diaphragm doubler root mid outer tie leg'.split()),'stiffener')
    return rewrite(g,'stiffening',**changes)


def rewrite_framing_and_haunch(g, *args, **kwargs):
    from .reconstruct import rewrite_framing_and_haunch as op
    return op(g, *args, **kwargs)


def rewrite_portal_stays(g, *args, **kwargs):
    from .reconstruct import rewrite_portal_stays as op
    return op(g, *args, **kwargs)


def rewrite_anti_sway_z(g, zones=("root","mid","outer"), section=(80,60,5), stay_section=None):
    """Pair the X frames with Z header struts and stronger lower-plane diagonals."""
    require(isinstance(g,Level3Graph),"spatial bracing needs a Level3Graph")
    return rewrite(g,"anti_sway_z",portal_stays="spatial_xz",
                   stay_section=tuple(stay_section or g.stay_section),
                   sway_zones=tuple(zones),sway_section=tuple(section))


def rewrite_zonal_web_topology(g, *args, **kwargs):
    from .reconstruct import rewrite_zonal_web_topology as op
    return op(g, *args, **kwargs)


def rewrite_zonal_bracing(g, *args, **kwargs):
    from .reconstruct import rewrite_zonal_bracing as op
    return op(g, *args, **kwargs)


def rewrite_tower_clash_clearance(g, *args, **kwargs):
    from .reconstruct import rewrite_tower_clash_clearance as op
    return op(g, *args, **kwargs)


def grammar(g):
    p,b,r=g.portal,g.bridge,g.rails
    require(2<=len(r.positions)<=4 and min(np.diff(r.positions))>=500 and
            all(abs(x-b.offset)<=b.bottom/2-135 for x in r.positions),'support compatibility')
    require(r.kn_mm>=0 and 0<=r.error<=1 and (not r.error or r.kn_mm>0),'spring')
    require(g.rated_capacity_kn>=max(15,g.operating_load_kn) and g.operating_load_kn>0,'capacity')
    require(p.style in ('RHS','BOX') and 2*p.wall<min(p.width,p.depth) and p.wall>0
            and p.depth<=(100 if isinstance(g,Level3Graph) else 95)
            and p.width/2-abs(p.offset)>=max(80,g.leg[0]/2),'header bearing')
    require(len(g.arms)==len(g.towers)==len(b.barriers)==2 and min(b.barriers)>=0,'sides')
    require(g.access.body[1]>=1800 and g.access.body[2]>=500 and g.access.body[0]>0
            and g.access.fabrication_mm>0,'human envelope')
    reg=g.registry()
    keys=set(ZONES)|{z for z,k,a,c in g.selectors if a<c and k}
    require(set(dict(g.zones))==keys and len(keys)==len(g.zones),'zone coverage')
    require(all(m in reg and reg[m].family in ('steel','aluminum') for z,m in g.zones),'structural grade')
    require(g.joints==schedule(g),'interface schedule')
    require(all(math.isfinite(float(x)) for x in (*r.positions,r.kn_mm,r.error,g.rated_capacity_kn,
            g.operating_load_kn,b.span,b.height,b.offset,b.slope,b.work_pa,b.park_pa)),'nonfinite inputs')
    require(b.span>b.bottom>0 and b.height>450 and min(b.work_pa,b.park_pa)>0,'bridge geometry')
    require(all(v is None or v>0 for v in g.arms+g.towers),'side dimensions')
    from .reconstruct import validate_level3
    validate_level3(g)
    if isinstance(g,Composition):
        g.network.compile(reg,dict(g.zones))
    g.bindings()


def _merge_obstacles(l, obstacles):
    """Retain one set in the parser's coordinate frame, including translated custom profiles."""
    parsed = l["contours"][l["concrete"]:]
    if obstacles and len(parsed)==len(obstacles):
        shapes = [(np.asarray(u),np.asarray(v)) for u,v in zip(parsed,obstacles)]
        if all(u.shape==v.shape and u.ndim==2 for u,v in shapes):
            shift = shapes[0][0][0]-shapes[0][1][0]
            if all(np.allclose(u,v+shift,rtol=0,atol=1.e-7) for u,v in shapes):
                l["obstacle_translation_mm"] = shift.tolist()
                return
    for obstacle in obstacles:
        if not any(np.shape(c)==np.shape(obstacle) and np.allclose(c,obstacle,rtol=0,atol=1.e-7)
                   for c in parsed):
            l["contours"].append(obstacle)


def layout(g,f):
    """Recompute both independent stair polygons, including the approach before each riser."""
    a=g.access
    args = dict(f,portal='vertical')
    if isinstance(g, Level3Graph):
        args.update(direct_ramp_to_tower=True,access=a,arms=g.arms,towers=g.towers,
                    rail_positions=g.rails.positions,tower_width_mm=g.tower_width_mm,
                    boarding_flap=g.boarding_flap)
    l=h.layout(args,h.ae.inferred_section(f))
    l['rails']=list(g.rails.positions)
    _merge_obstacles(l,g.bridge.obstacles)
    require(all(min(abs(x-r) for r in l['rails'])>540 for x in l['cuts'][1:-1]),'splice at rail')
    if isinstance(g,Level3Graph):
        l['ssot']=True
        for side in l['sides'].values():
            side["flange_seat"]=True
        return l
    datum = l['floor_mm']
    l['paths']=[]
    for i,s in enumerate(l['sides'].values()):
        sign=s['sign']
        toe=s['web_toe']
        if g.arms[i] is not None:
            s['base_x']=l['rails'][0 if i==0 else -1]+sign*g.arms[i]
        s['gap_mm']=sign*(s['base_x']-s['edge'])
        require(s['gap_mm']>=250,'tower inside bridge')
        root=h.ae.underside(l['surface'],toe+sign*s['web_run'])
        floor=root-a.landing_gap
        run=abs(s['base_x']-toe)
        options=[]
        for n in range(2,int((floor-datum)/a.rise_min)+1):
            rise=(floor-datum)/n
            pitch=max(a.pitch_min,s['web_run']/(n-1))
            if not a.rise_min<=rise<=a.rise_max or pitch>a.pitch_max or run-n*pitch<340:
                continue
            steps=[(toe+sign*j*pitch,toe+sign*(j+1)*pitch,datum+(j+1)*rise) for j in range(n)]
            margin=min(h.ae.underside(l['surface'],u-sign*(a.body[0]+2*a.fabrication_mm+4))-y
                       for u,v,y in steps)
            options.append((margin-abs(rise-170)*.05,steps))
        require(options,'no stair solution')
        _,stairs=max(options)
        end=stairs[-1][1]
        height=g.towers[i] or s['platform']-floor
        require(1950<=height<=4400,'tower height')
        s.update(base_y=floor,toe=toe,height=height,platform=floor+height,tiers=math.ceil(height/1250))
        l['paths'].append((toe,datum,end,floor,stairs))
        l['paths'].append((end,floor,s['base_x'],floor,[]))
        l['cuts'][0 if i==0 else -1]=s['base_x']+sign*(0 if l['detach_towers'] else s['width'])
    l['paths'].append((l['sides']['left']['toe'],datum,l['sides']['right']['toe'],datum,[]))
    l['paths'].sort(key=lambda t:min(t[0],t[2]))
    return l


def hardware(shop,l,v,p):
    first=len(shop.parts)
    h.bogies(shop,l,v)
    delta=120-p.depth
    for row in shop.parts[first:]:
        k=row['kind']
        if k=='compact header':
            x=np.mean(row['shape'][1],0)[0]
            new=h.Shop().sweep(3,k,(x+p.offset,-260-p.depth/2,-1040),(0,0,2080),
                               (p.width,0,0),(0,p.depth,0),p.style,p.wall)
            row.update(shape=new['shape'],section=new['section'])
        if k=='portal leg':
            row['shape'][2][1]+=delta
            row['length_mm']+=delta
        if k=='knee':
            row['shape'][1]=(np.array(row['shape'][1])+[0,delta,0]).tolist()


def open_access(parts,l):
    # Rotate the left return gate and its weld leaf 90 degrees about the vertical pin.
    s=l['sides']['left']
    stations=h.ma.tower_stations(s["width"])
    pivot=np.array([s['base_x']-stations["gate"],s['platform']+980,stations["pin"]])
    for row in parts:
        if row['kind'] not in ('hinge leaf','hatch safety bar','gate hinge stile',
                               'gate latch stile','gate toe') or np.mean(bounds(row),0)[0]>0:
            continue
        typ,a,d,*holes=row['shape']
        rot=np.array([[0,0,-1],[0,1,0],[1,0,0]])
        def turn(p):
            return (np.array(p)-pivot)@rot.T+pivot
        if typ=='block':
            x,y=turn(a),turn(np.add(a,d))
            row['shape']=[typ,np.minimum(x,y),abs(y-x)]
        else:
            row['shape']=[typ,turn(a),rot@d,[turn(r) for r in holes[0]]]


def insulate_edges(rows,l,reg):
    """Reserve real thickness at panel ends and under alloy joists before STEP export."""
    boundaries=[c['base_x'] for c in l['sides'].values()]
    for a,y,b,Y,steps in l['paths']:
        if steps:
            boundaries.extend((a,b))
    def pad(p,lo,size):
        q=h.Shop().plate(9,'transition isolation',*lo,*size,mat='G10',joint='M12 insulated')
        q.update(id=f'P{len(rows)+1:05}',zone=p['zone'],rho_t_mm3=reg['G10'].rho_t_mm3,
                 shop_callout='4 mm G10 dielectric break, trim alloy 4 mm, sleeve every fixing')
        rows.append(q)
    for row in list(rows):
        if row['group'][:2] in ('10','11') or reg[row['material']].family!='aluminum':
            continue
        lo,hi=np.array(bounds(row),float)
        if row['kind']=='floor joist':
            require(row['section']=='RHS 50x48x4','unexpected alloy joist')
            # Keep the upper isolation stack and all steel sway stations unchanged.
            x,y,z=(lo+hi)/2
            new=h.Shop().sweep(4,'floor joist',(x,y+2,lo[2]),(0,0,hi[2]-lo[2]),
                               (50,0,0),(0,44,0),'RHS',4)
            row.update(shape=new['shape'],section=new['section'])
            pad(row,lo,[50,4,hi[2]-lo[2]])
        elif row['kind'] in ('alloy adapter','aluminum checker') and hi[0]-lo[0]>100:
            for end in (0,1):
                if min(abs((lo,hi)[end][0]-x) for x in boundaries)>1.e-6:
                    continue
                start=lo.copy()
                if end:
                    hi[0]-=4
                    start[0]=hi[0]
                else:
                    lo[0]+=4
                pad(row,start,[4,hi[1]-lo[1],hi[2]-lo[2]])
            row['shape']=['block',lo,hi-lo]
            row['length_mm']=max(hi-lo)
            row['shop_callout']='Trim at transition only, G10 4 mm, M12 insulated sleeves and washers'


# The isolated M3 bind() adapter forwards __defaults__ but not __kwdefaults__.
def fabricate(g,floor_mm=None,walkway_to_soffit_mm=None,norm_contract=None):
    grammar(g)
    f,v=g.bindings()
    f.update({key:value for key,value in (
        ("walkway_to_soffit_mm",walkway_to_soffit_mm),("floor_mm",floor_mm),
        ("norm_contract",norm_contract)) if value is not None})
    l=layout(g,f)
    reg=g.registry()
    zones=dict(g.zones)
    z=h.ZoneMaterialMap(**{k:zones[k] for k in ZONES})
    # Inject a private registry into the stock shop without mutating shared modules.
    # Legacy graphs call the stock primitives directly. Level-3 graphs replace
    # the four structural primitives with the true Z=+/-650 implementation.
    from .reconstruct import (level3_truss, level3_splice, level3_bogies,
                              clash_free_tower)
    if isinstance(g, Level3Graph):
        source=h.bind(h.generate,
                      truss=lambda shop,ll,vv,profile: level3_truss(shop,ll,vv,g),
                      splice=lambda shop,ll,vv: level3_splice(shop,ll,vv,g),
                      bogies=lambda shop,ll,vv: level3_bogies(shop,ll,vv,g),
                      tower=lambda shop,side,vv: clash_free_tower(shop,side,vv,g),
                      REG=reg)
    else:
        source=h.bind(h.generate,
                      truss=h.truss,
                      splice=h.splice,
                      bogies=lambda shop,ll,vv: hardware(shop,ll,vv,g.portal),
                      tower=h.tower,
                      REG=reg)
    build=h.bind(h.build_parts,generate=source,layout=lambda *_:l,REG=reg,
                 resolve_joint_rule=lambda a,b:h.resolve_joint_rule(a,b,reg))
    build.__kwdefaults__=h.build_parts.__kwdefaults__
    class Validated(h.ZoneMaterialMap):
        def validate(self):
            return super().validate(reg)
    from types import SimpleNamespace
    _,m=build(SimpleNamespace(fields=f,envelope=None),v,Validated(**asdict(z)))
    open_access(m['parts'],l)
    for key,k,a,b in g.selectors:
        selected=[p for p in m['parts'] if p['kind']==k and 'zone' in p and a<=np.mean(bounds(p),0)[0]<=b]
        require(selected,'empty zone')
        for p in selected:
            mat=zones[key]
            p.update(zone=key,material=mat,rho_t_mm3=reg[mat].rho_t_mm3,
                     shop_callout=detail(reg,mat,mat)[2])
    if not l.get('ssot') and reg[z.deck_walkway].family=='aluminum':
        insulate_edges(m['parts'],l,reg)
    if isinstance(g,Composition):
        for part in g.network.compile(reg,zones):
            part['id']=f"P{len(m['parts'])+1:05}"
            m['parts'].append(part)
    from .reconstruct import append_level3_parts
    m['parts'], level3 = append_level3_parts(g,l,m['parts'])
    if isinstance(g,Composition) or g.selectors or not l.get("ssot"):
        from ..mfg.safety_modules import safety_preflight
        m["safety_preflight"]=safety_preflight(m["parts"],l)
    stock=stock_record(g)
    if level3.get('enabled'):
        m.update(level3=level3,interface_audit=level3.get('interface',{}))
    m.update(case=g.name,stock=stock,design_sha256=seal(stock),zones=zones)
    from ..mfg.safety_modules import summary
    from ..elevation_v1.mechanistic_diagnosis import takeoff
    m["safety_modules_summary"] = summary(takeoff([p for p in m["parts"] if p.get("safety_module")]))
    m["engineering_release"] = False
    if l.get('ssot'):
        m.update(engineering_release=False, geometry_revision="R1")
    return l,m


def _legacy_fleet():
    def design(name,c):
        f=c.fields
        n=f['rails']
        r=Rails(tuple(np.linspace(-f['gauge_mm']/2,f['gauge_mm']/2,n)),40 if n>2 else 0,.4 if n>2 else 0)
        return StructuralGraph(name,Bridge.from_fields(f),r,f['payload_kn'],max(15,f['payload_kn']))
    jobs=[]
    for i,suffix in enumerate(('BASE','ROOT_ONLY','ROOT_BALLAST','ADD_LOWERTIE','SWAY_OPT')):
        g=design(f'M1_35_4M_P{i+1}_'+suffix,h.BRIDGES[0])
        jobs.append(replace(g,root=g.root if i else (100,80,4),ballast=5 if i<2 else 0,
                            tie=g.tie if i>=3 else (60,50,4),sway_bays=100 if i==4 else 0))
    jobs.append(replace(design('M1_45_2M_4RAIL',h.BRIDGES[3]),root=(140,80,6),tie=(80,80,6),
                        sway_bays=0,ballast=1))
    jobs.append(replace(design('M1_16_41M_BALANCED',h.CORE_16[1]),root=(180,80,12),tie=(80,80,6),
                        leg=(140,80,10),outer=(140,80,8),web=(50,80,8),ballast=2))
    a=design('M1_G1_ASYM_SLOPED_36M',h.case('G1',36000,20400,4200,15200,280,20,38,x=500,R=2250,slope=2))
    a,_=rewrite_asymmetric_arms_and_towers(a,(10400,11600),(2250,4080))
    a,_=rewrite_zone_material_and_joints(a,'portal','Q460C')
    a,_=rewrite_zone_material_and_joints(a,'root_truss','Q460C')
    a,_=rewrite_zone_material_and_joints(a,'deck_walkway','6082-T6')
    b=design('M1_G2_TRIZONE_3RAIL_41M',h.case('G2',41000,27300,4320,23500,240,18,38,3,slope=1.5))
    # Study grade, sourced lower-bound elastic and strength properties, no mill certificate.
    b,_=rewrite_zone_material_and_joints(b,'root_truss','HS460-study',replace(REG['Q460C'],haz_factor=.9))
    b,_=rewrite_zone_material_and_joints(b,'deck_walkway','6082-T6')
    jobs.extend([a,b])
    return jobs


def level3_fleet():
    """The four T1 vehicles.  Legacy specifications stay byte-identical."""
    legacy = _legacy_fleet()
    def promote(base, **changes):
        values={f.name:getattr(base,f.name) for f in dataclass_fields(StructuralGraph)}
        values.update(changes)
        return Level3Graph(**values)
    fish = promote(legacy[0], name='M1_L3_FISHBELLY_35_4M',
                   root=(160,80,6), mid=(160,80,8), outer=(160,80,6),
                   tie=(80,80,6),web=(50,80,5),leg=(160,80,6),portal=Portal(300,100,12),
                   framing_mode='fish_belly',depth=1650,root_depth_delta_mm=580,
                   ramp_pitch_mm=650.,x_web_section=(80,80,6),tower_wall_mm=6,
                   portal_stays='spatial_xz', stay_section=(80,60,5),
                   web_topology=('k_brace','x_brace','x_brace'),
                   sway_zones=('root','mid','outer'), bottom_zones=('root','mid','outer'),
                   ballast=0,
                   interface_lock=True)
    wide = promote(legacy[5], name='M1_L3_STAY_WIDE_45_2M',
                   rails=Rails(tuple(legacy[5].rails.positions),40.0,
                               legacy[5].rails.error),
                   root=(120,80,5), mid=(100,80,4), outer=(100,80,4),
                   tie=(100,80,8), web=(50,80,4), leg=(120,80,8),
                   framing_mode='haunched_root', root_depth_delta_mm=450,
                   portal_stays='spatial_xz', stay_section=(40,40,4),
                   web_topology=('k_brace','x_brace','warren'),
                    sway_zones=('root','mid','outer'), bottom_zones=('root','mid','outer'),
                   ballast=0,
                   interface_lock=True)
    asym = promote(legacy[7], name='M1_L3_ASYM_HYBRID_36M',
                   root=(160,80,10), mid=(200,80,8), outer=(200,80,12),
                   tie=(100,80,8), web=(50,80,8), leg=(120,80,8),
                   framing_mode='haunched_root', root_depth_delta_mm=300,
                   portal_stays='spatial_xz', stay_section=(80,60,5),
                   web_topology=('warren','x_brace','warren'),
                   sway_zones=('root','mid','outer'), bottom_zones=('root','mid','outer'),
                   ballast=0,
                   interface_lock=True)
    wide,_ = rewrite_zone_material_and_joints(wide,'portal','Q460C')
    wide,_ = rewrite_zone_material_and_joints(wide,'root_truss','Q460C')
    # F06 is copied from m3_blind/protocol.py fields.  Its five conflict rows
    # are independently reproduced by clash_guard.f06_proof().
    f06bridge = Bridge(30250,17850,3580,-730,(0,1980),2.6,295,455,19,25650)
    f06 = Level3Graph('M1_L3_F06_ZERO_CLASH', f06bridge,
                          Rails((-7175.,7175.),0.,0.),18.,18.,
                          towers=(2400.,2400.),
                          root=(140,80,5), mid=(100,80,5), outer=(100,80,5),
                          tie=(100,80,8), web=(50,80,4), leg=(120,80,8),
                          framing_mode='haunched_root', root_depth_delta_mm=180,
                           portal_stays='longitudinal_z', stay_section=(20,20,2),
                          web_topology=('warren','x_brace','k_brace'),
                          sway_zones=('root','mid','outer'), bottom_zones=('root','mid','outer'),
                          interface_lock=True, clash_clear_tower=True)
    return [fish,wide,asym,f06]


def fleet():
    return _legacy_fleet()


def all_fleet():
    return fleet() + level3_fleet()


def physics_guard(g,cut=None):
    """Screen connectivity and inertia before STEP. Recheck using the imported mass ledger in prepare."""
    from .dual_boundary import model,modes
    from .reconstruct import analysis_takeoff
    l,m=cut or fabricate(g)
    graph=model(g,l,analysis_takeoff(m['parts']))
    analysis=modes(graph,g)
    return dict(nodes=len(graph['nodes']),beams=len(graph['beams']),
                min_scaled_pivot={k:analysis[k]['min_scaled_pivot'] for k in ('walking','braking')})


def cad_folder(manifest):
    root = RUN.parent/'r1_ssot_occt' if manifest.get("geometry_revision")=="R1" else RUN/'cad'
    return root/(manifest["case"]+'_'+seal(manifest)[:12])


def cad(g,live=False,preflight=True):
    l,m=fabricate(g)
    folder=cad_folder(m)
    if live:
        if preflight and not (folder/'occt.json').exists():
            physics_guard(g,(l,m))
        folder.mkdir(parents=True,exist_ok=True)
        require(folder.resolve()==folder,'redirected CAD directory')
        put(folder/'parts.json',m)
    require(seal(m)==h.sha(folder/'parts.json'),'changed cut geometry')
    worker=h.Path(h.__file__).with_name('_occt.py')
    result=h.bind(h.show.cad,WORKER=worker)(folder,live)
    return folder,l,_verify_cad(g,m,folder,result)


def _verify_cad(g,m,folder,result):
    links=read(folder/'contacts.json')
    cut=read(folder/'cut.json')
    require(result['parts_sha256']==seal(m) and result['step_sha256']==links['step']==cut['step_sha256']
            ==h.sha(folder/(g.name+'.step')) and h.sha(folder/'cut.json')==result['cut_sha256'],'CAD binding')
    require(result['internal_mm3']==result['bridge_mm3']==0 and links['sizes']==[len(cut['items'])],'solid failure')
    stops={p["id"]:p["mate_parent_id"] for p in m["parts"] if p["kind"]=="rail_end_seat"}
    if stops:
        paths=links.get("rail_contact_paths",[])
        require(result.get("reference_reference_mm3")==0 and result.get("reference_pairs")==[] and
                len(paths)==len(stops) and {a:b for a,b,_,_ in paths}==stops,
                "missing or failed rail stop or reference proof")
    return cut['items']


def archived_cad(g,parts_sha256):
    """Check a pinned historical STEP independently of the current shop geometry."""
    import re
    require(re.fullmatch("[0-9a-f]{64}",parts_sha256) and re.fullmatch("[A-Za-z0-9_-]+",g.name),
            "invalid archive identity")
    root=RUN.parent/'r1_ssot_occt' if isinstance(g,Level3Graph) else RUN/'cad'
    folder=root/(g.name+'_'+parts_sha256[:12])
    require(folder.resolve()==folder and h.sha(folder/'parts.json')==parts_sha256,"archived stock mismatch")
    m=read(folder/'parts.json')
    result=read(folder/'occt.json')
    require(seal(m)==parts_sha256 and cad_folder(m)==folder and
            m['design_sha256']==seal(m['stock'])==seal(stock_record(g)) and
            m['engineering_release'] is result['engineering_release'] is False,"foreign CAD archive")
    items=_verify_cad(g,m,folder,result)
    return dict(case=g.name,parts_sha256=parts_sha256,step_sha256=result['step_sha256'],
                item_count=len(items),solids=result['solids'],internal_mm3=result['internal_mm3'],
                bridge_mm3=result['bridge_mm3'],historical=True,engineering_release=False)


if __name__=='__main__':
    import traceback
    def run(g):
        try:
            print('begin',g.name,flush=True)
            print('finished',cad(g,True)[0],flush=True)
        except Exception:
            traceback.print_exc()
    for vehicle in fleet():
        run(vehicle)
