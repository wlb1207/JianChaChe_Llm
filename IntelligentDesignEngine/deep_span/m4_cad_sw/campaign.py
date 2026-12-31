"""Graph-side inputs. No COM, CAD kernel, native analysis or solver startup here."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace

import numpy as np

from ..m1_physics import ssot_audit
from ..m1_physics import graph_dsl as dsl
from ..m2_core import mechanics
from ..mfg.mfg_assembly import Shop
from .compiler import PreflightError, _canonical_cut_list, _compile_inventory, compile_level3_graph_to_sw_ir
from .schema import DEFAULT_WORKSPACE_ROOT, MATERIALS, canonical_sha256, require_non_c_drive_path


def _plate_pair_points(y, z):
    return [(y+i, z+j) for i in (-36., 36.) for j in (-68., 68.)]


def _flange(shop, x, y, z, height, sign, material):
    """M20 end-plate stock dimensions and hole pattern from mfg_assembly.splice."""
    p = shop.plate(8, "bolted splice flange", x-9+sign*9, y-height/2, z-102,
                   18, height, 204, joint="M20", mat=material)
    p["bores"] = [(x-20, a, b, 40, 11) for a, b in _plate_pair_points(y, z)]
    from ..mfg.norm_gates import flange_gate
    flange_gate(p)
    return p


def _decorate(rows, prefix):
    for i, p in enumerate(rows, 1):
        p.update(id=f"{prefix}{i:05d}", rho_t_mm3=MATERIALS[p["material"]]*1e-12,
                 zone="portal" if p["group"].startswith("03") else "splice")
    return rows


def _fixture(design_id, parts, run_id, kind, **metadata):
    """The fixture's provenance is its own specified contacts and stock, without a vehicle graph."""
    cut_list = _canonical_cut_list(parts)
    anchor, *others = (p["id"] for p in cut_list)
    graph = {"design_id": design_id, "datum": anchor, "engineering_release": False,
             "nodes": [{k: row[k] for k in ("id", "kind", "material", "shape")} for row in cut_list],
             "interfaces": [[anchor, other] for other in others]}
    inventory = {"parts": cut_list, "engineering_release": False}
    source = dict(kind=kind, fixture_graph=graph, coupon=inventory, physics="solid inventory",
                  engineering_release=False, **metadata)
    tags = dict(framing_mode="fixture", web_topology={}, portal_stays="none", interface_lock=False,
                material_zones={p["id"]: p["material"] for p in cut_list})
    return _compile_inventory(design_id, parts, {}, tags, canonical_sha256(graph),
                              canonical_sha256(inventory), require_non_c_drive_path(DEFAULT_WORKSPACE_ROOT),
                              2., run_id, source)


def interference_control_manifest(run_id=""):
    """Independent positive control. A probe overlaps one I-flange by 80 x 50 x 2 mm."""
    shop = Shop()
    shop.sweep(3, "compact header", (0,0,0), (450,0,0), (0,100,0), (0,0,160), "I", 8,
               mat="304_SS")
    shop.sweep(1, "box extension", (450,0,0), (300,0,0), (0,100,0), (0,0,160), "BOX", 6,
               mat="6061-T6")
    shop.plate(9, "intersection probe", 50,-25,-90,80,50,12,mat="G10")
    parts = _decorate(shop.parts, "C")
    return _fixture("INTERFERENCE_CONTROL", parts, run_id, "positive interference control",
                    expected_volume_mm3=8000, expected_pairs=1)


def smoke_manifest(run_id=""):
    """Small controlled coupon. All three bodies touch. The through holes lie outside the tube."""
    shop = Shop()
    shop.sweep(3, "compact header", (-618, 0, 0), (600, 0, 0), (0, 160, 0),
               (0, 0, 80), "RHS", 8, mat="Q355B")
    shop.plate(9, "steel plate", -618, -92, -50, 600, 12, 100, mat="Q460C")
    _flange(shop, 0, 0, 0, 160, -1, "Q355B")
    parts = _decorate(shop.parts, "S")
    return _fixture("SMOKE_3", parts, run_id, "three-part dimensional coupon")


def compound_manifest(run_id=""):
    """Off-axis, non-parallel physical cap witness for the second local gradient."""
    shop = Shop()
    shop.sweep(3, "compact header", (0,0,-150), (0,0,300), (80,0,0),
               (0,60,0), "RHS", 5, mat="Q355B")
    shop.parts[0]["end_planes"] = [((0.,0.,-150.),(.25,-.38,-1.)),
                                   ((0.,0.,150.),(.42,-.18,1.))]
    return _fixture("COMPOUND_CAP", _decorate(shop.parts,"A"), run_id, "3D end-plane coupon")


