"""Offline deterministic pytest suite for ``deep_span.l4_steering``.

Covers >= 8 realistic Chinese/English mid-iteration engineering change orders,
partial structural zone locks, supply-chain blacklist & material substitutions,
pre-solver conflict detection & human-authorization escalation, multi-objective
5-axis re-weighting, SteeringDiffCard determinism, chained session receipts,
permanent ``engineering_release=False``, zero heavy imports, and strict vendor
neutrality.
"""

from __future__ import annotations

import ast
import dataclasses
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

from IntelligentDesignEngine.deep_span.l4_steering import (
    BROADBAND_ACCELERANCE_UNIT,
    CANONICAL_MATERIAL_GRADES,
    DEFAULT_OBJECTIVE_WEIGHTS,
    ENGINEERING_RELEASE,
    FACADE_OBJECTIVE_AXES,
    M1_CANONICAL_ZONES,
    OBJECTIVE_AXES,
    STATUS_NEEDS_USER_DECISION,
    STATUS_PENDING_AUTH,
    STATUS_READY,
    CatalogBlacklistEntry,
    DynamicConstraintOverride,
    SteeringConflict,
    SteeringDeltaContract,
    SteeringDiffCard,
    SteeringSessionReceipt,
    TemporaryObstacleSpec,
    ZoneLockMask,
    apply_steering_to_candidates,
    compile_steering_instruction,
    detect_steering_conflicts,
    map_steering_zones_to_m1_zones,
    normalize_material_grade,
    normalize_objective_weights,
    normalize_web_topology,
    run_steering_turn,
    to_facade_objective_weights,
)


# ---------------------------------------------------------------------------
# Realistic Baseline & Candidate Pool Fixtures (Vendor-Neutral)
# ---------------------------------------------------------------------------

def _baseline_design() -> dict:
    return {
        "design_id": "BASE-SPAN24-001",
        "zones": {
            "framing_mode": "fish_belly",
            "brace_topology": "warren",
            "portal_stays": "spatial_xz",
            "outer_chord": "RHS_160x80x10",
            "inner_chord": "RHS_140x80x8",
            "web_bracing": "RHS_100x60x6",
            "tower_column": "BOX_260x220x12",
            "walkway_deck": "Q355B",
            "interface_lock": "RAIL_BOARDING_LOCKED",
        },
        "materials": {
            "primary_truss": "Q355B",
            "outer_chord": "Q355B",
            "walkway_deck": "Q355B",
            "tower_column": "Q355B",
        },
        "metrics": {
            "wheel_load_kn": 12.4,
            "broadband_acc_2pct": 5.65,
            "broadband_acc_1pct": 6.40,
            "max_stress_mpa": 238.0,
            "strength_util": 0.78,
            "buckling_lambda": 2.65,
            "deflection_ratio": 0.84,
            "min_clearance_mm": 120.0,
            "cost_cny": 400000.0,
            "leadtime_days": 28.0,
            "mass_kg": 18800.0,
        },
        "obstacle_clearances_mm": {
            "right_tower_under": 420.0,
            "left_side": 1650.0,
        },
    }


def _candidate_pool() -> list[dict]:
    return [
        {
            # Keeps fish_belly + spatial_xz, replaces RHS_160 with RHS_180x100x8,
            # AL6082_T6 walkway, passes wheel <= 11.5, bb2 <= 5.5, bb1 <= 6.0,
            # stress <= 220, right_tower_under >= 500, left_side >= 1850, cost -9%.
            "design_id": "CAND-BALANCED-A",
            "zones": {
                "framing_mode": "fish_belly",
                "brace_topology": "warren",
                "portal_stays": "spatial_xz",
                "outer_chord": "RHS_180x100x8",
                "inner_chord": "RHS_140x80x8",
                "web_bracing": "RHS_100x60x6",
                "tower_column": "BOX_260x220x12",
                "walkway_deck": "6082-T6",
                "interface_lock": "RAIL_BOARDING_LOCKED",
            },
            "materials": {
                "primary_truss": "Q355B",
                "outer_chord": "Q355B",
                "walkway_deck": "6082-T6",
                "tower_column": "Q355B",
            },
            "metrics": {
                "wheel_load_kn": 11.2,
                "broadband_acc_2pct": 5.10,
                "broadband_acc_1pct": 5.85,
                "max_stress_mpa": 212.0,
                "strength_util": 0.71,
                "buckling_lambda": 2.95,
                "deflection_ratio": 0.76,
                "min_clearance_mm": 165.0,
                "cost_cny": 362000.0,
                "leadtime_days": 21.0,
                "mass_kg": 17650.0,
            },
            "obstacle_clearances_mm": {
                "right_tower_under": 540.0,
                "left_side": 1920.0,
            },
        },
        {
            # Ultra-stiff & safe candidate (higher cost/leadtime, heavier)
            "design_id": "CAND-STIFF-B",
            "zones": {
                "framing_mode": "fish_belly",
                "brace_topology": "x_brace",
                "portal_stays": "spatial_xz",
                "outer_chord": "BOX_160x100x8",
                "inner_chord": "RHS_150x100x8",
                "web_bracing": "RHS_120x80x6",
                "tower_column": "BOX_280x240x12",
                "walkway_deck": "6082-T6",
                "interface_lock": "RAIL_BOARDING_LOCKED",
            },
            "materials": {
                "primary_truss": "Q355B",
                "outer_chord": "Q355B",
                "walkway_deck": "6082-T6",
                "tower_column": "Q355B",
            },
            "metrics": {
                "wheel_load_kn": 11.4,
                "broadband_acc_2pct": 4.15,
                "broadband_acc_1pct": 5.10,
                "max_stress_mpa": 182.0,
                "strength_util": 0.60,
                "buckling_lambda": 3.55,
                "deflection_ratio": 0.62,
                "min_clearance_mm": 180.0,
                "cost_cny": 392000.0,
                "leadtime_days": 30.0,
                "mass_kg": 19200.0,
            },
            "obstacle_clearances_mm": {
                "right_tower_under": 560.0,
                "left_side": 1960.0,
            },
        },
        {
            # Lightweight & low-cost candidate, still compliant with locks & obstacles
            "design_id": "CAND-ECON-LIGHT-C",
            "zones": {
                "framing_mode": "fish_belly",
                "brace_topology": "warren",
                "portal_stays": "spatial_xz",
                "outer_chord": "RHS_150x100x10",
                "inner_chord": "RHS_130x70x8",
                "web_bracing": "RHS_90x60x6",
                "tower_column": "BOX_240x200x10",
                "walkway_deck": "6082-T6",
                "interface_lock": "RAIL_BOARDING_LOCKED",
            },
            "materials": {
                "primary_truss": "Q355B",
                "outer_chord": "Q355B",
                "walkway_deck": "6082-T6",
                "tower_column": "Q355B",
            },
            "metrics": {
                "wheel_load_kn": 10.7,
                "broadband_acc_2pct": 5.42,
                "broadband_acc_1pct": 5.96,
                "max_stress_mpa": 218.0,
                "strength_util": 0.76,
                "buckling_lambda": 2.52,
                "deflection_ratio": 0.83,
                "min_clearance_mm": 150.0,
                "cost_cny": 348000.0,
                "leadtime_days": 18.0,
                "mass_kg": 16400.0,
            },
            "obstacle_clearances_mm": {
                "right_tower_under": 510.0,
                "left_side": 1870.0,
            },
        },
        {
            # Violates fish_belly lock (changed to uniform) and still uses blacklisted RHS_160x80x10
            "design_id": "CAND-VIOLATE-LOCK-BL-D",
            "zones": {
                "framing_mode": "uniform",
                "brace_topology": "pratt",
                "portal_stays": "transverse_x",
                "outer_chord": "RHS_160x80x10",
                "inner_chord": "RHS_140x80x8",
                "web_bracing": "RHS_100x60x6",
                "tower_column": "BOX_260x220x12",
                "walkway_deck": "Q355B",
                "interface_lock": "RAIL_BOARDING_LOCKED",
            },
            "materials": {
                "primary_truss": "Q355B",
                "outer_chord": "Q355B",
                "walkway_deck": "Q355B",
                "tower_column": "Q355B",
            },
            "metrics": {
                "wheel_load_kn": 11.9,
                "broadband_acc_2pct": 5.75,
                "broadband_acc_1pct": 6.45,
                "max_stress_mpa": 245.0,
                "strength_util": 0.82,
                "buckling_lambda": 2.40,
                "deflection_ratio": 0.88,
                "min_clearance_mm": 110.0,
                "cost_cny": 340000.0,
                "leadtime_days": 17.0,
                "mass_kg": 16200.0,
            },
            "obstacle_clearances_mm": {
                "right_tower_under": 400.0,
                "left_side": 1600.0,
            },
        },
    ]


# ---------------------------------------------------------------------------
# 1-8+: Realistic Chinese & English Mid-Iteration Engineering Change Orders
# ---------------------------------------------------------------------------

