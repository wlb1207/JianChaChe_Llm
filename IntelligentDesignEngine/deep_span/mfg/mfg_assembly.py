"""Fabrication primitives. A part is one solid. Planes are expressed in world coordinates."""
import math
import numpy as np
from .auto_envelope import divide,FLOOR,floor_datum,section_layout
from .safety_modules import add_safety_modules, add_track
from .norm_gates import flange_gate, guardrail_gate, ladder_gate
from ..p3.semantic_contract import obj
from ..ansys_compiler import require

GROUPS = ("01_Main_Chords","02_Webs_and_Lower_Bracing","03_Portal_and_Bogies",
          "04_Walkway_Deck_and_Ribs","05_Stair_Treads_P17","06_Guardrails_and_Kickplates",
          "07_End_Towers_and_Ladders","08_Splice_Flanges_and_Bolts","09_Joint_Gussets_and_Stays",
          "10_Rail_Track_Ref","11_Bridge_Ref")
TRUSS = (-650,650)
WAIST_Z = 595.  # 30 mm stock bears on the inner truss face at |Z|=610.
LANDING_TOE_Z = 606.


def prism_caps(row, loop=None):
    """Intersect every extrusion generator with the two outward end planes."""
    kind, base, vector, _ = row["shape"]
    require(kind == "prism", "prism required")
    p = np.asarray(base if loop is None else loop, float)
    d = np.asarray(vector, float)
    if "end_planes" not in row:
        return p, p+d
    planes = row["end_planes"]
    require(len(planes) == 2, "two independent end planes required")
    ends = []
    for sign, (anchor, normal) in zip((-1, 1), planes):
        n = np.asarray(normal, float)
        den = n @ d
        require(sign*den > 1e-8 and np.isfinite(den), "parallel or inward end plane")
        ends.append(p + (((np.asarray(anchor)-p) @ n)/den)[:, None]*d)
    require(((ends[1]-ends[0]) @ d > 0).all(), "crossing end cuts")
    return tuple(ends)


def trim_prism(row, planes):
    """Store a true stock section, the cut centreline and both world-space planes.

    A section normal to the axis need not itself be one of the two cut faces.
    The raw profile stays usable for section dimensions and wall recognition.
    """
    require(len(planes) == 2, "two end cuts")
    normalized = []
    for point, normal in planes:
        n = np.asarray(normal, float)
        length = np.linalg.norm(n)
        require(length > 1e-10 and np.isfinite(length) and np.isfinite(point).all(),
                "invalid cut plane")
        normalized.append([np.asarray(point, float).tolist(), (n/length).tolist()])
    row["end_planes"] = normalized
    first, last = prism_caps(row)
    a, b = first.mean(0), last.mean(0)
    _, base, _, holes = row["shape"]
    offset = a-np.mean(base, 0)
    row["shape"] = ["prism", (np.asarray(base)+offset).tolist(), (b-a).tolist(),
                    [(np.asarray(h)+offset).tolist() for h in holes]]
    row["length_mm"] = float(np.linalg.norm(b-a))
    direction = (b-a)/row["length_mm"]
    for label, (point, n) in zip(("a", "b"), normalized):
        row["angle_"+label+"_deg"] = math.degrees(math.acos(min(1., abs(direction @ n))))
    return row


class Shop:
    def __init__(self, *, legacy_v4_0_guard=False):
        self.parts=[]
        # Only a sealed historical survey can request the pre-fit geometry.
        self.legacy_v4_0_guard = legacy_v4_0_guard

    def part(self,g,kind,shape,length,spec,angle=0,joint="weld",mat="Q355B"):
        row = obj(id=f"P{len(self.parts)+1:05}",group=GROUPS[g-1],kind=kind,shape=shape,
                  length_mm=float(length),section=spec,angle_a_deg=angle,angle_b_deg=angle,
                  joint=joint,material=mat)
        self.parts.append(row)
        return row

    def plate(self,g,k,x,y,z,l,h,w,**kw):
        require(min(l,h,w)>0,k)
        return self.part(g,k,["block",[x,y,z],[l,h,w]],max(l,h,w),
                         "PL "+"x".join(f"{v:.4f}" for v in (l,h,w)),**kw)

    def sheet(self,g,k,xy,z,w,**kw):
        return self.part(g,k,["prism",[(x,y,z) for x,y in xy],[0,0,w],[]],
                         max(np.ptp(xy,axis=0).max(),w),f"PL {w:g} contour",**kw)

    def rod(self,g,k,a,d,r,inside=0,**kw):
        return self.part(g,k,["round",a,d,r,inside],np.linalg.norm(d),
                         f"OD{2*r:g} ID{2*inside:g}",**kw)

    def sweep(self,g,k,a,d,u,v,profile="RHS",t=4,*,end_planes=None,web_t=None,**kw):
        a,d,u,v=[np.array(i,dtype=float) for i in (a,d,u,v)]
        length=np.linalg.norm(d)
        require(np.isfinite(length) and length>1.e-8,k+" invalid sweep")
        n=d/length
        w,h=[np.linalg.norm(np.cross(i,n)) for i in (u,v)]
        require(w>0 and h>0,k)
        if profile in ("RHS","BOX","I"):
            require(max(abs(round(w)-w),abs(round(h)-h))<1.e-7,k+" nonstandard stock")
            w,h=round(w),round(h)
        face=np.cross(u,v)
        angle=math.degrees(math.acos(min(1.,abs(face@n)/np.linalg.norm(face))))
        def ring(scale):
            p=u*(.5-scale/w)
            q=v*(.5-scale/h)
            return [a-p-q,a+p-q,a+p+q,a-p+q]
        outer,inner = ring(0),[]
        if profile in ("RHS","BOX"):
            require(0<2*t<min(w,h),k+" invalid wall")
            inner=[ring(t)]
        if profile=="I":
            tw = t if web_t is None else web_t
            require(0<tw<w and 0<2*t<h, "I section dimensions")
            pts=[(-.5,-.5),(.5,-.5),(.5,-.5+t/h),(tw/2/w,-.5+t/h),(tw/2/w,.5-t/h),
                 (.5,.5-t/h),(.5,.5),(-.5,.5),(-.5,.5-t/h),(-tw/2/w,.5-t/h),
                 (-tw/2/w,-.5+t/h),(-.5,-.5+t/h)]
            outer=[a+i*u+j*v for i,j in pts]
        if profile=="CHS":
            require(end_planes is None and abs(w-h)<.001 and angle<.001,"square cut CHS")
            return self.rod(g,k,a,d,w/2,w/2-t,**kw)
        if profile=="BOX":
            for station in np.arange(750,length-10,1500):
                self.part(1,"internal diaphragm",["prism",np.array(inner[0])+station*n,n*8,[]],
                          max(w,h)-2*t,"PL8 diaphragm")
        row = self.part(g,k,["prism",outer,d,inner],length,
                         f"{profile} {w:g}x{h:g}"+(f"x{t}" if profile!="flat" else ""),angle,**kw)
        if profile=="I" and web_t is not None:
            row["section"] = f"I {w:g}x{h:g}x{t:g} web {tw:g}"
        return trim_prism(row, end_planes) if end_planes is not None else row

    def bar(self,g,k,x,y,X,Y,z,h,b,t=0):
        slope=(Y-y)/(X-x)
        return self.sweep(g,k,(x,y,z),(X-x,Y-y,0),(0,h,0),(0,0,b),
                          "RHS" if t else "flat",t)

    def upright(self,g,k,x,y,z,h,b,w,t=0):
        return self.sweep(g,k,(x,y,z),(0,h,0),(b,0,0),(0,0,w),"RHS" if t else "flat",t)


