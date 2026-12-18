"""Wave 2B. Independent finite screens on the unchanged 212 bridge profiles.

Only necessary conditions are vectorised. Every reported hit is then checked
on both bridge polygons with the continuous reach and clearance algorithms.
"""
from functools import lru_cache
from itertools import product

import numpy as np

from bridge_design import (DEFAULT_TOWER_EDGE_MAX_GAP_MM, HINGE_DS_MM, HINGE_DY_MM, RADIUS_UPPER_MM,
                           car_for, design_for, fixed_delta, norm_request, score_geometry, section_geometry)
from design_contract import design_hash
from design_space_contract import APDL, SEARCH, mapping_review
from design_status import witness

SECTIONS = ("S0", "S1")
TIERS = tuple(SEARCH["arm_tiers_mm"])
STEP = SEARCH["default_step_mm"]
LO, HI = SEARCH["custom_outer_flat_range_mm"]
# Both the reference half-bays and the custom cuts are explicit redesigns.
FLATS = sorted(set(range(LO,0,50)) | set(range(50,HI+1,50)) | set(range(525,HI+1,525)))
AXES = [range(lo,hi+1) for lo,hi in SEARCH["comparison_window"]]


def blind_width(radius):
    """Gap between adjacent *overall width* intervals, symmetric fixed rail."""
    return max(0.,2*(1220.-2*radius)*45/53)


def width_coverage(radius, flats):
    """Geometric reach of successive N2 intervals, before bridge constraints.

    Per-arm offsets are discrete here. The arm adjustment *within* each interval
    is continuous. Neither the ten-millimetre sample nor CAD is a continuum.
    """
    if radius not in TIERS:
        raise ValueError("Unknown arm tier")
    half = radius*45/53
    next_start = 1220*45/53-half
    reach = half
    used = []
    for f in sorted(set(flats)):
        if f <= 0:
            continue
        if f-half > reach:
            break
        used.append(f)
        reach = f+half
        if reach >= next_start:
            break
    return dict(radius_mm=radius, original_full_gap_mm=blind_width(radius),
                required_flat_each_mm=blind_width(radius)/2, flat_sequence_each_mm=used,
                remaining_full_gap_mm=max(0.,2*(next_start-reach)), scope="width_only_continuous_arm")


def axes(bridge):
    for n1 in AXES[0]:
        delta = fixed_delta(n1, 5, bridge)
        gauge = n1*1050+2*delta
        if bridge["rail_mode"] == "fixed":
            if abs(bridge["rail_gauge_mm"]-gauge) > APDL["nominal_tolerance_mm"]:
                continue
        elif gauge > bridge["bottom_width_mm"]-2*SEARCH["rail_margin_mm"]+1.e-7:
            continue
        yield n1,delta


@lru_cache(maxsize=24)
def base_rows(n1, delta):
    rows = []
    for n2,s,arm in product(AXES[1],range(len(SECTIONS)),range(-TIERS[-1],TIERS[-1]+1,STEP)):
        c = dict(n1=n1,n2=n2,spec=SECTIONS[s],arm_mm=arm,inner_delta_mm=delta)
        car = car_for(c)
        wall = car["inner_steel_polyline"]
        deck = car["standing_segments"]
        segments = [v for pair in (*deck,(wall[2],wall[3])) for p in pair for v in p]
        rows.append([n1,delta,n2,s,arm,wall[-1][0],wall[-2][1],wall[-1][1],*segments])
    return np.asarray(rows,dtype=float)


def _distance(x,y,segment):
    a,b,c,d = segment.T
    u,v = c-a,d-b
    t = np.clip(((x-a)*u+(y-b)*v)/(u*u+v*v),0.,1.)
    return (x-a-t*u)**2+(y-b-t*v)**2


