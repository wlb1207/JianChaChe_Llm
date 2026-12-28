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

from collections.abc import Mapping, Sequence
import math
import re
from typing import Any

from .schema import (
    CustomSNMaterial,
    GoodmanFatigueAssessment,
    HotspotExtrapolationResult,
    PROVENANCE_SCREENING_NOTICE,
    REFERENCE_SCREENING_WARNING_LABEL,
    ReactionEquilibriumCheck,
    SCHEMA_VERSION,
    SingularityScreeningResult,
    SubmodelAssessmentReport,
    SubmodelJointSpec,
    UNITS_MM_N_MPA_TONNE_S,
    canonical_sha256,
)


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
_FLOAT_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?")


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
) -> SingularityScreeningResult:
    """Flag potential stress singularities located within ``< 1.0 * t`` of constraints/loads.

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
    if not constraint_planes:
        raise ValueError("constraint_planes must contain at least one plane or point")

    threshold = factor * t_mm
    best_dist = float("inf")
    best_name = ""

    for idx, item in enumerate(constraint_planes):
        if isinstance(item, Mapping):
            name = str(item.get("name", f"constraint_{idx + 1}"))
            if "point_mm" in item:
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

    suspected = best_dist < threshold - 1e-12
    if suspected:
        advisory = (
            f"SUSPECTED STRESS SINGULARITY: peak SEQV={seqv:.2f} MPa at "
            f"({px:.2f}, {py:.2f}, {pz:.2f}) mm is {best_dist:.3f} mm "
            f"(< {factor:.2f}*t = {threshold:.3f} mm) from {best_name}. "
            "Do NOT use raw peak SEQV as strength/fatigue criterion; rely on IIW hotspot."
        )
    else:
        advisory = (
            f"CLEAR: peak SEQV location ({px:.2f}, {py:.2f}, {pz:.2f}) mm is "
            f"{best_dist:.3f} mm (>= {factor:.2f}*t = {threshold:.3f} mm) from {best_name}."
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
        raise ValueError(
            "Both sigma_09t and sigma_14t must be provided together for quadratic extrapolation"
        )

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
        singularity = screen_singularity(
            peak_xyz_mm, peak_seqv_mpa, constraint_planes, t_mm
        )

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
        singularity_suspected=bool(
            singularity.singularity_suspected if singularity is not None else False
        ),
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

    dominant, other = (
        (sigma_max, sigma_min)
        if abs(sigma_max) >= abs(sigma_min)
        else (sigma_min, sigma_max)
    )
    r = other / dominant
    if r <= 0.0:
        allow_max = (
            (5.0 / (3.0 - 2.0 * r)) if dominant > 0.0 else (2.0 / (1.0 - r))
        ) * basic_minus_one_mpa
    else:
        denom = 1.0 - (1.0 - basic_minus_one_mpa / (0.45 * uts_mpa)) * r
        allow_max = (
            (1.67 if dominant > 0.0 else 2.0) * basic_minus_one_mpa / max(denom, 1e-9)
        )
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
        raise ValueError(
            f"sigma_min_mpa ({s_min}) must be <= sigma_max_mpa ({s_max})"
        )

    if custom_sn is not None:
        if not isinstance(custom_sn, CustomSNMaterial):
            raise TypeError(
                f"custom_sn must be CustomSNMaterial, got {type(custom_sn).__name__}"
            )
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


def parse_results_summary(results_summary_text: str) -> dict[str, Any]:
    """Parse ANSYS 18.0 APDL ``results_summary.txt`` emitted by ``compile_shell181_apdl``."""
    if not isinstance(results_summary_text, str) or not results_summary_text.strip():
        raise ValueError("results_summary_text is empty")

    parsed: dict[str, list[float]] = {}
    for line in results_summary_text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("!"):
            continue
        if "=" not in clean:
            continue
        key, rhs = clean.split("=", 1)
        key = key.strip().upper()
        nums = [float(tok) for tok in _FLOAT_RE.findall(rhs)]
        if nums:
            parsed[key] = nums

    required_counts = {
        "MAX_USUM_MM": 1,
        "PEAK_SEQV_MPA": 1,
        "PEAK_XYZ_MM": 3,
        "TOE_04T_SEQV_S1_S3_MPA": 3,
        "TOE_10T_SEQV_S1_S3_MPA": 3,
        "FSUM_TOTAL_F_N": 3,
        "FSUM_TOTAL_M_NMM": 3,
        "FSUM_PRIMARY_F_N": 3,
        "FSUM_PRIMARY_M_NMM": 3,
    }
    missing = [
        k for k, cnt in required_counts.items() if k not in parsed or len(parsed[k]) < cnt
    ]
    if missing:
        raise ValueError(
            f"Incomplete results_summary.txt; missing required entries: {missing}"
        )

    out: dict[str, Any] = {
        "max_usum_mm": parsed["MAX_USUM_MM"][0],
        "peak_seqv_mpa": parsed["PEAK_SEQV_MPA"][0],
        "peak_xyz_mm": tuple(parsed["PEAK_XYZ_MM"][:3]),
        "toe_04t_seqv_s1_s3_mpa": tuple(parsed["TOE_04T_SEQV_S1_S3_MPA"][:3]),
        "toe_10t_seqv_s1_s3_mpa": tuple(parsed["TOE_10T_SEQV_S1_S3_MPA"][:3]),
        "fsum_total_f_n": tuple(parsed["FSUM_TOTAL_F_N"][:3]),
        "fsum_total_m_nmm": tuple(parsed["FSUM_TOTAL_M_NMM"][:3]),
        "fsum_primary_f_n": tuple(parsed["FSUM_PRIMARY_F_N"][:3]),
        "fsum_primary_m_nmm": tuple(parsed["FSUM_PRIMARY_M_NMM"][:3]),
    }
    if "GLOBAL_S1_S3_MPA" in parsed and len(parsed["GLOBAL_S1_S3_MPA"]) >= 2:
        out["global_s1_s3_mpa"] = tuple(parsed["GLOBAL_S1_S3_MPA"][:2])
    if "TOE_09T_SEQV_S1_S3_MPA" in parsed and len(parsed["TOE_09T_SEQV_S1_S3_MPA"]) >= 3:
        out["toe_09t_seqv_s1_s3_mpa"] = tuple(parsed["TOE_09T_SEQV_S1_S3_MPA"][:3])
    if "TOE_14T_SEQV_S1_S3_MPA" in parsed and len(parsed["TOE_14T_SEQV_S1_S3_MPA"]) >= 3:
        out["toe_14t_seqv_s1_s3_mpa"] = tuple(parsed["TOE_14T_SEQV_S1_S3_MPA"][:3])
    return out


def _signed_principal(seqv_s1_s3: tuple[float, float, float]) -> float:
    _, s1, s3 = seqv_s1_s3
    return float(s1 if abs(s1) >= abs(s3) else s3)


def _constraint_planes_from_joint(joint_spec: SubmodelJointSpec) -> tuple[tuple[str, str, float], ...]:
    (xmin, _ymin, zmin), (xmax, ymax, _zmax) = joint_spec.cut_plane_bounds_mm
    planes: list[tuple[str, str, float]] = [
        ("CM_CUT_CHORD_L", "X", float(xmin)),
        ("CM_CUT_CHORD_R", "X", float(xmax)),
        ("CM_CUT_LEG_TOP", "Y", float(ymax)),
    ]
    if joint_spec.joint_kind == "spatial_xz_portal_stay_node":
        planes.append(("CM_CUT_STAY_Z", "Z", float(zmin)))
    return tuple(planes)


def parse_results_summary_and_assess(
    results_summary_text: str,
    joint_spec: SubmodelJointSpec,
    *,
    stress_ratio_r: float = 0.0,
    min_load_results_summary_text: str | None = None,
    use_quadratic_if_available: bool = True,
    reference_screening_only: bool = True,
    custom_sn: CustomSNMaterial | None = None,
    force_equilibrium_tol_n: float = 10.0,
    moment_equilibrium_tol_nmm: float = 10000.0,
) -> SubmodelAssessmentReport:
    """Offline post-processor converting ANSYS 18.0 ``results_summary.txt`` into a sealed report."""
    parsed = parse_results_summary(results_summary_text)

    f_tot = parsed["fsum_total_f_n"]
    m_tot = parsed["fsum_total_m_nmm"]
    max_f_res = max(abs(x) for x in f_tot)
    max_m_res = max(abs(x) for x in m_tot)
    eq_check = ReactionEquilibriumCheck(
        total_force_n=f_tot,
        total_moment_nmm=m_tot,
        primary_force_n=parsed["fsum_primary_f_n"],
        primary_moment_nmm=parsed["fsum_primary_m_nmm"],
        max_force_residual_n=max_f_res,
        max_moment_residual_nmm=max_m_res,
        equilibrium_ok=(
            max_f_res <= float(force_equilibrium_tol_n)
            and max_m_res <= float(moment_equilibrium_tol_nmm)
        ),
        engineering_release=False,
    )

    s04 = _signed_principal(parsed["toe_04t_seqv_s1_s3_mpa"])
    s10 = _signed_principal(parsed["toe_10t_seqv_s1_s3_mpa"])
    has_quad = (
        use_quadratic_if_available
        and "toe_09t_seqv_s1_s3_mpa" in parsed
        and "toe_14t_seqv_s1_s3_mpa" in parsed
    )
    s09 = _signed_principal(parsed["toe_09t_seqv_s1_s3_mpa"]) if has_quad else None
    s14 = _signed_principal(parsed["toe_14t_seqv_s1_s3_mpa"]) if has_quad else None

    hotspot = extrapolate_iiw_hotspot(
        s04,
        s10,
        sigma_09t=s09,
        sigma_14t=s14,
        plate_thickness_mm=joint_spec.plate_thickness_mm,
        peak_xyz_mm=parsed["peak_xyz_mm"],
        peak_seqv_mpa=parsed["peak_seqv_mpa"],
        constraint_planes=_constraint_planes_from_joint(joint_spec),
    )

    hs_a = hotspot.governing_sigma_hs_mpa
    if min_load_results_summary_text is not None:
        parsed_min = parse_results_summary(min_load_results_summary_text)
        min_s04 = _signed_principal(parsed_min["toe_04t_seqv_s1_s3_mpa"])
        min_s10 = _signed_principal(parsed_min["toe_10t_seqv_s1_s3_mpa"])
        min_has_quad = (
            use_quadratic_if_available
            and "toe_09t_seqv_s1_s3_mpa" in parsed_min
            and "toe_14t_seqv_s1_s3_mpa" in parsed_min
        )
        min_hs = extrapolate_iiw_hotspot(
            min_s04,
            min_s10,
            sigma_09t=(
                _signed_principal(parsed_min["toe_09t_seqv_s1_s3_mpa"])
                if min_has_quad
                else None
            ),
            sigma_14t=(
                _signed_principal(parsed_min["toe_14t_seqv_s1_s3_mpa"])
                if min_has_quad
                else None
            ),
            plate_thickness_mm=joint_spec.plate_thickness_mm,
        ).governing_sigma_hs_mpa
        sigma_min = min(hs_a, min_hs)
        sigma_max = max(hs_a, min_hs)
    else:
        r = _require_finite(stress_ratio_r, "stress_ratio_r")
        hs_b = r * hs_a
        sigma_min = min(hs_a, hs_b)
        sigma_max = max(hs_a, hs_b)

    goodman = evaluate_goodman_safety(
        sigma_max,
        sigma_min,
        material_grade=joint_spec.material_grade,
        reference_screening_only=reference_screening_only,
        custom_sn=custom_sn,
    )

    payload_for_seal = {
        "schema": SCHEMA_VERSION,
        "design_id": joint_spec.design_id,
        "structural_graph_sha256": joint_spec.structural_graph_sha256,
        "joint_kind": joint_spec.joint_kind,
        "max_usum_mm": parsed["max_usum_mm"],
        "peak_seqv_mpa": parsed["peak_seqv_mpa"],
        "peak_xyz_mm": parsed["peak_xyz_mm"],
        "reaction_equilibrium": eq_check.to_dict(),
        "hotspot": hotspot.to_dict(),
        "goodman": goodman.to_dict(),
        "units": UNITS_MM_N_MPA_TONNE_S,
        "engineering_release": False,
    }
    report_sha = canonical_sha256(payload_for_seal)

    return SubmodelAssessmentReport(
        schema=SCHEMA_VERSION,
        design_id=joint_spec.design_id,
        structural_graph_sha256=joint_spec.structural_graph_sha256,
        joint_kind=joint_spec.joint_kind,
        max_usum_mm=float(parsed["max_usum_mm"]),
        peak_seqv_mpa=float(parsed["peak_seqv_mpa"]),
        peak_xyz_mm=parsed["peak_xyz_mm"],
        reaction_equilibrium=eq_check,
        hotspot=hotspot,
        goodman=goodman,
        report_sha256=report_sha,
        units=UNITS_MM_N_MPA_TONNE_S,
        engineering_release=False,
    )
