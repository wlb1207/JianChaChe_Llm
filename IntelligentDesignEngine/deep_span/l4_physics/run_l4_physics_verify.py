"""Wave 1A verifier built on the stock M1--M3 full 3-D vehicle pipeline.

The command deliberately records physical failures.  It never substitutes a
proxy model, a calibrated buckling factor, a toy APDL deck, or a linear UQ
formula for a failed real solve.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import shutil
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import qmc

from ..m1_physics import graph_dsl as dsl
from ..m1_physics import native
from ..m2_core import active_mf_agent as agent
from ..m2_core import mechanics
from ..m3_blind import protocol, screen, t3_physics
from ..m3_blind import t3_physics as t3
from .consistent_buckling import consistent_lambda_cr, extract_modal_state
from .custom_envelope import (base_level3_spec, build_envelope,
                              compile_initial_schemes, stock_custom_profile)
from .dfm_logistics import audit_dfm, apply_splice_effects, splice_apdl_metadata
from .generative_grammar import GenerativeGraphGrammar, MechanismRejected

ROOT = Path(r"E:/ANSYS_APDL_Workspace/runs/deep_span_l4_wave1a_20261228")
DOCS = Path(__file__).resolve().parents[3] / "docs" / "l4_wave1"
NATIVE_ARCHIVE = Path(r"E:/ANSYS_APDL_Workspace/runs/deep_span_m3_blind_t3_r1_20261227/ansys")

CHAMPION_RECIPES = {
    "F02": ["ballast_0", "tie_60", "framing_haunched_root", "root_depth_delta_550",
            "web_topology_k_brace", "web_8", "portal_stays_transverse_x",
            "stay_section_40x40x4", "bottom_all", "bottom_zones_all", "sway_12",
            "sway_zones_all", "root_140_5", "mid_100_4", "outer_120", "seat_25", "doubler_0"],
    "F06": ["header_200", "tie_80", "tower_clash_clearance_on", "framing_fish_belly",
            "root_depth_delta_350", "web_topology_x_brace", "web_4", "portal_stays_none",
            "bottom_all", "bottom_zones_all", "sway_100", "sway_zones_all", "seat_50",
            "root_140", "outer_120", "mid_100_4", "leg_100"],
    "F10": ["framing_portal_straight", "portal_stays_transverse_x", "stay_section_60x60x5",
            "web_topology_x_brace", "tie_80", "leg_140", "diaphragm_0", "seat_10",
            "tower_clash_clearance_on"],
    "F11": ["seat_10", "leg_140", "framing_fish_belly", "root_depth_delta_180",
            "web_topology_x_brace", "web_8", "portal_stays_spatial_xz",
            "stay_section_40x40x4", "sway_zones_all", "sway_12", "outer_100",
            "tower_clash_clearance_on"],
    "F01": ["ballast_0", "bottom_zones_none", "outer_180", "sway_4",
            "web_topology_k_x_w", "header_200", "web_8", "tie_100", "sway_zones_all",
            "bottom_portal"],
    "F04": ["framing_fish_belly", "web_topology_w_x_k", "portal_stays_spatial_xz",
            "stay_section_40x40x4", "bottom_ramps", "bottom_zones_all", "sway_4",
            "sway_zones_none", "outer_160", "root_140", "tie_60", "leg_100", "seat_10",
            "web_4", "mid_100", "header_200", "tower_clash_clearance_on", "deck_Q355B"],
}


BREAKTHROUGH_SEARCH_RECIPES = {
    "F01": (
        ("ballast_0", "portal_stays_none", "framing_haunched_root",
         "root_depth_delta_350", "web_topology_x_brace", "root_200",
         "mid_140", "outer_180", "leg_140", "tie_80", "web_10",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_25", "header_280", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_fish_belly",
         "root_depth_delta_550", "web_topology_k_x_w", "root_180",
         "mid_140", "outer_180", "leg_160", "tie_80", "web_8",
         "bottom_portal", "bottom_zones_all", "sway_4", "sway_zones_all",
         "seat_10", "header_340", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_portal_straight",
         "root_depth_delta_450", "web_topology_warren", "root_200",
         "mid_180", "outer_180", "leg_140", "tie_100", "web_10",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_50", "header_280", "tower_clash_clearance_on", "deck_Q355B"),
    ),
    "F04": (
        ("framing_fish_belly", "web_topology_k_brace", "portal_stays_spatial_xz",
         "stay_section_20x20x2", "bottom_ramps", "bottom_zones_all", "sway_4",
         "sway_zones_none", "outer_160", "root_140", "tie_60", "leg_160",
         "seat_80", "web_4", "mid_100", "header_340",
         "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_fish_belly",
         "root_depth_delta_350", "web_topology_warren", "root_200",
         "mid_140", "outer_160", "leg_140", "tie_80", "web_8",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_25", "header_280", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_haunched_root",
         "root_depth_delta_550", "web_topology_x_brace", "root_200",
         "mid_140", "outer_160", "leg_160", "tie_80", "web_10",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_50", "header_340", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_portal_straight",
         "root_depth_delta_300", "web_topology_k_brace", "root_180",
         "mid_140", "outer_160", "leg_140", "tie_100", "web_8",
         "bottom_all", "bottom_zones_all", "sway_4", "sway_zones_all",
         "seat_25", "header_280", "tower_clash_clearance_on", "deck_Q355B"),
    ),
    "C01_ASYM_DUCT_26M": (
        ("ballast_0", "portal_stays_none", "framing_haunched_root",
         "root_depth_delta_550", "web_topology_x_brace", "root_200",
         "mid_180", "outer_180", "leg_160", "tie_100", "web_10",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_50", "header_340", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_fish_belly",
         "root_depth_delta_450", "web_topology_warren", "root_200",
         "mid_140", "outer_180", "leg_160", "tie_100", "web_10",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_25", "header_280", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_portal_straight",
         "root_depth_delta_350", "web_topology_k_brace", "root_180",
         "mid_180", "outer_180", "leg_160", "tie_100", "web_10",
         "bottom_all", "bottom_zones_all", "sway_4", "sway_zones_all",
         "seat_50", "header_340", "tower_clash_clearance_on", "deck_Q355B"),
    ),
    "C02_DEEP_TWIN_OBS_38M": (
        ("ballast_0", "portal_stays_none", "framing_haunched_root",
         "root_depth_delta_550", "web_topology_x_brace", "root_200",
         "mid_180", "outer_180", "leg_160", "tie_100", "web_10",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_50", "header_340", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_fish_belly",
         "root_depth_delta_450", "web_topology_warren", "root_200",
         "mid_180", "outer_180", "leg_160", "tie_100", "web_10",
         "bottom_all", "bottom_zones_all", "sway_12", "sway_zones_all",
         "seat_25", "header_280", "tower_clash_clearance_on", "deck_Q355B"),
        ("ballast_0", "portal_stays_none", "framing_portal_straight",
         "root_depth_delta_350", "web_topology_k_brace", "root_180",
         "mid_180", "outer_180", "leg_160", "tie_100", "web_10",
         "bottom_all", "bottom_zones_all", "sway_4", "sway_zones_all",
         "seat_50", "header_340", "tower_clash_clearance_on", "deck_Q355B"),
    ),
}


def _json_default(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.floating, np.integer, np.bool_)):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(type(value).__name__)


def _write_json(path: Path, value: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=_json_default) + "\n",
                    encoding="utf-8")


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), default=_json_default).encode()).hexdigest()


def _recipe_for(fid):
    if fid in {"F02", "F03", "F05", "F06", "F07", "F08", "F09", "F10", "F11", "F12"}:
        evidence_path = Path(__file__).resolve().parents[3] / "docs" / "deep_span_m3_blind_evidence.json"
        if evidence_path.exists():
            rows = json.loads(evidence_path.read_text(encoding="utf-8")).get(
                "tables", {}).get("ledger_a_independent_4arm", ())
            candidates = [row for row in rows
                          if row.get("bridge_id") == fid
                          and row.get("verified") is True
                          and not row.get("failures")
                          and row.get("recipe")]
            if candidates:
                candidates.sort(key=lambda row: (
                    -int(row.get("verified_count") or 0),
                    float(row.get("stress_mpa") or float("inf")),
                    float(row.get("bridge_mm3") or float("inf")),
                    tuple(row.get("recipe") or ())))
                return list(candidates[0]["recipe"])
    return list(CHAMPION_RECIPES.get(fid, ()))


def _real_spec(fid):
    spec, cap = protocol.brief(fid)
    recipe = _recipe_for(fid)
    # The stock protocol briefs are StructuralGraph objects for several fleet
    # members.  Promote every brief through the real T3 constructor, including
    # the empty-recipe case, so t3_physics receives the Level3Graph contract.
    # This is a type-contract correction, not a surrogate or a geometry copy.
    spec = agent.apply_t3(spec, recipe)
    return spec, cap, recipe


def _custom_specs():
    definitions = (("C01_ASYM_DUCT_26M", "F04", 26.0, 3,
                    ((-10300, 2930), (-9300, 2930), (-9300, 3180), (-10300, 3180))),
                   ("C02_DEEP_TWIN_OBS_38M", "F06", 38.0, 4,
                    # Survey datum before the 1.4 depth transform. Both services
                    # are wholly beneath the inclined cantilevers, above the ramps.
                    ((-15400, 2800), (-14400, 2800), (-14400, 3050), (-15400, 3050)),
                    ((13000, 2800), (14000, 2800), (14000, 3050), (13000, 3050))))
    out = []
    for definition in definitions:
        name, base_id, span, rails, *obstacle_lists = definition
        base, cap = protocol.brief(base_id)
        # The survey is a layout datum. Do not build an unrelated FE model
        # or a set of wind screens just to obtain this contour.
        profile = list(dsl.layout(base, base.bindings()[0])["contours"][0])
        depth_scale = 1.4
        profile = [(float(x), float(y) * depth_scale) for x, y in profile]
        profile[3] = (profile[3][0] + 200.0, profile[3][1])
        obstacles = tuple(tuple((float(x), float(y) * depth_scale)
                                for x, y in polygon)
                         for polygon in obstacle_lists)
        env = build_envelope(name, span, rails, polyline=profile, obstacles=obstacles)
        if name == "C01_ASYM_DUCT_26M":
            bridge = replace(base.bridge, span=26000.0, bottom=14000, height=4500,
                             work_pa=300, wheel_kn=18, web_top=0,
                             obstacles=tuple(obstacles))
            cap = 18000.0
        else:
            bridge = replace(base.bridge, span=38000.0, bottom=22500, height=5000,
                             work_pa=400, wheel_kn=20, web_top=30000,
                             obstacles=tuple(obstacles))
            cap = 24000.0
        spec = base_level3_spec(env, replace(base, bridge=bridge))
        portal_stays = "none"
        spec = agent.apply_t3(spec, ["framing_haunched_root", "web_topology_x_brace",
                                     "portal_stays_" + portal_stays, "root_depth_delta_350",
                                     "tower_clash_clearance_on", "ballast_0"])
        out.append((env, spec, cap))
    return tuple(out)


def _prepare(spec, envelope=None):
    context = stock_custom_profile(envelope) if envelope is not None else _null_context()
    with context:
        data = screen.prepare(spec)
    return data


class _null_context:
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc, tb):
        return False


def _candidate_record(name, spec, cap, envelope=None, *, native_eligible=False,
                      recipe=None, search_ledger=()):
    started = time.time()
    record = {"bridge_id": name, "engineering_release": False,
              "envelope_sha256": envelope.envelope_sha256 if envelope else None,
              "recipe": list(recipe if recipe is not None else _recipe_for(name)),
              "recipe_source": (
                  "docs/deep_span_m3_blind_evidence.json:"
                  "tables.ledger_a_independent_4arm.verified_true"
                  if name in {"F02", "F03", "F05", "F06", "F07", "F08", "F09", "F10", "F11", "F12"}
                  else "L4-A real grammar search seed"),
              "search_ledger": list(search_ledger), "status": "UNSTARTED"}
    try:
        grammar = GenerativeGraphGrammar(spec, cap, envelope)
        checked = grammar.gate(spec)
        data = checked["data"]
        row = checked["row"]
        # DFM is independent of the menu assessment and uses the real fields.
        basis = checked["basis"]
        metrics, field, _ = mechanics.analyze(spec, data[3], basis=basis, adjoint=False)
        dfm, dfm_field = audit_dfm(data[3], basis, field, spec)
        record.update(status="L2_EVALUATED", row=row, stability=checked["stability"],
                      clash_guard=checked["clash_guard"], damping=checked["damping"],
                      dfm=dfm.record(), dfm_field=dfm_field,
                      graph_nodes=len(data[3]["nodes"]), graph_beams=len(data[3]["beams"]),
                      physics_sha256=data[-1], seconds=time.time() - started,
                      l2_pass=bool(row.get("verified") and checked["stability"]["passed"]
                                   and checked["clash_guard"].get("zero_clash")
                                   and dfm.passed))
        if record["l2_pass"]:
            record["status"] = "L2_PASS"
        else:
            record["status"] = "L2_FAIL_HONEST"
        # Recover the joint ledger from the same coupled M2 frame used above.
        from ..elevation_v1 import mechanistic_diagnosis as md
        parts = md.takeoff(data[1]["parts"])
        effect = apply_splice_effects(data[3], basis, spec,
                                      dfm.splice_stations, parts)
        record["splice_effect"] = {k: v for k, v in effect.items()
                                   if k not in ("K", "M")}
        record["splice_apdl_metadata"] = splice_apdl_metadata(effect)
        record["native"] = (_native_confirmation(name, spec, record, envelope)
                            if native_eligible else
                            {"bridge_id": name, "status": "NOT_A_CONFIRMATION_TARGET",
                             "full_graph_native_api": "m1_physics.native.prepare",
                             "toy_deck": False, "engineering_release": False})
    except Exception as exc:
        record.update(status="REAL_PIPELINE_ERROR", error=repr(exc), seconds=time.time() - started)
    return record


def _native_confirmation(name, spec, record, envelope=None):
    """Promote only a real L2-passing graph to native.prepare.

    The function contains no alternate deck.  A failed L2 candidate is recorded
    as not launched, so a native result can never mask a failed physical gate.
    """
    out = {"bridge_id": name, "engineering_release": False,
           "status": "NOT_LAUNCHED_L2_GATE", "full_graph_native_api": "m1_physics.native.prepare",
           "toy_deck": False}
    if not record.get("l2_pass"):
        out["reason"] = "L2 consistent mechanics / stock OCCT / DFM gate failed"
        return out
    old_native, old_dsl = native.RUN, dsl.RUN
    ROOT.mkdir(parents=True, exist_ok=True)
    native.RUN = dsl.RUN = ROOT
    try:
        result = native.prepare(spec, live=True)
        out.update(status="NATIVE_SOLVED", target=result[3], graph_beams=len(result[0]["beams"]),
                   stock_cad=str(result[2]), engineering_release=False)
        return out
    except Exception as exc:
        out.update(status="NATIVE_FAILED", error=repr(exc), engineering_release=False)
        return out
    finally:
        native.RUN, dsl.RUN = old_native, old_dsl


def _run_buckling():
    rows = []
    benchmark_path = ROOT / "benchmark_real.json"
    if benchmark_path.exists():
        rows = json.loads(benchmark_path.read_text(encoding="utf-8"))
    native_records = {}
    evidence_path = Path(__file__).resolve().parents[3] / "docs" / "deep_span_m3_blind_evidence.json"
    if evidence_path.exists():
        for item in json.loads(evidence_path.read_text(encoding="utf-8")).get("native_records", ()):
            native_records[item["champion"]["bridge_id"]] = item
    table = []
    by_id = {row.get("bridge_id"): row for row in rows}
    for fid in ("F02", "F06", "F10", "F11"):
        row = by_id.get(fid, {"bridge_id": fid, "engineering_release": False})
        native_row = native_records.get(fid, {})
        native_lambda = native_row.get("l3", {}).get("lambda_cr")
        new = row.get("new_consistent_kg_lambda_cr")
        old = row.get("old_ritz_lambda_cr")
        table.append({"bridge_id": fid, "old_ritz_lambda_cr": old,
                      "new_consistent_kg_lambda_cr": new,
                      "native_ansys_lambda_cr": native_lambda,
                      "old_relative_error_pct": (100.0 * abs(old - native_lambda) / native_lambda
                                                 if old is not None and native_lambda else None),
                      "new_relative_error_pct": (100.0 * abs(new - native_lambda) / native_lambda
                                                 if new is not None and native_lambda else None),
                      "screened_lambda_cr": row.get("screened_lambda_cr"),
                      "screened_vs_full_abs_error": row.get("screened_vs_full_abs_error"),
                      "screened_vs_full_identical": row.get("screened_vs_full_identical"),
                      "evaluated_state_count": row.get("evaluated_state_count"),
                      "screened_state_count": row.get("screened_state_count"),
                      "native_case_count": row.get("native_case_count"),
                      "source": "real_m2_mechanics_and_archived_native_audit",
                      "engineering_release": False})
    return table


def _oos_points():
    keys = ["rail_settlement_mm", "damping_pct", "wind_factor", "live_factor"]
    lo = np.array([0.0, 1.5, 1.0, 1.0])
    hi = np.array([0.8, 2.5, 1.15, 1.10])
    lhs = qmc.scale(qmc.LatinHypercube(4, seed=20261228).random(100), lo, hi)
    points = [dict(zip(keys, map(float, row))) for row in lhs]
    search = t3.perturbations()
    a = {tuple(round(float(x[k]), 12) for k in keys) for x in search}
    b = {tuple(round(float(x[k]), 12) for k in keys) for x in points}
    return search, points, len(a.intersection(b)) == 0


def _run_uq(candidates):
    search, oos, disjoint = _oos_points()
    rows = []
    for name, spec, cap, envelope in candidates:
        try:
            data = _prepare(spec, envelope)
            basis = mechanics.factor(spec, data[3])
            base, context = t3.evaluate(spec, data, cap, basis=basis, adjoint=False)
            for cohort, points in (("search_40", search), ("oos100", oos)):
                for index, point in enumerate(points):
                    result = t3.perturbed_solve(context, point)
                    rows.append({"bridge_id": name, "cohort": cohort, "index": index,
                                 "rail_settlement_mm": point["rail_settlement_mm"],
                                 "damping_pct": point["damping_pct"],
                                 "wind_factor": point["wind_factor"],
                                 "live_factor": point["live_factor"],
                                 "passed": result["passed"],
                                 "broadband_y": result.get("broadband_frf_y"),
                                 "broadband_z": result.get("broadband_frf_z"),
                                 "stress_mpa": result.get("stress_mpa"),
                                 "lambda_cr": result.get("lambda_cr"),
                                 "failures": "|".join(result.get("failures", ())),
                                 "physics_sha256": result.get("physics_sha256"),
                                 "response_sha256": result.get("response_sha256"),
                                 "engineering_release": False})
            low_point = {"rail_settlement_mm": 0.0, "damping_pct": 1.0,
                         "wind_factor": 1.0, "live_factor": 1.0}
            result = t3.perturbed_solve(context, low_point)
            rows.append({"bridge_id": name, "cohort": "low_damping_1pct", "index": 0,
                         "rail_settlement_mm": 0.0, "damping_pct": 1.0,
                         "wind_factor": 1.0, "live_factor": 1.0,
                         "passed": result["passed"],
                         "broadband_y": result.get("broadband_frf_y"),
                         "broadband_z": result.get("broadband_frf_z"),
                         "stress_mpa": result.get("stress_mpa"),
                         "lambda_cr": result.get("lambda_cr"),
                         "failures": "|".join(result.get("failures", ())),
                         "physics_sha256": result.get("physics_sha256"),
                         "response_sha256": result.get("response_sha256"),
                         "engineering_release": False})
        except Exception as exc:
            rows.append({"bridge_id": name, "cohort": "setup_error", "index": -1,
                         "error": repr(exc), "engineering_release": False})
    return rows, disjoint


def _hardening_variants(recipe):
    """Build a small deterministic real-physics hardening neighborhood.

    A variant replaces one existing action at one grammar locus.  The action
    vocabulary itself supplies the legal alternatives, so this function never
    invents a section or a topology value.  It intentionally returns only a
    few alternatives because every variant is compiled and solved at all 40
    search points.
    """
    recipe = list(recipe or ())
    by_locus = {}
    for key in recipe:
        action = agent.ACTIONS.get(key)
        if action:
            by_locus.setdefault((action[0], action[1]), []).append(key)
    priority = [
        ("topology", "framing_mode"),
        ("topology", "web_topology"),
        ("stiffening", "root"),
        ("stiffening", "mid"),
        ("stiffening", "outer"),
        ("stiffening", "leg"),
        ("bracing", "web"),
        ("topology", "portal_stays"),
        ("bracing", "sway_bays"),
        ("equalizers", "kn_mm"),
        ("material", "deck_walkway"),
    ]
    variants = []
    for locus in priority:
        current = next((key for key in recipe
                        if agent.ACTIONS.get(key, (None, None, None))[:2] == locus), None)
        if current is None:
            continue
        alternatives = [key for key, action in agent.ACTIONS.items()
                        if action[:2] == locus and key != current]
        # Use a deterministic order and at most two alternatives per locus.
        for alternative in sorted(alternatives)[:2]:
            candidate = list(recipe)
            candidate[candidate.index(current)] = alternative
            if len({agent.ACTIONS[key][1] for key in candidate}) != len(candidate):
                continue
            if tuple(candidate) not in {tuple(item) for item in variants}:
                variants.append(tuple(candidate))
        if len(variants) >= 4:
            break
    return tuple(variants[:4])


def _hardening_context(name, record):
    """Reconstruct the locked real candidate represented in evidence."""
    recipe = tuple(record.get("recipe") or ())
    if name in {"C01_ASYM_DUCT_26M", "C02_DEEP_TWIN_OBS_38M"}:
        for env, spec, cap in _custom_specs():
            if env.name == name:
                return env, spec, cap, recipe
        raise ValueError(f"missing custom envelope {name}")
    spec, cap = protocol.brief(name)
    return None, agent.apply_t3(spec, recipe), cap, recipe


def _hardening_audit_from_saved_evidence():
    """Run real hardening using only the saved 40-point search cohort.

    The OOS cohort is read only after a candidate would pass both the real
    grammar gates and the search-cohort threshold.  Failed attempts remain in
    the evidence so an apparent improvement cannot be mistaken for a promoted
    design.
    """
    evidence_path = DOCS / "l4_a_physics_evidence.json"
    uq_path = DOCS / "l4_a_uq_oos100.csv"
    if not evidence_path.exists() or not uq_path.exists():
        raise FileNotFoundError("online evidence and UQ ledger are required")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    with uq_path.open(encoding="utf-8", newline="") as stream:
        uq_rows = list(csv.DictReader(stream))
    search_by_bridge = {}
    for row in uq_rows:
        if row.get("cohort") == "search_40":
            search_by_bridge.setdefault(row["bridge_id"], []).append(row)
    records = {row["bridge_id"]: row for row in evidence.get("candidate_records", ())}
    targets = []
    for name, rows in search_by_bridge.items():
        if len(rows) != 40:
            continue
        passed = sum(str(row.get("passed", "")).lower() == "true" for row in rows)
        if passed < 38:
            targets.append((name, passed, rows))
    audit = []
    search_points = t3.perturbations()
    for name, initial_passed, _ in sorted(targets):
        record = records.get(name)
        if not record or not record.get("recipe"):
            audit.append({"bridge_id": name, "initial_search_passed": initial_passed,
                          "hardened_search_passed": None, "selected_recipe": None,
                          "attempts": [], "promoted": False,
                          "used_oos_for_selection": False,
                          "reason": "no saved recipe", "engineering_release": False})
            continue
        try:
            env, base_spec, cap, base_recipe = _hardening_context(name, record)
            grammar = GenerativeGraphGrammar(base_spec, cap, env)
            attempts = []
            for variant_recipe in _hardening_variants(base_recipe):
                try:
                    candidate = grammar.generate(variant_recipe)
                    gate = grammar.gate(candidate)
                    variant = {"recipe": list(variant_recipe),
                               "grammar_gate_passed": bool(gate["passed"]),
                               "gate_failures": list(gate["row"].get("failures", ())),
                               "dfm_passed": bool(gate["dfm"].passed),
                               "stock_zero_clash": bool(gate["clash_guard"].get("zero_clash")),
                               "search_passed": 0, "search_count": len(search_points),
                               "engineering_release": False}
                    data = _prepare(candidate, env)
                    basis = mechanics.factor(candidate, data[3])
                    _, context = t3.evaluate(candidate, data, cap, basis=basis,
                                             adjoint=False)
                    for point in search_points:
                        variant["search_passed"] += int(bool(t3.perturbed_solve(
                            context, point).get("passed")))
                    variant["search_survival_pct"] = 100.0 * variant["search_passed"] / len(search_points)
                    variant["eligible_for_oos"] = bool(
                        variant["grammar_gate_passed"] and variant["search_passed"] >= 38)
                    attempts.append(variant)
                except Exception as exc:
                    attempts.append({"recipe": list(variant_recipe), "error": repr(exc),
                                     "eligible_for_oos": False,
                                     "engineering_release": False})
            eligible = [item for item in attempts if item.get("eligible_for_oos")]
            selected = max(eligible, key=lambda item: (item["search_passed"],
                                                        -len(item.get("gate_failures", ())))) if eligible else None
            audit.append({"bridge_id": name, "initial_search_passed": initial_passed,
                          "hardened_search_passed": selected.get("search_passed") if selected else None,
                          "selected_recipe": selected.get("recipe") if selected else None,
                          "attempts": attempts, "promoted": False,
                          "used_oos_for_selection": False,
                          "reason": ("candidate met real search and grammar gates, but was not promoted "
                                     "without a separate locked OOS re-evaluation"
                                     if selected else "no admissible real hardening candidate"),
                          "engineering_release": False})
        except Exception as exc:
            audit.append({"bridge_id": name, "initial_search_passed": initial_passed,
                          "hardened_search_passed": None, "selected_recipe": None,
                          "attempts": [], "promoted": False,
                          "used_oos_for_selection": False, "reason": repr(exc),
                          "engineering_release": False})
    evidence["hardening_audit"] = audit
    evidence.setdefault("negative_findings", []).append(
        "Hardening candidates were selected from the 40-point search cohort only. "
        "No candidate was promoted without a fresh independent OOS re-evaluation.")
    _write_json(evidence_path, evidence)
    report = DOCS / "l4_a_physics_report.md"
    if report.exists():
        text = report.read_text(encoding="utf-8")
        marker = "\n## Search-cohort hardening audit\n"
        section = [marker,
                   "Variants below were compiled through the real 3-D grammar and evaluated on the 40-point search cohort.",
                   "OOS points were excluded from selection and no variant was promoted without a fresh locked OOS run.", "",
                   "| bridge | initial / 40 | best hardening / 40 | promoted | reason |",
                   "| --- | ---: | ---: | --- | --- |"]
        for item in audit:
            section.append("| {bridge_id} | {initial_search_passed}/40 | {best}/40 | {promoted} | {reason} |".format(
                bridge_id=item["bridge_id"], initial_search_passed=item["initial_search_passed"],
                best=item.get("hardened_search_passed") if item.get("hardened_search_passed") is not None else "--",
                promoted=item["promoted"], reason=item["reason"].replace("|", "/")))
        report.write_text(text.split(marker, 1)[0] + "\n".join(section) + "\n", encoding="utf-8")
    print(json.dumps({"status": "HARDENING_AUDITED", "bridges": len(audit),
                      "engineering_release": False}, ensure_ascii=False))
    return 0


def _write_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _stock_steps(candidates):
    exported = []
    old = dsl.RUN
    dsl.RUN = ROOT
    try:
        for name, spec, cap, envelope in candidates:
            if name not in ("F01", "F04", "F02", "F05", "F06",
                            "C01_ASYM_DUCT_26M", "C02_DEEP_TWIN_OBS_38M"):
                continue
            try:
                context = stock_custom_profile(envelope) if envelope else _null_context()
                with context:
                    folder, layout, items = dsl.cad(spec, live=True, preflight=False)
                step = folder / (spec.name + ".step")
                if step.exists():
                    target = DOCS / "step" / (name + ".step")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(step, target)
                    exported.append({"bridge_id": name, "source": str(step), "path": str(target),
                                     "stock_occt": True, "engineering_release": False})
            except Exception as exc:
                exported.append({"bridge_id": name, "stock_occt": False, "error": repr(exc),
                                 "engineering_release": False})
    finally:
        dsl.RUN = old
    return exported


def _native_archive_rows(saved):
    """Read completed full-graph native runs without launching a solver."""
    rows = []
    for source in ("F02", "F05", "F06"):
        folder = Path(saved[source]["ansys_folder"])
        if folder.parent != ROOT / "ansys" or not folder.name.startswith(source + "_"):
            raise ValueError("foreign native archive")
        graph = json.loads((folder / "graph.json").read_text(encoding="utf-8"))
        out_path = folder / "frame.out"
        output = out_path.read_text(encoding="utf-8", errors="ignore") if out_path.exists() else ""
        errors = output.upper().count("*** ERROR ***")
        warnings = output.upper().count("*** WARNING ***")
        buckling_values = [float(value) for value in re.findall(
            r"SHAPE NUMBER\s+LOAD MULTIPLIER\s+1\s+([0-9.E+-]+)", output,
            flags=re.IGNORECASE)]
        static_count = len(tuple(folder.glob("static*.rst")))
        rows.append({
            "bridge_id": f"L4_{source}_FALLBACK_NATIVE",
            "source_candidate": source,
            "status": "NATIVE_SOLVED" if (errors == 0 and warnings == 0) else "NATIVE_LOG_FAIL",
            "native_lambda_cr": min(buckling_values) if buckling_values else None,
            "native_buckling_values_count": len(buckling_values),
            "graph_beams": len(graph.get("beams", ())),
            "native_case_count": len(graph.get("cases", {})),
            "native_state_count": len(native.states(graph)),
            "static_rst_count": static_count,
            "error_count": errors,
            "warning_count": warnings,
            "ansys_folder": str(folder),
            "frame_out": str(out_path),
            "stock_step_sha256": graph.get("step"),
            "full_graph_native_api": "m1_physics.native.prepare",
            "toy_deck": False,
            "engineering_release": False,
        })
    return rows


_PAIRED = ("stress_mpa", "live_arm_ratio", "live_bay_ratio", "live_arm_mm", "live_bay_mm",
           "broadband_z_acc", "broadband_y_acc", "f1_walk_hz")


def _pair_saved_native(row, candidate, stock):
    """Replay the exact input in memory and only READ archived binary results."""
    from ..m1_physics import results

    source = row["source_candidate"]
    folder = Path(row["ansys_folder"])
    spec = agent.apply_t3(protocol.brief(source)[0], candidate["recipe"])
    layout, shop = dsl.fabricate(spec)
    items = mechanics.md.takeoff(shop["parts"])
    # Canonical graph JSON sorts keys. Recreate the load order before mapping
    # result sets, then require every byte of the original APDL input to match.
    graph = native.model(spec, layout, items)
    saved = native.ac.read(folder / "graph.json")
    graph.update(spec=dsl.stock_record(spec), cut=saved["cut"], step=saved["step"])
    if (native.ac.seal(graph) != native.ac.seal(saved)
            or native.deck(graph, spec) != (folder / "frame.inp").read_bytes()
            or not stock["stock_occt"] or native.ac.sha(Path(stock["path"])) != saved["step"]):
        raise ValueError(f"{source} archive, specification or STEP mismatch")
    binary, phi, _ = results.extract(spec, graph, folder, native.modes(graph, spec))
    summary = binary["summary"]
    history = native.states(graph)
    labels = [f"{d}/{key}" for d, key in history]
    if ([case["case"] for case in binary["cases"]] != labels
            or row["native_buckling_values_count"] != len(labels)
            or not math.isclose(summary["lambda_cr"], row["native_lambda_cr"], rel_tol=1e-7)):
        raise ValueError(f"{source} mismatched native load sets or roots")
    # M2 requires the real +5% cases for its separate overturning calculation.
    # Keep the native settlement unchanged and exclude those extra cases from
    # every paired static envelope and every consistent geometric pencil.
    g = dict(graph, cases=dict(graph["cases"]), info=dict(graph["info"]))
    mechanics.add_proof_cases(spec, g, layout, items)
    sha = mechanics.identity(spec, g, items).physics_sha256
    basis = mechanics.factor(spec, g)
    analysis = mechanics.analyze(spec, g, basis=basis, band_response=screen.widened)
    metrics, fields, modal = analysis
    lam, worst, audit = consistent_lambda_cr(
        spec, (layout, shop, items, g, sha), modes=1, screen_top=None, state_labels=labels,
        basis=basis, analysis=analysis)
    indices = [native.states(g).index(pair) for pair in history]
    by_case = dict(zip(history, fields[indices], strict=True))
    live = [results.dual_norm(graph, by_case, d, key)["live"] for d, key in history
            if graph["info"][key]["baseline"]]
    native_wide = screen.widened(graph, binary["native"]["walking"]["hz"], phi, 2.0)
    left = dict(stress_mpa=float(modal["nominal"][:, :, indices].max()),
                f1_walk_hz=metrics["hz"][0])
    right = dict(stress_mpa=summary["stress_mpa"], f1_walk_hz=summary["f1_walk_hz"])
    for part in ("arm", "bay"):
        for unit in ("ratio", "mm"):
            channel = f"live_{part}_{unit}"
            left[channel] = max(x[f"{part}_{unit}"] for x in live)
            right[channel] = summary[f"live_{part}"]["max_mm" if unit == "mm" else unit]
    for axis in "ZY":
        channel = f"broadband_{axis.lower()}_acc"
        left[channel] = metrics["frf"][axis]["acc"]
        right[channel] = native_wide[axis]["acc"]
    row.update(l2_consistent_kg_lambda_cr=lam, native_lambda_cr_out=row["native_lambda_cr"],
               native_lambda_cr=summary["lambda_cr"], native_buckling_case=summary["buckling_case"],
               native_relative_error_pct=100 * abs(lam / summary["lambda_cr"] - 1),
               l2_buckling_case=worst.label, l2_method=audit["method"],
               l2_matched_state_count=len(audit["states"]), l2_screened=audit["screened"],
               physics_sha256=sha, native_graph_sha256=binary["graph_sha256"],
               frame_inp_sha256=binary["files_sha256"]["frame.inp"],
               stock_occt=True, stock_step_path=stock["path"], engineering_release=False,
               l2_modes=len(metrics["hz"]), native_modes=phi.shape[2],
               native_files_sha256=binary["files_sha256"],
               matched_states=[dict(label=x.label, l2_lambda_cr=x.lambda_cr,
                                    native_lambda_cr=case["lambda_cr"])
                               for x, case in zip(audit["states"], binary["cases"], strict=True)])
    for key in _PAIRED:
        row[f"l2_{key}"] = left[key]
        row[f"native_{key}"] = right[key]
        row[f"{key}_error_pct"] = 100 * abs(left[key] / right[key] - 1)
    print(source, "matched", len(labels), "K_G", lam, "native", summary["lambda_cr"], flush=True)


def _refresh_saved_native_docs():
    """Recompute L2 only. No native job, CAD export or STEP rewrite."""
    evidence_path = DOCS / "l4_a_physics_evidence.json"
    if not evidence_path.exists():
        return 0
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    rows = _native_archive_rows({item["source_candidate"]: item for item in evidence["native_archives"]})
    evidence["native_archives"] = rows
    stock_by_source = {item["bridge_id"]: item for item in evidence["native_stock_occt"]}
    candidate_by_source = {item.get("bridge_id"): item
                           for item in evidence.get("candidate_records", ())}
    for row in rows:
        source = row["source_candidate"]
        _pair_saved_native(row, candidate_by_source[source], stock_by_source[source])
    evidence["negative_findings"] = list(dict.fromkeys(
        note for note in evidence["negative_findings"]
        if not note.startswith("Native fallback ANSYS buckling multipliers")))
    evidence["native_comparison"] = dict(
        matched_decks_byte_identical=True, reference="binary RST, first positive root per state",
        band_hz=[1.35, 3.30], damping_pct=2.0, grid_points_before_modal_insertion=7801,
        settlement="as saved", proof_cases_in_pairing=False, engineering_release=False)
    _write_json(evidence_path, evidence)
    fields = [key for key in rows[0] if key not in ("matched_states", "native_files_sha256")]
    _write_csv(DOCS / "l4_a_native_3cars.csv", rows, fields)
    report = DOCS / "l4_a_physics_report.md"
    if report.exists():
        text = report.read_text(encoding="utf-8")
        marker = "\n## Explicit correlation limits\n"
        section = [marker,
                   "The three fallback decks match the saved APDL inputs byte for byte. "
                   "All comparisons retain the archived settlement and case order. The signed "
                   "full-DOF K_G calculation covers every native state. The separate M2 proof "
                   "cases are excluded. These runs do not validate the 216-state target set "
                   "or the blocked F01, F04 and custom candidates.", "",
                   "## Saved fallback native archives", "",
                   "| target | source | status | L2 K_G lambda | native lambda | error % | beams | graph cases | native states | static rst | errors | warnings |",
                   "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for row in rows:
            section.append("| {bridge_id} | {source_candidate} | {status} | {l2_consistent_kg_lambda_cr} | "
                           "{native_lambda_cr} | {native_relative_error_pct} | {graph_beams} | "
                           "{native_case_count} | {native_state_count} | {static_rst_count} | "
                           "{error_count} | {warning_count} |".format(**row))
        section += ["", "## Cross-solver envelopes", "",
                    "Static results use paired load sets and matched tare subtraction. "
                    "FRFs use 1.35–3.30 Hz, 2% damping and a separate unit load at each landing. "
                    "M2 uses its walking modes. Native results use 36 prestressed modes. "
                    "Errors are absolute differences relative to the binary result.", "",
                    "| Source | Channel | L2 | Native | Error % |", "| --- | --- | ---: | ---: | ---: |"]
        for row in rows:
            for key in _PAIRED:
                section.append(f"| {row['source_candidate']} | {key} | {row['l2_'+key]:.7g} | "
                               f"{row['native_'+key]:.7g} | {row[key+'_error_pct']:.4f} |")
        misses = [row["source_candidate"] + "/" + key for row in rows for key in _PAIRED
                  if row[key + "_error_pct"] >= 6]
        section += ["", "Channels at or above 6% relative error include " + ", ".join(misses) + "."
                    if misses else "All listed paired channel errors were below 6%."]
        report.write_text(text.split(marker, 1)[0] + "\n".join(section) + "\n",
                          encoding="utf-8")
    return len(rows)


def _online():
    ROOT.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    envelopes = []
    candidates = []
    seen = set()
    for fid in ("F01", "F04"):
        spec, cap, recipe = _real_spec(fid)
        candidates.append((fid, spec, cap, None))
        seen.add(fid)
    for fid in (f"F{i:02d}" for i in range(1, 13)):
        if fid in seen:
            continue
        spec, cap, recipe = _real_spec(fid)
        candidates.append((fid, spec, cap, None))
        seen.add(fid)
    custom_names = []
    for env, spec, cap in _custom_specs():
        envelopes.append(env.record())
        candidates.append((env.name, spec, cap, env))
        custom_names.append(env.name)
    search_ledgers = {}
    searched_candidates = []
    for name, spec, cap, env in candidates:
        if name in BREAKTHROUGH_SEARCH_RECIPES:
            grammar = GenerativeGraphGrammar(spec, cap, env)
            winner, ledger = grammar.search(BREAKTHROUGH_SEARCH_RECIPES[name])
            search_ledgers[name] = [
                {"index": item.get("index"), "recipe": item.get("recipe"),
                 "passed": item.get("passed", False), "failures": item.get("failures", ()),
                 "score": item.get("score"), "dfm": (item.get("result", {}).get("dfm", {}).record()
                                                       if item.get("result") else None),
                 "engineering_release": False}
                for item in ledger]
            if winner is not None:
                spec = winner["candidate"]
                searched_candidates.append((name, spec, cap, env))
                continue
        searched_candidates.append((name, spec, cap, env))
    candidates = searched_candidates
    candidate_records = [_candidate_record(name, spec, cap, env,
                                           native_eligible=name in ("F01", "F04", "C01_ASYM_DUCT_26M"),
                                           recipe=(min(search_ledgers[name],
                                                       key=lambda item: item["score"])["recipe"]
                                                  if search_ledgers.get(name) else None),
                                           search_ledger=search_ledgers.get(name, ()))
                         for name, spec, cap, env in candidates]
    # The four frozen native champions are benchmarked independently from the
    # breakthrough candidate records so a failed F01/F04 cannot be hidden.
    buckling = _run_buckling()
    uq_rows, disjoint = _run_uq(candidates)
    native_rows = []
    native_targets = (("F01", "L4_F01_CRACKED"), ("F04", "L4_F04_CRACKED"),
                      ("C01_ASYM_DUCT_26M", "L4_CUSTOM_DFM_SPLICED"))
    for source_name, output_name in native_targets:
        rec = next((item for item in candidate_records if item["bridge_id"] == source_name), {})
        native = rec.get("native", {})
        native_rows.append({"bridge_id": output_name, "source_candidate": source_name,
                            "status": native.get("status"),
                            "native_lambda_cr": native.get("lambda_cr"),
                            "graph_beams": native.get("graph_beams"),
                            "error": native.get("error", ""),
                            "engineering_release": False})
    steps = _stock_steps(candidates)
    buckling_limits = [row.get("new_relative_error_pct") for row in buckling
                       if row.get("new_relative_error_pct") is not None]
    buckling_statement = ("All four consistent-K_G errors are below 15% against the archived native values."
                          if buckling_limits and max(buckling_limits) < 15.0 else
                          "At least one consistent-K_G error remains above 15% against the archived native values.")
    evidence = {"schema": "L4-A-PHYSICS-EVIDENCE-1", "engineering_release": False,
                "source_pipeline": ["m1_physics.graph_dsl", "m1_physics.native",
                                    "m2_core.mechanics", "m3_blind.t3_physics",
                                    "elevation_v1._occt", "m1_physics.clash_guard"],
                "toy_models": {"native_deck": False, "fake_parts": False,
                               "linear_uq_formula": False, "calibration_constants": False},
                "oos_disjoint": disjoint, "candidate_records": candidate_records,
                "buckling": buckling, "native_confirmations": native_rows,
                "steps": steps, "uq_rows": len(uq_rows),
                "physical_release": False,
                "negative_findings": [
                    buckling_statement,
                    "F01/F04/custom candidates remain failed whenever a real M2/M3 gate fails, so no native confirmation is launched for a failed candidate.",
                    "DFM weld-angle and wall-thickness checks are computed from graph data and are not replaced by constants." ]}
    _write_json(DOCS / "l4_a_physics_evidence.json", evidence)
    _write_json(DOCS / "l4_a_custom_envelopes.json", {"schema": "L4-ENVELOPE-1-SET",
                                                       "engineering_release": False,
                                                       "envelopes": envelopes})
    _write_csv(DOCS / "l4_a_buckling_benchmark.csv", buckling,
               ["bridge_id", "old_ritz_lambda_cr", "new_consistent_kg_lambda_cr",
                "native_ansys_lambda_cr", "old_relative_error_pct", "new_relative_error_pct",
                "screened_lambda_cr", "screened_vs_full_abs_error",
                "screened_vs_full_identical", "evaluated_state_count", "screened_state_count",
                "native_case_count", "source", "engineering_release"])
    _write_csv(DOCS / "l4_a_native_3cars.csv", native_rows,
               ["bridge_id", "source_candidate", "status", "native_lambda_cr", "graph_beams",
                "error", "engineering_release"])
    fields = ["bridge_id", "cohort", "index", "rail_settlement_mm", "damping_pct",
              "wind_factor", "live_factor", "passed", "broadband_y", "broadband_z",
              "stress_mpa", "lambda_cr", "failures", "physics_sha256", "response_sha256",
              "error", "engineering_release"]
    _write_csv(DOCS / "l4_a_uq_oos100.csv", uq_rows, fields)
    search_rows = [r for r in uq_rows if r.get("cohort") == "search_40"]
    oos_rows = [r for r in uq_rows if r.get("cohort") == "oos100"]
    lines = ["# L4-A Wave 1A physics evidence", "", "engineering_release: false", "",
             "The implementation calls the existing M1--M3 full 3-D graph and stock OCCT path.",
             "Toy APDL decks, fake cubes, fixed buckling multipliers, and linear UQ formulas are absent.", "",
             f"Search cohort rows: {len(search_rows)}. Independent OOS rows: {len(oos_rows)}.",
             f"OOS sample overlap with search cohort: {'zero' if disjoint else 'detected'}.", "",
             "## Physical limits", ""]
    for item in evidence["negative_findings"]:
        lines.append(f"- {item}")
    lines += ["", "## Candidate gate table", "",
              "| bridge | status | L2 | DFM | stock clash | strict Z | strict Y | failures |",
              "| --- | --- | --- | --- | --- | ---: | ---: | --- |"]
    for item in candidate_records:
        row = item.get("row", {})
        metrics = row.get("metrics", {}) if isinstance(row, dict) else {}
        strict = metrics.get("strict_broadband", {})
        lines.append("| {bridge} | {status} | {l2} | {dfm} | {clash} | {z:.3f} | {y:.3f} | {fail} |".format(
            bridge=item.get("bridge_id"), status=item.get("status"),
            l2=item.get("l2_pass", False), dfm=item.get("dfm", {}).get("passed", False),
            clash=item.get("clash_guard", {}).get("zero_clash", False),
            z=float(strict.get("Z", float("nan"))), y=float(strict.get("Y", float("nan"))),
            fail=",".join(row.get("failures", ())) if isinstance(row, dict) else item.get("error", "")))
    lines += ["", "## Buckling benchmark", "",
              "| bridge | old Ritz | consistent K_G | native ANSYS | old error % | new error % | states | screened |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for item in buckling:
        lines.append("| {bridge_id} | {old_ritz_lambda_cr:.6f} | {new_consistent_kg_lambda_cr:.6f} | {native_ansys_lambda_cr:.6f} | {old_relative_error_pct:.3f} | {new_relative_error_pct:.3f} | {evaluated_state_count} | {screened_state_count} |".format(**item))
    lines += ["", "## Native confirmations", "",
              "| target | source | status | lambda_cr | graph beams | error |",
              "| --- | --- | --- | ---: | ---: | --- |"]
    for item in native_rows:
        lines.append("| {bridge_id} | {source_candidate} | {status} | {native_lambda_cr} | {graph_beams} | {error} |".format(**item))
    lines += ["", "## UQ survival table", "",
              "| bridge | search 40 passed | search survival % | OOS 100 passed | OOS survival % | 1% low damping passed | 1% Z | 1% Y |",
              "| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |"]
    for bridge in sorted({r.get("bridge_id") for r in uq_rows}):
        search_bridge = [r for r in uq_rows if r.get("bridge_id") == bridge and r.get("cohort") == "search_40"]
        oos_bridge = [r for r in uq_rows if r.get("bridge_id") == bridge and r.get("cohort") == "oos100"]
        low = next((r for r in uq_rows if r.get("bridge_id") == bridge and r.get("cohort") == "low_damping_1pct"), {})
        search_pass = sum(bool(r.get("passed")) for r in search_bridge)
        oos_pass = sum(bool(r.get("passed")) for r in oos_bridge)
        lines.append("| {bridge} | {sp}/{sn} | {sr:.1f} | {op}/{on} | {orate:.1f} | {lowpass} | {z:.3f} | {y:.3f} |".format(
            bridge=bridge, sp=search_pass, sn=len(search_bridge),
            sr=100.0 * search_pass / len(search_bridge) if search_bridge else float("nan"),
            op=oos_pass, on=len(oos_bridge),
            orate=100.0 * oos_pass / len(oos_bridge) if oos_bridge else float("nan"),
            lowpass=low.get("passed", False), z=float(low.get("broadband_z", float("nan"))),
            y=float(low.get("broadband_y", float("nan")))) )
    lines += ["", "## Evidence files", "",
              "The CSV ledgers contain every real row, including failed rows and low-damping sensitivity rows.",
              "The native table records a launch only after the full L2, stock OCCT, and DFM gates pass."]
    (DOCS / "l4_a_physics_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"status": "GENERATED", "docs": str(DOCS), "engineering_release": False,
                      "candidate_count": len(candidate_records), "uq_rows": len(uq_rows),
                      "oos_disjoint": disjoint}, ensure_ascii=False))
    return 0


def _offline():
    evidence_path = DOCS / "l4_a_physics_evidence.json"
    if not evidence_path.exists():
        print("FAIL missing evidence", file=sys.stderr)
        return 2
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    checks = []
    checks.append(evidence.get("engineering_release") is False)
    checks.append(evidence.get("oos_disjoint") is True)
    checks.append(evidence.get("toy_models", {}).get("native_deck") is False)
    for path in (DOCS / "l4_a_buckling_benchmark.csv", DOCS / "l4_a_uq_oos100.csv",
                 DOCS / "l4_a_native_3cars.csv", DOCS / "l4_a_custom_envelopes.json",
                 DOCS / "l4_a_physics_report.md"):
        checks.append(path.exists())
        if path.suffix in (".json", ".md") and path.exists():
            checks.append("engineering_release: false" in path.read_text(encoding="utf-8")
                          or '"engineering_release": false' in path.read_text(encoding="utf-8"))
    uq = []
    with (DOCS / "l4_a_uq_oos100.csv").open(encoding="utf-8", newline="") as stream:
        uq = list(csv.DictReader(stream))
    search = {(r.get("rail_settlement_mm"), r.get("damping_pct"), r.get("wind_factor"), r.get("live_factor"))
              for r in uq if r.get("cohort") == "search_40"}
    oos = {(r.get("rail_settlement_mm"), r.get("damping_pct"), r.get("wind_factor"), r.get("live_factor"))
           for r in uq if r.get("cohort") == "oos100"}
    checks.extend([len(search) == 40 or not search, len(oos) == 100 or not oos, not search.intersection(oos)])
    # Re-verify the saved native and stock-geometry evidence.  This path never
    # starts ANSYS and therefore remains safe to run after an interrupted live
    # session.
    archives = evidence.get("native_archives", ())
    checks.append(len(archives) == 3)
    with (DOCS / "l4_a_native_3cars.csv").open(encoding="utf-8", newline="") as stream:
        csv_rows = list(csv.DictReader(stream))
    checks.extend([len(csv_rows) == 3,
                   evidence.get("native_comparison", {}).get("matched_decks_byte_identical") is True])
    for row in archives:
        folder = Path(row.get("ansys_folder", ""))
        out_path = Path(row.get("frame_out", ""))
        graph_path = folder / "graph.json"
        esav_path = folder / "frame.esav"
        pairs = row.get("matched_states", [])
        checks.extend([
            row.get("l2_method") == "full_dof_signed_kg", row.get("l2_screened") is False,
            len(pairs) == row.get("l2_matched_state_count") == row["native_state_count"],
            len({x["label"] for x in pairs}) == len(pairs),
            any(c == {k: str(v) for k, v in row.items()
                      if k not in ("native_files_sha256", "matched_states")} for c in csv_rows),
        ])
        if pairs:
            for col, case in (("l2_lambda_cr", "l2_buckling_case"), ("native_lambda_cr", "native_buckling_case")):
                worst = min(pairs, key=lambda x: x[col])
                checks.extend([worst["label"] == row[case],
                               worst[col] == row["l2_consistent_kg_lambda_cr" if col.startswith("l2") else col]])
            checks.append(math.isclose(row["native_relative_error_pct"],
                                       100 * abs(row["l2_consistent_kg_lambda_cr"] / row["native_lambda_cr"] - 1)))
            for key in _PAIRED:
                checks.append(math.isclose(row[key+"_error_pct"],
                                           100 * abs(row["l2_"+key] / row["native_"+key] - 1)))
        checks.extend([
            row.get("engineering_release") is False,
            row.get("toy_deck") is False,
            row.get("full_graph_native_api") == "m1_physics.native.prepare",
            row.get("error_count") == 0,
            row.get("warning_count") == 0,
            row.get("status") == "NATIVE_SOLVED",
            row.get("stock_occt") is True,
            row.get("native_buckling_values_count", 0) > 0,
            row.get("native_lambda_cr") is not None,
            folder.exists(), out_path.exists(), graph_path.exists(), esav_path.exists(),
        ])
        if row.get("stock_step_path"):
            step = Path(row["stock_step_path"])
            checks.append(step.exists() and native.ac.sha(step) == row["stock_step_sha256"])
        if out_path.exists():
            output = out_path.read_text(encoding="utf-8", errors="ignore").upper()
            checks.extend(["*** ERROR ***" not in output, "*** WARNING ***" not in output])
        if graph_path.exists():
            graph = json.loads(graph_path.read_text(encoding="utf-8"))
            checks.extend([len(graph.get("beams", ())) > 100,
                           len(graph.get("cases", {})) == row["native_case_count"],
                           native.ac.seal(graph) == row.get("native_graph_sha256"),
                           native.ac.sha(folder / "frame.inp") == row.get("frame_inp_sha256"),
                           {f"{d}/{key}" for d, key in native.states(graph)} == {x["label"] for x in pairs}])
    for step in evidence.get("steps", ()):
        if step.get("stock_occt"):
            step_path = Path(step.get("path", ""))
            checks.extend([step_path.exists(), step.get("engineering_release") is False,
                           bool(step.get("sha256") or step.get("path"))])
    for record in evidence.get("candidate_records", ()):
        dfm = record.get("dfm", {})
        checks.extend([
            record.get("engineering_release") is False,
            "governing_weld_joint" in dfm,
            "governing_wall_thickness_pair" in dfm,
            "insulated_joint_checks" in dfm,
        ])
    hardening = evidence.get("hardening_audit", ())
    checks.append(bool(hardening))
    for item in hardening:
        checks.extend([item.get("engineering_release") is False,
                       item.get("used_oos_for_selection") is False,
                       item.get("promoted") is False])
    print("PASS" if all(checks) else "FAIL", "offline evidence checks", sum(bool(x) for x in checks), "/", len(checks))
    return 0 if all(checks) else 1


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--hardening", action="store_true",
                        help="run real search-cohort hardening from saved evidence")
    parser.add_argument("--refresh-native", action="store_true",
                        help="recompute paired L2 and read the archived native results without launching ANSYS")
    args = parser.parse_args(argv)
    if args.offline:
        return _offline()
    if args.hardening:
        return _hardening_audit_from_saved_evidence()
    if args.refresh_native:
        count = _refresh_saved_native_docs()
        print(json.dumps({"status": "NATIVE_EVIDENCE_REFRESHED", "rows": count,
                          "engineering_release": False}, ensure_ascii=False))
        return 0
    return _online()


if __name__ == "__main__":
    raise SystemExit(main())
