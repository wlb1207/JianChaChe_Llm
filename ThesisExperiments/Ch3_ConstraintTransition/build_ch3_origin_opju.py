# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "originpro>=1.1",
#     "pandas>=2.2",
#     "numpy>=1.26",
#     "openpyxl>=3.1",
# ]
# ///
"""
Build clean, top-journal-style native Origin 2024 project (.opju) + structured Excel (.xlsx):
  - Full 4-sided closed box frames with inward ticks on all sides (Graph1..Graph3)
  - ZERO arrows, ZERO in-plot explanatory callouts, ZERO top clutter titles
  - Seamless 5x6 closed-box discrete regime tiles with pure numeric mass values (kg) only (Graph4..Graph5)
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
import openpyxl
import originpro as op
import pandas as pd

EXP_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ConstraintTransition")
SCRATCH_DIR = Path(r"C:\Users\12556\.gemini\antigravity\brain\26447361-6478-4558-96a6-bc230d4785b8\scratch\origin_previews")
B1_CSV = EXP_DIR / "deck_paired_results.csv"
B2_CSV = EXP_DIR / "feasibility_map_2d_results.csv"
OPJU_OUT = EXP_DIR / "Ch3_ConstraintTransition_Origin2024.opju"
XLSX_OUT = EXP_DIR / "Ch3_ConstraintTransition_OriginData.xlsx"

MAT_ORDER = ["Q355B", "5052-H32", "5083-H116", "3003"]
MAT_STYLE = {
    "Q355B": {"name": "Q355B", "color": "#0F4D92", "sym": 1, "dash": 0, "lw": 2.0},
    "5052-H32": {"name": "5052-H32", "color": "#2A8C82", "sym": 2, "dash": 0, "lw": 2.2},
    "5083-H116": {"name": "5083-H116", "color": "#8E44AD", "sym": 3, "dash": 1, "lw": 1.8},
    "3003": {"name": "3003", "color": "#555555", "sym": 5, "dash": 2, "lw": 1.8},
}

CHORD_ORDER = ["60x60x3.5", "60x60x4.0", "60x60x5.0", "70x70x4.0", "70x70x5.0", "70x80x5.0"]
CHORD_DISP = ["60×60×3.5", "60×60×4.0", "60×60×5.0", "70×70×4.0", "70×70×5.0", "70×80×5.0"]

REGIME_CODE = {
    "FEASIBLE": 1,
    "COMFORT_SOFT_ONLY": 2,
    "LOCAL_LC7_STRESS": 3,
    "GLOBAL_LC2_DEFL": 4,
    "DUAL_GLOBAL_AND_LOCAL": 5,
}
REGIME_TEXT_HEX = {
    1: "#1B4D24",
    2: "#6B4200",
    3: "#7E1F1D",
    4: "#0E3C6B",
    5: "#433463",
}


def export_structured_excel(b1: pd.DataFrame, b2: pd.DataFrame) -> None:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    def write_xy_sheet(title: str, x_col: str, x_lname: str, x_unit: str, y_col: str, y_lname: str, y_unit: str) -> None:
        ws = wb.create_sheet(title)
        lnames, units, comments = [], [], []
        cols_data: list[list] = []
        for mat in MAT_ORDER:
            sub = b1[b1["plate_mat"] == mat].sort_values("plate_t_mm")
            lnames.extend([x_lname, y_lname])
            units.extend([x_unit, y_unit])
            comments.extend([MAT_STYLE[mat]["name"], MAT_STYLE[mat]["name"]])
            cols_data.append(sub[x_col].tolist())
            cols_data.append(sub[y_col].tolist())
        ws.append(lnames)
        ws.append(units)
        ws.append(comments)
        max_len = max(len(c) for c in cols_data)
        for i in range(max_len):
            ws.append([c[i] if i < len(c) else None for c in cols_data])

    write_xy_sheet("B1_Mass_vs_t", "plate_t_mm", "走道板厚度 t", "mm", "mass_total_kg", "悬吊主体质量 M", "kg")
    write_xy_sheet("B1_LC7Stress_vs_t", "plate_t_mm", "走道板厚度 t", "mm", "eta_lc7_stress", "局部踩踏应力利用率 ησ", "-")
    write_xy_sheet("B1_Global_vs_Local", "lc2_defl_mm", "工况II悬臂挠度 uy", "mm", "lc7_wrel_max_mm", "35#板局部相对挠度 wrel", "mm")

    ws_b1 = wb.create_sheet("B1_Full20_Raw")
    b1_cols = [
        "case_id", "plate_mat", "plate_t_mm", "mass_total_kg", "mass_vehicle_kg",
        "lc2_stress_mpa", "lc2_defl_mm", "lc7_stress_max_mpa", "shell_allow_mpa",
        "eta_lc7_stress", "lc7_wrel_max_mm", "f1_hz", "governing_regime",
    ]
    ws_b1.append(b1_cols)
    for _, r in b1.iterrows():
        ws_b1.append([r[c] for c in b1_cols])

    for tag, mat, ts in [
        ("B2_Steel", "Q355B", [2.5, 3.0, 3.5, 4.0, 5.0]),
        ("B2_Al5052", "5052-H32", [4.0, 4.5, 5.0, 6.0, 7.0]),
    ]:
        sub = b2[b2["plate_mat"] == mat]
        lookup = {(r["chord_spec"], round(float(r["plate_t_mm"]), 2)): r for _, r in sub.iterrows()}
        for metric_tag, fn in [
            ("RegimeCode", lambda r: REGIME_CODE[r["governing_regime"]]),
            ("Mass_kg", lambda r: round(float(r["mass_total_kg"]), 2)),
            ("LC2Defl_mm", lambda r: round(float(r["lc2_defl_mm"]), 3)),
        ]:
            ws = wb.create_sheet(f"{tag}_{metric_tag}")
            ws.append(["主弦杆规格"] + [f"{t:.1f} mm" for t in ts])
            for cspec, cdisp in zip(CHORD_ORDER, CHORD_DISP):
                ws.append([cdisp] + [fn(lookup[(cspec, round(t, 2))]) for t in ts])

    ws_b2 = wb.create_sheet("B2_Full60_Raw")
    b2_cols = [
        "case_id", "chord_spec", "plate_mat", "plate_t_mm", "mass_total_kg",
        "lc2_stress_mpa", "lc2_defl_mm", "eta_lc7_stress", "lc7_wrel_max_mm",
        "f1_hz", "governing_regime",
    ]
    ws_b2.append(b2_cols)
    for _, r in b2.iterrows():
        ws_b2.append([r[c] for c in b2_cols])

    wb.save(XLSX_OUT)
    print(f"SAVED EXCEL -> {XLSX_OUT}", flush=True)


def populate_b1_sheet(
    wks: op.WSheet,
    b1: pd.DataFrame,
    x_col: str,
    x_lname: str,
    x_unit: str,
    y_col: str,
    y_lname: str,
    y_unit: str,
    ref_lines: list[tuple[str, list[float], list[float]]] | None = None,
) -> None:
    n_extra = len(ref_lines) if ref_lines else 0
    wks.cols = (len(MAT_ORDER) + n_extra) * 2
    for idx, mat in enumerate(MAT_ORDER):
        sub = b1[b1["plate_mat"] == mat].sort_values("plate_t_mm")
        wks.from_list(idx * 2, sub[x_col].tolist(), lname=x_lname, units=x_unit, comments=MAT_STYLE[mat]["name"], axis="X")
        wks.from_list(idx * 2 + 1, sub[y_col].tolist(), lname=y_lname, units=y_unit, comments=MAT_STYLE[mat]["name"], axis="Y")
    if ref_lines:
        for ridx, (rname, rx, ry) in enumerate(ref_lines):
            base_c = (len(MAT_ORDER) + ridx) * 2
            wks.from_list(base_c, rx, lname="RefX", comments=rname, axis="X")
            wks.from_list(base_c + 1, ry, lname="RefY", comments=rname, axis="Y")


def build_b1_graph(
    lname: str,
    wks: op.WSheet,
    x_title: str,
    y_title: str,
    x_lim: tuple[float, float, float],
    y_lim: tuple[float, float, float],
    ref_specs: list[tuple[int, str, int]] | None = None,
) -> op.GPage:
    """Strict top-journal closed-box 2D graph: 4-sided frame, inward ticks, ZERO callouts/arrows."""
    gp = op.new_graph(lname=lname)
    gl = gp[0]
    for idx, mat in enumerate(MAT_ORDER):
        st = MAT_STYLE[mat]
        pl = gl.add_plot(wks, coly=idx * 2 + 1, colx=idx * 2, type="y")
        pl.color = st["color"]
        pl.symbol_kind = st["sym"]
        pl.symbol_size = 9
        pl.symbol_interior = 0
        pl.set_cmd(f"-w {st['lw'] * 500:.0f}")
        if st["dash"] == 1:
            pl.set_cmd("-d 1")
        elif st["dash"] == 2:
            pl.set_cmd("-d 2")

    if ref_specs:
        for r_idx, r_color, r_dash in ref_specs:
            base_c = (len(MAT_ORDER) + r_idx) * 2
            rpl = gl.add_plot(wks, coly=base_c + 1, colx=base_c, type="l")
            rpl.color = r_color
            rpl.set_cmd("-w 750")
            rpl.set_cmd(f"-d {r_dash}")

    gl.axis("x").set_limits(x_lim[0], x_lim[1], x_lim[2])
    gl.axis("y").set_limits(y_lim[0], y_lim[1], y_lim[2])
    gl.axis("x").title = x_title
    gl.axis("y").title = y_title

    # Full 4-sided closed box + inward ticks (Note: in Origin LabTalk, majorTicks is tick COUNT, ticks=2 is inward!)
    gl.lt_exec(
        "layer.x.showAxes = 3; layer.y.showAxes = 3;"
        "layer.x.thickness = 1.5; layer.y.thickness = 1.5;"
        "layer.x.minorTicks = 0; layer.y.minorTicks = 0;"
        "xb.fsize = 20; yb.fsize = 20;"
        "layer.x.label.pt = 16; layer.y.label.pt = 16;"
        "legend -s; legend.fsize = 13; legend.box = 0;"
        "legend.x = layer.x.to - (layer.x.to - layer.x.from) * 0.22;"
        "legend.y = layer.y.to - (layer.y.to - layer.y.from) * 0.22;"
    )
    return gp


def build_b2_heatmap(
    lname: str,
    b2_sub: pd.DataFrame,
    plate_ts: list[float],
    ms_name: str,
    wb2: op.WBook,
    sheet_prefix: str,
) -> op.GPage:
    """Closed-box seamless 5x6 discrete regime matrix with pure numeric mass values (kg) ONLY."""
    lookup = {(r["chord_spec"], round(float(r["plate_t_mm"]), 2)): r for _, r in b2_sub.iterrows()}
    feas = b2_sub[b2_sub["governing_regime"] == "FEASIBLE"]
    opt_cid = feas.loc[feas["mass_total_kg"].idxmin(), "case_id"] if not feas.empty else None

    n_rows = len(CHORD_ORDER)
    n_cols = len(plate_ts)
    zmat = np.zeros((n_rows, n_cols), dtype=float)
    for ri, cspec in enumerate(CHORD_ORDER):
        for ci, tp in enumerate(plate_ts):
            zmat[ri, ci] = float(REGIME_CODE[lookup[(cspec, round(tp, 2))]["governing_regime"]])

    ms = op.new_sheet("m", lname=ms_name)
    ms.from_np(zmat)
    ms.xymap = (1, n_cols, 1, n_rows)

    regime_meta = [
        ("FEASIBLE", "完全可行域", "#D4EED6"),
        ("COMFORT_SOFT_ONLY", "局部脚感越界", "#F7E5C4"),
        ("LOCAL_LC7_STRESS", "局部强度越界", "#F5C6C2"),
        ("GLOBAL_LC2_DEFL", "全局挠度越界", "#C7DCF0"),
        ("DUAL_GLOBAL_AND_LOCAL", "全局与局部双越界", "#D7D2E5"),
    ]
    ws_sc = wb2.add_sheet(f"{sheet_prefix}_PlotData")
    ws_sc.cols = len(regime_meta) * 2
    for ridx, (rkey, rlabel, _) in enumerate(regime_meta):
        xs, ys = [], []
        for ri, cspec in enumerate(CHORD_ORDER):
            for ci, tp in enumerate(plate_ts):
                if lookup[(cspec, round(tp, 2))]["governing_regime"] == rkey:
                    xs.append(ci + 1.0)
                    ys.append(ri + 1.0)
        ws_sc.from_list(ridx * 2, xs, lname="ColIdx", comments=rlabel, axis="X")
        ws_sc.from_list(ridx * 2 + 1, ys, lname="RowIdx", comments=rlabel, axis="Y")

    gp = op.new_graph(lname=lname)
    gl = gp[0]
    gl.activate()

    # Exact 5:6 square aspect ratio (45% of 11 in = 4.95 in; 70% of 8.5 in = 5.95 in -> 71.3 pt/cell!)
    # symbol_size = 69 pt fills each 71.3 pt square seamlessly up to the closed 4-sided black frame!
    for ridx, (rkey, rlabel, rhex) in enumerate(regime_meta):
        pl = gl.add_plot(ws_sc, coly=ridx * 2 + 1, colx=ridx * 2, type="s")
        pl.color = rhex
        pl.symbol_kind = 1
        pl.symbol_interior = 0
        pl.symbol_size = 82

    gl.lt_exec("layer.unit = 1; layer.left = 25; layer.width = 45; layer.top = 12; layer.height = 70;")
    gl.axis("x").set_limits(0.5, n_cols + 0.5, 1.0)
    gl.axis("y").set_limits(0.5, n_rows + 0.5, 1.0)
    gl.lt_exec(
        "layer.x.showAxes = 3; layer.y.showAxes = 3;"
        "layer.x.thickness = 1.5; layer.y.thickness = 1.5;"
        "layer.x.minorTicks = 0; layer.y.minorTicks = 0;"
        "layer.x.label.showLabels = 0; layer.y.label.showLabels = 0;"
        "layer.x.label.color = color(255,255,255); layer.y.label.color = color(255,255,255);"
    )

    gl.axis("x").title = ""
    gl.axis("y").title = ""
    gl.lt_exec(
        "legend -s; legend.fsize = 12; legend.box = 1;"
        "legend.x = layer.x.to + 1.05; legend.y = (layer.y.from + layer.y.to) / 2;"
    )

    # Clean non-overlapping categorical axis ticks + dedicated X/Y titles well clear of box
    for ci, tp in enumerate(plate_ts):
        xl = gl.add_label(f"{tp:.1f}", ci + 1.0, 0.22)
        gl.lt_exec(f"{xl.name}.fsize = 14; {xl.name}.halign = 1;")
    xt = gl.add_label("走道板厚度 t / mm", 3.0, -0.25)
    gl.lt_exec(f"{xt.name}.fsize = 17; {xt.name}.halign = 1;")
    for ri, cdisp in enumerate(CHORD_DISP):
        yl = gl.add_label(cdisp, -0.22, ri + 1.0)
        gl.lt_exec(f"{yl.name}.fsize = 12; {yl.name}.halign = 1;")
    yt = gl.add_label("主弦杆规格 / mm", -1.02, 3.5)
    gl.lt_exec(f"{yt.name}.fsize = 17; {yt.name}.rotate = 90; {yt.name}.halign = 1; {yt.name}.valign = 1;")

    # Pure numeric mass values (kg) ONLY inside cells — ZERO Chinese words, ZERO prefixes
    for ri, cspec in enumerate(CHORD_ORDER):
        for ci, tp in enumerate(plate_ts):
            r = lookup[(cspec, round(tp, 2))]
            reg = r["governing_regime"]
            code = REGIME_CODE[reg]
            mass = int(round(r["mass_total_kg"]))
            is_opt = r["case_id"] == opt_cid
            lbl = gl.add_label(f"{mass}", ci + 1.0, ri + 1.0)
            lbl.color = REGIME_TEXT_HEX[code]
            bold_flag = 1 if (is_opt or reg == "FEASIBLE") else 0
            gl.lt_exec(f"{lbl.name}.fsize = 14; {lbl.name}.bold = {bold_flag}; {lbl.name}.halign = 1; {lbl.name}.valign = 1;")
    return gp


def main() -> None:
    b1 = pd.read_csv(B1_CSV, encoding="utf-8-sig")
    b2 = pd.read_csv(B2_CSV, encoding="utf-8-sig")
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    export_structured_excel(b1, b2)

    op.set_show(False)
    op.new()

    try:
        wb1 = op.find_book("w", "Book1")
        if wb1 is None:
            wb1 = op.new_book("w", lname="B1_DeckPaired_Data")
        else:
            wb1.lname = "B1_DeckPaired_Data"

        ws_mass = wb1[0]
        ws_mass.name = "Mass_vs_t"
        populate_b1_sheet(ws_mass, b1, "plate_t_mm", "走道板厚度 t", "mm", "mass_total_kg", "悬吊主体质量 M", "kg")

        ws_lc7 = wb1.add_sheet("LC7Stress_vs_t")
        populate_b1_sheet(
            ws_lc7,
            b1,
            "plate_t_mm",
            "走道板厚度 t",
            "mm",
            "eta_lc7_stress",
            "局部踩踏应力利用率 ησ",
            "-",
            ref_lines=[("规范限值", [2.0, 8.5], [1.0, 1.0])],
        )

        ws_gl = wb1.add_sheet("Global_vs_Local")
        populate_b1_sheet(
            ws_gl,
            b1,
            "lc2_defl_mm",
            "工况II悬臂挠度 uy",
            "mm",
            "lc7_wrel_max_mm",
            "35#板局部相对挠度 wrel",
            "mm",
            ref_lines=[
                ("规范限值", [14.1, 16.05], [10.0, 10.0]),
                ("母型基准", [15.199, 15.199], [0.0, 36.0]),
            ],
        )

        ws_b1_raw = wb1.add_sheet("B1_Full20_Raw")
        b1_keep = ["case_id", "plate_mat", "plate_t_mm", "mass_total_kg", "mass_vehicle_kg", "lc2_stress_mpa", "lc2_defl_mm", "lc7_stress_max_mpa", "shell_allow_mpa", "eta_lc7_stress", "lc7_wrel_max_mm", "f1_hz", "governing_regime"]
        ws_b1_raw.from_df(b1[b1_keep])

        # Fig 3-A Graphs (Strict closed box, inward ticks, ZERO in-plot text callouts/arrows)
        build_b1_graph("Fig3A_a_Mass", ws_mass, "走道板厚度 t / mm", "悬吊主体质量 M / kg", (2.0, 8.5, 1.0), (4700.0, 6300.0, 300.0))
        build_b1_graph("Fig3A_b_LC7Stress", ws_lc7, "走道板厚度 t / mm", "局部踩踏应力利用率 ησ", (2.0, 8.5, 1.0), (0.2, 2.4, 0.4), ref_specs=[(0, "#B64342", 1)])
        build_b1_graph("Fig3A_c_GlobalVsLocal", ws_gl, "工况II悬臂挠度 uy / mm", "35#板局部相对挠度 wrel / mm", (14.1, 16.05, 0.4), (0.0, 36.0, 6.0), ref_specs=[(0, "#B64342", 1), (1, "#0F4D92", 2)])

        # Workbook 2: B2_FeasibilityMap_Data
        wb2 = op.new_book("w", lname="B2_FeasibilityMap_Data")
        ws_b2_raw = wb2[0]
        ws_b2_raw.name = "B2_Full60_Raw"
        b2_keep = ["case_id", "chord_spec", "plate_mat", "plate_t_mm", "mass_total_kg", "mass_vehicle_kg", "lc2_stress_mpa", "lc2_defl_mm", "eta_lc7_stress", "lc7_wrel_max_mm", "f1_hz", "governing_regime"]
        ws_b2_raw.from_df(b2[b2_keep])

        for tag, mat, ts in [
            ("Steel", "Q355B", [2.5, 3.0, 3.5, 4.0, 5.0]),
            ("Al5052", "5052-H32", [4.0, 4.5, 5.0, 6.0, 7.0]),
        ]:
            sub = b2[b2["plate_mat"] == mat]
            lookup = {(r["chord_spec"], round(float(r["plate_t_mm"]), 2)): r for _, r in sub.iterrows()}
            ws_g = wb2.add_sheet(f"{tag}_RegimeGrid")
            ws_g.from_list(0, CHORD_DISP, lname="主弦杆规格")
            for ci, tp in enumerate(ts, 1):
                ws_g.from_list(ci, [REGIME_CODE[lookup[(cs, round(tp, 2))]["governing_regime"]] for cs in CHORD_ORDER], lname=f"{tp:.1f} mm")
            ws_m = wb2.add_sheet(f"{tag}_MassGrid")
            ws_m.from_list(0, CHORD_DISP, lname="主弦杆规格")
            for ci, tp in enumerate(ts, 1):
                ws_m.from_list(ci, [round(float(lookup[(cs, round(tp, 2))]["mass_total_kg"]), 2) for cs in CHORD_ORDER], lname=f"{tp:.1f} mm", units="kg")

        # Fig 3-B Heatmaps (Seamless closed-box 5x6 tiles, pure numeric mass only)
        build_b2_heatmap("Fig3B_a_Steel_Map", b2[b2["plate_mat"] == "Q355B"], [2.5, 3.0, 3.5, 4.0, 5.0], "Mat_B2_Steel_Regime", wb2, "Steel")
        build_b2_heatmap("Fig3B_b_Al5052_Map", b2[b2["plate_mat"] == "5052-H32"], [4.0, 4.5, 5.0, 6.0, 7.0], "Mat_B2_Al5052_Regime", wb2, "Al5052")

        if OPJU_OUT.exists():
            OPJU_OUT.unlink()
        ok = op.save(str(OPJU_OUT))
        print(f"SAVED OPJU -> {OPJU_OUT} (ok={ok}, size={OPJU_OUT.stat().st_size if OPJU_OUT.exists() else 0})", flush=True)
        for gp in op.pages("g"):
            out_p = SCRATCH_DIR / f"clean_{gp.name}.png"
            gp.save_fig(str(out_p), type="png", width=1600)
            print(f"GRAPH: {gp.name} ({gp.lname}) -> {out_p.name}", flush=True)
    finally:
        op.exit()


if __name__ == "__main__":
    main()
