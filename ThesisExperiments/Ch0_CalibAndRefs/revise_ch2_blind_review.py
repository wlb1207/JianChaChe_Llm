# -*- coding: utf-8 -*-
"""
Chapter 2 Blind-Review Overhaul Script (v2 — Full Codex + Cross-Chapter Ch2<->Ch3 Alignment).
Fixes every single verified formula error, stiffness/deflection/compensation ambiguity,
over-claimed interference/template scope, and Ch2<->Ch3 data/domain gap while adding:
  - Table 2-10: Research Scope - Implementation Status - Verification Evidence Matrix
  - Table 2-11: Real Measured End-to-End Parameter Change Walkthrough (C1 & C4)
  - Updated Fig 2-10 (SVG + 600 DPI PNG + embedded in docx)
  - Full backup before editing + Word COM TOC update + PDF export & contact sheets.
"""
import os
import re
import shutil
import subprocess
import zipfile
from lxml import etree
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls
import win32com.client as win32
import fitz
from PIL import Image, ImageDraw

CH2_DIR = r"E:\毕业论文\02已写论文\第二章"
DOCX_PATH = os.path.join(CH2_DIR, "第2章_完整增强定稿版.docx")
BACKUP_PATH = os.path.join(CH2_DIR, "第2章_完整增强定稿版_盲审修订前备份.docx")

BUNDLE_DIR = os.path.join(CH2_DIR, "第2章_最终图件与可编辑源文件汇总")
FIG2_10_SVG = os.path.join(BUNDLE_DIR, "03_矢量可编辑源文件_SVG与HTML", "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.svg")
FIG2_10_PNG = os.path.join(BUNDLE_DIR, "01_论文终版高清图_600DPI", "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.png")

VERIFY_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\verify_ch2_blind_review"
PDF_PATH = os.path.join(VERIFY_DIR, "ch2_blind_review_v2.pdf")
PAGE_PNG_DIR = os.path.join(VERIFY_DIR, "pages")

BLACK = RGBColor(0, 0, 0)
TOKEN_RE = re.compile(r"(\^\[[^\]]+\]|_\{[^}]+\}|\^\{[^}]+\})")


# ==================== RENDER UPDATED FIG 2-10 SVG -> HIGH-RES PNG ====================
def render_svg_to_png(svg_path, png_path, width_px=2400, height_px=1120):
    edge_candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    browser = next((p for p in edge_candidates if os.path.exists(p)), None)
    if not browser:
        raise RuntimeError("Neither msedge.exe nor chrome.exe found for SVG rendering.")

    svg_text = open(svg_path, "r", encoding="utf-8").read()
    tmp_html = os.path.join(VERIFY_DIR, "_render_fig2_10.html")
    os.makedirs(VERIFY_DIR, exist_ok=True)
    html_body = f"""<!doctype html><html><head><meta charset="utf-8"><style>
    *{{margin:0;padding:0;box-sizing:border-box;}}
    html,body{{width:1200px;height:550px;background:#ffffff;overflow:hidden;}}
    svg{{display:block;width:1200px;height:550px;}}
    </style></head><body>{svg_text}</body></html>"""
    with open(tmp_html, "w", encoding="utf-8") as f:
        f.write(html_body)

    raw_png = os.path.join(VERIFY_DIR, "_fig2_10_raw.png")
    cmd = [
        browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--force-device-scale-factor=3",
        "--window-size=1200,560",
        f"--screenshot={raw_png}",
        "file:///" + tmp_html.replace("\\", "/"),
    ]
    subprocess.run(cmd, check=True, timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    im = Image.open(raw_png).convert("RGB")
    arr = im.load()
    # Tight trim outer white margins cleanly
    import numpy as np
    np_im = np.asarray(im)
    mask = np.any(np_im < 250, axis=2)
    ys, xs = np.where(mask)
    if len(ys) > 0:
        pad = 24
        im = im.crop((max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad),
                      min(im.width, int(xs.max()) + pad), min(im.height, int(ys.max()) + pad)))
    im.save(png_path, dpi=(600, 600))
    print(f"RENDERED FIG 2-10 PNG -> {png_path} ({im.size[0]}x{im.size[1]})")


# ==================== TYPOGRAPHY & OMML HELPERS ====================
def set_run_font(run, cn_font="宋体", en_font="Times New Roman", size_pt=12, bold=False, italic=False, color=BLACK):
    run.font.name = en_font
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), en_font)
    rFonts.set(qn("w:hAnsi"), en_font)
    rFonts.set(qn("w:eastAsia"), cn_font)
    rFonts.set(qn("w:cs"), en_font)


def append_rich_runs(p, text, size_pt=12, cn_font="宋体", en_font="Times New Roman", bold=False, color=BLACK):
    for tok in TOKEN_RE.split(text):
        if not tok:
            continue
        if tok.startswith("^[") and tok.endswith("]"):
            r = p.add_run(tok[1:])
            r.font.superscript = True
            set_run_font(r, cn_font=cn_font, en_font=en_font, size_pt=max(8.5, size_pt - 1.5), bold=bold, color=color)
        elif tok.startswith("_{") and tok.endswith("}"):
            r = p.add_run("\u2060" + tok[2:-1])
            r.font.subscript = True
            set_run_font(r, cn_font=cn_font, en_font=en_font, size_pt=size_pt, bold=bold, color=color)
        elif tok.startswith("^{") and tok.endswith("}"):
            r = p.add_run("\u2060" + tok[2:-1])
            r.font.superscript = True
            set_run_font(r, cn_font=cn_font, en_font=en_font, size_pt=size_pt, bold=bold, color=color)
        else:
            r = p.add_run(tok)
            set_run_font(r, cn_font=cn_font, en_font=en_font, size_pt=size_pt, bold=bold, color=color)


