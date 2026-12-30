"""Offline deterministic pytest suite for L4 Causal Skill Graph & Blind-24 Protocol.

Python/NumPy/SciPy synthetic and archived tests, zero heavy solvers, zero live APIs.
"""
from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, dataclass, replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.l4_causal import (
    ENGINEERING_RELEASE,
    AntiPatternBoundary,
    BridgeClusterContrast,
    BridgeRegimeFingerprint,
    CausalLeakageError,
    CausalSkillCard,
    CausalSkillGraph,
    CounterfactualStatsReport,
    CrossBackboneSummary,
    FailureDiagnosisVector,
    NegativeTransferBreaker,
    PersistentExperienceStore,
    PrefixLeakageError,
    PrefixStreamScheduler,
    PreregistrationIntegrityError,
    PreregistrationSpec,
    RetrievalRecommendation,
    TrialOutcomeRecord,
    analyze_bridge_clustered_contrasts,
    build_shuffled_placebo_graph,
    canonical_json,
    generate_counterbalanced_orders,
    holm_bonferroni,
    paired_sign_flip_test,
    seal_preregistration,
    sha256_canonical,
    summarize_cross_backbone_lift,
    verify_preregistration_integrity,
)

# ---------------------------------------------------------------------------
# Deterministic Multi-Regime Synthetic Bridge Benchmark Helpers
# ---------------------------------------------------------------------------

REGIME_SPECS: dict[str, dict[str, Any]] = {
    "broadband_z_resonance": {
        "template": ("subgraph:haunch_delta",),
        "base_ops": ("depth_profile:fish_belly", "chord_flange:upsize_t24", "web_topology:k_brace"),
        "expected_delta": {
            "broadband_z_ratio": -0.46,
            "broadband_y_ratio": -0.04,
            "buckling_ratio": -0.08,
            "uq_fragility": -0.05,
            "governing_freq_hz": 0.65,
        },
        "mse_weights": {
            "main_girder": 0.62,
            "portal_frame": 0.12,
            "web_diaphragm": 0.14,
            "deck_walkway": 0.06,
            "bracing_stays": 0.04,
            "splice_joint": 0.02,
        },
        "material": "steel",
        "section": "box",
        "slender_base": 11.2,
        "rails": 2,
        "asym_base": 0.02,
        "barrier_base": 0.15,
        "slope_base": 1.2,
    },
    "broadband_y_sway": {
        "template": ("portal_stays:spatial_xz",),
        "base_ops": ("portal_stays:spatial_xz", "sway_bays:add_2", "diaphragm_plate:thicken_t16"),
        "expected_delta": {
            "broadband_z_ratio": -0.05,
            "broadband_y_ratio": -0.49,
            "buckling_ratio": -0.07,
            "uq_fragility": -0.04,
            "governing_freq_hz": 0.58,
        },
        "mse_weights": {
            "main_girder": 0.14,
            "portal_frame": 0.52,
            "web_diaphragm": 0.08,
            "deck_walkway": 0.04,
            "bracing_stays": 0.20,
            "splice_joint": 0.02,
        },
        "material": "hybrid",
        "section": "box",
        "slender_base": 8.4,
        "rails": 3,
        "asym_base": 0.14,
        "barrier_base": 0.52,
        "slope_base": 2.4,
    },
    "local_buckling": {
        "template": ("subgraph:zonal_web_swap",),
        "base_ops": ("web_stiffener:longitudinal_double", "material_zone:root_Q460C", "plate_thickness:web_t20"),
        "expected_delta": {
            "broadband_z_ratio": -0.06,
            "broadband_y_ratio": -0.03,
            "buckling_ratio": -0.44,
            "uq_fragility": -0.05,
            "governing_freq_hz": 0.18,
        },
        "mse_weights": {
            "main_girder": 0.16,
            "portal_frame": 0.10,
            "web_diaphragm": 0.56,
            "deck_walkway": 0.08,
            "bracing_stays": 0.06,
            "splice_joint": 0.04,
        },
        "material": "custom_hybrid",
        "section": "twin_box_stepped",
        "slender_base": 6.4,
        "rails": 4,
        "asym_base": 0.04,
        "barrier_base": 0.22,
        "slope_base": 1.6,
    },
    "uq_fragility": {
        "template": ("mechanism:increase_splice_robustness",),
        "base_ops": ("splice_joint:bolted_haunch", "deck_material:6082-T6", "clearance_margin:widen_80mm"),
        "expected_delta": {
            "broadband_z_ratio": -0.10,
            "broadband_y_ratio": -0.09,
            "buckling_ratio": -0.08,
            "uq_fragility": -0.34,
            "governing_freq_hz": 0.35,
        },
        "mse_weights": {
            "main_girder": 0.12,
            "portal_frame": 0.12,
            "web_diaphragm": 0.10,
            "deck_walkway": 0.28,
            "bracing_stays": 0.06,
            "splice_joint": 0.32,
        },
        "material": "aluminum_deck",
        "section": "ribbed_t_beam",
        "slender_base": 9.3,
        "rails": 2,
        "asym_base": 0.09,
        "barrier_base": 0.38,
        "slope_base": 2.8,
    },
}

MODE_ORDER = tuple(REGIME_SPECS.keys())


def _make_synthetic_blind24_bridges(n_bridges: int = 24) -> dict[str, dict[str, Any]]:
    """Build deterministic multi-regime synthetic bridge cases (no real blind seeds)."""
    rng = np.random.default_rng(20261228)
    bridges: dict[str, dict[str, Any]] = {}
    for i in range(n_bridges):
        bid = f"SYN_B{i + 1:02d}"
        mode = MODE_ORDER[i % len(MODE_ORDER)]
        spec = REGIME_SPECS[mode]
        fp = BridgeRegimeFingerprint(
            bridge_id=bid,
            span_to_depth_ratio=float(spec["slender_base"] + rng.uniform(-0.7, 0.7)),
            rail_count=int(spec["rails"]),
            asymmetry_ratio=float(max(0.0, spec["asym_base"] + rng.uniform(-0.02, 0.02))),
            barrier_height_ratio=float(max(0.05, spec["barrier_base"] + rng.uniform(-0.04, 0.04))),
            slope_pct=float(spec["slope_base"] + rng.uniform(-0.35, 0.35)),
            material_regime=str(spec["material"]),
            section_kind=str(spec["section"]),
            wind_exposure_ratio=float(0.65 + rng.uniform(-0.15, 0.25)),
            engineering_release=False,
        )
        # Construct realistic baseline diagnosis where the governing physical violation matches `mode`.
        z_r = 1.42 + float(rng.uniform(0.0, 0.16)) if mode == "broadband_z_resonance" else 0.78 + float(rng.uniform(0.0, 0.10))
        y_r = 1.44 + float(rng.uniform(0.0, 0.16)) if mode == "broadband_y_sway" else 0.76 + float(rng.uniform(0.0, 0.10))
        b_r = 1.38 + float(rng.uniform(0.0, 0.15)) if mode == "local_buckling" else 0.74 + float(rng.uniform(0.0, 0.10))
        uq_f = 0.48 + float(rng.uniform(0.0, 0.14)) if mode == "uq_fragility" else 0.08 + float(rng.uniform(0.0, 0.05))
        freq = (
            float(rng.uniform(1.65, 2.95))
            if mode in ("broadband_z_resonance", "broadband_y_sway")
            else float(rng.uniform(3.45, 4.10))
        )
        mse = {
            k: max(0.01, float(v + rng.uniform(-0.02, 0.02)))
            for k, v in spec["mse_weights"].items()
        }
        diag = FailureDiagnosisVector(
            dominant_failure_mode=mode,
            broadband_z_ratio=z_r,
            broadband_y_ratio=y_r,
            governing_freq_hz=freq,
            mse_subsystem_weights=mse,
            clash_pair="none",
            buckling_ratio=b_r,
            uq_fragility=uq_f,
            stress_ratio=0.82,
            deflection_ratio=0.79,
            engineering_release=False,
        )
        bridges[bid] = {
            "bridge_id": bid,
            "mode": mode,
            "regime": fp,
            "diagnosis": diag,
            "true_ops": spec["base_ops"],
            "expected_delta": spec["expected_delta"],
        }
    return bridges


