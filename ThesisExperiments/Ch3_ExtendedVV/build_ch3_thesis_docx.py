# -*- coding: utf-8 -*-
"""
Main runner: builds Chapter 3 initial version Word document matching Chapter 2
WHUT Master's thesis formatting, updates Word TOC via COM, exports PDF & contact sheets,
and consolidates all Chapter 3 final figures & editable source files.
"""
import os
import shutil
from ch3_docx_engine import WhutChapterDoc, refresh_toc_and_export_pdf
from ch3_sections_31_32 import append_ch3_part1
from ch3_sections_33_35 import append_ch3_part2

TEMPLATE_DOCX = r"E:\毕业论文\02已写论文\第二章\第2章_完整增强定稿版.docx"
CH3_DIR = r"E:\毕业论文\02已写论文\第三章"
OUT_DOCX = os.path.join(CH3_DIR, "第3章_结构力学分析与多维约束边界研究_初版.docx")

VERIFY_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV\verify_ch3_docx"
PDF_PATH = os.path.join(VERIFY_DIR, "ch3_draft_v1.pdf")
PAGE_PNG_DIR = os.path.join(VERIFY_DIR, "pages")

BUNDLE_DIR = os.path.join(CH3_DIR, "第3章_最终图件与可编辑源文件汇总")
FIG_VV = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV\figures"
FIG_CT = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ConstraintTransition"
RAW_CONTOUR_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV\m2_walkway_contours"
RAW_SUBMODEL_DIR = r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch4_CadSubmodelAndAgent\solid186_contours"


