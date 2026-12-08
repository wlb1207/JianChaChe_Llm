# -*- coding: utf-8 -*-
"""
Chapter 2 Round-2 Blind-Review Final Polish Script.
Addresses ALL Codex Round-2 critiques (#4, #5, #6, #7, #8) + embeds brand-new Bonus B
SolidWorks 2018 pair-level B-rep interference audit results (C0 / C1 / C4):
  1. Clears all 4 leftover internal contradictions (2.3.1 locked parts, 2.4.1 read-only sim params,
     2.3.2 opening "完整覆盖", 2.2.3 anti-overturning 1.50 standard vs enterprise margin).
  2. Rewrites Table 2-5 deflection limits to match VehicleMaterialCatalogService.cs & standards
     (Steel LC2 L_c/350 = 7348/350 ≈ 21.0 mm; JT/T 1430 pure live Steel L_c/400 = 18.38 mm,
      Al L_c/250 = 29.40 mm; Midspan Steel L_m/800 = 5.25 mm, Al L_m/500 = 8.40 mm).
  3. Unifies 113 unique parts / 714 active instances / 74 parameterized parts / 451 parameterized instances
     (91.76% mass coverage) everywhere + embeds refreshed Fig 2-10 PNG.
  4. Replaces "恒定附件偏置一致" in Table 2-11 with exact physical explanation of material-dependent
     structural offset (all-steel 440.5-471.3 kg vs Al-plate 193-259 kg due to ~190 kg unmodeled
     kickplate/bent-flange density scaling) + reports BOTH raw and OEM-deduplicated net SW masses
     uniformly for C0, C1, C4.
  5. Embeds REAL Bonus B pair-level SolidWorks B-rep interference audit for C1 (0 added / 0 removed pairs)
     and C4 (0 drive/track clashes, 0 added fastener clashes, flange -15.29 cm^3, while honestly identifying
     6 mm plate edge contacts +369.25 cm^3 [52.0%], H150 portal/stiffener corners +188.40 cm^3 [26.5%],
     and tube-to-tube weld joints +167.82 cm^3 [23.6%] requiring 2D drawing trim/chamfer adjustments).
  6. Enforces strict ASME V&V 10 & software-execution terminology (CAD mass readback, FEA calculation,
     10^-5 mm write-readback acceptance threshold) and frames 80x80x4 -0.19% deflection objectively
     against Ch.3's 0.21% M2->M3 mesh convergence discrepancy.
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
from PIL import Image

CH2_DIR = r"E:\毕业论文\02已写论文\第二章"
DOCX_PATH = os.path.join(CH2_DIR, "第2章_完整增强定稿版.docx")
BACKUP_R2_PATH = os.path.join(CH2_DIR, "第2章_完整增强定稿版_二轮修订前备份.docx")
FIG2_10_PNG = os.path.join(
    CH2_DIR,
    "第2章_最终图件与可编辑源文件汇总",
    "01_论文终版高清图_600DPI",
    "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.png",
)

VERIFY_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\verify_ch2_round2"
PDF_PATH = os.path.join(VERIFY_DIR, "ch2_round2_final.pdf")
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


def set_cell_margins(cell, top=20, bottom=20, left=22, right=22):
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


def build_three_line_tbl(doc, headers, rows, col_widths_cm, font_pt=8.0, left_align_cols=None):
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
        p.paragraph_format.line_spacing = Pt(10.8)
        p.paragraph_format.keep_with_next = True
        append_rich_runs(p, htext, size_pt=font_pt, bold=True)

    for i, rdata in enumerate(rows):
        row = tbl.rows[i + 1]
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
            p.paragraph_format.line_spacing = Pt(10.8)
            p.paragraph_format.keep_with_next = False
            append_rich_runs(p, str(val), size_pt=font_pt)
    return tbl


def replace_table(doc, old_tbl, headers, rows, col_widths_cm, font_pt=8.0, left_align_cols=None):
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
    print(f"REPLACED IMAGE ABOVE '{cap_p.text[:24]}' -> {os.path.basename(new_png_path)}")


def main():
    if not os.path.exists(BACKUP_R2_PATH):
        shutil.copy2(DOCX_PATH, BACKUP_R2_PATH)
        print(f"CREATED CH2 R2 BACKUP -> {BACKUP_R2_PATH}")
    else:
        print(f"USING CH2 R2 BACKUP -> {BACKUP_R2_PATH}")

    doc = Document(BACKUP_R2_PATH)

    def is_toc(p):
        sn = p.style.name if p.style else ""
        return sn.lower().startswith("toc") or ("PAGEREF" in p._p.xml)

    def find_p(substr):
        for p in doc.paragraphs:
            if not is_toc(p) and substr in p.text:
                return p
        raise RuntimeError(f"Ch2 paragraph not found: {substr}")

    def find_cap(prefix):
        for p in doc.paragraphs:
            if not is_toc(p):
                s = p.text.strip().replace(" ", "")
                if s.startswith(prefix.replace(" ", "")) and len(s) < 95:
                    return p
        raise RuntimeError(f"Ch2 caption not found: {prefix}")

    # ==========================================================================
    # 1. P29 (V&V wording: 依据工程样机设计图纸与施工总图; ANSYS 计算 / CAD 回读)
    # ==========================================================================
    p29 = find_p("依据工程样机实测与施工总图建成的整机三维构型及横桥向作业限界如图 2-2 所示")
    t29 = p29.text.replace(
        "依据工程样机实测与施工总图建成",
        "依据合作企业既有的工程样机施工总图与三维装配图纸建成"
    ).replace(
        "ANSYS 18.0 实算纯钢骨架质量",
        "ANSYS 18.0 有限元计算纯钢骨架质量"
    ).replace(
        "SolidWorks 全车三维实体总装质量为 6526.86 kg",
        "SolidWorks 三维实体总装 CAD 质量属性回读值为 6526.86 kg"
    )
    rewrite_keep_ppr(p29, t29)

    # ==========================================================================
    # 2. P54 (V&V wording + 80x80x4 -0.19% compared against 0.21% mesh error!)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("以母型 70×70×5 mm 方管为基准，选取减薄壁厚"),
        "以母型 70×70×5 mm 方管为基准，选取减薄壁厚、扩廓减薄、等面异形、等厚扩廓及大廓强化 5 组方案按式（2-3）～（2-9）对比单管几何与力学特性，"
        "结果见表 2-3 与图 2-4。对比可见：单纯减薄壁厚至 4 mm（70×70×4 mm）虽单管减重 18.8% 且外表面不变，但单管抗弯惯性矩同步下降 16.4%；"
        "采用扩廓减薄方案 80×80×4 mm 后，单管截面积由 1300 mm^{2} 降至 1216 mm^{2}（减重 6.5%），单管自身抗弯惯性矩 I_{x} 提升 27.5%"
        "（9.208×10^{5} → 11.738×10^{5} mm^{4}），单管比抗弯刚度 S_{b} 提高 36.3%，回转半径增至 31.07 mm 使节间长细比降至 48.3（降幅 14.4%），"
        "且宽厚比仅 18.0（远低于限值 32.5）。但需要特别指出的是，在保持桁高 H_{t} = 1600 mm 且上下弦同步替换的理想铰接假设下，按式（2-8）复算 "
        "80×80×4 mm 的组合等效惯性矩 I_{eq} 由 3.3317×10^{9} 微降至 3.1177×10^{9} mm^{4}（−6.42%）；因此 80×80×4 mm 对整车实际悬臂挠度的综合净效应"
        "（面积微降与自重卸载、局部抗弯增强之间的博弈）不能仅凭单管公式定论，须留待第 3 章三维空间有限元仿真计算检验（第 3 章表 3-7 有限元计算表明，"
        "80×80×4 mm 整车减重 72.4 kg、主梁应力降 5.1%、屈曲安全因子升 4.8%，而 LC2 悬臂挠度变化仅 −0.19%，其绝对幅值小于第 3 章 0.21% 的网格收敛"
        "离散误差，工程上应客观视为与母型刚度基本持平）。等面积矩形管 60×80×5 mm 在单管不增重条件下使强轴单管惯性矩提高 22.8%，但弱轴惯性矩下降 "
        "22.8%（λ_{y} = 64.2），建模与有限元赋值时须严格统一宽高朝向。由图 2-4(a) 可知，母型等线质量线（m_{l} = 10.21 kg/m）与右下角局部屈曲界限"
        "（(b−2t)/t = 32.5）共同刻画了单管扩廓减薄的截面向优走廊，但具体装配干涉界限与整车刚度可行性仍须分别经由 2.3.4 节软件装配核验与第 3 章"
        "三维有限元分析确认。"
    )

    # ==========================================================================
    # 3. P75 (2.2.3 internal contradiction: 1.50 = enterprise margin, >1.0 = GB/T 3811)
    # ==========================================================================
    p75 = find_p("抗倾覆安全系数不低于规范下限 [Kq]=1.50")
    t75 = p75.text.replace(
        "须确保非加载侧门架支反力 RA>0 且抗倾覆安全系数不低于规范下限 [Kq]=1.50",
        "须确保非加载侧门架支反力 R_{A}>0 且抗倾覆安全系数满足 GB/T 3811—2008 表 54 法定下限 K_{q}>1.0（并按企业内控裕度取 [K_{q}]=1.50）"
    )
    rewrite_keep_ppr(p75, t75)

    # ==========================================================================
    # 4. Table 2-5 (Tbl 16): Fix deflection span formulas to match code & standards!
    # ==========================================================================
    t25_headers = ["校核项目", "计算依据与公式", "控制限值 / 数值指标", "对应规范条款与工程界定说明"]
    t25_rows = [
        [
            "基本许用应力 [σ]",
            "式（2-20）左式，R_{eH} = 355 MPa",
            "239.9 / 264.9 / 291.0 MPa",
            "GB/T 3811—2008 第 5.4 节组合 A/B/C（n = 1.48/1.34/1.22）",
        ],
        [
            "薄壁局部稳定宽厚比",
            "式（2-7），(b−2t)/t",
            "≤ 32.5（母型 12.0）",
            "GB 50017—2017 第 7.3 节受压板件防局部屈曲边界",
        ],
        [
            "受压弦杆长细比 λ",
            "式（2-9），l_{0} = 1500 mm",
            "≤ 150（80×80×4 为 48.3）",
            "GB 50017—2017 第 7.4 节桁架主要受压弦杆稳定控制",
        ],
        [
            "工作状态计算风压 p_{w}",
            "式（2-15），v_{w} = 12 m/s",
            "125 Pa（沿海拓展 195/280 Pa）",
            "GB/T 3811—2008 表 11 内陆 6 级标准值（理论动压 90 Pa）",
        ],
        [
            "整机抗倾覆稳定性",
            "式（2-18），单侧偏载工况",
            "国标 K_{q} > 1.0 且 R_{A} > 0；内控 ≥ 1.50",
            "GB/T 3811—2008 表 54 法定下限，1.50 为企业内控裕度",
        ],
        [
            "悬臂端与跨中静挠度",
            "式（2-21）及第 3 章三维 FEA",
            "钢 LC2 总挠度 ≤ 21.0 mm；纯活载 LC5 钢 ≤ 18.38 mm / 铝 ≤ 29.40 mm；跨中钢 ≤ 5.25 mm",
            "悬臂长 L_{c}=7348 mm（名义 7350 mm）：钢总挠度 L_{c}/350≈21.0 mm（GB/T 3811）；纯活载按 JT/T 1430—2022 表 3 取钢 L_{c}/400、铝 L_{c}/250 及跨中 L_{m}/800（L_{m}=4200 mm）",
        ],
        [
            "走道铺板局部踩踏",
            "JT/T 1430 3.5 kN（100×100 mm）",
            "σ_{LC7} ≤ 铺板 [σ]_{A}；相对挠度 w_{rel} ≤ 10.0 mm",
            "JT/T 1430—2022 通道承载要求与作业脚感控制（第 3 章展开）",
        ],
        [
            "整机预应力一阶基频",
            "第 3 章预应力模态分析",
            "f_{1} ≥ 0.80 Hz（避开轮轨激励）",
            "保证悬吊通道抗振刚度，衔接第 3～4 章动力学约束",
        ],
    ]
    replace_table(doc, doc.tables[16], t25_headers, t25_rows, [3.0, 3.2, 4.3, 4.6], font_pt=7.8, left_align_cols={0, 1, 2, 3})

    # ==========================================================================
    # 5. P84 (2.3.1 leftover contradiction + exact 113 / 714 / 74 / 451 hierarchy)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("整机建立右手直角基准坐标系（X 向纵桥、Y 向竖直、Z 向横桥）"),
        "整机建立右手直角基准坐标系（X 向纵桥、Y 向竖直、Z 向横桥），以中部水平桁架中央对称面（Z=8130.0 mm）为起点，"
        "将固定门架与活动门架中心面分别对称定位于 Z=10230.0 mm 和 Z=6030.0 mm，将 4200 mm 轨距严格锁定在顶层基准层。"
        "全车总装基准共包含 113 种独立基础零件、714 个活动实例（其中 74 种独立零件、451 个活动实例纳入 G1～G8 八结构域参数化白名单，"
        "质量占比 91.76%，全部 113 种基础零件均纳入材质库同步映射）。与 2.1.2 节两级控制策略严格对应：在基础主弦变型模式（Tier-1）中，"
        "仅开放上、下主弦杆（G1/G2）直接驱动及横向联系管与下弦过渡件程序联动，其余结构域与附属件保持锁定；在多域协同变型模式（Tier-2）中，"
        "进一步按白名单受控开放 G3～G8 腹杆、端塔、门架型钢、走道花纹板、安全护栏与对接法兰板厚及钢/铝换材（同时将 4 种经软件实运行审计"
        "会引发配合警告或局部接触的非标件安全排除），顶层总跨/总高/轨距拓扑与其余未列管紧固件则始终锁定不变。"
    )

    # ==========================================================================
    # 6. P86 (2.3.2 opening leftover "完整覆盖" contradiction)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("主承载弦杆是三维参数化驱动的重点构件。按端部斜切与截面构型需求"),
        "主承载弦杆是三维参数化驱动的重点构件。按端部斜切与截面构型需求，本文核心实机实现并验证了两类闭口等截面基准特征模板（图 2-7(a)）："
        "直段和斜段常规主弦杆采用单轮廓向内薄壁拉伸模板（模板 A），端部带多面斜切的折线短弦杆及斜段过渡短管采用内外双轮廓等壁厚派生模板（模板 B）。"
        "在此基础上，为兼顾未来多型材选型与大悬臂变截面轻量化拓展，本文在特征示意与参数架构层面概念性预留了多截面型谱轮廓库模板（模板 C，图 2-7(b)）"
        "和沿轴变截面模板（模板 D1、D2，图 2-7(c)、(d)），清晰区分已实装生产模板（A/B）与架构预留模板（C/D）的工程边界（详见表 2-10）。"
    )

    # ==========================================================================
    # 7. P101 (Table 2-6 footnote: exact 113 / 714 / 74 / 451 from whitelist JSON!)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("SolidWorks 总装特征树含嵌套紧固件与辅助条目共 714 项"),
        "注：*依据项目白名单配置文件 cad-tier1-five-domain-whitelist.json 的总装基准统计：整机总装共含 113 种独立零件、714 个活动实例"
        "（其中全部 113 种独立零件参与国标钢/铝材质同步）；纳入 G1～G8 参数化白名单的受控范围为 74 种独立零件、451 个活动实例"
        "（质量占总装基准的 91.76%；另有 4 种非标翻盖门/荷叶板/凸台法兰/槽钢经软件实运行审计安全排除，其余 35 种为紧固件与未参数化附属件）。",
        size_pt=9.5
    )

    # ==========================================================================
    # 8. P109 & P110 (V&V wording: 商业软件实运行离散验证 / 经验推荐)
    # ==========================================================================
    p109 = find_p("鉴于截面内腔非自交与板件宽厚比合格仅能证明单根管材截面几何有效")
    t109 = p109.text.replace("实机离散装配验证范围", "商业软件实运行离散装配核验范围").replace("实机测试", "商业软件实运行核验").replace("实测推荐", "核验推荐")
    t109 = t109.replace("Ω\u2060sem", "Ω_{sem}").replace("Ω\u2060exec", "Ω_{exec}").replace("Ω\u2060prac", "Ω_{prac}").replace("Ω\u2060feas", "Ω_{feas}")
    rewrite_keep_ppr(p109, t109)

    p110 = find_p("给出的 Ω")
    t110 = p110.text.replace("经验与离散实测推荐区间", "经验与软件离散装配核验推荐区间").replace("Ω\u2060prac", "Ω_{prac}")
    rewrite_keep_ppr(p110, t110)

    # ==========================================================================
    # 9. P113 (2.4.1 leftover contradiction: single-task locked vs cross-task switchable)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("SolidWorks 关注实体特征与装配配合，ANSYS APDL 关注梁单元轴线"),
        "SolidWorks 关注实体特征与装配配合，ANSYS APDL 关注梁单元轴线、截面常数与力学边界^[15,16]，两者若分开维护参数表，"
        "多轮迭代后极易漏改或语义错位。参考公共数据模型 CAD/CAE 集成思路^[15–18] 与面向大语言模型的受控参数化设计方法^[10,19–21]，"
        "本文按单一数据源原则将整机参数划分为四类：开放修改的多域几何设计变量（Tier-1 主弦杆 b、h、t 及复合规格，Tier-2 腹杆/端塔/门架/走道板/护栏/法兰厚度"
        "以及架构预留的多截面/变截面拓展项）、规则自动计算的派生与联动变量（内框 b_{i}/h_{i}、横管补偿长 L_{link}、偏心量 Δy_{c}、下弦过渡件尺寸及截面力学量）、"
        "严格拓扑锁定的几何常量（总跨度 18896 mm、总高 8632 mm、32° 倾角、4200 mm 轨距），以及分级受控的工况与材料条件——其中单次显式尺寸修改任务内将"
        "材料常数、校核载荷与表 2-5 许用限值只读锁定（防止大模型擅自放宽规范红线），而在跨方案多工况协同设计时允许按材料库与工况映射表受控切换"
        "钢/铝材质、额定活载（如 1600～2400 kg）与计算风压（125/195/280 Pa），并由程序自动同步对应许用应力与挠度限值（见表 2-7）。"
    )

    # ==========================================================================
    # 10. P124 (2.4.2 exact 74 parts / 451 instances vs 113 material sync + replace Fig 2-10 PNG)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("为让同一组设计参数同步驱动三维实体模型与有限元分析模型"),
        "为让同一组设计参数同步驱动三维实体模型与有限元分析模型，系统采用两级解耦映射架构（见表 2-8 与图 2-10），通过受控构件注册组隔离"
        "上层语义解析与底层软件语法，避免大语言模型直接拼写 CAD 特征脚本或 APDL 命令流^[10,21]。在已实装的生产链路中，SolidWorks 侧依据"
        "参数化白名单定向绑定 G1～G8 八结构域 74 种独立零件（451 个活动实例，质量占比 91.76%）的模板 A/B 尺寸，并对全车 113 种独立基础零件"
        "（714 个活动实例）执行国标钢/铝 .sldmat 材质库同步；ANSYS APDL 侧加载经 SHA-256 指纹锁定的审阅模板（4,758 个 BEAM188 梁单元 + "
        "29 块 7,021 个显式 SHELL181 走道铺板），将八域几何与多材料常数定向注入并开展隔离批处理求解。对于概念拓展层面的多截面型谱（模板 C）"
        "与沿轴变截面（模板 D1/D2），表 2-8 与图 2-10 同步给出了对应的 APDL 接口映射规范（SECTYPE, BEAM, CTUBE/I/CHAN 及 SECOFFSET/TAPER）"
        "作为架构预留，其与已实装功能的严格边界总结于表 2-10。"
    )
    cap210 = find_cap("图2-10")
    replace_image_before_caption(doc, cap210, FIG2_10_PNG, width_cm=15.0)

    # ==========================================================================
    # 11. P129 (2.4.3: 写入—读回验收阈值, not physical accuracy)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("双软件参数更新完成后，须通过闭环反向读回核对排除隐蔽漂移"),
        "双软件参数更新完成后，须通过闭环反向读回核对排除隐蔽漂移。本文从杆件归组、截面尺寸、局部方向、边界接口、材料指标及质量/预留拓展核查"
        "六个维度建立一致性核验准则（见表 2-9）。其中三维参数写入—读回核验要求第 i 项受控特征的目标设定值 x_{i}^{target} 与存盘后软件 API 读回值 "
        "x_{i}^{c}、以及模板 B 双轮廓两向壁厚差均满足式（2-30）所示软件接口赋值验收阈值（需说明该 10^{-5} mm 容差用于保证程序写入与 CAD 重建无静默漂移，"
        "不等同于物理样机的几何制造或力学预测精度）："
    )

    # ==========================================================================
    # 12. Table 2-9 (Tbl 29) & Table 2-10 (Tbl 30): Unify 74/451 vs 113/714 & V&V terms
    # ==========================================================================
    t29_headers = ["核对维度", "SolidWorks 实体模型基准", "ANSYS APDL 分析模型基准", "一致性核验判据"]
    t29_rows = [
        [
            "杆件与结构域归组",
            "总装 113 零件 / 714 实例；白名单参数化 74 零件 / 451 实例",
            "G1～G8 梁单元集与 29 块显式 SHELL181 壳单元集",
            "受控构件按注册表严格一一对应",
        ],
        [
            "截面与板厚尺寸",
            "外宽 b、外高 h、壁厚 t、内框 b_{i}/h_{i} 及板厚",
            "SHA-256 锁定审阅模板占位符与 SECDATA 注入",
            "式（2-30）软件写入—读回验收阈值 ≤10^{-5} mm，壁厚差 ≤10^{-3} mm",
        ],
        [
            "局部方向与强弱轴",
            "草图基准面、32° 杆轴及宽高朝向",
            "BEAM188 方向关键点与 SECDATA,H,B 强轴约定",
            "非等边矩形管主次轴惯性矩朝向严格一致",
        ],
        [
            "边界接口与拓扑",
            "4200 mm 轨距安装面与 18 项顶层配合",
            "BC3 左铰右纵滑支承与 125/195/280 Pa 工况",
            "锁死 4200 mm 轨距与总跨/总高拓扑不变",
        ],
        [
            "多材料属性同步",
            "全部 113/113 独立零件国标钢/铝 .sldmat 材质库",
            "MP 材料常数（E、ν、ρ）与对应许用限值",
            "跨 6 方案 CAD 回读与 FEA 质量线性相关 R^{2}=0.9936，0 写入失败",
        ],
        [
            "预留拓展接口核查",
            "预留模板 C/D 轮廓与偏心规范（概念设计）",
            "预留 CTUBE/I/CHAN/TAPER 接口规范",
            "仅在显式启用拓展分支时激活，常规锁定模板 A/B",
        ],
    ]
    replace_table(doc, doc.tables[29], t29_headers, t29_rows, [2.7, 4.2, 4.1, 4.1], font_pt=7.8, left_align_cols={0, 1, 2, 3})

    t30_headers = ["研究模块 / 内容项", "当前实现状态", "验证范围与具体证据来源", "论文中限定表述口径"]
    t30_rows = [
        [
            "模板 A/B 闭口方/矩形管参数化（G1/G2）",
            "已完成商业软件实现",
            "SolidWorks 2018 隔离副本 C0～C5 实运行重建 0 特征错（表 2-11 及第 5 章）",
            "核心软件实现成果",
        ],
        [
            "G3～G8 多域协同与钢/铝多材料同步",
            "已完成商业软件实现",
            "白名单 74 零件 / 451 实例联动 + 113/113 材质同步 + 29 块 SHELL181 耦合",
            "核心软件实现成果",
        ],
        [
            "统一语义参数字典与双软件映射读回",
            "已完成商业软件实现",
            "10^{-5} mm 写入—读回验收、SHA-256 模板锁定、质量相关性 R^{2}=0.9936",
            "核心软件实现成果",
        ],
        [
            "单管截面对比与桁架等效刚度推导",
            "理论解析计算",
            "式（2-3）～（2-9）、表 2-3；整车刚度由第 3 章三维 FEA 仿真检验",
            "严格区分单管 I_{x}、桁架 I_{eq} 与整车响应",
        ],
        [
            "多截面型谱（圆管/H钢/槽钢）与变截面对比",
            "理论机理比选",
            "式（2-10）～（2-14）、表 2-4、图 2-5（单杆弯曲/扭转概念对比）",
            "理论方案比选（未做整机验证）",
        ],
        [
            "模板 C（多截面库）与模板 D1/D2（变截面）",
            "参数架构预留接口",
            "仅完成特征模板示意（图 2-7）与字典/接口定义，未接入实机批处理",
            "概念设计与架构预留拓展",
        ],
    ]
    t30_new = replace_table(doc, doc.tables[30], t30_headers, t30_rows, [3.9, 2.7, 5.1, 3.4], font_pt=7.8, left_align_cols={0, 1, 2, 3})
    cap210_tbl = find_cap("表2-10")
    cap210_tbl.paragraph_format.page_break_before = False
    cap210_tbl.paragraph_format.keep_with_next = True
    # Ensure last row of Table 2-10 does NOT chain into Table 2-11
    for cell in t30_new.rows[-1].cells:
        for p_cell in cell.paragraphs:
            p_cell.paragraph_format.keep_with_next = False

    # ==========================================================================
    # 13. P132, P134, Table 2-11 (Tbl 31), P135:
    #     Material-dependent mass offset + uniform raw/net SW mass + REAL Bonus B pair-level audit!
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("为严格区分本章中已完成的工程实现、理论机理比选与架构预留拓展"),
        "为严格区分本章中已完成的软件实现、理论机理比选与架构预留拓展，避免结论超出证据边界，表 2-10 汇总了各项研究内容的实现状态与证据来源；"
        "进一步，为具象展示“目标尺寸 → 派生联动量 → SolidWorks 写入—读回与逐对干涉审计 → ANSYS APDL 同步计算 → 跨软件一致性核验”的闭环过程，"
        "表 2-11 给出了本机 SolidWorks 2018 与 ANSYS 18.0 商业软件实运行记录中的两组代表性变更实例（单域壁厚内缩 C1 与全 8 域扩廓换材强化 C4）。"
    )
    cap211_tbl = find_cap("表2-11")
    rewrite_keep_ppr(
        cap211_tbl,
        "表 2-11 基于商业软件实运行记录的参数变更闭环与逐对干涉核验实例（SolidWorks 2018 + ANSYS 18.0）",
        size_pt=10.5
    )
    cap211_tbl.paragraph_format.page_break_before = False
    cap211_tbl.paragraph_format.keep_with_next = True

    t31_headers = [
        "核验环节 / 物理指标",
        "母型基准 C0",
        "实例 1：壁厚内缩 C1（70×70×4）",
        "实例 2：全 8 域扩廓换材 C4（80×80×6+5083）",
    ]
    t31_rows = [
        [
            "目标变更指令",
            "70×70×5 / Q355B / 4 mm 钢板",
            "主弦与端柱壁厚 5→4 mm（外廓不变）",
            "主弦 80×80×6、腹杆/端塔 6 mm、5083 铝板 6 mm、门架 t_{f}8/法兰 22",
        ],
        [
            "派生内框与横管补偿",
            "b_{i}=h_{i}=60 mm；L_{link}=1280 mm",
            "b_{i}=h_{i}=62 mm；L_{link}=1280 mm（不变）",
            "b_{i}=h_{i}=68 mm；L_{link}=1270 mm（W_{c}=1350 不变）",
        ],
        [
            "SolidWorks 实运行联动范围",
            "总装 113 件/714 实例（白名单 74 件/451 实例）",
            "联动 3 域 / 11 零件 / 32 实例 / 30 项尺寸",
            "联动 8 域 / 67 零件 / 416 实例 / 104 项尺寸+门架肋",
        ],
        [
            "特征错误与接口写入—读回",
            "0 装错 / 0 件错；113/113 材质同步",
            "0 装错 / 0 件错；113/113 通过（读回差 ≤10^{-5} mm）",
            "0 装错 / 0 件错；113/113 跨材通过（读回差 ≤10^{-5} mm）",
        ],
        [
            "B-rep 逐对干涉审计结果\n（总对数 / 剥离 OEM 净增 ΔV_{net}）",
            "183 处 / 14579.69 cm^{3}（含 2 对 OEM 重复管 11108.51 cm^{3}）",
            "183 处（新增 0 对、消失 0 对）；24 处既有相贯减薄使 ΔV_{net}=−6.17 cm^{3}",
            "231 处（新增 76 对、消失 36 对，ΔV_{net}=+710.21 cm^{3}）：驱动/轨道 0 处、紧固件 0 新增、法兰 −15.29 cm^{3}；花纹板贴边 +369.25（52.0%）、门架/筋板 +188.40（26.5%）、管端焊口 +167.82 cm^{3}（23.6%）",
        ],
        [
            "CAD 质量属性回读（原始 / 净实体）",
            "6526.86 / 净 6439.66 kg",
            "6312.94（−3.28%）/ 净 6225.74 kg（−3.32%）",
            "6659.22（+2.03%）/ 净 6556.90 kg（+1.82%）",
        ],
        [
            "ANSYS 仿真质量（整车 / 悬吊）",
            "6086.34 / 5587.65 kg",
            "5841.69（−4.02%）/ 5343.00 kg",
            "6406.77（+5.26%）/ 5854.10 kg",
        ],
        [
            "双软件质量差（SW原始−ANSYS）及成因",
            "+440.52 kg（纯钢附属件/踢脚板/重复管）",
            "+471.25 kg（纯钢口径，相对减重差 0.74 pp）",
            "+252.45 kg（G6 换铝致未离散踢脚/折弯板同步减重约 190 kg，属材料相关结构化偏置；跨 6 方案相关性 R^{2}=0.9936）",
        ],
        [
            "ANSYS LC2 应力 / 挠度 / f_{1}",
            "111.46 MPa / 15.20 mm / 1.271 Hz",
            "115.20 MPa / 16.71 mm / 1.230 Hz（合规）",
            "117.83 MPa / 15.25 mm / 1.389 Hz（合规）",
        ],
    ]
    replace_table(doc, doc.tables[31], t31_headers, t31_rows, [3.5, 3.2, 3.7, 4.7], font_pt=7.4, left_align_cols={0, 1, 2, 3})

    rewrite_keep_ppr(
        find_p("数据直接提取自本机实测审计日志 sw_cad_rebuild_matrix.csv"),
        "注：表中质量、尺寸读回与逐对干涉明细均提取自本机商业软件实运行日志 sw_cad_rebuild_matrix.csv 与 sw_pair_audit_diff_report.json。"
        "（1）净实体质量为扣除原始母版子装配体中两对重合建模 12-方管50×50×5-6187（C0/C1 虚增 87.20 kg，C4 增厚至 6 mm 后虚增 102.32 kg）后的统一净重；"
        "两软件原始质量差由纯钢 C0/C1 的 440.5～471.3 kg 收窄至换铝 C4 的 252.5 kg，主要源于 SolidWorks 中未在 APDL 离散为 SHELL181 的踢脚板、折弯边与小件随 G6 换铝同步减重约 190 kg，"
        "跨 6 方案 R^{2}=0.9936 反映方案间质量变化趋势高度相关而非恒定常数偏置。"
        "（2）C4 方案逐对干涉审计表明：驱动/轨道间隙零干涉、紧固件零新增、法兰接口净减，但 6 mm 走道/踢脚花纹板贴边（+369.25 cm^{3}）与 H150 门架/筋板角部（+188.40 cm^{3}）"
        "并非焊口余量，须在后续 2D 制造出图与下料阶段按板厚增量同步修切板边及筋板切角（全量明细与处理依据见第 5 章）。",
        size_pt=9.0
    )

    # ==========================================================================
    # 14. P137 & P138 (Chapter 2 Summary: exact 113/714/74/451 + V&V terminology)
    # ==========================================================================
    rewrite_keep_ppr(
        find_p("本章围绕跨江特大桥单层不可伸缩轨行式桥梁检查车工程样机，完成了总体构型力学分析"),
        "本章围绕跨江特大桥单层不可伸缩轨行式桥梁检查车母型施工图纸，完成了总体构型力学分析、SolidWorks 参数化三维建模及跨软件统一参数体系构建。"
        "确定了总跨度 18896 mm、悬臂外伸长 7348 mm、总高 8632 mm、双门架轨距 4200 mm、斜桁架倾角 32°、额定活载 1600 kg 及 4×0.8 kW 驱动的母型基准，"
        "厘清了纯钢骨架估算（≈4500 kg，ANSYS 计算 4473.70 kg）、ANSYS 悬吊主体（5587.65 kg）、含门架整车（6086.34 kg）与 SolidWorks 净实体回读"
        "（6439.66 kg）四口径质量关系并在稳态条件下核验了运行功率储备（0.91 kW ≪ 3.20 kW）；推导并核验了矩形管等截面及多截面/变截面理论特性，"
        "严格区分了单管抗弯惯性矩 I_{x}（80×80×4 方案单管减重 6.5%、单管 I_{x} 增 27.5%、长细比降至 48.3）、理想铰接桁架等效惯性矩 I_{eq}（微降 6.42%）"
        "与整车三维有限元实际响应三个层级；按空间刚架混合单位载荷虚功法建立了无重复计入的挠度校核式，统一了 125 Pa 计算风压、悬臂与跨中静挠度限值"
        "（钢总挠度 L_{c}/350≈21.0 mm，JT/T 1430 纯活载钢 L_{c}/400=18.38 mm / 铝 L_{c}/250=29.40 mm）、抗倾覆及走道铺板 3.5 kN 局部踩踏等完整控制准则。"
    )
    rewrite_keep_ppr(
        find_p("三维建模与参数映射方面，针对 7 套子装"),
        "三维建模与参数映射方面，面向全车 7 套子装、113 种独立基础零件与 714 个活动实例，在 SolidWorks 中实装了闭口方/矩形管等截面模板 A/B、"
        "内框显式解算与保持轴线中心距 W_{c}=1350 mm 不变的横管补偿方程，将参数化白名单扩展覆盖至 G1～G8 八结构域 74 种独立零件（451 个活动实例，"
        "质量占比 91.76%）并同步实现全车 113/113 零件钢/铝材质映射，同时以概念设计形式预留多截面（模板 C）与变截面（模板 D1/D2）架构接口；"
        "构建了语义域—执行域—软件离散装配核验集—力学合规解集四级边界体系，并通过 C1/C4 商业软件实运行闭环与逐对 B-rep 干涉审计核验了 "
        "10^{-5} mm 写入—读回验收一致性、材料相关质量差额物理成因及扩廓/增厚引发的局部贴边修切边界，为第 3～5 章研究奠定了可靠工程底座。"
    )

    doc.save(DOCX_PATH)
    print(f"SAVED CH2 ROUND-2 -> {DOCX_PATH}")

    # Refresh TOC + export verified PDF & contact sheets via Word COM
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
    print(f"EXPORTED CH2 R2 PDF -> {PDF_PATH} ({n_pages} pages)")
    pngs = []
    for i, page in enumerate(pdf):
        pix = page.get_pixmap(dpi=130)
        p_out = os.path.join(PAGE_PNG_DIR, f"p{i+1:02d}.png")
        pix.save(p_out)
        pngs.append(p_out)
    pdf.close()

    for s_idx in range(0, len(pngs), 6):
        batch = pngs[s_idx:s_idx + 6]
        ims = [Image.open(p) for p in batch]
        w, h = ims[0].size
        sheet = Image.new("RGB", (w * 3 + 40, h * 2 + 40), (235, 238, 242))
        for k, im in enumerate(ims):
            r, c = divmod(k, 3)
            sheet.paste(im, (10 + c * (w + 10), 10 + r * (h + 10)))
        out_sheet = os.path.join(VERIFY_DIR, f"ch2_r2_contact_{s_idx//6 + 1}.png")
        sheet.save(out_sheet)
        print(f"CONTACT SHEET -> {out_sheet}")


if __name__ == "__main__":
    main()
