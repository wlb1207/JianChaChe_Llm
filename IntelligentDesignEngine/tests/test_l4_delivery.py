"""Fast offline pytest suite for ``IntelligentDesignEngine.deep_span.l4_delivery``.

Tests BOM CSV/JSON, 2D orthographic GA (SVG + pure-Python ASCII DXF),
calculation book (Markdown + pure-stdlib OOXML DOCX), defense-demo lossless
replay archive sealing & tamper rejection, AST zero-heavy-import isolation,
permanent ``engineering_release=False``, and strict vendor neutrality.
"""

from __future__ import annotations

import ast
import csv
from dataclasses import FrozenInstanceError
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from IntelligentDesignEngine.deep_span.l4_delivery import (
    BomCostCarbonSummary,
    BomLineItem,
    CALC_BOOK_TITLE,
    CARBON_BASIS_LABEL,
    CalculationBookArtifact,
    DELIVERY_SCHEMA,
    DeliveryInputBundle,
    DeliveryPackageReceipt,
    Drawing2DArtifact,
    ENGINEERING_RELEASE,
    InsulatedJointSpec,
    MAX_HIGHWAY_SEGMENT_MM,
    MemberSpec,
    REPLAY_MODE,
    REPLAY_SCHEMA,
    ReplayArchiveManifest,
    ReplayVerificationResult,
    SpliceStationSpec,
    VALID_SECTION_TYPES,
    build_delivery_bundle_from_upstream,
    build_full_delivery_package,
    canonical_json,
    compute_provenance_chain_sha256,
    extract_dfm_weld_angle_deg,
    extract_submodel_metrics,
    find_vendor_markers,
    format_web_topology,
    generate_2d_general_arrangement,
    generate_bom_and_cost,
    generate_calculation_book,
    seal_payload,
    seal_replay_archive,
    sha256_file,
    verify_payload_seal,
    verify_replay_archive,
)


