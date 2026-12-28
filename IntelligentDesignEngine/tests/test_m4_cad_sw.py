"""Offline pytest suite for M4 SolidWorks 2018 general-assembly compiler & readback audit.

Zero real SOLIDWORKS, ANSYS, or OCCT launches. Exercises real ``Level3Graph``
instances from ``m1_physics.graph_dsl.level3_fleet()``, provenance sealing,
topology/storage/interface guardrails, deterministic serialization, and
``MockSolidWorksBackend`` close-and-reopen readback + fault-injection gates.
"""

from __future__ import annotations

from collections import deque
import ast
from dataclasses import replace
import json
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

import pytest

from IntelligentDesignEngine.deep_span.ansys_compiler import seal
from IntelligentDesignEngine.deep_span.elevation_v1.mechanistic_diagnosis import takeoff
from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import (
    Portal,
    fabricate,
    level3_fleet,
    rewrite_framing_and_haunch,
    rewrite_portal_header_clearance,
    rewrite_portal_stays,
    rewrite_zonal_web_topology,
    stock_record,
)
from IntelligentDesignEngine.deep_span.m4_cad_sw import (
    DEFAULT_TMP_DIR,
    DEFAULT_WORKSPACE_ROOT,
    SW_VERSION_TARGET,
    UNITS_MMGS,
    MockFaultConfig,
    MockSolidWorksBackend,
    PreflightError,
    SolidWorks2018ComBackend,
    SolidWorksBackend,
    SwAssemblyManifest,
    SwMateSpec,
    SwPartSpec,
    build_and_audit_assembly,
    canonical_sha256,
    compile_level3_graph_to_sw_ir,
    is_raw_sw_dimension_name,
    require_non_c_drive_path,
    serialize_manifest,
)


@pytest.fixture(scope="module")
def l3_fleet_fabricated():
    """Fabricate the four canonical Level-3 vehicles once for the test module."""
    out = {}
    for spec in level3_fleet():
        layout, shop = fabricate(spec)
        out[spec.name] = (spec, layout, shop)
    return out


def _assert_connected_mate_graph(manifest: SwAssemblyManifest) -> None:
    """Verify explicit mates form a single connected graph grounded at datum_anchor_id."""
    adj: dict[str, set[str]] = {inst.instance_id: set() for inst in manifest.instances}
    fix_anchors = []
    for mate in manifest.mates:
        if mate.mate_type == "Fix":
            fix_anchors.append(mate.component_a)
            continue
        assert mate.component_b is not None
        adj[mate.component_a].add(mate.component_b)
        adj[mate.component_b].add(mate.component_a)

    assert manifest.datum_anchor_id in fix_anchors
    visited = {manifest.datum_anchor_id}
    queue = deque([manifest.datum_anchor_id])
    while queue:
        cur = queue.popleft()
        for nxt in adj[cur]:
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    assert len(visited) == len(manifest.instances)


# ---------------------------------------------------------------------------
# 1. Lazy COM safety & protocol conformance
# ---------------------------------------------------------------------------


