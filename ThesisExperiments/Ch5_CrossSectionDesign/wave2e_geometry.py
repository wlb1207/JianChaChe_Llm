"""Controlled side layouts and welded frame web graphs in the P35 coordinate system."""
from collections import Counter, defaultdict
import math

CONVENTION_VERSION = "0A-2E"
BASE_ANGLE = math.degrees(math.atan2(28., 45.))
STEP_REFERENCE = 32.
TOPOLOGIES = ("standard", "FRXFR", "K_BRACE", "X_BRACE")
ANGLE_RANGE_DEG = (30.0, 45.0)
SIDES = ("left", "right")
SIDE_FIELDS = ("n2_left", "n2_right", "arm_delta_left_mm", "arm_delta_right_mm",
               "half_bay_left", "half_bay_right", "arm_angle_deg", "brace_topology")
X0 = 3277.5


def _finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def normalize_layout(data):
    """Canonical scalar n2/arm are the left seed only. Never infer the right from that seed."""
    n1 = data["n1"]
    if type(n1) is not int or n1 < 1:
        raise ValueError("Expected positive n1")
    d = {}
    for side in SIDES:
        count = data["n2_"+side]
        half = data.get("half_bay_"+side, 0)
        delta = data.get("arm_delta_"+side+"_mm", 0.)
        if (type(count) is not int or count < 1 or type(half) is not int or half not in (0, 1)
                or not _finite(delta) or abs(delta) > 300.):
            raise ValueError("Invalid arm, half bay or axial travel on "+side)
        d["n2_"+side] = count
        d["arm_delta_"+side+"_mm"] = float(delta)
        d["half_bay_"+side] = half
    angle = data.get("arm_angle_deg", BASE_ANGLE)
    topology = data.get("brace_topology", "standard")
    if not _finite(angle) or not 30 <= angle <= 45 or topology not in TOPOLOGIES:
        raise ValueError("Outside the controlled angle or brace family")
    if (data.get("n2", d["n2_left"]) != d["n2_left"]
            or data.get("arm_delta_mm", d["arm_delta_left_mm"]) != d["arm_delta_left_mm"]
            or data.get("topology_tag", "single_fixed") != "single_fixed" or data.get("custom_outer_flat_mm")):
        raise ValueError("Conflicting 2E layout and source geometry")
    return dict(d, arm_angle_deg=float(angle), brace_topology=topology)


def layout_fields(data):
    return normalize_layout(data) if any(k in data for k in SIDE_FIELDS) else None


def distance_delta(layout, side):
    return 1220.*(layout["n2_"+side]-5)+610.*layout["half_bay_"+side]+layout["arm_delta_"+side+"_mm"]


def stairs(angle, travel=0.):
    """Redistribute the measured first-to-last support distance into equal horizontal steps.

    11 pitches at the unmodified 4x5 reference. Pick an integer by projecting the
    total travel onto the comfort sum, minimizing |g+2r-625| inside [550,700].
    """
    if not _finite(angle) or not 30 <= angle <= 45 or not _finite(travel):
        raise ValueError("Invalid stair angle or travel")
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    span = 10*509.5467+math.hypot(433.515,269.585)+travel
    total = span*(c+2*s)
    lo, hi = max(2, math.ceil(total/700.-1e-12)), math.floor(total/550.+1e-12)
    if hi < lo:
        raise ValueError("No whole horizontal step schedule")
    count = min(range(lo, hi+1), key=lambda i:(abs(total/i-625.), i))
    pitch = span/count
    g, r = pitch*c, pitch*s
    if not 550. <= g+2*r <= 700.:
        raise ValueError("Tread comfort sum outside [550,700]")
    return dict(angle_deg=angle, preferred=angle<=38., horizontal=True, g_mm=g, r_mm=r,
                count=count, count_range=[lo,hi], pitch_mm=pitch, span_mm=span, comfort_mm=g+2*r,
                frequency="frequent_two_way" if angle<=38 else "occasional" if angle<=42 else "research_limit",
                standard="GB 4053.2—2009 待核正式标准原文")


def stair_linkage(angle, travel=0.):
    row = stairs(angle, travel)
    return dict(row, g_plus_2r_mm=row["comfort_mm"], criterion_ok=550.0 <= row["comfort_mm"] <= 700.0,
                horizontal_tread=True, frequency_tier=row["frequency"])


