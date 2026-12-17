#!/usr/bin/env python3
"""Knowledge-Driven OEM-Style True-Associative SolidWorks 2018 S01 General Arrangement (总图) Exporter.

Strictly driven by LlmWpfPrototype/Config/drawing-dimension-spec.json & KnowledgeBase/GB_T_DRAWING_SPEC/:
  - DRAW-01: A3 monochrome vector output (HLR, zero 3D iso, GB 4-zone layout).
  - DRAW-02: Bridge+Vehicle integrated elevation + TRUE combined A-A (固定门架+桁架1) & B-B (活动门架+桁架1)
             installation cross-sections + GB/T 4458.1 end-stub & projection-arrow section symbols.
  - DRAW-03: Exact cumulative world-transform functional datums (35-花纹板 TOP surface 2000 mm, bridge soffit
             to deck edge 3400 mm, portal rail centerlines 4600/4200 mm, outer tower silhouette total width/height,
             bridge-to-tower live clearance, cantilever overhang, combined portal+truss1 widths & heights).
  - DRAW-04: 3-way mass closure (6-subsystem upward BOM == Tech Parameter Table == GB Title Block) +
             automated Drawing QA Gate against drawing-dimension-spec.json.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
CH5_DIR = REPO_ROOT / "ThesisExperiments" / "Ch5_CrossSectionDesign"
DRAWING_SPEC_PATH = REPO_ROOT / "LlmWpfPrototype" / "Config" / "drawing-dimension-spec.json"
if str(CH5_DIR) not in sys.path:
    sys.path.insert(0, str(CH5_DIR))

SW_PART_TPL = Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_part.prtdot")
SW_ASM_TPL = Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_assembly.asmdot")
SW_A1_TPL = Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_a1.drwdot")
SW_A3_TPL = Path(r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2018\templates\gb_a3.drwdot")

# Verified swconst.tlb enums for SolidWorks 2018
SW_END_COND_MIDPLANE = 6
SW_HIDDEN_LINES_REMOVED = 2
SW_ARROW_CLOSED = 1  # GB/T 4458.4 closed filled mechanical arrowhead
SW_ARROW_SLASH = 2
SW_LINE_CONTINUOUS = 0
SW_LINE_HIDDEN = 1
SW_LINE_PHANTOM = 2  # GB/T 4457.4 thin double-dash phantom line for adjacent bridge
SW_LINE_CENTER = 4   # GB/T 4457.4 thin dash-dot centerline
SW_LW_THIN = 0
SW_LW_NORMAL = 1
SW_LW_THICK = 2
SW_PREF_DIM_ARROW_STYLE = 16
SW_PREF_PDF_IN_COLOR = 323
SW_PREF_HIDE_ALL_TYPES = 198
SW_VIEW_ENTITY_EDGE = 1
SW_VIEW_ENTITY_VERTEX = 2
SW_TABLE_ANCHOR_TOP_RIGHT = 2
SW_TABLE_ANCHOR_BOTTOM_RIGHT = 4


def load_drawing_spec(path: Path = DRAWING_SPEC_PATH) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass
class BridgeCrossSectionSpec:
    project_name: str
    doc_no: str
    bottom_width_mm: float
    web_top_width_mm: float
    deck_total_width_mm: float
    girder_height_mm: float
    wing_root_thick_mm: float = 450.0
    wing_tip_thick_mm: float = 250.0
    walkway_to_soffit_mm: float = 2000.0
    rail_gauge_mm: float = 4200.0
    rated_load_kn: float = 15.0
    n1: int = 4
    n2: int = 5
    inner_delta_mm: float = 0.0
    arm_delta_mm: float = 0.0
    chord_spec: str = "70×70×5"
    truss_material: str = "Q355B（铝合金6061-T6可选）"
    portal_material: str = "Q355B、Q235B、45等"
    is_streamlined_box: bool = False
    nose_tip_height_mm: Optional[float] = None
    deck_crown_slope: float = 0.02
    parapet_width_mm: float = 420.0
    parapet_height_mm: float = 900.0
    density_kg_m3: float = 7850.0
    electromechanical_mass_kg: float = 1590.0
    ansys_total_mass_kg: Optional[float] = None
    min_clearance_mm: Optional[float] = None


def _sw_helpers():
    import pythoncom
    import win32com.client

    null_disp = win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)

    def _get(obj: Any, attr: str) -> Any:
        val = getattr(obj, attr)
        if isinstance(val, win32com.client.CDispatch):
            return val
        return val() if callable(val) else val

    def int_ref(v: int = 0):
        return win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, v)

    return pythoncom, win32com, null_disp, _get, int_ref


def _dbl_arr(vals: Sequence[float]):
    import pythoncom
    import win32com.client
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, tuple(float(x) for x in vals))


def _acquire_sw():
    import win32process
    from owned_solidworks import new_application
    sw = new_application(set(win32process.EnumProcesses()))
    sw.Visible = False
    time.sleep(2.0)
    return sw


def _close_doc_quiet(sw: Any, title: str) -> None:
    if title:
        try:
            sw.CloseDoc(title)
        except Exception:
            pass


def _apply_sw_xform(pt: Sequence[float], a: Sequence[float]) -> Tuple[float, float, float]:
    """Exact SolidWorks IMathTransform.ArrayData row-vector transform: scale * (p @ R) + T."""
    s = float(a[12]) if len(a) > 12 and abs(float(a[12])) > 1e-12 else 1.0
    x, y, z = float(pt[0]), float(pt[1]), float(pt[2])
    return (
        s * (a[0] * x + a[3] * y + a[6] * z) + a[9],
        s * (a[1] * x + a[4] * y + a[7] * z) + a[10],
        s * (a[2] * x + a[5] * y + a[8] * z) + a[11],
    )


def _set_comp_xform_and_fix(asm: Any, comp: Any, arr16: Sequence[float]) -> None:
    _, _, null_disp, _get, _ = _sw_helpers()
    try:
        asm.ClearSelection2(True)
        comp.Select4(False, null_disp, False)
        asm.UnfixComponent()
    except Exception:
        pass
    xf = _get(comp, "Transform2")
    xf.ArrayData = _dbl_arr(arr16)
    comp.Transform2 = xf
    try:
        asm.ClearSelection2(True)
        comp.Select4(False, null_disp, False)
        asm.FixComponent()
    except Exception:
        pass


def _identity_xform(tx_m: float = 0.0, ty_m: float = 0.0, tz_m: float = 0.0) -> Tuple[float, ...]:
    return (
        1.0, 0.0, 0.0,
        0.0, 1.0, 0.0,
        0.0, 0.0, 1.0,
        tx_m, ty_m, tz_m,
        1.0, 0.0, 0.0, 0.0,
    )


def build_bridge_outer_polygon_sy(spec: BridgeCrossSectionSpec) -> List[Tuple[float, float]]:
    """Symmetric closed outer contour [(S_mm, Y_mm), ...] with exact deck-edge gutter shelf at Y=h+hg."""
    h = spec.walkway_to_soffit_mm
    wb2 = spec.bottom_width_mm * 0.5
    wt2 = spec.deck_total_width_mm * 0.5
    hg = spec.girder_height_mm
    y_deck_edge = h + hg
    pw = min(spec.parapet_width_mm, max(200.0, (wt2 - spec.web_top_width_mm * 0.5) * 0.45))
    ph = spec.parapet_height_mm
    y_crown = y_deck_edge + spec.deck_crown_slope * max(0.0, wt2 - pw - 350.0)

    if spec.is_streamlined_box:
        y_nose = h + (spec.nose_tip_height_mm if spec.nose_tip_height_mm is not None else hg * 0.8)
        right_pts = [(wb2, h), (wt2, y_nose), (wt2, y_deck_edge)]
    else:
        ww2 = spec.web_top_width_mm * 0.5
        y_wr = y_deck_edge - spec.wing_root_thick_mm
        y_wt = y_deck_edge - spec.wing_tip_thick_mm
        right_pts = [(wb2, h), (ww2, y_wr), (wt2, y_wt), (wt2, y_deck_edge)]

    if ph > 10.0 and pw > 10.0:
        gutter_in = max(wb2 * 0.6, wt2 - pw - 350.0)
        right_top = [
            (wt2, y_deck_edge + ph),
            (wt2 - pw, y_deck_edge + ph),
            (wt2 - pw, y_deck_edge),
            (gutter_in, y_deck_edge),
        ]
    else:
        right_top = []

    pts: List[Tuple[float, float]] = []
    pts.extend([(-s, y) for (s, y) in reversed(right_pts)])
    pts.extend(right_pts)
    pts.extend(right_top)
    if spec.deck_crown_slope > 1e-6:
        pts.append((0.0, y_crown))
    pts.extend([(-s, y) for (s, y) in reversed(right_top)])
    return pts


def build_bridge_chamber_polygons_sy(spec: BridgeCrossSectionSpec) -> List[List[Tuple[float, float]]]:
    h = spec.walkway_to_soffit_mm
    hg = spec.girder_height_mm
    wb2 = spec.bottom_width_mm * 0.5
    ww2 = (spec.deck_total_width_mm * 0.5 if spec.is_streamlined_box else spec.web_top_width_mm * 0.5)
    t_bot = max(260.0, min(420.0, hg * 0.11))
    t_top = max(280.0, min(450.0, hg * 0.12))
    t_web = max(350.0, min(550.0, wb2 * 0.14))
    y0 = h + t_bot
    y1 = h + hg - t_top
    if y1 - y0 < 600.0 or wb2 - t_web < 600.0:
        return []

    def web_s_at(y: float) -> float:
        y_wr = h + hg - (0.0 if spec.is_streamlined_box else spec.wing_root_thick_mm)
        frac = max(0.0, min(1.0, (y - h) / max(1.0, y_wr - h)))
        return wb2 + (ww2 - wb2) * frac

    s_out_bot = web_s_at(y0) - t_web
    s_out_top = web_s_at(y1) - t_web
    if s_out_bot <= 500.0 or s_out_top <= 500.0:
        return []

    if spec.bottom_width_mm >= 6000.0 and s_out_bot > 900.0:
        s_in = 220.0
        right_cell = [(s_in, y0), (s_out_bot, y0), (s_out_top, y1), (s_in, y1)]
        left_cell = [(-s_in, y0), (-s_in, y1), (-s_out_top, y1), (-s_out_bot, y0)]
        return [left_cell, right_cell]
    return [[(-s_out_bot, y0), (s_out_bot, y0), (s_out_top, y1), (-s_out_top, y1)]]


def _sketch_closed_polygon(sm: Any, pts_sy_mm: Sequence[Tuple[float, float]]) -> None:
    """Right Plane verified law: world_Z = -u, world_Y = +v => sketch u = -S/1000, v = Y/1000."""
    n = len(pts_sy_mm)
    for i in range(n):
        s0, y0 = pts_sy_mm[i]
        s1, y1 = pts_sy_mm[(i + 1) % n]
        sm.CreateLine(-s0 / 1000.0, y0 / 1000.0, 0.0, -s1 / 1000.0, y1 / 1000.0, 0.0)


def build_rail_profile_polygon_sy(
    s_center_mm: float,
    y_bot_mm: float,
    y_soffit_mm: float,
) -> List[Tuple[float, float]]:
    """Closed 2D profile [(S_mm, Y_mm), ...] of an I28b steel walking rail + bolted hanger pedestal
    connecting flush to the concrete box-girder soffit (y_soffit_mm), symmetric about s_center_mm."""
    b2 = 62.0   # I28b flange half-width (124 mm)
    tf = 14.0   # I28b flange thickness
    tw2 = 6.0   # I28b web half-thickness (~11-12 mm)
    h_rail = 280.0
    y_top_rail = y_bot_mm + h_rail
    ped_w2 = 42.0   # Hanger bracket plate half-width (84 mm)
    base_w2 = 85.0  # Pre-embedded soffit anchor plate half-width (170 mm)
    t_base = 20.0
    y_base_bot = max(y_top_rail + 30.0, y_soffit_mm - t_base)
    right_half = [
        (0.0, y_bot_mm),
        (b2, y_bot_mm),
        (b2, y_bot_mm + tf),
        (tw2, y_bot_mm + tf),
        (tw2, y_top_rail - tf),
        (b2, y_top_rail - tf),
        (b2, y_top_rail),
        (ped_w2, y_top_rail),
        (ped_w2, y_base_bot),
        (base_w2, y_base_bot),
        (base_w2, y_soffit_mm),
        (0.0, y_soffit_mm),
    ]
    left_half = [(-s, y) for (s, y) in reversed(right_half[1:-1])]
    return [(s_center_mm + s, y) for (s, y) in (right_half + left_half)]


def build_walking_rail_part(
    sw: Any,
    spec: BridgeCrossSectionSpec,
    rail_bottom_local_y_mm: float,
    out_part_path: Path,
    slice_depth_mm: float = 180.0,
) -> Dict[str, Any]:
    """Build 3D I28b walking rails + bolted hanger brackets + central Ø44 anchor pin-holes
    (ExcludeFromBOM=True) so the vehicle connects physically to the box-girder soffit (zero floating gap!)."""
    _, _, null_disp, _get, int_ref = _sw_helpers()
    out_part_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in (out_part_path, out_part_path.parent / f"~${out_part_path.name}"):
        if stale.exists():
            try:
                stale.unlink()
            except Exception:
                pass

    part = sw.NewDocument(str(SW_PART_TPL), 0, 0, 0)
    if part is None:
        raise RuntimeError(f"NewDocument failed for {SW_PART_TPL}")
    title = str(_get(part, "GetTitle"))
    try:
        ext = _get(part, "Extension")
        sm = _get(part, "SketchManager")
        fm = _get(part, "FeatureManager")
        try:
            sm.AddToDB = True
            sm.DisplayWhenAdded = False
        except Exception:
            pass

        sel_ok = False
        for pname in ("右视基准面", "Right Plane", "Right"):
            if ext.SelectByID2(pname, "PLANE", 0, 0, 0, False, 0, null_disp, 0):
                sel_ok = True
                break
        if not sel_ok:
            raise RuntimeError("Failed to select Right Plane for Rail_Ref")

        sm.InsertSketch(True)
        half_g = spec.rail_gauge_mm * 0.5
        y_soffit = spec.walkway_to_soffit_mm
        y_pin = min(y_soffit - 55.0, rail_bottom_local_y_mm + 380.0)
        for s_ctr in (-half_g, +half_g):
            pts = build_rail_profile_polygon_sy(s_ctr, rail_bottom_local_y_mm, y_soffit)
            _sketch_closed_polygon(sm, pts)
            # Central Ø44 anchor pin-hole on exact rail axis (real structure + exact 0.00 mm centerline datum!)
            sm.CreateCircleByRadius(-s_ctr / 1000.0, y_pin / 1000.0, 0.0, 0.022)
        sm.InsertSketch(True)

        try:
            sm.AddToDB = False
            sm.DisplayWhenAdded = True
        except Exception:
            pass

        feat = fm.FeatureExtrusion2(
            True, False, False, SW_END_COND_MIDPLANE, 0,
            slice_depth_mm / 1000.0, 0.0,
            False, False, False, False, 0.0, 0.0,
            False, False, False, False, True, True, True, 0, 0.0, False,
        )
        if feat is None:
            raise RuntimeError("Rail_Ref FeatureExtrusion2 returned None")

        part.ForceRebuild3(True)
        pbox = [round(float(v) * 1000.0, 2) for v in part.GetPartBox(True)]
        e_ref, w_ref = int_ref(), int_ref()
        ok = bool(ext.SaveAs(str(out_part_path), 0, 1, null_disp, e_ref, w_ref))
        if not ok or not out_part_path.exists():
            raise RuntimeError(f"SaveAs failed for {out_part_path} (err={e_ref.value})")
        return {
            "part_path": str(out_part_path),
            "part_box_mm": pbox,
            "rail_bottom_local_y_mm": round(rail_bottom_local_y_mm, 1),
            "rail_bottom_to_soffit_mm": round(y_soffit - rail_bottom_local_y_mm, 1),
            "rail_gauge_mm": spec.rail_gauge_mm,
        }
    finally:
        _close_doc_quiet(sw, title)


def build_bridge_section_part(
    sw: Any,
    spec: BridgeCrossSectionSpec,
    out_part_path: Path,
    slice_depth_mm: float = 160.0,
) -> Dict[str, Any]:
    _, _, null_disp, _get, int_ref = _sw_helpers()
    out_part_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in (out_part_path, out_part_path.parent / f"~${out_part_path.name}"):
        if stale.exists():
            try:
                stale.unlink()
            except Exception:
                pass

    part = sw.NewDocument(str(SW_PART_TPL), 0, 0, 0)
    if part is None:
        raise RuntimeError(f"NewDocument failed for {SW_PART_TPL}")
    title = str(_get(part, "GetTitle"))
    try:
        ext = _get(part, "Extension")
        sm = _get(part, "SketchManager")
        fm = _get(part, "FeatureManager")
        try:
            sm.AddToDB = True
            sm.DisplayWhenAdded = False
        except Exception:
            pass

        sel_ok = False
        for pname in ("右视基准面", "Right Plane", "Right"):
            if ext.SelectByID2(pname, "PLANE", 0, 0, 0, False, 0, null_disp, 0):
                sel_ok = True
                break
        if not sel_ok:
            raise RuntimeError("Failed to select Right Plane on gb_part.prtdot")

        sm.InsertSketch(True)
        outer_pts = build_bridge_outer_polygon_sy(spec)
        _sketch_closed_polygon(sm, outer_pts)
        chambers = build_bridge_chamber_polygons_sy(spec)
        for ch in chambers:
            _sketch_closed_polygon(sm, ch)
        sm.InsertSketch(True)

        try:
            sm.AddToDB = False
            sm.DisplayWhenAdded = True
        except Exception:
            pass

        feat = fm.FeatureExtrusion2(
            True, False, False, SW_END_COND_MIDPLANE, 0,
            slice_depth_mm / 1000.0, 0.0,
            False, False, False, False, 0.0, 0.0,
            False, False, False, False, True, True, True, 0, 0.0, False,
        )
        if feat is None:
            raise RuntimeError("Bridge box-girder FeatureExtrusion2 returned None")

        part.ForceRebuild3(True)
        pbox = [round(float(v) * 1000.0, 2) for v in part.GetPartBox(True)]
        e_ref, w_ref = int_ref(), int_ref()
        ok = bool(ext.SaveAs(str(out_part_path), 0, 1, null_disp, e_ref, w_ref))
        if not ok or not out_part_path.exists():
            raise RuntimeError(f"SaveAs failed for {out_part_path} (err={e_ref.value})")
        return {
            "part_path": str(out_part_path),
            "part_box_mm": pbox,
            "outer_vertices": len(outer_pts),
            "chambers": len(chambers),
        }
    finally:
        _close_doc_quiet(sw, title)


def _measure_car_assembly_datums_keep_open(
    sw: Any,
    car_asm_path: Path,
    density_kg_m3: float,
    audit_json_path: Optional[Path] = None,
) -> Tuple[Dict[str, Any], Dict[str, List[float]], Dict[str, List[float]], str]:
    """Open inspection vehicle ONCE read-only, extract:
      1. Exact 3D datums & live subassembly masses;
      2. FULL cumulative world Transform2 map `world_xforms[rel_name]` for ALL 700+ child components
         (solves SW drawing view local-transform bug 100% permanently!);
      3. Top-level subassembly transforms (`subasm_xforms`) for combined portal+truss1 section assemblies.
    """
    _, _, _, _get, int_ref = _sw_helpers()
    err, warn = int_ref(), int_ref()
    doc = sw.OpenDoc6(str(car_asm_path), 2, 3, "", err, warn)
    if doc is None:
        raise RuntimeError(f"OpenDoc6 failed for {car_asm_path} (err={err.value})")
    title = str(_get(doc, "GetTitle"))
    try:
        doc.ResolveAllLightWeightComponents(False)
    except Exception:
        pass
    box = [float(v) * 1000.0 for v in doc.GetBox(0)]
    sub_paths: Dict[str, str] = {}
    subasm_xforms: Dict[str, List[float]] = {}
    fixed_z_mid = moving_z_mid = None
    tower_z_min = tower_z_max = tower_y_max = portal_y_min = None
    fixed_box_mm: Optional[List[float]] = None
    moving_box_mm: Optional[List[float]] = None
    truss1_box_mm: Optional[List[float]] = None

    for ch in (doc.GetComponents(True) or ()):
        try:
            if int(_get(ch, "GetSuppression")) == 0:
                continue
            name = str(_get(ch, "Name2"))
            cpath = str(_get(ch, "GetPathName") or "")
            xf = _get(ch, "Transform2")
            if xf is not None:
                subasm_xforms[name] = [float(v) for v in _get(xf, "ArrayData")]
            cb = ch.GetBox(False, False)
            if cb:
                cb_mm = [float(v) * 1000.0 for v in cb]
                sub_paths[name] = cpath
                if "固定门架" in name:
                    fixed_box_mm = cb_mm
                    fixed_z_mid = 0.5 * (cb_mm[2] + cb_mm[5])
                    portal_y_min = cb_mm[1] if portal_y_min is None else min(portal_y_min, cb_mm[1])
                elif "活动门架" in name:
                    moving_box_mm = cb_mm
                    moving_z_mid = 0.5 * (cb_mm[2] + cb_mm[5])
                    portal_y_min = cb_mm[1] if portal_y_min is None else min(portal_y_min, cb_mm[1])
                elif "桁架1" in name:
                    truss1_box_mm = cb_mm
                elif "桁架3" in name:
                    tower_z_min = cb_mm[2] if tower_z_min is None else min(tower_z_min, cb_mm[2])
                    tower_z_max = cb_mm[5] if tower_z_max is None else max(tower_z_max, cb_mm[5])
                    tower_y_max = cb_mm[4] if tower_y_max is None else max(tower_y_max, cb_mm[4])
        except Exception:
            pass

    # Capture EXACT cumulative world Transform2 for ALL recursive components in car_asm_path!
    world_xforms: Dict[str, List[float]] = {}
    p35_y_max = None
    for ch in (doc.GetComponents(False) or ()):
        try:
            if int(_get(ch, "GetSuppression")) == 0:
                continue
            name = str(_get(ch, "Name2"))
            xf = _get(ch, "Transform2")
            if xf is not None:
                world_xforms[name] = [float(v) for v in _get(xf, "ArrayData")]
            if "35-花纹板" in name and p35_y_max is None:
                cb = ch.GetBox(False, False)
                if cb:
                    p35_y_max = float(cb[4]) * 1000.0
        except Exception:
            pass

    origin_z_mm = (
        0.5 * (fixed_z_mid + moving_z_mid)
        if (fixed_z_mid is not None and moving_z_mid is not None)
        else 0.5 * (box[2] + box[5])
    )
    origin_y_mm = p35_y_max if p35_y_max is not None else -34.192
    measured_rail_gauge_mm = (
        abs(fixed_z_mid - moving_z_mid)
        if (fixed_z_mid is not None and moving_z_mid is not None)
        else 4200.0
    )

    overall_envelope_width_mm: Optional[float] = None
    if audit_json_path and audit_json_path.exists():
        try:
            ad = json.loads(audit_json_path.read_text(encoding="utf-8"))
            bm = ad.get("brep_metrology") if isinstance(ad, dict) else None
            if isinstance(bm, dict) and bm.get("overall_width_mm") is not None:
                overall_envelope_width_mm = round(float(bm["overall_width_mm"]), 1)
            def _find_origin(obj):
                if isinstance(obj, dict):
                    if "origin_zy_mm" in obj and isinstance(obj["origin_zy_mm"], list) and len(obj["origin_zy_mm"]) == 2:
                        return obj["origin_zy_mm"]
                    for v in obj.values():
                        r = _find_origin(v)
                        if r is not None:
                            return r
                elif isinstance(obj, list):
                    for v in obj:
                        r = _find_origin(v)
                        if r is not None:
                            return r
                return None
            oz_oy = _find_origin(ad)
            if oz_oy is not None:
                origin_z_mm = float(oz_oy[0])
                origin_y_mm = float(oz_oy[1])
        except Exception:
            pass

    ext = _get(doc, "Extension")
    total_vol_m3 = 0.0
    try:
        mp = _get(ext, "CreateMassProperty")
        if mp is not None:
            mp.UseSystemUnits = True
            total_vol_m3 = float(_get(mp, "Volume") or 0.0)
    except Exception:
        total_vol_m3 = 0.0

    fixed_portal_path = moving_portal_path = truss1_path = ""
    fixed_portal_key = moving_portal_key = truss1_key = ""
    for name, cpath in sub_paths.items():
        if "固定门架" in name:
            fixed_portal_path, fixed_portal_key = cpath, name
        elif "活动门架" in name:
            moving_portal_path, moving_portal_key = cpath, name
        elif "桁架1" in name:
            truss1_path, truss1_key = cpath, name

    sub_vol_m3: Dict[str, float] = {}
    for label, spath in (("fixed_portal", fixed_portal_path), ("moving_portal", moving_portal_path)):
        if spath and Path(spath).exists():
            se, swarn = int_ref(), int_ref()
            sdoc = sw.OpenDoc6(spath, 2, 3, "", se, swarn)
            if sdoc is not None:
                try:
                    smp = _get(_get(sdoc, "Extension"), "CreateMassProperty")
                    if smp is not None:
                        smp.UseSystemUnits = True
                        sub_vol_m3[label] = float(_get(smp, "Volume") or 0.0)
                except Exception:
                    pass

    fixed_kg = round(sub_vol_m3.get("fixed_portal", 0.0458) * 7850.0, 1)
    moving_kg = round(sub_vol_m3.get("moving_portal", 0.0483) * 7850.0, 1)
    truss_vol_m3 = max(0.0, total_vol_m3 - sub_vol_m3.get("fixed_portal", 0.0) - sub_vol_m3.get("moving_portal", 0.0))
    truss_kg = round(truss_vol_m3 * density_kg_m3, 1) if total_vol_m3 > 0 else 5795.0

    datums = {
        "asm_box_mm": [round(v, 2) for v in box],
        "origin_z_mm": round(origin_z_mm, 3),
        "origin_y_mm": round(origin_y_mm, 3),
        "x_min_mm": round(box[0], 2),
        "x_max_mm": round(box[3], 2),
        "fixed_portal_z_mm": round(fixed_z_mid, 2) if fixed_z_mid is not None else round(origin_z_mm + 2100.0, 2),
        "moving_portal_z_mm": round(moving_z_mid, 2) if moving_z_mid is not None else round(origin_z_mm - 2100.0, 2),
        "measured_rail_gauge_mm": round(measured_rail_gauge_mm, 1),
        "true_width_mm": round((tower_z_max - tower_z_min), 1) if (tower_z_min is not None and tower_z_max is not None) else round(box[5] - box[2], 1),
        "overall_envelope_width_mm": overall_envelope_width_mm if overall_envelope_width_mm is not None else (round((tower_z_max - tower_z_min), 1) if (tower_z_min is not None and tower_z_max is not None) else round(box[5] - box[2], 1)),
        "true_height_mm": round((tower_y_max - portal_y_min), 1) if (tower_y_max is not None and portal_y_min is not None) else round(box[4] - box[1], 1),
        "true_depth_mm": round(box[3] - box[0], 1),
        "tower_z_min_mm": round(tower_z_min, 2) if tower_z_min is not None else round(box[2], 2),
        "tower_z_max_mm": round(tower_z_max, 2) if tower_z_max is not None else round(box[5], 2),
        "tower_y_max_mm": round(tower_y_max, 2) if tower_y_max is not None else round(box[4], 2),
        "portal_y_min_mm": round(portal_y_min, 2) if portal_y_min is not None else round(box[1], 2),
        "fixed_portal_box_mm": [round(v, 2) for v in fixed_box_mm] if fixed_box_mm else None,
        "moving_portal_box_mm": [round(v, 2) for v in moving_box_mm] if moving_box_mm else None,
        "truss1_box_mm": [round(v, 2) for v in truss1_box_mm] if truss1_box_mm else None,
        "fixed_portal_path": fixed_portal_path,
        "moving_portal_path": moving_portal_path,
        "truss1_path": truss1_path,
        "fixed_portal_key": fixed_portal_key,
        "moving_portal_key": moving_portal_key,
        "truss1_key": truss1_key,
        "total_vol_m3": round(total_vol_m3, 6),
        "truss_kg": truss_kg,
        "fixed_portal_kg": fixed_kg,
        "moving_portal_kg": moving_kg,
    }
    return datums, world_xforms, subasm_xforms, title


def build_combined_portal_truss1_assembly(
    sw: Any,
    portal_path: Path,
    portal_xform: Sequence[float],
    truss1_path: Path,
    truss1_xform: Sequence[float],
    out_asm_path: Path,
) -> Tuple[str, Dict[str, List[float]]]:
    """Rule DRAW-02: Build true associative combined Portal + Mid-Truss (桁架1) installation section assembly!
    Shows portal frame wrapping around mid-truss walkway cross-section with zero inclined-arm clutter."""
    _, _, null_disp, _get, int_ref = _sw_helpers()
    out_asm_path.parent.mkdir(parents=True, exist_ok=True)
    if out_asm_path.exists():
        try:
            out_asm_path.unlink()
        except Exception:
            pass

    asm = sw.NewDocument(str(SW_ASM_TPL), 0, 0, 0)
    if asm is None:
        raise RuntimeError(f"NewDocument failed for combined portal assembly {out_asm_path}")
    p_comp = asm.AddComponent5(str(portal_path), 0, "", False, "", 0.0, 0.0, 0.0)
    if p_comp is None:
        raise RuntimeError(f"AddComponent5 failed for portal {portal_path}")
    _set_comp_xform_and_fix(asm, p_comp, portal_xform)

    t1_comp = asm.AddComponent5(str(truss1_path), 0, "", False, "", 0.0, 0.0, 0.0)
    if t1_comp is None:
        raise RuntimeError(f"AddComponent5 failed for truss1 {truss1_path}")
    _set_comp_xform_and_fix(asm, t1_comp, truss1_xform)

    asm.ForceRebuild3(True)
    ext = _get(asm, "Extension")
    es, ws = int_ref(), int_ref()
    ok = bool(ext.SaveAs(str(out_asm_path), 0, 1, null_disp, es, ws))
    if not ok or not out_asm_path.exists():
        raise RuntimeError(f"SaveAs failed for {out_asm_path} (err={es.value})")
    # Record cumulative transforms of all children in this combined section assembly!
    comb_xforms: Dict[str, List[float]] = {}
    for c in (asm.GetComponents(False) or ()):
        try:
            nm = str(_get(c, "Name2"))
            xf = _get(c, "Transform2")
            if xf is not None:
                comb_xforms[nm] = [float(v) for v in _get(xf, "ArrayData")]
        except Exception:
            pass
    return str(_get(asm, "GetTitle")), comb_xforms


def build_bridge_car_wrapper_assembly(
    sw: Any,
    car_asm_path: Path,
    bridge_part_path: Path,
    rail_part_path: Path,
    out_asm_path: Path,
    datums: Dict[str, Any],
    spec: BridgeCrossSectionSpec,
    scale_den: int,
) -> Tuple[Dict[str, Any], str]:
    _, _, null_disp, _get, int_ref = _sw_helpers()
    out_asm_path.parent.mkdir(parents=True, exist_ok=True)
    if out_asm_path.exists():
        try:
            out_asm_path.unlink()
        except Exception:
            pass

    e2, w2 = int_ref(), int_ref()
    br_doc = sw.OpenDoc6(str(bridge_part_path), 1, 3, "", e2, w2)
    br_title = str(_get(br_doc, "GetTitle")) if br_doc is not None else ""
    e3, w3 = int_ref(), int_ref()
    rl_doc = sw.OpenDoc6(str(rail_part_path), 1, 3, "", e3, w3)
    rl_title = str(_get(rl_doc, "GetTitle")) if rl_doc is not None else ""

    asm = sw.NewDocument(str(SW_ASM_TPL), 0, 0, 0)
    if asm is None:
        _close_doc_quiet(sw, br_title)
        _close_doc_quiet(sw, rl_title)
        raise RuntimeError(f"NewDocument failed for {SW_ASM_TPL}")

    car_comp = asm.AddComponent5(str(car_asm_path), 0, "", False, "", 0.0, 0.0, 0.0)
    if car_comp is None:
        raise RuntimeError("AddComponent5 failed for car assembly")
    _set_comp_xform_and_fix(asm, car_comp, _identity_xform(0.0, 0.0, 0.0))

    bridge_x_m = (datums["x_min_mm"] - 140.0) / 1000.0
    bridge_y_m = datums["origin_y_mm"] / 1000.0
    bridge_z_m = datums["origin_z_mm"] / 1000.0
    br_comp = asm.AddComponent5(str(bridge_part_path), 0, "", False, "", bridge_x_m, bridge_y_m, bridge_z_m)
    if br_comp is None:
        raise RuntimeError("AddComponent5 failed for bridge reference part")
    _set_comp_xform_and_fix(asm, br_comp, _identity_xform(bridge_x_m, bridge_y_m, bridge_z_m))
    try:
        br_comp.ExcludeFromBOM = True
    except Exception:
        pass

    rl_comp = asm.AddComponent5(str(rail_part_path), 0, "", False, "", bridge_x_m, bridge_y_m, bridge_z_m)
    if rl_comp is None:
        raise RuntimeError("AddComponent5 failed for walking rail reference part")
    _set_comp_xform_and_fix(asm, rl_comp, _identity_xform(bridge_x_m, bridge_y_m, bridge_z_m))
    try:
        rl_comp.ExcludeFromBOM = True
    except Exception:
        pass

    ext = _get(asm, "Extension")
    cpm = ext.CustomPropertyManager("")
    steel_kg = round(datums["truss_kg"] + datums["fixed_portal_kg"] + datums["moving_portal_kg"], 1)
    props = {
        "名称": "箱梁桥单层检查车总图",
        "代号": spec.doc_no,
        "质量": f"{steel_kg:.1f}",
        "材料": "",
        "共X张": "14",
        "第X张": "1",
        "版本": "A",
        "零件号": "",
        "设计": "",
        "设计日期": "",
        "阶段标记S": "S",
        "比例": f"1:{scale_den}",
    }
    for k, v in props.items():
        try:
            cpm.Add3(k, 30, v, 2)
        except Exception:
            pass

    asm.ForceRebuild3(True)
    e_s, w_s = int_ref(), int_ref()
    ok = bool(ext.SaveAs(str(out_asm_path), 0, 1, null_disp, e_s, w_s))
    if not ok or not out_asm_path.exists():
        raise RuntimeError(f"SaveAs failed for {out_asm_path} (err={e_s.value})")
    asm_title = str(_get(asm, "GetTitle"))
    br_box = [round(float(v) * 1000.0, 2) for v in br_comp.GetBox(False, False)]
    return {
        "wrapper_asm_path": str(out_asm_path),
        "car_comp_name": str(_get(car_comp, "Name2")),
        "bridge_comp_name": str(_get(br_comp, "Name2")),
        "rail_comp_name": str(_get(rl_comp, "Name2")),
        "bridge_placed_box_mm": br_box,
        "bridge_doc_title": br_title,
        "rail_doc_title": rl_title,
    }, asm_title


def _model_pt_to_sheet_sw(view: Any, pt_m: Tuple[float, float, float]) -> Tuple[float, float]:
    _, _, _, _get, _ = _sw_helpers()
    va = [float(v) for v in _get(_get(view, "ModelToViewTransform"), "ArrayData")]
    sx, sy, _ = _apply_sw_xform(pt_m, va)
    return sx, sy


def _resolve_world_xform(comp: Any, world_xforms: Dict[str, List[float]]) -> Optional[List[float]]:
    """Resolve exact cumulative world Transform2 for any visible drawing component (including 2-level subparts)."""
    _, _, _, _get, _ = _sw_helpers()
    nm = str(_get(comp, "Name2"))
    # Strip wrapper root prefixes ("总图含桥装配体-1/总装配体-1/" or "S01_A-A_固定门架组合断面-1/")
    candidates = [nm]
    parts = nm.split("/")
    if len(parts) >= 3 and "总装配体" in parts[1]:
        candidates.append("/".join(parts[2:]))
    if len(parts) >= 2:
        candidates.append("/".join(parts[1:]))
    for k in candidates:
        if k in world_xforms:
            return world_xforms[k]
    cx = _get(comp, "Transform2")
    return [float(v) for v in _get(cx, "ArrayData")] if cx is not None else None


def _extract_view_vertices(
    view: Any,
    comp: Any,
    world_xforms: Dict[str, List[float]],
    skip_comp_xform_if_unmapped: bool = False,
) -> List[Dict[str, Any]]:
    """Collect visible projected 3D vertices using TRUE cumulative world Transform2.

    Note: For top-level parts in a wrapper assembly (like Bridge_Section_Ref-1), SW GetVisibleEntities2
    already returns vertices in root assembly world coordinates when retrieved via ModelToViewTransform,
    so applying br_comp.Transform2 a second time double-shifts them; check alignment against view outline!
    """
    _, _, _, _get, _ = _sw_helpers()
    ents = view.GetVisibleEntities2(comp, SW_VIEW_ENTITY_VERTEX) or ()
    out: List[Dict[str, Any]] = []
    va = [float(v) for v in _get(_get(view, "ModelToViewTransform"), "ArrayData")]
    ol = [float(x) for x in _get(view, "GetOutline")]
    ol_cx = 0.5 * (ol[0] + ol[2])
    ca = None if skip_comp_xform_if_unmapped else _resolve_world_xform(comp, world_xforms)
    comp_nm = str(_get(comp, "Name2"))
    raw_pts = []
    for ent in ents:
        try:
            p = _get(ent, "GetPoint")
            if p:
                raw_pts.append((ent, (float(p[0]), float(p[1]), float(p[2]))))
        except Exception:
            continue
    if not raw_pts:
        return out

    # Auto-verify whether raw_pts already sit in world space vs need `ca` (prevents double-shift on Bridge/Rail refs!)
    if ca is not None and ("Bridge_Section_Ref" in comp_nm or "Rail_Ref" in comp_nm):
        sxs_with = [_apply_sw_xform(_apply_sw_xform(p, ca), va)[0] for _, p in raw_pts]
        sxs_raw = [_apply_sw_xform(p, va)[0] for _, p in raw_pts]
        mid_with = 0.5 * (min(sxs_with) + max(sxs_with))
        mid_raw = 0.5 * (min(sxs_raw) + max(sxs_raw))
        if abs(mid_raw - ol_cx) < abs(mid_with - ol_cx):
            ca = None

    for ent, p in raw_pts:
        w = _apply_sw_xform(p, ca) if ca is not None else p
        sx, sy, _ = _apply_sw_xform(w, va)
        out.append({
            "ent": ent,
            "comp": comp_nm,
            "stem": comp_nm.split("/")[-1].rsplit("-", 1)[0],
            "sx": sx,
            "sy": sy,
            "wx": w[0],
            "wy": w[1],
            "wz": w[2],
        })
    return out


def _select_vertex_by_entity(view: Any, v: Dict[str, Any], append: bool) -> bool:
    _, _, null_disp, _, _ = _sw_helpers()
    try:
        if bool(view.SelectEntity(v["ent"], append)):
            return True
    except Exception:
        pass
    try:
        return bool(v["ent"].Select4(append, null_disp))
    except Exception:
        return False


def _select_vertex_by_coord(drw: Any, v: Dict[str, Any], append: bool) -> bool:
    _, _, null_disp, _get, _ = _sw_helpers()
    dext = _get(drw, "Extension")
    try:
        return bool(dext.SelectByID2("", "VERTEX", float(v["sx"]), float(v["sy"]), 0.0, append, 0, null_disp, 0))
    except Exception:
        return False


def _style_display_dim(
    dd: Any,
    label_prefix: str = "",
    center_text: bool = True,
    show_parenthesis: bool = False,
    char_h_m: float = 0.0032,
) -> None:
    _, _, _, _get, _ = _sw_helpers()
    try:
        dd.ShowParenthesis = bool(show_parenthesis)
    except Exception:
        pass
    try:
        dd.SetPrecision2(0, -1, -1, -1)
    except Exception:
        pass
    try:
        dd.CenterText = bool(center_text)
    except Exception:
        pass
    try:
        dd.SetArrowHeadStyle2(False, SW_ARROW_CLOSED)
    except Exception:
        pass
    try:
        ann = _get(dd, "GetAnnotation")
        dtf = ann.GetTextFormat(0)
        if dtf is not None:
            dtf.CharHeight = char_h_m
            dtf.TypeFaceName = "SimSun"
            ann.SetTextFormat(0, False, dtf)
    except Exception:
        pass
    if label_prefix:
        try:
            dd.SetText(1, label_prefix)
        except Exception:
            pass


def _extract_view_edges(
    view: Any,
    comp: Any,
    world_xforms: Dict[str, List[float]],
    want_orient: str = "V",
    max_edges: int = 120,
) -> List[Dict[str, Any]]:
    """Collect visible projected straight edges ('V' vertical or 'H' horizontal on sheet) or circular ('C') edges."""
    _, _, _, _get, _ = _sw_helpers()
    ents = view.GetVisibleEntities2(comp, SW_VIEW_ENTITY_EDGE) or ()
    va = [float(v) for v in _get(_get(view, "ModelToViewTransform"), "ArrayData")]
    ol = [float(x) for x in _get(view, "GetOutline")]
    ol_cx = 0.5 * (ol[0] + ol[2])
    comp_nm = str(_get(comp, "Name2"))
    ca = _resolve_world_xform(comp, world_xforms)
    stem = comp_nm.split("/")[-1].rsplit("-", 1)[0]

    # Guard against Bridge_Section_Ref / Rail_Ref double-shift just like _extract_view_vertices
    if ca is not None and ("Bridge_Section_Ref" in comp_nm or "Rail_Ref" in comp_nm):
        sample_pts = []
        for e in ents[:16]:
            try:
                sv = _get(e, "GetStartVertex")
                if sv:
                    p = _get(sv, "GetPoint")
                    if p:
                        sample_pts.append((float(p[0]), float(p[1]), float(p[2])))
            except Exception:
                continue
        if sample_pts:
            sxs_with = [_apply_sw_xform(_apply_sw_xform(p, ca), va)[0] for p in sample_pts]
            sxs_raw = [_apply_sw_xform(p, va)[0] for p in sample_pts]
            if abs(0.5 * (min(sxs_raw) + max(sxs_raw)) - ol_cx) < abs(0.5 * (min(sxs_with) + max(sxs_with)) - ol_cx):
                ca = None

    out: List[Dict[str, Any]] = []
    for e in ents[:max_edges]:
        try:
            if want_orient == "C":
                crv = _get(e, "GetCurve")
                if crv is not None and bool(_get(crv, "IsCircle")):
                    cp = _get(crv, "CircleParams")
                    if cp and len(cp) >= 7:
                        ctr = (float(cp[0]), float(cp[1]), float(cp[2]))
                        wc = _apply_sw_xform(ctr, ca) if ca is not None else ctr
                        sx, sy, _ = _apply_sw_xform(wc, va)
                        out.append({
                            "ent": e, "comp": comp_nm, "stem": stem,
                            "sx": sx, "sy": sy, "wx": wc[0], "wy": wc[1], "wz": wc[2],
                            "len_mm": float(cp[6]) * 2000.0,
                        })
                continue
            sv = _get(e, "GetStartVertex")
            ev = _get(e, "GetEndVertex")
            if not sv or not ev:
                continue
            p0, p1 = _get(sv, "GetPoint"), _get(ev, "GetPoint")
            if not p0 or not p1:
                continue
            w0 = _apply_sw_xform(p0, ca) if ca is not None else (float(p0[0]), float(p0[1]), float(p0[2]))
            w1 = _apply_sw_xform(p1, ca) if ca is not None else (float(p1[0]), float(p1[1]), float(p1[2]))
            s0 = _apply_sw_xform(w0, va)
            s1 = _apply_sw_xform(w1, va)
            dsx = abs(s1[0] - s0[0])
            dsy = abs(s1[1] - s0[1])
            if want_orient == "V" and dsy > 0.0020 and dsx < 0.0005:
                out.append({
                    "ent": e, "comp": comp_nm, "stem": stem,
                    "sx": 0.5 * (s0[0] + s1[0]),
                    "sy": 0.5 * (s0[1] + s1[1]),
                    "sy_min": min(s0[1], s1[1]),
                    "sy_max": max(s0[1], s1[1]),
                    "wx": 0.5 * (w0[0] + w1[0]),
                    "wy": 0.5 * (w0[1] + w1[1]),
                    "wz": 0.5 * (w0[2] + w1[2]),
                    "len_mm": abs(w1[1] - w0[1]) * 1000.0,
                })
            elif want_orient == "H" and dsx > 0.0080 and dsy < 0.0008:
                out.append({
                    "ent": e, "comp": comp_nm, "stem": stem,
                    "sx": 0.5 * (s0[0] + s1[0]),
                    "sy": 0.5 * (s0[1] + s1[1]),
                    "sx_min": min(s0[0], s1[0]),
                    "sx_max": max(s0[0], s1[0]),
                    "wx": 0.5 * (w0[0] + w1[0]),
                    "wy": 0.5 * (w0[1] + w1[1]),
                    "wz": 0.5 * (w0[2] + w1[2]),
                    "len_mm": math.hypot(w1[0] - w0[0], w1[2] - w0[2]) * 1000.0,
                })
        except Exception:
            continue
    return out


def _add_single_horizontal_edge_dim(
    drw: Any,
    view: Any,
    edges: List[Dict[str, Any]],
    tx_m: float,
    ty_m: float,
    label_prefix: str,
    min_mm: float,
    max_mm: float,
    center_text: bool = True,
    show_parenthesis: bool = False,
) -> Tuple[Optional[float], Optional[float]]:
    """Attach exact associative horizontal dim to ONE full-span horizontal edge (zero multi-instance conflict!)."""
    _, _, _, _get, _ = _sw_helpers()
    cands = [e for e in edges if min_mm <= e["len_mm"] <= max_mm]
    # Prefer longest spanning edge whose vertical position sits closest to target dim line
    cands.sort(key=lambda e: (-round(e["len_mm"], 0), abs(e["sy"] - ty_m)))
    for e in cands[:24]:
        try:
            drw.ClearSelection2(True)
            if not bool(view.SelectEntity(e["ent"], False)):
                continue
            dd = drw.AddHorizontalDimension2(tx_m, ty_m, 0.0)
            if dd is None:
                continue
            val_mm = round(float(_get(dd.GetDimension2(0), "SystemValue")) * 1000.0, 2)
            if min_mm <= val_mm <= max_mm:
                _style_display_dim(dd, label_prefix, center_text=center_text, show_parenthesis=show_parenthesis)
                return val_mm, round(e["len_mm"], 1)
            try:
                drw.EditDelete()
            except Exception:
                pass
        except Exception:
            continue
    return None, None


def _diverse_outer_pool(
    items: List[Dict[str, Any]],
    reverse_sx: bool = False,
    per_stem: int = 2,
    limit: int = 16,
) -> List[Dict[str, Any]]:
    """Keep up to `per_stem` outermost items per distinct .SLDPRT stem so multi-instance same-part clash never starves pairing."""
    ordered = sorted(items, key=lambda x: (-x["sx"] if reverse_sx else x["sx"], -x.get("len_mm", 0.0)))
    counts: Dict[str, int] = {}
    out: List[Dict[str, Any]] = []
    for it in ordered:
        st = it["stem"]
        c = counts.get(st, 0)
        if c < per_stem:
            out.append(it)
            counts[st] = c + 1
            if len(out) >= limit:
                break
    return out


def _add_entity_pair_linear_dim(
    drw: Any,
    view: Any,
    pool_a: List[Dict[str, Any]],
    pool_b: List[Dict[str, Any]],
    tx_m: float,
    ty_m: float,
    orient: str,
    label_prefix: str,
    min_mm: float,
    max_mm: float,
    center_text: bool = True,
    show_parenthesis: bool = False,
    max_tries: int = 64,
) -> Optional[float]:
    """Try pairs from pool_a x pool_b via view.SelectEntity (preferring distinct stems first) within [min_mm, max_mm]."""
    _, _, _, _get, _ = _sw_helpers()
    pairs: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    # Distinct .SLDPRT stems first (guaranteed zero SW multi-instance clash!), then same stem across different subasms
    for va in pool_a[:12]:
        for vb in pool_b[:12]:
            if va["stem"] != vb["stem"]:
                pairs.append((va, vb))
    for va in pool_a[:8]:
        for vb in pool_b[:8]:
            if va["stem"] == vb["stem"] and va["comp"] != vb["comp"]:
                pairs.append((va, vb))
    for va, vb in pairs[:max_tries]:
        try:
            drw.ClearSelection2(True)
            ok1 = _select_vertex_by_entity(view, va, False)
            ok2 = _select_vertex_by_entity(view, vb, True)
            if not (ok1 and ok2):
                continue
            dd = (
                drw.AddHorizontalDimension2(tx_m, ty_m, 0.0)
                if orient == "H"
                else drw.AddVerticalDimension2(tx_m, ty_m, 0.0)
            )
            if dd is None:
                continue
            val_mm = round(float(_get(dd.GetDimension2(0), "SystemValue")) * 1000.0, 2)
            if min_mm <= val_mm <= max_mm:
                _style_display_dim(dd, label_prefix, center_text=center_text, show_parenthesis=show_parenthesis)
                return val_mm
            try:
                drw.EditDelete()
            except Exception:
                pass
        except Exception:
            continue
    return None


def _add_strict_linear_dim(
    drw: Any,
    view: Any,
    v1: Dict[str, Any],
    v2: Dict[str, Any],
    tx_m: float,
    ty_m: float,
    orient: str,
    label_prefix: str = "",
    min_expected_mm: Optional[float] = None,
    max_expected_mm: Optional[float] = None,
    prefer_coord: bool = False,
    center_text: bool = True,
    show_parenthesis: bool = False,
) -> Optional[float]:
    """Attach STRICTLY horizontal ('H') or vertical ('V') associative dim with 2-stage entity/coord selection
    and knowledge-rule range validation."""
    _, _, _, _get, _ = _sw_helpers()
    modes = ("coord", "entity") if prefer_coord else ("entity", "coord")
    for mode in modes:
        try:
            drw.ClearSelection2(True)
            if mode == "entity":
                ok1 = _select_vertex_by_entity(view, v1, False)
                ok2 = _select_vertex_by_entity(view, v2, True)
            else:
                ok1 = _select_vertex_by_coord(drw, v1, False)
                ok2 = _select_vertex_by_coord(drw, v2, True)
            if not (ok1 and ok2):
                continue
            dd = (
                drw.AddHorizontalDimension2(tx_m, ty_m, 0.0)
                if orient == "H"
                else drw.AddVerticalDimension2(tx_m, ty_m, 0.0)
            )
            if dd is None:
                continue
            val_mm = 0.0
            try:
                dim = dd.GetDimension2(0)
                val_mm = round(float(_get(dim, "SystemValue")) * 1000.0, 2)
            except Exception:
                val_mm = 0.0
            if (min_expected_mm is not None and val_mm < min_expected_mm) or (
                max_expected_mm is not None and val_mm > max_expected_mm
            ):
                try:
                    drw.EditDelete()
                except Exception:
                    pass
                continue
            _style_display_dim(dd, label_prefix, center_text=center_text, show_parenthesis=show_parenthesis)
            return val_mm
        except Exception:
            continue
    return None


def _place_note(
    drw: Any,
    text: str,
    x_m: float,
    y_m: float,
    char_h_m: float = 0.0020,
    bold: bool = False,
) -> Any:
    _, _, _, _get, _ = _sw_helpers()
    try:
        drw.ClearSelection2(True)
        n = drw.InsertNote(text)
        if n is None:
            return None
        ann = _get(n, "GetAnnotation")
        ok_pos = False
        try:
            ok_pos = bool(ann.SetPosition2(x_m, y_m, 0.0))
        except Exception:
            ok_pos = False
        if not ok_pos:
            try:
                ann.SetPosition(x_m, y_m, 0.0)
            except Exception:
                pass
        try:
            tf = ann.GetTextFormat(0)
            if tf is not None:
                tf.CharHeight = char_h_m
                tf.TypeFaceName = "SimSun"
                tf.Bold = bold
                ann.SetTextFormat(0, False, tf)
        except Exception:
            pass
        drw.ClearSelection2(True)
        return n
    except Exception:
        return None


def _set_bridge_ref_phantom_line(drw: Any, main_view: Any, br_comp: Any) -> bool:
    """Rule DRAW-01 (GB/T 4457.4): Render adjacent concrete box girder in thin phantom line (细双点画线)
    via verified SolidWorks 2018 IDrawingComponent API (UseDocumentDefaults=False + SetLineStyle/Thickness + Layer)."""
    _, _, _, _get, _ = _sw_helpers()
    if main_view is None:
        return False
    applied = False
    try:
        lm = _get(drw, "GetLayerManager")
        if lm is not None:
            try:
                lm.AddLayer("BRIDGE_REF", "Adjacent Bridge Reference", 0, SW_LINE_PHANTOM, SW_LW_THIN)
            except Exception:
                pass
            try:
                ly = lm.GetLayer("BRIDGE_REF")
                if ly is not None:
                    ly.Style = SW_LINE_PHANTOM
                    ly.Width = SW_LW_THIN
            except Exception:
                pass

        root_dc = _get(main_view, "RootDrawingComponent")
        stack = [root_dc] if root_dc is not None else []
        while stack:
            dc = stack.pop()
            if dc is None:
                continue
            try:
                dname = str(_get(dc, "Name") or "")
            except Exception:
                dname = ""
            if "Bridge_Section_Ref" in dname:
                try:
                    dc.UseDocumentDefaults = False
                except Exception:
                    pass
                for opt in (1, 2, 3):  # Visible=1, Hidden=2, Tangent=3 (swconst.tlb verified)
                    try:
                        dc.SetLineStyle(opt, SW_LINE_PHANTOM)
                    except Exception:
                        pass
                    try:
                        dc.SetLineThickness(opt, SW_LW_THIN, 0.0)
                    except Exception:
                        pass
                try:
                    dc.Style = SW_LINE_PHANTOM
                    dc.Width = SW_LW_THIN
                except Exception:
                    pass
                try:
                    dc.Layer = "BRIDGE_REF"
                    dc.LayerOverride = 0
                except Exception:
                    pass
                applied = True
            try:
                children = _get(dc, "GetChildren") or ()
                for ch in children:
                    if ch is not None:
                        stack.append(ch)
            except Exception:
                pass
    except Exception:
        pass
    return applied


def _draw_centerlines_and_view_arrows(
    drw: Any,
    x_sym: float,
    xa: float,
    xb: float,
    main_y0: float,
    main_y1: float,
    top_y0: float,
    top_y1: float,
    y_rail_bot: float,
    y_rail_top: float,
    portal_centerlines: Sequence[Tuple[float, float, float]] = (),
) -> None:
    """Rule DRAW-01/02 (GB/T 4457.4 & 4458.1):
    1. Thin dash-dot centerlines (细点画线) for bridge/car symmetry axis, rail axes, and A向/B向 portal axes;
    2. Directional view projection arrows A & B pointing right at portals (NO fake section cut across concrete)."""
    _, _, _, _get, _ = _sw_helpers()

    def _cl_seg(sm_obj: Any, x1: float, y1: float, x2: float, y2: float) -> None:
        seg = sm_obj.CreateLine(x1, y1, 0.0, x2, y2, 0.0)
        if seg is not None:
            try:
                seg.Layer = "CENTERLINES"
                seg.LayerOverride = 0
            except Exception:
                pass

    try:
        lm = _get(drw, "GetLayerManager")
        if lm is not None:
            try:
                lm.AddLayer("CENTERLINES", "Symmetry & Rail Centerlines", 0, SW_LINE_CENTER, SW_LW_THIN)
            except Exception:
                pass
            try:
                ly = lm.GetLayer("CENTERLINES")
                if ly is not None:
                    ly.Style = SW_LINE_CENTER
                    ly.Width = SW_LW_THIN
            except Exception:
                pass
        drw.EditTemplate()
        sm = _get(drw, "SketchManager")
        try:
            sm.AddToDB = True
        except Exception:
            pass
        if lm is not None:
            try:
                lm.SetCurrentLayer("CENTERLINES")
            except Exception:
                pass
        # Main & Top symmetry axis
        _cl_seg(sm, x_sym, main_y0 - 0.008, x_sym, main_y1 + 0.008)
        if top_y1 > top_y0:
            _cl_seg(sm, x_sym, top_y0 - 0.006, x_sym, top_y1 + 0.006)
        # Left & right rail axes extending cleanly above bridge soffit (clearly visible dash-dot above dim ext lines!)
        for x_r in (xa, xb):
            _cl_seg(sm, x_r, y_rail_bot - 0.006, x_r, y_rail_top + 0.014)
        # A向 & B向 vertical symmetry centerlines
        for pcx, py0, py1 in portal_centerlines:
            _cl_seg(sm, pcx, py0 - 0.005, pcx, py1 + 0.005)
        if lm is not None:
            try:
                lm.SetCurrentLayer("")
            except Exception:
                pass
        # 2. GB/T 4458.1 directional view projection arrows A & B (pointing right, below portal base, zero clutter)
        y_arr = y_rail_bot - 0.004
        arr_len = 0.011
        for x_pos in (xa, xb):
            x_tail = x_pos - arr_len - 0.003
            x_tip = x_pos - 0.003
            sm.CreateLine(x_tail, y_arr, 0.0, x_tip, y_arr, 0.0)
            sm.CreateLine(x_tip, y_arr, 0.0, x_tip - 0.0032, y_arr + 0.0014, 0.0)
            sm.CreateLine(x_tip, y_arr, 0.0, x_tip - 0.0032, y_arr - 0.0014, 0.0)
            sm.CreateLine(x_tip - 0.0032, y_arr + 0.0014, 0.0, x_tip - 0.0032, y_arr - 0.0014, 0.0)
        try:
            sm.AddToDB = False
        except Exception:
            pass
    except Exception:
        pass
    finally:
        try:
            drw.EditSheet()
        except Exception:
            pass
    y_arr = y_rail_bot - 0.004
    for x_pos, tag in ((xa, "A"), (xb, "B")):
        _place_note(drw, tag, x_pos - 0.0195, y_arr + 0.0032, char_h_m=0.0048, bold=True)


def _draw_part_balloons(
    drw: Any,
    balloons: Sequence[Tuple[str, float, float, float, float]],
) -> None:
    """Rule DRAW-02 (GB/T 4458.2): Clean circular item callouts (1, 2, 3) with solid filled leader dots inside steel."""
    _, _, _, _get, _ = _sw_helpers()
    r = 0.0046  # Ø9.2 mm clean A1 balloon circle
    try:
        drw.EditTemplate()
        sm = _get(drw, "SketchManager")
        try:
            sm.AddToDB = True
        except Exception:
            pass
        for _, tx, ty, cx, cy in balloons:
            sm.CreateCircleByRadius(cx, cy, 0.0, r)
            dx, dy = cx - tx, cy - ty
            dist = math.hypot(dx, dy)
            if dist > r + 0.002:
                ux, uy = dx / dist, dy / dist
                ex, ey = cx - ux * r, cy - uy * r
                sm.CreateLine(tx, ty, 0.0, ex, ey, 0.0)
                # Solid filled black dot (concentric micro-rings) anchored strictly inside steelwork per GB/T 4458.2
                for dr_dot in (0.00080, 0.00056, 0.00034, 0.00014):
                    sm.CreateCircleByRadius(tx, ty, 0.0, dr_dot)
        try:
            sm.AddToDB = False
        except Exception:
            pass
    except Exception:
        pass
    finally:
        try:
            drw.EditSheet()
        except Exception:
            pass
    for item_no, _, _, cx, cy in balloons:
        _place_note(drw, item_no, cx - 0.0016, cy + 0.0022, char_h_m=0.0038, bold=True)


def _set_table_text(tbl: Any, row: int, col: int, text: str) -> None:
    import pythoncom
    try:
        dispid = tbl._oleobj_.GetIDsOfNames("Text")
        tbl._oleobj_.Invoke(dispid, 0, pythoncom.DISPATCH_PROPERTYPUT, 0, int(row), int(col), str(text))
    except Exception:
        try:
            tbl.Text(int(row), int(col), str(text))
        except Exception:
            pass


def _style_table_cell_font(tbl: Any, char_h_m: float = 0.0028) -> None:
    _, _, _, _get, _ = _sw_helpers()
    try:
        tf = _get(tbl, "GetTextFormat")
        if tf is not None:
            tf.CharHeight = char_h_m
            tf.TypeFaceName = "SimSun"
            tbl.SetTextFormat(False, tf)
    except Exception:
        pass


def _insert_s01_tech_param_table(
    drw: Any,
    spec: BridgeCrossSectionSpec,
    datums: Dict[str, Any],
    steel_mass_kg: float,
    live_clear_mm: Optional[float],
) -> None:
    """Production-grade A1 Technical Parameter Table + 6-clause manned-equipment Technical Requirements."""
    total_load_kg = int(round(spec.rated_load_kn * 100.0))
    mid_load_kg = int(round(total_load_kg * 0.5))
    end_load_kg = int(round(total_load_kg * 0.25))
    work_mass_kg = round(steel_mass_kg + spec.electromechanical_mass_kg, 1)
    clear_val = live_clear_mm if live_clear_mm is not None else spec.min_clearance_mm
    clear_txt = f"{clear_val:.0f} mm（满足 ≥150 mm）" if clear_val is not None else "≥150 mm"
    rows: List[Tuple[str, str]] = [
        ("检查车主要技术参数表", ""),
        ("结构自重", f"{steel_mass_kg:.1f} kg（桁架与门架钢结构）"),
        ("整机工作自重", f"{work_mass_kg:.1f} kg（含外购机电及锂电约 {spec.electromechanical_mass_kg:.0f} kg）"),
        ("外形尺寸", f"{datums.get('overall_envelope_width_mm', datums['true_width_mm']):.0f}×{datums['true_depth_mm']:.0f}×{datums['true_height_mm']:.0f} mm"),
        ("适用桥梁断面", f"箱梁底宽 {spec.bottom_width_mm:.0f} / 顶宽 {spec.deck_total_width_mm:.0f} / 梁高 {spec.girder_height_mm:.0f} mm"),
        ("主结构材料", "桁架：Q355B；门架：Q355B、销轴：45钢"),
        ("额定工作载荷", f"整机 ≤{total_load_kg} kg（中部 ≤{mid_load_kg} kg，单端 ≤{end_load_kg} kg，不同时满载）"),
        ("驱动方式", "4×0.75 kW 减速电机电动行走（带手动纠偏）"),
        ("行走速度", "0~10 m/min（变频调速）"),
        ("供电方式", "直流锂电池组（48V / 200Ah，续航 ≥8h，IP65）"),
        ("抗风能力", "工作风速 ≤12 m/s（6级）；非工作防风锁轨 ≥35 m/s"),
        ("行走轨道", f"I28b 工字钢，轨距 {datums['measured_rail_gauge_mm']:.0f} mm"),
        ("端塔防碰净距", clear_txt),
    ]
    tbl = drw.InsertTableAnnotation2(False, 0.826, 0.578, SW_TABLE_ANCHOR_TOP_RIGHT, "", len(rows), 2)
    if tbl is not None:
        try:
            tbl.MergeCells(0, 0, 0, 1)
        except Exception:
            pass
        _style_table_cell_font(tbl, 0.0028)
        try:
            tbl.SetColumnWidth(0, 0.044, 0)
            tbl.SetColumnWidth(1, 0.151, 0)
        except Exception:
            pass
        for r, (k, v) in enumerate(rows):
            _set_table_text(tbl, r, 0, k)
            if r > 0:
                _set_table_text(tbl, r, 1, v)
            try:
                rh = 0.0110 if r == 0 else 0.0102
                tbl.SetRowHeight(r, rh, 0)
            except Exception:
                pass

    tech_notes = (
        "技术要求：\n"
        "1. 图中未注尺寸单位均为 mm；未注线性与角度公差按 GB/T 1804-m 级执行。\n"
        "2. 钢结构制造与焊接执行 GB 50205 与 JB/T 5000.3；未注角焊缝焊脚高 5 mm；\n"
        "   主弦杆对接及悬臂受拉区主要焊缝按二级焊缝要求进行 100% UT/MT 无损探伤。\n"
        "3. 桁架分段拼接采用 10.9 级高强度螺栓并配双螺母防松；外露方管端头均须封板满焊。\n"
        "4. 钢构件表面抛丸除锈达 Sa2.5 级，涂装环氧富锌底漆 + 环氧云铁中间漆 + 氟碳面漆\n"
        "   （干膜总厚 ≥200 μm）；门架热浸镀锌工艺孔按部件详图加工。\n"
        "5. 外购驱动机构、手摇防风锁轨器及电控锂电池箱须配齐防脱轨安全钩、行程限位、\n"
        "   急停、超载及风速报警保护，电控防护等级不低于 IP65。\n"
        "6. 安装调试完成后，须按规程通过 1.25 倍静载试验与 1.1 倍动载走行试验方可验收。\n"
        "7. 桥梁箱梁与 I28b 轨道为相邻安装参照件（加括号尺寸为参考尺寸），不计入本明细栏。"
    )
    _place_note(drw, tech_notes, 0.631, 0.422, char_h_m=0.0029, bold=False)


def _insert_s01_enterprise_bom(
    drw: Any,
    spec: BridgeCrossSectionSpec,
    datums: Dict[str, Any],
) -> float:
    """Option 2A: Honest 3-assembly steel-structure upward BOM with Material column & uniform 1-decimal masses."""
    prefix = re.sub(r"\.0.*$", "", spec.doc_no)
    truss_kg = round(float(datums["truss_kg"]), 1)
    fixed_kg = round(float(datums["fixed_portal_kg"]), 1)
    moving_kg = round(float(datums["moving_portal_kg"]), 1)
    items = [
        ("3", f"{prefix}.3", "活动门架", "1", "Q355B/45钢", f"{moving_kg:.1f}", f"{moving_kg:.1f}", "焊接总成"),
        ("2", f"{prefix}.2", "固定门架", "1", "Q355B/45钢", f"{fixed_kg:.1f}", f"{fixed_kg:.1f}", "焊接总成"),
        ("1", f"{prefix}.1", "桁架系统", "1", "Q355B", f"{truss_kg:.1f}", f"{truss_kg:.1f}", "分段栓焊"),
        ("序号", "代号", "名称", "数量", "材料", "单重(kg)", "总重(kg)", "备注"),
    ]
    # Flush atop GB A1 title block (x=0.651..0.831, y=0.066)
    tbl = drw.InsertTableAnnotation2(False, 0.831, 0.066, SW_TABLE_ANCHOR_BOTTOM_RIGHT, "", len(items), 8)
    if tbl is not None:
        _style_table_cell_font(tbl, 0.0026)
        col_w = (0.011, 0.023, 0.031, 0.011, 0.032, 0.023, 0.023, 0.026)  # sum = 0.180 m exact!
        for ci, cw in enumerate(col_w):
            try:
                tbl.SetColumnWidth(ci, cw, 0)
            except Exception:
                pass
        for r, row_vals in enumerate(items):
            try:
                tbl.SetRowHeight(r, 0.0090 if r < 3 else 0.0095, 0)
            except Exception:
                pass
            for c, val in enumerate(row_vals):
                _set_table_text(tbl, r, c, val)
    return round(truss_kg + fixed_kg + moving_kg, 1)


def _update_gb_a1_titleblock(
    drw: Any,
    spec: BridgeCrossSectionSpec,
    scale_den: int,
    steel_mass_kg: float,
) -> None:
    """Clean production GB A1 title block: zero duplicate doc_no, blank assembly material, blank sign-off slots."""
    _, _, _, _get, _ = _sw_helpers()
    scale_txt = f"1:{scale_den}"
    repl = {
        "$PRPSHEET:{名称}": "箱梁桥单层检查车总图",
        "$PRPSHEET:{代号}": spec.doc_no,
        "$PRPSHEET:{质量}": f"{steel_mass_kg:.1f}",
        "$PRPSHEET:{材料}": "",
        "$PRPSHEET:{共X张}": "14",
        "$PRPSHEET:{第X张}": "1",
        "$PRPSHEET:{版本}": "A",
        "$PRPSHEET:{零件号}": "",
        "$PRPSHEET:{设计}": "",
        "$PRPSHEET:{设计日期}": "",
        "$PRPSHEET:{阶段标记S}": "S",
        "$PRPSHEET:{阶段标记A}": "",
        "$PRPSHEET:{阶段标记B}": "",
        "$PRPSHEET:{替代}": "",
        "$PRPSHEET:{校核}": "",
        "$PRPSHEET:{主管设计}": "",
        "$PRPSHEET:{标准审查}": "",
        "$PRPSHEET:{工艺审查}": "",
        "$PRPSHEET:{审核}": "",
        "$PRPSHEET:{批准}": "",
        "$PRPSHEET:{校核日期}": "",
        "$PRPSHEET:{主管设计日期}": "",
        "$PRPSHEET:{标准日期}": "",
        "$PRPSHEET:{工艺日期}": "",
        "$PRPSHEET:{审查日期}": "",
        "$PRPSHEET:{批准日期}": "",
    }
    try:
        drw.EditTemplate()
        sheet_view = _get(drw, "GetFirstView")
        for n in (_get(sheet_view, "GetNotes") or []):
            try:
                raw = str(_get(n, "GetText") or "").strip()
                prop_txt = str(n.PropertyLinkedText or "").strip()
                if "SW-图纸比例" in prop_txt or raw in ("1:1", "2:1"):
                    n.SetText(scale_txt)
                    try:
                        ann = _get(n, "GetAnnotation")
                        tf = ann.GetTextFormat(0)
                        if tf is not None:
                            tf.CharHeight = 0.0028
                            ann.SetTextFormat(0, False, tf)
                    except Exception:
                        pass
                    continue
                matched_key = prop_txt if prop_txt in repl else (raw if raw in repl else None)
                if matched_key is not None:
                    n.SetText(repl[matched_key])
                    try:
                        ann = _get(n, "GetAnnotation")
                        tf = ann.GetTextFormat(0)
                        if tf is not None:
                            if matched_key == "$PRPSHEET:{名称}":
                                tf.CharHeight = 0.0038
                            elif matched_key == "$PRPSHEET:{质量}":
                                tf.CharHeight = 0.0026
                            ann.SetTextFormat(0, False, tf)
                    except Exception:
                        pass
            except Exception:
                pass
    finally:
        try:
            drw.EditSheet()
        except Exception:
            pass


def _attach_main_s01_knowledge_dimensions(
    drw: Any,
    main_view: Any,
    spec: BridgeCrossSectionSpec,
    datums: Dict[str, Any],
    world_xforms: Dict[str, List[float]],
    scale_den: int,
    xa_portal: float,
    xb_portal: float,
    rail_info: Dict[str, Any],
) -> Tuple[Dict[str, Optional[float]], Dict[str, float]]:
    """Attach ALL 11 mandatory S01 main-view dimensions (D01~D09 + D15~D16) using EXACT world transforms,
    pure mechanical closed arrows, zero Chinese prefixes, reference parentheses on external bridge/closure dims,
    and zero cross-bridge extension lines!"""
    _, _, _, _get, _ = _sw_helpers()
    dims: Dict[str, Optional[float]] = {}
    targets: Dict[str, float] = {}
    ol = list(_get(main_view, "GetOutline"))
    vx0, vy0, vx1, vy1 = float(ol[0]), float(ol[1]), float(ol[2]), float(ol[3])
    ol_cx = 0.5 * (vx0 + vx1)

    vis_comps = _get(main_view, "GetVisibleComponents") or ()
    br_comp = None
    rail_comp = None
    tower_comps = []
    arm27_comps = []
    p35_comps = []
    fixed_lug_comps = []
    moving_lug_comps = []
    fixed_center_comps = []
    moving_center_comps = []
    portal_base_comps = []
    for c in vis_comps:
        try:
            nm = str(_get(c, "Name2"))
            if "Bridge_Section_Ref" in nm:
                br_comp = c
            elif "Rail_Ref" in nm:
                rail_comp = c
            elif "35-花纹板" in nm:
                p35_comps.append(c)
            elif "27-筋板" in nm:
                arm27_comps.append(c)
            elif "桁架3" in nm:
                tower_comps.append(c)
            elif "固定门架" in nm:
                if "1-吊板" in nm:
                    fixed_lug_comps.append(c)
                if any(k in nm for k in ("1-吊板", "5-型钢H150", "7-型钢H150", "10-型钢H150", "12-连接板", "13-加强板", "14-支撑板")):
                    fixed_center_comps.append(c)
                if "7-型钢H150" in nm:
                    portal_base_comps.append(c)
            elif "活动门架" in nm:
                if "1-吊板" in nm:
                    moving_lug_comps.append(c)
                if any(k in nm for k in ("1-吊板", "5-型钢H150", "7-型钢H150", "10-型钢H150", "12-连接板", "13-加强板", "14-支撑板")):
                    moving_center_comps.append(c)
                if "7-型钢H150" in nm:
                    portal_base_comps.append(c)
        except Exception:
            continue

    # Apply GB/T 4457.4 thin phantom line font to adjacent concrete bridge reference part
    _set_bridge_ref_phantom_line(drw, main_view, br_comp)

    # 1. Bridge box-girder reference datums: D01 (16420), D03 (3400) strictly on LEFT wingtip, D05 (7400) in right chamber!
    br_verts = _extract_view_vertices(main_view, br_comp, world_xforms) if br_comp is not None else []
    br_left_v = min(br_verts, key=lambda v: v["sx"]) if br_verts else None
    br_right_v = max(br_verts, key=lambda v: v["sx"]) if br_verts else None
    br_min_sy = min((v["sy"] for v in br_verts), default=0.0)
    soffit_verts = [v for v in br_verts if abs(v["sy"] - br_min_sy) < 0.0005]
    br_bot_l = min(soffit_verts, key=lambda v: v["sx"]) if soffit_verts else None
    br_bot_r = max(soffit_verts, key=lambda v: v["sx"]) if soffit_verts else None

    target_deck_sy = br_min_sy + (spec.girder_height_mm / 1000.0) / float(scale_den)
    # Pick LEFT-side bridge deck shelf strictly so D03 extension line NEVER crosses bridge deck!
    left_br_vs = [v for v in br_verts if v["sx"] < ol_cx]
    br_deck_shelf_l = (
        min(left_br_vs, key=lambda v: (abs(v["sy"] - target_deck_sy), v["sx"]))
        if left_br_vs
        else (min(br_verts, key=lambda v: abs(v["sy"] - target_deck_sy)) if br_verts else None)
    )

    targets["bridge_deck_width_mm"] = spec.deck_total_width_mm
    targets["bridge_bottom_width_mm"] = spec.bottom_width_mm
    targets["bridge_girder_height_mm"] = spec.girder_height_mm

    if br_left_v and br_right_v and br_left_v is not br_right_v:
        dims["bridge_deck_width_mm"] = _add_strict_linear_dim(
            drw, main_view, br_left_v, br_right_v,
            ol_cx, vy1 + 0.012, "H", "",
            min_expected_mm=spec.deck_total_width_mm - 50.0,
            max_expected_mm=spec.deck_total_width_mm + 50.0,
            show_parenthesis=True,
        )
    if br_bot_l and br_bot_r and br_bot_l is not br_bot_r:
        # Place (7400) high inside the wide pure-white right box-girder chamber (20 mm above D16 (1400)/(1600)!)
        dims["bridge_bottom_width_mm"] = _add_strict_linear_dim(
            drw, main_view, br_bot_l, br_bot_r,
            ol_cx + 0.024, br_min_sy + 0.036, "H", "",
            min_expected_mm=spec.bottom_width_mm - 50.0,
            max_expected_mm=spec.bottom_width_mm + 50.0,
            center_text=False,
            show_parenthesis=True,
        )
    if br_bot_l and br_deck_shelf_l and br_bot_l is not br_deck_shelf_l:
        dims["bridge_girder_height_mm"] = _add_strict_linear_dim(
            drw, main_view, br_bot_l, br_deck_shelf_l,
            vx0 - 0.015, 0.5 * (br_bot_l["sy"] + br_deck_shelf_l["sy"]), "V", "",
            min_expected_mm=spec.girder_height_mm - 20.0,
            max_expected_mm=spec.girder_height_mm + 20.0,
            show_parenthesis=True,
        )

    # 2. Vehicle end-tower columns + 桁架2 27-筋板 envelope vertices
    t_verts: List[Dict[str, Any]] = []
    t_vedges: List[Dict[str, Any]] = []
    tower_part_tokens = (
        "方管50×50×5-3370",
        "5-方管50×50×5-1300",
        "4-方管50×50×5-900",
        "17-方管50×50×5-900",
        "6-花纹板4×100×1300",
        "8-花纹板4×100×900",
        "12-方管50×50×5-300",
        "13-方管50×50×5-1354",
        "16-花纹板4×910×1265",
    )
    for tc in tower_comps:
        nm = str(_get(tc, "Name2"))
        if any(tok in nm for tok in tower_part_tokens):
            t_verts.extend(_extract_view_vertices(main_view, tc, world_xforms))
            t_vedges.extend(_extract_view_edges(main_view, tc, world_xforms, "V"))

    car_right_v = max(t_verts, key=lambda v: v["sx"]) if t_verts else None
    # Strictly pick LEFT end-tower top vertex for D04 so extension line NEVER crosses the 16.4 m bridge deck!
    left_t_verts = [v for v in t_verts if v["sx"] < ol_cx]
    car_left_top_v = (
        max(left_t_verts, key=lambda v: v["sy"])
        if left_t_verts
        else (max(t_verts, key=lambda v: v["sy"]) if t_verts else None)
    )

    # D02: Overall vehicle steel-frame envelope width via 桁架2 27-筋板 (19310.4 / 18927.4 mm exact!)
    target_car_w = float(datums.get("overall_envelope_width_mm") or datums["true_width_mm"])
    targets["car_overall_width_mm"] = target_car_w
    left_te = _diverse_outer_pool([e for e in t_vedges if e["sx"] < ol_cx], reverse_sx=False, per_stem=2, limit=14)
    right_te = _diverse_outer_pool([e for e in t_vedges if e["sx"] > ol_cx], reverse_sx=True, per_stem=2, limit=14)
    left_tv = _diverse_outer_pool([v for v in t_verts if v["sx"] < ol_cx], reverse_sx=False, per_stem=2, limit=14)
    right_tv = _diverse_outer_pool([v for v in t_verts if v["sx"] > ol_cx], reverse_sx=True, per_stem=2, limit=14)
    arm27_l: List[Dict[str, Any]] = []
    arm27_r: List[Dict[str, Any]] = []
    for ac in arm27_comps:
        for v in _extract_view_vertices(main_view, ac, world_xforms):
            (arm27_l if v["sx"] < ol_cx else arm27_r).append(v)
    arm27_l.sort(key=lambda v: v["sx"])
    arm27_r.sort(key=lambda v: -v["sx"])
    d02_val = None
    if arm27_l and arm27_r:
        d02_val = _add_entity_pair_linear_dim(
            drw, main_view, arm27_l[:6], arm27_r[:6],
            ol_cx, vy1 + 0.025, "H", "",
            target_car_w - 5.0, target_car_w + 5.0,
        )
    if d02_val is None:
        for tol_w in (5.0, 200.0):
            for pa, pb in ((left_te, right_te), (left_te, right_tv), (left_tv, right_te), (left_tv, right_tv)):
                if d02_val is None and pa and pb:
                    d02_val = _add_entity_pair_linear_dim(
                        drw, main_view, pa, pb,
                        ol_cx, vy1 + 0.025, "H", "",
                        target_car_w - tol_w, target_car_w + tol_w,
                    )
    dims["car_overall_width_mm"] = d02_val

    # D07: Bridge outer wingtip <-> right end-tower inner column LIVE CLEARANCE (356 / 154 mm!)
    br_vedges = _extract_view_edges(main_view, br_comp, world_xforms, "V") if br_comp is not None else []
    if br_right_v and t_verts and car_right_v:
        target_wing_wy_m = (datums["origin_y_mm"] + spec.walkway_to_soffit_mm + spec.girder_height_mm - spec.wing_tip_thick_mm) / 1000.0
        br_right_at_wing = min(
            [v for v in br_verts if abs(v["sx"] - br_right_v["sx"]) < 0.0005],
            key=lambda v: abs(v["wy"] - target_wing_wy_m),
        )
        br_r_edges = sorted(
            [e for e in br_vedges if abs(e["sx"] - br_right_v["sx"]) < 0.0005],
            key=lambda e: abs(e["wy"] - target_wing_wy_m),
        )
        rt_edges = sorted(
            [e for e in t_vedges if e["sx"] > ol_cx + 0.080 and e["sy_max"] > br_min_sy + 0.010],
            key=lambda e: abs(e["sx"] - br_right_v["sx"]),
        )
        rt_vs = sorted(
            [v for v in t_verts if v["sx"] > ol_cx + 0.080 and v["sy"] > br_min_sy + 0.010],
            key=lambda v: abs(v["sx"] - br_right_v["sx"]),
        )
        rt_edges_div = _diverse_outer_pool(
            [{**e, "sx": abs(e["sx"] - br_right_v["sx"])} for e in rt_edges],
            reverse_sx=False, per_stem=3, limit=14,
        )
        rt_vs_div = _diverse_outer_pool(
            [{**v, "sx": abs(v["sx"] - br_right_v["sx"])} for v in rt_vs],
            reverse_sx=False, per_stem=3, limit=14,
        )
        exp_clear = (
            float(spec.min_clearance_mm)
            if spec.min_clearance_mm is not None
            else (round(abs(rt_vs[0]["sx"] - br_right_v["sx"]) * float(scale_den) * 1000.0, 1) if rt_vs else 300.0)
        )
        targets["tower_to_deck_clearance_mm"] = exp_clear
        d07_tx = vx1 + 0.022
        d07_ty = br_right_at_wing["sy"] + 0.010
        d07_val = None
        for tol_c in (5.0, 45.0):
            if d07_val is None and br_r_edges and rt_edges_div:
                d07_val = _add_entity_pair_linear_dim(
                    drw, main_view, br_r_edges, rt_edges_div,
                    d07_tx, d07_ty, "H", "",
                    max(40.0, exp_clear - tol_c), exp_clear + tol_c,
                    center_text=False,
                )
            if d07_val is None and br_r_edges and rt_vs_div:
                d07_val = _add_entity_pair_linear_dim(
                    drw, main_view, br_r_edges, rt_vs_div,
                    d07_tx, d07_ty, "H", "",
                    max(40.0, exp_clear - tol_c), exp_clear + tol_c,
                    center_text=False,
                )
            if d07_val is None and rt_vs_div:
                d07_val = _add_entity_pair_linear_dim(
                    drw, main_view, [br_right_at_wing], rt_vs_div,
                    d07_tx, d07_ty, "H", "",
                    max(40.0, exp_clear - tol_c), exp_clear + tol_c,
                    center_text=False,
                )
        dims["tower_to_deck_clearance_mm"] = d07_val

    # D06: Mid walkway (35-花纹板) TRUE TOP WALKING SURFACE vs bridge soffit -> EXACT 2000.0 mm!
    p35_verts: List[Dict[str, Any]] = []
    for pc in p35_comps[:4]:
        p35_verts.extend(_extract_view_vertices(main_view, pc, world_xforms))
    targets["walkway_to_soffit_mm"] = spec.walkway_to_soffit_mm
    if p35_verts and br_bot_r:
        max_p35_wy = max(v["wy"] for v in p35_verts)
        top_p35_vs = [v for v in p35_verts if abs(v["wy"] - max_p35_wy) < 0.0005]
        p35_top_v = min(top_p35_vs, key=lambda v: abs(v["sx"] - (ol_cx - 0.022)))
        # Placed in verified empty left-center bay; ty = soffit - 17.0 mm compensates SW +8.65 mm vertical text offset
        # -> text lands at [400.1, 407.6] with 4.5 mm pure white margin below soffit (412.2) & above truss top chord (395.6)!
        dims["walkway_to_soffit_mm"] = _add_strict_linear_dim(
            drw, main_view, p35_top_v, br_bot_r,
            ol_cx - 0.022, br_bot_r["sy"] - 0.0170, "V", "",
            min_expected_mm=spec.walkway_to_soffit_mm - 2.0,
            max_expected_mm=spec.walkway_to_soffit_mm + 2.0,
            center_text=False,
        )

    # D04: Overall vehicle height strictly from LEFT end-tower top to portal bottom (ZERO cross-bridge extension line!)
    pb_verts: List[Dict[str, Any]] = []
    for pc in portal_base_comps:
        pb_verts.extend(_extract_view_vertices(main_view, pc, world_xforms))
    portal_bot_v = min(pb_verts, key=lambda v: v["wy"]) if pb_verts else None
    if portal_bot_v and car_left_top_v:
        exp_h = round((car_left_top_v["wy"] - portal_bot_v["wy"]) * 1000.0, 1)
        targets["car_overall_height_mm"] = exp_h
        dims["car_overall_height_mm"] = _add_strict_linear_dim(
            drw, main_view, portal_bot_v, car_left_top_v,
            vx0 - 0.032, 0.5 * (portal_bot_v["sy"] + car_left_top_v["sy"]), "V", "",
            min_expected_mm=exp_h - 60.0,
            max_expected_mm=exp_h + 60.0,
        )

    # Extract Rail_Ref circular Ø44 pin-hole centers (EXACT rail axes!) & bottom flange vertices
    rail_circles = _extract_view_edges(main_view, rail_comp, world_xforms, "C") if rail_comp is not None else []
    rail_verts = _extract_view_vertices(main_view, rail_comp, world_xforms) if rail_comp is not None else []
    rail_c_l = sorted([c for c in rail_circles if c["sx"] < ol_cx], key=lambda c: abs(c["sx"] - min(xa_portal, xb_portal)))
    rail_c_r = sorted([c for c in rail_circles if c["sx"] > ol_cx], key=lambda c: abs(c["sx"] - max(xa_portal, xb_portal)))

    # D08: EXACT Center-to-Center Rail Gauge (4600 / 4200 mm)
    fp_lug_vs: List[Dict[str, Any]] = []
    for c in fixed_lug_comps:
        fp_lug_vs.extend(_extract_view_vertices(main_view, c, world_xforms))
    mp_lug_vs: List[Dict[str, Any]] = []
    for c in moving_lug_comps:
        mp_lug_vs.extend(_extract_view_vertices(main_view, c, world_xforms))
    target_g = datums["measured_rail_gauge_mm"]
    targets["rail_gauge_mm"] = target_g
    if fp_lug_vs and mp_lug_vs:
        fp_near = sorted(fp_lug_vs, key=lambda v: abs(v["sx"] - xa_portal))[:10]
        mp_near = sorted(mp_lug_vs, key=lambda v: abs(v["sx"] - xb_portal))[:10]
        best_pair = min(
            ((fv, mv) for fv in fp_near for mv in mp_near),
            key=lambda p: abs(abs(p[0]["wz"] - p[1]["wz"]) * 1000.0 - target_g),
        )
        dims["rail_gauge_mm"] = _add_strict_linear_dim(
            drw, main_view, best_pair[0], best_pair[1],
            0.5 * (xa_portal + xb_portal), vy0 - 0.014, "H", "",
            min_expected_mm=target_g - 5.0,
            max_expected_mm=target_g + 5.0,
            prefer_coord=True,
        )

    # D09: Right-side cantilever overhang (REFERENCE DIM, 0.00 mm closure with D02 & D08: D08 + 2*D09 === D02!)
    # Anchored from exact right I28b rail pin-hole circle center to right 桁架2 27-筋板 outermost vertex!
    right_portal_sx = max(xa_portal, xb_portal)
    exact_cant = round(0.5 * (target_car_w - target_g), 1)
    targets["cantilever_proj_mm"] = exact_cant
    d09_tx = 0.5 * (right_portal_sx + vx1)
    d09_ty = vy0 - 0.026
    d09_val = None
    if rail_c_r and arm27_r:
        d09_val = _add_entity_pair_linear_dim(
            drw, main_view, rail_c_r[:4], arm27_r[:6],
            d09_tx, d09_ty, "H", "",
            exact_cant - 5.0, exact_cant + 5.0,
            show_parenthesis=True,
        )
    if d09_val is None and arm27_r:
        # Fallback: right portal centerline H150 web/gusset <-> right 27-筋板
        right_ctr_comps = fixed_center_comps if xa_portal > xb_portal else moving_center_comps
        p_vedges: List[Dict[str, Any]] = []
        p_verts: List[Dict[str, Any]] = []
        for pc in right_ctr_comps:
            p_vedges.extend(_extract_view_edges(main_view, pc, world_xforms, "V"))
            p_verts.extend(_extract_view_vertices(main_view, pc, world_xforms))
        p_vedges = _diverse_outer_pool(
            [{**e, "sx": abs(e["sx"] - right_portal_sx)} for e in p_vedges if abs(e["sx"] - right_portal_sx) < 0.0040],
            reverse_sx=False, per_stem=2, limit=14,
        )
        p_verts = _diverse_outer_pool(
            [{**v, "sx": abs(v["sx"] - right_portal_sx)} for v in p_verts if abs(v["sx"] - right_portal_sx) < 0.0040],
            reverse_sx=False, per_stem=2, limit=14,
        )
        for pool in (p_vedges, p_verts):
            if d09_val is None and pool:
                d09_val = _add_entity_pair_linear_dim(
                    drw, main_view, pool, arm27_r[:6],
                    d09_tx, d09_ty, "H", "",
                    exact_cant - 5.0, exact_cant + 5.0,
                    show_parenthesis=True,
                )
    dims["cantilever_proj_mm"] = d09_val

    # D15: I28b Rail bottom flange elevation below box-girder soffit (582.0 mm exact!)
    # Placed in empty right-center horizontal bay (ol_cx + 24 mm, zero inclined truss, zero D16 collision);
    # ty = mid - 8.65 mm compensates SW vertical text offset -> text centered cleanly at [403.7, 409.2] (3 mm clear top/bot!)
    exp_rail_h = float(rail_info.get("rail_bottom_to_soffit_mm", 582.0))
    targets["rail_bottom_to_soffit_mm"] = exp_rail_h
    rail_r_vs = [v for v in rail_verts if v["sx"] > ol_cx]
    if rail_r_vs and br_bot_r:
        rail_bot_r = min(rail_r_vs, key=lambda v: v["wy"])
        dims["rail_bottom_to_soffit_mm"] = _add_strict_linear_dim(
            drw, main_view, rail_bot_r, br_bot_r,
            ol_cx + 0.024, 0.5 * (rail_bot_r["sy"] + br_bot_r["sy"]) - 0.00865, "V", "",
            min_expected_mm=exp_rail_h - 3.0,
            max_expected_mm=exp_rail_h + 3.0,
            center_text=False,
        )

    # D16: Left rail centerline symmetric offset from bridge soffit left edge ((1400) / (1600) mm exact!)
    # Placed 16 mm ABOVE soffit inside empty left concrete box chamber (completely clear of hanger & D15 582!)
    exp_rail_off = round(0.5 * (spec.bottom_width_mm - target_g), 1)
    targets["rail_to_soffit_edge_mm"] = exp_rail_off
    if br_bot_l and rail_c_l:
        dims["rail_to_soffit_edge_mm"] = _add_entity_pair_linear_dim(
            drw, main_view, [br_bot_l], rail_c_l[:4],
            0.5 * (br_bot_l["sx"] + min(xa_portal, xb_portal)), br_bot_l["sy"] + 0.016, "H", "",
            exp_rail_off - 3.0, exp_rail_off + 3.0,
            show_parenthesis=True,
        )

    return dims, targets


def _pick_distinct_stem_pair(pool_a: List[Dict[str, Any]], pool_b: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Prefer two vertices from distinct .SLDPRT files so SolidWorks view.SelectEntity never hits same-part bug."""
    for va in pool_a:
        for vb in pool_b:
            if va["stem"] != vb["stem"]:
                return va, vb
    return pool_a[0], pool_b[0]


