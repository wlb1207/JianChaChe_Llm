"""Track B geometry, coating and manufacturing regression checks. No native sessions."""
from contextlib import nullcontext
from dataclasses import replace
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
from IntelligentDesignEngine.deep_span.l4_physics.custom_envelope import stock_custom_profile
from IntelligentDesignEngine.deep_span.m1_physics import clash_guard, ssot_audit
from IntelligentDesignEngine.deep_span.m1_physics.graph_dsl import fabricate
from IntelligentDesignEngine.deep_span.m4_cad_sw import (
    SwAssemblyManifest, SwPartSpec, campaign, canonical_json, canonical_sha256, compile_sw_manifest,
    manufacturing, mfg_pack, r2_physics,
)
from IntelligentDesignEngine.deep_span.m4_cad_sw.compiler import _extract_part_geometry
from IntelligentDesignEngine.deep_span.m4_cad_sw.fabrication import drawing_id
from IntelligentDesignEngine.deep_span.m4_cad_sw.shop_drawing import cutting_path, drawing
from IntelligentDesignEngine.deep_span.mfg.mfg_assembly import Shop, prism_caps


ALIASES = (("inland", 240, ("C2", "c3", "inLand", "内陆", "一般大气")),
           ("industrial", 280, ("c4", "INDUSTRIAL", "工业", "工业大气")),
           ("coastal", 320, ("C5", "c5-M", "C5-I", "c5m", "C5i", "cx", "CoasTal", "沿海", "海洋")))

CUT_FIELDS = ("axis_length_mm","finished_overall_length_mm","saw_blank_length_mm",
              "miter_orientation","mfg_drawing_id","corrosion_env")
V4_FIELDS = ("part_no","standard_code","section_spec","stock_length_mm","cut_angles_deg",
             "weld_grade","coating_spec","fastener_grade","tolerance_spec","norm_clause_ids",
             "ref_only","bom_exclude","reference_name","fixing_count","plate_end_axis")


@pytest.mark.parametrize("env,dft,spelling", [(e,d,v) for e,d,vs in ALIASES for v in vs])
def test_corrosion_contract(env, dft, spelling):
    part = Shop().plate(9, "gusset", 0,0,0,220,150,12)
    attrs = manufacturing.attributes(part, "PLATE", (0,0), corrosion_env=" "+spelling+" ")
    assert attrs["corrosion_env"] == env
    assert attrs["coating_spec"] == f"JT/T 722—2023 / {env} DFT {dft} um"
    assert attrs["axis_length_mm"] == 220 and attrs["saw_blank_length_mm"] == 222
    for override in (dict(material="6061-T6"), dict(kind="M20 shank")):
        other = manufacturing.attributes(dict(part, **override), "PLATE", (0,0), corrosion_env=spelling)
        assert other["coating_spec"] == "N/A"


def test_invalid_environment_and_isolated_normalizer():
    for bad in ("", "sea", "C6", None, 3, True):
        with pytest.raises(ValueError, match="corrosion_env"):
            manufacturing.normalize_corrosion_env(bad)
    root = Path(manufacturing.__file__).resolve().parents[1]
    code = ("import sys,json;sys.path.insert(0,sys.argv[1]);"
            "from m4_cad_sw.manufacturing import normalize_corrosion_env as norm;"
            "assert not {'numpy','scipy','ezdxf','matplotlib','v4_norms'} & set(sys.modules);"
            "print(json.dumps([norm(x) for x in json.loads(sys.argv[2])]))")
    values = [v for _,_,vs in ALIASES for v in vs]
    out = subprocess.check_output([sys.executable,"-I","-B","-S","-X","utf8","-c",code,
                                   str(root),json.dumps(values)])
    assert json.loads(out) == [e for e,_,vs in ALIASES for _ in vs]


