"""
Round-4 Surgical Word Revisions on Chapter 1 and Chapter 2:
  Chapter 1 (第一章_绪论——final.docx):
    - Fig 1-1 caption: clarify secondary citation from Luo et al. [3]
    - P54 + Fig 1-6: move Fig 1-6 reference right after CAD-Llama [31], swap in crisp new Fig 1-6 PNG, cite ref [31] Fig 6
    - P58 + Fig 1-7 + Post-Fig synthesis para: align prose with MechAgents [42] Fig 2 (sigma_xy vs von Mises) & Jadhav [57] Fig 1/8 (2D truss Mass-Stress Pareto front), swap in crisp new dual-panel Fig 1-7 PNG, add concise high-impact post-figure synthesis paragraph
  Chapter 2 (第2章_完整增强定稿版.docx):
    - Wind pressure & Table 54 overturning: fix Table 2-1, P70, P75, Table 2-5 (remove wrong '表 11' -> explain GB/T 3811 Table 15 150 Pa / Note 2 125 Pa & 12 m/s 90 Pa & project baseline 125 Pa + JT/T 1430 check; clarify Table 54 load combinations instead of vague '表 54 法定下限')
    - §2.3.4 P109: resolve direct internal contradiction with Table 2-11 on C4 (+710.21 cm^3: 52.0% checker-plate edge, 26.5% portal/stiffener, 23.6% tube weld — NOT '焊口余量') and tighten 85 mm engineering preference without claiming an unsupported inflection point
    - Eq (2-14) OMML + P62/P63: add h(s) linear profile into Eq (2-14) OMML and explicitly state equal-wall-thickness linear-area validity condition for the trapezoidal mean equality
    - §2.2.2 Steel-to-Aluminum split & Fig 2-4 three-level metric naming: add dedicated concise paragraph separating deck replacement (4 mm steel -> 6 mm Al approx equal bending stiffness D ~ Et^3, ~48% mass reduction limited to equal-area plate panels) vs main-truss replacement (including C5 6082-T6 full-Al truss), and ensure single-tube Ix / truss Ieq / whole-vehicle LC2 deflection uy are always named by exact physical quantity
    - Embed NEW Fig 2-11 (G1~G8 8-Domain Parametric Assembly Map + Real NL Instruction Parsing Example) cleanly right after Fig 2-10 (zero renumbering of Fig 2-1~2-10!)
"""
from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt
import fitz
import win32com.client as win32

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP_NS = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"

CH1_DOCX = Path(r"E:\毕业论文\02已写论文\第一章\第一章_绪论——final.docx")
CH2_DOCX = Path(r"E:\毕业论文\02已写论文\第二章\第2章_完整增强定稿版.docx")

FIG1_6_PNG = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI\图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.png")
FIG1_7_PNG = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI\图1-7_大模型调用有限元工具静默误差与二维桁架迭代反馈对比.png")
FIG2_11_PNG = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI\图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.png")

OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_round4_ch1_ch2")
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


def set_cell_text_keep_style(cell, new_text: str) -> None:
    p = cell.paragraphs[0]
    for extra in list(cell.paragraphs)[1:]:
        extra._element.getparent().remove(extra._element)
    set_para_text_keep_style(p, new_text)


def insert_para_after(ref_para, new_text: str, clone_style_from=None):
    """Insert a new paragraph immediately after ref_para cloning pPr and run rPr."""
    src = clone_style_from if clone_style_from is not None else ref_para
    new_p_el = OxmlElement("w:p")
    src_ppr = src._element.find(qn("w:pPr"))
    if src_ppr is not None:
        new_p_el.append(deepcopy(src_ppr))
    ref_para._element.addnext(new_p_el)
    new_p = docx.text.paragraph.Paragraph(new_p_el, ref_para._parent)
    # Seed rPr from src's first run
    first_rpr = None
    for r in src.runs:
        rpr = r._element.find(qn("w:rPr"))
        if rpr is not None:
            first_rpr = deepcopy(rpr)
            va = first_rpr.find(qn("w:vertAlign"))
            if va is not None:
                first_rpr.remove(va)
            break
    if new_text:
        for tok in _SUB_SUP_RE.split(new_text):
            if not tok:
                continue
            is_sub = tok.startswith("_{") and tok.endswith("}")
            is_sup = tok.startswith("^{") and tok.endswith("}")
            txt = tok[2:-1] if (is_sub or is_sup) else tok
            run = new_p.add_run(txt)
            if first_rpr is not None:
                old_rpr = run._element.find(qn("w:rPr"))
                if old_rpr is not None:
                    run._element.remove(old_rpr)
                run._element.insert(0, deepcopy(first_rpr))
            if is_sub:
                run.font.subscript = True
            elif is_sup:
                run.font.superscript = True
    return new_p


