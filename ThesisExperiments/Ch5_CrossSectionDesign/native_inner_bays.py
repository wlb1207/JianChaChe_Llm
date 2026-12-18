"""Continuous midspan adapter for the Ch5 isolated SW2018 build.

Based on the workstation continuous_midspan.apply_continuous_midspan
(sha256 b50b6f5ff65416d31a4217660249b4d18b62aabc00cc0b2814b1ab1acf0d1af6).
Keep the external CAD library read-only. Use its measured native helpers and
support any nonzero in-domain correction, including the 0.25 mm half-step.
"""
import json
import math
from pathlib import Path
import shutil

import generate_car as g
from continuous_midspan import (
    _capture_assembly, _instance_sort_key, _norm, _open_part_rw,
    _part_vertex_bounds_mm, _rebuild_assembly_from_placements, _save_doc,
    _signed, LONG_PART_BASENAMES, PORTAL_LUG_PREFIXES, map_s, rotate_plan_diagonal_matrix,
)
from fixed_span import inner_bay_bounds, MAX_INNER_DELTA_MM


def top_layout(top_roots, top_leaves, delta):
    if len(top_roots) != 7:
        raise RuntimeError(f"Expected 7 active root subassemblies in TopAsm, got {len(top_roots)}")
    p35_top = [r for r in top_leaves if r["name"].startswith("桁架1") and "/35-花" in r["name"]]
    if len(p35_top) != 1:
        raise RuntimeError(f"Expected 1 P35 plate in TopAsm, got {len(p35_top)}")
    s0_top = 0.5 * (p35_top[0]["bounds_mm"][2] + p35_top[0]["bounds_mm"][5])

    top_placements = []
    for sub in sorted(top_roots, key=lambda r: _instance_sort_key(r["name"], r["path"])):
        m = list(sub["matrix"])
        if sub["name"].startswith("桁架1"):
            shift_mm = 0.0
        else:
            desc = [r for r in top_leaves if r["name"].startswith(sub["name"] + "/")]
            if not desc:
                raise RuntimeError(f"No solid descendants under root subassembly {sub['name']}")
            zc = sum(0.5 * (r["bounds_mm"][2] + r["bounds_mm"][5]) for r in desc) / len(desc)
            if abs(zc - s0_top) < 500.0:
                raise RuntimeError(f"Ambiguous side for {sub['name']} (zc={zc:.1f}, s0={s0_top:.1f})")
            shift_mm = _signed(delta, zc - s0_top)
            m[11] += shift_mm / 1000.0
        top_placements.append({
            "source_name": sub["name"], "path": sub["path"], "matrix": m, "shift_z_mm": shift_mm,
        })
    return top_placements


def inner_parts(t1_leaves, n1):
    inner_lo, inner_hi = inner_bay_bounds(n1)
    p35_t1 = [r for r in t1_leaves if Path(r["path"]).name.startswith("35-花")]
    if len(p35_t1) != 1:
        raise RuntimeError(f"Expected 1 P35 plate in Truss 1, got {len(p35_t1)}")
    z0_t1 = 0.5 * (p35_t1[0]["bounds_mm"][2] + p35_t1[0]["bounds_mm"][5])

    inner_7, inner_21 = [], []
    for r in t1_leaves:
        bname = Path(r["path"]).name
        zc = 0.5 * (r["bounds_mm"][2] + r["bounds_mm"][5])
        s = abs(zc - z0_t1)
        if inner_lo + 1.0 < s < inner_hi - 1.0:
            if bname.startswith("7-方管"):
                inner_7.append(r)
            elif bname.startswith("21-方管"):
                inner_21.append(r)
    if len(inner_7) != 4 or len(inner_21) != 2:
        raise RuntimeError(f"Expected 4 inner 7-diagonals and 2 inner 21-diagonals, got {len(inner_7)}, {len(inner_21)}")
    return z0_t1, inner_7, inner_21