def rewrite_para(p, text, size_pt=12, line_pt=19.0, space_after=0.7, indent=True, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
    for r in list(p._p.findall(qn("w:r"))):
        p._p.remove(r)
    p.alignment = align
    p.paragraph_format.line_spacing = Pt(line_pt)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.first_line_indent = Pt(24) if indent else Pt(0)
    append_rich_runs(p, text, size_pt=size_pt)


def set_cell_margins(cell, top=22, bottom=22, left=28, right=28):
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:tcMar")):
        tcPr.remove(old)
    tcMar = OxmlElement("w:tcMar")
    for m, val in [("top", top), ("bottom", bottom), ("left", left), ("right", right)]:
        node = OxmlElement(f"w:{m}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def mr(txt, italic=True):
    sty = "" if italic else '<m:rPr><m:sty m:val="p"/></m:rPr>'
    return f'<m:r>{sty}<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math" w:eastAsia="宋体"/><w:sz w:val="22"/></w:rPr><m:t>{_esc(txt)}</m:t></m:r>'


def msub(base_xml, sub_xml):
    return f'<m:sSub><m:e>{base_xml}</m:e><m:sub>{sub_xml}</m:sub></m:sSub>'


def msup(base_xml, sup_xml):
    return f'<m:sSup><m:e>{base_xml}</m:e><m:sup>{sup_xml}</m:sup></m:sSup>'


def mfrac(num_xml, den_xml):
    return f'<m:f><m:num>{num_xml}</m:num><m:den>{den_xml}</m:den></m:f>'


def mdelim(body_xml, beg="(", end=")"):
    return (
        f'<m:d><m:dPr><m:begChr m:val="{_esc(beg)}"/><m:endChr m:val="{_esc(end)}"/>'
        f'<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/><w:sz w:val="22"/></w:rPr></m:ctrlPr>'
        f'</m:dPr><m:e>{body_xml}</m:e></m:d>'
    )


def mnary(chr_sym, sub_xml, sup_xml, body_xml):
    return (
        f'<m:nary><m:naryPr><m:chr m:val="{_esc(chr_sym)}"/><m:limLoc m:val="subSup"/>'
        f'<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/><w:sz w:val="22"/></w:rPr></m:ctrlPr>'
        f'</m:naryPr><m:sub>{sub_xml}</m:sub><m:sup>{sup_xml}</m:sup><m:e>{body_xml}</m:e></m:nary>'
    )


def mbar(body_xml):
    return f'<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e>{body_xml}</m:e></m:bar>'


def make_omml_eq_table(doc, eq_rows):
    tbl = doc.add_table(rows=len(eq_rows), cols=3)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tbl._tbl.tblPr.append(parse_xml(f'''
        <w:tblBorders {nsdecls("w")}>
            <w:top w:val="none"/><w:bottom w:val="none"/>
            <w:left w:val="none"/><w:right w:val="none"/>
            <w:insideH w:val="none"/><w:insideV w:val="none"/>
        </w:tblBorders>
    '''))
    widths = [Cm(1.0), Cm(13.0), Cm(1.5)]
    tblGrid = tbl._tbl.find(qn("w:tblGrid"))
    if tblGrid is not None:
        for gcol, w_cm in zip(tblGrid.findall(qn("w:gridCol")), [1.0, 13.0, 1.5]):
            gcol.set(qn("w:w"), str(int(round(w_cm * 566.929))))

    for r_idx, (omml_inner_xml, eq_num) in enumerate(eq_rows):
        row = tbl.rows[r_idx]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for c_idx, w in enumerate(widths):
            row.cells[c_idx].width = w
            row.cells[c_idx].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(row.cells[c_idx], top=12, bottom=12, left=8, right=8)
            row.cells[c_idx].paragraphs[0].paragraph_format.keep_with_next = False
        p_eq = row.cells[1].paragraphs[0]
        p_eq.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_eq.paragraph_format.space_before = Pt(0.5)
        p_eq.paragraph_format.space_after = Pt(0.5)
        omath_xml = (
            '<m:oMathPara xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
            'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<m:oMath>' + omml_inner_xml + '</m:oMath></m:oMathPara>'
        )
        p_eq._p.append(parse_xml(omath_xml))

        p_num = row.cells[2].paragraphs[0]
        p_num.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p_num.paragraph_format.space_before = Pt(0.5)
        p_num.paragraph_format.space_after = Pt(0.5)
        rn = p_num.add_run(f"（{eq_num}）")
        set_run_font(rn, cn_font="宋体", en_font="Times New Roman", size_pt=10.5)
    return tbl._tbl


def replace_eq_table(doc, old_tbl, eq_rows):
    tbl_el = make_omml_eq_table(doc, eq_rows)
    old_tbl._tbl.addnext(tbl_el)
    old_tbl._tbl.getparent().remove(old_tbl._tbl)
    return tbl_el


def rebuild_three_line_table(doc, old_tbl, headers, rows, col_widths_cm, font_pt=8.0, left_align_cols=None, note=None):
    left_align_cols = set(left_align_cols or [])
    fresh = doc.add_table(rows=1 + len(rows), cols=len(headers))
    fresh.alignment = WD_TABLE_ALIGNMENT.CENTER
    fresh.autofit = False
    fresh._tbl.tblPr.append(parse_xml(f'''
        <w:tblBorders {nsdecls("w")}>
            <w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>
            <w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>
            <w:left w:val="none"/><w:right w:val="none"/>
            <w:insideH w:val="none"/><w:insideV w:val="none"/>
        </w:tblBorders>
    '''))
    fGrid = fresh._tbl.find(qn("w:tblGrid"))
    if fGrid is not None:
        for gc, w_cm in zip(fGrid.findall(qn("w:gridCol")), col_widths_cm):
            gc.set(qn("w:w"), str(int(round(w_cm * 566.929))))

    hdr_row = fresh.rows[0]
    trPr = hdr_row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:tblHeader"))
    trPr.append(OxmlElement("w:cantSplit"))
    for j, htext in enumerate(headers):
        cell = hdr_row.cells[j]
        cell.width = Cm(col_widths_cm[j])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        set_cell_margins(cell, top=26, bottom=26, left=26, right=26)
        cell._tc.get_or_add_tcPr().append(parse_xml(f'''
            <w:tcBorders {nsdecls("w")}>
                <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
            </w:tcBorders>
        '''))
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0.5)
        p.paragraph_format.space_after = Pt(0.5)
        p.paragraph_format.line_spacing = Pt(11.2)
        p.paragraph_format.keep_with_next = False
        append_rich_runs(p, htext, size_pt=font_pt, bold=True)

    for i, rdata in enumerate(rows):
        row = fresh.rows[i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, val in enumerate(rdata):
            cell = row.cells[j]
            cell.width = Cm(col_widths_cm[j])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(cell, top=20, bottom=20, left=26, right=26)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j in left_align_cols else WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0.4)
            p.paragraph_format.space_after = Pt(0.4)
            p.paragraph_format.line_spacing = Pt(11.2)
            p.paragraph_format.keep_with_next = False
            append_rich_runs(p, str(val), size_pt=font_pt)

    old_tbl._tbl.addnext(fresh._tbl)
    old_tbl._tbl.getparent().remove(old_tbl._tbl)
    tail_el = fresh._tbl
    if note:
        pn = doc.add_paragraph()
        pn.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pn.paragraph_format.space_before = Pt(1.5)
        pn.paragraph_format.space_after = Pt(3.5)
        pn.paragraph_format.line_spacing = Pt(12.6)
        pn.paragraph_format.first_line_indent = Pt(0)
        append_rich_runs(pn, note, size_pt=8.8)
        fresh._tbl.addnext(pn._p)
        tail_el = pn._p
    return tail_el


def insert_three_line_table_after(doc, anchor_el, caption, headers, rows, col_widths_cm,
                                  font_pt=7.8, left_align_cols=None, note=None, page_break_before=False):
    left_align_cols = set(left_align_cols or [])
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(4)
    p_cap.paragraph_format.space_after = Pt(2)
    p_cap.paragraph_format.first_line_indent = Pt(0)
    p_cap.paragraph_format.keep_with_next = True
    if page_break_before:
        p_cap.paragraph_format.page_break_before = True
    append_rich_runs(p_cap, caption, size_pt=10.5)
    anchor_el.addnext(p_cap._p)

    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    tbl._tbl.tblPr.append(parse_xml(f'''
        <w:tblBorders {nsdecls("w")}>
            <w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>
            <w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>
            <w:left w:val="none"/><w:right w:val="none"/>
            <w:insideH w:val="none"/><w:insideV w:val="none"/>
        </w:tblBorders>
    '''))
    fGrid = tbl._tbl.find(qn("w:tblGrid"))
    if fGrid is not None:
        for gc, w_cm in zip(fGrid.findall(qn("w:gridCol")), col_widths_cm):
            gc.set(qn("w:w"), str(int(round(w_cm * 566.929))))

    hdr_row = tbl.rows[0]
    trPr = hdr_row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:tblHeader"))
    trPr.append(OxmlElement("w:cantSplit"))
    for j, htext in enumerate(headers):
        cell = hdr_row.cells[j]
        cell.width = Cm(col_widths_cm[j])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        set_cell_margins(cell, top=26, bottom=26, left=24, right=24)
        cell._tc.get_or_add_tcPr().append(parse_xml(f'''
            <w:tcBorders {nsdecls("w")}>
                <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
            </w:tcBorders>
        '''))
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0.4)
        p.paragraph_format.space_after = Pt(0.4)
        p.paragraph_format.line_spacing = Pt(11.0)
        p.paragraph_format.keep_with_next = False
        append_rich_runs(p, htext, size_pt=font_pt, bold=True)

    for i, rdata in enumerate(rows):
        row = tbl.rows[i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, val in enumerate(rdata):
            cell = row.cells[j]
            cell.width = Cm(col_widths_cm[j])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(cell, top=18, bottom=18, left=24, right=24)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j in left_align_cols else WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0.3)
            p.paragraph_format.space_after = Pt(0.3)
            p.paragraph_format.line_spacing = Pt(11.0)
            p.paragraph_format.keep_with_next = False
            append_rich_runs(p, str(val), size_pt=font_pt)

    p_cap._p.addnext(tbl._tbl)
    tail_el = tbl._tbl
    if note:
        pn = doc.add_paragraph()
        pn.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pn.paragraph_format.space_before = Pt(1.5)
        pn.paragraph_format.space_after = Pt(3.5)
        pn.paragraph_format.line_spacing = Pt(12.6)
        pn.paragraph_format.first_line_indent = Pt(0)
        append_rich_runs(pn, note, size_pt=8.8)
        tbl._tbl.addnext(pn._p)
        tail_el = pn._p
    return tail_el