@pytest.mark.parametrize("start,end,tag", [
    ((0.,0.), (0.,0.), "NONE"),
    ((.75,0.), (.75,0.), "IN_PLANE_PARALLEL"),
    ((.75,0.), (-.20,0.), "IN_PLANE_TRAPEZOID"),
    ((0.,0.), (.60,0.), "IN_PLANE_TRAPEZOID"),
    ((0.,-.65), (0.,.17), "OUT_OF_PLANE"),
    ((-.37,.25), (.68,-.71), "COMPOUND"),
    ((.45,0.), (0.,.32), "COMPOUND"),
])
def test_asymmetric_caps_use_both_actual_generator_extrema(start, end, tag, tmp_path):
    a, b = start
    c, d = end
    shop = Shop()
    raw = shop.sweep(3,"compact header",(0,0,0),(0,0,500),(120,0,0),(0,70,0),"RHS",5,
                     end_planes=[((0,0,0),(a,b,-1)), ((0,0,500),(-c,-d,1))])
    manifest = campaign._fixture("CAP_TEST", campaign._decorate(shop.parts,"K"), "","compound cuts")
    part, = manifest.parts
    tips = np.vstack(prism_caps(raw))[:,2]
    expected = 500 + 60*(abs(a)+abs(c)) + 35*(abs(b)+abs(d))
    assert part.axis_length_mm == 500
    assert part.finished_overall_length_mm == pytest.approx(np.ptp(tips),abs=1.e-6)
    assert part.finished_overall_length_mm == pytest.approx(expected,abs=1.e-6)
    assert part.miter_orientation == tag
    attrs = manufacturing.attributes(raw, part.section_profile, part.cut_angles_deg)
    assert attrs["miter_orientation"] == tag
    assert attrs["saw_blank_length_mm"] == part.stock_length_mm
    assert part.cut_angles_deg == pytest.approx([math.degrees(math.atan(math.hypot(*s))) for s in (start,end)],
                                                abs=1.e-6)
    assert part.stock_length_mm == part.saw_blank_length_mm == expected+(2 if tag=="NONE" else 6)
    assert part.custom_properties_map()["MiterOrientation"] == tag
    assert float(part.custom_properties_map()["SawBlankLengthMm"]) == part.saw_blank_length_mm
    lo, _, hi, _ = cutting_path(part).bounds
    assert hi-lo == pytest.approx(expected)
    if tag == "COMPOUND":
        mfg_pack.export_manufacturing_pack(manifest, tmp_path)
        assert mfg_pack.audit_3d_2d_bom_consistency(manifest,tmp_path)["passed"]


def test_projected_skew_and_round_stock_do_not_order_the_cad_boss():
    raw = Shop().bar(2, "ramp", 10,10,410,310,-70,50,30,3)
    rec = _extract_part_geometry(raw,{})
    assert rec["semantic_dimensions"][-1][1] == 532
    # Vertical 50 mm cap projects to a 40 mm normal section at tan(theta)=.75.
    props = rec["manufacturing"]
    assert (props["axis_length_mm"], props["finished_overall_length_mm"], props["stock_length_mm"]) == (
        500.,530.,536.)
    raw.update(shape=["pipe",[0,0,0],[400,300,0],25,20],section="CHS 50x5")
    props = _extract_part_geometry(raw,{})["manufacturing"]
    assert props["axis_length_mm"] == 500 and props["finished_overall_length_mm"] == 537.5
    assert props["saw_blank_length_mm"] == 543.5
    assert manufacturing.attributes(raw, "ROUND", props["cut_angles_deg"])["stock_length_mm"] == 543.5


def test_r2_v4_deserialization_preserves_original_seal_and_upgrades_cut():
    manifest = campaign.compound_manifest()
    new, = manifest.parts
    assert new.finished_overall_length_mm == 343.6 and new.saw_blank_length_mm == 349.6
    for r2 in (False,True):
        data = manifest.to_dict()
        row = data["parts"][0]
        for key in CUT_FIELDS:
            del row[key]
        row["stock_length_mm"] = row["length_mm"]
        if r2:
            for key in V4_FIELDS:
                del row[key]
            data["instances"][0].pop("mate_parent_id")
        data.pop("manifest_sha256")
        data["manifest_sha256"] = canonical_sha256(data)
        other = SwAssemblyManifest.from_json(json.dumps(data))
        assert other.to_dict() == data
        assert canonical_json(other) == other.to_json() == canonical_json(data)
        for recovered in (SwPartSpec.from_dict(row),other.parts[0]):
            assert recovered.stock_length_mm == new.saw_blank_length_mm
            assert recovered.finished_overall_length_mm == 343.6
            assert recovered.miter_orientation == "COMPOUND"
            assert recovered.mfg_drawing_id == new.mfg_drawing_id
            assert recovered.engineering_release is False
    for mutation in (dict(finished_overall_length_mm=300),dict(stock_length_mm=300),
                     dict(mfg_drawing_id="FAB-MB-12345678"),dict(engineering_release=True)):
        with pytest.raises(ValueError):
            SwPartSpec.from_dict(dict(new.to_dict(),**mutation))


