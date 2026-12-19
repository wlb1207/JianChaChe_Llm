"""Calibrated v2 2D Cross-Section Envelope Solver & Provenance-Tagged Diagnostics.

Upgrades legacy frozen envelope_solver.py (which stays untouched for historical SHA-256
reproducibility) by resolving all P0 programmatic audit findings from Stage 1
(stage1_dimension_function_20261211 / stage2_constraint_sources_20261211 /
stage3_bridge_car_overlay_20261211):

  - Q00 (Scope & Standard Boundary): Explicitly states that the structural template derives
    from the enterprise prototype (JC4.2.0, Panlong Liujiang Bridge) and applies to highway
    box-girder scenarios referencing recommended standard JT/T 1430-2022.
  - Q01 (Rail Gauge Lock vs Adaptability): Decouples JT/T 1430 Clause 5.1.1 e) running-mechanism
    adaptability (>=50 mm) from numerical zero and continuous inner-bay compensation.
  - Q02 (End-Tower Access & Elevation): Separates fixed platform (16-花纹板 910x1265),
    vertical-ladder hatch (615x620), and inward entry gangplank (1230x980 / frame 1300x1050);
    keeps collision hard-gated and reports transparent elevation/span advisories without
    fabricating unverified 600/900 mm hard standard thresholds.
  - Q03 (Versioned 2D Proxy Calibration): Incorporates B-Rep measured chord-height vertical &
    lateral shift (+2.002 mm platform Y and +0.708 mm tower inner-S per +1 mm chord_h above
    70 mm, verified against native V3 (4,6, 80x80x5): 7255.34 mm / 9401.53 mm) plus exact
    portal geometry (2026 mm hole-to-base, 280 mm 28b I-beam rail).
  - Q04 (Unified Free-Rail Margin): Unifies free-rail soffit edge margin at 600 mm per side
    and explicitly tags it RESEARCH_ASSUMPTION.
  - Q05/Q06 (Load & Mass Transparency): Preserves exact gravity load values (no silent rounding
    of 1.5 t = 14.71 kN up to 15.0 kN) and explicitly tags surrogate mass scope.

Reuses BridgeCrossSectionInput verbatim from envelope_solver so canonical design_sha256
hashes remain 100% unchanged across desktop, experiments, and CAD/APDL archives.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from fixed_span import fixed_delta, check_delta, layout_spec, NOMINAL_TOL_MM
from design_space_contract import SEARCH, window
from envelope_solver import (
    ARM_ANGLE_DEG,
    BASE_N1,
    BASE_N2,
    BridgeCrossSectionInput,
    HALF_N1_MM,
    JT1430_MIN_TOTAL_LOAD_KN,
    JT1430_WALKWAY_CLEARANCE_MAX_MM,
    JT1430_WALKWAY_CLEARANCE_MIN_MM,
    MASS_BASE_KG,
    MASS_PER_N1_KG,
    MASS_PER_N2_KG,
    STEP_ARM_S_MM,
    STEP_ARM_Y_MM,
    STEP_N1_MM,
    build_bridge_half_polygon,
)

from continuous_envelope import (
    check_inspection_reach as _check_inspection_reach,
    signed_clearance as _signed_clearance_car_to_bridge_v2,
    boarding_review,
)

SOLVER_VERSION = "v2.3-continuous-20261212"

# --- 1. Strictly Separated Provenance Constants ---
# Recommended highway standard (JT/T 1430-2022, active, recommended): conditional rules
JT1430_RAIL_DEVIATION_ADAPTABILITY_MIN_MM = 50.0  # Clause 5.1.1 e): mechanism adaptability, NOT nominal gauge tol
JT1430_RAIL_INSTALL_LATERAL_DEV_MAX_MM = 20.0     # Clause 5.5.3.4: installed rail lateral deviation limit
JT1430_GUARDRAIL_MIN_HEIGHT_MM = 1200.0           # Clause 6.2.2: car platform guardrail min height

# Strict nominal rail gauge alignment tolerance for locked fixed-rail mode (Q01 fix)
NOMINAL_RAIL_GAUGE_MATCH_TOL_MM = NOMINAL_TOL_MM  # Floating-point / unit rounding tolerance only

# Unified research geometric assumptions (explicitly NOT claimed as national standards)
DEFAULT_MIN_COLLISION_CLEARANCE_MM = 150.0
DEFAULT_MAX_REACH_DIST_MM = 3300.0
DEFAULT_TOWER_EDGE_MAX_GAP_MM = 1800.0
ALLOWED_N1, ALLOWED_N2 = window()
DEFAULT_RAIL_EDGE_MARGIN_MM = SEARCH["rail_margin_mm"]  # Unified Q04 free-rail edge margin (G <= Wb - 1200 mm)

# Calibrated B-Rep geometry constants (stage1_dimension_function_20261211)
BASELINE_CHORD_H_MM = 70.0
# Calibrated from native working_mother (4,5, h=70: plat=6590.80, tow_in=8358.58)
# vs native current_v3 (4,6, h=80: plat=7255.34, tow_in=9401.53):
#   d_plat_y = +20.0248 mm for d_chord_h = +10.0 mm -> 2.0025 mm/mm
#   d_tow_in_s = +7.0781 mm for d_chord_h = +10.0 mm -> 0.7078 mm/mm
CHORD_H_TO_PLATFORM_Y_MM_PER_MM = 2.0025
CHORD_H_TO_TOWER_S_MM_PER_MM = 0.7078
CHORD_H_TO_FLOOR_DROP_MM_PER_MM = 1.5755  # 35-花纹板 world Y shift (-18.44 -> -34.19) for +10 mm chord

# Native portal & end-tower component dimensions (stage1 A04-A07, B01-B06, C01-C07)
PORTAL_HOLE_TO_BASE_MM = 2026.0       # B01: 4x Phi52 pin hole centers to H-base bottom
PORTAL_LUG_RADIUS_MM = 65.0           # B05: lug outer radius (2026 + 65 = 2091 mm total portal height)
PORTAL_BASE_WIDTH_S_MM = 800.0        # B06: H-base transverse width along s
PORTAL_FIXED_BASE_Y_MM = -683.0       # Fixed portal bottom relative to 35-花纹板 top (y=0)
PORTAL_MOVING_BASE_Y_MM = -703.0      # Moving portal bottom relative to 35-花纹板 top (y=0)
PORTAL_FIXED_HOLE_Y_MM = 1343.0       # -683 + 2026
PORTAL_MOVING_HOLE_Y_MM = 1323.0      # -703 + 2026
RAIL_28B_HEIGHT_MM = 280.0            # Stage 3 S01 vector extraction: 28b I-beam height
TOWER_POST_HEIGHT_MM = 3370.0         # C06: 桁架3 vertical column height
TOWER_TOP_ABOVE_PLATFORM_MM = 1351.0  # C06: local vertical height from 16-花纹板 to tower top
ENTRY_PLATE_INWARD_REACH_MM = 1319.5  # C03/C04: inward hinged entry plate (1230x980 / frame 1300x1050)
ENTRY_PLATE_FRAME_LEN_MM = 1300.0     # C04: nominal frame outer length along s

# Advisory-only review thresholds (Q02/R07: NEVER hard-reject candidates as pseudo-standards)
ACCESS_ELEVATION_ADVISORY_MM = 1000.0  # Flag engineering access review when |plat_y - deck_top_y| > 1.0 m

RESEARCH_SCOPE_STATEMENT_V2 = (
    "【研究对象与适用边界】本系统基于企业既有单层不可伸缩对称轨行式桥梁检查车结构母型，主弦约 31.891°，踏步特征基准 32°"
    "（盘龙柳江特大桥 JC4.2.0），面向公路箱梁桥梁检查车参数化设计场景，参照现行推荐性行业标准"
    " JT/T 1430-2022 建立条件约束与研究假设；二维包络求解仅作安装与几何预筛查，不替代三维运动扫掠、"
    "完整行走机构、驻车登临通道细部及整机实物试验验收。"
)

CONSTRAINT_PROVENANCE_V2: Dict[str, Dict[str, str]] = {
    "WALKWAY_CLEARANCE_OUT_OF_JT1430": {
        "category": "STANDARD_CONDITIONAL",
        "source": "JT/T 1430-2022 第4.3.2条 表2（推荐性现行行标，1800<=h<=2200 mm）",
    },
    "RATED_LOAD_BELOW_JT1430": {
        "category": "STANDARD_CONDITIONAL",
        "source": "JT/T 1430-2022 第5.1.3条（推荐性现行行标，全车额定载荷>=15 kN）",
    },
    "RAIL_GAUGE_MISMATCH": {
        "category": "USER_TASK_CONSTRAINT",
        "source": f"客户既有固定轨距精确锁定（全距浮点容差 {NOMINAL_TOL_MM:g} mm，50 mm 机构适应能力不用于放宽固定轨距）",
    },
    "RAIL_GAUGE_EXCEEDS_SOFFIT": {
        "category": "RESEARCH_ASSUMPTION",
        "source": f"研究布轨假设（自由布轨每侧距梁底边退距>={DEFAULT_RAIL_EDGE_MARGIN_MM:.0f} mm，统一口径 R06）",
    },
    "BRIDGE_COLLISION": {
        "category": "RESEARCH_ASSUMPTION",
        "source": f"研究二维刚性包络防撞判据（d_min>={DEFAULT_MIN_COLLISION_CLEARANCE_MM:.0f} mm，R03；非三维实体碰撞）",
    },
    "INSPECTION_UNREACHABLE": {
        "category": "RESEARCH_ASSUMPTION",
        "source": f"研究二维人工可达代理判据（d_reach<={DEFAULT_MAX_REACH_DIST_MM:.0f} mm，R04；非人因安全认证）",
    },
    "TOWER_EDGE_MISALIGNED": {
        "category": "RESEARCH_ASSUMPTION",
        "source": f"研究端塔桥边包络代理判据（水平<= {DEFAULT_TOWER_EDGE_MAX_GAP_MM:.0f} mm 且桥面落入端塔竖向包络，R05）",
    },
    "ACCESS_ELEVATION_REVIEW_REQUIRED": {
        "category": "ENGINEERING_ADVISORY",
        "source": "登临标高工程复核提示（依据 JT/T 1430 第6.1.3条及原厂 D05 三构件核对，非强制拒判阈值）",
    },
    "ENTRY_PLATE_SPAN_REVIEW_REQUIRED": {
        "category": "ENGINEERING_ADVISORY",
        "source": f"出入口踏板跨接长度复核提示（实测踏板框长 {ENTRY_PLATE_FRAME_LEN_MM:.0f} mm，非强制拒判阈值）",
    },
}


def get_oem_panlong_reference_bridge() -> BridgeCrossSectionInput:
    """Return the OEM Panlong Liujiang S01 vector-extracted reference cross-section (DEV REFERENCE ONLY).

    Coordinates from stage3_bridge_car_overlay_20261211/图面说明与待确认事项.md:
      - Bottom flat width between web feet: 6600 mm
      - Outer deck width: 16200 mm (inner curb 15000 mm; web top ~14600 mm sloped belly)
      - Main girder outer-bottom to deck-centerline height: 4500 mm
      - Nominal rail center spacing: 4200 mm (28b I-beam)
      - Original drawing '~2000' vertical projection: 2027.2 mm
    """
    return BridgeCrossSectionInput(
        name="OEM_Panlong_JC420_Reference",
        bottom_width_mm=6600.0,
        web_top_width_mm=14600.0,
        deck_total_width_mm=16200.0,
        girder_height_mm=4500.0,
        wing_root_thick_mm=1500.0,
        wing_tip_thick_mm=1400.0,
        is_streamlined_box=False,
        rail_mode="fixed",
        rail_gauge_mm=4200.0,
        walkway_to_soffit_mm=2027.2,
        rated_load_kn=15.69064,
        inspection_targets=["soffit", "web", "wing_soffit"],
    )


def build_car_half_geometry_v2(n1: int, n2: int, chord_h_mm: float = BASELINE_CHORD_H_MM, inner_delta_mm: float = 0.0, arm_delta_mm: float = 0.0, *, custom_outer_flat_mm: float = 0., portal7_offset_mm: float = 0.) -> Dict[str, Any]:
    """Calibrated v2 right-half 2D car geometry with chord-height sensitivity & explicit sub-assemblies.

    Coordinates (s, y) in mm relative to 35-花纹板 mid-walkway top surface (y=0) and symmetry plane (s=0).
    """
    check_delta(n1,n2,inner_delta_mm)
    d1 = n1 - BASE_N1
    d2 = n2 - BASE_N2 + arm_delta_mm / 1220.
    dh = float(chord_h_mm) - BASELINE_CHORD_H_MM

    rail_s = 2100.0 + (HALF_N1_MM * d1 + inner_delta_mm)
    gauge = 2.0 * rail_s
    from design_space_contract import flat_topology
    tag = flat_topology(custom_outer_flat_mm)
    # Everything outboard of the pins (including the stair entrance)
    # moves as one. Keep the hanger plate centres and portal fixed.
    outboard = HALF_N1_MM*d1 + inner_delta_mm + custom_outer_flat_mm

    # Chord-height derived elevation & lateral shifts calibrated to native V3 (4,6, h=80 -> +20.02 Y, +7.08 S)
    dy_plat_chord = CHORD_H_TO_PLATFORM_Y_MM_PER_MM * dh
    ds_tow_chord = CHORD_H_TO_TOWER_S_MM_PER_MM * dh
    dy_mid_top_chord = dh  # Upper chord outer face grows with chord_h

    mid_top_s = 2830.4 + outboard
    mid_top_y = 1151.8 + dy_mid_top_chord
    arm_top_in = (3148.3 + outboard, 1302.6 + dy_mid_top_chord)
    arm_top_out = (
        8279.7 + outboard + STEP_ARM_S_MM * d2 + ds_tow_chord,
        4531.9 + STEP_ARM_Y_MM * d2 + dy_plat_chord,
    )
    tow_in_s = 8358.6 + outboard + STEP_ARM_S_MM * d2 + ds_tow_chord
    tow_y_lo = 4571.8 + STEP_ARM_Y_MM * d2 + dy_plat_chord
    tow_y_hi = 7941.8 + STEP_ARM_Y_MM * d2 + dy_plat_chord

    inner_steel_polyline = [
        (0.0, mid_top_y), (mid_top_s, mid_top_y), arm_top_in, arm_top_out,
        (tow_in_s, tow_y_lo), (tow_in_s, tow_y_hi),
    ]

    arm_bot_in = (3993.6 + outboard, -55.9)
    arm_bot_out = (
        9443.4 + outboard + STEP_ARM_S_MM * d2 + ds_tow_chord,
        3371.5 + STEP_ARM_Y_MM * d2 + dy_plat_chord,
    )
    tow_out_s = tow_in_s + 1000.0
    outer_steel_polyline = [
        (0.0, -518.0),
        (round(3287.5 + outboard, 2), -518.0),
        (round(arm_bot_in[0], 2), round(arm_bot_in[1], 2)),
        (round(arm_bot_out[0], 2), round(arm_bot_out[1], 2)),
        (round(tow_out_s, 2), round(tow_y_lo, 2)),
        (round(tow_out_s, 2), round(tow_y_hi, 2)),
        (round(tow_in_s, 2), round(tow_y_hi, 2)),
    ]

    # Standing surfaces (explicitly separating 3 distinct end-tower assemblies per Stage 1 C01-C04)
    walk_s_end = 3970.0 + outboard
    stair_start = (4130.7 + outboard, 343.3)
    stair_end = (
        8891.4 + outboard + STEP_ARM_S_MM * d2 + ds_tow_chord,
        3304.8 + STEP_ARM_Y_MM * d2 + dy_plat_chord,
    )
    plat_y = 6590.8 + STEP_ARM_Y_MM * d2 + dy_plat_chord
    plat_s_in = tow_in_s + 50.0
    plat_s_out = tow_in_s + 960.0
    entry_plate_s_tip = tow_in_s - ENTRY_PLATE_INWARD_REACH_MM

    standing_segments = [
        ((0.0, 0.0), (walk_s_end, 0.0)),
        (stair_start, stair_end),
        ((plat_s_in, plat_y), (plat_s_out, plat_y)),
        ((tow_in_s + 300.0, stair_end[1]), (tow_in_s + 300.0, plat_y)),
    ]

    # Explicit portal frame geometry (right half: fixed portal at +rail_s; mirrored left is moving portal)
    # Native V3 (4,6, h=80): floor_top_y=-34.1925, fixed_portal_base_y=-707.1925 -> relative -673.00 mm (+1.0 * dh)
    portal_half_w = PORTAL_BASE_WIDTH_S_MM * 0.5
    from portal_interface import offset_for
    if portal7_offset_mm and portal7_offset_mm != offset_for(chord_h_mm):
        raise ValueError("Portal height does not match chord depth")
    portal_base_y = PORTAL_FIXED_BASE_Y_MM + 1.0 * dh - portal7_offset_mm
    portal_hole_y = portal_base_y + PORTAL_HOLE_TO_BASE_MM
    portal_lug_top_y = portal_hole_y + PORTAL_LUG_RADIUS_MM

    est_mass_kg = round(MASS_BASE_KG + MASS_PER_N1_KG * (d1 + 2*(inner_delta_mm+custom_outer_flat_mm)/STEP_N1_MM) + MASS_PER_N2_KG * d2, 1)
    true_w = round(18886.7 + STEP_N1_MM * d1 + 2*(inner_delta_mm+custom_outer_flat_mm) + 2.0 * STEP_ARM_S_MM * d2 + 2.0 * ds_tow_chord, 1)
    true_h = round(8644.8 + STEP_ARM_Y_MM * d2 + dy_plat_chord + portal7_offset_mm, 1)

    return {
        "solver_version": SOLVER_VERSION,
        "n1": n1,
        "n2": n2,
        "chord_h_mm": float(chord_h_mm),
        "rail_gauge_mm": gauge,
        "rail_s_mm": rail_s,
        **({"custom_outer_flat_mm":custom_outer_flat_mm, "topology_tag":tag,
            "mass_basis":"length estimate only, connectors not designed"} if custom_outer_flat_mm else {}),
        "lug_top_y_mm": round(portal_lug_top_y, 2),
        **({"portal7_offset_mm":portal7_offset_mm} if portal7_offset_mm else {}),
        "portal_hole_y_mm": round(portal_hole_y, 2),
        "portal_bot_y_mm": round(portal_base_y, 2),
        "portal_half_rect_mm": {
            "s_min": rail_s - portal_half_w,
            "s_max": rail_s + portal_half_w,
            "y_base": round(portal_base_y, 2),
            "y_hole": round(portal_hole_y, 2),
            "y_lug_top": round(portal_lug_top_y, 2),
            "hole_to_base_mm": PORTAL_HOLE_TO_BASE_MM,
        },
        "end_tower_components_mm": {
            "fixed_platform_16": {
                "y": round(plat_y, 2),
                "s_in": round(plat_s_in, 2),
                "s_out": round(plat_s_out, 2),
                "dims_xyz": [1265.0, 4.0, 910.0],
            },
            "hatch_door": {
                "dims_xyz": [615.0, 4.0, 620.0],
                "note": "竖直爬梯口小翻盖门（原始母型负s侧低4mm，非桥面跳板）",
            },
            "entry_plate": {
                "y": round(plat_y, 2),
                "s_tip_inward": round(entry_plate_s_tip, 2),
                "s_hinge": round(tow_in_s, 2),
                "dims_xyz": [980.0, 4.0, 1230.0],
                "frame_len_mm": ENTRY_PLATE_FRAME_LEN_MM,
            },
            "tower_top_y": round(tow_y_hi, 2),
            "tower_top_above_platform_mm": TOWER_TOP_ABOVE_PLATFORM_MM,
        },
        "inner_steel_polyline": inner_steel_polyline,
        "outer_steel_polyline": outer_steel_polyline,
        "standing_segments": standing_segments,
        "true_width_mm": true_w,
        "true_height_mm": true_h,
        "cantilever_len_mm": round(tow_out_s - rail_s, 1),
        "est_mass_kg": est_mass_kg,
        "mass_basis": "ESTIMATED_Q355B_SURROGATE_ONLY",
        "geometry_proxy_meta": {
            "calibration_version": SOLVER_VERSION,
            "chord_h_mm": float(chord_h_mm),
            "platform_y_adjustment_mm": round(dy_plat_chord, 2),
            "tower_s_adjustment_mm": round(ds_tow_chord, 2),
            "reference_models": ["working_mother (4,5, h=70)", "current_v3 (4,6, h=80)"],
        },
    }


def _tag_violation(code: str, detail: str, violation_mm: float, conflict_point: Optional[List[float]] = None) -> Dict[str, Any]:
    prov = CONSTRAINT_PROVENANCE_V2.get(code, {"category": "RESEARCH_ASSUMPTION", "source": "研究判据"})
    rec: Dict[str, Any] = {
        "code": code,
        "category": prov["category"],
        "standard": prov["source"],
        "detail": detail,
        "violation_mm": round(float(violation_mm), 6),
    }
    if conflict_point is not None:
        rec["conflict_point_mm"] = conflict_point
    return rec


def solve_cross_section_v2(
    inp: BridgeCrossSectionInput,
    chord_h_mm: float = BASELINE_CHORD_H_MM,
    fixed_rail_match_tol_mm: float = NOMINAL_RAIL_GAUGE_MATCH_TOL_MM,
    rail_edge_margin_mm: float = DEFAULT_RAIL_EDGE_MARGIN_MM,
    allow_compensation: bool = True,
    *, search_options=None, arm_delta_mm=0., outline=None, confirmation=None,
    custom_outer_flat_mm=0., portal7_offset_mm=0.,
) -> Dict[str, Any]:
    """Strict 3-state deterministic v2 solver with provenance-tagged constraints & access advisories."""
    if outline is not None or confirmation is not None or custom_outer_flat_mm or portal7_offset_mm:
        from design_search import candidate_layouts
        spec = dict(chord_h_mm=chord_h_mm, arm_delta_mm=arm_delta_mm,
                    custom_outer_flat_mm=custom_outer_flat_mm, portal7_offset_mm=portal7_offset_mm)
        if outline is not None:
            spec["outline"] = outline
        if confirmation is not None:
            spec["confirmation"] = confirmation
        return candidate_layouts(inp, spec, compensation=allow_compensation,
                                 search_options=search_options, fixed_tolerance=fixed_rail_match_tol_mm,
                                 rail_margin=rail_edge_margin_mm)
    # --- State 1: Input Completeness Check ---
    missing: List[Dict[str, str]] = []
    if inp.bottom_width_mm is None:
        missing.append({"field": "bottom_width_mm", "prompt": "请提供桥梁箱梁底板全宽（mm 或 m）"})
    if inp.deck_total_width_mm is None:
        missing.append({"field": "deck_total_width_mm", "prompt": "请提供桥面总宽（含双侧翼缘悬臂，mm 或 m）"})
    if not inp.is_streamlined_box and inp.web_top_width_mm is None:
        missing.append({"field": "web_top_width_mm", "prompt": "请提供斜腹板顶宽/翼缘根部全宽（mm 或 m）"})
    if inp.girder_height_mm is None:
        missing.append({"field": "girder_height_mm", "prompt": "请提供箱梁梁高（mm 或 m）"})
    if inp.walkway_to_soffit_mm is None:
        missing.append({"field": "walkway_to_soffit_mm", "prompt": "请提供轨道安装标高或踏板至梁底面净高要求（JT/T 1430-2022 表2规定为 1.8~2.2 m）"})
    if inp.rail_mode not in ("fixed", "free"):
        missing.append({"field": "rail_mode", "prompt": "请明确桥底是否已有既有固定轨道（fixed）或新建自由布轨（free）"})
    elif inp.rail_mode == "fixed" and inp.rail_gauge_mm is None:
        missing.append({"field": "rail_gauge_mm", "prompt": "既有轨道模式下必须提供既有轨道中心距/轨距（mm 或 m）"})
    if inp.rated_load_kn is None:
        missing.append({"field": "rated_load_kn", "prompt": "请提供整车额定载荷要求（JT/T 1430-2022 第5.1.3条规定不应小于 15 kN）"})
    if not inp.inspection_targets:
        missing.append({"field": "inspection_targets", "prompt": "请明确需要检修的目标区域（如梁底 soffit、斜腹板 web、翼缘底面 wing_soffit）"})

    elif any(k not in ("soffit", "web", "wing_soffit") for k in inp.inspection_targets):
        missing.append({"field": "inspection_targets", "prompt": "存在未识别的检修区域，请核对梁底、腹板或翼缘底面"})
    for field in ("bottom_width_mm", "deck_total_width_mm", "web_top_width_mm", "girder_height_mm",
                  "wing_root_thick_mm", "wing_tip_thick_mm", "walkway_to_soffit_mm",
                  "rated_load_kn", "min_clearance_mm", "max_reach_mm", "rail_gauge_mm",
                  "nose_tip_height_mm"):
        value = getattr(inp, field)
        if value is None and (field in ("min_clearance_mm", "max_reach_mm") or
                (not inp.is_streamlined_box and field in ("wing_root_thick_mm", "wing_tip_thick_mm"))):
            missing.append({"field": field, "prompt": "请补充断面参数或筛选判据"})
        if value is not None and (type(value) not in (int, float)
                or not math.isfinite(value) or value <= 0):
            missing.append({"field": field, "prompt": "请核对尺寸、载荷或判据，须为有限正数"})
    if not missing:
        height, width = inp.girder_height_mm, inp.deck_total_width_mm
        if inp.bottom_width_mm > width or (not inp.is_streamlined_box and (
                inp.web_top_width_mm > width or max(inp.wing_root_thick_mm, inp.wing_tip_thick_mm) >= height)):
            missing.append({"field":"section_outline", "prompt":"请核实断面宽度及板厚与梁高的关系"})
        if inp.is_streamlined_box and inp.nose_tip_height_mm is not None and inp.nose_tip_height_mm > height:
            missing.append({"field":"nose_tip_height_mm", "prompt":"请核实风嘴相对高度"})
    if missing:
        return {
            "solver_version": SOLVER_VERSION,
            "status": "INPUT_INCOMPLETE",
            "case_name": inp.name,
            "scope_statement": RESEARCH_SCOPE_STATEMENT_V2,
            "missing_fields": missing,
            "candidates": [],
            "message": f"输入信息不足（缺失 {len(missing)} 项关键设计条件），请先补充后再进行断面选型。",
        }

    # --- Global Conditional Standard Gate (JT/T 1430-2022) ---
    global_violations: List[Dict[str, Any]] = []
    if not (JT1430_WALKWAY_CLEARANCE_MIN_MM <= inp.walkway_to_soffit_mm <= JT1430_WALKWAY_CLEARANCE_MAX_MM):
        err = min(
            abs(inp.walkway_to_soffit_mm - JT1430_WALKWAY_CLEARANCE_MIN_MM),
            abs(inp.walkway_to_soffit_mm - JT1430_WALKWAY_CLEARANCE_MAX_MM),
        )
        global_violations.append(_tag_violation(
            "WALKWAY_CLEARANCE_OUT_OF_JT1430",
            f"踏板至梁底净高 h={inp.walkway_to_soffit_mm:.1f} mm 超出 JT/T 1430-2022 表2 范围 [1800, 2200] mm",
            err,
        ))
    if inp.rated_load_kn < JT1430_MIN_TOTAL_LOAD_KN:
        global_violations.append(_tag_violation(
            "RATED_LOAD_BELOW_JT1430",
            f"额定总载荷 {inp.rated_load_kn:.3f} kN 低于 JT/T 1430-2022 第5.1.3条 下限 15.0 kN（保留原始换算值，未擅自补齐）",
            JT1430_MIN_TOTAL_LOAD_KN - inp.rated_load_kn,
        ))
    if global_violations:
        return {
            "solver_version": SOLVER_VERSION,
            "status": "INFEASIBLE_IN_TEMPLATE",
            "case_name": inp.name,
            "scope_statement": RESEARCH_SCOPE_STATEMENT_V2,
            "global_violations": global_violations,
            "candidates": [],
            "nearest_miss": None,
        }

    bridge_poly, bridge_segs = build_bridge_half_polygon(inp)

    feasible: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []

    axis1, axis2 = window(search_options)
    for n1 in axis1:
        for n2 in axis2:
            delta=fixed_delta(n1,n2,inp) if allow_compensation else 0.0
            car = build_car_half_geometry_v2(n1, n2, chord_h_mm=chord_h_mm, inner_delta_mm=delta, arm_delta_mm=arm_delta_mm)
            violations: List[Dict[str, Any]] = []
            advisories: List[Dict[str, Any]] = []

            # 1. Rail Gauge Constraint (Q01 fixed: strict nominal match, decoupled from 50 mm adaptability!)
            if inp.rail_mode == "fixed":
                g_err = abs(car["rail_gauge_mm"] - float(inp.rail_gauge_mm))
                if g_err > fixed_rail_match_tol_mm:
                    violations.append(_tag_violation(
                        "RAIL_GAUGE_MISMATCH",
                        (
                            f"车体名义轨距 {car['rail_gauge_mm']:.12g} mm 与客户锁定轨距 {inp.rail_gauge_mm:.12g} mm "
                            f"全距偏差 {g_err:g} mm > 浮点容差 {fixed_rail_match_tol_mm:g} mm（单侧错位 {g_err * 0.5:g} mm。"
                            "注：50 mm 为机构偏差适应能力下限，不用于放宽固定轨距）"
                        ),
                        g_err - fixed_rail_match_tol_mm,
                    ))
            else:
                g_err = 0.0
                max_free_gauge = float(inp.bottom_width_mm) - 2.0 * rail_edge_margin_mm
                if car["rail_gauge_mm"] > max_free_gauge:
                    violations.append(_tag_violation(
                        "RAIL_GAUGE_EXCEEDS_SOFFIT",
                        f"推荐轨距 {car['rail_gauge_mm']:.0f} mm 超出梁底有效布轨宽度 {max_free_gauge:.0f} mm（每侧退距 {rail_edge_margin_mm:.0f} mm）",
                        car["rail_gauge_mm"] - max_free_gauge,
                    ))

            # 2. Bridge-to-Car 2D Rigid Envelope Collision Check (R03)
            min_clr, clr_car_pt, clr_br_pt = _signed_clearance_car_to_bridge_v2(
                car["inner_steel_polyline"], bridge_poly
            )
            if min_clr + 1e-9 < inp.min_clearance_mm:
                violations.append(_tag_violation(
                    "BRIDGE_COLLISION",
                    (
                        f"二维桥-车最小净距 {min_clr:.6f} mm < {inp.min_clearance_mm:g} mm"
                        + ("（二维投影碰撞交叠）" if min_clr < 0 else "（净距不足）")
                        + f"，最险点位于桥体 (s={clr_br_pt[0]:.2f}, y={clr_br_pt[1]:.2f}) mm"
                    ),
                    inp.min_clearance_mm - min_clr,
                    list(clr_br_pt),
                ))

            # 3. 2D Inspection Reachability Proxy (R04)
            worst_reach, reach_zone, reach_pt, per_zone = _check_inspection_reach(
                bridge_segs, inp.inspection_targets, car["standing_segments"]
            )
            if worst_reach > inp.max_reach_mm:
                violations.append(_tag_violation(
                    "INSPECTION_UNREACHABLE",
                    f"{reach_zone} 区域最远检修点 (s={reach_pt[0]:.2f}, y={reach_pt[1]:.2f}) mm 距最近作业面 {worst_reach:.6f} mm > {inp.max_reach_mm:g} mm",
                    worst_reach - inp.max_reach_mm,
                    list(reach_pt),
                ))

            # 4. End-Tower Envelope & Transparent Boarding Advisories (Q02 / R05 / R07)
            tow_in_s = car["inner_steel_polyline"][-1][0]
            tow_y_lo = car["inner_steel_polyline"][-2][1]
            tow_y_hi = car["inner_steel_polyline"][-1][1]
            plat_y = car["standing_segments"][2][0][1]
            deck_half = float(inp.deck_total_width_mm) * 0.5
            deck_top_y = float(inp.walkway_to_soffit_mm) + float(inp.girder_height_mm)
            tower_edge_gap = tow_in_s - deck_half
            plat_minus_deck = round(plat_y - deck_top_y, 1)
            tow_top_minus_deck = round(tow_y_hi - deck_top_y, 1)

            if tower_edge_gap > DEFAULT_TOWER_EDGE_MAX_GAP_MM:
                violations.append(_tag_violation(
                    "TOWER_EDGE_MISALIGNED",
                    f"端塔内立柱 s={tow_in_s:.1f} mm 超出桥面外缘 s={deck_half:.1f} mm 达 {tower_edge_gap:.1f} mm (> {DEFAULT_TOWER_EDGE_MAX_GAP_MM:.0f} mm)",
                    tower_edge_gap - DEFAULT_TOWER_EDGE_MAX_GAP_MM,
                    [round(deck_half, 1), round(deck_top_y, 1)],
                ))
            elif not (tow_y_lo - 500.0 <= deck_top_y <= tow_y_hi):
                v_mm = max((tow_y_lo - 500.0) - deck_top_y, deck_top_y - tow_y_hi)
                violations.append(_tag_violation(
                    "TOWER_EDGE_MISALIGNED",
                    f"桥面顶标高 y={deck_top_y:.1f} mm 超出端塔竖向包络区 [{tow_y_lo - 500.0:.1f}, {tow_y_hi:.1f}] mm",
                    v_mm,
                    [round(deck_half, 1), round(deck_top_y, 1)],
                ))

            # Transparent Q02 engineering advisories (informational; NOT pseudo-standard hard rejections!)
            if abs(plat_minus_deck) > ACCESS_ELEVATION_ADVISORY_MM:
                direction = "高于" if plat_minus_deck > 0 else "低于"
                advisories.append(_tag_violation(
                    "ACCESS_ELEVATION_REVIEW_REQUIRED",
                    (
                        f"固定端平台 (y={plat_y:.0f} mm) {direction}桥面顶面 (y={deck_top_y:.0f} mm) "
                        f"{abs(plat_minus_deck):.0f} mm（端塔顶相对桥面 {tow_top_minus_deck:+.0f} mm）；"
                        "依据 JT/T 1430 第6.1.3条，驻车登临路径、出入口踏板展开及是否需调整端塔高度须另行工程确认。"
                    ),
                    abs(plat_minus_deck),
                    [round(deck_half, 1), round(deck_top_y, 1)],
                ))
            if tower_edge_gap > ENTRY_PLATE_FRAME_LEN_MM:
                advisories.append(_tag_violation(
                    "ENTRY_PLATE_SPAN_REVIEW_REQUIRED",
                    (
                        f"端塔内立柱至桥面外缘水平间隙 {tower_edge_gap:.0f} mm 超过原厂出入口踏板框长 "
                        f"{ENTRY_PLATE_FRAME_LEN_MM:.0f} mm，须另核驻车专用登临桥或加长踏板。"
                    ),
                    tower_edge_gap - ENTRY_PLATE_FRAME_LEN_MM,
                    [round(deck_half, 1), round(deck_top_y, 1)],
                ))

            eval_rec = {
                "solver_version": SOLVER_VERSION,
                "n1": n1,
                "n2": n2,
                "chord_h_mm": float(chord_h_mm),
                "rail_gauge_mm": car["rail_gauge_mm"],
                "fixed_span": layout_spec(n1,n2,delta),
                "rail_gauge_err_mm": round(g_err, 1),
                "true_width_mm": car["true_width_mm"],
                "true_height_mm": car["true_height_mm"],
                "cantilever_len_mm": car["cantilever_len_mm"],
                "jt1430_mid_defl_limit_mm": round(car["rail_gauge_mm"] / 800.0, 2),
                "jt1430_cant_defl_limit_mm": round(car["cantilever_len_mm"] / 400.0, 2),
                "est_mass_kg": car["est_mass_kg"],
                "mass_basis": car["mass_basis"],
                "min_clearance_mm": min_clr,
                "clearance_point_bridge_mm": list(clr_br_pt),
                "clearance_point_car_mm": list(clr_car_pt),
                "clearance_basis": "SEGMENT_DISTANCE" if min_clr > 0 else "CONTACT_OR_APPROX_OVERLAP",
                "boarding_review": boarding_review(tower_edge_gap, plat_y - deck_top_y),
                "review_near_clearance_limit": abs(min_clr - inp.min_clearance_mm) <= 1.0,
                "worst_reach_mm": worst_reach,
                "worst_reach_zone": reach_zone,
                "worst_reach_point_mm": list(reach_pt),
                "per_zone_reach_mm": per_zone,
                "tower_edge_gap_mm": tower_edge_gap,
                "fixed_platform_y_mm": round(plat_y, 2),
                "deck_top_y_mm": round(deck_top_y, 1),
                "platform_minus_deck_y_mm": plat_minus_deck,
                "tower_top_minus_deck_y_mm": tow_top_minus_deck,
                "violations": violations,
                "advisories": advisories,
            }
            if not violations:
                feasible.append(eval_rec)
            else:
                rejected.append(eval_rec)

    if feasible:
        feasible.sort(key=lambda x: (x["est_mass_kg"], x["worst_reach_mm"]))
        return {
            "solver_version": SOLVER_VERSION,
            "status": "CANDIDATES_FOUND",
            "case_name": inp.name,
            "scope_statement": RESEARCH_SCOPE_STATEMENT_V2,
            "evaluated_total": len(axis1) * len(axis2),
            "feasible_count": len(feasible),
            "recommended": feasible[0],
            "candidates": feasible,
            "next_stage": "3D_CAD_AND_APDL_VERIFICATION",
        }

    def miss_score(r: Dict[str, Any]) -> Tuple[int, float]:
        rail_bad = 1 if any(v["code"].startswith("RAIL_GAUGE") for v in r["violations"]) else 0
        tot_viol = sum(float(v.get("violation_mm", 9999.0)) for v in r["violations"])
        return (rail_bad, tot_viol)

    rejected.sort(key=miss_score)
    return {
        "solver_version": SOLVER_VERSION,
        "status": "INFEASIBLE_IN_TEMPLATE",
        "case_name": inp.name,
        "scope_statement": RESEARCH_SCOPE_STATEMENT_V2,
        "evaluated_total": len(axis1) * len(axis2),
        "feasible_count": 0,
        "candidates": [],
        "nearest_miss": rejected[0],
        "top_3_nearest_misses": rejected[:3],
    }


# Alias for drop-in compatibility with shared controller & search modules
solve_cross_section = solve_cross_section_v2
build_car_half_geometry = build_car_half_geometry_v2


if __name__ == "__main__":
    # Quick built-in self-check against Stage 1 native measurements & P0 fixes
    g_base = build_car_half_geometry_v2(4, 5, chord_h_mm=70.0)
    assert abs(g_base["end_tower_components_mm"]["fixed_platform_16"]["y"] - 6590.80) < 0.05
    g_v3 = build_car_half_geometry_v2(4, 6, chord_h_mm=80.0)
    assert abs(g_v3["end_tower_components_mm"]["fixed_platform_16"]["y"] - 7255.34) < 0.05
    assert abs(g_v3["inner_steel_polyline"][-1][0] - 9401.53) < 0.05
    oem_res = solve_cross_section_v2(get_oem_panlong_reference_bridge())
    assert oem_res["status"] == "CANDIDATES_FOUND"
    assert oem_res["recommended"]["n1"] == 4 and oem_res["recommended"]["n2"] == 5
    assert abs(oem_res["recommended"]["platform_minus_deck_y_mm"]) < 100.0
    assert not oem_res["recommended"]["advisories"]
    print("PASS envelope_solver_v2 self-check:", oem_res["recommended"]["n1"], oem_res["recommended"]["n2"],
          "plat-deck=", oem_res["recommended"]["platform_minus_deck_y_mm"], "mm")
