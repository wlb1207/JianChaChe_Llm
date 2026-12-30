"""Bounded PDF predictor reversal and Chinese font decoding, independent of a renderer."""
from __future__ import annotations

import re


def undo_predictor(header, data):
    def integer(name, fallback):
        m = re.search(rb"/" + name + rb"\s+(\d+)\b", header)
        return int(m[1]) if m else fallback

    predictor = integer(b"Predictor", 1)
    if predictor == 1:
        return data
    colors = integer(b"Colors", 1)
    bits = integer(b"BitsPerComponent", 8)
    columns = integer(b"Columns", 1)
    if not 1 <= colors <= 32 or bits not in (1, 2, 4, 8, 16) or columns < 1:
        raise ValueError("Invalid PDF predictor geometry")
    width = (colors * columns * bits + 7) // 8
    bpp = (colors * bits + 7) // 8
    if not 1 <= width <= min(len(data), 4*1024**2):
        raise ValueError("Invalid PDF predictor row size")
    if predictor == 2 and bits == 8 and len(data) % width == 0:
        out = bytearray(data)
        for pos in range(0, len(data), width):
            for i in range(pos+bpp, pos+width):
                out[i] = (out[i] + out[i-bpp]) & 255
        return bytes(out)
    if not 10 <= predictor <= 15 or len(data) % (width+1):
        raise ValueError("Unsupported or truncated PDF predictor")
    out = bytearray()
    previous = bytearray(width)
    for start in range(0, len(data), width+1):
        kind = data[start]
        if kind > 4:
            raise ValueError("Invalid PNG row filter")
        row = bytearray(data[start+1:start+1+width])
        if kind:
            for i in range(width):
                a = row[i-bpp] if i >= bpp else 0
                b = previous[i]
                c = previous[i-bpp] if i >= bpp else 0
                if kind == 4:
                    p = a+b-c
                    x, y, z = abs(p-a), abs(p-b), abs(p-c)
                    delta = a if x <= y and x <= z else b if y <= z else c
                else:
                    delta = a if kind == 1 else b if kind == 2 else (a+b)//2
                row[i] = (row[i]+delta) & 255
        out.extend(row)
        previous = row
    return bytes(out)


class _CMap(dict):
    """Cache the code widths once per font, even with a separate Tj per glyph."""

    def finish(self):
        self.widths = tuple(sorted({len(k) for k in self}, reverse=True))
        return self


def cmap(data):
    """Map source byte strings, including variable-length CIDs and range arrays."""
    if len(data) > 4*1024**2:
        raise ValueError("Oversized ToUnicode CMap")
    result = _CMap()
    data = re.sub(rb"%[^\r\n]*", b"", data)
    for block in re.finditer(rb"beginbf(char|range)\b(.*?)endbf\1", data, re.S):
        tokens = iter(re.findall(rb"<[A-Fa-f0-9\s]+>|\[|\]", block[2]))
        for token in tokens:
            start = bytes.fromhex(token[1:-1].decode())
            if not 1 <= len(start) <= 4:
                raise ValueError("Invalid source code in CMap")
            lower = int.from_bytes(start)
            upper = (int(next(tokens, b"")[1:-1], 16) if block[1] == b"range" else lower)
            if upper < lower or upper - lower + len(result) >= 65536:
                raise ValueError("Invalid ToUnicode range")
            value = next(tokens, b"")
            array = value == b"["
            for code in range(lower, upper + 1):
                raw = next(tokens, b"") if array else value
                if not raw.startswith(b"<") or len(raw) > 258:
                    raise ValueError("Invalid ToUnicode destination")
                symbol = bytes.fromhex(raw[1:-1].decode())
                if not array and code != lower:
                    symbol = (int.from_bytes(symbol) + code-lower).to_bytes(len(symbol))
                result[code.to_bytes(len(start))] = symbol.decode("utf-16-be", errors="replace").lstrip("\ufeff")
            if array and next(tokens, b"") != b"]":
                raise ValueError("Inconsistent ToUnicode array")
    return result.finish()


def decode_text(data, mapping=None, encoding=b""):
    if data.startswith((b"\xfe\xff", b"\xff\xfe")):
        return data.decode("utf-16", errors="replace")
    if mapping:
        lengths = mapping.widths if isinstance(mapping, _CMap) else sorted({len(k) for k in mapping}, reverse=True)
        result = []
        pos = 0
        while pos < len(data):
            for length in lengths:
                key = data[pos:pos+length]
                if key in mapping:
                    result.append(mapping[key])
                    pos += len(key)
                    break
            else:
                result.append(chr(data[pos]) if 32 <= data[pos] < 127 else "\ufffd")
                pos += 1
        return "".join(result)
    if encoding.startswith((b"/UniGB", b"/Identity-")) or b"\0" in data:
        codec = "utf-16-le" if data[1::2].count(0) > data[::2].count(0) else "utf-16-be"
        return data.decode(codec, errors="replace")
    for codec in ("utf8", "gb18030", "latin-1"):
        try:
            return data.decode(codec)
        except UnicodeDecodeError:
            continue
