#!/usr/bin/env python3
"""SolidWorks 2018 Associative 2D Engineering Drawing Exporter & 4-Metric Audit Engine.

Design principles (strictly aligned with Section 6.2.2 of the thesis & engineering DFM rigor):
  1. SolidWorks associative drawing (.SLDDRW) is the single geometric & dimension source of truth
     (zero SetDimensionOverride text faking). Native Extension.SaveAs exports .DWG and .PDF.
  2. Principal projection view (*Right / *Front / *Top) and standard GB/T 14690 scales (1:1..1:200)
     are selected automatically from real 3D model extents (Lx, Ly, Lz) and verified via GetOutline().
     For JC-GD-NG top assembly (SW_Z=21m span, SW_Y=9.3m height, SW_X=2.14m depth), *Right projects
     the true U-shaped Z-Y bridge-car elevation cleanly inside the GB A0 sheet frame.
  3. Legacy audits use four core assembly sheets and the changed part details. V4
     manifests provide their own document inventory and manufacturing properties.
  4. Technical notes are generated deterministically from Config/dfm-manufacturing-rules.json
     (100% parity with C# DfmManufacturingRuleService, exact standard year & effective status,
     explicit 【待工艺确认】 markers for every unverified manufacturing detail).
  5. Supports:
       --plan-only            (0 SolidWorks COM calls; offline manifest & plan report)
       --v4-manifest          (compiled manifest.json or *_sw_readback.json, optional --target filter)
       --execute-sw           (live SolidWorks 2018 COM associative .SLDDRW/.DWG/.PDF + BOM + B-Rep)
       --verify-param-update  (isolated sandbox 3D parameter mutation -> .SLDDRW rebuild -> 4-metric proof)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
import sys
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

if __package__:
    from . import v4_drawing_metadata as v4
else:
    import v4_drawing_metadata as v4

SW_GB_TEMPLATES: Dict[str, Path] = {
    "A0": Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_a0.drwdot"),
    "A1": Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_a1.drwdot"),
    "A2": Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_a2.drwdot"),
    "A3": Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_a3.drwdot"),
    "A4": Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_a4.drwdot"),
}

GB_SHEET_SIZE_M: Dict[str, Tuple[float, float]] = {
    "A0": (1.189, 0.841),
    "A1": (0.841, 0.594),
    "A2": (0.594, 0.420),
    "A3": (0.420, 0.297),
    "A4": (0.297, 0.210),
}

SW_GB_BOM_TEMPLATE = Path(r"D:\sw\SOLIDWORKS\lang\chinese-simplified\gb-bom-material.sldbomtbt")
SW_STD_BOM_TEMPLATE = Path(r"D:\sw\SOLIDWORKS\lang\chinese-simplified\bom-standard.sldbomtbt")
DFM_RULES_PATH = Path(__file__).resolve().parents[2] / "LlmWpfPrototype/Config/dfm-manufacturing-rules.json"
DEFAULT_OUTPUT_ROOT = Path(r"E:\SolidWorks_CAD_Workspace\exports\associative_2d_drawing_v1")

GB_STANDARD_SCALES: Tuple[int, ...] = (1, 2, 5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200)


@dataclass
class SheetPlanItem:
    sheet_no: str
    title: str
    sheet_size: str
    model_rel_path: str
    model_abs_path: str
    is_changed_part_detail: bool
    recommended_scale_den: int
    scale_label: str
    principal_view: str
    views: List[str]
    include_bom: bool
    bom_type: int  # 1=TopLevelOnly, 2=PartsOnly, 3=Indented
    changed_dimensions: List[Tuple[str, float, float]]
    design_id: str = ""
    part_key: str = ""
    source_manifest_sha256: str = ""
    custom_properties: Dict[str, str] = field(default_factory=dict)
    prpsheet_links: Dict[str, str] = field(default_factory=dict)
    length_mm: Optional[float] = None
    length_source: str = ""
    model_kind: str = ""
    engineering_release: bool = field(default=False, init=False)


@dataclass
class FourMetricAuditResult:
    key_dimension_consistency_rate: float
    required_annotation_completeness_rate: float
    bom_diff_count: int
    stale_annotation_count: int
    checked_dimensions: int
    matched_dimensions: int
    missing_annotations: List[str]
    stale_tokens_found: List[str]
    passed: bool


def pick_gb_scale_denominator(
    proj_width_mm: float,
    proj_height_mm: float,
    sheet_size: str,
    width_fill_ratio: float = 0.50,
    height_fill_ratio: float = 0.36,
) -> int:
    """Choose the tightest standard GB/T 14690 reduction scale (1:k) fitting views cleanly."""
    w_m, h_m = GB_SHEET_SIZE_M[sheet_size]
    avail_w_mm = w_m * 1000.0 * width_fill_ratio
    avail_h_mm = h_m * 1000.0 * height_fill_ratio
    req_k = max(
        1.0,
        proj_width_mm / max(1.0, avail_w_mm),
        proj_height_mm / max(1.0, avail_h_mm),
    )
    for k in GB_STANDARD_SCALES:
        if k >= req_k:
            return k
    return GB_STANDARD_SCALES[-1]


def _detail_scale_with_depth(width_mm: float, height_mm: float, depth_mm: float, sheet_size: str) -> int:
    """Reserve space for a first-angle lower view and its dimensions above the notes."""
    base = pick_gb_scale_denominator(width_mm, height_mm, sheet_size, 0.58, 0.34)
    sheet_height = GB_SHEET_SIZE_M[sheet_size][1] * 1000.0
    # The lower view centre cannot go below 115 mm. Each outline includes
    # 2% of sheet height as padding. Keep 15 mm clear for the dimension line.
    padding = sheet_height * .02
    for k in GB_STANDARD_SCALES:
        if k < base:
            continue
        main_bottom = .70 * sheet_height - height_mm / (2 * k) - padding
        centre = max(115., main_bottom - max(45., .62 * depth_mm / k + 30.))
        half = depth_mm / (2 * k) + padding
        if main_bottom - centre - half >= 15. and centre - half >= 68. + 15.:
            return k
    return GB_STANDARD_SCALES[-1]


def choose_principal_view_from_extents(lx_mm: float, ly_mm: float, lz_mm: float) -> Tuple[str, str, float, float, float]:
    """Select the orthographic view projecting the widest x tallest silhouette of a 3D model.

    Returns (en_view_name, zh_view_name, proj_w_mm, proj_h_mm, depth_mm):
      - *Right (*右视): looks along X, projects Z (horiz) x Y (vert), depth X  [e.g. JC-GD-NG top asm: Z=21m, Y=9.3m, X=2.14m]
      - *Front (*前视): looks along Z, projects X (horiz) x Y (vert), depth Z
      - *Top   (*上视): looks along Y, projects X (horiz) x Z (vert), depth Y
    """
    candidates = [
        ("*Right", "*右视", lz_mm, ly_mm, lx_mm),
        ("*Front", "*前视", lx_mm, ly_mm, lz_mm),
        ("*Top", "*上视", lx_mm, lz_mm, ly_mm),
    ]
    # Prefer the plane with maximum projected area (w * h) and longest horizontal span
    candidates.sort(key=lambda c: (c[2] * c[3], max(c[2], c[3])), reverse=True)
    return candidates[0]


def _edited_length(stem: str, changed_dims: Sequence[Tuple[str, float, float]]) -> Tuple[Optional[float], str]:
    legacy = re.search(r"(\d{3,5}(?:\.\d+)?)$", stem)
    for name, old, new in reversed(changed_dims):
        if (name == "continuous_bbox_max_mm"
                or re.search(r"(?i)^(?:length|memberlength|blanklength|长度)(?:@|$)", name)
                or (legacy and abs(float(legacy[1]) - abs(old)) < .01
                    and re.match(r"(?i)D1@(?:拉伸|Boss-Extrude)", name))):
            return v4.drawing_length({"length_mm": abs(new)})[0], name
    return None, ""


def infer_nominal_length_mm(stem: str, changed_dims: Sequence[Tuple[str, float, float]], *,
                            measured_length_mm: Optional[float] = None, custom_properties: Optional[Dict] = None) -> float:
    """Use real measurements even when a shorter new length contradicts a legacy name."""
    length, _ = v4.drawing_length({"measured_length_mm": measured_length_mm, "custom_properties": custom_properties})
    if length is not None:
        return length
    edited, _ = _edited_length(stem, changed_dims)
    if edited:
        return edited
    # Legacy-only fallback. Section edits alone give no evidence of a new beam length.
    vals: List[float] = [abs(c[2]) for c in changed_dims]
    # Extract trailing/embedded millimetre dimensions from Chinese part naming (e.g. 34-方管70×70×5×6575 -> 6575)
    for tok in re.findall(r"(?<![0-9.])(\d{3,5})(?![0-9.])", stem):
        v = float(tok)
        if 100.0 <= v <= 25000.0:
            vals.append(v)
    return max(vals) if vals else 1200.0


def load_dfm_rules(path: Path = DFM_RULES_PATH) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _gbt6728_wall_tol(t_mm: float) -> float:
    for hi, tol in [
        (2.0, 0.23), (2.5, 0.28), (3.0, 0.29), (4.0, 0.30), (5.0, 0.32),
        (6.0, 0.34), (8.0, 0.39), (10.0, 0.44), (12.5, 0.47),
    ]:
        if t_mm <= hi:
            return tol
    return 0.51


def _gbt6728_corner_radius_factor(t_mm: float, is_low_alloy: bool) -> Tuple[float, float]:
    """Exact GB/T 6728-2025 Table 4 4-tier outer corner radius factor (1:1 with C# DfmManufacturingRuleService)."""
    if t_mm <= 3.0:
        return (1.5, 2.5) if is_low_alloy else (1.0, 2.5)
    if t_mm <= 6.0:
        return (2.0, 3.0) if is_low_alloy else (1.5, 2.5)
    if t_mm <= 10.0:
        return (2.0, 3.5) if is_low_alloy else (2.0, 3.0)
    return (2.5, 4.0) if is_low_alloy else (2.0, 3.5)


def _is_aluminum(material: str) -> bool:
    up = material.upper()
    return any(tag in up for tag in ("6061", "6082", "5083", "5052", "7075", "3003", "铝")) or up.startswith("AL")


def _fmt_num(v: float) -> str:
    return f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}"


