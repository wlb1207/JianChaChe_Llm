"""Credential-free acceptance checks for the Stage T2 m2_vision artifacts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
import matplotlib.pyplot as plt

from IntelligentDesignEngine.deep_span.m2_vision import ENGINEERING_RELEASE
from IntelligentDesignEngine.deep_span.m2_vision.drawing_conflict import SCENARIOS, _box_section
from IntelligentDesignEngine.deep_span.m2_vision.renderer_3d import SPECS


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "m2_vision"
EVIDENCE = ROOT / "docs" / "deep_span_m2_vision_evidence.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _evidence() -> dict:
    return json.loads(EVIDENCE.read_text(encoding="utf-8"))


def test_stage_is_non_release_and_has_six_vehicle_specs() -> None:
    assert ENGINEERING_RELEASE is False
    assert len(SPECS) == 6
    assert [spec.code for spec in SPECS] == [
        "V01_HEALTHY_23M_COASTAL",
        "V02_HEALTHY_35M_SWAY_OPT",
        "V03_DEFECT_LOW_HEADER_HEADROOM",
        "V04_DEFECT_DISCONNECTED_STAIR_LEG",
        "V05_DEFECT_ROOT_HOTSPOT_WHIP",
        "V05R_REPAIRED",
    ]


def test_all_18_pngs_are_high_resolution_and_unique() -> None:
    paths = sorted((DOCS / "drawings").glob("D*.png"))
    paths += sorted((DOCS / "renders_blind").glob("V*_blind.png"))
    paths += sorted((DOCS / "renders").glob("V*.png"))
    assert len(paths) == 18
    assert {path.suffix for path in paths} == {".png"}
    sizes = {Image.open(path).size for path in paths}
    assert (2400, 1320) in sizes
    assert (2400, 1500) in sizes
    assert len({_sha256(path) for path in paths}) == 18


def test_evidence_contains_live_receipts_and_fea_recompute_proof() -> None:
    evidence = _evidence()
    assert evidence["engineering_release"] is False
    assert len(evidence["native_vlm"]["calls"]) == 19
    assert len(evidence["drawing_audits"]) == 6
    assert len(evidence["vehicles"]) == 6
    assert all(row["vlm"]["vision_mode"] == "native_vlm" for row in evidence["drawing_audits"])
    assert all(row["vision_mode"] == "native_vlm" for row in evidence["native_vlm"]["calls"])
    assert all(row["nonzero"] for row in evidence["fea_recompute_diff"])
    summary = evidence["visual_summary"]
    assert isinstance(summary["blind_misses"], list)
    assert isinstance(summary["blind_false_rejects"], list)
    assert 0.0 <= summary["blind_visual_only_recall_pct"] <= 100.0
    assert 0.0 <= summary["blind_false_reject_rate_pct"] <= 100.0
    assert 0.0 <= summary["blind_spatial_localization_pct"] <= 100.0
    assert summary["annotated_recall_pct"] == 100.0
    assert summary["annotated_spatial_localization_pct"] == 100.0
    assert evidence["visual_summary"]["annotated_false_reject_rate_pct"] == 0.0


def test_requested_vehicle_thresholds_and_conflict_cases() -> None:
    evidence = _evidence()
    drawings = {row["code"]: row for row in evidence["drawing_audits"]}
    assert set(drawings) == {
        "D01_CONSISTENT_SINGLEBOX",
        "D02_CONFLICT_RAIL_GAUGE",
        "D03_CONFLICT_HIDDEN_BARRIER",
        "D04_CONFIRMED_ZERO_VS_UNSPECIFIED",
        "D05_UNIT_TRAP_MM_M",
        "D06_SLOPED_ASYM_CONFLICT",
    }
    assert len({row["sha256"] for row in drawings.values()}) == 6
    assert drawings["D01_CONSISTENT_SINGLEBOX"]["conflict_detected"] is False
    assert all(drawings[code]["conflict_detected"] for code in (
        "D02_CONFLICT_RAIL_GAUGE",
        "D03_CONFLICT_HIDDEN_BARRIER",
        "D06_SLOPED_ASYM_CONFLICT",
    ))
    assert drawings["D04_CONFIRMED_ZERO_VS_UNSPECIFIED"]["conflict_detected"] is False
    assert drawings["D05_UNIT_TRAP_MM_M"]["conflict_detected"] is False
    vehicles = {row["spec"]["code"]: row for row in evidence["vehicles"]}
    assert vehicles["V01_HEALTHY_23M_COASTAL"]["metrics"]["headroom_mm"] == 1830
    assert vehicles["V02_HEALTHY_35M_SWAY_OPT"]["metrics"]["headroom_mm"] == 1830
    assert vehicles["V03_DEFECT_LOW_HEADER_HEADROOM"]["metrics"]["headroom_mm"] == 1610
    assert vehicles["V04_DEFECT_DISCONNECTED_STAIR_LEG"]["metrics"]["rung_pitch_mm"] >= 1200
    assert vehicles["V04_DEFECT_DISCONNECTED_STAIR_LEG"]["metrics"]["seat_gap_mm"] == 1300
    v05 = vehicles["V05_DEFECT_ROOT_HOTSPOT_WHIP"]["metrics"]
    repaired = vehicles["V05R_REPAIRED"]["metrics"]
    assert v05["peak_stress_mpa"] > 300 and v05["frf_z_mm_s2_per_n"] > 10
    assert (repaired["peak_stress_mpa"] <= 235
            and repaired["frf_z_mm_s2_per_n"] <= 6
            and repaired["frf_y_mm_s2_per_n"] <= 6)


def test_d06_webs_are_positive_and_vehicle_baselines_are_distinct() -> None:
    scenario = next(item for item in SCENARIOS if item.code == "D06_SLOPED_ASYM_CONFLICT")
    fig, ax = plt.subplots()
    try:
        width_half = scenario.width_truth_mm / 2.0
        slope = scenario.slope_pct / 100.0
        section = _box_section(ax, scenario, width_half, -slope * width_half, slope * width_half)
        assert section["web_thickness"] >= 350.0
        assert section["inner_left_top"] > section["outer_left_top"]
        assert section["inner_left_bottom"] > section["outer_left_bottom"]
        assert section["inner_right_top"] < section["outer_right_top"]
        assert section["inner_right_bottom"] < section["outer_right_bottom"]
    finally:
        plt.close(fig)

    assert SPECS[0].bridge_index == 1
    assert SPECS[1].bridge_index == 0
    evidence = _evidence()
    vehicles = {row["spec"]["code"]: row for row in evidence["vehicles"]}
    v01 = vehicles["V01_HEALTHY_23M_COASTAL"]["metrics"]
    v02 = vehicles["V02_HEALTHY_35M_SWAY_OPT"]["metrics"]
    assert v01["bridge_span_mm"] == 23500
    assert v02["bridge_span_mm"] == 35400
    assert v01["mass_kg"] != v02["mass_kg"]
    assert v01["bridge_material_tower"] == "6061-T6"
    assert v01["bridge_material_deck"] == "5052-H32"


def test_renderer_has_no_synthetic_geometry_or_conditional_visual_cues() -> None:
    source = (ROOT / "IntelligentDesignEngine/deep_span/m2_vision/renderer_3d.py").read_text(encoding="utf-8")
    for forbidden in ("m2_visual_", "_add_end_wing_solids", "_draw_wing_overlay",
                      "stress_peak_hot", "mode_peak_hot", "ax_c.scatter", "limit=7000"):
        assert forbidden not in source
    assert "node_stress" in source
    assert "for sub in range(4)" in source
    assert "ListedColormap" in source
    assert "zsort=\"average\"" in source
    assert "azim=90" in source


def _rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


def test_r3_ladder_and_severed_leg_pixels_are_visible() -> None:
    blind = DOCS / "renders_blind"
    v01 = _rgb(blind / "V01_HEALTHY_23M_COASTAL_blind.png")[100:700, 1200:2400]
    orange = ((v01[:, :, 0] > 180) & (v01[:, :, 1] > 70) &
              (v01[:, :, 1] < 180) & (v01[:, :, 2] < 80))
    assert int(orange.sum()) > 500

    v02 = _rgb(blind / "V02_HEALTHY_35M_SWAY_OPT_blind.png")
    v04 = _rgb(blind / "V04_DEFECT_DISCONNECTED_STAIR_LEG_blind.png")
    crop02 = v02[600:660, 1200:2400]
    crop04 = v04[600:660, 1200:2400]
    studio = np.array([244, 247, 250], dtype=np.int16)
    bg02 = np.linalg.norm(crop02.astype(np.int16) - studio, axis=2) < 18
    bg04 = np.linalg.norm(crop04.astype(np.int16) - studio, axis=2) < 18
    assert int(bg04.sum()) > int(bg02.sum())

    from IntelligentDesignEngine.deep_span.m2_vision import renderer_3d as renderer
    spec = next(item for item in SPECS if item.code.startswith("V04_"))
    c, vehicle, zones, built = renderer._make_design(spec)
    parts = built["package"]["parts"]
    renderer._header_mutation(parts, spec.header_soffit_mm)
    mutation = renderer._v04_display_mutation(parts)
    severed = [p for p in parts if p.get("kind") == "tower post severed"]
    assert mutation["severed_post_ids"]
    assert severed
    assert min(renderer._part_geometry(part)[0][:, 1].min() for part in severed) >= 2400.0


def test_r4_v05_hotspot_pixels_and_healthy_zero_hot_pixels() -> None:
    blind = DOCS / "renders_blind"
    def hotspot_count(path: Path) -> int:
        # Exclude the neutral coordinate triad at the left of Panel C.  The
        # remaining C-panel region contains only the physical stress tubes.
        c = _rgb(path)[750:1500, 540:1080]
        saturation = c.max(axis=2) - c.min(axis=2)
        mask = ((c[:, :, 0] > 140) & (c[:, :, 1] < 190) &
                (c[:, :, 2] < 130) & (saturation > 50))
        return int(mask.sum())
    assert hotspot_count(blind / "V05_DEFECT_ROOT_HOTSPOT_WHIP_blind.png") > 300
    assert hotspot_count(blind / "V01_HEALTHY_23M_COASTAL_blind.png") == 0
    assert hotspot_count(blind / "V02_HEALTHY_35M_SWAY_OPT_blind.png") == 0
    assert hotspot_count(blind / "V05R_REPAIRED_blind.png") == 0


def test_r4_annotated_metrics_are_dynamic_and_typo_is_absent() -> None:
    source = (ROOT / "IntelligentDesignEngine/deep_span/m2_vision/renderer_3d.py").read_text(encoding="utf-8")
    assert '"151 MPa"' not in source
    assert '"1.73"' not in source
    assert 'f"Peak {stress:.1f} MPa OK"' in source
    assert 'f"FRF Z {frf_z:.2f} OK"' in source
    drawing_source = (ROOT / "IntelligentDesignEngine/deep_span/m2_vision/drawing_conflict.py").read_text(encoding="utf-8")
    assert "无声障" not in drawing_source
    assert "\\u65e0\\u58f0\\u969c" not in drawing_source


def test_r6_drawing_layout_gates_are_present() -> None:
    drawing_source = (ROOT / "IntelligentDesignEngine/deep_span/m2_vision/drawing_conflict.py").read_text(encoding="utf-8")
    assert "_assert_callout_bboxes_do_not_overlap" in drawing_source
    assert "padding_px=4.0" in drawing_source
    assert "get_bbox_patch" in drawing_source
    assert "_m2_dimension_arrow_points" in drawing_source
    assert "_m2_frame_data" in drawing_source
    assert "_m2_width_dimension" in drawing_source
    assert "_m2_rail_boxes" in drawing_source
    assert "_m2_sound_barrier_top" in drawing_source
    assert "ax.transData.transform" in drawing_source
    assert "note_x = -W * .37" in drawing_source
    assert "label_offset: float = 240.0" in drawing_source
    assert "gauge_label_offset = 240.0" in drawing_source
    assert "frame_top = width_y + 1250.0" in drawing_source
    assert "frame_bottom = min(block_y, min_label_y) - 700.0" in drawing_source
    assert "frame_right = max(depth_x + 4600.0, W + 6800.0)" in drawing_source
    assert "depth_x = max(W + 2500.0, right_rail_x + 6800.0)" in drawing_source
    assert "box[0] < rail_box[2] + 8.0" in drawing_source
    assert "width_y_px < barrier_y_px + 10.0" in drawing_source
    renderer_source = (ROOT / "IntelligentDesignEngine/deep_span/m2_vision/renderer_3d.py").read_text(encoding="utf-8")
    assert "__badge_boxes__" in renderer_source
    assert "callout_rects" in renderer_source
    assert "overlaps panel badge" in renderer_source