def aluminum_panel(shop,x,X,y,joists):
    """Recessed bolt with dielectric sleeve, washer and full-width isolation strips."""
    joint="M12 insulated"
    holes=[]
    plate=shop.plate(4,"aluminum checker",x,y-16,-510,X-x,16,1020,mat="6061-T6",joint=joint)
    for z in (-465,0,465):
        strips=[]
        for kind,off,t,material in (("steel landing",40,12,"Q355B"),("isolation",28,4,"G10"),
                                    ("alloy adapter",24,8,"6061-T6")):
            p=shop.plate(9,kind,x,y-off,z-30,X-x,t,60,mat=material,joint=joint)
            p["vertical_bores"]=[]
            strips.append(p)
        for lo,hi in zip([x]+joists,joists+[X]):
            if hi-lo<135:
                continue
            u=(lo+hi)/2
            for layer in strips:
                layer["vertical_bores"].append((u,y-41,z,42,8))
            holes.extend([(u,y-41,z,42,8),(u,y-10,z,12,14)])
            for name,off,t,r,ri,material in (
                    ("insulating sleeve",40,30,8,6,"G10"),("insulating washer",10,2,13,6,"G10"),
                    ("M12 socket head",8,8,11,0,"Q355B"),("M12 bolt",54,46,6,0,"Q355B"),
                    ("M12 nut",51,11,11,6,"Q355B")):
                shop.rod(9,name,(u,y-off,z),(0,t,0),r,ri,joint=joint,mat=material)
    require(holes,"unsupported aluminum panel")
    plate["vertical_bores"]=holes


def modules(l):
    for a,y,b,Y,steps in l["paths"]:
        if b<a:
            a,b,y,Y=b,a,Y,y
        cuts=[a]+[v for v in l["cuts"][1:-1] if a<v<b]+[b]
        for u,v in zip(cuts,cuts[1:]):
            yield u,y,v,Y,steps


def rail(shop,g,k,a,y,b,Y,z,w=40,t=3):
    # Transform the real normal section into the vertical end plane before
    # extrusion. The orthogonal projection recovers exactly w x w, even on ramps.
    shop.bar(g,k,a,y,b,Y,z,w*math.hypot(1,(Y-y)/(b-a)),w,t)


def ramp_guards(shop,l,v):
    """Provide a top rail above the tread noses. The upper chord remains
    an intermediate rail. Each flat upright bears on both inclined faces.
    """
    for a,y,b,Y,steps in modules(l):
        if not steps:
            continue
        slope=(Y-y)/(b-a)
        scale=math.hypot(1.,slope)
        surface=l.get("upper_chord_axis_mm",1200.)+v.outer_chord[0]*scale/2.
        rise=max(h-(y+(u-a)*slope) for u,_,h in steps)
        level=max(1420.,surface+90.,1200.+rise)
        def point(x,offset):
            return (x,y+(x-a)*slope+offset)
        for z in TRUSS:
            # Reserve PL4 at each vertical cut. Once the tower is built,
            # finish_guard_joints fits the closures to their actual bearings.
            half=15.*scale
            rail(shop,6,"ramp handrail",*point(a+4,level),*point(b-4,level),z,30)
            for u in (a,b-4):
                shop.sheet(6,"ramp handrail cap",[point(x,h) for x,h in (
                    (u,level-half),(u+4,level-half),(u+4,level+half),(u,level+half))],z-15,30)
            for x in divide(a+180,b-180,1200./scale):
                shop.sheet(6,"ramp guard support",[point(u,h) for u,h in (
                    (x-5,surface),(x+5,surface),(x+5,level-half),(x-5,level-half))],z-15,30)


def stations(a,b,l):
    margin=min(95,(b-a)*.19)
    return divide(a+margin,b-margin,1550)