def _evaluate_synthetic_remedy(
    bridge: dict[str, Any],
    applied_ops: tuple[str, ...] | None,
    *,
    arm_mode: str,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Deterministic physical response model: matched operators cure failure mode; mismatched fail/regress."""
    diag: FailureDiagnosisVector = bridge["diagnosis"]
    # Score the transferable mechanism, never equality to source stock sizes.
    true_ops = REGIME_SPECS[bridge["mode"]]["template"]
    before_v = diag.governing_violation_score()

    noise = float(rng.normal(0.0, 0.025))
    if arm_mode == "M_None" or not applied_ops:
        # Blind local search within tight budget achieves only modest reduction.
        reduction = max(0.0, 0.24 + noise)
        budget_used = 12
        solved = (before_v - reduction) <= 0.18
    else:
        overlap = len(set(applied_ops) & set(true_ops)) / float(len(true_ops))
        if overlap >= 0.99:
            # Physically matched causal remedy cures governing violation cleanly & rapidly.
            reduction = max(0.0, 0.56 + noise)
            budget_used = 6
            solved = (before_v - reduction) <= 0.18
        else:
            # Mechanism-mismatched placebo remedy wastes budget and barely helps or mildly worsens physics.
            reduction = 0.08 + noise
            budget_used = 12
            solved = (before_v - reduction) <= 0.18

    after_v = max(0.0, before_v - reduction)
    # Primary metric combines violation reduction and budget efficiency (higher is better).
    primary_score = float(reduction + (0.25 if solved else 0.0) - 0.01 * budget_used)
    return {
        "before_violation": before_v,
        "after_violation": after_v,
        "violation_reduction": float(before_v - after_v),
        "solved": bool(solved),
        "budget_used": int(budget_used),
        "primary_metric": primary_score,
        "verified_zero_clash": True,
    }


# ---------------------------------------------------------------------------
# 1. Schema Immutability, Canonical Hashing & Permanent engineering_release=False
# ---------------------------------------------------------------------------


def test_schema_frozen_json_and_non_release_invariant():
    assert ENGINEERING_RELEASE is False

    fp = BridgeRegimeFingerprint(
        bridge_id="B01",
        span_to_depth_ratio=10.5,
        rail_count=2,
        asymmetry_ratio=0.04,
        barrier_height_ratio=0.25,
        slope_pct=1.5,
        material_regime="steel",
        section_kind="box",
    )
    diag = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.45,
        broadband_y_ratio=0.80,
        governing_freq_hz=2.15,
        mse_subsystem_weights={"main_girder": 0.7, "portal_frame": 0.3},
        clash_pair="none",
        buckling_ratio=0.85,
        uq_fragility=0.12,
    )
    card = CausalSkillCard(
        skill_id="SK_001",
        source_bridge_id="B01",
        arrival_index=0,
        regime_fingerprint=fp,
        regime_cluster=fp.regime_cluster_id(),
        failure_diagnosis=diag,
        operator_sequence=("depth_profile:fish_belly",),
        expected_delta_vector={"broadband_z_ratio": -0.45},
        mechanism_signature={"target_failure_mode": "broadband_z_resonance"},
        verified_zero_clash=True,
        source_physics_sha256="a" * 64,
    )
    boundary = AntiPatternBoundary(
        boundary_id="AP_001",
        skill_id="SK_001",
        regime_cluster=fp.regime_cluster_id(),
        center_regime=fp,
        center_diagnosis=diag,
        exclusion_radius=1.2,
        penalty_radius=2.2,
        failure_reason="worsened_governing_violation",
        observed_violation_delta=0.35,
        induced_clash=False,
        source_bridge_id="B02",
        arrival_index=1,
        severity=0.7,
    )
    rec = RetrievalRecommendation(
        rank=1,
        skill_id="SK_001",
        source_bridge_id="B01",
        regime_cluster=fp.regime_cluster_id(),
        dominant_failure_mode="broadband_z_resonance",
        operator_sequence=("depth_profile:fish_belly",),
        expected_delta_vector={"broadband_z_ratio": -0.45},
        matched_mechanism={"failure_mode_match": True},
        physical_similarity=0.92,
        regime_distance=0.15,
        diagnosis_cosine=0.96,
        posterior_credibility=0.75,
        credibility_alpha=3.0,
        credibility_beta=1.0,
        negative_transfer_penalty=1.0,
        effective_score=0.69,
    )
    trial = TrialOutcomeRecord(
        trial_id="TR_001",
        bridge_id="B01",
        order_id="Order_A",
        arrival_index=0,
        arm_id="M_TrueCausalSkill",
        backbone_id="primary_llm",
        seed=313,
        observed_prefix_bridge_ids=(),
        prefix_digest_sha256="b" * 64,
        solved=True,
        primary_metric=0.75,
        metrics={"hv": 0.81},
        budget_used=6,
        verified_zero_clash=True,
    )

    for obj in (fp, diag, card, boundary, rec, trial):
        d = obj.to_dict()
        assert d["engineering_release"] is False
        assert obj.engineering_release is False
        encoded = canonical_json(obj)
        parsed = json.loads(encoded)
        assert parsed["engineering_release"] is False
        assert len(obj.content_sha256()) == 64
        assert obj.content_sha256() == sha256_canonical(d)

    # Frozen immutability checks (top-level attributes AND nested mappings).
    with pytest.raises((FrozenInstanceError, AttributeError)):
        fp.rail_count = 4  # type: ignore[misc]
    with pytest.raises(TypeError):
        diag.mse_subsystem_weights["main_girder"] = 0.99  # type: ignore[index]
    with pytest.raises(TypeError):
        card.expected_delta_vector["broadband_z_ratio"] = 0.0  # type: ignore[index]

    # Permanent engineering_release=False enforcement.
    with pytest.raises(ValueError, match="engineering_release"):
        BridgeRegimeFingerprint(
            span_to_depth_ratio=9.0,
            rail_count=2,
            asymmetry_ratio=0.0,
            barrier_height_ratio=0.1,
            slope_pct=1.0,
            material_regime="steel",
            section_kind="box",
            engineering_release=True,
        )
    with pytest.raises(ValueError, match="engineering_release"):
        FailureDiagnosisVector(
            dominant_failure_mode="broadband_z_resonance",
            broadband_z_ratio=1.1,
            broadband_y_ratio=0.8,
            governing_freq_hz=2.0,
            mse_subsystem_weights={"main_girder": 1.0},
            engineering_release=True,
        )
    with pytest.raises(ValueError, match="finite"):
        FailureDiagnosisVector(
            dominant_failure_mode="broadband_z_resonance",
            broadband_z_ratio=float("nan"),
            broadband_y_ratio=0.8,
            governing_freq_hz=2.0,
            mse_subsystem_weights={"main_girder": 1.0},
        )


# ---------------------------------------------------------------------------
# 2. CausalSkillGraph: Prefix Ingestion, M_TrueCausalSkill vs M_Shuffled vs M_None
#    + Blind-24 Anti-Pseudoreplication (24 bridges x 3 orders -> N == 24, NOT 72!)
# ---------------------------------------------------------------------------


def test_causal_skill_graph_beats_placebo_and_none_on_blind24_3orders():
    bridges = _make_synthetic_blind24_bridges(24)
    bridge_ids = list(bridges.keys())
    orders = generate_counterbalanced_orders(
        bridge_ids, order_names=("Order_A", "Order_B", "Order_C"), seed=20261228
    )
    assert set(orders.keys()) == {"Order_A", "Order_B", "Order_C"}
    assert len({orders["Order_A"], orders["Order_B"], orders["Order_C"]}) == 3

    arms = ("M_None", "M_Shuffled", "M_TrueCausalSkill")
    scheduler = PrefixStreamScheduler(orders, allowed_arms=arms)
    trials: list[TrialOutcomeRecord] = []

    placebo_length_checks = 0
    placebo_mismatch_hits = 0
    placebo_mismatch_total = 0

    for order_id, order_seq in orders.items():
        for arm_id in arms:
            graph = CausalSkillGraph(use_mahalanobis=True)
            for arrival_idx, bid in enumerate(order_seq):
                bridge = bridges[bid]
                prefix_records = scheduler.completed_records(arm_id, order_id, seed=313, backbone_id="synthetic_v1")
                digest = scheduler.assert_prefix_isolation(
                    arm_id=arm_id,
                    order_id=order_id,
                    target_bridge_id=bid,
                    arrival_index=arrival_idx,
                    observed_records=prefix_records,
                    seed=313,
                    backbone_id="synthetic_v1",
                )

                applied_ops: tuple[str, ...] | None = None
                matching_prefix = any(c.target_regime == bridge["mode"] and c.applies_to(bridge["regime"])
                                      for c in graph.cards)
                if not matching_prefix:
                    assert not graph.retrieve(query_regime=bridge["regime"], query_diagnosis=bridge["diagnosis"],
                                              current_arrival_index=arrival_idx, exclude_bridge_id=bid)
                if arm_id == "M_TrueCausalSkill" and matching_prefix:
                    recs = graph.retrieve(
                        query_regime=bridge["regime"],
                        query_diagnosis=bridge["diagnosis"],
                        top_k=3,
                        current_arrival_index=arrival_idx,
                        exclude_bridge_id=bid,
                    )
                    assert len(recs) >= 1
                    top_rec = recs[0]
                    assert top_rec.engineering_release is False
                    assert top_rec.advisory_only is True
                    assert isinstance(top_rec.matched_mechanism, (dict, type(top_rec.matched_mechanism)))
                    assert "failure_mode_match" in top_rec.matched_mechanism
                    assert "dominant_mse_subsystem_match" in top_rec.matched_mechanism
                    applied_ops = top_rec.operator_sequence

                elif arm_id == "M_Shuffled" and matching_prefix:
                    placebo_graph = build_shuffled_placebo_graph(graph, seed=20261228 + arrival_idx)
                    true_summary = graph.payload_token_summary()
                    plac_summary = placebo_graph.payload_token_summary()
                    assert plac_summary["card_count"] == true_summary["card_count"]
                    assert plac_summary["total_operators"] == true_summary["total_operators"]
                    assert plac_summary["total_delta_entries"] == true_summary["total_delta_entries"]
                    assert plac_summary["total_core_payload_chars"] == true_summary["total_core_payload_chars"]
                    placebo_length_checks += 1

                    if len({c.failure_diagnosis.dominant_failure_mode for c in graph.cards}) >= 2:
                        for tc, pc in zip(graph.cards, placebo_graph.cards):
                            placebo_mismatch_total += 1
                            if pc.operator_sequence != tc.operator_sequence:
                                placebo_mismatch_hits += 1

                    recs = placebo_graph.retrieve(
                        query_regime=bridge["regime"],
                        query_diagnosis=bridge["diagnosis"],
                        top_k=3,
                        current_arrival_index=arrival_idx,
                        exclude_bridge_id=bid,
                    )
                    assert len(recs) >= 1
                    assert recs[0].is_placebo is True
                    applied_ops = recs[0].operator_sequence

                eval_rng = np.random.default_rng(
                    int(sha256_canonical({"bid": bid, "order": order_id, "arm": arm_id})[:8], 16)
                )
                outcome = _evaluate_synthetic_remedy(bridge, applied_ops, arm_mode=arm_id, rng=eval_rng)

                rec_obj = TrialOutcomeRecord(
                    trial_id=f"{arm_id}_{order_id}_{bid}",
                    bridge_id=bid,
                    order_id=order_id,
                    arrival_index=arrival_idx,
                    arm_id=arm_id,
                    backbone_id="synthetic_v1",
                    seed=313,
                    observed_prefix_bridge_ids=tuple(r.bridge_id for r in prefix_records),
                    prefix_digest_sha256=digest,
                    solved=outcome["solved"],
                    primary_metric=outcome["primary_metric"],
                    metrics={
                        "violation_reduction": outcome["violation_reduction"],
                        "budget_used": float(outcome["budget_used"]),
                    },
                    budget_used=outcome["budget_used"],
                    verified_zero_clash=outcome["verified_zero_clash"],
                    engineering_release=False,
                )
                scheduler.record_completion(rec_obj)
                trials.append(rec_obj)

                # A distinct, paired synthetic intervention is revealed only
                # after completion, identically for both memory arms. The
                # scored trial may have failed or applied different operators.
                if arm_id in ("M_TrueCausalSkill", "M_Shuffled"):
                    before = bridge["diagnosis"]
                    after = replace(before, broadband_z_ratio=0.60*before.broadband_z_ratio,
                                    broadband_y_ratio=0.60*before.broadband_y_ratio,
                                    buckling_ratio=0.60*before.buckling_ratio, uq_fragility=0.)
                    residual = after.governing_violation_score()
                    assert residual == 0.
                    graph.ingest_completed_bridge(
                        bid,
                        arrival_idx,
                        regime_fingerprint=bridge["regime"],
                        failure_diagnosis=bridge["diagnosis"],
                        operator_sequence=bridge["true_ops"],
                        expected_delta_vector=bridge["expected_delta"],
                        verified_zero_clash=True,
                        source_physics_sha256=sha256_canonical([bid, bridge["true_ops"], after]),
                        before_violation=before.governing_violation_score(),
                        after_violation=residual, source_passed=residual == 0.,
                    )

    audit = scheduler.audit_schedule_integrity()
    assert audit["passed"] is True
    assert audit["n_records"] == 24 * 3 * 3
    assert audit["engineering_release"] is False

    assert placebo_length_checks > 0
    assert placebo_mismatch_total > 0
    assert (placebo_mismatch_hits / placebo_mismatch_total) >= 0.95

    contrasts_spec = [
        {
            "contrast_id": "true_vs_shuffled_primary",
            "arm_a": "M_TrueCausalSkill",
            "arm_b": "M_Shuffled",
            "metric": "primary_metric",
            "family_group": "primary",
        },
        {
            "contrast_id": "true_vs_none_primary",
            "arm_a": "M_TrueCausalSkill",
            "arm_b": "M_None",
            "metric": "primary_metric",
            "family_group": "primary",
        },
        {
            "contrast_id": "true_vs_shuffled_solved",
            "arm_a": "M_TrueCausalSkill",
            "arm_b": "M_Shuffled",
            "metric": "solved",
            "family_group": "primary",
        },
        {
            "contrast_id": "shuffled_vs_none_primary",
            "arm_a": "M_Shuffled",
            "arm_b": "M_None",
            "metric": "primary_metric",
            "family_group": "secondary",
        },
    ]

    report = analyze_bridge_clustered_contrasts(
        trials,
        contrasts_spec,
        alpha_fwer=0.05,
        n_mc_permutations=20000,
        n_bootstrap=5000,
        rng_seed=20261228,
    )
    assert isinstance(report, CounterfactualStatsReport)
    assert report.engineering_release is False
    assert report.pseudoreplication_guard_verified is True
    # ANTI-PSEUDOREPLICATION HARD ASSERTION: 24 bridges x 3 orders MUST yield N == 24 (NOT 72!).
    assert report.n_independent_bridges == 24
    assert report.n_orders_observed == 3
    assert report.n_raw_records == 216

    by_cid = {c.contrast_id: c for c in report.contrasts}
    for c in report.contrasts:
        assert c.n_independent_bridges == 24
        assert c.n_raw_trial_pairs == 72
        assert c.permutation_method == "monte_carlo_sign_flip"
        assert c.n_permutations >= 20000
        assert c.engineering_release is False

    c_vs_shuf = by_cid["true_vs_shuffled_primary"]
    c_vs_none = by_cid["true_vs_none_primary"]
    c_solved = by_cid["true_vs_shuffled_solved"]
    assert c_vs_shuf.mean_delta > 0.30
    assert c_vs_shuf.ci_95_low > 0.0
    assert c_vs_shuf.significant_holm is True
    assert c_vs_none.mean_delta > 0.15
    assert c_vs_none.ci_95_low > 0.0
    assert c_vs_none.significant_holm is True
    assert c_solved.mean_delta > 0.30
    assert c_solved.significant_holm is True
    # Verify M_Shuffled placebo does NOT beat M_None!
    assert by_cid["shuffled_vs_none_primary"].mean_delta < 0.0


# ---------------------------------------------------------------------------
# 3. Negative-Transfer Circuit Breaker & AntiPatternBoundary Regime Isolation
# ---------------------------------------------------------------------------


def test_negative_transfer_breaker_suppresses_failing_regime_but_keeps_valid_regime_active():
    graph = CausalSkillGraph(
        breaker=NegativeTransferBreaker(
            prior_alpha=2.0,
            prior_beta=1.0,
            max_negative_events=2,
            trip_on_clash=True,
            default_exclusion_radius=1.25,
            default_penalty_radius=2.60,
        )
    )

    # Valid regime: compact 2-rail symmetric steel box bridge.
    valid_regime = BridgeRegimeFingerprint(
        bridge_id="B_VALID_SRC",
        span_to_depth_ratio=6.5,
        rail_count=2,
        asymmetry_ratio=0.01,
        barrier_height_ratio=0.12,
        slope_pct=1.0,
        material_regime="steel",
        section_kind="box",
    )
    valid_diag = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.42,
        broadband_y_ratio=0.72,
        governing_freq_hz=2.10,
        mse_subsystem_weights={"main_girder": 0.65, "portal_frame": 0.20, "web_diaphragm": 0.15},
        buckling_ratio=0.78,
        uq_fragility=0.06,
    )
    card = graph.ingest_completed_bridge(
        "B_VALID_SRC",
        0,
        regime_fingerprint=valid_regime,
        failure_diagnosis=valid_diag,
        operator_sequence=("depth_profile:fish_belly", "chord_flange:upsize_t24"),
        expected_delta_vector={"broadband_z_ratio": -0.45, "buckling_ratio": -0.05},
        verified_zero_clash=True,
        source_physics_sha256="1" * 64,
        before_violation=0.58,
        after_violation=0.0,
        source_passed=True,
    )
    orig_upper_slender = card.applicable_regime_bounds["span_to_depth_ratio"][1]

    # Positive transfer in valid regime raises credibility.
    valid_query_regime = BridgeRegimeFingerprint(
        bridge_id="B_VALID_Q",
        span_to_depth_ratio=6.7,
        rail_count=2,
        asymmetry_ratio=0.02,
        barrier_height_ratio=0.14,
        slope_pct=1.1,
        material_regime="steel",
        section_kind="box",
    )
    valid_after_diag = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=0.90,
        broadband_y_ratio=0.70,
        governing_freq_hz=3.55,
        mse_subsystem_weights={"main_girder": 0.60, "portal_frame": 0.25, "web_diaphragm": 0.15},
        buckling_ratio=0.75,
        uq_fragility=0.04,
    )
    pos_res = graph.record_transfer_outcome(
        skill_id=card.skill_id,
        target_bridge_id="B_VALID_Q",
        arrival_index=1,
        target_regime=valid_query_regime,
        before_diagnosis=valid_diag,
        after_diagnosis=valid_after_diag,
    )
    assert pos_res["is_negative_transfer"] is False
    valid_cluster = valid_query_regime.regime_cluster_id()
    valid_cred_before = graph.breaker.get_credibility(card.skill_id, valid_cluster)
    assert valid_cred_before["posterior_credibility"] > (2.0 / 3.0)
    assert valid_cred_before["circuit_open"] is False

    # Failing regime: slender 4-rail asymmetric tall-barrier hybrid bridge.
    failing_regime = BridgeRegimeFingerprint(
        bridge_id="B_FAIL_1",
        span_to_depth_ratio=12.8,
        rail_count=4,
        asymmetry_ratio=0.18,
        barrier_height_ratio=0.62,
        slope_pct=3.1,
        material_regime="hybrid",
        section_kind="twin_box_stepped",
    )
    failing_cluster = failing_regime.regime_cluster_id()
    assert failing_cluster != valid_cluster

    failing_before = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.35,
        broadband_y_ratio=0.95,
        governing_freq_hz=2.25,
        mse_subsystem_weights={"main_girder": 0.55, "portal_frame": 0.30, "web_diaphragm": 0.15},
        buckling_ratio=0.96,
        uq_fragility=0.12,
    )
    # Applying the compact steel skill in this slender asymmetric regime WORSENS violation & induces clash!
    failing_after_worse = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.52,
        broadband_y_ratio=1.30,
        governing_freq_hz=2.05,
        mse_subsystem_weights={"main_girder": 0.50, "portal_frame": 0.35, "web_diaphragm": 0.15},
        clash_pair="none",
        buckling_ratio=1.28,
        uq_fragility=0.25,
    )
    neg1 = graph.record_transfer_outcome(
        skill_id=card.skill_id,
        target_bridge_id="B_FAIL_1",
        arrival_index=2,
        target_regime=failing_regime,
        before_diagnosis=failing_before,
        after_diagnosis=failing_after_worse,
    )
    assert neg1["is_negative_transfer"] is True
    assert neg1["boundary_recorded"] is not None
    assert neg1["engineering_release"] is False

    boundaries = graph.breaker.list_boundaries(card.skill_id)
    assert len(boundaries) == 1
    assert boundaries[0].regime_cluster == failing_cluster
    assert boundaries[0].observed_violation_delta > 0.0
    assert boundaries[0].exclusion_radius > 0.0

    # Verify applicable_regime_bounds was narrowed away from the failing slender bridge!
    updated_card = graph.cards[0]
    assert updated_card.applicable_regime_bounds["span_to_depth_ratio"][1] <= orig_upper_slender

    # Credibility in failing regime dropped sharply; valid regime credibility is 100% UNCORRUPTED!
    fail_cred_1 = graph.breaker.get_credibility(card.skill_id, failing_cluster)
    assert fail_cred_1["posterior_credibility"] < (2.0 / 3.0)
    valid_cred_after_1 = graph.breaker.get_credibility(card.skill_id, valid_cluster)
    assert valid_cred_after_1["posterior_credibility"] == pytest.approx(valid_cred_before["posterior_credibility"])
    assert valid_cred_after_1["circuit_open"] is False

    # Second negative transfer (inducing geometric clash) trips circuit_open = True in failing regime!
    failing_after_clash = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.40,
        broadband_y_ratio=1.10,
        governing_freq_hz=2.15,
        mse_subsystem_weights={"main_girder": 0.55, "portal_frame": 0.30, "web_diaphragm": 0.15},
        clash_pair="barrier_left:fish_belly_chord",
        buckling_ratio=1.12,
        uq_fragility=0.20,
    )
    neg2 = graph.record_transfer_outcome(
        skill_id=card.skill_id,
        target_bridge_id="B_FAIL_2",
        arrival_index=3,
        target_regime=failing_regime,
        before_diagnosis=failing_before,
        after_diagnosis=failing_after_clash,
    )
    assert neg2["induced_clash"] is True
    fail_cred_2 = graph.breaker.get_credibility(card.skill_id, failing_cluster)
    assert fail_cred_2["circuit_open"] is True
    assert fail_cred_2["posterior_credibility"] < fail_cred_1["posterior_credibility"]

    # Retrieval in failing regime AUTOMATICALLY SUPPRESSES the harmful skill!
    recs_failing = graph.retrieve(
        query_regime=failing_regime,
        query_diagnosis=failing_before,
        top_k=3,
        current_arrival_index=4,
    )
    assert recs_failing == ()

    # Retrieval in valid regime STILL RETURNS the skill at rank 1 with full credibility and no penalty!
    recs_valid = graph.retrieve(
        query_regime=valid_query_regime,
        query_diagnosis=valid_diag,
        top_k=3,
        current_arrival_index=4,
    )
    assert len(recs_valid) == 1
    assert recs_valid[0].skill_id == card.skill_id
    assert recs_valid[0].circuit_open is False
    assert recs_valid[0].negative_transfer_penalty == pytest.approx(1.0)
    assert recs_valid[0].posterior_credibility == pytest.approx(valid_cred_before["posterior_credibility"])


def test_negative_transfer_boundary_tapered_penalty_shell():
    """Verify explicit exclusion radius blocks nearby queries and penalty shell smoothly attenuates mid-range."""
    graph = CausalSkillGraph(
        breaker=NegativeTransferBreaker(
            prior_alpha=3.0,
            prior_beta=1.0,
            max_negative_events=3,
            credibility_trip_threshold=0.20,
            prob_unreliable_trip=0.95,
            default_exclusion_radius=0.80,
            default_penalty_radius=2.20,
        ),
        use_mahalanobis=False,
    )
    src_regime = BridgeRegimeFingerprint(
        bridge_id="SRC",
        span_to_depth_ratio=8.0,
        rail_count=2,
        asymmetry_ratio=0.0,
        barrier_height_ratio=0.10,
        slope_pct=1.0,
        material_regime="steel",
        section_kind="box",
    )
    diag = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.35,
        broadband_y_ratio=0.75,
        governing_freq_hz=2.10,
        mse_subsystem_weights={"main_girder": 0.70, "portal_frame": 0.30},
    )
    card = graph.ingest_completed_bridge(
        "SRC",
        0,
        regime_fingerprint=src_regime,
        failure_diagnosis=diag,
        operator_sequence=("depth_profile:fish_belly",),
        expected_delta_vector={"broadband_z_ratio": -0.40},
        verified_zero_clash=True,
        source_physics_sha256="2" * 64,
    )
    fail_center = BridgeRegimeFingerprint(
        bridge_id="FAIL_C",
        span_to_depth_ratio=13.0,
        rail_count=4,
        asymmetry_ratio=0.20,
        barrier_height_ratio=0.60,
        slope_pct=3.0,
        material_regime="steel",
        section_kind="box",
    )
    worse_diag = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.55,
        broadband_y_ratio=0.80,
        governing_freq_hz=2.05,
        mse_subsystem_weights={"main_girder": 0.70, "portal_frame": 0.30},
    )
    graph.record_transfer_outcome(
        skill_id=card.skill_id,
        target_bridge_id="FAIL_C",
        arrival_index=1,
        target_regime=fail_center,
        before_diagnosis=diag,
        after_diagnosis=worse_diag,
    )
    # Query right inside exclusion_radius is suppressed even while circuit is still closed.
    near_fail = replace(fail_center, bridge_id="NEAR_FAIL", span_to_depth_ratio=13.2)
    assert graph.retrieve(query_regime=near_fail, query_diagnosis=diag, current_arrival_index=2) == ()

    # Query inside tapered penalty shell (between exclusion_radius=0.80 and penalty_radius=2.20) gets 0 < pen < 1.
    mid_shell = replace(
        fail_center,
        bridge_id="MID_SHELL",
        span_to_depth_ratio=11.0,
        rail_count=3,
        asymmetry_ratio=0.05,
        barrier_height_ratio=0.45,
    )
    recs_mid = graph.retrieve(query_regime=mid_shell, query_diagnosis=diag, current_arrival_index=2)
    assert len(recs_mid) == 1
    assert 0.0 < recs_mid[0].negative_transfer_penalty < 1.0
    assert recs_mid[0].matched_mechanism["triggered_boundary_ids"]

    # Query back in the valid source regime is completely unpenalized.
    recs_ok = graph.retrieve(query_regime=replace(src_regime, bridge_id="OK_Q"), query_diagnosis=diag, current_arrival_index=2)
    assert len(recs_ok) == 1
    assert recs_ok[0].negative_transfer_penalty == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# 4. Strict Prefix-Only Ingestion & PrefixStreamScheduler Leakage Guardrails
# ---------------------------------------------------------------------------


def test_skill_graph_prefix_ingestion_and_retrieval_guardrails():
    graph = CausalSkillGraph()
    fp = BridgeRegimeFingerprint(
        bridge_id="B01",
        span_to_depth_ratio=9.0,
        rail_count=2,
        asymmetry_ratio=0.0,
        barrier_height_ratio=0.1,
        slope_pct=1.0,
        material_regime="steel",
        section_kind="box",
    )
    diag = FailureDiagnosisVector(
        dominant_failure_mode="broadband_z_resonance",
        broadband_z_ratio=1.35,
        broadband_y_ratio=0.80,
        governing_freq_hz=2.1,
        mse_subsystem_weights={"main_girder": 0.7, "portal_frame": 0.3},
    )

    # Reject clashing / unverified positive promotion.
    with pytest.raises(ValueError, match="verified_zero_clash"):
        graph.ingest_completed_bridge(
            "B01",
            0,
            regime_fingerprint=fp,
            failure_diagnosis=diag,
            operator_sequence=("depth_profile:fish_belly",),
            expected_delta_vector={"broadband_z_ratio": -0.3},
            verified_zero_clash=False,
            source_physics_sha256="a" * 64,
        )

    # Reject non-improving skill promotion.
    with pytest.raises(ValueError, match="non-improving"):
        graph.ingest_completed_bridge(
            "B01",
            0,
            regime_fingerprint=fp,
            failure_diagnosis=diag,
            operator_sequence=("depth_profile:fish_belly",),
            expected_delta_vector={"broadband_z_ratio": -0.3},
            verified_zero_clash=True,
            source_physics_sha256="a" * 64,
            before_violation=0.30,
            after_violation=0.35,
        )

    # Valid ingestion at index 1.
    graph.ingest_completed_bridge(
        "B02",
        1,
        regime_fingerprint=fp,
        failure_diagnosis=diag,
        operator_sequence=("depth_profile:fish_belly",),
        expected_delta_vector={"broadband_z_ratio": -0.3},
        verified_zero_clash=True,
        source_physics_sha256="b" * 64,
    )

    # Reject out-of-order ingestion (arrival_index 0 < 1).
    with pytest.raises(CausalLeakageError, match="Out-of-order"):
        graph.ingest_completed_bridge(
            "B01",
            0,
            regime_fingerprint=fp,
            failure_diagnosis=diag,
            operator_sequence=("web_topology:k_brace",),
            expected_delta_vector={"broadband_z_ratio": -0.2},
            verified_zero_clash=True,
            source_physics_sha256="c" * 64,
        )

    # Reject duplicate bridge at different index.
    with pytest.raises(CausalLeakageError, match="Duplicate bridge"):
        graph.ingest_completed_bridge(
            "B02",
            2,
            regime_fingerprint=fp,
            failure_diagnosis=diag,
            operator_sequence=("web_topology:k_brace",),
            expected_delta_vector={"broadband_z_ratio": -0.2},
            verified_zero_clash=True,
            source_physics_sha256="d" * 64,
        )

    # Reject arrival index collision with different bridge_id.
    with pytest.raises(CausalLeakageError, match="collision"):
        graph.ingest_completed_bridge(
            "B03",
            1,
            regime_fingerprint=fp,
            failure_diagnosis=diag,
            operator_sequence=("web_topology:k_brace",),
            expected_delta_vector={"broadband_z_ratio": -0.2},
            verified_zero_clash=True,
            source_physics_sha256="e" * 64,
        )

    # Strict retrieval guard catches querying at arrival_index <= card.arrival_index or same bridge.
    with pytest.raises(CausalLeakageError, match="Prefix leakage"):
        graph.retrieve(query_regime=fp, query_diagnosis=diag, current_arrival_index=1)
    with pytest.raises(CausalLeakageError, match="Same-bridge leakage"):
        graph.retrieve(query_regime=fp, query_diagnosis=diag, current_arrival_index=2, exclude_bridge_id="B02")


def test_prefix_stream_scheduler_catches_future_and_cross_arm_leakage():
    orders = {
        "Order_A": ("B1", "B2", "B3", "B4"),
        "Order_B": ("B4", "B3", "B2", "B1"),
    }
    sched = PrefixStreamScheduler(orders, allowed_arms=("M_None", "M_TrueCausalSkill"))

    # Commit index 0 (B1) for both arms in Order_A, and index 0 (B4) for M_TrueCausalSkill in Order_B.
    rec_a0_true = TrialOutcomeRecord(
        trial_id="T_A0_TRUE",
        bridge_id="B1",
        order_id="Order_A",
        arrival_index=0,
        arm_id="M_TrueCausalSkill",
        backbone_id="primary",
        seed=313,
        observed_prefix_bridge_ids=(),
        prefix_digest_sha256=sched.prefix_digest("M_TrueCausalSkill", "Order_A", 0, seed=313, backbone_id="primary"),
        solved=True,
        primary_metric=0.60,
        metrics={},
        budget_used=5,
        verified_zero_clash=True,
    )
    sched.record_completion(rec_a0_true)

    rec_a0_none = TrialOutcomeRecord(
        trial_id="T_A0_NONE",
        bridge_id="B1",
        order_id="Order_A",
        arrival_index=0,
        arm_id="M_None",
        backbone_id="primary",
        seed=313,
        observed_prefix_bridge_ids=(),
        prefix_digest_sha256=sched.prefix_digest("M_None", "Order_A", 0, seed=313, backbone_id="primary"),
        solved=False,
        primary_metric=0.20,
        metrics={},
        budget_used=10,
        verified_zero_clash=True,
    )
    sched.record_completion(rec_a0_none)

    rec_b0_true = TrialOutcomeRecord(
        trial_id="T_B0_TRUE",
        bridge_id="B4",
        order_id="Order_B",
        arrival_index=0,
        arm_id="M_TrueCausalSkill",
        backbone_id="primary",
        seed=313,
        observed_prefix_bridge_ids=(),
        prefix_digest_sha256=sched.prefix_digest("M_TrueCausalSkill", "Order_B", 0, seed=313, backbone_id="primary"),
        solved=True,
        primary_metric=0.55,
        metrics={},
        budget_used=6,
        verified_zero_clash=True,
    )
    sched.record_completion(rec_b0_true)

    # 1. Cross-arm contamination MUST fail.
    with pytest.raises(PrefixLeakageError, match="Cross-arm"):
        sched.assert_prefix_isolation(
            arm_id="M_TrueCausalSkill",
            order_id="Order_A",
            target_bridge_id="B2",
            arrival_index=1,
            observed_records=[rec_a0_none],
            seed=313,
            backbone_id="primary",
        )

    # 2. Cross-order contamination MUST fail.
    with pytest.raises(PrefixLeakageError, match="Cross-order"):
        sched.assert_prefix_isolation(
            arm_id="M_TrueCausalSkill",
            order_id="Order_A",
            target_bridge_id="B2",
            arrival_index=1,
            observed_records=[rec_b0_true],
            seed=313,
            backbone_id="primary",
        )

    # 3. Future-bridge leakage MUST fail.
    future_rec = TrialOutcomeRecord(
        trial_id="T_FUTURE",
        bridge_id="B3",
        order_id="Order_A",
        arrival_index=2,
        arm_id="M_TrueCausalSkill",
        backbone_id="primary",
        seed=313,
        observed_prefix_bridge_ids=("B1", "B2"),
        prefix_digest_sha256="f" * 64,
        solved=True,
        primary_metric=0.70,
        metrics={},
        budget_used=5,
        verified_zero_clash=True,
    )
    with pytest.raises(PrefixLeakageError, match="Future-bridge"):
        sched.assert_prefix_isolation(
            arm_id="M_TrueCausalSkill",
            order_id="Order_A",
            target_bridge_id="B2",
            arrival_index=1,
            observed_records=[rec_a0_true, future_rec],
            seed=313,
            backbone_id="primary",
        )

    # 4. Same-bridge leakage MUST fail.
    same_rec = replace(rec_a0_true, trial_id="T_SAME", bridge_id="B2", arrival_index=1)
    with pytest.raises(PrefixLeakageError, match="Same-bridge"):
        sched.assert_prefix_isolation(
            arm_id="M_TrueCausalSkill",
            order_id="Order_A",
            target_bridge_id="B2",
            arrival_index=1,
            observed_records=[rec_a0_true, same_rec],
            seed=313,
            backbone_id="primary",
        )

    # 5. Tampered prefix digest on record_completion MUST fail.
    bad_digest_rec = TrialOutcomeRecord(
        trial_id="T_A1_BAD",
        bridge_id="B2",
        order_id="Order_A",
        arrival_index=1,
        arm_id="M_TrueCausalSkill",
        backbone_id="primary",
        seed=313,
        observed_prefix_bridge_ids=("B1",),
        prefix_digest_sha256="0" * 64,
        solved=True,
        primary_metric=0.65,
        metrics={},
        budget_used=5,
        verified_zero_clash=True,
    )
    with pytest.raises(PrefixLeakageError, match="Invalid prefix_digest_sha256"):
        sched.record_completion(bad_digest_rec)


# ---------------------------------------------------------------------------
# 5. Preregistration Sealing & Tampering / Budget / Continuation Script Audit
# ---------------------------------------------------------------------------


def test_preregistration_catches_code_tampering_budget_overrun_and_unauthorized_continuation(tmp_path: Path):
    code_a = tmp_path / "skill_graph.py"
    code_b = tmp_path / "blind24_protocol.py"
    cont_ok = tmp_path / "run_blind24_authorized.py"
    cont_rogue = tmp_path / "resume_ad_hoc_fix.py"

    code_a.write_text("# frozen causal skill code v1\n", encoding="utf-8")
    code_b.write_text("# frozen blind24 protocol v1\n", encoding="utf-8")
    cont_ok.write_text("# authorized continuation script v1\n", encoding="utf-8")
    cont_rogue.write_text("# undocumented ad-hoc continuation script\n", encoding="utf-8")

    grammar = {"operators": ["depth_profile:fish_belly", "portal_stays:spatial_xz", "web_topology:k_brace"]}
    gen_spec = {"n_bridges": 24, "strata": ["compact", "asymmetric", "triple", "quad"], "seed_commitment": "locked"}
    orders = generate_counterbalanced_orders([f"B{i:02d}" for i in range(1, 7)], seed=20261228)
    hyps = [
        {
            "contrast_id": "H1",
            "arm_a": "M_TrueCausalSkill",
            "arm_b": "M_Shuffled",
            "metric": "primary_metric",
        }
    ]

    spec = seal_preregistration(
        spec_id="PREREG_L4_SYNTH_001",
        arrival_orders=orders,
        arms=("M_None", "M_Shuffled", "M_TrueCausalSkill"),
        hypothesis_family=hyps,
        budget_cap_per_bridge=12,
        total_budget_cap=40,
        code_files={"skill_graph.py": code_a, "blind24_protocol.py": code_b},
        action_grammar=grammar,
        bridge_generator_spec=gen_spec,
        continuation_scripts={"run_blind24_authorized.py": cont_ok},
        sealed_utc="2026-12-28T00:00:00+00:00",
    )
    assert isinstance(spec, PreregistrationSpec)
    assert spec.engineering_release is False

    # Clean audit passes.
    clean = verify_preregistration_integrity(
        spec,
        code_files={"skill_graph.py": code_a, "blind24_protocol.py": code_b},
        action_grammar=grammar,
        bridge_generator_spec=gen_spec,
        executed_continuation_scripts={"run_blind24_authorized.py": cont_ok},
    )
    assert clean["passed"] is True
    assert clean["engineering_release"] is False

    # 1. Catch tampered code hash.
    code_a.write_text("# silently patched post-hoc!\n", encoding="utf-8")
    with pytest.raises(PreregistrationIntegrityError, match="Tampered code hash"):
        verify_preregistration_integrity(
            spec,
            code_files={"skill_graph.py": code_a, "blind24_protocol.py": code_b},
        )
    # Restore code_a for subsequent checks.
    code_a.write_text("# frozen causal skill code v1\n", encoding="utf-8")

    # 2. Catch tampered spec field (budget cap silently raised post-hoc).
    tampered_spec = replace(spec, budget_cap_per_bridge=20)
    with pytest.raises(PreregistrationIntegrityError, match="Preregistration seal mismatch"):
        verify_preregistration_integrity(tampered_spec)

    # 2b. Catch altered action grammar or bridge generator specification.
    with pytest.raises(PreregistrationIntegrityError, match="Action grammar hash mismatch"):
        verify_preregistration_integrity(spec, action_grammar={"operators": ["depth_profile:fish_belly"]})
    with pytest.raises(PreregistrationIntegrityError, match="Bridge generator spec hash mismatch"):
        verify_preregistration_integrity(spec, bridge_generator_spec={"n_bridges": 24, "seed_commitment": "unlocked"})

    # 3. Catch unauthorized undocumented continuation script.
    with pytest.raises(PreregistrationIntegrityError, match="Unauthorized undocumented continuation script"):
        verify_preregistration_integrity(
            spec,
            executed_continuation_scripts={"resume_ad_hoc_fix.py": cont_rogue},
        )

    # 4. Catch modified authorized continuation script.
    cont_ok.write_text("# silently modified continuation script!\n", encoding="utf-8")
    with pytest.raises(PreregistrationIntegrityError, match="Modified continuation script"):
        verify_preregistration_integrity(
            spec,
            executed_continuation_scripts={"run_blind24_authorized.py": cont_ok},
        )

    # 4b. Catch unauthorized continuation script hash embedded in TrialOutcomeRecord.
    rogue_trial = TrialOutcomeRecord(
        trial_id="T_ROGUE_SCRIPT",
        bridge_id=orders["Order_A"][0],
        order_id="Order_A",
        arrival_index=0,
        arm_id="M_TrueCausalSkill",
        backbone_id="primary",
        seed=313,
        observed_prefix_bridge_ids=(),
        prefix_digest_sha256="a" * 64,
        solved=True,
        primary_metric=0.75,
        metrics={},
        budget_used=6,
        verified_zero_clash=True,
        continuation_script_sha256="e" * 64,
    )
    with pytest.raises(PreregistrationIntegrityError, match="unauthorized continuation script hash"):
        verify_preregistration_integrity(spec, trials=[rogue_trial])

    # 5. Catch per-bridge budget overrun in trials.
    ok_cont_hash = spec.continuation_script_hashes["run_blind24_authorized.py"]
    over_bridge_trial = TrialOutcomeRecord(
        trial_id="T_OVER",
        bridge_id=orders["Order_A"][0],
        order_id="Order_A",
        arrival_index=0,
        arm_id="M_TrueCausalSkill",
        backbone_id="primary",
        seed=313,
        observed_prefix_bridge_ids=(),
        prefix_digest_sha256="a" * 64,
        solved=True,
        primary_metric=0.8,
        metrics={},
        budget_used=15,  # > cap 12!
        verified_zero_clash=True,
        continuation_script_sha256=ok_cont_hash,
    )
    with pytest.raises(PreregistrationIntegrityError, match="Per-bridge budget overrun"):
        verify_preregistration_integrity(spec, trials=[over_bridge_trial])

    # 6. Catch total campaign budget overrun (> 40 across 4 bridges x 11 = 44).
    many_trials = [
        TrialOutcomeRecord(
            trial_id=f"T_{idx}",
            bridge_id=orders["Order_A"][idx],
            order_id="Order_A",
            arrival_index=idx,
            arm_id="M_TrueCausalSkill",
            backbone_id="primary",
            seed=313,
            observed_prefix_bridge_ids=orders["Order_A"][:idx],
            prefix_digest_sha256="a" * 64,
            solved=True,
            primary_metric=0.7,
            metrics={},
            budget_used=11,
            verified_zero_clash=True,
            continuation_script_sha256=ok_cont_hash,
        )
        for idx in range(4)
    ]
    with pytest.raises(PreregistrationIntegrityError, match="Total budget cap overrun"):
        verify_preregistration_integrity(spec, trials=many_trials)


# ---------------------------------------------------------------------------
# 6. Exact Small-N Sign-Flip, Holm-Bonferroni Monotonicity & Anti-Pseudoreplication
# ---------------------------------------------------------------------------


def test_exact_sign_flip_pvalues_and_holm_bonferroni_monotonicity():
    # N = 4 all strictly positive: exact 2^4 = 16 sign flips.
    # Two-sided extreme = 2 (+1,+1,+1,+1 and -1,-1,-1,-1) => p = 2/16 = 0.125.
    # One-sided greater extreme = 1 => p = 1/16 = 0.0625.
    res_two = paired_sign_flip_test([1.0, 2.0, 3.0, 4.0], direction="two_sided")
    assert res_two["method"] == "exact_sign_flip"
    assert res_two["n_permutations"] == 16
    assert res_two["p_value"] == pytest.approx(2.0 / 16.0)
    assert res_two["engineering_release"] is False

    res_gt = paired_sign_flip_test([1.0, 2.0, 3.0, 4.0], direction="greater")
    assert res_gt["p_value"] == pytest.approx(1.0 / 16.0)

    # N = 6 identical positive deltas: exact 2^6 = 64, two-sided p = 2/64 = 0.03125.
    res_6 = paired_sign_flip_test([0.5] * 6, direction="two_sided")
    assert res_6["n_permutations"] == 64
    assert res_6["p_value"] == pytest.approx(2.0 / 64.0)

    # N = 14 boundary uses exact enumeration 2^14 = 16,384.
    res_14 = paired_sign_flip_test([0.2 + 0.05 * i for i in range(14)], direction="two_sided")
    assert res_14["method"] == "exact_sign_flip"
    assert res_14["n_permutations"] == 16384
    assert res_14["p_value"] == pytest.approx(2.0 / 16384.0)

    # N = 24 requires >= 20,000 Monte Carlo draws.
    with pytest.raises(ValueError, match="20,000"):
        paired_sign_flip_test([0.3] * 24, n_mc_permutations=5000)

    res_24_a = paired_sign_flip_test([0.3] * 24, n_mc_permutations=20000, rng_seed=99)
    res_24_b = paired_sign_flip_test([0.3] * 24, n_mc_permutations=20000, rng_seed=99)
    assert res_24_a["method"] == "monte_carlo_sign_flip"
    assert res_24_a["n_permutations"] == 20000
    assert res_24_a["p_value"] == res_24_b["p_value"]
    assert res_24_a["p_value"] < 0.001

    # Hand-verified Holm-Bonferroni step-down exactness & monotonicity.
    raw = [0.025, 0.004, 0.040, 0.012]
    adj = holm_bonferroni(raw)
    # Sorted raw: 0.004 (*4=0.016), 0.012 (*3=0.036), 0.025 (*2=0.050), 0.040 (*1=0.040 -> max 0.050)
    assert adj == pytest.approx([0.050, 0.016, 0.050, 0.036])

    # General monotonicity check on random p-values.
    rng = np.random.default_rng(7)
    p_rand = rng.uniform(0.0, 0.25, size=15).tolist()
    h_rand = holm_bonferroni(p_rand)
    for i in range(len(p_rand)):
        assert p_rand[i] <= h_rand[i] <= 1.0
        for j in range(len(p_rand)):
            if p_rand[i] <= p_rand[j]:
                assert h_rand[i] <= h_rand[j] + 1e-12


def test_anti_pseudoreplication_invariance_under_order_and_seed_replication():
    """Replicating 24 independent bridges across 3 orders x 2 seeds MUST keep N == 24 and NOT shrink p!"""
    rng = np.random.default_rng(12345)
    base_deltas = rng.normal(loc=0.08, scale=0.22, size=24)

    def build_trials(orders: tuple[str, ...], seeds: tuple[int, ...]) -> list[TrialOutcomeRecord]:
        out: list[TrialOutcomeRecord] = []
        for oid in orders:
            for seed in seeds:
                for idx, delta in enumerate(base_deltas):
                    bid = f"B{idx + 1:02d}"
                    for arm, val in (("Arm_A", 0.50 + float(delta)), ("Arm_B", 0.50)):
                        out.append(
                            TrialOutcomeRecord(
                                trial_id=f"{arm}_{oid}_{seed}_{bid}",
                                bridge_id=bid,
                                order_id=oid,
                                arrival_index=idx,
                                arm_id=arm,
                                backbone_id="primary",
                                seed=seed,
                                observed_prefix_bridge_ids=(),
                                prefix_digest_sha256="c" * 64,
                                solved=val > 0.5,
                                primary_metric=val,
                                metrics={},
                                budget_used=6,
                                verified_zero_clash=True,
                            )
                        )
        return out

    spec = [{"contrast_id": "A_vs_B", "arm_a": "Arm_A", "arm_b": "Arm_B", "metric": "primary_metric"}]
    rep_1x1 = analyze_bridge_clustered_contrasts(
        build_trials(("Order_A",), (313,)), spec, n_mc_permutations=20000, n_bootstrap=4000
    )
    rep_3x2 = analyze_bridge_clustered_contrasts(
        build_trials(("Order_A", "Order_B", "Order_C"), (313, 719)), spec, n_mc_permutations=20000, n_bootstrap=4000
    )

    c1 = rep_1x1.contrasts[0]
    c6 = rep_3x2.contrasts[0]
    assert c1.n_independent_bridges == 24
    assert c6.n_independent_bridges == 24  # NEVER 72 or 144!
    assert c1.n_raw_trial_pairs == 24
    assert c6.n_raw_trial_pairs == 144
    assert c6.p_value_raw == pytest.approx(c1.p_value_raw)
    assert c6.mean_delta == pytest.approx(c1.mean_delta)
    assert c6.ci_95_low == pytest.approx(c1.ci_95_low)
    assert c6.ci_95_high == pytest.approx(c1.ci_95_high)


# ---------------------------------------------------------------------------
# 7. Cross-Backbone Generalization Lift (Chief+CausalSkill vs BlindLLM)
# ---------------------------------------------------------------------------


def test_summarize_cross_backbone_lift_generalization():
    rng = np.random.default_rng(2026)
    trials: list[TrialOutcomeRecord] = []
    backbones = {"primary_llm": (0.42, 0.78), "secondary_llm": (0.38, 0.71)}
    for bb, (base_mu, treat_mu) in backbones.items():
        for oid in ("Order_A", "Order_B", "Order_C"):
            for idx in range(24):
                bid = f"B{idx + 1:02d}"
                bridge_effect = float(rng.normal(0.0, 0.05))
                for arm, mu in (("BlindLLM", base_mu), ("Chief+CausalSkill", treat_mu)):
                    val = float(mu + bridge_effect + rng.normal(0.0, 0.03))
                    trials.append(
                        TrialOutcomeRecord(
                            trial_id=f"{bb}_{arm}_{oid}_{bid}",
                            bridge_id=bid,
                            order_id=oid,
                            arrival_index=idx,
                            arm_id=arm,
                            backbone_id=bb,
                            seed=313,
                            observed_prefix_bridge_ids=(),
                            prefix_digest_sha256="d" * 64,
                            solved=(val >= 0.60),
                            primary_metric=val,
                            metrics={},
                            budget_used=8,
                            verified_zero_clash=True,
                        )
                    )

    summary = summarize_cross_backbone_lift(
        trials,
        metric="primary_metric",
        treatment_arm="Chief+CausalSkill",
        baseline_arm="BlindLLM",
        n_mc_permutations=20000,
        n_bootstrap=4000,
    )
    assert isinstance(summary, CrossBackboneSummary)
    assert summary.engineering_release is False
    assert summary.backbones == ("primary_llm", "secondary_llm")
    assert summary.consistent_positive_lift is True
    assert summary.all_significant_holm is True
    assert summary.cross_backbone_retention_ratio > 0.75
    assert summary.per_backbone_contrasts["primary_llm"].n_independent_bridges == 24
    assert summary.per_backbone_contrasts["secondary_llm"].n_independent_bridges == 24
    assert summary.pooled_bridge_contrast.n_independent_bridges == 24  # Strictly 24 independent bridges!
    assert summary.pooled_bridge_contrast.n_raw_trial_pairs == 144
    parsed = json.loads(canonical_json(summary))
    assert parsed["engineering_release"] is False


# ---------------------------------------------------------------------------
# 8. Zero Heavy Imports & Pure Lightweight Verification
# ---------------------------------------------------------------------------


def test_zero_heavy_or_forbidden_imports():
    pkg_dir = Path(__file__).resolve().parents[1] / "deep_span" / "l4_causal"
    forbidden = {
        "ansys",
        "win32com",
        "pythoncom",
        "cadquery",
        "OCP",
        "OCC",
        "l4_physics",
        "m2_core",
        "m3_blind",
        "torch",
        "openai",
        "anthropic",
        "requests",
        "httpx",
    }
    for py_file in sorted(pkg_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden, f"Forbidden import {alias.name!r} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for bad in forbidden:
                    assert bad not in mod.split("."), f"Forbidden import-from {mod!r} in {py_file.name}"

    # Verify fresh subprocess import stays pure and lightweight.
    repo_root = Path(__file__).resolve().parents[2]
    check_code = (
        "import sys; "
        "import IntelligentDesignEngine.deep_span.l4_causal as m; "
        "loaded = set(sys.modules.keys()); "
        "bad = [k for k in loaded if any(x in k for x in "
        "('win32com','cadquery','OCP','OCC','l4_physics','m2_core','m3_blind','openai','anthropic','torch'))]; "
        "assert not bad, f'Unexpected heavy modules loaded: {bad}'; "
        "assert m.ENGINEERING_RELEASE is False; "
        "print('OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", check_code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert proc.stdout.strip() == "OK"


def _source(index: int, **changes) -> dict:
    exemplar = _make_synthetic_blind24_bridges(2)["SYN_B02"]
    name = f"source-{index}"
    values = dict(bridge_id=name, arrival_index=index,
                  regime_fingerprint=replace(exemplar["regime"], bridge_id=name),
                  failure_diagnosis=exemplar["diagnosis"],
                  operator_sequence=("t3:leg_140", "t3:root_160", "portal_stays:spatial_xz"),
                  expected_delta_vector=exemplar["expected_delta"],
                  verified_zero_clash=True, solver_converged=True, source_passed=True,
                  source_physics_sha256=sha256_canonical([name, index]),
                  before_violation=0.58, after_violation=0.,
                  mechanism_action_class="increase_lateral_portal_stiffness",
                  parameter_ratios={"portal_stiffness": 1.15})
    return dict(values, **changes)


@pytest.mark.parametrize("failure", [
    {"source_passed": False}, {"after_violation": 0.05}, {"after_violation": 1.e-14},
    {"mechanism_signature": {"source_pass": False}},
    {"mechanism_signature": {"after_violation": .01}},
    {"source_passed": False, "verified_zero_clash": False, "after_violation": 0.7},
])
def test_failed_source_is_only_a_mechanism_boundary(failure):
    graph = CausalSkillGraph()
    inputs = _source(0, **failure)
    boundary = graph.ingest_completed_bridge(**inputs)
    assert isinstance(boundary, AntiPatternBoundary) and graph.cards == ()
    assert graph.ingested_bridge_ids == ("source-0",)
    assert graph.breaker.list_boundaries() == (boundary,)
    assert boundary.source_physics_sha256 == inputs["source_physics_sha256"]
    assert boundary.mechanism_action_class == inputs["mechanism_action_class"]
    assert "leg_140" not in canonical_json(boundary) and not boundary.engineering_release
    query = dict(query_regime=replace(inputs["regime_fingerprint"], bridge_id="new"),
                 query_diagnosis=inputs["failure_diagnosis"])
    with pytest.raises(CausalLeakageError, match="Prefix"):
        graph.retrieve(**query, current_arrival_index=0)
    with pytest.raises(CausalLeakageError, match="Same-bridge"):
        graph.retrieve(**query, exclude_bridge_id="source-0")
    with pytest.raises(ValueError, match="Duplicate"):
        graph.ingest_completed_bridge(**inputs)
    # An unrelated skill ID cannot bypass the same failed mechanism.
    graph.ingest_completed_bridge(**_source(1, skill_id="new-id"))
    assert not graph.retrieve(**query, current_arrival_index=2)
    good = graph.ingest_completed_bridge(**_source(2, mechanism_action_class="add_haunch_depth",
                                                  parameter_ratios={"haunch_depth": 1.1}))
    assert [r.skill_id for r in graph.retrieve(**query)] == [good.skill_id]


def test_blind24_archived_55_failed_promotions_replay_without_any_positive_card():
    """Replay only the sealed arrival, retrieval and promotion metadata, without new solves."""
    path = Path(__file__).resolve().parents[2] / "docs/l4_wave3/l4_c_deterministic_evidence.json"
    evidence = json.loads(path.read_bytes())
    seal = evidence.pop("sha256")
    assert seal == hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":"),
                                              ensure_ascii=False).encode()).hexdigest()
    cohort = path.with_name("l4_c_blind24_cohort.json")
    raw = cohort.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == evidence["file_hashes"][cohort.name]
    regimes = {r["bridge_id"]: r["regime"] for r in json.loads(raw)["bridges"]}
    ledger = {row["physics_sha256"]: row["reading"] for row in evidence["evaluation_ledger"]
              if row.get("reading")}
    graphs, seen, b15 = {}, set(), {}
    old_nonempty = 0
    for trace in evidence["trials"]:
        trial = trace["trial"]
        if trial["arm_id"] != "Causal_Rule_Heuristic":
            continue
        order, idx, bridge = trial["order_id"], trial["arrival_index"], trial["bridge_id"]
        graph = graphs.setdefault(order, CausalSkillGraph())
        assert (order, idx) not in seen and (idx == 0 or (order, idx-1) in seen)
        seen.add((order, idx))
        start = trace["candidates"][0]
        assert start["kind"] == "fixed_start"
        initial = ledger[start["physics_sha256"]]
        assert initial["bridge_id"] == bridge
        fp = dict(regimes[bridge])
        fp.pop("regime_cluster")
        diag = dict(initial["diagnosis"])
        diag.pop("failure_regime")
        query = BridgeRegimeFingerprint(**fp)
        diagnosis = FailureDiagnosisVector(**diag)
        # Only the initial diagnosis and previous bridges are available here.
        assert graph.retrieve(query_regime=query, query_diagnosis=diagnosis,
                              current_arrival_index=idx, exclude_bridge_id=bridge) == ()
        old_nonempty += bool(trace["recommendations"])
        if bridge == "B15":
            b15[order] = trace["memory"]["applied"]["source_bridge_id"]
            if order == "Order_A":
                assert trace["memory"]["outcome"]["violation_delta"] > 0.
        record = trace["memory"].get("promoted")
        if not record:
            continue
        assert (record["source_bridge_id"], record["arrival_index"]) == (bridge, idx)
        measured = ledger[record["source_physics_sha256"]]
        assert not measured["verified"] and measured["zero_clash"] and measured["violation"] > 0.
        assert record["mechanism_signature"]["source_pass"] is False
        assert record["regime_fingerprint"] == regimes[bridge]
        assert record["failure_diagnosis"] == initial["diagnosis"]
        result = graph.ingest_completed_bridge(
            record["source_bridge_id"], record["arrival_index"],
            regime_fingerprint=query, failure_diagnosis=diagnosis,
            operator_sequence=record["operator_sequence"], expected_delta_vector=record["expected_delta_vector"],
            verified_zero_clash=record["verified_zero_clash"], source_physics_sha256=record["source_physics_sha256"],
            mechanism_signature=record["mechanism_signature"])
        assert isinstance(result, AntiPatternBoundary)
        assert not graph.cards
    assert (len(graphs), len(seen), old_nonempty) == (3, 72, 68)
    assert b15 == {"Order_A": "B13", "Order_B": "B16", "Order_C": "B16"}
    assert sum(len(g.breaker.list_boundaries()) for g in graphs.values()) == evidence["memory"]["promotions"] == 55


def test_target_parameterization_bounds_and_bayesian_ranking():
    graph = CausalSkillGraph()
    first = graph.ingest_completed_bridge(**_source(0, skill_id="A"))
    second = graph.ingest_completed_bridge(**_source(1, skill_id="B",
        applicable_regime_bounds={"span_to_depth_ratio": (7., 9.5)}))
    diag = first.failure_diagnosis
    query = replace(first.regime_fingerprint, bridge_id="target")
    args = dict(query_regime=query, query_diagnosis=diag)
    original = graph.retrieve(**args)
    assert [r.skill_id for r in original] == ["A", "B"]
    assert "root_160" in canonical_json(first) and "root_160" not in canonical_json(original)
    assert "leg_140" not in canonical_json(original)
    assert original[0].mechanism_action_class == "increase_lateral_portal_stiffness"
    assert original[0].target_regime == diag.dominant_failure_mode
    assert original[0].instantiate({"portal_stiffness": 200.}) == {"portal_stiffness": pytest.approx(230.)}
    assert original[0].instantiate({"portal_stiffness": 100.}) == {"portal_stiffness": pytest.approx(115.)}
    assert not graph.retrieve(**dict(args, query_regime=replace(query, span_to_depth_ratio=90.)))
    assert not graph.retrieve(**args, target_regime="unrelated")
    assert [r.skill_id for r in graph.retrieve(
        **dict(args, query_regime=replace(query, span_to_depth_ratio=10.)))] == ["A"]
    for i in range(3):
        graph.record_transfer_outcome(skill_id=second.skill_id, target_bridge_id=f"ok-{i}",
            arrival_index=i+2, target_regime=query, before_diagnosis=diag,
            after_diagnosis=replace(diag, broadband_y_ratio=.7), target_passed=True)
    with pytest.raises(CausalLeakageError, match="Prefix"):
        graph.retrieve(**args, current_arrival_index=4)
    top, other = graph.retrieve(**args, current_arrival_index=5)
    assert top.skill_id == "B" and top.credible_interval_95[0] > other.credible_interval_95[0]
    assert top.effective_score == pytest.approx(top.physical_similarity*top.negative_transfer_penalty*
                                               (top.posterior_credibility+top.credible_interval_95[0])/2.)
    outcome = graph.record_transfer_outcome(skill_id=second.skill_id, target_bridge_id="bad",
        arrival_index=5, target_regime=query, before_diagnosis=diag,
        after_diagnosis=replace(diag, broadband_y_ratio=.7), target_passed=False)
    assert outcome["is_negative_transfer"] and outcome["credibility"]["positive_events"] == 3
    assert [r.skill_id for r in graph.retrieve(**args)] == ["A"]


@pytest.mark.parametrize("mode,action", [
    ("Y_BROADBAND_RESONANCE", "increase_lateral_portal_stiffness"),
    ("Z_BROADBAND_RESONANCE", "add_haunch_depth"),
    ("DFM_WELD_ANGLE", "widen_elbow_bay_pitch"),
    ("NEGATIVE_RAIL_REACTION", "rebalance_support_reactions"),
])
def test_portable_mechanism_inference_and_extended_diagnosis_restart(mode, action, tmp_path):
    @dataclass(frozen=True)
    class Extended(FailureDiagnosisVector):
        failure_regime: str = "topological_switch_required"
        support_or_dfm_violation: float = .32

        def governing_violation_score(self):
            return super().governing_violation_score() + self.support_or_dfm_violation

    params = _source(0, operator_sequence=("t3:portal_stays_none", "t3:depth_900", "t3:tie_100"),
                     mechanism_action_class=None, parameter_ratios={})
    diag = Extended(**dict(params["failure_diagnosis"].to_dict(), dominant_failure_mode=mode))
    params.update(failure_diagnosis=diag)
    graph = CausalSkillGraph()
    card = graph.ingest_completed_bridge(**params)
    assert card.mechanism_action_class == action
    store = PersistentExperienceStore(tmp_path)
    seal = store.save(graph)
    restored = store.load().graph
    assert store.save(restored) == seal
    saved = restored.cards[0].failure_diagnosis
    assert saved.governing_violation_score() == diag.governing_violation_score()
    assert saved.failure_regime == diag.failure_regime
    query = replace(card.regime_fingerprint, bridge_id="other")
    rec, = restored.retrieve(query_regime=query, query_diagnosis=diag, current_arrival_index=1)
    assert rec.mechanism_action_class == action and rec.instantiate({}) == {}
    assert not any(op.startswith("t3:") for op in rec.operator_sequence)
    outcome = restored.record_transfer_outcome(skill_id=card.skill_id, target_bridge_id="other",
        arrival_index=1, target_regime=query, before_diagnosis=saved,
        after_diagnosis=replace(saved, broadband_y_ratio=.75, support_or_dfm_violation=.01))
    assert outcome["is_negative_transfer"] and not outcome["credibility"]["positive_events"]


def test_unverified_and_invalid_templates_are_rejected_before_mutation():
    graph = CausalSkillGraph()
    for changed in (dict(solver_converged=False), dict(source_passed="False"),
                    dict(mechanism_signature={"solver_converged": False}),
                    dict(mechanism_signature={"verified_zero_clash": False}),
                    dict(parameter_ratios={"leg_140": 1.2}), dict(parameter_ratios={"pitch": True}),
                    dict(mechanism_action_class="t3:leg_140"), dict(after_violation=float("nan")),
                    dict(applicable_regime_bounds={"span_to_depth_ratio": (50., 60.)})):
        with pytest.raises(ValueError):
            graph.ingest_completed_bridge(**_source(0, **changed))
        assert not graph.cards and not graph.ingested_bridge_ids and not graph.breaker.list_boundaries()
    card = graph.ingest_completed_bridge(**_source(0))
    with pytest.raises(ValueError):
        replace(card, after_violation=1.e-9)
    with pytest.raises(ValueError):
        replace(card, source_passed=False)


def test_store_round_trip_in_new_process_rejects_tampering_and_keeps_prefix(tmp_path):
    from IntelligentDesignEngine.deep_span.l4_surrogate import ModalSpacePIGP
    from IntelligentDesignEngine.deep_span.l4_surrogate.study_data import DOCS, DOE_NAME, ingest

    rows = ingest(json.loads((DOCS / DOE_NAME).read_bytes())["records"][:6])
    model = ModalSpacePIGP(n_modes=18, n_mc_samples=8, max_lbfgs_iter=2, calibrate_prior=True).fit(rows)
    graph = CausalSkillGraph(breaker=NegativeTransferBreaker(max_negative_events=1, prior_alpha=3.))
    card = graph.ingest_completed_bridge(**_source(0))
    graph.ingest_completed_bridge(**_source(1, source_passed=False, mechanism_action_class="add_haunch_depth"))
    query = replace(card.regime_fingerprint, bridge_id="feedback")
    diag = card.failure_diagnosis
    graph.record_transfer_outcome(skill_id=card.skill_id, target_bridge_id="feedback", arrival_index=2,
        target_regime=query, before_diagnosis=diag, after_diagnosis=replace(diag, broadband_y_ratio=1.9))
    folder = tmp_path / "experience"
    store = PersistentExperienceStore(folder)
    assert not store.load().graph.cards and not folder.exists()
    digest = store.save(graph, model)
    raw = store.path.read_bytes()
    assert digest == json.loads(raw)["payload_sha256"]
    assert store.path.name == "experience_store.json" and len(list(folder.iterdir())) == 1
    model.save_cache(tmp_path / "model.json")
    code = """
from pathlib import Path
import sys
from IntelligentDesignEngine.deep_span.l4_causal import PersistentExperienceStore
from IntelligentDesignEngine.deep_span.l4_surrogate import ModalSpacePIGP
root = Path(sys.argv[1])
snapshot = PersistentExperienceStore(root/'experience').load()
model = ModalSpacePIGP.load_cache(root/'model.json', expected_bank_sha256=snapshot.training_bank_sha256)
assert snapshot.observation_index == model.observation_index
assert len(snapshot.graph.cards) == 1 and len(snapshot.graph.breaker.list_boundaries()) == 2
print(snapshot.training_bank_sha256)
"""
    process = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code, str(tmp_path)],
                             check=True, cwd=Path(__file__).resolve().parents[2],
                             capture_output=True, text=True, timeout=45)
    assert process.stdout.strip() == model.training_bank_sha256
    snapshot = PersistentExperienceStore(folder).load(expected_bank_sha256=model.training_bank_sha256)
    restored, index = snapshot
    assert restored.cards == graph.cards and index == model.observation_index
    assert restored.breaker.list_boundaries() == graph.breaker.list_boundaries()
    assert restored.ingested_bridge_ids == graph.ingested_bridge_ids
    cred = restored.breaker.get_credibility(card.skill_id, query.regime_cluster_id())
    assert cred["circuit_open"] and cred == graph.breaker.get_credibility(card.skill_id, query.regime_cluster_id())
    assert not restored.retrieve(query_regime=query, query_diagnosis=diag)
    with pytest.raises(ValueError, match="Duplicate"):
        restored.ingest_completed_bridge(**_source(1, source_passed=False))
    with pytest.raises(CausalLeakageError):
        restored.retrieve(query_regime=query, query_diagnosis=diag, current_arrival_index=2)
    assert store.save(restored, observation_index=index) == digest and store.path.read_bytes() == raw
    with pytest.raises(ValueError, match="placebo"):
        store.save(build_shuffled_placebo_graph(graph), model)
    with pytest.raises(ValueError, match="unverified"):
        store.save(graph, observation_index=(dict(index[0], zero_clash_verified=False),))
    assert store.path.read_bytes() == raw
    with pytest.raises(ValueError, match="training bank"):
        store.load(expected_bank_sha256="f"*64)
    for field in (b'"source_passed":true', b'"circuit_open":true', b'"zero_clash_verified":true'):
        assert field in raw
        store.path.write_bytes(raw.replace(field, field.replace(b"true", b"false"), 1))
        with pytest.raises(ValueError, match="SHA-256"):
            store.load()


def test_atomic_session_restores_model_and_rejects_stale_bank(tmp_path):
    from IntelligentDesignEngine.deep_span.l4_surrogate import ModalSpacePIGP, TwoStageSafetyScreener
    from IntelligentDesignEngine.deep_span.l4_surrogate.study_data import DOCS, DOE_NAME, ingest

    rows = ingest(json.loads((DOCS / DOE_NAME).read_bytes())["records"][:8])
    graph = CausalSkillGraph()
    graph.ingest_completed_bridge(**_source(0))
    screen = TwoStageSafetyScreener(ModalSpacePIGP(n_modes=18, n_mc_samples=16, max_lbfgs_iter=2))
    screen.seed_bank(rows[:6])
    screen.screen_and_step(rows[6], solver_callback=lambda obs: obs)
    expected = screen.surrogate.predict(rows[7]).to_json()
    digest = ModalSpacePIGP.training_hash(rows[:7])
    store = PersistentExperienceStore(tmp_path)
    assert store.load_session()[1] is None
    store.save(graph, screen.surrogate)
    assert store.load_session()[1] is None
    seal = store.save_session(graph, screen)
    assert store.save(graph) == seal
    assert store.load(expected_payload_sha256=seal).graph.cards == graph.cards
    graph.ingest_completed_bridge(**_source(1, source_passed=False))
    new_seal = store.save(graph)
    reopened = PersistentExperienceStore(tmp_path)
    with pytest.raises(ValueError, match="unexpected payload SHA-256"):
        reopened.load_session(expected_payload_sha256=seal, expected_bank_sha256=digest)
    assert reopened.load().training_bank_sha256 == digest
    saved_graph, saved_screen = reopened.load_session(expected_bank_sha256=digest,
                                                       expected_payload_sha256=new_seal)
    assert saved_graph.cards == graph.cards and saved_graph.breaker.list_boundaries() == graph.breaker.list_boundaries()
    assert saved_screen.surrogate.predict(rows[7]).to_json() == expected
    assert saved_screen.decisions == screen.decisions and saved_screen.evolution_events == screen.evolution_events
    backfill = [*rows[:6], replace(rows[6], min_rail_kn=8., min_seat_kn=1., min_overturning_margin=1.)]
    with pytest.raises(ValueError, match="training bank"):
        reopened.load_session(expected_bank_sha256=ModalSpacePIGP.training_hash(backfill))
    with pytest.raises(ValueError, match="stale training bank"):
        saved_screen.seed_bank(backfill)
    assert saved_screen.surrogate.training_bank_sha256 == digest
    raw = store.path.read_bytes()
    assert raw.count(b'"observation_index"') == 1 and b'"cholesky_lower"' in raw
    store.path.write_bytes(raw.replace(b'"cholesky_lower"', b'"corrupt_lower"', 1))
    with pytest.raises(ValueError, match="SHA-256"):
        reopened.load_session()


def test_store_blind_isolation_does_not_even_probe_paths(tmp_path, monkeypatch):
    store = PersistentExperienceStore(tmp_path / "visible")
    graph = CausalSkillGraph()
    graph.ingest_completed_bridge(**_source(0))
    store.save(graph)
    original = store.path.read_bytes()
    missing = tmp_path / "absent"
    with monkeypatch.context() as guard:
        def forbidden(*args, **kwargs):
            raise AssertionError("blind run touched cross-session storage")
        for name in ("open", "resolve", "stat", "read_bytes", "write_bytes", "mkdir", "exists"):
            guard.setattr(Path, name, forbidden)
        for directory in (store.path.parent, missing):
            isolated = PersistentExperienceStore(directory, blind_isolation=True)
            assert isolated.save(graph) is None
            assert isolated.save_session(graph, None) is None
            fresh, posterior = isolated.load_session(expected_bank_sha256="a"*64)
            assert not fresh.cards and posterior is None
            snapshot = isolated.load()
            assert not snapshot.graph.cards and not snapshot.observation_index
            assert not snapshot.graph.breaker.list_boundaries()
    assert not missing.exists() and store.path.read_bytes() == original
    for folder in ("C:/research", "F:/archive", "relative_store"):
        with pytest.raises(ValueError):
            PersistentExperienceStore(folder)


def test_store_atomic_failure_preserves_previous_snapshot(tmp_path, monkeypatch):
    from IntelligentDesignEngine.deep_span.l4_surrogate import _sealed
    graph = CausalSkillGraph()
    store = PersistentExperienceStore(tmp_path)
    store.save(graph)
    before = store.path.read_bytes()
    graph.ingest_completed_bridge(**_source(0))
    def interrupted(*args):
        raise OSError("simulated interrupted commit")
    monkeypatch.setattr(_sealed.os, "replace", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        store.save(graph)
    assert store.path.read_bytes() == before and not store.load().graph.cards
    assert list(tmp_path.iterdir()) == [store.path]
