"""One mesh, one pair of boundary factors and one loaded field per physical evaluation."""
from __future__ import annotations

from math import isfinite
from time import perf_counter

import numpy as np

from .. import l4_causal as causal
from ..l4_physics import consistent_buckling as cb, dfm_logistics as dfm, generative_grammar as gg
from ..m1_physics import dual_boundary as db, graph_dsl as dsl
from ..m2_core import mechanics
from ..m3_blind import screen, t3_physics
from .causal_adapter import SIX_ZONES, normalize_mse, to_failure_diagnosis


def _fixed_eigen(A, *args, **kwargs):
    # Reproducible Lanczos start even on libraries with a randomized default.
    kwargs["v0"] = np.random.default_rng(290324).standard_normal(A.shape[0])
    return cb.eigsh(A, *args, **kwargs)


def _bound(fn, **bindings):
    local = dsl.h.bind(fn, **bindings)
    local.__kwdefaults__ = fn.__kwdefaults__
    return local


_stability = _bound(gg._stability_gate, eigsh=_fixed_eigen)
_consistent = _bound(cb.consistent_lambda_cr, solve_generalized_buckling=_bound(
    cb.solve_generalized_buckling, eigsh=_fixed_eigen))


def verdict(m):
    """Rebuild the complete decision from measurements. Old Ritz is audit-only."""
    floor = 0.28 if m["span_mm"] >= 40000 else 0.38 if m["span_mm"] >= 30000 else 0.55
    ratios = dict(stress=m["stress_mpa"] / 250, strength=m["peak_util"] / 0.90,
                  arm=m["live_arm_ratio"], bay=m["live_bay_ratio"],
                  buckling=2.2 / max(m["lambda_cr"], 1e-6),
                  FRF_Z=m["acc_z"] / 6.0, FRF_Y=m["acc_y"] / 6.0,
                  rail=6 / max(1e-6, m["rail_kn"]), wheel=m["wheel_kn"] / m["wheel_limit_kn"],
                  seat=0.0 if m["seat_kn"] > 0 else 1 + max(0.001, -m["seat_kn"] / 6),
                  overturn=(1.55 if m["span_mm"] == 16410 else 1.5) / m["k_nom"],
                  overload=1.5 / m["k_105"], park=1.25 / m["k_park"],
                  walking_floor=floor / m["f1_walk_hz"])
    if not all(isfinite(v) and v >= 0 for v in ratios.values()):
        raise ValueError("Invalid physical ratio")
    flags = dict(interface_lock=m["interface_lock"], stability=m["minimum_eigenvalue"] > 0,
                 portal=m["portal_ok"], deck_plate=m["plate_ok"],
                 loaded_clearance=(m["loaded_clearance"] and m["structure_min_mm"] >= 150
                                   and m["truck_min_mm"] > 0
                                   and m["clearance_states"] == m["states"] + 1),
                 clash_guard=(m["zero_clash"] and m["clash_count"] == 0
                              and m["internal_mm3"] == m["bridge_mm3"] == 0),
                 dfm=(m["dfm_ok"] and m["weld_angle_deg"] >= 30 and m["wall_ratio"] <= 2.5
                      and max(m["segments_mm"]) <= 12500 + 1e-6),
                 full_kg=(len(m["kg_by_state"]) == m["states"] > 0
                          and m["lambda_cr"] == min(m["kg_by_state"].values())),
                 resolved_band=m["last_mode_hz"] > 3.30)
    failures = [k for k, v in flags.items() if not v] + sorted(
        (k for k, v in ratios.items() if v > 1), key=ratios.get, reverse=True)
    # Bound the ranking penalty for signed reaction loss, never the gate itself.
    penalty = sum(min(10.0, max(0.0, v - 1.0)) for v in ratios.values())
    penalty += sum(1.0 for passed in flags.values() if not passed)
    return dict(verified=not failures, failures=failures, ratios=ratios, flags=flags,
                violation=penalty, margin_1pct=6.0 - max(m["acc_z_1pct"], m["acc_y_1pct"]))


def diagnosis(row):
    return to_failure_diagnosis(row, row["mse_6zone_pct"], row["lambda_cr"])


def _energy(g, ctx, mode):
    # Preserve all energy, including support springs. Tag end-tower hardware by
    # its load path before the stock decomposition groups residual walkways.
    def classified(beam):
        if beam["kind"] == "portal stay":
            return dict(beam, level3_kind="portal stay")
        if beam["zone"] == "end_tower":
            return dict(beam, level3_kind="tower post")
        if beam["zone"] == "portal":
            return dict(beam, level3_kind="portal leg")
        if any(k in beam["kind"] for k in ("web", "diagonal", "sway", "lower tie", "bottom X")):
            return dict(beam, level3_kind="vertical web")
        return beam
    groups = dict(g, beams=[classified(b) for b in g["beams"]])
    modal = ctx["modal"]
    raw = db.mse_breakdown(groups, modal["modes"], [mode - 1], modal["freq"])["modes"][0]
    weights = normalize_mse(raw["strain_energy_pct"])
    return {k: weights[k] * 100 for k in SIX_ZONES}, raw


