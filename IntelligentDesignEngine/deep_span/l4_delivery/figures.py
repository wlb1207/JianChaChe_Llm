"""Deterministic, self-contained figures. Geometry and bars render with only the stdlib."""
from __future__ import annotations

from html import escape
from math import ceil, floor, hypot, isfinite
import struct
import zlib

WIDTH = 1800
FILES = ("section.png", "limits.png")
COLORS = ("FFFFFF", "193750", "CBDCE7", "136798", "077A70", "B95324", "E7EFF4", "FAE6CF", "597082")
WHITE, INK, DECK, BLUE, TEAL, WARN, GRID, DUCT, NOTE = range(len(COLORS))


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


class Plot:
    """Indexed scan-line drawing. Fonts are optional, never required for coordinates or data."""
    def __init__(self, height):
        self.h = height
        self.rows = [bytearray(WIDTH) for _ in range(height)]
        self.labels = []

    def strip(self, x1, x2, y, color):
        a, b = max(0, round(x1)), min(WIDTH, round(x2))
        if 0 <= y < self.h and a < b:
            self.rows[y][a:b] = bytes([color]) * (b - a)

    def rect(self, x, y, u, v, color):
        for j in range(max(0, round(y)), min(self.h, round(v))):
            self.strip(x, u, j, color)

    def poly(self, points, color):
        edges = [(x, y, a, b) if b > y else (a, b, x, y)
                 for (x, y), (a, b) in zip(points, points[1:] + points[:1]) if b != y]
        if not edges:
            return
        for r in range(max(0, floor(min(p[1] for p in edges))), min(self.h, ceil(max(p[3] for p in edges)))):
            y = r + .5
            xs = sorted(x + (u-x)*(y-v)/(w-v) for x, v, u, w in edges if v <= y < w)
            for a, b in zip(xs[::2], xs[1::2]):
                self.strip(a, b, r, color)

    def line(self, a, b, width, color):
        x, y = a
        u, v = b
        r = width / 2
        length = hypot(u-x, v-y)
        if length < 1:
            self.rect(x-r, y-r, x+r, y+r, color)
            return
        dx, dy = (v-y) * r/length, (x-u) * r/length
        self.poly([(x+dx, y+dy), (u+dx, v+dy), (u-dx, v-dy), (x-dx, y-dy)], color)

    def text(self, x, y, value, color=INK, size=34, *, fallback="", right=False):
        self.labels.append((x, y, value, color, size, fallback, right))

    def _numeric(self):
        # Portable numeric legend if the system has no CJK fonts. The caption
        # gives the series order and units as ordinary, searchable Word text.
        digits = {"0":"abcdef", "1":"bc", "2":"abdeg", "3":"abcdg", "4":"bcfg",
                  "5":"acdfg", "6":"acdefg", "7":"abc", "8":"abcdefg", "9":"abcdfg", "-":"g"}
        bars = [(0, 0, 3, 0), (3, 0, 3, 3), (3, 3, 3, 6), (0, 6, 3, 6),
                (0, 3, 0, 6), (0, 0, 0, 3), (0, 3, 3, 3)]
        for x, y, _, col, _, text, right in self.labels:
            x -= 24 * len(text) if right else 0
            for char in text:
                for k in digits.get(char, ""):
                    a, b, u, v = bars[ord(k)-97]
                    self.rect(x+a*5-2, y+b*5-16, x+u*5+2, y+v*5-12, col)
                if char == ".":
                    self.rect(x, y+10, x+5, y+15, col)
                x += 24

    def png(self):
        palette = bytes.fromhex("".join(COLORS))
        try:
            # Optional text shaper only. PNG pixels never depend on a network service.
            from PIL import Image, ImageDraw, ImageFont
            import io
            fonts = {size: ImageFont.truetype("msyh.ttc", size) for *_, size, _, _ in self.labels}
            image = Image.frombytes("P", (WIDTH, self.h), b"".join(self.rows))
            image.putpalette(palette)
            image = image.convert("RGB")
            draw = ImageDraw.Draw(image)
            for x, y, label, col, size, _, right in self.labels:
                draw.text((x, y), label, font=fonts[size], fill="#" + COLORS[col], anchor="rm" if right else "lm")
            buffer = io.BytesIO()
            image.save(buffer, "PNG", compress_level=9)
            return buffer.getvalue()
        except (ImportError, OSError, AttributeError, ValueError):
            self._numeric()
            header = struct.pack(">IIBBBBB", WIDTH, self.h, 8, 3, 0, 0, 0)
            data = zlib.compress(b"".join(b"\0" + row for row in self.rows), 9)
            return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"PLTE", palette)
                    + _chunk(b"IDAT", data) + _chunk(b"IEND", b""))


