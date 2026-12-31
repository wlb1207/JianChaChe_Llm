"""Read-only V4 manufacturing metadata shared by drawing plans and the 3-way study."""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Iterator

# Use the existing standard-library delivery guard without importing deep_span's
# numerical package. No COM or geometry kernel is needed to inspect a manifest.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "IntelligentDesignEngine" / "deep_span"))
try:
    from l4_delivery.schema import find_vendor_markers
finally:
    sys.path.pop(0)

V4_FIELDS = (
    "PartNo", "MaterialGrade", "SectionSpec", "CutAnglesDeg", "WeldGrade", "CoatingSpec",
    "FastenerGrade", "ToleranceSpec", "NormClauseIds", "BOM", "Ref_Only",
)
_ALIASES = {
    "PartNo": ("part_no",), "MaterialGrade": ("material_grade", "grade"),
    "SectionSpec": ("section_spec",), "CutAnglesDeg": ("cut_angles_deg",),
    "WeldGrade": ("weld_grade",), "CoatingSpec": ("coating_spec",),
    "FastenerGrade": ("fastener_grade",), "ToleranceSpec": ("tolerance_spec",),
    "NormClauseIds": ("norm_clause_ids", "clause_ids"),
    "Ref_Only": ("ref_only", "RefOnly"), "BOM": ("bom",),
}


