"""Compile the actual normalized contour and seats using a private stock layout binding.

The stock L4 adapter assigns web labels by vertex count. CAD inputs may instead be rotated,
translated, stepped, split into extra edges, or have non-uniform support spacing. Derive the
labels from the verified support segments and bind the survey to this invocation only.
"""
from __future__ import annotations

from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np

from ...section_geometry_parser import parse_section
from ..l4_physics import custom_envelope, generative_grammar
from ..m1_physics import graph_dsl as dsl
from ..m2_core import mechanics
from ..m4_cad_sw.compiler import compile_level3_graph_to_sw_ir
from .contracts import canonical_sha256


def descriptor(req):
    return dict(brace_topology=req.brace_topology or "x_brace", web_topology=req.web_topology,
                framing_mode=req.framing_mode or ("uniform" if req.rail_count == 2 or req.span_m >= 34 else "haunched_root"),
                portal_stays=req.portal_stays or "transverse_x", material_zones=req.material_zones or {},
                custom_angle_mode=req.custom_angle_mode, interface_lock=req.interface_lock)


def recipes(req):
    # Explore section sizes at constant settlement, spring stiffness and locked supports.
    support = dict(spring_kn_mm=50 if req.rail_count == 2 else 15, settlement_mm=0.4)
    for thickness in ((4, 5, 6) if req.rail_count == 2 else (6, 5, 4)):
        yield dict(support, web_wall_mm=thickness, depth_mm=1900)
    # Broaden the section search after an unsuccessful first round. No change
    # to the surveyed rails, operating loads, topology, materials or gate limits.
    yield dict(support, web_wall_mm=5, depth_mm=1900, section_set="reinforced_root")
    yield dict(support, web_wall_mm=4, depth_mm=1850, section_set="compact")
    yield dict(support, web_wall_mm=10, depth_mm=1900, section_set="deep_web")


def _survey(env, req=None):
    # The access tuple describes a person. The survey describes the elevation
    # of the walkway. Keep both independent, including on a sealed replay.
    requested = getattr(req, "soffit_clearance_mm", None)
    measured = env.get("soffit_clearance_mm", requested)
    if measured is None:
        measured = -dsl.h.FLOOR
    if (type(measured) not in (int, float) or not np.isfinite(measured)
            or measured < env["access"][1]
            or requested is not None and abs(requested - measured) > 1.e-6):
        raise ValueError("invalid or conflicting soffit_clearance_mm for the standing envelope")
    placement = env["vehicle_placement_region"]
    seats = tuple(map(float, env["rail_seats_mm"]))
    x0 = (seats[0] + seats[-1]) / 2
    y0 = min(y for _, y in env["polyline"])

    def relative(poly):
        return tuple((float(x - x0), float(y - y0)) for x, y in poly)

    profile = relative(env["polyline"])
    obstacles = tuple(relative(o) for o in env["obstacles"])
    seats = tuple(x - x0 for x in seats)
    segments = [(a - x0, b - x0, y - y0) for a, b, y in placement["support_segments_mm"]]
    lo, hi = (v - x0 for v in placement["support_interval_mm"])
    if not all(any(a + 135 <= seat <= b - 135 for a, b, _ in segments) for seat in seats):
        raise ValueError("support plate over a recess or inside the 135 mm edge margin")

    # The DXF adapter normalizes the closed perimeter to CCW. Only the lower surface
    # travels left-to-right. Retain every upper edge in the solid for collision checks.
    zones = []
    for (x, y), (u, v) in zip(profile, profile[1:] + profile[:1]):
        if any(abs(a - x) < 1e-5 and abs(b - u) < 1e-5 for a, b, _ in segments):
            zones.append("soffit")
        elif u <= x:
            zones.append("skip")
        elif (u <= lo or x >= hi) and abs(v - y) <= .4 * (u - x):
            zones.append("wing_soffit")
        else:
            zones.append("web")
    if "soffit" not in zones:
        raise ValueError("no load-bearing soffit")
    section = parse_section({
        "source_kind": "vector", "kind": "custom", "unit": "mm", "soffit_y": 0.0,
        "rail_mid_x": 0.0, "rail_gauge_mm": seats[-1] - seats[0],
        "walkway_to_soffit_mm": float(measured),
        "contours": [{"id": "survey", "vertices": profile, "zones": zones}],
        "obstacles": [{"id": f"obstacle_{i}", "vertices": o} for i, o in enumerate(obstacles)]})
    if not section.contours or not section.bottom_segments_mm:
        raise ValueError("invalid load-bearing section: " + str(section.reasons))
    return section, profile, obstacles, seats, lo, hi, (x0, y0)