def test_order_01_partial_locks_cn_and_en() -> None:
    """Change order 1: Chinese + English partial structural locks preserve frozen zones."""
    base = _baseline_design()
    pool = _candidate_pool()

    c_cn = compile_steering_instruction(
        "锁死主桁鱼腹外形，保留当前门架斜撑",
        baseline_design=base,
    )
    assert c_cn.decision_status == STATUS_READY
    assert c_cn.engineering_release is False
    assert c_cn.verify_seal()
    assert "framing_mode" in c_cn.zone_lock_mask.locked_zones
    assert "portal_stays" in c_cn.zone_lock_mask.locked_zones
    assert c_cn.zone_lock_mask.locked_values["framing_mode"] == "fish_belly"
    assert c_cn.zone_lock_mask.locked_values["portal_stays"] == "spatial_xz"

    diff = apply_steering_to_candidates(c_cn, base, pool)
    assert diff.decision_status == STATUS_READY
    assert diff.verify_seal()
    assert "CAND-VIOLATE-LOCK-BL-D" in diff.rejected_candidate_reasons
    assert any("zone_lock_violation:framing_mode" in r for r in diff.rejected_candidate_reasons["CAND-VIOLATE-LOCK-BL-D"])
    assert "framing_mode" in diff.preserved_locked_zones
    assert "portal_stays" in diff.preserved_locked_zones

    c_en = compile_steering_instruction("lock framing_mode and portal_stays", baseline_design=base)
    assert set(c_en.zone_lock_mask.locked_zones) == {"framing_mode", "portal_stays"}
    assert c_en.decision_status == STATUS_READY


def test_order_02_wheel_load_and_broadband_constraints() -> None:
    """Change order 2: Dynamic wheel-load + 2% broadband acceleration constraints."""
    base = _baseline_design()
    pool = _candidate_pool()

    contract = compile_steering_instruction(
        "轮压压到 11.5 kN 以下，宽频加速度不能超过 5.5",
        baseline_design=base,
    )
    assert contract.decision_status == STATUS_READY
    metrics = {ov.metric: ov for ov in contract.constraint_overrides}
    assert "wheel_load_kn" in metrics and metrics["wheel_load_kn"].threshold == 11.5
    assert "broadband_acc_2pct" in metrics and metrics["broadband_acc_2pct"].threshold == 5.5

    diff = apply_steering_to_candidates(contract, base, pool)
    assert diff.decision_status == STATUS_READY
    assert diff.selected_design_id in ("CAND-BALANCED-A", "CAND-STIFF-B", "CAND-ECON-LIGHT-C")
    assert "CAND-VIOLATE-LOCK-BL-D" in diff.rejected_candidate_reasons
    assert diff.after_metrics["wheel_load_kn"] <= 11.5
    assert diff.after_metrics["broadband_acc_2pct"] <= 5.5
    assert all(m["passed"] for m in diff.constraint_margins)


def test_order_03_cost_reduction_and_stress_english() -> None:
    """Change order 3: Bilingual cost reduction (-8%) + English stress <= 220 MPa."""
    base = _baseline_design()
    pool = _candidate_pool()

    contract = compile_steering_instruction(
        "造价降低 8%，stress <= 220 MPa，造价优先",
        baseline_design=base,
    )
    assert contract.decision_status == STATUS_READY
    metrics = {ov.metric: ov for ov in contract.constraint_overrides}
    assert metrics["cost_reduction_pct"].threshold == 8.0
    assert metrics["cost_reduction_pct"].relative_to_baseline is True
    assert metrics["max_stress_mpa"].threshold == 220.0

    diff = apply_steering_to_candidates(contract, base, pool)
    assert diff.decision_status == STATUS_READY
    # CAND-STIFF-B costs 392k (-2%) so must be rejected; CAND-ECON-LIGHT-C (-13%) wins under cost priority
    assert "CAND-STIFF-B" in diff.rejected_candidate_reasons
    assert diff.selected_design_id == "CAND-ECON-LIGHT-C"
    assert diff.after_metrics["cost_cny"] <= base["metrics"]["cost_cny"] * 0.92
    assert diff.after_metrics["max_stress_mpa"] <= 220.0


def test_order_04_low_damping_1pct_gate() -> None:
    """Change order 4: 1% low-damping broadband gate enforcement."""
    base = _baseline_design()
    pool = _candidate_pool()

    contract = compile_steering_instruction(
        "1% 低阻尼也要过关，抗振优先",
        baseline_design=base,
    )
    assert contract.decision_status == STATUS_READY
    ov1 = [ov for ov in contract.constraint_overrides if ov.metric == "broadband_acc_1pct"]
    assert len(ov1) == 1
    assert ov1[0].damping_pct == 1.0
    assert ov1[0].threshold == 6.0

    diff = apply_steering_to_candidates(contract, base, pool)
    assert diff.decision_status == STATUS_READY
    # CAND-STIFF-B has lowest broadband_acc_2pct (4.15) & 1pct (5.10) -> wins under stiffness priority
    assert diff.selected_design_id == "CAND-STIFF-B"
    assert diff.after_metrics["broadband_acc_1pct"] <= 6.0
    assert "CAND-VIOLATE-LOCK-BL-D" in diff.rejected_candidate_reasons


def test_order_05_temporary_site_obstacles() -> None:
    """Change order 5: Temporary right-tower cable trough (450 mm) + left noise barrier (1800 mm)."""
    base = _baseline_design()
    pool = _candidate_pool()

    contract = compile_steering_instruction(
        "右端塔下面避开 450 mm 电缆槽，左侧新增 1800 mm 声屏障",
        baseline_design=base,
    )
    assert contract.decision_status == STATUS_READY
    assert len(contract.temporary_obstacles) == 2
    obs_by_zone = {o.zone: o for o in contract.temporary_obstacles}
    assert obs_by_zone["right_tower_under"].obstacle_type == "cable_trough"
    assert obs_by_zone["right_tower_under"].dimension_mm == 450.0
    assert obs_by_zone["right_tower_under"].required_clearance_mm == 500.0
    assert obs_by_zone["left_side"].obstacle_type == "noise_barrier"
    assert obs_by_zone["left_side"].dimension_mm == 1800.0
    assert obs_by_zone["left_side"].required_clearance_mm == 1850.0

    diff = apply_steering_to_candidates(contract, base, pool)
    assert diff.decision_status == STATUS_READY
    assert "CAND-VIOLATE-LOCK-BL-D" in diff.rejected_candidate_reasons
    assert any("obstacle_clearance_violation:right_tower_under" in r for r in diff.rejected_candidate_reasons["CAND-VIOLATE-LOCK-BL-D"])
    assert any(m["metric"] == "obstacle_clearance:right_tower_under" and m["passed"] for m in diff.constraint_margins)
    assert any(m["metric"] == "obstacle_clearance:left_side" and m["passed"] for m in diff.constraint_margins)


def test_order_06_stockout_blacklist_and_section_ban() -> None:
    """Change order 6: Warehouse 160 tube stockout & explicit English section ban."""
    base = _baseline_design()
    pool = _candidate_pool()

    c_cn = compile_steering_instruction(
        "仓库 160 方管断货换替代型材",
        baseline_design=base,
    )
    assert c_cn.decision_status == STATUS_READY
    assert len(c_cn.blacklist_entries) == 1
    bl = c_cn.blacklist_entries[0]
    assert bl.banned_code == "RHS_160"
    assert bl.reason == "stockout"
    assert len(bl.preferred_substitutes) >= 2

    diff_cn = apply_steering_to_candidates(c_cn, base, pool)
    assert diff_cn.decision_status == STATUS_READY
    assert "CAND-VIOLATE-LOCK-BL-D" in diff_cn.rejected_candidate_reasons
    assert any("blacklist_violation:RHS_160" in r for r in diff_cn.rejected_candidate_reasons["CAND-VIOLATE-LOCK-BL-D"])

    c_en = compile_steering_instruction("ban RHS_160x80x10", baseline_design=base)
    assert c_en.decision_status == STATUS_READY
    assert c_en.blacklist_entries[0].banned_code == "RHS_160x80x10"
    diff_en = apply_steering_to_candidates(c_en, base, pool)
    assert "CAND-VIOLATE-LOCK-BL-D" in diff_en.rejected_candidate_reasons


def test_order_07_coastal_aluminum_walkway_substitution() -> None:
    """Change order 7: Coastal walkway deck switched to canonical 6082-T6 aluminum."""
    base = _baseline_design()
    pool = _candidate_pool()

    contract = compile_steering_instruction(
        "滨海走道板改用 6082 铝",
        baseline_design=base,
    )
    assert contract.decision_status == STATUS_READY
    assert len(contract.blacklist_entries) == 1
    entry = contract.blacklist_entries[0]
    assert entry.target_kind == "material"
    assert entry.affected_zones == ("walkway_deck",)
    assert entry.preferred_substitutes == ("6082-T6",)
    assert entry.reason == "coastal_material_substitution"

    diff = apply_steering_to_candidates(contract, base, pool)
    assert diff.decision_status == STATUS_READY
    assert "CAND-VIOLATE-LOCK-BL-D" in diff.rejected_candidate_reasons
    assert "walkway_deck" in diff.changed_zones
    assert diff.zone_diff["material:walkway_deck"]["before"] == "Q355B"
    assert diff.zone_diff["material:walkway_deck"]["after"] == "6082-T6"


