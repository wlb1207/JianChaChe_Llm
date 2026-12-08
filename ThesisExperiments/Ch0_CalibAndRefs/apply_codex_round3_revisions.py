"""
Apply Round-3 Revisions (Codex 6 points + 4 cross-chapter rigor & de-fluff cleanups)
directly in place on Chapters 1, 2, and 3 Word (.docx) manuscripts, preserving all
styles, fonts, borders, superscripts/subscripts, and updating TOCs/PDFs via Word COM.
"""
from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Cm
import fitz
import win32com.client as win32

CH1_DOCX = Path(r"E:\毕业论文\02已写论文\第一章\第一章_绪论——final.docx")
CH2_DOCX = Path(r"E:\毕业论文\02已写论文\第二章\第2章_完整增强定稿版.docx")
CH3_DOCX = Path(r"E:\毕业论文\02已写论文\第三章\第3章_结构力学分析与多维约束边界研究_初版.docx")

OUT_QA = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\qa_round3_codex")
OUT_QA.mkdir(parents=True, exist_ok=True)


_SUB_SUP_RE = re.compile(r"(_\{[^}]+\}|\^\{[^}]+\})")


def set_para_text_keep_style(p, new_text: str) -> None:
    """Replace paragraph text while preserving paragraph pPr and first run's rPr,
    rendering `_{sub}` and `^{sup}` tokens as genuine Word subscripts/superscripts."""
    first_rpr = None
    for r in p.runs:
        rpr = r._element.find(qn("w:rPr"))
        if rpr is not None:
            first_rpr = deepcopy(rpr)
            # Clear vertAlign on base rPr if copied from a sub/sup run
            va = first_rpr.find(qn("w:vertAlign"))
            if va is not None:
                first_rpr.remove(va)
            break
    for child in list(p._element):
        if child.tag != qn("w:pPr"):
            p._element.remove(child)

    tokens = _SUB_SUP_RE.split(new_text)
    for tok in tokens:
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
    """Replace cell text while preserving cell tcPr, first paragraph pPr, and first run rPr."""
    p = cell.paragraphs[0]
    for extra in list(cell.paragraphs)[1:]:
        extra._element.getparent().remove(extra._element)
    set_para_text_keep_style(p, new_text)


def replace_in_para_runs(p, old_sub: str, new_sub: str) -> bool:
    """Try in-run replacement first to preserve inline sub/sup; fall back to full para replace."""
    for r in p.runs:
        if old_sub in r.text:
            r.text = r.text.replace(old_sub, new_sub, 1)
            return True
    if old_sub in p.text:
        set_para_text_keep_style(p, p.text.replace(old_sub, new_sub, 1))
        return True
    return False


def insert_col_after(table, after_idx: int, header_text: str, values: list[str], width_cm: float = 1.65) -> None:
    """Insert a new column after column `after_idx` by cloning the XML of column `after_idx`
    in every row so borders, shading, vertical alignment, and font styles match 100%."""
    assert len(values) == len(table.rows) - 1, f"Expected {len(table.rows)-1} values, got {len(values)}"

    # Update tblGrid if present (shrink col 0 slightly so total width stays identical)
    tbl_grid = table._tbl.find(qn("w:tblGrid"))
    w_new_dxa = int(round(width_cm / 2.54 * 1440))
    if tbl_grid is not None:
        cols = tbl_grid.findall(qn("w:gridCol"))
        if after_idx < len(cols):
            # Take space from col 0 (wide description col) if available
            c0_w = int(cols[0].get(qn("w:w")) or "3000")
            if c0_w > w_new_dxa + 1200:
                cols[0].set(qn("w:w"), str(c0_w - w_new_dxa))
            new_col = OxmlElement("w:gridCol")
            new_col.set(qn("w:w"), str(w_new_dxa))
            cols[after_idx].addnext(new_col)

    for r_idx, row in enumerate(table.rows):
        tr = row._tr
        tcs = tr.findall(qn("w:tc"))
        src_tc = tcs[after_idx]
        new_tc = deepcopy(src_tc)
        # Update tcW on new_tc and reduce tcW on col 0 slightly
        tc_pr = new_tc.find(qn("w:tcPr"))
        if tc_pr is not None:
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is not None:
                tc_w.set(qn("w:w"), str(w_new_dxa))
                tc_w.set(qn("w:type"), "dxa")
        c0_pr = tcs[0].find(qn("w:tcPr"))
        if c0_pr is not None:
            c0_w_el = c0_pr.find(qn("w:tcW"))
            if c0_w_el is not None and (c0_w_el.get(qn("w:w")) or "").isdigit():
                cur0 = int(c0_w_el.get(qn("w:w")))
                if cur0 > w_new_dxa + 1200:
                    c0_w_el.set(qn("w:w"), str(cur0 - w_new_dxa))
        src_tc.addnext(new_tc)
        # Fill text in the newly inserted cell
        cell_obj = table.rows[r_idx].cells[after_idx + 1]
        txt = header_text if r_idx == 0 else values[r_idx - 1]
        set_cell_text_keep_style(cell_obj, txt)
        cell_obj.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER


