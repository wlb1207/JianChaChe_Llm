"""Native Level-3 reconstruction on the parent truss plane.

The legacy elevation generator remains the source of the A1 vehicle. Level-3
uses the same shop primitives and the same ``h.generate`` entry point, while
replacing only the four structural primitives that need a parametric topology.
Every added member is a normal shop part and enters the common takeoff and
mesh path.
"""
from __future__ import annotations

import math
import numpy as np

from ..ansys_compiler import require
from ..elevation_v1 import headroom_reconfig as h
from ..mfg.mfg_assembly import TRUSS


WEB_PATTERNS = ("pratt", "warren", "k_brace", "x_brace")
STAY_MODES = ("none", "transverse_x", "longitudinal_z", "spatial_xz")
ZONE_NAMES = ("root", "mid", "outer")


def _zone_map(value, default="pratt"):
    if isinstance(value, dict):
        return {z: str(value.get(z, default)) for z in ZONE_NAMES}
    if isinstance(value, str):
        return {z: value for z in ZONE_NAMES}
    seq = tuple(value or ())
    if len(seq) == 3:
        return dict(zip(ZONE_NAMES, map(str, seq)))
    return {z: default for z in ZONE_NAMES}


def _enabled_zones(value):
    if isinstance(value, dict):
        return {str(k) for k, enabled in value.items() if bool(enabled)}
    if isinstance(value, str):
        return {value}
    return {str(x) for x in (value or ())}


def interface_audit(before, after=None):
    if after is None:
        after = before
        before = None
    locked = bool(getattr(after, "interface_lock", False))
    old = {} if before is None else {
        "arms": tuple(before.arms), "towers": tuple(before.towers)
    }
    new = {"arms": tuple(after.arms), "towers": tuple(after.towers)}
    changed = {k: (old[k], new[k]) for k in old if old[k] != new[k]}
    reason = str(getattr(after, "interface_override_reason", "")).strip()
    obstacles = tuple(getattr(after.bridge, "obstacles", ()))
    override = bool(reason and obstacles)
    passed = not (locked and changed and not override)
    return dict(interface_lock=locked, passed=passed, changed=changed,
                override=override, reason=reason,
                tower_platform_elevations=new["towers"],
                cantilever_overhangs=new["arms"])


def validate_level3(g):
    from .graph_dsl import Level3Graph
    if not isinstance(g, Level3Graph):
        return dict(framing_mode="legacy", root_depth_delta_mm=0.0,
                    portal_stays="none", stay_section=(80, 80, 6),
                    web_topology={z: "pratt" for z in ZONE_NAMES},
                    sway_zones=(), bottom_zones=(),
                    interface=interface_audit(g))
    mode = str(g.framing_mode)
    delta = float(g.root_depth_delta_mm)
    stays = str(g.portal_stays)
    section = tuple(float(x) for x in g.stay_section)
    require(mode in ("uniform", "haunched_root", "fish_belly"), "framing mode")
    require(delta >= 0 and math.isfinite(delta), "root depth delta")
    require(stays in STAY_MODES, "portal stays")
    require(len(section) == 3 and 2 * section[2] < min(section[:2]), "stay section")
    require(isinstance(g.boarding_flap,bool) and 950.<=g.tower_width_mm<=1500., "tower options")
    require(600.<=g.ramp_pitch_mm<=1500. and len(g.x_web_section)==3
            and 0<2*g.x_web_section[2]<min(g.x_web_section[:2]) and g.x_web_section[1]<=80.,
            "ramp stock or pitch")
    require(_enabled_zones(g.sway_zones)<=set(ZONE_NAMES) and
            _enabled_zones(g.bottom_zones)<=set(ZONE_NAMES), "zonal bracing")
    if g.sway_section:
        require(len(g.sway_section)==3 and all(float(v).is_integer() for v in g.sway_section)
                and 0<2*g.sway_section[2]<min(g.sway_section[:2]) and
                g.sway_section[1]<=g.tie[1] and g.sway_zones,"sway section")
    patterns = _zone_map(g.web_topology)
    require(all(v in WEB_PATTERNS for v in patterns.values()), "web topology")
    for value in (g.sway_zones, g.bottom_zones):
        if isinstance(value, dict):
            require(set(map(str, value)) <= set(ZONE_NAMES), "zonal bracing")
    audit = interface_audit(g)
    require(audit["passed"], "boarding interface lock")
    if audit["reason"]:
        require(audit["override"], "boarding interface lock")
    return dict(framing_mode=mode, root_depth_delta_mm=delta,
                portal_stays=stays, stay_section=section,
                web_topology=patterns,
                sway_zones=_enabled_zones(g.sway_zones),
                bottom_zones=_enabled_zones(g.bottom_zones),
                interface=audit)