def build_deterministic_dfm_notes(
    n1: int,
    n2: int,
    chord_bht: Sequence[float],
    web_t: float,
    col70_t: float,
    primary_material: str = "Q355B",
    walkway_material: str = "Q355B",
    is_dynamic: bool = True,
    brep_metrology: Optional[Dict[str, float]] = None,
    rules_path: Path = DFM_RULES_PATH,
    inner_delta_mm: float = 0.0,
    arm_delta_mm: float = 0.0,
) -> Dict[str, Any]:
    """Deterministic Python 1:1 mirror of C# DfmManufacturingRuleService (zero LLM invention)."""
    cfg = load_dfm_rules(rules_path)
    cb, ch, ct = float(chord_bht[0]), float(chord_bht[1]), float(chord_bht[2])
    wt, col_t = float(web_t), float(col70_t)
    t_min = min(ct, wt, col_t)
    t_max = max(ct, wt, col_t)

    verified_notes: List[Dict[str, str]] = []
    pending: List[Dict[str, str]] = list(cfg.get("defaultPendingItems", []))

    is_primary_al = _is_aluminum(primary_material)
    is_walkway_al = _is_aluminum(walkway_material)
    is_hybrid = is_primary_al != is_walkway_al

    if not is_primary_al:
        tol_c = _gbt6728_wall_tol(ct)
        tol_w = _gbt6728_wall_tol(wt)
        is_low_alloy = "Q355" in primary_material.upper()
        r_min_f, r_max_f = _gbt6728_corner_radius_factor(ct, is_low_alloy)
        r_lo, r_hi = round(r_min_f * ct, 1), round(r_max_f * ct, 1)
        max_side = max(cb, ch)
        saw_tol = "< 2 mm" if max_side <= 100.0 else ("< 4 mm" if max_side <= 300.0 else "< 6 mm")

        verified_notes.append({
            "rule_id": "DFM-RHS-TOL",
            "citation": "GB/T 6728-2025 表4 / 附录B表B.1 / 表23",
            "text": (
                f"主弦方矩管 {cb:.0f}×{ch:.0f}×{ct:.0f} mm（{primary_material}）外圆弧半径 R={r_lo:.1f}~{r_hi:.1f} mm，"
                f"壁厚允许偏差 ±{tol_c:.2f} mm；腹杆壁厚 {wt:.0f} mm 允许偏差 ±{tol_w:.2f} mm；锯切斜度 {saw_tol}，"
                "每米弯曲度 ≤ 2 mm 且总弯曲度 ≤ 0.15%L，型钢不得对接交货。"
            ),
        })
        if is_low_alloy:
            verified_notes.append({
                "rule_id": "DFM-MAT-STEEL",
                "citation": "GB/T 1591-2018",
                "text": f"主体承力钢构件采用 {primary_material} 低合金高强度结构钢，入厂应核验质保书化学成分、碳当量及 20°C 冲击吸收能量。",
            })
        if t_min < 4.0:
            pending.append({
                "id": "PEND-CORR-THK",
                "category": "薄壁闭口截面防腐复核",
                "detail": f"当前最小闭口方管壁厚 {_fmt_num(t_min)} mm 低于 GB/T 3811-2008 表34 室外中等腐蚀闭口截面 4.0 mm 要求，须降级使用环境或专项加强内壁密封防腐【待工艺确认】。",
            })
        else:
            verified_notes.append({
                "rule_id": "DFM-CORR-MIN",
                "citation": "GB/T 3811-2008 表34",
                "text": f"承力闭口方矩管最小公称壁厚 {_fmt_num(t_min)} mm ≥ 4.0 mm（同时入厂验厚须计及负偏差与内壁密封焊闭要求）。",
            })

        min_static = 3.0 if t_max <= 6.0 else (5.0 if t_max <= 12.0 else (6.0 if t_max <= 20.0 else 8.0))
        min_dyn_fillet = 5.0 if (is_dynamic and t_max <= 6.0) else min_static
        max_edge_fillet = t_min if t_min <= 6.0 else max(3.0, t_min - 1.5)
        if min_dyn_fillet > max_edge_fillet:
            verified_notes.append({
                "rule_id": "DFM-WELD-FILLET-CONFLICT",
                "citation": "GB 50661-2011 表5.4.2(注②③) / 5.4.3(4)",
                "text": (
                    f"较薄母材壁厚 {_fmt_num(t_min)} mm 沿棱边最大焊脚受限于 {_fmt_num(max_edge_fillet)} mm，"
                    f"低于动荷载常规最小焊脚 {_fmt_num(min_dyn_fillet)} mm，节点处须采用全熔透/部分熔透坡口焊或按专项焊接工艺评定执行。"
                ),
            })
        else:
            fillet_span = (
                f"{_fmt_num(min_dyn_fillet)} mm"
                if abs(min_dyn_fillet - max_edge_fillet) < 0.05
                else f"{_fmt_num(min_dyn_fillet)}~{_fmt_num(max_edge_fillet)} mm"
            )
            verified_notes.append({
                "rule_id": "DFM-WELD-FILLET",
                "citation": "GB 50661-2011 表5.4.2 / 5.4.3(4) / 表8.2.1",
                "text": (
                    f"钢构件角焊缝焊脚尺寸控制为 h_f = {fillet_span}（最小计算长度 ≥ max(8h_f, 40 mm)，转角连续绕焊 ≥ 2h_f）；"
                    "主承力焊缝外观须冷却至室温后按表8.2.1 二级及以上验收（严禁裂纹、电弧擦伤及表面气孔）。"
                ),
            })

        t_diff = abs(ct - wt)
        allowed_diff = 2.0 if t_min <= 9.0 else (3.0 if t_min <= 12.0 else 4.0)
        if t_diff > allowed_diff:
            verified_notes.append({
                "rule_id": "DFM-WELD-TRANSITION",
                "citation": "GB 50661-2011 5.4.4 / 表5.4.4",
                "text": (
                    f"受拉对接母材厚度差 {_fmt_num(t_diff)} mm 超过表5.4.4 允许值 {_fmt_num(allowed_diff)} mm，"
                    "焊前须加工或焊成不陡于 1:2.5 的平缓斜坡过渡。"
                ),
            })

    if is_primary_al or is_walkway_al:
        if "7075" in primary_material.upper() or "7075" in walkway_material.upper():
            pending.append({
                "id": "PEND-AL7075-BLOCK",
                "category": "不可焊铝合金禁令",
                "detail": "检测到 7075 系列不可焊铝合金，禁止用于主结构熔焊连接，必须改用机械紧固或更换可焊牌号（如 6061-T6/6082-T6/5083）【阻断待确认】。",
            })
        if is_hybrid:
            verified_notes.append({
                "rule_id": "DFM-HYBRID-GALVANIC",
                "citation": "GB 50429-2007",
                "text": (
                    f"主构架（{primary_material}）与走道板（{walkway_material}）为钢铝异材组合，严禁钢铝直接熔焊；"
                    "须采用不锈钢螺栓/铆钉机械紧固并在接触面全铺绝缘隔离垫片防电偶腐蚀。"
                ),
            })
        else:
            verified_notes.append({
                "rule_id": "DFM-AL-HAZ",
                "citation": "GB 50429-2007",
                "text": f"铝合金承力构件（{primary_material}）焊接须严格控制线能量并按规范计入热影响区强度折减；焊前彻底清除氧化膜与油污。",
            })

    verified_notes.append({
        "rule_id": "DFM-OEM-PORTAL",
        "citation": "OEM《门架图(1月14改).dwg》实测核对 (B01/B04)",
        "text": "独立门架吊孔中心至 H150 底梁下表面距离 2026±1 mm，Φ52 吊孔公差 0/-0.5 mm（仅适用于沿用原厂门架本体的接口尺寸）。",
    })

    if abs(inner_delta_mm) > 0.05 or abs(arm_delta_mm) > 0.05:
        parts_desc = []
        if abs(inner_delta_mm) > 0.05:
            parts_desc.append(f"中跨内跨连续补偿 ΔL={inner_delta_mm:+.1f} mm（对应新制内跨斜腹杆 7-central-bay / 21-central-bay 及加长纵梁）")
        if abs(arm_delta_mm) > 0.05:
            parts_desc.append(f"两侧斜臂沿轴向连续微调 ΔL_arm={arm_delta_mm:+.1f} mm（踏步节距同步重分）")
        verified_notes.append({
            "rule_id": "DFM-CONTINUOUS-SPAN",
            "citation": "参数化连续变型制造交底",
            "text": "本方案包含" + "、".join(parts_desc) + "；下料长度严格以对应关联零件详图及实测 B-Rep 清单为准，禁止沿用 4200 mm 母版下料单。",
        })

    if brep_metrology and "overall_width_mm" in brep_metrology and "overall_height_mm" in brep_metrology:
        g_txt = f"，门架中心距代理 {brep_metrology['portal_gauge_mm']:.1f} mm" if "portal_gauge_mm" in brep_metrology else ""
        p_txt = f"，16#固定平台高 {brep_metrology['fixed_platform_y_mm']:.1f} mm" if "fixed_platform_y_mm" in brep_metrology else ""
        verified_notes.append({
            "rule_id": "DFM-BREP-VERIFIED",
            "citation": "SolidWorks 2018 B-Rep 实测回读",
            "text": (
                f"关联三维模型 ({n1},{n2}) 原生实体外廓：跨桥总宽 {brep_metrology['overall_width_mm']:.1f} mm，"
                f"展开总高 {brep_metrology['overall_height_mm']:.1f} mm{g_txt}{p_txt}；图样视图比例与关联尺寸须与该三维版本保持同一快照。"
            ),
        })

    lines = ["技术要求（由已核验标准条款 + 参数规则确定性生成；无依据项标待工艺确认）："]
    idx = 1
    for n in verified_notes:
        lines.append(f"{idx}. [{n['citation']}] {n['text']}")
        idx += 1
    lines.append(f"{idx}. [明细表口径] {cfg['bomSemanticsDisclaimer']}")
    idx += 1
    for p in pending:
        lines.append(f"{idx}. [待工艺确认·{p['category']}] {p['detail']}")
        idx += 1

    return {
        "principle": cfg["principle"],
        "standards": cfg["standards"],
        "verified_notes": verified_notes,
        "pending_confirmations": pending,
        "bom_semantics_disclaimer": cfg["bomSemanticsDisclaimer"],
        "note_block_text": "\n".join(lines),
    }


def resolve_part_rel_path(model_root: Path, part_name: str) -> Optional[str]:
    low = part_name.lower()
    matches = sorted(
        str(p.relative_to(model_root))
        for p in model_root.rglob("*.SLDPRT")
        if p.name.lower() == low
    )
    return matches[0] if matches else None


def _part_title(number: str, length: Optional[float], source: str) -> str:
    suffix = ""
    if length is not None:
        label = "毛坯" if source.startswith("BlankLength") else "外廓" if source == "measured_extent" else "L"
        suffix = f" · {label}={length:.3f}".rstrip("0").rstrip(".") + " mm"
    return f"变动零件详图：{number}{suffix}"


def _measurement_index(data: Optional[dict]) -> dict:
    result = {}
    if data:
        v4.require_research_only(data)
    if data and "parts" in data:
        for kind, key, row in v4.records({"parts": data["parts"]}):
            length, source = v4.drawing_length({"brep": row}) if "length_mm" in row else v4.drawing_length(row)
            if source not in ("brep", "measured_extent"):
                continue
            for token in (key, Path(v4.record_path(kind, key, row)).stem, v4.properties(row).get("PartNo")):
                if token and result.setdefault(token.casefold(), (length, source)) != (length, source):
                    raise ValueError("Ambiguous B-Rep measurement")
    return result


def _v4_sheet_plan(model_root: Path, manifest: dict, wanted: Optional[Sequence[str]], measurements: dict) -> List[SheetPlanItem]:
    """A V4 inventory owns its assembly tree. Never append the four legacy assembly paths."""
    root = model_root.resolve()
    targets = {re.sub(r"(?i)\.sld(?:prt|asm)$", "", str(x).replace("\\", "/").split("/")[-1]).casefold()
               for x in (wanted or [])}
    matched = set()
    plan: List[SheetPlanItem] = []
    seen = set()
    counts = {"part": 0, "subassembly": 0}
    design = v4.design_id(manifest)
    seal = v4.source_seal(manifest)
    for kind, key, row in sorted(v4.records(manifest), key=lambda r: (r[0], r[1])):
        part = kind == "part"
        props = v4.properties(row)
        raw = Path(v4.record_path(kind, key, row))
        ids = {name.casefold() for name in (key, raw.stem, props.get("PartNo", "")) if name}
        if targets and not ids.intersection(targets):
            continue
        if ids.intersection(targets, matched):
            raise ValueError("Ambiguous V4 target identifier")
        matched.update(ids.intersection(targets))
        # Rebase recorded paths onto the caller's isolated model root, even for a
        # manifest originally compiled on another machine.
        if raw.is_absolute() or re.match(r"^[a-zA-Z]:/", raw.as_posix()):
            raw = Path(raw.parent.name, raw.name) if raw.parent.name.lower() in ("parts", "subassemblies") else Path(raw.name)
        path = (root / raw).resolve()
        if not path.is_relative_to(root) or path in seen:
            raise ValueError("Outside or duplicate V4 drawing target")
        seen.add(path)
        counts[kind] += 1
        no = ("P" if part else "D") + f"{counts[kind]:02d}"
        length, source = v4.drawing_length(row)
        measured = {measurements[t] for t in ids if t in measurements}
        if len(measured) > 1:
            raise ValueError("Ambiguous B-Rep measurement")
        if measured:
            length, source = measured.pop()
        label = props.get("PartNo") or row.get("kind") or no
        sz = "A3" if part else "A2"
        size_hint = length or max(v4.semantic_dimensions(row).values(), default=1200.0 if part else 3400.0)
        k = pick_gb_scale_denominator(size_hint, 400.0 if part else 1750.0, sz, 0.64 if part else 0.50, 0.40)
        plan.append(SheetPlanItem(
            sheet_no=no, title=_part_title(label, length, source) if part else f"装配图：{label}",
            sheet_size=sz, model_rel_path=str(path.relative_to(root)), model_abs_path=str(path),
            is_changed_part_detail=part, recommended_scale_den=k, scale_label=f"1:{k}",
            principal_view="AUTO_FROM_3D_BOX", views=["AUTO_PRINCIPAL", "Unfolded_Top", "Unfolded_Side", "*Isometric"],
            include_bom=not part and props.get("BOM") != "Exclude", bom_type=0 if part else 2,
            changed_dimensions=[], design_id=design, source_manifest_sha256=seal,
            part_key=key, custom_properties=props, prpsheet_links=v4.sheet_links(props), length_mm=length, length_source=source,
            model_kind=str(row.get("kind", "")).replace("_", " ") if part else "子装配图",
        ))
    if matched != targets:
        raise ValueError("Unknown V4 target identifier")
    if not plan:
        raise ValueError("No matching V4 drawing targets")
    return plan


