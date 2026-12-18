"""Physical load cases, result-set order and separate serviceability / strength evaluations."""
from p16_roof_support import AREA_MM2
from wind_distribution import face_factors

ECCENTRIC = {"LC2": ("L", 1), "LC8": ("R", 1), "LC9": ("L", -1), "LC10": ("R", -1)}
BASE = ("LC1", "LC2", "LC3", "LC4", "LC5", "LC6", "LC7_P35", "LC7_P17")
COMBOS = {"A": (1.48, ("LC1",)), "B": (1.34, tuple(ECCENTRIC)), "C": (1.22, ("LC3", "LC4"))}


def step_map(full):
    return {name: i for i, name in enumerate(BASE + (("LC8", "LC9", "LC10") if full else ()), 1)}


def plan_loads(p, roof, mid_area, wind_area, patches):
    """Record magnitudes in N. Centroids use the unscaled APDL frame in mm."""
    steps = {}
    for name, index in step_map(p.full_envelope).items():
        direction = 0
        point = None
        side = None
        factor = {"LC3": 1.25, "LC4": 1.50}.get(name, 1.)
        zones = {}
        if name in ECCENTRIC:
            side, direction = ECCENTRIC[name]
            zones = {"mid": p.live_mid_n, side: p.live_end_n*p.eccentric_factor}
        elif name.startswith("LC7_"):
            zones = {name[4:]: p.f_stand_n}
        elif name in ("LC3", "LC4") and p.test_load_split == "jtt1430_split":
            # Select the loadable outer corner by overhang, then transverse lever.
            # This geometric rule makes no claim about the local stress at a point force.
            areas = {"mid": mid_area, "L": AREA_MM2, "R": AREA_MM2}
            pressure = factor*(p.live_total_n-3500.) / sum(areas.values())
            zones = {k: a*pressure for k, a in areas.items()}
            corners = []
            for code, plate in roof["geometry"].items():
                x = plate["x_outer_mm"] + plate["sign"]*15
                z = plate["z_limits_mm"][1]
                corners.append((round(abs(x-3277.5), 3), abs(z-675), code, [x, plate["y_plate_mm"], z]))
            _, _, side, xyz = max(corners)
            point = dict(force_n=factor*3500., side=side, xyz_mm=xyz, pressure_mpa=pressure,
                         rule="maximum P16 overhang then transverse lever", uniform_area_mm2=areas)
        elif name != "LC6":
            zones = {"mid": factor*p.live_mid_n, "L": factor*p.live_end_n, "R": factor*p.live_end_n}
        steps[name] = dict(index=index, gravity=name != "LC5", factor=factor, zones_n=zones,
            mode="plate" if point else p.end_load_mode, loaded_side=side, point=point,
            live_n=sum(zones.values()) + (point["force_n"] if point else 0.),
            wind_direction=direction, wind_fz_n=direction*p.wind_q_pa*p.wind_cx*wind_area,
            wind_weights=list(face_factors(direction)) if direction else [0., 0.])
    return dict(steps=steps, patches=patches, mid_area_mm2=mid_area,
                wind_cx=p.wind_cx, wind_q_pa=p.wind_q_pa, wind_anet_m2=wind_area,
                wind_cx_basis={1.3: "legacy research baseline, two-plane coefficient unverified",
                               1.7: "GB/T 3811-2008 Table 16 single flat-sided truss, sensitivity only"
                              }.get(p.wind_cx, "explicit project value, unverified"),
                test_load_split=p.test_load_split, footprint_mm=p.lc7_footprint_mm)


def evaluate_layers(metrics, p):
    """LC5 limits concern vertical stiffness only. Task limits use the specified combined response."""
    aluminum = p.truss_is_aluminum
    cant_limit = metrics["l_cant_mm"] / (250 if aluminum else 400)
    mid_limit = metrics["l_span_mm"] / (500 if aluminum else 800)
    mid = abs(metrics.get("lc5_mid_fixed_mm", metrics["lc5_uymid_mm"]))
    cant = max(abs(metrics.get("lc5_"+side+"_fixed_mm", metrics["lc5_uytip_mm"])) for side in ("left", "right"))
    stiffness = dict(step="LC5", mid_mm=mid, cant_mm=cant, mid_limit_mm=mid_limit, cant_limit_mm=cant_limit,
                     mid_ok=mid <= mid_limit, cant_ok=cant <= cant_limit, ok=mid <= mid_limit and cant <= cant_limit)
    eccentric = tuple(ECCENTRIC) if p.full_envelope else ("LC2",)

    def peak(steps, suffix):
        value, name = max(((abs(metrics[step.lower()+"_"+suffix]), step) for step in steps), key=lambda v: v[0])
        return dict(step=name, value=value)

    combined = dict(steps=list(eccentric), beam_tip_down_mm=peak(eccentric, "uytip_mm"),
                    beam_usum_mm=peak(eccentric, "usum_mm"))
    if all(name.lower()+"_global_uymin_mm" in metrics for name in eccentric):
        combined["global_down_mm"] = peak(eccentric, "global_uymin_mm")
    if all(name.lower()+"_global_usum_mm" in metrics for name in eccentric):
        combined["global_usum_mm"] = peak(eccentric, "global_usum_mm")
    cap = p.task_limit_mm
    target = combined.get("global_down_mm", combined["beam_tip_down_mm"])
    task = dict(limit_mm=cap, quantity="global_down_mm" if "global_down_mm" in combined else "beam_tip_down_mm",
                **target, ok=None if cap is None else target["value"] <= cap)
    if p.material_profile:
        from section_materials import resolve_profile
        card = resolve_profile(p.material_profile)["truss"]
        limits = [card["allowableCombo"+code+"Mpa"] for code in "ABC"]
    else:
        limits = (81.1, 89.6, 98.4) if aluminum else (239.9, 264.9, 291.)
    stress = {}
    for (code, (n, names)), limit in zip(COMBOS.items(), limits):
        # Explicitly mark old JSON lacking LC3; do not manufacture a test result.
        checked = [name for name in names if name.lower()+"_smain_mpa" in metrics
                   and (code != "B" or name in eccentric)]
        control = peak(checked, "smain_mpa")
        stress[code] = dict(n=n, steps=checked, control_step=control["step"], peak_mpa=control["value"],
                            limit_mpa=limit, ok=control["value"] <= limit)
    return dict(static_stiffness=stiffness, combined_response=combined, task_specific=task,
                stress_combinations=stress, combo_a_conservative_screen_ok=stress["B"]["peak_mpa"] <= limits[0])
