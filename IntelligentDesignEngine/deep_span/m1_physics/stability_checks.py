"""R2 signed member and support checks independent of global eigenbuckling."""
from collections import Counter,defaultdict
import math
import numpy as np
from scipy.sparse.linalg import splu

from ...whole_vehicle_diagnostics import column_stability_phi
from ..ansys_compiler import require
from ..elevation_v1 import mechanistic_diagnosis as md
from ..l4_physics.dfm_logistics import master_displacements


# Nominal RHS schedule checked against GB/T 6728. Sort the exterior sides
# only for purchasing, never for forming an element's local section axes.
RHS_STOCK=frozenset({
    (30,30,3),(40,30,3),(40,40,3),(50,40,4),(50,50,4),(60,60,3),(60,60,4),
    (60,60,5),(80,50,5),(80,60,5),(80,80,4),(80,80,6),(100,60,3),(100,80,5),
    (160,80,6),(160,80,8),
    (300,100,12)})


def stock_audit(parts,registry):
    counts=Counter()
    rejected=[]
    for p in parts:
        if not p["section"].startswith("RHS"):
            continue
        h,b,t=map(float,p["section"].split()[1].split("x"))
        dims=(max(h,b),min(h,b),t)
        family=registry[p["material"]].family
        counts[(family,p["material"],dims)]+=1
        if dims not in RHS_STOCK:
            rejected.append(p["id"])
    require(bool(counts),"empty RHS inventory")
    return dict(standard="GB/T 6728 nominal steel RHS sizes",count=sum(counts.values()),
                schedule=[dict(family=f,grade=m,size_mm=d,count=q,listed=d in RHS_STOCK)
                          for (f,m,d),q in sorted(counts.items())],
                unlisted=rejected,passed=not rejected,engineering_release=False)


def _lengths(g,layout,parts):
    """Do not turn short mesh edges into column lengths. A through brace
    carries the crossing, so both halves of a split brace use its full line.
    The sloped chord uses the longest panel between vertical web stations,
    including any projecting end. Other cuts take the entire pin-to-pin axis.
    """
    stations=np.sort(layout["web_stations_mm"])
    stock={p["id"]:p for p in parts}
    groups=defaultdict(list)
    lengths={}
    seen=set()
    for e in g["beams"]:
        item=e["part"]
        if item in seen:
            continue
        seen.add(item)
        p=stock[item]
        a,b=np.asarray(p["fea_axis"],float)
        L=float(np.linalg.norm(b-a))
        method="full axis"
        if e["kind"].endswith(" chord"):
            lo,hi=sorted([a[0],b[0]])
            x=stations[(stations>lo)&(stations<hi)]
            require(hi>lo and len(x)>0,"unbraced chord "+item)
            L*=float(np.diff(np.r_[lo,x,hi]).max()/(hi-lo))
            method="longest web panel"
        if e.get("crossing_plate"):
            groups[e["through_id"]].append((item,a,b))
        lengths[item]=(L,method)
    for pair in groups.values():
        require(len(pair)==2,"unpaired crossing plate")
        L=float(np.linalg.norm(pair[0][1]-pair[1][1]))
        for item,a,b in pair:
            require(L>lengths[item][0],"crossing axis direction")
            lengths[item]=(L,"whole split brace")
    return lengths


def box_limits(section,mat,length,limit):
    """GB 50017-2017 7.3.1 box compression wall and 7.2.1 / D.0.5 column.

    Ignore corner radii (conservative flat width), K=1.0. An aluminium
    member gets a separately labelled elastic plate screen with E scaling
    and an aluminium column curve. The steel rule is not an alloy approval.
    """
    require(section[0]=="HREC" and len(section)==7 and len(set(section[3:]))==1,
            "RHS wall check requires four equal flat walls")
    h,b,t=map(float,section[1:4])
    require(0<2*t<min(h,b) and min(length,limit,mat.fy_mpa,mat.E_mpa)>0,"invalid RHS")
    A,Iy,Iz,_=md.section(section)
    i=math.sqrt(min(Iy,Iz)/A)
    slender=length/i
    steel=mat.family=="steel"
    require(steel or mat.family=="aluminum","unsupported column material")
    flat=[(h-2*t)/t,(b-2*t)/t]
    # Table 7.2.1-1. For unequal wall classes retain the less favourable
    # class combined with the smaller principal radius. The shared helper's
    # "b" denotes an aluminium curve, so compute the steel b curve here.
    curve=("c" if min(flat)<=20. else "b") if steel else "a"
    if curve=="b":
        x=slender/math.pi*math.sqrt(mat.fy_mpa/mat.E_mpa)
        s=.965+.300*x+x*x
        phi=1.-.65*x*x if x<=.215 else 2./(s+math.sqrt(s*s-4*x*x))
    else:
        phi=column_stability_phi(slender,mat.E_mpa,mat.fy_mpa,curve)
    wall=40.*math.sqrt(235./mat.fy_mpa)*(1. if steel else math.sqrt(mat.E_mpa/206000.))
    return dict(family=mat.family,fy_mpa=mat.fy_mpa,design_limit_mpa=limit,
                clear_width_thickness=flat,wall_limit=wall,wall_ratio=max(flat)/wall,
                length_mm=length,area_mm2=A,i_min_mm=i,slenderness=slender,
                curve=curve,phi=phi,capacity_n=phi*A*limit)


