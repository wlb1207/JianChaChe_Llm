"""Deterministic ``Level3Graph`` -> SOLIDWORKS 2018 general-assembly IR compiler.

Consumes a validated ``Level3Graph`` (or legacy ``StructuralGraph``) and its
fabricated shop parts, enforces strict geometry/topology/interface/storage
preflight gates, deduplicates ``.SLDPRT`` templates with semantic dimension
names, computes rigid world SE(3) transforms for all ``.SLDASM`` instances, and
synthesizes a connected geometric mate graph rooted on the portal datum.
"""

from __future__ import annotations

from collections import deque
import math
from pathlib import Path
import re
from typing import Any

import numpy as np

from ..ansys_compiler import seal
from ..m1_physics.graph_dsl import Level3Graph, StructuralGraph, fabricate, grammar, stock_record
from ..m1_physics.reconstruct import ZONE_NAMES, validate_level3
from .schema import (
    DEFAULT_WORKSPACE_ROOT,
    SW_VERSION_TARGET,
    UNITS_MMGS,
    SwAssemblyManifest,
    SwComponentInstance,
    SwMateSpec,
    SwPartSpec,
    canonical_json,
    canonical_sha256,
    require_non_c_drive_path,
)


class PreflightError(ValueError):
    """Raised when a graph or part list fails CAD compilation preflight gates."""


_SLUG_RE = re.compile(r"[^A-Za-z0-9]+")
_HOLLOW_SEC_RE = re.compile(
    r"^(RHS|BOX|I)\s+([0-9.]+)x([0-9.]+)x([0-9.]+)", re.IGNORECASE
)
_FLAT_SEC_RE = re.compile(r"^(?:flat|FB)\s*([0-9.]+)x([0-9.]+)", re.IGNORECASE)
_PL_THK_RE = re.compile(r"^PL\s*([0-9.]+)\b", re.IGNORECASE)

_PORTAL_ANCHOR_KINDS = (
    "compact header",
    "H160 header",
    "H200 header",
    "portal leg",
)


def _slug(text: str, max_len: int = 24) -> str:
    cleaned = _SLUG_RE.sub("_", str(text).strip()).strip("_").lower()
    return (cleaned or "part")[:max_len]


def _round3(vec: np.ndarray) -> tuple[float, float, float]:
    return (
        round(float(vec[0]), 6),
        round(float(vec[1]), 6),
        round(float(vec[2]), 6),
    )


def _round_mat4(u: np.ndarray, v: np.ndarray, n: np.ndarray, origin: np.ndarray) -> tuple[tuple[float, float, float, float], ...]:
    # Right-handed rotation columns [u, v, n] with translation origin (mm).
    mat = np.eye(4, dtype=float)
    mat[:3, 0] = u
    mat[:3, 1] = v
    mat[:3, 2] = n
    mat[:3, 3] = origin
    return tuple(tuple(round(float(x), 8) for x in row) for row in mat)


