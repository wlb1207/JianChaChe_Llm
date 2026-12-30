"""Section-driven transverse layout. Global Y up, Z along traffic, units mm."""
import math
from dataclasses import replace
import numpy as np
from ...section_geometry_parser import box_section,Contour
from ..p3.semantic_contract import obj
from ..ansys_compiler import require

from .norm_gates import headroom_gate

FLOOR = -2180.


def floor_datum(fields, envelope=None):
    """Explicit project dimensions take precedence over a parser's default."""
    values = [float(fields[k])*sign for k,sign in
              (("walkway_to_soffit_mm",1),("headroom_mm",1),("floor_mm",-1))
              if fields.get(k) is not None]
    contract = fields.get("norm_contract") or {}
    requested = contract.get("request",{}).get("headroom_mm")
    if requested is not None:
        values.append(float(requested))
    if values:
        require(all(v==values[0] for v in values), "conflicting floor and walkway dimensions")
        height = values[0]
        surveyed = getattr(envelope, "walkway_to_soffit_mm", None)
        if surveyed is not None and surveyed>2200. and surveyed!=height:
            raise ValueError("conflicting over-limit walkway in bridge profile")
    else:
        height = getattr(envelope, "walkway_to_soffit_mm", None)
        if height is None:
            height = -FLOOR
    return headroom_gate(height, fields.get("norm_contract"))


def inferred_section(a):
    w,b,h = (a[k] for k in ("span_mm","bottom_mm","height_mm"))
    # Without surveyed web slopes use a shallow inclined box with a residual cantilever.
    wing = (w-b)/2
    web = a.get("web_top_mm") or b+2*min(wing-300,(h-450)/.69)
    e = box_section(deck_total_width_mm=w,bottom_width_mm=b,girder_height_mm=h,
        rail_gauge_mm=a["gauge_mm"],center_offset_mm=a["offset_mm"],web_top_width_mm=web,
        walkway_to_soffit_mm=floor_datum(a)['walkway_to_soffit_mm'],obstacle_height_mm=a["right_barrier_mm"],min_clearance_mm=180)
    require(e.contours and e.bottom_segments_mm,"invalid inferred section")
    if a["left_barrier_mm"]:
        x = e.contours[0].bounds[0]
        y = h+a["left_barrier_mm"]
        left = Contour("barrier_L",((x,h),(x+100,h),(x+100,y),(x,y)),("",)*4)
        e = replace(e,obstacles=(*e.obstacles,left))
    return e


def segments(e):
    for c in e.contours:
        for i,z in enumerate(c.zones):
            if z in ("web","soffit","wing_soffit"):
                yield z,*sorted((c.vertices[i],c.vertices[(i+1)%len(c.vertices)]))


def divide(a,b,limit):
    return np.linspace(a,b,math.ceil(abs(b-a)/limit)+1).tolist()


def stair_to_flange(l, side, a, floor, datum):
    """Close the entire flight at the fixed tower, moving only the first riser.

    Where the old straight web run is too long for the available rise, the
    unused length becomes part of the continuous main deck. No landing box.
    """
    sign, base = side["sign"], side["base_x"]
    run = sign*(base-side["web_toe"])
    rise_total = floor-datum
    candidates = []
    for n in range(2, math.floor(rise_total/a.rise_min)+1):
        rise = rise_total/n
        available = min(run, min(sign*(base-r) for r in l['rails'])-600.)
        pitch = min(a.pitch_max, available/n)
        if not a.rise_min <= rise <= a.rise_max or not a.pitch_min <= pitch <= a.pitch_max:
            continue
        toe = base-sign*n*pitch
        if min(abs(x-toe) for x in l['rails']) < 540:
            continue
        flight = [(base-sign*(n-j)*pitch, base-sign*(n-j-1)*pitch,
                   datum+(j+1)*rise) for j in range(n)]
        margin = math.inf
        for start, end, top in flight:
            # Include the supported approach before stepping up and the full
            # body swept back over the tread. Beyond the fascia there is no roof.
            x0 = start-sign*(a.body[0]+2*a.fabrication_mm+14)
            low, high = sorted((x0, end+sign*(a.body[0]/2+a.fabrication_mm)))
            for _, (x1,y1), (x2,y2) in l["surface"]:
                if x2 <= x1 or x2 < low or x1 > high:
                    continue
                for x in (max(x1,low), min(x2,high)):
                    roof = y1+(y2-y1)*(x-x1)/(x2-x1)
                    margin = min(margin, roof-top-2-a.fabrication_mm-a.body[1])
        if margin >= 0:
            candidates.append((abs(toe-side["web_toe"]), abs(rise-170.), -margin, flight))
    require(candidates, "no stair solution within rise, pitch and body limits")
    _, _, deficit, flight = min(candidates)
    side["stair_headroom_reserve_mm"] = -deficit
    return flight


