# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "originpro>=1.1",
#     "numpy>=1.26",
#     "pandas>=2.2",
#     "openpyxl>=3.1",
# ]
# ///
"""
Build native editable Origin 2024 project (.opju) + structured Excel (.xlsx)
for all Chapter 3 Extended V&V & Multi-Physics figures:
  - Fig3_1_MeshConv      : 3-tier mesh convergence (LC2 stress & deflection)
  - Fig3_2a_VV_Sens      : Model fidelity sensitivity (MASS21 +262/+353 kg, BC2, Full-weld skin)
  - Fig3_2b_SOLID186_SCF : BEAM188 vs 3-tier SOLID186 far-field & IIW hotspot convergence
  - Fig3_4a_WindDyn      : Wind (125/195/280 Pa) x Dynamic impact factor envelope
  - Fig3_4b_NL_Buckle    : Positive buckling factor & NLGEOM deflection/stress deviation
  - Fig3_8a_P16_Stress   : P16 hatch corner LC8 peak stress Orig vs +50x50x4 sub-frame
  - Fig3_8b_P16_Wrel     : P16 hatch corner LC8 relative sag Orig vs +50x50x4 sub-frame (log Y)
  - Fig3_10a_Modal       : Modes 1~6 natural frequencies across Steel/Hybrid/Al schemes
  - Fig3_10b_Fatigue     : Nominal K3/K4 safety factors & IIW hotspot utilization
"""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import openpyxl
import originpro as op
import pandas as pd

EXP_ROOT = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments")
VV_CSV = EXP_ROOT / "Ch3_ExtendedVV" / "ch3_extended_vv_results.csv"
MESH_CSV = EXP_ROOT / "Ch3_DataFoundation" / "mesh_convergence" / "mesh_convergence_table.csv"
OAT_CSV = EXP_ROOT / "Ch3_DataFoundation" / "sensitivity" / "step1_plus_20runs.csv"
SOLID_CSV = EXP_ROOT / "Ch4_CadSubmodelAndAgent" / "solid186_submodel_comparison.csv"
CH3_B1B2_OPJU = EXP_ROOT / "Ch3_ConstraintTransition" / "Ch3_ConstraintTransition_Origin2024.opju"
CH3_B1B2_XLSX = EXP_ROOT / "Ch3_ConstraintTransition" / "Ch3_ConstraintTransition_OriginData.xlsx"

OUT_DIR = Path(r"E:\毕业论文\02已写论文\第三章\第3章_最终图件与可编辑源文件汇总\02_Origin可编辑工程与数据")
OPJU_OUT = OUT_DIR / "第3章_扩展验证与多物理分析_Origin2024.opju"
XLSX_OUT = OUT_DIR / "第3章_扩展验证与多物理源数据.xlsx"


def style_box(gl: op.GLayer, show_right: bool = True) -> None:
    y_ax = 3 if show_right else 1
    gl.lt_exec(
        f"layer.x.showAxes = 3; layer.y.showAxes = {y_ax};"
        "layer.x.thickness = 1.5; layer.y.thickness = 1.5;"
        "layer.x.minorTicks = 0; layer.y.minorTicks = 0;"
        "xb.fsize = 18; yb.fsize = 18; layer.x.label.pt = 15; layer.y.label.pt = 15;"
    )


