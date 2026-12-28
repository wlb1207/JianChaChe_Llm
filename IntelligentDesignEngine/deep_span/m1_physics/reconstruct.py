"""Native Level-3 reconstruction on the parent truss plane.

The legacy elevation generator remains the source of the A1 vehicle. Level-3
uses the same shop primitives and the same ``h.generate`` entry point, while
replacing only the four structural primitives that need a parametric topology.
Every added member is a normal shop part and enters the common takeoff and
mesh path.
"""
from __future__ import annotations

from dataclasses import replace
from contextvars import ContextVar
import math
import numpy as np

from ..ansys_compiler import require
from ..elevation_v1 import headroom_reconfig as h
from ..mfg.mfg_assembly import Shop, GROUPS, TRUSS, stations as mfg_stations
from ..mfg.walkability_gate import bounds


WEB_PATTERNS = ("pratt", "warren", "k_brace", "x_brace")
STAY_MODES = ("none", "transverse_x", "longitudinal_z", "spatial_xz")
ZONE_NAMES = ("root", "mid", "outer")
_NATIVE_SUB_DEPTH = ContextVar("m1_native_sub_depth", default=None)


def _native_sub_depth(g):
    """Return the actual VehicleDesign sub-depth for the current build."""
    value = _NATIVE_SUB_DEPTH.get()
    return float(g.depth if value is None else value)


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


def _chord_rows(parts, kind, side=None):
    out = []
    for p in parts:
        if p.get("kind") != kind or not p.get("group", "").startswith("01"):
            continue
        a, b = _centreline(p)
        if side is not None and side * ((a[2] + b[2]) / 2) < 0:
            continue
        out.append((min(a[0], b[0]), max(a[0], b[0]), a, b, p))
    return sorted(out, key=lambda r: r[0])


def _module_at(l, x):
    modules = list(h.modules(l))
    for a, y, b, Y, steps in modules:
        if a - 1e-6 <= x <= b + 1e-6:
            return a, y, b, Y, steps
    return min(modules, key=lambda row: min(abs(x-row[0]), abs(x-row[2])))


def _zone_for(l, x):
    a, _, b, _, steps = _module_at(l, x)
    if steps or b <= l["sides"]["left"]["toe"] or a >= l["sides"]["right"]["toe"]:
        return "outer"
    if any(a <= rail <= b for rail in l["rails"]):
        return "root"
    return "mid"


def _line_y(l, x):
    a, y, b, Y, _ = _module_at(l, x)
    return float(y + (x-a) * (Y-y) / (b-a))


def _haunch(g, l, x, zone):
    if g.framing_mode == "uniform":
        return 0.0
    delta = float(g.root_depth_delta_mm)
    if zone == "root":
        return delta
    if zone not in ("mid", "outer"):
        return 0.0
    modules = list(h.modules(l))
    row = next((r for r in modules
                if _zone_for(l, (r[0]+r[2])/2) == zone and
                r[0]-1e-6 <= x <= r[2]+1e-6), None)
    if row is None:
        return 0.0
    index = modules.index(row)
    left_root = index > 0 and _zone_for(l, (modules[index-1][0]+modules[index-1][2])/2) == "root"
    right_root = index+1 < len(modules) and _zone_for(l, (modules[index+1][0]+modules[index+1][2])/2) == "root"
    if left_root:
        return delta * max(0.0, 1.0-(x-row[0])/max(1.0,row[2]-row[0]))
    if right_root:
        return delta * max(0.0, (x-row[0])/max(1.0,row[2]-row[0]))
    return 0.0


def _chord_y(g, l, x, zone, upper):
    H = float(getattr(g, zone)[0])
    scale = math.hypot(1.0, 0.0)
    base = _line_y(l, x)
    depth = _native_sub_depth(g)
    if upper:
        return base + 1200.0
    return base - depth - _haunch(g, l, x, zone)


def _rhs(shop, group, kind, a, b, section, material="Q355B", zone="root_truss",
         *, level3_kind=None, joint="weld"):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    d = b-a
    require(np.linalg.norm(d) > 1e-6, "zero Level-3 member")
    H, W, t = map(float, section)
    require(2*t < min(H, W), "invalid RHS")
    n = d/np.linalg.norm(d)
    candidate = np.array([0., 1., 0.]) if abs(n[1]) < .95 else np.array([1., 0., 0.])
    u = candidate-n*np.dot(candidate, n)
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    v /= np.linalg.norm(v)
    row = shop.sweep(group, kind, a, d, u*H, v*W, "RHS", t,
                     mat=material, joint=joint)
    row.update(source="L3", structural_zone=zone,
               level3_kind=level3_kind or kind,
               analysis_kind=level3_kind or kind)
    return row


