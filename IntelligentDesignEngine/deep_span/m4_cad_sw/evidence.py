"""Seal real close/reopen evidence and link the original E-drive viewport captures."""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import uuid

from .schema import (DEFAULT_EXPORTS_DIR, DEFAULT_MODELS_DIR, DEFAULT_TMP_DIR, MATERIALS,
                     SW_EXE, SW_PYTHON, SwAssemblyManifest,
                     cad_path, canonical_json, canonical_sha256)


def digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def file_record(path):
    path = Path(path)
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or empty artifact {path}")
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest(path)}


def verify_views(views):
    """Losslessly transcode SaveBMP output and reject empty or clipped full views."""
    from PIL import Image, ImageChops, ImageStat

    expected = {"iso", "front", "detail"}
    if set(views) != expected:
        raise ValueError("Three distinct native views are required")
    results = {}
    for name, entry in views.items():
        source = cad_path(entry["bmp"], DEFAULT_EXPORTS_DIR, ".bmp")
        target = cad_path(source.with_suffix(".png"), DEFAULT_EXPORTS_DIR, ".png")
        with Image.open(source) as im:
            if im.format != "BMP" or im.width < 1600 or im.height < 900:
                raise ValueError(f"Missing high-resolution native capture {source.name}")
            pixels = im.convert("RGB")
            distance = ImageChops.difference(pixels, Image.new("RGB", pixels.size, (246,249,250)))
            mask = distance.convert("L").point(lambda x: 255 if x > 45 else 0)
            bbox = mask.getbbox()
            count = mask.histogram()[255]
            if not bbox or count < .003*im.width*im.height or min(ImageStat.Stat(pixels).stddev) < 5:
                raise ValueError(f"Blank or low contrast view {source.name}")
            x0, y0, x1, y1 = bbox
            if name != "detail" and (min(x0, y0, im.width-x1, im.height-y1) < 3 or
                                      x1-x0 < .32*im.width or y1-y0 < .045*im.height):
                raise ValueError(f"Clipped or undersized model in {source.name}: {bbox}")
            if not target.exists():
                pixels.save(target, format="PNG")
            with Image.open(target) as png:
                if png.format != "PNG" or pixels.size != png.size or ImageChops.difference(
                        png.convert("RGB"), pixels).getbbox():
                    raise ValueError(f"PNG does not match original CAD pixels: {target}")
            results[name] = dict(file_record(target), size_px=im.size, bounds_px=bbox,
                                 foreground_px=count, focus_instance_id=entry["focus_instance_id"],
                                 source_bmp_sha256=digest(source))
    if len({r["sha256"] for r in results.values()}) != 3:
        raise ValueError("Duplicate viewport image detected")
    return results


def _atomic_text(path, value, encoding="utf-8"):
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(value, encoding=encoding)
    tmp.replace(path)


def _publish_images(views, docs):
    """Both names refer to the same file on E. The CAD export remains the authoritative source."""
    folder = docs / "screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    if folder.resolve().drive.upper() != "E:" or folder.resolve() != folder.absolute():
        raise ValueError("Screenshot publication requires the local E volume")
    published = {}
    for key, image in views.items():
        source = Path(image["path"])
        target = folder / source.name
        if not target.exists() or not target.samefile(source):
            temp = folder / f".{source.name}.{uuid.uuid4().hex[:6]}.tmp"
            os.link(source, temp)
            temp.replace(target)
        if not target.samefile(source) or digest(target) != image["sha256"]:
            raise ValueError(f"Screenshot publication mismatch: {target.name}")
        published[key] = dict(image, relative_path=f"screenshots/{target.name}")
    return published

def _verify_seal(obj, field):
    payload = dict(obj)
    if payload.pop(field) != canonical_sha256(payload):
        raise ValueError(f"Invalid {field}")
    if obj.get("engineering_release") is not False:
        raise ValueError("Release drift in sealed record")


def _step_record(path):
    record = file_record(path)
    with Path(path).open("rb") as source:
        header = source.read(1024)
        source.seek(0)
        solids = refs = 0
        for line in source:
            solids += line.count(b"MANIFOLD_SOLID_BREP")
            refs += line.count(b"NEXT_ASSEMBLY_USAGE_OCCURRENCE")
        source.seek(max(0, record["bytes"]-256))
        if b"ISO-10303-21;" not in header or b"END-ISO-10303-21;" not in source.read():
            raise ValueError("STEP exchange file delimiters missing")
    return dict(record, manifold_solid_breps=solids, assembly_occurrences=refs)


def _check_provenance(manifest, folder, result):
    """Reconcile three independent records before deriving any status or publishing a view."""
    native = json.loads((folder/"readback.json").read_text("utf-8"))
    supervisor = json.loads((folder/"supervisor.json").read_text("utf-8"))
    if (any(result.get(k) != v for k, v in native.items()) or
            result != supervisor or native.get("engineering_release") is not False):
        raise ValueError("Supervisor, native record and publication input disagree")
    facts = manifest.preflight_summary["source_details"]
    stock = facts.get("stock", facts.get("fixture_graph"))
    if (stock is None and "coupon" not in facts) or (
            stock is not None and canonical_sha256(stock) != manifest.structural_graph_sha256):
        raise ValueError("Structural source does not match manifest")
    if "coupon" in facts and (canonical_sha256(facts["coupon"]) != manifest.physics_sha256 or
                              canonical_sha256(facts["coupon"]["parts"]) != manifest.cut_list_sha256):
        raise ValueError("Fixture stock does not match its physical inventory")
    if "transport" in facts:
        spec = facts["transport"]
        counts = {kind: sum(p.instance_count for p in manifest.parts if p.kind == kind)
                  for kind in ("bolted splice flange", "M20 shank", "bolt head", "hex nut")}
        if (max(spec["segment_lengths_mm"]) > 12500.000001 or
                counts.pop("bolted splice flange") != spec["flanges"] or
                set(counts.values()) != {spec["M20_bolts"]} or
                any(p.bore_count != 4 or any(d != 22 or h != 18 for _, _, d, h in p.holes_mm)
                    for p in manifest.parts if p.kind == "bolted splice flange")):
            raise ValueError("Transport stock, bolt counts or drilled flange geometry differ")
    return stock is not None