def place_leg(gl: op.GLayer, xf: float, yf: float, fsize: int = 12) -> None:
    gl.activate()
    gl.lt_exec(
        f"legend -s; legend.fsize = {fsize}; legend.box = 1;"
        f"legend.x = layer.x.from + (layer.x.to - layer.x.from) * {xf:.3f};"
        f"legend.y = layer.y.from + (layer.y.to - layer.y.from) * {yf:.3f};"
    )


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Also copy Ch3 B1/B2 ConstraintTransition Origin project alongside
    if CH3_B1B2_OPJU.exists():
        shutil.copy2(CH3_B1B2_OPJU, OUT_DIR / "第3章_走道板解耦与二维可行域_Origin2024.opju")
    if CH3_B1B2_XLSX.exists():
        shutil.copy2(CH3_B1B2_XLSX, OUT_DIR / "第3章_走道板解耦与二维可行域源数据.xlsx")

    df = pd.read_csv(VV_CSV, encoding="utf-8-sig")
    mesh_df = pd.read_csv(MESH_CSV, encoding="utf-8-sig")
    oat_df = pd.read_csv(OAT_CSV, encoding="utf-8-sig")

    a1 = df[df["case_id"] == "A1_BASE_REF"].iloc[0]

    # ---------- 1. Export structured Origin-ready Excel ----------
    wb_xl = openpyxl.Workbook()
    wb_xl.remove(wb_xl.active)

    ws = wb_xl.create_sheet("Fig3_1_MeshConv")
    ws.append(["网格档位", "总单元数", "工况II主梁应力", "工况II悬臂挠度", "35#板相对挠度", "一阶基频", "求解耗时"])
    ws.append(["-", "个", "MPa", "mm", "mm", "Hz", "s"])
    for _, r in mesh_df.iterrows():
        ws.append([r["label"], int(r["total_elems"]), float(r["lc2_stress_mpa"]), float(r["lc2_uy_mm"]),
                   float(r["p35_wrel_mm"]), float(r["f1_hz"]), float(r["elapsed_sec"])])

    ws = wb_xl.create_sheet("Fig3_2a_VVSens")
    ws.append(["验证工况", "LC2应力变化率", "LC2挠度变化率", "一阶频率变化率", "悬吊质量", "LC2应力", "LC2挠度", "一阶频率"])
    ws.append(["-", "%", "%", "%", "kg", "MPa", "mm", "Hz"])
    vv_rows = []
    for cid, lbl in [("A2_MASS21_P261", "附件+262kg"), ("A3_MASS21_P353", "全口径差+353kg"),
                     ("A4_BC2_FOURPIN", "四铰支承BC2"), ("A5_SKIN_FULLWELD", "全焊蒙皮耦合")]:
        r = df[df["case_id"] == cid].iloc[0]
        ds = round((r["lc2_smain"] - a1["lc2_smain"]) / a1["lc2_smain"] * 100.0, 2)
        du = round((r["lc2_uytip"] - a1["lc2_uytip"]) / a1["lc2_uytip"] * 100.0, 2)
        df1 = round((r["f_mode1"] - a1["f_mode1"]) / a1["f_mode1"] * 100.0, 2)
        vv_rows.append((lbl, ds, du, df1))
        ws.append([lbl, ds, du, df1, float(r["mass_total"]), float(r["lc2_smain"]), float(r["lc2_uytip"]), float(r["f_mode1"])])

    ws = wb_xl.create_sheet("Fig3_2b_SOLID186")
    ws.append(["网格级别", "远场名义应力", "IIW拉侧热点", "IIW压侧热点", "135度奇异峰值"])
    ws.append(["-", "MPa", "MPa", "MPa", "MPa"])
    s186_rows = [
        ("BEAM188名义", 64.00, 52.61, 56.25, None),
        ("SOLID中网(5.2万)", 63.52, 202.60, 217.23, 289.02),
        ("SOLID细网(17.8万)", 63.52, 175.25, 203.51, 349.90),
        ("SOLID超细(33.3万)", 63.51, 173.38, 222.16, 384.58),
    ]
    for row in s186_rows:
        ws.append(list(row))

    ws = wb_xl.create_sheet("Fig3_4a_WindDyn")
    ws.append(["计算风压", "静载应力(1.00)", "轻动载应力(1.05/1.10)", "重动载应力(1.10/1.15)", "重动载侧摆UZ", "重动载竖挠UY"])
    ws.append(["Pa", "MPa", "MPa", "MPa", "mm", "mm"])
    wd_df = df[(df["case_id"] == "A1_BASE_REF") | (df["package"] == "B_WD")]
    winds = [125.0, 195.0, 280.0]
    wd_s100, wd_s105, wd_s110, wd_uz, wd_uy = [], [], [], [], []
    for wv in winds:
        r0 = wd_df[np.isclose(wd_df["wind_pa"], wv) & np.isclose(wd_df["phi_dead"], 1.00)].iloc[0]
        r5 = wd_df[np.isclose(wd_df["wind_pa"], wv) & np.isclose(wd_df["phi_dead"], 1.05)].iloc[0]
        r10 = wd_df[np.isclose(wd_df["wind_pa"], wv) & np.isclose(wd_df["phi_dead"], 1.10)].iloc[0]
        wd_s100.append(float(r0["lc2_smain"]))
        wd_s105.append(float(r5["lc2_smain"]))
        wd_s110.append(float(r10["lc2_smain"]))
        wd_uz.append(float(r10["lc2_uzmax"]))
        wd_uy.append(float(r10["lc2_uytip"]))
        ws.append([wv, wd_s100[-1], wd_s105[-1], wd_s110[-1], wd_uz[-1], wd_uy[-1]])

    ws = wb_xl.create_sheet("Fig3_4b_NL_Buckle")
    ws.append(["代表构型", "最低正屈曲因子", "挠度非线性偏差", "应力非线性偏差", "线性UY", "非线性UY"])
    ws.append(["-", "-", "%", "%", "mm", "mm"])
    nl_order = [
        ("A1_BASE_REF", "钢母型70×5"),
        ("B2_STEEL_80x4", "扩廓钢80×4"),
        ("B3_HYBRID_70x4_AL6", "钢铝优解"),
        ("B4_AL6061_100x6", "全铝100×6"),
        ("B5_AL6061_90x100x6_W195", "全铝90×100"),
    ]
    nl_lbls, nl_blf, nl_du, nl_ds = [], [], [], []
    for cid, lbl in nl_order:
        r = df[df["case_id"] == cid].iloc[0]
        pos = min(float(r[f"blf_lc2_{k}"]) for k in range(1, 7) if float(r[f"blf_lc2_{k}"]) > 0.1)
        du = round((r["nl_lc2_uytip_mm"] - r["lc2_uytip"]) / r["lc2_uytip"] * 100.0, 3)
        ds = round((r["nl_lc2_smain_mpa"] - r["lc2_smain"]) / r["lc2_smain"] * 100.0, 3)
        nl_lbls.append(lbl); nl_blf.append(round(pos, 2)); nl_du.append(du); nl_ds.append(ds)
        ws.append([lbl, round(pos, 2), du, ds, float(r["lc2_uytip"]), float(r["nl_lc2_uytip_mm"])])

    ws = wb_xl.create_sheet("Fig3_8_P16_LC8")
    ws.append(["走道板规格", "原构型峰值应力", "次梁补强应力", "应力降幅", "原构型相对挠度", "补强相对挠度", "挠度降幅"])
    ws.append(["-", "MPa", "MPa", "%", "mm", "mm", "%"])
    p16_lbls, p16_so, p16_sr, p16_wo, p16_wr = [], [], [], [], []
    for co, cr, lbl in [("C1_STEEL4_ORIG", "C2_STEEL4_REINF", "Q355B 4mm"),
                        ("C3_STEEL3_ORIG", "C4_STEEL3_REINF", "Q355B 3mm"),
                        ("C5_AL5_ORIG", "C6_AL5_REINF", "5052铝 5mm"),
                        ("C7_AL6_ORIG", "C8_AL6_REINF", "5052铝 6mm")]:
        ro = df[df["case_id"] == co].iloc[0]
        rr = df[df["case_id"] == cr].iloc[0]
        so, sr = round(float(ro["p16_lc8_stress_mpa"]), 2), round(float(rr["p16_lc8_stress_mpa"]), 2)
        wo, wr = round(float(ro["p16_lc8_wrel_mm"]), 2), round(float(rr["p16_lc8_wrel_mm"]), 2)
        p16_lbls.append(lbl); p16_so.append(so); p16_sr.append(sr); p16_wo.append(wo); p16_wr.append(wr)
        ws.append([lbl, so, sr, round((sr - so) / so * 100.0, 1), wo, wr, round((wr - wo) / wo * 100.0, 1)])

    ws = wb_xl.create_sheet("Fig3_10_ModalFatigue")
    ws.append(["构型", "f1", "f2", "f3", "f4", "f5", "f6", "K3安全系数", "K4安全系数", "主弦最大应力幅", "IIW热点利用率"])
    ws.append(["-", "Hz", "Hz", "Hz", "Hz", "Hz", "Hz", "-", "-", "MPa", "%"])
    mf_k3, mf_k4, mf_hu = [], [], []
    fat_map = {"A1_BASE_REF": 90.0, "B2_STEEL_80x4": 90.0, "B3_HYBRID_70x4_AL6": 90.0, "B4_AL6061_100x6": 40.0, "B5_AL6061_90x100x6_W195": 40.0}
    for cid, lbl in nl_order:
        r = df[df["case_id"] == cid].iloc[0]
        ds_c = max(float(r["fat_g1_ds"]), float(r["fat_g2_ds"]))
        hu = round(3.30 * ds_c / fat_map[cid] * 100.0, 1)
        mf_k3.append(float(r["fat_min_nf_k3"]))
        mf_k4.append(float(r["fat_min_nf_k4"]))
        mf_hu.append(hu)
        ws.append([lbl] + [round(float(r[f"f_mode{k}"]), 4) for k in range(1, 7)] + [mf_k3[-1], mf_k4[-1], round(ds_c, 2), hu])

    # Raw 26-case full sheet
    ws_raw = wb_xl.create_sheet("All26_ANSYS_Raw")
    keep = ["package", "case_id", "desc", "mass_total", "lc1_smain", "lc1_uytip", "lc2_smain", "lc2_uytip", "lc2_uzmax",
            "nl_lc2_uytip_mm", "nl_lc2_smain_mpa", "blf_lc2_5", "blf_lc2_6", "p16_lc8_stress_mpa", "p16_lc8_wrel_mm",
            "f_mode1", "f_mode2", "f_mode3", "fat_min_nf_k3", "fat_min_nf_k4"]
    ws_raw.append(keep)
    for _, r in df.iterrows():
        ws_raw.append([r[c] if c in df.columns else None for c in keep])

    wb_xl.save(XLSX_OUT)
    print(f"SAVED EXCEL -> {XLSX_OUT}")

    # ---------- 2. Build Native Origin 2024 .opju ----------
    op.set_show(False)
    op.new()
    try:
        wb = op.find_book("w", "Book1")
        if wb is None:
            wb = op.new_book("w", lname="Book_Ch3_ExtendedVV")
        else:
            wb.lname = "Book_Ch3_ExtendedVV"

        # Sheet 1: VV Sensitivity -> Graph1
        ws_vv = wb[0]
        ws_vv.name = "Fig3_2a_VVSens"
        ws_vv.cols = 4
        ws_vv.from_list(0, [x[0] for x in vv_rows], lname="验证工况", axis="X")
        ws_vv.from_list(1, [x[1] for x in vv_rows], lname="LC2应力变化", units="%", comments="LC2应力", axis="Y")
        ws_vv.from_list(2, [x[2] for x in vv_rows], lname="LC2挠度变化", units="%", comments="LC2挠度", axis="Y")
        ws_vv.from_list(3, [x[3] for x in vv_rows], lname="基频变化", units="%", comments="一阶频率", axis="Y")
        gp1 = op.new_graph(lname="Fig3_2a_VV_Sensitivity")
        gl1 = gp1[0]
        p1 = gl1.add_plot(ws_vv, 1, 0, type="c")
        p2 = gl1.add_plot(ws_vv, 2, 0, type="c")
        p3 = gl1.add_plot(ws_vv, 3, 0, type="c")
        gl1.group()
        p1.color = "#B64342"; p2.color = "#0F4D92"; p3.color = "#2A8C82"
        gl1.axis("x").set_limits(0.4, 4.6, 1.0)
        gl1.axis("y").set_limits(-10.0, 10.0, 5.0)
        gl1.axis("x").title = "模型保真度对照工况"
        gl1.axis("y").title = "相对母型变化率 (%)"
        style_box(gl1, True)
        place_leg(gl1, 0.18, 0.85, 12)

        # Sheet 2: Wind x Dynamic -> Graph2
        ws_wd = wb.add_sheet("Fig3_4a_WindDyn")
        ws_wd.cols = 5
        ws_wd.from_list(0, winds, lname="计算风压", units="Pa", axis="X")
        ws_wd.from_list(1, wd_s100, lname="静载基准", units="MPa", comments="静载(1.00)", axis="Y")
        ws_wd.from_list(2, wd_s105, lname="轻动载", units="MPa", comments="轻动载(1.05/1.10)", axis="Y")
        ws_wd.from_list(3, wd_s110, lname="重动载", units="MPa", comments="重动载(1.10/1.15)", axis="Y")
        ws_wd.from_list(4, wd_uz, lname="横风侧摆UZ", units="mm", comments="侧摆UZ(右轴)", axis="Y")
        gp2 = op.new_graph(lname="Fig3_4a_WindDynamic", template="doubley")
        gl2l, gl2r = gp2[0], gp2[1]
        for ci, col, sym in [(1, "#0F4D92", 2), (2, "#2A8C82", 1), (3, "#B64342", 3)]:
            pl = gl2l.add_plot(ws_wd, ci, 0, type="y")
            pl.color = col; pl.symbol_kind = sym; pl.symbol_size = 9; pl.set_cmd("-w 1300")
        gl2l.axis("x").set_limits(110.0, 295.0, 50.0)
        gl2l.axis("y").set_limits(100.0, 160.0, 15.0)
        gl2l.axis("x").title = "横桥向计算风压 (Pa)"
        gl2l.axis("y").title = "工况II主梁应力 (MPa)"
        style_box(gl2l, False)
        puz = gl2r.add_plot(ws_wd, 4, 0, type="y")
        puz.color = "#555555"; puz.symbol_kind = 4; puz.symbol_size = 9; puz.set_cmd("-w 1200"); puz.set_cmd("-d 2")
        gl2r.axis("x").set_limits(110.0, 295.0, 50.0)
        gl2r.axis("y").set_limits(10.0, 38.0, 7.0)
        gl2r.axis("y").title = "横风侧摆位移 (mm)"
        gl2r.lt_exec("layer.y.thickness = 1.5; layer.y.minorTicks = 0; yr.fsize = 18; layer.y.label.pt = 15;")
        place_leg(gl2l, 0.25, 0.82, 12)

        # Sheet 3: Buckling + NLGEOM -> Graph3
        ws_nl = wb.add_sheet("Fig3_4b_NL_Buckle")
        ws_nl.cols = 4
        ws_nl.from_list(0, nl_lbls, lname="代表构型", axis="X")
        ws_nl.from_list(1, nl_blf, lname="最低正屈曲因子", comments="正屈曲因子(左轴)", axis="Y")
        ws_nl.from_list(2, nl_du, lname="挠度非线性差", units="%", comments="挠度偏差(右轴)", axis="Y")
        ws_nl.from_list(3, nl_ds, lname="应力非线性差", units="%", comments="应力偏差(右轴)", axis="Y")
        gp3 = op.new_graph(lname="Fig3_4b_BucklingNL", template="doubley")
        gl3l, gl3r = gp3[0], gp3[1]
        pb = gl3l.add_plot(ws_nl, 1, 0, type="c")
        pb.color = "#6B93B8"
        gl3l.axis("x").set_limits(0.4, 5.6, 1.0)
        gl3l.axis("y").set_limits(0.0, 36.0, 9.0)
        gl3l.axis("x").title = "代表结构构型"
        gl3l.axis("y").title = "最低正特征值屈曲因子"
        style_box(gl3l, False)
        pu = gl3r.add_plot(ws_nl, 2, 0, type="y")
        pu.color = "#B64342"; pu.symbol_kind = 2; pu.symbol_size = 9; pu.set_cmd("-w 1300")
        ps = gl3r.add_plot(ws_nl, 3, 0, type="y")
        ps.color = "#2A8C82"; ps.symbol_kind = 1; ps.symbol_size = 9; ps.set_cmd("-w 1200"); ps.set_cmd("-d 1")
        gl3r.axis("x").set_limits(0.4, 5.6, 1.0)
        gl3r.axis("y").set_limits(0.0, 1.6, 0.4)
        gl3r.axis("y").title = "大变形相对线性偏差 (%)"
        gl3r.lt_exec("layer.y.thickness = 1.5; layer.y.minorTicks = 0; yr.fsize = 18; layer.y.label.pt = 15;")
        place_leg(gl3l, 0.24, 0.84, 12)

        # Sheet 4: P16 Hatch Corner LC8 -> Graph4 (Stress) & Graph5 (Deflection)
        ws_p16 = wb.add_sheet("Fig3_8_P16_LC8")
        ws_p16.cols = 5
        ws_p16.from_list(0, p16_lbls, lname="走道板规格", axis="X")
        ws_p16.from_list(1, p16_so, lname="原构型应力", units="MPa", comments="原构型(无次梁)", axis="Y")
        ws_p16.from_list(2, p16_sr, lname="补强后应力", units="MPa", comments="补强(+50x50x4)", axis="Y")
        ws_p16.from_list(3, p16_wo, lname="原构型挠度", units="mm", comments="原构型(无次梁)", axis="Y")
        ws_p16.from_list(4, p16_wr, lname="补强后挠度", units="mm", comments="补强(+50x50x4)", axis="Y")
        gp4 = op.new_graph(lname="Fig3_8a_P16_Stress")
        gl4 = gp4[0]
        q1 = gl4.add_plot(ws_p16, 1, 0, type="c")
        q2 = gl4.add_plot(ws_p16, 2, 0, type="c")
        gl4.group()
        q1.color = "#C96A63"; q2.color = "#2A8C82"
        gl4.axis("x").set_limits(0.4, 4.6, 1.0)
        gl4.axis("y").set_limits(0.0, 580.0, 140.0)
        gl4.axis("x").title = "走道板材质与厚度"
        gl4.axis("y").title = "P16检修口角点峰值应力 (MPa)"
        style_box(gl4, True)
        place_leg(gl4, 0.72, 0.84, 12)

        gp5 = op.new_graph(lname="Fig3_8b_P16_Deflection")
        gl5 = gp5[0]
        q3 = gl5.add_plot(ws_p16, 3, 0, type="c")
        q4 = gl5.add_plot(ws_p16, 4, 0, type="c")
        gl5.group()
        q3.color = "#C96A63"; q4.color = "#2A8C82"
        gl5.axis("x").set_limits(0.4, 4.6, 1.0)
        gl5.axis("y").set_limits(0.2, 200.0)
        gl5.lt_exec("layer.y.type = 2;")
        gl5.axis("x").title = "走道板材质与厚度"
        gl5.axis("y").title = "P16角点相对挠度 (mm)"
        style_box(gl5, True)
        place_leg(gl5, 0.72, 0.84, 12)

        # Sheet 5: Modal & Fatigue -> Graph6 (Modal) & Graph7 (Fatigue)
        ws_mf = wb.add_sheet("Fig3_10_Modal")
        ws_mf.cols = 5
        ws_mf.from_list(0, list(range(1, 7)), lname="模态阶次", axis="X")
        for idx, (cid, lbl) in enumerate(nl_order[:4], 1):
            r = df[df["case_id"] == cid].iloc[0]
            ws_mf.from_list(idx, [round(float(r[f"f_mode{k}"]), 4) for k in range(1, 7)], lname=lbl, units="Hz", comments=lbl, axis="Y")
        gp6 = op.new_graph(lname="Fig3_10a_ModalAvoidance")
        gl6 = gp6[0]
        for ci, col, sym in [(1, "#0F4D92", 2), (2, "#2A8C82", 1), (3, "#D97706", 3), (4, "#B64342", 4)]:
            pm = gl6.add_plot(ws_mf, ci, 0, type="y")
            pm.color = col; pm.symbol_kind = sym; pm.symbol_size = 9; pm.set_cmd("-w 1300")
        gl6.axis("x").set_limits(0.7, 6.3, 1.0)
        gl6.axis("y").set_limits(0.0, 6.5, 1.0)
        gl6.axis("x").title = "结构模态阶次"
        gl6.axis("y").title = "预应力固有频率 (Hz)"
        style_box(gl6, True)
        place_leg(gl6, 0.22, 0.80, 12)

        ws_ft = wb.add_sheet("Fig3_10_Fatigue")
        ws_ft.cols = 4
        ws_ft.from_list(0, nl_lbls, lname="代表构型", axis="X")
        ws_ft.from_list(1, mf_k3, lname="K3安全系数", comments="K3(左轴)", axis="Y")
        ws_ft.from_list(2, mf_k4, lname="K4安全系数", comments="K4(左轴)", axis="Y")
        ws_ft.from_list(3, mf_hu, lname="IIW热点利用率", units="%", comments="热点利用率(右轴)", axis="Y")
        gp7 = op.new_graph(lname="Fig3_10b_FatigueSCF", template="doubley")
        gl7l, gl7r = gp7[0], gp7[1]
        pf1 = gl7l.add_plot(ws_ft, 1, 0, type="c")
        pf2 = gl7l.add_plot(ws_ft, 2, 0, type="c")
        gl7l.group()
        pf1.color = "#2B5B84"; pf2.color = "#A9C8E2"
        gl7l.axis("x").set_limits(0.4, 5.6, 1.0)
        gl7l.axis("y").set_limits(0.0, 4.5, 1.0)
        gl7l.axis("x").title = "代表结构构型"
        gl7l.axis("y").title = "循环疲劳安全系数"
        style_box(gl7l, False)
        pf3 = gl7r.add_plot(ws_ft, 3, 0, type="y")
        pf3.color = "#B64342"; pf3.symbol_kind = 4; pf3.symbol_size = 10; pf3.set_cmd("-w 1400")
        gl7r.axis("x").set_limits(0.4, 5.6, 1.0)
        gl7r.axis("y").set_limits(0.0, 110.0, 25.0)
        gl7r.axis("y").title = "焊趾热点疲劳利用率 (%)"
        gl7r.lt_exec("layer.y.thickness = 1.5; layer.y.minorTicks = 0; yr.fsize = 18; layer.y.label.pt = 15;")
        place_leg(gl7l, 0.72, 0.84, 12)

        if OPJU_OUT.exists():
            OPJU_OUT.unlink()
        ok = op.save(str(OPJU_OUT))
        print(f"SAVED OPJU -> {OPJU_OUT} (ok={ok}, size={OPJU_OUT.stat().st_size if OPJU_OUT.exists() else 0})")
        assert ok and OPJU_OUT.exists() and OPJU_OUT.stat().st_size > 10000
    finally:
        op.exit()


if __name__ == "__main__":
    main()