def test_stable_id_ignores_instances_but_preserves_fabrication_content():
    p = next(p for p in campaign.smoke_manifest().parts if p.bore_count)
    loop = p.contours_mm[0]
    same = replace(p, part_no="P00805", instance_ids=("P00001","P00805"),instance_count=2,zone="other",
                   contours_mm=(loop[2:]+loop[:2],),holes_mm=tuple(reversed(p.holes_mm)))
    assert same.mfg_drawing_id == drawing_id(p) == p.mfg_drawing_id
    coated = replace(p,corrosion_env="coastal",coating_spec="JT/T 722—2023 / coastal DFT 320 um",
                     mfg_drawing_id="")
    drilled = replace(p,holes_mm=tuple((x+1,y,d,h) for x,y,d,h in p.holes_mm),mfg_drawing_id="")
    welded = replace(p,weld_grade=manufacturing.WELD_DETAIL,mfg_drawing_id="")
    assert len({q.mfg_drawing_id for q in (p,coated,drilled,welded)}) == 4
    assert not find_vendor_markers(p.to_json())


def test_legacy_flange_reassigned_occurrence_and_weld_instruction():
    for p in campaign.smoke_manifest().parts:
        row = {k:v for k,v in p.to_dict().items() if k not in CUT_FIELDS+V4_FIELDS}
        row["instance_ids"] = ["P00805"]
        if p.joint_callout == "weld":
            row["joint_callout"] = "WPS low hydrogen filler match weaker parent Fy >= 355 MPa"
        recovered = SwPartSpec.from_dict(row)
        assert recovered.sealed_dict() == row
        assert recovered.mfg_drawing_id == p.mfg_drawing_id
        assert recovered.plate_end_axis == p.plate_end_axis
        assert recovered.coating_spec == p.coating_spec and recovered.weld_grade == p.weld_grade


@pytest.fixture(scope="module",params=["fish","custom"])
def vehicle(request):
    spec,env = r2_physics.profile(request.param)
    with stock_custom_profile(env) if env else nullcontext():
        layout,shop = fabricate(spec)
    return request.param, spec, layout, shop["parts"]


