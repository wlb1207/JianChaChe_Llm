"""Read-only drawing evidence adapters for benchmark_3way_2d. Standard library only."""
from __future__ import annotations

from collections import defaultdict
import csv
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import v4_drawing_metadata as v4
else:
    import v4_drawing_metadata as v4

REPO = Path(__file__).resolve().parents[2]
UNAVAILABLE = "UNAVAILABLE_IN_SANDBOX"
CUT_FIELDS = ("axis_length_mm", "finished_overall_length_mm", "miter_orientation", "saw_blank_length_mm")

# Import the same stdlib-only reader as the private drawing worker. Importing
# deep_span as a whole would pull the numerical stack into the benchmark.
sys.path.insert(0, str(REPO / "IntelligentDesignEngine" / "deep_span"))
try:
    from m4_cad_sw.mfg_pack import AUDIT, MANIFEST, SCHEMA, verify_manufacturing_pack
    from m4_cad_sw.schema import SwAssemblyManifest
    from l4_delivery.manufacturing import inventory as legacy_inventory
finally:
    sys.path.pop(0)


def _number(value):
    result = float(value)
    if isinstance(value, bool) or not math.isfinite(result):
        raise ValueError("Non-finite drawing evidence")
    return result


def _box(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def overlaps(boxes):
    """Positive area intersection in sheet coordinates. Touching borders are allowed."""
    valid = []
    for box in boxes:
        left, bottom, right, top = map(_number, box)
        if left >= right or bottom >= top:
            raise ValueError("Invalid layout box")
        for a, b, c, d in valid:
            if left < c and a < right and bottom < d and b < top:
                return True
        valid.append((left, bottom, right, top))
    return False if valid else None


def _entities(path: Path):
    """Small strict ASCII DXF reader. Do not count block definitions as placed objects."""
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    if len(lines) % 2 or not lines or lines[-1].strip() != "EOF":
        raise ValueError("Truncated or binary DXF")
    section, entity, tags = None, None, defaultdict(list)
    units = False
    for code, text in zip(lines[::2], lines[1::2]):
        code, text = int(code), text.strip()
        if units and (code != 70 or text not in ("0", "4")):
            raise ValueError("DXF must be in mm")
        units = code == 9 and text == "$INSUNITS"
        if code == 0:
            if section == "ENTITIES" and entity not in (None, "SECTION"):
                yield entity, tags
            entity, tags = text, defaultdict(list)
            if text == "ENDSEC":
                section = None
        elif entity == "SECTION" and code == 2:
            section = text
        else:
            tags[code].append(text)
    if section is not None:
        raise ValueError("Unterminated DXF section")


def _view_layer(layer):
    for kind in ("FRONT", "RIGHT", "TOP", "SIDE", "LEFT", "MAIN", "PLAN", "VIEW1", "VIEW2", "VIEW3"):
        if kind in re.split(r"[_ -]", layer):
            return kind
    return None


def _text_box(x, y, text, tags, multiline=False):
    # Conservative DXF TEXT estimate, explicitly distinguished from measured boxes.
    h = _number(tags[40][0])
    lines = text.split(r"\P") if multiline else [text]
    width = h * max(sum(1 if ord(c) > 127 else .60 for c in line) for line in lines)
    if multiline:
        # MTEXT 41 is the wrapping width, not a width factor.
        limit = _number(tags.get(41, [0])[0])
        h *= max(len(lines), math.ceil(width / limit) if limit else 1)
        width = min(width, limit) if limit else width
        anchor = int(tags.get(71, [1])[0]) - 1
        align, vertical = anchor % 3, 3 - anchor // 3
    else:
        width *= _number(tags.get(41, [1])[0])
        align, vertical = int(tags.get(72, [0])[0]), int(tags.get(73, [0])[0])
    if not multiline and (align in (1, 2) or vertical):
        x, y = _number(tags[11][0]), _number(tags[21][0])
    theta = math.radians(_number(tags.get(50, [0])[0]))
    dx = {0: 0, 1: -.5, 2: -1}.get(align, 0) * width
    dy = {2: -.5, 3: -1}.get(vertical, 0) * h
    return _box([(x + a * math.cos(theta) - b * math.sin(theta), y + a * math.sin(theta) + b * math.cos(theta))
                 for a in (dx, dx + width) for b in (dy, dy + h)])


def _dimension_mm(tags):
    """Read aligned/rotated linear dimensions in AC1009, which may omit group 42."""
    kind = int(tags.get(70, [0])[0]) & 15
    if kind not in (0, 1, 3, 4) or tags.get(1, ["<>"])[0] not in ("<>", ""):
        return None  # angular, ordinate or overridden text
    if kind in (0, 1) and all(tags.get(k) for k in (13, 14, 23, 24)):
        dx, dy = (_number(tags[k+1][0]) - _number(tags[k][0]) for k in (13, 23))
        theta = math.radians(_number(tags.get(50, [0])[0]))
        return math.hypot(dx, dy) if kind == 1 else abs(dx * math.cos(theta) + dy * math.sin(theta))
    return abs(_number(tags[42][0])) if tags.get(42) else None


def _nondegenerate(points):
    if len(set(points)) < 3:
        return False
    area2 = math.fsum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
    return abs(area2) > 1.e-9


def _template_extents(labels, profile):
    """Resolve the third axis only from an explicit section on a 1:1 template."""
    if not profile:
        return None
    text = "\n".join(labels)
    x, y, right, top = _box(profile)
    w, h = right - x, top - y
    if re.search(r"FABRICATION\s*/\s*PLATE FACE\b", text):
        thickness = re.search(r"\bTHICKNESS\s+(\d+(?:\.\d+)?)\s*mm\b", text)
        if thickness:
            return (w, h, _number(thickness[1]))
    axis = re.search(r"FABRICATION\s*/\s*AXIAL TEMPLATE Z([XY])\b", text)
    if axis:
        rhs = re.search(r"\bRHS\s+([\d.]+)x([\d.]+)x[\d.]+", text)
        od = re.search(r"\bOD([\d.]+)\s+ID[\d.]+", text)
        if rhs:
            return (h, _number(rhs[2]), w) if axis[1] == "X" else (_number(rhs[1]), h, w)
        if od:
            return (h, _number(od[1]), w)
    return None


def inspect_dxf(path: Path) -> dict:
    """Read dimension entities, layered orthographic geometry, text and cut-only contours."""
    groups, text_boxes, values, circles, profile = defaultdict(list), [], [], [], []
    pure, geometry, poly, vertices = True, 0, None, []
    endpoints = defaultdict(int)
    title, drawing_quantity = {}, None
    labels = []
    for kind, tags in _entities(path):
        layer = tags.get(8, ["0"])[0].upper()
        if poly is not None and kind not in ("VERTEX", "SEQEND"):
            raise ValueError("Missing POLYLINE terminator")
        if kind not in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "VERTEX", "SEQEND"):
            pure = False
        if re.search(r"DIM|NOTES?|TEXT|CENTER|BORDER|TITLE|HATCH|DEFPOINT", layer):
            pure = False
        if kind == "DIMENSION":
            measurement = _dimension_mm(tags)
            if measurement is not None:
                values.append(measurement)
            continue
        if kind in ("TEXT", "MTEXT"):
            label = tags[1][0]
            labels.append(label)
            if re.match(r"(?i)^engineering_release\s*[:=]", label):
                v4.require_research_only({"engineering_release": re.split("[:=]", label, 1)[1].strip().lower()})
            spec = re.fullmatch(r"MATERIAL\s+(\S+)\s+QTY\s+(\d+)", label, re.I)
            if spec:
                title["MaterialGrade"] = spec[1]
                drawing_quantity = int(spec[2])
            thickness = re.search(r"\bTHICKNESS\s+(\d+(?:\.\d+)?)\s*mm$", label, re.I)
            if thickness:
                values.append(_number(thickness[1]))
            if "DIM" in layer:
                match = re.fullmatch(r"(?:[\w.]+\s*=\s*)?[Ø⌀]?\s*(\d+(?:\.\d+)?)\s*(?:mm)?", label, re.I)
                if match:
                    values.append(_number(match[1]))
            key, sep, value = label.partition("=")
            if sep and key.strip() in v4.V4_FIELDS:
                title[key.strip()] = value.strip()
            if label and tags.get(40) and tags.get(10) and tags.get(20):
                text_boxes.append(_text_box(_number(tags[10][0]), _number(tags[20][0]), label, tags, kind == "MTEXT"))
            continue
        if kind == "POLYLINE":
            poly, vertices = layer, []
            pure &= bool(int(tags.get(70, [0])[0]) & 1)
            continue
        if kind == "SEQEND":
            if poly is None:
                raise ValueError("Unexpected SEQEND")
            points, layer, poly = vertices, poly, None
            pure &= _nondegenerate(points)
        elif kind in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "VERTEX"):
            x, y = _number(tags[10][0]), _number(tags[20][0])
            if kind == "VERTEX":
                if poly is None:
                    raise ValueError("Unexpected VERTEX")
                vertices.append((x, y))
                continue
            if kind == "LWPOLYLINE":
                points = list(zip(map(_number, tags[10]), map(_number, tags[20]), strict=True))
                pure &= (bool(int(tags.get(70, [0])[0]) & 1) and _nondegenerate(points)
                         and len(points) == int(tags[90][0]))
            elif kind == "LINE":
                points = [(x, y), (_number(tags[11][0]), _number(tags[21][0]))]
                pure &= points[0] != points[1]
            else:
                radius = _number(tags[40][0])
                if radius <= 0:
                    raise ValueError("Invalid radius")
                if kind == "CIRCLE":
                    circles.append((x, y, radius * 2))
                    points = [(x - radius, y - radius), (x + radius, y + radius)]
                else:
                    start, stop = _number(tags[50][0]), _number(tags[51][0])
                    pure &= (stop - start) % 360 > 0
                    angles = [start, stop] + [a for a in range(0, 360, 90) if (a - start) % 360 < (stop - start) % 360]
                    points = [(x + radius * math.cos(math.radians(a)), y + radius * math.sin(math.radians(a))) for a in angles]
            if kind in ("LINE", "ARC"):
                for px, py in points[:2]:
                    endpoints[round(px, 6), round(py, 6)] += 1
        else:
            continue
        geometry += 1
        group = _view_layer(layer)
        if group and "DIM" not in layer:
            groups[group].extend(points)
        elif layer in ("OUTLINE", "CUT", "PROFILE"):
            profile.extend(points)
    if poly is not None:
        raise ValueError("Unterminated POLYLINE")
    boxes = [_box(points) for _, points in sorted(groups.items()) if points]
    if not boxes and profile:
        boxes.append(_box(profile))  # a cut template provides only one planar view
    return {"geometry_entities": geometry, "dimension_values_mm": values, "properties": title,
            "drawing_quantity": drawing_quantity,
            "profile_extents_mm": _template_extents(labels, profile) if not groups else None,
            "view_boxes_mm": boxes, "text_boxes_mm": text_boxes, "layout_method": "DXF_ESTIMATED",
            "geometry_method": "DXF_LAYER_EXTENTS" if groups else "DXF_CUT_TEMPLATE" if profile else "DXF_UNCLASSIFIED",
            "views_mm": [(c - a, d - b) for a, b, c, d in boxes],
            "cnc_pure": bool(pure and geometry and all(n == 2 for n in endpoints.values())),
            "circles_mm": circles}


