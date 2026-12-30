"""Compact portal and shop cuts derived from the parent MFG primitives."""
from ..mfg.mfg_assembly import (Shop,TRUSS,truss,tower,modules,rail,divide,grate,WAIST_Z)
from ..mfg import mfg_assembly as ma, auto_envelope as ae
from ..step2_intel.native import bind
from ..step2_intel.bridge_suite_22 import CORE_16,BLIND_6,case
from ..unified.genome import VehicleDesign,JointDetails
from ..ansys_compiler import require,seal,encode,put,read,sha
from ..p3.semantic_contract import obj
from .materials_and_joints import *
from . import RUN,DOC
from dataclasses import replace
import math

FLOOR=-2180.
def splice(shop,l,vh):
    for x in l["cuts"][1:-1]:
        for z in TRUSS:
            for h in (1200,-vh.sub_depth):
                y=FLOOR+h
                holes=[(y+v,z+w) for v in (-28,28) for w in (-68,68)]
                for sign in (-1,1):
                    p=shop.plate(8,"matched flange",x-9+sign*9,y-max(vh.root_chord[0],vh.mid_chord[0])/2,z-91,18,max(vh.root_chord[0],vh.mid_chord[0]),182,joint="M20")
                    p["bores"]=[(x-20,a,b,40,11) for a,b in holes]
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
            for dy,offset in ((400,lug_z),(800,lug_z),(-60,578),(-60,510),(60,539)):
                zz=np.sign(z)*offset
                yy=FLOOR+dy
                for dx in (-6,0):
                    p=shop.plate(8,"coupler lug",x+dx,yy-15,zz-15,6,30,30,joint="M10")
                    p["bores"]=[(x-12,yy,zz,24,5.5)]
                shop.rod(8,"coupler bolt",(x-15,yy,zz),(30,0,0),5,joint="M10")
                for dx in (-14,6):
                    shop.rod(8,"coupler nut",(x+dx,yy,zz),(8,0,0),9,5,joint="M10")


def aluminum_panel(shop,x,X,y,joists,bearers):
    """Recessed bolt with dielectric sleeve, washer and full-width isolation strips."""
    joint="M12 insulated"
    holes=[]
    plate=shop.plate(4,"aluminum checker",x,y-16,-510,X-x,16,1020,mat="6061-T6",joint=joint)
    for z in (-440,0,440):
        strips=[]
        for kind,off,t,material in (("steel landing",40,12,"Q355B"),("isolation",28,4,"G10"),
                                    ("alloy adapter",24,8,"6061-T6")):
            p=shop.plate(9,kind,x,y-off,z-30,X-x,t,60,mat=material,joint=joint)
            p["vertical_bores"]=[]
            strips.append(p)
        for lo,hi in zip([x]+joists,joists+[X]):
            if hi-lo<135:
                continue
            u=next(x0 for dx in (0,32,-32,60,-60) if lo+18<(x0:=(lo+hi)/2+dx)<hi-18
                   and min(abs(x0-r) for r in bearers)>28)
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



tray=bind(ma.tray,FLOOR=FLOOR)
layout=bind(ae.section_layout,FLOOR=FLOOR)
def diagnose(header_soffit_depth_mm=445,tread=2180):
    low=max(NORM.tread[0],NORM.clear+header_soffit_depth_mm)
    return dict(gap_mm=max(0,low-NORM.tread[1]),minimum=low,tread=tread,
        clear=tread-header_soffit_depth_mm,passed=bool(low<=tread<=NORM.tread[1]))

def header_top(portal):
    """Keep the 355 mm headroom datum and at least 20 mm of cheek bearing."""
    return max(-260.,portal.depth-355.)