def test_com_backend_never_auto_instantiates_on_import_or_init():
    """Importing m4_cad_sw or constructing SolidWorks2018ComBackend must not touch COM."""
    pkg_dir = Path(__file__).resolve().parents[1] / "deep_span" / "m4_cad_sw"
    for py_file in sorted(pkg_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("win32com", "pythoncom")), (
                        f"Top-level COM import {alias.name!r} forbidden in {py_file.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("win32com", "pythoncom")), (
                    f"Top-level COM import from {node.module!r} forbidden in {py_file.name}"
                )

    repo_root = Path(__file__).resolve().parents[2]
    probe = (
        f"import sys; sys.path.insert(0, {str(repo_root)!r}); "
        "import IntelligentDesignEngine.deep_span.m4_cad_sw as m4; "
        "b = m4.SolidWorks2018ComBackend(); "
        "assert 'win32com.client' not in sys.modules, 'win32com.client eagerly imported'; "
        "assert b._sw_app is None and b._sta._thread is None"
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"COM import isolation failed: {proc.stderr or proc.stdout}"

    backend = SolidWorks2018ComBackend()
    assert isinstance(backend, SolidWorksBackend)
    assert backend._sw_app is None
    assert backend._sta._thread is None
    assert backend.workspace_root == Path(DEFAULT_WORKSPACE_ROOT).resolve()


# ---------------------------------------------------------------------------
# 2. Real Level3Graph Fleet Compilation, Provenance & Determinism
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "design_name,expected_framing,expected_stays,expected_mats",
    [
        ("M1_L3_FISHBELLY_35_4M", "fish_belly", "spatial_xz", {"Q355B"}),
        ("M1_L3_STAY_WIDE_45_2M", "haunched_root", "spatial_xz", {"Q355B", "Q460C"}),
        ("M1_L3_ASYM_HYBRID_36M", "haunched_root", "spatial_xz", {"Q355B", "Q460C", "6082-T6", "G10"}),
        ("M1_L3_F06_ZERO_CLASH", "haunched_root", "longitudinal_z", {"Q355B"}),
    ],
)
def test_compile_level3_fleet_manifests(
    l3_fleet_fabricated,
    design_name,
    expected_framing,
    expected_stays,
    expected_mats,
):
    spec, layout, shop = l3_fleet_fabricated[design_name]
    physics_hash = canonical_sha256({"design": design_name, "evidence": "offline-test"})

    manifest = compile_level3_graph_to_sw_ir(
        spec,
        layout=layout,
        parts=shop["parts"],
        physics_sha256=physics_hash,
    )

    # Provenance & governance invariants
    assert manifest.engineering_release is False
    assert manifest.design_id == design_name
    assert manifest.units == UNITS_MMGS
    assert manifest.sw_version_target == SW_VERSION_TARGET
    assert manifest.workspace_root == str(Path(DEFAULT_WORKSPACE_ROOT).resolve())
    assert manifest.structural_graph_sha256 == seal(stock_record(spec))
    assert manifest.structural_graph_sha256 == shop["design_sha256"]
    assert manifest.physics_sha256 == physics_hash
    assert len(manifest.cut_list_sha256) == 64
    assert len(manifest.manifest_sha256) == 64

    # Topology tags & multi-material zone verification
    tags = manifest.topology_tags
    assert tags["framing_mode"] == expected_framing
    assert tags["portal_stays"] == expected_stays
    assert tags["interface_lock"] is True
    assert expected_mats.issubset(set(tags["material_grades"]))
    if design_name == "M1_L3_ASYM_HYBRID_36M":
        assert tags["has_g10_isolation"] is True
    if design_name == "M1_L3_F06_ZERO_CLASH":
        assert tags["clash_clear_tower"] is True

    # Deduplication, semantic dimensions, and exact BOM mass parity with m1_physics takeoff
    assert 0 < len(manifest.parts) < len(manifest.instances)
    assert sum(p.instance_count for p in manifest.parts) == len(manifest.instances)
    for part in manifest.parts:
        assert part.engineering_release is False
        assert not part.part_path.upper().startswith("C:")
        for dim_name, dim_val, dim_unit in part.semantic_dimensions:
            assert not is_raw_sw_dimension_name(dim_name)
            assert dim_val >= 0.0
            assert dim_unit in ("mm", "deg", "count")

    ref_takeoff_kg = sum(row["total_mass_kg"] for row in takeoff(shop["parts"]))
    assert manifest.expected_mass_kg == pytest.approx(ref_takeoff_kg, rel=1e-5, abs=0.05)
    # Material density unit check (kg/m^3, NOT g/cm^3)
    for part in manifest.parts:
        if part.material_grade in ("Q355B", "Q460C"):
            assert part.density_kg_m3 == pytest.approx(7850.0, rel=1e-3)
        elif part.material_grade == "6082-T6":
            assert part.density_kg_m3 == pytest.approx(2700.0, rel=1e-3)
        elif part.material_grade == "G10":
            assert part.density_kg_m3 == pytest.approx(1850.0, rel=1e-3)

    # Connected assembly mate graph grounded on portal datum
    _assert_connected_mate_graph(manifest)
    assert manifest.preflight_summary["connected_components"] == 1
    assert manifest.preflight_summary["zero_length_parts"] == 0

    # Strict determinism even if raw parts are passed in reversed order
    manifest_rev = compile_level3_graph_to_sw_ir(
        spec,
        layout=layout,
        parts=list(reversed(shop["parts"])),
        physics_sha256=physics_hash,
    )
    assert manifest_rev.structural_graph_sha256 == manifest.structural_graph_sha256
    assert manifest_rev.cut_list_sha256 == manifest.cut_list_sha256
    assert manifest_rev.manifest_sha256 == manifest.manifest_sha256
    assert manifest_rev.to_json() == manifest.to_json()


