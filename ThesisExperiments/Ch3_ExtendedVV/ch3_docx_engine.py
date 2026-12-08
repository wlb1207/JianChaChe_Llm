# -*- coding: utf-8 -*-
"""
WHUT Master's Thesis Chapter 3 Word Builder Engine.
Clones exact page setup, margins, TOC section, headers/footers, and Heading 1/2/3
styles from Chapter 2 (`第2章_完整增强定稿版.docx`) so Chapter 3 matches 100%.
"""
import os
import re
import shutil
import zipfile
from lxml import etree
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

BLACK = RGBColor(0, 0, 0)
TOKEN_RE = re.compile(r"(\^\[[^\]]+\]|_\{[^}]+\}|\^\{[^}]+\})")


# ==================== FONT & RICH INLINE MARKUP ====================
def set_run_font(run, cn_font="宋体", en_font="Times New Roman", size_pt=12,
                 bold=False, italic=False, color=BLACK):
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


def append_rich_runs(p, text, size_pt=12, cn_font="宋体", en_font="Times New Roman",
                     bold=False, color=BLACK):
    tokens = TOKEN_RE.split(text)
    for idx, tok in enumerate(tokens):
        if not tok:
            continue
        if tok.startswith("^[") and tok.endswith("]"):
            r = p.add_run(tok[1:])
            r.font.superscript = True
            set_run_font(r, cn_font=cn_font, en_font=en_font,
                         size_pt=max(8.5, size_pt - 1.5), bold=bold, color=color)
        elif tok.startswith("_{") and tok.endswith("}"):
            r = p.add_run("\u2060" + tok[2:-1])
            r.font.subscript = True
            set_run_font(r, cn_font=cn_font, en_font=en_font,
                         size_pt=size_pt, bold=bold, color=color)
        elif tok.startswith("^{") and tok.endswith("}"):
            r = p.add_run("\u2060" + tok[2:-1])
            r.font.superscript = True
            set_run_font(r, cn_font=cn_font, en_font=en_font,
                         size_pt=size_pt, bold=bold, color=color)
        else:
            r = p.add_run(tok)
            set_run_font(r, cn_font=cn_font, en_font=en_font,
                         size_pt=size_pt, bold=bold, color=color)


def set_cell_margins(cell, top=24, bottom=24, left=34, right=34):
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


# ==================== NATIVE WORD OMML MATH HELPERS ====================
def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def mr(txt, italic=True):
    sty = "" if italic else '<m:rPr><m:sty m:val="p"/></m:rPr>'
    return (
        f'<m:r>{sty}<w:rPr>'
        f'<w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math" w:eastAsia="宋体"/>'
        f'<w:sz w:val="22"/></w:rPr><m:t>{_esc(txt)}</m:t></m:r>'
    )


def msub(base_xml, sub_xml):
    return f'<m:sSub><m:e>{base_xml}</m:e><m:sub>{sub_xml}</m:sub></m:sSub>'


def msup(base_xml, sup_xml):
    return f'<m:sSup><m:e>{base_xml}</m:e><m:sup>{sup_xml}</m:sup></m:sSup>'


def msubsup(base_xml, sub_xml, sup_xml):
    return f'<m:sSubSup><m:e>{base_xml}</m:e><m:sub>{sub_xml}</m:sub><m:sup>{sup_xml}</m:sup></m:sSubSup>'


def mfrac(num_xml, den_xml):
    return f'<m:f><m:num>{num_xml}</m:num><m:den>{den_xml}</m:den></m:f>'


def msqrt(body_xml):
    return f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{body_xml}</m:e></m:rad>'


def mdelim(body_xml, beg="(", end=")"):
    return (
        f'<m:d><m:dPr><m:begChr m:val="{_esc(beg)}"/><m:endChr m:val="{_esc(end)}"/>'
        f'<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
        f'<w:sz w:val="22"/></w:rPr></m:ctrlPr></m:dPr><m:e>{body_xml}</m:e></m:d>'
    )


def mnary(chr_sym, sub_xml, sup_xml, body_xml):
    return (
        f'<m:nary><m:naryPr><m:chr m:val="{_esc(chr_sym)}"/><m:limLoc m:val="subSup"/>'
        f'<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
        f'<w:sz w:val="22"/></w:rPr></m:ctrlPr></m:naryPr>'
        f'<m:sub>{sub_xml}</m:sub><m:sup>{sup_xml}</m:sup><m:e>{body_xml}</m:e></m:nary>'
    )


