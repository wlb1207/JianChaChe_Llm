"""
Surgically replace ONLY the 4 self-drawn architecture figures (Fig 1-8, Fig 1-9,
Fig 2-8, Fig 2-10) in Ch.1 and Ch.2 final .docx manuscripts with the newly
rendered 600-DPI top-journal monochrome (transparent black-border) PNGs,
preserving original inline image width & paragraph formatting, then export PDFs
via Word COM (DispatchEx) and render the affected pages for final Visual QA.
"""
from __future__ import annotations

from pathlib import Path
import docx
from docx.shared import Emu, Cm
import fitz
import win32com.client as win32

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP_NS = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"

CH1_DOCX = Path(r"E:\毕业论文\02已写论文\第一章\第一章_绪论——final.docx")
CH2_DOCX = Path(r"E:\毕业论文\02已写论文\第二章\第2章_完整增强定稿版.docx")

CH1_PNG = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI")
CH2_PNG = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI")

OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_bw_embedded")
OUT_QA.mkdir(parents=True, exist_ok=True)


def swap_figures(docx_path: Path, mapping: dict[str, Path]) -> list[str]:
    doc = docx.Document(str(docx_path))
    logs: list[str] = []
    matched = set()
    for i, p in enumerate(doc.paragraphs):
        txt = p.text.strip()
        for prefix, img_path in mapping.items():
            if txt.startswith(prefix) and prefix not in matched:
                # Search immediately preceding non-empty image paragraph (i-1 or i-2)
                img_para = None
                orig_cx = None
                for k in (i - 1, i - 2):
                    if k < 0:
                        continue
                    cand = doc.paragraphs[k]
                    extents = cand._element.findall(f".//{WP_NS}extent")
                    if extents:
                        img_para = cand
                        cx_attr = extents[0].get("cx")
                        if cx_attr and cx_attr.isdigit():
                            orig_cx = int(cx_attr)
                        break
                if img_para is None:
                    raise RuntimeError(f"Could not locate picture paragraph above caption: {txt[:50]}")
                # Clear existing runs/drawings in img_para while preserving pPr (alignment, spacing, keep_with_next)
                for child in list(img_para._element):
                    if child.tag != f"{W_NS}pPr":
                        img_para._element.remove(child)
                run = img_para.add_run()
                width = Emu(orig_cx) if orig_cx else Cm(15.0)
                run.add_picture(str(img_path), width=width)
                matched.add(prefix)
                logs.append(f"SWAPPED {prefix} (width={width.cm:.2f} cm) <- {img_path.name}")
                break
    missing = set(mapping.keys()) - matched
    if missing:
        raise RuntimeError(f"Missing captions in {docx_path.name}: {missing}")
    doc.save(str(docx_path))
    return logs


def export_pdf_and_extract_fig_pages(docx_path: Path, pdf_path: Path, prefixes: list[str], tag: str) -> None:
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        doc = word.Documents.Open(str(docx_path.resolve()), ReadOnly=False)
        doc.Fields.Update()
        doc.Repaginate()
        doc.SaveAs2(str(pdf_path.resolve()), FileFormat=17)
        doc.Close(False)
    finally:
        word.Quit()

    pdf = fitz.open(str(pdf_path))
    print(f"{tag}: {pdf_path.name} -> {len(pdf)} pages")
    rendered = set()
    for pno in range(len(pdf)):
        text = pdf[pno].get_text("text")
        for pref in prefixes:
            # Match both '图 1-8' and '图1-8'
            if pref in text or pref.replace(" ", "") in text:
                if pno not in rendered:
                    pix = pdf[pno].get_pixmap(dpi=150)
                    out_png = OUT_QA / f"{tag}_p{pno + 1:02d}.png"
                    pix.save(str(out_png))
                    print(f"  Rendered {out_png.name} (matched {pref})")
                    rendered.add(pno)
    pdf.close()


def main() -> None:
    ch1_map = {
        "图 1-8": CH1_PNG / "图1-8_双任务受控语义解析与PI-GP门禁核心架构.png",
        "图 1-9": CH1_PNG / "图1-9_桥梁检查车受控智能变型设计总体技术路线.png",
    }
    ch2_map = {
        "图 2-8": CH2_PNG / "图2-8_多层级三维装配架构与事务化重建流程.png",
        "图 2-10": CH2_PNG / "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.png",
    }
    for line in swap_figures(CH1_DOCX, ch1_map):
        print("CH1:", line)
    for line in swap_figures(CH2_DOCX, ch2_map):
        print("CH2:", line)

    export_pdf_and_extract_fig_pages(
        CH1_DOCX,
        OUT_QA / "ch1_bw_figs.pdf",
        ["图 1-8", "图 1-9"],
        "ch1",
    )
    export_pdf_and_extract_fig_pages(
        CH2_DOCX,
        OUT_QA / "ch2_bw_figs.pdf",
        ["图 2-8", "图 2-10"],
        "ch2",
    )


if __name__ == "__main__":
    main()
