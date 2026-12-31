"""Offline benchmark verification. All drawing/CLI fixtures below are synthetic."""
from __future__ import annotations

from collections import Counter
import csv
from dataclasses import replace
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_3way_2d as bench
import drawing_evidence as ev
import v4_drawing_metadata as v4


def inventory(tmp_path):
    kinds = ["mitered chord", "web diagonal", "bolted splice flange", "node gusset",
             "caged ladder", "wheel block", "walkway grate", "end buffer"]
    parts = []
    for i, (kind, count) in enumerate(zip(kinds, bench.QUOTAS.values(), strict=True)):
        for n in range(count):
            key = f"K{i}-{n}"
            parts.append(dict(part_key=key, part_no="N-" + key, kind=kind, instance_count=2,
                              material_grade="Q355B", extents_mm=[100, 60, 10], ref_only=False, bom_exclude=False,
                              dimensions_mm={"length": 100, "height": 60, "thickness": 10}))
    parts.append({"part_key": "0-reference", "kind": "node gusset", "ref_only": True, "bom_exclude": True})
    data = {"design_id": "demo", "parts": parts, "engineering_release": False,
            "subassemblies": [{"name": name, "part_no": name, "components": {"K0-0": 1, "K1-0": 2},
                               "extents_mm": [100, 60, 10], "material_grade": "Q355B"}
                              for name in ("C-trolley", "truss-splice")]}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(data))
    return path


def dxf(path, *entities):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text("0\nSECTION\n2\nENTITIES\n" + "".join("0\n" + obj + "\n" for obj in entities)
                    + "0\nENDSEC\n0\nEOF\n", encoding="utf-8")
    return path


def rectangle(layer="CUT", x=0, y=0, w=100, h=60, closed=1):
    return (f"LWPOLYLINE\n8\n{layer}\n90\n4\n70\n{closed}\n10\n{x}\n20\n{y}\n10\n{x+w}\n20\n{y}"
            f"\n10\n{x+w}\n20\n{y+h}\n10\n{x}\n20\n{y+h}")


VIEWS = (rectangle("FRONT"), rectangle("TOP", 0, 70, 100, 10), rectangle("RIGHT", 120, 0, 10, 60))
DIMS = ("DIMENSION\n8\nDIM\n42\n100", "DIMENSION\n8\nDIM\n42\n60", "TEXT\n8\nDIM\n1\n10\n10\n160\n20\n75\n40\n2")
TEXT = "TEXT\n8\nNOTES\n1\ncheck\n10\n0\n20\n100\n40\n2"
CIRCLE = "CIRCLE\n8\nDRILL\n10\n20\n20\n10\n40\n2"


def test_checked_in_v4_flagships_deterministic_population():
    a = bench.select_targets()
    b = bench.select_targets(list(reversed(sorted(bench.FLAGSHIPS.glob("*_sw_readback.json")))))
    assert a == b
    assert len({t.key for t in a}) == len({t.source_digest for t in a}) == 32
    assert Counter(t.stratum for t in a if not t.assembly) == bench.QUOTAS
    assert [t.stratum for t in a if t.assembly] == list(bench.SUBASSEMBLIES)
    assert "Ladder_Hatch" in a[-2].key and "Splice_Bolts" in a[-1].key
    assert all(t.components for t in a[-2:]) and sum(a[-1].components.values()) == 48
    assert sorted(Counter(t.design_id for t in a).values()) == [16, 16]
    assert all("BlankLength@ExtrudeMember" in t.dimensions_mm for t in a[:4])
    assert all(t.properties.get("BOM") != "Exclude" for t in a)
    assert sum(t.cnc_required for t in a) == 8


def test_cli_dry_run_is_byte_reproducible_and_never_starts_a_process(tmp_path, monkeypatch):
    monkeypatch.setattr(ev.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected subprocess"))
    args = ["--dry-run", "--out-dir", str(tmp_path)]
    assert bench.main(args) == 0
    files = [tmp_path / f"benchmark_3way_2d.{ext}" for ext in ("json", "md")]
    before = [p.read_bytes() for p in files]
    assert bench.main(args) == 0 and [p.read_bytes() for p in files] == before
    report = json.loads(before[0])
    ids = [t["target_id"] for t in report["targets"]]
    assert report["part_count"] == 30 and report["subassembly_count"] == 2
    assert report["engineering_release"] is False and report["selection_sha256"] == v4.canonical_digest(ids)
    assert list(report["pipelines"]) == list(bench.PIPELINES)
    for name, entry in report["pipelines"].items():
        assert [row["target_id"] for row in entry["rows"]] == ids
        assert all(entry["summary"][k] is None for k in bench.METRICS)
        assert entry["summary"]["status_counts"] == {ev.UNAVAILABLE if name == bench.PIPELINES[1] else "DRY_RUN": 32}
        assert entry["parts"]["targets"] == 30 and entry["subassemblies"]["targets"] == 2
        assert name in before[1].decode()
    assert all(x in before[1].decode() for x in ("6.2.2", "6.2.3", ev.UNAVAILABLE, "engineering_release=false"))
    assert not any(v4.find_vendor_markers(raw.decode()) for raw in before)


def test_supplied_manifest_no_replacement_or_silent_padding(tmp_path):
    path = inventory(tmp_path)
    targets = bench.select_targets(path)
    data = json.loads(path.read_text())
    data["parts"].reverse()
    path.write_text(json.dumps(data))
    assert bench.select_targets(path) == targets
    assert all(t.key != "0-reference" for t in targets)
    data["parts"].pop()
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="mitered_chord"):
        bench.select_targets(path)
    data["parts"][0]["engineering_release"] = True
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="engineering_release"):
        bench.select_targets(path)