def insert_row_before(table, before_idx: int, cell_texts: list[str]) -> None:
    """Clone row `before_idx - 1` (standard data row style) and insert before `before_idx`."""
    template_tr = table.rows[before_idx - 1]._tr
    new_tr = deepcopy(template_tr)
    table.rows[before_idx]._tr.addprevious(new_tr)
    new_row = table.rows[before_idx]
    assert len(new_row.cells) == len(cell_texts)
    for cell, txt in zip(new_row.cells, cell_texts):
        set_cell_text_keep_style(cell, txt)


# ==============================================================================
# 1. CHAPTER 1 REVISIONS
# ==============================================================================
def revise_ch1() -> None:
    doc = docx.Document(str(CH1_DOCX))
    hits = 0

    # 1a. §1.2.3 Item 4: tone down over-claimed generalization statement
    for i, p in enumerate(doc.paragraphs):
        if "强化稀疏样本下的跨材料域外泛化能力" in p.text:
            ok = replace_in_para_runs(
                p,
                "强化稀疏样本下的跨材料域外泛化能力",
                "检验物理特征对跨材料预测误差和置信区间覆盖率的影响",
            )
            assert ok
            print(f"CH1 P{i}: tightened §1.2.3 cross-material phrasing")
            hits += 1
            break

    # 1b. §1.3 Opening paragraph: problem-first, algorithm-second
    for i, p in enumerate(doc.paragraphs):
        if p.text.strip().startswith("本文的研究目标是：面向既定构型的不伸缩单层桥梁检查车"):
            new_p75 = (
                "本文研究既定构型下不伸缩单层桥梁检查车的受约束变型设计。"
                "对于尺寸或材料变更指令，研究如何识别目标构件、保持未指定的独立参数，"
                "并使派生尺寸在三维装配模型与有限元模型中同步更新；"
                "对于提载、抗风和减重等性能需求，研究如何在有限元求解预算有限的条件下，"
                "筛选同时满足整车承载与局部踩踏要求的候选方案。"
                "围绕这两类任务，分别以参数变更正确率、双模型一致性、可行方案质量及高保真求解次数评价所提方法，"
                "具体包含以下四项递进研究内容："
            )
            set_para_text_keep_style(p, new_p75)
            print(f"CH1 P{i}: replaced §1.3 opening with problem-first framing")
            hits += 1
            break

    assert hits == 2, f"CH1 expected 2 edits, got {hits}"
    doc.save(str(CH1_DOCX))
    print(f"SAVED {CH1_DOCX.name}")


# ==============================================================================
# 2. CHAPTER 2 REVISIONS
# ==============================================================================
def revise_ch2() -> None:
    doc = docx.Document(str(CH2_DOCX))
    updated = False
    for ti, tbl in enumerate(doc.tables):
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "231" in joined and "14579.69" in joined:
            for r in tbl.rows:
                if "B-rep 逐对干涉审计结果" in r.cells[0].text:
                    set_cell_text_keep_style(
                        r.cells[0],
                        "B-rep 逐对干涉审计结果（干涉记录 / 去重对数与净增 ΔV_{net}）",
                    )
                    set_cell_text_keep_style(
                        r.cells[1],
                        "干涉记录 183 处（按构件实例对去重 166 对），总体积 14579.69 cm^{3}（含 2 对 OEM 重复管 11108.51 cm^{3}）",
                    )
                    set_cell_text_keep_style(
                        r.cells[2],
                        "干涉记录 183 处（去重 166 对，新增 0 对、消失 0 对）；24 处既有相贯减薄使 ΔV_{net} = −6.17 cm^{3}",
                    )
                    set_cell_text_keep_style(
                        r.cells[3],
                        "干涉记录由 183 处增至 231 处；按构件实例对去重由 166 对增至 206 对，其中新增 76 对、消失 36 对（166+76−36=206），ΔV_{net} = +710.21 cm^{3}：驱动/轨道 0 处、紧固件 0 新增、法兰 −15.29 cm^{3}；花纹板贴边 +369.25（52.0%）、门架/筋板 +188.40（26.5%）、管端焊口 +167.82 cm^{3}（23.6%）",
                    )
                    print(f"CH2 Table {ti}: fixed Table 2-11 C0/C1/C4 PairKey arithmetic (166+76-36=206)")
                    updated = True
                    break
    assert updated, "Failed to locate Table 2-11 interference row in Ch2"
    doc.save(str(CH2_DOCX))
    print(f"SAVED {CH2_DOCX.name}")


