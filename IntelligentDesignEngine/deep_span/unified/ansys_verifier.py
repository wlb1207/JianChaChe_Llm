"""Read AP214 cut geometry into a rigid-offset beam idealisation. N, mm, tonne."""
from pathlib import Path
import subprocess
import sys
import numpy as np
from scipy.spatial import cKDTree
from ansys.mapdl import reader
from .. import ansys_compiler as ac
from ..ansys_compiler import read, put, sha, seal, require, encode
from ..mfg.run_mfg_v2_showcase import BRIEFS, EVIDENCE, paths
from ..p3.semantic_contract import obj
from ..p4.submodel_p4 import check_log, ref
from .genome import ROOT,VehicleDesign
from .loads_gb3811 import load_book
import re

JOBS=[k.upper()+("_NOMINAL" if "34" in k else "") for k in BRIEFS]
JOBS.insert(3,"MFG_34_0M_FLAGSHIP_MPP")
BASE=ROOT/"ansys"
G=9.80665
CHORD=("root chord","mid chord","outer chord")
FRAME=("ring rail","landing rail","tower post","base sill","ring tie","hatch trim","landing bearer","base tie")
KINDS=CHORD+FRAME+("tier diagonal","floor joist","lower tie","vertical web","gravity diagonal",
       "bottom X","tray joist","portal leg","H160 header","H200 header","tray stringer","sway X","knee","P16 post","P16 rail","P16 return")


def line(p,mpp):
    k=p["kind"]
    if p["section"].startswith("CHS"):
        _,a,v,r,ri=p["cut_geometry"]
        a=np.array(a)
        ri+=.3*mpp
        kg=np.linalg.norm(v)*np.pi*(r*r-ri*ri)*7.85e-6
        return obj(id=p["id"],kind=k,a=a,b=a+v,z=[0.,0.,1.],section=["CTUBE",ri,r,64],mass=kg,mat=1)
    _,pts,v,_=p["cut_geometry"]
    a=np.mean(pts,axis=0)
    b=a+v
    orient=np.subtract(pts[-1],pts[0])
    if k=="knee":
        x,y,z=pts[0]
        a=np.array([pts[2][0]+v[0]/2,y-350,z])
        b=np.array([x+v[0]/2,y,pts[1][2]])
        orient=np.array([1.,(a[0]-b[0])/350,0])
        dims=[p["volume_mm3"]/12/np.linalg.norm(b-a),12.]
        kind="RECT"
    elif k in ("bottom X","sway X"):
        kind="RECT"
        th=6 if k=="bottom X" else 10
        dims=[p["volume_mm3"]/th/np.linalg.norm(b-a),th]
    else:
        w,h,t=map(float,p["section"].split()[1].split("x"))
        t-=.3*mpp
        if k in ("H160 header","H200 header"):
            kind,dims="I",[w,w,h,t,t,t]
            orient=np.array([0,1.,0])
        else:
            kind,dims="HREC",[w,h,t,t,t,t]
    L=np.linalg.norm(b-a)
    n=(b-a)/L
    z=orient-(orient@n)*n
    z/=np.linalg.norm(z)
    if kind=="HREC":
        area=w*h-(w-2*t)*(h-2*t)
    elif kind=="I":
        area=2*w*t+(h-2*t)*t
    else:
        area=np.prod(dims)
    mat=2 if p["material"]=="6061-T6" else 1
    kg=L*area*(2.70e-6 if mat==2 else 7.85e-6)
    require(mpp or abs(kg-p["total_mass_kg"])<.001,"member mass "+p["id"])
    return obj(id=p["id"],kind=k,a=a,b=b,z=z,section=[kind,*dims],mass=kg,mat=mat)


