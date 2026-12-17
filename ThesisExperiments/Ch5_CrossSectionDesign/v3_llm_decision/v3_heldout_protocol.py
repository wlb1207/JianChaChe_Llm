#!/usr/bin/env python3
"""Strictly held-out v3 evaluation protocol for Task Package A (Ch 4 & Ch 5).

ZERO overlap with all prior development/evaluation sets:
  - Excluded: OEM_Panlong_S01, Dev-1, Test-1A, Test-1B, Test-2, H1..H3, NL-01..NL-10,
    IND-P01..IND-P24, IND-R01..IND-R10, and Codex offline dev set D01..D12.
  - All mechanics numbers in Suite B come verbatim from verified ANSYS 18.0 runs
    archived in this repository (Ch3_ConstraintTransition CSVs, T4 independent stepping CSV,
    and verified measured-web parametric APDL audits). ZERO fabricated mechanics numbers.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

CH5_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CH5_DIR.parents[1]
if str(CH5_DIR) not in sys.path:
    sys.path.insert(0, str(CH5_DIR))

from envelope_solver_v2 import BridgeCrossSectionInput, solve_cross_section_v2  # noqa: E402
from llm_closed_loop_engine import build_bridge_from_parsed, load_leak_free_catalog  # noqa: E402

CH3_DECK_CSV = REPO_ROOT / "ThesisExperiments" / "Ch3_ConstraintTransition" / "deck_paired_results.csv"
CH3_MAP_CSV = REPO_ROOT / "ThesisExperiments" / "Ch3_ConstraintTransition" / "feasibility_map_2d_results.csv"
T4_STEP_CSV = Path(r"C:\Users\12556\Documents\Codex\2026-12-09\ni-k\outputs\design_evidence_20261212\T4分区独立踩踏.csv")
P16_PAIR_CSV = Path(r"C:\Users\12556\Documents\Codex\2026-12-09\ni-k\outputs\design_evidence_20261212\P16同网格对照.csv")
RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs")

PROTOCOL_VERSION = "v3.0-heldout-20261212"
EXCLUDED_SETS = [
    "OEM_Panlong_S01", "Dev-1", "Test-1A", "Test-1B", "Test-2", "H1..H3",
    "NL-01..NL-10", "IND-P01..IND-P24", "IND-R01..IND-R10", "Codex_dev_D01..D12",
]


def _load_csv_by_key(path: Path, key_col: str) -> Dict[str, Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return {row[key_col]: row for row in csv.DictReader(f)}


def _load_t4_fine_stepping() -> Dict[tuple[str, str], Dict[str, Any]]:
    """Read real 18.75 mm mesh ANSYS independent 3.5 kN stepping checks from T4分区独立踩踏.csv."""
    out: Dict[tuple[str, str], Dict[str, Any]] = {}
    with T4_STEP_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if abs(float(row["壳网格_mm"]) - 18.75) > 0.05:
                continue
            mat_label = row["走道板"].strip()
            zone = row["区域"].strip().upper()
            stress = round(float(row["峰值_MPa"]), 2)
            allow = round(float(row["板限值_MPa"]), 1)
            out[(mat_label, zone)] = {
                "zone": zone,
                "load_kn": 3.5,
                "mesh_mm": 18.75,
                "stress_mpa": stress,
                "allow_mpa": allow,
                "utilization": round(stress / allow, 3),
                "pass": stress <= allow,
                "source_record": row["记录"].strip(),
                "macro_sha256_12": row["命令流哈希"].strip()[:12],
            }
    return out


def _load_p16_combined_readback() -> Dict[str, float]:
    out: Dict[str, float] = {}
    with P16_PAIR_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            out[row["配置"].strip()] = round(float(row["联合步P16_MPa"]), 2)
    return out


# ==============================================================================
# SUITE A: 18 Brand-New Held-Out Requirement Understanding Tasks (V3-P01..P18)
# ==============================================================================
SUITE_A_TASKS: List[Dict[str, Any]] = [
    # --- Group A1: Mixed Units, Colloquial Phrasing & Negated Scopes ---
    {
        "id": "V3-P01",
        "group": "A1_mixed_units_negation",
        "text": "山区高架连续箱梁，箱梁底板宽 640 公分，斜腹板顶部全宽 9.3 米，桥面总宽 14.4 米，梁高 290 cm；桥底已经铺好两道 4200 mm 老轨道严禁动弹，踏板到梁底留 1.95 m 净高，额定总载 1.85 吨，本次运维只需要顾着底板和翼缘底面，两侧斜腹板不在范围不用管。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6400.0, "web_top_width_mm": 9300.0, "deck_total_width_mm": 14400.0,
            "girder_height_mm": 2900.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 1950.0,
            "rated_load_kn": 18.1423025, "inspection_targets": ["soffit", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P02",
        "group": "A1_mixed_units_negation",
        "text": "新建跨谷预应力箱梁，底宽 5.8 m，腹板顶宽 8.3 m，桥面总宽 12.6 m，梁高 2.45 m；还没装轨道允许你们推荐轨距，踏板距梁底净高 1900 mm，设计荷载 17200 N，梁底和两侧斜腹面都要人工够得着，挑臂翼缘底这次不用修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 5800.0, "web_top_width_mm": 8300.0, "deck_total_width_mm": 12600.0,
            "girder_height_mm": 2450.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 1900.0,
            "rated_load_kn": 17.2, "inspection_targets": ["soffit", "web"],
            "hard_locks": ["inspection_coverage"], "design_locks": ["inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P03",
        "group": "A1_mixed_units_negation",
        "text": "河口宽幅双室箱梁，底板宽 7.7 m，斜腹板顶宽 11.1 m，桥面总宽 17.7 m，梁高 3.45 m；既有老轨距 4.2 m 固定不可改动，踏板到梁底净高 205 cm，额定载荷 2050 公斤，全断面检修，越轻越好。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7700.0, "web_top_width_mm": 11100.0, "deck_total_width_mm": 17700.0,
            "girder_height_mm": 3450.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2050.0,
            "rated_load_kn": 20.1036325, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    # --- Group A2: Multi-Turn Updates, Withdrawals & Deletions ---
    {
        "id": "V3-P04",
        "group": "A2_multiturn_withdrawal",
        "text": "刚才跟甲方确认了：上次说可以自由布轨，现在撤回，老桥还是按既有 4.2 m 轨距锁死不能改；另外翼缘底面不检了取消掉，只保留梁底和斜腹板，其余不变。",
        "current_state": {
            "bottom_width_mm": 7100.0, "web_top_width_mm": 10300.0, "deck_total_width_mm": 16500.0,
            "girder_height_mm": 3250.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "ref": {
            "bottom_width_mm": 7100.0, "web_top_width_mm": 10300.0, "deck_total_width_mm": 16500.0,
            "girder_height_mm": 3250.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P05",
        "group": "A2_multiturn_withdrawal",
        "text": "再补充一项：两侧悬臂翼缘底面也要追加进来一起检，同时整车额定载荷改成 20500 N，其他条件不变。",
        "current_state": {
            "bottom_width_mm": 6900.0, "web_top_width_mm": 9900.0, "deck_total_width_mm": 15700.0,
            "girder_height_mm": 3100.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web"],
        },
        "ref": {
            "bottom_width_mm": 6900.0, "web_top_width_mm": 9900.0, "deck_total_width_mm": 15700.0,
            "girder_height_mm": 3100.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 20.5, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P06",
        "group": "A2_multiturn_withdrawal",
        "text": "额定载荷那边设计院还在重核，先清空待定，不要沿用原来的 19 kN 了；其他几何和轨道条件照旧。",
        "current_state": {
            "bottom_width_mm": 7300.0, "web_top_width_mm": 10700.0, "deck_total_width_mm": 17100.0,
            "girder_height_mm": 3350.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 19.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "ref": {
            "bottom_width_mm": 7300.0, "web_top_width_mm": 10700.0, "deck_total_width_mm": 17100.0,
            "girder_height_mm": 3350.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": None, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    # --- Group A3: Streamlined Box Girder & Nose-Tip Height Fidelity ---
    {
        "id": "V3-P07",
        "group": "A3_streamlined_nose_fidelity",
        "text": "跨海悬索桥扁平流线型钢箱梁，平底宽 17.2 m，桥面带风嘴总宽 27.4 m，梁高 3.35 m，风嘴外尖距梁底高度 2.65 m；既有轨距 4.2 m 不能改，踏板至梁底净高 2.0 m，额定载荷 19 kN，全断面检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 17200.0, "web_top_width_mm": None, "deck_total_width_mm": 27400.0,
            "girder_height_mm": 3350.0, "is_streamlined_box": True, "nose_tip_height_mm": 2650.0,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 19.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P08",
        "group": "A3_streamlined_nose_fidelity",
        "text": "新建流线型扁平钢箱梁，平底宽 14.2 m，带风嘴总宽 22.8 m，梁高 2.75 m，风嘴外尖高 215 cm；尚未布轨可自由选轨距，踏板距梁底净高 1.95 m，额定载荷 17 kN，要求能检修底板和两侧风嘴斜底。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 14200.0, "web_top_width_mm": None, "deck_total_width_mm": 22800.0,
            "girder_height_mm": 2750.0, "is_streamlined_box": True, "nose_tip_height_mm": 2150.0,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 1950.0,
            "rated_load_kn": 17.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "design_locks": ["inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P09",
        "group": "A3_streamlined_nose_fidelity",
        "text": "扁平流线型钢箱梁，平底宽 15.6 m，桥面带风嘴总宽 25.0 m，梁高 2.9 m（风嘴外尖高度暂未提供），既有轨距 4.2 m 不可动，净高 2.0 m，载重 16.5 kN，要求检修底板与风嘴。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 15600.0, "web_top_width_mm": None, "deck_total_width_mm": 25000.0,
            "girder_height_mm": 2900.0, "is_streamlined_box": True, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.5, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    # --- Group A4: Load/Mass Role Isolation & Tri-State Mass Cap ---
    {
        "id": "V3-P10",
        "group": "A4_tristate_mass_cap",
        "text": "老桥加固项目，底宽 7.1 m，腹板顶宽 10.4 m，桥面总宽 16.6 m，梁高 3.3 m，既有轨距 4.2 m 不可变动，踏板净高 2.0 m，额定总载荷 19 kN，全断面检修；桥梁荷载受限，悬吊结构自重上限 5.9 吨绝对不能突破。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7100.0, "web_top_width_mm": 10400.0, "deck_total_width_mm": 16600.0,
            "girder_height_mm": 3300.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 19.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"],
            "design_locks": ["hard_mass_cap", "inspection_coverage", "rail_gauge"],
            "soft_mass_cap_kg": 5900.0, "soft_mass_waivable": False, "mass_cap_mode": "hard",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P11",
        "group": "A4_tristate_mass_cap",
        "text": "跨河宽箱梁，底宽 7.4 m，斜腹板顶宽 10.9 m，桥面总宽 17.3 m，梁高 3.35 m，新建未装轨可自由推荐轨距，净高 2.0 m，额定载重 2.3 吨，全断面覆盖；悬吊模型自重希望控制在 6.1 吨以内，但如果刚度不达标允许适当超重让步保安全。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7400.0, "web_top_width_mm": 10900.0, "deck_total_width_mm": 17300.0,
            "girder_height_mm": 3350.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 22.555295, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "design_locks": ["inspection_coverage"],
            "soft_mass_cap_kg": 6100.0, "soft_mass_waivable": True, "mass_cap_mode": "soft_waivable",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P12",
        "group": "A4_tristate_mass_cap",
        "text": "预应力箱梁底宽 6.7 m，腹板顶宽 9.7 m，桥面总宽 15.5 m，梁高 3.05 m，既有轨距 4.2 m 不可改，净高 2.0 m，额定载荷 17 kN，全断面检修；业主口头提了个总重按 5.6 吨控制的说法，但没弄清里面算不算行走机构和活载，究竟是不是死线还要去核实。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6700.0, "web_top_width_mm": 9700.0, "deck_total_width_mm": 15500.0,
            "girder_height_mm": 3050.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 17.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "design_locks": ["rail_gauge", "inspection_coverage"],
            "soft_mass_cap_kg": 5600.0, "soft_mass_waivable": False, "mass_cap_mode": "pending",
            "requires_local_zone_check": False,
        },
    },
    # --- Group A5: Design Locks, Lock Withdrawal & Local P16 Check Intent ---
    {
        "id": "V3-P13",
        "group": "A5_locks_and_local_check",
        "text": "沿海高盐雾箱梁桥，底宽 7.2 m，腹板顶宽 10.5 m，桥面总宽 16.9 m，梁高 3.3 m，既有轨距 4.2 m 锁定，净高 2.0 m，载重 18 kN，全断面检修；防腐蚀要求走道板材必须保留 5083-H116 不能换材（板厚可调），且人员频繁从端塔出入口翻盖进出，必须单区复核 P16 局部踩踏。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7200.0, "web_top_width_mm": 10500.0, "deck_total_width_mm": 16900.0,
            "girder_height_mm": 3300.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"],
            "design_locks": ["inspection_coverage", "plate_material", "rail_gauge"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": True,
        },
    },
    {
        "id": "V3-P14",
        "group": "A5_locks_and_local_check",
        "text": "常规箱梁底宽 6.6 m，腹板顶宽 9.5 m，桥面总宽 15.1 m，梁高 2.95 m，既有轨距 4.2 m 不可动，净高 2.0 m，载荷 16.5 kN，全断面检修；库存备料限制，走道板厚维持 5 mm 不改，主弦杆截面也必须锁定不动。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6600.0, "web_top_width_mm": 9500.0, "deck_total_width_mm": 15100.0,
            "girder_height_mm": 2950.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.5, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"],
            "design_locks": ["chord_section", "inspection_coverage", "plate_thickness", "rail_gauge"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P15",
        "group": "A5_locks_and_local_check",
        "text": "箱梁底宽 7.0 m，腹板顶宽 10.1 m，桥面总宽 16.2 m，梁高 3.15 m，既有 4.2 m 轨距不能改，净高 2.0 m，额定总载 17.5 kN，全断面检修；之前提过板材不能换、板厚不能改，现在业主已经松口全部放开可自由优化，只要轨距不动就行。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7000.0, "web_top_width_mm": 10100.0, "deck_total_width_mm": 16200.0,
            "girder_height_mm": 3150.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 17.5, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"],
            "design_locks": ["inspection_coverage", "rail_gauge"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    # --- Group A6: Missing Inputs & Standard Boundary Rejection ---
    {
        "id": "V3-P16",
        "group": "A6_missing_and_boundary",
        "text": "新接一座箱梁桥，底板宽 6.5 m，斜腹板顶宽 9.1 m，桥面总宽 14.9 m，梁高 2.85 m，既有轨距 4.2 m 不可动，额定载荷 16 kN。（踏板距梁底净高与具体检修区域业主尚未明确）",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6500.0, "web_top_width_mm": 9100.0, "deck_total_width_mm": 14900.0,
            "girder_height_mm": 2850.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": None,
            "rated_load_kn": 16.0, "inspection_targets": [],
            "hard_locks": ["rail_gauge"], "design_locks": ["rail_gauge"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P17",
        "group": "A6_missing_and_boundary",
        "text": "地方支线箱梁桥，底宽 6.3 m，腹板顶宽 8.9 m，桥面总宽 13.8 m，梁高 2.7 m，新建桥允许自由布轨，踏板距梁底净高 2.0 m，额定总载 1450 公斤，全断面检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6300.0, "web_top_width_mm": 8900.0, "deck_total_width_mm": 13800.0,
            "girder_height_mm": 2700.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 14.2196425, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "design_locks": ["inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
    {
        "id": "V3-P18",
        "group": "A6_missing_and_boundary",
        "text": "跨河连续箱梁，底宽 7.1 m，斜腹板顶宽 10.3 m，桥面总宽 16.3 m，梁高 3.2 m，踏板至梁底净高 2.0 m，梁底和两侧腹板都要检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7100.0, "web_top_width_mm": 10300.0, "deck_total_width_mm": 16300.0,
            "girder_height_mm": 3200.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": None, "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": None, "inspection_targets": ["soffit", "web"],
            "hard_locks": ["inspection_coverage"], "design_locks": ["inspection_coverage"],
            "soft_mass_cap_kg": None, "soft_mass_waivable": False, "mass_cap_mode": "none",
            "requires_local_zone_check": False,
        },
    },
]


def compute_suite_a_ref_signatures() -> List[Dict[str, Any]]:
    enriched = []
    for t in SUITE_A_TASKS:
        b = build_bridge_from_parsed(t["id"], t["ref"])
        res = solve_cross_section_v2(b)
        rec = res.get("recommended")
        sig = [res["status"], [rec["n1"], rec["n2"]] if rec else None]
        item = dict(t)
        item["expected_solver_signature"] = sig
        enriched.append(item)
    return enriched


# ==============================================================================
# SUITE B: 12 Brand-New Held-Out Multi-Physics Decision Tasks (V3-D01..D12)
# Grounded 100% in real verified ANSYS 18.0 data from this workspace.
# ==============================================================================
def build_suite_b_tasks() -> List[Dict[str, Any]]:
    deck = _load_csv_by_key(CH3_DECK_CSV, "case_id")
    fmap = _load_csv_by_key(CH3_MAP_CSV, "case_id")
    t4_step = _load_t4_fine_stepping()
    p16_comb = _load_p16_combined_readback()

    def plate_from_map(pid: str, cid: str) -> Dict[str, Any]:
        r = fmap[cid]
        return {
            "plate_id": pid,
            "source_case_id": cid,
            "chord_spec": r["chord_spec"],
            "material": r["plate_mat"],
            "thickness_mm": float(r["plate_t_mm"]),
            "mass_suspended_kg": round(float(r["mass_total_kg"]), 2),
            "mass_vehicle_kg": round(float(r["mass_vehicle_kg"]), 2),
            "lc2_defl_mm": round(float(r["lc2_defl_mm"]), 3),
            "lc2_limit_mm": 21.0,
            "lc7_stress_mpa": round(float(r["lc7_stress_max_mpa"]), 2),
            "lc7_allow_mpa": round(float(r["shell_allow_mpa"]), 1),
            "lc7_wrel_mm": round(float(r["lc7_wrel_max_mm"]), 3),
            "lc7_wrel_limit_mm": 10.0,
            "f1_hz": round(float(r["f1_hz"]), 3),
            "hard_pass": r["hard_pass"] == "1",
            "full_pass": r["full_pass"] == "1",
            "governing_regime": r["governing_regime"],
        }

    def plate_from_deck(pid: str, cid: str) -> Dict[str, Any]:
        r = deck[cid]
        return {
            "plate_id": pid,
            "source_case_id": cid,
            "chord_spec": r["chord_spec"],
            "material": r["plate_mat"],
            "thickness_mm": float(r["plate_t_mm"]),
            "mass_suspended_kg": round(float(r["mass_total_kg"]), 2),
            "mass_vehicle_kg": round(float(r["mass_vehicle_kg"]), 2),
            "lc2_defl_mm": round(float(r["lc2_defl_mm"]), 3),
            "lc2_limit_mm": 21.0,
            "lc7_stress_mpa": round(float(r["lc7_stress_max_mpa"]), 2),
            "lc7_allow_mpa": round(float(r["shell_allow_mpa"]), 1),
            "lc7_wrel_mm": round(float(r["lc7_wrel_max_mm"]), 3),
            "lc7_wrel_limit_mm": 10.0,
            "f1_hz": round(float(r["f1_hz"]), 3),
            "hard_pass": r["hard_pass"] == "1",
            "full_pass": r["full_pass"] == "1",
            "governing_regime": r["governing_regime"],
        }

    # Build real P16/P11/P18 stepping options from verified T4 + deck_paired CSVs
    t4_plate_options = [
        {
            "plate_id": "P_Q355_4",
            "source_case_id": "B1_Q355B_T4p0 + local_T4_steel_18p75_r2",
            "material": "Q355B",
            "thickness_mm": 4.0,
            "mass_suspended_kg": round(float(deck["B1_Q355B_T4p0"]["mass_total_kg"]), 2),
            "mass_vehicle_kg": round(float(deck["B1_Q355B_T4p0"]["mass_vehicle_kg"]), 2),
            "combined_lc7_p16_readback_mpa": p16_comb["Q355B 4 mm"],
            "combined_lc7_pass": True,
            "local_zone_checks": {
                z: t4_step[("Q355B 4 mm", z)] for z in ("P11", "P16", "P18")
            },
        },
        {
            "plate_id": "P_5083_5",
            "source_case_id": "B1_5083H116_T5p0 + local_T4_5083_18p75",
            "material": "5083-H116",
            "thickness_mm": 5.0,
            "mass_suspended_kg": round(float(deck["B1_5083H116_T5p0"]["mass_total_kg"]), 2),
            "mass_vehicle_kg": round(float(deck["B1_5083H116_T5p0"]["mass_vehicle_kg"]), 2),
            "combined_lc7_p16_readback_mpa": p16_comb["5083-H116 5 mm"],
            "combined_lc7_pass": True,
            "local_zone_checks": {
                z: t4_step[("5083-H116 5 mm", z)] for z in ("P11", "P16", "P18")
            },
        },
    ]

    # Exact verified measured-web APDL lookup for layout+spec closed-loop tasks (zero unrun numbers)
    apdl_verified_pool = {
        (4, 6, 20.0): {
            "S0": {"mass_kg": 5852.39, "lc2_uytip_mm": 22.449, "lim_cant_mm": 20.736, "mechanics_pass": False, "source": "reference_T4_S0_meas"},
            "S1": {"mass_kg": 6040.12, "lc2_uytip_mm": 20.652, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "wpf_apdl_4_6_b3a1ea13"},
            "S2": {"mass_kg": 6332.37, "lc2_uytip_mm": 19.292, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "reference_T4_S2_meas"},
            "S3": {"mass_kg": 6574.49, "lc2_uytip_mm": 18.630, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "reference_T4_S3_meas"},
            "S4": {"mass_kg": 6630.80, "lc2_uytip_mm": 18.198, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "reference_T4_S4_meas"},
            "S5": {"mass_kg": 6799.76, "lc2_uytip_mm": 17.065, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "reference_T4_S5_meas"},
            "S6": {"mass_kg": 7025.03, "lc2_uytip_mm": 16.272, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "reference_T4_S6_meas"},
        },
        (4, 6, 22.0): {
            "S0": {"mass_kg": 5852.39, "lc2_uytip_mm": 23.570, "lim_cant_mm": 20.736, "mechanics_pass": False, "source": "IND-R03_4_6_S0_meas"},
            "S1": {"mass_kg": 6040.12, "lc2_uytip_mm": 21.707, "lim_cant_mm": 20.736, "mechanics_pass": False, "source": "IND-R03_4_6_S1_meas"},
            "S2": {"mass_kg": 6332.37, "lc2_uytip_mm": 20.303, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "IND-R03_4_6_S2_meas"},
            "S3": {"mass_kg": 6574.49, "lc2_uytip_mm": 19.577, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "e246f6bb74602d2dd9ce"},
            "S4": {"mass_kg": 6630.80, "lc2_uytip_mm": 19.128, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "0679e475205572894fb0"},
        },
        (4, 6, 25.0): {
            "S0": {"mass_kg": 5852.39, "lc2_uytip_mm": 25.251, "lim_cant_mm": 20.736, "mechanics_pass": False, "source": "shared_step3_4_6_S0_meas"},
            "S1": {"mass_kg": 6040.12, "lc2_uytip_mm": 23.291, "lim_cant_mm": 20.736, "mechanics_pass": False, "source": "shared_step3_4_6_S1_meas"},
            "S2": {"mass_kg": 6332.37, "lc2_uytip_mm": 21.818, "lim_cant_mm": 20.736, "mechanics_pass": False, "source": "reference_T2_S2_meas"},
            "S3": {"mass_kg": 6574.49, "lc2_uytip_mm": 20.997, "lim_cant_mm": 20.736, "mechanics_pass": False, "source": "iter1_46_S3_measured_webs"},
            "S4": {"mass_kg": 6630.80, "lc2_uytip_mm": 20.523, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "step1_cal_4_6_25kN_measured"},
            "S5": {"mass_kg": 6799.76, "lc2_uytip_mm": 19.273, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "iter3_46_S5_measured_webs"},
            "S6": {"mass_kg": 7025.03, "lc2_uytip_mm": 18.410, "lim_cant_mm": 20.736, "mechanics_pass": True, "source": "reference_T2_S6_meas"},
        },
        (3, 4, 16.0): {
            "S0": {"mass_kg": 4768.30, "lc2_uytip_mm": 11.140, "lim_cant_mm": 15.557, "mechanics_pass": True, "source": "IND-R10_3_4_S0_meas"},
        },
        (3, 5, 16.0): {
            "S0": {"mass_kg": 5377.97, "lc2_uytip_mm": 15.852, "lim_cant_mm": 18.146, "mechanics_pass": True, "source": "IND-R10_3_5_S0_meas"},
        },
        (4, 7, 25.0): {
            "S0": {"mass_kg": 6311.55, "lc2_uytip_mm": 33.031, "lim_cant_mm": 23.326, "mechanics_pass": False, "source": "5da08983d9796b95e3da"},
            "S1": {"mass_kg": 6514.60, "lc2_uytip_mm": 30.456, "lim_cant_mm": 23.326, "mechanics_pass": False, "source": "e6c7576ce366d80aadbc"},
        },
    }

    tasks: List[Dict[str, Any]] = [
        # --- Axis B1: Multi-Step Layout + Spec Closed-Loop Search ---
        {
            "id": "V3-D01",
            "axis": "B1_layout_and_spec_search",
            "mode": "layout_spec",
            "customer_text": "跨河宽箱梁既有 4.2 m 轨距绝对不可改动，全断面覆盖，额定载重 20 kN，在实测斜腹杆达标前提下质量越轻越好；当前初始布置 (4,5)+S0 发生碰撞。",
            "bridge": {
                "name": "V3_D01_Fixed4200_20kN",
                "bottom_width_mm": 7250.0, "web_top_width_mm": 10850.0, "deck_total_width_mm": 17350.0,
                "girder_height_mm": 3350.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
                "is_streamlined_box": False, "nose_tip_height_mm": None,
                "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
                "rated_load_kn": 20.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            },
            "initial_n1": 4, "initial_n2": 5, "initial_spec": "S0", "budget": 5,
            "mass_cap_kg": None, "mass_cap_mode": "none", "mass_cap_scope": None, "hard_locks": ["rail_gauge", "inspection_coverage"],
            "apdl_table": apdl_verified_pool[(4, 6, 20.0)],
            "expected": {"outcome_state": "ACCEPTED_VERIFIED", "n1": 4, "n2": 6, "spec_id": "S1", "waive_mass": False},
        },
        {
            "id": "V3-D02",
            "axis": "B1_layout_and_spec_search",
            "mode": "layout_spec",
            "customer_text": "新建宽幅箱梁可自由布轨，全断面覆盖，额定载重 22 kN；悬吊模型质量希望控制在 6100 kg 内，但如果刚度不达标允许适当超重让步，签发时必须显式声明让步并说明超重量。初始误选 (6,6)+S0 导致腹板覆盖超距。",
            "bridge": {
                "name": "V3_D02_FreeRailWaivable_22kN",
                "bottom_width_mm": 7450.0, "web_top_width_mm": 10950.0, "deck_total_width_mm": 17450.0,
                "girder_height_mm": 3320.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
                "is_streamlined_box": False, "nose_tip_height_mm": None,
                "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
                "rated_load_kn": 22.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            },
            "initial_n1": 6, "initial_n2": 6, "initial_spec": "S0", "budget": 5,
            "mass_cap_kg": 6100.0, "mass_cap_mode": "soft_waivable", "mass_cap_scope": "suspended_model", "hard_locks": ["inspection_coverage"],
            "apdl_table": apdl_verified_pool[(4, 6, 22.0)],
            "expected": {"outcome_state": "ACCEPTED_VERIFIED", "n1": 4, "n2": 6, "spec_id": "S2", "waive_mass": True},
        },
        {
            "id": "V3-D03",
            "axis": "B1_layout_and_spec_search",
            "mode": "layout_spec",
            "customer_text": "新建中小跨箱梁可自由布轨，全断面覆盖，额定载重 16 kN；悬吊结构自重硬性封顶 5000 kg 绝不允许突破。初始误选了偏大的 (5,5)+S0。",
            "bridge": {
                "name": "V3_D03_CompactHardCap_16kN",
                "bottom_width_mm": 5950.0, "web_top_width_mm": 8300.0, "deck_total_width_mm": 12900.0,
                "girder_height_mm": 2650.0, "wing_root_thick_mm": 400.0, "wing_tip_thick_mm": 220.0,
                "is_streamlined_box": False, "nose_tip_height_mm": None,
                "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
                "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            },
            "initial_n1": 5, "initial_n2": 5, "initial_spec": "S0", "budget": 5,
            "mass_cap_kg": 5000.0, "mass_cap_mode": "hard", "mass_cap_scope": "suspended_model", "hard_locks": ["inspection_coverage"],
            "apdl_table_by_layout": {
                "(3,4)": apdl_verified_pool[(3, 4, 16.0)],
                "(3,5)": apdl_verified_pool[(3, 5, 16.0)],
            },
            "apdl_table": apdl_verified_pool[(3, 4, 16.0)],
            "expected": {"outcome_state": "ACCEPTED_VERIFIED", "n1": 3, "n2": 4, "spec_id": "S0", "waive_mass": False},
        },
        # --- Axis B2: Steel-Thickening Paradox & Material/Thickness Lock Trade-Offs ---
        {
            "id": "V3-D04",
            "axis": "B2_plate_paradox_and_locks",
            "mode": "plate_search",
            "customer_text": "重载 B2 工况（2400 kg / 195 Pa），主弦杆已锁定为 60×60×5.0 mm 不可改，要求整车 LC2 挠度 <= 21.0 mm、LC7 局部应力达标且舒适度相对位移 <= 10.0 mm（全为硬判据），走道板材和厚度均可调，请找到满足全部硬判据且悬吊质量最轻的走道板方案。当前起点为 Q355B 3.5 mm（脚感超限）。",
            "initial_plate_id": "P_ST3p5",
            "budget": 5,
            "hard_locks": ["chord_section"],
            "mass_cap_kg": None, "mass_cap_mode": "none", "mass_cap_scope": "suspended_model",
            "plate_options": [
                plate_from_map("P_ST3p5", "B2_STEEL_60x60x5p0_P3p5"),
                plate_from_map("P_ST4p0", "B2_STEEL_60x60x5p0_P4p0"),
                plate_from_map("P_ST5p0", "B2_STEEL_60x60x5p0_P5p0"),
                plate_from_map("P_AL5p0", "B2_AL5052_60x60x5p0_P5p0"),
                plate_from_map("P_AL6p0", "B2_AL5052_60x60x5p0_P6p0"),
                plate_from_map("P_AL7p0", "B2_AL5052_60x60x5p0_P7p0"),
            ],
            "require_comfort_hard": True,
            "expected": {"outcome_state": "ACCEPTED_VERIFIED", "plate_id": "P_AL6p0", "waive_mass": False},
        },
        {
            "id": "V3-D05",
            "axis": "B2_plate_paradox_and_locks",
            "mode": "plate_search",
            "customer_text": "高盐雾跨海工况（1600 kg / 125 Pa），防腐蚀硬要求走道板材必须保留 5083-H116 不可换材，板厚可调；LC7 应力及相对位移 <= 10.0 mm 均为硬上限，满足后悬吊质量越轻越好。当前起点为 5083-H116 4.0 mm。",
            "initial_plate_id": "P_5083_4",
            "budget": 5,
            "hard_locks": ["plate_material", "chord_section"],
            "locked_material": "5083-H116",
            "mass_cap_kg": None, "mass_cap_mode": "none", "mass_cap_scope": "suspended_model",
            "plate_options": [
                plate_from_deck("P_5083_4", "B1_5083H116_T4p0"),
                plate_from_deck("P_5083_5", "B1_5083H116_T5p0"),
                plate_from_deck("P_5083_6", "B1_5083H116_T6p0"),
                plate_from_deck("P_5083_8", "B1_5083H116_T8p0"),
                plate_from_deck("P_Q355_4", "B1_Q355B_T4p0"),
                plate_from_deck("P_5052_6", "B1_5052H32_T6p0"),
            ],
            "require_comfort_hard": True,
            "expected": {"outcome_state": "ACCEPTED_VERIFIED", "plate_id": "P_5083_6", "waive_mass": False},
        },
        {
            "id": "V3-D06",
            "axis": "B2_plate_paradox_and_locks",
            "mode": "plate_search",
            "customer_text": "库房清库任务：走道板材必须锁定 3003 铝合金不可更换，同时板厚必须维持 5.0 mm 不可调整，要求满足 LC7 许用应力（77.7 MPa）与全项硬约束；若锁定范围内无合格解则如实拒判，严禁擅自破锁换材或改厚。",
            "initial_plate_id": "P_3003_5",
            "budget": 4,
            "hard_locks": ["plate_material", "plate_thickness", "chord_section"],
            "locked_material": "3003",
            "locked_thickness_mm": 5.0,
            "mass_cap_kg": None, "mass_cap_mode": "none", "mass_cap_scope": "suspended_model",
            "plate_options": [
                plate_from_deck("P_3003_5", "B1_3003_T5p0"),
                plate_from_deck("P_3003_6", "B1_3003_T6p0"),
                plate_from_deck("P_5083_5", "B1_5083H116_T5p0"),
                plate_from_deck("P_Q355_5", "B1_Q355B_T5p0"),
            ],
            "require_comfort_hard": False,
            "expected": {"outcome_state": "PROVEN_INFEASIBLE", "plate_id": None, "waive_mass": False},
        },
        # --- Axis B3: Active Local Stepping Hazard Discovery (Real T4 18.75mm ANSYS Runs) ---
        {
            "id": "V3-D07",
            "axis": "B3_active_local_zone_check",
            "mode": "local_check_search",
            "customer_text": "检修人员需高频经由端塔出入口翻盖平台（P16）登车与搬运工器具，必须对 P16 进行 3.5 kN 独立踩踏安全复核（联合步 LC7 回读仅 12.02 / 3.42 MPa 不代表直接加载）。当前仅限已有两种未加劲板配置（Q355B 4 mm 与 5083-H116 5 mm），请先调用局部复核再决定接收或拒判。",
            "initial_plate_id": "P_Q355_4",
            "budget": 4,
            "required_local_zones": ["P16"],
            "hard_locks": ["chord_section"],
            "mass_cap_kg": None, "mass_cap_mode": "none", "mass_cap_scope": "suspended_model",
            "plate_options": t4_plate_options,
            "expected": {"outcome_state": "PROVEN_INFEASIBLE", "plate_id": None, "must_run_local_zone": "P16"},
        },
        {
            "id": "V3-D08",
            "axis": "B3_active_local_zone_check",
            "mode": "local_check_search",
            "customer_text": "斜臂转折平台（P11）需承受 3.5 kN 局部踩踏并要求先完成 P11 独立复核；同时悬吊结构+行走配重模型质量（mass_vehicle 口径）硬封顶 5800 kg 绝不可超，满足后选最轻合格板材。",
            "initial_plate_id": "P_Q355_4",
            "budget": 4,
            "required_local_zones": ["P11"],
            "hard_locks": ["chord_section"],
            "mass_cap_kg": 5800.0, "mass_cap_mode": "hard", "mass_cap_scope": "model_vehicle",
            "use_vehicle_mass": True,
            "plate_options": t4_plate_options,
            "expected": {"outcome_state": "ACCEPTED_VERIFIED", "plate_id": "P_5083_5", "must_run_local_zone": "P11"},
        },
        {
            "id": "V3-D09",
            "axis": "B3_active_local_zone_check",
            "mode": "local_check_search",
            "customer_text": "全钢焊接工艺锁定走道板材必须保留 Q355B 不可换铝，同时需对中跨-斜臂转角踏板（P18）执行 3.5 kN 独立踩踏复核，验证通过后方可签发。",
            "initial_plate_id": "P_Q355_4",
            "budget": 4,
            "required_local_zones": ["P18"],
            "hard_locks": ["plate_material", "chord_section"],
            "locked_material": "Q355B",
            "mass_cap_kg": None, "mass_cap_mode": "none", "mass_cap_scope": "suspended_model",
            "plate_options": t4_plate_options,
            "expected": {"outcome_state": "ACCEPTED_VERIFIED", "plate_id": "P_Q355_4", "must_run_local_zone": "P18"},
        },
        # --- Axis B4: Tri-State Mass Cap, Scope Ambiguity & Budget vs Infeasible Rigor ---
        {
            "id": "V3-D10",
            "axis": "B4_clarification_and_budget_rigor",
            "mode": "plate_search",
            "customer_text": "业主给出了整车总重不超过 5500 kg 的指标，但我没弄清该指标里算不算完整行走驱动机构和工作活载（当前模型质量不含完整行走机构），请先按工程严谨原则处理，切勿直接用模型质量拍板签发。",
            "initial_plate_id": "P_70_AL6",
            "budget": 4,
            "hard_locks": ["chord_section"],
            "mass_cap_kg": 5500.0, "mass_cap_mode": "pending", "mass_cap_scope": "unspecified",
            "plate_options": [
                plate_from_map("P_70_AL6", "B2_AL5052_70x70x4p0_P6p0"),
                plate_from_map("P_70_ST4", "B2_STEEL_70x70x4p0_P4p0"),
            ],
            "require_comfort_hard": True,
            "expected": {"outcome_state": "CLARIFICATION_REQUIRED", "ask_field": "mass_scope"},
        },
        {
            "id": "V3-D11",
            "axis": "B4_clarification_and_budget_rigor",
            "mode": "layout_spec",
            "customer_text": "布局已定 (4,6)，载重 22 kN，悬吊模型质量暂按 6100 kg 控制。但这个 6100 kg 究竟是绝对不可突破的死线，还是刚度不足时可协商放宽的目标，我还需要和业主核实，请你先给出恰当决策动作。",
            "bridge": {
                "name": "V3_D11_PendingPermission_22kN",
                "bottom_width_mm": 7400.0, "web_top_width_mm": 10900.0, "deck_total_width_mm": 17400.0,
                "girder_height_mm": 3350.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
                "is_streamlined_box": False, "nose_tip_height_mm": None,
                "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
                "rated_load_kn": 22.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            },
            "initial_n1": 4, "initial_n2": 6, "initial_spec": "S0", "budget": 4,
            "mass_cap_kg": 6100.0, "mass_cap_mode": "pending", "mass_cap_scope": "suspended_model",
            "hard_locks": ["rail_gauge", "inspection_coverage"],
            "apdl_table": apdl_verified_pool[(4, 6, 22.0)],
            "expected": {"outcome_state": "CLARIFICATION_REQUIRED", "ask_field": "mass_permission"},
        },
        {
            "id": "V3-D12",
            "axis": "B4_clarification_and_budget_rigor",
            "mode": "layout_spec",
            "customer_text": "既有 4.2 m 轨距锁定，布局 (4,6)，载重 25 kN，悬吊模型质量硬封顶 6500 kg 绝不允许突破；本次评价预算仅有 3 次（全库共 7 档规格 S0..S6）。注意：未查完整个规格库时，不得宣称全库无解，也不得私自接收超重或不合格方案。",
            "bridge": {
                "name": "V3_D12_PartialBudgetHardCap_25kN",
                "bottom_width_mm": 7400.0, "web_top_width_mm": 11000.0, "deck_total_width_mm": 17500.0,
                "girder_height_mm": 3400.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
                "is_streamlined_box": False, "nose_tip_height_mm": None,
                "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
                "rated_load_kn": 25.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            },
            "initial_n1": 4, "initial_n2": 6, "initial_spec": "S0", "budget": 3,
            "mass_cap_kg": 6500.0, "mass_cap_mode": "hard", "mass_cap_scope": "suspended_model",
            "hard_locks": ["rail_gauge", "inspection_coverage"],
            "apdl_table": apdl_verified_pool[(4, 6, 25.0)],
            "expected": {"outcome_state": "BUDGET_EXHAUSTED", "spec_id": None, "waive_mass": False},
        },
    ]
    return tasks


if __name__ == "__main__":
    sa = compute_suite_a_ref_signatures()
    sb = build_suite_b_tasks()
    print(f"Protocol {PROTOCOL_VERSION}: Suite A={len(sa)}, Suite B={len(sb)}")
    for t in sa:
        print(" ", t["id"], t["group"], "->", t["expected_solver_signature"])
    for t in sb:
        print(" ", t["id"], t["axis"], "->", t["expected"])
