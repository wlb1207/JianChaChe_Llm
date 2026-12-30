"""Stage 0 geometry limits, in mm. Catalogue values are screening rules only.

GB 4053.1 is a catalogue-level source. Do not invent a paragraph number
for a public engineering limit that has no paragraph in the frozen catalogue.
"""
from __future__ import annotations

from itertools import combinations
import math

HEADROOM = "JT/T 1430—2022 4.3 表2"
GUARD = "JT/T 1430—2022 6.2.2"
LADDER = "GB 4053.1—2009"
FLANGE = "GB 50017—2017 第11章"
CLAUSES = {
    "headroom": HEADROOM, "guard_height": GUARD, "kickplate": GUARD,
    "midrail_spacing": GUARD, "ladder_width": LADDER, "rung_pitch": LADDER,
    "cage_required": LADDER, "cage_start": LADDER, "cage_diameter": LADDER,
    "hole_diameter": FLANGE, "end_distance": FLANGE,
    "edge_distance": FLANGE, "hole_pitch": FLANGE,
}
HOLE_D0 = 22.
DRAWING_PLATES = {
    "bolted splice flange": ("splice_flange",4),
    "matched flange": ("splice_flange",4),
    "truck node gusset": ("node_gusset",2),
    "anti_derail_hook": ("anti_derail_hook",2),
    "wind_lock_clamp": ("wind_lock_clamp",2),
    "drive_motor_mount": ("drive_motor_mount",4),
    "rail_end_buffer_bracket": ("rail_end_buffer_bracket",4),
}


def _mm(value):
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("non-finite or boolean dimension")
    return float(value)


def _check(key, ok, actual):
    if not ok:
        raise ValueError(f"{CLAUSES[key]} {key} out of bounds ({actual})")


def _limit(contract, key, baseline, direction):
    if contract is None:
        return baseline
    packs = contract.get("standard_packs",())
    if (contract.get("schema") != "V4-NORM-CONTRACT-1"
            or contract.get("engineering_release") is not False
            or contract.get("conflicts")
            or contract.get("status")!=("WAIVER_REQUIRED" if contract.get("waivers") else "PASS")
            or not isinstance(contract.get("governing_limits"),dict)
            or not isinstance(packs,(tuple,list)) or len(packs)!=18
            or not all(isinstance(p,dict) and p.get("pack_id") for p in packs)
            or len({p["pack_id"] for p in packs})!=18
            or any(sum(p.get("layer")==layer for p in packs)!=9 for layer in
                   ("baseline_v1_readonly","v4_incremental"))):
        raise ValueError("invalid or blocked V4-NORM-CONTRACT-1")
    row = contract["governing_limits"].get(key)
    if row is None:
        return baseline
    value = _mm(row["governing_value"])
    if row.get("key",key)!=key or row.get("direction", direction) != direction or row.get("unit", "mm") != "mm":
        raise ValueError(f"invalid limit for {key}")
    if (value < baseline if direction == "min" else value > baseline):
        raise ValueError(f"illegal relaxation of {key}")
    return value


def headroom_gate(headroom_mm, contract=None):
    h = _mm(headroom_mm)
    low = _limit(contract, "headroom_min_mm", 1800., "min")
    high = _limit(contract, "headroom_max_mm", 2200., "max")
    _check("headroom", low <= h and low <= high, h)
    waivers = [dict(w, requires_human_signoff=True) for w in (contract or {}).get("waivers", ())]
    if h > high:
        waivers.append(dict(clause=HEADROOM, rule_id="JT1430-01", parameter="headroom_mm",
                            actual_mm=h, limit_mm=high, requires_human_signoff=True))
    return dict(floor_mm=-h, walkway_to_soffit_mm=h, normative_waivers=waivers,
                normative_status="WAIVER_REQUIRED" if waivers else "PASS",
                engineering_release=False)


def guardrail_gate(guard_height_mm, kickplate_mm, midrail_gaps_mm, *, entrance=False, contract=None):
    height, toe = _mm(guard_height_mm), _mm(kickplate_mm)
    gaps = tuple(map(_mm, midrail_gaps_mm))
    _check("guard_height", height >= _limit(contract, "guard_height_mm", 1200., "min"), height)
    toe_limit = (_limit(contract, "entrance_kickplate_height_mm", 100., "min") if entrance
                 else _limit(contract, "kickplate_height_mm", 150., "min"))
    _check("kickplate", toe >= toe_limit, toe)
    limit = _limit(contract, "midrail_spacing_max_mm", 550., "max")
    _check("midrail_spacing", len(gaps) >= 2 and 0 < min(gaps) and max(gaps) < limit, gaps)
    return dict(clause=GUARD, guard_height_mm=height, kickplate_mm=toe, entrance=entrance,
                max_midrail_gap_mm=max(gaps), passed=True, engineering_release=False)