# ==============================================================================
# 3. CHAPTER 3 REVISIONS
# ==============================================================================
def revise_ch3() -> None:
    doc = docx.Document(str(CH3_DOCX))

    # --- 3.1 P33: Sync "+440.52 kg" bias wording with Ch.2 Table 2-11 ---
    done_p33 = False
    for i, p in enumerate(doc.paragraphs):
        if "+440.52 kg 恒定偏置" in p.text:
            ok = replace_in_para_runs(
                p,
                "+440.52 kg 恒定偏置可实现精确到 0.01 kg 的完全闭合拆解",
                "+440.52 kg 母型纯钢基准结构化偏置可按构件类别逐项对账至 0.01 kg（跨材料改型时随未离散附属件材质同步缩放，见第 2 章表 2-11）",
            )
            assert ok
            print(f"CH3 P{i}: synced +440.52 kg bias wording with Ch.2 Table 2-11")
            done_p33 = True
            break
    assert done_p33

    # --- 3.2 P48 & P55: De-fluff & calibrate K_hs=3.30 provenance ---
    for i, p in enumerate(doc.paragraphs):
        if "揭示了三项极具工程说服力的建模保真度结论" in p.text:
            replace_in_para_runs(p, "揭示了三项极具工程说服力的建模保真度结论", "给出了三项定量的建模保真度结论")
            print(f"CH3 P{i}: de-fluffed P48")
        if "从多维保真度角度严密验证了" in p.text:
            replace_in_para_runs(p, "从多维保真度角度严密验证了", "从截面传力层面核验了")
            replace_in_para_runs(
                p,
                "本节标定的 K⁠hs = 3.30 将直接用于 3.4.2 节的焊接节点高周疲劳寿命精确修正。",
                "本节标定的母型节点 K⁠hs = 3.30 将作为基准参考集中系数，用于 3.4.2 节的焊接节点高周疲劳一阶热点风险初筛。",
            )
            if "精确修正" in p.text:
                set_para_text_keep_style(
                    p,
                    p.text.replace("从多维保真度角度严密验证了", "从截面传力层面核验了").replace(
                        "将直接用于 3.4.2 节的焊接节点高周疲劳寿命精确修正",
                        "将作为母型基准参考集中系数，用于 3.4.2 节的焊接节点高周疲劳一阶热点风险初筛",
                    ),
                )
            print(f"CH3 P{i}: calibrated P55 K_hs=3.30 scope")

    # --- 3.3 Table 3-5: Fix LC4 (284.0->291.0 MPa, 32.5%) & LC5 (30.0->18.38 mm, 12.7%) ---
    t35_done = 0
    for tbl in doc.tables:
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "284.0 MPa" in joined and "2.343" in joined:
            for r in tbl.rows:
                if "LC4" in r.cells[0].text and "284.0" in r.cells[-1].text:
                    set_cell_text_keep_style(r.cells[-1], "≤ 291.0 MPa（32.5%）")
                    t35_done += 1
                if "LC5" in r.cells[0].text and "30.0" in r.cells[-1].text:
                    set_cell_text_keep_style(r.cells[-1], "≤ L_{c}/400 = 18.38 mm（12.7%）")
                    t35_done += 1
            break
    assert t35_done == 2, f"Expected 2 Table 3-5 fixes, got {t35_done}"
    print("CH3 Table 3-5: fixed LC4 -> ≤ 291.0 MPa (32.5%) and LC5 -> ≤ Lc/400 = 18.38 mm (12.7%)")

    # --- 3.4 §3.2.3 P71 & P78: Fix "超过 21 m" & separate NL deflection vs stress error ---
    done_p71 = done_p78 = False
    for i, p in enumerate(doc.paragraphs):
        if "悬臂总长超过 21 m" in p.text:
            set_para_text_keep_style(
                p,
                p.text.replace("该检查车悬臂总长超过 21 m", "该检查车总跨度为 18.896 m、单侧悬臂长 7.348 m").replace(
                    "必须严密回答两个力学前置问题", "须定量核查两个力学前置问题"
                ),
            )
            print(f"CH3 P{i}: fixed cantilever length (7.348 m) in §3.2.3")
            done_p71 = True
        if "引发的二阶 P−Δ 挠度增量严格控制在" in p.text:
            new_p78 = (
                "表 3-7 与图 3-5 给出了两项用于下游建模简化的定量判据："
                "第一，在五个代表构型的 LC2 工况下，几何非线性计算（NLGEOM,ON）相对线弹性计算的悬臂竖向挠度增幅为 "
                "+0.43%～+0.97%，主梁应力增幅为 +0.52%～+1.24%（涵盖全铝构型 B5 挠度 25.38 mm、横摆 44.00 mm 的大变形情形）。"
                "上述偏差范围支持第 4 章在代理模型采样与整车批量初筛阶段采用线弹性静力求解；"
                "对于 P16 开口角点等局部薄板大变形响应，则单独开展局部校核。"
                "第二，全部构型的最小正特征值屈曲因子 λ_{cr,1} 分布在 +16.43～+30.61 之间，高于规范弹性失稳门槛（4.0）4 倍以上，"
                "且扩廓减薄方案 B2（80×80×4）在较母型减重 72.41 kg 的同时，因截面回转半径增大，"
                "一阶正屈曲因子较母型提升 +4.8%（18.14 → 19.02），表明闭口空心方/矩形管空间桁架的整机弹性失稳不构成主动设计瓶颈。"
            )
            set_para_text_keep_style(p, new_p78)
            print(f"CH3 P{i}: fixed §3.2.3 Table 3-7 NL deflection vs stress error scope")
            done_p78 = True
    assert done_p71 and done_p78

    # --- 3.5 §3.3.1 Heading, Intro, Table 3-8 (+ "变更类型" column), Fig 3-6 Caption, P86-P89 ---
    done_331 = 0
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t == "3.3.1 八结构域单因素（OAT）灵敏度与主导设计变量识别":
            set_para_text_keep_style(p, "3.3.1 主要结构参数的单因素响应与组合变型对照")
            print(f"CH3 P{i}: renamed §3.3.1 heading")
            done_331 += 1
        elif t.startswith("3.3.1 八结构域单因素（OAT）灵敏度与主导设计变量识别"):
            replace_in_para_runs(p, "八结构域单因素（OAT）灵敏度与主导设计变量识别", "主要结构参数的单因素响应与组合变型对照")
            print(f"CH3 P{i}: updated TOC entry for §3.3.1")
        elif t.startswith("第 2 章构建的参数体系涵盖 G1～G8 八个结构域以及多种钢/铝材料"):
            new_p81 = (
                "第 2 章构建的参数体系涵盖 G1～G8 八个结构域以及多种钢/铝材料与载荷条件。"
                "若将所有几何与材质变量不加甄别地同时投入第 4 章寻优，易引发高维采样冗余并浪费有限元计算预算。"
                "为此，本节基于母型全钢基准（BASE_Q355B_4D），组织 13 组对照算例（OAT_01～OAT_13，含 8 组单参数扰动、2 组外部工况变化与 3 组典型组合变型）"
                "及 6 组覆盖 6082-T6 全铝、滨海重腐蚀 5083 海铝与重载越界边界的极限补盲算例（GAP_01～GAP_06），"
                "共计 20 组 ANSYS 18.0 实算（G8 法兰厚度继续作为参数化变量保留，未在本表设置单因素扰动行）。"
                "各算例的变更类型与核心力学响应汇总于表 3-8，多指标响应对比如图 3-6 所示。"
            )
            set_para_text_keep_style(p, new_p81)
            print(f"CH3 P{i}: updated §3.3.1 intro")
            done_331 += 1
        elif t.startswith("表 3-8 八结构域单因素扰动（OAT）"):
            set_para_text_keep_style(p, "表 3-8 主要结构参数单因素扰动、组合变型与极限补盲算例核心力学响应汇总（ANSYS 18.0）")
            print(f"CH3 P{i}: updated Table 3-8 caption")
            done_331 += 1
        elif t.startswith("图 3-6 八结构域及外部载荷单因素（OAT）"):
            set_para_text_keep_style(p, "图 3-6 主要结构参数单因素扰动、组合变型及外部载荷多指标响应对比")
            print(f"CH3 P{i}: updated Fig 3-6 caption")
            done_331 += 1
        elif t.startswith("结合表 3-8 与图 3-6，可将八个结构域清晰划分为三个灵敏度梯队"):
            set_para_text_keep_style(
                p,
                "结合表 3-8 与图 3-6，可依据各单参数扰动与组合变型的响应幅值，将已开展对照的主要结构域归纳为三个敏感梯队（G8 法兰保留为独立参数，其单域灵敏度留待后续专项评估）：",
            )
            print(f"CH3 P{i}: tightened P86 domain tier intro")
            done_331 += 1
        elif "呈现出极罕见的“减重且增刚”正向效益" in t:
            replace_in_para_runs(p, "呈现出极罕见的“减重且增刚”正向效益", "呈现出“减重且局部增刚”的正向联动效应")
            print(f"CH3 P{i}: de-fluffed P88")
        elif t.startswith("（3）第三梯队（弱耦合/解耦次级域：G5 门架、G7 护栏）"):
            new_p89 = (
                "（3）第三梯队（弱耦合/解耦次级域：G5 门架、G7 护栏）。"
                "上部轨道门架增厚（OAT_09）与下方悬吊桁架响应解耦（影响 0.00%），可按轨道轮压与独立门架强度分步校核；"
                "安全护栏减薄（OAT_10）质量收益为 31.51 kg，各项力学响应变化不足 1.0%。"
                "此外，单参数对照表明，在本研究选取的扰动幅度下，上、下弦截面对整车响应的影响不同，腹杆与端塔减薄也呈现不同的应力和质量变化；"
                "而在组合变型算例 OAT_07 中，将走道板换为 5 mm 5052 铝板虽使全局响应改善，却令 35# 主走道板 3.5 kN 踩踏相对挠度由 8.24 mm 增至 12.01 mm（超过 10.0 mm 脚感限值），"
                "单纯加厚钢走道板（OAT_06，4→6 mm）虽将踩踏挠度压低至 2.42 mm，却增加 +496.24 kg 死重并恶化全局挠度。"
                "由于 OAT_07 同时改变了弹性模量、密度与板厚，仅凭该组结果无法分离各因素的贡献；"
                "为此，下一节固定主桁架，通过同厚异材和同材异厚两类配对计算，进一步辨识走道板的控制因素。"
            )
            set_para_text_keep_style(p, new_p89)
            print(f"CH3 P{i}: updated P89 with Codex's exact OAT->B1 transition")
            done_331 += 1
    assert done_331 == 6, f"Expected 6 §3.3.1 text updates, got {done_331}"

    # Insert "变更类型" column into Table 3-8
    t38_updated = False
    for tbl in doc.tables:
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "OAT_07" in joined and "GAP_06" in joined:
            if len(tbl.columns) == 9:
                col_types = [
                    "基准",       # BASE
                    "单参数扰动", # OAT_01
                    "单参数扰动", # OAT_02
                    "单参数扰动", # OAT_03
                    "单参数扰动", # OAT_04
                    "单参数扰动", # OAT_05
                    "单参数扰动", # OAT_06
                    "组合变型",   # OAT_07 (mat + thickness)
                    "组合变型",   # OAT_08 (Al truss + section + Al deck)
                    "单参数扰动", # OAT_09
                    "单参数扰动", # OAT_10
                    "外部工况",   # OAT_11
                    "外部工况",   # OAT_12
                    "组合变型",   # OAT_13 (all domains wall=6mm)
                    "极限补盲",   # GAP_01
                    "极限补盲",   # GAP_02
                    "极限补盲",   # GAP_03
                    "极限补盲",   # GAP_04
                    "极限补盲",   # GAP_05
                    "极限补盲",   # GAP_06
                ]
                insert_col_after(tbl, 0, "变更类型", col_types, width_cm=1.55)
                print(f"CH3 Table 3-8: inserted '变更类型' column (now {len(tbl.columns)} cols)")
                t38_updated = True
            else:
                t38_updated = True
            break
    assert t38_updated

    # --- 3.6 §3.3.3 Table 3-10 (+ B2_AL_70x4_P5 row), P102 Footnote, P108 Design Trade-off ---
    t310_updated = False
    for tbl in doc.tables:
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "B2_AL_70×4_P6" in joined and "4863.69" in joined:
            if "B2_AL_70×4_P5" not in joined:
                # Insert B2_AL_70x4_P5 right before the last row (B2_AL_70x4_P6)
                last_idx = len(tbl.rows) - 1
                insert_row_before(
                    tbl,
                    last_idx,
                    [
                        "B2_AL_70×4_P5",
                        "70×70×4 / 5052 5 mm",
                        "4763.64",
                        "5262.33",
                        "134.20",
                        "19.771",
                        "0.98 / 12.01 mm",
                        "1.257",
                        "仅满足硬约束的最轻方案（脚感越界）",
                    ],
                )
                # Update last row label (now last_idx + 1)
                set_cell_text_keep_style(tbl.rows[-1].cells[0], "B2_AL_70×4_P6")
                set_cell_text_keep_style(
                    tbl.rows[-1].cells[-1],
                    "同时满足 10 mm 踩踏要求的最轻方案（较母型 −12.96%）",
                )
                print("CH3 Table 3-10: inserted B2_AL_70×4_P5 and clarified B2_AL_70×4_P6")
            t310_updated = True
            break
    assert t310_updated

    done_p102 = done_p108 = False
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t.startswith("注：实验 B2 全矩阵分区统计"):
            if "未启用 P16 补强" not in t:
                set_para_text_keep_style(
                    p,
                    t + " 另注：表中 60 组 B2 算例（含 4763.64 kg 与 4863.69 kg 记录）均未启用 3.3.4 节 P16 检修口 50×50×4 补强次梁（+21.90 kg），最终工程交付质量应引用补强后同构型的复核结果（对应约 4885.59 kg）。",
                )
                print(f"CH3 P{i}: added P16 reinforcement caveat to Table 3-10 footnote")
            done_p102 = True
        elif t.startswith("（3）钢→铝换材触发“全局挠度边界下移”与最优角点律"):
            new_p108 = (
                "（3）踩踏舒适性要求对走道板选型的量化取舍与智能设计含义："
                "采用 5052-H32 铝走道板（图 3-8b）减轻悬臂死重后，60×60×5.0 主弦的悬臂挠度被压低至 20.286 mm，解锁了 6.0～7.0 mm 可行走廊。"
                "进一步按筛选条件对全部 60 个离散候选排序可见：在 2400 kg 活载、195 Pa 风压下，有 23 个候选满足本次筛选所纳入的硬约束，"
                "其中 15 个同时满足走道板相对踩踏挠度不超过 10 mm 的要求。"
                "两种筛选条件下的最轻候选均采用 70×70×4 mm 主弦，差别在于 5052-H32 铝走道板的厚度："
                "仅按硬约束筛选时最轻候选为 5 mm 铝板方案（4763.64 kg，局部踩踏挠度 12.005 mm）；"
                "将板厚由 5 mm 增至 6 mm（4863.69 kg，较母型减重 12.96%），悬吊质量增加 100.05 kg，局部踩踏挠度由 12.005 mm 降至 6.944 mm。"
                "由此可见，在本组候选范围内，是否将踩踏舒适性列为必须满足的设计要求，直接决定了走道板的最终选型。"
                "这一量化取舍亦为第 4 章设定了具体的智能设计任务：面对“尽量减重”与“满足踩踏舒适性后尽量减重”两条指令，"
                "系统应能说明两者的约束差别并返回相应候选；若工程规则已将 10 mm 定为强制限值，则只能推荐 6 mm 及以上板厚方案。"
            )
            set_para_text_keep_style(p, new_p108)
            print(f"CH3 P{i}: rewrote §3.3.3 finding (3) around Codex's hard_pass vs full_pass trade-off")
            done_p108 = True
    assert done_p102 and done_p108

    # --- 3.7 §3.4.2 Fatigue: Calibrate K_hs=3.30 across sections & remove "全寿命成本"/"压倒性优势" ---
    done_fat = 0
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if "将 3.1.2 节 SOLID186 超细实体子模型标定的焊趾热点应力集中系数" in t:
            set_para_text_keep_style(
                p,
                t.replace(
                    "本节将 3.1.2 节 SOLID186 超细实体子模型标定的焊趾热点应力集中系数 K⁠hs = 3.30 引入疲劳评估链条",
                    "本节以 3.1.2 节母型 70×70×5 节点 SOLID186 超细实体子模型标定的 K_{hs} = 3.30 作为基准参考集中系数，引入一阶热点疲劳风险初筛链条",
                ),
            )
            print(f"CH3 P{i}: calibrated §3.4.2 K_hs=3.30 scope")
            done_fat += 1
        elif t.startswith("注：*按线性应力幅比例外推全铝 B4 方案"):
            if "几何修正差异" not in t:
                set_para_text_keep_style(
                    p,
                    t + " 另注：表中各跨截面/跨材质构型统一采用母型 70×70×5 节点标定值 K_{hs} = 3.30 进行一阶热点风险初筛；因不同宽厚比与支主管宽比对应的三维实际集中系数存在几何修正差异，薄壁或全铝构型正式定型前仍须建立对应节点实体子模型复核。",
                )
                print(f"CH3 P{i}: added K_hs geometric scope caveat to Table 3-13 footnote")
            done_fat += 1
        elif t.startswith("表 3-13 与图 3-12 揭示了一项极具工程洞察力"):
            new_p135 = (
                "表 3-13 与图 3-12 展示了多构型在名义疲劳与一阶热点疲劳初筛口径下的差异特征："
                "（1）在 1600 kg 额定活载下，全钢母型（A1）与扩廓减薄全钢（B2）的名义疲劳安全系数为 2.77～3.64，"
                "按基准参考系数 K_{hs} = 3.30 估算的焊趾热点应力幅为 45.0～45.5 MPa（占 FAT90 的 50%），安全裕度充沛；"
                "（2）钢铝混材方案 B3 在活载提升 50% 至 2400 kg 后，尽管静强度利用率仅 51%，"
                "一阶热点估算幅值已升至 81.3 MPa（占 FAT90 的 90.3%），提示高荷载频次应用时应对折线区角焊缝采取打磨消尖或全熔透工艺控制；"
                "（3）全铝桁架 B4（6061-T6 100×100×6）在 1600 kg 下的主弦名义应力幅仅 9.25 MPa、静强利用率不足 25%，"
                "但由于铝合金焊接接头的特征疲劳强度 FAT40 仅为钢结构的 44%，按基准参考系数 K_{hs} = 3.30 初筛时，"
                "1600 kg 下热点利用率即达 76.3%（B5 为 80.1%），按活载比例线性估算至 2400 kg 时热点幅值达 45.8 MPa（已超出 FAT40）。"
                "综合静刚度、抗风横摆与一阶焊接热点疲劳初筛结果，在本文所涉 1600～2400 kg 常规提载工况下，"
                "“Q355B 钢桁架骨架 + 6 mm 5052/5083 铝走道板”混材架构在多物理约束间表现出更均衡的工程适应性；"
                "全铝焊接桁架则更宜限定于低活载（≤ 1200～1600 kg）、低风区且对减重存在刚性约束的特定场景，并在定型前补充专属焊趾实体子模型复核。"
            )
            set_para_text_keep_style(p, new_p135)
            print(f"CH3 P{i}: tightened §3.4.2 fatigue conclusions & removed '全寿命成本'/'压倒性优势'")
            done_fat += 1
    assert done_fat == 3, f"Expected 3 fatigue updates, got {done_fat}"

    # --- 3.8 §3.5 Chapter Summary (P137-P141) ---
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if t.startswith("本章围绕不伸缩单层大跨度桥梁检查车"):
            replace_in_para_runs(p, "单因素灵敏度", "单因素响应与组合变型对照")
        elif t.startswith("（1）厘清了全论文四口径质量关系"):
            replace_in_para_runs(p, "并精准标定焊趾热点系数", "并标定母型节点基准焊趾热点系数")
        elif t.startswith("（2）多工况静力与非线性/屈曲校核证明"):
            set_para_text_keep_style(
                p,
                "（2）多工况静力与非线性/屈曲校核表明：全钢母型全局静强度冗余显著（LC2 利用率 42.1%），主控项为大悬臂偏载挠度与走道板局部踩踏；"
                "8 级风叠加重动载下横向风摆增幅达 +122.7%（32.15 mm）；"
                "在五个代表构型的 LC2 工况下，几何非线性挠度增幅为 0.43%～0.97%、应力增幅为 0.52%～1.24%，最小正屈曲因子 λ_{cr,1} = 16.43～30.61 ≫ 4.0，"
                "支持第 4 章在代理模型采样与整车批量初筛阶段采用线弹性静力求解。",
            )
        elif t.startswith("（3）实验 B1（20 组）与实验 B2（60 组）首次量化了"):
            set_para_text_keep_style(
                p,
                "（3）实验 B1（20 组）在全车梁-壳耦合模型中定量验证了局部踩踏响应服从薄板弯曲幂律标度关系（σ ∝ t^{−1.99}、w_{rel} ∝ t^{−3.00}，R^{2} = 1.0000）；"
                "实验 B2（60 组）揭示了 60×60×5 钢板组的“非单调可行窄窗”效应，并量化了 2400 kg / 195 Pa 下踩踏舒适性要求对走道板选型的直接影响——"
                "仅满足硬约束（23/60）时最轻方案为 70×70×4 + 5 mm 5052（4763.64 kg，w_{rel} = 12.005 mm），叠加 10 mm 踩踏挠度要求（15/60）后需增厚至 6 mm 5052（4863.69 kg，增加 100.05 kg，w_{rel} 降至 6.944 mm；叠加 P16 补强次梁 +21.90 kg 后约 4885.59 kg）；"
                "针对 P16 检修口无支承角点超限问题，验证了增设 50×50×4 补强次梁可使角点应力下降约 77%、相对挠度下降约 98%。",
            )
        elif t.startswith("（4）模态与热点疲劳分析证实全构型无运行"):
            set_para_text_keep_style(
                p,
                "（4）模态与一阶热点疲劳初筛表明全构型无运行/涡激共振风险；全铝桁架虽可提升一阶基频 +22.0%，但按母型参考集中系数 K_{hs} = 3.30 评估时在 2400 kg 高载下存在突出的焊接热点疲劳风险，"
                "为常规提载工况优先采用钢铝混材架构提供了多物理约束依据。"
                "为衔接第 4 章物理引导高斯过程（PI-GP）代理门禁、受约束闭环寻优与第 5 章三维自动改型，"
                "表 3-14 汇总了本章交付的多维硬/软约束阈值、物理先验规则及构造固化边界。",
            )
    print("CH3 §3.5: updated summary paragraphs P137-P141")

    # --- 3.9 Table 3-14: Remove NSGA-II, sync 291.0 MPa & 18.38 mm & Lc/350 & NL range & PI-GP prior ---
    t314_done = False
    for tbl in doc.tables:
        joined = " ".join(c.text for r in tbl.rows for c in r.cells)
        if "NSGA-II" in joined or ("284.0 MPa" in joined and "P16" in joined):
            for r in tbl.rows:
                c0 = r.cells[0].text
                if "全局静强度" in c0:
                    set_cell_text_keep_style(
                        r.cells[2],
                        "≤ [σ]_{A/B/C}（Q355B: 239.9/264.9/291.0 MPa；6061-T6: 141.2/155.8 MPa，A/B 类）",
                    )
                    set_cell_text_keep_style(
                        r.cells[3],
                        "§3.2.1；纳入第 4 章 PI-GP 门禁与受约束闭环寻优硬约束判据",
                    )
                elif "全局刚度" in c0:
                    set_cell_text_keep_style(
                        r.cells[2],
                        "钢结构 LC2 总挠度 ≤ 21.0 mm（L_{c}/350）；JT/T 1430 纯活载 LC5：钢 ≤ 18.38 mm（L_{c}/400）、铝 ≤ 29.40 mm（L_{c}/250）",
                    )
                elif "局部脚感" in c0:
                    set_cell_text_keep_style(
                        r.cells[3],
                        "§3.3.2～§3.3.3；决定 5 mm 与 6 mm 铝板选型取舍，纳入任务二软/硬约束配置",
                    )
                elif "焊接疲劳" in c0:
                    set_cell_text_keep_style(
                        r.cells[2],
                        "E4 名义 n_{f}(K3/K4) ≥ 1.35；母型参考 K_{hs} = 3.30 一阶热点初筛：Δσ_{hs} ≤ FAT90（钢）/ FAT40（铝）",
                    )
                elif "建模与失稳简化" in c0:
                    set_cell_text_keep_style(
                        r.cells[2],
                        "LC2 五构型挠度 NL 增幅 0.43%～0.97%、应力增幅 0.52%～1.24%；λ_{cr,1} ≥ 16.43 ≫ 4.0，整车初筛用线弹性",
                    )
                elif "降维与构造固化" in c0:
                    set_cell_text_keep_style(r.cells[0], "降维、先验与构造固化")
                    set_cell_text_keep_style(
                        r.cells[2],
                        "主寻优聚焦 G1/G2/G3/G4/G6（G5/G7 解耦，G8 法兰保留）；交付桁架移轴先验与走道板幂律规则；固化 P16 次梁",
                    )
            print("CH3 Table 3-14: synced all thresholds, removed NSGA-II, added PI-GP prior interface")
            t314_done = True
            break
    assert t314_done

    doc.save(str(CH3_DOCX))
    print(f"SAVED {CH3_DOCX.name}")


