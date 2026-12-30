"""Coincident chord ends, common translations and finite plate bending stiffness.

The four-bolt elastic strip model is a study assumption. It is not a test of
bolt pretension, slip, prying, ultimate strength or a measured joint curve.
"""
from collections import defaultdict
import math
import numpy as np
from ..ansys_compiler import require


def plate_stiffness(plates, beams, registry):
    """N/mm per bolt in series, then sum k*r² about both end-plate axes."""
    from ..mfg.norm_gates import flange_gate
    left,right = plates
    spacing = [dict(plate=plate["id"],**flange_gate(plate)) for plate in plates]
    holes = np.asarray(left["bores"],float)
    require(holes.shape==(4,5) and np.allclose(holes,right["bores"])
            and np.allclose(holes[:,4],11.) and all(p["joint"]=="M20" for p in plates),
            "end plate drilling or bolt size")
    offsets = holes[:,1:3]-np.array(left["flange_joint"][1:])
    dy,dz = np.ptp(offsets,axis=0)
    require(np.allclose(abs(offsets),[dy/2,dz/2]) and dy>0 and dz>0
            and len(set(map(tuple,offsets)))==4,"asymmetric bolt grid")
    # M20 coarse-thread tensile stress area and one diameter of effective
    # anchorage in addition to the grip. Elastic length is in mm.
    grip = sum(p["thickness_mm"] for p in plates)
    bolt = 206000.*245./(grip+20.)
    strips=[]
    for p,e in zip(plates,beams):
        t,height,width = p["shape"][2]
        require(t==p["thickness_mm"] and width>dz+22,"invalid flange geometry")
        reach = (dz-e["section"][2])/2
        effective = min(dy,height/2,2*reach)-2*holes[0,4]
        require(reach>0 and effective>0,"invalid bolt lever arm")
        # Cantilever under a tip load, I = b_eff t³ / 12. Ribs ignored.
        k = registry[p["material"]].E_mpa*effective*t**3/(4*reach**3)
        strips.append(dict(plate=p["id"],reach_mm=reach,width_mm=effective,
                           thickness_mm=t,k_n_mm=k))
    k = 1./(1./bolt+sum(1./r["k_n_mm"] for r in strips))
    return dict(strips=strips,bolt_spacing=spacing,bolt_k_n_mm=bolt,series_k_n_mm=k,
                kry_nmm_rad=k*float(offsets[:,1]@offsets[:,1]),
                krz_nmm_rad=k*float(offsets[:,0]@offsets[:,0]))


def compile_joints(g,layout,items,registry):
    """Separate only opposing physical chord ends at a paired flange.

    Reallocate the already counted plate kit from the generic nearest-four
    scheme to the two bearing nodes. Preserve its actual centroid for loads.
    """
    g["transport_cuts_mm"]=list(map(float,layout["cuts"]))
    g["detached_towers"]=bool(layout.get("detach_towers"))
    groups=defaultdict(list)
    for p in items:
        if "flange_joint" in p and not p["terminal_flange"]:
            groups[tuple(p["flange_joint"])].append(p)
    counts=defaultdict(int)
    nodes=list(g["nodes"])
    original={tuple(pt):i for i,pt in enumerate(nodes,1)}
    ledger={p["id"]:p for p in g["ledger"]}
    stock={p["id"]:p for p in items}
    ends=defaultdict(list)
    for idx,e in enumerate(g["beams"]):
        part=stock[e["part"]]
        if part.get("splice_id"):
            e["crossing_plate"]=part["splice_id"]
            e["through_id"]=stock[part["splice_id"]]["through_id"]
        if e["kind"].endswith(" chord"):
            for end in ("i","j"):
                ends[e[end]].append((idx,end))
    joints=[]
    for (x,y,z),parts in sorted(groups.items()):
        node=original[tuple(np.round((x,y,z),7))]
        pair=sorted(ends[node],key=lambda row:row[1],reverse=True)
        require([s for _,s in pair]==["j","i"] and node not in dict(g["rigid"]),
                "flange does not join two opposite chord ends")
        beams=[g["beams"][i] for i,_ in pair]
        plates=sorted((p for p in parts if p["kind"]=="bolted splice flange"),
                      key=lambda p:p["flange_side"])
        require([p["flange_side"] for p in plates]==[-1,1]
                and len(parts)==18 and sum(p["kind"]=="M20 shank" for p in parts)==4
                and all(abs(stock[b["part"]]["module_mm"][j]-x)<1.e-6
                        for b,j in zip(beams,(1,0))),"incomplete chord hardware")
        stiffness=plate_stiffness(plates,beams,registry)
        right=len(nodes)+1
        nodes.append(nodes[node-1].copy())
        beams[1]["i"]=right
        beam_entry=ledger[beams[1]["part"]]
        beam_entry["distribution"]=[(right if n==node else n,w) for n,w in beam_entry["distribution"]]
        masses=[0.,0.]
        for p in parts:
            entry=ledger[p["id"]]
            require(not entry["beam"],"hardware counted as beam")
            fraction=.5 if p["kind"]=="M20 shank" else float(entry["pos"][0]>x)
            entry["distribution"]=[(n,w) for n,w in ((node,1-fraction),(right,fraction)) if w]
            for j,w in enumerate((1-fraction,fraction)):
                masses[j]+=entry["kg"]*w
        counts[x]+=1
        joints.append(dict(x_mm=x,xyz_mm=[x,y,z],i=node,j=right,
                           elements=[idx for idx,_ in pair],
                           members=[b["part"] for b in beams],hardware_ids=[p["id"] for p in parts],
                           masses_kg=masses,mass_kg=sum(masses),**stiffness))
    require(all(n==4 for n in counts.values()) and all(
            x in counts for x in g["transport_cuts_mm"][1:-1]),"missing four-chord splice")
    g["nodes"]=np.asarray(nodes)
    g["splices"]=joints
    g["masses"]=np.zeros(len(nodes))
    for p in ledger.values():
        if not p["beam"]:
            for i,w in p["distribution"]:
                g["masses"][i-1]+=w*p["kg"]
    require(abs(g["masses"].sum()-math.fsum(p["kg"] for p in ledger.values()
                if not p["beam"]))<1.e-7,"duplicate flange mass")


def connections(g):
    return [(r["i"],r["j"]) for r in g.get("splices",())]


def shared_dofs(g,dofs):
    """Exact UX/UY/UZ/ROTX kinematic constraints, not penalty springs."""
    for i,j in connections(g):
        dofs[j-1,:4]=dofs[i-1,:4]
    _,index=np.unique(dofs.ravel(),return_inverse=True)
    return index.reshape(dofs.shape)


def apdl(g):
    if not g.get("splices"):
        return []
    rows=["! Flange normal X. Equal translations and twist, elastic RY/RZ.",
          "ET,4,COMBIN14","KEYOPT,4,2,5","ET,5,COMBIN14","KEYOPT,5,2,6"]
    for n,p in enumerate(g["splices"]):
        i,j=p["i"],p["j"]
        rows.extend(f"CP,{4*n+k},{label},{i},{j}" for k,label in
                    enumerate(("UX","UY","UZ","ROTX"),1))
        for a,key in enumerate(("kry_nmm_rad","krz_nmm_rad")):
            real=10001+2*n+a
            rows.extend([f"TYPE,{4+a}",f"R,{real},{p[key]:.15E}",f"REAL,{real}",f"E,{i},{j}"])
    return rows
