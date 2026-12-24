"""Compile the bridge and independent design choices to one frame graph."""
from dataclasses import replace
import math
import numpy as np
from ..skeleton_model import DEFAULT_SECTIONS
from ..section_geometry_parser import box_section, BridgeSectionEnvelope
from .profiles import Profile
from .schema import (DeepSpanSpec, DeepSpanLayout, GraphNode, GraphMember, GraphPlate,
                     GraphJoint, GraphSupport, StructuralGraph, interfaces, rail_edge)


def _profile(p):
    return Profile(**p) if isinstance(p,dict) else p


_DEFAULTS = {k:Profile("RHS",*v) for k,v in DEFAULT_SECTIONS.items()}
_DEFAULTS.update(plan=Profile("RHS",50,50,4),header=Profile("RHS",80,40,5))


def _splices(spec,xs,rails,elevation):
    """Continuous prismatic reference under unit UDL (three-moment equation).
    Minimize splice count, then normalized moment and proximity to shoulders.
    A splice occupies part of each adjoining chord, never a point spring.
    """
    # Transport length follows the floor polyline. Towers are bolt-on units.
    distance = np.r_[0.,np.cumsum(np.hypot(np.diff(xs),np.diff([elevation(x) for x in xs])))]
    def chain(x):
        return float(np.interp(x,xs,distance))

    if spec.splice_joints=="auto":
        l = np.diff(rails)
        m = np.zeros(len(rails))
        m[[0,-1]] = -.5*np.array([rails[0]-xs[0],xs[-1]-rails[-1]])**2
        if len(l)>1:
            d = np.diag(2*(l[:-1]+l[1:]))+np.diag(l[1:-1],1)+np.diag(l[1:-1],-1)
            f = -(l[:-1]**3+l[1:]**3)/4
            f[0] -= l[0]*m[0]
            f[-1] -= l[-1]*m[-1]
            m[1:-1] = np.linalg.solve(d,f)

        def score(x):
            if x<=rails[0] or x>=rails[-1]:
                moment = min(x-xs[0],xs[-1]-x)**2/2
            else:
                j = np.searchsorted(rails,x)-1
                moment = abs(np.interp(x,rails,m)+(x-rails[j])*(rails[j+1]-x)/2)
            return moment/max(abs(m)) + 1/(1+(min(abs(x-r) for r in rails)/600)**2)

        # Include interior sites on unusually long bays.
        candidates = sorted(set(xs)|set(np.linspace(xs[0],xs[-1],1+math.ceil((xs[-1]-xs[0])/500))))
        lengths = {x:chain(x) for x in candidates}
        best = {xs[0]:(0,0.,())}
        for x in candidates[1:]:
            if x!=xs[-1] and min(abs(x-r) for r in rails)<500:
                continue
            options = [(n+1,cost+score(x),path+(x,)) for a,(n,cost,path) in best.items()
                       if 300<=lengths[x]-lengths[a]<=12500]
            if options:
                best[x] = min(options)
        cuts = [(float(x),200.,.75) for x in best[xs[-1]][2][:-1]] if distance[-1]>12500 else []
    else:
        cuts = sorted((v["x_mm"],v.get("length_mm",200.),v.get("alpha_j",.75)) for v in spec.splice_joints)
    end,prev = xs[0],xs[0]
    for x,l,a in cuts:
        if not .35<a<=1 or l<=0 or x-l/2<=end or chain(x)-chain(prev)>12500:
            raise ValueError("invalid splice or transport length")
        end,prev = x+l/2,x
    if distance[-1]-chain(prev)>12500 or end>=xs[-1]:
        raise ValueError("invalid final transport length")
    return tuple(cuts)


def _depth(source,left,right,rails):
    if isinstance(source,dict):
        params = tuple((k,float(source[k])) for k in ("tip_left","shoulder","mid","tip_right"))
        coords = [left,rails[0],(rails[0]+rails[-1])/2,rails[-1],right]
        indices = [0,1,2,1,3]
    elif isinstance(source,(tuple,list)):
        coords = [left+x*(right-left) for x,_ in source]
        if source[0][0]!=0 or source[-1][0]!=1 or min(np.diff(coords))<=0:
            raise ValueError("invalid depth knots")
        params = tuple((str(i),float(v)) for i,(_,v) in enumerate(source))
        indices = list(range(len(params)))
    else:
        coords,indices,params = [left,right],[0,0],(("flat",float(source)),)
    if min(v for k,v in params)<=500:
        raise ValueError("depth below deck")
    def at(x):
        i = max(0,np.searchsorted(coords,x)-1)
        w = (x-coords[i])/(coords[i+1]-coords[i])
        row = [0.]*len(params)
        row[indices[i]] += 1-w
        row[indices[i+1]] += w
        return sum(q*v for q,(k,v) in zip(row,params)),tuple(map(float,row))
    return params,coords,at


