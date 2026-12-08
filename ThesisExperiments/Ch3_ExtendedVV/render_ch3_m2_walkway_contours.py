# -*- coding: utf-8 -*-
r"""
Render 100% M2-exact, high-resolution (1600px) ANSYS 18.0 3D contour & mesh plots
explicitly showcasing ALL 29 SHELL181 walkway/stair deck plates:
  - Run 1 (M2_BASE_PLOTS): Full 3D BEAM188 + 29 SHELL181 arch + P35/P17/P16 zooms
                           + LC2 USUM & SEQV (with plates) + LC7 3.5 kN stepping bowls
                           + Modes 1-3 (with 29 plates) + LC1 cyclic fatigue contour
  - Run 2 (M2_P16_ORIG):   P16 hatch-cutout corner LC8 (3.5 kN) unreinforced (302.24 MPa / 31.03 mm)
  - Run 3 (M2_P16_REINF):  P16 hatch-cutout corner LC8 (3.5 kN) +50x50x4 sub-beam (68.74 MPa / 0.56 mm)

Never modifies locked template jc_gd_ng_5domain_verified.inp; scratch stays on E:\ANSYS_APDL_Workspace.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import os
import shutil
import subprocess
import time
from pathlib import Path

from run_ch3_extended_vv import (
    ANSYS_EXE,
    EXPECTED_SHA256,
    HEAVY_EXTS,
    TEMPLATE_PATH,
    TMP_ROOT,
    ExtCase,
    make_case_apdl,
)


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest().upper()

PLOT_RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\ch3_m2_walkway_plots")
OUT_RAW_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV\m2_walkway_contours")

PNG_HEADER = """
/GRAPHICS,POWER
/TYPE,1,3
/SHADE,1,1
/GLINE,1,0
/DEVICE,VECTOR,OFF
/RGB,INDEX,100,100,100,0
/RGB,INDEX,80,80,80,13
/RGB,INDEX,60,60,60,14
/RGB,INDEX,0,0,0,15
/SHOW,PNG,,0
PNGR,COMP,1,-1
PNGR,ORIENT,HORIZ
PNGR,COLOR,2
PNGR,TMOD,1
/GFILE,1600
/PLOPTS,INFO,1
/PLOPTS,LEG1,1
/PLOPTS,LEG2,0
/PLOPTS,LEG3,1
/PLOPTS,FRAME,0
/PLOPTS,DATE,0
/TRIAD,LBOT
"""

STATIC_PLOTS_BASE = f"""
! === [M2-PLOT-STATIC] HIGH-RES BEAM188 + 29 SHELL181 WALKWAY & LC2/LC7 PLOTS ===
/POST1
ALLSEL,ALL
{PNG_HEADER}

! 000: Full 3D Vehicle Hybrid Architecture (Cyan BEAM188 + Red 29 SHELL181 Plates)
/ESHAPE,1.4
/PNUM,TYPE,1
/NUM,1
/DSCALE,1,OFF
/VIEW,1,1.0,0.48,1.25
/VUP,1,Y
ESEL,S,TYPE,,1
ESEL,A,TYPE,,3
NSLE,S
/AUTO,1
/TITLE,BEAM188 Spatial Truss + 29 Explicit SHELL181 Walkway & Stair Deck Plates
EPLOT

! 001: Close-Up Zoom of Mid Horizontal Walkway (P35) + Inclined Stair Treads (P17) + P18
/ESHAPE,1.0
/VIEW,1,0.72,0.72,1.25
/VUP,1,Y
ESEL,S,TYPE,,1
ESEL,A,TYPE,,3
ESEL,R,CENT,X,-2600.0,3200.0
ESEL,R,CENT,Y,0.0,3200.0
NSLE,S
/AUTO,1
/TITLE,Close-Up: Mid Walkway (P35) & 32-deg L-Folded Stair Treads (P17)
EPLOT

! 002: Close-Up Zoom of Left End-Tower Top Platform (P16) with 630x620mm Hatch Cutout
/ESHAPE,1.0
/VIEW,1,0.55,0.88,1.05
/VUP,1,Y
ESEL,S,TYPE,,1
ESEL,A,TYPE,,3
ESEL,R,CENT,X,-6300.0,-4850.0
ESEL,R,CENT,Y,6450.0,7250.0
NSLE,S
/AUTO,1
/TITLE,Close-Up: End-Tower Platform (P16) with 630x620mm Hatch Cutout
EPLOT

/PNUM,TYPE,0
/NUM,0

! 003: LC2 Full-Vehicle 3D Displacement USUM (BEAM188 + 29 SHELL181 Plates)
SET,2
/ESHAPE,1.5
/GLINE,1,-1
/DSCALE,1,AUTO
/VIEW,1,1.0,0.50,1.25
/VUP,1,Y
ESEL,S,TYPE,,1
ESEL,A,TYPE,,3
NSLE,S
/AUTO,1
/TITLE,LC2 Full-Vehicle 3D Total Displacement USUM (mm) - Beam + 29 Plates
PLNSOL,U,SUM,0