def _compact_bogie(shop, x, portal):
    w,d,t,offset = portal.width,portal.depth,portal.wall,portal.offset
    axis = x+offset
    # The six transverse diaphragms fit the true box void at load stations.
    # BOX otherwise adds a generic set of shop diaphragms, duplicated here.
    top = header_top(portal)
    header = shop.sweep(3,"compact header",(axis,top-d/2,-1040),(0,0,2080),
                        (w,0,0),(0,d,0),"RHS",t)
    header.update(section=f"{portal.style} {w}x{d}x{t}",
                  fea_axis=[[axis,top-d/2,z] for z in (-1040.,1040.)],
                  support_stations=[-845.,845.])
    for z in (-1048.,1040.):
        shop.plate(3,"header end cap",axis-w/2,top-d,z,w,d,8.)
    for z in (*TRUSS,-845,845,-440,440):
        shop.plate(3,"header rib",axis-w/2+t,top-d+t,z-4,w-2*t,d-2*t,8)
    for z in (-845.,845.):
        for sign in (-1,1):
            def at(r):
                return x+sign*r
            def block(kind,lo,hi,y,h,center,width,joint):
                return shop.plate(3,kind,min(at(lo),at(hi)),y,center-width/2,
                                  hi-lo,h,width,joint=joint)
            edge = min(135.,w/2+sign*offset)
            cheek = edge-20.
            # The 200 mm header fits the PL20 cheek with a 25 mm axial
            # bearing seat. Keep 8 mm clear of the outer rim at x=47 mm
            # and support the whole cheek on the header on both sides.
            bearing_length = 30. if cheek>=85. else 25.
            require(cheek-bearing_length>=55., "insufficient header seat")
            # Open-top U truck. The only link across X is the box BELOW the
            # lower flange. Each independent cheek tapers above its bearings.
            block("side cheek cross plate",55.,edge,top,-235.-top,z,368,"rocker seat")
            outline = [(at(cheek),v,z+u) for u,v in
                       ((-180,-235),(180,-235),(180,-120),(130,-70),
                        (-130,-70),(-180,-120))]
            shop.part(3,"truck cheek",["prism",outline,(sign*20.,0,0),[]],
                      360.,"PL20 open truck cheek")
            for station in (z-94,z+94):
                def turned(kind,start,length,r,inside=0,joint="axle"):
                    return shop.rod(3,kind,(at(start),-144,station),(sign*length,0,0),
                                    r,inside,joint=joint)
                turned("machined wheel",12.,30.,62.,16.)
                for start in (7.,42.):
                    turned("wheel flange",start,5.,70.,16.)
                turned("axle",7.,cheek-7.,16.,joint="pin")
                bearing = block("bearing block",cheek-bearing_length,cheek,-179,70,station,66,"fit")
                bearing["bores"] = [(min(at(cheek),at(cheek-bearing_length))-1,
                                     -144,station,bearing_length+2.,16.)]
            shop.rod(3,"guide roller",(at(21),-174,z),(0,68,0),17,8,joint="pin")
            shop.rod(3,"guide pin",(at(21),-184,z),(0,78,0),8,joint="pin")
            block("guide clevis",10.,cheek,-192,8,z,34,"weld")
            shop.sheet(3,"retaining hook",[(at(u),y) for u,y in
                       ((23,-235),(cheek,-235),(cheek,-229),(54,-229),
                        (54,-232),(23,-232))],z-28,56)


