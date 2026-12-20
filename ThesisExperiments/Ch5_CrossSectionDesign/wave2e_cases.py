"""Wave 2E case definitions and evidence-boundary helpers."""

from __future__ import annotations

import json
import hashlib
import copy
import math
from collections import Counter
from pathlib import Path

from wave2e_geometry import (
    CONVENTION_VERSION,
    TOPOLOGIES,
    boundary_audit,
    canonical_design,
    controlled_clearance_screen,
    mapping_layers,
    topology_audit,
)
from sw_interactive_readback import native_probe_status


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
DOCS = REPO / "docs"
STUDY = "wave2_2e_20261219"
RUNS_ROOT = Path(r"E:\ANSYS_APDL_Workspace\runs")
CAD_ROOT = Path(r"E:\SolidWorks_CAD_Workspace\models") / STUDY


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf8"))


def _design_hash(design: dict) -> str:
    """Hash the complete 2E contract payload without legacy design normalization."""
    payload = json.dumps(design, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf8")
    return hashlib.sha256(payload).hexdigest()


def _blindzone_input_rows() -> tuple[dict, ...]:
    """Read the sealed 2B bridge inputs used by the 60-row reassessment.

    The source is kept outside the formal repository by the 2B read-only
    snapshot.  Its digest is checked against the 2B replay before any 2E
    candidate is evaluated, so a missing or substituted source cannot silently
    turn into a new screen.
    """
    source_dir = Path(r"E:\Codex\Workspaces\2026-12-13\codex-antigravity-word-codex\work\coord\baseline")
    candidates = sorted(source_dir.glob("*.json"), key=lambda p: p.stat().st_size, reverse=True)
    if not candidates:
        raise FileNotFoundError(f"2B input snapshot missing: {source_dir}")
    source_path = candidates[0]
    source_sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
    sealed = read_json(DOCS / "wave2_2b_sw_blindzone.json")
    expected = sealed["replay_212"]["source_sha256"]["输入断面.json"]
    if source_sha256 != expected:
        raise ValueError("2B input snapshot hash mismatch")
    rows = json.loads(source_path.read_text(encoding="utf8"))
    if not isinstance(rows, list) or len(rows) != 212:
        raise ValueError("2B input snapshot must contain 212 bridge rows")
    return tuple(row["bridge"] for row in rows)


def _rotate_2e_car(car: dict, angle_deg: float) -> dict:
    """Rotate the outboard half of the planar geometry around its P5 root."""
    from build_parametric_apdl import BASE_ARM_ANGLE_DEG

    result = copy.deepcopy(car)
    root_x, root_y = result["inner_steel_polyline"][2]
    delta = math.radians(angle_deg - BASE_ARM_ANGLE_DEG)
    c, s = math.cos(delta), math.sin(delta)

    def transform(point):
        x, y = point
        if x >= root_x - 1e-6 and math.hypot(x - root_x, y - root_y) > 1e-6:
            ux, uy = x - root_x, y - root_y
            x, y = root_x + c * ux - s * uy, root_y + s * ux + c * uy
        return x, y

    for key in ("inner_steel_polyline", "outer_steel_polyline"):
        result[key] = [transform(point) for point in result[key]]
    result["standing_segments"] = [
        (transform(start), transform(end)) for start, end in result["standing_segments"]
    ]
    return result


def _screen_2e_side(bridge: dict, geometry: dict, n1: int, n2: int,
                    half_bay: int, angle_deg: float) -> tuple[bool, dict, tuple[str, ...]]:
    """Evaluate one side with the existing continuous bridge geometry kernel.

    A 610 mm half-bay is an explicit geometric extension of the outboard arm.
    The left and right sides are evaluated independently and combined only
    after both sides pass.  This is an offline APDL concept screen, so no
    SolidWorks or RST claim is made here.
    """
    from bridge_design import car_for, score_geometry

    request = {"bridge": bridge, "options": {
        "min_reserve_mm": 0.0, "rail_margin_mm": 600.0,
        "require_corner": False,
    }}
    candidate = dict(
        n1=n1, n2=n2, inner_delta_mm=0.0, arm_mm=float(half_bay) * 610.0,
        spec="S0", installation_mm=bridge["walkway_to_soffit_mm"],
    )
    side = score_geometry(
        request, geometry, _rotate_2e_car(car_for(candidate), angle_deg)
    )["sides"]["left"]
    reasons = []
    if side["clearance_mm"] < bridge["min_clearance_mm"] - 1e-7:
        reasons.append("MIN_CLEARANCE")
    if side["worst_reach_mm"] > bridge["max_reach_mm"] + 1e-7:
        reasons.append("MAX_REACH")
    if side["tower_edge_mm"] < -1e-7:
        reasons.append("TOWER_EDGE")
    if side["platform_deck_mm"] < -1e-7:
        reasons.append("PLATFORM_HEIGHT")
    return not reasons, side, tuple(reasons)


def _screen_2e_candidate_id(name: str, candidate: dict) -> str:
    return (f"{name}:n2{candidate['n2_left']}/{candidate['n2_right']}"
            f":half{candidate['half_bay_left']}/{candidate['half_bay_right']}"
            f":angle{candidate['angle_deg']:g}")


def screen_2e_blindzones() -> dict:
    """Re-evaluate every unresolved 2B row across the 2E geometric DOF.

    The screen includes individual and combined controls.  Search-domain
    candidates may use n2=8.  The APDL concept layer is restricted to the
    declared n1/n2 support window.  The CAD layer is deliberately empty until
    a native SolidWorks readback and bound RST exist for the same candidate.
    """
    from bridge_design import fixed_delta
    from bridge_outline import section_geometry

    source = read_json(DOCS / "wave2_2b_sw_blindzone.json")
    remaining = source["replay_212"]["closure"]["remaining"]
    input_rows = {row["name"]: row for row in _blindzone_input_rows()}
    if set(remaining) - set(input_rows):
        raise ValueError("2B remaining IDs are absent from the sealed input snapshot")

    from build_parametric_apdl import BASE_ARM_ANGLE_DEG
    angles = (30.0, BASE_ARM_ANGLE_DEG, 32.0, 34.0, 36.0, 38.0, 40.0, 42.0, 45.0)
    search_unlocks, apdl_unlocks = [], []
    unresolved = []
    reason_counts = Counter()
    evaluated_candidates = 0

    for name in remaining:
        bridge = input_rows[name]
        geometry = section_geometry(bridge)
        n1_values = []
        for n1 in range(2, 11):
            if bridge["rail_mode"] == "fixed":
                delta = fixed_delta(n1, 5, bridge)
                if abs(n1 * 1050.0 + 2.0 * delta - bridge["rail_gauge_mm"]) > 0.01:
                    continue
            n1_values.append(n1)

        side_cache = {}
        found = []
        apdl_found = []
        failure_reasons = Counter()
        best_failure = None
        for n1 in n1_values:
            for n2 in range(3, 9):
                for half_bay in (0, 1):
                    for angle in angles:
                        side_cache[n1, n2, half_bay, angle] = _screen_2e_side(
                            bridge, geometry, n1, n2, half_bay, angle
                        )
            for n2_left in range(3, 9):
                for n2_right in range(3, 9):
                    for half_left in (0, 1):
                        for half_right in (0, 1):
                            for angle in angles:
                                evaluated_candidates += 1
                                left = side_cache[n1, n2_left, half_left, angle]
                                right = side_cache[n1, n2_right, half_right, angle]
                                if left[0] and right[0]:
                                    controls = []
                                    if half_left or half_right:
                                        controls.append("half_bay")
                                    if n2_left != n2_right:
                                        controls.append("asymmetric_n2")
                                    if abs(angle - BASE_ARM_ANGLE_DEG) > 1e-9:
                                        controls.append("angle")
                                    candidate = {
                                        "id": "",
                                        "n1": n1,
                                        "n2_left": n2_left,
                                        "n2_right": n2_right,
                                        "half_bay_left": half_left,
                                        "half_bay_right": half_right,
                                        "angle_deg": angle,
                                        "controls": controls or ["baseline"],
                                        "clearance_min_mm": round(min(
                                            left[1]["clearance_mm"], right[1]["clearance_mm"]
                                        ), 6),
                                        "reach_max_mm": round(max(
                                            left[1]["worst_reach_mm"], right[1]["worst_reach_mm"]
                                        ), 6),
                                        "tower_edge_min_mm": round(min(
                                            left[1]["tower_edge_mm"], right[1]["tower_edge_mm"]
                                        ), 6),
                                    }
                                    candidate["id"] = _screen_2e_candidate_id(name, candidate)
                                    found.append(candidate)
                                    if n1 <= 7 and n2_left <= 7 and n2_right <= 7:
                                        apdl_found.append(candidate)
                                else:
                                    failures = left[2] + right[2]
                                    for reason in set(failures):
                                        failure_reasons[reason] += 1
                                    violation = sum(
                                        max(0.0, bridge["min_clearance_mm"] - side[1]["clearance_mm"]) /
                                        max(bridge["min_clearance_mm"], 1.0)
                                        + max(0.0, side[1]["worst_reach_mm"] - bridge["max_reach_mm"]) /
                                        max(bridge["max_reach_mm"], 1.0)
                                        + max(0.0, -side[1]["tower_edge_mm"]) / 1000.0
                                        + max(0.0, -side[1]["platform_deck_mm"]) / 1000.0
                                        for side in (left, right)
                                    )
                                    if best_failure is None or violation < best_failure[0]:
                                        best_failure = (violation, failures)

        def rank(candidate):
            controls = candidate["controls"]
            return (len(controls) if controls != ["baseline"] else 0,
                    candidate["reach_max_mm"], -candidate["clearance_min_mm"],
                    candidate["n2_left"], candidate["n2_right"], candidate["angle_deg"])

        found.sort(key=rank)
        apdl_found.sort(key=rank)
        if found:
            search_unlocks.append({
                "id": name,
                "candidate_id": found[0]["id"],
                "candidate": found[0],
                "candidate_count": len(found),
            })
        if apdl_found:
            apdl_unlocks.append({
                "id": name,
                "candidate_id": apdl_found[0]["id"],
                "candidate": apdl_found[0],
                "candidate_count": len(apdl_found),
            })
        if not found:
            primary = (best_failure[1][0] if best_failure and best_failure[1]
                       else "NO_GEOMETRIC_CANDIDATE")
            reason_counts[primary] += 1
            unresolved.append({
                "id": name,
                "reason": primary,
                "reason_counts": dict(sorted(failure_reasons.items())),
            })

    search_ids = [row["id"] for row in search_unlocks]
    apdl_ids = [row["id"] for row in apdl_unlocks]
    unresolved_ids = [row["id"] for row in unresolved]
    return {
        "algorithm": "continuous_bridge_geometry_v2_with_2e_side_controls",
        "source_sha256": source["replay_212"]["source_sha256"]["输入断面.json"],
        "angle_samples_deg": list(angles),
        "half_bay_mm": 610.0,
        "evaluated_rows": len(remaining),
        "evaluated_candidate_combinations": evaluated_candidates,
        "search_domain": {
            "unlock_count": len(search_ids), "unlock_ids": search_ids,
            "details": search_unlocks,
            "n1_range": [2, 10], "n2_left_range": [3, 8], "n2_right_range": [3, 8],
        },
        "apdl_concept_domain": {
            "unlock_count": len(apdl_ids), "unlock_ids": apdl_ids,
            "details": apdl_unlocks,
            "n1_range": [2, 7], "n2_left_range": [3, 7], "n2_right_range": [3, 7],
            "mapping_status": "MAPPING_REVIEW_REQUIRED",
        },
        "cad_verified_domain": {
            "unlock_count": 0, "unlock_ids": [], "details": [],
            "reason": "No native SolidWorks plus same-candidate bound RST evidence was added in this screen.",
        },
        "unresolved": {
            "count": len(unresolved_ids), "ids": unresolved_ids,
            "reason_distribution": dict(sorted(reason_counts.items())),
            "details": unresolved,
        },
    }


def blindzone_reassessment() -> dict:
    source = DOCS / "wave2_2b_sw_blindzone.json"
    data = read_json(source)
    replay = data["replay_212"]
    rows = replay["blindzone_rows"]
    closure = replay.get("closure", {})
    remaining = closure.get("remaining", replay.get("remaining", []))
    remaining_count = len(remaining) if isinstance(remaining, list) else int(remaining)
    screen = screen_2e_blindzones()
    return {
        "source": str(source),
        "source_convention": data.get("convention_version"),
        "source_rows_total": len(rows),
        "remaining_fixed_rail_blindzones": remaining_count,
        "remaining_ids": remaining if isinstance(remaining, list) else [],
        "half_bay_asymmetric_angle_screen": {
            "evaluated": True,
            "search_domain": screen["search_domain"],
            "apdl_concept_domain": screen["apdl_concept_domain"],
            "cad_verified_domain": screen["cad_verified_domain"],
            "unresolved": screen["unresolved"],
            "native_verified_unlocks": screen["cad_verified_domain"]["unlock_count"],
            "offline_candidate_unlocks": screen["search_domain"]["unlock_count"],
            "algorithm": screen["algorithm"],
            "evaluated_rows": screen["evaluated_rows"],
            "evaluated_candidate_combinations": screen["evaluated_candidate_combinations"],
            "source_sha256": screen["source_sha256"],
        },
        "rows_preserved": True,
        "engineering_release": False,
    }


def design_cases() -> dict:
    # Steep-angle positives use a deep, narrow box-girder envelope. The
    # collision control keeps the measured wide-flat 2B envelope.
    steep_bridge = dict(
        name="2E_steep_deep_narrow_box", bottom_width_mm=5200.0,
        web_top_width_mm=6200.0, deck_total_width_mm=9000.0,
        girder_height_mm=5200.0, wing_root_thick_mm=250.0,
        wing_tip_thick_mm=120.0, is_streamlined_box=False,
        rail_mode="fixed", rail_gauge_mm=4200.0,
        walkway_to_soffit_mm=2000.0, rated_load_kn=20.0,
        inspection_targets=["soffit", "web", "wing_soffit"],
        min_clearance_mm=150.0, max_reach_mm=3300.0, wind_q_pa=125.0,
    )
    wide_flat_bridge = dict(
        name="2B_N47_wide_flat_control", bottom_width_mm=7400.0,
        web_top_width_mm=15000.0, deck_total_width_mm=20100.0,
        girder_height_mm=4650.0, wing_root_thick_mm=450.0,
        wing_tip_thick_mm=250.0, is_streamlined_box=False,
        rail_mode="fixed", rail_gauge_mm=4200.0,
        walkway_to_soffit_mm=2000.0, rated_load_kn=20.0,
        inspection_targets=["soffit", "web", "wing_soffit"],
        min_clearance_mm=150.0, max_reach_mm=3300.0, wind_q_pa=125.0,
    )
    cases = {
        "asymmetric_half_x": canonical_design(
            n1=4, n2_left=5, n2_right=6, arm_delta_left_mm=-40.0,
            arm_delta_right_mm=50.0, half_bay_left=1, half_bay_right=0,
            arm_angle_deg=36.0, brace_topology="X_BRACE"),
        "angle_36": canonical_design(
            n1=4, n2_left=5, n2_right=5, arm_angle_deg=36.0,
            brace_topology="standard", half_bay_left=0, half_bay_right=0),
        "angle_42": canonical_design(
            n1=4, n2_left=5, n2_right=5, arm_angle_deg=42.0,
            brace_topology="standard", half_bay_left=0, half_bay_right=0),
        "wide_flat_36_control": canonical_design(
            n1=4, n2_left=5, n2_right=5, arm_angle_deg=36.0,
            brace_topology="standard", half_bay_left=0, half_bay_right=0),
    }
    cases["asymmetric_half_x"]["bridge"] = dict(steep_bridge)
    cases["angle_36"]["bridge"] = dict(steep_bridge)
    cases["angle_42"]["bridge"] = dict(steep_bridge)
    # The 42 deg positive case uses the catalogued 6 mm walkway/stair/kick
    # plate set.  The former 4 mm witness is kept on E: as a failed diagnostic
    # result because its LC7 P17 shell stress exceeded the Q355B B limit.
    cases["angle_42"]["material_profile"] = {
        "truss": "Q355B", "portal": "Q355B", "guard": "Q355B", "plate": "Q355B",
        "plate_mm": [6.0, 6.0, 6.0],
        "p16_mm": 4.0,
        "cards_sha256": "4c38ea51521a529116c3791038b78e0ad448fb2bedd313278a078e4a85a641ee",
    }
    cases["wide_flat_36_control"]["bridge"] = dict(wide_flat_bridge)
    return cases


def control_case_readback() -> dict | None:
    """Read the one real control RST without treating it as a 2E proof."""
    folder = RUNS_ROOT / STUDY / "control_double_box"
    registration_path = folder / "registration.json"
    audit_path = folder / "apdl_audit.json"
    receipt_path = folder / "archive_receipt.json"
    rst_path = folder / "case.rst"
    if not all(path.is_file() for path in (registration_path, audit_path, receipt_path, rst_path)):
        return None
    registration = read_json(registration_path)
    audit = read_json(audit_path)
    receipt = read_json(receipt_path)
    if registration.get("status") != "ARCHIVED" or receipt.get("case_pending") != 0:
        return {"status": registration.get("status"), "pending": receipt.get("case_pending"),
                "control_only": True, "engineering_release": False}
    post = audit.get("fea_post_audit", {})
    residual = post.get("max_abs_residual") or []
    clearance = (post.get("clearance_3d") or {}).get("minimum", {}).get("clearance_mm")
    return {
        "status": "ARCHIVED",
        "study": STUDY,
        "case_id": "control_double_box",
        "source_scope": "2D control geometry from the 2C saved CAD witness",
        "control_only": True,
        "is_2e_proof": False,
        "step_count": len(registration.get("step_map", {})),
        "ansys_errors": registration.get("ansys_errors"),
        "ansys_warnings": registration.get("ansys_warnings"),
        "six_dof_max_force_error_n": post.get("max_force_error_n"),
        "six_dof_max_moment_error_nmm": post.get("max_moment_error_nmm"),
        "ems_max_error_mpa": post.get("max_ems_error_mpa"),
        "residual_abs_max": max(residual) if residual else None,
        "clearance_3d_min_mm": clearance,
        "rst_bytes": rst_path.stat().st_size,
        "rst_sha256": hashlib.sha256(rst_path.read_bytes()).hexdigest(),
        "archive_pending": receipt.get("case_pending"),
        "archive_confirmed": receipt.get("case_archived") == 1,
        "engineering_release": False,
    }


def _read_if(path: Path):
    return read_json(path) if path.is_file() else None


def _safe_stat(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()
    except OSError:
        return None


def mapdl_case_record(case_id: str) -> dict:
    """Read one already-produced case without starting a solver or archive job."""
    folder = RUNS_ROOT / STUDY / case_id
    registration = _read_if(folder / "registration.json")
    audit = _read_if(folder / "apdl_audit.json")
    if registration is None or audit is None:
        return {"case_id": case_id, "present": False, "real_solve": False,
                "status": "NOT_FOUND", "engineering_release": False}
    post = audit.get("fea_post_audit", {})
    receipt = _read_if(folder / "archive_receipt.json") or registration.get("archive_receipt") or {}
    summary = _read_if(folder / "summary.json") or {}
    rst = folder / "case.rst"
    steps = registration.get("step_map", {})
    rst_sha256 = registration.get("rst_sha256") or _sha256_file(rst)
    clearance = (post.get("clearance_3d") or {}).get("minimum", {}).get("clearance_mm")
    lc2 = (post.get("steps") or {}).get("LC2", {})
    mass = post.get("mass") or {}
    combined = summary.get("combined_response") or {}
    stress_combinations = summary.get("stress_combinations") or {}
    beam_down = (combined.get("beam_tip_down_mm") or {}).get("value")
    global_point = (lc2.get("points") or {}).get("global_worst", {})
    global_down = (-global_point.get("uy_mm") if global_point.get("uy_mm") is not None
                   else (combined.get("global_down_mm") or {}).get("value"))
    beam_usum = (combined.get("beam_usum_mm") or {}).get("value")
    global_usum = (global_point.get("usum_mm")
                   if global_point.get("usum_mm") is not None
                   else (combined.get("global_usum_mm") or {}).get("value"))
    supports = lc2.get("supports") or []
    support_rfy = [float(row["reactions"][1]) for row in supports
                   if isinstance(row, dict) and len(row.get("reactions", [])) > 1]
    lc2_stress_abc = {
        key: value.get("peak_mpa") for key, value in stress_combinations.items()
        if key in ("A", "B", "C") and isinstance(value, dict)
    }
    valid = bool(
        registration.get("status") == "ARCHIVED"
        and registration.get("ansys_errors") == 0
        and registration.get("ansys_warnings") == 0
        and len(steps) == 11
        and post.get("ok") is True
        and isinstance(post.get("clearance_3d"), dict)
        and receipt.get("case_pending") == 0
        and _safe_stat(rst) >= 16 * 1024 * 1024
    )
    return {
        "case_id": case_id,
        "present": True,
        "real_solve": True,
        "status": registration.get("status"),
        "valid_11_step": valid,
        "step_count": len(steps),
        "step_map": steps,
        "ansys_errors": registration.get("ansys_errors"),
        "ansys_warnings": registration.get("ansys_warnings"),
        "rst_bytes": _safe_stat(rst),
        "rst_sha256": rst_sha256,
        "archive": {
            "case_registered": receipt.get("case_registered"),
            "case_archived": receipt.get("case_archived"),
            "case_pending": receipt.get("case_pending"),
            "case_unconfirmed": receipt.get("case_unconfirmed"),
        },
        "brace_topology": _read_if(folder / "design.json").get("brace_topology") if (folder / "design.json").is_file() else None,
        "arm_angle_deg": _read_if(folder / "design.json").get("arm_angle_deg") if (folder / "design.json").is_file() else None,
        "n2_left": _read_if(folder / "design.json").get("n2_left") if (folder / "design.json").is_file() else None,
        "n2_right": _read_if(folder / "design.json").get("n2_right") if (folder / "design.json").is_file() else None,
        "half_bay_left": _read_if(folder / "design.json").get("half_bay_left") if (folder / "design.json").is_file() else None,
        "half_bay_right": _read_if(folder / "design.json").get("half_bay_right") if (folder / "design.json").is_file() else None,
        "cad_backend": registration.get("cad_backend", "apdl_concept"),
        "fidelity_tier": registration.get("fidelity_tier", "APDL_CONCEPT"),
        "engineering_release": False,
        "metrics": {
            "mass_kg": mass.get("fea_kg"),
            "clearance_3d_min_mm": clearance,
            "lc2_beam_uymin_mm": -beam_down if beam_down is not None else None,
            "lc2_global_uymin_mm": -global_down if global_down is not None else None,
            "lc2_usum_mm": beam_usum,
            "lc2_global_usum_mm": global_usum,
            "lc2_peak_stress_mpa": (lc2.get("ems") or {}).get("peak_mpa"),
            "lc2_stress_abc_mpa": lc2_stress_abc,
            "lc2_stress_abc_limits_mpa": {
                key: value.get("limit_mpa") for key, value in stress_combinations.items()
                if key in ("A", "B", "C") and isinstance(value, dict)
            },
            "lc7_max_mpa": summary.get("lc7_max"),
            "min_support_rfy_n": min(support_rfy) if support_rfy else summary.get("min_rfy_n"),
            "support_rfy_n": support_rfy,
            "max_force_error_n": post.get("max_force_error_n"),
            "max_moment_error_nmm": post.get("max_moment_error_nmm"),
            "max_ems_error_mpa": post.get("max_ems_error_mpa"),
            "max_abs_residual": post.get("max_abs_residual"),
        },
    }


def native_copy_record(tag: str) -> dict:
    """Read saved native evidence for one isolated copy."""
    folder = CAD_ROOT / tag
    evidence = folder / "placement_evidence"
    design = _read_if(folder / "design.json")
    section = _read_if(folder / "section_readback.json")
    diff = _read_if(folder / "interference_diff.json")
    ir = _read_if(evidence / "structure_ir.json")
    level1 = _read_if(evidence / "level1.json")
    level2 = _read_if(evidence / "edit_L2A" / "level2.json")
    mapping = _read_if(evidence / "mapping.json")
    feature = (ir or {}).get("features") or {}
    if not feature:
        metrology = _read_if(evidence / "adaptive_metrology.json") or {}
        feature = metrology.get("feature_recheck") or {}
    return {
        "tag": tag,
        "present": folder.is_dir(),
        "design_json": design is not None,
        "section_readback": section is not None,
        "section_count": section.get("count") if isinstance(section, dict) else None,
        "interference_diff": diff is not None,
        "interference_counts": (diff or {}).get("counts"),
        "structure_ir": ir is not None,
        "ir_sha256": (ir or {}).get("ir_sha256"),
        "red_errors": feature.get("red_errors", 0),
        "yellow_warnings": feature.get("yellow_warnings", 0),
        "rebuild_ok": feature.get("rebuild_ok", False),
        "level1_identity_verified": bool((level1 or {}).get("identity_verified")),
        "level2_passed": bool((level2 or {}).get("passed")),
        "mapping_status": (mapping or {}).get("status"),
        "mapping_changes": len((mapping or {}).get("changes", [])),
        "mapping_diagnostics": (mapping or {}).get("diagnostics", []),
        "cad_backend": "oem_native",
        "engineering_release": False,
    }


def native_evidence() -> dict:
    wall = native_copy_record("Wall6")
    partial = native_copy_record("Partial6")
    asym = native_copy_record("Asym56A")
    asym_probe = _read_if(CAD_ROOT / "Asym56A" / "placement_evidence" / "asym_probe.json") or {}
    asym_level1 = _read_if(CAD_ROOT / "Asym56A" / "placement_evidence" / "level1.json") or {}
    asym_level2 = _read_if(CAD_ROOT / "Asym56A" / "placement_evidence" / "edit_L2A" / "level2.json") or {}

    angle_rows = {}
    for name in ("Angle36D", "Angle42A"):
        probe = _read_if(CAD_ROOT / name / "placement_evidence" / "angle_probe.json") or {}
        diff = _read_if(CAD_ROOT / name / "placement_evidence" / "angle_linked_diff.json") or {}
        scan = _read_if(CAD_ROOT / name / "placement_evidence" / "angle_linked_interference.json") or {}
        feature_rows = [row.get("features", {}) for row in probe.get("changes", [])]
        angle_rows[name] = {
            "tag": name,
            "status": probe.get("status", "NOT_FOUND"),
            "target": probe.get("target"),
            "baseline_structural_angle_deg": probe.get("baseline_deg"),
            "tread_reference_angle_deg": probe.get("tread_reference_deg"),
            "red_errors": sum(len(row.get("red_errors", [])) for row in feature_rows),
            "yellow_warnings": sum(len(row.get("yellow_warnings", [])) for row in feature_rows),
            "linked_rebuild_scan_state": probe.get("scan_state"),
            "linked_interference_count": scan.get("count"),
            "linked_interference_volume_mm3": scan.get("total_vol_mm3"),
            "interference_diff_available": bool(diff),
            "saved_readback_angle_deg": probe.get("baseline_deg"),
            "cad_backend": "oem_native",
            "fidelity_tier": "NATIVE_PROBE_ONLY",
            "mapping_status": "MAPPING_REVIEW_REQUIRED",
            "engineering_release": False,
        }

    return {
        "probe": native_probe_status(CAD_ROOT),
        "copies": {name: native_copy_record(name) for name in
                    ("Base45", "Wall6", "Partial6", "Asym56A", "Angle36D", "Angle42A")},
        "asymmetric_native": {
            **asym,
            "replace_ok": asym_probe.get("replace_ok", False),
            "native_saved_reopen": bool(asym_probe.get("saved_sha256")),
            "mate_count": len(asym_probe.get("mates_saved", [])),
            "level1_identity_verified": asym_level1.get("identity_verified", False),
            "level1_one_to_one": asym_level1.get("one_to_one"),
            "level2_passed": asym_level2.get("passed", False),
            "cad_backend": "oem_native",
            "fidelity_tier": "NATIVE_LEVEL_1_2",
            "mapping_status": "MAPPING_REVIEW_REQUIRED",
            "rst_bound": False,
        },
        "positive_interactive": {
            "tag": "Wall6",
            "mapping_status": wall.get("mapping_status"),
            "saved_ir_present": wall.get("structure_ir"),
            "dimension_change_count": wall.get("mapping_changes"),
            "mapdl": mapdl_case_record("edit_wall6"),
            "cad_backend": "oem_native",
            "fidelity_tier": "NATIVE_LEVEL_1_2_READBACK",
            "engineering_release": False,
        },
        "negative_interactive": {
            "tag": "Partial6",
            "mapping_status": partial.get("mapping_status"),
            "diagnostics": partial.get("mapping_diagnostics"),
            "cad_backend": "oem_native",
            "fidelity_tier": "NATIVE_READBACK_REJECTED",
            "engineering_release": False,
        },
        "angle_probes": angle_rows,
    }


def render_2e_apdl_contract(design: dict) -> tuple[str, dict, dict]:
    """Render the existing ASCII 11-step APDL path with 2E metadata.

    The current verified mesh is symmetric.  When side-specific values differ,
    the returned metadata explicitly says that side geometry still requires a
    mapping review.  This prevents a symmetric control macro from being called
    a completed asymmetric solve.
    """
    from build_parametric_apdl import ApdlDesignParams, render_apdl_macro

    left_n2 = design["n2_left"]
    params = ApdlDesignParams(
        n1=design["n1"], n2=left_n2,
        upper_b=design["chord_mm"][0], upper_h=design["chord_mm"][1], upper_t=design["chord_mm"][2],
        lower_b=design["chord_mm"][0], lower_h=design["chord_mm"][1], lower_t=design["chord_mm"][2],
        web_t=design.get("web_t_mm", design["web_mm"]),
        col70_t=design.get("col70_t_mm", design["col70_mm"]),
        live_total_n=20000.0, wind_q_pa=125.0, wind_cx=1.30,
        p16_mode="perimeter_control", full_envelope=True, do_fatigue=0,
        measured_web_override=True, material_profile=design.get("material_profile"),
    )
    commands, meta = render_apdl_macro(params, layout_2e=design)
    if not commands.isascii() or len(meta["step_map"]) != 11:
        raise ValueError("2E APDL contract must be ASCII with 11 steps")
    if "SECDATA,UPPER_H,UPPER_B" not in commands or "SECDATA,LOWER_H,LOWER_B" not in commands:
        raise ValueError("2E APDL section order must remain H,B")
    meta = dict(meta, wave2e_convention_version="0A-2E",
                brace_topology=design["brace_topology"], n2_left=design["n2_left"],
                n2_right=design["n2_right"], arm_angle_deg=design["arm_angle_deg"])
    binding = {
        "ascii": True,
        "step_count": len(meta["step_map"]),
        "section_order": "H,B",
        "symmetric_control_mesh": design["n2_left"] == design["n2_right"]
        and not design["half_bay_left"] and not design["half_bay_right"],
        "side_specific_geometry_generated": True,
        "side_specific_geometry_bound": False,
        "cad_backend": "apdl_concept",
        "mapping_status": "MAPPING_REVIEW_REQUIRED",
    }
    return commands, meta, binding


def assemble_offline() -> dict:
    cases = design_cases()
    control = control_case_readback()
    topology_run_ids = {
        "standard": "frame_standard",
        "FRXFR": "verified_frxfr",
        "K_BRACE": "verified_k_brace",
        "X_BRACE": "verified_x_brace",
    }
    topology = {}
    for name in TOPOLOGIES:
        row = topology_audit(name, 6)
        run = mapdl_case_record(topology_run_ids[name])
        row["mapdl"] = run
        row["apdl_concept"] = True
        row["cad_backend"] = "apdl_concept"
        row["fidelity_tier"] = "APDL_CONCEPT"
        topology[name] = row
    case_run_ids = {
        "asymmetric_half_x": "asym_half_x_36_clean_r11_2e",
        "angle_36": "angle_36_steep_2e",
        "angle_42": "angle_42_steep_p17_6mm_r4_2e",
        "wide_flat_36_control": "angle_36_wide_flat_collision_2e",
    }
    case_rows = {}
    for name, design in cases.items():
        _, meta, apdl_binding = render_2e_apdl_contract(design)
        run = mapdl_case_record(case_run_ids[name])
        case_rows[name] = {
            "design": design,
            "design_sha256": _design_hash(design),
            "mapping": mapping_layers(design),
            "clearance_screen": controlled_clearance_screen(design),
            "cad_backend": "apdl_concept",
            "fidelity_tier": "APDL_CONCEPT",
            "mapdl": {
                "requested": True,
                "real_solve": run.get("valid_11_step", False),
                "step_count": run.get("step_count", 0),
                "rst_bound": run.get("valid_11_step", False),
                "macro_binding": apdl_binding,
                "macro_metadata": {"brace_topology": meta["brace_topology"],
                                   "n2_left": meta["n2_left"], "n2_right": meta["n2_right"],
                                   "arm_angle_deg": meta["arm_angle_deg"]},
                "run": run,
                "reason": "Bound to the saved E-drive RST only when valid_11_step is true",
            },
        }
    native = native_evidence()
    run_rows = [row["mapdl"]["run"] for row in case_rows.values()]
    run_rows.extend(row["mapdl"] for row in topology.values())
    valid_runs = [row for row in run_rows if row.get("valid_11_step")]
    pending = [row.get("archive", {}).get("case_pending") for row in valid_runs]
    deprecated_ids = (
        "asym_half_x_36_p11beamnearest3_2e",
        "angle_36_p11beamnearest3_2e",
        "angle_42_p11beamnearest3_2e",
    )
    deprecated_diagnostics = {}
    for case_id in deprecated_ids:
        row = mapdl_case_record(case_id)
        row["deprecated"] = True
        row["diagnostic_status"] = "DEPRECATED_DIAGNOSTIC"
        row["reason"] = "Retained as the independent 2E defect record. It is excluded from positive-case acceptance."
        deprecated_diagnostics[case_id] = row
    return {
        "convention_version": CONVENTION_VERSION,
        "study": STUDY,
        "repository": str(REPO),
        "branch": "feature-intelligent-design-v3",
        "baseline_head": "0c66d00f95a0aa518bd96455701c2b86536b468d",
        "engineering_release": False,
        "whole_vehicle_verified": False,
        "scope": {
            "wave": 2,
            "batch": "2E",
            "wave3": False,
            "description": "左右独立非对称桁架、610 mm 半节、受控腹杆拓扑、30-45 度变倾角",
        },
        "boundary_audit": boundary_audit(),
        "blindzone_reassessment": blindzone_reassessment(),
        "topology": topology,
        "cases": case_rows,
        "deprecated_diagnostics": deprecated_diagnostics,
        "control_case": control,
        "solidworks": {"cad_root": str(CAD_ROOT), **native},
        "archive": {
            "runs_root": str(RUNS_ROOT / STUDY),
            "wlb_target": r"F:\ANSYS_Archive\Auto",
            "valid_2e_large_results": len(valid_runs),
            "control_large_results": 1 if control and control.get("status") == "ARCHIVED" else 0,
            "pending": sum(value or 0 for value in pending),
            "case_records": run_rows,
            "status": "2E_CASES_ARCHIVED" if valid_runs else "2E_CASES_INCOMPLETE",
            "reason": "Counts are derived from the saved registration and archive receipts. Global storage status is checked separately before release.",
        },
        "validation": {
            "offline_only": True,
            "apdl_ascii_contract": True,
            "section_order": "H,B",
            "six_dof_force_limit_n": 0.01,
            "six_dof_moment_limit_nmm": 2.0,
            "load": {"rated_load_kn": 20.0, "wind_q_pa": 125.0, "wind_cx": 1.30,
                     "bearing_mm": 40.0, "full_envelope_steps": 11},
        },
    }