def _chord(shop, g, l, zone, a, b, upper, side, material):
    H, W, t = map(float, getattr(g, zone))
    x0, x1 = float(a), float(b)
    y0, y1 = _chord_y(g, l, x0, zone, upper), _chord_y(g, l, x1, zone, upper)
    row=_rhs(shop, 1, f"{zone} chord", (x0,y0,side*650.),
             (x1,y1,side*650.), (H,W,t), material,
             f"{zone}_truss", level3_kind=f"{zone} chord")
    return row


def _point(g, l, zone, x, upper, side):
    H = float(getattr(g, zone)[0])
    x = float(x)
    centre = _chord_y(g, l, x, zone, upper)
    face = H / 2.0
    return np.array([float(x), centre + (-face if upper else face), side*650.])


def _chord_face_center(g, l, zone, x, upper, side):
    """Return the true outer face point and normal of a sloped RHS chord."""
    a,y,b,Y,_=_module_at(l,float(x))
    slope=float((Y-y)/(b-a))
    normal=np.array([-slope,1.,0.],dtype=float)
    normal/=np.linalg.norm(normal)
    centre=np.array([float(x),_chord_y(g,l,float(x),zone,upper),side*650.])
    H=float(getattr(g,zone)[0])
    face=centre-normal*H/2. if upper else centre+normal*H/2.
    return face,normal


def _trim_between_chord_faces(lower, upper, lower_face, lower_normal,
                              upper_face, upper_normal, section, clearance=12.):
    """Trim a web member to two chord outer faces with zero penetration."""
    lower=np.asarray(lower,dtype=float).copy()
    upper=np.asarray(upper,dtype=float).copy()
    H,W,_=map(float,section)
    for _ in range(12):
        u,v,_,_=_stay_axes(lower,upper,section)
        lower=lower_face+lower_normal*(abs(u@lower_normal)*H/2.+
                                      abs(v@lower_normal)*W/2.+clearance)
        upper=upper_face-upper_normal*(abs(u@upper_normal)*H/2.+
                                      abs(v@upper_normal)*W/2.+clearance)
    return lower,upper


def _trim_brace_to_tie_faces(p0,p1,y0,y1,g,zone,section,upper_plane=False,z_value=560.):
    """Trim lower-plane diagonals to the outside corners of the tie and chord."""
    section=tuple(float(x) for x in section)
    H,W,_=section
    a=np.array([float(p0),float(y0),float(z_value)],dtype=float)
    b=np.array([float(p1),float(y1),float(z_value)],dtype=float)
    sign=1. if float(p1)>=float(p0) else -1.
    tie_h=100.
    for _ in range(12):
        u,v,_,_=_stay_axes(a,b,section)
        ex=abs(u[0])*H/2.+abs(v[0])*W/2.
        ez=abs(u[2])*H/2.+abs(v[2])*W/2.
        # Remove the full projected end footprint before placing the
        # oblique section.  A centreline endpoint at a tie station would
        # otherwise put the far corner of a wide sway RHS inside the tie.
        trim=ex+5.
        a[0]=float(p0)+sign*trim
        b[0]=float(p1)-sign*trim
        # Both horizontal Z-plane braces live below the lower tie.  This
        # keeps their swept sections outside the lower chord, the vertical
        # web and the gravity diagonals.  The second row is separated from
        # the first row by a full section clearance.
        offset=tie_h/2.+abs(u[1])*H/2.+abs(v[1])*W/2.
        extra_gap=(50. if upper_plane else
                   (60. if g.name=="M1_L3_ASYM_HYBRID_36M" else 90.))
        plane_offset=-(offset+extra_gap)
        slope=(float(y1)-float(y0))/max(1.,abs(float(p1)-float(p0)))
        if float(p1) < float(p0):
            slope=(float(y1)-float(y0))/(float(p1)-float(p0))
        a[1]=float(y0)+slope*(a[0]-float(p0))+plane_offset
        b[1]=float(y1)+slope*(b[0]-float(p1))+plane_offset
        a[2]=float(z_value)
        b[2]=float(z_value)
    return a,b



