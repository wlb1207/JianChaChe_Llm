"""Force-driven shoulder T joint. N, mm, MPa. Signed structural stress, not notch stress."""
from types import FunctionType, SimpleNamespace
from collections import defaultdict
import re
import numpy as np
from ansys.mapdl import reader
from ... import p16_submodel_verify as ref
from .flagship_e2e import ROOT, NOMINAL, ac, require, obj, seal, read, LOCK

BASE = "FLAGSHIP_34M_SUBMODEL_BASE"
REINFORCED = "FLAGSHIP_34M_SUBMODEL_REINFORCED"
STATIONS = (.4,.7,1.,1.4,2.,3.)
STATES = ("LC1","LC2","LC5","LC8","LC9")


def extract(folder,g,r,audit):
    """Highest nominal extreme fibre stress at a shoulder in the global compression case."""
    gov = audit["cases"][audit["governing"]]
    path = folder/(gov["rst"]+".rst")
    require(not g.spec.stays and ac.sha(path)==audit["files_sha256"][path.name],"parent RST")
    rst = reader.read_binary(str(path))
    enum,stress,_ = rst.element_solution_data(gov["set"]-1,"EMS")
    candidates = []
    for p in g.members:
        if p.group!="portal_frame":
            continue
        for m in g.members:
            if m.group=="lower_chord" and p.ni in (m.ni,m.nj):
                j = 30 if m.ni==p.ni else 35
                candidates.append((float(ref.nominal(stress[m.id-1][j:j+5])),p.ni,m.id,p.id))
    require(len(candidates)==8,"shoulder geometry")
    nominal,node,beam,post = max(candidates)
    arms = [m for m in g.members if node in (m.ni,m.nj)]
    left, = [m for m in arms if m.group=="lower_chord" and m.nj==node]
    right, = [m for m in arms if m.group=="lower_chord" and m.ni==node]
    for m in (left,right,g.members[post-1]):
        require(m.material=="Q355B" and m.alpha_j==1 and
                m.profile==LOCK[m.design_key.split(".",1)[-1] if m.id==post else "root.lower_chord"],
                "cut section")
    rows = {}
    for idx,c in enumerate(audit["cases"]):
        lc = c["case"]
        if lc not in STATES and lc!=gov["case"]:
            continue
        require(c["rst"]==gov["rst"] and lc==r.cases[idx].name,"set mismatch")
        ids,end,_ = rst.element_solution_data(c["set"]-1,"ENF")
        actions = {}
        for m in arms:
            require(ids[m.id-1]==enum[m.id-1]==m.id,"ENF index")
            k = 0 if m.ni==node else 6
            actions[m.id] = end[m.id-1][k:k+6].astype(float)
        ext = r.cases[idx].forces.reshape(-1,6)[node-1]
        residual = sum(actions.values())+ext
        require(ref.small(residual),f"cut closure {residual}")
        other = ext+sum(v for i,v in actions.items() if i not in (left.id,right.id,post))
        rows[lc] = obj(set=c["set"],left=actions[left.id],right=actions[right.id],
                       branch=actions[post],other=other,external=ext,residual=residual,
                       end_actions={str(i):v for i,v in actions.items()})
    return obj(cases=rows,governing=gov["case"],node=node,
            origin=g.nodes[node-1].xyz,nominal_mpa=nominal,beam=beam,post=post,
            left=left.id,right=right.id,rst_sha256=ac.sha(path),order=["N","Vy","Vz","Mx","My","Mz"])