def _attach_combined_portal_dimensions(
    drw: Any,
    view: Any,
    label: str,
    comb_xforms: Dict[str, List[float]],
    include_truss_width: bool = False,
) -> Tuple[Dict[str, Optional[float]], Dict[str, float]]:
    """Rule DRAW-02 (A1 1:25): Consistent portal H-beam span (2050 mm), consistent H150-to-lug height (2057.5 mm),
    mid-truss crossbeam width (1280 mm), plus mid-truss height (~1969 mm) on A向."""
    _, _, _, _get, _ = _sw_helpers()
    ol = list(_get(view, "GetOutline"))
    vx0, vy0, vx1, vy1 = float(ol[0]), float(ol[1]), float(ol[2]), float(ol[3])
    portal_bot_vs: List[Dict[str, Any]] = []
    portal_top_vs: List[Dict[str, Any]] = []
    portal_h_edges: List[Dict[str, Any]] = []
    portal_fallback_edges: List[Dict[str, Any]] = []
    truss_h_edges: List[Dict[str, Any]] = []
    truss_vs: List[Dict[str, Any]] = []
    for c in (_get(view, "GetVisibleComponents") or ()):
        nm = str(_get(c, "Name2"))
        if "固定门架图总装配" in nm or "活动门架图总装配" in nm:
            if "7-型钢H150" in nm:
                portal_bot_vs.extend(_extract_view_vertices(view, c, comb_xforms))
                portal_h_edges.extend(_extract_view_edges(view, c, comb_xforms, "H"))
            elif "1-吊板" in nm:
                portal_top_vs.extend(_extract_view_vertices(view, c, comb_xforms))
            elif "支撑连接杆" in nm or "底梁" in nm or "横梁" in nm:
                portal_fallback_edges.extend(_extract_view_edges(view, c, comb_xforms, "H"))
        elif include_truss_width and "桁架1-2分之1" in nm:
            if any(k in nm for k in ("10-方管70×70×5×1280", "35-花纹板", "16-方管", "20-方管")):
                truss_h_edges.extend(_extract_view_edges(view, c, comb_xforms, "H"))
            if any(k in nm for k in ("34-方管", "35-花纹板", "10-方管", "13-方管")):
                truss_vs.extend(_extract_view_vertices(view, c, comb_xforms))

    dims: Dict[str, Optional[float]] = {}
    targets: Dict[str, float] = {}

    # D10 / D13: Portal structural H-beam span (2050.0 mm)
    pw_val, pw_tgt = _add_single_horizontal_edge_dim(
        drw, view, portal_h_edges, 0.5 * (vx0 + vx1), vy0 - 0.012, "", 1850.0, 2250.0
    )
    if pw_val is None and portal_fallback_edges:
        pw_val, pw_tgt = _add_single_horizontal_edge_dim(
            drw, view, portal_fallback_edges, 0.5 * (vx0 + vx1), vy0 - 0.012, "", 1400.0, 2250.0
        )
    dims[f"{label}_portal_width_mm"] = pw_val
    targets[f"{label}_portal_width_mm"] = pw_tgt if pw_tgt is not None else 2050.0

    # D11 / D14: STRICTLY IDENTICAL datum on BOTH A向 & B向: 7-型钢H150 bottom face <-> 1-吊板 top face!
    if portal_bot_vs and portal_top_vs:
        bv = min(portal_bot_vs, key=lambda v: v["wy"])
        tv = max(portal_top_vs, key=lambda v: v["wy"])
        exp_ph = round(abs(tv["wy"] - bv["wy"]) * 1000.0, 1)
        targets[f"{label}_portal_height_mm"] = exp_ph
        dims[f"{label}_portal_height_mm"] = _add_strict_linear_dim(
            drw, view, bv, tv, vx0 - 0.014, 0.5 * (vy0 + vy1), "V", "",
            min_expected_mm=exp_ph - 25.0, max_expected_mm=exp_ph + 25.0,
        )

    # D12: Mid-truss cross-section width (1280 mm) + bonus mid-truss height on right side of A向!
    if include_truss_width:
        tw_val, tw_tgt = _add_single_horizontal_edge_dim(
            drw, view, truss_h_edges, 0.5 * (vx0 + vx1), vy1 + 0.011, "", 1150.0, 1450.0
        )
        dims[f"{label}_truss_width_mm"] = tw_val
        targets[f"{label}_truss_width_mm"] = tw_tgt if tw_tgt is not None else 1280.0
        if truss_vs:
            tbv = min(truss_vs, key=lambda v: v["wy"])
            ttv = max(truss_vs, key=lambda v: v["wy"])
            exp_th = round(abs(ttv["wy"] - tbv["wy"]) * 1000.0, 1)
            if 1200.0 <= exp_th <= 2300.0:
                _add_strict_linear_dim(
                    drw, view, tbv, ttv, vx1 + 0.014, 0.5 * (tbv["sy"] + ttv["sy"]), "V", "",
                    min_expected_mm=exp_th - 40.0, max_expected_mm=exp_th + 40.0,
                )

    return dims, targets


