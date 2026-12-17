"""Parametric variable-(N1, N2) ANSYS APDL generator & runner for JC-GD-NG truss car.

Generates a self-contained ANSYS Mechanical APDL macro (.mac) for ANY symmetric bay count
(n1 in [2..7], n2 in [3..7]) and ANY structural section / material / live-load / wind parameters
by exact periodic bay splicing of the verified 1431-line baseline_active_lines.csv topology
plus fully parameterized 29+ SHELL181 walkway/stair/platform plates, 4 pin supports, and
load/post-processing windows.

Hard engineering invariants verified on every generated model:
  1. Single connected BEAM188 wireframe component (BFS check before ANSYS launch).
  2. Exact 4-pin support node selection: N_SUP1 == N_SUP2 == N_SUP3 == N_SUP4 == 1.
  3. Exact reaction force equilibrium: |RF_Y + W_total + F_live| / |RF_Y| < 0.1%.
  4. Dynamic JT/T 1430-2022 span & cantilever deflection checks (L/800 & L'/400 steel; L/500 & L'/250 Al).
"""

from __future__ import annotations

import hashlib

import csv

import json

import math

import sys

from collections import defaultdict, deque

from dataclasses import asdict, dataclass, replace, field

from pathlib import Path

from typing import Dict, List, Optional, Tuple

BASELINE_CSV = Path(__file__).resolve().parent / "bridge_data" / "baseline_active_lines.csv"

X_SYM = 3277.50

DX_MID = 1050.00

DX_ARM = 1035.850

DY_ARM = 644.528

BASE_LEN_MM = 18886.7

BASE_CANT_BREP_MM = 7258.6  # Exact B-Rep s_tower_outer (9358.6) - s_rail (2100.0), 1:1 with envelope_solver.py

BASE_CANT_NOM_MM = 7350.0   # Legacy Ch3 nominal overhang (includes +91.4 mm end handrail/bumper offset)

BASE_CANT_MM = BASE_CANT_BREP_MM

COS_27 = math.cos(math.radians(27.0))  # 0.8910065 (7-方管50x50x5x1748 oblique-sketch factor)

COS_12 = math.cos(math.radians(12.0))  # 0.9781476 (5-方管50x50x5-1603 oblique-sketch factor)

@dataclass
class ApdlDesignParams:
    n1: int = 4
    n2: int = 5
    upper_b: float = 70.0
    upper_h: float = 70.0
    upper_t: float = 5.0
    lower_b: float = 70.0
    lower_h: float = 70.0
    lower_t: float = 5.0
    col70_t: float = 5.0
    web_t: float = 5.0
    tower_t: float = 5.0
    t_plate_mid: float = 4.0
    t_plate_inc: float = 4.0
    t_plate_kick: float = 4.0
    plate_mat_ratio: float = 1.0      # 1.0 = steel (7850), 0.34395 = Al (2700)
    portal_tf: float = 7.0
    portal_tw: float = 10.0
    guard_b: float = 30.0
    guard_t: float = 3.0
    flange_t: float = 20.0
    material: str = "Q355B"           # "Q355B" or "AL6061"
    truss_e: Optional[float] = None
    truss_nu: Optional[float] = None
    truss_rho: Optional[float] = None
    guard_e: Optional[float] = None
    guard_nu: Optional[float] = None
    guard_rho: Optional[float] = None
    portal_rho: float = 7.85e-9
    live_total_n: float = 15690.64    # Default 1600 kg = 800 mid + 400 L + 400 R
    live_mid_n: Optional[float] = None
    live_end_n: Optional[float] = None
    wind_q_pa: float = 125.0          # Grade 6 = 125 Pa
    f_stand_n: float = 3500.0
    bc_mode: int = 3
    mesh_esize: float = 150.0
    deck_esize: float = 75.0
    do_modal: int = 0
    modal_prestress: int = 1          # 1=LC1 full-load PSTRES,ON prestressed modal (matches Ch3); 0=unloaded
    do_fatigue: int = 1               # 1=8-corner same-element signed cyclic fatigue (matches Ch3)
    fat_work_class: int = 4           # GB/T 3811 Table 33 E4 default
    do_png: int = 0
    measured_web_override: bool = False  # True: assign B-Rep measured oblique sections to 7-1748 & 5-1603

    material_profile: Optional[dict] = None
    inner_delta_mm: float = 0.0
    arm_delta_mm: float = 0.0

    @property
    def truss_is_aluminum(self):
        if self.material_profile:
            raise ValueError("仅支持当前标准材料和名义命令流预检。")
            return resolve_profile(self.material_profile)["truss"]["family"] == "Aluminum"
        if self.material.upper() not in {"AL6061", "6061-T6", "Q355B"}:
            raise ValueError(f"Explicit material profile required for {self.material}")
        return self.material.upper() in {"AL6061", "6061-T6"}

    def resolved(self) -> "ApdlDesignParams":
        p = ApdlDesignParams(**asdict(self))
        if type(p.arm_delta_mm) not in (int,float) or not -100<=p.arm_delta_mm<=100:
            raise ValueError("arm adjustment out of range")
        if p.material_profile is not None:
            raise ValueError("仅支持当前标准材料和名义命令流预检。")
            p.material_profile = normalize_profile(p.material_profile)
            cards = resolve_profile(p.material_profile)
            p.material = cards["truss"]["code"]
            for zone in ("truss", "guard"):
                card = cards[zone]
                setattr(p, zone + "_e", card["elasticModulusMpa"])
                setattr(p, zone + "_nu", card["poissonRatio"])
                setattr(p, zone + "_rho", card["densityKgPerM3"] * 1e-12)
            p.portal_rho = cards["portal"]["densityKgPerM3"] * 1e-12
            p.plate_mat_ratio = cards["plate"]["densityKgPerM3"] / 7850
            p.t_plate_mid, p.t_plate_inc, p.t_plate_kick = p.material_profile["plate_mm"]
        is_al = p.truss_is_aluminum
        if p.truss_e is None:
            p.truss_e = 70000.0 if is_al else 206000.0
        if p.truss_nu is None:
            p.truss_nu = 0.33 if is_al else 0.28
        if p.truss_rho is None:
            p.truss_rho = 2.70e-9 if is_al else 7.85e-9
        if p.guard_e is None:
            p.guard_e = p.truss_e
        if p.guard_nu is None:
            p.guard_nu = p.truss_nu
        if p.guard_rho is None:
            p.guard_rho = p.truss_rho
        if p.live_mid_n is None:
            p.live_mid_n = 0.50 * p.live_total_n
        if p.live_end_n is None:
            p.live_end_n = 0.25 * p.live_total_n
        return p

def _load_baseline_lines(csv_path: Path = BASELINE_CSV) -> List[dict]:
    rows = []
    with csv_path.open("r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({
                "x1": float(r["X1"] if "X1" in r else r["  X1      "]),
                "y1": float(r["Y1"] if "Y1" in r else r["  Y1      "]),
                "z1": float(r["Z1"] if "Z1" in r else r["  Z1      "]),
                "x2": float(r["X2"] if "X2" in r else r["  X2      "]),
                "y2": float(r["Y2"] if "Y2" in r else r["  Y2      "]),
                "z2": float(r["Z2"] if "Z2" in r else r["  Z2      "]),
                "elem_sec": int(round(float(r["ELEM_SEC"]))),
                "kori": int(round(float(r["KORI"] if "KORI" in r else r["KORI  "]))),
            })
    return rows

def _is_stair_line(ln: dict) -> bool:
    z1, z2 = ln["z1"], ln["z2"]
    if not (49.0 <= z1 <= 1301.0 and 49.0 <= z2 <= 1301.0):
        return False
    if ln["x1"] < -750.0 and ln["x2"] < -750.0 and ln["y1"] < 4100.0 and ln["y2"] < 4100.0:
        return True
    if ln["x1"] > 7305.0 and ln["x2"] > 7305.0 and ln["y1"] < 4100.0 and ln["y2"] < 4100.0:
        return True
    return False

def _shift_line(ln: dict, dx: float, dy: float = 0.0, dz: float = 0.0) -> dict:
    return {
        "x1": ln["x1"] + dx, "y1": ln["y1"] + dy, "z1": ln["z1"] + dz,
        "x2": ln["x2"] + dx, "y2": ln["y2"] + dy, "z2": ln["z2"] + dz,
        "elem_sec": ln["elem_sec"],
        "kori": ln["kori"],
    }

def _splice_x_band(
    lines: List[dict],
    x_lo: float,
    x_hi: float,
    dn: int,
    dx_bay: float,
    dy_bay: float,
    left_shift_per_bay: Tuple[float, float],
    right_shift_per_bay: Tuple[float, float],
    bay_grow_dir: int = +1,
    tol: float = 0.5,
) -> List[dict]:
    """Exact disjoint 3-part splicing across periodic bay(s).

    For dn > 0: duplicates single periodic bay [x_lo, x_hi] (1 + dn) times.
    For dn < 0: removes [x_lo, x_hi] (which spans |dn| bays) and closes the gap.
    Every boundary cross-frame appears strictly once with zero duplicate/skipping lines.
    """
    if dn == 0:
        return list(lines)

    out: List[dict] = []
    left_part: List[dict] = []
    mid_bay: List[dict] = []
    right_part: List[dict] = []

    for ln in lines:
        mn = min(ln["x1"], ln["x2"])
        mx = max(ln["x1"], ln["x2"])
        if mx <= x_lo + tol:
            left_part.append(ln)
        elif mn >= x_hi - tol and not (mx <= x_hi + tol):
            right_part.append(ln)
        elif mn >= x_lo - tol and mx <= x_hi + tol:
            mid_bay.append(ln)
        else:
            raise RuntimeError(
                f"Line spans splice plane [{x_lo:.2f}, {x_hi:.2f}]: "
                f"({ln['x1']:.2f},{ln['y1']:.2f},{ln['z1']:.1f})->({ln['x2']:.2f},{ln['y2']:.2f},{ln['z2']:.1f})"
            )

    # Shift left & right exterior segments
    for ln in left_part:
        out.append(_shift_line(ln, left_shift_per_bay[0] * dn, left_shift_per_bay[1] * dn))
    for ln in right_part:
        out.append(_shift_line(ln, right_shift_per_bay[0] * dn, right_shift_per_bay[1] * dn))

    # Emit spliced interior bay copies when dn > 0
    if dn > 0:
        for c in range(1 + dn):
            if bay_grow_dir > 0:
                sx = left_shift_per_bay[0] * dn + dx_bay * c
                sy = left_shift_per_bay[1] * dn + dy_bay * c
            else:
                # Growing toward -X (left arm): copy c=0 meets right_part (inner), copy c=dn meets left_part (outer)
                sx = right_shift_per_bay[0] * dn - dx_bay * c
                sy = right_shift_per_bay[1] * dn + dy_bay * c
            for ln in mid_bay:
                out.append(_shift_line(ln, sx, sy))
    return out

@dataclass(frozen=True)
class StairMapping:
    """Millimetres. Anchor from the two upper seeds, in the P35-centred APDL frame."""
    n1: int
    n2: int
    chord_bh: tuple
    inner_delta_mm: float = 0.0
    arm_delta_mm: float = field(default=0.0,kw_only=True)

    @property
    def v3(self):
        # Only this section/assembly has the measured offsets. Do not fit them per bay.
        return (self.n1, self.n2) == (4, 6) and self.chord_bh == (80., 80., 80., 80.)

    @property
    def extra(self):
        # generate_car.py uses the nominal pitch only to count full intervals.
        return math.floor((self.n2 - 5) * 1220.0 / 509.55)

    @property
    def pitch(self):
        # The upper end tread (StairEnd) is independent of the two arrays.
        return (10*509.5467 + (self.n2-5)*1220.0 + self.arm_delta_mm) / (10+self.extra)

    @property
    def adjusted_tread(self):
        delta = self.pitch - 509.5467
        return 425+delta*math.cos(math.radians(32)), 258+delta*math.sin(math.radians(32))

    @property
    def calibrated_70(self):
        return self.chord_bh == (70.,)*4 and (self.n1,self.n2) in ((3,4),(5,6))

    @property
    def upper_contact(self):
        # Only measured combinations use the P18 side restraint. A nominal
        # variant stays provisional until its actual CAD supports are checked.
        return self.n2==5 or self.v3 or self.calibrated_70

    @property
    def _chord_dh(self):
        return self.chord_bh[1] - 70.0 if (not self.v3 and self.chord_bh[1] == self.chord_bh[3]) else 0.0

    def _offset(self, xy, fraction=1.0):
        u = self.arm_delta_mm*fraction/53.
        return xy[0]-45*u, xy[1]+28*u

    @property
    def arm_shift(self):
        if self.arm_delta_mm:
            return self._offset(replace(self,arm_delta_mm=0.).arm_shift)
        if self.v3:
            return -1042.934 - self.inner_delta_mm, 651.813
        dh = self._chord_dh
        # Measured linear chord-height kinematics across 70/80/85 mm B-Reps (linearity <= 0.00005 mm/mm).
        return (
            -self.inner_delta_mm - 525.0 * (self.n1 - 4) - DX_ARM * (self.n2 - 5) - 0.709545 * dh,
            DY_ARM * (self.n2 - 5) + 0.72642 * dh,
        )

    @property
    def tower_shift(self):
        if self.arm_delta_mm:
            return self._offset(replace(self,arm_delta_mm=0.).tower_shift)
        if self.v3:
            return -1042.945 - self.inner_delta_mm, 664.549
        return -self.inner_delta_mm - 525.0 * (self.n1 - 4) - DX_ARM * (self.n2 - 5), DY_ARM * (self.n2 - 5)

    def transition_beams(self):
        if self.arm_delta_mm:
            low,high=replace(self,arm_delta_mm=0.).transition_beams()
            return low,self._offset(high)
        if self.v3:
            return (-881.053 - self.inner_delta_mm, 544.915), (-7122.541 - self.inner_delta_mm, 4428.508)
        if self.calibrated_70:
            # P20 lower/upper centres, left truss, referred to the P35 centre.
            if self.n2 == 4:
                return (-346.242 - self.inner_delta_mm,541.89656), (-4513.77506 - self.inner_delta_mm,3135.02824)
            return (-1396.242 - self.inner_delta_mm,541.89656), (-7635.47317 - self.inner_delta_mm,4424.08484)
        dx, dy = self.arm_shift
        dh = self._chord_dh
        return (
            (-871.316 - self.inner_delta_mm - 525*(self.n1-4) - 0.97369 * dh, 541.897 + 0.30188 * dh),
            (-6074.657 + dx - 0.489985 * dh, 3779.531 + dy - 0.28402 * dh),
        )

    def rungs(self):
        if self.arm_delta_mm:
            reference=replace(self,arm_delta_mm=0.).rungs()
            return [self._offset(pt,min(i/(len(reference)-2),1.)) for i,pt in enumerate(reference)]
        dx, dy = self.arm_shift
        count = 10 + self.extra
        # Preserve the independently constrained seed at the top of the stair.
        seed = (-5197.320+dx,3494.076+dy)
        end = (-5630.835+dx,3763.661+dy)
        if self.v3:
            seed, end = (-6240.25431 - self.inner_delta_mm,4145.88851), (-6673.77111 - self.inner_delta_mm,4415.45656)
        elif self.calibrated_70:
            if self.n2 == 4:
                seed, end = (-3636.40377 - self.inner_delta_mm,2849.53971), (-4069.91487 - self.inner_delta_mm,3119.12895)
            else:
                seed, end = (-6758.10188 - self.inner_delta_mm,4138.59631), (-7191.61298 - self.inner_delta_mm,4408.18556)
        sx, sy = self.pitch*45/53, self.pitch*28/53
        if self.n2 == 5:
            sx, sy = 432.63399, 269.19448
        return [(seed[0]+i*sx,seed[1]-i*sy) for i in range(count,-1,-1)] + [end]

    def p18(self):
        if self.n2 != 5:
            # Project the actual P13 and P20 centres onto the inclined truss axes.
            # The bend lies at the intersection of the P20 seat and P13 side.
            bx, by = self.transition_beams()[0]
            tx, ty = self.rungs()[0]
            ca, sa = 45/53, 28/53
            u = (tx-bx)*ca-(ty-by)*sa
            v = (tx-bx)*sa+(ty-by)*ca
            angle = math.radians(32.000467598 if self.v3 else 31.999250947)
            c, s = math.cos(angle), math.sin(angle)
            fold = (u*c+v*s+25-35*s)/c
            height = -u*s+v*c+25-10.10354483663326+fold*s-35*c

            def world(x, y):
                return bx+x*ca+y*sa, by-x*sa+y*ca

            return (world(35+123.589464454447,37),
                    world(fold+2*(1-s)/c,37),
                    world(fold-height*s+2*c,35+height*c+2*s))

        # D3, D4 and the included angle from the P18 sketch. Convert the two legs
        # to midsurfaces. The assembly slope differs slightly from the sketch's 32 deg.
        angle = math.atan2(269.19448, 432.63399)
        bend = math.radians(32)
        length = 250.0
        dh = self._chord_dh
        x0, y0 = (-846.009 - self.inner_delta_mm - 525.0*(self.n1-4) - 0.97369 * dh, 487.830 + 0.30188 * dh)
        # Recover outer fold corner from the calibrated *base* envelope.
        x0 += 250.0 * math.sin(bend - angle)
        y0 += 150 * math.sin(angle)

        def project(u, v):
            return (x0 + u*math.cos(angle) + v*math.sin(angle),
                    y0 - u*math.sin(angle) + v*math.cos(angle))

        return (project(150, 2), project(2*(1-math.sin(bend))/math.cos(bend), 2),
                project(-length*math.sin(bend) + 2*math.cos(bend),
                        length*math.cos(bend) + 2*math.sin(bend)))

    def audit(self):
        baseline = (self.n1, self.n2) == (4, 5) and self.chord_bh == (70.,)*4
        return {
            **({"arm_delta_mm":self.arm_delta_mm,"pitch_mm":self.pitch,"p17_run_rise_mm":self.adjusted_tread} if self.arm_delta_mm else {}),
            "version": "adaptive_stair_v1" if self.n2 != 5 else "stair_upper_seed_v2",
            "transition_beams_left_mm": self.transition_beams(),
            "lower_chord_reference_pending": self.v3,
            "reference": ("adaptive_saved_cad" if self.n2!=5 and self.upper_contact else
                          "continuous_inner_bay" if self.inner_delta_mm else
                          "working_mother" if baseline else
                          "calibrated_chord_height" if self.n2==5 and self.chord_bh[1] in (70.,80.,85.) and self.chord_bh[1]==self.chord_bh[3] else
                          "nominal_unmeasured"),
            "extra_steps": self.extra,
            **({"pitch_mm": self.pitch, "p17_run_rise_mm": self.adjusted_tread}
               if self.n2 != 5 else {"p18_extra_mm": 0.0}),
            "p18_connection": ("baseline_upper_tie" if self.n2==5 else
                               "measured_first_tube_side" if self.upper_contact else "lower_support_proxy_no_upper_tie"),
            "p18_connection_pending": not self.upper_contact,
            "rung_xy_left_mm": self.rungs(), "p18_midline_left_mm": self.p18(),
        }

def stair_mapping(p: ApdlDesignParams) -> StairMapping:
    return StairMapping(p.n1, p.n2, (p.upper_b, p.upper_h, p.lower_b, p.lower_h), p.inner_delta_mm,arm_delta_mm=p.arm_delta_mm)

