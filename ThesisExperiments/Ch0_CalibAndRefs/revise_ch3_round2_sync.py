# -*- coding: utf-8 -*-
"""
Chapter 3 Round-2 Terminology & Formula Cross-Chapter Sync Script.
Aligns Chapter 3 cleanly with Chapter 1 & Chapter 2 Round-2 standards:
  1. Fixes footnote P60 & body P63: LC2 deflection limit 21.0 mm is L_c/350 = 7348/350 (not geometric span L/1000 = 18.90 mm),
     and Q355B Combo C allowable stress is 291.0 MPa (355/1.22 per GB/T 3811, matching Ch.2 Table 2-5 and code).
  2. Tightens ASME V&V 10 wording across P23, P41, P42, P137, P144 to strictly distinguish
     Computational Verification (数值核验/计算验证) from Physical Validation (实物试验确认).
  3. Refreshes TOC & exports verified PDF.
"""
import os
import re
import shutil
from docx import Document
from docx.shared import Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import win32com.client as win32

CH3_DIR = r"E:\毕业论文\02已写论文\第三章"
DOCX_PATH = os.path.join(CH3_DIR, "第3章_结构力学分析与多维约束边界研究_初版.docx")
BACKUP_PATH = os.path.join(CH3_DIR, "第3章_结构力学分析与多维约束边界研究_初版_二轮同步前备份.docx")
PDF_OUT = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\verify_ch3_round2\ch3_round2_synced.pdf"

BLACK = RGBColor(0, 0, 0)
TOKEN_RE = re.compile(r"(\^\[[^\]]+\]|_\{[^}]+\}|\^\{[^}]+\})")


def set_run_font(run, cn_font="宋体", en_font="Times New Roman", size_pt=12, bold=False, color=BLACK):
    run.font.name = en_font
    run.font.size = Pt(size_pt)
    run.bold = bold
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


def rewrite_keep_ppr(p, text, size_pt=12, cn_font="宋体", bold=False):
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)
    for tok in TOKEN_RE.split(text):
        if not tok:
            continue
        if tok.startswith("^[") and tok.endswith("]"):
            r = p.add_run(tok[1:])
            r.font.superscript = True
            set_run_font(r, cn_font=cn_font, size_pt=max(8.5, size_pt - 1.5), bold=bold)
        elif tok.startswith("_{") and tok.endswith("}"):
            r = p.add_run("\u2060" + tok[2:-1])
            r.font.subscript = True
            set_run_font(r, cn_font=cn_font, size_pt=size_pt, bold=bold)
        elif tok.startswith("^{") and tok.endswith("}"):
            r = p.add_run("\u2060" + tok[2:-1])
            r.font.superscript = True
            set_run_font(r, cn_font=cn_font, size_pt=size_pt, bold=bold)
        else:
            r = p.add_run(tok)
            set_run_font(r, cn_font=cn_font, size_pt=size_pt, bold=bold)


