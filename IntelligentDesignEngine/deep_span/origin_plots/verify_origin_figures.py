"""Offline integrity checks. No Origin, network, or solver is started."""
import argparse
import ctypes as ct
import io
import json
import struct
import zipfile
import zlib

import numpy as np

from .data_prep import (ARCHIVE, LIMIT, DOCS, MASTER, OUT, REV, SHA, STEMS, csv_bytes, digest,
                        prepare, require)
from .origin_com import AMBER, CORAL, INK, NAVY, SAGE

EVIDENCE = DOCS / "deep_span_step3_origin_evidence.json"
REPORT = DOCS / "deep_span_step3_origin_report.md"


def pixels(path, w, h):
    """Read-only GDI+ decoding into a BGRA buffer. No rendering or image writing."""
    class Startup(ct.Structure):
        _fields_ = [("version", ct.c_uint), ("callback", ct.c_void_p),
                    ("thread", ct.c_int), ("codecs", ct.c_int)]

    class BitmapData(ct.Structure):
        _fields_ = [("width", ct.c_uint), ("height", ct.c_uint), ("stride", ct.c_int),
                    ("fmt", ct.c_int), ("data", ct.c_void_p), ("reserved", ct.c_size_t)]

    lib = ct.WinDLL("gdiplus")
    token, bitmap = ct.c_size_t(), ct.c_void_p()
    require(not lib.GdiplusStartup(ct.byref(token), ct.byref(Startup(1)), None), "GDI+")
    try:
        require(not lib.GdipCreateBitmapFromFile(str(path), ct.byref(bitmap)), "PNG decode")
        buf = BitmapData()
        rect = (ct.c_int*4)(0, 0, w, h)
        require(not lib.GdipBitmapLockBits(bitmap, rect, 1, 0x26200A, ct.byref(buf)), "PNG read")
        try:
            require(buf.stride == 4*w, "pixel stride")
            return np.frombuffer(ct.string_at(buf.data, h*buf.stride), dtype="<u4").reshape(h, w)
        finally:
            lib.GdipBitmapUnlockBits(bitmap, ct.byref(buf))
    finally:
        if bitmap:
            lib.GdipDisposeImage(bitmap)
        lib.GdiplusShutdown(token)


def packed(color):
    r, g, b = color
    return 0xff000000 | r << 16 | g << 8 | b


# Independent page-coordinate landmarks (1/200 inch) for the publication layout.
BOXES = [
    [(123, 43, 232, 92), (1038, 51, 183, 107)],
    [(385, 211, 188, 148), (805, 46, 434, 46)],
    [(123, 44, 214, 102), (781, 263, 171, 93), (1023, 42, 198, 66)],
    [(403, 48, 180, 166), (1013, 50, 211, 80)],
    [(140, 50, 186, 110), (753, 40, 379, 64)],
    [(419, 50, 172, 104), (757, 49, 479, 80)],
]


def check_clearance(path, n):
    """Check the unoccluded native render, including a 9-pixel guard on every side."""
    bare = pixels(path, 3840, 1920)
    counts = [int(np.count_nonzero(bare[3*y-9:3*(y+h)+9, 3*x-9:3*(x+w)+9] != 0xffffffff))
              for x, y, w, h in BOXES[n-1]]
    require(not any(counts), f"Fig{n} occupied legend areas {counts}")
    return counts


