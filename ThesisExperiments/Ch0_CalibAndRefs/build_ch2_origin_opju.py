# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "originpro>=1.1",
#     "numpy>=1.26",
#     "openpyxl>=3.1",
#     "pillow>=10.3",
# ]
# ///
"""
Build native editable Origin 2024 project (.opju) + structured Origin-ready Excel (.xlsx)
for all Chapter 2 quantitative figures:
  - Fig 2-4(a): Q355B rectangular hollow chord specific bending stiffness Sb(b,t) contour + iso-mass + buckling limit + practical domain + points
  - Fig 2-4(b): Dual-Y comparison of linear mass ml (bars) & Ix, Iy (lines) for 6 typical sections (Table 2-3)
  - Fig 2-5(a): Dual-Y multi-section Ix, Iy (grouped bars) & torsional constant J (log right axis) (Table 2-4 top)
  - Fig 2-5(b): Dual-Y axial stiffness Ix(s) for uniform/D1/D2 & normalized bending moment M(s)/Mmax (Table 2-4 bottom)
  - Extra 2-A & 2-B: Transverse bending moment envelope & overturning safety factor (from archived Ch2 CSVs)
All graphs follow strict mechanical engineering closed-box inward-tick style, zero arrows, zero clutter.
"""
from __future__ import annotations

import csv
import shutil
from pathlib import Path

import numpy as np
import openpyxl
import originpro as op
from PIL import Image

BUNDLE_ROOT = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总")
OUT_ORIGIN_DIR = BUNDLE_ROOT / "02_Origin可编辑工程与数据"
RAW_CSV_SRC = Path(r"C:\Users\12556\.gemini\antigravity\scratch\bridge_inspection_ch2\Origin源数据")
PLOT_SCRIPT_SRC = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\plot_ch2_figs_minimal.py")
PREVIEW_DIR = Path(r"C:\Users\12556\.gemini\antigravity\brain\b2852cb4-2e65-4e1b-9a34-a785a2319882\scratch\ch2_origin_previews")

OPJU_OUT = OUT_ORIGIN_DIR / "第2章_数据图表_Origin2024.opju"
XLSX_OUT = OUT_ORIGIN_DIR / "第2章_Origin源数据.xlsx"


def load_csv_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def compute_ch2_datasets() -> dict:
    b_vec = np.linspace(50.0, 100.0, 51)
    t_vec = np.linspace(2.0, 8.0, 61)
    B, T = np.meshgrid(b_vec, t_vec)
    A = B**2 - (B - 2.0 * T) ** 2
    ml = 7.85e-3 * A
    Ix = (B**4 - (B - 2.0 * T) ** 4) / 12.0
    Sb = (Ix / ml) * 1e-4

    b_iso = np.linspace(50.0, 100.0, 51)
    t_iso = (b_iso - np.sqrt(b_iso**2 - 1300.0)) / 2.0

    b_bk = np.linspace(69.0, 100.0, 32)
    t_bk = b_bk / 34.5

    box_b = [60.0, 90.0, 90.0, 60.0, 60.0]
    box_t = [3.0, 3.0, 8.0, 8.0, 3.0]

    t23_specs = ["70×70×5", "70×70×4", "80×80×4", "60×80×5", "80×80×5", "100×100×5"]
    t23_ml = [10.21, 8.29, 9.55, 10.21, 11.78, 14.92]
    t23_ix = [9.208, 7.695, 11.738, 11.308, 14.125, 28.658]
    t23_iy = [9.208, 7.695, 11.738, 7.108, 14.125, 28.658]
    t23_sb = [round(ix * 10.0 / m, 2) for ix, m in zip(t23_ix, t23_ml)]

    t24a_specs = ["70×70×5", "Φ89×5", "HN100×50", "[10"]
    t24a_ix = [9.208, 11.679, 18.700, 19.800]
    t24a_iy = [9.208, 11.679, 1.480, 2.560]
    t24a_j = [13.73, 23.36, 0.15, 0.24]

    s_pts = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 2.999, 3.001, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0]
    ix_60 = round((60.0**4 - 52.0**4) / 12.0 * 1e-5, 3)
    ix_base = [9.208 for _ in s_pts]
    ix_d1_hi = [14.125 if s <= 3.0 else ix_60 for s in s_pts]
    ix_d1_lt = [11.738 if s <= 3.0 else ix_60 for s in s_pts]
    ix_d2 = [round(((80.0 - 20.0 * s / 6.0) ** 4 - (72.0 - 20.0 * s / 6.0) ** 4) / 12.0 * 1e-5, 3) for s in s_pts]
    m_norm = [round(1.0 - 0.95 * (s / 6.0), 4) for s in s_pts]

    return {
        "b_vec": b_vec,
        "t_vec": t_vec,
        "Sb": Sb,
        "b_iso": b_iso,
        "t_iso": t_iso,
        "b_bk": b_bk,
        "t_bk": t_bk,
        "box_b": box_b,
        "box_t": box_t,
        "t23_specs": t23_specs,
        "t23_ml": t23_ml,
        "t23_ix": t23_ix,
        "t23_iy": t23_iy,
        "t23_sb": t23_sb,
        "t24a_specs": t24a_specs,
        "t24a_ix": t24a_ix,
        "t24a_iy": t24a_iy,
        "t24a_j": t24a_j,
        "s_pts": s_pts,
        "ix_base": ix_base,
        "ix_d1_hi": ix_d1_hi,
        "ix_d1_lt": ix_d1_lt,
        "ix_d2": ix_d2,
        "m_norm": m_norm,
    }


