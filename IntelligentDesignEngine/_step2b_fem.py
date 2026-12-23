"""Independent MAPDL v180 batch writer and sealed binary readback. No legacy macro."""
from __future__ import annotations

import hashlib
import importlib
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import CH5
from ._step2b_loads import added_mass, knowledge, load_book, resultant, section
from .skeleton_model import (KNEE_Z, bearing_chain, P16, Json, StructureSkeleton, canonical, digest, strict_loads,
                             validate_skeleton_geometry)

ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\wave5_step2b_diag_v2_20261223")
PYTHON = Path(r"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe")
EXE = Path(r"E:\ANSYS18\ANSYS18.0\Ansys18\ANSYS Inc\v180\ANSYS\bin\winx64\ANSYS180.exe")
FORCE_TOL_N = .01
MOMENT_TOL_NMM = 2.
USUM_LIMIT = 500.
# The last static set and the isolated preload use the identical LC2 vector.
ORDER = (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 2)
FILES = ("frame.inp", "frame.out", "frame.err", "static11.rst", "preload.rst", "frame.rst",
         "sene.txt", "freq.txt", "launch.json", "skeleton.json")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def file_sha(file):
    with Path(file).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass
class Mesh:
    coords: dict
    beams: list
    shells: list
    pairs: list
    loads: list
    patch: list
    tip: int


def mesh(sk: StructureSkeleton, contract, *, lc10_floor_pct=0.) -> Mesh:
    validate_skeleton_geometry(sk)
    require(sk.contract_sha256 == contract.sha256 and sk.bridge_section_envelope == contract.to_dict()["section"],
            "foreign skeleton")
    coords = {p.id:p.xyz for p in sk.nodes}
    sheet = {sk.node(v).xyz:v for p in sk.plates for v in p.corner_node_ids}
    frame = {v:k for k,v in coords.items() if v not in sheet}
    panels, cuts, patch, ties = [], {}, [], {}
    local = max((p for p in sk.plates if p.zone=="mid"),
                key=lambda p: sk.node(p.corner_node_ids[3]).x_mm-sk.node(p.corner_node_ids[0]).x_mm)

    def place(table,xyz):
        key = tuple(round(float(x),7) for x in xyz)
        if key not in table:
            table[key] = len(coords)+1
            coords[table[key]] = key
        return table[key]

    for p in sk.plates:
        pa,pb,pc,pd = [sk.node(i) for i in p.corner_node_ids]
        a,b,c,d = p.bearing_node_ids
        ba,bb,bc,bd = [sk.node(i) for i in (a,b,c,d)]
        length = bd.x_mm-ba.x_mm
        ratios = [0.,.25,.5,.75,1.]
        zrows = [ba.z_mm,-KNEE_Z,-300.,-150.,-50.,0.,50.,150.,300.,KNEE_Z,bb.z_mm]
        roof = p.zone in P16
        if roof:
            # The 950 x 1350 SHELL181 includes its real cantilever edges.
            # Only the four supporting RHS centre lines are constrained.
            ratios = [k/12 for k in range(13)]
            zrows = np.linspace(ba.z_mm,bb.z_mm,19).tolist()
        if p.id==local.id:
            require(length>200.,"insufficient LC7 footprint")
            ratios = [0.,.25,.5-50/length,.5+50/length,.75,1.]
        xs = [ba.x_mm+length*t for t in ratios]
        skin_y = [pa.y_mm+(pd.y_mm-pa.y_mm)*t for t in ratios]
        beam_y = [ba.y_mm+(bd.y_mm-ba.y_mm)*t for t in ratios]
        skin = [[place(sheet,(x,y,z)) for z in zrows] for x,y in zip(xs,skin_y)]
        # Avoid accumulating roundoff at the U truss weld lines.
        for i,j,path in ((a,b,[(0,k) for k in range(len(zrows))]),
                         (d,c,[(-1,k) for k in range(len(zrows))]),
                         (a,d,[(k,0) for k in range(len(xs))]),
                         (b,c,[(k,-1) for k in range(len(xs))])):
            ids = []
            for ix,iz in path:
                u = place(frame,(xs[ix],beam_y[ix],zrows[iz]))
                v = skin[ix][iz]
                require(ties.setdefault(u,v)==v,"ambiguous plate offset")
                ids.append(u)
            chain = bearing_chain(sk,i,j)
            for v,w in zip(chain,chain[1:]):
                sub = ids[ids.index(v):ids.index(w)+1]
                require(sub and sub[0]==v and sub[-1]==w and cuts.setdefault((v,w),sub)==sub,"edge mismatch")
        if roof:
            for x,row in zip(xs,skin,strict=True):
                row.insert(0,place(sheet,(x,pa.y_mm,pa.z_mm)))
                row.append(place(sheet,(x,pa.y_mm,pb.z_mm)))
            zz = [pa.z_mm,*zrows,pb.z_mm]
            skin.insert(0,[place(sheet,(pa.x_mm,pa.y_mm,z)) for z in zz])
            skin.append([place(sheet,(pd.x_mm,pd.y_mm,z)) for z in zz])
        require((skin[0][0],skin[0][-1],skin[-1][-1],skin[-1][0])==p.corner_node_ids,"lost plate corner")
        panels.append((p,skin))
    beams = []
    for m in sk.members:
        chain = cuts.pop((m.ni,m.nj),[m.ni,m.nj])
        beams.extend((m,i,j) for i,j in zip(chain,chain[1:]))
    require(not cuts,"plate has no matching rib/beam")
    shells = []
    for p,ids in panels:
        if p.id==local.id:
            for ii in (2,3):
                patch.extend(ids[ii][k] for k in (4,5,5,6))
        for row,following in zip(ids,ids[1:]):
            for j in range(len(row)-1):
                shells.append((p,row[j],row[j+1],following[j+1],following[j]))
    pairs = list(ties.items())
    require(len(set(ties.values()))==len(ties) and not set(ties).intersection(ties.values()),
            "each offset must have one independent master")
    right = sk.layout["right_arm_mm"] >= sk.layout["left_arm_mm"]
    end = sk.node(sk.layout["right_tip" if right else "left_tip"][0])
    tip = frame[end.x_mm, end.y_mm, 0.]
    loads = load_book(sk, contract.to_dict(), coords, tip, patch, lc10_floor_pct=lc10_floor_pct)
    return Mesh(coords, beams, shells, pairs, loads, patch, tip)


