"""Displacement submodelling of the controlling welded portal T. Local x,y,z parallel to vehicle."""
from collections import defaultdict
import numpy as np
from .mfg_ansys_bridge import BASE,JOBS,reader,solve,ac,sha,read,seal,require,obj,ref,hashes


def boundary():
    folder=BASE/JOBS[2]
    g=read(folder/"graph.json")
    report=read(folder/"audit.json")
    require(sha(folder/"static0.rst")==report["files_sha256"]["static0.rst"] and
            seal(g)==report["graph_sha256"],"parent mismatch")
    rst=reader.read_binary(str(folder/"static0.rst"))
    peak,eid,origin,kind,_=report["critical"]
    require(kind=="root chord" and peak==report["stress_mpa"],"different controlling detail")
    xyz=np.array(g["nodes"])
    x0=xyz[origin-1]
    ids=sorted(b[q] for b in g["beams"] if b["kind"]=="root chord" and
               origin in (b["i"],b["j"]) for q in ("i","j") if b[q]!=origin)
    ids.sort(key=lambda i:xyz[i-1,0])
    start=next(i for i,j in g["rigid"] if j==origin and xyz[i-1,1]==x0[1]+50)
    ids.append(next(b["j"] for b in g["beams"] if b["kind"]=="portal leg" and b["i"]==start))
    cuts=xyz[np.array(ids)-1]-x0
    require(cuts.shape==(3,3) and np.allclose(cuts[:2,1:],0) and cuts[2,1]>150,"cut locations")
    states={}
    for j,c in enumerate(report["cases"]):
        u=ac._dof(rst,j,len(xyz))
        states[c["case"]]=u[np.array(ids)-1]
    return obj(origin=x0,endpoints=ids,cuts=cuts,states=states,parent=sha(folder/"static0.rst"))


def axis(points,h):
    return np.r_[points[0],np.concatenate([np.linspace(a,b,int(np.ceil((b-a)/h))+1)[1:]
                                           for a,b in zip(points,points[1:])])]


def patch(b,h,extra):
    xl,xr=b["cuts"][:2,0]
    top=b["cuts"][2,1]
    x=axis([xl,-120,-52,-49,-47,0,47,49,52,120,xr],h)
    z=axis([-37.5,-37,-30,-20,-10,0,10,20,30,37,37.5],h)
    y=axis([-47.5,47.5],h)
    leg=axis([47.5,top],h)
    nodes={}
    elems=[]
    added=0.
    def surface(a,c,f,part):
        nonlocal added
        lookup=[[nodes.setdefault(tuple(f(u,v)),len(nodes)+1) for v in c] for u in a]
        for i,u in enumerate(a[:-1]):
            for j,v in enumerate(c[:-1]):
                ids=[lookup[i][j],lookup[i+1][j],lookup[i+1][j+1],lookup[i][j+1]]
                sec=2 if part=="leg" else 1
                if part=="crown" and extra and -120<=u<120:
                    sec=3
                    added+=extra*(a[i+1]-u)*(c[j+1]-v)*7.85e-6
                elems.append((part,sec,ids))
    surface(x,z,lambda u,v:(u,47.5,v),"crown")
    surface(x,z,lambda u,v:(u,-47.5,v),"floor")
    for sign in (-1,1):
        surface(x,y,lambda u,v:(u,v,37.5*sign),"wall")
        surface(leg,z[1:-1],lambda u,v:(47*sign,u,v),"leg")
        surface(x[abs(x)<=47],leg,lambda u,v:(u,v,37*sign),"leg")
    require(len(elems)>=20000,"shell resolution")
    xyz=np.array(list(nodes))
    edges=[np.flatnonzero(xyz[:,k]==pos) for k,pos in ((0,xl),(0,xr),(1,top))]
    def displacement(U):
        # Exact cut stations coincide with global beam nodes. Rigid cross-section kinematics.
        return np.vstack([np.c_[v[:3]+np.cross(v[3:],xyz[ix]-p),np.tile(v[3:],(len(ix),1))]
                          for ix,p,v in zip(edges,b["cuts"],U)])
    return xyz,elems,np.concatenate(edges),{k:displacement(U) for k,U in b["states"].items()},added