def test_true_cap_extents_do_not_use_blank_length():
    row = dict(contours_mm=[[[-10, -5], [10, -5], [10, 5], [-10, 5]]],
               miter_slopes=[-.5, .5], miter_slopes_y=[.1, .1], extrusion_mm=200)
    assert bench._extents(row, {"BlankLength@ExtrudeMember": 213}) == (20, 10, 211)


def test_common_rubric_rates_counts_and_runtime(tmp_path):
    targets = bench.select_targets(inventory(tmp_path))
    target = next(t for t in targets if t.cnc_required)
    observed = dict(status="OBSERVED", properties=target.properties, quantity=2,
                    views_mm=[[60, 100.25], [10, 100], [60, 10]], dimension_values_mm=[100, 60, 10],
                    view_boxes_mm=[[0, 0, 100, 60], [100, 0, 110, 60]], cnc_pure=True, wall_time_sec=.125)
    good = bench.score_target(target, observed)
    bad = bench.score_target(target, {**observed, "views_mm": [[60, 100.251], [10, 100], [60, 10]],
                                    "quantity": 3, "dimension_values_mm": [100], "cnc_pure": False,
                                    "text_boxes_mm": [[99, 0, 101, 2]], "wall_time_sec": .25})
    assert good["geometry_fidelity"] and not bad["geometry_fidelity"]
    assert bad["missing_dimensions"] == ["height", "thickness"] and bad["bom_issues"] == ["quantity"]
    summary = bench.summarize([good, bad, bench.score_target(target, {"status": ev.UNAVAILABLE})])
    assert [summary[k] for k in bench.METRICS] == [.5, .666667, .5, .5, .5, .375]
    assert summary["counts"]["dimension_completeness_rate"] == {"numerator": 4, "denominator": 6}
    assert summary["timed_targets"] == 2
    assert bench._dimension_hits({"A": 40, "B": 40}, {}, [40]) == ["B"]
    with pytest.raises(ValueError, match="Non-finite"):
        bench.score_target(target, {**observed, "wall_time_sec": float("nan")})
    with pytest.raises(ValueError, match="engineering_release"):
        bench.score_target(target, {**observed, "nested": {"engineering_release": True}})


def test_multibody_loss_and_missing_bom_are_independent(tmp_path):
    target = bench.select_targets(inventory(tmp_path))[-1]
    observed = dict(status="OBSERVED", views_mm=[[100, 60], [60, 10], [10, 100]], properties=target.properties)
    unknown = bench.score_target(target, observed)
    assert unknown["multi_body_match"] is None and unknown["geometry_fidelity"] is None
    lost = bench.score_target(target, {**observed, "body_count": 1})
    assert not lost["geometry_fidelity"] and not lost["multi_body_match"]
    assert lost["dimensions_matched"] == 0 and "component_quantities" in lost["bom_issues"]
    good = bench.score_target(target, {**observed, "body_count": 3, "bom_counts": target.components})
    assert good["geometry_fidelity"] and good["multi_body_match"] and good["bom_property_consistency"]
    assert good["cnc_purity"] is None
    by_number = {f"N-{key}": n for key, n in target.components.items()}
    assert bench.score_target(target, {**observed, "bom_counts": by_number})["bom_property_consistency"]
    by_number["N-K0-0"] += 1
    assert not bench.score_target(target, {**observed, "bom_counts": by_number})["bom_property_consistency"]


@pytest.mark.parametrize("entities,expected", [
    ((rectangle(), CIRCLE), True), ((rectangle(), TEXT), False), ((rectangle(), DIMS[0]), False),
    ((rectangle(closed=0),), False), ((), False), ((rectangle(), "INSERT\n2\nSOME_BLOCK"), False),
    (("LINE\n8\nCUT\n10\n0\n20\n0\n11\n5\n21\n5",), False),
])
def test_cnc_requires_closed_unannotated_geometry(tmp_path, entities, expected):
    assert ev.inspect_dxf(dxf(tmp_path / "plate.dxf", *entities))["cnc_pure"] is expected


def test_semantic_pack_reads_separate_drawings_and_both_csv_files(tmp_path):
    path = inventory(tmp_path)
    targets = bench.select_targets(path)
    cut = next(t for t in targets if t.cnc_required)
    buy = next(t for t in targets if t.stratum == "wheel_bogie")
    folder = tmp_path / "pack"
    for t in (cut, buy):
        dxf(folder / "part_drawings" / (t.key + ".dxf"), *VIEWS, *DIMS, TEXT)
    dxf(folder / "plates_cnc" / ("flange_" + cut.properties["PartNo"] + ".dxf"), rectangle(), CIRCLE)
    (folder / "cut_list.csv").write_text(f"part_key,part_no,material_grade,qty\n{cut.key},N-{cut.key},Q355B,2\n",
                                         encoding="utf-8-sig")
    (folder / "purchased_bom.csv").write_text(f"item_code,grade_or_rating,qty\nN-{buy.key},Q355B,2\n")
    report = bench.run_benchmark(path, dry_run=False, semantic_dirs=[folder])
    rows = {r["target_id"]: r for r in report["pipelines"][bench.PIPELINES[2]]["rows"]}
    for t, csv_name in ((cut, "cut_list.csv"), (buy, "purchased_bom.csv")):
        row = rows[t.target_id]
        assert row["geometry_fidelity"] and row["bom_property_consistency"] and row["dimensions_matched"] == 3
        assert row["bom_source"] == csv_name and row["text_or_view_overlap"] is False
    assert rows[cut.target_id]["cnc_purity"] and rows[buy.target_id]["cnc_purity"] is None
    assert rows[targets[-1].target_id]["status"] == "MISSING_DRAWING"
    (folder / "cut_list.csv").write_text(f"part_key,part_no,material_grade,qty\n{cut.key},N-{cut.key},Q460C,2\n")
    assert "MaterialGrade" in bench.score_target(cut, ev.ManufacturingPack(folder).observe(cut))["bom_issues"]


