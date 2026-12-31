"""Offline deterministic pytest suite for ``IntelligentDesignEngine.deep_span.m4_facade``.

Guarantees:
- 0 ANSYS 18.0 launches, 0 OCCT/CadQuery launches, 0 SolidWorks 2018 COM launches, 0 live LLM calls.
- Verifies strict offline-path isolation (no eager or offline-pipeline import of ``m2_core``, ``m3_blind``, or ``win32com.client``).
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

from IntelligentDesignEngine.deep_span.l4_delivery import find_vendor_markers
from IntelligentDesignEngine.deep_span.m4_facade import (
    FACADE_SCHEMA,
    CadSupportDomainVerdict,
    EvolutionEventItem,
    EvolutionPanelState,
    FacadeDesignRequest,
    FacadeDesignResponse,
    UnifiedChiefFacade,
    UniversalDesignRequest,
    canonical_json,
    load_evolution_events_from_json,
    verify_response_seal,
)
from IntelligentDesignEngine.deep_span.v4_norms import verify_contract


REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
T1_EVIDENCE_FILE = DOCS_DIR / "deep_span_m1_physics_evidence.json"
M2_VISION_EVIDENCE_FILE = DOCS_DIR / "deep_span_m2_vision_evidence.json"


@pytest.fixture(scope="module")
def facade() -> UnifiedChiefFacade:
    return UnifiedChiefFacade()


@pytest.fixture(scope="module")
def l3_specs_by_name() -> dict[str, Any]:
    # Avoid loading the physics stack during joint collection with the
    # zero-dependency steering and drawing tests.
    from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import level3_fleet
    return {spec.name: spec for spec in level3_fleet()}


def _stock_sha(spec):
    from IntelligentDesignEngine.deep_span.ansys_compiler import seal
    from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import stock_record
    return seal(stock_record(spec))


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
    # Collection of the benchmark suite already imports M2. Inspect the full
    # pipeline in a clean interpreter, independently of suite collection order.
    code = """
import json, sys
from IntelligentDesignEngine.deep_span.m4_facade import FacadeDesignRequest, UnifiedChiefFacade
response = UnifiedChiefFacade().run_offline_pipeline(
    FacadeDesignRequest(prompt="单箱梁检查车设计，兼顾结构性能、宽频抗振与通行净空，按工程默认稳健方案择优。"),
    run_mock_readback=True)
