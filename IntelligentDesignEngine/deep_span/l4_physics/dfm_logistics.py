"""DFM, transport segmentation, and physical splice effects on the real graph."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import math
import numpy as np
from scipy.sparse import csc_matrix

from ..elevation_v1 import mechanistic_diagnosis as md
from ..m1_physics import graph_dsl as dsl
from ..m2_core import mechanics
from ..mfg.norm_gates import bolt_spacing_gate
from . import consistent_buckling as cb

MAX_SEGMENT_MM = 12500.0


@dataclass(frozen=True)
class SpliceStation:
    x_mm: float
    segment_left_mm: float
    segment_right_mm: float
    moment_nmm: float
    moment_ratio_vs_peak: float
    node_id: int


@dataclass(frozen=True)
class DfmAuditReport:
    passed: bool
    segment_lengths_mm: tuple
    splice_stations: tuple
    min_weld_angle_deg: float
    max_wall_thickness_ratio: float
    insulated_joint_checks: tuple
    governing_weld_joint: dict | None = None
    governing_wall_thickness_pair: dict | None = None
    bolt_spacing_checks: tuple = ()
    engineering_release: bool = False

    def record(self):
        return asdict(self)


def master_displacements(basis, fields):
    """Recover independent DOFs from the full R1 displacement field."""
    R,dofs=basis["R"],basis["dofs"]
    local=np.einsum("nij,snj->nis",np.linalg.inv(R),fields,optimize=True)
    out=np.zeros((basis["K"].shape[0],len(fields)))
    out[dofs]=local
    if not np.allclose(local,out[dofs],rtol=1.e-8,atol=1.e-7):
        raise ValueError("inconsistent rigid links or flange DOFs")
    return out


def signed_resultants(g, basis, fields):
    """Element x end x (N, My, Mz) x case. End I is positive in compression."""
    U=master_displacements(basis,fields)
    parts=np.einsum("easj,ejc->easc",basis["S"],U[basis["ix"]],optimize=True)
    units=[]
    for e in g["beams"]:
        section=e["section"]
        A,Iy,Iz,_=md.section(section)
        w,h=section[1:3]
        if section[0]=="I":
            h=section[3]
        elif section[0]=="CTUBE":
            w=h=2*section[2]
        units.append([A,2*Iy/h,2*Iz/w])
    return parts*np.asarray(units)[:,None,:,None]


def _resultants_for_state(g,basis,field):
    return signed_resultants(g,basis,[field])[...,0]


def bending_moment_envelope(g,basis,fields,resultants=None):
    """Compute M(x) from the exact M2 end resultants for every analyzed state."""
    if resultants is None:
        resultants=signed_resultants(g,basis,fields)
    values=np.hypot(resultants[:,:,1],resultants[:,:,2]).max(axis=(1,2))
    nodes=np.asarray(g["nodes"],dtype=float)
    x=np.array([(nodes[e["i"]-1,0]+nodes[e["j"]-1,0])/2. for e in g["beams"]])
    return x,values


def _rigid_components(g):
    parent = {i: i for i in range(1, len(g["nodes"]) + 1)}

    def root(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for link in [*g.get("rigid", ()), *((p["i"],p["j"]) for p in g.get("splices",()))]:
        a, b = int(link[0]), int(link[1])
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[ra] = rb
    return root


def _primary_member(edge):
    return edge.get("zone","") in {"root_truss","mid_truss","outer_truss","portal",
                                   "end_tower","deck_walkway"}


def _connection(g,a,b,node_a,node_b,flanges):
    """A shared FE joint alone does not prove two tube faces meet."""
    left,right=a.get("kind"),b.get("kind")
    if (node_a,node_b) in flanges:
        return "bolted chord flanges"
    for e,other,node in ((a,b,node_a),(b,a,node_b)):
        if e.get("crossing_plate") and e["j"]==node:
            if e["through_id"] in (other.get("part"),other.get("through_id")):
                return "crossing plate"
    if g.get("geometry_revision")=="R1":
        from ..m1_physics.ssot_audit import _TUBE_SEATS, CHORDS
        kinds={left,right}
        if kinds.issubset(CHORDS):
            return "direct tube weld"  # a flange exemption needs compiled hardware
        if kinds & CHORDS and kinds & {"tower post","sill end shoe"}:
            return "tower end flange"
        if kinds & CHORDS and "portal leg" in kinds:
            return "portal base plate"
        if left not in _TUBE_SEATS.get(right,()) and right not in _TUBE_SEATS.get(left,()):
            # Two tubes both terminate on a third receiver, e.g. diagonals
            # on opposite faces of a post. There is no tube-to-tube weld.
            return "separate faces"
        if "floor joist" in kinds and a.get("grade")!=b.get("grade"):
            return "insulated saddle"
    return "direct tube weld"


def joint_inventory(g):
    nodes=np.asarray(g["nodes"],dtype=float)
    root=_rigid_components(g)
    flanges={(p[k],p[m]) for p in g.get("splices",()) for k,m in (("i","j"),("j","i"))}
    attached={}
    for idx,e in enumerate(g["beams"]):
        if not _primary_member(e):
            continue
        for node,other in ((e["i"],e["j"]),(e["j"],e["i"])):
            d=nodes[other-1]-nodes[node-1]
            length=np.linalg.norm(d)
            if not np.isfinite(length) or length<1.e-7:
                raise ValueError("zero length member at weld")
            attached.setdefault(root(node),[]).append((idx,d/length,e,node))
    for joint,rows in attached.items():
        for i,(aa,u,a,na) in enumerate(rows):
            for bb,v,b,nb in rows[i+1:]:
                if aa==bb or ("part" in a and a["part"]==b.get("part")):
                    continue
                dot=float(np.clip(u@v,-1.,1.))
                connection=_connection(g,a,b,na,nb,flanges)
                if connection=="direct tube weld" and dot<=-1.+1.e-12:
                    continue  # inline continuation only, never discard an acute branch
                theta=math.degrees(math.acos(dot))
                yield dict(joint_component=int(joint),beam_i=aa,beam_j=bb,node_i=int(na),node_j=int(nb),
                           part_i=a.get("part"),part_j=b.get("part"),connection=connection,
                           kind_i=a.get("kind",""),kind_j=b.get("kind",""),
                           zone_i=a.get("zone",""),zone_j=b.get("zone",""),
                           dot=dot,theta_deg=theta,weld_access_angle_deg=min(theta,180.-theta))


def member_intersection_angles(g, *, return_details=False):
    details=tuple(row for row in joint_inventory(g) if row["connection"]=="direct tube weld")
    values=np.asarray([r["weld_access_angle_deg"] for r in details],dtype=float)
    return (values,details) if return_details else values


def _wall_thickness(e):
    s = e["section"]
    if s[0] == "HREC":
        return float(s[3])
    if s[0] == "I":
        return min(float(s[3]), float(s[4]))
    if s[0] == "CTUBE":
        return float(s[2]) - float(s[1])
    if s[0] == "RECT":
        return min(map(float, s[1:]))
    return float(s[-1])


def wall_thickness_ratio(g, *, return_details=False):
    """Compare thicknesses only for adjacent primary members at a real joint."""
    pairs=[]
    for row in joint_inventory(g):
        if row["connection"]!="direct tube weld":
            continue
        t,u=(_wall_thickness(g["beams"][row[key]]) for key in ("beam_i","beam_j"))
        if min(t,u)<=0:
            raise ValueError("missing wall thickness")
        pairs.append(dict(row,thickness_i_mm=t,thickness_j_mm=u,ratio=max(t,u)/min(t,u)))
    if not pairs:
        value, governing = 1.0, None
    else:
        governing = max(pairs, key=lambda item: (item["ratio"], item["beam_i"], item["beam_j"]))
        value = float(governing["ratio"])
    if return_details:
        return value, tuple(pairs), governing
    return value


def _insulated_joint_checks(g, spec):
    registry = spec.registry()
    root = _rigid_components(g)
    attached = {}
    for idx, e in enumerate(g["beams"]):
        for node in (int(e["i"]), int(e["j"])):
            attached.setdefault(root(node), []).append((idx, e))
    checks = []
    seen = set()
    for node, rows in attached.items():
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                idx_a, edge_a = rows[i]
                idx_b, edge_b = rows[j]
                if idx_a == idx_b:
                    continue
                mat_a, mat_b = edge_a["grade"], edge_b["grade"]
                family_a, family_b = registry[mat_a].family, registry[mat_b].family
                if family_a == family_b:
                    continue
                pair_key = (int(node), min(idx_a, idx_b), max(idx_a, idx_b))
                if pair_key in seen:
                    continue
                seen.add(pair_key)
                required = dsl.detail(registry, mat_a, mat_b)
                required_callout = str(required[2])
                required_pad = float(required[3])
                required_pitch = float(required[4])
                required_clearance = float(required[5])
                valid_details = []
                for row in getattr(spec, "joints", ()):
                    values = tuple(row)
                    text = " ".join(map(str, values)).lower()
                    same_materials = {str(mat_a), str(mat_b)} <= {str(values[0]), str(values[1])} if len(values) >= 2 else False
                    if same_materials and required_callout.lower() in text:
                        valid_details.append(values)
                insulated = any(
                    len(row) >= 6 and float(row[3]) >= required_pad and
                    float(row[4]) >= required_pitch and float(row[5]) >= required_clearance
                    for row in valid_details)
                checks.append(dict(
                    node_id=int(node), beam_i=idx_a, beam_j=idx_b,
                    material_a=mat_a, material_b=mat_b,
                    families=sorted((family_a, family_b)),
                    required_callout=required_callout,
                    required_pad_mm=required_pad,
                    required_bolt_pitch_mm=required_pitch,
                    required_end_plate_clearance_mm=required_clearance,
                    insulated=bool(insulated),
                    bolt_pitch_mm=required_pitch if insulated else 0.0,
                    end_plate_clearance_mm=required_clearance if insulated else 0.0,
                    engineering_release=False))
    return tuple(checks)


def choose_splice_stations(g, x_mm, moment_nmm, max_segment_mm=MAX_SEGMENT_MM, *, fields=None):
    """Read the CAD transport plan. Report local end moments, never move a cut."""
    cuts = np.asarray(g["transport_cuts_mm"],float)
    lengths = np.diff(cuts)
    if not len(lengths) or not np.isfinite(cuts).all() or min(lengths)<=0:
        raise ValueError("invalid CAD transport boundaries")
    peak = max(float(np.max(moment_nmm)),1.e-12)
    stations=[]
    for j,x in enumerate(cuts[1:-1],1):
        group=[p for p in g["splices"] if abs(p["x_mm"]-x)<1.e-6]
        if len(group)!=4 or any(abs(g["nodes"][p["i"]-1][0]-x)>1.e-6 for p in group):
            raise ValueError("transport cut is not a four-chord flange")
        if fields is None:
            moment,node=max((float(moment_nmm[idx]),p["i"]) for p in group for idx in p["elements"])
        else:
            def face(p):
                drift=fields[:,p["i"]-1,4:6]-fields[:,p["j"]-1,4:6]
                return float(np.hypot(drift[:,0]*p["kry_nmm_rad"],
                                      drift[:,1]*p["krz_nmm_rad"]).max())
            moment,node=max((face(p),p["i"]) for p in group)
        stations.append(SpliceStation(float(x),float(lengths[j-1]),float(lengths[j]),
                                      moment,moment/peak,node))
    return tuple(stations),tuple(map(float,lengths))


def audit_dfm(g, basis, fields, spec, *, max_segment_mm=MAX_SEGMENT_MM, resultants=None):
    x, moment = bending_moment_envelope(g, basis, fields, resultants)
    stations, lengths = choose_splice_stations(g, x, moment, max_segment_mm, fields=fields)
    angles, angle_details = member_intersection_angles(g, return_details=True)
    if not len(angles):
        raise ValueError("no direct weld checked")
    min_angle = float(np.min(angles))
    ratio, thickness_pairs, thickness_governing = wall_thickness_ratio(g, return_details=True)
    insulated = _insulated_joint_checks(g, spec)
    spacing = []
    for joint in g.get("splices",()):
        checks=joint.get("bolt_spacing",())
        if len(checks)!=2 or {p["plate"] for p in checks}!={s["plate"] for s in joint["strips"]}:
            raise ValueError("missing splice drilling evidence")
        for p in checks:
            measured=bolt_spacing_gate(p["end_mm"],p["edge_mm"],p["pitch_mm"],p["d0_mm"])
            if dict(plate=p["plate"],**measured)!=p:
                raise ValueError("inconsistent splice drilling evidence")
            spacing.append(p)
    insulated_pass = all(x["insulated"] and x["bolt_pitch_mm"] >= 8 and x["end_plate_clearance_mm"] >= 4
                         for x in insulated)
    passed = bool(all(length <= max_segment_mm + 1e-6 for length in lengths) and
                  min_angle >= 30.0 and ratio <= 2.5 and insulated_pass)
    weld_governing = min(angle_details, key=lambda item: item["weld_access_angle_deg"]) if angle_details else None
    return DfmAuditReport(passed, lengths, tuple(asdict(x) for x in stations),
                          min_angle, ratio, insulated, weld_governing, thickness_governing,
                          bolt_spacing_checks=tuple(spacing)), dict(
                              x_mm=x, moment_nmm=moment,
                              angles_deg=angles.tolist(), angle_details=angle_details,
                              thickness_pairs=thickness_pairs,
                              engineering_release=False)


def plate_flexibility(joint):
    """Resolve elastic displacement at one bolt between the bolt and two plates.

    For the same hole positions, k_series/k_bolt is also the rotational
    stiffness relative to the same bolt group with rigid end plates.
    This dimensionless diagnostic is never a beam stiffness multiplier.
    """
    strips=joint["strips"]
    if len(strips)!=2:
        raise ValueError("two end plate strips required")
    k=[joint["bolt_k_n_mm"],*(s["k_n_mm"] for s in strips)]
    if any(not 0.<v<math.inf for v in k):
        raise ValueError("nonphysical plate or bolt stiffness")
    fractions=[joint["series_k_n_mm"]/v for v in k]
    if not math.isclose(math.fsum(fractions),1.,rel_tol=1.e-10):
        raise ValueError("plate and bolt compliance mismatch")
    return dict(ratio_to_rigid_plates=fractions[0],left_plate_share=fractions[1],
                right_plate_share=fractions[2])


def apply_splice_effects(g, basis, spec, stations, parts=(), *, compliance=1.):
    """Assemble ONLY two relative rotational springs per real chord joint.

    md.frame supplies an unmodified elastic matrix and the inertia assembled
    from the re-seated cut ledger. Diagnostic callers receive the exact same
    assembled matrices, never a second copy of the mass or stiffness.
    """
    if not np.isfinite(compliance) or compliance<=0:
        raise ValueError("invalid joint compliance")
    if stations is not None:
        supplied=[float(s.x_mm if isinstance(s,SpliceStation) else s["x_mm"]) for s in stations]
        if supplied!=g["transport_cuts_mm"][1:-1]:
            raise ValueError("non-CAD splice stations")
    joints=g["splices"]
    if "unspliced_K" in basis:
        K=basis["unspliced_K"]
        M=basis["M"]
        a,b,values=[],[],[]
        for p in joints:
            dofs=basis["dofs"]
            i,j=p["i"]-1,p["j"]-1
            if not np.array_equal(dofs[i,:4],dofs[j,:4]):
                raise ValueError("released translation or twist")
            for axis,key in ((4,"kry_nmm_rad"),(5,"krz_nmm_rad")):
                u,v=dofs[i,axis],dofs[j,axis]
                k=p[key]/compliance
                if u==v or not math.isfinite(k) or k<=0:
                    raise ValueError("invalid rotational spring")
                a.extend((u,u,v,v))
                b.extend((u,v,u,v))
                values.extend((k,-k,-k,k))
        K=K+csc_matrix((values,(a,b)),shape=K.shape)
    else:
        if compliance!=1.:
            raise ValueError("recompile the frame for a changed compliance")
        # mechanics.factor has already passed through the branch above.
        K=cb._effective_stiffness(g,basis)
        M=mechanics.h.bind(md.frame,REG=spec.registry())(g)[1]
        if parts:
            masses={p["id"]:p["total_mass_kg"] for p in parts}
            if any(abs(math.fsum(masses[k] for k in j["hardware_ids"])-j["mass_kg"])>1.e-6
                   for j in joints):
                raise ValueError("flange mass changed")
    affected=tuple(sorted({idx for j in joints for idx in j["elements"]}))
    if any(not g["beams"][i]["kind"].endswith(" chord") for i in affected):
        raise ValueError("non-chord splice")
    result=dict(K=K,M=M,affected_elements=affected,
                hardware_mass_kg=math.fsum(p["mass_kg"] for p in joints),
                hardware_details=tuple(joints),measurable_model=True,engineering_release=False)
    if "unspliced_K" not in basis and joints:
        # Retain the reporting field for L4 callers. It is deliberately
        # absent from the solver branch and from the APDL instructions.
        result.update(stiffness_factor=min(plate_flexibility(p)["ratio_to_rigid_plates"]
                                           for p in joints),
                      stiffness_reference="min Ktheta / Ktheta with rigid end plates, diagnostic only")
    return result


def splice_apdl_metadata(effect):
    return dict(affected_elements=list(effect["affected_elements"]),
                hardware_mass_kg=effect["hardware_mass_kg"],
                joints=effect["hardware_details"],
                native_requirement="CP UX UY UZ ROTX, COMBIN14 ROTY and ROTZ, cut-ledger MASS21",
                engineering_release=False)
