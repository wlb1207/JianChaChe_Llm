# -*- coding: utf-8 -*-
"""Re-render Fig 2-11 (G7 dead-center fix), embed all 3 color-upgraded 600-DPI PNGs into Ch.1 & Ch.2 Word docs, refresh TOCs, and export QA PDFs."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import docx
from docx.oxml.ns import qn
from docx.shared import Cm
import fitz
import win32com.client as win32

import build_round4_color_figs as figmod

CH1_DOCX = Path(r"E:\毕业论文\02已写论文\第一章\第一章_绪论——final.docx")
CH2_DOCX = Path(r"E:\毕业论文\02已写论文\第二章\第2章_完整增强定稿版.docx")
FIG1_6 = figmod.CH1_PNG / "图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.png"
FIG1_7 = figmod.CH1_PNG / "图1-7_大模型调用有限元工具静默误差与二维桁架迭代反馈对比.png"
FIG2_11 = figmod.CH2_PNG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.png"
OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_round4_color")
OUT_QA.mkdir(parents=True, exist_ok=True)


def set_para_text_keep_style(p, new_text: str) -> None:
    first_rpr = None
    for r in p.runs:
        rpr = r._element.find(qn("w:rPr"))
        if rpr is not None:
            first_rpr = deepcopy(rpr)
            break
    for ch in list(p._element):
        if ch.tag != qn("w:pPr"):
            p._element.remove(ch)
    run = p.add_run(new_text)
    if first_rpr is not None:
        old = run._element.find(qn("w:rPr"))
        if old is not None:
            run._element.remove(old)
        run._element.insert(0, deepcopy(first_rpr))


def swap_pic_above_caption(doc, cap_prefix: str, png_path: Path, width_cm: float, new_caption: str | None = None) -> None:
    for i, p in enumerate(doc.paragraphs):
        if p.text.strip().startswith(cap_prefix):
            img_p = doc.paragraphs[i - 1]
            # Guarantee no exact-height clipping!
            ppr = img_p._element.find(qn("w:pPr"))
            if ppr is not None:
                sp = ppr.find(qn("w:spacing"))
                if sp is not None:
                    for attr in (qn("w:line"), qn("w:lineRule")):
                        if attr in sp.attrib:
                            del sp.attrib[attr]
            for ch in list(img_p._element):
                if ch.tag != qn("w:pPr"):
                    img_p._element.remove(ch)
            img_p.add_run().add_picture(str(png_path), width=Cm(width_cm))
            if new_caption:
                set_para_text_keep_style(p, new_caption)
            print(f"EMBEDDED {cap_prefix} ({width_cm} cm) <- {png_path.name}")
            return
    raise RuntimeError(f"Caption not found: {cap_prefix}")


def export_and_render(docx_path: Path, pdf_name: str, terms: list[str], tag: str) -> None:
    pdf_path = OUT_QA / pdf_name
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(str(docx_path.resolve()), ReadOnly=False)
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
    blank_pages = []
    targets = set()
    for pno in range(len(pdf)):
        txt = pdf[pno].get_text("text")
        if len(txt.strip()) < 25 and len(pdf[pno].get_images()) == 0:
            blank_pages.append(pno + 1)
        if any(t in txt for t in terms):
            targets.add(pno + 1)
    for pno in sorted(targets):
        pdf[pno - 1].get_pixmap(dpi=150).save(str(OUT_QA / f"{tag}_p{pno:02d}.png"))
    print(f"{tag}: {pdf_name} -> {len(pdf)} pages | rendered={sorted(targets)} | blank_pages={blank_pages}")
    pdf.close()


def main() -> None:
    # 1. Re-render Fig 2-11 with exact numpy-centered G7 dot
    s211 = figmod.CH2_SVG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.svg"
    s211.write_text(figmod.build_fig2_11_svg(), encoding="utf-8")
    figmod.render_svg_to_png(s211, FIG2_11, 1240, 856)

    # 2. Embed upgraded color Fig 1-6 & Fig 1-7 into Chapter 1
    d1 = docx.Document(str(CH1_DOCX))
    swap_pic_above_caption(
        d1,
        "图 1-6 ",
        FIG1_6,
        14.8,
        "图 1-6 CAD-Llama 基于结构化参数代码（SPCC）的文本生成、补全与局部编辑示例（据文献[31]改绘）",
    )
    swap_pic_above_caption(
        d1,
        "图 1-7 ",
        FIG1_7,
        15.0,
        "图 1-7 大语言模型调用有限元工具的静默语义误差纠偏与二维桁架反馈迭代示例（据文献[42]图 2 与文献[57]图 1、图 8 改绘）",
    )
    d1.save(str(CH1_DOCX))

    # 3. Embed upgraded color Fig 2-11 into Chapter 2
    d2 = docx.Document(str(CH2_DOCX))
    swap_pic_above_caption(d2, "图 2-11 ", FIG2_11, 14.8)
    d2.save(str(CH2_DOCX))

    # 4. Update TOCs & export QA PDFs
    export_and_render(CH1_DOCX, "ch1_round4_color.pdf", ["图 1-6 ", "图 1-7 ", "已有研究表明，有限元反馈"], "ch1")
    export_and_render(CH2_DOCX, "ch2_round4_color.pdf", ["图 2-10 ", "图 2-11 ", "表 2-9"], "ch2")


if __name__ == "__main__":
    main()
