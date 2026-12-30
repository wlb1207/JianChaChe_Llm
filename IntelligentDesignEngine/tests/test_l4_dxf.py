"""Fast offline test suite for IntelligentDesignEngine.deep_span.l4_dxf."""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from IntelligentDesignEngine.deep_span.l4_dxf import (
    COMPATIBLE_ENVELOPE_SCHEMA,
    DXF_ENVELOPE_SCHEMA,
    PARSED_DXF_SCHEMA,
    DxfEnvelope,
    DxfParseError,
    EnvelopeValidationError,
    ParsedDxf,
    build_access_spec,
    build_dxf_envelope,
    dxf_to_envelope,
    is_polygon_self_intersecting,
    offset_polygon_outward,
    parse_dxf,
    parse_dxf_file,
    polygon_signed_area,
    render_envelope_svg,
    verify_l4_envelope_sha256,
    write_ascii_dxf,
    write_envelope_json,
    write_envelope_svg,
)

L4_DXF_DIR = Path(__file__).resolve().parents[1] / "deep_span" / "l4_dxf"


# ---------------------------------------------------------------------------
# Synthetic bridge cross-section fixtures (>= 4 distinct real section families)
# ---------------------------------------------------------------------------


def _sloped_web_box_girder_dxf(dxf_unit: str = "mm", reverse: bool = False) -> str:
    verts = [
        (-3200.0, 0.0),
        (3200.0, 0.0),
        (4800.0, 2100.0),
        (6200.0, 2250.0),
        (6200.0, 2600.0),
        (-6200.0, 2600.0),
        (-6200.0, 2250.0),
        (-4800.0, 2100.0),
    ]
    if reverse:
        verts = list(reversed(verts))
    return write_ascii_dxf(
        lwpolylines=[{"vertices": verts, "closed": True, "layer": "BRIDGE_SECTION"}],
        dxf_unit=dxf_unit,
        input_unit="mm",
    )


def _five_rib_t_beam_dxf() -> str:
    # 5 concrete ribs at y=0 (width 400 mm each) with deep recesses up to y=1800 mm,
    # emitted as classic POLYLINE/VERTEX/SEQEND on single default layer "0"
    # to simultaneously verify POLYLINE support and geometric fallback classification.
    t_beam = [
        (-4200.0, 0.0),
        (-3800.0, 0.0),
        (-3800.0, 1800.0),
        (-2200.0, 1800.0),
        (-2200.0, 0.0),
        (-1800.0, 0.0),
        (-1800.0, 1800.0),
        (-200.0, 1800.0),
        (-200.0, 0.0),
        (200.0, 0.0),
        (200.0, 1800.0),
        (1800.0, 1800.0),
        (1800.0, 0.0),
        (2200.0, 0.0),
        (2200.0, 1800.0),
        (3800.0, 1800.0),
        (3800.0, 0.0),
        (4200.0, 0.0),
        (4200.0, 1800.0),
        (5200.0, 2300.0),
        (5200.0, 2800.0),
        (-5200.0, 2800.0),
        (-5200.0, 2300.0),
        (-4200.0, 1800.0),
    ]
    side_guard = [
        (-5150.0, 2800.0),
        (-4900.0, 2800.0),
        (-4900.0, 3900.0),
        (-5150.0, 3900.0),
    ]
    return write_ascii_dxf(
        polylines=[
            {"vertices": t_beam, "closed": True, "layer": "0"},
            {"vertices": side_guard, "closed": True, "layer": "0"},
        ],
        dxf_unit="mm",
        input_unit="mm",
    )


def _twin_box_stepped_soffit_dxf() -> str:
    # Left box bottom at y=0, right box bottom stepped at y=250 mm, central recess at y=1400 mm.
    # Emitted in cm ($INSUNITS=5) with semantic layer aliases ("GIRDER", "DUCT").
    twin_box = [
        (-4500.0, 0.0),
        (-1000.0, 0.0),
        (-700.0, 1400.0),
        (700.0, 1400.0),
        (1000.0, 250.0),
        (4500.0, 250.0),
        (5400.0, 2600.0),
        (6200.0, 2750.0),
        (6200.0, 3200.0),
        (-6200.0, 3200.0),
        (-6200.0, 2750.0),
        (-5400.0, 2600.0),
    ]
    flank_duct = [
        (-4400.0, -350.0),
        (-4000.0, -350.0),
        (-4000.0, -20.0),
        (-4400.0, -20.0),
    ]
    return write_ascii_dxf(
        lwpolylines=[
            {"vertices": twin_box, "closed": True, "layer": "GIRDER"},
            {"vertices": flank_duct, "closed": True, "layer": "DUCT"},
        ],
        dxf_unit="cm",
        input_unit="mm",
    )


def _asymmetric_curved_wing_bulge_dxf() -> str:
    # Asymmetric girder with LWPOLYLINE bulge curves on both curved haunches,
    # twin cable-duct obstacles below the soffit flanks, and a sound barrier on deck top.
    verts = [
        (-3600.0, 0.0),
        (3200.0, 0.0),
        (4800.0, 2000.0),
        (6200.0, 2200.0),
        (6200.0, 2800.0),
        (-5600.0, 2800.0),
        (-5600.0, 2100.0),
        (-4500.0, 1900.0),
    ]
    bulges = [0.0, -0.20, 0.0, 0.0, 0.0, 0.0, 0.0, -0.18]
    left_duct = [
        (-3500.0, -320.0),
        (-3150.0, -320.0),
        (-3150.0, -20.0),
        (-3500.0, -20.0),
    ]
    right_duct = [
        (2750.0, -320.0),
        (3100.0, -320.0),
        (3100.0, -20.0),
        (2750.0, -20.0),
    ]
    sound_barrier = [
        (5850.0, 2800.0),
        (6150.0, 2800.0),
        (6150.0, 4600.0),
        (5850.0, 4600.0),
    ]
    return write_ascii_dxf(
        lwpolylines=[
            {"vertices": verts, "bulges": bulges, "closed": True, "layer": "SOFFIT_PROFILE"},
            {"vertices": left_duct, "closed": True, "layer": "CABLE_DUCT"},
            {"vertices": right_duct, "closed": True, "layer": "CABLE_DUCT"},
            {"vertices": sound_barrier, "closed": True, "layer": "SOUND_BARRIER"},
        ],
        dxf_unit="mm",
        input_unit="mm",
    )


def _chained_line_arc_meters_dxf() -> str:
    # Rounded-bottom box girder built from scrambled, mixed-direction LINE + ARC entities
    # emitted in meters ($INSUNITS=6).
    return write_ascii_dxf(
        lines=[
            {"start": (3000.0, 2800.0), "end": (3000.0, 500.0), "layer": "BRIDGE_SECTION"},
            {"start": (-2500.0, 0.0), "end": (2500.0, 0.0), "layer": "BRIDGE_SECTION"},
            {"start": (-3000.0, 2800.0), "end": (-3000.0, 500.0), "layer": "BRIDGE_SECTION"},
            {"start": (-3000.0, 2800.0), "end": (3000.0, 2800.0), "layer": "BRIDGE_SECTION"},
        ],
        arcs=[
            {
                "center": (-2500.0, 500.0),
                "radius": 500.0,
                "start_deg": 180.0,
                "end_deg": 270.0,
                "layer": "BRIDGE_SECTION",
            },
            {
                "center": (2500.0, 500.0),
                "radius": 500.0,
                "start_deg": 270.0,
                "end_deg": 360.0,
                "layer": "BRIDGE_SECTION",
            },
        ],
        dxf_unit="m",
        input_unit="mm",
    )