def integrate_stock(part):
    """Reconstruct net volume solely from the fabrication loops, cap equations and drills."""
    if part.section_profile == "ROUND":
        radius = part.section_height_mm / 2
        void = max(radius - part.wall_thickness_mm, 0.)
        gross = math.pi * (radius**2 - void**2) * part.extrusion_mm
    else:
        # Integrate the two cap equations over independent XY loops and holes.
        slopes_y = getattr(part, "miter_slopes_y", (0., 0.))
        slope_y = slopes_y[1]-slopes_y[0]
        slope = part.miter_slopes[1] - part.miter_slopes[0]
        gross = 0.
        for index, loop in enumerate(part.contours_mm):
            terms = []
            for (a, b), (c, d) in zip(loop, (*loop[1:], loop[0])):
                terms.append((a*d-b*c) * (part.extrusion_mm/2 + (slope*(a+c)+slope_y*(b+d))/6))
            gross += (-1 if index else 1) * abs(math.fsum(terms))
    drills = {}
    for x, y, diameter, depth in part.holes_mm:
        drills.setdefault((x,y), []).append((depth, diameter/2))
    removal = 0.
    for rings in drills.values():
        last = 0.
        for depth in sorted({z for z,_ in rings}):
            radius = max(r for z,r in rings if z >= depth)
            removal += math.pi * radius**2 * (depth-last)
            last = depth
    return gross, removal


def stock_evidence(manifest):
    masses, chips = [], []
    worst = 0.
    for p in manifest.parts:
        gross, loss = integrate_stock(p)
        net = gross-loss
        worst = max(worst, abs(net - p.volume_mm3))
        if (not math.isclose(net, p.volume_mm3, rel_tol=2e-7, abs_tol=.002)
                or not math.isclose(loss, p.removed_volume_mm3, rel_tol=1e-8, abs_tol=.0001)):
            raise ValueError(f"Independent stock integration failed on {p.part_key}: {net} vs {p.volume_mm3}")
        factor = MATERIALS[p.material_grade] * p.instance_count * 1e-9
        masses.append(net*factor)
        chips.append(loss*factor)
    kg = math.fsum(masses)
    if abs(kg-manifest.expected_mass_kg) > .0001:
        raise ValueError(f"Independent stock mass differs from the cut list by {kg-manifest.expected_mass_kg} kg")
    return dict(engineering_release=False, integrated_net_kg=kg, drilled_kg=math.fsum(chips),
                max_volume_difference_mm3=worst, basis="local cap integration with nested coaxial bore unions")


def _transport_evidence(manifest):
    """Check removable joint stacks in IR coordinates, independently of native interference."""
    spec = manifest.preflight_summary["source_details"].get("transport")
    if not spec:
        return None
    stations = spec["stations_mm"]
    joints = spec["joint_stations_mm"]
    lengths = spec["segment_lengths_mm"]
    parts = {p.part_key: p for p in manifest.parts}
    fixed = [i for i in manifest.instances if i.kind != "M20 shank"]
    max_length = max(p.length_mm for p in manifest.parts)
    edges = [min(i.world_bounds_mm[0][0] for i in fixed), *stations,
             max(i.world_bounds_mm[1][0] for i in fixed)]
    stock_lengths = [b-a for a, b in zip(edges, edges[1:])]
    if (len(stock_lengths) != len(lengths) or
            any(abs(a-b) > .001 for a, b in zip(stock_lengths, lengths)) or
            max(*stock_lengths, max_length) > 12500.000001):
        raise ValueError("Vehicle extents or part lengths exceed the transport contract")
    stacks, crossings = {}, []
    for station in stations:
        cross = [i for i in manifest.instances
                 if i.world_bounds_mm[0][0]+.001 < station < i.world_bounds_mm[1][0]-.001]
        if not cross or any(i.kind != "M20 shank" for i in cross):
            raise ValueError(f"Non-removable stock crosses split {station}")
        crossings.append({"x_mm": station, "removable_shanks": [i.instance_id for i in cross]})
    relevant = ("M20 shank", "bolt head", "bolted splice flange", "hex nut")
    for i in manifest.instances:
        if i.kind not in relevant:
            continue
        t = i.transform_4x4
        if abs(abs(t[0][2])-1.) > 1e-8:
            raise ValueError(f"Transverse bolt axis {i.instance_id}")
        p = parts[i.part_key]
        station = min(joints, key=lambda x: abs(x-t[0][3]))
        lo, hi = (b[0] for b in i.world_bounds_mm)
        locations = ((0., 0., p.section_height_mm, p.extrusion_mm),) if i.kind == "M20 shank" else p.holes_mm
        for x, y, dia, depth in locations:
            if abs(depth-(hi-lo)) > .001 or dia != (22. if i.kind == "bolted splice flange" else 20.):
                raise ValueError(f"Wrong bore depth or diameter on {i.instance_id}")
            yz = tuple(round(t[r][3]+x*t[r][0]+y*t[r][1], 5) for r in (1,2))
            stacks.setdefault((station, *yz), []).append((lo, hi, i.kind, i.instance_id))
    if len(stacks) != spec["M20_bolts"] or any(
            len(row["removable_shanks"]) != 16 for row in crossings):
        raise ValueError("Different number of fastener axes and removable shanks")
    for axis, pieces in stacks.items():
        shanks = [v for v in pieces if v[2] == "M20 shank"]
        body = sorted(v for v in pieces if v[2] != "M20 shank")
        if (len(shanks) != 1 or [v[2] for v in body] != [
                "bolt head", "bolted splice flange", "bolted splice flange", "hex nut"]
                or abs(body[1][1]-axis[0]) > .001 or shanks[0][0] > body[0][0]+.001
                or shanks[0][1] < body[-1][1]-.001
                or any(abs(a[1]-b[0]) > .001 for a, b in zip(body, body[1:]))):
            raise ValueError(f"Misaligned fastener axes or incomplete bolt assembly at {axis}")
    return dict(engineering_release=False, stations=crossings, segment_extents_mm=stock_lengths,
                maximum_member_length_mm=max_length, coaxial_fasteners=len(stacks),
                nominal_radial_clearance_mm=1., basis="manifest geometry, compare reopened pose and body drift")