! 004: LC2 Primary Truss + 29 Walkway Plates Von Mises Stress SEQV (MPa)
SET,2
SHELL,BOT
/ESHAPE,1.5
/GLINE,1,-1
/DSCALE,1,OFF
/VIEW,1,1.0,0.50,1.25
/VUP,1,Y
CMSEL,S,DOM_G1_UPPER
CMSEL,A,DOM_G2_LOWER
CMSEL,A,DOM_G2_COL70
CMSEL,A,DOM_G3_WEB50
CMSEL,A,DOM_G3_FIXED
CMSEL,A,DOM_G4_TOWER50
ESEL,A,TYPE,,3
NSLE,S
/AUTO,1
/TITLE,LC2 Primary Truss + 29 Walkway Plates Von Mises Stress SEQV (MPa)
PLNSOL,S,EQV,0

! 005: LC7 3.5 kN Stepping Load - All 29 Explicit SHELL181 Walkway & Stair Plates SEQV
SET,7
SHELL,BOT
/ESHAPE,1.0
/GLINE,1,0
/DSCALE,1,AUTO
/VIEW,1,0.65,0.82,1.15
/VUP,1,Y
CMSEL,S,EL_DK_P35
CMSEL,A,EL_DK_P17
CMSEL,A,EL_DK_P18
CMSEL,A,EL_DK_P11
NSLE,S
/AUTO,1
/TITLE,LC7 3.5 kN Stepping Load - Walkway & Stair Plates Von Mises Stress (MPa)
PLNSOL,S,EQV,0

! 006: LC7 3.5 kN Stepping Close-Up Zoom on Left P17 Stair Tread + Mid P35 Stepping Bowl
SET,7
SHELL,BOT
/ESHAPE,1.0
/GLINE,1,0
/DSCALE,1,AUTO
/VIEW,1,0.45,0.88,1.10
/VUP,1,Y
CMSEL,S,EL_DK_P35
CMSEL,A,EL_DK_P17
CMSEL,A,EL_DK_P18
ESEL,R,CENT,X,-4200.0,3200.0
NSLE,S
/AUTO,1
/TITLE,LC7 Zoom: P17 Stair Tread & P35 Mid Walkway 3.5 kN Stepping Bowls (MPa)
PLNSOL,S,EQV,0

! 007: LC1 Rated Full-Load Primary Truss + 29 Plates Stress (Fatigue Upper Envelope)
SET,1
SHELL,BOT
/ESHAPE,1.5
/GLINE,1,-1
/DSCALE,1,OFF
/VIEW,1,1.0,0.50,1.25
/VUP,1,Y
CMSEL,S,DOM_G1_UPPER
CMSEL,A,DOM_G2_LOWER
CMSEL,A,DOM_G2_COL70
CMSEL,A,DOM_G3_WEB50
CMSEL,A,DOM_G3_FIXED
CMSEL,A,DOM_G4_TOWER50
ESEL,A,TYPE,,3
NSLE,S
/AUTO,1
/TITLE,LC1 Rated Full-Load Von Mises Stress SEQV (MPa) - Fatigue Upper Bound
PLNSOL,S,EQV,0

/SHOW,CLOSE
ALLSEL,ALL
"""

MODAL_PLOTS_BASE = f"""
! === [M2-PLOT-MODAL] MODES 1-3 WITH BEAM188 + 29 SHELL181 WALKWAY PLATES ===
/POST1
ALLSEL,ALL
{PNG_HEADER}
/ESHAPE,1.5
/GLINE,1,-1
/DSCALE,1,AUTO
/VIEW,1,1.0,0.50,1.25
/VUP,1,Y
ESEL,S,TYPE,,1
ESEL,A,TYPE,,3
NSLE,S
/AUTO,1
SET,1,1
/TITLE,Prestressed Mode 1 (f1 = 1.271 Hz) - Truss + 29 Walkway Plates
PLNSOL,U,SUM,0
/AUTO,1
SET,1,2
/TITLE,Prestressed Mode 2 (f2 = 1.381 Hz) - Truss + 29 Walkway Plates
PLNSOL,U,SUM,0
/AUTO,1
SET,1,3
/TITLE,Prestressed Mode 3 (f3 = 2.238 Hz) - Truss + 29 Walkway Plates
PLNSOL,U,SUM,0
/SHOW,CLOSE
ALLSEL,ALL
"""

P16_LC8_PLOTS = f"""
! === [M2-PLOT-P16] LC8 P16 HATCH-CUTOUT CORNER 3.5 kN CLOSE-UP (SEQV & UY) ===
/POST1
ALLSEL,ALL
SET,8
SHELL,BOT
{PNG_HEADER}
/ESHAPE,1.0
/GLINE,1,0
/DSCALE,1,8.0
/VIEW,1,0.55,0.88,1.05
/VUP,1,Y

