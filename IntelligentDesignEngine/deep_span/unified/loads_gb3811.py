"""Signed study combinations. N, mm. X across bridge, Y upwards."""
import numpy as np
from ..ansys_compiler import require
from ..mfg.walkability_gate import bounds

G=9.80665
FAMILY={"LC1":(0,0,0),"LC2L":(.5,.5,0),"LC2R":(.5,0,.5),
        "LC3":(.5,.25,.25),"LC4":(.5,.25,.25),"LC5":(0,0,0),
        "LC6L":(0,1,0),"LC6R":(0,0,1)}


def projection(items):
    # Union of the end projections of cut envelopes (occlusion once).
    # Vertical sweep uses exact elevations and interval endpoints, no raster.
    events=[]
    for j,p in enumerate(items):
        a,b=bounds(dict(shape=p["cut_geometry"]))
        for on,y in enumerate((b[1],a[1])):
            events.append((y,on,j,a[2],b[2]))
    active={}
    strips=[]
    last=min(events)[0]
    for y,on,j,a,b in sorted(events):
        if y>last and active:
            right=-np.inf
            width=0.
            for lo,hi in sorted(active.values()):
                width+=max(0,hi-max(lo,right))
                right=max(right,hi)
            strips.append(((last+y)/2,(y-last)*width*1.e-6))
        last=y
        if on:
            active[j]=(a,b)
        else:
            active.pop(j)
    Y,A=np.array(strips).T
    return A.sum(),np.average(Y,weights=A)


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
                    live.append(([x,-2250,z],rated*frac*mid/9))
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
            F[supports,5]+=F[:,0].sum()*159/len(supports)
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