def section(bundle):
    plot = Plot(560)
    deck = bundle.bridge_envelope_xy_mm
    rings = (deck, *bundle.obstacles_xy_mm)
    members = [(m.start_mm[:2], m.end_mm[:2]) for m in bundle.members]
    points = [p for curve in (*rings, *members) for p in curve]
    xs, ys = zip(*points)
    u, v = min(xs), max(ys)
    scale = min((WIDTH-78)/max(1., max(xs)-u), 420/max(1., v-min(ys)))
    mx, my = (max(xs)+u)/2, (min(ys)+v)/2

    def xy(p):
        return (WIDTH/2 + (p[0]-mx)*scale, 319 - (p[1]-my)*scale)

    for i, ring in enumerate(rings):
        poly = list(map(xy, ring))
        plot.poly(poly, DUCT if i else DECK)
        for a, b in zip(poly, poly[1:]+poly[:1]):
            plot.line(a, b, 5, WARN if i else INK)
        if i == 0:
            for cell in bundle.odd_summary.get("interior_voids_mm", ()):
                poly = list(map(xy, cell))
                plot.poly(poly, WHITE)
                for a, b in zip(poly, poly[1:]+poly[:1]):
                    plot.line(a, b, 4, NOTE)
    for a, b in members:
        plot.line(xy(a), xy(b), 3, BLUE)
    bottom = min(y for x, y in deck)
    for seat in bundle.rail_positions_mm:
        x, y = xy((seat, bottom))
        plot.line((x, y-21), (x, y+27), 6, TEAL)
        plot.line((x-16, y), (x+16, y), 9, TEAL)
    legend = [(INK, "主梁断面"), (BLUE, "检查车构件"), (TEAL, "轨位")]
    if len(rings) > 1:
        legend.append((WARN, "障碍物"))
    for i, (color, name) in enumerate(legend):
        x = 38 + 285*i
        plot.rect(x, 30, x+42, 48, color)
        plot.text(x+58, 37, name, color)
    plot.text(1762, 37, f"轨距  {bundle.rail_gauge_mm:g} mm", NOTE, right=True)
    plot.rect(38, 78, 1762, 82, GRID)
    return plot.png()


def ratios(phy):
    """Upper bounds use demand / limit. For the lower buckling bound use limit / result."""
    rows = []
    for name, value, limit, lower in (
        ("峰值应力", "max_stress_mpa", "allowable_stress_mpa", False),
        ("活载挠度", "max_live_deflection_ratio", None, False),
        ("整体屈曲", "min_buckling_lambda_cr", "buckling_lambda_min", True),
        ("最大轮压", "max_wheel_load_kn", "wheel_load_limit_kn", False),
        ("宽频 Z 向", "broadband_z_acc_2pct", "broadband_limit", False),
        ("宽频 Y 向", "broadband_y_acc_2pct", "broadband_limit", False),
    ):
        actual = phy.get(value)
        threshold = 1. if limit is None else phy.get(limit, {"buckling_lambda_min": 2.2, "broadband_limit": 6.}.get(limit))
        ratio = None
        if (type(actual) in (float, int) and type(threshold) in (float, int)
                and isfinite(actual) and isfinite(threshold) and threshold > 0 and actual >= 0 and (actual or not lower)):
            ratio = threshold / actual if lower else actual / threshold
        rows.append((name, ratio))
    return rows


def limits(bundle):
    plot = Plot(540)
    data = ratios(bundle.physics_216_summary)
    extent = max(1.12, max((v for _, v in data if v is not None), default=0.) * 1.04)
    x0, end = 276, 1490
    dx = (end-x0) / extent
    plot.text(40, 40, "指标", NOTE, 32)
    plot.text(1745, 40, "剩余裕度", NOTE, 32, right=True)
    for factor in (0., .5, 1.):
        x = x0 + dx*factor
        plot.text(x-18, 40, f"{factor:.0%}", NOTE, 30, fallback=str(int(factor*100)))
        plot.rect(x-1, 74, x+2, 525, GRID)
    for i, (name, v) in enumerate(data):
        y = 112 + i*74
        plot.text(40, y, name, size=34, fallback=str(i+1))
        plot.rect(x0, y-16, end, y+16, GRID)
        if v is not None:
            color = WARN if v > 1. else TEAL if i >= 4 else BLUE
            plot.rect(x0, y-16, x0+dx*v, y+16, color)
            plot.text(1745, y, f"{1-v:+.1%}", color, 35, fallback=f"{100*(1-v):.1f}", right=True)
        else:
            plot.text(1745, y, "待核", NOTE, fallback="-", right=True)
    plot.rect(x0+dx-2, 72, x0+dx+3, 525, INK)
    return plot.png()


def media(bundle):
    return {"word/media/"+FILES[0]: section(bundle), "word/media/"+FILES[1]: limits(bundle)}


def drawing(index, caption):
    """Word inline pictures, 6.33 inches wide. No external link or floating anchor."""
    cx = 5791200
    cy = round(cx * (560, 540)[index-1] / WIDTH)
    name = FILES[index-1]
    size = f'cx="{cx}" cy="{cy}"'
    return (
        '<w:p><w:pPr><w:keepNext/><w:spacing w:before="40" w:after="30" w:line="240" w:lineRule="auto"/>'
        '<w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
        '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent {size}/><wp:docPr id="{index}" name="{name}" descr="{escape(caption)}"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{index}" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="rId{index+3}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {size}/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
