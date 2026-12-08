# -*- coding: utf-8 -*-
"""
Chapter 1 Round-2 Blind-Review Final Polish Script.
Addresses all Codex Round-2 critiques cleanly:
  1. Compresses generic Text-to-CAD prose in §1.2.3 and adds a focused peer-reviewed review
     of Physics-Informed GP / CoKriging & Surrogate-Assisted Constrained Structural BO ([58]-[62]),
     explicitly distinguishing inherited theory vs bridge-car incremental mechanism + adds a row in Table 1-1.
  2. Neutralizes Table 1-2 claims on PI-GP gating (reports coverage PICP, false-safe, false-reject,
     and equal-budget gate-triggered comparison instead of pre-judging universal superiority).
  3. Trims repetitive low-level counts (4758 beams, 33.26w solids, 120+ cases, 53s, R^2=0.9936)
     across §1.2.4, §1.3, §1.4, §1.5 so Ch.1 reads as crisp academic narrative rather than a point-by-point rebuttal.
  4. Removes internal "A+B" shorthand from Fig 1-9 caption & embeds QA-passed Fig 1-8 (fixed Task-2 routing)
     and Fig 1-9 PNGs.
  5. Enforces strict ASME V&V 10 Verification vs Validation & software-execution terminology.
"""
import os
import re
import shutil
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls
import win32com.client as win32
import fitz
from PIL import Image, ImageDraw

CH1_DIR = r"E:\毕业论文\02已写论文\第一章"
DOCX_PATH = os.path.join(CH1_DIR, "第一章_绪论——final.docx")
BACKUP_R2_PATH = os.path.join(CH1_DIR, "第一章_绪论——final_二轮修订前备份.docx")

BUNDLE_DIR = os.path.join(CH1_DIR, "第1章_最终图件与可编辑源文件汇总")
DIR_PNG = os.path.join(BUNDLE_DIR, "01_论文终版高清图_600DPI")
FIG1_8_PNG = os.path.join(DIR_PNG, "图1-8_双任务受控语义解析与PI-GP门禁核心架构.png")
FIG1_9_PNG = os.path.join(DIR_PNG, "图1-9_桥梁检查车受控智能变型设计总体技术路线.png")

VERIFY_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\verify_ch1_round2"
PDF_PATH = os.path.join(VERIFY_DIR, "ch1_round2_final.pdf")
PAGE_PNG_DIR = os.path.join(VERIFY_DIR, "pages")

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


def rewrite_keep_ppr(p, text, size_pt=12, bold=False):
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)
    append_rich_runs(p, text, size_pt=size_pt, bold=bold)


def insert_p_before(ref_p, text, template_p, size_pt=12):
    new_p = ref_p.insert_paragraph_before("")
    # Copy pPr from template_p cleanly
    old_ppr = template_p._p.find(qn("w:pPr"))
    if old_ppr is not None:
        from copy import deepcopy
        cur_ppr = new_p._p.find(qn("w:pPr"))
        if cur_ppr is not None:
            new_p._p.remove(cur_ppr)
        new_p._p.insert(0, deepcopy(old_ppr))
    append_rich_runs(new_p, text, size_pt=size_pt)
    return new_p


def set_cell_margins(cell, top=20, bottom=20, left=24, right=24):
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


def build_three_line_tbl(doc, headers, rows, col_widths_cm, font_pt=7.5, left_align_cols=None):
    left_align_cols = set(left_align_cols or [])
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
        set_cell_margins(cell, top=22, bottom=22, left=20, right=20)
        cell._tc.get_or_add_tcPr().append(parse_xml(f'''
            <w:tcBorders {nsdecls("w")}>
                <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
            </w:tcBorders>
        '''))
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0.4)
        p.paragraph_format.space_after = Pt(0.4)
        p.paragraph_format.line_spacing = Pt(10.5)
        p.paragraph_format.keep_with_next = True
        append_rich_runs(p, htext, size_pt=font_pt, bold=True)

    for rdata in rows:
        row = tbl.rows[rows.index(rdata) + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, val in enumerate(rdata):
            cell = row.cells[j]
            cell.width = Cm(col_widths_cm[j])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(cell, top=16, bottom=16, left=20, right=20)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j in left_align_cols else WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0.3)
            p.paragraph_format.space_after = Pt(0.3)
            p.paragraph_format.line_spacing = Pt(10.5)
            p.paragraph_format.keep_with_next = False
            append_rich_runs(p, str(val), size_pt=font_pt)
    return tbl