def canonical_digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def require_research_only(value: Any) -> None:
    """SW custom properties are strings. Any affirmative or malformed marker is fatal."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "engineering_release" and child is not False and child != "false":
                raise ValueError("engineering_release must remain false")
            if isinstance(child, (dict, list)):
                require_research_only(child)
    elif isinstance(value, list):
        for child in value:
            if isinstance(child, (dict, list)):
                require_research_only(child)


def read_manifest(source: Path | str | dict) -> dict:
    data = source if isinstance(source, dict) else json.loads(Path(source).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected a V4 manifest object")
    require_research_only(data)
    if "manifest_sha256" in data and data.get("schema_version") == "m4_cad_sw.r2":
        if data["manifest_sha256"] != canonical_digest({k: v for k, v in data.items() if k != "manifest_sha256"}):
            raise ValueError("V4 manifest SHA-256 mismatch")
    return data


def _document_value(data: dict, key: str) -> str:
    """Readbacks carry shared identifiers on BOM documents, not individual parts."""
    values = {data.get(key)}
    documents = data.get("documents") or {}
    for doc in documents.values() if isinstance(documents, dict) else documents:
        props = doc.get("properties") or {}
        # The separate reference assembly has its own independent identifier.
        if props.get("BOM") != "Exclude":
            values.add(props.get(key))
    values.discard(None)
    values.discard("")
    if len(values) > 1:
        raise ValueError("Conflicting V4 " + key)
    return next(iter(values), "")


def design_id(data: dict) -> str:
    return _document_value(data, "design_id") or data.get("vehicle", "")


def source_seal(data: dict) -> str:
    """Cross-check the package identity carried by SW readback and compiled records."""
    return _document_value(data, "manifest_sha256")


def records(data: dict) -> Iterator[tuple[str, str, dict]]:
    """Yield (part/subassembly, key, row) from compiled lists and SW readback maps."""
    for section in ("parts", "documents", "subassemblies", "assemblies", "tree"):
        rows = data.get(section) or []
        for key, row in (rows.items() if isinstance(rows, dict) else enumerate(rows)):
            if not isinstance(row, dict):
                raise ValueError(f"Invalid {section} record")
            name = row.get("part_key") or row.get("name") or (key if isinstance(key, str) else None)
            name = name or row.get("file_name") or row.get("part") or row.get("part_path") or row.get("path")
            name = name or properties(row).get("PartNo")
            if not name:
                raise ValueError(f"Missing {section} identifier")
            name = re.sub(r"(?i)\.sld(?:prt|asm)$", "", str(name).replace("\\", "/").split("/")[-1])
            yield ("part" if section == "parts" else "subassembly"), name, row


def record_path(kind: str, key: str, row: dict) -> str:
    saved = (row.get("creation") or row.get("build") or {}).get("save") or {}
    path = (row.get("model_rel_path") or row.get("rel_path") or row.get("part_path") or row.get("path")
            or row.get("file_name") or row.get("part") or saved.get("path") or key)
    suffix = ".SLDPRT" if kind == "part" else ".SLDASM"
    path = str(path).replace("\\", "/")
    return path if path.lower().endswith(suffix.lower()) else path + suffix


def _flag(value: Any) -> bool:
    flag = str(value).strip().lower()
    if flag not in ("true", "false", "yes", "no", "1", "0", "include", "exclude"):
        raise ValueError("Invalid V4 BOM/reference flag")
    return flag in ("true", "yes", "1", "exclude")


def properties(row: dict) -> dict[str, str]:
    """Normalize a manifest spec, a custom property bag, or an assembly readback.

    Match m4_cad_sw.manufacturing.part_properties formatting. Never infer a
    material grade or an identifier from an opaque native file name.
    """
    out = {}
    bags = [row, row.get("title_block"), row.get("properties"), row.get("custom_properties"),
            row.get("verified_custom_properties")]
    for bag in bags:
        if not isinstance(bag, dict) or bag.get("verified") is False:
            continue
        if "engineering_release" in bag:
            require_research_only({"engineering_release": bag["engineering_release"]})
        for field in V4_FIELDS:
            keys = (field, *_ALIASES[field], f'$PRPSHEET:"{field}"')
            value = next((_resolved(bag[k]) for k in keys if k in bag and bag[k] not in (None, "")), None)
            if value is None or not str(value).strip() or "$PRP" in str(value).upper():
                continue
            if field == "CutAnglesDeg" and isinstance(value, (tuple, list)):
                if len(value) != 2 or not all(0 <= float(a) <= 90 for a in value):
                    raise ValueError("Invalid V4 cut angles")
                value = " / ".join(f"{float(a):.6f}" for a in value)
            if field == "NormClauseIds" and isinstance(value, (tuple, list)):
                value = " | ".join(str(c) for c in value)
            if field == "Ref_Only":
                value = str(_flag(value))
            if field == "BOM":
                # A boolean BOM is an inclusion flag. BOMExclude has the opposite sense.
                text = str(value).strip().lower()
                include = text == "include" if text in ("include", "exclude") else _flag(value)
                value = "Include" if include else "Exclude"
            out[field] = str(value).strip()
        for flag in ("bom_exclude", "BOMExclude"):
            if flag in bag:
                expected = "Exclude" if _flag(bag[flag]) else "Include"
                if out.setdefault("BOM", expected) != expected:
                    raise ValueError("Inconsistent V4 BOM exclusion")
    if "Ref_Only" in out or "BOM" in out:
        ref = out.setdefault("Ref_Only", str(out.get("BOM") == "Exclude")) == "True"
        if (out.setdefault("BOM", "Exclude" if ref else "Include") == "Exclude") != ref:
            raise ValueError("Inconsistent V4 BOM and Ref_Only")
    if find_vendor_markers(" ".join(out.values())):
        raise ValueError("Non-neutral V4 drawing metadata")
    return out


def sheet_links(values: dict) -> dict[str, str]:
    return {k: f'$PRPSHEET:"{k}"' for k in V4_FIELDS if values.get(k)}


def _resolved(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    if value.get("verified") is False:
        return None
    return value["resolved"] if value.get("resolved") not in (None, "") else value.get("value")


def semantic_dimensions(row: dict) -> dict[str, float]:
    dims = row.get("dimensions_mm") or (row.get("build") or {}).get("dimensions_mm") or {}
    if not dims:
        dims = {d[0]: d[1] for d in row.get("semantic_dimensions", []) if len(d) < 3 or d[2] == "mm"}
    result = {k: float(v) for k, v in dims.items()}
    if not all(math.isfinite(v) for v in result.values()):
        raise ValueError("Invalid semantic dimensions")
    return result


def _positive(value: Any) -> float:
    number = float(value)
    if isinstance(value, bool) or not math.isfinite(number) or number <= 0:
        raise ValueError("Expected a positive finite length in mm")
    return number


def drawing_length(row: dict) -> tuple[float | None, str]:
    """Prefer measured axial length. A miter blank and net stock are different quantities."""
    brep = row.get("brep_metrology") or row.get("brep") or {}
    for box in (brep, row):
        if box.get("verified") is False or box.get("extent_method") in ("approximate_part_box", "assembly_box"):
            continue
        for key in ("brep_length_mm", "measured_length_mm", "brep_measured_length_mm"):
            if box.get(key) is not None:
                return _positive(box[key]), "brep"
        if box is brep and "length_mm" in box:
            return _positive(box["length_mm"]), "brep"
        extents = box.get("measured_3d_extents_mm") or box.get("extents_mm")
        if isinstance(extents, dict):
            extents = [extents[k] for k in ("Lx", "Ly", "Lz")]
        if extents and len(extents) == 3:
            return max(_positive(x) for x in extents), "measured_extent"
        bounds = box.get("after_bounds_mm") or box.get("brep_bounds_mm")
        if bounds and len(bounds) == 6:
            return max(_positive(abs(float(b) - float(a))) for a, b in zip(bounds[:3], bounds[3:])), "measured_extent"
    for bag in (row.get("verified_custom_properties"), row.get("custom_properties"), row.get("properties"), row):
        if isinstance(bag, dict) and bag.get("verified") is not False:
            for key in ("FinishedOverallLengthMm", "finished_overall_length_mm", "LengthMm", "CutLengthMm",
                        "StockLengthMm", "stock_length_mm", "length_mm"):
                value = _resolved(bag.get(key))
                if value not in (None, "", 0):
                    return _positive(value), key
    for name, value in semantic_dimensions(row).items():
        if name.split("@")[0] in ("BlankLength", "MemberLength", "CylinderLength", "PlateLength"):
            return _positive(value), name
    return None, ""