def transport_inventory(parts, layout):
    """Validate R1's supplied hardware without adding or replacing a single solid."""
    try:
        transport = ssot_audit.audit_transport(parts, layout)
        hardware = ssot_audit.audit_flanges(parts)
    except (ValueError, KeyError, IndexError) as exc:
        raise PreflightError(f"Invalid R1 transport split or flange: {exc}") from exc
    stations = sorted({float(p["flange_station_mm"]) for p in parts
                       if p["kind"] == "bolted splice flange"})
    return dict(transport, hardware=hardware, stations_mm=[s["x_mm"] for s in transport["splits"]],
                joint_stations_mm=stations, M20_bolts=hardware["m20"], flanges=hardware["flanges"],
                source="R1 intact paired flanges, PL10 ribs and drilled M20 stacks")


def vehicle_inputs():
    from ..l4_physics import run_l4_physics_verify as wave
    short = wave.agent.apply_t3(wave.protocol.brief("F02")[0], [
        "ballast_0", "framing_portal_straight", "web_topology_warren", "portal_stays_none",
        "tower_clash_clearance_on", "deck_Q355B"])
    fish, wide = dsl.level3_fleet()[:2]
    fish, _ = dsl.rewrite_zone_material_and_joints(fish, "deck_walkway", "6082-T6")
    # A paired standard-size stay seats inside the 80 mm leg and chord.
    # The auxiliary Z restraint is part of the graph and the takeoff.
    fish, _ = dsl.rewrite_anti_sway_z(fish,section=(80,80,6),stay_section=(80,60,5))
    # The second mode is just below the contractual band. Keep the same
    # chord envelope and carry the larger midspan wall through both ends.
    fish = replace(fish,root=fish.mid,outer=fish.mid,leg=fish.mid,root_depth_delta_mm=200)
    from .r2_physics import profile
    custom,envelope = profile("raw")
    return ((short, None, False), (wide, None, False), (fish, None, True),
            (custom, envelope, False))


def vehicle_manifest(spec, envelope=None, bolted=False, run_id="", *, corrosion_env=None, contract=None):
    from ..l4_physics.custom_envelope import stock_custom_profile

    with stock_custom_profile(envelope) if envelope else nullcontext():
        layout, shop, stock, graph, physics = mechanics.prepare(spec)
    rows = [p for p in shop["parts"] if not p["group"].startswith(("10_", "11_"))]
    details = {"kind": "Level3Graph", "stock": dsl.stock_record(spec),
               "graph_nodes": len(graph["nodes"]), "graph_beams": len(graph["beams"]),
               "stock_net_kg": float(sum(p["total_mass_kg"] for p in stock)),
               "safety_weight": graph["safety_weight"],
               "stock_cut_list_sha256": canonical_sha256(_canonical_cut_list(rows)),
               "physics": "M2 mechanics.prepare R1, net of intersecting drills",
               "span_mm": spec.bridge.span, "engineering_release": False}
    if envelope:
        # The stock parser recenters on the rail datum. Verify the complete profile up to translation.
        outline = np.asarray(layout["contours"][0])
        delta = outline-np.asarray(envelope.polyline)
        if not np.allclose(delta, delta[0], rtol=0., atol=1e-6):
            raise PreflightError("Custom section did not reach the fabrication layout")
        for obstacle in envelope.obstacles:
            if not any(np.shape(c) == np.shape(obstacle) and
                       np.allclose(np.asarray(c)-delta[0], obstacle, rtol=0., atol=1e-6) for c in layout["contours"][1:]):
                raise PreflightError("Custom obstacle missing from layout")
        details.update(envelope=envelope.record(), layout_delta_mm=delta[0].tolist(),
                       layout_contours_mm=[np.asarray(c).tolist() for c in layout["contours"]])
    if layout.get("ssot") or bolted:
        details["transport"] = transport_inventory(rows, layout)
        details["rails_mm"] = list(map(float, layout["rails"]))
        details["modules_mm"] = [[float(a), float(b), bool(steps)]
                                  for a, _, b, _, steps in dsl.h.modules(layout)]
        details["parts_sha256"] = dsl.seal(shop)
    model=compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"], physics_sha256=physics,
                                        run_id=run_id, source_details=details,
                                        corrosion_env=corrosion_env, contract=contract)
    if abs(model.expected_mass_kg-graph["kg"])>1.e-6:
        raise PreflightError("vehicle mass differs from FEA")
    measured=model.preflight_summary["safety_modules_summary"]
    for key,datum in graph["safety_modules_summary"].items():
        if measured[key]["count"]!=datum["count"] or abs(measured[key]["mass_kg"]-datum["mass_kg"])>1.e-6:
            raise PreflightError("safety module mass differs from FEA "+key)
    return model


