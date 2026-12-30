"""Single-process in-memory Level3Graph experiment. No CAD export or external solver.

The only heavy imports in Wave 1B live in this run-only adapter. The model,
ingestion, screening and offline audit paths operate on plain records.
"""
from __future__ import annotations

import base64
from collections import defaultdict
from dataclasses import asdict, replace
from functools import lru_cache
import json
from time import perf_counter
import zlib

import numpy as np
from scipy.sparse.linalg import ArpackNoConvergence

from ...l4_physics import run_l4_physics_verify as wave_a
from ...l4_physics.consistent_buckling import extract_modal_state
from ...l4_physics.generative_grammar import _stability_gate
from ...m1_physics import clash_guard, graph_dsl as dsl, reconstruct
from ...m2_core import active_mf_agent as agent, mechanics
from ...m3_blind import protocol, screen, t3_physics
from ..schema import canonical_sha256, require, seal_payload
from ..study_data import (BRIDGES, DOE_NAME, FRAMES, HEAD, N_SLOTS, N_WALKING, STAYS, WEBS,
                          digest, ingest, json_bytes, pack_load_book, publish, verify_doe, verify_record)


class Ineligible(ValueError):
    """Fabrication, convergence or geometry exclusion, independent of mechanical targets."""


@lru_cache(maxsize=1)
def custom_briefs():
    return {s.name: (s, cap, env) for env, s, cap in wave_a._custom_specs()}


def brief(bridge):
    return (*protocol.brief(bridge), None) if bridge in protocol.IDS else custom_briefs()[bridge]