def _check_part(part, item, path):
    reference = {name: value for name, value, _ in part.semantic_dimensions}
    if item["save"]["bytes"] != path.stat().st_size or item["save"]["error_mask"]:
        raise ValueError(f"Native save size or error flag changed on {part.part_key}")
    for measurement in (item, item["reopened"]):
        actual = measurement["dimensions_mm"]
        if reference.keys() != actual.keys() or not all(
                math.isclose(actual[k], v, abs_tol=.001) for k, v in reference.items()):
            raise ValueError(f"Unverified semantic dimensions on {part.part_key}")
        if (measurement["grade"] != part.material_grade or
                Path(measurement["database"]).stem != "structural_grades" or
                not math.isclose(measurement["density_kg_m3"], part.density_kg_m3, rel_tol=1e-6) or
                not math.isclose(measurement["volume_mm3"], part.volume_mm3, rel_tol=2e-5, abs_tol=.02)):
            raise ValueError(f"Material or solid volume drift on {part.part_key}")
    return len(reference)


def _summarize(manifest, result, docs):
    # JSON arrays may still be tuples in a freshly completed in-memory result.
    result = json.loads(canonical_json(result))
    if (result.get("error") or result.get("engineering_release") is not False or
            result.get("returncode") != 0 or result["manifest_sha256"] != manifest.manifest_sha256):
        raise ValueError(f"No completed, attributable live result for {manifest.design_id}")
    folder = cad_path(result["folder"], DEFAULT_EXPORTS_DIR)
    traced = _check_provenance(manifest, folder, result)
    audit = result["audit"]
    _verify_seal(audit, "audit_sha256")
    data = audit["observations"]
    session = data["session"]
    expected = manifest.custom_properties_map()
    observed = audit["actual_properties"]
    if session["display_version"] != "26.100.5031" or not audit["reopened_from_disk"]:
        raise ValueError("Native reopen not proven")
    keys = ("structural_graph_sha256", "cut_list_sha256", "physics_sha256", "manifest_sha256")
    matches = {k: (len(expected[k]) == 64 and expected[k] == observed.get(k)) for k in keys}
    if observed.get("engineering_release") != "false":
        raise ValueError("Missing permanent release lock")
    source = SwAssemblyManifest.from_json((folder/"manifest.json").read_text("utf-8"))
    if source.to_json() != manifest.to_json():
        raise ValueError("Saved manifest differs from compiler output")
    plan_path = folder/f"{manifest.design_id}.sw_build_plan.json"
    plan = json.loads(plan_path.read_text("utf-8"))
    _verify_seal(plan, "build_plan_sha256")
    if plan["manifest_sha256"] != manifest.manifest_sha256:
        raise ValueError("Build plan references another manifest")
    images = verify_views(data["views"])
    if docs is not None:
        images = _publish_images(images, docs)
    dimension_count = 0
    part_files = {}
    errors, warnings, measured_kg = [], [], []
    for part in manifest.parts:
        path = cad_path(part.part_path, DEFAULT_MODELS_DIR, ".SLDPRT")
        item = data["parts"][part.part_key]
        dimension_count += _check_part(part, item, path)
        measured_kg.append(item["reopened"]["mass_kg"] * part.instance_count)
        part_files[part.part_key] = dict(file_record(path), instances=part.instance_count,
                                         profile=part.section_profile, grade=part.material_grade)
        errors.append(item["rebuild"]["error_count"])
        warnings.append(item["rebuild"]["warning_count"])
    mass_proof = stock_evidence(manifest)
    mass_proof["reopened_parts_kg"] = math.fsum(measured_kg)
    mass_proof["by_grade"] = {}
    for grade in sorted({p.material_grade for p in manifest.parts}):
        group = [p for p in manifest.parts if p.material_grade == grade]
        material = [data["parts"][p.part_key]["reopened"] for p in group]
        density = [value["density_kg_m3"] for value in material]
        mass_proof["by_grade"][grade] = dict(
            parts=len(group), instances=sum(p.instance_count for p in group),
            minimum_density_kg_m3=min(density), maximum_density_kg_m3=max(density),
            measured_kg=math.fsum(p.instance_count*v["mass_kg"] for p,v in zip(group, material)))
    if not math.isclose(mass_proof["reopened_parts_kg"], audit["actual_mass_kg"], rel_tol=1e-7):
        raise ValueError("Reopened part measurements do not account for assembly mass")
    original = cad_path(manifest.assembly_file, DEFAULT_MODELS_DIR, ".SLDASM")
    step = _step_record(cad_path(manifest.step_export_file, DEFAULT_EXPORTS_DIR, ".STEP"))
    step_matches = (step["manifold_solid_breps"] == len(part_files) and
                    step["assembly_occurrences"] == len(manifest.instances))
    files = {"parts": part_files, "assembly": file_record(original), "step": step,
             "material_library": file_record(original.parent/"structural_grades.sldmat"),
             "manifest": file_record(folder/"manifest.json"), "build_plan": file_record(plan_path),
             "events": file_record(folder/"events.jsonl"), "readback": file_record(folder/"readback.json"),
             "supervisor": file_record(folder/"supervisor.json"), "pictures": images}
    from xml.etree import ElementTree as et
    grades = et.parse(files["material_library"]["path"])
    if {n.get("name"): float(n.find("physicalproperties/DENS").get("value"))
            for n in grades.iter("material")} != MATERIALS:
        raise ValueError("Unexpected material database")
    if (data["assembly_save"]["bytes"] != files["assembly"]["bytes"] or
            data["step"]["bytes"] != step["bytes"] or
            data["assembly_save"]["error_mask"] or data["step"]["error_mask"]):
        raise ValueError("Native assembly or STEP does not match the observed save")
    raw_events = [json.loads(s) for s in (folder/"events.jsonl").read_text("utf-8").splitlines()]
    events = [e["event"] for e in raw_events]
    pos = 0
    for event in ("launch", "connected", "material_registered", "build_part", "part_save",
                  "new_assembly", "insert", "assembly_save", "export_step", "close_assembly", "reopen",
                  "reopened_rebuild", "interference_detection", "interference_result", "screenshots",
                  "close_assembly", "material_search_restored", "exit_requested"):
        pos = events.index(event, pos)+1
    if events.count("part_save") != len(manifest.parts) or events.count("capture") != 3:
        raise ValueError("Incomplete CAD event trail")
    stages = {e["event"]: e for e in raw_events}
    launch = stages["launch"]
    if (launch["pid"] != session["pid"] or launch["pid"] != stages["exit_requested"]["pid"]
            or Path(launch["interpreter"]) != Path(SW_PYTHON) or Path(launch["executable"]) != Path(SW_EXE)
            or Path(launch["tmp"]) != Path(DEFAULT_TMP_DIR) or stages["closing_session"]["documents"] != 0
            or not stages["material_registered"]["found"] or stages["insert"]["preloaded"] != len(part_files)
            or stages["interference_detection"]["components"] != audit["actual_component_count"]
            or stages["interference_result"]["count"] != len(data["interferences"])
            or stages["interference_result"]["total_mm3"] != audit["interference_volume_mm3"]):
        raise ValueError("Incomplete process, preload, close or interference evidence")
    if any(p["active"] for p in result["postflight"]):
        raise ValueError("Session did not end")
    details = []
    by_name = {i.component_name: i for i in manifest.instances}
    for hit in data["interferences"]:
        a,b = (by_name[name] for name in hit["pair"])
        details.append(dict(hit, ids=[a.instance_id, b.instance_id], kinds=[a.kind, b.kind]))
    if (len(details) != len(audit["interference_pairs"]) or
            math.fsum(h["volume_mm3"] for h in details) != audit["interference_volume_mm3"]):
        raise ValueError("Interference count or volume inconsistent")
    valid = (audit["passed"] and step_matches and all(matches.values()) and
             observed == expected and data["assembly_rebuild"]["clean"] and data["reopen_rebuild"]["clean"] and
             data["readback"]["unique_parts"] == len(part_files) and
             data["readback"]["fixed_instances"] == 1 and
             len(data["mate_features"]) == len(data["add_mate5"]) == len(manifest.instances)-1 and
             not sum(errors+warnings) and result["cleanup"] == "ExitApp")
    summary = dict(
        design_id=manifest.design_id, status="PASS" if valid else "FAIL",
        engineering_release=False, units=audit["units_verified"], parts=len(part_files),
        instances=audit["actual_component_count"], planned_instances=len(manifest.instances),
        verified_dimensions=dimension_count,
        mitered_instances=sum(p.instance_count for p in manifest.parts if any(p.miter_slopes+p.miter_slopes_y)),
        drill_operations=manifest.preflight_summary["drill_operations"],
        grades=" / ".join(manifest.topology_tags["material_grades"]),
        structural_source_verified=traced,
        theoretical_kg=audit["expected_mass_kg"], measured_kg=audit["actual_mass_kg"],
        integrated_net_kg=mass_proof["integrated_net_kg"], drilled_kg=mass_proof["drilled_kg"],
        reopened_parts_kg=mass_proof["reopened_parts_kg"],
        mass_abs_error_pct=abs(audit["actual_mass_kg"]/audit["expected_mass_kg"]-1)*100,
        rebuild_errors=audit["rebuild_error_count"], rebuild_warnings=audit["rebuild_warning_count"],
        part_errors=sum(errors), part_warnings=sum(warnings), open_warning_mask=data["reopen_warning_mask"],
        interferences=len(details), interference_mm3=audit["interference_volume_mm3"],
        step_bytes=step["bytes"], step_solids=step["manifold_solid_breps"],
        step_occurrences=step["assembly_occurrences"], step_count_match=step_matches,
        four_hash_match=all(matches.values()), design_id_match=observed.get("design_id")==manifest.design_id,
        bounds_mm=canonical_json(audit["actual_bounds_mm"]), bounds_delta_mm=audit["bounds_max_drift_mm"],
        pose_translation_mm=data["readback"]["max_translation_mm"],
        pose_rotation_delta=data["readback"]["max_rotation_delta"],
        wall_seconds=result["wall_seconds"], shutdown=result["cleanup"],
        assembly=manifest.assembly_file, step=manifest.step_export_file,
        **{name: images[name].get("relative_path", images[name]["path"]) for name in ("iso","front","detail")})
    return {"summary": summary, "engineering_release": False, "matches": matches,
            "source": source.preflight_summary, "topology": source.topology_tags,
            "live": {k: v for k, v in result.items() if k not in ("captures",)},
            "mass_check": mass_proof, "transport_check": _transport_evidence(manifest),
            "clashes": details, "files": files}