def bogies(shop,l,vh,portal=None):
    for x in l["rails"]:
        # Y datum at soffit, sole plate down to -26, HN200 to -226.
        shop.sweep(10,"HN200 rail",(x,-126,-1820),(0,0,3640),(100,0,0),(0,200,0),"I",8,joint="track")
        for z in (-1510,0,1510):
            shop.plate(10,"hanger sole",x-125,-26,z-105,250,26,210,joint="anchor")
        for sign in (-1,1):
            shop.plate(10,"running strip",x+sign*27-13,-218,-1820,26,12,3640,joint="track")
        if portal is not None:
            _compact_bogie(shop,x,portal)
            continue
        shop.sweep(3,"compact header",(x,-320,-1040),(0,0,2080),(160,0,0),(0,120,0),"RHS",12)
        for sign in (-1,1):
            z=sign*650
            base=FLOOR+1200+vh.root_chord[0]/2+vh.joint_details.portal_cheek_doubler_mm
            w,_,t=vh.portal_leg
            inner=z-sign*40.0
            if l["portal"]=="a_frame":
                # Full-width seat under the H flange. The two horizontal mitres
                # are wider than the normal RHS, so neither can bear on H160 alone.
                require(not vh.joint_details.portal_cheek_doubler_mm,"splayed feet require separate collars")
                seat=16
                leg_h=-380-seat-base
                head=max(70,math.ceil(w*.61))
                foot=head+320
                slope=(foot-head)/leg_h
                scale=math.hypot(1,slope)
                half=max(150,math.ceil(head+w*scale/2+8))
                require(w*scale<2*head,"leg mitre overlap")
                shop.plate(3,"A header seat",x-half,-380-seat,z-40,2*half,seat,80)
                for side in (-1,1):
                    shop.sweep(3,"portal leg",(x+side*foot,base,z),(-side*320,leg_h,0),
                               (w*scale,0,0),(0,0,80),"RHS",t)
                    # 12 mm normal plate thickness, sheared to follow the leg face.
                    top=x+side*(head-seat*slope)-6*scale
                    pts=[(top,-380,inner),(top,-380,sign*440),(top+side*350*slope,-730,inner)]
                    shop.part(3,"knee",["prism",pts,(12*scale,0,0),[]],350*scale,"PL12 inclined YZ")
            else:
                leg_h=-380-base
                shop.sweep(3,"portal leg",(x,base,z),(0,leg_h,0),
                           (w,0,0),(0,0,80.0),"RHS",t)
                pts=[(x-6,-380,inner),(x-6,-380,sign*440),(x-6,-730,inner)]
                shop.part(3,"knee",["prism",pts,(12,0,0),[]],350,"PL12 YZ")
        for z in (-845,845):
            for side in (-1,1):
                shop.plate(3,"side cheek cross plate",min(x+side*55,x+side*141),-260,z-184,86,25,368,joint="rocker seat")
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
                # Machine a 3 mm rebate under the flange. Retain the 6 mm heel on the cradle.
                shop.sheet(3,"retaining hook",[(x+sign*u,y) for u,y in
                    ((23,-235),(115,-235),(115,-229),(54,-229),(54,-232),(23,-232))],z-28,56)


def reinforce(shop,l,v):
    j=v.joint_details
    H,B,t=v.root_chord
    dp,db=j.portal_diaphragm_mm,j.portal_cheek_doubler_mm
    for x in l["rails"]:
        for z in TRUSS:
            for side in (-1,1):
                if dp:
                    shop.plate(9,"portal diaphragm",x+side*v.portal_leg[0]/2-dp/2,
                               -980-H/2+t,z-B/2+t,dp,H-2*t,B-2*t)
            if db:
                L=j.length_mm/2
                outline=[(-L,0),(-L+3*db,db),(L-3*db,db),(L,0)]
                shop.sheet(9,"flange doubler",[(x+a,-980+H/2+b) for a,b in outline],z-B/2,B)
                for side in (-1,1):
                    pts=[(x+a,-980-H/2,z+side*(B/2+b)) for a,b in outline]
                    shop.part(9,"cheek doubler",["prism",pts,(0,H,0),[]],2*L,f"PL{db} taper 1 in 3")


def _panel_unit(shop,x,X,y,breaks):
    """Insulated panel and carrier, with one fixing pattern per support strip."""
    joint = "M12 insulated"
    lo, hi = x, X
    for end in breaks:
        if abs(x-end)<1e-6:
            lo += 4
        elif abs(X-end)<1e-6:
            hi -= 4
        else:
            continue
        shop.plate(9,"transition isolation",x if end==x else X-4,y-16,-510,4,16,1020,
                   mat="G10",joint=joint).update(structural_zone="deck_walkway")
    shop.plate(4,"aluminum checker",lo,y-16,-510,hi-lo,16,1020,joint=joint)
    for z in (-440,0,440):
        shop.plate(9,"steel landing",x,y-40,z-30,X-x,12,60,joint=joint)
        shop.plate(9,"isolation",x,y-28,z-30,X-x,4,60,mat="G10",joint=joint)
        adapter = shop.plate(9,"alloy adapter",x,y-24,z-30,X-x,8,60,joint=joint)
        adapter["fixing_pattern"] = dict(callout="M12 insulated captive inserts",
            centers_mm=[[float(u),y,z] for u in divide(x+45,X-45,550)],
            representation="panel assembly schedule",engineering_release=False)


