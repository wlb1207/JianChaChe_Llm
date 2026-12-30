"""Section-file dispatch. Only a reviewed PDF can reach the design contract."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from ..l4_dxf import parse_bridge_pdf
from .contracts import UniversalDesignRequest, require_research_only
from .envelopes import parse_request, write_new, output_folder


def _csv_section(path):
    """Each optional group is one polygon. A rail row supplies an x coordinate."""
    groups, seats = {}, []
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        rows = csv.reader(source)
        header = next(rows, [])
        names = [v.strip().lower().removesuffix("_mm") for v in header]
        if len(names) != len(set(names)) or "x" not in names or "y" not in names:
            raise ValueError("CSV needs x_mm,y_mm columns and optional group")
        if set(names) - {"x", "y", "group"}:
            raise ValueError("Unknown CSV column")
        for row in rows:
            if not row:
                continue
            item = dict(zip(names, row, strict=True))
            group = item.get("group", "deck").strip().lower()
            x = float(item["x"])
            if group == "rail":
                seats.append(x)
            else:
                if group != "deck" and not group.startswith("obstacle"):
                    raise ValueError("Use deck, obstacle_<id> or rail for CSV groups")
                groups.setdefault(group, []).append([x, float(item["y"])])
    if "deck" not in groups:
        raise ValueError("Missing CSV deck polygon")
    result = dict(polyline=groups.pop("deck"), obstacles=list(groups.values()))
    if seats:
        result["rail_seats_mm"] = seats
    return result


def _json_section(path):
    from .cli import _read_json
    data = _read_json(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        return dict(polyline=data)
    if not isinstance(data, dict):
        raise ValueError("Expected a section object or polygon")
    require_research_only(data)
    if data.get("schema") == "L4-ENVELOPE-1":
        return dict(envelope=data)
    if "polyline" not in data or set(data) - {
            "polyline", "obstacles", "rail_seats_mm", "span_m", "name", "rail_count", "rails",
            "engineering_release", "interface_lock", "soffit_clearance_mm"}:
        raise ValueError("Expected manual section points or a signed L4-ENVELOPE-1")
    return data


def _preview(options, folder):
    return parse_request(UniversalDesignRequest.from_dict(options), folder)


def _pdf(path, options, folder):
    draft = parse_bridge_pdf(path, page_index=options.pop("page_index", 0),
                             unit_hint=options.pop("unit_hint", None))
    supplied = options.pop("source_sha256", draft.source_sha256)
    if supplied != draft.source_sha256:
        raise ValueError("The reviewed PDF has changed. Import the page again")
    confirm = options.pop("human_confirmed", False)
    if type(confirm) is not bool:
        raise ValueError("human_confirmed must be boolean")
    if "soffit_clearance_mm" in options:
        reviewed = dict(options.get("confirmed_envelope") or {})
        if "soffit_clearance_mm" in reviewed:
            raise ValueError("Duplicate soffit_clearance_mm")
        reviewed["soffit_clearance_mm"] = options.pop("soffit_clearance_mm")
        options["confirmed_envelope"] = reviewed
    if set(options) - {"name", "span_m", "rail_count", "rails", "confirmed_envelope"}:
        raise ValueError("Unexpected PDF input. Supply edited fields in confirmed_envelope")
    result = draft.to_dict()
    if not confirm:
        if "confirmed_envelope" in options:
            raise ValueError("Explicit human confirmation is required")
        if folder is not None:
            target = output_folder(folder) / "pdf_draft.json"
            write_new(target, result)
            result["paths"] = dict(draft_json=str(target))
        return result
    env = draft.confirm(human_confirmed=True, **options)
    preview = _preview(dict(envelope=env), folder)
    return dict(preview, confirmed_envelope=env, requires_human_confirmation=False,
                human_confirmed=True, page_index=draft.page_index, parse_mode=draft.parse_mode,
                source_sha256=draft.source_sha256)


def analyze_envelope(*, output_dir=None, pdf_only=False, **options):
    require_research_only(options)
    paths = [options.pop(k) for k in ("path", "file_path", "pdf_path", "dxf_path", "input_path")
             if k in options]
    if not paths and not pdf_only and ("polyline" in options or "envelope" in options):
        return _preview(options, output_dir)
    if len(paths) != 1:
        raise ValueError("Supply one section file")
    path = Path(paths[0])
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _pdf(path, options, output_dir)
    if pdf_only or suffix not in {".csv", ".json", ".dxf"} or path.stat().st_size > 32*1024*1024:
        raise ValueError("Expected a supported section file of at most 32 MiB")
    if suffix == ".dxf":
        if "unit_hint" in options:
            if "unit_override" in options:
                raise ValueError("Duplicate DXF unit")
            options["unit_override"] = options.pop("unit_hint")
        return _preview(dict(options, dxf_path=path), output_dir)
    fields = _csv_section(path) if suffix == ".csv" else _json_section(path)
    if any(fields[k] != options[k] for k in fields.keys() & options.keys()):
        raise ValueError("Conflicting section fields")
    return _preview({**fields, **options}, output_dir)