def test_additional_topologies_uniform_pratt_transverse_none_and_box(l3_fleet_fabricated):
    """Verify uniform framing, pratt/standard web, transverse_x/none stays, and BOX portal."""
    base_spec, _, _ = l3_fleet_fabricated["M1_L3_FISHBELLY_35_4M"]

    g_uniform, _ = rewrite_framing_and_haunch(base_spec, framing_mode="uniform", root_depth_delta_mm=0.0)
    g_uniform, _ = rewrite_zonal_web_topology(g_uniform, ("pratt", "warren", "k_brace"))
    g_uniform, _ = rewrite_portal_stays(g_uniform, portal_stays="transverse_x")
    g_uniform, _ = rewrite_portal_header_clearance(g_uniform, Portal(width=240, depth=90, wall=12, style="BOX"))

    m_uniform = compile_level3_graph_to_sw_ir(g_uniform)
    assert m_uniform.topology_tags["framing_mode"] == "uniform"
    assert m_uniform.topology_tags["portal_stays"] == "transverse_x"
    assert m_uniform.topology_tags["web_topology"]["root"] == "pratt"
    assert m_uniform.topology_tags["web_topology_canonical"]["root"] == "standard"
    assert any(p.section_profile == "BOX" for p in m_uniform.parts)
    _assert_connected_mate_graph(m_uniform)

    g_none, _ = rewrite_portal_stays(g_uniform, portal_stays="none")
    m_none = compile_level3_graph_to_sw_ir(g_none)
    assert m_none.topology_tags["portal_stays"] == "none"
    assert m_none.structural_graph_sha256 != m_uniform.structural_graph_sha256
    assert m_none.cut_list_sha256 != m_uniform.cut_list_sha256


# ---------------------------------------------------------------------------
# 3. Deterministic Serialization Off C: Drive
# ---------------------------------------------------------------------------