def rewrite_framing_and_haunch(g, framing_mode="haunched_root",
                               root_depth_delta_mm=350, **changes):
    from .graph_dsl import rewrite
    return rewrite(g, "framing_and_haunch", framing_mode=framing_mode,
                   root_depth_delta_mm=float(root_depth_delta_mm), **changes)


def rewrite_portal_stays(g, portal_stays="spatial_xz", stay_section=None):
    from .graph_dsl import rewrite
    return rewrite(g, "portal_stays", portal_stays=portal_stays,
                   stay_section=tuple(stay_section or g.stay_section))


def rewrite_zonal_web_topology(g, web_topology):
    from .graph_dsl import rewrite
    value = tuple(web_topology) if not isinstance(web_topology, str) else web_topology
    return rewrite(g, "zonal_web_topology", web_topology=value)


def rewrite_zonal_bracing(g, sway_zones=(), bottom_zones=()):
    from .graph_dsl import rewrite
    return rewrite(g, "zonal_bracing", sway_zones=sway_zones,
                   bottom_zones=bottom_zones)


def rewrite_tower_clash_clearance(g, clash_clear_tower=True):
    from .graph_dsl import rewrite
    return rewrite(g, "tower_clash_clearance",
                   clash_clear_tower=bool(clash_clear_tower))


def _centreline(part):
    typ, first, direction, *_ = part["shape"]
    first = np.asarray(first, dtype=float)
    if typ in ("block", "round"):
        a = first
    else:
        a = first.mean(axis=0)
    return a, a + np.asarray(direction, dtype=float)


X, Y, Z = np.eye(3)
HALF_GAUGE = (max(TRUSS)-min(TRUSS))/2
TOWER_FACE = 20.
TOWER_POST = 80.
MIN_STATION = 350.


def _unit(v):
    v = np.asarray(v, float)
    length = np.linalg.norm(v)
    require(np.isfinite(length) and length > 1.e-8, "degenerate axis")
    return v/length