def measure(spec, data):
    """The 1% audit and signed geometric stiffness reuse the 2% trial field."""
    start = perf_counter()
    g = data[3]
    basis = mechanics.factor(spec, g)
    stability = _stability(g, basis)
    row, ctx = t3_physics.evaluate(spec, data, None, basis=basis, adjoint=False, exact_gap=False)
    metrics, field, modal = row["metrics"], ctx["field"], ctx["modal"]
    wide = metrics["frf"]
    audit = screen.widened(g, modal["freq"], modal["modes"], 1.0)
    axis = max("ZY", key=lambda a: wide[a]["acc"])
    peak = wide[axis]
    energy, raw = _energy(g, ctx, peak["mode"])
    first = perf_counter()
    lam, state, kg = _consistent(spec, data, basis=basis, analysis=(metrics, field, modal),
                                  modes=1, screen_top=None)
    if kg["screened"] or len(kg["states"]) != metrics["states"] or not isfinite(lam):
        raise ValueError("Incomplete signed buckling envelope")
    second = perf_counter()
    fabrication, _ = dfm.audit_dfm(g, basis, field, spec)
    third = perf_counter()
    l2, guard = row["l2"], row["l2"]["clash_guard"]
    gap = l2["clearance"]
    bounds = gap.get("certified_lower_mm")
    if bounds is None:
        bounds = {k: gap[k]["mm"] for k in ("structure", "truck")}
    clashes = guard["clashes"]
    m = dict(
        bridge_id=spec.name, physics_sha256=data[4], structural_graph_sha256=row["structural_graph_sha256"],
        span_mm=spec.bridge.span, wheel_limit_kn=spec.bridge.wheel_kn, mass_kg=metrics["kg"],
        nodes=len(g["nodes"]), beams=len(g["beams"]), states=metrics["states"],
        minimum_eigenvalue=stability["minimum_eigenvalue"], stress_mpa=row["stress_mpa"],
        peak_util=metrics["peak_util"], live_arm_ratio=row["live_arm_ratio"],
        live_bay_ratio=row["live_bay_ratio"], f1_walk_hz=row["f1_walk_hz"],
        last_mode_hz=modal["freq"][-1], frequency_count=len(modal["freq"]),
        acc_z=wide["Z"]["acc"], acc_y=wide["Y"]["acc"], acc_z_1pct=audit["Z"]["acc"],
        acc_y_1pct=audit["Y"]["acc"], peak_2pct=wide, peak_1pct=audit,
        governing_freq_hz=peak["drive"], controlling_mode=peak["mode"],
        lambda_cr=lam, ritz_audit=row["lambda_cr"], kg_state=state.label,
        kg_by_state={s.label: s.lambda_cr for s in kg["states"]}, kg_method=kg["method"],
        rail_kn=row["rail_kn"], seat_kn=row["seat_kn"], wheel_kn=row["wheel_kn"],
        k_nom=row["k_nom"], k_105=row["k_105"], k_park=row["k_park"],
        governing_cases=metrics["governing"], hotspot=metrics["hotspot"]["zone"],
        portal_ok=l2["flags"]["portal"], plate_ok=l2["flags"]["deck_plate"],
        interface_lock=l2["flags"]["interface_lock"], loaded_clearance=gap["clearance_pass"],
        structure_min_mm=bounds["structure"], truck_min_mm=bounds["truck"],
        clearance_mode="certified_lower" if "certified_lower_mm" in gap else "exact_distance",
        clearance_states=gap["cases"], zero_clash=guard["zero_clash"], clash_count=guard["clash_count"],
        internal_mm3=guard["internal_mm3"], bridge_mm3=guard["bridge_mm3"],
        clash_pair=(f"{clashes[0]['first_kind']}/{clashes[0]['second_kind']}" if clashes else "none"),
        dfm_ok=fabrication.passed, segments_mm=fabrication.segment_lengths_mm,
        weld_angle_deg=fabrication.min_weld_angle_deg, wall_ratio=fabrication.max_wall_thickness_ratio,
        framing_mode=spec.framing_mode, portal_stays=spec.portal_stays, web_topology=spec.web_topology,
        mse_6zone_pct=energy, mse_raw_pct=raw["strain_energy_pct"],
        mse_energy_error=raw["conservation_relative_error"], engineering_release=False,
    )
    # Use precisely the scalar types the immutable JSON replay will see. Mixed
    # array/native sums can otherwise change the final bit of the ranking score.
    m = causal.canonical_normalize(m)
    m.update(verdict(m))
    m["diagnosis"] = diagnosis(m).to_dict()
    m["stage_seconds"] = dict(field_geometry=first - start, consistent_kg=second - first, dfm=third - second)
    return causal.canonical_normalize(m)