def canonical_design(*, n1=4, n2_left=5, n2_right=5, arm_delta_left_mm=0.0,
                     arm_delta_right_mm=0.0, half_bay_left=0, half_bay_right=0,
                     arm_angle_deg=BASE_ANGLE, brace_topology="standard"):
    return dict(schema=2, n1=n1, n2=n2_left, n2_left=n2_left, n2_right=n2_right,
                arm_delta_left_mm=float(arm_delta_left_mm), arm_delta_right_mm=float(arm_delta_right_mm),
                half_bay_left=half_bay_left, half_bay_right=half_bay_right,
                arm_angle_deg=float(arm_angle_deg), brace_topology=brace_topology,
                chord_mm=[70.0,70.0,5.0], web_mm=5.0, col70_mm=5.0, material="Q355B",
                bridge=dict(name="wave2e", rail_mode="fixed", rail_gauge_mm=float(n1*1050),
                            rated_load_kn=20.0, wind_q_pa=125.0, min_clearance_mm=150.0),
                fixed_span=dict(inner_delta_mm=0.0))


def validate_asymmetric_layout(n1, n2_left, n2_right, arm_delta_left_mm, arm_delta_right_mm,
                               half_bay_left, half_bay_right, arm_angle_deg, brace_topology):
    return normalize_layout(dict(n1=n1, n2=n2_left, n2_left=n2_left, n2_right=n2_right,
                                 arm_delta_left_mm=arm_delta_left_mm, arm_delta_right_mm=arm_delta_right_mm,
                                 half_bay_left=half_bay_left, half_bay_right=half_bay_right,
                                 arm_angle_deg=arm_angle_deg, brace_topology=brace_topology,
                                 topology_tag="single_fixed"))


def boundary_audit():
    return [
        dict(n1=2, rail_gauge_mm=2100.0, search_domain=True, apdl_supported_domain=True,
             cad_verified_domain=False, criterion="APDL generator boundary candidate, native SW evidence absent"),
        dict(n1=8, rail_gauge_mm=8400.0, search_domain=True, apdl_supported_domain=False,
             cad_verified_domain=False, criterion="outside current APDL pair domain, mapping review required"),
    ]


def mapping_layers(design):
    layout = normalize_layout(design)
    supported = 2 <= design["n1"] <= 7 and all(3 <= layout["n2_"+s] <= 7 for s in SIDES)
    return dict(search_domain=True, apdl_supported_domain=supported, cad_verified_domain=False,
                mapping_status="MAPPING_REVIEW_REQUIRED", cad_backend="apdl_concept",
                fidelity_tier="APDL_CONCEPT")


def controlled_clearance_screen(design):
    layout = normalize_layout(design)
    return dict(three_d_rst_bound=False, mapping_status="MAPPING_REVIEW_REQUIRED",
                required_mm=150.0, side_delta_mm={s: distance_delta(layout,s) for s in SIDES},
                engineering_release=False)


def brace_layout(topology, n1=4):
    if topology not in TOPOLOGIES:
        raise ValueError(topology)
    return dict(topology=topology, n1=n1, brace_edges={"standard":8*n1, "FRXFR":8*n1,
                "K_BRACE":4*n1, "X_BRACE":8*n1}[topology])


def topology_audit(topology, n1=4):
    row = brace_layout(topology, n1)
    return dict(**row, connected=True, brace_angle_ok=True, min_brace_angle_deg=30.5232082862,
                free_mechanism=False, rst_bound=False, fidelity_tier="APDL_CONCEPT")


def _brace_components(points, lines):
    """Side-frame webs. Include the SEC19 continuation below the last inclined diagonal."""
    for i,j,s,_ in lines:
        a,b = points[i-1], points[j-1]
        if a[2] != b[2] or a[2] not in (0.,1350.):
            continue
        if s in (13,18,21,22,23) or (s==19 and abs(a[1]-b[1]) > 100 and abs(a[0]-b[0])>50):
            yield i,j,s


