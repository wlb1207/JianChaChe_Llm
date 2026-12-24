"""Fabrication primitives. A part is one solid. Planes are expressed in world coordinates."""
import math
import numpy as np
from .auto_envelope import divide,FLOOR
from ..p3.semantic_contract import obj
from ..ansys_compiler import require

GROUPS = ("01_Main_Chords","02_Webs_and_Lower_Bracing","03_Portal_and_Bogies",
          "04_Walkway_Deck_and_Ribs","05_Stair_Treads_P17","06_Guardrails_and_Kickplates",
          "07_End_Towers_and_Ladders","08_Splice_Flanges_and_Bolts","09_Joint_Gussets_and_Stays",
          "10_Rail_Track_Ref","11_Bridge_Ref")
TRUSS = (-650,650)


class Shop:
    def __init__(self):
        self.parts=[]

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

    def sweep(self,g,k,a,d,u,v,profile="RHS",t=4,**kw):
        a,d,u,v=[np.array(i,dtype=float) for i in (a,d,u,v)]
        length=np.linalg.norm(d)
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
            require(2*t<min(w,h),k)
            inner=[ring(t)]
        if profile=="I":
            pts=[(-.5,-.5),(.5,-.5),(.5,-.5+t/h),(t/2/w,-.5+t/h),(t/2/w,.5-t/h),
                 (.5,.5-t/h),(.5,.5),(-.5,.5),(-.5,.5-t/h),(-t/2/w,.5-t/h),
                 (-t/2/w,-.5+t/h),(-.5,-.5+t/h)]
            outer=[a+i*u+j*v for i,j in pts]
        if profile=="CHS":
            require(abs(w-h)<.001 and angle<.001,"square cut CHS")
            return self.rod(g,k,a,d,w/2,w/2-t,**kw)
        if profile=="BOX":
            for station in np.arange(750,length-10,1500):
                self.part(1,"internal diaphragm",["prism",np.array(inner[0])+station*n,n*8,[]],
                          max(w,h)-2*t,"PL8 diaphragm")
        return self.part(g,k,["prism",outer,d,inner],length,
                         f"{profile} {w:g}x{h:g}"+(f"x{t}" if profile!="flat" else ""),angle,**kw)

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


def sizing(a,l):
    arm=max(l["rails"][0]-l["cuts"][0],l["cuts"][-1]-l["rails"][-1])
    m=2.6*arm**2/2+(a["payload_kn"]*500+6500)*arm
    demand=m/(2*1650*150)
    t=next((t for t in (5,6,8,10,12) if 100*80-(100-2*t)*(80-2*t)>=demand),None)
    require(t,"chord sizing")
    return obj(root_wall=t,root_moment_nmm=m,required_area_mm2=demand,
               pressure_pa=a["wind_pa"],storm_pa=a["storm_pa"],wheel_limit_kn=a["wheel_kn"])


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


