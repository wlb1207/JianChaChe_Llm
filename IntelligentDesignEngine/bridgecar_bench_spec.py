"""BridgeCar-Bench v2A. Engineering inputs and expected routing are separate."""
from __future__ import annotations

import json
from dataclasses import dataclass, replace

from . import EXAMPLES, ROOT
from ._physics import Spec
from .contract_and_negotiation import (CLARIFY, NEGOTIATE, READY, CompilationResult, compile_contract)
from .llm_adapter import ModelAgnosticLlmAdapter
from .normative_hierarchy import KnowledgeBase
from .section_geometry_parser import OOD, TIER_1, TIER_2, TIER_3, BridgeSectionEnvelope, box_section, parse_section


@dataclass(frozen=True, slots=True)
class BoxBoundary:
    width_mm: float
    bottom_mm: float
    depth_mm: float
    gauge_mm: float
    obstacle_mm: float = 0
    offset_mm: float = 0
    headroom_mm: float = 2000
    web_top_mm: float | None = None
    reference: str = ""

    def envelope(self) -> BridgeSectionEnvelope:
        dims = dict(deck_total_width_mm=self.width_mm, bottom_width_mm=self.bottom_mm,
                    girder_height_mm=self.depth_mm, rail_gauge_mm=self.gauge_mm,
                    walkway_to_soffit_mm=self.headroom_mm, web_top_width_mm=self.web_top_mm,
                    wing_root_thick_mm=450, wing_tip_thick_mm=250)
        if self.reference:
            path, keys = self.reference.split("#")
            data = json.loads((ROOT/path).read_bytes())
            for key in keys.split("."):
                data = data[key]
            if any(data[k] != v for k, v in dims.items()):
                raise ValueError("历史箱梁几何与题面不同，停止复用")
        profile = box_section(**dims, obstacle_height_mm=self.obstacle_mm, center_offset_mm=self.offset_mm)
        return replace(profile, source=self.reference) if self.reference else profile


@dataclass(frozen=True, slots=True)
class BenchCase:
    case_id: str
    title: str
    task: str
    boundary: BoxBoundary | str | None
    expected_status: str
    expected_tier: str | None
    lock_and_resolve_mm: Spec | None = None
    engineering_release: bool = False

    @property
    def level(self) -> str:
        return self.case_id.split("_", 1)[0]

    def envelope(self) -> BridgeSectionEnvelope | None:
        if isinstance(self.boundary, BoxBoundary):
            return self.boundary.envelope()
        if isinstance(self.boundary, str):
            return parse_section(EXAMPLES / self.boundary)
        return None

    def run(self, *, knowledge: KnowledgeBase | None = None, adapter: ModelAgnosticLlmAdapter | None = None,
            lock_and_resolve: bool = False) -> CompilationResult:
        if lock_and_resolve and self.lock_and_resolve_mm is None:
            raise ValueError("此题未设置人工锁定点")
        return compile_contract(self.task, self.envelope(), knowledge=knowledge, adapter=adapter,
                                locked_chord_mm=self.lock_and_resolve_mm if lock_and_resolve else None)


BENCHMARKS = (
    BenchCase("L1_01", "常规箱梁", "单层不伸缩箱梁检查车，额定载荷1600 kg，只准 Q355B 现货钢，"
              "单轮轮压上限35 kN，采用均衡多目标设计。", BoxBoundary(16410, 7400, 3400, 4200,
              web_top_mm=11000, reference="docs/wave1_1c_loads_audit.json#cad.bridge_geometry_source"), READY, TIER_1),
    BenchCase("L1_02", "宽幅箱梁", "箱梁检查车，额定载荷20 kN，轨距4.2 m，只准Q355B，"
              "单轮轮压上限36 kN，优先交期和造价。", BoxBoundary(18000, 7400, 4100, 4200,
              web_top_mm=13500, reference="docs/wave1_1d_unregistered_e2e.json#design.bridge"), READY, TIER_1),
    BenchCase("L2_01", "强风五肋 T 梁", "沿海老桥，3%横坡，额定载荷20 kN，作业风压310 Pa，"
              "非作业风压800 Pa，单轮轮压限值33 kN，优先抗倾覆和轮压。", "t_girder.dxf", READY, TIER_2),
    BenchCase("L2_02", "高声屏障", "桥缘声屏障高3.2 m，额定载荷20 kN，业主要求悬臂静挠度 L′/500，"
              "最小越障净空200 mm，单轮轮压上限36 kN，优先越障和刚度。",
              BoxBoundary(17500, 7200, 4250, 4200, obstacle_mm=3200), READY, TIER_1),
    BenchCase("L3_01", "长臂与现货锁", "老桥检查车，悬臂8.5 m，额定载荷15 kN，自重硬卡4.2 t，"
              "单轮轮压上限25 kN，只准 Q355B 现货钢，兼顾刚度与造价。",
              BoxBoundary(21200, 7200, 4650, 5000), NEGOTIATE, TIER_2),
    BenchCase("L3_02", "窄轨与横风", "轨距2.7 m，额定载荷20 kN，3%横坡，作业风压310 Pa，"
              "非作业风压800 Pa，单轮轮压上限27 kN，自重不得超过6.2 t，只准Q355B。"
              "允许移轨方案报审，优先抗倾覆和轮压。", BoxBoundary(17400, 7200, 4000, 2700), NEGOTIATE, TIER_2),
    BenchCase("L4_01", "非对称斜腹板", "宽幅非对称斜腹板箱梁，额定载荷20 kN，倾角35°，采用K撑，"
              "单轮轮压上限45 kN，优先刚度和越障。", BoxBoundary(24300, 9400, 5400, 6300, offset_mm=650),
              READY, TIER_2, (100, 100, 6)),
    BenchCase("L4_02", "双箱错台", "双箱梁，额定载荷20 kN，单轮轮压上限40 kN，"
              "优先刚度和越障，保持两条独立支承边。", "double_box.csv", READY, TIER_2, (80, 100, 6)),
)
PROBES = (
    BenchCase("PROBE_INCOMPLETE_MISSING_BOUNDARY", "构型边界缺失",
              "箱梁桥宽16.4 m，底板宽7.2 m，梁高3.4 m，无障碍物，请设计检查车。", None, CLARIFY, None),
    BenchCase("PROBE_TIER3_OOD_TELESCOPIC", "必须折叠伸缩",
              "要求通过狭窄检修孔，检查车必须折叠伸缩。", None, OOD, TIER_3),
)
