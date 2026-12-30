"""Discrete concept search, followed by exact reimport validation."""
from dataclasses import replace
from .genome import VehicleDesign,JointDetails,ROOT,CATALOG,require,read,Path
from .ansys_verifier import mesh,build
from .fast_solver import evaluate
from ..mfg.mfg_assembly import assembly
from ..mfg.walkability_gate import bounds
from ..mfg.nl_design_cli import intake,BRIEFS
import numpy as np


def takeoff(parts):
    out=[]
    for p in sorted(parts,key=lambda p:p["group"]):
        if p["group"][:2] in ("10","11"):
            continue
        typ,a,d,*extra=p["shape"]
        if typ=="block":
            vol=np.prod(d)
        elif typ in ("round","pipe"):
            vol=np.pi*np.linalg.norm(d)*(extra[0]**2-extra[1]**2)
        else:
            def area(a):
                return abs(np.cross(a,np.roll(a,1,axis=0)).sum(0)@d)/2
            vol=area(a)-sum(map(area,extra[0]))
        rho={"Q355B":7.85,"Q460C":7.85,"304_SS":7.93,"6061-T6":2.70,"6082-T6":2.70,"G10":1.85,"EPDM":1.15}[p["material"]]
        out.append(dict(p,cut_geometry=p["shape"],centroid_mm=np.mean(bounds(p),0),
                        total_mass_kg=vol*rho*1.e-6,volume_mm3=vol))
    return out


def trial(v,mpp=False):
    l=v.layout()
    items=takeoff(assembly(v,l)["parts"])
    return build(mesh(items,l["rails"],mpp),v,l,items,"trial",mpp)


def seeds():
    a,b,c,d=[intake(k,v,False)["fields"] for k,v in BRIEFS.items()]
    return [VehicleDesign(a,ballast_layers=3,truss_depth_mm=1820),
            VehicleDesign(b,portal_style="a_frame",root_chord=(160,80,10),outer_chord=(120,80,6),truss_depth_mm=1850),
            VehicleDesign(c,root_chord=(200,80,16),mid_chord=(160,80,8),outer_chord=(140,80,8),
                web_section=(50,80,8),portal_leg=(140,80,10),truss_depth_mm=1900,
                joint_details=JointDetails(12,12,540,0)),
            VehicleDesign(d,3,root_chord=(180,80,10),mid_chord=(140,80,8),outer_chord=(120,80,6),
                web_section=(50,80,6),lower_tie=(100,80,8),ballast_layers=6,truss_depth_mm=1850)]


def options():
    a,b,c,d=seeds()
    for v in [replace(a,portal_leg=(160,80,12),root_chord=(200,80,14),outer_chord=(160,80,10),
            truss_depth_mm=1650,web_section=(50,80,10),lower_tie=(100,80,8),ballast_layers=0,joint_details=JointDetails(sway_frame_bays=100)),
            replace(b,root_chord=(100,80,6),mid_chord=(100,80,4),outer_chord=(100,80,4),lower_tie=(60,50,4),
               portal_leg=(100,80,6),web_section=(50,80,4),truss_depth_mm=1900,ballast_layers=2,bottom_bays="landing"),
            replace(c,root_chord=(180,80,16),mid_chord=(120,80,6),outer_chord=(100,80,5),
               portal_leg=(100,80,8),web_section=(50,80,4),lower_tie=(60,50,4),bottom_bays="landing"),
            replace(d,root_chord=(120,80,6),mid_chord=(100,80,5),outer_chord=(100,80,5),
               portal_leg=(100,80,6),web_section=(50,80,4),truss_depth_mm=1900,ballast_layers=1,bottom_bays="landing")]:
        yield v