def assemble_ch3_editable_bundle():
    d_png = os.path.join(BUNDLE_DIR, "01_论文终版高清图_600DPI")
    d_ori = os.path.join(BUNDLE_DIR, "02_Origin可编辑工程与数据")
    d_vec = os.path.join(BUNDLE_DIR, "03_矢量可编辑源文件_SVG与PDF")
    d_raw = os.path.join(BUNDLE_DIR, "04_原始ANSYS云图与实算数据表")
    for d in (d_png, d_ori, d_vec, d_raw):
        os.makedirs(d, exist_ok=True)

    # Clear stale numbered PNG/SVG/PDF files in 01_ and 03_ so numbering matches 1..12 strictly
    for clean_dir in (d_png, d_vec):
        for fn in os.listdir(clean_dir):
            if fn.startswith("图3-"):
                os.remove(os.path.join(clean_dir, fn))

    # 1. Final 12 thesis figures (600 DPI PNG)
    fig_map = [
        ("图3-1_梁壳混合模型与29块显式走道铺板网格.png", os.path.join(FIG_VV, "fig3_1_beam_shell_model_plates.png")),
        ("图3-2_三档网格无关性收敛曲线.png", os.path.join(FIG_VV, "fig3_1_mesh_convergence_minimal.png")),
        ("图3-3_模型保真度对照与SOLID186热点收敛.png", os.path.join(FIG_VV, "fig3_2_vv_sensitivity_and_scf.png")),
        ("图3-4_母型静力与29块走道板踩踏及子模型云图.png", os.path.join(FIG_VV, "fig3_4_static_walkway_solid186_contours.png")),
        ("图3-5_风载动载包络与非线性屈曲裕度.png", os.path.join(FIG_VV, "fig3_4_wind_dyn_nl_buckle.png")),
        ("图3-6_八结构域单因素OAT灵敏度龙卷风.png", os.path.join(FIG_VV, "fig3_5_oat_sensitivity_minimal.png")),
        ("图3-7_走道板材质厚度配对解耦.png", os.path.join(FIG_CT, "fig3_x_deck_paired_decoupling.png")),
        ("图3-8_二维主动约束转移可行域.png", os.path.join(FIG_CT, "fig3_x_feasibility_constraint_map.png")),
        ("图3-9_P16检修口角点次梁补强定量对比.png", os.path.join(FIG_VV, "fig3_8_p16_hatch_reinforcement.png")),
        ("图3-10_P16检修口角点补强前后应力变形云图.png", os.path.join(FIG_VV, "fig3_10_p16_lc8_contours.png")),
        ("图3-11_含29块走道板前三阶主振型与工况I云图.png", os.path.join(FIG_VV, "fig3_11_modal_fatigue_29plates_contours.png")),
        ("图3-12_多构型模态避振与热点疲劳利用率.png", os.path.join(FIG_VV, "fig3_10_modal_avoidance_and_fatigue.png")),
    ]
    for dst_name, src_p in fig_map:
        shutil.copy2(src_p, os.path.join(d_png, dst_name))

    # 2. Native Origin 2024 (.opju) + Excel (.xlsx)
    for src_p, dst_name in [
        (os.path.join(FIG_CT, "Ch3_ConstraintTransition_Origin2024.opju"),
         "第3章_走道板解耦与二维可行域_Origin2024.opju"),
        (os.path.join(FIG_CT, "Ch3_ConstraintTransition_OriginData.xlsx"),
         "第3章_走道板解耦与二维可行域源数据.xlsx"),
    ]:
        if os.path.exists(src_p):
            shutil.copy2(src_p, os.path.join(d_ori, dst_name))

    # 3. Editable Vector Sources (SVG + PDF for all 8 analytical figures)
    vec_pairs = [
        ("图3-2_三档网格无关性收敛曲线", os.path.join(FIG_VV, "fig3_1_mesh_convergence_minimal")),
        ("图3-3_模型保真度对照与SOLID186热点收敛", os.path.join(FIG_VV, "fig3_2_vv_sensitivity_and_scf")),
        ("图3-5_风载动载包络与非线性屈曲裕度", os.path.join(FIG_VV, "fig3_4_wind_dyn_nl_buckle")),
        ("图3-6_八结构域单因素OAT灵敏度龙卷风", os.path.join(FIG_VV, "fig3_5_oat_sensitivity_minimal")),
        ("图3-7_走道板材质厚度配对解耦", os.path.join(FIG_CT, "fig3_x_deck_paired_decoupling")),
        ("图3-8_二维主动约束转移可行域", os.path.join(FIG_CT, "fig3_x_feasibility_constraint_map")),
        ("图3-9_P16检修口角点次梁补强定量对比", os.path.join(FIG_VV, "fig3_8_p16_hatch_reinforcement")),
        ("图3-12_多构型模态避振与热点疲劳利用率", os.path.join(FIG_VV, "fig3_10_modal_avoidance_and_fatigue")),
    ]
    for base_dst, base_src in vec_pairs:
        for ext in (".svg", ".pdf"):
            if os.path.exists(base_src + ext):
                shutil.copy2(base_src + ext, os.path.join(d_vec, base_dst + ext))

    # 4. Raw verified CSV tables & original ANSYS contours
    csv_list = [
        r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV\ch3_extended_vv_results.csv",
        r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_DataFoundation\mesh_convergence\mesh_convergence_table.csv",
        r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_DataFoundation\sensitivity\step1_plus_20runs.csv",
        r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ConstraintTransition\deck_paired_results.csv",
        r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ConstraintTransition\feasibility_map_2d_results.csv",
        r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch4_CadSubmodelAndAgent\solid186_submodel_comparison.csv",
    ]
    for cp in csv_list:
        if os.path.exists(cp):
            shutil.copy2(cp, os.path.join(d_raw, os.path.basename(cp)))

    for raw_dir in (RAW_CONTOUR_DIR, RAW_SUBMODEL_DIR):
        if os.path.isdir(raw_dir):
            for fn in os.listdir(raw_dir):
                if fn.lower().endswith(".png"):
                    shutil.copy2(os.path.join(raw_dir, fn), os.path.join(d_raw, fn))

    # 5. Inventory README
    readme_p = os.path.join(BUNDLE_DIR, "00_图件清单与编辑说明.md")
    with open(readme_p, "w", encoding="utf-8") as f:
        f.write("""# 第三章 最终图件与可编辑源文件汇总清单

本文件夹汇总了《第三章 桥梁检查车结构力学分析与多维约束边界研究》初版 Word 文档中全部 12 幅插图的高清 600 DPI 终版图、原生 Origin 2024 可编辑工程（`.opju`）、配套 Excel 源数据（`.xlsx`）、纯矢量可编辑源文件（`.svg` / `.pdf`）以及全新导出的含 29 块显式走道铺板原始 ANSYS 18.0 单幅云图与全量 CSV 实算表。

## 1. 论文终版插图与可编辑源文件映射表

| 论文图号 | 图名 | 600 DPI 终版图 (`01_...`) | 原生 Origin 2024 工程 (`02_...`) | 矢量源文件 (`03_...`) |
| :---: | :--- | :--- | :--- | :--- |
| **图 3-1** | 桥梁检查车 BEAM188 空间桁架与 29 块显式 SHELL181 防滑走道铺板混合有限元模型 | `图3-1_梁壳混合模型与29块显式走道铺板网格.png` | ANSYS 18.0 原图见 `04_原始ANSYS云图...` (`M2_BASE_00~02`) | — |
| **图 3-2** | 三档网格尺寸下的全局与局部力学响应收敛曲线及求解耗时对比 | `图3-2_三档网格无关性收敛曲线.png` | `第3章_扩展验证与多物理分析_Origin2024.opju` (`G1_Mesh`) | `.svg` / `.pdf` |
| **图 3-3** | 模型保真度敏感性对照及 SOLID186 焊接节点三档加密热点收敛特性 | `图3-3_模型保真度对照与SOLID186热点收敛.png` | `第3章_扩展验证与多物理分析_Origin2024.opju` (`G2_VV_SCF`) | `.svg` / `.pdf` |
| **图 3-4** | 母型检查车典型工况静力响应、29 块显式走道铺板踩踏及 SOLID186 焊趾热点云图 | `图3-4_母型静力与29块走道板踩踏及子模型云图.png` | ANSYS 18.0 原图见 `04_` (`M2_BASE_03/04/06` + `solid186`) | — |
| **图 3-5** | 风载—动载耦合包络及五类典型构型的几何非线性偏差与正屈曲安全裕度 | `图3-5_风载动载包络与非线性屈曲裕度.png` | `第3章_扩展验证与多物理分析_Origin2024.opju` (`G3_WindDyn`, `G4_NLBuck`) | `.svg` / `.pdf` |
| **图 3-6** | 八结构域及外部载荷单因素（OAT）多指标灵敏度龙卷风对比 | `图3-6_八结构域单因素OAT灵敏度龙卷风.png` | `第3章_扩展验证与多物理分析_Origin2024.opju` (`G5_OAT`) | `.svg` / `.pdf` |
| **图 3-7** | 走道板材质—厚度配对解耦与全局/局部双向耦合特性（实验 B1） | `图3-7_走道板材质厚度配对解耦.png` | `第3章_走道板解耦与二维可行域_Origin2024.opju` (`Graph1`) | `.svg` / `.pdf` |
| **图 3-8** | 二维“主弦规格 × 走道板厚度”主动约束转移可行域对比（实验 B2） | `图3-8_二维主动约束转移可行域.png` | `第3章_走道板解耦与二维可行域_Origin2024.opju` (`Graph2`) | `.svg` / `.pdf` |
| **图 3-9** | P16 检修口无支承角点（LC8）局部应力与相对挠度补强前后定量对比 | `图3-9_P16检修口角点次梁补强定量对比.png` | `第3章_扩展验证与多物理分析_Origin2024.opju` (`G6_P16`) | `.svg` / `.pdf` |
| **图 3-10** | P16 检修口平台板（LC8，3.5 kN）原构造与增设 50×50×4 次梁补强前后应力及变形云图对比 | `图3-10_P16检修口角点补强前后应力变形云图.png` | ANSYS 18.0 原图见 `04_` (`M2_P16_ORIG/REINF_00~01`) | — |
| **图 3-11** | 母型检查车含 29 块显式走道铺板的前三阶预应力主振型及工况I应力云图 | `图3-11_含29块走道板前三阶主振型与工况I云图.png` | ANSYS 18.0 原图见 `04_` (`M2_BASE_07~10`) | — |
| **图 3-12** | 多构型预应力模态避振频谱及叠加实体子模型 SCF 的焊接热点疲劳利用率 | `图3-12_多构型模态避振与热点疲劳利用率.png` | `第3章_扩展验证与多物理分析_Origin2024.opju` (`G7_ModFat`) | `.svg` / `.pdf` |

## 2. 后续修改建议
- **微调曲线/坐标轴/色板/数字标注**：直接双击 `02_Origin可编辑工程与数据/` 中的两个 `.opju` 文件，用本机 Origin 2024 打开编辑后导出 600 DPI PNG 或 EMF；
- **排版级精细编辑（字号、图例、局部标注）**：用 Adobe Illustrator、Inkscape 或 Visio 直接打开 `03_矢量可编辑源文件_SVG与PDF/` 中的 `.svg` / `.pdf` 文件无损修改。
""")

    total_files = sum(len(fs) for _, _, fs in os.walk(BUNDLE_DIR))
    print(f"CONSOLIDATED CH3 BUNDLE -> {BUNDLE_DIR} ({total_files} files)")


def main():
    w = WhutChapterDoc(
        template_docx=TEMPLATE_DOCX,
        chapter_header_text="第三章 桥梁检查车结构力学分析与多维约束边界研究",
    )
    append_ch3_part1(w)
    append_ch3_part2(w)
    w.verify_and_save(
        out_docx=OUT_DOCX,
        expected_figs=12,
        expected_tbls=14,
        expected_eqs=15,
    )
    n_pages, sheets = refresh_toc_and_export_pdf(OUT_DOCX, PDF_PATH, PAGE_PNG_DIR)
    print("Contact sheets:")
    for sp in sheets:
        print(" ", sp)
    assemble_ch3_editable_bundle()


if __name__ == "__main__":
    main()