def _floor_beam(shop,u,y,s,hybrid):
    # Keep the complete square end face within the 50 mm upright footprint.
    # An inclined bearing wedge meets each ramp stringer across its full width.
    top = y-40-40*math.hypot(1,s)
    if s:
        base = top-25*abs(s)-5
        for sign in (-1,1):
            for z,w in ((475,40),(548,30)):
                shop.sheet(5,"joist saddle",[(u-25,base),(u+25,base),
                           (u+25,top+s*25),(u-25,top-s*25)],sign*z-w/2,w)
        top = base
    # Standard 50 square tube. Adjust the side pads and bottom datum, retaining
    # the machined saddle and 4 + 8 mm insulating stack at their exact levels.
    low = top-(62 if hybrid else 50)
    if hybrid:
        joint = "M12 insulated"
        for z,Z in ((-610,-606),(606,598)):
            shop.plate(9,"joist isolation",u-25,low,z,50,62,4,mat="G10",joint=joint)
            shop.plate(9,"alloy adapter",u-25,low,Z,50,62,8,joint=joint)
        shop.plate(9,"joist isolation",u-25,top-4,-598,50,4,1196,mat="G10",joint=joint)
        shop.plate(9,"alloy adapter",u-25,top-12,-598,50,8,1196,joint=joint)
    span, height = (1196,50) if hybrid else (1220,50)
    cy = low+height/2
    joist = shop.sweep(4,"floor joist",(u,cy,-span/2),(0,0,span),
                       (50,0,0),(0,height,0),"RHS",4,
                       joint="M12 insulated" if hybrid else "weld")
    joist.update(fea_axis=[[u,cy,-650],[u,cy,650]], insulated_seat=hybrid)


def _continuous_rails(shop,l):
    """Bisect the true tangents at elbows. Offset the stringer from its top edge."""
    runs = list(modules(l))
    directions = [np.array([b-a,Y-y,0.])/math.hypot(b-a,Y-y) for a,y,b,Y,_ in runs]
    for i,(a,y,b,Y,steps) in enumerate(runs):
        t = directions[i]
        normal = np.cross([0.,0.,1.],t)
        n0 = directions[i-1]+t if i else np.array([1.,0.,0.])
        n1 = t+directions[i+1] if i+1<len(runs) else np.array([1.,0.,0.])
        for sign in (-1,1):
            for group,kind,height,z,width,depth in (
                (4,"edge stringer",-40,548,30,40),
                (4,"P17 stringer" if steps else "deck stringer",-40,475,40,40),
                (6,"waist rail",400,WAIST_Z,30,30),
                (6,"waist rail",800,WAIST_Z,30,30)):
                p,q = np.array([a,y+height,sign*z]),np.array([b,Y+height,sign*z])
                axis = p-normal*depth/2 if group==4 else p
                start,stop = n0,n1
                if group==6 and (i==0 or i==len(runs)-1):
                    key = "left" if i==0 else "right"
                    bisector = t+np.array([1.,0.,0.])
                    l["sides"][key]["waist_miter"] = bisector.tolist()
                    if i==0:
                        start = bisector
                    else:
                        stop = bisector
                shop.sweep(group,kind,axis,q-p,normal*depth,[0,0,width],"RHS",3,
                           end_planes=((p,-start),(q,stop)))


def deck(shop,l,deck_type,t):
    ssot = l.get("ssot")
    if ssot:
        _continuous_rails(shop,l)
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
            if ssot:
                _floor_beam(shop,u,f(u),s,deck_type=="aluminum_checkered")
            elif deck_type=='aluminum_checkered' and not steps:
                # Flush dielectric bearings under the steel stringers and at web faces.
                shop.sweep(4,"floor joist",(u,f(u)-beam_top-36,-598),(0,0,1196),
                           (50,0,0),(0,48,0),"RHS",4)
                for z,Z in ((-610,-606),(606,598)):
                    shop.plate(9,"joist isolation",u-25,y-140,z,50,48,4,mat='G10',joint="M12 insulated")
                    shop.plate(9,"alloy adapter",u-25,y-140,Z,50,48,8,joint="M12 insulated")
                shop.plate(9,"joist isolation",u-25,y-84,-598,50,4,1196,mat="G10",joint="M12 insulated")
                shop.plate(9,"alloy adapter",u-25,y-92,-598,50,8,1196,joint="M12 insulated")
            else:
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
                if ssot and deck_type=="aluminum_checkered":
                    _panel_unit(shop,x,X,y,[v["toe"] for v in l["sides"].values()])
                elif deck_type=="aluminum_checkered":
                    aluminum_panel(shop,x,X,y,[j for j in stations if x<j<X],divide(a+40,b-40,570))
                elif deck_type=="checkered":
                    shop.plate(4,"checker",x,y-t,-520,X-x,t,1040)
                    for z in (-475,0,475):
                        shop.plate(4,"checker rib",x,y-40,z-10,X-x,40-t,20)
                else:
                    grate(shop,4,"grating",x,X,y,-520,520)
            for u in divide(a+40,b-40,570):
                shop.sweep(4,"grating bearer",(u,y-60,-455),(0,0,910),(30,0,0),(0,40,0),"RHS",3)
        for sign in (-1,1):
            for z,width in (() if ssot else ((sign*475,40),(sign*548,30))):
                shop.bar(4,"edge stringer" if width==30 else "P17 stringer" if steps else "deck stringer",
                         a,y-40-20*scale,b,Y-40-20*scale,z,40*scale,width,3)
            for h in (() if ssot else (400,800)):
                rail(shop,6,"waist rail",a,y+h,b,Y+h,sign*WAIST_Z,30)
            for u,v,top in steps or [(a,b,y)]:
                # The skirt continues down onto the stringer at every riser.
                shop.sheet(6,"toe board",[(u,f(u)-40),(v,f(v)-40),(v,top+150),(u,top+150)],
                           520 if sign==1 else -524,4)
            for u in stations:
                shop.bar(6,"toe cleat",u-15,f(u-15)-20,u+15,f(u+15)-20,sign*543,40,38)


