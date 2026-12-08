"""Fix Ch.3 Round-3 >80% blank pages (Table 3-13 & Table 3-14 keep_with_next/page_break)
and tiny orphan-char wraps in Table 3-8 & Table 3-10, refresh TOC, and export PDF."""
from __future__ import annotations

from pathlib import Path
import docx
import fitz
import win32com.client as win32

CH3_DOCX = Path(r"E:\毕业论文\02已写论文\第三章\第3章_结构力学分析与多维约束边界研究_初版.docx")
OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_round3_codex")


def clear_kwn_table(tbl) -> None:
    """Keep header glued to first data row, allow normal page flow after table."""
    for ri, row in enumerate(tbl.rows):
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.page_break_before = False
                p.paragraph_format.keep_with_next = (ri == 0)


def main() -> None:
    doc = docx.Document(str(CH3_DOCX))

    # 1. Fix Table 3-13 and Table 3-14 captions & notes (clear page_break_before and chained keep_with_next)
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t.startswith("表 3-13") or t.startswith("表 3-14"):
            p.paragraph_format.page_break_before = False
            p.paragraph_format.keep_with_next = True
            print(f"Caption P{i}: cleared page_break_before, kept keep_with_next=True")
        elif t.startswith("注：*按线性应力幅比例外推") or t.startswith("为衔接第 4 章"):
            p.paragraph_format.page_break_before = False
            p.paragraph_format.keep_with_next = False
        elif t.startswith("（4）模态与一阶热点疲劳初筛"):
            p.paragraph_format.keep_with_next = False

    # 2. Clear excessive keep_with_next on Table 3-13 & Table 3-14 rows, and fix 2 tiny wraps
    for tbl in doc.tables:
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "FAT90" in joined and "3.46 / 2.77" in joined:
            clear_kwn_table(tbl)
            print("Cleared row keep_with_next on Table 3-13")
        elif "PI-GP 门禁" in joined and "P16" in joined:
            clear_kwn_table(tbl)
            print("Cleared row keep_with_next on Table 3-14")
        elif "GAP_04" in joined and "OAT_07" in joined:
            for r in tbl.rows:
                if "GAP_04" in r.cells[0].text:
                    for run in r.cells[0].paragraphs[0].runs:
                        if "滨海重腐蚀" in run.text:
                            run.text = run.text.replace("滨海重腐蚀（80×6+5083 · 2.2t）", "滨海腐蚀（80×6+5083·2.2t）")
                    print("Tightened GAP_04 col 0 label")
        elif "B2_ST_70×4_P4" in joined:
            for r in tbl.rows:
                if "B2_ST_70×4_P4" in r.cells[0].text:
                    for run in r.cells[-1].paragraphs[0].runs:
                        if "钢板组最轻完全可行角点" in run.text:
                            run.text = run.text.replace("钢板组最轻完全可行角点", "钢板组最轻完全可行解")
                    print("Tightened Table 3-10 B2_ST_70x4_P4 label")

    doc.save(str(CH3_DOCX))

    pdf_path = OUT_QA / "ch3_round3_fixed.pdf"
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(str(CH3_DOCX.resolve()), ReadOnly=False)
        for toc in wdoc.TablesOfContents:
            toc.Update()
        wdoc.Fields.Update()
        wdoc.Repaginate()
        wdoc.Save()
        wdoc.SaveAs2(str(pdf_path.resolve()), FileFormat=17)
        wdoc.Close(False)
    finally:
        word.Quit()

    pdf = fitz.open(str(pdf_path))
    print(f"CH3 FIXED PDF: {len(pdf)} pages")
    for i, page in enumerate(pdf):
        lines = [l.strip() for l in page.get_text("text").splitlines() if l.strip()]
        print(f"  P{i+1:02d} (lines={len(lines):2d}, chars={sum(len(l) for l in lines):4d}): {(lines[0][:50] if lines else 'BLANK')} || {(lines[-1][:45] if lines else '')}")
    # Render Table 3-5 (p.9), Table 3-8 (p.14), Table 3-10 (p.18), and last 6 pages for QA
    for pno in sorted(set([9, 14, 18] + list(range(max(1, len(pdf) - 5), len(pdf) + 1)))):
        if pno <= len(pdf):
            pdf[pno - 1].get_pixmap(dpi=135).save(str(OUT_QA / f"ch3fix_p{pno:02d}.png"))
    pdf.close()


if __name__ == "__main__":
    main()
