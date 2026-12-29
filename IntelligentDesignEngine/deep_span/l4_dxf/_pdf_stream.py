"""Bounded reader for painted PDF paths. No renderer, file actions or OCR.

This deliberately handles a subset of the PDF graphics language. Unreadable
content is a review condition, never evidence for a raster-only classification.
Coordinates are returned in displayed page points with a lower-left origin.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import math
import re
import zlib

_MAX_EXPANDED = 32 * 1024 * 1024
_HEADER = re.compile(rb"(?<!\d)(\d+)\s+(\d+)\s+obj\b")
_OBJECT_END = re.compile(rb"\bstream(?:\r\n|\n|\r)|\bendobj\b")
_INLINE_END = re.compile(rb"\sEI(?=\s|$)")
_NUMBER = rb"[-+]?(?:\d+\.?\d*|\.\d+)"
_TOKEN = re.compile(
    rb"%[^\r\n]*|<<|>>|<[\da-fA-F\s]*>|\(|\[|\]|/[^()\s<>\[\]{}%/]+|[^()\s<>\[\]{}%/]+|[^\s]"
)
_IDENTITY = (1., 0., 0., 1., 0., 0.)


def _attr(header, name):
    match = re.search(rb"/" + name + rb"\b\s*(\[[^\]]*\]|\d+\s+\d+\s+R\b|/[\w.+-]+|" +
                      _NUMBER + rb")", header)
    return match[1] if match else b""


def _refs(value):
    return [int(i) for i in re.findall(rb"(\d+)\s+\d+\s+R\b", value)]


def _objects(data):
    """Skip binary streams when scanning indirect objects, including image data."""
    pos, objects = 0, {}
    while match := _HEADER.search(data, pos):
        start = match.end()
        end = _OBJECT_END.search(data, start, start + 1024 * 1024)
        if not end or len(objects) > 50000:
            raise ValueError("Malformed or excessively complex PDF object")
        header = data[start:end.start()]
        pos = end.end()
        stream = b""
        if end[0] != b"endobj":
            length = _attr(header, b"Length")
            stop = pos + int(length) if length.isdigit() else data.find(b"endstream", pos)
            if stop < pos or stop > len(data):
                raise ValueError("Invalid PDF stream length")
            stream = data[pos:stop]
            pos = data.find(b"endobj", stop)
            if pos < 0:
                raise ValueError("Truncated PDF object")
            pos += 6
        objects[int(match[1])] = header, stream
    return objects


def _decode(obj, remaining):
    header, data = obj
    for codec in re.findall(rb"/(\w+)", _attr(header, b"Filter")):
        if codec in (b"FlateDecode", b"Fl"):
            decoder = zlib.decompressobj()
            data = decoder.decompress(data, remaining + 1)
            if not decoder.eof:
                raise ValueError("Truncated or oversized compressed PDF content")
        elif codec in (b"ASCII85Decode", b"A85"):
            data = base64.a85decode(data.strip(), adobe=True)
        elif codec in (b"ASCIIHexDecode", b"AHx"):
            data = bytes.fromhex(data.strip().rstrip(b">").decode("ascii"))
        else:
            raise ValueError("Unsupported PDF content filter")
        if len(data) > remaining:
            raise ValueError("PDF decompression limit")
    if len(data) > remaining:
        raise ValueError("PDF content limit")
    return data


def _tokens(data):
    pos = 0
    while match := _TOKEN.search(data, pos):
        value, pos = match[0], match.end()
        if value.startswith(b"%"):
            continue
        if value == b"BI":  # Inline images can contain arbitrary operator-like bytes.
            end = _INLINE_END.search(data, pos)
            if not end:
                raise ValueError("Truncated inline image")
            pos = end.end()
        elif value == b"(":
            start, level = pos, 1
            while pos < len(data) and level:
                char = data[pos:pos + 1]
                if char == b"\\":
                    pos += 1
                else:
                    level += (char == b"(") - (char == b")")
                pos += 1
            if level:
                raise ValueError("Unterminated PDF text")
            raw = re.sub(rb"\\([0-7]{1,3}|.)", lambda m: bytes([int(m[1], 8) % 256])
                         if m[1][0] in b"01234567" else m[1], data[start:pos - 1], flags=re.S)
            value = _text(raw)
        elif value.startswith(b"<") and value != b"<<":
            hex_string = b"".join(value[1:-1].split())
            value = _text(bytes.fromhex((hex_string + b"0" * (len(hex_string) % 2)).decode()))
        elif re.fullmatch(_NUMBER, value):
            value = float(value)
            if not math.isfinite(value):
                raise ValueError("Non-finite drawing coordinate")
        yield value


def _text(data):
    encoding = ("utf-16" if data.startswith((b"\xfe\xff", b"\xff\xfe"))
                else "utf-16-be" if b"\0" in data else "latin-1")
    return data.decode(encoding, errors="replace")


def _point(matrix, x, y):
    a, b, c, d, e, f = matrix
    result = a*x + c*y + e, b*x + d*y + f
    if not all(math.isfinite(t) and abs(t) < 1.e10 for t in result):
        raise ValueError("Invalid transformed coordinates")
    return result


def _compose(parent, local):
    a, b, c, d, x, y = local
    u, v, w, z, _, _ = parent
    return (u*a + w*b, v*a + z*b, u*c + w*d, v*c + z*d, *_point(parent, x, y))


@dataclass
class Page:
    width: float
    height: float
    paths: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    image: bool = False
    incomplete: bool = False
    remaining: int = _MAX_EXPANDED
    tokens_left: int = 750000

    def paint(self, data, matrix, objects, resources, depth=0):
        if depth > 8 or self.remaining < 0:
            raise ValueError("PDF nesting limit")
        args, stack, paths, current = [], [], [], []
        for token in _tokens(data):
            self.tokens_left -= 1
            if (self.tokens_left < 0 or len(stack) > 1024 or len(self.texts) > 30000 or
                    len(self.paths) + len(paths) > 20000 or len(current) > 10000 or len(args) > 8192):
                raise ValueError("PDF geometry limit")
            if isinstance(token, (str, float)) or token.startswith(b"/") or token in (b"[", b"]"):
                args.append(token)
                continue
            if token == b"q":
                stack.append(matrix)
            elif token == b"Q":
                matrix = stack.pop()
            elif token == b"cm":
                matrix = _compose(matrix, args[-6:])
            elif token in (b"m", b"re"):
                if current:
                    paths.append(current)
                if token == b"re":
                    x, y, w, h = args[-4:]
                    current = [_point(matrix, i, j) for i, j in
                               ((x, y), (x+w, y), (x+w, y+h), (x, y+h), (x, y))]
                else:
                    current = [_point(matrix, *args[-2:])]
            elif token == b"l":
                current.append(_point(matrix, *args[-2:]))
            elif token in (b"c", b"v", b"y") and current:
                start = current[-1]
                pts = [_point(matrix, *args[i:i+2]) for i in range(0, len(args), 2)]
                if token == b"v":
                    pts.insert(0, start)
                elif token == b"y":
                    pts.append(pts[-1])
                a, b, end = pts
                for i in range(1, 13):
                    t = i / 12
                    current.append(tuple((1-t)**3*p + 3*t*(1-t)**2*q + 3*t*t*(1-t)*r + t**3*s
                                         for p, q, r, s in zip(start, a, b, end)))
            elif token == b"h" and current:
                current.append(current[0])
            elif token in (b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"n"):
                if current:
                    paths.append(current)
                if token != b"n":
                    for path in paths:
                        if len(path) < 2:
                            continue
                        closed = (token != b"S" and (token != b"s" or path is current)
                                  or math.dist(path[0], path[-1]) < 1e-5)
                        self.paths.append((path, closed))
                paths, current = [], []
            elif token in (b"Tj", b"TJ", b"'", b'"'):
                self.texts.append("".join(x for x in args if isinstance(x, str)))
            elif token in (b"W", b"W*"):
                # Non-trivial clipping is outside the supported graphics subset.
                clip = current if len(current) == 5 and not paths else ()
                if not clip or set(clip) != {(0, 0), (self.width, 0), (self.width, self.height), (0, self.height)}:
                    self.incomplete = True
            elif token == b"BI":
                self.image = True
            elif token == b"Do":
                refs = _refs(_attr(resources, re.escape(args[-1][1:])))
                obj = objects[refs[0]]
                kind = _attr(obj[0], b"Subtype")
                if kind == b"/Image":
                    self.image = True
                elif kind == b"/Form":
                    form = tuple(map(float, re.findall(_NUMBER, _attr(obj[0], b"Matrix"))))
                    content = _decode(obj, self.remaining)
                    self.remaining -= len(content)
                    self.paint(content, _compose(matrix, form or _IDENTITY), objects,
                               _resources(obj[0], objects) or resources, depth + 1)
                else:
                    self.incomplete = True
            args = []
        if stack or paths or current:
            self.incomplete = True


def _resources(header, objects):
    if b"/Resources" not in header:
        return b""
    for key in (b"Resources", b"XObject"):
        refs = _refs(_attr(header, key))
        if refs:
            header = objects[refs[0]][0]
    return header


def read_page(data: bytes, index: int) -> Page:
    if not data.lstrip().startswith(b"%PDF-") or re.search(rb"/Encrypt\b", data):
        raise ValueError("Expected an unencrypted PDF")
    objects = _objects(data)
    remaining = _MAX_EXPANDED
    for header, stream in list(objects.values()):
        if _attr(header, b"Type") != b"/ObjStm":
            continue
        content = _decode((header, stream), remaining)
        remaining -= len(content)
        offset = int(_attr(header, b"First"))
        if offset > min(1024*1024, len(content)) or offset < 0:
            raise ValueError("Invalid compressed object directory")
        values = list(map(int, content[:offset].split()))
        if len(values) != int(_attr(header, b"N")) * 2 or len(values) > 100000:
            raise ValueError("Invalid PDF object stream")
        for i in range(0, len(values), 2):
            stop = offset + values[i+3] if i+3 < len(values) else len(content)
            if (not offset <= offset + values[i+1] <= stop <= len(content) or len(objects) >= 50000):
                raise ValueError("Invalid PDF compressed object bounds")
            objects[values[i]] = content[offset + values[i+1]:stop], b""

    def resolve(value):
        refs = _refs(value)
        return objects[refs[0]][0] if refs and not value.startswith(b"[") else value

    pages, visited = [], set()

    def visit(number, inherited, depth=0):
        if number in visited or depth > 64:
            raise ValueError("Invalid PDF page tree")
        visited.add(number)
        header = objects[number][0]
        props = dict(inherited)
        for key in (b"MediaBox", b"CropBox", b"Rotate", b"UserUnit"):
            if value := _attr(header, key):
                props[key] = resolve(value)
        if b"/Resources" in header:
            props[b"Resources"] = _resources(header, objects)
        if _attr(header, b"Type") == b"/Page":
            pages.append((header, props))
        else:
            for child in _refs(resolve(_attr(header, b"Kids"))):
                visit(child, props, depth + 1)

    roots = [_attr(h, b"Pages") for h, _ in objects.values() if _attr(h, b"Type") == b"/Catalog"]
    if roots:
        visit(_refs(roots[-1])[0], {})
    else:
        for number, (header, _) in objects.items():
            if _attr(header, b"Type") == b"/Page":
                visit(number, {})
    if type(index) is not int or not 0 <= index < len(pages):
        raise ValueError("page_index must identify an existing page (zero-based)")
    header, props = pages[index]
    box = props.get(b"CropBox", props.get(b"MediaBox", b""))
    left, bottom, right, top = map(float, re.findall(_NUMBER, box))
    scale = float(props.get(b"UserUnit", 1))
    width, height = (right - left) * scale, (top - bottom) * scale
    rotation = int(props.get(b"Rotate", 0)) % 360
    if not (0 < scale <= 75000 and 0 < width < 1.e10 and 0 < height < 1.e10 and rotation % 90 == 0):
        raise ValueError("Invalid PDF page bounds")
    rotate = {0: _IDENTITY, 90: (0, -1, 1, 0, 0, width), 180: (-1, 0, 0, -1, width, height),
              270: (0, 1, -1, 0, height, 0)}[rotation]
    matrix = _compose(rotate, (scale, 0, 0, scale, -left*scale, -bottom*scale))
    page = Page(height, width) if rotation % 180 else Page(width, height)
    try:
        refs = _refs(_attr(header, b"Contents"))
        if len(refs) == 1 and objects[refs[0]][0].strip().startswith(b"["):
            refs = _refs(objects[refs[0]][0])
        chunks = []
        page.remaining = remaining
        for ref in refs:
            chunk = _decode(objects[ref], page.remaining)
            page.remaining -= len(chunk)
            chunks.append(chunk)
        page.paint(b"\n".join(chunks), matrix, objects, props.get(b"Resources", b""))
    except (ValueError, TypeError, IndexError, KeyError, zlib.error, OverflowError):
        page.incomplete = True
    return page