def test_order_08_multi_objective_reweighting_non_mass_only() -> None:
    """Change order 8: Dynamic 5-axis weight shifting actually re-ranks Pareto candidates."""
    base = _baseline_design()
    pool = _candidate_pool()

    # Default balanced contract must cover all 5 axes and NOT hardcode mass-only
    c_default = compile_steering_instruction("保留当前门架斜撑", baseline_design=base)
    assert set(c_default.objective_weights.keys()) == set(OBJECTIVE_AXES)
    assert abs(sum(c_default.objective_weights.values()) - 1.0) <= 1e-6
    assert c_default.objective_weights["mass"] < 0.15
    assert c_default.mass_explicitly_prioritized is False

    # Facade compatibility helper preserves sum-to-1
    facade_w = to_facade_objective_weights(c_default.objective_weights)
    assert set(facade_w.keys()) == {"safety_margin", "stiffness_broadband", "clearance_coverage", "cost_fab", "mass"}
    assert abs(sum(facade_w.values()) - 1.0) <= 1e-6

    # Shift preference to safety + stiffness -> CAND-STIFF-B wins
    c_safe = compile_steering_instruction("保留当前门架斜撑，安全优先，抗振优先", baseline_design=base)
    diff_safe = apply_steering_to_candidates(c_safe, base, pool)
    assert diff_safe.selected_design_id == "CAND-STIFF-B"

    # Shift preference to cost & lightweighting -> CAND-ECON-LIGHT-C wins, yet safety/stiffness remain non-zero
    c_econ = compile_steering_instruction("保留当前门架斜撑，造价优先，轻量化优先", baseline_design=base)
    assert c_econ.mass_explicitly_prioritized is True
    assert c_econ.objective_weights["safety_margin"] > 0.0
    assert c_econ.objective_weights["stiffness_broadband"] > 0.0
    assert c_econ.objective_weights["mass"] < 0.90  # NEVER mass-only!
    diff_econ = apply_steering_to_candidates(c_econ, base, pool)
    assert diff_econ.selected_design_id == "CAND-ECON-LIGHT-C"


def test_order_09_combined_l4c_stress_change_order() -> None:
    """Change order 9: Compound Wave-3 L4-C multi-clause dynamic change order."""
    base = _baseline_design()
    pool = _candidate_pool()

    instruction = (
        "锁死主桁鱼腹外形，保留当前门架斜撑；"
        "轮压压到 11.5 kN 以下，宽频加速度不能超过 5.5，1% 低阻尼也要过关，造价降低 8%；"
        "右端塔下面避开 450 mm 电缆槽，左侧新增 1800 mm 声屏障；"
        "仓库 160 方管断货换替代型材，滨海走道板改用 6082 铝；"
        "安全优先"
    )
    contract, diff, receipt = run_steering_turn(
        instruction,
        session_id="SESS-L4C-01",
        baseline_design=base,
        candidates=pool,
    )
    assert contract.decision_status == STATUS_READY
    assert diff.decision_status == STATUS_READY
    assert contract.verify_seal()
    assert diff.verify_seal()
    assert receipt.verify_seal()
    assert diff.selected_design_id == "CAND-BALANCED-A"
    assert diff.compliant_candidate_count == 2  # A and C pass all hard gates; B fails -8% cost; D fails multiple
    assert receipt.turn_index == 1
    assert receipt.previous_receipt_sha256 is None


# ---------------------------------------------------------------------------
# Pre-Solver Conflict Detection & Human-Authorization Escalation
# ---------------------------------------------------------------------------

def test_conflict_lock_and_blacklist_contradiction() -> None:
    """Locking outer_chord while blacklisting its current RHS_160x80x10 triggers NEEDS_USER_DECISION."""
    base = _baseline_design()
    pool = _candidate_pool()

    contract = compile_steering_instruction(
        "lock framing_mode and outer_chord, ban RHS_160x80x10",
        baseline_design=base,
    )
    assert contract.decision_status == STATUS_NEEDS_USER_DECISION
    codes = {cf.code for cf in contract.conflicts}
    assert "LOCK_BLACKLIST_CONTRADICTION" in codes
    assert all(len(cf.compromise_options) >= 1 for cf in contract.conflicts)

    # Candidate evaluator MUST refuse to select when pre-solver conflict exists
    diff = apply_steering_to_candidates(contract, base, pool)
    assert diff.selected_design_id is None
    assert diff.decision_status == STATUS_NEEDS_USER_DECISION
    assert len(diff.conflicts) == len(contract.conflicts)

    # Chinese equivalent: locking outer_chord while 160 tube is out of stock
    c_cn = compile_steering_instruction(
        "锁死主桁鱼腹外形和外弦杆，仓库 160 方管断货换替代型材",
        baseline_design=base,
    )
    assert c_cn.decision_status == STATUS_NEEDS_USER_DECISION
    assert any(
        cf.code == "LOCK_BLACKLIST_CONTRADICTION" and "outer_chord" in cf.affected_zones
        for cf in c_cn.conflicts
    )


def test_conflict_contradictory_bounds_and_lock_values() -> None:
    """Contradictory numeric bounds and conflicting lock values trigger NEEDS_USER_DECISION."""
    base = _baseline_design()

    c_bounds = compile_steering_instruction(
        "stress <= 200 MPa, stress >= 240 MPa",
        baseline_design=base,
    )
    assert c_bounds.decision_status == STATUS_NEEDS_USER_DECISION
    assert any(cf.code == "CONSTRAINT_CONTRADICTION" for cf in c_bounds.conflicts)

    c_lock_val = compile_steering_instruction(
        "锁死主桁鱼腹外形，锁死等高主桁外形",
        baseline_design=base,
    )
    assert c_lock_val.decision_status == STATUS_NEEDS_USER_DECISION
    assert any(cf.code == "LOCK_VALUE_MISMATCH" for cf in c_lock_val.conflicts)


def test_infeasible_pool_and_baseline_t1_safety_enforcement() -> None:
    """Infeasible pools escalate cleanly; baseline T1-R2 floors and interface_lock reject unsafe candidates."""
    base = _baseline_design()
    pool = _candidate_pool()

    # Impossible wheel load for current pool -> NEEDS_USER_DECISION with all candidates rejected
    c_tight = compile_steering_instruction("轮压压到 9.5 kN 以下", baseline_design=base)
    assert c_tight.decision_status == STATUS_READY
    diff_empty = apply_steering_to_candidates(c_tight, base, pool)
    assert diff_empty.selected_design_id is None
    assert diff_empty.compliant_candidate_count == 0
    assert diff_empty.decision_status == STATUS_NEEDS_USER_DECISION
    assert len(diff_empty.rejected_candidate_reasons) == len(pool)
    assert diff_empty.verify_seal()

    # Unsafe candidate violating T1-R2 broadband > 6.0 and interface_lock mutation is rejected even under mild steering
    unsafe_cand = {
        "design_id": "CAND-UNSAFE-T1",
        "zones": {
            "framing_mode": "fish_belly",
            "portal_stays": "spatial_xz",
            "interface_lock": "MODIFIED_UNAPPROVED",
        },
        "metrics": {
            "broadband_acc_2pct": 6.4,
            "buckling_lambda": 1.9,
            "strength_util": 0.95,
            "deflection_ratio": 1.12,
            "min_clearance_mm": -10.0,
            "cost_cny": 300000.0,
            "mass_kg": 15000.0,
        },
        "zero_clash": False,
    }
    c_mild = compile_steering_instruction("保留当前门架斜撑", baseline_design=base)
    diff_unsafe = apply_steering_to_candidates(c_mild, base, [unsafe_cand])
    assert diff_unsafe.selected_design_id is None
    reasons = diff_unsafe.rejected_candidate_reasons["CAND-UNSAFE-T1"]
    assert any("t1_safety_violation:broadband_acc_2pct" in r for r in reasons)
    assert any("t1_safety_violation:buckling_lambda" in r for r in reasons)
    assert any("t1_safety_violation:zero_clash=False" in r for r in reasons)
    assert any("interface_lock_violation" in r for r in reasons)


def test_inline_numeric_objective_weights_parsing() -> None:
    """Explicit inline numeric weights across all 5 axes parse and normalize to 1.0."""
    base = _baseline_design()
    contract = compile_steering_instruction(
        "权重: safety_margin=0.40, stiffness_broadband=0.25, clearance=0.15, cost_leadtime=0.15, mass=0.05",
        baseline_design=base,
    )
    assert contract.decision_status == STATUS_READY
    assert contract.objective_weights["safety_margin"] == pytest.approx(0.40, abs=1e-6)
    assert contract.objective_weights["stiffness_broadband"] == pytest.approx(0.25, abs=1e-6)
    assert contract.objective_weights["clearance"] == pytest.approx(0.15, abs=1e-6)
    assert contract.objective_weights["cost_leadtime"] == pytest.approx(0.15, abs=1e-6)
    assert contract.objective_weights["mass"] == pytest.approx(0.05, abs=1e-6)
    assert abs(sum(contract.objective_weights.values()) - 1.0) <= 1e-6