def truss(shop,l,vh,profile):
    ties=[]
    braced=0
    upper_axis=l.get("upper_chord_axis_mm",1200.)
    for x,y,X,Y,steps in modules(l):
        slope=(Y-y)/(X-x)
        scale=math.hypot(1,slope)
        f=lambda p:y+(p-x)*slope
        a=x+(18 if x in l["cuts"][1:-1] else 0)
        b=X-(18 if X in l["cuts"][1:-1] else 0)
        zone="outer" if steps or b<=l["sides"]["left"]["toe"] or a>=l["sides"]["right"]["toe"] else (
            "root" if any(a<=r<=b for r in l["rails"]) else "mid")
        typ=profile.get(zone,"RHS") if isinstance(profile,dict) else profile
        require(typ in ("CHS","RHS","BOX","I"),"unsupported chord")
        H,B,t=getattr(vh,zone+"_chord")
        depth=vh.sub_depth
        upper=upper_axis-H/2*scale
        lower=-depth+H/2*scale
        positions=stations(a,b,l)
        if zone=="root" and vh.joint_details.portal_cheek_doubler_mm:
            positions=[p for p in positions if min(abs(p-r) for r in l["rails"])>540]
            positions=sorted(set(positions+[r+dx for r in l["rails"] for dx in (-570,570)
                      if a+95<r+dx<b-95 and all(abs(r+dx-p)>380 for p in positions)]))
        tw=vh.web_section[2]
        tie_w,tie_h,tie_t=vh.lower_tie
        for z in TRUSS:
            out=np.sign(z)
            for h,w in ((upper_axis,H),(-depth,H)):
                start=(a,f(a)+h,z)
                vec=(b-a,f(b)-f(a),0)
                u,v=(0,w*scale,0),(0,0,80)
                if typ=="CHS":
                    shop.part(1,zone+" chord",["pipe",start,vec,40,40-t],
                              math.hypot(*vec[:2]),f"CHS 80x{t}",abs(math.degrees(math.atan(slope))))
                    for sign in (-1,1):
                        off=h+sign*(20+w/4)*scale
                        shop.bar(1,"cap",a,f(a)+off,b,f(b)+off,z,(w/2-40)*scale,80)
                else:
                    if typ=="I":
                        u,v=v,u
                    shop.sweep(1,zone+" chord",start,vec,u,v,typ,t)
            for p in positions:
                shop.sweep(2,"vertical web",(p,f(p)+lower,z),(0,upper-lower,0),
                           (50,50*slope,0),(0,0,80),"RHS",tw)
            for p,q in zip(positions,positions[1:]):
                i,j=(p,q) if abs(q)>abs(p) else (q,p)
                sign=1 if i<j else -1
                h=upper-lower
                width=65
                # Solve for the projected footprint after intersecting both
                # parallel chord faces. Cut ends terminate outside the uprights.
                for _ in range(24):
                    u=i+sign*(26+width/2)
                    v=j-sign*(26+width/2)
                    dx,dy=v-u,f(v)-f(u)-h
                    width=50*math.hypot(dx,dy)/h
                require(abs(dx)>50,"truss bay too short")
                shop.sweep(2,"gravity diagonal",(u,f(u)+upper,z),(dx,dy,0),
                           (width,width*slope,0),(0,0,80),"RHS",tw)
                for pos,level,direction,inward in ((i,upper,sign,-1),(j,lower,-sign,1)):
                    # One per diagonal end. Flush across the common 80 mm faces.
                    # Share the upright width between gussets on a converging bay.
                    start,end=pos,pos+direction*min(200,abs(q-p)/2-1)
                    pts=[(k,f(k)+level+inward*d) for k,d in
                         ((start,-65*scale),(end,-65*scale),(end,95),(start,165))]
                    # Keep web gussets clear of the continuous cheek doubler.
                    if level==upper and vh.joint_details.portal_cheek_doubler_mm and any(
                            min(start,end)-vh.joint_details.length_mm/2<r<max(start,end)+vh.joint_details.length_mm/2 for r in l["rails"]):
                        pts=[(k,f(k)+level+inward*d) for k,d in
                             ((start,0),(end,0),(end,95),(start,165))]
                    shop.sheet(9,"node gusset",pts,z+(40 if z>0 else -46),6)
        for p in positions:
            shop.sweep(2,"lower tie",(p,f(p)-depth,-610),(0,0,1220),(tie_w/scale,tie_w*slope/scale,0),(-tie_h*slope/scale,tie_h/scale,0),"RHS",tie_t)
            ties.append(p)
        for p,q in zip(positions,positions[1:]):
            if braced<vh.joint_details.sway_frame_bays:
                braced+=1
                for sign in (-1,1):
                    offset=40+100*scale+(5 if sign==1 else 15)
                    v=530 if sign>0 else -560
                    shop.sweep(2,"sway X",(p,f(p)-offset,v),(q-p,f(q)-f(p),-2*v),
                               (48,48*slope,0),(0,10,0),"flat",0)
                    if sign<0:
                        for u,z in ((p,v),(q,-v)):
                            shop.bar(2,"sway seat",u-24,f(u-24)-offset+10,u+24,f(u+24)-offset+10,z,10,26)
            if vh.bottom_bays=="odd_ramps" and (not steps or positions.index(p)%2==0):
                continue
            if vh.bottom_bays=="staggered" and (not steps or positions.index(p)%2):
                continue
            if vh.bottom_bays=="landing" and (steps or zone!="outer"):
                continue
            if vh.bottom_bays=="ramps" and zone!="outer":
                continue
            if vh.bottom_bays=="portal" and zone!="root":
                continue
            if vh.bottom_bays=="alternate" and positions.index(p)%2:
                continue
            # Flat straps above/below tie faces, seated on the bottom system.
            # Keep the upper surface free for the optional tray.
            for sign in (-1,1):
                offset=depth+tie_h/2*scale+(3 if sign==1 else 9)
                v=560 if sign>0 else -595
                shop.sweep(2,"bottom X",(p,f(p)-offset,v),(q-p,f(q)-f(p),-2*v),
                           (48,48*slope,0),(0,6,0),"flat",0)
                if sign<0:
                    for u,z in ((p,v),(q,-v)):
                        shop.bar(2,"brace seat",u-24,f(u-24)-depth-tie_h/2*scale-3,u+24,f(u+24)-depth-tie_h/2*scale-3,z,6,26)


def splice(shop,l,vh,*,grating_lug=True):
    datum = l.get("floor_mm",FLOOR)
    height = max(160.,vh.root_chord[0],vh.mid_chord[0])
    for x in l["cuts"][1:-1]:
        for z in TRUSS:
            for h in (l.get("upper_chord_axis_mm",1200.),-vh.sub_depth):
                y=datum+h
                holes=[(y+v,z+w) for v in (-36,36) for w in (-68,68)]
                for sign in (-1,1):
                    p=shop.plate(8,"matched flange",x-9+sign*9,y-height/2,z-102,18,height,204,joint="M20")
                    p["bores"]=[(x-20,a,b,40,11) for a,b in holes]
                    flange_gate(p)
                    for out in (-1,1):
                        xx=x+sign*18
                        # triangular XZ rib, one edge welded to chord, one to flange
                        rib=min(62,92-vh.lower_tie[0]/2) if h<0 else 62
                        pts=[(xx,y-4,z+out*40),(xx+sign*rib,y-4,z+out*40),(xx,y-4,z+out*82)]
                        shop.part(8,"flange rib",["prism",pts,(0,8,0),[]],rib,"PL8")
                for yy,zz in holes:
                    shop.rod(8,"M20 shank",(x-31,yy,zz),(72,0,0),10,joint="M20")
                    for start,w,k in ((-31,13,"bolt head"),(18,18,"hex nut")):
                        pts=[(x+start,yy+17*math.cos(i*math.pi/3),zz+17*math.sin(i*math.pi/3)) for i in range(6)]
                        p=shop.part(8,k,["prism",pts,(w,0,0),[]],w,"M20 AF30",joint="M20")
                        p["bores"]=[(x-40,yy,zz,90,10)]
            # Detachable clamped splice couplers on the inside faces.
            # Legacy M10 lugs bear against the inner face of the 30 mm rail.
            lug_z = WAIST_Z - 30.
            couplers = [(400,lug_z),(800,lug_z),(-60,578),(-60,510),(60,539)]
            for dy,offset in couplers+([(-55,400)] if grating_lug else []):
                zz=np.sign(z)*offset
                yy=datum+dy
                for dx in (-6,0):
                    p=shop.plate(8,"coupler lug",x+dx,yy-15,zz-15,6,30,30,joint="M10")
                    p["bores"]=[(x-12,yy,zz,24,5.5)]
                shop.rod(8,"coupler bolt",(x-15,yy,zz),(30,0,0),5,joint="M10")
                for dx in (-14,6):
                    shop.rod(8,"coupler nut",(x+dx,yy,zz),(8,0,0),9,5,joint="M10")


def grate(shop,g,kind,x,X,y,z,Z):
    """Open perimeter grating with a 40 mm maximum bearing bar pitch."""
    for edge in (z,Z-5):
        shop.plate(g,kind+" edge",x,y-40,edge,X-x,40,5)
    for u in (x,X-5):
        shop.plate(g,kind+" end",u,y-40,z+5,5,40,Z-z-10)
    for u in divide(z+5,Z-5,40)[1:-1]:
        shop.plate(g,kind+" bearing",x+5,y-40,u-1.5,X-x-10,34,3)
    for u in divide(x+5,X-5,110)[1:-1]:
        shop.plate(g,kind+" cross",u-3,y-6,z+5,6,6,Z-z-10)