def truss(shop,l,stock,profile):
    ties=[]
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
        t=stock["root_wall"] if zone=="root" else max(4,stock["root_wall"]-1)
        depth=l.get("lower_depth_add_mm",{}).get(zone,0)
        upper=1200-50*scale
        lower=-450+(50+depth/2)*scale
        margin=min(95,(b-a)*.19)
        positions=divide(a+margin,b-margin,1550)
        for z in TRUSS:
            out=np.sign(z)
            for h,w in ((1200,100),(-450,100+depth)):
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
                           (50,50*slope,0),(0,0,80),"RHS",4)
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
                           (width,width*slope,0),(0,0,80),"RHS",4)
                for pos,level,direction,inward in ((i,upper,sign,-1),(j,lower,-sign,1)):
                    # One per diagonal end. Flush across the common 80 mm faces.
                    # Share the upright width between gussets on a converging bay.
                    start,end=pos,pos+direction*min(200,abs(q-p)/2-1)
                    pts=[(k,f(k)+level+inward*d) for k,d in
                         ((start,-65*scale),(end,-65*scale),(end,95),(start,165))]
                    shop.sheet(9,"node gusset",pts,z+(40 if z>0 else -46),6)
        for p in positions:
            shop.sweep(2,"lower tie",(p,f(p)-450,-610),(0,0,1220),(60/scale,60*slope/scale,0),(-50*slope/scale,50/scale,0),"RHS",4)
            ties.append(p)
        for p,q in zip(positions,positions[1:]):
            # Flat straps above/below tie faces, seated on the bottom system.
            # Keep the upper surface free for the optional tray.
            for sign in (-1,1):
                offset=450+25*scale+(3 if sign==1 else 9)
                v=560 if sign>0 else -595
                shop.sweep(2,"bottom X",(p,f(p)-offset,v),(q-p,f(q)-f(p),-2*v),
                           (48,48*slope,0),(0,6,0),"flat",0)
                if sign<0:
                    for u,z in ((p,v),(q,-v)):
                        shop.bar(2,"brace seat",u-24,f(u-24)-450-25*scale-3,u+24,f(u+24)-450-25*scale-3,z,6,26)


def splice(shop,l):
    for x in l["cuts"][1:-1]:
        for z in TRUSS:
            for h in (1200,-450):
                y=FLOOR+h
                holes=[(y+v,z+w) for v in (-28,28) for w in (-68,68)]
                for sign in (-1,1):
                    p=shop.plate(8,"matched flange",x-9+sign*9,y-50,z-91,18,100,182,joint="M20")
                    p["bores"]=[(x-20,a,b,40,11) for a,b in holes]
                    for out in (-1,1):
                        xx=x+sign*18
                        # triangular XZ rib, one edge welded to chord, one to flange
                        pts=[(xx,y-4,z+out*40),(xx+sign*62,y-4,z+out*40),(xx,y-4,z+out*82)]
                        shop.part(8,"flange rib",["prism",pts,(0,8,0),[]],62,"PL8")
                for yy,zz in holes:
                    shop.rod(8,"M20 shank",(x-31,yy,zz),(72,0,0),10,joint="M20")
                    for start,w,k in ((-31,13,"bolt head"),(18,18,"hex nut")):
                        pts=[(x+start,yy+17*math.cos(i*math.pi/3),zz+17*math.sin(i*math.pi/3)) for i in range(6)]
                        p=shop.part(8,k,["prism",pts,(w,0,0),[]],w,"M20 AF30",joint="M20")
                        p["bores"]=[(x-40,yy,zz,90,10)]
            # Detachable clamped splice couplers on the inside faces.
            for dy,offset in ((400,570),(800,570),(-60,578),(-60,510),(60,539),(-55,400)):
                zz=np.sign(z)*offset
                yy=FLOOR+dy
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
        stations=divide(lo+margin,hi-margin,1550)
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
                rail(shop,6,"waist rail",a,y+h,b,Y+h,sign*540,30)
            for u in stations:
                for h in (400,800):
                    shop.sweep(6,"waist bracket",(u,f(u)+h,min(sign*555,sign*610)),(0,0,55),
                               (30/scale,30*s/scale,0),(-30*s/scale,30/scale,0),"RHS",3)
            for u,v,top in steps or [(a,b,y)]:
                # The skirt continues down onto the stringer at every riser.
                shop.sheet(6,"toe board",[(u,f(u)-40),(v,f(v)-40),(v,top+150),(u,top+150)],
                           520 if sign==1 else -524,4)
            for u in stations:
                shop.bar(6,"toe cleat",u-15,f(u-15)-20,u+15,f(u+15)-20,sign*543,40,38)