# ---------------------------------------------------------------------------
# 1. Round-trip tests across >= 4 distinct bridge cross-sections
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "dxf_factory", "span_m", "rails", "expected_unit", "expected_obs", "expect_arcs"),
    [
        ("sloped_web_box_girder", _sloped_web_box_girder_dxf, 32.0, 2, "mm", 0, False),
        ("five_rib_t_beam", _five_rib_t_beam_dxf, 28.0, 3, "mm", 1, False),
        ("twin_box_stepped_soffit", _twin_box_stepped_soffit_dxf, 42.0, 4, "cm", 1, False),
        ("asymmetric_curved_wing", _asymmetric_curved_wing_bulge_dxf, 36.0, 3, "mm", 3, True),
    ],
)
def test_four_bridge_cross_section_round_trips(
    tmp_path: Path,
    name: str,
    dxf_factory,
    span_m: float,
    rails: int,
    expected_unit: str,
    expected_obs: int,
    expect_arcs: bool,
) -> None:
    dxf_text = dxf_factory()
    dxf_path = tmp_path / f"{name}.dxf"
    dxf_path.write_text(dxf_text, encoding="utf-8")

    parsed = parse_dxf_file(dxf_path)
    assert parsed.schema == PARSED_DXF_SCHEMA
    assert parsed.is_valid is True
    assert parsed.engineering_release is False
    assert parsed.effective_unit == expected_unit
    assert parsed.bridge_section is not None
    assert parsed.bridge_section.signed_area_mm2 > 0.0
    assert parsed.bridge_section.is_self_intersecting is False
    assert parsed.bridge_section.has_arcs is expect_arcs
    assert len(parsed.obstacles) == expected_obs

    env = build_dxf_envelope(parsed, name=name, span_m=span_m, rails=rails)
    assert env.schema == DXF_ENVELOPE_SCHEMA
    assert env.compatible_envelope_schema == COMPATIBLE_ENVELOPE_SCHEMA
    assert env.engineering_release is False
    assert len(env.rail_seats_mm) == rails
    assert list(env.rail_seats_mm) == sorted(env.rail_seats_mm)
    for a, b in zip(env.rail_seats_mm, env.rail_seats_mm[1:]):
        assert b - a >= 500.0 - 1e-6

    # No rail seat may ever fall inside a blocked obstacle interval
    for lo, hi in env.forbidden_region["blocked_rail_intervals_mm"]:
        for seat in env.rail_seats_mm:
            assert seat <= lo + 1e-6 or seat >= hi - 1e-6

    # Check exact L4-ENVELOPE-1 contract field alignment
    rec = env.record()
    l4_proj = env.to_l4_envelope_dict()
    required_l4_fields = {
        "schema",
        "name",
        "span_m",
        "rails",
        "section_kind",
        "polyline",
        "obstacles",
        "interface_lock",
        "access",
        "bounds",
        "rail_seats_mm",
        "tower_bounds_mm",
        "cantilever_bounds_mm",
        "vertical_clearance_mm",
        "support_domain",
        "clearance_boundary",
        "accessible_region",
        "forbidden_region",
        "vehicle_placement_region",
        "topologies",
        "envelope_sha256",
        "engineering_release",
    }
    assert required_l4_fields.issubset(rec.keys())
    assert required_l4_fields.issubset(l4_proj.keys())
    assert set(l4_proj.keys()) == required_l4_fields | {"access_spec", "source_dxf_envelope_sha256"}
    assert "compatible_envelope_schema" not in l4_proj
    assert "dxf_metadata" not in l4_proj
    assert l4_proj["schema"] == COMPATIBLE_ENVELOPE_SCHEMA
    assert l4_proj["section_kind"] == "polyline"
    assert l4_proj["source_dxf_envelope_sha256"] == env.envelope_sha256
    assert l4_proj["envelope_sha256"] != env.envelope_sha256
    assert verify_l4_envelope_sha256(l4_proj) is True
    assert rec["engineering_release"] is False
    assert l4_proj["engineering_release"] is False

    # JSON serialization round-trip
    json_path = write_envelope_json(tmp_path / f"{name}.json", env)
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["envelope_sha256"] == env.envelope_sha256
    assert loaded["engineering_release"] is False

    # Offset clearance boundary polygon must be simple and CCW
    offset_poly = env.clearance_boundary["offset_profile_polygon"]
    assert len(offset_poly) >= 4
    assert polygon_signed_area(offset_poly) > abs(parsed.bridge_section.signed_area_mm2)
    assert not is_polygon_self_intersecting(offset_poly)


def test_five_rib_t_beam_geometric_fallback_and_support_segments() -> None:
    parsed = parse_dxf(_five_rib_t_beam_dxf(), source_name="five_rib.dxf")
    assert parsed.classification_mode == "geometric_fallback"
    assert parsed.bridge_section is not None
    assert parsed.bridge_section.source_kind == "POLYLINE"
    assert len(parsed.obstacles) == 1

    env = build_dxf_envelope(parsed, name="five_rib_t_beam", span_m=28.0, rails=3)
    support_segs = env.vehicle_placement_region["support_segments_mm"]
    assert len(support_segs) == 5
    assert env.vehicle_placement_region["support_interval_mm"] == [-4200.0, 4200.0]


def test_asymmetric_bulge_girder_discretization_and_obstacle_avoidance() -> None:
    dxf_text = _asymmetric_curved_wing_bulge_dxf()
    parsed = parse_dxf(dxf_text, chord_tol_mm=3.0)
    assert parsed.is_valid
    assert parsed.bridge_section is not None
    # Two bulge edges should have been discretized into many smooth intermediate points
    assert len(parsed.bridge_section.vertices) > 14
    assert len(parsed.obstacles) == 3

    env = build_dxf_envelope(parsed, name="asym_bulge", span_m=36.0, rails=3)
    # Twin soffit ducts block the outer flanks; sound barrier on top deck does NOT block rails
    blocked = env.forbidden_region["blocked_rail_intervals_mm"]
    assert len(blocked) == 2
    assert env.rail_seats_mm[0] >= -2010.0 - 1e-6
    assert env.rail_seats_mm[-1] <= 1610.0 + 1e-6


# ---------------------------------------------------------------------------
# 2. Chaining separate LINE + ARC entities & $INSUNITS m -> mm conversion
# ---------------------------------------------------------------------------


def test_chain_line_and_arc_entities_with_meters_insunits() -> None:
    dxf_text = _chained_line_arc_meters_dxf()
    parsed = parse_dxf(dxf_text, source_name="rounded_box_m.dxf", chord_tol_mm=2.0)

    assert parsed.is_valid is True
    assert parsed.header_unit == "m"
    assert parsed.effective_unit == "m"
    assert parsed.unit_scale_to_mm == 1000.0
    assert parsed.open_chains == ()
    assert parsed.bridge_section is not None
    assert parsed.bridge_section.source_kind == "CHAINED_SEGMENTS"
    assert parsed.bridge_section.has_arcs is True

    bounds = parsed.bridge_section.bounds_mm
    assert bounds["xmin_mm"] == pytest.approx(-3000.0, abs=1e-3)
    assert bounds["xmax_mm"] == pytest.approx(3000.0, abs=1e-3)
    assert bounds["ymin_mm"] == pytest.approx(0.0, abs=1e-3)
    assert bounds["ymax_mm"] == pytest.approx(2800.0, abs=1e-3)

    # Analytical area of 6000x2800 box with two R=500 bottom quarter-circle fillets
    expected_area = 6000.0 * 2800.0 - 2.0 * (500.0**2 * (1.0 - math.pi / 4.0))
    assert parsed.bridge_section.signed_area_mm2 == pytest.approx(expected_area, rel=1e-3)

    env = build_dxf_envelope(parsed, name="rounded_box_m", span_m=24.0, rails=2)
    assert env.rail_seats_mm == (-1360.0, 1360.0)
    assert env.dxf_metadata["effective_unit"] == "m"
    assert env.dxf_metadata["unit_scale_to_mm"] == 1000.0


def test_unit_override_and_collinear_duplicate_cleanup() -> None:
    # Unitless DXF in meters, with redundant duplicate and collinear vertices along straight edges
    noisy_box = [
        (-3.0, 0.0),
        (-3.0, 0.0),  # duplicate
        (0.0, 0.0),   # collinear midpoint
        (3.0, 0.0),
        (3.0, 1.3),   # collinear midpoint
        (3.0, 2.6),
        (-3.0, 2.6),
    ]
    dxf_text = write_ascii_dxf(
        lwpolylines=[{"vertices": noisy_box, "closed": True, "layer": "GIRDER"}],
        dxf_unit="mm",
        input_unit="mm",
        include_insunits=False,
    )
    parsed = parse_dxf(dxf_text, unit_override="m")
    assert parsed.is_valid
    assert parsed.header_unit is None
    assert parsed.effective_unit == "m"
    assert parsed.bridge_section is not None
    assert len(parsed.bridge_section.vertices) == 4
    assert parsed.bridge_section.bounds_mm["xmax_mm"] == pytest.approx(3000.0)
    assert parsed.bridge_section.bounds_mm["ymax_mm"] == pytest.approx(2600.0)


def test_explicit_rail_layer_markers_supported() -> None:
    dxf_text = write_ascii_dxf(
        lwpolylines=[
            {
                "vertices": [(-3500, 0), (3500, 0), (3500, 2600), (-3500, 2600)],
                "closed": True,
                "layer": "BRIDGE_SECTION",
            }
        ],
        points=[
            {"point": (-1800, 0), "layer": "RAILS"},
            {"point": (0, 0), "layer": "RAILS"},
            {"point": (1800, 0), "layer": "RAILS"},
        ],
        dxf_unit="mm",
    )
    env = dxf_to_envelope(dxf_text, name="explicit_rails", span_m=30.0, rails=3)
    assert env.rail_seats_mm == (-1800.0, 0.0, 1800.0)