def deck(shop,l,deck_type):
    for a,y,b,Y,steps in modules(l):
        s=(Y-y)/(b-a)
        scale=math.hypot(1,s)
        f=lambda p:y+s*(p-a)
        lo=a+(18 if a in l["cuts"][1:-1] else 0)
        hi=b-(18 if b in l["cuts"][1:-1] else 0)
        margin=min(95,(hi-lo)*.19)
        stations=[np.mean(p["shape"][1],axis=0)[0] for p in shop.parts if p["kind"]=="vertical web"
                  and p["shape"][1][0][2]<0 and lo<=np.mean(p["shape"][1],axis=0)[0]<=hi]
        # Every primary floor beam ends on both inner vertical web faces.
        beam_top=40+40*scale
        for u in stations:
            shop.sweep(4,"floor joist",(u,f(u)-beam_top-30*scale,-610),(0,0,1220),
                       (50/scale,50*s/scale,0),(-60*s/scale,60/scale,0),"RHS",4)
        if steps:
            for u,v,top in steps:
                sign=math.copysign(1,v-u)
                x=u+5*sign
                pts=[(u,f(u)),(x,f(u)),(x,top-5),(v,top-5),(v,top),(u,top)]
                shop.sheet(5,"P17 folded tread",pts,-520,1040)
                for z in (-475,475):
                    shop.sheet(5,"P17 seat",[(x,f(x)-40),(v,top-40),(v,top-5),(x,top-5)],z-4,8)
                for x in (u+30*sign,u+60*sign):
                    shop.plate(5,"traction bead",x-4,top,-515,8,2,1030)
        else:
            xs=divide(a,b,1640)
            for x,X in zip(xs,xs[1:]):
                if deck_type=="aluminum_checkered":
                    aluminum_panel(shop,x,X,y,[j for j in stations if x<j<X])
                elif deck_type=="checkered":
                    shop.plate(4,"checker",x,y-6,-520,X-x,6,1040)
                    for z in (-475,0,475):
                        shop.plate(4,"checker rib",x,y-40,z-10,X-x,34,20)
                else:
                    grate(shop,4,"grating",x,X,y,-520,520)
            for u in divide(a+40,b-40,500):
                shop.sweep(4,"grating bearer",(u,y-60,-455),(0,0,910),(30,0,0),(0,40,0),"RHS",3)
        for sign in (-1,1):
            for z,width in ((sign*475,40),(sign*548,30)):
                shop.bar(4,"edge stringer" if width==30 else "P17 stringer" if steps else "deck stringer",
                         a,y-40-20*scale,b,Y-40-20*scale,z,40*scale,width,3)
            for h in (400,800):
                rail(shop,6,"waist rail",a,y+h,b,Y+h,sign*WAIST_Z,30)
            for u,v,top in steps or [(a,b,y)]:
                # The skirt continues down onto the stringer at every riser.
                shop.sheet(6,"toe board",[(u,f(u)-40),(v,f(v)-40),(v,top+150),(u,top+150)],
                           520 if sign==1 else -524,4)
            for u in stations:
                shop.bar(6,"toe cleat",u-15,f(u-15)-20,u+15,f(u+15)-20,sign*543,40,38)


def bogies(shop,l,vh):
    for x in l["rails"]:
        add_track(shop,x)
        W,H,T=vh.portal_header
        # Preserve 1800 mm passage below the yaw bearing at the 2180 datum.
        H=min(H,-l.get("floor_mm",FLOOR)-1800.-285.)
        require(H>2*T,"insufficient vertical space for the portal and walking clearance")
        bottom=-285.-H
        shop.sweep(3,f"H{W} header",(x,bottom+H/2,-1040),(0,0,2080),(W,0,0),(0,H,0),"I",T)
        for z in (*TRUSS,-845,845,-440,440):
            for sign in (-1,1):
                shop.plate(3,"header rib",x+(T/2 if sign>0 else -W/2),bottom+T,z-4,(W-T)/2,H-2*T,8)
        for sign in (-1,1):
            z=sign*650
            base=(l.get("floor_mm",FLOOR)+l.get("upper_chord_axis_mm",1200.)+
                  vh.root_chord[0]/2+vh.joint_details.portal_cheek_doubler_mm)
            w,_,t=vh.portal_leg
            inner=z-sign*40.0
            if l["portal"]=="a_frame":
                # Full-width seat under the H flange. The two horizontal mitres
                # are wider than the normal RHS, so neither can bear on H160 alone.
                require(not vh.joint_details.portal_cheek_doubler_mm,"splayed feet require separate collars")
                seat=16
                leg_h=bottom-seat-base
                head=max(70,math.ceil(w*.61))
                foot=head+320
                slope=(foot-head)/leg_h
                scale=math.hypot(1,slope)
                half=max(150,math.ceil(head+w*scale/2+8))
                require(w*scale<2*head,"leg mitre overlap")
                shop.plate(3,"A header seat",x-half,bottom-seat,z-40,2*half,seat,80)
                for side in (-1,1):
                    shop.sweep(3,"portal leg",(x+side*foot,base,z),(-side*320,leg_h,0),
                               (w*scale,0,0),(0,0,80),"RHS",t)
                    # 12 mm normal plate thickness, sheared to follow the leg face.
                    top=x+side*(head-seat*slope)-6*scale
                    pts=[(top,bottom,inner),(top,bottom,sign*440),(top+side*350*slope,bottom-350,inner)]
                    shop.part(3,"knee",["prism",pts,(12*scale,0,0),[]],350*scale,"PL12 inclined YZ")
            else:
                leg_h=bottom-base
                shop.sweep(3,"portal leg",(x,base,z),(0,leg_h,0),
                           (w,0,0),(0,0,80.0),"RHS",t)
                pts=[(x-6,bottom,inner),(x-6,bottom,sign*440),(x-6,bottom-350,inner)]
                shop.part(3,"knee",["prism",pts,(12,0,0),[]],350,"PL12 YZ")
        for z in (-845,845):
            shop.plate(3,"equalizer cradle",x-141,-251,z-184,282,16,368)
            shop.rod(3,"yaw pivot",(x,-285,z),(0,34,0),24,joint="pin")
            shop.rod(3,"thrust collar",(x,-285,z),(0,10,0),59,24,joint="bearing")
            shop.rod(3,"pivot housing",(x,-275,z),(0,24,0),45,24,joint="bearing")
            for sign in (-1,1):
                xc=x+sign*125
                shop.plate(3,"truck cheek",xc-10,-235,z-180,20,178,360)
                for station in (z-94,z+94):
                    wheel=x+sign*27
                    shop.rod(3,"machined wheel",(wheel-15,-144,station),(30,0,0),62,joint="axle")
                    for edge in (-20,15):
                        shop.rod(3,"wheel flange",(wheel+edge,-144,station),(5,0,0),70,joint="axle")
                    shop.rod(3,"axle",(x+sign*47,-144,station),(sign*38,0,0),16,joint="pin")
                    shop.plate(3,"bearing block",x+(85 if sign>0 else -115),-179,station-33,30,70,66,joint="fit")
                shop.rod(3,"guide roller",(x+sign*21,-174,z),(0,68,0),17,joint="pin")
                shop.rod(3,"guide pin",(x+sign*21,-184,z),(0,10,0),8,joint="pin")
                shop.plate(3,"guide clevis",x+(10 if sign>0 else -115),-192,z-16,105,8,32)
        add_safety_modules(shop,x)


