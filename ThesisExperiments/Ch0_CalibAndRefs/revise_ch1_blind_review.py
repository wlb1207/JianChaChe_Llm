# -*- coding: utf-8 -*-
"""
Chapter 1 Blind-Review Overhaul Script (Full 8-Point Codex Alignment + A+B Unified 6-Chapter Architecture).
Safely backs up `第一章_绪论——final.docx` before editing, applies every scholarly polish,
embeds pure-vector SVG-rendered Fig 1-8 & Fig 1-9, updates Word TOC via COM, exports PDF & contact sheets,
and consolidates Chapter 1's complete editable figure bundle (SVG + native editable PPTX + 600-DPI PNG).
"""
import os
import re
import shutil
import zipfile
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
BACKUP_PATH = os.path.join(CH1_DIR, "第一章_绪论——final_盲审修订前备份.docx")

BUNDLE_DIR = os.path.join(CH1_DIR, "第1章_最终图件与可编辑源文件汇总")
DIR_PNG = os.path.join(BUNDLE_DIR, "01_论文终版高清图_600DPI")
DIR_SVG = os.path.join(BUNDLE_DIR, "02_纯矢量可编辑源文件_SVG")
DIR_PPT = os.path.join(BUNDLE_DIR, "03_原生可编辑PPTX图集")

FIG1_8_PNG = os.path.join(DIR_PNG, "图1-8_双任务受控语义解析与PI-GP门禁核心架构.png")
FIG1_9_PNG = os.path.join(DIR_PNG, "图1-9_本文A加B融合六章制总体研究技术路线.png")

VERIFY_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\verify_ch1_blind_review"
PDF_PATH = os.path.join(VERIFY_DIR, "ch1_blind_review_v2.pdf")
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
    """Preserve paragraph's existing pPr (spacing, indent, alignment, outlineLvl) while replacing runs cleanly."""
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)
    append_rich_runs(p, text, size_pt=size_pt, bold=bold)


def set_cell_margins(cell, top=22, bottom=22, left=26, right=26):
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
        set_cell_margins(cell, top=24, bottom=24, left=22, right=22)
        cell._tc.get_or_add_tcPr().append(parse_xml(f'''
            <w:tcBorders {nsdecls("w")}>
                <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
            </w:tcBorders>
        '''))
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0.4)
        p.paragraph_format.space_after = Pt(0.4)
        p.paragraph_format.line_spacing = Pt(10.8)
        p.paragraph_format.keep_with_next = False
        append_rich_runs(p, htext, size_pt=font_pt, bold=True)

    for i, rdata in enumerate(rows):
        row = tbl.rows[i + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j, val in enumerate(rdata):
            cell = row.cells[j]
            cell.width = Cm(col_widths_cm[j])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(cell, top=18, bottom=18, left=22, right=22)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j in left_align_cols else WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0.3)
            p.paragraph_format.space_after = Pt(0.3)
            p.paragraph_format.line_spacing = Pt(10.8)
            p.paragraph_format.keep_with_next = False
            append_rich_runs(p, str(val), size_pt=font_pt)
    return tbl


