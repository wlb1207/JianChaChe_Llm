# -*- coding: utf-8 -*-
"""Surgical Round-4 Ch.2 polish: fix Fig 2-11 exact-line-spacing clip, restore P54 sub/superscripts, add P63 Eq (2-14) validity condition."""
from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
import docx
from docx.oxml.ns import qn
from docx.shared import Cm
import fitz
import win32com.client as win32

CH2_DOCX = Path(r"E:\毕业论文\02已写论文\第二章\第2章_完整增强定稿版.docx")
FIG2_11_PNG = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI\图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.png")
OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_round4_ch1_ch2")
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
    for child in list(p._element):
        if child.tag != qn("w:pPr"):
            p._element.remove(child)
    for tok in _SUB_SUP_RE.split(new_text):
        if not tok:
            continue
        is_sub = tok.startswith("_{") and tok.endswith("}")
        is_sup = tok.startswith("^{") and tok.endswith("}")
        txt = tok[2:-1] if (is_sub or is_sup) else tok
        run = p.add_run(txt)
        if first_rpr is not None:
            old_rpr = run._element.find(qn("w:rPr"))
            if old_rpr is not None:
                run._element.remove(old_rpr)
            run._element.insert(0, deepcopy(first_rpr))
        if is_sub:
            run.font.subscript = True
        elif is_sup:
            run.font.superscript = True