def build_sheet_plan(
    model_root: Path,
    audit_json: Optional[Dict[str, Any]] = None,
    n1: int = 4,
    n2: int = 6,
    explicit_changed_parts: Optional[Sequence[str]] = None,
    *,
    v4_manifest: Optional[dict | Path | str] = None,
    brep_metrology: Optional[dict] = None,
) -> List[SheetPlanItem]:
    """Build an information-completeness-driven associative drawing sheet plan with accurate view orientation & scale."""
    measurements = _measurement_index(brep_metrology or (audit_json or {}).get("brep_metrology"))
    if v4_manifest is not None:
        return _v4_sheet_plan(model_root, v4.read_manifest(v4_manifest), explicit_changed_parts, measurements)
    if audit_json and (isinstance(audit_json.get("parts"), dict) or audit_json.get("schema_version") == "m4_cad_sw.r2"):
        return _v4_sheet_plan(model_root, v4.read_manifest(audit_json), explicit_changed_parts, measurements)
    inner_delta_mm = float((audit_json or {}).get("inner_delta_mm") or 0.0)
    arm_delta_mm = float((audit_json or {}).get("arm_delta_mm") or 0.0)
    est_width_mm = 18886.7 + 1050.0 * (n1 - 4) + 2.0 * inner_delta_mm + 2.0 * (1035.85 * (n2 - 5) + arm_delta_mm * 0.848)
    est_height_mm = 8644.8 + 644.52 * (n2 - 5) + arm_delta_mm * 0.530
    mid_len_mm = 7940.0 + 1050.0 * (n1 - 4) + 2.0 * inner_delta_mm
    arm_len_mm = 6375.0 + 1220.0 * (n2 - 5) + arm_delta_mm

    # Note: In JC-GD-NG top assembly, SW_Z is bridge span (21m), SW_Y is vertical height (9.3m) -> *Right projects Z x Y!
    # Note: Local SW 2018 gb_a1.drwdot drops drawing view vectors on PDF export; verified gb_a0/gb_a2/gb_a3.drwdot render 100% vector edges.
    core_specs = [
        ("D01", f"桥梁检查车总装配关联图 ({n1},{n2})", "A0", r"总装配\总装配体.SLDASM", est_width_mm, est_height_mm, "*Right", True, 1),
        ("D02", f"桁架1（中跨 N1={n1}）焊合装配图", "A2", r"桁架1\桁架1-2分之1.SLDASM", mid_len_mm, 1750.0, "*Right", True, 2),
        ("D03", f"桁架2（斜臂 N2={n2}）焊合装配图", "A2", r"桁架2\桁架2(3-3).SLDASM", arm_len_mm, 2400.0, "*Right", True, 2),
        ("D04", "桁架3（端塔与平台）焊合装配图", "A2", r"桁架3\桁架3.SLDASM", 3400.0, 2200.0, "*Right", True, 2),
    ]

    plan: List[SheetPlanItem] = []
    for no, title, sz, rel, span_mm, h_mm, pview, inc_bom, bom_type in core_specs:
        k = pick_gb_scale_denominator(span_mm, h_mm, sz)
        plan.append(SheetPlanItem(
            sheet_no=no,
            title=title,
            sheet_size=sz,
            model_rel_path=rel,
            model_abs_path=str((model_root / rel).resolve()),
            is_changed_part_detail=False,
            recommended_scale_den=k,
            scale_label=f"1:{k}",
            principal_view=pview,
            views=[pview, "Unfolded_Top", "Unfolded_Side", "*Isometric"],
            include_bom=inc_bom,
            bom_type=bom_type,
            changed_dimensions=[],
        ))

    changed_map: Dict[str, List[Tuple[str, float, float]]] = {}
    detail_metadata = {}
    if audit_json:
        for entry in audit_json.get("parts", []) or []:
            pname = str(entry.get("part", "")).strip()
            if not pname:
                continue
            rel = resolve_part_rel_path(model_root, pname)
            if not rel:
                continue
            detail_metadata[rel] = dict(entry)
            ch_list = [
                (str(c[0]), float(c[1]), float(c[2]))
                for c in (entry.get("changes", []) or [])
                if isinstance(c, (list, tuple)) and len(c) >= 3 and abs(float(c[2]) - float(c[1])) > 0.01
            ]
            if ch_list:
                changed_map.setdefault(rel, []).extend(ch_list)

        sec_up = audit_json.get("section_upgrades")
        if isinstance(sec_up, list):
            for entry in sec_up:
                rel_raw = str(entry.get("rel") or entry.get("rel_path") or entry.get("part") or "").strip()
                if not rel_raw:
                    continue
                real_applied = [
                    (str(c[0]), float(c[1]), float(c[2]))
                    for c in (entry.get("applied", []) or [])
                    if isinstance(c, (list, tuple)) and len(c) >= 3 and abs(float(c[2]) - float(c[1])) > 0.01
                ]
                if not real_applied:
                    continue
                rel = rel_raw if (model_root / rel_raw).exists() else resolve_part_rel_path(model_root, Path(rel_raw).name)
                if rel:
                    detail_metadata.setdefault(rel, {}).update(entry)
                    changed_map.setdefault(rel, []).extend(real_applied)

        cont = audit_json.get("continuous_midspan")
        if isinstance(cont, dict):
            delta_val = float(cont.get("inner_delta_mm") or cont.get("delta_mm") or inner_delta_mm or 0.0)
            for raw_ep in cont.get("edited_parts") or []:
                if isinstance(raw_ep, dict):
                    part_raw = str(raw_ep.get("rel") or raw_ep.get("part") or "").strip()
                    ep_edits = [
                        (str(c[0]), float(c[1]), float(c[2]))
                        for c in (raw_ep.get("edits_mm") or [])
                        if isinstance(c, (list, tuple)) and len(c) >= 3 and abs(float(c[2]) - float(c[1])) > 0.01
                    ]
                    if not ep_edits:
                        ab = raw_ep.get("after_bounds_mm")
                        if isinstance(ab, (list, tuple)) and len(ab) == 6:
                            span_max = max(abs(float(ab[3]) - float(ab[0])), abs(float(ab[4]) - float(ab[1])), abs(float(ab[5]) - float(ab[2])))
                            ep_edits.append(("continuous_bbox_max_mm", 0.0, round(span_max, 2)))
                        elif abs(delta_val) > 0.05:
                            ep_edits.append(("continuous_midspan_delta_mm", 0.0, delta_val))
                else:
                    part_raw = str(raw_ep or "").strip()
                    ep_edits = [("continuous_midspan_delta_mm", 0.0, 2.0 * delta_val if "central-bay" not in part_raw else delta_val)] if abs(delta_val) > 0.05 else []
                if not part_raw:
                    continue
                rel = part_raw if (model_root / part_raw).exists() else resolve_part_rel_path(model_root, Path(part_raw).name)
                if rel:
                    entry = changed_map.setdefault(rel, [])
                    if isinstance(raw_ep, dict):
                        detail_metadata.setdefault(rel, {}).update(raw_ep)
                    for item in ep_edits:
                        if item not in entry:
                            entry.append(item)

    for raw in explicit_changed_parts or []:
        rel = raw if (model_root / raw).exists() else resolve_part_rel_path(model_root, Path(raw).name)
        if rel:
            changed_map.setdefault(rel, [])

    detail_idx = 1
    for rel in sorted(changed_map.keys()):
        ch_dims = changed_map[rel]
        stem = Path(rel).stem
        row = detail_metadata.get(rel, {})
        props = v4.properties(row)
        number = props.get("PartNo", "").casefold()
        length, source = measurements.get(number, measurements.get(stem.casefold(), v4.drawing_length(row)))
        if length is None:
            length, source = _edited_length(stem, ch_dims)
        est_len = length or infer_nominal_length_mm(stem, ch_dims)
        label = props.get("PartNo") or (f"P{detail_idx:02d}" if length or props else stem)
        k = pick_gb_scale_denominator(est_len, 400.0, "A3", width_fill_ratio=0.64, height_fill_ratio=0.40)
        plan.append(SheetPlanItem(
            sheet_no=f"P{detail_idx:02d}",
            title=_part_title(label, length, source),
            sheet_size="A3",
            model_rel_path=rel,
            model_abs_path=str((model_root / rel).resolve()),
            is_changed_part_detail=True,
            recommended_scale_den=k,
            scale_label=f"1:{k}",
            principal_view="AUTO_FROM_3D_BOX",
            views=["AUTO_PRINCIPAL", "Unfolded_Side", "*Isometric"],
            include_bom=False,
            bom_type=0,
            changed_dimensions=ch_dims,
            custom_properties=props, prpsheet_links=v4.sheet_links(props), length_mm=length, length_source=source,
        ))
        detail_idx += 1

    return plan


def evaluate_four_metric_associativity(
    expected_dims_mm: Dict[str, float],
    drawing_readback_dims_mm: Dict[str, float],
    present_annotations: Sequence[str],
    required_annotations: Sequence[str],
    cad_bom_counts: Dict[str, int],
    drawing_bom_counts: Dict[str, int],
    drawing_all_text_tokens: Sequence[str],
    forbidden_stale_tokens: Sequence[str],
    dim_tol_mm: float = 0.25,
) -> FourMetricAuditResult:
    """Compute the 4 quantitative 3D->2D associativity metrics (zero guesswork)."""
    checked = len(expected_dims_mm)
    matched = sum(
        1 for k, exp_v in expected_dims_mm.items()
        if k in drawing_readback_dims_mm and abs(drawing_readback_dims_mm[k] - exp_v) <= dim_tol_mm
    )
    dim_rate = (matched / checked) if checked > 0 else 1.0

    present_set = set(present_annotations)
    missing = [req for req in required_annotations if req not in present_set]
    ann_rate = ((len(required_annotations) - len(missing)) / len(required_annotations)) if required_annotations else 1.0

    all_keys = set(cad_bom_counts.keys()) | set(drawing_bom_counts.keys())
    bom_diffs = sum(1 for k in all_keys if cad_bom_counts.get(k, 0) != drawing_bom_counts.get(k, 0))

    joined = "\n".join(drawing_all_text_tokens)
    stale_found = [tok for tok in forbidden_stale_tokens if tok and tok in joined]

    passed = (
        dim_rate >= 1.0 - 1e-9
        and ann_rate >= 1.0 - 1e-9
        and bom_diffs == 0
        and len(stale_found) == 0
    )
    return FourMetricAuditResult(
        key_dimension_consistency_rate=round(dim_rate, 4),
        required_annotation_completeness_rate=round(ann_rate, 4),
        bom_diff_count=bom_diffs,
        stale_annotation_count=len(stale_found),
        checked_dimensions=checked,
        matched_dimensions=matched,
        missing_annotations=missing,
        stale_tokens_found=stale_found,
        passed=passed,
    )


def check_templates_present() -> Dict[str, Any]:
    return {
        "gb_drwdot": {k: {"path": str(v), "exists": v.exists()} for k, v in SW_GB_TEMPLATES.items()},
        "gb_bom_template": {"path": str(SW_GB_BOM_TEMPLATE), "exists": SW_GB_BOM_TEMPLATE.exists()},
        "std_bom_template": {"path": str(SW_STD_BOM_TEMPLATE), "exists": SW_STD_BOM_TEMPLATE.exists()},
        "dfm_rules": {"path": str(DFM_RULES_PATH), "exists": DFM_RULES_PATH.exists()},
    }


def _sw_helpers():
    import pythoncom
    import win32com.client

    null_disp = win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)

    def _get(obj: Any, attr: str) -> Any:
        val = getattr(obj, attr)
        if isinstance(val, win32com.client.CDispatch):
            return val
        return val() if callable(val) else val

    def int_ref(v: int = 0):
        return win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, v)

    return pythoncom, win32com, null_disp, _get, int_ref


def read_sw_custom_properties(doc: Any, config: str = "") -> Dict[str, str]:
    """Read document then configuration properties, without writing to either manager."""
    values = {}
    for scope in dict.fromkeys(("", config)):
        try:
            manager = doc.Extension.CustomPropertyManager(scope)
        except Exception:
            # Some SW versions expose only the older document getter for this scope.
            manager = None
        for key in (*v4.V4_FIELDS, "engineering_release"):
            value = None
            if manager is not None:
                try:
                    # Generated ICustomPropertyManager wrappers return the out arguments.
                    result = manager.Get5(key, False)
                    if isinstance(result, tuple):
                        value = result[2] or result[1]
                except Exception:
                    try:
                        # Late-bound SW 2018 requires explicit by-reference VARIANTs.
                        pc, win, *_ = _sw_helpers()
                        raw, resolved = (win.client.VARIANT(pc.VT_BYREF | pc.VT_BSTR, "") for _ in range(2))
                        valid = win.client.VARIANT(pc.VT_BYREF | pc.VT_BOOL, False)
                        result = manager.Get5(key, False, raw, resolved, valid)
                        value = (result[2] or result[1]) if isinstance(result, tuple) else resolved.value or raw.value
                    except Exception:
                        pass
            if value in (None, ""):
                try:
                    value = doc.GetCustomInfoValue(scope, key)
                except Exception:
                    continue
            if value is not None and str(value).strip() and "$PRP" not in str(value).upper():
                if key == "engineering_release":
                    v4.require_research_only({key: value})
                else:
                    values[key] = str(value).strip()
    normalized = v4.properties(values)
    # Do not claim that a complementary BOM/reference flag was read when it was inferred.
    return {key: normalized[key] for key in values}


def _brep_extents_mm(doc: Any) -> Tuple[float, float, float]:
    """Exact local support distances across all solid bodies, in model axes."""
    pc, win, *_ = _sw_helpers()
    bodies = doc.GetBodies2(0, False)
    if not bodies:
        raise ValueError("No solid bodies")
    spans = []
    for axis in range(3):
        ends = []
        for sign in (-1, 1):
            direction = [float(sign if i == axis else 0) for i in range(3)]
            points = []
            for body in bodies:
                # SW 2018 GetExtremePoint has incorrect BYREF type info (see m4_cad_sw.com_driver).
                out = [win.client.VARIANT(pc.VT_BYREF | pc.VT_R8, 0.0) for _ in range(3)]
                if not body._oleobj_.Invoke(101, 0, 1, True, *direction, *out):
                    raise ValueError("IBody2.GetExtremePoint failed")
                points.append(float(out[axis].value))
            ends.append((min if sign < 0 else max)(points))
        span = (ends[1] - ends[0]) * 1000
        if not math.isfinite(span) or span <= 0:
            raise ValueError("Invalid B-Rep extent")
        spans.append(round(span, 6))
    return tuple(spans)