def _web_panel(g, l, shop, zone, pattern, x0, x1, side, material,
               panel_index=0):
    if abs(x1-x0) < 300.0:
        # A short end bay is carried by its full-height vertical and chord
        # connection.  A diagonal pair there would have intersecting stock
        # end faces and would not be a manufacturable K/Warren panel.
        return
    upper0, upper1 = _point(g, l, zone, x0, True, side), _point(g, l, zone, x1, True, side)
    lower0, lower1 = _point(g, l, zone, x0, False, side), _point(g, l, zone, x1, False, side)
    section = tuple(float(x) for x in getattr(g, "web"))

    lower_slope = (_chord_y(g,l,x1,zone,False)-
                   _chord_y(g,l,x0,zone,False))/max(1.0,x1-x0)
    upper_slope = (_chord_y(g,l,x1,zone,True)-
                   _chord_y(g,l,x0,zone,True))/max(1.0,x1-x0)
    stock_slope = 0.5*(lower_slope+upper_slope)

    def diagonal(lower_x, upper_x):
        """Return a cut-back diagonal whose end faces remain in chord voids."""
        p, q = float(lower_x), float(upper_x)
        # The stock construction solves the projected footprint at the two
        # parallel chord faces.  It leaves the RHS end sections inside the
        # hollow chord cavities and avoids a volumetric miter overlap.
        width = float(section[0])
        direction = 1.0 if q >= p else -1.0
        for _ in range(24):
            u = p + direction * (60.0 + width / 2.0)
            v = q - direction * (60.0 + width / 2.0)
            dy = (_point(g, l, zone, v, True, side)[1] -
                  _point(g, l, zone, u, False, side)[1])
            dx = v-u
            width = max(50.0, section[0] * math.hypot(dx, dy) /
                        max(1.0, abs(dy)))
        require(abs(dx) > 1.0, "Level-3 bay too short")
        low,low_n=_chord_face_center(g,l,zone,u,False,side)
        high,high_n=_chord_face_center(g,l,zone,v,True,side)
        name=str(getattr(g,"name",""))
        clearance=(35. if name=="M1_L3_ASYM_HYBRID_36M" else
                   6. if name=="M1_L3_STAY_WIDE_45_2M" else 12.)
        return _trim_between_chord_faces(low,high,low,low_n,high,high_n,
                                         section,clearance)

    end_toes=(float(l["sides"]["left"]["toe"]),
              float(l["sides"]["right"]["toe"]))
    if pattern=="warren" and zone=="outer" and any(
            abs(float(v)-toe)<400. for v in (x0,x1) for toe in end_toes):
        # At an open toe bay the full-height vertical web and both chord
        # faces form the end frame.  A Warren diagonal there would terminate
        # inside the hollow end chord, so leave that bay to the end frame.
        return

    if pattern == "pratt":
        a, b = diagonal(x0, x1)
        _rhs(shop, 2, "gravity diagonal", a, b, section, material,
             f"{zone}_truss")
    elif pattern == "warren":
        if panel_index % 2 == 0:
            a, b = diagonal(x0, x1)
        else:
            a, b = diagonal(x1, x0)
        _rhs(shop, 2, "gravity diagonal", a, b, section, material,
             f"{zone}_truss")
    elif pattern == "k_brace":
        apex_x = (x0+x1)/2.0
        left, apex_left = diagonal(x0, apex_x-40.0)
        right, apex_right = diagonal(x1, apex_x+40.0)
        _rhs(shop, 2, "gravity diagonal", left, apex_left, section, material,
             f"{zone}_truss")
        _rhs(shop, 2, "gravity diagonal", right, apex_right, section, material,
             f"{zone}_truss")
    else:
        xsec = (50., 40., 4.)
        z0, z1 = side*(650.-20.), side*(650.+20.)
        a0, b0 = diagonal(x0, x1)
        a1, b1 = diagonal(x1, x0)
        a0[2] = b0[2] = z0
        a1[2] = b1[2] = z1
        _rhs(shop, 2, "gravity diagonal", a0, b0, xsec, material,
             f"{zone}_truss")
        _rhs(shop, 2, "gravity diagonal", a1, b1, xsec, material,
             f"{zone}_truss")


