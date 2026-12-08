# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
r"""
Chapter 3 Extended V&V & Multi-Physics ANSYS 18.0 Batch Runner (26 real solver runs):
  - Package A (6 runs): V&V Fidelity (Baseline Anchor + MASS21 +261.55/+353.32 kg Attachment Sensitivity
                        + BC_MODE=2 vs 3 Support Check + Continuous-Welded Composite Skin Effect)
  - Package B (13 runs):
      * B_NL_BUCKLE (5 runs): Linear vs Geometric Nonlinear (NLGEOM,ON) + Prestressed Eigenvalue Buckling
        (6 modes, LC1 & LC2, identifying controlling component) + 12-Mode Modal + 8-Corner Fatigue across
        Steel 70x70x5, Steel 80x80x4, Hybrid 70x70x4+Al6, Full-Al 6061 100x100x6+Al6, Full-Al 6061 90x100x6+Al6
      * B_WIND_DYN (8 runs): Wind Pressure (125 / 195 / 280 Pa) x GB/T 3811 Dynamic Impact Factor
        (phi_dead/phi_live = 1.00/1.00, 1.05/1.10, 1.10/1.15) envelope on Steel Baseline
  - Package C (8 runs): P16 Notched Top-Tower Hatch Corner (LC8 3.5 kN Standing Load)
                        Unreinforced vs +50x50x4 Sub-Frame Beam Reinforcement across 4 deck specs

Strict Engineering Safeguards:
  1. Never modifies locked master template jc_gd_ng_5domain_verified.inp (verifies SHA-256).
  2. All runs & scratch stay strictly on E:\ANSYS_APDL_Workspace\ (zero C: writes).
  3. Checks exit code, zero '*** ERROR ***', shell_elems > 6000, and cleans heavy binary files after extraction.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, asdict
from pathlib import Path

TEMPLATE_PATH = Path(r"E:\反力架\反力架\三六重工v2\LlmWpfPrototype\Templates\jc_gd_ng_5domain_verified.inp")
EXPECTED_SHA256 = "7FD061F24862F0C6A7B1352010E7CF2F804D9EF61DDF87A7DDBF536B6051E718"
ANSYS_EXE = Path(r"E:\ANSYS18\ANSYS18.0\Ansys18\ANSYS Inc\v180\ANSYS\bin\winx64\ANSYS180.exe")
RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs\ch3_extended_vv")
TMP_ROOT = Path(r"E:\ANSYS_APDL_Workspace\tmp")
OUT_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_ExtendedVV")

HEAVY_EXTS = {
    ".db", ".dbb", ".rst", ".full", ".emat", ".esav", ".mode",
    ".r001", ".r002", ".mntr", ".stat", ".page", ".ldhi", ".tri", ".osav", ".BCS",
}

MATERIALS = {
    "Q355B": {"E": 206000.0, "nu": 0.28, "rho": 7850.0, "allow_A": 239.9, "allow_B": 264.9, "allow_C": 291.0, "sigma_b": 490.0},
    "5052-H32": {"E": 70000.0, "nu": 0.33, "rho": 2700.0, "allow_A": 108.1, "allow_B": 119.4, "allow_C": 131.1, "sigma_b": 215.0},
    "6061-T6": {"E": 69000.0, "nu": 0.33, "rho": 2700.0, "allow_A": 162.2, "allow_B": 179.1, "allow_C": 196.7, "sigma_b": 290.0},
}


@dataclass
class ExtCase:
    package: str
    case_id: str
    desc: str
    truss_mat: str = "Q355B"
    plate_mat: str = "Q355B"
    chord_b: float = 70.0
    chord_h: float = 70.0
    chord_t: float = 5.0
    plate_t: float = 4.0
    live_load_kg: float = 1600.0
    wind_pa: float = 125.0
    bc_mode: int = 3
    extra_mass_kg: float = 0.0
    composite_skin: bool = False
    phi_dead: float = 1.0
    phi_live: float = 1.0
    do_nl_buckle: bool = False
    do_p16_lc8: bool = False
    p16_reinf: bool = False
    do_modal: bool = True
    do_fatigue: bool = True


def build_all_cases() -> list[ExtCase]:
    cases: list[ExtCase] = [
        # --- Package A: V&V Fidelity (6 runs) ---
        ExtCase("A_VV", "A1_BASE_REF", "Q355B母型基准(BC3/离散走道板/1600kg/125Pa)", do_nl_buckle=True),
        ExtCase("A_VV", "A2_MASS21_P261", "叠加未建模翻盖门/爬梯/托板附件+261.55kg(MASS21)", extra_mass_kg=261.55),
        ExtCase("A_VV", "A3_MASS21_P353", "叠加SW-ANSYS全口径净差+353.32kg保守上界(MASS21)", extra_mass_kg=353.32),
        ExtCase("A_VV", "A4_BC2_FOURPIN", "对称四铰支承BC2对照(锁定右支座UX检验拱效应)", bc_mode=2),
        ExtCase("A_VV", "A5_SKIN_FULLWELD", "走道板全焊连续耦合蒙皮效应对照(CERIG ALL)", composite_skin=True),
        ExtCase("A_VV", "A6_HYBRID_MASS21", "轻量化钢铝混材(70x70x4+6mm 5052)叠加+261.55kg附件敏感性",
                plate_mat="5052-H32", chord_b=70.0, chord_h=70.0, chord_t=4.0, plate_t=6.0, extra_mass_kg=261.55),

        # --- Package B1: Buckling + NLGEOM + Modal + Fatigue across 4 additional core schemes (4 runs, A1 is 5th) ---
        ExtCase("B_NLB", "B2_STEEL_80x4", "扩廓减薄全钢(80x80x4+4mm钢板)屈曲/非线性/模态/疲劳",
                chord_b=80.0, chord_h=80.0, chord_t=4.0, plate_t=4.0, do_nl_buckle=True),
        ExtCase("B_NLB", "B3_HYBRID_70x4_AL6", "钢铝最优可行角点(70x70x4+6mm 5052, 2400kg/195Pa)屈曲/非线性/模态/疲劳",
                plate_mat="5052-H32", chord_b=70.0, chord_h=70.0, chord_t=4.0, plate_t=6.0,
                live_load_kg=2400.0, wind_pa=195.0, do_nl_buckle=True),
        ExtCase("B_NLB", "B4_AL6061_100x6", "全铝桁架(6061-T6 100x100x6+6mm 5052, 1600kg/125Pa)屈曲/非线性/模态/疲劳",
                truss_mat="6061-T6", plate_mat="5052-H32", chord_b=100.0, chord_h=100.0, chord_t=6.0, plate_t=6.0,
                do_nl_buckle=True),
        ExtCase("B_NLB", "B5_AL6061_90x100x6_W195", "V5强轴矩形铝桁架(6061-T6 90x100x6+6mm 5052, 1600kg/195Pa)",
                truss_mat="6061-T6", plate_mat="5052-H32", chord_b=90.0, chord_h=100.0, chord_t=6.0, plate_t=6.0,
                wind_pa=195.0, do_nl_buckle=True),

        # --- Package B2: Wind (125/195/280 Pa) x GB/T 3811 Dynamic Impact Factor (8 runs; 125/1.00 is A1) ---
        ExtCase("B_WD", "WD_W125_D105", "6级风125Pa + 轻动载(phi_dead=1.05, phi_live=1.10)", wind_pa=125.0, phi_dead=1.05, phi_live=1.10, do_modal=False, do_fatigue=False),
        ExtCase("B_WD", "WD_W125_D110", "6级风125Pa + 重动载(phi_dead=1.10, phi_live=1.15)", wind_pa=125.0, phi_dead=1.10, phi_live=1.15, do_modal=False, do_fatigue=False),
        ExtCase("B_WD", "WD_W195_D100", "7级风195Pa + 静载基准(phi=1.00)", wind_pa=195.0, phi_dead=1.00, phi_live=1.00, do_modal=False, do_fatigue=False),
        ExtCase("B_WD", "WD_W195_D105", "7级风195Pa + 轻动载(phi_dead=1.05, phi_live=1.10)", wind_pa=195.0, phi_dead=1.05, phi_live=1.10, do_modal=False, do_fatigue=False),
        ExtCase("B_WD", "WD_W195_D110", "7级风195Pa + 重动载(phi_dead=1.10, phi_live=1.15)", wind_pa=195.0, phi_dead=1.10, phi_live=1.15, do_modal=False, do_fatigue=False),
        ExtCase("B_WD", "WD_W280_D100", "8级风280Pa + 静载基准(phi=1.00)", wind_pa=280.0, phi_dead=1.00, phi_live=1.00, do_modal=False, do_fatigue=False),
        ExtCase("B_WD", "WD_W280_D105", "8级风280Pa + 轻动载(phi_dead=1.05, phi_live=1.10)", wind_pa=280.0, phi_dead=1.05, phi_live=1.10, do_modal=False, do_fatigue=False),
        ExtCase("B_WD", "WD_W280_D110", "8级风280Pa + 重动载(phi_dead=1.10, phi_live=1.15)", wind_pa=280.0, phi_dead=1.10, phi_live=1.15, do_modal=False, do_fatigue=False),

        # --- Package C: P16 Notched Top-Tower Hatch Corner (LC8 3.5 kN) Unreinforced vs Sub-Frame Reinforced (8 runs) ---
        ExtCase("C_P16", "C1_STEEL4_ORIG", "P16检修口角点LC8-原构造(4mm Q355B)", plate_mat="Q355B", plate_t=4.0, do_p16_lc8=True, p16_reinf=False, do_modal=False, do_fatigue=False),
        ExtCase("C_P16", "C2_STEEL4_REINF", "P16检修口角点LC8-增设50x50x4次梁(4mm Q355B)", plate_mat="Q355B", plate_t=4.0, do_p16_lc8=True, p16_reinf=True, do_modal=False, do_fatigue=False),
        ExtCase("C_P16", "C3_STEEL3_ORIG", "P16检修口角点LC8-原构造(3mm Q355B)", plate_mat="Q355B", plate_t=3.0, do_p16_lc8=True, p16_reinf=False, do_modal=False, do_fatigue=False),
        ExtCase("C_P16", "C4_STEEL3_REINF", "P16检修口角点LC8-增设50x50x4次梁(3mm Q355B)", plate_mat="Q355B", plate_t=3.0, do_p16_lc8=True, p16_reinf=True, do_modal=False, do_fatigue=False),
        ExtCase("C_P16", "C5_AL5_ORIG", "P16检修口角点LC8-原构造(5mm 5052铝板)", plate_mat="5052-H32", plate_t=5.0, do_p16_lc8=True, p16_reinf=False, do_modal=False, do_fatigue=False),
        ExtCase("C_P16", "C6_AL5_REINF", "P16检修口角点LC8-增设50x50x4次梁(5mm 5052铝板)", plate_mat="5052-H32", plate_t=5.0, do_p16_lc8=True, p16_reinf=True, do_modal=False, do_fatigue=False),
        ExtCase("C_P16", "C7_AL6_ORIG", "P16检修口角点LC8-原构造(6mm 5052铝板)", plate_mat="5052-H32", plate_t=6.0, do_p16_lc8=True, p16_reinf=False, do_modal=False, do_fatigue=False),
        ExtCase("C_P16", "C8_AL6_REINF", "P16检修口角点LC8-增设50x50x4次梁(6mm 5052铝板)", plate_mat="5052-H32", plate_t=6.0, do_p16_lc8=True, p16_reinf=True, do_modal=False, do_fatigue=False),
    ]
    return cases


def build_bindings(c: ExtCase) -> dict[str, float]:
    truss = MATERIALS[c.truss_mat]
    plate = MATERIALS[c.plate_mat]
    portal = MATERIALS["Q355B"]
    return {
        "UPPER_B": c.chord_b,
        "UPPER_H": c.chord_h,
        "UPPER_T": c.chord_t,
        "LOWER_B": c.chord_b,
        "LOWER_H": c.chord_h,
        "LOWER_T": c.chord_t,
        "COL70_T": 5.0,
        "WEB_T": 5.0,
        "TOWER_T": 5.0,
        "T_PLATE_MID": c.plate_t,
        "T_PLATE_INC": c.plate_t,
        "T_PLATE_KICK": c.plate_t,
        "PLATE_MAT_RATIO": round(plate["rho"] / 7850.0, 6),
        "LIVE_MID_N": round(c.live_load_kg * 0.5 * 9.80665 * c.phi_live, 2),
        "LIVE_END_N": round(c.live_load_kg * 0.25 * 9.80665 * c.phi_live, 2),
        "WIND_Q_PA": c.wind_pa,
        "PORTAL_TF": 7.0,
        "PORTAL_TW": 10.0,
        "GUARD_B": 30.0,
        "GUARD_T": 3.0,
        "FLANGE_T": 20.0,
        "TRUSS_E": truss["E"],
        "TRUSS_NU": truss["nu"],
        "TRUSS_RHO": truss["rho"] * 1e-12,
        "GUARD_E": truss["E"],
        "GUARD_NU": truss["nu"],
        "GUARD_RHO": truss["rho"] * 1e-12,
        "PORTAL_RHO": portal["rho"] * 1e-12,
        "DO_MODAL": 1.0 if c.do_modal else 0.0,
        "MODAL_PRESTRESS": 1.0,
        "DO_FATIGUE": 1.0 if c.do_fatigue else 0.0,
        "DO_PNG": 0.0,
        "DO_SHELL_PNG": 0.0,
        "FAT_WORK_CLASS": 4.0,
        "FAT_SIGMA_B": truss["sigma_b"],
        "PORTAL_SIGMA_B": portal["sigma_b"],
        "F_STAND_N": 3500.0,
        "DK_EX_OVR": plate["E"],
        "DK_NU_OVR": plate["nu"],
        "DK_ALLOW_OVR": plate["allow_A"],
    }


def make_case_apdl(template_text: str, c: ExtCase) -> str:
    bindings = build_bindings(c)

    def repl(m: re.Match[str]) -> str:
        val = bindings[m.group(1)]
        if abs(val) > 0 and abs(val) < 1e-4:
            return f"{val:.6E}"
        return f"{val:.6f}".rstrip("0").rstrip(".") if "." in f"{val:.6f}" else f"{val}"

    inp = re.sub(r"@@PARAM:([A-Z0-9_]+)@@", repl, template_text)
    assert not re.findall(r"@@PARAM:[^@]+@@", inp), "Unbound tokens remain!"

    # 1. BC_MODE override if requested (match exact assignment line, not comments!)
    if c.bc_mode != 3:
        inp = inp.replace("\nBC_MODE = 3", f"\nBC_MODE = {c.bc_mode}", 1)

    # 2. Dynamic dead-load impact factor on gravity (only for Package B2)
    if abs(c.phi_dead - 1.0) > 1e-6:
        inp = inp.replace("GRAV_Y = 9806.65", f"GRAV_Y = {9806.65 * c.phi_dead:.4f}", 1)

    # 3. Continuous-welded composite deck skin effect (Package A5)
    if c.composite_skin:
        # Upgrade P35 bearing CERIGs from UY-only to full welded ALL DOF (keeps exact 29-plate geometry)
        inp = inp.replace("    CERIG,NBM,NSH,UY\n*ENDDO\n! Minimal 2-point in-plane locating at mid-span",
                          "    CERIG,NBM,NSH,ALL\n*ENDDO\n! Minimal 2-point in-plane locating at mid-span", 1)
        # Remove the now-redundant 2-point UX/UZ CERIGs on P35 so zero overconstraint!
        inp = inp.replace(
            "CERIG,NBM1,NLOC1,UX\nCERIG,NBM1,NLOC1,UZ\nCERIG,NBM2,NLOC2,UX",
            "! (full welded ALL DOF already active on P35)",
            1,
        )

    # 4. Pre-SOLU geometry injections: MASS21 extra attachments (A2/A3/A6) & P16 sub-frame beams (C2/C4/C6/C8)
    prep_inject = []
    if c.extra_mass_kg > 0.0:
        # Distribute omitted SW hardware mass (tonne) physically: 50% on mid platform, 25% left end tower, 25% right end tower
        m_mid_t = (c.extra_mass_kg * 0.50) / 1000.0
        m_end_t = (c.extra_mass_kg * 0.25) / 1000.0
        prep_inject.append(f"""