def _map_frame_endpoints(lines, mapping):
    """Move all coincident beam endpoints together. Keep the splice planes and pins fixed."""
    dx = -525.0*(mapping.n1-4)
    bx, by = dx-DX_ARM*(mapping.n2-5), DY_ARM*(mapping.n2-5)
    lower, upper = mapping.transition_beams()
    for ln in lines:
        for j in ("1", "2"):
            x, y = ln["x"+j], ln["y"+j]
            left = x < X_SYM
            xx = x if left else 2*X_SYM-x
            if abs(xx - (-871.20+dx)) < .02 and abs(y - 542.07) < .02:
                xx, y = lower
            elif abs(xx - (-6070.66+bx)) < .02 and abs(y - (3777.04+by)) < .02:
                xx, y = upper
            elif mapping.v3 and xx >= 447.0 and y in (1599.78, 1594.50):
                # Central upper chord and short joint stubs, from measured P4 axes.
                # Lower P34 still shares the four idealized support nodes.
                y += 15.0
            elif mapping.v3 and xx < -4900-DX_ARM and y >= 5244.85+DY_ARM:
                # P16 and the repeated 360 / 337 mm tower rows have one rigid datum.
                xx += mapping.tower_shift[0] + DX_ARM
                y += mapping.tower_shift[1] - DY_ARM - .064
            elif mapping.arm_delta_mm and xx < -900+dx:
                # Reopened P6/P7 array transforms show the fixed pitch is referenced
                # from the OUTER end. All posts, braces and the tower translate.
                # The boundary separates the P20 seat (-871.20) and first
                # upright web (-935.57). Neither the pins nor root plates move.
                xx,y=mapping._offset((xx,y))
            else:
                continue
            ln["x"+j], ln["y"+j] = (xx if left else 2*X_SYM-xx), y

def _stringer_id(a, b, sec):
    """Identify longitudinal P12 lines only. Leave treads, drops and the roof untouched."""
    if not (sec == 19 and a[2] == b[2] and a[2] in (50.0, 1300.0)
            and abs(a[0] - b[0]) > .05 and min(a[1], b[1]) > 650.0
            and (a[0] - X_SYM) * (b[0] - X_SYM) > 0):
        return None
    return (-1 if a[0] < X_SYM else 1, a[2])

def _order_baseline_stringers(stairs):
    """Reuse every measured joint once. Never remove a short but distinct connection."""
    by_rail = defaultdict(list)
    for ln in stairs:
        a, b = [tuple(ln[axis+j] for axis in "xyz") for j in ("1", "2")]
        key = _stringer_id(a, b, ln["elem_sec"])
        if key is not None:
            by_rail[key].append((ln, a, b))
    if len(by_rail) != 4:
        raise RuntimeError("P12 needs four complete baseline stringers")
    for (direction, z), rows in by_rail.items():
        if any(u[2] != v[1] for u,v in zip(rows, rows[1:])):
            raise RuntimeError(f"Discontinuous P12 input at side {direction}, z={z}")
        seq = [rows[0][1]] + [row[2] for row in rows]
        if len(set(seq)) != len(seq):
            raise RuntimeError("Repeated P12 source joint")
        seq.sort(key=lambda pt: direction * pt[0])
        for (ln, _, _), a, b in zip(rows, seq, seq[1:]):
            for axis,x,y in zip("xyz", a, b):
                ln[axis+"1"], ln[axis+"2"] = x,y

def _staged_p12(kps,lines):
    """Classify a near-vertical TEMPORARY edge only by its physical tie/drop neighbours.
    This helper is never used to classify an emitted beam or to waive the final graph scan."""
    ties=set();drops=set()
    for i,j,sec,_ in lines:
        if sec!=19:continue
        a,b=kps[i-1],kps[j-1]
        if (a[2]==b[2] and a[2] in (50.,1300.) and abs(a[0]-b[0])<.001 and
                abs(abs(a[1]-b[1])-10.46)<.025):
            drops.add(i if a[1]>b[1]else j)
        if abs(abs(a[2]-b[2])-50)<.001 and abs(a[1]-b[1])<.001 and abs(a[0]-b[0])<.001:
            if a[2]in (50.,1300.) and b[2]in (0.,1350.):ties.add(i)
            if b[2]in (50.,1300.) and a[2]in (0.,1350.):ties.add(j)
    out={}
    for i,j,sec,_ in lines:
        a,b=kps[i-1],kps[j-1]
        if (sec!=19 or a[2]!=b[2] or a[2]not in (50.,1300.)or min(a[1],b[1])<=650 or
             (a[0]-X_SYM)*(b[0]-X_SYM)<=0 or abs(a[0]-b[0])>.05 or abs(a[1]-b[1])>=5):continue
        if not ((i in ties and j in drops)or (j in ties and i in drops)):continue
        if (i in drops)==(j in drops) or (i in ties)==(j in ties):
            raise RuntimeError('Ambiguous near P12 roles')
        sign=-1 if a[0]<X_SYM else 1
        if sign*(b[0]-a[0])<=0:raise RuntimeError('Out-of-order staged P12 station')
        out[i,j]=(sign,a[2])
    if out and (len(out)!=4 or len(set(out.values()))!=4):
        raise RuntimeError('Partial or asymmetric near P12 group')
    return out

def _collapse_stations(points,lines,clashes,drops):
    # Keep the frame tie, the true P13 centre and all its links. Only the artificial top point
    # on the projected centreline may be identified with the fixed tie at this scale.
    aliases={};witness=[]
    for i,j in clashes:
        if (i in drops)==(j in drops):raise RuntimeError('P12 roles not unique')
        moving,anchor=(i,j) if i in drops else (j,i)
        lower=drops[moving];fixed=points[anchor-1];upper=points[moving-1];bottom=points[lower-1]
        d=math.dist(fixed,upper)
        if not (d<=.05 and abs(fixed[0]-bottom[0])<=.05 and fixed[1]-bottom[1]>.6 and
               fixed[2]==upper[2]==bottom[2] and moving not in aliases):
            raise RuntimeError('Projected P12 stations not coincident within 0.05 mm')
        adj=[e for e in lines if moving in e[:2]]
        if len(adj)!=3 or any(e[2]!=19 for e in adj):
            raise RuntimeError('Unexpected P12 top degree')
        aliases[moving]=anchor
        witness.append(dict(temporary=moving,retained=anchor,tread=lower,xyz_mm=fixed,
           projected_mm=upper,measured_tread_mm=bottom,projected_separation_mm=d,link_length_mm=math.dist(fixed,bottom)))
    new=[];edges=set();adj=defaultdict(set)
    for i,j,sec,o in lines:
        a,b=aliases.get(i,i),aliases.get(j,j)
        if a==b:
            if (i,j) not in clashes or sec!=19:raise RuntimeError('Invalid zero span')
            continue
        undirected=tuple(sorted((a,b)))
        if undirected in edges:raise RuntimeError('Duplicate edge after P12 station registration')
        edges.add(undirected);adj[a].add(b);adj[b].add(a);new.append((a,b,sec,o))
    if len(new)+len(clashes)!=len(lines)or set(adj)!=set(range(1,len(points)+1))-set(aliases):
        raise RuntimeError('Unexpected node or element change at P12')
    active=set();queue=[next(iter(adj))]
    while queue:
        a=queue.pop()
        if a in active:continue
        active.add(a);queue.extend(adj[a]-active)
    if set(adj)!=active:raise RuntimeError('Disconnected final P12 assembly')
    for r in witness:
        if r['retained']not in adj[r['tread']]:raise RuntimeError('Tread no longer attached')
    return new,witness

def _fit_rung_connections(kps, lines, rung_count):
    """Keep each tread and every frame tie fixed, place only the top of its short vertical link.
    For regenerated rails a constant 10.46 mm offset would kink the two straight tubes when
    the chord height changes. Use the two extreme fixed frame ties as the reference line.
    This is an FE connection idealisation, not the measured size of a weld.
    """
    staged=_staged_p12(kps,lines)
    rails = defaultdict(list)
    drops = {}
    for i,j,sec,_ in lines:
        a,b = kps[i-1],kps[j-1]
        key = staged.get((i,j)) or _stringer_id(a,b,sec)
        if key is not None:
            rails[key].append((i,j))
        if (sec == 19 and a[2] == b[2] and a[2] in (50.,1300.) and
                abs(a[0]-b[0]) < .001 and abs(abs(a[1]-b[1])-10.46) < .025):
            high,low = (i,j) if a[1] > b[1] else (j,i)
            if high in drops:
                raise RuntimeError("Ambiguous P12 rung link")
            drops[high] = low
    adjusted = list(kps)
    offsets = []
    for key, edges in rails.items():
        ids = [edges[0][0]] + [e[1] for e in edges]
        anchors = [kps[i-1] for i in ids if i not in drops]
        if len(anchors) < 2 or len(ids)-len(anchors) != rung_count:
            raise RuntimeError(f"Missing P12 frame ties or treads at {key}")
        a,b = anchors[0],anchors[-1]
        if abs(a[0]-b[0]) < 1.:
            raise RuntimeError("Invalid P12 frame reference")
        for i in ids:
            if i not in drops:
                continue
            x,_,z = kps[i-1]
            y = a[1]+(x-a[0]) * (b[1]-a[1])/(b[0]-a[0])
            rise = y - kps[drops[i]-1][1]
            if rise <= .6:
                raise RuntimeError(f"Collapsed P12 tread link at {key}")
            adjusted[i-1] = (x,y,z)
            offsets.append(rise)
        for i,j in edges:
            if (i,j)not in staged and math.dist(adjusted[i-1],adjusted[j-1]) <= .6:
                raise RuntimeError(f"Coincident P12 stations at {key}")
    if len(offsets) != 4*rung_count:
        raise RuntimeError("Incomplete P12 link placement")
    meta=dict(method="fit_to_fixed_frame_ties", link_count=len(offsets),
                          min_rise_mm=round(min(offsets),6), max_rise_mm=round(max(offsets),6))
    if staged:
        new,meta["registered_stations"]=_collapse_stations(adjusted,lines,staged,drops)
        lines[:]=new
    return adjusted,meta

def audit_stringers(kps, line_tuples, *, check_shape=True):
    """A connected graph can still contain folded or duplicated ladder runs."""
    staged=_staged_p12(kps,line_tuples) if not check_shape else {}
    by_rail = defaultdict(list)
    for i,j,sec,_ in line_tuples:
        a,b = kps[i-1], kps[j-1]
        key = staged.get((i,j)) or _stringer_id(a,b,sec)
        if key is not None:
            by_rail[key].append((i,j,a,b))
    if len(by_rail) != 4:
        raise RuntimeError(f"Expected 4 P12 stringers, found {len(by_rail)}")
    checks = []
    for (direction,z), rows in sorted(by_rail.items()):
        ids = [rows[0][0]] + [row[1] for row in rows]
        if len(set(ids)) != len(ids) or any(r[1] != s[0] for r,s in zip(rows,rows[1:])):
            raise RuntimeError(f"Disconnected or repeated P12 joint at {direction}, {z}")
        if any(direction*(b[0]-a[0]) <= 0 for _,_,a,b in rows):
            raise RuntimeError(f"Folded P12 run at {direction}, {z}")
        length = sum(math.dist(a,b) for _,_,a,b in rows)
        chord = math.dist(rows[0][2], rows[-1][3])
        if not math.isfinite(length) or (check_shape and length - chord > 2.0):
            raise RuntimeError(f"P12 path departs from centreline by {length-chord:.3f} mm in length")
        checks.append(dict(side="L" if direction < 0 else "R", z_mm=z, segments=len(rows),
                           length_mm=round(length,6), chord_mm=round(chord,6), reverse_count=0))
    return checks

def build_spliced_wireframe(
    n1: int, n2: int, csv_path: Path = BASELINE_CSV, measured_web_override: bool = False,
    *, chord_bh: tuple = (70., 70., 70., 70.), arm_delta_mm: float = 0.,
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int, int]], List[Tuple[float, float]], int]:
    """Return (keypoints, lines[(kp1, kp2, elem_sec, kori)], left_rungs[(x, y)], n_steps)."""
    if not (2 <= n1 <= 7 and 3 <= n2 <= 7):
        raise ValueError(f"Unsupported bay counts (n1={n1}, n2={n2}); allowed n1 in [2..7], n2 in [3..7].")

    dn1 = n1 - 4
    dn2 = n2 - 5
    dx_l1 = -525.0 * dn1
    dx_r1 = +525.0 * dn1
    dx_l2 = dx_l1 - DX_ARM * dn2
    dy_2 = +DY_ARM * dn2

    all_base = _load_baseline_lines(csv_path)
    frame_lines = [ln for ln in all_base if not _is_stair_line(ln)]
    stair_lines = [ln for ln in all_base if _is_stair_line(ln)]

    # 1. Splice mid-span dN1 symmetrically around X_SYM = 3277.5
    if dn1 > 0:
        frame_lines = _splice_x_band(
            frame_lines, 2227.5, 3277.5, dn1, DX_MID, 0.0,
            left_shift_per_bay=(-525.0, 0.0), right_shift_per_bay=(+525.0, 0.0), bay_grow_dir=+1,
        )
    elif dn1 < 0:
        k = -dn1
        frame_lines = _splice_x_band(
            frame_lines, 2227.5, 2227.5 + DX_MID * k, dn1, DX_MID, 0.0,
            left_shift_per_bay=(-525.0, 0.0), right_shift_per_bay=(+525.0, 0.0), bay_grow_dir=+1,
        )

    # 2. Splice left inclined arm dN2
    if dn2 > 0:
        frame_lines = _splice_x_band(
            frame_lines, -3007.26 + dx_l1, -1971.41 + dx_l1, dn2, DX_ARM, DY_ARM,
            left_shift_per_bay=(-DX_ARM, +DY_ARM), right_shift_per_bay=(0.0, 0.0), bay_grow_dir=-1,
        )
    elif dn2 < 0:
        k = -dn2
        frame_lines = _splice_x_band(
            frame_lines, -1971.41 - DX_ARM * k + dx_l1, -1971.41 + dx_l1, dn2, DX_ARM, DY_ARM,
            left_shift_per_bay=(-DX_ARM, +DY_ARM), right_shift_per_bay=(0.0, 0.0), bay_grow_dir=-1,
        )

    # 3. Splice right inclined arm dN2
    if dn2 > 0:
        frame_lines = _splice_x_band(
            frame_lines, 8526.41 + dx_r1, 9562.26 + dx_r1, dn2, DX_ARM, DY_ARM,
            left_shift_per_bay=(0.0, 0.0), right_shift_per_bay=(+DX_ARM, +DY_ARM), bay_grow_dir=+1,
        )
    elif dn2 < 0:
        k = -dn2
        frame_lines = _splice_x_band(
            frame_lines, 8526.41 + dx_r1, 8526.41 + DX_ARM * k + dx_r1, dn2, DX_ARM, DY_ARM,
            left_shift_per_bay=(0.0, 0.0), right_shift_per_bay=(+DX_ARM, +DY_ARM), bay_grow_dir=+1,
        )

    # 4. Tie both the transverse members and the shells to one CAD array.
    mapping = StairMapping(n1, n2, chord_bh, arm_delta_mm=arm_delta_mm)
    _map_frame_endpoints(frame_lines, mapping)
    left_rungs = mapping.rungs()
    n_steps = len(left_rungs) - 1
    if not arm_delta_mm and dn2 == 0 and abs(chord_bh[1] - 70.0) < 1e-6:
        new_stair_lines = []
        for ln in stair_lines:
            dx_s = dx_l1 if ln["x1"] < X_SYM else dx_r1
            item = _shift_line(ln, dx_s, 0.0)
            # Both the ninth rung and its two stringer joints had a 10 mm digit error.
            for j in ("1", "2"):
                if abs(ln["x"+j] + 4322.05) < .005:
                    item["x"+j] = -4332.05 + dx_l1
                elif abs(ln["x"+j] - 10877.05) < .005:
                    item["x"+j] = 10887.05 + dx_r1
            new_stair_lines.append(item)
        _order_baseline_stringers(new_stair_lines)
    else:
        # Collect exact tie-stub endpoints on Z=50 (left arm) from spliced frame_lines
        tie_pts_l: List[Tuple[float, float]] = []
        for ln in frame_lines:
            if ln["x1"] < X_SYM and ln["x2"] < X_SYM and ln["y1"] < 4200.0 + dy_2:
                for x, y, z in [(ln["x1"], ln["y1"], ln["z1"]), (ln["x2"], ln["y2"], ln["z2"])]:
                    if abs(z - 50.0) < 0.8 and x < -700.0 + dx_l1:
                        tie_pts_l.append((x, y))

        new_stair_lines = []
        drop_h = 10.46

        for side in (1, 2):  # 1=left, 2=right (mirror around X_SYM)
            def _mx(x_val: float) -> float:
                return x_val if side == 1 else (2.0 * X_SYM - x_val)

            # Build stringer node sequence along Z=50 and Z=1300
            str_pts: List[Tuple[float, float]] = list(tie_pts_l)
            for idx, (rx, ry) in enumerate(left_rungs):
                top_y = ry + drop_h
                str_pts.append((rx, top_y))
                mx = _mx(rx)
                # Vertical drops from stringer down to rung (SEC 19)
                new_stair_lines.append({"x1": mx, "y1": ry, "z1": 50.0, "x2": mx, "y2": top_y, "z2": 50.0, "elem_sec": 19, "kori": 0})
                new_stair_lines.append({"x1": mx, "y1": ry, "z1": 1300.0, "x2": mx, "y2": top_y, "z2": 1300.0, "elem_sec": 19, "kori": 0})
                # Transverse stair rung (top 2 rungs SEC 19, rest SEC 13, matching baseline)
                rung_sec = 19 if idx >= n_steps - 1 else 13
                new_stair_lines.append({"x1": mx, "y1": ry, "z1": 50.0, "x2": mx, "y2": ry, "z2": 1300.0, "elem_sec": rung_sec, "kori": 0})

            # Retain every distinct station that will also survive the keypoint merge at fixed Z.
            str_pts.sort(key=lambda p: -p[0])
            dedup: List[Tuple[float, float]] = []
            for p in str_pts:
                if not dedup or (p[0]-dedup[-1][0])**2 + (p[1]-dedup[-1][1])**2 > 0.6 ** 2:
                    dedup.append(p)
            for p1, p2 in zip(dedup, dedup[1:]):
                mx1, mx2 = _mx(p1[0]), _mx(p2[0])
                for z_val in (50.0, 1300.0):
                    new_stair_lines.append({
                        "x1": mx1, "y1": p1[1], "z1": z_val,
                        "x2": mx2, "y2": p2[1], "z2": z_val,
                        "elem_sec": 19, "kori": 0,
                    })

    combined = frame_lines + new_stair_lines

    # Optional B-Rep measured oblique-section override for Truss-1 diagonals 7-1748 (27 deg) & 5-1603 (12 deg)
    if measured_web_override:
        x_t1_lo = -700.0 + dx_l1
        x_t1_hi = 7300.0 + dx_r1
        for ln in combined:
            if ln["elem_sec"] == 13:
                dx = abs(ln["x2"] - ln["x1"])
                dy = abs(ln["y2"] - ln["y1"])
                dz = abs(ln["z2"] - ln["z1"])
                if dz < 1.0 and dy > 100.0 and min(ln["x1"], ln["x2"]) > x_t1_lo and max(ln["x1"], ln["x2"]) < x_t1_hi:
                    ratio = dx / dy
                    if 0.45 < ratio < 0.56:
                        ln["elem_sec"] = 21  # 7-方管50x50x5x1748 (27 deg oblique section)
                    elif 0.17 < ratio < 0.26:
                        ln["elem_sec"] = 22  # 5-方管50x50x5-1603 (12 deg oblique section)

    # 5. Deduplicate keypoints within 0.5 mm and deduplicate identical lines
    kps: List[Tuple[float, float, float]] = []
    grid: Dict[Tuple[int, int, int], List[int]] = defaultdict(list)

    def _get_kp(x: float, y: float, z: float) -> int:
        gx, gy, gz = int(round(x / 1.0)), int(round(y / 1.0)), int(round(z / 1.0))
        for dx_g in (-1, 0, 1):
            for dy_g in (-1, 0, 1):
                for dz_g in (-1, 0, 1):
                    for kid in grid.get((gx + dx_g, gy + dy_g, gz + dz_g), ()):
                        kx, ky, kz = kps[kid - 1]
                        if (kx - x) ** 2 + (ky - y) ** 2 + (kz - z) ** 2 <= 0.6 ** 2:
                            return kid
        kps.append((x, y, z))
        kid = len(kps)
        grid[(gx, gy, gz)].append(kid)
        return kid

    line_tuples: List[Tuple[int, int, int, int]] = []
    seen_edges = set()
    for ln in combined:
        k1 = _get_kp(ln["x1"], ln["y1"], ln["z1"])
        k2 = _get_kp(ln["x2"], ln["y2"], ln["z2"])
        if k1 == k2:
            continue
        edge = (min(k1, k2), max(k1, k2))
        if edge in seen_edges:
            continue
        seen_edges.add(edge)
        line_tuples.append((k1, k2, ln["elem_sec"], ln["kori"]))

    # 6. Mandatory graph connectivity check (BFS)
    adj: Dict[int, List[int]] = defaultdict(list)
    for k1, k2, _, _ in line_tuples:
        adj[k1].append(k2)
        adj[k2].append(k1)
    visited = set()
    comps = 0
    for kid in range(1, len(kps) + 1):
        if kid not in visited and kid in adj:
            comps += 1
            q = deque([kid])
            visited.add(kid)
            while q:
                cur = q.popleft()
                for nxt in adj[cur]:
                    if nxt not in visited:
                        visited.add(nxt)
                        q.append(nxt)
    if comps != 1:
        raise RuntimeError(f"Wireframe for ({n1},{n2}) has {comps} disconnected components (expected 1)!")

    # The raw graph retains 10.46 mm temporary links for native stair re-registration.
    audit_stringers(kps, line_tuples, check_shape=False)
    return kps, line_tuples, left_rungs, n_steps

