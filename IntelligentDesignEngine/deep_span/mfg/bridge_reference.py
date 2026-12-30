"""Survey datums remain unchanged. Model finishes sit inside the deck edge."""
from collections import Counter, defaultdict
from itertools import combinations
import math

from .auto_envelope import reference_contours, underside
from ..ansys_compiler import require

from .catalogue import NAMES


def add_references(shop, layout):
    """Use a 3.7 m reference slice, with butt joints at the three posts."""
    def panel(kind, ring, index, z=-1850., depth=3700.):
        row = shop.sheet(11,kind,ring,z,depth,mat="reference",joint="reference")
        row.update(reference_name=NAMES.get(kind,"Ref_Bridge_Insert"), survey_index=index,
                   Ref_Only=True, BOM="Exclude", ref_only=True, bom_exclude=True)
        return row

    rings = reference_contours(layout)
    crown = max(y for ring in rings[:layout["concrete"]] for _,y in ring)
    xs = [x for ring in rings[:layout["concrete"]] for x,y in ring if y==crown]
    for i,ring in enumerate(rings):
        if i<layout["concrete"]:
            panel("concrete",ring,i)
            continue
        lo,hi = min(x for x,y in ring),max(x for x,y in ring)
        base,top = min(y for x,y in ring),max(y for x,y in ring)
        if base==crown and top>crown and len(xs)>1:
            side = -1 if lo+hi<min(xs)+max(xs) else 1
            edge = min(hi,max(xs)) if side>0 else max(lo,min(xs))
            center = edge-250.*side
            require(min(xs)<=center-250 and center+250<=max(xs),"parapet outside deck")
            # Do not inflate a supplied low obstacle or raise the tower.
            shoulder = min(top,crown+1100.)
            panel("parapet base",[(center-250,crown),(center+250,crown),
                                   (center+110,shoulder),(center-110,shoulder)],i)
            if top>shoulder:
                def screen(kind, half, z, length):
                    panel(kind,[(center-half,shoulder),(center+half,shoulder),
                                (center+half,top),(center-half,top)],i,z,length)
                for z in (-1850.,-50.,1750.):
                    screen("sound barrier post",80.,z,100.)
                for z in (-1750.,50.):
                    screen("sound screen",45.,z,1700.)
        elif top<crown:
            panel("suspended duct",ring,i)
            surface = [seg for seg in layout["surface"] if seg[0]=="wing_soffit"]
            if hi-lo>=240. and surface and all(
                    any(p[0]-1.e-6<=x<=q[0]+1.e-6 and q[0]>p[0] for _,p,q in surface)
                    for u in (lo+100.,hi-140.) for x in (u,u+40.)):
                for u in (lo+100.,hi-140.):
                    left,right = [underside(surface,p) for p in (u,u+40.)]
                    require(min(left,right)>top,"duct intersects deck")
                    for z in (-1220.,1180.):
                        panel("duct hanger",[(u,top),(u+40.,top),(u+40.,right),(u,left)],i,z,40.)
        else:
            panel("embedded insert",ring,i)
    for row in shop.parts:
        if row["group"].startswith("10_"):
            row.update(Ref_Only=True,BOM="Exclude",ref_only=True,bom_exclude=True,
                       reference_name="Ref_Rail_Track")


def _intersection_area(loop, clip):
    """Clip the deck (possibly concave) against a convex XY insert."""
    def cross(a,b,p):
        return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
    sign = 1. if cross(clip[0],clip[1],clip[2])>0 else -1.
    for i,b in enumerate(clip):
        a = clip[i-1]
        require(all(sign*cross(a,b,v)>=-1.e-6 for v in clip),"non-convex insert")
        result = []
        for j,q in enumerate(loop):
            p = loop[j-1]
            u,v = sign*cross(a,b,p),sign*cross(a,b,q)
            if (u>=0)!=(v>=0):
                result.append(tuple(x+(y-x)*u/(u-v) for x,y in zip(p,q)))
            if v>=0:
                result.append(q)
        loop = result
    return abs(math.fsum(cross(loop[0],p,loop[i-1]) for i,p in enumerate(loop)))/2


def rail_blocks(parts):
    """Split the rail into its two flanges and web for the offline scene."""
    from .walkability_gate import bounds
    from .safety_modules import _boxes
    for p in parts:
        if not p["group"].startswith("10_"):
            continue
        if p["kind"]=="HN200 rail":
            for a,b in _boxes(p,bounds(p)):
                yield dict(p,shape=["block",a,[v-u for u,v in zip(a,b)]])
        else:
            require(p["shape"][0]=="block","unknown track stock")
            yield p


