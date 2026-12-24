"""Displacement submodelling of the controlling welded portal T. Local x,y,z parallel to vehicle."""
from collections import defaultdict
import numpy as np
from .ansys_verifier import BASE,JOBS,reader,solve,ac,sha,read,seal,require,obj,ref,hashes


def boundary():
    folder=BASE/(JOBS[2]+"_COMPOSITE")
    g=read(folder/"graph.json")
    report=read(folder/"audit.json")
    require(sha(folder/"static0.rst")==report["files_sha256"]["static0.rst"] and
            seal(g)==report["graph_sha256"],"parent mismatch")
    rst=reader.read_binary(str(folder/"static0.rst"))
    xyz=np.array(g["nodes"])
    x0=np.array([g["rails"][-1],-1050.,-650.])
    # Same portal and truss face as Stage A. It need no longer control global stress.
    origin=xyz.tolist().index(x0.tolist())+1
    design=g["design"]
    ids=[xyz.tolist().index((x0+[dx,0,0]).tolist())+1 for dx in (-330,330)]
    start=next(i for i,j in g["rigid"] if j==origin and xyz[i-1,1]>x0[1])
    ids.append(next(b["j"] for b in g["beams"] if b["kind"]=="portal leg" and b["i"]==start))
    cuts=xyz[np.array(ids)-1]-x0
    require(cuts.shape==(3,3) and np.allclose(cuts[:2,1:],0) and cuts[2,1]>150,"cut locations")
    states={}
    for j,c in enumerate(report["cases"]):
        u=ac._dof(rst,j,len(xyz))
        states[c["case"]]=u[np.array(ids)-1]
    return obj(design=design,origin=x0,endpoints=ids,cuts=cuts,states=states,parent=sha(folder/"static0.rst"))


def axis(points,h):
    return np.r_[points[0],np.concatenate([np.linspace(a,b,int(np.ceil((b-a)/h))+1)[1:]
                                           for a,b in zip(points,points[1:])])]


def patch(b,h,extra):
    xl,xr=b["cuts"][:2,0]
    top=b["cuts"][2,1]
    v=b["design"]
    H,B,t=v["root_chord"]
    W,D,tleg=v["portal_leg"]
    joint=v["joint_details"]
    L=joint["length_mm"]/2
    db=joint["portal_cheek_doubler_mm"]*int(extra)
    dp=joint["portal_diaphragm_mm"]*int(extra)
    require(W==100 and B==D==80 and H==180 and t==16 and tleg==8 and
            xl==-330 and xr==330 and top==255,"unexpected cut dimensions")
    # Locate toes at the physical outer leg faces. Anchor all sampling paths
    # and the starts of the 1:3 tapers at identical coordinates on both grids.
    positive=[0,46,50,56.4,66,L-36,L,xr]
    x=axis([-q for q in positive[:0:-1]]+positive,h)
    z=axis([-40,-36,-32,-30,-20,-10,0,10,20,30,32,36,40],h)
    y=axis([-82,82],h)
    leg=axis([82,top],h)
    nodes={}
    elems=[]
    sections={}
    def surface(a,c,f,part,normal=1):
        lookup=[[nodes.setdefault(tuple(f(u,v)),len(nodes)+1) for v in c] for u in a]
        for i,u in enumerate(a[:-1]):
            base={"leg":tleg,"diaphragm":dp}.get(part,t)
            layer=0.
            if db and part in ("crown","wall"):
                layer=round(min(db,max(0,(L-abs(.5*(u+a[i+1])))/3)),8)
            # Shell reference stays on the original wall mid-surface.
            key=base+layer,-normal*layer/2
            sec=sections.setdefault(key,len(sections)+1)
            for j in range(len(c)-1):
                ids=[lookup[i][j],lookup[i+1][j],lookup[i+1][j+1],lookup[i][j+1]]
                elems.append((part,sec,ids))
    surface(x,z,lambda u,v:(u,82,v),"crown",-1)
    surface(x,z[2:-2],lambda u,v:(u,-82,v),"floor")
    for sign in (-1,1):
        surface(x,y,lambda u,v:(u,v,32*sign),"wall",sign)
        surface(leg,z[1:-1],lambda u,v:(46*sign,u,v),"leg")
        surface(x[abs(x)<=46],leg,lambda u,v:(u,v,36*sign),"leg")
        if dp:
            surface(y,z[2:-2],lambda u,v:(50*sign,u,v),"diaphragm")
    added=((2*H+B)*db*(2*L-3*db)+2*(H-2*t)*(B-2*t)*dp)*7.85e-6
    require(len(elems)>=35000,"shell resolution")
    xyz=np.array(list(nodes))
    edges=[np.flatnonzero(xyz[:,k]==pos) for k,pos in ((0,xl),(0,xr),(1,top))]
    def displacement(U):
        # Exact cut stations coincide with global beam nodes. Rigid cross-section kinematics.
        return np.vstack([np.c_[v[:3]+np.cross(v[3:],xyz[ix]-p),np.tile(v[3:],(len(ix),1))]
                          for ix,p,v in zip(edges,b["cuts"],U)])
    return xyz,elems,np.concatenate(edges),{k:displacement(U) for k,U in b["states"].items()},added,sections


