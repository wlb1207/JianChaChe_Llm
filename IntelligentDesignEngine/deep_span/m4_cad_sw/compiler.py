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
from ..mfg.mfg_assembly import prism_caps
from ..mfg.bridge_reference import check_reference_section, nominal_references
from ..mfg.norm_gates import audit_geometry, DRAWING_PLATES
from ..mfg.safety_modules import safety_preflight, summary as safety_summary
from .fabrication import cap_limits, cut_geometry, folded_section
from .manufacturing import BOUGHT, attributes, corrosion_from
from .mates import safety_links
from ..elevation_v1.mechanistic_diagnosis import solid_properties
from ..m1_physics.graph_dsl import Level3Graph, StructuralGraph, fabricate, grammar, stock_record
from ..m1_physics.reconstruct import ZONE_NAMES, validate_level3
from .schema import (
    DEFAULT_WORKSPACE_ROOT, MATERIALS,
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
    return tuple(tuple(round(float(x), 13) for x in row) for row in mat)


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
        nodes = np.vstack(prism_caps(part)) if "end_planes" in part else np.vstack((a, a + d))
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
    if mat == "reference" and part["group"].startswith("11_"):
        return MATERIALS["reference"]
    if mat in MATERIALS and mat not in registry:
        return MATERIALS[mat]
    if mat in registry:
        return float(registry[mat].rho_t_mm3) * 1.0e12
    raise PreflightError(f"Unknown material/density for part {part.get('id')!r} (material={mat!r})")


def _profile_loops(a, inners, origin, u, v):
    return tuple(tuple((round(float(p[0]), 8), round(float(p[1]), 8))
                       for p in ((np.asarray(loop) - origin) @ np.column_stack((u, v))))
                 for loop in [a, *inners])


def _inside_plate(x, y, radius, outline):
    """A full circle must lie inside the actual (possibly re-entrant) cut."""
    inside = False
    for (a,b),(c,d) in zip(outline, (*outline[1:],outline[0])):
        dx,dy = c-a,d-b
        if dx == dy == 0:
            return False
        t = max(0.,min(1., ((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy)))
        if math.hypot(a+t*dx-x,b+t*dy-y) <= radius:
            return False
        if (b>y) != (d>y) and x < a+(y-b)*dx/dy:
            inside = not inside
    return inside


def _holes(part, center, u, v, n, depth, loops):
    """Project world X/Y/Z drills onto a positive local Z cap, clipping them to the stock."""
    stock = depth / 2
    holes = []
    for axis, key in enumerate(("bores", "vertical_bores", "longitudinal_bores")):
        for x, y, z, travel, radius in part.get(key, ()):
            start = np.array([x, y, z]) - center
            if abs(abs(n[axis]) - 1) > 1e-7 or travel <= 0 or radius <= 0:
                raise PreflightError(f"Invalid drill direction or size on {part['id']}")
            a, b = sorted((float(start @ n), float(start @ n + travel*n[axis])))
            if b < stock - 1e-6 or a >= stock:
                raise PreflightError(f"Drill does not enter positive cap on {part['id']}")
            holes.append((float(start @ u), float(start @ v), radius*2, stock-max(a, -stock)))
    holes.extend(part.get("holes_mm", ()))
    unique = sorted({tuple(round(float(i), 7) for i in row) for row in holes})
    # Nested counterbores remove overlapping material exactly once.
    removed = 0.0
    for i, (x, y, dia, cut) in enumerate(unique):
        if not (0 < cut <= depth + 1e-6 and 0 < dia and loops
                and _inside_plate(x,y,dia/2,loops[0])):
            raise PreflightError(f"Drill outside stock on {part['id']}")
        for a, b, d, _ in unique[:i]:
            if (x, y) != (a, b) and math.hypot(a-x, b-y) <= (dia+d)/2:
                raise PreflightError(f"Intersecting nonconcentric drills on {part['id']}")
        larger = max((z for a, b, _, z in unique[i+1:] if (a,b) == (x,y)), default=0.)
        removed += math.pi * (dia/2)**2 * max(0., cut-larger)
    return tuple(unique), removed


def _section_dims(profile, loops, height, thickness, depth, slopes, slopes_y):
    """The first profile coordinate follows the source edge, including non-square tubes."""
    mm = []
    sketch, boss, boss_dim = "ProfileSketch", "ExtrudeMember", "MemberLength"
    if profile == "ROUND":
        mm.append(("OuterDiameter", height))
        if height - 2*thickness > 1e-6:
            mm.append(("InnerDiameter", height - 2*thickness))
        boss, boss_dim = "ExtrudeCylinder", "CylinderLength"
    else:
        edge = lambda k, i: math.dist(loops[k][i], loops[k][i+1])
        if profile == "PLATE":
            sketch, boss, boss_dim = "PlateSketch", "ExtrudePlate", "PlateThickness"
            mm.extend([("PlateLength", edge(0,0)), ("PlateWidth", edge(0,1))])
        elif profile in ("RHS", "BOX", "FLAT"):
            mm.extend([("SectionHeight", edge(0,0)), ("SectionWidth", edge(0,1))])
            if len(loops) > 1:
                mm.extend([("InnerHeight", edge(1,0)), ("InnerWidth", edge(1,1))])
        elif profile == "I_BEAM":
            mm.extend([("FlangeWidth", edge(0,0)), ("FlangeThickness", edge(0,1))])
        else:
            sketch, boss, boss_dim = "ContourSketch", "ExtrudePlate", "PlateThickness"
            mm.append(("ContourEdgeLength", edge(0,0)))
    if any(slopes) or any(slopes_y):
        # This is a symmetric construction boss, not the length ordered by the shop.
        extent = max(abs(v) for sx, sy in zip(slopes, slopes_y)
                     for v in cap_limits(loops, height, sx, sy))
        depth += 2*(extent+1.)
        boss_dim = "BlankLength"
    return tuple([(f"{key}@{sketch}", round(value, 8), "mm") for key, value in mm]
                 + [(f"{boss_dim}@{boss}", round(depth, 8), "mm")])


def _extract_part_geometry(part: dict[str, Any], registry: dict[str, Any],
                           corrosion_env=None, *, legacy_v4_0=False) -> dict[str, Any]:
    part_id = str(part.get("id", "")).strip()
    if not part_id:
        raise PreflightError("Part missing non-empty 'id'")
    kind = str(part.get("kind", "")).strip() or "member"
    group = str(part.get("group", "")).strip() or "00_Unknown"
    zone = str(part.get("zone") or part.get("structural_zone") or "general").strip()
    material = str(part.get("material", "")).strip()
    section_callout = str(part.get("section", "")).strip()
    joint_callout = str(part.get("shop_callout") or part.get("joint") or "weld").strip()
    lo, hi = _part_bounds(part)
    density_kg_m3 = _resolve_density_kg_m3(part, registry)
    typ, start, delta, *extra = part["shape"]
    a, d = np.asarray(start, dtype=float), np.asarray(delta, dtype=float)
    declared_len = float(part.get("length_mm", 0.0) or 0.0)
    if not math.isfinite(declared_len) or declared_len <= 1e-6:
        raise PreflightError(f"Zero-length or non-positive length_mm on part {part_id} ({kind})")
    if d.shape != (3,) or float(np.linalg.norm(d)) < 1e-6:
        raise PreflightError(f"Zero-length or invalid shape on {part_id}")

    slopes = slopes_y = (0., 0.)
    loops = ()
    if typ == "block":
        if a.shape != (3,) or np.min(d) <= 1e-6:
            raise PreflightError(f"Zero-thickness or degenerate block on part {part_id}")
        order = list(np.argsort(-d, kind="stable"))
        normal = next((i for i,k in enumerate(("bores","vertical_bores","longitudinal_bores"))
                       if part.get(k)), order[-1])
        order.remove(normal)
        n, u = np.eye(3)[normal], np.eye(3)[order[0]]
        v = np.cross(n, u)
        world_origin = a + d/2
        length_mm = sec_w = float(d[order[0]])
        sec_h, wall_t = float(d[order[1]]), float(d[normal])
        depth = wall_t
        loops = (((-sec_w/2, -sec_h/2), (sec_w/2, -sec_h/2),
                  (sec_w/2, sec_h/2), (-sec_w/2, sec_h/2)),)
        vol_mm3, section_profile = float(np.prod(d)), "PLATE"
    elif typ in ("round", "pipe"):
        if a.shape != (3,) or len(extra) < 2:
            raise PreflightError(f"Invalid cylinder {part_id}")
        r_out, r_in = map(float, extra[:2])
        if not 0 <= r_in < r_out:
            raise PreflightError(f"Invalid radius {part_id}")
        u, v, n = _orthonormal_frame(d)
        world_origin = a + d/2
        length_mm = depth = float(np.linalg.norm(d))
        if typ == "pipe":
            if abs(n[0]) < 1e-7 or abs(n[2]) > 1e-7:
                raise PreflightError(f"Cannot determine pipe end planes on {part_id}")
            u, v, n = _orthonormal_frame(d, np.array([0., 1., 0.]))
            slopes = (-u[0]/n[0],) * 2
        vol_mm3 = math.pi * depth * (r_out**2 - r_in**2)
        section_profile = "ROUND"
        sec_h = sec_w = 2*r_out
        wall_t = r_out - r_in
    elif typ == "prism":
        if a.ndim != 2 or a.shape[0] < 3 or a.shape[1] != 3:
            raise PreflightError(f"Invalid prism geometry on {part_id}")
        length_mm = depth = float(np.linalg.norm(d))
        inners = list(extra[0]) if extra else []
        vol_mm3 = _prism_volume(a, d, inners)
        if not math.isfinite(vol_mm3) or vol_mm3 <= 1e-6:
            raise PreflightError(f"Zero-volume prism member on part {part_id}")
        base = a.mean(axis=0)
        world_origin = base + d/2
        u, v, n = _orthonormal_frame(d, a[1]-a[0])
        face_normal = np.cross(a - base, np.roll(a-base, -1, axis=0)).sum(axis=0)
        if abs(face_normal @ n) < 1e-8:
            raise PreflightError(f"Degenerate projected outline on {part_id}")
        if abs(face_normal @ v / (face_normal @ n)) > 1e-8:
            # Express a general oblique cap with its gradient along local X.
            u, v, n = _orthonormal_frame(d, face_normal)
        slope = float(-face_normal @ u / (face_normal @ n))
        if abs(slope) < 1e-8:
            slope = 0.
        for loop in [a, *inners]:
            rel = np.asarray(loop)-base
            if abs(rel @ n - slope*(rel @ u)).max() > 1e-5:
                raise PreflightError(f"Non-planar end profile on {part_id}")
        slopes = [slope, slope]
        loops = _profile_loops(a, inners, base, u, v)
        x, y = np.array(loops[0]).T
        sx, sy = float(np.ptp(x)), float(np.ptp(y))
        if min(sx, sy) < 1e-6:
            raise PreflightError(f"Degenerate profile on {part_id}")
        hollow = _HOLLOW_SEC_RE.match(section_callout)
        if hollow and hollow[1].upper() == "I":
            if len(a) != 12:
                raise PreflightError(f"Wrong I-beam vertex count on {part_id}")
            section_profile, sec_h, sec_w, wall_t = "I_BEAM", sx, sy, float(hollow[4])
        elif inners and len(a) == 4 and len(inners) == 1 and len(inners[0]) == 4:
            section_profile = "BOX" if section_callout.upper().startswith("BOX") else "RHS"
            inner_span = np.ptp(loops[1], axis=0)
            wall_t = min(sx-inner_span[0], sy-inner_span[1])/2
            if wall_t <= 0:
                raise PreflightError(f"Invalid hollow profile on {part_id}")
            sec_h, sec_w = sx, sy
        elif _FLAT_SEC_RE.match(section_callout) and len(a) == 4:
            section_profile, sec_h, sec_w, wall_t = "FLAT", sx, sy, min(sx, sy)
        else:
            # Preserve every vertex, including solid skew collars, folded treads and curved FB hoops.
            section_profile, sec_h, sec_w, wall_t = "CONTOUR_PLATE", sy, sx, depth

        if "end_planes" in part:
            first, last = prism_caps(part)
            for hole in inners:
                prism_caps(part, hole)
            # Use the two intersections of the actual axis with the planes.
            # Normals need not be coplanar with one another or the sketch axes.
            c0, c1 = first.mean(0), last.mean(0)
            world_origin = (c0+c1)/2
            length_mm = depth = float((c1-c0) @ n)
            normals = np.array([normal for _, normal in part["end_planes"]], dtype=float)
            slopes = -(normals @ u)/(normals @ n)
            slopes_y = -(normals @ v)/(normals @ n)
            for idx, cap in enumerate((first, last)):
                local = cap-world_origin
                residual = local@n - ((idx-.5)*depth + (local@u)*slopes[idx] + (local@v)*slopes_y[idx])
                if np.max(abs(residual)) > 1e-6:
                    raise PreflightError("End plane reconstruction failed on "+part_id)
            # The R1 integral clips independent planes, including the inner void.
            vol_mm3 = solid_properties(dict(part, bores=(), vertical_bores=(), longitudinal_bores=()))[0]
    else:
        raise PreflightError(f"Unsupported shape type {typ!r} on part {part_id}")

    slopes = tuple(round(float(k), 12) for k in slopes)
    slopes_y = tuple(round(float(k), 12) for k in slopes_y)
    holes, removed = _holes(part, world_origin, u, v, n, depth, loops)
    if holes and (any(slopes) or any(slopes_y) or len(loops) != 1):
        raise PreflightError(f"Drilling angled or hollow stock unsupported on {part_id}")
    vol_mm3 -= removed
    sem_dims = _section_dims(section_profile, loops, sec_h, wall_t, depth, slopes, slopes_y)
    local_axis = (0., 0., 1.)
    world_axis = n
    bore_count = len(holes)
    angle_a, angle_b = (math.degrees(math.atan(math.hypot(x, y))) for x, y in zip(slopes, slopes_y))
    local_shape_sig = (typ, loops, round(depth, 8), slopes, slopes_y, holes,
                       round(float(wall_t), 8), round(sec_h, 8), round(sec_w, 8))

    unit_mass_kg = float(vol_mm3 * density_kg_m3 * 1.0e-9)
    if not math.isfinite(unit_mass_kg) or unit_mass_kg <= 0.0:
        raise PreflightError(f"Non-positive mass computed for part {part_id}")

    geometry = cut_geometry(section_profile, length_mm, round(depth, 9), loops, round(sec_h, 6),
                            slopes, slopes_y, kind=kind,
                            fabricated=kind not in BOUGHT and not group.startswith(("10_", "11_")))
    if typ == "prism" and (any(slopes) or any(slopes_y)):
        # Independent check in world coordinates, including asymmetric and
        # compound cap pairs. The chord of the AABB is not the axial projection.
        projected = np.vstack(prism_caps(part)) @ n
        if abs(float(np.ptp(projected)) - geometry["finished_overall_length_mm"]) > 1.e-5:
            raise PreflightError("miter envelope differs from physical end faces on "+part_id)
    props = attributes(part, section_profile, (angle_a, angle_b), corrosion_env=corrosion_env,
                       geometry=geometry)
    if kind=="P17 folded tread":
        # The extrusion is the tread width, not the sheet thickness. The
        # bend radius and allowance need the shop's tooling confirmation.
        _, gauge = folded_section(loops[0])
        props["section_spec"]=(f"PL {gauge:g} folded {depth:g} wide, legs {sec_w:.4f}x{sec_h:.4f}, "
                               "bend allowance to confirm / "+props["standard_code"])
    elif (section_profile=="CONTOUR_PLATE" and section_callout.endswith(" contour")
          and "x" not in section_callout and not props["ref_only"]):
        props["section_spec"] = (f"PL {sec_w:.4f}x{sec_h:.4f}x{depth:.4f} contour / "
                                 + props["standard_code"])
    if kind in DRAWING_PLATES:
        load_axis = 0 if kind=="drive_motor_mount" else 1
        props["plate_end_axis"] = 0 if abs(u[load_axis])>.999999 else 1
    if legacy_v4_0:
        # The archived template key included the original shop length and
        # predated the explicit blank, cap and environment fields.
        for key in ("axis_length_mm", "finished_overall_length_mm", "miter_orientation",
                    "saw_blank_length_mm", "corrosion_env"):
            del props[key]
        props["stock_length_mm"] = round(declared_len, 6)
    dedup_key_payload = {
        "manufacturing": props, "joint_callout": joint_callout,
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
    prefix = props["reference_name"] or f"PRT_{_slug(kind, 18)}_{section_profile.lower()}"
    part_key = f"{prefix}_{dedup_hash[:10]}"

    return {
        "part_id": part_id,
        "part_key": part_key,
        "dedup_hash": dedup_hash,
        "manufacturing": props,
        "mate_parent_id": part.get("mate_parent_id",""),
        "vehicle_datum_id": part.get("vehicle_datum_id",""),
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
        "unit_mass_kg": round(unit_mass_kg, 10),
        "semantic_dimensions": tuple(sem_dims),
        "holes_mm": holes,
        "removed_volume_mm3": round(removed, 8),
        "contours_mm": loops,
        "extrusion_mm": round(depth, 9),
        "miter_slopes": slopes,
        "miter_slopes_y": slopes_y,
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
    try:
        safety_links(records, adj)
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc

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
    anchor_id = records[anchor_idx]["part_id"]
    mates.append(SwMateSpec("M00001", "Fix", anchor_id, None, "AssemblyOrigin", "PartOrigin",
                            connection_note="portal datum fixed in assembly frame"))
    for parent_idx, child_idx, gap in tree_edges:
        # The flat inventory stores adjacency. Hierarchical lock/datum and
        # journal relationships are compiled per document before insertion.
        mates.append(SwMateSpec(f"M{len(mates)+1:05d}", "Lock",
                                records[parent_idx]["part_id"], records[child_idx]["part_id"],
                                "PartOrigin", "PartOrigin", round(gap, 6),
                                connection_note=records[child_idx].get("mate_note",
                                    "rigid link, AABB adjacency only")))
    return tuple(mates), {"Fix": 1, "Lock": len(tree_edges)}


def _extract_topology_tags(
    spec: Level3Graph | StructuralGraph,
    l3_cfg: dict[str, Any],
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
                "bores": p.get("bores") or [],
                "holes_mm": p.get("holes_mm") or [],
                "end_planes": p.get("end_planes") or [],
                "rho_t_mm3": p.get("rho_t_mm3"),
                "vertical_bores": p.get("vertical_bores") or [],
                "longitudinal_bores": p.get("longitudinal_bores") or [],
                "fixing_pattern": p.get("fixing_pattern"),
                "mate_parent_id": p.get("mate_parent_id"),
                "vehicle_datum_id": p.get("vehicle_datum_id"),
                "reference_name": p.get("reference_name"),
                "ref_only": p.get("ref_only",False),
                "bom_exclude": p.get("bom_exclude",False),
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
    run_id: str = "",
    source_details: dict[str, Any] | None = None,
    corrosion_env: str | None = None,
    contract: dict[str, Any] | None = None,
    norm_contract: dict[str, Any] | None = None,
    replay_v4_0_sha256: str | None = None,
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

    if replay_v4_0_sha256 is not None and (parts is None or layout is None or run_id):
        raise PreflightError("V4.0 replay requires the archived shop and original assembly paths")
    if parts is None:
        fab_layout, fab_shop = fabricate(spec)
        layout = fab_layout if layout is None else layout
        raw_parts = list(fab_shop["parts"])
    else:
        raw_parts = list(parts)

    if include_reference_parts:
        raise PreflightError("Bridge and track must use a separate reference_manifest")
    structural_parts = [
        p
        for p in raw_parts
        if (
            not str(p.get("group", "")).startswith(("10_", "11_"))
            and str(p.get("material", "")).lower() != "reference"
        )
    ]
    if not structural_parts:
        raise PreflightError("No structural fabrication parts available after filtering reference geometry")

    if not any(p["kind"] in _PORTAL_ANCHOR_KINDS for p in structural_parts):
        raise PreflightError("Missing portal datum anchor")
    if layout is None:
        raise PreflightError("Fabrication layout required for clearance and norm gates")
    details = dict(source_details or {})
    try:
        corrosion = corrosion_from(
            {"corrosion_env": corrosion_env} if corrosion_env is not None else None,
            contract, norm_contract, layout.get("norm_contract"), layout.get("contract"),
            layout, details, details.get("norm_contract"), details.get("contract"))
        if len(structural_parts)==len(raw_parts):
            raw_parts.extend(nominal_references(layout,structural_parts))
            details["reference_source"]="reconstructed from layout for vehicle-only input"
        else:
            details["reference_source"]="supplied shop inventory"
        ordered = sorted(raw_parts,key=lambda p:p["id"])
        checks = audit_geometry(layout, ordered)
        details.update(normative_waivers=checks["normative_waivers"], norm_gates=checks,
                       safety_preflight=safety_preflight(ordered,layout),
                       bridge_reference=check_reference_section(ordered,layout),
                       corrosion_env=corrosion, engineering_release=False)
    except (ValueError,KeyError,AssertionError) as exc:
        raise PreflightError(str(exc)) from exc
    return _compile_inventory(
        spec.name, structural_parts, spec.registry(), _extract_topology_tags(spec, l3_cfg),
        structural_graph_sha256, physics_sha256, ws_root, connectivity_tol_mm, run_id, details,
        replay_v4_0_sha256=replay_v4_0_sha256)


# Short public name for callers which only need the sealed manufacturing IR.
compile_sw_manifest = compile_level3_graph_to_sw_ir


def _compile_inventory(
    design_id: str,
    structural_parts: list[dict[str, Any]],
    registry: dict[str, Any],
    topology_tags: dict[str, Any],
    structural_graph_sha256: str,
    physics_sha256: str | None,
    ws_root: Path,
    connectivity_tol_mm: float,
    run_id: str,
    source_details: dict[str, Any] | None,
    *, reference_parent: SwAssemblyManifest | None = None, replay_v4_0_sha256: str | None = None,
) -> SwAssemblyManifest:
    """Shared fabrication compiler for validated vehicle graphs and physical calibration fixtures."""
    # Deterministic cut-list hash over structural parts.
    cut_list_sha256 = canonical_sha256(_canonical_cut_list(structural_parts))

    source = source_details or {}
    corrosion = corrosion_from(source, source.get("norm_contract"), source.get("contract"))
    legacy = replay_v4_0_sha256 is not None
    records = [_extract_part_geometry(p, registry, corrosion, legacy_v4_0=legacy)
               for p in sorted(structural_parts, key=lambda x: str(x.get("id", "")))]

    # Reject duplicate part IDs.
    seen_ids: set[str] = set()
    for rec in records:
        if rec["part_id"] in seen_ids:
            raise PreflightError(f"Duplicate part ID in structural cut list: {rec['part_id']}")
        seen_ids.add(rec["part_id"])

    # Portal datum anchor & single-component connectivity preflight gate.
    if reference_parent is None:
        anchor_idx = _select_portal_datum_anchor(records)
    else:
        if not all(row["group"].startswith(("10_", "11_")) for row in records):
            raise PreflightError("Vehicle part in excluded reference group")
        anchor_idx = next(i for i,r in enumerate(records) if r["kind"] == "concrete")
    anchor_id = records[anchor_idx]["part_id"]
    mates, mate_counts = _synthesize_mates(records, anchor_idx, tol_mm=float(connectivity_tol_mm))

    if not re.fullmatch(r"[A-Za-z0-9_-]*", run_id) or not re.fullmatch(r"[A-Za-z0-9_-]+", design_id):
        raise PreflightError("Unsafe design name or run ID")
    design_slug = f"{design_id}_{cut_list_sha256[:12]}"
    # The historical cut-list hash is a physical inventory receipt. Keep it
    # stable, but never let a different finish overwrite the same CAD path.
    finishes = [(r["part_id"], r["manufacturing"]["corrosion_env"]) for r in records
                if not legacy and r["manufacturing"]["corrosion_env"] != "inland"]
    if finishes:
        design_slug += "_" + canonical_sha256(finishes)[:10]
    models_dir = require_non_c_drive_path(ws_root / "models" / "r2_flagships" / run_id / design_slug)
    exports_dir = require_non_c_drive_path(ws_root / "exports" / "r2_flagships" / run_id / design_slug)
    if reference_parent is not None:
        models_dir = Path(reference_parent.assembly_file).parent/"subassemblies"
        exports_dir = Path(reference_parent.step_export_file).parent/"references"
    assembly_file = str(models_dir / f"{design_id}.SLDASM")
    step_export_file = str(exports_dir / f"{design_id}.STEP")

    # Deduplicate .SLDPRT templates deterministically by part_key.
    grouped: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        grouped.setdefault(rec["part_key"], []).append(rec)

    def make_part(**fields):
        if not legacy:
            return SwPartSpec(**fields)
        # Decode through the normal legacy reader. It retains the old wire
        # fields while deriving current cutting data for in-memory consumers.
        fields.setdefault("plate_end_axis", None)
        return SwPartSpec.from_dict(fields)

    part_specs: list[SwPartSpec] = []
    occ_counters: dict[str, int] = {}
    for part_key in sorted(grouped):
        group_recs = sorted(grouped[part_key], key=lambda r: r["part_id"])
        proto = group_recs[0]
        file_name = f"{part_key}.SLDPRT"
        part_path = str(models_dir / "parts" / file_name)
        part_specs.append(
            make_part(
                part_key=part_key,
                part_no="V4-"+proto["group"][:2]+"-"+proto["dedup_hash"][:12].upper(),
                **proto["manufacturing"],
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
                holes_mm=proto["holes_mm"],
                contours_mm=proto["contours_mm"],
                extrusion_mm=proto["extrusion_mm"],
                miter_slopes=proto["miter_slopes"],
                miter_slopes_y=proto["miter_slopes_y"],
                removed_volume_mm3=proto["removed_volume_mm3"],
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
                grounded=rec["part_id"] == anchor_id,
                mate_parent_id=rec["mate_parent_id"],
            )
        )

    expected_mass_kg = round(sum(rec["unit_mass_kg"] for rec in records), 6)
    all_lo = np.min(np.array([rec["lo_np"] for rec in records], dtype=float), axis=0)
    all_hi = np.max(np.array([rec["hi_np"] for rec in records], dtype=float), axis=0)
    expected_bounds_mm = (_round3(all_lo), _round3(all_hi))

    used_materials = {rec["material_grade"] for rec in records}
    topology_tags = dict(topology_tags, material_grades=sorted(used_materials),
                         has_g10_isolation="G10" in used_materials)

    preflight_summary = {
        "connected_components": 1,
        "connection_test": "AABB proximity with explicit safety mounting chains",
        "safety_modules_summary": safety_summary(
            [dict(kind=r["kind"],total_mass_kg=r["unit_mass_kg"]) for r in records]),
        "positioning": "single datum with native AddMate5 mates",
        "net_mass_kg": expected_mass_kg,
        "gross_mass_kg": round(sum(r["unit_mass_kg"] + r["removed_volume_mm3"] *
                                   r["density_kg_m3"] * 1e-9 for r in records), 8),
        "drill_operations": sum(r["bore_count"] for r in records),
        "source_details": source_details or {},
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
        "schema_version": "m4_cad_sw.r2",
        "engineering_release": False,
        "design_id": design_id,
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
        "parts": [p.sealed_dict() for p in part_specs],
        "instances": [inst.to_dict() for inst in instances],
        "mates": [m.to_dict() for m in mates],
        "expected_mass_kg": expected_mass_kg,
        "expected_bounds_mm": expected_bounds_mm,
        "preflight_summary": preflight_summary,
    }
    manifest_sha256 = canonical_sha256(manifest_body)
    if legacy and manifest_sha256 != replay_v4_0_sha256:
        raise PreflightError("V4.0 CAD manifest identity mismatch")

    return SwAssemblyManifest(
        design_id=design_id,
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
        schema_version="m4_cad_sw.r2",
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
                    "custom_properties": p.custom_properties_map(),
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