def swap_image_above_caption(doc, caption_prefix: str, img_path: Path, default_width_cm: float = 14.8) -> None:
    for i, p in enumerate(doc.paragraphs):
        if p.text.strip().startswith(caption_prefix):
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
                raise RuntimeError(f"Could not find image paragraph above {caption_prefix}")
            for ch in list(img_para._element):
                if ch.tag != f"{W_NS}pPr":
                    img_para._element.remove(ch)
            run = img_para.add_run()
            w = Cm(default_width_cm) if default_width_cm else (Emu(orig_cx) if orig_cx else Cm(14.8))
            run.add_picture(str(img_path), width=w)
            print(f"SWAPPED {caption_prefix} (width={w.cm:.2f} cm) <- {img_path.name}")
            return
    raise RuntimeError(f"Caption not found: {caption_prefix}")


# ==============================================================================
# 1. CHAPTER 1 REVISIONS
# ==============================================================================
def revise_ch1() -> None:
    doc = docx.Document(str(CH1_DOCX))

    # 1a. Fig 1-1 caption source clarification
    done11 = False
    for i, p in enumerate(doc.paragraphs):
        if p.text.strip().startswith("图 1-1 "):
            set_para_text_keep_style(
                p,
                "图 1-1 基于视觉传感与专用搭载装备的桥梁检测流程及现场扫描示例（综述框架据文献[3]图 1 及文献[4]改绘，现场扫描实例转引自文献[3]标注的原始工程案例）",
            )
            print(f"CH1 P{i}: clarified Fig 1-1 secondary source attribution")
            done11 = True
            break
    assert done11

    # 1b. P54 & Fig 1-6: move Fig 1-6 reference right after CAD-Llama [31], update caption & image
    done16_txt = done16_cap = False
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t.startswith("第一，领域约束下的文本驱动参数化 CAD 生成与编辑"):
            new_p54 = (
                "第一，领域约束下的文本驱动参数化 CAD 生成与编辑。在序列生成与局部可控编辑方面，"
                "Text2CAD[30]、Liao 等[32] 与 CADmium[33] 将自然语言映射为参数化建模序列或 JSON 构造指令；"
                "CAD-Llama[31] 进一步提出结构化参数代码（SPCC）并通过指令微调实现面向既有模型的增删改局部编辑（如图 1-6 所示）；"
                "FlexCAD[34] 则探索了草图至实体六层级的局部可控修改，其“仅改指定局部特征、保持其余几何不变”的思路与工程变型设计高度契合。"
                "在驱动 CAD 软件方面，LLM4CAD[35]、Query2CAD[36]、Hepworth[37]、Känsälä 等[38] 与 Liu 等[39] "
                "分别基于 FreeCAD、OpenSCAD 与 SolidWorks 探索了脚本生成及领域专用约束迭代纠错。"
                "上述工作验证了自然语言接入 CAD 的可行性，但多聚焦单零件几何外形，尚缺乏针对大型装配体多域参数权限与双软件版本一致性的严密约束。"
            )
            set_para_text_keep_style(p, new_p54)
            print(f"CH1 P{i}: aligned §1.2.3 Item 1 prose with CAD-Llama Fig 1-6")
            done16_txt = True
        elif t.startswith("图 1-6 "):
            set_para_text_keep_style(
                p,
                "图 1-6 CAD-Llama 基于结构化参数代码（SPCC）的文本驱动局部编辑示例（据文献[31]图 6 改绘）",
            )
            print(f"CH1 P{i}: updated Fig 1-6 caption")
            done16_cap = True
    assert done16_txt and done16_cap
    swap_image_above_caption(doc, "图 1-6 ", FIG1_6_PNG, default_width_cm=15.0)

    # 1c. P58 + Fig 1-7 + Post-Fig 1-7 synthesis paragraph
    done17_txt = done17_cap = False
    p_fig17_cap = None
    p_body_style_ref = None
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t.startswith("第三，大语言模型调用有限元工具与桁架结构迭代设计验证"):
            p_body_style_ref = p
            new_p58 = (
                "第三，大语言模型调用有限元工具与桁架结构迭代设计验证。在工程力学仿真自动化方面，"
                "Ni 和 Buehler[42] 提出 MechAgents，利用多智能体协作编写、执行并交叉审校 FEniCS 有限元求解代码以处理线弹性力学问题，"
                "但如图 1-7(a) 所示的真实案例表明，当任务要求提取面内剪应力 σ_{xy} 时，模型误输出了 von Mises 等效应力且脚本运行无语法报错，直至人工指出错误后才得以修正；"
                "Mudur 等[43] 构建多物理场基准测试集 FEABench，同样发现顶尖大模型在“语法可执行”与“端到端物理问题正确求解”之间存在明显差距；"
                "Li 等[44] 与 Shafiq 等[45] 也指出几何建模与仿真边界配置分属不同能力维度。"
                "在桁架结构迭代优化方向，Jadhav 与 Farimani[57] 提出“大语言模型智能体作为机械设计师”框架（如图 1-7(b) 所示），"
                "将预训练大语言模型与有限元求解器耦合，在二维桁架基准上依“提出方案—有限元评价—根据反馈修正”的闭环探索质量与最大应力的 Pareto 前沿。"
            )
            set_para_text_keep_style(p, new_p58)
            print(f"CH1 P{i}: updated §1.2.3 Item 3 prose matching Fig 1-7(a)(b)")
            done17_txt = True
        elif t.startswith("图 1-7 "):
            set_para_text_keep_style(
                p,
                "图 1-7 大语言模型调用有限元工具的静默语义误差与二维桁架反馈迭代示例（据文献[42]图 2 与文献[57]图 1、图 8 改绘）",
            )
            p_fig17_cap = p
            print(f"CH1 P{i}: updated Fig 1-7 caption")
            done17_cap = True
    assert done17_txt and done17_cap and p_fig17_cap is not None
    swap_image_above_caption(doc, "图 1-7 ", FIG1_7_PNG, default_width_cm=15.0)

    # Insert concise high-value post-Fig 1-7 comparative synthesis paragraph (idempotent check)
    next_p_txt = ""
    for i, p in enumerate(doc.paragraphs):
        if p._element is p_fig17_cap._element and i + 1 < len(doc.paragraphs):
            next_p_txt = doc.paragraphs[i + 1].text.strip()
            break
    if not next_p_txt.startswith("已有研究表明，有限元反馈可以支持语言模型迭代修改二维桁架"):
        insert_para_after(
            p_fig17_cap,
            "已有研究表明，有限元反馈可以支持语言模型迭代修改二维桁架，但在开放脚本生成模式下，语法可运行并不能保证所提取的力学输出符合目标物理量。"
            "对于本文的桥梁检查车，同一项截面或材料修改还需同步作用于三维装配模型与有限元分析模型，并接受接口干涉与多工况约束校核；"
            "因此本文固化经指纹锁定的 APDL 梁—壳混合参数化模板，限制大模型仅输出受控结构化参数变更，并在调用仿真前叠加确定性规则校验与物理引导代理门禁。",
            clone_style_from=p_body_style_ref,
        )
        print("CH1: inserted post-Fig 1-7 comparative synthesis paragraph")

    doc.save(str(CH1_DOCX))
    print(f"SAVED {CH1_DOCX.name}")


