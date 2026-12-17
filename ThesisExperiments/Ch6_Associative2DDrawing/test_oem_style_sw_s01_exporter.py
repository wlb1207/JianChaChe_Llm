"""Lightweight offline self-checks for oem_style_sw_s01_exporter geometry & transforms."""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oem_style_sw_s01_exporter as mod


def test_bridge_outer_and_chambers_symmetry_and_extents() -> None:
    spec = mod.BridgeCrossSectionSpec(
        project_name="TestBridge",
        doc_no="JC4.6.0",
        bottom_width_mm=7400.0,
        web_top_width_mm=11000.0,
        deck_total_width_mm=16420.0,
        girder_height_mm=3400.0,
        walkway_to_soffit_mm=2000.0,
    )
    outer = mod.build_bridge_outer_polygon_sy(spec)
    ss = [p[0] for p in outer]
    ys = [p[1] for p in outer]
    assert math.isclose(max(ss) - min(ss), 16420.0, abs_tol=1e-6)
    assert math.isclose(min(ys), 2000.0, abs_tol=1e-6)
    assert math.isclose(max(ys), 2000.0 + 3400.0 + 900.0, abs_tol=1e-6)
    # Exact flat gutter shelf at Y = h + hg = 5400 mm exists for exact 3400 mm vertical girder-height dim
    assert any(math.isclose(y, 5400.0, abs_tol=1e-6) for y in ys)
    # Symmetric about S=0
    assert math.isclose(min(ss) + max(ss), 0.0, abs_tol=1e-6)

    chambers = mod.build_bridge_chamber_polygons_sy(spec)
    assert len(chambers) == 2  # twin-cell for bottom_width >= 6000 mm
    for cell in chambers:
        assert all(2000.0 < y < 5400.0 for _, y in cell)


def test_streamlined_box_single_cell() -> None:
    spec = mod.BridgeCrossSectionSpec(
        project_name="Streamlined",
        doc_no="JC3.2.0",
        bottom_width_mm=5200.0,
        web_top_width_mm=5200.0,
        deck_total_width_mm=14000.0,
        girder_height_mm=2800.0,
        walkway_to_soffit_mm=1900.0,
        is_streamlined_box=True,
        nose_tip_height_mm=2100.0,
    )
    outer = mod.build_bridge_outer_polygon_sy(spec)
    assert math.isclose(max(p[0] for p in outer) - min(p[0] for p in outer), 14000.0, abs_tol=1e-6)
    chambers = mod.build_bridge_chamber_polygons_sy(spec)
    assert len(chambers) == 1


def test_sw_xform_row_vector_and_scale() -> None:
    # 90-deg rotation + translation + scale=0.01 (1:100 view transform)
    a = [
        0.0, 0.0, 1.0,
        0.0, 1.0, 0.0,
        -1.0, 0.0, 0.0,
        0.168, 0.208, 0.0,
        0.01, 0.0, 0.0, 0.0,
    ]
    sx, sy, sz = mod._apply_sw_xform((0.0, 2.0, 8.21), a)
    assert math.isclose(sx, 0.168 - 0.0821, abs_tol=1e-9)
    assert math.isclose(sy, 0.208 + 0.02, abs_tol=1e-9)
    assert math.isclose(sz, 0.0, abs_tol=1e-9)


def test_drawing_spec_and_qa_gate() -> None:
    spec = mod.load_drawing_spec()
    assert spec["globalStyle"]["paperSize"] == "A1"
    assert spec["globalStyle"]["arrowStyle"] == "CLOSED_FILLED_MECHANICAL"
    assert spec["globalStyle"]["forbidChinesePrefixOnDimensionLine"] is True
    s01 = spec["sheets"]["S01"]
    assert len(s01["mandatoryDimensions"]) == 16
    assert all(d.get("dimTextPrefix", "") == "" for d in s01["mandatoryDimensions"])
    targets = {d["key"]: 1000.0 for d in s01["mandatoryDimensions"]}
    good_obs = dict(targets)
    qa_ok = mod.run_drawing_qa_gate(spec, good_obs, targets, 6599.8, 6599.8, {"slddrw": True, "dwg": True, "pdf": True})
    assert qa_ok["qa_passed"] is True and qa_ok["mandatory_passed"] == 16
    bad_obs = {**targets, "walkway_to_soffit_mm": 1004.0}
    qa_bad = mod.run_drawing_qa_gate(spec, bad_obs, targets, 6599.8, 6599.8, {"slddrw": True, "dwg": True, "pdf": True})
    assert qa_bad["qa_passed"] is False and any("walkway_to_soffit_mm" in x for x in qa_bad["out_of_tolerance_dims"])
    # Check I28b rail + hanger pedestal closed polygon symmetry and height
    rpts = mod.build_rail_profile_polygon_sy(2300.0, 1418.0, 2000.0)
    assert math.isclose(min(y for _, y in rpts), 1418.0, abs_tol=1e-6)
    assert math.isclose(max(y for _, y in rpts), 2000.0, abs_tol=1e-6)
    assert math.isclose(0.5 * (min(s for s, _ in rpts) + max(s for s, _ in rpts)), 2300.0, abs_tol=1e-6)


if __name__ == "__main__":
    test_bridge_outer_and_chambers_symmetry_and_extents()
    test_streamlined_box_single_cell()
    test_sw_xform_row_vector_and_scale()
    test_drawing_spec_and_qa_gate()
    print("ALL 4 OEM-STYLE S01 + QA GATE UNIT TESTS PASSED")