def screen(grid, geometry, flats):
    """Eliminate impossible tower positions. Keep every boundary candidate."""
    side = geometry["sides"]["left"]
    edge = side["end"]
    flat = np.asarray(flats,dtype=float)
    offset = grid[:,5,None] + flat - edge
    ix,jx = np.nonzero((offset >= -1.e-7) & (offset <= DEFAULT_TOWER_EDGE_MAX_GAP_MM+1.e-7))
    rows = grid[ix].copy()
    f = flat[jx]
    # Translate only outboard x coordinates. The midpoint of the floor stays at x=0.
    rows[:,5] += f
    rows[:,10::2] += f[:,None]
    return rows,f


def eligible(rows, f, req, geometry):
    """Endpoint tests can exclude, never accept. Distances used are lower bounds."""
    side = geometry["sides"]["left"]
    b = req["bridge"]
    mask = (rows[:,6]-500 <= side["deck"]+1.e-7) & (rows[:,7] >= side["deck"]-1.e-7)
    i = np.flatnonzero(mask)
    if not len(i):
        return i
    # A point of the bridge closer than the minimum to P5 is already a violation.
    for x,y in side["poly"][1:-1]:
        i = i[_distance(x,y,rows[i,24:28]) >= (b["min_clearance_mm"]-1.e-5)**2]
    # Strict, well-separated opposite signs on both lines prove a crossing.
    # Leave nearly collinear cases to the exact polygon routine.
    if b["min_clearance_mm"] > 1.e-5:
        for (x,y),(u,v) in zip(side["poly"],side["poly"][1:]):
            a,c,d,e = rows[i,24:28].T
            l = (d-a)*(y-c)-(e-c)*(x-a)
            r = (d-a)*(v-c)-(e-c)*(u-a)
            m = (u-x)*(c-y)-(v-y)*(a-x)
            n = (u-x)*(e-y)-(v-y)*(d-x)
            crossing = (l*r < 0) & (m*n < 0) & (np.minimum.reduce([abs(l),abs(r),abs(m),abs(n)]) > .001)
            i = i[~crossing]
    # The corner must be reachable from some standing segment. Also check the
    # midpoints for early rejection, before the exact continuous calculation.
    corners = {tuple(p) for segment in side["targets"].values() for p in segment}
    probes = sorted(corners,reverse=True) + [tuple((x+y)/2 for x,y in zip(*s)) for s in side["targets"].values()]
    for x,y in probes:
        if not len(i):
            return i
        if y <= b["max_reach_mm"] and x <= min(rows[i,10]):
            continue
        best = np.minimum.reduce([_distance(x,y,rows[i,j:j+4]) for j in (8,12,16,20)])
        i = i[best <= (b["max_reach_mm"]+1.e-5)**2]
    if not len(i):
        return i
    r = rows[i]
    outside = np.hypot(r[:,5]-side["end"]+HINGE_DS_MM,r[:,17]-side["deck"]+HINGE_DY_MM) > RADIUS_UPPER_MM
    untested = ((r[:,0]<APDL["n1"][0])|(r[:,0]>APDL["n1"][1])|
                (r[:,2]<APDL["n2"][0])|(r[:,2]>APDL["n2"][1])|
                (r[:,4]<APDL["arm_range_mm"][0])|(r[:,4]>APDL["arm_range_mm"][1])|
                (f[i]<APDL["outer_flat_concept_mm"][0])|
                ((f[i]>0)&(f[i]<APDL["outer_flat_min_extension_mm"])))
    return i[np.lexsort((r[:,4],r[:,3],r[:,0],r[:,2],abs(r[:,4]),abs(f[i]),untested,outside))]


