"""Deterministic standard-library writers. The isolated worker has no fonts or CAD runtime."""
from __future__ import annotations

from html import escape
import math

from .shop_drawing import Text


# Paper-space line weights, in mm. DXF colours use the standard ACI palette.
INK = {"OUTLINE": ("#162b3c", .52, 7), "DRILL": ("#006458", .42, 3),
       "DETAIL": ("#162b3c", .42, 7),
       "CENTER": ("#357d77", .18, 4), "DIMENSIONS": ("#075b99", .22, 5),
       "NOTES": ("#203b4d", .22, 7), "TITLE": ("#476475", .28, 8),
       "HEADING": ("#07534e", .35, 3), "HOLD": ("#ad3e13", .35, 1)}


def dxf_text(s):
    # AC1009 uses %%c for a diameter. The preview uses the actual glyph.
    return s.replace("—", "-").replace("×", "x").replace("Φ", "%%c").replace("°", "%%d")


def _num(x):
    return f"{x:.9f}".rstrip("0").rstrip(".") if abs(x) >= 5.e-10 else "0"


def dxf(cut, sheet=None):
    """AC1009 with closed model-space paths. CNC has no annotation records at all."""
    out = []
    def put(*items):
        out.extend(_num(v) if isinstance(v, float) else str(v) for v in items)
    def point(code, pt):
        put(code, pt[0], code+10, pt[1], code+20, 0)
    def mark(m):
        if isinstance(m, Text):
            put(0, "TEXT", 8, m.layer)
            point(10, sheet.model(m.at))
            put(40, .74*m.size/sheet.scale, 1, dxf_text(m.text), 50, 90 if m.vertical else 0, 41, .83)
            if m.centered:
                put(72, 1)
                point(11, sheet.model(m.at))
                put(73, 2)
        else:
            put(0, "LINE", 8, m.layer)
            point(10, sheet.model(m.a))
            point(11, sheet.model(m.b))

    put(0, "SECTION", 2, "HEADER", 9, "$ACADVER", 1, "AC1009",
        9, "$INSUNITS", 70, 4, 9, "$LUNITS", 70, 2, 9, "$LUPREC", 70, 4,
        0, "ENDSEC", 0, "SECTION", 2, "TABLES",
        0, "TABLE", 2, "LTYPE", 70, 1, 0, "LTYPE", 2, "CONTINUOUS", 70, 0,
        3, "Solid line", 72, 65, 73, 0, 40, 0, 0, "ENDTAB")
    layers = tuple(INK) if sheet else ("OUTLINE", "DRILL")
    put(0, "TABLE", 2, "LAYER", 70, len(layers)+1)
    for layer in ("0", *layers):
        put(0, "LAYER", 2, layer, 70, 0, 62, INK[layer][2] if layer != "0" else 7, 6, "CONTINUOUS")
    put(0, "ENDTAB")
    if sheet:
        put(0, "TABLE", 2, "DIMSTYLE", 70, 1, 0, "DIMSTYLE", 2, "STANDARD", 70, 0,
            40, 1./sheet.scale, 41, 2.5, 42, 1.2, 44, 1.5, 140, 2.8, 0, "ENDTAB")
    put(0, "ENDSEC", 0, "SECTION", 2, "BLOCKS")
    if sheet:
        for i, dim in enumerate(sheet.dimensions, 1):
            name = f"*D{i}"
            put(0, "BLOCK", 8, "0", 2, name, 70, 1)
            point(10, (0, 0))
            put(3, name)
            for m in dim.marks:
                mark(m)
            put(0, "ENDBLK", 8, "0")
    put(0, "ENDSEC", 0, "SECTION", 2, "ENTITIES")
    for loop in cut.loops:
        put(0, "POLYLINE", 8, "OUTLINE", 66, 1, 10, 0, 20, 0, 30, 0, 70, 1)
        for q in loop:
            put(0, "VERTEX", 8, "OUTLINE")
            point(10, q)
            put(70, 0)
        put(0, "SEQEND", 8, "OUTLINE")
    for x, y, dia in cut.drills:
        put(0, "CIRCLE", 8, "DRILL")
        point(10, (x, y))
        put(40, dia/2)
    if sheet:
        for i, dim in enumerate(sheet.dimensions, 1):
            put(0, "DIMENSION", 8, "DIMENSIONS", 2, f"*D{i}", 3, "STANDARD")
            point(10, sheet.model(dim.base))
            point(11, sheet.model(dim.text_at))
            put(70, 32, 1, "<>")
            point(13, dim.start)
            point(14, dim.end)
            put(50, dim.axis*90)
        for m in sheet.marks:
            mark(m)
    put(0, "ENDSEC", 0, "EOF")
    return ("\r\n".join(out)+"\r\n").encode("ascii")