def mesh(items,rails,mpp):
    members=[line(p,mpp) for p in items if p["kind"] in KINDS and
             (p["kind"]!="landing rail" or p["section"]=="RHS 60x60x4")]
    # Equivalent equal-volume constant-width strips end at the centroids of
    # the linear thickness ramps. Eccentric plate lines are tied at each station.
    for p in items:
        if p["kind"] not in ("flange doubler","cheek doubler"):
            continue
        _,corners,vec,_=p["cut_geometry"]
        points=np.vstack((corners,np.array(corners)+vec))
        length,h,w=np.ptp(points,axis=0)
        center=(points.min(0)+points.max(0))/2
        dx=np.array([length-3*min(h,w),0.,0.])/2
        require(abs(2*dx[0]*h*w*7.85e-6-p["total_mass_kg"])<.0001,"plate volume")
        members.append(obj(id=p["id"],kind=p["kind"],a=center-dx,b=center+dx,
            z=[0.,0.,1.],section=["RECT",h,w],mass=p["total_mass_kg"],mat=1))
    A,B=np.array([[r["a"],r["b"]] for r in members]).transpose(1,0,2)
    D=B-A
    L=np.linalg.norm(D,axis=1)
    tags=[r["kind"] for r in members]
    cuts=[[0.,1.] for _ in members]
    links=[]
    def station(j,t):
        u=min(cuts[j],key=lambda u:abs(t-u))
        if abs(u-t)*L[j]<15:
            return (j,u)
        cuts[j].append(t)
        return (j,t)
    def project(i,end,allowed,tol):
        p=A[i]+end*D[i]
        t=np.clip(np.sum((p-A)*D,axis=1)/L**2,0.,1.)
        ds=np.linalg.norm(A+t[:,None]*D-p,axis=1)
        j=min((j for j,k in enumerate(tags) if j!=i and k in allowed),key=lambda j:ds[j])
        if ds[j]<=tol:
            links.append(((i,end),station(j,t[j])))
        else:
            raise ValueError(f"joint {tags[i]} {end} -> {tags[j]} {ds[j]} {p}")
    for i,k in enumerate(tags):
        if k=="root chord" and A[i,1]==-1050:
            for r in rails:
                if A[i,0]+340<r<B[i,0]-340:
                    for delta in (-330,330):
                        station(i,(r+delta-A[i,0])/L[i])
        if k in ("flange doubler","cheek doubler"):
            j=min((j for j,k2 in enumerate(tags) if k2=="root chord"),
                  key=lambda j:np.linalg.norm(A[j]+D[j]*np.clip((A[i]-A[j])@D[j]/L[j]**2,0,1)-A[i]))
            for t in (0.,.5,1.):
                r=(A[i,0]+D[i,0]*t-A[j,0])/D[j,0]
                require(0<r<1,"doubler outside root")
                links.append((station(i,t),station(j,r)))
            continue
        if k=="tray stringer":
            for j,tag in enumerate(tags):
                if tag not in ("lower tie","tray joist"):
                    continue
                t=(A[j,0]-A[i,0])/D[i,0]
                if 0<=t<=1:
                    links.append((station(i,t),station(j,(A[i,2]-A[j,2])/D[j,2])))
            continue
        if k=="sway X":
            project(i,0,("floor joist",),80)
            project(i,1,("floor joist",),80)
            continue
        if k in CHORD:
            for e in (0,1):
                project(i,e,CHORD+("tower post",),120)
        elif k=="base sill":
            for t in (40/1500,1-40/1500):
                station(i,t)
        elif k in ("H160 header","H200 header"):
            for z in (-845,845):
                station(i,(z+1040)/2080)
        elif k=="tower post":
            project(i,0,("base sill",),60)
        elif k=="portal leg":
            project(i,0,CHORD,125)
            project(i,1,("H160 header","H200 header"),150 if D[i,0] else 90)
        elif k=="knee":
            project(i,0,("portal leg",),90)
            project(i,1,("H160 header","H200 header"),150 if D[i,0] else 90)
        else:
            allowed={"vertical web":CHORD,"gravity diagonal":CHORD,
                "bottom X":("lower tie",),"lower tie":CHORD,"tray joist":CHORD,
                "floor joist":("vertical web",),"ring rail":("tower post",),
                "landing rail":("tower post",),"tier diagonal":("tower post",),
                "ring tie":("tower post",),"base tie":("base sill",),
                "landing bearer":("landing rail","tower post"),
                "hatch trim":("ring rail","ring tie","hatch trim"),
                "P16 post":("tower post","ring tie"),"P16 rail":("P16 post",),
                "P16 return":("P16 post",)}[k]
            for e in ((0,) if k=="P16 post" else (0,1)):
                project(i,e,allowed,190)
    nodes={}
    index={}
    beams=[]
    for i,m in enumerate(members):
        ids=[]
        for t in sorted(cuts[i]):
            p=tuple(np.round(A[i]+D[i]*t,7))
            index[i,t]=nodes.setdefault(p,len(nodes)+1)
            ids.append(index[i,t])
        for j,h in zip(ids,ids[1:]):
            beams.append(obj(i=j,j=h,part=m["id"],kind=m["kind"],section=m["section"],z=m["z"],mat=m["mat"]))
    xyz=np.array(list(nodes))
    parent={}
    def root(i):
        while i in parent:
            i=parent[i]
        return i
    for a,b in links:
        i,j=root(index[a]),root(index[b])
        if i!=j:
            parent[i]=j
    rigid={i:root(i) for i in parent}
    header_y={round(float(A[i,0]),7):round(float(A[i,1]),7)
              for i,k in enumerate(tags) if k in ("H160 header","H200 header")}
    supports=[nodes[(round(x,7),header_y.get(round(x,7),-365.),z)] for x in rails for z in (-845.,845.)]
    require(not set(supports)&set(rigid),"dependent support")
    masters=sorted(set(nodes.values())-set(rigid))
    tree=cKDTree(xyz[np.array(masters)-1])
    masses=np.zeros(len(nodes))
    effective={m["id"]:m["mass"] for m in members}
    ledger=[]
    tray_nodes=sorted({root(b[k]) for b in beams if b["kind"]=="tray stringer" for k in ("i","j")})
    for p in items:
        m=effective.get(p["id"],p["total_mass_kg"]*(1.05 if mpp and
            (p["group"][:2] in ("04","05") or "grate" in p["kind"]) else 1))
        pos=p["centroid_mm"]
        dist,ix=tree.query(pos,k=4)
        weights=1/np.maximum(dist,1.)**2
        weights/=weights.sum()
        allocation=[(masters[i],float(w)) for i,w in zip(ix,weights)]
        if p["kind"] in ("trim ballast","ballast tray","end stop","retainer angle web","retainer angle cap"):
            ix=[i for i in tray_nodes if abs(xyz[i-1,0]-pos[0])<=1600]
            require(ix,"unsupported tray")
            allocation=[(i,1/len(ix)) for i in ix]
        beam=p["id"] in effective
        if not beam:
            for i,w in allocation:
                masses[i-1]+=w*m
        ledger.append(obj(id=p["id"],beam=beam,kg=m,pos=pos,distribution=allocation))
    return obj(nodes=xyz,beams=beams,rigid=sorted(rigid.items()),supports=supports,
               masses=masses,ledger=ledger,kg=sum(p["kg"] for p in ledger),members=len(members))