def _k_toe_gussets(spec, layout, parts):
    """Complete K diagonals cut back at both ends in the reserved toe bay.

    The stock detail omits gussets at the toe to clear the slope transition.
    A short K half-bay can have BOTH end cuts inside that exclusion zone. Only
    fill the gap on a straight, coplanar root chord, with a full face lap.
    These are real shop plates included before takeoff, clash, DFM and analysis.
    """
    if spec.web_topology[0] != "k_brace":
        return []
    from ..m1_physics.reconstruct import _centreline
    from ..m4_cad_sw.compiler import _part_bounds

    toes = [float(side["toe"]) for side in layout["sides"].values() if "toe" in side]
    chords = [(p, *_part_bounds(p)) for p in parts if p["kind"] == "root chord"]
    shop = dsl.h.Shop()
    reg = spec.registry()
    for member in parts:
        if member["kind"] != "gravity diagonal" or member["zone"] != "root_truss":
            continue
        ends = sorted(_centreline(member), key=lambda xyz: xyz[1])
        if not any(all(abs(xyz[0] - toe) < 250 for xyz in ends) for toe in toes):
            continue
        low, high = _part_bounds(member)
        # 70 x 227 x 10 is the stock face gusset. A 60 mm lap lies on the
        # chord, leaving the remaining length over the gap and diagonal.
        for top, (x, _, z) in enumerate(ends):
            face = low[2] if z > 0 else high[2]
            edge = high[1] if top else low[1]
            for chord, a, b in chords:
                surface = a[1] if top else b[1]
                gap = (surface - edge) * (1 if top else -1)
                if (not 0 < gap <= 20 or a[0] > x - 35 or b[0] < x + 35 or
                        abs(face - (a[2] if z > 0 else b[2])) > 1.e-5 or
                        chord["material"] != member["material"]):
                    continue
                grade = member["material"]
                plate = shop.plate(9, "diagonal gusset", float(x - 35),
                                   float(surface - (167 if top else 60)),
                                   float(face - (10 if z > 0 else 0)), 70., 227., 10.,
                                   mat=grade, joint="weld")
                plate.update(id=f"P{len(parts) + len(shop.parts):05}", zone=member["zone"],
                             rho_t_mm3=reg[grade].rho_t_mm3, shop_callout=dsl.detail(reg, grade, grade)[2],
                             toe_member=member["id"], toe_chord=chord["id"])
                break
    return shop.parts


def _load_bindings(floor):
    """Use the same live-load application plane in nominal, proof and UQ cases."""
    bind = dsl.h.bind
    constants = SimpleNamespace(**dict(vars(dsl.h), FLOOR=floor))
    loads = SimpleNamespace(load_book=bind(mechanics.le.load_book, h=constants))
    boundary = SimpleNamespace(model=bind(mechanics.db.model, load_book=loads.load_book))
    proof = bind(mechanics.add_proof_cases, le=loads)
    system = bind(mechanics.system, db=boundary, add_proof_cases=proof)
    return system, bind(mechanics.perturbed, le=loads, add_proof_cases=proof)