def export_manufacturing_pack(spec, output_dir, envelope=None, *, corrosion_env=None, contract=None):
    """Offline route. Retains the R2 native STEP provenance gate for live work."""
    from .mfg_pack import export_manufacturing_pack as export
    from .schema import SwAssemblyManifest
    if isinstance(spec, SwAssemblyManifest):
        if corrosion_env is not None or contract is not None:
            raise ValueError("supply coating requirements before sealing the manifest")
        model = spec
    else:
        model = vehicle_manifest(spec, envelope, corrosion_env=corrosion_env, contract=contract)
    return export(model,output_dir)


def reference_manifest(vehicle, rows):
    """Keep rail/bridge inventory outside the mass model and outside the vehicle BOM."""
    from .hierarchy import REF
    from ..mfg.bridge_reference import check_reference_section
    refs = [p for p in rows if p["group"].startswith(("10_", "11_"))]
    section = check_reference_section(refs)
    tags = dict(framing_mode="reference", web_topology={}, portal_stays="none",
                interface_lock=True, material_zones={p["id"]: p["material"] for p in refs})
    return _compile_inventory(
        REF, refs, {}, tags, vehicle.structural_graph_sha256, vehicle.physics_sha256,
        require_non_c_drive_path(DEFAULT_WORKSPACE_ROOT), 2., "",
        dict(kind="reference", source=vehicle.cut_list_sha256, section=section, engineering_release=False),
        reference_parent=vehicle)


def r2_manifests(key, run_id=""):
    """Bind all vehicle and reference occurrences to the reimported STEP inventory."""
    from . import r2_physics as r
    from .evidence import stock_evidence, _transport_evidence
    from .hierarchy import build_package
    spec, env = r.profile(key)
    vehicle = vehicle_manifest(spec, env, run_id=run_id)
    source = vehicle.preflight_summary["source_details"]
    v4_docs = r.Path(__file__).resolve().parents[3] / "docs" / "v4_flagships"
    docs_dir = r.DOCS
    if (v4_docs / f"{key}_m2.json").is_file():
        v4_rec = r.ac.read(v4_docs / f"{key}_m2.json")
        if v4_rec.get("physics_sha256") == vehicle.physics_sha256:
            docs_dir = v4_docs
    record = r.ac.read(docs_dir/(key+"_m2.json"))
    proof = r.ac.read(docs_dir/(key+"_occt.json"))
    step = r.Path(proof["step"])
    root = step.parent
    if not (vehicle.physics_sha256 == record["physics_sha256"] == proof["physics_sha256"]
            and source["parts_sha256"] == record["parts_sha256"] == proof["occt"]["parts_sha256"]
            == r.ac.sha(root/"parts.json") and proof["occt"]["step_sha256"] == r.ac.sha(step)
            and proof["occt"]["cut_sha256"] == r.ac.sha(root/"cut.json")
            and not record["failures"] and not proof["isolated"] and not proof["route_hits"]
            and proof["sizes"] == [len(vehicle.instances)] and all(proof["endpoints"])
            and proof["occt"]["internal_mm3"] == proof["occt"]["bridge_mm3"]
            == proof["occt"]["reference_reference_mm3"] == 0.):
        raise PreflightError("R2 physics, cut list or STEP provenance mismatch")
    rows = r.ac.read(root/"parts.json")["parts"]
    reference = reference_manifest(vehicle, rows)
    inserts = len({p["survey_index"] for p in rows if p["group"].startswith("11_")
                   and p["kind"]!="concrete"})
    if (sum(i.kind=="concrete" for i in reference.instances)!=1 or
            inserts!=len(record["contours"])-1 or
            (env is not None and inserts!=len(spec.bridge.obstacles))):
        raise PreflightError("Duplicated or omitted survey inserts")
    cut = r.ac.read(root/"cut.json")
    index = r.ac.read(root/"index.json")
    if index["input"] != record["parts_sha256"] or index["step"] != proof["occt"]["step_sha256"]:
        raise PreflightError("Foreign STEP index")
    boxes = {p["id"]:p["box"] for p in index["rows"]}
    for model, category in ((vehicle, "items"), (reference, "references")):
        table = {p["id"]:p for p in cut[category]}
        templates = {p.part_key:p for p in model.parts}
        stock_evidence(model)
        if len(table) != len(cut[category]) or set(table) != {i.instance_id for i in model.instances}:
            raise PreflightError("Missing, duplicated or extra part in "+category)
        for i in model.instances:
            item = table[i.instance_id]
            p = templates[i.part_key]
            if not (item["kind"] == p.kind and item["material"] == p.material_grade
                    and abs(p.volume_mm3/item["volume_mm3"]-1.) < 2.e-7
                    and np.allclose(i.world_bounds_mm, boxes[i.instance_id], rtol=0, atol=.001)):
                raise PreflightError("STEP inventory mismatch "+i.instance_id)
    if abs(vehicle.expected_mass_kg-record["metrics"]["kg"]) > 1e-4:
        raise PreflightError("Net mass does not equal R1 takeoff")
    _transport_evidence(vehicle)
    return vehicle, reference, build_package(vehicle, reference)