def generate(a,l,zones,t):

    if isinstance(a,VehicleDesign):
        v=a
        profile=v.chord_family
        l=l or v.layout()
        a=v.fields
    else:
        profile=a.get("chord_family","RHS")
        v=VehicleDesign.selected("preview",dict(a,chord_family=profile if isinstance(profile,str) else "RHS",
                                                  portal=l["portal"]))
    require(l["portal"]==v.portal_style and len(l["rails"])==v.rails,"layout mismatch")
    shop=Shop()
    mixed=REG[zones.end_tower].family!=REG[zones.outer_truss].family
    if mixed and l.get("ssot"):
        # Extend the sloping analytical axes along their own axes. This must
        # be known BEFORE the shop computes the end shoe and its cut plane.
        l["tower_pad_mm"]=8.
    truss(shop,l,v,profile)
    splice(shop,l,v)
    deck(shop,l,"aluminum_checkered" if REG[zones.deck_walkway].family=="aluminum" else "checkered",t)
    bogies(shop,l,v)
    reinforce(shop,l,v)
    for side in l["sides"].values():
        begin=len(shop.parts)
        tower(shop,dict(side,base_x=side["base_x"]+8*side["sign"]*mixed),v)
        if mixed and l.get("ssot"):
            sign=side["sign"]
            x=side["base_x"]
            ends=[p for p in shop.parts[:begin] if p["kind"]=="outer chord"
                  and x in p["module_mm"]]
            require(len(ends)==4,"four insulated chord interfaces required")
            for end in ends:
                a,b=np.array(end["fea_axis"])
                joint=a if sign<0 else b
                require(abs(joint[0]-x-sign*68)<1.e-6,"tower axis offset")
                _,y,z=a+(b-a)*((x-a[0])/(b[0]-a[0]))
                # The backing plate is 20 mm thick. The dielectric spans
                # exactly the 8 mm to the relocated 80 mm receiver face.
                shop.plate(9,"tower isolation",min(x+20*sign,x+28*sign),
                           y-70,z-40,8,140,80,mat="G10",joint="M12 insulated")
        elif mixed:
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
                if REG[zones.outer_truss].family=='steel' and REG[zones.end_tower].family=='aluminum':
                    kit=joint_kit(zones.outer_truss,zones.end_tower,p['length_mm'],(v.outer_chord[0],80))
                    require(kit['cut_mm']==p['length_mm']-4,'mating stock')
                if sign<0:
                    p["shape"][1]=(np.array(start)+[4,0,0]).tolist()
                    p["shape"][3]=(np.array(p["shape"][3])+[4,0,0]).tolist()
                p["shape"][2]=(np.array(d)-[4,0,0]).tolist()
                p["length_mm"]-=4
                h=v.outer_chord[0]
                shop.plate(9,"tower isolation",min(end,end-sign*4),center[1]-h/2,center[2]-40,
                           4,h,80,mat="G10",joint="M12 insulated")
                # Offset tower outward 8 mm for adapter. Steel loses only the pad depth.
                shop.plate(9,"tower adapter",min(end,end+sign*8),center[1]-h/2,center[2]-40,
                           8,h,80,mat=zones.end_tower,joint="M12 insulated")
    if v.ballast_layers:
        for x in l["rails"][1:-1] or l["rails"]:
            space=min(abs(x-r) for r in [*l["cuts"],*(s["toe"] for s in l["sides"].values())])
            L=int(min(1550 if v.rails>2 else 1060,space-120))
            require(L>520,"tray space")
            tray(shop,x,v.ballast_layers,L,v)
    for i,c in enumerate(ae.reference_contours(l)):
        kind="concrete" if i<l["concrete"] else "sound screen"
        if kind=="sound screen" and max(y for x,y in c)<max(y for x,y in l["contours"][0]):
            kind="suspended duct"
        shop.sheet(11,kind,c,-1850,3700,mat="reference",joint="reference")
        if kind=="suspended duct":
            # Four independent straps when the duct hangs cleanly beneath a surveyed wing soffit.
            surface=[seg for seg in l["surface"] if seg[0]=="wing_soffit"]
            lo,hi=min(x for x,y in c),max(x for x,y in c)
            top=max(y for x,y in c)
            if (hi-lo>=240. and surface and all(
                    any(p[0]-1e-6<=x<=q[0]+1e-6 and q[0]>p[0] for _,p,q in surface)
                    for u in (lo+100.,hi-140.) for x in (u,u+40.))):
                for u in (lo+100.,hi-140.):
                    left,right=[ae.underside(surface,p) for p in (u,u+40.)]
                    require(min(left,right)>top,"duct intersects deck")
                    for z in (-1220.,1180.):
                        shop.sheet(11,"duct hanger",[(u,top),(u+40.,top),(u+40.,right),(u,left)],
                                   z,40.,mat="reference",joint="reference")
    return obj(parts=shop.parts,stock=v.record(),design_sha256=v.digest(),
               wheels=sum(p["kind"]=="machined wheel" for p in shop.parts))
 