def mbrace_cases(line_xmls):
    rows = "".join(f'<m:e>{lx}</m:e>' for lx in line_xmls)
    return (
        '<m:d><m:dPr><m:begChr m:val="{"/><m:endChr m:val=""/>'
        '<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
        '<w:sz w:val="22"/></w:rPr></m:ctrlPr></m:dPr>'
        f'<m:e><m:eqArr>{rows}</m:eqArr></m:e></m:d>'
    )


# ==================== DOCUMENT BUILDER CLASS ====================
class WhutChapterDoc:
    def __init__(self, template_docx, chapter_header_text):
        self.doc = Document(template_docx)
        body = self.doc.element.body

        # Find the first paragraph containing <w:sectPr> (end of Sec 0 TOC page)
        toc_break_idx = None
        for idx, el in enumerate(body):
            if el.tag == qn("w:p") and el.find(f".//{qn('w:sectPr')}") is not None:
                toc_break_idx = idx
                break
        if toc_break_idx is None:
            raise RuntimeError("Could not find TOC section break in Chapter 2 template.")

        # Remove all body elements AFTER toc_break_idx except final body-level <w:sectPr>
        to_remove = []
        for idx in range(toc_break_idx + 1, len(body)):
            el = body[idx]
            if el.tag == qn("w:sectPr"):
                continue
            to_remove.append(el)
        for el in to_remove:
            body.remove(el)

        # Update Section 1 header text while preserving exact font, border, and alignment
        sec1 = self.doc.sections[1]
        hdr_p = sec1.header.paragraphs[0]
        if hdr_p.runs:
            hdr_p.runs[0].text = chapter_header_text
            for extra_r in hdr_p.runs[1:]:
                extra_r.text = ""
        else:
            r = hdr_p.add_run(chapter_header_text)
            set_run_font(r, cn_font="宋体", en_font="Times New Roman", size_pt=10.5)

        self.fig_count = 0
        self.tbl_count = 0
        self.eq_count = 0

    def add_h1(self, text, page_break_before=False):
        p = self.doc.add_paragraph(style="Heading 1")
        if page_break_before:
            p.paragraph_format.page_break_before = True
        p.add_run(text)
        return p

    def add_h2(self, text):
        p = self.doc.add_paragraph(style="Heading 2")
        p.add_run(text)
        return p

    def add_h3(self, text):
        p = self.doc.add_paragraph(style="Heading 3")
        p.add_run(text)
        return p

    def add_body(self, text, size_pt=12, line_pt=19.0, space_after=0.7, indent=True):
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing = Pt(line_pt)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(space_after)
        p.paragraph_format.first_line_indent = Pt(24) if indent else Pt(0)
        append_rich_runs(p, text, size_pt=size_pt)
        return p

    def add_figure(self, img_path, caption_text, width_cm=14.8):
        if not os.path.exists(img_path):
            raise FileNotFoundError(f"Figure not found: {img_path}")
        self.fig_count += 1
        p_img = self.doc.add_paragraph()
        p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_img.paragraph_format.space_before = Pt(4)
        p_img.paragraph_format.space_after = Pt(1.5)
        p_img.paragraph_format.first_line_indent = Pt(0)
        p_img.paragraph_format.keep_with_next = True
        p_img.add_run().add_picture(img_path, width=Cm(width_cm))

        p_cap = self.doc.add_paragraph()
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_before = Pt(1)
        p_cap.paragraph_format.space_after = Pt(4)
        p_cap.paragraph_format.first_line_indent = Pt(0)
        append_rich_runs(p_cap, caption_text, size_pt=10.5)
        return p_cap

    def add_table(self, caption, headers, rows, col_widths_cm, font_pt=8.2,
                  left_align_cols=None, note=None, page_break_before=False, compact=False):
        self.tbl_count += 1
        left_align_cols = set(left_align_cols or [])

        p_cap = self.doc.add_paragraph()
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_before = Pt(3 if compact else 5)
        p_cap.paragraph_format.space_after = Pt(1.5 if compact else 2)
        p_cap.paragraph_format.first_line_indent = Pt(0)
        p_cap.paragraph_format.keep_with_next = True
        if page_break_before:
            p_cap.paragraph_format.page_break_before = True
        append_rich_runs(p_cap, caption, size_pt=10.5)

        tbl = self.doc.add_table(rows=1 + len(rows), cols=len(headers))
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
        tblGrid = tbl._tbl.find(qn("w:tblGrid"))
        if tblGrid is not None:
            for gcol, w_cm in zip(tblGrid.findall(qn("w:gridCol")), col_widths_cm):
                gcol.set(qn("w:w"), str(int(round(w_cm * 566.929))))

        hdr_row = tbl.rows[0]
        trPr = hdr_row._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:tblHeader"))
        trPr.append(OxmlElement("w:cantSplit"))
        for j, htext in enumerate(headers):
            cell = hdr_row.cells[j]
            cell.width = Cm(col_widths_cm[j])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(cell, top=30, bottom=30, left=28, right=28)
            cell._tc.get_or_add_tcPr().append(parse_xml(f'''
                <w:tcBorders {nsdecls("w")}>
                    <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
                </w:tcBorders>
            '''))
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0.5)
            p.paragraph_format.space_after = Pt(0.5)
            p.paragraph_format.line_spacing = Pt(11.4)
            p.paragraph_format.keep_with_next = False
            append_rich_runs(p, htext, size_pt=font_pt, bold=True)

        for i, rdata in enumerate(rows):
            row = tbl.rows[i + 1]
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for j, val in enumerate(rdata):
                cell = row.cells[j]
                cell.width = Cm(col_widths_cm[j])
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                set_cell_margins(cell, top=14 if compact else 22, bottom=14 if compact else 22, left=28, right=28)
                p = cell.paragraphs[0]
                p.alignment = (WD_ALIGN_PARAGRAPH.LEFT if j in left_align_cols
                               else WD_ALIGN_PARAGRAPH.CENTER)
                p.paragraph_format.space_before = Pt(0.2 if compact else 0.5)
                p.paragraph_format.space_after = Pt(0.2 if compact else 0.5)
                p.paragraph_format.line_spacing = Pt(10.6 if compact else 11.4)
                p.paragraph_format.keep_with_next = False
                append_rich_runs(p, str(val), size_pt=font_pt)

        if note:
            p_note = self.doc.add_paragraph()
            p_note.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_note.paragraph_format.space_before = Pt(1.5)
            p_note.paragraph_format.space_after = Pt(4)
            p_note.paragraph_format.line_spacing = Pt(13.0)
            p_note.paragraph_format.first_line_indent = Pt(0)
            append_rich_runs(p_note, note, size_pt=9.0)
        else:
            # Small spacing paragraph to separate table from next paragraph cleanly
            p_sp = self.doc.add_paragraph()
            p_sp.paragraph_format.space_before = Pt(0)
            p_sp.paragraph_format.space_after = Pt(2)
            p_sp.paragraph_format.line_spacing = Pt(4)
        return tbl

    def add_eq(self, eq_rows):
        """eq_rows: list of (omml_inner_xml, eq_num_str), e.g. [(..., '3-1')]."""
        tbl = self.doc.add_table(rows=len(eq_rows), cols=3)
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
            self.eq_count += 1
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
        return tbl

    def add_references(self, ref_list):
        h = self.add_h1("本章参考文献", page_break_before=True)
        h.paragraph_format.space_before = Pt(4)
        h.paragraph_format.space_after = Pt(8)
        for ref_txt in ref_list:
            pr = self.doc.add_paragraph()
            pr.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            pr.paragraph_format.left_indent = Pt(21)
            pr.paragraph_format.first_line_indent = Pt(-21)
            pr.paragraph_format.line_spacing = Pt(14.8)
            pr.paragraph_format.space_before = Pt(0)
            pr.paragraph_format.space_after = Pt(1.5)
            rr = pr.add_run(ref_txt)
            set_run_font(rr, cn_font="宋体", en_font="Times New Roman", size_pt=9.5)

    def verify_and_save(self, out_docx, expected_figs, expected_tbls, expected_eqs):
        def _is_toc(p):
            sn = p.style.name if p.style else ""
            return sn.startswith("TOC") or sn.startswith("toc")

        for p in self.doc.paragraphs:
            if _is_toc(p):
                continue
            for bad in ("_{", "^{", "`", "^["):
                assert bad not in p.text, f"Stray markup {bad!r} in para: {p.text[:80]}"

        for t in self.doc.tables:
            for row in t.rows:
                for cell in row.cells:
                    for bad in ("_{", "^{", "`", "^["):
                        assert bad not in cell.text, f"Stray markup {bad!r} in cell: {cell.text[:80]}"
                    for cp in cell.paragraphs:
                        for kn in cp._p.findall(f".//{qn('w:keepNext')}"):
                            kn.getparent().remove(kn)

        got_figs, got_tbls, got_eqs = [], [], []
        for p in self.doc.paragraphs:
            if _is_toc(p):
                continue
            s = p.text.strip()
            if p.alignment == WD_ALIGN_PARAGRAPH.CENTER and len(s) < 90:
                mf = re.match(r"^(图 3-\d+)\s", s)
                if mf:
                    got_figs.append(mf.group(1))
                mt = re.match(r"^(表 3-\d+)\s", s)
                if mt:
                    got_tbls.append(mt.group(1))
        for t in self.doc.tables:
            if len(t.columns) == 3:
                for row in t.rows:
                    s = row.cells[2].text.strip()
                    if re.fullmatch(r"（3-\d+）", s):
                        got_eqs.append(s)

        exp_f = [f"图 3-{i}" for i in range(1, expected_figs + 1)]
        exp_t = [f"表 3-{i}" for i in range(1, expected_tbls + 1)]
        exp_e = [f"（3-{i}）" for i in range(1, expected_eqs + 1)]
        assert got_figs == exp_f, f"Figure mismatch:\nGot: {got_figs}\nExp: {exp_f}"
        assert got_tbls == exp_t, f"Table mismatch:\nGot: {got_tbls}\nExp: {exp_t}"
        assert got_eqs == exp_e, f"Equation mismatch:\nGot: {got_eqs}\nExp: {exp_e}"

        os.makedirs(os.path.dirname(out_docx), exist_ok=True)
        self.doc.save(out_docx)
        print(f"SAVED & VERIFIED DOCX -> {out_docx}")
        print(f"  Verified: {len(got_figs)} figs, {len(got_tbls)} tables, {len(got_eqs)} OMML eqs")