# ==============================================================================
# 4. WORD COM REFRESH TOC + EXPORT ALL 3 PDFS + RENDER MODIFIED PAGES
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
    rendered = set()
    for pno in range(len(pdf)):
        txt = pdf[pno].get_text("text")
        if any(m in txt for m in match_terms):
            if pno not in rendered:
                out_png = OUT_QA / f"{tag}_p{pno + 1:02d}.png"
                pdf[pno].get_pixmap(dpi=140).save(str(out_png))
                rendered.add(pno)
    print(f"  Rendered {len(rendered)} pages for {tag}: {sorted(p + 1 for p in rendered)}")
    pdf.close()


def main() -> None:
    revise_ch1()
    revise_ch2()
    revise_ch3()

    export_and_render(CH1_DOCX, "ch1_round3.pdf", ["检验物理特征对跨材料", "1.3 研究目标与主要研究内容"], "ch1")
    export_and_render(CH2_DOCX, "ch2_round3.pdf", ["表 2-11", "166+76"], "ch2")
    export_and_render(
        CH3_DOCX,
        "ch3_round3.pdf",
        ["291.0 MPa（32.5%）", "单侧悬臂长 7.348 m", "表 3-8", "B2_AL_70×4_P5", "表 3-13", "表 3-14"],
        "ch3",
    )


if __name__ == "__main__":
    main()