from ..mfg import run_mfg_v2_showcase as show
from pathlib import Path
from ..mfg.walkability_gate import bounds
JOBS=('EL1_35_4M_AUTO_REPAIR','EL2_23_5M_COASTAL_HYBRID','EL3_34_0M_TRIZONE_CUSTOM','EL4_45_2M_4RAIL_EQUALIZED')
BRIDGES=(BLIND_6[1],CORE_16[4],CORE_16[9],BLIND_6[2])
COAST=ZoneMaterialMap(end_tower='6061-T6',deck_walkway='5052-H32')
FLAG=ZoneMaterialMap(portal='Q460C',root_truss='Q460C',end_tower='6082-T6',deck_walkway='6082-T6')
ZMAP=(ZoneMaterialMap(),COAST,FLAG,ZoneMaterialMap())

def base(i):
    c=BRIDGES[i]
    if i==1:
        return VehicleDesign(c.fields,2,'a_frame',truss_depth_mm=1900,bottom_bays='landing',
            root_chord=(100,80,6),lower_tie=(60,50,4),web_section=(50,80,4),
            outer_chord=(100,80,4),portal_leg=(100,80,6),ballast_layers=1)
    return VehicleDesign(c.fields,c.fields['rails'],truss_depth_mm=1900,bottom_bays='landing',
        root_chord=[(100,80,4),(160,80,10),(180,80,14),(140,80,6)][i],
        portal_style='a_frame' if i==1 else 'vertical',lower_tie=(60,50,4) if i==0 else (80,80,6),
        ballast_layers=[5,0,0,1][i])

