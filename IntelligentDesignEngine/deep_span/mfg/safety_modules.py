"""Open-truck accessories and rail stops. World X across, Y up, Z travel.

All dimensions are in mm. A welded seat is an intentional face contact. The
moving hook, shoe and motor base clear existing stock by positive distances.
Rail stops are stationary equipment carried on the rail datum in the study.
"""
from __future__ import annotations

import math

from ..ansys_compiler import require

from .catalogue import BY_KIND, MODULES, RUBBER_DENSITY_KG_M3, SAFETY_PARENT, STEEL_DENSITY_KG_M3


def hn200(shop, x):
    """Nominal HN200x100x5.5x8, sharp-corner section for the clearance model."""
    rail = shop.sweep(10, "HN200 rail", (x,-126,-1820), (0,0,3640),
                      (100,0,0), (0,200,0), "I", 8, joint="track", web_t=5.5)
    return rail


def add_track(shop,x):
    """Shared reference geometry. The 26 mm sole seats against the soffit."""
    rail=hn200(shop,x)
    for z in (-1510,0,1510):
        shop.plate(10,"hanger sole",x-125,-26,z-105,250,26,210,joint="anchor")
    for sign in (-1,1):
        shop.plate(10,"running strip",x+sign*27-13,-218,-1820,26,12,3640,joint="track")
    return rail


def add_safety_modules(shop, x):
    """Build one kit on each truck, after both cheeks have been cut."""
    from .walkability_gate import bounds
    cheeks = [p for p in shop.parts if p["kind"]=="truck cheek"
              and abs(sum(b[0] for b in bounds(p))/2-x)<150]
    headers = [p for p in shop.parts if p["kind"] in ("compact header","H160 header","H200 header")
               and abs(sum(b[0] for b in bounds(p))/2-x)<80]
    rail, = [p for p in shop.parts if p["kind"]=="HN200 rail" and abs(p["shape"][1][0][0]-x)<60]
    require(len(cheeks)==4 and len(headers)==1, "missing truck cheeks or header")

    def attach(row, parent, *, fixed=False):
        key = BY_KIND[row["kind"]]
        rho = RUBBER_DENSITY_KG_M3 if row["material"]=="EPDM" else STEEL_DENSITY_KG_M3
        row.update(safety_module=key, norm_clause=MODULES[key][0], rail_x_mm=float(x),
                   mate_parent_id=parent["id"], rail_fixed=fixed, rho_t_mm3=rho*1.e-12,
                   zone="portal", engineering_release=False)
        if parent is rail:
            # The rail is an excluded reference. In the vehicle-only assembly
            # use its registered header frame for the fixed end-station datum.
            row["vehicle_datum_id"] = headers[0]["id"]
        return row

    for cheek in cheeks:
        lo,hi = bounds(cheek)
        sign = 1 if lo[0]>x else -1
        edge = max(abs(hi[0]-x),abs(lo[0]-x))
        direction = 1 if lo[2]>0 else -1
        station = abs((hi[2]+lo[2])/2)
        face = max(abs(lo[2]),abs(hi[2]))
        def X(u):
            return x+sign*u
        def Z(start, width):
            return min(direction*start, direction*(start+width))
        def plate(kind, u, y, start, width, height, depth, **kw):
            return shop.plate(3,kind,min(X(u),X(u+width)),y,Z(start,depth),
                              width,height,depth,**kw)

        # PL10 stand-off welded to the vertical heel at the outboard end of
        # the cheek. A PL16 J profile wraps under the 100 mm lower flange.
        seat = attach(plate("truck node gusset",60,-230,face,164,158,10),cheek)
        profile = [(22,-250),(224,-250),(224,-72),(60,-72),(60,-236),(22,-236)]
        hook = attach(shop.sheet(3,"anti_derail_hook",[(X(u),v) for u,v in profile],
                                 Z(face+10,16),16,joint="M20"), seat)
        hook["section"] = "PL 202x178x16 J contour"
        # The lock is shown released. A forked receiver, not a friction
        # coefficient or a capacity claim. Its two ears straddle the flange.
        jaw = [(34,-240),(224,-240),(224,-72),(60,-72),(60,-204),
               (44,-204),(44,-208),(60,-208),(60,-236),(34,-236)]
        clamp = attach(shop.sheet(3,"wind_lock_clamp",[(X(u),v) for u,v in jaw],
                                  Z(face+26,16),16,joint="M20"),hook)
        clamp["section"] = "PL 190x168x16 fork contour"
        for part in (seat,hook,clamp):
            part["longitudinal_bores"] = [(X(180),y,Z(face-1,44),44,11) for y in (-186,-116)]
        for y in (-186,-116):
            def pin(kind, start, length, radius, inner=0):
                return shop.rod(3,kind,(X(180),y,Z(face+start,length)),(0,0,length),
                                radius,inner,joint="M20")
            shank = attach(pin("lock bolt shank",-13,76,10),clamp)
            attach(pin("lock bolt head",-13,13,17,10),shank)
            attach(pin("lock nut",42,18,17,10),shank)

        # One powered side per truck. Opposite diagonals balance the pair.
        if sign == direction:
            saddle = attach(plate("drive_motor_seat",edge,-224,station-118,10,16,236),cheek)
            mount = attach(plate("drive_motor_mount",edge+10,-224,station-143,160,16,286),saddle)
            mount["vertical_bores"] = [(X(edge+dx),-225,direction*(station+dz),18,11)
                                       for dx in (54,126) for dz in (-110,110)]
            # Closed hexagonal purchased envelope. Its steel-equivalent mass
            # is the net model mass until supplier mass and CG are confirmed.
            profile = [(-90,0),(90,0),(90,100),(52,138),(-52,138),(-90,100)]
            pts = [(X(edge+20),-208+dy,direction*(station+dz)) for dz,dy in profile]
            motor = attach(shop.part(3,"drive_motor_envelope",["prism",pts,(sign*140,0,0),[]],
                                180,"IP65 geared motor 140x138x180",joint="purchased"),mount)
            motor["mass_basis"] = "steel equivalent envelope, confirm supplier mass and CG"

    for direction in (-1,1):
        def start(z, length):
            return min(z*direction,(z+length)*direction)
        # The seat bears on the END of the rail, not on the travelling bogie.
        seat = attach(shop.plate(3,"rail_end_seat",x-47,-226,start(1820,10),
                                 94,176,10,joint="track"),rail,fixed=True)
        bracket = attach(shop.plate(3,"rail_end_buffer_bracket",x-120,-340,start(1830,16),
                                    240,246,16,joint="track"),seat,fixed=True)
        bracket["longitudinal_bores"] = [(x+u,y,start(1829,18),18,11)
                                         for u in (-76,76) for y in (-286,-148)]
        attach(shop.rod(3,"rail_end_rubber_buffer",(x,-286,start(1710,120)),(0,0,120),
                        44,mat="EPDM",joint="purchased"),bracket,fixed=True)