def _inside(root: Path, relative: str | Path) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError("Evidence path outside its root")
    return path


def _nonempty(path):
    return path.is_file() and path.stat().st_size > 0


def _drawing(path: Path, target, pipeline: str) -> dict:
    observed = inspect_dxf(path)
    # Only a separate CNC artifact can be scored as cut-only.
    observed.pop("cnc_pure")
    observed.pop("circles_mm")
    sidecar = _inside(path.parent, path.with_suffix(".json").name)
    if sidecar.is_file():
        data = v4.read_manifest(sidecar)
        if (data.get("target_id") != target.target_id or data.get("pipeline") != pipeline
                or data.get("engineering_release") is not False):
            raise ValueError("Foreign drawing observation")
        for field in ("views_mm", "body_count", "dimension_values_mm", "dimensions_mm", "properties", "bom_counts",
                      "text_boxes_mm", "view_boxes_mm", "wall_time_sec", "quantity"):
            if field in data:
                observed[field] = data[field]
        if "views_mm" in data:
            observed["geometry_method"] = "MEASURED_VIEWS"
        if "text_boxes_mm" in data and "view_boxes_mm" in data:
            observed["layout_method"] = "MEASURED_BOXES"
    observed["status"] = "OBSERVED" if observed["geometry_entities"] else "EMPTY_DRAWING"
    return observed


