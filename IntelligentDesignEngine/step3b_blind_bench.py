"""Frozen briefs only. No witness designs, labels or answer keys enter model prompts."""
from dataclasses import asdict
from .bridgecar_bench_spec import BenchCase, BoxBoundary, READY, TIER_2
from .live_llm_provider import digest
from .step3b_physics import compile_contract_v3b

H1 = BenchCase("H1", "城市高架窄底老桥限载箱梁",
    "城市高架窄底老桥限载箱梁，额定载荷15 kN，单轮轮压上限22 kN，优先轮压和交期。",
    BoxBoundary(15200, 6600, 3450, 4500, web_top_mm=10200), READY, TIER_2)
H2 = BenchCase("H2", "宽幅非对称带障碍 X 撑箱梁",
    "宽幅非对称箱梁，额定载荷20 kN，采用X撑，单轮轮压上限38 kN，优先刚度和越障。",
    BoxBoundary(22500, 9200, 5300, 6200, obstacle_mm=1600, offset_mm=450), READY, TIER_2)
BLIND = (H1, H2)

# Axis order is explicit and independent of dict serialization.
AXES = ("cost", "stock_lead_time", "mass", "stiffness", "overturning_safety",
        "wheel_pressure", "obstacle_reach")
PREFERENCES = {"经济快交": (32,28,10,8,8,7,7), "高刚度高安全": (6,6,6,32,30,10,10),
               "低轮压护桥": (7,6,16,8,12,43,8)}


def preference_contracts():
    from .bridgecar_bench_spec import BENCHMARKS
    case = next(c for c in BENCHMARKS if c.case_id == "L4_01")
    return {label: compile_contract_v3b(case.task, case.envelope(),
            objective_weights=dict(zip(AXES, (v/100 for v in weights))))
            for label, weights in PREFERENCES.items()}


def compare_routes(routes, weights):
    if not 2 <= len(routes) <= 3 or len({r["skeleton_sha256"] for r in routes}) != len(routes):
        raise ValueError("expected two or three distinct designs")
    if len({r["contract_sha256"] for r in routes}) != 1:
        raise ValueError("different contracts")
    rows = []
    for r in routes:
        axes = r["objectives"]
        dominated = [p["skeleton_sha256"] for p in routes if p["passed"]
                     and all(p["objectives"][k] <= axes[k] for k in AXES)
                     and any(p["objectives"][k] < axes[k] for k in AXES)]
        rows.append(dict(skeleton_sha256=r["skeleton_sha256"], dominated_by=dominated,
                         score=sum(weights[k]*axes[k] for k in AXES), objectives=dict(axes),
                         eligible=r["passed"] and not dominated, violations=r["violations"]))
    best = min((r for r in rows if r["eligible"]), key=lambda r: r["score"], default=None)
    return dict(routes=rows, recommended=best and best["skeleton_sha256"], engineering_release=False)


def direct_prompt(case):
    from .step3b_physics import bench_section
    section = bench_section(case)
    data = section.to_dict() if section is not None else {}
    for key in ("source", "source_sha256", "datum_basis","applicability_tier","recommended_angle_deg"):
        data.pop(key, None)
    from .step3b_tools import TUBES
    from .live_llm_provider import encode
    return ("综合原始文字与全部断面附件直接设计，一轮提交完整方案、依据和目标。"
            "不要求重复录入附件已有尺寸，不使用工具。仅在缺少必要信息时追问。"
            "按给定目录选择整数管，门架宽度严格小于160 mm。"+
            encode(dict(brief=case.task, attachment=data, catalog=TUBES)).decode())


FROZEN_SHA256 = "01a2f878b1b135cf323d28f7e10faa98ca4046b4f175c3dd017cb0ab7f548226"


def blind_digest():
    return digest([asdict(c) for c in BLIND])