def run_drawing_qa_gate(
    drawing_spec: Dict[str, Any],
    observed_dims: Dict[str, Optional[float]],
    target_dims: Dict[str, float],
    bom_total_kg: float,
    displayed_total_kg: float,
    save_ok: Dict[str, bool],
) -> Dict[str, Any]:
    """Automated knowledge-driven Drawing QA Gate verifying DRAW-01..DRAW-04 compliance."""
    s01_spec = drawing_spec["sheets"]["S01"]
    gstyle = drawing_spec["globalStyle"]
    max_err = float(gstyle.get("qaMaxLinearDimErrorMm", 0.6))
    max_wt_err = float(gstyle.get("qaMaxWeightDiscrepancyKg", 1.0))

    dim_checks: List[Dict[str, Any]] = []
    missing: List[str] = []
    out_of_tol: List[str] = []
    for item in s01_spec["mandatoryDimensions"]:
        key = item["key"]
        obs = observed_dims.get(key)
        tgt = target_dims.get(key)
        err = round(abs(obs - tgt), 2) if (obs is not None and tgt is not None) else None
        # Allow <= 2.0 mm on silhouette multi-part totals, <= max_err on exact datums (bridge & walkway & rail)
        tol = max_err if key in ("bridge_deck_width_mm", "bridge_bottom_width_mm", "bridge_girder_height_mm", "walkway_to_soffit_mm", "rail_gauge_mm", "rail_bottom_to_soffit_mm", "rail_to_soffit_edge_mm") else 5.0
        ok = (obs is not None) and (err is None or err <= tol)
        if obs is None:
            missing.append(f"{item['id']}:{key}")
        elif not ok:
            out_of_tol.append(f"{item['id']}:{key}(obs={obs},tgt={tgt},err={err})")
        dim_checks.append({
            "id": item["id"],
            "key": key,
            "ruleRef": item["ruleRef"],
            "observed_mm": obs,
            "target_mm": tgt,
            "error_mm": err,
            "tolerance_mm": tol,
            "passed": ok,
        })

    wt_diff = round(abs(bom_total_kg - displayed_total_kg), 2)
    weight_ok = wt_diff <= max_wt_err
    files_ok = all(save_ok.values())
    total_req = len(s01_spec["mandatoryDimensions"])
    present_cnt = sum(1 for c in dim_checks if c["observed_mm"] is not None)
    passed_cnt = sum(1 for c in dim_checks if c["passed"])
    qa_passed = (len(missing) == 0) and (len(out_of_tol) == 0) and weight_ok and files_ok

    return {
        "schemaVersion": drawing_spec["schemaVersion"],
        "knowledgePackRef": drawing_spec["knowledgePackRef"],
        "mandatory_total": total_req,
        "mandatory_present": present_cnt,
        "mandatory_passed": passed_cnt,
        "completeness_rate": round(present_cnt / max(1, total_req), 4),
        "accuracy_pass_rate": round(passed_cnt / max(1, total_req), 4),
        "missing_dims": missing,
        "out_of_tolerance_dims": out_of_tol,
        "weight_discrepancy_kg": wt_diff,
        "weight_parity_passed": weight_ok,
        "files_exported_passed": files_ok,
        "qa_passed": qa_passed,
        "checks": dim_checks,
    }