def native_index(manifests):
    index = {}
    for source in manifests:
        path = Path(source).resolve()
        data = v4.read_manifest(path)
        live = data.get("live_export") or data
        if data.get("engineering_release") is not False or live.get("executed_live_sw") is not True:
            raise ValueError("A drawing plan is not a native export receipt")
        for sheet in live["sheets"]:
            identity = f"{sheet['design_id']}/{sheet['part_key']}"
            if identity in index:
                raise ValueError("Duplicate native sheet for " + identity)
            index[identity] = (path.parent, sheet)
    return index


def verify_native_reopen(source, readback, target_ids):
    """Verify a second read-only traversal against the exact live receipt and sample."""
    source, readback = Path(source), Path(readback)
    run, check = v4.read_manifest(source), v4.read_manifest(readback)
    size = len(target_ids)
    if (check.get("engineering_release") is not False or check["source_sha256"] != v4.file_sha256(source)
            or check["pid"] != run["session"]["pid"] or not run["executed_live_sw"]
            or not run["all_saves_succeeded"] or run["failures"] or run["selection_sha256"] != v4.canonical_digest(target_ids)
            or not all(n == size for n in (check["requested"], check["passed_count"], len(check["sheets"]),
                                            run["requested_count"], run["exported_count"], len(run["sheets"])))):
        raise ValueError("Unpaired native export and drawing reopen receipts")
    required = {"read_only", "units", "force_rebuild", "model_links", "binding", "no_dim_override",
                "blank_explanation", "research_only", "metrology", "properties", "display_dimensions", "assembly_bom"}
    for key, sheet, replay in zip(target_ids, run["sheets"], check["sheets"]):
        verified = replay["flags"]
        live = sheet["live_document_audit"]
        links = replay["prpsheet"]
        if (replay.get("engineering_release") is not False or replay["passed"] is not True
                or not required <= verified.keys() or not all(v is True for v in verified.values())
                or key != replay["target_id"] or key != f"{sheet['design_id']}/{sheet['part_key']}"
                or replay["native_sha256"] != sheet["artifact_sha256"]["slddrw"] or replay["sheet_no"] != sheet["sheet_no"]
                or not replay["read_only"] or replay["units"] != "MMGS" or replay["errors"] or replay["overrides"]
                or live["model_units"] != "MMGS" or live["drawing_units"] != "MMGS" or not live["read_only"]
                or replay["source"] != live["source"] or len(replay["views"]) != 4
                or replay["active_property_view"] != replay["views"][0]["name"]
                or any(view["model"] != replay["source"] for view in replay["views"])
                or replay["model_values"] != sheet["model_readback"] or not links["verified"] or links["errors"]
                or set(links["resolved_prpsheet"]) != set(sheet["title_block"]["resolved_prpsheet"])
                or not {"MaterialGrade", "PartNo"} <= set(links["resolved_prpsheet"])
                or replay["live_display_dims"] != sheet["live_display_dims"]
                or replay["measured_mm"] != [sheet["measured_3d_extents_mm"]["L" + axis] for axis in "xyz"]
                or sheet["extent_method"] != "brep" or (replay["blank_prefixes"] and not replay["blank_note"])):
            raise ValueError("Native drawing did not reproduce its original readback: " + key)
    elapsed = math.fsum(_number(s["wall_time_sec"]) for s in run["sheets"])
    if (abs(elapsed - run["sheet_sum_sec"]) > 1e-6 or not 0 < elapsed <= _number(run["elapsed_s"])
            or _number(check["elapsed_s"]) <= 0):
        raise ValueError("Invalid native batch clock")
    return dict(engineering_release=False, revision=run["session"]["revision"], build=run["session"]["build"],
                units="MMGS", batch_wall_sec=run["elapsed_s"], sheet_sum_sec=run["sheet_sum_sec"],
                startup_sec=run["startup_s"], readback_sec=check["elapsed_s"], reopened=check["passed_count"],
                open_warnings=sum(bool(r["warnings"]) for r in check["sheets"]), saved=run["exported_count"],
                model_blank_notes=sum(r["blank_note"] for r in check["sheets"]),
                model_blank_prefixes=sum(bool(p) for r in check["sheets"] for p in r["blank_prefixes"]),
                manifest_sha256=check["source_sha256"], readback_sha256=v4.file_sha256(readback),
                exporter_sha256=run["exporter_sha256"])