def test_native_adapter_requires_real_receipt_format_links_and_all_three_files(tmp_path):
    target = bench.select_targets(inventory(tmp_path))[0]
    paths = {ext: target.key + "." + ext for ext in ("slddrw", "dwg", "pdf")}
    for name in paths.values():
        (tmp_path / name).write_bytes(b"fixture")
    links = v4.sheet_links(target.properties)
    sheet = {**paths, "design_id": target.design_id, "part_key": target.key,
             "save_ok": dict.fromkeys(paths, True), "engineering_release": False, "model_readback": target.properties,
             "live_display_dims": {"length@part": 100, "height@part": 60, "thickness@part": 10},
             "views_mm": [[60, 10], [100, 60], [10, 100]], "wall_time_sec": 3.125,
             "layout_issues": ["VIEW_OVERLAP:front/top"], "view_outlines_m": {"a": [0, 0, .1, .1]},
             "title_block": {"verified": True, "bound_prpsheet": list(links), "resolved_prpsheet": list(links), "links": links}}
    data = dict(engineering_release=False, live_export=dict(executed_live_sw=True, sheets=[sheet]))
    path = tmp_path / "native.json"

    def score():
        path.write_text(json.dumps(data))
        return bench.score_target(target, ev.native(target, ev.native_index([path])))

    good = score()
    assert good["bom_property_consistency"] and good["geometry_fidelity"] and good["text_or_view_overlap"]
    assert good["dimensions_matched"] == 3 and good["wall_time_sec"] == 3.125
    links["PartNo"] = '$PRP:"PartNo"'
    assert score()["bom_issues"] == ["unverified_prpsheet"]
    sheet["artifact_sha256"] = {k: v4.file_sha256(tmp_path / p) for k, p in paths.items()}
    sheet["dwg"] = "previous/location/" + paths["dwg"]
    assert score()["status"] == "OBSERVED"
    (tmp_path / paths["pdf"]).write_bytes(b"substituted")
    with pytest.raises(ValueError, match="artifact SHA-256"):
        score()
    (tmp_path / paths["pdf"]).write_bytes(b"")
    assert score()["missing_formats"] == ["pdf"]
    data["live_export"]["executed_live_sw"] = False
    with pytest.raises(ValueError, match="not a native"):
        score()


def test_sandbox_rejects_repository_and_path_escape(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="outside"):
        ev.ExternalSandbox(bench.ROOT)
    with pytest.raises(ValueError, match="outside"):
        ev.ExternalSandbox(bench.ROOT / "nested" / "sandbox")
    with pytest.raises(ValueError, match="outside"):
        ev.ExternalSandbox(bench.ROOT.parent)
    # Disjoint temporary test roots. No CLI is launched and no toolkit code is present.
    monkeypatch.setattr(ev, "REPO", tmp_path / "checkout")
    with pytest.raises(ValueError, match="outside"):
        ev.ExternalSandbox(tmp_path / "external", "../checkout/other")
    assert ev.ExternalSandbox(tmp_path / "missing").observe(None)["status"] == ev.UNAVAILABLE


def test_external_cli_contract_and_failed_execution_without_launching_any_process(tmp_path, monkeypatch):
    target = bench.select_targets(inventory(tmp_path))[0]
    monkeypatch.setattr(ev, "REPO", tmp_path / "checkout")
    root = tmp_path / "outside"
    step = root / "inputs" / (target.target_id + ".step")
    step.parent.mkdir(parents=True)
    stub = root / "cli.test"
    stub.write_bytes(b"placeholder")
    sandbox = ev.ExternalSandbox(root, stub.name)
    assert sandbox.observe(target, dry_run=True) == {"status": "DRY_RUN"}
    assert sandbox.observe(target) == {"status": "MISSING_STEP_INPUT"}
    step.write_bytes(b"fixture")
    calls = []

    def fake_process(args, **kwargs):
        calls.append(args)
        assert kwargs["shell"] is False and Path(kwargs["cwd"]).is_relative_to(root)
        assert args[:4] == [str(stub), "--input", str(step), "--output"]
        output = Path(args[4])
        assert output.parent == Path(kwargs["cwd"])
        dxf(output, *VIEWS)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ev.subprocess, "run", fake_process)
    row = bench.score_target(target, sandbox.observe(target))
    assert len(calls) == 1 and row["geometry_fidelity"] and row["wall_time_sec"] >= 0
    assert row["dimensions_matched"] == 0 and not row["bom_property_consistency"]
    monkeypatch.setattr(ev.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=2))
    assert sandbox.observe(target)["status"] == "CLI_FAILED"


def test_wrong_sidecar_identity_and_tampered_research_flag_rejected(tmp_path):
    part = bench.select_targets(inventory(tmp_path))[0]
    path = dxf(tmp_path / "a.dxf", *VIEWS)
    sidecar = path.with_suffix(".json")
    sidecar.write_text(json.dumps({"engineering_release": False, "pipeline": bench.PIPELINES[2], "target_id": "wrong"}))
    with pytest.raises(ValueError, match="Foreign"):
        ev._drawing(path, part, bench.PIPELINES[2])
    sidecar.write_text(json.dumps({"engineering_release": True}))
    with pytest.raises(ValueError, match="engineering_release"):
        ev._drawing(path, part, bench.PIPELINES[2])