def layout_checks(stem, image):
    n = STEMS.index(stem)+1
    stats = {}

    def region(x0, y0, x1, y1):
        return image[3*y0:3*y1, 3*x0:3*x1]

    axes = [(107, 748), (108, 747), (108, 763), (108, 754), (120, 739), (100, 742)]
    bounds = []
    for x in axes[n-1]:
        spine = region(x-1, 27, x+1, 469)
        rows = np.flatnonzero((spine == packed(INK)).sum(axis=1) >= 4)+81
        require(len(rows) > (1030 if n == 3 and x == 763 else 1260), stem+" Y spine")
        # The green zero marker in Fig3b covers the origin. Measure the baseline beside it.
        base = region(x+13, 461, x+90, 467)
        end = np.flatnonzero((base == packed(INK)).sum(axis=1) > 85)+1383
        require(len(end) and abs(rows[0]-91) <= 1 and abs(end[-1]-1396) <= 1, stem+" alignment")
        bounds.append([int(rows[0]), int(end[-1])])
    require(all(abs(a-b) <= 1 for a, b in zip(*bounds)), stem+" frame alignment")
    stats["frame_y_px"] = bounds
    for x, y, w, h in BOXES[n-1]:
        for edge in (y, y+h):
            strip = region(x+4, edge-2, x+w-4, edge+2)
            require((strip == packed(INK)).all(axis=1).any(), stem+" horizontal legend border")
        for edge in (x, x+w):
            strip = region(edge-2, y+4, edge+2, y+h-4)
            require((strip == packed(INK)).all(axis=0).any(), stem+" vertical legend border")
        inner = region(x+3, y+3, x+w-3, y+h-3)
        require(.6 < (inner == 0xffffffff).mean() < .98, stem+" legend content")
    stats["boxed_legends"] = len(BOXES[n-1])
    for left in (0, 640):
        require((region(left, 580, left+640, 627) == packed(INK)).sum() > 800, stem+" caption")
    if n in (1, 5):
        titles = [(14, 50), (590, 634)] if n == 1 else [(630, 668), (1230, 1271)]
        for x0, x1 in titles:
            title = region(x0, 45, x1, 454)
            require(np.count_nonzero(title == packed(INK)) > 500 and
                    not np.isin(title, [packed(NAVY), packed(CORAL)]).any(), stem+" axis title")
        stats["neutral_y_titles"] = 2
    if n == 1:
        row = region(106, 440, 538, 441)[0]
        edges = np.flatnonzero(np.diff(row == packed(NAVY)))
        require(len(edges) == 12 and min(edges[1::2]-edges[::2]) > 145, "six navy stress bars")
        require(np.count_nonzero(region(106, 144, 538, 151) == packed(CORAL)) > 1000,
                "235 MPa threshold")
        stats["navy_bars"] = 6
    if n == 4:
        yy, xx = np.nonzero(region(108, 220, 601, 464) == packed(SAGE))
        require(len(xx) > 500 and np.all(abs(xx+324-3*383) < 55) and
                np.all(abs(yy+660-3*430) < 60), "unexpected stiffness marker")
        stats["stiffness_symbol_bounds_px"] = [int(xx.min()+324), int(yy.min()+660),
                                              int(xx.max()+324), int(yy.max()+660)]
    samples = {2: (417, 302, AMBER), 3: (812, 282, AMBER),
               4: (1044, 108, NAVY), 5: (782, 86, AMBER)}
    if n in samples:
        x, y, color = samples[n]
        wings = [int(np.count_nonzero(region(x+offset-4, y-4, x+offset+4, y+4) == packed(color)))
                 for offset in (-15, 15)]
        require(min(wings) > 125 and min(wings) >= .90*max(wings), stem+" legend dash symmetry")
        stats["legend_stroke_pixels"] = wings
    return stats


