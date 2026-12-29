"""Diagnostic vocabulary shared by the offline search and prospective trials.

No archived trial, model response or future bridge is consulted. The primary
regime prioritizes loss of clearance or support, then fabrication and dynamics.
"""
from __future__ import annotations

from math import isfinite

REGIMES = ("z_broadband_resonance", "dfm_weld_angle", "negative_reaction", "stress_buckling", "clash")


def failure_regimes(row):
    """Accept a measured Blind24 row or the equivalent facade evidence."""
    m = row.get("metrics", row)
    ratios = row.get("ratios", {})
    flags = row.get("hard_gates", row.get("flags", {}))
    dfm = row.get("dfm_audit", {})
    issues = {str(x).lower() for x in row.get("failures", ())}
    found = []

    def above(*channels):
        return any(ratios.get(k, 0) > 1 for k in channels)

    def failed(*names):
        return bool(issues.intersection(names)) or any(flags.get(k) is False for k in names)

    if (failed("clash", "clash_guard", "zero_clash", "loaded_clearance", "clearance")
            or row.get("zero_clash") is False or m.get("min_clearance_mm", 0) < 0):
        found.append("clash")
    if (failed("negative_rail_reaction", "negative_reaction", "rail", "seat", "rail_seat_overturning",
               "overturn", "overload", "park", "reactions_and_overturning")
            or above("rail", "seat", "overturn", "overload", "park")
            or m.get("rail_kn", 6) < 6 or m.get("seat_kn", 1) <= 0
            or m.get("k_nom", 1.55) < (1.55 if row.get("span_mm") == 16410 else 1.5)
            or m.get("k_105", 1.5) < 1.5 or m.get("k_park", 1.25) < 1.25):
        found.append("negative_reaction")
    if (failed("dfm_weld_angle", "weld_angle", "dfm", "dfm_logistics")
            or dfm.get("min_weld_angle_deg", m.get("weld_angle_deg", 30)) < 30):
        found.append("dfm_weld_angle")
    if (failed("z_broadband_resonance", "frf_z", "broadband_z") or above("FRF_Z")
            or m.get("broadband_z_acc_2pct", m.get("acc_z", 0)) > 6):
        found.append("z_broadband_resonance")
    lam = m.get("buckling_lambda", m.get("lambda_cr"))
    if (failed("stress_or_buckling", "stress_buckling", "stress", "strength", "buckling",
               "strength_util>0.90", "arm", "bay", "walking_floor", "stability")
            or "signed_buckling" in issues or above("buckling", "strength", "stress", "arm", "bay")
            or m.get("strength_util", m.get("peak_util", 0)) > .90
            or m.get("max_stress_mpa", m.get("stress_mpa", 0)) > 250
            or (lam is not None and (not isfinite(lam) or lam < 2.2))):
        found.append("stress_buckling")
    return tuple(found)


def classify_failure(row):
    detected = failure_regimes(row)
    if detected:
        return detected[0]
    return "feasible" if row.get("verified", row.get("hard_gates_passed")) is True else "other"


def recovery_moves(regime):
    """Named, executable T3 rewrites, common to each diagnostic policy."""
    if regime == "z_broadband_resonance":
        yield "z_anti_sway", ("portal_stays_spatial_xz", "stay_section_40x40x4",
                              "sway_zones_all", "sway_12", "bottom_zones_all", "tie_100")
        yield "z_anti_sway", ("portal_stays_longitudinal_z", "stay_section_60x60x5",
                              "sway_zones_all", "bottom_all", "tie_80", "web_topology_x_brace")
    elif regime == "y_broadband_resonance":
        yield "y_portal_stiffening", ("portal_stays_spatial_xz", "leg_120", "outer_120", "web_8")
        yield "y_portal_stiffening", ("framing_fish_belly", "root_depth_delta_180", "leg_140", "tie_100")
    elif regime == "dfm_weld_angle":
        # Change the actual slope-transition bay load path, retaining the boarding geometry.
        yield "elbow_bay_dfm", ("web_topology_warren", "framing_portal_straight",
                                "root_depth_delta_0", "portal_stays_spatial_xz")
        yield "elbow_bay_dfm", ("web_topology_k_x_w", "framing_haunched_root",
                                "root_depth_delta_180", "root_140", "web_4")
    elif regime == "negative_reaction":
        yield "rail_load_redistribution", ("seat_10", "mid_140", "leg_120", "outer_100")
        yield "rail_load_redistribution", ("seat_25", "root_160", "mid_120", "leg_140")
    elif regime == "stress_buckling":
        yield "reinforce_chords", ("root_160", "mid_120", "leg_120", "web_8")
        yield "reinforce_chords", ("root_180", "mid_140", "leg_140", "web_topology_x_brace")
    elif regime == "clash":
        yield "clear_conflict", ("portal_stays_none", "web_topology_warren", "leg_100", "tie_60")
        yield "clear_conflict", ("portal_stays_longitudinal_z", "stay_section_20x20x2", "outer_100")
