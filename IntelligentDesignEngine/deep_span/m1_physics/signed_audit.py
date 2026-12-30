"""Per-state R2 force, equilibrium and section witnesses for both solvers."""
import hashlib
import math
import numpy as np

from ..ansys_compiler import require
from .loads_extended import JOINT_STEP_MM,PHI4,TRAVEL_M_S
from .native import anchors,states


def wind_book(g):
    working=[abs(row["wind_n"]) for row in g["info"].values() if row["kind"]!="LC5"]
    parked=[abs(row["wind_n"]) for row in g["info"].values() if row["kind"]=="LC5"]
    return dict(work_n=max(working),park_n=max(parked),travel_m_s=TRAVEL_M_S,
                joint_step_mm=JOINT_STEP_MM,impact=PHI4,parking_impact=1.,
                model="GB/T 3811-2008 Eq. 9 and 14, Tables 16/17, stepped screen approximation",
                screens=g["wind_screens"],single_shadow=g["silhouette"],
                engineering_release=False)


def force_digest(F):
    return hashlib.sha256(np.asarray(F,dtype="<f8").tobytes()).hexdigest()


def static_cases(g,history,modal,live,seats,resultants):
    tower=np.array([i for i,e in enumerate(g["beams"]) if e["kind"]=="tower post"])
    moments=np.hypot(resultants[tower,:,1],resultants[tower,:,2])
    live_by_name={v["state"]:v for v in live}
    out=[]
    for k,(d,tag) in enumerate(history):
        name=f"{d}/{tag}"
        info=g["info"][tag]
        F=g["cases"][tag]
        moment=(np.cross(g["nodes"],F[:,:3])+F[:,3:]).sum(0)
        i,end=np.unravel_index(moments[:,:,k].argmax(),moments.shape[:2])
        t=dict(moment_knm=moments[i,end,k]/1.e6,element=int(tower[i]+1),end="IJ"[end],
               member=g["beams"][tower[i]]["part"],case=name)
        out.append(dict(state=name,boundary=info["boundary"],force_sha256=force_digest(F),
                        force_n=F[:,:3].sum(0),moment_nmm=moment,settlement_mm=d,
                        wind_n=info["wind_n"],impact=info["impact"],tower=t,
                        seat_kn=seats[k],stress_mpa=modal["nominal"][:,:,k].max(),
                        live=live_by_name.get(name)))
    return out


def deck_loads(g,raw,static):
    """Replay the emitted APDL loads and constraints. Compare every nodal
    component, not only the six resultants. Include both modal preloads
    and the repeated static load preceding each buckling solve.
    """
    lines=raw.decode("ascii").split("FDELE,ALL,ALL\n")[1:]
    sequence=states(g)
    requested=[(d,key,g["info"][key]["boundary"]) for d,key in sequence]
    requested+= [(0,"RATED",mode) for mode in ("walking","braking")]+requested
    require(len(lines)==len(requested) and len(static)==len(sequence),
            "incomplete deck load sequence")
    labels=("FX","FY","FZ","MX","MY","MZ")
    worst=0.
    for index,(block,(d,key,mode)) in enumerate(zip(lines,requested)):
        expected=g["cases"][key]
        actual=np.zeros_like(expected)
        vertical={}
        braked=[]
        for line in block[:block.index("\nSOLVE")].splitlines():
            if line.startswith("F,"):
                _,node,component,value=line.split(",")
                i,j=int(node)-1,labels.index(component)
                require(0<=i<len(actual) and actual[i,j]==0.,"duplicated or invalid nodal load")
                actual[i,j]=float(value)
            elif line.startswith("D,"):
                _,node,dof,value=line.split(",")
                if dof=="UY":
                    vertical[int(node)]=float(value)
                else:
                    require(dof=="UZ" and float(value)==0.,"unexpected restraint")
                    braked.append(int(node))
        require(braked==(g["supports"][:1] if mode=="walking" else g["supports"])
                and vertical=={node:d*(-1)**(j//2) for j,node in enumerate(anchors(g))},
                "restraint or settlement mismatch")
        error=float(abs(actual-expected).max())
        worst=max(worst,error)
        require(error<=1.01e-9 and np.isfinite(actual).all(),"deck force or moment mismatch")
        if index<len(sequence):
            require(static[index]["state"]==f"{d}/{key}" and
                    static[index]["force_sha256"]==force_digest(expected),"M2 load order or bytes")
    return dict(static=len(sequence),modal=2,buckling=len(sequence),blocks=len(lines),
                max_nodal_abs_n_or_nmm=worst,passed=True,engineering_release=False)


def static_agreement(static,report):
    """The native reader independently validates signed RST reactions and equilibrium."""
    require(len(static)==len(report["cases"]),"static count")
    checks=[]
    def error(x,y):
        require(min(x,y)>0 and math.isfinite(x+y),"invalid signed comparison")
        return 100*abs(x/y-1.)
    for a,b in zip(static,report["cases"]):
        require(a["state"]==b["case"] and a["impact"]==b["impact"]
                and a["wind_n"]==b["wind_n"] and a["boundary"]==b["boundary"]
                and bool(a["live"])==("live" in b),"unmatched signed load")
        residual=np.abs(b["residual"])
        checks.append(dict(state=a["state"],stress_error_pct=error(a["stress_mpa"],b["stress_mpa"]),
                           seat_error_pct=error(a["seat_kn"],min(b["seat_kn"])),
                           residual_n=max(residual[:3]),residual_nmm=max(residual[3:]),
                           live_max_delta_mm=(max(abs(a["live"][k]-b["live"][k])
                                            for k in ("arm_mm","bay_mm")) if a["live"] else None)))
    maxima={k:max(t[k] for t in checks if t[k] is not None) for k in checks[0] if k!="state"}
    require(maxima["residual_n"]<.1 and maxima["residual_nmm"]<50.,"RST imbalance")
    return dict(states=len(checks),maxima=maxima,checks=checks,engineering_release=False)
