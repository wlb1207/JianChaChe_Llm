"""P1-B native v180 compiler. One run per graph, archived only after readback.

For exact load parity use the complete P1-A nodal vectors, including the
tributary dead weight. No second application of gravity. Structural mass
remains distributed in BEAM188/SHELL181 for the eigenproblem. Regenerate
the mesh without slack ties, retaining their endpoint mass and applied loads.
"""
from __future__ import annotations
import gc
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import numpy as np
from .. import ROOT as REPO
from .. import _step2b_fem as fem
from .. import step3_benchmark_runner as prior
from .profiles import properties
from .loads_and_cost import materials, wheel_factor

ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_p1_20261223")
DOCS = REPO/"docs"
require = fem.require
sha = fem.file_sha


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",",":"), default=lambda x:x.tolist()).encode("utf8")


def seal(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def put(path, data):
    """Write once, or verify the byte-identical file during resumption."""
    raw = data if isinstance(data,bytes) else encode(data)
    if not os.path.lexists(path):
        fem._create(path,raw)
    require(not path.is_symlink() and path.read_bytes()==raw, "immutable file mismatch "+path.name)


def status():
    s = prior._archive_cli("--status")
    require(Path(s["runs"])==ROOT.parent and s["wlb"] and s["pending"]==0,"WLB disconnected or pending")
    return s


def section(p):
    if p.family in ("RHS","BOX"):
        w,f = (p.t,p.t) if p.family=="RHS" else (p.tw,p.tf)
        # Section width is local y, height local z. Side walls normal
        # to local y are the flanges in the inspection vehicle axes.
        return "HREC",(p.h,p.b,f,f,w,w)
    if p.family=="CHS":
        return "CTUBE",(p.d/2-p.t,p.d/2,48)
    if p.family=="CSOLID":
        return "CSOLID",(p.d/2,48,4)
    if p.family=="I":
        return "I",(p.b,p.b,p.h,p.tf,p.tf,p.tw)
    raise ValueError("unsupported section")


def groups(r):
    out = {}
    for j,mask in enumerate(r.active.T):
        out.setdefault(tuple(np.flatnonzero(~mask)),[]).append(j)
    # End with the operating topology. The separate LC5 proof load can
    # release the unloaded side of a tension-stayed structure.
    return sorted(out.items(),key=lambda row:0 in row[1])


def added(g,v,slack):
    masses = v.nodal_kg.copy()
    beam = np.array([q.area for q in v.sec])*v.length*v.rho
    beam[list(slack)] = 0.
    for col in v.ends.T:
        np.add.at(masses,col,-beam/2)
    for p,ids in zip(g.plates,v.corners):
        a,b,_,d = v.xyz[ids]
        volume = np.linalg.norm(b-a)*np.linalg.norm(d-a)*p.thickness_mm
        density = materials()[p.material]["densityKgPerM3"]*1.e-9
        masses[ids] -= volume*density*(.78 if p.deck_type=="steel_grating" else 1)/4
    require(masses.min()>-1.e-7,"mass inventory error")
    return [(i+1,m) for i,m in enumerate(masses) if m>1.e-7]


def mesh(g,v,slack):
    lines = ["/PREP7","/NOPR","ET,1,BEAM188","KEYOPT,1,3,2","ET,2,SHELL181",
             "KEYOPT,2,3,2","ET,3,MASS21","KEYOPT,3,3,2"]
    mats,sections = {},{}
    def mat(code,alpha=1.,density=1.):
        key = (code,alpha,density)
        if key not in mats:
            db = materials()[code]
            i = mats[key] = len(mats)+1
            lines.extend([f"MP,EX,{i},{db['elasticModulusMpa']*alpha:.14E}",
                          f"MP,PRXY,{i},{db['poissonRatio']}",
                          f"MP,DENS,{i},{db['densityKgPerM3']*density*1.e-12:.14E}"])
        return mats[key]

    def node(i,xyz):
        lines.append(f"N,{i},"+",".join(f"{x:.10f}" for x in xyz))

    for n in g.nodes:
        node(n.id,n.xyz)
    active = [i for i in range(len(g.members)) if i not in slack]
    lines.append("TYPE,1")
    count = len(g.nodes)
    for eid,i in enumerate(active,1):
        m = g.members[i]
        p = m.profile
        if p not in sections:
            sid = sections[p] = len(sections)+1
            typ,dims = section(p)
            lines.extend([f"SECTYPE,{sid},BEAM,{typ}","SECDATA,"+",".join(map(str,dims))])
        # BEAM188 orientation node defines the x-z plane. I has its
        # height in section z, HREC in y, so rotate I by a quarter turn.
        count += 1
        node(count,v.xyz[m.ni-1]+1000*v.basis[i,1 if p.family=="I" else 2])
        lines.extend([f"MAT,{mat(m.material,m.alpha_j)}",f"SECNUM,{sections[p]}",
                      f"EN,{eid},{m.ni},{m.nj},{count}"])
    lines.append("TYPE,2")
    tops = {}
    for eid,p in enumerate(g.plates,len(active)+1):
        grid = p.deck_type=="steel_grating"
        mid = mat(p.material,.28 if grid else 1.,.78 if grid else 1.)
        key = ("shell",mid,p.thickness_mm)
        if key not in sections:
            sid = sections[key] = len(sections)+1
            lines.extend([f"SECTYPE,{sid},SHELL",f"SECDATA,{p.thickness_mm},{mid},0,5","SECOFFSET,TOP"])
        for j in p.corner_node_ids:
            if j not in tops:
                count += 1
                tops[j] = count
                node(count,v.xyz[j-1]+[0.,100.,0.])
        lines.extend([f"MAT,{mid}",f"SECNUM,{sections[key]}",
                      f"EN,{eid},"+",".join(str(tops[j]) for j in p.corner_node_ids)])
    lines.extend(f"CERIG,{a},{b},ALL" for a,b in tops.items())
    # Put prescribed translations on bearing MASS21 nodes. Couple to
    # the physical endpoint, never impose a pair of quadratic beam end
    # displacements on a header with an unconstrained internal node.
    bearings = _bearings(g)
    for j,ref in bearings.items():
        node(ref,v.xyz[j-1])
        lines += [f"CE,NEXT,0,{j},UY,1,{ref},UY,-1",
                  f"CE,NEXT,0,{ref},UX,1,{j},UX,-1",f"CE,NEXT,0,{ref},UZ,1,{j},UZ,-1"]
    lines.append("TYPE,3")
    for i,(j,m) in enumerate(added(g,v,slack),1):
        lines.extend([f"R,{i},{m/1000:.14E}",f"REAL,{i}",f"E,{bearings.get(j,j)}"])
    lines.extend(["ALLSEL,ALL","/GOPR","FINISH"])
    return lines,active,sections,mats,tops


def _bearings(g):
    if len(g.layout.rail_positions_mm)<3:
        return {}
    first = len(g.nodes)+len(g.members)+4*len(g.plates)+1
    return {s.node_id:first+k for k,s in enumerate(g.supports)}


def _load(g,c,step):
    lines = [f"/COM, P1 {c.name}","/NOPR","ALLSEL,ALL","FDELE,ALL,ALL",f"TIME,{step}"]
    for s in g.supports:
        for d in s.restraints:
            u = c.prescribed[6*(s.node_id-1)+"XYZ".index(d[-1])]
            node = _bearings(g).get(s.node_id,s.node_id) if d=="UY" else s.node_id
            lines.append(f"D,{node},{d},{u:.14E}")
    for j in np.flatnonzero(c.forces):
        dof = ("FX","FY","FZ","MX","MY","MZ")[j%6]
        lines.append(f"F,{j//6+1},{dof},{c.forces[j]:.14E}")
    return lines+["/GOPR","SOLVE"]


def _static(pre):
    return ["/SOLU","ANTYPE,STATIC,NEW","NLGEOM,OFF",f"PSTRES,{pre}","EMATWRITE,YES",
            "LUMPM,OFF","EQSLV,SPARSE","NSUBST,1","KBC,1","OUTRES,ALL,ALL"]


def _energy(stem,sets,n,modal=False):
    return ["/POST1",f"FILE,{stem},rst","/NOPR",f"*CFOPEN,{stem}_sene,txt",
            f"*DO,istep,1,{sets}","ALLSEL,ALL","SET,1,istep" if modal else "SET,istep,1",
            "ETABLE,ERAS",f"ESEL,S,ELEM,,1,{n}","ETABLE,estore,SENE",
            f"*DO,ielem,1,{n}","*GET,enow,ELEM,ielem,ETAB,estore",
            "*VWRITE,istep,ielem,enow","(F5.0,F9.0,E25.16)","*ENDDO","*ENDDO","*CFCLOS",
            "/GOPR","ALLSEL,ALL","FINISH"]


def apdl(g,r):
    lines = ["/BATCH","/TITLE,Deep span P1-B | engineering_release: false","! "+g.sha256]
    for group,(slack,indices) in enumerate(groups(r)):
        if group:
            lines += ["/CLEAR,NOSTART"]
        model,active,_,_,_ = mesh(g,r.takeoff,slack)
        n = len(active)+len(g.plates)
        lines += model+_static("OFF")
        for step,j in enumerate(indices,1):
            lines += _load(g,r.cases[j],step)
        stem = f"static{group}"
        lines += ["FINISH",f"/COPY,frame,rst,,{stem},rst"]+_energy(stem,len(indices),n)
    require(0 in indices,"missing service topology")
    # Select the largest compressive chord force from native SMISC results.
    lines += ["/POST1",f"FILE,{stem},rst","/NOPR","worst=0","gov=1",
              f"*DO,ii,1,{len(indices)}","ALLSEL,ALL","SET,ii,1","ETABLE,ERAS",
              f"ESEL,S,ELEM,,1,{len(active)}","ETABLE,axial,SMISC,1"]
    for eid,i in enumerate(active,1):
        if g.members[i].group.endswith("_chord"):
            lines += [f"*GET,fn,ELEM,{eid},ETAB,axial","*IF,fn,LT,worst,THEN",
                      "worst=fn","gov=ii","*ENDIF"]
    lines += ["*ENDDO","ALLSEL,ALL","*GET,mtotx,ELEM,0,MTOT,X","*CFOPEN,govern,txt",
              "*VWRITE,gov,worst,mtotx","(F6.0,2E25.16)","*CFCLOS","/GOPR","FINISH"]
    # Separate independent prestress states to avoid reusing a modal
    # expansion's files for buckling.
    for kind in ("modal","buckle"):
        lines += _static("ON")
        for step,j in enumerate(indices,1):
            lines += [f"*IF,gov,EQ,{step},THEN",*_load(g,r.cases[j],1),"*ENDIF"]
        lines += ["FINISH",f"/COPY,frame,rst,,{kind}pre,rst","/SOLU"]
        lines += ["ANTYPE,MODAL,NEW","PSTRES,ON"] if kind=="modal" else ["ANTYPE,BUCKLE,NEW"]
        if _bearings(g):
            # Apply homogeneous incremental constraints AFTER changing the
            # analysis type, clearing the previous settlement load vector.
            refs = _bearings(g)
            lines += ["FDELE,ALL,ALL","DDELE,ALL,ALL"]
            for s in g.supports:
                for d in s.restraints:
                    node = refs[s.node_id] if d=="UY" else s.node_id
                    lines.append(f"D,{node},{d},0")
        if kind=="modal":
            lines += ["LUMPM,OFF","MODOPT,LANB,6",
                      "MXPAND,6,,,YES","SOLVE","FINISH","/COPY,frame,rst,,modal,rst"]
            lines += _energy("modal",6,n,True)
        else:
            lines += ["BUCOPT,LANB,4,0,1E5,RANGE","MXPAND,4,,,YES",
                      "SOLVE","FINISH"]
    lines += ["/POST1","FILE,frame,rst","SET,FIRST","*CFOPEN,buckle,txt",
              "*DO,ii,1,4","SET,1,ii","*GET,fac,ACTIVE,0,SET,TIME","*VWRITE,ii,fac",
              "(F5.0,E25.16)","*ENDDO","*CFCLOS","FINISH","/EXIT,NOSAVE"]
    return ("\n".join(lines)+"\n").encode("ascii")


def launch(folder,g,r):
    ar = prior.storage()
    require(Path(sys.executable)==fem.PYTHON and fem.EXE.is_file(),"requires project Python and v180")
    require(folder.parent.parent==ROOT and re.fullmatch(r"[A-Z0-9_]+",folder.name)
            and not os.path.lexists(folder),"outside run root or reused batch")
    ar.nt.check_volume("E:\\",ar.nt.SOURCE)
    ar.nt.real_directory(folder.parent,create=True)
    folder.mkdir()
    ar.nt.real_directory(folder)
    scratch = folder/"scratch"
    scratch.mkdir()
    put(folder/"graph.json",g.to_json().encode())
    put(folder/"frame.inp",apdl(g,r))
    cmd = [str(fem.EXE),"-b","-p","ansys","-np","2","-smp","-s","noread","-dir",str(folder),
           "-j","frame","-i",str(folder/"frame.inp"),"-o",str(folder/"frame.out")]
    with fem._lock():
        proc = subprocess.run(cmd,cwd=folder,env=prior.isolated_env(scratch),stdin=subprocess.DEVNULL,
                              capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    put(folder/"launch.json",dict(command=cmd,exit_code=proc.returncode,workdir=str(folder),
        exe_sha256=sha(fem.EXE),input_sha256=sha(folder/"frame.inp"),engineering_release=False))
    require(proc.returncode==0,f"v180 exit {proc.returncode}: {folder.name}")
    fem.check_log(folder)


def _rst(folder,stem,g,v,slack):
    from ansys.mapdl import reader
    path = folder/(stem+".rst")
    rst = reader.read_binary(str(path))
    _,ids,sections,mats,tops = mesh(g,v,slack)
    elements = {e[8]:e for e in rst.mesh.elem}
    n = len(g.nodes)
    masses = added(g,v,slack)
    require(len(elements)==len(ids)+len(g.plates)+len(masses) and
            dict(rst.mesh.ekey)=={1:188,2:181,3:21} and
            np.allclose(rst.mesh.nodes[:n],v.xyz,atol=1.e-6,rtol=0),"binary mesh")
    # v180 stores 159 words per material, not the legacy reader's 158.
    import struct
    base = int(rst._geometry_header["ptrMAT"])
    table = rst.read_record(base)
    require(len(table)==5+159*len(mats) and table[0]==-101,"v180 material record")
    with path.open("rb") as f:
        for (code,alpha,density),mid in mats.items():
            mat = materials()[code]
            rec = table[3+159*(mid-1):]
            require(rec[0]==mid,"material index")
            for j,expected in ((1,mat["elasticModulusMpa"]*alpha),(28,mat["poissonRatio"]),
                               (13,mat["densityKgPerM3"]*density*1.e-12)):
                f.seek(4*(base+int(rec[j])+202))
                value, = struct.unpack("<d",f.read(8))
                require(abs(value/expected-1)<1.e-9,"binary material")
    for p,sid in sections.items():
        row = rst.section_data[sid]
        if isinstance(p,tuple):
            require(row[0]==2 and row[6]==2 and row[3]==p[2] and row[30]==p[1],"shell offset")
            continue
        q = properties(p)
        moments = [q.iz,q.iy] if p.family=="I" else [q.iy,q.iz]
        require(np.allclose(row[[6,11,13]],[q.area,*moments],rtol=1.e-5),
                f"section {p.family} {row[[6,11,13]]} vs {[q.area,*moments]}")
    for eid,i in enumerate(ids,1):
        e,m = elements[eid],g.members[i]
        require(e[0]==mats[m.material,m.alpha_j,1.] and e[1]==1 and e[3]==sections[m.profile]
                and tuple(e[10:12])==(m.ni,m.nj) and e[13]==n+eid,"beam topology")
    for k,p in enumerate(g.plates,1):
        e = elements[len(ids)+k]
        require(e[1]==2 and tuple(e[10:14])==tuple(tops[i] for i in p.corner_node_ids),"shell topology")
    for k,(i,_) in enumerate(masses,1):
        e = elements[len(ids)+len(g.plates)+k]
        require(e[1]==3 and e[2]==k and e[10]==_bearings(g).get(i,i),"lumped mass location")
    return rst,ids


def _dof(rst,k,n):
    ids,u = rst.nodal_solution(k)
    require(np.array_equal(ids[:n],np.arange(1,n+1)) and np.isfinite(u).all()
            and abs(u[:n,:3]).max()>0,"incomplete native displacement")
    return u[:n]


def _energies(folder,stem,rst,g,ids):
    count = len(rst.time_values)
    n = len(ids)+len(g.plates)
    table = np.loadtxt(folder/(stem+"_sene.txt"))
    require(table.shape==(n*count,3) and np.array_equal(table[:,0],np.repeat(np.arange(1,count+1),n))
            and np.array_equal(table[:,1],np.tile(np.arange(1,n+1),count)),"SENE labels")
    shares,errors,totals = [],[],[]
    for k,row in enumerate(table[:,2].reshape(count,n)):
        eng = np.array([float(x[1]) for x in fem._read_elements(rst,k,"ENG",n)])
        err = abs(eng-row).sum()/abs(eng).sum()
        require(err<1.e-12 and eng.sum()>0,"ETABLE vs binary ENG")
        full = np.zeros(len(g.members)+len(g.plates))
        full[ids] = eng[:len(ids)]
        full[len(g.members):] = eng[len(ids):]
        shares.append(full/eng.sum())
        errors.append(err)
        totals.append(eng.sum())
    return np.asarray(shares),max(errors),totals


def _participation(log):
    columns = []
    for axis in "XYZ":
        part = re.split(r"PARTICIPATION FACTOR CALCULATION \*+\s+"+axis+r"\s+DIRECTION",log)
        require(len(part)==2,"modal participation "+axis)
        rows = [s.split() for s in part[1].splitlines()[:11] if re.match(r"^\s+[1-6]\s+",s)]
        require([x[0] for x in rows]==list("123456"),"missing mode direction")
        values = [float(x[-1]) for x in rows]
        require(min(values)>=0 and sum(values)<=1.0001,"invalid effective mass")
        columns.append(values)
    return np.array(columns).T


def _static_row(g,r,rst,k,j,ids,slack):
    c = r.cases[j]
    u = _dof(rst,k,len(g.nodes))
    values,nn,dd = rst.nodal_reaction_forces(k)
    refs = {ref:j for j,ref in _bearings(g).items()}
    nn = np.array([refs.get(i,i) for i in nn])
    expected = {(s.node_id,"XYZ".index(d[-1])+1) for s in g.supports for d in s.restraints}
    require(len(values)==len(expected) and set(zip(nn,dd))==expected,"reaction support set")
    require(np.allclose(u[nn-1,dd-1],c.prescribed[(nn-1)*6+dd-1],atol=1.e-8,rtol=0),
            "settlement not imposed")
    rf = np.zeros_like(u)
    rf[nn-1,dd-1] = values
    net = c.forces.reshape(-1,6)+rf
    residual = np.r_[net[:,:3].sum(0),(np.cross(r.takeoff.xyz,net[:,:3])+net[:,3:]).sum(0)]
    require(abs(residual[:3]).max()<.01 and abs(residual[3:]).max()<2.,f"equilibrium {c.name}: {residual}")
    ems = fem._read_elements(rst,k,"EMS",len(ids))
    axial = np.zeros(len(g.members))
    axial[ids] = [m[0] for m in ems]
    ties = []
    for i,m in enumerate(g.members):
        if m.mode=="tension_only":
            elong = (u[m.nj-1,:3]-u[m.ni-1,:3])@r.takeoff.basis[i,0]
            require(axial[i]>=0 and (i not in slack or elong<=1.e-7),"inconsistent native stay state")
            ties.append((m.id,i not in slack,axial[i],elong))
    y = rf[[s.node_id-1 for s in g.supports],1]
    wheel = y*wheel_factor(g)/[s.wheel_share for s in g.supports]
    layout = g.layout
    return dict(case=c.name,residual=residual,tip_mm=abs(u[np.array(layout.left_tip+layout.right_tip)-1,1]).max(),
                mid_mm=abs(u[np.array(layout.mid_nodes)-1,1]).max(),wheel_n=wheel.max(),support_n=y,
                stays=ties,compression_n=max(-axial[i] for i,m in enumerate(g.members)
                if m.group.endswith("_chord")),engineering_release=False),u


def audit(folder,g,r):
    prior.storage().nt.real_directory(folder)
    report = fem.check_log(folder)
    log = (folder/"frame.out").read_text("ascii",errors="replace")
    require("EIGENVALUES (LOAD MULTIPLIERS FOR BUCKLING)" in log,"no buckling solve")
    require((folder/"frame.inp").read_bytes()==apdl(g,r) and
            (folder/"graph.json").read_bytes()==g.to_json().encode() and
            report["executable_sha256"]==sha(fem.EXE),"stale solver binding")
    rows,disp = {},{}
    v = r.takeoff
    errors = []
    shares = np.zeros((len(r.cases),len(g.members)+len(g.plates)))
    for group,(slack,indices) in enumerate(groups(r)):
        stem = f"static{group}"
        rst,ids = _rst(folder,stem,g,v,slack)
        require(np.array_equal(rst.time_values,np.arange(1,len(indices)+1)),"static coverage")
        energy,err,totals = _energies(folder,stem,rst,g,ids)
        shares[indices] = energy
        errors.append(err)
        for k,j in enumerate(indices):
            rows[j],disp[j] = _static_row(g,r,rst,k,j,ids,slack)
            rows[j].update(sene_nmm=totals[k],rst=stem,set=k+1)
    gov,worst,mass = np.loadtxt(folder/"govern.txt")
    selected = indices[int(gov)-1]
    require(np.isclose(-worst,rows[selected]["compression_n"],rtol=1.e-6) and
            -worst>=max(x["compression_n"] for x in rows.values())-1.e-3,"wrong governing load")
    require(abs(mass*1000/v.mass_kg-1)<1.e-5,"native mass mismatch")
    for stem in ("modalpre","bucklepre"):
        pre,_ = _rst(folder,stem,g,v,slack)
        require(len(pre.time_values)==1 and
                abs(_dof(pre,0,len(g.nodes))-disp[selected]).max()<1.e-5,"prestress state")
    modal,ids = _rst(folder,"modal",g,v,slack)
    freq = modal.time_values
    require(len(freq)==6 and min(freq)>.05 and np.diff(freq).min()>=0,"missing modes")
    for k in range(6):
        _dof(modal,k,len(g.nodes))
    mode_energy,err,_ = _energies(folder,"modal",modal,g,ids)
    errors.append(err)
    buck,_ = _rst(folder,"frame",g,v,slack)
    factors = buck.time_values
    table = np.loadtxt(folder/"buckle.txt")
    require(len(factors)==4 and min(factors)>0 and np.diff(factors).min()>=0 and
            np.array_equal(table[:,0],np.arange(1,5)) and
            np.allclose(factors,table[:,1],rtol=1.e-10),"buckling readback")
    for k in range(4):
        _dof(buck,k,len(g.nodes))
    residuals = abs(np.array([x["residual"] for x in rows.values()]))
    results = [rows[j] for j in range(len(rows))]
    names = ["frame.inp","frame.out","frame.err","graph.json","launch.json","govern.txt","buckle.txt"]
    names += [p.name for p in folder.glob("*.rst")]+[p.name for p in folder.glob("*_sene.txt")]
    report.update(engineering_release=False,graph_sha256=g.sha256,files_sha256={k:sha(folder/k) for k in names},
        cases=results,frequencies_hz=freq,participation=_participation(log),mass_kg=mass*1000,
        tip_mm=max(x["tip_mm"] for x in results),mid_mm=max(x["mid_mm"] for x in results),
        wheel_n=max(x["wheel_n"] for x in results),governing=selected,lambda_cr=factors,
        buckling_pass=bool(factors[0]>=4.),max_sene_relative_l1=max(errors),
        max_force_n=residuals[:,:3].max(),max_moment_nmm=residuals[:,3:].max(),
        static_shares=shares,modal_shares=mode_energy)
    return json.loads(encode(report))


def archive(folder,report,live):
    """Use the v3 parametric validator for every eligible stem, including /COPY."""
    gc.collect()
    ar = prior.storage()
    metrics = "case,set,SENE_Nmm,Fx_N,Fy_N,Fz_N,Mx_Nmm,My_Nmm,Mz_Nmm\n"+"".join(
        ",".join(map(str,(x["case"],x["set"],x["sene_nmm"],*x["residual"])))+"\n"
        for x in report["cases"])
    audit_data = dict(ok=True,kind="parametric",job="frame",ansys_errors=report["error_count"],
        ansys_warnings=report["warning_count"],receipt_sha256=seal(report),
        metrics_sha256=hashlib.sha256(metrics.encode()).hexdigest(),engineering_release=False)
    meta = {"metrics.csv":metrics.encode(),"apdl_audit.json":encode(audit_data),"audit.json":encode(report)}
    files = sorted(p for p in folder.iterdir() if p.suffix in ar.nt.FORMATS and
                   p.stat().st_size>=ar.nt.MIN_BYTES)
    jobs = sorted({p.stem for p in files})
    for stem in jobs:
        require(re.fullmatch(r"frame|modal|modalpre|bucklepre|static\d+",stem),"unknown binary")
        if stem!="frame":
            meta[stem+".out"] = (folder/"frame.out").read_bytes()
    def verify(name,data):
        p = folder/name
        if live:
            put(p,data)
        ar.nt.plain(p)
        require(p.read_bytes()==data,"receipt mismatch "+name)
    for name,data in meta.items():
        verify(name,data)
    for job in jobs:
        ar._check_case(folder,job,"parametric")
        local = [p for p in files if p.stem==job and not p.is_symlink()]
        if live and local and not (folder/"archive.json").exists():
            reply = prior._archive_cli("--submit",str(folder),job,"parametric")
            require(reply["case_registered"]==len(local) and not reply["case_unconfirmed"]
                    and not reply["case_pending"],"archive incomplete, retain E original")
    records = []
    for p in files:
        require(p.is_symlink(),"missing WLB registration")
        rec = prior._archive_record(p)
        require(rec["sha256"]==report["files_sha256"].get(p.name,rec["sha256"]),"readback hash")
        records.append(dict(rec,engineering_release=False))
    ticket = dict(files=records,pending=0,audit_sha256=seal(report),engineering_release=False)
    verify("archive.json",encode(ticket))
    return ticket


def native(folder,g,r,live=False):
    if live and not os.path.lexists(folder):
        launch(folder,g,r)
    report = audit(folder,g,r)
    ticket = archive(folder,report,live)
    return report,ticket


def anchor(name,g,r,report):
    """Paired ordered modes, envelope responses and energy by component.
    lambda is native-only, never a fabricated low-fidelity residual target.
    """
    layout = g.layout
    length = layout.stations[-1]-layout.stations[0]
    rails = layout.rail_positions_mm
    chord = [i for i,m in enumerate(g.members) if m.group.endswith("_chord")]
    flex = sum(r.takeoff.sec[i].iz*r.takeoff.mats[i]["elasticModulusMpa"]*
               g.members[i].alpha_j*r.takeoff.length[i] for i in chord)
    mean_ei = flex/sum(r.takeoff.length[chord])
    features = dict(span_over_width=length/g.spec.car_width_mm,
        gauge_over_span=(rails[-1]-rails[0])/length,rail_count=len(rails),
        left_arm_ratio=(rails[0]-layout.stations[0])/length,
        right_arm_ratio=(layout.stations[-1]-rails[-1])/length,
        max_depth_ratio=max(v for _,v in layout.depth_parameters)/length,
        chord_ei_over_weight_l2=mean_ei/(r.takeoff.mass_kg*9.80665*length**2),engineering_release=False)
    labels = np.array([m.group for m in g.members]+["deck"]*len(g.plates))
    groups = sorted(set(labels.tolist()))
    def aggregate(arr):
        return np.array([arr[:,labels==k].sum(axis=1) for k in groups]).T
    j = report["governing"]
    low = dict(mass_kg=r.takeoff.mass_kg,frequencies_hz=r.frequencies,
               tip_mm=r.responses[6],mid_mm=r.responses[7],wheel_n=r.responses[8],
               static_sene=aggregate(r.sene_shares[:,[j]].T)[0],
               modal_sene=aggregate(r.sene_shares[:,-6:].T),engineering_release=False)
    high = dict(mass_kg=report["mass_kg"],frequencies_hz=np.array(report["frequencies_hz"]),
                tip_mm=report["tip_mm"],mid_mm=report["mid_mm"],wheel_n=report["wheel_n"],
                static_sene=aggregate(np.array(report["static_shares"])[[j]])[0],
                modal_sene=aggregate(np.array(report["modal_shares"])),
                lambda_cr=report["lambda_cr"],lambda_cr_1=report["lambda_cr"][0],engineering_release=False)
    delta = {k:high[k]-low[k] for k in low if k!="engineering_release"}
    obj = dict(case=name,graph_sha256=g.sha256,features=features,groups=groups,python=low,ansys=high,
               native_minus_python=dict(delta,engineering_release=False),governing=r.cases[j].name,
               mode_matching="ordinal",native_audit_sha256=seal(report),engineering_release=False)
    return json.loads(encode(obj))