def deck(xyz,elems,edges,steps,sections):
    lines=["/BATCH","/TITLE,Portal T | engineering_release: false","/PREP7","/NOPR","ET,1,SHELL181",
        "KEYOPT,1,3,2","KEYOPT,1,8,0","MP,EX,1,206000","MP,PRXY,1,0.30"]
    for (t,off),j in sections.items():
        lines += [f"SECTYPE,{j},SHELL",f"SECDATA,{t},1,0,5",
                  f"SECOFFSET,USER,{off}" if off else "SECOFFSET,MID"]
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
    xyz,elems,edges,states,added,sections=patch(b,h,extra)
    job=f"MFG_34_0M_FLAGSHIP_SHELL_{round(h*100)}_DETAIL{int(extra)}"
    folder=solve(job,deck(xyz,elems,edges,states,sections),dict(b,h=h,extra=extra),live)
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
            np.array_equal(rst.time_values,np.arange(1,len(states)+1)),"shell mesh")
    # Same physical paths on both designs, both skins. x runs along the chord.
    adjacency=defaultdict(list)
    for e,(part,sec,ids) in enumerate(elems):
        if part=="crown":
            for j,i in enumerate(ids):
                adjacency[tuple(xyz[i-1])].append((e,j))
    probes=[]
    for sign in (-1,1):
        for z in range(-30,31,10):
            for offset in (6.4,16):
                cells=adjacency[(sign*(50+offset),82,z)]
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
    normal=np.array(series)[[i for i,k in enumerate(states) if not k.startswith("LC5")],:,:,0]
    skin,path=np.unravel_index(np.ptp(normal,axis=0).argmax(),normal.shape[1:])
    history=dict(zip([k for k in states if not k.startswith("LC5")],normal[:,skin,path]))
    report=obj(batch=folder.name,files_sha256=hashes(folder),cases=cases,warning_count=0,error_count=0,
        shell181=n,h=h,reinforced=bool(extra),added_kg=added,hotspot_mpa=max(c["hotspot_mpa"] for c in cases),
        raw_peak_mpa=max(c["raw_peak_mpa"] for c in cases),hotspot_tensors=series,
        fatigue=ref.fatigue(history),history=history,skin=int(skin),path=int(path))
    del rst
    return obj(result=report,archive=ac.archive(folder,report,live))

LEVELS=(3.1,2.6)

if __name__=="__main__":
    for extra in (1,0):
        for h in LEVELS:
            r=audit(h,extra,True)["result"]
            print(r["batch"],r["shell181"],r["hotspot_mpa"],r["fatigue"]["delta_mpa"],flush=True)
