"""Shared takeoff and external load vectors. N, mm, s, tonne in the solver."""
from __future__ import annotations

import math
from collections import defaultdict
from functools import lru_cache

from ._physics import G, WIND_CX, WHEEL_KG
from .normative_hierarchy import KnowledgeBase
from .skeleton_model import Json, StructureSkeleton, P16

LABELS = ("自重", "跨中及不利侧 P16", "对称满载", "横向偏载", "端点纯活载",
          "制动惯性", "走道局部踏载", "正向工作风", "反向工作风", "工作风、横坡与偏载", "驻车风暴")
BRAKE = .30  # m/s², study assumption
WHEEL_FACTOR = {4: 1.10, 6: 1.15, 8: 1.20}  # increasing allowance for unequal distribution


@lru_cache(maxsize=1)
def knowledge() -> KnowledgeBase:
    return KnowledgeBase.load()


@lru_cache(maxsize=256)
def section(b, h, t):
    area = b*h-(b-2*t)*(h-2*t)
    ix = (b*h**3-(b-2*t)*(h-2*t)**3)/12
    iy = (h*b**3-(h-2*t)*(b-2*t)**3)/12
    return area, ix, iy, math.sqrt(min(ix, iy)/area)


def added_mass(sk: StructureSkeleton):
    """Bogie and trim masses. Preserve total weight and x moment by interpolation."""
    extra = defaultdict(float)
    for p in sk.supports:
        extra[p.node_id] += sk.design["wheel_count"]*WHEEL_KG/4
    ballast = sk.counterweight
    if ballast["mass_kg"]:
        x = ballast["x_mm"]
        for p in sk.plates:
            a, b, c, d = p.bearing_node_ids
            x0, x1 = sk.node(a).x_mm, sk.node(d).x_mm
            if x0 <= x <= x1:
                u = (x-x0)/(x1-x0)
                for i, w in ((a, 1-u), (b, 1-u), (c, u), (d, u)):
                    if w > 0:
                        extra[i] += ballast["mass_kg"]*w/2
                break
        else:
            raise ValueError("ballast is not on the deck")
    return dict(extra)


def inventory(sk: StructureSkeleton) -> Json:
    mats = knowledge().materials
    masses, groups, nodal = defaultdict(float), defaultdict(float), defaultdict(float)
    winds = defaultdict(float)

    def add(code, group, volume, corners):
        kg = volume*mats[code]["densityKgPerM3"]*1.e-9
        groups[group] += kg
        masses[code] += kg
        for node in corners:
            nodal[node] += kg/len(corners)

    for m in sk.members:
        length = sk.length(m)
        add(m.material, m.group, section(*m.tube)[0]*length, (m.ni, m.nj))
        # Tributary frontal area. Account for a second partially shielded plane.
        if m.group not in ("transverse_tie",):
            projected = math.hypot(sk.node(m.ni).x_mm-sk.node(m.nj).x_mm,
                                   sk.node(m.ni).y_mm-sk.node(m.nj).y_mm)
            for j in (m.ni, m.nj):
                winds[j] += .65*projected*m.section_h_mm/2.e6
    plate_zones = defaultdict(float)
    dx_kg_mm = dy_kg_mm = 0.
    for p in sk.plates:
        a, b, c, d = p.corner_node_ids
        length = math.dist(sk.node(a).xyz, sk.node(d).xyz)
        volume = length*math.dist(sk.node(a).xyz,sk.node(b).xyz)*p.thickness_mm
        add(p.material, "plate", volume, p.corner_node_ids)
        kg = volume*mats[p.material]["densityKgPerM3"]*1.e-9
        plate_zones[p.zone] += kg
        # Reference nodes are on SHELL181 TOP. Its centroid and the CAD
        # extrusion both lie half a thickness below that face, normal to it.
        delta = kg*p.thickness_mm/(2*length)
        dx_kg_mm += delta*(sk.node(d).y_mm-sk.node(a).y_mm)
        dy_kg_mm -= delta*(sk.node(d).x_mm-sk.node(a).x_mm)
    for i, mass in added_mass(sk).items():
        nodal[i] += mass
    weight = sum(nodal.values())
    x, y, z = (math.fsum(getattr(sk.node(i), axis)*m for i, m in nodal.items())/weight
               for axis in ("x_mm", "y_mm", "z_mm"))
    x += dx_kg_mm/weight
    y += dy_kg_mm/weight
    area = sum(winds.values())
    cp = sum(sk.node(i).y_mm*f for i, f in winds.items())/area
    return dict(mass_kg=weight, structural_kg=sum(masses.values()), by_group_kg=dict(groups),
                plate_first_moment_offset_kg_mm=[dx_kg_mm,dy_kg_mm,0.],
                plate_by_zone_kg=dict(plate_zones), material_kg=dict(masses), cg_mm=[x, y, z], wind_area_m2=area, wind_centre_y_mm=cp,
                fabrication_rmb=sum(kg*mats[g]["unitPriceRmbPerTonne"]*mats[g]["fabricationMultiplier"]
                                    for g, kg in masses.items())/1000,
                wind_nodal_m2=dict(winds), nodal_kg=dict(nodal), engineering_release=False)