def bogies(shop,l):
    for x in l["rails"]:
        # Y datum at soffit, sole plate down to -26, HN200 to -226.
        shop.sweep(10,"HN200 rail",(x,-126,-1820),(0,0,3640),(100,0,0),(0,200,0),"I",8,joint="track")
        for z in (-1510,0,1510):
            shop.plate(10,"hanger sole",x-125,-26,z-105,250,26,210,joint="anchor")
        for sign in (-1,1):
            shop.plate(10,"running strip",x+sign*27-13,-218,-1820,26,12,3640,joint="track")
        shop.sweep(3,"H160 header",(x,-365,-1040),(0,0,2080),(160,0,0),(0,160,0),"I",10)
        for z in (*TRUSS,-845,845,-440,440):
            for sign in (-1,1):
                shop.plate(3,"header rib",x+(5 if sign>0 else -80),-435,z-4,75,140,8)
        for sign in (-1,1):
            z=sign*650
            delta=sign*60 if l["portal"]=="a_frame" else 0
            leg_h=-445-(FLOOR+1250)
            scale=math.hypot(1,delta/leg_h)
            shop.sweep(3,"portal leg",(x,FLOOR+1250,z),(0,leg_h,delta),
                       (100,0,0),(0,0,80*scale),"RHS",6)
            inner=z+delta-sign*40*scale
            pts=[(x-6,-445,inner),(x-6,-445,sign*440),(x-6,-795,inner-delta*350/leg_h)]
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
                shop.plate(3,"retaining hook",x+(23 if sign>0 else -115),-235,z-28,92,6,56)


def tower(shop,side):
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
        return shop.upright(7,k,X(u),v,z,length,b,b,4 if b>40 else 3)
    def panel(k,u,U,z,Z,v):
        grate(shop,7,k,min(X(u),X(U)),max(X(u),X(U)),v,z,Z)
    for z in TRUSS:
        shop.bar(7,"base sill",X(0),y-450,X(w),y-450,z,100,80,5)
        for u in (40,w-40):
            pole("tower post",u,y-400,z,h+360,80)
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
        cross("base tie",u,y-450,-610,610,60,60)
        for j in range(1,n+1):
            if u==40 and j<n:
                continue
            if j*h/n<=1200 and j<n:
                cross("ring tie",w-20,y+j*h/n-30,-570,570,40,60)
                continue
            cross("ring tie",u,y+j*h/n-(70 if j==n else 30),-610,610,60,60)
    panel("landing grate",0,w,-610,610,y)
    for u in (40,500,1000,1460):
        cross("landing bearer",u,y-70,-610,610,60,60)
    for u,U,z,Z in ((0,560,-610,610),(560,1400,-610,-425),(560,1400,425,610),
                    (1400,1500,-610,610)):
        panel("P16 grate",u,U,z,Z,H)
    cross("hatch trim",530,H-70,-610,610,60,60)
    for z in (-455,455):
        shop.bar(7,"hatch trim",X(560),H-70,X(1430),H-70,z,60,60,4)
    for level,k in ((y,"landing"),(H,"P16")):
        for sign in (-1,1):
            z=sign*590
            for u in (20,w-20):
                pole(k+" post",u,level,z,1200)
            for off in (600,1180):
                tube(k+" rail",40,level+off,z,w-80)
            plate(k+" toe",40,level,sign*600-2,w-80,150,4)
        for u in ((20,1480) if k=="P16" else (1480,)):
            for off in (600,1180):
                cross(k+" return",u,level+off,-570,570)
            plate(k+" toe",u-2,level,-570,4,150,1140)
    # Uprights rise through the clear deck aperture. Positive rear stand-off.
    for z in (-295,295):
        pole("ladder stile",1190,y,z,h+1100)
        plate("ladder foot",1160,y,z-35,10,60,70)
        plate("ladder fixing",1210,H-90,z-15,220,32,30)
    for j in range(1,math.ceil(h/300)):
        shop.rod(7,"ladder rung",(X(1190),y+j*300,-275),(0,0,550),12.5)
    for z in (-450,450):
        for u in (530,1410):
            pole("hatch guard",u,H,z,1120)
        for off in (550,1100):
            tube("hatch rail",550,H+off,z,840)
    # Spring-return gate shown closed. The bar, pin, bush and latch are separate parts.
    cross("hatch safety bar",530,H+980,-395,426,30,30)
    shop.rod(7,"gate pin",(X(530),H+900,-413),(0,150,0),8,joint="hinge")
    shop.rod(7,"spring hinge",(X(530),H+950,-413),(0,60,0),17,8,joint="torsion spring")
    plate("hinge leaf",518,H+951,-396,24,58,1,joint="hinge")
    plate("gate latch",515,H+962,426,30,36,4,joint="latch")
    if h>2200:
        # FB 36 x 6 straps seat against five complete flat facets of each rolled hoop.
        angles=np.linspace(-math.pi/2,math.pi/2,22)
        center=960
        R=380
        levels=np.linspace(y+2050,H-125,math.ceil((h-2175)/700)+1)
        for v in levels:
            pts=[(X(center-r*math.cos(t)),v,r*math.sin(t))
                 for r,theta in ((R,angles),(R-8,angles[::-1])) for t in theta]
            shop.part(7,"cage hoop",["prism",pts,(0,50,0),[]],376*math.pi,"FB50x8 R376")
            for sign in (-1,1):
                plate("cage return",center,v,sign*376-4,250,50,8)
                plate("cage clip",1170,v,315 if sign==1 else -372,40,50,57)
        for j in (1,5,10,15,19):
            a=(angles[j]+angles[j+1])/2
            r=R*math.cos((angles[1]-angles[0])/2)
            pts=[(X(center-(r+d)*math.cos(a)+u*math.sin(a)),levels[0],
                  (r+d)*math.sin(a)+u*math.cos(a)) for d,u in ((0,-18),(6,-18),(6,18),(0,18))]
            length=levels[-1]+50-levels[0]
            shop.part(7,"cage strap",["prism",pts,(0,length,0),[]],length,"FB36x6")


