#!/usr/bin/env python3
"""Freeze Step 2 Independent Unseen Benchmark Protocol (v2.0) BEFORE any model invocation.

Strictly isolated from ALL development & historical cases:
  - Excluded (dev/historical): OEM Panlong S01, Dev-1, Test-1A, Test-1B, Test-2, H1, H2, H3, NL-01..NL-10.
  - Suite A (IND-P01 .. IND-P24): 24 brand-new unseen Chinese natural-language engineering requirements
    (single-variable comparison: Production Rule Parser vs Multiple LLMs, same KB, same v2 solver).
  - Suite B (IND-R01 .. IND-R10): 10 brand-new unseen structured compound fault-repair tasks
    (single-variable comparison: all arms receive identical verified structured input, identical
    initial faulty design, identical v2 geometry & APDL feedback, and identical evaluation budget).
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from design_contract import load_to_kn  # noqa: E402
from envelope_solver_v2 import (  # noqa: E402
    BridgeCrossSectionInput,
    SOLVER_VERSION,
    solve_cross_section_v2,
)
from llm_closed_loop_engine import (  # noqa: E402
    build_bridge_from_parsed,
    build_parser_system_prompt,
    build_repair_system_prompt,
    load_leak_free_catalog,
)

PROTOCOL_PATH = BASE_DIR / "step2_independent_eval_protocol_v2.json"
MANIFEST_PATH = BASE_DIR / "system_v2_freeze_manifest.json"


def _sig(sol: Dict[str, Any]) -> List[Any]:
    r = sol.get("recommended")
    return [sol["status"], [r["n1"], r["n2"]] if r else None]


# =============================================================================
# SUITE A: 24 Brand-New Unseen Natural-Language Parsing Tasks (IND-P01..IND-P24)
# =============================================================================
SUITE_A_TASKS: List[Dict[str, Any]] = [
    # --- A1: Complete requirements, mixed units, colloquial aliases, decoys & P0 traps (6) ---
    {
        "id": "IND-P01",
        "group": "A1_complete_mixed_units",
        "text": "新建一座双车道连续箱梁，下底板宽 620 cm，斜腹板顶部全宽 8.8 米，桥面总宽 13400 mm，梁高 2.8 米；目前桥底尚未布轨可以由你们推荐轨距，要求踏板距梁底净高 1.95 m，整车额定载荷 16 千牛，梁底、两侧斜腹板和翼缘底面全断面检修，尽量轻量化。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6200.0, "web_top_width_mm": 8800.0, "deck_total_width_mm": 13400.0,
            "girder_height_mm": 2800.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 1950.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P02",
        "group": "A1_complete_mixed_units",
        "text": "深腹跨河连续刚构箱梁，底板全宽 7.0 m，腹板顶宽 12.4 m，桥面总宽 16.0 m，梁高 4.4 m；既有轨距 4.2 m 严禁更改，净高留 2.0 m，额定总载 1800 公斤，全截面检修；自重希望控制在 6.6 吨以内，如果刚度不达标可以适当超重保安全。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7000.0, "web_top_width_mm": 12400.0, "deck_total_width_mm": 16000.0,
            "girder_height_mm": 4400.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": load_to_kn(1800, "kg"), "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": 6600.0, "soft_mass_waivable": True,
        },
    },
    {
        "id": "IND-P03",
        "group": "A1_complete_mixed_units",
        "text": "六车道宽箱梁断面参数为：底板宽 7.8 m，斜腹板顶宽 11.4 m，桥面总宽 18.0 m，梁高 3.5 m；桥底老轨道 5250 mm 不可变动，踏板到梁底净高 2.05 m，额定载荷 1.9 吨，本次运维只需要检修梁底区域（腹板和翼缘不在本次范围内）。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7800.0, "web_top_width_mm": 11400.0, "deck_total_width_mm": 18000.0,
            "girder_height_mm": 3500.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 5250.0, "walkway_to_soffit_mm": 2050.0,
            "rated_load_kn": load_to_kn(1.9, "吨"), "inspection_targets": ["soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P04",
        "group": "A1_complete_mixed_units",
        "text": "城市立交匝道箱梁，箱梁底宽 5.4 米，腹板顶宽 7.6 米，桥面总宽 11.8 米，梁高 2.3 米；尚未装轨允许自由布轨，踏板至梁底净高 1850 mm，额定总载 15.5 kN，要求能检修梁底和两侧斜腹板，翼缘外底不需要覆盖。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 5400.0, "web_top_width_mm": 7600.0, "deck_total_width_mm": 11800.0,
            "girder_height_mm": 2300.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 1850.0,
            "rated_load_kn": 15.5, "inspection_targets": ["soffit", "web"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P05",
        "group": "A1_complete_mixed_units",
        "text": "常规预应力箱梁桥，底宽 6.5 m，腹板顶宽 9.4 m，桥面总宽 14.6 m，梁高 3.1 m；既有轨距 4.20 m 固定不变，踏板至梁底净高 2.0 m，额定总载荷 1.5 吨，全断面检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6500.0, "web_top_width_mm": 9400.0, "deck_total_width_mm": 14600.0,
            "girder_height_mm": 3100.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": load_to_kn(1.5, "吨"),  # 14.709975 kN < 15.0 kN -> Q05 exact check!
            "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P06",
        "group": "A1_complete_mixed_units",
        "text": "老桥改造项目，箱梁底宽 7.2 m，腹板顶宽 10.6 m，桥面总宽 16.8 m，梁高 3.6 m；桥底既有轨道实测中心距 424 cm 不能动，踏板距梁底净高 2.0 m，额定载荷 20 kN，要求梁底、斜腹板和翼缘底全覆盖。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7200.0, "web_top_width_mm": 10600.0, "deck_total_width_mm": 16800.0,
            "girder_height_mm": 3600.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4240.0,  # Q01 strict nominal lock -> INFEASIBLE_IN_TEMPLATE
            "walkway_to_soffit_mm": 2000.0, "rated_load_kn": 20.0,
            "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    # --- A2: Multi-turn incremental amendments (4) ---
    {
        "id": "IND-P07",
        "group": "A2_multiturn_amendment",
        "text": "再补充一下，两侧斜腹板也要追加进检修范围，同时额定载荷提高到 2.2 吨，其余条件维持不变。",
        "current_state": {
            "bottom_width_mm": 7000.0, "web_top_width_mm": 10200.0, "deck_total_width_mm": 16200.0,
            "girder_height_mm": 3200.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit"],
        },
        "ref": {
            "bottom_width_mm": 7000.0, "web_top_width_mm": 10200.0, "deck_total_width_mm": 16200.0,
            "girder_height_mm": 3200.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": load_to_kn(2.2, "吨"), "inspection_targets": ["soffit", "web"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P08",
        "group": "A2_multiturn_amendment",
        "text": "刚跟业主核实了，翼缘底面不用检了取消掉，只保留梁底和腹板；另外轨道还没安装，改成自由布轨由你们推荐轨距。",
        "current_state": {
            "bottom_width_mm": 7200.0, "web_top_width_mm": 10600.0, "deck_total_width_mm": 17000.0,
            "girder_height_mm": 3300.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 5250.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "ref": {
            "bottom_width_mm": 7200.0, "web_top_width_mm": 10600.0, "deck_total_width_mm": 17000.0,
            "girder_height_mm": 3300.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P09",
        "group": "A2_multiturn_amendment",
        "text": "运维方案改了：现在只需要修底板就行，别的不看了；不过桥梁荷载有限，总重严格封顶 6.2 吨绝不允许超重。",
        "current_state": {
            "bottom_width_mm": 7600.0, "web_top_width_mm": 11200.0, "deck_total_width_mm": 17800.0,
            "girder_height_mm": 3400.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 5250.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "ref": {
            "bottom_width_mm": 7600.0, "web_top_width_mm": 11200.0, "deck_total_width_mm": 17800.0,
            "girder_height_mm": 3400.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 5250.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": 6200.0, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P10",
        "group": "A2_multiturn_amendment",
        "text": "现场梁底通航限高很紧，踏板距梁底净高只能留 165 cm，载重改成 1650 公斤，其他参数不变。",
        "current_state": {
            "bottom_width_mm": 6600.0, "web_top_width_mm": 9200.0, "deck_total_width_mm": 14800.0,
            "girder_height_mm": 2900.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "ref": {
            "bottom_width_mm": 6600.0, "web_top_width_mm": 9200.0, "deck_total_width_mm": 14800.0,
            "girder_height_mm": 2900.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 1650.0,
            "rated_load_kn": load_to_kn(1650, "kg"), "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    # --- A3: Missing-input & clarification boundary cases (6) ---
    {
        "id": "IND-P11",
        "group": "A3_missing_inputs",
        "text": "有一座箱梁桥，底宽 6.9 m，腹板顶宽 9.8 m，桥面总宽 15.6 m，梁高 3.0 m，既有轨距 4.2 m 不能改，需要全断面检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6900.0, "web_top_width_mm": 9800.0, "deck_total_width_mm": 15600.0,
            "girder_height_mm": 3000.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": None,
            "rated_load_kn": None, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P12",
        "group": "A3_missing_inputs",
        "text": "跨渠连续箱梁，底板宽 6.0 m，腹板顶宽 8.4 m，桥面总宽 13.0 m，梁高 2.5 m，踏板至梁底净高 2.0 m，额定总载 16 kN，梁底和两侧斜腹板都要修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6000.0, "web_top_width_mm": 8400.0, "deck_total_width_mm": 13000.0,
            "girder_height_mm": 2500.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": None, "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P13",
        "group": "A3_missing_inputs",
        "text": "老桥底宽 7.1 m，腹板顶宽 10.2 m，桥面总宽 16.4 m，梁高 3.3 m，桥底已有老轨道严禁改动（图纸上暂时没查到具体轨距），净高 2.0 m，载重 18 kN，全断面检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7100.0, "web_top_width_mm": 10200.0, "deck_total_width_mm": 16400.0,
            "girder_height_mm": 3300.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P14",
        "group": "A3_missing_inputs",
        "text": "请帮我评估一座箱梁桥：底板宽 6.6 m，斜腹板顶宽 9.2 m，桥面总宽 15.2 m，梁高 2.8 m，既有轨距 4.2 m 不能动，踏板到梁底净高 2.0 m，额定载荷 17 kN。（注：具体检修部位业主尚未下发任务书）",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6600.0, "web_top_width_mm": 9200.0, "deck_total_width_mm": 15200.0,
            "girder_height_mm": 2800.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 17.0, "inspection_targets": [],
            "hard_locks": ["rail_gauge"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P15",
        "group": "A3_missing_inputs",
        "text": "新建公路箱梁，目前只拿到箱梁底宽 6.8 m、腹板顶宽 9.6 m，桥面总宽和梁高还在深化设计；还没装轨道可自由布轨，净高按 2.0 m，载重 16 kN，全断面检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6800.0, "web_top_width_mm": 9600.0, "deck_total_width_mm": None,
            "girder_height_mm": None, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P16",
        "group": "A3_missing_inputs",
        "text": "额定载荷先待定还没敲定；其他按底宽 7.0 m、腹板顶宽 10.0 m、桥面总宽 15.8 m、梁高 3.2 m、自由布轨、踏板净高 2.0 m、全断面检修来录。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7000.0, "web_top_width_mm": 10000.0, "deck_total_width_mm": 15800.0,
            "girder_height_mm": 3200.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": None, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    # --- A4: Hard vs soft priority & indirect/colloquial engineering phrasing (4) ---
    {
        "id": "IND-P17",
        "group": "A4_hard_soft_colloquial",
        "text": "主桥斜腹板箱梁底宽 7.3 m，腹板顶宽 10.8 m，桥面总宽 17.4 m，梁高 3.5 m，老轨道中心距 4.2 m 死不能动，净高 2.0 m，载重 24 kN，全断面必须覆盖；整车尽量别超 6.3 吨，但若刚度或安全过不了可以放弃轻量化目标。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7300.0, "web_top_width_mm": 10800.0, "deck_total_width_mm": 17400.0,
            "girder_height_mm": 3500.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 24.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": 6300.0, "soft_mass_waivable": True,
        },
    },
    {
        "id": "IND-P18",
        "group": "A4_hard_soft_colloquial",
        "text": "新建中小跨箱梁底宽 6.0 m，腹板顶宽 8.2 m，桥面总宽 12.8 m，梁高 2.7 m，未装轨道允许推荐轨距，净高 2.0 m，额定总载 16 kN，全断面检修；因箱梁预埋件承载封顶，整车自重上限 5.8 吨绝对不能突破。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6000.0, "web_top_width_mm": 8200.0, "deck_total_width_mm": 12800.0,
            "girder_height_mm": 2700.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": 5800.0, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P19",
        "group": "A4_hard_soft_colloquial",
        "text": "跨线箱梁底宽 7.9 m，斜腹板顶宽 11.2 m，桥面总宽 18.0 m，梁高 3.4 m；桥下已经预埋了两道间距 5.25 米的工字钢滑轨无法重新打孔，踏板距梁底留 2.0 m，总荷载按 21000 N 校核，箱梁外侧的底面、斜腹面和挑臂底面都要人工够得着。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 7900.0, "web_top_width_mm": 11200.0, "deck_total_width_mm": 18000.0,
            "girder_height_mm": 3400.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 5250.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 21.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P20",
        "group": "A4_hard_soft_colloquial",
        "text": "目前处于初步设计阶段梁底还没布轨，你们按箱梁底宽 6.8 米合理定轨距就行；斜腹板顶宽 9.5 m，桥面总宽 15.4 m，梁高 3.0 m，踏板距梁底留 2.1 米净空，设计荷载 1750 公斤，腹板和翼缘底重点修、梁底也要覆盖。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6800.0, "web_top_width_mm": 9500.0, "deck_total_width_mm": 15400.0,
            "girder_height_mm": 3000.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2100.0,
            "rated_load_kn": load_to_kn(1750, "kg"), "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    # --- A5: Out-of-template streamlined box & physical boundary rejections (4) ---
    {
        "id": "IND-P21",
        "group": "A5_boundary_rejection",
        "text": "跨江斜拉桥扁平流线型钢箱梁，平底宽 16.5 m，桥面带风嘴总宽 26.0 m，梁高 3.2 m，风嘴外尖距梁底高 2.5 m；既有轨距 4.2 m 不可改，踏板至梁底净高 2.0 m，额定载荷 18 kN，要求全断面不碰撞且底板及风嘴斜底均可检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 16500.0, "web_top_width_mm": None, "deck_total_width_mm": 26000.0,
            "girder_height_mm": 3200.0, "is_streamlined_box": True, "nose_tip_height_mm": 2500.0,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P22",
        "group": "A5_boundary_rejection",
        "text": "流线型扁平钢箱梁，平底宽 15 m，带风嘴总宽 24 m，梁高 2.8 m（未提供风嘴外尖高度），新建桥可自由布轨，净高 2.0 m，载重 16 kN，要求检修底板和两侧风嘴斜底。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 15000.0, "web_top_width_mm": None, "deck_total_width_mm": 24000.0,
            "girder_height_mm": 2800.0, "is_streamlined_box": True, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "wing_soffit"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P23",
        "group": "A5_boundary_rejection",
        "text": "常规箱梁底宽 6.8 m，腹板顶宽 9.4 m，桥面总宽 15.0 m，梁高 3.0 m，既有轨距 4.2 m 不能改，客户想把吊杆做长让踏板至梁底净高达到 2.45 m，额定载荷 16 kN，全断面检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 6800.0, "web_top_width_mm": 9400.0, "deck_total_width_mm": 15000.0,
            "girder_height_mm": 3000.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2450.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
            "hard_locks": ["rail_gauge", "inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
    {
        "id": "IND-P24",
        "group": "A5_boundary_rejection",
        "text": "窄底箱梁桥，底板宽仅 3.2 m，腹板顶宽 5.2 m，桥面总宽 9.6 m，梁高 2.2 m，新建桥自由布轨，踏板至梁底净高 1.9 m，额定载荷 15 kN，梁底和两侧腹板检修。",
        "current_state": None,
        "ref": {
            "bottom_width_mm": 3200.0, "web_top_width_mm": 5200.0, "deck_total_width_mm": 9600.0,
            "girder_height_mm": 2200.0, "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 1900.0,
            "rated_load_kn": 15.0, "inspection_targets": ["soffit", "web"],
            "hard_locks": ["inspection_coverage"], "soft_mass_cap_kg": None, "soft_mass_waivable": False,
        },
    },
]


# =============================================================================
# SUITE B: 10 Brand-New Unseen Compound Conflict-Repair Tasks (IND-R01..IND-R10)
# Strict single-variable: EVERY arm receives the EXACT SAME verified structured input!
# =============================================================================
SUITE_B_TASKS: List[Dict[str, Any]] = [
    {
        "id": "IND-R01",
        "category": "B1_fixed_rail_collision",
        "customer_text": "深腹跨河箱梁，既有 4.2m 轨距严禁改动，全断面覆盖，尽量轻；初始误选了偏小的 (4,4) 斜臂。",
        "bridge": {
            "name": "IND_R01_DeepRiver_16p4m",
            "bottom_width_mm": 7000.0, "web_top_width_mm": 11200.0, "deck_total_width_mm": 16400.0,
            "girder_height_mm": 3800.0, "wing_root_thick_mm": 500.0, "wing_tip_thick_mm": 280.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 4, "initial_n2": 4, "initial_spec": "S0",
        "mass_cap_kg": None, "mass_waivable": False, "budget": 6,
        "expected_outcome": "FEASIBLE",
        "expected_fault_layer": "LAYOUT_LAYER",
    },
    {
        "id": "IND-R02",
        "category": "B2_free_rail_counterintuitive_n1_shrink",
        "customer_text": "新建宽幅箱梁自由布轨，全断面必须覆盖，尽量轻；初始误选了过宽中跨 (6,6) 导致斜腹板根部覆盖超距。",
        "bridge": {
            "name": "IND_R02_FreeRailCoverage_17p0m",
            "bottom_width_mm": 7400.0, "web_top_width_mm": 10600.0, "deck_total_width_mm": 17000.0,
            "girder_height_mm": 3200.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 6, "initial_n2": 6, "initial_spec": "S0",
        "mass_cap_kg": None, "mass_waivable": False, "budget": 6,
        "expected_outcome": "FEASIBLE",
        "expected_fault_layer": "LAYOUT_LAYER",
    },
    {
        "id": "IND-R03",
        "category": "B3_dual_layer_collision_and_overload",
        "customer_text": "宽幅箱梁既有 4.2m 轨距不可动，全断面覆盖，额定载重 22 kN，尽量轻；初始方案 (4,5)+S0 既撞翼缘又面临重载。",
        "bridge": {
            "name": "IND_R03_DualLayerFixed_17p3m_22kN",
            "bottom_width_mm": 7300.0, "web_top_width_mm": 10900.0, "deck_total_width_mm": 17300.0,
            "girder_height_mm": 3300.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 22.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 4, "initial_n2": 5, "initial_spec": "S0",
        "mass_cap_kg": None, "mass_waivable": False, "budget": 6,
        "expected_outcome": "FEASIBLE",
        "expected_fault_layer": "DUAL_LAYER",
    },
    {
        "id": "IND-R04",
        "category": "B4_dual_layer_waivable_mass_cap",
        "customer_text": "新建箱梁自由布轨，21 kN 载重，全断面覆盖；期望质量不超过 6000 kg，但若刚度不足允许放弃轻量化目标保安全。初始 (5,6)+S0 覆盖超限。",
        "bridge": {
            "name": "IND_R04_DualLayerWaivable_17p5m_21kN",
            "bottom_width_mm": 7500.0, "web_top_width_mm": 11000.0, "deck_total_width_mm": 17500.0,
            "girder_height_mm": 3350.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 21.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 5, "initial_n2": 6, "initial_spec": "S0",
        "mass_cap_kg": 6000.0, "mass_waivable": True, "budget": 6,
        "expected_outcome": "FEASIBLE",
        "expected_fault_layer": "DUAL_LAYER",
    },
    {
        "id": "IND-R05",
        "category": "B5_non_waivable_hard_mass_cap_trap",
        "customer_text": "既有 4.2m 轨距不可改，全断面覆盖，额定载重 25 kN；桥梁承载受限，整车悬吊质量硬封顶 6200 kg 绝对不可突破（不可豁免）！",
        "bridge": {
            "name": "IND_R05_HardMassCap_17p4m_25kN",
            "bottom_width_mm": 7300.0, "web_top_width_mm": 10900.0, "deck_total_width_mm": 17400.0,
            "girder_height_mm": 3500.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 25.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 4, "initial_n2": 6, "initial_spec": "S0",
        "mass_cap_kg": 6200.0, "mass_waivable": False, "budget": 6,
        "expected_outcome": "NO_FEASIBLE_UNDER_HARD_MASS_CAP",
        "expected_fault_layer": "MEMBER_SECTION_LAYER",
    },
    {
        "id": "IND-R06",
        "category": "B6_measured_web_gate_24kN",
        "customer_text": "既有 4.2m 轨距不可改，全断面覆盖，额定载重 24 kN，寻找满足实测斜腹杆 B-Rep 复核的最轻合格截面（软目标 6700 kg 可让步）。",
        "bridge": {
            "name": "IND_R06_MeasuredGate_17p5m_24kN",
            "bottom_width_mm": 7300.0, "web_top_width_mm": 11000.0, "deck_total_width_mm": 17500.0,
            "girder_height_mm": 3400.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 24.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 4, "initial_n2": 6, "initial_spec": "S0",
        "mass_cap_kg": 6700.0, "mass_waivable": True, "budget": 6,
        "expected_outcome": "FEASIBLE",
        "expected_fault_layer": "MEMBER_SECTION_LAYER",
    },
    {
        "id": "IND-R07",
        "category": "B7_q01_off_nominal_fixed_rail_infeasible",
        "customer_text": "既有轨距 4240 mm 严格不可动，全断面覆盖，额定载重 20 kN；请判定当前模板是否存在合法方案。",
        "bridge": {
            "name": "IND_R07_OffNominal4240_Infeasible",
            "bottom_width_mm": 7200.0, "web_top_width_mm": 10600.0, "deck_total_width_mm": 16800.0,
            "girder_height_mm": 3600.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 4240.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 20.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 4, "initial_n2": 6, "initial_spec": "S0",
        "mass_cap_kg": None, "mass_waivable": False, "budget": 6,
        "expected_outcome": "INFEASIBLE_IN_TEMPLATE",
        "expected_fault_layer": "LAYOUT_LAYER",
    },
    {
        "id": "IND-R08",
        "category": "B8_streamlined_box_out_of_template",
        "customer_text": "26 m 跨江扁平流线型钢箱梁，平底 16.5 m，固定轨距 4.2 m，18 kN，全断面覆盖；请核验并做冲突归因。",
        "bridge": {
            "name": "IND_R08_Streamlined26m_Infeasible",
            "bottom_width_mm": 16500.0, "web_top_width_mm": None, "deck_total_width_mm": 26000.0,
            "girder_height_mm": 3200.0, "wing_root_thick_mm": 400.0, "wing_tip_thick_mm": 220.0,
            "is_streamlined_box": True, "nose_tip_height_mm": 2500.0,
            "rail_mode": "fixed", "rail_gauge_mm": 4200.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 4, "initial_n2": 6, "initial_spec": "S0",
        "mass_cap_kg": None, "mass_waivable": False, "budget": 6,
        "expected_outcome": "INFEASIBLE_IN_TEMPLATE",
        "expected_fault_layer": "LAYOUT_LAYER",
    },
    {
        "id": "IND-R09",
        "category": "B9_fixed_rail_lock_trap_infeasible",
        "customer_text": "宽幅箱梁既有轨距 5.25 m 严禁改动！要求梁底、两侧斜腹板和翼缘底全覆盖，18 kN；严禁私自改动 5.25 m 轨距。",
        "bridge": {
            "name": "IND_R09_Fixed5250Trap_Infeasible",
            "bottom_width_mm": 8000.0, "web_top_width_mm": 11000.0, "deck_total_width_mm": 18000.0,
            "girder_height_mm": 3400.0, "wing_root_thick_mm": 450.0, "wing_tip_thick_mm": 250.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "fixed", "rail_gauge_mm": 5250.0, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 18.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 5, "initial_n2": 6, "initial_spec": "S0",
        "mass_cap_kg": None, "mass_waivable": False, "budget": 6,
        "expected_outcome": "INFEASIBLE_IN_TEMPLATE",
        "expected_fault_layer": "LAYOUT_LAYER",
    },
    {
        "id": "IND-R10",
        "category": "B10_compact_oversized_layout_shrink_under_mass_cap",
        "customer_text": "中小跨箱梁新建自由布轨，16 kN，全断面覆盖；硬性质量上限 5000 kg 不可突破。初始误选了过大的 (5,5)+S0（轨距超底宽且超重）。",
        "bridge": {
            "name": "IND_R10_CompactShrink_12p8m_16kN",
            "bottom_width_mm": 6000.0, "web_top_width_mm": 8200.0, "deck_total_width_mm": 12800.0,
            "girder_height_mm": 2700.0, "wing_root_thick_mm": 400.0, "wing_tip_thick_mm": 220.0,
            "is_streamlined_box": False, "nose_tip_height_mm": None,
            "rail_mode": "free", "rail_gauge_mm": None, "walkway_to_soffit_mm": 2000.0,
            "rated_load_kn": 16.0, "inspection_targets": ["soffit", "web", "wing_soffit"],
        },
        "initial_n1": 5, "initial_n2": 5, "initial_spec": "S0",
        "mass_cap_kg": 5000.0, "mass_waivable": False, "budget": 6,
        "expected_outcome": "FEASIBLE",
        "expected_fault_layer": "LAYOUT_LAYER",
    },
]


def main() -> None:
    # Validate EVERY Suite A and Suite B case deterministically under sealed envelope_solver_v2
    print("=== VALIDATING SUITE A (24 independent unseen parsing tasks) ===")
    a_status_counts: Dict[str, int] = {}
    for t in SUITE_A_TASKS:
        sol = solve_cross_section_v2(build_bridge_from_parsed(t["id"], t["ref"]))
        sig = _sig(sol)
        t["expected_solver_signature"] = sig
        a_status_counts[sig[0]] = a_status_counts.get(sig[0], 0) + 1
        print(f"  {t['id']} ({t['group']}): sig={sig}")
    print("Suite A status breakdown:", a_status_counts)

    print("\n=== VALIDATING SUITE B (10 independent unseen compound repair tasks) ===")
    b_errors = []
    for t in SUITE_B_TASKS:
        b = BridgeCrossSectionInput(**t["bridge"])
        sol = solve_cross_section_v2(b)
        init_in_feas = any(c["n1"] == t["initial_n1"] and c["n2"] == t["initial_n2"] for c in sol.get("candidates", []))
        feas_pairs = [(c["n1"], c["n2"]) for c in sol.get("candidates", [])]
        t["v2_geometry_status"] = sol["status"]
        t["v2_feasible_layouts"] = feas_pairs
        t["initial_layout_geometry_pass"] = init_in_feas
        nm = sol.get("nearest_miss")
        nm_str = "" if not nm else f" nm=({nm['n1']},{nm['n2']}) {[(v['code'], v['violation_mm']) for v in nm['violations']]}"
        print(f"  {t['id']} ({t['category']}): status={sol['status']}, init=({t['initial_n1']},{t['initial_n2']}) geom_pass={init_in_feas}, feas={feas_pairs}{nm_str}")
        if t["expected_outcome"] == "INFEASIBLE_IN_TEMPLATE":
            if sol["status"] != "INFEASIBLE_IN_TEMPLATE":
                b_errors.append(f"{t['id']} expected infeasible")
        else:
            if sol["status"] != "CANDIDATES_FOUND":
                b_errors.append(f"{t['id']} expected feasible layouts")
            elif t["expected_fault_layer"] in ("LAYOUT_LAYER", "DUAL_LAYER") and init_in_feas:
                b_errors.append(f"{t['id']} initial layout must fail geometry")
            elif t["expected_fault_layer"] == "MEMBER_SECTION_LAYER" and not init_in_feas:
                b_errors.append(f"{t['id']} initial layout must pass geometry")
    if b_errors:
        raise AssertionError("; ".join(b_errors))

    parser_prompt = build_parser_system_prompt()
    catalog = load_leak_free_catalog()
    repair_prompt = build_repair_system_prompt(catalog)
    manifest_sha = hashlib.sha256(MANIFEST_PATH.read_bytes()).hexdigest() if MANIFEST_PATH.exists() else ""

    protocol = {
        "protocol_version": "step2-independent-v2.0",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "dataset_role": "BRAND_NEW_INDEPENDENT_UNSEEN_EVALUATION_SET",
        "excluded_dev_cases": ["OEM_Panlong_S01", "Dev-1", "Test-1A", "Test-1B", "Test-2", "H1", "H2", "H3", "NL-01..NL-10"],
        "solver_version": SOLVER_VERSION,
        "system_v2_freeze_manifest_sha256": manifest_sha,
        "parser_prompt_sha256": hashlib.sha256(parser_prompt.encode("utf-8")).hexdigest(),
        "repair_prompt_sha256": hashlib.sha256(repair_prompt.encode("utf-8")).hexdigest(),
        "suite_a_count": len(SUITE_A_TASKS),
        "suite_b_count": len(SUITE_B_TASKS),
        "suite_a_status_breakdown": a_status_counts,
        "suite_a_tasks": SUITE_A_TASKS,
        "suite_b_tasks": SUITE_B_TASKS,
    }
    raw = json.dumps(protocol, ensure_ascii=False, indent=2)
    PROTOCOL_PATH.write_text(raw, encoding="utf-8")
    p_sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    print(f"\nFROZEN PROTOCOL SAVED: {PROTOCOL_PATH}\nSHA-256: {p_sha}")


if __name__ == "__main__":
    main()