def build_graph(bridge: BridgeSectionEnvelope,spec: DeepSpanSpec) -> StructuralGraph:
    """Build, then call validate_structural_graph or evaluate for the hard gate.
    Step 2A's fixed-angle CLASH is rechecked against the actual P1 polyline.
    """
    if not bridge.contours or not bridge.walkway_to_soffit_mm or bridge.status=="OOD_REJECTED":
        raise ValueError("missing or out-of-scope bridge")
    half = bridge.rail_gauge_mm/2
    rails = tuple(round(float(x),7) for x in (spec.rail_positions_mm or (-half,half)))
    if len(rails) not in (2,3,4) or min(np.diff(rails))<=0 or spec.wheel_count<2*len(rails):
        raise ValueError("rail positions or wheel count")
    edges = [rail_edge(bridge,x) for x in rails]
    outer = bridge.contours+bridge.obstacles
    left,right = min(p.bounds[0] for p in outer)-400.,max(p.bounds[2] for p in outer)+400.
    left = rails[0]-spec.arm_lengths_mm.get("left",rails[0]-left)
    right = rails[-1]+spec.arm_lengths_mm.get("right",right-rails[-1])
    if not left<rails[0]<rails[-1]<right:
        raise ValueError("nonpositive arm reach")
    left,right = round(left,7),round(right,7)
    params,knots,depth = _depth(spec.depth_profile_mm,left,right,rails)
    centre = (rails[-1]+rails[0])/2
    span_centres = [round((a+b)/2,7) for a,b in zip(rails,rails[1:])]
    stations = set([*knots,*rails,*span_centres,centre])
    arms = {"left":(rails[0],left),"right":(rails[-1],right)}
    ramps = {}
    styles = {}
    for group,a,b in (("left_arm",left,rails[0]),("mid",rails[0],rails[-1]),("right_arm",rails[-1],right)):
        opt = spec.segment_topology.get(group,(max(2,round((b-a)/1350)),"warren"))
        n,style = (opt["panels"],opt["web_type"]) if isinstance(opt,dict) else opt
        if n<1 or style not in ("warren","pratt","k_brace","x_brace"):
            raise ValueError("invalid web topology")
        styles[group] = style
        side = group.removesuffix("_arm")
        if side in spec.arm_panel_fractions:
            row = spec.arm_panel_fractions[side]
            if len(row)!=n-1 or min(np.diff((0.,*row,1.)))<=0:
                raise ValueError("panel fractions must partition arm")
            r,end = arms[side]
            stations.update(r+(end-r)*t for t in row)
        else:
            stations.update(map(float,np.linspace(a,b,n+1)))
    for side,(r,end) in arms.items():
        raw = spec.arm_profiles.get(side,((1.,0.),))
        if raw[0]==(0.,0.) or raw[0]==[0.,0.]:
            raw = raw[1:]
        if not 1<=len(raw)<=2 or raw[-1][0]!=1 or not 0<raw[0][0]<=1 or len(raw)==2 and raw[0][0]>=1:
            raise ValueError("invalid arm profile")
        ramps[side] = tuple(zip((0.,0.),*raw))
        stations.update(r+(end-r)*f for f,y in raw)
    for v in spec.stays:
        r,end = arms[v["side"]]
        stations.add(r+(end-r)*v["arm_frac"])
    xs = tuple(sorted(set(round(float(x),7) for x in stations)))
    wall = spec.car_width_mm/2-100
    base = -bridge.walkway_to_soffit_mm
    def elevation(x):
        for side,(r,end) in arms.items():
            f = (x-r)/(end-r)
            if f>0:
                return float(base+np.interp(f,*ramps[side]))
        return base

    cuts = _splices(spec,xs,rails,elevation)
    def zone(x):
        if rails[0]<x<rails[-1]:
            return "mid" if min(abs(r-x) for r in rails)>spec.root_fraction*(rails[-1]-rails[0])/2 else "root"
        r,end = arms["left" if x<=rails[0] else "right"]
        return "root" if abs(x-r)<=spec.root_fraction*abs(end-r) else "outer"

    nodes,members,plates,supports,joints,webs = [],[],[],[],[],[]
    def point(x,y,z,w=()):
        nodes.append(GraphNode(len(nodes)+1,x,y,z,w))
        return len(nodes)

    def pair(x,y,w=(),radius=wall):
        return tuple(point(x,y,z,w) for z in (-radius,radius))

    def beam(i,j,group,*,stay=None,alpha=1.,length=0.,region=None):
        a,b = nodes[i-1],nodes[j-1]
        region = region or zone((a.x_mm+b.x_mm)/2)
        key = region+"."+group
        if stay is None:
            p = spec.sections.get(key,spec.sections.get(group,_DEFAULTS[group]))
            material = spec.materials.get(key,spec.materials.get(group,"Q355B"))
            mode = "frame"
        else:
            p,material,mode = stay["profile"],stay["material"],stay["mode"]
            key = "stay."+str(stay["index"])
        members.append(GraphMember(len(members)+1,i,j,group,region,_profile(p),material,alpha,mode,length,key))
        if group in ("diag_web","k_brace","x_brace"):
            webs.append(tuple(sorted((i,j))))

    def join(u,v,group,**kw):
        for i,j in zip(u,v,strict=True):
            beam(i,j,group,**kw)

    def chord(i,j,group):
        a,b = nodes[i-1],nodes[j-1]
        length = math.dist(a.xyz,b.xyz)
        previous = i
        region = zone((a.x_mm+b.x_mm)/2)
        for x in sorted({t for c,l,_ in cuts for t in (c-l/2,c+l/2)
                         if a.x_mm+1.e-4<t<b.x_mm-1.e-4})+[b.x_mm]:
            f = (x-a.x_mm)/(b.x_mm-a.x_mm)
            w = tuple(q+f*(r-q) for q,r in zip(a.depth_weights,b.depth_weights))
            nxt = j if x==b.x_mm else point(x,a.y_mm+f*(b.y_mm-a.y_mm),a.z_mm,w)
            mid = (x+nodes[previous-1].x_mm)/2
            alpha = next((v for c,l,v in cuts if abs(c-mid)<l/2),1.)
            beam(previous,nxt,group,alpha=alpha,length=length,region=region)
            previous = nxt

    def plate(a,b,tag):
        mat = "6061-T6" if spec.deck_type=="aluminum_checkered" else "Q355B"
        plates.append(GraphPlate(len(plates)+1,(a[0],a[1],b[1],b[0]),spec.plate_mm,
                                 mat,spec.deck_type,tag,spec.rib_spacing_mm))

    cols = {}
    for x in xs:
        h,w = depth(x)
        y = elevation(x)
        low,floor,waist,top = (pair(x,y-450),pair(x,y-100),pair(x,y+450),pair(x,y-450+h,w))
        cols[x] = low,floor,waist,top
        for u,v in ((low,floor),(floor,waist),(waist,top)):
            join(u,v,"portal_frame" if x in rails else "vertical_web")
        beam(*floor,"transverse_tie")
        beam(*low,"transverse_tie")

    for k,(a,b) in enumerate(zip(xs,xs[1:])):
        u,v = cols[a],cols[b]
        x = (a+b)/2
        style = styles["left_arm" if x<rails[0] else "right_arm" if x>rails[-1] else "mid"]
        plate(u[1],v[1],zone(x))
        join(u[2],v[2],"guardrail")
        for row,group in ((0,"lower_chord"),(3,"upper_chord")):
            for i,j in zip(u[row],v[row]):
                chord(i,j,group)
        if style=="k_brace":
            for row in (0,3):
                join(u[2],v[row],"k_brace")
        elif style=="x_brace":
            join(u[0],v[3],"x_brace")
            join(u[3],v[0],"x_brace")
        elif (k%2 if style=="warren" else x>centre):
            join(u[0],v[3],"diag_web")
        else:
            join(u[3],v[0],"diag_web")
        plan = spec.horizontal_bracing
        if plan=="k_plan":
            mid = point(x,(elevation(a)+elevation(b))/2-450,0.)
            for i in (*u[0],*v[0]):
                beam(i,mid,"plan")
        elif plan!="none":
            for row in ((0,3) if plan=="top_bottom_x" else (0,)):
                join(u[row],v[row][::-1],"plan")

    for k,(x,(edge,level)) in enumerate(zip(rails,edges)):
        cap_y = level-175
        cap = pair(x,cap_y,radius=wall*(.72 if spec.portal_style=="a_frame" else 1))
        top = cols[x][3]
        if nodes[top[0]-1].y_mm>=cap_y:
            raise ValueError("depth above portal")
        join(top,cap,"portal_frame")
        if spec.portal_style=="portal_knees":
            inside = pair(x,cap_y,radius=wall*.68)
            join(cap,inside,"header")
            join(top,inside,"portal_frame")
            beam(*inside,"header")
        else:
            beam(*cap,"header")
        for i in cap:
            supports.append(GraphSupport(i,k,("UX","UY","UZ") if k==0 else ("UY","UZ"),
                                         edge,spec.wheel_count/(2*len(rails))))
    masts = {}
    # Split each post top-down so multiple mast elevations on the same
    # portal share the post and the original design parameter identities.
    for k,v in sorted(enumerate(spec.stays),key=lambda item:-item[1]["mast_height_mm"]):
        r,end = arms[v["side"]]
        target = cols[round(r+(end-r)*v["arm_frac"],7)][3]
        y = base+v["mast_height_mm"]
        if y<=nodes[cols[r][3][0]-1].y_mm:
            raise ValueError("mast below upper chord")
        # Split an existing portal post at the mast attachment.
        if (r,y) not in masts:
            mast = pair(r,y)
            for i,j in zip(cols[r][3],mast):
                post = next(m for m in members if m.ni==i and m.group=="portal_frame")
                if y>=nodes[post.nj-1].y_mm:
                    raise ValueError("mast exceeds bridge clearance")
                members[post.id-1] = replace(post,nj=j)
                beam(j,post.nj,"portal_frame")
            masts[r,y] = mast
        join(masts[r,y],target,"stay",stay=dict(v,index=k))

    for side,(r,x) in arms.items():
        style = spec.end_towers.get(side,"standard")
        if style=="none":
            continue
        y = max(elevation(x)+2150,max(p.bounds[3] for p in outer)+250)
        end = x+math.copysign(950,x-r)
        outer_floor = pair(end,elevation(x)-100)
        radius = wall*(.8 if style=="tapered" else 1.)
        roof,lip = pair(x,y,radius=radius),pair(end,y,radius=radius)
        join(cols[x][3],roof,"tower")
        join(cols[x][1],outer_floor,"tower")
        join(outer_floor,lip,"tower")
        join(cols[x][3],lip,"tower")
        join(roof,lip,"tower")
        for u in (roof,lip,outer_floor):
            beam(*u,"tower")
        plate(*( (roof,lip) if end>x else (lip,roof) ),"p16_"+side)

    for i,kind in interfaces(members,plates):
        joints.append(GraphJoint(i,kind,3.5 if kind=="bolted_insulated" else 6.,620.))
    for x,l,alpha in cuts:
        for row in ("upper_chord","lower_chord"):
            for m in members:
                if m.group==row and nodes[m.ni-1].x_mm<=x<nodes[m.nj-1].x_mm:
                    a,b = nodes[m.ni-1],nodes[m.nj-1]
                    f = (x-a.x_mm)/(b.x_mm-a.x_mm)
                    for i,t in ((m.ni,1-f),(m.nj,f)):
                        if t>0:
                            joints.append(GraphJoint(i,"splice",8.*t,850.*t))
    for v in spec.local_reinforcements:
        ids = (v["node_id"],) if "node_id" in v else cols[v["x_mm"]][3]
        for i in ids:
            if not 1<=i<=len(nodes) or v["thickness_mm"]<=0:
                raise ValueError("invalid doubler")
            kg = 2*v.get("width_mm",240)*v.get("height_mm",300)*v["thickness_mm"]*7.85e-6
            joints.append(GraphJoint(i,"doubler",kg,180+20*kg,1+min(.6,v["thickness_mm"]/20)))
    floor = tuple(cols[x][1] for x in xs)
    mids = tuple(i for x in span_centres for i in cols[x][1])
    layout = DeepSpanLayout(rails,xs,floor,mids,floor[0],floor[-1],params,cuts,tuple(webs))
    return StructuralGraph(spec,bridge,tuple(nodes),tuple(members),tuple(plates),tuple(supports),tuple(joints),layout)