def png_stats(path):
    raw = path.read_bytes()
    require(raw[:8] == b"\x89PNG\r\n\x1a\n", "PNG signature")
    i, res, dims = 8, None, None
    while i < len(raw):
        n, key = struct.unpack_from(">I4s", raw, i)
        end = i+8+n
        require(end+4 <= len(raw) and zlib.crc32(raw[i+4:end]) ==
                struct.unpack_from(">I", raw, end)[0], "PNG CRC")
        if key == b"IHDR":
            dims = struct.unpack_from(">II", raw, i+8)
        if key == b"pHYs":
            res = struct.unpack_from(">IIB", raw, i+8)
        i = end+4
        if key == b"IEND":
            break
    require(i == len(raw) and key == b"IEND" and dims == (3840, 1920), "PNG dimensions")
    require(res == (23622, 23622, 1), "PNG DPI")
    image = pixels(path, *dims)
    ink = image != 0xffffffff
    y, x = (np.flatnonzero(ink.any(axis=axis)) for axis in (1, 0))
    require(len(x) > 2750 and len(y) > 1350, "blank or partial PNG")
    margins = list(map(int, (x[0], y[0], dims[0]-1-x[-1], dims[1]-1-y[-1])))
    require(min(margins) >= 8, f"clipped margins {margins}")
    def count(c):
        return int(np.count_nonzero(image == packed(c)))
    navy, coral = count(NAVY), count(CORAL)
    require(min(navy, coral) > 1500, "missing Scheme 2 colors")
    return dict(width=dims[0], height=dims[1], dpi=600, ppm=res[0], navy=navy, coral=coral,
                white_margins_ltrb=margins, nonwhite=int(ink.sum()), layout=layout_checks(path.stem, image))


def emf_stats(raw):
    require(raw[40:44] == b" EMF" and struct.unpack_from("<I", raw)[0] == 1, "EMF header")
    size, records = struct.unpack_from("<II", raw, 48)
    require(size == len(raw) and records > 200, "EMF length")
    i = count = vectors = 0
    fonts, words = set(), []
    while i < size:
        kind, n = struct.unpack_from("<II", raw, i)
        require(n >= 8 and n % 4 == 0 and i+n <= size, "EMF record")
        if kind == 82:
            fonts.add(raw[i+40:i+104].decode("utf-16-le").split("\0")[0])
        elif kind == 84:
            length, offset = struct.unpack_from("<II", raw, i+44)
            words.append(raw[i+offset:i+offset+length*2].decode("utf-16-le"))
        elif kind in (54, 59, 62, 85, 86, 87, 88, 89):
            vectors += 1
        count += 1
        i += n
    require(kind == 14 and count == records and vectors > 100, "EMF vectors")
    require("Times New Roman" in fonts and fonts.intersection({"SimSun", "宋体"}), "EMF fonts")
    chars = "".join(words)
    require(sum("\u4e00" <= c <= "\u9fff" for c in chars) > 15 and
            not set("□�").intersection(chars), "EMF Chinese")
    return dict(fonts=sorted(fonts), vectors=vectors, records=count)


def opju(raw):
    if raw.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            require(z.namelist() and z.testzip() is None, "OPJU ZIP")
        return "zip"
    require(len(raw) > 20000 and raw.startswith(b"CPYUA 4.") and
            b"PrvwOPJU" in raw[:512], "OPJU binary")
    return "CPYUA"


def inventory(directory, tables):
    paths = [directory / MASTER]
    for stem in STEMS:
        paths.extend(directory / (stem+"."+ext) for ext in ("opju", "png", "emf"))
    for name, table in tables.items():
        f = directory / "csv" / (name+".csv")
        require(f.read_bytes() == csv_bytes(table), f"table mismatch {name}")
        paths.append(f)
    output = {}
    for path in paths:
        raw = path.read_bytes()
        item = dict(bytes=len(raw), sha256=digest(raw))
        if path.suffix == ".png":
            item.update(png_stats(path))
        if path.suffix == ".opju":
            item["format"] = opju(raw)
        if path.suffix == ".emf":
            item.update(emf_stats(raw))
        output[path.relative_to(directory).as_posix()] = item
    return output


def seal(data):
    return digest(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                             allow_nan=False).encode())


