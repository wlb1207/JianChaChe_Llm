"""Two symmetric continuous inner bays for arbitrary fixed rail gauges across even & odd N1."""
from math import isfinite

from design_space_contract import APDL, NATIVE_PAIRS, positive_count

MAX_INNER_DELTA_MM = APDL["max_inner_delta_mm"]
# SW2018's final placement check skips corrections <= 1e-6 mm *per side*.
# Use the identical full-gauge numerical zero in every selection path.
NOMINAL_TOL_MM = APDL["nominal_tolerance_mm"]


def inner_bay_bounds(n1):
    """Symmetric inner-bay |s| bounds [lo, hi] in mm around X_SYM (even: 0..1050, odd: 525..1575)."""
    if n1 < APDL["inner_bay_first_n1"]:
        raise ValueError(f"Continuous inner-bay compensation requires paired inner bays (got {n1})")
    lo = 0.0 if (n1 % 2 == 0) else 525.0
    return lo, lo + 1050.0


def fixed_delta(n1, n2, bridge):
    def read(k):
        return bridge.get(k) if isinstance(bridge, dict) else getattr(bridge, k, None)
    if read("rail_mode") != "fixed" or n1 < APDL["inner_bay_first_n1"]:
        return 0.0
    gauge = read("rail_gauge_mm")
    if isinstance(gauge, bool) or not isinstance(gauge, (int, float)) or not isfinite(gauge):
        return 0.0
    diff = float(gauge) - 1050.0 * n1
    # Only floating point noise is nominal. A 0.5 mm change is two 0.25 mm corrections.
    if abs(diff) <= NOMINAL_TOL_MM:
        return 0.0
    delta = diff * 0.5
    if -MAX_INNER_DELTA_MM < delta <= MAX_INNER_DELTA_MM:
        return delta
    if n1 == APDL["inner_bay_first_n1"] and delta == -MAX_INNER_DELTA_MM:
        return delta
    return 0.0

def verify_native_reference(root):
    import hashlib, json
    index=root/"accepted_native_file_fingerprints.json"
    proof=json.loads((root/"delivery_checks.json").read_bytes())
    files=json.loads(index.read_bytes())
    if not proof["native_reopened"] or abs(proof["native_gauge_mm"]-4600)>0.01 or len(files)!=116:
        raise ValueError("4600 reference missing")
    from pathlib import Path
    for name,expected in files.items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=expected:
            raise ValueError("4600 reference changed")
    assembly=next(n for n in files if n.endswith("_v8.SLDASM"))
    return dict(assembly=assembly,files_checked=len(files),native_gauge_mm=proof["native_gauge_mm"],
                status="RESEARCH_REFERENCE_ONLY",whole_vehicle_verified=False)


def check_delta(n1, n2, delta):
    if isinstance(delta, bool) or not isinstance(delta, (int, float)) or not isfinite(delta):
        raise ValueError("Non-finite inner bay correction")
    if abs(delta) <= 1e-9:
        return
    if n1 < APDL["inner_bay_first_n1"] or not positive_count(n2) or abs(delta) > MAX_INNER_DELTA_MM + 1e-6:
        raise ValueError(
            f"Unsupported inner bay correction (n1={n1}, n2={n2}, delta={delta}); "
            f"requires paired inner bays, |delta| <= {MAX_INNER_DELTA_MM} mm"
        )


def map_mid(x, delta, n1=4):
    if abs(delta) <= 1e-9:
        return x
    lo, hi = inner_bay_bounds(n1)
    s = x - 3277.5
    a = abs(s)
    if a <= lo:
        return x
    sgn = 1.0 if s >= 0.0 else -1.0
    if a >= hi:
        return x + sgn * delta
    return x + sgn * delta * (a - lo) / 1050.0


def layout_spec(n1, n2, delta):
    check_delta(n1, n2, delta)
    bays = [1050.0] * n1
    if abs(delta) > 1e-9:
        mid = n1 // 2
        if n1 % 2 == 0:
            bays[mid - 1] = 1050.0 + delta
            bays[mid] = 1050.0 + delta
        else:
            bays[mid - 1] = 1050.0 + delta
            bays[mid + 1] = 1050.0 + delta
    gauge = sum(bays)
    return dict(
        gauge_mm=gauge,
        inner_delta_mm=float(delta),
        bays_mm=bays,
        research_only=bool(abs(delta) > 1e-9 and (n1, n2) not in NATIVE_PAIRS),
        pin_x_mm=[3277.5 - gauge / 2.0, 3277.5 + gauge / 2.0],
    )