def mesh(name):
    model = ref.Patch(name)
    t = 20 if name==REINFORCED else 12
    model.thickness = {1:12,2:t}
    def ticks(knots,h):
        return ref.merge(*(ref.grid(a,b,h) for a,b in zip(knots,knots[1:])))
    hot = sorted({120+q*w for w in (12,20) for q in STATIONS})
    pos = ref.merge(ticks([0,70,114],6),ticks([114,120]+hot,3),ticks([180,240,420],9))
    x = ref.merge(pos,[-i for i in pos])
    y = ref.grid(-94,94,6)
    z = ticks([-94,-74,0,74,94],3)
    for a,b in ((-420,-240),(-240,240),(240,420)):
        model.sheet("face",2 if b==240 else 1,[v for v in x if a<=v<=b],z,
                    lambda i,j:(i,94,j),(0,1,0))
    model.sheet("bottom",1,x,z,lambda i,j:(i,-94,j),(0,-1,0))
    h = ref.grid(94,300,6)
    for sign in (-1,1):
        model.sheet("side",1,x,y,lambda i,j:(i,j,94*sign),(0,0,sign))
        model.sheet("post_x",1,h,[v for v in z if abs(v)<=74],
                    lambda i,j:(114*sign,i,j),(sign,0,0))
        model.sheet("post_z",1,[v for v in x if abs(v)<=114],h,
                    lambda i,j:(i,j,74*sign),(0,0,sign))
        for v in z:
            if abs(v)<=74:
                model.probes[sign,v] = [model.nodes[round(sign*(120+t*q),8),94,v] for q in STATIONS]
    return model


def tractions(model,parent,row):
    xyz = model.xyz
    x,y,z = xyz.T
    loads = {}
    for role,mask,axes in (
        ("right",x==420,(1,2)),("branch",y==300,(0,2)),
        ("other",(z==-94*np.sign(parent["origin"][2])) & (abs(x)<=70),(0,1))):
        points = xyz[mask]
        u,v = points[:,axes].T
        if role=="other":
            weights = ref.tributary(u)*ref.tributary(v)
        else:
            weights = ref.tributary(u)*(abs(v-v.mean())>=np.ptp(v)/2-1.e-6)
            weights += ref.tributary(v)*(abs(u-u.mean())>=np.ptp(u)/2-1.e-6)
        forces = ref.spread(points,np.array(row[role]),weights)
        loads.update(dict(zip(np.flatnonzero(mask)+1,forces)))
    return loads


def witnesses(model):
    return [nodes[j] for (_,v),nodes in model.probes.items() if abs(v) in (0,74) for j in (0,2)]


def deck(model,parent):
    lines = ["/BATCH","/TITLE,P4 shoulder | engineering_release: false",
             "! "+seal(parent),"/PREP7","/NOPR","ET,1,SHELL181","KEYOPT,1,3,2","KEYOPT,1,8,0",
             "MP,EX,1,206000","MP,PRXY,1,0.28"]
    for sec,t in model.thickness.items():
        lines += [f"SECTYPE,{sec},SHELL",f"SECDATA,{t},1,0,5",
                  "SECOFFSET,USER,4" if t==20 else "SECOFFSET,MID"]
    for (x,y,z),n in model.nodes.items():
        lines.append(f"N,{n},{x},{y},{z}")
    lines += ["TYPE,1","MAT,1"]
    last = None
    for eid,(_,sec,ids) in enumerate(model.elements,1):
        if sec!=last:
            lines.append(f"SECNUM,{sec}")
            last = sec
        lines.append(f"EN,{eid},"+",".join(map(str,ids)))
    lines += ["NSEL,S,LOC,X,-420","D,ALL,ALL,0","ALLSEL,ALL","/GOPR","FINISH",
              "/SOLU","ANTYPE,STATIC,NEW","NLGEOM,OFF","EQSLV,SPARSE","NSUBST,1",
              "KBC,1","OUTRES,ALL,NONE","OUTRES,NSOL,ALL","OUTRES,RSOL,ALL",
              "OUTRES,STRS,ALL","OUTRES,ESOL,ALL"]
    count = len(parent["cases"])
    for step,(lc,row) in enumerate(parent["cases"].items(),1):
        lines += [f"/COM,{lc} set {step}","/NOPR","ALLSEL,ALL","FDELE,ALL,ALL",f"TIME,{step}"]
        for node,f in sorted(tractions(model,parent,row).items()):
            for dof,value in zip(("FX","FY","FZ"),f):
                lines.append(f"F,{node},{dof},{value:.15E}")
        lines += ["/GOPR","SOLVE"]
    lines += ["FINISH"]+ac._energy("frame",count,len(model.elements))
    lines += ["/POST1","/NOPR","RSYS,0","SHELL,TOP","*CFOPEN,probe,txt"]
    for step in range(1,count+1):
        lines += ["ALLSEL,ALL",f"SET,{step},1"]
        for nid in witnesses(model):
            lines += [f"*GET,sp,NODE,{nid},S,X",f"*VWRITE,{float(step)},{float(nid)},sp",
                      "(F5.0,F12.0,E25.16)"]
    lines += ["*CFCLOS","ALLSEL,ALL","/GOPR","FINISH","/EXIT,NOSAVE"]
    return ("\n".join(lines)+"\n").encode("ascii")