def _prepare(spec, section, *, elbow_pitch_mm=None, legacy_v4_0_guard=False):
    h = dsl.h
    floor_y = -section.walkway_to_soffit_mm

    def bind_stock(fn, **bindings):
        # The stock FunctionType binder carries positional defaults only.
        # Retain Track 2's optional keyword-only parameters on the private copy.
        local = h.bind(fn, **bindings)
        if fn.__kwdefaults__:
            local.__kwdefaults__ = dict(fn.__kwdefaults__)
        return local

    # Use the measured rail grid for partitioning as well as for the final supports.
    def grid(start, end, count):
        positions = spec.rails.positions
        if (start, end, count) != (positions[0], positions[-1], len(positions)):
            raise ValueError("inconsistent support gauge")
        return np.array(positions)

    def elbow_bay(layout, side, access, floor, datum=floor_y):
        # Select a different permitted flight within the *original* bounds.
        # The fixed flange, tower, supported approach, body sweep and level
        # checks still run in the stock R1 constructor for both sides.
        if not access.pitch_min <= elbow_pitch_mm <= access.pitch_max:
            raise ValueError("elbow bay pitch outside locked access limits")
        return h.ae.stair_to_flange(layout, side, replace(access, pitch_max=elbow_pitch_mm), floor, datum)

    layout_bindings = {"np": SimpleNamespace(linspace=grid, diff=np.diff), "FLOOR": floor_y}
    if elbow_pitch_mm is not None:
        layout_bindings["stair_to_flange"] = elbow_bay
    local_layout = bind_stock(h.layout, **layout_bindings)
    headroom = SimpleNamespace(layout=local_layout, FLOOR=floor_y,
                               ae=SimpleNamespace(inferred_section=lambda _: section, underside=h.ae.underside))
    surveyed_layout = h.bind(dsl.layout, h=headroom)

    def layout(graph, fields):
        # The normalized section already contains the obstacles. Keep them in the graph
        # identity and avoid adding their solid extrusions a second time.
        return surveyed_layout(replace(graph, bridge=replace(graph.bridge, obstacles=())), fields)

    shop_bindings = SimpleNamespace(**vars(h))
    # Bind the revision to this survey alone. Other concurrent builds keep fitted joints.
    shop_bindings.generate = h.bind(h.generate, tray=h.bind(h.tray, FLOOR=floor_y),
                                    Shop=partial(h.Shop, legacy_v4_0_guard=legacy_v4_0_guard))
    fabricate_stock = bind_stock(dsl.fabricate, layout=layout, h=shop_bindings)
    datum = {k: v for k, v in (("floor_mm", floor_y), ("walkway_to_soffit_mm", -floor_y))
             if k in (fabricate_stock.__kwdefaults__ or {})}

    def fabricate(graph):
        measured, shop = fabricate_stock(graph, **datum)
        shop["guard_revision"] = "V4.0" if legacy_v4_0_guard else "V4.1"
        # R1 ends are cut to both chord faces. The former lap plate would
        # duplicate a direct joint and is explicitly obsolete in the R1 audit.
        plates = [] if measured.get("ssot") else _k_toe_gussets(graph, measured, shop["parts"])
        if plates:
            shop["parts"].extend(plates)
            shop["toe_gussets"] = [p["id"] for p in plates]
        return measured, shop

    system, _ = _load_bindings(floor_y)
    prepare = h.bind(mechanics.prepare, dsl=SimpleNamespace(fabricate=fabricate), system=system)
    data = prepare(spec)
    if len(data[0]["contours"]) != 1 + len(spec.bridge.obstacles):
        raise ValueError("incomplete obstacle handoff")
    return data


