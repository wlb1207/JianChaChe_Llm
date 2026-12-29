"""IIW weld-toe hotspot extrapolation, singularity screening, and Modified Goodman fatigue engine.

Pure offline Python post-processing aligned with ``ansys-apdl-structural``:
- IIW Type-A weld-toe linear (``0.4t / 1.0t``) and quadratic (``0.4t / 0.9t / 1.4t``)
  structural hotspot stress extrapolation.
- Stress singularity proximity screening (``>= 1.0 * t`` from rigid constraints / point loads).
- Modified Goodman alternating/mean stress safety factor ``n_f`` with compressive mean
  stress clamping ``max(sigma_m, 0)``, plus GB/T 3811 K3/K4 and IIW FAT class reference
  screening.
- Strict material provenance rule: refuses to fabricate certified S-N data; requires
  either explicit ``custom_sn`` or ``reference_screening_only=True``.
- Offline parser for ANSYS 18.0 ``results_summary.txt`` outputs.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from .schema import (
    PROVENANCE_SCREENING_NOTICE,
    REFERENCE_SCREENING_WARNING_LABEL,
    SCHEMA_VERSION,
    UNITS_MM_N_MPA_TONNE_S,
    CustomSNMaterial,
    GoodmanFatigueAssessment,
    HotspotExtrapolationResult,
    ReactionEquilibriumCheck,
    SingularityScreeningResult,
    SubmodelAssessmentReport,
    SubmodelJointSpec,
    canonical_sha256,
)
from .shell_geometry import TOE_FRACTIONS, ShellGeometry

# Preliminary reference screening parameters ONLY (non-certified material data).
# Welded steel FAT class (IIW Type-A load-carrying fillet weld hotspot) does NOT scale
# with parent yield strength.
REFERENCE_SCREENING_MATERIALS: dict[str, dict[str, float | str]] = {
    "Q235B": {
        "family": "steel",
        "uts_mpa": 400.0,
        "endurance_limit_mpa": 180.0,
        "iiw_fat_class_mpa": 90.0,
        "gb3811_k3_basic_mpa": 45.0,
        "gb3811_k4_basic_mpa": 27.0,
    },
    "Q355B": {
        "family": "steel",
        "uts_mpa": 470.0,
        "endurance_limit_mpa": 210.0,
        "iiw_fat_class_mpa": 90.0,
        "gb3811_k3_basic_mpa": 45.0,
        "gb3811_k4_basic_mpa": 27.0,
    },
    "Q460C": {
        "family": "steel",
        "uts_mpa": 550.0,
        "endurance_limit_mpa": 240.0,
        "iiw_fat_class_mpa": 90.0,
        "gb3811_k3_basic_mpa": 45.0,
        "gb3811_k4_basic_mpa": 27.0,
    },
    "6082-T6": {
        "family": "aluminum",
        "uts_mpa": 290.0,
        "endurance_limit_mpa": 95.0,
        "iiw_fat_class_mpa": 40.0,
        "gb3811_k3_basic_mpa": 18.0,
        "gb3811_k4_basic_mpa": 12.0,
    },
}

_AXIS_INDEX = {"X": 0, "Y": 1, "Z": 2}
_FLOAT_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][-+]?\d+)?")


def _require_finite(val: float, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValueError(f"{name} must be a finite real number, got {val!r}")
    return float(val)


def screen_singularity(
    peak_xyz: tuple[float, float, float] | Sequence[float],
    peak_seqv: float,
    constraint_planes: Sequence[Any],
    thickness_mm: float,
    *,
    min_distance_factor: float = 1.0,
    joint_spec: SubmodelJointSpec | None = None,
) -> SingularityScreeningResult:
    """Flag peaks within one thickness of cuts, connectors or finite shell roots.

    Each item in ``constraint_planes`` may be:
    - ``(axis, coord_mm)`` e.g. ``("X", -400.0)``
    - ``(name, axis, coord_mm)`` e.g. ``("CM_CUT_CHORD_L", "X", -400.0)``
    - ``(x, y, z)`` point-load / rigid-node coordinates (3 finite floats)
    - Mapping with ``{"name": ..., "axis": "X"|"Y"|"Z", "coord_mm": float}``
      or ``{"name": ..., "point_mm": (x, y, z)}``.
    """
    if len(peak_xyz) != 3:
        raise ValueError(f"peak_xyz must have 3 coordinates, got {peak_xyz!r}")
    px, py, pz = (
        _require_finite(peak_xyz[0], "peak_xyz[0]"),
        _require_finite(peak_xyz[1], "peak_xyz[1]"),
        _require_finite(peak_xyz[2], "peak_xyz[2]"),
    )
    seqv = _require_finite(peak_seqv, "peak_seqv")
    t_mm = _require_finite(thickness_mm, "thickness_mm")
    factor = _require_finite(min_distance_factor, "min_distance_factor")
    if t_mm <= 0.0:
        raise ValueError("thickness_mm must be > 0")
    if factor <= 0.0:
        raise ValueError("min_distance_factor must be > 0")
    if joint_spec is not None:
        constraint_planes = [*constraint_planes, *_joint_constraints(joint_spec)]
    if not constraint_planes:
        raise ValueError("constraint_planes must contain at least one plane or point")

    threshold = factor * t_mm
    best_dist = float("inf")
    best_name = ""

    for idx, item in enumerate(constraint_planes):
        if isinstance(item, Mapping):
            name = str(item.get("name", f"constraint_{idx + 1}"))
            if "segment_mm" in item:
                a, b = item["segment_mm"]
                ab = [v - u for u, v in zip(a, b)]
                u = sum((p - q) * v for p, q, v in zip((px, py, pz), a, ab)) / sum(v * v for v in ab)
                projection = [q + min(1.0, max(0.0, u)) * v for q, v in zip(a, ab)]
                dist = math.dist((px, py, pz), projection)
            elif "point_mm" in item:
                pt = item["point_mm"]
                if len(pt) != 3:
                    raise ValueError(f"invalid point_mm for {name}: {pt!r}")
                dist = math.dist(
                    (px, py, pz),
                    (
                        _require_finite(pt[0], f"{name}.x"),
                        _require_finite(pt[1], f"{name}.y"),
                        _require_finite(pt[2], f"{name}.z"),
                    ),
                )
            elif "axis" in item and "coord_mm" in item:
                ax = str(item["axis"]).upper()
                if ax not in _AXIS_INDEX:
                    raise ValueError(f"invalid constraint plane axis: {ax!r}")
                coord = _require_finite(item["coord_mm"], f"{name}.coord_mm")
                dist = abs((px, py, pz)[_AXIS_INDEX[ax]] - coord)
            else:
                raise ValueError(f"unrecognized constraint descriptor: {item!r}")
        elif isinstance(item, (tuple, list)) and len(item) == 2 and isinstance(item[0], str):
            ax = item[0].upper()
            if ax not in _AXIS_INDEX:
                raise ValueError(f"invalid constraint plane axis: {ax!r}")
            coord = _require_finite(item[1], "coord_mm")
            name = f"plane_{ax}={coord:g}"
            dist = abs((px, py, pz)[_AXIS_INDEX[ax]] - coord)
        elif (
            isinstance(item, (tuple, list))
            and len(item) == 3
            and isinstance(item[0], str)
            and isinstance(item[1], str)
        ):
            name = item[0]
            ax = item[1].upper()
            if ax not in _AXIS_INDEX:
                raise ValueError(f"invalid constraint plane axis: {ax!r}")
            coord = _require_finite(item[2], f"{name}.coord_mm")
            dist = abs((px, py, pz)[_AXIS_INDEX[ax]] - coord)
        elif isinstance(item, (tuple, list)) and len(item) == 3:
            pt = (
                _require_finite(item[0], "point[0]"),
                _require_finite(item[1], "point[1]"),
                _require_finite(item[2], "point[2]"),
            )
            name = f"point_{idx + 1}({pt[0]:g},{pt[1]:g},{pt[2]:g})"
            dist = math.dist((px, py, pz), pt)
        else:
            raise ValueError(f"unsupported constraint_planes entry: {item!r}")

        if dist < best_dist:
            best_dist = dist
            best_name = name

    suspected = best_dist <= threshold + 1e-12
    if suspected:
        advisory = (
            f"SUSPECTED STRESS SINGULARITY: peak SEQV={seqv:.2f} MPa at "
            f"({px:.2f}, {py:.2f}, {pz:.2f}) mm is {best_dist:.3f} mm "
            f"(<= {factor:.2f}*t = {threshold:.3f} mm) from {best_name}. "
            "Do NOT use raw peak SEQV as strength/fatigue criterion; rely on IIW hotspot."
        )
    else:
        advisory = (
            f"CLEAR: peak SEQV location ({px:.2f}, {py:.2f}, {pz:.2f}) mm is "
            f"{best_dist:.3f} mm (> {factor:.2f}*t = {threshold:.3f} mm) from {best_name}."
        )

    return SingularityScreeningResult(
        peak_xyz_mm=(px, py, pz),
        peak_seqv_mpa=seqv,
        min_distance_mm=best_dist,
        threshold_mm=threshold,
        nearest_constraint=best_name,
        singularity_suspected=suspected,
        advisory=advisory,
        engineering_release=False,
    )


def extrapolate_iiw_hotspot(
    sigma_04t: float,
    sigma_10t: float,
    *,
    sigma_09t: float | None = None,
    sigma_14t: float | None = None,
    plate_thickness_mm: float = 10.0,
    peak_xyz_mm: tuple[float, float, float] | None = None,
    peak_seqv_mpa: float | None = None,
    constraint_planes: Sequence[Any] | None = None,
) -> HotspotExtrapolationResult:
    """Compute IIW Type-A weld-toe hotspot stress via linear and optional quadratic rules.

    - Linear (``0.4t / 1.0t``): ``1.67 * sigma_04t - 0.67 * sigma_10t``
    - Quadratic (``0.4t / 0.9t / 1.4t``): ``2.52 * sigma_04t - 2.24 * sigma_09t + 0.72 * sigma_14t``
    """
    s04 = _require_finite(sigma_04t, "sigma_04t")
    s10 = _require_finite(sigma_10t, "sigma_10t")
    t_mm = _require_finite(plate_thickness_mm, "plate_thickness_mm")
    if t_mm <= 0.0:
        raise ValueError("plate_thickness_mm must be > 0")

    if (sigma_09t is None) != (sigma_14t is None):
        raise ValueError("Both sigma_09t and sigma_14t must be provided together for quadratic extrapolation")

    sigma_hs_lin = 1.67 * s04 - 0.67 * s10

    s09: float | None = None
    s14: float | None = None
    sigma_hs_quad: float | None = None
    if sigma_09t is not None and sigma_14t is not None:
        s09 = _require_finite(sigma_09t, "sigma_09t")
        s14 = _require_finite(sigma_14t, "sigma_14t")
        sigma_hs_quad = 2.52 * s04 - 2.24 * s09 + 0.72 * s14
        method = "iiw_quadratic_04t_09t_14t"
        governing = sigma_hs_quad
    else:
        method = "iiw_linear_04t_10t"
        governing = sigma_hs_lin

    singularity: SingularityScreeningResult | None = None
    if peak_xyz_mm is not None and peak_seqv_mpa is not None and constraint_planes:
        singularity = screen_singularity(peak_xyz_mm, peak_seqv_mpa, constraint_planes, t_mm)

    return HotspotExtrapolationResult(
        method=method,
        plate_thickness_mm=t_mm,
        sigma_04t_mpa=s04,
        sigma_10t_mpa=s10,
        sigma_hs_linear_mpa=sigma_hs_lin,
        governing_sigma_hs_mpa=governing,
        sigma_09t_mpa=s09,
        sigma_14t_mpa=s14,
        sigma_hs_quadratic_mpa=sigma_hs_quad,
        singularity_screening=singularity,
        singularity_suspected=bool(singularity.singularity_suspected if singularity is not None else False),
        units=UNITS_MM_N_MPA_TONNE_S,
        engineering_release=False,
    )


def _gb3811_allowable_range(
    sigma_max: float,
    sigma_min: float,
    basic_minus_one_mpa: float,
    uts_mpa: float,
) -> float:
    """GB/T 3811 Tables 31-33 allowable normal stress range at fixed signed stress ratio R."""
    if abs(sigma_max - sigma_min) <= 1e-12:
        # Zero cyclic amplitude: report R=0 reference range ceiling
        return float(min(1.67 * basic_minus_one_mpa, 0.75 * uts_mpa))

    dominant, other = (sigma_max, sigma_min) if abs(sigma_max) >= abs(sigma_min) else (sigma_min, sigma_max)
    r = other / dominant
    if r <= 0.0:
        allow_max = ((5.0 / (3.0 - 2.0 * r)) if dominant > 0.0 else (2.0 / (1.0 - r))) * basic_minus_one_mpa
    else:
        denom = 1.0 - (1.0 - basic_minus_one_mpa / (0.45 * uts_mpa)) * r
        allow_max = (1.67 if dominant > 0.0 else 2.0) * basic_minus_one_mpa / max(denom, 1e-9)
    capped_max = min(allow_max, (0.75 if dominant > 0.0 else 0.90) * uts_mpa)
    return float(capped_max * (1.0 - r))


def evaluate_goodman_safety(
    sigma_max_mpa: float,
    sigma_min_mpa: float,
    *,
    material_grade: str = "Q355B",
    reference_screening_only: bool = True,
    custom_sn: CustomSNMaterial | None = None,
) -> GoodmanFatigueAssessment:
    """Evaluate Modified Goodman safety factor and GB/T 3811 / IIW FAT reference screening.

    Strict provenance rule:
    - Refuses to execute when ``custom_sn is None`` and ``reference_screening_only=False``.
    - Never fabricates certified material S-N parameters.
    - Always sets ``engineering_release=False``.
    """
    s_max = _require_finite(sigma_max_mpa, "sigma_max_mpa")
    s_min = _require_finite(sigma_min_mpa, "sigma_min_mpa")
    if s_min > s_max + 1e-12:
        raise ValueError(f"sigma_min_mpa ({s_min}) must be <= sigma_max_mpa ({s_max})")

    if custom_sn is not None:
        if not isinstance(custom_sn, CustomSNMaterial):
            raise TypeError(f"custom_sn must be CustomSNMaterial, got {type(custom_sn).__name__}")
        grade = custom_sn.name
        su = float(custom_sn.uts_mpa)
        se = float(custom_sn.endurance_limit_mpa)
        fat_class = float(custom_sn.iiw_fat_class_mpa)
        k3_basic = float(custom_sn.gb3811_k3_basic_mpa)
        k4_basic = float(custom_sn.gb3811_k4_basic_mpa)
        is_ref_only = False
        warning_label = f"custom_sn ({custom_sn.provenance_source}; non-release screening)"
    else:
        if not reference_screening_only:
            raise ValueError(
                "Strict material provenance rule: custom_sn is required when "
                "reference_screening_only=False. Supply CustomSNMaterial or explicitly "
                "opt in with reference_screening_only=True for non-certified screening."
            )
        if material_grade not in REFERENCE_SCREENING_MATERIALS:
            raise ValueError(
                f"Unknown material_grade {material_grade!r} for reference screening. "
                f"Known reference grades: {sorted(REFERENCE_SCREENING_MATERIALS)}; "
                "or supply explicit custom_sn."
            )
        ref = REFERENCE_SCREENING_MATERIALS[material_grade]
        grade = material_grade
        su = float(ref["uts_mpa"])
        se = float(ref["endurance_limit_mpa"])
        fat_class = float(ref["iiw_fat_class_mpa"])
        k3_basic = float(ref["gb3811_k3_basic_mpa"])
        k4_basic = float(ref["gb3811_k4_basic_mpa"])
        is_ref_only = True
        warning_label = REFERENCE_SCREENING_WARNING_LABEL
        if ref["family"] != "steel":
            warning_label = (
                f"{REFERENCE_SCREENING_WARNING_LABEL}; non-steel ({grade}) "
                "GB/T 3811 K3/K4 reference values are conservative screening proxies only"
            )

    sigma_m = 0.5 * (s_max + s_min)
    sigma_a = 0.5 * (s_max - s_min)
    stress_range = s_max - s_min

    # Dominant-signed stress ratio R
    if abs(s_max) <= 1e-12 and abs(s_min) <= 1e-12:
        stress_ratio: float | None = None
    elif abs(s_max) >= abs(s_min):
        stress_ratio = s_min / s_max
    else:
        stress_ratio = s_max / s_min

    # Modified Goodman: clamp compressive mean stress to 0.0
    sigma_m_pos = max(sigma_m, 0.0)
    denom = 1.0 - (sigma_m_pos / su)
    if denom <= 1e-12:
        static_overload = True
        sigma_a_eq: float | None = None
    else:
        static_overload = False
        sigma_a_eq = sigma_a / denom

    inv_nf = (sigma_a / se) + (sigma_m_pos / su)
    n_f: float | None = (1.0 / inv_nf) if inv_nf > 1e-12 else None

    k3_allow = _gb3811_allowable_range(s_max, s_min, k3_basic, su)
    k4_allow = _gb3811_allowable_range(s_max, s_min, k4_basic, su)

    k3_ratio = stress_range / k3_allow
    k4_ratio = stress_range / k4_allow
    fat_ratio = stress_range / fat_class

    k3_sf = (k3_allow / stress_range) if stress_range > 1e-12 else None
    k4_sf = (k4_allow / stress_range) if stress_range > 1e-12 else None
    fat_sf = (fat_class / stress_range) if stress_range > 1e-12 else None

    passed_goodman = (not static_overload) and (n_f is None or n_f >= 1.0)

    return GoodmanFatigueAssessment(
        material_grade=grade,
        sigma_max_mpa=s_max,
        sigma_min_mpa=s_min,
        sigma_mean_mpa=sigma_m,
        sigma_alt_mpa=sigma_a,
        stress_range_mpa=stress_range,
        stress_ratio_r=stress_ratio,
        uts_mpa=su,
        endurance_limit_mpa=se,
        sigma_alt_eq_mpa=sigma_a_eq,
        n_f=n_f,
        static_overload=static_overload,
        gb3811_k3_allowable_range_mpa=k3_allow,
        gb3811_k3_range_ratio=k3_ratio,
        gb3811_k3_safety_factor=k3_sf,
        gb3811_k4_allowable_range_mpa=k4_allow,
        gb3811_k4_range_ratio=k4_ratio,
        gb3811_k4_safety_factor=k4_sf,
        iiw_fat_class_mpa=fat_class,
        iiw_fat_range_ratio=fat_ratio,
        iiw_fat_safety_factor=fat_sf,
        passed_goodman_screening=passed_goodman,
        reference_screening_only=is_ref_only,
        material_provenance_warning=warning_label,
        provenance_notice=PROVENANCE_SCREENING_NOTICE,
        units=UNITS_MM_N_MPA_TONNE_S,
        engineering_release=False,
    )


def _joint_constraints(spec):
    m = ShellGeometry(spec)
    for cut in m.cuts:
        if cut.name == "CM_CUT_STAY_Z":
            _, y, z = cut.center
            ring = [
                (i * m.hx_stay, y + j * m.hy_stay * m.cos, z + j * m.hy_stay * m.sin)
                for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))
            ]
            for a, b in zip(ring, ring[1:] + ring[:1]):
                yield dict(name=cut.name, segment_mm=(a, b))
        else:
            yield (cut.name, cut.axis, cut.center[_AXIS_INDEX[cut.axis]])
    for name, a, b in m.sharp_edges:
        yield dict(name=name, segment_mm=(a, b))
    for y, z in m.bolts:
        for sign in (-1, 1):
            # Include the edge of each constrained washer footprint.
            r = 0.75 * spec.bolt_diameter_mm
            x = sign * m.anchor
            for v in (-r, r):
                yield dict(name="BOLT_PATCH", segment_mm=((x, y + v, z - r), (x, y + v, z + r)))
                yield dict(name="BOLT_PATCH", segment_mm=((x, y - r, z + v), (x, y + r, z + v)))
            yield dict(name="BOLT_CENTRE", point_mm=(x, y, z))


def _records(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("results_summary.txt is empty")
    header, steps = {}, []
    row = header
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("!"):
            continue
        key, sep, rhs = line.partition("=")
        key = key.strip().upper()
        if key == "LOAD_STEP":
            row = {}
            steps.append(row)
        if not sep or not key or key in row:
            raise ValueError(f"malformed or duplicate record {key}")
        fields = [x.strip().upper() for x in rhs.split(",")]
        if not all(_FLOAT_RE.fullmatch(x) for x in fields):
            raise ValueError(f"invalid numeric field {key}")
        values = tuple(float(x.replace("D", "E")) for x in fields)
        if not all(math.isfinite(v) for v in values):
            raise ValueError(f"nonfinite record {key}")
        row[key] = values
    return header, steps


def _get(row, key, n=1):
    values = row.get(key)
    if not values or len(values) != n:
        raise ValueError(f"missing or truncated {key}")
    return values[0] if n == 1 else values


def _positive_count(row, key):
    x = _get(row, key)
    if x <= 0 or not x.is_integer():
        raise ValueError(f"{key} must be an integer > 0")
    return int(x)


def _maxabs(v):
    return max(map(abs, v))


def _read_state(row, cuts, counts, geom):
    f = _get(row, "FSUM_TOTAL_F_N", 3)
    m = _get(row, "FSUM_TOTAL_M_NMM", 3)
    reactions, bc = {}, {}
    for key in cuts:
        label = key.removeprefix("CM_CUT_")
        reactions[key] = dict(
            force_n=_get(row, f"FSUM_{label}_F_N", 3), moment_nmm=_get(row, f"FSUM_{label}_M_NMM", 3)
        )
        bc[key] = {q: _get(row, f"BC_{label}_{q}", 3) for q in ("XYZ", "U", "ROT")}
    relative, reference = [], []
    for kind, total in (("force_n", f), ("moment_nmm", m)):
        vectors = [r[kind] for r in reactions.values()]
        primary = max(vectors, key=_maxabs)
        denom = _maxabs(primary)
        if denom < 1e-9:
            raise ValueError("zero primary reaction")
        # Verify that the independently queried union agrees with the cuts.
        if any(abs(sum(column) - y) > denom * 2e-6 for column, y in zip(zip(*vectors), total)):
            raise ValueError("FSUM union differs from the sum of cuts")
        relative.append(100 * _maxabs(total) / denom)
        reference.append(primary)
    peaks = {
        side: dict(seqv_mpa=_get(row, side + "_SEQV_MPA"), xyz_mm=_get(row, side + "_XYZ_MM", 3))
        for side in ("TOP", "BOT")
    }
    if min(p["seqv_mpa"] for p in peaks.values()) < 0 or _get(row, "MAX_USUM_MM") < 0:
        raise ValueError("negative equivalent stress or displacement magnitude")
    face = max(peaks, key=lambda side: peaks[side]["seqv_mpa"])
    paths = {}
    for side, prefix in (("R", ""), ("L", "L_")):
        path = {}
        for tag, factor in TOE_FRACTIONS.items():
            stem = f"TOE_{prefix}{tag}"
            nodes = []
            for suffix in ("A", "B"):
                x, y, z = _get(row, f"{stem}_{suffix}_XYZ", 3)
                sx, eqv = _get(row, f"{stem}_{suffix}_SX_EQV", 2)
                s1, s3 = _get(row, f"{stem}_{suffix}_S1_S3", 2)
                if eqv < 0 or s1 < s3 or not s3 - 1e-4 <= sx <= s1 + 1e-4:
                    raise ValueError(f"inconsistent outer-surface stress {stem}")
                nodes.append((x, y, z, sx, eqv, s1, s3))
            x, y, z, sx, eqv, s1, s3 = [sum(col) / 2 for col in zip(*nodes)]
            count = counts["CM_" + stem]
            if (
                count not in (1, 2)
                or (count == 1) != (nodes[0] == nodes[1])
                or (tag != "09T" and count != 1)
                or any(abs(p[2]) > 1e-5 for p in nodes)
            ):
                raise ValueError(f"ambiguous fixed-Z selection {stem}")
            if geom:
                target = (1 if side == "R" else -1) * (geom.toe + factor * geom.t)
                dx = abs(nodes[0][0] - nodes[1][0])
                expected_dx = geom.pitch if tag == "09T" and round(geom.t / (5 * geom.pitch)) % 2 else 0.0
                if (
                    abs(target - x) > 1e-5
                    or any(abs(p[1] - geom.hy) > 1e-5 for p in nodes)
                    or abs(dx - expected_dx) > 1e-5
                ):
                    raise ValueError(f"wrong IIW position {stem}")
            values = (_get(row, stem + "_SX_MPA"), *_get(row, stem + "_SEQV_S1_S3_MPA", 3))
            if any(
                not math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-6) for a, b in zip(values, (sx, eqv, s1, s3))
            ):
                raise ValueError(f"wrong surface interpolation {stem}")
            path[tag] = dict(
                xyz_mm=(x, y, z), sx_mpa=values[0], seqv_mpa=values[1], s1_mpa=values[2], s3_mpa=values[3]
            )
        paths[side] = path
    return dict(
        step=_get(row, "LOAD_STEP"),
        max_usum_mm=_get(row, "MAX_USUM_MM"),
        peak_seqv_mpa=peaks[face]["seqv_mpa"],
        peak_xyz_mm=peaks[face]["xyz_mm"],
        peak_face=face,
        surface_peaks=peaks,
        paths=paths,
        boundary_readback=bc,
        reactions=reactions,
        fsum_total_f_n=f,
        fsum_total_m_nmm=m,
        fsum_primary_f_n=reference[0],
        fsum_primary_m_nmm=reference[1],
        force_residual_pct=relative[0],
        moment_residual_pct=relative[1],
        closure_pct=max(relative),
    )


def parse_results_summary(results_summary_text: str, joint_spec: SubmodelJointSpec | None = None):
    """Fail closed on missing components, non-numerics and mixed readout lines."""
    header, rows = _records(results_summary_text)
    if _get(header, "ENGINEERING_RELEASE") != 0:
        raise ValueError("engineering_release must remain false")
    geom = ShellGeometry(joint_spec) if joint_spec else None
    counts = {
        k.removesuffix("_COUNT"): _positive_count(header, k)
        for k in header
        if k.startswith(("CM_CUT_", "CM_TOE_")) and k.endswith("_COUNT")
    }
    cuts = ["CM_CUT_CHORD_L", "CM_CUT_CHORD_R"]
    if "AREA_LEG" in header:
        cuts.append("CM_CUT_LEG_TOP")
    if "AREA_STAY" in header:
        cuts.append("CM_CUT_STAY_Z")
    if geom and cuts != [cut.name for cut in geom.cuts]:
        raise ValueError("missing expected cut or region")
    required = (
        set(cuts) | {"CM_CUT_ALL"} | {f"CM_TOE_{side}{tag}" for side in ("", "L_") for tag in TOE_FRACTIONS}
    )
    if required != set(counts) or counts["CM_CUT_ALL"] != sum(counts[k] for k in cuts):
        raise ValueError(f"missing, unexpected or overlapping component counts {required ^ set(counts)}")
    if len(rows) not in (1, 2) or [_get(row, "LOAD_STEP") for row in rows] != list(range(1, len(rows) + 1)):
        raise ValueError("missing or out-of-order load steps")
    if any("ENGINEERING_RELEASE" in row or any(k.startswith("CM_") for k in row) for row in rows):
        raise ValueError("unexpected step metadata")
    steps = tuple(_read_state(row, cuts, counts, geom) for row in rows)
    mesh = dict(
        nodes=_positive_count(header, "N_NODES"),
        elements=_positive_count(header, "N_ELEMENTS"),
        max_aspect_ratio=_get(header, "MAX_ASPECT_RATIO"),
        sections={k[5:]: _get(header, k, 3) for k in header if k.startswith("AREA_")},
        bolts={k: _get(header, k, 2) for k in header if k.startswith("BOLT_")},
    )
    if not 1 <= mesh["max_aspect_ratio"] < 12:
        raise ValueError("aspect ratio outside [1,12)")
    if geom:
        expected = {"CHORD": 1, "STAY": 2, "HAUNCH": 3, "COLLAR": 3, "LEG": 4, "FLANGE": 5}
        regions = {q.region for q in geom.quads}
        if mesh["elements"] != geom.element_count or set(mesh["sections"]) != regions:
            raise ValueError("mapped element or section inventory mismatch")
        for name, (areas, elements, sid) in mesh["sections"].items():
            if sid != expected[name] or elements <= 0 or areas != sum(q.region == name for q in geom.quads):
                raise ValueError(f"invalid mesh region {name}")
        if sum(r[1] for r in mesh["sections"].values()) != mesh["elements"]:
            raise ValueError("section element count mismatch")
        if len(geom.bolts) != len(mesh["bolts"]) or any(a != 1 or b < 1 for a, b in mesh["bolts"].values()):
            raise ValueError("incomplete bolt transfer")
    return dict(**steps[0], steps=steps, component_counts=counts, mesh=mesh, engineering_release=False)


def _equilibrium(step):
    f = step["fsum_total_f_n"]
    m = step["fsum_total_m_nmm"]
    return ReactionEquilibriumCheck(
        f,
        m,
        step["fsum_primary_f_n"],
        step["fsum_primary_m_nmm"],
        _maxabs(f),
        _maxabs(m),
        step["closure_pct"] < 1.0,
    )


def _hotspot(row, side, spec, constraints, quadratic=True):
    path = row["paths"][side]
    return extrapolate_iiw_hotspot(
        path["04T"]["sx_mpa"],
        path["10T"]["sx_mpa"],
        sigma_09t=path["09T"]["sx_mpa"] if quadratic else None,
        sigma_14t=path["14T"]["sx_mpa"] if quadratic else None,
        plate_thickness_mm=spec.plate_thickness_mm,
        peak_xyz_mm=row["peak_xyz_mm"],
        peak_seqv_mpa=row["peak_seqv_mpa"],
        constraint_planes=constraints,
    )


def assess_cycle(
    parsed, joint_spec, *, use_quadratic_if_available=True, reference_screening_only=True, custom_sn=None
):
    """Keep one stress component, side and extrapolation rule throughout a cycle."""
    steps = parsed["steps"]
    if len(steps) != 2:
        raise ValueError("two measured load steps required, no assumed stress ratio")
    if steps[0]["boundary_readback"] == steps[1]["boundary_readback"]:
        raise ValueError("distinct peak and tare boundary fields required")
    constraints = tuple(_joint_constraints(joint_spec))
    by_side = {}
    for side in ("L", "R"):
        hot = [_hotspot(row, side, joint_spec, constraints, use_quadratic_if_available) for row in steps]
        pair = [v.governing_sigma_hs_mpa for v in hot]
        fatigue = evaluate_goodman_safety(
            max(pair),
            min(pair),
            material_grade=joint_spec.material_grade,
            reference_screening_only=reference_screening_only,
            custom_sn=custom_sn,
        )
        by_side[side] = dict(peak=hot[0], tare=hot[1], goodman=fatigue)
    side = max(by_side, key=lambda k: by_side[k]["goodman"].stress_range_mpa)
    eq = _equilibrium(steps[0])
    if not _equilibrium(steps[1]).equilibrium_ok:
        eq = replace(eq, equilibrium_ok=False)
    payload = dict(
        schema=SCHEMA_VERSION,
        design_id=joint_spec.design_id,
        structural_graph_sha256=joint_spec.structural_graph_sha256,
        joint_kind=joint_spec.joint_kind,
        max_usum_mm=parsed["max_usum_mm"],
        peak_seqv_mpa=parsed["peak_seqv_mpa"],
        peak_xyz_mm=parsed["peak_xyz_mm"],
        reaction_equilibrium=eq,
        hotspot=by_side[side]["peak"],
        goodman=by_side[side]["goodman"],
        units=UNITS_MM_N_MPA_TONNE_S,
        engineering_release=False,
    )
    report = SubmodelAssessmentReport(**payload, report_sha256=canonical_sha256(payload))
    return report, side, by_side


def parse_results_summary_and_assess(
    results_summary_text: str,
    joint_spec: SubmodelJointSpec,
    *,
    min_load_results_summary_text: str | None = None,
    use_quadratic_if_available: bool = True,
    reference_screening_only: bool = True,
    custom_sn: CustomSNMaterial | None = None,
) -> SubmodelAssessmentReport:
    parsed = parse_results_summary(results_summary_text, joint_spec)
    if min_load_results_summary_text is not None:
        tare = parse_results_summary(min_load_results_summary_text, joint_spec)
        if (
            len(parsed["steps"]) != 1
            or len(tare["steps"]) != 1
            or parsed["component_counts"] != tare["component_counts"]
            or parsed["mesh"] != tare["mesh"]
        ):
            raise ValueError("expected two matching single-step files")
        parsed["steps"] += tare["steps"]
    return assess_cycle(
        parsed,
        joint_spec,
        use_quadratic_if_available=use_quadratic_if_available,
        reference_screening_only=reference_screening_only,
        custom_sn=custom_sn,
    )[0]