# ---------------------------------------------------------------------------
# 3. Rejection of unclosed, self-intersecting, out-of-ODD, and blocked inputs
# ---------------------------------------------------------------------------


def test_reject_unclosed_section() -> None:
    # Missing top closing segment leaving a large endpoint gap
    open_dxf = write_ascii_dxf(
        lines=[
            {"start": (-3000, 0), "end": (3000, 0), "layer": "BRIDGE_SECTION"},
            {"start": (3000, 0), "end": (3000, 2600), "layer": "BRIDGE_SECTION"},
            {"start": (-3000, 2600), "end": (-3000, 0), "layer": "BRIDGE_SECTION"},
        ],
        dxf_unit="mm",
    )
    parsed = parse_dxf(open_dxf)
    assert parsed.is_valid is False
    assert len(parsed.open_chains) == 1
    assert parsed.open_chains[0].gap_mm == pytest.approx(6000.0)
    assert any("Unclosed" in err for err in parsed.errors)

    with pytest.raises(EnvelopeValidationError, match="Unclosed"):
        build_dxf_envelope(parsed, name="open_section", span_m=25.0, rails=2)


def test_reject_self_intersecting_bowtie_section() -> None:
    bowtie_dxf = write_ascii_dxf(
        lwpolylines=[
            {
                "vertices": [(-3000, 0), (3000, 2600), (-3000, 2600), (3000, 0)],
                "closed": True,
                "layer": "BRIDGE_SECTION",
            }
        ],
        dxf_unit="mm",
    )
    parsed = parse_dxf(bowtie_dxf)
    assert parsed.is_valid is False
    assert len(parsed.invalid_polygons) == 1
    assert parsed.invalid_polygons[0].is_self_intersecting is True
    assert any("Self-intersecting" in err for err in parsed.errors)

    with pytest.raises(EnvelopeValidationError, match="Self-intersecting"):
        build_dxf_envelope(parsed, name="bowtie", span_m=25.0, rails=2)


def test_reject_degenerate_collinear_section() -> None:
    degen_dxf = write_ascii_dxf(
        lwpolylines=[
            {
                "vertices": [(-3000, 0), (0, 0), (3000, 0)],
                "closed": True,
                "layer": "BRIDGE_SECTION",
            }
        ],
        dxf_unit="mm",
    )
    parsed = parse_dxf(degen_dxf)
    assert parsed.is_valid is False
    with pytest.raises(EnvelopeValidationError):
        build_dxf_envelope(parsed, name="degenerate", span_m=25.0, rails=2)


@pytest.mark.parametrize("bad_span", [14.9, 5.0, 50.1, 80.0])
def test_reject_out_of_odd_span(bad_span: float) -> None:
    dxf_text = _sloped_web_box_girder_dxf()
    with pytest.raises(EnvelopeValidationError, match="Out-of-ODD span_m"):
        dxf_to_envelope(dxf_text, name="bad_span", span_m=bad_span, rails=2)


@pytest.mark.parametrize("bad_rails", [0, 1, 5, True])
def test_reject_out_of_odd_rails(bad_rails) -> None:
    dxf_text = _sloped_web_box_girder_dxf()
    with pytest.raises(EnvelopeValidationError, match="Out-of-ODD rails"):
        dxf_to_envelope(dxf_text, name="bad_rails", span_m=25.0, rails=bad_rails)


def test_reject_too_small_section() -> None:
    tiny_dxf = write_ascii_dxf(
        lwpolylines=[
            {
                "vertices": [(-400, 0), (400, 0), (400, 300), (-400, 300)],
                "closed": True,
                "layer": "BRIDGE_SECTION",
            }
        ],
        dxf_unit="mm",
    )
    with pytest.raises(EnvelopeValidationError, match="Out-of-ODD bridge cross-section dimensions"):
        dxf_to_envelope(tiny_dxf, name="tiny", span_m=20.0, rails=2)


def test_reject_obstacle_completely_blocking_all_rail_seats() -> None:
    # Girder bottom [-3000, 3000], nominal seats [-1860, 1860].
    # Wide obstacle directly beneath the soffit [-1800, 1800] blocks the entire seat zone.
    blocked_dxf = write_ascii_dxf(
        lwpolylines=[
            {
                "vertices": [(-3000, 0), (3000, 0), (3000, 2600), (-3000, 2600)],
                "closed": True,
                "layer": "BRIDGE_SECTION",
            },
            {
                "vertices": [(-1800, -400), (1800, -400), (1800, -10), (-1800, -10)],
                "closed": True,
                "layer": "OBSTACLES",
            },
        ],
        dxf_unit="mm",
    )
    with pytest.raises(EnvelopeValidationError, match="completely block all available rail seats"):
        dxf_to_envelope(blocked_dxf, name="fully_blocked", span_m=30.0, rails=2)


def test_reject_explicit_rail_marker_blocked_by_obstacle() -> None:
    dxf_text = write_ascii_dxf(
        lwpolylines=[
            {
                "vertices": [(-4000, 0), (4000, 0), (4000, 2800), (-4000, 2800)],
                "closed": True,
                "layer": "BRIDGE_SECTION",
            },
            {
                "vertices": [(-300, -350), (300, -350), (300, -20), (-300, -20)],
                "closed": True,
                "layer": "CABLE_DUCT",
            },
        ],
        points=[
            {"point": (-2000, 0), "layer": "RAILS"},
            {"point": (0, 0), "layer": "RAILS"},  # sits directly inside central duct clearance
            {"point": (2000, 0), "layer": "RAILS"},
        ],
        dxf_unit="mm",
    )
    with pytest.raises(EnvelopeValidationError, match="blocked by an obstacle"):
        dxf_to_envelope(dxf_text, name="blocked_marker", span_m=30.0, rails=3)


def test_reject_malformed_and_unsupported_dxf_header() -> None:
    with pytest.raises(DxfParseError, match="Binary DXF"):
        parse_dxf("AutoCAD Binary DXF\r\n\x1a\x00")
    with pytest.raises(DxfParseError, match="paired"):
        parse_dxf("0\nSECTION\n2\n")
    inches_dxf = (
        "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n1\n0\nENDSEC\n"
        "0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n"
    )
    with pytest.raises(DxfParseError, match="Unsupported DXF \\$INSUNITS"):
        parse_dxf(inches_dxf)


# ---------------------------------------------------------------------------
# 4. SVG overlay validity, canonical SHA-256 determinism, & policy checks
# ---------------------------------------------------------------------------


def test_svg_overlay_valid_xml_layers_and_determinism(tmp_path: Path) -> None:
    env = dxf_to_envelope(
        _asymmetric_curved_wing_bulge_dxf(),
        name="asym_bulge_svg",
        span_m=36.0,
        rails=3,
    )
    svg_a = render_envelope_svg(env)
    svg_b = render_envelope_svg(env.record())
    assert svg_a == svg_b  # byte-for-byte deterministic

    # Valid well-formed XML
    root = ET.fromstring(svg_a)
    assert root.tag.endswith("svg")

    ids = {elem.attrib.get("id") for elem in root.iter() if "id" in elem.attrib}
    expected_layers = {
        "layer-grid",
        "layer-vehicle-placement",
        "layer-accessible-region",
        "layer-clearance-boundary",
        "layer-forbidden-region",
        "layer-bridge-section",
        "layer-obstacles",
        "layer-rail-seats",
        "layer-scale-bar",
        "layer-badge",
        "layer-legend",
    }
    assert expected_layers.issubset(ids)
    assert "engineering_release: false" in svg_a

    # Disk export helper
    svg_path = write_envelope_svg(tmp_path / "overlay.svg", env)
    assert svg_path.read_text(encoding="utf-8") == svg_a

    # Reject any tampered dict attempting engineering_release=True
    tampered = dict(env.record())
    tampered["engineering_release"] = True
    with pytest.raises(ValueError, match="engineering_release: false"):
        render_envelope_svg(tampered)


def test_canonical_sha256_invariance_across_orientation_and_units() -> None:
    env_mm_ccw = dxf_to_envelope(
        _sloped_web_box_girder_dxf(dxf_unit="mm", reverse=False),
        name="canonical_box",
        span_m=32.0,
        rails=4,
    )
    env_mm_cw = dxf_to_envelope(
        _sloped_web_box_girder_dxf(dxf_unit="mm", reverse=True),
        name="canonical_box",
        span_m=32.0,
        rails=4,
    )
    env_m_cw = dxf_to_envelope(
        _sloped_web_box_girder_dxf(dxf_unit="m", reverse=True),
        name="canonical_box",
        span_m=32.0,
        rails=4,
    )
    assert env_mm_ccw.polyline == env_mm_cw.polyline == env_m_cw.polyline
    assert env_mm_ccw.envelope_sha256 == env_mm_cw.envelope_sha256 == env_m_cw.envelope_sha256
    assert len(env_mm_ccw.envelope_sha256) == 64