def _sha_tag(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _make_sample_bundle(*, include_submodel: bool = True, design_id: str = "L4_B28M_FISHBELLY_HYBRID_01") -> DeliveryInputBundle:
    """Build a realistic 28 m fish-belly hybrid steel/aluminum inspection vehicle bundle."""
    # Span = 28,000 mm (-14,000 .. +14,000), divided into 3 highway segments <= 12,500 mm:
    # SEG1: -14000..-4800 (9200 mm), SEG2: -4800..+4800 (9600 mm), SEG3: +4800..+14000 (9200 mm).
    z_front, z_back = -900.0, 900.0
    y_bot_root, y_bot_outer, y_top = -2400.0, -2050.0, -350.0

    members: list[MemberSpec] = []
    idx = 0

    def add_mem(
        zone: str,
        kind: str,
        material: str,
        stype: str,
        dims: tuple[float, ...],
        p1: tuple[float, float, float],
        p2: tuple[float, float, float],
    ) -> None:
        nonlocal idx
        idx += 1
        members.append(
            MemberSpec(
                member_id=f"M{idx:03d}",
                zone=zone,
                kind=kind,
                material=material,
                section_type=stype,
                section_dims_mm=dims,
                start_mm=p1,
                end_mm=p2,
            )
        )

    # Portal frame on 2 rails at X = -2400, +2400 (gauge 4800 mm)
    for z in (z_front, z_back):
        add_mem("portal", "portal_leg", "Q355B", "RHS", (240.0, 120.0, 12.0), (-2400.0, 0.0, z), (-2400.0, y_top, z))
        add_mem("portal", "portal_leg", "Q355B", "RHS", (240.0, 120.0, 12.0), (2400.0, 0.0, z), (2400.0, y_top, z))
        add_mem("portal", "portal_beam", "Q355B", "BOX", (260.0, 140.0, 12.0), (-2400.0, y_top, z), (2400.0, y_top, z))
        # Spatial XZ stays from portal leg to root chord
        add_mem("portal", "portal_stay", "Q355B", "RHS", (120.0, 80.0, 8.0), (-2400.0, 0.0, z), (-4800.0, y_top, z))
        add_mem("portal", "portal_stay", "Q355B", "RHS", (120.0, 80.0, 8.0), (2400.0, 0.0, z), (4800.0, y_top, z))

    # Longitudinal portal cross-ties along Z
    for x in (-2400.0, 2400.0):
        add_mem("portal", "portal_cross_tie", "Q355B", "RHS", (120.0, 80.0, 8.0), (x, y_top, z_front), (x, y_top, z_back))
        add_mem("portal", "portal_stay", "Q355B", "RHS", (100.0, 80.0, 8.0), (x, 0.0, z_front), (x, y_top, z_back))

    # Main truss chords and Warren/K-brace webs (front & back planes)
    xs = (-14000.0, -9400.0, -4800.0, 0.0, 4800.0, 9400.0, 14000.0)
    y_bots = (y_bot_outer, y_bot_outer, y_bot_root, y_bot_root, y_bot_root, y_bot_outer, y_bot_outer)
    for z in (z_front, z_back):
        for i in range(len(xs) - 1):
            x0, x1 = xs[i], xs[i + 1]
            yb0, yb1 = y_bots[i], y_bots[i + 1]
            xm = 0.5 * (x0 + x1)
            if abs(xm) <= 4800.0:
                zone, mat, dims = "root_truss", "Q460C", (160.0, 80.0, 10.0)
            elif abs(xm) <= 9400.0:
                zone, mat, dims = "mid_truss", "Q355B", (120.0, 80.0, 6.0)
            else:
                zone, mat, dims = "outer_truss", "6082-T6", (120.0, 80.0, 8.0)

            add_mem(zone, "top_chord", mat, "RHS", dims, (x0, y_top, z), (x1, y_top, z))
            add_mem(zone, "bottom_chord", mat, "RHS", dims, (x0, yb0, z), (x1, yb1, z))
            add_mem(zone, "web_vertical", mat, "RHS", (80.0, 60.0, 5.0), (x0, yb0, z), (x0, y_top, z))
            add_mem(zone, "web_diagonal", mat, "RHS", (80.0, 60.0, 5.0), (x0, yb0, z), (x1, y_top, z))

        # Closing end vertical
        add_mem("outer_truss", "web_vertical", "6082-T6", "RHS", (80.0, 60.0, 5.0), (xs[-1], y_bots[-1], z), (xs[-1], y_top, z))
        # End towers rising outside bridge deck edges
        add_mem("end_tower", "tower_post", "6082-T6", "RHS", (120.0, 80.0, 8.0), (-14000.0, y_bot_outer, z), (-14000.0, 1100.0, z))
        add_mem("end_tower", "tower_post", "6082-T6", "RHS", (120.0, 80.0, 8.0), (14000.0, y_bot_outer, z), (14000.0, 1100.0, z))

    # Transverse walkway deck beams & aluminum deck panels along Z
    for x, yb in zip(xs, y_bots):
        mat = "6082-T6" if abs(x) >= 9400.0 else "Q355B"
        add_mem("deck_walkway", "deck_transom", mat, "RHS", (80.0, 60.0, 5.0), (x, yb, z_front), (x, yb, z_back))
    add_mem("deck_walkway", "deck_plate", "6082-T6", "PLATE", (1600.0, 6.0), (-14000.0, y_bot_outer, 0.0), (14000.0, y_bot_outer, 0.0))

    splices = (
        SpliceStationSpec(
            station_id="S1",
            x_mm=-4800.0,
            segment_left_mm=9200.0,
            segment_right_mm=9600.0,
            moment_nmm=1.85e8,
            moment_ratio_vs_peak=0.34,
            flange_count=4,
            flange_dims_mm=(260.0, 180.0, 20.0),
            flange_material="Q355B",
            bolt_grade="10.9S",
            bolt_spec="M20x80",
            bolts_per_flange=8,
            node_id=12,
        ),
        SpliceStationSpec(
            station_id="S2",
            x_mm=4800.0,
            segment_left_mm=9600.0,
            segment_right_mm=9200.0,
            moment_nmm=1.82e8,
            moment_ratio_vs_peak=0.33,
            flange_count=4,
            flange_dims_mm=(260.0, 180.0, 20.0),
            flange_material="Q355B",
            bolt_grade="10.9S",
            bolt_spec="M20x80",
            bolts_per_flange=8,
            node_id=24,
        ),
    )

    insulated_joints = (
        InsulatedJointSpec(
            joint_id="G10_L",
            node_id=8,
            x_mm=-9400.0,
            y_mm=y_top,
            z_mm=z_front,
            material_a="Q355B",
            material_b="6082-T6",
            g10_pad_mm=(4.0, 160.0, 100.0),
            adapter_plate_mm=(8.0, 160.0, 100.0),
            bolt_sets=6,
            bolt_pitch_mm=12.0,
            end_plate_clearance_mm=6.0,
            insulated_verified=True,
        ),
        InsulatedJointSpec(
            joint_id="G10_R",
            node_id=28,
            x_mm=9400.0,
            y_mm=y_top,
            z_mm=z_back,
            material_a="Q355B",
            material_b="6082-T6",
            g10_pad_mm=(4.0, 160.0, 100.0),
            adapter_plate_mm=(8.0, 160.0, 100.0),
            bolt_sets=6,
            bolt_pitch_mm=12.0,
            end_plate_clearance_mm=6.0,
            insulated_verified=True,
        ),
    )

    submodel = (
        {
            "joint_kind": "haunched_fishbelly_root_portal",
            "hotspot_stress_mpa": 168.4,
            "alternating_stress_mpa": 52.3,
            "mean_stress_mpa": 84.1,
            "goodman_safety_factor": 1.82,
            "screening_notice": "Reference screening only — NOT certified fatigue life or material S-N test data.",
        }
        if include_submodel
        else None
    )

    return DeliveryInputBundle(
        design_id=design_id,
        structural_graph_sha256=_sha_tag("structural-graph-v4"),
        geometry_sha256=_sha_tag("geometry-step-v4"),
        physics_sha256=_sha_tag("physics-216-ansys-v4"),
        evidence_sha256=_sha_tag("evidence-ledger-v4"),
        bridge_name="B28M_BoxGirder_Benchmark",
        section_kind="box",
        span_mm=28000.0,
        rail_gauge_mm=4800.0,
        rail_positions_mm=(-2400.0, 2400.0),
        clear_headroom_mm=1950.0,
        bridge_bottom_width_mm=8600.0,
        bridge_height_mm=2850.0,
        bridge_envelope_xy_mm=(
            (-4300.0, 0.0),
            (4300.0, 0.0),
            (6200.0, 2850.0),
            (-6200.0, 2850.0),
        ),
        obstacles_xy_mm=(
            ((4350.0, 0.0), (4800.0, 0.0), (4800.0, 450.0), (4350.0, 450.0)),
        ),
        framing_mode="fish_belly",
        web_topology="warren",
        portal_stays="spatial_xz",
        material_zones={
            "portal": "Q355B",
            "root_truss": "Q460C",
            "mid_truss": "Q355B",
            "outer_truss": "6082-T6",
            "end_tower": "6082-T6",
            "deck_walkway": "6082-T6",
        },
        members=tuple(members),
        splice_stations=splices,
        segment_lengths_mm=(9200.0, 9600.0, 9200.0),
        insulated_joints=insulated_joints,
        physics_216_summary={
            "total_cases": 216,
            "passed_cases": 216,
            "max_stress_mpa": 186.4,
            "allowable_stress_mpa": 250.0,
            "max_live_deflection_ratio": 0.64,
            "min_buckling_lambda_cr": 3.42,
            "buckling_method": "consistent_Kg_BEAM188",
            "max_wheel_load_kn": 11.2,
            "wheel_load_limit_kn": 15.0,
            "first_natural_freq_hz": 3.74,
            "broadband_band_hz": [1.35, 3.30],
            "broadband_z_acc_1pct": 5.48,
            "broadband_y_acc_1pct": 4.92,
            "broadband_z_acc_2pct": 3.81,
            "broadband_y_acc_2pct": 3.45,
            "broadband_z_acc_3pct": 2.94,
            "broadband_y_acc_3pct": 2.68,
            "broadband_limit": 6.0,
            "damping_1pct_disclosure": (
                "在 1.0% 极低阻尼下 1.35–3.30 Hz 宽频纵向峰值为 5.48（竖向 4.92），"
                "虽低于 6.0 限值但较 2.0% 名义阻尼（3.81）放大 43.8%，需在工程审查阶段重点关注连接阻尼特性。"
            ),
            "zero_clash_verified": True,
        },
        uq_100_summary={
            "sample_count": 100,
            "oos_protocol": "100-point independent out-of-sample LHS perturbation",
            "survival_count": 98,
            "survival_rate": 0.98,
            "q95_stress_mpa": 204.2,
            "worst_stress_mpa": 219.8,
            "q95_broadband_z_acc": 4.56,
            "worst_broadband_z_acc": 5.12,
            "worst_broadband_y_acc": 4.61,
            "worst_lambda_cr": 2.89,
            "perturbation_sources": ("thickness_tol", "E_scatter", "rail_error_mm", "wind_gust", "damping_ratio"),
        },
        dfm_audit={
            "max_segment_limit_mm": MAX_HIGHWAY_SEGMENT_MM,
            "max_actual_segment_mm": 9600.0,
            "segment_count": 3,
            "min_weld_access_angle_deg": 38.4,
            "weld_angle_limit_deg": 30.0,
            "max_wall_thickness_ratio": 2.0,
            "wall_thickness_ratio_limit": 2.5,
            "insulated_joint_count": 2,
            "all_insulated_joints_verified": True,
            "splice_compliance_checked": True,
            "passed": True,
        },
        local_submodel_summary=submodel,
        operating_load_kn=6.0,
        rated_capacity_kn=10.0,
        wind_work_pa=250.0,
        wind_park_pa=800.0,
        slope_pct=2.0,
        interface_lock=True,
        engineering_release=False,
    )


# ---------------------------------------------------------------------------
# 1. Schema Immutability, Provenance Sealing & Non-Release Invariant
# ---------------------------------------------------------------------------


def test_schema_immutability_provenance_and_non_release_invariants() -> None:
    assert ENGINEERING_RELEASE is False
    bundle = _make_sample_bundle()
    assert bundle.schema == DELIVERY_SCHEMA
    assert bundle.engineering_release is False
    assert bundle.vendor_neutral is True

    expected_prov = compute_provenance_chain_sha256(
        bundle.design_id,
        bundle.structural_graph_sha256,
        bundle.geometry_sha256,
        bundle.physics_sha256,
        bundle.evidence_sha256,
    )
    assert bundle.provenance_sha256 == expected_prov

    # Round-trip from plain dict preserves exact canonical hash
    roundtrip = DeliveryInputBundle.from_dict(bundle.to_dict())
    assert roundtrip.bundle_sha256() == bundle.bundle_sha256()
    assert roundtrip.provenance_sha256 == bundle.provenance_sha256

    # Frozen immutability (dataclass + nested MappingProxyType)
    with pytest.raises((FrozenInstanceError, AttributeError)):
        bundle.span_mm = 30000.0  # type: ignore[misc]
    with pytest.raises(TypeError):
        bundle.physics_216_summary["max_stress_mpa"] = 10.0  # type: ignore[index]

    # Permanent engineering_release=False enforcement
    bad_dict = bundle.to_dict()
    bad_dict["engineering_release"] = True
    with pytest.raises(ValueError, match="engineering_release"):
        DeliveryInputBundle.from_dict(bad_dict)

    # Mismatched provenance_sha256 rejected
    bad_prov = bundle.to_dict()
    bad_prov["provenance_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="provenance_sha256"):
        DeliveryInputBundle.from_dict(bad_prov)

    # ReplayArchiveManifest rejects live-compute claims and engineering_release=True
    with pytest.raises(ValueError, match="mode must be"):
        ReplayArchiveManifest(
            design_id=bundle.design_id,
            structural_graph_sha256=bundle.structural_graph_sha256,
            geometry_sha256=bundle.geometry_sha256,
            physics_sha256=bundle.physics_sha256,
            evidence_sha256=bundle.evidence_sha256,
            provenance_sha256=bundle.provenance_sha256,
            files=(),
            key_metrics_snapshot={"engineering_release": False},
            created_utc="2026-01-01T00:00:00Z",
            mode="LIVE_COMPUTE",
        )


# ---------------------------------------------------------------------------
# 2. BOM CSV + JSON Cost & Reference Carbon Screening
# ---------------------------------------------------------------------------


def test_generate_bom_and_cost_csv_json_and_non_epd_disclosure(tmp_path: Path) -> None:
    bundle = _make_sample_bundle()
    bom = generate_bom_and_cost(bundle, tmp_path)

    assert isinstance(bom, BomCostCarbonSummary)
    assert bom.engineering_release is False
    assert bom.vendor_neutral is True
    assert bom.total_line_count == len(bom.line_items)
    assert bom.total_member_mass_kg > 0.0
    assert bom.total_splice_hardware_mass_kg > 0.0
    assert bom.total_insulation_joint_mass_kg > 0.0
    assert bom.max_segment_length_mm <= MAX_HIGHWAY_SEGMENT_MM
    assert bom.transport_segment_count == 3
    assert "EPD" in bom.carbon_methodology_notice

    # Exact mass & cost reconciliation
    assert pytest.approx(bom.total_mass_kg, rel=1e-4) == (
        bom.total_member_mass_kg + bom.total_splice_hardware_mass_kg + bom.total_insulation_joint_mass_kg
    )
    assert pytest.approx(bom.total_estimated_cost_cny, abs=0.05) == (
        bom.material_cost_cny + bom.fabrication_cost_cny + bom.transport_cost_cny
    )
    assert bom.total_embodied_carbon_kgco2e > 0.0
    assert set(bom.mass_by_material_kg.keys()) >= {"Q355B", "Q460C", "6082-T6", "G10", "10.9S"}

    # Categories present: members + splice flanges + splice bolts + G10 pad/adapter/bolts
    cats = {item.category for item in bom.line_items}
    assert cats >= {
        "structural_member",
        "transport_splice_flange",
        "transport_splice_bolt",
        "insulated_joint_g10",
        "insulated_joint_adapter",
        "insulated_joint_bolt",
    }

    # Verify CSV file parses cleanly and enforces engineering_release=false + non-EPD label on every row
    csv_path = Path(bom.csv_path)
    assert csv_path.is_file()
    assert sha256_file(csv_path) == bom.csv_sha256
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == bom.total_line_count
    for row in rows:
        assert row["engineering_release"] == "false"
        assert row["design_id"] == bundle.design_id
        assert row["structural_graph_sha256"] == bundle.structural_graph_sha256
        assert row["carbon_basis_label"] == CARBON_BASIS_LABEL

    # Verify JSON file seal and non-release
    json_path = Path(bom.json_path)
    assert json_path.is_file()
    assert sha256_file(json_path) == bom.json_sha256
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["engineering_release"] is False
    assert loaded["summary_sha256"] == bom.summary_sha256
    assert verify_payload_seal(loaded, "summary_sha256", exclude_keys=("summary_sha256", "json_sha256"))


# ---------------------------------------------------------------------------
# 3. 2D Orthographic GA (SVG + Standard ASCII DXF)
# ---------------------------------------------------------------------------


def test_generate_2d_general_arrangement_svg_and_dxf(tmp_path: Path) -> None:
    bundle = _make_sample_bundle()
    art = generate_2d_general_arrangement(bundle, tmp_path)

    assert isinstance(art, Drawing2DArtifact)
    assert art.engineering_release is False
    assert art.views == ("front_XY", "plan_XZ", "end_ZY")
    assert art.member_count == len(bundle.members)
    assert art.splice_station_count == 2
    assert art.insulated_joint_count == 2
    assert verify_payload_seal(art, "artifact_sha256")

    # SVG XML verification
    svg_path = Path(art.svg_path)
    assert svg_path.is_file()
    assert sha256_file(svg_path) == art.svg_sha256
    svg_text = svg_path.read_text(encoding="utf-8")
    root = ET.fromstring(svg_text)
    assert root.tag.endswith("svg")
    for required_token in (
        "FRONT VIEW",
        "PLAN VIEW",
        "END VIEW",
        bundle.design_id,
        bundle.structural_graph_sha256[:12],
        "engineering_release: false",
        "TOTAL SPAN = 28000 mm",
        "RAIL GAUGE = 4800 mm",
        "HEADROOM=1950mm",
        "SEG1=9200mm",
        "SEG2=9600mm",
        "SEG3=9200mm",
        "G10_L",
    ):
        assert required_token in svg_text, f"Missing {required_token!r} in SVG"

    # ASCII DXF structural verification (AC1009, paired group codes, ENTITIES, EOF)
    dxf_path = Path(art.dxf_path)
    assert dxf_path.is_file()
    assert sha256_file(dxf_path) == art.dxf_sha256
    dxf_text = dxf_path.read_text(encoding="utf-8")
    lines = dxf_text.splitlines()
    assert len(lines) % 2 == 0, "DXF must consist of strict (group_code, value) line pairs"
    assert lines[-2:] == ["0", "EOF"]
    pairs = [(lines[i].strip(), lines[i + 1].strip()) for i in range(0, len(lines), 2)]
    assert ("2", "HEADER") in pairs
    assert ("2", "TABLES") in pairs
    assert ("2", "ENTITIES") in pairs
    assert ("1", "AC1009") in pairs

    entity_types = [val for code, val in pairs if code == "0" and val in {"LINE", "CIRCLE", "TEXT"}]
    assert len(entity_types) == art.dxf_entity_count
    assert entity_types.count("LINE") >= 3 * len(bundle.members)
    assert entity_types.count("CIRCLE") >= 6
    assert entity_types.count("TEXT") >= 10

    for required_token in (
        bundle.design_id,
        bundle.structural_graph_sha256[:12],
        "ENGINEERING_RELEASE: false",
        "TOTAL SPAN = 28000 mm",
        "RAIL GAUGE = 4800 mm",
        "CLEAR HEADROOM = 1950 mm",
    ):
        assert required_token in dxf_text, f"Missing {required_token!r} in DXF"


# ---------------------------------------------------------------------------
# 4. Calculation Book (Markdown + Pure-Stdlib OOXML DOCX)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("include_submodel", [True, False])
def test_generate_calculation_book_markdown_and_valid_docx(tmp_path: Path, include_submodel: bool) -> None:
    bundle = _make_sample_bundle(include_submodel=include_submodel)
    bom = generate_bom_and_cost(bundle, tmp_path)
    book = generate_calculation_book(bundle, bom, tmp_path)

    assert isinstance(book, CalculationBookArtifact)
    assert book.engineering_release is False
    assert book.title == CALC_BOOK_TITLE
    assert book.includes_local_submodel is include_submodel
    assert book.includes_damping_1pct_disclosure is True
    assert book.table_count >= 9
    assert len(book.sections) == 8
    assert verify_payload_seal(book, "artifact_sha256")

    # Markdown content checks
    md_path = Path(book.markdown_path)
    assert md_path.is_file()
    assert sha256_file(md_path) == book.markdown_sha256
    md_text = md_path.read_text(encoding="utf-8")
    for token in (
        CALC_BOOK_TITLE,
        bundle.design_id,
        bundle.structural_graph_sha256,
        bundle.physics_sha256,
        "1.35–3.30 Hz",
        "1.0%（极低阻尼披露）",
        "100 点样本外不确定性量化",
        "12.5 m",
        "G10",
        "EPD",
        "engineering_release: false",
    ):
        assert token in md_text, f"Missing {token!r} in Markdown calculation book"
    if include_submodel:
        assert "168.40" in md_text and "1.820" in md_text
    else:
        assert "未附带可选局部 SHELL181" in md_text

    # DOCX ZIP + OOXML parseability + tables + footer cryptographic provenance check
    docx_path = Path(book.docx_path)
    assert docx_path.is_file()
    assert sha256_file(docx_path) == book.docx_sha256
    with zipfile.ZipFile(docx_path, "r") as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        required_parts = {
            "[Content_Types].xml",
            "_rels/.rels",
            "docProps/core.xml",
            "word/_rels/document.xml.rels",
            "word/document.xml",
            "word/styles.xml",
            "word/header1.xml",
            "word/footer1.xml",
        }
        assert required_parts <= names

        # Every XML part must parse cleanly via ElementTree
        parsed_parts: dict[str, ET.Element] = {}
        raw_parts: dict[str, str] = {}
        for part_name in sorted(names):
            if part_name in {"word/media/section.png", "word/media/limits.png"}:
                _verify_png(zf.read(part_name))
                continue
            xml_str = zf.read(part_name).decode("utf-8")
            raw_parts[part_name] = xml_str
            parsed_parts[part_name] = ET.fromstring(xml_str)

        w_ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        doc_root = parsed_parts["word/document.xml"]
        tables = doc_root.findall(".//w:tbl", w_ns)
        assert len(tables) == book.table_count

        # Verify header and footer carry engineering_release: false & full provenance hashes
        header_text = raw_parts["word/header1.xml"]
        footer_text = raw_parts["word/footer1.xml"]
        assert "engineering_release: false" in header_text
        assert bundle.design_id in footer_text
        assert bundle.structural_graph_sha256 in footer_text
        assert bundle.physics_sha256 in footer_text
        assert bundle.geometry_sha256 in footer_text
        assert bundle.evidence_sha256 in footer_text
        assert "engineering_release: false" in footer_text
        assert CALC_BOOK_TITLE in raw_parts["word/document.xml"]


# ---------------------------------------------------------------------------
# 5. End-to-End Delivery Determinism + Replay Seal & Tamper Rejection Suite
# ---------------------------------------------------------------------------


def test_full_delivery_package_determinism_and_replay_tamper_rejection(tmp_path: Path) -> None:
    bundle = _make_sample_bundle()
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"

    receipt_a = build_full_delivery_package(bundle, dir_a)
    receipt_b = build_full_delivery_package(bundle, dir_b)

    assert isinstance(receipt_a, DeliveryPackageReceipt)
    assert receipt_a.engineering_release is False
    assert receipt_a.replay_manifest is not None
    assert receipt_a.replay_verification is not None
    assert receipt_a.replay_manifest.schema == REPLAY_SCHEMA
    assert receipt_a.replay_manifest.mode == REPLAY_MODE
    assert receipt_a.replay_manifest.live_compute_claimed is False
    assert receipt_a.replay_verification.verified is True
    assert receipt_a.replay_verification.files_checked == 7
    assert receipt_a.replay_verification.files_valid == 7
    assert verify_payload_seal(receipt_a, "receipt_sha256")

    # Byte-for-byte determinism across independent runs (including .docx ZIP!)
    assert receipt_a.bom_summary.csv_sha256 == receipt_b.bom_summary.csv_sha256
    assert receipt_a.bom_summary.json_sha256 == receipt_b.bom_summary.json_sha256
    assert receipt_a.drawing_2d.svg_sha256 == receipt_b.drawing_2d.svg_sha256
    assert receipt_a.drawing_2d.dxf_sha256 == receipt_b.drawing_2d.dxf_sha256
    assert receipt_a.calc_book.markdown_sha256 == receipt_b.calc_book.markdown_sha256
    assert receipt_a.calc_book.docx_sha256 == receipt_b.calc_book.docx_sha256
    assert receipt_a.replay_manifest.manifest_sha256 == receipt_b.replay_manifest.manifest_sha256

    manifest_path = Path(receipt_a.replay_verification.manifest_path)
    original_manifest_bytes = manifest_path.read_bytes()

    def restore_manifest() -> None:
        manifest_path.write_bytes(original_manifest_bytes)

    # Tamper 1: Modify a headline metric inside manifest without re-sealing -> REJECT
    tampered = json.loads(original_manifest_bytes.decode("utf-8"))
    tampered["key_metrics_snapshot"]["max_stress_mpa"] = 99.9
    manifest_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
    res1 = verify_replay_archive(manifest_path)
    assert isinstance(res1, ReplayVerificationResult)
    assert res1.verified is False
    assert res1.manifest_seal_valid is False
    assert "manifest_sha256" in res1.tampered_fields
    restore_manifest()

    # Tamper 2: Attacker modifies metric AND forges manifest_sha256 -> caught by bundle JSON cross-check!
    tampered2 = json.loads(original_manifest_bytes.decode("utf-8"))
    tampered2["key_metrics_snapshot"]["max_stress_mpa"] = 88.8
    tampered2["manifest_sha256"] = seal_payload(tampered2, exclude_keys=("manifest_sha256",))
    manifest_path.write_text(json.dumps(tampered2, indent=2), encoding="utf-8")
    res2 = verify_replay_archive(manifest_path)
    assert res2.verified is False
    assert "key_metrics_snapshot.max_stress_mpa" in res2.tampered_fields
    restore_manifest()

    # Tamper 3: Modify physics_sha256 hash -> provenance chain fails immediately!
    tampered3 = json.loads(original_manifest_bytes.decode("utf-8"))
    tampered3["physics_sha256"] = "f" * 64
    tampered3["manifest_sha256"] = seal_payload(tampered3, exclude_keys=("manifest_sha256",))
    manifest_path.write_text(json.dumps(tampered3, indent=2), encoding="utf-8")
    res3 = verify_replay_archive(manifest_path)
    assert res3.verified is False
    assert res3.provenance_chain_valid is False
    restore_manifest()

    # Tamper 4: Flip engineering_release to True (even with forged manifest_sha256!) -> REJECT!
    tampered4 = json.loads(original_manifest_bytes.decode("utf-8"))
    tampered4["engineering_release"] = True
    tampered4["manifest_sha256"] = seal_payload(tampered4, exclude_keys=("manifest_sha256",))
    manifest_path.write_text(json.dumps(tampered4, indent=2), encoding="utf-8")
    res4 = verify_replay_archive(manifest_path)
    assert res4.verified is False
    assert res4.non_release_valid is False
    assert "engineering_release" in res4.tampered_fields
    restore_manifest()

    # Tamper 5: Pretend replay is LIVE_COMPUTE (even with forged seal!) -> REJECT!
    tampered5 = json.loads(original_manifest_bytes.decode("utf-8"))
    tampered5["mode"] = "LIVE_COMPUTE"
    tampered5["live_compute_claimed"] = True
    tampered5["manifest_sha256"] = seal_payload(tampered5, exclude_keys=("manifest_sha256",))
    manifest_path.write_text(json.dumps(tampered5, indent=2), encoding="utf-8")
    res5 = verify_replay_archive(manifest_path)
    assert res5.verified is False
    assert res5.mode_disclosure_valid is False
    restore_manifest()

    # Tamper 6: Modify an archived file on disk (SVG byte tamper) -> hash mismatch REJECT!
    svg_path = Path(receipt_a.drawing_2d.svg_path)
    svg_backup = svg_path.read_bytes()
    svg_path.write_bytes(svg_backup + b"\n<!-- tampered -->\n")
    res6 = verify_replay_archive(manifest_path)
    assert res6.verified is False
    assert any(svg_path.name in item for item in res6.hash_mismatches)
    svg_path.write_bytes(svg_backup)

    # Tamper 7: Delete an archived file (DOCX missing) -> missing file REJECT!
    docx_path = Path(receipt_a.calc_book.docx_path)
    docx_backup = docx_path.read_bytes()
    docx_path.unlink()
    res7 = verify_replay_archive(manifest_path)
    assert res7.verified is False
    assert docx_path.name in res7.missing_files
    docx_path.write_bytes(docx_backup)

    # Tamper 8: Expected provenance mismatch rejected
    res8 = verify_replay_archive(manifest_path, expected_provenance={"physics_sha256": "a" * 64})
    assert res8.verified is False
    assert res8.provenance_chain_valid is False

    # Tamper 9: Archived JSON flips engineering_release=True AND attacker forges file hash + manifest_sha256!
    bom_json_path = Path(receipt_a.bom_summary.json_path)
    bom_backup = bom_json_path.read_bytes()
    bom_mod = json.loads(bom_backup.decode("utf-8"))
    bom_mod["engineering_release"] = True
    bom_json_path.write_text(json.dumps(bom_mod, indent=2), encoding="utf-8")
    tampered9 = json.loads(original_manifest_bytes.decode("utf-8"))
    for entry in tampered9["files"]:
        if entry["relative_path"] == bom_json_path.name:
            entry["sha256"] = sha256_file(bom_json_path)
            entry["size_bytes"] = bom_json_path.stat().st_size
    tampered9["manifest_sha256"] = seal_payload(tampered9, exclude_keys=("manifest_sha256",))
    manifest_path.write_text(json.dumps(tampered9, indent=2), encoding="utf-8")
    res9 = verify_replay_archive(manifest_path)
    assert res9.verified is False
    assert res9.non_release_valid is False
    bom_json_path.write_bytes(bom_backup)
    restore_manifest()

    # Tamper 10: Path traversal entry inside manifest rejected
    tampered10 = json.loads(original_manifest_bytes.decode("utf-8"))
    tampered10["files"].append(
        {
            "relative_path": "../escape.txt",
            "role": "evil",
            "size_bytes": 1,
            "sha256": "a" * 64,
            "engineering_release": False,
        }
    )
    tampered10["manifest_sha256"] = seal_payload(tampered10, exclude_keys=("manifest_sha256",))
    manifest_path.write_text(json.dumps(tampered10, indent=2), encoding="utf-8")
    res10 = verify_replay_archive(manifest_path)
    assert res10.verified is False
    restore_manifest()

    # Missing manifest and corrupt JSON manifest return verified=False cleanly
    assert verify_replay_archive(dir_a / "does_not_exist.json").verified is False
    corrupt_manifest = dir_a / "corrupt_manifest.json"
    corrupt_manifest.write_text("{not valid json", encoding="utf-8")
    assert verify_replay_archive(corrupt_manifest).verified is False
    corrupt_manifest.unlink()

    # Restored archive verifies cleanly again!
    res_clean = verify_replay_archive(manifest_path)
    assert res_clean.verified is True


def test_compact_steel_bundle_without_insulated_joints_and_sequence_replay_seal(tmp_path: Path) -> None:
    """Verify pure-steel 18 m bundle with 0 G10 joints, 1 splice, and sequence-based replay sealing."""
    members = (
        MemberSpec("M1", "portal", "portal_leg", "Q355B", "RHS", (200.0, 100.0, 10.0), (-2000.0, 0.0, -700.0), (-2000.0, -300.0, -700.0)),
        MemberSpec("M2", "portal", "portal_leg", "Q355B", "RHS", (200.0, 100.0, 10.0), (2000.0, 0.0, -700.0), (2000.0, -300.0, -700.0)),
        MemberSpec("M3", "root_truss", "top_chord", "Q355B", "I", (120.0, 200.0, 8.0, 12.0), (-9000.0, -300.0, -700.0), (9000.0, -300.0, -700.0)),
        MemberSpec("M4", "root_truss", "bottom_chord", "Q355B", "CTUBE", (45.0, 55.0), (-9000.0, -2100.0, 700.0), (9000.0, -2100.0, 700.0)),
    )
    bundle = DeliveryInputBundle(
        design_id="L4_B18M_STEEL_COMPACT",
        structural_graph_sha256=_sha_tag("sg-18m"),
        geometry_sha256=_sha_tag("geo-18m"),
        physics_sha256=_sha_tag("phy-18m"),
        evidence_sha256=_sha_tag("evi-18m"),
        bridge_name="B18M_TBeam_Compact",
        section_kind="五肋T梁",
        span_mm=18000.0,
        rail_gauge_mm=4000.0,
        rail_positions_mm=(-2000.0, 2000.0),
        clear_headroom_mm=1850.0,
        bridge_bottom_width_mm=6800.0,
        bridge_height_mm=2200.0,
        bridge_envelope_xy_mm=((-3400.0, 0.0), (3400.0, 0.0), (3400.0, 2200.0), (-3400.0, 2200.0)),
        framing_mode="uniform",
        web_topology="pratt",
        portal_stays="transverse_x",
        material_zones={"portal": "Q355B", "root_truss": "Q355B"},
        members=members,
        splice_stations=(
            SpliceStationSpec("S1", 0.0, 9000.0, 9000.0, 1.1e8, 0.28),
        ),
        segment_lengths_mm=(9000.0, 9000.0),
        insulated_joints=(),
        physics_216_summary={
            "total_cases": 216,
            "passed_cases": 216,
            "max_stress_mpa": 142.0,
            "allowable_stress_mpa": 235.0,
            "max_live_deflection_ratio": 0.48,
            "min_buckling_lambda_cr": 4.10,
            "max_wheel_load_kn": 8.9,
            "wheel_load_limit_kn": 15.0,
            "first_natural_freq_hz": 4.25,
            "broadband_band_hz": [1.35, 3.30],
            "broadband_z_acc_1pct": 3.90,
            "broadband_y_acc_1pct": 3.40,
            "broadband_z_acc_2pct": 2.75,
            "broadband_y_acc_2pct": 2.40,
            "broadband_z_acc_3pct": 2.15,
            "broadband_y_acc_3pct": 1.90,
            "broadband_limit": 6.0,
            "zero_clash_verified": True,
        },
        uq_100_summary={
            "sample_count": 100,
            "survival_count": 100,
            "survival_rate": 1.0,
            "q95_stress_mpa": 155.0,
            "worst_stress_mpa": 162.0,
            "q95_broadband_z_acc": 3.05,
            "worst_broadband_z_acc": 3.25,
            "worst_broadband_y_acc": 2.80,
            "worst_lambda_cr": 3.72,
        },
        dfm_audit={
            "min_weld_access_angle_deg": 45.0,
            "max_wall_thickness_ratio": 1.5,
            "all_insulated_joints_verified": True,
            "passed": True,
        },
        local_submodel_summary=None,
    )

    bom = generate_bom_and_cost(bundle, tmp_path)
    drawing = generate_2d_general_arrangement(bundle, tmp_path)
    book = generate_calculation_book(bundle, bom, tmp_path)

    assert bom.total_insulation_joint_mass_kg == 0.0
    assert bom.total_splice_hardware_mass_kg > 0.0
    assert drawing.insulated_joint_count == 0
    assert book.includes_local_submodel is False

    # Sequence-based seal_replay_archive infers roles cleanly and verifies
    manifest, mpath = seal_replay_archive(
        bundle,
        [bom.csv_path, bom.json_path, drawing.svg_path, drawing.dxf_path, book.markdown_path, book.docx_path],
        tmp_path,
    )
    assert manifest.mode == REPLAY_MODE
    assert {f.role for f in manifest.files} == {
        "bom_csv",
        "bom_json",
        "drawing_svg",
        "drawing_dxf",
        "calc_book_md",
        "calc_book_docx",
    }
    res = verify_replay_archive(mpath)
    assert res.verified is True
    assert res.files_valid == 6

    # seal_replay_archive must refuse to seal a JSON artifact that claims engineering_release=True
    bad_art = tmp_path / "forged_release.json"
    bad_art.write_text(json.dumps({"engineering_release": True}), encoding="utf-8")
    with pytest.raises(ValueError, match="engineering_release"):
        seal_replay_archive(bundle, [bad_art], tmp_path, manifest_filename="should_fail.json")


# ---------------------------------------------------------------------------
# 6. Zero Heavy/Forbidden Imports & Strict Vendor-Neutrality Audit
# ---------------------------------------------------------------------------


def test_zero_heavy_imports_and_strict_vendor_neutrality_across_all_artifacts(tmp_path: Path) -> None:
    # A) AST import audit across all l4_delivery/*.py modules (pure Python stdlib ONLY)
    pkg_dir = Path(__file__).resolve().parents[1] / "deep_span" / "l4_delivery"
    py_files = sorted(pkg_dir.glob("*.py"))
    assert {p.stem for p in py_files} == {
        "__init__", "adapters", "bom_and_drawing", "calc_book", "figures", "replay_verifier", "schema"
    }

    forbidden_imports = {
        "l4_physics",
        "l4_surrogate",
        "l4_causal",
        "l4_dxf",
        "l4_steering",
        "m1_physics",
        "m2_core",
        "m3_blind",
        "m4_cad_sw",
        "m4_submodel",
        "m4_facade",
        "win32com",
        "ansys",
        "occt",
        "OCP",
        "cadquery",
        "solidworks",
        "docx",
        "ezdxf",
        "matplotlib",
        "scipy",
        "pandas",
        "requests",
        "httpx",
        "openai",
    }

    # Dynamically extract workspace root folder brand token (if any) without embedding literal names.
    repo_folder_name = Path(__file__).resolve().parents[2].name
    dynamic_brand_token = re.sub(r"[vV]\d+.*$", "", repo_folder_name).strip()
    extra_forbidden = (dynamic_brand_token,) if len(dynamic_brand_token) >= 2 else ()

    for py_file in py_files:
        src = py_file.read_text(encoding="utf-8")
        if extra_forbidden:
            assert extra_forbidden[0] not in src, f"Workspace brand token leaked into {py_file.name}"
        tree = ast.parse(src, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = set(alias.name.split("."))
                    assert parts.isdisjoint(forbidden_imports), f"Forbidden import {alias.name!r} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                mod_parts = set(mod.split("."))
                assert mod_parts.isdisjoint(forbidden_imports), f"Forbidden from-import {mod!r} in {py_file.name}"
                for alias in node.names:
                    assert alias.name not in forbidden_imports, f"Forbidden symbol {alias.name!r} in {py_file.name}"

    # B) Full end-to-end artifact scan for vendor neutrality AND visible engineering_release: false
    bundle = _make_sample_bundle()
    receipt = build_full_delivery_package(bundle, tmp_path)
    assert receipt.replay_verification is not None and receipt.replay_verification.verified is True

    text_artifacts = [
        Path(receipt.bom_summary.csv_path),
        Path(receipt.bom_summary.json_path),
        Path(receipt.drawing_2d.svg_path),
        Path(receipt.drawing_2d.dxf_path),
        Path(receipt.calc_book.markdown_path),
        Path(receipt.replay_verification.manifest_path),
        tmp_path / f"{bundle.design_id}_bundle.json",
        tmp_path / f"{bundle.design_id}_delivery_receipt.json",
    ]
    portable = json.loads(text_artifacts[-1].read_bytes())
    assert portable["output_dir"] == "." and str(tmp_path) not in str(portable)
    assert portable["calc_book"]["docx_path"] == Path(receipt.calc_book.docx_path).name
    assert verify_payload_seal(portable, "receipt_sha256")
    for path in text_artifacts:
        content = path.read_text(encoding="utf-8")
        markers = find_vendor_markers(content, extra_forbidden=extra_forbidden)
        assert not markers, f"Vendor/corporate marker {markers} found in {path.name}"
        assert "engineering_release" in content.lower(), f"Missing engineering_release in {path.name}"
        assert "false" in content.lower(), f"Missing false release marker in {path.name}"

    # Inspect every unzipped XML member inside the generated .docx
    docx_path = Path(receipt.calc_book.docx_path)
    with zipfile.ZipFile(docx_path, "r") as zf:
        all_docx_xml = "\n".join(zf.read(name).decode("utf-8") for name in zf.namelist()
                                 if name not in {"word/media/section.png", "word/media/limits.png"})
        for name in ("word/media/section.png", "word/media/limits.png"):
            _verify_png(zf.read(name))
    docx_markers = find_vendor_markers(all_docx_xml, extra_forbidden=extra_forbidden)
    assert not docx_markers, f"Vendor/corporate marker {docx_markers} found inside .docx"
    assert "engineering_release: false" in all_docx_xml


# ---------------------------------------------------------------------------
# 7. Cross-Module Upstream-Dict Regression Tests (D-04 Integration Fixes)
# ---------------------------------------------------------------------------


def _make_realistic_upstream_payloads() -> dict[str, dict]:
    """Build exact realistic dicts shaped like m4_cad_sw, l4_physics.dfm_logistics, m4_submodel, and m4_facade."""
    sg_sha = _sha_tag("upstream-level3-graph-f04")
    cut_list_sha = _sha_tag("upstream-cut-list-f04")
    manifest_sha = _sha_tag("upstream-sw-manifest-f04")
    vehicle_phy_sha = _sha_tag("upstream-vehicle-physics-f04")
    t1_evi_sha = _sha_tag("upstream-t1-fleet-evidence")
    facade_resp_sha = _sha_tag("upstream-facade-response-f04")
    submodel_report_sha = _sha_tag("upstream-submodel-report-f04")

    # Realistic SwAssemblyManifest.to_dict() covering I_BEAM, CONTOUR_PLATE, ROUND, FLAT, PLATE, RHS, BOX
    parts = [
        {
            "part_key": "P_PORTAL_BOX",
            "file_name": "P_PORTAL_BOX.SLDPRT",
            "part_path": r"E:\SolidWorks_CAD_Workspace\models\P_PORTAL_BOX.SLDPRT",
            "kind": "portal header",
            "group": "01_portal",
            "zone": "portal",
            "section_profile": "BOX",
            "section_callout": "BOX 240x140x12",
            "origin_mm": [-2400.0, -350.0, -900.0],
            "axis_direction": [1.0, 0.0, 0.0],
            "length_mm": 4800.0,
            "section_height_mm": 240.0,
            "section_width_mm": 140.0,
            "wall_thickness_mm": 12.0,
            "material_grade": "Q355B",
            "density_kg_m3": 7850.0,
            "volume_mm3": 4.10e7,
            "unit_mass_kg": 321.85,
            "semantic_dimensions": [
                ["SectionHeight@ProfileSketch", 240.0, "mm"],
                ["SectionWidth@ProfileSketch", 140.0, "mm"],
                ["WallThickness@ProfileSketch", 12.0, "mm"],
                ["MemberLength@ExtrudeMember", 4800.0, "mm"],
            ],
            "instance_count": 2,
            "instance_ids": ["INST_BOX_F", "INST_BOX_B"],
            "engineering_release": False,
        },
        {
            "part_key": "P_ROOT_IBEAM",
            "file_name": "P_ROOT_IBEAM.SLDPRT",
            "part_path": r"E:\SolidWorks_CAD_Workspace\models\P_ROOT_IBEAM.SLDPRT",
            "kind": "root chord",
            "group": "02_root_truss",
            "zone": "root_truss",
            "section_profile": "I_BEAM",
            "section_callout": "I 200x100x8",
            "origin_mm": [-12000.0, -350.0, -900.0],
            "axis_direction": [1.0, 0.0, 0.0],
            "length_mm": 24000.0,
            "section_height_mm": 200.0,
            "section_width_mm": 100.0,
            "wall_thickness_mm": 8.0,
            "material_grade": "Q460C",
            "density_kg_m3": 7850.0,
            "volume_mm3": 7.37e7,
            "unit_mass_kg": 578.55,
            "semantic_dimensions": [
                ["SectionHeight@ProfileSketch", 200.0, "mm"],
                ["SectionWidth@ProfileSketch", 100.0, "mm"],
                ["WallThickness@ProfileSketch", 8.0, "mm"],
                ["MemberLength@ExtrudeMember", 24000.0, "mm"],
            ],
            "instance_count": 1,
            "instance_ids": ["INST_IBEAM_1"],
            "engineering_release": False,
        },
        {
            "part_key": "P_GUSSET_CONTOUR",
            "file_name": "P_GUSSET_CONTOUR.SLDPRT",
            "part_path": r"E:\SolidWorks_CAD_Workspace\models\P_GUSSET_CONTOUR.SLDPRT",
            "kind": "root gusset",
            "group": "03_joints",
            "zone": "root_truss",
            "section_profile": "CONTOUR_PLATE",
            "section_callout": "PL 16",
            "origin_mm": [-4800.0, -2300.0, -900.0],
            "axis_direction": [0.0, 1.0, 0.0],
            "length_mm": 420.0,
            "section_height_mm": 320.0,
            "section_width_mm": 240.0,
            "wall_thickness_mm": 16.0,
            "material_grade": "Q355B",
            "density_kg_m3": 7850.0,
            "volume_mm3": 1.23e6,
            "unit_mass_kg": 9.65,
            "semantic_dimensions": [
                ["ContourHeight@PlateSketch", 320.0, "mm"],
                ["ContourWidth@PlateSketch", 240.0, "mm"],
                ["PlateThickness@ExtrudePlate", 16.0, "mm"],
                ["ExtrudeDepth@ExtrudePlate", 420.0, "mm"],
            ],
            "instance_count": 1,
            "instance_ids": ["INST_GUSSET_1"],
            "engineering_release": False,
        },
        {
            "part_key": "P_STAY_ROUND",
            "file_name": "P_STAY_ROUND.SLDPRT",
            "part_path": r"E:\SolidWorks_CAD_Workspace\models\P_STAY_ROUND.SLDPRT",
            "kind": "spatial stay",
            "group": "01_portal",
            "zone": "portal",
            "section_profile": "ROUND",
            "section_callout": "CHS 88.9x6",
            "origin_mm": [-2400.0, 0.0, -900.0],
            "axis_direction": [0.0, -0.70710678, 0.70710678],
            "length_mm": 2545.58,
            "section_height_mm": 88.9,
            "section_width_mm": 88.9,
            "wall_thickness_mm": 6.0,
            "material_grade": "Q355B",
            "density_kg_m3": 7850.0,
            "volume_mm3": 3.98e6,
            "unit_mass_kg": 31.24,
            "semantic_dimensions": [
                ["OuterDiameter@ProfileSketch", 88.9, "mm"],
                ["CylinderLength@ExtrudeCylinder", 2545.58, "mm"],
            ],
            "instance_count": 1,
            "instance_ids": ["INST_STAY_1"],
            "engineering_release": False,
        },
        {
            "part_key": "P_OUTER_FLAT",
            "file_name": "P_OUTER_FLAT.SLDPRT",
            "part_path": r"E:\SolidWorks_CAD_Workspace\models\P_OUTER_FLAT.SLDPRT",
            "kind": "outer flat brace",
            "group": "04_outer_truss",
            "zone": "outer_truss",
            "section_profile": "FLAT",
            "section_callout": "flat 80x10",
            "origin_mm": [4800.0, -2100.0, 900.0],
            "axis_direction": [1.0, 0.0, 0.0],
            "length_mm": 7200.0,
            "section_height_mm": 80.0,
            "section_width_mm": 10.0,
            "wall_thickness_mm": 10.0,
            "material_grade": "6082-T6",
            "density_kg_m3": 2700.0,
            "volume_mm3": 5.76e6,
            "unit_mass_kg": 15.55,
            "semantic_dimensions": [
                ["ProfileHeight@ProfileSketch", 80.0, "mm"],
                ["ProfileWidth@ProfileSketch", 10.0, "mm"],
                ["MemberLength@ExtrudeMember", 7200.0, "mm"],
            ],
            "instance_count": 1,
            "instance_ids": ["INST_FLAT_1"],
            "engineering_release": False,
        },
        {
            "part_key": "P_DECK_PLATE",
            "file_name": "P_DECK_PLATE.SLDPRT",
            "part_path": r"E:\SolidWorks_CAD_Workspace\models\P_DECK_PLATE.SLDPRT",
            "kind": "walkway deck",
            "group": "05_deck",
            "zone": "deck_walkway",
            "section_profile": "PLATE",
            "section_callout": "PL 6",
            "origin_mm": [0.0, -2100.0, 0.0],
            "axis_direction": [1.0, 0.0, 0.0],
            "length_mm": 24000.0,
            "section_height_mm": 1400.0,
            "section_width_mm": 24000.0,
            "wall_thickness_mm": 6.0,
            "material_grade": "6082-T6",
            "density_kg_m3": 2700.0,
            "volume_mm3": 2.016e8,
            "unit_mass_kg": 544.32,
            "semantic_dimensions": [
                ["PlateLength@PlateSketch", 24000.0, "mm"],
                ["PlateWidth@PlateSketch", 1400.0, "mm"],
                ["PlateThickness@ExtrudePlate", 6.0, "mm"],
            ],
            "instance_count": 1,
            "instance_ids": ["INST_DECK_1"],
            "engineering_release": False,
        },
    ]

    identity_4x4 = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
    instances = [
        {
            "instance_id": "INST_BOX_F",
            "component_name": "P_PORTAL_BOX-1",
            "part_key": "P_PORTAL_BOX",
            "kind": "portal header",
            "group": "01_portal",
            "zone": "portal",
            "material_grade": "Q355B",
            "world_origin_mm": [-2400.0, -350.0, -900.0],
            "world_axis_direction": [1.0, 0.0, 0.0],
            "transform_4x4": identity_4x4,
            "world_bounds_mm": [[-2400.0, -470.0, -970.0], [2400.0, -230.0, -830.0]],
            "grounded": True,
        },
        {
            "instance_id": "INST_BOX_B",
            "component_name": "P_PORTAL_BOX-2",
            "part_key": "P_PORTAL_BOX",
            "kind": "portal header",
            "group": "01_portal",
            "zone": "portal",
            "material_grade": "Q355B",
            "world_origin_mm": [-2400.0, -350.0, 900.0],
            "world_axis_direction": [1.0, 0.0, 0.0],
            "transform_4x4": identity_4x4,
            "world_bounds_mm": [[-2400.0, -470.0, 830.0], [2400.0, -230.0, 970.0]],
            "grounded": False,
        },
        {
            "instance_id": "INST_IBEAM_1",
            "component_name": "P_ROOT_IBEAM-1",
            "part_key": "P_ROOT_IBEAM",
            "kind": "root chord",
            "group": "02_root_truss",
            "zone": "root_truss",
            "material_grade": "Q460C",
            "world_origin_mm": [-12000.0, -350.0, -900.0],
            "world_axis_direction": [1.0, 0.0, 0.0],
            "transform_4x4": identity_4x4,
            "world_bounds_mm": [[-12000.0, -450.0, -950.0], [12000.0, -250.0, -850.0]],
            "grounded": False,
        },
        {
            "instance_id": "INST_GUSSET_1",
            "component_name": "P_GUSSET_CONTOUR-1",
            "part_key": "P_GUSSET_CONTOUR",
            "kind": "root gusset",
            "group": "03_joints",
            "zone": "root_truss",
            "material_grade": "Q355B",
            "world_origin_mm": [-4800.0, -2300.0, -900.0],
            "world_axis_direction": [0.0, 1.0, 0.0],
            "transform_4x4": identity_4x4,
            "world_bounds_mm": [[-4960.0, -2300.0, -908.0], [-4640.0, -1880.0, -892.0]],
            "grounded": False,
        },
        {
            "instance_id": "INST_STAY_1",
            "component_name": "P_STAY_ROUND-1",
            "part_key": "P_STAY_ROUND",
            "kind": "spatial stay",
            "group": "01_portal",
            "zone": "portal",
            "material_grade": "Q355B",
            "world_origin_mm": [-2400.0, 0.0, -900.0],
            "world_axis_direction": [0.0, -0.70710678, 0.70710678],
            "transform_4x4": identity_4x4,
            "world_bounds_mm": [[-2445.0, -1800.0, -945.0], [-2355.0, 0.0, 945.0]],
            "grounded": False,
        },
        {
            "instance_id": "INST_FLAT_1",
            "component_name": "P_OUTER_FLAT-1",
            "part_key": "P_OUTER_FLAT",
            "kind": "outer flat brace",
            "group": "04_outer_truss",
            "zone": "outer_truss",
            "material_grade": "6082-T6",
            "world_origin_mm": [4800.0, -2100.0, 900.0],
            "world_axis_direction": [1.0, 0.0, 0.0],
            "transform_4x4": identity_4x4,
            "world_bounds_mm": [[4800.0, -2140.0, 895.0], [12000.0, -2060.0, 905.0]],
            "grounded": False,
        },
        {
            "instance_id": "INST_DECK_1",
            "component_name": "P_DECK_PLATE-1",
            "part_key": "P_DECK_PLATE",
            "kind": "walkway deck",
            "group": "05_deck",
            "zone": "deck_walkway",
            "material_grade": "6082-T6",
            "world_origin_mm": [0.0, -2100.0, 0.0],
            "world_axis_direction": [1.0, 0.0, 0.0],
            "transform_4x4": identity_4x4,
            "world_bounds_mm": [[-12000.0, -2103.0, -700.0], [12000.0, -2097.0, 700.0]],
            "grounded": False,
        },
    ]

    cad_manifest = {
        "schema_version": "m4_cad_sw.v1",
        "design_id": "L4_F04_UPSTREAM_24M",
        "structural_graph_sha256": sg_sha,
        "cut_list_sha256": cut_list_sha,
        "manifest_sha256": manifest_sha,
        "physics_sha256": vehicle_phy_sha,
        "topology_tags": {
            "framing_mode": "fish_belly",
            "web_topology": {"root": "k_brace", "mid": "x_brace", "outer": "warren"},
            "portal_stays": "spatial_xz",
            "material_zones": {
                "portal": "Q355B",
                "root_truss": "Q460C",
                "outer_truss": "6082-T6",
                "deck_walkway": "6082-T6",
            },
            "interface_lock": True,
        },
        "datum_anchor_id": "INST_BOX_F",
        "assembly_file": r"E:\SolidWorks_CAD_Workspace\models\L4_F04_UPSTREAM_24M.SLDASM",
        "step_export_file": r"E:\SolidWorks_CAD_Workspace\exports\L4_F04_UPSTREAM_24M.STEP",
        "parts": parts,
        "instances": instances,
        "mates": [],
        "expected_mass_kg": 1823.01,
        "expected_bounds_mm": [[-12000.0, -2300.0, -970.0], [12000.0, 0.0, 970.0]],
        "preflight_summary": {"zero_length_parts": 0, "interface_lock_verified": True},
        "units": "MMGS",
        "sw_version_target": "SOLIDWORKS 2018 SP0",
        "workspace_root": r"E:\SolidWorks_CAD_Workspace",
        "engineering_release": False,
    }

    # Realistic l4_physics.dfm_logistics.DfmAuditReport.record() payload:
    # - min_weld_angle_deg (NOT min_weld_access_angle_deg)
    # - SpliceStation dicts WITHOUT station_id
    # - _insulated_joint_checks dicts WITHOUT joint_id / x_mm / y_mm / z_mm
    dfm_audit = {
        "passed": True,
        "segment_lengths_mm": [8000.0, 8000.0, 8000.0],
        "splice_stations": [
            {
                "x_mm": -4000.0,
                "segment_left_mm": 8000.0,
                "segment_right_mm": 8000.0,
                "moment_nmm": 1.45e8,
                "moment_ratio_vs_peak": 0.31,
                "node_id": 14,
            },
            {
                "x_mm": 4000.0,
                "segment_left_mm": 8000.0,
                "segment_right_mm": 8000.0,
                "moment_nmm": 1.42e8,
                "moment_ratio_vs_peak": 0.30,
                "node_id": 26,
            },
        ],
        "min_weld_angle_deg": 37.8,
        "max_wall_thickness_ratio": 1.85,
        "insulated_joint_checks": [
            {
                "node_id": 18,
                "beam_i": 4,
                "beam_j": 9,
                "material_a": "Q355B",
                "material_b": "6082-T6",
                "families": ["aluminum", "steel"],
                "required_callout": "G10_4mm_pad_Al_8mm_adapter_M12_insulated_sleeve",
                "required_pad_mm": 4.0,
                "required_bolt_pitch_mm": 12.0,
                "required_end_plate_clearance_mm": 6.0,
                "insulated": True,
                "bolt_pitch_mm": 12.0,
                "end_plate_clearance_mm": 6.0,
                "engineering_release": False,
            },
            {
                "node_id": 32,
                "beam_i": 11,
                "beam_j": 16,
                "material_a": "Q355B",
                "material_b": "6082-T6",
                "families": ["aluminum", "steel"],
                "required_callout": "G10_4mm_pad_Al_8mm_adapter_M12_insulated_sleeve",
                "required_pad_mm": 4.0,
                "required_bolt_pitch_mm": 12.0,
                "required_end_plate_clearance_mm": 6.0,
                "insulated": True,
                "bolt_pitch_mm": 12.0,
                "end_plate_clearance_mm": 6.0,
                "engineering_release": False,
            },
        ],
        "governing_weld_joint": {"node_id": 7, "weld_access_angle_deg": 37.8},
        "governing_wall_thickness_pair": {"ratio": 1.85},
        "engineering_release": False,
    }

    # Realistic m4_submodel.SubmodelAssessmentReport.to_dict() (nested hotspot + goodman)
    submodel_report = {
        "schema": "m4_submodel.v1",
        "design_id": "L4_F04_UPSTREAM_24M",
        "structural_graph_sha256": sg_sha,
        "joint_kind": "haunched_fishbelly_root_portal",
        "max_usum_mm": 4.12,
        "peak_seqv_mpa": 198.4,
        "peak_xyz_mm": [-2400.0, -350.0, -900.0],
        "reaction_equilibrium": {
            "total_force_n": [0.0, 12000.0, 0.0],
            "total_moment_nmm": [0.0, 0.0, 0.0],
            "primary_force_n": [0.0, 12000.0, 0.0],
            "primary_moment_nmm": [0.0, 0.0, 0.0],
            "max_force_residual_n": 0.12,
            "max_moment_residual_nmm": 5.4,
            "equilibrium_ok": True,
            "engineering_release": False,
        },
        "hotspot": {
            "method": "iiw_linear_04t_10t",
            "plate_thickness_mm": 12.0,
            "sigma_04t_mpa": 152.0,
            "sigma_10t_mpa": 118.1,
            "sigma_hs_linear_mpa": 174.6,
            "governing_sigma_hs_mpa": 174.6,
            "singularity_suspected": False,
            "units": "mm-N-MPa-tonne-s",
            "engineering_release": False,
        },
        "goodman": {
            "material_grade": "Q355B",
            "sigma_max_mpa": 142.7,
            "sigma_min_mpa": 33.7,
            "sigma_mean_mpa": 88.2,
            "sigma_alt_mpa": 54.5,
            "stress_range_mpa": 109.0,
            "stress_ratio_r": 0.236,
            "uts_mpa": 470.0,
            "endurance_limit_mpa": 140.0,
            "sigma_alt_eq_mpa": 67.1,
            "n_f": 1.76,
            "static_overload": False,
            "gb3811_k3_allowable_range_mpa": 90.0,
            "gb3811_k3_range_ratio": 1.21,
            "gb3811_k3_safety_factor": 0.83,
            "gb3811_k4_allowable_range_mpa": 54.0,
            "gb3811_k4_range_ratio": 2.02,
            "gb3811_k4_safety_factor": 0.50,
            "iiw_fat_class_mpa": 90.0,
            "iiw_fat_range_ratio": 1.21,
            "iiw_fat_safety_factor": 0.83,
            "passed_goodman_screening": True,
            "reference_screening_only": True,
            "material_provenance_warning": "REFERENCE_SCREENING_ONLY (not certified S-N test data)",
            "provenance_notice": (
                "Reference screening parameters only — NOT certified material S-N test data; "
                "weld-toe hotspot & Goodman safety factor, NOT certified fatigue life"
            ),
            "units": "mm-N-MPa-tonne-s",
            "engineering_release": False,
        },
        "report_sha256": submodel_report_sha,
        "units": "mm-N-MPa-tonne-s",
        "engineering_release": False,
    }

    # Realistic m4_facade.FacadeDesignResponse.to_dict() with lineage_receipt
    facade_response = {
        "schema": "M4-FACADE-1",
        "design_id": "L4_F04_UPSTREAM_24M",
        "structural_graph_sha256": sg_sha,
        "response_sha256": facade_resp_sha,
        "envelope_summary": {
            "span_mm": 24000.0,
            "bottom_mm": 7600.0,
            "height_mm": 2600.0,
            "gauge_mm": 4800.0,
            "rails": 2,
            "offset_mm": 0.0,
            "barriers_mm": [0.0, 0.0],
            "slope_pct": 2.0,
            "rated_kn": 10.0,
            "wind_pa": 250.0,
            "source": "selected_level3_spec",
            "t1_fleet_summary": {
                "schema": "T1-R2",
                "evidence_sha256": t1_evi_sha,
                "total_vehicles": 12,
                "level3_pass": 8,
                "level3_total": 8,
            },
            "engineering_release": False,
        },
        "t1_gate_spec": {
            "broadband_band_hz": [1.35, 3.30],
            "damping_pct": 2,
            "broadband_acc_limit": 6.0,
            "buckling_lambda_min": 2.2,
            "engineering_release": False,
        },
        "sw_manifest_summary": {
            "design_id": "L4_F04_UPSTREAM_24M",
            "structural_graph_sha256": sg_sha,
            "physics_sha256": vehicle_phy_sha,
            "cut_list_sha256": cut_list_sha,
            "manifest_sha256": manifest_sha,
            "topology_tags": cad_manifest["topology_tags"],
            "engineering_release": False,
        },
        "lineage_receipt": {
            "schema": "M4-FACADE-1",
            "design_id": "L4_F04_UPSTREAM_24M",
            "compiled_spec_name": "L4_F04_UPSTREAM_24M",
            "request_sha256": _sha_tag("upstream-request-f04"),
            "structural_graph_sha256": sg_sha,
            "cut_list_sha256": cut_list_sha,
            "manifest_sha256": manifest_sha,
            "cad_readback_audit_sha256": _sha_tag("upstream-readback-f04"),
            "t1_evidence_sha256": t1_evi_sha,
            "vision_evidence_sha256": None,
            "evolution_event_ids": [],
            "causal_memory_ids": [],
            "auto_approved": False,
            "hard_gates_preserved": True,
            "live_solvers_invoked": False,
            "live_llm_invoked": False,
            "live_sw_invoked": False,
            "engineering_release": False,
        },
        "engineering_release": False,
    }

    physics_summary = {
        "physics_sha256": vehicle_phy_sha,
        "total_cases": 216,
        "passed_cases": 216,
        "max_stress_mpa": 178.5,
        "allowable_stress_mpa": 250.0,
        "max_live_deflection_ratio": 0.58,
        "min_buckling_lambda_cr": 2.45,
        "buckling_method": "consistent_Kg_BEAM188",
        "max_wheel_load_kn": 10.4,
        "wheel_load_limit_kn": 15.0,
        "first_natural_freq_hz": 3.85,
        "broadband_band_hz": [1.35, 3.30],
        "broadband_z_acc_1pct": 5.15,
        "broadband_y_acc_1pct": 4.62,
        "broadband_z_acc_2pct": 3.60,
        "broadband_y_acc_2pct": 3.22,
        "broadband_z_acc_3pct": 2.80,
        "broadband_y_acc_3pct": 2.48,
        "broadband_limit": 6.0,
        "zero_clash_verified": True,
        "engineering_release": False,
    }

    uq_summary = {
        "sample_count": 100,
        "survival_count": 99,
        "survival_rate": 0.99,
        "q95_stress_mpa": 195.0,
        "worst_stress_mpa": 208.0,
        "q95_broadband_z_acc": 4.20,
        "worst_broadband_z_acc": 4.85,
        "worst_broadband_y_acc": 4.30,
        "worst_lambda_cr": 2.28,
        "engineering_release": False,
    }

    return {
        "facade_response": facade_response,
        "cad_manifest": cad_manifest,
        "dfm_audit": dfm_audit,
        "submodel_report": submodel_report,
        "physics_summary": physics_summary,
        "uq_summary": uq_summary,
    }


def test_build_delivery_bundle_from_upstream_full_pipeline_pass(tmp_path: Path) -> None:
    """End-to-end cross-module upstream dict test: BOM + 2D SVG/DXF + MD/DOCX + Replay PASS."""
    up = _make_realistic_upstream_payloads()

    # 1) Build with omitted node_coords_mm -> verifies deterministic IDs & defaulted-coords note
    bundle_no_nodes = build_delivery_bundle_from_upstream(
        facade_response=up["facade_response"],
        cad_manifest=up["cad_manifest"],
        dfm_audit=up["dfm_audit"],
        submodel_report=up["submodel_report"],
        physics_summary=up["physics_summary"],
        uq_summary=up["uq_summary"],
    )
    assert bundle_no_nodes.engineering_release is False
    assert bundle_no_nodes.design_id == "L4_F04_UPSTREAM_24M"
    assert bundle_no_nodes.structural_graph_sha256 == up["cad_manifest"]["structural_graph_sha256"]
    assert bundle_no_nodes.geometry_sha256 == up["cad_manifest"]["manifest_sha256"]
    assert bundle_no_nodes.physics_sha256 == up["physics_summary"]["physics_sha256"]
    assert bundle_no_nodes.evidence_sha256 == up["facade_response"]["lineage_receipt"]["t1_evidence_sha256"]
    assert bundle_no_nodes.web_topology == "root:k_brace / mid:x_brace / outer:warren"
    assert [sp.station_id for sp in bundle_no_nodes.splice_stations] == ["SPL-01", "SPL-02"]
    assert [jt.joint_id for jt in bundle_no_nodes.insulated_joints] == ["G10-01", "G10-02"]
    assert all((jt.x_mm, jt.y_mm, jt.z_mm) == (0.0, 0.0, 0.0) for jt in bundle_no_nodes.insulated_joints)
    assert all("defaulted" in jt.shop_callout.lower() for jt in bundle_no_nodes.insulated_joints)

    # 2) Build with explicit node_coords_mm -> resolves real coordinates for G10 joints
    bundle = build_delivery_bundle_from_upstream(
        facade_response=up["facade_response"],
        cad_manifest=up["cad_manifest"],
        dfm_audit=up["dfm_audit"],
        submodel_report=up["submodel_report"],
        physics_summary=up["physics_summary"],
        uq_summary=up["uq_summary"],
        node_coords_mm={
            18: (-8000.0, -350.0, -900.0),
            32: (8000.0, -350.0, 900.0),
        },
    )
    assert (bundle.insulated_joints[0].x_mm, bundle.insulated_joints[0].y_mm, bundle.insulated_joints[0].z_mm) == (
        -8000.0,
        -350.0,
        -900.0,
    )
    assert "defaulted" not in bundle.insulated_joints[0].shop_callout.lower()
    assert {m.section_type for m in bundle.members} == {
        "BOX",
        "I_BEAM",
        "CONTOUR_PLATE",
        "ROUND",
        "FLAT",
        "PLATE",
    }

    # 3) Run full L4 delivery package (BOM + 2D SVG/DXF + MD/DOCX + Replay Seal & Verify)
    receipt = build_full_delivery_package(bundle, tmp_path)
    assert receipt.engineering_release is False
    assert receipt.replay_manifest is not None
    assert receipt.replay_verification is not None
    assert receipt.replay_verification.verified is True

    # BOM member mass matches sum of SwPartSpec unit_mass_kg across instances (2*321.85 + 578.55 + 9.65 + 31.24 + 15.55 + 544.32)
    assert pytest.approx(receipt.bom_summary.total_member_mass_kg, rel=1e-4) == 1823.01

    # 2D SVG & DXF carry formatted 3-zone web_topology and synthesized SPL-01/G10-01 markers
    svg_text = Path(receipt.drawing_2d.svg_path).read_text(encoding="utf-8")
    dxf_text = Path(receipt.drawing_2d.dxf_path).read_text(encoding="utf-8")
    for token in ("root:k_brace / mid:x_brace / outer:warren", "SPL-01", "SPL-02", "G10-01"):
        assert token in svg_text, f"Missing {token!r} in SVG"
        assert token in dxf_text, f"Missing {token!r} in DXF"

    # Calc book Markdown & DOCX carry REAL non-zero weld angle (PASS), REAL nested m4_submodel values, and >= 2.200 buckling check
    md_text = Path(receipt.calc_book.markdown_path).read_text(encoding="utf-8")
    assert "| 一致几何刚度屈曲系数 lambda_cr | 2.450 | >= 2.200 (consistent_Kg_BEAM188) | PASS |" in md_text
    assert "| 最小焊缝可达夹角 (deg) | 37.80 | >= 30.0 deg | PASS |" in md_text
    assert "| 焊趾热点应力 (MPa) | 174.60 |" in md_text
    assert "| 交变应力幅 / 平均应力 (MPa) | 54.50 / 88.20 |" in md_text
    assert "| Goodman 安全系数 | 1.760 |" in md_text
    assert "Reference screening parameters only" in md_text
    assert "root:k_brace / mid:x_brace / outer:warren" in md_text
    assert "SPL-01" in md_text and "G10-01" in md_text

    with zipfile.ZipFile(receipt.calc_book.docx_path, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert ET.fromstring(doc_xml) is not None
        for token in ("37.80", "174.60", "54.50 / 88.20", "1.760", "&gt;= 2.200", "root:k_brace / mid:x_brace / outer:warren"):
            assert token in doc_xml, f"Missing {token!r} in DOCX word/document.xml"

    # Replay manifest snapshot binds REAL weld angle and REAL nested submodel values (never 0.0!)
    snap = receipt.replay_manifest.key_metrics_snapshot
    assert snap["dfm_min_weld_angle_deg"] == pytest.approx(37.8)
    assert snap["submodel_hotspot_stress_mpa"] == pytest.approx(174.6)
    assert snap["submodel_goodman_safety_factor"] == pytest.approx(1.76)
    assert snap["web_topology"] == "root:k_brace / mid:x_brace / outer:warren"

    # Tampering with nested-extracted submodel or DFM weld angle in replay manifest is rejected even with forged seal
    manifest_path = Path(receipt.replay_verification.manifest_path)
    orig_bytes = manifest_path.read_bytes()
    for tamper_key, bad_val in (
        ("dfm_min_weld_angle_deg", 12.0),
        ("submodel_hotspot_stress_mpa", 99.0),
        ("submodel_goodman_safety_factor", 9.99),
    ):
        tampered = json.loads(orig_bytes.decode("utf-8"))
        tampered["key_metrics_snapshot"][tamper_key] = bad_val
        tampered["manifest_sha256"] = seal_payload(tampered, exclude_keys=("manifest_sha256",))
        manifest_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
        ver = verify_replay_archive(manifest_path)
        assert ver.verified is False
        assert f"key_metrics_snapshot.{tamper_key}" in ver.tampered_fields
        manifest_path.write_bytes(orig_bytes)

    assert verify_replay_archive(manifest_path).verified is True


def test_d04_buckling_2200_gate_sections_fallbacks_and_release_guards(tmp_path: Path) -> None:
    """Verify 2.200 buckling gate, all 11 CAD sections, 3-zone web_topology, provenance fallbacks, and release guards."""
    # 1) All 11 section types construct and yield positive areas cleanly
    expected_types = {
        "RHS",
        "HREC",
        "BOX",
        "I",
        "I_BEAM",
        "CTUBE",
        "ROUND",
        "FLAT",
        "PLATE",
        "RECT",
        "CONTOUR_PLATE",
    }
    assert VALID_SECTION_TYPES == expected_types
    dims_by_type = {
        "RHS": (160.0, 80.0, 10.0),
        "HREC": (160.0, 80.0, 10.0),
        "BOX": (240.0, 140.0, 12.0),
        "I": (120.0, 200.0, 8.0, 12.0),
        "I_BEAM": (200.0, 100.0, 8.0),
        "CTUBE": (40.0, 50.0),
        "ROUND": (88.9, 6.0),
        "FLAT": (80.0, 10.0),
        "PLATE": (1600.0, 6.0),
        "RECT": (100.0, 20.0),
        "CONTOUR_PLATE": (320.0, 240.0, 16.0),
    }
    for stype, dims in dims_by_type.items():
        m = MemberSpec("M_" + stype, "root_truss", "test_part", "Q355B", stype, dims, (0.0, 0.0, 0.0), (1000.0, 0.0, 0.0))
        assert m.section_area_mm2() > 0.0
    # Single-dim solid ROUND rod also works
    solid_rod = MemberSpec("M_ROD", "portal", "pin", "Q355B", "ROUND", (40.0,), (0.0, 0.0, 0.0), (200.0, 0.0, 0.0))
    assert solid_rod.section_area_mm2() == pytest.approx(3.1415926535 * 20.0 * 20.0, rel=1e-4)

    # 2) 3-zone web_topology mapping canonical ordering & roundtrip
    assert format_web_topology({"outer": "warren", "root": "k_brace", "mid": "x_brace"}) == (
        "root:k_brace / mid:x_brace / outer:warren"
    )
    assert extract_dfm_weld_angle_deg({"min_weld_angle_deg": 41.2}) == pytest.approx(41.2)
    assert extract_dfm_weld_angle_deg({"min_weld_access_angle_deg": 35.0}) == pytest.approx(35.0)
    nested_metrics = extract_submodel_metrics(
        {
            "joint_kind": "spatial_xz_portal_stay_node",
            "hotspot": {"governing_sigma_hs_mpa": 161.2},
            "goodman": {"sigma_alt_mpa": 48.0, "sigma_mean_mpa": 72.5, "n_f": 2.04, "provenance_notice": "SCREENING"},
        }
    )
    assert nested_metrics is not None
    assert nested_metrics["hotspot_stress_mpa"] == pytest.approx(161.2)
    assert nested_metrics["alternating_stress_mpa"] == pytest.approx(48.0)
    assert nested_metrics["mean_stress_mpa"] == pytest.approx(72.5)
    assert nested_metrics["goodman_safety_factor"] == pytest.approx(2.04)
    assert nested_metrics["screening_notice"] == "SCREENING"

    # 3) Buckling threshold aligned to 2.200 (2.100 MUST FAIL; 2.200 MUST PASS)
    base_dict = _make_sample_bundle(include_submodel=False).to_dict()
    base_dict["web_topology"] = {"outer": "warren", "mid": "x_brace", "root": "k_brace"}
    base_dict["physics_216_summary"]["min_buckling_lambda_cr"] = 2.10
    bundle_fail_buckling = DeliveryInputBundle.from_dict(base_dict)
    assert bundle_fail_buckling.web_topology == "root:k_brace / mid:x_brace / outer:warren"
    bom_fail = generate_bom_and_cost(bundle_fail_buckling, tmp_path / "b_fail")
    book_fail = generate_calculation_book(bundle_fail_buckling, bom_fail, tmp_path / "b_fail")
    md_fail = Path(book_fail.markdown_path).read_text(encoding="utf-8")
    assert "| 一致几何刚度屈曲系数 lambda_cr | 2.100 | >= 2.200 (consistent_Kg_BEAM188) | FAIL |" in md_fail

    base_dict["physics_216_summary"]["min_buckling_lambda_cr"] = 2.20
    bundle_pass_buckling = DeliveryInputBundle.from_dict(base_dict)
    bom_pass = generate_bom_and_cost(bundle_pass_buckling, tmp_path / "b_pass")
    book_pass = generate_calculation_book(bundle_pass_buckling, bom_pass, tmp_path / "b_pass")
    md_pass = Path(book_pass.markdown_path).read_text(encoding="utf-8")
    assert "| 一致几何刚度屈曲系数 lambda_cr | 2.200 | >= 2.200 (consistent_Kg_BEAM188) | PASS |" in md_pass

    # 4) Provenance fallbacks: cut_list_sha256 -> geometry_sha256, response_sha256 -> evidence_sha256
    up = _make_realistic_upstream_payloads()
    del up["cad_manifest"]["manifest_sha256"]
    up["facade_response"]["lineage_receipt"]["manifest_sha256"] = None
    up["facade_response"]["lineage_receipt"]["t1_evidence_sha256"] = None
    del up["facade_response"]["sw_manifest_summary"]["manifest_sha256"]
    bundle_fb = build_delivery_bundle_from_upstream(
        facade_response=up["facade_response"],
        cad_manifest=up["cad_manifest"],
        dfm_audit=up["dfm_audit"],
        submodel_report=up["submodel_report"],
        physics_summary=up["physics_summary"],
        uq_summary=up["uq_summary"],
    )
    assert bundle_fb.geometry_sha256 == up["cad_manifest"]["cut_list_sha256"]
    assert bundle_fb.evidence_sha256 == up["facade_response"]["response_sha256"]
    assert bundle_fb.engineering_release is False

    # 5) Upstream engineering_release=True and conflicting structural_graph_sha256 rejected
    bad_up = _make_realistic_upstream_payloads()
    bad_up["submodel_report"]["goodman"]["engineering_release"] = True
    with pytest.raises(ValueError, match="engineering_release"):
        build_delivery_bundle_from_upstream(**bad_up)

    conflict_up = _make_realistic_upstream_payloads()
    conflict_up["submodel_report"]["structural_graph_sha256"] = "e" * 64
    with pytest.raises(ValueError, match="Conflicting structural_graph_sha256"):
        build_delivery_bundle_from_upstream(**conflict_up)


def _verify_png(data):
    """Independently verify PNG structure, checksums and sizes, with no imaging dependency."""
    import struct
    import zlib
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    pos, compressed, kinds = 8, bytearray(), []
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos+8])
        pos += 8
        payload = data[pos:pos+length]
        assert zlib.crc32(kind + payload) == int.from_bytes(data[pos+length:pos+length+4], "big")
        if kind == b"IHDR":
            w, h = struct.unpack(">II", payload[:8])
            assert w == 1800 and h in (540, 560)
        if kind == b"IDAT":
            compressed.extend(payload)
        kinds.append(kind)
        pos += length+4
    assert kinds[0] == b"IHDR" and kinds[-1] == b"IEND" and pos == len(data)
    assert not {b"tEXt", b"iTXt", b"zTXt"}.intersection(kinds)
    assert len(set(zlib.decompress(compressed))) > 4


def test_real_data_charts_relationships_and_load_sensitive_limits(tmp_path, monkeypatch):
    from dataclasses import replace
    from IntelligentDesignEngine.deep_span.l4_delivery import figures
    import sys

    bundle = _make_sample_bundle()
    report = generate_calculation_book(bundle, generate_bom_and_cost(bundle, tmp_path), tmp_path)
    with zipfile.ZipFile(report.docx_path) as doc:
        body = ET.fromstring(doc.read("word/document.xml"))
        rels = {e.attrib["Id"]: e.attrib for e in ET.fromstring(doc.read("word/_rels/document.xml.rels"))}
        drawings = body.findall(".//{*}drawing")
        assert len(drawings) == 2
        for drawing, name in zip(drawings, figures.FILES):
            ref = drawing.find(".//{*}blip").get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
            assert rels[ref]["Target"] == "media/" + name and rels[ref]["Type"].endswith("/image")
            assert "TargetMode" not in rels[ref]
            _verify_png(doc.read("word/media/" + name))
        prose = "".join(body.itertext())
        for keyword in ("GB/T 3811", "GB 50017", "φ A f", "1.35–3.30 Hz", "支反力与抗倾覆", "M稳 / M倾"):
            assert keyword in prose
    assert dict(figures.ratios(bundle.physics_216_summary))["宽频 Y 向"] == pytest.approx(3.45/6.)
    changed = replace(bundle, physics_216_summary=dict(bundle.physics_216_summary, broadband_y_acc_2pct=6.18),
                      provenance_sha256="")
    assert figures.limits(changed) != figures.limits(bundle)
    assert figures.section(changed) == figures.section(bundle)
    monkeypatch.setitem(sys.modules, "PIL", None)
    for png in figures.media(bundle).values():
        _verify_png(png)


def test_dimension_layers_are_measurable_in_model_space(tmp_path):
    bundle = _make_sample_bundle()
    result = generate_2d_general_arrangement(bundle, tmp_path)
    lines = Path(result.dxf_path).read_text(encoding="utf8").splitlines()
    objects = []
    for key, value in zip(lines[::2], lines[1::2]):
        if key == "0":
            objects.append({})
        objects[-1][key] = value

    def distances(layer, axis):
        return [abs(float(e[str(axis+1)])-float(e[str(axis)])) for e in objects
                if e.get("8") == layer and e["0"] == "LINE"]

    assert max(distances("DIM_SPAN", 10)) == pytest.approx(28000.)
    assert max(distances("DIM_HEIGHT", 20)) == pytest.approx(2850.)
    assert max(distances("DIM_GAUGE", 10)) == pytest.approx(4800.)
    assert sum(e.get("8") == "SECTION_RAILS" and e["0"] == "CIRCLE" for e in objects) == 2
    assert sum(e.get("8") == "SECTION_AA" and e["0"] == "LINE" for e in objects) == 4
    assert any(e.get("1") == "engineering_release: false" for e in objects)


@pytest.mark.parametrize("uq, expected", [
    ({"status": "NOT_RUN", "sample_count": 0, "reason": "关闭角点计算，可设置 run_uq=true"},
     ("未运行", "run_uq=true")),
    ({"status": "COMPLETED", "method": "wind_live_corners", "sample_count": 4,
      "survival_count": 3, "worst_stress_mpa": 143.81, "min_ritz_lambda": 2.032,
      "limits": {"ritz_lambda_min": 2.20}, "failed_checks": ["ritz_lambda", "seat_kn"]},
     ("4 组风压与活载角点评估", "3 / 4 (75.0%)", "143.81", "2.032，低于 2.20", "Ritz 屈曲系数、单座反力未通过角点筛查",
      "不能据此估计可靠度")),
])
def test_book_uses_supplied_cases_and_uq_protocol_without_fabricated_passes(tmp_path, uq, expected):
    from dataclasses import replace
    bundle = replace(_make_sample_bundle(), physics_216_summary={"passed_cases": 131, "total_cases": 132},
                     uq_100_summary=uq, provenance_sha256="")
    book = generate_calculation_book(bundle, generate_bom_and_cost(bundle, tmp_path), tmp_path)
    md = Path(book.markdown_path).read_text(encoding="utf8")
    assert "132 工况" in md and "131 / 132 | 所有组合通过 | FAIL" in md
    assert "216 工况" not in md and "100 点样本外" not in md
    for line in md.splitlines():
        if any(key in line for key in ("最大等效应力 (MPa)", "几何防干涉审计", "活载挠度比 (L/delta ratio)")):
            assert "待核" in line and "PASS" not in line
    assert all(token in md for token in expected)


@pytest.mark.parametrize("stem, cells, ducts, survivors", [
    ("sample_box_girder_32m", 2, 0, 4),
    ("sample_five_rib_t_beam_28m", 0, 1, 4),
])
def test_portable_pdf_delivery_examples_replay_against_source(tmp_path, stem, cells, ducts, survivors):
    import hashlib
    import json
    import zipfile
    from IntelligentDesignEngine.deep_span.l4_dxf import verify_l4_envelope_sha256
    from IntelligentDesignEngine.deep_span.m4_facade.contracts import verify_response_seal

    root = Path(__file__).resolve().parents[2] / "docs/l4_wave2/sample_sections"
    with zipfile.ZipFile(root / (stem + "_delivery.zip")) as package:
        assert len(package.namelist()) == len(set(package.namelist())) == 11
        for item in package.infolist():
            assert Path(item.filename).name == item.filename and item.file_size < 5_000_000
            (tmp_path / item.filename).write_bytes(package.read(item))
    design = json.loads((tmp_path / "design.json").read_bytes())
    env = json.loads((tmp_path / "envelope.json").read_bytes())
    receipt = json.loads((tmp_path / "receipt.json").read_bytes())
    assert verify_response_seal(design) and verify_l4_envelope_sha256(env) and env == design["envelope"]
    assert design["engineering_release"] is receipt["engineering_release"] is False
    assert design["decision_status"] == "READY" and design["dual_assembly_paths"]["planned_only"] is True
    assert env["pdf_source"]["source_sha256"] == hashlib.sha256((root / (stem + ".pdf")).read_bytes()).hexdigest()
    assert len(env.get("interior_voids_mm", ())) == cells and len(env["obstacles"]) == ducts
    audit = verify_replay_archive(tmp_path / "replay_manifest.json", expected_provenance=design["provenance"])
    assert audit.verified and audit.files_valid == audit.files_checked == 9
    summary = receipt["uq_summary"]
    assert summary["states_evaluated"] == 528 and summary["sample_count"] == 4
    assert summary["survival_count"] == survivors and summary["all_corners_passed"] == (survivors == 4)
    with zipfile.ZipFile(tmp_path / receipt["paths"]["calc_book_docx"]) as book:
        doc = book.read("word/document.xml").decode("utf8")
        assert doc.count("<w:drawing>") == 2 and "engineering_release: false" in doc
        assert ("Ritz 屈曲系数未通过" in doc) == (survivors < 4)
        assert ("临时障碍净距" in doc) == bool(design["steering_contract"]["temporary_obstacles"])
    ascii_dxf = (tmp_path / receipt["paths"]["drawing_dxf"]).read_text("ascii")
    assert ("8\nSECTION_VOIDS\n" in ascii_dxf) == bool(cells)
    assert ("8\nSECTION_OBSTACLES\n" in ascii_dxf) == bool(ducts)