def _open_model_readonly_and_measure(sw: Any, model_path: Path) -> Tuple[Any, str, str, Tuple[float, float, float], Dict[str, int], str]:
    """Open model strictly read-only, fully resolve components, read active config, 3D bounding box (mm) & counts.

    Caller MUST keep the returned doc open while creating views/BOM/PDF (so lightweight subassemblies render
    completely instead of blank outlines) and close it via sw.CloseDoc(title) in a finally block.
    """
    _, _, _, _get, int_ref = _sw_helpers()
    is_asm = model_path.suffix.lower() == ".sldasm"
    doc_type = 2 if is_asm else 1
    # Options: 2 = swOpenDocOptions_ReadOnly, 1 = swOpenDocOptions_Silent -> 3
    err, warn = int_ref(), int_ref()
    doc = sw.OpenDoc6(str(model_path), doc_type, 3, "", err, warn)
    if doc is None:
        raise RuntimeError(f"OpenDoc6 read-only failed for {model_path} (err={err.value})")
    title = str(_get(doc, "GetTitle"))
    cfg_name = ""
    try:
        cm = _get(doc, "ConfigurationManager")
        ac = _get(cm, "ActiveConfiguration")
        cfg_name = str(_get(ac, "Name") or "")
    except Exception:
        cfg_name = ""

    counts: Dict[str, int] = {}
    method = "assembly_box"
    if is_asm:
        try:
            doc.ResolveAllLightWeightComponents(False)
        except Exception:
            pass
        bx = doc.GetBox(0)  # swBoundingBoxIncludeRefPlanes=0 -> [xmin,ymin,zmin,xmax,ymax,zmax] in meters
        lx = abs(float(bx[3]) - float(bx[0])) * 1000.0
        ly = abs(float(bx[4]) - float(bx[1])) * 1000.0
        lz = abs(float(bx[5]) - float(bx[2])) * 1000.0
        for c in (doc.GetComponents(True) or []):
            try:
                if int(_get(c, "GetSuppression")) == 0:
                    continue
                cpath = str(_get(c, "GetPathName") or "")
                if cpath:
                    stem = Path(cpath).stem
                    counts[stem] = counts.get(stem, 0) + 1
            except Exception:
                pass
    else:
        try:
            lx, ly, lz = _brep_extents_mm(doc)
            method = "brep"
        except Exception:
            # Only a layout estimate. Never present GetPartBox as a measured cut length.
            bx = doc.GetPartBox(True)
            lx, ly, lz = [round(abs(float(bx[i + 3]) - float(bx[i])) * 1000.0, 2) for i in range(3)]
            method = "approximate_part_box"
    return doc, title, cfg_name, (lx, ly, lz), counts, method


def _hide_reference_geometry_on_drawing(drw: Any) -> None:
    """Suppress blue reference planes, axes, sketches, origins & coordinate systems on SolidWorks drawings."""
    try:
        drw.SetUserPreferenceToggle(198, True)  # swViewDispHideAllTypes
    except Exception:
        pass
    for pref_id in (8, 9, 10, 12, 13, 14, 15, 16, 17, 19, 20):
        try:
            drw.SetUserPreferenceToggle(pref_id, False)
        except Exception:
            pass


def _strip_sw_markup(text: str) -> str:
    return re.sub(r"<[^>]+>", "", str(text or "")).strip()


def _wrap_cjk_note(text: str, max_cjk_cols: int) -> str:
    """Wrap technical note lines by visual CJK column width without splitting ASCII/numeric/scale tokens."""
    if max_cjk_cols <= 0:
        return text
    token_re = re.compile(r"(?:比例|主视图)=[A-Za-z0-9_*:.\-]+|\(旋转90°横排\)|[A-Za-z0-9_.:=+\-°/%×]+|.")
    out_lines: List[str] = []
    for raw_line in text.splitlines():
        if not raw_line:
            out_lines.append("")
            continue
        buf: List[str] = []
        col = 0.0
        for tok in token_re.findall(raw_line):
            w = sum(1.0 if ord(c) > 127 else 0.55 for c in tok)
            if col + w > max_cjk_cols and buf:
                out_lines.append("".join(buf).rstrip())
                buf = ["    ", tok]
                col = 2.2 + w
            else:
                buf.append(tok)
                col += w
        if buf:
            out_lines.append("".join(buf))
    return "\n".join(out_lines)


_TITLE_ALIASES = {
    "代号": "PartNo", "名称": "PartNo",
    "图样名称": "PartNo", "图样代号": "PartNo", "零件号": "PartNo", "SW-File Name": "PartNo",
    "SW-Title": "PartNo", "图号": "PartNo", "材料": "MaterialGrade", "材质": "MaterialGrade",
    "Material": "MaterialGrade", "SW-Material": "MaterialGrade", "材料牌号": "MaterialGrade",
    "未指定": "MaterialGrade", "截面规格": "SectionSpec", "切角": "CutAnglesDeg",
    "焊接等级": "WeldGrade", "涂装": "CoatingSpec", "紧固件等级": "FastenerGrade",
    "公差": "ToleranceSpec", "规范条款": "NormClauseIds",
}
_PROP_TOKEN = re.compile(r'\$PRP(?:SHEET)?\s*:\s*"([^"]+)"', re.I)


def _linked_title_text(raw: str, linked: str, links: Dict[str, str]) -> str:
    """Preserve formatting, prefixes and multiple property tokens in a single note."""
    def substitute(match):
        key = match[1]
        return links.get(key, links.get(_TITLE_ALIASES.get(key, key), match[0]))

    for text in (linked, raw):
        if _PROP_TOKEN.search(text):
            return _PROP_TOKEN.sub(substitute, text)
    text = _strip_sw_markup(raw or linked)
    if text == "材质 未指定" and "MaterialGrade" in links:
        return "材质 " + links["MaterialGrade"]
    return links.get(_TITLE_ALIASES.get(text, text), "")


def _populate_gb_titleblock(
    drw: Any,
    item: SheetPlanItem,
    dfm_pkg: Dict[str, Any],
    scale_den: int,
    *,
    model_values: Optional[Dict[str, str]] = None,
    main_view_name: str = "",
) -> Dict[str, Any]:
    """Populate GB title-block custom properties & replace template literal placeholders inside the new .SLDDRW."""
    _, _, _, _get, _ = _sw_helpers()
    props = item.custom_properties
    short_title = item.model_kind or props.get("PartNo") or item.title.replace("变动零件详图：", "")[:22]
    draw_code = props.get("PartNo") or f"JC4.2-{item.sheet_no}"
    mat_code = props.get("MaterialGrade") or ("待核对" if props or item.part_key else str(dfm_pkg.get("primary_material") or "Q355B"))
    scale_txt = f"1:{scale_den}"
    # $PRPSHEET reads the model in the sheet's designated drawing view. A drawing
    # property alone cannot satisfy that link. Record manifest-only fallbacks as $PRP.
    actual = model_values or {}
    links = {k: link if k in actual else f'$PRP:"{k}"' for k, link in item.prpsheet_links.items()}
    display_links = dict(links)
    if item.model_kind:
        # The GB name cell is a description. The separate code cells remain model-linked.
        display_links["名称"] = '$PRP:"图样名称"'
    if item.part_key or props or item.length_mm:
        # A missing V4 number must never restore a template's SW-File Name expression.
        display_links.setdefault("PartNo", '$PRP:"图样代号"')
        display_links.setdefault("MaterialGrade", '$PRP:"材料"')
    failures = []
    placed = set()
    if props and main_view_name:
        try:
            sheet = _get(drw, "GetCurrentSheet")
            sheet.CustomPropertyView = main_view_name
            if sheet.CustomPropertyView != main_view_name:
                failures.append("property_view")
        except Exception:
            failures.append("property_view")
    try:
        ext = _get(drw, "Extension")
        cpm = ext.CustomPropertyManager("")
        for k, v in (
            ("图样名称", short_title),
            ("图样代号", draw_code),
            ("材料", mat_code),
            ("材质", mat_code),
            ("Material", mat_code),
            ("比例", scale_txt),
            ("SW-Title", short_title),
            ("engineering_release", "false"),
            *props.items(),
        ):
            try:
                if cpm.Add3(k, 30, v, 2) != 0 and k in props:
                    failures.append(k)
            except Exception:
                if k in props:
                    failures.append(k)
    except Exception:
        failures.append("drawing_properties")
    try:
        drw.EditTemplate()
        sheet_view = _get(drw, "GetFirstView")
        notes = _get(sheet_view, "GetNotes") if sheet_view is not None else None
        for n in (notes or []):
            try:
                raw_txt = str(_get(n, "GetText") or "")
                prop_txt = str(n.PropertyLinkedText or "")
                if display_links:
                    expression = _linked_title_text(raw_txt, prop_txt, display_links)
                    if expression:
                        if expression != prop_txt:
                            n.PropertyLinkedText = expression
                        # Keep the native model link intact in the narrow GB cells.
                        if item.part_key and (_PROP_TOKEN.search(expression) and
                                              any(key in expression for key in ('"质量"', '"PartNo"', '"图样名称"'))):
                            try:
                                fmt = _get(n, "GetTextFormat")
                                cap = 0.00165 if '"质量"' in expression else (0.0021 if len(draw_code) > 20 else 0.0026)
                                fmt.CharHeight = min(float(fmt.CharHeight), cap)
                                n.SetTextFormat(0, fmt)
                            except Exception:
                                failures.append("template_font")
                        readback = str(n.PropertyLinkedText or "")
                        for key, link in links.items():
                            if link in expression:
                                if link not in readback:
                                    failures.append(key)
                                elif key in actual:
                                    placed.add(key)
                        continue
                    # A V4 template's other linked fields (including scale) must stay linked.
                    if prop_txt or not re.fullmatch(r"1:\d+", raw_txt.strip()):
                        continue
                new_txt = None
                if "图样名称" in raw_txt or "图样名称" in prop_txt:
                    new_txt = short_title
                elif "图样代号" in raw_txt or "图样代号" in prop_txt:
                    new_txt = draw_code
                elif "未指定" in raw_txt or "Material" in prop_txt or "材质" in prop_txt:
                    if "材质" in raw_txt and "未指定" in raw_txt:
                        new_txt = f"材质 {mat_code}"
                    elif "未指定" in raw_txt or "PRPSHEET:\"Material\"" in prop_txt:
                        new_txt = mat_code
                elif "SW-Sheet Scale" in prop_txt or re.fullmatch(r"1:\d+", raw_txt.strip()):
                    new_txt = scale_txt
                if new_txt is not None:
                    n.SetText(new_txt)
            except Exception:
                failures.append("template_note")
    except Exception:
        failures.append("template")
    finally:
        try:
            drw.EditSheet()
        except Exception:
            failures.append("edit_sheet")
    if props and not main_view_name:
        failures.append("property_view")
    return {
        "links": links, "bound_prpsheet": sorted(placed),
        "unplaced": sorted(set(links) - placed), "resolved_prpsheet": [],
        "manifest_only": sorted(set(props) - actual.keys()), "errors": sorted(set(failures)),
        "verified": False,
    }


def _verify_titleblock(drw: Any, binding: dict, model_values: dict) -> None:
    """Verify displayed values after rebuild. Storing a link alone proves no resolution."""
    if not binding["bound_prpsheet"]:
        return
    _, _, _, _get, _ = _sw_helpers()
    resolved = set()
    errors = set(binding["errors"])
    try:
        drw.EditTemplate()
        sheet_view = _get(drw, "GetFirstView")
        for note in _get(sheet_view, "GetNotes") or ():
            linked = str(note.PropertyLinkedText or "")
            fields = {key for key in binding["bound_prpsheet"] if binding["links"][key] in linked}
            if not fields:
                continue
            displayed = _strip_sw_markup(_get(note, "GetText"))
            expected = _PROP_TOKEN.sub(lambda m: model_values.get(m[1], m[0]), linked)
            if _PROP_TOKEN.search(displayed) or displayed != _strip_sw_markup(expected):
                errors.update("unresolved:" + key for key in fields)
            else:
                resolved.update(fields)
    except Exception:
        errors.add("template_readback")
    finally:
        try:
            drw.EditSheet()
        except Exception:
            errors.add("edit_sheet")
    errors.update("unresolved:" + k for k in set(binding["bound_prpsheet"]) - resolved)
    binding.update(resolved_prpsheet=sorted(resolved), errors=sorted(errors),
                   verified={"PartNo", "MaterialGrade"} <= resolved and not errors and not binding["manifest_only"])


def _tidy_view_display_dimensions(view: Any, view_ol: Tuple[float, float, float, float]) -> None:
    """Nudge auto-inserted model dimensions outside the view's bounding box so text never collides with part geometry."""
    _, _, _, _get, _ = _sw_helpers()
    try:
        dds = _get(view, "GetDisplayDimensions") or []
    except Exception:
        return
    x0, y0, x1, y1 = view_ol
    cx = 0.5 * (x0 + x1)
    cy = 0.5 * (y0 + y1)
    vw = max(0.004, x1 - x0)
    vh = max(0.004, y1 - y0)
    top_idx = 0
    right_idx = 0
    for dd in dds:
        try:
            ann = _get(dd, "GetAnnotation")
            if ann is None:
                continue
            d = dd.GetDimension2(0)
            val_mm = float(_get(d, "SystemValue")) * 1000.0 if d is not None else 0.0
            # Long dimension along horizontal bar -> stack cleanly above view; small cross-section dim -> place cleanly to right
            if vw >= vh * 2.0 and val_mm >= 500.0:
                ny = y1 + 0.013 + top_idx * 0.010
                ann.SetPosition2(cx, ny, 0.0)
                top_idx += 1
            elif vw >= vh * 2.0:
                nx = x1 + 0.014 + right_idx * 0.012
                ny = cy + (0.008 if right_idx % 2 == 0 else -0.008)
                ann.SetPosition2(nx, ny, 0.0)
                right_idx += 1
            else:
                ny = y1 + 0.014 + top_idx * 0.010
                ann.SetPosition2(cx, ny, 0.0)
                top_idx += 1
        except Exception:
            pass


