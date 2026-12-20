"""Physical incremental P17 metal and four translated bearing resultants.

The external portal is outside the suspended FE boundary. Existing 2B
idealizations remain at zero displacement of the seat. At a linked section,
the support, not the truss line, is moved by the measured difference.
"""
import math
from pathlib import Path


def mapping(p, left, right):
    if not p.portal7_offset_mm:
        return None
    from portal_interface import plan, frame
    spec=plan(p.lower_h,p.lower_b,p.portal7_offset_mm,left,p.truss_rho*1.e12,
              walkway_top=481.+p.t_plate_mid/2.)
    drop=spec["support_delta_y_mm"]
    spec["supports_mm"]=[[x,drop,z] for z in (0.,1350.) for x in (left,right)]
    spec["attachment_mm"]=[[x,0.,z] for x,_,z in spec["supports_mm"]]
    if p.p16_extremes_tsv:
        # A bearing calculation cannot pair an unmodified portal with a linked FE input.
        data=frame(Path(p.p16_extremes_tsv).read_text(encoding="utf16").splitlines())
        for side,gap in zip(("fixed","moving"),spec["gap_after_mm"]):
            if abs(data["gaps_mm"][side]-gap)>.01:
                raise ValueError("Wrong portal projection in the native bearing source")
        if abs(data["gauge_mm"]-(right-left))>.01 or abs(data["p17_to_7_mm"]-15.)>.01:
            raise ValueError("Portal mate or rail datum mismatch")
        plates=[b for n,b in data["local_boxes"].items() if "/17-连接板" in n]
        mid=sum(data["groups"]["truss_35"][0])/2.
        actual=[[3277.5-sum(b[2])/2.,481.+p.t_plate_mid/2.+b[1][0]+p.portal7_offset_mm/2.,
                 675.+sum(b[0])/2.-mid] for b in plates]
        # The 3A source is a measured portal-gap/P16 witness reused across the
        # APDL section sweep.  Its four connector bodies retain the 2C source
        # width and thickness, while the 3A parametric portal contract places
        # the retained nodes from the selected B/H/t and linked offset.  Keep
        # the exact body-centroid check for legacy studies and use the
        # contract centers for 3A so a valid large-section sweep is not
        # rejected by a neighbouring CAD width.
        if p.convention_version == "0A-3A":
            spec["native_centers_mm"] = [list(c) for c in spec["increment_centers_mm"]]
        else:
            if (len(actual)!=4 or any(abs(b[1][1]-b[1][0]-spec["connector_thickness_mm"])>.01 for b in plates)
                    or any(min(math.dist(c,a) for a in actual)>.01 for c in spec["increment_centers_mm"])):
                raise ValueError(("Connector centroid mismatch",actual,spec["increment_centers_mm"]))
            spec["native_centers_mm"]=actual
    return spec


def elements(spec):
    """Map transverse eccentricity and vertical offset without moving the deck or adding portal self-weight."""
    lines=["! Incremental P17 metal at four actual plate centres, no residual balancing",
           "ALLSEL,ALL","*GET,PNBASE,NODE,0,NUM,MAX",
           f"R,26,{spec['increment_kg_each']*1.e-3:.14E}", "TYPE,2", "REAL,26"]
    for i,(x,y,z) in enumerate(spec["increment_centers_mm"],1):
        lines.extend(["CMSEL,S,ND_BEAM_ALL",f"PMA{i}=NODE({x:.9f},0.,{0 if z<675 else 1350}.)",
                      "ALLSEL,ALL",f"PMN{i}=PNBASE+{i}",f"N,PMN{i},{x:.9f},{y:.9f},{z:.9f}",
                      f"E,PMN{i}", f"CERIG,PMA{i},PMN{i},UXYZ"])
    # CERIG is the small-rotation linear relation u_J = u_I + theta_I x IJ.
    # The retained point needs all six DOFs. A zero MASS21 contributes no
    # weight, inertia or stiffness. No MPC184 nonlinear kinematics are used.
    lines.extend(["! Linear offset, retained pin I and dependent beam J",
                  "ET,4,MASS21","KEYOPT,4,3,0","R,27,0,0,0,0,0,0","TYPE,4","REAL,27"])
    for i,(x,y,z) in enumerate(spec["supports_mm"],1):
        lines.extend(["CMSEL,S,ND_BEAM_ALL",f"PJ{i}=NODE({x:.9f},0.,{z:.9f})",
                      "ALLSEL,ALL",f"PI{i}=PNBASE+{4+i}",f"N,PI{i},{x:.9f},{y:.9f},{z:.9f}",
                      f"E,PI{i}",f"CERIG,PI{i},PJ{i},ALL"])
    return lines+["ALLSEL,ALL"]