def apdl(sk: StructureSkeleton, model: Mesh) -> bytes:
    lines = ["/BATCH", "/TITLE,STEP 2B | engineering_release: false", "! "+sk.skeleton_sha256,
             "/PREP7", "/NOPR", "ET,1,BEAM188", "KEYOPT,1,3,2", "ET,2,SHELL181", "KEYOPT,2,3,2",
             "ET,3,MASS21", "KEYOPT,3,3,2"]
    out = lines.append
    mats = {g: j for j, g in enumerate(sorted(set(sk.design["materials"].values())), 1)}
    for g, i in mats.items():
        mat = knowledge().materials[g]
        out(f"MP,EX,{i},{mat['elasticModulusMpa']}")
        out(f"MP,PRXY,{i},{mat['poissonRatio']}")
        out(f"MP,DENS,{i},{mat['densityKgPerM3']*1.e-12:.14E}")
    sections = {}
    for m in sk.members:
        if m.tube not in sections:
            b, h, t = m.tube
            idx = len(sections)+1
            sections[m.tube] = idx
            out(f"SECTYPE,{idx},BEAM,HREC")
            out(f"SECDATA,{h},{b},{t},{t},{t},{t}")
    plate_ids = {}
    for p in sk.plates:
        if p.thickness_mm not in plate_ids:
            sid = len(sections)+len(plate_ids)+1
            plate_ids[p.thickness_mm] = sid
            out(f"SECTYPE,{sid},SHELL")
            out(f"SECDATA,{p.thickness_mm},{mats[p.material]},0,5")
            out("SECOFFSET,TOP")
    for i, (x, y, z) in model.coords.items():
        out(f"N,{i},{x:.7f},{y:.7f},{z:.7f}")
    out("TYPE,1")
    last = None
    for eid, (m, i, j) in enumerate(model.beams, 1):
        if last != (m.material, m.tube):
            out(f"MAT,{mats[m.material]}")
            out(f"SECNUM,{sections[m.tube]}")
            last = (m.material, m.tube)
        out(f"EN,{eid},{i},{j}")
    lines += ["TYPE,2", f"MAT,{mats[sk.design['materials']['plate']]}"]
    last = None
    for eid,(p,a,b,c,d) in enumerate(model.shells,len(model.beams)+1):
        if last!=p.thickness_mm:
            out(f"SECNUM,{plate_ids[p.thickness_mm]}")
            last = p.thickness_mm
        out(f"EN,{eid},{a},{b},{c},{d}")
    for a,b in model.pairs:
        out(f"CERIG,{a},{b},ALL")
    lines += ["ALLSEL,ALL", "TYPE,3"]
    for r, (i, kg) in enumerate(sorted(added_mass(sk).items()), 1):
        mass = f"{kg/1000:.14E}"
        lines += [f"R,{r},{mass}", f"REAL,{r}", f"E,{i}"]
    for p in sk.supports:
        for dof in p.restraints:
            out(f"D,{p.node_id},{dof},0")
    lines += ["/GOPR", "FINISH", "/SOLU", "ANTYPE,STATIC,NEW", "NLGEOM,OFF", "PSTRES,OFF",
              "EMATWRITE,YES", "LUMPM,OFF", "EQSLV,SPARSE", "NSUBST,1", "KBC,1",
              "OUTRES,ALL,ALL"]
    for step, lc in enumerate(ORDER, 1):
        case = model.loads[lc-1]
        start = len(lines)
        lines += [f"/COM,STATIC LC{lc} STEP {step}", "/NOPR", "ALLSEL,ALL", "FDELE,ALL,ALL",
                  f"TIME,{step}", "ACEL,"+",".join(f"{v:.13E}" for v in case["acel_mm_s2"])]
        for i, values in sorted(case["forces"].items()):
            for dof, val in zip(("FX", "FY", "FZ"), values):
                if val:
                    out(f"F,{i},{dof},{val:.14E}")
        lines += ["/GOPR", "SOLVE"]
    # Pure linear SENE for the eleven independent combinations. Regenerate
    # the same service state with prestress enabled in a NEW static analysis,
    # so no previous load step contributes geometric-stiffness energy.
    require(lc==2,"preload must match last static load")
    repeat = ["TIME,1" if v.startswith("TIME,") else v for v in lines[start+1:]]
    lines += ["FINISH","/COPY,frame,rst,,static11,rst","/SOLU","ANTYPE,STATIC,NEW",
              "NLGEOM,OFF","PSTRES,ON","EMATWRITE,YES","LUMPM,OFF","EQSLV,SPARSE",
              "NSUBST,1","KBC,1","OUTRES,ALL,ALL","/COM,INDEPENDENT LC2 PRELOAD",
              *repeat,"FINISH","/COPY,frame,rst,,preload,rst","/SOLU","ANTYPE,MODAL,NEW",
              "PSTRES,ON", "LUMPM,OFF", "MODOPT,LANB,6", "MXPAND,6,,,YES", "SOLVE", "FINISH",
              "/POST1", "SET,FIRST", "*CFOPEN,freq,txt", "*DO,imod,1,6",
              "*GET,frnow,MODE,imod,FREQ", "*VWRITE,imod,frnow", "(F5.0,E24.15)", "*ENDDO",
              "*CFCLOS", "FINISH", "/POST1", "FILE,static11,rst", "/NOPR", "*CFOPEN,sene,txt",
              "*DO,istep,1,11", "ALLSEL,ALL", "SET,istep,1", "ETABLE,ERAS",
              f"ESEL,S,ELEM,,1,{len(model.beams)+len(model.shells)}", "ETABLE,estore,SENE",
              f"*DO,ielem,1,{len(model.beams)+len(model.shells)}", "*GET,enow,ELEM,ielem,ETAB,estore",
              "*VWRITE,istep,ielem,enow", "(F5.0,F9.0,E25.16)", "*ENDDO", "*ENDDO", "*CFCLOS",
              "/GOPR", "ALLSEL,ALL", "FINISH", "/EXIT,NOSAVE"]
    content = "\n".join(lines)+"\n"
    require("NSEL," not in content and content.count("CERIG,") == len(model.pairs), "selection regression")
    return content.encode("ascii")