def _boarding_flap(shop, side, level):
    """Deployed inward flap with a shared pintle and two interlocked link chains.

    Local u increases away from the bridge. A positive survey gap always
    remains at the tip. This is the deployed configuration only.
    """
    sign,base = side["sign"],side["base_x"]
    X = lambda u: base+sign*u
    reach = min(320.,side["gap_mm"]-80.)
    require(reach>=150., "insufficient room for boarding flap")
    shop.plate(7,"boarding flap",min(X(-reach),X(-24)),level-16,-560,reach-24,16,1120,
               joint="hinge")
    shop.rod(7,"flap hinge pin",(X(-12),level-12,-525),(0,0,1050),6,joint="hinge")
    for j in range(7):
        z = -525+150*j
        kind = "flap hinge knuckle" if j%2 else "fixed hinge knuckle"
        shop.rod(7,kind,(X(-12),level-12,z),(0,0,150),12,6,joint="hinge")
    # The clear length of each 40 x 18 link is 32 mm. Alternating flat
    # rings touch on their inside end faces with 3 mm lateral clearance.
    count,pitch = 21,32.
    length = 40.+pitch*(count-1)
    du = 18.-(-reach+36.)
    dy = math.sqrt(length**2-du**2)
    tangent = np.array([sign*du,dy,0.])/length
    normal = np.array([-sign*dy,du,0.])/length
    across = np.array([0.,0.,1.])
    for edge in (-1,1):
        a = np.array([X(-reach+36.),level+30.,edge*530.])
        b = a+length*tangent
        p,q = (a+i*11.*normal for i in (-1,1))
        shop.sheet(7,"flap chain lug",[p[:2],q[:2],(q[0],level),(p[0],level)],
                   a[2]-8.,16.,joint="weld")
        p,q = (b+i*11.*normal for i in (-1,1))
        shop.sheet(7,"post chain lug",[p[:2],q[:2],(X(40),b[1]+36.),(X(40),b[1])],
                   520 if edge>0 else -590,70.,joint="weld")
        for j in range(count):
            u,v = (normal,across) if j%2==0 else (across,normal)
            center = a+(20.+j*pitch)*tangent
            link = shop.sweep(7,"boarding chain",center-2.*v,4.*v,40.*tangent,18.*u,
                              "RHS",4,joint="chain link")
            link.update(link_index=j,link_count=count)


def tower_stations(width):
    """Keep the ladder, hoop, hinge and open leaf inside the same tower envelope."""
    require(950<=width<=1500,"tower width")
    # Retain the stock hatch and reach where possible. The short platform
    # takes a shorter swinging leaf and moves the ladder towards the rear.
    reduction = (1500-width)/550
    gate = round(530-260*reduction,6)
    ladder = round(width-310+110*reduction,6)
    # At 950 mm, the open stile ends at u=885 (5 clear of the rear return)
    # and the inside of the bars is at z=-320 (5 clear of the ladder).
    return dict(gate=gate,ladder=ladder,hoop=max(ladder-230,gate+420),
                pin=round(-413+78*reduction,6),latch=round(426-146*reduction,6),
                entry=min(280,gate-80),climb=ladder-250+65*reduction,
                turn=min(430,ladder-410))


def finish_guard_joints(parts, side):
    """Fit the installed guards to the actual flange and tower faces, in mm.

    The flight owns the low return. The tower owns the upper closure, so no
    welded part straddles the removable splice. Preserve all occurrence IDs.
    """
    s, base, toe = side["sign"], side["base_x"], side["toe"]
    H = side["base_y"] + side["height"]
    flanges = [p for p in parts if p.get("cap_level") == "upper" and
               p["kind"] == "bolted splice flange" and p["flange_side"] == s]
    low = [p for p in flanges if abs(p["flange_station_mm"]-toe) < 1.e-6]
    high = [p for p in flanges if p["tower_interface"] and
            abs(p["flange_station_mm"] + s*p.get("tower_pad_mm", 0.) - base) < 1.e-6]
    require(len(low) == len(high) == 2, "missing ramp guard flange seats")
    split = high[0]["flange_station_mm"]
    posts = [np.vstack(prism_caps(p)) for p in parts if p["kind"] == "tower post"]
    bearings = [(p.min(axis=0),p.max(axis=0)) for p in posts]
    for row in parts:
        kind = row["kind"]
        if kind == "ramp handrail":
            _, loop, d, holes = row["shape"]
            a = np.asarray(loop, float).mean(0)
            if abs(a[0] + (d[0] if s > 0 else 0) - (split - 4*s)) > 1.e-6:
                continue
            # Extend only to the joint plane. The tube keeps its 30x30
            # normal section, original slope and vertical miter faces.
            extra = np.asarray(d, float) * (4. / d[0])
            if s < 0:
                loop = (np.asarray(loop) - extra).tolist()
                holes = [(np.asarray(h) - extra).tolist() for h in holes]
            d = np.asarray(d) + extra
            row.update(shape=["prism", loop, d.tolist(), holes], length_mm=float(np.linalg.norm(d)))
        elif kind == "ramp handrail cap":
            _, loop, d, _ = row["shape"]
            a, b, c, e = loop
            z = a[2]
            if abs((a if s > 0 else b)[0] - toe) < 1.e-6:
                # Close the lower elbow down onto the top of its own flange.
                plate, = [p for p in low for _,origin,size in [p["shape"]]
                          if origin[0] <= a[0]+1.e-6 and origin[0]+size[0] >= b[0]-1.e-6
                          and origin[2] <= z and origin[2]+size[2] >= z+d[2]]
                bottom = plate["shape"][1][1] + plate["shape"][2][1]
                require(bottom <= min(a[1], b[1]), "elbow return intersects flange")
                outline = [(a[0], bottom), (b[0], bottom), c[:2], e[:2]]
            elif abs((b if s > 0 else a)[0] - split) < 1.e-6:
                # Flat return from the end of the miter to the post face.
                bottom, top = (b[1], c[1]) if s > 0 else (a[1], e[1])
                faces = [float((lo if s > 0 else hi)[0]) for lo,hi in bearings
                         if lo[1] <= bottom and top <= hi[1] and lo[2] <= z and z+d[2] <= hi[2]
                         and 0 < s*((lo if s > 0 else hi)[0]-split) < side["width"]/2]
                require(len(faces) == 1, "missing or ambiguous landing post face")
                face, = faces
                x0, x1 = sorted((split, face))
                require(bottom > max(p["shape"][1][1]+p["shape"][2][1] for p in high),
                        "landing return intersects flange")
                outline = [(x0, bottom), (x1, bottom), (x1, top), (x0, top)]
            else:
                continue
            fitted = Shop().sheet(6, kind, outline, z, d[2])
            row.update(shape=fitted["shape"], length_mm=fitted["length_mm"])
        elif kind in ("hatch guard", "hatch cap"):
            if kind == "hatch cap" and row["shape"][0] != "block":
                continue  # already fitted at the opposite tower
            x = (np.mean(row["shape"][1], axis=0)[0] if kind == "hatch guard"
                 else row["shape"][1][0] + 20.)
            u = s*(x-base)
            if not 0 < u < side["width"]:
                continue
            # Cut the upright at the top rail centreline. A matching 45°
            # closure lies entirely below the top surface. The full vertical
            # tube wall still supports the rail, including its top 3 mm lip.
            toward = s if u < side["width"]/2 else -s
            if kind == "hatch guard":
                trim_prism(row, [((x,H+8,0), (0,-1,0)), ((x,H+1180,0), (-toward,1,0))])
            else:
                near, far = x+20*toward, x-20*toward
                z = row["shape"][1][2]
                cap = Shop().sheet(7, kind, [(near,H+1200), (far,H+1200), (far,H+1160)], z, 40)
                row.update(shape=cap["shape"], length_mm=40., section="PL40 triangular 45deg")