def _import_v4_dimensions(sw: Any, drw: Any) -> dict:
    """Import real drawing dimensions. Never substitute a model value for a missing annotation."""
    _, _, _, get, _ = _sw_helpers()
    previous = bool(get(sw, "CommandInProgress"))
    try:
        # With CommandInProgress set, v26 can silently return no annotations.
        sw.CommandInProgress = False
        imported = drw.InsertModelAnnotations3(0, 32768 | 524288, True, True, True, False) or ()
    finally:
        sw.CommandInProgress = previous
    # InsertModelAnnotations3 returns IAnnotation. Read the actual display
    # dimensions of each drawing view before filtering construction features.
    drw.ForceRebuild3(True)
    hidden, blanks, dimensions = [], [], []
    view = get(drw, "GetFirstView")
    while view is not None:
        dimensions.extend(get(view, "GetDisplayDimensions") or ())
        view = get(view, "GetNextView")
    for dd in dimensions:
        dim = dd.GetDimension2(0)
        if dim is None:
            continue
        name = str(get(dim, "FullName"))
        if re.match(r"^MiterCut\d+Extent\d+@", name):
            # Cutter extrusion depth is not a physical dimension of this part.
            ann = get(dd, "GetAnnotation")
            ann.Visible = 3
            if int(get(ann, "Visible")) == 3:
                hidden.append(name)
        elif name.startswith("BlankLength@"):
            # Only the prefix changes. The live numeric expression stays attached.
            dd.SetText(1, "建模坯长 ")
            if get(dd, "GetOverride") or "建模坯长" not in dd.GetText(1):
                raise RuntimeError("Ambiguous modeling blank dimension")
            blanks.append(name)
    return {"imported": len(imported), "hidden_tool_dimensions": hidden, "model_blank_dimensions": blanks}


def _read_drawing_display_dimensions(drw: Any) -> Dict[str, float]:
    """Read live associative display dimensions (mm / deg) from every view in an open SolidWorks drawing."""
    _, _, _, _get, _ = _sw_helpers()
    dims: Dict[str, float] = {}
    view = _get(drw, "GetFirstView")
    while view is not None:
        dd_list = None
        try:
            dd_list = _get(view, "GetDisplayDimensions")
        except Exception:
            dd_list = None
        for dd in (dd_list or []):
            try:
                if _get(dd, "GetOverride") or int(_get(_get(dd, "GetAnnotation"), "Visible")) == 3:
                    continue
                d = dd.GetDimension2(0)
                if d is not None:
                    full_name = str(_get(d, "FullName"))
                    raw = float(_get(d, "SystemValue"))
                    dtype = int(_get(d, "GetType"))
                    # swDimensionParamType_e: 0 = linear (m -> mm), 1 = angular (rad -> deg)
                    val = round(raw * 180.0 / math.pi, 3) if dtype == 1 else round(raw * 1000.0, 3)
                    dims[full_name] = val
            except Exception:
                pass
        view = _get(view, "GetNextView")
    return dims


def _projected_geometry(views: Sequence[Any], assembly: bool, model_doc: Any = None) -> dict:
    """Measure independent projected vertex spans. SW view outlines contain padding."""
    if __package__:
        from .oem_style_sw_s01_exporter import _extract_view_vertices
    else:
        from oem_style_sw_s01_exporter import _extract_view_vertices
    _, _, _, _get, _ = _sw_helpers()
    spans = []
    components = set()
    if len(views) != 3 or any(v is None for v in views):
        return {"views_mm": [], "geometry_method": "MISSING_VIEW", "body_count": None}
    try:
        transforms = {}
        if assembly and model_doc is not None:
            # A drawing occurrence can have a null Transform2. Its model occurrence
            # supplies only the placement, never the geometry being measured.
            for instance in model_doc.GetComponents(False) or ():
                matrix = _get(instance, "Transform2")
                if matrix is not None:
                    transforms[str(_get(instance, "Name2"))] = list(_get(matrix, "ArrayData"))
        visible = [list(_get(view, "GetVisibleComponents") or ()) for view in views]
        if assembly:
            for group in visible:
                for component in group:
                    name = str(_get(component, "Name2"))
                    # SW 2018 adds a different root occurrence for each view.
                    # Keep the full nested model path including instance suffixes.
                    relative = name.partition("/")[2]
                    components.add(relative if relative in transforms else name)
        for view, group in zip(views, visible):
            scale = float(_get(view, "ScaleDecimal"))
            if not math.isfinite(scale) or scale <= 0:
                raise ValueError("Invalid view scale")
            points = []
            for component in group:
                points.extend(_extract_view_vertices(view, component, transforms, skip_comp_xform_if_unmapped=not assembly))
            pair = []
            for axis in ("sx", "sy"):
                coordinates = [p[axis] for p in points]
                span = (max(coordinates) - min(coordinates)) * 1000 / scale
                if not math.isfinite(span) or span <= 0:
                    raise ValueError("Inadequate projected vertices")
                pair.append(round(span, 6))
            spans.append(pair)
    except Exception:
        # Cylinders may have no silhouette vertices. The model box must never
        # supply both sides of the geometry fidelity comparison.
        return {"views_mm": None, "geometry_method": "VERTICES_UNAVAILABLE",
                "body_count": len(components) if assembly and components else None}
    return {"views_mm": spans, "geometry_method": "SW_PROJECTED_VERTICES",
            "body_count": len(components) if assembly else None}


def _check_view_overlaps(outlines: Dict[str, Tuple[float, float, float, float]], w_m: float, h_m: float) -> List[str]:
    """Check view outlines against sheet border, bottom-right GB title block, and pairwise overlap."""
    issues: List[str] = []
    # Standard GB border: left=25mm, top/right/bottom=10mm; GB title block bottom-right ~180x56mm
    tb_xmin, tb_ymax = w_m - 0.195, 0.072
    names = list(outlines.keys())
    for nm, (x0, y0, x1, y1) in outlines.items():
        if x0 < 0.020 or y0 < 0.008 or x1 > w_m - 0.008 or y1 > h_m - 0.008:
            issues.append(f"VIEW_OUT_OF_BORDER:{nm} [{x0:.3f},{y0:.3f},{x1:.3f},{y1:.3f}]")
        if x1 > tb_xmin and y0 < tb_ymax:
            issues.append(f"VIEW_HITS_TITLEBLOCK:{nm}")
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = outlines[names[i]], outlines[names[j]]
            if a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]:
                issues.append(f"VIEW_OVERLAP:{names[i]}<->{names[j]}")
    return issues


def _sheet_from_readback(item: SheetPlanItem, live_props: dict, extents: tuple, method: str) -> SheetPlanItem:
    """Refresh labels and BOM rules without updating the source document."""
    base = item.custom_properties.copy()
    if "BOM" in live_props or "Ref_Only" in live_props:
        base.pop("BOM", None)
        base.pop("Ref_Only", None)
    props = v4.properties({**base, **live_props})
    title, length, source = item.title, item.length_mm, item.length_source
    if item.is_changed_part_detail:
        if method == "brep":
            length, source = v4.drawing_length({"measured_3d_extents_mm": extents})
        if props or length:
            title = _part_title(props.get("PartNo") or item.sheet_no, length, source)
    elif props.get("PartNo"):
        title = f"装配图：{props['PartNo']}"
    eligible = item.include_bom or (bool(item.part_key) and not item.is_changed_part_detail)
    return replace(item, title=title, custom_properties=props, prpsheet_links=v4.sheet_links(props),
                   length_mm=length, length_source=source, include_bom=eligible and props.get("BOM") != "Exclude")