! --- [EXT-A] DISTRIBUTED SW-OMITTED HARDWARE MASS21 (+{c.extra_mass_kg:.2f} kg total) ---
TYPE,2
R,26,{m_mid_t:.8E}/N_DECK_MID
REAL,26
CMSEL,S,ND_DECK_MID
*GET,NCUR,NODE,0,NUM,MIN
*DO,I_M,1,N_DECK_MID
    E,NCUR
    NCUR = NDNEXT(NCUR)
*ENDDO
R,27,{m_end_t:.8E}/N_PLAT_LEFT
REAL,27
CMSEL,S,ND_PLAT_LEFT
*GET,NCUR,NODE,0,NUM,MIN
*DO,I_M,1,N_PLAT_LEFT
    E,NCUR
    NCUR = NDNEXT(NCUR)
*ENDDO
R,28,{m_end_t:.8E}/N_PLAT_RIGHT
REAL,28
CMSEL,S,ND_PLAT_RIGHT
*GET,NCUR,NODE,0,NUM,MIN
*DO,I_M,1,N_PLAT_RIGHT
    E,NCUR
    NCUR = NDNEXT(NCUR)
*ENDDO
ALLSEL,ALL
""")

    if c.p16_reinf:
        prep_inject.append("""
! --- [EXT-C] P16 HATCH SUB-FRAME REINFORCEMENT BEAMS (50x50x4 HREC AT Y=7044.9 ON BOTH TOWERS) ---
SECTYPE,40,BEAM,HREC,,P16_SUBBM
SECDATA,50.0,50.0,4.0,4.0,4.0,4.0
ESIZE,75.0
*DO,ISIDE,1,2
    *IF,ISIDE,EQ,1,THEN
        X16_A = -6041.1
        X16_M = -5411.1
        Z16_A = 75.0
        Z16_M = 710.5
        Z16_B = 1340.0
        X_OUT_EDGE = X16_A
    *ELSE
        X16_A = 11686.1
        X16_M = 11966.1
        X16_B = 12596.1
        Z16_A = 60.0
        Z16_M = 710.0
        Z16_B = 1325.0
        X_OUT_EDGE = X16_B
    *ENDIF
    KB = 62000 + ISIDE*100
    K,KB+1,X16_M,7044.9,Z16_A
    K,KB+2,X16_M,7044.9,Z16_M
    K,KB+3,X16_M,7044.9,Z16_B
    K,KB+4,X_OUT_EDGE,7044.9,Z16_M
    LSEL,NONE
    L,KB+1,KB+2
    L,KB+2,KB+3
    L,KB+4,KB+2
    LATT,1,,1,,,,40
    LMESH,ALL
    ESLL,S
    CM,EL_P16SB_CUR,ELEM
    NSLE,S
    CM,ND_P16SB_CUR,NODE
    *IF,ISIDE,EQ,1,THEN
        CM,EL_P16_SUBBM,ELEM
    *ELSE
        CMSEL,A,EL_P16_SUBBM
        CM,EL_P16_SUBBM,ELEM
    *ENDIF

    ! Weld the 3 outer endpoints of sub-frame beams to existing perimeter tower beams (ALL 6 DOFs)
    CMSEL,S,ND_P16SB_CUR
    NE1 = NODE(X16_M,7044.9,Z16_A)
    NE2 = NODE(X16_M,7044.9,Z16_B)
    NE3 = NODE(X_OUT_EDGE,7044.9,Z16_M)
    *IF,ISIDE,EQ,1,THEN
        CMSEL,S,ND_BM_TOPL
    *ELSE
        CMSEL,S,ND_BM_TOPR
    *ENDIF
    NB1 = NODE(X16_M,7044.9,Z16_A)
    NB2 = NODE(X16_M,7044.9,Z16_B)
    NB3 = NODE(X_OUT_EDGE,7044.9,Z16_M)
    ALLSEL,ALL
    CERIG,NB1,NE1,ALL
    CERIG,NB2,NE2,ALL
    CERIG,NB3,NE3,ALL

    ! Couple P16 shell nodes along both inner hatch lines to the new sub-frame beams in UY
    CMSEL,S,EL_DK_P16
    NSLE,S
    NSEL,R,LOC,X,X16_M-1.5,X16_M+1.5
    NSEL,R,LOC,Z,Z16_A+10.0,Z16_B-10.0
    CM,ND_16IN_CUR,NODE
    CMSEL,S,EL_DK_P16
    NSLE,S
    *IF,ISIDE,EQ,1,THEN
        NSEL,R,LOC,X,X16_A+10.0,X16_M+1.5
    *ELSE
        NSEL,R,LOC,X,X16_M-1.5,X16_B-10.0
    *ENDIF
    NSEL,R,LOC,Z,Z16_M-1.5,Z16_M+1.5
    CMSEL,A,ND_16IN_CUR
    CM,ND_16IN_CUR,NODE

    CMSEL,S,ND_16IN_CUR
    *GET,N_16I,NODE,0,COUNT
    *DEL,ARR_16I,,NOPR
    *DIM,ARR_16I,ARRAY,N_16I
    *GET,NCUR,NODE,0,NUM,MIN
    *DO,IS,1,N_16I
        ARR_16I(IS) = NCUR
        NCUR = NDNEXT(NCUR)
    *ENDDO
    *DO,IS,1,N_16I
        NSH = ARR_16I(IS)
        XS = NX(NSH)
        ZS = NZ(NSH)
        CMSEL,S,ND_P16SB_CUR
        NBM = NODE(XS,7044.9,ZS)
        ALLSEL,ALL
        CERIG,NBM,NSH,UY
    *ENDDO