def find(req,grid,flats,heights,limit, *, minimum=0, require_mapped=False):
    """First exact hit per stage. A miss exhausts its declared discrete domain."""
    from wave2_geometry import proposal
    grid = grid[(abs(grid[:,4])<=limit) & (abs(grid[:,4])>=minimum)]
    base = req["bridge"]
    rows, f = screen(grid,section_geometry(base),flats)
    stats = dict(per_height=len(grid)*len(flats), tower_survivors=len(f),
                 exact_checks=0, heights_tested=0, radius_mm=limit, min_abs_arm_mm=minimum)
    for height in heights:
        work = dict(req, bridge=dict(base,walkway_to_soffit_mm=height))
        geom = section_geometry(work["bridge"])
        stats["heights_tested"] += 1
        indices = eligible(rows,f,work,geom)
        if work["options"]["require_corner"]:
            side = geom["sides"]["left"]
            signed = rows[indices,5]-side["end"]+HINGE_DS_MM
            rise = rows[indices,17]-side["deck"]+HINGE_DY_MM
            indices = indices[(signed>=-1.e-7) & (np.hypot(signed,rise)<=RADIUS_UPPER_MM+1.e-7)]
        for i in indices:
            a,delta,n,s,arm = rows[i,:5]
            c = dict(n1=int(a),n2=int(n),spec=SECTIONS[int(s)],arm_mm=float(arm),
                     inner_delta_mm=float(delta),custom_outer_flat_mm=float(f[i]),installation_mm=height,
                     installation_shift_mm=height-base["walkway_to_soffit_mm"])
            car = car_for(c)
            stats["exact_checks"] += 1
            score = score_geometry(work,geom,car)
            if score["errors"] or (require_mapped and score["radial_margin_mm"]<0):
                continue
            c.update(rail_mm=car["rail_gauge_mm"],**score)
            d = design_for(work,c)
            mapping = mapping_review(d)
            if require_mapped and not (mapping["apdl_concept_passed"] or mapping["apdl_geometry_passed"]):
                continue
            stream = proposal(d) if mapping["apdl_concept_passed"] or mapping["apdl_geometry_passed"] else None
            return dict(hit=True, stats=stats, candidate=witness(c), walkway_mm=height,
                        walkway_change_mm=c["installation_shift_mm"], design_sha256=design_hash(d),
                        macro=stream, boarding_path_verified=False, radius_screen=score["radial_margin_mm"]>=0,
                        radial_margin_mm=score["radial_margin_mm"], tower_s_mm=score["tower_s_mm"],
                        platform_y_mm=score["platform_y_mm"], mapping=mapping,
                        layer=("APDL_CONCEPT" if mapping["apdl_concept_passed"] else
                               "APDL" if mapping["apdl_geometry_passed"] else "SEARCH"),
                        cad_tested_in_replay=False, whole_vehicle_verified=False)
    return dict(hit=False,stats=stats,exhausted_grid=True,physical_infeasibility_proved=False)


def _domain(request):
    req = norm_request(request)
    b = req["bridge"]
    if req.get("outline") or request.get("options") or not 1800 <= b["walkway_to_soffit_mm"] <= 2200 or b["rated_load_kn"] < 15:
        raise ValueError("Use the original symmetric 212 inputs without overridden conditions")
    arrays = [base_rows(*pair) for pair in axes(b)]
    grid = np.vstack(arrays) if arrays else np.empty((0,28))
    start = b["walkway_to_soffit_mm"]
    lo,hi = SEARCH["walkway_range_mm"]
    heights = sorted((h for h in range(lo,hi+1,10) if h!=start),key=lambda h:(abs(h-start),h))
    return req,grid,start,heights


def with_corner_and_mapping(request):
    """Extra comparison only. Preserve first-hit counts and never infer access.

    Try a standard outer bay before introducing bespoke parts. Both sign
    and distance to the reference landing must pass. Reject unrenderable hits.
    """
    from design_space_contract import apdl_flat
    req,grid,start,heights = _domain(request)
    req = dict(req,options=dict(req["options"],require_corner=True))
    grid = grid[(grid[:,0]>=APDL["n1"][0]) & (grid[:,0]<=APDL["n1"][1]) &
                (grid[:,2]>=APDL["n2"][0]) & (grid[:,2]<=APDL["n2"][1]) &
                (grid[:,4]>=APDL["arm_range_mm"][0]) & (grid[:,4]<=APDL["arm_range_mm"][1])]
    flats = list(filter(apdl_flat,FLATS))
    checks = {}
    for label, offsets, levels in (("arm",[0.],[start]), ("walkway",[0.],heights),
                                    ("flat",flats,[start]), ("both",flats,heights)):
        result = find(req,grid,offsets,levels,TIERS[-1],require_mapped=True)
        checks[label] = result["stats"]
        if result["hit"]:
            return dict(name=req["bridge"]["name"],first=label,checks=checks,selected=result)
    return dict(name=req["bridge"]["name"],first=None,checks=checks,selected=None)


