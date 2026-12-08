# -*- coding: utf-8 -*-
"""
Sync finalized figures from sidebar conversation (94c44867-52e3-4aae-8357-7cad04301c9e)
into official Ch.1 & Ch.2 figure bundles and Word theses, update matching prose/captions,
refresh TOCs via Word COM, export verification PDFs, and render affected pages for Visual QA.
"""
from __future__ import annotations

import re
import shutil
from copy import deepcopy
from pathlib import Path
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm
import fitz
import win32com.client as win32

SIDEBAR_SCRATCH = Path(r"C:\Users\12556\.gemini\antigravity\brain\94c44867-52e3-4aae-8357-7cad04301c9e\scratch")
SRC_FIG1_6_PNG = SIDEBAR_SCRATCH / "preview_fig1_6_vertical.png"
SRC_FIG1_6_SVG = SIDEBAR_SCRATCH / "preview_fig1_6_vertical.svg"
SRC_FIG2_11_PNG = SIDEBAR_SCRATCH / "图2-11_初版精简优化_600DPI.png"
SRC_FIG2_11_PPTX = SIDEBAR_SCRATCH / "图2-11_初版精简优化.pptx"

DST_FIG1_6_PNG = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI\图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.png")
DST_FIG1_6_SVG = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总\02_纯矢量可编辑源文件_SVG\图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.svg")
DST_FIG2_11_PNG = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI\图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.png")
DST_FIG2_11_PPTX = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\04_PPT可编辑拼版与原始底图\图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.pptx")

CH1_DOCX = Path(r"E:\毕业论文\02已写论文\第一章\第一章_绪论——final.docx")
CH2_DOCX = Path(r"E:\毕业论文\02已写论文\第二章\第2章_完整增强定稿版.docx")

OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_sidebar_sync")
OUT_QA.mkdir(parents=True, exist_ok=True)

_SUB_SUP_RE = re.compile(r"(_\{[^}]+\}|\^\{[^}]+\})")


def set_para_text_keep_style(p, new_text: str) -> None:
    first_rpr = None
    for r in p.runs:
        rpr = r._element.find(qn("w:rPr"))
        if rpr is not None:
            first_rpr = deepcopy(rpr)
            va = first_rpr.find(qn("w:vertAlign"))
            if va is not None:
                first_rpr.remove(va)
            break
    for ch in list(p._element):
        if ch.tag != qn("w:pPr"):
            p._element.remove(ch)
    for tok in _SUB_SUP_RE.split(new_text):
        if not tok:
            continue
        is_sub = tok.startswith("_{") and tok.endswith("}")
        is_sup = tok.startswith("^{") and tok.endswith("}")
        txt = tok[2:-1] if (is_sub or is_sup) else tok
        run = p.add_run(txt)
        if first_rpr is not None:
            old = run._element.find(qn("w:rPr"))
            if old is not None:
                run._element.remove(old)
            run._element.insert(0, deepcopy(first_rpr))
        if is_sub:
            run.font.subscript = True
        elif is_sup:
            run.font.superscript = True


def swap_pic_above_caption(doc, cap_prefix: str, png_path: Path, width_cm: float, new_caption: str | None = None) -> int:
    for i, p in enumerate(doc.paragraphs):
        if p.text.strip().startswith(cap_prefix):
            img_p = doc.paragraphs[i - 1]
            ppr = img_p._element.find(qn("w:pPr"))
            if ppr is not None:
                sp = ppr.find(qn("w:spacing"))
                if sp is not None:
                    for attr in (qn("w:line"), qn("w:lineRule")):
                        if attr in sp.attrib:
                            del sp.attrib[attr]
            img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            img_p.paragraph_format.keep_with_next = True
            for ch in list(img_p._element):
                if ch.tag != qn("w:pPr"):
                    img_p._element.remove(ch)
            img_p.add_run().add_picture(str(png_path), width=Cm(width_cm))
            if new_caption:
                set_para_text_keep_style(p, new_caption)
            print(f"EMBEDDED {cap_prefix} (P{i-1}, width={width_cm} cm) <- {png_path.name}")
            return i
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
            if pno > 0:
                targets.add(pno)
            if pno + 1 < len(pdf):
                targets.add(pno + 2)
    for pno in sorted(targets):
        pdf[pno - 1].get_pixmap(dpi=150).save(str(OUT_QA / f"{tag}_p{pno:02d}.png"))
    print(f"{tag}: {pdf_name} -> {len(pdf)} pages | rendered={sorted(targets)} | blank_pages={blank_pages}")
    pdf.close()