*ENDDO
ALLSEL,ALL
""")

    if prep_inject:
        anchor = "! --- [6] MESH COUNTS (MASS INVENTORY COMPUTED IN /POST1 AFTER SOLVE) ---"
        assert anchor in inp
        inp = inp.replace(anchor, "\n".join(prep_inject) + "\n" + anchor, 1)

    # 5. Inject LC8 right inside the main static /SOLU (immediately after TIME,7.0 / SOLVE)
    if c.do_p16_lc8:
        lc8_solu = """
! === LOAD STEP 8 (LC8): P16 Notched Top-Tower Hatch Corner 3.5 kN Standing Load ===
ALLSEL,ALL
FDELE,ALL,ALL
SFEDELE,ALL,ALL,PRES
ACEL,0.0,GRAV_Y,0.0
CMSEL,S,EL_DK_P16
ESEL,R,CENT,X,-5412.0,-5200.0
ESEL,R,CENT,Z,500.0,712.0
CM,EL_P16_PATCH,ELEM
NSLE,S
*GET,N_NP16,NODE,0,COUNT
F,ALL,FY,-3500.0/N_NP16
ALLSEL,ALL
TIME,8.0
SOLVE
"""
        lc7_anchor = "TIME,7.0\nSOLVE"
        assert lc7_anchor in inp
        inp = inp.replace(lc7_anchor, lc7_anchor + "\n" + lc8_solu, 1)

    # 6. Inject static post-processing BEFORE Modal overwrites truss_case.rst!
    static_ext_post = ["""