def load_case(folder):
    """Replay an existing measurement, always checking the manifest and audit seals."""
    folder = cad_path(folder, DEFAULT_EXPORTS_DIR)
    manifest = SwAssemblyManifest.from_json((folder/"manifest.json").read_text("utf-8"))
    result = json.loads((folder/"supervisor.json").read_text("utf-8"))
    if result.get("audit"):
        _verify_seal(result["audit"], "audit_sha256")
    return manifest, result



def _number(value):
    return f"{value:.12g}"


def detector_check(manifest, result):
    """The qualification sample MUST fail the production zero-interference criterion."""
    sample = _summarize(manifest, result, None)
    audit = sample["live"]["audit"]
    r = sample["summary"]
    facts = sample["source"]["source_details"]
    failed = {key for key, match in audit["checks"].items() if not match}
    if (facts.get("expected_volume_mm3") != 8000 or facts.get("expected_pairs") != 1
            or audit["passed"] or failed != {"zero_interference"} or not r["step_count_match"]
            or not r["structural_source_verified"] or not r["four_hash_match"]
            or r["interferences"] != 1 or not math.isclose(r["interference_mm3"], 8000, abs_tol=.001)
            or set(sample["clashes"][0]["kinds"]) != {"compact header", "intersection probe"}
            or sample["clashes"][0]["ignored"] or sample["clashes"][0]["possible"]
            or r["shutdown"] != "ExitApp"):
        raise ValueError(f"Detector sensitivity check failed: {failed}, {sample['clashes']}")
    return dict(verified=True, expected_pairs=1, expected_volume_mm3=8000.,
                engineering_release=False, sample=sample)