def test_permanent_non_release_enforcement() -> None:
    parsed = parse_dxf(_sloped_web_box_girder_dxf())
    env = build_dxf_envelope(parsed, name="non_release_check", span_m=25.0, rails=2)
    assert parsed.engineering_release is False
    assert env.engineering_release is False

    # Direct instantiation with engineering_release=True must fail
    parsed_kwargs = {
        "source_name": "x.dxf",
        "source_sha256": "0" * 64,
        "header_unit": "mm",
        "effective_unit": "mm",
        "unit_scale_to_mm": 1.0,
        "classification_mode": "layer_semantic",
        "bridge_section": parsed.bridge_section,
        "obstacles": (),
        "rail_markers_x_mm": (),
        "open_chains": (),
        "invalid_polygons": (),
        "entity_counts": {},
        "warnings": (),
        "errors": (),
        "is_valid": True,
        "engineering_release": True,
    }
    with pytest.raises(ValueError, match="engineering_release"):
        ParsedDxf(**parsed_kwargs)

    env_kwargs = {
        k: getattr(env, k)
        for k in DxfEnvelope.__dataclass_fields__
        if k != "engineering_release"
    }
    with pytest.raises(ValueError, match="engineering_release"):
        DxfEnvelope(**env_kwargs, engineering_release=True)


def test_zero_forbidden_or_heavy_imports_in_l4_dxf() -> None:
    forbidden_roots = {
        "l4_physics",
        "l4_surrogate",
        "l4_causal",
        "l4_steering",
        "l4_delivery",
        "m1_physics",
        "m2_core",
        "m3_blind",
        "ezdxf",
        "cadquery",
        "OCP",
        "ansys",
        "matplotlib",
        "scipy",
        "torch",
        "numpy",
    }
    py_files = sorted(L4_DXF_DIR.glob("*.py"))
    assert len(py_files) >= 4
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden_roots, f"Forbidden import {alias.name} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    parts = set(node.module.split("."))
                    assert parts.isdisjoint(forbidden_roots), (
                        f"Forbidden import from {node.module} in {py_file.name}"
                    )


def test_vendor_neutral_code_and_outputs() -> None:
    # Base64-encoded manufacturer tokens kept opaque so no vendor name appears in code/tests
    encoded_tokens = (
        "5LiJ5YWt6YeN5bel",
        "5Lit6ZOB",
        "5Lit6ZOB6YeN5bel",
        "5b6Q5Y2O",
        "6Z+p6YeN",
        "5aSq5Y6f6YeN5bel",
        "c2FueQ==",
        "em9vbWxpb24=",
        "eGNtZw==",
        "bGllYmhlcnI=",
    )
    tokens = [base64.b64decode(tok).decode("utf-8").lower() for tok in encoded_tokens]

    corpus: list[tuple[str, str]] = []
    for py_file in sorted(L4_DXF_DIR.glob("*.py")):
        corpus.append((py_file.name, py_file.read_text(encoding="utf-8").lower()))
    corpus.append((Path(__file__).name, Path(__file__).read_text(encoding="utf-8").lower()))

    env = dxf_to_envelope(
        _asymmetric_curved_wing_bulge_dxf(),
        name="neutral_check",
        span_m=36.0,
        rails=3,
    )
    corpus.append(("envelope_json", json.dumps(env.record(), ensure_ascii=False).lower()))
    corpus.append(("envelope_svg", render_envelope_svg(env).lower()))

    for label, text in corpus:
        for tok in tokens:
            assert tok not in text, f"Non-neutral vendor token found in {label}"


def test_offset_polygon_outward_concave_safety() -> None:
    parsed = parse_dxf(_five_rib_t_beam_dxf())
    assert parsed.bridge_section is not None
    offset = offset_polygon_outward(parsed.bridge_section.vertices, distance_mm=1140.0)
    assert len(offset) >= 4
    assert not is_polygon_self_intersecting(offset)
    assert polygon_signed_area(offset) > parsed.bridge_section.signed_area_mm2


def test_central_obstacle_splits_rail_zone_into_disjoint_free_intervals() -> None:
    # Wide soffit [-4600, 4600] -> nominal rail interval [-3460, 3460].
    # Central circular cable duct (R=200 at x=0, y=-250) blocks [-1340, 1340],
    # splitting available rail zone into [-3460, -1340] and [1340, 3460].
    split_dxf = write_ascii_dxf(
        lwpolylines=[
            {
                "vertices": [(-4600, 0), (4600, 0), (4600, 3000), (-4600, 3000)],
                "closed": True,
                "layer": "BRIDGE_SECTION",
            }
        ],
        circles=[{"center": (0.0, -250.0), "radius": 200.0, "layer": "CABLE_DUCT"}],
        dxf_unit="mm",
    )
    for rails in (2, 3, 4):
        env = dxf_to_envelope(split_dxf, name=f"split_{rails}r", span_m=34.0, rails=rails)
        free_ivs = env.accessible_region["free_rail_intervals_mm"]
        assert len(free_ivs) == 2
        assert len(env.rail_seats_mm) == rails
        for seat in env.rail_seats_mm:
            assert any(lo - 1e-6 <= seat <= hi + 1e-6 for lo, hi in free_ivs)
        for a, b in zip(env.rail_seats_mm, env.rail_seats_mm[1:]):
            assert b - a >= 500.0 - 1e-6


@pytest.mark.parametrize(
    ("name", "dxf_factory", "span_m", "rails"),
    [
        ("sloped_box_svg", _sloped_web_box_girder_dxf, 32.0, 2),
        ("five_rib_svg", _five_rib_t_beam_dxf, 28.0, 3),
        ("twin_box_svg", _twin_box_stepped_soffit_dxf, 42.0, 4),
        ("asym_bulge_svg", _asymmetric_curved_wing_bulge_dxf, 36.0, 3),
        ("chained_m_svg", _chained_line_arc_meters_dxf, 24.0, 2),
    ],
)
def test_svg_overlay_all_section_families(name: str, dxf_factory, span_m: float, rails: int) -> None:
    env = dxf_to_envelope(dxf_factory(), name=name, span_m=span_m, rails=rails)
    svg = render_envelope_svg(env)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert "engineering_release: false" in svg
    assert f"Span: {span_m:.1f} m" in svg


def test_parse_dxf_strict_mode_raises_on_invalid_geometry() -> None:
    open_dxf = write_ascii_dxf(
        lines=[
            {"start": (-2000, 0), "end": (2000, 0), "layer": "BRIDGE_SECTION"},
            {"start": (2000, 0), "end": (2000, 2000), "layer": "BRIDGE_SECTION"},
        ],
        dxf_unit="mm",
    )
    with pytest.raises(DxfParseError, match="Unclosed"):
        parse_dxf(open_dxf, strict=True)


# ---------------------------------------------------------------------------
# 5. D-02 regressions: L4-ENVELOPE-1 SHA-256 recomputation & access_spec mapping
# ---------------------------------------------------------------------------