def main() -> None:
    for src in (SRC_FIG1_6_PNG, SRC_FIG1_6_SVG, SRC_FIG2_11_PNG, SRC_FIG2_11_PPTX):
        if not src.exists():
            raise FileNotFoundError(f"Missing sidebar source asset: {src}")

    # 1. Copy finalized sidebar assets to official Ch.1 & Ch.2 figure bundles
    shutil.copy2(SRC_FIG1_6_PNG, DST_FIG1_6_PNG)
    shutil.copy2(SRC_FIG1_6_SVG, DST_FIG1_6_SVG)
    shutil.copy2(SRC_FIG2_11_PNG, DST_FIG2_11_PNG)
    shutil.copy2(SRC_FIG2_11_PPTX, DST_FIG2_11_PPTX)
    print("COPIED finalized sidebar assets into official Ch.1 & Ch.2 figure bundles.")

    # 2. Update Chapter 1 Word doc (Fig 1-6 vertical + caption ref [31] Fig 19, Fig 20)
    d1 = docx.Document(str(CH1_DOCX))
    swap_pic_above_caption(
        d1,
        "图 1-6 ",
        DST_FIG1_6_PNG,
        13.0,
        "图 1-6 CAD-Llama 基于结构化参数代码（SPCC）的文本驱动局部编辑示例（据文献[31]图 19、图 20 改绘）",
    )
    d1.save(str(CH1_DOCX))
    print(f"SAVED {CH1_DOCX.name}")

    # 3. Update Chapter 2 Word doc (Fig 2-11 + sync P130 intro prose with real Panel (b)!)
    d2 = docx.Document(str(CH2_DOCX))
    cap_idx = swap_pic_above_caption(d2, "图 2-11 ", DST_FIG2_11_PNG, 14.5)
    # Sync intro paragraph immediately before Fig 2-11 image (cap_idx - 2)
    intro_p = d2.paragraphs[cap_idx - 2]
    assert "图 2-11" in intro_p.text, f"Unexpected intro para at P{cap_idx - 2}: {intro_p.text[:80]}"
    new_intro = (
        "为直观呈现上述参数化白名单在三维整机总装中的空间覆盖范围及自然语言指令到统一参数字典的解析路径，"
        "图 2-11 给出了 G1～G8 八结构域三维总装标注（实控 74/113 种独立零件、451/714 个活动实例，占总装基准质量的 91.76%）"
        "及两条典型指令的对照映射示例：合规指令①（“上弦改 80×80×4”）经白名单校验与确认后映射至 G1、触发横管长度联动补偿并同步更新 SolidWorks 与 APDL 双模型（同源偏差 |Δx| ≤ 10^{−3} mm）；"
        "而触碰工程安全红线的指令②（“钢走道板减薄至 3 mm”）因低于 3.5 mm 钢板最小厚度限值，在写入前即被确定性规则层硬拦截并向用户返回安全替代规格建议（改用 3.5 mm 钢板或 5 mm 铝板），防止越界参数进入下游建模与仿真。"
    )
    set_para_text_keep_style(intro_p, new_intro)
    print(f"SYNCED CH2 P{cap_idx - 2} intro prose with new Fig 2-11(b) (compliance vs 3.5 mm redline hard-intercept)")
    d2.save(str(CH2_DOCX))
    print(f"SAVED {CH2_DOCX.name}")

    # 4. Refresh TOCs & export PDFs for Visual QA
    export_and_render(CH1_DOCX, "ch1_sidebar_sync.pdf", ["图 1-6 ", "图 1-7 "], "ch1")
    export_and_render(CH2_DOCX, "ch2_sidebar_sync.pdf", ["图 2-10 ", "图 2-11 "], "ch2")


if __name__ == "__main__":
    main()