def tower(shop,side,vh):
    s,x,y,h,w,n=[side[k] for k in ("sign","base_x","base_y","height","width","tiers")]
    H=y+h
    X=lambda u:x+s*u
    def plate(k,u,v,z,l,d,b,**kw):
        return shop.plate(7,k,min(X(u),X(u+l)),v,z,l,d,b,**kw)
    def tube(k,u,v,z,length,width=40):
        return shop.bar(7,k,X(u),v,X(u+length),v,z,width,width,3)
    def cross(k,u,v,z,Z,width=40,height=40):
        return shop.sweep(7,k,(X(u),v,z),(0,0,Z-z),(width,0,0),(0,height,0),"RHS",3)
    def pole(k,u,v,z,length,b=40):
        return shop.upright(7,k,X(u),v,z,length,b,b,vh.tower_post[2] if b>40 else 3)
    def panel(k,u,U,z,Z,v):
        grate(shop,7,k,min(X(u),X(U)),max(X(u),X(U)),v,z,Z)
    seated = bool(side.get("flange_seat"))
    if seated:
        # The sill top and every transverse bearer share the grating datum.
        # Only the closed end shoe descends locally to receive the ramp flange.
        drop = side["sill_drop_mm"]
        def frame(row, a, b):
            row["fea_axis"] = [[float(X(u)),float(v),float(z0)] for u,v,z0 in (a,b)]
            return row
        for z in TRUSS:
            frame(shop.bar(7,"base sill",X(8),y-90,X(w-8),y-90,z,100,80,5),
                  (8,y-90,z),(w-8,y-90,z))
            for u in (0,w-8):
                plate("sill end cap",u,y-140,z-40,8,100,80)
            bottom = y-drop-120
            frame(pole("sill end shoe",60,bottom,z,y-140-bottom,80),
                  (60,side["lower_joint_y"],z),(60,y-90,z))
            plate("shoe end cap",20,bottom-10,z-40,80,10,80)
            shop.sheet(7,"sill knee",[(X(100),bottom),(X(100),y-140),
                       (X(360),y-140)],z-5,10)
            for u in (60,w-40):
                frame(pole("tower post",u,y-40,z,h+32,80),
                      (u,y-90,z),(u,H-70,z))
                plate("P16 cap",u-40,H-8,z-40,80,8,80)
            for j in range(n):
                bot = y+j*h/n
                top = y+(j+1)*h/n-(40 if j==n-1 else 0)
                frame(shop.bar(7,"ring rail",X(100),top-30,X(w-80),top-30,z,60,60,4),
                      (60,top-30,z),(w-40,top-30,z))
                # Two 40 mm webs share an 80 mm post, with real 20 mm offsets.
                for face in (-1,1):
                    a,b = (100,w-80) if face>0 else (w-80,100)
                    za = z+face*20
                    v,V = bot+70,top-130
                    slope = (V-v)/(b-a)
                    row = shop.bar(7,"tier diagonal",X(a),v,X(b),V,za,
                                   40*math.hypot(1,slope),40,3)
                    r,t0 = a-40*face,b+40*face
                    frame(row,(r,v+(r-a)*slope,za),(t0,V+(t0-b)*slope,za))
                    row["post_offset_mm"] = face*20
        for u in (30,w/3,2*w/3,w-40):
            tag = "base tie" if u in (30,w-40) else "landing bearer"
            frame(cross(tag,u,y-90,-610,610,60,100),(u,y-90,-650),(u,y-90,650))
        for j in range(1,n+1):
            v = y+j*h/n-(70 if j==n else 30)
            if j<n and side["clash_clear"] and min(abs(v-y-t) for t in (400,800,1200))<55:
                v -= 110
            for u in ((60,w-40) if j==n else (w-40,)):
                frame(cross("ring tie",u,v,-610,610,60,60),(u,v,-650),(u,v,650))
        panel("landing grate",0,w,-610,610,y)
    else:
        for z in TRUSS:
            shop.bar(7,"base sill",X(0),y-vh.sub_depth,X(w),y-vh.sub_depth,z,100,80,5)
            for u in (40,w-40):
                pole("tower post",u,y-vh.sub_depth+50,z,h+vh.sub_depth-90,80)
            for j in range(n):
                bottom=y+j*h/n
                top=y+(j+1)*h/n-(40 if j==n-1 else 0)
                shop.bar(7,"ring rail",X(80),top-30,X(w-80),top-30,z,60,60,4)
                # Outside and inside brace faces have distinct Z offsets.
                for face in (-1,1):
                    a,b=(80,w-80) if face>0 else (w-80,80)
                    dh=top-60-bottom
                    proj=50
                    for _ in range(16):
                        proj=40*math.hypot(dh-proj,b-a)/abs(b-a)
                    shop.bar(7,"tier diagonal",X(a),bottom+proj/2,X(b),top-60-proj/2,
                             z+20*face,proj,40,3)
            shop.bar(7,"landing rail",X(80),y-70,X(w-80),y-70,z,60,60,4)
        for u in (40,w-40):
            cross("base tie",u,y-vh.sub_depth,-610,610,60,60)
            for j in range(1,n+1):
                if u==40 and j<n:
                    continue
                if j*h/n<=1200 and j<n:
                    cross("ring tie",w-20,y+j*h/n-30,-570,570,40,60)
                    continue
                cross("ring tie",u,y+j*h/n-(70 if j==n else 30),-610,610,60,60)
        panel("landing grate",0,w,-610,610,y)
        for u in (40,w/3,2*w/3,w-40):
            cross("landing bearer",u,y-70,-610,610,60,60)
    stations = tower_stations(w)
    gate,ladder = stations["gate"],stations["ladder"]
    pin,latch = stations["pin"],stations["latch"]
    aperture = gate+30
    for u,U,z,Z in ((0,aperture,-610,610),(aperture,w-100,-610,-425),
                    (aperture,w-100,425,610),(w-100,w,-610,610)):
        panel("P16 grate",u,U,z,Z,H)
    if seated:
        # Add a full grating crossbar below each transverse P16 kick plate.
        for u in (60,w-40):
            plate("P16 grate cross",u-4,H-6,-605,8,6,1210)
    reach = 620 if seated else 610
    trim = cross("hatch trim",gate,H-70,-reach,reach,60,60)
    if seated:
        frame(trim,(gate,H-70,-650),(gate,H-70,650))
    for z in (-455,455):
        trim = shop.bar(7,"hatch trim",X(aperture),H-70,X(w-70),H-70,z,60,60,4)
        if seated:
            frame(trim,(gate,H-70,z),(w-40,H-70,z))
    if seated:
        # The tower posts are the terminal guard posts. The two waist rails
        # continue directly to the rear return without a separate door post.
        for sign in (-1,1):
            for off in (400,800):
                row = tube("landing rail",0,y+off,sign*WAIST_Z,w-60,30)
                trim_prism(row,[((x,y+off,sign*WAIST_Z),-s*np.array(side["waist_miter"])),
                                 ((X(w-60),y+off,sign*WAIST_Z),(s,0,0))])
            # Terminate at the inboard door-post face, 59 mm beyond the M20
            # shank tip. A welded PL8 return bridges the 35 mm lateral offset.
            plate("landing rail seat",92,y+1170,535 if sign>0 else -610,8,60,75)
            tube("landing rail",100,y+1200,sign*555,w-160)
            # A 4 mm end return covers the complete ramp skirt thickness.
            plate("landing toe return",0,y,520 if sign>0 else -610,4,150,90)
            plate("landing toe",4,y,LANDING_TOE_Z if sign>0 else -610,w-8,150,4)
        for off in (400,800,1200):
            cross("landing return",w-40,y+off,-610,610)
        plate("landing toe",w-4,y,-610,4,150,1220)
    for level,k in ([(H,"P16")] if seated else [(y,"landing"),(H,"P16")]):
        front = 60 if seated else 20
        rear = w-40 if seated else w-20
        for sign in (-1,1):
            z=sign*590
            for u in (front,rear):
                if seated:
                    plate("P16 post foot",u-20,level,z-20,40,8,40)
                    post = pole(k+" post",u,level+8,z,1192)
                    plate("P16 post cap",u-20,level+1200,z-20,40,6,40)
                    frame(post,(u,level-70,z),(u,level+1200,z))
                else:
                    pole(k+" post",u,level,z,1200)
            for off in (400,800,1180):
                bar = tube(k+" rail",front+20,level+off,z,rear-front-40)
                if seated:
                    frame(bar,(front,level+off,z),(rear,level+off,z))
            plate(k+" toe",front+20,level,sign*600-2,rear-front-40,150,4)
        for u in ((front,rear) if k=="P16" and not side.get("boarding_flap") else (rear,)):
            for off in (400,800,1180):
                ret = cross(k+" return",u,level+off,-570,570)
                if seated:
                    frame(ret,(u,level+off,-590),(u,level+off,590))
            if seated and u==rear:
                # The rear post feet stay fully supported on the original deck.
                plate(k+" toe",w-4,level,-610,4,150,1220)
                for z in (-610,606):
                    plate(k+" toe",w-20,level,z,16,150,4)
            else:
                plate(k+" toe",u-2,level,-570,4,150,1140)
    if side.get("boarding_flap"):
        _boarding_flap(shop,side,H)
    # Uprights rise through the clear deck aperture. Positive rear stand-off.
    for z in (-295,295):
        if seated:
            pole("ladder stile",ladder,y+10,z,h+1150)
            plate("ladder foot",ladder-40,y,z-40,80,10,80)
            cross("ladder top tie",ladder,H+1180,*sorted((np.sign(z)*275,np.sign(z)*430)))
            plate("ladder tie cap",ladder-20,H+1160,269 if z>0 else -275,40,40,6)
        else:
            pole("ladder stile",ladder,y,z,h+1180)
            plate("ladder foot",ladder-30,y,z-35,10,60,70)
        plate("ladder fixing",ladder+20,H-90,z-15,w-90-ladder,32,30)
    pitches = math.ceil(h/300)
    pitch = h/pitches
    cage = h>2250.
    ladder_gate(550., pitch, h, cage_start_mm=2100. if cage else None,
                cage_diameter_mm=744. if cage else None)
    for j in range(1,pitches):
        shop.rod(7,"ladder rung",(X(ladder),y+j*pitch,-275),(0,0,550),12.5)
    for z in (-450,450):
        for u in (gate,w-90):
            if seated:
                plate("hatch foot",gate-80 if u==gate else w-120,H,z-20,
                      110 if u==gate else 60,8,40)
                # Both stock pieces are trimmed at the installed rail joint below.
                pole("hatch guard",u,H+8,z,1192)
                plate("hatch cap",u-20,H+1200,z-20,40,6,40)
            else:
                pole("hatch guard",u,H,z,1200)
        for off in (400,800,1180):
            tube("hatch rail",gate+20,H+off,z,w-130-gate)
        plate("hatch toe",gate+20,H+(8 if seated else 0),z-2,w-130-gate,150,4)
    # The complete leaf swings about the measured barrel. The top rail
    # passes above the ladder ties when the entrance is open.
    plate("gate hinge stile",gate-15,H+10,pin+18,30,1265,8)
    plate("gate latch stile",gate-15,H+10,latch-8,30,1265,8)
    for off in (400,800,1260):
        cross("hatch safety bar",gate,H+off,pin+26,latch-8,30,30)
    plate("gate toe",gate-2,H+10,pin+26,4,100,latch-pin-34)
    shop.rod(7,"gate pin",(X(gate),H+900,pin),(0,150,0),8,joint="hinge")
    shop.rod(7,"spring hinge",(X(gate),H+950,pin),(0,60,0),17,8,joint="torsion spring")
    if seated:
        plate("hinge leaf",gate-15,H+951,pin+17,30,58,1,joint="hinge")
    else:
        plate("hinge leaf",gate-12,H+951,pin+17,24,58,1,joint="hinge")
    plate("gate latch",gate-15,H+962,latch,30,36,430-latch,joint="latch")
    if seated:
        for level in (H+900,H+1030):
            lug = plate("gate bearing lug",gate-16,level,-430,32,20,pin+447,joint="hinge")
            lug["vertical_bores"] = [(X(gate),level-1,pin,22,8)]
    if cage:
        # FB 36 x 6 straps seat against five complete flat facets of each rolled hoop.
        angles=np.linspace(-math.pi/2,math.pi/2,22)
        center=stations["hoop"]
        R=380
        levels=np.linspace(y+2100,max(y+2155,H-125),math.ceil((h-2225)/700)+1)
        for v in levels:
            pts=[(X(center-r*math.cos(t)),v,r*math.sin(t))
                 for r,theta in ((R,angles),(R-8,angles[::-1])) for t in theta]
            shop.part(7,"cage hoop",["prism",pts,(0,50,0),[]],376*math.pi,"FB50x8 R376")
            for sign in (-1,1):
                plate("cage return",center,v,sign*376-4,ladder+20-center,50,8)
                plate("cage clip",ladder-20,v,315 if sign==1 else -372,40,50,57)
        for j in (1,5,10,15,19):
            a=(angles[j]+angles[j+1])/2
            r=R*math.cos((angles[1]-angles[0])/2)
            pts=[(X(center-(r+d)*math.cos(a)+u*math.sin(a)),levels[0],
                  (r+d)*math.sin(a)+u*math.cos(a)) for d,u in ((0,-18),(6,-18),(6,18),(0,18))]
            length=levels[-1]+50-levels[0]
            shop.part(7,"cage strap",["prism",pts,(0,length,0),[]],length,"FB36x6")
    if seated and not shop.legacy_v4_0_guard:
        finish_guard_joints(shop.parts, side)