def test_r12_dimension_extension_lines_override_stale_cache_and_exclude_literal_text(tmp_path):
    dim = "DIMENSION\n8\nDIMENSIONS\n70\n32\n1\n<>\n13\n-10\n23\n0\n14\n90\n24\n60\n42\n6575"
    data = ev.inspect_dxf(dxf(tmp_path / "r12.dxf", rectangle("OUTLINE"), dim, dim + "\n50\n90",
                              dim.replace("<>", "6575"), dim.replace("\n32\n", "\n34\n"),
                              "TEXT\n8\nNOTES\n1\nPLATE / THICKNESS 10 mm\n10\n100\n20\n100\n40\n3.5"))
    assert data["dimension_values_mm"] == pytest.approx([100, 60, 10])
    assert data["views_mm"] == [(100, 60)] and data["geometry_method"] == "DXF_CUT_TEMPLATE"
    assert not data["cnc_pure"]
    with pytest.raises(ValueError, match="engineering_release"):
        ev.inspect_dxf(dxf(tmp_path / "bad.dxf", TEXT.replace("check", "engineering_release=true")))


def test_indexed_semantic_fabrication_sheets_and_instance_counts(tmp_path):
    target = next(t for t in bench.select_targets(inventory(tmp_path)) if t.cnc_required)
    target = replace(target, instance_ids=("member-2", "member-3"), stock_length_mm=100,
                     holes_mm=((20, 10, 4),), source_manifest_sha256="recorded")
    folder = tmp_path / "pack"
    ident = "FAB-PL-453"
    ids = ["member-1", "member-2", "member-3"]
    keys = ["equivalent", target.key]
    record = dict(mfg_drawing_id=ident, quantity=3, part_keys=keys, instance_ids=ids,
                  part_nos=["EQ1", target.properties["PartNo"]], engineering_release=False,
                  part_drawing_dxf=f"part_drawings/{ident}.dxf", cnc_dxf=f"plates_cnc/{ident}.dxf")
    material = "TEXT\n8\nTITLE\n1\nMATERIAL  Q355B    QTY   3\n10\n0\n20\n110\n40\n4"
    dxf(folder / record["part_drawing_dxf"], *VIEWS, *DIMS, material)
    cnc = dxf(folder / record["cnc_dxf"], rectangle("OUTLINE"), CIRCLE)
    index = folder / "drawing_index.json"
    index.write_text(json.dumps(dict(drawings=[record], engineering_release=False, manifest_sha256="recorded")))
    with (folder / "cut_list.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow("part_key,part_no,material_grade,qty,mfg_drawing_id,part_keys,instance_ids,length_mm".split(","))
        writer.writerow([keys[0], "EQ1", "Q355B", 3, ident, json.dumps(keys), json.dumps(ids), 100])
    def score(item):
        return bench.score_target(item, ev.ManufacturingPack(folder).observe(item))
    good = score(target)
    assert good["group_quantity"] == 3 and good["bom_property_consistency"] and good["drill_pattern_match"]
    assert good["cnc_purity"] and good["geometry_fidelity"] and good["mfg_drawing_id"] == ident
    assert score(replace(target, stock_length_mm=101))["bom_issues"] == ["stock_length_mm"]
    assert "instance_ids" in score(replace(target, instance_ids=("member-1", "missing")))["bom_issues"]
    dxf(cnc, rectangle())
    assert score(target)["cnc_purity"] and not score(target)["drill_pattern_match"]
    with pytest.raises(ValueError, match="Foreign manufacturing"):
        score(replace(target, source_manifest_sha256="different"))
    record["cnc_dxf"] = f"../{ident}.dxf"
    index.write_text(json.dumps(dict(drawings=[record], engineering_release=False)))
    with pytest.raises(ValueError, match="index path"):
        score(target)


def test_pack_seal_and_file_hashes_cannot_silently_drift(tmp_path):
    from hashlib import sha256
    data = b"part_key,qty\nP1,1\n"
    csv = tmp_path / "cut_list.csv"
    csv.write_bytes(data)
    manifest = dict(design_id="demo", engineering_release=False, file_sha256={csv.name: sha256(data).hexdigest()})
    manifest["pack_sha256"] = v4.canonical_digest(manifest)
    path = tmp_path / "manufacturing_pack_manifest.json"
    path.write_text(json.dumps(manifest))
    assert len(ev.ManufacturingPack(tmp_path).rows) == 1
    csv.write_bytes(data.replace(b"P1", b"P2"))
    with pytest.raises(ValueError, match="file SHA-256"):
        ev.ManufacturingPack(tmp_path)
    manifest["design_id"] = "other"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="pack SHA-256"):
        ev.ManufacturingPack(tmp_path)


def _shop_coupon(tmp_path, *, square=False):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import campaign, export_manufacturing_pack
    model = campaign.smoke_manifest() if square else campaign.compound_manifest()
    meta = export_manufacturing_pack(model, tmp_path)
    part = next(p for p in model.parts if p.kind == "compact header")
    target = bench.Target(model.design_id, part.part_key, part.kind, "web_diagonal",
                          v4.properties(part.to_dict()), part.instance_count, {}, (), {}, False,
                          part.part_sha256, source_manifest_sha256=model.manifest_sha256,
                          instance_ids=part.instance_ids, stock_length_mm=part.stock_length_mm)
    return tmp_path / "manufacturing", meta, part, target


def _reseal_shop(root, meta, *changed):
    for name in changed:
        meta["file_sha256"][name] = v4.file_sha256(root / name)
    meta.pop("pack_sha256")
    meta["pack_sha256"] = v4.canonical_digest(meta)
    (root / ev.MANIFEST).write_bytes(json.dumps(meta, ensure_ascii=False).encode("utf-8"))