def native(target, index):
    if not index:
        return {"status": "NO_NATIVE_RECEIPTS"}
    if target.target_id not in index:
        return {"status": "MISSING_DRAWING"}
    root, sheet = index[target.target_id]
    missing = []
    if target.source_manifest_sha256 and sheet.get("source_manifest_sha256") != target.source_manifest_sha256:
        raise ValueError("Native sheet is from a different V4 manifest")
    for fmt in ("slddrw", "dwg", "pdf"):
        if not sheet.get(fmt):
            missing.append(fmt)
            continue
        digests = sheet.get("artifact_sha256")
        # A moved archive can use its local copies only if their saved digests still match.
        artifact = _inside(root, Path(sheet[fmt]).name if digests is not None else sheet[fmt])
        if (artifact.suffix.lower() != "." + fmt or not _nonempty(artifact)
                or sheet.get("save_ok", {}).get(fmt) is not True):
            missing.append(fmt)
        elif digests is not None and digests.get(fmt) != v4.file_sha256(artifact):
            raise ValueError("Native artifact SHA-256 mismatch")
    binding = sheet.get("title_block", {})
    linked = set(binding.get("bound_prpsheet", ()))
    linked_ok = ("slddrw" not in missing and binding.get("verified") is True and {"PartNo", "MaterialGrade"} <= linked and
                 linked == set(binding.get("resolved_prpsheet", ())) and not binding.get("errors") and
                 all(binding.get("links", {}).get(k) == f'$PRPSHEET:"{k}"' for k in linked))
    return dict(status="MISSING_DRAWING" if missing else "OBSERVED", missing_formats=missing,
                properties=sheet.get("model_readback", {}), links_verified=linked_ok,
                resolved_prpsheet=sorted(binding.get("resolved_prpsheet", ())),
                measured_3d_extents_mm=sheet.get("measured_3d_extents_mm"), extent_method=sheet.get("extent_method"),
                artifact_sha256=sheet.get("artifact_sha256"), source_manifest_sha256=sheet.get("source_manifest_sha256"),
                manifest_differences=sheet.get("manifest_differences", []), layout_issues=sheet.get("layout_issues", []),
                dimensions_mm=sheet.get("live_display_dims", {}), views_mm=sheet.get("views_mm"),
                body_count=sheet.get("body_count"), bom_counts=sheet.get("drawing_bom_counts", {}),
                geometry_method=sheet.get("geometry_method"), layout_method="SW_VIEW_OUTLINES", wall_time_sec=sheet.get("wall_time_sec"),
                overlap=any("OVERLAP" in s or "HITS_TITLEBLOCK" in s for s in sheet["layout_issues"])
                if sheet.get("view_outlines_m") and "layout_issues" in sheet else None)


