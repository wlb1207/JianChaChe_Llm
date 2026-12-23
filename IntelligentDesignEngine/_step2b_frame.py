"""Reduced elastic screen. Six DOFs per welded joint, no MAPDL or calibration data.

Timoshenko tube stiffness, closed-cell torsion, in-plane bilinear deck membrane,
tributary masses. No credit for plate bending in the global stiffness.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import LinearOperator, eigsh, splu

from ._step2b_loads import inventory, knowledge, load_book, section
from .skeleton_model import WIDTH


def _tubes(sk, xyz):
    mat = knowledge().materials
    ends = np.array([(m.ni-1, m.nj-1) for m in sk.members])
    delta = xyz[ends[:,1]]-xyz[ends[:,0]]
    length = np.linalg.norm(delta, axis=1)
    local_x = delta/length[:,None]
    local_y = np.cross([0.,0.,1.], local_x)
    local_y[np.linalg.norm(local_y, axis=1) < 1.e-8] = [0.,1.,0.]
    local_y /= np.linalg.norm(local_y, axis=1)[:,None]
    axes = np.stack((local_x, local_y, np.cross(local_x, local_y)), axis=1)
    b, h, t = np.array([m.tube for m in sk.members]).T
    e = np.array([mat[m.material]["elasticModulusMpa"] for m in sk.members])
    g = e/(2*(1+np.array([mat[m.material]["poissonRatio"] for m in sk.members])))
    area, iz, iy, _ = np.array([section(*m.tube) for m in sk.members]).T
    torsion = 2*t*(b-t)**2*(h-t)**2/(b+h-2*t)
    k = np.zeros((len(ends),12,12))
    for i, v in ((0, e*area/length), (3, g*torsion/length)):
        k[:,i,i] = k[:,i+6,i+6] = v
        k[:,i,i+6] = k[:,i+6,i] = -v
    for p, q, sign, inertia in ((1,5,1,iz), (2,4,-1,iy)):
        shear = 12*e*inertia/(g*(.5*area)*length**2)
        m = e*inertia/(length**3*(1+shear))
        v, t1 = 12*m, sign*6*length*m
        a, d = (4+shear)*length**2*m, (2-shear)*length**2*m
        ix = np.array([p,q,p+6,q+6])
        k[:,ix[:,None],ix] = np.array([[v,t1,-v,t1], [t1,a,-t1,d], [-v,-t1,v,-t1], [t1,d,-t1,a]]).transpose(2,0,1)
    rot = np.zeros_like(k)
    for i in (0,3,6,9):
        rot[:,i:i+3,i:i+3] = axes
    return ends, rot.transpose(0,2,1) @ k @ rot, k @ rot, rot, (area, 2*iy/b, 2*iz/h)


def _membrane(sk, xyz):
    # Condense the membrane to the bearing rectangle. Physical overhang
    # mass is retained; eccentricities and shell bending are resolved in MAPDL.
    ids = np.array([p.bearing_node_ids for p in sk.plates])-1
    width = np.linalg.norm(xyz[ids[:,1]]-xyz[ids[:,0]],axis=1)
    thickness = np.asarray([p.thickness_mm for p in sk.plates])
    mat = knowledge().materials[sk.plates[0].material]
    nu = mat["poissonRatio"]
    D = mat["elasticModulusMpa"]/(1-nu*nu)*np.array([[1,nu,0],[nu,1,0],[0,0,(1-nu)/2]])
    dx = xyz[ids[:,3]]-xyz[ids[:,0]]
    l = np.linalg.norm(dx, axis=1)
    u = dx/l[:,None]
    v = np.array([0.,0.,1.])
    ax, az = np.array([-1,-1,1,1]), np.array([-1,1,1,-1])
    k = np.zeros((len(ids),12,12))
    stress_operators = []
    for xi in (-1/math.sqrt(3), 1/math.sqrt(3)):
        for eta in (-1/math.sqrt(3), 1/math.sqrt(3)):
            d1 = ax*(1+az*eta)/(2*l[:,None])
            d2 = az*(1+ax*xi)/(2*width[:,None])
            b1 = d1[:,:,None]*u[:,None,:]
            b2 = d2[:,:,None]*v
            b3 = d1[:,:,None]*v + d2[:,:,None]*u[:,None,:]
            B = np.stack([b1,b2,b3],axis=1).reshape(-1,3,12)
            k += B.transpose(0,2,1) @ D @ B * (thickness*l*width/4)[:,None,None]
            stress_operators.append(D @ B)
    return ids, k, np.stack(stress_operators)


def _assemble(sk, xyz, beam_nodes, beams, panel_nodes, panels, lumped):
    def ix(nodes, width):
        return (6*nodes[:,:,None]+np.arange(width)).reshape(len(nodes),-1)
    bd, pd = ix(beam_nodes,6), ix(panel_nodes,3)
    indices = np.vstack([bd,pd])
    coeff = np.vstack([beams,panels])
    shape = 6*len(xyz)
    mat = coo_matrix((coeff.ravel(),(np.repeat(indices,12,axis=1).ravel(),
                                    np.tile(indices,(1,12)).ravel())),shape=(shape,shape)).tocsc()
    free = np.ones(shape, dtype=bool)
    for panel in sk.plates:
        for i in panel.corner_node_ids:
            free[6*(i-1):6*i] = False
    for p in sk.supports:
        for d in p.restraints:
            free[6*(p.node_id-1)+"XYZ".index(d[-1])] = False
    solve = splu(mat[free][:,free]).solve
    roots = np.zeros((len(xyz),6))
    roots[:,:3] = np.sqrt(lumped[:,None]/1000)
    s = roots.ravel()[free]
    op = LinearOperator((len(s),len(s)), matvec=lambda v:s*solve(s*v), dtype=float)
    # Largest eigenvalue of sqrt(M) K^-1 sqrt(M). No artificial inertia
    # on rotations. A fixed non-symmetric start excites both sway parities.
    eigen, modes = eigsh(op, k=1, which="LA", tol=1.e-8, ncv=10,
                         v0=np.sin(1.01+np.arange(len(s))*1.7))
    if not eigen[0] > 0:
        raise ValueError("frame stiffness degenerate")
    mode = np.zeros(shape)
    mode[free] = solve(s*modes[:,0])
    return bd, pd, free, solve, mode, float(1/(2*math.pi*math.sqrt(eigen[0])))


@lru_cache(maxsize=128)
def _patch_stress(l, thickness, nu, force, width=WIDTH):
    """Navier simply supported plate with centred 100 x 100 mm uniform pressure."""
    p = np.arange(1,100,2)*math.pi
    a, b = p[:,None]/l, p[None,:]/width
    series = 4*force/(l*width)*np.sinc(50*a/math.pi)*np.sinc(50*b/math.pi)/(a*a+b*b)**2
    x, y = (6*(series*term).sum()/thickness**2 for term in (a*a+nu*b*b, b*b+nu*a*a))
    return math.sqrt(x*x+y*y-x*y)


def screen_frame(sk, data, inv=None):
    """Condense all eleven right-hand sides on the same elastic stiffness."""
    if inv is None:
        inv = inventory(sk)
    xyz = np.array([n.xyz for n in sk.nodes])
    ids, K, local, rot, (area, wy, wz) = _tubes(sk, xyz)
    sheet, P, plane_stress = _membrane(sk, xyz)
    mass = np.array([inv["nodal_kg"][n.id] for n in sk.nodes])
    links = {i:j for p in sk.plates for i,j in zip(p.corner_node_ids,p.bearing_node_ids,strict=True)}
    for i,j in links.items():
        mass[j-1] += mass[i-1]
        mass[i-1] = 0.
    bd, pd, free, solve, mode, f1 = _assemble(sk, xyz, ids, K, sheet, P, mass)
    patch = max((p for p in sk.plates if p.zone == "mid"),
                key=lambda p: sk.node(p.corner_node_ids[3]).x_mm-sk.node(p.corner_node_ids[0]).x_mm)
    corners = patch.bearing_node_ids
    loads = load_book(sk, data, {p.id:p.xyz for p in sk.nodes}, None, corners)
    rhs = np.zeros((len(xyz),6,len(loads)))
    for i,c in enumerate(loads):
        rhs[:,:3,i] = -mass[:,None]*np.asarray(c["acel_mm_s2"])/1000
        for j,f in c["forces"].items():
            rhs[j-1,:3,i] += f
    u = np.zeros((6*len(xyz),len(loads)+1))
    u[free,:-1] = solve(rhs.reshape(6*len(xyz),-1)[free])
    u[:,-1] = mode
    ub, up = u[bd], u[pd]
    forces = local @ ub
    strain = .5*np.sum((rot @ ub)*forces, axis=1)
    membrane = .5*np.sum(up*(P @ up), axis=1)
    energies = np.vstack([strain, membrane])
    axial = np.stack((-forces[:,0],forces[:,6]), axis=1)
    stress = (np.abs(axial)/area[:,None,None] + np.abs(forces[:,[4,10]])/wy[:,None,None]
              + np.abs(forces[:,[5,11]])/wz[:,None,None]).max(axis=1)
    # Pure point-load rib flexure is missed by static condensation.
    last = "right_tip" if sk.layout["right_arm_mm"] >= sk.layout["left_arm_mm"] else "left_tip"
    tip_rib = next(m for m in sk.members if (m.ni,m.nj)==tuple(sk.layout[last]))
    b, h, t = tip_rib.tube
    stress[tip_rib.id-1,4] += loads[4]["live_n"]*sk.length(tip_rib)/4/(2*section(b,h,t)[1]/h)
    # Recover in-plane von Mises stress at all four Gauss points for every
    # static set. The patch bending norm is an additional upper bound at LC7.
    sx, sz, txz = np.moveaxis(plane_stress @ up, 2, 0)
    plate_stress = np.sqrt(sx**2-sx*sz+sz**2+3*txz**2).max(axis=0)
    plate_stress[patch.id-1,6] += _patch_stress(
        sk.node(corners[3]).x_mm-sk.node(corners[0]).x_mm, patch.thickness_mm,
        knowledge().materials[patch.material]["poissonRatio"], loads[6]["live_n"],sk.layout["walkway_width_mm"])
    all_stress = np.vstack([stress, plate_stress])
    disp = u.reshape(len(xyz),6,-1)[:,:3]
    for i,j in links.items():
        disp[i-1] = disp[j-1]
    groups = [m.group for m in sk.members]+["plate"]*len(sk.plates)
    mode_energy = {g: float(energies[np.array(groups)==g,-1].sum()*100/energies[:,-1].sum())
                   for g in sorted(set(groups))}
    approx = dict(f1_hz=round(f1, 7), dominant_axis="xyz"[np.max(abs(disp[:,:,-1]),axis=0).argmax()],
                  strain_energy_share_pct=mode_energy, model="elastic_frame_membrane_lumped_mass")
    cases = {}
    for i, c in enumerate(loads):
        cases[c["case"]] = dict(
            energy=energies[:,i], displacement=disp[:,:,i], axial=axial[:,:,i], stress=all_stress[:,i],
            metrics=dict(load_case=c["case"], title=c["title"], live_n=c["live_n"],
                         max_usum_mm=float(np.linalg.norm(disp[:,:,i],axis=1).max()),
                         max_uy_mm=float(abs(disp[:,1,i]).max())))
    return cases, approx