# The existing surveyed-grid adapter clones positional defaults via FunctionType.
def section_layout(a,envelope=None,direct_ramp_to_tower=False,tower_width_mm=1500.,boarding_flap=False,
                   floor_mm=None,walkway_to_soffit_mm=None,norm_contract=None):
    """The direct option ends each flight at the tower. Legacy paths keep their landing."""
    a = dict(a)
    for key,value in (("floor_mm",floor_mm),("walkway_to_soffit_mm",walkway_to_soffit_mm),
                      ("norm_contract",norm_contract)):
        if value is not None:
            a[key] = value
    datum_meta = floor_datum(a,envelope)
    datum = datum_meta["floor_mm"]
    direct = a.get("direct_ramp_to_tower",direct_ramp_to_tower)
    width = float(a.get("tower_width_mm",tower_width_mm))
    flap = a.get("boarding_flap",boarding_flap)
    require(isinstance(direct,bool) and isinstance(flap,bool) and 950.<=width<=1500.,
            "invalid tower options")
    e = envelope or inferred_section(a)
    sides = {}
    surface = list(segments(e))
    # Include the underside of every suspended service in each tread's
    # approach sweep. Above-deck barriers do not form a ceiling.
    for obstruction in e.obstacles:
        lo,bottom,hi,top = obstruction.bounds
        if lo<hi and top<max(c.bounds[3] for c in e.contours):
            surface.append(("suspended service",(lo,bottom),(hi,bottom)))
    require(surface and e.bottom_segments_mm and e.soffit_y==0,"missing normalized section")
    rails = np.linspace(-a["gauge_mm"]/2,a["gauge_mm"]/2,int(a["rails"])).tolist()
    require(all(any(lo+135<=x<=hi-135 for lo,hi in e.bottom_segments_mm) for x in rails),
            "support plate outside soffit")
    left,right = min(x for x,y in e.bottom_segments_mm),max(y for x,y in e.bottom_segments_mm)
    paths = []
    for side,s in (("left",-1),("right",1)):
        c = max(e.contours,key=lambda c:s*c.bounds[2 if s>0 else 0])
        edge,deck = c.bounds[2 if s>0 else 0],c.bounds[3]
        toe = left if s<0 else right
        obstacles = [o for o in e.obstacles if s*((o.bounds[0]+o.bounds[2])/2-(left+right)/2)>0]
        obstacle = max([0]+[o.bounds[3]-deck for o in obstacles])
        wing = [(x,y) for z,p,q in surface if z=="wing_soffit" for x,y in (p,q) if s*(x-toe)>=0]
        tip = max((s*x,y) for z,p,q in surface for x,y in (p,q) if s*(x-toe)>=0)[1]
        run = abs(edge-toe)
        web = min([abs(x-toe) for x,y in wing] or [run])
        options=[]
        # Last riser starts at the web / wing break. Hold the landing 1950 mm
        # below the root and allow the soffit to taper upwards toward the tip.
        root=min([y for x,y in wing] or [tip])
        landing=root-1950
        for n in range(2,math.floor(run/240)+1):
            pitch=min(270,max(240,web/(n-1)))
            if n*pitch>run+1.e-6:
                continue
            rise=min(195,(landing-datum)/n)
            if rise<140:
                continue
            stairs=[(toe+s*pitch*i,toe+s*pitch*(i+1),datum+(i+1)*rise) for i in range(n)]
            if min(underside(surface,x)-y for u,v,y in stairs for x in (u,v))<1950-1.e-6:
                continue
            options.append((abs(stairs[-1][2]-landing)*5+abs((n-1)*pitch-web)+abs(rise-175)*.1,stairs))
        require(options,"no P17 path inside the surveyed underside")
        _,stairs=min(options)
        # Shift the first riser into the flat approach. With a straight web the
        # forward edges then follow the underside at 1950 mm and each tread's
        # back edge is at most one rise deeper.
        for n in range(2,math.floor(run/240)+3):
            rise=(landing-datum)/n
            if not 140<=rise<=195:
                continue
            pitch=max(240,rise*web/root)
            shift=pitch-(2*rise-300)*web/root
            if pitch>270 or shift<0 or shift>pitch or n*pitch-shift>run+120:
                continue
            start=toe-s*shift
            test=[(start+s*pitch*i,start+s*pitch*(i+1),datum+(i+1)*rise) for i in range(n)]
            if min(underside(surface,u)-h for u,v,h in test)<1950-.00001:
                continue
            if abs(start-rails[0 if s<0 else -1])<240:
                continue
            stairs=test
            break
        elbow=stairs[0][0]
        x0,y0=stairs[-1][1:]
        face=max([s*edge]+[max(s*x for x,y in o.vertices) for o in obstacles])
        base=s*(face+400)
        if not direct:
            paths.extend(((elbow,datum,x0,y0,stairs),(x0,y0,base,y0,[])))
        platform=deck+obstacle-(800 if obstacle else 400)
        height=platform-y0
        require(1600<=height<=4200,"tower requires a new access design")
        sides[side]=obj(sign=s,edge=edge,toe=elbow,web_toe=toe,deck=deck,tip=tip,barrier=obstacle,
            base_x=base,base_y=y0,platform=platform,height=height,width=width,
            gap_mm=s*base-face,tiers=math.ceil(height/1250),web_run=web)
    left,right=sides['left']['toe'],sides['right']['toe']

    # Shortest feasible module chain. Include both attached end towers.
    lo=sides["left"]["base_x"]-sides["left"]["width"]
    hi=sides["right"]["base_x"]+sides["right"]["width"]
    def plan(offset):
        candidates=[lo]+[x for x in sorted(set(divide(left,right,125)+[left+offset,right-offset]))
                if min(abs(x-r) for r in (left,right,*rails))>=offset and
                all(abs(x-r)>=2100 for r in rails[1:-1])]+[hi]
        reactions=[((rails[i+1] if i+1<len(rails) else 2*hi-r)-
                    (rails[i-1] if i else 2*lo-r))/2 for i,r in enumerate(rails)]
        best={lo:(0.,[lo])}
        for x in candidates[1:]:
            moment=abs(sum(f*max(0,x-r) for r,f in zip(rails,reactions))-(x-lo)**2/2)
            choices=[(cost+1+(12500-x+u)**2/3.e8+moment/2.e8,chain+[x])
                     for u,(cost,chain) in best.items() if 2300<=x-u<=12500]
            if choices:
                best[x]=min(choices)
        return best.get(hi,(None,None))[1]
    cuts=plan(1100) or plan(650)
    separate_towers=not cuts
    if separate_towers:
        lo,hi=sides["left"]["base_x"],sides["right"]["base_x"]
        cuts=plan(1100) or plan(650)
    require(cuts,"no feasible transport partition")
    if direct:
        from types import SimpleNamespace
        access = a.get("access") or SimpleNamespace(
            pitch_min=240.,pitch_max=270.,rise_min=140.,rise_max=195.,
            body=(200.,1800.,500.),fabrication_mm=6.,landing_gap=2040.)
        rails = list(a.get("rail_positions",rails))
        for i,side in enumerate(sides.values()):
            sign = side["sign"]
            arm = a.get("arms",(None,None))[i]
            if arm is not None:
                side["base_x"] = rails[0 if i==0 else -1]+sign*arm
            gap = sign*(side["base_x"]-side["edge"])
            require(gap>=250.,"tower inside bridge")
            floor = underside(surface,side["web_toe"]+sign*side["web_run"])-access.landing_gap
            flight = stair_to_flange(dict(rails=rails,surface=surface),side,access,floor,datum)
            height = a.get("towers",(None,None))[i] or side["platform"]-floor
            require(1950.<=height<=4400.,"tower height")
            side.update(base_y=floor,toe=flight[0][0],height=height,platform=floor+height,
                        tiers=math.ceil(height/1250),gap_mm=gap,boarding_flap=flap)
            paths.append((side["toe"],datum,side["base_x"],floor,flight))
            cuts[0 if i==0 else -1] = side["base_x"]+sign*(0 if separate_towers else width)
        require(max(np.diff(cuts))<=12500.000001,"transport module length")
    paths.append((sides["left"]["toe"],datum,sides["right"]["toe"],datum,[]))
    paths.sort(key=lambda r:min(r[0],r[2]))
    return obj(rails=rails,paths=paths,sides=sides,surface=surface,
        contours=[c.vertices for c in (*e.contours,*e.obstacles)],concrete=len(e.contours),
        cuts=cuts,detach_towers=separate_towers,brace="bottom_x",stays=[],portal=a.get("portal","vertical"),
        source="supplied" if envelope else "inferred",section_status=e.status,
        **({"norm_contract":a["norm_contract"]} if a.get("norm_contract") is not None else {}),
        **datum_meta)