def _match_dxf(folder: Path, target):
    # Accept a family prefix, not a fuzzy substring of a part number.
    names = {s.casefold() for s in (target.key, target.properties.get("PartNo", "")) if s}
    matches = []
    for file in folder.glob("*.dxf"):
        stem = file.stem.casefold()
        if any(stem == n or stem.endswith("_" + n) for n in names):
            matches.append(_inside(folder, file))
    if len(matches) > 1:
        raise ValueError("Ambiguous DXF for " + target.target_id)
    return matches[0] if matches else None


def _verify_shop_evidence(root, manifest, cut_fields):
    """Verify the entire package before sampling, without ever repairing evidence."""
    audit_path = _inside(root, AUDIT)
    modern = (audit_path.exists() or (root / "drawing_index.csv").exists()
              or bool(set(CUT_FIELDS).intersection(cut_fields))
              or any(key in manifest for key in ("consistency_audit_json", "source_tables_sha256",
                                                  "drawing_index_json", "drawing_index_csv",
                                                  "part_drawings_dir", "plates_cnc_dir")))
    if modern:
        if not audit_path.is_file():
            raise ValueError(f"Missing {AUDIT} for manufacturing package")
        audit = v4.read_manifest(audit_path)
        if audit.get("engineering_release") is not False or audit.get("passed") is not True:
            raise ValueError(f"{AUDIT} requires engineering_release=false and passed=true")
        # This replays every drawing, signed cut, trim, occurrence and file
        # digest and compares the canonical audit bytes with the stored report.
        if verify_manufacturing_pack(root) != manifest:
            raise ValueError("Manufacturing manifest changed during verification")
        return manifest["file_sha256"][AUDIT]
    if manifest.get("schema") == SCHEMA:
        # Earlier V4 deliveries contain annotated plates and two tables only.
        if not manifest.get("pack_sha256") or not manifest.get("file_sha256"):
            raise ValueError("Missing legacy manufacturing seal or file digests")
        legacy_inventory(root)
    return None