@pytest.mark.parametrize("square", [True, False])
def test_complete_shop_pack_reports_verified_cut_geometry(tmp_path, square):
    root, meta, part, target = _shop_coupon(tmp_path, square=square)
    pack = ev.pack_index([tmp_path], {target.design_id})[target.design_id]
    row = bench.score_target(target, pack.observe(target))
    assert row["status"] == "OBSERVED" and row["bom_property_consistency"]
    assert row["consistency_audit_sha256"] == meta["file_sha256"][ev.AUDIT]
    assert all(row[k] == getattr(part, k) for k in ev.CUT_FIELDS)
    assert row["miter_orientation"] == ("NONE" if square else "COMPOUND")
    assert row["stock_length_mm"] == row["saw_blank_length_mm"]
    assert row["saw_blank_length_mm"] - row["finished_overall_length_mm"] == pytest.approx(2 if square else 6)


def test_relocated_pack_is_verified_in_place(tmp_path):
    root, meta, _, target = _shop_coupon(tmp_path)
    folder = root.rename(tmp_path / "archived-shop")
    pack = ev.pack_index([folder], {target.design_id})[target.design_id]
    assert pack.observe(target)["consistency_audit_sha256"] == meta["file_sha256"][ev.AUDIT]
    assert not (folder / "manufacturing").exists()


@pytest.mark.parametrize("changes,reason", [
    ({"engineering_release": True}, "engineering_release"),
    ({"engineering_release": "false"}, "engineering_release"),
    ({"passed": False}, "passed"),
    ({"passed": 1}, "passed"),
    ({"vehicle_instances": 99}, "consistency audit mismatch"),
])
def test_resealed_consistency_audit_cannot_authorize_scoring(tmp_path, changes, reason):
    root, meta, _, _ = _shop_coupon(tmp_path)
    path = root / ev.AUDIT
    audit = json.loads(path.read_bytes())
    audit.update(changes)
    path.write_bytes(json.dumps(audit, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode() + b"\n")
    _reseal_shop(root, meta, ev.AUDIT)
    with pytest.raises(ValueError, match=reason):
        ev.ManufacturingPack(root)


def test_missing_audit_is_never_regenerated_or_downgraded(tmp_path):
    root, meta, _, _ = _shop_coupon(tmp_path)
    path = root / ev.AUDIT
    path.unlink()
    del meta["file_sha256"][ev.AUDIT], meta["consistency_audit_json"]
    _reseal_shop(root, meta)
    with pytest.raises(ValueError, match="consistency_audit"):
        ev.ManufacturingPack(root)
    assert not path.exists()


@pytest.mark.parametrize("which", ["audit", "unselected_pdf"])
def test_pack_checks_every_file_digest_before_sampling(tmp_path, which):
    root, _, part, _ = _shop_coupon(tmp_path, square=True)
    path = root / ev.AUDIT if which == "audit" else next(
        p for p in (root / "part_drawings").glob("*.pdf") if p.stem != part.mfg_drawing_id)
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="digest mismatch"):
        ev.ManufacturingPack(root)


@pytest.mark.parametrize("field,change,reason", [
    ("axis_length_mm", -99, "axis_length_mm"),
    ("finished_overall_length_mm", 99, "unsafe blank length"),
    ("saw_blank_length_mm", 99, "unsafe blank length"),
    ("miter_orientation", "99", "miter_orientation"),
    ("miter_orientation", "OUT_OF_PLANE", "miter_orientation"),
    ("all_blank_aliases", 99, "saw allowance"),
])
def test_explicit_cut_fields_reject_tampering_even_with_new_digests(tmp_path, field, change, reason):
    root, meta, _, _ = _shop_coupon(tmp_path)
    path = root / "cut_list.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        row, = csv.DictReader(stream)
    if field == "miter_orientation":
        row[field] = change
    else:
        fields = ("saw_blank_length_mm", "stock_length_mm", "length_mm") if field == "all_blank_aliases" else (field,)
        for name in fields:
            row[name] = f"{float(row[name]) + change:.6f}"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
    _reseal_shop(root, meta, path.name)
    with pytest.raises(ValueError, match=reason):
        ev.ManufacturingPack(root)


def test_single_view_and_partial_bom_do_not_become_full_passes(tmp_path):
    target = bench.select_targets(inventory(tmp_path))[0]
    observed = dict(status="OBSERVED", views_mm=[[100, 60]], properties=target.properties)
    row = bench.score_target(target, observed)
    assert row["orthographic_views"] == 1 and not row["geometry_fidelity"]
    assert "missing_bom" in row["bom_issues"]
    part = replace(target, properties={**target.properties, "WeldGrade": "WPS", "SectionSpec": "RHS"})
    row = bench.score_target(part, {**observed, "quantity": 2, "bom_source": "cut_list.csv"})
    assert row["bom_issues"] == ["SectionSpec", "WeldGrade"]
    square = replace(target, extents_mm=(10, 10, 100))
    ok, _ = bench._geometry(square, {"views_mm": [[10.1, 10.1], [9.9, 100], [10, 100]]}, False)
    assert ok


def test_archived_csv_only_evidence_cannot_score_the_drawing_metrics(tmp_path):
    path = inventory(tmp_path)
    t = bench.select_targets(path)[0]
    folder = tmp_path / "legacy"
    dxf(folder / "plates_fab" / (t.key + ".dxf"), *VIEWS, *DIMS)
    (folder / "cut_list.csv").write_text(f"part_key,part_no,material_grade,qty\n{t.key},N-{t.key},Q355B,2\n")
    report = bench.run_benchmark(path, dry_run=False, semantic_dirs=[folder])
    summary = report["pipelines"][bench.PIPELINES[2]]["summary"]
    assert summary["status_counts"] == {"BOM_ONLY": 30, "NO_ASSEMBLY_EVIDENCE": 2}
    assert summary["counts"]["bom_property_consistency_rate"] == {"numerator": 1, "denominator": 30}
    assert all(summary[key] is None for key in bench.METRICS if key != "bom_property_consistency_rate")