def test_conflict_safety_floor_relaxation_escalates_to_human_auth() -> None:
    """Relaxing broadband > 6.0 or buckling < 2.2 escalates to PENDING_HUMAN_AUTHORIZATION."""
    base = _baseline_design()
    pool = _candidate_pool()

    c_bb = compile_steering_instruction("宽频加速度放宽到 6.8", baseline_design=base)
    assert c_bb.decision_status == STATUS_PENDING_AUTH
    assert any(cf.code == "SAFETY_FLOOR_RELAXATION" for cf in c_bb.conflicts)
    assert all(
        opt["preserves_safety_floor"] is True
        for cf in c_bb.conflicts
        for opt in cf.compromise_options
    )

    diff = apply_steering_to_candidates(c_bb, base, pool)
    assert diff.selected_design_id is None
    assert diff.decision_status == STATUS_PENDING_AUTH

    c_buck = compile_steering_instruction("buckling_lambda >= 1.7", baseline_design=base)
    assert c_buck.decision_status == STATUS_PENDING_AUTH
    assert any(cf.code == "SAFETY_FLOOR_RELAXATION" for cf in c_buck.conflicts)


def test_conflict_unauthorized_interface_unlock_vs_obstacle_override() -> None:
    """Unlocking interface_lock without obstacle override reason triggers PENDING_HUMAN_AUTHORIZATION."""
    base = _baseline_design()

    c_unauth = compile_steering_instruction("解锁登车接口", baseline_design=base)
    assert c_unauth.decision_status == STATUS_PENDING_AUTH
    assert any(cf.code == "UNAUTHORIZED_INTERFACE_UNLOCK" for cf in c_unauth.conflicts)

    c_en_unauth = compile_steering_instruction("unlock interface_lock", baseline_design=base)
    assert c_en_unauth.decision_status == STATUS_PENDING_AUTH
    assert any(cf.code == "UNAUTHORIZED_INTERFACE_UNLOCK" for cf in c_en_unauth.conflicts)

    # Explicit obstacle override reason documents audit trail and avoids unauthorized block
    c_auth = compile_steering_instruction(
        "因现场电缆槽障碍物避让，解锁登车接口",
        baseline_design=base,
    )
    assert not any(cf.code == "UNAUTHORIZED_INTERFACE_UNLOCK" for cf in c_auth.conflicts)
    assert "interface_lock" in c_auth.zone_lock_mask.unlock_reasons


def test_direct_detect_steering_conflicts_lock_substitution() -> None:
    """Direct conflict detector catches locking walkway_deck while forcing AL6082_T6 substitution."""
    base = _baseline_design()
    mask = ZoneLockMask(locked_zones=("walkway_deck",), locked_values={"walkway_deck": "Q355B"})
    bl = (
        CatalogBlacklistEntry(
            target_kind="material",
            banned_code="NON_AL6082_T6",
            affected_zones=("walkway_deck",),
            preferred_substitutes=("AL6082_T6",),
            reason="coastal_material_substitution",
        ),
    )
    conflicts = detect_steering_conflicts(
        zone_lock_mask=mask,
        constraint_overrides=(),
        blacklist_entries=bl,
        baseline_design=base,
    )
    assert len(conflicts) == 1
    assert conflicts[0].code == "LOCK_SUBSTITUTION_CONTRADICTION"
    assert conflicts[0].escalation_status == STATUS_NEEDS_USER_DECISION


# ---------------------------------------------------------------------------
# Determinism, Chained Receipts, Release Guard, Heavy-Import & Neutrality Guards
# ---------------------------------------------------------------------------

def test_diff_card_determinism_and_chained_session_receipts() -> None:
    """Identical inputs yield byte-identical JSON & SHA-256 digests; multi-turn receipts chain cleanly."""
    base = _baseline_design()
    pool = _candidate_pool()
    prompt = "锁死主桁鱼腹外形，轮压压到 11.5 kN 以下，右端塔下面避开 450 mm 电缆槽"

    c1, d1, r1 = run_steering_turn(prompt, session_id="SESS-DET", baseline_design=base, candidates=pool, turn_index=1)
    c2, d2, r2 = run_steering_turn(prompt, session_id="SESS-DET", baseline_design=base, candidates=pool, turn_index=1)

    assert c1.contract_sha256 == c2.contract_sha256
    assert d1.diff_sha256 == d2.diff_sha256
    assert r1.receipt_sha256 == r2.receipt_sha256
    assert c1.to_json() == c2.to_json()
    assert d1.to_json() == d2.to_json()

    # Turn 2 chains onto turn 1 receipt SHA-256
    c_t2, d_t2, r_t2 = run_steering_turn(
        "滨海走道板改用 6082 铝，造价优先",
        session_id="SESS-DET",
        baseline_design=base,
        candidates=pool,
        turn_index=2,
        previous_receipt=r1,
    )
    assert r_t2.previous_receipt_sha256 == r1.receipt_sha256
    assert r_t2.verify_seal()
    assert json.loads(d_t2.to_json())["engineering_release"] is False


def test_permanent_engineering_release_false_enforced() -> None:
    """Every schema dataclass rejects engineering_release=True."""
    assert ENGINEERING_RELEASE is False
    with pytest.raises(ValueError, match="engineering_release"):
        ZoneLockMask(engineering_release=True)
    with pytest.raises(ValueError, match="engineering_release"):
        DynamicConstraintOverride(metric="wheel_load_kn", operator="<=", threshold=11.5, unit="kN", engineering_release=True)
    with pytest.raises(ValueError, match="engineering_release"):
        CatalogBlacklistEntry(target_kind="section", banned_code="RHS_160", engineering_release=True)
    with pytest.raises(ValueError, match="engineering_release"):
        TemporaryObstacleSpec(obstacle_id="OBS-1", zone="left_side", side="left", obstacle_type="noise_barrier", dimension_mm=1800.0, engineering_release=True)
    with pytest.raises(ValueError, match="engineering_release"):
        SteeringConflict(
            conflict_id="CONF-1",
            code="TEST",
            severity="DECISION_REQUIRED",
            escalation_status=STATUS_NEEDS_USER_DECISION,
            authority_role="engineer",
            summary="test",
            compromise_options=({"option_id": "1", "label": "opt", "action": "noop", "estimated_cost_delta_pct": 0.0, "preserves_safety_floor": True},),
            engineering_release=True,
        )

    # Confirm all 8 dataclasses are frozen
    for cls in (
        ZoneLockMask,
        DynamicConstraintOverride,
        CatalogBlacklistEntry,
        TemporaryObstacleSpec,
        SteeringConflict,
        SteeringDeltaContract,
        SteeringDiffCard,
        SteeringSessionReceipt,
    ):
        assert dataclasses.is_dataclass(cls)
        assert cls.__dataclass_params__.frozen is True  # type: ignore[attr-defined]


