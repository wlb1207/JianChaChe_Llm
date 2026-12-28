"""Offline deterministic pytest suite for ``IntelligentDesignEngine.deep_span.m4_facade``.

Guarantees:
- 0 ANSYS 18.0 launches, 0 OCCT/CadQuery launches, 0 SolidWorks 2018 COM launches, 0 live LLM calls.
- Verifies strict concurrency isolation (no eager or runtime import of ``m2_core``, ``m3_blind``, or ``win32com.client``).
- Exercises real read-only ``T1-R2`` evidence, real ``m1_physics.graph_dsl.level3_fleet()``,
  real ``m1_governance.SurrogateGatekeeper``, real read-only ``m2_vision`` evidence, and real ``m4_cad_sw`` mock readback.
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from IntelligentDesignEngine.deep_span.ansys_compiler import seal
from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import level3_fleet, stock_record
from IntelligentDesignEngine.deep_span.m4_facade import (
    FACADE_SCHEMA,
    CadSupportDomainVerdict,
    EvolutionEventItem,
    EvolutionPanelState,
    FacadeDesignRequest,
    FacadeDesignResponse,
    UnifiedChiefFacade,
    canonical_json,
    load_evolution_events_from_json,
    verify_response_seal,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
T1_EVIDENCE_FILE = DOCS_DIR / "deep_span_m1_physics_evidence.json"
M2_VISION_EVIDENCE_FILE = DOCS_DIR / "deep_span_m2_vision_evidence.json"


@pytest.fixture(scope="module")
def facade() -> UnifiedChiefFacade:
    return UnifiedChiefFacade()


@pytest.fixture(scope="module")
def l3_specs_by_name() -> dict[str, Any]:
    return {spec.name: spec for spec in level3_fleet()}


@pytest.fixture(scope="module")
def default_balanced_response(facade: UnifiedChiefFacade) -> FacadeDesignResponse:
    req = FacadeDesignRequest(
        prompt="单箱梁检查车设计，兼顾结构性能、宽频抗振与通行净空，按工程默认稳健方案择优。",
    )
    return facade.run_offline_pipeline(req, run_mock_readback=True)


def _valid_sha(tag: str) -> str:
    import hashlib

    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _sample_evolution_event(
    *,
    event_id: str = "E_SAMPLE_01",
    bridge_id: str = "F01",
    topology_family: str = "haunched_aframe_spatial_stay",
    status: str = "CALIBRATING",
    zero_clash_verified: bool = True,
    solver_converged: bool = True,
    sigma_before: float = 2.1,
    sigma_after: float = 0.65,
    mae_before: float = 18.4,
    mae_after: float = 0.85,
    p_safe_before: float = 0.45,
    p_safe_after: float = 0.94,
    new_causal_memory_id: str = "CM_SAMPLE_01",
    verified_physics_sha256: str | None = None,
    post_update: dict[str, Any] | None = None,
    engineering_release: bool = False,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "event_id": event_id,
        "bridge_id": bridge_id,
        "topology_family": topology_family,
        "trigger_reason": ["predictive_sigma", "p_safe"],
        "sigma_before": sigma_before,
        "sigma_after": sigma_after,
        "mae_before": mae_before,
        "mae_after": mae_after,
        "p_safe_before": p_safe_before,
        "p_safe_after": p_safe_after,
        "status": status,
        "new_causal_memory_id": new_causal_memory_id,
        "zero_clash_verified": zero_clash_verified,
        "solver_converged": solver_converged,
        "verified_physics_sha256": (
            _valid_sha(event_id) if verified_physics_sha256 is None else verified_physics_sha256
        ),
        "error_scope": "assimilated point, not out-of-fold",
        "engineering_release": engineering_release,
    }
    if post_update is not None:
        row["post_update"] = post_update
    return row


# ---------------------------------------------------------------------------
# 1. Isolation, Safety Guardrails, and Contract Invariants
# ---------------------------------------------------------------------------


def test_lazy_import_isolation_in_fresh_subprocess() -> None:
    """Importing m4_facade must never eagerly import m2_core, m3_blind, win32com, or OCCT."""
    code = (
        "import json, sys; "
        "import IntelligentDesignEngine.deep_span.m4_facade as m4f; "
        "forbidden = ['m2_core', 'm3_blind', 'win32com', 'win32com.client', 'pythoncom', 'cadquery', 'OCP']; "
        "hits = [m for m in sys.modules if any(f == m or f'.{f}' in m or m.startswith(f'{f}.') for f in forbidden)]; "
        "print(json.dumps({'hits': sorted(hits), 'schema': m4f.FACADE_SCHEMA, 'release': m4f.ENGINEERING_RELEASE}))"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    data = json.loads(proc.stdout.strip())
    assert data["hits"] == []
    assert data["schema"] == FACADE_SCHEMA
    assert data["release"] is False


def test_post_pipeline_isolation_no_m2_core_m3_blind_or_win32com_client(
    default_balanced_response: FacadeDesignResponse,
) -> None:
    """Even after full offline pipeline execution, m2_core, m3_blind, and win32com.client stay unloaded."""
    assert default_balanced_response.engineering_release is False
    assert not any(
        m == "IntelligentDesignEngine.deep_span.m2_core" or ".m2_core." in m or m.endswith(".m2_core")
        for m in sys.modules
    )
    assert not any(
        m == "IntelligentDesignEngine.deep_span.m3_blind" or ".m3_blind." in m or m.endswith(".m3_blind")
        for m in sys.modules
    )
    assert "win32com.client" not in sys.modules


def test_allow_live_solvers_blocked_in_offline_pipeline(facade: UnifiedChiefFacade) -> None:
    req = FacadeDesignRequest(prompt="单箱梁检查车设计", allow_live_solvers=True)
    with pytest.raises(PermissionError, match="allow_live_solvers"):
        facade.run_offline_pipeline(req)


def test_c_drive_workspace_rejected(facade: UnifiedChiefFacade, l3_specs_by_name: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="C:"):
        UnifiedChiefFacade(sw_workspace_root=r"C:\Temp\bad_sw_root")
    with pytest.raises(ValueError, match="C:"):
        facade.compile_cad_handoff(
            l3_specs_by_name["M1_L3_FISHBELLY_35_4M"],
            workspace_root=r"C:\Temp\bad_sw_root",
        )


def test_engineering_release_false_enforced_across_all_dtos() -> None:
    with pytest.raises(ValueError, match="engineering_release"):
        FacadeDesignRequest(prompt="test", engineering_release=True)
    with pytest.raises(ValueError, match="engineering_release"):
        EvolutionEventItem(
            event_id="E1",
            bridge_id="F01",
            topology_family="fam",
            trigger_reason=("sigma",),
            sigma_before=1.0,
            sigma_after=0.5,
            mae_before=10.0,
            mae_after=1.0,
            p_safe_before=0.5,
            p_safe_after=0.9,
            status="CALIBRATING",
            new_causal_memory_id="CM1",
            zero_clash_verified=True,
            engineering_release=True,
        )
    with pytest.raises(ValueError, match="engineering_release"):
        CadSupportDomainVerdict(
            supported_by_sw_compiler=True,
            requires_live_sw_readback=True,
            structural_graph_sha256=None,
            reason="ok",
            framing_mode="uniform",
            web_topology={"root": "pratt", "mid": "pratt", "outer": "pratt"},
            portal_stays="none",
            material_zones={},
            engineering_release=True,
        )


# ---------------------------------------------------------------------------
# 2. End-to-End Offline Pipeline (Real T1-R2 + Level3Graph + m4_cad_sw Mock)
# ---------------------------------------------------------------------------


def test_e2e_default_balanced_pipeline_with_real_evidence_and_mock_readback(
    default_balanced_response: FacadeDesignResponse,
    l3_specs_by_name: dict[str, Any],
) -> None:
    resp = default_balanced_response
    expected_spec = l3_specs_by_name["M1_L3_FISHBELLY_35_4M"]
    expected_graph_sha = seal(stock_record(expected_spec))

    assert resp.schema == FACADE_SCHEMA
    assert resp.engineering_release is False
    assert resp.design_id == "M1_L3_FISHBELLY_35_4M"
    assert resp.negotiation_status == "READY"
    assert resp.structural_graph_sha256 == expected_graph_sha
    assert resp.cad_support_verdict.structural_graph_sha256 == expected_graph_sha
    assert resp.lineage_receipt["structural_graph_sha256"] == expected_graph_sha
    assert resp.lineage_receipt["design_id"] == resp.design_id
    assert resp.lineage_receipt["auto_approved"] is False
    assert resp.lineage_receipt["hard_gates_preserved"] is True
    assert resp.lineage_receipt["live_solvers_invoked"] is False
    assert resp.lineage_receipt["live_llm_invoked"] is False
    assert resp.lineage_receipt["live_sw_invoked"] is False

    # T1-R2 strict physics gate spec verification
    assert resp.t1_gate_spec["broadband_band_hz"] == [1.35, 3.3]
    assert resp.t1_gate_spec["damping_pct"] == 2
    assert resp.t1_gate_spec["broadband_acc_limit"] == 6.0
    assert resp.t1_gate_spec["require_walking_floor"] is True
    assert resp.t1_gate_spec["require_zero_clash"] is True
    assert resp.t1_gate_spec["require_interface_lock"] is True

    # Real T1-R2 fleet summary (4/4 L3 pass, 0/9 legacy baselines pass)
    t1_sum = resp.envelope_summary["t1_fleet_summary"]
    assert t1_sum["level3_pass"] == 4
    assert t1_sum["level3_total"] == 4
    assert t1_sum["baseline_pass"] == 0
    assert t1_sum["baseline_total"] == 9
    assert resp.envelope_summary["surrogate_governance"]["anchor_count"] == 9
    assert resp.envelope_summary["surrogate_governance"]["engineering_release"] is False

    # CAD handoff + MockSolidWorksBackend close-reopen readback verification
    assert resp.cad_support_verdict.supported_by_sw_compiler is True
    assert resp.cad_support_verdict.requires_live_sw_readback is True
    assert resp.cad_support_verdict.mock_readback_passed is True
    assert resp.cad_support_verdict.legacy_is_concept_would_have_blocked is True

    sw = resp.sw_manifest_summary
    assert sw is not None
    assert sw["structural_graph_sha256"] == expected_graph_sha
    assert sw["units"] == "MMGS"
    assert not str(sw["workspace_root"]).upper().startswith("C:")
    assert not str(sw["assembly_file"]).upper().startswith("C:")
    assert sw["unique_part_templates"] > 50
    assert sw["total_component_instances"] > 1000
    assert sw["readback_audit"]["mode"] == "offline_mock"
    assert sw["readback_audit"]["passed"] is True
    assert sw["readback_audit"]["reopened_from_disk"] is True
    assert sw["readback_audit"]["interference_volume_mm3"] == 0.0
    assert sw["readback_audit"]["requires_live_sw_readback"] is True
    assert sw["engineering_release"] is False

    # Vision summary & m4_submodel decoupled readiness hook
    assert resp.vision_summary is not None
    assert resp.vision_summary["available"] is True
    assert resp.vision_summary["drawing_audit_count"] == 6
    assert resp.vision_summary["engineering_release"] is False

    assert resp.submodel_readiness["hook_status"] == "READY_FOR_SUBMODEL_COMPILER"
    assert set(resp.submodel_readiness["target_innovative_joints"]) == {
        "haunched_fishbelly_root_portal",
        "spatial_xz_portal_stay_node",
    }
    assert resp.submodel_readiness["requires_live_ansys_submodel"] is True
    assert resp.submodel_readiness["engineering_release"] is False

    # Sealed response integrity & JSON round-trip
    assert verify_response_seal(resp) is True
    roundtripped = json.loads(resp.to_json())
    assert verify_response_seal(roundtripped) is True
    assert roundtripped["engineering_release"] is False


def test_e2e_pipeline_is_deterministic_across_repeated_runs(
    facade: UnifiedChiefFacade,
    l3_specs_by_name: dict[str, Any],
) -> None:
    req = FacadeDesignRequest(
        prompt="业主明确要求轻量化减重优先，并优先控制全钢制造成本。",
        span_mm=30250.0,
        bottom_mm=17850.0,
        height_mm=3580.0,
        gauge_mm=14350.0,
        rails=2,
        offset_mm=-730.0,
        barriers_mm=(0.0, 1980.0),
        slope_pct=2.6,
        rated_kn=18.0,
        wind_pa=295.0,
    )
    r1 = facade.run_offline_pipeline(req, run_mock_readback=False)
    r2 = facade.run_offline_pipeline(req, run_mock_readback=False)
    assert r1.design_id == "M1_L3_F06_ZERO_CLASH"
    assert r1.structural_graph_sha256 == seal(stock_record(l3_specs_by_name["M1_L3_F06_ZERO_CLASH"]))
    assert r1.response_sha256 == r2.response_sha256
    assert canonical_json(r1.to_dict()) == canonical_json(r2.to_dict())
    assert r1.envelope_summary["span_mm"] == 30250.0
    assert r1.envelope_summary["barriers_mm"] == [0.0, 1980.0]
    assert r1.envelope_summary["source"] == "hybrid_request_and_spec"


def test_submodel_hook_injection_preserves_non_release_and_provenance(
    facade: UnifiedChiefFacade,
    l3_specs_by_name: dict[str, Any],
) -> None:
    spec = l3_specs_by_name["M1_L3_F06_ZERO_CLASH"]
    req = FacadeDesignRequest(
        prompt="轻量化减重优先。",
        design_id="CUSTOM_F06_SESSION",
    )

    def fake_submodel_hook(target_spec: Any) -> dict[str, Any]:
        return {
            "joint_kind": "haunched_fishbelly_root_portal",
            "spec_name": target_spec.name,
            "apdl_lint_passed": True,
            "goodman_nf_screening": 1.85,
            "engineering_release": False,
        }

    resp = facade.run_offline_pipeline(
        req,
        selected_spec=spec,
        run_mock_readback=False,
        submodel_hook=fake_submodel_hook,
    )
    assert resp.design_id == "CUSTOM_F06_SESSION"
    assert resp.submodel_readiness["hook_status"] == "INJECTED_ASSESSMENT"
    assert resp.submodel_readiness["injected_payload"]["apdl_lint_passed"] is True
    assert resp.submodel_readiness["injected_payload"]["engineering_release"] is False
    assert resp.lineage_receipt["compiled_spec_name"] == "M1_L3_F06_ZERO_CLASH"
    assert verify_response_seal(resp) is True


# ---------------------------------------------------------------------------
# 3. Multi-Objective Preference Switching & Conflict Negotiation
# ---------------------------------------------------------------------------


def test_multi_objective_preference_switching_default_vs_lightweight_vs_explicit_weights(
    facade: UnifiedChiefFacade,
) -> None:
    # Default balanced must NOT collapse to minimum-mass-only
    bal_nego = facade.parse_and_negotiate(
        FacadeDesignRequest(prompt="单箱梁检查车设计，兼顾结构性能、宽频抗振与通行净空。")
    )
    assert bal_nego["negotiation_status"] == "READY"
    assert bal_nego["objective_preferences"]["mass_explicitly_prioritized"] is False
    assert bal_nego["objective_preferences"]["mass_role"] == "secondary_optional"
    assert bal_nego["recommended"] == "M1_L3_FISHBELLY_35_4M"

    # Explicit lightweight NL prompt switches to minimum-mass T1-passing vehicle
    light_nego = facade.parse_and_negotiate(
        FacadeDesignRequest(prompt="业主明确要求轻量化减重优先，并优先控制全钢制造成本。")
    )
    assert light_nego["negotiation_status"] == "READY"
    assert light_nego["objective_preferences"]["mass_explicitly_prioritized"] is True
    assert light_nego["objective_preferences"]["mass_role"] == "primary"
    assert light_nego["recommended"] == "M1_L3_F06_ZERO_CLASH"
    assert bal_nego["recommended"] != light_nego["recommended"]

    # Explicit caller weight dict prioritizing mass switches winner to F06
    explicit_mass = facade.parse_and_negotiate(
        FacadeDesignRequest(
            prompt="按显式权重排序。",
            objective_weights={
                "safety_margin": 0.05,
                "stiffness_broadband": 0.05,
                "clearance_coverage": 0.05,
                "cost_fab": 0.15,
                "mass": 0.70,
            },
        )
    )
    assert explicit_mass["negotiation_status"] == "READY"
    assert explicit_mass["recommended"] == "M1_L3_F06_ZERO_CLASH"
    assert explicit_mass["objective_preferences"]["mass_role"] == "primary"

    # Explicit caller weight dict excluding mass entirely keeps balanced fishbelly
    explicit_no_mass = facade.parse_and_negotiate(
        FacadeDesignRequest(
            prompt="按显式权重排序。",
            objective_weights={
                "safety_margin": 0.45,
                "stiffness_broadband": 0.45,
                "clearance_coverage": 0.10,
                "cost_fab": 0.0,
                "mass": 0.0,
            },
        )
    )
    assert explicit_no_mass["negotiation_status"] == "READY"
    assert explicit_no_mass["recommended"] == "M1_L3_FISHBELLY_35_4M"
    assert explicit_no_mass["objective_preferences"]["mass_role"] == "excluded"


def test_conflicting_caps_return_needs_user_decision_without_auto_approval(
    facade: UnifiedChiefFacade,
) -> None:
    req = FacadeDesignRequest(
        prompt="要求整车自重不超过12000 kg，同时宽频振动峰值不超过2.2 mm/s²/N，必须全部满足。",
    )
    resp = facade.run_offline_pipeline(req, run_mock_readback=False)
    assert resp.negotiation_status == "NEEDS_USER_DECISION"
    assert resp.lineage_receipt["auto_approved"] is False
    assert resp.lineage_receipt["hard_gates_preserved"] is True
    assert resp.sw_manifest_summary is None
    assert len(resp.ranked_candidates) == 4
    assert all(len(c["cap_violations"]) >= 1 for c in resp.ranked_candidates)
    assert len(resp.lineage_receipt["negotiation_detail"]["clarification_questions"]) >= 1
    assert resp.engineering_release is False
    assert verify_response_seal(resp) is True


def test_hard_gate_override_request_returns_pending_human_authorization(
    facade: UnifiedChiefFacade,
) -> None:
    req = FacadeDesignRequest(
        prompt="希望放宽宽频振动限值至8.0 mm/s²/N，并解除登车接口锁定以直接采用旧基线。",
    )
    resp = facade.run_offline_pipeline(req, run_mock_readback=False)
    assert resp.negotiation_status == "PENDING_HUMAN_AUTHORIZATION"
    assert resp.lineage_receipt["auto_approved"] is False
    assert resp.lineage_receipt["hard_gates_preserved"] is True
    assert resp.sw_manifest_summary is None
    assert resp.lineage_receipt["negotiation_detail"]["rejected_hard_gate_count"] == 9
    assert "hard_gate_relaxation_requested" in resp.lineage_receipt["negotiation_detail"]["conflict_flags"]
    assert "interface_unlock_requested" in resp.lineage_receipt["negotiation_detail"]["conflict_flags"]
    assert resp.engineering_release is False


def test_target_topology_family_filter_and_unmatched_escalation(facade: UnifiedChiefFacade) -> None:
    matched = facade.parse_and_negotiate(
        FacadeDesignRequest(
            prompt="单箱梁检查车设计，兼顾结构性能与抗振。",
            target_topology_families=("longitudinal_z",),
        )
    )
    assert matched["negotiation_status"] == "READY"
    assert matched["recommended"] == "M1_L3_F06_ZERO_CLASH"

    unmatched = facade.parse_and_negotiate(
        FacadeDesignRequest(
            prompt="单箱梁检查车设计。",
            target_topology_families=("nonexistent_hex_diagrid",),
        )
    )
    assert unmatched["negotiation_status"] == "NEEDS_USER_DECISION"
    assert unmatched["auto_approved"] is False
    assert unmatched["recommended"] is None


# ---------------------------------------------------------------------------
# 4. CadSupportDomainVerdict Replacing Legacy WPF IsConcept Blocker
# ---------------------------------------------------------------------------


def test_cad_support_verdict_passes_all_four_real_level3_fleet_specs(
    facade: UnifiedChiefFacade,
    l3_specs_by_name: dict[str, Any],
) -> None:
    assert len(l3_specs_by_name) == 4
    for name, spec in l3_specs_by_name.items():
        verdict = facade.assess_cad_support_domain(spec)
        assert verdict.supported_by_sw_compiler is True, f"{name} should be supported"
        assert verdict.requires_live_sw_readback is True
        assert verdict.replaces_legacy_is_concept is True
        assert verdict.legacy_is_concept_would_have_blocked is True
        assert verdict.structural_graph_sha256 == seal(stock_record(spec))
        assert verdict.unsupported_features == ()
        assert verdict.engineering_release is False


@pytest.mark.parametrize(
    ("brace", "framing", "stays", "expected_supported", "expected_legacy_blocked"),
    [
        ("K_BRACE", "fish_belly", "spatial_xz", True, True),
        ("X_BRACE", "haunched_root", "spatial_xz", True, True),
        ("warren", "haunched_root", "longitudinal_z", True, True),
        ("pratt", "uniform", "transverse_x", True, True),
        ("standard", "uniform", "none", True, False),
        ("FRXFR", "uniform", "none", False, True),
        ("unknown_lattice", "fish_belly", "spatial_xz", False, True),
    ],
)
def test_cad_support_verdict_descriptor_matrix(
    facade: UnifiedChiefFacade,
    brace: str,
    framing: str,
    stays: str,
    expected_supported: bool,
    expected_legacy_blocked: bool,
) -> None:
    verdict = facade.assess_cad_support_domain(
        {
            "brace_topology": brace,
            "framing_mode": framing,
            "portal_stays": stays,
            "material_zones": {"portal": "Q460C", "deck_walkway": "6082-T6"},
            "interface_lock": True,
            "custom_angle_mode": False,
        }
    )
    assert verdict.supported_by_sw_compiler is expected_supported
    assert verdict.legacy_is_concept_would_have_blocked is expected_legacy_blocked
    assert verdict.requires_live_sw_readback is True
    assert verdict.replaces_legacy_is_concept is True
    assert verdict.engineering_release is False


def test_cad_support_verdict_blocks_custom_angle_mode_and_unlocked_interface(
    facade: UnifiedChiefFacade,
    l3_specs_by_name: dict[str, Any],
) -> None:
    custom_angle_verdict = facade.assess_cad_support_domain(
        FacadeDesignRequest(
            prompt="变倾角概念测试",
            brace_topology="K_BRACE",
            custom_angle_mode=True,
            arm_angle_deg=38.0,
        )
    )
    assert custom_angle_verdict.supported_by_sw_compiler is False
    assert any("custom_angle_mode" in item for item in custom_angle_verdict.unsupported_features)

    unlocked_spec = replace(l3_specs_by_name["M1_L3_FISHBELLY_35_4M"], interface_lock=False)
    handoff = facade.compile_cad_handoff(unlocked_spec, run_mock_readback=True)
    assert handoff["cad_support_verdict"].supported_by_sw_compiler is False
    assert handoff["manifest"] is None
    assert handoff["sw_manifest_summary"] is None
    assert handoff["readback_audit"] is None


def test_compile_cad_handoff_multimaterial_hybrid_mock_readback(
    facade: UnifiedChiefFacade,
    l3_specs_by_name: dict[str, Any],
) -> None:
    hybrid_spec = l3_specs_by_name["M1_L3_ASYM_HYBRID_36M"]
    handoff = facade.compile_cad_handoff(hybrid_spec, run_mock_readback=True)
    verdict = handoff["cad_support_verdict"]
    sw_sum = handoff["sw_manifest_summary"]
    assert verdict.supported_by_sw_compiler is True
    assert verdict.mock_readback_passed is True
    assert verdict.requires_live_sw_readback is True
    assert sw_sum["topology_tags"]["has_g10_isolation"] is True
    assert sw_sum["readback_audit"]["passed"] is True
    assert sw_sum["readback_audit"]["interference_volume_mm3"] == 0.0
    assert sw_sum["engineering_release"] is False


# ---------------------------------------------------------------------------
# 5. EvolutionPanelState Honesty & Unverified / Clashing Event Rejection
# ---------------------------------------------------------------------------


def test_evolution_panel_empty_is_honest_abstain_ood(facade: UnifiedChiefFacade) -> None:
    panel = facade.build_evolution_panel([])
    assert panel.overall_status == "ABSTAIN_OOD"
    assert panel.total_ingested == 0
    assert panel.accepted_count == 0
    assert panel.rejected_count == 0
    assert panel.mean_sigma_before is None
    assert panel.mean_mae_after is None
    assert panel.engineering_release is False


def test_evolution_panel_preserves_calibrating_and_evolved_states_honestly(
    facade: UnifiedChiefFacade,
) -> None:
    # 1. Calibrating-only sequence must stay CALIBRATING (never fake EVOLVED_IN_DOMAIN)
    cal_events = [
        _sample_evolution_event(
            event_id="E_CAL_1",
            bridge_id="F01",
            status="CALIBRATING",
            sigma_before=2.0,
            sigma_after=0.8,
            mae_before=20.0,
            mae_after=1.0,
            p_safe_before=0.40,
            p_safe_after=0.60,
            new_causal_memory_id="CM_CAL_1",
            post_update={"ood": True, "status": "ABSTAIN_OOD"},
        ),
        _sample_evolution_event(
            event_id="E_CAL_2",
            bridge_id="F02",
            status="CALIBRATING",
            sigma_before=1.6,
            sigma_after=0.4,
            mae_before=16.0,
            mae_after=0.6,
            p_safe_before=0.50,
            p_safe_after=0.72,
            new_causal_memory_id="CM_CAL_2",
            post_update={"ood": True, "status": "ABSTAIN_OOD"},
        ),
    ]
    cal_panel = facade.build_evolution_panel(cal_events)
    assert cal_panel.overall_status == "CALIBRATING"
    assert cal_panel.accepted_count == 2
    assert cal_panel.rejected_count == 0
    assert cal_panel.status_counts == {"CALIBRATING": 2, "EVOLVED_IN_DOMAIN": 0, "ABSTAIN_OOD": 0}
    assert cal_panel.mean_sigma_reduction_pct == pytest.approx(66.667, abs=1e-2)
    assert cal_panel.mean_mae_reduction_pct == pytest.approx(95.556, abs=1e-2)
    assert cal_panel.causal_memory_ids == ("CM_CAL_1", "CM_CAL_2")
    assert cal_panel.engineering_release is False

    # 2. Genuine verified non-OOD EVOLVED_IN_DOMAIN transition
    evolved_event = _sample_evolution_event(
        event_id="E_EVO_3",
        bridge_id="F03",
        status="EVOLVED_IN_DOMAIN",
        sigma_before=0.8,
        sigma_after=0.18,
        mae_before=4.0,
        mae_after=0.25,
        p_safe_before=0.78,
        p_safe_after=0.97,
        new_causal_memory_id="CM_EVO_3",
        post_update={"ood": False, "status": "IN_DOMAIN"},
    )
    evo_panel = facade.build_evolution_panel(cal_events + [evolved_event])
    assert evo_panel.overall_status == "EVOLVED_IN_DOMAIN"
    assert evo_panel.status_counts["EVOLVED_IN_DOMAIN"] == 1
    assert evo_panel.status_counts["CALIBRATING"] == 2
    assert evo_panel.latest_p_safe_after == pytest.approx(0.97)

    # 3. Regression back to ABSTAIN_OOD must downgrade overall_status honestly
    regressed_event = _sample_evolution_event(
        event_id="E_OOD_4",
        bridge_id="F07",
        topology_family="unseen_hybrid_stay",
        status="ABSTAIN_OOD",
        new_causal_memory_id="CM_OOD_4",
        post_update={"ood": True, "status": "ABSTAIN_OOD"},
    )
    reg_panel = facade.build_evolution_panel(cal_events + [evolved_event, regressed_event])
    assert reg_panel.overall_status == "ABSTAIN_OOD"
    assert reg_panel.status_counts["ABSTAIN_OOD"] == 1


def test_evolution_panel_rejects_clashing_unverified_and_dishonest_events(
    facade: UnifiedChiefFacade,
) -> None:
    bad_events = [
        _sample_evolution_event(event_id="E_BAD_CLASH", zero_clash_verified=False, status="EVOLVED_IN_DOMAIN"),
        _sample_evolution_event(event_id="E_BAD_SOLVER", solver_converged=False, status="EVOLVED_IN_DOMAIN"),
        _sample_evolution_event(event_id="E_BAD_HASH", verified_physics_sha256="not-a-sha256"),
        _sample_evolution_event(event_id="E_BAD_CMID", new_causal_memory_id=""),
        _sample_evolution_event(event_id="E_BAD_REL", engineering_release=True),
        _sample_evolution_event(
            event_id="E_DISHONEST_EVO",
            status="EVOLVED_IN_DOMAIN",
            post_update={"ood": True, "status": "ABSTAIN_OOD"},
        ),
    ]
    panel = facade.build_evolution_panel(bad_events)
    assert panel.total_ingested == 6
    assert panel.accepted_count == 0
    assert panel.rejected_count == 6
    assert panel.overall_status == "ABSTAIN_OOD"
    assert panel.events == ()
    reasons_by_id = {row["event_id"]: row["rejection_reasons"] for row in panel.rejected_events}
    assert "zero_clash_not_verified" in reasons_by_id["E_BAD_CLASH"]
    assert "solver_not_converged" in reasons_by_id["E_BAD_SOLVER"]
    assert "unverified_physics_sha256" in reasons_by_id["E_BAD_HASH"]
    assert "missing_causal_memory_id" in reasons_by_id["E_BAD_CMID"]
    assert "engineering_release_must_be_false" in reasons_by_id["E_BAD_REL"]
    assert "dishonest_evolved_claim_while_post_update_ood" in reasons_by_id["E_DISHONEST_EVO"]

    with pytest.raises(ValueError, match="Rejected 6"):
        facade.build_evolution_panel(bad_events, strict=True)


# ---------------------------------------------------------------------------
# 6. CLI JSON-over-Stdio Contract Tests (C# ProcessStartInfo Readiness)
# ---------------------------------------------------------------------------


def test_cli_offline_self_check_subprocess() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-m",
            "IntelligentDesignEngine.deep_span.m4_facade.cli",
            "--offline-self-check",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["schema"] == FACADE_SCHEMA
    assert data["status"] == "PASS"
    assert data["engineering_release"] is False
    assert all(data["checks"].values()) is True
    assert data["isolation"] == {
        "m2_core_imported": False,
        "m3_blind_imported": False,
        "win32com_client_imported": False,
    }
    assert data["default_balanced_response"]["design_id"] == "M1_L3_FISHBELLY_35_4M"
    assert data["lightweight_recommended"] == "M1_L3_F06_ZERO_CLASH"
    assert data["conflict_negotiation_status"] == "NEEDS_USER_DECISION"
    assert data["override_negotiation_status"] == "PENDING_HUMAN_AUTHORIZATION"
    assert len(data["self_check_sha256"]) == 64


def test_cli_request_json_and_evolution_events_roundtrip(tmp_path: Path) -> None:
    req_file = tmp_path / "request.json"
    ev_file = tmp_path / "evolution_events.json"

    req_payload = {
        "prompt": "单箱梁检查车设计，兼顾结构安全裕度与宽频抗振刚度，自重不是首要目标。",
        "span_mm": 35400.0,
        "bottom_mm": 20400.0,
        "height_mm": 3800.0,
        "gauge_mm": 5800.0,
        "rails": 2,
        "offset_mm": 0.0,
        "barriers_mm": [0.0, 0.0],
        "slope_pct": 0.0,
        "rated_kn": 18.0,
        "wind_pa": 250.0,
        "brace_topology": "K_BRACE",
        "framing_mode": "fish_belly",
        "portal_stays": "spatial_xz",
        "allow_live_solvers": False,
        "engineering_release": False,
    }
    ev_payload = {
        "evolution_events": [
            _sample_evolution_event(
                event_id="E_CLI_1",
                status="CALIBRATING",
                new_causal_memory_id="CM_CLI_1",
                post_update={"ood": True, "status": "ABSTAIN_OOD"},
            ),
            _sample_evolution_event(
                event_id="E_CLI_CLASH_REJECT",
                zero_clash_verified=False,
                status="EVOLVED_IN_DOMAIN",
                new_causal_memory_id="CM_CLI_BAD",
            ),
        ]
    }
    req_file.write_text(json.dumps(req_payload, ensure_ascii=False), encoding="utf-8")
    ev_file.write_text(json.dumps(ev_payload, ensure_ascii=False), encoding="utf-8")

    # Verify load_evolution_events_from_json helper directly too
    loaded = load_evolution_events_from_json(ev_file)
    assert len(loaded) == 2

    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-m",
            "IntelligentDesignEngine.deep_span.m4_facade.cli",
            "--request-json",
            str(req_file),
            "--evolution-events-json",
            str(ev_file),
            "--no-mock-readback",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["status"] == "PASS"
    assert data["schema"] == FACADE_SCHEMA
    assert data["engineering_release"] is False
    assert data["design_id"] == "M1_L3_FISHBELLY_35_4M"
    assert data["negotiation_status"] == "READY"
    assert data["cad_support_verdict"]["supported_by_sw_compiler"] is True
    assert data["cad_support_verdict"]["requires_live_sw_readback"] is True
    assert data["evolution_panel"]["overall_status"] == "CALIBRATING"
    assert data["evolution_panel"]["accepted_count"] == 1
    assert data["evolution_panel"]["rejected_count"] == 1
    assert verify_response_seal(data) is True


def test_cli_request_json_rejects_live_solvers(tmp_path: Path) -> None:
    req_file = tmp_path / "live_forbidden.json"
    req_file.write_text(
        json.dumps({"prompt": "单箱梁检查车设计", "allow_live_solvers": True}, ensure_ascii=False),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-m",
            "IntelligentDesignEngine.deep_span.m4_facade.cli",
            "--request-json",
            str(req_file),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 2
    data = json.loads(proc.stdout)
    assert data["status"] == "ERROR"
    assert data["error_type"] == "PermissionError"
    assert data["engineering_release"] is False