def adjust_long_part(pdoc, rel, dims, delta):
    edits = []
    for dname, mult in dims:
        d = pdoc.Parameter(dname)
        if d is None or g._get(d, "DrivenState") == 1:
            raise RuntimeError(f"Cannot edit {rel} {dname}")
        old_m = float(g._get(d, "SystemValue"))
        new_m = old_m + (2.0 * delta * mult) / 1000.0
        if d.SetSystemValue3(new_m, 1, None) != 0:
            raise RuntimeError(f"Dimension rejected: {rel} {dname} -> {new_m}")
        edits.append([dname, round(old_m * 1000.0, 4), round(new_m * 1000.0, 4)])
        if abs(float(g._get(d, "SystemValue")) - new_m) > 1e-9:
            raise RuntimeError("Long part dimension did not propagate")
    if not pdoc.ForceRebuild3(False):
        raise RuntimeError(f"Long part rebuild failed: {rel}")
    aud = g.real_audit(pdoc, f"ContLong:{Path(rel).name}")
    if aud["red_errors"] or aud["yellow_warnings"]:
        raise RuntimeError(f"Long part audit failed ({rel}): {aud}")
    bb = _part_vertex_bounds_mm(pdoc)
    return dict(part=Path(rel).name, edits_mm=edits, after_bounds_mm=bb)


def adjust_side_diagonal(pdoc, dst_7, scale, web_t):
    sk = g._get(pdoc.FeatureByName("草图6"), "GetSpecificFeature2")
    seg = g._get(sk, "GetSketchSegments")[0]
    end = g._get(seg, "GetEndPoint2")
    old_pt = [float(g._get(end, k)) for k in ("X", "Y", "Z")]
    target_pt = [old_pt[0] * scale, old_pt[1], old_pt[2]]
    angle_rad = math.atan2(abs(target_pt[1]), abs(target_pt[0]))
    if pdoc.Parameter("D1@草图6").SetSystemValue3(angle_rad, 1, None) != 0:
        raise RuntimeError("Failed setting D1@草图6 on 7-central-bay")
    pdoc.ClearSelection2(True)
    pdoc.FeatureByName("草图6").Select2(False, 0)
    g._get(pdoc, "EditSketch")
    sk = g._get(pdoc.FeatureByName("草图6"), "GetSpecificFeature2")
    end = g._get(g._get(sk, "GetSketchSegments")[0], "GetEndPoint2")
    end.SetCoords(*target_pt)
    pdoc.SketchManager.InsertSketch(True)
    if not pdoc.ForceRebuild3(False):
        raise RuntimeError("7-central-bay rebuild failed")
    sk = g._get(pdoc.FeatureByName("草图6"), "GetSpecificFeature2")
    end = g._get(g._get(sk, "GetSketchSegments")[0], "GetEndPoint2")
    actual_pt = [float(g._get(end, k)) for k in ("X", "Y", "Z")]
    if max(abs(a - b) for a, b in zip(actual_pt, target_pt)) > 1e-6:
        raise RuntimeError(f"7-central-bay endpoint mismatch: {actual_pt} vs {target_pt}")
    aud = g.real_audit(pdoc, "ContDiag7")
    if aud["red_errors"] or aud["yellow_warnings"]:
        raise RuntimeError(f"7-central-bay audit failed: {aud}")
    bb7 = _part_vertex_bounds_mm(pdoc)
    wall_nom = float(web_t) if web_t is not None else 5.0
    solid_sec7 = g.measure_tube_walls(pdoc, 50.0, wall_nom)
    oblique_sin = math.sin(angle_rad)
    exp_axes = sorted([(50.0, wall_nom), (50.0 * oblique_sin, wall_nom * oblique_sin)])
    obs_axes = sorted(solid_sec7["axes"], key=lambda x: x["outer_mm"])
    if len(obs_axes) != 2 or any(
        abs(ax["outer_mm"] - eo) > 0.05 or any(abs(w - ew) > 0.05 for w in ax["walls_mm"])
        for ax, (eo, ew) in zip(obs_axes, exp_axes)
    ):
        raise RuntimeError(f"7-central-bay B-Rep wall check failed: {obs_axes} vs {exp_axes}")
    return {
        "part": dst_7.name, "scale": scale, "angle_deg": round(math.degrees(angle_rad), 6),
        "oblique_factor": round(oblique_sin, 6), "solid_section": solid_sec7,
        "target_pt_m": target_pt, "actual_pt_m": actual_pt, "after_bounds_mm": bb7,
    }