def _diagnostic(source, reason):
    """Keep rejected commissioning attempts separate from measurements accepted for delivery."""
    path = cad_path(source, DEFAULT_EXPORTS_DIR)
    records = {name: file_record(path/name) for name in ("supervisor.json", "events.jsonl", "readback.json")}
    data = json.loads((path/"supervisor.json").read_text("utf-8"))
    events = [json.loads(line) for line in (path/"events.jsonl").read_text("utf-8").splitlines()]
    if data["engineering_release"] is not False or any(p["active"] for p in data["postflight"]):
        raise ValueError("Unclosed or released commissioning session")
    return dict(engineering_release=False, included_in_totals=False, reason=reason,
                worker_error=data.get("error"), hard_timeout=data.get("timed_out", False),
                run=path.parent.name, pid=events[0]["pid"], wall_seconds=data["wall_seconds"],
                cleanup=data["cleanup"], files=records)


def _session_timeline(rows):
    """Use original Windows event creation and supervisor-write timestamps as disk witnesses."""
    tz = dt.timezone(dt.timedelta(hours=8))
    result = []
    for row in rows:
        files, live = row["files"], row["live"]
        begin = Path(files["events"]["path"]).stat().st_birthtime
        end = Path(files["supervisor"]["path"]).stat().st_mtime
        if end < begin or any(p["active"] for p in live["preexisting"] + live["postflight"]):
            raise ValueError("Overlapping or unverified session inventory")
        result.append(dict(design_id=row["summary"]["design_id"],
                           pid=live["audit"]["observations"]["session"]["pid"],
                           event_file_created=dt.datetime.fromtimestamp(begin, tz).isoformat(timespec="milliseconds"),
                           supervisor_written=dt.datetime.fromtimestamp(end, tz).isoformat(timespec="milliseconds"),
                           exit=live["cleanup"], engineering_release=False))
    result.sort(key=lambda x: x["event_file_created"])
    if any(a["supervisor_written"] >= b["event_file_created"] for a,b in zip(result, result[1:])):
        raise ValueError("Overlapping native session records")
    return result