! --- [EXT-POST-1] EXACT PER-PIN REACTION FORCES (LC1 / LC2 / LC6) BEFORE MODAL OVERWRITES .RST ---
/POST1
ALLSEL,ALL
SET,1
CMSEL,S,ND_SUP1
CMSEL,A,ND_SUP3
FSUM
*GET,RFY_L_LC1,FSUM,0,ITEM,FY
*GET,RFX_L_LC1,FSUM,0,ITEM,FX
CMSEL,S,ND_SUP2
CMSEL,A,ND_SUP4
FSUM
*GET,RFY_R_LC1,FSUM,0,ITEM,FY
*GET,RFX_R_LC1,FSUM,0,ITEM,FX

SET,2
CMSEL,S,ND_SUP1
CMSEL,A,ND_SUP3
FSUM
*GET,RFY_L_LC2,FSUM,0,ITEM,FY
CMSEL,S,ND_SUP2
CMSEL,A,ND_SUP4
FSUM
*GET,RFY_R_LC2,FSUM,0,ITEM,FY

SET,6
CMSEL,S,ND_SUP1
CMSEL,A,ND_SUP3
FSUM
*GET,RFY_L_LC6,FSUM,0,ITEM,FY
CMSEL,S,ND_SUP2
CMSEL,A,ND_SUP4
FSUM
*GET,RFY_R_LC6,FSUM,0,ITEM,FY