def tray(shop,x,count,L=1550):
    y=FLOOR-425
    stack=20*count
    ties=[p["shape"][1][0][0]+30 for p in shop.parts if p["kind"]=="lower tie"]
    for u in (x-L+130,x+L-130):
        if min(abs(u-v) for v in ties)>165:
            shop.sweep(2,"tray joist",(u,y-25,-610),(0,0,1220),(80,0,0),(0,50,0),"RHS",5)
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
            u=next(x+s*t for t in range(L-120,200,-60) if all(abs(x+s*t-p)>55 for p in ties))
            z=480*sign
            for row in [*plates,lip]:
                row.setdefault("vertical_bores",[]).append((u,y-1,z,stack+20,11))
            shop.rod(2,"hold down bolt",(u,y-14,z),(0,stack+56,0),10,joint="M20")
            shop.rod(2,"hold down head",(u,y-14,z),(0,14,0),17,10,joint="M20")
            shop.rod(2,"hold down nut",(u,y+18+stack,z),(0,18,0),17,10,joint="M20")


def assembly(a,l):
    shop=Shop()
    stock=sizing(a,l)
    truss(shop,l,stock,a.get("chord_family","RHS"))
    splice(shop,l)
    deck(shop,l,a["deck"])
    bogies(shop,l)
    for side in l["sides"].values():
        tower(shop,side)
    # Preliminary sizing from nominal volumes. Recheck on measured STEP bodies.
    from .physics import trim_plan
    for r,count,L in trim_plan(shop.parts,l,a,stock):
        tray(shop,r,count,L)
    for i,c in enumerate(l["contours"]):
        shop.sheet(11,"concrete" if i<l["concrete"] else "sound screen",c,-1850,3700,mat="reference",joint="reference")
    return obj(parts=shop.parts,stock=stock,wheels=sum(p["kind"]=="machined wheel" for p in shop.parts))