def resultant(points, forces):
    result = [0.]*6
    for i, (u, v, w) in forces.items():
        x, y, z = points[i]
        for j, f in enumerate((u, v, w, y*w-z*v, z*u-x*w, x*v-y*u)):
            result[j] += f
    return result


def load_book(sk: StructureSkeleton, data: Json, coords: dict, end_point: int | None, patch: list[int],
              *, lc10_floor_pct=0.):
    """Build all signed applied forces independently of APDL result extraction."""
    inv = inventory(sk)
    locks, limit = data["hard_locks"], data["hard_locks"]["limits"]
    payload = 1000.*locks["rated_payload_kn"]
    layout = sk.layout
    side = "right" if layout["right_arm_mm"] >= layout["left_arm_mm"] else "left"
    sign = 1 if side == "right" else -1
    tip, mid = layout[side+"_tip"], layout["mid_nodes"]
    roof = next(p.bearing_node_ids for p in sk.plates if p.zone=="p16_"+side)
    # A transverse (+x) force below the rail gives a positive Mz. Choose
    # the adverse wind/gradient separately using their signed heights.
    adverse = sign if inv["wind_centre_y_mm"] >= 0 else -sign
    slope = math.atan(abs(data["crossfall_pct"])/100)
    cases = []
    for k, title in enumerate(LABELS, 1):
        loads = defaultdict(lambda: [0., 0., 0.])
        live = defaultdict(float)
        def share(keys, fraction, bias=.5):
            live[keys[0]] += payload*fraction*(1-bias)
            live[keys[1]] += payload*fraction*bias
        if k in (2, 8, 9, 10):
            share(mid, .5)
            # Half of the service load tributary to the four P16 bearings,
            # with the same gravity path for both directions of working wind.
            # LC5 remains the independent point test on the ramp end rib.
            share(roof[:2], .25)
            share(roof[2:], .25)
        elif k in (3, 4, 6):
            for name, f in (("left_tip", .25), ("right_tip", .25), ("mid_nodes", .5)):
                share(layout[name], f, .8 if k == 4 else .5)
        elif k == 5:
            if end_point is None:  # statically condense the rib midpoint to its ends
                share(tip, .5)
            else:
                live[end_point] += payload*.5
        elif k == 7:
            for i in patch:
                live[i] += limit["point_load_min_kn"]*1000/len(patch)
        theta = max(slope,math.atan(lc10_floor_pct/100)) if k==10 else (slope if k==11 else 0.)
        gravity = 0. if k == 5 else G
        accel = [-sign*gravity*math.sin(theta), -gravity*math.cos(theta), -BRAKE*1.5 if k == 6 else 0.]
        for i, force in live.items():
            for j, f in enumerate(accel if k != 5 else (0., -G, 0.)):
                loads[i][j] += force*f/G
        direction = {8: 1, 9: -1, 10: adverse, 11: adverse}.get(k, 0)
        q = limit["park_wind_pa" if k == 11 else "work_wind_pa"] if direction else 0.
        if q:
            for i, area in inv["wind_nodal_m2"].items():
                loads[i][0] += direction*q*WIND_CX*area
        nodal = {i: list(v) for i, v in loads.items()}
        for i, mass in inv["nodal_kg"].items():
            for j, force in enumerate(accel):
                loads[i][j] += mass*force
        dx,dy,_ = inv["plate_first_moment_offset_kg_mm"]
        ax,ay,az = accel
        offset = [dy*az,-dx*az,dx*ay-dy*ax]
        applied = resultant(coords,loads)
        applied[3:] = [m+dm for m,dm in zip(applied[3:],offset,strict=True)]
        cases.append(dict(case=f"LC{k}", title=title, live_n=sum(live.values()), slope_rad=theta,
                          wind_x_n=direction*q*WIND_CX*inv["wind_area_m2"], load_side=side,
                          acel_mm_s2=[-1000*a for a in accel], forces=nodal,
                          plate_offset_nmm=offset,applied=applied))
    return cases