def test_to_l4_envelope_dict_recomputes_canonical_sha256_and_verifies() -> None:
    env = dxf_to_envelope(
        _asymmetric_curved_wing_bulge_dxf(),
        name="d02_sha256_check",
        span_m=36.0,
        rails=3,
    )
    l4_dict = env.to_l4_envelope_dict()

    # Exact L4-ENVELOPE-1 schema projection invariants
    assert l4_dict["schema"] == "L4-ENVELOPE-1"
    assert l4_dict["section_kind"] == "polyline"
    assert "compatible_envelope_schema" not in l4_dict
    assert "dxf_metadata" not in l4_dict
    assert l4_dict["engineering_release"] is False
    assert l4_dict["source_dxf_envelope_sha256"] == env.envelope_sha256
    assert l4_dict["envelope_sha256"] != env.envelope_sha256
    assert len(l4_dict["envelope_sha256"]) == 64

    # Independent re-hash of the exported dict (with "envelope_sha256" popped)
    rehash_payload = dict(l4_dict)
    exported_sha = rehash_payload.pop("envelope_sha256")
    independent_raw = json.dumps(
        rehash_payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    independent_sha = hashlib.sha256(independent_raw).hexdigest()
    assert exported_sha == independent_sha
    assert verify_l4_envelope_sha256(l4_dict) is True

    # JSON round-trip preserves canonical SHA-256 verification cleanly
    round_tripped = json.loads(json.dumps(l4_dict, ensure_ascii=False))
    assert verify_l4_envelope_sha256(round_tripped) is True

    # Orientation & unit invariance holds for the projected L4-ENVELOPE-1 hash too
    env_mm = dxf_to_envelope(
        _sloped_web_box_girder_dxf(dxf_unit="mm", reverse=False),
        name="d02_inv",
        span_m=32.0,
        rails=4,
    )
    env_m_rev = dxf_to_envelope(
        _sloped_web_box_girder_dxf(dxf_unit="m", reverse=True),
        name="d02_inv",
        span_m=32.0,
        rails=4,
    )
    assert env_mm.to_l4_envelope_dict()["envelope_sha256"] == env_m_rev.to_l4_envelope_dict()["envelope_sha256"]

    # Tampering or unprojected L4-DXF-ENVELOPE-1 records must fail verification
    assert verify_l4_envelope_sha256(env.record()) is False

    tampered_span = dict(l4_dict)
    tampered_span["span_m"] = 40.0
    assert verify_l4_envelope_sha256(tampered_span) is False

    tampered_release = dict(l4_dict)
    tampered_release["engineering_release"] = True
    assert verify_l4_envelope_sha256(tampered_release) is False

    tampered_schema = dict(l4_dict)
    tampered_schema["compatible_envelope_schema"] = "L4-ENVELOPE-1"
    assert verify_l4_envelope_sha256(tampered_schema) is False

    missing_sha = dict(l4_dict)
    missing_sha.pop("envelope_sha256")
    assert verify_l4_envelope_sha256(missing_sha) is False


def test_access_spec_eliminates_tuple_index_ambiguity() -> None:
    # Default L4 access: (body_width_mm=500, standing_height_mm=1800, side_clearance_mm=320)
    # vs M1 Access.body order: [side_clearance_mm=320, standing_height_mm=1800, body_width_mm=500]
    default_env = dxf_to_envelope(
        _sloped_web_box_girder_dxf(),
        name="d02_access_default",
        span_m=30.0,
        rails=2,
    )
    expected_default_spec = {
        "body_width_mm": 500.0,
        "standing_height_mm": 1800.0,
        "side_clearance_mm": 320.0,
        "m1_access_body_tuple": [320.0, 1800.0, 500.0],
    }
    assert default_env.access == (500.0, 1800.0, 320.0)
    assert default_env.access_spec == expected_default_spec
    assert default_env.record()["access_spec"] == expected_default_spec
    assert default_env.to_l4_envelope_dict()["access_spec"] == expected_default_spec

    # Custom access clearances verify exact index 0 <-> index 2 mapping to m1_access_body_tuple
    custom_access = (540.0, 1850.0, 210.0)
    custom_env = dxf_to_envelope(
        _sloped_web_box_girder_dxf(),
        name="d02_access_custom",
        span_m=30.0,
        rails=2,
        access=custom_access,
    )
    expected_custom_spec = {
        "body_width_mm": 540.0,
        "standing_height_mm": 1850.0,
        "side_clearance_mm": 210.0,
        "m1_access_body_tuple": [210.0, 1850.0, 540.0],
    }
    assert custom_env.access == custom_access
    assert custom_env.access_spec == expected_custom_spec
    assert custom_env.record()["access_spec"] == expected_custom_spec
    l4_custom = custom_env.to_l4_envelope_dict()
    assert l4_custom["access"] == custom_access
    assert l4_custom["access_spec"] == expected_custom_spec
    assert l4_custom["access_spec"]["m1_access_body_tuple"][0] == l4_custom["access_spec"]["side_clearance_mm"]
    assert l4_custom["access_spec"]["m1_access_body_tuple"][1] == l4_custom["access_spec"]["standing_height_mm"]
    assert l4_custom["access_spec"]["m1_access_body_tuple"][2] == l4_custom["access_spec"]["body_width_mm"]
    assert verify_l4_envelope_sha256(l4_custom) is True

    # Mutating returned access_spec must not alias or mutate the frozen DxfEnvelope
    l4_custom["access_spec"]["m1_access_body_tuple"].append(999.0)
    assert custom_env.access_spec == expected_custom_spec
    assert verify_l4_envelope_sha256(l4_custom) is False

    # Direct helper & validation guards
    assert build_access_spec((500, 1800, 200)) == {
        "body_width_mm": 500.0,
        "standing_height_mm": 1800.0,
        "side_clearance_mm": 200.0,
        "m1_access_body_tuple": [200.0, 1800.0, 500.0],
    }
    with pytest.raises(EnvelopeValidationError, match="3-tuple"):
        build_access_spec((500.0, 1800.0))
    with pytest.raises(EnvelopeValidationError, match="positive"):
        build_access_spec((500.0, 1800.0, 0.0))
    with pytest.raises(EnvelopeValidationError, match="numeric"):
        build_access_spec((True, 1800.0, 200.0))



# Genuine PDF objects with size-correct streams, page tree, and xref. No renderer required.
def _pdf_fixture(path, *contents):
    import zlib

    def stream(data, attributes=b""):
        data = zlib.compress(data)
        return (b"<< /Length %d /Filter/FlateDecode " % len(data) + attributes +
                b" >>\nstream\n" + data + b"\nendstream")

    kids = b" ".join(b"%d 0 R" % (5 + 2*i) for i in range(len(contents)))
    objects = [b"<</Type/Catalog/Pages 2 0 R>>",
               b"<</Type/Pages/Kids[" + kids + b"]/Count %d/MediaBox[0 0 500 300]>>" % len(contents),
               stream(b"\x00\xff\x40\x60", b"/Type/XObject/Subtype/Image/Width 2/Height 2"
                      b"/ColorSpace/DeviceGray/BitsPerComponent 8"),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    for content in contents:
        objects.extend([b"<</Type/Page/Parent 2 0 R/Resources<</XObject<</Im1 3 0 R>>"
                        b"/Font<</F1 4 0 R>>>>/Contents %d 0 R>>" % (len(objects)+2), stream(content)])
    raw, offsets = bytearray(b"%PDF-1.6\n"), []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(raw))
        raw += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    start = len(raw)
    raw += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects)+1)
    for offset in offsets:
        raw += b"%010d 00000 n \n" % offset
    raw += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects)+1, start)
    path.write_bytes(raw)
    return path


_PDF_DECK = (b"q 2 0 0 2 250 120 cm -40 0 m 40 0 l 70 15 l 80 16 l 80 19 l "
             b"-80 19 l -80 16 l -70 15 l h S -2 -3 4 2 re S -80 19 2 4 re S "
             b"-25 -2 m -25 0 l 25 -2 m 25 0 l S Q\n")
_PDF_SCAN = b"q 500 0 0 300 0 0 cm /Im1 Do Q"


@pytest.mark.parametrize("label", [b"(Deck width: 32000 mm) Tj", b"[(32) 20 ( m)] TJ",
                                   b"<003300320020006D> Tj"])