def _trusted_folder(folder: Path, *, existing: bool):
    folder = Path(folder).absolute()
    require(folder.parent == ROOT and re.fullmatch("[A-Za-z0-9_]{1,60}", folder.name)
            and folder.name.lower() not in ("_step2b_quality","_step2b_skeletons"), "invalid run path")
    for target in (ROOT.parent, ROOT, folder):
        if os.path.lexists(target):
            require(target.is_dir() and not target.is_junction() and not target.is_symlink()
                    and target.resolve() == target, "redirected run path")
    require(os.path.lexists(folder) == existing, "absent or reused solver directory")
    return folder


def _lock():
    sys.path.insert(0, str(CH5))
    try:
        mod = importlib.import_module("solver_execution_lock")
        require(Path(mod.__file__).resolve() == CH5/"solver_execution_lock.py", "foreign lock module")
        return mod.solver_execution_lock(ROOT.parent, read_only=True)
    finally:
        sys.path.remove(str(CH5))


def _create(path: Path, data: bytes):
    with path.open("xb") as stream:
        stream.write(data)


def _launch(sk, model, folder, lc10_floor_pct):
    require(Path(sys.executable) == PYTHON and EXE.is_file(), "expected project Python and v180")
    folder = _trusted_folder(folder, existing=False)
    ROOT.mkdir(exist_ok=True)
    folder.mkdir()
    _trusted_folder(folder, existing=True)
    tmp = folder/"scratch"
    tmp.mkdir()
    _create(folder/"frame.inp", apdl(sk, model))
    _create(folder/"skeleton.json", sk.to_json().encode())
    cmd = [str(EXE), "-b", "-p", "ansys", "-np", "2", "-smp", "-s", "noread",
           "-dir", str(folder), "-j", "frame", "-i", str(folder/"frame.inp"), "-o", str(folder/"frame.out")]
    # Restrict inheritance to local Windows, MPI and ANSYS runtime settings.
    keys = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PROGRAMDATA", "PROGRAMFILES",
            "PROGRAMFILES(X86)", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "USERNAME",
            "HOMEDRIVE", "HOMEPATH", "SYSTEMDRIVE", "COMPUTERNAME", "NUMBER_OF_PROCESSORS",
            "PATHEXT", "PROCESSOR_ARCHITECTURE", "AWP_ROOT180", "ANSYS180_DIR",
            "ANSYSLIC_DIR", "ANSYSLMD_LICENSE_FILE", "ANSYSLI_SERVERS", "ANSYS_SYSDIR")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_SCRATCH"), str(tmp)))
    proc = subprocess.run(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    record = dict(command=cmd, exit_code=proc.returncode, exe_sha256=file_sha(EXE), lc10_floor_pct=lc10_floor_pct,
                  workdir=str(folder), input_sha256=file_sha(folder/"frame.inp"),
                  engineering_release=False)
    _create(folder/"launch.json", canonical(record).encode())
    require(proc.returncode == 0, f"ANSYS exited {proc.returncode} in {folder}")


def check_log(folder: Path) -> Json:
    launch = strict_loads((folder/"launch.json").read_text("utf-8"))
    require(launch["exit_code"] == 0 and launch["workdir"] == str(folder)
            and launch["command"][0] == str(EXE) and launch["engineering_release"] is False
            and launch["input_sha256"] == file_sha(folder/"frame.inp")
            and not (folder/"frame.lock").exists(), "unverified launch")
    log, err = [(folder/name).read_text("ascii", errors="replace") for name in ("frame.out", "frame.err")]
    require("ANSYS RUN COMPLETED" in log and re.search(r"Release:\s+Release 18\.0\s+Build:\s+18\.0", log),
            "missing v180 completion")
    require(not re.search(r"\*\*\*\s*(ERROR|FATAL)\s*\*\*\*", log+err, re.I), "MAPDL ERROR")
    counts = {}
    for k in ("ERROR", "WARNING"):
        n = re.findall(rf"NUMBER OF {k}\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)", log, re.I)
        require(n, "missing solver status")
        counts[k.lower()+"_count"] = max(map(int, n))
    require(counts["error_count"] == 0, "solver error count")
    require("CALCULATE PRESTRESS EFFECTS" in log and "INCLUDE PRESTRESS EFFECTS" in log
            and "FREQUENCIES FROM BLOCK LANCZOS" in log, "prestress not reported")
    require(counts["warning_count"]==0 and not re.search(r"\*\*\*\s*WARNING\s*\*\*\*", log+err, re.I),
            "non-zero MAPDL warning count")
    require(not re.search(r"negative pivot|zero pivot|small equation solver pivot|unconstrained model|rigid body motion|"
                          r"solution has not converged|command is ignored|prestress effects.*ignored", log+err, re.I),
            "instability or ignored command")
    return dict(**counts, exit_code=0, solver="ANSYS 18.0", executable_sha256=launch["exe_sha256"])


@dataclass(frozen=True)
class VerifiedBatch:
    receipt: Json
    cases: dict
    modal: Json


def _check_mesh(rst, model, sk):
    coords = np.array(list(model.coords.values()))
    require(np.array_equal(rst.mesh.nnum, np.arange(1, len(coords)+len(model.beams)+1)) and
            np.allclose(rst.mesh.nodes[:len(coords)], coords, rtol=0, atol=1e-6), "RST node mismatch")
    elements = {e[8]: e for e in rst.mesh.elem}
    require(len(elements) == len(model.beams)+len(model.shells)+len(added_mass(sk)), "RST element count")
    require(dict(rst.mesh.ekey)=={1:188,2:181,3:21},"element formulation mismatch")
    mats = {code:i for i,code in enumerate(sorted(set(sk.design["materials"].values())),1)}
    for code,index in mats.items():
        lib,seen = knowledge().materials[code],rst.materials[index]
        require(all(math.isclose(float(seen[name]),expected,rel_tol=1.e-9) for name,expected in (
            ("EX",lib["elasticModulusMpa"]),("PRXY",lib["poissonRatio"]),("DENS",lib["densityKgPerM3"]*1.e-12))),
            "RST material properties differ")
    # The v180 binary stores centroid offsets, Iyy and Izz independently of
    # the SECDATA input string. Reading both detects accidental B/H exchange.
    section_ids = {}
    for member in sk.members:
        if member.tube in section_ids:
            continue
        sid = len(section_ids)+1
        section_ids[member.tube] = sid
        props = rst.section_data[sid]
        b,h,t = member.tube
        area,iz,iy,_ = section(b,h,t)
        require(props[0]==1 and np.allclose(props[[6,7,8,11,13]],[area,h/2,b/2,iy,iz],rtol=1.e-8),
                "RST hollow section or strong axis mismatch")
    shell_ids = {}
    for p in sk.plates:
        if p.thickness_mm not in shell_ids:
            sid = len(section_ids)+len(shell_ids)+1
            shell_ids[p.thickness_mm] = sid
            plate = rst.section_data[sid]
            require(plate[0]==2 and plate[6]==2 and math.isclose(plate[3],p.thickness_mm) and plate[30]==mats[p.material],
                    "RST plate thickness or material mismatch")
    for i, (m, a, b) in enumerate(model.beams, 1):
        e = elements[i]
        require(e[0]==mats[m.material] and e[1]==1 and e[3]==section_ids[m.tube]
                and tuple(e[10:12]) == (a,b), "RST beam topology")
    for i, (p, *nodes) in enumerate(model.shells, 1+len(model.beams)):
        e = elements[i]
        require(e[0]==mats[p.material] and e[1]==2 and e[3]==shell_ids[p.thickness_mm]
                and list(e[10:14]) == nodes, "RST shell topology")
    for i,node in enumerate(sorted(added_mass(sk)),1):
        e = elements[len(model.beams)+len(model.shells)+i]
        require(e[1]==3 and e[2]==i and e[10]==node, "RST point mass topology")


def _read_elements(rst, idx, kind, n):
    ids, rows, _ = rst.element_solution_data(idx, kind)
    require(np.array_equal(ids[:n], np.arange(1, n+1)) and len(rows) >= n, "missing "+kind)
    return rows[:n]


def _read_dof(rst, idx, model):
    ids, disp = rst.nodal_solution(idx)
    require(np.array_equal(ids,rst.mesh.nnum) and disp.shape==(len(ids),6)
            and np.isfinite(disp).all(), "incomplete displacements")
    a, b = np.asarray(model.pairs).T
    offset = rst.mesh.nodes[b-1]-rst.mesh.nodes[a-1]
    gap = disp[b-1,:3]-disp[a-1,:3]-np.cross(disp[a-1,3:],offset)
    require(np.max(abs(gap))<1.e-7 and np.max(abs(disp[a-1,3:]-disp[b-1,3:]))<1.e-7,
            "uncoupled plate edge")
    return disp[:, :3]


def check_balance(residual, usum):
    require(len(residual) == 6 and all(math.isfinite(f) for f in residual)
            and max(map(abs, residual[:3])) <= FORCE_TOL_N and max(map(abs, residual[3:])) <= MOMENT_TOL_NMM,
            f"out of equilibrium {residual}")
    require(0 < usum < USUM_LIMIT, f"displacement gate failed {usum}")


def _read_static(rst, model, sk, idx, sene):
    load = model.loads[ORDER[idx]-1]
    n, nbeam = len(model.beams)+len(model.shells), len(model.beams)
    # Binary ENG is independent of the APDL ETABLE text export.
    raw = _read_elements(rst, idx, "ENG", n)
    energy = np.array([r[1] for r in raw], dtype=float)
    require(np.allclose(energy, sene, rtol=1.e-7, atol=1.e-8) and energy.sum() > 0,
            "ETABLE SENE and binary ENG disagree")
    # Keep the signed static result. A tiny negative tail can occur in the
    # reported prestress energy. Reject material contributions, never take abs(SENE).
    neg = -float(energy[energy < 0].sum())/float(energy.sum())
    require(neg < 1.e-4, "negative SENE tail exceeds 0.01% of net energy")
    ems = _read_elements(rst, idx, "EMS", nbeam)
    # Both ends, all four corners of the section. For symmetric HREC a
    # corner extremum is |SDIR| + |SByT| + |SBzT|, not the sum of signed maxima.
    s = np.array([r[30:40] for r in ems], dtype=float).reshape(nbeam, 2, 5)
    normal = np.max(np.abs(s[:,:,0]) + np.max(abs(s[:,:,1:3]), axis=2)
                    + np.max(abs(s[:,:,3:5]), axis=2), axis=1)
    axial = np.array([[r[0], r[13]] for r in ems], dtype=float)
    # Every shell corner, both surfaces, six unaveraged tensor components.
    ens = _read_elements(rst, idx, "ENS", n)[nbeam:]
    tensor = np.array(ens, dtype=float).reshape(len(ens), 8, 6)
    x, y, z, xy, yz, zx = np.moveaxis(tensor, 2, 0)
    vm = np.sqrt(((x-y)**2+(y-z)**2+(z-x)**2)/2+3*(xy**2+yz**2+zx**2)).max(axis=1)
    stress = np.r_[normal, vm]
    require(np.isfinite(stress).all() and np.isfinite(axial).all() and min(vm.max(), normal.max()) > 0,
            "invalid stress fields")
    disp = _read_dof(rst, idx, model)
    norm = np.linalg.norm(disp, axis=1)
    usum = float(norm.max())
    values, nodes, dofs = rst.nodal_reaction_forces(idx)
    expected = {(p.node_id, "XYZ".index(axis[-1])+1) for p in sk.supports for axis in p.restraints}
    require(len(values) == len(expected) and set(zip(nodes, dofs)) == expected and np.isfinite(values).all(),
            "unexpected support reaction DOFs")
    rf = {p.node_id: [0., 0., 0.] for p in sk.supports}
    for node, dof, f in zip(nodes, dofs, values):
        rf[node][dof-1] = float(f)
    reactions = resultant(model.coords, rf)
    residual = [a+b for a, b in zip(load["applied"], reactions)]
    check_balance(residual, usum)
    rail_kn = [sum(rf[p.node_id][1] for p in sk.supports if p.side == side)/1000 for side in ("L","R")]
    measured = dict(load_case=load["case"], title=load["title"], rst_set=idx+1,
                    live_n=load["live_n"], wind_x_n=load["wind_x_n"], slope_rad=load["slope_rad"],
                    acel_mm_s2=load["acel_mm_s2"], applied_n_nmm=load["applied"],
                    plate_offset_nmm=load["plate_offset_nmm"],reactions_n_nmm=reactions, reaction_nodes_n={str(i): v for i, v in rf.items()},
                    rail_kn=rail_kn, residual_n_nmm=residual, max_usum_mm=usum,
                    max_usum_node=int(norm.argmax()+1), max_uy_mm=float(abs(disp[:,1]).max()),
                    sene_nmm=float(sene.sum()), max_sene_difference_nmm=float(abs(energy-sene).max()),
                    negative_energy_count=int((energy < 0).sum()), negative_energy_fraction=neg,
                    beam_max_mpa=float(normal.max()), plate_max_mpa=float(vm.max()))
    return dict(metrics=measured, displacement=disp, stress=stress, axial=axial, energy=sene)


def _read_modes(rst, model, sk, text):
    freq = np.loadtxt(text)
    require(freq.shape == (6,2) and np.array_equal(freq[:,0], np.arange(1,7))
            and len(rst.time_values) == 6 and np.allclose(freq[:,1], rst.time_values, atol=1.e-7, rtol=0)
            and np.diff(freq[:,1]).min() >= 0 and freq[0,1] > .05, "missing or rigid mode")
    groups = np.array([m.group for m, _, _ in model.beams]+["plate"]*len(model.shells))
    modes = []
    for i in range(6):
        u = _read_dof(rst, i, model)[:len(sk.nodes)]
        peak = np.abs(u).max(axis=0)
        raw = _read_elements(rst, i, "ENG", len(groups))
        energies = np.array([r[1] for r in raw], dtype=float)
        require(np.isfinite(energies).all() and energies.sum() > 0 and peak.max() > 0, "missing modal energy")
        shares = {g: float(energies[groups==g].sum()*100/energies.sum()) for g in sorted(set(groups.tolist()))}
        modes.append(dict(order=i+1, frequency_hz=float(freq[i,1]), dominant_axis="xyz"[peak.argmax()],
                          peak_skeleton_node=int(np.linalg.norm(u, axis=1).argmax()+1),
                          strain_energy_share_pct=shares))
    return {"frequencies_hz": freq[:,1].tolist(), "preload": "LC2", "modes": modes,
            **{f"f{i+1}_hz": float(f) for i, f in enumerate(freq[:,1])}}


def _read_batch(sk, model, folder, *, seal=False):
    from ansys.mapdl import reader
    folder = _trusted_folder(folder, existing=True)
    for name in FILES + (() if seal else ("audit.json",)):
        f = folder/name
        require(f.is_file() and f.resolve() == f and not f.is_symlink() and f.stat().st_nlink == 1,
                f"unavailable/redirected evidence {name}")
    hashes = {name: file_sha(folder/name) for name in FILES}
    if not seal:
        saved = strict_loads((folder/"audit.json").read_text("utf-8"))
        require(saved["files_sha256"] == hashes, "receipt file mismatch")
    log = check_log(folder)
    content = (folder/"frame.inp").read_bytes()
    require(content == apdl(sk, model) and (folder/"skeleton.json").read_bytes() == sk.to_json().encode(),
            "regenerated geometry or APDL mismatch")
    rst = reader.read_binary(str(folder/"static11.rst"))
    modes = reader.read_binary(str(folder/"frame.rst"))
    _check_mesh(rst, model, sk)
    _check_mesh(modes, model, sk)
    require(np.array_equal(rst.time_values, np.arange(1,12)), "incomplete static result sets")
    n = len(model.beams)+len(model.shells)
    energies = np.loadtxt(folder/"sene.txt")
    require(energies.shape == (11*n,3) and np.array_equal(energies[:,0], np.repeat(np.arange(1,12), n))
            and np.array_equal(energies[:,1], np.tile(np.arange(1,n+1), 11)), "incomplete energy table")
    cases = {}
    for idx, row in enumerate(energies[:,2].reshape(11,n)):
        cases[f"LC{ORDER[idx]}"] = _read_static(rst, model, sk, idx, row)
    cases = {f"LC{i}": cases[f"LC{i}"] for i in range(1,12)}
    preload = reader.read_binary(str(folder/"preload.rst"))
    _check_mesh(preload,model,sk)
    require(np.array_equal(preload.time_values,[1.]),"expected one LC2 preload")
    pre_diff = float(abs(_read_dof(preload,0,model)-cases["LC2"]["displacement"]).max())
    require(pre_diff<1.e-5,"preload differs from static LC2")
    modal = _read_modes(modes, model, sk, folder/"freq.txt")
    modal.update(preload_max_diff_mm=pre_diff,preload_rst_sha256=hashes["preload.rst"])
    metrics = [case["metrics"] for case in cases.values()]
    residuals = np.array([m["residual_n_nmm"] for m in metrics])
    receipt = dict(**log, case_id=folder.name, root=str(ROOT), skeleton_sha256=sk.skeleton_sha256,
                   contract_sha256=sk.contract_sha256, files_sha256=hashes,
                   rst_sha256=hashes["static11.rst"], modal_rst_sha256=hashes["frame.rst"],
                   element_count=dict(beam188=len(model.beams), shell181=len(model.shells),
                                      mass21=len(added_mass(sk))), coupled_node_pairs=len(model.pairs),
                   lc7_patch_nodes=model.patch, static_set_order=list(ORDER), case_count=11,
                   max_force_residual_n=float(abs(residuals[:,:3]).max()),
                   max_moment_residual_nmm=float(abs(residuals[:,3:]).max()),
                   max_usum_mm=max(m["max_usum_mm"] for m in metrics), f1_hz=modal["f1_hz"],
                   force_tol_n=FORCE_TOL_N, moment_tol_nmm=MOMENT_TOL_NMM, usum_limit_mm=USUM_LIMIT,
                   static_metrics_sha256=digest(metrics), modal_sha256=digest(modal),
                   badge="ANSYS_VERIFIED", archive="E_ONLY_NO_SUBMIT", engineering_release=False)
    receipt["receipt_sha256"] = digest(receipt)
    if seal:
        _create(folder/"audit.json", canonical(receipt).encode())
    else:
        require(saved == receipt, "receipt replay failed")
    return VerifiedBatch(receipt, cases, modal)


def solve_or_replay(sk, contract, folder: Path, *, live=False, lc10_floor_pct=3.):
    folder = _trusted_folder(folder,existing=not live)
    if not live:
        job = folder/"launch.json"
        require(job.is_file() and job.resolve()==job, "missing launcher record")
        lc10_floor_pct = strict_loads(job.read_text("utf-8")).get("lc10_floor_pct",0.)
    require(lc10_floor_pct in (0.,3.),"unregistered slope sensitivity")
    model = mesh(sk, contract,lc10_floor_pct=lc10_floor_pct)
    with _lock():
        if live:
            _launch(sk, model, folder, lc10_floor_pct)
        return model, _read_batch(sk, model, Path(folder), seal=live)