def expected_plots(tables):
    """Independently reconstruct numeric worksheet columns, including SEM and insets."""
    result = {}
    for i in range(1, 7):
        columns = []
        col = 1
        key = f"Fig{i}"
        a, b = tables[key+"a"][1:], tables[key+"b"][1:]

        def add(label, points):
            nonlocal col
            rows = [list(map(float, r)) for r in points]
            columns.append((label, col, rows))
            col += len(rows[0])

        def grouped(label, groups):
            def pairs():
                for j, row in enumerate(groups):
                    count = len(row)
                    center = (j+.5)*(count+1)
                    for k, v in enumerate(row):
                        yield center+(k-(count-1)/2)*{2: 1.22, 3: 1.10, 4: 1.04}[count], v
            add(label, pairs())

        if i == 1:
            add("Peak MPa", enumerate((r[1] for r in a), 1))
            add("Limit MPa", [(.5, LIMIT), (6.5, LIMIT)])
            add("Cantilever ratio", enumerate((r[2] for r in a), 1))
            grouped("Fatigue factor", [r for r in list(zip(*b))[1:4]])
            add("Fatigue threshold", [(0, 1), (9, 1)])
        elif i == 2:
            for j in range(4, 0, -1):
                add(tables["Fig2a"][0][j], ((r[0], r[j], r[4+j]) for r in a))
            grouped("Bridge HV96", (r[1:] for r in b))
        elif i == 3:
            grouped("Stage HV36", (r[1:4] for r in a))
            for j, label in ((3, "Failures"), (1, "Active"), (2, "Core")):
                add(label, ((r[0], r[j]) for r in b))
            add("Archive p", [(-.2, ARCHIVE), (2.2, ARCHIVE)])
            add("Polluted rule", tables["Fig3c"][1:])
        elif i == 4:
            add("B04 locked", (r[:2] for r in a))
            for pick in ("stiff", "economy", "wheel", "light"):
                add(pick if pick == "stiff" else pick+" zoom", (r[:2] for r in a if r[2] == pick))
            for case in ("B04", "B05"):
                add(case, (r[1:3] for r in b if r[0] == case))
        elif i == 5:
            add("Identity", [(0, 0), (350, 350)])
            for status in ("PASS", "FAIL"):
                add(status, (r[1:3] for r in a if r[3] == status))
            add("Zoom identity", [(110, 110), (140, 140)])
            add("Zoom anchors", (r[1:3] for r in a if 110 < r[1] < 140))
            for j in range(1, 5):
                add(tables["Fig5b"][0][j], ((r[0], r[j]) for r in b))
        else:
            grouped("B02 before after", list(zip(*a))[1:])
            add("Ratio limit", [(0, 1), (12, 1)])
            grouped("Blind bridge ratios", (r[1:5] for r in b))
            add("Safety threshold", [(0, 1), (15, 1)])
        result[key] = digest(json.dumps(columns, allow_nan=False).encode())
    return result


def verify():
    evidence = json.loads(EVIDENCE.read_bytes())
    claimed = evidence.pop("sha256")
    require(claimed == seal(evidence), "evidence seal")
    tables, summary = prepare()
    require(evidence["inputs"] == SHA and evidence["revision"] == REV, "provenance")
    require(evidence["numbers"] == summary, "numeric evidence")
    require(evidence["artifacts"] == inventory(OUT, tables), "artifact digest or metadata")
    require(evidence["report"] == digest(REPORT.read_bytes()), "report")
    require(evidence["origin"]["remaining"] == [] and evidence["origin"]["pywin32"] == "312",
            "Origin session")
    expected = expected_plots(tables)
    for i, stem in enumerate(STEMS, 1):
        record = evidence["reopened"][stem+".opju"][f"Fig{i}"]
        require(record["pixel_difference"] == 0 and record["boxes"] == [list(b) for b in BOXES[i-1]]
                and evidence["legend_guard_nonwhite_pixels"][f"Fig{i}"] == [0]*len(BOXES[i-1]),
                stem+" reopen or clearance")
        require(record["plotted_sha256"] == expected[f"Fig{i}"], "numeric plot mismatch "+stem)
        require(record == evidence["reopened"][MASTER][f"Fig{i}"] and
                record["plots"] == [[2, 1, 2], [2, 2, 2, 2, 1], [1, 3, 2], [2, 3, 2],
                                    [3, 2, 2, 2], [2, 2]][i-1], "Origin readback")
    return dict(status="PASS", sha256=claimed, projects=7, png=6, emf=6, csv=len(tables),
                zero_diff_reopens=12, clear_legends=sum(map(len, BOXES)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps(verify()))