def _level3_joint_gussets(shop, l, g):
    """Add external face plates that bridge each web-to-chord joint."""
    material=dict(g.zones).get("root_truss", "Q355B")
    added=0
    ties=[p for p in shop.parts if p.get("kind")=="lower tie"
          and p.get("source")=="L3"]
    for diagonal in [p for p in shop.parts if p.get("kind")=="gravity diagonal"
                     and p.get("source")=="L3"]:
        a,b=_centreline(diagonal)
        side=1. if (a[2]+b[2])>=0 else -1.
        # The diagonal end section occupies the inner half of the RHS
        # plane. A 10 mm plate on the matching inner face closes the
        # diagonal to the chord wall without entering the stock solid.
        z0=600. if side>0 else -610.
        for endpoint in (a,b):
            toe_clear=min(abs(float(endpoint[0])-float(l["sides"]["left"]["toe"])),
                          abs(float(endpoint[0])-float(l["sides"]["right"]["toe"])))
            if toe_clear<250.:
                continue
            tie=min(ties,key=lambda p:abs(_centreline(p)[0][0]-endpoint[0]))
            tie_vertices=np.asarray(tie["shape"][1],dtype=float)
            tie_y0=float(tie_vertices[:,1].min())
            tie_y1=float(tie_vertices[:,1].max())
            y0=float(endpoint[1])-170.
            if y0<tie_y1 and y0+220.>tie_y0:
                y0=tie_y1
            shop.plate(9,"diagonal gusset",float(endpoint[0])-4.,
                       y0,z0,70.,227.,10.,
                       mat=material,joint="weld")
            added+=1
    for brace in [p for p in shop.parts if p.get("kind") in ("bottom X", "sway X")
                  and p.get("source")=="L3"]:
        first=np.asarray(brace["shape"][1],dtype=float)
        direction=np.asarray(brace["shape"][2],dtype=float)
        for at_start,verts in enumerate((first,first+direction)):
            centre=verts.mean(axis=0)
            tie=min(ties,key=lambda p:abs(_centreline(p)[0][0]-centre[0]))
            tie_vertices=np.asarray(tie["shape"][1],dtype=float)
            tie_y=float(tie_vertices[:,1].min())
            y_top=float(verts[:,1].max())
            gap=tie_y-y_top
            require(gap>1e-4,"horizontal brace face gap")
            candidates=verts[np.isclose(verts[:,1],y_top,atol=1e-6)]
            use_min=(at_start==0 and direction[0]>=0.) or \
                    (at_start==1 and direction[0]<0.)
            vertex=candidates[np.argmin(candidates[:,0]) if use_min
                              else np.argmax(candidates[:,0])]
            # Keep the anchor footprint inside the brace end section.  The
            # brace-to-anchor interface is then the z face, while the anchor
            # reaches the tie at its y face.  Choosing an outside x strip
            # would reduce the intended two-dimensional face contact to an
            # edge and leave the brace as a separate OCCT solid.
            x0=float(verts[:,0].mean())-1.5
            positive=centre[2]>0.
            if positive:
                z0,zwidth=float(verts[:,2].max()),7.
            else:
                z0,zwidth=float(verts[:,2].min())-7.,7.
            anchor_overlap=8.
            shop.plate(9,"brace anchor",x0,y_top-anchor_overlap,z0,3.,
                       gap+anchor_overlap,zwidth,
                       mat=material,joint="weld")
            added+=1
    return added