def compile_model(job):
    name=next(k for k in BRIEFS if job.startswith(k.upper()))
    case=read(EVIDENCE)["cases"][name]
    step,bom,_=paths(name)
    raw=read(bom)
    require(sha(step)==case["cad"]["step_sha256"]==raw["step_sha256"],"STEP binding")
    mpp=job.endswith("MPP")
    l=case["layout"]
    fields=case["parsed"]["fields"]
    model=mesh(raw["items"],l["rails"],mpp)
    v=VehicleDesign(**case["stock"])
    require(v.digest()==raw["design_sha256"] and v.fields==fields,"vehicle binding")
    return build(model,v,l,raw["items"],job,mpp,sha(step),sha(bom))


def build(model,v,l,items,job,mpp=False,step=None,bom=None):
    cases,info=load_book(model,v,l,items,mpp)
    x=model["nodes"][:,0]
    a,b=l["rails"][::len(l["rails"])-1]
    return dict(model,job=job,step=step,bom=bom,cad_kg=sum(p["total_mass_kg"] for p in items),
        design=v.record(),design_sha256=v.digest(),wheel_limit_kn=v.fields["wheel_kn"],
        span=v.fields["span_mm"],rails=l["rails"],cases=cases,info=info,
        arms=[a-min(x),max(x)-b],engineering_release=False)