def ladder_gate(width_mm, rung_pitch_mm, climb_mm, *, cage_start_mm=None,
                cage_diameter_mm=None, contract=None):
    width, pitch, climb = map(_mm, (width_mm, rung_pitch_mm, climb_mm))
    def between(key, parameter, value, low, high):
        _check(key, _limit(contract, parameter+"_min_mm", low, "min") <= value <=
               _limit(contract, parameter+"_max_mm", high, "max"), value)
    between("ladder_width", "ladder_width", width, 400., 600.)
    between("rung_pitch", "ladder_rung_pitch", pitch, 225., 300.)
    cage = cage_start_mm is not None and cage_diameter_mm is not None
    threshold = _limit(contract, "cage_required_height_mm", 3000., "max")
    _check("cage_required", climb > 0 and (climb <= threshold or cage)
           and (cage_start_mm is None) == (cage_diameter_mm is None), climb)
    if cage:
        start = _mm(cage_start_mm)
        between("cage_start", "cage_start_height", start, 2100., 3000.)
        _check("cage_start", start < climb, start)
        between("cage_diameter", "cage_diameter", _mm(cage_diameter_mm), 650., 800.)
    return dict(clause=LADDER, provenance_tier="VERIFIED_PUBLIC_CATALOG",
                width_mm=width, rung_pitch_mm=pitch, climb_mm=climb, cage_required=climb>threshold,
                cage_start_mm=cage_start_mm, cage_diameter_mm=cage_diameter_mm,
                passed=True, engineering_release=False)


def bolt_spacing_gate(end_mm, edge_mm, pitch_mm, d0_mm=HOLE_D0, *, contract=None):
    end, edge, pitch, d0 = map(_mm, (end_mm, edge_mm, pitch_mm, d0_mm))
    _check("hole_diameter", d0 == HOLE_D0, d0)
    for key, parameter, value, ratio in (
            ("end_distance", "bolt_end_distance_min_mm", end, 2.),
            ("edge_distance", "bolt_edge_distance_min_mm", edge, 1.5),
            ("hole_pitch", "bolt_pitch_min_mm", pitch, 3.)):
        _check(key, value >= _limit(contract, parameter, ratio*d0, "min"), value)
    return dict(clause=FLANGE, d0_mm=d0, end_mm=end, edge_mm=edge, pitch_mm=pitch,
                passed=True, engineering_release=False)


def flange_gate(row, *, contract=None):
    """Y is the longitudinal load axis on the plate, Z the side edge."""
    kind, (x, y, z), (t, h, w) = row["shape"]
    holes = row.get("bores", ())
    _check("hole_diameter", kind == "block" and len(holes) == 4 and all(
        _mm(r)*2 == HOLE_D0 and _mm(u) <= x and u+_mm(depth) >= x+t
        for u, _, _, depth, r in holes), row.get("id"))
    pts = [(_mm(v)-y, _mm(s)-z) for _, v, s, _, _ in holes]
    return bolt_spacing_gate(min(min(a, h-a) for a,b in pts), min(min(b, w-b) for a,b in pts),
                             min(math.dist(a,b) for a,b in combinations(pts,2)), contract=contract)


def drilled_plate_gate(kind, loop, holes, thickness, end_axis, *, contract=None):
    """Check through holes against the true (possibly concave) orthogonal cut.

    Coordinates are in the plane of the drawing. Measure to the first cut in
    each direction. Distances from the rectangular blank alone miss notches.
    """
    _,n = DRAWING_PLATES[kind]
    _check("hole_diameter", len(holes)==n and all(_mm(d)==HOLE_D0 and
           abs(_mm(h)-_mm(thickness))<1.e-6 for x,y,d,h in holes),kind)
    points = [tuple(map(_mm,h[:2])) for h in holes]
    edges = [(loop[j-1],pt) for j,pt in enumerate(loop)]
    if any((a[0]==b[0])==(a[1]==b[1]) for a,b in edges):
        raise ValueError("invalid orthogonal plate outline")
    def distance(pt,axis):
        k = 1-axis
        values = [a[axis]-pt[axis] for a,b in edges if
                  min(a[k],b[k])<=pt[k]<max(a[k],b[k])]
        _check("edge_distance",sum(v>0 for v in values)%2 and sum(v<0 for v in values)%2,pt)
        return min(map(abs,values))
    end,side = (min(distance(p,k) for p in points) for k in (end_axis,1-end_axis))
    pitch = min(math.dist(a,b) for a,b in combinations(points,2))
    return bolt_spacing_gate(round(end,7),round(side,7),round(pitch,7),contract=contract)