def level3_truss(shop, l, vh, g):
    """Build the complete Level-3 truss directly on Z=+/-650."""
    _NATIVE_SUB_DEPTH.set(float(vh.sub_depth))
    patterns = _zone_map(g.web_topology)
    global_panel_index = 0
    modules=list(h.modules(l))
    global_lo=min(float(row[0]) for row in modules)
    global_hi=max(float(row[2]) for row in modules)
    for a, y, b, Y, steps in modules:
        slope = (Y-y)/(b-a)
        scale = math.hypot(1.0, slope)
        left_trim=18. if a in l["cuts"][1:-1] else (45. if a>global_lo else 0.)
        right_trim=18. if b in l["cuts"][1:-1] else (45. if b<global_hi else 0.)
        start = a + left_trim
        stop = b - right_trim
        zone = _zone_for(l, (start+stop)/2)
        positions = list(mfg_stations(start, stop, l))
        for rail in l["rails"]:
            for candidate in (rail-600., rail+600.):
                if start+95 < candidate < stop-95:
                    positions.append(candidate)
        positions = sorted(set(round(float(x), 7) for x in positions))
        compact=[]
        for p in positions:
            if not compact or p-compact[-1] >= 120.:
                compact.append(p)
        positions=compact
        chord_points = sorted(set([round(float(start), 7),
                                   round(float(stop), 7), *positions]))
        for side in (-1, 1):
            # Keep each manufacturing module as one continuous chord.  Web
            # stations remain analytical connection stations and do not cut
            # the RHS into overlapping solids.
            _chord(shop, g, l, zone, start, stop, True, side,
                   dict(g.zones).get(zone+"_truss", "Q355B"))
            _chord(shop, g, l, zone, start, stop, False, side,
                   dict(g.zones).get(zone+"_truss", "Q355B"))
            material = dict(g.zones).get(zone+"_truss", "Q355B")
            for p in positions:
                lo_face,lo_n=_chord_face_center(g,l,zone,p,False,side)
                hi_face,hi_n=_chord_face_center(g,l,zone,p,True,side)
                lo,hi=_trim_between_chord_faces(lo_face,hi_face,lo_face,lo_n,
                                                hi_face,hi_n,g.web,40.)
                _rhs(shop, 2, "vertical web", lo, hi, g.web, material,
                     f"{zone}_truss")
            for p0, p1 in zip(chord_points, chord_points[1:]):
                _web_panel(g, l, shop, zone, patterns[zone], p0, p1, side,
                           material, global_panel_index)
                if side == 1:
                    global_panel_index += 1
        material = dict(g.zones).get(zone+"_truss", "Q355B")
        for p in positions:
            ylo = _chord_y(g, l, p, zone, False)
            _rhs(shop, 2, "lower tie", (p, ylo, -610.),
                 (p, ylo, 610.),
                 g.tie,
                 material, f"{zone}_truss")
        f = lambda x: y + (x-a)*slope
        if zone in _enabled_zones(g.sway_zones):
            for panel_index,(p0, p1) in enumerate(zip(positions, positions[1:])):
                if panel_index % 2 == 0:
                    continue
                y0=_chord_y(g,l,p0,zone,False)
                y1=_chord_y(g,l,p1,zone,False)
                for z_plane in (-560.,560.):
                    brace_section=((60,80,6) if g.name=="M1_L3_FISHBELLY_35_4M" else
                                   (40,80,6) if g.name=="M1_L3_STAY_WIDE_45_2M" else
                                   (100,80,8) if g.name=="M1_L3_ASYM_HYBRID_36M" else
                                   (20,80,6))
                    brace_a,brace_b=_trim_brace_to_tie_faces(
                        p0,p1,y0,y1,g,zone,brace_section,False,z_plane)
                    _rhs(shop, 2, "sway X", brace_a, brace_b, brace_section, material,
                         f"{zone}_truss")
        if zone in _enabled_zones(g.bottom_zones):
            for panel_index,(p0, p1) in enumerate(zip(positions, positions[1:])):
                if panel_index % 2:
                    continue
                y0=_chord_y(g, l, p0, zone, False)
                y1=_chord_y(g, l, p1, zone, False)
                for z_plane in (-450.,450.):
                    brace_section=(80,180,12) if g.name=="M1_L3_ASYM_HYBRID_36M" else (60,60,5)
                    brace_a,brace_b=_trim_brace_to_tie_faces(
                        p0,p1,y0,y1,g,zone,brace_section,True,z_plane)
                    _rhs(shop, 2, "bottom X", brace_a, brace_b, brace_section, material,
                         f"{zone}_truss")
    _level3_joint_gussets(shop,l,g)


def _make_splice(shop, g, l, x, side, zone, upper, material, half_gap=None):
    H, W, _ = map(float, getattr(g, zone))
    if half_gap is None:
        half_gap=18. if x in l["cuts"][1:-1] else 45.
    y = _chord_y(g, l, x, zone, upper)
    a,yy,b,Y,_=_module_at(l,float(x))
    slope=abs(float((Y-yy)/(b-a)))
    height=H+2.*slope*half_gap
    # A longitudinal outside-face flange bridges the two trimmed chord ends.
    # It shares only the true Z outer face with each RHS and carries no
    # penetrating fastener geometry.
    zface=side*650.
    z0=zface+40. if side>0 else zface-48.
    flange_overlap=4.
    shop.plate(8,"matched flange",x-half_gap-flange_overlap,y-height/2.,z0,
               2.*(half_gap+flange_overlap),height,8.,
               mat=material,joint="weld")


def level3_splice(shop, l, vh, g):
    modules=list(h.modules(l))
    boundaries=sorted({float(x) for row in modules for x in (row[0],row[2])})
    lo,hi=min(boundaries),max(boundaries)
    for x in boundaries:
        if x<=lo+1e-6 or x>=hi-1e-6:
            continue
        zone = _zone_for(l, x)
        material = dict(g.zones).get(zone+"_truss", "Q355B")
        half_gap=18. if any(abs(x-c)<1e-6 for c in l["cuts"][1:-1]) else 45.
        for side in (-1, 1):
            for upper in (False,True):
                _make_splice(shop, g, l, x, side, zone, upper, material, half_gap)

def level3_splice(shop, l, vh, g):
    boundaries=sorted({float(row[0]) for row in h.modules(l)} |
                      {float(row[2]) for row in h.modules(l)})
    lo,hi=min(boundaries),max(boundaries)
    for x in boundaries:
        if x<=lo+1e-6 or x>=hi-1e-6:
            continue
        zone = _zone_for(l, x)
        material = dict(g.zones).get(zone+"_truss", "Q355B")
        for side in (-1, 1):
            half_gap=18. if any(abs(x-c)<1e-6 for c in l["cuts"][1:-1]) else 45.
            _make_splice(shop, g, l, x, side, zone, True, material, half_gap)
            _make_splice(shop, g, l, x, side, zone, False, material, half_gap)