def test_true_ramp_bearings_flush_hatches_and_clearance(vehicle):
    _, _, layout, rows = vehicle
    bounds = clash_guard._aabb_bounds
    rails = [p for p in rows if p["kind"] == "ramp handrail"]
    caps = [p for p in rows if p["kind"] == "ramp handrail cap"]
    assert len(rails) == 4 and len(caps) == 8
    for p in rails:
        ends = sorted(prism_caps(p), key=lambda pts: pts[:,1].mean())
        for idx, end in enumerate(ends):
            x,y,z = end.mean(0)
            seat, = [q for q in caps if min(abs(pt[0]-x) for pt in bounds(q)) < 1.e-6
                     and bounds(q)[0][2] < z < bounds(q)[1][2]]
            lo,hi = bounds(seat)
            assert lo[1] <= end[:,1].min()+1.e-6 and hi[1] >= end[:,1].max()-1.e-6
            if idx:
                # Opposite closure face lands flush on the full-width tower wall.
                far = hi[0] if abs(lo[0]-x) < 1.e-6 else lo[0]
                supports = [(l,h) for q in rows if q["kind"] == "tower post"
                            for l,h in [bounds(q)] if l[1]<=lo[1] and h[1]>=hi[1]
                            and l[2]<=lo[2] and h[2]>=hi[2]]
                assert min(abs(far-t) for l,h in supports for t in (l[0],h[0])) < 1.e-6
            else:
                assert any(abs(h[1]-lo[1]) < 1.e-6 and l[0] <= lo[0]+1.e-6 and h[0] >= hi[0]-1.e-6
                           and l[2] <= lo[2] and h[2] >= hi[2]
                           for q in rows if q["kind"] == "bolted splice flange" for l,h in [bounds(q)])
    posts = [p for p in rows if p["kind"] == "hatch guard"]
    assert len(posts) == 8
    for post in posts:
        lo,hi = bounds(post)
        cap, = [q for q in rows if q["kind"]=="hatch cap" and
                np.allclose(bounds(q)[0][::2], lo[::2]) and np.allclose(bounds(q)[1][::2], hi[::2])]
        top = max((q for q in rows if q["kind"]=="hatch rail" and
                   abs(bounds(q)[0][2]-lo[2]) < 1.e-6 and
                   min(abs(bounds(q)[0][0]-hi[0]),abs(bounds(q)[1][0]-lo[0])) < 1.e-6),
                  key=lambda q:bounds(q)[1][1])
        rail_lo, rail_hi = bounds(top)
        assert abs(prism_caps(post)[1][:,1].mean()-(rail_lo[1]+rail_hi[1])/2) < 1.e-6
        assert abs(hi[1]-rail_hi[1]) < 1.e-6 and abs(bounds(cap)[1][1]-rail_hi[1]) < 1.e-6
    assert clash_guard.check(rows)["clash_count"] == 0
    assert ssot_audit.audit_end_contacts(rows)["max_end_gap_mm"] <= .5
    assert ssot_audit.audit_transport(rows,layout)["max_segment_mm"] <= 12500


def _read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_coating_contract_propagates_and_every_miter_matches_world_caps(vehicle, tmp_path):
    key, spec, layout, rows = vehicle
    flange = next(r for r in rows if r["kind"] == "bolted splice flange")
    parts = [dict(r,metadata={"corrosion_env":"c3"}) if r is flange else r for r in rows]
    options = dict(contract={"request":{"corrosion_env":"c5-M"}})
    if key == "custom":
        options["corrosion_env"] = "工业"
    env, dft = ("coastal",320) if key == "fish" else ("industrial",280)
    model = compile_sw_manifest(spec, layout=layout, parts=parts, **options)
    assert model.preflight_summary["source_details"]["corrosion_env"] == env
    raw = {r["id"]:r for r in parts}
    index = {i:p for p in model.parts for i in p.instance_ids}
    n = 0
    for i,p in index.items():
        expected_env, expected_dft = ("inland",240) if i == flange["id"] else (env,dft)
        assert p.corrosion_env == expected_env
        if i == p.instance_ids[0]:
            # A standard-library worker can start from an unprojected Shop
            # record as well as the serialized CAD sketch.
            direct = manufacturing.attributes(raw[i],p.section_profile,p.cut_angles_deg,corrosion_env=env)
            assert all(direct[k] == getattr(p,k) for k in (
                "axis_length_mm","finished_overall_length_mm","saw_blank_length_mm",
                "miter_orientation","coating_spec","corrosion_env"))
            if p.kind in ("cage hoop","P17 folded tread"):
                path = cutting_path(p)
                assert "DEVELOPMENT" in path.mode and len(path.loops[0]) == 4
                assert max(path.bounds) == p.finished_overall_length_mm
                if p.kind == "cage hoop":
                    assert path.bounds[2] == pytest.approx(376.*math.pi,abs=1.e-6)
                else:
                    assert math.prod(path.bounds[2:])*5 == pytest.approx(p.volume_mm3,rel=1.e-8)
            if p.kind == "ramp handrail":
                detail = drawing(p,p.instance_count)
                assert sum(m.layer == "DETAIL" for m in detail.marks) >= 14
        props = p.custom_properties_map()
        assert props["CorrosionEnv"] == expected_env
        if p.material_grade.startswith("Q") and p.kind not in manufacturing.BOUGHT:
            assert props["CoatingSpec"] == f"JT/T 722—2023 / {expected_env} DFT {expected_dft} um"
        else:
            assert props["CoatingSpec"] == "N/A"
        if p.miter_orientation != "NONE" and raw[i]["shape"][0] == "prism":
            verts = np.vstack(prism_caps(raw[i]))
            v = np.asarray(raw[i]["shape"][2])
            along = verts @ (v / np.linalg.norm(v))
            assert p.axis_length_mm == pytest.approx(np.linalg.norm(v), abs=1.e-6)
            assert p.finished_overall_length_mm == pytest.approx(np.ptp(along), abs=1.e-5)
            n += 1
    assert n > 300
    pack = mfg_pack.export_manufacturing_pack(model,tmp_path)
    root = tmp_path/"manufacturing"
    assert pack["engineering_release"] is False
    cut = _read_csv(root/pack["cut_list_csv"])
    assert sum(r["kind"]=="bolted splice flange" for r in cut) == 5
    for row in cut:
        for instance in json.loads(row["instance_ids"]):
            p = index[instance]
            assert row["coating_spec"] == p.coating_spec and row["corrosion_env"] == p.corrosion_env
            assert row["mfg_drawing_id"] == p.mfg_drawing_id
    assert mfg_pack.audit_3d_2d_bom_consistency(model,root)["passed"]