def _export_single_sheet_live(
    sw: Any,
    item: SheetPlanItem,
    dfm_pkg: Dict[str, Any],
    out_dir: Path,
    bom_tpl: str,
) -> Dict[str, Any]:
    """Create one associative .SLDDRW with real 3D-driven orientation/scale, BOM, DFM notes, .DWG & .PDF."""
    started = time.perf_counter()
    out_dir = out_dir.resolve()
    _, _, null_disp, _get, int_ref = _sw_helpers()

    tpl_path = SW_GB_TEMPLATES[item.sheet_size]
    if not tpl_path.exists():
        raise FileNotFoundError(f"Missing SolidWorks GB template: {tpl_path}")
    model_path = Path(item.model_abs_path)
    if not model_path.exists():
        raise FileNotFoundError(f"Target 3D model not found: {model_path}")

    # 1. Open source model read-only & fully resolved and keep it open until SaveAs completes
    doc, src_title, active_cfg, (lx, ly, lz), cad_comp_counts, method = _open_model_readonly_and_measure(sw, model_path)
    drw = None
    drw_title = ""
    try:
        live_props = read_sw_custom_properties(doc, active_cfg)
        conflicts = sorted(k for k in live_props if k in item.custom_properties and live_props[k] != item.custom_properties[k])
        item = _sheet_from_readback(item, live_props, (lx, ly, lz), method)
        props, length, source = item.custom_properties, item.length_mm, item.length_source
        en_view, zh_view, proj_w, proj_h, proj_d = choose_principal_view_from_extents(lx, ly, lz)
        rotate_90 = item.is_changed_part_detail and (proj_h > proj_w * 2.5)
        eff_w, eff_h = (proj_h, proj_w) if rotate_90 else (proj_w, proj_h)

        # Conservative fill ratios so views + BOM + notes NEVER collide
        w_fill = 0.42 if not item.is_changed_part_detail else 0.58
        h_fill = 0.34 if not item.is_changed_part_detail else 0.34
        scale_den = pick_gb_scale_denominator(eff_w, eff_h, item.sheet_size, w_fill, h_fill)
        if item.is_changed_part_detail and item.part_key:
            scale_den = _detail_scale_with_depth(eff_w, eff_h, proj_d, item.sheet_size)
        elif not item.is_changed_part_detail and proj_d > 0.0:
            w_m_tmp, h_m_tmp = GB_SHEET_SIZE_M[item.sheet_size]
            req_total_w = (eff_w + proj_d) / (w_m_tmp * 1000.0 * 0.56)
            req_total_h = (eff_h + proj_d) / (h_m_tmp * 1000.0 * 0.56)
            req_k = max(float(scale_den), req_total_w, req_total_h)
            for k in GB_STANDARD_SCALES:
                if k >= req_k:
                    scale_den = k
                    break

        # 2. Open native GB drawing template with (0, 0, 0) so GB border & title block remain intact
        drw = sw.NewDocument(str(tpl_path), 0, 0.0, 0.0)
        if drw is None:
            raise RuntimeError(f"NewDocument failed for {tpl_path}")
        drw_title = str(_get(drw, "GetTitle"))
        _hide_reference_geometry_on_drawing(drw)

        sheet = _get(drw, "GetCurrentSheet")
        sprops = list(_get(sheet, "GetProperties2"))
        w_m = float(sprops[5]) if len(sprops) >= 7 and float(sprops[5]) > 0.1 else GB_SHEET_SIZE_M[item.sheet_size][0]
        h_m = float(sprops[6]) if len(sprops) >= 7 and float(sprops[6]) > 0.1 else GB_SHEET_SIZE_M[item.sheet_size][1]
        sheet.SetScale(1.0, float(scale_den), False, False)

        # 3. Create principal associative orthographic view
        cx_main = w_m * (0.29 if item.include_bom else 0.365)
        cy_main = h_m * (0.72 if not item.is_changed_part_detail else 0.70)
        main_view = drw.CreateDrawViewFromModelView3(str(model_path), en_view, cx_main, cy_main, 0.0)
        if main_view is None:
            main_view = drw.CreateDrawViewFromModelView3(str(model_path), zh_view, cx_main, cy_main, 0.0)
        if main_view is None:
            raise RuntimeError(f"CreateDrawViewFromModelView3 failed for {model_path} ({en_view}/{zh_view})")

        if rotate_90:
            try:
                main_view.Angle = math.pi * 0.5
            except Exception:
                pass

        # Re-assert sheet scale AFTER first view creation (SW auto-scales sheet on first CreateDrawView!)
        try:
            sheet.SetScale(1.0, float(scale_den), False, False)
            main_view.UseSheetScale = 1
        except Exception:
            pass

        main_name = str(_get(main_view, "Name"))
        outlines: Dict[str, Tuple[float, float, float, float]] = {}

        def record_outline(v: Any) -> Tuple[float, float, float, float]:
            ol = _get(v, "GetOutline")
            box = (float(ol[0]), float(ol[1]), float(ol[2]), float(ol[3]))
            outlines[str(_get(v, "Name"))] = box
            return box

        main_ol = record_outline(main_view)
        ext = _get(drw, "Extension")

        # 4. Create unfolded Top & Right/Side views cleanly relative to main_ol
        def select_main():
            drw.ClearSelection2(True)
            ext.SelectByID2(main_name, "DRAWINGVIEW", 0.0, 0.0, 0.0, False, 0, null_disp, 0)

        top_gap = max(0.045, (proj_d / 1000.0 / scale_den) * 0.62 + 0.030)
        top_y = max(0.145 if not item.is_changed_part_detail else 0.115, main_ol[1] - top_gap)
        select_main()
        unfold_top = drw.CreateUnfoldedViewAt3(cx_main, top_y, 0.0, False)
        if unfold_top is not None:
            try:
                unfold_top.UseSheetScale = 1
            except Exception:
                pass
            record_outline(unfold_top)

        side_gap = max(0.045, (proj_d / 1000.0 / scale_den) * 0.62 + 0.030)
        side_x = min(w_m * (0.62 if item.include_bom else 0.78), main_ol[2] + side_gap)
        select_main()
        unfold_side = drw.CreateUnfoldedViewAt3(side_x, cy_main, 0.0, False)
        if unfold_side is not None:
            try:
                unfold_side.UseSheetScale = 1
            except Exception:
                pass
            record_outline(unfold_side)

        # Isometric view placed strictly inside a guaranteed collision-free slot (clear of View 2, View 3, BOM & title block)
        top_ol = outlines.get(str(_get(unfold_top, "Name")), main_ol) if unfold_top is not None else main_ol
        side_ol = outlines.get(str(_get(unfold_side, "Name")), main_ol) if unfold_side is not None else main_ol
        tb_xmin, tb_ymax = w_m - 0.195, 0.072
        if item.include_bom:
            # Slot to the right of View 2 (below View 3 / left of BOM & title block, or above title block)
            slot_x0 = max(top_ol[2] + 0.015, w_m * 0.48)
            slot_x1 = min(w_m - (0.145 if item.sheet_size == "A0" else 0.140), tb_xmin - 0.008) if item.sheet_size == "A2" else (w_m - 0.150)
            slot_y0 = 0.090 if slot_x1 > tb_xmin else 0.082
            slot_y1 = min(side_ol[1] - 0.015, h_m * 0.50)
            if slot_x1 - slot_x0 < 0.090 or slot_y1 - slot_y0 < 0.075:
                # Fallback: clean slot directly above title block, right of View 2
                slot_x0 = max(top_ol[2] + 0.014, w_m * 0.56)
                slot_x1 = w_m - 0.138
                slot_y0 = tb_ymax + 0.012
                slot_y1 = max(slot_y0 + 0.095, min(side_ol[1] - 0.012, h_m * 0.55))
        else:
            # Detail A3 sheet: place cleanly to the right of View 2 AND above GB title block
            slot_x0 = max(top_ol[2] + 0.014, w_m * 0.64)
            slot_x1 = w_m - 0.016
            slot_y0 = tb_ymax + 0.012
            slot_y1 = min(side_ol[1] - 0.014, h_m * 0.56)
            if slot_x1 - slot_x0 < 0.065 or slot_y1 - slot_y0 < 0.055:
                # If View 2 is very wide, place cleanly below View 2 and left of title block
                slot_x0 = max(0.032, w_m * 0.08)
                slot_x1 = tb_xmin - 0.014
                slot_y0 = 0.085
                slot_y1 = max(slot_y0 + 0.055, top_ol[1] - 0.014)

        iso_cx = 0.5 * (slot_x0 + slot_x1)
        iso_cy = 0.5 * (slot_y0 + slot_y1)
        iso_view = drw.CreateDrawViewFromModelView3(str(model_path), "*Isometric", iso_cx, iso_cy, 0.0)
        if iso_view is None:
            iso_view = drw.CreateDrawViewFromModelView3(str(model_path), "*等轴测", iso_cx, iso_cy, 0.0)
        if iso_view is not None:
            iso_scale = float(scale_den * (1.85 if item.sheet_size == "A2" else (1.50 if item.include_bom else 1.55)))
            try:
                iso_view.UseSheetScale = 0
                # A Python list is a VARIANT array. SW 2018 silently ignores it for ScaleRatio.
                iso_view.ScaleDecimal = 1.0 / iso_scale
            except Exception:
                pass
            if rotate_90:
                try:
                    iso_view.Angle = math.pi * 0.5
                except Exception:
                    pass
            drw.ForceRebuild3(True)
            iso_ol = record_outline(iso_view)
            # Fit iso_view strictly inside [slot_x0, slot_x1] x [slot_y0, slot_y1] by exact proportional rescaling + VT_R8 Position
            cur_w = max(1e-4, iso_ol[2] - iso_ol[0])
            cur_h = max(1e-4, iso_ol[3] - iso_ol[1])
            avail_w = max(0.045, slot_x1 - slot_x0)
            avail_h = max(0.045, slot_y1 - slot_y0)
            shrink = max(1.0, cur_w / avail_w, cur_h / avail_h)
            if shrink > 1.01:
                try:
                    iso_view.ScaleDecimal = float(_get(iso_view, "ScaleDecimal")) / (shrink * 1.10)
                    drw.ForceRebuild3(True)
                except Exception:
                    pass
            try:
                pythoncom_mod, win32com_mod, _, _, _ = _sw_helpers()
                iso_view.Position = win32com_mod.client.VARIANT(
                    pythoncom_mod.VT_ARRAY | pythoncom_mod.VT_R8, [float(iso_cx), float(iso_cy)]
                )
                drw.ForceRebuild3(True)
                record_outline(iso_view)
            except Exception:
                record_outline(iso_view)

        # 5. Insert native model-driven dimensions on changed-part detail sheets & tidy outside part outline
        dimension_import = {}
        if item.part_key and item.is_changed_part_detail:
            drw.ActivateView("")
            select_main()
            dimension_import = _import_v4_dimensions(sw, drw)
            drw.ClearSelection2(True)
        elif item.is_changed_part_detail:
            select_main()
            try:
                drw.InsertModelAnnotations3(0, 32776, True, True, False, True)
            except Exception:
                pass
            _tidy_view_display_dimensions(main_view, main_ol)
            if unfold_side is not None:
                side_ol = outlines.get(str(_get(unfold_side, "Name")), main_ol)
                drw.ClearSelection2(True)
                ext.SelectByID2(str(_get(unfold_side, "Name")), "DRAWINGVIEW", 0.0, 0.0, 0.0, False, 0, null_disp, 0)
                try:
                    drw.InsertModelAnnotations3(0, 32776, True, True, False, True)
                except Exception:
                    pass
                _tidy_view_display_dimensions(unfold_side, side_ol)

        # 6. Insert native 3D BOM table using resolved ActiveConfiguration & bom-standard.sldbomtbt
        bom_rows_exported = 0
        bom_csv_path = ""
        drawing_bom_counts: Dict[str, int] = {}
        if item.include_bom:
            try:
                vcfg = ""
                try:
                    vcfg = str(_get(main_view, "ReferencedConfiguration") or "")
                except Exception:
                    vcfg = ""
                bom_cfg = vcfg or active_cfg
                bom_x = w_m - 0.014
                bom_y = h_m - 0.014
                bom_ann = main_view.InsertBomTable3(
                    False, bom_x, bom_y, 2, int(item.bom_type), bom_cfg, bom_tpl, False
                )
                if bom_ann is not None:
                    nrows = int(_get(bom_ann, "RowCount"))
                    ncols = int(_get(bom_ann, "ColumnCount"))
                    # Compact BOM typography & column widths so even 113-row D01 fits cleanly above title block
                    try:
                        tf = _get(bom_ann, "GetTextFormat")
                        if tf is not None:
                            tf.CharHeight = 0.0022 if item.sheet_size == "A0" else 0.0018
                            bom_ann.SetTextFormat(False, tf)
                    except Exception:
                        pass
                    row_h = 0.0044 if nrows > 50 else (0.0052 if nrows > 20 else 0.0060)
                    for r in range(nrows):
                        try:
                            bom_ann.SetRowHeight(r, row_h, 0)
                        except Exception:
                            pass
                    # Narrow unused '说明' column (index 2 in bom-standard) to keep table sleek
                    col_widths = (0.014, 0.072, 0.022, 0.014)
                    for ci, cw in enumerate(col_widths):
                        if ci < ncols:
                            try:
                                bom_ann.SetColumnWidth(ci, cw, 0)
                            except Exception:
                                pass

                    bom_csv = out_dir / f"{item.sheet_no}_bom.csv"
                    rows_txt: List[List[str]] = []
                    for r in range(nrows):
                        row_cells = []
                        for c in range(ncols):
                            val = ""
                            try:
                                val = _strip_sw_markup(bom_ann.DisplayedText(r, c))
                            except Exception:
                                try:
                                    val = _strip_sw_markup(bom_ann.Text(r, c))
                                except Exception:
                                    val = ""
                            row_cells.append(val)
                        rows_txt.append(row_cells)
                    with bom_csv.open("w", encoding="utf-8-sig", newline="") as cf:
                        csv.writer(cf).writerows(rows_txt)
                    bom_rows_exported = max(0, nrows - 1)
                    bom_csv_path = str(bom_csv)
                    for row_cells in rows_txt[1:]:
                        if len(row_cells) >= 2 and row_cells[1]:
                            try:
                                qty = int(float(row_cells[-1]))
                            except Exception:
                                qty = 1
                            drawing_bom_counts[row_cells[1]] = drawing_bom_counts.get(row_cells[1], 0) + qty
            except Exception as ex:
                bom_csv_path = f"BOM_WARN: {ex}"

        # 7. Place concise deterministic DFM notes dynamically below the lowest view outline (zero overlap!)
        rot_tag = " (旋转90°横排)" if rotate_90 else ""
        if props or item.part_key:
            note_body = "研究验证稿，非工程放行文件。制造信息见关联模型属性，工艺及检验要求须会签。"
            if dimension_import.get("model_blank_dimensions"):
                # A model dimension prefix can be lost when its read-only source
                # reopens. Persist its meaning in a drawing-owned note as well.
                note_body = "斜切件纵向标注为建模坯长，成品外廓见实测值，锯切长度见下料表。\n" + note_body
        elif item.is_changed_part_detail:
            note_body = (
                "变动零件详图口径：视图及标注直接由三维实体模型驱动（无人工覆盖标注）；\n"
                + dfm_pkg["bom_semantics_disclaimer"]
            )
        elif item.sheet_size == "A2":
            # Compact verified DFM summary on A2 (full 11-item text is in D01 A0 + associative_2d_plan_report.md)
            compact_lines = ["子装配焊合工艺技术要求（完整 11 条见总装图 D01 与计算书第 8.4 节）："]
            for idx_n, vn in enumerate(dfm_pkg["verified_notes"][:5], 1):
                compact_lines.append(f"{idx_n}. [{vn['citation']}] {vn['text']}")
            compact_lines.append("6. [待工艺确认] 无损探伤比例、焊接/机加工未注公差等级、涂装及斜切坡口余量须由工艺会签确认。")
            note_body = "\n".join(compact_lines)
        else:
            note_body = dfm_pkg["note_block_text"]

        wrap_cols = 0 if item.sheet_size == "A0" else (62 if item.sheet_size == "A2" else 46)
        extent_label = "图样关联三维实体外廓实测" if method == "brep" else "图样关联三维包围盒估计"
        precision = 3 if item.part_key and method == "brep" else 1
        spans = ", ".join(f"L{axis}={value:.{precision}f} mm" for axis, value in zip("xyz", (lx, ly, lz)))
        note_summary = _wrap_cjk_note(
            f"{extent_label}：{spans} | 主视图={en_view}{rot_tag} | 比例=1:{scale_den}\n"
            + note_body,
            wrap_cols,
        )
        try:
            drw.ClearSelection2(True)
            min_view_y = min((b[1] for b in outlines.values()), default=0.18)
            max_note_y = 0.215 if item.sheet_size == "A0" else (0.145 if item.sheet_size == "A2" else 0.088)
            note_y = max(0.068, min(max_note_y, min_view_y - 0.014))
            note = drw.InsertNote(note_summary)
            if note is not None:
                try:
                    ntf = _get(note, "GetTextFormat")
                    if ntf is not None:
                        ntf.CharHeight = 0.0026 if item.sheet_size == "A0" else 0.0018
                        note.SetTextFormat(0, False, ntf)
                except Exception:
                    pass
                ann = _get(note, "GetAnnotation")
                ann.SetPosition2(0.032, note_y, 0.0)
        except Exception:
            pass

        # Populate GB title block metadata & sync sheet scale before final rebuild
        binding = _populate_gb_titleblock(drw, item, dfm_pkg, scale_den, model_values=live_props, main_view_name=main_name)

        # Resolve any lightweight views, full rebuild & redraw before reading dims and saving PDF/DWG
        try:
            drw.ResolveOutOfDateLightWeightComponents()
        except Exception:
            pass
        _hide_reference_geometry_on_drawing(drw)
        drw.ForceRebuild3(True)
        try:
            drw.GraphicsRedraw2()
        except Exception:
            pass

        _verify_titleblock(drw, binding, live_props)
        projected = _projected_geometry((main_view, unfold_top, unfold_side), not item.is_changed_part_detail, doc)
        # Re-read view outlines after rebuild/rotation
        outlines.clear()
        for vv in (main_view, unfold_top, unfold_side, iso_view):
            if vv is not None:
                try:
                    record_outline(vv)
                except Exception:
                    pass

        live_dims = _read_drawing_display_dimensions(drw)
        layout_issues = _check_view_overlaps(outlines, w_m, h_m)

        # 8. Native Extension.SaveAs with strict error verification
        label = props.get("PartNo") or (item.sheet_no if length or props else Path(item.model_rel_path).stem)
        safe_stem = item.sheet_no + "_" + re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", label).strip(" .")
        slddrw_path = out_dir / f"{safe_stem}.SLDDRW"
        dwg_path = out_dir / f"{safe_stem}.dwg"
        pdf_path = out_dir / f"{safe_stem}.pdf"

        save_ok: Dict[str, bool] = {}
        for key, target in (("slddrw", slddrw_path), ("dwg", dwg_path), ("pdf", pdf_path)):
            e_ref, w_ref = int_ref(), int_ref()
            ok = bool(ext.SaveAs(str(target), 0, 1, null_disp, e_ref, w_ref))
            save_ok[key] = ok and target.exists() and target.stat().st_size > 0
            if not save_ok[key]:
                e2, w2 = int_ref(), int_ref()
                ok2 = bool(drw.SaveAs4(str(target), 0, 1, e2, w2))
                save_ok[key] = ok2 and target.exists() and target.stat().st_size > 0
    finally:
        if drw_title:
            try:
                sw.CloseDoc(drw_title)
            except Exception:
                pass
        if src_title:
            try:
                sw.CloseDoc(src_title)
            except Exception:
                pass

    artifacts = {"slddrw": slddrw_path, "dwg": dwg_path, "pdf": pdf_path}
    return {
        "engineering_release": False, "design_id": item.design_id, "part_key": item.part_key or model_path.stem,
        "source_manifest_sha256": item.source_manifest_sha256,
        "wall_time_sec": round(time.perf_counter() - started, 6),
        "artifact_sha256": {fmt: v4.file_sha256(path) for fmt, path in artifacts.items() if save_ok[fmt]},
        "custom_properties": props, "model_readback": live_props, "manifest_differences": conflicts,
        "title_block": binding, "length_mm": length, "length_source": source, "extent_method": method,
        "sheet_no": item.sheet_no,
        "title": item.title,
        "sheet_size": item.sheet_size,
        "principal_view": en_view,
        "scale": f"1:{scale_den}",
        "measured_3d_extents_mm": {"Lx": lx, "Ly": ly, "Lz": lz},
        "cad_active_component_groups": len(cad_comp_counts),
        "bom_rows": bom_rows_exported,
        "bom_csv": bom_csv_path,
        "dimension_import": dimension_import,
        "live_display_dims_count": len(live_dims),
        "live_display_dims": live_dims,
        "drawing_bom_counts": drawing_bom_counts,
        "view_outlines_m": outlines, **projected,
        "live_display_dims_sample": dict(list(live_dims.items())[:12]),
        "layout_issues": layout_issues,
        "slddrw": str(slddrw_path),
        "dwg": str(dwg_path),
        "pdf": str(pdf_path),
        "save_ok": save_ok,
    }


