"""Section-driven transverse layout. Global Y up, Z along traffic, units mm."""
import math
from dataclasses import replace
import numpy as np
from ...section_geometry_parser import box_section,Contour
from ..p3.semantic_contract import obj
from ..ansys_compiler import require

FLOOR = -2250.


def inferred_section(a):
    w,b,h = (a[k] for k in ("span_mm","bottom_mm","height_mm"))
    # Without surveyed web slopes use a shallow inclined box with a residual cantilever.
    wing = (w-b)/2
    web = a.get("web_top_mm") or b+2*min(wing-300,(h-450)/.69)
    e = box_section(deck_total_width_mm=w,bottom_width_mm=b,girder_height_mm=h,
        rail_gauge_mm=a["gauge_mm"],center_offset_mm=a["offset_mm"],web_top_width_mm=web,
        walkway_to_soffit_mm=-FLOOR,obstacle_height_mm=a["right_barrier_mm"],min_clearance_mm=180)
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


def section_layout(a,envelope=None):
    e = envelope or inferred_section(a)
    sides = {}
    surface = list(segments(e))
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
            rise=min(195,(landing-FLOOR)/n)
            if rise<140:
                continue
            stairs=[(toe+s*pitch*i,toe+s*pitch*(i+1),FLOOR+(i+1)*rise) for i in range(n)]
            if min(underside(surface,x)-y for u,v,y in stairs for x in (u,v))<1950-1.e-6:
                continue
            options.append((abs(stairs[-1][2]-landing)*5+abs((n-1)*pitch-web)+abs(rise-175)*.1,stairs))
        require(options,"no P17 path inside the surveyed underside")
        _,stairs=min(options)
        # Shift the first riser into the flat approach. With a straight web the
        # forward edges then follow the underside at 1950 mm and each tread's
        # back edge is at most one rise deeper.
        for n in range(2,math.floor(run/240)+3):
            rise=(landing-FLOOR)/n
            if not 140<=rise<=195:
                continue
            pitch=max(240,rise*web/root)
            shift=pitch-(2*rise-300)*web/root
            if pitch>270 or shift<0 or shift>pitch or n*pitch-shift>run+120:
                continue
            start=toe-s*shift
            test=[(start+s*pitch*i,start+s*pitch*(i+1),FLOOR+(i+1)*rise) for i in range(n)]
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
        paths.extend(((elbow,FLOOR,x0,y0,stairs),(x0,y0,base,y0,[])))
        platform=deck+obstacle-(800 if obstacle else 400)
        height=platform-y0
        require(1600<=height<=4200,"tower requires a new access design")
        sides[side]=obj(sign=s,edge=edge,toe=elbow,web_toe=toe,deck=deck,tip=tip,barrier=obstacle,
            base_x=base,base_y=y0,platform=platform,height=height,width=1500,
            gap_mm=s*base-face,tiers=math.ceil(height/1250),web_run=web)
    left,right=sides['left']['toe'],sides['right']['toe']
    paths.append((left,FLOOR,right,FLOOR,[]))
    paths.sort(key=lambda r:min(r[0],r[2]))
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
    return obj(rails=rails,paths=paths,sides=sides,surface=surface,
        contours=[c.vertices for c in (*e.contours,*e.obstacles)],concrete=len(e.contours),
        cuts=cuts,detach_towers=separate_towers,brace="bottom_x",stays=[],portal=a.get("portal","vertical"),
        source="supplied" if envelope else "inferred",section_status=e.status)


def underside(lines,x):
    return min(p[1]+(q[1]-p[1])*(x-p[0])/(q[0]-p[0])
               for _,p,q in lines if p[0]-1e-6<=x<=q[0]+1e-6 and q[0]>p[0])