@pytest.mark.parametrize("mode,spec,expected", [
    ("PLATE FACE", "PLATE / THICKNESS 10 mm", (100, 60, 10)),
    ("AXIAL TEMPLATE ZX", "RHS 60x40x5", (60, 40, 100)),
    ("AXIAL TEMPLATE ZY", "RHS 40x60x5", (40, 60, 100)),
    ("AXIAL TEMPLATE ZX", "OD60 ID0", (60, 60, 100)),
])
def test_fabrication_extents_require_the_drawn_section(tmp_path, mode, spec, expected):
    part = replace(bench.select_targets(inventory(tmp_path))[0], extents_mm=expected)
    path = tmp_path / "template.dxf"
    def score(label):
        dxf(path, rectangle("OUTLINE"), TEXT.replace("check", "FABRICATION / " + mode),
            TEXT.replace("check", label).replace("\n100\n", "\n120\n"))
        return bench.score_target(part, ev._drawing(path, part, bench.PIPELINES[2]))
    good = score(spec)
    assert good["geometry_fidelity"] and good["orthographic_views"] == 1 and good["profile_extents_mm"] == expected
    assert not score("no section")["geometry_fidelity"]
    assert not score(spec.replace("10", "15").replace("40", "45").replace("60", "65"))["geometry_fidelity"]


def test_conflicting_manifest_identities_cannot_be_paired(tmp_path):
    source = inventory(tmp_path)
    data = json.loads(source.read_text())
    source.write_text(json.dumps(dict(data, manifest_sha256="01")))
    other = tmp_path / "other.json"
    other.write_text(json.dumps(dict(data, manifest_sha256="02")))
    with pytest.raises(ValueError, match="Conflicting V4 manifests"):
        bench.select_targets([source, other])


def test_drill_comparison_uses_only_the_indexed_proper_rotation(tmp_path):
    target = next(t for t in bench.select_targets(inventory(tmp_path)) if t.cnc_required)
    target = replace(target, holes_mm=((-38, -35, 22), (-38, 35, 22)))
    actual = [(38, -35, 22), (38, 35, 22)]
    row = dict(status="OBSERVED", drills_mm=actual, cnc_pure=True)
    raw = bench.score_target(target, row)
    assert raw["cnc_purity"] and not raw["drill_pattern_match"]
    oriented = dict(row, template_to_representative_xyz=[-1, -1, 1])
    result = bench.score_target(target, oriented)
    assert result["drill_pattern_match"] and not result["drill_pattern_match_unrotated"]
    assert result["drills_mm"] == actual
    assert not bench.score_target(target, dict(oriented, drills_mm=[(38, 35, 22)]))["drill_pattern_match"]
    assert not bench.score_target(target, dict(oriented, drills_mm=[(38, -35, 20), actual[1]]))["drill_pattern_match"]
    with pytest.raises(ValueError, match="rigid template rotation"):
        bench.score_target(target, dict(row, template_to_representative_xyz=[-1, 1, 1]))


def test_recompiled_shop_clocks_are_sealed_to_the_complete_export(tmp_path):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import campaign
    root, meta, part, target = _shop_coupon(tmp_path)
    source = tmp_path / "manifest.json"
    source.write_text(campaign.compound_manifest().to_json(), encoding="utf-8")
    pack = ev.ManufacturingPack(root)
    assert pack.verify_revision(source) == {}  # No attribution when the optional clocks are absent.
    phases = dict(drawing=10, drawing_dxf=4, cnc_dxf=3, svg=1, pdf=1)
    data = dict(engineering_release=False, manifest_sha256=target.source_manifest_sha256,
                pack_sha256=meta["pack_sha256"], full_export_including_internal_checks_sec=1.0,
                by_drawing_ns={item["mfg_drawing_id"]: phases for _, item in pack.by_key.values()})
    receipt = tmp_path / "timings.json"
    receipt.write_text(json.dumps(data), encoding="utf-8")
    assert pack.verify_revision(source) == data
    for change, reason in [({"pack_sha256": "0" * 64}, "different export"),
                           ({"by_drawing_ns": {}}, "Incomplete"),
                           ({"full_export_including_internal_checks_sec": 1e-12}, "exceed")]:
        receipt.write_text(json.dumps(dict(data, **change)), encoding="utf-8")
        with pytest.raises(ValueError, match=reason):
            pack.verify_revision(source)
    phases["pdf"] = -1
    receipt.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid drawing clocks"):
        pack.verify_revision(source)
    source.write_text(campaign.smoke_manifest().to_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="seal differ"):
        pack.verify_revision(source)