def test_zero_heavy_imports_and_vendor_neutrality() -> None:
    """Importing l4_steering introduces zero heavy solver/CAD/network modules and zero vendor names."""
    forbidden_modules = (
        "IntelligentDesignEngine.deep_span.l4_physics",
        "IntelligentDesignEngine.deep_span.m1_physics",
        "IntelligentDesignEngine.deep_span.m2_core",
        "IntelligentDesignEngine.deep_span.m3_blind",
        "cadquery",
        "OCP",
        "ansys",
        "win32com",
        "requests",
        "httpx",
        "openai",
    )
    for mod in forbidden_modules:
        assert mod not in sys.modules, f"Heavy or forbidden module unexpectedly imported: {mod}"

    # Verify via AST that l4_steering modules ONLY import Python stdlib & local relative modules
    pkg_dir = Path(__file__).resolve().parents[1] / "deep_span" / "l4_steering"
    for path in sorted(pkg_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root in sys.stdlib_module_names, f"Non-stdlib import {alias.name} in {path.name}"
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                root = node.module.split(".")[0]
                assert root in sys.stdlib_module_names, f"Non-stdlib import {node.module} in {path.name}"

    # Verify in a clean subprocess that importing l4_steering pulls zero solver/CAD/network/physics packages
    repo_root = Path(__file__).resolve().parents[2]
    probe = (
        "import sys; "
        "import IntelligentDesignEngine.deep_span.l4_steering; "
        "bad = [m for m in ('cadquery','OCP','ansys','win32com','requests','httpx','openai',"
        "'IntelligentDesignEngine.deep_span.l4_physics','IntelligentDesignEngine.deep_span.m1_physics',"
        "'IntelligentDesignEngine.deep_span.m2_core','IntelligentDesignEngine.deep_span.m3_blind') "
        "if m in sys.modules]; "
        "assert not bad, f'Unexpected imports: {bad}'"
    )
    res = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", probe],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Clean import probe failed: {res.stderr}"

    files_to_scan = [*sorted(pkg_dir.glob("*.py")), Path(__file__).resolve()]

    # Verify strict vendor neutrality: no entity suffixes or brand identifiers
    entity_suffix_re = re.compile(
        r"(?:重工|集团有限公司|有限公司|股份有限公司|\bCo\.,?\s*Ltd\.?\b|\bCorp\.?(?:\b|$))",  # neutrality-pattern
        re.IGNORECASE,
    )
    for path in files_to_scan:
        content = path.read_text(encoding="utf-8")
        if path == Path(__file__).resolve():
            content = "\n".join(line for line in content.splitlines() if "# neutrality-pattern" not in line)
        assert not entity_suffix_re.search(content), f"Vendor/entity naming found in {path.name}"


def test_normalize_objective_weights_invariants() -> None:
    """Weight normalization supports facade aliases and rejects negative/empty weights."""
    w = normalize_objective_weights({"clearance_coverage": 0.4, "cost_fab": 0.2, "safety_margin": 0.4}, fill_missing_from_default=False)
    assert set(w.keys()) == set(OBJECTIVE_AXES)
    assert abs(sum(w.values()) - 1.0) <= 1e-6
    assert w["clearance"] == pytest.approx(0.4, abs=1e-6)
    assert w["cost_leadtime"] == pytest.approx(0.2, abs=1e-6)
    assert w["mass"] == 0.0

    with pytest.raises(ValueError):
        normalize_objective_weights({"safety_margin": -0.1})
    with pytest.raises(ValueError):
        normalize_objective_weights({"unknown_axis": 1.0})


# ---------------------------------------------------------------------------
# D-03 Cross-Module Contract Regression Tests (m4_facade / t1_alignment / M1)
# ---------------------------------------------------------------------------

def test_d03_facade_objective_weights_and_request_patch_contract() -> None:
    """5-axis weights accept both L4 and m4_facade keys, and to_facade_request_patch passes FacadeDesignRequest."""
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import (
        OBJECTIVE_AXES as FACADE_CONTRACT_AXES,
        FacadeDesignRequest,
    )

    assert FACADE_OBJECTIVE_AXES == FACADE_CONTRACT_AXES

    l4_input = {
        "safety_margin": 0.35,
        "stiffness_broadband": 0.25,
        "clearance": 0.20,
        "cost_leadtime": 0.15,
        "mass": 0.05,
    }
    facade_input = {
        "safety_margin": 0.35,
        "stiffness_broadband": 0.25,
        "clearance_coverage": 0.20,
        "cost_fab": 0.15,
        "mass": 0.05,
    }
    w_from_l4 = to_facade_objective_weights(l4_input)
    w_from_facade = to_facade_objective_weights(facade_input)
    assert w_from_l4 == w_from_facade
    assert tuple(w_from_l4.keys()) == FACADE_CONTRACT_AXES
    assert abs(sum(w_from_l4.values()) - 1.0) <= 1e-6

    # Inline facade axis names parse cleanly into a sealed contract
    c_inline = compile_steering_instruction(
        "safety_margin=0.30, stiffness_broadband=0.30, clearance_coverage=0.20, cost_fab=0.15, mass=0.05",
        baseline_design=_baseline_design(),
    )
    assert c_inline.decision_status == STATUS_READY
    assert to_facade_objective_weights(c_inline.objective_weights) == {
        "safety_margin": 0.30,
        "stiffness_broadband": 0.30,
        "clearance_coverage": 0.20,
        "cost_fab": 0.15,
        "mass": 0.05,
    }

    # Compound contract with 3-zone web_topology, coastal 6082-T6 walkway, and T1-R2 broadband cap
    facade_base = {
        "vehicle": "M1_L3_FISH_BASE",
        "topology_tags": {
            "framing_mode": "fish_belly",
            "web_topology": {"root": "x_brace", "mid": "warren", "outer": "pratt"},
            "portal_stays": "spatial_xz",
            "material_zones": {"deck_walkway": "Q355B", "root_truss": "Q355B"},
            "interface_lock": True,
        },
    }
    contract = compile_steering_instruction(
        "锁死主桁鱼腹外形，lock web_topology，保留当前门架斜撑，"
        "宽频加速度导纳不能超过 5.4 mm/s^2/N，强度利用率 <= 0.82，总重 <= 18.5 t，滨海走道板改用 6082铝",
        baseline_design=facade_base,
        explicit_weights=facade_input,
    )
    assert contract.decision_status == STATUS_READY
    assert contract.baseline_design_id == "M1_L3_FISH_BASE"

    patch = contract.to_facade_request_patch()
    assert patch["engineering_release"] is False
    assert patch["allow_live_solvers"] is False
    assert patch["framing_mode"] == "fish_belly"
    assert patch["portal_stays"] == "spatial_xz"
    assert patch["interface_lock"] is True
    assert patch["material_zones"] == {"deck_walkway": "6082-T6"}
    assert tuple(patch["objective_weights"].keys()) == FACADE_CONTRACT_AXES
    assert abs(sum(patch["objective_weights"].values()) - 1.0) <= 1e-6
    assert patch["contract_caps"]["broadband_target_acc"] == pytest.approx(5.4)
    assert patch["contract_caps"]["broadband_unit"] == "mm/s^2/N"
    assert patch["contract_caps"]["max_peak_util"] == pytest.approx(0.82)
    assert patch["contract_caps"]["mass_cap_kg"] == pytest.approx(18500.0)
    assert patch["contract_caps"]["web_topology"] == {
        "root": "x_brace",
        "mid": "warren",
        "outer": "pratt",
    }

    # Both direct dataclass construction and JSON from_dict pass FacadeDesignRequest validation
    req_direct = FacadeDesignRequest(**patch)
    req_from_dict = FacadeDesignRequest.from_dict(patch)
    assert req_direct.engineering_release is False
    assert req_from_dict.engineering_release is False
    assert req_direct.objective_weights == w_from_facade
    assert req_from_dict.material_zones == {"deck_walkway": "6082-T6"}


def test_d03_broadband_accelerance_unit_strictly_mm_s2_per_n() -> None:
    """All broadband gates emit T1-R2 accelerance unit mm/s^2/N and NEVER m/s^2."""
    assert BROADBAND_ACCELERANCE_UNIT == "mm/s^2/N"
    base = _baseline_design()
    pool = _candidate_pool()

    c = compile_steering_instruction(
        "宽频加速度导纳不能超过 5.5 mm/s^2/N，1% 低阻尼也要过关",
        baseline_design=base,
    )
    assert c.decision_status == STATUS_READY
    bb_overrides = [ov for ov in c.constraint_overrides if "broadband" in ov.metric]
    assert len(bb_overrides) == 2
    assert all(ov.unit == "mm/s^2/N" for ov in bb_overrides)
    assert all("m/s2" not in d for d in c.parsed_directives)

    diff = apply_steering_to_candidates(c, base, pool)
    assert diff.decision_status == STATUS_READY
    bb_margins = [m for m in diff.constraint_margins if "broadband" in m["metric"]]
    assert len(bb_margins) == 2
    assert all(m["unit"] == "mm/s^2/N" for m in bb_margins)

    # Facade metric keys broadband_peak_2pct / broadband_peak_1pct also parse and enforce safety floor
    c_en = compile_steering_instruction(
        "broadband_peak_2pct <= 5.3 mm/s^2/N; broadband_peak_1pct <= 5.9 mm/s^2/N",
        baseline_design=base,
    )
    assert c_en.decision_status == STATUS_READY
    by_metric = {ov.metric: ov for ov in c_en.constraint_overrides}
    assert by_metric["broadband_acc_2pct"].threshold == pytest.approx(5.3)
    assert by_metric["broadband_acc_2pct"].unit == "mm/s^2/N"
    assert by_metric["broadband_acc_1pct"].threshold == pytest.approx(5.9)
    assert by_metric["broadband_acc_1pct"].unit == "mm/s^2/N"

    c_bad = compile_steering_instruction("broadband_peak_2pct <= 6.5 mm/s^2/N", baseline_design=base)
    assert c_bad.decision_status == STATUS_PENDING_AUTH
    assert any(
        cf.code == "SAFETY_FLOOR_RELAXATION" and "mm/s^2/N" in cf.summary
        for cf in c_bad.conflicts
    )

    # Source scan: no legacy m/s^2 or m/s2 broadband unit strings in l4_steering package
    pkg_dir = Path(__file__).resolve().parents[1] / "deep_span" / "l4_steering"
    legacy_unit_re = re.compile(r"(?<!m)m/s(?:\^?2|²)(?!/N)", re.IGNORECASE)
    for path in sorted(pkg_dir.glob("*.py")):
        assert not legacy_unit_re.search(path.read_text(encoding="utf-8")), (
            f"Legacy non-accelerance unit found in {path.name}"
        )


def test_d03_canonical_material_grades_and_alias_mapping() -> None:
    """All emitted material tokens match real MaterialRegistry / m4_facade canonical grades."""
    expected_canonical = {
        "6082-T6",
        "6061-T6",
        "5052-H32",
        "304_SS",
        "Q235B",
        "Q355B",
        "Q420B",
        "Q460C",
        "Q690D",
    }
    assert set(CANONICAL_MATERIAL_GRADES) == expected_canonical

    alias_cases = {
        "AL6082_T6": "6082-T6",
        "6082铝": "6082-T6",
        "6082铝合金": "6082-T6",
        "AL6061_T6": "6061-T6",
        "6061铝": "6061-T6",
        "5052铝": "5052-H32",
        "SUS304": "304_SS",
        "304不锈钢": "304_SS",
        "Q235": "Q235B",
        "Q355D": "Q355B",
        "Q355NH": "Q355B",
        "Q420": "Q420B",
        "Q460": "Q460C",
        "Q690": "Q690D",
    }
    for raw, canon in alias_cases.items():
        assert normalize_material_grade(raw) == canon

    c_ss = compile_steering_instruction("走道板改用 SUS304", baseline_design=_baseline_design())
    assert c_ss.blacklist_entries[0].preferred_substitutes == ("304_SS",)
    assert c_ss.to_facade_request_patch()["material_zones"] == {"deck_walkway": "304_SS"}

    c_al = compile_steering_instruction("滨海走道板改用 AL6082_T6", baseline_design=_baseline_design())
    assert c_al.blacklist_entries[0].preferred_substitutes == ("6082-T6",)
    assert c_al.to_facade_request_patch()["material_zones"] == {"deck_walkway": "6082-T6"}

    # Legacy candidate using AL6082_T6 still matches canonical 6082-T6 requirement
    legacy_cand = dict(_candidate_pool()[0])
    legacy_cand["design_id"] = "CAND-LEGACY-ALIAS"
    legacy_cand["materials"] = dict(legacy_cand["materials"], walkway_deck="AL6082_T6")
    diff = apply_steering_to_candidates(c_al, _baseline_design(), [legacy_cand])
    assert diff.decision_status == STATUS_READY
    assert diff.selected_design_id == "CAND-LEGACY-ALIAS"


def test_d03_three_zone_web_topology_and_m1_zone_adapter() -> None:
    """Supports both scalar brace_topology and 3-zone web_topology dicts plus M1 zone mapping."""
    assert set(M1_CANONICAL_ZONES) == {
        "root_truss",
        "mid_truss",
        "outer_truss",
        "portal",
        "end_tower",
        "deck_walkway",
        "ballast_cradle",
    }

    assert map_steering_zones_to_m1_zones("walkway_deck") == ("deck_walkway",)
    assert map_steering_zones_to_m1_zones("tower_column") == ("end_tower",)
    assert map_steering_zones_to_m1_zones("cantilever_arm") == ("outer_truss",)
    assert map_steering_zones_to_m1_zones("portal_stays") == ("portal",)
    assert map_steering_zones_to_m1_zones("outer_chord") == ("root_truss", "mid_truss", "outer_truss")
    assert map_steering_zones_to_m1_zones(["walkway_deck", "tower_column", "portal_stays", "cantilever_arm"]) == (
        "deck_walkway",
        "end_tower",
        "portal",
        "outer_truss",
    )

    m1_mat_map = map_steering_zones_to_m1_zones(
        {
            "outer_chord": "Q355B",
            "cantilever_arm": "Q420B",
            "tower_column": "Q355B",
            "walkway_deck": "AL6082_T6",
            "portal_stays": "Q355B",
            "ballast_cradle": "Q235B",
        }
    )
    assert m1_mat_map == {
        "root_truss": "Q355B",
        "mid_truss": "Q355B",
        "outer_truss": "Q420B",
        "portal": "Q355B",
        "end_tower": "Q355B",
        "deck_walkway": "6082-T6",
        "ballast_cradle": "Q235B",
    }

    # 3-zone web_topology lock enforcement and subzone diffing
    assert normalize_web_topology(["x-brace", "warren", "standard"]) == {
        "root": "x_brace",
        "mid": "warren",
        "outer": "pratt",
    }

    base_3z = {
        "vehicle": "M1_L3_BASE",
        "web_topology": {"root": "x_brace", "mid": "warren", "outer": "standard"},
        "framing_mode": "fish_belly",
        "portal_stays": "spatial_xz",
        "metrics": {"broadband_peak_2pct": 5.3, "peak_util": 0.72, "lambda_cr": 3.1, "cost_fab_index": 21000.0},
    }
    cand_match = {
        "vehicle": "M1_L3_MATCH",
        # "pratt" matches normalized "standard" on outer zone
        "web_topology": {"root": "x_brace", "mid": "warren", "outer": "pratt"},
        "framing_mode": "fish_belly",
        "portal_stays": "spatial_xz",
        "metrics": {"broadband_peak_2pct": 4.9, "peak_util": 0.68, "lambda_cr": 3.4, "cost_fab_index": 20200.0},
    }
    cand_mutated = {
        "vehicle": "M1_L3_MUTATED_MID",
        "web_topology": {"root": "x_brace", "mid": "k_brace", "outer": "pratt"},
        "framing_mode": "fish_belly",
        "portal_stays": "spatial_xz",
        "metrics": {"broadband_peak_2pct": 4.6, "peak_util": 0.65, "lambda_cr": 3.6, "cost_fab_index": 19500.0},
    }

    c_lock = compile_steering_instruction("lock web_topology", baseline_design=base_3z)
    assert c_lock.zone_lock_mask.locked_values["web_topology"] == {
        "root": "x_brace",
        "mid": "warren",
        "outer": "pratt",
    }
    diff_lock = apply_steering_to_candidates(c_lock, base_3z, [cand_match, cand_mutated])
    assert diff_lock.decision_status == STATUS_READY
    assert diff_lock.selected_design_id == "M1_L3_MATCH"
    assert "M1_L3_MUTATED_MID" in diff_lock.rejected_candidate_reasons
    assert any("zone_lock_violation:web_topology" in r for r in diff_lock.rejected_candidate_reasons["M1_L3_MUTATED_MID"])
    assert "web_topology" in diff_lock.preserved_locked_zones

    # When web_topology is NOT locked, diff card reports exact per-subzone changes
    c_unlocked = compile_steering_instruction("保留当前门架斜撑，抗振优先", baseline_design=base_3z)
    diff_unlocked = apply_steering_to_candidates(c_unlocked, base_3z, [cand_mutated])
    assert diff_unlocked.selected_design_id == "M1_L3_MUTATED_MID"
    assert diff_unlocked.zone_diff["web_topology"]["changed"] is True
    assert diff_unlocked.zone_diff["web_topology"]["subzone_changes"] == {
        "mid": {"before": "warren", "after": "k_brace"}
    }

    # Scalar brace_topology lock matches uniform 3-zone web_topology and rejects non-uniform
    base_scalar = {
        "design_id": "BASE-SCALAR",
        "zones": {"brace_topology": "warren", "framing_mode": "uniform"},
        "metrics": {"broadband_peak_2pct": 5.2, "peak_util": 0.70, "lambda_cr": 3.0},
    }
    cand_uniform_3z = {
        "vehicle": "CAND-UNIFORM-3Z",
        "web_topology": {"root": "warren", "mid": "warren", "outer": "warren"},
        "framing_mode": "uniform",
        "metrics": {"broadband_peak_2pct": 4.8, "peak_util": 0.67, "lambda_cr": 3.2},
    }
    cand_mixed_3z = {
        "vehicle": "CAND-MIXED-3Z",
        "web_topology": {"root": "x_brace", "mid": "warren", "outer": "warren"},
        "framing_mode": "uniform",
        "metrics": {"broadband_peak_2pct": 4.4, "peak_util": 0.64, "lambda_cr": 3.5},
    }
    c_scalar = compile_steering_instruction("锁定腹杆拓扑", baseline_design=base_scalar)
    diff_scalar = apply_steering_to_candidates(c_scalar, base_scalar, [cand_uniform_3z, cand_mixed_3z])
    assert diff_scalar.selected_design_id == "CAND-UNIFORM-3Z"
    assert "CAND-MIXED-3Z" in diff_scalar.rejected_candidate_reasons
    assert "brace_topology" in diff_scalar.preserved_locked_zones


def test_d03_real_t1_alignment_and_m4_facade_candidate_pipeline() -> None:
    """Real t1_alignment/m4_facade-shaped candidates run cleanly through steering + DiffCard."""
    facade_baseline = {
        "vehicle": "M1_L3_FISH_STEEL_BASE",
        "hard_gates": {"zero_clash": True, "walking_floor": True, "interface_lock": True},
        "topology_tags": {
            "framing_mode": "fish_belly",
            "web_topology": {"root": "x_brace", "mid": "warren", "outer": "pratt"},
            "portal_stays": "spatial_xz",
            "material_zones": {
                "portal": "Q355B",
                "root_truss": "Q355B",
                "mid_truss": "Q355B",
                "outer_truss": "Q355B",
                "end_tower": "Q355B",
                "deck_walkway": "Q355B",
                "ballast_cradle": "Q355B",
            },
            "interface_lock": True,
        },
        "metrics": {
            "broadband_peak_2pct": 5.55,
            "broadband_peak_1pct": 6.15,
            "stress_mpa": 232.0,
            "peak_util": 0.78,
            "lambda_cr": 2.85,
            "live_ratio": 0.72,
            "total_ratio": 0.84,
            "sweep_margin_mm": 38.0,
            "deformed_clearance_mm": 64.0,
            "cost_fab_index": 22800.0,
            "mass_t": 19.2,
            "interface_lock": True,
        },
    }

    facade_candidates = [
        {
            # Compliant Level-3 vehicle using canonical 6082-T6 on deck_walkway
            "vehicle": "M1_L3_FISH_AL_WALK",
            "hard_gates": {"zero_clash": True, "walking_floor": True, "interface_lock": True},
            "topology_tags": {
                "framing_mode": "fish_belly",
                "web_topology": {"root": "x_brace", "mid": "warren", "outer": "pratt"},
                "portal_stays": "spatial_xz",
                "material_zones": {
                    "portal": "Q355B",
                    "root_truss": "Q355B",
                    "mid_truss": "Q355B",
                    "outer_truss": "Q355B",
                    "end_tower": "Q355B",
                    "deck_walkway": "6082-T6",
                    "ballast_cradle": "Q355B",
                },
                "interface_lock": True,
            },
            "metrics": {
                "broadband_peak_2pct": 4.92,
                "broadband_peak_1pct": 5.65,
                "stress_mpa": 204.0,
                "peak_util": 0.70,
                "lambda_cr": 3.35,
                "live_ratio": 0.61,
                "total_ratio": 0.75,
                "sweep_margin_mm": 48.0,
                "deformed_clearance_mm": 78.0,
                "cost_fab_index": 21100.0,
                "mass_t": 17.8,
                "interface_lock": True,
            },
        },
        {
            # Fails coastal 6082-T6 walkway substitution (still Q355B on deck_walkway)
            "vehicle": "M1_L3_STEEL_ONLY_FAIL",
            "hard_gates": {"zero_clash": True, "walking_floor": True, "interface_lock": True},
            "topology_tags": {
                "framing_mode": "fish_belly",
                "web_topology": {"root": "x_brace", "mid": "warren", "outer": "pratt"},
                "portal_stays": "spatial_xz",
                "material_zones": {"deck_walkway": "Q355B", "root_truss": "Q355B"},
                "interface_lock": True,
            },
            "metrics": {
                "broadband_peak_2pct": 4.80,
                "broadband_peak_1pct": 5.50,
                "stress_mpa": 198.0,
                "peak_util": 0.68,
                "lambda_cr": 3.40,
                "live_ratio": 0.59,
                "total_ratio": 0.72,
                "sweep_margin_mm": 50.0,
                "deformed_clearance_mm": 80.0,
                "cost_fab_index": 20500.0,
                "mass_kg": 18200.0,
            },
        },
        {
            # Fails T1-R2 broadband > 6.0 mm/s^2/N, buckling < 2.2, peak_util > 0.90, live_ratio > 1.0, sweep < 0
            "vehicle": "M1_L3_UNSAFE_T1_FAIL",
            "hard_gates": {"zero_clash": False, "walking_floor": False, "interface_lock": False},
            "topology_tags": {
                "framing_mode": "fish_belly",
                "web_topology": {"root": "x_brace", "mid": "k_brace", "outer": "pratt"},
                "portal_stays": "spatial_xz",
                "material_zones": {"deck_walkway": "6082-T6"},
                "interface_lock": False,
            },
            "metrics": {
                "broadband_peak_2pct": 6.45,
                "broadband_peak_1pct": 7.20,
                "stress_mpa": 295.0,
                "peak_util": 0.94,
                "lambda_cr": 1.85,
                "live_ratio": 1.08,
                "total_ratio": 1.15,
                "sweep_margin_mm": -6.0,
                "deformed_clearance_mm": 10.0,
                "cost_fab_index": 19000.0,
                "mass_t": 16.0,
            },
        },
    ]

    instruction = (
        "锁死主桁鱼腹外形，lock web_topology，保留当前门架斜撑；"
        "宽频加速度导纳不能超过 5.4 mm/s^2/N，1% 低阻尼也要过关，"
        "stress_mpa <= 220，造价降低 5%，滨海走道板改用 6082 铝"
    )
    contract, diff, receipt = run_steering_turn(
        instruction,
        session_id="SESS-D03-FACADE",
        baseline_design=facade_baseline,
        candidates=facade_candidates,
        baseline_weights={
            "safety_margin": 0.30,
            "stiffness_broadband": 0.30,
            "clearance_coverage": 0.20,
            "cost_fab": 0.15,
            "mass": 0.05,
        },
    )
    assert contract.decision_status == STATUS_READY
    assert contract.baseline_design_id == "M1_L3_FISH_STEEL_BASE"
    assert diff.decision_status == STATUS_READY
    assert diff.selected_design_id == "M1_L3_FISH_AL_WALK"
    assert diff.compliant_candidate_count == 1
    assert diff.verify_seal()
    assert receipt.verify_seal()
    assert diff.engineering_release is False

    # Verify M1 zone diff, broadband unit, and derived mass_kg / deflection_ratio / min_clearance_mm
    assert diff.zone_diff["material:deck_walkway"]["before"] == "Q355B"
    assert diff.zone_diff["material:deck_walkway"]["after"] == "6082-T6"
    assert "deck_walkway" in diff.changed_zones
    assert "web_topology" in diff.preserved_locked_zones
    assert diff.after_metrics["broadband_peak_2pct"] == pytest.approx(4.92)
    assert diff.after_metrics["broadband_acc_2pct"] == pytest.approx(4.92)
    assert diff.after_metrics["mass_kg"] == pytest.approx(17800.0)
    assert diff.after_metrics["deflection_ratio"] == pytest.approx(0.75)
    assert diff.after_metrics["min_clearance_mm"] == pytest.approx(48.0)
    assert all(
        m["unit"] == "mm/s^2/N" for m in diff.constraint_margins if "broadband" in m["metric"]
    )

    # Verify exact rejection diagnostics on non-compliant facade candidates
    assert "M1_L3_STEEL_ONLY_FAIL" in diff.rejected_candidate_reasons
    assert any("substitution_violation:walkway_deck" in r for r in diff.rejected_candidate_reasons["M1_L3_STEEL_ONLY_FAIL"])
    unsafe_reasons = diff.rejected_candidate_reasons["M1_L3_UNSAFE_T1_FAIL"]
    assert any("t1_safety_violation:broadband_acc_2pct" in r for r in unsafe_reasons)
    assert any("t1_safety_violation:strength_util" in r for r in unsafe_reasons)
    assert any("t1_safety_violation:buckling_lambda" in r for r in unsafe_reasons)
    assert any("t1_safety_violation:deflection_ratio" in r for r in unsafe_reasons)
    assert any("t1_safety_violation:min_clearance_mm" in r for r in unsafe_reasons)
    assert any("t1_safety_violation:zero_clash=False" in r for r in unsafe_reasons)
    assert any("t1_safety_violation:walking_floor_ok=False" in r for r in unsafe_reasons)
    assert any("interface_lock_violation" in r for r in unsafe_reasons)
    assert any("zone_lock_violation:web_topology" in r for r in unsafe_reasons)


@pytest.mark.parametrize("text", [
    "疲劳寿命不得低于 200 万次", "最大挠度不超过 3 mm", "最低固有频率不得小于 2.4 Hz",
    "改用 Q899D 钢材", "采用 7075-T6 铝合金", "挠度比上限 5mm",
    "Fatigue life above 2 million cycles", "无损检测按特别规定执行",
])
def test_unrecognized_engineering_order_blocks_even_with_explicit_weights(text):
    from IntelligentDesignEngine.deep_span.l4_steering import STATUS_UNRECOGNIZED_CLAUSES
    contract = compile_steering_instruction(text, baseline_design=_baseline_design(),
                                            explicit_weights=DEFAULT_OBJECTIVE_WEIGHTS)
    assert contract.decision_status == STATUS_UNRECOGNIZED_CLAUSES
    assert contract.verify_seal() and contract.has_unrecognized_clauses
    assert contract.to_dict()["unrecognized_clauses"] == [text]
    assert "已停止自动选型" in contract.warning_zh
    assert not contract.constraint_overrides and not contract.blacklist_entries
    card = apply_steering_to_candidates(contract, _baseline_design(), _candidate_pool())
    assert card.selected_design_id is None and card.decision_status == STATUS_UNRECOGNIZED_CLAUSES
    assert not dataclasses.replace(contract, unrecognized_clauses=("变更",)).verify_seal()


def test_warning_preserves_partial_requirements_and_does_not_discard_valid_caps():
    text = "轮压不得超过 13 kN，并且疲劳寿命 200 万次；挠度 ≤ 3 毫米，最低固有频率 ≥ 2.5 Hz，采用 Q987B"
    contract = compile_steering_instruction(text)
    assert contract.verify_seal() and contract.decision_status == STATUS_READY
    assert contract.to_dict()["unrecognized_clauses"] == [
        "疲劳寿命 200 万次", "挠度 ≤ 3 毫米", "最低固有频率 ≥ 2.5 Hz", "采用 Q987B"]
    assert "部分要求" in contract.warning_zh
    assert [(c.metric, c.threshold, c.unit) for c in contract.constraint_overrides] == [("wheel_load_kn", 13, "kN")]
    assert compile_steering_instruction("综合评价").to_dict()["has_unrecognized_clauses"] is False
    with pytest.raises(ValueError):
        compile_steering_instruction(" ，； ")


def test_parser_hook_is_typed_and_missing_measurements_never_pass():
    calls = []
    def parse(clause):
        calls.append(clause)
        return dict(metric="max_deflection_mm", operator="<=", threshold=3., unit="mm")
    contract = compile_steering_instruction("安全优先，挠度不超过 3 mm", llm_parser=parse)
    assert calls == ["挠度不超过 3 mm"]
    assert not contract.has_unrecognized_clauses and contract.constraint_overrides[0].is_hard
    pool = _candidate_pool()
    card = apply_steering_to_candidates(contract, _baseline_design(), pool)
    assert card.selected_design_id is None and card.decision_status == STATUS_NEEDS_USER_DECISION
    assert all("missing_metric:max_deflection_mm" in v for v in card.rejected_candidate_reasons.values())
    for c in pool:
        c["metrics"]["max_deflection_mm"] = 2.5
    assert apply_steering_to_candidates(contract, _baseline_design(), pool).decision_status == STATUS_READY
    for bad in (lambda _: {"decision_status": "READY"},
                lambda _: dict(metric="first_natural_freq_hz", operator=">=", threshold=3, unit="mm"),
                lambda _: dict(metric="max_deflection_mm", operator="<=", threshold=True, unit="mm"),
                lambda _: 1/0):
        failed = compile_steering_instruction("挠度 ≤ 3 mm", llm_parser=bad)
        assert failed.decision_status == "UNRECOGNIZED_CLAUSES" and failed.verify_seal()


def test_s02_margin_is_not_a_second_obstacle_or_a_second_directive():
    for text in ("右端塔下方新增电缆槽 180 mm 余量 60 mm", "右端塔下方新增电缆槽 0.18 米，余量 60 毫米"):
        c = compile_steering_instruction(text)
        assert len(c.temporary_obstacles) == 1
        obs, = c.temporary_obstacles
        assert obs.zone == "right_tower_under" and obs.required_clearance_mm == 240
        assert not c.unrecognized_clauses and c.decision_status == STATUS_READY
        # An ID-specific survey supersedes a more general region value.
        row = _candidate_pool()[0]
        row["obstacle_clearances_mm"] = {obs.obstacle_id: 239., obs.zone: 600.}
        card = apply_steering_to_candidates(c, _baseline_design(), [row])
        assert card.selected_design_id is None
        row["obstacle_clearances_mm"][obs.obstacle_id] = 240.
        assert apply_steering_to_candidates(c, _baseline_design(), [row]).selected_design_id == row["design_id"]


def test_replayed_weights_preserve_real_cues_and_neutral_headings_do_not_become_requirements():
    mixed = compile_steering_instruction("轻量化优先，疲劳寿命200万次", explicit_weights=DEFAULT_OBJECTIVE_WEIGHTS)
    assert mixed.decision_status == STATUS_READY and mixed.unrecognized_clauses == ("疲劳寿命200万次",)
    assert mixed.objective_weights == DEFAULT_OBJECTIVE_WEIGHTS
    recognized = compile_steering_instruction("项目单位，项目单位，轻量化优先", explicit_weights=mixed.objective_weights)
    assert recognized.decision_status == STATUS_READY and not recognized.unrecognized_clauses
    assert compile_steering_instruction("项目单位").decision_status == "UNRECOGNIZED_CLAUSES"
    assert compile_steering_instruction("Keep boarding interface locked and reduce weight.").mass_explicitly_prioritized


@pytest.mark.parametrize("text, fragment", [
    ("轮压不得超过12 kN且防腐涂层厚度120 μm", "防腐涂层厚度120 μm"),
    ("减重优先并要求噪声不超过45分贝", "要求噪声不超过45分贝"),
    ("轻量化优先，材料牌号改为 ABC900", "材料牌号改为 ABC900"),
    ("安全优先，采用42CrMo钢材", "采用42CrMo钢材"),
    ("Prioritize safety and limit noise to 45 dB", "limit noise to 45 dB"),
])
def test_unlisted_requirements_survive_combined_clauses(text, fragment):
    contract = compile_steering_instruction(text)
    assert contract.unrecognized_clauses == (fragment,)
    assert contract.decision_status == STATUS_READY and contract.verify_seal()


def test_postfixed_margins_and_symmetric_tower_order():
    c = compile_steering_instruction("左端塔与右端塔下方各新增电缆槽 180mm，预留60mm余量")
    obs, = c.temporary_obstacles
    assert obs.zone == "both_towers_under" and obs.required_clearance_mm == 240
    assert c.unrecognized_clauses == () and c.decision_status == STATUS_READY


@pytest.mark.parametrize("bad", ["余量 -60 mm", "余量六十毫米", "余量 5 cm", "余量 60 mm 余量 35 mm"])
def test_incomplete_or_ambiguous_obstacle_margin_never_defaults_to_50_mm(bad):
    text = f"右端塔下方新增电缆槽 180 mm {bad}"
    contract = compile_steering_instruction(text)
    assert not contract.temporary_obstacles and contract.unrecognized_clauses == (text,)
    assert contract.decision_status == "UNRECOGNIZED_CLAUSES"
    assert contract.verify_seal()


def test_site_obstacle_without_position_explicitly_requests_region():
    c = compile_steering_instruction("新增电缆槽 180 mm，余量 60 mm")
    assert c.decision_status == STATUS_NEEDS_USER_DECISION
    assert c.temporary_obstacles[0].required_clearance_mm == 240
    assert c.conflicts[0].code == "OBSTACLE_LOCATION_REQUIRED"
    assert c.verify_seal() and "位置" in c.conflicts[0].summary


@pytest.mark.parametrize("order, operator", [
    ("轮压≥12 kN", ">="),
    ("轮压不得大于12千牛", "<="),
    ("轮压不能低于12 kN", ">="),
    ("轮压小于12kN", "<"),
    ("wheel load at least 12 kN", ">="),
    ("wheel load not more than 12 kN", "<="),
])
def test_engineering_bound_keeps_direction_and_literal_source(order, operator):
    c = compile_steering_instruction(order)
    cap, = c.constraint_overrides
    assert (cap.metric, cap.operator, cap.threshold, cap.unit) == ("wheel_load_kn", operator, 12, "kN")
    assert cap.source_quote == order
    assert not c.has_unrecognized_clauses and c.verify_seal()


@pytest.mark.parametrize("order", [
    "轮压不超过12 MPa", "轮压不得低于 -12 kN", "应力上限 8 kN", "挠度比上限 L/800", "疲劳应力 ≤ 90 MPa",
])
def test_mismatched_measurement_is_not_an_implicit_threshold(order):
    c = compile_steering_instruction(order)
    assert c.decision_status == "UNRECOGNIZED_CLAUSES" and c.unrecognized_clauses == (order,)
    assert not c.constraint_overrides and c.verify_seal()


def test_mixed_non_numeric_directive_and_both_towers_with_natural_margin():
    c = compile_steering_instruction("轮压小于 12 kN 并遵循最新焊接规程")
    assert c.unrecognized_clauses == ("遵循最新焊接规程",) and c.constraint_overrides[0].operator == "<"
    c = compile_steering_instruction("应力利用率≤82%")
    assert [(v.metric, v.threshold) for v in c.constraint_overrides] == [("strength_util", .82)]
    c = compile_steering_instruction("综合评价，挠度不超过3mm")
    assert c.decision_status == "READY" and c.has_unrecognized_clauses
    c = compile_steering_instruction("左端塔和右端塔下方各新增电缆槽 180mm，留出净空60mm")
    o, = c.temporary_obstacles
    assert o.zone == "both_towers_under" and o.required_clearance_mm == 240
    assert not c.constraint_overrides and not c.unrecognized_clauses and c.verify_seal()


def test_tower_requires_its_own_measurement_even_if_the_side_wall_clears():
    c = compile_steering_instruction("右端塔下方新增电缆槽180mm，余量60mm")
    row = _candidate_pool()[0]
    row["obstacle_clearances_mm"] = {"cable_trough": 500, "right_side": 1000}
    result = apply_steering_to_candidates(c, _baseline_design(), [row])
    assert result.selected_design_id is None
    assert "missing_obstacle_clearance:right_tower_under" in result.rejected_candidate_reasons[row["design_id"]]
    both = compile_steering_instruction("两端塔下方新增电缆槽180mm，余量60mm")
    row["obstacle_clearances_mm"] = {"left_tower_under": 240., "right_tower_under": 239.}
    assert apply_steering_to_candidates(both, _baseline_design(), [row]).selected_design_id is None
    row["obstacle_clearances_mm"]["right_tower_under"] = 280.
    assert apply_steering_to_candidates(both, _baseline_design(), [row]).selected_design_id == row["design_id"]