def test_mixed_fixture_excludes_reference_and_restores_missing_report(tmp_path):
    shop = Shop()
    shop.sweep(3, "compact header", (0,0,0), (0,0,300), (80,0,0), (0,60,0), "RHS", 5)
    shop.plate(10, "running strip", -40,-30,300,80,60,12)
    m = campaign._fixture("REF_TEST",campaign._decorate(shop.parts,"F"),"","reference coupon")
    ref, = [p for p in m.parts if p.ref_only]
    assert not ref.mfg_drawing_id and ref.bom_exclude
    doc = mfg_pack.export_manufacturing_pack(m,tmp_path)
    root = tmp_path/"manufacturing"
    stored = root/mfg_pack.AUDIT
    before = stored.read_bytes()
    stored.unlink()
    audit = mfg_pack.audit_3d_2d_bom_consistency(m,tmp_path)
    assert audit["passed"] and stored.read_bytes() == before
    assert audit["vehicle_instances"] == audit["cut_instances"] == audit["excluded_instances"] == 1
    assert ref.instance_ids[0] not in (root/"cut_list.csv").read_text("utf-8-sig")
    assert mfg_pack.verify_manufacturing_pack(root,m) == doc
    assert not mfg_pack.audit_3d_2d_bom_consistency(campaign.smoke_manifest(),tmp_path)["passed"]
    assert stored.read_bytes() == before