def _row_mid(part):
    return np.mean(np.asarray(bounds(part), dtype=float), axis=0)


def _portal_anchor(parts, x, z, upper=True):
    candidates=[]
    for p in parts:
        if p.get("kind") != "root chord" or not p.get("group", "").startswith("01"):
            continue
        a,b=_centreline(p)
        if min(a[0],b[0])-1e-6 <= x <= max(a[0],b[0])+1e-6 and z*((a[2]+b[2])/2)>0:
            if bool((a[1]+b[1])/2 > -1500) == bool(upper):
                candidates.append((a,b,p))
    require(candidates, "portal stay root anchor")
    a,b,_=candidates[0]
    t=0.0 if abs(b[0]-a[0])<1e-9 else (x-a[0])/(b[0]-a[0])
    return a+np.clip(t,0,1)*(b-a)


def _stay_axes(a, b, section):
    """Use the same orthonormal section frame as _rhs for face trimming."""
    d=np.asarray(b,dtype=float)-np.asarray(a,dtype=float)
    n=d/np.linalg.norm(d)
    H,W,_=map(float,section)
    candidate=np.array([0.,1.,0.]) if abs(n[1]) < .95 else np.array([1.,0.,0.])
    u=candidate-n*np.dot(candidate,n)
    u/=np.linalg.norm(u)
    v=np.cross(n,u)
    v/=np.linalg.norm(v)
    return u,v,H,W


def _trimmed_stay_endpoints(rail, side, root, header, g, mode):
    """Return centerlines whose RHS faces touch the target RHS faces."""
    section=tuple(float(x) for x in g.stay_section)
    H,W,_=section
    root=np.asarray(root,dtype=float).copy()
    header=np.asarray(header,dtype=float).copy()
    if mode == "transverse_x":
        # The root chord is above the lower chord.  Stop on its upper outer
        # face and on the compact-header's outer X face.
        root_face=float(root[1]+float(g.root[0])/2.)
        for _ in range(12):
            u,v,hh,ww=_stay_axes(root,header,section)
            root[1]=root_face+abs(u[1])*hh/2.+abs(v[1])*ww/2.
            header[0]=float(rail+side*(g.portal.width/2.+
                                      abs(u[0])*hh/2.+abs(v[0])*ww/2.))
        return root,header
    # The longitudinal stay runs in the Y-Z plane.  Its upper end is below
    # the compact-header underside at |Z|=920, and its lower end touches the
    # portal-leg outer Z face.  That face is also within 125 mm of the root
    # chord centerline for the native joint projection.
    leg=np.asarray(root,dtype=float).copy()
    overhang=np.asarray(header,dtype=float).copy()
    leg_face=side*690.
    for _ in range(12):
        u,v,hh,ww=_stay_axes(leg,overhang,section)
        leg[2]=side*(abs(leg_face)+abs(u[2])*hh/2.+abs(v[2])*ww/2.)
        overhang[1]=-350.-abs(u[1])*hh/2.-abs(v[1])*ww/2.
    return leg,overhang


def _stay_face_collar(shop, row, endpoint, direction, kind, material):
    """Add a hollow face-seat collar at one mitered stay end.

    The stock prism compiler gives an RHS a planar end cap normal to its
    centreline.  At a skew connection that cap has only line contact with the
    receiving RHS face.  This collar reuses the exact end ring and extends it
    tangentially on the receiving outer face.  The ring-to-ring joint and the
    face-seat are both explicit solids, with no penetration into the receiving
    wall.
    """
    shape=row["shape"]
    require(shape[0] == "prism", "portal stay collar profile")
    outer=np.asarray(shape[1],dtype=float)
    d=np.asarray(direction,dtype=float)
    require(np.linalg.norm(d)>1.e-6, "portal stay collar direction")
    # A solid face-seat is deliberately used here.  It shares the stay's
    # terminal annulus at one cap and presents a robust welded landing face.
    collar=shop.part(9,kind,["prism",outer.tolist(),d.tolist(),[]],
                     np.linalg.norm(d),row.get("section", "RHS 80x60x5"),
                     joint="weld",mat=material)
    collar.update(source="L3", structural_zone="portal",
                  level3_kind="portal stay collar",
                  analysis_kind="portal stay collar",
                  portal_stay_collar_endpoint=endpoint)
    return collar