forbidden = {"m2_core", "m3_blind", "cadquery", "OCP"}
print(json.dumps([response.engineering_release, [
    m for m in sys.modules
    if forbidden.intersection(m.split(".")) or m == "win32com.client" or m.startswith("win32com.client.")
]]))
"""
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code], cwd=str(REPO_ROOT),
                          capture_output=True, check=True, timeout=60)
    assert json.loads(proc.stdout) == [False, []]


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
    expected_graph_sha = _stock_sha(expected_spec)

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
    assert r1.structural_graph_sha256 == _stock_sha(l3_specs_by_name["M1_L3_F06_ZERO_CLASH"])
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
        assert verdict.structural_graph_sha256 == _stock_sha(spec)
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


# Wave 2.3. Preserve the offline import contract above. Universal design is an
# explicitly requested, in-process numerical workflow run by a CLI subprocess.
_SURVEY = [[-7300, 0], [7300, 0], [11250, 2980], [15800, 3220],
           [15800, 3680], [-15800, 3680], [-15800, 3220], [-11260, 3010]]
_OBSTACLE = [[2850, -150], [3300, -150], [3300, -15], [2850, -15]]
_L4 = "IntelligentDesignEngine.deep_span.m4_facade.cli"


def _cli(operation, payload, rc=0):
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-m", _L4, operation],
        cwd=REPO_ROOT, input=json.dumps(payload, ensure_ascii=False), text=True,
        capture_output=True, encoding="utf-8", timeout=900)
    assert proc.returncode == rc, (operation, proc.stdout[:800], proc.stderr[-300:])
    result = json.loads(proc.stdout)
    assert result["engineering_release"] is False
    assert result["status"] == {0: "PASS", 1: "FAIL", 2: "ERROR"}[rc]
    return result


def test_public_api_and_legacy_import_are_the_same_facade():
    from IntelligentDesignEngine.deep_span.m4_facade.unified_facade import UnifiedChiefFacade as Legacy
    assert Legacy is UnifiedChiefFacade
    assert callable(Legacy().design_universal)


@pytest.mark.parametrize("span,rails", [(15., 2), (16.41, 2), (23.738, 3), (37.58, 4), (50., 4)])
def test_continuous_spans_without_family_substitution(facade, span, rails):
    from IntelligentDesignEngine.deep_span.l4_dxf import verify_l4_envelope_sha256
    preview = facade.parse_dxf(span_m=span, rail_count=rails)
    e = preview["envelope"]
    assert e["span_m"] == span and len(e["rail_seats_mm"]) == rails
    assert verify_l4_envelope_sha256(e) and "<svg" in preview["svg"]
    assert e["engineering_release"] is False and e["interface_lock"] is True
    assert facade.parse_dxf(envelope=e)["envelope"] == e


@pytest.mark.parametrize("fields", [
    {"rail_count": 1}, {"rail_count": True}, {"rail_count": 5}, {"span_m": 14.9999}, {"span_m": 50.01},
    {"interface_lock": False}, {"custom_angle_mode": "false"}, {"engineering_release": True},
    {"allow_live_solvers": True}, {"weights": {"mass_lightweight": -10}}, {"weights": {"other": 1}},
    {"operating_load_kn": 18}, {"rail_seats_mm": [-100, 10]},
    {"polyline": _SURVEY, "dxf_path": "other.dxf"}, {"polyline": [[0, 0], [1, 0]]},
    {"polyline": _SURVEY, "obstacles": [[[1, 1], [1, 1], [1, 1]]]},
])
def test_universal_request_fails_closed(facade, fields):
    with pytest.raises(ValueError):
        facade.parse_dxf({"span_m": 31.6, "rail_count": 3, **fields})


@pytest.mark.parametrize("path", [r"C:\Temp\l4", r"F:\archive", "C:escape", "../outside",
                                   "docs/l4_wave1", "docs/l4_wave2/submodel",
                                   "docs/l4_wave2/cad_sw", "IntelligentDesignEngine/deep_span/l4_delivery"])
def test_no_output_escape_or_frozen_asset_overwrite(facade, path):
    with pytest.raises(ValueError):
        facade.execute("parse-dxf", dict(span_m=31.6, rail_count=3, output_dir=path))


@pytest.mark.parametrize("key,value", [("rail_kn", 5.999), ("seat_kn", 0), ("seat_kn", -.01),
                                       ("k_nom", 1.49), ("k_105", 1.49), ("k_park", 1.249),
                                       ("states", 0), ("rail_kn", float("nan")), ("k_park", True)])
def test_mandatory_reactions_and_overturning_are_not_preferences(key, value):
    from IntelligentDesignEngine.deep_span.m4_facade import check_support_reactions
    base = dict(rail_kn=6, seat_kn=.001, k_nom=1.50, k_105=1.50, k_park=1.25, states=132)
    assert check_support_reactions(base, 31.6)["passed"]
    assert not check_support_reactions(base, 16.41)["passed"]
    assert not check_support_reactions({**base, key: value}, 31.6)["passed"]
    assert not check_support_reactions({k: v for k, v in base.items() if k != key}, 31.6)["passed"]


def test_real_evolution_stream_and_seal_are_checked(facade):
    rows = json.loads((DOCS_DIR / "l4_wave1/l4_b_evolution_events.json").read_bytes())
    if isinstance(rows, dict):
        rows = rows.get("events", rows.get("evolution_events"))
    panel = facade.evolution_panel(evolution_events=rows[:3])
    assert panel["accepted_count"] == panel["sealed_event_count"] == len(panel["heldout_mae_curve"]) == 3
    assert facade.evolution_panel(evolution_events=[])["overall_status"] == "ABSTAIN_OOD"
    with pytest.raises(ValueError):
        facade.evolution_panel(evolution_events=[rows[0], rows[0]])
    with pytest.raises(ValueError):
        facade.evolution_panel(evolution_events=[dict(rows[0], sigma_after=1.234)])
    with pytest.raises(ValueError):
        facade.evolution_panel(evolution_events=[dict(rows[0], engineering_release=True)])


def test_cad_support_and_refusals_through_real_cli(facade):
    accepted = _cli("cad-support", dict(brace_topology="K_BRACE", framing_mode="fish_belly",
                                        portal_stays="spatial_xz", material_zones={
                                            "mid_truss": "Q355B", "deck_walkway": "6061-T6"}))
    assert accepted["supported_by_sw_compiler"] and accepted["requires_live_sw_readback"]
    for fields in ({"material_zones": {"unknown": "Q355B"}}, {"web_topology": {"ghost": "pratt"}},
                   {"custom_angle_mode": True}, {"interface_lock": False}, {"brace_topology": "FRXFR"}):
        assert not facade.execute("cad-support", fields)["supported_by_sw_compiler"]
    refused = _cli("design-universal", dict(span_m=31.6, rail_count=3, custom_angle_mode=True))
    assert refused["decision_status"] == "UNSUPPORTED" and refused["candidates"] == []
    assert not refused["cad_support_domain"]["supported_by_sw_compiler"]
    assert "custom_angle_mode" in refused["reason"]
    assert "false" in _cli("steering", {"baseline_design": {"engineering_release": True}}, 2)["error"]
    assert _cli("parse-dxf", dict(span_m=18.2, rail_count=2, output_dir=r"C:\forbidden"), 2)["error"]


def test_unseen_31_6m_dxf_obstacle_design_steering_delivery_and_defense_replay(facade, tmp_path, monkeypatch):
    import hashlib
    import zipfile
    from IntelligentDesignEngine.deep_span import l4_dxf
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import seal_payload
    from IntelligentDesignEngine.deep_span.m4_facade import UNIVERSAL_AXES
    if sys.platform == "win32":
        assert tmp_path.resolve().drive.upper() == "E:"
    drawing = tmp_path / "survey-31.6.dxf"
    drawing.write_text(l4_dxf.write_ascii_dxf(lwpolylines=[
        dict(layer="BRIDGE_SECTION", vertices=_SURVEY, closed=True),
        dict(layer="OBSTACLE", vertices=_OBSTACLE, closed=True)]), encoding="ascii")
    parsed = _cli("parse-dxf", dict(span_m=31.6, rail_count=3, name="自定义非对称箱梁 31.6 m",
                                    dxf_path=str(drawing), output_dir=str(tmp_path / "preview")))
    env = parsed["envelope"]
    assert l4_dxf.verify_l4_envelope_sha256(env) and env["schema"] == "L4-ENVELOPE-1"
    assert env["obstacles"] == [_OBSTACLE] and env["polyline"] == _SURVEY
    assert len(env["rail_seats_mm"]) == 3 and env["span_m"] == 31.6
    assert json.loads(Path(parsed["paths"]["envelope_json"]).read_bytes()) == env
    assert Path(parsed["paths"]["overlay_svg"]).read_text(encoding="utf-8") == parsed["svg"]
    assert all(token in parsed["svg"] for token in ("OBS1", "layer-identifiers", "450 × 135 mm"))
    inline = facade.parse_dxf(span_m=31.6, rail_count=3, polyline=_SURVEY + [_SURVEY[0]],
                              obstacles=[_OBSTACLE])["envelope"]
    assert all(inline[k] == env[k] for k in ("polyline", "obstacles", "rail_seats_mm"))
    weights = dict(zip(UNIVERSAL_AXES, [30, 30, 20, 15, 5]))
    src = DOCS_DIR / "l4_wave1/l4_b_evolution_events.json"
    journal = tmp_path / "measurements.json"
    design = _cli("design-universal", dict(envelope=env, weights=weights, surrogate_events_path=str(src),
                                            persistent_store_path=str(journal), blind_isolation=False))
    assert verify_response_seal(design) and design["decision_status"] == "READY"
    assert design["envelope"] == env and len(design["candidates"]) >= 3
    assert design["search_budget"] == 12 and not design["auto_redesigned_on_steer"]
    assert 1 <= design["search_used"] == len(design["search_rounds"]) <= 12
    assert design["search_used"] <= 4 or any(r["operator_applied"] == "elbow_bay_dfm" for r in design["search_rounds"])
    assert design["evolution_events"] and design["evolution_badge"] in ("CALIBRATING", "EVOLVED_IN_DOMAIN")
    events = design["evolution_events"]
    assert facade.evolution_panel(evolution_events=events)["sealed_event_count"] == len(events)
    for e in events:
        assert e["error_scope"] == "heldout_probe_mae"
        assert e["sigma_before"] > 0 and e["sigma_after"] > 0
        assert e["mae_before"] >= 0 and e["mae_after"] >= 0
        if e["badge"] == "EVOLVED_IN_DOMAIN":
            assert e["sigma_after"] < e["sigma_before"] and e["mae_after"] < e["mae_before"]
    assert design["cad_support_domain"]["supported_by_sw_compiler"]
    assert design["selected"]["dfm_audit"]["passed"] and all(design["selected"]["hard_gates"].values())
    assert design["surrogate_screen"]["model"] == "ModalSpacePIGP"
    assert design["surrogate_screen"]["full_physics_required"]
    assert design["surrogate_screen"]["persistence_enabled"] and not design["surrogate_screen"]["blind_isolation"]
    assert len(_calibrated_channels(design["surrogate_screen"])) == 5
    journal_members = {v["physics_sha256"] for v in json.loads(journal.read_bytes())["observations"]}
    assert journal_members == {v["physics_sha256"] for v in design["candidates"]
                               if v["surrogate_screen"]["observation_admitted"]}
    assert set(design["weights"]) == set(UNIVERSAL_AXES)
    ledger = design["reaction_gate"]
    assert ledger["passed"] and ledger["equilibrium_checked"]
    assert ledger["max_residual_error_kn"] <= 1e-5
    assert ledger["max_residual_error_kn"] == max(row["max_residual_error_kn"] for row in ledger["cases"])
    assert ledger["states"] == len(ledger["cases"]) == design["selected"]["buckling"]["evaluated_states"] == 132
    assert {row["settlement_mm"] for row in ledger["cases"]} == {-0.4, 0, 0.4}
    assert {row["overturning_group"] for row in ledger["cases"]} == {None, "k_nom", "k_105", "k_park"}
    for case in ledger["cases"]:
        assert len(case["seat_kn"]) == 6 and min(case["seat_kn"]) > 0
        assert len(case["rail_kn"]) == 3 and min(case["rail_kn"]) >= 6
        for i, reaction in enumerate(case["rail_kn"]):
            assert reaction == pytest.approx(sum(case["seat_kn"][2*i:2*i+2]))
        group = case["overturning_group"]
        if group:
            assert case["overturning_factor"] >= ledger["limits"][group]
    base_web = design["selected"]["zones"]["web_bracing"]
    steered = _cli("steering", dict(design=design, steering_text=f"保持登车接口不变，{base_web} 断货，减重优先。"))
    revised, card = steered["design"], steered["steering_diff_card"]
    assert verify_response_seal(revised) and revised["selected_design_id"] != design["selected_design_id"]
    assert card["baseline_design_id"] == design["selected_design_id"] and card["decision_status"] == "READY"
    assert steered["auto_redesigned_on_steer"] and revised["auto_redesigned_on_steer"]
    assert len(revised["candidates"]) > len(design["candidates"])
    assert revised["physics_sha256"] not in {c["physics_sha256"] for c in design["candidates"]}
    assert revised["evolution_events"][:len(events)] == events
    assert revised["screening_history"][:len(design["screening_history"])] == design["screening_history"]
    assert revised["dual_assembly_paths"]["pure_sldasm"].endswith(".SLDASM")
    assert revised["dual_assembly_paths"]["bridge_scene_sldasm"].endswith("_BridgeScene.SLDASM")
    assert revised["dual_assembly_paths"]["inspection_html"].endswith(".html")
    assert revised["dual_assembly_paths"]["planned_only"] and revised["dual_assembly_paths"]["bom_excluded_ref"]
    assert "web_bracing" in card["changed_zones"] and "interface_lock" in card["preserved_locked_zones"]
    assert base_web in steered["facade_request_patch"]["contract_caps"]["blacklisted_codes"]
    assert revised["selected"]["zones"]["web_bracing"] != base_web
    _check_durable_experience(journal, revised)
    _check_sealed_s02_and_handoffs(facade, revised, tmp_path, monkeypatch)
    english = facade.steering("Keep boarding interface locked and reduce weight.", design=revised)
    assert english["facade_request_patch"]["interface_lock"] and not english["engineering_release"]
    assert len(english["design"]["steering_history"]) == 3
    assert base_web in english["facade_request_patch"]["contract_caps"]["blacklisted_codes"]
    assert english["design"]["selected"]["zones"]["web_bracing"] != base_web
    assert "interface_lock" in english["steering_diff_card"]["preserved_locked_zones"]
    # Build the synthetic redaction controls at runtime, as in the delivery tests.
    sample_zh = "样例设备" + "有限" + "公司"
    sample_en = "Example Co" + "rp"
    assert find_vendor_markers(sample_zh) and find_vendor_markers(sample_en)
    followup = facade.steering(f"{sample_zh}，{sample_en}.，轻量化优先", design=english["design"])
    assert followup["design"]["selected"]["zones"]["web_bracing"] != base_web
    assert "样例设备" not in str(followup) and sample_en.lower() not in str(followup).lower()
    assert followup["design"]["physics_sha256"] == revised["physics_sha256"]
    assert followup["design"]["evidence_sha256"] != revised["evidence_sha256"]
    panel = _cli("evolution-panel", {})
    assert panel["model"] == "ModalSpacePIGP" and panel["overall_status"] == "CALIBRATING"
    assert panel["sealed_event_count"] == len(panel["heldout_mae_curve"]) == panel["accepted_count"] == 113
    assert panel["mean_sigma_before"] > panel["mean_sigma_after"] > 0
    assert panel["events_sha256"] == revised["evolution_panel"]["events_sha256"]
    provenance = revised["provenance"]
    for key in ("structural_graph_sha256", "geometry_sha256", "physics_sha256", "evidence_sha256"):
        assert len(provenance[key]) == 64 and int(provenance[key], 16) > 0 and revised[key] == provenance[key]
    cad = _cli("cad-manifest", dict(design=revised, output_dir=str(tmp_path / "cad")))
    assert cad["summary"]["instances"] > cad["summary"]["unique_parts"] > 0
    assert cad["provenance"] == provenance and cad["summary"]["requires_live_sw_readback"]
    assert all(Path(file).is_file() for file in cad["paths"].values())
    joints = _cli("submodel-extract", dict(design=revised, output_dir=str(tmp_path / "joints")))
    assert not joints["analysis_run"] and joints["element"] == "SHELL181"
    assert "dfm_bolted_splice_flange" in {j["joint_kind"] for j in joints["joints"]}
    package = _cli("export-delivery", dict(design=revised, output_dir=str(tmp_path / "kit")))
    paths = {key: Path(value) for key, value in package["paths"].items()}
    assert package["provenance"] == provenance and package["replay"]["verified"]
    uq = package["uq_summary"]
    assert uq == json.loads(paths["bundle_json"].read_bytes())["uq_100_summary"]
    assert uq["status"] == "COMPLETED" and uq["sample_count"] == 4 and not uq["probabilistic"]
    assert uq["survival_count"] == sum(row["passed"] for row in uq["corners"])
    assert uq["all_corners_passed"] == (uq["survival_count"] == uq["sample_count"])
    assert uq["failed_checks"] == sorted({k for r in uq["corners"] for k in r["failed_checks"]})
    assert uq["states_evaluated"] == 4 * revised["selected"]["metrics"]["states"]
    assert {(r["wind_factor"], r["live_factor"]) for r in uq["corners"]} == {
        (.95, .95), (.95, 1.05), (1.05, .95), (1.05, 1.05)}
    assert len({c["stress_mpa"] for c in uq["corners"]}) == 4
    assert uq["worst_stress_mpa"] == max(c["stress_mpa"] for c in uq["corners"])
    assert {".docx", ".csv", ".json", ".svg", ".dxf", ".md"} <= {p.suffix for p in paths.values()}
    ir = json.loads(Path(cad["paths"]["manifest_json"]).read_bytes())
    _check_member_projection(ir, paths)
    manifest = json.loads(paths["manifest_json"].read_bytes())
    assert manifest["schema"] == "L4-REPLAY-1" and not manifest["engineering_release"]
    for f in manifest["files"]:
        assert hashlib.sha256((tmp_path / "kit" / f["relative_path"]).read_bytes()).hexdigest() == f["sha256"]
    for key, path in paths.items():
        if key == "calc_book_docx":
            with zipfile.ZipFile(path) as doc:
                text = doc.read("word/document.xml").decode("utf8")
                assert text.count("<w:drawing>") == 2
                for name in ("section", "limits"):
                    assert doc.read(f"word/media/{name}.png").startswith(b"\x89PNG")
                assert all(s in text for s in ("GB/T 3811", "GB 50017", "1.35–3.30 Hz", "荷载角点", "528"))
                assert "未进行不确定性抽样" not in text
            assert "132" in text and "engineering_release: false" in text
        else:
            text = path.read_text(encoding="utf-8-sig")
        assert "样例设备" not in text and sample_en.lower() not in text.lower()
    verify = dict(manifest_path=str(paths["manifest_json"]), expected_provenance=provenance)
    receipt = _cli("verify-replay", verify)
    assert receipt["verified"] and receipt["files_valid"] == receipt["files_checked"] == len(manifest["files"])
    # Preserve all nine original artifacts, add two independent review receipts,
    # and include each file emitted by an optional Track 2 writer.
    manufacturing = [f for f in manifest["files"] if f["relative_path"].startswith("manufacturing/")]
    assert len(manifest["files"]) == 9 + 2 + len(manufacturing)
    assert {f["role"] for f in manifest["files"]} >= {
        "bundle_json", "design_json", "envelope_json", "bom_csv", "bom_json", "drawing_svg",
        "drawing_dxf", "calc_book_md", "calc_book_docx", "norm_contract_json", "factory_checks_json"}
    for key in ("norm_contract", "factory_checks"):
        assert manifest[key] == package[key] == json.loads(paths[key + "_json"].read_bytes())
    assert package["factory_checks"]["dynamic_1_25x"]["method"] == "SIGNED_BEAM_ENVELOPE"
    assert package["factory_checks"]["hanger_interface_envelope"]["case_count"] > ledger["states"]
    assert package["manufacturing_pack"] == manifest["manufacturing_pack"]
    assert receipt["result_sha256"] == seal_payload(receipt, exclude_keys=("result_sha256", "status"))
    paths["bom_csv"].write_bytes(paths["bom_csv"].read_bytes() + b"\nforged")
    assert not _cli("verify-replay", verify, 1)["verified"]
    revised["selected"]["reaction_gate"]["cases"][0]["seat_kn"][0] = -1
    with pytest.raises(ValueError, match="seal"):
        facade.export_delivery(revised, output_dir=tmp_path / "unsafe")
    assert not (tmp_path / "unsafe").exists()


def _check_member_projection(ir, paths):
    """Match every BOM axis to the actual world-space IR, including block plates."""
    import math
    from xml.etree import ElementTree

    bundle = json.loads(paths["bundle_json"].read_bytes())
    parts = {p["part_key"]: p for p in ir["parts"]}
    by_id = {i["instance_id"]: i for i in ir["instances"]}
    assert len(bundle["members"]) == len(by_id)
    assert len(by_id) == len(ir["instances"])
    for m in bundle["members"]:
        instance = by_id.pop(m["member_id"])
        part = parts[instance["part_key"]]
        start, end = m["start_mm"], m["end_mm"]
        assert math.dist(start, end) == pytest.approx(part["length_mm"])
        assert tuple((a + b) / 2 for a, b in zip(start, end)) == pytest.approx(instance["world_origin_mm"])
        lo, hi = instance["world_bounds_mm"]
        for point in (start, end):
            assert all(a - 0.01 <= x <= b + 0.01 for x, a, b in zip(point, lo, hi))
        assert m["material"] == instance["material_grade"]
        assert m["mass_kg_override"] == part["unit_mass_kg"]
    assert not by_id
    assert sum(m["mass_kg_override"] for m in bundle["members"]) == pytest.approx(ir["expected_mass_kg"])
    svg = ElementTree.parse(paths["drawing_svg"])
    assert len(svg.findall(".//{*}g[@id='layer-members']/{*}line")) == 3 * len(ir["instances"])
    assert "BRIDGE  31600" in "".join(svg.getroot().itertext())
    # Check the actual native DXF dimension lines, not just the drawing title.
    dxf = paths["drawing_dxf"].read_text("ascii").splitlines()
    pairs = list(zip(dxf[::2], dxf[1::2]))
    entities = []
    for key, value in pairs:
        if key == "0":
            entities.append({})
        entities[-1][key] = value
    horizontal = [e for e in entities if e.get("8") == "DIMENSIONS" and e["0"] == "LINE"
                  and e["20"] == e["21"]]
    widths = [float(e["11"]) - float(e["10"]) for e in horizontal]
    assert widths[:4] == pytest.approx([31600, *bundle["segment_lengths_mm"]])
    assert widths[4] == pytest.approx(bundle["rail_gauge_mm"])
    for layer, axis, value in (("DIM_SPAN", 10, 31600), ("DIM_GAUGE", 10, bundle["rail_gauge_mm"]),
                               ("DIM_HEIGHT", 20, bundle["bridge_height_mm"])):
        measured = [abs(float(e[str(axis+1)]) - float(e[str(axis)])) for e in entities
                    if e.get("8") == layer and e["0"] == "LINE"]
        assert max(measured) == pytest.approx(value)
    assert sum(e.get("8") == "SECTION_OBSTACLES" for e in entities) == 4
    assert any("engineering_release: false" in line for line in dxf)


@pytest.mark.parametrize("section", ["双箱阶梯底", "五肋T梁"])
@pytest.mark.parametrize("rails", [2, 3, 4])
def test_support_bearing_strips_and_immutable_markers(facade, section, rails):
    from IntelligentDesignEngine.deep_span.m4_facade.compilation import _survey
    request = dict(span_m=31.6, rail_count=rails, section=section)
    e = facade.parse_dxf(request)["envelope"]
    assert len(_survey(e)[3]) == rails
    assert facade.parse_dxf(envelope=e)["envelope"] == e
    if section == "双箱阶梯底" and rails == 3:
        pins = [-5000, 0, 5000]
        fixed = facade.parse_dxf(**request, rail_seats_mm=pins)["envelope"]
        assert fixed["rail_seats_mm"] == pins
        with pytest.raises(ValueError, match="recess"):
            _survey(fixed)


def test_k_brace_transition_gussets_survive_takeoff_and_ir(facade, tmp_path):
    design = facade.design_universal(span_m=15.5, rail_count=2, brace_topology="K_BRACE")
    assert design["decision_status"] == "READY"
    selected = design["selected"]
    assert set(selected["zones"]["web_topology"].values()) == {"k_brace"}
    assert selected["cad_summary"]["guard_revision"] == "V4.1"
    assert all(selected["hard_gates"].values())
    assert selected["reaction_gate"]["states"] == 132
    cad = facade.cad_manifest(design, output_dir=tmp_path / "k")
    plates = set(selected["cad_summary"]["toe_gusset_ids"])
    manifest = json.loads(Path(cad["paths"]["manifest_json"]).read_bytes())
    assert manifest["expected_mass_kg"] == pytest.approx(selected["metrics"]["mass_kg"])
    if selected["cad_summary"].get("geometry_revision") == "R1":
        # R1 mitres directly meet both chord faces. A lap plate here is an
        # obsolete duplicate. Prove actual end-bearing on the compiled parts.
        from IntelligentDesignEngine.deep_span.m1_physics.ssot_audit import audit_end_contacts
        from IntelligentDesignEngine.deep_span.m4_facade.universal import reconstruct
        _, data = reconstruct(facade, design)
        assert data[0]["ssot"] and not plates
        assert not any(i["kind"] == "diagonal gusset" for i in manifest["instances"])
        contacts = audit_end_contacts(data[1]["parts"])
        assert contacts["checked_parts"] > 0 and contacts["contact_coverage_pct"] == 100.
        assert contacts["end_checks"] >= contacts["checked_parts"] and contacts["max_end_gap_mm"] <= .5
        return
    assert len(plates) == 8
    for item in manifest["instances"]:
        if item["instance_id"] in plates:
            assert item["kind"] == "diagonal gusset"
            lo, hi = item["world_bounds_mm"]
            assert sorted(b - a for a, b in zip(lo, hi)) == pytest.approx([10, 70, 227])
            plates.remove(item["instance_id"])
    assert not plates


def test_cli_and_wpf_quantities_share_the_same_canonical_numbers():
    ints = dict(span_m=32, rail_count=3, slope_pct=0, rated_kn=15, operating_load_kn=15,
                wind_pa=200, park_pa=800, wheel_limit_kn=38)
    floats = {k: float(v) if k != "rail_count" else v for k, v in ints.items()}
    floats["slope_pct"] = -0.0
    assert (canonical_json(UniversalDesignRequest.from_dict(ints).to_dict())
            == canonical_json(UniversalDesignRequest.from_dict(floats).to_dict()))
    for k in ints:
        with pytest.raises(ValueError):
            UniversalDesignRequest.from_dict({**ints, k: True})


def test_arpack_start_is_local_and_preserves_signed_modes_and_precision():
    import numpy as np
    from scipy.sparse import diags
    from scipy.sparse.linalg import eigsh
    from IntelligentDesignEngine.deep_span.l4_physics import consistent_buckling, generative_grammar
    from IntelligentDesignEngine.deep_span.m4_facade import analysis
    stiffness = diags(np.linspace(1.23456789123, 60.0, 40), format="csc")
    kg = diags(np.r_[-1., np.ones(39)], format="csc")
    a = analysis._solve_buckling(stiffness, kg, modes=1)
    b = analysis._solve_buckling(stiffness, kg, modes=1)
    assert a[0] == pytest.approx(1.23456789123, abs=1e-12, rel=1e-12)
    assert a[0] == b[0] and np.array_equal(a[1], b[1])
    assert generative_grammar.eigsh is consistent_buckling.eigsh is eigsh
    assert analysis.consistent_lambda_cr.__kwdefaults__ == consistent_buckling.consistent_lambda_cr.__kwdefaults__


def _offline_row(facade, req, env, recipe):
    """A tiny, internally balanced ledger. Never eligible for a CAD handoff."""
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import check_support_reactions
    from IntelligentDesignEngine.deep_span.m2_core.active_mf_agent import T3_ACTIONS
    from IntelligentDesignEngine.deep_span.m4_facade.rewrites import grammar_actions

    digest = _valid_sha(canonical_json([env["envelope_sha256"], recipe]))
    n = req.rail_count
    readings = [dict(label=f"{d}/{group}", settlement_mm=d, boundary="walking",
                     rail_kn=[12.] * n, seat_kn=[6.] * (2*n), overturning_group=group,
                     max_residual_error_kn=0., overturning_factor=2. if group else None)
                for d in (-.4, 0., .4) for group in (None, "k_nom", "k_105", "k_park")]
    m = dict(rail_kn=12., seat_kn=6., states=len(readings), k_nom=2., k_105=2., k_park=2.,
             mass_kg=7500.+recipe["web_wall_mm"]*100., wheel_load_kn=9., cost_cny=40000.,
             cost_fab_index=320., strength_util=.81, max_stress_mpa=202., deflection_ratio=.63,
             buckling_lambda=3.2, first_natural_freq_hz=2., min_clearance_mm=210.,
             broadband_z_acc_2pct=4., broadband_y_acc_2pct=3., broadband_acc_2pct=4.)
    ledger = dict(check_support_reactions(m, req.span_m), cases=readings, equilibrium_checked=True,
                  rail_count=n, spring_n_mm=recipe["spring_kn_mm"]*1000., max_residual_error_kn=0.)
    hard = dict.fromkeys(("zero_clash", "full_physics", "reactions_and_overturning", "dfm", "broadband",
                          "signed_buckling", "strength", "cad_preflight", "solver_converged", "interface_lock",
                          "loaded_clearance", "portal", "deck_plate", "clash_guard", "stability", "resolved_band"), True)
    zones = dict(web_bracing="RHS_50x80x" + str(recipe["web_wall_mm"]), root_truss="RHS_140x80x6",
                 interface_lock=True, framing_mode=recipe["framing_mode"], portal_stays=recipe["portal_stays"],
                 web_topology=recipe["web_topology"])
    for key in grammar_actions(recipe):
        if key.startswith("root_") and key in T3_ACTIONS and T3_ACTIONS[key][1] == "root":
            zones["root_truss"] = "RHS_"+"x".join(map(str, T3_ACTIONS[key][2]))
    return dict(recipe=recipe, design_id=digest[:16], geometry_sha256=digest, physics_sha256=digest,
                structural_graph_sha256=digest, hard_gates_passed=True, hard_gates=hard,
                zones=zones, material_zones={"root_truss": "Q355B", **recipe.get("material_zones", {})},
                interface_lock=True, dfm_audit=dict(passed=True, min_weld_angle_deg=35.),
                stability=dict(passed=True), broadband=dict(passed=True),
                buckling=dict(screened=False, evaluated_states=len(readings), lambda_cr=m["buckling_lambda"]),
                metrics=m, failures=[], reaction_gate=ledger,
                cad_summary=dict(manifest_sha256=digest, assembly_file=r"E:\planned\trial.SLDASM"),
                cad_support_domain=dict(supported_by_sw_compiler=True),
                surrogate_screen=dict(action="SAFE_PASS", evaluator_invoked=True, full_physics_required=True),
                engineering_release=False)


def _mock_search(callback, budget=12, **request):
    from IntelligentDesignEngine.deep_span.m4_facade import IterativeDesignSearchEngine
    engine = IterativeDesignSearchEngine(evaluator=callback, search_budget=budget)
    request = {"span_m": 26.41, "rail_count": 3, "evolution_events": [], **request}
    return engine, engine.search(request)


@pytest.mark.parametrize("cause,label,strategy", [
    ("Z_BROADBAND_RESONANCE", "z_anti_sway", "topological_switch_required"),
    ("DFM_WELD_ANGLE", "elbow_bay_dfm", "topological_switch_required"),
    ("NEGATIVE_RAIL_REACTION", "rail_load_redistribution", "parametric"),
    ("STRESS_OR_BUCKLING", "reinforce_chords", "parametric"),
    ("CLASH", "clear_conflict", "topological_switch_required"),
])
def test_iterative_diagnosis_rewrites_failed_load_path(cause, label, strategy):
    calls = []
    def evaluate(*args):
        row = _offline_row(*args)
        calls.append(row["recipe"])
        if len(calls) <= 4:
            row.update(failures=[cause], hard_gates_passed=False)
        return row

    engine, result = _mock_search(evaluate, 6)
    assert verify_response_seal(result) and result["decision_status"] == "READY"
    assert result["search_used"] == 5 and result["search_budget"] == 6
    seeds, child = result["search_rounds"][:4], result["search_rounds"][4]
    assert {s["recipe"]["framing_mode"] for s in seeds} == {"uniform", "haunched_root", "fish_belly"}
    assert {s["recipe"]["web_topology"] for s in seeds} == {"warren", "pratt", "x_brace", "k_brace"}
    assert "spatial_xz" in {s["recipe"]["portal_stays"] for s in seeds}
    assert all(s["round"] == 0 and s["skill_query"]["circuit_breaker"] for s in seeds)
    assert child["round"] == 1 and child["operator_applied"] == label
    assert child["diagnosis_before"]["failure_mode"] == cause
    assert child["diagnosis_before"]["failure_regime"] == strategy
    assert child["metrics_before"] == seeds[0]["metrics_after"] and child["metrics_after"]
    assert child["design_id"] == result["selected_design_id"] and child["feasible"]
    assert calls[4] not in calls[:4] and len({s["physics_sha256"] for s in result["candidates"]}) == 5
    assert child["grammar_actions"] != seeds[0]["grammar_actions"]
    assert all(c["engineering_release"] is False for c in result["candidates"])
    with pytest.raises(ValueError, match="handoff"):
        engine.facade.cad_manifest(result)


@pytest.mark.parametrize("budget,span,rails", [(6, 15, 2), (12, 38.43, 3), (24, 50, 4)])
def test_iterative_exhaustion_unique_rewrites_and_continuous_envelope(budget, span, rails):
    def reject(*args):
        row = _offline_row(*args)
        row.update(failures=["STRESS_OR_BUCKLING"], hard_gates_passed=False)
        return row
    _, result = _mock_search(reject, budget, span_m=span, rail_count=rails)
    steps = result["search_rounds"]
    assert result["search_used"] == len(steps) == budget
    assert result["selected_design_id"] is None and result["decision_status"] != "READY"
    assert result["search_budget"] == budget and result["engineering_release"] is False
    assert len({canonical_json(r["recipe"]) for r in steps}) == budget
    assert all("skill_query" in s and not s["feasible"] for s in steps)
    assert steps[4]["diagnosis"]["failure_regime"] == "topological_switch_required"
    assert result["dual_assembly_paths"]["pure_sldasm"] is None


@pytest.mark.parametrize("bad", [0, 1, 6.0, 7, 48, True, "12"])
def test_iterative_search_rejects_non_contract_budgets(bad):
    from IntelligentDesignEngine.deep_span.m4_facade import IterativeDesignSearchEngine
    with pytest.raises(ValueError):
        IterativeDesignSearchEngine(search_budget=bad)
    with pytest.raises(ValueError):
        UniversalDesignRequest(span_m=37., rail_count=4, search_budget=bad)


@pytest.mark.parametrize("channel", [
    "seat_kn", "rail_kn", "k_nom", "k_105", "k_park", "clash_guard", "dfm",
    "signed_buckling", "evaluator_invoked", "states", "FRF_Y", "strength"])
def test_iterative_safe_pass_never_overrides_actual_evidence(channel):
    def invalid(*args):
        row = _offline_row(*args)
        cases = row["reaction_gate"]["cases"]
        if channel in ("seat_kn", "rail_kn"):
            cases[2]["seat_kn"][:2] = [-1., 13.] if channel == "seat_kn" else [2., 3.]
            cases[2]["rail_kn"][0] = sum(cases[2]["seat_kn"][:2])
        elif channel.startswith("k_"):
            next(r for r in cases if r["overturning_group"] == channel)["overturning_factor"] = .8
        elif channel == "evaluator_invoked":
            row["surrogate_screen"][channel] = False
        elif channel == "states":
            row["buckling"]["evaluated_states"] -= 1
        elif channel == "FRF_Y":
            row["metrics"]["broadband_y_acc_2pct"] = 6.1
        else:
            row["hard_gates"][channel] = False
        return row
    _, result = _mock_search(invalid, 6, span_m=16.41, rail_count=2)
    assert not result["selected_design_id"] and result["search_used"] == 6
    assert all(not c["hard_gates_passed"] and "promotion_gate" in c["failures"]
               for c in result["candidates"])


def test_iterative_prunes_are_charged_and_never_become_measurements():
    def prune(*args):
        row = _offline_row(*args)
        return dict(recipe=row["recipe"], physics_sha256=row["physics_sha256"],
                    surrogate_screen=dict(action="SAFE_PRUNE", evaluator_invoked=False),
                    predicted_metrics=dict(broadband_z_acc=8., broadband_y_acc=2., stress_mpa=115.,
                                           live_deflection_ratio=.78, lambda_cr=4.5), engineering_release=False)
    _, result = _mock_search(prune, 6)
    assert not result["selected_design_id"] and not result["candidates"] and not result["evolution_events"]
    assert result["search_used"] == len(result["search_rounds"]) == 6
    for r in result["search_rounds"]:
        assert not r["observation_admitted"] and r["metrics_after"] == {}
        assert r["diagnosis"]["source"] == "prediction" and "skill_query" in r
    assert result["search_rounds"][4]["operator_applied"] == "z_anti_sway"


def test_iterative_steering_must_synthesize_new_stock_and_grade():
    engine, initial = _mock_search(_offline_row, 12)
    before = canonical_json(initial)
    assert initial["search_used"] == 4
    present = sorted({c["zones"]["web_bracing"] for c in initial["candidates"]})
    result = engine.steer_design("保持登车接口不变，减重优先", design=initial,
                                 blacklisted_sections=present, material_zones={"root_truss": "Q460C"})
    revised = result["design"]
    assert before == canonical_json(initial) and verify_response_seal(revised)
    assert result["auto_redesigned_on_steer"] and revised["decision_status"] == "READY"
    assert revised["selected"]["material_zones"]["root_truss"] == "Q460C"
    assert revised["selected"]["zones"]["web_bracing"] not in present
    assert len(revised["candidates"]) > len(initial["candidates"])
    assert revised["search_rounds"][0]["diagnosis_before"]["failure_mode"] == "STEERING_CONSTRAINT"
    assert revised["steering_trigger"]["skill_query"]["circuit_breaker"]
    follow = engine.steer_design("保持登车接口锁定，重视安全性", design=revised)
    assert not follow["auto_redesigned_on_steer"]
    assert follow["design"]["selected"]["zones"]["web_bracing"] not in present
    assert follow["design"]["selected"]["material_zones"]["root_truss"] == "Q460C"



@pytest.mark.parametrize("text", ["锁定根部材料为 Q460C", "lock root truss material to Q460C"])
def test_iterative_material_lock_scoped_to_requested_zone(text):
    engine, design = _mock_search(_offline_row, 6)
    edited = engine.steer_design(text, design=design)
    assert edited["auto_redesigned_on_steer"]
    assert edited["facade_request_patch"]["material_zones"] == {"root_truss": "Q460C"}
    assert edited["design"]["selected"]["material_zones"] == {"root_truss": "Q460C"}


def test_iterative_weighted_infeasible_request_researches_without_relaxing_gates():
    engine, design = _mock_search(_offline_row)
    edited = engine.steer_design("减重至少 80%，轻量化优先", design=design, search_budget=6,
                                 weights=dict(mass_lightweight=80, safety_margin=20))
    result = edited["design"]
    assert edited["auto_redesigned_on_steer"] and result["search_used"] == 6
    assert result["selected_design_id"] is None and result["decision_status"] == "NEEDS_USER_DECISION"
    assert all(r["parent_design_id"] and not r["feasible"] for r in result["search_rounds"])
    assert result["weights"]["mass_lightweight"] > result["weights"]["safety_margin"]


def test_analyze_envelope_cli_file_formats_and_forgery(tmp_path, facade):
    from IntelligentDesignEngine.deep_span import l4_dxf
    csv = tmp_path / "survey.csv"
    csv.write_text("x_mm,y_mm,group\n" + "".join(f"{a},{b},deck\n" for a, b in _SURVEY)
                   + "".join(f"{a},{b},obstacle_1\n" for a, b in _OBSTACLE), encoding="utf-8-sig")
    dxf = tmp_path / "survey.dxf"
    dxf.write_text(l4_dxf.write_ascii_dxf(lwpolylines=[
        dict(layer="BRIDGE_SECTION", vertices=_SURVEY, closed=True),
        dict(layer="OBSTACLE", vertices=_OBSTACLE, closed=True)]), encoding="ascii")
    options = dict(span_m=31.6, rail_count=3)
    first = _cli("analyze-envelope", dict(path=str(csv), **options))
    env = first["envelope"]
    assert l4_dxf.verify_l4_envelope_sha256(env) and first["schema"] == "M4-SECTION-1"
    assert env["polyline"] == _SURVEY and env["obstacles"] == [_OBSTACLE]
    second = facade.analyze_envelope(path=dxf, **options)
    assert second["envelope"]["rail_seats_mm"] == env["rail_seats_mm"]
    file = tmp_path / "contract.json"
    file.write_text(json.dumps(env), encoding="utf8")
    assert facade.analyze_envelope(path=file)["envelope"] == env
    file.write_text(json.dumps(dict(env, span_m=37)), encoding="utf8")
    with pytest.raises(ValueError, match="seal"):
        facade.analyze_envelope(path=file)
    file.write_text(json.dumps(_SURVEY), encoding="utf8")
    assert facade.analyze_envelope(file_path=file, **options)["envelope"]["polyline"] == _SURVEY
    file.write_text('{"polyline":[],"polyline":[]}', encoding="utf8")
    with pytest.raises(ValueError, match="duplicate"):
        facade.analyze_envelope(file_path=file, **options)
    with pytest.raises(ValueError):
        facade.analyze_envelope(path=dxf, file_path=file, **options)


def _check_durable_experience(journal, design):
    from IntelligentDesignEngine.deep_span.m4_facade.model_cache import append_observation, read_observations
    from IntelligentDesignEngine.deep_span.m4_facade.screening import OnlineEvaluator
    snapshot = journal.read_bytes()
    restored = OnlineEvaluator(persistent_store_path=journal)
    previous = read_observations(journal, restored.digest)
    assert len(previous) == restored.restored > 0
    assert restored.model.surrogate.bank_size == 156 + len(previous)
    assert restored.model.surrogate.calibration_multipliers == design["surrogate_screen"]["calibration_multipliers"]
    append_observation(journal, restored.digest, previous[0])
    assert journal.read_bytes() == snapshot
    replay = OnlineEvaluator(design["candidates"], design["screening_history"], persistent_store_path=journal)
    assert replay.restored == 0 and replay.model.surrogate.bank_size == restored.model.surrogate.bank_size
    with pytest.raises(ValueError, match="different DOE"):
        read_observations(journal, "0"*64)
    # Blind runs may point to a journal that is even unreadable to normal sessions.
    bad = journal.with_name("unreadable.json")
    bad.write_bytes(b"{}")
    isolated = OnlineEvaluator(persistent_store_path=bad, blind_isolation=True)
    assert isolated.model.surrogate.bank_size == 156 and isolated.model.cache_status == "ISOLATED_FOLD"
    assert not isolated.restored and isolated.store is None and bad.read_bytes() == b"{}"
    assert journal.read_bytes() == snapshot
    with pytest.raises(ValueError, match="schema"):
        OnlineEvaluator(persistent_store_path=bad)


def _check_sealed_s02_and_handoffs(facade, design, folder, monkeypatch):
    from IntelligentDesignEngine.deep_span.m4_facade import cli, live
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import canonical_sha256
    from IntelligentDesignEngine.deep_span.m4_facade.model_cache import exclusive
    from IntelligentDesignEngine.deep_span.m4_submodel.shell181_compiler import lint_apdl_script
    before = canonical_sha256(design)
    steer = facade.execute("steer-design", dict(design=design, instruction="右端塔下方新增电缆槽 180 mm 余量 60 mm",
                                                blind_isolation=True))
    assert steer["decision_status"] == "READY" and not steer["auto_redesigned_on_steer"]
    ready = steer["design"]
    assert ready["request"]["blind_isolation"] and verify_response_seal(ready)
    assert ready["geometry_sha256"] == design["geometry_sha256"] and canonical_sha256(design) == before
    selected = ready["selected"]
    check, = selected["obstacle_checks"]
    assert check["available_mm"] == selected["obstacle_clearances_mm"]["right_tower_under"] > 240.
    assert check["residual_mm"] == pytest.approx(check["available_mm"]-240.)
    assert check["passed"] is True and selected["hard_gates"]["temporary_obstacles"] is True
    assert selected["obstacle_geometry"]["nearest_part_ids"]["right_tower_under"]
    assert selected["walkway_to_soffit_mm"] == 2180.
    assert selected["obstacle_geometry"]["assumed_regions"] is True
    assert not steer["has_unrecognized_clauses"]
    lock = folder / "native.lock"
    monkeypatch.setattr(live, "LIVE_LOCK", lock)
    calls = []

    def guard(*args, **kwargs):
        pytest.fail("native execution is forbidden in the regression suite")

    def runner(job):
        assert lock.is_file() and job["physics_sha256"] == ready["physics_sha256"]
        assert job["engineering_release"] is False
        calls.append(job["command"])
        receipt = dict(physics_sha256=job["physics_sha256"], engineering_release=False)
        if job["command"] == "build-sw-dual":
            assert job["package_sha256"] and job["manifest_sha256"] and job["reference_sha256"]
            assert job["dual_assembly_paths"]["planned_only"]
            return dict(receipt, dual_assembly_paths=job["dual_assembly_paths"])
        assert job["element"] == "SHELL181" and job["jobs"]
        for entry in job["jobs"]:
            assert "SHELL181" in entry["apdl"] and len(set(entry["load_cases"])) == 2
            assert lint_apdl_script(entry["apdl"], jobname=entry["jobname"], require_cycle=True).passed
            assert Path(entry["folder"]).parent.parent == Path(r"E:\ANSYS_APDL_Workspace\runs")
        return dict(receipt, reports=[dict(joint_id=j["joint_id"]) for j in job["jobs"]])

    injected = UnifiedChiefFacade(cad_runner=runner, solver_runner=runner)
    monkeypatch.setattr(live, "_build_native", guard)
    monkeypatch.setattr(live, "_solve_native", guard)
    monkeypatch.setattr(cli, "UnifiedChiefFacade", lambda: injected)
    for command, field in (("build-sw-dual", "confirm_live_cad"), ("run-submodel", "confirm_live_solver")):
        payload = dict(design=ready, output_dir=str(folder/"native"), **{field: True})
        with exclusive(lock), pytest.raises(RuntimeError, match="busy"):
            injected.execute(command, payload)
        with pytest.raises(ValueError, match="seal"):
            injected.execute(command, dict(payload, design=dict(ready, response_sha256="0"*64)))
        request = folder / f"{command}_request.json"
        request.write_text(json.dumps(payload), encoding="utf8")
        result = cli._dispatch(cli.build_parser().parse_args([command, "--request-json", str(request)]))
        assert result.pop("status") == "PASS" and result["execution_mode"] == "injected_offline"
        assert not lock.exists() and not result["engineering_release"]
        assert result["provenance"] == ready["provenance"]
        assert result == json.loads(Path(result["receipt_path"]).read_bytes())
        assert result.pop("receipt_sha256") == canonical_sha256(result)
        if command == "build-sw-dual":
            targets = result["dual_assembly_paths"]
            assert targets["pure_sldasm"].endswith(".SLDASM")
            assert targets["bridge_scene_sldasm"].endswith("_BridgeScene.SLDASM")
            assert targets["planned_only"] and targets["bom_excluded_ref"] and not result["native_readback_verified"]
        else:
            assert not result["analysis_run"] and result["element"] == "SHELL181" and result["reports"]
            assert result["coverage_complete"] is (not result["excluded_joints"])
            assert all(r["reason"] for r in result["excluded_joints"])
        with pytest.raises(FileExistsError):
            injected.execute(command, payload)
    assert calls == ["build-sw-dual", "run-submodel"] and not lock.exists()


@pytest.mark.parametrize("command,field", [("build-sw-dual", "confirm_live_cad"), ("run-submodel", "confirm_live_solver")])
def test_controlled_handoffs_reject_missing_false_or_forged_confirmation(tmp_path, command, field):
    def forbidden(*_):
        pytest.fail("no external worker")
    client = UnifiedChiefFacade(cad_runner=forbidden, solver_runner=forbidden)
    payload = dict(design={}, output_dir=str(tmp_path/"refused"))
    for value in (None, False, 1, "true", []):
        with pytest.raises(PermissionError, match=field):
            client.execute(command, dict(payload, **{field:value}))
    reply = _cli(command, payload, 2)
    assert reply["error_type"] == "PermissionError" and field in reply["error"]
    with pytest.raises(ValueError, match="callbacks"):
        client.execute(command, dict(payload, runner="do not invoke"))
    assert not (tmp_path/"refused").exists()


def test_soffit_survey_reaches_floor_mesh_signature_and_actual_retreat(facade):
    from IntelligentDesignEngine.deep_span.m4_facade.compilation import compile_scheme, geometry_sha, _survey
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import UniversalDesignRequest
    from IntelligentDesignEngine.deep_span.m4_facade.envelopes import build_contract
    from IntelligentDesignEngine.deep_span.m4_facade.obstacles import zone_clearances, check_obstacles
    from IntelligentDesignEngine.deep_span.m4_facade.rewrites import seeds
    keys, floors, nodes = [], [], []
    for height in (2250, 2350):
        req = UniversalDesignRequest(32., 3, soffit_clearance_mm=height)
        env = build_contract(req)
        assert env["access"][1] == 1800.
        assert _survey(env)[0].walkway_to_soffit_mm == height
        assert _survey({k:v for k,v in env.items() if k != "soffit_clearance_mm"}, req)[0].walkway_to_soffit_mm == height
        recipe = next(seeds(req, env))
        spec, data, _, _ = compile_scheme(facade, req, env, recipe)
        assert spec.access.body[1] == 1800. and spec.rails.positions == tuple(env["rail_seats_mm"])
        keys.append((geometry_sha(env, data), data[-1]))
        floors.append(next(p[1] for p in data[0]["paths"] if not p[4]))
        nodes.append(sorted(round(float(p[1]), 3) for p in data[3]["nodes"]))
    assert floors == [-2250., -2350.] and nodes[0] != nodes[1]
    assert keys[0][0] != keys[1][0] and keys[0][1] != keys[1][1]
    for value in (True, 0, -1, 1799, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="soffit_clearance_mm"):
            UniversalDesignRequest(32., 3, soffit_clearance_mm=value)
    with pytest.raises(ValueError, match="conflict"):
        build_contract(UniversalDesignRequest(32., 3, envelope=env, soffit_clearance_mm=2300.))

    req = UniversalDesignRequest(32., 3)
    env = build_contract(req)
    recipe = next(seeds(req, env))
    contract = facade.steering("右端塔下方新增电缆槽 450 mm 余量 60 mm")["steering_contract"]
    checks = []
    for trial in (recipe, dict(recipe, depth_mm=1700, elbow_pitch_mm=270)):
        _, data, *_ = compile_scheme(facade, req, env, trial)
        row = _offline_row(facade, req, env, trial)
        row.update(zone_clearances(data[0], data[1]["parts"]))
        assert set(row["obstacle_clearances_mm"]) >= {"left_ramp","right_ramp","midspan_under","left_tower_under"}
        checked = check_obstacles(row, contract)
        assert checked["hard_gates_passed"] == checked["obstacle_checks"][0]["passed"]
        checks.append(checked["obstacle_checks"][0])
    assert checks[0]["available_mm"] < 510 < checks[1]["available_mm"]
    assert checks[0]["residual_mm"] < 0 < checks[1]["residual_mm"]
    assert all(r["nearest_part_id"].startswith("P") and r["nearest_part_kind"] for r in checks)


def test_temporary_obstacles_drive_diagnosis_rewrite_and_fail_closed_when_missing():
    from IntelligentDesignEngine.deep_span.m4_facade.obstacles import segment_clearance, check_obstacles
    hull = [(0., 0.), (6., 0.), (6., 4.), (0., 4.)]
    assert segment_clearance((-1, 2), (7, 2), hull) == 0.
    assert segment_clearance((2, 1), (3, 3), hull[::-1]) == 0.
    assert segment_clearance((9, 8), (10, 9), hull) == pytest.approx(5.)

    def evaluate(*args):
        row = _offline_row(*args)
        # Isolate the search policy. The independent mesh test checks real XY distances.
        retreated = args[-1].get("elbow_pitch_mm") == 270 and args[-1]["depth_mm"] == 1700
        return dict(row, obstacle_clearances_mm={"right_tower_under": 516. if retreated else 507.})
    order = "右端塔下方新增电缆槽 450 mm 余量 60 mm"
    engine, initial = _mock_search(evaluate, 6)
    answer = engine.steer_design(order, design=initial)
    assert answer["auto_redesigned_on_steer"] and answer["decision_status"] == "READY"
    child = answer["search_rounds"][0]
    assert child["diagnosis_before"]["failure_mode"] == "CLASH"
    assert child["operator_applied"] == "avoid_temporary_obstacle"
    assert answer["design"]["selected"]["obstacle_checks"][0]["residual_mm"] == 6.
    assert all(not item["hard_gates_passed"] for item in answer["design"]["candidates"][:4])
    assert all(item["hard_gates_passed"] for item in initial["candidates"])
    assert check_obstacles(answer["design"]["candidates"][0], {})["hard_gates_passed"]
    _, missing = _mock_search(_offline_row, 6, steering_text=order)
    assert missing["selected_design_id"] is None
    assert all(not c["obstacle_checks"][0]["passed"] for c in missing["candidates"])
    assert "缺少二维净距证据" in missing["reason"]

    def fixed_shoe(*args):
        return dict(_offline_row(*args), obstacle_clearances_mm={"right_tower_under": 60.},
                    obstacle_geometry={"nearest_part_ids": {"right_tower_under": "P01861"},
                                       "nearest_part_kinds": {"right_tower_under": "shoe end cap"}})

    _, blocked = _mock_search(fixed_shoe, 6, steering_text="右端塔下新增电缆槽 180 mm 余量 60 mm")
    assert blocked["selected_design_id"] is None
    assert "尚缺 180.00 mm" in blocked["reason"] and "P01861 shoe end cap" in blocked["reason"]
    _, unknown = _mock_search(fixed_shoe, 6, steering_text="新增电缆槽 180 mm 余量 60 mm")
    assert unknown["decision_status"] == "NEEDS_USER_DECISION"
    assert unknown["search_used"] == 0 and "缺少位置" in unknown["reason"]


def test_repeated_weld_conflict_at_shortest_pitch_triggers_actual_diagonal_bay_edit():
    def evaluate(*args):
        row = _offline_row(*args)
        recipe = row["recipe"]
        if not (recipe.get("elbow_pitch_mm") == 240 and recipe["depth_mm"] == 1800
                and "outer_100_5" in recipe["actions"]):
            row["dfm_audit"].update(passed=False, min_weld_angle_deg=29.81,
                                    governing_weld_joint=dict(kind_i="outer chord", kind_j="gravity diagonal"))
            row.update(failures=["dfm_logistics"], hard_gates_passed=False)
        return row

    _, design = _mock_search(evaluate, 12, span_m=28., rail_count=2)
    assert design["decision_status"] == "READY" and design["selected"]["interface_lock"]
    assert design["search_rounds"][-1]["operator_applied"] == "outer_diagonal_dfm"


def test_llm_proposer_single_model_repair_rounds_and_independent_physics():
    from IntelligentDesignEngine.deep_span.m4_facade import IterativeDesignSearchEngine
    requests, measured = [], []

    def transport(request):
        assert request["model"] == "gpt-6.1-sol"
        spec = request["response_format"]["json_schema"]
        assert spec["strict"] and spec["schema"]["additionalProperties"] is False
        allowed = spec["schema"]["properties"]["actions"]["items"]["enum"]
        assert "portal_stays_none" not in allowed and "root_160" in allowed
        assert "extend_450" not in allowed and "grade_Q355B" not in allowed
        details = json.loads(request["messages"][-1]["content"])
        requests.append(details)
        if not details["attempts"]:
            return {"diagnosis": details["diagnosis"], "actions": ["invent_rail_5", "portal_stays_none"]}
        if len(details["attempts"]) == 1:
            return '{"diagnosis":"WRONG","actions":["root_160"],"engineering_release":true}'
        actions = ["root_200"] if "root_160" in details["current"] else ["root_160", "depth_1700"]
        return {"model": "gpt-6.1-sol", "choices": [{"message": {
            "content": json.dumps({"diagnosis": details["diagnosis"], "actions": actions})}}]}

    def evaluate(*args):
        row = _offline_row(*args)
        recipe = row["recipe"]
        measured.append(recipe)
        if "root_200" not in recipe["actions"]:
            if "root_160" in recipe["actions"]:
                # A candidate marked safe with impossible stress must still be blocked.
                row["metrics"]["max_stress_mpa"] = 300.
            else:
                row.update(hard_gates_passed=False, failures=["STRESS_OR_BUCKLING"])
        return row

    client = UnifiedChiefFacade(llm_proposer=transport)
    engine = IterativeDesignSearchEngine(client, evaluator=evaluate, search_budget=12)
    result = engine.search(span_m=26.41, rail_count=3, evolution_events=[], portal_stays="spatial_xz")
    assert result["decision_status"] == "READY" and verify_response_seal(result)
    assert max(step["round"] for step in result["search_rounds"]) >= 2
    assert len(measured) == result["search_used"] and len(requests) >= 6
    assert all(r["portal_stays"] == "spatial_xz" for r in measured)
    assert "root_200" in result["selected"]["recipe"]["actions"]
    assert any("promotion_gate" in c["failures"] for c in result["candidates"])
    assert all("invent_rail_5" not in str(r) for r in measured)
    attempts = result["search_rounds"][0]["proposal_attempts"]
    assert [r["accepted"] for r in attempts] == [False, False, True]
    assert any(s["operator_applied"] == "llm_topology_rewrite" for s in result["search_rounds"])


def test_proposal_transport_error_and_schema_exhaustion_use_deterministic_rewrites():
    from IntelligentDesignEngine.deep_span.m4_facade import IterativeDesignSearchEngine
    count = []
    def transport(_):
        count.append(1)
        if len(count) % 3 == 1:
            raise RuntimeError("PRIVATE_TRANSPORT_DIAGNOSTIC")
        return dict(diagnosis="CLASH", actions=["root_120", "root_140"])

    def run(hook):
        recipes = []
        def evaluate(*args):
            recipes.append(args[-1])
            row = _offline_row(*args)
            if len(recipes) <= 4:
                row.update(hard_gates_passed=False, failures=["CLASH"])
            return row
        engine = IterativeDesignSearchEngine(evaluator=evaluate, llm_proposer=hook, search_budget=6)
        return engine.search(span_m=26.41, rail_count=3, evolution_events=[])
    normal, failed = run(None), run(transport)
    assert normal["selected_design_id"] == failed["selected_design_id"]
    assert len(count) >= 3 and len(count) % 3 == 0
    assert "PRIVATE_TRANSPORT_DIAGNOSTIC" not in str(failed)
    assert not any(a["accepted"] for step in failed["search_rounds"] for a in step.get("proposal_attempts", []))


def test_cli_unrecognized_orders_block_before_search_and_unsupported_grade_is_preserved():
    blocked = _cli("design-universal", dict(span_m=32., rail_count=3, evolution_events=[],
                                          steering_text="疲劳寿命至少 100 万次，挠度不超过 3 mm"), 1)
    assert blocked["decision_status"] == "UNRECOGNIZED_CLAUSES"
    assert blocked["search_used"] == 0 and blocked["selected_design_id"] is None
    assert blocked["unrecognized_clauses"] == ["疲劳寿命至少 100 万次", "挠度不超过 3 mm"]
    assert blocked["has_unrecognized_clauses"] and blocked["reason"] == blocked["warning_zh"]
    assert verify_response_seal(blocked)
    instruction = "锁定根部材料 Q999B"
    out = _cli("steering", dict(steering_text=instruction, baseline_design={"material_zones":{"root_truss":"Q355B"}}), 1)
    assert out["unrecognized_clauses"] == [instruction] and out["steering_contract"]["blacklist_entries"] == []
    assert out["decision_status"] == "UNRECOGNIZED_CLAUSES" and out["steering_diff_card"]["selected_design_id"] is None


def test_hard_parser_hook_cannot_authorize_missing_fatigue_measurement():
    from IntelligentDesignEngine.deep_span.m4_facade import IterativeDesignSearchEngine
    calls = []
    def parse(text):
        calls.append(text)
        return dict(metric="fatigue_life_cycles", threshold=2000000, operator=">=", unit="cycles")

    engine = IterativeDesignSearchEngine(UnifiedChiefFacade(llm_parser=parse), evaluator=_offline_row, search_budget=6)
    result = engine.search(span_m=26.41, rail_count=3, steering_text="疲劳寿命 200 万次", evolution_events=[])
    assert calls == ["疲劳寿命 200 万次"] and not result["has_unrecognized_clauses"]
    assert not result["selected_design_id"] and result["decision_status"] == "NEEDS_USER_DECISION"
    assert "missing_metric:fatigue_life_cycles" in str(result["steering_diff_card"])


def test_uq_explicit_opt_out_reason_and_strict_boolean():
    from IntelligentDesignEngine.deep_span.m4_facade.corners import load_corners
    row = load_corners(None, None, None, enabled=False)
    assert row["all_corners_passed"] is None and not row["failed_checks"]
    assert row["status"] == "NOT_RUN" and not row["run_uq"] and not row["sample_count"]
    assert "run_uq=true" in row["reason"]
    with pytest.raises(ValueError, match="run_uq"):
        load_corners(None, None, None, enabled="false")


def _calibrated_channels(screen):
    channels = dict(screen["calibration_multipliers"])
    for key in screen["unobserved_channels"]:
        assert channels.pop(key) == 1.
    assert set(channels) == {"stress_mpa", "lambda_cr", "live_deflection_ratio",
                             "broadband_y_acc", "broadband_z_acc"}
    assert min(channels.values()) > 1.
    return channels


def test_calibrated_cache_doe_invalidation_and_no_lbfgs(tmp_path, monkeypatch):
    from IntelligentDesignEngine.deep_span.m4_facade import screening
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import canonical_sha256
    from IntelligentDesignEngine.deep_span.l4_surrogate.modal_pigp import ARDMatern52GP, ModalSpacePIGP

    original = ARDMatern52GP.fit
    fits = []

    def fit(self, *args, **kwargs):
        assert kwargs.get("optimize_hyperparams") is False
        fits.append(1)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ARDMatern52GP, "fit", fit)
    for name in ("save_cache", "load_cache"):
        monkeypatch.delattr(ModalSpacePIGP, name, raising=False)
    path = tmp_path / "modal.json"
    cold = screening.OnlineEvaluator(cache_path=path)
    assert cold.model.cache_status == "SEALED_FOLD" and len(fits) == 93
    seed = cold.model.surrogate
    scales = seed.calibration_multipliers
    calibrated_channels = _calibrated_channels(
        dict(calibration_multipliers=scales, unobserved_channels=getattr(seed, "unobserved_channels", ())))
    calibrated = seed.predict(cold.probes[0])
    seed.set_calibration_multipliers(dict.fromkeys(scales, 1.))
    raw = seed.predict(cold.probes[0])
    assert raw.mean == calibrated.mean
    assert any(calibrated.std[k] > raw.std[k] for k in calibrated_channels)

    screening._seed.cache_clear()
    warm = screening.OnlineEvaluator(cache_path=path)
    assert warm.model.cache_status == "ARD_HIT" and warm.model.surrogate.bank_size == 156
    assert warm.model.surrogate.predict(warm.probes[0]).std == calibrated.std
    data = json.loads(path.read_bytes())
    assert data["doe_sha256"] == cold.digest and data["multipliers"] == calibrated_channels
    data.pop("payload_sha256")
    data["doe_sha256"] = "0" * 64
    data["payload_sha256"] = canonical_sha256(data)
    path.write_text(json.dumps(data), encoding="utf8")
    refreshed = screening.OnlineEvaluator(cache_path=path)
    assert refreshed.model.cache_status == "SEALED_FOLD"
    assert json.loads(path.read_bytes())["doe_sha256"] == cold.digest
    assert refreshed.model.surrogate.calibration_multipliers == scales


def test_modal_native_cache_injection_validates_metadata_and_preserves_unowned_files(tmp_path, monkeypatch):
    from copy import deepcopy
    from IntelligentDesignEngine.deep_span.m4_facade import screening
    from IntelligentDesignEngine.deep_span.l4_surrogate.modal_pigp import ModalSpacePIGP

    calls, saved = [], {}
    training_digest, payload_digest = "a" * 64, "b" * 64

    def save_cache(self, path, *, doe_sha256):
        calls.append(("save", doe_sha256))
        saved["model"] = deepcopy(self)
        path.write_text(json.dumps({"doe": doe_sha256}))
        return payload_digest

    def load_cache(cls, *, cache_path, expected_doe_sha256, expected_bank_sha256, expected_payload_sha256):
        calls.append(("load", expected_doe_sha256))
        assert expected_bank_sha256 == training_digest != expected_doe_sha256
        assert expected_payload_sha256 == payload_digest
        assert json.loads(cache_path.read_bytes())["doe"] == expected_doe_sha256
        return deepcopy(saved["model"])

    monkeypatch.setattr(ModalSpacePIGP, "training_hash", staticmethod(lambda train: training_digest), raising=False)
    monkeypatch.setattr(ModalSpacePIGP, "training_bank_sha256", property(lambda self: training_digest), raising=False)
    monkeypatch.setattr(ModalSpacePIGP, "save_cache", save_cache, raising=False)
    monkeypatch.setattr(ModalSpacePIGP, "load_cache", classmethod(load_cache), raising=False)
    path = tmp_path / "bank.json"
    original = screening.OnlineEvaluator(cache_path=path)
    manifest = json.loads(path.read_bytes())
    assert manifest["training_bank_sha256"] == training_digest
    assert manifest["native_payload_sha256"] == payload_digest
    screening._seed.cache_clear()
    restored = screening.OnlineEvaluator(cache_path=path)
    assert restored.model.cache_status == "NATIVE_HIT"
    assert calls == [("save", original.digest), ("load", original.digest)]
    assert restored.model.surrogate.predict(restored.probes[0]).std == original.model.surrogate.predict(original.probes[0]).std
    unrelated = path.with_suffix(".model.json")
    unrelated.write_bytes(b"unrelated file")
    fallback = screening.OnlineEvaluator(cache_path=path)
    assert fallback.model.cache_status == "ARD_HIT" and len(calls) == 2
    assert unrelated.read_bytes() == b"unrelated file"
    assert not list(tmp_path.glob("*.lock"))


def test_cli_embedded_command_file_preserves_interlocks_and_ambiguous_input_fails(tmp_path):
    from IntelligentDesignEngine.deep_span.m4_facade import cli
    file = tmp_path/"desktop.json"
    file.write_text(json.dumps({"command":"run-submodel", "design":{}, "output_dir":str(tmp_path/"blocked")}),
                    encoding="utf-8-sig")
    parser = cli.build_parser()
    with pytest.raises(PermissionError, match="confirm_live_solver"):
        cli._dispatch(parser.parse_args(["--request-json", str(file)]))
    assert not (tmp_path/"blocked").exists()
    file.write_text(json.dumps({"command":"steer-design", "instruction":"疲劳寿命不少于200万次"}),
                    encoding="utf8")
    result = cli._dispatch(parser.parse_args(["--request-json", str(file)]))
    assert result["status"] == "FAIL" and result["decision_status"] == "UNRECOGNIZED_CLAUSES"
    with pytest.raises(ValueError, match="duplicate"):
        cli._dispatch(parser.parse_args(["--steering-text", "减重优先", "--request-json", str(file)]))
    with pytest.raises(ValueError, match="inconsistent"):
        cli._dispatch(parser.parse_args(["parse-pdf", "--request-json", str(file)]))
    file.write_text('{"command":"run-submodel","confirm_live_solver":false,"confirm_live_solver":true}', encoding="utf8")
    with pytest.raises(ValueError, match="duplicate JSON"):
        cli._dispatch(parser.parse_args(["--request-json", str(file)]))


def test_keep_existing_material_recognizes_only_supplied_baseline_grades(facade):
    current = dict(design_id="BASE", zones={"root_truss": "RHS_140x80x6"},
                   material_zones={"root_truss": "Q355B", "outer_truss": "Q460C"})
    checked = facade.steering("固定根部材料，疲劳寿命至少200万次", baseline_design=current)
    c = checked["steering_contract"]
    assert c["decision_status"] == "READY" and c["unrecognized_clauses"] == ["疲劳寿命至少200万次"]
    entry, = c["blacklist_entries"]
    assert entry["affected_zones"] == ["root_truss"] and entry["preferred_substitutes"] == ["Q355B"]
    assert "root_truss" not in c["zone_lock_mask"]["locked_zones"]
    unknown = facade.steering("保持材料")
    assert unknown["decision_status"] == "UNRECOGNIZED_CLAUSES" and not unknown["steering_contract"]["blacklist_entries"]


@pytest.mark.parametrize("stem, roots, instances, contacts", [
    ("sample_box_girder_32m", 8, 2451, 24),
    ("sample_five_rib_t_beam_28m", 9, 2288, 16),
])
def test_sealed_survey_dual_inventory_offline(stem, roots, instances, contacts, monkeypatch):
    """Rebuild both CAD inventories in memory. No native driver or writes to the CAD workspace."""
    from zipfile import ZipFile
    from IntelligentDesignEngine.deep_span.m4_cad_sw import builder, hierarchy
    from IntelligentDesignEngine.deep_span.m4_cad_sw.schema import canonical_json as sw_json
    from IntelligentDesignEngine.deep_span.m4_facade import live
    from IntelligentDesignEngine.deep_span.m4_facade.compilation import compile_scheme, geometry_sha
    from IntelligentDesignEngine.deep_span.m4_facade.native_package import SurveyBundle
    from IntelligentDesignEngine.deep_span.m4_facade.universal import reconstruct

    directory = DOCS_DIR / "l4_wave2" / "sample_sections"
    with ZipFile(directory / (stem + "_delivery.zip")) as archive:
        design = json.loads(archive.read("design.json"))
    facade = UnifiedChiefFacade()
    spec, data = reconstruct(facade, design)
    env = design["envelope"]
    assert data[1]["guard_revision"] == "V4.0"
    assert geometry_sha(env, data) == design["geometry_sha256"] and data[-1] == design["physics_sha256"]
    model, ref, package, paths = live._dual_inputs(facade, design, spec, data, "m4_aa90112233445566")
    cad = design["selected"]["cad_summary"]
    assert model.preflight_summary["source_details"]["source_manifest_sha256"] == cad["manifest_sha256"]
    assert model.cut_list_sha256 == cad["cut_list_sha256"] and model.expected_mass_kg == cad["mass_kg"]
    # The same recipe in a new build must not inherit the archive's guard cut or load identity.
    req = UniversalDesignRequest.from_dict(dict(design["request"], envelope=env))
    _, current, _, _ = compile_scheme(facade, req, env, design["selected"]["recipe"])
    assert current[1]["guard_revision"] == "V4.1"
    assert geometry_sha(env, current) != design["geometry_sha256"] and current[-1] != data[-1]
    tree = package["tree"]
    assert hierarchy.verify_tree(model, tree) == len(model.instances) == instances
    assert len(tree[-1]["children"]) == roots
    if roots == 8:
        assert tree[-1]["anchor"] == "SubAsm_01_MainSpan"
        assert tree[-2]["children"] == [hierarchy.SPANS + str(i) for i in range(1, 5)]
        # The adapter is local to the facade. The stock R1 limit stays in force.
        with pytest.raises(ValueError, match="Invalid root inventory"):
            hierarchy.tree_for(model)
    else:
        assert package == hierarchy.build_package(model, ref)
    folder = Path(model.step_export_file).parent
    memory = {"manifest.json": sw_json(model), "reference.json": sw_json(ref),
              "package.json": sw_json(package)}
    with monkeypatch.context() as patches:
        patches.setattr(Path, "read_text", lambda p, *args, **kw: memory[p.name])
        bundle = SurveyBundle(folder)
        assert str(bundle.paths[bundle.scene]) == paths["bridge_scene_sldasm"]
        assert str(bundle.paths[model.design_id]) == paths["pure_sldasm"]
        assert len(builder.rail_contacts({
            key: dict(kind=item.kind, box_mm=item.world_bounds_mm)
            for key, item in bundle.instances.items()})) == contacts
        tree[-1]["children"].pop()
        memory["package.json"] = sw_json(package)
        with pytest.raises(ValueError, match="package structure or signatures changed"):
            SurveyBundle(folder)


def test_s02_five_steering_turns_keep_each_measurement_id_and_provenance(facade):
    from zipfile import ZipFile
    from IntelligentDesignEngine.deep_span.m4_facade.universal import check_design
    with ZipFile(DOCS_DIR / "l4_wave2/sample_sections/sample_box_girder_32m_delivery.zip") as archive:
        d = json.loads(archive.read("design.json"))
    right = "右端塔下方新增电缆槽 180 mm 余量 60 mm"
    left = "左端塔下方新增电缆槽 100 mm 余量 20 mm"
    for index, order in enumerate(("安全优先", right, left, right, "抗振优先")):
        result = facade.execute("steer-design", dict(design=d, instruction=order, blind_isolation=True))
        d = json.loads(canonical_json(result["design"]))
        check_design(d)
        assert d["request"]["blind_isolation"] is True
        expected = [("OBS-01", "right_tower_under", 240.), ("OBS-02", "left_tower_under", 120.)]
        checks = d["selected"]["obstacle_checks"]
        assert [(o["obstacle_id"], o["zone"], o["required_mm"]) for o in checks] == expected[:1 if index < 2 else 2]
        assert all(o["passed"] for o in checks)
        assert not d["auto_redesigned_on_steer"] and d["engineering_release"] is False


def _norm_cli(*flags, payload=b"", rc=0):
    import hashlib
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", _L4, "adjudicate-norms", *flags],
                          cwd=REPO_ROOT, input=payload, capture_output=True, timeout=180)
    assert proc.returncode == rc, (proc.stdout[:400], proc.stderr[-300:])
    assert not proc.stderr, proc.stderr[-300:]
    body = proc.stdout.decode("utf-8")
    assert len(body.splitlines()) == 1 and not body.startswith("\ufeff") and not find_vendor_markers(body)
    result = json.loads(body)
    assert result["engineering_release"] is False
    if rc == 0:
        assert result["schema"] == "V4-NORM-CONTRACT-1" and len(result["standard_packs"]) == 18
        assert result["provenance_tiers"] == {"VERIFIED_FROM_LOCAL_PDF": 9, "VERIFIED_PUBLIC_CATALOG": 9}
        sealed = {k: value for k, value in result.items() if k != "contract_sha256"}
        encoded = json.dumps(sealed, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        assert result["contract_sha256"] == hashlib.sha256(encoded).hexdigest()
    else:
        assert result["status"] == "ERROR"
    return result, proc.stdout


def test_v4_cli_utf8_flags_stdin_and_request_file_are_byte_identical(tmp_path):
    query = "护栏高度 防脱轨 1.5倍静载 10.9S高强螺栓"
    request = dict(span_m=31.6, rail_count=3, headroom_mm=2180., work_wind_m_s=15., park_wind_m_s=34.,
                   corrosion_env="coastal", owner_overrides={"guard_height_mm": 1300.}, query=query,
                   engineering_release=False)
    encoded = json.dumps(request, ensure_ascii=False).encode("utf-8-sig")
    path = tmp_path / "规范请求.json"
    path.write_bytes(encoded)
    c, raw = _norm_cli("--stdin", payload=encoded)
    assert _norm_cli("--request-json", str(path), "--pretty")[1] == raw
    assert _norm_cli("--span-m", "31.6", "--rail-count", "3", "--headroom-mm", "2180",
                     "--work-wind-m-s", "15", "--park-wind-m-s", "34", "--corrosion-env", "coastal",
                     "--owner-overrides", '{"guard_height_mm":1300.0}', "--query", query)[1] == raw
    assert "护栏".encode() in raw
    assert c["status"] == "PASS" and c["rag_hits"] and c["clause_traceability"] and not c["conflicts"]
    assert {p["layer"] for p in c["standard_packs"]} == {"baseline_v1_readonly", "v4_incremental"}
    assert {r["parameter"] for r in c["clause_traceability"]} >= {"headroom_max_mm", "guard_height_mm"}
    guard = c["governing_limits"]["guard_height_mm"]
    assert guard["governing_value"] == 1300 and guard["governing_tier"] == "owner_contract"
    assert guard["overridden_clauses"] and c["governing_limits"]["coating_dft_um"]["governing_value"] == 320


def test_v4_cli_pass_blocked_waiver_and_protected_governing_limits():
    normal, _ = _norm_cli("--stdin", payload=b"{}")
    assert normal["status"] == "PASS" and normal["governing_limits"]["headroom_max_mm"]["governing_value"] == 2200
    relaxed = {"headroom_max_mm": 2250, "guard_height_mm": 1100, "motor_ip_min": 64, "anti_derail_hooks": False}
    c, _ = _norm_cli("--owner-overrides", json.dumps(relaxed))
    assert c["status"] == "CONFLICT_BLOCKED" and set(relaxed) == {item["key"] for item in c["conflicts"]}
    for item in c["conflicts"]:
        assert item["code"] == "CONFLICT_ILLEGAL_RELAXATION"
        assert item["requested_tier"] == "owner_contract" and item["requested_value"] == relaxed[item["key"]]
        assert item["governing_value"] == normal["governing_limits"][item["key"]]["governing_value"]
        assert c["governing_limits"][item["key"]]["governing_value"] == item["governing_value"]
        assert item["standard_code"] and item["clause_ref"] and item["reason"]
    c, _ = _norm_cli("--request-json", '{"headroom_mm":2275,"allow_historical_waiver":true}')
    assert c["status"] == "WAIVER_REQUIRED" and not c["conflicts"] and c["waivers"]
    assert c["governing_limits"]["headroom_max_mm"]["governing_value"] == 2200


@pytest.mark.parametrize("request_bytes", [
    b'{"engineering_release":true}', b'{"owner_overrides":{"engineering_release":true}}',
    b'{"span_m":true}', b'{"span_m":NaN}', b'{"rail_count":2,"rail_count":3}',
    b'{"owner_overrides":{"guard_height_mm":1200,"guard_height_mm":900}}',
])
def test_v4_cli_rejects_release_duplicate_and_non_numeric_input(request_bytes):
    assert _norm_cli("--stdin", payload=request_bytes, rc=2)[0]["error"]


def test_v4_norm_provider_is_preferred_and_internal_failures_are_never_masked(monkeypatch):
    from types import SimpleNamespace
    from IntelligentDesignEngine.deep_span.l4_delivery import norm_bridge as bridge

    monkeypatch.setitem(sys.modules, bridge.PROVIDER, None)
    ref = bridge.adjudicate_normative_contract(span_m=31.6)
    ref["request"]["owner_overrides"]["guard_height_mm"] = 1000
    new = bridge.adjudicate_normative_contract(span_m=31.6)
    assert new["request"]["owner_overrides"] == {}
    calls = []

    def real(request):
        calls.append(request)
        return SimpleNamespace(to_dict=lambda: new)
    monkeypatch.setitem(sys.modules, bridge.PROVIDER, SimpleNamespace(adjudicate_normative_contract=real))
    assert UnifiedChiefFacade().execute("adjudicate-norms", {"span_m": 31.6}) == new
    assert calls == [{"span_m": 31.6}]

    def bad_request(request):
        raise ImportError("provider dependency failed", name="nested_dependency")
    monkeypatch.setitem(sys.modules, bridge.PROVIDER, SimpleNamespace(adjudicate_normative_contract=bad_request))
    with pytest.raises(ImportError, match="dependency failed"):
        bridge.adjudicate_normative_contract()
    monkeypatch.setitem(sys.modules, bridge.PROVIDER, SimpleNamespace(adjudicate_normative_contract=lambda **kw: ref))
    with pytest.raises(ValueError, match="contract_sha256"):
        bridge.adjudicate_normative_contract()


def test_v4_fallback_four_tiers_are_monotone_and_ip_digits_are_independent(monkeypatch):
    from IntelligentDesignEngine.deep_span.l4_delivery import norm_bridge as bridge
    monkeypatch.setitem(sys.modules, bridge.PROVIDER, None)
    c = bridge.adjudicate_normative_contract(
        historical_overrides={"guard_height_mm": 1210}, national_overrides={"guard_height_mm": 1220},
        enterprise_overrides={"guard_height_mm": 1250}, owner_overrides={"guard_height_mm": 1230,
                                                                       "motor_ip_min": "IP56"})
    assert c["status"] == "CONFLICT_BLOCKED"
    assert {r["key"] for r in c["conflicts"]} == {"guard_height_mm", "motor_ip_min"}
    guard = c["governing_limits"]["guard_height_mm"]
    assert guard["governing_value"] == 1250 and guard["governing_tier"] == "enterprise_internal"
    assert {o["tier"] for o in guard["overridden_clauses"]} >= {"historical_case", "national_standard", "owner_contract"}
    assert c["governing_limits"]["motor_ip_min"]["governing_value"] == 65
    for k, expected in (("point_load_min_kn", "5.1.3"), ("m20_10_9s_pretension_kn", "表11.4.2-2"),
                        ("bolt_edge_dist_ratio_d0", "表11.5.2"), ("static_load_factor", "附录A A.4.4")):
        assert c["governing_limits"][k]["clause_ref"] == expected
    assert sum(p["rule_count"] for p in c["standard_packs"] if p["layer"] == "baseline_v1_readonly") == 54
    assert len({p["pack_id"] for p in c["standard_packs"]}) == 18


def _track2_fixture(target):
    """A portable Track 2 input with absolute workstation paths and a declared byte ledger."""
    from IntelligentDesignEngine.deep_span.l4_delivery import seal_payload, sha256_file
    folder = target / "manufacturing"
    plates = folder / "plates_fab"
    plates.mkdir(parents=True)
    cut, buy, plate = folder / "cut_list.csv", folder / "purchased_bom.csv", plates / "splice.dxf"
    cut.write_text("part_key,part_no,zone,length_mm,qty\nK1,P1,桁架,800,1\n", "utf-8-sig")
    buy.write_text("item_code,name,qty\nI1,高强螺栓,8\n", "utf-8-sig")
    plate.write_bytes(b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")
    meta = dict(schema="V4-MFG-PACK-1", cut_list_csv=str(cut), purchased_bom_csv=str(buy),
                plates_fab_dir=str(plates), plates_fab_dxf_files=[str(plate)],
                file_sha256={str(p): sha256_file(p) for p in (cut, buy, plate)}, engineering_release=False,
                safety_modules_summary={key: dict(count=4, mass_kg=10., clause="JT/T 1430—2022 " + ref)
                    for key, ref in (("anti_derail_hooks", "6.1.4"), ("wind_lock_clamps", "6.1.3"),
                                     ("drive_motor_mounts", "6.1.2"), ("end_buffers_and_limits", "6.3、6.4"))})
    meta["pack_sha256"] = seal_payload(meta, exclude_keys=("pack_sha256",))
    path = folder / "manufacturing_pack_manifest.json"
    path.write_bytes(canonical_json(meta).encode() + b"\n")
    return path


def test_v4_optional_offline_mfg_writer_and_no_module_branch(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from IntelligentDesignEngine.deep_span.m4_facade.delivery import _manufacturing
    name = "IntelligentDesignEngine.deep_span.m4_cad_sw.mfg_pack"
    monkeypatch.setitem(sys.modules, name, None)
    dummy = object()
    pack, paths = _manufacturing(tmp_path, None, dummy, dummy, {}, {})
    assert pack["status"] == "NOT_PROVIDED" and pack["reason"] and not paths
    called = []

    def writer(*, manifest, output_dir, norm_contract):
        called.append((manifest, norm_contract))
        return {"manifest_path": _track2_fixture(output_dir)}
    monkeypatch.setitem(sys.modules, name, SimpleNamespace(generate_manufacturing_pack=writer))
    pack, paths = _manufacturing(tmp_path, None, dummy, dummy, {}, {"engineering_release": False})
    assert called == [(dummy, {"engineering_release": False})]
    assert pack["status"] == "INCLUDED" and pack["engineering_release"] is False
    assert set(paths) == {"cut_list_csv", "purchased_bom_csv", "plate_dxf_001", "manufacturing_pack_manifest_json"}
    assert set(pack["file_sha256"]) == {"cut_list.csv", "purchased_bom.csv", "plates_fab/splice.dxf"}
    assert all(p.is_file() and p.is_relative_to(tmp_path) for p in paths.values())
    assert str(tmp_path) not in str(pack)


def test_delivery_projects_only_an_audited_shop_pack(tmp_path):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import campaign, mfg_pack
    from IntelligentDesignEngine.deep_span.m4_facade.delivery import _manufacturing
    model = campaign.smoke_manifest()
    full = mfg_pack.export_manufacturing_pack(model, tmp_path / "original")
    source = tmp_path / "original" / "manufacturing"
    for name, supplied in (("auto", None), ("supplied", source)):
        dest = tmp_path / name
        dest.mkdir()
        pack, files = _manufacturing(dest, supplied, None, model, {}, {})
        assert pack["full_pack_sha256"] == full["pack_sha256"] and pack["engineering_release"] is False
        assert set(files) == {"cut_list_csv", "purchased_bom_csv", "plate_dxf_001", "manufacturing_pack_manifest_json"}
        assert all(full["file_sha256"][k] == v for k, v in pack["file_sha256"].items())
    assert mfg_pack.verify_manufacturing_pack(source, model) == full
    audit = source / mfg_pack.AUDIT
    audit.write_bytes(audit.read_bytes().replace(b'"passed":true', b'"passed":false'))
    with pytest.raises(ValueError, match="digest mismatch"):
        _manufacturing(tmp_path / "invalid", source, None, model, {}, {})
    assert not (tmp_path / "invalid").exists()


def test_v4_export_delivery_and_cli_replay_cross_seal(tmp_path):
    from importlib.util import find_spec
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile
    from IntelligentDesignEngine.deep_span.l4_delivery import (
        find_vendor_markers, sha256_file, verify_payload_seal, verify_replay_manifest)
    if find_spec("IntelligentDesignEngine.deep_span.m4_cad_sw.mfg_pack") is not None:
        # Exercise the current shop revision here. The sealed survey cases
        # separately cover historical geometry and CAD identities.
        facade = UnifiedChiefFacade()
        env = facade.parse_dxf(span_m=31.6, rail_count=3, polyline=_SURVEY + [_SURVEY[0]],
                               obstacles=[_OBSTACLE])["envelope"]
        design = facade.design_universal(dict(envelope=env, blind_isolation=True, search_budget=6))
        assert design["decision_status"] == "READY"
    else:
        with ZipFile(DOCS_DIR / "l4_wave2/sample_sections/sample_box_girder_32m_delivery.zip") as archive:
            design = json.loads(archive.read("design.json"))
    source = _track2_fixture(tmp_path / "source")
    original_sha = sha256_file(source)
    folder = tmp_path / "kit"
    result = _cli("export-delivery", dict(
        design=design, output_dir=str(folder), run_uq=False, manufacturing_dir=str(source),
        norm_request={"owner_overrides": {"guard_height_mm": 1100}, "corrosion_env": "coastal"},
        factory_inputs={"residual_deformation_mm": .1, "hanger": {"pullout_capacity_kn": 1.},
                        "weld": {"base_thickness_mm": 16, "fillet_mm": 6, "length_mm": 180,
                                 "tension_kn": 50, "shear_kn": 30, "strength_mpa": 160}}))
    assert sha256_file(source) == original_sha
    paths = {k: Path(p) for k, p in result["paths"].items()}
    archived = json.loads(paths["manifest_json"].read_bytes())
    receipt = json.loads(paths["receipt_json"].read_bytes())
    assert verify_payload_seal(archived, "manifest_sha256") and verify_payload_seal(receipt, "receipt_sha256")
    assert result["archived_receipt_sha256"] == receipt["receipt_sha256"]
    assert verify_payload_seal(result, "receipt_sha256", exclude_keys=("receipt_sha256", "status"))
    assert receipt["replay"]["verified"] and receipt["manifest_sha256"] == result["manifest_sha256"]
    assert result["manufacturing_pack"]["status"] == "INCLUDED"
    assert result["norm_contract"]["status"] == "CONFLICT_BLOCKED"
    assert all(result[k] == receipt[k] == archived[k] for k in ("factory_checks", "manufacturing_pack", "norm_contract"))
    assert not find_vendor_markers(canonical_json(archived)) and str(tmp_path) not in str(archived)
    checks = result["factory_checks"]
    assert not checks["overall_pass"] and not checks["engineering_release"]
    assert not checks["static_1_5x"]["no_residual_deformation"] and not checks["hanger_interface_envelope"]["passed"]
    assert checks["bolt_group_gb50017"]["checked_count"] > 1 and checks["weld_gb50661"]["effective_throat_mm"] == 4.2
    assert checks["bolt_group_gb50017"]["checked_count"] == checks["weld_gb50661"]["checked_count"]
    states = design["selected"]["metrics"]["states"]
    for key in ("dynamic_1_25x", "static_1_5x"):
        row = checks[key]
        assert row["method"] == "SIGNED_BEAM_ENVELOPE" and row["states"] == 3*row["point_positions"] > 3
        assert row["max_stress_mpa"] > 0 and row["critical_member"] and row["critical_case"]
        states += row["states"]
    assert states == checks["hanger_interface_envelope"]["case_count"]
    bundle = json.loads(paths["bundle_json"].read_bytes())
    evidence = bundle["odd_summary"]["factory_inputs"]
    dims = bundle["odd_summary"]["measured_dimensions"]
    assert dims["width_sections_mm"] == {"knee": 880., "toe board": 1040., "waist rail": 1160.}
    assert dims["guard_height_mm"] == 1200 and dims["kickplate_height_mm"] == 150
    if "guards_checked" in dims:
        assert dims["guards_checked"] > 8 and 0 < dims["guard_gap_mm"] < 550
        assert dims["entrance_kickplate_height_mm"] >= 100
        assert 225 <= dims["ladder_rung_pitch_min_mm"] <= dims["ladder_rung_pitch_max_mm"] <= 300
    else:
        assert dims["guard_gap_mm"] == 540 and dims["platform_sides"] == 8
        assert dims["ladder_rung_pitch_max_mm"] == 300
    assert dims["ladder_width_min_mm"] == 550
    assert evidence["service_states_checked"] == design["selected"]["metrics"]["states"]
    assert any(r["label"].endswith("/PATCH") for r in evidence["proof_reactions"])
    bolt = checks["bolt_group_gb50017"]
    assert bolt["states"] == states and bolt["torsional_shear_kn"] > 0
    assert set(bolt["controlling_cases"]) == {"axial", "shear", "my", "mz", "torsion"}
    wind = checks["hanger_interface_envelope"]
    assert [row["rail_x_mm"] for row in wind["rail_envelopes"]] == bundle["rail_positions_mm"]
    assert max(row["max_multi_wheel_load_kn"] for row in wind["rail_envelopes"]) == wind["max_multi_wheel_load_kn"]
    assert wind["max_park_lateral_kn"] == pytest.approx(wind["effective_wind_area_m2"]*wind["park_wind_pa"]/1000)
    for reaction in evidence["proof_reactions"]:
        key = reaction["label"].split("/")[0]
        assert sum(reaction["seat_kn"]) == pytest.approx(evidence["proof_envelope"][key]["total_load_kn"], abs=1e-5)
    assert archived["manufacturing_pack"]["plates_fab_dxf_files"] == ["plates_fab/splice.dxf"]
    assert len(archived["files"]) == 9 + 2 + 4
    with ZipFile(paths["calc_book_docx"]) as doc:
        for part in doc.namelist():
            if part.endswith((".xml", ".rels")):
                ET.fromstring(doc.read(part))
        doc_text = "".join(ET.fromstring(doc.read("word/document.xml")).itertext())
    for text in (paths["calc_book_md"].read_text("utf-8-sig"), doc_text):
        assert all(row["code"] in text for row in result["norm_contract"]["standard_packs"])
        assert "CONFLICT_ILLEGAL_RELAXATION" in text and "no_residual_deformation = false" in text
        assert "四大机械安全机构配置表" in text and "注册章号" in text and not find_vendor_markers(text)
        assert "各轨支点反力与吊杆需求" in text and "多轮控制工况" in text
    verify = dict(manifest_path=str(paths["manifest_json"]), expected_manifest_sha256=result["manifest_sha256"])
    assert _cli("verify-replay", verify)["verified"]
    for role in ("norm_contract_json", "factory_checks_json", "cut_list_csv", "purchased_bom_csv", "plate_dxf_001",
                 "manufacturing_pack_manifest_json", "receipt_json"):
        path = paths[role]
        raw = path.read_bytes()
        path.write_bytes(b"\xff" + raw[1:])
        failed = verify_replay_manifest(**verify)
        assert not failed.verified and path.relative_to(folder).as_posix() in failed.hash_mismatches
        if role == "plate_dxf_001":
            assert "manufacturing/plates_fab/splice.dxf" in _cli("verify-replay", verify, 1)["hash_mismatches"]
        path.write_bytes(raw)
    assert verify_replay_manifest(**verify).verified
    # Re-sealing a factually false portable receipt must not replace the
    # verified file counts, paths, model identity or UQ result.
    from IntelligentDesignEngine.deep_span.l4_delivery import seal_payload
    path = paths["receipt_json"]
    original = path.read_bytes()
    for field, value in (("bom_lines", receipt["bom_lines"] + 1),
                         ("paths", dict(receipt["paths"], manifest_json="../other.json")),
                         ("provenance", dict(receipt["provenance"], evidence_sha256="0"*64)),
                         ("uq_summary", {})):
        false_receipt = dict(receipt, **{field: value})
        false_receipt["receipt_sha256"] = seal_payload(false_receipt, exclude_keys=("receipt_sha256",))
        path.write_bytes(canonical_json(false_receipt).encode() + b"\n")
        failed = verify_replay_manifest(**verify)
        assert not failed.verified and "receipt.json" in failed.hash_mismatches, field
    path.write_bytes(original)
    assert verify_replay_manifest(**verify).verified


def test_v4_imposed_displacement_and_elastic_base_have_balanced_reactions():
    import numpy as np
    from scipy.sparse import csc_matrix, diags
    from scipy.sparse.linalg import splu
    from IntelligentDesignEngine.deep_span.m4_facade.factory_evidence import _responses
    # A vertical spring with one supported end, 10 N/mm, independent 1 and 2 kN columns.
    stiffness = csc_matrix([[10., -10.], [-10., 10.]])
    loads = np.array([[0., 0.], [-1000., -2000.]])
    for spring in (0., 20.):
        active = np.array([0, 1]) if spring else np.array([1])
        matrix = stiffness + diags([spring, 0.])
        solver = splu(matrix[active][:, active].tocsc())
        u, reaction = _responses(stiffness, solver, active, np.array([0]), loads, spring, np.array([[.4]]))
        assert np.allclose(reaction, [[1., 2.]])
        assert np.allclose(u[0], [.4, .4] if not spring else [-49.6, -99.6])
        assert np.allclose(u[1]-u[0], [-100., -200.])


def test_v4_rotated_member_end_actions_are_resolved_on_the_flange():
    import numpy as np
    from IntelligentDesignEngine.deep_span.m4_facade.factory_evidence import _flange_actions
    g = dict(nodes=np.array([[0., 0., 0.], [800., 600., 0.]]),
             beams=[dict(i=1, j=2, z=[0., 0., 1.], G_mpa=80000., section=["HREC", 80, 80, 5, 5, 5, 5])])
    forces = np.zeros((1, 2, 3, 1))
    forces[0, 0, 0] = 100000
    forces[0, 1, 0] = -100000
    forces[0, 0, 2] = 1e6
    forces[0, 1, 2] = -1e6
    for end in (0, 1):
        actions = _flange_actions(g, 0, end, forces, np.zeros((1, 1)))
        assert actions[:, 0].tolist() == pytest.approx([80, 60, 0, 1, 0])


def test_v4_ir_measurements_track_all_guard_locations_and_cage_extremes():
    from IntelligentDesignEngine.deep_span.m4_facade.factory_evidence import measured_dimensions
    gates = dict(min_guard_height_mm=1200., min_kickplate_mm=151., min_entrance_kickplate_mm=105.,
                 max_midrail_gap_mm=475., guards_checked=202, minimum_stair_guard_mm=1293.7,
                 ladders=[dict(width_mm=550., rung_pitch_mm=288.75, climb_mm=2310., cage_start_mm=2100.,
                               cage_diameter_mm=744.),
                          dict(width_mm=500., rung_pitch_mm=292.5, climb_mm=2340., cage_start_mm=2200.,
                               cage_diameter_mm=720.)])
    d = measured_dimensions([], gates)
    assert d["guard_height_mm"] == 1200 and d["entrance_kickplate_height_mm"] == 105 and d["guards_checked"] == 202
    assert d["ladder_rung_pitch_max_mm"] == 292.5 and d["ladder_width_min_mm"] == 500
    assert d["guard_gap_mm"] == 475 and d["max_ladder_climb_mm"] == 2340
    assert d["cage_diameter_min_mm"] == 720 and d["cage_start_height_max_mm"] == 2200 and d["cage_count"] == 2
    assert measured_dimensions([]) == {}


def test_v4_weld_schedule_keeps_every_modeled_joint_and_demand():
    from IntelligentDesignEngine.deep_span.m4_facade.factory_evidence import _weld_schedule
    actual = [dict(station_id="J1", base_thickness_mm=16, tension_kn=70., shear_kn=5.),
              dict(station_id="J2", base_thickness_mm=20, tension_kn=25., shear_kn=45.)]
    detail = dict(base_thickness_mm=10, tension_kn=0., shear_kn=-20., strength_mpa=160.,
                  fillet_mm=6., weld_count=2, length_mm=180.)
    a, b = _weld_schedule(actual, {"weld": detail})
    assert [(x["tension_kn"], x["shear_kn"], x["base_thickness_mm"]) for x in (a, b)] == [(70, 20, 16), (25, 45, 20)]
    assert a["fillet_mm"] == b["fillet_mm"] == 6
    a, b, c = _weld_schedule(actual, {"welds": [dict(detail, station_id="J1"), dict(detail, station_id="K")]})
    assert a["tension_kn"] == 70 and b == actual[1] and c["station_id"] == "K"
    assert "fillet_mm" not in actual[0] and "station_id" not in detail
    with pytest.raises(ValueError, match="duplicate"):
        _weld_schedule(actual, {"welds": [a, a]})


@pytest.mark.parametrize("grade,env,dft", [
    ("C2", "inland", 240), ("c3", "inland", 240), ("C4", "industrial", 280),
    ("C5", "coastal", 320), ("cX", "coastal", 320), ("C5-m", "coastal", 320),
])
def test_cli_coating_grade_is_sealed(grade, env, dft):
    obj, _ = _norm_cli("--corrosion-env", grade)
    assert obj["status"] == "PASS" and verify_contract(obj)
    assert obj["request"]["corrosion_env"] == env and obj["request"]["iso_class"] == grade.upper()
    assert obj["governing_limits"]["coating_dft_um"]["governing_value"] == dft


def test_cli_stdin_and_flag_preserve_grade_and_block_relaxation():
    payload = {"corrosion_env": "c5-I", "owner_overrides": {"coating_dft_min_um": 280}}
    obj, raw = _norm_cli("--stdin", payload=json.dumps(payload).encode())
    _, flags = _norm_cli("--corrosion-env", "C5-i", "--owner-overrides", json.dumps(payload["owner_overrides"]))
    assert raw == flags
    assert obj["status"] == "CONFLICT_BLOCKED" and verify_contract(obj)
    assert obj["conflicts"][0]["code"] == "CONFLICT_ILLEGAL_RELAXATION"
    assert obj["request"]["iso_class"] == "C5-I" and obj["conflicts"][0]["governing_value"] == 320


def test_cli_rejects_unknown_grade_without_fallback():
    obj, _ = _norm_cli("--corrosion-env", "C6", rc=2)
    assert obj["status"] == "ERROR" and "corrosion_env" in obj["error"]


def test_export_preserves_modeled_groups_and_routes_a_supplemental_receipt(tmp_path):
    facade = UnifiedChiefFacade()
    env = facade.parse_dxf(span_m=31.6, rail_count=3, polyline=_SURVEY + [_SURVEY[0]], obstacles=[_OBSTACLE])
    design = facade.design_universal(dict(envelope=env["envelope"], blind_isolation=True, search_budget=6))
    assert design["decision_status"] == "READY"
    group = dict(station_id="SUPPLEMENT", bolt_count=4, pitch_mm=80, end_distance_mm=44,
                 edge_distance_mm=33, plate_thickness_mm=20, prying_lever_mm=132,
                 moment_knm=3, axial_kn=20, shear_kn=40)
    record = dict(submodel_id="OFFLINE-TEST", prying_factor=1.1, result_sha256="A" * 64,
                  ansys_zero_error=True, shell181_contact_verified=True, engineering_release=False)
    package = _cli("export-delivery", dict(
        design=design, output_dir=str(tmp_path / "kit"), run_uq=False,
        manufacturing_dir=str(_track2_fixture(tmp_path / "source")), corrosion_env="c4",
        factory_inputs=dict(bolt_group=group, submodel_prying_evidence={"SUPPLEMENT": record})))
    assert package["replay"]["verified"] and not package["engineering_release"]
    contract = package["norm_contract"]
    assert verify_contract(contract) and contract["request"]["iso_class"] == "C4"
    assert contract["governing_limits"]["coating_dft_um"]["governing_value"] == 280
    checks = package["factory_checks"]
    rows = checks["bolt_group_gb50017"]["locations"]
    assert len(rows) > 1 and len(rows) == checks["multi_fidelity_escalation_summary"]["total_groups"]
    used = [r for r in rows if r["multi_fidelity_escalation"]["evidence_used"]]
    assert [r["station_id"] for r in used] == ["SUPPLEMENT"]
    assert used[0]["passed"] and not used[0]["simplified_passed"]
    assert used[0]["submodel_result_sha256"] == "a" * 64
    md = Path(package["paths"]["calc_book_md"]).read_text(encoding="utf-8-sig")
    assert "OFFLINE-TEST" in md and "ISO 12944 C4" in md and not find_vendor_markers(md)