class ManufacturingPack:
    def __init__(self, folder):
        self.root = Path(folder).resolve()
        self.design = ""
        self.seal = ""
        self.pack_sha256 = ""
        self.digests = {}
        self.by_key = {}
        metadata = {}
        manifest = _inside(self.root, MANIFEST)
        if manifest.is_file():
            metadata = v4.read_manifest(manifest)
            if metadata.get("engineering_release") is not False:
                raise ValueError("Manufacturing engineering_release must be false")
            if "pack_sha256" in metadata and metadata["pack_sha256"] != v4.canonical_digest(
                    {k: v for k, v in metadata.items() if k != "pack_sha256"}):
                raise ValueError("Manufacturing pack SHA-256 mismatch")
            self.design = metadata["design_id"]
            self.pack_sha256 = metadata.get("pack_sha256", "")
            self.seal = metadata.get("manifest_sha256", "")
            self.digests = metadata.get("file_sha256", {})
        cut_path = _inside(self.root, "cut_list.csv")
        cut_fields = ()
        if cut_path.is_file():
            with cut_path.open(encoding="utf-8-sig", newline="") as stream:
                cut_fields = next(csv.reader(stream), ())
        self.audit_sha256 = _verify_shop_evidence(self.root, metadata, cut_fields)
        index = _inside(self.root, "drawing_index.json")
        if index.is_file():
            self._check_digest(index)
            data = v4.read_manifest(index)
            if data.get("engineering_release") is not False or self.seal and data.get("manifest_sha256") != self.seal:
                raise ValueError("Foreign drawing index")
            self.seal = data.get("manifest_sha256", "")
            ids = set()
            for record in data["drawings"]:
                ident = record["mfg_drawing_id"]
                keys, numbers = record["part_keys"], record["part_nos"]
                if (not keys or len(numbers) != len(keys) or ident in ids or
                        not re.fullmatch(r"[\w.-]+", ident) or ident in (".", "..")):
                    raise ValueError("Invalid or duplicate fabrication ID")
                ids.add(ident)
                for attr, directory in (("part_drawing_dxf", "part_drawings"), ("cnc_dxf", "plates_cnc")):
                    if record[attr] != f"{directory}/{ident}.dxf":
                        raise ValueError("Drawing index path mismatch")
                for key, number in zip(keys, numbers):
                    if key in self.by_key:
                        raise ValueError("Ambiguous V4 drawing index")
                    self.by_key[key] = (number, record)
        self.rows = []
        self.available = set()
        for name in ("cut_list.csv", "purchased_bom.csv"):
            file = _inside(self.root, name)
            if _nonempty(file):
                self._check_digest(file)
                self.available.add(name)
                with file.open(encoding="utf-8-sig", newline="") as stream:
                    for row in csv.DictReader(stream):
                        v4.require_research_only(row)
                        self.rows.append((name, row))
        # Legacy plate illustrations are annotated and cannot be scored as separate CNC files.
        self.tables_only = bool(self.available) and not (self.audit_sha256 or index.is_file() or
            _inside(self.root, "part_drawings").is_dir() or _inside(self.root, "plates_cnc").is_dir())

    def verify_revision(self, path: Path) -> dict:
        """Validate the complete new IR, not just sample labels, against the sealed shop package."""
        model = SwAssemblyManifest.from_json(path.read_text("utf-8-sig"))
        if not self.audit_sha256 or not self.pack_sha256 or self.seal != model.manifest_sha256:
            raise ValueError("Recompiled manifest and shop seal differ")
        verified = verify_manufacturing_pack(self.root, model)
        if verified["pack_sha256"] != self.pack_sha256:
            raise ValueError("Shop changed during revision pairing")
        timing = path.with_name("timings.json")
        if not timing.is_file():
            return {}
        clocks = v4.read_manifest(timing)
        if (clocks.get("engineering_release") is not False or clocks["manifest_sha256"] != self.seal
                or clocks["pack_sha256"] != self.pack_sha256):
            raise ValueError("Timing receipt belongs to a different export")
        records = clocks["by_drawing_ns"]
        if set(records) != {row["mfg_drawing_id"] for _, row in self.by_key.values()}:
            raise ValueError("Incomplete drawing clocks")
        for phases in records.values():
            if (set(phases) != {"drawing", "drawing_dxf", "cnc_dxf", "svg", "pdf"}
                    or any(type(ns) is not int or ns < 0 for ns in phases.values())):
                raise ValueError("Invalid drawing clocks")
        total = sum(sum(times.values()) for times in records.values()) / 1e9
        if total <= 0 or total > _number(clocks["full_export_including_internal_checks_sec"]):
            raise ValueError("Drawing clocks exceed serial export time")
        return clocks

    def _check_digest(self, path):
        key = path.relative_to(self.root).as_posix()
        if self.digests and self.digests.get(key) != v4.file_sha256(path):
            raise ValueError("Manufacturing file SHA-256 mismatch for " + key)

    def _artifact(self, target, record, directory, attr):
        folder = _inside(self.root, directory)
        if record:
            path = _inside(folder, self.root / record[attr])
        else:
            path = _match_dxf(folder, target)
        if not path or not _nonempty(path):
            return None
        self._check_digest(path)
        return path

    def observe(self, target):
        if (self.design and target.design_id != self.design or
                self.seal and target.source_manifest_sha256 and self.seal != target.source_manifest_sha256):
            raise ValueError("Foreign manufacturing pack")
        if not self.root.is_dir():
            return {"status": "NO_MANUFACTURING_PACK"}
        number, record = self.by_key.get(target.key, (None, None))
        drawing = self._artifact(target, record, "part_drawings", "part_drawing_dxf")
        result = (_drawing(drawing, target, "semantic_ir_mfg_pack") if drawing
                  else {"status": "MISSING_DRAWING"})
        if self.tables_only:
            result = {"status": "NO_ASSEMBLY_EVIDENCE" if target.assembly else "BOM_ONLY"}
        if target.cnc_required and not self.tables_only:
            cnc = self._artifact(target, record, "plates_cnc", "cnc_dxf")
            result["cnc_present"] = bool(cnc)
            if cnc:
                cut = inspect_dxf(cnc)
                result["cnc_pure"] = cut["cnc_pure"]
                result["drills_mm"] = cut["circles_mm"]
                result["drill_count"] = len(cut["circles_mm"])
                # Cut files are stored in the representative sheet's frame. Only
                # accept an explicitly indexed proper rotation, never a best fit.
                if record and self.audit_sha256 and "template_to_representative_xyz" in record:
                    result["template_to_representative_xyz"] = record["template_to_representative_xyz"][target.key]
        if target.assembly:
            return result
        part_no = target.properties.get("PartNo")
        matches = [(file, row) for file, row in self.rows if row.get("part_key") == target.key or
                   record and row.get("mfg_drawing_id") == record["mfg_drawing_id"] or
                   part_no and part_no in (row.get("part_no"), row.get("item_code"))]
        result["bom_matches"] = len(matches)
        result["csv_files"] = sorted(self.available)
        if len(matches) != 1:
            return result
        file, row = matches[0]
        result["bom_source"] = file
        result["bom_row_sha256"] = v4.canonical_digest(row)
        result["quantity"] = int(row["qty"])
        result["part_key"] = row.get("part_key")
        conflicts = set()
        if result.get("drawing_quantity") not in (None, result["quantity"]):
            conflicts.add("drawing_quantity")
        if file == "cut_list.csv" and self.audit_sha256:
            result.update({k: row[k] if k == "miter_orientation" else _number(row[k]) for k in CUT_FIELDS})
            result["stock_length_mm"] = result["saw_blank_length_mm"]
            result["consistency_audit_sha256"] = self.audit_sha256
        elif row.get("length_mm"):
            result["stock_length_mm"] = _number(row["length_mm"])
        if record:
            # A single sealed fabrication sheet can cover several equivalent templates.
            # Validate membership and total quantity before attributing a grouped CSV line.
            result["mfg_drawing_id"] = record["mfg_drawing_id"]
            keys, ids = record["part_keys"], record["instance_ids"]
            if (row.get("mfg_drawing_id") != record["mfg_drawing_id"] or
                    row.get("part_key") != keys[0] or row.get("part_no") != record["part_nos"][0] or
                    keys != json.loads(row.get("part_keys") or "[]") or
                    sorted(ids) != sorted(json.loads(row.get("instance_ids") or "[]")) or
                    len(ids) != len(set(ids)) or record["quantity"] != len(ids) or len(ids) != result["quantity"]):
                conflicts.add("drawing_index")
            if len(keys) > 1:
                if not target.instance_ids or not set(target.instance_ids) <= set(ids):
                    conflicts.add("instance_ids")
                result.update(part_key=target.key, group_quantity=result["quantity"], quantity=len(target.instance_ids))
            elif target.instance_ids and set(ids) != set(target.instance_ids):
                conflicts.add("instance_ids")
            row = dict(row, part_no=number)
        if file == "purchased_bom.csv":
            row = dict(row, part_no=row.get("item_code"), material_grade=row.get("grade_or_rating"))
        elif row.get("cut_angle_start_deg") and row.get("cut_angle_end_deg"):
            row = dict(row, cut_angles_deg=[row["cut_angle_start_deg"], row["cut_angle_end_deg"]])
        props = v4.properties(row)
        result["bom_fields"] = sorted(props.keys() & target.properties.keys())
        # Membership of a real line item is evidence for inclusion, never for a reference-only item.
        props.setdefault("BOM", "Include")
        props.setdefault("Ref_Only", "False")
        drawn = result.get("properties", {})
        conflicts.update(k for k in props.keys() & drawn.keys() if props[k] != drawn[k])
        result["conflicting_properties"] = sorted(conflicts)
        result["properties"] = {**props, **drawn}
        return result