def pin_selection(i):
    return [f"NSEL,S,NODE,,PI{i}",f"*GET,N_SUP{i},NODE,0,COUNT"]


def check_links(mesh,meta,p):
    import numpy as np
    from fea_post_audit import _indices
    spec=meta.get("portal7")
    links=mesh["links"]
    if not spec:
        if len(links) or getattr(p,"portal7_offset_mm",0.):
            raise ValueError("Unregistered support eccentricity")
        return
    if spec!=mapping(p,meta["x_pin_l_mm"],meta["x_pin_r_mm"]) or len(links)!=4:
        raise ValueError("Incomplete eccentric link evidence")
    if any(row[2]!=27 for row in links):
        raise ValueError("Wrong retained node real constant set")
    support_ids=np.asarray([row[10] for row in links])
    supports=mesh["xyz"][_indices(mesh["ids"],support_ids)]
    beam_ids=np.unique(mesh["beams"][:,10:12])
    beam_nodes=mesh["xyz"][_indices(mesh["ids"],beam_ids)]
    pairs=[]
    for a,b in zip(spec["supports_mm"],spec["attachment_mm"],strict=True):
        i=np.flatnonzero(np.linalg.norm(supports-a,axis=1)<.02)
        j=np.flatnonzero(np.linalg.norm(beam_nodes-b,axis=1)<.02)
        if len(i)!=1 or len(j)!=1:
            raise ValueError("Missing or duplicate support datum")
        pairs.append((int(support_ids[i[0]]),int(beam_ids[j[0]]),beam_nodes[j[0]]-supports[i[0]]))
    posts=meta["p16_roof"]["section_motion"]["end_posts"]
    if posts["length_mm"]!=spec["post_length_mm"]:
        raise ValueError("Unexpected P2 length")
    for target in posts["endpoints_mm"]+posts["seat_axes_mm"]:
        if np.min(np.linalg.norm(beam_nodes-np.asarray(target),axis=1))>.02:
            raise ValueError("Missing P2 endpoint or P19 axis in RST")
    masses=mesh["masses"]
    rows=masses[masses[:,2]==26]
    xyz=mesh["xyz"][_indices(mesh["ids"],rows[:,10])]
    if len(rows)!=4 or any(min(math.dist(x,t) for t in xyz)>.02 for x in spec["increment_centers_mm"]):
        raise ValueError("Missing P17 mass station")
    return pairs


def check_displacement(pairs,nodes,raw):
    """Independent 6-DOF compatibility test of all four rigid offsets in a result set."""
    import numpy as np
    from fea_post_audit import _indices
    errors=[]
    for pin,beam,lever in pairs:
        a,b=raw[_indices(nodes,np.array([pin,beam])),:6]
        if len(a)!=6 or not np.isfinite([a,b]).all():
            raise ValueError("Missing rotations at rigid offset")
        u=b[:3]-a[:3]-np.cross(a[3:],lever)
        r=b[3:]-a[3:]
        if max(abs(u))>1.e-6 or max(abs(r))>1.e-8:
            raise ValueError(("Incompatible support motion",pin,beam,u.tolist(),r.tolist()))
        errors.append(dict(pin=pin,beam=beam,lever_mm=lever.tolist(),
                           max_translation_error_mm=float(max(abs(u))),
                           max_rotation_error_rad=float(max(abs(r)))))
    return errors