def recipes():
    """A fixed 3 x 4 framing/web grid, balanced stays and varying stock sizes.

    Only failed fabrication / geometry / convergence may open another option.
    No response, bridge-specific champion recipe or safety label enters this design.
    """
    rows = []
    for i in range(N_SLOTS):
        frame = FRAMES[i % 3]
        web = WEBS[i % 4]
        stay = STAYS[(i % 3 + i % 4) % 3]
        haunch = 0 if frame == "uniform" else (180, 350, 450, 550)[i // 3]
        stock = dict(
            root=("root_140", "root_160", "root_120", "root_140_5",
                  "root_160", "root_140", "root_140_5", "root_180",
                  "root_120", "root_140", "root_160", "root_140_5")[i],
            mid=("mid_100_4", "mid_120", "mid_100", "mid_140")[i//3],
            outer=("outer_100", "outer_120", "outer_100_5")[(i//2) % 3],
            leg=("leg_100", "leg_140", "leg_120", "leg_160")[(i+i//4) % 4],
            web=("web_4", "web_8", "web_4")[(i+i//4) % 3],
            tie=("tie_80", "tie_60", "tie_100")[(i//2) % 3],
            seat=("seat_25", "seat_50", "seat_10", "seat_80")[(i+2*(i//4)) % 4],
            deck="deck_6082-T6" if i in (1, 2, 4, 7, 8, 11) else "deck_Q355B",
            grade="grade_Q460C" if i in (0, 2, 5, 7, 9, 10) else "grade_Q355B",
            bottom=("bottom_all", "bottom_ramps", "bottom_portal")[(i//2) % 3],
            bottom_zones="bottom_zones_none" if i in (1, 6, 11) else "bottom_zones_all",
            sway_zones="sway_zones_none" if i in (0, 5, 8) else "sway_zones_all",
            sway=("sway_12", "sway_4", "sway_100")[(i//4+i) % 3],
            stay_section="stay_section_40x40x4" if i % 2 else "stay_section_20x20x2")
        rows.append(dict(frame=frame, web=[web]*3, stay=stay, delta=haunch,
                         depth=(1900, 1800, 1850, 1700)[(i//3 + i % 3) % 4], stock=stock))
    return rows


def candidate_options(row):
    """Prefer the planned topology, then change only the conflicting zones."""
    yield row
    w = row["web"][0]
    compact = dict(row, depth=1900, delta=0 if row["frame"] == "uniform" else 180,
                   stock=dict(row["stock"], root="root_140", outer="outer_100",
                              mid="mid_100", leg="leg_120", stay_section="stay_section_40x40x4"))
    yield compact
    if row["frame"] != "uniform":
        compact = dict(compact, delta=100)
        yield compact
    for alternative in ([w, w, "x_brace"], ["x_brace", w, w], ["x_brace"]*3,
                        ["warren"]*3, ["pratt"]*3, ["k_brace", "x_brace", "warren"]):
        yield dict(compact, web=alternative)
    for stay in STAYS:
        for alternate in (row["web"], ["x_brace"]*3, ["warren"]*3, ["pratt"]*3):
            yield dict(compact, web=alternate, stay=stay)
    # Some surveyed toes leave no room for a deepened chord. Use a different
    # actual web/stay combination; never pass off a zero haunch as deepened.
    for stay in STAYS:
        for w in WEBS:
            yield dict(compact, frame="uniform", delta=0, web=[w]*3, stay=stay)


def build_spec(bridge, recipe):
    base, cap, envelope = brief(bridge)
    frame = "portal_straight" if recipe["frame"] == "uniform" else recipe["frame"]
    keys = ["framing_" + frame, "portal_stays_" + recipe["stay"],
            "tower_clash_clearance_on", "ballast_0",
            *[recipe["stock"][k] for k in sorted(recipe["stock"])]]
    spec = agent.apply_t3(base, keys)
    spec, _ = reconstruct.rewrite_framing_and_haunch(spec, recipe["frame"], recipe["delta"])
    spec, _ = reconstruct.rewrite_zonal_web_topology(spec, tuple(recipe["web"]))
    spec = replace(spec, depth=recipe["depth"])
    dsl.grammar(spec)
    return spec, cap, envelope


def _depth(shop):
    """Mean centreline spacing of actual upper/lower pairs, weighted by horizontal run."""
    modules = defaultdict(list)
    for p in shop["parts"]:
        if p["kind"] not in ("root chord", "mid chord", "outer chord"):
            continue
        a, b = reconstruct._centreline(p)
        key = tuple(round(float(v), 5) for v in (a[0], b[0], a[2]))
        modules[key].append((a[1] + b[1])/2)
    require(modules and all(len(v) == 2 for v in modules.values()), "unpaired shop chords")
    return float(np.average([abs(v[0]-v[1]) for v in modules.values()],
                            weights=[abs(b-a) for a, b, _ in modules]))


def describe(spec, data):
    """Dimensionless inputs from the cut list, beam graph and prescribed loads only."""
    layout, shop, _, g, _ = data
    span = float(spec.bridge.span)
    depth = _depth(shop)
    arms = g["arms"]
    chord = {"root chord", "mid chord", "outer chord"}
    lengths, inertias, area_sums = defaultdict(float), defaultdict(float), defaultdict(float)
    volume = weighted_E = axial = shear = lateral = 0.
    parts = {}
    for beam in g["beams"]:
        d = g["nodes"][beam["j"]-1] - g["nodes"][beam["i"]-1]
        length = float(np.linalg.norm(d))
        x, y, z = d/length
        area, iy, iz, _ = mechanics.md.section(beam["section"])
        E = beam["E_mpa"]
        kind = beam["kind"]
        volume += area*length
        weighted_E += area*length*E
        for k in (kind, "chords" if kind in chord else
                  "webs" if kind in ("vertical web", "gravity diagonal") else "other"):
            lengths[k] += length
            inertias[k] += length*(iy+iz)/2
            area_sums[k] += length*area
        if kind in chord:
            axial += E*area*length
        if kind == "gravity diagonal":
            shear += E*area*length*(x*y)**2
        if kind in ("sway X", "bottom X", "lower tie"):
            lateral += E*area*length
        if kind in ("portal leg", "portal stay"):
            # Subdivisions of the same fabricated member act in series.
            prev = parts.get((kind, beam["part"]), 0.)
            parts[kind, beam["part"]] = prev + length/(E*area)
    stiffness = defaultdict(float)
    for (kind, _), compliance in parts.items():
        stiffness[kind] += 1./compliance
    def mean_I(group):
        return inertias[group] / lengths[group]
    def area_ratio(group):
        return area_sums[group] / lengths[group] / 2500.
    # M2's stock rigid offsets have no finite rotational spring. The independent
    # DFM splice sensitivity study is not part of this mesh or the response.
    require(not g.get("rotational_springs"), "unsupported rotational spring model")
    spring = float(g["spring"])
    load = 1000*spec.rated_capacity_kn
    descriptors = dict(
        span_to_depth_ratio=span/depth,
        chord_web_inertia_ratio=mean_I("chords")/mean_I("webs"),
        stay_stiffness_ratio=stiffness["portal stay"]/stiffness["portal leg"],
        mass_ratio=g["kg"]/(0.4*span),
        material_stiffness_ratio=weighted_E/(volume*spec.registry()["Q355B"].E_mpa),
        depth_profile_factor=depth/spec.depth, splice_rotational_compliance=0.,
        span_scale=span/40000, cantilever_ratio=max(arms)/span,
        load_intensity_ratio=load/15000, rail_count=len(g["rails"]),
        gauge_ratio=(max(g["rails"])-min(g["rails"]))/span,
        arm_asymmetry=abs(arms[0]-arms[1])/span,
        seat_flexibility=250*load/(span*spring*len(g["supports"])) if spring else 0.,
        lateral_brace_ratio=lateral/axial, leg_inertia_ratio=mean_I("portal leg")/1e6,
        web_shear_ratio=shear/axial, root_area_ratio=area_ratio("root chord"),
        outer_area_ratio=area_ratio("outer chord"),
        tower_height_ratio=max(v["height"] for v in layout["sides"].values())/span,
        wind_load_ratio=max(abs(m["wind_n"]) for m in g["info"].values())/load)
    return {k: float(v) for k, v in descriptors.items()}


def prepare(bridge, recipe):
    """Assemble pre-solve descriptors and a fresh graph for either ablation arm."""
    try:
        spec, cap, envelope = build_spec(bridge, recipe)
        data = wave_a._prepare(spec, envelope)
    except (ValueError, AssertionError, StopIteration, IndexError) as exc:
        raise Ineligible("fabrication: " + str(exc)) from exc
    return spec, cap, data, describe(spec, data)


def solve(prepared, recipe, obs_id):
    """Independent full frame + T3 geometry + signed 24-state buckling screen."""
    started = perf_counter()
    spec, cap, data, descriptors = prepared
    layout, shop, items, g, sha = data
    try:
        basis = mechanics.factor(spec, g)
        stable = _stability_gate(g, basis)
        row, ctx = t3_physics.evaluate(spec, data, cap, adjoint=False, basis=basis)
    except (ArpackNoConvergence, np.linalg.LinAlgError, ValueError, ArithmeticError) as exc:
        raise Ineligible("convergence/geometry: " + str(exc)) from exc
    guard = row["l2"]["clash_guard"]
    if not (row["solver_converged"] and all(row["l2"]["flags"].values())
            and guard["zero_clash"] and guard["internal_mm3"] == guard["bridge_mm3"] == 0.):
        raise Ineligible("geometry: " + str(row["l2"]["flags"]) + str(guard["clashes"][:2]))
    require(row["physics_sha256"] == row["l2"]["physics_sha256"] == sha, "foreign T3 result")
    modes = ctx["modal"]
    require(len(modes["freq"]) == N_WALKING, "unexpected spectrum length, retain all modes")
    damping = {str(pct): (row["metrics"]["frf"] if pct == 2. else
                          screen.widened(g, modes["freq"], modes["modes"], pct))
               for pct in (1., 2., 3.)}
    try:
        state = extract_modal_state(spec, data, basis, m=N_WALKING, compute_consistent_kg=True,
                                    analysis=(row["metrics"], ctx["field"], modes))
    except (ArpackNoConvergence, np.linalg.LinAlgError) as exc:
        raise Ineligible("K_G convergence: " + str(exc)) from exc
    # Do not carry the several-MB shape field through the numerical adapter.
    del state["platform_modal_vectors"]
    for key in ("old_ritz_lambda_by_state", "max_compression_n_by_state"):
        del state["consistent_kg_audit"][key]
    design = mechanics.identity(spec, g, items).to_json().encode("utf-8")
    require(digest(design) == sha == state["physics_sha256"], "physical identity mismatch")
    record = dict(
        observation_id=obs_id, bridge_id=spec.name, topology_family=row["topology_family"],
        spec=asdict(spec), recipe=recipe, physics_sha256=sha, structural_graph_sha256=row["structural_graph_sha256"],
        physical_design_zlib_b64=base64.b64encode(zlib.compress(design)).decode("ascii"),
        load_sha256=mechanics.ac.seal([g["cases"], g["info"], g["settlement"]]),
        beam_grades=sorted({e["grade"] for e in g["beams"]}), mass_kg=g["kg"], mass_cap_kg=cap,
        descriptors=descriptors, modal_state=state, damping=damping, states=row["metrics"]["states"],
        **{k: row["metrics"][k] for k in ("rail_kn", "seat_kn", "k_nom", "k_105", "k_park")},
        stress_limit_mpa=250., t3_verified=row["verified"], t3_failures=row["failures"],
        t3_ratios=row["ratios"], t3_ritz_lambda_cr=row["lambda_cr"], geometry_flags=row["l2"]["flags"],
        clearance=row["l2"]["clearance"], clash_guard=guard, stability=stable,
        solver_converged=row["solver_converged"], zero_clash_verified=guard["zero_clash"],
        solve_seconds=perf_counter()-started, engineering_release=False)
    record = json.loads(mechanics.ac.encode(record))
    obs, = ingest([record])
    record["mechanically_safe"] = obs.is_mechanically_safe()
    record["payload_sha256"] = seal_payload(record)
    verify_record(record, obs)
    return record, obs


def _pack_loads(prepared, row):
    spec, cap, data, descriptors = prepared
    g = data[3]
    require(row["physics_sha256"] == data[-1] and row["mass_cap_kg"] == cap
            and row["descriptors"] == descriptors
            and row["structural_graph_sha256"] == t3_physics.graph_sha256(spec),
            "pre-solve reconstruction mismatch")
    return pack_load_book(mechanics.ac.encode([g["cases"], g["info"], g["settlement"]]),
                          row["load_sha256"])


def build_doe(folder, *, resume=False):
    """Checkpoint after every accepted design. A partial ledger is never a result."""
    path = folder / DOE_NAME
    checkpoint = folder / "l4_b_doe.partial.json"
    books = {}
    payload = dict(schema="L4-B-DOE-1", head=HEAD, records=[], exclusions=[],
                   engineering_release=False, recipe_plan_sha256=canonical_sha256(recipes()))
    if resume and (checkpoint.exists() or path.exists()):
        saved = json.loads((checkpoint if checkpoint.exists() else path).read_bytes())
        for key in ("schema", "head", "engineering_release", "recipe_plan_sha256"):
            require(payload[key] == saved[key], "wrong DOE checkpoint")
        if not checkpoint.exists() and "load_books_xz_b64" in saved:
            verify_doe(saved)
            print(f"Verified completed DOE with {len(saved['records'])} records", flush=True)
            return saved
        if not checkpoint.exists():
            require(saved["ledger_sha256"] == canonical_sha256(
                [[r["payload_sha256"] for r in saved["records"]], saved["exclusions"]]),
                "unsealed solver ledger")
        for rec, obs in zip(saved["records"], ingest(saved["records"]), strict=True):
            verify_record(rec, obs)
        payload = saved
    records = payload["records"]
    seen = {r["physics_sha256"] for r in records}
    for bridge in BRIDGES:
        used = {(r["spec"]["framing_mode"], tuple(r["spec"]["web_topology"]), r["spec"]["portal_stays"])
                for r in records if r["bridge_id"] == bridge}
        for slot, plan in enumerate(recipes()):
            obs_id = f"{bridge}-D{slot+1:02d}"
            if any(r["observation_id"] == obs_id for r in records):
                continue
            tried = set()
            for recipe in candidate_options(plan):
                topology = (recipe["frame"], tuple(recipe["web"]), recipe["stay"])
                key = canonical_sha256(recipe)
                if key in tried or topology in used:
                    continue
                tried.add(key)
                started = perf_counter()
                try:
                    prepared = prepare(bridge, recipe)
                    if prepared[2][-1] in seen:
                        raise Ineligible("duplicate physical identity")
                    # Cheap rejection only. Every admission still receives the entire T3 guard.
                    parts = prepared[2][1]["parts"]
                    web_guard = clash_guard.clash_guard([p for p in parts if p["kind"] in (
                        "vertical web", "gravity diagonal", "root chord", "mid chord", "outer chord")])
                    if not web_guard["zero_clash"]:
                        raise Ineligible("web clash: " + str(web_guard["clashes"][:1]))
                    rec, _ = solve(prepared, recipe, obs_id)
                except Ineligible as exc:
                    payload["exclusions"].append(dict(observation_id=obs_id, recipe=recipe,
                                                      reason=str(exc), engineering_release=False))
                    print("exclude", obs_id, recipe["web"], str(exc)[:150], flush=True)
                    continue
                records.append(rec)
                books[obs_id] = _pack_loads(prepared, rec)
                used.add(topology)
                seen.add(rec["physics_sha256"])
                publish(checkpoint, json_bytes(payload))
                print(f"DOE {len(records):3d} {obs_id} {topology} {perf_counter()-started:.1f}s", flush=True)
                break
            else:
                raise ValueError(f"no eligible topology for {obs_id}")
    payload["ledger_sha256"] = canonical_sha256([[r["payload_sha256"] for r in records], payload["exclusions"]])
    # Checkpoints carry the original load SHA-256 without rewriting megabytes
    # of vectors per step. For resumed observations rebuild inputs only, then
    # require byte identity before preserving the original solver record.
    for i, row in enumerate(records, 1):
        oid = row["observation_id"]
        if oid not in books:
            books[oid] = _pack_loads(prepare(row["bridge_id"], row["recipe"]), row)
            if i % N_SLOTS == 0:
                print(f"Matched original M2 load books {i}/{len(records)}", flush=True)
    payload.update(load_books_xz_b64=books, recipe_plan=recipes())
    verify_doe(payload)
    publish(path, json_bytes(payload))
    if checkpoint.is_file() and not checkpoint.is_symlink():
        checkpoint.unlink()
    return payload