def pack_index(folders, designs):
    index = {}
    for source in folders:
        root = Path(source).resolve()
        paths = [(design, _inside(root, design)) for design in sorted(designs) if _inside(root, design).is_dir()]
        for design, path in paths or [("", root)]:
            if (path / "manufacturing").is_dir():
                path = _inside(path, "manufacturing")
            pack = ManufacturingPack(path)
            name = pack.design or design or (next(iter(designs)) if len(designs) == 1 else "")
            if not name or (design and name != design) or name in index:
                raise ValueError("Unidentified, conflicting or duplicate manufacturing pack")
            index[name] = pack
    return index


class ExternalSandbox:
    """An explicit out-of-tree CLI. No imports, installation, source copying or PATH discovery."""
    def __init__(self, directory=None, entry=None):
        self.cli = None
        if not directory:
            if entry:
                raise ValueError("--sandbox-cli requires --sandbox-dir")
            return
        self.root = Path(directory).resolve()
        if self.root.is_relative_to(REPO) or REPO.is_relative_to(self.root):
            raise ValueError("The sandbox must be outside and disjoint from the repository")
        candidates = ([entry] if entry else ["step-three-view-toolkit.exe", "step-three-view-toolkit",
                                             "step-three-view-toolkit.py", ".venv/Scripts/step-three-view-toolkit.exe"])
        for name in candidates:
            path = _inside(self.root, name)
            if _nonempty(path):
                self.cli = path
                break

    def observe(self, target, dry_run=False):
        if self.cli is None:
            return {"status": UNAVAILABLE}
        if dry_run:
            return {"status": "DRY_RUN"}
        paths = [_inside(self.root, "inputs/" + target.target_id + suffix) for suffix in (".step", ".stp")]
        step = next((p for p in paths if _nonempty(p)), None)
        if step is None:
            return {"status": "MISSING_STEP_INPUT"}
        step_sha = v4.file_sha256(step)
        command = [str(self.cli)]
        if self.cli.suffix.lower() == ".py":
            interpreter = _inside(self.root, ".venv/Scripts/python.exe")
            command = [str(interpreter if interpreter.is_file() else sys.executable), "-I", "-B", str(self.cli)]
        with tempfile.TemporaryDirectory(prefix="ch6-", dir=self.root) as work:
            out = Path(work) / "views.dxf"
            env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "PATHEXT", "COMSPEC") if k in os.environ}
            env.update(TMP=work, TEMP=work, TMPDIR=work, HOME=work, USERPROFILE=work, PYTHONDONTWRITEBYTECODE="1")
            start = time.perf_counter()
            try:
                run = subprocess.run([*command, "--input", str(step), "--output", str(out)],
                                     cwd=work, env=env, shell=False, timeout=120, check=False,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                return {"status": "TIMEOUT", "wall_time_sec": time.perf_counter() - start}
            except OSError:
                return {"status": UNAVAILABLE}
            elapsed = time.perf_counter() - start
            if v4.file_sha256(step) != step_sha:
                raise ValueError("External input changed during the run")
            if run.returncode or not _nonempty(_inside(Path(work), out)):
                return {"status": "CLI_FAILED", "exit_code": run.returncode, "wall_time_sec": elapsed,
                        "artifact_sha256": {"step": step_sha}}
            result = _drawing(out, target, "external_step_3view_sandbox")
            digests = {"step": step_sha, "dxf": v4.file_sha256(out)}
            if out.with_suffix(".json").is_file():
                sidecar = out.with_suffix(".json")
                digests["measurements"] = v4.file_sha256(sidecar)
                conversion = v4.read_manifest(sidecar).get("conversion")
                if conversion is not None:
                    if (conversion.get("engineering_release") is not False or conversion["input_sha256"] != step_sha
                            or conversion["drawing_sha256"] != digests["dxf"]
                            or conversion["adapter_sha256"] != v4.file_sha256(self.cli)
                            or not 0 < _number(conversion["cli_sec"]) <= elapsed):
                        raise ValueError("External receipt does not match this conversion")
                    # Input solids are context only. A drawing needs independent
                    # evidence of its rendered component count to pass the assembly test.
                    result["conversion"] = {k: conversion[k] for k in (
                        "version", "mode", "adapter_sha256", "entrypoint_sha256", "review_sha256", "source_solid_count",
                        "main_sheet_dimensions", "sheet_count", "first_angle", "draft_state", "review_required", "cli_sec")}
            result["artifact_sha256"] = digests
            result["wall_time_sec"] = elapsed
            return result