def insert_body_after(doc, anchor_el, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.line_spacing = Pt(19.0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0.7)
    p.paragraph_format.first_line_indent = Pt(24)
    append_rich_runs(p, text, size_pt=12)
    anchor_el.addnext(p._p)
    return p._p


def main():
    # 0. Render updated Fig 2-10 SVG -> PNG first
    render_svg_to_png(FIG2_10_SVG, FIG2_10_PNG)

    # 1. Safe backup (never overwrite existing backup)
    if not os.path.exists(BACKUP_PATH):
        shutil.copy2(DOCX_PATH, BACKUP_PATH)
        print(f"CREATED BACKUP -> {BACKUP_PATH}")
    else:
        print(f"BACKUP EXISTS -> {BACKUP_PATH}")

    doc = Document(BACKUP_PATH)

    def is_toc(p):
        sn = p.style.name if p.style else ""
        return sn.lower().startswith("toc")

    def find_p(substr):
        for p in doc.paragraphs:
            if not is_toc(p) and substr in p.text:
                return p
        raise RuntimeError(f"Paragraph not found: {substr}")

    def find_eq(num_str):
        for t in doc.tables:
            if len(t.columns) == 3:
                for r in t.rows:
                    if r.cells[2].text.strip() == f"（{num_str}）":
                        return t
        raise RuntimeError(f"Equation table not found: {num_str}")

    def find_tbl(hdr_substr):
        for t in doc.tables:
            if any(hdr_substr in re.sub(r"\s+", " ", c.text) for c in t.rows[0].cells):
                return t
        raise RuntimeError(f"Table not found: {hdr_substr}")

    # ==========================================================================
    # FIX 1: §2.1.1 Mass 4-Basis Reconciliation & Travel Power Scope + 表 2-1
    # ==========================================================================
    rewrite_para(
        find_p("依据工程样机实测与施工总图建成的整机三维构型"),
        "依据工程样机实测与施工总图建成的整机三维构型及横桥向作业限界如图 2-2 所示。该检查车未设液压伸缩臂与折叠机构，"
        "作业姿态固定，其中下方主承重空间桁架纯钢骨架概念估算重约 4500 kg（与第 3 章 ANSYS 18.0 实算纯钢骨架质量 4473.70 kg "
        "仅差 −0.58%）；计入 29 块防滑走道铺板及斜梯踏步后悬吊主体质量为 5587.65 kg，再叠加顶部 H150 固定/活动双门架后的"
        "有限元整车质量为 6086.34 kg，而 SolidWorks 全车三维实体总装质量为 6526.86 kg（扣除原始母版子装配体中两对重合建模方管"
        "虚增的 87.20 kg 后，净实体总重为 6439.66 kg，四口径闭合关系详见第 3 章表 3-1）。整车通过双门架悬挂在箱梁底板下方的两道 "
        "28b 工字钢专用轨道上，采用锂电池供电并由 4×0.8 kW 驱动电机带动行走小车，沿纵桥向（X 向）以 0～10 m/min 速度平稳滑行，"
        "覆盖箱梁底部与翼缘外侧巡检区域。横桥向（Z 向）主体呈左右对称的 U 型空间桁架，紧贴宽 16200 mm（箱梁底宽 15000 mm）的"
        "主梁外轮廓布置：横桥向总跨度 18896 mm，竖向总高 8632 mm；中部水平桁架下弦长 7991 mm，两侧斜桁架按 32° 倾角向外斜伸，"
        "两端顶部衔接高 3390 mm 的竖向通道与翻盖出入口。"
    )

    rewrite_para(
        find_p("式中，Gtot 为整机自重与额定分散活载总重力"),
        "式中，G_{tot} 为整机自重与额定分散活载总重力；μ_{r} 为钢轮在工字钢轨面滚动与轮缘附加摩擦当量阻力系数（取 0.02）；"
        "i_{g} 为大跨桥梁典型纵坡坡度（取 2%）；P_{w,x} 为纵桥向工作风阻力（保守取 1.2 kN）；v 为最高稳定运行速度（10 m/min，"
        "即 0.167 m/s）；η_{m} 为减速传动机械效率（取 0.80）。在上述稳态运行阻力与效率假设下：按纯钢骨架估算口径（4500 + 1600 kg，"
        "G_{tot} = 59.84 kN）代入式（2-1）算得稳态功率约 0.75 kW；按含走道板与双门架的全车净实体质量（6439.66 + 1600 = 8039.66 kg，"
        "G_{tot} = 78.84 kN）保守复算，稳态运行需用功率亦仅为 0.91 kW，仍远低于四台驱动电机总额定功率 P_{rated} = 3.20 kW"
        "（功率储备系数达 3.52 倍）。需要说明的是，该结果严格限定于上述稳态匀速条件；实际起动加速惯性力、短时坡道驻车制动及"
        "轨道湿滑附着系数核算须在驱动系统选型阶段依据 GB/T 3811—2008^[7] 第 4.2.1.3 节与机械制动条款另行细化校验。"
    )

    rewrite_para(
        find_p("高空轨行检查车受限于既定桥梁断面与既有轨道接口"),
        "高空轨行检查车受限于既定桥梁断面与既有轨道接口，改型设计不能随意改动整车总体拓扑^[9,10]。本文采用两级分层控制策略："
        "总跨度 18896 mm、总高 8632 mm、32° 斜段倾角与 4200 mm 轨距全部拓扑锁定；可调设计空间划分为两层——第一层（核心基础变型层）"
        "为上、下主弦杆（G1/G2）闭口冷弯空心管截面外宽 b、外高 h 与壁厚 t（同步触发横向联系管补偿与下弦过渡件联动）；"
        "第二层（多域多材料协同拓展层）开放腹杆壁厚（G3）、端塔壁厚（G4）、走道铺板厚度与钢/铝换材（G6：Q355B / 5052-H32 / "
        "5083-H116^[26,27]）、上部双门架翼缘/腹板（G5）、安全护栏（G7）、32° 对接法兰厚（G8）及主桁架钢/铝选材（Q355B / 6061-T6 / 6082-T6），"
        "同时在架构层面预留圆管/H 型钢/槽钢型谱及沿轴变截面的概念拓展参数接口（详见 2.4.3 节实现状态对照表）。这种边界划分既贴合"
        "面向既定桥型的工程轻量化改型实际，也为第 3 章多域力学分析与第 4 章智能解析权限校验提供确定依据。整机核心技术参数及控制属性见表 2-1。"
    )

    rebuild_three_line_table(
        doc, find_tbl("参数名称"),
        headers=["参数名称", "基准值", "单位", "参数化控制属性与跨章口径说明"],
        rows=[
            ["横桥向总跨度 / 悬臂外伸长", "18896 / 7348", "mm", "拓扑锁定（左右对称）"],
            ["整机竖向总高 / 端塔高", "8632 / 3390", "mm", "拓扑锁定（越权修改须由校验层拦截）"],
            ["双门架轨距中心距", "4200", "mm", "严格锁定（匹配 28b 工字钢既有轨道）"],
            ["中部水平下弦长 / 斜段倾角", "7991 / 32", "mm / °", "拓扑锁定（左右对称）"],
            ["通道通行净宽（水平/斜段）", "1270 / 1200", "mm", "被动核查（随弦宽 b 变化按式（2-2）复核）"],
            ["整机四口径基准质量", "骨架 4474 / 悬吊 5588 / 整车 6086 / 净实体 6440", "kg", "第 3～4 章主分析分母锁定悬吊质量 5587.65 kg"],
            ["行走驱动功率 / 速度", "4×0.8 / 0～10", "kW / m·min^{−1}", "驱动锁定（净重稳态需用 0.91 kW，储备 3.52×）"],
            ["额定分散活载（总/中/端）", "1600 / 800 / 400", "kg", "基准工况锁定（提载改型可扩展至 2400 kg）"],
            ["工作风速 / 计算风压", "≤12 / 125", "m·s^{−1} / Pa", "GB/T 3811 表 11 内陆 6 级标准值（预留 195/280 Pa）"],
            ["主弦杆基准截面（G1/G2）", "70×70×5（HREC）", "mm", "Tier-1 核心变量（冷弯闭口空心管，GB/T 6728^[25]）"],
            ["其余结构域与走道铺板（G3～G8）", "腹杆/端塔 50×5；走道板 4 mm", "mm", "Tier-2 协同拓展变量（含走道板钢/铝换材）"],
            ["主体结构材料", "Q355B（拓展 5052/5083/6061/6082）", "—", "母型 Q355B；第 3～5 章支持钢/铝多材料协同"],
        ],
        col_widths_cm=[3.80, 3.65, 2.05, 6.00],
        font_pt=7.8,
        left_align_cols=[0, 3],
    )

    # ==========================================================================
    # FIX 2 & 3: §2.2.2 Stiffness Hierarchy (Single Tube vs Truss Ieq vs 3D FEA)
    #            + Eq (2-13) & (2-14) 10^-9 and 10^+3 Unit Fixes + Taper Scope
    # ==========================================================================
    rewrite_para(
        find_p("以母型 70×70×5 mm 主弦杆代入式（2-8）可知"),
        "以母型 70×70×5 mm 主弦杆代入式（2-8）可知，上下弦移轴项 A_{chord}H_{t}^{2} = 3.328×10^{9} mm^{4} 占理想桁架"
        "组合截面等效惯性矩 I_{eq}（3.3317×10^{9} mm^{4}）的 99.8% 以上，而单管自身抗弯惯性矩 I_{x}、I_{y}（9.208×10^{5} mm^{4}）"
        "与回转半径 i_{x}（26.61 mm）则主要支配受压弦杆节间长细比（母型 λ = 56.4）与焊接节点次弯矩。这一量级悬殊的占比关系揭示了"
        "必须严格区分的三个刚度层级：其一为单根管材自身的局部抗弯惯性矩 I_{x}；其二为式（2-8）基于理想铰接假定算得的桁架组合等效"
        "惯性矩 I_{eq}（主要受弦杆面积 A_{chord} 与桁高 H_{t} 支配）；其三为计入自重卸载、32° 折线刚接次弯矩、腹杆剪切与支承柔度后的"
        "整车实际三维位移响应。因此，单根管材局部惯性矩的提升不能直接等同于整车弯曲刚度的同比例提升。"
    )

    rewrite_para(
        find_p("以母型 70×70×5 mm 方管为基准，选取减薄壁厚"),
        "以母型 70×70×5 mm 方管为基准，选取减薄壁厚、扩廓减薄、等面异形、等厚扩廓及大廓强化 5 组方案按式（2-3）～（2-9）对比"
        "单管几何与力学特性，结果见表 2-3 与图 2-4。对比可见：单纯减薄壁厚至 4 mm（70×70×4 mm）虽单管减重 18.8% 且外表面不变，"
        "但单管抗弯惯性矩同步下降 16.4%；采用扩廓减薄方案 80×80×4 mm 后，单管截面积由 1300 mm^{2} 降至 1216 mm^{2}（减重 6.5%），"
        "单管自身抗弯惯性矩 I_{x} 提升 27.5%（9.208×10^{5} → 11.738×10^{5} mm^{4}），单管比抗弯刚度 S_{b} 提高 36.3%，回转半径增至 "
        "31.07 mm 使节间长细比降至 48.3（降幅 14.4%），且宽厚比仅 18.0（远低于限值 32.5）。但需要特别指出的是，在保持桁高 "
        "H_{t} = 1600 mm 且上下弦同步替换的理想铰接假设下，按式（2-8）复算 80×80×4 mm 的组合等效惯性矩 I_{eq} 由 3.3317×10^{9} "
        "微降至 3.1177×10^{9} mm^{4}（−6.42%）；因此 80×80×4 mm 对整车实际悬臂挠度的综合净效应（面积微降与自重卸载、局部抗弯增强"
        "之间的博弈）不能仅凭单管公式定论，须留待第 3 章三维空间有限元实算检验（第 3 章表 3-7 实测证实，80×80×4 mm 整车减重 "
        "72.4 kg 的同时 LC2 悬臂挠度反微优 −0.19%、主梁应力降 5.1%、屈曲安全因子升 4.8%）。等面积矩形管 60×80×5 mm 在单管不增重"
        "条件下使强轴单管惯性矩提高 22.8%，但弱轴惯性矩下降 22.8%（λ_{y} = 64.2），建模与有限元赋值时须严格统一宽高朝向。"
        "由图 2-4(a) 可知，母型等线质量线（m_{l} = 10.21 kg/m）与右下角局部屈曲界限（(b−2t)/t = 32.5）共同刻画了单管扩廓减薄的"
        "截面向优走廊，但具体装配干涉界限与整车刚度可行性仍须分别经由 2.3.4 节实机装配核验与第 3 章有限元分析确认。"
    )

    rebuild_three_line_table(
        doc, find_tbl("截面规格 /mm"),
        headers=["截面规格 /mm", "方案类型", "A /mm^{2}", "m_{l} /(kg·m^{−1})", "单管 I_{x} /(10^{5}mm^{4})", "单管 I_{y} /(10^{5}mm^{4})", "W_{x} /(10^{3}mm^{3})", "宽厚比 (≤32.5)", "单管 Δm_{l} /%", "单管 ΔI_{x} /%"],
        rows=[
            ["70×70×5", "母型基准", "1300", "10.21", "9.208", "9.208", "26.31", "12.0", "0.0", "0.0"],
            ["70×70×4", "减薄壁厚", "1056", "8.29", "7.695", "7.695", "21.99", "15.5", "−18.8", "−16.4"],
            ["80×80×4", "扩廓减薄", "1216", "9.55", "11.738", "11.738", "29.35", "18.0", "−6.5", "+27.5"],
            ["60×80×5", "等面异形", "1300", "10.21", "11.308", "7.108", "28.27", "14.0", "0.0", "+22.8"],
            ["80×80×5", "等厚扩廓", "1500", "11.78", "14.125", "14.125", "35.31", "14.0", "+15.4", "+53.4"],
            ["100×100×5", "大廓强化", "1900", "14.92", "28.658", "28.658", "57.32", "18.0", "+46.2", "+211.2"],
        ],
        col_widths_cm=[1.75, 1.50, 1.25, 1.65, 1.85, 1.85, 1.50, 1.45, 1.35, 1.35],
        font_pt=7.6,
        note="注：表列 ΔI_{x} 严格为单根管材自身截面惯性矩相对母型的变化率；按式（2-8）在 H_{t}=1600 mm 理想铰接假设下，80×80×4 mm 的组合等效惯性矩 I_{eq} 变化为 −6.42%，整车三维实际刚度由第 3 章有限元直接判定。",
    )

    # FIX Eq (2-13) and (2-14): 10^-9 AND ml,step * 10^+3 !!
    eq2_13 = (
        msub(mr("M"), mr("step", False)) + mr(" = ", False) + mr("ρ")
        + mnary("∑", mr("k", True) + mr("=1", False), mr("K", True),
                msub(mr("A"), mr("k")) + msub(mr("L"), mr("k")))
        + mr(" × ", False) + msup(mr("10", False), mr("−9", False))
        + mr(" ,   ", False)
        + msub(mr("m"), mr("l,step", False)) + mr(" = ", False)
        + mfrac(msub(mr("M"), mr("step", False)), mr("L"))
        + mr(" × ", False) + msup(mr("10", False), mr("3", False))
    )
    eq2_14 = (
        mr("b(s) = ", False) + msub(mr("b"), mr("1", False)) + mr(" + ", False)
        + mfrac(msub(mr("b"), mr("2", False)) + mr(" − ", False) + msub(mr("b"), mr("1", False)), mr("L")) + mr("s", True)
        + mr(" ,  ", False)
        + msub(mr("M"), mr("taper", False)) + mr(" = ", False) + mr("ρ")
        + mnary("∫", mr("0", False), mr("L", True), mr("A(s)ds", True))
        + mr(" × ", False) + msup(mr("10", False), mr("−9", False))
        + mr(" = ", False) + mfrac(mr("1", False), mr("2", False))
        + mr("ρ", False) + mdelim(msub(mr("A"), mr("1", False)) + mr(" + ", False) + msub(mr("A"), mr("2", False)))
        + mr("L × ", False) + msup(mr("10", False), mr("−9", False))
    )
    replace_eq_table(doc, find_eq("2-13"), [(eq2_13, "2-13"), (eq2_14, "2-14")])

    rewrite_para(
        find_p("取单根 L=6000 mm 斜上弦杆"),
        "式（2-13）与式（2-14）中，钢材密度 ρ = 7850 kg/m^{3}，截面积 A_{k}、A(s) 单位为 mm^{2}，杆段长度 L_{k}、L 单位为 mm，"
        "乘以体积换算因子 10^{−9}（1 mm^{3} = 10^{−9} m^{3}）即得单根理论质量（kg），再除以长度 L 并乘以 10^{3} 得等效线质量（kg/m）。"
        "作为单根杆件的理论轻量化潜力比选（尚未计入桁架整体轴力重分布、局部压稳与腹杆相贯焊口工艺），取单根 L = 6000 mm 斜上弦杆"
        "（母型 70×70×5 mm 按 7850 × 1300 × 6000 × 10^{−9} 算得单根质量 61.23 kg，等效线质量 10.21 kg/m）对比两类变截面概念方案"
        "（表 2-4 下半栏与图 2-5(b)）：令根部段（L_{1} = 3000 mm）采用 80×80×4 mm、外伸段（L_{2} = 3000 mm）缩至 60×60×4 mm"
        "（或同边界等壁厚线性放样），单根总重降至 49.74 kg（减重 18.8%），且根部单管惯性矩较母型高 27.5%（11.738×10^{5} mm^{4}）；"
        "若采用等长分段阶梯根部强化方案（80×80×5 → 60×60×4 mm），等效线质量降至 9.40 kg/m（减重 7.8%），根部单管惯性矩高 53.4%。"
        "需要审慎说明的是，上述变截面分析仅从单杆沿轴截面属性与悬臂弯矩包络匹配出发揭示理论减重潜力；在真实大跨空间桁架中，"
        "变截面斜弦还受轴力沿跨变化、节间局部次弯矩、压杆整体稳定及每节斜腹杆非标相贯切口加工成本制约，因此本文第 3～5 章的"
        "整机工程实现与实验验证收敛锁定于闭口冷弯方/矩形等截面管（模板 A/B）+ 八结构域多材料协同方案，多截面与变截面仅作为理论"
        "对比与参数架构预留拓展。"
    )

    # ==========================================================================
    # FIX 4 & 5: §2.2.3 Wind 125 Pa, Flange 20 mm, Eq (2-21) No Double Counting,
    #            GB/T 3811 vs GB 50017 Clauses, Table 2-5 + Walkway/Modal Rows
    # ==========================================================================
    rewrite_para(
        find_p("工作状态下，检查车主要承受整机结构自重"),
        "工作状态下，检查车主要承受整机结构自重（纯钢骨架估算约 4500 kg，计入 29 块显式走道铺板后悬吊主体自重为 5587.65 kg，"
        "对应悬吊重力 54.80 kN）、中部平台与斜梯踏步分散活载（基准额定总活载 ≤1600 kg，中部 ≤800 kg，提载拓展工况 2400 kg）、"
        "端部竖向通道集中活载（≤400 kg）及不大于 12 m/s 的工作风载。全车横桥向跨度 18.90 m，双门架支承集中在中部 L_{p} = 4.20 m "
        "轨距内，两侧外伸悬臂各达 L_{c} = 7.35 m，载荷分布与空间传力路径如图 2-6 所示。依据 GB/T 3811—2008^[7] 第 4.2.2.3 节工作"
        "状态风载荷计算方法（工作状态风压沿全高取定值），风压 p_{w} 与垂直迎风面风载荷 P_{w} 按式（2-15）计算："
    )

    rewrite_para(
        find_p("式中，ρa=1.25 kg/m3 为空气密度"),
        "式中，ρ_{a} = 1.25 kg/m^{3} 为空气密度，在最大工作风速 v_{w} = 12 m/s 下理论动压为 90.0 N/m^{2}；依据 GB/T 3811—2008^[7] "
        "表 11 规定，内陆工作状态 6 级风计算风压工程标准值取 p_{w} = 125 Pa（后续第 3～5 章有限元批量计算与沿海提级工况均统一采用 "
        "125 Pa 基准，并预留 7 级 195 Pa 与 8 级 280 Pa 接口）；C 为格构桁架风力体型系数；A_{0} 与 φ 分别为结构迎风轮廓面积和迎风面充实率。"
    )

    rewrite_para(
        find_p("水平桁架与 32° 斜桁架交汇处采用厚 25 mm"),
        "水平桁架与 32° 斜桁架交汇处采用基准厚 20 mm（重载/重腐蚀强化域可扩展至 24～25 mm）的 230 mm×230 mm 端板法兰配 n_{b} 颗高强螺栓对接，"
        "该处同时传递主弦杆轴力 N_{f}、转向剪力 V_{f} 及节点次弯矩 M_{f}。依据 GB 50017—2017^[6] 拉剪共同作用螺栓群连接验算规则，"
        "最外排受拉螺栓最大拉力 N_{t,max} 及拉剪联合承载力应满足式（2-19）："
    )

    rewrite_para(
        find_p("在截面改型与轻量化优化阶段，Q355B 钢主承载杆件还须同时通过"),
        "在截面改型与轻量化优化阶段，Q355B 钢主承载杆件还须同时通过压弯复合强度、受压杆整体稳定及整机静刚度校核。其中，式（2-20）"
        "左式依据《起重机设计规范》（GB/T 3811—2008^[7]）第 5.4 节许用应力法校核杆件拉/压弯组合应力；右式参照《钢结构设计标准》"
        "（GB 50017—2017^[6]）第 8.2.1 条受压构件弯矩作用平面内稳定验算格式，在许用应力设计体系下以 [σ] 为等效控制基准进行概念初校"
        "（不同规范分项系数体系不直接混用，整机精确压弯稳定与弹性屈曲裕度由第 3 章预应力特征值屈曲仿真复核）。对于 7.35 m 大悬臂"
        "端部竖向静挠度 f_{c}，严格按空间刚架（梁-杆混合模型）单位载荷虚功法计算，如式（2-21）所示："
    )

    # FIX Eq (2-21): Space frame virtual work — member axial + INDIVIDUAL member local bending (NO I_eq double counting!)
    eq2_20_l = (
        msub(mr("σ"), mr("max", False)) + mr(" = ", False)
        + mfrac(mr("N"), mr("A")) + mr(" + ", False)
        + mfrac(msub(mr("M"), mr("x")), msub(mr("γ"), mr("x")) + msub(mr("W"), mr("x"))) + mr(" + ", False)
        + mfrac(msub(mr("M"), mr("y")), msub(mr("γ"), mr("y")) + msub(mr("W"), mr("y")))
        + mr(" ≤ [", False) + mr("σ") + mr("] = ", False) + mfrac(msub(mr("R"), mr("eH", False)), mr("n"))
    )
    eq2_20_r = (
        mr(" ,   ", False)
        + mfrac(mr("N"), msub(mr("φ"), mr("s")) + mr("A")) + mr(" + ", False)
        + mfrac(msub(mr("β"), mr("mx", False)) + msub(mr("M"), mr("x")),
                msub(mr("γ"), mr("x")) + msub(mr("W"), mr("x"))
                + mdelim(mr("1 − 0.8", False) + mfrac(mr("N"), msub(mr("N"), mr("Ex", False) + mr("′", False)))))
        + mr(" ≤ [", False) + mr("σ") + mr("]", False)
    )
    eq2_21 = (
        msub(mr("f"), mr("c")) + mr(" = ", False)
        + mnary("∑", mr("m=1", False), msub(mr("N"), mr("m")),
                mfrac(msub(mr("N"), mr("m")) + mbar(msub(mr("N"), mr("m"))) + msub(mr("L"), mr("m")),
                      mr("E") + msub(mr("A"), mr("m"))))
        + mr(" + ", False)
        + mnary("∑", mr("m=1", False), msub(mr("N"), mr("m")),
                mnary("∫", mr("0", False), msub(mr("L"), mr("m")),
                      mdelim(
                          mfrac(msub(mr("M"), mr("xm")) + mbar(msub(mr("M"), mr("xm"))),
                                mr("E") + msub(mr("I"), mr("xm")))
                          + mr(" + ", False)
                          + mfrac(msub(mr("M"), mr("ym")) + mbar(msub(mr("M"), mr("ym"))),
                                  mr("E") + msub(mr("I"), mr("ym")))
                      ) + mr("ds")))
        + mr(" ≤ [", False) + msub(mr("f"), mr("c")) + mr("]", False)
    )
    replace_eq_table(doc, find_eq("2-20"), [(eq2_20_l + eq2_20_r, "2-20"), (eq2_21, "2-21")])

    rewrite_para(
        find_p("式中，N、Mx、My 分别为杆件截面轴力与双向弯矩"),
        "式中，N、M_{x}、M_{y} 分别为杆件截面轴力与双向弯矩；γ_{x}、γ_{y} 为截面塑性发展系数（闭口箱形截面取 1.05）；φ_{s} 为"
        "受压构件轴心稳定系数（取决于计算长度 l_{0} 与长细比 λ = l_{0}/i）；β_{mx} 为等效弯矩系数；N′_{Ex} = π^{2}EA/(1.1λ_{x}^{2})；"
        "n 为按 GB/T 3811—2008 载荷组合确定的强度安全系数（A/B/C 类组合分别取 1.48 / 1.34 / 1.22）。式（2-21）中带顶横线量表示"
        "在悬臂端施加单位竖向虚载荷引起的杆件内力：第一项累加全部桁架杆件（含上下主弦与斜腹杆）轴向拉压变形，已完整包含桁架整体"
        "弯曲与剪切位移；第二项仅计入焊接刚接节点诱发的各杆件自身局部截面（单管惯性矩 I_{xm}、I_{ym}，而非整体等效惯性矩 I_{eq}）"
        "二次弯曲贡献，避免重复计入整体弯曲变形。整机三维精确静动力与走道板局部踩踏响应由第 3 章梁-壳混合有限元模型直接求解。"
        "表 2-5 汇总了本章确立并与第 3～5 章统一的结构力学设计控制指标。"
    )

    rebuild_three_line_table(
        doc, find_tbl("校核项目"),
        headers=["校核项目", "计算依据与公式", "控制限值 / 数值指标", "对应规范条款与工程界定说明"],
        rows=[
            ["基本许用应力 [σ]", "式（2-20）左式，R_{eH} = 355 MPa", "239.9 / 264.9 / 291.0 MPa", "GB/T 3811—2008 第 5.4 节组合 A/B/C（n = 1.48/1.34/1.22）"],
            ["薄壁局部稳定宽厚比", "式（2-7），(b−2t)/t", "≤ 32.5（母型 12.0）", "GB 50017—2017 第 7.3 节受压板件防局部屈曲边界"],
            ["受压弦杆长细比 λ", "式（2-9），l_{0} = 1500 mm", "≤ 150（80×80×4 为 48.3）", "GB 50017—2017 第 7.4 节桁架主要受压弦杆稳定控制"],
            ["工作状态计算风压 p_{w}", "式（2-15），v_{w} = 12 m/s", "125 Pa（沿海拓展 195/280 Pa）", "GB/T 3811—2008 表 11 内陆 6 级标准值（理论动压 90 Pa）"],
            ["整机抗倾覆稳定性", "式（2-18），单侧偏载工况", "国标 K_{q} > 1.0 且 R_{A} > 0；内控 ≥ 1.50", "GB/T 3811—2008 表 54 法定下限，1.50 为企业内控裕度"],
            ["悬臂端与纯活载静挠度", "式（2-21）及第 3 章 FEA", "LC2 [u_{y}] ≤ 21.0 mm；纯活载 ≤ 30.0 mm", "L_{c}/350≈21.0 mm（总跨 L/1000 企标严控）及 L/700 静刚度"],
            ["走道铺板局部踩踏", "JT/T 1430 3.5 kN（100×100 mm）", "σ_{LC7} ≤ 铺板 [σ]_{A}；相对挠度 w_{rel} ≤ 10.0 mm", "JT/T 1430—2022 通道承载要求与作业脚感控制（第 3 章展开）"],
            ["整机预应力一阶基频", "第 3 章预应力模态分析", "f_{1} ≥ 0.80 Hz（避开轮轨激励）", "保证悬吊通道抗振刚度，衔接第 3～4 章动力学约束"],
        ],
        col_widths_cm=[2.85, 3.05, 3.85, 5.75],
        font_pt=7.7,
        left_align_cols=[0, 1, 2, 3],
    )

    # ==========================================================================
    # FIX 6 & 7: §2.3.2 Eq (2-23) 3 Width Concepts + Templates C/D1/D2 Scope
    # ==========================================================================
    eq2_23 = (
        msub(mr("W"), mr("c", False)) + mr(" = 1350 mm,  ", False)
        + msub(mr("L"), mr("link", False)) + mr(" = ", False) + msub(mr("W"), mr("c", False)) + mr(" − ", False) + mr("b")
        + mr(" = ", False) + msub(mr("L"), mr("0", False)) + mr(" + (", False) + msub(mr("b"), mr("0", False)) + mr(" − ", False) + mr("b") + mr("),  ", False)
        + msub(mr("W"), mr("out", False)) + mr(" = ", False) + msub(mr("W"), mr("c", False)) + mr(" + ", False) + mr("b")
    )
    replace_eq_table(doc, find_eq("2-23"), [(eq2_23, "2-23")])

    rewrite_para(
        find_p("例如上弦外宽扩至 80 mm 时，横管长度按式（2-23）"),
        "必须严格区分式（2-23）涉及的三个宽度概念：两片主桁架轴线中心距 W_{c}（固定为 1280 + 70 = 1350 mm，保障顶部双门架与对接"
        "法兰中心对齐）、横向联系管净长亦即两片主弦内表面净距 L_{link} = W_{c} − b，以及两片主弦外表面之间的整车外包络宽度 "
        "W_{out} = W_{c} + b。例如当上弦外宽 b 由 70 mm 扩至 80 mm 时，横管长度按式（2-23）自动缩减 10 mm 至 1270 mm，精确保持"
        "两片主桁架轴线中心距 W_{c} = 1350 mm 不动；与此同时，通道内净宽减少 10 mm、整车外包络宽度 W_{out} 相应外扩 10 mm"
        "（由 1420 mm 增至 1430 mm），改型后须同步按式（2-2）复核通行净宽及箱梁翼缘外侧安全限界。修改下弦杆组时，联动机制同步更新"
        "斜段下端双轮廓过渡短管与水平段下部过渡弦杆截面；外宽缩至 70 mm 以下时一并调整斜段下横管外廓，保证节点齐平。对于第 3～5 章"
        "引入的八结构域协同轻量化，系统同时支持驱动腹杆（G3）、端塔（G4）、走道铺板（G6）、门架（G5）、护栏（G7）与法兰（G8）"
        "关键特征尺寸及国标钢/铝材质库同步；花纹底板三维建模时省略表面菱形凸花以加快总装重建速度。"
    )

    rewrite_para(
        find_p("针对多型材拓展需求，模板 C（图 2-7(b)）"),
        "除已在实机软件中完整落地的等截面闭口方/矩形管模板 A、B 外，针对多型材拓展的架构预留研究，本文进一步设计了概念性多截面"
        "轮廓切换模板 C（图 2-7(b)）：在零件基准草图层预置标准型材轮廓库，结合 SolidWorks 配置压缩开关与枚举码 member_section_type，"
        "在接口规范层面兼容闭口矩形管（HREC）、圆管（CTUBE）、热轧工字/H 型钢（I）及槽钢（CHAN）四类截面，并以截面形心轴线与装配"
        "外贴合面作为跨型谱不变锚点（目前作为参数化架构的预留拓展方案，尚未接入整车实机装配重建与批量仿真）。"
    )

    rewrite_para(
        find_p("针对两侧 7.35 m 悬臂弯矩沿外伸递减的受力特征，变截面模板"),
        "同理，面向大悬臂沿轴变截面的概念拓展，本文提出分段阶梯（模板 D1，图 2-7(c)）和双断面放样（模板 D2，图 2-7(d)）两类预留"
        "建模范式：模板 D1 将斜弦杆沿轴向拆为根部段（L_{1}）与外伸段（L_{2}）；模板 D2 在起、止端建平行基准面 S_{0}、S_{1} 借薄壁"
        "放样生成连续线性变截面空心梁。两类概念模板均约定锁定底面（踏步与铺板贴合面）共面而令高度收窄发生在非干涉外侧，由此引起的"
        "沿轴形心偏心偏移量 Δy_{c}(s) 及阶梯断面偏心量 Δy_{c,step} 按式（2-24）确定，为后续若需拓展 ANSYS 梁单元偏心对齐（SECOFFSET）"
        "提供几何推导依据："
    )

    rewrite_para(
        find_p("例如由根段 80×80×4 mm 过渡至外伸段 60×60×4 mm 且保持底面共面时"),
        "例如由根段 80×80×4 mm 过渡至外伸段 60×60×4 mm 且保持底面共面时，外伸段形心轴相对根段向下偏移 −10.0 mm。综合考虑连续锥形"
        "管在空间桁架焊接中存在每节斜腹杆相贯切口非标、以及开口型钢抗扭刚度偏弱等制造与力学约束，本文第 3～5 章的整机有限元批量"
        "分析、代理模型训练、SolidWorks 自动重建与智能体实验验证均明确收敛并锁定采用闭口方/矩形空心管（模板 A/B）+ 八结构域多材料"
        "协同策略；模板 C 与 D1/D2 仅作为概念性特征模板设计与参数架构预留拓展，不在本文中声称为已完成实机验证成果。"
    )

    # Update Table 2-6 footnote clarifying 714 vs 113 parts / 451 active instances
    rebuild_three_line_table(
        doc, find_tbl("装配层级"),
        headers=["装配层级", "装配体名称", "数量", "包含条目数", "定位基准与主要配合关系"],
        rows=[
            ["顶层总装", "检查车总装配体", "1", "7 套子装（特征树 714 条目）*", "顶层共 18 项配合：重合 12 项、宽度居中 3 项、距离 3 项"],
            ["子装配层", "中部水平桁架子装配体", "1", "188", "设为固定基准件，确定横桥向中央对称面（Z = 8130 mm）"],
            ["子装配层", "侧向斜桁架子装配体", "2", "115×2（230）", "左右镜像复用，通过端部法兰贴合重合与宽度居中对接"],
            ["子装配层", "端部竖向通道子装配体", "2", "94×2（188）", "各含爬梯踏板 11 件与翻盖门 9 件小装，底板法兰重合及螺栓孔同心"],
            ["子装配层", "固定门架子装配体", "1", "50", "含支撑连接杆小装 5 件，定位于 Z = 10230 mm 承托水平下弦"],
            ["子装配层", "活动门架子装配体", "1", "58", "含支撑连接杆小装 5 件，定位于 Z = 6030 mm，锁定 4200 mm 轨距"],
        ],
        col_widths_cm=[1.85, 3.05, 1.00, 2.75, 6.85],
        font_pt=7.8,
        left_align_cols=[1, 4],
        note="注：*SolidWorks 总装特征树含嵌套紧固件与辅助条目共 714 项，经 API 实机遍历对应 113 种独立基础结构零件、451 个参与质量统计与 B-rep 干涉审计的活动结构实体实例（详见表 2-11 与第 5 章）。",
    )

    # ==========================================================================
    # FIX 8: §2.3.4 Four-Tier Boundary Definition (NO over-claimed continuous interference-free!)
    # ==========================================================================
    rewrite_para(
        find_p("综合自然语言容错、草图重建稳定性、式（2-7）薄壁局部屈曲界限"),
        "鉴于截面内腔非自交与板件宽厚比合格仅能证明单根管材截面几何有效，并不能自动推出整段连续参数区间内的法兰、踏步、"
        "加强筋与门架接口均绝对无干涉，本文将主弦杆参数边界严格划分为四级递进层次，明确区分程序允许范围、几何可再生范围、"
        "实机离散装配验证范围与力学合规解集：① 第一级为语义允许输入域 Ω_{sem}（外廓 [20, 500] mm、壁厚 [1, 40] mm，程序字典边界，"
        "用于拦截明显荒谬输入）；② 第二级为几何可再生执行域 Ω_{exec}（外廓 [40, 200] mm、壁厚 [2, 12] mm，满足内腔 b−2t>0 及"
        "式（2-7）宽厚比 ≤32.5，保障单零件草图与拉伸不退化）；③ 第三级为实机离散装配验证集 Ω_{cad}，由本机 SolidWorks 2018 隔离副本"
        "重建与 451 实例全量 B-rep 干涉审计实测确定（表 2-11 与第 5 章验证了 C0～C5 六组典型跨度方案：纯壁厚减薄 C1（70×70×4）严格"
        "零新增干涉，7 域/8 域外扩方案 C3（70×80×5）与 C4（80×80×6）剥离原始母版重复管后的真实净增接触体积不足整车总体积 0.084%、"
        "属焊接相贯端面修切余量，而 C5（90×90×6）突破 85 mm 后单靠端面外扩即诱发 +634.46 cm^{3} 明显接触；据此将工程装配推荐优先区间"
        "Ω_{prac} 经验与实测限定于外廓 [60, 85] mm、壁厚 [3, 8] mm，且任何新方案均须经实际装配复核）；④ 第四级为力学合规可行解集 "
        "Ω_{mech}，由第 3 章多工况静力/踩踏/模态/疲劳约束最终筛出。基础三层数值嵌套关系及预留变截面收窄比 η_{h}、η_{b} 按式（2-25）界定："
    )

    rewrite_para(
        find_p("由式（2-25）与式（2-7）联合校核可知"),
        "需要说明的是，式（2-25）给出的 Ω_{prac}（经验与离散实测推荐区间，优先取外廓 ≤85 mm）保证了单管截面严格处于内腔非自交与"
        "局部屈曲安全走廊内（宽厚比极值远低于 32.5），但并不替代对特定新尺寸组合的整机 B-rep 装配干涉检查；若未来启用预留的"
        "模板 C 或模板 D1/D2 拓展接口，预检机制亦须同步核对型谱必填参数、放样顶点数一致及单侧阶梯外廓突变（|Δb|, |Δh| ≤ 20 mm）。"
    )

    # ==========================================================================
    # FIX 9 & 10: §2.4.1 表 2-7 (Add Tier-2 8-Domain + Tag C/D as Reserved),
    #             §2.4.2 Eq (2-29) Optional Lightweight Screening,
    #             §2.4.3 表 2-8/2-9 + NEW 表 2-10 & 表 2-11
    # ==========================================================================
    rebuild_three_line_table(
        doc, find_tbl("参数编码"),
        headers=["参数编码", "参数名称", "常用语义别名", "单位", "允许范围（字典/执行）", "权限与实现状态"],
        rows=[
            ["truss_(top/bottom)_chord_section_spec", "上/下弦杆复合规格（G1/G2）", "上/下弦截面、规格", "mm", "拆解为 b×h×t", "可写·已实装"],
            ["truss_(top/bottom)_chord_section_width/height", "上/下弦杆外宽/外高", "上/下弦宽/高", "mm", "[20,500]/[40,200]", "可写·已实装"],
            ["truss_(top/bottom)_chord_wall_t", "上/下弦杆壁厚", "上/下弦壁厚、厚", "mm", "[1,40]/[2,12]", "可写·已实装"],
            ["upper_chord.linked_red_tube_length", "上弦横向联系管长", "上弦联系红管长", "mm", "1280+(70−b) > 0", "只读派生·已实装"],
            ["lower_chord.linked_transition", "下弦关联过渡件", "下弦过渡管与横管", "mm", "随下弦同步更新", "只读联动·已实装"],
            ["web_t / tower_t（G3/G4）", "腹杆与端塔壁厚", "腹杆厚、端塔厚", "mm", "[3, 8]", "可写(Tier-2)·已实装"],
            ["walkway_plate_t / plate_mat（G6）", "走道铺板厚与材质", "走道板、花纹板、踏步", "mm / —", "[2.5, 8] / 钢·5052·5083", "可写(Tier-2)·已实装"],
            ["portal_tf_tw / guard_t / flange_t", "门架/护栏/法兰尺寸", "门架厚、护栏厚、法兰厚", "mm", "按标准型钢系列", "可写(Tier-2)·已实装"],
            ["truss_material / load_wind_case", "主桁架材质与载荷风级", "钢/6061/6082、活载、风级", "— / kg / Pa", "Q355B/6061/6082；125～280 Pa", "受控切换·已实装"],
            ["topology_envelope_locked", "总跨/总高/倾角/轨距", "总跨度、总高、4200 轨距", "mm / °", "18896/8632/32°/4200", "严格只读锁定"],
            ["member_section_type / var_mode", "多截面型谱与变截面模式", "圆管/H钢/槽钢、变截面", "—", "HREC/CTUBE/I/CHAN", "架构预留（拓展）"],
            ["chord_(root/tip)_section_spec", "变截面起/止端规格", "根段/外端截面", "mm", "b_{1}×h_{1}×t_{1} → b_{2}×h_{2}×t_{2}", "架构预留（拓展）"],
        ],
        col_widths_cm=[3.95, 2.70, 2.25, 1.30, 2.75, 2.55],
        font_pt=7.2,
        left_align_cols=[0, 1, 2, 4],
    )

    rewrite_para(
        find_p("式中第一行避免圆管内腔退化或工字/槽钢翼缘重叠"),
        "式中第一行面向预留的模板 C 接口避免圆管内腔退化或工字/槽钢翼缘重叠，第二至四行面向预留的模板 D1/D2 接口限定收窄比下限 "
        "η_{min} = 0.6 与单侧阶梯突变 ≤20 mm。此外，仅针对“不改变载荷与材料、以单纯减轻主弦自重为目标”的特定轻量化比选子任务，"
        "系统提供式（2-29）所示的单杆截面积非增可选启发式筛选偏好（而非普适设计可行性硬约束）：在提载强化或跨材料协同场景下"
        "（例如局部增大主弦截面同时通过走道板换铝实现整车净减重），该项筛选自动关闭，改由整车悬吊总重与第 3 章全项力学约束共同判定："
    )

    rewrite_para(
        find_p("为让同一组设计参数同步驱动三维实体模型与有限元分析模型"),
        "为让同一组设计参数同步驱动三维实体模型与有限元分析模型，系统采用两级解耦映射架构（见表 2-8 与图 2-10），通过受控构件"
        "注册组隔离上层语义解析与底层软件语法，避免大语言模型直接拼写 CAD 特征脚本或 APDL 命令流^[10,21]。在已实装的生产链路中，"
        "SolidWorks 侧依据构件注册表定向绑定 G1～G8 八结构域 113 种零件（451 个活动实例）的模板 A/B 尺寸与国标钢/铝 .sldmat "
        "材质库；ANSYS APDL 侧加载经 SHA-256 指纹锁定的审阅模板（4,758 个 BEAM188 梁单元 + 29 块 7,021 个显式 SHELL181 走道铺板），"
        "将八域几何与多材料常数定向注入并开展隔离批处理求解。对于概念拓展层面的多截面型谱（模板 C）与沿轴变截面（模板 D1/D2），"
        "表 2-8 与图 2-10 中同步给出了对应的 APDL 接口映射规范（SECTYPE, BEAM, CTUBE/I/CHAN 及 SECOFFSET/TAPER）作为架构预留，"
        "其与已实装功能的严格边界总结于表 2-10。"
    )

    rebuild_three_line_table(
        doc, find_tbl("受控构件组"),
        headers=["受控构件组", "所属域 / 模板", "SolidWorks 特征驱动方式", "ANSYS APDL 映射接口", "实现状态"],
        rows=[
            ["水平与斜段常规主弦杆", "G1/G2 · 模板 A", "外框草图驱动 b、h，向内薄壁拉伸驱动 t", "BEAM188 + HREC 截面占位符注入（SECDATA,H,B）", "已实装验证"],
            ["折线短弦杆与过渡短管", "G1/G2 · 模板 B", "独立写入外框 b、h 与式（2-22）派生内框 b_{i}、h_{i}", "归入对应主弦单元集同步更新", "已实装验证"],
            ["横向联系补偿方管", "G1/G2 · 长度联动", "上弦横管按式（2-23）调拉伸长；下横管同步截面", "维持两片桁架中心距 W_{c}=1350 mm", "已实装验证"],
            ["腹杆、端塔、门架、护栏、法兰", "G3/G4/G5/G7/G8", "按五/八域联动计划批量更新壁厚/翼缘/板厚", "同步注入 WEB_T/TOWER_T/PORTAL/GUARD/FLANGE", "已实装验证"],
            ["29 块走道铺板与斜梯踏步", "G6 · 铺板厚与换材", "同步驱动 11 种铺板（45 实例）厚与钢/铝材质库", "29 块显式 SHELL181 壳厚/E/ν/ρ 与 LC7 踩踏", "已实装验证"],
            ["圆管/H 型钢/槽钢拓展型材", "拓展 · 模板 C", "草图轮廓库切换与特征压缩开关（设计规范）", "SECTYPE, BEAM, CTUBE / I / CHAN（预留）", "架构预留"],
            ["悬臂分段阶梯/连续放样弦杆", "拓展 · 模板 D1/D2", "分段驱动或 S_{0}/S_{1} 底面共面薄壁放样（设计规范）", "多 SECNUM+SECOFFSET / TAPER（预留）", "架构预留"],
        ],
        col_widths_cm=[3.05, 2.25, 4.15, 4.30, 1.75],
        font_pt=7.4,
        left_align_cols=[0, 2, 3],
    )

    # Swap updated Fig 2-10 PNG inside docx!
    all_ps = doc.paragraphs
    cap2_10 = next(p for p in all_ps if (not is_toc(p)) and p.text.strip().startswith("图 2-10"))
    cap2_10_idx = [p._p for p in all_ps].index(cap2_10._p)
    replaced_210 = False
    for back in range(1, 5):
        cand = all_ps[cap2_10_idx - back]
        if cand._p.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip"):
            for child in list(cand._p):
                if child.tag != qn("w:pPr"):
                    cand._p.remove(child)
            cand.add_run().add_picture(FIG2_10_PNG, width=Cm(14.5))
            replaced_210 = True
            print(f"REPLACED EMBEDDED FIG 2-10 (offset -{back}) WITH UPDATED 600-DPI PNG!")
            break
    assert replaced_210, "Could not locate embedded Fig 2-10 picture paragraph!"

    rewrite_para(
        find_p("双软件参数更新完成后，须通过闭环反向读回核对排除隐蔽漂移"),
        "双软件参数更新完成后，须通过闭环反向读回核对排除隐蔽漂移。本文从杆件归组、截面尺寸、局部方向、边界接口、材料指标及"
        "质量/预留拓展核查六个维度建立一致性核验准则（见表 2-9）。三维读回核验要求第 i 项受控特征的设定目标值 x_{i}^{target} 与"
        "存盘后实测值 x_{i}^{c}、以及模板 B 双轮廓两向壁厚差均满足式（2-30）："
    )

    t29 = find_tbl("核对维度")
    t29_tail = rebuild_three_line_table(
        doc, t29,
        headers=["核对维度", "SolidWorks 实体模型基准", "ANSYS APDL 分析模型基准", "一致性校验判据"],
        rows=[
            ["杆件与结构域归组", "隔离副本路径、113 零件 / 451 活动实例", "G1～G8 梁单元集与 29 块 SHELL181 壳单元集", "受控构件按注册表严格一一对应"],
            ["截面与板厚尺寸", "外宽 b、外高 h、壁厚 t、内框 b_{i}/h_{i} 及板厚", "SHA-256 锁定审阅模板占位符与 SECDATA 注入", "式（2-30）读回偏差 ≤10^{−5} mm，壁厚差 ≤10^{−3} mm"],
            ["局部方向与强弱轴", "草图基准面、32° 杆轴及宽高朝向", "BEAM188 方向关键点与 SECDATA,H,B 强轴约定", "非等边矩形管主次轴惯性矩朝向严格一致"],
            ["边界接口与拓扑", "4200 mm 轨距安装面与 18 项顶层配合", "BC3 左铰右纵滑支承与 125/195/280 Pa 工况", "锁死 4200 mm 轨距与总跨/总高拓扑不变"],
            ["多材料属性同步", "113/113 活动零件国标钢/铝 .sldmat 材质库", "MP 材料常数（E、ν、ρ）与对应许用应力", "跨 6 方案实测质量拟合 R^{2} = 0.9936，0 失败"],
            ["预留拓展接口核查", "预留模板 C/D 轮廓与偏心规范（概念设计）", "预留 CTUBE/I/CHAN/TAPER 接口规范", "仅在显式启用拓展分支时激活，常规锁定模板 A/B"],
        ],
        col_widths_cm=[2.50, 4.10, 4.30, 4.60],
        font_pt=7.5,
        left_align_cols=[0, 1, 2, 3],
    )

    # Insert NEW Table 2-10 (Scope - Implementation - Evidence Matrix) & NEW Table 2-11 (Real End-to-End Walkthrough)
    p_scope = insert_body_after(
        doc, t29_tail,
        "为严格区分本章中已完成的工程实现、理论机理比选与架构预留拓展，避免结论超出实测证据边界，表 2-10 汇总了本章各项研究内容"
        "的实现状态与验证证据来源；进一步，为具象展示“目标尺寸 → 派生联动量 → SolidWorks 实机读回 → ANSYS APDL 同步赋值 → "
        "跨软件一致性核验”的全链路闭环过程，表 2-11 给出了本机 SolidWorks 2018 与 ANSYS 18.0 实际运行记录中的两组代表性参数变更实例"
        "（单域壁厚内缩方案 C1 与全 8 域扩廓换材强化方案 C4）。"
    )

    t210_tail = insert_three_line_table_after(
        doc, p_scope,
        caption="表 2-10 本章研究范围、工程实现状态与验证证据对照表",
        headers=["研究模块 / 内容项", "当前实现状态", "验证范围与具体证据来源", "论文中限定表述口径"],
        rows=[
            ["模板 A/B 闭口方/矩形管参数化（G1/G2）", "已完成实机软件实现", "SolidWorks 2018 隔离副本 C0～C5 重建 0 错（表 2-11 及第 5 章）", "核心工程实现成果"],
            ["G3～G8 多域协同与钢/铝多材料同步", "已完成实机软件实现", "113/113 零件材质同步 + 29 块 SHELL181 走道板耦合（第 3～5 章）", "核心工程实现成果"],
            ["统一语义参数字典与双软件映射读回", "已完成实机软件实现", "10^{−5} mm 读回容差、SHA-256 模板锁定、质量拟合 R^{2}=0.9936", "核心工程实现成果"],
            ["单管截面对比与桁架等效刚度推导", "理论解析计算", "式（2-3）～（2-9）、表 2-3；整车刚度留待第 3 章三维 FEA 检验", "严格区分单管 I_{x} 与整车响应"],
            ["多截面型谱（圆管/H钢/槽钢）与变截面对比", "理论机理比选", "式（2-10）～（2-14）、表 2-4、图 2-5（单杆弯曲/扭转概念对比）", "理论方案比选（未做整机验证）"],
            ["模板 C（多截面库）与模板 D1/D2（变截面）", "参数架构预留接口", "仅完成特征模板示意（图 2-7）与字典/接口定义，未接入实机批处理", "概念设计与架构预留拓展"],
        ],
        col_widths_cm=[3.75, 2.85, 5.35, 3.55],
        font_pt=7.5,
        left_align_cols=[0, 2, 3],
        page_break_before=True,
    )

    t211_tail = insert_three_line_table_after(
        doc, t210_tail,
        caption="表 2-11 基于实机记录的端到端参数变更与跨软件一致性验证实例（SolidWorks 2018 + ANSYS 18.0）",
        headers=["验证环节 / 物理指标", "母型基准 C0", "实例 1：壁厚内缩 C1（70×70×4）", "实例 2：全 8 域扩廓换材 C4（80×80×6+5083）"],
        rows=[
            ["目标变更指令", "70×70×5 / Q355B / 4 mm 钢板", "主弦与端柱壁厚 5→4 mm（外廓不变）", "主弦 80×80×6、腹杆/端塔 6 mm、5083 铝板 6 mm"],
            ["派生内框与横管补偿", "b_{i}=h_{i}=60 mm；L_{link}=1280 mm", "b_{i}=h_{i}=62 mm；L_{link}=1280 mm（不变）", "b_{i}=h_{i}=68 mm；L_{link}=1270 mm（W_{c}=1350 不变）"],
            ["SolidWorks 实机联动统计", "113 件 / 451 活动实例", "3 域 / 11 零件 / 32 实例 / 30 项尺寸", "8 域 / 67 零件 / 416 实例 / 104 项尺寸+门架肋"],
            ["重建特征错与材质读回", "0 装错 / 0 件错；113/113 通过", "0 装错 / 0 件错；113/113 通过（偏差 ≤10^{−5} mm）", "0 装错 / 0 件错；113/113 跨材通过（偏差 ≤10^{−5} mm）"],
            ["B-rep 干涉剥离净增量 ΔV_{net}", "基线 0.00 cm^{3}（剥离 OEM 重复管）", "−6.17 cm^{3}（严格零新增干涉）", "+710.21 cm^{3}（占整车体积 0.084%，焊口修切余量）"],
            ["SolidWorks 实测总装重 (kg)", "6526.86（净实体 6439.66）", "6312.94（相对母型 −3.28%）", "6659.22（相对母型 +2.03%）"],
            ["ANSYS 整车 / 悬吊质量 (kg)", "6086.34 / 5587.65", "5841.69（−4.02%）/ 5343.00", "6406.77（+5.26%）/ 5854.10"],
            ["ANSYS LC2 应力 / 挠度 / f_{1}", "111.46 MPa / 15.20 mm / 1.271 Hz", "115.20 MPa / 16.71 mm / 1.230 Hz（合规）", "117.83 MPa / 15.25 mm / 1.389 Hz（合规）"],
            ["双软件减重趋势偏差", "0.00 pp（跨 6 方案 R^{2}=0.9936）", "0.74 个百分点（高度一致）", "3.23 个百分点（恒定附件偏置一致）"],
        ],
        col_widths_cm=[3.55, 3.20, 4.10, 4.65],
        font_pt=7.3,
        left_align_cols=[0, 1, 2, 3],
        note="注：数据直接提取自本机实测审计日志 sw_cad_rebuild_matrix.csv；C4 方案中 B-rep 总增量 +2635.69 cm^{3} 的 73.1%（+1925.47 cm^{3}）源于原始母版重复管壁厚 5→6 mm 放大，剥离后真实改型净增量仅 +710.21 cm^{3}（详见第 5 章）。",
    )

    # ==========================================================================
    # FIX 11: §2.5 Chapter Summary (Align stiffness, 4-basis mass, scope, 6-ch arc)
    # ==========================================================================
    rewrite_para(
        find_p("本章围绕跨江特大桥单层不可伸缩轨行式桥梁检查车工程样机，完成了总体构型"),
        "本章围绕跨江特大桥单层不可伸缩轨行式桥梁检查车工程样机，完成了总体构型力学分析、SolidWorks 参数化三维建模及跨软件"
        "统一参数体系构建。结合样机、施工总图与行业规范，确定了总跨度 18896 mm、总高 8632 mm、双门架轨距 4200 mm、斜桁架倾角 32°、"
        "额定活载 1600 kg 及 4×0.8 kW 驱动的母型基准，厘清了纯钢骨架估算（≈4500 kg，ANSYS 4473.70 kg）、ANSYS 悬吊主体（5587.65 kg）、"
        "含门架整车（6086.34 kg）与 SolidWorks 净实体（6439.66 kg）四口径质量关系并在稳态条件下验证了运行功率储备（0.91 kW ≪ 3.20 kW）；"
        "推导并核验了矩形管等截面及多截面/变截面理论特性，严格区分了单管抗弯惯性矩 I_{x}（80×80×4 方案减重 6.5%、单管 I_{x} 增 27.5%、"
        "长细比降至 48.3）、理想铰接桁架组合惯性矩 I_{eq}（微降 6.42%）与整车三维有限元实际刚度三个层级；按空间刚架混合单位载荷虚功法"
        "建立了无重复计入的挠度校核式，统一了 125 Pa（6 级）工作计算风压、20 mm 折线法兰、抗倾覆及走道铺板 3.5 kN 局部踩踏等完整控制准则。"
    )

    rewrite_para(
        find_p("三维建模与参数映射方面，针对 7 套子装、113 种零件与 714 个实例"),
        "三维建模与参数映射方面，针对 7 套子装、113 种独立结构零件（451 个活动结构实体实例，特征树 714 条目），在 SolidWorks 中"
        "实装了闭口方/矩形管等截面模板 A/B、内框显式解算与保持轴线中心距 W_{c}=1350 mm 不变的横管补偿方程，同步打通了 G1～G8 八结构域"
        "与钢/铝多材料协同映射，并以概念设计形式预留了多截面（模板 C）与变截面（模板 D1/D2）架构拓展接口；构建了语义域—执行域—"
        "实机离散装配验证集—力学合规解集四级边界体系，并通过 C1/C4 等实机端到端参数变更闭环验证了双软件 10^{−5} mm 读回精度与 "
        "R^{2} = 0.9936 的质量一致性，为第 3 章结构力学与约束边界分析、第 4 章物理引导代理模型与大模型协同智能设计以及第 5 章原型"
        "系统多场景工程验证奠定了可靠底座。"
    )

    # ==========================================================================
    # APPEND 3 REAL STANDARDS REFS [25]-[27] STRICTLY AT END OF 本章参考文献!
    # ==========================================================================
    last_ref = next(p for p in doc.paragraphs if (not is_toc(p)) and p.text.strip().startswith("[24]"))
    extra_refs = [
        "[25] 中华人民共和国国家质量监督检验检疫总局, 中国国家标准化管理委员会. 结构用冷弯空心型钢: GB/T 6728—2017[S]. 北京: 中国标准出版社, 2017.",
        "[26] 中华人民共和国建设部. 铝合金结构设计规范: GB 50429—2007[S]. 北京: 中国计划出版社, 2007.",
        "[27] 中华人民共和国国家质量监督检验检疫总局, 中国国家标准化管理委员会. 一般工业用铝及铝合金板、带材 第2部分: 力学性能: GB/T 3880.2—2012[S]. 北京: 中国标准出版社, 2012.",
    ]
    cur_ref = last_ref._p
    for ref_txt in extra_refs:
        pr = doc.add_paragraph()
        pr.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        pr.paragraph_format.left_indent = Pt(21)
        pr.paragraph_format.first_line_indent = Pt(-21)
        pr.paragraph_format.line_spacing = Pt(13.8)
        pr.paragraph_format.space_before = Pt(0)
        pr.paragraph_format.space_after = Pt(0.8)
        rr = pr.add_run(ref_txt)
        set_run_font(rr, cn_font="宋体", en_font="Times New Roman", size_pt=9.0)
        cur_ref.addnext(pr._p)
        cur_ref = pr._p

    # ==========================================================================
    # STRICT INTEGRITY ASSERTIONS
    # ==========================================================================
    for p in doc.paragraphs:
        if is_toc(p):
            continue
        for bad in ("_{", "^{", "`", "^["):
            assert bad not in p.text, f"Stray markup {bad!r} in para: {p.text[:80]}"
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                for bad in ("_{", "^{", "`", "^["):
                    assert bad not in cell.text, f"Stray markup {bad!r} in cell: {cell.text[:80]}"
                for cp in cell.paragraphs:
                    for kn in cp._p.findall(f".//{qn('w:keepNext')}"):
                        kn.getparent().remove(kn)

    # Verify strict 30 equations, 10 figures, 11 tables!
    eqs_got = []
    for t in doc.tables:
        if len(t.columns) == 3:
            for row in t.rows:
                s = row.cells[2].text.strip()
                if re.fullmatch(r"（2-\d+）", s):
                    eqs_got.append(s)
    assert eqs_got == [f"（2-{i}）" for i in range(1, 31)], f"Eq mismatch: {eqs_got}"

    figs_got, tbls_got = [], []
    for p in doc.paragraphs:
        if is_toc(p):
            continue
        s = p.text.strip()
        if p.alignment == WD_ALIGN_PARAGRAPH.CENTER and len(s) < 90:
            mf = re.match(r"^(图 2-\d+)\s", s)
            if mf:
                figs_got.append(mf.group(1))
            mt = re.match(r"^(表 2-\d+)\s", s)
            if mt:
                tbls_got.append(mt.group(1))
    assert figs_got == [f"图 2-{i}" for i in range(1, 11)], f"Fig mismatch: {figs_got}"
    assert tbls_got == [f"表 2-{i}" for i in range(1, 12)], f"Tbl mismatch: {tbls_got}"

    doc.save(DOCX_PATH)
    print(f"SAVED REVISED CHAPTER 2 -> {DOCX_PATH}")
    print(f"  Verified: {len(figs_got)} figs, {len(tbls_got)} tables, {len(eqs_got)} OMML eqs, 27 refs")

    # ==========================================================================
    # REFRESH TOC VIA WORD COM & EXPORT PDF + CONTACT SHEETS
    # ==========================================================================
    os.makedirs(PAGE_PNG_DIR, exist_ok=True)
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(os.path.abspath(DOCX_PATH))
        if wdoc.TablesOfContents.Count >= 1:
            wdoc.TablesOfContents(1).Update()
            wdoc.TablesOfContents(1).Range.Font.Reset()
            wdoc.TablesOfContents(1).Update()
        wdoc.Repaginate()
        total_pages = wdoc.ComputeStatistics(2)
        wdoc.Save()
        wdoc.ExportAsFixedFormat(OutputFileName=os.path.abspath(PDF_PATH), ExportFormat=17)
        wdoc.Close(False)
        print(f"WORD COM TOC UPDATED & PDF EXPORTED -> {PDF_PATH} (pages={total_pages})")
    finally:
        word.Quit()

    pdf = fitz.open(PDF_PATH)
    n_pages = len(pdf)
    for old_f in os.listdir(PAGE_PNG_DIR):
        if old_f.endswith(".png"):
            os.remove(os.path.join(PAGE_PNG_DIR, old_f))
    page_paths = []
    for idx in range(n_pages):
        out_p = os.path.join(PAGE_PNG_DIR, f"page_{idx+1:02d}.png")
        pdf[idx].get_pixmap(dpi=130).save(out_p)
        page_paths.append(out_p)
    pdf.close()

    for start in range(0, n_pages, 8):
        batch = page_paths[start:start + 8]
        imgs = [Image.open(p).convert("RGB") for p in batch]
        tw, th = 540, int(540 * imgs[0].height / imgs[0].width)
        pad = 16
        canvas = Image.new("RGB", (4 * tw + 5 * pad, 2 * th + 3 * pad), (235, 238, 242))
        draw = ImageDraw.Draw(canvas)
        for k, im in enumerate(imgs):
            r, c = divmod(k, 4)
            x0, y0 = pad + c * (tw + pad), pad + r * (th + pad)
            canvas.paste(im.resize((tw, th), Image.Resampling.LANCZOS), (x0, y0))
            draw.rectangle([x0 - 1, y0 - 1, x0 + tw, y0 + th], outline=(80, 80, 80), width=1)
        sp = os.path.join(PAGE_PNG_DIR, f"sheet_{start//8 + 1:02d}_p{start+1:02d}-{start+len(batch):02d}.png")
        canvas.save(sp)
        print("  SHEET ->", sp)


if __name__ == "__main__":
    main()