def refresh_toc_and_export_pdf(docx_path, pdf_path, page_png_dir):
    import win32com.client as win32
    import fitz
    from PIL import Image, ImageDraw

    os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
    os.makedirs(page_png_dir, exist_ok=True)

    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(os.path.abspath(docx_path))
        if wdoc.TablesOfContents.Count >= 1:
            wdoc.TablesOfContents(1).Update()
            wdoc.TablesOfContents(1).Range.Font.Reset()
            wdoc.TablesOfContents(1).Update()
        wdoc.Repaginate()
        total_pages = wdoc.ComputeStatistics(2)
        wdoc.Save()
        wdoc.ExportAsFixedFormat(OutputFileName=os.path.abspath(pdf_path), ExportFormat=17)
        wdoc.Close(False)
        print(f"WORD COM TOC UPDATED & PDF EXPORTED -> {pdf_path} (pages={total_pages})")
    finally:
        word.Quit()

    pdf = fitz.open(pdf_path)
    n_pages = len(pdf)
    for old_f in os.listdir(page_png_dir):
        if old_f.endswith(".png"):
            os.remove(os.path.join(page_png_dir, old_f))
    page_paths = []
    for idx in range(n_pages):
        out_p = os.path.join(page_png_dir, f"page_{idx+1:02d}.png")
        pdf[idx].get_pixmap(dpi=130).save(out_p)
        page_paths.append(out_p)
    pdf.close()

    # Build 4x2 contact sheets (8 pages per sheet) for fast visual QA
    sheet_paths = []
    for start in range(0, n_pages, 8):
        batch = page_paths[start:start + 8]
        imgs = [Image.open(p).convert("RGB") for p in batch]
        tw, th = 540, int(540 * imgs[0].height / imgs[0].width)
        cols, rows = 4, 2
        pad = 16
        canvas = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad),
                           (235, 238, 242))
        draw = ImageDraw.Draw(canvas)
        for k, im in enumerate(imgs):
            r, c = divmod(k, cols)
            x0 = pad + c * (tw + pad)
            y0 = pad + r * (th + pad)
            resized = im.resize((tw, th), Image.Resampling.LANCZOS)
            canvas.paste(resized, (x0, y0))
            draw.rectangle([x0 - 1, y0 - 1, x0 + tw, y0 + th], outline=(80, 80, 80), width=1)
        sp = os.path.join(page_png_dir, f"sheet_{start//8 + 1:02d}_p{start+1:02d}-{start+len(batch):02d}.png")
        canvas.save(sp)
        sheet_paths.append(sp)

    # Character count summary (body + tables, excluding TOC & equation numbers)
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(docx_path) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    body = root.find(f"{W}body")
    tot_ch, tot_cn = 0, 0
    in_b = False
    for el in body:
        tag = el.tag.split("}")[-1]
        t = "".join(el.itertext()).strip()
        if tag == "p":
            if t.startswith("第三章"):
                in_b = True
                continue
            if not in_b:
                continue
            if t.startswith("本章参考文献"):
                break
            tot_ch += len(t)
            tot_cn += len(re.findall(r"[\u4e00-\u9fff]", t))
        elif tag == "tbl" and in_b:
            if not re.search(r"（3-\d+）$", t):
                tot_ch += len(t)
                tot_cn += len(re.findall(r"[\u4e00-\u9fff]", t))
    print(f"CHAPTER 3 STATS: {tot_ch:,} chars ({tot_cn:,} Chinese chars), {n_pages} PDF pages, {len(sheet_paths)} contact sheets")
    return n_pages, sheet_paths