def check_log(folder):
    info = read(folder/"launch.json")
    require(info["exit_code"]==0 and not info["engineering_release"] and
            info["exe_sha256"]==ac.sha(ac.fem.EXE) and info["workdir"]==str(folder)
            and info["input_sha256"]==ac.sha(folder/"frame.inp")
            and not (folder/"frame.lock").exists(),"launcher")
    log = "\n".join((folder/f).read_text("ascii",errors="replace") for f in ("frame.out","frame.err"))
    require("ANSYS RUN COMPLETED" in log and re.search(r"Release:\s+Release 18\.0\s+Build:\s+18\.0",log)
            and not re.search(r"\*\*\*\s*(ERROR|WARNING|FATAL)\s*\*\*\*|negative pivot|zero pivot|"
                              r"small equation solver pivot|unconstrained model|rigid body motion|"
                              r"solution has not converged|command is ignored",log,re.I),"solver status")
    for name in ("ERROR","WARNING"):
        counts = re.findall(rf"NUMBER OF {name}\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)",log,re.I)
        require(counts and max(map(int,counts))==0,name)


def solve(name,parent,live):
    model = mesh(name)
    raw = deck(model,parent)
    folder = ROOT/"batches"/(name+"_ESOL")
    f = ac.launch
    launcher = FunctionType(f.__code__,dict(f.__globals__,ROOT=ROOT,apdl=lambda g,r:raw,
                            fem=SimpleNamespace(**dict(vars(ac.fem),check_log=check_log))),f.__name__)
    for attempt in range(4):
        if live and not folder.exists():
            try:
                launcher(folder,SimpleNamespace(to_json=lambda:ac.encode(parent).decode()),None)
            except ValueError as ex:
                if "v180 exit 7" not in str(ex):
                    raise
        if read(folder/"launch.json")["exit_code"]!=7:
            break
        require("ANSYS license not available" in (folder/"frame.out").read_text(errors="replace")
                and not list(folder.glob("*.rst")),"non-license failure")
        folder = folder.parent/(name+"_ESOL_RETRY"+str(attempt+1))
    require((folder/"frame.inp").read_bytes()==raw and seal(read(folder/"graph.json"))==seal(parent),
            "submodel regeneration")
    check_log(folder)
    return model,folder



def history(profiles):
    # LC5 is incremental. Superpose the signed LC1 field before forming ranges.
    return {("LC1+LC5" if k=="LC5" else k):v+(profiles["LC1"] if k=="LC5" else 0.)
            for k,v in profiles.items()}


def critical(profiles):
    fields = history(profiles)
    hot = {k:ref.extrapolate(v[0],v[2]) for k,v in fields.items()}
    case = max(hot,key=lambda k:abs(hot[k]))
    return obj(profile=fields[case],peak_case=case,peak_mpa=abs(hot[case]),signed=hot,
               fatigue=ref.fatigue(hot))