def test_pdf_vector_page_scale_and_explicit_confirmation(tmp_path, label):
    from IntelligentDesignEngine.deep_span.l4_dxf import PdfSectionDraft, parse_bridge_pdf
    path = _pdf_fixture(tmp_path / "survey.pdf", _PDF_SCAN, _PDF_DECK + b"BT /F1 10 Tf " + label + b" ET")
    draft = parse_bridge_pdf(path, page_index=1)
    assert isinstance(draft, PdfSectionDraft) and draft.mode == "VECTOR_EXTRACTED"
    assert draft.requires_human_confirmation and draft.to_dict()["confirmed_envelope"] is None
    assert draft.page_dimensions_pt == (500, 300) and draft.mm_per_point == 100
    assert draft.deck_polygon_mm[:3] == ((-8000, 0), (8000, 0), (14000, 3000))
    assert draft.soffit_span_mm == 16000 and draft.girder_depth_mm == 3800
    assert draft.cantilever_bounds_mm == ((-16000, -8000), (8000, 16000))
    assert draft.parapet_bounds_mm == ((-16000, 3800, -15600, 4600),)
    assert draft.obstacles_mm[0] == ((-400, -600), (400, -600), (400, -200), (-400, -200))
    assert draft.rail_markers_x_mm == (-5000, 5000)
    for invalid in (False, 1, "yes"):
        with pytest.raises(EnvelopeValidationError):
            draft.confirm(human_confirmed=invalid, span_m=32, rails=2)
    env = draft.confirm(human_confirmed=True, span_m=32, rails=2)
    assert env["schema"] == "L4-ENVELOPE-1" and verify_l4_envelope_sha256(env)
    assert env["pdf_source"]["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert env["pdf_source"]["human_confirmed"] and env["engineering_release"] is False
    assert env["rail_seats_mm"] == [-5000, 5000] and len(env["obstacles"]) == 2
    corrected = draft.confirm(human_confirmed=True, span_m=32, rail_count=2,
                              confirmed_envelope={"rail_seats_mm": [-4800, 4600]})
    assert corrected["envelope_sha256"] != env["envelope_sha256"] and verify_l4_envelope_sha256(corrected)
    corrected["rail_seats_mm"][1] += 1
    assert not verify_l4_envelope_sha256(corrected)
    with pytest.raises(EnvelopeValidationError):
        draft.confirm(human_confirmed=True, span_m=32, rails=2, confirmed_envelope={"rail_seats_mm": [0, 4000]})


def test_pdf_scan_page_never_invents_dimensions(tmp_path):
    from IntelligentDesignEngine.deep_span.l4_dxf import parse_bridge_pdf
    path = _pdf_fixture(tmp_path / "scan.pdf", _PDF_SCAN)
    draft = parse_bridge_pdf(path, unit_hint="mm")
    assert draft.parse_mode == "RASTER_ONLY_MANUAL_REQUIRED"
    assert draft.requires_human_confirmation and draft.page_dimensions_pt == (500, 300)
    assert draft.guidance and not draft.deck_polygon_mm and not draft.rail_markers_x_mm
    assert draft.proposed_envelope is draft.soffit_span_mm is draft.girder_depth_mm is draft.mm_per_point is None
    with pytest.raises(EnvelopeValidationError):
        draft.confirm(human_confirmed=True, span_m=32, rails=2)
    with pytest.raises(ValueError):
        parse_bridge_pdf(path, page_index=1)
    with pytest.raises(ValueError):
        parse_bridge_pdf(path, unit_hint="unknown")


def test_pdf_incomplete_paths_or_missing_scale_require_review(tmp_path):
    from IntelligentDesignEngine.deep_span.l4_dxf import parse_bridge_pdf
    path = _pdf_fixture(tmp_path / "partial.pdf", _PDF_DECK, b"0 0 m 20 10 l S",
                        _PDF_DECK + b"BT (width 32000mm) Tj (depth 2300mm) Tj ET")
    for page in range(3):
        draft = parse_bridge_pdf(path, page_index=page)
        assert draft.mode == "PARTIAL_VECTOR_NEEDS_REVIEW"
        assert draft.proposed_envelope is None and draft.mm_per_point is None
        with pytest.raises(EnvelopeValidationError):
            draft.confirm(human_confirmed=True, span_m=32, rails=2)
    assert parse_bridge_pdf(path).deck_polygon_pt
    assert parse_bridge_pdf(path, page_index=2).scale_source == "conflicting_dimensions"



def test_pdf_m4_cli_draft_confirmation_and_provenance(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path
    from IntelligentDesignEngine.deep_span.m4_facade import UnifiedChiefFacade

    survey = _pdf_fixture(tmp_path / "两页断面.pdf", _PDF_SCAN,
                          _PDF_DECK + b"BT /F1 10 Tf (B=32000 mm) Tj ET")

    def cli(command, **request):
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m",
                            "IntelligentDesignEngine.deep_span.m4_facade.cli", command],
                           cwd=Path(__file__).resolve().parents[2],
                           input=json.dumps(request, ensure_ascii=False), encoding="utf8",
                           capture_output=True, timeout=45)
        assert p.returncode == 0, p.stdout[:450]
        row = json.loads(p.stdout)
        assert row["engineering_release"] is False
        return row

    preview = cli("import-pdf", pdf_path=str(survey), page_index=1)
    assert preview["schema"] == "L4-PDF-DRAFT-1" and preview["parse_mode"] == "VECTOR_EXTRACTED"
    assert preview["requires_human_confirmation"] and preview["confirmed_envelope"] is None
    facade = UnifiedChiefFacade()
    assert facade.import_pdf(survey)["parse_mode"] == "RASTER_ONLY_MANUAL_REQUIRED"
    corrected = dict(preview["proposed_envelope"], rail_seats_mm=[-4600., 4400.])
    with pytest.raises(EnvelopeValidationError):
        facade.import_pdf(survey, human_confirmed=True, span_m=32, rails=2, confirmed_envelope=corrected)
    with pytest.raises(ValueError, match="confirmation"):
        facade.import_pdf(survey, page_index=1, confirmed_envelope=corrected)
    with pytest.raises(ValueError, match="changed"):
        facade.import_pdf(survey, page_index=1, source_sha256="0"*64, human_confirmed=True)
    done = cli("analyze-envelope", path=str(survey), page_index=1, span_m=32, rail_count=2,
               source_sha256=preview["source_sha256"], human_confirmed=True, confirmed_envelope=corrected)
    env = done["confirmed_envelope"]
    assert env == done["envelope"] and verify_l4_envelope_sha256(env)
    assert env["rail_seats_mm"] == [-4600., 4400.] and not done["requires_human_confirmation"]
    assert env["pdf_source"]["page_index"] == 1 and env["pdf_source"]["human_confirmed"] is True
    assert facade.analyze_envelope(envelope=env)["envelope"] == env
    env["pdf_source"]["human_confirmed"] = False
    from IntelligentDesignEngine.deep_span.l4_dxf.envelope_adapter import _canonical_sha256
    del env["envelope_sha256"]
    env["envelope_sha256"] = _canonical_sha256(env)
    assert verify_l4_envelope_sha256(env)
    with pytest.raises(ValueError, match="confirmation"):
        facade.design_universal(envelope=env)


def _raw_dxf(blocks, entities, units=4):
    def to_pairs(items):
        return "".join(f"{k}\n{v}\n" for k, v in items)
    return to_pairs([(0, "SECTION"), (2, "HEADER"), (9, "$INSUNITS"), (70, units), (0, "ENDSEC"),
                     (0, "SECTION"), (2, "BLOCKS"), *blocks, (0, "ENDSEC"),
                     (0, "SECTION"), (2, "ENTITIES"), *entities, (0, "ENDSEC"), (0, "EOF")])


def _box_tags(layer, verts):
    return [(0, "LWPOLYLINE"), (8, layer), (90, len(verts)), (70, 1),
            *(tag for x, y in verts for tag in ((10, x), (20, y)))]


def test_nested_insert_rotation_mirror_inherited_layer_and_gbk(tmp_path):
    blocks = [(0, "BLOCK"), (2, "A"), (10, 1), (20, 1),
              *_box_tags("0", [(1, 1), (1, 7), (2, 7), (2, 1)]), (0, "ENDBLK"),
              (0, "BLOCK"), (2, "B"), (10, 2), (20, 3),
              (0, "INSERT"), (2, "a"), (8, "0"), (10, 2), (20, 3), (50, 90), (41, 2), (42, -2),
              (0, "ENDBLK"), (0, "BLOCK"), (2, "PIN"), (0, "POINT"), (10, 0), (20, 0), (0, "ENDBLK")]
    entities = [(0, "INSERT"), (2, "b"), (8, "主梁"), (10, -6), (20, 0),
                (0, "INSERT"), (2, "PIN"), (8, "RAILS"), (10, -3), (20, 0), (70, 3), (44, 3),
                *_box_tags("图框", [(-15, -8), (15, -8), (15, 6), (-15, 6)])]
    source = _raw_dxf(blocks, entities, 6)
    p = tmp_path / "块参照.dxf"
    p.write_bytes(source.encode("gbk"))
    drawing = parse_dxf_file(p, strict=True)
    assert drawing.entity_counts["INSERT"] == 3 and drawing.entity_counts["POINT"] == 3
    assert drawing.rail_markers_x_mm == (-3000, 0, 3000)
    assert drawing.bridge_section.layer == "主梁"
    assert drawing.bridge_section.bounds_mm["xmin_mm"] == pytest.approx(-6000)
    assert drawing.bridge_section.bounds_mm["xmax_mm"] == pytest.approx(6000)
    assert drawing.bridge_section.bounds_mm["ymax_mm"] == pytest.approx(2000)
    assert not drawing.obstacles and drawing.engineering_release is False


def test_block_cycle_external_reference_and_oversize_array_rejected():
    insert = [(0, "INSERT"), (2, "A"), (10, 0), (20, 0)]
    for blocks, entities in (([], insert),
                             ([(0, "BLOCK"), (2, "A"), *insert, (0, "ENDBLK")], insert),
                             ([(0, "BLOCK"), (2, "A"), (0, "ENDBLK")], insert+[(70, 400), (71, 400)])):
        with pytest.raises(DxfParseError, match="INSERT"):
            parse_dxf(_raw_dxf(blocks, entities))