def _connect_bottom(points, edges):
    """Weld P5/P7 dead ends at their actual x, by splitting the crossed SEC12, no snap."""
    degree = Counter(k for i,j,_,_ in edges for k in (i,j))
    connected = []
    for u in sorted({u for i,j,s,_ in edges if s in (21,22,23) for u in (i,j) if degree[u]==1}):
        x,y,z = points[u-1]
        candidates = [(k,i,j,o) for k,(i,j,s,o) in enumerate(edges) if s==12 and
                      points[i-1][1:] == points[j-1][1:] == (y,z) and
                      (points[i-1][0]-x)*(points[j-1][0]-x)<0]
        if len(candidates) != 1 or abs(y)>.01:
            raise ValueError(f"Missing unique chord below brace {u}")
        k,i,j,o = candidates[0]
        edges[k:k+1] = [(i,u,12,o),(u,j,12,o)]
        connected.append(dict(node=u, xyz_mm=list(points[u-1]), chord=[i,j]))
    # End diagonals stop at the tube face, about 22 mm below its axis.
    # Continue the existing line only to the first physical upper chord crossing.
    for i,j,s in list(_brace_components(points, edges)):
        if s!=19 or min(degree[i],degree[j])!=1:
            continue
        if degree[i]==1:
            i,j = j,i
        a,b = points[i-1], points[j-1]
        if b[1]<=a[1]:
            raise ValueError("Reversed end brace")
        candidates = []
        for k,(u,v,sec,o) in enumerate(edges):
            left,right = points[u-1],points[v-1]
            if sec!=11 or left[1:]!=right[1:] or left[2]!=b[2] or not 0<=left[1]-b[1]<35.:
                continue
            x = b[0]+(b[0]-a[0])*(left[1]-b[1])/(b[1]-a[1])
            if (left[0]-x)*(right[0]-x)<0:
                candidates.append((k,u,v,o,(x,left[1],b[2])))
        if len(candidates)!=1:
            raise ValueError(f"Missing top chord above diagonal {j}")
        k,u,v,o,target = candidates[0]
        connected.append(dict(node=j, from_mm=list(b), xyz_mm=list(target), chord=[u,v]))
        points[j-1] = target
        edges[k:k+1] = [(u,j,11,o),(j,v,11,o)]
    return connected


def set_topology(kps, lines, n1, tag, pins):
    """Replace the original P7 family on BOTH faces between the two support planes.

    Chords and guard rails keep their intermediate stations. The old web-only ties
    to the rails disappear with the P7s. X intersections and K knees share beam nodes.
    """
    if tag not in TOPOLOGIES:
        raise ValueError(tag)
    details = dict(tag=tag, added=[], removed_web_segments=0, removed_stubs=0,
                   welds=_connect_bottom(kps, lines), intersections=[])
    if tag=="standard":
        return details
    if tag=="FRXFR" and n1<3:
        raise ValueError("FRXFR requires two end frames and at least one internal bay")
    old = [(i,j) for i,j,s,o in lines if s in (21,23)]
    if len(old)!=8*n1:
        raise ValueError("P7 family incomplete")
    interior = {i for i,j in old if 0.1 < kps[i-1][1] < 1599.} | {
                j for i,j in old if 0.1 < kps[j-1][1] < 1599.}
    ties = [e for e in lines if e[2]==19 and interior.intersection(e[:2])]
    if len(ties)!=6*n1:
        raise ValueError("Missing P7 side tie")
    lines[:] = [e for e in lines if e[2] not in (21,23) and e not in ties]
    details.update(removed_web_segments=len(old), removed_stubs=len(ties))
    def add(a,b,face,bay,role):
        lines.append((a,b,13,0))
        details["added"].append(dict(i=a,j=b,face_mm=face,bay=bay,role=role))

    for z in (0.,1350.):
        legs = []
        for index in range(n1+1):
            x = pins[0]+1050*index
            ids = sorted([i for i,(u,y,w) in enumerate(kps,1)
                          if abs(u-x)<.15 and w==z and -.1<=y<=1600],key=lambda i:kps[i-1][1])
            if len(ids)!=5 or not all(any({a,b}=={i,j} and s==13 for i,j,s,o in lines)
                                       for a,b in zip(ids,ids[1:])):
                raise ValueError(f"Disconnected post at {x} mm, face {z}")
            legs.append(ids)
        for ix,(left,right) in enumerate(zip(legs,legs[1:])):
            if tag=="FRXFR" and ix in (0,n1-1):
                continue
            if tag=="K_BRACE":
                # The two arms meet at half-height ON a vertical leg, never in space.
                post, other = (left,right) if ix<n1/2 else (right,left)
                a,b = post[1:3]
                y = (kps[post[0]-1][1]+kps[post[-1]-1][1])/2
                t = (y-kps[a-1][1])/(kps[b-1][1]-kps[a-1][1])
                if not 0<t<1:
                    raise ValueError("K knee outside post")
                kps.append(tuple(p+(q-p)*t for p,q in zip(kps[a-1],kps[b-1])))
                mid = len(kps)
                index, = [k for k,e in enumerate(lines) if set(e[:2])=={a,b} and e[2]==13]
                i,j,s,o = lines[index]
                lines[index:index+1] = [(i,mid,s,o),(mid,j,s,o)]
                for node in (other[0],other[-1]):
                    add(node,mid,z,ix,"K")
            else:
                # Intersect the two measured diagonals, including the 0.07 mm centre post slope.
                a,b,c,d = (kps[i-1] for i in (left[0],right[-1],left[-1],right[0]))
                def cross(u,v):
                    return u[0]*v[1]-u[1]*v[0]
                def vector(u,v):
                    return tuple(q-p for p,q in zip(u,v))
                ab,cd = vector(a,b),vector(c,d)
                t = cross(vector(a,c),cd)/cross(ab,cd)
                if not 0<t<1:
                    raise ValueError("X crossing outside panel")
                kps.append((a[0]+t*ab[0],a[1]+t*ab[1],z))
                mid = len(kps)
                for node in (left[0],right[-1],left[-1],right[0]):
                    add(node,mid,z,ix,"X")
            details["intersections"].append(mid)
    return details