def _box(width,bottom,height,gauge,walk,offset=0):
    return box_section(deck_total_width_mm=width,bottom_width_mm=bottom,girder_height_mm=height,
                       rail_gauge_mm=gauge,walkway_to_soffit_mm=walk,obstacle_height_mm=0,
                       center_offset_mm=offset,web_top_width_mm=(bottom+width)/2)


def _chords(**zones):
    return {zone+"."+g:p for zone,p in zones.items() for g in ("upper_chord","lower_chord")}


def _panels(mid,left,right,web="pratt"):
    return {"mid":(mid,web),"left_arm":(left,web),"right_arm":(right,web)}


def _arms(left,right):
    return {"left":((.4,0.),(1.,left)),"right":((.4,0.),(1.,right))}


def _mother():
    # JC4.2.0 centreline: four 1050 bays, two shoulder bays per side,
    # then five inclined bays. The P1 floor and portal are reduced models.
    ramp = 6375*45/53
    reach = 1870+ramp
    fractions = tuple(x/reach for x in (935,1870,*(1870+ramp*i/5 for i in range(1,5))))
    sides = ("left","right")
    return DeepSpanSpec(dual_drive=True,rail_positions_mm=(-2100.,2100.),segment_topology=_panels(4,7,7),
                        arm_lengths_mm=dict.fromkeys(sides,reach),
                        arm_panel_fractions=dict.fromkeys(sides,fractions),
                        arm_profiles=dict.fromkeys(sides,((1870/reach,0.),(1.,ramp*math.tan(math.radians(32))))),
                        horizontal_bracing="bottom_x")