def export_excel(data: dict) -> None:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    ws = wb.create_sheet("Fig2_4a_Sb_Matrix")
    ws.append(["t\\b (mm)"] + [round(float(x), 1) for x in data["b_vec"]])
    for ti, tv in enumerate(data["t_vec"]):
        ws.append([round(float(tv), 2)] + [round(float(v), 3) for v in data["Sb"][ti, :]])

    ws = wb.create_sheet("Fig2_4a_Curves")
    ws.append(["外廓尺寸 b", "等质量壁厚 t", "屈曲外廓 b", "屈曲界限 t", "实用域 b", "实用域 t", "典型方案 b", "典型方案 t", "方案标签"])
    ws.append(["mm", "mm", "mm", "mm", "mm", "mm", "mm", "mm", "-"])
    ws.append(["ml=10.21", "ml=10.21", "屈曲界限", "屈曲界限", "实用域", "实用域", "典型方案", "典型方案", "表2-3代表点"])
    pts_b = [70.0, 80.0, 70.0, 80.0]
    pts_t = [5.0, 4.0, 4.0, 5.0]
    pts_lbl = ["70×70×5(母型)", "80×80×4(扩廓减薄)", "70×70×4(减薄)", "80×80×5(扩廓)"]
    n_max = max(len(data["b_iso"]), len(data["b_bk"]), len(data["box_b"]), len(pts_b))
    for i in range(n_max):
        ws.append([
            round(float(data["b_iso"][i]), 2) if i < len(data["b_iso"]) else None,
            round(float(data["t_iso"][i]), 3) if i < len(data["t_iso"]) else None,
            round(float(data["b_bk"][i]), 2) if i < len(data["b_bk"]) else None,
            round(float(data["t_bk"][i]), 3) if i < len(data["t_bk"]) else None,
            data["box_b"][i] if i < len(data["box_b"]) else None,
            data["box_t"][i] if i < len(data["box_t"]) else None,
            pts_b[i] if i < len(pts_b) else None,
            pts_t[i] if i < len(pts_t) else None,
            pts_lbl[i] if i < len(pts_lbl) else None,
        ])

    ws = wb.create_sheet("Fig2_4b_Table2_3")
    ws.append(["截面规格", "理论线质量 ml", "主轴惯性矩 Ix", "次轴惯性矩 Iy", "比抗弯刚度 Sb"])
    ws.append(["mm", "kg/m", "10^5 mm^4", "10^5 mm^4", "10^4 mm^4·m/kg"])
    ws.append(["表2-3", "左轴柱状", "右轴实线", "右轴虚线", "Ix/ml"])
    for i in range(len(data["t23_specs"])):
        ws.append([data["t23_specs"][i], data["t23_ml"][i], data["t23_ix"][i], data["t23_iy"][i], data["t23_sb"][i]])

    ws = wb.create_sheet("Fig2_5a_MultiSec")
    ws.append(["型材规格", "强轴惯性矩 Ix", "弱轴惯性矩 Iy", "自由扭转常数 J"])
    ws.append(["mm", "10^5 mm^4", "10^5 mm^4", "10^5 mm^4"])
    ws.append(["表2-4上半栏", "左轴深蓝柱", "左轴浅蓝柱", "右轴对数折线"])
    for i in range(len(data["t24a_specs"])):
        ws.append([data["t24a_specs"][i], data["t24a_ix"][i], data["t24a_iy"][i], data["t24a_j"][i]])

    ws = wb.create_sheet("Fig2_5b_AxialMatch")
    ws.append(["沿轴向距离 s", "D1 80×80×5→60×60×4", "D1 80×80×4→60×60×4", "D2 连续放样 80→60×4", "基准 70×70×5", "归一化弯矩 M(s)/Mmax"])
    ws.append(["m", "10^5 mm^4", "10^5 mm^4", "10^5 mm^4", "10^5 mm^4", "-"])
    ws.append(["轴向坐标", "左轴红实线", "左轴青虚线", "左轴蓝点线", "左轴黑虚线", "右轴灰点划线"])
    for i in range(len(data["s_pts"])):
        ws.append([
            data["s_pts"][i],
            data["ix_d1_hi"][i],
            data["ix_d1_lt"][i],
            data["ix_d2"][i],
            data["ix_base"][i],
            data["m_norm"][i],
        ])

    for sheet_name, fname in [
        ("Extra_MomentEnv", "图2-7a_典型工况横桥向弯矩包络数据.csv"),
        ("Extra_Overturn", "图2-7b_单侧偏载双门架支反力与抗倾覆系数数据.csv"),
        ("Extra_TaperMass", "图2-11b_变截面斜弦减重率与几何可行窗口数据_t4mm.csv"),
    ]:
        p = RAW_CSV_SRC / fname
        if p.exists():
            hdr, rows = load_csv_rows(p)
            ws = wb.create_sheet(sheet_name)
            ws.append(hdr)
            for r in rows:
                out_r = []
                for v in r:
                    try:
                        out_r.append(float(v))
                    except ValueError:
                        out_r.append(v)
                ws.append(out_r)

    wb.save(XLSX_OUT)
    print(f"SAVED EXCEL -> {XLSX_OUT}")