def test_rational_spline_ellipse_and_legacy_fit_points(monkeypatch):
    from IntelligentDesignEngine.deep_span.l4_dxf import _dxf_geometry as geom
    monkeypatch.setattr(geom, "_optional_math", lambda: None)
    section = [(0, "SPLINE"), (8, "GIRDER"), (70, 4), (71, 2), (72, 6), (73, 3),
               *((40, t) for t in (0, 0, 0, 1, 1, 1)), (41, 1), (41, .5), (41, 1),
               (10, -9000), (20, 0), (10, 0), (20, -1200), (10, 9000), (20, 0)]
    for a, b in [((9000, 0), (9000, 3100)), ((9000, 3100), (-9000, 3100)), ((-9000, 3100), (-9000, 0))]:
        section.extend([(0, "LINE"), (8, "GIRDER"), (10, a[0]), (20, a[1]), (11, b[0]), (21, b[1])])
    ellipse = [(0, "ELLIPSE"), (8, "DUCT"), (10, 700), (20, -1250), (11, 800), (21, 0),
               (40, .375), (41, 0), (42, 6.283185307179586)]
    doc = parse_dxf(_raw_dxf([], section+ellipse), chord_tol_mm=1, strict=True)
    assert doc.bridge_section.has_arcs and doc.bridge_section.bounds_mm["ymin_mm"] == pytest.approx(-400)
    duct, = doc.obstacles
    assert duct.has_arcs and duct.source_kind == "ELLIPSE" and len(duct.vertices) >= 40
    assert abs(duct.signed_area_mm2) == pytest.approx(3.14159265*800*300, rel=.005)
    assert duct.bounds_mm["ymax_mm"] == pytest.approx(-950)
    assert duct.bounds_mm["xmin_mm"] == pytest.approx(-100)
    fit = [(0, "SPLINE"), (8, "BRIDGE"), (70, 1), (71, 3)]
    for x, y in ((-8000, 0), (8000, 0), (9600, 2650), (-9600, 2650)):
        fit.extend([(11, x), (21, y)])
    doc = parse_dxf(_raw_dxf([], fit), strict=True)
    assert len(doc.bridge_section.vertices) > 10 and any("fit points" in w for w in doc.warnings)
    with pytest.raises(DxfParseError, match="SPLINE"):
        parse_dxf(_raw_dxf([], section[:6] + [(40, 0)] + section[6:]))
    with pytest.raises(DxfParseError, match="ELLIPSE"):
        parse_dxf(_raw_dxf([], ellipse[:-3]+[(40, 0.)]))


@pytest.mark.parametrize("name,width,height,rails,voids,ducts", [
    ("sample_box_girder_32m.pdf", 32000, 3680, [-6000, 0, 6000], 2, 0),
    ("sample_five_rib_t_beam_28m.pdf", 28000, 3200, [-5600, 5600], 0, 1),
])
def test_vector_samples_offline_cli_and_dependency_free_readback(name, width, height, rails, voids, ducts):
    import json
    import subprocess
    import sys
    from IntelligentDesignEngine.deep_span.l4_dxf import _pdf_stream, parse_bridge_pdf
    root = Path(__file__).resolve().parents[2]
    sample = root / "docs/l4_wave2/sample_sections" / name
    raw = sample.read_bytes()
    assert b"/ToUnicode" in raw and b"/Subtype /Image" not in raw
    page = _pdf_stream._read_python(raw, 0)
    assert not page.incomplete and any("桥宽" in text for text in page.texts)
    assert any("梁高" in text for text in page.texts)
    draft = parse_bridge_pdf(sample)
    assert draft.mode == "VECTOR_EXTRACTED" and draft.girder_depth_mm == pytest.approx(height)
    assert len(draft.interior_voids_mm) == voids and len(draft.obstacles_mm) == ducts
    if ducts:
        assert draft.obstacles_mm[0][0] == pytest.approx((800., -215.))
    env = draft.confirm(human_confirmed=True, span_m=width/1000, rails=len(rails),
                        confirmed_envelope={"soffit_clearance_mm": 2275})
    assert verify_l4_envelope_sha256(env) and env["rail_seats_mm"] == rails
    assert env["soffit_clearance_mm"] == 2275 and not env["engineering_release"]
    assert len(env.get("interior_voids_mm", ())) == voids and len(env["obstacles"]) == ducts
    assert render_envelope_svg(env).count('class="section-void"') == voids
    assert len(env["vehicle_placement_region"]["support_segments_mm"]) == (1 if voids else 5)
    command = [sys.executable, "-B", "-X", "utf8", "-m", "IntelligentDesignEngine.deep_span.m4_facade.cli",
               "parse-pdf", "--request-json", "-"]
    result = subprocess.run(command, cwd=root, input=json.dumps(dict(pdf_path=str(sample))),
                            capture_output=True, encoding="utf8", timeout=60)
    assert result.returncode == 0, result.stdout[:400]
    answer = json.loads(result.stdout)
    assert answer["parse_mode"] == "VECTOR_EXTRACTED" and answer["requires_human_confirmation"]
    assert answer["rail_markers_x_mm"] == rails and answer["mm_per_point"] == 40
    assert answer["confirmed_envelope"] is None and answer["engineering_release"] is False
    assert answer["source_sha256"] == hashlib.sha256(raw).hexdigest()


def test_unicode_cmap_gbk_and_utf16_dimensions():
    from IntelligentDesignEngine.deep_span.l4_dxf._pdf_codecs import cmap, decode_text
    table = cmap(b"1 beginbfchar <01> <6865> endbfchar 2 beginbfrange "
                 b"<02><03>[<5BBD><0020>] <10><19><0030> endbfrange")
    assert decode_text(bytes.fromhex("0102031312101010"), table) == "桥宽 32000"
    for encoding in ("gbk", "utf-16", "utf-16-be", "utf-16-le"):
        assert decode_text("梁高 3450 毫米".encode(encoding)) == "梁高 3450 毫米"
    with pytest.raises(ValueError):
        cmap(b"1 beginbfrange <00000000> <FFFFFFFF> <0041> endbfrange")


@pytest.mark.parametrize("kind", range(5))
def test_pdf_all_png_row_filters_and_truncation(kind):
    from IntelligentDesignEngine.deep_span.l4_dxf._pdf_codecs import undo_predictor
    header = b"/DecodeParms << /Predictor 15 /Colors 1 /Columns 3 /BitsPerComponent 8 >>"
    # Original rows [10,20,30] and [12,26,43]. Predictions include the preceding row.
    encoded = ([12, 26, 43], [12, 14, 17], [2, 6, 13], [7, 10, 15], [2, 6, 13])[kind]
    data = bytes([0, 10, 20, 30, kind, *encoded])
    assert undo_predictor(header, data) == bytes([10, 20, 30, 12, 26, 43])
    with pytest.raises(ValueError):
        undo_predictor(header, data[:-1])


def test_pdf_object_stream_font_predictor_and_viewport_together(tmp_path, monkeypatch):
    import zlib
    from IntelligentDesignEngine.deep_span.l4_dxf import parse_bridge_pdf, _pdf_backends
    monkeypatch.setattr(_pdf_backends, "read_optional", lambda data, index, page: page)
    def stream(data, attrs=b""):
        raw = zlib.compress(data)
        return (b"<< /Length %d /Filter /FlateDecode " % len(raw)+attrs+b" >>\nstream\n"+raw+b"\nendstream")
    # One page and a CID font compressed in ObjStm. Chinese glyphs do not use Unicode CIDs.
    p = b"<</Type/Page/Parent 2 0 R/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>> "
    f = b"<</Type/Font/Subtype/Type0/ToUnicode 6 0 R>>"
    index = b"3 0 4 %d " % len(p)
    instructions = (b"q 70 75 355 124 re W n "
                    b"20 230 460 50 re S BT /F1 10 Tf 100 270 Td (B=43000 mm) Tj ET " +
                    _PDF_DECK+b"BT /F1 10 Tf 160 172 Td <0102> Tj ( 32000 mm) Tj ET Q")
    objects = {1: b"<</Type/Catalog/Pages 2 0 R>>",
               2: b"<</Type/Pages/Count 1/Kids[3 0 R]/MediaBox[0 0 500 300]>>",
               5: stream(b"\0"+instructions, b"/DecodeParms 8 0 R"),
               6: stream(b"2 beginbfchar <01><6865><02><5BBD> endbfchar"),
               7: stream(index+p+f, b"/Type /ObjStm /N 2 /First %d" % len(index)),
               8: b"<< /Predictor 15 /Columns %d >>" % len(instructions)}
    path = tmp_path / "viewport.pdf"
    path.write_bytes(b"%PDF-1.6\n"+b"".join(b"%d 0 obj\n" % n+o+b"\nendobj\n" for n, o in objects.items())+b"%%EOF")
    draft = parse_bridge_pdf(path)
    assert draft.mode == "VECTOR_EXTRACTED" and draft.mm_per_point == 100
    assert [a["value_mm"] for a in draft.dimension_annotations if a["kind"] == "width"] == [32000]
    assert draft.rail_markers_x_mm == (-5000., 5000.)