def generate_apdl_macro(params: ApdlDesignParams, out_mac: Path, csv_path: Path = BASELINE_CSV,
                        *, native_stair=None, assembly_map=None) -> dict:
    p = params.resolved()
    dn1 = p.n1 - 4
    dn2 = p.n2 - 5
    from fixed_span import check_delta, inner_bay_bounds, map_mid, layout_spec
    delta=p.inner_delta_mm
    check_delta(p.n1,p.n2,delta)
    dx_l1 = -525.0 * dn1 - delta
    dx_r1 = +525.0 * dn1 + delta
    arm_x = p.arm_delta_mm*45/53
    arm_y = p.arm_delta_mm*28/53
    dx_l2 = dx_l1 - DX_ARM * dn2 - arm_x
    dx_r2 = dx_r1 + DX_ARM * dn2 + arm_x
    dy_2 = +DY_ARM * dn2 + arm_y

    x_pin_l = 1177.5 + dx_l1  # == X_SYM - 525 * n1
    x_pin_r = 5377.5 + dx_r1  # == X_SYM + 525 * n1
    l_span_mm = x_pin_r - x_pin_l
    l_cant_mm = BASE_CANT_BREP_MM + DX_ARM * dn2 + arm_x
    l_cant_nom_mm = BASE_CANT_NOM_MM + DX_ARM * dn2 + arm_x
    veh_len_mm = BASE_LEN_MM + 2*delta + DX_MID * dn1 + 2.0 * (DX_ARM * dn2 + arm_x)
    wind_anet = 18.38 * (veh_len_mm / BASE_LEN_MM)

    mapping = stair_mapping(p)
    dx_t, dy_t = mapping.tower_shift
    kps, line_tuples, left_rungs, n_steps = build_spliced_wireframe(
        p.n1, p.n2, csv_path, measured_web_override=p.measured_web_override, chord_bh=mapping.chord_bh,arm_delta_mm=p.arm_delta_mm
    )

    if native_stair is not None:
        # Isolated coordinate sensitivity run. Never selected by the ordinary generator/cache.
        raise ValueError("仅支持当前标准材料和名义命令流预检。")
        mapping, kps, left_rungs = remap_native(native_stair, p, mapping, kps, line_tuples)

    # Verify all 4 pin support keypoints exist within 0.5 mm
    if delta:
        # Physical coordinates must change before keypoint creation, mesh, CERIG and pressure selection.
        inner_lo, inner_hi = inner_bay_bounds(p.n1)
        kps=[(map_mid(x,delta,p.n1),y,z) for x,y,z in kps]
        left_rungs=mapping.rungs()
        line_tuples=[(i,j,23 if sec==21 and inner_lo < abs((kps[i-1][0]+kps[j-1][0])/2-X_SYM) < inner_hi+delta else sec,ori)
                     for i,j,sec,ori in line_tuples]
    if assembly_map is not None:
        if native_stair is not None:
            raise ValueError("Do not combine the legacy stair replay and the assembly mapping")
        mapping, kps, line_tuples = assembly_map.apply(p, mapping, kps, line_tuples)
        left_rungs = mapping.rungs()
        dx_t, dy_t = mapping.tower_shift
    rail_seats = {"method": "measured_baseline"}
    if assembly_map is not None or p.arm_delta_mm or dn2 != 0 or abs(mapping.chord_bh[1]-70.) >= 1e-6:
        kps, rail_seats = _fit_rung_connections(kps, line_tuples, len(left_rungs))
    rail_checks = audit_stringers(kps, line_tuples)
    unused_p12={q["temporary"]for q in rail_seats.get("registered_stations",[])}
    # Keep P35 deck discretisation tied to its own origin. Use measured hanger
    # positions only for the four load-transfer points and their BC selections.
    support_l,support_r,seat_y=x_pin_l,x_pin_r,4979.86+dy_2
    if assembly_map is not None and hasattr(assembly_map,"measured_seats"):
        support_l,support_r,seat_y=assembly_map.measured_seats()
    pin_targets = [
        (support_l, 0.0, 0.0), (support_r, 0.0, 0.0),
        (support_l, 0.0, 1350.0), (support_r, 0.0, 1350.0),
    ]
    for pt in pin_targets:
        d_min = min(math.dist(pt, kp) for kp in kps)
        if d_min > 0.5:
            raise RuntimeError(f"Pin support target {pt} missing in ({p.n1},{p.n2}) wireframe (min dist={d_min:.2f} mm)!")

    # Mid-span crossbeams for Part 35
    if dn1 == 0:
        mid_xb = [
            -506.08, 51.49, 607.50, 1177.50, 1702.49,
            2227.50, 2752.49, 3277.50, 3802.49, 4327.50,
            4852.49, 5377.50, 5947.50, 6503.35, 7060.92,
        ]
    else:
        x_pin_l0 = X_SYM - 525.0 * p.n1
        x_pin_r0 = X_SYM + 525.0 * p.n1
        mid_xb = [
            x_pin_l0 - 1683.58, x_pin_l0 - 1126.01, x_pin_l0 - 570.0, x_pin_l0,
        ] + [x_pin_l0 + 525.0 * k for k in range(1, 2 * p.n1 + 1)] + [
            x_pin_r0 + 570.0, x_pin_r0 + 1125.85, x_pin_r0 + 1683.42,
        ]

    if delta: mid_xb=[map_mid(x,delta,p.n1) for x in mid_xb]
    p35_x_lo = x_pin_l - 1870.0
    p35_x_hi = x_pin_r + 1870.0
    p35_len = p35_x_hi - p35_x_lo
    patch35_x1 = x_pin_l - 385.0
    patch35_x2 = x_pin_l - 185.0
    p35x = [p35_x_lo] + mid_xb[:3] + [patch35_x1, patch35_x2] + mid_xb[3:] + [p35_x_hi]

    offsets={}
    if assembly_map is not None and hasattr(assembly_map,"route_chords"):
        line_tuples,offsets=assembly_map.route_chords(p,kps,line_tuples)
    # Group lines by (elem_sec, kori) for compact LATT + LMESH
    grouped: Dict[Tuple[int, int], List[int]] = defaultdict(list)

    lines_out: List[str] = []
    w = lines_out.append

    w("! ==============================================================================")
    w(f"! JC-GD-NG Parametric Variable-Bay APDL Macro: N1={p.n1} (rail={l_span_mm:.0f}mm), N2={p.n2} (L'={l_cant_mm:.0f}mm)")
    w(f"! Material={p.material}, Upper={p.upper_b}x{p.upper_h}x{p.upper_t}, Lower={p.lower_b}x{p.lower_h}x{p.lower_t}")
    w(f"! LiveTotal={p.live_total_n:.2f}N (Mid={p.live_mid_n:.2f}N, End={p.live_end_n:.2f}N/side), Wind={p.wind_q_pa:.1f}Pa")
    if native_stair is not None:
        w("! RESEARCH ONLY: P13/P20 centres and P18 midsurface from the reopened copy")
        w(f"! CAD evidence SHA256 {mapping.source_sha}")
    if assembly_map is not None:
        w("! RESEARCH ONLY - CAD anchor replay. Tower feet and deck connections require independent review.")
        w(f"! CAD snapshot {assembly_map.identity}")
    w("! Unit System (STRICT LOCK): mm - N - MPa - tonne - s (Consistent SI-mm)")
    w("! ==============================================================================")
    w("FINISH")
    w("/CLEAR,NOSTART")
    w("/NOPR")
    w("/PREP7")
    w("")
    w("! --- [1] DESIGN PARAMETERS ---")
    w(f"N1_BAYS = {p.n1}")
    w(f"N2_BAYS = {p.n2}")
    if p.arm_delta_mm:w(f"ARM_RESID_MM = {p.arm_delta_mm:.8f}")
    w(f"L_SPAN_MM = {l_span_mm:.2f}")
    w(f"L_CANT_MM = {l_cant_mm:.2f}")
    w(f"L_CANT_NOM_MM = {l_cant_nom_mm:.2f}")
    w(f"UPPER_B = {p.upper_b:.3f}")
    w(f"UPPER_H = {p.upper_h:.3f}")
    w(f"UPPER_T = {p.upper_t:.3f}")
    w(f"LOWER_B = {p.lower_b:.3f}")
    w(f"LOWER_H = {p.lower_h:.3f}")
    w(f"LOWER_T = {p.lower_t:.3f}")
    w(f"COL70_B = 70.0")
    w(f"COL70_H = 70.0")
    w(f"COL70_T = {p.col70_t:.3f}")
    w(f"WEB_B = 50.0")
    w(f"WEB_H = 50.0")
    w(f"WEB_T = {p.web_t:.3f}")
    w(f"TOWER_B = 50.0")
    w(f"TOWER_H = 50.0")
    w(f"TOWER_T = {p.tower_t:.3f}")
    w(f"T_PLATE_MID = {p.t_plate_mid:.3f}")
    w(f"T_PLATE_INC = {p.t_plate_inc:.3f}")
    w(f"T_PLATE_KICK = {p.t_plate_kick:.3f}")
    w(f"PLATE_MAT_RATIO = {p.plate_mat_ratio:.5f}")
    w("T_PLATE_END = 4.0")
    # Explicit cards do not resize the independent MASS21 end covers.
    # Preserve the density-triggered coupling only for legacy inputs.
    if p.material_profile is None:
        w("*IF,PLATE_MAT_RATIO,LT,0.50,THEN")
        w("    T_PLATE_END = T_PLATE_MID")
        w("*ENDIF")
    w(f"PORTAL_TF = {p.portal_tf:.3f}")
    w(f"PORTAL_TW = {p.portal_tw:.3f}")
    w(f"GUARD_B = {p.guard_b:.3f}")
    w(f"GUARD_T = {p.guard_t:.3f}")
    w(f"FLANGE_T = {p.flange_t:.3f}")
    w(f"BC_MODE = {p.bc_mode}")
    w(f"MESH_ESIZE = {p.mesh_esize:.2f}")
    w(f"DECK_ESIZE = {p.deck_esize:.2f}")
    w(f"TRUSS_E = {p.truss_e:.2f}")
    w(f"TRUSS_NU = {p.truss_nu:.4f}")
    w(f"TRUSS_RHO = {p.truss_rho:.6E}")
    w(f"GUARD_E = {p.guard_e:.2f}")
    w(f"GUARD_NU = {p.guard_nu:.4f}")
    w(f"GUARD_RHO = {p.guard_rho:.6E}")
    w(f"PORTAL_RHO = {p.portal_rho:.6E}")
    w("GRAV_Y = 9806.65")
    w(f"LIVE_MID_N = {p.live_mid_n:.3f}")
    w(f"LIVE_END_N = {p.live_end_n:.3f}")
    w(f"WIND_Q_PA = {p.wind_q_pa:.3f}")
    w("WIND_CX = 1.30")
    w(f"WIND_ANET = {wind_anet:.4f}")
    w(f"F_STAND_N = {p.f_stand_n:.2f}")
    w(f"DO_MODAL = {p.do_modal}")
    w(f"MODAL_PRESTRESS = {p.modal_prestress}")
    w(f"DO_FATIGUE = {p.do_fatigue}")
    w(f"FAT_WORK_CLASS = {p.fat_work_class}")
    tensile = 310.0 if p.truss_is_aluminum else 490.0
    if p.material_profile:
        raise ValueError("仅支持当前标准材料和名义命令流预检。")
        cards = resolve_profile(p.material_profile)
        tensile = cards["truss"]["tensileStrengthMpa"]
    w(f"FAT_SIGMA_B = {tensile:.1f}")
    w("FAT_DS2E6_K3 = 80.0")
    w("FAT_DS2E6_K4 = 56.0")
    w("FAT_M_SLOPE = 3.0")
    w(f"DO_PNG = {p.do_png}")
    w("")
    w("! --- [2] ELEMENT TYPES, MATERIALS & PARAMETRIC SECTIONS ---")
    w("ET,1,BEAM188")
    w("KEYOPT,1,3,2")
    w("ET,2,MASS21")
    w("KEYOPT,2,3,2")
    w("MP,EX,1,TRUSS_E")
    w("MP,PRXY,1,TRUSS_NU")
    w("MP,DENS,1,TRUSS_RHO")
    w("MP,EX,2,GUARD_E")
    w("MP,PRXY,2,GUARD_NU")
    w("MP,DENS,2,GUARD_RHO")
    w("ET,3,SHELL181")
    w("KEYOPT,3,3,2")
    w("DK_IS_AL = 0")
    w("*IF,PLATE_MAT_RATIO,LT,0.50,THEN")
    w("    DK_IS_AL = 1")
    w("    DK_EX = 70000.0")
    w("    DK_NU = 0.33")
    w("    DK_ALLOW = 120.0")
    w("*ELSE")
    w("    DK_EX = 206000.0")
    w("    DK_NU = 0.28")
    w("    DK_ALLOW = 239.9")
    w("*ENDIF")
    w("DK_RHO = 7.85E-9*PLATE_MAT_RATIO")
    if p.material_profile:
        plate = cards["plate"]
        w(f"DK_EX = {plate['elasticModulusMpa']:.3f}")
        w(f"DK_NU = {plate['poissonRatio']:.6f}")
        w(f"DK_ALLOW = {plate['allowableComboAMpa']:.3f}")
        w(f"DK_RHO = {plate['densityKgPerM3'] * 1e-12:.9E}")
    w("MP,EX,3,DK_EX")
    w("MP,PRXY,3,DK_NU")
    w("MP,DENS,3,DK_RHO")
    w("SECTYPE,31,SHELL,,DK_MID35")
    w("SECDATA,T_PLATE_MID,3,0,5")
    w("SECTYPE,32,SHELL,,DK_STEP17")
    w("SECDATA,T_PLATE_INC,3,0,5")
    w("SECTYPE,33,SHELL,,DK_LAND11")
    w("SECDATA,T_PLATE_INC,3,0,5")
    w("SECTYPE,34,SHELL,,DK_TOP16")
    platform_mm = (p.material_profile or {}).get("p16_mm")
    w(f"SECDATA,{platform_mm:.3f},3,0,5" if platform_mm else "SECDATA,T_PLATE_INC,3,0,5")
    w("SECTYPE,35,SHELL,,DK_TRAN18")
    w("SECDATA,T_PLATE_INC,3,0,5")
    w("SECTYPE,11,BEAM,HREC")
    w("SECDATA,UPPER_H,UPPER_B,UPPER_T,UPPER_T,UPPER_T,UPPER_T")
    w("SECTYPE,12,BEAM,HREC")
    w("SECDATA,LOWER_H,LOWER_B,LOWER_T,LOWER_T,LOWER_T,LOWER_T")
    for sid,(oy,oz) in sorted(offsets.items()):
        w(f"SECTYPE,{sid},BEAM,HREC")
        if sid in (112,212):
            w("SECDATA,LOWER_H,LOWER_B,LOWER_T,LOWER_T,LOWER_T,LOWER_T")
        elif sid in (113,213):
            w("SECDATA,WEB_B,WEB_H,WEB_T,WEB_T,WEB_T,WEB_T")
        else:
            raise ValueError("Unsupported transverse offset")
        w(f"SECOFFSET,USER,{oy:.5f},{oz:.5f}")
    w("SECTYPE,13,BEAM,HREC")
    w("SECDATA,WEB_B,WEB_H,WEB_T,WEB_T,WEB_T,WEB_T")
    w("SECTYPE,14,BEAM,HREC")
    w("SECDATA,TOWER_B,TOWER_H,TOWER_T,TOWER_T,TOWER_T,TOWER_T")
    w("SECTYPE,15,BEAM,HREC")
    w("SECDATA,GUARD_B,GUARD_B,GUARD_T,GUARD_T,GUARD_T,GUARD_T")
    w("SECTYPE,16,BEAM,RECT")
    w("SECDATA,230.0,230.0")
    w("SECTYPE,17,BEAM,RECT")
    w("SECDATA,210.0,190.0")
    w("SECTYPE,18,BEAM,HREC")
    w("SECDATA,COL70_B,COL70_H,COL70_T,COL70_T,COL70_T,COL70_T")
    w("SECTYPE,19,BEAM,HREC")
    w("SECDATA,50.0,50.0,5.0,5.0,5.0,5.0")
    # Measured oblique-prism sections for Truss-1 diagonals (local y = in-plane shrunken, local z = global Z = 50 mm)
    w(f"SECTYPE,21,BEAM,HREC")
    w(f"SECDATA,{50.0 * COS_27:.3f},50.000,{p.web_t:.3f},{p.web_t:.3f},{p.web_t * COS_27:.3f},{p.web_t * COS_27:.3f}")
    if delta and p.measured_web_override:
        co=math.cos(math.atan2(.781771640551496*(1+delta/1050.),1.53431323465237))
        w("SECTYPE,23,BEAM,HREC")
        w(f"SECDATA,{50*co:.9f},50,{p.web_t},{p.web_t},{p.web_t*co:.9f},{p.web_t*co:.9f}")
    w(f"SECTYPE,22,BEAM,HREC")
    w(f"SECDATA,{50.0 * COS_12:.3f},50.000,{p.web_t:.3f},{p.web_t:.3f},{p.web_t * COS_12:.3f},{p.web_t * COS_12:.3f}")
    w("")
    w(f"! --- [3] PARAMETRIC 3D TRUSS WIREFRAME ({len(kps)-len(unused_p12)} KPs, {len(line_tuples)} active lines) ---")
    for kid, (kx, ky, kz) in enumerate(kps, start=1):
        if kid in unused_p12: continue
        w(f"K,{kid},{kx:.3f},{ky:.3f},{kz:.3f}")
    w(f"K,10003,{-51126.94 + dx_r1:.2f},100000.0,0.0")
    w(f"K,10004,{57670.02 + dx_l1:.2f},100000.0,0.0")
    w("ALLSEL,ALL")

    for lid, (k1, k2, esec, kori) in enumerate(line_tuples, start=1):
        w(f"L,{k1},{k2}")
        grouped[(esec, kori)].append(lid)

    w("")
    w("! --- [4] EXACT DOMAIN ATTRIBUTES & BEAM188 MESHING ---")
    roof=assembly_map.roof_report() if assembly_map is not None and hasattr(assembly_map,"roof_report") else {}
    if roof.get("plates"):
        # Local line sizes limit shell-to-beam longitudinal interpolation at the top platform.
        w("LSEL,NONE")
        roof_lines=[]
        for lid,(i,j,sec,_) in enumerate(line_tuples,1):
            if sec!=14:continue
            a,b=kps[i-1],kps[j-1]
            if any(abs(a[1]-r["beam_y_mm"])<.03 and abs(b[1]-r["beam_y_mm"])<.03 and
                   max(abs(a[0]-r["x_outer_mm"]),abs(b[0]-r["x_outer_mm"]))<950.1 for r in roof["plates"].values()):
                w(f"LSEL,A,LINE,,{lid}")
                roof_lines.append(lid)
        if len(roof_lines)!=34:raise ValueError("P16 roof line inventory changed: "+str(len(roof_lines)))
        roof["roof_lines"]=roof_lines
        w(f"LESIZE,ALL,{roof['mesh_mm']:.2f}")
        w("ALLSEL,ALL")
    for (esec, kori), lids in sorted(grouped.items()):
        mat_id = 2 if esec == 15 else 1
        w("LSEL,NONE")
        # Compress contiguous ID runs into LSEL,A,LINE,,a,b
        i = 0
        while i < len(lids):
            a = lids[i]
            b = a
            while i + 1 < len(lids) and lids[i + 1] == b + 1:
                i += 1
                b = lids[i]
            if a == b:
                w(f"LSEL,A,LINE,,{a}")
            else:
                w(f"LSEL,A,LINE,,{a},{b}")
            i += 1
        if kori > 0:
            w(f"LATT,{mat_id},1,1,,{kori},,{esec}")
        else:
            w(f"LATT,{mat_id},1,1,,,,{esec}")
        w("ESIZE,MESH_ESIZE")
        w("LMESH,ALL")
    w("ALLSEL,ALL")

    # Domain element components directly from exact SEC numbers
    for sec_id, cm_name in [
        (11, "DOM_G1_UPPER"),
        (12, "DOM_G2_LOWER"),
        (18, "DOM_G2_COL70"),
        (13, "DOM_G3_WEB50"),
        (19, "DOM_G3_FIXED"),
        (14, "DOM_G4_TOWER50"),
        (15, "DOM_GUARD30"),
        (16, "DOM_FLANGE1"),
        (17, "DOM_FLANGE2"),
    ]:
        w(f"ESEL,S,SEC,,{sec_id}")
        if sec_id in (12,13):
            for sid in sorted(offsets):
                if sid % 100 == sec_id:
                    w(f"ESEL,A,SEC,,{sid}")
        if sec_id == 13:
            w("ESEL,A,SEC,,21")
            w("ESEL,A,SEC,,22")
            if delta and p.measured_web_override: w("ESEL,A,SEC,,23")
        w(f"CM,{cm_name},ELEM")
    w("ALLSEL,ALL")
    w("")

    w("! --- [5] PARAMETRIC IN-PLACE SHELL181 WALKWAY PLATES + RESIDUAL MASS21 ---")
    w("ESEL,S,TYPE,,1")
    w("NSLE,S")
    w("CM,ND_BEAM_ALL,NODE")
    w(f"M_PLATE_END_T = 0.013015*(T_PLATE_END/4.0)")
    w(f"M_RES_INC_T = {0.04772 * ((p.n2 + p.arm_delta_mm/1220.) / 5.0):.5f}*(T_PLATE_KICK/4.0)*PLATE_MAT_RATIO")
    w("*IF,M_RES_INC_T,LT,0.0001,THEN")
    w("    M_RES_INC_T = 0.0001")
    w("*ENDIF")

    # Beam node pools shifted parametrically
    w("CMSEL,S,ND_BEAM_ALL")
    w(f"NSEL,R,LOC,X,{-530.0 + dx_l1:.2f},{7087.0 + dx_r1:.2f}")
    w("NSEL,R,LOC,Y,420.0,490.0")
    w("NSEL,R,LOC,Z,40.0,1310.0")
    w("CM,ND_DECK_MID,NODE")
    w("*GET,N_DECK_MID,NODE,0,COUNT")

    w("CMSEL,S,ND_BEAM_ALL")
    w(f"NSEL,R,LOC,X,{-6035.0 + dx_l2:.2f},{-750.0 + dx_l1:.2f}")
    w(f"NSEL,R,LOC,Y,700.0,{4050.0 + dy_2:.2f}")
    w("NSEL,U,LOC,Z,56.0,1294.0")
    w("NSEL,U,LOC,Z,-10.0,44.0")
    w("NSEL,U,LOC,Z,1306.0,1400.0")
    w("CM,ND_DECK_LINC,NODE")
    w("*GET,N_DECK_LINC,NODE,0,COUNT")

    w("CMSEL,S,ND_BEAM_ALL")
    w(f"NSEL,R,LOC,X,{7305.0 + dx_r1:.2f},{12590.0 + dx_r2:.2f}")
    w(f"NSEL,R,LOC,Y,700.0,{4050.0 + dy_2:.2f}")
    w("NSEL,U,LOC,Z,56.0,1294.0")
    w("NSEL,U,LOC,Z,-10.0,44.0")
    w("NSEL,U,LOC,Z,1306.0,1400.0")
    w("CM,ND_DECK_RINC,NODE")
    w("*GET,N_DECK_RINC,NODE,0,COUNT")

    w("CMSEL,S,ND_BEAM_ALL")
    w(f"NSEL,R,LOC,X,{-6155.0 + dx_l2:.2f},{-4970.0 + dx_l2:.2f}")
    if assembly_map is not None and hasattr(assembly_map,"measured_seats"):
        w(f"NSEL,R,LOC,Y,{seat_y-.08:.4f},{seat_y+.08:.4f}")
    else:
        w(f"NSEL,R,LOC,Y,{seat_y-14.86:.2f},{seat_y+15.14:.2f}")
    w("CM,ND_PLAT_LEFT,NODE")
    w("*GET,N_PLAT_LEFT,NODE,0,COUNT")

    w("CMSEL,S,ND_BEAM_ALL")
    w(f"NSEL,R,LOC,X,{11525.0 + dx_r2:.2f},{12710.0 + dx_r2:.2f}")
    if assembly_map is not None and hasattr(assembly_map,"measured_seats"):
        w(f"NSEL,R,LOC,Y,{seat_y-.08:.4f},{seat_y+.08:.4f}")
    else:
        w(f"NSEL,R,LOC,Y,{seat_y-14.86:.2f},{seat_y+15.14:.2f}")
    w("CM,ND_PLAT_RIGHT,NODE")
    w("*GET,N_PLAT_RIGHT,NODE,0,COUNT")

    w("CMSEL,S,ND_BEAM_ALL")
    w("NSEL,R,LOC,Y,448.0,460.0")
    w(f"NSEL,R,LOC,X,{-520.0 + dx_l1:.2f},{7080.0 + dx_r1:.2f}")
    w("NSEL,R,LOC,Z,55.0,1295.0")
    w("CM,ND_BM_MID,NODE")

    w("CMSEL,S,ND_BEAM_ALL")
    w(f"NSEL,R,LOC,Y,{7038.0 + dy_t:.2f},{7052.0 + dy_t:.2f}")
    w(f"NSEL,R,LOC,X,{-6070.0 + dx_t:.2f},{-5090.0 + dx_t:.2f}")
    w("CM,ND_BM_TOPL,NODE")

    w("CMSEL,S,ND_BEAM_ALL")
    w(f"NSEL,R,LOC,Y,{7038.0 + dy_t:.2f},{7052.0 + dy_t:.2f}")
    w(f"NSEL,R,LOC,X,{11645.0 - dx_t:.2f},{12625.0 - dx_t:.2f}")
    w("CM,ND_BM_TOPR,NODE")

    w("ALLSEL,ALL")
    w(f"X_SYM = {X_SYM:.2f}")
    w("MSHAPE,0,2D")
    w("MSHKEY,1")
    w("ESIZE,DECK_ESIZE")

    # [5.1] Part 35 Mid Horizontal Walkway Plate
    w(f"! [5.1] PART 35 MID WALKWAY ({p35_len:.1f} x 1270 mm, {len(mid_xb)} crossbeams)")
    w(f"*DIM,MID_XB,ARRAY,{len(mid_xb)}")
    for idx, xv in enumerate(mid_xb, start=1):
        w(f"MID_XB({idx}) = {xv:.2f}")
    w(f"*DIM,P35X,ARRAY,{len(p35x)}")
    for idx, xv in enumerate(p35x, start=1):
        w(f"P35X({idx}) = {xv:.2f}")
    w("*DIM,P35Z,ARRAY,6")
    w("P35Z(1) = 40.0, 60.0, 575.0, 775.0, 1290.0, 1310.0")
    w(f"*DO,IX,1,{len(p35x)}")
    w("    *DO,IZ,1,6")
    w("        KID = 20000 + IX*10 + IZ")
    w("        K,KID,P35X(IX),481.0,P35Z(IZ)")
    w("    *ENDDO")
    w("*ENDDO")
    w("ASEL,NONE")
    w(f"*DO,IX,1,{len(p35x) - 1}")
    w("    *DO,IZ,1,5")
    w("        K1 = 20000 + IX*10 + IZ")
    w("        K2 = 20000 + IX*10 + (IZ+1)")
    w("        K3 = 20000 + (IX+1)*10 + (IZ+1)")
    w("        K4 = 20000 + (IX+1)*10 + IZ")
    w("        A,K1,K2,K3,K4")
    w("    *ENDDO")
    w("*ENDDO")
    w("CM,AR_DK_P35,AREA")
    w("AATT,3,,3,0,31")
    w("AMESH,ALL")
    w("ESLA,S")
    w("CM,EL_DK_P35,ELEM")
    w("NSLE,S")
    w("CM,ND_DK_P35,NODE")
    w("CMSEL,S,AR_DK_P35")
    w(f"ASEL,R,LOC,X,{patch35_x1 - 0.5:.2f},{patch35_x2 + 0.5:.2f}")
    w("ASEL,R,LOC,Z,574.5,775.5")
    w("ESLA,S")
    w("CM,EL_DK35_PATCH,ELEM")

    w("NSEL,NONE")
    w(f"*DO,IB,1,{len(mid_xb)}")
    w("    CMSEL,S,ND_DK_P35")
    w("    NSEL,R,LOC,X,MID_XB(IB)-1.0,MID_XB(IB)+1.0")
    w("    NSEL,R,LOC,Z,59.0,1291.0")
    w("    *IF,IB,EQ,1,THEN")
    w("        CM,ND_P35_SUP,NODE")
    w("    *ELSE")
    w("        CMSEL,A,ND_P35_SUP")
    w("        CM,ND_P35_SUP,NODE")
    w("    *ENDIF")
    w("*ENDDO")
    w("CMSEL,S,ND_DK_P35")
    w("NSEL,R,LOC,Z,59.0,61.0")
    w(f"NSEL,R,LOC,X,{mid_xb[0] - 1.0:.2f},{mid_xb[-1] + 1.0:.2f}")
    w("CMSEL,A,ND_P35_SUP")
    w("CM,ND_P35_SUP,NODE")
    w("CMSEL,S,ND_DK_P35")
    w("NSEL,R,LOC,Z,1289.0,1291.0")
    w(f"NSEL,R,LOC,X,{mid_xb[0] - 1.0:.2f},{mid_xb[-1] + 1.0:.2f}")
    w("CMSEL,A,ND_P35_SUP")
    w("CM,ND_P35_SUP,NODE")
    w("CMSEL,S,ND_P35_SUP")
    w("*GET,N_SUP35,NODE,0,COUNT")
    w("*DIM,ARR_S35,ARRAY,N_SUP35")
    w("*GET,NCUR,NODE,0,NUM,MIN")
    w("*DO,IS,1,N_SUP35")
    w("    ARR_S35(IS) = NCUR")
    w("    NCUR = NDNEXT(NCUR)")
    w("*ENDDO")
    w("*DO,IS,1,N_SUP35")
    w("    NSH = ARR_S35(IS)")
    w("    XS = NX(NSH)")
    w("    ZS = NZ(NSH)")
    w("    CMSEL,S,ND_BM_MID")
    w("    NBM = NODE(XS,454.0,ZS)")
    w("    ALLSEL,ALL")
    w("    CERIG,NBM,NSH,UY")
    w("*ENDDO")
    w("CMSEL,S,ND_DK_P35")
    w("NLOC1 = NODE(3277.5,481.0,60.0)")
    w("NLOC2 = NODE(3277.5,481.0,1290.0)")
    w("CMSEL,S,ND_BM_MID")
    w("NBM1 = NODE(3277.5,454.0,60.0)")
    w("NBM2 = NODE(3277.5,454.0,1290.0)")
    w("ALLSEL,ALL")
    w("CERIG,NBM1,NLOC1,UX")
    w("CERIG,NBM1,NLOC1,UZ")
    w("CERIG,NBM2,NLOC2,UX")

    # [5.2] Part 17 Inclined L-Folded Stair Treads (2 * n_steps pcs)
    ist_patch = max(1, min(6, (n_steps + 1) // 2))
    w(f"! [5.2] PART 17 INCLINED L-FOLDED STAIR TREADS ({2 * n_steps} pcs: {n_steps}L+{n_steps}R)")
    w(f"*DIM,SBX,ARRAY,{n_steps + 1}")
    w(f"*DIM,SBY,ARRAY,{n_steps + 1}")
    for idx, (rx, ry) in enumerate(left_rungs, start=1):
        w(f"SBX({idx}) = {rx:.2f}")
        w(f"SBY({idx}) = {ry:.2f}")
    w("*DIM,ST_Z,ARRAY,4")
    w("ST_Z(1) = 75.0, 575.0, 775.0, 1275.0")
    w("*DIM,ST_X,ARRAY,4")
    w("ESEL,NONE")
    w("CM,EL_DK_P17,ELEM")
    w("CM,EL_DK17_PATCH,ELEM")

    w("*DO,ISIDE,1,2")
    w(f"    *DO,IST,1,{n_steps}")
    w("        XB_LO = SBX(IST)")
    w("        YB_LO = SBY(IST)")
    w("        XB_HI = SBX(IST+1)")
    w("        YB_HI = SBY(IST+1)")
    # P17 array follows pitch. Keep the independently configured top seed.
    w("        XF_L = XB_LO + 17.832")
    w(f"        *IF,IST,EQ,{n_steps},THEN")
    w("            XF_L = XB_LO + 16.952")
    w("        *ENDIF")
    w("        XFD_L = XF_L - 423.0")
    w("        YT = YB_LO + 27.0")
    w("        YTOP = YT + 256.0")
    if dn2:
        tread_run, tread_rise = mapping.adjusted_tread
        w(f"        *IF,IST,LT,{n_steps},THEN")
        w(f"            XFD_L = XF_L - {tread_run-2:.5f}")
        w(f"            YTOP = YT + {tread_rise-2:.5f}")
        w("        *ENDIF")
    w("        *IF,ISIDE,EQ,1,THEN")
    w("            X_FREE = XF_L")
    w("            X_FOLD = XFD_L")
    w("            XM_LO = XB_LO")
    w("            XM_HI = XB_HI")
    w("            X_LO = X_FOLD")
    w("            X_HI = X_FREE")
    w("        *ELSE")
    w("            X_FREE = 2.0*X_SYM - XF_L")
    w("            X_FOLD = 2.0*X_SYM - XFD_L")
    w("            XM_LO = 2.0*X_SYM - XB_LO")
    w("            XM_HI = 2.0*X_SYM - XB_HI")
    w("            X_LO = X_FREE")
    w("            X_HI = X_FOLD")
    w("        *ENDIF")
    w("        XC_ST = 0.5*(X_LO+X_HI)")
    w("        ST_X(1) = X_LO, XC_ST-100.0, XC_ST+100.0, X_HI")
    w("        KBASE = 30000 + (ISIDE-1)*5000 + IST*100")
    w("        *DO,IX,1,4")
    w("            *DO,IZ,1,4")
    w("                K,KBASE+IX*10+IZ,ST_X(IX),YT,ST_Z(IZ)")
    w("            *ENDDO")
    w("        *ENDDO")
    w("        *DO,IZ,1,4")
    w("            K,KBASE+50+IZ,X_FOLD,YTOP,ST_Z(IZ)")
    w("        *ENDDO")
    w("        ASEL,NONE")
    w("        *DO,IX,1,3")
    w("            *DO,IZ,1,3")
    w("                K1 = KBASE + IX*10 + IZ")
    w("                K2 = KBASE + IX*10 + (IZ+1)")
    w("                K3 = KBASE + (IX+1)*10 + (IZ+1)")
    w("                K4 = KBASE + (IX+1)*10 + IZ")
    w("                A,K1,K2,K3,K4")
    w("            *ENDDO")
    w("        *ENDDO")
    w("        *IF,ISIDE,EQ,1,THEN")
    w("            IX_F = 1")
    w("        *ELSE")
    w("            IX_F = 4")
    w("        *ENDIF")
    w("        *DO,IZ,1,3")
    w("            K1 = KBASE + IX_F*10 + IZ")
    w("            K2 = KBASE + IX_F*10 + (IZ+1)")
    w("            K3 = KBASE + 50 + (IZ+1)")
    w("            K4 = KBASE + 50 + IZ")
    w("            A,K1,K2,K3,K4")
    w("        *ENDDO")
    w("        CM,AR_ST_CUR,AREA")
    w("        AATT,3,,3,0,32")
    w("        AMESH,ALL")
    w("        ESLA,S")
    w("        CM,EL_ST_CUR,ELEM")
    w("        NSLE,S")
    w("        CM,ND_ST_CUR,NODE")
    w("        CMSEL,S,EL_DK_P17")
    w("        CMSEL,A,EL_ST_CUR")
    w("        CM,EL_DK_P17,ELEM")
    w("        *IF,ISIDE,EQ,1,THEN")
    w(f"            *IF,IST,EQ,{ist_patch},THEN")
    w("                CMSEL,S,AR_ST_CUR")
    w("                ASEL,R,LOC,Y,YT-1.0,YT+1.0")
    w("                ASEL,R,LOC,X,XC_ST-101.0,XC_ST+101.0")
    w("                ASEL,R,LOC,Z,574.0,776.0")
    w("                ESLA,S")
    w("                CM,EL_DK17_PATCH,ELEM")
    w("            *ENDIF")
    w("        *ENDIF")
    w("        CMSEL,S,ND_BEAM_ALL")
    w("        NSEL,R,LOC,X,XM_LO-0.5,XM_LO+0.5")
    w("        NSEL,R,LOC,Y,YB_LO-0.5,YB_LO+0.5")
    w("        CM,ND_BM_SLO,NODE")
    w("        CMSEL,S,ND_BEAM_ALL")
    w("        NSEL,R,LOC,X,XM_HI-0.5,XM_HI+0.5")
    w("        NSEL,R,LOC,Y,YB_HI-0.5,YB_HI+0.5")
    w("        CM,ND_BM_SHI,NODE")
    w("        CMSEL,S,ND_ST_CUR")
    w("        NSEL,R,LOC,X,X_FREE-1.0,X_FREE+1.0")
    w("        NSEL,R,LOC,Y,YT-1.0,YT+1.0")
    w("        *GET,N_SF,NODE,0,COUNT")
    w("        *DEL,ARR_SF,,NOPR")
    w("        *DIM,ARR_SF,ARRAY,N_SF")
    w("        *GET,NCUR,NODE,0,NUM,MIN")
    w("        *DO,IS,1,N_SF")
    w("            ARR_SF(IS) = NCUR")
    w("            NCUR = NDNEXT(NCUR)")
    w("        *ENDDO")
    w("        *DO,IS,1,N_SF")
    w("            NSH = ARR_SF(IS)")
    w("            ZS = NZ(NSH)")
    w("            CMSEL,S,ND_BM_SLO")
    w("            NBM = NODE(XM_LO,YB_LO,ZS)")
    w("            ALLSEL,ALL")
    w("            CERIG,NBM,NSH,UY")
    w("        *ENDDO")
    w("        CMSEL,S,ND_ST_CUR")
    w("        NSEL,R,LOC,Y,YTOP-1.0,YTOP+1.0")
    w("        *GET,N_ST,NODE,0,COUNT")
    w("        *DEL,ARR_ST,,NOPR")
    w("        *DIM,ARR_ST,ARRAY,N_ST")
    w("        *GET,NCUR,NODE,0,NUM,MIN")
    w("        *DO,IS,1,N_ST")
    w("            ARR_ST(IS) = NCUR")
    w("            NCUR = NDNEXT(NCUR)")
    w("        *ENDDO")
    w("        *DO,IS,1,N_ST")
    w("            NSH = ARR_ST(IS)")
    w("            ZS = NZ(NSH)")
    w("            CMSEL,S,ND_BM_SHI")
    w("            NBM = NODE(XM_HI,YB_HI,ZS)")
    w("            ALLSEL,ALL")
    w("            CERIG,NBM,NSH,UY")
    w("        *ENDDO")
    w("        CMSEL,S,ND_ST_CUR")
    w("        NLOC1 = NODE(X_FREE,YT,75.0)")
    w("        NLOC2 = NODE(X_FREE,YT,1275.0)")
    w("        CMSEL,S,ND_BM_SLO")
    w("        NBM1 = NODE(XM_LO,YB_LO,75.0)")
    w("        NBM2 = NODE(XM_LO,YB_LO,1275.0)")
    w("        ALLSEL,ALL")
    w("        CERIG,NBM1,NLOC1,UX")
    w("        CERIG,NBM1,NLOC1,UZ")
    w("        CERIG,NBM2,NLOC2,UX")
    w("    *ENDDO")
    w("*ENDDO")

    # [5.3] Part 11 Stair Top Transition Landings
    w("! [5.3] PART 11 STAIR TOP TRANSITION LANDINGS")
    w("ESEL,NONE")
    w("CM,EL_DK_P11,ELEM")
    w("*DO,ISIDE,1,2")
    w("    *IF,ISIDE,EQ,1,THEN")
    last_x, last_y = left_rungs[-1]
    x11lo, x11hi = last_x - 443.688, last_x + 16.953
    x20, y20 = mapping.transition_beams()[1]
    w(f"        X11_LO = {x11lo:.3f}")
    w(f"        X11_HI = {x11hi:.3f}")
    w(f"        XBM_A = {x20:.3f}")
    w(f"        YBM_A = {y20:.3f}")
    w(f"        XBM_B = {last_x:.3f}")
    w(f"        YBM_B = {last_y:.3f}")
    w("    *ELSE")
    w(f"        X11_LO = {2*X_SYM-x11hi:.3f}")
    w(f"        X11_HI = {2*X_SYM-x11lo:.3f}")
    w(f"        XBM_A = {2*X_SYM-last_x:.3f}")
    w(f"        YBM_A = {last_y:.3f}")
    w(f"        XBM_B = {2*X_SYM-x20:.3f}")
    w(f"        YBM_B = {y20:.3f}")
    w("    *ENDIF")
    w(f"    Y11_PL = {last_y+26.254:.3f}")
    w("    KBASE = 40000 + ISIDE*100")
    w("    K,KBASE+1,X11_LO,Y11_PL,75.0")
    w("    K,KBASE+2,X11_LO,Y11_PL,1275.0")
    w("    K,KBASE+3,X11_HI,Y11_PL,1275.0")
    w("    K,KBASE+4,X11_HI,Y11_PL,75.0")
    w("    ASEL,NONE")
    w("    A,KBASE+1,KBASE+2,KBASE+3,KBASE+4")
    w("    AATT,3,,3,0,33")
    w("    AMESH,ALL")
    w("    ESLA,S")
    w("    CM,EL_11_CUR,ELEM")
    w("    NSLE,S")
    w("    CM,ND_11_CUR,NODE")
    w("    CMSEL,S,EL_DK_P11")
    w("    CMSEL,A,EL_11_CUR")
    w("    CM,EL_DK_P11,ELEM")
    w("    CMSEL,S,ND_BEAM_ALL")
    w("    NSEL,R,LOC,X,XBM_A-0.5,XBM_A+0.5")
    w("    NSEL,R,LOC,Y,YBM_A-0.5,YBM_A+0.5")
    w("    CM,ND_BM_11A,NODE")
    w("    CMSEL,S,ND_BEAM_ALL")
    w("    NSEL,R,LOC,X,XBM_B-0.5,XBM_B+0.5")
    w("    NSEL,R,LOC,Y,YBM_B-0.5,YBM_B+0.5")
    w("    CM,ND_BM_11B,NODE")
    w("    CMSEL,S,ND_11_CUR")
    w("    NSEL,R,LOC,X,X11_LO-1.0,X11_LO+1.0")
    w("    *GET,N_11A,NODE,0,COUNT")
    w("    *DEL,ARR_11,,NOPR")
    w("    *DIM,ARR_11,ARRAY,N_11A")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,IS,1,N_11A")
    w("        ARR_11(IS) = NCUR")
    w("        NCUR = NDNEXT(NCUR)")
    w("    *ENDDO")
    w("    *DO,IS,1,N_11A")
    w("        NSH = ARR_11(IS)")
    w("        ZS = NZ(NSH)")
    w("        CMSEL,S,ND_BM_11A")
    w("        NBM = NODE(XBM_A,YBM_A,ZS)")
    w("        ALLSEL,ALL")
    w("        CERIG,NBM,NSH,UY")
    w("    *ENDDO")
    w("    CMSEL,S,ND_11_CUR")
    w("    NSEL,R,LOC,X,X11_HI-1.0,X11_HI+1.0")
    w("    *GET,N_11B,NODE,0,COUNT")
    w("    *DEL,ARR_11,,NOPR")
    w("    *DIM,ARR_11,ARRAY,N_11B")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,IS,1,N_11B")
    w("        ARR_11(IS) = NCUR")
    w("        NCUR = NDNEXT(NCUR)")
    w("    *ENDDO")
    w("    *DO,IS,1,N_11B")
    w("        NSH = ARR_11(IS)")
    w("        ZS = NZ(NSH)")
    w("        CMSEL,S,ND_BM_11B")
    w("        NBM = NODE(XBM_B,YBM_B,ZS)")
    w("        ALLSEL,ALL")
    w("        CERIG,NBM,NSH,UY")
    w("    *ENDDO")
    w("    CMSEL,S,ND_11_CUR")
    w("    NLOC1 = NODE(X11_LO,Y11_PL,75.0)")
    w("    NLOC2 = NODE(X11_LO,Y11_PL,1275.0)")
    w("    CMSEL,S,ND_BM_11A")
    w("    NBM1 = NODE(XBM_A,YBM_A,75.0)")
    w("    NBM2 = NODE(XBM_A,YBM_A,1275.0)")
    w("    ALLSEL,ALL")
    w("    CERIG,NBM1,NLOC1,UX")
    w("    CERIG,NBM1,NLOC1,UZ")
    w("    CERIG,NBM2,NLOC2,UX")
    w("*ENDDO")

    # [5.4] Part 18 Bottom Stair Transition Plates
    w("! [5.4] PART 18 BOTTOM STAIR TRANSITION PLATES")
    w("ESEL,NONE")
    w("CM,EL_DK_P18,ELEM")
    w("*DO,ISIDE,1,2")
    w("    *IF,ISIDE,EQ,1,THEN")
    (xi, yi), (xo, yo), (xt, yt) = mapping.p18()
    x18bm, y18bm = mapping.transition_beams()[0]
    for side in (1, 2):
        if side == 2:
            w("    *ELSE")
        for key, xval in (("X18_IN", xi), ("X18_OUT", xo), ("X18_TOP", xt), ("XBM_18A", x18bm)):
            w(f"        {key} = {xval if side == 1 else 2*X_SYM-xval:.3f}")
        if mapping.upper_contact:
            w(f"        XBM_18B = {left_rungs[0][0] if side == 1 else 2*X_SYM-left_rungs[0][0]:.3f}")
            w(f"        YBM_18B = {left_rungs[0][1]:.3f}")
    w("    *ENDIF")
    w(f"    YBM_18A = {y18bm:.3f}")
    w(f"    Y18_IN = {yi:.3f}")
    w(f"    Y18_F = {yo:.3f}")
    w(f"    Y18_T = {yt:.3f}")
    w("    KBASE = 45000 + ISIDE*100")
    w("    K,KBASE+1,X18_IN,Y18_IN,75.0")
    w("    K,KBASE+2,X18_IN,Y18_IN,1275.0")
    w("    K,KBASE+3,X18_OUT,Y18_F,1275.0")
    w("    K,KBASE+4,X18_OUT,Y18_F,75.0")
    w("    K,KBASE+5,X18_TOP,Y18_T,1275.0")
    w("    K,KBASE+6,X18_TOP,Y18_T,75.0")
    w("    ASEL,NONE")
    w("    A,KBASE+1,KBASE+2,KBASE+3,KBASE+4")
    w("    A,KBASE+4,KBASE+3,KBASE+5,KBASE+6")
    w("    AATT,3,,3,0,35")
    w("    AMESH,ALL")
    w("    ESLA,S")
    w("    CM,EL_18_CUR,ELEM")
    w("    NSLE,S")
    w("    CM,ND_18_CUR,NODE")
    w("    CMSEL,S,EL_DK_P18")
    w("    CMSEL,A,EL_18_CUR")
    w("    CM,EL_DK_P18,ELEM")
    w("    CMSEL,S,ND_BEAM_ALL")
    w("    NSEL,R,LOC,X,XBM_18A-0.5,XBM_18A+0.5")
    w("    NSEL,R,LOC,Y,YBM_18A-0.5,YBM_18A+0.5")
    w("    CM,ND_BM_18A,NODE")
    if mapping.upper_contact:
        w("    CMSEL,S,ND_BEAM_ALL")
        w("    NSEL,R,LOC,X,XBM_18B-0.5,XBM_18B+0.5")
        w("    NSEL,R,LOC,Y,YBM_18B-0.5,YBM_18B+0.5")
        w("    CM,ND_BM_18B,NODE")
    w("    CMSEL,S,ND_18_CUR")
    w("    NSEL,R,LOC,Y,Y18_F-1,Y18_F+1")
    w("    *GET,N_18A,NODE,0,COUNT")
    w("    *DEL,ARR_18,,NOPR")
    w("    *DIM,ARR_18,ARRAY,N_18A")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,IS,1,N_18A")
    w("        ARR_18(IS) = NCUR")
    w("        NCUR = NDNEXT(NCUR)")
    w("    *ENDDO")
    w("    *DO,IS,1,N_18A")
    w("        NSH = ARR_18(IS)")
    w("        ZS = NZ(NSH)")
    w("        CMSEL,S,ND_BM_18A")
    w("        NBM = NODE(XBM_18A,YBM_18A,ZS)")
    w("        ALLSEL,ALL")
    w("        CERIG,NBM,NSH,UY")
    w("    *ENDDO")
    if mapping.upper_contact:
        w("    CMSEL,S,ND_18_CUR")
        w("    NSEL,R,LOC,Y,Y18_T-1,Y18_T+1")
        w("    *GET,N_18B,NODE,0,COUNT")
        w("    *DEL,ARR_18,,NOPR")
        w("    *DIM,ARR_18,ARRAY,N_18B")
        w("    *GET,NCUR,NODE,0,NUM,MIN")
        w("    *DO,IS,1,N_18B")
        w("        ARR_18(IS) = NCUR")
        w("        NCUR = NDNEXT(NCUR)")
        w("    *ENDDO")
        w("    *DO,IS,1,N_18B")
        w("        NSH = ARR_18(IS)")
        w("        ZS = NZ(NSH)")
        w("        CMSEL,S,ND_BM_18B")
        w("        NBM = NODE(XBM_18B,YBM_18B,ZS)")
        w("        ALLSEL,ALL")
        w("        CERIG,NBM,NSH,UX")
        w("    *ENDDO")
    else:
        # No artificial upper tie without CAD confirmation. Approximate the five
        # P21 seats on the short leg by vertical offsets to P20 for screening only.
        w("    ! REVIEW REQUIRED: P18 lower supports only, P21 equivalent seats")
        w("    *DO,ISEAT,1,5")
        w("        ZS = 155 + (ISEAT-1)*260")
        w("        CMSEL,S,ND_18_CUR")
        w("        NSEL,R,LOC,Y,Y18_IN-1,Y18_F-1")
        w("        NSH = NODE((X18_IN+X18_OUT)/2,(Y18_IN+Y18_F)/2,ZS)")
        w("        CMSEL,S,ND_BM_18A")
        w("        NBM = NODE(XBM_18A,YBM_18A,ZS)")
        w("        ALLSEL,ALL")
        w("        CERIG,NBM,NSH,UY")
        w("    *ENDDO")
    w("    CMSEL,S,ND_18_CUR")
    w("    NLOC1 = NODE(X18_OUT,Y18_F,75.0)")
    w("    NLOC2 = NODE(X18_OUT,Y18_F,1275.0)")
    w("    CMSEL,S,ND_BM_18A")
    w("    NBM1 = NODE(XBM_18A,YBM_18A,75.0)")
    w("    NBM2 = NODE(XBM_18A,YBM_18A,1275.0)")
    w("    ALLSEL,ALL")
    w("    CERIG,NBM1,NLOC1,UX")
    w("    CERIG,NBM1,NLOC1,UZ")
    w("    CERIG,NBM2,NLOC2,UX")
    w("*ENDDO")

    # [5.5] Part 16 Notched Top-Tower Platforms
    w("! [5.5] PART 16 NOTCHED TOP-TOWER PLATFORMS")
    measured_plate=roof.get("mode") in ("bearing","translation_control")
    if measured_plate:
        w(f"ESIZE,{min(40.,roof['mesh_mm']):.2f}")
        w("*CFOPEN,roof,csv")
    w("ESEL,NONE")
    w("CM,EL_DK_P16,ELEM")
    w(f"Y16_PL = {7071.796 + dy_t:.2f}")
    w(f"Y16_BM = {7044.796 + dy_t:.2f}")
    w("*DO,ISIDE,1,2")
    w("    *IF,ISIDE,EQ,1,THEN")
    w(f"        X16_A = {-6041.083 + dx_t:.2f}")
    # Native P16: 910 x 1265 blank, 645 x 650 cut-out on the outer corner.
    w(f"        X16_M = {-6041.083 + 645.0 + dx_t:.2f}")
    w(f"        X16_B = {-5131.083 + dx_t:.2f}")
    w("        Z16_A = 60.0")
    w("        Z16_M = 675.0")
    w("        Z16_B = 1325.0")
    w("    *ELSE")
    w(f"        X16_A = {11686.083 - dx_t:.2f}")
    w(f"        X16_M = {12596.083 - 645.0 - dx_t:.2f}")
    w(f"        X16_B = {12596.083 - dx_t:.2f}")
    w("        Z16_A = 75.0")
    w("        Z16_M = 690.0")
    w("        Z16_B = 1340.0")
    w("    *ENDIF")
    w("    ! P16 datum: P13 post Z=1000, short lateral tube points to Z=1350.")
    w("    ! The preceding dimensions are offsets from that side. Convert to global Z.")
    w("    Z16_A = 1350.0-Z16_A")
    w("    Z16_M = 1350.0-Z16_M")
    w("    Z16_B = 1350.0-Z16_B")
    w("    KBASE = 50000 + ISIDE*100")
    w("    K,KBASE+11,X16_A,Y16_PL,Z16_A")
    w("    K,KBASE+12,X16_A,Y16_PL,Z16_M")
    w("    K,KBASE+13,X16_A,Y16_PL,Z16_B")
    w("    K,KBASE+21,X16_M,Y16_PL,Z16_A")
    w("    K,KBASE+22,X16_M,Y16_PL,Z16_M")
    w("    K,KBASE+23,X16_M,Y16_PL,Z16_B")
    w("    K,KBASE+31,X16_B,Y16_PL,Z16_A")
    w("    K,KBASE+32,X16_B,Y16_PL,Z16_M")
    w("    K,KBASE+33,X16_B,Y16_PL,Z16_B")
    w("    ASEL,NONE")
    w("    A,KBASE+11,KBASE+21,KBASE+22,KBASE+12")
    w("    A,KBASE+21,KBASE+31,KBASE+32,KBASE+22")
    w("    *IF,ISIDE,EQ,1,THEN")
    w("        A,KBASE+22,KBASE+32,KBASE+33,KBASE+23")
    w("    *ELSE")
    w("        A,KBASE+12,KBASE+22,KBASE+23,KBASE+13")
    w("    *ENDIF")
    w("    AATT,3,,3,0,34")
    w("    AMESH,ALL")
    w("    ESLA,S")
    w("    CM,EL_16_CUR,ELEM")
    w("    NSLE,S")
    w("    CM,ND_16_CUR,NODE")
    w("    CMSEL,S,EL_DK_P16")
    w("    CMSEL,A,EL_16_CUR")
    w("    CM,EL_DK_P16,ELEM")
    if measured_plate:
        raise ValueError("仅支持当前标准材料和名义命令流预检。")
        for command in bearing_lines(roof):w(command)
    else:
        w("    CMSEL,S,ND_16_CUR")
        w("    NSEL,R,LOC,X,X16_A-1.0,X16_A+1.0")
        w("    CM,ND_16_SUP,NODE")
        w("    CMSEL,S,ND_16_CUR")
        w("    NSEL,R,LOC,X,X16_B-1.0,X16_B+1.0")
        w("    CMSEL,A,ND_16_SUP")
        w("    CM,ND_16_SUP,NODE")
        w("    CMSEL,S,ND_16_CUR")
        w("    NSEL,R,LOC,Z,Z16_A-1.0,Z16_A+1.0")
        w("    CMSEL,A,ND_16_SUP")
        w("    CM,ND_16_SUP,NODE")
        w("    CMSEL,S,ND_16_CUR")
        w("    NSEL,R,LOC,Z,Z16_B-1.0,Z16_B+1.0")
        w("    CMSEL,A,ND_16_SUP")
        w("    CM,ND_16_SUP,NODE")
        w("    CMSEL,S,ND_16_SUP")
        w("    *GET,N_16S,NODE,0,COUNT")
        w("    *DEL,ARR_16,,NOPR")
        w("    *DIM,ARR_16,ARRAY,N_16S")
        w("    *GET,NCUR,NODE,0,NUM,MIN")
        w("    *DO,IS,1,N_16S")
        w("        ARR_16(IS) = NCUR")
        w("        NCUR = NDNEXT(NCUR)")
        w("    *ENDDO")
        w("    *DO,IS,1,N_16S")
        w("        NSH = ARR_16(IS)")
        w("        XS = NX(NSH)")
        w("        ZS = NZ(NSH)")
        w("        *IF,ISIDE,EQ,1,THEN")
        w("            CMSEL,S,ND_BM_TOPL")
        w("        *ELSE")
        w("            CMSEL,S,ND_BM_TOPR")
        w("        *ENDIF")
        w("        NBM = NODE(XS,Y16_BM,ZS)")
        w("        ALLSEL,ALL")
        w("        CERIG,NBM,NSH,UY")
        w("    *ENDDO")
        w("    CMSEL,S,ND_16_CUR")
        w("    NLOC1 = NODE(X16_A,Y16_PL,Z16_A)")
        w("    NLOC2 = NODE(X16_B,Y16_PL,Z16_A)")
        w("    *IF,ISIDE,EQ,1,THEN")
        w("        CMSEL,S,ND_BM_TOPL")
        w("    *ELSE")
        w("        CMSEL,S,ND_BM_TOPR")
        w("    *ENDIF")
        w("    NBM1 = NODE(X16_A,Y16_BM,Z16_A)")
        w("    NBM2 = NODE(X16_B,Y16_BM,Z16_A)")
        w("    ALLSEL,ALL")
        w("    CERIG,NBM1,NLOC1,UX")
        w("    CERIG,NBM1,NLOC1,UZ")
        w("    CERIG,NBM2,NLOC2,UZ")
    w("*ENDDO")

    if measured_plate:
        w("*CFCLOS")
        w("ESIZE,DECK_ESIZE")
    w("CMSEL,S,EL_DK_P35")
    w("CMSEL,A,EL_DK_P17")
    w("CMSEL,A,EL_DK_P11")
    w("CMSEL,A,EL_DK_P18")
    w("CMSEL,A,EL_DK_P16")
    w("CM,DK_SHELL_ALL,ELEM")

    # [5.6] Residual MASS21
    w("TYPE,2")
    w("*IF,N_DECK_LINC,GT,0,THEN")
    w("    R,22,M_RES_INC_T/N_DECK_LINC")
    w("    REAL,22")
    w("    CMSEL,S,ND_DECK_LINC")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,I_M,1,N_DECK_LINC")
    w("        E,NCUR")
    w("        NCUR = NDNEXT(NCUR)")
    w("    *ENDDO")
    w("*ENDIF")
    w("*IF,N_DECK_RINC,GT,0,THEN")
    w("    R,23,M_RES_INC_T/N_DECK_RINC")
    w("    REAL,23")
    w("    CMSEL,S,ND_DECK_RINC")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,I_M,1,N_DECK_RINC")
    w("        E,NCUR")
    w("        NCUR = NDNEXT(NCUR)")
    w("    *ENDDO")
    w("*ENDIF")
    w("*IF,N_PLAT_LEFT,GT,0,THEN")
    w("    R,24,M_PLATE_END_T/N_PLAT_LEFT")
    w("    REAL,24")
    w("    CMSEL,S,ND_PLAT_LEFT")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,I_M,1,N_PLAT_LEFT")
    w("        E,NCUR")
    w("        NCUR = NDNEXT(NCUR)")
    w("    *ENDDO")
    w("*ENDIF")
    w("*IF,N_PLAT_RIGHT,GT,0,THEN")
    w("    R,25,M_PLATE_END_T/N_PLAT_RIGHT")
    w("    REAL,25")
    w("    CMSEL,S,ND_PLAT_RIGHT")
    w("    *GET,NCUR,NODE,0,NUM,MIN")
    w("    *DO,I_M,1,N_PLAT_RIGHT")
    w("        E,NCUR")
    w("        NCUR = NDNEXT(NCUR)")
    w("    *ENDDO")
    w("*ENDIF")
    w("ALLSEL,ALL")

    w("! --- [6] MESH COUNTS ---")
    w("*GET,N_NODES_TOT,NODE,0,COUNT")
    w("*GET,N_ELEMS_TOT,ELEM,0,COUNT")
    w("ESEL,S,TYPE,,1")
    w("*GET,N_BEAMS_TOT,ELEM,0,COUNT")
    w("ALLSEL,ALL")

    w("! --- [7] PARAMETRIC 4-PIN BOUNDARY CONDITIONS ---")
    w(f"NSEL,S,LOC,Y,-2.0,2.0")
    w(f"NSEL,R,LOC,X,{support_l - 0.5:.2f},{support_l + 0.5:.2f}")
    w("NSEL,R,LOC,Z,-2.0,2.0")
    w("*GET,N_SUP1,NODE,0,COUNT")
    w("D,ALL,UX,0")
    w("D,ALL,UY,0")
    w("D,ALL,UZ,0")
    w("D,ALL,ROTX,0")
    w("D,ALL,ROTY,0")
    w("CM,ND_SUP1,NODE")

    w("NSEL,S,LOC,Y,-2.0,2.0")
    w(f"NSEL,R,LOC,X,{support_r - 0.5:.2f},{support_r + 0.5:.2f}")
    w("NSEL,R,LOC,Z,-2.0,2.0")
    w("*GET,N_SUP2,NODE,0,COUNT")
    w("*IF,BC_MODE,EQ,2,THEN")
    w("    D,ALL,UX,0")
    w("*ENDIF")
    w("D,ALL,UY,0")
    w("D,ALL,UZ,0")
    w("D,ALL,ROTX,0")
    w("D,ALL,ROTY,0")
    w("CM,ND_SUP2,NODE")

    w("NSEL,S,LOC,Y,-2.0,2.0")
    w(f"NSEL,R,LOC,X,{support_l - 0.5:.2f},{support_l + 0.5:.2f}")
    w("NSEL,R,LOC,Z,1349.0,1351.0")
    w("*GET,N_SUP3,NODE,0,COUNT")
    w("D,ALL,UX,0")
    w("D,ALL,UY,0")
    w("D,ALL,UZ,0")
    w("D,ALL,ROTX,0")
    w("D,ALL,ROTY,0")
    w("CM,ND_SUP3,NODE")

    w("NSEL,S,LOC,Y,-2.0,2.0")
    w(f"NSEL,R,LOC,X,{support_r - 0.5:.2f},{support_r + 0.5:.2f}")
    w("NSEL,R,LOC,Z,1349.0,1351.0")
    w("*GET,N_SUP4,NODE,0,COUNT")
    w("*IF,BC_MODE,EQ,2,THEN")
    w("    D,ALL,UX,0")
    w("*ENDIF")
    w("D,ALL,UY,0")
    w("D,ALL,UZ,0")
    w("D,ALL,ROTX,0")
    w("D,ALL,ROTY,0")
    w("CM,ND_SUP4,NODE")

    w("CMSEL,S,ND_SUP1")
    w("CMSEL,A,ND_SUP2")
    w("CMSEL,A,ND_SUP3")
    w("CMSEL,A,ND_SUP4")
    w("CM,ND_SUPPORTS,NODE")

    w("ESEL,S,TYPE,,1")
    w("NSLE,S")
    w("NSEL,R,LOC,Z,-10.0,10.0")
    w("CMSEL,U,ND_SUPPORTS")
    w("CM,ND_WIND_FRONT,NODE")
    w("*GET,N_WIND_FRONT,NODE,0,COUNT")
    w("ESEL,S,TYPE,,1")
    w("NSLE,S")
    w("NSEL,R,LOC,Z,1340.0,1360.0")
    w("CMSEL,U,ND_SUPPORTS")
    w("CM,ND_WIND_REAR,NODE")
    w("*GET,N_WIND_REAR,NODE,0,COUNT")
    w("N_WIND_NODES = N_WIND_FRONT+N_WIND_REAR")
    # Read back the actual meshed transverse beams, including both stringer intersections.
    # Separate file keeps the existing 62-result contract intact.
    w("*CFOPEN,stair_nodes,csv")
    w("*VWRITE")
    w("('side,index,count,x_mm,y_mm,z_min_mm,z_max_mm')")
    w("BAD_RUNG = 0")
    w("*DO,JSIDE,1,2")
    w(f"    *DO,JRUNG,1,{n_steps + 1}")
    w("        XRQ = SBX(JRUNG)")
    w("        *IF,JSIDE,EQ,2,THEN")
    w("            XRQ = 2*X_SYM-XRQ")
    w("        *ENDIF")
    w("        YRQ = SBY(JRUNG)")
    w("        CMSEL,S,ND_BEAM_ALL")
    w("        NSEL,R,LOC,X,XRQ-0.5,XRQ+0.5")
    w("        NSEL,R,LOC,Y,YRQ-0.5,YRQ+0.5")
    w("        *GET,NRG,NODE,0,COUNT")
    w("        *IF,NRG,LT,2,THEN")
    w("            BAD_RUNG = BAD_RUNG+1")
    w("            *CYCLE")
    w("        *ENDIF")
    w("        NRG_LO = NODE(XRQ,YRQ,50)")
    w("        NRG_HI = NODE(XRQ,YRQ,1300)")
    w("        NRG_M = NODE(XRQ,YRQ,675)")
    w("        *IF,ABS(NZ(NRG_LO)-50)+ABS(NZ(NRG_HI)-1300),GT,0.1,THEN")
    w("            BAD_RUNG = BAD_RUNG+1")
    w("        *ENDIF")
    w("        *VWRITE,JSIDE,JRUNG,NRG,NX(NRG_M),NY(NRG_M),NZ(NRG_LO),NZ(NRG_HI)")
    w("        (F3.0,',',F4.0,',',F6.0,4(',',F12.4))")
    w("    *ENDDO")
    w("*ENDDO")
    w("*CFCLOS")
    w("ALLSEL,ALL")
    w("*IF,BAD_RUNG,GT,0,THEN")
    w("    /COM,STAIR GEOMETRY MISMATCH - check stair_nodes.csv")
    w("    /EXIT,NOSAVE")
    w("*ENDIF")

    w("ALLSEL,ALL")
    w("FINISH")

    w("! --- [8] MULTI-LOADSTEP STATIC SOLUTION (LC1..LC7) ---")
    w("/SOLU")
    w("ANTYPE,STATIC")
    w("OUTRES,ALL,ALL")
    w("FZ_WIND_TOT = WIND_Q_PA*WIND_CX*WIND_ANET")
    w(f"P_MID_UNIF = LIVE_MID_N/({p35_len:.2f}*1270.0)")
    w("P_STAND_MPA = F_STAND_N/(200.0*200.0)")

    for step_id, desc, grav_str, mult_str, do_r, do_wind in [
        (1, "LC1 Rated Full Load", "GRAV_Y", "1.0", True, False),
        (2, "LC2 Unbalanced Cantilever + Working Wind", "GRAV_Y", "1.0", False, True),
        (3, "LC3 1.25x Dynamic Test Load", "GRAV_Y", "1.25", True, False),
        (4, "LC4 1.50x Static Test Load", "GRAV_Y", "1.50", True, False),
        (5, "LC5 Pure Rated Live Load Only (Gravity=0)", "0.0", "1.0", True, False),
        (6, "LC6 Empty Dead-Load Only", "GRAV_Y", "0.0", False, False),
    ]:
        w(f"! === {desc} ===")
        w("ALLSEL,ALL")
        w("FDELE,ALL,ALL")
        w("SFEDELE,ALL,ALL,PRES")
        w(f"ACEL,0.0,{grav_str},0.0")
        if mult_str != "0.0":
            w("CMSEL,S,EL_DK_P35")
            w(f"SFE,ALL,2,PRES,,{mult_str}*P_MID_UNIF")
            w("CMSEL,S,ND_PLAT_LEFT")
            w(f"F,ALL,FY,-{mult_str}*LIVE_END_N/N_PLAT_LEFT")
            if do_r:
                w("CMSEL,S,ND_PLAT_RIGHT")
                w(f"F,ALL,FY,-{mult_str}*LIVE_END_N/N_PLAT_RIGHT")
        if do_wind:
            w("CMSEL,S,ND_WIND_FRONT")
            w("F,ALL,FZ,(FZ_WIND_TOT*(1.0/1.70))/N_WIND_FRONT")
            w("CMSEL,S,ND_WIND_REAR")
            w("F,ALL,FZ,(FZ_WIND_TOT*(0.70/1.70))/N_WIND_REAR")
        w("ALLSEL,ALL")
        w(f"TIME,{step_id}.0")
        w("SOLVE")

    w("! === LC7 JT/T 1430 Local 3.5 kN Standing Load ===")
    w("ALLSEL,ALL")
    w("FDELE,ALL,ALL")
    w("SFEDELE,ALL,ALL,PRES")
    w("ACEL,0.0,GRAV_Y,0.0")
    w("CMSEL,S,EL_DK35_PATCH")
    w("CMSEL,A,EL_DK17_PATCH")
    w("SFE,ALL,2,PRES,,P_STAND_MPA")
    w("ALLSEL,ALL")
    w("TIME,7.0")
    w("SOLVE")
    w("FINISH")

    w("! --- [9] POST-PROCESSING ---")
    w("/POST1")
    w("SET,1")
    w("ALLSEL,ALL")
    w("*GET,M_TOT_T,ELEM,0,MTOT,X")
    w("M_TOT_KG = M_TOT_T*1000.0")
    w("ESEL,S,TYPE,,1")
    w("ETABLE,ERASE")
    w("ETABLE,EVOL,VOLU")
    for cm_name, var_name, rho_expr in [
        ("DOM_G1_UPPER", "M_G1_KG", "TRUSS_RHO"),
        ("DOM_G2_LOWER", "M_G2_KG", "TRUSS_RHO"),
        ("DOM_G2_COL70", "M_G2C_KG", "TRUSS_RHO"),
        ("DOM_G3_WEB50", "M_G3_KG", "TRUSS_RHO"),
        ("DOM_G3_FIXED", "M_G3F_KG", "TRUSS_RHO"),
        ("DOM_G4_TOWER50", "M_G4_KG", "TRUSS_RHO"),
        ("DOM_GUARD30", "M_GRD_KG", "GUARD_RHO"),
    ]:
        w(f"CMSEL,S,{cm_name}")
        w("SSUM")
        w("*GET,V_TMP,SSUM,0,ITEM,EVOL")
        w(f"{var_name} = V_TMP*{rho_expr}*1000.0")
    w("CMSEL,S,DOM_FLANGE1")
    w("CMSEL,A,DOM_FLANGE2")
    w("SSUM")
    w("*GET,V_TMP,SSUM,0,ITEM,EVOL")
    w("M_FLG_KG = V_TMP*TRUSS_RHO*1000.0")
    w("M_STEEL_KG = M_G1_KG+M_G2_KG+M_G2C_KG+M_G3_KG+M_G3F_KG+M_G4_KG+M_GRD_KG+M_FLG_KG")
    w("M_G6_KG = M_TOT_KG-M_STEEL_KG")
    w("ALLSEL,ALL")

    for arr in [
        "LC_RFX", "LC_RFY", "LC_RFZ", "LC_UYMIN", "LC_UYMID", "LC_UYTIP", "LC_USUM", "LC_UZMAX",
        "LC_SMAX", "LC_SMAIN", "LC_SMSEC", "LC_SMX", "LC_SMY", "LC_SMZ",
        "LC_SG1", "LC_SG2", "LC_SG2C", "LC_SG3", "LC_SG4", "LC_SGRD",
    ]:
        w(f"*DIM,{arr},ARRAY,6")

    w("*DO,ILC,1,6")
    w("    SET,ILC")
    w("    ALLSEL,ALL")
    w("    CMSEL,S,ND_SUPPORTS")
    w("    FSUM")
    w("    *GET,RF_X,FSUM,0,ITEM,FX")
    w("    *GET,RF_Y,FSUM,0,ITEM,FY")
    w("    *GET,RF_Z,FSUM,0,ITEM,FZ")
    w("    LC_RFX(ILC) = RF_X")
    w("    LC_RFY(ILC) = RF_Y")
    w("    LC_RFZ(ILC) = RF_Z")
    w("    ESEL,S,TYPE,,1")
    w("    NSLE,S")
    w("    NSORT,U,SUM,0,1")
    w("    *GET,LC_USUM(ILC),SORT,0,MAX")
    w("    NSORT,U,Y,0,0")
    w("    *GET,LC_UYMIN(ILC),SORT,0,MIN")
    w("    NSORT,U,Z,0,1")
    w("    *GET,LC_UZMAX(ILC),SORT,0,MAX")
    w(f"    NSEL,R,LOC,Y,-100.0,{5100.0 + dy_2:.2f}")
    w("    NSORT,U,Y,0,0")
    w("    *GET,LC_UYTIP(ILC),SORT,0,MIN")
    w("    ESEL,S,TYPE,,1")
    w("    NSLE,S")
    w(f"    NSEL,R,LOC,X,{x_pin_l:.2f},{x_pin_r:.2f}")
    w("    NSORT,U,Y,0,0")
    w("    *GET,LC_UYMID(ILC),SORT,0,MIN")
    w("    ESEL,S,TYPE,,1")
    w("    ETABLE,ERASE")
    w("    ETABLE,SD_I,SMISC,31")
    w("    ETABLE,SBY_I,SMISC,32")
    w("    ETABLE,SBZ_I,SMISC,34")
    w("    ETABLE,SD_J,SMISC,36")
    w("    ETABLE,SBY_J,SMISC,37")
    w("    ETABLE,SBZ_J,SMISC,39")
    w("    SABS,1")
    w("    SADD,SB_I,SBY_I,SBZ_I,1.0,1.0")
    w("    SADD,SC_I,SD_I,SB_I,1.0,1.0")
    w("    SADD,SB_J,SBY_J,SBZ_J,1.0,1.0")
    w("    SADD,SC_J,SD_J,SB_J,1.0,1.0")
    w("    SMAX,SCOMB,SC_I,SC_J")
    w("    SABS,0")
    w("    ESEL,S,TYPE,,1")
    w("    ESORT,ETAB,SCOMB,0,1")
    w("    *GET,LC_SMAX(ILC),SORT,0,MAX")
    w("    CMSEL,S,DOM_G1_UPPER")
    w("    CMSEL,A,DOM_G2_LOWER")
    w("    CMSEL,A,DOM_G2_COL70")
    w("    CMSEL,A,DOM_G3_WEB50")
    w("    CMSEL,A,DOM_G3_FIXED")
    w("    CMSEL,A,DOM_G4_TOWER50")
    w("    ESORT,ETAB,SCOMB,0,1")
    w("    *GET,LC_SMAIN(ILC),SORT,0,MAX")
    w("    *GET,EL_PRI,SORT,0,IMAX")
    w("    NI_P = NELEM(EL_PRI,1)")
    w("    NJ_P = NELEM(EL_PRI,2)")
    w("    *GET,LC_SMSEC(ILC),ELEM,EL_PRI,ATTR,SECN")
    w("    LC_SMX(ILC) = 0.5*(NX(NI_P)+NX(NJ_P))")
    w("    LC_SMY(ILC) = 0.5*(NY(NI_P)+NY(NJ_P))")
    w("    LC_SMZ(ILC) = 0.5*(NZ(NI_P)+NZ(NJ_P))")
    for cm_name, arr_name in [
        ("DOM_G1_UPPER", "LC_SG1"),
        ("DOM_G2_LOWER", "LC_SG2"),
        ("DOM_G2_COL70", "LC_SG2C"),
        ("DOM_G3_WEB50", "LC_SG3"),
        ("DOM_G4_TOWER50", "LC_SG4"),
        ("DOM_GUARD30", "LC_SGRD"),
    ]:
        w(f"    CMSEL,S,{cm_name}")
        w("    ESORT,ETAB,SCOMB,0,1")
        w(f"    *GET,{arr_name}(ILC),SORT,0,MAX")
    w("*ENDDO")

    # [9C] LC7 Shell check with parameterized reference nodes
    w("! --- [9C] SHELL181 WALKWAY & LC7 3.5kN STANDING CHECK ---")
    w("ALLSEL,ALL")
    w("SET,1")
    w("ESEL,S,TYPE,,3")
    w("*GET,N_SHELL_TOT,ELEM,0,COUNT")
    w("ETABLE,ERASE")
    w("ETABLE,EV_SH,VOLU")
    w("CMSEL,S,DK_SHELL_ALL")
    w("SSUM")
    w("*GET,V_SH,SSUM,0,ITEM,EV_SH")
    w("M_SH_TOT = V_SH*DK_RHO*1000.0")
    w("CMSEL,S,ND_DK_P35")
    w(f"N_S35A = NODE({x_pin_l - 570.0:.2f},481.0,675.0)")
    w(f"N_S35B = NODE({x_pin_l:.2f},481.0,675.0)")
    w("CMSEL,S,ND_BEAM_ALL")
    w(f"N_S17A = NODE({left_rungs[ist_patch - 1][0]:.2f},{left_rungs[ist_patch - 1][1]:.2f},675.0)")
    w(f"N_S17B = NODE({left_rungs[ist_patch][0]:.2f},{left_rungs[ist_patch][1]:.2f},675.0)")
    w("ALLSEL,ALL")
    w("SET,6")
    w("CMSEL,S,EL_DK35_PATCH")
    w("NSLE,S")
    w("NSORT,U,Y,0,0")
    w("*GET,UY_P35_LC6,SORT,0,MIN")
    w("SAG35_6 = 0.5*(UY(N_S35A)+UY(N_S35B)) - UY_P35_LC6")
    w("CMSEL,S,EL_DK17_PATCH")
    w("NSLE,S")
    w("NSORT,U,Y,0,0")
    w("*GET,UY_P17_LC6,SORT,0,MIN")
    w("SAG17_6 = 0.5*(UY(N_S17A)+UY(N_S17B)) - UY_P17_LC6")
    w("SET,7")
    w("ALLSEL,ALL")
    w("CMSEL,S,ND_SUPPORTS")
    w("FSUM")
    w("*GET,RFY_LC7,FSUM,0,ITEM,FY")
    w("CMSEL,S,EL_DK35_PATCH")
    w("NSLE,S")
    w("NSORT,U,Y,0,0")
    w("*GET,UY_P35_LC7,SORT,0,MIN")
    w("WREL_P35 = (0.5*(UY(N_S35A)+UY(N_S35B)) - UY_P35_LC7) - SAG35_6")
    w("CMSEL,S,EL_DK17_PATCH")
    w("NSLE,S")
    w("NSORT,U,Y,0,0")
    w("*GET,UY_P17_LC7,SORT,0,MIN")
    w("WREL_P17 = (0.5*(UY(N_S17A)+UY(N_S17B)) - UY_P17_LC7) - SAG17_6")
    for cm_sh, out_v, t_v, b_v in [
        ("EL_DK_P35", "SH_LC7_P35", "S7_35T", "S7_35B"),
        ("EL_DK_P17", "SH_LC7_P17", "S7_17T", "S7_17B"),
        ("EL_DK_P11", "SH_LC7_P11", "S7_11T", "S7_11B"),
        ("EL_DK_P18", "SH_LC7_P18", "S7_18T", "S7_18B"),
        ("EL_DK_P16", "SH_LC7_P16", "S7_16T", "S7_16B"),
    ]:
        w(f"CMSEL,S,{cm_sh}")
        w("NSLE,S")
        w("SHELL,TOP")
        w("NSORT,S,EQV,0,1")
        w(f"*GET,{t_v},SORT,0,MAX")
        w("SHELL,BOT")
        w("NSORT,S,EQV,0,1")
        w(f"*GET,{b_v},SORT,0,MAX")
        w(f"{out_v} = {t_v}")
        w(f"*IF,{b_v},GT,{out_v},THEN")
        w(f"    {out_v} = {b_v}")
        w("*ENDIF")
    w("ALLSEL,ALL")
    w("")
    # [9C-FAT] Exact 8-Corner Same-Element Signed Cyclic Fatigue (verbatim from jc_gd_ng_5domain_verified.inp)
    w("! --- [9C-FAT] 8-CORNER SAME-ELEMENT SIGNED CYCLIC FATIGUE (GB/T 3811 Table 33 & GB 50017 Ch.16) ---")
    for arr_n in [
        "FAT_DOM_SMIN", "FAT_DOM_SMAX", "FAT_DOM_DS", "FAT_DOM_R", "FAT_DOM_DSMX",
        "FAT_DOM_ALW3", "FAT_DOM_NFK3", "FAT_DOM_ALW4", "FAT_DOM_NFK4",
        "FAT_DOM_LIF3", "FAT_DOM_LIF4", "FAT_DOM_EID", "FAT_DOM_X", "FAT_DOM_Y", "FAT_DOM_Z",
    ]:
        w(f"*DIM,{arr_n},ARRAY,5")
    w("*DO,IDZ,1,5")
    w("    FAT_DOM_SMIN(IDZ) = 0.0")
    w("    FAT_DOM_SMAX(IDZ) = 0.0")
    w("    FAT_DOM_DS(IDZ)   = 0.0")
    w("    FAT_DOM_R(IDZ)    = 0.0")
    w("    FAT_DOM_DSMX(IDZ) = 0.0")
    w("    FAT_DOM_ALW3(IDZ) = 0.0")
    w("    FAT_DOM_NFK3(IDZ) = 999.0")
    w("    FAT_DOM_ALW4(IDZ) = 0.0")
    w("    FAT_DOM_NFK4(IDZ) = 999.0")
    w("    FAT_DOM_LIF3(IDZ) = 99999.0")
    w("    FAT_DOM_LIF4(IDZ) = 99999.0")
    w("    FAT_DOM_EID(IDZ)  = 0.0")
    w("    FAT_DOM_X(IDZ)    = 0.0")
    w("    FAT_DOM_Y(IDZ)    = 0.0")
    w("    FAT_DOM_Z(IDZ)    = 0.0")
    w("*ENDDO")
    w("*DIM,T33_K3,ARRAY,8")
    w("*DIM,T33_K4,ARRAY,8")
    w("*DIM,AL_CFAC,ARRAY,8")
    w("T33_K3(1) = 193.9, 157.4, 127.7, 103.7,  84.2,  68.3,  55.4,  45.0")
    w("T33_K4(1) = 116.0,  94.4,  76.6,  62.2,  50.5,  41.0,  33.3,  27.0")
    w("AL_CFAC(1) = 1.55,  1.35,  1.15,  1.00,  0.85,  0.72,  0.60,  0.50")
    w("CLS_IDX = NINT(FAT_WORK_CLASS)")
    w("*IF,CLS_IDX,LT,1,THEN")
    w("    CLS_IDX = 4")
    w("*ENDIF")
    w("*IF,CLS_IDX,GT,8,THEN")
    w("    CLS_IDX = 8")
    w("*ENDIF")
    w("FAT_S1_K3 = T33_K3(CLS_IDX)")
    w("FAT_S1_K4 = T33_K4(CLS_IDX)")
    w("AL_FAC_CUR = AL_CFAC(CLS_IDX)")
    w("MAT_IS_AL = 0")
    w("*IF,TRUSS_E,LT,100000.0,THEN")
    w("    MAT_IS_AL = 1")
    w("*ENDIF")
    w("S_CAP_TRUSS = 0.75*FAT_SIGMA_B")
    w("AL_ALLOW_K3 = (45.0/1.25)*AL_FAC_CUR")
    w("AL_ALLOW_K4 = (32.0/1.25)*AL_FAC_CUR")
    w("FAT_MIN_NFK3 = 999.0")
    w("FAT_MIN_NFK4 = 999.0")
    w("FAT_MAX_DS = 0.0")
    w("FAT_CTRL_DOM = 0.0")
    w("FAT_CTRL_LIF4 = 99999.0")
    w("N_FAT_EL = 0")
    w("*IF,DO_FATIGUE,EQ,1,THEN")
    w("    /POST1")
    w("    ESEL,S,TYPE,,1")
    w("    *GET,MAX_EID,ELEM,0,NUM,MAX")
    w("    *DIM,ARR_DOM,ARRAY,MAX_EID")
    w("    *DIM,TMP_S6,ARRAY,8")
    w("    *DIM,TMP_S1,ARRAY,8")
    w("    *DO,IDTAG,1,5")
    w("        *IF,IDTAG,EQ,1,THEN")
    w("            CMSEL,S,DOM_G1_UPPER")
    w("        *ELSEIF,IDTAG,EQ,2,THEN")
    w("            CMSEL,S,DOM_G2_LOWER")
    w("        *ELSEIF,IDTAG,EQ,3,THEN")
    w("            CMSEL,S,DOM_G2_COL70")
    w("        *ELSEIF,IDTAG,EQ,4,THEN")
    w("            CMSEL,S,DOM_G3_WEB50")
    w("            CMSEL,A,DOM_G3_FIXED")
    w("        *ELSE")
    w("            CMSEL,S,DOM_G4_TOWER50")
    w("        *ENDIF")
    w("        *GET,NTAG_E,ELEM,0,COUNT")
    w("        EC_T = 0")
    w("        *DO,KT,1,NTAG_E")
    w("            EC_T = ELNEXT(EC_T)")
    w("            ARR_DOM(EC_T) = IDTAG")
    w("        *ENDDO")
    w("    *ENDDO")
    w("    CMSEL,S,DOM_G1_UPPER")
    w("    CMSEL,A,DOM_G2_LOWER")
    w("    CMSEL,A,DOM_G2_COL70")
    w("    CMSEL,A,DOM_G3_WEB50")
    w("    CMSEL,A,DOM_G3_FIXED")
    w("    CMSEL,A,DOM_G4_TOWER50")
    w("    *GET,N_FAT_EL,ELEM,0,COUNT")
    w("    *DIM,FAT_EIDS,ARRAY,N_FAT_EL")
    w("    EC_S = 0")
    w("    *DO,KS,1,N_FAT_EL")
    w("        EC_S = ELNEXT(EC_S)")
    w("        FAT_EIDS(KS) = EC_S")
    w("    *ENDDO")
    w("    ETABLE,ERASE")
    w("    SABS,0")
    w("    SET,6")
    w("    ESEL,S,TYPE,,1")
    w("    ETABLE,D6I,SMISC,31")
    w("    ETABLE,Y6I,SMISC,32")
    w("    ETABLE,Z6I,SMISC,34")
    w("    ETABLE,D6J,SMISC,36")
    w("    ETABLE,Y6J,SMISC,37")
    w("    ETABLE,Z6J,SMISC,39")
    w("    SET,1")
    w("    ESEL,S,TYPE,,1")
    w("    ETABLE,D1I,SMISC,31")
    w("    ETABLE,Y1I,SMISC,32")
    w("    ETABLE,Z1I,SMISC,34")
    w("    ETABLE,D1J,SMISC,36")
    w("    ETABLE,Y1J,SMISC,37")
    w("    ETABLE,Z1J,SMISC,39")
    if p.do_png:
        w("    *CFOPEN,fatigue_range,csv")
        w("    *VWRITE")
        w("('element,domain,x1,y1,z1,x2,y2,z2,ds_mpa')")
    w("    *DO,KS,1,N_FAT_EL")
    w("        EC_S = FAT_EIDS(KS)")
    w("        IDM  = NINT(ARR_DOM(EC_S))")
    w("        *GET,D6_V,ELEM,EC_S,ETAB,D6I")
    w("        *GET,Y6_V,ELEM,EC_S,ETAB,Y6I")
    w("        *GET,Z6_V,ELEM,EC_S,ETAB,Z6I")
    w("        *GET,D6J_V,ELEM,EC_S,ETAB,D6J")
    w("        *GET,Y6J_V,ELEM,EC_S,ETAB,Y6J")
    w("        *GET,Z6J_V,ELEM,EC_S,ETAB,Z6J")
    w("        *GET,D1_V,ELEM,EC_S,ETAB,D1I")
    w("        *GET,Y1_V,ELEM,EC_S,ETAB,Y1I")
    w("        *GET,Z1_V,ELEM,EC_S,ETAB,Z1I")
    w("        *GET,D1J_V,ELEM,EC_S,ETAB,D1J")
    w("        *GET,Y1J_V,ELEM,EC_S,ETAB,Y1J")
    w("        *GET,Z1J_V,ELEM,EC_S,ETAB,Z1J")
    w("        TMP_S6(1) = D6_V + Y6_V + Z6_V")
    w("        TMP_S6(2) = D6_V + Y6_V - Z6_V")
    w("        TMP_S6(3) = D6_V - Y6_V + Z6_V")
    w("        TMP_S6(4) = D6_V - Y6_V - Z6_V")
    w("        TMP_S6(5) = D6J_V + Y6J_V + Z6J_V")
    w("        TMP_S6(6) = D6J_V + Y6J_V - Z6J_V")
    w("        TMP_S6(7) = D6J_V - Y6J_V + Z6J_V")
    w("        TMP_S6(8) = D6J_V - Y6J_V - Z6J_V")
    w("        TMP_S1(1) = D1_V + Y1_V + Z1_V")
    w("        TMP_S1(2) = D1_V + Y1_V - Z1_V")
    w("        TMP_S1(3) = D1_V - Y1_V + Z1_V")
    w("        TMP_S1(4) = D1_V - Y1_V - Z1_V")
    w("        TMP_S1(5) = D1J_V + Y1J_V + Z1J_V")
    w("        TMP_S1(6) = D1J_V + Y1J_V - Z1J_V")
    w("        TMP_S1(7) = D1J_V - Y1J_V + Z1J_V")
    w("        TMP_S1(8) = D1J_V - Y1J_V - Z1J_V")
    w("        BEST_NF4  = 1.0E6")
    w("        BEST_NF3  = 1.0E6")
    w("        BEST_ALW4 = S_CAP_TRUSS")
    w("        BEST_ALW3 = S_CAP_TRUSS")
    w("        BEST_SMN  = 0.0")
    w("        BEST_SMX  = 0.0")
    w("        BEST_DS   = 0.0")
    w("        BEST_R    = 0.0")
    w("        *DO,IC,1,8")
    w("            S6_C = TMP_S6(IC)")
    w("            S1_C = TMP_S1(IC)")
    w("            DS_C = ABS(S1_C - S6_C)")
    w("            A6_C = ABS(S6_C)")
    w("            A1_C = ABS(S1_C)")
    w("            *IF,A1_C,GE,A6_C,THEN")
    w("                SPK_C = S1_C")
    w("                SVL_C = S6_C")
    w("                SMX_C = A1_C")
    w("            *ELSE")
    w("                SPK_C = S6_C")
    w("                SVL_C = S1_C")
    w("                SMX_C = A6_C")
    w("            *ENDIF")
    w("            *IF,SMX_C,GT,0.1,THEN")
    w("                RR_C = SVL_C/SPK_C")
    w("                *IF,RR_C,GT,0.999,THEN")
    w("                    RR_C = 0.999")
    w("                *ENDIF")
    w("                *IF,RR_C,LT,-1.0,THEN")
    w("                    RR_C = -1.0")
    w("                *ENDIF")
    w("                SMN_C = RR_C*SMX_C")
    w("            *ELSE")
    w("                RR_C  = 0.0")
    w("                SMN_C = 0.0")
    w("            *ENDIF")
    w("            *IF,MAT_IS_AL,EQ,1,THEN")
    w("                ALW3_C = AL_ALLOW_K3")
    w("                ALW4_C = AL_ALLOW_K4")
    w("                DEN_DS = DS_C")
    w("                *IF,DEN_DS,LT,0.1,THEN")
    w("                    DEN_DS = 0.1")
    w("                *ENDIF")
    w("                NF3_C = ALW3_C/DEN_DS")
    w("                NF4_C = ALW4_C/DEN_DS")
    w("            *ELSE")
    w("                *IF,SMX_C,LE,0.5,THEN")
    w("                    ALW3_C = S_CAP_TRUSS")
    w("                    ALW4_C = S_CAP_TRUSS")
    w("                    NF3_C  = 999.0")
    w("                    NF4_C  = 999.0")
    w("                *ELSE")
    w("                    *IF,RR_C,LE,0.0,THEN")
    w("                        ALW3_C = (5.0/(3.0 - 2.0*RR_C))*FAT_S1_K3")
    w("                        ALW4_C = (5.0/(3.0 - 2.0*RR_C))*FAT_S1_K4")
    w("                    *ELSE")
    w("                        DEN3_C = 1.0 - (1.0 - FAT_S1_K3/(0.45*FAT_SIGMA_B))*RR_C")
    w("                        *IF,DEN3_C,LT,0.05,THEN")
    w("                            DEN3_C = 0.05")
    w("                        *ENDIF")
    w("                        ALW3_C = 1.67*FAT_S1_K3/DEN3_C")
    w("                        DEN4_C = 1.0 - (1.0 - FAT_S1_K4/(0.45*FAT_SIGMA_B))*RR_C")
    w("                        *IF,DEN4_C,LT,0.05,THEN")
    w("                            DEN4_C = 0.05")
    w("                        *ENDIF")
    w("                        ALW4_C = 1.67*FAT_S1_K4/DEN4_C")
    w("                    *ENDIF")
    w("                    *IF,ALW3_C,GT,S_CAP_TRUSS,THEN")
    w("                        ALW3_C = S_CAP_TRUSS")
    w("                    *ENDIF")
    w("                    *IF,ALW4_C,GT,S_CAP_TRUSS,THEN")
    w("                        ALW4_C = S_CAP_TRUSS")
    w("                    *ENDIF")
    w("                    NF3_C = ALW3_C/SMX_C")
    w("                    NF4_C = ALW4_C/SMX_C")
    w("                *ENDIF")
    w("            *ENDIF")
    w("            TAKE_C = 0")
    w("            *IF,NF4_C,LT,BEST_NF4 - 1.0E-5,THEN")
    w("                TAKE_C = 1")
    w("            *ELSEIF,ABS(NF4_C - BEST_NF4),LE,1.0E-5,THEN")
    w("                *IF,DS_C,GT,BEST_DS,THEN")
    w("                    TAKE_C = 1")
    w("                *ENDIF")
    w("            *ENDIF")
    w("            *IF,TAKE_C,EQ,1,THEN")
    w("                BEST_NF4  = NF4_C")
    w("                BEST_NF3  = NF3_C")
    w("                BEST_ALW4 = ALW4_C")
    w("                BEST_ALW3 = ALW3_C")
    w("                BEST_SMN  = SMN_C")
    w("                BEST_SMX  = SMX_C")
    w("                BEST_DS   = DS_C")
    w("                BEST_R    = RR_C")
    w("            *ENDIF")
    w("        *ENDDO")
    if p.do_png:
        w("        NI_A=NELEM(EC_S,1)")
        w("        NI_B=NELEM(EC_S,2)")
        for axis in "XYZ":
            for end in "AB":
                w(f"        {axis}_{end}=N{axis}(NI_{end})")
        w("        *VWRITE,EC_S,IDM,X_A,Y_A,Z_A,X_B,Y_B,Z_B,BEST_DS")
        w("(F9.0,',',F3.0,7(',',F13.5))")
    w("        *IF,BEST_DS,GT,FAT_DOM_DSMX(IDM),THEN")
    w("            FAT_DOM_DSMX(IDM) = BEST_DS")
    w("        *ENDIF")
    w("        UPD_DOM = 0")
    w("        *IF,BEST_SMX,GT,0.5,THEN")
    w("            *IF,BEST_NF4,LT,FAT_DOM_NFK4(IDM) - 1.0E-4,THEN")
    w("                UPD_DOM = 1")
    w("            *ELSEIF,ABS(BEST_NF4 - FAT_DOM_NFK4(IDM)),LE,1.0E-4,THEN")
    w("                *IF,BEST_DS,GT,FAT_DOM_DS(IDM),THEN")
    w("                    UPD_DOM = 1")
    w("                *ENDIF")
    w("            *ENDIF")
    w("        *ENDIF")
    w("        *IF,UPD_DOM,EQ,1,THEN")
    w("            FAT_DOM_SMIN(IDM) = BEST_SMN")
    w("            FAT_DOM_SMAX(IDM) = BEST_SMX")
    w("            FAT_DOM_DS(IDM)   = BEST_DS")
    w("            FAT_DOM_R(IDM)    = BEST_R")
    w("            FAT_DOM_ALW3(IDM) = BEST_ALW3")
    w("            FAT_DOM_NFK3(IDM) = BEST_NF3")
    w("            FAT_DOM_ALW4(IDM) = BEST_ALW4")
    w("            FAT_DOM_NFK4(IDM) = BEST_NF4")
    w("            FAT_DOM_EID(IDM)  = EC_S")
    w("            NI_D = NELEM(EC_S,1)")
    w("            NJ_D = NELEM(EC_S,2)")
    w("            FAT_DOM_X(IDM) = 0.5*(NX(NI_D)+NX(NJ_D))")
    w("            FAT_DOM_Y(IDM) = 0.5*(NY(NI_D)+NY(NJ_D))")
    w("            FAT_DOM_Z(IDM) = 0.5*(NZ(NI_D)+NZ(NJ_D))")
    w("            *IF,BEST_DS,LE,1.0,THEN")
    w("                FAT_DOM_LIF3(IDM) = 100000.0")
    w("                FAT_DOM_LIF4(IDM) = 100000.0")
    w("            *ELSE")
    w("                *IF,MAT_IS_AL,EQ,1,THEN")
    w("                    L3_W = 200.0*((45.0/BEST_DS)**3.4)")
    w("                    L4_W = 200.0*((32.0/BEST_DS)**3.4)")
    w("                *ELSE")
    w("                    L3_W = 200.0*((FAT_DS2E6_K3/BEST_DS)**FAT_M_SLOPE)")
    w("                    L4_W = 200.0*((FAT_DS2E6_K4/BEST_DS)**FAT_M_SLOPE)")
    w("                *ENDIF")
    w("                *IF,L3_W,GT,100000.0,THEN")
    w("                    L3_W = 100000.0")
    w("                *ENDIF")
    w("                *IF,L4_W,GT,100000.0,THEN")
    w("                    L4_W = 100000.0")
    w("                *ENDIF")
    w("                FAT_DOM_LIF3(IDM) = L3_W")
    w("                FAT_DOM_LIF4(IDM) = L4_W")
    w("            *ENDIF")
    w("        *ENDIF")
    w("    *ENDDO")
    w("    *DO,IDM,1,5")
    w("        *IF,FAT_DOM_NFK3(IDM),LT,FAT_MIN_NFK3,THEN")
    w("            FAT_MIN_NFK3 = FAT_DOM_NFK3(IDM)")
    w("        *ENDIF")
    w("        *IF,FAT_DOM_NFK4(IDM),LT,FAT_MIN_NFK4,THEN")
    w("            FAT_MIN_NFK4 = FAT_DOM_NFK4(IDM)")
    w("            FAT_CTRL_DOM = IDM")
    w("            FAT_CTRL_LIF4 = FAT_DOM_LIF4(IDM)")
    w("        *ENDIF")
    w("        *IF,FAT_DOM_DSMX(IDM),GT,FAT_MAX_DS,THEN")
    w("            FAT_MAX_DS = FAT_DOM_DSMX(IDM)")
    w("        *ENDIF")
    w("    *ENDDO")
    w("    *CFOPEN,fatigue_summary,txt")
    if p.do_png:
        w("    *CFCLOS")
    w("    *VWRITE,CLS_IDX,MAT_IS_AL,N_FAT_EL,FAT_SIGMA_B,FAT_S1_K3,FAT_S1_K4")
    w("('FATIGUE_CONFIG: WORK_CLASS=E',F2.0,' IS_AL=',F2.0,' ELEMS=',F6.0,' SIGMA_B=',F6.1,' S1_K3=',F6.1,' S1_K4=',F6.1)")
    w("    *VWRITE,FAT_MIN_NFK3,FAT_MIN_NFK4,FAT_MAX_DS,FAT_CTRL_DOM")
    w("('FATIGUE_OVERALL: MIN_NF_K3=',F7.2,' MIN_NF_K4=',F7.2,' MAX_DELTA_S=',F7.2,' CTRL_DOM=',F4.1)")
    w("    *DO,IDM,1,5")
    w("        V_EID  = FAT_DOM_EID(IDM)")
    w("        V_SMN  = FAT_DOM_SMIN(IDM)")
    w("        V_SMX  = FAT_DOM_SMAX(IDM)")
    w("        V_DS   = FAT_DOM_DS(IDM)")
    w("        V_DSMX = FAT_DOM_DSMX(IDM)")
    w("        V_RR   = FAT_DOM_R(IDM)")
    w("        V_AK3  = FAT_DOM_ALW3(IDM)")
    w("        V_NK3  = FAT_DOM_NFK3(IDM)")
    w("        V_AK4  = FAT_DOM_ALW4(IDM)")
    w("        V_NK4  = FAT_DOM_NFK4(IDM)")
    w("        V_LF4  = FAT_DOM_LIF4(IDM)")
    w("        V_XC   = FAT_DOM_X(IDM)")
    w("        V_YC   = FAT_DOM_Y(IDM)")
    w("        V_ZC   = FAT_DOM_Z(IDM)")
    w("        *VWRITE,IDM,V_EID,V_SMN,V_SMX,V_DS,V_DSMX,V_RR,V_AK3,V_NK3,V_AK4,V_NK4,V_LF4,V_XC,V_YC,V_ZC")
    w("('DOM_',F2.0,': ELEM=',F6.0,' SMIN=',F7.2,' SMAX=',F7.2,' DS=',F6.2,' DSMX=',F6.2,' R=',F6.3,' K3=(',F6.1,',nf=',F6.2,') K4=(',F6.1,',nf=',F6.2,') LIFE_1E4=',F8.1,' XYZ=(',F7.1,',',F6.1,',',F6.1,')')")
    w("    *ENDDO")
    w("    *CFCLOS")
    w("    ALLSEL,ALL")
    w("*ENDIF")

    # Optional PNG contour render of LC2 displacement & primary stress
    w("*IF,DO_PNG,EQ,1,THEN")
    w("    SET,2")
    w("    ALLSEL,ALL")
    w("    /GRAPHICS,POWER")
    if not p.do_png:
        w("    /ESHAPE,2.2")
    w("    /TYPE,1,3")
    w("    /SHADE,1,1")
    w("    /GLINE,1,-1")
    w("    /DEVICE,VECTOR,OFF")
    w("    /RGB,INDEX,100,100,100,0")
    w("    /RGB,INDEX,80,80,80,13")
    w("    /RGB,INDEX,60,60,60,14")
    w("    /RGB,INDEX,0,0,0,15")
    w("    /SHOW,PNG,,0")
    w("    PNGR,COMP,1,-1")
    w("    PNGR,ORIENT,HORIZ")
    w("    PNGR,COLOR,2")
    w("    PNGR,TMOD,1")
    w("    /GFILE,1200")
    w("    /VIEW,1,1.0,0.55,1.25")
    w("    /VUP,1,Y")
    w("    /AUTO,1")
    w("    /DIST,1,1.12,1")
    w("    /DSCALE,1,AUTO")
    w("    /PLOPTS,INFO,1")
    w("    /PLOPTS,LEG1,1")
    w("    /PLOPTS,LEG2,0")
    w("    /PLOPTS,LEG3,1")
    w("    /PLOPTS,FRAME,0")
    w("    /PLOPTS,DATE,0")
    w("    /TRIAD,LBOT")
    if p.do_png:
        raise ValueError("仅支持当前标准材料和名义命令流预检。")
        for command in lc2_plot_commands():
            w(command)
        # Re-select just the primary members after plotting the plate underside.
        w("    CMSEL,S,DOM_G1_UPPER")
        w("    CMSEL,A,DOM_G2_LOWER")
        w("    CMSEL,A,DOM_G2_COL70")
        w("    CMSEL,A,DOM_G3_WEB50")
        w("    CMSEL,A,DOM_G3_FIXED")
        w("    CMSEL,A,DOM_G4_TOWER50")
        w("    NSLE,S")
        w(f"    /TITLE,JC-GD-NG ({p.n1},{p.n2}) LC2 Primary Frame Elastic Strain (mm/mm)")
        w("    PLNSOL,EPEL,EQV,0")
    else:
        # Retain byte-identical non-plot macros for existing cache verification.
        w("    ESEL,S,TYPE,,1")
        w("    ESEL,A,TYPE,,3")
        w("    NSLE,S")
        w(f"    /TITLE,JC-GD-NG ({p.n1},{p.n2}) LC2 Total Displacement USUM (mm)")
        w("    PLNSOL,U,SUM,0")
        w("    CMSEL,S,DOM_G1_UPPER")
        w("    CMSEL,A,DOM_G2_LOWER")
        w("    CMSEL,A,DOM_G2_COL70")
        w("    CMSEL,A,DOM_G3_WEB50")
        w("    CMSEL,A,DOM_G3_FIXED")
        w("    CMSEL,A,DOM_G4_TOWER50")
        w("    NSLE,S")
        description = "Frame" if p.do_png else "Steel"
        w(f"    /TITLE,JC-GD-NG ({p.n1},{p.n2}) LC2 Primary {description} Von Mises Stress (MPa)")
        w("    PLNSOL,S,EQV,0")
    w("    /SHOW,CLOSE")
    w("    ALLSEL,ALL")
    w("*ENDIF")
    w("")
    w("! --- [9D] OPTIONAL 12-MODE BLOCK LANCZOS MODAL ANALYSIS (PRESTRESSED LC1 BY DEFAULT, MATCHING CH3) ---")
    w("F_MODE1 = 0.0")
    w("F_MODE2 = 0.0")
    w("F_MODE3 = 0.0")
    w("*IF,DO_MODAL,EQ,1,THEN")
    w("    FINISH")
    w("    *IF,MODAL_PRESTRESS,EQ,1,THEN")
    w("        /SOLU")
    w("        ANTYPE,STATIC")
    w("        NLGEOM,OFF")
    w("        PSTRES,ON")
    w("        ALLSEL,ALL")
    w("        FDELE,ALL,ALL")
    w("        SFEDELE,ALL,ALL,PRES")
    w("        ACEL,0.0,GRAV_Y,0.0")
    w("        CMSEL,S,EL_DK_P35")
    w("        SFE,ALL,2,PRES,,P_MID_UNIF")
    w("        CMSEL,S,ND_PLAT_LEFT")
    w("        F,ALL,FY,-LIVE_END_N/N_PLAT_LEFT")
    w("        CMSEL,S,ND_PLAT_RIGHT")
    w("        F,ALL,FY,-LIVE_END_N/N_PLAT_RIGHT")
    w("        ALLSEL,ALL")
    w("        SOLVE")
    w("        FINISH")
    w("        /SOLU")
    w("        ANTYPE,MODAL")
    w("        PSTRES,ON")
    w("        MODOPT,LANB,12")
    w("        MXPAND,12,,,YES")
    w("        ALLSEL,ALL")
    w("        SOLVE")
    w("        FINISH")
    w("    *ELSE")
    w("        /SOLU")
    w("        ALLSEL,ALL")
    w("        FDELE,ALL,ALL")
    w("        SFEDELE,ALL,ALL,PRES")
    w("        ACEL,0.0,0.0,0.0")
    w("        ANTYPE,MODAL")
    w("        PSTRES,OFF")
    w("        MODOPT,LANB,12")
    w("        MXPAND,12,,,YES")
    w("        ALLSEL,ALL")
    w("        SOLVE")
    w("        FINISH")
    w("    *ENDIF")
    w("    /POST1")
    w("    *GET,F_MODE1,MODE,1,FREQ")
    w("    *GET,F_MODE2,MODE,2,FREQ")
    w("    *GET,F_MODE3,MODE,3,FREQ")
    if p.do_png:
        w("    /SHOW,PNG,,0")
        w("    /GFILE,1200")
        w("    /DSCALE,1,AUTO")
        for mode in (1, 2, 3):
            w("    ALLSEL,ALL")
            w(f"    SET,1,{mode}")
            w("    ESEL,S,TYPE,,1")
            w("    ESEL,A,TYPE,,3")
            w("    NSLE,S")
            w(f"    /TITLE,JC-GD-NG ({p.n1},{p.n2}) Mode {mode} - Normalized Displacement")
            w("    PLNSOL,U,SUM,0")
        w("    /SHOW,CLOSE")
    w("    ALLSEL,ALL")
    w("*ENDIF")

    # [10] Write structured results_summary.txt & metrics.csv
    w("! --- [10] WRITE MACHINE-READABLE SUMMARY ---")
    w("ALLSEL,ALL")
    w("*CFOPEN,results_summary,txt")
    w("*VWRITE,N1_BAYS,N2_BAYS,L_SPAN_MM,L_CANT_MM,N_SUP1,N_SUP2,N_SUP3,N_SUP4")
    w("('GEOM_SUP:     N1=',F2.0,' N2=',F2.0,' L_SPAN=',F7.1,' L_CANT=',F7.1,' SUP=(',F2.0,',',F2.0,',',F2.0,',',F2.0,')')")
    w("*VWRITE,UPPER_B,UPPER_H,UPPER_T,LOWER_B,LOWER_H,LOWER_T,COL70_T")
    w("('PARAMS_CHORD: UPPER=',F5.1,'x',F5.1,'x',F4.1,' LOWER=',F5.1,'x',F5.1,'x',F4.1,' COL70_T=',F4.1)")
    w("*VWRITE,N_NODES_TOT,N_ELEMS_TOT,N_BEAMS_TOT,N_DECK_MID,N_DECK_LINC,N_PLAT_LEFT,N_PLAT_RIGHT,N_WIND_NODES")
    w("('MESH_COUNTS:  NODES=',F8.0,' ELEMS=',F8.0,' BEAMS=',F8.0,' MID_N=',F5.0,' LINC_N=',F5.0,' LPLAT_N=',F4.0,' RPLAT_N=',F4.0,' WIND_N=',F6.0)")
    w("*VWRITE,M_TOT_KG,M_STEEL_KG,M_G6_KG,M_G1_KG,M_G2_KG,M_G2C_KG,M_G3_KG,M_G3F_KG,M_G4_KG,M_GRD_KG,M_FLG_KG")
    w("('MASS_KG:      TOT=',F8.2,' STEEL=',F8.2,' G6_PLT=',F7.2,' G1=',F7.2,' G2=',F7.2,' G2C=',F6.2,' G3=',F7.2,' G3F=',F6.2,' G4=',F7.2,' GRD=',F6.2,' FLG=',F6.2)")
    w("*VWRITE,F_MODE1,F_MODE2,F_MODE3")
    w("('MODAL_HZ:     F1=',F7.3,' F2=',F7.3,' F3=',F7.3)")
    w("*DO,ILC,1,6")
    w("    V_RFX = LC_RFX(ILC)")
    w("    V_RFY = LC_RFY(ILC)")
    w("    V_RFZ = LC_RFZ(ILC)")
    w("    V_UYMIN = LC_UYMIN(ILC)")
    w("    V_UYMID = LC_UYMID(ILC)")
    w("    V_UYTIP = LC_UYTIP(ILC)")
    w("    V_USUM = LC_USUM(ILC)")
    w("    V_UZMAX = LC_UZMAX(ILC)")
    w("    V_SMAX = LC_SMAX(ILC)")
    w("    V_SMAIN = LC_SMAIN(ILC)")
    w("    V_SMSEC = LC_SMSEC(ILC)")
    w("    V_SMX = LC_SMX(ILC)")
    w("    V_SMY = LC_SMY(ILC)")
    w("    V_SMZ = LC_SMZ(ILC)")
    w("    V_SG1 = LC_SG1(ILC)")
    w("    V_SG2 = LC_SG2(ILC)")
    w("    V_SG2C = LC_SG2C(ILC)")
    w("    V_SG3 = LC_SG3(ILC)")
    w("    V_SG4 = LC_SG4(ILC)")
    w("    V_SGRD = LC_SGRD(ILC)")
    w("    *VWRITE,ILC,V_RFX,V_RFY,V_RFZ,V_UYMIN,V_UYMID,V_UYTIP,V_USUM,V_UZMAX")
    w("('LC',F2.0,'_DISP:   RF=(',F8.1,',',F10.1,',',F8.1,') UYMIN=',F8.3,' UYMID=',F8.3,' UYTIP=',F8.3,' USUM=',F8.3,' UZMAX=',F8.3)")
    w("    *VWRITE,ILC,V_SMAIN,V_SMAX,V_SMSEC,V_SMX,V_SMY,V_SMZ")
    w("('LC',F2.0,'_STRESS: SMAIN=',F7.2,' SALL=',F7.2,' PRI_SEC=',F3.0,' PRI_XYZ=(',F7.1,',',F6.1,',',F6.1,')')")
    w("    *VWRITE,ILC,V_SG1,V_SG2,V_SG2C,V_SG3,V_SG4,V_SGRD")
    w("('LC',F2.0,'_DOMAIN: SG1=',F7.2,' SG2=',F7.2,' SG2C=',F7.2,' SG3=',F7.2,' SG4=',F7.2,' SGRD=',F7.2)")
    w("*ENDDO")
    w("*VWRITE,N_SHELL_TOT,M_SH_TOT,SH_LC7_P35,WREL_P35,SH_LC7_P17,WREL_P17,RFY_LC7")
    w("('LC7_SHELL:    ELEMS=',F6.0,' MASS=',F7.2,' P35_S=',F6.2,' P35_W=',F5.2,' P17_S=',F6.2,' P17_W=',F5.2,' RFY=',F10.1)")
    w("*CFCLOS")

    w("*CFOPEN,metrics,csv")
    w("*VWRITE,'metric','value','unit'")
    w("(A6,',',A5,',',A4)")
    metrics_rows = [
        ("n1_bays", "N1_BAYS", "count"),
        ("n2_bays", "N2_BAYS", "count"),
        ("l_span_mm", "L_SPAN_MM", "mm"),
        ("l_cant_mm", "L_CANT_MM", "mm"),
        ("l_cant_nom_mm", "L_CANT_NOM_MM", "mm"),
        ("n_sup1", "N_SUP1", "count"),
        ("n_sup2", "N_SUP2", "count"),
        ("n_sup3", "N_SUP3", "count"),
        ("n_sup4", "N_SUP4", "count"),
        ("n_plat_left", "N_PLAT_LEFT", "count"),
        ("n_plat_right", "N_PLAT_RIGHT", "count"),
        ("n_nodes", "N_NODES_TOT", "count"),
        ("n_elems", "N_ELEMS_TOT", "count"),
        ("n_beams", "N_BEAMS_TOT", "count"),
        ("mass_tot_kg", "M_TOT_KG", "kg"),
        ("mass_steel_kg", "M_STEEL_KG", "kg"),
        ("mass_g6_kg", "M_G6_KG", "kg"),
        ("lc1_rfy_n", "LC_RFY(1)", "N"),
        ("lc1_uytip_mm", "LC_UYTIP(1)", "mm"),
        ("lc1_uymid_mm", "LC_UYMID(1)", "mm"),
        ("lc1_usum_mm", "LC_USUM(1)", "mm"),
        ("lc1_smain_mpa", "LC_SMAIN(1)", "MPa"),
        ("lc2_rfy_n", "LC_RFY(2)", "N"),
        ("lc2_rfz_n", "LC_RFZ(2)", "N"),
        ("lc2_uytip_mm", "LC_UYTIP(2)", "mm"),
        ("lc2_uymid_mm", "LC_UYMID(2)", "mm"),
        ("lc2_usum_mm", "LC_USUM(2)", "mm"),
        ("lc2_uzmax_mm", "LC_UZMAX(2)", "mm"),
        ("lc2_smain_mpa", "LC_SMAIN(2)", "MPa"),
        ("lc2_sg1_mpa", "LC_SG1(2)", "MPa"),
        ("lc2_sg2_mpa", "LC_SG2(2)", "MPa"),
        ("lc2_sg3_mpa", "LC_SG3(2)", "MPa"),
        ("lc2_sg4_mpa", "LC_SG4(2)", "MPa"),
        ("lc4_smain_mpa", "LC_SMAIN(4)", "MPa"),
        ("lc5_rfy_n", "LC_RFY(5)", "N"),
        ("lc5_uytip_mm", "LC_UYTIP(5)", "mm"),
        ("lc5_uymid_mm", "LC_UYMID(5)", "mm"),
        ("lc5_smain_mpa", "LC_SMAIN(5)", "MPa"),
        ("lc6_rfy_n", "LC_RFY(6)", "N"),
        ("lc6_smain_mpa", "LC_SMAIN(6)", "MPa"),
        ("n_shell_elems", "N_SHELL_TOT", "count"),
        ("lc7_p35_mpa", "SH_LC7_P35", "MPa"),
        ("lc7_p35_wrel_mm", "WREL_P35", "mm"),
        ("lc7_p17_mpa", "SH_LC7_P17", "MPa"),
        ("lc7_p17_wrel_mm", "WREL_P17", "mm"),
        ("lc7_p11_mpa", "SH_LC7_P11", "MPa"),
        ("lc7_p18_mpa", "SH_LC7_P18", "MPa"),
        ("lc7_p16_mpa", "SH_LC7_P16", "MPa"),
        ("fat_min_nf_k3", "FAT_MIN_NFK3", "ratio"),
        ("fat_min_nf_k4", "FAT_MIN_NFK4", "ratio"),
        ("fat_max_ds_mpa", "FAT_MAX_DS", "MPa"),
        ("fat_ctrl_dom", "FAT_CTRL_DOM", "id"),
        ("fat_ctrl_life4_1e4", "FAT_CTRL_LIF4", "1e4cyc"),
        ("fat_dom1_nfk4", "FAT_DOM_NFK4(1)", "ratio"),
        ("fat_dom2_nfk4", "FAT_DOM_NFK4(2)", "ratio"),
        ("fat_dom3_nfk4", "FAT_DOM_NFK4(3)", "ratio"),
        ("fat_dom4_nfk4", "FAT_DOM_NFK4(4)", "ratio"),
        ("fat_dom5_nfk4", "FAT_DOM_NFK4(5)", "ratio"),
        ("modal_prestress", "MODAL_PRESTRESS", "flag"),
        ("f_mode1_hz", "F_MODE1", "Hz"),
        ("f_mode2_hz", "F_MODE2", "Hz"),
        ("f_mode3_hz", "F_MODE3", "Hz"),
    ]
    for m_key, m_expr, m_unit in metrics_rows:
        w(f"V_MET = {m_expr}")
        w("*VWRITE,V_MET")
        w(f"('{m_key},',F14.4,',{m_unit}')")
    w("*CFCLOS")
    w("/GOPR")
    w("FINISH")

    out_mac.parent.mkdir(parents=True, exist_ok=True)
    out_mac.write_text("\n".join(lines_out) + "\n", encoding="ascii")

    return {
        "n1": p.n1,
        "n2": p.n2,
        "material": p.material,
        "kps": len(kps)-len(unused_p12),
        "lines": len(line_tuples),
        "p12_stringers": rail_checks,
        "p12_seats": rail_seats,
        "n_steps_per_side": n_steps,
        "stair_mapping": mapping.audit(),
        "arm_delta_mm":p.arm_delta_mm, "arm_offset_xy_mm":[arm_x, arm_y],
        "fixed_span": layout_spec(p.n1,p.n2,delta),
        "x_pin_l_mm": x_pin_l,
        "x_pin_r_mm": x_pin_r,
        "l_span_mm": l_span_mm,
        "l_cant_mm": l_cant_mm,
        "veh_len_mm": veh_len_mm,
        "wind_anet_m2": wind_anet,
        "model_revision": "P12-ordered-seated_P16-CAD-perimeter-v3",
        "p16_support_verified": False,
        "analysis_scope": "screening_only",
        "mac_sha256": hashlib.sha256(out_mac.read_bytes()).hexdigest(),
        "mac_path": str(out_mac),
    }