def build_parts(c,v,z,asymmetric=None,*,spatial=True):
    z.validate()
    l=layout(dict(c.fields,portal=v.portal_style),c.envelope)
    t=16 if REG[z.deck_walkway].family=='aluminum' else 4
    m=generate(v,l,z,t)
    # Final shop zones follow the same cut planes as the chords. The early
    # screening model grouped all bracing in the root purchasing lot.
    cuts=[]
    for p in m['parts']:
        if p['kind'].endswith(' chord'):
            lo,hi=bounds(p)
            cuts.append((lo[0],hi[0],p['kind'].split()[0]+'_truss'))
    for p in m['parts']:
        k=p['kind']
        group=int(p['group'][:2])
        if group>=10: continue
        zone={1:k.split()[0]+'_truss',2:'root_truss',3:'portal',4:'deck_walkway',
              5:'outer_truss',6:'outer_truss',7:'end_tower',8:'root_truss',9:'root_truss'}[group]
        if group==2 and k not in ('lower tie','vertical web','gravity diagonal','bottom X','brace seat','sway X','sway seat'):
            zone='ballast_cradle'
        if group==9 and k in ('tower isolation','tower adapter'):zone='end_tower'
        if k in ('alloy adapter','isolation','insulating sleeve','insulating washer'):zone='deck_walkway'
        if k in ('steel landing','edge stringer','P17 stringer','deck stringer','grating bearer'):zone='outer_truss'
        zone = p.get("structural_zone",zone)
        mat='G10' if p['material']=='G10' else getattr(z,zone)
        if REG[z.deck_walkway].family=='aluminum' and k=='floor joist' and p['shape'][2][2]==1220:zone='outer_truss'
        if spatial and len({z.root_truss,z.mid_truss,z.outer_truss})>1 and (
              (group==2 and zone!='ballast_cradle') or k=='node gusset'):
            x=np.mean(bounds(p),0)[0]
            zone=min(cuts,key=lambda cut:max(0,cut[0]-x,x-cut[1]))[2]
            mat=getattr(z,zone)
        if spatial and k=='floor joist' and zone=='outer_truss':mat=z.outer_truss
        if k.startswith('M12 '):mat='Q355B'
        if k=='outer chord' and asymmetric:
            side='left' if np.mean(bounds(p),0)[0]<0 else 'right'
            if side in asymmetric:
                wall=asymmetric[side]
                h,w,_=v.outer_chord
                require(0<2*wall<min(h,w),'asymmetric wall')
                q=np.array(p['shape'][1])
                p['shape'][3]=[q.mean(0)+(q-q.mean(0))*[1,1-2*wall/h,1-2*wall/w]]
                p['section']=f'RHS {h}x{w}x{wall}'
        if 'insulated' in p['joint']:rule=resolve_joint_rule('Q355B','6061-T6')
        else:rule=resolve_joint_rule(mat,mat)
        p.update(material=mat,zone=zone,rho_t_mm3=REG[mat].rho_t_mm3,
            shop_callout=rule['shop_callout'] if p['joint'] in ('weld','M12 insulated') else p['joint'])
    m.update(zones=asdict(z),thickness=t,design_sha256=seal([v.record(),asdict(z),asymmetric]))
    return l,m

def cad(job,c,v,z,live):
    l,m=build_parts(c,v,z)
    package=dict(m,case=job)
    folder=RUN/'cad'/(job+'_'+seal(package)[:10])
    if live:
        folder.mkdir(parents=True,exist_ok=True)
        put(folder/'parts.json',package)
    require(sha(folder/'parts.json')==seal(package),'cuts')
    worker=Path(__file__).with_name('_occt.py')
    occt=bind(show.cad,WORKER=worker)(folder,live)
    links=bind(show.contact,WORKER=worker)(folder,live)
    if live:print(job,occt['internal'][:3],occt['bridge_mm3'],links['sizes'][:10],flush=True)
    items=show.check_cut(job,folder,m,occt,links)
    return folder,l,m,occt,items

def clearance(parts):
    from ..mfg.walkability_gate import hook_gap
    def boxes(kind):return [bounds(p) for p in parts if p['kind']==kind]
    headers=boxes('compact header')
    h=min(a[1] for a,b in headers)
    t=max(b[1] for a,b in boxes('checker')+boxes('aluminum checker') if a[0]<=0<=b[0])
    gaps=[a[1]-d[1] for a,b in boxes('guide clevis') for c,d in boxes('running strip')
          if all(min(b[i],d[i])>max(a[i],c[i]) for i in (0,2))]
    require(len(gaps)==4*len(headers) and min(gaps)>=12,'guide clearance')
    require(len(boxes('side cheek cross plate'))==4*len(headers),'side cheek')
    chain=diagnose(-h,-t)
    require(chain['passed'] and t==-2180 and h==-380,'headroom')
    return dict(**chain,soffit_y=h,guide_mm=min(gaps),hook_mm=hook_gap(parts))