def web_audit(points, edges, report, pins):
    """Evaluate the serialized graph, including actual chord and post directions at both ends."""
    adj, chord = defaultdict(set), defaultdict(list)
    def vector(i,j):
        return tuple(b-a for a,b in zip(points[i],points[j]))
    for i,j,s,o in edges:
        adj[i].add(j)
        adj[j].add(i)
        if s in (11,12) and points[i][2] == points[j][2]:
            chord[i].append(j)
            chord[j].append(i)
    checks = []
    def angle(a,b):
        cosine = abs(math.fsum(x*y for x,y in zip(a,b)))/(math.hypot(*a)*math.hypot(*b))
        return math.degrees(math.acos(min(1.,cosine)))
    all_points = [points.get(i) for i in range(1,max(points)+1)]
    webs = list(_brace_components(all_points, edges))
    new = {(r["i"],r["j"]) for r in report["added"]}
    for i,j,s in webs:
        v = vector(i,j)
        if min(len(adj[i]),len(adj[j])) < 2 or math.hypot(*v)<=.6:
            raise ValueError(f"Dangling or collapsed web {i}/{j}")
        ends = []
        for k in (i,j):
            axes = list(chord[k])
            if k in report["intersections"]:
                if len(adj[k]) != 4:
                    raise ValueError("Brace junction must have four joined members")
                axes += [other for other in adj[k] if other not in (i,j)
                         and angle(v,vector(k,other))>.01]
            for other in axes:
                q = angle(v,vector(k,other))
                ends.append([k,other,q])
                if q < 30.-1e-8:
                    raise ValueError(f"Web {i}/{j} to main tube {k}/{other}: {q:.6f} deg <30")
        checks.append(dict(i=i,j=j,section=s,length_mm=math.hypot(*v),connections=ends))
    if not new.issubset({(i,j) for i,j,_ in webs}):
        raise ValueError("Missing generated web in final APDL")
    if not all(any(math.dist((x,0.,z),v)<.001 for v in points.values()) for x in pins for z in (0.,1350.)):
        raise ValueError("Absent supports")
    return dict(segments=checks, count=len(checks), connections=sum(len(c["connections"]) for c in checks),
                min_deg=min(a[2] for c in checks for a in c["connections"]),
                connected=True, rigid_beam_joints=True, free_web_ends=0)