def _orthonormal_frame(axis: np.ndarray, hint: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n = np.asarray(axis, dtype=float)
    norm_n = float(np.linalg.norm(n))
    if not math.isfinite(norm_n) or norm_n <= 1e-9:
        raise PreflightError("Zero-length direction vector cannot define a CAD frame")
    n = n / norm_n
    if hint is not None:
        h = np.asarray(hint, dtype=float)
        u = h - float(np.dot(h, n)) * n
        norm_u = float(np.linalg.norm(u))
    else:
        u = np.zeros(3, dtype=float)
        norm_u = 0.0
    if not math.isfinite(norm_u) or norm_u <= 1e-8:
        cand = np.array([0.0, 1.0, 0.0]) if abs(n[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
        u = cand - float(np.dot(cand, n)) * n
        u = u / float(np.linalg.norm(u))
    else:
        u = u / norm_u
    v = np.cross(n, u)
    v = v / float(np.linalg.norm(v))
    # Guarantee det([u, v, n]) == +1
    if float(np.linalg.det(np.column_stack((u, v, n)))) < 0.0:
        v = -v
    return u, v, n


def _part_bounds(part: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    shape = part.get("shape")
    if not isinstance(shape, (list, tuple)) or len(shape) < 3:
        raise PreflightError(f"Malformed shape on part {part.get('id')!r}")
    typ, a_raw, d_raw, *extra = shape
    a = np.asarray(a_raw, dtype=float)
    d = np.asarray(d_raw, dtype=float)
    if not (np.isfinite(a).all() and np.isfinite(d).all()):
        raise PreflightError(f"Non-finite coordinates on part {part.get('id')!r}")
    if typ == "block":
        lo = np.minimum(a, a + d)
        hi = np.maximum(a, a + d)
        return lo, hi
    if typ == "pipe":
        r_out = float(extra[0])
        norm_d = float(np.linalg.norm(d))
        if norm_d <= 1e-9:
            raise PreflightError(f"Zero-length pipe on part {part.get('id')!r}")
        scale_y = norm_d / max(abs(float(d[0])), 1e-9)
        r = r_out * np.array([0.0, scale_y, 1.0], dtype=float)
        return np.minimum(a, a + d) - r, np.maximum(a, a + d) + r
    if typ == "round":
        r_out = float(extra[0])
        norm_d = float(np.linalg.norm(d))
        if norm_d <= 1e-9:
            raise PreflightError(f"Zero-length round bar on part {part.get('id')!r}")
        axis = d / norm_d
        r = r_out * np.sqrt(np.maximum(0.0, 1.0 - axis * axis))
        return np.minimum(a, a + d) - r, np.maximum(a, a + d) + r
    if typ == "prism":
        nodes = np.vstack((a, a + d))
        return nodes.min(axis=0), nodes.max(axis=0)
    raise PreflightError(f"Unsupported shape primitive {typ!r} on part {part.get('id')!r}")


def _prism_volume(outer: np.ndarray, d: np.ndarray, inners: list[Any]) -> float:
    origin = outer.mean(axis=0)

    def _loop_vol(pts: np.ndarray) -> float:
        rel = pts - origin
        return abs(float(np.cross(rel, np.roll(rel, 1, axis=0)).sum(axis=0) @ d)) / 2.0

    vol = _loop_vol(outer)
    for loop in inners:
        vol -= _loop_vol(np.asarray(loop, dtype=float))
    return float(vol)


def _resolve_density_kg_m3(part: dict[str, Any], registry: dict[str, Any]) -> float:
    """Convert ``rho_t_mm3`` (tonne/mm^3) into ``kg/m^3`` (1 tonne/mm^3 = 1e12 kg/m^3)."""
    rho_t = part.get("rho_t_mm3")
    if rho_t is not None and math.isfinite(float(rho_t)) and float(rho_t) > 0.0:
        return float(rho_t) * 1.0e12
    mat = str(part.get("material", "")).strip()
    if mat in registry:
        return float(registry[mat].rho_t_mm3) * 1.0e12
    raise PreflightError(f"Unknown material/density for part {part.get('id')!r} (material={mat!r})")


def _extract_part_geometry(part: dict[str, Any], registry: dict[str, Any]) -> dict[str, Any]:
    """Validate and extract local/world CAD geometry + semantic dims for one shop part."""
    part_id = str(part.get("id", "")).strip()
    if not part_id:
        raise PreflightError("Part missing non-empty 'id'")
    kind = str(part.get("kind", "")).strip() or "member"
    group = str(part.get("group", "")).strip() or "00_Unknown"
    zone = str(part.get("zone") or part.get("structural_zone") or "general").strip()
    material = str(part.get("material", "")).strip()
    section_callout = str(part.get("section", "")).strip()
    joint_callout = str(part.get("shop_callout") or part.get("joint") or "weld").strip()
    bore_count = len(part.get("vertical_bores") or ())
    angle_a = float(part.get("angle_a_deg", 0.0) or 0.0)
    angle_b = float(part.get("angle_b_deg", 0.0) or 0.0)

    lo, hi = _part_bounds(part)
    density_kg_m3 = _resolve_density_kg_m3(part, registry)

    shape = part["shape"]
    typ, a_raw, d_raw, *extra = shape
    a = np.asarray(a_raw, dtype=float)
    d = np.asarray(d_raw, dtype=float)

    declared_len = float(part.get("length_mm", 0.0) or 0.0)
    if not math.isfinite(declared_len) or declared_len <= 1e-6:
        raise PreflightError(f"Zero-length or non-positive length_mm on part {part_id} ({kind})")

    if typ == "block":
        if a.shape != (3,) or d.shape != (3,):
            raise PreflightError(f"Invalid block vectors on part {part_id}")
        if float(np.min(d)) <= 1e-6:
            raise PreflightError(f"Zero-thickness or degenerate block on part {part_id} ({kind}): size={d.tolist()}")
        # Sort axes so PlateLength >= PlateWidth >= PlateThickness; center-origin local frame.
        order = np.argsort(-d)
        plate_len, plate_wid, plate_thk = float(d[order[0]]), float(d[order[1]]), float(d[order[2]])
        basis = np.eye(3, dtype=float)
        u = basis[order[0]].copy()
        v = basis[order[1]].copy()
        n = np.cross(u, v)
        world_origin = a + d / 2.0
        vol_mm3 = float(np.prod(d))
        section_profile = "PLATE"
        length_mm = plate_len
        sec_h = plate_wid
        sec_w = plate_len
        wall_t = plate_thk
        sem_dims: list[tuple[str, float, str]] = [
            ("PlateLength@PlateSketch", round(plate_len, 4), "mm"),
            ("PlateWidth@PlateSketch", round(plate_wid, 4), "mm"),
            ("PlateThickness@ExtrudePlate", round(plate_thk, 4), "mm"),
        ]
        if bore_count > 0:
            sem_dims.append(("BoreCount@BoltPattern", float(bore_count), "count"))
        local_shape_sig: tuple[Any, ...] = ("block", round(plate_len, 3), round(plate_wid, 3), round(plate_thk, 3))
        local_axis = (1.0, 0.0, 0.0)
        world_axis = u

    elif typ in ("round", "pipe"):
        if a.shape != (3,) or d.shape != (3,) or len(extra) < 2:
            raise PreflightError(f"Invalid {typ} geometry on part {part_id}")
        length_mm = float(np.linalg.norm(d))
        r_out = float(extra[0])
        r_in = float(extra[1])
        if length_mm <= 1e-6 or r_out <= 1e-6 or r_in < 0.0 or r_in >= r_out - 1e-9:
            raise PreflightError(
                f"Zero-length or invalid radius on {typ} part {part_id} ({kind}): L={length_mm}, r_out={r_out}, r_in={r_in}"
            )
        u, v, n = _orthonormal_frame(d)
        world_origin = a
        vol_mm3 = float(math.pi * length_mm * (r_out * r_out - r_in * r_in))
        section_profile = "ROUND"
        od = 2.0 * r_out
        id_ = 2.0 * r_in
        sec_h = od
        sec_w = od
        wall_t = r_out - r_in
        sem_dims = [("OuterDiameter@ProfileSketch", round(od, 4), "mm")]
        if r_in > 1e-6:
            sem_dims.append(("InnerDiameter@ProfileSketch", round(id_, 4), "mm"))
        sem_dims.append(("CylinderLength@ExtrudeCylinder", round(length_mm, 4), "mm"))
        local_shape_sig = (typ, round(od, 3), round(id_, 3), round(length_mm, 3))
        local_axis = (0.0, 0.0, 1.0)
        world_axis = n

    elif typ == "prism":
        if a.ndim != 2 or a.shape[0] < 3 or a.shape[1] != 3 or d.shape != (3,):
            raise PreflightError(f"Invalid prism geometry on part {part_id}")
        length_mm = float(np.linalg.norm(d))
        if length_mm <= 1e-6:
            raise PreflightError(f"Zero-length prism member on part {part_id} ({kind})")
        inners = list(extra[0]) if extra and extra[0] else []
        vol_mm3 = _prism_volume(a, d, inners)
        if not math.isfinite(vol_mm3) or vol_mm3 <= 1e-6:
            raise PreflightError(f"Zero-volume prism member on part {part_id} ({kind})")

        world_origin = a.mean(axis=0)
        # Pick edge direction perpendicular to sweep axis for stable local frame.
        hint = None
        for idx in range(len(a)):
            edge = a[(idx + 1) % len(a)] - a[idx]
            proj = edge - float(np.dot(edge, d / length_mm)) * (d / length_mm)
            if float(np.linalg.norm(proj)) > 1e-6:
                hint = proj
                break
        u, v, n = _orthonormal_frame(d, hint=hint)
        rel = a - world_origin
        pu = rel @ u
        pv = rel @ v
        pn = rel @ n
        ext_u = max(float(np.ptp(pu)), 1e-4)
        ext_v = max(float(np.ptp(pv)), 1e-4)

        m_hollow = _HOLLOW_SEC_RE.match(section_callout)
        m_flat = _FLAT_SEC_RE.match(section_callout)
        m_pl = _PL_THK_RE.match(section_callout)

        if m_hollow:
            prof_raw = m_hollow.group(1).upper()
            section_profile = "I_BEAM" if prof_raw == "I" else prof_raw
            sec_h = float(m_hollow.group(2))
            sec_w = float(m_hollow.group(3))
            wall_t = float(m_hollow.group(4))
            if section_profile in ("RHS", "BOX") and not (0.0 < 2.0 * wall_t < min(sec_h, sec_w) + 1e-6):
                raise PreflightError(f"Invalid hollow wall thickness on part {part_id}: {section_callout}")
            sem_dims = [
                ("SectionHeight@ProfileSketch", round(sec_h, 4), "mm"),
                ("SectionWidth@ProfileSketch", round(sec_w, 4), "mm"),
                ("WallThickness@ProfileSketch", round(wall_t, 4), "mm"),
                ("MemberLength@ExtrudeMember", round(length_mm, 4), "mm"),
            ]
        elif inners:
            section_profile = "BOX" if section_callout.upper().startswith("BOX") else "RHS"
            inner_arr = np.asarray(inners[0], dtype=float)
            irel = inner_arr - world_origin
            in_u = float(np.ptp(irel @ u))
            in_v = float(np.ptp(irel @ v))
            sec_h = max(ext_u, ext_v)
            sec_w = min(ext_u, ext_v)
            wall_t = max(min((ext_u - in_u) / 2.0, (ext_v - in_v) / 2.0), 0.5)
            sem_dims = [
                ("SectionHeight@ProfileSketch", round(sec_h, 4), "mm"),
                ("SectionWidth@ProfileSketch", round(sec_w, 4), "mm"),
                ("WallThickness@ProfileSketch", round(wall_t, 4), "mm"),
                ("MemberLength@ExtrudeMember", round(length_mm, 4), "mm"),
            ]
        elif m_flat:
            section_profile = "FLAT" if section_callout.lower().startswith("flat") else "PLATE"
            sec_h = float(m_flat.group(1))
            sec_w = float(m_flat.group(2))
            wall_t = min(sec_h, sec_w, length_mm)
            sem_dims = [
                ("ProfileHeight@ProfileSketch", round(sec_h, 4), "mm"),
                ("ProfileWidth@ProfileSketch", round(sec_w, 4), "mm"),
                ("MemberLength@ExtrudeMember", round(length_mm, 4), "mm"),
            ]
        else:
            section_profile = "CONTOUR_PLATE" if len(a) != 4 else "PLATE"
            sec_h = max(ext_u, ext_v)
            sec_w = min(ext_u, ext_v)
            wall_t = float(m_pl.group(1)) if m_pl else min(sec_h, sec_w, length_mm)
            sem_dims = [
                ("ContourHeight@PlateSketch", round(sec_h, 4), "mm"),
                ("ContourWidth@PlateSketch", round(sec_w, 4), "mm"),
                ("PlateThickness@ExtrudePlate", round(wall_t, 4), "mm"),
                ("ExtrudeDepth@ExtrudePlate", round(length_mm, 4), "mm"),
            ]

        if abs(angle_a) > 1e-4:
            sem_dims.append(("EndCutAngleA@MiterCut", round(abs(angle_a), 4), "deg"))
        if abs(angle_b) > 1e-4 and abs(angle_b - angle_a) > 1e-4:
            sem_dims.append(("EndCutAngleB@MiterCut", round(abs(angle_b), 4), "deg"))
        if bore_count > 0:
            sem_dims.append(("BoreCount@BoltPattern", float(bore_count), "count"))

        # Quantized local cross-section contour preserves distinct skew/miter/gusset shapes.
        contour_sig = tuple(
            (round(float(pu[k]), 2), round(float(pv[k]), 2), round(float(pn[k]), 2))
            for k in range(len(a))
        )
        local_shape_sig = (
            "prism",
            section_profile,
            section_callout,
            round(length_mm, 3),
            len(inners),
            contour_sig,
        )
        local_axis = (0.0, 0.0, 1.0)
        world_axis = n

    else:
        raise PreflightError(f"Unsupported shape type {typ!r} on part {part_id}")

    unit_mass_kg = float(vol_mm3 * density_kg_m3 * 1.0e-9)
    if not math.isfinite(unit_mass_kg) or unit_mass_kg <= 0.0:
        raise PreflightError(f"Non-positive mass computed for part {part_id}")

    dedup_key_payload = {
        "kind": kind,
        "group": group,
        "zone": zone,
        "section_profile": section_profile,
        "section_callout": section_callout,
        "material_grade": material,
        "density_kg_m3": round(density_kg_m3, 4),
        "bore_count": bore_count,
        "angle_a_deg": round(angle_a, 3),
        "angle_b_deg": round(angle_b, 3),
        "volume_mm3": round(vol_mm3, 2),
        "local_shape_sig": local_shape_sig,
    }
    dedup_hash = canonical_sha256(dedup_key_payload)
    part_key = f"PRT_{_slug(kind, 18)}_{section_profile.lower()}_{dedup_hash[:10]}"

    return {
        "part_id": part_id,
        "part_key": part_key,
        "dedup_hash": dedup_hash,
        "kind": kind,
        "group": group,
        "zone": zone,
        "section_profile": section_profile,
        "section_callout": section_callout,
        "material_grade": material,
        "density_kg_m3": round(density_kg_m3, 4),
        "length_mm": round(length_mm, 6),
        "section_height_mm": round(sec_h, 6),
        "section_width_mm": round(sec_w, 6),
        "wall_thickness_mm": round(wall_t, 6),
        "volume_mm3": round(vol_mm3, 4),
        "unit_mass_kg": round(unit_mass_kg, 6),
        "semantic_dimensions": tuple(sem_dims),
        "joint_callout": joint_callout,
        "bore_count": bore_count,
        "end_cut_angle_deg": round(max(abs(angle_a), abs(angle_b)), 4),
        "local_origin_mm": (0.0, 0.0, 0.0),
        "local_axis_direction": local_axis,
        "world_origin_mm": _round3(world_origin),
        "world_axis_direction": _round3(world_axis),
        "transform_4x4": _round_mat4(u, v, n, world_origin),
        "world_bounds_mm": (_round3(lo), _round3(hi)),
        "lo_np": lo,
        "hi_np": hi,
        "axis_np": world_axis,
    }


def _select_portal_datum_anchor(records: list[dict[str, Any]]) -> int:
    """Locate the deterministic portal datum component to ground via a Fix mate."""
    portal_candidates: list[tuple[int, float, str, int]] = []
    for idx, rec in enumerate(records):
        is_portal_group = rec["group"].startswith("03_")
        is_portal_zone = rec["zone"] == "portal"
        kind = rec["kind"]
        if kind in _PORTAL_ANCHOR_KINDS and (is_portal_group or is_portal_zone):
            prio = _PORTAL_ANCHOR_KINDS.index(kind)
            center_x = abs(float(rec["world_origin_mm"][0]))
            portal_candidates.append((prio, round(center_x, 3), rec["part_id"], idx))
    if not portal_candidates:
        raise PreflightError(
            "Missing portal datum anchor: no portal header or portal leg component found in group 03_Portal_and_Bogies"
        )
    portal_candidates.sort()
    return portal_candidates[0][3]


def _build_proximity_graph(records: list[dict[str, Any]], tol_mm: float) -> list[list[tuple[int, float]]]:
    """Exact X-sweep AABB proximity adjacency list (gap <= tol_mm) in O(N log N + E)."""
    n = len(records)
    lo = np.array([r["lo_np"] for r in records], dtype=float)
    hi = np.array([r["hi_np"] for r in records], dtype=float)

    order = np.argsort(lo[:, 0], kind="mergesort")
    sorted_lo_x = lo[order, 0]
    adj: list[list[tuple[int, float]]] = [[] for _ in range(n)]

    for pos_a in range(n):
        i = int(order[pos_a])
        hi_ix = hi[i, 0] + tol_mm
        end_pos = int(np.searchsorted(sorted_lo_x, hi_ix, side="right"))
        if end_pos <= pos_a + 1:
            continue
        cand = order[pos_a + 1 : end_pos]
        dx = np.maximum(0.0, lo[cand, 0] - hi[i, 0])
        dy = np.maximum(0.0, np.maximum(lo[i, 1] - hi[cand, 1], lo[cand, 1] - hi[i, 1]))
        dz = np.maximum(0.0, np.maximum(lo[i, 2] - hi[cand, 2], lo[cand, 2] - hi[i, 2]))
        dist = np.sqrt(dx * dx + dy * dy + dz * dz)
        hits = np.flatnonzero(dist <= tol_mm)
        for h_idx in hits:
            j = int(cand[h_idx])
            gap = float(dist[h_idx])
            adj[i].append((j, gap))
            adj[j].append((i, gap))

    # Deterministic neighbor ordering: prefer structural lower-group parents, then smaller gap, then ID.
    for i in range(n):
        adj[i].sort(key=lambda pair: (records[pair[0]]["group"][:2], round(pair[1], 4), records[pair[0]]["part_id"]))
    return adj


def _synthesize_mates(
    records: list[dict[str, Any]],
    anchor_idx: int,
    tol_mm: float,
) -> tuple[tuple[SwMateSpec, ...], dict[str, int]]:
    """Verify single connected component from portal datum and emit explicit SW mates."""
    n = len(records)
    adj = _build_proximity_graph(records, tol_mm)

    visited = [False] * n
    visited[anchor_idx] = True
    queue: deque[int] = deque([anchor_idx])
    tree_edges: list[tuple[int, int, float]] = []

    while queue:
        parent = queue.popleft()
        for child, gap in adj[parent]:
            if not visited[child]:
                visited[child] = True
                tree_edges.append((parent, child, gap))
                queue.append(child)

    if sum(visited) != n:
        unreached = [records[idx]["part_id"] for idx, ok in enumerate(visited) if not ok]
        raise PreflightError(
            f"Disconnected assembly topology: {len(unreached)} of {n} parts unreachable "
            f"from portal datum {records[anchor_idx]['part_id']} within {tol_mm:g} mm "
            f"(sample: {unreached[:5]})"
        )

    mates: list[SwMateSpec] = []
    counts: dict[str, int] = {"Fix": 0, "Coincident": 0, "Concentric": 0, "Distance": 0, "Parallel": 0}

    anchor_id = records[anchor_idx]["part_id"]
    mates.append(
        SwMateSpec(
            mate_id="M00001",
            mate_type="Fix",
            component_a=anchor_id,
            component_b=None,
            entity_a="AssemblyOrigin@PortalDatum",
            entity_b=f"PartOrigin@{anchor_id}",
            value_mm=0.0,
            alignment="Aligned",
            connection_note="portal_datum_ground",
        )
    )
    counts["Fix"] += 1

    parallel_added = 0
    for parent_idx, child_idx, gap in tree_edges:
        p_rec = records[parent_idx]
        c_rec = records[child_idx]
        p_id = p_rec["part_id"]
        c_id = c_rec["part_id"]
        cos_ang = abs(float(np.dot(p_rec["axis_np"], c_rec["axis_np"])))

        if (p_rec["section_profile"] == "ROUND" or c_rec["section_profile"] == "ROUND") and cos_ang >= 0.985:
            mate_type = "Concentric"
            entity_a = f"CylAxis@{p_id}"
            entity_b = f"CylAxis@{c_id}"
            val_mm = 0.0
            note = "g10_dielectric_sleeve" if "G10" in (p_rec["material_grade"], c_rec["material_grade"]) else "concentric_pin_or_fastener"
        elif gap <= 0.05:
            mate_type = "Coincident"
            entity_a = f"ContactFace@{p_id}"
            entity_b = f"ContactFace@{c_id}"
            val_mm = 0.0
            if "G10" in (p_rec["material_grade"], c_rec["material_grade"]):
                note = "g10_dielectric_isolation"
            elif c_rec["group"].startswith("08_") or p_rec["group"].startswith("08_"):
                note = "bolted_splice_flange"
            else:
                note = "weld_face_contact"
        else:
            mate_type = "Distance"
            entity_a = f"RefFace@{p_id}"
            entity_b = f"RefFace@{c_id}"
            val_mm = round(gap, 4)
            note = "controlled_clearance_gap"

        mates.append(
            SwMateSpec(
                mate_id=f"M{len(mates) + 1:05d}",
                mate_type=mate_type,
                component_a=p_id,
                component_b=c_id,
                entity_a=entity_a,
                entity_b=entity_b,
                value_mm=val_mm,
                alignment="Aligned",
                connection_note=note,
            )
        )
        counts[mate_type] += 1

        # Add explicit Parallel orientation mates for primary truss/portal parallel members.
        if (
            mate_type in ("Coincident", "Distance")
            and cos_ang >= 0.999
            and p_rec["group"][:2] in ("01", "03")
            and c_rec["group"][:2] in ("01", "03")
            and parallel_added < 64
        ):
            mates.append(
                SwMateSpec(
                    mate_id=f"M{len(mates) + 1:05d}",
                    mate_type="Parallel",
                    component_a=p_id,
                    component_b=c_id,
                    entity_a=f"MajorPlane@{p_id}",
                    entity_b=f"MajorPlane@{c_id}",
                    value_mm=0.0,
                    alignment="Aligned",
                    connection_note="primary_frame_parallel_alignment",
                )
            )
            counts["Parallel"] += 1
            parallel_added += 1

    return tuple(mates), counts


def _extract_topology_tags(
    spec: Level3Graph | StructuralGraph,
    l3_cfg: dict[str, Any],
    used_materials: set[str],
) -> dict[str, Any]:
    web_map = dict(l3_cfg.get("web_topology") or {z: "pratt" for z in ZONE_NAMES})
    web_canonical = {z: ("standard" if v == "pratt" else v) for z, v in web_map.items()}
    return {
        "framing_mode": "uniform" if not isinstance(spec, Level3Graph) else str(l3_cfg["framing_mode"]),
        "root_depth_delta_mm": float(l3_cfg.get("root_depth_delta_mm", 0.0)),
        "web_topology": web_map,
        "web_topology_canonical": web_canonical,
        "portal_stays": str(l3_cfg.get("portal_stays", "none")),
        "stay_section_mm": [float(x) for x in l3_cfg.get("stay_section", (80.0, 80.0, 6.0))],
        "sway_zones": sorted(str(z) for z in l3_cfg.get("sway_zones", ())),
        "bottom_zones": sorted(str(z) for z in l3_cfg.get("bottom_zones", ())),
        "material_zones": dict(spec.zones),
        "material_grades": sorted(used_materials),
        "has_g10_isolation": "G10" in used_materials,
        "interface_lock": bool(getattr(spec, "interface_lock", True)),
        "clash_clear_tower": bool(getattr(spec, "clash_clear_tower", False)),
    }


def _canonical_cut_list(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for p in sorted(parts, key=lambda item: str(item.get("id", ""))):
        rows.append(
            {
                "id": str(p.get("id", "")),
                "group": str(p.get("group", "")),
                "kind": str(p.get("kind", "")),
                "zone": str(p.get("zone") or p.get("structural_zone") or ""),
                "material": str(p.get("material", "")),
                "section": str(p.get("section", "")),
                "length_mm": round(float(p.get("length_mm", 0.0)), 6),
                "shape": p.get("shape"),
                "joint": str(p.get("joint", "")),
                "vertical_bores": p.get("vertical_bores") or [],
            }
        )
    return rows


def compile_level3_graph_to_sw_ir(
    spec: Level3Graph | StructuralGraph,
    layout: dict[str, Any] | None = None,
    parts: list[dict[str, Any]] | None = None,
    *,
    physics_sha256: str | None = None,
    workspace_root: str | Path = DEFAULT_WORKSPACE_ROOT,
    connectivity_tol_mm: float = 2.0,
    include_reference_parts: bool = False,
) -> SwAssemblyManifest:
    """Compile a validated ``Level3Graph`` into a deterministic SOLIDWORKS 2018 manifest."""
    ws_root = require_non_c_drive_path(workspace_root, label="workspace_root")

    if not isinstance(spec, StructuralGraph):
        raise PreflightError(f"Expected StructuralGraph or Level3Graph, got {type(spec).__name__}")

    # Enforce locked boarding interface gate before fabricating.
    if isinstance(spec, Level3Graph) and not bool(spec.interface_lock):
        raise PreflightError(
            f"Unlocked boarding interface rejected for {spec.name}: interface_lock must be True"
        )

    try:
        grammar(spec)
        l3_cfg = validate_level3(spec)
    except ValueError as exc:
        raise PreflightError(f"Graph grammar/Level-3 validation failed: {exc}") from exc

    stock = stock_record(spec)
    structural_graph_sha256 = seal(stock)

    if parts is None:
        fab_layout, fab_shop = fabricate(spec)
        _ = fab_layout if layout is None else layout
        raw_parts = list(fab_shop["parts"])
    else:
        raw_parts = list(parts)

    structural_parts = [
        p
        for p in raw_parts
        if include_reference_parts
        or (
            not str(p.get("group", "")).startswith(("10_", "11_"))
            and str(p.get("material", "")).lower() != "reference"
        )
    ]
    if not structural_parts:
        raise PreflightError("No structural fabrication parts available after filtering reference geometry")

    # Deterministic cut-list hash over structural parts.
    cut_list_sha256 = canonical_sha256(_canonical_cut_list(structural_parts))

    registry = spec.registry()
    records = [_extract_part_geometry(p, registry) for p in sorted(structural_parts, key=lambda x: str(x.get("id", "")))]

    # Reject duplicate part IDs.
    seen_ids: set[str] = set()
    for rec in records:
        if rec["part_id"] in seen_ids:
            raise PreflightError(f"Duplicate part ID in structural cut list: {rec['part_id']}")
        seen_ids.add(rec["part_id"])

    # Portal datum anchor & single-component connectivity preflight gate.
    anchor_idx = _select_portal_datum_anchor(records)
    anchor_id = records[anchor_idx]["part_id"]
    mates, mate_counts = _synthesize_mates(records, anchor_idx, tol_mm=float(connectivity_tol_mm))

    design_slug = f"{spec.name}_{structural_graph_sha256[:12]}"
    models_dir = require_non_c_drive_path(ws_root / "models" / design_slug, label="models_dir")
    exports_dir = require_non_c_drive_path(ws_root / "exports" / design_slug, label="exports_dir")
    assembly_file = str(models_dir / f"{spec.name}.SLDASM")
    step_export_file = str(exports_dir / f"{spec.name}.STEP")

    # Deduplicate .SLDPRT templates deterministically by part_key.
    grouped: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        grouped.setdefault(rec["part_key"], []).append(rec)

    part_specs: list[SwPartSpec] = []
    occ_counters: dict[str, int] = {}
    for part_key in sorted(grouped):
        group_recs = sorted(grouped[part_key], key=lambda r: r["part_id"])
        proto = group_recs[0]
        file_name = f"{part_key}.SLDPRT"
        part_path = str(models_dir / "parts" / file_name)
        part_specs.append(
            SwPartSpec(
                part_key=part_key,
                file_name=file_name,
                part_path=part_path,
                kind=proto["kind"],
                group=proto["group"],
                zone=proto["zone"],
                section_profile=proto["section_profile"],
                section_callout=proto["section_callout"],
                origin_mm=proto["local_origin_mm"],
                axis_direction=proto["local_axis_direction"],
                length_mm=proto["length_mm"],
                section_height_mm=proto["section_height_mm"],
                section_width_mm=proto["section_width_mm"],
                wall_thickness_mm=proto["wall_thickness_mm"],
                material_grade=proto["material_grade"],
                density_kg_m3=proto["density_kg_m3"],
                volume_mm3=proto["volume_mm3"],
                unit_mass_kg=proto["unit_mass_kg"],
                semantic_dimensions=proto["semantic_dimensions"],
                instance_count=len(group_recs),
                instance_ids=tuple(r["part_id"] for r in group_recs),
                joint_callout=proto["joint_callout"],
                bore_count=proto["bore_count"],
                end_cut_angle_deg=proto["end_cut_angle_deg"],
                part_sha256=proto["dedup_hash"],
                engineering_release=False,
            )
        )

    instances: list[SwComponentInstance] = []
    for rec in records:
        pk = rec["part_key"]
        occ_counters[pk] = occ_counters.get(pk, 0) + 1
        instances.append(
            SwComponentInstance(
                instance_id=rec["part_id"],
                component_name=f"{pk}-{occ_counters[pk]}",
                part_key=pk,
                kind=rec["kind"],
                group=rec["group"],
                zone=rec["zone"],
                material_grade=rec["material_grade"],
                world_origin_mm=rec["world_origin_mm"],
                world_axis_direction=rec["world_axis_direction"],
                transform_4x4=rec["transform_4x4"],
                world_bounds_mm=rec["world_bounds_mm"],
                grounded=(rec["part_id"] == anchor_id),
            )
        )

    expected_mass_kg = round(sum(rec["unit_mass_kg"] for rec in records), 6)
    all_lo = np.min(np.array([rec["lo_np"] for rec in records], dtype=float), axis=0)
    all_hi = np.max(np.array([rec["hi_np"] for rec in records], dtype=float), axis=0)
    expected_bounds_mm = (_round3(all_lo), _round3(all_hi))

    used_materials = {rec["material_grade"] for rec in records}
    topology_tags = _extract_topology_tags(spec, l3_cfg, used_materials)

    preflight_summary = {
        "connected_components": 1,
        "connectivity_tol_mm": float(connectivity_tol_mm),
        "zero_length_parts": 0,
        "datum_anchor_id": anchor_id,
        "interface_lock_verified": bool(topology_tags["interface_lock"]),
        "non_c_drive_verified": True,
        "unique_part_templates": len(part_specs),
        "total_component_instances": len(instances),
        "dedup_ratio": round(len(instances) / max(len(part_specs), 1), 3),
        "mate_counts": mate_counts,
        "total_mates": len(mates),
    }

    manifest_body = {
        "schema_version": "m4_cad_sw.v1",
        "engineering_release": False,
        "design_id": spec.name,
        "structural_graph_sha256": structural_graph_sha256,
        "physics_sha256": physics_sha256,
        "cut_list_sha256": cut_list_sha256,
        "units": UNITS_MMGS,
        "sw_version_target": SW_VERSION_TARGET,
        "workspace_root": str(ws_root),
        "assembly_file": assembly_file,
        "step_export_file": step_export_file,
        "topology_tags": topology_tags,
        "datum_anchor_id": anchor_id,
        "parts": [p.to_dict() for p in part_specs],
        "instances": [inst.to_dict() for inst in instances],
        "mates": [m.to_dict() for m in mates],
        "expected_mass_kg": expected_mass_kg,
        "expected_bounds_mm": expected_bounds_mm,
        "preflight_summary": preflight_summary,
    }
    manifest_sha256 = canonical_sha256(manifest_body)

    return SwAssemblyManifest(
        design_id=spec.name,
        structural_graph_sha256=structural_graph_sha256,
        physics_sha256=physics_sha256,
        cut_list_sha256=cut_list_sha256,
        manifest_sha256=manifest_sha256,
        topology_tags=topology_tags,
        datum_anchor_id=anchor_id,
        assembly_file=assembly_file,
        step_export_file=step_export_file,
        parts=tuple(part_specs),
        instances=tuple(instances),
        mates=mates,
        expected_mass_kg=expected_mass_kg,
        expected_bounds_mm=expected_bounds_mm,
        preflight_summary=preflight_summary,
        units=UNITS_MMGS,
        sw_version_target=SW_VERSION_TARGET,
        workspace_root=str(ws_root),
        schema_version="m4_cad_sw.v1",
        engineering_release=False,
    )


def build_sw_plan(manifest: SwAssemblyManifest) -> dict[str, Any]:
    """Generate a deterministic, sealed SolidWorks 2018 build plan from ``manifest``."""
    steps = [
        {
            "step": 1,
            "action": "verify_session_and_mmgs",
            "units": manifest.units,
            "sw_version_target": manifest.sw_version_target,
            "workspace_root": manifest.workspace_root,
        },
        {
            "step": 2,
            "action": "build_deduplicated_parts",
            "part_count": len(manifest.parts),
            "parts": [
                {
                    "part_key": p.part_key,
                    "part_path": p.part_path,
                    "section_profile": p.section_profile,
                    "material_grade": p.material_grade,
                    "semantic_dimensions": [list(d) for d in p.semantic_dimensions],
                    "part_sha256": p.part_sha256,
                }
                for p in manifest.parts
            ],
        },
        {
            "step": 3,
            "action": "assemble_and_mate",
            "assembly_file": manifest.assembly_file,
            "datum_anchor_id": manifest.datum_anchor_id,
            "instance_count": len(manifest.instances),
            "mate_count": len(manifest.mates),
            "custom_properties": manifest.custom_properties_map(),
        },
        {
            "step": 4,
            "action": "force_rebuild_and_save",
            "assembly_file": manifest.assembly_file,
            "rollback_on_error_or_warning": True,
        },
        {
            "step": 5,
            "action": "export_step",
            "step_export_file": manifest.step_export_file,
        },
        {
            "step": 6,
            "action": "close_reopen_readback_audit",
            "assembly_file": manifest.assembly_file,
            "expected_component_count": len(manifest.instances),
            "expected_mass_kg": manifest.expected_mass_kg,
            "expected_interference_mm3": 0.0,
        },
    ]
    payload = {
        "schema_version": manifest.schema_version,
        "engineering_release": False,
        "design_id": manifest.design_id,
        "structural_graph_sha256": manifest.structural_graph_sha256,
        "physics_sha256": manifest.physics_sha256,
        "cut_list_sha256": manifest.cut_list_sha256,
        "manifest_sha256": manifest.manifest_sha256,
        "units": manifest.units,
        "steps": steps,
    }
    payload["build_plan_sha256"] = canonical_sha256(payload)
    return payload


def serialize_manifest(
    manifest: SwAssemblyManifest,
    out_dir: str | Path,
) -> tuple[Path, Path]:
    """Deterministically write ``manifest.json`` and ``<design_id>.sw_build_plan.json`` off C: drive."""
    target_dir = require_non_c_drive_path(out_dir, label="out_dir")
    target_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = target_dir / "manifest.json"
    plan_path = target_dir / f"{manifest.design_id}.sw_build_plan.json"

    manifest_path.write_text(manifest.to_json() + "\n", encoding="utf-8")
    plan_path.write_text(canonical_json(build_sw_plan(manifest)) + "\n", encoding="utf-8")
    return manifest_path, plan_path
