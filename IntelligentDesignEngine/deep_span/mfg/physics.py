"""First-pass continuous beam statics on the measured fabrication masses, in N and mm."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu
from ..p3.semantic_contract import obj
from ..ansys_compiler import require


def screen(items,layout,fields,stock,edge=True):
    rails=np.array(layout["rails"])
    masses=np.array([r["total_mass_kg"] for r in items])
    points=np.array([r["centroid_mm"] for r in items])
    # Constant equivalent EI, free rotations at restraints, exact Hermite point loading.
    # No assumption that a three-rail running gear divides weight equally.
    limits=[points[:,0].min()-100,points[:,0].max()+100]
    x=np.unique(np.r_[np.linspace(*limits,101),rails])
    n=2*len(x)
    edges=np.arange(len(x)-1)
    ix=(2*edges[:,None]+np.arange(4))
    EI=206000*4*(8000-(100-2*stock['root_wall'])*(80-2*stock['root_wall']))*825**2
    k=[]
    for h in np.diff(x):
        k.append(EI/h**3*np.array([[12,6*h,-12,6*h],[6*h,4*h*h,-6*h,2*h*h],
                  [-12,-6*h,12,-6*h],[6*h,2*h*h,-6*h,4*h*h]]))
    K=coo_matrix((np.array(k).ravel(),(np.repeat(ix,4,axis=1).ravel(),np.tile(ix,(1,4)).ravel())),
                  shape=(n,n)).tocsc()
    held=2*np.searchsorted(x,rails)
    free=np.setdiff1d(np.arange(n),held)
    solve=splu(K[free][:,free])
    def loads(u,f):
        row=np.zeros(n)
        j=np.searchsorted(x,u,side="right")-1
        h=x[j+1]-x[j]
        r=(u-x[j])/h
        weights=np.column_stack((1-3*r*r+2*r**3,h*r*(1-r)**2,3*r*r-2*r**3,h*r*r*(r-1)))
        np.add.at(row,ix[j],-weights*f[:,None])
        return row
    dead=loads(points[:,0],masses*9.80665)
    H=np.ptp(points[:,1])
    wind_area=H*1380*1.e-6
    cross=np.arctan(abs(fields.get("slope_pct",0))/100)
    wheels=sum(r["kind"]=="machined wheel" for r in items)
    per=wheels/len(rails)
    require(per==8,"running wheel inventory")
    cases={}
    for name in ("service","left_tip","right_tip","storm")+ (("left_edge","right_edge") if edge else ()):
        if name=="storm":
            live=0.
        elif name=="service":
            t=np.linspace(limits[0]+100,limits[1]-100,80)
            live=loads(t,np.full(80,fields["payload_kn"]*1000/80))
        else:
            side=layout["sides"][name.split("_")[0]]
            pos=side["base_x"]+side["sign"]*side["width"]*(1 if name.endswith("edge") else .5)
            live=loads(np.array([pos]),np.array([fields["payload_kn"]*1000]))
        force=dead+live
        pressure=fields["storm_pa" if name=="storm" else "wind_pa"]
        # Conservative full rectangular end exposure and lateral overturning couple.
        overturn=(1.3*pressure*wind_area+abs(force[::2].sum())*np.sin(cross))*2700
        for direction in (-1,1):
            b=force.copy()
            b[held[len(held)//2]+1]+=direction*overturn
            u=np.zeros(n)
            u[free]=solve.solve(b[free])
            reactions=(K@u-b)[held]
            require(abs(reactions.sum()+b[::2].sum())<.05,"vertical equilibrium")
            moments=np.einsum("eij,ej->ei",k,u[ix])
            cases[name+str(direction)]=obj(rail_kn=reactions/1000,peak_wheel_kn=max(reactions)*1.15/per/1000,
                min_rail_kn=min(reactions)/1000,peak_moment_nmm=abs(moments[:,1::2]).max())
    peak=max(v["peak_wheel_kn"] for v in cases.values())
    reaction=min(v["min_rail_kn"] for v in cases.values())
    peak_moment=max(v["peak_moment_nmm"] for v in cases.values())
    t=stock["root_wall"]
    area=100*80-(100-2*t)*(80-2*t)
    return obj(cases=cases,dead_mass_kg=float(masses.sum()),peak_wheel_kn=peak,
               wheel_limit_kn=fields["wheel_kn"],min_reaction_kn=reaction,
               wheel_screen=bool(peak<=fields["wheel_kn"] and reaction>=15),
               nominal_chord_stress_mpa=peak_moment/(2*1650*area),wheels=wheels)


def trim_plan(parts,l,a,stock):
    """Pre-size symmetric stacks. Final checks use measured densities, bores and centres."""
    from .walkability_gate import bounds
    items=[]
    for p in parts:
        if p["group"].startswith(("10","11")):
            continue
        typ,x,d,*extras=p["shape"]
        def volume(c):
            return abs(np.cross(c,np.roll(c,1,axis=0)).sum(0)@d)/2
        if typ=="block":
            vol=np.prod(d)
        elif typ in ("round","pipe"):
            vol=np.pi*np.linalg.norm(d)*(extras[0]**2-extras[1]**2)
        else:
            vol=volume(x)-sum(map(volume,extras[0]))
        rho={"Q355B":7.85,"6061-T6":2.7,"G10":1.85}[p["material"]]
        items.append(dict(kind=p["kind"],total_mass_kg=vol*rho*1.e-6,centroid_mm=np.mean(bounds(p),0)))
    rails=l["rails"]
    initial=screen(items,l,a,stock)
    stock["untrimmed_estimate_kn"]=min(v["min_rail_kn"] for k,v in initial["cases"].items() if "edge" not in k)
    if initial["min_reaction_kn"]>=15.5:
        return []
    anchors=rails[1:-1] or rails
    plan=[]
    for r in anchors:
        space=min(abs(r-x) for x in [*l["cuts"],*(s["toe"] for s in l["sides"].values())])
        L=int(min(1550 if len(rails)>2 else 1060,space-120))
        require(L>520,"tray space")
        i=rails.index(r)
        deficit=15.5-min(v["rail_kn"][i] for v in initial["cases"].values())
        kg=(2*L-120)*1020*20*7.85e-6
        # Tray bottom plus both cover angles and end/side stops.
        fixed=(2*L*1100*10+2*(2*L-104)*8*58)*7.85e-6
        increment=kg+(2*(2*L-104)+2040)*8*20*7.85e-6
        n=max(1,int(np.ceil((deficit*1000/9.80665-fixed)/increment))) if deficit>0 else 0
        require(n<=12,"tray capacity")
        if n:
            plan.append((r,n,L))
    return plan