NL_UY_TIP = 0.0
NL_UZ_MAX = 0.0
NL_SMAIN  = 0.0
BLF_LC1_1 = 0.0
BLF_LC1_2 = 0.0
BLF_LC1_3 = 0.0
BLF_LC1_4 = 0.0
BLF_LC2_1 = 0.0
BLF_LC2_2 = 0.0
BLF_LC2_3 = 0.0
BLF_LC2_4 = 0.0
BLF_LC2_5 = 0.0
BLF_LC2_6 = 0.0
BLF_LC2_BM_RATIO = 0.0
P16_LC8_STRESS = 0.0
P16_LC8_WREL   = 0.0
P16_SUBBM_KG   = 0.0
"""]

    if c.p16_reinf:
        static_ext_post.append("""
CMSEL,S,EL_P16_SUBBM
ETABLE,EV_SB,VOLU
SSUM
*GET,V_SB,SSUM,0,ITEM,EV_SB
P16_SUBBM_KG = V_SB*TRUSS_RHO*1000.0
ALLSEL,ALL
""")

    if c.do_p16_lc8:
        static_ext_post.append("""
! --- [EXT-POST-C] EXTRACT LC8 P16 HATCH CORNER STRESS & RELATIVE DEFLECTION ---
ALLSEL,ALL
CMSEL,S,EL_DK_P16
NSLE,S
N_16C = NODE(-5411.1,7071.8,710.5)
CMSEL,S,ND_BM_TOPL
N_16R1 = NODE(-5411.1,7044.9,75.0)
N_16R2 = NODE(-6041.1,7044.9,710.5)
ALLSEL,ALL