def audit(model,folder,parent):
    rst = reader.read_binary(str(folder/"frame.rst"))
    count = len(parent["cases"])
    xyz = model.xyz
    n = len(model.elements)
    require(np.array_equal(rst.time_values,np.arange(1,count+1)) and dict(rst.mesh.ekey)=={1:181}
            and np.array_equal(rst.mesh.nnum,np.arange(1,len(xyz)+1))
            and np.allclose(rst.mesh.nodes,xyz,rtol=0,atol=1.e-6),"submodel mesh")
    require(len(rst.mesh.elem)==n and rst.materials[1]["EX"]==206000
            and rst.materials[1]["PRXY"]==.28,"section material")
    for sec,t in model.thickness.items():
        require(rst.section_data[sec][3]==t,"thickness")
    adjacent = defaultdict(list)
    for e in rst.mesh.elem:
        i = e[8]-1
        label,sec,ids = model.elements[i]
        require(e[0]==e[1]==1 and e[3]==sec and tuple(e[10:14])==ids,"element drift")
        if label=="face":
            # The oriented element's local y lies along global X.
            require(xyz[ids[1]-1,0]==xyz[ids[0]-1,0],"element axes")
            for j,node in enumerate(ids):
                adjacent[node].append((i,j+4,1))
    indices = {v:tuple(np.array(adjacent[v]).T) for nodes in model.probes.values() for v in nodes}
    require(all(len(i[0])==4 for i in indices.values()),"incomplete toe path")
    probes = np.loadtxt(folder/"probe.txt").reshape(count,-1,3)
    table = np.loadtxt(folder/"frame_sene.txt").reshape(count,n,3)
    fixed = np.flatnonzero(xyz[:,0]==-420)+1
    cases,fields = [],{}
    for step,(lc,row) in enumerate(parent["cases"].items()):
        val,nid,dof = rst.nodal_reaction_forces(step)
        require(len(val)==6*len(fixed) and set(nid)==set(fixed),"support constraints")
        rf = np.zeros((len(xyz),6))
        rf[nid-1,dof-1] = val
        reaction = ref.v6(rf[:,:3].sum(0),np.cross(xyz,rf[:,:3]).sum(0)+rf[:,3:].sum(0))
        residual = reaction+row["right"]+row["branch"]+row["other"]
        require(ref.small(residual) and ref.small(reaction-row["left"]),"reaction mismatch")
        enum,s,_ = rst.element_solution_data(step,"ENS")
        enum2,eng,_ = rst.element_solution_data(step,"ENG")
        energy = np.array([v[1] for v in eng],dtype=float)
        diff = abs(energy-table[step,:,2]).sum()/abs(energy).sum()
        require(np.array_equal(enum,enum2) and np.array_equal(enum,np.arange(1,n+1))
                and np.array_equal(enum,table[step,:,1]) and (table[step,:,0]==step+1).all()
                and energy.sum()>0 and diff<1.e-12,"energy mismatch")
        data = np.asarray(s,dtype=float).reshape(n,8,6)
        sx = {v:float(data[idx].mean()) for v,idx in indices.items()}
        error = max(abs(sx[v]-u) for v,u in zip(witnesses(model),probes[step,:,2],strict=True))
        require(np.array_equal(probes[step,:,1],witnesses(model)) and (probes[step,:,0]==step+1).all()
                and error<1.e-5,f"POST1 surface {error}")
        fields[lc] = {key:np.array([sx[v] for v in nodes]) for key,nodes in model.probes.items()}
        cases.append(obj(case=lc,set=step+1,sene_nmm=energy.sum(),sene_relative_l1=diff,
                         residual=residual,reaction=reaction,post1_error_mpa=error))
    paths = {f"{side:+d}/{z:g}":critical({k:v[side,z] for k,v in fields.items()})
             for side,z in model.probes}
    peak = max(paths,key=lambda k:paths[k]["peak_mpa"])
    worst = max(paths,key=lambda k:paths[k]["fatigue"]["delta_mpa"])
    files = ("frame.inp","frame.out","frame.err","frame.rst","probe.txt","frame_sene.txt",
             "launch.json","graph.json")
    return obj(batch=folder.name,error_count=0,warning_count=0,cases=cases,paths=paths,
               peak=peak,worst=worst,nodes=len(xyz),elements=n,wall_mm=model.thickness[2],
               stations=STATIONS,added_kg=(model.thickness[2]-12)*480*188*7.85e-6,
               files_sha256={f:ac.sha(folder/f) for f in files})


def compare(parent_tuple,live):
    parent = extract(*parent_tuple)
    rows = {}
    for name in (BASE,REINFORCED):
        model,folder = solve(name,parent,live)
        result = audit(model,folder,parent)
        ticket = ac.archive(folder,result,live)
        rows[name] = dict(result,archive=ticket,audit=seal(result))
    a,b = rows[BASE],rows[REINFORCED]
    def peak(r):
        return r["paths"][r["peak"]]["peak_mpa"]
    def fatigue(r):
        return r["paths"][r["worst"]]["fatigue"]["Z14"]
    return obj(parent=parent,rows=rows,reduction_pct=100*(1-peak(b)/peak(a)),
               gain_pct=100*(fatigue(b)["safety_factor"]/fatigue(a)["safety_factor"]-1),
               life_index_ratio=fatigue(b)["equivalent_cycles"]/fatigue(a)["equivalent_cycles"])