STAGES = ("arm_150", "arm_200", "arm_300", "flat", "flat_extended_arm",
          "walkway", "walkway_extended_arm", "flat_walkway")


def reconcile_hits(rows):
    """Partition first hits and compare with the union of the three independent trials."""
    from collections import Counter
    first = Counter()
    joint = []
    independent = set()
    hits = set()
    for row in rows:
        stage, name = row["first"], row["name"]
        if stage and stage not in STAGES:
            raise ValueError("Unknown first-hit stage")
        if row["flat_only"]["hit"] or row["walkway_only"]["hit"] or (stage or "").startswith("arm_"):
            independent.add(name)
        if not stage:
            first["unresolved"] += 1
            continue
        trial = row["attempts"][stage]
        c = trial["candidate"]
        if not trial["hit"] or name in hits:
            raise ValueError("Invalid first hit")
        hits.add(name)
        if stage in ("flat", "flat_extended_arm"):
            if not c["custom_outer_flat_mm"] or trial["walkway_change_mm"]:
                raise ValueError("Not a fixed-walkway flat trial")
            extended = abs(c["arm_delta_mm"]) > TIERS[0]
            if extended == row["flat_only"]["hit"]:
                raise ValueError("Flat-only and extended-arm evidence disagree")
            if extended:
                stage = "flat_extended_arm"
                joint.append(name)
        first[stage] += 1
    if not independent <= hits or len({r["name"] for r in rows}) != len(rows):
        raise ValueError("Missing or duplicated bridge in first-hit reconciliation")
    return dict(first_hits={k: first[k] for k in (*STAGES, "unresolved")},
                reconciliation=dict(first_hit_total=len(hits), independent_union=len(independent),
                                    additional_joint_cases=sorted(hits-independent),
                                    flat_extended_arm_cases=sorted(joint),
                                    flat_at_100_first=first["flat"], flat_walkway_first=first["flat_walkway"]))


def closure(request):
    req,grid,start,heights = _domain(request)
    b = req["bridge"]
    attempts = {}
    winner = None
    for prev,limit in zip(TIERS,TIERS[1:]):
        key = f"arm_{limit}"
        attempts[key] = find(req,grid,[0.],[start],limit,minimum=prev+STEP)
        if attempts[key]["hit"]:
            winner = key
            break
    flat_only = find(req,grid,FLATS,[start],TIERS[0])
    walk_only = find(req,grid,[0.],heights,TIERS[0])
    if winner is None:
        key = "flat" if flat_only["hit"] else "flat_extended_arm"
        attempts[key] = flat_only if flat_only["hit"] else find(req,grid,FLATS,[start],TIERS[-1],minimum=TIERS[0]+STEP)
        if attempts[key]["hit"]:
            winner = key
    if winner is None:
        key = "walkway" if walk_only["hit"] else "walkway_extended_arm"
        attempts[key] = walk_only if walk_only["hit"] else find(req,grid,[0.],heights,TIERS[-1],minimum=TIERS[0]+STEP)
        if attempts[key]["hit"]:
            winner = key
        else:
            attempts["flat_walkway"] = find(req,grid,FLATS,heights,TIERS[-1])
            if attempts["flat_walkway"]["hit"]:
                winner = "flat_walkway"
    return dict(name=b["name"],first=winner,attempts=attempts,flat_only=flat_only,walkway_only=walk_only,
                original_walkway_mm=start, rail_mode=b["rail_mode"])