def _markdown(rows, evidence_digest, detector=None, preflight=None, diagnostics=(), timeline=()):
    lines = ["# Wave 2.2 · Native assembly verification", "",
             "**engineering_release: false**", "",
             "Each row covers one private SolidWorks 2018 SP0 session. All dimensions are in mm. "
             "The first row is the three-part control. Additional rows are complete vehicle assemblies.", "",
             "| Design | Status | Parts / instances | Net kg | CAD kg | Absolute error % | "
             "Rebuild errors / warnings | Open mask | Interferences | Volume mm³ | STEP bytes | "
             "Hashes | Wall s |",
             "|:--|:--|--:|--:|--:|--:|--:|--:|--:|--:|--:|:--|--:|"]
    for row in rows:
        r = row["summary"]
        lines.append(f"| {r['design_id']} | {r['status']} | {r['parts']} / {r['instances']} | "
                     f"{r['theoretical_kg']:.6f} | {r['measured_kg']:.9f} | {_number(r['mass_abs_error_pct'])} | "
                     f"{r['rebuild_errors']} / {r['rebuild_warnings']} | {r['open_warning_mask']} | "
                     f"{r['interferences']} | {_number(r['interference_mm3'])} | {r['step_bytes']} | "
                     f"{sum(row['matches'].values())}/4 | {r['wall_seconds']:.3f} |")
    if len(rows) == 5:
        fleet = [r["summary"] for r in rows[1:]]
        lines += ["", f"The four vehicles contain {sum(r['instances'] for r in fleet):,} component instances "
                  f"and {sum(r['parts'] for r in fleet):,} native part files counted within each design. "
                  f"Their four supervised sessions took {sum(r['wall_seconds'] for r in fleet):,.3f} s in total. "
                  "The controls are excluded from these totals."]
    lines += ["", "## What was checked", "",
              "- The installed version is 26.100.5031. The COM revision is 26.0.0. Each worker opens only its "
              "own empty process. The wall time covers worker startup, modeling, STEP export, readback, "
              "native screenshots and shutdown. Graph compilation and publication are separate.",
              "- MMGS is read from the saved documents. CAD uses SI internally. Theoretical mass uses "
              "the fabricated solids after drilling. Nested counterbores deduct shared volume once. "
              "The independent upstream takeoff uses gross stock before drilling and CAD joint details. "
              "A second calculation integrates the local profiles between both end planes, subtracts "
              "drilled material by depth and checks the resulting mass against the cut list. The native "
              "assembly mass is read separately from the summed part masses.",
              "- Parts retain their actual profile loops. Placements are fixed rigid transforms. "
              "A proximity graph checks reachability only. It does not prove load transfer or weld contact.",
              "- The assembly is exported with SaveAs, closed to zero open documents, reopened and activated. "
              "The audit reads body boxes and exact support points in transformed world directions. "
              "The interference manager includes hidden bodies and excludes coincident touching surfaces. "
              "An API error invalidates the run. Counts include all returned entries.",
              "- The four SHA-256 fields cover the structural graph, CAD cut list, upstream physics and "
              "manifest. The design ID and release flag are verified separately. The control uses a solid "
              "inventory digest in place of a vehicle physics identity.",
              "- All four vehicle graphs were compiled again using their original run paths. Their canonical "
              "manifests matched the files used by the native workers. The source digests identify the code at "
              "publication. Recompiling a manifest does not rerun a native session.",
              "- The STEP counts are independent text-level checks of BREP entities and assembly usage records. "
              "Native interference and mass were measured in SolidWorks. No separate STEP kernel or FE solver "
              "was run. This check makes no structural safety or production approval claim.", ""]
    if diagnostics:
        lines += ["## Commissioning runs excluded from results", "",
                  "These development attempts preceded the timed fleet preflight. The JSON preserves "
                  "their error messages and original record hashes. A blank measurement was never counted "
                  "as a clean result.", "",
                  "| Run | Private PID | Seconds | Reason for exclusion |", "|:--|--:|--:|:--|"]
        for item in diagnostics:
            lines.append(f"| {item['run']} | {item['pid']} | {item['wall_seconds']:.3f} | {item['reason']} |")
        lines.append("")
    if preflight:
        p = preflight["summary"]
        lines += ["## Initial smoke and repeat", "",
                  "The three-part run before the vehicle fleet used the graph grammar's vehicle record "
                  "for its structural identity. Its separate inventory and cut list describe the actual "
                  "three bodies. The first table row is a live repeat with a dedicated fixture graph "
                  "and the same cut list. Both original measurements are retained in the evidence.",
                  "", f"Preflight ran for {p['wall_seconds']:.3f} s with a 180 s limit. It returned "
                  f"{p['measured_kg']:.9f} kg, file-open mask {p['open_warning_mask']}, "
                  f"{p['rebuild_errors']} rebuild errors, {p['rebuild_warnings']} rebuild warnings, "
                  f"{p['interferences']} interferences and {_number(p['interference_mm3'])} mm³. "
                  f"Its STEP size was {p['step_bytes']} bytes.", ""]
    if detector:
        sample = detector["sample"]
        r = sample["summary"]
        lines += ["## Independent interference control", "",
                  "A separate three-part test deliberately places a G10 probe 2 mm into an I-beam flange "
                  "across an 80 × 50 mm footprint. Its theoretical intersection is 8,000 mm³. "
                  f"SolidWorks returned {r['interferences']} interference measuring "
                  f"{_number(r['interference_mm3'])} mm³. The zero-interference criterion rejected this "
                  f"assembly as expected. The other checks passed. The session took {r['wall_seconds']:.3f} s. "
                  "This sample also verifies 304_SS, 6061-T6 and G10. It is excluded from vehicle totals.",
                  "", f"Control assembly `{r['assembly']}`", ""]
    if any(row["summary"]["open_warning_mask"] for row in [*rows, preflight] if row):
        lines += ["**File-open warnings**", "",
                  "OpenDoc6 warning bit 32 means NeedsRegen. The readback forces a complete rebuild and "
                  "checks feature codes afterward. File-open masks remain visible independently of those "
                  "rebuild results.", ""]
    for row in rows:
        r, tags = row["summary"], row["topology"]
        source = row["source"]["source_details"]
        lines += [f"## {r['design_id']}", ""]
        if source["kind"] == "Level3Graph":
            webs = ", ".join(f"{zone} {tags['web_topology'][zone]}" for zone in ("root", "mid", "outer"))
            lines += [f"Span {source['span_mm']/1000:g} m, {tags['framing_mode']}, "
                      f"{tags['portal_stays']} stays. Webs by zone are {webs}. "
                      f"The graph has {source['graph_nodes']} nodes and {source['graph_beams']} beams. "
                      f"Grades are {', '.join(tags['material_grades'])}.",
                      "", f"Upstream gross stock weighs {source['stock_gross_kg']:.6f} kg. "
                      f"The detailed stock before drilling weighs {row['source']['gross_mass_kg']:.6f} kg. "
                      f"The CAD cut list includes {r['drill_operations']} drill operations and "
                      f"{r['mitered_instances']} instances with mitered ends.", ""]
        else:
            lines += ["The coupon comprises a 160 × 80 × 8 RHS, a steel bearing plate and an "
                      "18 mm thick flange with four 22 mm through holes.", ""]
        if "section_comparison" in row:
            comparison = row["section_comparison"]
            lines += [f"With the same graph and the default profile route, offline fabrication produced "
                      f"{comparison['default_instances']:,} instances. Routing the supplied vector section "
                      f"through stock_custom_profile produced {comparison['custom_instances']:,} instances. "
                      "The custom cut-list hash matches the native input. The default route was not sent to CAD.",
                      "", f"The rail-datum translation is {source['layout_delta_mm']} mm. The upstream layout "
                      f"retains {comparison['original_obstacle_references']} original obstacle references "
                      f"alongside {comparison['translated_obstacles']} translated polygons. They refer to "
                      "the same input obstacles. No additional physical obstacles are inferred.", ""]
        grades = row["mass_check"]["by_grade"]
        if len(grades) > 1:
            lines += ["| Grade | Parts | Instances | Readback density kg/m³ | Sum of reopened parts kg |",
                      "|:--|--:|--:|--:|--:|"]
            for grade, g in grades.items():
                density = "–".join(dict.fromkeys(f"{g[k]:.3f}" for k in
                                               ("minimum_density_kg_m3", "maximum_density_kg_m3")))
                lines.append(f"| {grade} | {g['parts']} | {g['instances']} | {density} | "
                             f"{g['measured_kg']:.9f} |")
            lines.append("")
        if "transport" in source:
            t, fit = source["transport"], row["transport_check"]
            counts = ", ".join(str(len(c["removable_shanks"])) for c in fit["stations"])
            lines += [f"The transport lengths are {', '.join(f'{x:.3f}' for x in t['segment_lengths_mm'])} mm. "
                      f"The {len(t['stations_mm'])} stock joints use {t['flanges']} drilled end plates and "
                      f"{t['M20_bolts']} M20 bolts with separate shanks, heads and nuts. The bolt models "
                      f"omit threads. Only removable shanks cross these cut planes ({counts} respectively). "
                      f"The longest stock item is {fit['maximum_member_length_mm']:.6f} mm. "
                      f"All {fit['coaxial_fasteners']} nominal bolt axes match a head, two through holes "
                      "and a nut in the manifest. Each shank has 1 mm nominal radial clearance in the plates. "
                      "These are geometry checks in design coordinates. The separate native audit verifies "
                      "reopened bodies, transforms, mass and interference. "
                      "No connection capacity or moment-optimal station selection is claimed.", ""]
        if "envelope" in source:
            e = source["envelope"]
            lines += [f"The L4 custom envelope has {len(e['polyline'])} section vertices, "
                      f"{len(e['obstacles'])} obstacle polygons and {e['rails']} rails. "
                      "Profile and obstacles were checked against the actual layout after datum translation. "
                      "Bridge and track references are excluded from the vehicle BOM and internal "
                      "interference count. This is not a bridge clearance assessment.", "",
                      f"Envelope SHA-256 `{e['envelope_sha256']}`", ""]
        lines += [f"Profile integration gives {r['integrated_net_kg']:.9f} kg net after deducting "
                  f"{r['drilled_kg']:.9f} kg of drilled material. The reopened part measurements weighted "
                  f"by instance count sum to {r['reopened_parts_kg']:.9f} kg.", "",
                  f"Readback verified {r['verified_dimensions']} named sketch and extrusion dimensions "
                  f"across {r['parts']} part definitions. The material and solid volume checks apply to "
                  "each definition before save and after reopen.", "",
                  f"The measured world bounds are `{r['bounds_mm']}` mm. Maximum translation error "
                  f"is {_number(r['pose_translation_mm'])} mm. The largest per-instance bounds difference is "
                  f"{_number(row['live']['audit']['observations']['readback']['max_instance_extent_drift_mm'])} mm. "
                  f"Maximum rotation matrix entry error "
                  f"is {_number(r['pose_rotation_delta'])}. STEP contains {r['step_solids']} solid "
                  f"definitions and {r['step_occurrences']} assembly occurrences.", "",
                  f"Native assembly `{r['assembly']}`", "", f"STEP `{r['step']}`", "",
                  f"[Isometric]({r['iso']}) · [Front elevation]({r['front']}) · "
                  f"[Joint detail]({r['detail']})", ""]
        if row["clashes"]:
            from collections import defaultdict
            groups = defaultdict(list)
            for hit in row["clashes"]:
                groups[" / ".join(sorted(hit["kinds"]))].append(hit["volume_mm3"])
            lines += ["**Unresolved interference**", "",
                      "The full component names, shop IDs and individual volumes are in the evidence file.",
                      "", "| Part kinds | Count | mm³ |", "|:--|--:|--:|"]
            for label, volumes in sorted(groups.items(), key=lambda pair: -math.fsum(pair[1])):
                lines.append(f"| {label} | {len(volumes)} | {_number(math.fsum(volumes))} |")
            lines.append("")
    if timeline:
        lines += ["## Serial session log", "",
                  "The columns show Windows file timestamps in UTC+08. Each session recorded its live "
                  "process inventory before launch and after exit. The file timestamps complement the "
                  "supervisor's monotonic wall timer.", "",
                  "| Design | PID | Event log created | Supervisor record saved | Exit |",
                  "|:--|--:|:--|:--|:--|"]
        for item in timeline:
            lines.append(f"| {item['design_id']} | {item['pid']} | {item['event_file_created'][:23]} | "
                         f"{item['supervisor_written'][:23]} | {item['exit']} |")
        lines.append("")
    initial = rows[0]["live"]["preexisting"]
    if initial:
        lines += ["## Process accounting", ""]
        for proc in initial:
            lines.append(f"PID {proc['pid']} was already a signaled Windows process object with "
                         f"{proc['threads']} threads before launch. It is listed separately from live "
                         "application sessions. Every worker recorded a postflight process inventory.")
            if proc.get("exit_code") == 259:
                lines.append("The exit-code query still returned 259. A zero-time wait returned "
                             "WAIT_OBJECT_0 and the thread count was zero. The process list therefore "
                             "still has a pre-existing entry even though there is no running session for this PID.")
        lines.append("")
    lines += ["## Verification files", "",
              "[Summary CSV](m4_cad_sw_summary.csv) · [Evidence JSON](m4_cad_sw_evidence.json)",
              "", f"Canonical evidence SHA-256 `{evidence_digest}`", "",
              "The JSON includes native file hashes and the original COM audit. Verify its canonical "
              "UTF-8 payload with the evidence_sha256 field omitted. PNG paths in this folder are E-volume "
              "hard links to the verified exports.", ""]
    return "\n".join(lines)