def svg(sheet):
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="420mm" height="297mm" viewBox="0 0 420 297">',
           '<rect width="420" height="297" fill="white"/>']
    for m in sheet.graphics():
        colour, width, _ = INK[m.layer]
        if isinstance(m, Text):
            x, y = m.at
            shift = .3*m.size if m.centered else 0.
            out.append(f'<text transform="translate({x:.6f} {297-y:.6f}) rotate({-90 if m.vertical else 0})" '
                       f'y="{shift}" text-anchor="{"middle" if m.centered else "start"}" '
                       f'font-family="monospace" font-size="{m.size}" fill="{colour}" '
                       f'font-weight="{"bold" if m.layer in ("HEADING","HOLD") else "normal"}">{escape(m.text)}</text>')
        else:
            out.append(f'<path d="M{m.a[0]:.6f} {297-m.a[1]:.6f}L{m.b[0]:.6f} {297-m.b[1]:.6f}" '
                       f'stroke="{colour}" stroke-width="{width}" stroke-linecap="round"/>')
    for x, y, d in sheet.cut.drills:
        u, v = sheet.paper((x, y))
        out.append(f'<circle cx="{u:.6f}" cy="{297-v:.6f}" r="{d*sheet.scale/2:.6f}" '
                   f'fill="none" stroke="{INK["DRILL"][0]}" stroke-width="{INK["DRILL"][1]}"/>')
    return ("\n".join([*out, "</svg>", ""])).encode("utf8")


def pdf(sheet):
    """Single page, vector strokes and base-14 fonts, no timestamp or system font lookup."""
    unit = 72./25.4
    out = [f"{unit:.9f} 0 0 {unit:.9f} 0 0 cm 1 J"]
    def pen(layer):
        colour, width, _ = INK[layer]
        rgb = " ".join(f"{v/255:.4f}" for v in bytes.fromhex(colour[1:]))
        out.append(f"{rgb} rg {rgb} RG {width} w")
    for m in sheet.graphics():
        pen(m.layer)
        if not isinstance(m, Text):
            out.append("%.6f %.6f m %.6f %.6f l S" % (*m.a, *m.b))
            continue
        x, y = m.at
        if m.centered:
            shift = m.size*.30
            x += shift if m.vertical else -shift*len(m.text)
            y -= shift*len(m.text) if m.vertical else shift
        matrix = "0 1 -1 0" if m.vertical else "1 0 0 1"
        font = "F2" if m.layer in ("HEADING", "HOLD") else "F1"
        out.append(f"BT /{font} {m.size} Tf {matrix} {x:.6f} {y:.6f} Tm")
        for i, part in enumerate(m.text.split("Φ")):
            if i:
                out.append(f"/F3 {m.size} Tf (F) Tj /{font} {m.size} Tf")
            escaped = dxf_text(part).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            out.append(f"({escaped}) Tj")
        out.append("ET")
    pen("DRILL")
    for x, y, d in sheet.cut.drills:
        u, v = sheet.paper((x,y))
        r = d*sheet.scale/2
        points = [(r,0), (0,r), (-r,0), (0,-r), (r,0)]
        k = 4*(math.sqrt(2)-1)/3
        out.append(f"{u+r:.6f} {v:.6f} m")
        for (a,b), (c,e) in zip(points,points[1:]):
            out.append("%.6f %.6f %.6f %.6f %.6f %.6f c" % (u+a+c*k,v+b+e*k,u+c+a*k,v+e+b*k,u+c,v+e))
        out.append("h S")
    stream = ("\n".join(out)+"\n").encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {420*unit:.6f} {297*unit:.6f}] "
         "/Resources << /Font << /F1 4 0 R /F2 5 0 R /F3 6 0 R >> >> /Contents 7 0 R >>").encode("ascii"),
        *(f"<< /Type /Font /Subtype /Type1 /BaseFont /{f} >>".encode("ascii")
          for f in ("Courier", "Courier-Bold", "Symbol")),
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")+stream+b"endstream"]
    data = bytearray(b"%PDF-1.4\n")
    entries = ["0000000000 65535 f "]
    for i, body in enumerate(objects, 1):
        entries.append(f"{len(data):010d} 00000 n ")
        data.extend(f"{i} 0 obj\n".encode("ascii")+body+b"\nendobj\n")
    start, n = len(data), len(entries)
    data.extend((f"xref\n0 {n}\n"+"\n".join(entries)
                 +f"\ntrailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n").encode("ascii"))
    return bytes(data)