def compression_length_check(member):
    """Screen steel compression members of these sub-60 m trusses as primary.

    GB 50017-2017 7.4.6(2). Use the same reduced resistance as the column
    check. Do not rely on classifying a diagonal as secondary bracing.
    """
    if member["family"]!="steel" or member["compression_n"]==0.:
        return dict(slenderness_limit=None,slenderness_ratio=None)
    ratio=member["column_ratio"]
    length=member["slenderness"]
    require(0.<length<math.inf and 0.<ratio<math.inf,"nonphysical compressed member")
    allowable=200. if ratio<=.5 else 150.
    return dict(slenderness_limit=allowable,slenderness_ratio=length/allowable)


def slenderness_screen(members):
    rows=[dict(r,**compression_length_check(r)) for r in members]
    loaded=[r for r in rows if r["slenderness_limit"] is not None]
    require(loaded,"empty steel compression inventory")
    outside=[r["part"] for r in loaded if r["slenderness_ratio"]>1.]
    return dict(checked=len(loaded),excluded=len(rows)-len(loaded),failed_parts=outside,
                maximum=max(loaded,key=lambda r:r["slenderness"]),
                critical=max(loaded,key=lambda r:r["slenderness_ratio"]),
                passed=not outside,engineering_release=False)


def member_checks(spec,layout,parts,g,resultants,labels):
    registry=spec.registry()
    lengths=_lengths(g,layout,parts)
    rows={}
    require(resultants.shape==(len(g["beams"]),2,3,len(labels)) and
            np.isfinite(resultants).all(),"incomplete signed forces")
    for j,e in enumerate(g["beams"]):
        item=e["part"]
        length,method=lengths[item]
        forces=resultants[j,0,0]
        require(np.max(abs(forces+resultants[j,1,0]))<1.e-4,"axial imbalance")
        i=int(forces.argmax())
        compression=max(0.,float(forces[i]))
        if item in rows and compression<=rows[item]["compression_n"]:
            continue
        limits=box_limits(e["section"],registry[e["grade"]],length,e["limit"])
        rows[item]=dict(part=item,kind=e["kind"],grade=e["grade"],element=j+1,
                        length_basis=method,compression_n=compression,state=labels[i],
                        column_ratio=compression/limits["capacity_n"],**limits)
    data=list(rows.values())
    for row in data:
        row.update(compression_length_check(row))
    steel=[r for r in data if r["family"]=="steel"]
    require(bool(steel) and len(data)==len(lengths),"missing steel checks")
    worst=max(data,key=lambda r:r["column_ratio"])
    plate=max(data,key=lambda r:r["wall_ratio"])
    slenderness=slenderness_screen(data)
    return dict(method="GB 50017-2017 7.3.1, 7.4.6(2) and D.0.5, K=1, weak radius, full nominal area",
                aluminium_method="E-scaled plate screen and curve a for T6, separate from steel checks",
                cuts=len(data),steel=len(steel),aluminium=len(data)-len(steel),
                states=len(labels),elements=len(g["beams"]),minimum_phi=min(r["phi"] for r in steel),
                governing_column=worst,governing_wall=plate,
                slenderness=slenderness,
                passed=slenderness["passed"] and max(worst["column_ratio"],plate["wall_ratio"])<=1.,
                members=data,engineering_release=False)


def _contact_system(g,basis,mode):
    """Condense free structure to guides X and seats Y. A spring seat has
    an extra contact point below the elastic support. Eliminate the upper
    point so that both rigid and elastic seats have the same Signorini law.
    """
    x=basis["dofs"][np.asarray(g["supports"])-1,0]
    y=basis["supp"]
    boundary=np.r_[x,y]
    free=np.setdiff1d(basis[mode][0],boundary)
    K,F=basis["K"],basis["F"]
    coupling=K[free][:,boundary].toarray()
    lift=splu(K[free][:,free].tocsc()).solve(coupling)
    H=K[boundary][:,boundary].toarray()-coupling.T@lift
    f=F[boundary]-lift.T@F[free]
    if g["spring"]:
        springs=g["spring"]*np.eye(len(y))
        link=np.vstack((H[:len(x),len(x):],-springs))
        C=H[len(x):,len(x):]+springs
        H[len(x):,:]=0.
        H[:len(x),len(x):]=0.
        H[len(x):,len(x):]=springs
        H-=link@np.linalg.solve(C,link.T)
        f=np.vstack((f[:len(x)],np.zeros_like(f[len(x):])))-link@np.linalg.solve(C,f[len(x):])
    return (H+H.T)*.5,f


