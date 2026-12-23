"""A force-driven SHELL181 submodel of the 2B L4 right-hand tower joint.

Axes remain global Cartesian. The origin is the inboard -Z P16 bearing.
No gravity is reapplied. ENF is the action of each incident beam on the node.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
import subprocess
import sys

import numpy as np

from ._step2b_fem import EXE, PYTHON, _lock, file_sha, require
from ._step2b_loads import section
from .skeleton_model import canonical, digest, strict_loads
from .step_generator import GLOBAL, RUNS, DOCS, create, environment, local

LCS = ('LC1','LC2','LC5','LC8','LC9')
STATES = ('LC1','LC2','LC1+LC5','LC8','LC9')
WALL, HALF = 5., 27.5
DEPTH = 327.5
CUT = 300.
# Perimeter refinements, maximum remote spacing, first wall interval.
LEVELS = {'coarse': (22,6.,1.), 'fine': (44,5.5,.5), 'reinforced': (44,5.5,.5),
          'refined': (44,4.7,.25), 'reinforced_refined': (44,4.7,.25)}
TOES = ('z+', 'z-', 'x+', 'x-')
STATIONS = tuple(i*2.5 for i in range(-11,12))
DISTANCES = (0.,2.,3.5,5.,7.,10.)
WITNESSES = (-HALF,-25.,0.,25.,HALF)
PROBE_COUNT = len(TOES)*len(WITNESSES)*2
CASES = tuple(LEVELS)


def v6(f,m):
    return np.r_[np.asarray(f,float),np.asarray(m,float)]


def small(v, f=.01, m=1.):
    return bool(max(abs(np.asarray(v[:3])))<f and max(abs(np.asarray(v[3:])))<m)


def nominal(corner):
    d, y1, y2, z1, z2 = corner
    return max(abs(d+y+z) for y in (y1,y2) for z in (z1,z2))


def read_global(sk, source):
    """Rebuild the locked mesh, select the bearing by geometry and audit the cut."""
    from ansys.mapdl import reader
    from . import _step2b_fem as fem
    from .bridgecar_bench_spec import BENCHMARKS
    from ._step2b_loads import knowledge

    require(source['case']=='L4_01_V_lock' and source['skeleton_sha256']==sk.skeleton_sha256
            and re.fullmatch(r'L4_01_V_lock(?:_\d{3,})?',source['batch']),'unverified parent')
    folder = local(GLOBAL/source['batch'])
    result = local(folder/'static11.rst')
    require(file_sha(result)==source['global_rst_sha256'] and
            source['static_set_order']==list(fem.ORDER),'foreign RST')
    parent = next(q for q in BENCHMARKS if q.case_id=='L4_01').run(knowledge=knowledge())
    model = fem.mesh(sk,parent.contract,lc10_floor_pct=3.)
    rst = reader.read_binary(str(result))
    require(np.array_equal(rst.time_values,np.arange(1,12)), 'foreign RST sets')
    fem._check_mesh(rst,model,sk)
    plate, = [p for p in sk.plates if p.zone=='p16_right']
    node = min(plate.bearing_node_ids,key=lambda i:(model.coords[i][0],model.coords[i][2]))
    slave = dict(model.pairs)[node]
    origin = np.asarray(model.coords[node])
    offset = np.asarray(model.coords[slave])-origin
    corners = np.array([model.coords[v] for v in plate.corner_node_ids])-origin
    require(plate.material=='Q355B' and plate.thickness_mm==4.
            and np.allclose(offset,[0.,34.,0.]) and np.allclose(corners.min(axis=0),[-30.,34.,-30.])
            and np.allclose(corners.max(axis=0),[920.,34.,1320.]), 'P16 bearing or thickness drift')
    incident = {}
    for eid,(m,i,j) in enumerate(model.beams,1):
        if node not in (i,j):
            continue
        vec = np.array(model.coords[j])-model.coords[i]
        role = {'tower_post_right':'post_J', 'tower_diag_right':'diagonal_J',
                'p16_frame_right':('header_I' if vec[2]>0 else 'longitudinal_I'),
                'p16_guard_right':'guard_I'}[m.zone]
        tube = {'guard_I':(32,32,2.5),'diagonal_J':(40,40,3)}.get(role,(60,60,5))
        require(role not in incident and m.tube==tube and m.material=='Q355B'
                and (j==node)==role.endswith('_J'),'incorrect incident beam or end')
        incident[role] = dict(eid=eid, member_id=m.id, nodes=[i,j],zone=m.zone,
                              tube_mm=list(tube),delta_mm=vec.tolist())
    require(set(incident)=={'post_J','header_I','longitudinal_I','diagonal_J','guard_I'},
            'incomplete P16 joint')
    shells, tributary = {}, 0.
    for eid,(p,*nodes) in enumerate(model.shells,len(model.beams)+1):
        if slave in nodes:
            require(p==plate,'foreign shell at P16')
            shells[eid] = nodes.index(slave)
            a,b,c,d = np.asarray([model.coords[j] for j in nodes])
            tributary += np.linalg.norm(np.cross(b-a,d-a))*plate.thickness_mm*7.85e-6/4
    require(len(shells)==4,'missing overhang at bearing')
    inp = local(folder/'frame.inp').read_text('ascii')
    require(f'CERIG,{node},{slave},ALL' in inp, 'missing plate interface')
    area, iz, _, _ = section(60.,60.,5.)
    post_eid = incident['post_J']['eid']
    cases = {}
    for lc in LCS:
        number = int(lc[2:])
        idx = source['static_set_order'].index(number)
        block = inp.split(f'/COM,STATIC {lc} STEP {idx+1}\n')[1].split('/GOPR')[0]
        ext = np.zeros(6)
        for dof,val in re.findall(rf'^F,{node},(\w+),([^\r\n]+)',block,re.M):
            ext[('FX','FY','FZ','MX','MY','MZ').index(dof)] += float(val)
        loads = model.loads[number-1]
        require(np.allclose(ext[:3],loads['forces'].get(node,[0.]*3),atol=1e-8)
                and slave not in loads['forces'],'foreign joint loads')
        ids, enf, _ = rst.element_solution_data(idx,'ENF')
        enums, ems, _ = rst.element_solution_data(idx,'EMS')
        def end_action(eid, at):
            require(ids[eid-1]==enums[eid-1]==eid,'unordered element results')
            return enf[eid-1][6*at:6*at+6].astype(float)
        beams = {k:end_action(row['eid'],int(k.endswith('_J'))) for k,row in incident.items()}
        # ENF at the plate slave is internal. Include its consistent nodal
        # gravity from the four connected rectangular shells exactly once.
        sheet = sum(end_action(eid,i) for eid,i in shells.items())
        moved = sheet.copy()
        moved[3:] += np.cross(offset,sheet[:3])
        weight = -np.asarray(loads['acel_mm_s2'])*tributary/1000.
        body = v6(weight,np.cross(offset-[0.,plate.thickness_mm/2,0.],weight))
        residual = sum(beams.values())+moved+body+ext
        require(small(residual,1.e-3,.05),f'{lc} global joint equilibrium {residual}')
        components = ems[post_eid-1][35:40].astype(float)
        post = beams['post_J']
        calc = abs(post[1])/area + (abs(post[3])+abs(post[5]))*30./iz
        require(math.isclose(nominal(components),calc,rel_tol=2.e-6),'ENF/SMISC mismatch')
        ids, dofs = rst.nodal_solution(idx)
        require(ids[node-1]==node,'nodal result ordering')
        cases[lc] = dict(set_id=idx+1, **{k:v.tolist() for k,v in beams.items()},
                         external=ext.tolist(),plate_enf=sheet.tolist(),plate_at_joint=moved.tolist(),
                         plate_self_weight=body.tolist(),residual=residual.tolist(),
                         smisc_36_to_40=components.tolist(),sigma_nom_mpa=nominal(components),
                         u_rot=dofs[node-1].tolist())
    mat = rst.materials[1]
    return dict(global_rst_sha256=source['global_rst_sha256'],case=source['case'],batch=source['batch'],
                file=str(result),skeleton_sha256=sk.skeleton_sha256,
                node_id=node, xyz_mm=origin.tolist(), post_j_eid=post_eid,
                header_i_eid=incident['header_I']['eid'],diagonal_j_eid=incident['diagonal_J']['eid'],
                incident_beams=incident,shell_eids=list(shells),plate_node_id=slave,
                plate_offset_mm=offset.tolist(),tributary_kg=float(tributary),
                force_order=['Fx','Fy','Fz','Mx','My','Mz'],E_mpa=float(mat['EX']),nu=float(mat['PRXY']),
                material='Q355B',p16_id=plate.id,p16_blank_mm=[950.,1350.],p16_t_mm=plate.thickness_mm,
                p16_corners_relative_mm=corners.tolist(),p16_patch_mm=[[-30.,CUT],[-30.,CUT]],
                cases=cases,engineering_release=False)


def grid(a,b,h):
    return np.linspace(a,b,math.ceil(abs(b-a)/h)+1).round(8).tolist()


def merge(*rows):
    return sorted(set(v for row in rows for v in row))


@dataclass
class Patch:
    name: str
    nodes: dict = field(default_factory=dict)
    elements: list = field(default_factory=list)
    ties: list = field(default_factory=list)
    probes: dict = field(default_factory=dict)
    ports: dict = field(default_factory=dict)
    thickness: dict = field(default_factory=dict)

    def node(self, point):
        pos = tuple(round(float(a),8) for a in point)
        return self.nodes.setdefault(pos,len(self.nodes)+1)

    def sheet(self, label, sec, u, v, point, normal):
        rows = [[self.node(point(i,j)) for j in v] for i in u]
        n = np.cross(np.subtract(point(u[1],v[0]),point(u[0],v[0])),
                     np.subtract(point(u[0],v[1]),point(u[0],v[0])))
        sign = np.dot(n,normal)
        require(sign!=0,'collapsed panel')
        for one,two in zip(rows,rows[1:]):
            for j in range(len(v)-1):
                q = (one[j],two[j],two[j+1],one[j+1])
                self.elements.append((label,sec,q if sign>0 else (q[0],q[3],q[2],q[1])))
        return rows

    @property
    def xyz(self):
        return np.array(list(self.nodes),float)

    @property
    def base(self):
        return [i for (x,y,z),i in self.nodes.items() if y==-DEPTH]

    def metrics(self):
        q = self.xyz[np.array([e[2] for e in self.elements])-1]
        du,dv = np.linalg.norm(q[:,1]-q[:,0],axis=1),np.linalg.norm(q[:,3]-q[:,0],axis=1)
        mass = np.dot(du*dv,[self.thickness[e[1]] for e in self.elements])*7.85e-6
        count = Counter(k for k,_,_ in self.elements)
        return dict(nodes=len(self.nodes),shell181=len(self.elements), groups=dict(count),
                    min_edge_mm=float(min(du.min(),dv.min())),max_edge_mm=float(max(du.max(),dv.max())),
                    max_aspect=float(np.maximum(du/dv,dv/du).max()),
                    toe_first_mm=LEVELS[self.name][2], toe_width_mm=corner_pitch(self.name),
                    flange_mm=self.thickness[2],plate_mm=self.thickness[3], mass_kg=float(mass),
                    toe_paths=len(self.probes),base_nodes=len(self.base),rigid_offsets=len(self.ties))


def corner_pitch(name):
    return .5 if LEVELS[name][2]<.5 else .625


def build_mesh(name):
    """Four shared-edge walls per RHS; common nodes at the weld intersection.

    Two orthogonal RHS headers share one closed corner. The bottom flange
    replaces both skins up to 115 mm. The -30 mm outer edges track P16 and
    keep even the local reinforcement within the 1350 mm vehicle envelope.
    """
    n,h,first = LEVELS[name]
    model = Patch(name, thickness={1:5.,2:16. if name.startswith('reinforced') else 8.,3:4.})
    r = HALF
    across = grid(-r,r,55./n)
    require(len(across)==n+1 and all(x in across for x in STATIONS), 'toe stations')
    # Resolve the tube wall within one wall thickness of each corner, even on
    # the coarsest mesh. Fixed 2.5 mm evaluation stations exist on every grid.
    step = corner_pitch(name)
    across = merge([v for v in across if abs(v)<=22.5],grid(-r,-22.5,step),grid(22.5,r,step))
    n = len(across)-1
    # Graded intervals after 2 and 5 mm, common stations on every mesh.
    remote = 1.
    d = merge(*(grid(a,b,first) for a,b in zip(DISTANCES,DISTANCES[1:])),
              grid(10,22,remote*2),grid(22,50,remote*4),grid(50,300,min(h,remote*6)))
    for face in TOES:
        sign = 1 if face.endswith('+') else -1
        if face[0]=='z':
            point = lambda s,l: (s,-r-l,sign*r)
            normal = (0,0,sign)
        else:
            point = lambda s,l: (sign*r,-r-l,s)
            normal = (sign,0,0)
        model.sheet('post_'+face,1,across,d,point,normal)
        for s in STATIONS:
            model.probes[face,s] = [model.nodes[point(s,l)] for l in DISTANCES]
    edge = h
    flange = merge([-30.],across,grid(r,52.5,edge),grid(52.5,102.5,edge),grid(102.5,115,edge))
    model.sheet('flange',2,flange,flange,lambda x,z:(x,-r,z),(0,-1,0))
    along = merge([v for v in flange if v>=-r],grid(115,CUT,edge))
    arm = [v for v in along if v>=r]
    bottom = [v for v in arm if v>=115]
    model.sheet('header_top',1,across,along,lambda x,z:(x,r,z),(0,1,0))
    model.sheet('header_bottom',1,across,bottom,lambda x,z:(x,-r,z),(0,-1,0))
    model.sheet('longitudinal_top',1,arm,across,lambda x,z:(x,r,z),(0,1,0))
    model.sheet('longitudinal_bottom',1,bottom,across,lambda x,z:(x,-r,z),(0,-1,0))
    # Shared skins, with the +X and +Z faces open into the two headers.
    for sign in (-1,1):
        length = arm if sign==1 else along
        model.sheet('header_web',1,across,length,lambda y,z:(sign*r,y,z),(sign,0,0))
        model.sheet('longitudinal_web',1,length,across,lambda x,y:(x,y,sign*r),(0,0,sign))
    # Continuous double edge weld idealisation on both perpendicular tubes.
    # Use only one slave where lines meet. No isolated corner restraints.
    cover = [-30.]+along
    model.sheet('P16',3,cover,cover,lambda x,z:(x,32.,z),(0,1,0))
    for x in along:
        for z in along:
            if abs(x)==r or abs(z)==r:
                model.ties.append((model.nodes[x,r,z],model.nodes[x,32.,z]))
    cuts = {'header':lambda x,y,z:z==CUT and y<=r and max(abs(x),abs(y))==r,
            'longitudinal':lambda x,y,z:x==CUT and y<=r and max(abs(z),abs(y))==r,
            'diagonal':lambda x,y,z:52.5<=x<=102.5 and abs(z)<=20 and y==-r,
            'guard':lambda x,y,z:abs(x)<=15 and abs(z)<=15 and y==32.,
            'plate':lambda x,y,z:abs(x)<=r and abs(z)<=r and y==32.,
            'external':lambda x,y,z:abs(x)<=r and abs(z)<=r and y==r}
    for name,on_port in cuts.items():
        model.ports[name] = [i for pos,i in model.nodes.items() if on_port(*pos)]
    require(len(model.base)==4*n and len(model.ports['header'])==len(model.ports['longitudinal'])==4*n
            and len(model.ties)==len(set(j for _,j in model.ties))>0
            and len({tuple(sorted(q)) for _,_,q in model.elements})==len(model.elements),
            'unsupported or duplicate shell patch')
    return model


def spread(xyz, load, weights):
    """Minimum weighted norm nodal traction subject to all six exact resultants."""
    w = np.array(weights, float)
    c = np.average(xyz,axis=0,weights=w)
    r = xyz-c
    force, moment = load[:3], load[3:]-np.cross(c,load[:3])
    inertia = (np.sum(w*(r*r).sum(axis=1))*np.eye(3) - r.T@(w[:,None]*r))
    omega = np.linalg.solve(inertia,moment)
    f = w[:,None]*(force/w.sum()+np.cross(omega,r))
    require(small(v6(f.sum(axis=0),np.cross(xyz,f).sum(axis=0))-load,1e-8,1e-6),
            'nonconservative load transfer')
    return f


def tributary(x):
    """One-dimensional trapezoid weights on a non-uniform nodal grid."""
    row, indices = np.unique(x,return_inverse=True)
    half = np.diff(row)*.5
    return (np.r_[half,0]+np.r_[0,half])[indices]


def forces(model, case):
    applied = defaultdict(lambda:np.zeros(3))
    xyz = model.xyz
    actions = dict(header=case['header_I'],longitudinal=case['longitudinal_I'],
                   diagonal=case['diagonal_J'],guard=case['guard_I'],external=case['external'],
                   plate=np.add(case['plate_at_joint'],case['plate_self_weight']))
    for port, ids in model.ports.items():
        p = xyz[np.array(ids)-1]
        if port in ('header','longitudinal'):
            wt = np.zeros(len(ids))
            w = 0 if port=='header' else 2
            for axis,other in ((w,1),(1,w)):
                for face in (-HALF,HALF):
                    mask = p[:,other]==face
                    wt[mask] += tributary(p[mask,axis])
        else:
            wt = tributary(p[:,0])*tributary(p[:,2])
        require(min(wt)>0,'unloaded port node')
        f = spread(p,np.asarray(actions[port]),wt)
        for nid, force in zip(ids,f,strict=True):
            applied[nid] += force
    loads = np.asarray(list(applied.values()))
    total = v6(loads.sum(axis=0),np.cross(xyz[np.array(list(applied))-1],loads).sum(axis=0))
    require(small(total+case['post_J'],.001,.05),'global to local transfer')
    return applied,total


def deck(model, parent):
    lines = ['/BATCH','/TITLE,Step 2C P16 '+model.name+' | engineering_release: false',
             '! static11.rst '+parent['global_rst_sha256'],'/PREP7','/NOPR',
             'ET,1,SHELL181','KEYOPT,1,3,2','KEYOPT,1,8,0',
             f"MP,EX,1,{parent['E_mpa']}", f"MP,PRXY,1,{parent['nu']}"]
    for sec,t in model.thickness.items():
        lines += [f'SECTYPE,{sec},SHELL',f'SECDATA,{t},1,0,5','SECOFFSET,MID']
    for (x,y,z),nid in model.nodes.items():
        lines.append(f'N,{nid},{x},{y},{z}')
    lines += ['TYPE,1','MAT,1']
    last = None
    for eid,(_,sec,ids) in enumerate(model.elements,1):
        if sec!=last:
            lines.append(f'SECNUM,{sec}')
            last = sec
        lines.append(f'EN,{eid},'+','.join(map(str,ids)))
    for mast,slave in model.ties:
        lines.append(f'CERIG,{mast},{slave},ALL')
    lines += [f'NSEL,S,LOC,Y,{-DEPTH}', 'D,ALL,ALL,0','ALLSEL,ALL','/GOPR','FINISH',
              '/SOLU','ANTYPE,STATIC,NEW','NLGEOM,OFF','EQSLV,SPARSE','NSUBST,1',
              'KBC,1','OUTRES,ALL,NONE','OUTRES,NSOL,ALL','OUTRES,RSOL,ALL','OUTRES,STRS,ALL']
    for step,lc in enumerate(LCS,1):
        loads,_ = forces(model,parent['cases'][lc])
        lines += [f'/COM,{lc} set {step}','/NOPR','ALLSEL,ALL','FDELE,ALL,ALL',f'TIME,{step}']
        for node,row in sorted(loads.items()):
            for dof,value in zip(('FX','FY','FZ'),row):
                lines.append(f'F,{node},{dof},{value:.15E}')
        lines += ['/GOPR','SOLVE']
    # Independently interrogate all four outward surfaces via MAPDL POST1.
    lines += ['FINISH','/POST1','/NOPR','RSYS,0','SHELL,TOP','*CFOPEN,probe,txt']
    for step in range(1,len(LCS)+1):
        lines += ['ALLSEL,ALL',f'SET,{step},1']
        for face in TOES:
            eids = [i for i,(k,_,_) in enumerate(model.elements,1) if k=='post_'+face]
            lines += [f'ESEL,S,ELEM,,{eids[0]},{eids[-1]}','NSLE,S']
            for station in WITNESSES:
                for nid in model.probes[face,station][1:4:2]:
                    lines += [f'*GET,sp,NODE,{nid},S,Y',f'*VWRITE,{float(step)},{float(nid)},sp',
                              '(F5.0,F12.0,E25.16)']
    lines += ['*CFCLOS','ALLSEL,ALL','/GOPR','FINISH','/EXIT,NOSAVE']
    result = '\n'.join(lines)+'\n'
    require('NSEL,R' not in result and result.count('NSEL,S')==1, 'selection regression')
    return result.encode('ascii')


FILES = ('p16.inp','p16.rst','p16.out','p16.err','probe.txt','launch.json')


def _launch_once(folder, input_data):
    require(Path(sys.executable)==PYTHON and EXE.is_file() and folder.parent.parent==RUNS
            and folder.name in CASES,'unexpected solver environment')
    local(folder).mkdir()
    tmp = folder/'scratch'
    tmp.mkdir()
    create(folder/'p16.inp',input_data)
    cmd = [str(EXE),'-b','-p','ansys','-np','2','-smp','-s','noread','-dir',str(folder),
           '-j','p16','-i',str(folder/'p16.inp'),'-o',str(folder/'p16.out')]
    with _lock():
        result = subprocess.run(cmd,cwd=folder,env=environment(tmp,solver=True),
                                creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    log = dict(command=cmd, exit_code=result.returncode, solver='ANSYS 18.0',exe_sha256=file_sha(EXE),
               input_sha256=file_sha(folder/'p16.inp'), engineering_release=False)
    create(folder/'launch.json',canonical(log).encode())
    return result.returncode


def launch(folder,input_data):
    for attempt in range(3):
        rc = _launch_once(folder,input_data)
        if rc==0:
            return
        log = folder/'p16.out'
        require(rc==7 and attempt<2 and log.is_file() and 'ANSYS license not available' in
                log.read_text('ascii','replace') and not (folder/'p16.rst').exists()
                and not (folder/'p16.lock').exists(),f'MAPDL returned {rc} in {folder}')
        failed = local(folder.with_name('unstarted_'+folder.name+'_'+str(attempt)))
        require(not failed.exists() and local(folder).parent==failed.parent,'invalid startup log path')
        folder.rename(failed)
        print('Preserved license failure before PREP7 at '+str(failed),flush=True)


def log_audit(folder, expected):
    require(folder.parent.parent==RUNS and folder.name in CASES and not (folder/'p16.lock').exists(),
            'locked or foreign analysis')
    launch_info = strict_loads(local(folder/'launch.json').read_text('utf8'))
    cmd = launch_info['command']
    require(launch_info['exit_code']==0 and launch_info['engineering_release'] is False
            and cmd[0]==str(EXE) and cmd[cmd.index('-dir')+1]==str(folder)
            and cmd[cmd.index('-i')+1]==str(folder/'p16.inp')
            and cmd[cmd.index('-o')+1]==str(folder/'p16.out')
            and launch_info['exe_sha256']=='309742f7c7b44f66d15c13bfd7ae3ff237924529f3d74ce226466d9fa44855dc'
            and launch_info['input_sha256']==file_sha(folder/'p16.inp')
            and (folder/'p16.inp').read_bytes()==expected, 'launcher or regenerated APDL mismatch')
    log,err = (local(folder/name).read_text('ascii',errors='replace') for name in ('p16.out','p16.err'))
    require('ANSYS RUN COMPLETED' in log and re.search(r'Release:\s+Release 18\.0\s+Build:\s+18\.0',log)
            and not re.search(r'\*\*\*\s*(ERROR|FATAL)\s*\*\*\*|negative pivot|zero pivot|'
                              r'small equation solver pivot|unconstrained model|rigid body motion|'
                              r'solution has not converged|command is ignored',log+err,re.I),'solver status')
    counts = {}
    for k in ('ERROR','WARNING'):
        ns = re.findall(rf'NUMBER OF {k}\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)',log,re.I)
        require(ns, 'solver counts missing')
        counts[k.lower()+'_count'] = max(map(int,ns))
    require(counts['error_count']==0 and counts['warning_count']==0, 'unreviewed MAPDL diagnostics')
    hashes = {n:file_sha(local(folder/n)) for n in FILES}
    return dict(**counts,exit_code=0,solver='ANSYS 18.0',files_sha256=hashes,
                rst_sha256=hashes['p16.rst'],archive='E_ONLY_NO_SUBMIT',engineering_release=False)


def field_vm(t):
    x,y,z,xy,yz,xz = np.moveaxis(t,-1,0)
    return np.sqrt(((x-y)**2+(y-z)**2+(z-x)**2)/2+3*(xy**2+yz**2+xz**2))


def reactions(rst,idx,model,case):
    val,nid,dof = rst.nodal_reaction_forces(idx)
    require(len(val)==6*len(model.base) and set(nid)==set(model.base)
            and set(dof)==set(range(1,7)), 'wrong constrained ring')
    rf = np.zeros((len(model.nodes),6))
    rf[nid-1,dof-1] = val
    moment = np.cross(model.xyz,rf[:,:3]).sum(axis=0)+rf[:,3:].sum(axis=0)
    result = v6(rf[:,:3].sum(axis=0),moment)
    _, applied = forces(model,case)
    residual = applied+result
    require(small(residual) and small(result-case['post_J']), 'force or moment equilibrium failed')
    return dict(applied=applied.tolist(),reaction=result.tolist(),residual=residual.tolist(),
                deviation_from_parent=(result-case['post_J']).tolist())


def projection_indices(model):
    # Raw v180 ENS is element-local. The 2nd four corners are SHELL,TOP
    # in these files. Verify this in POST1 on BOTH orientations in every set.
    # For these axis-aligned quads, local x or y coincides with +/- global Y.
    adjacent = defaultdict(list)
    xyz = model.xyz
    for eid,(label,_,nodes) in enumerate(model.elements):
        if not label.startswith('post_'):
            continue
        face = label[-2:]
        i,j,k,l = xyz[np.array(nodes)-1]
        a,b = j-i,l-i
        sign = 1 if face.endswith('+') else -1
        require(np.cross(a,b)['xyz'.index(face[0])]*sign>0 and (a[1]==0)!=(b[1]==0),
                'inconsistent RHS outward normal')
        for pos,nid in enumerate(nodes):
            adjacent[face,nid].append((eid,4+pos,int(a[1]==0)))
    result = []
    for (face,s),nodes in model.probes.items():
        for j,n in enumerate(nodes):
            items = adjacent[face,n]
            count = (2 if j==0 else 4)//(2 if abs(s)==HALF else 1)
            require(len(items)==count,'incomplete patch for toe probe')
            result.append(tuple(np.array(items,dtype=int).T))
    return result


def extrapolate(s04,s10):
    return 1.67*s04-.67*s10


def profile_table(data, model, indices):
    rows = np.asarray([data[idx].mean() for idx in indices]).reshape(len(model.probes),-1)
    result = {}
    for (face,s),row in zip(model.probes,rows,strict=True):
        result[f'{face}@{s:g}'] = dict(face=face,station_mm=s, sy_mpa=row.tolist(),
                                     sigma_hs_mpa=float(extrapolate(row[1],row[3])))
    return result


def verify_post1(data,model,measurements,step):
    # At a corner the two sides have the same node ID but distinct normals.
    sampled = [(model.probes[face,s][j],data[f'{face}@{s:g}']['sy_mpa'][j])
               for face in TOES for s in WITNESSES for j in (1,3)]
    ids,sy = zip(*sampled)
    require(list(ids)==measurements[:,1].tolist() and np.all(measurements[:,0]==step),
            'wrong POST1 samples')
    diff = np.max(abs(measurements[:,2]-sy))
    require(diff<1.e-5,'SHELL,TOP surface or RSYS,0 mismatch')
    return float(diff)


def field_summary(model,data,disp,indices):
    vm = field_vm(data)
    imax,jmax = np.unravel_index(vm.argmax(),vm.shape)
    label,_,nodes = model.elements[imax]
    node = nodes[jmax%4]
    usum = np.linalg.norm(disp[:,:3],axis=1)
    maximum = float(usum.max())
    require(np.isfinite(data).all() and np.isfinite(disp).all() and 0.<maximum<3.
            and usum[np.array(model.base)-1].max()<1.e-9,'unstable or unconstrained patch')
    p16 = np.array([k=='P16' for k,_,_ in model.elements])
    return dict(max_usum_mm=maximum,peak_vm_mpa=float(vm.max()), peak_element=int(imax+1),
                peak_group=label,peak_nid=int(node), peak_side='TOP' if jmax>=4 else 'BOT',
                p16_vm_mpa=float(vm[p16].max()),peak_xyz_mm=model.xyz[node-1].tolist(),
                toe=profile_table(data,model,indices))


def read_results(folder,model,parent):
    from ansys.mapdl import reader
    rst = reader.read_binary(str(folder/'p16.rst'))
    require(np.array_equal(rst.time_values,np.arange(1,6)) and dict(rst.mesh.ekey)=={1:181}
            and np.array_equal(rst.mesh.nnum,np.arange(1,len(model.nodes)+1))
            and np.allclose(rst.mesh.nodes,model.xyz,rtol=0,atol=1.e-6),'submodel mesh mismatch')
    for i,t in model.thickness.items():
        require(rst.section_data[i][3]==t and rst.section_data[i][0]==2,'SHELL thickness mismatch')
    require(rst.materials[1]['EX']==parent['E_mpa'] and rst.materials[1]['PRXY']==parent['nu'],
            'material mismatch')
    require(len(rst.mesh.elem)==len(model.elements),'element count drift')
    for e in rst.mesh.elem:
        _,sec,nodes = model.elements[e[8]-1]
        require(e[0]==e[1]==1 and e[3]==sec and tuple(e[10:14])==nodes, 'binary connectivity')
    indices = projection_indices(model)
    probes = np.loadtxt(folder/'probe.txt').reshape(len(LCS),PROBE_COUNT,3)
    solved = {}
    for idx,lc in enumerate(LCS):
        ids,u = rst.nodal_solution(idx)
        enum,rows,_ = rst.element_solution_data(idx,'ENS')
        require(np.array_equal(ids,rst.mesh.nnum) and np.array_equal(enum,np.arange(1,len(model.elements)+1)),
                'missing result vectors')
        data = np.asarray(rows,dtype=float).reshape(len(enum),8,6)
        case = parent['cases'][lc]
        info = field_summary(model,data,u,indices)
        info.update(reactions(rst,idx,model,case))
        info['post1_max_diff_mpa'] = verify_post1(info['toe'],model,probes[idx],idx+1)
        solved[lc] = info
        if lc=='LC1':
            gravity, u_gravity = data,u
        if lc=='LC5':
            solved['LC1+LC5'] = field_summary(model,data+gravity,u+u_gravity,indices)
    return solved


def nominal_states(parent):
    rows = parent['cases']
    return {**{k:r['sigma_nom_mpa'] for k,r in rows.items()},
            'LC1+LC5':float(nominal(np.array(rows['LC1']['smisc_36_to_40'])
                                    +rows['LC5']['smisc_36_to_40']))}


def critical(solved, states=STATES, fixed=None):
    """One physical station, one face and one sign convention for a cycle."""
    paths = solved['LC1']['toe']
    def values(key):
        return {k:solved[k]['toe'][key]['sigma_hs_mpa'] for k in states}
    def span(key):
        hs = values(key)
        return max(hs.values())-min(hs.values())
    key = fixed or max(sorted(paths),key=span)
    hs = values(key)
    ctrl = max(hs,key=lambda k:abs(hs[k]))
    return dict(path=key, signed_hs_mpa=hs, delta_hs_mpa=span(key),
                max_state=max(hs,key=hs.get), min_state=min(hs,key=hs.get),
                amplitude_state=ctrl, max_abs_hs_mpa=abs(hs[ctrl]))


def gb3811(dominant, other, basic, ultimate=470.):
    """Tables 31-33 (normal stresses). Return the range at fixed signed r."""
    require(abs(dominant)>=abs(other) and dominant!=0 and basic>0, 'invalid stress cycle')
    r = other/dominant
    if r<=0:
        allowable = (5/(3-2*r) if dominant>0 else 2/(1-r))*basic
    else:
        allowable = (1.67 if dominant>0 else 2.)*basic/(1-(1-basic/(.45*ultimate))*r)
    return min(allowable, (.75 if dominant>0 else .9)*ultimate)*(1-r)


def z14_life(delta):
    """Z14 reference. Between knees use an explicit continuous m=5 index.

    The supplied scan of 16.2.2-3 shows no square on the knee. Avoid
    presenting the dimensionally continued estimate as a code lifetime.
    """
    require(delta>0,'positive stress range required')
    if delta<14.:
        return 1.e8, 'lower_bound'
    if delta<=26.:
        return min(1.e8,5.e6*(26./delta)**5), 'knee_m5_index_only'
    return min(5.e6,9.e10/delta**3), 'm3_branch'


def fatigue(values):
    """Screen a *single signed path*. K3/K4 are scenarios, not a weld certificate."""
    low, high = min(values.values()),max(values.values())
    require(math.isfinite(high-low) and high>low, 'constant or invalid stress history')
    dominant,other = (high,low) if abs(high)>=abs(low) else (low,high)
    delta = abs(high-low)
    out = dict(min_mpa=low,max_mpa=high,delta_mpa=delta,stress_ratio=other/dominant,
               cycles=2000000,engineering_release=False)
    for key,basic in (('K3',45.),('K4',27.),('Z14',None)):
        limit = 36. if basic is None else gb3811(dominant,other,basic)
        ratio = limit/delta
        # 3811 provides a class and an allowable, not an S-N inversion.
        # Keep this m=3 normalisation separate from the code check.
        life,kind = z14_life(delta) if basic is None else (2.e6*ratio**3,'m3_index_only')
        out[key] = dict(allowable_range_mpa=limit,safety_factor=ratio,margin_pct=100*(ratio-1),
                        equivalent_cycles=life,life_kind=kind,
                        basic_minus_one_mpa=basic,within_reference=ratio>=1.)
    return out


def nominal_fatigue(parent):
    """A corner may not change during a cycle. Check every physical corner."""
    solved = parent['cases']
    records = {}
    for i in (1,2):
        for j in (3,4):
            values = {}
            for lc in LCS:
                s = solved[lc]['smisc_36_to_40']
                values[lc]=s[0]+s[i]+s[j]
            values['LC1+LC5']=values['LC1']+values['LC5']
            v = {lc:values[lc] for lc in STATES}
            records[f'{i}/{j}'] = dict(signed_mpa=v,check=fatigue(v))
    return dict(corners=records,minimum_factor={k:min(v['check'][k]['safety_factor']
                for v in records.values()) for k in ('K3','K4','Z14')},
                largest_delta_mpa=max(r['check']['delta_mpa'] for r in records.values()))


def describe(solved, model, parent, *, corner):
    """Do not average through a folded corner or select different points per load."""
    names = [name for name,row in solved['LC1']['toe'].items()
             if (abs(row['station_mm'])==HALF)==corner]
    focus = max((critical(solved,fixed=name) for name in sorted(names)),key=lambda r:r['delta_hs_mpa'])
    key = focus['path']
    state = focus['amplitude_state']
    nominal_peak = nominal_states(parent)
    by_lc = {}
    for lc,result in solved.items():
        r = result['toe'][key]
        by_lc[lc] = dict(sigma_nom_mpa=nominal_peak[lc],sigma_hs_mpa=r['sigma_hs_mpa'],
                         sigma_04t_mpa=r['sy_mpa'][1],sigma_10t_mpa=r['sy_mpa'][3],
                         scf=abs(r['sigma_hs_mpa'])/nominal_peak[lc],
                         signed_ratio=r['sigma_hs_mpa']/nominal_peak[lc])
    face,s = key.split('@')
    ids = model.probes[face,float(s)]
    coord = model.xyz[np.array(ids)-1]
    return dict(**focus,case_metrics=by_lc,scf=by_lc[state]['scf'],sigma_nom_mpa=nominal_peak[state],
                path_ids=ids,path_xyz_mm=coord.tolist(), global_path_mm=(coord+parent['xyz_mm']).tolist(),
                candidate_count=len(names), raw_case_envelope=critical(solved,LCS,key),
                fatigue_screen=fatigue(focus['signed_hs_mpa']),projection='corner_one_side' if corner else 'flat')


def solve_or_verify(batch, name, parent, *, live=False):
    model = build_mesh(name)
    folder = local(batch/name)
    inp = deck(model,parent)
    if live:
        print(f'ANSYS 18.0 / {name} / {len(model.elements)} SHELL181',flush=True)
        launch(folder,inp)
    audit = log_audit(folder,inp)
    if not live:
        sealed = strict_loads(local(folder/'receipt.json').read_text('utf8'))
        require(sealed['files_sha256']==audit['files_sha256'],'RST/receipt mismatch')
    solved = read_results(folder,model,parent)
    mesh = model.metrics()
    info = dict(name=name,mesh=mesh,fields=solved,
                hotspot=describe(solved,model,parent,corner=False),
                corner=describe(solved,model,parent,corner=True),
                engineering_release=False)
    residuals = np.array([solved[k]['residual'] for k in LCS])
    audit.update(name=name,folder=str(folder),global_rst_sha256=parent['global_rst_sha256'],
                 submodel_sha256=digest(info),max_force_residual_n=float(abs(residuals[:,:3]).max()),
                 max_moment_residual_nmm=float(abs(residuals[:,3:]).max()),
                 max_usum_mm=max(s['max_usum_mm'] for s in solved.values()),
                 probe_count=PROBE_COUNT*len(LCS),probe_max_diff_mpa=max(solved[k]['post1_max_diff_mpa'] for k in LCS))
    audit['receipt_sha256'] = digest(audit)
    if live:
        create(folder/'receipt.json',canonical(audit).encode())
    require((folder/'receipt.json').read_bytes()==canonical(audit).encode(),'submodel seal mismatch')
    return dict(**info,receipt=audit)


def change(first,second):
    return (second/first-1)*100.


def comparisons(jobs):
    def metrics(k):
        v = jobs[k]
        hot = v['hotspot']
        return dict(hs_mpa=hot['max_abs_hs_mpa'],scf=hot['scf'],delta_hs_mpa=hot['delta_hs_mpa'],
                    corner_mpa=v['corner']['max_abs_hs_mpa'],
                    peak_vm_mpa=max(s['peak_vm_mpa'] for s in v['fields'].values()),
                    u_mm=v['receipt']['max_usum_mm'],patch_mass_kg=v['mesh']['mass_kg'],
                    **{code:hot['fatigue_screen'][code]['safety_factor'] for code in ('K3','K4','Z14')})
    def pair(a,b):
        first,second = metrics(a),metrics(b)
        return {k:change(v,second[k]) for k,v in first.items()}
    require(len({j['hotspot']['path'] for j in jobs.values()})==1,'hotspot migrated: review pairing')
    return dict(coarse_to_fine_pct=pair('coarse','fine'),fine_to_refined_pct=pair('fine','refined'),
                plated_refinement_pct=pair('reinforced','reinforced_refined'),
                reinforcement_pct=pair('fine','reinforced'),
                reinforcement_refined_pct=pair('refined','reinforced_refined'))


def evaluate(batch, sk, source, *, live=False):
    require(local(batch).parent==RUNS and batch.is_dir(),'wrong case root')
    with _lock():
        parent = read_global(sk,source)
    jobs = {name:solve_or_verify(batch,name,parent,live=live) for name in CASES}
    require(len({j['receipt']['rst_sha256'] for j in jobs.values()})==len(CASES),'reused RST')
    differences = comparisons(jobs)
    # A single physical station must control all five searches. Mesh changes
    # are assessed on the structural hotspot and its signed service range.
    tolerances = dict(coarse_to_fine_pct=2.,fine_to_refined_pct=1.,plated_refinement_pct=1.)
    passed = all(abs(differences[step][metric])<limit for step,limit in tolerances.items()
                 for metric in ('hs_mpa','delta_hs_mpa'))
    require(passed,'P16 fixed toe hotspot has not converged')
    for baseline,plated in (('fine','reinforced'),('refined','reinforced_refined')):
        a,b = [local(batch/key/'p16.inp').read_text('ascii').splitlines() for key in (baseline,plated)]
        diff = [(x,y) for x,y in zip(a,b,strict=True) if x!=y]
        require(len(diff)==2 and diff[0][0].startswith('/TITLE,') and
                diff[1]==('SECDATA,8.0,1,0,5','SECDATA,16.0,1,0,5'),
                'reinforcement must change only the flange thickness')
        require(jobs[baseline]['hotspot']['delta_hs_mpa']>jobs[plated]['hotspot']['delta_hs_mpa'],
                'no improvement in the fixed path stress range')
    pdfs = [next((DOCS.parent/'LlmWpfPrototype'/'KnowledgeBase'/d).glob('*.pdf'))
            for d in ('GB_T_3811_2008','GB_50017_2017')]
    return dict(global_input=parent,states=list(STATES),raw_cases=list(LCS),
                surface_offsets_mm=list(DISTANCES),nominal_mpa=nominal_states(parent),
                nominal_fatigue=nominal_fatigue(parent), jobs=jobs, comparisons=differences,
                convergence_passed=passed,convergence_limits_pct=tolerances,
                cut_planes_mm=dict(x=CUT,z=CUT,y=-DEPTH),flange_xz_dimensions_mm=[145.,145.],
                p16_attachment='continuous paired edge lines, CERIG, midsurface drop 4.5 mm',
                standard_sources={f.name:file_sha(f) for f in pdfs},
                fatigue_assumptions=dict(cycles=2000000,spectrum='S4',usage='B7',classification='E8',
                                         steel_ultimate_mpa=470.,detail='O.2 3.6/4.6 | K.0.5 #33 analogy',
                                         z14_knee_extension='5e6*(26/delta)**5 (scenario only)',
                                         formal_weld_certification=False),
                engineering_release=False)