def select(i):
    from .fast_solver import sensitivity
    from ..ansys_compiler import put
    key=list(BRIEFS)[i]
    a,b,c,d=options()
    seeds4=[replace(a,root_chord=(180,80,12),portal_leg=(140,80,10),
                    lower_tie=(80,80,6),outer_chord=(140,80,8)),
            replace(b,bottom_bays="staggered",ballast_layers=1),
            c,d]
    v=seeds4[i]
    g=trial(v)
    sens=sensitivity(g)
    # Prefer the next catalog gauge towards higher f2 for short bridges,
    # lower f2 for long bridges. Both neighbors remain available at boundaries.
    direction=1 if (1 if i==0 else -1)*sens["wall"]["analytic"][1]>0 else -1
    H,B,t=v.root_chord
    stack=[v,seeds()[i]]
    walls=sorted(t2 for h,b,t2 in CATALOG["root_chord"] if h==H and b==B)
    j=walls.index(t)+direction
    if 0<=j<len(walls):
        stack.append(replace(v,root_chord=(H,B,walls[j])))
    stack.extend([
        [replace(v,lower_tie=(80,60,5)),replace(v,web_section=(50,80,8)),replace(v,joint_details=JointDetails())],
        [replace(v,ballast_layers=0),replace(v,portal_style="vertical"),replace(v,bottom_bays="odd_ramps"),replace(v,bottom_bays="ramps"),replace(v,root_chord=(100,80,8))],
        [replace(v,bottom_bays="ramps"),replace(v,root_chord=(180,80,14)),replace(v,root_chord=(200,80,16))],
        [replace(v,ballast_layers=0),replace(v,bottom_bays="ramps"),replace(v,mid_chord=(120,80,6))]
    ][i])
    records=[]
    visited=set()
    for candidate in stack:
        if candidate.digest() in visited:
            continue
        visited.add(candidate.digest())
        model=trial(candidate)
        r=evaluate(model)
        cases=r["cases"].values()
        freq=r["frequencies_hz"]
        mass=r["empf_pct"].max(1)
        margin=min(max(1.5-f,f-3) for j,f in enumerate(freq) if j==0 or mass[j]>=9)
        support=min(min(c["k_ot"]/c["k_required"],c["min_rail_kn"]/c["contact_floor_kn"],
                        v.fields["wheel_kn"]/c["peak_wheel_kn"]) for c in cases)
        ok=margin>.035 and support>=1 and r["stress_mpa"]<220 and max(r["arm_ratio"],r["bay_ratio"])<1
        # Prefer stiffness reserve at flagship roots. Price added steel explicitly.
        score=model["kg"]/1000+(.5,1,5,1)[i]*r["arm_ratio"]+r["stress_mpa"]/500
        if i==2:
            score+=80/candidate.root_chord[2]
        if i==1:
            ok=ok and candidate.portal_style=="a_frame"
        records.append(dict(design=candidate.record(),kg=model["kg"],stress=r["stress_mpa"],
                       arm=r["arm_ratio"],bay=r["bay_ratio"],modal_margin=margin,support=support,
                       score=score,feasible=bool(ok),freq=freq,empf_pct=r["empf_pct"]))
    selected=min((r for r in records if r["feasible"]),key=lambda r:r["score"])
    folder=ROOT/"xy_header_search"/"selection"
    folder.mkdir(exist_ok=True,parents=True)
    put(folder/(key+".json"),dict(design=selected["design"],candidates=records,sensitivity=sens,
                                   engineering_release=False))
    require(read(folder/(key+".json"))["design"]==read(Path(__file__).with_name("selection")/(key+".json"))["design"],"selection drift")
    print(key,selected["kg"],selected["modal_margin"],selected["design"]["root_chord"],flush=True)


def compile_cad(i):
    from ..mfg.run_mfg_v2_showcase import prepare,cad,contact
    k=list(BRIEFS)[i]
    folder,*_=prepare(k,BRIEFS[k],True)
    out=cad(folder,True)
    print(k,folder,out["internal"][:8],contact(folder,True)["sizes"][:8],flush=True)


if __name__=="__main__":
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(3) as pool:
        for result in pool.map(select,[2,0,1,3]):
            pass
    with cf.ThreadPoolExecutor(3) as pool:
        for result in pool.map(compile_cad,[2,0,1,3]):
            pass