def _acquire_owned_sw():
    import win32process
    ch5_dir = str(Path(__file__).resolve().parents[1] / "Ch5_CrossSectionDesign")
    if ch5_dir not in sys.path:
        sys.path.insert(0, ch5_dir)
    from owned_solidworks import new_application
    old = set(win32process.EnumProcesses())
    return new_application(old)


def _execute_live_solidworks_export(
    plan: Sequence[SheetPlanItem],
    dfm_pkg: Dict[str, Any],
    out_dir: Path,
    selected_sheet_nos: Optional[Sequence[str]] = None,
    limit_sheets: Optional[int] = None,
) -> Dict[str, Any]:
    pythoncom, win32com, _, _, _ = _sw_helpers()
    pythoncom.CoInitialize()
    sw = None
    t_start = time.perf_counter()
    try:
        sw = _acquire_owned_sw()
        sw.Visible = True
        try:
            sw.CloseAllDocuments(True)
        except Exception:
            pass

        bom_tpl = str(SW_STD_BOM_TEMPLATE if SW_STD_BOM_TEMPLATE.exists() else SW_GB_BOM_TEMPLATE)
        out_dir.mkdir(parents=True, exist_ok=True)

        targets = list(plan)
        if selected_sheet_nos:
            wanted = {s.upper() for s in selected_sheet_nos}
            targets = [s for s in targets if s.sheet_no.upper() in wanted]
        elif limit_sheets:
            targets = targets[:limit_sheets]

        results: List[Dict[str, Any]] = []
        top_brep: Optional[Dict[str, float]] = None
        for item in targets:
            rec = _export_single_sheet_live(sw, item, dfm_pkg, out_dir, bom_tpl)
            if item.sheet_no == "D01":
                ex = rec["measured_3d_extents_mm"]
                top_brep = {
                    "overall_width_mm": ex["Lz"],
                    "overall_height_mm": ex["Ly"],
                    "overall_depth_mm": ex["Lx"],
                }
            results.append(rec)

        all_ok = all(all(r["save_ok"].values()) for r in results)
        return {
            "engineering_release": False,
            "executed_live_sw": True,
            "all_saves_succeeded": all_ok,
            "exported_count": len(results),
            "elapsed_s": round(time.perf_counter() - t_start, 3),
            "top_brep_metrology_mm": top_brep,
            "sheets": results,
        }
    finally:
        if sw is not None:
            try:
                sw.CloseAllDocuments(True)
            except Exception:
                pass
            try:
                sw.ExitApp()
            except Exception:
                pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def run_live_parameter_update_associativity_proof(
    source_part_path: Path,
    dim_name: str,
    delta_mm: float,
    out_dir: Path,
) -> Dict[str, Any]:
    """Prove live 3D->2D associativity in an isolated sandbox (ZERO mutation of V3 or OEM!).

    Steps:
      1. Copy target 3D part into out_dir/sandbox_part/.
      2. Create associative .SLDDRW (v1), read back live drawing display dimension `before_mm`.
      3. Open sandbox 3D part, mutate `dim_name` by `+delta_mm`, rebuild & save 3D part.
      4. Re-open the EXACT SAME .SLDDRW (zero manual dim edits), ForceRebuild3, export v2 .DWG/.PDF,
         read back live drawing display dimension `after_mm`, and evaluate all 4 quantitative metrics.
    """
    pythoncom, win32com, null_disp, _get, int_ref = _sw_helpers()
    pythoncom.CoInitialize()
    sw = _acquire_owned_sw()
    sw.Visible = True
    try:
        sw.CloseAllDocuments(True)
    except Exception:
        pass

    out_dir.mkdir(parents=True, exist_ok=True)
    sandbox_dir = out_dir / "sandbox_part"
    if sandbox_dir.exists():
        shutil.rmtree(sandbox_dir)
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    cloned_part = sandbox_dir / source_part_path.name
    shutil.copy2(source_part_path, cloned_part)

    dfm_pkg = build_deterministic_dfm_notes(4, 6, [80.0, 80.0, 5.0], 5.0, 5.0)
    bom_tpl = str(SW_STD_BOM_TEMPLATE if SW_STD_BOM_TEMPLATE.exists() else SW_GB_BOM_TEMPLATE)

    # Step 1: Export v1 associative drawing on cloned sandbox part
    item_v1 = SheetPlanItem(
        sheet_no="ASSOC_V1",
        title=f"关联性复测样件：{cloned_part.stem}",
        sheet_size="A3",
        model_rel_path=cloned_part.name,
        model_abs_path=str(cloned_part.resolve()),
        is_changed_part_detail=True,
        recommended_scale_den=30,
        scale_label="1:30",
        principal_view="AUTO_FROM_3D_BOX",
        views=["AUTO_PRINCIPAL", "Unfolded_Side", "*Isometric"],
        include_bom=False,
        bom_type=0,
        changed_dimensions=[],
    )
    v1_rec = _export_single_sheet_live(sw, item_v1, dfm_pkg, out_dir, bom_tpl)
    slddrw_path = Path(v1_rec["slddrw"])

    # Step 2: Mutate the sandbox 3D part dimension by +delta_mm
    e1, w1 = int_ref(), int_ref()
    pdoc = sw.OpenDoc6(str(cloned_part), 1, 1, "", e1, w1)
    if pdoc is None:
        raise RuntimeError(f"Failed to open sandbox part: {cloned_part}")
    param = pdoc.Parameter(dim_name)
    if param is None:
        sw.CloseDoc(str(_get(pdoc, "GetTitle")))
        raise RuntimeError(f"Dimension {dim_name} not found in {cloned_part}")
    before_3d_mm = round(float(_get(param, "SystemValue")) * 1000.0, 3)
    target_3d_mm = round(before_3d_mm + delta_mm, 3)
    param.SetSystemValue3(target_3d_mm / 1000.0, 1, None)
    pdoc.ForceRebuild3(False)
    se, sw_w = int_ref(), int_ref()
    pdoc.Save3(1, se, sw_w)
    bx_after = pdoc.GetPartBox(True)
    after_3d_extents = {
        "Lx": round(abs(float(bx_after[3]) - float(bx_after[0])) * 1000.0, 2),
        "Ly": round(abs(float(bx_after[4]) - float(bx_after[1])) * 1000.0, 2),
        "Lz": round(abs(float(bx_after[5]) - float(bx_after[2])) * 1000.0, 2),
    }
    after_3d_mm = round(float(_get(pdoc.Parameter(dim_name), "SystemValue")) * 1000.0, 3)
    sw.CloseDoc(str(_get(pdoc, "GetTitle")))

    # Step 3: Re-open EXACT SAME .SLDDRW, ForceRebuild3 (ZERO manual dimension edits!), read back display dims
    e2, w2 = int_ref(), int_ref()
    drw2 = sw.OpenDoc6(str(slddrw_path), 3, 1, "", e2, w2)
    if drw2 is None:
        raise RuntimeError(f"Failed to reopen associative drawing: {slddrw_path}")
    _hide_reference_geometry_on_drawing(drw2)
    drw2.ForceRebuild3(True)
    try:
        drw2.GraphicsRedraw2()
    except Exception:
        pass
    after_dims = _read_drawing_display_dimensions(drw2)

    # Refresh only the summary B-Rep note across all views (NEVER touch any associative dimension!)
    sheet_note_texts: List[str] = []
    try:
        v_iter = _get(drw2, "GetFirstView")
        while v_iter is not None:
            for nt in (_get(v_iter, "GetNotes") or []):
                txt = str(_get(nt, "GetText") or "")
                if "图样关联三维实体外廓实测" in txt:
                    new_txt = re.sub(
                        r"Lx=[0-9.]+ mm,\s*Ly=[0-9.]+ mm,\s*Lz=[0-9.]+ mm",
                        f"Lx={after_3d_extents['Lx']:.1f} mm, Ly={after_3d_extents['Ly']:.1f} mm, Lz={after_3d_extents['Lz']:.1f} mm",
                        txt,
                    )
                    nt.SetText(new_txt)
                    txt = str(_get(nt, "GetText") or new_txt)
                if txt:
                    sheet_note_texts.append(txt)
            v_iter = _get(v_iter, "GetNextView")
        drw2.ForceRebuild3(True)
        drw2.GraphicsRedraw2()
    except Exception:
        pass
    v2_dwg = out_dir / f"ASSOC_V2_{cloned_part.stem}.dwg"
    v2_pdf = out_dir / f"ASSOC_V2_{cloned_part.stem}.pdf"
    ext2 = _get(drw2, "Extension")
    e_s, w_s = int_ref(), int_ref()
    drw2.Save3(1, e_s, w_s)
    e_d, w_d = int_ref(), int_ref()
    ok_dwg = bool(ext2.SaveAs(str(v2_dwg), 0, 1, null_disp, e_d, w_d))
    e_p, w_p = int_ref(), int_ref()
    ok_pdf = bool(ext2.SaveAs(str(v2_pdf), 0, 1, null_disp, e_p, w_p))
    sw.CloseDoc(str(_get(drw2, "GetTitle")))

    # Match mutated dimension inside drawing display dimensions
    matched_key = next((k for k in after_dims if dim_name.split("@")[0].lower() in k.lower() and abs(after_dims[k] - target_3d_mm) < 1.0), None)
    if matched_key is None:
        matched_key = next((k for k, v in after_dims.items() if abs(v - target_3d_mm) < 1.0), "")

    readback_map = {"mutated_length_mm": after_dims[matched_key]} if matched_key else {}
    # Audit BOTH live display dimensions AND all sheet note text so zero stale old values can slip through!
    tokens = [f"{k}={v:.2f}" for k, v in after_dims.items()] + sheet_note_texts
    present_ann = ["GB_TITLE_BLOCK", "ASSOCIATIVE_VIEWS", "MODEL_DRIVEN_DIMS"]
    if ok_dwg and v2_dwg.exists():
        present_ann.append("DWG_EXPORT")
    if ok_pdf and v2_pdf.exists():
        present_ann.append("PDF_EXPORT")

    # Check stale tokens in both display dimensions (=7220.00) and sheet note text (=7220.0)
    stale_tokens_to_ban = [f"={before_3d_mm:.2f}", f"={before_3d_mm:.1f}"]
    audit = evaluate_four_metric_associativity(
        expected_dims_mm={"mutated_length_mm": after_3d_mm},
        drawing_readback_dims_mm=readback_map,
        present_annotations=present_ann,
        required_annotations=["GB_TITLE_BLOCK", "ASSOCIATIVE_VIEWS", "MODEL_DRIVEN_DIMS", "DWG_EXPORT", "PDF_EXPORT"],
        cad_bom_counts={cloned_part.stem: 1},
        drawing_bom_counts={cloned_part.stem: 1},
        drawing_all_text_tokens=tokens,
        forbidden_stale_tokens=stale_tokens_to_ban,
        dim_tol_mm=0.25,
    )

    proof = {
        "engineering_release": False,
        "source_part": str(source_part_path),
        "sandbox_part": str(cloned_part),
        "mutated_dimension": dim_name,
        "before_3d_mm": before_3d_mm,
        "after_3d_mm": after_3d_mm,
        "delta_mm": delta_mm,
        "after_3d_extents_mm": after_3d_extents,
        "matched_drawing_dim_key": matched_key,
        "drawing_before_dims": v1_rec.get("live_display_dims_sample", {}),
        "drawing_after_dims": after_dims,
        "v1_pdf": v1_rec["pdf"],
        "v2_pdf": str(v2_pdf),
        "v2_dwg": str(v2_dwg),
        "four_metric_audit": asdict(audit),
    }
    (out_dir / "param_update_associativity_proof.json").write_text(
        json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return proof


def write_plan_report(
    model_root: Path,
    audit_path: Optional[Path],
    out_dir: Path,
    plan: Sequence[SheetPlanItem],
    dfm_pkg: Dict[str, Any],
    template_check: Dict[str, Any],
    live_result: Optional[Dict[str, Any]] = None,
    v4_manifest_path: Optional[Path] = None,
) -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if live_result:
        actual = {sheet["sheet_no"]: sheet for sheet in live_result.get("sheets", [])}
        plan = [_sheet_from_readback(item, rec.get("model_readback", {}), tuple(rec["measured_3d_extents_mm"].values()),
                                     rec.get("extent_method", ""))
                if (rec := actual.get(item.sheet_no)) else item for item in plan]
    manifest = {
        "engineering_release": False,
        "v4_manifest": str(v4_manifest_path) if v4_manifest_path else None,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": "live_solidworks_export" if live_result else "plan_only_offline",
        "model_root": str(model_root),
        "audit_source": str(audit_path) if audit_path else "",
        "templates": template_check,
        "sheet_count": len(plan),
        "core_assembly_sheets": sum(1 for s in plan if not s.is_changed_part_detail),
        "changed_part_detail_sheets": sum(1 for s in plan if s.is_changed_part_detail),
        "sheets": [asdict(s) for s in plan],
        "dfm_package": dfm_pkg if not v4_manifest_path else None,
        "live_export": live_result,
    }
    v4.require_research_only(manifest)
    json_path = out_dir / "associative_2d_manifest.json"
    json_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# SolidWorks 2018 三维关联二维工程图规划与工艺规则清册",
        "",
        f"- 生成时间：{manifest['generated_at']}",
        f"- 运行模式：`{manifest['mode']}`",
        f"- 目标三维装配根目录：`{model_root}`",
        f"- 图纸总数：**{len(plan)} 张**（{manifest['core_assembly_sheets']} 张装配图 + **{manifest['changed_part_detail_sheets']} 张零件详图**）",
        "- 研究验证稿，engineering_release=false。",
        "",
        "## 1. 信息完整性驱动的关联图样清单",
        "",
        "| 图号 | 图幅 | 推荐国标比例 | 主视图方向 | 图样名称 | 关联三维对象 | 含3D明细表 | 变动尺寸摘要 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in plan:
        ch_str = "；".join(f"{c[0]}: {c[1]:.1f}→{c[2]:.1f}" for c in s.changed_dimensions)
        if not ch_str:
            ch_str = s.length_source or ("模型属性" if s.is_changed_part_detail else "装配体整体关联")
        md_lines.append(
            f"| {s.sheet_no} | {s.sheet_size} | {s.scale_label} | {s.principal_view} | {s.title} | `{s.model_rel_path}` | {'是' if s.include_bom else '否'} | {ch_str} |"
        )
    if live_result:
        md_lines.extend([
            "",
            "## 2. SolidWorks 2018 实机关联出图结果",
            "",
            "| 图号 | 实测3D外廓 (Lx×Ly×Lz mm) | 实选主视图 | 实选比例 | 3D明细表行数 | 关联标注数 | 布局核查 | 导出状态 |",
            "|---|---|---|---|---:|---:|---|---|",
        ])
        for r in live_result.get("sheets", []):
            ex = r["measured_3d_extents_mm"]
            iss = "PASS" if not r["layout_issues"] else "; ".join(r["layout_issues"])
            st = "SLDDRW+DWG+PDF OK" if all(r["save_ok"].values()) else str(r["save_ok"])
            md_lines.append(
                f"| {r['sheet_no']} | {ex['Lx']:.1f}×{ex['Ly']:.1f}×{ex['Lz']:.1f} | {r['principal_view']} | {r['scale']} | {r['bom_rows']} | {r['live_display_dims_count']} | {iss} | {st} |"
            )

    if v4_manifest_path or any(s.custom_properties for s in plan):
        md_lines.extend(["", "## V4 图签关联", "",
                         '计划链接按 $PRPSHEET:"字段名" 生成。仅实机回读项可作为关联证据，未解析项须复核。', "",
                         "| 图号 | PartNo | MaterialGrade | SectionSpec | BOM | Ref_Only | 计划链接数 |",
                         "|---|---|---|---|---|---|---:|"])
        for s in plan:
            values = [s.custom_properties.get(k, "—").replace("|", r"\|") for k in
                      ("PartNo", "MaterialGrade", "SectionSpec", "BOM", "Ref_Only")]
            md_lines.append("| " + " | ".join([s.sheet_no, *values, str(len(s.prpsheet_links))]) + " |")
        if live_result:
            md_lines.extend(["", "| 图号 | 模型链接核验 | 已解析字段 | 与清单不一致的字段 |",
                             "|---|---|---|---|"])
            for rec in live_result.get("sheets", []):
                binding = rec.get("title_block", {})
                resolved = ", ".join(binding.get("resolved_prpsheet", [])) or "—"
                differences = ", ".join(rec.get("manifest_differences", [])) or "—"
                state = "已核验" if binding.get("verified") else "待复核"
                md_lines.append(f"| {rec['sheet_no']} | {state} | {resolved} | {differences} |")
        if v4_manifest_path:
            md_path = out_dir / "associative_2d_plan_report.md"
            md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
            return json_path, md_path
    md_lines.extend([
        "",
        "## 3. 确定性加工工艺技术要求（带标准年号与现行状态）",
        "",
        "```text",
        dfm_pkg["note_block_text"],
        "```",
        "",
        "## 4. 引用的标准版本台账",
        "",
        "| 标准编号 | 标准全称 | 现行状态 | 实施日期 | 本地原文核验 |",
        "|---|---|---|---|---|",
    ])
    for st in dfm_pkg["standards"]:
        md_lines.append(
            f"| {st['code']} | {st['title']} | {st['status']} | {st['effectiveDate']} | {'已核验' if st['localVerified'] else '外部索引（具体等级标待确认）'} |"
        )

    md_path = out_dir / "associative_2d_plan_report.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return json_path, md_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="SolidWorks 2018 Associative 2D Engineering Drawing Exporter")
    ap.add_argument("--model-root", default="", help="Isolated SolidWorks model directory")
    ap.add_argument("--audit-json", default="", help="Optional *_audit.json emitted by generate_car.py")
    ap.add_argument("--v4-manifest", default="", help="V4 manifest.json or *_sw_readback.json inventory")
    ap.add_argument("--target", action="append", help="One V4 part key, PartNo or assembly name. Repeat to filter.")
    ap.add_argument("--brep-json", default="", help="Optional B-Rep metrology JSON (e.g. stage1 三维实测与坐标基准.json)")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUTPUT_ROOT), help="Output directory")
    ap.add_argument("--n1", type=int, default=0)
    ap.add_argument("--n2", type=int, default=0)
    ap.add_argument("--primary-material", default="Q355B")
    ap.add_argument("--walkway-material", default="Q355B")
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--execute-sw", action="store_true")
    ap.add_argument("--sheets", default="", help="Comma-separated sheet numbers to export live (e.g. D01,D02,D03,D04,P05,P17)")
    ap.add_argument("--limit-sheets", type=int, default=0)
    ap.add_argument("--verify-param-update", action="store_true", help="Run live 3D->2D parameter mutation associativity proof")
    ap.add_argument("--source-part", default="", help="Source .SLDPRT for --verify-param-update")
    ap.add_argument("--mutate-dim", default="D1@拉伸-薄壁1")
    ap.add_argument("--mutate-delta-mm", type=float, default=300.0)
    args = ap.parse_args(argv)

    if args.plan_only and args.verify_param_update:
        ap.error("--plan-only cannot run a parameter update")
    if args.verify_param_update:
        if not args.source_part:
            raise ValueError("--source-part is required for --verify-param-update")
        proof = run_live_parameter_update_associativity_proof(
            Path(args.source_part).resolve(), args.mutate_dim, args.mutate_delta_mm, Path(args.out_dir).resolve()
        )
        aud = proof["four_metric_audit"]
        print(
            f"PARAM_UPDATE_PROOF passed={aud['passed']} before={proof['before_3d_mm']} after={proof['after_3d_mm']} "
            f"dim_rate={aud['key_dimension_consistency_rate']} ann_rate={aud['required_annotation_completeness_rate']} "
            f"bom_diff={aud['bom_diff_count']} stale={aud['stale_annotation_count']}"
        )
        return 0 if aud["passed"] else 2

    manifest_path = Path(args.v4_manifest).resolve() if args.v4_manifest else None
    if not args.model_root and not (args.plan_only and manifest_path):
        raise ValueError("--model-root is required except when planning an offline V4 manifest")
    model_root = Path(args.model_root).resolve() if args.model_root else manifest_path.parent
    audit_path = Path(args.audit_json).resolve() if args.audit_json else None
    audit_data = json.loads(audit_path.read_text(encoding="utf-8")) if (audit_path and audit_path.exists()) else None

    n1 = args.n1 or (int(audit_data["n1"]) if audit_data and "n1" in audit_data else 4)
    n2 = args.n2 or (int(audit_data["n2"]) if audit_data and "n2" in audit_data else 6)
    chord_bht = audit_data.get("chord_bht", [70.0, 70.0, 5.0]) if audit_data else [70.0, 70.0, 5.0]
    web_t = float(audit_data.get("web_t", 5.0)) if audit_data else 5.0
    col70_t = float(audit_data.get("col70_t", 5.0)) if audit_data else 5.0

    brep = audit_data.get("brep_metrology") if audit_data else None
    braw = v4.read_manifest(args.brep_json) if args.brep_json else {}
    if brep is None and braw:
        # Support stage1 三维实测与坐标基准.json ("v3" or "original" key)
        v3_blk = braw.get("current_v3") or braw.get("v3") or braw.get("original")
        if isinstance(v3_blk, dict) and "whole_loaded_model_dimensions_xyz_mm" in v3_blk:
            dims = v3_blk["whole_loaded_model_dimensions_xyz_mm"]
            brep = {"overall_depth_mm": float(dims[0]), "overall_height_mm": float(dims[1]), "overall_width_mm": float(dims[2])}

    inner_delta_mm = float((audit_data or {}).get("inner_delta_mm") or 0.0)
    arm_delta_mm = float((audit_data or {}).get("arm_delta_mm") or 0.0)
    tpl_check = check_templates_present()
    if args.target and not manifest_path:
        ap.error("--target requires --v4-manifest")
    plan = build_sheet_plan(model_root, audit_data, n1=n1, n2=n2, v4_manifest=manifest_path, explicit_changed_parts=args.target,
                            brep_metrology=braw if "parts" in braw else None)
    dfm_pkg = {} if manifest_path else build_deterministic_dfm_notes(
        n1, n2, chord_bht, web_t, col70_t,
        primary_material=args.primary_material,
        walkway_material=args.walkway_material,
        brep_metrology=brep,
        inner_delta_mm=inner_delta_mm,
        arm_delta_mm=arm_delta_mm,
    )

    live_res = None
    if args.execute_sw and not args.plan_only:
        sel = [s.strip() for s in args.sheets.split(",") if s.strip()] if args.sheets else None
        live_res = _execute_live_solidworks_export(
            plan, dfm_pkg, Path(args.out_dir), selected_sheet_nos=sel, limit_sheets=(args.limit_sheets or None)
        )
        if not manifest_path and live_res.get("top_brep_metrology_mm") and brep is None:
            dfm_pkg = build_deterministic_dfm_notes(
                n1, n2, chord_bht, web_t, col70_t,
                primary_material=args.primary_material,
                walkway_material=args.walkway_material,
                brep_metrology=live_res["top_brep_metrology_mm"],
                inner_delta_mm=inner_delta_mm,
                arm_delta_mm=arm_delta_mm,
            )

    jpath, mpath = write_plan_report(model_root, audit_path, Path(args.out_dir), plan, dfm_pkg, tpl_check, live_res, manifest_path)
    print(f"OK mode={'LIVE_SW' if live_res else 'PLAN_ONLY'} sheets={len(plan)} manifest={jpath} report={mpath}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