def adjust_plan_diagonal(pdoc, dst_21, seed_m, scale):
    plan_factor = _norm([seed_m[6], seed_m[7], seed_m[8] * scale])
    # Exact constant clear-span length: (L - d)*cos(theta_new) = (1535 - 31)*cos(theta_0) = 1278.25 mm.
    # Prevents negative-delta miter corners from piercing 34-方管-4 while keeping positive-delta tight.
    miter_m = 0.031 * scale
    len_21_m = 1.504 * plan_factor + miter_m
    edits_21 = []
    for dname, val_m in (
        ("D1@拉伸-薄壁1", len_21_m),
        ("D1@草图2", miter_m),
        ("D2@草图2", miter_m),
    ):
        d = pdoc.Parameter(dname)
        if d is None or d.SetSystemValue3(val_m, 1, None) != 0:
            raise RuntimeError(f"Failed setting {dname} on 21-central-bay")
        if abs(float(g._get(d, "SystemValue")) - val_m) > 1e-9:
            raise RuntimeError("Plan diagonal dimension did not propagate")
        edits_21.append([dname, round(val_m * 1000.0, 4)])
    if not pdoc.ForceRebuild3(False):
        raise RuntimeError("21-central-bay rebuild failed")
    aud = g.real_audit(pdoc, "ContDiag21")
    if aud["red_errors"] or aud["yellow_warnings"]:
        raise RuntimeError(f"21-central-bay audit failed: {aud}")
    bb21 = _part_vertex_bounds_mm(pdoc)
    return {
        "part": dst_21.name, "scale": scale, "length_factor": plan_factor,
        "edits_mm": edits_21, "after_bounds_mm": bb21,
    }


def truss_layout(root, n1, delta, t1_leaves, after_bounds):
    z0_t1, inner_7, inner_21 = inner_parts(t1_leaves, n1)
    scale = (1050. + delta) / 1050.
    dst_7 = root / "桁架1" / "7-central-bay.SLDPRT"
    dst_21 = root / "桁架1" / "21-central-bay.SLDPRT"
    inner_7_names = {r["name"] for r in inner_7}
    inner_21_names = {r["name"] for r in inner_21}
    t1_placements = []
    for r in sorted(t1_leaves, key=lambda x: _instance_sort_key(x["name"], x["path"])):
        m = r["matrix"]
        R = [m[0:3], m[3:6], m[6:9]]
        t_mm = [m[9] * 1000.0, m[10] * 1000.0, m[11] * 1000.0]
        bb_w = r["bounds_mm"]
        center = [0.5 * (bb_w[k] + bb_w[k + 3]) for k in range(3)]
        old_local = [sum((center[j] - t_mm[j]) * R[i][j] for j in range(3)) for i in range(3)]

        new_R = R
        new_local = old_local
        target_center = list(center)
        new_path = r["path"]
        bname = Path(r["path"]).name
        role = "rigid_or_mapped"

        if bname in LONG_PART_BASENAMES:
            bb = after_bounds[bname]
            new_local = [0.5 * (bb[k] + bb[k + 3]) for k in range(3)]
            role = "midspan_long_part"
        elif r["name"] in inner_7_names:
            new_path = str(dst_7)
            bb = after_bounds[dst_7.name]
            new_local = [0.5 * (bb[k] + bb[k + 3]) for k in range(3)]
            target_center[2] = z0_t1 + map_s(center[2] - z0_t1, delta, n1)
            role = "inner_side_diagonal"
        elif r["name"] in inner_21_names:
            new_path = str(dst_21)
            new_R = rotate_plan_diagonal_matrix(m[:9], scale)
            bb = after_bounds[dst_21.name]
            new_local = [0.5 * (bb[k] + bb[k + 3]) for k in range(3)]
            target_center[2] = z0_t1 + map_s(center[2] - z0_t1, delta, n1)
            role = "inner_plan_diagonal"
        elif bname.startswith(PORTAL_LUG_PREFIXES):
            # Portal bracket lugs sit 325 mm inward of the portal pin; rigidly follow portal even at N1=3.
            target_center[2] = center[2] + _signed(delta, center[2] - z0_t1)
            role = "portal_bracket_lug"
        else:
            target_center[2] = z0_t1 + map_s(center[2] - z0_t1, delta, n1)

        new_t = [
            (target_center[j] - sum(new_local[i] * new_R[i][j] for i in range(3))) / 1000.0
            for j in range(3)
        ]
        new_m = [*new_R[0], *new_R[1], *new_R[2], *new_t, 1.0, 0.0, 0.0, 0.0]
        t1_placements.append({
            "source_name": r["name"], "path": new_path, "matrix": new_m, "role": role,
        })
    return t1_placements