def tray(shop,x,count,L,vh,datum=FLOOR):
    w,h,t=vh.ballast_bearer
    top=datum-vh.sub_depth+vh.lower_tie[1]/2
    y=top+h
    for sign in (-1,1):
        shop.bar(2,"tray stringer",x-L,top+h/2,x+L,top+h/2,sign*360,h,w,t)
    stack=20*count
    ties=[np.mean(p["shape"][1],axis=0)[0] for p in shop.parts if p["kind"]=="lower tie"]
    for u in (x-L+130,x+L-130):
        if min(abs(u-v) for v in ties)>165:
            shop.sweep(2,"tray joist",(u,top-h/2,-610),(0,0,1220),(w,0,0),(0,h,0),"RHS",t)
            ties.append(u)
    base=shop.plate(2,"ballast tray",x-L,y,-550,2*L,10,1100)
    plates=[base]
    for i in range(count):
        plates.append(shop.plate(2,"trim ballast",x-L+60,y+10+i*20,-510,2*L-120,20,1020,joint="M20"))
    for sign in (-1,1):
        shop.plate(2,"end stop",x+(L-56)*sign-4,y+10,-510,8,stack,1020)
        shop.plate(2,"retainer angle web",x-L+52,y+10,514*sign-4,2*L-104,stack,8)
        lip=shop.plate(2,"retainer angle cap",x-L+52,y+10+stack,489*sign-29,2*L-104,8,58,joint="M20")
        for s in (-1,1):
            u=next(x+s*t for t in range(L-120,200,-60) if all(abs(x+s*t-p)>95 for p in ties))
            z=480*sign
            for row in [*plates,lip]:
                row.setdefault("vertical_bores",[]).append((u,y-1,z,stack+20,11))
            shop.rod(2,"hold down bolt",(u,y-14,z),(0,stack+56,0),10,joint="M20")
            shop.rod(2,"hold down head",(u,y-14,z),(0,14,0),17,10,joint="M20")
            shop.rod(2,"hold down nut",(u,y+18+stack,z),(0,18,0),17,10,joint="M20")


