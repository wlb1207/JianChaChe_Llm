"""Optional, memory-only vector readers. No rasterization, OCR or document actions."""
from __future__ import annotations

import io
import math
import re

from ._pdf_stream import Page, _box, _intersect, _read_python


def _fitz(data, index):
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz

    with fitz.open(stream=data, filetype="pdf") as document:
        if document.needs_pass or document.page_count > 50000:
            raise ValueError("unsupported page count or encryption")
        source = document[index]
        page = Page(float(source.rect.width), float(source.rect.height), backend="fitz")
        sheet = (0., 0., page.width, page.height)
        rotation = source.rotation_matrix

        def xy(point):
            p = point * rotation
            if not (math.isfinite(p.x) and math.isfinite(p.y) and max(abs(p.x), abs(p.y)) < 1.e10):
                raise ValueError("Invalid vector coordinate")
            return float(p.x), page.height-float(p.y)

        clips = []
        try:
            records = source.get_drawings(extended=True)
        except TypeError:
            records = source.get_drawings()
        for record in records:
            level = record.get("level", 0)
            while clips and clips[-1][0] >= level:
                clips.pop()
            clip = clips[-1][1] if clips else sheet
            if record["type"] == "clip":
                rect = record.get("scissor")
                if rect is None:
                    page.incomplete = True
                else:
                    clips.append((level, _intersect(clip, _box([xy(rect.tl), xy(rect.br)]))))
                continue
            if record["type"] == "group":
                continue
            if record.get("stroke_opacity") == 0 and record.get("fill_opacity") in (None, 0):
                continue
            current = []
            closed = bool(record.get("closePath") or record["type"] in ("f", "fs"))
            for item in record["items"]:
                page.tokens_left -= 1
                if page.tokens_left < 0 or len(current) > 10000:
                    raise ValueError("PDF path limit")
                op = item[0]
                if op in ("re", "qu"):
                    if current:
                        page.add_path(current, closed, clip)
                        current = []
                    r = item[1]
                    pts = (r.bl, r.br, r.tr, r.tl) if op == "re" else (r.ll, r.lr, r.ur, r.ul)
                    page.add_path([xy(p) for p in pts], True, clip)
                    continue
                if op not in ("c", "l"):
                    page.incomplete = True
                    continue
                p, q = xy(item[1]), xy(item[-1])
                if current and math.dist(current[-1], p) > .0001:
                    page.add_path(current, closed, clip)
                    current = []
                if not current:
                    current.append(p)
                if op == "c":
                    u, v = xy(item[2]), xy(item[3])
                    for j in range(1, 12):
                        t = j/12
                        current.append(tuple((1-t)**3*a + 3*t*(1-t)**2*b + 3*t*t*(1-t)*c + t**3*d
                                             for a, b, c, d in zip(p, u, v, q)))
                current.append(q)
                if len(current) > 2 and math.dist(current[-1], current[0]) < .0001:
                    page.add_path(current, True, clip)
                    current = []
            page.add_path(current, closed, clip)
        page.texts = source.get_text("text", flags=0).splitlines()
        page.image = bool(source.get_images())
        return page


def _pypdf(data, index):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted:
        raise ValueError("encrypted PDF")
    page = _read_python(data, index, reader=reader)
    page.texts = reader.pages[index].extract_text().splitlines()
    return page


def read_optional(data, index, fallback):
    # Never hand a failed size/decode guard to a less restrictive decoder.
    if fallback.incomplete:
        return fallback
    for backend in (_fitz, _pypdf):
        try:
            page = backend(data, index)
            if (page.incomplete or (fallback.paths and not page.paths)
                    or len(page.texts) > 30000 or sum(map(len, page.texts)) > 4*1024**2):
                continue
            # Broken legacy font tables can erase zero bytes or return gibberish.
            # Preserve visible split TJ labels and Chinese measurements if needed.
            def score(rows):
                # Score only dimensions the importer can actually calibrate.
                # Some readers join "32000mm" and "depth" into "32000mmdepth".
                # Dropping the width there could hide a conflicting height.
                from .pdf_importer import _annotations, _SCALE
                dims = _annotations(rows, None)
                return (sum(d["kind"] in ("width", "depth") for d in dims),
                        len(dims) + sum(len(_SCALE.findall(s)) for s in rows),
                        sum(len(re.findall(r"[\u4e00-\u9fff]", s)) for s in rows))
            if fallback.clipped_text or not page.texts or score(fallback.texts) > score(page.texts):
                page.texts = fallback.texts
            return page
        except Exception:
            # Missing, incompatible or rejecting optional backend.
            continue
    return fallback