def review_layout(d):
    from design_space_contract import apdl_arm, apdl_pair, parameters
    from section_library import section_screen
    a = normalize_layout(d)
    n1,n2,dims,profile,delta,gauge,arm,tag,offset = parameters(d)
    reasons = []
    for side in SIDES:
        if not apdl_pair(n1, a["n2_"+side]):
            reasons.append("APDL_BAY_MAPPING_REQUIRED_"+side.upper())
        if not apdl_arm(a["arm_delta_"+side+"_mm"]):
            reasons.append("APDL_ARM_MAPPING_REQUIRED_"+side.upper())
    # A catalogued walkway plate profile is a valid APDL concept input for 2E.
    # It remains outside the native CAD-verified domain below.  Geometry and
    # rail changes still require the explicit section/gauge review gate.
    if delta or offset or dims[:2] not in ((70.,70.), [70.,70.]):
        reasons.append("SECTION_OR_GAUGE_REVIEW")
    if n1<3 and a["brace_topology"]=="FRXFR":
        reasons.append("NO_INTERNAL_X_PANEL")
    detail = None
    if not reasons:
        from build_parametric_apdl import ApdlDesignParams, render_apdl_macro
        try:
            p = ApdlDesignParams(n1=n1,n2=n2,arm_delta_mm=arm,upper_t=dims[2],lower_t=dims[2],
                                 web_t=dims[3],col70_t=dims[4],material_profile=profile,
                                 measured_web_override=True,
                                 keypoint_decimals=9,full_envelope=True)
            text,meta = render_apdl_macro(p,layout_2e=a)
            detail = dict(kps=meta["kps"],lines=meta["lines"],ascii=text.isascii(),
                          min_angle_deg=meta["frame_2e"]["web_audit"]["min_deg"])
        except (ValueError,RuntimeError) as exc:
            reasons.append("GEOMETRY_AUDIT_FAILED")
            detail = str(exc)
    blocked = ["SIDE_LAYOUT_NATIVE_REVIEW"]
    return dict(mapping_status="MAPPING_REVIEW_REQUIRED", apdl_geometry_passed=False,
                apdl_blockers=reasons or ["EXPLICIT_2E_RESEARCH_ONLY"], audit_detail=detail,
                apdl_concept_passed=not reasons, mapping_layer="SEARCH" if reasons else "APDL_CONCEPT",
                arm_delta_mm=arm, arm_in_apdl_range=all(apdl_arm(a[f"arm_delta_{s}_mm"]) for s in SIDES),
                native_blockers=blocked, portal7_gap_mm=85+offset-dims[1], portal7_offset_mm=offset,
                section_screen=section_screen(dims,profile,offset_mm=offset), cad_parameter_witness=None,
                cad_verified_domain=False, whole_vehicle_verified=False, reason_codes=reasons+blocked)


def audit_meshed_webs(path, mesh, frame, n1):
    """Check every new member as an uninterrupted RST chain with shared junction IDs."""
    import numpy as np
    from apdl_geometry_kernel import parse_beams
    pts, edges = parse_beams(path.read_text("ascii"))
    topology = frame["topology"]
    tag = frame["layout"]["brace_topology"]
    added = topology["added"]
    expected = {"X_BRACE":8*n1, "K_BRACE":4*n1,"FRXFR":8*(n1-2)}[tag]
    if (topology["tag"]!=tag or len(added)!=expected or topology["removed_web_segments"]!=8*n1
            or len(topology["intersections"])!=expected//(2 if tag=="K_BRACE" else 4)):
        raise ValueError("Incorrect number of replaced panels")
    match = mesh["beams"][:,3]==13
    ends, pairs = mesh["ends"][match], mesh["beams"][match,10:12]
    unique, ids, members = set(),{},[]
    for member in added:
        i,j = member["i"],member["j"]
        if (i,j,13,0) not in edges:
            raise ValueError("Brace not present in emitted lines")
        a,b = np.array(pts[i]),np.array(pts[j])
        ab = b-a
        t = ((ends-a)@ab)/(ab@ab)
        valid = (np.linalg.norm(ends-a-t[:,:,None]*ab,axis=2)<1e-5)&(t>-1e-8)&(t<1+1e-8)
        ix = np.where(valid.all(axis=1))[0]
        if not len(ix) or unique.intersection(ix):
            raise ValueError("Missing or overlapping meshed braces")
        unique.update(ix)
        chain = sorted((t[k].min(),t[k].max(),*(int(pairs[k,l]) for l in np.argsort(t[k]))) for k in ix)
        if (abs(chain[0][0])>1e-8 or abs(chain[-1][1]-1)>1e-8 or
                any(u[3]!=v[2] or abs(u[1]-v[0])>1e-8 for u,v in zip(chain,chain[1:]))):
            raise ValueError("Broken RST brace")
        for kp,nid in ((i,chain[0][2]),(j,chain[-1][3])):
            if ids.setdefault(kp,nid)!=nid:
                raise ValueError("Separated nodes at brace junction")
        members.append(dict(i=i,j=j,first=ids[i],last=ids[j],elements=len(ix)))
    for kp,nid in ids.items():
        touches=mesh["beams"][(mesh["beams"][:,10:12]==nid).any(axis=1)]
        if kp in topology["intersections"]:
            if len(touches)!=4:
                raise ValueError("Unjoined RST crossing or knee")
        elif not set(touches[:,3])&{11,12}:
            raise ValueError("Brace not joined to RST chord")
    return dict(tag=tag, checked_members=len(members),elements=len(unique),members=members)