SET,6
SAG16_6 = 0.5*(UY(N_16R1)+UY(N_16R2)) - UY(N_16C)

SET,8
P16_LC8_WREL = (0.5*(UY(N_16R1)+UY(N_16R2)) - UY(N_16C)) - SAG16_6

CMSEL,S,EL_DK_P16
NSLE,S
SHELL,TOP
NSORT,S,EQV,0,1
*GET,S8_16T,SORT,0,MAX
SHELL,BOT
NSORT,S,EQV,0,1
*GET,S8_16B,SORT,0,MAX
P16_LC8_STRESS = S8_16T
*IF,S8_16B,GT,P16_LC8_STRESS,THEN
    P16_LC8_STRESS = S8_16B
*ENDIF
ALLSEL,ALL
""")

    modal_anchor = "! Optional 12-Mode Constrained / Prestressed Modal Analysis (Block Lanczos + Top-3 Mode Shape PNGs)"
    assert modal_anchor in inp
    inp = inp.replace(modal_anchor, "\n".join(static_ext_post) + "\n" + modal_anchor, 1)

    # 7. Append NLGEOM,ON + ANTYPE,BUCKLE + extended_vv_metrics.csv AFTER standard metrics.csv & modal!
    post_append = []
    if c.do_nl_buckle:
        post_append.append("""
! --- [EXT-POST-B1] GEOMETRIC NONLINEAR (NLGEOM,ON) UNDER LC2 (EXACT APPLES-TO-APPLES METRICS) ---
FINISH
/SOLU
ANTYPE,STATIC
NLGEOM,ON
NSUBST,4,12,2
AUTOTS,ON
OUTRES,ALL,LAST
ALLSEL,ALL
FDELE,ALL,ALL
SFEDELE,ALL,ALL,PRES
ACEL,0.0,GRAV_Y,0.0
CMSEL,S,EL_DK_P35
SFE,ALL,2,PRES,,P_MID_UNIF
CMSEL,S,ND_PLAT_LEFT
F,ALL,FY,-LIVE_END_N/N_PLAT_LEFT
CMSEL,S,ND_WIND_FRONT
F,ALL,FZ,(FZ_WIND_TOT*(1.0/1.70))/N_WIND_FRONT
CMSEL,S,ND_WIND_REAR
F,ALL,FZ,(FZ_WIND_TOT*(0.70/1.70))/N_WIND_REAR
ALLSEL,ALL
SOLVE
FINISH

/POST1
ALLSEL,ALL
SET,LAST
ESEL,S,TYPE,,1
NSLE,S
NSORT,U,Z,0,1
*GET,NL_UZ_MAX,SORT,0,MAX
NSEL,R,LOC,Y,-100.0,5100.0
NSORT,U,Y,0,0
*GET,NL_UY_RAW,SORT,0,MIN
NL_UY_TIP = ABS(NL_UY_RAW)

ESEL,S,TYPE,,1
ETABLE,ERASE
ETABLE,SD_I,SMISC,31
ETABLE,SBY_I,SMISC,32
ETABLE,SBZ_I,SMISC,34
ETABLE,SD_J,SMISC,36
ETABLE,SBY_J,SMISC,37
ETABLE,SBZ_J,SMISC,39
SABS,1
SADD,SB_I,SBY_I,SBZ_I,1.0,1.0
SADD,SC_I,SD_I,SB_I,1.0,1.0
SADD,SB_J,SBY_J,SBZ_J,1.0,1.0
SADD,SC_J,SD_J,SB_J,1.0,1.0
SMAX,SCOMB,SC_I,SC_J
SABS,0
CMSEL,S,DOM_G1_UPPER
CMSEL,A,DOM_G2_LOWER
CMSEL,A,DOM_G2_COL70
CMSEL,A,DOM_G3_WEB50
CMSEL,A,DOM_G3_FIXED
CMSEL,A,DOM_G4_TOWER50
ESORT,ETAB,SCOMB,0,1
*GET,NL_SMAIN,SORT,0,MAX
ALLSEL,ALL

! --- [EXT-POST-B2] PRESTRESSED EIGENVALUE BUCKLING (ANTYPE,BUCKLE) UNDER LC1 & LC2 ---
FINISH
/SOLU
ANTYPE,STATIC
NLGEOM,OFF
PSTRES,ON
ALLSEL,ALL
FDELE,ALL,ALL
SFEDELE,ALL,ALL,PRES
ACEL,0.0,GRAV_Y,0.0
CMSEL,S,EL_DK_P35
SFE,ALL,2,PRES,,P_MID_UNIF
CMSEL,S,ND_PLAT_LEFT
F,ALL,FY,-LIVE_END_N/N_PLAT_LEFT
CMSEL,S,ND_PLAT_RIGHT
F,ALL,FY,-LIVE_END_N/N_PLAT_RIGHT
ALLSEL,ALL
SOLVE
FINISH

/SOLU
ANTYPE,BUCKLE
BUCOPT,LANB,4,0.1
MXPAND,4
ALLSEL,ALL
SOLVE
FINISH

/POST1
*GET,BLF_LC1_1,MODE,1,FREQ
*GET,BLF_LC1_2,MODE,2,FREQ
*GET,BLF_LC1_3,MODE,3,FREQ
*GET,BLF_LC1_4,MODE,4,FREQ