def summary(items):
    """Count complete units by the primary part, including hardware once."""
    out = {}
    for key,(clause,kinds) in MODULES.items():
        rows = [r for r in items if r["kind"] in kinds]
        count = sum(p["kind"]==kinds[0] for p in rows)
        out[key] = dict(count=count, mass_kg=math.fsum(p["total_mass_kg"] for p in rows),
                        clause=clause)
    return out


def _boxes(p, box):
    """Disjoint rectangles for orthogonal XY profiles, including the I void."""
    if p["kind"] not in ("HN200 rail","anti_derail_hook","wind_lock_clamp"):
        return [box]
    _,vertices,delta,_ = p["shape"]
    require(delta[0]==delta[1]==0 and delta[2]>0, "invalid XY plate orientation")
    loop = [(float(x),float(y)) for x,y,z in vertices]
    edges = list(zip(loop,loop[1:]+loop[:1]))
    require(all(a==u or b==v for (a,b),(u,v) in edges),"non-orthogonal safety outline")
    levels = sorted({y for _,y in loop})
    boxes = []
    for lo,hi in zip(levels,levels[1:]):
        xs = sorted(a for (a,b),(u,v) in edges if min(b,v)<(lo+hi)/2<max(b,v))
        require(len(xs)%2==0, "open safety outline")
        for a,b in zip(xs[::2],xs[1::2]):
            boxes.append(((a,lo,box[0][2]),(b,hi,box[1][2])))
    return boxes


