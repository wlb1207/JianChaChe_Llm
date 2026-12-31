"""V4 metadata, annotation binding and dimensional provenance without a CAD process."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sw_associative_2d_exporter as exp
import v4_drawing_metadata as v4


def part(**updates):
    row = dict(part_key="beam", file_name="34-方管70×70×5×6575.SLDPRT", part_no="V4-01-AA03",
               material_grade="Q355B", section_spec="RHS 80x80x5", cut_angles_deg=[30, 22.5],
               weld_grade="WPS", coating_spec="inland DFT 240 um", fastener_grade="N/A",
               tolerance_spec="m/K", norm_clause_ids=["A", "B"], ref_only=False, bom_exclude=False,
               stock_length_mm=6800, engineering_release=False)
    return {**row, **updates}


def plan(root, row):
    return exp.build_sheet_plan(root, v4_manifest={"parts": [row], "engineering_release": False})[0]


def test_manifest_prpsheet_links_and_brep_override_legacy_name(tmp_path):
    data = {"parts": [part()], "design_id": "demo", "engineering_release": False}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data), encoding="utf-8-sig")
    brep = tmp_path / "brep.json"
    brep.write_text(json.dumps({"parts": {"beam": {"measured_3d_extents_mm": {"Lx": 80, "Ly": 80, "Lz": 6975}}}}))
    assert exp.main(["--plan-only", "--model-root", str(tmp_path), "--out-dir", str(tmp_path),
                     "--v4-manifest", str(manifest), "--brep-json", str(brep)]) == 0
    saved = json.loads((tmp_path / "associative_2d_manifest.json").read_text("utf-8"))
    assert saved["engineering_release"] is False and saved["sheet_count"] == 1 and saved["live_export"] is None
    sheet, = saved["sheets"]
    assert "V4-01-AA03" in sheet["title"] and "6975 mm" in sheet["title"] and "6575" not in sheet["title"]
    assert "6575" in sheet["model_rel_path"]  # the read-only reference is still the actual file
    assert sheet["recommended_scale_den"] == 30 and sheet["length_mm"] == 6975
    assert sheet["custom_properties"] == {
        "PartNo": "V4-01-AA03", "MaterialGrade": "Q355B", "SectionSpec": "RHS 80x80x5",
        "CutAnglesDeg": "30.000000 / 22.500000", "WeldGrade": "WPS", "CoatingSpec": "inland DFT 240 um",
        "FastenerGrade": "N/A", "ToleranceSpec": "m/K", "NormClauseIds": "A | B",
        "BOM": "Include", "Ref_Only": "False",
    }
    assert sheet["prpsheet_links"] == {k: f'$PRPSHEET:"{k}"' for k in sheet["custom_properties"]}


def test_shortening_and_legacy_fallback_are_distinct(tmp_path):
    row = part(verified_custom_properties={"PartNo": "NEW", "LengthMm": 2100, "MaterialGrade": "Q460C"})
    sheet = plan(tmp_path, row)
    assert sheet.length_mm == 2100 and "NEW" in sheet.title and sheet.recommended_scale_den == 10
    assert sheet.custom_properties["MaterialGrade"] == "Q460C"
    assert plan(tmp_path, {**row, "brep_length_mm": 1350}).length_mm == 1350
    assert exp.infer_nominal_length_mm("X-6575", [], measured_length_mm=1250) == 1250
    assert exp.infer_nominal_length_mm("X-6575", [("MemberLength@Extrude", 6575, 1320)]) == 1320
    assert exp.infer_nominal_length_mm("X-6575", [("D1", 70, 80)]) == 6575


def test_legacy_audit_accepts_inline_verified_properties(tmp_path):
    name = part()["file_name"]
    (tmp_path / name).touch()
    audit = {"parts": [{"part": name, "changes": [["t", 4, 5]], "brep_length_mm": 6975,
                        "custom_properties": {"PartNo": "B-12", "MaterialGrade": "Q355B"}}]}
    sheets = exp.build_sheet_plan(tmp_path, audit)
    assert len(sheets) == 5 and sheets[-1].length_mm == 6975
    assert "B-12" in sheets[-1].title and "6575" not in sheets[-1].title


def test_assembly_readback_and_reference_exclusion(tmp_path):
    data = {"documents": {"SubAsm_R": {"properties": {"BOM": "Exclude", "Ref_Only": "True",
            "PartNo": "Ref01", "engineering_release": "false"}, "creation": {"save": {
                "path": "E:/other/subassemblies/SubAsm_R.SLDASM"}}}}, "engineering_release": False}
    sheet, = exp.build_sheet_plan(tmp_path, v4_manifest=data)
    assert not sheet.include_bom and not sheet.is_changed_part_detail
    assert sheet.model_abs_path == str(tmp_path / "subassemblies" / "SubAsm_R.SLDASM")
    assert sheet.prpsheet_links["BOM"] == '$PRPSHEET:"BOM"'


@pytest.mark.parametrize("changes", [
    {"engineering_release": True}, {"properties": {"engineering_release": "true"}},
    {"bom_exclude": True}, {"brep_length_mm": -1}, {"brep_length_mm": float("nan")},
    {"file_name": "../other.SLDPRT"}, {"cut_angles_deg": [1, 91]},
])
def test_bad_metadata_is_not_silently_used(tmp_path, changes):
    with pytest.raises(ValueError):
        plan(tmp_path, part(**changes))


def test_signed_input_is_checked_before_planning(tmp_path):
    data = {"schema_version": "m4_cad_sw.r2", "engineering_release": False, "parts": [part()]}
    data["manifest_sha256"] = v4.canonical_digest(data)
    assert len(exp.build_sheet_plan(tmp_path, v4_manifest=data)) == 1
    data["parts"][0]["material_grade"] = "changed"
    with pytest.raises(ValueError, match="SHA-256"):
        exp.build_sheet_plan(tmp_path, v4_manifest=data)


def test_sw_readback_uses_resolved_configuration_then_document():
    class Manager:
        def __init__(self, config):
            self.config = config

        def Get5(self, key, cached):
            assert cached is False
            values = {"": {"MaterialGrade": "Q355B", "PartNo": "AA", "Ref_Only": "False"},
                      "cfg": {"PartNo": "BB"}}
            value = values[self.config].get(key, "")
            return 2, "unresolved" if value else "", value, True

    model = SimpleNamespace(Extension=SimpleNamespace(CustomPropertyManager=Manager),
                            GetCustomInfoValue=lambda scope, key: "m/K" if key == "ToleranceSpec" else "")
    assert exp.read_sw_custom_properties(model, "cfg") == {
        "MaterialGrade": "Q355B", "PartNo": "BB", "ToleranceSpec": "m/K", "Ref_Only": "False"}


def test_template_preserves_model_links_and_flags_unresolved_fields(tmp_path, monkeypatch):
    sheet = plan(tmp_path, part())
    values = sheet.custom_properties.copy()
    stored = {}
    manager = SimpleNamespace(Add3=lambda k, _, value, mode: stored.update({k: value}) or 0)
    notes = [SimpleNamespace(GetText="旧图号", PropertyLinkedText='$PRP:"图样代号"'),
             SimpleNamespace(GetText="未指定", PropertyLinkedText='材质 $PRPSHEET:"Material"'),
             SimpleNamespace(GetText="old", PropertyLinkedText='A=$PRPSHEET:"BOM" B=$PRPSHEET:"Ref_Only"')]
    notes.extend(SimpleNamespace(GetText=k, PropertyLinkedText="") for k in v4.V4_FIELDS)
    formatted = []
    for note in notes:
        note.GetTextFormat = SimpleNamespace(CharHeight=.004)
        note.SetTextFormat = lambda index, fmt: formatted.append((index, fmt.CharHeight))
    view = SimpleNamespace(GetNotes=notes)
    current = SimpleNamespace()
    drawing = SimpleNamespace(GetCurrentSheet=current, Extension=SimpleNamespace(CustomPropertyManager=lambda _: manager),
                              GetFirstView=view, EditSheet=lambda: None, EditTemplate=lambda: None)
    monkeypatch.setattr(exp, "_sw_helpers", lambda: (None, None, None, getattr, None))
    bound = exp._populate_gb_titleblock(drawing, sheet, {}, 30, model_values=values, main_view_name="Front")
    assert current.CustomPropertyView == "Front" and stored["engineering_release"] == "false"
    assert (0, .0026) in formatted and notes[0].GetTextFormat.CharHeight == .0026
    assert stored["材料"] == "Q355B" and stored["图样代号"] == values["PartNo"]
    assert notes[0].PropertyLinkedText == '$PRPSHEET:"PartNo"'
    assert notes[1].PropertyLinkedText == '材质 $PRPSHEET:"MaterialGrade"'
    assert not bound["verified"]
    for note in notes:
        note.GetText = exp._PROP_TOKEN.sub(lambda m: values[m[1]], note.PropertyLinkedText)
    exp._verify_titleblock(drawing, bound, values)
    assert set(bound["bound_prpsheet"]) == set(v4.V4_FIELDS) and bound["verified"]
    notes[0].GetText = "stale-6575"
    exp._verify_titleblock(drawing, bound, values)
    assert not bound["verified"] and "unresolved:PartNo" in bound["errors"]
    del values["CoatingSpec"]
    bound = exp._populate_gb_titleblock(drawing, sheet, {}, 30, model_values=values, main_view_name="Front")
    assert bound["links"]["CoatingSpec"] == '$PRP:"CoatingSpec"'
    assert bound["manifest_only"] == ["CoatingSpec"] and not bound["verified"]


def test_brep_support_points_in_meters_include_every_body(monkeypatch):
    class Body:
        def __init__(self, low, high):
            self._oleobj_ = self
            self.bounds = (low, high)

        def Invoke(self, dispid, _, kind, ret, *args):
            assert dispid == 101 and kind == 1 and ret
            for i in range(3):
                args[3 + i].value = self.bounds[int(args[i] > 0)][i]
            return True

    pc = SimpleNamespace(VT_BYREF=1, VT_R8=2)
    win = SimpleNamespace(client=SimpleNamespace(VARIANT=lambda _, x: SimpleNamespace(value=x)))
    monkeypatch.setattr(exp, "_sw_helpers", lambda: (pc, win))
    bodies = [Body((0, 0, -0.4), (.08, .08, 0)), Body((0, 0, 0), (.08, .08, 6.575))]
    assert exp._brep_extents_mm(SimpleNamespace(GetBodies2=lambda *_: bodies)) == (80, 80, 6975)


def test_projected_views_use_distinct_component_instances_and_actual_view_scales(monkeypatch):
    import oem_style_sw_s01_exporter as oem

    monkeypatch.setattr(exp, "_sw_helpers", lambda: (None, None, None, getattr, None))

    def vertices(view, component, world, skip_comp_xform_if_unmapped):
        return [{"sx": 0, "sy": 0}, {"sx": view.width, "sy": .003}]

    monkeypatch.setattr(oem, "_extract_view_vertices", vertices)
    views = [SimpleNamespace(width=.1, ScaleDecimal=1/d, GetVisibleComponents=[SimpleNamespace(Name2=name)])
             for d, name in [(5, "box-1"), (10, "box-2"), (5, "box-1")]]
    result = exp._projected_geometry(views, True)
    assert result["body_count"] == 2 and result["views_mm"] == [[500, 15], [1000, 30], [500, 15]]
    assert exp._projected_geometry(views[:2], False)["views_mm"] == []
    views[1].GetVisibleComponents = []
    assert exp._projected_geometry(views, False)["views_mm"] is None


def test_v4_detail_scale_includes_the_unfolded_view_and_lower_annotation_band():
    # The 120 by 88 mm silhouette alone fits 1:1, but its 88 mm depth
    # causes the lower view to overlap the main view and the drawing note.
    assert exp._detail_scale_with_depth(120, 88, 88, "A3") == 2
    assert exp._detail_scale_with_depth(70, 66, 30, "A3") == 1
    assert exp._detail_scale_with_depth(8558.852, 160, 80, "A3") == 40


def test_import_keeps_associative_blank_and_excludes_cutters_and_overrides(monkeypatch):
    monkeypatch.setattr(exp, "_sw_helpers", lambda: (None, None, None, getattr, None))
    sw = SimpleNamespace(CommandInProgress=True)

    def dimension(name, value, override=False):
        dim = SimpleNamespace(FullName=name, SystemValue=value, GetType=0)
        dd = SimpleNamespace(GetDimension2=lambda _: dim, GetAnnotation=SimpleNamespace(Visible=1),
                             GetOverride=override, prefix="")
        dd.SetText = lambda i, text: setattr(dd, "prefix", text)
        dd.GetText = lambda _: dd.prefix
        return dd

    blank = dimension("BlankLength@Beam", 8.560852)
    cutter = dimension("MiterCut1Extent2@Cut", .657)
    side = dimension("SectionWidth@Tube", .080)
    altered = dimension("Length@Other", .058, override=True)
    view = SimpleNamespace(GetNextView=None, GetDisplayDimensions=[blank, cutter, side, altered])

    def insert(*args):
        assert not sw.CommandInProgress and args[1] == 32768 | 524288
        return [object()] * 4

    drw = SimpleNamespace(GetFirstView=view, InsertModelAnnotations3=insert, ForceRebuild3=lambda _: True)
    receipt = exp._import_v4_dimensions(sw, drw)
    assert sw.CommandInProgress and receipt["imported"] == 4
    assert receipt["hidden_tool_dimensions"] == ["MiterCut1Extent2@Cut"]
    assert receipt["model_blank_dimensions"] == ["BlankLength@Beam"]
    assert "建模坯长" in blank.prefix and not blank.GetOverride
    assert exp._read_drawing_display_dimensions(drw) == {"BlankLength@Beam": 8560.852, "SectionWidth@Tube": 80}
    blank.GetOverride = True
    with pytest.raises(RuntimeError, match="Ambiguous"):
        exp._import_v4_dimensions(sw, drw)

    def fail(*_):
        raise RuntimeError("import error")

    drw.InsertModelAnnotations3 = fail
    with pytest.raises(RuntimeError, match="import error"):
        exp._import_v4_dimensions(sw, drw)
    assert sw.CommandInProgress


def test_view_root_deduplication_keeps_distinct_nested_occurrences(monkeypatch):
    import oem_style_sw_s01_exporter as oem

    monkeypatch.setattr(exp, "_sw_helpers", lambda: (None, None, None, getattr, None))
    names = ["unit-1/part-1", "unit-2/part-1"]
    model = SimpleNamespace(GetComponents=lambda _: [
        SimpleNamespace(Name2=n, Transform2=SimpleNamespace(ArrayData=[i])) for i, n in enumerate(names)])
    views = [SimpleNamespace(ScaleDecimal=.5, GetVisibleComponents=[
        SimpleNamespace(Name2=f"view-{i}/{n}") for n in names]) for i in range(3)]

    def vertices(view, comp, transforms, skip_comp_xform_if_unmapped):
        assert sorted(transforms) == names and not skip_comp_xform_if_unmapped
        return [{"sx": .01, "sy": 0}, {"sx": .06, "sy": .003}]

    monkeypatch.setattr(oem, "_extract_view_vertices", vertices)
    result = exp._projected_geometry(views, True, model)
    assert result["body_count"] == 2 and result["views_mm"] == [[100, 6]] * 3
    monkeypatch.setattr(oem, "_extract_view_vertices", lambda *a, **kw: [])
    no_vertices = exp._projected_geometry(views, True, model)
    assert no_vertices["body_count"] == 2 and no_vertices["views_mm"] is None


def test_real_readback_parts_inherit_the_correct_design(tmp_path):
    docs = Path(exp.__file__).resolve().parents[2] / "docs/v4_flagships"
    for manifest in docs.glob("*_sw_readback.json"):
        design = manifest.stem.removesuffix("_sw_readback")
        data = v4.read_manifest(manifest)
        item, = exp.build_sheet_plan(tmp_path, v4_manifest=data, explicit_changed_parts=[next(iter(data["parts"]))])
        assert item.design_id == design and item.is_changed_part_detail


def test_legacy_length_changes_do_not_leave_mother_length_in_title(tmp_path):
    name = part()["file_name"]
    (tmp_path / name).touch()
    audit = {"section_upgrades": [{"part": name, "applied": [["D1@拉伸-薄壁1", 6575, 3100]]}]}
    item = exp.build_sheet_plan(tmp_path, audit)[-1]
    assert item.length_mm == 3100 and "3100 mm" in item.title and "6575" not in item.title
    audit["section_upgrades"][0]["verified_custom_properties"] = {
        "PartNo": {"value": "old", "resolved": "Revised"}, "LengthMm": {"resolved": 3020}}
    item = exp.build_sheet_plan(tmp_path, audit, brep_metrology={"parts": {"Revised": {"length_mm": 6975}}})[-1]
    assert item.length_mm == 6975 and "Revised" in item.title and "6575" not in item.title


def test_explicit_readback_supersedes_manifest_without_changing_plan(tmp_path):
    sheet = plan(tmp_path, part())
    live = {"PartNo": "live-16", "MaterialGrade": "Q460C", "BOM": "Exclude"}
    measured = exp._sheet_from_readback(sheet, live, (75, 80, 6975), "brep")
    assert sheet.custom_properties["PartNo"] == "V4-01-AA03" and sheet.length_mm == 6800
    assert "live-16" in measured.title and "6975 mm" in measured.title and "6575" not in measured.title
    assert measured.custom_properties["Ref_Only"] == "True" and measured.custom_properties["MaterialGrade"] == "Q460C"
    assert exp._sheet_from_readback(sheet, live, (75, 80, 9000), "approximate_part_box").length_mm == 6800
    with pytest.raises(ValueError):
        exp._sheet_from_readback(sheet, dict(live, Ref_Only="False"), (1, 1, 1), "brep")


def test_prpsheet_title_map_and_missing_partno_fallback(tmp_path, monkeypatch):
    assert v4.properties({"title_block": {'$PRPSHEET:"PartNo"': "AX", "MaterialGrade": '$PRPSHEET:"MaterialGrade"'}}) == {"PartNo": "AX"}
    sheet = plan(tmp_path, dict(part_key="key", file_name=part()["file_name"], grade="Q355B"))
    note = SimpleNamespace(PropertyLinkedText='$PRPSHEET:"SW-File Name"', GetText="6575")
    view = SimpleNamespace(GetNotes=[note])
    manager = SimpleNamespace(Add3=lambda *_: 0)
    drw = SimpleNamespace(GetCurrentSheet=SimpleNamespace(), Extension=SimpleNamespace(CustomPropertyManager=lambda _: manager),
                          GetFirstView=view, EditSheet=lambda: None, EditTemplate=lambda: None)
    monkeypatch.setattr(exp, "_sw_helpers", lambda: (None, None, None, getattr, None))
    bound = exp._populate_gb_titleblock(drw, sheet, {}, 5, model_values=sheet.custom_properties, main_view_name="Front")
    assert not bound["verified"] and note.PropertyLinkedText == '$PRP:"图样代号"'


def test_plan_only_cannot_launch_a_parameter_proof_or_silently_drop_a_target(tmp_path, monkeypatch):
    monkeypatch.setattr(exp, "run_live_parameter_update_associativity_proof", lambda *a: pytest.fail("live call"))
    with pytest.raises(SystemExit):
        exp.main(["--plan-only", "--verify-param-update", "--source-part", "part.SLDPRT"])
    with pytest.raises(ValueError, match="Unknown V4 target"):
        exp.build_sheet_plan(tmp_path, v4_manifest={"parts": [part()]}, explicit_changed_parts=["beam", "missing"])