def test_serialize_manifest_and_build_plan_determinism(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])

    scratch_dir = Path(DEFAULT_TMP_DIR) / f"pytest_m4_cad_sw_{uuid.uuid4().hex[:10]}"
    try:
        m_path, p_path = serialize_manifest(manifest, scratch_dir)
        assert m_path.is_file() and m_path.name == "manifest.json"
        assert p_path.is_file() and p_path.name.endswith(".sw_build_plan.json")

        m_bytes_1 = m_path.read_bytes()
        p_bytes_1 = p_path.read_bytes()

        m_path_2, p_path_2 = serialize_manifest(manifest, scratch_dir)
        assert m_path_2.read_bytes() == m_bytes_1
        assert p_path_2.read_bytes() == p_bytes_1

        m_data = json.loads(m_bytes_1.decode("utf-8"))
        p_data = json.loads(p_bytes_1.decode("utf-8"))
        assert m_data["engineering_release"] is False
        assert p_data["engineering_release"] is False
        assert m_data["manifest_sha256"] == manifest.manifest_sha256
        assert p_data["manifest_sha256"] == manifest.manifest_sha256

        plan_without_seal = {k: v for k, v in p_data.items() if k != "build_plan_sha256"}
        assert p_data["build_plan_sha256"] == canonical_sha256(plan_without_seal)
    finally:
        shutil.rmtree(scratch_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# 4. Guardrails & Preflight Rejection Gates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path",
    [
        r"C:\SolidWorks_CAD_Workspace",
        r"c:/temp/bad.SLDASM",
        r"C:\Users\12556\model.STEP",
        r"\\?\C:\models\forbidden.SLDPRT",
    ],
)
def test_reject_c_drive_paths(l3_fleet_fabricated, bad_path):
    with pytest.raises(ValueError, match="C: drive"):
        require_non_c_drive_path(bad_path)

    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    with pytest.raises(ValueError, match="C: drive"):
        compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"], workspace_root=bad_path)

    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])
    with pytest.raises(ValueError, match="C: drive"):
        serialize_manifest(manifest, bad_path)

    backend = MockSolidWorksBackend()
    with pytest.raises(ValueError, match="C: drive"):
        build_and_audit_assembly(manifest, backend, out_dir=bad_path)