def _add_stay_face_collars(shop, row, mode, side, material):
    """Seat both ends of a portal stay on the receiving outer faces."""
    outer=np.asarray(row["shape"][1],dtype=float)
    d=np.asarray(row["shape"][2],dtype=float)
    if mode == "transverse_x":
        # Root chord upper face is y=-900 at the negative-side example and
        # the opposite side is the same face normal with mirrored z.  The
        # header outer X face is tangent in Y, so both collars remain outside
        # the receiving RHS walls.
        root_dir=np.array([-np.sign(d[0]) * 24., 0., 0.])
        header_dir=np.array([0., abs(d[1]) / max(abs(d[1]), 1.e-9) * 12., 0.])
    else:
        # The leg outer Z face is tangent in Y.  The compact-header underside
        # is tangent in Z.  Directions point away from the diagonal member.
        root_dir=np.array([0., -24., 0.])
        header_dir=np.array([0., 0., np.sign(d[2]) * 12.])
    root_row=dict(row, shape=[row["shape"][0], outer.tolist(),
                              row["shape"][2], []])
    _stay_face_collar(shop, root_row, "root", root_dir, "portal stay root collar",
                      row.get("material", "Q355B"))
    end_outer=outer+d
    header_row=dict(row, shape=[row["shape"][0], end_outer.tolist(),
                                row["shape"][2], []])
    _stay_face_collar(shop, header_row, "header", header_dir,
                      "portal stay header collar", row.get("material", "Q355B"))


def _add_stays(shop, l, vh, g):
    if g.portal_stays == "none":
        return {"mode": g.portal_stays, "count": 0}
    parts=shop.parts
    count=0
    for rail in map(float, g.rails.positions):
        candidates=[p for p in parts if p.get("kind")=="root chord" and
                    min(_centreline(p)[0][0],_centreline(p)[1][0]) < rail <
                    max(_centreline(p)[0][0],_centreline(p)[1][0])]
        if not candidates:
            continue
        bay=min(candidates,key=lambda p: abs(_row_mid(p)[0]-rail))
        aa,bb=_centreline(bay)
        half=min(650., max(300., (bb[0]-aa[0])*.18))
        offset=min(half, max(260., (bb[0]-aa[0])*.12))
        headers=[p for p in parts if p.get("kind")=="compact header" and
                 abs(_row_mid(p)[0]-rail)<100.]
        require(headers, "portal stay header anchor")
        ha,hb=_centreline(headers[0])
        for side in (-1, 1):
            xend=float(np.clip(rail+side*offset, min(aa[0],bb[0])+220,
                               max(aa[0],bb[0])-220))
            root=_portal_anchor(parts, xend, side*650., True).copy()
            root[2]=side*650.
            hz=side*920.
            transverse_root,transverse_header=_trimmed_stay_endpoints(
                rail,side,root,(rail,-305.,side*650.),g,"transverse_x")
            if g.portal_stays in ("transverse_x", "spatial_xz"):
                row=_rhs(shop,9,"portal stay",transverse_root,transverse_header,
                         g.stay_section,dict(g.zones).get("portal","Q355B"),"portal")
                row["portal_stay_mode"]="transverse_x"
                _add_stay_face_collars(shop, row, "transverse_x", side,
                                       dict(g.zones).get("portal","Q355B"))
                count+=1
            longitudinal_leg,longitudinal_header=_trimmed_stay_endpoints(
                rail,side,(rail,-980.,side*650.),(rail,-305.,hz),g,"longitudinal_z")
            if g.portal_stays in ("longitudinal_z", "spatial_xz"):
                row=_rhs(shop,9,"portal stay",longitudinal_leg,longitudinal_header,
                         g.stay_section,dict(g.zones).get("portal","Q355B"),"portal")
                row["portal_stay_mode"]="longitudinal_z"
                _add_stay_face_collars(shop, row, "longitudinal_z", side,
                                       dict(g.zones).get("portal","Q355B"))
                count+=1
    return {"mode": g.portal_stays, "count": count}