# ==============================================================================
# 2. CHAPTER 2 REVISIONS
# ==============================================================================
def revise_ch2() -> None:
    doc = docx.Document(str(CH2_DOCX))

    # 2a. Fix Table 2-1 wind pressure citation (remove wrong 表 11)
    t21_done = False
    for tbl in doc.tables:
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "横桥向总跨度" in joined and "工作风速 / 计算风压" in joined:
            for r in tbl.rows:
                if "工作风速 / 计算风压" in r.cells[0].text:
                    set_cell_text_keep_style(
                        r.cells[3],
                        "12 m·s^{−1} 理论动压 90 Pa；参照 GB/T 3811 表 15 分档与工程基准统一取 125 Pa 仿真输入（预留 195/280 Pa）",
                    )
                    t21_done = True
                    print("CH2 Table 2-1: fixed wind pressure citation (removed wrong 表 11)")
                    break
    assert t21_done

    # 2b. Fix Table 2-5 wind pressure & Table 54 overturning citations
    t25_done = 0
    for tbl in doc.tables:
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "工作状态计算风压" in joined and "整机抗倾覆稳定性" in joined:
            for r in tbl.rows:
                if "工作状态计算风压" in r.cells[0].text:
                    set_cell_text_keep_style(
                        r.cells[3],
                        "参照 GB/T 3811—2008 表 15 分档与工程设计基准取 125 Pa 仿真输入（12 m/s 理论动压 90 Pa；工程定型复核 JT/T 1430）",
                    )
                    t25_done += 1
                elif "整机抗倾覆稳定性" in r.cells[0].text:
                    set_cell_text_keep_style(
                        r.cells[3],
                        "按 GB/T 3811—2008 表 54 基本（1.5 P_{Q}）/动态（1.3 P_{Q}+P_{WⅡ}+P_{D}）载荷组合校核 K_{q}>1.0；1.50 为企业内控裕度",
                    )
                    t25_done += 1
            break
    assert t25_done == 2, f"Expected 2 Table 2-5 fixes, got {t25_done}"
    print("CH2 Table 2-5: fixed wind pressure & Table 54 overturning citations")

    # 2c. Fix Eq (2-14) OMML to explicitly include h(s) = h_1 + ((h_2 - h_1)/L) s
    t9 = doc.tables[9]
    eq214_cell = t9.rows[1].cells[1]
    omath_para = eq214_cell._element.find(f".//{{{M_NS}}}oMathPara")
    if omath_para is not None:
        omath_xml = f"""
        <m:oMathPara xmlns:m="{M_NS}" xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <m:oMath>
            <m:r><m:t>b</m:t></m:r><m:r><m:t>(s) = </m:t></m:r>
            <m:sSub><m:e><m:r><m:t>b</m:t></m:r></m:e><m:sub><m:r><m:t>1</m:t></m:r></m:sub></m:sSub>
            <m:r><m:t> + </m:t></m:r>
            <m:f><m:num><m:sSub><m:e><m:r><m:t>b</m:t></m:r></m:e><m:sub><m:r><m:t>2</m:t></m:r></m:sub></m:sSub><m:r><m:t> − </m:t></m:r><m:sSub><m:e><m:r><m:t>b</m:t></m:r></m:e><m:sub><m:r><m:t>1</m:t></m:r></m:sub></m:sSub></m:num><m:den><m:r><m:t>L</m:t></m:r></m:den></m:f>
            <m:r><m:t>s,  h(s) = </m:t></m:r>
            <m:sSub><m:e><m:r><m:t>h</m:t></m:r></m:e><m:sub><m:r><m:t>1</m:t></m:r></m:sub></m:sSub>
            <m:r><m:t> + </m:t></m:r>
            <m:f><m:num><m:sSub><m:e><m:r><m:t>h</m:t></m:r></m:e><m:sub><m:r><m:t>2</m:t></m:r></m:sub></m:sSub><m:r><m:t> − </m:t></m:r><m:sSub><m:e><m:r><m:t>h</m:t></m:r></m:e><m:sub><m:r><m:t>1</m:t></m:r></m:sub></m:sSub></m:num><m:den><m:r><m:t>L</m:t></m:r></m:den></m:f>
            <m:r><m:t>s,  </m:t></m:r>
            <m:sSub><m:e><m:r><m:t>M</m:t></m:r></m:e><m:sub><m:r><m:t>taper</m:t></m:r></m:sub></m:sSub>
            <m:r><m:t> = ρ</m:t></m:r>
            <m:nary><m:naryPr><m:chr m:val="∫"/></m:naryPr><m:sub><m:r><m:t>0</m:t></m:r></m:sub><m:sup><m:r><m:t>L</m:t></m:r></m:sup><m:e><m:r><m:t>A(s)ds</m:t></m:r></m:e></m:nary>
            <m:r><m:t> × </m:t></m:r>
            <m:sSup><m:e><m:r><m:t>10</m:t></m:r></m:e><m:sup><m:r><m:t>−9</m:t></m:r></m:sup></m:sSup>
            <m:r><m:t> = </m:t></m:r>
            <m:f><m:num><m:r><m:t>1</m:t></m:r></m:num><m:den><m:r><m:t>2</m:t></m:r></m:den></m:f>
            <m:r><m:t>ρ(</m:t></m:r>
            <m:sSub><m:e><m:r><m:t>A</m:t></m:r></m:e><m:sub><m:r><m:t>1</m:t></m:r></m:sub></m:sSub>
            <m:r><m:t> + </m:t></m:r>
            <m:sSub><m:e><m:r><m:t>A</m:t></m:r></m:e><m:sub><m:r><m:t>2</m:t></m:r></m:sub></m:sSub>
            <m:r><m:t>)L × </m:t></m:r>
            <m:sSup><m:e><m:r><m:t>10</m:t></m:r></m:e><m:sup><m:r><m:t>−9</m:t></m:r></m:sup></m:sSup>
          </m:oMath>
        </m:oMathPara>
        """
        new_el = parse_xml(omath_xml)
        parent = omath_para.getparent()
        parent.replace(omath_para, new_el)
        print("CH2 Eq (2-14): added h(s) linear profile into native Word OMML")

    # 2d. Prose fixes: P54/P56 (three-level naming), P63 (Eq 2-14 equal-wall-thickness validity + Steel/Al split),
    #     P70 (wind pressure), P75 (Table 54), P109 (§2.3.4 vs Table 2-11 reconciliation & 85 mm tightening)
    done_p54 = done_p63 = done_p70 = done_p75 = done_p109 = False
    p_after_fig25 = None
    p_fig210_cap = None
    p_body_ref = None

    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t.startswith("以母型 70×70×5 mm 方管为基准，选取减薄壁厚"):
            p_body_ref = p
            # Clarify the three quantities cleanly (2 geometric inertia quantities + 1 displacement response)
            if "不可混称为同一刚度变化率" not in t:
                t_new = re.sub(
                    r"而\s*LC2\s*悬臂挠度变化仅\s*[−-]0\.19%",
                    "而整机 LC2 悬臂挠度变化为 −0.19%（单管惯性矩 I_{x} 的 +27.5%、理想桁架等效惯性矩 I_{eq} 的 −6.42% 与整机挠度 u_{y} 的 −0.19% 分别对应两种截面几何量与一种三维位移响应，不可混称为同一刚度变化率）",
                    t,
                )
                assert t_new != t, f"P{i} three-level replacement did not match! text={t}"
                set_para_text_keep_style(p, t_new)
                print(f"CH2 P{i}: clarified three-level distinct physical quantities (Ix, Ieq, uy)")
            done_p54 = True
        elif t.startswith("式（2-13）与式（2-14）中，钢材密度"):
            if "等壁厚" not in t:
                t_new = re.sub(
                    r"即得单根理论质量（kg），再除以长度\s*L\s*并乘以\s*10[\u2060]?3\s*得等效线质量（kg/m）。",
                    "即得单根理论质量（kg），再除以长度 L 并乘以 10^{3} 得等效线质量（kg/m）；需要说明的是，仅在等壁厚（t_{1} = t_{2} = t）且外宽 b(s)、外高 h(s) 沿轴线性收窄时，截面积 A(s) = 2t[b(s)+h(s)−2t] 呈严格线性变化，式（2-14）末项的梯形面积均值等号精确成立，若壁厚同步变化则须直接保留前项积分计算。",
                    t,
                )
                assert t_new != t, f"P{i} Eq (2-14) replacement did not match! text={t}"
                set_para_text_keep_style(p, t_new)
                print(f"CH2 P{i}: added Eq (2-14) equal-wall-thickness linear-area validity condition")
            done_p63 = True
        elif t.startswith("图 2-5 "):
            p_after_fig25 = p
        elif re.match(r"^式中，ρ[\u2060]?a\s*=\s*1\.25\s*kg/m", t):
            new_p70 = (
                "式中，ρ_{a} = 1.25 kg/m^{3} 为空气密度，在最大工作风速 v_{w} = 12 m/s 下理论动压为 90.0 N/m^{2}；"
                "GB/T 3811—2008[7] 第 4.2.2.3.3 条表 15 规定内陆一般风力起重机工作状态最大计算风压为 150 Pa"
                "（注 2 对臂长小于 50 m 的流动式起重机取 125 Pa）。结合本项目不伸缩桥梁检查车工程设计基准与风速限值，"
                "本文第 3～5 章有限元批量计算统一取 p_{w} = 125 Pa 作为内陆 6 级工作风基准输入，"
                "并同步设置 7 级 195 Pa 与 8 级 280 Pa 沿海提级计算档位（具体工程定型时应复核项目设计文件及公路桥梁悬挂式检查车标准 JT/T 1430—2022）；"
                "C 为格构桁架风力体型系数；A_{0} 与 φ 分别为结构迎风轮廓面积和迎风面充实率。"
            )
            set_para_text_keep_style(p, new_p70)
            print(f"CH2 P{i}: fixed P70 wind pressure standard citation (GB/T 3811 Table 15 + 125 Pa basis)")
            done_p70 = True
        elif t.startswith("由式（2-16）～（2-18）的静力平衡与弯矩传力机理可见"):
            new_p75 = (
                "由式（2-16）～（2-18）的静力平衡与弯矩传力机理可见，因两侧 7.35 m 外伸悬臂远长于中部 4.20 m 轨距，"
                "支承门架外侧及水平—斜段 32° 折线法兰节点成为全车负弯矩与剪力峰值集中区。"
                "对称满载工况下，双门架均衡分担整机竖向荷载，悬臂负弯矩对水平段跨中正弯矩起到一定卸载作用；"
                "单侧悬臂偏载工况下，加载侧门架轮压、斜弦拉压轴力及端部竖向挠度同步升高并伴随横向倾覆力矩，"
                "须确保非加载侧门架支反力 R_{A} > 0，并按 GB/T 3811—2008 第 8.1.4 条表 54 所列抗倾覆载荷组合"
                "（基本稳定性 1.5 P_{Q}、动态稳定性 1.3 P_{Q} + P_{WⅡ} + P_{D}）校核稳定力矩与倾覆力矩之比 K_{q} > 1.0"
                "（工程设计按企业内控裕度取 [K_{q}] = 1.50）。空间桁架多工况三维内力、应力与位移场分布将在第 3 章通过 ANSYS APDL 有限元模型定量求解。"
            )
            set_para_text_keep_style(p, new_p75)
            print(f"CH2 P{i}: fixed P75 Table 54 overturning citation")
            done_p75 = True
        elif t.startswith("鉴于截面内腔非自交与板件宽厚比合格仅能证明单根管材截面几何有效"):
            new_p109 = (
                "鉴于截面内腔非自交与板件宽厚比合格仅能证明单根管材截面几何有效，并不能自动推出整段连续参数区间内的法兰、踏步、加强筋与门架接口均绝对无干涉，"
                "本文将主弦杆参数边界严格划分为四级递进层次，明确区分程序允许范围、几何可再生范围、商业软件实运行离散装配核验范围与力学合规解集："
                "① 第一级为语义允许输入域 Ω_{sem}（外廓 [20, 500] mm、壁厚 [1, 40] mm，程序字典边界，用于拦截明显荒谬输入）；"
                "② 第二级为几何可再生执行域 Ω_{exec}（外廓 [40, 200] mm、壁厚 [2, 12] mm，满足内腔 b−2t>0 及式（2-7）宽厚比 ≤32.5，保障单零件草图与拉伸不退化）；"
                "③ 第三级为实机离散装配验证集 Ω_{cad}，由本机 SolidWorks 2018 隔离副本重建与 451 实例全量 B-rep 干涉审计实测确定"
                "（表 2-11 与第 5 章验证了 C0～C5 六组典型方案：纯壁厚减薄 C1（70×70×4）严格零新增干涉；多域外扩与增厚方案 C3（70×80×5）、C4（80×80×6）与 C5（90×90×6）"
                "剥离原始母版重复管后的净增干涉体积分别为 +404.23、+710.21 与 +634.46 cm^{3}；"
                "进一步对 C4 实施逐对定位审计表明，其净增干涉并非单纯的管端焊口余量，而是由 6 mm 花纹走道/踢脚板贴边（+369.25 cm^{3}，占 52.0%）、"
                "H150 门架与筋板角部（+188.40 cm^{3}，占 26.5%）及管端相贯焊口（+167.82 cm^{3}，占 23.6%）构成，须在后续 2D 工艺出图与下料阶段按板厚增量同步修切板边及筋板切角，"
                "而驱动/轨道间隙与紧固件均保持零新增干涉。由于 C3～C5 同步变更了材料及其他结构域参数且现有离散样本未在 85 mm 处呈现单调突变拐点，"
                "本文仅将外廓 [60, 85] mm、壁厚 [3, 8] mm 界定为当前工程优先推荐区间 Ω_{prac}，任何新参数组合均须逐案开展实际装配干涉复核）；"
                "④ 第四级为力学合规可行解集 Ω_{mech}，由第 3 章多工况静力/踩踏/模态/疲劳约束最终筛出。基础三层数值嵌套关系及预留变截面收窄比 η_{h}、η_{b} 按式（2-25）界定："
            )
            set_para_text_keep_style(p, new_p109)
            print(f"CH2 P{i}: reconciled §2.3.4 with Table 2-11 & tightened 85 mm claim")
            done_p109 = True
        elif t.startswith("图 2-10 "):
            p_fig210_cap = p

    assert done_p54 and done_p63 and done_p70 and done_p75 and done_p109

    # 2e. Add concise Steel-to-Aluminum Material Split paragraph right after Fig 2-5 (in §2.2.2)
    if p_after_fig25 is not None:
        # Check idempotency
        already_al = any("在多材料轻量化选型层面，需将走道铺板换材与主承重桁架换材区分讨论" in p.text for p in doc.paragraphs)
        if not already_al:
            insert_para_after(
                p_after_fig25,
                "在多材料轻量化选型层面，需将走道铺板换材与主承重桁架换材区分讨论："
                "（1）走道铺板换材（G6 域）：铝合金弹性模量（约 69～71 GPa）约为 Q355B 钢材（206 GPa）的 1/3，由薄板弯曲刚度 D ∝ Et^{3} 可知，"
                "将 4 mm 钢走道板换为 6 mm 5052-H32 或 5083-H116 铝合金花纹板时，板件抗弯刚度比约为 (70/206)×(6/4)^{3} ≈ 1.15，属于近似等抗弯刚度的规格匹配，"
                "且限定在同面积铺板件口径下可实现约 48% 减重（1 − 2700×6/(7850×4) = 48.4%），不改变主桁架焊接工艺；"
                "（2）主承重桁架换材（G1～G4 域）：在极致减重场景下系统亦支持主桁架改用 6061-T6 或 6082-T6 铝合金（如第 5 章验证矩阵中的 C5 方案即采用 6082-T6 铝合金 90×90×6 主弦桁架），"
                "但须通过显著扩廓增厚补偿低模量并重点接受第 3 章大悬臂挠度与焊接接头疲劳校核。",
                clone_style_from=p_body_ref,
            )
            print("CH2: added Steel-to-Aluminum deck vs main-truss material split paragraph after Fig 2-5")

    # 2f. Insert NEW Fig 2-11 (G1~G8 8-Domain Parametric Assembly + Real NL Instruction) right after Fig 2-10
    if p_fig210_cap is not None:
        already_211 = any(p.text.strip().startswith("图 2-11 ") for p in doc.paragraphs)
        if not already_211:
            p_intro = insert_para_after(
                p_fig210_cap,
                "为直观呈现上述参数化白名单在三维整机总装中的空间覆盖范围及自然语言指令到统一参数字典的解析路径，"
                "图 2-11 给出了 G1～G8 八结构域三维总装标注（实控 74/113 种独立零件、451/714 个活动实例，占总装基准质量的 91.76%）"
                "及一条典型复合修改指令的映射与澄清示例：指令中参数完备的上弦改型子项直接映射至 G1 并触发横管长度联动补偿，"
                "而未指定具体合金牌号的走道板换铝子项则在进入软件执行前被规则校验层拦截并触发交互澄清，防止系统擅自猜测材料牌号。",
                clone_style_from=p_body_ref,
            )
            # Image paragraph (centered, keep_with_next=True)
            p_img = insert_para_after(p_intro, "", clone_style_from=p_fig210_cap)
            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_img.paragraph_format.first_line_indent = Cm(0)
            p_img.paragraph_format.keep_with_next = True
            p_img.paragraph_format.space_before = Pt(4)
            p_img.paragraph_format.space_after = Pt(2)
            p_img.add_run().add_picture(str(FIG2_11_PNG), width=Cm(15.0))
            # Caption paragraph
            p_cap = insert_para_after(
                p_img,
                "图 2-11 不伸缩单层桥梁检查车 G1～G8 八结构域参数化总装范围与自然语言指令解析映射示例",
                clone_style_from=p_fig210_cap,
            )
            p_cap.paragraph_format.keep_with_next = False
            print("CH2: embedded NEW Fig 2-11 cleanly right after Fig 2-10 (zero renumbering)")

    doc.save(str(CH2_DOCX))
    print(f"SAVED {CH2_DOCX.name}")