def reinforce(shop,l,v):
    j=v.joint_details
    center = l.get('floor_mm',FLOOR)+l.get("upper_chord_axis_mm",1200.)
    H,B,t=v.root_chord
    dp,db=j.portal_diaphragm_mm,j.portal_cheek_doubler_mm
    for x in l["rails"]:
        for z in TRUSS:
            for side in (-1,1):
                if dp:
                    shop.plate(9,"portal diaphragm",x+side*v.portal_leg[0]/2-dp/2,
                               center-H/2+t,z-B/2+t,dp,H-2*t,B-2*t)
            if db:
                L=j.length_mm/2
                outline=[(-L,0),(-L+3*db,db),(L-3*db,db),(L,0)]
                shop.sheet(9,"flange doubler",[(x+a,center+H/2+b) for a,b in outline],z-B/2,B)
                for side in (-1,1):
                    pts=[(x+a,center-H/2,z+side*(B/2+b)) for a,b in outline]
                    shop.part(9,"cheek doubler",["prism",pts,(0,H,0),[]],2*L,f"PL{db} taper 1 in 3")


def assembly(a,l=None,*,floor_mm=None,walkway_to_soffit_mm=None,norm_contract=None):
    from ..unified.genome import VehicleDesign
    fields = dict(a.fields,rails=a.rails,portal=a.portal_style) if isinstance(a,VehicleDesign) else dict(a)
    fields.update({k:v for k,v in (("floor_mm",floor_mm),("walkway_to_soffit_mm",walkway_to_soffit_mm),
                                  ("norm_contract",norm_contract)) if v is not None})
    if l is None:
        l=section_layout(fields)
    elif any(fields.get(k) is not None for k in ("floor_mm","walkway_to_soffit_mm","headroom_mm","norm_contract")):
        require(l.get("floor_mm")==floor_datum(fields)["floor_mm"] and
                (not fields.get("norm_contract") or l.get("norm_contract")==fields["norm_contract"]),
                "assembly and layout headroom or norm contract mismatch")
    if isinstance(a,VehicleDesign):
        v=a
        profile=v.chord_family
        a=v.fields
    else:
        profile=a.get("chord_family","RHS")
        v=VehicleDesign.selected("preview",dict(a,chord_family=profile if isinstance(profile,str) else "RHS",
                                                  portal=l["portal"]))
    require(l["portal"]==v.portal_style and len(l["rails"])==v.rails,"layout mismatch")
    # Keep the 900 mm soffit-to-chord clearance on the tall legacy stock.
    # Shift the matching end plates, web ends and portal seats together.
    axis=min(1200.,-l.get("floor_mm",FLOOR)-900.-v.root_chord[0]/2)
    l=dict(l,upper_chord_axis_mm=axis)
    shop=Shop()
    truss(shop,l,v,profile)
    ramp_guards(shop,l,v)
    splice(shop,l,v)
    deck(shop,l,"aluminum_checkered" if v.material_zoning=="hybrid_al" else a["deck"])
    bogies(shop,l,v)
    reinforce(shop,l,v)
    for side in l["sides"].values():
        begin=len(shop.parts)
        tower(shop,side,v)
        if v.material_zoning=="hybrid_al":
            for p in shop.parts[begin:]:
                p["material"]="6061-T6"
            # Insulate both upper and lower chord ends from the alloy posts
            # and sills. Shorten the straight landing cut to seat each pad.
            for p in shop.parts[:begin]:
                if p["kind"]!="outer chord":
                    continue
                shape,start,d,*_=p["shape"]
                if abs(d[1])>1.e-8:
                    continue
                end=side["base_x"]
                sign=side["sign"]
                center=np.array(start) if shape=="pipe" else np.mean(start,axis=0)
                if abs(center[0]+(d[0] if sign>0 else 0)-end)>1.e-6:
                    continue
                if sign<0:
                    p["shape"][1]=(np.array(start)+[4,0,0]).tolist()
                p["shape"][2]=(np.array(d)-[4,0,0]).tolist()
                p["length_mm"]-=4
                h=v.outer_chord[0]
                shop.plate(9,"tower isolation",min(end,end-sign*4),center[1]-h/2,center[2]-40,
                           4,h,80,mat="G10",joint="M12 insulated")
    if v.ballast_layers:
        for x in l["rails"][1:-1] or l["rails"]:
            space=min(abs(x-r) for r in [*l["cuts"],*(s["toe"] for s in l["sides"].values())])
            L=int(min(1550 if v.rails>2 else 1060,space-120))
            require(L>520,"tray space")
            tray(shop,x,v.ballast_layers,L,v,l.get('floor_mm',FLOOR))
    from ..mfg.bridge_reference import add_references
    from ..mfg.norm_gates import audit_geometry
    from ..mfg.safety_modules import safety_preflight
    add_references(shop,l)
    gates = audit_geometry(l,shop.parts)
    screening = safety_preflight(shop.parts,l)
    return obj(parts=shop.parts, upper_chord_axis_mm=axis,
               portal_header_depth_mm=min(v.portal_header[1],-l.get("floor_mm",FLOOR)-2085.),
               normative_waivers=gates["normative_waivers"],
               normative_status=gates["normative_status"], norm_gates=gates,
               safety_preflight=screening, stock=v.record(),design_sha256=v.digest(),
               wheels=sum(p["kind"]=="machined wheel" for p in shop.parts))