def _tube(shop, group, kind, a, b, section, zone, u, planes, **data):
    """One analytic axis, one normal section, two independent outward cuts."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    n = _unit(b-a)
    u = _unit(u-n*(n@u))
    v = np.cross(n, u)
    h0, w, t = section
    row = shop.sweep(group, kind, a, b-a, u*h0, v*w, "RHS", t,
                     end_planes=planes)
    row.update(source="L3", structural_zone=zone, level3_kind=kind,
               analysis_kind=kind, fea_axis=[a.tolist(), b.tolist()], **data)
    return row


def _point_at(run, x, top, z):
    return np.array([x, run["datum"][top]+(x-run["a"])*run["slope"][top], z])


def _normal(run, top):
    return _unit(Y-run["slope"][top]*X)


def _chord_plane(run, top, outside=False):
    # Outward normal of the web on the lower/upper inside face.
    n = _normal(run, top)*(1 if top else -1)
    c = _point_at(run, run["a"], top, 0.)
    return (c+n*run["section"][0]/2, -n) if outside else (c-n*run["section"][0]/2, n)


def _runs(l, vh, g):
    modules = list(h.modules(l))
    zones = ["outer" if steps else
             "root" if any(a <= rail <= b for rail in l["rails"]) else "mid"
             for a, y, b, end_y, steps in modules]
    ends = [m[0] for m in modules]+[modules[-1][2]]
    decks = [m[1] for m in modules]+[modules[-1][3]]
    lower, plates = [], []
    for j, (x, level) in enumerate(zip(ends, decks)):
        pair = zones[max(0,j-1):j+1]
        at_tower = j in (0,len(zones))
        plates.append(20. if "outer" in pair else 25.)
        # The lower chord lands on a closed, locally deepened sill end.
        # A single common ordinate per knot prevents steps between zones.
        depth = vh.sub_depth
        if "root" in pair and g.framing_mode != "uniform":
            depth += g.root_depth_delta_mm
        if at_tower:
            depth = max(320., 200.+.7*g.outer[0])
            side = l["sides"]["left" if j == 0 else "right"]
            side["sill_drop_mm"] = depth
        lower.append(level-depth)
    runs = []
    for j, (a, y, b, end_y, steps) in enumerate(modules):
        require(0 < b-a <= 12500.000001, "unsupported module length")
        zone = zones[j]
        datum = (lower[j], y+1200.)
        slope = ((lower[j+1]-lower[j])/(b-a), (end_y-y)/(b-a))
        runs.append(dict(a=a,b=b,datum=datum,slope=slope,zone=zone,
                         pitch_mm=g.ramp_pitch_mm if steps else 1500.,
                         section=getattr(g,zone), left=plates[j], right=plates[j+1],
                         first=j==0, last=j==len(modules)-1))
    return runs


def _stations(run, rails):
    a, b = run["a"], run["b"]
    anchors = [a+(380. if run["first"] else 210.), b-(380. if run["last"] else 210.)]
    for r in rails:
        if a < r < b:
            # The rail already supports an upright. Avoid a narrow crossing
            # next to the elbow when it can replace the end frame.
            anchors = [x for x in anchors if abs(r-x) >= 600.]
            anchors.append(float(r))
    anchors.sort()
    if len(anchors) == 2 and anchors[1]-anchors[0] < MIN_STATION:
        anchors = [(a+b)/2]
    result = anchors[:1]
    for x, y in zip(anchors, anchors[1:]):
        # Subdivide steep haunch panels before generating the diagonals,
        # their crossing plates, joists and lower ties. Limit the panel
        # pitch in the horizontal projection of each inclined chord.
        slope = max(map(abs,run["slope"]))
        pitch = min(run.get("pitch_mm",1500.),1500. if slope<.7 else 930.)
        result.extend(np.linspace(x, y, math.ceil((y-x)/pitch)+1)[1:])
    require(all(a+130 < p < b-130 for p in result), "end frame or rail too close")
    return result


def _cross(shop, kind, zone, paths, section, face_axis, planes, **data):
    """Continuous first member and two split arms seated on opposing PL10 faces.

    face_axis is the crossing plane normal. The two splice pads have full
    bearing on the continuous stock and close the annuli of the split stock.
    """
    (a,b), (c,d) = paths
    t, s = _unit(b-a), _unit(d-c)
    u = _unit(np.cross(face_axis, t))
    if (s @ u) < 0:
        u = -u
    v = _unit(np.cross(face_axis, s))
    sine = s @ u
    require(sine > .1, "crossing too acute")
    center = c+s*((a-c)@u)/sine
    require(abs((center-a)@face_axis)<1.e-6, "skew brace axes")
    height, width, _ = section
    plate = 10.
    span = height/(2*sine) + abs(s@t)*(height/2+plate)/sine + 6.
    require(min((center-a)@t, (b-center)@t) > span+10., "splice overruns crossing")
    first = _tube(shop, 2, kind, a, b, section, zone, u, planes[0],
                  crossing="through", **data)
    for sign, end, cap in ((-1,c,planes[1][0]), (1,d,planes[1][1])):
        inner = center+sign*height/2*u
        outer = inner+sign*plate*u
        pad = shop.sweep(9, "crossing splice plate", inner, sign*plate*u,
                         2*span*t, width*face_axis, "flat", 0)
        pad.update(section="PL10 crossing", structural_zone=zone, source="L3",
                   through_id=first["id"])
        # The half diagonal is cut by the outside face of its own pad.
        row = _tube(shop, 2, kind, end, center, section, zone, v,
                    (cap, (outer, -sign*u)), crossing="split", splice_id=pad["id"], **data)
        require(row["length_mm"] >= 350., "short split brace")


def _web_panel(shop, run, g, x0, x1, z, panel_index):
    zone = run["zone"]
    pattern = _zone_map(g.web_topology)[zone]
    p = lambda x, top: _point_at(run, x, top, z)
    planes = (_chord_plane(run, False), _chord_plane(run, True))
    section = g.web if pattern != "x_brace" else g.x_web_section
    # Separate the footprints along the chord, never normal to it. Both ends
    # are fully welded onto the same finite faces as the adjacent uprights.
    margin = max(70., (g.web[0]+section[0])/2+20.)
    left, right = x0+margin, x1-margin
    low, high = (p(left,False), p(right,True)), (p(right,False), p(left,True))
    if pattern == "x_brace":
        _cross(shop, "gravity diagonal", zone+"_truss", (low, high), section,
               Z, (planes, planes), web_pattern=pattern)
        return
    if pattern == "k_brace":
        mid = (x0+x1)/2
        paths = [(low[0],p(mid-40.,True)), (high[0],p(mid+40.,True))]
    elif pattern == "warren":
        paths = [high if panel_index % 2 else low]
    else:
        paths = [low if abs(x0) < abs(x1) else high]
    for a,b in paths:
        _tube(shop, 2, "gravity diagonal", a, b, section, zone+"_truss",
              np.cross(Z,b-a), planes, web_pattern=pattern)


def _bracing(shop, run, g, positions):
    zone = run["zone"]
    stock = zone+"_truss"
    normal = _normal(run, False)
    tangent = _unit(np.cross(normal, Z))
    p = lambda x,z: _point_at(run,x,False,z)
    half_width = run["section"][1]/2
    inside = HALF_GAUGE-half_width
    for x in positions:
        _tube(shop, 2, "lower tie", p(x,-HALF_GAUGE), p(x,HALF_GAUGE), g.tie, stock,
              tangent, ((-inside*Z,-Z), (inside*Z,Z)))
    options = [name for name, enabled in (("bottom X",g.bottom_zones),("sway X",g.sway_zones))
               if zone in _enabled_zones(enabled)]
    if not options:
        return
    for i,(x0,x1) in enumerate(zip(positions,positions[1:])):
        if x1-x0 < 600.:
            # This is a short bay between a rail and an end frame. Both ties
            # remain present. No offcut is used as an independent brace.
            continue
        kind = options[i % len(options)]
        section = (60,60,5) if g.tie[1]>=60 else (50,50,4)
        if kind=="sway X" and g.sway_section:
            section = g.sway_section
        spread = 430.
        planes = ((p(x0,0)+g.tie[0]/2*tangent, -tangent),
                  (p(x1,0)-g.tie[0]/2*tangent, tangent))
        _cross(shop, kind, stock, [(p(x0,z),p(x1,-z)) for z in (-spread, spread)],
               section, normal, (planes,planes))


def level3_truss(shop, l, vh, g):
    """Build both side planes from the same continuous chord ordinates."""
    runs = _runs(l, vh, g)
    panel = 0
    all_stations = []
    for run in runs:
        a,b,zone = run["a"],run["b"],run["zone"]
        positions = _stations(run, l["rails"])
        all_stations.extend(positions)
        for z in TRUSS:
            for top in (False,True):
                # Extend the *analytical* axis to the centre of the receiving
                # tower post. The physical hollow stock stops at the flange.
                extension = TOWER_FACE+TOWER_POST/2+l.get("tower_pad_mm",0.)
                p = _point_at(run, a-extension*run["first"], top, z)
                q = _point_at(run, b+extension*run["last"], top, z)
                row = _tube(shop, 1, zone+" chord", p, q, run["section"],
                            zone+"_truss", _normal(run,top),
                            (((a+run["left"])*X,-X), ((b-run["right"])*X,X)),
                            chord_level="upper" if top else "lower",
                            module_mm=[float(a), float(b)])
                require(row["length_mm"] <= 12500., "chord over transport limit")
                for side, flag, end in (("left",run["first"],p),("right",run["last"],q)):
                    if flag and not top:
                        l["sides"][side]["lower_joint_y"] = float(end[1])
            for x in positions:
                _tube(shop, 2, "vertical web", _point_at(run,x,False,z),
                      _point_at(run,x,True,z), g.web, zone+"_truss", X,
                      (_chord_plane(run, False), _chord_plane(run, True)))
            for i,(x0,x1) in enumerate(zip(positions,positions[1:])):
                _web_panel(shop, run, g, x0, x1, z, panel+i)
        _bracing(shop, run, g, positions)
        panel += len(positions)-1
    require(min(np.diff(all_stations)) >= MIN_STATION-1e-7, "crowded framing")
    l["web_stations_mm"] = list(map(float,all_stations))


def _flange_pair(shop, left, right, top, z, post_wall=4., tower_pad=0.):
    from ..mfg.norm_gates import flange_gate
    begin = len(shop.parts)
    run = left or right
    x = left["b"] if left else right["a"]
    t = left["right"] if left else right["left"]
    y = _point_at(run,x,top,z)[1]
    reach = max(r["section"][0]/2*math.hypot(1.,r["slope"][top])
                +t*abs(r["slope"][top]) for r in (left,right) if r)
    height = max(230., 10.*math.ceil((reach+38.)/5.))
    holes = [(y+dy,z+dz) for dy in (-60.,60.) for dz in (-80.,80.)]
    for sign, receiver in ((-1,left),(1,right)):
        out = x+sign*t
        zone = receiver["zone"]+"_truss" if receiver else "end_tower"
        plate = shop.plate(8,"bolted splice flange",min(x,out),y-height/2,z-115.,
                           t,height,230.,joint="M20")
        plate.update(bores=[(x-t-1,yy,zz,2*t+2,11.) for yy,zz in holes],
                     structural_zone=zone, flange_station_mm=float(x),
                     flange_side=sign, cap_level="upper" if top else "lower",
                     tower_interface=not (left and right), thickness_mm=t)
        flange_gate(plate)
        if receiver is None:
            # Internal PL10 diaphragms at both bolt rows back the post wall.
            # All four edges bear inside the RHS. The outside wall remains
            # continuous behind the dielectric, if fitted.
            plate["tower_pad_mm"]=tower_pad
            out+=sign*tower_pad
            clear = TOWER_POST-2*post_wall
            for dy in (-60.,60.):
                backing = shop.plate(8,"tower backing diaphragm",
                                     min(out+sign*post_wall,out+sign*(TOWER_POST-post_wall)),
                                     y+dy-5,z-clear/2,clear,10.,clear)
                backing.update(structural_zone=zone, flange_id=plate["id"],
                               backing_wall_mm=post_wall)
            continue
        slope = receiver["slope"][top]
        # Intersect the two actual chord skins with the flange back plane.
        # A centred XY gusset is cut from PL10 normal to Z. Its base follows
        # the tangent and the vertical edge is fully seated on the plate.
        tangent = _unit(X+slope*Y)
        skin = receiver["section"][0]/(2.*tangent[0])
        for face in (-1,1):
            root = np.array([out, y+sign*t*slope+face*skin, z-5.])
            tip = root+sign*75.*tangent
            rise = min(45.,height/2-face*(root[1]-y)-4.)
            require(rise>=32., "insufficient rib bearing")
            pts = [root,tip,root+face*rise*Y]
            rib = shop.part(8,"flange rib",["prism",pts,10.*Z,[]],75.,"PL10 triangular")
            rib.update(structural_zone=zone,flange_id=plate["id"],chord_face=face)
    for yy,zz in holes:
        shop.rod(8,"M20 shank",(x-t-13,yy,zz),(2*t+34,0,0),10,joint="M20")
        for start,travel,kind in ((-t-13,13,"bolt head"),(t,18,"hex nut")):
            pts = [(x+start,yy+17*math.cos(i*math.pi/3),zz+17*math.sin(i*math.pi/3))
                   for i in range(6)]
            cap = shop.part(8,kind,["prism",pts,(travel,0,0),[]],travel,"M20 AF30",joint="M20")
            cap["bores"] = [(x+start-1,yy,zz,travel+2,10.)]
    # Retain fastener ownership through takeoff, including drilled plate mass.
    # Only a chord-to-chord pair creates a rotational release in the frame.
    for p in shop.parts[begin:]:
        p["flange_joint"] = [float(x),float(y),float(z)]
        p["terminal_flange"] = not (left and right)


def level3_splice(shop, l, vh, g):
    runs = _runs(l,vh,g)
    for left,right in zip([None]+runs,runs+[None]):
        for z in TRUSS:
            for top in (False,True):
                _flange_pair(shop,left,right,top,z,vh.tower_post[2],l.get("tower_pad_mm",0.))


def _add_stays(shop, l, g, run, rail, z, header_y):
    side = np.sign(z)
    section = tuple(g.stay_section)
    if g.portal_stays in ("transverse_x","spatial_xz"):
        # Use the same finite seat on both sides, even at a short elbow.
        # Reserve room for flange ribs and keep adjacent A frames disjoint.
        half_pitch = min((abs(rail-r)/2 for r in l["rails"] if r!=rail), default=math.inf)
        reach = min(620.,rail-run["a"]-180.,run["b"]-rail-180.,half_pitch-section[0])
        require(reach>300., "no symmetric transverse stay seats")
        b = np.array([rail,header_y-155.,z])
        chord = _chord_plane(run,True,outside=True)
        for direction in (-1,1):
            a = _point_at(run,rail+direction*reach,True,z)
            leg = (b+direction*g.leg[0]/2*X,-direction*X)
            _tube(shop,9,"portal stay",a,b,section,"portal",np.cross(Z,b-a),
                  (chord,leg),portal_stay_mode="transverse_x")
    if g.portal_stays in ("longitudinal_z","spatial_xz"):
        a = np.array([rail,-770.,z])
        b = np.array([rail,header_y,side*940.])
        _tube(shop,9,"portal stay",a,b,section,"portal",np.cross(X,b-a),
              ((a+side*g.leg[1]/2*Z,-side*Z),(b-Y*g.portal.depth/2,Y)),
              portal_stay_mode="longitudinal_z")


def level3_bogies(shop, l, vh, g):
    """Stiffened compact box with a through load path at each rail seat."""
    h.bogies(shop,l,vh,portal=g.portal)
    runs = _runs(l,vh,g)
    for track in l["rails"]:
        rail = float(track)
        run = next(r for r in runs if r["a"] < rail < r["b"])
        p = g.portal
        header_y = h.header_top(p)-p.depth/2
        underside = h.header_top(p)-p.depth
        for z in TRUSS:
            a = _point_at(run,rail,True,z)
            b = np.array([rail,header_y,z])
            base = a[1]+run["section"][0]/2+g.doubler
            w = g.leg[0]+40.
            shop.plate(3,"portal base plate",rail-w/2,base,z-40,w,16.,80.)
            _tube(shop,3,"portal leg",a,b,g.leg,"portal",X,
                  (((base+16.)*Y,-Y), (underside*Y,Y)))
            inner = z-np.sign(z)*g.leg[1]/2
            for offset in (-g.leg[0]/4,g.leg[0]/4):
                point = np.array([rail+offset-6,underside,inner])
                pts = [point, point-np.sign(z)*170.*Z, point-350.*Y]
                shop.part(3,"knee",["prism",pts,12.*X,[]],350.,"PL12 inclined YZ")
            _add_stays(shop,l,g,run,rail,z,header_y)


def clash_free_tower(shop, side, vh, g):
    return h.tower(shop, dict(side, clash_clear=g.clash_clear_tower), vh)


def append_level3_parts(g, layout, parts):
    cfg=validate_level3(g)
    from .graph_dsl import Level3Graph
    if not isinstance(g, Level3Graph):
        return parts, {"enabled": False, "members": 0, "interface": cfg["interface"]}
    rows=[p for p in parts if p.get("source")=="L3"]
    planes=sorted({round(abs(float(_centreline(p)[0][2])), 6) for p in rows
                   if p.get("kind") in ("root chord", "mid chord", "outer chord",
                                          "vertical web", "gravity diagonal")})
    require(planes and all(abs(z-HALF_GAUGE)<1e-6 for z in planes),
            "Level-3 truss plane")
    return parts, dict(enabled=True, reconstruction_revision="R1",
                       members=len(rows), interface=cfg["interface"],
                       web_topology=cfg["web_topology"],
                       zonal_bracing=len(_enabled_zones(g.sway_zones))+
                       len(_enabled_zones(g.bottom_zones)), z_planes=planes)


def analysis_takeoff(parts):
    """One takeoff for legacy and Level-3 members, with no mass side ledger."""
    from ..elevation_v1 import mechanistic_diagnosis as md
    cloned=[]
    for p in parts:
        if p.get("group", "").startswith(("10", "11")):
            continue
        q=dict(p)
        # The isolated STEP cut ledger calls the native geometry
        # ``cut_geometry``.  The common mesh takeoff consumes the same
        # immutable primitive under its historical ``shape`` name.
        if "cut_geometry" in q:
            q["shape"]=q["cut_geometry"]
        cloned.append(q)
    return md.takeoff(cloned)


def level3_part_rows(parts):
    return [p for p in parts if p.get("source")=="L3"]