def deck(xyz,elems,edges,steps,extra):
    lines=["/BATCH","/TITLE,Portal T | engineering_release: false","/PREP7","/NOPR","ET,1,SHELL181",
        "KEYOPT,1,3,2","KEYOPT,1,8,0","MP,EX,1,206000","MP,PRXY,1,0.30"]
    for j,t in enumerate([5,6,5+extra],1):
        lines += [f"SECTYPE,{j},SHELL",f"SECDATA,{t},1,0,5",
                  f"SECOFFSET,USER,{-extra/2}" if j==3 else "SECOFFSET,MID"]
    for i,p in enumerate(xyz,1):
        lines.append(f"N,{i},"+",".join(f"{v:.10f}" for v in p))
    last=0
    for i,(_,sec,ids) in enumerate(elems,1):
        if last!=sec:
            lines.append(f"SECNUM,{sec}")
            last=sec
        lines.append(f"EN,{i},"+",".join(map(str,ids)))
    lines+=["ALLSEL,ALL","/GOPR","FINISH","/SOLU","ANTYPE,STATIC,NEW","NLGEOM,OFF",
            "EQSLV,SPARSE","NSUBST,1","KBC,1","OUTRES,ALL,NONE","OUTRES,NSOL,ALL",
            "OUTRES,RSOL,ALL","OUTRES,STRS,ALL"]
    for k,u in enumerate(steps.values(),1):
        lines+=["/NOPR",f"TIME,{k}"]
        for i,values in zip(edges,u):
            for dof,v in zip(("UX","UY","UZ","ROTX","ROTY","ROTZ"),values):
                lines.append(f"D,{i+1},{dof},{v:.15E}")
        lines+=["/GOPR","SOLVE"]
    return ("\n".join(lines+["FINISH","/EXIT,NOSAVE",""])).encode("ascii")


def run(h,extra,live):
    b=boundary()
    xyz,elems,edges,states,added=patch(b,h,extra)
    job=f"MFG_34_0M_FLAGSHIP_SHELL_{int(h*10)}_PL{5+extra}_R2"
    folder=solve(job,deck(xyz,elems,edges,states,extra),dict(b,h=h,extra=extra),live)
    return folder,xyz,elems,edges,states,added


def mises(s):
    x,y,z,a,b,c=np.moveaxis(s,-1,0)
    return np.sqrt(.5*((x-y)**2+(x-z)**2+(y-z)**2)+3*(a*a+b*b+c*c))


def audit(h,extra,live=False):
    folder,xyz,elems,edges,states,added=run(h,extra,live)
    rst=reader.read_binary(str(folder/"frame.rst"))
    n=len(elems)
    require(dict(rst.mesh.ekey)=={1:181} and len(rst.mesh.elem)==n and
            np.allclose(xyz,rst.mesh.nodes,atol=1.e-6,rtol=0) and
            np.array_equal(rst.time_values,np.arange(1,13)),"shell mesh")
    # Same physical paths on both designs, both skins. x runs along the chord.
    adjacency=defaultdict(list)
    for e,(part,sec,ids) in enumerate(elems):
        if part=="crown":
            for j,i in enumerate(ids):
                adjacency[tuple(xyz[i-1])].append((e,j))
    probes=[]
    for sign in (-1,1):
        for z in range(-30,31,10):
            for offset in (2,5):
                cells=adjacency[(sign*(47+offset),47.5,z)]
                require(len(cells)==4,"toe path")
                probes.append(cells)
    ie,iv=np.asarray(probes).transpose(2,0,1)
    cases=[]
    series=[]
    for j,(label,bound) in enumerate(states.items()):
        rf,ids,dofs=rst.nodal_reaction_forces(j)
        require(len(rf)==6*len(edges) and set(ids)==set(edges+1),"boundary reactions")
        u=ac._dof(rst,j,len(xyz))
        require(abs(bound-u[edges]).max()<1.e-7,"boundary transfer")
        reactions=np.zeros_like(u)
        reactions[ids-1,dofs-1]=rf
        net=reactions[edges]
        residual=np.r_[net[:,:3].sum(0),(net[:,3:]+np.cross(xyz[edges],net[:,:3])).sum(0)]
        work=(net*bound).sum()/2
        require(work>0 and abs(residual[:3]).max()<1 and abs(residual[3:]).max()<1000,
                f"shell work/closure {work} {residual}")
        S=np.array(ac.fem._read_elements(rst,j,"ENS",n),float).reshape(n,8,6)
        samples=np.array([S[ie,iv+k].mean(axis=1).reshape(14,2,6) for k in (0,4)])
        toe=(5*samples[:,:,0]-2*samples[:,:,1])/3
        series.append(toe)
        cases.append(obj(case=label,set=j+1,residual=residual,sene_nmm=work,
                         raw_peak_mpa=mises(S).max(),hotspot_mpa=mises(toe).max()))
    # Range across the working states only, never the difference of unsigned Mises maxima.
    normal=np.array(series)[[i for i,k in enumerate(states) if "storm" not in k],:,:,0]
    skin,path=np.unravel_index(np.ptp(normal,axis=0).argmax(),normal.shape[1:])
    history=dict(zip([k for k in states if "storm" not in k],normal[:,skin,path]))
    report=obj(batch=folder.name,files_sha256=hashes(folder),cases=cases,warning_count=0,error_count=0,
        shell181=n,h=h,extra_mm=extra,added_kg=added,hotspot_mpa=max(c["hotspot_mpa"] for c in cases),
        raw_peak_mpa=max(c["raw_peak_mpa"] for c in cases),hotspot_tensors=series,
        fatigue=ref.fatigue(history),history=history,skin=int(skin),path=int(path))
    del rst
    return obj(result=report,archive=ac.archive(folder,report,live))