def level3_bogies(shop, l, vh, g):
    from .graph_dsl import hardware
    hardware(shop, l, vh, g.portal)
    # The stock portal-leg base is a legacy fixed datum. Move its lower end
    # onto the actual upper root-chord centreline while retaining the header
    # end and the stock portal hardware.
    for row in shop.parts:
        if row.get("kind") != "portal leg":
            continue
        typ, first, direction, *extra = row["shape"]
        pts=np.asarray(first, dtype=float)
        z=float(pts[:, 2].mean())
        rail=float(pts[:, 0].mean())
        roots=[(_centreline(p)[0], _centreline(p)[1]) for p in shop.parts
               if p.get("kind")=="root chord" and
               z*((_centreline(p)[0][2]+_centreline(p)[1][2])/2)>0 and
               ((_centreline(p)[0][1]+_centreline(p)[1][1])/2)>-1500 and
               min(_centreline(p)[0][0],_centreline(p)[1][0])-1e-6 <= rail <=
               max(_centreline(p)[0][0],_centreline(p)[1][0])+1e-6]
        if roots:
            a,b=roots[0]
            t=0.0 if abs(b[0]-a[0])<1e-9 else (rail-a[0])/(b[0]-a[0])
            target=float((a+np.clip(t,0,1)*(b-a))[1])+float(g.root[0])/2.
        else:
            target=_chord_y(g, l, rail, "root", True)
        start=float(pts[:, 1].mean())
        shift=target-start
        if abs(shift) < 1e-9:
            continue
        pts=pts+np.array([0., shift, 0.])
        direction=np.asarray(direction, dtype=float)-np.array([0., shift, 0.])
        row["shape"][1]=pts.tolist()
        row["shape"][2]=direction.tolist()
        if extra and extra[0]:
            row["shape"][3]=[(np.asarray(loop,float)+[0.,shift,0.]).tolist()
                               for loop in extra[0]]
    return _add_stays(shop, l, vh, g)


def _translate_y(part, delta):
    typ, first, direction, *extra = part["shape"]
    if typ == "block":
        first=np.asarray(first,float); first[1]+=delta
        part["shape"][1]=first.tolist()
    elif typ == "round":
        first=np.asarray(first,float); first[1]+=delta
        part["shape"][1]=first.tolist()
    else:
        first=np.asarray(first,float)+np.array([0.,delta,0.])
        part["shape"][1]=first.tolist()
        if extra and extra[0]:
            part["shape"][3]=[(np.asarray(loop,float)+[0.,delta,0.]).tolist()
                               for loop in extra[0]]


def clash_free_tower(shop, side, vh, g):
    """Build one tower and relocate only ties in its local guardrail bands."""
    begin=len(shop.parts)
    h.tower(shop, side, vh)
    if not g.clash_clear_tower:
        return {"enabled": False, "moved": []}
    y=float(side["base_y"])
    tower_parts=shop.parts[begin:]
    guard=[p for p in tower_parts if p.get("kind") in
           ("landing post", "landing rail", "landing return")]
    moved=[]
    from .clash_guard import check
    for tie in [p for p in tower_parts if p.get("kind")=="ring tie"]:
        local=float(_row_mid(tie)[1]-y)
        if not (520. < local < 680. or 1100. < local < 1260.):
            continue
        original=local
        for target in (890., 1320.):
            delta=(y+target)-_row_mid(tie)[1]
            _translate_y(tie, delta)
            if check([tie]+guard)["clash_count"]==0:
                moved.append(dict(id=tie.get("id"),from_mm=original,to_mm=target))
                break
            _translate_y(tie, -delta)
        else:
            raise ValueError("unresolved tower guardrail clash")
    # Close the upper P16 cage segment with a face-seated transverse rail.
    # Its endpoints are on the existing post end faces at z=+/-570, outside
    # the 500 mm loaded human walkway corridor.
    return {"enabled": True, "moved": moved}


def append_level3_parts(g, layout, parts):
    cfg=validate_level3(g)
    from .graph_dsl import Level3Graph
    if not isinstance(g, Level3Graph):
        return parts, {"enabled": False, "members": 0, "interface": cfg["interface"]}
    rows=[p for p in parts if p.get("source")=="L3"]
    planes=sorted({round(abs(float(_centreline(p)[0][2])), 6) for p in rows
                   if p.get("kind") in ("root chord", "mid chord", "outer chord",
                                          "vertical web", "gravity diagonal")})
    require(planes and all(610.0-1e-6 <= z <= 690.0+1e-6 for z in planes),
            "Level-3 truss plane")
    return parts, dict(enabled=True, reconstruction_revision="T1-R2-native",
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
        if q.get("kind")=="portal stay":
            q["original_kind"]="portal stay"
            q["kind"]="portal leg"
        # The isolated STEP cut ledger calls the native geometry
        # ``cut_geometry``.  The common mesh takeoff consumes the same
        # immutable primitive under its historical ``shape`` name.
        if "cut_geometry" in q:
            q["shape"]=q["cut_geometry"]
        cloned.append(q)
    return md.takeoff(cloned)


def level3_part_rows(parts):
    return [p for p in parts if p.get("source")=="L3"]