CANONICAL_P1_CASES = {
    "DS_16_MOTHER": (_box(16410,6800,3200,4200,2000),_mother()),
    "DS_24_WIND_CHS": (_box(24000,8500,3800,5800,2200),DeepSpanSpec(
        dual_drive=True,rail_positions_mm=(-2900.,2900.),wheel_count=8,work_wind_pa=310.,park_wind_pa=800.,
        arm_profiles=_arms(2450.,2450.),segment_topology=_panels(4,5,5,"warren"),
        sections={"upper_chord":Profile("CHS",d=114,t=6),"lower_chord":Profile("CHS",d=114,t=6),
                  "guardrail":Profile("CHS",d=48,t=3),"diag_web":Profile("CHS",d=89,t=6),
                  "vertical_web":Profile("CHS",d=60,t=5)},
        portal_style="a_frame",deck_type="steel_grating",horizontal_bracing="bottom_x")),
    "DS_32_STAYED_VAR": (_box(32000,11000,4300,7600,3150,600),DeepSpanSpec(
        dual_drive=True,rail_positions_mm=(-3800.,3800.),wheel_count=8,segment_topology=_panels(4,5,5),
        depth_profile_mm=dict(mid=1900.,shoulder=2300.,tip_left=1550.,tip_right=1450.),
        arm_profiles=_arms(350.,450.),end_towers={"right":"tapered"},deck_type="aluminum_checkered",plate_mm=5.,
        sections={**_chords(mid=Profile("RHS",100,120,6),root=Profile("RHS",125,150,8),
                            outer=Profile("RHS",90,100,5)),"diag_web":Profile("RHS",80,80,5),
                  "tower":Profile("RHS",90,90,6)},
        materials={"tower":"6061-T6","root.upper_chord":"Q460C"},
        stays=tuple(dict(side=side,arm_frac=.8,mast_height_mm=2750.,material="Q460C",
                         profile=Profile("CSOLID",d=32.),mode="tension_only") for side in ("left","right")),
        local_reinforcements=tuple(dict(x_mm=x,thickness_mm=8.) for x in (-3800,3800)),
        horizontal_bracing="bottom_x")),
    "DS_36_BOX_TRUSS": (_box(36000,14000,4400,10500,2850),DeepSpanSpec(
        dual_drive=True,rail_positions_mm=(-5250.,5250.),wheel_count=12,rated_payload_kn=22.,
        segment_topology=_panels(6,7,7),arm_profiles=_arms(2100.,2100.),
        depth_profile_mm=2350.,horizontal_bracing="top_bottom_x",
        sections={**_chords(mid=Profile("BOX",160,220,tw=8,tf=10),
                            root=Profile("BOX",180,250,tw=10,tf=12),
                            outer=Profile("RHS",100,120,6)),
                  "diag_web":Profile("RHS",90,90,6),"vertical_web":Profile("RHS",70,70,5)})),
    "DS_44_MULTIRAIL": (_box(44000,32000,4800,30000,2700),DeepSpanSpec(
        dual_drive=True,rail_positions_mm=(-15000.,0.,15000.),wheel_count=12,segment_topology=_panels(12,5,5),
        arm_profiles=_arms(2250.,2250.),horizontal_bracing="bottom_x",depth_profile_mm=2100.,
        sections={"upper_chord":Profile("RHS",120,150,8),"lower_chord":Profile("RHS",120,150,8),
                  "diag_web":Profile("RHS",80,80,6),"vertical_web":Profile("RHS",70,70,5)}))
}