FINISH
/SOLU
ANTYPE,STATIC
NLGEOM,OFF
PSTRES,ON
ALLSEL,ALL
FDELE,ALL,ALL
SFEDELE,ALL,ALL,PRES
ACEL,0.0,GRAV_Y,0.0
CMSEL,S,EL_DK_P35
SFE,ALL,2,PRES,,P_MID_UNIF
CMSEL,S,ND_PLAT_LEFT
F,ALL,FY,-LIVE_END_N/N_PLAT_LEFT
CMSEL,S,ND_WIND_FRONT
F,ALL,FZ,(FZ_WIND_TOT*(1.0/1.70))/N_WIND_FRONT
CMSEL,S,ND_WIND_REAR
F,ALL,FZ,(FZ_WIND_TOT*(0.70/1.70))/N_WIND_REAR
ALLSEL,ALL
SOLVE
FINISH

/SOLU
ANTYPE,BUCKLE
BUCOPT,LANB,6,0.1
MXPAND,6
ALLSEL,ALL
SOLVE
FINISH

/POST1
*GET,BLF_LC2_1,MODE,1,FREQ
*GET,BLF_LC2_2,MODE,2,FREQ
*GET,BLF_LC2_3,MODE,3,FREQ
*GET,BLF_LC2_4,MODE,4,FREQ
*GET,BLF_LC2_5,MODE,5,FREQ
*GET,BLF_LC2_6,MODE,6,FREQ
SET,1,1
ALLSEL,ALL
NSORT,U,SUM,0,1
*GET,B1_UALL,SORT,0,MAX
CMSEL,S,ND_BEAM_ALL
NSORT,U,SUM,0,1
*GET,B1_UBM,SORT,0,MAX
BLF_LC2_BM_RATIO = B1_UBM/(B1_UALL + 1.0E-9)
ALLSEL,ALL
""")

    post_append.append("""