def _compare_section(spec, envelope, manifest):
    """Hold the graph fixed and vary only the routing of its section, without another native job."""
    from collections import Counter
    from ..l4_physics.custom_envelope import stock_custom_profile
    from ..m1_physics.graph_dsl import fabricate
    from .compiler import _canonical_cut_list

    def sample():
        _, shop = fabricate(spec)
        rows = _canonical_cut_list([p for p in shop["parts"] if not p["group"].startswith(("10_", "11_"))])
        signatures = Counter(canonical_sha256([p["kind"], p["material"], p["shape"]]) for p in rows)
        return len(rows), canonical_sha256(rows), signatures

    with stock_custom_profile(envelope):
        actual, cut, selected = sample()
    baseline, other_cut, standard = sample()
    if cut != manifest.cut_list_sha256 or actual != len(manifest.instances):
        raise ValueError("Custom envelope did not reproduce the native input")
    facts = manifest.preflight_summary["source_details"]
    dx, dy = facts["layout_delta_mm"]
    obstacles = facts["envelope"]["obstacles"]
    contours = facts["layout_contours_mm"][1:]
    def present(polygon):
        return any(len(polygon) == len(candidate) and
                   all(math.dist(a,b) <= 1e-6 for a,b in zip(polygon, candidate)) for candidate in contours)
    translated = [[(x+dx, y+dy) for x,y in polygon] for polygon in obstacles]
    if not all(map(present, translated)):
        raise ValueError("Obstacle coordinates differ at the rail datum")
    return dict(engineering_release=False, default_instances=baseline, custom_instances=actual,
                default_cut_list_sha256=other_cut, custom_cut_list_sha256=cut,
                identical_kind_grade_shape_records=sum((standard & selected).values()),
                translated_obstacles=len(translated),
                original_obstacle_references=sum(map(present, obstacles)))


def replay_fleet(cases, profile_checks=None):
    """Recompile each vehicle from the graph inputs without using saved part rows or launching CAD."""
    from .campaign import vehicle_inputs, vehicle_manifest

    sources = {entry[0].name: entry for entry in vehicle_inputs()}
    if set(sources) != {m.design_id for m, _ in cases} or len(cases) != len(sources):
        raise ValueError("Fleet does not cover each graph exactly once")
    verified = {}
    for manifest, _ in cases:
        base = Path(manifest.step_export_file).parent.parent.relative_to(DEFAULT_EXPORTS_DIR)
        run_id = "" if not base.parts else str(base)
        recomputed = vehicle_manifest(*sources[manifest.design_id], run_id=run_id)
        raw = (Path(manifest.step_export_file).parent/"manifest.json").read_text("utf-8").rstrip("\r\n")
        if raw != recomputed.to_json() or raw != manifest.to_json():
            raise ValueError(f"Graph replay changed the CAD manifest for {manifest.design_id}")
        verified[manifest.design_id] = recomputed.manifest_sha256
        spec, envelope, _ = sources[manifest.design_id]
        if profile_checks is not None and envelope is not None:
            profile_checks[manifest.design_id] = _compare_section(spec, envelope, manifest)
    return verified