@pytest.mark.parametrize("damage", [
    "text", "open", "radius", "dimension", "witness", "title", "missing", "additional",
    "duplicate", "quantity", "stock", "unsafe", "index", "purchase", "report",
    "units", "callout", "display",
])
def test_auditor_rejects_damaged_pack_even_with_file_digests_recomputed(damage, tmp_path):
    m = campaign.smoke_manifest()
    doc = mfg_pack.export_manufacturing_pack(m,tmp_path)
    root = tmp_path/"manufacturing"
    index = json.loads((root/"drawing_index.json").read_bytes())
    plate = next(r for r in index["drawings"] if r["kind"] == "bolted splice flange")
    cnc, fab = root/plate["cnc_dxf"], root/plate["part_drawing_dxf"]
    def substitute(path, old, new):
        data = path.read_bytes()
        assert old in data
        path.write_bytes(data.replace(old,new,1))
    if damage == "text":
        substitute(cnc,b"0\r\nENDSEC\r\n0\r\nEOF",
                   b"0\r\nTEXT\r\n8\r\nOUTLINE\r\n1\r\nBAD\r\n0\r\nENDSEC\r\n0\r\nEOF")
    elif damage == "units":
        substitute(cnc,b"$INSUNITS\r\n70\r\n4",b"$INSUNITS\r\n70\r\n1")
    elif damage == "callout":
        substitute(fab,b"4-%%c22",b"4-%%c26")
    elif damage == "display":
        substitute(fab,b"1\r\n204\r\n50\r\n",b"1\r\n200\r\n50\r\n")
    elif damage == "open":
        substitute(cnc,b"70\r\n1\r\n0\r\nVERTEX",b"70\r\n0\r\n0\r\nVERTEX")
    elif damage == "radius":
        substitute(cnc,b"40\r\n11\r\n",b"40\r\n10\r\n")
    elif damage == "dimension":
        substitute(fab,b"\r\nDIMENSION\r\n",b"\r\nLINE\r\n")
    elif damage == "witness":
        substitute(fab,b"\r\n13\r\n",b"\r\n13\r\n11111\r\n999\r\n")
    elif damage == "title":
        substitute(fab,b"engineering_release=false",b"no declaration")
    elif damage == "missing":
        cnc.unlink()
    elif damage == "additional":
        (cnc.parent/"extra.dxf").write_bytes(cnc.read_bytes())
    elif damage == "index":
        index["drawings"][0]["mfg_drawing_id"] = index["drawings"][1]["mfg_drawing_id"]
        (root/"drawing_index.json").write_text(json.dumps(index),encoding="utf8")
    elif damage == "purchase":
        rows = _read_csv(root/"cut_list.csv")
        new = ["bad","x","x","x","x","x",1,"x",0,0,"x","x",1,rows[0]["instance_ids"]]
        with (root/"purchased_bom.csv").open("a",encoding="utf8",newline="") as stream:
            csv.writer(stream).writerow(new)
    elif damage == "report":
        substitute(root/mfg_pack.AUDIT,b'"passed":true',b'"passed":false')
    else:
        rows = _read_csv(root/"cut_list.csv")
        if damage == "duplicate":
            rows[0]["instance_ids"] = rows[1]["instance_ids"]
        elif damage == "quantity":
            rows[0]["quantity"] = "999"
        elif damage == "stock":
            rows[0]["stock_length_mm"] = "2"
        elif damage == "unsafe":
            for col in ("stock_length_mm","saw_blank_length_mm","length_mm"):
                rows[0][col] = "1.000000"
        with (root/"cut_list.csv").open("w",encoding="utf-8-sig",newline="") as stream:
            writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    doc["file_sha256"] = {p.relative_to(root).as_posix():sha256(p.read_bytes()).hexdigest()
                          for p in root.rglob("*") if p.is_file() and p.name!=mfg_pack.MANIFEST}
    del doc["pack_sha256"]
    doc["pack_sha256"] = canonical_sha256(doc)
    (root/mfg_pack.MANIFEST).write_text(json.dumps(doc),encoding="utf8")
    result = mfg_pack.audit_3d_2d_bom_consistency(m,root)
    assert result["passed"] is False and result["errors"] and result["engineering_release"] is False
    with pytest.raises(ValueError):
        mfg_pack.verify_manufacturing_pack(root)


def test_real_legacy_importer_takes_only_separately_verified_subset(tmp_path):
    from IntelligentDesignEngine.deep_span.l4_delivery.manufacturing import inventory, pack_summary
    m = campaign.smoke_manifest()
    full = mfg_pack.export_manufacturing_pack(m,tmp_path)
    dest = tmp_path/"v4_delivery"
    projection = mfg_pack.export_legacy_manufacturing_pack(m,tmp_path,dest)
    legacy = dest/"manufacturing"
    doc,hashes = inventory(legacy)
    assert doc == projection and doc["full_pack_sha256"] == full["pack_sha256"]
    assert set(hashes) == {"cut_list.csv","purchased_bom.csv",*full["plates_fab_dxf_files"]}
    assert hashes == {k:full["file_sha256"][k] for k in hashes}
    assert pack_summary(doc,legacy/mfg_pack.MANIFEST)["declared_values"]["coating_dft_um"] == 240
    assert mfg_pack.verify_manufacturing_pack(tmp_path,m) == full
    assert mfg_pack.export_legacy_manufacturing_pack(m,tmp_path,dest) == projection
    with pytest.raises(ValueError,match="disjoint"):
        mfg_pack.export_legacy_manufacturing_pack(m,tmp_path,tmp_path)