def replace_table(doc, old_tbl, headers, rows, col_widths_cm, font_pt=7.5, left_align_cols=None):
    new_tbl = build_three_line_tbl(doc, headers, rows, col_widths_cm, font_pt=font_pt, left_align_cols=left_align_cols)
    old_tbl._tbl.addnext(new_tbl._tbl)
    old_tbl._tbl.getparent().remove(old_tbl._tbl)
    return new_tbl


def replace_image_before_caption(doc, cap_p, new_png_path, width_cm=15.0):
    all_ps = doc.paragraphs
    idx = [x._p for x in all_ps].index(cap_p._p)
    img_p = all_ps[idx - 1]
    for child in list(img_p._p):
        if child.tag != qn("w:pPr"):
            img_p._p.remove(child)
    img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    img_p.paragraph_format.first_line_indent = Cm(0)
    img_p.paragraph_format.keep_with_next = True
    img_p.add_run().add_picture(new_png_path, width=Cm(width_cm))
    print(f"REPLACED IMAGE ABOVE '{cap_p.text[:25]}' -> {os.path.basename(new_png_path)}")


def main():
    if not os.path.exists(BACKUP_R2_PATH):
        shutil.copy2(DOCX_PATH, BACKUP_R2_PATH)
        print(f"CREATED R2 BACKUP -> {BACKUP_R2_PATH}")
    else:
        print(f"USING R2 BACKUP -> {BACKUP_R2_PATH}")

    doc = Document(BACKUP_R2_PATH)

    def is_toc(p):
        sn = p.style.name if p.style else ""
        return sn.lower().startswith("toc") or ("PAGEREF" in p._p.xml)

    def find_p(substr):
        for p in doc.paragraphs:
            if not is_toc(p) and substr in p.text:
                return p
        raise RuntimeError(f"Paragraph not found: {substr}")

    def find_cap(prefix):
        for p in doc.paragraphs:
            if not is_toc(p):
                s = p.text.strip().replace(" ", "")
                if s.startswith(prefix.replace(" ", "")) and len(s) < 95:
                    return p
        raise RuntimeError(f"Caption not found: {prefix}")

    # ==========================================================================
    # 1. §1.2.3: Compress generic CAD-gen review & add PI-GP / Constrained BO review
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("随着大语言模型在语义理解、代码生成与工具调用方面能力的跃升"),
        "随着大语言模型在语义理解、代码生成与工具调用方面能力的跃升，其在计算机辅助设计与工程仿真领域的应用迅速拓展。"
        "Zhang 等^[29] 在《ACM Computing Surveys》的综述中明确指出，“自然语言理解、几何合法性满足、工程约束遵守与软件准确执行”"
        "分属不同层面的技术挑战，不能仅凭语法合法便认定模型具备可靠的工程设计能力。结合本文桥梁检查车变型设计与代理门禁寻优主线，"
        "当前强相关研究主要集中在以下五条技术脉络。"
    )

    # Compress generic Text-to-CAD paragraph cleanly (~320 chars instead of 630 chars)
    p54 = find_p("第一，领域约束下的文本驱动参数化CAD生成与编辑")
    rewrite_keep_ppr(
        p54,
        "第一，领域约束下的文本驱动参数化 CAD 生成与编辑。在序列生成与局部可控编辑方面，Text2CAD^[30]、CAD-Llama^[31]、Liao 等^[32] 与 "
        "CADmium^[33] 将自然语言映射为参数化建模序列或 JSON 构造指令，FlexCAD^[34] 进一步实现草图至实体六层级的局部可控修改（如图 1-6 所示），"
        "其“仅改指定局部特征、保持其余几何不变”的思路与工程变型设计高度契合。在驱动 CAD 软件方面，LLM4CAD^[35]、Query2CAD^[36]、"
        "Hepworth^[37]、Känsälä 等^[38] 与 Liu 等^[39] 分别基于 FreeCAD、OpenSCAD 与 SolidWorks 探索了脚本生成及领域专用约束迭代纠错。"
        "上述工作验证了自然语言接入 CAD 的可行性，但多聚焦单零件几何外形，尚缺乏针对大型装配体多域参数权限与双软件版本一致性的严密约束。"
    )

    # Insert new 4th strand (PI-GP / Physics-Informed CoKriging / Constrained Structural BO) before old "第四，领域知识检索增强"
    p_rag = find_p("第四，领域知识检索增强、工具调用范式与长上下文状态管理")
    p_pigp_review = insert_p_before(
        p_rag,
        "第四，物理引导高斯过程与代理辅助受约束结构优化。在昂贵有限元仿真约束下，如何借助物理先验与代理不确定度指导候选筛选已形成重要研究脉络。"
        "在物理信息高斯过程方面，Raissi 等^[58] 将线性微分算子嵌入高斯过程协方差核，证明物理方程先验可显著降低小样本学习误差；"
        "Yang 等^[59] 进一步提出物理信息 CoKriging（Physics-informed CoKriging），通过多保真高斯过程融合低保真物理模型与稀疏高保真数据，"
        "有效改善数据—模型融合与外推能力。在代理辅助受约束结构优化方面，Wang 等^[61] 系统综述了面向昂贵黑箱约束的贝叶斯优化进展；"
        "Mathern 等^[60] 将多目标受约束贝叶斯优化引入结构设计，利用高斯过程后验分布量化不等式约束可行概率以平衡探索与可行性；"
        "Røstum 等^[62] 近期进一步面向桥梁主梁提出高效多目标受约束贝叶斯优化方法，显著压缩了高耗时有限元评估预算。"
        "上述研究奠定了“物理先验入核/均值 + 代理后验不确定度筛选”的方法基础，因此本文并非简单套用高斯过程，而是在继承既有灰箱克里金与"
        "机会约束思想的基础上，针对桥梁检查车做出两项具体增量：① 围绕钢/铝弹性模量跨 3 倍的多材料体系与大悬臂空间桁架移轴刚度机理，"
        "构造 11 维无量纲物理特征及对数物理残差映射，强化稀疏样本下的跨材料域外泛化能力；② 将主桁架机会约束置信上界与走道铺板局部踩踏"
        "确定性力学规则耦合，嵌入大语言模型 ReAct 闭环的求解前门禁，使不确定度筛选直接服务于自然语言候选提议与高保真有限元在线校准，"
        "而非仅局限于纯数值向量空间中的固定迭代寻优。",
        template_p=p_rag,
        size_pt=12
    )

    # Renumber old "第四" -> "第五"
    rewrite_keep_ppr(
        p_rag,
        p_rag.text.replace("第四，领域知识检索增强", "第五，领域知识检索增强", 1)
    )

    # ==========================================================================
    # 2. §1.2.4: Update Table 1-1 intro, add PI-GP/BO row, tighten P66/P69/P70, swap Fig 1-8
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("综合上述国内外研究现状，表 1-1 从多轮状态管理"),
        "综合上述国内外研究现状，表 1-1 从多轮状态管理、直接与派生参数区分、修改权限与代理门禁、执行后软件读回核验以及任务验证口径五个"
        "细粒度机制维度，对主流研究类别及最接近本文的代表性工作（Hepworth^[37]、宋立楠^[40]、孟祥鹏等^[41]、Jadhav 与 Farimani^[57]、"
        "Yang 等^[59]、Mathern 等^[60] 及 Røstum 等^[62]）进行审慎对照（原文未涉及或未披露项均客观标注“未报告”或“范围未涉及”）。"
    )

    t1_headers = [
        "对比类别 / 代表工作",
        "多轮状态与独立变量保持",
        "直接 / 派生参数区分",
        "修改权限与代理门禁",
        "双软件同步与读回核验",
        "验证任务与核心指标",
    ]
    t1_rows = [
        [
            "传统桥检车分析优化\n（和丽梅^[9]、蔡池兰等^[12]、Xue 等^[13]）",
            "范围未涉及（人工配置数值变量）",
            "优化模型内隐式设定",
            "算法内置显式力学约束，范围未涉语义校验",
            "多为单一 FEA 优化或单向几何导入",
            "静动力校核、减重率与代理拟合精度",
        ],
        [
            "常规 CAD/CAE 二次开发\n（林家祥等^[17]、兰朋等^[18]、Lin 等^[19]）",
            "基于固定窗体表单管理状态",
            "程序硬编码固定关联尺寸",
            "表单控件上下限限制，范围未涉自然语言澄清",
            "支持特定模板联动，读回粒度因平台而异",
            "模板重建成功率与参数化出图效率",
        ],
        [
            "通用文本驱动 CAD\n（Text2CAD^[30]、CAD-Llama^[31]、Hepworth^[37]）",
            "Hepworth^[37] 探索迭代修改；其余多为单轮生成",
            "偏重草图特征序列，未报告工程派生补偿",
            "侧重几何语法合法性；未报告行业力学权限分级",
            "聚焦三维几何生成，范围未涉有限元同步",
            "几何重建率、IoU/Chamfer 距离与特征成功率",
        ],
        [
            "跨软件代理与 LLM+FEA\n（宋立楠^[40]、孟祥鹏等^[41]、Jadhav 等^[57]）",
            "支持参数状态管理或 FEA 反馈迭代；未报告独立变量保持率",
            "侧重构件转换或 2D 杆系截面，未涉三维装配派生",
            "依赖规则/提示或直接由 FEA 筛解；未报告不确定度代理门禁",
            "实现 Revit/NX 联动或 2D 有限元；未报告 3D 总装读回容差",
            "案例任务完成度或 2D 桁架减重评估次数",
        ],
        [
            "物理引导代理与受约束 BO\n（Yang 等^[59]、Mathern 等^[60]、Røstum 等^[62]）",
            "范围未涉及（纯数值设计向量迭代）",
            "仅面向显式数值变量，未涉自然语言语义映射",
            "利用物理先验与后验可行概率筛选昂贵数值仿真",
            "范围未涉及（多耦合解析/单一 FEA 求解器）",
            "代理预测误差、可行域探索与仿真评估预算",
        ],
        [
            "本文方法（不伸缩单层桥检车）",
            "版本快照继承 + 显式考核未指定独立变量保持率",
            "统一字典显式区分八域直接变量、派生补偿与锁定拓扑",
            "六层确定性程序校验 + 跨材料 PI-GP 机会约束预筛门禁",
            "SolidWorks 隔离事务（10^{-5} mm 写入—读回验收 + 逐对干涉审计）与锁定 APDL 模板",
            "规则基线与消融（生成/拦截分离）、门禁覆盖率与误杀审计、三流程解耦耗时",
        ],
    ]
    replace_table(doc, doc.tables[0], t1_headers, t1_rows, [2.75, 2.35, 2.35, 2.55, 2.55, 2.55], font_pt=7.2, left_align_cols={0, 1, 2, 3, 4, 5})

    rewrite_keep_ppr(
        find_p("（2）跨软件双模型版本同步问题"),
        "（2）跨软件双模型版本同步问题（聚焦“如何使参数、CAD 与 CAE 严格对应同一设计版本”）。重点解决八结构域与钢/铝多材料"
        "统一参数字典构建、毫米/米量纲转换、SolidWorks 隔离副本事务重建与参数写入—读回验收（含 B-rep 逐对干涉审计）以及指纹锁定 "
        "APDL 梁—壳混合模板的同步注入与失败全量回滚机制（对应第 2、3、5 章）。"
    )
    rewrite_keep_ppr(
        find_p("（3）双重工程可控性与高效寻优门禁问题"),
        "（3）双重工程可控性与高效寻优门禁问题（聚焦“如何拦截非法候选并评估不确定度门禁对高耗时有限元寻优的作用”）。"
        "采用“语义与执行解耦”原则，前端构建六层确定性程序校验闸门识别非法/越权输入并组织澄清；中端针对目标驱动寻优任务，"
        "引入融合第 3 章力学先验与走道板局部规则的物理引导高斯过程（PI-GP）机会约束门禁，在调用高耗时三维有限元批处理前执行毫秒级风险预筛，"
        "后端以确定性力学评价驱动 LLM-ReAct 受约束迭代或人工接管（对应第 3、4、5 章）。"
    )

    cap18 = find_cap("图1-8")
    replace_image_before_caption(doc, cap18, FIG1_8_PNG, width_cm=15.0)

    # ==========================================================================
    # 3. §1.3 & §1.4 & §1.5: Compress repetitive low-level numbers, remove "A+B",
    #    neutralize Table 1-2, align ASME V&V 10 Verification vs Validation wording
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("（1）桥梁检查车构型力学分析与跨模型统一参数体系构建"),
        "（1）桥梁检查车构型力学分析与跨模型统一参数体系构建（第 2 章）。厘清多口径质量关系，建立分层辨析单管/理想桁架/整车刚度的"
        "空间刚架虚功校核体系；在 SolidWorks 中实装等截面模板 A/B 与八结构域多材料参数化映射（并将多截面模板 C 与变截面模板 D 明确"
        "界定为概念预留接口），确立四级递进参数边界、统一语义字典及参数写入—读回核验规范。"
    )
    rewrite_keep_ppr(
        find_p("（2）梁-壳混合有限元四维验证与多物理主动约束边界研究"),
        "（2）梁—壳混合有限元数值核验与多物理主动约束边界研究（第 3 章）。建立梁单元主桁架与显式壳单元防滑走道铺板耦合的参数化 APDL 模型，"
        "参考 ASME V&V 10 的计算验证（Verification）原则开展解析平衡、网格收敛、保真度敏感性及焊接节点实体子模型多级数值核验（明确区分数值"
        "核验与尚缺实车试验数据的物理确认）；系统揭示风载—动载包络、走道板局部踩踏幂律解耦、二维主动约束转移相图、检修口局部补强及焊接"
        "热点疲劳瓶颈，为第 4 章交付量化约束判据与无量纲力学先验。"
    )
    rewrite_keep_ppr(
        find_p("（3）物理引导代理模型与大模型协同的受约束智能设计方法"),
        "（3）物理引导代理模型与大模型协同的受约束智能设计方法（第 4 章）。面向显式修改与目标驱动两类任务，构建基于领域知识检索、"
        "状态快照继承与 JSON Diff 的受控语义解析机制及六层确定性校验闸门；将第 3 章力学先验与走道板判据融入复合核高斯过程，建立 "
        "PI-GP 代理模型与机会约束预筛门禁并与 LLM-ReAct 闭环耦合，通过规则解析基线、交叉验证、跨材料外推审计及门禁触发场景等预算对照，"
        "客观评估各机制的预测可靠性、拦截能力与计算代价。"
    )
    rewrite_keep_ppr(
        find_p("（4）智能变型设计原型平台集成实现与多场景工程验证"),
        "（4）智能变型设计原型平台集成实现与多场景软件实运行验证（第 5 章）。基于 C#/WPF 集成版本快照管理、SolidWorks 隔离事务重建、"
        "ANSYS APDL 批处理调度及 2D 工艺图/校核报告自动交付；开展多材料跨结构域方案的商业软件实运行重建、跨软件质量趋势一致性分析与"
        "逐对 B-rep 干涉分类审计，并通过“传统人工—表单输入—自然语言智能体”三流程对照解耦评估工程效能与应用边界。"
    )

    rewrite_keep_ppr(
        find_p("在研究方法上，本文遵循"),
        "在研究方法上，本文遵循“工程基准先行、物理先验赋能、语义与执行解耦、分层对照验证”的思路：首先打通不依赖大模型的“统一参数快照 "
        "→ SolidWorks 隔离事务重建与读回 → 梁—壳显式铺板 APDL 批处理求解”确定性基准链路，确保几何与力学底座独立可复核；继而基于第 3 章"
        "揭示的力学先验构建 PI-GP 代理模型并评估其不确定度覆盖与门禁可靠性；最终在前端集成领域知识检索、受控 JSON Diff 解析、六层确定性校验"
        "与 LLM-ReAct 闭环策略，使大模型既能准确转译显式指令，又能在确定性规则与物理代理双重门禁约束下开展受控轻量化寻优。"
    )

    # Neutralize Table 1-2
    t2_headers = ["拟评估的研究问题 / 核心维度", "实验载体与对照基线", "严格界定的量化评价口径"]
    t2_rows = [
        [
            "显式指令参数解析与意图理解准确性",
            "第 4 章多类型离线任务集（对照确定性规则解析基线）",
            "校验前原始生成正确率、完整任务正确率、未指定独立变量保持率",
        ],
        [
            "六层确定性校验闸门的拦截与防误拒能力",
            "第 4 章非法/越权/歧义隔离测试集",
            "非法与越权候选拦截率、合法方案误拒率、缺失/歧义交互澄清准确度",
        ],
        [
            "PI-GP 代理精度与机会约束门禁可靠性",
            "第 4 章 5 折交叉验证、跨材料域外（OOD）外推与合规筛查审计",
            "R^{2}/MAPE/RMSE、Wilcoxon 检验、名义 95% 区间覆盖率（PICP）、越界误放行率与保守误拦截率",
        ],
        [
            "门禁机制对闭环寻优效率与方案质量的影响",
            "第 4 章 ReAct 智能体消融与门禁触发场景等预算对照实验",
            "相同 ANSYS 预算下的首轮与最终合规率、无效有限元节省次数、门禁误拦截统计与终选方案质量",
        ],
        [
            "双模型同步稳定性与干涉一致性核验",
            "第 5 章多材料多域方案 SolidWorks + ANSYS 商业软件实运行审计",
            "10^{-5} mm 写入—读回验收一致率、特征错误数、失败回滚、跨软件质量趋势相关性与逐对 B-rep 干涉分类定位",
        ],
        [
            "智能原型系统工程设计综合效能评估",
            "第 5 章“传统人工—表单输入—自然语言智能体”三流程对照实验",
            "解耦统计人工交互与操作耗时、商业软件求解等待耗时、返工次数与端到端总耗时",
        ],
    ]
    replace_table(doc, doc.tables[1], t2_headers, t2_rows, [4.30, 5.20, 5.60], font_pt=8.2, left_align_cols={0, 1, 2})
    cap_t2 = find_cap("表1-2")
    cap_t2.paragraph_format.keep_with_next = True
    cap_t2.paragraph_format.page_break_before = True

    # Update Fig 1-9 caption (remove internal "A + B 融合六章制") & swap refreshed PNG
    cap19 = find_cap("图1-9")
    rewrite_keep_ppr(cap19, "图 1-9 面向双类任务的桥梁检查车受控智能变型设计总体技术路线（自主绘制）", size_pt=10.5)
    replace_image_before_caption(doc, cap19, FIG1_9_PNG, width_cm=15.0)

    # Trim repetitive numbers in §1.5 Chapter Arrangement
    rewrite_keep_ppr(
        find_p("第 2 章为不伸缩单层桥梁检查车构型设计与跨模型统一参数体系构建"),
        "第 2 章为不伸缩单层桥梁检查车构型设计与跨模型统一参数体系构建。分析研究对象的构型限界、多口径质量构成与分层刚度特性，"
        "建立空间刚架无重复计入挠度校核式与统一设计限值；完成 SolidWorks 自顶向下多域参数化建模（实装模板 A/B 与八结构域联动，"
        "概念性预留多截面模板 C 与变截面模板 D），确立四级边界体系、统一语义参数字典与双软件映射规范，并通过代表性参数变更软件实运行"
        "记录核验跨软件一致性。"
    )
    rewrite_keep_ppr(
        find_p("第 3 章为桥梁检查车结构力学分析与多维约束边界研究"),
        "第 3 章为桥梁检查车结构力学分析与多维约束边界研究。建立梁单元主桁架与显式壳单元防滑走道铺板耦合的锁定 APDL 模型，"
        "参考 ASME V&V 10 数值核验原则完成解析平衡、网格收敛、保真度敏感性及焊接节点实体子模型标定；系统开展风载—动载包络、"
        "大悬臂几何非线性与屈曲分析、八域灵敏度、走道板材质—厚度解耦、二维主动约束转移相图、检修口局部补强及预应力模态避振与"
        "焊接热点疲劳评估，向第 4 章交付量化约束判据与物理先验。"
    )
    rewrite_keep_ppr(
        find_p("第 4 章为物理引导代理模型与大模型协同的受约束智能设计方法"),
        "第 4 章为物理引导代理模型与大模型协同的受约束智能设计方法。定义显式修改与目标驱动两类任务，建立领域知识检索路由、"
        "状态快照继承、JSON Diff 解析与六层确定性校验闸门；融合第 3 章力学先验与走道板判据构建物理引导高斯过程（PI-GP）代理模型"
        "与机会约束预筛门禁，评估其交叉验证精度、跨材料外推能力与区间覆盖/误放行/误拦截表现；提出代理预筛与有限元计算反馈耦合的 "
        "LLM-ReAct 闭环寻优方法，并通过规则解析基线与门禁触发场景等预算对照系统评估各模块贡献。"
    )
    rewrite_keep_ppr(
        find_p("第 5 章为智能变型设计原型系统实现与多场景工程验证"),
        "第 5 章为智能变型设计原型系统实现与多场景工程验证。设计并实现集自然语言交互、RAG/PI-GP/六层校验引擎、版本快照管理、"
        "SolidWorks 隔离事务重建、ANSYS 批处理求解以及 2D 工艺图/校核报告自动生成于一体的 C#/WPF 原型平台；开展跨材料多域方案的"
        "商业软件实运行重建、跨软件质量趋势一致性分析与逐对 B-rep 干涉分类审计，并通过三流程对照实验量化评估工程效能与适用边界。"
    )

    # ==========================================================================
    # 4. Append verified References [58]-[62]
    # ==========================================================================
    p57 = find_p("[57] JADHAV")
    new_refs = [
        "[58] RAISSI M, PERDIKARIS P, KARNIADAKIS G E. Machine learning of linear differential equations using Gaussian processes[J]. Journal of Computational Physics, 2017, 348: 683-693. DOI: 10.1016/j.jcp.2017.07.050.",
        "[59] YANG X, BARAJAS-SOLANO D A, TARTAKOVSKY G, et al. Physics-informed CoKriging: a Gaussian-process-regression-based multifidelity method for data-model convergence[J]. Journal of Computational Physics, 2019, 395: 410-431. DOI: 10.1016/j.jcp.2019.06.041.",
        "[60] MATHERN A, STEINHOLTZ O S, SJÖBERG A, et al. Multi-objective constrained Bayesian optimization for structural design[J]. Structural and Multidisciplinary Optimization, 2021, 63(2): 689-701. DOI: 10.1007/s00158-020-02720-2.",
        "[61] WANG X, JIN Y, SCHMITT S, et al. Recent advances in Bayesian optimization[J]. ACM Computing Surveys, 2023, 55(13s): 1-36. DOI: 10.1145/3582078.",
        "[62] RØSTUM H H, MORLIER J, GROS S, et al. Efficient multi-objective constrained Bayesian optimization of bridge girder[J]. Structural and Multidisciplinary Optimization, 2025, 68(10): 214. DOI: 10.1007/s00158-025-04157-x.",
    ]
    from copy import deepcopy
    prev_p = p57
    ref_ppr = p57._p.find(qn("w:pPr"))
    for ref_txt in new_refs:
        if any(p.text.strip().startswith(ref_txt[:4]) for p in doc.paragraphs):
            continue
        new_p = doc.add_paragraph()
        if ref_ppr is not None:
            cur_ppr = new_p._p.find(qn("w:pPr"))
            if cur_ppr is not None:
                new_p._p.remove(cur_ppr)
            new_p._p.insert(0, deepcopy(ref_ppr))
        append_rich_runs(new_p, ref_txt, size_pt=10.5)
        prev_p._p.addnext(new_p._p)
        prev_p = new_p

    doc.save(DOCX_PATH)
    print(f"SAVED CH1 ROUND-2 -> {DOCX_PATH}")

    # ==========================================================================
    # 5. Refresh TOC + Export PDF + Contact Sheets via Word COM
    # ==========================================================================
    os.makedirs(PAGE_PNG_DIR, exist_ok=True)
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(os.path.abspath(DOCX_PATH))
        for toc in wdoc.TablesOfContents:
            toc.Update()
        wdoc.Fields.Update()
        wdoc.Save()
        wdoc.ExportAsFixedFormat(os.path.abspath(PDF_PATH), 17)
        wdoc.Close(False)
    finally:
        word.Quit()

    pdf = fitz.open(PDF_PATH)
    n_pages = len(pdf)
    print(f"EXPORTED CH1 R2 PDF -> {PDF_PATH} ({n_pages} pages)")
    pngs = []
    for i, page in enumerate(pdf):
        pix = page.get_pixmap(dpi=130)
        p_out = os.path.join(PAGE_PNG_DIR, f"p{i+1:02d}.png")
        pix.save(p_out)
        pngs.append(p_out)
    pdf.close()

    # Build 2x3 contact sheets (6 pages/sheet) for fast visual QA
    for s_idx in range(0, len(pngs), 6):
        batch = pngs[s_idx:s_idx + 6]
        ims = [Image.open(p) for p in batch]
        w, h = ims[0].size
        sheet = Image.new("RGB", (w * 3 + 40, h * 2 + 40), (235, 238, 242))
        for k, im in enumerate(ims):
            r, c = divmod(k, 3)
            sheet.paste(im, (10 + c * (w + 10), 10 + r * (h + 10)))
        out_sheet = os.path.join(VERIFY_DIR, f"ch1_r2_contact_{s_idx//6 + 1}.png")
        sheet.save(out_sheet)
        print(f"CONTACT SHEET -> {out_sheet}")


if __name__ == "__main__":
    main()
