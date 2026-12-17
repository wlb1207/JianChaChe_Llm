#!/usr/bin/env python3
"""Offline self-check & unit test suite for sw_associative_2d_exporter.py (zero SW COM launch)."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sw_associative_2d_exporter as exp


def test_orientation_and_gb_scale_selection():
    # JC-GD-NG top assembly: X=2142mm (along bridge), Y=9299mm (height), Z=20982mm (across bridge) -> MUST choose *Right!
    en, zh, pw, ph, pd = exp.choose_principal_view_from_extents(2142.0, 9299.3, 20982.1)
    assert en == "*Right" and zh == "*右视" and pw == 20982.1 and ph == 9299.3 and pd == 2142.0

    # Long beam along X: X=7220, Y=80, Z=80 -> *Front or *Top
    en2, _, pw2, _, _ = exp.choose_principal_view_from_extents(7220.0, 80.0, 80.0)
    assert en2 in ("*Front", "*Top") and pw2 == 7220.0

    # Bug #2 regression: 34-方管70×70×5×6575 (only section 70->80 changed!) MUST infer 6575mm length, NOT 1200mm!
    inferred = exp.infer_nominal_length_mm("34-方管70×70×5×6575", [("D1@草图1", 70.0, 80.0)])
    assert inferred == 6575.0, f"Expected 6575.0, got {inferred}"
    k_p05 = exp.pick_gb_scale_denominator(inferred, 400.0, "A3", width_fill_ratio=0.64, height_fill_ratio=0.40)
    assert k_p05 >= 25, f"6575mm beam on A3 must be >= 1:25 (was 1:{k_p05})"


def test_dfm_rules_csharp_parity_and_pending_markers():
    # Equal fillet bounds (5mm) must print "h_f = 5 mm", NOT "5.0~5.0 mm"
    pkg = exp.build_deterministic_dfm_notes(4, 6, [80.0, 80.0, 5.0], web_t=5.0, col70_t=5.0)
    codes = {s["code"]: s for s in pkg["standards"]}
    assert "GB/T 19804-2005" in codes and "2027-04-01" in codes["GB/T 19804-2005"]["status"]
    txt = pkg["note_block_text"]
    assert "h_f = 5 mm" in txt and "5.0~5.0" not in txt
    assert "待工艺确认" in txt and "毛坯下料长度" in txt and "2026±1 mm" in txt

    # Unequal thickness transition (chord 8mm vs web 5mm -> diff 3mm > 2mm allowed for t_min<=9)
    pkg_tr = exp.build_deterministic_dfm_notes(4, 6, [80.0, 80.0, 8.0], web_t=5.0, col70_t=5.0)
    assert "DFM-WELD-TRANSITION" in {n["rule_id"] for n in pkg_tr["verified_notes"]}

    # Thin-wall 4mm dynamic weld conflict + Hybrid steel/Al anti-galvanic
    pkg_thin = exp.build_deterministic_dfm_notes(4, 6, [80.0, 80.0, 4.0], web_t=4.0, col70_t=4.0, walkway_material="5083-H111")
    rids = {n["rule_id"] for n in pkg_thin["verified_notes"]}
    assert "DFM-WELD-FILLET-CONFLICT" in rids and "DFM-HYBRID-GALVANIC" in rids

    # All-Al + 7075 unweldable block
    pkg_al = exp.build_deterministic_dfm_notes(4, 5, [80.0, 80.0, 6.0], 6.0, 6.0, "7075-T6", "7075-T6")
    assert "PEND-AL7075-BLOCK" in {p["id"] for p in pkg_al["pending_confirmations"]}
    assert "DFM-AL-HAZ" in {n["rule_id"] for n in pkg_al["verified_notes"]}


def test_sheet_plan_on_real_v3_model_and_audit():
    v3_model = Path(r"E:\SolidWorks_CAD_Workspace\models\drawing_t4_20261211_v3")
    v3_audit = Path(r"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1\drawing_t4_20261211_v3_audit.json")
    assert v3_model.is_dir() and v3_audit.is_file()

    audit_data = json.loads(v3_audit.read_text(encoding="utf-8"))
    plan = exp.build_sheet_plan(v3_model, audit_data, n1=4, n2=6)
    core = [s for s in plan if not s.is_changed_part_detail]
    details = [s for s in plan if s.is_changed_part_detail]
    assert len(core) == 4 and len(details) == 19
    assert core[0].principal_view == "*Right"
    # Verify P05 (6575mm beam) no longer has 1:5 bug!
    p34 = next(s for s in details if "6575" in s.title)
    assert p34.recommended_scale_den >= 25, f"6575 beam scale wrong: {p34.scale_label}"
    for s in plan:
        assert Path(s.model_abs_path).is_file()

    with tempfile.TemporaryDirectory() as td:
        rc = exp.main([
            "--model-root", str(v3_model),
            "--audit-json", str(v3_audit),
            "--brep-json", r"E:\SolidWorks_CAD_Workspace\exports\stage1_dimension_function_20261211\三维实测与坐标基准.json",
            "--out-dir", td,
            "--plan-only",
        ])
        assert rc == 0
        md = (Path(td) / "associative_2d_plan_report.md").read_text(encoding="utf-8")
        assert "20982.1" in md and "*Right" in md


def test_four_metric_associativity_audit():
    ok = exp.evaluate_four_metric_associativity(
        expected_dims_mm={"mutated_length_mm": 7520.0},
        drawing_readback_dims_mm={"mutated_length_mm": 7520.0},
        present_annotations=["GB_TITLE_BLOCK", "ASSOCIATIVE_VIEWS", "MODEL_DRIVEN_DIMS"],
        required_annotations=["GB_TITLE_BLOCK", "ASSOCIATIVE_VIEWS", "MODEL_DRIVEN_DIMS"],
        cad_bom_counts={"5-方管": 1},
        drawing_bom_counts={"5-方管": 1},
        drawing_all_text_tokens=["D1=7520.00"],
        forbidden_stale_tokens=["=7220.00"],
    )
    assert ok.passed and ok.stale_annotation_count == 0 and ok.bom_diff_count == 0


def test_continuous_midspan_and_arm_delta_support():
    pkg = exp.build_deterministic_dfm_notes(
        4, 5, [80.0, 80.0, 5.0], web_t=5.0, col70_t=5.0,
        inner_delta_mm=200.0, arm_delta_mm=10.0,
    )
    rids = {n["rule_id"] for n in pkg["verified_notes"]}
    assert "DFM-CONTINUOUS-SPAN" in rids
    assert "ΔL=+200.0 mm" in pkg["note_block_text"]
    assert "ΔL_arm=+10.0 mm" in pkg["note_block_text"]

    # Token-aware CJK wrapping must never split "1:30" or "90°" across lines
    wrapped = exp._wrap_cjk_note("图样关联三维实体外廓实测：Lx=80.0 mm, Ly=80.0 mm, Lz=6975.0 mm | 主视图=*Right (旋转90°横排) | 比例=1:30", 46)
    assert "1:30" in wrapped and "90°" in wrapped and "1\n:30" not in wrapped and "90\n°" not in wrapped

    # Real Phase2_P0_G4600_N45_80x80 model + audit must pick up 7-central-bay / 21-central-bay
    g46_model = Path(r"E:\SolidWorks_CAD_Workspace\models\Phase2_P0_G4600_N45_80x80")
    g46_audit = Path(r"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1\Phase2_P0_G4600_N45_80x80_audit.json")
    if g46_model.is_dir() and g46_audit.is_file():
        audit_data = json.loads(g46_audit.read_text(encoding="utf-8"))
        plan = exp.build_sheet_plan(g46_model, audit_data, n1=4, n2=5)
        detail_names = [Path(s.model_abs_path).name for s in plan if s.is_changed_part_detail]
        assert "7-central-bay.SLDPRT" in detail_names or "21-central-bay.SLDPRT" in detail_names, (
            f"Expected central-bay edited parts in detail sheets, got {detail_names}"
        )


if __name__ == "__main__":
    for fn in (
        test_orientation_and_gb_scale_selection,
        test_dfm_rules_csharp_parity_and_pending_markers,
        test_sheet_plan_on_real_v3_model_and_audit,
        test_four_metric_associativity_audit,
        test_continuous_midspan_and_arm_delta_support,
    ):
        fn()
        print("PASS", fn.__name__)
    print("ALL 5 OFFLINE ASSOCIATIVE 2D TESTS PASSED (POST-AUDIT)")