def deck(m):
    rows=["/BATCH","/TITLE,Unified | engineering_release: false","! "+seal(m),"/PREP7","/NOPR",
          "ET,1,BEAM188","KEYOPT,1,3,2","ET,2,MASS21","KEYOPT,2,3,2",
          "MP,EX,1,206000","MP,PRXY,1,0.3","MP,DENS,1,7.85E-9","MP,EX,2,69000","MP,PRXY,2,0.33","MP,DENS,2,2.7E-9","TYPE,1"]
    def node(i,p):
        rows.append(f"N,{i},"+",".join(f"{x:.9f}" for x in p))
    for i,p in enumerate(m["nodes"],1):
        node(i,p)
    secs={}
    for e,b in enumerate(m["beams"],1):
        key=tuple(b["section"])
        if key not in secs:
            sid=secs[key]=len(secs)+1
            rows+= [f"SECTYPE,{sid},BEAM,{key[0]}","SECDATA,"+",".join(map(str,key[1:]))]
        n=len(m["nodes"])+e
        node(n,m["nodes"][b["i"]-1]+1000*np.asarray(b["z"]))
        rows+=[f"MAT,{b['mat']}",f"SECNUM,{secs[key]}",f'EN,{e},{b["i"]},{b["j"]},{n}']
    rows+=["TYPE,2"]
    for i,kg in enumerate(m["masses"],1):
        if kg:
            rows+=[f"R,{i},{kg/1000:.14E}",f"REAL,{i}",f"E,{i}"]
    rows += [f"CERIG,{a},{b},ALL" for b,a in m["rigid"]]
    for i in m["supports"]:
        rows+= [f"D,{i},UY,0",f"D,{i},UX,0"]
    rows+= [f'D,{m["supports"][0]},UZ,0',"ALLSEL,ALL","/GOPR","FINISH"]
    def load(f,n):
        lines=["/NOPR","FDELE,ALL,ALL",f"TIME,{n}"]
        for i,j in zip(*np.where(abs(f)>1.e-9)):
            lines.append(f'F,{i+1},{("FX","FY","FZ","MX","MY","MZ")[j]},{f[i,j]:.14E}')
        return lines+["/GOPR","SOLVE"]
    rows+=ac._static("OFF")
    for i,f in enumerate(m["cases"].values(),1):
        rows+=load(f,i)
    rows+=["FINISH","/COPY,frame,rst,,static0,rst","/POST1","FILE,static0,rst","SET,FIRST",
           "*GET,totkg,ELEM,0,MTOT,X","*CFOPEN,mass,txt","*VWRITE,totkg","(E25.16)","*CFCLOS","FINISH"]
    for mode in ("modal","buckle"):
        rows+=ac._static("ON")+load(m["cases"]["LC3+"],1)
        rows+=["FINISH",f"/COPY,frame,rst,,{mode}pre,rst","/SOLU"]
        if mode=="modal":
            rows+=["ANTYPE,MODAL,NEW","PSTRES,ON","LUMPM,OFF","MODOPT,LANB,12",
                   "MXPAND,12,,,YES","SOLVE","FINISH","/COPY,frame,rst,,modal,rst"]
        else:
            rows+=["ANTYPE,BUCKLE,NEW","BUCOPT,LANB,4,0,1E5,RANGE","MXPAND,4,,,YES","SOLVE","FINISH"]
    return ("\n".join(rows+["/EXIT,NOSAVE",""])).encode("ascii")