def _save_float(sw, doc, directory, label):
    """Opt-in editing copy. Release positions only after native insertion passed."""
    from native_gauge_audit import _float
    from native_feature_audit import feature_audit
    freedom = _float(sw,g,doc)
    audit = feature_audit(sw,doc,directory,"save_floating_"+label)
    if audit["red_errors"] or audit["yellow_warnings"] or not audit["features_checked"]:
        raise RuntimeError(("Cannot save floating assembly",label,audit))
    _save_doc(doc)
    return dict(audit,freedom=freedom)


def apply_continuous_midspan(sw, adoc, dst_root: str, n1: int, inner_delta_mm: float, web_t=None,
                             *, save_floating=False):
    """Apply continuous inner-bay compensation (+2*delta total gauge) to an isolated variant."""
    delta = float(inner_delta_mm)
    if delta == 0:
        return adoc, None
    if not (0 < abs(delta) <= MAX_INNER_DELTA_MM):
        raise ValueError(f"Unsupported inner_delta_mm={delta} (must satisfy 0 < |delta| <= 262.5)")
    inner_lo, inner_hi = inner_bay_bounds(n1)
    scale = (1050.0 + delta) / 1050.0
    root = Path(dst_root).resolve()
    if root.parent != Path(g.MODELS_ROOT).resolve() or root == Path(g.SRC_BASELINE).resolve():
        raise RuntimeError(f"Unsafe target root for continuous midspan: {root}")
    work_dir = root / "placement_evidence" / "continuous_midspan"
    work_dir.mkdir(parents=True, exist_ok=False)
    print(f"  [CONTINUOUS] N1={n1}, inner_delta={delta:+.3f} mm (scale={scale:.6f}, inner=({inner_lo},{inner_hi}))", flush=True)

    # 1. Capture top-assembly 7 root subassemblies and compute solid Z-centers.
    top_roots, top_leaves = _capture_assembly(sw, adoc, work_dir, "top_before")
    top_placements = top_layout(top_roots, top_leaves, delta)
    sw.CloseAllDocuments(True)

    # 2. Capture active Truss 1 parts in Truss 1's native coordinate frame.
    t1_path = root / "桁架1" / "桁架1-2分之1.SLDASM"
    err, warn = g.int_ref(), g.int_ref()
    t1_doc = sw.OpenDoc6(str(t1_path), 2, 65, "", err, warn)
    if t1_doc is None or err.value or Path(g._get(t1_doc, "GetPathName")).resolve() != t1_path:
        raise RuntimeError(f"Cannot open isolated Truss 1 assembly: {t1_path}")
    g.fully_resolve(t1_doc)
    t1_roots, t1_leaves = _capture_assembly(sw, t1_doc, work_dir, "truss1_before")
    sw.CloseAllDocuments(True)

    _, inner_7, inner_21 = inner_parts(t1_leaves, n1)
    # 3. Update the 7 long Truss 1 parts by +2*delta and create the 2 inner-bay diagonal parts.
    after_bounds = {}
    part_records = []
    for rel, dims in g.TRUSS1_PARTS:
        fp = (root / rel).resolve()
        pdoc = _open_part_rw(sw, fp)
        try:
            record = adjust_long_part(pdoc, rel, dims, delta)
            _save_doc(pdoc)
            after_bounds[fp.name] = record["after_bounds_mm"]
            part_records.append(record)
        finally:
            sw.CloseDoc(str(g._get(pdoc, "GetTitle")))

    # Derived 7-central-bay.SLDPRT (inherits web_t upgrades from local 7-方管!)
    src_7 = root / "桁架1" / "7-方管50×50×5×1748.SLDPRT"
    dst_7 = root / "桁架1" / "7-central-bay.SLDPRT"
    shutil.copy2(src_7, dst_7)
    pdoc = _open_part_rw(sw, dst_7)
    try:
        record = adjust_side_diagonal(pdoc, dst_7, scale, web_t)
        _save_doc(pdoc)
        after_bounds[dst_7.name] = record["after_bounds_mm"]
        part_records.append(record)
    finally:
        sw.CloseDoc(str(g._get(pdoc, "GetTitle")))

    # Derived 21-central-bay.SLDPRT (inherits web_t upgrades from local 21-方管!)
    src_21 = root / "桁架1" / "21-方管50×50×5×1535.SLDPRT"
    dst_21 = root / "桁架1" / "21-central-bay.SLDPRT"
    shutil.copy2(src_21, dst_21)
    seed_m = inner_21[0]["matrix"]
    pdoc = _open_part_rw(sw, dst_21)
    try:
        record = adjust_plan_diagonal(pdoc, dst_21, seed_m, scale)
        _save_doc(pdoc)
        after_bounds[dst_21.name] = record["after_bounds_mm"]
        part_records.append(record)
    finally:
        sw.CloseDoc(str(g._get(pdoc, "GetTitle")))

    # 4. Compute exact transformed placements for every active part inside Truss 1.
    t1_placements = truss_layout(root,n1,delta,t1_leaves,after_bounds)

    # 5. Rebuild Truss 1 in-place with coordinate-controlled fixed placements.
    t1_doc = sw.OpenDoc6(str(t1_path), 2, 65, "", err, warn)
    if t1_doc is None or err.value:
        raise RuntimeError(f"Cannot reopen Truss 1 for rebuild: {t1_path}")
    g.fully_resolve(t1_doc)
    t1_aud, _ = _rebuild_assembly_from_placements(sw, t1_doc, root, work_dir, "truss1", t1_placements)
    if save_floating:
        t1_aud = _save_float(sw,t1_doc,work_dir,"truss1")
    sw.CloseAllDocuments(True)

    # 6. Rebuild TopAsm with its exact 7 root subassemblies shifted by +/-delta.
    top_path = root / "总装配" / "总装配体.SLDASM"
    adoc = sw.OpenDoc6(str(top_path), 2, 65, "", err, warn)
    if adoc is None or err.value:
        raise RuntimeError(f"Cannot reopen TopAsm for rebuild: {top_path}")
    g.fully_resolve(adoc)
    top_aud, _ = _rebuild_assembly_from_placements(sw, adoc, root, work_dir, "top", top_placements)
    if save_floating:
        top_aud = _save_float(sw,adoc,work_dir,"top")

    summary = {
        "n1": n1, "inner_delta_mm": delta, "inner_scale": scale,
        "saved_floating": save_floating,
        "inner_bounds_mm": [inner_lo, inner_hi],
        "truss1_components": len(t1_placements), "top_subassemblies": len(top_placements),
        "inner_7_swapped": len(inner_7), "inner_21_swapped": len(inner_21),
        "edited_parts": part_records,
        "truss1_audit": t1_aud, "top_audit": top_aud,
    }
    (work_dir / "continuous_midspan_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"  [CONTINUOUS] Rebuilt Truss1 ({len(t1_placements)} parts) + TopAsm (7 subasms) | RED=0 YEL=0", flush=True)
    return adoc, summary