def _box_gap(a,b):
    return math.sqrt(sum(max(0.,a[0][k]-b[1][k],b[0][k]-a[1][k])**2 for k in range(3)))


def _check_drill_stack(rows):
    """Only a coaxial shaft fits both through drills. No collision whitelist."""
    by_id = {p["id"]:p for p in rows}
    for p in rows:
        if p["kind"] != "lock bolt shank":
            continue
        clamp = by_id[p["mate_parent_id"]]
        hook = by_id[clamp["mate_parent_id"]]
        _,(x,y,z),d,r,_ = p["shape"]
        require(r==10 and d[0]==d[1]==0, "invalid lock pin")
        for plate in (by_id[hook["mate_parent_id"]],hook,clamp):
            _,loop,delta,*_ = plate["shape"]
            start = loop[2] if plate["shape"][0]=="block" else loop[0][2]
            require(len(plate.get("longitudinal_bores",()))==2 and any(
                math.hypot(x-u,y-v)<1.e-6 and R==11 and w<=start and
                w+L>=start+delta[2] and z<=start and z+d[2]>=start+delta[2]
                for u,v,w,L,R in plate["longitudinal_bores"]),"misaligned lock pin")


def safety_preflight(parts, layout=None):
    """Bound every safety-to-stock pair. Only proven journals and seats may touch.

    The orthogonal J, fork and H sections are evaluated as unions of boxes.
    A skew or round neighbour uses its enclosing box (a conservative clearance).
    """
    from collections import Counter
    import numpy as np
    from .mfg_assembly import prism_caps
    from .walkability_gate import bounds, hook_gap
    from ..m1_physics.clash_guard import _pair_volume
    index = {p["id"]:i for i,p in enumerate(parts)}
    require(len(index)==len(parts),"duplicate inventory ID")
    safety = [i for i,p in enumerate(parts) if p["kind"] in BY_KIND]
    tracks = [p for p in parts if p["kind"]=="HN200 rail"]
    require(tracks and safety, "missing safety equipment or track")
    counts = Counter(parts[i]["kind"] for i in safety)
    positions = [float(sum(b[0] for b in bounds(p))/2) for p in tracks]
    require(len(set(positions))==len(tracks),"duplicate HN200 rail")
    if layout is not None:
        require(len(layout["rails"])==len(positions) and np.allclose(
            sorted(layout["rails"]),sorted(positions),atol=1.e-6,rtol=0),"missing surveyed track")
    for x in positions:
        rows = [parts[i] for i in safety if abs(parts[i]["rail_x_mm"]-x)<1.e-6]
        on_rail = Counter(p["kind"] for p in rows)
        for kind,key in BY_KIND.items():
            qty = 8 if kind.startswith("lock ") else 4 if key in (
                "anti_derail_hooks","wind_lock_clamps") else 2
            require(on_rail[kind]==qty,"incomplete safety inventory "+kind)
    for i in safety:
        row = parts[i]
        kind = row["kind"]
        key = BY_KIND[kind]
        rubber = kind=="rail_end_rubber_buffer"
        density = RUBBER_DENSITY_KG_M3 if rubber else STEEL_DENSITY_KG_M3
        require(row.get("material")==("EPDM" if rubber else "Q355B")
                and math.isclose(row.get("rho_t_mm3",0),density*1.e-12)
                and row.get("safety_module")==key and row.get("norm_clause")==MODULES[key][0]
                and row.get("rail_fixed") is (key=="end_buffers_and_limits")
                and row.get("engineering_release") is False and row["group"].startswith("03_")
                and not (row.get("ref_only") or row.get("bom_exclude")),
                "invalid safety stock "+row["id"])
        parent = index.get(row.get("mate_parent_id"))
        require(parent is not None and parts[parent]["kind"] in SAFETY_PARENT[kind],
                "invalid safety parent "+row["id"])
        if kind=="rail_end_seat":
            datum = index.get(row.get("vehicle_datum_id"))
            require(parts[parent]["kind"]=="HN200 rail" and datum is not None and
                    parts[datum]["kind"] in SAFETY_PARENT[kind][1:] and
                    abs(sum(b[0] for b in bounds(parts[datum]))/2-row["rail_x_mm"])<100.,
                    "invalid fixed rail end datum")
        require(abs(sum(b[0] for b in bounds(parts[parent]))/2-row["rail_x_mm"])<300.,
                "safety mount on wrong track")
    _check_drill_stack([parts[i] for i in safety])
    def stock_box(p):
        if "end_planes" not in p:
            return bounds(p)
        points = np.vstack(prism_caps(p))
        return points.min(0),points.max(0)
    boxes = np.array([stock_box(p) for p in parts],float)
    require(np.isfinite(boxes).all(),"non-finite safety bounds")
    cells = {i:_boxes(p,boxes[i]) for i,p in enumerate(parts) if
             p["kind"] in ("HN200 rail","anti_derail_hook","wind_lock_clamp")}
    for rail in tracks:
        blocks = cells[index[rail["id"]]]
        require(len(blocks)==3 and np.allclose([np.subtract(b,a) for a,b in blocks],
                [(100.,8.,3640.),(5.5,184.,3640.),(100.,8.,3640.)],rtol=0,atol=1.e-6),
                "incorrect HN200 rail section")
    def gap(i,j):
        return min(_box_gap(a,b) for a in cells.get(i,[boxes[i]]) for b in cells.get(j,[boxes[j]]))
    def category(p):
        if p["kind"] in BY_KIND:
            return "other_safety"
        if p["group"].startswith("10_"):
            return "rail"
        if p["group"].startswith("11_"):
            return "bridge"
        if p["kind"] in ("compact header","H160 header","H200 header","portal leg","portal stay",
                         "header rib","header end cap","knee","portal base plate","A header seat"):
            return "portal"
        return "truck" if p["group"].startswith("03_") else "truss"
    categories = np.asarray([category(p) for p in parts])
    selections = {c:np.flatnonzero(categories==c) for c in sorted(set(categories.tolist()))}
    metrics = {key:dict() for key in MODULES}
    contacts = set()
    for i in safety:
        p = parts[i]
        kind = p["kind"]
        parent = index.get(p.get("mate_parent_id"))
        require(parent is not None and parent!=i,"missing safety parent "+p["id"])
        low,high = boxes[i]
        distances = np.linalg.norm(np.maximum(0,np.maximum(
            low-boxes[:,1],boxes[:,0]-high)),axis=1)
        distances[i] = np.inf
        for j in np.flatnonzero(distances<25.):
            q = parts[j]
            if i in cells or j in cells:
                distances[j] = gap(i,j)
            if distances[j] > 1.e-7:
                continue
            kinds = {kind,q["kind"]}
            paired = (parent==j or q.get("mate_parent_id")==p["id"])
            journal = "lock bolt shank" in kinds and bool(kinds & {
                "anti_derail_hook","truck node gusset","wind_lock_clamp","lock bolt head","lock nut"})
            bearing = kinds in ({"lock bolt head","truck node gusset"},{"lock nut","wind_lock_clamp"},
                                {"rail_end_seat","running strip"})
            require(paired or journal or bearing, "unintended safety contact "+str((p["id"],q["id"],kinds)))
            require(_pair_volume(p,q,0.)<=1.e-7,"safety interference "+str((p["id"],q["id"],kinds)))
            if paired:
                contacts.add(tuple(sorted((i,int(j)))))
            distances[j] = np.inf
        require(tuple(sorted((i,parent))) in contacts, "floating safety part "+p["id"])
        if kind.endswith("_seat") or kind=="truck node gusset" or kind.startswith("lock "):
            continue
        row = metrics[BY_KIND[kind]]
        for category,selection in selections.items():
            if selection.size:
                value = float(distances[selection].min())
                if math.isfinite(value):
                    row[category] = min(row.get(category,math.inf),value)
    hook = hook_gap(parts)
    return dict(algorithm="cut stock AABB + orthogonal section decomposition + coaxial bores",
                hook_clearance_mm=float(hook), minimum_free_mm=min(min(m.values()) for m in metrics.values()),
                clearance_mm=metrics, seated_interfaces=len(contacts), parts_checked=len(safety),
                counts=dict(counts), engineering_release=False)