def audit_geometry(layout, parts):
    """Read the finished deck, rung axes and holes back from the shop rows."""
    from collections import defaultdict
    from .walkability_gate import bounds
    from .auto_envelope import FLOOR
    contract = layout.get("norm_contract")
    datum = layout.get("floor_mm",FLOOR)
    audit = headroom_gate(-datum,contract)
    if audit["normative_waivers"] != layout.get("normative_waivers",[]):
        raise ValueError("missing or inconsistent headroom waiver")
    by_kind = defaultdict(list)
    for part in parts:
        by_kind[part["kind"]].append(part)
    floor = [bounds(p)[1][1] for k in ("checker","aluminum checker","grating edge") for p in by_kind[k]
             if bounds(p)[0][0]<=0<=bounds(p)[1][0]]
    _check("headroom", floor and all(abs(v-datum)<1.e-6 for v in floor), floor)
    flanges = [flange_gate(p,contract=contract) for k in ("matched flange","bolted splice flange")
               for p in by_kind[k]]
    for k in DRAWING_PLATES:
        if k.endswith("flange"):
            continue
        for p in by_kind[k]:
            lo,hi = bounds(p)
            axis = 1 if k=="drive_motor_mount" else 2
            a,b = (0,2) if axis==1 else (0,1)
            loop = ([(lo[a],lo[b]),(hi[a],lo[b]),(hi[a],hi[b]),(lo[a],hi[b])]
                    if p["shape"][0]=="block" else [(v[a],v[b]) for v in p["shape"][1]])
            holes = p.get("vertical_bores" if axis==1 else "longitudinal_bores",())
            _check("hole_diameter",all(q[axis]<=lo[axis] and q[axis]+q[3]>=hi[axis] for q in holes),k)
            t = hi[axis]-lo[axis]
            drilled_plate_gate(k,loop,[(q[a],q[b],2*q[4],t) for q in holes],t,
                               0 if axis==1 else 1,contract=contract)
    if len(layout["cuts"])>2 and not flanges:
        raise ValueError(FLANGE+" missing flange stock")
    guards, ladders = [], []
    def guard(height, toe, levels, entrance=False):
        points = [toe,*sorted(levels),height]
        gaps = [b-a for a,b in zip(points,points[1:])]
        guards.append(guardrail_gate(round(height,6),round(toe,6),gaps,
                                     entrance=entrance,contract=contract))
    for side in layout["sides"].values():
        def stock(k):
            return [p for p in by_kind[k] if bounds(p)[0][0]*side["sign"]>0]
        base,h = side["base_y"],side["height"]
        rungs = stock("ladder rung")
        levels = sorted([0.,h]+[p["shape"][1][1]-base for p in rungs])
        widths = {float(p["shape"][2][2]) for p in rungs}
        _check("ladder_width",len(widths)==1,widths)
        hoops = stock("cage hoop")
        start = diameter = None
        if hoops:
            start = min(bounds(p)[0][1] for p in hoops)-base
            diameters = []
            for hoop in hoops:
                loop = hoop["shape"][1]
                inner = loop[len(loop)//2:]
                _check("cage_diameter",len(inner)>=3 and len(loop)==len(inner)*2,hoop["id"])
                diameters.append(abs(inner[-1][2]-inner[0][2]))
            _check("cage_diameter",max(diameters)-min(diameters)<1.e-6,diameters)
            diameter = diameters[0]
            _check("cage_required",len(hoops)>=2 and len(stock("cage strap"))==5,h)
        for a,b in zip(levels,levels[1:]):
            check = ladder_gate(next(iter(widths)), round(b-a,6),h, cage_start_mm=start,
                                cage_diameter_mm=diameter,contract=contract)
        ladders.append(check)
        platform = side["platform"]
        for family,y in (("landing",base),("P16",platform),("hatch",platform)):
            toes = stock(family+" toe")
            _check("kickplate", len(toes)>=2, family)
            toe = min(bounds(p)[1][1]-max(bounds(p)[0][1],y) for p in toes)
            for suffix in ((" rail",) if family=="hatch" else (" rail"," return")):
                spans = defaultdict(list)
                for p in stock(family+suffix):
                    lo,hi = bounds(p)
                    if hi[1] <= y:
                        continue  # subfloor rail
                    axis = 2 if suffix==" rail" else 0
                    key = (1 if lo[2]>0 else -1) if axis==2 else round((lo[0]+hi[0])/2,5)
                    spans[key].append((float((lo[1]+hi[1])/2-y),float(hi[1]-y)))
                _check("midrail_spacing",len(spans)>=(2 if suffix==" rail" else 1),family+suffix)
                for values in spans.values():
                    values.sort()
                    guard(values[-1][1],toe,[a for a,b in values[:-1]])
        gates = stock("gate toe")
        bars = sorted((bounds(p)[0][1]-platform,bounds(p)[1][1]-platform)
                      for p in stock("hatch safety bar"))
        _check("kickplate",len(gates)==1,"gate toe")
        _check("midrail_spacing",len(bars)>=3,"hatch gate")
        lo,hi = bounds(gates[0])
        guard(bars[-1][1],hi[1]-max(lo[1],platform),[(a+b)/2 for a,b in bars[:-1]],True)
    # On the horizontal deck the upper chord is the top rail. On a flight
    # the finished tread is higher than the pitch line at the forward edge.
    skirts = by_kind["toe board"]
    _check("kickplate", bool(skirts), "toe board")
    toe = min(max(v[1] for v in p["shape"][1])-max(v[1] for v in p["shape"][1][:2])-40.
              for p in skirts)
    spans = defaultdict(list)
    for p in by_kind["waist rail"]:
        _,loop,d,_ = p["shape"]
        x,y,z = (sum(v[k] for v in loop)/len(loop)+d[k]/2 for k in range(3))
        u,v,w,t,_ = next(row for row in layout["paths"] if min(row[0],row[2])<=x<=max(row[0],row[2]))
        level = y-(v+(x-u)*(t-v)/(w-u))
        spans[round(x,4),round(z,4)].append(float(level))
    _check("midrail_spacing",len(spans)>=2*len(layout["paths"]),len(spans))
    def line_levels(p,x,datum):
        shape,start,travel,*extra = p["shape"]
        slope = travel[1]/travel[0]
        if shape=="pipe":
            h = start[1]+(x-start[0])*slope-datum
            return h,h+extra[0]*math.hypot(1,slope)
        heights = [v+(x-u)*slope-datum for u,v,w in start]
        return (min(heights)+max(heights))/2,max(heights)
    chords = [p for p in parts if p["kind"].endswith(" chord")]
    def crossing(p,x,z):
        lo,hi = bounds(p)
        return lo[0]<=x<=hi[0] and z*lo[2]>0
    nose_heights = []
    for (x,z),levels in spans.items():
        u,v,w,t,steps = next(row for row in layout["paths"] if min(row[0],row[2])<=x<=max(row[0],row[2]))
        def pitch_line(xx):
            return v+(xx-u)*(t-v)/(w-u)
        chord = [line_levels(p,x,pitch_line(x)) for p in chords if crossing(p,x,z)]
        _check("guard_height",len(chord)>=2,x)
        center,top = max(chord)
        if not steps:
            guard(top,toe,levels)
            continue
        rails = [p for p in by_kind["ramp handrail"] if crossing(p,x,z)]
        _check("guard_height",len(rails)==1,x)
        for a,b,h in steps:
            for xx in (a,b):
                rise = h-pitch_line(xx)
                _,height = line_levels(rails[0],xx,h)
                guard(height,toe,[k-rise for k in (*levels,center)])
                nose_heights.append(height)
    audit["minimum_stair_guard_mm"] = min(nose_heights) if nose_heights else None
    audit.update(ladders=ladders, guards_checked=len(guards), guard_clause=GUARD,
                 min_guard_height_mm=min(g["guard_height_mm"] for g in guards),
                 min_kickplate_mm=min(g["kickplate_mm"] for g in guards if not g["entrance"]),
                 min_entrance_kickplate_mm=min(g["kickplate_mm"] for g in guards if g["entrance"]),
                 max_midrail_gap_mm=max(g["max_midrail_gap_mm"] for g in guards),
                 flange_count=len(flanges), flange_clause=FLANGE,
                 minimum_bolt_spacing_mm={k:min(f[k] for f in flanges) for k in
                                          ("end_mm","edge_mm","pitch_mm")} if flanges else {})
    return audit
