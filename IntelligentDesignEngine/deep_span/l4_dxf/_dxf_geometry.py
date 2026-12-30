"""Planar block instances and bounded curve sampling. All transforms act in mm."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
import importlib
import math

from .dxf_parser import (DxfParseError, _get_layer, _get_tag, _parse_float,
                         _parse_int, _validate_2d_extrusion)


@dataclass(frozen=True)
class Transform:
    a: float = 1.
    b: float = 0.
    c: float = 0.
    d: float = 1.
    tx: float = 0.
    ty: float = 0.

    def __call__(self, point):
        x, y = point
        p = (self.a * x + self.c * y + self.tx, self.b * x + self.d * y + self.ty)
        if not all(map(math.isfinite, p)):
            raise DxfParseError("Non-finite point in block instance")
        return p

    def compose(self, other):
        return Transform(self.a * other.a + self.c * other.b, self.b * other.a + self.d * other.b,
                         self.a * other.c + self.c * other.d, self.b * other.c + self.d * other.d,
                         *self((other.tx, other.ty)))

    @property
    def stretch(self):
        # Largest singular value. Handles rotated, mirrored and nested nonuniform scales.
        a, b, c, d = self.a, self.b, self.c, self.d
        return (math.hypot(a + d, c - b) + math.hypot(a - d, c + b)) / 2


def _number(tags, code, default=None):
    return _parse_float(_get_tag(tags, code, default), f"group {code}")


def expand_instances(entities, definitions, scale, counts, warnings, hidden=frozenset()):
    blocks = {}
    external = set()
    current = None
    for kind, tags in definitions:
        if kind == "BLOCK":
            name = _get_tag(tags, 2).casefold()
            if not name or name in blocks or current is not None:
                raise DxfParseError("Duplicate or nested BLOCK definition")
            if _parse_int(_get_tag(tags, 70, "0"), "BLOCK flags") & 12:
                external.add(name)
            current = []
            blocks[name] = ((_number(tags, 10, "0") * scale, _number(tags, 20, "0") * scale), current)
        elif kind == "ENDBLK":
            current = None
        elif current is not None:
            current.append((kind, tags))
    if current is not None:
        raise DxfParseError("BLOCK missing ENDBLK")

    output, work = [], 0

    def visit(items, transform, parent, stack):
        nonlocal work
        for kind, tags in items:
            work += 1
            if work > 100000:
                raise DxfParseError("Too many expanded DXF entities")
            layer = _get_layer(tags)
            if layer == "0" and parent != "0":
                layer = parent
                tags = [(8, parent)] + [t for t in tags if t[0] != 8]
            if (layer.casefold() in hidden or _get_tag(tags, 67, "0") == "1"
                    or _get_tag(tags, 60, "0") == "1"):
                continue
            if kind != "INSERT":
                output.append((kind, tags, transform))
                continue
            counts[kind] = counts.get(kind, 0) + 1
            _validate_2d_extrusion(tags, kind)
            name = _get_tag(tags, 2).casefold()
            if name in stack or len(stack) >= 24:
                raise DxfParseError(f"Cyclic or deeply nested INSERT {name}")
            if name not in blocks or name in external:
                raise DxfParseError(f"Unresolved INSERT {name} (external references are not loaded)")
            (x0, y0), children = blocks[name]
            angle = math.radians(_number(tags, 50, "0"))
            co, si = math.cos(angle), math.sin(angle)
            sx, sy = _number(tags, 41, "1"), _number(tags, 42, "1")
            if sx == 0 or sy == 0:
                raise DxfParseError("Zero INSERT scale")
            x, y = _number(tags, 10) * scale, _number(tags, 20) * scale
            cols, rows = (_parse_int(_get_tag(tags, k, "1"), "INSERT array") for k in (70, 71))
            if min(cols, rows) < 1 or rows * cols > 10000:
                raise DxfParseError("Invalid INSERT array size")
            dx, dy = _number(tags, 44, "0") * scale, _number(tags, 45, "0") * scale
            for j in range(rows):
                for i in range(cols):
                    # Array spacings are rotated but independent of the block scale.
                    u, v = i * dx - sx * x0, j * dy - sy * y0
                    local = Transform(co * sx, si * sx, -si * sy, co * sy,
                                      x + co * u - si * v, y + si * u + co * v)
                    placed = transform.compose(local)
                    if not 1e-12 <= placed.stretch <= 1e9:
                        raise DxfParseError("Out-of-range INSERT transform")
                    visit(children, placed, layer, stack + (name,))

    visit(entities, Transform(), "0", ())
    if counts.get("INSERT"):
        warnings.append(f"Expanded {counts['INSERT']} INSERT references from local BLOCK definitions")
    return output


def binary_tags(data):
    """Use the optional low-level reader only. Never follow XREFs or open a drawing app."""
    try:
        tagger = importlib.import_module("ezdxf.lldxf.tagger")
    except (ImportError, OSError, RuntimeError) as exc:
        raise DxfParseError("Binary DXF requires ezdxf or an export as text DXF") from exc
    tags = []
    try:
        for tag in tagger.binary_tags_loader(data, errors="strict"):
            if len(tags) >= 1000000:
                raise DxfParseError("Binary DXF exceeds tag budget")
            if tag.code != 999:
                value = tag.value
                tags.append((tag.code, value.hex() if isinstance(value, bytes) else str(value).strip()))
    except DxfParseError:
        raise
    except Exception as exc:
        raise DxfParseError("Binary DXF is malformed or unsupported") from exc
    if not tags or tags[-1] != (0, "EOF"):
        raise DxfParseError("Binary DXF is truncated")
    return tags


@lru_cache(maxsize=1)
def _optional_math():
    try:
        return importlib.import_module("ezdxf.math")
    except (ImportError, OSError, RuntimeError):
        return None


def _sample(point, breaks, tol):
    """Bisect each nonempty knot span using quarter points as well as midpoints."""
    out = [point(breaks[0])]

    def segment(a, p, b, q, depth):
        if len(out) > 8192 or depth > 19:
            raise DxfParseError("Curve exceeds sampling budget at requested tolerance")
        m = (a + b) / 2
        mid = point(m)
        x, y = p
        dx, dy = q[0] - x, q[1] - y
        length2 = dx * dx + dy * dy

        def deviation(v):
            t = max(0., min(1., ((v[0] - x) * dx + (v[1] - y) * dy) / length2)) if length2 else 0.
            return math.dist(v, (x + dx * t, y + dy * t))

        if max(map(deviation, (point((a + m) / 2), mid, point((m + b) / 2)))) > tol:
            segment(a, p, m, mid, depth + 1)
            segment(m, mid, b, q, depth + 1)
        else:
            out.append(q)

    for a, b in zip(breaks, breaks[1:]):
        if b > a:
            segment(a, out[-1], b, point(b), 0)
    return out


def ellipse(tags, scale, tol):
    cx, cy, u, v = (_number(tags, k) * scale for k in (10, 20, 11, 21))
    ratio = _number(tags, 40)
    if not (0 < ratio <= 1 and math.hypot(u, v) > 0) or abs(_number(tags, 31, "0")) > 1e-8:
        raise DxfParseError("Invalid or non-planar ELLIPSE major axis or ratio")
    a, b = _number(tags, 41, "0"), _number(tags, 42, str(math.tau))
    angle = (b - a) % math.tau
    full = min(angle, math.tau - angle) < 1e-9
    if full:
        angle = math.tau
    # Include axis extrema for accurate bounding dimensions even at coarse tolerance.
    breaks = {a + angle * i / 8 for i in range(9)}
    for t in (math.atan2(-v * ratio, u), math.atan2(u * ratio, v)):
        for offset in (0., math.pi):
            s = (t + offset - a) % math.tau
            if 0 < s < angle:
                breaks.add(a + s)

    def point(t):
        return (cx + u * math.cos(t) - v * ratio * math.sin(t),
                cy + v * math.cos(t) + u * ratio * math.sin(t))

    pts = _sample(point, sorted(breaks), tol)
    return (pts[:-1] if full else pts), full


def _de_boor(points, weights, knots, degree):
    homogeneous = [(x * w, y * w, w) for (x, y), w in zip(points, weights)]

    def evaluate(t):
        i = min(len(points) - 1, bisect_right(knots, t) - 1)
        d = homogeneous[i - degree:i + 1]
        for step in range(1, degree + 1):
            for j in range(degree, step - 1, -1):
                k = i - degree + j
                width = knots[k + degree + 1 - step] - knots[k]
                r = (t - knots[k]) / width if width else 0.
                d[j] = tuple(a + r * (b - a) for a, b in zip(d[j - 1], d[j]))
        x, y, w = d[-1]
        return x / w, y / w

    return evaluate


def spline(tags, scale, tol, warnings):
    def values(group):
        return [_parse_float(s, f"SPLINE {group}") for k, s in tags if group == k]

    flags = _parse_int(_get_tag(tags, 70, "0"), "SPLINE flags")
    degree = _parse_int(_get_tag(tags, 71, "3"), "SPLINE degree")
    closed = bool(flags & 3)
    x, y = values(10), values(20)
    fit_only = not x
    if fit_only:
        x, y = values(11), values(21)
    z = values(31 if fit_only else 30)
    if len(x) != len(y) or not 2 <= len(x) <= 4096 or (z and max(z) - min(z) > 1e-8):
        raise DxfParseError("Invalid or non-planar SPLINE vertices")
    points = [(a * scale, b * scale) for a, b in zip(x, y)]
    weights, knots = values(41), values(40)
    n = len(points)
    if fit_only:
        # Fit-only files do not prescribe a unique NURBS. Interpolate endpoints
        # and report the approximation instead of treating fit points as poles.
        if closed and points[-1] != points[0]:
            points.append(points[0])
        warnings.append("SPLINE fit points only: interpolated cubic shape requires dimensional review")

        def cubic(t):
            i = min(int(t), len(points) - 2)
            u = t - i
            a, b, c, d = [points[min(len(points) - 1, max(0, k))] for k in (i - 1, i, i + 1, i + 2)]
            return tuple(b[j] + u / 2 * ((c[j] - a[j]) + u * (2*a[j] - 5*b[j] + 4*c[j] - d[j]
                         + u * (3*(b[j]-c[j]) + d[j]-a[j]))) for j in range(2))

        return _sample(cubic, list(range(len(points))), tol), closed

    if not 1 <= degree <= min(16, n - 1):
        raise DxfParseError("Invalid SPLINE degree")
    if weights and (len(weights) != n or min(weights) <= 0):
        raise DxfParseError("Invalid SPLINE weights")
    if not knots:
        knots = [0.] * degree + list(range(n - degree + 1)) + [n - degree] * degree
    if (len(knots) != n + degree + 1 or sorted(knots) != knots
            or knots[n] <= knots[degree]):
        raise DxfParseError("Invalid SPLINE knot vector")
    breaks = knots[degree:n + 1]
    evaluator = _de_boor(points, weights or [1.] * n, knots, degree)
    api = _optional_math()
    if api is not None:
        try:
            curve = api.BSpline(points, order=degree + 1, knots=knots, weights=weights or None)
            # ezdxf can normalize the knot interval.
            native = curve.knots()
            if len(native) == len(knots):
                def evaluate(t):
                    p = curve.point(t)
                    return float(p.x), float(p.y)
                return _sample(evaluate, native[degree:n + 1], tol), closed
        except (ArithmeticError, AttributeError, IndexError, TypeError, ValueError):
            warnings.append("SPLINE using built-in rational evaluator")
    return _sample(evaluator, breaks, tol), closed