def main():
    if not os.path.exists(BACKUP_PATH):
        shutil.copy2(DOCX_PATH, BACKUP_PATH)
        print(f"CREATED CH3 BACKUP -> {BACKUP_PATH}")

    doc = Document(BACKUP_PATH)

    def is_toc(p):
        sn = p.style.name if p.style else ""
        return sn.lower().startswith("toc") or ("PAGEREF" in p._p.xml)

    def find_p(substr):
        for p in doc.paragraphs:
            if not is_toc(p) and substr in p.text:
                return p
        raise RuntimeError(f"Ch3 paragraph not found: {substr}")

    # 1. P23: Verification vs Validation precision
    p23 = find_p("针对无实车试验数据条件下的数值模型可信度论证难题")
    new_p23 = p23.text.replace(
        "本章依据美国机械工程师学会计算固体力学验证与确认指南（ASME V&V 10—2019）[1]，构建“材料力学解析平衡校核—跨软件四口径质量闭合—多因素保真度敏感性对照—SOLID186 焊接节点局部实体子模型标定”的四维独立交叉验证闭环",
        "本章严格遵循美国机械工程师学会计算固体力学验证与确认指南（ASME V&V 10—2019）^[1] 对“计算验证/数值核验（Verification）”与“实物试验确认（Validation）”的层次划分，在明确尚缺实车试验确认的前提下，构建“材料力学解析平衡校核—跨软件四口径质量闭合—多因素保真度敏感性对照—SOLID186 焊接节点实体子模型标定”的四维独立数值核验闭环"
    ).replace("[1]", "^[1]")
    rewrite_keep_ppr(p23, new_p23)

    # 2. P41 heading & P42 intro
    p41 = find_p("3.1.2 基于 ASME V&V 10 的三级独立数值验证闭环")
    rewrite_keep_ppr(p41, "3.1.2 参考 ASME V&V 10 原则的三级独立数值核验闭环", size_pt=14, cn_font="黑体", bold=True)

    p42 = find_p("为在不依赖实车现场试验的前提下严格验证 M2 有限元模型的力学正确性")
    rewrite_keep_ppr(
        p42,
        "为在不依赖实车现场试验的前提下严格核验 M2 有限元模型的离散化与力学建模正确性，本节参考 ASME V&V 10—2019^[1] 的"
        "计算核验（Verification）框架，按“解析平衡核验—模型保真度敏感性核验—多保真度实体子模型交叉核验”逻辑依次开展三级独立校核"
        "（并明确其属于数值核验范畴，不等同于实物试验确认）。"
    )

    # 3. P60 footnote: fix 284.0 -> 291.0 MPa & L/1000 -> L_c/350 (7348/350 ≈ 21.0 mm)
    p60 = find_p("A/B/C 类组合许用应力分别为 239.9 / 264.9 / 284.0 MPa")
    rewrite_keep_ppr(
        p60,
        "注：依据 GB/T 3811—2008，Q355B（f_{y}=355 MPa）A/B/C 类组合许用应力分别为 239.9 / 264.9 / 291.0 MPa；"
        "钢结构 LC2 悬臂最大竖向挠度控制限值取 [u_{y}] = 21.0 mm（对应 GB/T 3811 悬臂比 L_{c}/350 = 7348/350 ≈ 21.0 mm；"
        "纯活载按 JT/T 1430—2022 表 3 取钢 L_{c}/400 = 18.38 mm、铝 L_{c}/250 = 29.40 mm）；走道板踩踏脚感舒适度限值取 [w_{rel}] = 10.0 mm。",
        size_pt=9.5
    )

    # 4. P63 body: fix L/1000 -> L_c/350
    p63 = find_p("占 L/1000 严控限值 21.0 mm 的 72.4%")
    t63 = p63.text.replace("占 L/1000 严控限值 21.0 mm 的 72.4%", "占 L_{c}/350 悬臂限值 21.0 mm 的 72.4%")
    t63 = t63.replace("u\u2060y", "u_{y}").replace("u\u2060z", "u_{z}").replace("w\u2060rel", "w_{rel}")
    rewrite_keep_ppr(p63, t63)

    # 5. P137 & P144 summary/boundary: Verification vs Validation wording
    p137 = find_p("完成了无实车试验条件下的 ASME V&V 10 四维交叉验证")
    rewrite_keep_ppr(
        p137,
        p137.text.replace(
            "完成了无实车试验条件下的 ASME V&V 10 四维交叉验证",
            "参考 ASME V&V 10 计算验证原则完成了无实车试验条件下的四维独立数值核验"
        )
    )

    p144 = find_p("虽已通过 ASME V&V 10 多级独立数值验证最大限度保障了模型可信度")
    rewrite_keep_ppr(
        p144,
        p144.text.replace(
            "虽已通过 ASME V&V 10 多级独立数值验证最大限度保障了模型可信度",
            "虽已参考 ASME V&V 10 完成了多级独立数值核验（Verification）以保障计算模型内部一致性，但尚未构成实物层面的物理确认（Validation）"
        )
    )

    doc.save(DOCX_PATH)
    print(f"SAVED CH3 SYNCED -> {DOCX_PATH}")

    os.makedirs(os.path.dirname(PDF_OUT), exist_ok=True)
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(os.path.abspath(DOCX_PATH))
        for toc in wdoc.TablesOfContents:
            toc.Update()
        wdoc.Fields.Update()
        wdoc.Save()
        wdoc.ExportAsFixedFormat(os.path.abspath(PDF_OUT), 17)
        wdoc.Close(False)
    finally:
        word.Quit()
    print(f"EXPORTED CH3 SYNCED PDF -> {PDF_OUT}")


if __name__ == "__main__":
    main()