def test_semicircular_and_folded_developments_conserve_model_dimensions():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.fabrication import folded_section, hoop_section
    outer = [i*math.pi/12 for i in range(13)]
    hoop = tuple((r*math.sin(a),r*math.cos(a)) for r,angles in
                 ((304,outer),(296,outer[::-1])) for a in angles)
    assert hoop_section(hoop) == hoop_section(hoop[3:]+hoop[:3]) == (300.,8.)
    tread = ((0.,0.),(100.,0.),(100.,6.),(6.,6.),(6.,80.),(0.,80.))
    assert folded_section(tread) == (174.,6.)
    with pytest.raises(ValueError):
        folded_section((*tread[:-1],(1.,80.)))


def test_contract_path_alias_and_instance_number_independence():
    def build(ident, src):
        shop = Shop()
        shop.sweep(3, "compact header", (0,0,0), (0,0,300), (80,0,0), (0,60,0), "RHS", 5)
        row, = campaign._decorate(shop.parts,"P")
        row["id"] = ident
        return campaign._fixture("CORROSION",[row],"","coating",**src)
    one = build("P00805",{"contract":{"request":{"corrosion_env":"CX"}}})
    two = build("P00805",{"corrosion_env":"沿海"})
    three = build("P00123",{"norm_contract":{"corrosion_env":"c5-I"}})
    dry = build("P00805",{})
    assert one.cut_list_sha256 == dry.cut_list_sha256
    assert one.assembly_file == two.assembly_file != dry.assembly_file
    assert {m.parts[0].mfg_drawing_id for m in (one,two,three)} == {one.parts[0].mfg_drawing_id}
    assert one.parts[0].mfg_drawing_id != dry.parts[0].mfg_drawing_id


def test_delegation_to_shared_corrosion_contract_when_available(monkeypatch):
    calls = []
    def normalize(value):
        calls.append(value)
        return "coastal"
    monkeypatch.setattr(manufacturing.v4_norms,"normalize_corrosion_env",normalize,raising=False)
    assert manufacturing.normalize_corrosion_env("c5-M") == "coastal"
    assert calls == ["c5-M"]


def test_plate_turnover_maps_templates_and_preserves_blind_drill_face(tmp_path):
    shop = Shop()
    shop.sweep(3,"compact header",(0,0,0),(0,0,300),(80,0,0),(0,60,0),"RHS",5)
    for j,(x,y,depth) in enumerate(((42,27,12),(-42,27,12),(-42,-27,12),(42,27,6),(-42,27,6))):
        plate = shop.plate(9,"steel plate",-100,-70,300+j*12,200,140,12)
        plate["holes_mm"] = [(x,y,10.,float(depth))]
    m = campaign._fixture("ROTATIONS",campaign._decorate(shop.parts,"R"),"","drilled plates")
    doc = mfg_pack.export_manufacturing_pack(m,tmp_path)
    root = tmp_path/"manufacturing"
    by_key = {p.part_key:p for p in m.parts}
    records = json.loads((root/doc["drawing_index_json"]).read_text("utf8"))["drawings"]
    plates = [r for r in records if r["category"]=="plate"]
    assert sorted(r["quantity"] for r in plates) == [1,1,3]
    cut = {r["mfg_drawing_id"]:r for r in _read_csv(root/"cut_list.csv")}
    for r in plates:
        p = by_key[cut[r["mfg_drawing_id"]]["part_key"]]
        rotations = r["template_to_representative_xyz"]
        for key,(sx,sy,sz) in rotations.items():
            x,y,d,depth = by_key[key].holes_mm[0]
            assert sx*sy*sz == 1 and (sx*x,sy*y,d,depth) == p.holes_mm[0]
        if r["quantity"] == 3:
            assert any(v[2] == -1 for v in rotations.values())
            assert len(cutting_path(p).drills) == 1
        else:
            assert not cutting_path(p).drills
            assert "DEPTH 6 FROM +Z" in (root/r["part_drawing_svg"]).read_text("utf8")
