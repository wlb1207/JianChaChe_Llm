"""Step 2B mechanical case sheets. Only authenticated v180 binaries earn FE badges."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from ._physics import G, WIND_CX, legacy_module
from ._step2b_fem import VerifiedBatch, solve_or_replay
from ._step2b_frame import screen_frame
from ._step2b_loads import BRAKE, WHEEL_FACTOR, inventory, knowledge, section
from .contract_and_negotiation import DesignContract
from .skeleton_model import (GROUPS, GROUP_NAMES, WEB_GROUPS, Json, StructureSkeleton, digest,
                             validate_skeleton_geometry)

DIRECT, GP, VERIFIED = "NORM_DIRECT", "CALIBRATED_SURROGATE", "ANSYS_VERIFIED"


def column_stability_phi(slenderness: float, elastic_mpa: float, yield_mpa: float,
                         curve: str = "c") -> float:
    """GB 50017 D.0.5 class c or GB 50429 5.1.2 aluminium a/b.

    Rationalized small root. No artificial 0.10 floor at large slenderness.
    """
    if (not all(math.isfinite(v) for v in (slenderness, elastic_mpa, yield_mpa)) or
            min(elastic_mpa, yield_mpa) <= 0 or slenderness < 0 or curve not in ("a","b","c")):
        raise ValueError("invalid column data")
    x = slenderness/math.pi*math.sqrt(yield_mpa/elastic_mpa)
    if curve == "c":
        if x <= .215:
            return 1-.73*x*x
        a2, a3 = (.906,.595) if x <= 1.05 else (1.216,.302)
        s = a2+a3*x+x*x
    else:
        alpha, x0 = (.20,.15) if curve == "a" else (.32,0.)
        if x <= x0:
            return 1.
        s = 1+alpha*(x-x0)+x*x
    return min(1., 2/(s+math.sqrt(max(0., s*s-4*x*x))))


def _curve(grade):
    return "c" if grade.startswith("Q") else ("b" if grade.startswith(("50","30")) else "a")


def _allow(code, combo, limits):
    material = knowledge().materials[code]
    return min(material["allowableCombo"+combo+"Mpa"],
               material["weldedHazStrengthMpa"]/dict(A=1.48,B=1.34,C=1.22)[combo],
               limits.get("allowable_stress_mpa", math.inf))


def _stability(sk):
    # Lateral floor ribs do not reduce the truss panel length in this check.
    stations = sorted({sk.node(m.ni).x_mm for m in sk.members if m.group == "lower_chord"} |
                      {sk.node(m.nj).x_mm for m in sk.members if m.group == "lower_chord"})
    lengths = [sk.length(m) for m in sk.members if m.group == "lower_chord" and
               sk.node(m.ni).z_mm < 0]
    panel = {min(sk.node(m.ni).x_mm, sk.node(m.nj).x_mm): sk.length(m) for m in sk.members
             if m.group == "lower_chord"}
    if len(lengths) != len(stations)-1:
        raise ValueError("invalid truss stations")
    output = []
    mats = knowledge().materials
    for m in sk.members:
        a, _, _, r = section(*m.tube)
        length = sk.length(m)
        if m.group == "upper_chord":
            x = (sk.node(m.ni).x_mm+sk.node(m.nj).x_mm)/2
            length = panel[max(v for v in stations if v < x)]
        if m.group == "vertical_web":
            length = max(length, sk.design["depth_mm"])
        if m.group == "x_brace":
            length *= 2  # no independent out-of-plane restraint at an X crossing
        mu = .9 if m.group.endswith("_chord") else .8 if m.group in WEB_GROUPS else 1.
        mat = mats[m.material]
        curve = _curve(m.material)
        slenderness = mu*length/r
        phi = column_stability_phi(slenderness, mat["elasticModulusMpa"], mat["yieldStrengthMpa"], curve)
        output.append(dict(member_id=m.id, effective_length_mm=mu*length, area_mm2=a,
                           slenderness=slenderness, phi=phi, curve=curve, material=m.material))
    return output


def _joint_geometry(sk):
    """Identify actual chord-branch incidences, with the actual direction cosines."""
    joints = defaultdict(list)
    for m in sk.members:
        if m.group in WEB_GROUPS or m.group.endswith("_chord"):
            joints[m.ni].append(m)
            joints[m.nj].append(m)
    mats = knowledge().materials
    rows = []
    for node, ends in joints.items():
        braces = [m for m in ends if m.group in WEB_GROUPS]
        chords = [m for m in ends if m.group.endswith("_chord")]
        if not chords or not braces:
            continue
        def unit(m):
            a = sk.node(m.nj if m.ni == node else m.ni).xyz
            return [(v-w)/sk.length(m) for v,w in zip(a,sk.node(node).xyz)]
        for web in braces:
            chord = chords[0]
            b,h,t = chord.tube
            bi,hi,ti = web.tube
            beta, gamma = bi/b, b/(2*t)
            cos = max(abs(sum(x*y for x,y in zip(unit(web),unit(c)))) for c in chords)
            sin = math.sqrt(max(0., 1-min(cos,1.)**2))
            angle = math.degrees(math.asin(sin))
            multi = len(braces)>1
            eps, epsi = [math.sqrt(235/mats[m.material]["yieldStrengthMpa"]) for m in (chord,web)]
            req = max(.35,.1+.01*b/t) if multi else .25
            checks = [
                ("CHORD_THINNER_THAN_WEB", ti, t), ("BRANCH_TOO_WIDE", max(bi/b,hi/h),1.),
                ("BETA_BELOW_LIMIT", req, beta), ("CHORD_SLENDER_FACE", max(b,h)/t, min(35.,40*eps)),
                ("WEB_SLENDER_FACE", max(bi,hi)/ti,min(35.,37*epsi,40*epsi)),
                ("WEB_ASPECT", max(hi/bi,bi/hi),2.), ("JOINT_ACUTE",30.,angle),
            ]
            violations = [{"code": flag, "actual": actual, "limit": limit, "gap": actual-limit}
                          for flag, actual, limit in checks if actual > limit+1.e-7]
            if not chord.material.startswith("Q") or not web.material.startswith("Q"):
                violations.append(dict(code="NON_STEEL_DIRECT_JOINT_REVIEW", actual=1, limit=0, gap=1))
            rows.append(dict(node=node, chord=chord, web=web, chords=[m.id-1 for m in chords],
                             beta=beta, gamma=gamma, sin=max(sin,1.e-6), theta_deg=angle, multi=multi,
                             violations=violations))
    if not rows:
        raise ValueError("no tube joint incidences")
    return rows


def _joint_audit(sk, compression, branch_force, limits):
    """GB 50017 13.4.2 axial idealization. Check both face and punch modes.

    Multi-branch nodes are screened as gap K/N; the centreline does not
    certify an actual fabrication gap, overlap, weld size or inspection grade.
    """
    rows = _joint_geometry(sk)
    results, errors = [], []
    for j in rows:
        chord, web = j["chord"], j["web"]
        b,h,t = chord.tube
        bi,hi,ti = web.tube
        beta, gamma, sin = j["beta"],j["gamma"],j["sin"]
        f, fi = _allow(chord.material,"A",limits), _allow(web.material,"A",limits)
        fv = f/math.sqrt(3)
        sigma = max(compression[i] for i in j["chords"])/section(b,h,t)[0]
        psi = max(0.,1-.25*sigma/(beta*f))
        be = min(bi,10*t/b*t*knowledge().materials[chord.material]["yieldStrengthMpa"]/
                 (ti*knowledge().materials[web.material]["yieldStrengthMpa"])*bi)
        bepa = min(bi,10*t/b*bi)
        if j["multi"]:
            face = 8*beta*math.sqrt(gamma)*t*t*f*psi/sin
            punch = 2*(hi/sin+(bi+bepa)/2)*t*fv/sin
            effective = 2*(hi-2*ti+(bi+be)/2)*ti*fi
            # Lower bound on (2h + alpha*b)t independent of the unknown gap.
            shear = 2*h*t*fv/sin
            check_punch = beta <= 1-2*t/b
        else:
            c = math.sqrt(1-min(.85,beta))
            face = 1.8*(hi/(b*c*sin)+2)*t*t*f*psi/(c*sin)
            if beta > .85:
                mat = knowledge().materials[chord.material]
                phi = column_stability_phi(1.73*(h/t-2)/math.sqrt(sin), mat["elasticModulusMpa"],
                                           mat["yieldStrengthMpa"], _curve(chord.material))
                side = (2*hi/sin+10*t)*t*.8*phi*f*psi/sin
                face += (side-face)*min(1.,(beta-.85)/.15)
            punch = 2*(hi/sin+bepa)*t*fv/sin
            check_punch = .85 <= beta <= 1-2*t/b
            effective = 2*(hi-2*ti+be)*ti*fi if beta > .85 else section(*web.tube)[0]*fi
            shear = 2*h*t*fv/sin
        force = float(branch_force[web.id-1])
        ratios = {"face_plastification": force/max(face,1.e-8), "punching": force/punch,
                  "branch_effective": force/max(effective,1.e-8), "chord_shear": force/shear}
        results.append(dict(node_id=j["node"], chord_id=chord.id, web_id=web.id,
                            chord_group=chord.group, web_group=web.group, beta=beta, gamma=gamma,
                            theta_deg=j["theta_deg"], axial_envelope_n=force,
                            idealization="K/N gap" if j["multi"] else "T/Y", psi_n=float(psi),
                            punching_in_clause_range=check_punch, face_capacity_n=float(face),
                            punching_capacity_n=punch, utilization={k:float(v) for k,v in ratios.items()},
                            eta=float(max(ratios.values()))))
        errors.extend({**v,"node_id":j["node"],"member_id":web.id} for v in j["violations"])
    worst = max(results,key=lambda r:r["eta"])
    return dict(checked=len(results),unique_nodes=len({r["node_id"] for r in results}),
                eta=worst["eta"], governing=worst, violations=errors,
                beta_range=[min(r["beta"] for r in results),max(r["beta"] for r in results)],
                gamma_range=[min(r["gamma"] for r in results),max(r["gamma"] for r in results)],
                peak_by_mode={k:max(r["utilization"][k] for r in results) for k in worst["utilization"]},
                fabrication_verified=False, source_ids=[knowledge().get(k).SourceId for k in ("GB50017-09","GB50661-03")])


def _wpf_reference(sk, data, inv, lc2):
    """Numeric port of WholeVehicleSafetyAuditService.Evaluate for a valid tube.

    Keep its 25% tip model, four-wheel assumption, fixed wind area, nominal
    stress proxy and phi floor separate from the 3-D acceptance quantities.
    """
    locks = data["hard_locks"]
    gauge = locks["rail_gauge_mm"]/1000
    arm = max(sk.layout["left_arm_mm"],sk.layout["right_arm_mm"])/1000
    gauge = gauge if gauge>1. else 4.20
    arm = arm if arm>1. else 7.35
    suspended = inv["structural_kg"] if inv["structural_kg"]>100 else 5587.65
    vehicle = data["actual_self_mass_kg"] or inv["mass_kg"]
    if vehicle <= suspended:
        vehicle = suspended+498.8
    gs, gv = suspended*G/1000, vehicle*G/1000
    q = locks["rated_payload_kn"]
    mid, tip = q/2, q/4
    pressure = locks["limits"]["work_wind_pa"]
    wind = (pressure if pressure>10 else 125.)*1.30*18.38/1000
    symmetric = (gv+q)/2
    heavy = (gv+mid)/2+tip*(gauge+arm)/gauge
    light = (gv+mid)/2-tip*arm/gauge
    stabilizing = gv*gauge/2
    m1, m2 = 1.5*tip*arm, 1.3*tip*arm+wind*2.60
    k1, k2 = (stabilizing/m if m>.01 else 99. for m in (m1,m2))
    brake = max(0.,1.1*wind-.006*(gv+q))
    adhesion = .14*.5*gv
    grade = sk.design["materials"]["lower_chord"]
    mat = knowledge().materials[grade]
    fy = mat["yieldStrengthMpa"]
    if not grade.startswith("Q") and mat["weldedHazStrengthMpa"]>30:
        fy = mat["weldedHazStrengthMpa"]
    def original_column(group,tube,length,force,scale):
        area,_,_,r = section(*tube)
        slenderness = length/max(5.,r)
        phi = max(.1,column_stability_phi(slenderness,max(40000.,mat["elasticModulusMpa"]),
                                           max(60.,fy),_curve(grade)))
        equivalent = force*1000/area
        nominal = max(equivalent,scale*lc2.get(group,{}).get("peak_stress_mpa",0.))
        eta = nominal/max(10.,phi*mat["allowableComboBMpa"])
        return dict(slenderness=slenderness,phi=phi,eq_axial_mpa=equivalent,
                    nominal_compression_mpa=nominal,buckling_eta_pct=100*eta)
    tubes = sk.design["sections"]
    chord = original_column("lower_chord",tubes["lower_chord"],1050.,(.35*gs*arm/2+tip*arm)/(2*1.6),.65)
    web = original_column("diag_web",(50,50,tubes["diag_web"][2]),1160.,(.35*gs+tip)/(2*.70710678),.55)
    stable = max(chord["buckling_eta_pct"],web["buckling_eta_pct"])<=100.
    return dict(suspended_mass_kg=suspended,vehicle_mass_kg=vehicle,work_wind_kn=wind,
                sym_rail_kn=symmetric,sym_wheel_kn=symmetric/2,heavy_rail_kn=heavy,heavy_wheel_kn=heavy/2,
                light_rail_kn=light,anti_lift_passed=light>.5,m_stab_knm=stabilizing,
                m1_knm=m1,m2_knm=m2,k1=k1,k2=k2,overturning_passed=min(k1,k2)>1,
                required_brake_kn=brake,adhesion_kn=adhesion,anti_slip_passed=brake<=adhesion,
                lower_chord=chord,diag_web=web,buckling_passed=stable,
                overall_hard_passed=light>.5 and min(k1,k2)>1 and stable,
                scope="WholeVehicleSafetyAuditService.Evaluate comparison only",engineering_release=False)


def _rail_envelope(sk, data, inv, metrics):
    locks, layout = data["hard_locks"], sk.layout
    limits = locks["limits"]
    wheels = sk.design["wheel_count"]
    gauge = locks["rail_gauge_mm"]/1000
    half = gauge/2
    q = locks["rated_payload_kn"]
    actual = data["actual_self_mass_kg"] or inv["mass_kg"]
    m_min = min(actual, inv["mass_kg"])
    m_max = max(actual, inv["mass_kg"], metrics.get("mass_upper_kg",0))
    low, high = m_min*G/1000, m_max*G/1000
    cg = inv["cg_mm"][0]/1000
    slope = max(abs(data["crossfall_pct"])/100,metrics.get("lc10_gradient",0.))
    work,park = (inv["wind_area_m2"]*WIND_CX*limits[c+"_wind_pa"]/1000 for c in ("work","park"))
    # Use the project's 2.6 m wind lever as a lower bound. The applied FE
    # pressure is instead distributed by member projected area.
    hw = max(2.6,abs(inv["wind_centre_y_mm"])/1000)
    hg = max(abs(inv["cg_mm"][1])/1000,2.)
    loads = []
    for sign, side in ((-1,"left"), (1,"right")):
        # Conservative end of the four-post P16, beyond the ramp-end rib.
        platform = next(p for p in sk.plates if p.zone=="p16_"+side)
        arm = max(sign*sk.node(n).x_mm for n in platform.corner_node_ids)/1000-half
        dead_resist = low*(half-sign*cg)
        end = q*.5
        live_m = end*arm
        stab = dead_resist+end*half
        tilt = (low+q)*slope*hg
        inertia = (low+q)*BRAKE/G*hg
        m1, m2, m3 = 1.5*live_m, 1.3*live_m+work*hw+tilt+inertia, 1.2*park*hw+low*slope*hg
        k1, k2, k3 = stab/m1, stab/m2, dead_resist/m3
        kq = min(stab/(live_m+work*hw+tilt+inertia),dead_resist/(park*hw+low*slope*hg))
        rows = []
        for dead in sorted({low,high}):
            for mode, live, shift in (
                ("work", q, end*(half+arm)+work*hw+(dead+q)*slope*hg),
                ("park", 0., park*hw+dead*slope*hg),
                ("braking",q,abs(layout["left_arm_mm"]-layout["right_arm_mm"])*q/4000)):
                bias = (dead*sign*cg+shift)/gauge
                heavy = (dead+live)/2+bias
                light = (dead+live)-heavy
                # Roll moment at the two bogies, converted to equivalent rail load.
                transfer = (dead+q)*1.5*BRAKE/G*hg/(abs(sk.supports[0].z_mm)/500) if mode=="braking" else 0.
                rows.append(dict(case=mode, heavy_kn=heavy, light_kn=light,
                                 wheel_kn=WHEEL_FACTOR[wheels]*(heavy+transfer)/(wheels/2)))
        loads.append(dict(side=side, end_lever_m=arm, restoring_knm=stab, dead_restoring_knm=dead_resist, kq=kq,
                          m1_knm=m1,m2_knm=m2,m3_knm=m3,k1=k1,k2=k2,k3=k3,
                          factored_reserve_knm=min(stab-m1,stab-m2,dead_resist-m3),
                          r_min_kn=min(r["light_kn"] for r in rows),
                          r_max_kn=max(r["heavy_kn"] for r in rows),
                          wheel_kn=max(r["wheel_kn"] for r in rows), rail_cases=rows))
    r_min = min(c["r_min_kn"] for c in loads)
    max_wheel = max(c["wheel_kn"] for c in loads)
    if "min_rail_kn" in metrics:
        r_min = min(r_min, metrics["min_rail_kn"])
    if "max_bogie_kn" in metrics:
        max_wheel = max(max_wheel, metrics["max_bogie_kn"]*4*WHEEL_FACTOR[wheels]/wheels)
    # Along-track check does not equate transverse bridge crossfall to long grade.
    brake = max(0.,1.1*work+(high+q)*BRAKE/G-.006*(high+q))
    # In single-rail drive the driven side can also be the unloaded side.
    # Credit no payload adhesion, even when it would raise both normals.
    light_work = min(row["light_kn"] for side in loads for row in side["rail_cases"] if row["case"]!="park")
    light_work = min(light_work,metrics.get("min_work_rail_kn",math.inf))
    normal = low if sk.design["dual_drive"] else max(0.,min(.5*low,light_work))
    cap = .14*normal
    light_park = min(row["light_kn"] for side in loads for row in side["rail_cases"] if row["case"]=="park")
    park_normal = low if sk.design["dual_drive"] else max(0.,min(.5*low,light_park))
    storm_clamp = max(0.,1.1*park-.14*park_normal)
    worst = min(loads, key=lambda r:r["kq"])
    return dict(kq=worst["kq"], governing_side=worst["side"], sides=loads,
                kq_case1=min(c["k1"] for c in loads), kq_case2=min(c["k2"] for c in loads),
                kq_park=min(c["k3"] for c in loads), factored_reserve_knm=min(c["factored_reserve_knm"] for c in loads),
                r_min_kn=r_min, anti_lift_passed=r_min>0, wheel_max_kn=max_wheel,
                wheel_limit_kn=limits.get("wheel_limit_kn"), wheel_count=wheels,
                wheel_factor=WHEEL_FACTOR[wheels], symmetric_rail_kn=(high+q)/2,
                symmetric_wheel_kn=(high+q)/wheels, heavy_rail_kn=max(c["r_max_kn"] for c in loads),
                required_brake_kn=brake,adhesion_kn=cap,anti_slip_passed=brake<=cap,
                driven_normal_kn=normal,min_work_rail_kn=light_work,park_adhesion_kn=.14*park_normal,
                required_park_clamp_kn=storm_clamp, work_wind_kn=work, park_wind_kn=park,
                mass_min_kg=m_min, mass_max_kg=m_max, wind_arm_m=hw, checked_crossfall_pct=slope*100,
                original_split_reference=_wpf_reference(sk,data,inv,metrics["lc2_groups"]))


def _approach(sk,raw):
    """Component-wise normal displacement bound in the bridge cross-section.

    Z is tangent to the extruded bridge. Use the maximum signed approach
    at both ends of every upper chord / tower member for each separating
    plane. Keep the old isotropic sphere estimate visible for comparison.
    """
    env = sk.bridge_section_envelope
    pts = [v for c in env["contours"]+env["obstacles"] for v in c["vertices"]]
    half = env["rail_gauge_mm"]/2
    a = math.radians(sk.design["angle_deg"])
    flat = sk.layout["upper_y_mm"]
    radius = sk.design["sections"]["upper_chord"][1]/2
    zones = []
    def record(key,static,ids,nx,ny):
        indices = np.asarray(sorted(set(ids)),dtype=int)-1
        disp = np.array([r["displacement"][indices,:2] for r in raw.values()])
        normal = disp@np.array([nx,ny])
        i,j = np.unravel_index(normal.argmax(),normal.shape)
        move = max(0.,float(normal[i,j]))
        zones.append(dict(zone=key,initial_mm=static,normal_xy=[nx,ny],max_approach_mm=move,
                          closest_mm=static-move,governing_case=list(raw)[i],node=int(indices[j]+1)))
    chord = [m for m in sk.members if m.group=="upper_chord"]
    record("mid",min(y-flat for _,y in pts)-radius,
           [n for m in chord if m.zone=="mid" for n in (m.ni,m.nj)],0.,1.)
    for side,sgn in (("left",-1),("right",1)):
        arm = [n for m in chord if m.zone==side for n in (m.ni,m.nj)]
        record("shoulder_"+side,min(y-flat for _,y in pts)-radius,
               [n for n in arm if abs(sk.node(n).x_mm)<=half+sk.layout["shoulder_mm"]+.001],0.,1.)
        gap = min((y-flat)*math.cos(a)-(sgn*x-half-sk.layout["shoulder_mm"])*math.sin(a) for x,y in pts)
        record("arm_"+side,gap-radius,arm,-sgn*math.sin(a),math.cos(a))
        edge = half+sk.layout[side+"_arm_mm"]-sk.design["sections"]["tower"][1]/2
        record("tower_"+side,edge-max(sgn*x for x,y in pts),
               [n.id for n in sk.nodes if sgn*n.x_mm>=edge],-sgn,0.)
    return dict(method="signed_XY_support_planes",zones=zones,clearance_mm=min(z["closest_mm"] for z in zones),
                measured_peak_mm=max(r["metrics"]["max_usum_mm"] for r in raw.values()),engineering_release=False)


def _summary(sk, raw, model, limits):
    """Envelope every element of each member before group maxima, including ties."""
    stability = _stability(sk)
    m = len(sk.members)
    parent = np.array([v.id-1 for v,_,_ in model.beams]) if model else np.arange(m)
    part = np.array([p.id-1 for p,*_ in model.shells]) if model else np.arange(len(sk.plates))
    groups = np.array([v.group for v in sk.members]+["plate"]*len(sk.plates))
    link = np.r_[parent,part+m]
    indices = {k:np.flatnonzero(groups==k) for k in (*GROUPS,"plate") if k in groups}
    zone = [v.zone for v in sk.members]+[v.zone for v in sk.plates]
    materials = [v.material for v in sk.members]+[v.material for v in sk.plates]
    capacities = {combo:np.array([_allow(g,combo,limits) for g in materials]) for combo in "ABC"}
    pa = np.array([r["phi"]*r["area_mm2"] for r in stability])
    comp, axial = np.zeros(m), np.zeros(m)
    cases, rail, bogie, work_rail = {}, [], [], []
    for tag, fields in raw.items():
        combo = "C" if tag == "LC11" else "B" if tag in ("LC8","LC9","LC10") else "A"
        allow = capacities[combo]
        compressive = np.zeros(m)
        np.maximum.at(compressive,parent,-fields["axial"].min(axis=1))
        np.maximum.at(axial,parent,abs(fields["axial"]).max(axis=1))
        comp = np.maximum(comp,compressive)
        peaks = np.zeros(len(groups))
        np.maximum.at(peaks,link,fields["stress"])
        u = peaks/allow/limits["stress_utilization"]
        buckling = np.r_[compressive/pa/allow[:m]/limits["stability_utilization"],np.zeros(len(sk.plates))]
        energies = np.bincount(link, weights=fields["energy"], minlength=len(groups))
        total = float(energies.sum())
        if total <= 0:
            raise ValueError("no deformation energy")
        group_rows = {}
        for g,ix in indices.items():
            i = int(ix[np.argmax(u[ix])])
            b = int(ix[np.argmax(buckling[ix])])
            share = float(100*energies[ix].sum()/total)
            if share < -1.e-5:
                raise ValueError("negative group energy")
            group_rows[g] = dict(strain_energy_share_pct=share, peak_stress_mpa=float(peaks[i]),
                                 allowable_mpa=float(allow[i]), stress_utilization=float(u[i]),
                                 buckling_utilization=float(buckling[b]), zone=zone[i],
                                 hotspot_id=i+1 if i<m else i-m+1,
                                 critical_column=({**stability[b], "compression_n":float(compressive[b])}
                                                  if b < m and compressive[b]>0 else None))
            if g in ("upper_chord","lower_chord"):
                group_rows[g]["energy_by_zone_pct_of_total"] = {
                    name:100.*math.fsum(float(energies[q]) for q in ix if zone[q]==name)/total
                    for name in ("left","mid","right")}
        metrics = fields["metrics"]
        if "rail_kn" in metrics and tag != "LC5":
            rail.extend(metrics["rail_kn"])
            if tag!="LC11":
                work_rail.extend(metrics["rail_kn"])
            bogie.extend(v[1]/1000 for v in metrics["reaction_nodes_n"].values())
        cases[tag] = dict(**metrics, groups=group_rows, combination=combo,
                          strain_energy_share_pct={k:v["strain_energy_share_pct"] for k,v in group_rows.items()},
                          stress_utilization=float(u.max()), buckling_utilization=float(buckling.max()))
    # Compare the same structural points before and after eccentric payload.
    delta = raw["LC2"]["displacement"]-raw["LC1"]["displacement"]
    def motion(field, keys):
        return float(abs(field[np.array(keys)-1,1]).max())
    disp = {side:motion(delta,sk.layout[side+"_tip"]) for side in ("left","right")}
    gauge = sk.bridge_section_envelope["rail_gauge_mm"]
    mid = motion(delta,sk.layout["mid_nodes"])
    for tag, field in (("LC2",delta), ("LC3",raw["LC3"]["displacement"]-raw["LC1"]["displacement"]),
                       ("LC5",raw["LC5"]["displacement"])):
        case = cases[tag]
        tip = {s:motion(field,sk.layout[s+"_tip"]) for s in ("left","right")}
        case["tip_increment_mm"] = tip
        case["mid_increment_mm"] = motion(field,sk.layout["mid_nodes"])
        case["stiffness_utilization"] = max(max(tip[s]*limits["cantilever_divisor"]/sk.layout[s+"_arm_mm"]
                                                for s in tip),case["mid_increment_mm"]*limits["midspan_divisor"]/gauge)
        for s in tip:
            disp[s] = max(disp[s],tip[s])
        mid = max(mid,case["mid_increment_mm"])
    metrics = dict(approach=_approach(sk,raw),tip_mm=disp,midspan_mm=mid,lc2_groups=cases["LC2"]["groups"],
                   peak_stress_utilization=max(c["stress_utilization"] for c in cases.values()),
                   buckling_utilization=max(c["buckling_utilization"] for c in cases.values()),
                   joints=_joint_audit(sk,comp,axial,limits),
                   max_usum_mm=max(c["max_usum_mm"] for c in cases.values()))
    if rail:
        metrics.update(min_rail_kn=min(rail),min_work_rail_kn=min(work_rail),max_bogie_kn=max(bogie),min_bogie_kn=min(bogie),
                       lc10_gradient=math.tan(cases["LC10"]["slope_rad"]))
    return cases,metrics


def _gp_screen(sk, data, model):
    if model is None:
        return {"status":"NO_MODEL","allow_surrogate_decision":False}
    cfg, layout = sk.design, sk.layout
    mats, dim = cfg["materials"], cfg["sections"]
    from .section_geometry_parser import TIER_1
    from .skeleton_model import DEFAULT_SECTIONS
    # There is no training variable for new stays, unequal elevations, obstacles
    # or ballast. Never silently project these onto a familiar nearest neighbour.
    if (layout["tier"] != TIER_1 or cfg.get("sway_bracing") or cfg.get("tower_backstay") or cfg["counterweight"]["mass_kg"]
            or cfg["depth_mm"] != 1600 or data["section"]["obstacles"] or cfg["topology"] != "standard"
            or data["crossfall_pct"] or layout["left_arm_mm"] != layout["right_arm_mm"]
            or any(dim[g] != DEFAULT_SECTIONS[g] for g in GROUPS[2:])
            or len({mats[g] for g in (*WEB_GROUPS,"upper_chord","lower_chord","tower","transverse_tie")})>1):
        return {"status":"UNREPRESENTED_SKELETON","allow_surrogate_decision":False}
    h = dim["upper_chord"][1]
    locks = data["hard_locks"]
    sample = dict(n1=layout["n1"], n2=layout["n2_left"], inner_delta_mm=(locks["rail_gauge_mm"]-1050*layout["n1"])/2,
                  arm_delta_mm=(layout["left_arm_mm"]-layout["shoulder_mm"])*53/45-6375-1220*(layout["n2_left"]-5),
                  arm_angle_deg=cfg["angle_deg"], material=mats["upper_chord"],
                  material_profile={"plate":mats["plate"], "portal":mats["portal_frame"], "guard":mats["guardrail"]},
                  live_total_n=locks["rated_payload_kn"]*1000, wind_q_pa=locks["limits"]["work_wind_pa"],
                  t_plate_mid=cfg["plate_mm"], t_plate_inc=cfg["plate_mm"], t_plate_kick=cfg["plate_mm"],
                  web_t=dim["diag_web"][2], tower_t=dim["tower"][2], brace_topology=cfg["topology"],
                  portal7_offset_mm=h-85+5 if h>85 else 0)
    for side in ("upper","lower"):
        sample.update({side+"_"+field:v for field,v in zip("bht",dim[side+"_chord"])})
    result = model.gate(sample)
    summary = {k:v for k,v in result.items() if k != "prediction"}
    summary["features"] = sample
    if result["allow_surrogate_decision"] and result["status"] == "IN_DOMAIN_HIGH_CONFIDENCE":
        summary.update(ucb95={k:float(v["ucb95"]) for k,v in result["prediction"]["responses"].items()},
                       scope="Step 1 mother-family feature projection only")
        if not all(math.isfinite(v) and v>0 for v in summary["ucb95"].values()):
            raise ValueError("non-finite conformal bound")
    return summary


@lru_cache(maxsize=1)
def calibrated_model():
    gp = legacy_module("pigp_calibrated_v4")
    return gp.CalibratedPiGp.fit(gp.load_rows())


def _comfort(f, bands):
    if not math.isfinite(f) or f<=0:
        raise ValueError("invalid natural frequency")
    def margin(lo,hi):
        if f>hi:
            return (f-hi)/hi
        if f<lo:
            return (lo-f)/lo
        return -min(f-lo,hi-f)/(hi-lo)
    return min(margin(lo,hi) for lo,hi in bands), all(not lo<=f<=hi for lo,hi in bands)


def _audit(sk, data, inv, metrics):
    locks = data["hard_locks"]
    lim = locks["limits"]
    rail = _rail_envelope(sk,data,inv,metrics)
    f = metrics["f1_hz"]
    frequency, avoid = _comfort(f,lim["frequency_avoid_hz"])
    joints = metrics["joints"]
    layout = sk.layout
    tip_u = max(metrics["tip_mm"][s]*lim["cantilever_divisor"]/layout[s+"_arm_mm"] for s in ("left","right"))
    mid_u = metrics["midspan_mm"]*lim["midspan_divisor"]/locks["rail_gauge_mm"]
    isotropic = layout["clearance_mm"]-metrics["max_usum_mm"]
    approach = metrics["approach"]
    clearance = (isotropic if metrics["max_usum_mm"]>approach["measured_peak_mm"]
                 else approach["clearance_mm"])
    reserve = {
        "kq": rail["kq"]/lim["min_kq"]-1,
        "factored_overturning": min(rail[k] for k in ("kq_case1","kq_case2","kq_park"))-1,
        "uplift":rail["r_min_kn"]/rail["symmetric_rail_kn"],
        "wheel":1-rail["wheel_max_kn"]/lim["wheel_limit_kn"] if "wheel_limit_kn" in lim else None,
        "adhesion":(rail["adhesion_kn"]-rail["required_brake_kn"])/
                    max(rail["adhesion_kn"],rail["required_brake_kn"],1.e-9),
        "frequency":frequency, "buckling":1-metrics["buckling_utilization"],
        "joint":1-joints["eta"], "stress":1-metrics["peak_stress_utilization"],
        "displacement_sanity":1-metrics["max_usum_mm"]/500.,
        "tip":1-tip_u, "midspan":1-mid_u, "clearance":clearance/lim["min_clearance_mm"]-1,
    }
    if locks["self_mass_cap_kg"] is not None:
        reserve["mass"] = 1-rail["mass_max_kg"]/locks["self_mass_cap_kg"]
    if "min_bogie_kn" in metrics:
        reserve["bogie_uplift"] = metrics["min_bogie_kn"]/(rail["symmetric_rail_kn"]/2)
    if "point_compliance" in metrics:
        reserve["tip_load_point"] = 1-metrics["point_compliance"]["utilization"]
    margin = {k:float(v) for k,v in reserve.items() if v is not None}
    violations = [k for k,v in margin.items() if v<0 or
                  (v==0 and k in ("uplift","bogie_uplift","frequency","factored_overturning","displacement_sanity"))]
    violations += sorted({r["code"] for r in joints["violations"]})
    advice = []
    if not rail["anti_slip_passed"]:
        advice.append("工作态黏着不足，复核双侧驱动制动或夹轨器额定力。")
    if rail["required_park_clamp_kn"]>0:
        advice.append(f"驻车需另核夹轨或锚固，附加阻力至少 {rail['required_park_clamp_kn']:.2f} kN。")
    if f < 1.5:
        advice.append("一阶低于敏感带，须复核高阶响应、舒适度与横向柔度。")
    return {**rail, "mass_kg":inv["mass_kg"],"cg_mm":inv["cg_mm"],"wind_area_m2":inv["wind_area_m2"],
            "mass_by_group_kg":inv["by_group_kg"],"fabrication_rmb":inv["fabrication_rmb"],
            "point_compliance":metrics.get("point_compliance"),
            "f1_hz":f,"frequency_passed":avoid,"joints":joints, "clearance_mm":clearance,
            "directional_clearance":approach,"isotropic_clearance_mm":isotropic,
            "plate_by_zone_kg":inv["plate_by_zone_kg"],
            "tip_mm":metrics["tip_mm"],"midspan_mm":metrics["midspan_mm"],
            "stress_utilization":metrics["peak_stress_utilization"],
            "buckling_utilization":metrics["buckling_utilization"],
            "margins":margin, "violations":violations, "advisories":advice,
            "passed":not violations, "engineering_release":False}


def _objectives(sk, data, audit):
    r = audit["margins"]
    cost = audit["fabrication_rmb"] + sk.design["wheel_count"]*1500 + sk.counterweight["mass_kg"]*6
    stock = max({"Q355B":.25,"Q460C":.65}.get(k,1.) for k in sk.design["materials"].values())
    axes = dict(mass=audit["mass_kg"]/(data["soft_preferences"]["self_mass_target_kg"] or 6000),
                stiffness=max(1-r["tip"],1-r["midspan"],3/audit["f1_hz"]),
                overturning_safety=1/max(.01,1+r["kq"]),wheel_pressure=1-r["wheel"] if "wheel" in r else audit["wheel_max_kn"]/35,
                obstacle_reach=1/max(.01,1+r["clearance"]),cost=cost/75000,
                stock_lead_time=stock+.05*(sk.design["wheel_count"]-4)+.15*int("sway_bracing" in sk.design)
                +.1*int(sk.design["dual_drive"])+.25*int(sk.design["topology"]!="standard"))
    return axes,math.fsum(data["objective_weights"][k]*v for k,v in axes.items())


@dataclass(frozen=True)
class MechanicsDiagnosticReport:
    skeleton_sha256: str
    contract_sha256: str
    badge: str
    metric_badges: Json
    governing_load_case: str
    governing_constraint: str
    strain_energy_share_pct: Json
    stiffness_dominant_groups: list
    stress_hotspots: list
    buckling_critical_groups: list
    redundant_low_util_groups: list
    actionable_prescriptions: list
    cases: Json
    modal: Json
    max_usum_mm: float
    whole_vehicle: Json
    objectives: Json
    score: float
    surrogate: Json
    receipt: Json | None
    engineering_release: bool = False
    # Never accept a hand-edited dict, or a dataclass copy with a new badge,
    # as a result of solve_or_replay. Serialized reports must be replayed.
    _issued_digest: str = field(default="", init=False, repr=False, compare=False)

    @property
    def f1_hz(self):
        return self.modal["f1_hz"]

    def to_dict(self):
        result = asdict(self)
        result.pop("_issued_digest")
        return result

    def _content_hash(self):
        return digest({k:v for k,v in vars(self).items() if k!="_issued_digest"})

    def verify_binding(self, skeleton, contract):
        if (self.skeleton_sha256!=skeleton.skeleton_sha256 or self.contract_sha256!=contract.sha256
                or self._issued_digest!=self._content_hash()):
            raise ValueError("unrelated or modified mechanical report")


def _bind(sk, contract):
    data = contract.to_dict()
    validate_skeleton_geometry(sk)
    if sk.contract_sha256 != contract.sha256 or data["section"] != sk.bridge_section_envelope:
        raise ValueError("skeleton and contract do not match")
    return data


def _envelopes(cases):
    hotspots, columns, spare = [], [], []
    for g in cases["LC1"]["groups"]:
        rows = [(name,c["groups"][g]) for name,c in cases.items()]
        k, r = max(rows,key=lambda item:item[1]["stress_utilization"])
        hotspots.append(dict(group=g, case=k, member_or_plate_id=r["hotspot_id"], zone=r["zone"],
                             stress_mpa=r["peak_stress_mpa"], utilization=r["stress_utilization"]))
        b, c = max(rows,key=lambda item:item[1]["buckling_utilization"])
        if c["critical_column"]:
            columns.append(dict(group=g, case=b, utilization=c["buckling_utilization"], **c["critical_column"]))
        if (g != "plate" and len(rows)==11 and
                max(r["stress_utilization"],c["buckling_utilization"]) < .25):
            spare.append(g)
    return sorted(hotspots,key=lambda v:-v["utilization"]), sorted(columns,key=lambda v:-v["utilization"]), spare


def _prescriptions(audit, modal, cases, hotspot, spare):
    advice = []
    mode = modal["modes"][0] if "modes" in modal else modal
    mg = max(mode["strain_energy_share_pct"], key=mode["strain_energy_share_pct"].get)
    if not audit["frequency_passed"] or audit["f1_hz"]<3.10:
        action = "在限宽内加强门架角隅，复核板下箱形联结" if mode["dominant_axis"]=="z" else "提高塔架侧向刚度并复核塔顶位移"
        advice.append(f"一阶 {audit['f1_hz']:.3f} Hz，{mode['dominant_axis']} 向主摆，{GROUP_NAMES[mg]}占模态应变能 "
                      f"{mode['strain_energy_share_pct'][mg]:.1f}%，{action}。")
    shares = cases["LC2"]["strain_energy_share_pct"]
    main = max(shares,key=shares.get)
    remedy = ("定向提高悬臂弦杆刚度并复核节间剪切变形" if min(audit["margins"]["tip"],audit["margins"]["midspan"])<0
              else "保留该组刚度，回收低利用区前重查挠度与模态")
    zones = cases["LC2"]["groups"][main].get("energy_by_zone_pct_of_total")
    distribution = (f"左臂、中跨、右臂各占总量 {zones['left']:.1f}%、{zones['mid']:.1f}%、{zones['right']:.1f}%，"
                    if zones else "")
    advice.append(f"LC2 的{GROUP_NAMES[main]}占静态应变能 {shares[main]:.1f}%，{distribution}{remedy}。")
    action = {"plate":"先复核局部踏载和横肋间距，必要时加厚板件",
              "transverse_tie":"优先复核横肋跨度、荷载扩散与端部连接"}.get(hotspot["group"],"复核热点杆截面及端部连接")
    advice.append(f"{hotspot['case']} 的{GROUP_NAMES[hotspot['group']]} {hotspot['member_or_plate_id']} "
                  f"应力利用率 {hotspot['utilization']:.1%}，{action}。")
    if audit["joints"]["violations"] or audit["joints"]["eta"]>1:
        advice.append("按控制交点匹配支主管壁厚、宽比和轴力，必要时补局部加劲。")
    if min(audit["margins"]["kq"],audit["margins"]["uplift"]) < 0:
        direction = "左" if audit["governing_side"]=="right" else "右"
        advice.append(f"向{direction}侧移配重，再核两侧倾覆矩与轮压。")
    if audit["margins"]["clearance"]<.05:
        advice.append(f"按断面法向位移核算的估计净距为 {audit['clearance_mm']:.1f} mm，"
                      "按实际障碍物位置复核外廓、焊缝和运动扫掠间隙。")
    if audit["margins"].get("wheel",1)<0:
        advice.append("对比增轮均载与悬臂减重，保持老桥限值。")
    if spare:
        advice.append("全谱低利用组包括"+"、".join(GROUP_NAMES[g] for g in spare)+"。减重前仍须复核静态与模态能量。")
    return advice+audit["advisories"]


def _report(sk, contract, *, pigp_model=None, verified: VerifiedBatch | None=None, model=None):
    data = _bind(sk,contract)
    lim = data["hard_locks"]["limits"]
    inv = inventory(sk)
    if verified is None:
        raw, modal = screen_frame(sk,data,inv)
        gp = _gp_screen(sk,data,pigp_model)
        receipt = None
        badge = GP if "ucb95" in gp else DIRECT
    else:
        raw,modal,receipt = verified.cases,verified.modal,verified.receipt
        if receipt["skeleton_sha256"] != sk.skeleton_sha256 or receipt["contract_sha256"] != contract.sha256:
            raise ValueError("foreign receipt")
        gp, badge = {"status":"DIRECT_RESULT","allow_surrogate_decision":False}, VERIFIED
    cases, metrics = _summary(sk,raw,model,lim)
    if verified is not None:
        # Report deflection at the loaded node separately from the two nodes
        # shared with the global trusses. Do not mix these compliance measures.
        side = "right" if sk.layout["right_arm_mm"]>=sk.layout["left_arm_mm"] else "left"
        uy = raw["LC5"]["displacement"][:,1]
        ends = [float(uy[p-1]) for p in sk.layout[side+"_tip"]]
        centre = float(uy[model.tip-1])
        point = dict(node_id=model.tip,side=side,
            vertical_displacement_mm=centre, end_displacements_mm=ends,
            local_rib_bending_mm=centre-sum(ends)/2,
            utilization=abs(centre)*lim["cantilever_divisor"]/sk.layout[side+"_arm_mm"],
            compliance_mm_per_kn=abs(centre)*1000/cases["LC5"]["live_n"])
        cases["LC5"]["point_compliance"] = metrics["point_compliance"] = point
        cases["LC5"]["stiffness_utilization"] = max(cases["LC5"]["stiffness_utilization"],point["utilization"])
    metrics["f1_hz"] = modal["f1_hz"]
    if "ucb95" in gp:
        bounds = gp["ucb95"]
        metrics["mass_upper_kg"] = bounds["mass_kg"]
        metrics["max_usum_mm"] = max(metrics["max_usum_mm"],bounds["governing_down_mm"],bounds["lc2_global_uymin_mm"])
        code = sk.design["materials"]["upper_chord"]
        metrics["peak_stress_utilization"] = max(metrics["peak_stress_utilization"],
            bounds["lc2_peak_stress_mpa"]/_allow(code,"A",lim)/lim["stress_utilization"],
            bounds["combo_b_peak_mpa"]/_allow(code,"B",lim)/lim["stress_utilization"])
        metrics["tip_mm"] = {s:max(d,bounds["lc5_uytip_mm"]) for s,d in metrics["tip_mm"].items()}
    audit = _audit(sk,data,inv,metrics)
    hot,buck,spare = _envelopes(cases)
    audit["columns"] = {c["group"]:c for c in buck}
    axes, score = _objectives(sk,data,audit)
    governing = max(cases,key=lambda name:max(cases[name]["stress_utilization"],
                         cases[name]["buckling_utilization"],cases[name].get("stiffness_utilization",0.)))
    shares = cases[governing]["strain_energy_share_pct"]
    for c in cases.values():
        c["badge"] = VERIFIED if verified else DIRECT
        c["dominant_groups"] = [g for g,v in c["strain_energy_share_pct"].items() if v>50.]
        limits = {key:c[key] for key in ("stress_utilization","buckling_utilization","stiffness_utilization") if key in c}
        c["governing_response"] = max(limits,key=limits.get)
        c["governing_ratio"] = max(limits.values())
    # Norm checks stay direct even when their individual demand values come from MAPDL.
    badges = dict.fromkeys((*audit,*audit["margins"],*axes,"score","joint_capacity","geometry"),DIRECT)
    del badges["engineering_release"]
    badges.update({k:VERIFIED if verified else DIRECT for k in ("f1_hz","stress","tip","midspan","strain_energy",
                                                              "axial_force","max_usum_mm","modal")})
    if verified:
        badges.update(dict.fromkeys(("tip_load_point","point_compliance","strain_energy_share_pct",
                                     "stress_hotspots",*(f"f{i}_hz" for i in range(1,7))),VERIFIED))
    else:
        badges.update(strain_energy_share_pct=DIRECT,stress_hotspots=DIRECT)
    if badge == GP:
        badges.update({k+"_ucb95":GP for k in gp["ucb95"]})
        if metrics["peak_stress_utilization"]>max(row["stress_utilization"] for row in cases.values()):
            badges["stress"]=GP
        if metrics["max_usum_mm"]>max(row["max_usum_mm"] for row in cases.values()):
            badges["max_usum_mm"]=GP
        if any(metrics["tip_mm"][side]>max(row["tip_increment_mm"][side] for row in cases.values()
                                           if "tip_increment_mm" in row) for side in ("left","right")):
            badges["tip"]=GP
        if metrics["mass_upper_kg"]==audit["mass_max_kg"]:
            badges["mass_max_kg"]=GP
    badges.update(tip_mm=badges["tip"],midspan_mm=badges["midspan"],stress_utilization=badges["stress"])
    result = MechanicsDiagnosticReport(
        sk.skeleton_sha256,contract.sha256,badge,badges,governing,
        min(audit["margins"],key=audit["margins"].get),shares,cases[governing]["dominant_groups"],
        hot,buck,spare,_prescriptions(audit,modal,cases,hot[0],spare),cases,modal,metrics["max_usum_mm"],
        audit,axes,score,gp,receipt)
    object.__setattr__(result,"_issued_digest",result._content_hash())
    return result


def audit_whole_vehicle(skeleton: StructureSkeleton, contract: DesignContract, fea_metrics=None) -> Json:
    """Use a bound report or recompute with optional scalar demand overrides.

    A scalar override is an engineering what-if. Only a complete binary replay
    can authenticate a demand or populate the reflective memory.
    """
    data = _bind(skeleton,contract)
    if isinstance(fea_metrics,MechanicsDiagnosticReport):
        fea_metrics.verify_binding(skeleton,contract)
        return fea_metrics.to_dict()["whole_vehicle"]
    inv = inventory(skeleton)
    raw,modal = screen_frame(skeleton,data,inv)
    cases,metrics = _summary(skeleton,raw,None,data["hard_locks"]["limits"])
    metrics["f1_hz"] = modal["f1_hz"]
    overrides = fea_metrics if fea_metrics is not None else {}
    if not isinstance(overrides,dict):
        raise TypeError("expected a report or a scalar metric mapping")
    allowed = {"f1_hz","max_usum_mm","min_rail_kn","min_bogie_kn","max_bogie_kn","peak_stress_utilization",
               "buckling_utilization","midspan_mm","mass_upper_kg"}
    if not set(overrides) <= allowed:
        raise ValueError("unknown metric or unauthenticated evidence")
    for key,value in overrides.items():
        if type(value) not in (int,float) or not math.isfinite(value) or (key not in
                ("min_rail_kn","min_bogie_kn") and value<0):
            raise ValueError("invalid demand")
        if key in ("min_rail_kn","min_bogie_kn"):
            metrics[key] = min(metrics.get(key,math.inf),value)
        else:
            metrics[key] = value if key=="f1_hz" else max(metrics.get(key,-math.inf),value)
    result = _audit(skeleton,data,inv,metrics)
    result["columns"] = {c["group"]:c for c in _envelopes(cases)[1]}
    return result


def estimate_fast_diagnostics(skeleton, contract, pigp_model=None) -> MechanicsDiagnosticReport:
    return _report(skeleton,contract,pigp_model=pigp_model)


def run_ansys_11case_diagnostics(skeleton, contract, run_dir, *, lc10_floor_pct=3.) -> MechanicsDiagnosticReport:
    model, verified = solve_or_replay(skeleton,contract,Path(run_dir),live=True,lc10_floor_pct=lc10_floor_pct)
    return _report(skeleton,contract,verified=verified,model=model)


def replay_ansys_11case_diagnostics(skeleton, contract, run_dir) -> MechanicsDiagnosticReport:
    model, verified = solve_or_replay(skeleton,contract,Path(run_dir))
    return _report(skeleton,contract,verified=verified,model=model)