def style_closed_box(gl: op.GLayer, show_right_ticks: bool = True) -> None:
    y_axes = 3 if show_right_ticks else 1
    gl.lt_exec(
        f"layer.x.showAxes = 3; layer.y.showAxes = {y_axes};"
        "layer.x.thickness = 1.5; layer.y.thickness = 1.5;"
        "layer.x.minorTicks = 0; layer.y.minorTicks = 0;"
        "xb.fsize = 18; yb.fsize = 18; xb.border = 0; yb.border = 0;"
        "layer.x.label.pt = 15; layer.y.label.pt = 15;"
    )


def place_legend_in_layer(gl: op.GLayer, x_frac: float, y_frac: float, fsize: int = 12, box: int = 1) -> None:
    gl.activate()
    gl.lt_exec(
        f"legend -s; legend.fsize = {fsize}; legend.box = {box};"
        f"legend.x = layer.x.from + (layer.x.to - layer.x.from) * {x_frac:.3f};"
        f"legend.y = layer.y.from + (layer.y.to - layer.y.from) * {y_frac:.3f};"
    )


def build_origin_project(data: dict) -> None:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    for old_p in PREVIEW_DIR.glob("origin_*.png"):
        old_p.unlink()

    op.set_show(False)
    op.new()
    try:
        # ==================== 1. Book_Fig2_4 & Matrix ====================
        wb4 = op.find_book("w", "Book1")
        if wb4 is None:
            wb4 = op.new_book("w", lname="Book_Fig2_4_SectionStiffness")
        else:
            wb4.lname = "Book_Fig2_4_SectionStiffness"

        ms4 = op.new_sheet("m", lname="Mat_Fig2_4a_Sb")
        ms4.from_np(data["Sb"])
        ms4.xymap = (50.0, 100.0, 2.0, 8.0)

        ws4a = wb4[0]
        ws4a.name = "Fig2_4a_Overlays"
        ws4a.cols = 14
        ws4a.from_list(0, data["b_iso"].tolist(), lname="外廓尺寸 b", units="mm", comments="等质量线", axis="X")
        ws4a.from_list(1, data["t_iso"].tolist(), lname="壁厚 t", units="mm", comments="等质量线 ml=10.21", axis="Y")
        ws4a.from_list(2, data["b_bk"].tolist(), lname="外廓尺寸 b", units="mm", comments="屈曲界限", axis="X")
        ws4a.from_list(3, data["t_bk"].tolist(), lname="壁厚 t", units="mm", comments="局部屈曲界限", axis="Y")
        ws4a.from_list(4, data["box_b"], lname="实用域 b", units="mm", comments="实用域", axis="X")
        ws4a.from_list(5, data["box_t"], lname="实用域 t", units="mm", comments="实用可行域", axis="Y")
        for idx, (lbl, bx, ty) in enumerate([
            ("70×70×5", [70.0], [5.0]),
            ("80×80×4", [80.0], [4.0]),
            ("70×70×4", [70.0], [4.0]),
            ("80×80×5", [80.0], [5.0]),
        ]):
            c = 6 + idx * 2
            ws4a.from_list(c, bx, lname="b", units="mm", comments=lbl, axis="X")
            ws4a.from_list(c + 1, ty, lname="t", units="mm", comments=lbl, axis="Y")

        # Graph 1: Fig 2-4(a) Contour + Overlays
        gp4a = op.new_graph(lname="Fig2_4a_SbContour", template="contour")
        gl4a = gp4a[0]
        pl_cf = gl4a.add_plot(ms4, colz=0, type="contour")
        gl4a.rescale()
        pl_cf.zlevels = {"minors": 1, "levels": [4, 6, 8, 10, 12, 14, 16, 18, 20]}
        pl_cf.colormap = "Viridis.pal"
        pl_iso = gl4a.add_plot(ws4a, coly=1, colx=0, type="l")
        pl_iso.color = "#B64342"
        pl_iso.set_cmd("-w 1400")
        pl_iso.set_cmd("-d 1")
        pl_bk = gl4a.add_plot(ws4a, coly=3, colx=2, type="l")
        pl_bk.color = "#7F1D1D"
        pl_bk.set_cmd("-w 1300")
        pl_box = gl4a.add_plot(ws4a, coly=5, colx=4, type="l")
        pl_box.color = "#111111"
        pl_box.set_cmd("-w 1200")
        pl_box.set_cmd("-d 2")
        for idx, (col, sym, interior) in enumerate([
            ("#B64342", 20, 0),
            ("#2A8C82", 2, 0),
            ("#0F4D92", 1, 1),
            ("#7C3AED", 3, 1),
        ]):
            c = 6 + idx * 2
            ps = gl4a.add_plot(ws4a, coly=c + 1, colx=c, type="s")
            ps.color = col
            ps.symbol_kind = sym
            ps.symbol_interior = interior
            ps.symbol_size = 12
        gl4a.axis("x").set_limits(50.0, 100.0, 10.0)
        gl4a.axis("y").set_limits(2.0, 8.0, 1.0)
        gl4a.axis("x").title = "外廓尺寸 b (b=h) (mm)"
        gl4a.axis("y").title = "壁厚 t (mm)"
        style_closed_box(gl4a, show_right_ticks=True)
        gl4a.lt_exec('colorscale.title.text$ = "Sb (10\\+(4) mm\\+(4)·m·kg\\+(-1))";')
        place_legend_in_layer(gl4a, 0.19, 0.80, fsize=11, box=1)

        # Worksheet for Fig 2-4(b) Table 2-3
        ws4b = wb4.add_sheet("Fig2_4b_Table2_3")
        ws4b.cols = 6
        ws4b.from_list(0, list(range(1, 7)), lname="方案序号", axis="X")
        ws4b.from_list(1, data["t23_specs"], lname="截面规格", comments="表2-3")
        ws4b.from_list(2, data["t23_ml"], lname="理论线质量 ml", units="kg/m", comments="ml (左轴)", axis="Y")
        ws4b.from_list(3, data["t23_ix"], lname="主轴惯性矩 Ix", units="10^5 mm^4", comments="Ix (右轴)", axis="Y")
        ws4b.from_list(4, data["t23_iy"], lname="次轴惯性矩 Iy", units="10^5 mm^4", comments="Iy (右轴)", axis="Y")
        ws4b.from_list(5, data["t23_sb"], lname="比抗弯刚度 Sb", units="10^4 mm^4·m/kg", comments="Ix/ml", axis="Y")

        # Graph 2: Fig 2-4(b) Dual-Y Column + Lines
        gp4b = op.new_graph(lname="Fig2_4b_SectionComp", template="doubley")
        gl4b_l, gl4b_r = gp4b[0], gp4b[1]
        p_ml = gl4b_l.add_plot(ws4b, coly=2, colx=1, type="c")
        p_ml.color = "#6B93B8"
        gl4b_l.axis("x").set_limits(0.4, 6.6, 1.0)
        gl4b_l.axis("y").set_limits(0.0, 20.0, 4.0)
        gl4b_l.axis("x").title = "主弦杆截面规格 b×h×t (mm)"
        gl4b_l.axis("y").title = "理论线质量 m\\-(l) (kg·m\\+(-1))"
        style_closed_box(gl4b_l, show_right_ticks=False)
        gl4b_l.lt_exec("layer.x.label.rotate = 15;")

        p_ix = gl4b_r.add_plot(ws4b, coly=3, colx=1, type="y")
        p_ix.color = "#B64342"
        p_ix.symbol_kind = 2
        p_ix.symbol_size = 9
        p_ix.set_cmd("-w 1400")
        p_iy = gl4b_r.add_plot(ws4b, coly=4, colx=1, type="y")
        p_iy.color = "#2A8C82"
        p_iy.symbol_kind = 1
        p_iy.symbol_interior = 1
        p_iy.symbol_size = 11
        p_iy.set_cmd("-w 1200")
        p_iy.set_cmd("-d 1")
        gl4b_r.axis("x").set_limits(0.4, 6.6, 1.0)
        gl4b_r.axis("y").set_limits(0.0, 34.0, 8.0)
        gl4b_r.axis("y").title = "截面惯性矩 I\\-(x), I\\-(y) (10\\+(5) mm\\+(4))"
        gl4b_r.lt_exec("layer.y.thickness = 1.5; layer.y.minorTicks = 0; yr.fsize = 18; layer.y.label.pt = 15;")
        place_legend_in_layer(gl4b_l, 0.20, 0.84, fsize=13, box=1)

        # ==================== 2. Book_Fig2_5 ====================
        wb5 = op.new_book("w", lname="Book_Fig2_5_MultiSectionTaper")
        ws5a = wb5[0]
        ws5a.name = "Fig2_5a_MultiSec"
        ws5a.cols = 4
        ws5a.from_list(0, data["t24a_specs"], lname="工程型材规格", comments="表2-4", axis="X")
        ws5a.from_list(1, data["t24a_ix"], lname="强轴惯性矩 Ix", units="10^5 mm^4", comments="Ix (左轴)", axis="Y")
        ws5a.from_list(2, data["t24a_iy"], lname="弱轴惯性矩 Iy", units="10^5 mm^4", comments="Iy (左轴)", axis="Y")
        ws5a.from_list(3, data["t24a_j"], lname="自由扭转常数 J", units="10^5 mm^4", comments="J (右轴)", axis="Y")

        # Graph 3: Fig 2-5(a) Dual-Y Grouped Bars + Log-Y J
        gp5a = op.new_graph(lname="Fig2_5a_MultiSection", template="doubley")
        gl5a_l, gl5a_r = gp5a[0], gp5a[1]
        p5_ix = gl5a_l.add_plot(ws5a, coly=1, colx=0, type="c")
        p5_iy = gl5a_l.add_plot(ws5a, coly=2, colx=0, type="c")
        gl5a_l.group()
        # Set distinct academic navy/light-blue colors on grouped bar plots via LabTalk
        gl5a_l.lt_exec("set %C -c color(43,91,132);")
        p5_ix.color = "#2B5B84"
        p5_iy.color = "#89B6DC"
        gl5a_l.axis("x").set_limits(0.4, 4.6, 1.0)
        gl5a_l.axis("y").set_limits(0.0, 28.0, 7.0)
        gl5a_l.axis("x").title = "工程型材规格 (mm)"
        gl5a_l.axis("y").title = "截面惯性矩 I\\-(x), I\\-(y) (10\\+(5) mm\\+(4))"
        style_closed_box(gl5a_l, show_right_ticks=False)

        p5_j = gl5a_r.add_plot(ws5a, coly=3, colx=0, type="y")
        p5_j.color = "#B64342"
        p5_j.symbol_kind = 4
        p5_j.symbol_size = 10
        p5_j.set_cmd("-w 1400")
        gl5a_r.axis("x").set_limits(0.4, 4.6, 1.0)
        gl5a_r.axis("y").set_limits(0.05, 300.0)
        gl5a_r.lt_exec("layer.y.type = 2; layer.y.thickness = 1.5; yr.fsize = 18; layer.y.label.pt = 15;")
        gl5a_r.axis("y").title = "自由扭转常数 J (10\\+(5) mm\\+(4))"
        place_legend_in_layer(gl5a_l, 0.22, 0.85, fsize=13, box=1)

        # Worksheet for Fig 2-5(b) Axial Taper
        ws5b = wb5.add_sheet("Fig2_5b_AxialMatch")
        ws5b.cols = 6
        ws5b.from_list(0, data["s_pts"], lname="沿轴向距离 s", units="m", axis="X")
        ws5b.from_list(1, data["ix_d1_hi"], lname="D1 80×80×5→60×60×4", units="10^5 mm^4", comments="D1 80×80×5→60×60×4", axis="Y")
        ws5b.from_list(2, data["ix_d1_lt"], lname="D1 80×80×4→60×60×4", units="10^5 mm^4", comments="D1 80×80×4→60×60×4", axis="Y")
        ws5b.from_list(3, data["ix_d2"], lname="D2 80×80×4→60×60×4", units="10^5 mm^4", comments="D2 80×80×4→60×60×4", axis="Y")
        ws5b.from_list(4, data["ix_base"], lname="基准 70×70×5", units="10^5 mm^4", comments="基准 70×70×5", axis="Y")
        ws5b.from_list(5, data["m_norm"], lname="归一化弯矩", units="-", comments="归一化弯矩 (右轴)", axis="Y")

        # Graph 4: Fig 2-5(b) Dual-Y Axial Stiffness vs Bending Moment
        gp5b = op.new_graph(lname="Fig2_5b_AxialMatch", template="doubley")
        gl5b_l, gl5b_r = gp5b[0], gp5b[1]
        for col_i, color, dash, w in [
            (1, "#B64342", 0, 1500),
            (2, "#2A8C82", 1, 1400),
            (3, "#0F4D92", 2, 1450),
            (4, "#222222", 1, 1100),
        ]:
            pl = gl5b_l.add_plot(ws5b, coly=col_i, colx=0, type="l")
            pl.color = color
            pl.set_cmd(f"-w {w}")
            if dash:
                pl.set_cmd(f"-d {dash}")
        gl5b_l.axis("x").set_limits(0.0, 6.0, 1.0)
        gl5b_l.axis("y").set_limits(0.0, 21.0, 4.0)
        gl5b_l.axis("x").title = "沿轴向距离 s (m)"
        gl5b_l.axis("y").title = "主轴惯性矩 I\\-(x)(s) (10\\+(5) mm\\+(4))"
        style_closed_box(gl5b_l, show_right_ticks=False)

        pm = gl5b_r.add_plot(ws5b, coly=5, colx=0, type="l")
        pm.color = "#666666"
        pm.set_cmd("-w 1200")
        pm.set_cmd("-d 3")
        gl5b_r.axis("x").set_limits(0.0, 6.0, 1.0)
        gl5b_r.axis("y").set_limits(0.0, 1.35, 0.3)
        gl5b_r.axis("y").title = "归一化弯矩 M(s)/M\\-(max)"
        gl5b_r.lt_exec("layer.y.thickness = 1.5; layer.y.minorTicks = 0; yr.fsize = 18; layer.y.label.pt = 15;")
        place_legend_in_layer(gl5b_l, 0.72, 0.78, fsize=11, box=1)

        # ==================== 3. Book_Extra (Archived Ch2 Moment & Overturning) ====================
        p_m = RAW_CSV_SRC / "图2-7a_典型工况横桥向弯矩包络数据.csv"
        p_q = RAW_CSV_SRC / "图2-7b_单侧偏载双门架支反力与抗倾覆系数数据.csv"
        if p_m.exists() and p_q.exists():
            wbx = op.new_book("w", lname="Book_Extra_MomentOverturn")
            _, rows_m = load_csv_rows(p_m)
            ws_m = wbx[0]
            ws_m.name = "Extra_MomentEnv"
            ws_m.cols = 4
            ws_m.from_list(0, [float(r[0]) for r in rows_m], lname="横桥向坐标 z", units="m", axis="X")
            ws_m.from_list(1, [float(r[1]) for r in rows_m], lname="自重空载", units="kN·m", comments="自重空载", axis="Y")
            ws_m.from_list(2, [float(r[2]) for r in rows_m], lname="对称满载", units="kN·m", comments="对称满载", axis="Y")
            ws_m.from_list(3, [float(r[3]) for r in rows_m], lname="单侧偏载", units="kN·m", comments="单侧偏载", axis="Y")

            gp_m = op.new_graph(lname="Extra_MomentEnvelope")
            glm = gp_m[0]
            for ci, col, dash in [(1, "#64748B", 1), (2, "#0F4D92", 0), (3, "#B64342", 0)]:
                pl = glm.add_plot(ws_m, coly=ci, colx=0, type="l")
                pl.color = col
                pl.set_cmd("-w 1400")
                if dash:
                    pl.set_cmd(f"-d {dash}")
            glm.rescale()
            glm.axis("x").set_limits(-9.5, 9.5, 2.0)
            glm.axis("x").title = "横桥向坐标 z (m)"
            glm.axis("y").title = "截面弯矩 M(z) (kN·m)"
            style_closed_box(glm, show_right_ticks=True)
            place_legend_in_layer(glm, 0.20, 0.22, fsize=12, box=1)

            _, rows_q = load_csv_rows(p_q)
            ws_q = wbx.add_sheet("Extra_Overturn")
            ws_q.cols = 4
            ws_q.from_list(0, [float(r[0]) for r in rows_q], lname="右端集中活载 m1", units="kg", axis="X")
            ws_q.from_list(1, [float(r[1]) for r in rows_q], lname="非加载侧支反力 RA", units="kN", comments="RA (左轴)", axis="Y")
            ws_q.from_list(2, [float(r[2]) for r in rows_q], lname="加载侧支反力 RB", units="kN", comments="RB (左轴)", axis="Y")
            ws_q.from_list(3, [float(r[3]) for r in rows_q], lname="抗倾覆系数 Kq", units="-", comments="Kq (右轴)", axis="Y")

            gp_q = op.new_graph(lname="Extra_Overturning", template="doubley")
            glq_l, glq_r = gp_q[0], gp_q[1]
            p_ra = glq_l.add_plot(ws_q, coly=1, colx=0, type="y")
            p_ra.color = "#0F4D92"
            p_ra.symbol_kind = 1
            p_ra.set_cmd("-w 1300")
            p_rb = glq_l.add_plot(ws_q, coly=2, colx=0, type="y")
            p_rb.color = "#2A8C82"
            p_rb.symbol_kind = 2
            p_rb.set_cmd("-w 1300")
            glq_l.rescale()
            glq_l.axis("x").title = "端部集中活载 m\\-(1) (kg)"
            glq_l.axis("y").title = "双门架支反力 R\\-(A), R\\-(B) (kN)"
            style_closed_box(glq_l, show_right_ticks=False)

            p_kq = glq_r.add_plot(ws_q, coly=3, colx=0, type="y")
            p_kq.color = "#B64342"
            p_kq.symbol_kind = 3
            p_kq.set_cmd("-w 1400")
            glq_r.rescale()
            glq_r.axis("y").title = "抗倾覆安全系数 K\\-(q)"
            glq_r.lt_exec("layer.y.thickness = 1.5; layer.y.minorTicks = 0; yr.fsize = 18; layer.y.label.pt = 15;")
            place_legend_in_layer(glq_l, 0.24, 0.84, fsize=12, box=1)

        if OPJU_OUT.exists():
            OPJU_OUT.unlink()
        ok = op.save(str(OPJU_OUT))
        print(f"SAVED OPJU -> {OPJU_OUT} (ok={ok}, size={OPJU_OUT.stat().st_size if OPJU_OUT.exists() else 0})")
        assert ok and OPJU_OUT.exists() and OPJU_OUT.stat().st_size > 10000, "Origin .opju save failed!"

        previews = []
        for gp in op.pages("g"):
            out_png = PREVIEW_DIR / f"origin_{gp.name}_{gp.lname}.png"
            gp.save_fig(str(out_png), type="png", width=1600)
            previews.append(out_png)
            print(f"PREVIEW -> {out_png.name}")

        # Build 2x3 visual QA montage
        w, h = 800, 620
        sheet = Image.new("RGB", (w * 3, h * 2), (255, 255, 255))
        for i, p in enumerate(previews[:6]):
            im = Image.open(p).convert("RGB")
            im.thumbnail((w - 16, h - 16))
            r, c = divmod(i, 3)
            sheet.paste(im, (c * w + (w - im.width) // 2, r * h + (h - im.height) // 2))
        montage = PREVIEW_DIR / "montage_6graphs_v2.png"
        sheet.save(montage)
        print(f"SAVED MONTAGE -> {montage}")
    finally:
        op.exit()


def main() -> None:
    OUT_ORIGIN_DIR.mkdir(parents=True, exist_ok=True)
    csv_dest = OUT_ORIGIN_DIR / "原始CSV数据"
    csv_dest.mkdir(parents=True, exist_ok=True)
    if RAW_CSV_SRC.exists():
        for f in RAW_CSV_SRC.glob("*.csv"):
            shutil.copy2(f, csv_dest / f.name)
    if PLOT_SCRIPT_SRC.exists():
        shutil.copy2(PLOT_SCRIPT_SRC, OUT_ORIGIN_DIR / PLOT_SCRIPT_SRC.name)

    data = compute_ch2_datasets()
    export_excel(data)
    build_origin_project(data)


if __name__ == "__main__":
    main()