def test_reject_unlocked_boarding_interface(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_FISHBELLY_35_4M"]
    unlocked = replace(spec, interface_lock=False)
    with pytest.raises(PreflightError, match="Unlocked boarding interface"):
        compile_level3_graph_to_sw_ir(unlocked, layout=layout, parts=shop["parts"])


def test_reject_zero_length_bar(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    bad_parts = [dict(p) for p in shop["parts"]]
    bad_parts.append(
        {
            "id": "P99901",
            "group": "02_Webs_and_Lower_Bracing",
            "kind": "zero bar",
            "zone": "root_truss",
            "material": "Q355B",
            "rho_t_mm3": 7.85e-9,
            "section": "RHS 50x50x4",
            "length_mm": 0.0,
            "shape": ["block", [0.0, -1000.0, 650.0], [0.0, 50.0, 50.0]],
        }
    )
    with pytest.raises(PreflightError, match="Zero-length"):
        compile_level3_graph_to_sw_ir(spec, layout=layout, parts=bad_parts)


def test_reject_disconnected_floating_part(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    bad_parts = [dict(p) for p in shop["parts"]]
    bad_parts.append(
        {
            "id": "P99902",
            "group": "09_Joint_Gussets_and_Stays",
            "kind": "floating gusset",
            "zone": "root_truss",
            "material": "Q355B",
            "rho_t_mm3": 7.85e-9,
            "section": "PL 100.0000x100.0000x10.0000",
            "length_mm": 100.0,
            "shape": ["block", [50000.0, 50000.0, 50000.0], [100.0, 100.0, 10.0]],
        }
    )
    with pytest.raises(PreflightError, match="Disconnected assembly topology"):
        compile_level3_graph_to_sw_ir(spec, layout=layout, parts=bad_parts)


def test_reject_missing_portal_datum_anchor(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    no_portal = [
        p
        for p in shop["parts"]
        if p.get("kind") not in ("compact header", "H160 header", "H200 header", "portal leg")
    ]
    with pytest.raises(PreflightError, match="Missing portal datum anchor"):
        compile_level3_graph_to_sw_ir(spec, layout=layout, parts=no_portal)


def test_schema_rejects_raw_dimension_names_and_engineering_release_true():
    with pytest.raises(ValueError, match="raw SolidWorks dimension name"):
        SwPartSpec(
            part_key="PRT_bad_dim",
            file_name="PRT_bad_dim.SLDPRT",
            part_path=r"E:\SolidWorks_CAD_Workspace\models\PRT_bad_dim.SLDPRT",
            kind="plate",
            group="09_Joint_Gussets_and_Stays",
            zone="root_truss",
            section_profile="PLATE",
            section_callout="PL 100x100x10",
            origin_mm=(0.0, 0.0, 0.0),
            axis_direction=(1.0, 0.0, 0.0),
            length_mm=100.0,
            section_height_mm=100.0,
            section_width_mm=100.0,
            wall_thickness_mm=10.0,
            material_grade="Q355B",
            density_kg_m3=7850.0,
            volume_mm3=100000.0,
            unit_mass_kg=0.785,
            semantic_dimensions=(("D1@Sketch1", 100.0, "mm"),),
            instance_count=1,
            instance_ids=("P00001",),
            engineering_release=False,
        )

    with pytest.raises(ValueError, match="engineering_release must be False"):
        SwPartSpec(
            part_key="PRT_bad_rel",
            file_name="PRT_bad_rel.SLDPRT",
            part_path=r"E:\SolidWorks_CAD_Workspace\models\PRT_bad_rel.SLDPRT",
            kind="plate",
            group="09_Joint_Gussets_and_Stays",
            zone="root_truss",
            section_profile="PLATE",
            section_callout="PL 100x100x10",
            origin_mm=(0.0, 0.0, 0.0),
            axis_direction=(1.0, 0.0, 0.0),
            length_mm=100.0,
            section_height_mm=100.0,
            section_width_mm=100.0,
            wall_thickness_mm=10.0,
            material_grade="Q355B",
            density_kg_m3=7850.0,
            volume_mm3=100000.0,
            unit_mass_kg=0.785,
            semantic_dimensions=(("PlateLength@PlateSketch", 100.0, "mm"),),
            instance_count=1,
            instance_ids=("P00001",),
            engineering_release=True,
        )

    with pytest.raises(ValueError, match="self-mate"):
        SwMateSpec(
            mate_id="M00001",
            mate_type="Coincident",
            component_a="P00001",
            component_b="P00001",
            entity_a="FaceA",
            entity_b="FaceB",
        )


# ---------------------------------------------------------------------------
# 5. End-to-End MockSolidWorksBackend Build + Close-Reopen Readback Audit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "design_name",
    [
        "M1_L3_FISHBELLY_35_4M",
        "M1_L3_STAY_WIDE_45_2M",
        "M1_L3_ASYM_HYBRID_36M",
        "M1_L3_F06_ZERO_CLASH",
    ],
)
def test_mock_backend_build_and_close_reopen_readback_pass(l3_fleet_fabricated, design_name):
    spec, layout, shop = l3_fleet_fabricated[design_name]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])
    backend = MockSolidWorksBackend()

    audit = build_and_audit_assembly(manifest, backend)

    assert audit.passed is True
    assert audit.engineering_release is False
    assert audit.reopened_from_disk is True
    assert audit.units_verified == UNITS_MMGS
    assert audit.rebuild_passed is True
    assert audit.rebuild_error_count == 0
    assert audit.rebuild_warning_count == 0
    assert audit.rollback_triggered is False
    assert audit.actual_component_count == audit.expected_component_count == len(manifest.instances)
    assert audit.missing_components == ()
    assert audit.unexpected_components == ()
    assert audit.bounds_max_drift_mm == 0.0
    assert audit.mass_rel_error == 0.0
    assert audit.interference_volume_mm3 == 0.0
    assert audit.interference_pairs == ()
    assert audit.property_mismatches == {}
    assert audit.failure_reasons == ()
    assert all(audit.checks.values())
    assert len(audit.audit_sha256) == 64

    # Verify mandatory close -> reopen -> close lifecycle ordering
    close_idx = next(i for i, e in enumerate(backend.lifecycle_log) if e.startswith("close_document:"))
    reopen_idx = next(i for i, e in enumerate(backend.lifecycle_log) if e.startswith("reopen_and_readback:"))
    assert close_idx < reopen_idx
    assert not backend.open_documents


# ---------------------------------------------------------------------------
# 6. Fault-Injection Verification (Rollback, Interference, Mass/Bounds/Hash Drift)
# ---------------------------------------------------------------------------


def test_fault_injection_part_rebuild_error_triggers_rollback(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])
    target_key = manifest.parts[0].part_key

    backend = MockSolidWorksBackend(MockFaultConfig(rebuild_error_part_key=target_key))
    audit = build_and_audit_assembly(manifest, backend)

    assert audit.passed is False
    assert audit.rollback_triggered is True
    assert audit.rebuild_passed is False
    assert audit.rebuild_error_count >= 1
    assert audit.checks["rebuild_clean"] is False
    assert len(backend.rollback_history) == 1
    assert backend.rollback_history[0]["part_key"] == target_key
    assert manifest.parts[0].part_path not in backend.virtual_disk