def solve_stops(H,f,delta,gap):
    """Primal active set with bilateral guide limits and compression-only seats."""
    n=len(delta)
    low=np.r_[np.full(n,-gap),delta]
    high=np.r_[np.full(n,gap),np.full(n,np.inf)]
    u=low.copy()
    if sum(f[:n])>0.:
        u[:n]=gap
    fixed=low==high
    active=np.ones(2*n,dtype=bool)
    for _ in range(100):
        free=~active
        reaction=H@u-f
        if free.any():
            a=H[free][:,free]
            d=np.zeros_like(u)
            # Free rigid translation can remain when all guides are open.
            d[free]=np.linalg.lstsq(a,-reaction[free],rcond=1.e-9)[0]
            remainder=reaction[free]+a@d[free]
            if max(abs(remainder))>1.e-5:
                d[free]-=remainder*(2*gap+1)/max(abs(remainder))
            hit=free&((u+d<low-1.e-9)|(u+d>high+1.e-9))
            step=np.ones_like(u)
            if hit.any():
                ids=np.flatnonzero(hit)
                target=np.where(d[ids]>0,high[ids],low[ids])
                step[ids]=(target-u[ids])/d[ids]
                j=ids[step[ids].argmin()]
                u+=max(0.,step[j])*d
                u[j]=high[j] if d[j]>0 else low[j]
                active[j]=True
                continue
            u+=d
            reaction=H@u-f
        release=np.where(active&~fixed,np.where(u==low,-reaction,reaction),0.)
        if max(release)<1.e-5:
            require(np.all((u>=low-1.e-7)&(u<=high+1.e-7)) and
                    np.all(abs(reaction[free])<2.e-5),"unbalanced open contact")
            return u,reaction
        active[int(release.argmax())]=False
    raise ValueError("contact active set did not converge")


def support_audit(g,basis,fields,history,flange_gap,*,detailed=False):
    """Compare the linear seat reactions with unilateral equilibrium and
    progressively lost roller guidance up to actual wheel-flange contact.
    """
    n=len(g["supports"])
    columns=[list(g["cases"]).index(tag) for _,tag in history]
    U=master_displacements(basis,fields)
    original=(basis["K"]@U-basis["F"][:,columns])[basis["supp"]]
    systems={mode:_contact_system(g,basis,mode) for mode in ("walking","braking")}
    rows=[]
    signed=[]
    for gap in (0.,flange_gap/4,flange_gap/2,flange_gap):
        trials=[]
        for i,(settle,tag) in enumerate(history):
            H,F=systems[g["info"][tag]["boundary"]]
            delta=np.repeat((-1.)**np.arange(n//2),2)*settle
            u,reaction=solve_stops(H,F[:,columns[i]],delta,gap)
            seat=reaction[n:]
            require(abs(seat.sum()-original[:,i].sum())<.01 and min(seat)>-2.e-5,
                    "seat force equilibrium")
            if detailed:
                opening=np.maximum(0.,u[n:]-delta)
                require(abs(seat*opening).max()<1.e-3 and
                        (gap==0. or abs(reaction[:n]*np.maximum(0.,gap-abs(u[:n]))).max()<1.e-3),
                        "guide or seat complementarity")
                signed.append(dict(state=f"{settle}/{tag}",gap_mm=float(gap),
                                    linear_seat_kn=(original[:,i]/1000.).tolist(),
                                    seat_kn=(seat/1000.).tolist(),opening_mm=opening.tolist(),
                                    rail_kn=(seat.reshape(-1,2).sum(1)/1000.).tolist(),
                                    guide_kn=(reaction[:n]/1000.).tolist(),travel_mm=u[:n].tolist(),
                                    net_change_n=float(seat.sum()-original[:,i].sum())))
            trials.append(dict(state=f"{settle}/{tag}",min_seat_kn=min(seat)/1000.,
                               peak_guide_kn=max(abs(reaction[:n]))/1000.,
                               min_rail_kn=min(seat.reshape(-1,2).sum(1))/1000.,
                               peak_seat_change_kn=max(abs(seat-original[:,i]))/1000.,
                               open_seats=int(sum(u[n:]>delta+1.e-6)),
                               uplift_mm=float(max(0.,max(u[n:]-delta))),
                               travel_mm=max(abs(u[:n]))))
        rows.append(dict(gap_mm=gap,states=len(trials),open_states=sum(t["open_seats"]>0 for t in trials),
                         worst_seat=min(trials,key=lambda t:t["min_seat_kn"]),
                         worst_rail=min(trials,key=lambda t:t["min_rail_kn"]),
                         max_guide=max(t["peak_guide_kn"] for t in trials),
                         max_uplift_mm=max(t["uplift_mm"] for t in trials),
                         max_change_kn=max(t["peak_seat_change_kn"] for t in trials)))
    passed=bool(original.min()>0 and rows[0]["max_change_kn"]<1.e-5 and
                not any(row["open_states"] for row in rows))
    result=dict(method="static condensation, unilateral Y, symmetric X stops per guide",
                linear_min_kn=original.min()/1000.,linear_tension_states=int(sum(original.min(0)<0)),
                min_linear_by_state_kn=(original.min(0)/1000.).tolist(),
                flange_gap_mm=flange_gap,scenarios=rows,passed=passed,engineering_release=False)
    if detailed:
        result.update(seat_node_ids=list(g["supports"]),signed=signed)
    return result
