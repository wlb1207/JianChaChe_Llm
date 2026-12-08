"""
Surgically update Chapter 3 Word manuscript:
  1. Replace Fig 3-1 image above caption '图 3-1 ...' with the new uniform-cyan 600-DPI
     hybrid model mesh plate (zero red walkway plates), preserving exact inline width.
  2. Add a concise academic note at the end of P27 explaining that FEA modeling/mesh
     figures use unified single-color cyan + black element boundaries while warm-red
     zones are strictly reserved for stress/deformation peaks in result contours.
  3. Export Chapter 3 PDF via Word COM (DispatchEx) and render the Fig 3-1 page for QA.
"""
from __future__ import annotations

from pathlib import Path
import docx
from docx.shared import Emu, Cm
import fitz
import win32com.client as win32

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP_NS = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"

CH3_DOCX = Path(r"E:\毕业论文\02已写论文\第三章\第3章_结构力学分析与多维约束边界研究_初版.docx")
FIG3_1_PNG = Path(r"E:\毕业论文\02已写论文\第三章\第3章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI\图3-1_梁壳混合模型与29块显式走道铺板网格.png")
OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_ch3_uniform_mesh")
OUT_QA.mkdir(parents=True, exist_ok=True)


def main() -> None:
    doc = docx.Document(str(CH3_DOCX))
    swapped = False
    prose_updated = False

    old_tail = "的混合有限元模型与局部离散网格如图 3-1 所示。"
    new_tail = (
        "的混合有限元模型与局部离散网格如图 3-1 所示"
        "（有限元建模与网格示意统一采用单一青色并显示黑色单元边界以呈现整体结构形态，"
        "高对比度暖红色系仅用于后续仿真结果云图中的应力或变形峰值区）。"
    )

    for i, p in enumerate(doc.paragraphs):
        txt = p.text.strip()
        if old_tail in txt and not prose_updated:
            # Modify cleanly in last run containing old_tail or rebuild preserving first run's font
            replaced_in_run = False
            for r in p.runs:
                if old_tail in r.text:
                    r.text = r.text.replace(old_tail, new_tail, 1)
                    replaced_in_run = True
                    break
            if not replaced_in_run:
                # Split across runs: find run ending with '所示。' and append before '。'
                for r in reversed(p.runs):
                    if "所示。" in r.text:
                        r.text = r.text.replace(
                            "所示。",
                            "所示（有限元建模与网格示意统一采用单一青色并显示黑色单元边界以呈现整体结构形态，高对比度暖红色系仅用于后续仿真结果云图中的应力或变形峰值区）。",
                            1,
                        )
                        replaced_in_run = True
                        break
            if not replaced_in_run:
                raise RuntimeError("Could not cleanly locate tail run in P27")
            prose_updated = True
            print(f"UPDATED PROSE P{i}")

        if txt.startswith("图 3-1") and not swapped:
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
                raise RuntimeError("Could not locate picture paragraph above 图 3-1")
            for child in list(img_para._element):
                if child.tag != f"{W_NS}pPr":
                    img_para._element.remove(child)
            run = img_para.add_run()
            width = Emu(orig_cx) if orig_cx else Cm(15.0)
            run.add_picture(str(FIG3_1_PNG), width=width)
            swapped = True
            print(f"SWAPPED 图 3-1 (width={width.cm:.2f} cm) <- {FIG3_1_PNG.name}")

    if not swapped:
        raise RuntimeError("Failed to swap 图 3-1")
    doc.save(str(CH3_DOCX))
    print(f"SAVED {CH3_DOCX.name} (prose_updated={prose_updated})")

    pdf_path = OUT_QA / "ch3_uniform_mesh.pdf"
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(str(CH3_DOCX.resolve()), ReadOnly=False)
        wdoc.Fields.Update()
        wdoc.Repaginate()
        wdoc.SaveAs2(str(pdf_path.resolve()), FileFormat=17)
        wdoc.Close(False)
    finally:
        word.Quit()

    pdf = fitz.open(str(pdf_path))
    print(f"PDF: {pdf_path.name} -> {len(pdf)} pages")
    for pno in range(len(pdf)):
        t = pdf[pno].get_text("text")
        if "图 3-1 " in t or "图3-1" in t:
            out_png = OUT_QA / f"ch3_p{pno + 1:02d}.png"
            pdf[pno].get_pixmap(dpi=150).save(str(out_png))
            print(f"  Rendered {out_png.name}")
    pdf.close()


if __name__ == "__main__":
    main()