def batch_folder(job):
    suffix="_XY" if job==JOBS[1] else "_COMPOSITE" if "34_0M" in job else ""
    return BASE/(job+suffix)


def solve(job,raw,metadata,live):
    folder=batch_folder(job)
    if live and not folder.exists():
        ac.status()
        require(sys.executable and Path(sys.executable)==ac.fem.PYTHON and folder.parent==BASE,"solver path")
        ac.prior.storage().nt.real_directory(BASE,create=True)
        folder.mkdir()
        scratch=folder/"scratch"
        scratch.mkdir()
        put(folder/"frame.inp",raw)
        put(folder/"graph.json",metadata)
        cmd=[str(ac.fem.EXE),"-b","-p","ansys","-np","2","-smp","-s","noread","-dir",str(folder),
             "-j","frame","-i",str(folder/"frame.inp"),"-o",str(folder/"frame.out")]
        with ac.fem._lock():
            proc=subprocess.run(cmd,cwd=folder,env=ac.prior.isolated_env(scratch),
                stdin=subprocess.DEVNULL,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        put(folder/"launch.json",obj(command=cmd,exit_code=proc.returncode,workdir=str(folder),
            exe_sha256=sha(ac.fem.EXE),input_sha256=sha(folder/"frame.inp")))
    require((folder/"frame.inp").read_bytes()==raw and seal(read(folder/"graph.json"))==seal(metadata),"binding")
    check_log(folder)
    return folder


def hashes(folder):
    return {f.name:sha(f) for f in sorted(folder.iterdir()) if f.suffix in
            (".rst",".out",".err",".json",".inp",".txt") and f.stem in
            ("static0","modal","bucklepre","modalpre","frame","launch","graph","mass") and
            (f.suffix!=".out" or f.stem=="frame")}


def audit(job,live=False):
    m=compile_model(job)
    folder=solve(job,deck(m),m,live)
    ac.fem.check_log(folder)
    xyz=m["nodes"]
    n=len(xyz)
    def binary(stem):
        return reader.read_binary(str(folder/(stem+".rst")))
    rst=binary("static0")
    require(np.array_equal(rst.time_values,np.arange(1,len(m["cases"])+1)) and
            np.allclose(xyz,rst.mesh.nodes[:n],atol=1.e-6,rtol=0) and
            dict(rst.mesh.ekey)=={1:188,2:21},"native inventory")
    mass=float(np.loadtxt(folder/"mass.txt"))*1000
    require(abs(mass/m["kg"]-1)<1.e-5 and (job.endswith("MPP") or
            abs(mass/m["cad_kg"]-1)<.005),"mass mismatch")
    cases=[]
    material_max=[0.,0.]
    joint=(0,)
    for k,(label,F) in enumerate(m["cases"].items()):
        u=ac._dof(rst,k,n)
        rf,nid,dof=rst.nodal_reaction_forces(k)
        require(set(nid)==set(m["supports"]),"support set")
        net=F.copy()
        net[nid-1,dof-1]+=rf
        residual=np.r_[net[:,:3].sum(0),(net[:,3:]+np.cross(xyz,net[:,:3])).sum(0)]
        require(abs(residual[:3]).max()<.1 and abs(residual[3:]).max()<50,
                f"equilibrium {label} {residual}")
        y=(net-F)[np.array(m["supports"])-1,1]
        rails=y.reshape(-1,2).sum(1)/1000
        ems=ac.fem._read_elements(rst,k,"EMS",len(m["beams"]))
        peak=(0,)
        for i,(beam,r) in enumerate(zip(m["beams"],ems),1):
            for j,end in ((30,"i"),(35,"j")):
                s=float(ref.nominal(r[j:j+5]))
                mi=beam["mat"]-1
                material_max[mi]=max(material_max[mi],s)
                hit=(s,i,beam[end],beam["kind"],k)
                peak=max(peak,hit)
                if beam["kind"] in CHORD+("portal leg","knee","H160 header"):
                    joint=max(joint,hit)
        cases.append(obj(case=label,set=k+1,sene_nmm=(u*F).sum()/2,residual=residual,
            rail_kn=rails,**limits(u[:,1],m),k_ot=m["info"][label]["k_ot"],min_contact_kn=y.min()/1000,wheel_n=max(y)*1.15/4,
            peak=peak,uy_mm=abs(u[:,1]).max(),tip_mm=abs(u[abs(xyz[:,0])>m["span"]/2,1]).max(),
            mid_mm=abs(u[abs(xyz[:,0])<m["span"]*.05,1]).max()))
        if label=="LC3+":
            for stem in ("modalpre","bucklepre"):
                require(abs(ac._dof(binary(stem),0,n)-u).max()<1.e-5,"prestress state")
    modes=binary("modal").time_values
    buck=binary("frame").time_values
    require(len(modes)==12 and min(modes)>0 and len(buck)==4 and min(buck)>0,"eigenvalues")
    def maximum(key):
        return max(x[key] for x in cases)
    ratios=participation(folder,modes)
    report=obj(batch=job,empf_pct=ratios,material_peak_mpa=material_max,
        in_band=[int(i+1) for i,f in enumerate(modes) if 1.5<=f<=3],
        tip_ratio=maximum("arm_ratio"),mid_ratio=maximum("bay_ratio"),graph_sha256=seal(m),files_sha256=hashes(folder),step=m["step"],bom=m["bom"],
        error_count=0,warning_count=0,beam188=len(m["beams"]),mass21=int(np.count_nonzero(m["masses"])),
        mass_kg=mass,cad_kg=m["cad_kg"],delta_pct=100*(mass/m["cad_kg"]-1),
        cases=cases,frequencies_hz=modes,lambda_cr=buck,tip_mm=maximum("tip_mm"),mid_mm=maximum("mid_mm"),
        wheel_n=maximum("wheel_n"),wheel_limit_kn=m["wheel_limit_kn"],stress_mpa=maximum("peak")[0],
        min_rail_kn=min(min(c["rail_kn"]) for c in cases),min_contact_kn=min(c["min_contact_kn"] for c in cases),
        uy_mm=maximum("uy_mm"),deflection_per_mille=1000*maximum("uy_mm")/m["span"],critical=joint,
        critical_xyz=xyz[joint[2]-1],max_force_n=max(abs(c["residual"][:3]).max() for c in cases),
        max_moment_nmm=max(abs(c["residual"][3:]).max() for c in cases))
    del rst
    ticket=ac.archive(folder,report,live)
    return obj(result=report,archive=ticket)

def limits(y,g):
    x=g["nodes"][:,0]
    rails=g["rails"]
    tip=max(abs(y[x<rails[0]]).max()*250/g["arms"][0],
            abs(y[x>rails[-1]]).max()*250/g["arms"][1])
    mid=max(abs(y[(x>=a)&(x<=b)]).max()*400/(b-a) for a,b in zip(rails,rails[1:]))
    return dict(arm_ratio=tip,bay_ratio=mid)


def participation(folder,modes):
    log=(folder/"frame.out").read_text("ascii",errors="ignore")
    columns=[]
    for axis in "XYZ":
        block=re.search(r"PARTICIPATION FACTOR CALCULATION [*]+ +"+axis+r" +DIRECTION",log)
        require(block,"missing participation")
        rows=[line.split() for line in log[block.end():].splitlines()[3:15]]
        require([int(r[0]) for r in rows]==list(range(1,13)) and
                np.allclose([float(r[1]) for r in rows],modes,rtol=1.e-5),"modal order")
        columns.append([100*float(r[7]) for r in rows])
    return np.array(columns).T