def test_revision_pairing_rejects_changes_to_occurrences_or_physical_properties(tmp_path, monkeypatch):
    original = replace(bench.select_targets(inventory(tmp_path))[0], source_manifest_sha256="a",
                       instance_ids=("occ1", "occ2"))
    candidate = replace(original, key="regenerated", source_manifest_sha256="b")
    design = original.design_id

    def inventory_for(target):
        data = dict(manifest_sha256=target.source_manifest_sha256, structural_graph_sha256="same-graph")
        parts = {target.key: dict(part_key=target.key, material_grade="Q355B", holes_mm=[[5, 6, 8]])}
        items = {i: dict(part_key=target.key, transform_4x4=[[1, 0, 0, 12]]) for i in target.instance_ids}
        return {design: (tmp_path / "manifest.json", data, parts, items, {})}

    old, new = inventory_for(original), inventory_for(candidate)
    packs = {design: SimpleNamespace(pack_sha256="seal", audit_sha256="audit", verify_revision=lambda p: {})}
    monkeypatch.setattr(bench, "_revision_sources", lambda source: source)
    monkeypatch.setattr(bench, "_inventory", lambda source: [candidate])
    matched, receipts = bench._revision_pairs(old, new, [original], packs)
    assert matched[original.target_id][0] == candidate and receipts[design]["revised_manifest_sha256"] == "b"
    for key, value in [("holes_mm", [[5, 6, 9]]), ("material_grade", "Q460C")]:
        bad = inventory_for(candidate)
        bad[design][2][candidate.key][key] = value
        with pytest.raises(ValueError, match="Changed part"):
            bench._revision_pairs(old, bad, [original], packs)
    bad = inventory_for(candidate)
    bad[design][3]["occ1"]["transform_4x4"][0][-1] += 1
    with pytest.raises(ValueError, match="Changed part"):
        bench._revision_pairs(old, bad, [original], packs)
    del bad[design][3]["occ1"]
    with pytest.raises(ValueError, match="occurrence inventory"):
        bench._revision_pairs(old, bad, [original], packs)


def test_reopen_requires_the_same_native_receipt_and_actual_model_links(tmp_path):
    key, source, native = "vehicle/beam", "beam.SLDPRT", "ab" * 32
    links = dict(resolved_prpsheet=["PartNo", "MaterialGrade"], verified=True, errors=[])
    origin = dict(read_only=True, drawing_units="MMGS", model_units="MMGS", source=source)
    sheet = dict(design_id="vehicle", part_key="beam", artifact_sha256=dict(slddrw=native), sheet_no="P01",
                 title_block=links, model_readback={"PartNo": "B01", "MaterialGrade": "Q355B"}, live_display_dims={"D": 2},
                 measured_3d_extents_mm=dict(Lx=1, Ly=2, Lz=3), extent_method="brep", live_document_audit=origin,
                 wall_time_sec=1., engineering_release=False)
    run = dict(engineering_release=False, session=dict(pid=9, revision="26", build="fixture"),
               selection_sha256=v4.canonical_digest([key]), executed_live_sw=True, all_saves_succeeded=True,
               failures=[], sheets=[sheet], requested_count=1, exported_count=1, elapsed_s=2.,
               startup_s=1., sheet_sum_sec=1., exporter_sha256="c" * 64)
    receipt = tmp_path / "source.json"
    receipt.write_text(json.dumps(run), encoding="utf-8")
    flags = {k: True for k in ("read_only", "units", "force_rebuild", "model_links", "binding", "no_dim_override",
                                "blank_explanation", "research_only", "metrology", "properties", "display_dimensions",
                                "assembly_bom")}
    replay = dict(engineering_release=False, target_id=key, sheet_no="P01", source=source, native_sha256=native,
                  passed=True, flags=flags, read_only=True, units="MMGS", errors=0, overrides=0, warnings=0,
                  views=[dict(model=source, name=str(i)) for i in range(4)], active_property_view="0", prpsheet=links,
                  model_values=sheet["model_readback"], live_display_dims={"D": 2}, measured_mm=[1, 2, 3],
                  blank_prefixes=[], blank_note=False)
    data = dict(engineering_release=False, source_sha256=v4.file_sha256(receipt), pid=9, requested=1,
                passed_count=1, elapsed_s=.2, sheets=[replay])
    result = tmp_path / "check.json"
    result.write_text(json.dumps(data), encoding="utf-8")
    assert ev.verify_native_reopen(receipt, result, [key])["reopened"] == 1
    for change in [dict(native_sha256="foreign"), dict(model_values={}), dict(measured_mm=[1, 2, 4]),
                   dict(active_property_view="old"), dict(overrides=1), dict(read_only=False), dict(flags={}),
                   dict(views=[dict(model="other", name=str(i)) for i in range(4)])]:
        result.write_text(json.dumps(dict(data, sheets=[dict(replay, **change)])), encoding="utf-8")
        with pytest.raises(ValueError, match="did not reproduce"):
            ev.verify_native_reopen(receipt, result, [key])
    result.write_text(json.dumps(dict(data, source_sha256="wrong")), encoding="utf-8")
    with pytest.raises(ValueError, match="Unpaired"):
        ev.verify_native_reopen(receipt, result, [key])