def test_fault_injection_assembly_rebuild_warning_triggers_rollback(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])

    backend = MockSolidWorksBackend(MockFaultConfig(inject_rebuild_warning_count=2))
    audit = build_and_audit_assembly(manifest, backend)

    assert audit.passed is False
    assert audit.rollback_triggered is True
    assert audit.rebuild_passed is False
    assert audit.rebuild_warning_count == 2
    assert manifest.assembly_file not in backend.virtual_disk


def test_fault_injection_interference_detected(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])
    c0, c1 = manifest.instances[0].component_name, manifest.instances[1].component_name

    backend = MockSolidWorksBackend(
        MockFaultConfig(inject_interference_mm3=14.75, inject_interference_pairs=((c0, c1),))
    )
    audit = build_and_audit_assembly(manifest, backend)

    assert audit.passed is False
    assert audit.checks["zero_interference"] is False
    assert audit.interference_volume_mm3 == pytest.approx(14.75)
    assert audit.interference_pairs == ((c0, c1),)
    assert any("Interference detected" in msg for msg in audit.failure_reasons)


def test_fault_injection_mass_drift_and_bounds_drift_detected(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])

    backend_mass = MockSolidWorksBackend(MockFaultConfig(inject_mass_drift_ratio=0.05))
    audit_mass = build_and_audit_assembly(manifest, backend_mass, mass_tolerance_rel=0.01)
    assert audit_mass.passed is False
    assert audit_mass.checks["mass_within_tol"] is False
    assert audit_mass.mass_rel_error == pytest.approx(0.05, abs=1e-4)

    backend_bounds = MockSolidWorksBackend(MockFaultConfig(inject_bounds_drift_mm=12.5))
    audit_bounds = build_and_audit_assembly(manifest, backend_bounds, bounds_tolerance_mm=1.0)
    assert audit_bounds.passed is False
    assert audit_bounds.checks["bounds_within_tol"] is False
    assert audit_bounds.bounds_max_drift_mm == pytest.approx(12.5)


def test_fault_injection_hash_mismatch_and_release_tampering_detected(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])

    backend = MockSolidWorksBackend(
        MockFaultConfig(
            inject_property_overrides={
                "structural_graph_sha256": "0" * 64,
                "cut_list_sha256": "f" * 64,
                "engineering_release": "true",
            }
        )
    )
    audit = build_and_audit_assembly(manifest, backend)

    assert audit.passed is False
    assert audit.checks["properties_match"] is False
    assert audit.checks["engineering_release_false"] is False
    assert set(audit.property_mismatches) == {
        "structural_graph_sha256",
        "cut_list_sha256",
        "engineering_release",
    }


def test_fault_injection_dropped_component_and_wrong_units_detected(l3_fleet_fabricated):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])
    dropped = manifest.instances[3].component_name

    backend = MockSolidWorksBackend(
        MockFaultConfig(inject_dropped_component=dropped, inject_wrong_units="IPS")
    )
    audit = build_and_audit_assembly(manifest, backend)

    assert audit.passed is False
    assert audit.checks["component_count_match"] is False
    assert audit.checks["component_names_match"] is False
    assert audit.checks["units_mmgs"] is False
    assert audit.missing_components == (dropped,)
