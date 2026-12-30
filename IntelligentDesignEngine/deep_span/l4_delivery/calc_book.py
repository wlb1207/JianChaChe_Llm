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
    extract_dfm_weld_angle_deg,
    extract_submodel_metrics,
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
    compact: bool = False,
) -> str:
    ppr_parts: list[str] = []
    if style:
        ppr_parts.append(f'<w:pStyle w:val="{_xml_clean(style)}"/>')
    if keep_next:
        ppr_parts.append("<w:keepNext/>")
    if shade_hex:
        ppr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{_xml_clean(shade_hex)}"/>')
    if compact:
        ppr_parts.append('<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>')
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


def _w_table(headers: Sequence[str], rows: Sequence[Sequence[Any]], *, compact=False) -> str:
    col_count = max(1, len(headers))
    col_width_twips = int(9000 / col_count)
    grid_cols = "".join(f'<w:gridCol w:w="{col_width_twips}"/>' for _ in range(col_count))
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
        "</w:tblPr>"
    )

    def _cell(val: Any, *, header: bool = False) -> str:
        shade = "1E293B" if header else "FFFFFF"
        color = "FFFFFF" if header else "0F172A"
        tc_pr = (
            "<w:tcPr>"
            f'<w:tcW w:w="{col_width_twips}" w:type="dxa"/>'
            f'<w:shd w:val="clear" w:color="auto" w:fill="{shade}"/>'
            "<w:tcMar>"
            '<w:top w:w="60" w:type="dxa"/><w:bottom w:w="60" w:type="dxa"/>'
            '<w:left w:w="90" w:type="dxa"/><w:right w:w="90" w:type="dxa"/>'
            "</w:tcMar>"
            "</w:tcPr>"
        )
        para = _w_paragraph(str(val), bold=header, color_hex=color, size_half_pt=18, keep_next=header,
                            compact=compact)
        return f"<w:tc>{tc_pr}{para}</w:tc>"

    tr_xml: list[str] = [
        "<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>"
        + "".join(_cell(h, header=True) for h in headers)
        + "</w:tr>"
    ]
    for row in rows:
        padded = list(row) + [""] * max(0, col_count - len(row))
        tr_xml.append("<w:tr><w:trPr><w:cantSplit/></w:trPr>" +
                      "".join(_cell(v, header=False) for v in padded[:col_count]) + "</w:tr>")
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


def generate_calculation_book(
    bundle: DeliveryInputBundle,
    bom_summary: BomCostCarbonSummary,
    out_dir: str | Path,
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