def _source_snapshot():
    package = Path(__file__).resolve().parent
    root = package.parents[2]
    sources = [*sorted(package.glob("*.py")), package.parents[1] / "tests/test_m4_cad_sw.py"]
    return {path.relative_to(root).as_posix(): digest(path) for path in sources}


def publish(smoke, cases, docs, detector_case=None, preflight_case=None, diagnostics=()):
    from io import StringIO
    from ..l4_delivery.schema import find_vendor_markers

    docs = Path(docs)
    if len(cases) != 4 or len({m.design_id for m,_ in cases}) != 4:
        raise ValueError("Refusing to publish a partial or duplicated vehicle fleet")
    rows = [_summarize(manifest, result, docs) for manifest, result in (smoke, *cases)]
    csv_data = StringIO(newline="")
    writer = csv.DictWriter(csv_data, fieldnames=list(rows[0]["summary"]))
    writer.writeheader()
    for entry in rows:
        writer.writerow(dict(entry["summary"], engineering_release="false"))
    payload = dict(schema="m4_cad_sw.evidence.v2", engineering_release=False,
                   control=rows[0], vehicles=rows[1:], summary_sha256=hashlib.sha256(
                       csv_data.getvalue().encode("utf-8-sig")).hexdigest())
    profiles = {}
    payload["replayed_vehicle_manifests"] = replay_fleet(cases, profiles)
    for row in payload["vehicles"]:
        if row["summary"]["design_id"] in profiles:
            row["section_comparison"] = profiles[row["summary"]["design_id"]]
    payload["sources_at_seal"] = _source_snapshot()
    if diagnostics:
        payload["commissioning"] = [_diagnostic(folder, reason) for folder, reason in diagnostics]
    if preflight_case is not None:
        prior = _summarize(*preflight_case, None)
        if (prior["summary"]["status"] != "PASS" or prior["live"]["timeout_s"] != 180
                or prior["live"]["wall_seconds"] >= 180 or preflight_case[0].cut_list_sha256 != smoke[0].cut_list_sha256
                or preflight_case[0].physics_sha256 != smoke[0].physics_sha256):
            raise ValueError("Initial smoke or repeat uses a different coupon")
        payload["initial_smoke"] = prior
    if detector_case is not None:
        payload["detector_check"] = detector_check(*detector_case)
    sessions = list(rows)
    if "initial_smoke" in payload:
        sessions.append(payload["initial_smoke"])
    if "detector_check" in payload:
        sessions.append(payload["detector_check"]["sample"])
    payload["session_timeline"] = _session_timeline(sessions)
    payload["evidence_sha256"] = canonical_sha256(payload)
    report = _markdown(rows, payload["evidence_sha256"], payload.get("detector_check"),
                       payload.get("initial_smoke"), payload.get("commissioning", ()), payload["session_timeline"])
    evidence = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)+"\n"
    for content in (report, evidence, csv_data.getvalue()):
        if find_vendor_markers(content):
            raise ValueError("Unexpected manufacturer marker in evidence")
    summary_path = docs / "m4_cad_sw_summary.csv"
    staging = summary_path.with_suffix(".csv.tmp")
    staging.write_bytes(csv_data.getvalue().encode("utf-8-sig"))
    staging.replace(summary_path)
    _atomic_text(docs/"m4_cad_sw_evidence.json", evidence)
    _atomic_text(docs/"m4_cad_sw_report.md", report)
    verify_publication(docs)
    return int(any(row["summary"]["status"] != "PASS" for row in rows))


def verify_publication(docs, *, check_sources=True):
    data = json.loads((docs/"m4_cad_sw_evidence.json").read_text("utf-8"))
    _verify_seal(data, "evidence_sha256")
    if check_sources and _source_snapshot() != data["sources_at_seal"]:
        raise ValueError("The compiler or tests changed after publication")
    if data["replayed_vehicle_manifests"] != {
            row["summary"]["design_id"]: row["live"]["manifest_sha256"] for row in data["vehicles"]}:
        raise ValueError("Vehicle replay hashes differ from native snapshots")
    if data["summary_sha256"] != digest(docs/"m4_cad_sw_summary.csv"):
        raise ValueError("Summary does not match evidence")
    rows = [data["control"], *data["vehicles"]]
    if len(rows) != 5 or (docs/"m4_cad_sw_report.md").read_text("utf-8") != _markdown(
            rows, data["evidence_sha256"], data.get("detector_check"), data.get("initial_smoke"),
            data.get("commissioning", ()), data["session_timeline"]):
        raise ValueError("Report differs from evidence")
    for item in data.get("commissioning", ()):
        for record in item["files"].values():
            if digest(record["path"]) != record["sha256"]:
                raise ValueError("Commissioning record changed")
    if "initial_smoke" in data:
        rows.append(data["initial_smoke"])
    if "detector_check" in data:
        check = data["detector_check"]
        entry = check["sample"]
        if canonical_json(detector_check(*load_case(Path(entry["live"]["folder"])))) != canonical_json(check):
            raise ValueError("Positive interference control differs from its original measurement")
        rows.append(entry)
    for row in rows:
        _verify_seal(row["live"]["audit"], "audit_sha256")
        files = row["files"]
        for key in ("assembly", "step", "material_library", "manifest", "build_plan",
                    "events", "readback", "supervisor"):
            if digest(files[key]["path"]) != files[key]["sha256"]:
                raise ValueError(f"Corrupt {key}")
        for item in files["parts"].values():
            if digest(item["path"]) != item["sha256"]:
                raise ValueError(f"Part changed: {item['path']}")
        for image in files["pictures"].values():
            path = docs/image["relative_path"] if "relative_path" in image else Path(image["path"])
            bmp = Path(image["path"]).with_suffix(".bmp")
            if (not path.samefile(image["path"]) or digest(path) != image["sha256"]
                    or digest(bmp) != image["source_bmp_sha256"]):
                raise ValueError(f"Image mismatch: {path.name}")
    return data["evidence_sha256"]
