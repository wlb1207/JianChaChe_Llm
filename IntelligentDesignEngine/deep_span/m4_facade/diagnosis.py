"""Regime diagnosis and advisory transfer from pre-existing, verified DOE pairs."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math

from ..l4_benchmark.multi_budget.policy import failure_regimes
from ..l4_causal import (BridgeRegimeFingerprint, CausalSkillGraph, FailureDiagnosisVector,
                         NegativeTransferBreaker)


MODES = dict(z_broadband_resonance="Z_BROADBAND_RESONANCE", dfm_weld_angle="DFM_WELD_ANGLE",
             negative_reaction="NEGATIVE_RAIL_REACTION", stress_buckling="STRESS_OR_BUCKLING",
             clash="CLASH", y_broadband_resonance="Y_BROADBAND_RESONANCE", steering="STEERING_CONSTRAINT", other="OTHER_HARD_GATE",
             feasible="FEASIBLE")


def diagnose(row, *, steering=False, repeated=False):
    issues = failure_regimes(row)
    if "temporary_obstacle_clash" in row.get("failures", ()):
        issues = ("clash",) + tuple(k for k in issues if k != "clash")
    if "FRF_Y" in row.get("failures", ()) or row.get("metrics", {}).get("broadband_y_acc_2pct", 0) > 6:
        issues += ("y_broadband_resonance",)
    regime = issues[0] if issues else ("steering" if steering else "feasible"
                                     if row.get("hard_gates_passed") else "other")
    switch = regime in ("clash", "z_broadband_resonance", "dfm_weld_angle") or repeated
    return dict(failure_mode=MODES[regime], regime=regime, all_failures=[MODES[k] for k in issues],
                failure_regime="topological_switch_required" if switch else "parametric",
                source="prediction" if "predicted_metrics" in row else
                       "measurement" if row.get("metrics") else "compilation")


@dataclass(frozen=True)
class _Diagnosis(FailureDiagnosisVector):
    support_or_dfm_violation: float = 0.

    def governing_violation_score(self):
        return super().governing_violation_score() + self.support_or_dfm_violation


def vector(row, diagnosis):
    m = row.get("metrics", {})
    dfm = row.get("dfm_audit", {})
    extra = max(0., (6-m.get("rail_kn", 6))/6, -m.get("seat_kn", 0)/6,
                (30-dfm.get("min_weld_angle_deg", 30))/30,
                1.5-m.get("k_nom", 1.5), 1.5-m.get("k_105", 1.5), 1.25-m.get("k_park", 1.25))
    # An absent mode contributes an out-of-band sentinel to the similarity
    # encoder only. Never report it as a measured natural frequency or MSE.
    return _Diagnosis(
        dominant_failure_mode=diagnosis["failure_mode"],
        governing_freq_hz=m.get("governing_freq_hz") or m.get("first_natural_freq_hz") or math.ulp(1.),
        mse_subsystem_weights=row.get("mse_subsystem_weights") or {"unobserved": 1.},
        broadband_z_ratio=m.get("broadband_z_acc_2pct", 0) / 6,
        broadband_y_ratio=m.get("broadband_y_acc_2pct", 0) / 6,
        buckling_ratio=2.2 / m["buckling_lambda"] if m.get("buckling_lambda", 0) else 0.,
        stress_ratio=max(m.get("max_stress_mpa", 0)/250, m.get("strength_util", 0)/.90),
        deflection_ratio=m.get("deflection_ratio", 0), support_or_dfm_violation=extra,
        clash_pair="geometry" if diagnosis["regime"] == "clash" else "none")


def fingerprint(req, env):
    _, y = zip(*env["polyline"])
    height = max(y)-min(y)
    a, b = env["vehicle_placement_region"]["support_interval_mm"]
    seats = env["rail_seats_mm"]
    return BridgeRegimeFingerprint(
        bridge_id="L4_" + env["envelope_sha256"][:16],
        span_to_depth_ratio=1000*req.span_m/height, rail_count=req.rail_count,
        asymmetry_ratio=(a+b-seats[0]-seats[-1])/(2*(b-a)),
        barrier_height_ratio=max([0.] + [(max(v for _, v in p)-max(y))/height for p in env["obstacles"]]),
        slope_pct=req.slope_pct, wind_exposure_ratio=req.wind_pa/300.,
        material_regime="specified" if req.material_zones else "steel", section_kind=env["section_kind"])


def _observed(obs):
    m = dict(first_natural_freq_hz=obs.hz[0], broadband_z_acc_2pct=obs.broadband_z_acc,
             broadband_y_acc_2pct=obs.broadband_y_acc, deflection_ratio=obs.live_deflection_ratio,
             max_stress_mpa=obs.stress_mpa, buckling_lambda=obs.lambda_cr)
    row = dict(metrics=m, hard_gates_passed=obs.is_mechanically_safe())
    return vector(row, diagnose(row))


def background_graph(references):
    """Advisory same-bridge comparisons. No Blind24 outcomes, hand-picked cards or probe labels."""
    graph = CausalSkillGraph(breaker=NegativeTransferBreaker())
    groups = defaultdict(list)
    for observation, bridge, recipe in references:
        if observation.is_admissible_for_training():
            groups[observation.bridge_id].append((observation, bridge, recipe))
    for i, (name, records) in enumerate(sorted(groups.items())):
        safe = next((r for r in records if r[0].is_mechanically_safe()), None)
        if not safe:
            continue
        after, b, recipe = safe
        stock = recipe["stock"]
        actions = [stock[k] for k in ("root", "mid", "outer", "leg", "tie", "web", "stay_section")]
        actions += ["portal_stays_" + recipe["stay"], "depth_" + str(recipe["depth"]),
                    "framing_" + ("portal_straight" if recipe["frame"] == "uniform" else recipe["frame"])]
        if len(set(recipe["web"])) == 1:
            actions.append("web_topology_" + recipe["web"][0])
        regime = BridgeRegimeFingerprint(
            bridge_id=name, span_to_depth_ratio=b["span"]/b["height"],
            rail_count=int(after.descriptors["rail_count"]), asymmetry_ratio=b["offset"]/b["bottom"],
            barrier_height_ratio=max(b["barriers"])/b["height"], slope_pct=b["slope"],
            material_regime="hybrid" if stock["deck"] != "deck_Q355B" else "steel",
            section_kind="polyline" if b["obstacles"] else "box", wind_exposure_ratio=b["work_pa"]/300.)
        # One verified target recipe is one skill for a given source bridge.
        for before, _, _ in sorted(records, key=lambda r: -_observed(r[0]).governing_violation_score()):
            initial = _observed(before)
            score = initial.governing_violation_score()
            if score <= 1.e-9:
                continue
            graph.ingest_completed_bridge(
                name, i, regime_fingerprint=regime, failure_diagnosis=initial,
                operator_sequence=["t3:" + op for op in actions], verified_zero_clash=True,
                source_physics_sha256=after.physics_sha256, before_violation=score, after_violation=0.,
                expected_delta_vector={k: v-before.response_dict()[k] for k, v in after.response_dict().items()},
                mechanism_signature=dict(source="paired_doe_advisory", before=before.physics_sha256,
                                         after=after.physics_sha256, engineering_release=False))
            break
    return graph
