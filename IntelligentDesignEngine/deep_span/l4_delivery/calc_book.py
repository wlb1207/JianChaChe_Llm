"""Structured Markdown + pure-stdlib OOXML ``.docx`` calculation book generator.

Generates 《桥梁检查车结构智能设计计算说明书（研究验证稿）》 as BOTH Markdown
(``.md``) and a valid, Word-openable ``.docx`` built solely with Python stdlib
``zipfile`` and standards-compliant WordprocessingML XML (zero ``python-docx``).
Every XML part is parsed before packaging the two embedded PNG drawings.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
import zipfile

from . import figures
from .bom_and_drawing import safe_file_stem
from .factory_checks import run_factory_checks, validate_factory_checks
from .manufacturing import missing_pack
from .norm_bridge import LOCAL, PUBLIC, contract_for_bundle
from .schema import (
    BomCostCarbonSummary,
    CalculationBookArtifact,
    DeliveryInputBundle,
    EMBODIED_CARBON_NOTICE,
    MAX_HIGHWAY_SEGMENT_MM,
    NON_RELEASE_BANNER_EN,
    NON_RELEASE_BANNER_ZH,
    SUBMODEL_SCREENING_NOTICE,
    enforce_non_release,
    enforce_research_tree,
    extract_dfm_weld_angle_deg,
    extract_submodel_metrics,
    find_vendor_markers,
    require,
    sha256_file,
)


CALC_BOOK_TITLE: str = "桥梁检查车结构智能设计计算说明书（研究验证稿）"

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"

_FIXED_ZIP_DATE = (2026, 1, 1, 0, 0, 0)


def _xml_clean(text: Any) -> str:
    """Escape XML special characters and strip illegal XML 1.0 control chars."""
    raw = str(text)
    filtered = "".join(
        ch for ch in raw if ch in ("\t", "\n", "\r") or (0x20 <= ord(ch) <= 0xD7FF) or (0xE000 <= ord(ch) <= 0xFFFD)
    )
    return xml_escape(filtered, {'"': "&quot;", "'": "&apos;"})


def _fmt_num(val: Any, digits: int = 2, default: str = "N/A") -> str:
    if val is None:
        return default
    try:
        return f"{float(val):.{digits}f}"
    except (TypeError, ValueError):
        return str(val)


def _w_paragraph(
    text: str,
    *,
    style: str | None = None,
    bold: bool = False,
    color_hex: str | None = None,
    size_half_pt: int | None = None,
    align: str | None = None,
    shade_hex: str | None = None,
    keep_next: bool = False,
    page_break_before: bool = False,
    compact: bool = False,
    after_table: bool = False,
) -> str:
    ppr_parts: list[str] = []
    if style:
        ppr_parts.append(f'<w:pStyle w:val="{_xml_clean(style)}"/>')
    if keep_next:
        ppr_parts.append("<w:keepNext/>")
    if page_break_before:
        ppr_parts.append("<w:pageBreakBefore/>")
    if shade_hex:
        ppr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{_xml_clean(shade_hex)}"/>')
    if compact:
        ppr_parts.append('<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>')
    elif after_table:
        ppr_parts.append('<w:spacing w:before="90"/>')
    if align:
        ppr_parts.append(f'<w:jc w:val="{_xml_clean(align)}"/>')
    ppr = f"<w:pPr>{''.join(ppr_parts)}</w:pPr>" if ppr_parts else ""

    rpr_parts: list[str] = []
    if bold:
        rpr_parts.append("<w:b/>")
    if color_hex:
        rpr_parts.append(f'<w:color w:val="{_xml_clean(color_hex)}"/>')
    if size_half_pt is not None:
        rpr_parts.append(f'<w:sz w:val="{int(size_half_pt)}"/><w:szCs w:val="{int(size_half_pt)}"/>')
    rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>" if rpr_parts else ""

    return (
        f"<w:p>{ppr}<w:r>{rpr}"
        f'<w:t xml:space="preserve">{_xml_clean(text)}</w:t>'
        f"</w:r></w:p>"
    )


def _w_table(headers: Sequence[str], rows: Sequence[Sequence[Any]], *, compact=False,
             widths=None, signature=False) -> str:
    col_count = max(1, len(headers))
    sizes = widths or [1] * col_count
    require(len(sizes) == col_count and min(sizes) > 0, "table widths do not match columns")
    sizes = [int(9000 * size / sum(sizes)) for size in sizes]
    grid_cols = "".join(f'<w:gridCol w:w="{width}"/>' for width in sizes)
    tbl_pr = (
        "<w:tblPr>"
        '<w:tblStyle w:val="TableGrid"/>'
        '<w:tblW w:w="9000" w:type="dxa"/>'
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="334155"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="94A3B8"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="334155"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="94A3B8"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        "</w:tblBorders>"
        + ('<w:tblLayout w:type="fixed"/>' if widths else "")
        + "</w:tblPr>"
    )

    def _cell(val: Any, column: int, *, header: bool = False, alt=False, keep=False) -> str:
        shade = "1E293B" if header else "F1F5F9" if alt else "FFFFFF"
        color = "FFFFFF" if header else "0F172A"
        tc_pr = (
            "<w:tcPr>"
            f'<w:tcW w:w="{sizes[column]}" w:type="dxa"/>'
            f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>'
            "<w:tcMar>"
            '<w:top w:w="60" w:type="dxa"/><w:bottom w:w="60" w:type="dxa"/>'
            '<w:left w:w="90" w:type="dxa"/><w:right w:w="90" w:type="dxa"/>'
            "</w:tcMar>"
            '<w:vAlign w:val="center"/>'
            "</w:tcPr>"
        )
        para = _w_paragraph(str(val), bold=header, color_hex=color, size_half_pt=18, keep_next=header or keep,
                            compact=compact)
        return f"<w:tc>{tc_pr}{para}</w:tc>"

    tr_xml: list[str] = [
        "<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>"
        + "".join(_cell(h, i, header=True) for i, h in enumerate(headers))
        + "</w:tr>"
    ]
    for index, row in enumerate(rows):
        padded = list(row) + [""] * max(0, col_count - len(row))
        height = '<w:trHeight w:val="1040" w:hRule="atLeast"/>' if signature else ""
        tr_xml.append("<w:tr><w:trPr><w:cantSplit/>" + height + "</w:trPr>" +
                      "".join(_cell(v, i, alt=widths and index % 2 and not signature,
                                    keep=(signature or compact and len(rows) <= 3) and index < len(rows) - 1)
                              for i, v in enumerate(padded[:col_count])) + "</w:tr>")
    return f"<w:tbl>{tbl_pr}<w:tblGrid>{grid_cols}</w:tblGrid>{''.join(tr_xml)}</w:tbl>"


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    def _esc(val: Any) -> str:
        return str(val).replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(_esc(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        padded = list(row) + [""] * max(0, len(headers) - len(row))
        lines.append("| " + " | ".join(_esc(v) for v in padded[: len(headers)]) + " |")
    return "\n".join(lines)


def _build_content_types_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{_CT_NS}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/word/header1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
        '<Override PartName="/word/footer1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
        '<Override PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>"
    )


def _build_root_rels_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
        'Target="docProps/core.xml"/>'
        "</Relationships>"
    )


def _build_document_rels_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" '
        'Target="header1.xml"/>'
        '<Relationship Id="rId3" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" '
        'Target="footer1.xml"/>'
        f'<Relationship Id="rId4" Type="{_R_NS}/image" Target="media/{figures.FILES[0]}"/>'
        f'<Relationship Id="rId5" Type="{_R_NS}/image" Target="media/{figures.FILES[1]}"/>'
        "</Relationships>"
    )


def _build_core_props_xml(bundle: DeliveryInputBundle) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<cp:coreProperties xmlns:cp="{_CP_NS}" xmlns:dc="{_DC_NS}">'
        f"<dc:title>{_xml_clean(CALC_BOOK_TITLE)}</dc:title>"
        f"<dc:subject>{_xml_clean(bundle.design_id)} | engineering_release: false</dc:subject>"
        "<dc:creator>L4-Delivery-Kit (Vendor-Neutral)</dc:creator>"
        f"<dc:description>{_xml_clean(NON_RELEASE_BANNER_ZH)} | "
        f"structural_graph_sha256={_xml_clean(bundle.structural_graph_sha256)}</dc:description>"
        "</cp:coreProperties>"
    )


def _build_styles_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{_W_NS}">'
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="SimSun"/>'
        '<w:sz w:val="21"/><w:szCs w:val="21"/>'
        "</w:rPr></w:rPrDefault></w:docDefaults>"
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/>'
        '<w:pPr><w:spacing w:after="100" w:line="276" w:lineRule="auto"/></w:pPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Title">'
        '<w:name w:val="Title"/>'
        '<w:basedOn w:val="Normal"/>'
        '<w:pPr><w:spacing w:before="120" w:after="160"/><w:jc w:val="center"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="0F172A"/><w:sz w:val="34"/><w:szCs w:val="34"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/>'
        '<w:basedOn w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="220" w:after="100"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1E3A8A"/><w:sz w:val="26"/><w:szCs w:val="26"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading2">'
        '<w:name w:val="heading 2"/>'
        '<w:basedOn w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="140" w:after="80"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="334155"/><w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr>'
        "</w:style>"
        '<w:style w:type="table" w:styleId="TableGrid">'
        '<w:name w:val="Table Grid"/>'
        "</w:style>"
        "</w:styles>"
    )


def _build_header_xml(bundle: DeliveryInputBundle) -> str:
    header_line = (
        f"{CALC_BOOK_TITLE} | design_id: {bundle.design_id} | engineering_release: false"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:hdr xmlns:w="{_W_NS}">'
        + _w_paragraph(header_line, bold=True, color_hex="991B1B", size_half_pt=16, align="right")
        + "</w:hdr>"
    )


def _build_footer_xml(bundle: DeliveryInputBundle) -> str:
    line1 = (
        f"Provenance Footer | design_id={bundle.design_id} | "
        f"engineering_release: false | vendor_neutral: true"
    )
    line2 = (
        f"structural_graph_sha256={bundle.structural_graph_sha256} | "
        f"physics_sha256={bundle.physics_sha256}"
    )
    line3 = (
        f"geometry_sha256={bundle.geometry_sha256} | "
        f"evidence_sha256={bundle.evidence_sha256}"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:ftr xmlns:w="{_W_NS}">'
        + _w_paragraph(line1, bold=True, color_hex="991B1B", size_half_pt=15, align="left")
        + _w_paragraph(line2, color_hex="334155", size_half_pt=14, align="left")
        + _w_paragraph(line3, color_hex="334155", size_half_pt=14, align="left")
        + "</w:ftr>"
    )


def _write_deterministic_docx(docx_path: Path, xml_parts: dict[str, str | bytes]) -> tuple[str, ...]:
    """Validate every XML part with ``ElementTree`` and write a deterministic OOXML ``.docx``."""
    ordered_names = tuple(sorted(xml_parts.keys()))
    for name in ordered_names:
        part = xml_parts[name]
        if isinstance(part, bytes):
            require(name.startswith("word/media/") and name.endswith(".png") and
                    part.startswith(b"\x89PNG\r\n\x1a\n") and part[-8:-4] == b"IEND", "invalid inline PNG")
        else:
            ET.fromstring(part)
            require(not find_vendor_markers(part), "non-neutral OOXML content")

    with zipfile.ZipFile(docx_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in ordered_names:
            info = zipfile.ZipInfo(filename=name, date_time=_FIXED_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            part = xml_parts[name]
            zf.writestr(info, part if isinstance(part, bytes) else part.encode("utf-8"))
    return ordered_names


def _corner_alert(uq):
    """Keep completion, observed failures and statistical interpretation separate."""
    labels = {"ritz_lambda": "Ritz 屈曲系数", "stress_mpa": "峰值应力", "strength_util": "强度利用率",
              "deflection_ratio": "挠度限值比", "wheel_kn": "轮压", "broadband": "宽频响应",
              "seat_kn": "单座反力", "rail_kn": "单轨合力", "k_nom": "额定抗倾覆",
              "k_105": "105% 抗倾覆", "k_park": "停放抗倾覆", "states": "计算组合数"}
    failures = uq.get("failed_checks") or sorted({
        k for item in uq.get("corners", ()) for k in item.get("failed_checks", ())})
    if not failures:
        return ""
    names = "、".join(labels.get(key, key) for key in failures)
    alert = f"{names}未通过角点筛查。"
    limit = uq.get("limits", {}).get("ritz_lambda_min")
    if "ritz_lambda" in failures and limit is not None and uq.get("min_ritz_lambda") is not None:
        alert += f"最小 Ritz 屈曲系数 {uq['min_ritz_lambda']:.3f}，低于 {limit:.2f}，须复核相应组合。"
    return alert


def _figures_and_checks(bundle, body, markdown):
    """Keep project screening thresholds separate from member-level code checks."""
    phy = bundle.physics_216_summary
    ratios = figures.ratios(phy)
    title = "断面投影与验算依据"
    body.append(_w_paragraph(title, style="Heading2"))
    markdown.append("### " + title + "\n")
    obstacle_key = "，橙色为障碍物" if bundle.obstacles_xy_mm else ""
    captions = (
        f"图 1　桥梁断面与检查车包络投影　蓝色为构件轴线，绿色为轨位{obstacle_key}。外轨距 {bundle.rail_gauge_mm:g} mm。",
        "图 2　关键指标与限值之比　从上至下为应力、挠度、屈曲、轮压及 2% 阻尼宽频 Z、Y 向响应。")
    for i, caption in enumerate(captions, 1):
        body.extend((figures.drawing(i, caption), _w_paragraph(caption, align="center", size_half_pt=18,
                                                            color_hex="38566A")))
        markdown.append(caption + "\n")
    description = "裕度为 1 减去图示比值。屈曲取下限除以计算值，其余取计算值除以上限。"
    body.append(_w_paragraph(description, size_half_pt=18))
    markdown.extend([description + "\n", _md_table(("指标", "限值比", "剩余裕度"), [
        (label, f"{v:.3f}", f"{1-v:+.1%}") if v is not None else (label, "待核", "待核")
        for label, v in ratios]) + "\n"])

    def ratio(i):
        value = ratios[i][1]
        return "待核" if value is None else f"{value:.3f}"

    def block(heading, formula, note):
        p = _w_paragraph(heading + "　　" + formula, color_hex="143D57", bold=True,
                         shade_hex="EAF2F6", size_half_pt=20, keep_next=True)
        body.extend((p, _w_paragraph(note, size_half_pt=19)))
        markdown.extend([f"**{heading}**　{formula}\n", note + "\n"])

    block("GB/T 3811　许用应力法", "ησ = σmax / [σ] ≤ 1",
          f"本模型峰值应力与项目限值之比为 {ratio(0)}。材料、载荷组合、剪应力与局部应力仍须逐项核对。")
    block("GB 50017　轴心受压稳定", "ηN = N / (φ A f) ≤ 1",
          f"须按杆件核定轴力、稳定系数、面积和强度设计值。整体屈曲限值比为 {ratio(2)}，轴压及压弯验算待核。")
    lo, hi = phy.get("broadband_band_hz", (1.35, 3.30))
    block(f"宽频限值　{lo:.2f}–{hi:.2f} Hz", "max |a(f) / F(f)| ≤ alim",
          f"项目限值为 {phy.get('broadband_limit', 6.):g} mm/s²/N。2% 阻尼下，Z、Y 向峰值的限值比分别为 {ratio(4)}、{ratio(5)}。")
    limits = phy.get("reaction_limits", {})
    if all(key in limits for key in ("rail_kn", "k_nom", "k_105", "k_park")):
        note = (f"单座须为正，单轨两座之和须 ≥ {limits['rail_kn']:g} kN。额定、105% 与停放抗倾覆系数下限依次为 "
                f"{limits['k_nom']:.2f}、{limits['k_105']:.2f}、{limits['k_park']:.2f}。")
    else:
        note = "单座弹簧反力按轨道求和。需逐工况提供带符号的支反力、稳定力矩与倾覆力矩及项目限值后复核。"
    block("支反力与抗倾覆", "Ri = ki (δi − ui)　　K = M稳 / M倾", note)
    return figures.media(bundle)


def _value(number, digits=3):
    if number is None:
        return "待核"
    if type(number) is bool:
        return "是" if number else "否"
    if isinstance(number, (int, float)):
        if number == 0:
            return "0"
        if abs(number) < 10**-digits:
            return f"{number:.2g}"
        return f"{number:.{digits}f}".rstrip("0").rstrip(".")
    return str(number)


def _trace_rows(bundle, contract, checks, pack):
    """Compare actual observations only. A requested limit is never a measurement."""
    d, s = checks["dynamic_1_25x"], checks["static_1_5x"]
    b, w = checks["bolt_group_gb50017"], checks["weld_gb50661"]
    h = checks["hanger_interface_envelope"]
    phy = bundle.physics_216_summary
    observed = {**bundle.odd_summary, **phy, **bundle.odd_summary.get("measured_dimensions", {}),
                **pack.get("declared_values", {})}
    observed.update(headroom_mm=bundle.clear_headroom_mm, rated_payload_min_kn=bundle.rated_capacity_kn,
                    highway_transport_length_max_mm=max(bundle.segment_lengths_mm),
                    work_wind_pa=bundle.wind_work_pa, park_wind_pa=bundle.wind_park_pa,
                    stress_utilization=phy.get("strength_util"), point_load_min_kn=d["point_load_kn"],
                    dynamic_load_factor=d["factor"], static_load_factor=s["factor"],
                    dynamic_cycles=d["cycles"], static_hold_minutes=s["hold_minutes"],
                    hanger_pullout_safety_factor_min=h["pullout_safety_factor"],
                    fillet_min_mm=w["fillet_mm"],
                    m20_hole_diameter_mm=b["supplied_hole_diameter_mm"] if b["bolt_count"] else None,
                    m20_10_9s_pretension_kn=b["supplied_pretension_kn"] if b["bolt_count"] else None)
    for key, dim in (("bolt_end_dist_ratio_d0", "end_distance_mm"),
                     ("bolt_edge_dist_ratio_d0", "edge_distance_mm"),
                     ("bolt_pitch_min_ratio_d0", "pitch_mm")):
        joints = b.get("locations", [b])
        observed[key] = (min(j[dim] / j["supplied_hole_diameter_mm"] for j in joints)
                         if all(j[dim] is not None and j["supplied_hole_diameter_mm"] for j in joints) else None)
    for key, module in pack.get("safety_modules_summary", {}).items():
        if module.get("count") is not None:
            observed[key] = module["count"] > 0
    fields = [
        ("headroom_min_mm", "走道净高下限", "headroom_mm"),
        ("headroom_max_mm", "走道净高上限", "headroom_mm"),
        ("clear_width_min_mm", "净宽下限", "clear_width_mm"),
        ("clear_width_max_mm", "净宽上限", "clear_width_mm"),
        ("guard_height_mm", "护栏高度"), ("kickplate_height_mm", "踢脚板高度"),
        ("entrance_kickplate_height_mm", "入口踢脚板高度"),
        ("guard_gap_max_mm", "栏杆间隙", "guard_gap_mm"),
        ("ladder_width_min_mm", "直梯宽度下限"), ("ladder_width_max_mm", "直梯宽度上限"),
        ("ladder_rung_pitch_min_mm", "梯棍间距下限"), ("ladder_rung_pitch_max_mm", "梯棍间距上限"),
        ("cage_start_height_min_mm", "护笼起高下限"), ("cage_start_height_max_mm", "护笼起高上限"),
        ("cage_diameter_min_mm", "护笼直径下限"), ("cage_diameter_max_mm", "护笼直径上限"),
        ("work_wind_m_s", "作业抗风能力"), ("park_wind_m_s", "驻车抗风能力"),
        ("work_wind_pa", "作业风压"), ("park_wind_pa", "驻车风压"),
        ("point_load_min_kn", "试验集中载荷"), ("rated_payload_min_kn", "整车额定载荷"),
        ("stress_utilization", "工作强度利用率"), ("dynamic_load_factor", "动载倍率"),
        ("dynamic_cycles", "计划动载循环"), ("static_load_factor", "静载倍率"),
        ("static_hold_minutes", "计划持荷时间"),
        ("m20_10_9s_pretension_kn", "设计预拉力"), ("m20_hole_diameter_mm", "标准孔直径"),
        ("bolt_end_dist_ratio_d0", "端距 / d0"), ("bolt_edge_dist_ratio_d0", "边距 / d0"),
        ("bolt_pitch_min_ratio_d0", "孔距 / d0"), ("fillet_min_mm", "角焊脚基本下限"),
        ("hanger_pullout_safety_factor_min", "单杆抗拔系数"),
        ("highway_transport_length_max_mm", "最大运输段长"),
        ("coating_dft_um", "涂层干膜厚度"), ("control_cabinet_ip_min", "控制柜防护", "control_cabinet_ip"),
        ("button_box_ip_min", "按钮盒防护", "button_box_ip"),
        ("motor_ip_min", "电机防护", "motor_ip"), ("anti_derail_hooks", "防脱轨装置"),
        ("wind_lock_clamps", "驻车防风锁定"), ("drive_motor_mounts", "驱动电机座"),
        ("end_buffers_and_limits", "缓冲与限位")]
    rows = []
    for key, label, *source in fields:
        row = contract["governing_limits"].get(key)
        if not row or (key.startswith("cage_") and key not in observed):
            continue
        value = observed.get(key, observed.get(source[0]) if source else None)
        limit, op = row["governing_value"], row["direction"]
        unit = "" if row["unit"] in ("—", "1") else row["unit"]
        if key == "fillet_min_mm" and w["min_fillet_mm"] is not None:
            limit = max(limit, w["min_fillet_mm"])
        actual, margin, verdict = _value(value), "—", "待核"
        symbol = {"min": "≥", "max": "≤", "lt": "<", "gt": ">", "eq": "=", "required": ""}.get(op, "")
        threshold = "必须配置" if op == "required" else f"{symbol} {_value(limit)} {unit}".strip()
        if unit == "IP":
            threshold = f"≥ IP{limit:g}"
            if value is not None:
                ip = int(str(value).upper().removeprefix("IP"))
                actual = f"IP{ip}"
                verdict = "符合" if ip//10 >= limit//10 and ip%10 >= limit%10 else "不符"
        elif value is not None and op == "required":
            verdict = "已列项" if value is True else "缺项"
        elif type(value) in (float, int) and type(limit) in (float, int):
            diff = value-limit if op not in ("max", "lt") else limit-value
            if op == "eq":
                diff = -abs(diff)
            margin = _value(diff)
            ok = diff > 0 if op in ("lt", "gt") else diff >= 0
            verdict = "符合" if ok else "超限"
        code = row["standard_code"].split(" / ")[0]
        ref = row["clause_ref"] if row["provenance_tier"] != PUBLIC else "目录参数"
        if key == "fillet_min_mm" and w["min_fillet_mm"] is not None:
            code, ref = "GB 50661—2011", "表5.4.2"
        rows.append((label, f"{code} {ref}", threshold, actual, margin, verdict))
    return rows


def append_review(bundle, body, markdown, *, norm_contract=None, factory_checks=None, manufacturing_pack=None):
    """Common V4 review appendices for the standalone and desktop books."""
    contract = contract_for_bundle(bundle, norm_contract)
    checks = (run_factory_checks(bundle, contract) if factory_checks is None else
              validate_factory_checks(factory_checks, contract))
    pack = missing_pack() if manufacturing_pack is None else manufacturing_pack
    enforce_non_release(pack.get("engineering_release"), "manufacturing_pack")
    enforce_research_tree(pack, "manufacturing_pack")
    tables = 0

    def title(text, level=1, *, new_page=False):
        body.append(_w_paragraph(text, style=f"Heading{level}", page_break_before=new_page))
        markdown.append("#" * (level+1) + " " + text + "\n")

    def paragraph(text, *, alert=False, small=False, together=False):
        body.append(_w_paragraph(text, color_hex="991B1B" if alert else "334155", bold=alert,
                                 size_half_pt=17 if small else 20, keep_next=together,
                                 after_table=bool(body and body[-1].endswith("</w:tbl>"))))
        markdown.append(("**" + text + "**" if alert else text) + "\n")

    def table(headers, rows, widths, *, signature=False):
        nonlocal tables
        tables += 1
        body.append(_w_table(headers, rows, compact=True, widths=widths, signature=signature))
        markdown.append(_md_table(headers, rows) + "\n")

    def verdict(check):
        if check["passed"]:
            return "计算通过"
        if check.get("status") == "REANALYSIS_REQUIRED":
            return "须重算"
        if check.get("status") == "INSUFFICIENT_DATA" or check.get("method") in (
                "LOAD_RATIO_ESTIMATE", "INSUFFICIENT_DATA") or check.get("utilization", 1) is None:
            return "资料不足"
        return "未通过"

    def pair(obj, a, b):
        return f"{_value(obj.get(a))} / {_value(obj.get(b))}"

    d, s = checks["dynamic_1_25x"], checks["static_1_5x"]
    b, w = checks["bolt_group_gb50017"], checks["weld_gb50661"]
    h = checks["hanger_interface_envelope"]
    matrix = _trace_rows(bundle, contract, checks, pack)
    exceeded = [row[0] for row in matrix if row[-1] in ("超限", "不符", "缺项")]
    pending = [row[0] for row in matrix if row[-1] == "待核"]
    title("附录 A　RAG 规范仲裁与冲突拦截摘要", new_page=True)
    summary = "五项计算通过" if checks["overall_pass"] else "尚未全部通过"
    paragraph(f"18 套国标与行标条款溯源审查版　仲裁状态 {contract['status']}，出厂校核{summary}。",
              alert=not checks["overall_pass"])
    paragraph(f"contract_sha256　{contract['contract_sha256']}", small=True)
    tiers = contract["provenance_tiers"]
    paragraph(f"本地原文与规则索引 {LOCAL} 共 {tiers[LOCAL]} 套。公开目录 {PUBLIC} 共 {tiers[PUBLIC]} 套。"
              "成组标准按知识包计数。目录核验仅确认版本及项目筛查依据，正式引用前须复核标准原文。")
    rows = []
    for i, entry in enumerate(contract["standard_packs"], 1):
        status = entry["status"]
        state = ("过渡期" if status.startswith("TRANSITION") else "组合包" if status == "BASELINE_COMPOSITE"
                 else "待换版" if "UPCOMING" in status else
                 "现行" if status == "CURRENT" else status)
        rows.append((f"{i:02d}", entry["code"], entry["title"],
                     "本地" if entry["provenance_tier"] == LOCAL else "目录", state))
    table(("序号", "标准编号与版本", "名称或适用主题", "来源", "状态"), rows, (7, 36, 39, 8, 10))
    for entry in contract["standard_packs"]:
        if entry.get("superseded_by"):
            paragraph(entry["code"].split(" / ")[0] + " 换版提示　" + str(entry["superseded_by"]), small=True)
    title("冲突拦截与豁免清单", 2)
    issues = []
    for kind, key in (("拦截", "conflicts"), ("待签", "waivers")):
        for row in contract[key]:
            issues.append((kind, row.get("key", "—"), _value(row.get("requested_value")),
                           _value(row.get("governing_value")), row.get("reason", row.get("code", "待复核"))))
    if issues:
        table(("处理", "参数", "申请值", "控制值", "理由"), issues, (10, 24, 13, 13, 40))
        for item in contract["conflicts"]:
            paragraph(f"{item['code']}　{item['standard_code']} {item['clause_ref']}", alert=True, small=True)
    else:
        paragraph("本次未发现放宽请求或待签豁免。")
    paragraph(f"拦截 {len(contract['conflicts'])} 项，待签豁免 {len(contract['waivers'])} 项。"
              "业主、企业、国标及历史案例按生效限值从严仲裁，同值按层级选取依据。未自动批准任何豁免。")
    if pack.get("normative_waivers"):
        paragraph("制造包另附下列待签事项。", alert=True, together=True)
        table(("依据", "参数", "实值", "限值"),
              [(item.get("clause", "待核"), item.get("parameter", "待核"),
                _value(item.get("actual_mm")), _value(item.get("limit_mm"))) for item in pack["normative_waivers"]],
              (42, 28, 15, 15))
    if contract["rag_hits"]:
        title("离线检索命中条款", 2)
        table(("规则编号", "条号或目录", "主题"),
              [(x["rule_id"], x["clause_ref"], x["topic"]) for x in contract["rag_hits"][:5]], (22, 34, 44))
    title("附录 B　全车关键参数 ↔ 国标条款号溯源矩阵表")
    paragraph("数值和裕度采用仲裁限值栏的单位。下限裕度取实值减限值，上限反向计算。"
              "负值表示超限，严格不等式的零裕度也不通过。缺少实模或试验值时标为待核。")
    table(("关键参数", "标准与条款号", "仲裁限值", "实算/实模值", "裕度", "判定"),
          matrix, (18, 29, 16, 15, 11, 11))
    if exceeded:
        paragraph("实算或申报值未满足限值的项目包括" + "、".join(exceeded) + "。请复核设计及制造记录。", alert=True)
    if pack.get("declared_values"):
        paragraph("涂层与电气防护取自下料表和外购清单的声明值。干膜实测及设备防护检验记录须另核。", small=True)
    measured = bundle.odd_summary.get("measured_dimensions", {})
    if measured:
        widths = measured.get("width_sections_mm", {})
        paragraph("几何值取自本次装配模型。门架斜撑、踢脚板和腰杆处的横向净宽依次为 "
                  + "、".join(_value(widths.get(k)) for k in ("knee", "toe board", "waist rail"))
                  + " mm。净高取踏板至梁底基准面距离，局部通道净空另核。", small=True)
        guard_desc = (f"装配清单复核 {measured['guards_checked']} 处护栏，取各处最小高度与最大间距。"
                      "中间横杆取轴线标高，上下边界取扶手及踢脚板顶面。"
                      if "guards_checked" in measured else
                      f"两端平台共抽取 {measured.get('platform_sides', 0)} 个侧面。护栏和踢脚板高度自格栅顶面量起，"
                      "中间横梁间隙按相邻构件边缘的垂直净距计。")
        paragraph(guard_desc + "直梯宽度按梯棍横向跨度筛查，梯棍间距取轴线差。"
                  "几何筛查不包含开启行程和制造偏差。", small=True)
        if measured.get("ladder_count"):
            threshold = contract["governing_limits"].get("cage_required_height_mm", {}).get("governing_value")
            paragraph(f"直梯 {measured['ladder_count']} 部，最大攀爬高度 {_value(measured['max_ladder_climb_mm'])} mm，"
                      f"已设护笼 {measured['cage_count']} 部。攀爬高度超过 {_value(threshold)} mm 时须设护笼。", small=True)
    tightened = [(key, _value(row["governing_value"]), row["governing_source_id"])
                 for key, row in contract["governing_limits"].items() if row["governing_tier"] == "owner_contract"]
    if tightened:
        title("业主合同控制项", 2)
        table(("参数", "生效限值", "来源编号"), tightened, (35, 18, 47))

    title("附录 C　出厂级载荷与连接校核")
    paragraph(f"factory_checks_sha256　{checks['factory_checks_sha256']}", small=True, together=True)
    title("C.1　1.25× 动载与 1.5× 静载承载能力试验", 2)
    paragraph(f"按 JT/T 1430—2022 附录 A，集中载荷 P 和均布载荷 Q 分别取 {_value(d['point_load_kn'])}、"
              f"{_value(d['distributed_load_kn'])} kN。集中载荷下限为 {_value(d['point_load_min_kn'])} kN。"
              f"自重 G 为 {_value(d['dead_load_kn'])} kN。竖向合力取 φ[G + λ(P + Q)]。", together=True)
    table(("条款", "倍率 λ", "系数 φ", "λP / λQ（kN）", "合力（kN）", "计划试验"),
          [("A.4.3", _value(d["factor"]), _value(d["dynamic_coefficient"], 4),
            pair(d, "factored_point_kn", "factored_distributed_kn"), _value(d["total_load_kn"]), f"{d['cycles']} 次循环"),
           ("A.4.4", _value(s["factor"]), "1", pair(s, "factored_point_kn", "factored_distributed_kn"),
            _value(s["total_load_kn"]), f"持荷 {s['hold_minutes']:g} min")], (13, 12, 13, 23, 18, 21))
    title("最大等效应力与材料限值", 2)
    table(("工况", "峰值（MPa）", "判据（MPa）", "利用比", "判定"),
          [("动载", _value(d["max_stress_mpa"]), "≤ 许用应力 " + _value(d["allowable_mpa"]),
            _value(d["utilization"], 4), verdict(d)),
           ("静载", _value(s["max_stress_mpa"]), "< 屈服强度 " + _value(s["yield_mpa"]),
            _value(s["utilization"], 4), verdict(s))], (13, 19, 34, 15, 19))
    if d["method"] == "SIGNED_BEAM_ENVELOPE":
        paragraph(f"集中载荷共检查 {d['point_positions']} 个加载位置，覆盖走道与平台节点及偏心面荷载。"
                  "均布载荷按走道分担宽度分配。"
                  f"动载 {d['states']} 组，控制杆件 {d['critical_member']}，工况 {d['critical_case']}。"
                  f"静载 {s['states']} 组，控制杆件 {s['critical_member']}，工况 {s['critical_case']}。")
        paragraph("梁端按轴力与双向弯矩取最大正应力，横剪与扭剪叠加后按 √(σ² + 3τ²) 取等效应力包络。"
                  "全车按参与计算的杆件中最低材料限值筛查，节点局部应力另核。")
    elif any(x["method"] == "LOAD_RATIO_ESTIMATE" for x in (d, s)):
        paragraph("仅有工作应力峰值。表中比例外推值用于估算，缺少对应加载位置的响应，不能判定试验通过。", alert=True)
    else:
        paragraph("按分项应力包络或输入的相应试验工况应力计算，须复核控制位置与荷载来源。")
    if not d["loads_ok"]:
        paragraph("集中或额定载荷未达到仲裁下限、均布加载不足或缺少完整的加载数据。", alert=True)
    if d["cycles"] < d["required_cycles"] or s["hold_minutes"] < s["required_hold_minutes"]:
        paragraph(f"试验方案未满足动载至少 {d['required_cycles']} 次、静载持荷至少 "
                  f"{s['required_hold_minutes']:g} min 的要求。", alert=True)
    if s["residual_deformation_mm"] is not None:
        note = "输入的卸载残余变形为 " + _value(s["residual_deformation_mm"], 6) + " mm。"
    else:
        note = "未提供卸载挠度差实测值。弹性预测不能替代卸载实测。"
    paragraph("静载须严格低于材料屈服强度，卸载后应无残余变形。"
              f"{note}校核结果 no_residual_deformation = {str(s['no_residual_deformation']).lower()}。", alert=True)

    title("C.2　10.9S M20 高强螺栓群与拼接法兰", 2)
    paragraph("按 GB 50017—2017 第 11 章与 GB/T 1231—2024，标准孔 d0 = 22 mm，预拉力 P = 155 kN。"
              "摩擦型受剪承载力取 0.9 n_f μP，受拉取 0.8P。直接承受动载的连接按 11.5.4 采用摩擦型。")
    connection = {"friction": "摩擦型", "bearing": "承压型"}.get(b.get("connection_type"), "待核")
    paragraph(f"本次控制连接按{connection}验算。表中同时列出两种抗剪及拉剪组合利用比，板件承压单独校核。"
              "直接动载不得采用承压型。", alert=b.get("connection_allowed") is False)
    paragraph(f"控制法兰 {b['station_id']}，共核对 {b.get('checked_count', 1)} 组。"
              f"单组螺栓 {_value(b['bolt_count'] or None)} 个，轴力 / 剪力 {pair(b, 'axial_kn', 'shear_kn')} kN，"
              f"双向弯矩 {pair(b, 'moment_knm', 'secondary_moment_knm')} kN·m。")
    if b.get("states"):
        paragraph(f"法兰按构件端力换算至板面，包络 {b['states']} 组行走、制动、驻车与试验工况。"
                  f"控制法兰扭矩为 {_value(b['torsion_knm'])} kN·m，单栓扭剪分量上限 "
                  f"{_value(b.get('torsional_shear_kn'))} kN，与平动剪力按绝对值叠加。", small=True)
    table(("项目", "计算值", "项目", "计算值"),
          [("摩擦型抗剪利用比", _value(b["friction_shear_util"]), "承压型抗剪利用比", _value(b["bearing_shear_util"])),
           ("抗拉利用比", _value(b["tension_util"]), "板件承压利用比", _value(b["bearing_util"])),
           ("撬力放大系数", _value(b["prying_factor"]), "撬力利用比 prying_util", _value(b["prying_util"])),
           ("摩擦型拉剪组合", _value(b.get("friction_interaction_util")),
            "承压型拉剪组合", _value(b.get("bearing_interaction_util"))),
           ("抗滑移系数 μ", _value(b["slip_factor"]), "综合判定", verdict(b))], (33, 15, 36, 16))
    title("各组孔端距、边距与中心距最小值", 2)
    spacing = []
    for label, key, field in (("端距", "end", "end_distance_mm"), ("边距", "edge", "edge_distance_mm"),
                              ("孔距", "pitch", "pitch_mm")):
        joints = b.get("locations", [b])
        control = min(joints, key=lambda j: (j[field] is not None, j[field] or 0.))
        val, minimum = control[field], control["minimum_mm"][key]
        ratio = minimum / 22
        text = f"{ratio:.1f}" if ratio.is_integer() else _value(ratio)
        spacing.append((label, control["station_id"], f"≥ {text} d0", _value(minimum), _value(val),
                        "待核" if val is None else "符合" if val >= minimum else "不符"))
    table(("项目", "控制法兰", "下限", "要求（mm）", "实值（mm）", "判定"), spacing, (12, 17, 19, 19, 20, 13))
    if b.get("spacing_failures"):
        paragraph("孔位不合格或缺少尺寸的法兰　" + "、".join(b["spacing_failures"]), alert=True)
    if not b["bolt_spec_ok"]:
        paragraph("实配螺栓、孔径或预拉力与 10.9S M20 标准孔设计条件不符。利用比仅供复核。", alert=True)
    paragraph("螺栓群按形心分配轴力与弯矩。撬力取输入放大系数或 1 + 板条力臂 / 支点边距。"
              "摩擦型拉剪利用比相加，承压型取拉剪利用比平方和的平方根。"
              "弯矩、轴力与剪力取分量包络时，峰值可能分属不同工况。接触面抗滑移、预紧及法兰刚度须另行验证。")
    paragraph("承压型对照按 M20 螺纹有效面积 245 mm²，抗剪及抗拉设计强度分别取 310、500 MPa。"
              f"板件承压按直径 20 mm、板厚 {_value(b['plate_thickness_mm'])} mm、"
              f"承压设计强度 {_value(b['bearing_strength_mpa'])} MPa 计算，拉剪并存时承压限值除以 1.2。", small=True)
    escalation = checks.get("multi_fidelity_escalation_summary")
    if escalation:
        title("SHELL181 加劲法兰撬力复核", 2)
        counts = escalation["status_counts"]
        paragraph(f"共 {escalation['total_groups']} 组。简化利用比未超限 {counts['NOT_REQUIRED']} 组，"
                  f"资料或布置不足以计算 {counts['NOT_EVALUATED']} 组，待子模型复核 {escalation['pending_count']} 组，"
                  f"复核通过 {escalation['resolved_count']} 组，复核后仍未通过 {escalation['still_failed_count']} 组。",
                  alert=not b["passed"])
        if escalation["escalated_count"]:
            labels = {"ESCALATE_TO_SHELL181_SUBMODEL": "待复核，未通过",
                      "RESOLVED_BY_SHELL181_SUBMODEL": "复核通过",
                      "STILL_FAIL_AFTER_SUBMODEL": "仍未通过"}
            flagged = [j for j in b.get("locations", [b]) if j["multi_fidelity_escalation"]["status"] in labels]
            paragraph("下表仅列简化计算超限的法兰。利用比取拉剪组合与板件承压的较大值。"
                      "复核仅替换撬力系数，孔距、螺栓规格和连接型式仍须合格。未提供有效记录时保留超限判定。",
                      small=True, together=True)
            table(("法兰", "简化系数", "简化利用比", "复核系数", "最终利用比", "结论"),
                  [(j["station_id"], _value(j["simplified_prying_factor"], 4),
                    _value(j["simplified_governing_util"], 4), _value(j.get("submodel_prying_factor"), 4),
                    _value(j["governing_util"], 4), labels[j["multi_fidelity_escalation"]["status"]])
                   for j in flagged], (23, 13, 16, 13, 16, 19))
            for status, label in labels.items():
                if counts[status]:
                    paragraph(f"{label}　{counts[status]} 组　{status}", small=True)
            if escalation["resolved_count"] or escalation["still_failed_count"]:
                paragraph("子模型编号与结果摘要来自提交的复核记录。本次仅校验记录字段并重算螺栓组合，"
                          "未运行求解器或读取外部结果文件。", small=True)
                for j in flagged:
                    if j["multi_fidelity_escalation"]["evidence_used"]:
                        paragraph(f"{j['station_id']}　子模型 {j['submodel_id']}", small=True, together=True)
                        paragraph(f"result_sha256　{j['submodel_result_sha256']}", small=True)
    title("C.3　GB 50661—2011 与 GB 50017—2017 角焊缝", 2)
    if "locations" in w:
        missing = sum(row["status"] == "INSUFFICIENT_DATA" for row in w["locations"])
        paragraph(f"共核查 {w['checked_count']} 处，未通过 {w['failed_count']} 处，其中资料不足 {missing} 处。"
                  f"下表列出控制位置 {w['station_id']} 的参数，分项记录见出厂校核回执。", small=True)
    paragraph("按表 5.4.2 和表 11.3.5 取最小焊脚尺寸。直接动载采用连续焊缝，焊脚不小于 5 mm。"
              "有效厚度 h_e = 0.7 h_f，每条计算长度扣除 2 h_f，组合应力取 √[(σ_f / β_f)² + τ_f²]。")
    table(("校核量", "计算值", "校核量", "计算值"),
          [("母材厚度（mm）", _value(w["base_thickness_mm"]), "最小焊脚 h_f,min（mm）", _value(w["min_fillet_mm"])),
           ("焊脚 h_f（mm）", _value(w["fillet_mm"]), "有效厚度 h_e（mm）", _value(w["effective_throat_mm"])),
           ("计算长度（mm）", _value(w["effective_length_mm"]), "正面增大系数 β_f", _value(w["beta_f"])),
           ("正应力（MPa）", _value(w.get("normal_stress_mpa")), "剪应力（MPa）", _value(w.get("shear_stress_mpa"))),
           ("拉剪组合利用比", _value(w["stress_util"]), "综合判定", verdict(w))], (32, 16, 36, 16))
    if w["status"] == "INSUFFICIENT_DATA":
        paragraph(f"焊接资料不全。按最小焊脚反算的有效厚度下限为 {_value(w['min_effective_throat_mm'])} mm。"
                  "须补齐焊脚、焊长、内力和焊材设计强度后方可判断拉剪组合是否通过。", alert=True)
    grade_label = {1: "一级", 2: "二级", 3: "三级"}
    grade = grade_label.get(w["quality_grade"], "待核")
    paragraph(f"无损检测等级要求　{w['ndt_standard']}。{w['ndt_requirement']}"
              f"本处要求不低于{grade_label[w['required_quality_grade_max']]}，申报等级为{grade}。本次未核验探伤报告。")
    title("C.4　轨道轮压与梁底吊杆 / 预埋件反力包络表", 2)
    paragraph(f"{h['standard']}。按 {h['case_count']} 个已提供的反力工况取包络。"
              f"每轨按 {h['hangers_per_rail']} 根吊杆承担竖向力，侧向风力按 {h['wind_resisting_hangers']} 根分担。"
              "未提供分配资料时，每个方向按单根承担全部对应荷载预筛。")
    table(("接口量", "包络值", "单位", "控制工况或说明"),
          [(label, _value(h[field]), "kN", h["controlling_cases"].get(key, detail)) for label, field, key, detail in (
              ("最大单轮轮压", "max_wheel_load_kn", "wheel", "由上游轮压或支座反力计算"),
              ("单轨多轮竖向合力", "max_multi_wheel_load_kn", "multi_wheel", "同工况两座求和"),
              ("最大上拔分力", "max_uplift_kn", "uplift", "未出现负反力" if h["max_uplift_kn"] == 0 else "负反力取绝对值"),
              ("驻车风侧向分力", "max_park_lateral_kn", "park_wind", "驻车风荷载合力"),
              ("单杆最大拉拔力", "max_hanger_tension_kn", "tension", "竖向包络控制"),
              ("单杆最大剪力", "max_hanger_shear_kn", "shear", "按侧向分配"),
              ("所需抗拔承载力", "required_pullout_capacity_kn", "min_capacity", "按最低安全系数反算"),
              ("提供的抗拔承载力", "pullout_capacity_kn", "capacity", "须由桥梁设计院确认"))]
          + [("抗拔安全系数", _value(h["pullout_safety_factor"]), "—",
              f"≥ {h['required_safety_factor']:.1f}，{verdict(h)}")], (29, 16, 12, 43))
    if h.get("rail_envelopes"):
        title("各轨支点反力与吊杆需求", 2)
        table(("轨号", "横坐标（mm）", "单轮", "多轮合力", "上拔", "单杆拉力", "多轮控制工况"),
              [(r["rail_index"], _value(r["rail_x_mm"]), _value(r["max_wheel_load_kn"]),
                _value(r["max_multi_wheel_load_kn"]), _value(r["max_uplift_kn"]),
                _value(r["max_hanger_tension_kn"]), r["vertical_case"] or "—") for r in h["rail_envelopes"]],
              (8, 17, 10, 14, 10, 14, 27))
        paragraph("横坐标采用模型基准，力的单位为 kN。多轮合力由同一工况下的两座反力相加，各列峰值不一定同时发生。",
                  small=True)
    paragraph("按 JT/T 1430—2022 附录 B B.3.1 复核驻车风。支座换算单轮力采用每座 4 轮和 1.15 不均匀系数。"
              f"单轮上限 {_value(h['wheel_load_limit_kn'])} kN。抗拔安全系数为单杆抗拔承载力与拉拔力之比。")
    if h["effective_wind_area_m2"] is not None:
        paragraph(f"驻车风压 {_value(h['park_wind_pa'])} Pa，计入阻力系数的迎风面积 "
                  f"{_value(h['effective_wind_area_m2'])} m²。侧向风力与模型反力记录取较大值。", small=True)
    if h.get("vertical_wind_reanalysis_required"):
        paragraph(f"原模型驻车风压为 {_value(h['modeled_park_wind_pa'])} Pa。加严风压仅用于侧向力预估，"
                  "各支点竖向反力和抗倾覆须按新风压重新分析。", alert=True, small=True)
    paragraph("桥梁设计院须复核吊杆间距、轨道连续性、群锚效应、混凝土边距及抗拔与抗剪组合。"
              "表中所需抗拔承载力用于接口提资，不能替代预埋件承载力证明。")


    title("附录 D　车间制造、防腐涂装与公差工艺要求")
    env = contract["request"]["corrosion_env"]
    dft = contract["governing_limits"].get("coating_dft_um", {}).get("governing_value")
    environment = {"inland": "内陆", "coastal": "沿海", "industrial": "工业"}.get(env, env)
    if contract["request"].get("iso_class"):
        environment += f"（ISO 12944 {contract['request']['iso_class']}）"
    paragraph(f"本次按{environment}环境审查，干膜厚度控制值为 {_value(dft)} μm。"
              "以下厚度为阶段 0 项目筛查值。应按实际腐蚀等级、设计耐久年限和涂层配套复核。")
    table(("工序", "依据", "车间检查与记录"),
          [("分段与下料", "GB 1589—2016", "逐段核对外廓、运输车辆及限界。核对料号、数量、切角和材料质保书。"),
           ("防腐涂装", "JT/T 722—2023", "干膜厚度按内陆 240 μm、沿海 320 μm、工业 280 μm 筛查。记录表面处理和分层测厚。"),
           ("机加工未注公差", "GB/T 1804—2000 m/K", "线性尺寸取 m 级。几何公差 K 级按 GB/T 1184 另核，图样单独标注优先。"),
           ("焊接一般公差", "GB/T 19804—2005 B/F", "长度与角度取 B 级，直线度、平面度及平行度取 F 级。焊后复测。"),
           ("电气与联锁", "GB/T 5226.1—2019 / GB/T 4208—2017", "控制柜及按钮盒至少 IP54，电机至少 IP65。核验各站急停和测风联锁。")],
          (21, 31, 48))
    title("四大机械安全机构配置表", 2)
    modules = pack.get("safety_modules_summary", {})
    paragraph("制造下料包状态 " + pack["status"] + "。" + pack.get("reason", "数量及质量来自制造包清单，须核对实物和动作试验。"))
    if pack["status"] == "INCLUDED":
        paragraph(f"下料表 {_value(pack.get('cut_rows'))} 行，外购清单 {_value(pack.get('purchased_rows'))} 行，"
                  f"板件 DXF 共 {len(pack['plates_fab_dxf_files'])} 张。制造包原始校核状态 "
                  f"{pack.get('normative_status', '未声明')}。", small=True)
        paragraph("pack_sha256　" + pack["pack_sha256"], small=True)
    module_rows = []
    for key, label, clause, check in (
        ("anti_derail_hooks", "防脱轨钩板", "6.1.4", "核对包络、间隙与防脱功能"),
        ("wind_lock_clamps", "防风锁轨夹", "6.1.3", "驻车夹紧、解锁及防风联锁"),
        ("drive_motor_mounts", "驱动电机座", "6.1.2", "独立制动及电机防护"),
        ("end_buffers_and_limits", "端部缓冲与限位", "6.3、6.4", "机械止挡、电气限位及急停")):
        data = modules.get(key, {})
        module_rows.append((label, data.get("clause", "JT/T 1430—2022 " + clause),
                            _value(data.get("count")), _value(data.get("mass_kg")), check))
    table(("机构", "依据", "数量", "质量（kg）", "复核要点"), module_rows, (21, 29, 10, 14, 26))

    title("附录 E　法定注册结构/机械工程师签审栏", new_page=True)
    paragraph("engineering_release: false　本文件为研究验证稿，投产前须经注册工程师正式签审与型式试验。",
              alert=True, together=True)
    paragraph(f"方案编号　{bundle.design_id}　　规范仲裁 {contract['status']}　　出厂校核{summary}。", small=True)
    title("签审前复核清单", 2)
    capacity = h["required_pullout_capacity_kn"]
    anchor = ("补齐支点反力与单杆拉拔力。" if capacity is None else
              f"按单杆抗拔需求 {_value(capacity)} kN 核对承载力及群锚计算。")
    table(("复核对象", "本版记录", "签审前所需证据"), [
        ("条款与豁免", f"拦截 {len(contract['conflicts'])} 项，待签 {len(contract['waivers'])} 项",
         "复核适用版本、项目加严值和例外处理记录。"),
        ("实模与申报值", f"不符 {len(exceeded)} 项，待核 {len(pending)} 项", "按附录 B 补齐实测数据及整改记录。"),
        ("动载与静载", f"动载{verdict(d)}，静载{verdict(s)}", "核对试验记录、持荷时间和卸载前后挠度差。"),
        ("螺栓连接", verdict(b), "核对接触面抗滑移试验、预拉力与终拧记录。"),
        ("焊接与探伤", verdict(w), "核对焊接工艺评定、焊脚实测和无损检测报告。"),
        ("吊杆与预埋件", verdict(h), anchor),
        ("制造与防护", "已附制造包" if pack["status"] == "INCLUDED" else "待提供制造包",
         "核对下料、外购、涂层厚度及四项安全机构动作试验。")], (22, 30, 48))
    paragraph("签字前请用独立留存的清单哈希复核交付包，并填写姓名、专业、注册章号和日期。", together=True)
    table(("职责", "姓名及签字", "注册专业与注册章号", "日期"),
          [(role, "", "", "") for role in ("设计", "校核", "审核", "审定")], (14, 30, 34, 22), signature=True)
    paragraph("未完成的复核项和豁免申请须逐项处理。签名及盖章由责任人填写。")
    return tables


def generate_calculation_book(
    bundle: DeliveryInputBundle,
    bom_summary: BomCostCarbonSummary,
    out_dir: str | Path,
    *,
    norm_contract=None,
    factory_checks=None,
    manufacturing_pack=None,
) -> CalculationBookArtifact:
    """Generate both Markdown (``.md``) and valid Word-openable OOXML (``.docx``) calculation books."""
    enforce_non_release(bundle.engineering_release, "generate_calculation_book.bundle")
    enforce_non_release(bom_summary.engineering_release, "generate_calculation_book.bom_summary")
    require(bundle.design_id == bom_summary.design_id, "bundle and bom_summary design_id mismatch")
    require(
        bundle.provenance_sha256 == bom_summary.provenance_sha256,
        "bundle and bom_summary provenance_sha256 mismatch",
    )

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    stem = safe_file_stem(bundle.design_id)

    md_parts: list[str] = []
    docx_body: list[str] = []
    section_titles: list[str] = []
    table_count = 0

    def add_heading1(title: str) -> None:
        section_titles.append(title)
        md_parts.append(f"## {title}\n")
        docx_body.append(_w_paragraph(title, style="Heading1"))

    def add_heading2(title: str) -> None:
        md_parts.append(f"### {title}\n")
        docx_body.append(_w_paragraph(title, style="Heading2"))

    def add_para(text: str, *, bold: bool = False, alert: bool = False) -> None:
        if alert:
            md_parts.append(f"> **{text}**\n")
            docx_body.append(
                _w_paragraph(text, bold=True, color_hex="991B1B", size_half_pt=20, shade_hex="FEF2F2")
            )
        else:
            md_parts.append(f"{'**' + text + '**' if bold else text}\n")
            docx_body.append(_w_paragraph(text, bold=bold))

    def add_table(headers: Sequence[str], rows: Sequence[Sequence[Any]], *, compact=False) -> None:
        nonlocal table_count
        table_count += 1
        md_parts.append(_md_table(headers, rows) + "\n")
        docx_body.append(_w_table(headers, rows, compact=compact))

    # Document title & mandatory non-release banner
    md_parts.append(f"# {CALC_BOOK_TITLE}\n")
    docx_body.append(_w_paragraph(CALC_BOOK_TITLE, style="Title"))
    add_para(f"{NON_RELEASE_BANNER_ZH} | {NON_RELEASE_BANNER_EN}", alert=True)
    add_para(
        f"方案标识：{bundle.design_id} | 目标桥梁：{bundle.bridge_name}（{bundle.section_kind}） | "
        f"中立通用行业基准（vendor_neutral: true） | engineering_release: false",
        bold=True,
    )

    # ------------------------------------------------------------------
    # Chapter 1: Design Input & ODD Boundary
    # ------------------------------------------------------------------
    add_heading1("第 1 章 设计输入与运行设计域（ODD）边界")
    odd = bundle.odd_summary
    add_table(
        ("参数项", "数值 / 约束", "单位 / 说明"),
        (
            ("设计方案编号 (design_id)", bundle.design_id, "唯一不可变标识"),
            ("目标桥梁 / 截面形式", f"{bundle.bridge_name} / {bundle.section_kind}", "通用中立工程截面"),
            ("检查车横向总跨径 (span_mm)", _fmt_num(bundle.span_mm, 1), f"mm（ODD 范围 {odd.get('span_range_m', [15.0, 50.0])} m）"),
            ("轨道轨距 (rail_gauge_mm)", _fmt_num(bundle.rail_gauge_mm, 1), f"mm（轨道数：{len(bundle.rail_positions_mm)}）"),
            ("轨道坐标 (rail_positions_mm)", ", ".join(f"{r:.0f}" for r in bundle.rail_positions_mm), "mm"),
            ("走道净空高度 (clear_headroom_mm)", _fmt_num(bundle.clear_headroom_mm, 1), "mm（人体通行包络）"),
            ("桥梁梁底宽 / 梁高", f"{bundle.bridge_bottom_width_mm:.0f} / {bundle.bridge_height_mm:.0f}", "mm"),
            ("作业活载 / 额定承载", f"{bundle.operating_load_kn:.2f} / {bundle.rated_capacity_kn:.2f}", "kN"),
            ("作业风压 / 停机风压", f"{bundle.wind_work_pa:.0f} / {bundle.wind_park_pa:.0f}", "Pa"),
            ("桥面纵坡 (slope_pct)", _fmt_num(bundle.slope_pct, 2), "%"),
            ("登车口接口锁定 (interface_lock)", str(bundle.interface_lock), "强制锁定安全包络"),
            ("车辆运行设计域 (ODD Family)", str(odd.get("vehicle_family", "single_layer_non_telescopic_rail_vehicle")), "非伸缩单层轨道检查车"),
            ("工程放行状态 (engineering_release)", "false", "研究验证稿，严禁直接用于施工放行"),
        ),
    )

    # ------------------------------------------------------------------
    # Chapter 2: Topology & Material Zoning
    # ------------------------------------------------------------------
    add_heading1("第 2 章 结构拓扑构型与多材料分区方案")
    add_table(
        ("拓扑维度", "构型选择", "工程说明"),
        (
            ("主桁梁高构型 (framing_mode)", bundle.framing_mode, "根部加腋 / 鱼腹 / 等高构型"),
            ("腹杆拓扑体系 (web_topology)", bundle.web_topology, "主桁抗剪与宽频刚度调控"),
            ("门架空间斜撑 (portal_stays)", bundle.portal_stays, "横向/纵向/空间抗扭支撑"),
            ("结构杆件总数", str(len(bundle.members)), "3D 空间梁板实体映射"),
            ("异种金属绝缘节点数", str(len(bundle.insulated_joints)), "G10 绝缘垫板防电偶腐蚀"),
        ),
    )

    zone_member_counts: dict[str, int] = defaultdict(int)
    for mem in bundle.members:
        zone_member_counts[mem.zone] += mem.quantity
    zone_rows = [
        (zone, grade, str(zone_member_counts.get(zone, 0)))
        for zone, grade in sorted(bundle.material_zones.items())
    ]
    add_heading2("2.1 多材料分区表")
    add_table(("结构分区 (Zone)", "牌号 (Material Grade)", "统计杆件数"), zone_rows)

    # ------------------------------------------------------------------
    # Chapter 3: The caller supplies the actual matrix; absent data have no verdict.
    # ------------------------------------------------------------------
    phy = bundle.physics_216_summary
    count, passed = phy.get("total_cases"), phy.get("passed_cases")
    bb_band = phy.get("broadband_band_hz", [1.35, 3.30])
    bb_lim = phy.get("broadband_limit", 6.0)
    band_label = f"{bb_band[0]:.2f}–{bb_band[1]:.2f} Hz"
    buckling_limit = phy.get("buckling_lambda_min", 2.2)
    matrix_known = type(count) is int and count > 0
    coverage_known = matrix_known and type(passed) is int and 0 <= passed <= count
    coverage = ("PASS" if passed == count else "FAIL") if coverage_known else "待核"
    prefix = f"{count} 工况" if matrix_known else "工况数待核　"
    add_heading1(f"第 3 章 {prefix}静力、一致刚度屈曲与 {band_label} 宽频动力汇总")
    utilization = figures.ratios(phy)

    def verdict(index):
        ratio = utilization[index][1]
        if ratio is None:
            return "待核"
        return "PASS" if ratio <= 1.0 else "FAIL"

    def flag(value):
        return "PASS" if value is True else "FAIL" if value is False else "待核"

    add_table(
        ("校核指标", "计算结果", "安全限值", "判定"),
        (
            ("全工况覆盖数", f"{passed} / {count}" if coverage_known else "待核", "所有组合通过", coverage),
            ("最大等效应力 (MPa)", _fmt_num(phy.get("max_stress_mpa")),
             f"<= {_fmt_num(phy.get('allowable_stress_mpa'), 1)} MPa", verdict(0)),
            ("活载挠度比 (L/delta ratio)", _fmt_num(phy.get("max_live_deflection_ratio"), 3), "<= 1.000", verdict(1)),
            ("一致几何刚度屈曲系数 lambda_cr", _fmt_num(phy.get("min_buckling_lambda_cr"), 3),
             f">= {_fmt_num(buckling_limit, 3)} ({phy.get('buckling_method', 'consistent_Kg')})", verdict(2)),
            ("最大轮压 (kN)", _fmt_num(phy.get("max_wheel_load_kn")),
             f"<= {_fmt_num(phy.get('wheel_load_limit_kn'), 1)} kN", verdict(3)),
            ("一阶自振频率 f1 (Hz)", _fmt_num(phy.get("first_natural_freq_hz"), 3), f"宽频扫描带 {band_label}", "INFO"),
            (f"2% 阻尼宽频纵向峰值 bb_Z ({band_label})", _fmt_num(phy.get("broadband_z_acc_2pct"), 3),
             f"<= {_fmt_num(bb_lim)}", verdict(4)),
            (f"2% 阻尼宽频竖向峰值 bb_Y ({band_label})", _fmt_num(phy.get("broadband_y_acc_2pct"), 3),
             f"<= {_fmt_num(bb_lim)}", verdict(5)),
            ("几何防干涉审计 (Zero-Clash)", str(phy.get("zero_clash_verified", "待核")),
             "True (0.0 mm^3 干涉)", flag(phy.get("zero_clash_verified"))),
        ),
    )

    add_heading2("3.1 1% 低阻尼敏感性专项披露（1% Damping Disclosure）")
    bb_z_1 = phy.get("broadband_z_acc_1pct")
    bb_y_1 = phy.get("broadband_y_acc_1pct")
    bb_z_2 = phy.get("broadband_z_acc_2pct")
    bb_y_2 = phy.get("broadband_y_acc_2pct")
    bb_z_3 = phy.get("broadband_z_acc_3pct")
    bb_y_3 = phy.get("broadband_y_acc_3pct")
    disclosure_txt = str(
        phy.get(
            "damping_1pct_disclosure",
            "按 1.0% 低阻尼比同步开展 1.35–3.30 Hz 宽频扫频披露：全焊接钢结构在低阻尼下共振放大倍数显著升高，"
            "须同时审查 1.0% 极保守阻尼与 2.0% 名义阻尼响应，禁止仅以高阻尼结果遮蔽共振风险。",
        )
    )
    add_para(f"[1% 低阻尼专项披露] {disclosure_txt}", alert=True)
    add_table(
        ("阻尼比 (Damping Ratio)", "宽频带 (Hz)", "纵向峰值 bb_Z", "竖向峰值 bb_Y", "相对限值备注"),
        (
            ("1.0%（极低阻尼披露）", f"{bb_band[0]}–{bb_band[1]}", _fmt_num(bb_z_1, 3), _fmt_num(bb_y_1, 3), "必须如实披露，不得隐藏"),
            ("2.0%（名义校核基准）", f"{bb_band[0]}–{bb_band[1]}", _fmt_num(bb_z_2, 3), _fmt_num(bb_y_2, 3), f"限值 <= {_fmt_num(bb_lim, 2)}"),
            ("3.0%（高阻尼参考）", f"{bb_band[0]}–{bb_band[1]}", _fmt_num(bb_z_3, 3), _fmt_num(bb_y_3, 3), "仅作敏感性参考"),
        ),
    )

    # ------------------------------------------------------------------
    media = _figures_and_checks(bundle, docx_body, md_parts)

    # Chapter 4: Distinguish deterministic load corners from independent OOS trials.
    # ------------------------------------------------------------------
    uq = bundle.uq_100_summary
    samples, survived = uq.get("sample_count"), uq.get("survival_count")
    if uq.get("status") == "NOT_RUN" or type(samples) is not int or samples <= 0:
        add_heading1("第 4 章 不确定性评估（未运行或无有效样本）")
        add_para(uq.get("reason") or "未提供有效的 UQ 摘要。交付时可设置 run_uq=true 计算风压与活载角点。", alert=True)
    else:
        is_corner = uq.get("method") == "wind_live_corners"
        protocol = uq.get("oos_protocol", "扰动方案待核")
        fraction = "待核"
        if type(survived) is int and 0 <= survived <= samples:
            fraction = f"{survived} / {samples} ({survived / samples:.1%})"
        if is_corner:
            add_heading1(f"第 4 章 {samples} 组风压与活载角点评估")
            add_para(protocol)
            if warning := _corner_alert(uq):
                add_para(warning, alert=True)
            add_table(
                ("角点评估项", "统计结果", "说明"),
                (
                    ("通过组合数 / 组合总数", fraction, "不能据此估计可靠度"),
                    ("最不利应力 (MPa)", _fmt_num(uq.get("worst_stress_mpa")), "荷载组合包络"),
                    ("最大挠度限值比", _fmt_num(uq.get("worst_deflection_ratio"), 3), "活载控制值"),
                    ("最小单座 / 单轨反力 (kN)",
                     f"{_fmt_num(uq.get('min_seat_kn'))} / {_fmt_num(uq.get('min_rail_kn'))}", "分别取最小值"),
                    ("最小 Ritz 屈曲系数", _fmt_num(uq.get("min_ritz_lambda"), 3), "仅作筛选，未重算全自由度屈曲"),
                ),
            )
        else:
            add_heading1(f"第 4 章 {samples} 点样本外不确定性量化（OOS UQ）存活率评估")
            add_table(
                ("UQ 评估项", "统计结果", "说明"),
                (
                    ("样本外抽样点数 (OOS Samples)", str(samples), str(protocol)),
                    ("通过样本数 / 存活率", fraction, "按提供的样本计数统计"),
                    ("95 分位 / 最不利应力 (MPa)",
                     f"{_fmt_num(uq.get('q95_stress_mpa'))} / {_fmt_num(uq.get('worst_stress_mpa'))}", "样本应力包络"),
                    ("95 分位 / 最不利宽频 bb_Z",
                     f"{_fmt_num(uq.get('q95_broadband_z_acc'), 3)} / {_fmt_num(uq.get('worst_broadband_z_acc'), 3)}",
                     f"{band_label} 宽频鲁棒性"),
                    ("最不利宽频 bb_Y", _fmt_num(uq.get("worst_broadband_y_acc"), 3), "竖向激励最不利值"),
                    ("最不利一致屈曲系数 lambda_cr", _fmt_num(uq.get("worst_lambda_cr"), 3), "保守下界"),
                    ("不确定性扰动源", ", ".join(str(x) for x in uq.get("perturbation_sources", ())) or "待核", "样本外扰动"),
                ),
            )

    # ------------------------------------------------------------------

    # Chapter 5: DFM 12.5 m Segmentation & Weld / Insulation Audit
    # ------------------------------------------------------------------
    add_heading1("第 5 章 DFM 12.5 m 公路分段、焊缝可达性与绝缘接头审计")
    dfm = bundle.dfm_audit
    max_seg_actual = max(bundle.segment_lengths_mm)
    min_weld_angle = extract_dfm_weld_angle_deg(dfm)
    weld_angle_limit = float(dfm.get("weld_angle_limit_deg", 30.0))
    weld_angle_pass = min_weld_angle is not None and min_weld_angle >= weld_angle_limit
    if "all_insulated_joints_verified" in dfm:
        all_insulated_verified = bool(dfm["all_insulated_joints_verified"])
    elif isinstance(dfm.get("insulated_joint_checks"), Sequence) and not isinstance(
        dfm.get("insulated_joint_checks"), (str, bytes)
    ):
        raw_checks = dfm["insulated_joint_checks"]
        all_insulated_verified = all(
            bool(c.get("insulated", False)) for c in raw_checks if isinstance(c, dict) or hasattr(c, "get")
        )
    else:
        all_insulated_verified = all(j.insulated_verified for j in bundle.insulated_joints)
    add_table(
        ("DFM 审计项", "实测值", "规范门限", "审计结果"),
        (
            ("公路运输分段数 / 最大段长", f"{len(bundle.segment_lengths_mm)} 段 / {max_seg_actual:.1f} mm", f"<= {MAX_HIGHWAY_SEGMENT_MM:.1f} mm (12.5 m)", "PASS" if max_seg_actual <= MAX_HIGHWAY_SEGMENT_MM + 1e-6 else "FAIL"),
            ("最小焊缝可达夹角 (deg)", _fmt_num(min_weld_angle, 2), f">= {_fmt_num(weld_angle_limit, 1)} deg", "PASS" if weld_angle_pass else "FAIL"),
            ("相邻主杆最大壁厚比", _fmt_num(dfm.get("max_wall_thickness_ratio"), 3), f"<= {_fmt_num(dfm.get('wall_thickness_ratio_limit', 2.5), 2)}", "PASS" if float(dfm.get("max_wall_thickness_ratio", 99.0)) <= float(dfm.get("wall_thickness_ratio_limit", 2.5)) else "FAIL"),
            ("异种金属 G10 绝缘节点审计", f"{len(bundle.insulated_joints)} 处（全部校验={all_insulated_verified}）", "4mm G10 + 8mm 过渡板 + 绝缘套筒", "PASS" if all_insulated_verified else "FAIL"),
            ("拼接法兰柔度折减校核", str(dfm.get("splice_compliance_checked", "待核")), "计入真实拼接刚度折减与附重", flag(dfm.get("splice_compliance_checked"))),
            ("DFM 综合结论", str(dfm.get("passed", "待核")), "全部满足可制造可运输门限", flag(dfm.get("passed"))),
        ),
    )

    if bundle.splice_stations:
        add_heading2("5.1 公路运输拼接站位与分段清单")
        add_table(
            ("拼接站位", "横向坐标 X (mm)", "左段长 (mm)", "右段长 (mm)", "弯矩比 M/Mmax", "螺栓规格"),
            [
                (
                    sp.station_id,
                    f"{sp.x_mm:.1f}",
                    f"{sp.segment_left_mm:.1f}",
                    f"{sp.segment_right_mm:.1f}",
                    f"{sp.moment_ratio_vs_peak:.3f}",
                    f"{sp.flange_count}x{sp.bolts_per_flange} {sp.bolt_grade} {sp.bolt_spec}",
                )
                for sp in sorted(bundle.splice_stations, key=lambda s: s.x_mm)
            ],
        )

    if bundle.insulated_joints:
        add_heading2("5.2 异种金属 G10 绝缘接头清单")
        add_table(
            ("节点编号", "坐标 (X, Y, Z) mm", "材料配对", "G10 垫板 (mm)", "过渡板 (mm)", "工艺说明"),
            [
                (
                    jt.joint_id,
                    f"({jt.x_mm:.0f}, {jt.y_mm:.0f}, {jt.z_mm:.0f})",
                    f"{jt.material_a} / {jt.material_b}",
                    "x".join(f"{v:g}" for v in jt.g10_pad_mm),
                    "x".join(f"{v:g}" for v in jt.adapter_plate_mm),
                    jt.shop_callout,
                )
                for jt in bundle.insulated_joints
            ],
        )

    # ------------------------------------------------------------------
    # Chapter 6: Optional Local Shell Hotspot / Goodman Screening
    # ------------------------------------------------------------------
    add_heading1("第 6 章 局部壳单元热点应力与 Goodman 疲劳筛选（可选子模型）")
    includes_submodel = bundle.local_submodel_summary is not None
    if includes_submodel and bundle.local_submodel_summary is not None:
        sub_metrics = extract_submodel_metrics(bundle.local_submodel_summary) or {}
        add_para(str(sub_metrics.get("screening_notice", SUBMODEL_SCREENING_NOTICE)), alert=True)
        add_table(
            ("子模型指标", "筛选结果", "备注"),
            (
                ("目标关键节点 (joint_kind)", str(sub_metrics.get("joint_kind", "haunched_fishbelly_root_portal")), "SHELL181 局部精细子模型"),
                ("焊趾热点应力 (MPa)", _fmt_num(sub_metrics.get("hotspot_stress_mpa"), 2), "外推热点应力参考值"),
                ("交变应力幅 / 平均应力 (MPa)", f"{_fmt_num(sub_metrics.get('alternating_stress_mpa'), 2)} / {_fmt_num(sub_metrics.get('mean_stress_mpa'), 2)}", "筛选工况应力幅"),
                ("Goodman 安全系数", _fmt_num(sub_metrics.get("goodman_safety_factor"), 3), "仅作筛选指标，非认证疲劳寿命"),
                ("筛选声明", "reference_screening_only (non-certified)", "禁止替代正式试验 S-N 认证"),
            ),
        )
    else:
        add_para(
            "本设计输入包未附带可选局部 SHELL181 热点/Goodman 筛选子模型数据"
            "（Optional local SHELL181 submodel screening not attached in this bundle）。"
        )

    # ------------------------------------------------------------------
    # Chapter 7: BOM, Cost & Reference Carbon Summary
    # ------------------------------------------------------------------
    add_heading1("第 7 章 物料清单（BOM）、估算造价与隐含碳排放筛选汇总")
    add_para(bom_summary.carbon_methodology_notice, alert=True)
    add_table(
        ("汇总项", "数值", "单位 / 说明"),
        (
            ("BOM 明细项数", str(bom_summary.total_line_count), "含主结构杆件、拼接法兰螺栓、G10 绝缘件"),
            ("主结构杆件质量", _fmt_num(bom_summary.total_member_mass_kg, 2), "kg"),
            ("12.5 m 拼接法兰及高强螺栓质量", _fmt_num(bom_summary.total_splice_hardware_mass_kg, 2), "kg"),
            ("G10 绝缘组件质量", _fmt_num(bom_summary.total_insulation_joint_mass_kg, 2), "kg"),
            ("总质量 (Total Mass)", _fmt_num(bom_summary.total_mass_kg, 2), "kg"),
            ("估算材料费", _fmt_num(bom_summary.material_cost_cny, 2), "CNY（行业公开参考单价）"),
            ("估算制造加工费", _fmt_num(bom_summary.fabrication_cost_cny, 2), "CNY（含制孔/探伤参考系数）"),
            ("估算分段公路运输费", _fmt_num(bom_summary.transport_cost_cny, 2), f"CNY（{bom_summary.transport_segment_count} 段，最大 {bom_summary.max_segment_length_mm:.0f} mm）"),
            ("总估算造价", _fmt_num(bom_summary.total_estimated_cost_cny, 2), "CNY（参考估算，非厂商报价）"),
            ("总隐含碳排放（筛选值）", _fmt_num(bom_summary.total_embodied_carbon_kgco2e, 2), "kgCO2e（参考筛选因子，非认证 EPD）"),
        ),
    )

    add_heading2("7.1 分材料质量与隐含碳汇总")
    mat_rows = [
        (
            mat,
            _fmt_num(mass, 2),
            _fmt_num(bom_summary.carbon_by_material_kgco2e.get(mat, 0.0), 2),
            "reference_screening_factor_not_certified_EPD",
        )
        for mat, mass in sorted(bom_summary.mass_by_material_kg.items())
    ]
    add_table(("材料牌号", "总质量 (kg)", "隐含碳筛选值 (kgCO2e)", "因子性质声明"), mat_rows)

    # ------------------------------------------------------------------
    # Chapter 8: Full Cryptographic Provenance & Non-Release Declaration
    # ------------------------------------------------------------------
    add_heading1("第 8 章 密码学溯源锚点与非工程放行声明")
    add_table(
        ("溯源字段", "规范值 / SHA-256 摘要"),
        (
            ("design_id", bundle.design_id),
            ("structural_graph_sha256", bundle.structural_graph_sha256),
            ("geometry_sha256", bundle.geometry_sha256),
            ("physics_sha256", bundle.physics_sha256),
            ("evidence_sha256", bundle.evidence_sha256),
            ("provenance_sha256", bundle.provenance_sha256),
            ("bom_csv_sha256", bom_summary.csv_sha256),
            ("bom_json_sha256", bom_summary.json_sha256),
            ("vendor_neutral", "true"),
            ("engineering_release", "false"),
        ),
        compact=True,
    )

    table_count += append_review(bundle, docx_body, md_parts, norm_contract=norm_contract,
                                 factory_checks=factory_checks, manufacturing_pack=manufacturing_pack)
    footer_md = (
        "---\n"
        f"**Cryptographic Provenance Footer** | `design_id`: `{bundle.design_id}` | "
        f"`structural_graph_sha256`: `{bundle.structural_graph_sha256}` | "
        f"`physics_sha256`: `{bundle.physics_sha256}` | "
        f"`geometry_sha256`: `{bundle.geometry_sha256}` | "
        f"`evidence_sha256`: `{bundle.evidence_sha256}` | "
        "`engineering_release: false` | `vendor_neutral: true`\n"
    )
    md_parts.append(footer_md)

    # Write Markdown file
    md_text = "\n".join(md_parts)
    require(not find_vendor_markers(md_text), "non-neutral Markdown content")
    md_path = out_path / f"{stem}_calc_book.md"
    md_path.write_text(md_text, encoding="utf-8")
    md_sha = sha256_file(md_path)

    # Assemble word/document.xml with A4 section properties + header/footer references
    sect_pr = (
        "<w:sectPr>"
        '<w:headerReference w:type="default" r:id="rId2"/>'
        '<w:headerReference w:type="even" r:id="rId2"/>'
        '<w:footerReference w:type="default" r:id="rId3"/>'
        '<w:footerReference w:type="even" r:id="rId3"/>'
        '<w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1260" w:bottom="1440" w:left="1260" w:header="720" w:footer="720" w:gutter="0"/>'
        "</w:sectPr>"
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}">'
        "<w:body>"
        + "".join(docx_body)
        + sect_pr
        + "</w:body></w:document>"
    )

    xml_parts = {
        **media,
        "[Content_Types].xml": _build_content_types_xml(),
        "_rels/.rels": _build_root_rels_xml(),
        "docProps/core.xml": _build_core_props_xml(bundle),
        "word/_rels/document.xml.rels": _build_document_rels_xml(),
        "word/styles.xml": _build_styles_xml(),
        "word/header1.xml": _build_header_xml(bundle),
        "word/footer1.xml": _build_footer_xml(bundle),
        "word/document.xml": document_xml,
    }
    docx_path = out_path / f"{stem}_calc_book.docx"
    docx_parts = _write_deterministic_docx(docx_path, xml_parts)
    docx_sha = sha256_file(docx_path)

    return CalculationBookArtifact(
        design_id=bundle.design_id,
        structural_graph_sha256=bundle.structural_graph_sha256,
        geometry_sha256=bundle.geometry_sha256,
        physics_sha256=bundle.physics_sha256,
        evidence_sha256=bundle.evidence_sha256,
        provenance_sha256=bundle.provenance_sha256,
        title=CALC_BOOK_TITLE,
        sections=tuple(section_titles),
        includes_local_submodel=includes_submodel,
        includes_damping_1pct_disclosure=True,
        markdown_path=str(md_path),
        docx_path=str(docx_path),
        markdown_sha256=md_sha,
        docx_sha256=docx_sha,
        docx_parts=docx_parts,
        table_count=table_count,
        vendor_neutral=True,
        engineering_release=False,
    )