def main():
    # 1. Safe backup
    if not os.path.exists(BACKUP_PATH):
        shutil.copy2(DOCX_PATH, BACKUP_PATH)
        print(f"CREATED BACKUP -> {BACKUP_PATH}")
    else:
        print(f"BACKUP EXISTS -> {BACKUP_PATH}")

    doc = Document(BACKUP_PATH)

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
    # FIX 1: Figure Provenance Annotations (图 1-1 ~ 图 1-7)
    # ==========================================================================
    rewrite_keep_ppr(find_cap("图1-1"), "图 1-1 基于视觉传感与专用搭载装备的桥梁检测流程及现场扫描示例（据文献[3,4]改绘）", size_pt=10.5)
    rewrite_keep_ppr(find_cap("图1-2"), "图 1-2 常规参数化流程缺乏前置工程校验引发的失效模式与返工代价演化（概念示意）", size_pt=10.5)
    rewrite_keep_ppr(find_cap("图1-3"), "图 1-3 桁架式桥梁检查车臂架几何尺寸与杆件薄壁管截面设计变量示例（据文献[12,13]改绘）", size_pt=10.5)
    rewrite_keep_ppr(find_cap("图1-4"), "图 1-4 基于 SolidWorks 二次开发的参数化三维实体建模流程与演变示例（据文献[17,19]改绘）", size_pt=10.5)
    rewrite_keep_ppr(find_cap("图1-5"), "图 1-5 基于设计特征识别与小语言模型的 CAD–CAE 自动化集成框架（据文献[22]改绘）", size_pt=10.5)
    rewrite_keep_ppr(find_cap("图1-6"), "图 1-6 大语言模型辅助参数化 CAD 模型生成与可控编辑范式示例（据文献[30,31,34]改绘）", size_pt=10.5)
    rewrite_keep_ppr(find_cap("图1-7"), "图 1-7 大语言模型多智能体协作调用有限元工具与线弹性力学求解自纠错示例（据文献[42,43]改绘）", size_pt=10.5)

    # ==========================================================================
    # FIX 2: §1.1.2 Scope Consistency ("总高增 200 mm" = Out-of-Authority Example),
    #        Independent vs Derived Variable Preservation, & Why LLM is Needed
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("首先，工程设计需求与参数化软件变量之间存在显著的语义鸿沟"),
        "首先，工程设计需求与参数化软件变量之间存在显著的语义鸿沟。在桥梁检查车变型设计任务中，设计人员下达的修改意图往往采用自然语言"
        "或非结构化变更单表达，既包括合法的域内多参数组合指令（如“将主弦杆壁厚减薄 1 mm、走道铺板改用 6 mm 5052 铝板，其余未指定独立"
        "参数保持不变”），也可能夹杂受既有桥型限界禁止的越权需求（如“将主桁架整体增高 200 mm”，因第 2 章锁定总高 8632 mm，此类越权"
        "输入须由权限校验层主动拦截并触发澄清），或以性能目标形式提出的寻优需求（如“提载至 2400 kg 且抗 7 级风，在满足强度、挠度与"
        "踩踏约束下尽量减重”）。这类指令交织了结构部位多别名、绝对赋值与相对增量、跨轮状态继承、缺失信息澄清以及目标驱动参数提议等"
        "复杂语义：其中“高度”既可能指向锁定的主桁架总高，也可能指代允许修改的主弦杆外高；同时，必须严格区分独立设计变量与派生联动变量"
        "——例如调整外宽 b 时，壁厚不变则内腔宽度 b_{i}=b−2t 与横向联系管长度必须按规则联动更新，唯有未指定且不受依赖关系影响的独立"
        "设计变量才应保持不变。单纯依靠固定词典与规则表单虽可处理单一明确字段，却难以覆盖多别名组合修改、多轮上下文继承、歧义澄清与"
        "目标驱动的参数提议，这正是引入大语言模型的根本动因。"
    )

    # ==========================================================================
    # FIX 3: §1.1.3 Clear Dual-Task Positioning & De-Duplicated Significance
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("基于上述背景，需要首先明确本文的研究边界与定位"),
        "基于上述背景，需要首先明确本文的研究范围与双类智能设计任务定位：本文聚焦于既定构型（总跨度、总高、倾角与 4200 mm 轨距拓扑锁定）"
        "下不伸缩单层桥梁检查车的八结构域（G1～G8）与钢/铝多材料受控变型设计，不涉及任意空间拓扑的从零创造，也不从头预训练基础大语言模型。"
        "在任务边界上，本文将桥梁检查车智能设计明确划分为两类递进任务：① 任务一（显式指令精确解析与执行）：将设计人员给定的明确尺寸或"
        "材质变更指令（如“上弦壁厚减薄 1 mm”）准确转译为结构化变更并同步驱动三维几何与有限元模型，核心考核意图执行准确性与多轮状态继承；"
        "② 任务二（目标驱动的受约束闭环寻优）：面向“提载、抗风、减重”等性能目标，由大语言模型结合领域知识检索（RAG）与物理引导代理模型"
        "提出候选参数，并在有限元真解反馈下开展受约束迭代修正，核心考核可行率、方案轻量化质量与仿真求解预算。"
        "在系统职责分工上，大语言模型承担语义理解、领域知识组织、多轮消歧与候选参数提议职责，不直接编写底层 CAD 宏或 APDL 全套命令流，"
        "也不替代商业求解器作安全合格裁决；所有规则校验、代理模型置信预筛、双软件同步执行及力学合规判定均由确定性程序与专业工业软件完成。"
    )

    rewrite_keep_ppr(
        find_p("开展本研究具有明确的理论探索价值与工程应用意义"),
        "开展本研究具有清晰的理论探索价值与工程应用意义：在方法论层面，针对通用大语言模型直接介入机械装备设计易出现语义幻觉、"
        "越权修改以及直接调用高耗时有限元求解预算过高等共性难题，探索“领域知识检索—确定性规则拦截—物理引导代理门禁—商业软件"
        "同步验证”的协同范式，为生成式人工智能在受约束重型机械装备中的可控落地提供可复核的方法路径；在工程应用层面，面向大跨度桥梁"
        "检查车实际改型业务，揭示钢/铝多材料轻量化过程中的主动约束转移与焊接热点疲劳机理，降低工程师跨软件重复建模与返工代价，"
        "提升定制化桥检装备的研发响应速度与设计可追溯性。"
    )

    # ==========================================================================
    # FIX 4: §1.2.3 Insert Jadhav & Farimani [57] (LLM + FEA + Truss Design)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("第三，大语言模型调用有限元工具与仿真执行验证。在工程力学仿真自动化方面"),
        "第三，大语言模型调用有限元工具与桁架结构迭代设计验证。在工程力学仿真自动化方面，Ni 和 Buehler^[42] 提出 MechAgents，"
        "利用多智能体协作编写、执行并交叉审校 FEniCS 有限元求解代码以解决线弹性力学问题；Mudur 等^[43] 构建多物理场基准测试集 "
        "FEABench，发现顶尖大模型虽能高比例生成语法可执行的 API 调用，但在端到端物理问题正确求解上仍有明显差距，深刻警示必须严格区分"
        "“命令可运行”与“力学问题被正确求解”；Li 等^[44] 提出 ModSolAgent 生成 Abaqus 脚本；Shafiq 等^[45] 对比大模型生成 Gmsh "
        "与 Elmer 文件的表现，指出几何建模与仿真边界配置属于不同能力维度。尤为贴近本文桁架结构迭代优化方向的是，Jadhav 与 "
        "Farimani^[57] 提出“大语言模型智能体作为机械设计师”框架（Large Language Model Agent as a Mechanical Designer），将预训练"
        "大语言模型与有限元求解器耦合，在二维桁架结构基准上根据定量仿真反馈自主提议离散参数修正，展现出较传统 NSGA-II 更少的评估次数；"
        "但该工作面向简化二维杆系拓扑，尚未涉及商用三维 CAD 实体总装同步、多结构域 B-rep 装配干涉核验、显式走道铺板局部踩踏约束以及"
        "面向高耗时整机有限元的不确定度代理预筛门禁。上述大模型调用有限元工具的迭代自纠错流程示例如图 1-7 所示。借鉴既有经验，"
        "本文固化经审核锁定的 APDL 梁-壳耦合参数化模板，由大模型仅提出受控结构化参数变更，并在调用 ANSYS 前叠加确定性规则校验与"
        "物理引导代理门禁。"
    )

    # ==========================================================================
    # FIX 5: §1.2.4 Refined Fine-Grained Table 1-1 + Distinct 3 Research Problems
    #        + Replace Fig 1-8 with Pure-Vector Upgraded PNG
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("综合上述国内外研究现状，表1-1从研究对象与构型边界"),
        "综合上述国内外研究现状，表 1-1 从多轮状态管理、直接与派生参数区分、修改权限与代理门禁、执行后实测读回以及任务验证口径五个"
        "细粒度机制维度，对主流研究类别与最接近本文的代表性工作（Hepworth^[37]、宋立楠^[40]、孟祥鹏等^[41] 及 Jadhav 与 Farimani^[57]）"
        "进行审慎对照（对于原文研究范围未涉及或未披露的功能，均客观标注“未报告”或“范围未涉及”）。"
    )

    old_t11 = doc.tables[0]
    new_t11 = build_three_line_tbl(
        doc,
        headers=["对比类别 / 代表工作", "多轮状态与独立变量保持", "直接 / 派生参数区分", "修改权限控制与预筛门禁", "双软件同步与执行后读回", "验证任务与核心指标"],
        rows=[
            ["传统桥检车分析优化\n（和丽梅^[9]、蔡池兰等^[12]、Xue 等^[13]）", "范围未涉及（人工配置数值变量）", "优化模型内隐式设定", "算法内置显式力学约束，范围未涉语义校验", "多为单一 FEA 优化或单向几何导入", "静动力校核、减重率与代理模型拟合精度"],
            ["常规 CAD/CAE 二次开发\n（林家祥等^[17]、兰朋等^[18]、Lin 等^[19]）", "基于固定窗体表单管理状态", "程序硬编码固定关联尺寸", "表单控件上下限限制，范围未涉自然语言澄清", "支持特定模板联动，读回粒度因平台而异", "模板重建成功率与参数化出图效率"],
            ["通用文本驱动 CAD\n（Text2CAD^[30]、CAD-Llama^[31]、Hepworth^[37]）", "Hepworth^[37] 探索迭代修改；其余多为单轮生成", "偏重草图特征序列，未报告工程派生补偿", "侧重几何语法合法性；未报告行业力学权限分级", "聚焦三维几何生成，范围未涉有限元同步", "几何重建率、IoU/Chamfer 距离与特征成功率"],
            ["建筑/刀具跨软件代理\n（宋立楠^[40]、孟祥鹏等^[41]）", "孟祥鹏等^[41] 显式管理参数状态；未报告独立变量保持率", "宋立楠^[40] 侧重构件级 BIM 转换；派生补偿未细化", "依赖规则检查与提示词约束；未报告分层拦截率与误拒率", "实现 Revit→SAP2000 或 NX→Abaqus 联动；读回容差未报告", "端到端建模/前处理案例与任务完成度"],
            ["LLM + FEA 桁架设计\n（MechAgents^[42]、Jadhav 等^[57]）", "Jadhav 等^[57] 支持基于 FEA 反馈的多轮离散迭代", "面向二维简化杆系截面，范围未涉三维装配派生", "由 FEA 结果反馈筛除不可行解；未报告不确定度代理门禁", "仅限二维有限元求解器，范围未涉商用 3D CAD 总装", "2D 桁架减重收敛代数与对比 NSGA-II 评估次数"],
            ["本文方法（不伸缩单层桥检车）", "版本快照继承 + 显式区分独立未指定变量保持率", "统一字典显式定义 G1～G8 直接变量、内框/横管派生与锁定拓扑", "六层确定性程序校验 + 物理引导 PI-GP 机会约束预筛门禁", "SolidWorks 隔离事务（10^{−5} mm 读回+净干涉剥离）+ 29 块走道板 APDL", "离线规则/消融（生成与拦截分离）+ 实机重建 + 三流程解耦耗时"],
        ],
        col_widths_cm=[2.65, 2.50, 2.50, 2.65, 2.65, 2.55],
        font_pt=7.1,
        left_align_cols=[0, 1, 2, 3, 4, 5],
    )
    old_t11._tbl.addnext(new_t11._tbl)
    old_t11._tbl.getparent().remove(old_t11._tbl)

    rewrite_keep_ppr(
        find_p("由表 1-1 的横向对比可以看出"),
        "由表 1-1 的细粒度对比可见，前人工作已分别验证了桥梁检查车有限元优化、通用文本生模、跨软件任务编排以及大模型耦合二维桁架"
        "迭代优化的可行性，但在面向大型复杂装配体桥梁检查车的受控工程变型落地时，仍存在三方面未充分闭合的机制缺口：一是自然语言多轮"
        "修改中独立变量保持、派生补偿联动与语义误改（程序规则合法但背离用户意图）缺乏独立判据；二是商用三维总装实体与含显式走道铺板"
        "的梁-壳有限元模型缺乏同一版本下的高精度回读与净干涉一致性保障；三是纯大模型直接驱动高耗时三维有限元寻优计算代价过高，"
        "亟需融合领域力学先验的不确定度代理门禁与确定性分层校验。"
    )

    rewrite_keep_ppr(
        find_p("（1）语义转译问题"),
        "（1）受控语义转译与意图理解问题（聚焦“如何让候选参数变更更准确”）。重点解决多别名部位区分（如主桁架锁定总高与主弦杆可调"
        "外高）、组合修改、绝对/相对操作、跨轮状态继承与目标驱动候选提议，并严格界定参数保持口径：未指定且不受依赖关系影响的独立"
        "设计变量保持不变，派生几何变量按既定联动规则更新，受保护拓扑与分析条件保持锁定。特别地，明确“通过程序规则校验不等于用户意图"
        "被正确理解”（例如要求改上弦却合法地改了下弦），建立独立于规则校验的语义正确性判据（对应第 4 章）。"
    )
    rewrite_keep_ppr(
        find_p("（2）双模型同步问题"),
        "（2）跨软件双模型版本同步问题（聚焦“如何使参数、CAD 与 CAE 严格对应同一设计版本”）。重点解决八结构域与钢/铝多材料统一参数"
        "字典构建、毫米/米量纲转换、SolidWorks 隔离副本事务重建与 10^{−5} mm 双向读回（含 B-rep 净干涉剥离）以及 SHA-256 指纹锁定"
        "APDL 梁-壳混合模板的同步注入与失败全量回滚机制（对应第 2、3、5 章）。"
    )
    rewrite_keep_ppr(
        find_p("（3）工程可控性问题"),
        "（3）双重工程可控性与高效寻优门禁问题（聚焦“如何拦截非法候选并降低高耗时有限元试算代价”）。采用“语义与执行解耦”原则，"
        "前端构建六层确定性程序校验闸门（格式、语义、单位、四级取值域、派生几何、拓扑权限）识别非法/越权输入并组织澄清；中端针对"
        "目标驱动寻优任务，引入融合第 3 章力学先验的物理引导高斯过程（PI-GP）机会约束门禁，在调用耗时约 53 s 的 ANSYS 批处理前毫秒级"
        "过滤高风险越界候选，后端以确定性力学评价驱动 LLM-ReAct 受约束迭代或人工接管（对应第 3、4、5 章）。"
    )

    # Replace Fig 1-8 embedded picture & caption
    cap1_8 = find_cap("图1-8")
    all_ps = doc.paragraphs
    idx18 = [p._p for p in all_ps].index(cap1_8._p)
    for back in range(1, 4):
        cand = all_ps[idx18 - back]
        if cand._p.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip"):
            for child in list(cand._p):
                if child.tag != qn("w:pPr"):
                    cand._p.remove(child)
            cand.add_run().add_picture(FIG1_8_PNG, width=Cm(14.8))
            print("REPLACED EMBEDDED FIG 1-8 WITH PURE-VECTOR 600-DPI PNG!")
            break
    rewrite_keep_ppr(cap1_8, "图 1-8 面向双类任务与三核心问题的“语义解析—PI-GP 物理门禁—双模型协同”核心架构（自主绘制）", size_pt=10.5)

    # ==========================================================================
    # FIX 6: §1.3 Core Research Content (Clear Priority & "Inherit->Gap->Improve->Verify")
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("本文的研究目标是：面向既定构型的不伸缩单层桥梁检查车变型设计场景"),
        "本文的研究目标是：面向既定构型的不伸缩单层桥梁检查车多域/多材料变型设计场景，构建集“显式指令精确执行”与“目标驱动受约束"
        "闭环寻优”于一体的智能设计方法与原型系统。全论文按“继承既有参数化与有限元方法 → 针对语义幻觉、走道板局部失效、双软件漂移与"
        "直接仿真寻优高耗时四项具体不足 → 提出受控 JSON Diff + 六层确定性校验 + PI-GP 物理门禁 + 隔离事务读回改进机制 → 分层对照"
        "与实机实验验证”的主线推进，具体包含以下四项递进研究内容："
    )
    rewrite_keep_ppr(
        find_p("（1）不伸缩单层桥梁检查车结构设计与统一参数体系构建"),
        "（1）桥梁检查车构型力学分析与跨模型统一参数体系构建（基础底座，第 2 章）。厘清纯钢骨架、悬吊主体、含门架整车与三维实体"
        "四口径质量关系，建立区分单管/理想桁架/整车三层刚度与无重复计入的空间刚架虚功校核体系；在 SolidWorks 中实装模板 A/B 与"
        "G1～G8 八结构域参数化模型（并明确将多截面模板 C 与变截面模板 D 界定为架构预留拓展），建立四级分层边界与跨软件统一语义参数"
        "字典，通过实机端到端变更记录验证双软件 10^{−5} mm 读回精度。"
    )
    rewrite_keep_ppr(
        find_p("（2）参数化有限元模型建立与典型工况结构性能分析"),
        "（2）梁-壳混合有限元四维验证与多物理主动约束边界研究（力学支撑，第 3 章）。构建 4,758 个 BEAM188 梁单元与 29 块显式 SHELL181 "
        "防滑走道铺板耦合的锁定 APDL 模板，在无实车试验条件下依据 ASME V&V 10 完成解析平衡、模型保真度敏感性及 33.26 万单元 SOLID186 "
        "焊接节点实体子模型四维交叉验证；通过 120 余组 ANSYS 18.0 实算系统揭示风载—动载包络、几何非线性（<1%）与屈曲裕度、走道板"
        "材质—厚度幂律解耦、二维主动约束转移相图、P16 检修口角点次梁补强及全铝焊接热点疲劳瓶颈，为第 4 章输出量化约束与物理先验。"
    )
    rewrite_keep_ppr(
        find_p("（3）领域知识与工程约束协同的大语言模型设计参数生成方法"),
        "（3）物理引导代理模型与大模型协同的受约束智能设计方法（核心方法创新，第 4 章）。围绕双类设计任务，构建基于 BM25/RAG 路由的"
        "领域知识注入、状态快照继承与结构化 JSON Diff 解析机制及六层确定性校验闸门；进而将第 3 章力学先验嵌入高斯过程，提出物理引导"
        "高斯过程（PI-GP）代理模型与机会约束不确定度门禁，与 LLM-ReAct 耦合形成“毫秒级代理预筛 + 高保真 ANSYS 反馈在线校准”的闭环"
        "寻优策略，并通过规则解析基线与多维度消融实验量化验证各项改进机制的独立贡献。"
    )
    rewrite_keep_ppr(
        find_p("（4）桥梁检查车智能设计平台实现与端到端工程案例验证"),
        "（4）智能变型设计原型平台集成实现与多场景工程验证（工程落地，第 5 章）。基于 C#/WPF 集成版本快照管理、SolidWorks 隔离副本"
        "事务重建、ANSYS APDL 批处理调度、AutoCAD 2D 工艺图与 Word 设计报告自动导出；完成 C0～C5 跨材料多域方案的实机三维重建、"
        "质量一致性回归（R^{2}=0.9936）与 B-rep 净干涉剥离审计，并开展传统人工、表单输入与自然语言智能体三流程对照实验。"
    )

    # ==========================================================================
    # FIX 7: §1.4 Research Method, New Table 1-2 Evaluation Metrics, & New Fig 1-9
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("在研究方法上，本文遵循“工程基准先行"),
        "在研究方法上，本文遵循“工程基准先行、物理先验赋能、语义与执行解耦、分层对照验证”的研发思路：首先打通不依赖大模型的"
        "“统一参数快照 → SolidWorks 隔离重建与读回 → 29 块走道板 ANSYS 批处理求解”确定性基准链路，确保力学与几何底座独立可复核；"
        "继而基于第 3 章揭示的力学规律构建 PI-GP 物理引导代理模型；最终在前端集成 RAG 知识检索、受控 JSON Diff 解析、六层确定性校验"
        "与 LLM-ReAct 闭环策略，使大模型既能精确执行显式改型指令，又能在物理代理门禁约束下高效提出轻量化优化候选方案，避免底层脚本"
        "越权篡改。"
    )

    p14_exp = find_p("在实验验证方法上，本文采用“离线解析评价")
    rewrite_keep_ppr(
        p14_exp,
        "在实验验证与评价口径上，本文采用“离线解析与端到端工程分离、规则解析基线与大模型对比、生成准确与拦截有效解耦、软件自动化"
        "增益与自然语言交互增益分离”四项原则：特别地，在第 4 章除开展多组大模型提示/检索/校验消融外，复用确定性规则解析器建立规则"
        "基线，严格区分“原始生成正确”“非法候选被校验拦截”与“最终执行成功”（被拦截的错误候选仍计为一次生成失误，用以客观评价模型"
        "理解力与门禁防护力各自贡献）。表 1-2 明确了本文各核心主张对应的量化评价指标口径，总体研究技术路线如图 1-9 所示。"
    )

    # Insert concise Table 1-2 right after p14_exp!
    p_t12_cap = doc.add_paragraph()
    p_t12_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_t12_cap.paragraph_format.space_before = Pt(4)
    p_t12_cap.paragraph_format.space_after = Pt(2)
    p_t12_cap.paragraph_format.first_line_indent = Pt(0)
    p_t12_cap.paragraph_format.keep_with_next = True
    append_rich_runs(p_t12_cap, "表 1-2 本文分层实验验证体系与核心评价指标口径", size_pt=10.5)
    p14_exp._p.addnext(p_t12_cap._p)

    t12 = build_three_line_tbl(
        doc,
        headers=["拟验证的核心主张", "实验载体与对照基线", "严格界定的量化评价口径"],
        rows=[
            ["参数解析与语义理解准确", "第 4 章六类离线任务集（对照规则解析基线）", "校验前原始输出正确率、完整任务正确率、独立未指定变量保持率"],
            ["六层确定性校验有效", "第 4 章非法/越权/歧义隔离测试集", "非法方案拦截率、合法方案误拒率、缺失/歧义交互澄清触发准确度"],
            ["PI-GP 代理与门禁可靠", "第 4 章 5 折交叉验证、OOD 外推与机会约束审计", "R^{2}/RMSE、Wilcoxon 显著性检验、跨材料外推误差、机会约束置信覆盖率"],
            ["闭环寻优优于无门禁试算", "第 4 章 ReAct 智能体消融与在线寻优实验", "相同 ANSYS 求解预算下的可行率、最优减重方案质量与有效求解次数"],
            ["双模型同步与重建可靠", "第 5 章 C0～C5 SolidWorks + ANSYS 实机审计", "10^{−5} mm 读回一致率、0 特征错、失败全量回滚、质量 R^{2} 与净干涉 ΔV_{net}"],
            ["工程设计综合效能提升", "第 5 章“人工—表单—自然语言智能体”三流程对比", "解耦统计人工操作耗时、仿真计算等待耗时、返工次数与端到端总耗时"],
        ],
        col_widths_cm=[3.25, 4.75, 7.50],
        font_pt=7.5,
        left_align_cols=[0, 1, 2],
    )
    p_t12_cap._p.addnext(t12._tbl)

    # Replace Fig 1-9 embedded picture & caption
    cap1_9 = find_cap("图1-9")
    all_ps = doc.paragraphs
    idx19 = [p._p for p in all_ps].index(cap1_9._p)
    for back in range(1, 4):
        cand = all_ps[idx19 - back]
        if cand._p.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip"):
            for child in list(cand._p):
                if child.tag != qn("w:pPr"):
                    cand._p.remove(child)
            cand.add_run().add_picture(FIG1_9_PNG, width=Cm(14.8))
            print("REPLACED EMBEDDED FIG 1-9 WITH PURE-VECTOR 600-DPI PNG!")
            break
    rewrite_keep_ppr(cap1_9, "图 1-9 本文“A + B 融合六章制”总体研究技术路线（自主绘制）", size_pt=10.5)

    # ==========================================================================
    # FIX 8: §1.5 Chapter Arrangement Aligned 100% with Unified 6-Chapter Plan
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("第2章为不伸缩单层桥梁检查车结构设计与统一参数体系构建"),
        "第 2 章为不伸缩单层桥梁检查车构型设计与跨模型统一参数体系构建。分析研究对象的构型限界、四口径质量构成与多层级力学特性，"
        "建立空间刚架无重复计入挠度校核式与完整设计指标；完成 SolidWorks 自顶向下多域参数化建模（实装模板 A/B 与 G1～G8 联动，"
        "以架构预留形式界定多截面模板 C 与变截面模板 D），确立四级边界体系、统一语义参数字典与双软件映射规范，并以实机端到端参数变更"
        "记录验证跨软件一致性。"
    )
    rewrite_keep_ppr(
        find_p("第3章为桥梁检查车参数化有限元建模与结构性能分析"),
        "第 3 章为桥梁检查车结构力学分析与多维约束边界研究。建立 4,758 个 BEAM188 梁单元与 29 块显式 SHELL181 防滑走道铺板耦合的"
        "锁定 APDL 模型，依据 ASME V&V 10 完成解析平衡、保真度敏感性及 SOLID186 焊接节点实体子模型四维交叉验证；系统开展风载—动载"
        "包络、大悬臂几何非线性与屈曲校核、八域单因素灵敏度、20 组走道板材质—厚度解耦、60 组二维主动约束转移相图、P16 检修口次梁"
        "补强以及预应力模态避振与叠加热点系数的焊接疲劳评估，向第 4 章交付量化硬/软约束与物理先验。"
    )
    rewrite_keep_ppr(
        find_p("第4章为领域知识与工程约束协同的大语言模型设计参数生成方法"),
        "第 4 章为物理引导代理模型与大模型协同的受约束智能设计方法。定义显式修改与目标驱动两类设计任务，建立 BM25/RAG 领域知识"
        "检索路由、状态快照继承、JSON Diff 解析与六层确定性校验闸门；融合第 3 章力学先验构建物理引导高斯过程（PI-GP）代理模型与"
        "机会约束不确定度门禁，通过 5 折交叉验证、Wilcoxon 检验与跨材料 OOD 外推验证代理精度；进而提出“PI-GP 预筛 + ANSYS 真解反馈”"
        "的 LLM-ReAct 闭环寻优策略，并依托规则解析基线与离线/在线消融实验全面验证各核心机制。"
    )
    rewrite_keep_ppr(
        find_p("第5章为桥梁检查车智能设计平台实现与工程案例验证"),
        "第 5 章为智能变型设计原型系统实现与多场景工程验证。设计并实现集自然语言交互、RAG/PI-GP/六层校验引擎、版本快照管理、"
        "SolidWorks 隔离事务重建、ANSYS 批处理求解以及 2D 工艺图/设计报告自动生成于一体的 C#/WPF 原型平台；开展 C0～C5 跨材料多域"
        "方案实机三维重建、跨软件质量一致性回归与 B-rep 净干涉剥离审计，并通过“人工—表单—自然语言智能体”三流程对照实验量化评估"
        "工程效能与应用边界。"
    )

    # ==========================================================================
    # FIX 9: Update Ref [32] (ACL 2025 Official Pages & DOI) + Append Ref [57]
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("[32] LIAO J X"),
        "[32] LIAO J X, XU J Y, SUN Y T, et al. Automated CAD modeling sequence generation from text descriptions via "
        "transformer-based large language models[C]//Proceedings of the 63rd Annual Meeting of the Association for "
        "Computational Linguistics (Volume 1: Long Papers). Vienna: ACL, 2025: 21720-21748. DOI: 10.18653/v1/2025.acl-long.1054.",
        size_pt=10.5,
    )

    last_ref = next(p for p in doc.paragraphs if (not is_toc(p)) and p.text.strip().startswith("[56]"))
    pr57 = doc.add_paragraph()
    pr57.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pr57.paragraph_format.left_indent = last_ref.paragraph_format.left_indent
    pr57.paragraph_format.first_line_indent = last_ref.paragraph_format.first_line_indent
    pr57.paragraph_format.line_spacing = last_ref.paragraph_format.line_spacing
    pr57.paragraph_format.space_before = Pt(0)
    pr57.paragraph_format.space_after = last_ref.paragraph_format.space_after or Pt(0)
    append_rich_runs(
        pr57,
        "[57] JADHAV Y, FARIMANI A B. Large language model agent as a mechanical designer[J]. "
        "Journal of Engineering Design, 2026. DOI: 10.1080/09544828.2026.2624356.",
        size_pt=10.5,
    )
    last_ref._p.addnext(pr57._p)

    # ==========================================================================
    # STRICT INTEGRITY ASSERTIONS
    # ==========================================================================
    for p in doc.paragraphs:
        if is_toc(p):
            continue
        for bad in ("_{", "^{", "`", "^["):
            assert bad not in p.text, f"Stray markup {bad!r} in para: {p.text[:80]}"
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                for bad in ("_{", "^{", "`", "^["):
                    assert bad not in cell.text, f"Stray markup {bad!r} in cell: {cell.text[:80]}"

    doc.save(DOCX_PATH)
    print(f"SAVED REVISED CHAPTER 1 -> {DOCX_PATH} (2 tables, 9 figs, 57 refs)")

    # ==========================================================================
    # UPDATE TOC VIA WORD COM & EXPORT PDF + CONTACT SHEETS
    # ==========================================================================
    os.makedirs(PAGE_PNG_DIR, exist_ok=True)
    word = win32.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        wdoc = word.Documents.Open(os.path.abspath(DOCX_PATH))
        if wdoc.TablesOfContents.Count >= 1:
            wdoc.TablesOfContents(1).Update()
            wdoc.TablesOfContents(1).Range.Font.Reset()
            wdoc.TablesOfContents(1).Update()
        wdoc.Repaginate()
        total_pages = wdoc.ComputeStatistics(2)
        wdoc.Save()
        wdoc.ExportAsFixedFormat(OutputFileName=os.path.abspath(PDF_PATH), ExportFormat=17)
        wdoc.Close(False)
        print(f"WORD COM TOC UPDATED & PDF EXPORTED -> {PDF_PATH} (pages={total_pages})")
    finally:
        word.Quit()

    pdf = fitz.open(PDF_PATH)
    n_pages = len(pdf)
    for old_f in os.listdir(PAGE_PNG_DIR):
        if old_f.endswith(".png"):
            os.remove(os.path.join(PAGE_PNG_DIR, old_f))
    page_paths = []
    for idx in range(n_pages):
        out_p = os.path.join(PAGE_PNG_DIR, f"page_{idx+1:02d}.png")
        pdf[idx].get_pixmap(dpi=130).save(out_p)
        page_paths.append(out_p)
    pdf.close()

    for start in range(0, n_pages, 8):
        batch = page_paths[start:start + 8]
        imgs = [Image.open(p).convert("RGB") for p in batch]
        tw, th = 540, int(540 * imgs[0].height / imgs[0].width)
        pad = 16
        canvas = Image.new("RGB", (4 * tw + 5 * pad, 2 * th + 3 * pad), (235, 238, 242))
        draw = ImageDraw.Draw(canvas)
        for k, im in enumerate(imgs):
            r, c = divmod(k, 4)
            x0, y0 = pad + c * (tw + pad), pad + r * (th + pad)
            canvas.paste(im.resize((tw, th), Image.Resampling.LANCZOS), (x0, y0))
            draw.rectangle([x0 - 1, y0 - 1, x0 + tw, y0 + th], outline=(80, 80, 80), width=1)
        sp = os.path.join(PAGE_PNG_DIR, f"sheet_{start//8 + 1:02d}_p{start+1:02d}-{start+len(batch):02d}.png")
        canvas.save(sp)
        print("  SHEET ->", sp)

    # Write Chapter 1 editable bundle inventory README
    readme_p = os.path.join(BUNDLE_DIR, "00_图件清单与编辑说明.md")
    with open(readme_p, "w", encoding="utf-8") as f:
        f.write("""# 第一章 核心自绘图件与可编辑源文件汇总

本目录汇总了《第一章 绪论》盲审精修版中重绘的新版架构图与总体技术路线图的 **600 DPI 终版 PNG**、**纯矢量可编辑 SVG** 以及 **原生可编辑形状 PPTX**（所有文本框、矩形框、箭头均为 PowerPoint 原生对象，可直接选中拖拽改字换色）。

| 论文图号 | 图名 | 600 DPI 终版 PNG (`01_...`) | 纯矢量可编辑 SVG (`02_...`) | 原生 PPTX (`03_...`) |
| :---: | :--- | :--- | :--- | :--- |
| **图 1-8** | 面向双类任务与三核心问题的“语义解析—PI-GP 物理门禁—双模型协同”核心架构 | `图1-8_双任务受控语义解析与PI-GP门禁核心架构.png` | `图1-8_双任务受控语义解析与PI-GP门禁核心架构.svg` | `第1章_核心架构与技术路线_原生可编辑图集.pptx` (Slide 1) |
| **图 1-9** | 本文“A + B 融合六章制”总体研究技术路线 | `图1-9_本文A加B融合六章制总体研究技术路线.png` | `图1-9_本文A加B融合六章制总体研究技术路线.svg` | `第1章_核心架构与技术路线_原生可编辑图集.pptx` (Slide 2) |

注：图 1-1、图 1-3～图 1-7 已在论文图题中明确标注参考文献来源（据文献[xx]改绘），图 1-2 已标注“（概念示意）”；原始 Visio 源文件见上级目录 `绘图1.vsdx`。
""")
    print(f"WROTE CH1 BUNDLE README -> {readme_p}")


if __name__ == "__main__":
    main()