! 000: P16 Platform Only + Supporting Top-Tower Frame (Von Mises SEQV)
ESEL,S,TYPE,,1
ESEL,A,TYPE,,3
ESEL,R,CENT,X,-6250.0,-4900.0
ESEL,R,CENT,Y,6850.0,7150.0
NSLE,S
/AUTO,1
/DIST,1,0.92,1
/TITLE,LC8 P16 Hatch-Corner 3.5 kN Standing Load - Von Mises Stress (MPa)
PLNSOL,S,EQV,0

! 001: P16 Platform Only - Vertical Displacement UY (mm, Scale 8x)
CMSEL,S,EL_DK_P16
ESEL,R,CENT,X,-6250.0,-4900.0
NSLE,S
/AUTO,1
/DIST,1,0.92,1
/TITLE,LC8 P16 Hatch-Corner 3.5 kN Standing Load - Vertical Deflection UY (mm)
PLNSOL,U,Y,0

/SHOW,CLOSE
ALLSEL,ALL
"""


def run_plot_job(job_name: str, case: ExtCase, static_block: str, modal_block: str = "") -> list[Path]:
    t0 = time.time()
    work_dir = PLOT_RUNS_ROOT / job_name
    work_dir.mkdir(parents=True, exist_ok=True)
    for f in work_dir.iterdir():
        if f.is_file():
            f.unlink()

    tpl_text = TEMPLATE_PATH.read_text(encoding="utf-8", errors="ignore")
    inp = make_case_apdl(tpl_text, case)

    modal_anchor = "! Optional 12-Mode Constrained / Prestressed Modal Analysis"
    assert modal_anchor in inp
    inp = inp.replace(modal_anchor, static_block + "\n" + modal_anchor, 1)

    if modal_block:
        post_modal_anchor = "*GET,F_MODE12,MODE,12,FREQ"
        assert post_modal_anchor in inp
        inp = inp.replace(post_modal_anchor, post_modal_anchor + "\n" + modal_block, 1)

    inp_file = work_dir / "truss_case.inp"
    inp_file.write_text(inp, encoding="utf-8")

    env = os.environ.copy()
    env["TEMP"] = str(TMP_ROOT)
    env["TMP"] = str(TMP_ROOT)
    env["ANSYS_SYSDIR"] = "winx64"
    TMP_ROOT.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(ANSYS_EXE), "-b", "-p", "ane3fl", "-np", "4",
        "-dir", str(work_dir), "-j", "truss_case",
        "-i", str(inp_file), "-o", str(work_dir / "truss_case.out"),
    ]
    res = subprocess.run(cmd, cwd=str(work_dir), env=env, capture_output=True, text=True, timeout=600)
    err_txt = (work_dir / "truss_case.err").read_text(encoding="utf-8", errors="ignore") if (work_dir / "truss_case.err").exists() else ""
    n_err = err_txt.count("*** ERROR ***")
    pngs = sorted(work_dir.glob("truss_case*.png"))
    print(f"[{job_name}] rc={res.returncode}, errors={n_err}, pngs={len(pngs)}, elapsed={time.time()-t0:.1f}s")
    if n_err > 0:
        print(err_txt[:1500])

    OUT_RAW_DIR.mkdir(parents=True, exist_ok=True)
    copied = []
    for idx, p in enumerate(pngs):
        dst = OUT_RAW_DIR / f"{job_name}_{idx:02d}.png"
        shutil.copy2(p, dst)
        copied.append(dst)

    # Clean heavy ANSYS binary scratch files
    for f in work_dir.iterdir():
        if f.is_file() and f.suffix.lower() in HEAVY_EXTS:
            f.unlink(missing_ok=True)
    return copied


def main() -> None:
    got_sha = sha256_file(TEMPLATE_PATH)
    assert got_sha == EXPECTED_SHA256, f"Template SHA mismatch: {got_sha}"
    print(f"Verified locked template SHA-256: {got_sha}")

    jobs = [
        ("M2_BASE", ExtCase("A_VV", "M2_BASE_PLOT", "M2基准29板全云图", do_nl_buckle=False, do_modal=True, do_fatigue=True),
         STATIC_PLOTS_BASE, MODAL_PLOTS_BASE),
        ("M2_P16_ORIG", ExtCase("C_P16", "M2_P16_ORIG_PLOT", "P16原构型LC8云图", do_p16_lc8=True, p16_reinf=False, do_modal=False, do_fatigue=False),
         P16_LC8_PLOTS, ""),
        ("M2_P16_REINF", ExtCase("C_P16", "M2_P16_REINF_PLOT", "P16补强构型LC8云图", do_p16_lc8=True, p16_reinf=True, do_modal=False, do_fatigue=False),
         P16_LC8_PLOTS, ""),
    ]

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(run_plot_job, jn, c, sb, mb) for jn, c, sb, mb in jobs]
        for f in futs:
            copied = f.result()
            for p in copied:
                print("  SAVED ->", p.name, f"({p.stat().st_size//1024} KB)")


if __name__ == "__main__":
    main()