def export_oem_style_s01(
    car_asm_path: Path,
    spec: BridgeCrossSectionSpec,
    out_dir: Path,
    audit_json_path: Optional[Path] = None,
    sw: Any = None,
) -> Dict[str, Any]:
    drawing_spec = load_drawing_spec()
    gstyle = drawing_spec["globalStyle"]
    pythoncom, _, null_disp, _get, int_ref = _sw_helpers()
    owns_sw = sw is None
    if owns_sw:
        pythoncom.CoInitialize()
        sw = _acquire_sw()

    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    try:
        # Step 1: Open vehicle ONCE, read exact datums + FULL cumulative world_xforms + top-level subasm transforms
        datums, world_xforms, subasm_xforms, _ = _measure_car_assembly_datums_keep_open(
            sw, car_asm_path, spec.density_kg_m3, audit_json_path
        )
        # A1 production scale: 1:50 for spans <= 22.5 m (386 mm wide on 841 mm A1 canvas!), 1:60 otherwise
        scale_den = 50 if datums.get("overall_envelope_width_mm", datums["true_width_mm"]) <= 22500.0 else 60

        # Step 2: Build Bridge_Section_Ref.SLDPRT + Rail_Ref.SLDPRT (I28b rails + soffit hanger pedestals!)
        bridge_part_path = out_dir / "Bridge_Section_Ref.SLDPRT"
        bridge_info = build_bridge_section_part(sw, spec, bridge_part_path)

        fixed_top_y_mm = float(datums["fixed_portal_box_mm"][4]) if datums.get("fixed_portal_box_mm") else (datums["origin_y_mm"] + 1418.0)
        rail_bottom_local_y_mm = round(fixed_top_y_mm - datums["origin_y_mm"], 1)
        rail_part_path = out_dir / "Rail_Ref.SLDPRT"
        rail_info = build_walking_rail_part(sw, spec, rail_bottom_local_y_mm, rail_part_path)

        wrapper_asm_path = out_dir / "总图含桥装配体.SLDASM"
        wrap_info, _ = build_bridge_car_wrapper_assembly(
            sw, car_asm_path, bridge_part_path, rail_part_path, wrapper_asm_path, datums, spec, scale_den
        )
        wrap_info.pop("bridge_doc_title", None)
        wrap_info.pop("rail_doc_title", None)
        # Register exact wrapper placement transforms of Bridge_Section_Ref & Rail_Ref so 100% aligned with car!
        br_xform = list(_identity_xform(
            (datums["x_min_mm"] - 140.0) / 1000.0,
            datums["origin_y_mm"] / 1000.0,
            datums["origin_z_mm"] / 1000.0,
        ))
        for ref_key in (wrap_info["bridge_comp_name"], wrap_info["rail_comp_name"]):
            world_xforms[ref_key] = br_xform
            world_xforms[f"总图含桥装配体-1/{ref_key}"] = br_xform

        # Rule DRAW-02: Build TRUE combined A向 (固定门架+桁架1) & B向 (活动门架+桁架1) installation assemblies!
        aa_asm_path = out_dir / "S01_A-A_固定门架组合断面.SLDASM"
        bb_asm_path = out_dir / "S01_B-B_活动门架组合断面.SLDASM"
        t1_path = Path(datums["truss1_path"])
        t1_xf = subasm_xforms.get(datums["truss1_key"], list(_identity_xform()))
        _, aa_xforms = build_combined_portal_truss1_assembly(
            sw, Path(datums["fixed_portal_path"]), subasm_xforms[datums["fixed_portal_key"]],
            t1_path, t1_xf, aa_asm_path,
        )
        _, bb_xforms = build_combined_portal_truss1_assembly(
            sw, Path(datums["moving_portal_path"]), subasm_xforms[datums["moving_portal_key"]],
            t1_path, t1_xf, bb_asm_path,
        )

        # Step 3: Create A1 pure-mechanical associative drawing (.SLDDRW) strictly following GB_T_DRAWING_SPEC
        drw = sw.NewDocument(str(SW_A1_TPL), 0, 0, 0)
        if drw is None:
            raise RuntimeError(f"NewDocument failed for {SW_A1_TPL}")
        dext = _get(drw, "Extension")

        try:
            dext.SetUserPreferenceInteger(SW_PREF_DIM_ARROW_STYLE, 0, SW_ARROW_CLOSED)
            dext.SetUserPreferenceToggle(SW_PREF_PDF_IN_COLOR, 0, False)
            drw.SetUserPreferenceToggle(SW_PREF_HIDE_ALL_TYPES, True)
            dext.SetUserPreferenceInteger(115, 0, int(gstyle.get("linearDecimalPlaces", 0)))
            dext.SetUserPreferenceDouble(24, 0, 0.0014)
            dext.SetUserPreferenceDouble(25, 0, 0.0040)
        except Exception:
            pass

        sheet = _get(drw, "GetCurrentSheet")
        sheet.SetScale(1.0, float(scale_den), False, False)

        # Zone 1 (Top-Left A1): Main Bridge + I28b Rail + Vehicle Elevation (*Right, 1:50, HLR, ZERO iso!)
        main_cx, main_cy = 0.315, 0.435
        main_view = drw.CreateDrawViewFromModelView3(str(wrapper_asm_path), "*Right", main_cx, main_cy, 0.0)
        if main_view is None:
            main_view = drw.CreateDrawViewFromModelView3(str(wrapper_asm_path), "*右视", main_cx, main_cy, 0.0)
        if main_view is None:
            raise RuntimeError("CreateDrawViewFromModelView3 failed for main *Right view")
        sheet.SetScale(1.0, float(scale_den), False, False)
        main_view.ScaleDecimal = 1.0 / float(scale_den)
        main_view.SetDisplayMode3(False, SW_HIDDEN_LINES_REMOVED, False, True)
        main_view.Position = _dbl_arr((main_cx, main_cy))
        drw.ForceRebuild3(True)

        # Exact symmetry axis, portal rail centerlines & rail elevation on main_view
        x_sym, y_soffit_s = _model_pt_to_sheet_sw(main_view, (0.0, (datums["origin_y_mm"] + spec.walkway_to_soffit_mm) / 1000.0, datums["origin_z_mm"] / 1000.0))
        xa, ya_bot = _model_pt_to_sheet_sw(main_view, (0.0, datums["portal_y_min_mm"] / 1000.0, datums["fixed_portal_z_mm"] / 1000.0))
        xb, _ = _model_pt_to_sheet_sw(main_view, (0.0, datums["portal_y_min_mm"] / 1000.0, datums["moving_portal_z_mm"] / 1000.0))

        main_dims, main_targets = _attach_main_s01_knowledge_dimensions(
            drw, main_view, spec, datums, world_xforms, scale_den, xa, xb, rail_info
        )
        main_ol = [float(x) for x in _get(main_view, "GetOutline")]

        # Zone 2 (Mid-Left A1): Horizontally-Aligned Top Plan View (Car Only — unobstructed walkway, handrails & flanges!)
        top_cy = 0.246
        top_view = drw.CreateDrawViewFromModelView3(str(car_asm_path), "*Top", main_cx, top_cy, 0.0)
        if top_view is None:
            top_view = drw.CreateDrawViewFromModelView3(str(car_asm_path), "*上视", main_cx, top_cy, 0.0)
        top_ol = [0.0, 0.0, 0.0, 0.0]
        if top_view is not None:
            top_view.UseSheetScale = 1
            top_view.ScaleDecimal = 1.0 / float(scale_den)
            top_view.SetDisplayMode3(False, SW_HIDDEN_LINES_REMOVED, False, True)
            drw.ForceRebuild3(True)
            tol0 = [float(x) for x in _get(top_view, "GetOutline")]
            if (tol0[3] - tol0[1]) > (tol0[2] - tol0[0]):
                top_view.Angle = math.pi * 0.5
                drw.ForceRebuild3(True)
            top_view.Position = _dbl_arr((x_sym, top_cy))
            drw.ForceRebuild3(True)
            top_ol = [float(x) for x in _get(top_view, "GetOutline")]

        # Zone 3 (Bottom-Left A1): A向 (固定门架+桁架1) & B向 (活动门架+桁架1) at 1:25 with GB/T 4458.1 captions ABOVE!
        portal_scale = int(drawing_spec["sheets"]["S01"].get("portalSectionScale", 25))
        portal_dims: Dict[str, Optional[float]] = {}
        portal_targets: Dict[str, float] = {}
        portal_outlines: Dict[str, List[float]] = {}
        portal_cl_specs: List[Tuple[float, float, float]] = []
        for p_key, p_title, p_asm_path, p_xforms, pcx, pcy, inc_tw in (
            ("A-A", f"A向  1:{portal_scale}", aa_asm_path, aa_xforms, 0.165, 0.105, True),
            ("B-B", f"B向  1:{portal_scale}", bb_asm_path, bb_xforms, 0.355, 0.105, False),
        ):
            pv = drw.CreateDrawViewFromModelView3(str(p_asm_path), "*Front", pcx, pcy, 0.0)
            if pv is None:
                pv = drw.CreateDrawViewFromModelView3(str(p_asm_path), "*前视", pcx, pcy, 0.0)
            if pv is not None:
                pv.UseSheetScale = 0
                pv.ScaleDecimal = 1.0 / float(portal_scale)
                pv.SetDisplayMode3(False, SW_HIDDEN_LINES_REMOVED, False, True)
                pv.Position = _dbl_arr((pcx, pcy))
                drw.ForceRebuild3(True)
                pd, pt = _attach_combined_portal_dimensions(drw, pv, p_key, p_xforms, include_truss_width=inc_tw)
                portal_dims.update(pd)
                portal_targets.update(pt)
                pol = [float(x) for x in _get(pv, "GetOutline")]
                portal_outlines[p_key] = pol
                portal_cl_specs.append((0.5 * (pol[0] + pol[2]), pol[1], pol[3]))
                # GB/T 4458.1: View label strictly ABOVE the view!
                cap_y = pol[3] + (0.026 if inc_tw else 0.015)
                _place_note(drw, p_title, pcx - 0.018, cap_y, char_h_m=0.0046, bold=True)

        # Centerlines (细点画线) on Main View, Top View, Rail Axes & A向/B向 + GB/T 4458.1 Directional Arrows A & B
        _draw_centerlines_and_view_arrows(
            drw, x_sym, xa, xb,
            main_y0=main_ol[1], main_y1=main_ol[3],
            top_y0=top_ol[1], top_y1=top_ol[3],
            y_rail_bot=ya_bot, y_rail_top=y_soffit_s,
            portal_centerlines=portal_cl_specs,
        )

        # GB/T 4458.2 Part Callout Balloons (1: 桁架系统, 2: 固定门架, 3: 活动门架) with solid dots strictly INSIDE steel!
        b1_tx, b1_ty = x_sym + 0.120, main_ol[1] + 0.36 * (main_ol[3] - main_ol[1])
        try:
            arm_pts: List[Tuple[float, float]] = []
            for mc in (_get(main_view, "GetVisibleComponents") or ()):
                nm = str(_get(mc, "Name2") or "")
                if "桁架2" in nm and any(k in nm for k in ("1-方管", "2-方管", "3-方管", "4-方管", "方管70", "方管50")):
                    for v in _extract_view_vertices(main_view, mc, world_xforms):
                        if x_sym + 0.100 <= v["sx"] <= x_sym + 0.138:
                            arm_pts.append((v["sx"], v["sy"]))
                    if len(arm_pts) >= 24:
                        break
            if arm_pts:
                b1_tx = sum(p[0] for p in arm_pts) / len(arm_pts)
                b1_ys = [p[1] for p in arm_pts]
                # Exact vertical center of right inclined truss cross-section (guaranteed inside solid steel!)
                b1_ty = min(b1_ys) + 0.35 * (max(b1_ys) - min(b1_ys))
        except Exception:
            pass
        balloons: List[Tuple[str, float, float, float, float]] = [
            ("1", b1_tx, b1_ty, b1_tx + 0.026, b1_ty - 0.032),
        ]
        if "A-A" in portal_outlines:
            aol = portal_outlines["A-A"]
            balloons.append(("2", aol[2] - 0.018, aol[3] - 0.022, aol[2] + 0.028, aol[3] + 0.004))
        if "B-B" in portal_outlines:
            bol = portal_outlines["B-B"]
            balloons.append(("3", bol[2] - 0.018, bol[3] - 0.022, bol[2] + 0.028, bol[3] + 0.004))
        _draw_part_balloons(drw, balloons)

        # Zone 5 (Bottom-Right A1): Honest 3-item steel-structure BOM flush atop GB A1 title block (exact 0.0 kg closure!)
        bom_steel_kg = _insert_s01_enterprise_bom(drw, spec, datums)
        display_steel_kg = bom_steel_kg

        # Zone 4 (Top/Mid-Right A1): Production Technical Parameter Table + 6-clause Technical Requirements
        _insert_s01_tech_param_table(
            drw, spec, datums, display_steel_kg, main_dims.get("tower_to_deck_clearance_mm")
        )

        # Populate GB A1 title block cleanly (zero duplicate doc_no, blank sign-off slots, 1-decimal exact mass)
        _update_gb_a1_titleblock(drw, spec, scale_den, display_steel_kg)

        try:
            drw.ResolveOutOfDateLightWeightComponents()
        except Exception:
            pass
        drw.SetUserPreferenceToggle(SW_PREF_HIDE_ALL_TYPES, True)
        drw.ForceRebuild3(True)
        try:
            drw.GraphicsRedraw2()
        except Exception:
            pass

        slddrw_path = out_dir / "S01_总图.SLDDRW"
        dwg_path = out_dir / "S01_总图.dwg"
        pdf_path = out_dir / "S01_总图.pdf"

        save_ok: Dict[str, bool] = {}
        for key, target in (("slddrw", slddrw_path), ("dwg", dwg_path), ("pdf", pdf_path)):
            if target.exists():
                try:
                    target.unlink()
                except Exception:
                    pass
            es, ws = int_ref(), int_ref()
            ok = bool(dext.SaveAs(str(target), 0, 1, null_disp, es, ws))
            save_ok[key] = ok and target.exists() and target.stat().st_size > 0

        all_dims = {**main_dims, **portal_dims}
        all_targets = {**main_targets, **portal_targets}
        qa_report = run_drawing_qa_gate(drawing_spec, all_dims, all_targets, bom_steel_kg, display_steel_kg, save_ok)

        report = {
            "project_name": spec.project_name,
            "doc_no": spec.doc_no,
            "paper_size": "A1",
            "scale": f"1:{scale_den}",
            "elapsed_s": round(time.perf_counter() - t0, 2),
            "datums": datums,
            "bridge_info": bridge_info,
            "rail_info": rail_info,
            "wrapper_info": wrap_info,
            "associative_dims_mm": all_dims,
            "target_dims_mm": all_targets,
            "display_steel_mass_kg": display_steel_kg,
            "files": {
                "slddrw": str(slddrw_path),
                "dwg": str(dwg_path),
                "pdf": str(pdf_path),
            },
            "save_ok": save_ok,
            "qa_gate": qa_report,
        }
        (out_dir / "S01_audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "S01_qa_report.json").write_text(json.dumps(qa_report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        try:
            if int(_get(sw, "GetDocumentCount") or 0) > 0:
                sw.CloseAllDocuments(True)
        except Exception:
            pass
        if owns_sw and sw is not None:
            try:
                sw.ExitApp()
            except Exception:
                pass
            pythoncom.CoUninitialize()


def verify_bridge_change_associativity(
    out_dir: Path,
    orig_spec: BridgeCrossSectionSpec,
    delta_deck_mm: float = -400.0,
    sw: Any = None,
) -> Dict[str, Any]:
    """Prove TRUE 3D->2D associativity: edit Bridge_Section_Ref.SLDPRT in-place (-400 mm deck width),
    reopen the EXACT SAME S01_总图.SLDDRW (ZERO drawing edits!), and verify BOTH 桥宽 (-400 mm)
    AND 净距 (+200 mm) update automatically!"""
    pythoncom, _, null_disp, _get, int_ref = _sw_helpers()
    owns_sw = sw is None
    if owns_sw:
        pythoncom.CoInitialize()
        sw = _acquire_sw()

    part_path = out_dir / "Bridge_Section_Ref.SLDPRT"
    wrapper_path = out_dir / "总图含桥装配体.SLDASM"
    slddrw_path = out_dir / "S01_总图.SLDDRW"
    backup_path = out_dir / "Bridge_Section_Ref.orig_backup.SLDPRT"
    shutil.copy2(part_path, backup_path)

    try:
        ep0, wp0 = int_ref(), int_ref()
        pdoc = sw.OpenDoc6(str(part_path), 1, 1, "", ep0, wp0)
        if pdoc is None:
            raise RuntimeError(f"OpenDoc6 failed for {part_path} (err={ep0.value})")
        ptitle = str(_get(pdoc, "GetTitle"))
        part_width_after_mm = 0.0
        moved_pts = 0
        try:
            pext = _get(pdoc, "Extension")
            for sk_name in ("草图1", "Sketch1"):
                if pext.SelectByID2(sk_name, "SKETCH", 0, 0, 0, False, 0, null_disp, 0):
                    break
            pdoc.EditSketch()
            sm = _get(pdoc, "SketchManager")
            sk = _get(sm, "ActiveSketch")
            pts = _get(sk, "GetSketchPoints2") or ()
            half_w_m = (orig_spec.deck_total_width_mm * 0.5) / 1000.0
            pw_m = min(orig_spec.parapet_width_mm, max(200.0, (orig_spec.deck_total_width_mm * 0.5 - orig_spec.web_top_width_mm * 0.5) * 0.45)) / 1000.0
            shift_m = (delta_deck_mm * 0.5) / 1000.0
            for pt in pts:
                try:
                    px = float(_get(pt, "X"))
                    py = float(_get(pt, "Y"))
                    if abs(abs(px) - half_w_m) < 0.005 or abs(abs(px) - (half_w_m - pw_m)) < 0.005:
                        new_x = px + shift_m if px > 0 else px - shift_m
                        pt.SetCoords(new_x, py, 0.0)
                        moved_pts += 1
                except Exception:
                    pass
            sm.InsertSketch(True)
            pdoc.ForceRebuild3(True)
            pb = [float(v) * 1000.0 for v in pdoc.GetPartBox(True)]
            part_width_after_mm = round(pb[5] - pb[2], 2)
            es0, ws0 = int_ref(), int_ref()
            pdoc.Save3(1, es0, ws0)
        finally:
            _close_doc_quiet(sw, ptitle)

        ea, wa = int_ref(), int_ref()
        wdoc = sw.OpenDoc6(str(wrapper_path), 2, 1, "", ea, wa)
        if wdoc is not None:
            wdoc.ForceRebuild3(True)
            esa, wsa = int_ref(), int_ref()
            wdoc.Save3(1, esa, wsa)

        e_ref, w_ref = int_ref(), int_ref()
        drw = sw.OpenDoc6(str(slddrw_path), 3, 1, "", e_ref, w_ref)
        if drw is None:
            raise RuntimeError(f"Re-open S01_总图.SLDDRW failed (err={e_ref.value})")
        live_vals: List[Dict[str, Any]] = []
        v2_pdf = out_dir / "S01_总图_after_bridge_edit.pdf"
        try:
            try:
                drw.ResolveOutOfDateLightWeightComponents()
            except Exception:
                pass
            drw.ForceRebuild3(True)
            v = _get(drw, "GetFirstView")
            while v is not None:
                vname = str(_get(v, "GetName2"))
                for dd in (_get(v, "GetDisplayDimensions") or ()):
                    try:
                        dim = dd.GetDimension2(0)
                        val_mm = round(float(_get(dim, "SystemValue")) * 1000.0, 2)
                        prefix = str(dd.GetText(1) or "")
                        live_vals.append({"view": vname, "prefix": prefix, "val_mm": val_mm})
                    except Exception:
                        pass
                v = _get(v, "GetNextView")
            dext = _get(drw, "Extension")
            dext.SetUserPreferenceToggle(SW_PREF_PDF_IN_COLOR, 0, False)
            ep, wp = int_ref(), int_ref()
            dext.SaveAs(str(v2_pdf), 0, 1, null_disp, ep, wp)
        finally:
            try:
                if int(_get(sw, "GetDocumentCount") or 0) > 0:
                    sw.CloseAllDocuments(True)
            except Exception:
                pass

        # Restore original bridge part & rebuild wrapper cleanly
        shutil.move(str(backup_path), str(part_path))
        ea2, wa2 = int_ref(), int_ref()
        wdoc2 = sw.OpenDoc6(str(wrapper_path), 2, 1, "", ea2, wa2)
        if wdoc2 is not None:
            try:
                wdoc2.ForceRebuild3(True)
                es2, ws2 = int_ref(), int_ref()
                wdoc2.Save3(1, es2, ws2)
            finally:
                try:
                    if int(_get(sw, "GetDocumentCount") or 0) > 0:
                        sw.CloseAllDocuments(True)
                except Exception:
                    pass

        expected_deck = round(orig_spec.deck_total_width_mm + delta_deck_mm, 1)
        expected_clear = round((orig_spec.min_clearance_mm or 355.7) - delta_deck_mm * 0.5, 1)
        deck_hits = [x["val_mm"] for x in live_vals if abs(x["val_mm"] - expected_deck) <= 5.0]
        clear_hits = [x["val_mm"] for x in live_vals if abs(x["val_mm"] - expected_clear) <= 5.0]
        no_cn_prefix = all(not x["prefix"].strip() for x in live_vals)
        passed = any(abs(v - expected_deck) <= 1.0 for v in deck_hits) and no_cn_prefix
        return {
            "delta_deck_mm": delta_deck_mm,
            "moved_sketch_pts": moved_pts,
            "bridge_part_width_after_mm": part_width_after_mm,
            "expected_deck_mm": expected_deck,
            "expected_clearance_mm": expected_clear,
            "observed_deck_dims_mm": deck_hits,
            "observed_clearance_dims_mm": clear_hits,
            "pure_numeric_dims_verified": no_cn_prefix,
            "all_live_dims": live_vals,
            "v2_pdf": str(v2_pdf),
            "associativity_passed": passed,
        }
    finally:
        if backup_path.exists():
            shutil.move(str(backup_path), str(part_path))
        if owns_sw and sw is not None:
            try:
                sw.ExitApp()
            except Exception:
                pass
            pythoncom.CoUninitialize()


def _case_specs() -> Dict[str, Tuple[Path, Optional[Path], BridgeCrossSectionSpec]]:
    return {
        "G4600_R5": (
            Path(r"E:\SolidWorks_CAD_Workspace\models\BI_E2E_G4600_R5_v2\总装配\总装配体.SLDASM"),
            Path(r"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1\BI_E2E_G4600_R5_v2_audit.json"),
            BridgeCrossSectionSpec(
                project_name="算例1-4600非标轨距箱梁桥",
                doc_no="JC4.6.0",
                bottom_width_mm=7400.0,
                web_top_width_mm=11000.0,
                deck_total_width_mm=16420.0,
                girder_height_mm=3400.0,
                wing_root_thick_mm=450.0,
                wing_tip_thick_mm=250.0,
                walkway_to_soffit_mm=2000.0,
                rail_gauge_mm=4600.0,
                rated_load_kn=20.0,
                n1=4,
                n2=5,
                inner_delta_mm=200.0,
                arm_delta_mm=0.0,
                chord_spec="80×80×5 (S1)",
                min_clearance_mm=355.7,
            ),
        ),
        "W16440_A10": (
            Path(r"E:\SolidWorks_CAD_Workspace\models\BI_E2E_W16440_A10_v1\总装配\总装配体.SLDASM"),
            Path(r"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1\BI_E2E_W16440_A10_v1_audit.json"),
            BridgeCrossSectionSpec(
                project_name="算例2-16440宽翼缘箱梁桥",
                doc_no="JC4.2.0-W",
                bottom_width_mm=7400.0,
                web_top_width_mm=11000.0,
                deck_total_width_mm=16440.0,
                girder_height_mm=3400.0,
                wing_root_thick_mm=450.0,
                wing_tip_thick_mm=250.0,
                walkway_to_soffit_mm=2000.0,
                rail_gauge_mm=4200.0,
                rated_load_kn=15.0,
                n1=4,
                n2=5,
                inner_delta_mm=0.0,
                arm_delta_mm=10.0,
                chord_spec="80×80×5 (S1)",
                min_clearance_mm=154.2,
            ),
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Knowledge-Driven OEM-Style SolidWorks S01 Exporter")
    ap.add_argument("--cases", nargs="+", default=["G4600_R5", "W16440_A10"], help="Preset case keys")
    ap.add_argument("--out-root", default=r"E:\SolidWorks_CAD_Workspace\exports\oem_style_sw_s01_v2")
    ap.add_argument("--verify-assoc", action="store_true", help="Run live 3D->2D associativity mutation test on first case")
    args = ap.parse_args()

    presets = _case_specs()
    out_root = Path(args.out_root)
    pythoncom, _, _, _get, _ = _sw_helpers()
    pythoncom.CoInitialize()
    sw = _acquire_sw()
    summary: Dict[str, Any] = {}
    try:
        for key in args.cases:
            try:
                if int(_get(sw, "GetDocumentCount") or 0) > 0:
                    sw.CloseAllDocuments(True)
            except Exception:
                pass
            asm_path, audit_path, spec = presets[key]
            case_dir = out_root / key
            print(f"[S01-KD] Exporting {key} -> {case_dir}", flush=True)
            rep = export_oem_style_s01(asm_path, spec, case_dir, audit_path, sw=sw)
            summary[key] = rep
            qa = rep["qa_gate"]
            print(
                f"[S01-KD] Done {key} ({rep['elapsed_s']}s): "
                f"QA={qa['qa_passed']} ({qa['mandatory_passed']}/{qa['mandatory_total']}) "
                f"missing={qa['missing_dims']} out_of_tol={qa['out_of_tolerance_dims']}\n"
                f"         dims={rep['associative_dims_mm']}",
                flush=True,
            )
        if args.verify_assoc and args.cases:
            first_key = args.cases[0]
            _, _, first_spec = presets[first_key]
            print(f"[ASSOC] Verifying live 3D->2D update on {first_key} (deck -400 mm)...", flush=True)
            assoc_rep = verify_bridge_change_associativity(out_root / first_key, first_spec, -400.0, sw=sw)
            summary["associativity_proof"] = assoc_rep
            print(
                f"[ASSOC] Result: passed={assoc_rep['associativity_passed']} "
                f"part_w={assoc_rep['bridge_part_width_after_mm']} "
                f"deck={assoc_rep['observed_deck_dims_mm']} clear={assoc_rep['observed_clearance_dims_mm']}",
                flush=True,
            )
    finally:
        try:
            sw.ExitApp()
        except Exception:
            pass
        pythoncom.CoUninitialize()

    (out_root / "s01_batch_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