def reference_contours(layout):
    """Partition flush rectangular inserts from a horizontal concrete crown.

    Keep the survey polygon unchanged for clearance calculations. A screen
    above the slab needs no pocket. For an embedded insert replace the shared
    top edge by three pocket edges, preserving both volume and perimeter.
    """
    rings = list(layout["contours"])
    if layout["concrete"]!=1 or len(rings)==1:
        return rings
    outline = [tuple(point) for point in rings[0]]
    top = max(y for x,y in outline)
    inserts = []
    for ring in rings[1:]:
        xs,ys = (sorted(set(coord)) for coord in zip(*ring))
        if len(xs)!=2 or len(ys)!=2 or len(ring)!=4 or ys[1]!=top:
            continue
        lo,hi = xs
        if any(y==v==top and min(x,u)<lo<hi<max(x,u)
               for (x,y),(u,v) in zip(outline,outline[1:]+outline[:1])):
            # Both bottom corners and any intervening soffit break must be
            # above the lower boundary, otherwise this is not a pocket.
            low = max(underside(layout["surface"],x) for x in [lo,hi]+
                      [u for u,v in outline if lo<u<hi and v<top])
            require(ys[0]>low,"obstacle crosses soffit")
            inserts.append((lo,hi,ys[0]))
    if not inserts:
        return rings
    inserts.sort()
    require(all(a[1]<b[0] for a,b in zip(inserts,inserts[1:])), "overlapping crown inserts")
    cut = []
    for (x,y),(u,v) in zip(outline,outline[1:]+outline[:1]):
        cut.append((x,y))
        if y==v==top:
            for lo,hi,bottom in sorted(inserts,reverse=x>u):
                if min(x,u)<lo<hi<max(x,u):
                    start,end = (lo,hi) if x<u else (hi,lo)
                    cut.extend([(start,top),(start,bottom),(end,bottom),(end,top)])
    return [tuple(cut),*rings[1:]]


def underside(lines,x):
    return min(p[1]+(q[1]-p[1])*(x-p[0])/(q[0]-p[0])
               for _,p,q in lines if p[0]-1e-6<=x<=q[0]+1e-6 and q[0]>p[0])