! --- [EXT-POST-FINAL] WRITE EXTENDED_VV_METRICS.CSV ---
/POST1
*CFOPEN,extended_vv_metrics,csv
*VWRITE,'metric','value'
(A6,',',A5)
*VWRITE,RFY_L_LC1
('rfy_left_lc1_n,',F12.2)
*VWRITE,RFY_R_LC1
('rfy_right_lc1_n,',F12.2)
*VWRITE,RFX_L_LC1
('rfx_left_lc1_n,',F12.2)
*VWRITE,RFX_R_LC1
('rfx_right_lc1_n,',F12.2)
*VWRITE,RFY_L_LC2
('rfy_left_lc2_n,',F12.2)
*VWRITE,RFY_R_LC2
('rfy_right_lc2_n,',F12.2)
*VWRITE,RFY_L_LC6
('rfy_left_lc6_n,',F12.2)
*VWRITE,RFY_R_LC6
('rfy_right_lc6_n,',F12.2)
*VWRITE,NL_UY_TIP
('nl_lc2_uytip_mm,',F12.4)
*VWRITE,NL_UZ_MAX
('nl_lc2_uzmax_mm,',F12.4)
*VWRITE,NL_SMAIN
('nl_lc2_smain_mpa,',F12.4)
*VWRITE,BLF_LC1_1
('blf_lc1_1,',F12.4)
*VWRITE,BLF_LC1_2
('blf_lc1_2,',F12.4)
*VWRITE,BLF_LC1_3
('blf_lc1_3,',F12.4)
*VWRITE,BLF_LC1_4
('blf_lc1_4,',F12.4)
*VWRITE,BLF_LC2_1
('blf_lc2_1,',F12.4)
*VWRITE,BLF_LC2_2
('blf_lc2_2,',F12.4)
*VWRITE,BLF_LC2_3
('blf_lc2_3,',F12.4)
*VWRITE,BLF_LC2_4
('blf_lc2_4,',F12.4)
*VWRITE,BLF_LC2_5
('blf_lc2_5,',F12.4)
*VWRITE,BLF_LC2_6
('blf_lc2_6,',F12.4)
*VWRITE,BLF_LC2_BM_RATIO
('blf_lc2_bm_ratio,',F12.4)
*VWRITE,P16_LC8_STRESS
('p16_lc8_stress_mpa,',F12.4)
*VWRITE,P16_LC8_WREL
('p16_lc8_wrel_mm,',F12.4)
*VWRITE,P16_SUBBM_KG
('p16_subbm_kg,',F12.4)
*CFCLOS
FINISH
""")

    end_anchor = "! Restore interactive command echo in ANSYS GUI before finishing"
    assert end_anchor in inp
    inp = inp.replace(end_anchor, "\n".join(post_append) + "\n" + end_anchor, 1)
    return inp


def parse_kv_csv(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[0] != "metric":
            try:
                out[parts[0]] = float(parts[1])
            except ValueError:
                pass
    return out


def parse_fatigue_summary(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    if not path.exists():
        return out
    txt = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"MIN_NF_K3=\s*([0-9.]+)\s+MIN_NF_K4=\s*([0-9.]+)\s+MAX_DELTA_S=\s*([0-9.]+)", txt)
    if m:
        out["fat_min_nf_k3"] = float(m.group(1))
        out["fat_min_nf_k4"] = float(m.group(2))
        out["fat_max_ds_mpa"] = float(m.group(3))
    return out


def run_one(c: ExtCase, template_text: str) -> dict[str, object]:
    run_dir = RUNS_ROOT / c.case_id
    run_dir.mkdir(parents=True, exist_ok=True)
    case_tmp = TMP_ROOT / f"extvv_{c.case_id}"
    case_tmp.mkdir(parents=True, exist_ok=True)

    inp_file = run_dir / "truss_case.inp"
    out_file = run_dir / "solver.out"
    metrics_file = run_dir / "metrics.csv"
    ext_file = run_dir / "extended_vv_metrics.csv"

    # Skip if already cleanly solved & verified
    if metrics_file.exists() and ext_file.exists():
        err_cnt = sum((run_dir / fn).read_text(encoding="utf-8", errors="replace").count("*** ERROR ***")
                      for fn in ("truss_case.err", "solver.out") if (run_dir / fn).exists())
        if err_cnt == 0:
            m = parse_kv_csv(metrics_file)
            em = parse_kv_csv(ext_file)
            fm = parse_fatigue_summary(run_dir / "fatigue_summary.txt")
            if m.get("shell_elems", 0) > 6000:
                print(f"[CACHE] {c.case_id} (errors=0)", flush=True)
                return {**asdict(c), **m, **em, **fm, "ansys_errors": 0, "elapsed_sec": 0.0}

    # Clear stale logs before fresh run so ANSYS append never leaks old errors
    for stale in ("truss_case.err", "solver.out", "metrics.csv", "extended_vv_metrics.csv", "fatigue_summary.txt"):
        sp = run_dir / stale
        if sp.exists():
            sp.unlink()

    inp_file.write_text(make_case_apdl(template_text, c), encoding="ascii", errors="ignore")

    env = os.environ.copy()
    env["TEMP"] = str(case_tmp)
    env["TMP"] = str(case_tmp)
    env["ANSYS_SCRATCH"] = str(case_tmp)

    t0 = time.time()
    cmd = [
        str(ANSYS_EXE), "-b", "-p", "ane3fl", "-np", "2",
        "-j", "truss_case", "-i", str(inp_file), "-o", str(out_file),
    ]
    res = subprocess.run(cmd, cwd=str(run_dir), env=env, capture_output=True, text=True, timeout=420)
    dt = round(time.time() - t0, 1)

    err_cnt = 0
    for fn in ("truss_case.err", "solver.out"):
        p = run_dir / fn
        if p.exists():
            err_cnt += p.read_text(encoding="utf-8", errors="replace").count("*** ERROR ***")

    m = parse_kv_csv(metrics_file)
    em = parse_kv_csv(ext_file)
    fm = parse_fatigue_summary(run_dir / "fatigue_summary.txt")

    # Clean heavy binary files & scratch dir
    for f in run_dir.iterdir():
        if f.suffix in HEAVY_EXTS or f.name.startswith("truss_case.r"):
            try:
                f.unlink()
            except OSError:
                pass
    shutil.rmtree(case_tmp, ignore_errors=True)

    status = "OK" if (res.returncode in (0, 8) and err_cnt == 0 and m.get("shell_elems", 0) > 6000) else "FAIL"
    print(
        f"[{status}] {c.case_id:24s} ({dt:5.1f}s, err={err_cnt}) | "
        f"M={m.get('mass_total',0):7.2f}kg LC2={m.get('lc2_smain',0):6.2f}MPa/{m.get('lc2_uytip',0):6.3f}mm "
        f"NL={em.get('nl_lc2_uytip_mm',0):6.3f} BLF1={em.get('blf_lc2_1',0):6.2f} "
        f"P16={em.get('p16_lc8_stress_mpa',0):5.1f}MPa/{em.get('p16_lc8_wrel_mm',0):4.2f}mm f1={m.get('f_mode1',0):.3f}Hz",
        flush=True,
    )
    return {**asdict(c), **m, **em, **fm, "ansys_errors": err_cnt, "elapsed_sec": dt, "status": status}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="Run 3 representative cases first (A1, B2, C2)")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    sha = hashlib.sha256(TEMPLATE_PATH.read_bytes()).hexdigest().upper()
    assert sha == EXPECTED_SHA256, f"Template SHA mismatch: {sha}"
    template_text = TEMPLATE_PATH.read_text(encoding="utf-8", errors="ignore")

    RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    all_cases = build_all_cases()
    if args.smoke:
        run_cases = [c for c in all_cases if c.case_id in ("A1_BASE_REF", "A5_SKIN_FULLWELD", "C2_STEEL4_REINF")]
    else:
        run_cases = all_cases

    print(f"Launching {len(run_cases)} real ANSYS 18.0 runs (workers={args.workers})...", flush=True)
    t_start = time.time()
    results: list[dict[str, object]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(run_one, c, template_text) for c in run_cases]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    order_map = {c.case_id: i for i, c in enumerate(all_cases)}
    results.sort(key=lambda r: order_map.get(str(r["case_id"]), 999))

    out_csv = OUT_DIR / ("ch3_extended_vv_smoke.csv" if args.smoke else "ch3_extended_vv_results.csv")
    all_keys: list[str] = []
    for r in results:
        for k in r.keys():
            if k not in all_keys:
                all_keys.append(k)
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=all_keys)
        w.writeheader()
        for r in results:
            w.writerow(r)

    n_err = sum(1 for r in results if r.get("ansys_errors", 1) != 0)
    print(f"\nDONE {len(results)} runs in {time.time()-t_start:.1f}s | errors={n_err} | CSV -> {out_csv}", flush=True)


if __name__ == "__main__":
    main()