def main() -> None:
    doc = docx.Document(str(CH2_DOCX))
    done_p54 = done_p63 = done_211 = False

    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t.startswith("以母型 70×70×5 mm 方管为基准，选取减薄壁厚"):
            p54_rich = (
                "以母型 70×70×5 mm 方管为基准，选取减薄壁厚、扩廓减薄、等面异形、等厚扩廓及大廓强化 5 组方案按式（2-3）～（2-9）"
                "对比单管几何与力学特性，结果见表 2-3 与图 2-4。对比可见：单纯减薄壁厚至 4 mm（70×70×4 mm）虽单管减重 18.8% 且外表面不变，"
                "但单管抗弯惯性矩同步下降 16.4%；采用扩廓减薄方案 80×80×4 mm 后，单管截面积由 1300 mm^{2} 降至 1216 mm^{2}（减重 6.5%），"
                "单管自身抗弯惯性矩 I_{x} 提升 27.5%（9.208×10^{5} → 11.738×10^{5} mm^{4}），单管比抗弯刚度 S_{b} 提高 36.3%，"
                "回转半径增至 31.07 mm 使节间长细比降至 48.3（降幅 14.4%），且宽厚比仅 18.0（远低于限值 32.5）。"
                "但需要特别指出的是，在保持桁高 H_{t} = 1600 mm 且上下弦同步替换的理想铰接假设下，按式（2-8）复算 80×80×4 mm 的组合等效惯性矩 I_{eq} "
                "由 3.3317×10^{9} 微降至 3.1177×10^{9} mm^{4}（−6.42%）；因此 80×80×4 mm 对整车实际悬臂挠度的综合净效应"
                "（面积微降与自重卸载、局部抗弯增强之间的博弈）不能仅凭单管公式定论，须留待第 3 章三维空间有限元仿真计算检验"
                "（第 3 章表 3-7 有限元计算表明，80×80×4 mm 整车减重 72.4 kg、主梁应力降 5.1%、屈曲安全因子升 4.8%，"
                "而整机 LC2 悬臂挠度变化为 −0.19%（单管惯性矩 I_{x} 的 +27.5%、理想桁架等效惯性矩 I_{eq} 的 −6.42% 与整机挠度 u_{y} 的 −0.19% "
                "分别对应两种截面几何量与一种三维位移响应，不可混称为同一刚度变化率），其绝对幅值小于第 3 章 0.21% 的网格收敛离散误差，"
                "工程上应客观视为与母型刚度基本持平）。等面积矩形管 60×80×5 mm 在单管不增重条件下使强轴单管惯性矩提高 22.8%，"
                "但弱轴惯性矩下降 22.8%（λ_{y} = 64.2），建模与有限元赋值时须严格统一宽高朝向。由图 2-4(a) 可知，"
                "母型等线质量线（m_{l} = 10.21 kg/m）与右下角局部屈曲界限（(b−2t)/t = 32.5）共同刻画了单管扩廓减薄的截面向优走廊，"
                "但具体装配干涉界限与整车刚度可行性仍须分别经由 2.3.4 节软件装配核验与第 3 章三维有限元分析确认。"
            )
            set_para_text_keep_style(p, p54_rich)
            print(f"FIXED P{i}: restored all sub/superscripts in P54")
            done_p54 = True

        elif t.startswith("式（2-13）与式（2-14）中，钢材密度"):
            p63_rich = (
                "式（2-13）与式（2-14）中，钢材密度 ρ = 7850 kg/m^{3}，截面积 A_{k}、A(s) 单位为 mm^{2}，杆段长度 L_{k}、L 单位为 mm，"
                "乘以体积换算因子 10^{−9}（1 mm^{3} = 10^{−9} m^{3}）即得单根理论质量（kg），再除以长度 L 并乘以 10^{3} 得等效线质量（kg/m）；"
                "需要说明的是，仅在等壁厚（t_{1} = t_{2} = t）且外宽 b(s)、外高 h(s) 沿轴线性收窄时，截面积 A(s) = 2t[b(s)+h(s)−2t] 呈严格线性变化，"
                "式（2-14）末项的梯形面积均值等号精确成立，若壁厚同步变化则须直接保留前项积分计算。"
                "作为单根杆件的理论轻量化潜力比选（尚未计入桁架整体轴力重分布、局部压稳与腹杆相贯焊口工艺），取单根 L = 6000 mm 斜上弦杆"
                "（母型 70×70×5 mm 按 7850 × 1300 × 6000 × 10^{−9} 算得单根质量 61.23 kg，等效线质量 10.21 kg/m）对比两类变截面概念方案"
                "（表 2-4 下半栏与图 2-5(b)）：令根部段（L_{1} = 3000 mm）采用 80×80×4 mm、外伸段（L_{2} = 3000 mm）缩至 60×60×4 mm"
                "（或同边界等壁厚线性放样），单根总重降至 49.74 kg（减重 18.8%），且根部单管惯性矩较母型高 27.5%（11.738×10^{5} mm^{4}）；"
                "若采用等长分段阶梯根部强化方案（80×80×5 → 60×60×4 mm），等效线质量降至 9.40 kg/m（减重 7.8%），根部单管惯性矩高 53.4%。"
                "需要审慎说明的是，上述变截面分析仅从单杆沿轴截面属性与悬臂弯矩包络匹配出发揭示理论减重潜力；在真实大跨空间桁架中，"
                "变截面斜弦还受轴力沿跨变化、节间局部次弯矩、压杆整体稳定及每节斜腹杆非标相贯切口加工成本制约，"
                "因此本文第 3～5 章的整机工程实现与实验验证收敛锁定于闭口冷弯方/矩形等截面管（模板 A/B）+ 八结构域多材料协同方案，"
                "多截面与变截面仅作为理论对比与参数架构预留拓展。"
            )
            set_para_text_keep_style(p, p63_rich)
            print(f"FIXED P{i}: added Eq (2-14) equal-wall-thickness validity condition & preserved all sub/superscripts")
            done_p63 = True

        elif t.startswith("图 2-11 "):
            img_p = doc.paragraphs[i - 1]
            ppr = img_p._element.find(qn("w:pPr"))
            if ppr is not None:
                sp = ppr.find(qn("w:spacing"))
                if sp is not None:
                    for attr in (qn("w:line"), qn("w:lineRule")):
                        if attr in sp.attrib:
                            del sp.attrib[attr]
            # Also ensure picture width is crisp 14.8 cm
            for ch in list(img_p._element):
                if ch.tag != qn("w:pPr"):
                    img_p._element.remove(ch)
            img_p.add_run().add_picture(str(FIG2_11_PNG), width=Cm(14.8))
            print(f"FIXED P{i-1}: removed exact lineRule clipping on Fig 2-11 image paragraph")
            done_211 = True

    assert done_p54 and done_p63 and done_211
    doc.save(str(CH2_DOCX))
    print(f"SAVED {CH2_DOCX.name}")

    pdf_path = OUT_QA / "ch2_round4.pdf"
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(str(CH2_DOCX.resolve()), ReadOnly=False)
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
    print(f"ch2_round4.pdf -> {len(pdf)} pages")
    blank_pages = []
    targets = set()
    for pno in range(len(pdf)):
        txt = pdf[pno].get_text("text")
        if len(txt.strip()) < 25 and len(pdf[pno].get_images()) == 0:
            blank_pages.append(pno + 1)
        for key in ["不可混称为同一刚度变化率", "梯形面积均值等号", "表 2-11", "404.23", "图 2-10 ", "图 2-11 "]:
            if key in txt:
                targets.add(pno + 1)
        if "(2-14)" in txt or "（2-14）" in txt:
            targets.add(pno + 1)
    # Also include page right after Fig 2-11 to check flow
    for pno in list(targets):
        if "图 2-11 " in pdf[pno - 1].get_text("text") and pno < len(pdf):
            targets.add(pno + 1)
    for pno in sorted(targets):
        out_png = OUT_QA / f"ch2_v2_p{pno:02d}.png"
        pdf[pno - 1].get_pixmap(dpi=150).save(str(out_png))
    print(f"Rendered ch2_v2 pages: {sorted(targets)} | blank_pages={blank_pages}")
    pdf.close()


if __name__ == "__main__":
    main()