def compile_scheme(facade, req, env, recipe, *, legacy_v4_0_guard=False):
    from .rewrites import grammar_actions
    actions = grammar_actions(recipe)
    section, profile, obstacles, seats, lo, hi, origin = _survey(env, req)
    # Keep caller names out of internal IDs, path components and historical family lookup.
    name = "L4_" + env["envelope_sha256"][:16]
    envelope = custom_envelope.build_envelope(name, req.span_m, req.rail_count, polyline=profile,
                                               access=(env["access"][0], section.walkway_to_soffit_mm,
                                                       env["access"][2]), interface_lock=True)
    envelope = replace(envelope, rail_seats_mm=seats, obstacles=obstacles)
    bridge = dsl.Bridge(req.span_m * 1000.0, hi - lo, max(y for _, y in profile), (lo + hi) / 2,
                        (0, 0), req.slope_pct, req.wind_pa, req.park_pa, req.wheel_limit_kn, 0, obstacles)
    rails = dsl.Rails(seats, recipe["spring_kn_mm"], recipe["settlement_mm"])
    base = dsl.StructuralGraph(name, bridge, rails, req.operating_load_kn or req.rated_kn, req.rated_kn)
    spec = custom_envelope.base_level3_spec(envelope, base)
    tags = descriptor(req)
    if "actions" in recipe:
        tags.update({k: recipe[k] for k in ("framing_mode", "portal_stays", "web_topology", "material_zones")})
        tags.pop("brace_topology")
    verdict = facade.assess_cad_support_domain(tags)
    if not verdict.supported_by_sw_compiler:
        raise ValueError(verdict.reason)
    spec = replace(spec, bridge=bridge, rails=rails, framing_mode=verdict.framing_mode,
                   root_depth_delta_mm=0 if verdict.framing_mode == "uniform" else 180,
                   web_topology=tuple(verdict.web_topology[k] for k in ("root", "mid", "outer")),
                   portal_stays=verdict.portal_stays, clash_clear_tower=True, stay_section=(40, 40, 4),
                   root=(140, 80, 6), mid=(100, 80, 4), outer=(120, 80, 5), leg=(100, 80, 6),
                   web=(50, 80, recipe["web_wall_mm"]), tie=(80, 80, 6), bottom="all",
                   bottom_zones=("root", "mid", "outer"), sway_zones=("root", "mid", "outer"))
    if recipe.get("section_set") == "reinforced_root":
        spec = replace(spec, root=(200, 80, 10), mid=(140, 80, 6), outer=(100, 80, 4), leg=(140, 80, 10))
    elif recipe.get("section_set") == "compact":
        spec = replace(spec, tie=(60, 50, 4))
    for zone, grade in sorted(verdict.material_zones.items()):
        custom = replace(dsl.REG["Q460C"], haz_factor=.9) if grade == "HS460-study" else None
        spec, _ = dsl.rewrite_zone_material_and_joints(spec, zone, grade, custom)
    grammar = generative_grammar.GenerativeGraphGrammar(spec, envelope=envelope)
    spec = grammar.generate(actions)
    if spec.rails != rails or not spec.interface_lock or spec.bridge != bridge:
        raise ValueError("rewrite changed a locked support, interface or envelope")
    verdict = facade.assess_cad_support_domain(spec)
    if not verdict.supported_by_sw_compiler:
        raise ValueError(verdict.reason)
    data = _prepare(spec, section, elbow_pitch_mm=recipe.get("elbow_pitch_mm"),
                    legacy_v4_0_guard=legacy_v4_0_guard)
    return spec, data, verdict.to_dict(), origin


def manifest_for(facade, spec, data, *, replay_v4_0_sha256=None):
    return compile_level3_graph_to_sw_ir(spec, layout=data[0], parts=data[1]["parts"],
                                         physics_sha256=data[-1], workspace_root=facade.sw_workspace_root,
                                         replay_v4_0_sha256=replay_v4_0_sha256)


def geometry_sha(env, data):
    return canonical_sha256({"envelope_sha256": env["envelope_sha256"], "layout": data[0],
                            "shop_parts": data[1]["parts"]})