def nominal_references(layout, vehicle):
    """Rebuild clearance stock for callers supplying a vehicle-only inventory.

    Both end seats must identify the same external rail at each registered
    station. Never fill missing pieces in a partially supplied scene.
    """
    from .mfg_assembly import Shop
    from .safety_modules import add_track
    nominal = Shop()
    for x in layout["rails"]:
        rail = add_track(nominal,x)
        anchors = [p["mate_parent_id"] for p in vehicle if p["kind"]=="rail_end_seat"
                   and abs(p["rail_x_mm"]-x)<1.e-6]
        require(len(anchors)==2 and len(set(anchors))==1,"unbound rail end stations")
        rail["id"] = anchors[0]
    add_references(nominal,layout)
    for i,p in enumerate(nominal.parts):
        if p["kind"]!="HN200 rail":
            p["id"]=f"REF_{i:05d}"
    return nominal.parts


def check_reference_section(parts,layout=None):
    """Inspect the actual extrusion intervals and the complete surveyed insert sets."""
    rows = sorted((p for p in parts if p["group"].startswith("11_")),
                  key=lambda p:(p["kind"]!="concrete",p["id"]))
    require(rows and rows[0]["kind"]=="concrete","missing bridge reference")
    for p in parts:
        if p["group"].startswith("10_"):
            require(p.get("Ref_Only") is True and p.get("BOM")=="Exclude" and
                    p.get("ref_only") is True and p.get("bom_exclude") is True and
                    p.get("reference_name")=="Ref_Rail_Track","track BOM flags")
    if layout is not None:
        # A whole obstacle could otherwise disappear, or all the panels
        # could be moved together with their supports and still pass the
        # pairwise volume test. Match the extrusion set to its survey.
        from .mfg_assembly import Shop
        nominal = Shop()
        add_references(nominal,layout)
        def identity(p):
            return (p["kind"],p["survey_index"],tuple(tuple(v) for v in p["shape"][1]))
        require(Counter(map(identity,rows))==Counter(map(identity,nominal.parts)),
                "bridge inventory differs from survey")
    sets = defaultdict(list)
    stations = {"duct hanger":(40,(-1220.,1180.)), "sound barrier post":(100,(-1850.,-50.,1750.)),
                "sound screen":(1700,(-1750.,50.))}
    profiles = []
    for p in rows:
        key = p["kind"]
        shape,loop,d,holes = p["shape"]
        length,starts = stations.get(key,(3700,(-1850.,)))
        z = loop[0][2]
        require(shape=="prism" and not holes and tuple(d)==(0,0,length)
                and z in starts and all(pt[2]==z for pt in loop),"invalid reference section")
        require(p["reference_name"]==NAMES.get(key,"Ref_Bridge_Insert") and
                p["Ref_Only"] is True and p["BOM"]=="Exclude" and
                p["ref_only"] is True and p["bom_exclude"] is True,"bridge BOM flags")
        sets[p["survey_index"]].append((key,z))
        xy = [pt[:2] for pt in loop]
        if key=="parapet base":
            a,b,c,e = xy
            require(a[1]==b[1]<c[1]==e[1] and c[1]-a[1]<=1100. and
                    abs(b[0]-a[0]-500)<1.e-6 and abs(c[0]-e[0]-220)<1.e-6,
                    "invalid parapet cross section")
        profiles.append((p["id"],xy,z,z+length))
    for group in sets.values():
        items = Counter(group)
        if ("parapet base",-1850.) in items and len(group)>1:
            expected = [("parapet base",-1850.)]+[(k,z) for k in
                        ("sound barrier post","sound screen") for z in stations[k][1]]
        elif ("suspended duct",-1850.) in items and len(group)>1:
            expected = [("suspended duct",-1850.)]+[("duct hanger",z) for z in stations["duct hanger"][1]]*2
        else:
            require(len(group)==1 and group[0][0] not in stations,"missing reference base")
            expected = group
        require(items==Counter(expected),"incomplete reference assembly")
    # The boxes are disjoint, including at the transitions to the running
    # strips. Check them against the bridge, the hangers and one another.
    rails = [p for p in parts if p["group"].startswith("10_")]
    if layout is not None:
        require(len(rails)==6*len(layout["rails"]),"incomplete rail reference set")
    if rails:
        counts = Counter(p["kind"] for p in rails)
        n = counts["HN200 rail"]
        require(n and counts==Counter({"HN200 rail":n,"hanger sole":3*n,"running strip":2*n}),
                "incomplete rail reference set")
    for p in rail_blocks(rails):
        _,(x,y,z),(dx,dy,dz)=p["shape"]
        profiles.append((p["id"],[(x,y),(x+dx,y),(x+dx,y+dy),(x,y+dy)],z,z+dz))
    total = 0.
    for (i,a,u,v),(j,b,s,t) in combinations(profiles,2):
        depth = min(v,t)-max(u,s)
        if depth>0 and all(min(max(pt[k] for pt in a),max(pt[k] for pt in b)) >
                           max(min(pt[k] for pt in a),min(pt[k] for pt in b)) for k in (0,1)):
            vol = _intersection_area(a,b)*depth
            require(vol<=1.e-6,"reference interference "+i+"/"+j)
            total += vol
    return dict(survey_count=len(sets), solid_count=len(rows), track_solid_count=len(rails),
                reference_reference_mm3=total,
                engineering_release=False)