def test_mixed_layers_preserve_recess_service_and_explicit_obstacle_ignore_frame_and_cells():
    shape = [(-12000, 0), (-6000, 0), (-6000, 2200), (6000, 2200), (6000, 0), (12000, 0),
             (12000, 3700), (-12000, 3700)]
    drawing = write_ascii_dxf(lwpolylines=[
        dict(layer="主梁", vertices=shape, closed=True),
        dict(layer="0", vertices=[(-20000, -4000), (20000, -4000), (20000, 6000), (-20000, 6000)], closed=True),
        dict(layer="0", vertices=[(-9000, 400), (-7000, 400), (-7000, 3000), (-9000, 3000)], closed=True),
        dict(layer="0", vertices=[(-800, 800), (800, 800), (800, 1500), (-800, 1500)], closed=True),
        dict(layer="主梁_管廊", vertices=[(7200, 50), (8200, 50), (8200, 200), (7200, 200)], closed=True)],
        circles=[dict(center=(x, 0), radius=40, layer="BRIDGE_RAIL") for x in (-8500, 8500)])
    parsed = parse_dxf(drawing, strict=True)
    assert [p.layer for p in parsed.obstacles] == ["0", "主梁_管廊"]
    assert parsed.obstacles[0].bounds_mm["xmin_mm"] == -800
    assert parsed.rail_markers_x_mm == (-8500., 8500.)
    assert any("internal section void" in w for w in parsed.warnings)
    assert len(parsed.interior_voids_mm) == 1
    assert parsed.interior_voids_mm[0][0] == (-9000., 400.)
    assert any("drawing frame" in w for w in parsed.warnings)


def test_frozen_insert_and_off_layer_suppressed_before_expansion(tmp_path):
    ref = [(0, "BLOCK"), (2, "C"), (0, "CIRCLE"), (8, "0"), (10, 0), (20, 0), (40, 60), (0, "ENDBLK")]
    outlines = [(0, "LWPOLYLINE"), (8, "主梁"), (90, 4), (70, 1), (10,-10000),(20,0),(10,10000),(20,0),
                (10,10000),(20,2500),(10,-10000),(20,2500)]
    for i, layer in enumerate(("OLD_DUCT", "off", "电缆槽")):
        outlines += [(0,"INSERT"),(8,layer),(2,"C"),(10,500*i),(20,-400)]
    tables = "0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLAYER\n70\n2\n" \
             "0\nLAYER\n2\nold_duct\n70\n1\n62\n7\n0\nLAYER\n2\nOFF\n70\n0\n62\n-1\n" \
             "0\nENDTAB\n0\nENDSEC\n"
    text = _raw_dxf(ref, outlines).replace("0\nSECTION\n2\nBLOCKS", tables+"0\nSECTION\n2\nBLOCKS")
    source = tmp_path / "旧版断面.dxf"
    source.write_bytes(text.encode("gb18030"))
    parsed = parse_dxf_file(source, strict=True)
    assert parsed.source_sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert [p.layer for p in parsed.obstacles] == ["电缆槽"]
    escaped = parse_dxf(text.replace("主梁", r"\U+4E3B\U+6881"), strict=True)
    assert escaped.bridge_section.layer == "主梁" and escaped.obstacles == parsed.obstacles


def test_optional_joined_labels_cannot_erase_conflicting_measurements(tmp_path, monkeypatch):
    from IntelligentDesignEngine.deep_span.l4_dxf import parse_bridge_pdf, _pdf_backends, _pdf_stream

    def joined(data, index):
        page = _pdf_stream._read_python(data, index)
        page.texts = ["".join(page.texts)]
        return page

    monkeypatch.setattr(_pdf_backends, "_fitz", joined)
    path = _pdf_fixture(tmp_path / "joined.pdf", _PDF_DECK + b"BT (width 32000mm) Tj (depth 2300mm) Tj ET")
    draft = parse_bridge_pdf(path)
    assert draft.scale_source == "conflicting_dimensions" and draft.mm_per_point is None
    assert draft.mode == "PARTIAL_VECTOR_NEEDS_REVIEW" and draft.proposed_envelope is None


def test_unlabelled_sheet_in_layer_zero_never_replaces_girder_with_frame():
    sheet = [(-22000, -11500), (22000, -11500), (22000, 16500), (-22000, 16500)]
    box = [(-7800, 0), (7800, 0), (12000, 2700), (16000, 2900), (16000, 3200),
           (-16000, 3200), (-16000, 2900), (-12000, 2700)]
    cell = [(-5200, 300), (5200, 300), (7900, 2700), (-7900, 2700)]
    tray = [(-250, -500), (250, -500), (250, -80), (-250, -80)]
    tags = [tag for ring in [sheet, box, cell, tray] for tag in _box_tags("0", ring)]
    parsed = parse_dxf(_raw_dxf([], tags), strict=True)
    assert parsed.bridge_section.bounds_mm["xmax_mm"] == 16000
    assert parsed.interior_voids_mm == (tuple(cell),)
    assert len(parsed.obstacles) == 1 and parsed.obstacles[0].vertices == tuple(tray)
    assert any("drawing frame" in message for message in parsed.warnings)
    flat = [(-14000, 0), (14000, 0), (14000, 3000), (-14000, 3000)]
    parsed = parse_dxf(_raw_dxf([], _box_tags("0", flat)+_box_tags("0", cell)), strict=True)
    assert parsed.bridge_section.vertices == tuple(flat)


def test_external_block_with_definition_is_never_resolved():
    blocks = [(0, "BLOCK"), (2, "EXTERNAL"), (70, 4), (1, "xref.dwg"),
              *_box_tags("0", [(0, 0), (5, 0), (5, 5), (0, 5)]), (0, "ENDBLK")]
    with pytest.raises(DxfParseError, match="external references"):
        parse_dxf(_raw_dxf(blocks, [(0, "INSERT"), (2, "EXTERNAL"), (10, 0), (20, 0)]))


def test_binary_section_with_optional_low_level_reader_and_unsupported_fallback(tmp_path, monkeypatch):
    import importlib.util
    import struct
    from IntelligentDesignEngine.deep_span.l4_dxf import _dxf_geometry

    tags = [(0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, "AC1027"),
            (9, "$INSUNITS"), (70, 4), (0, "ENDSEC"), (0, "SECTION"), (2, "ENTITIES"),
            *_box_tags("主梁", [(-12000, 0), (12000, 0), (12000, 3000), (-12000, 3000)]),
            (0, "ENDSEC"), (0, "EOF")]
    raw = bytearray(b"AutoCAD Binary DXF\r\n\x1a\x00")
    for key, val in tags:
        raw.extend(struct.pack("<H", key))
        fmt = {10: "d", 20: "d", 70: "h", 90: "i"}.get(key)
        raw.extend(struct.pack("<"+fmt, val) if fmt else str(val).encode("utf8")+b"\0")
    path = tmp_path / "二进制断面.dxf"
    path.write_bytes(raw)
    if importlib.util.find_spec("ezdxf") is not None:
        result = parse_dxf_file(path, strict=True)
        assert result.bridge_section.layer == "主梁"
        assert result.bridge_section.bounds_mm["xmin_mm"] == -12000
        assert result.source_sha256 == hashlib.sha256(raw).hexdigest()
        assert any("Binary DXF" in w for w in result.warnings)
        with pytest.raises(DxfParseError, match="Binary DXF"):
            parse_dxf(bytes(raw[:-6]), strict=True)

    def absent(name):
        raise ImportError(name)
    monkeypatch.setattr(_dxf_geometry.importlib, "import_module", absent)
    with pytest.raises(DxfParseError, match="ezdxf"):
        parse_dxf_file(path)


@pytest.mark.parametrize("measurement,unit", [
    ("Deck width: 32000 mm", None),
    ("桥面全宽为３２米，梁高为３８００㎜", None),
    ("桥宽=32000，梁高=3800", "mm"),
    ("桥宽为32m，梁高3800", "mm"),
])
def test_pdf_large_detached_title_panel_and_chinese_units(tmp_path, measurement, unit):
    from IntelligentDesignEngine.deep_span.l4_dxf import parse_bridge_pdf
    text = (b"\xfe\xff" + measurement.encode("utf-16-be")).hex().encode()
    marks = b"BT /F1 10 Tf 20 200 Td <" + text + b"> Tj ET"
    sheet = b"8 8 484 284 re S 200 10 285 52 re S "
    source = _pdf_fixture(tmp_path / "title.pdf", sheet + _PDF_DECK + marks)
    page = parse_bridge_pdf(source, unit_hint=unit)
    assert page.mode == "VECTOR_EXTRACTED" and page.mm_per_point == 100
    assert page.girder_depth_mm == 3800 and page.soffit_span_mm == 16000
    assert len(page.obstacles_mm) == 2 and page.rail_markers_x_mm == (-5000., 5000.)
    assert [(a["kind"], a["value_mm"]) for a in page.dimension_annotations if a["kind"] == "width"] == [
        ("width", 32000)]