# ==============================================================================
# 3. WORD COM REFRESH TOC + EXPORT PDFS + RENDER MODIFIED PAGES
# ==============================================================================
def export_and_render(docx_path: Path, pdf_name: str, match_terms: list[str], tag: str) -> None:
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
    print(f"{tag}: {pdf_name} -> {len(pdf)} pages")
    rendered = []
    blank_pages = []
    for pno in range(len(pdf)):
        txt = pdf[pno].get_text("text")
        if len(txt.strip()) < 25 and len(pdf[pno].get_images()) == 0:
            blank_pages.append(pno + 1)
        if any(m in txt for m in match_terms):
            out_png = OUT_QA / f"{tag}_p{pno + 1:02d}.png"
            pdf[pno].get_pixmap(dpi=140).save(str(out_png))
            rendered.append(pno + 1)
    print(f"  Rendered {len(rendered)} pages for {tag}: {rendered} | blank_pages={blank_pages}")
    pdf.close()


def main() -> None:
    revise_ch1()
    revise_ch2()
    export_and_render(CH1_DOCX, "ch1_round4.pdf", ["图 1-1 ", "图 1-6 ", "图 1-7 ", "已有研究表明，有限元反馈"], "ch1")
    export_and_render(
        CH2_DOCX,
        "ch2_round4.pdf",
        ["表 15", "表 54 所列", "h(s)", "不可混称为同一刚度变化率", "走道铺板换材与主承重桁架换材", "图 2-10 ", "图 2-11 ", "404.23"],
        "ch2",
    )


if __name__ == "__main__":
    main()