def test_published_snapshot_replays_the_checked_in_population_and_verified_live_evidence():
    out = Path(__file__).resolve().parent / "benchmark_results"
    report = v4.read_manifest(out / "benchmark_3way_2d.json")
    assert report["engineering_release"] is False
    assert (out / "benchmark_3way_2d.md").read_text("utf-8") == bench.markdown(report)
    ids = [target.target_id for target in bench.select_targets(bench.FLAGSHIPS / "v4_cad_bundles.json")]
    assert [r["target_id"] for r in report["targets"]] == ids
    assert report["selection_sha256"] == v4.canonical_digest(ids)
    assert report["reference_sha256"] == v4.canonical_digest(report["targets"])
    assert all(t["extents_mm"] and set(t["properties"]) == set(v4.V4_FIELDS) for t in report["targets"])
    assert all(set(t["component_numbers"].values()) == set(t["components"]) for t in report["targets"][-2:])
    assert report["dry_run"] is False and tuple(report["pipelines"]) == bench.PIPELINES
    assert report["reference_sha256"] == "f97900109fe60d236ddae28b42e8fe6c1f4aa5fcdc4e8e672c404b9bc0564e06"
    assert not v4.find_vendor_markers(json.dumps(report, ensure_ascii=False) + bench.markdown(report))
    for data in report["pipelines"].values():
        rows = data["rows"]
        assert [row["target_id"] for row in rows] == ids and len(ids) == 32
        assert all(row["engineering_release"] is False for row in rows)
        assert data["summary"] == bench.summarize(rows)
        assert data["parts"] == bench.summarize(rows[:30])
        assert data["subassemblies"] == bench.summarize(rows[30:])
        assert data["summary"]["counts"]["dimension_completeness_rate"]["denominator"] == 114
        assert data["summary"]["counts"]["cnc_purity_rate"]["denominator"] == 8
        for row, ref in zip(rows, report["targets"]):
            missing = bench._dimension_hits(ref["dimensions_mm"], row.get("dimensions_mm", {}),
                                            row.get("dimension_values_mm", []))
            assert missing == row["missing_dimensions"]
            assert (row["wall_time_sec"] is None) == (row["status"] == "MISSING_DRAWING")
            if row["wall_time_sec"] is not None:
                assert row["wall_time_sec"] > 0

    native, external, shop = [report["pipelines"][k] for k in bench.PIPELINES]
    live = report["native_run"]
    assert live["revision"].startswith("26.") and live["units"] == "MMGS"
    assert live["saved"] == live["reopened"] == 32 and live["open_warnings"] == 0
    assert live["model_blank_notes"] == 9 and live["model_blank_prefixes"] == 0
    assert 0 < native["summary"]["wall_time_sec"] == live["sheet_sum_sec"] <= live["batch_wall_sec"]
    assert native["summary"]["status_counts"] == {"OBSERVED": 32}
    assert native["parts"]["counts"]["dimension_completeness_rate"] == {"numerator": 108, "denominator": 108}
    assert native["summary"]["counts"]["geometry_fidelity_pass_rate"] == {"numerator": 25, "denominator": 27}
    assert all(r["geometry_fidelity"] is False and not r["multi_body_match"] for r in native["rows"][-2:])
    for ref, row in zip(report["targets"], native["rows"]):
        assert row["source_manifest_sha256"] == ref["source_manifest_sha256"]
        assert row["links_verified"] and {"MaterialGrade", "PartNo"} == set(row["resolved_prpsheet"])
        assert not row["missing_formats"] and not row["manifest_differences"] and not row["layout_issues"]
        assert row["bom_property_consistency"] and row["extent_method"] == "brep"
        assert set(row["measured_3d_extents_mm"]) == {"Lx", "Ly", "Lz"}
        assert set(row["artifact_sha256"]) == {"slddrw", "dwg", "pdf"}
        assert all(len(h) == 64 for h in row["artifact_sha256"].values())

    assert external["summary"]["status_counts"] == {"OBSERVED": 32}
    for row in external["rows"]:
        assert set(row["artifact_sha256"]) == {"step", "dxf", "measurements"}
        assert all(len(h) == 64 for h in row["artifact_sha256"].values())
        assert row["orthographic_views"] == 3 and row["geometry_method"] == "MEASURED_VIEWS"
        conversion = row["conversion"]
        assert conversion["review_required"] and conversion["first_angle"]
        assert 0 < conversion["cli_sec"] <= row["wall_time_sec"]
        assert not row["bom_property_consistency"] and row["cnc_purity"] is not True
    assert [r["conversion"]["source_solid_count"] for r in external["rows"][-2:]] == [67, 48]
    assert all(r["body_count"] is None and r["geometry_fidelity"] is None for r in external["rows"][-2:])

    assert shop["summary"]["status_counts"] == {"MISSING_DRAWING": 7, "OBSERVED": 25}
    assert shop["parts"]["counts"]["bom_property_consistency_rate"] == {"numerator": 30, "denominator": 30}
    assert shop["summary"]["counts"]["cnc_purity_rate"] == {"numerator": 8, "denominator": 8}
    assert Counter(r["bom_source"] for r in shop["rows"][:30]) == {"cut_list.csv": 25, "purchased_bom.csv": 5}
    assert [len(r["changed_occurrences"]) for r in shop["rows"][-2:]] == [8, 0]
    assert all(r["status"] == "MISSING_DRAWING" for r in shop["rows"][-2:])
    assert len(report["semantic_revisions"]) == 2
    for ref, row in zip(report["targets"][:30], shop["rows"][:30]):
        seals = report["semantic_revisions"][ref["design_id"]]
        assert ref["source_manifest_sha256"] == seals["original_manifest_sha256"]
        assert row["revised_manifest_sha256"] == seals["revised_manifest_sha256"]
        assert row["paired_ids_sha256"] == ref["instance_ids_sha256"] and not row["changed_occurrences"]
        assert len(row["bom_row_sha256"]) == 64 and {"PartNo", "MaterialGrade"} <= set(row["bom_fields"])
        if row["bom_source"] == "cut_list.csv":
            assert row["status"] == "OBSERVED"
            assert row["consistency_audit_sha256"] == seals["consistency_audit_sha256"]
            assert row["wall_time_sec"] == sum(row["generation_ns"].values()) / 1e9
            assert row["stock_length_mm"] == row["saw_blank_length_mm"]
            if ref["cnc_required"]:
                assert row["drill_pattern_match"] and row["cnc_purity"]
        else:
            assert row["status"] == "MISSING_DRAWING" and row["bom_property_consistency"]
    gusset = shop["rows"][13]
    assert not gusset["drill_pattern_match_unrotated"] and gusset["template_to_representative_xyz"] == [-1, -1, 1]
