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


@pytest.fixture(scope="module",params=["fish","custom"])
def v4_vehicle(request):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import campaign, r2_physics
    spec,env = r2_physics.profile(request.param)
    return request.param,campaign.vehicle_manifest(spec,env)


def test_v4_reference_survey_mate_chains_and_property_writer(v4_vehicle):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from IntelligentDesignEngine.deep_span.m4_cad_sw import builder, campaign, hierarchy, r2_physics
    from IntelligentDesignEngine.deep_span.mfg.catalogue import BY_KIND, SAFETY_PARENT, DUCT, PARAPET
    from IntelligentDesignEngine.deep_span.mfg.bridge_reference import check_reference_section
    from IntelligentDesignEngine.deep_span.l4_physics.custom_envelope import stock_custom_profile
    key,m=v4_vehicle
    spec,env=r2_physics.profile(key)
    with stock_custom_profile(env) if env else nullcontext():
        layout,shop=fabricate(spec)
    all_rows=shop["parts"]
    ref=campaign.reference_manifest(m,all_rows)
    package=hierarchy.build_package(m,ref)
    details=m.preflight_summary["source_details"]
    assert details["bridge_reference"]==check_reference_section(all_rows,layout)
    assert details["bridge_reference"]["reference_reference_mm3"]==0.
    assert details["safety_preflight"]["minimum_free_mm"]>0
    assert details["norm_gates"]["walkway_to_soffit_mm"]==2180.
    assert all(p.ref_only and p.bom_exclude and p.part_key.startswith(p.reference_name) for p in ref.parts)
    assert not any(p.ref_only or p.bom_exclude for p in m.parts)
    assert m.expected_mass_kg==pytest.approx(sum(p["total_mass_kg"] for p in takeoff(all_rows)),abs=1.e-6)
    assert len(ref.instances)+len(m.instances)==len(all_rows)
    if key=="fish":
        walls=[p for p in all_rows if p["kind"]=="parapet base"]
        assert len(walls)==2
        for wall in walls:
            a,b,c,e=wall["shape"][1]
            assert (b[0]-a[0],c[0]-e[0],c[1]-a[1])==(500.,220.,1100.)
        assert sum(i.kind=="sound barrier post" for i in ref.instances)==6
        assert sum(i.kind=="sound screen" for i in ref.instances)==4
        assert sum(i.component_name.startswith(PARAPET) for i in ref.instances)==12
    else:
        assert sum(i.kind=="suspended duct" for i in ref.instances)==2
        assert sum(i.kind=="duct hanger" for i in ref.instances)==8
        assert sum(i.component_name.startswith(DUCT) for i in ref.instances)==10
    with pytest.raises(ValueError,match="survey"):
        check_reference_section([p for p in all_rows if p["kind"] not in
                                 ("sound screen","duct hanger")],layout)
    with pytest.raises(ValueError,match="BOM"):
        campaign.reference_manifest(m,[dict(p,Ref_Only=False) if p["kind"]=="concrete" else p
                                       for p in all_rows])
    _assert_connected_mate_graph(m)
    mounted={i.instance_id:i.mate_parent_id for i in m.instances if i.kind in BY_KIND}
    assert len(mounted)==details["safety_preflight"]["parts_checked"]
    assert mounted=={k:v for node in package["tree"] for k,v in node["safety_pairs"].items()}
    by_id={i.instance_id:i for i in m.instances}
    for child,parent in mounted.items():
        assert by_id[parent].kind in SAFETY_PARENT[by_id[child].kind]
        visited={child}
        while parent in mounted:
            assert parent not in visited
            visited.add(parent)
            parent=mounted[parent]
        assert by_id[parent].kind in ("truck cheek","compact header")
    nodes=package["tree"]+package["reference_tree"]+[package["scene"]]
    bundle=SimpleNamespace(model=m,reference=ref,package=package,by_name={n["name"]:n for n in nodes},
                           instances={i.instance_id:i for model in (m,ref) for i in model.instances},
                           parts={p.part_key:p for model in (m,ref) for p in model.parts})
    required=set("PartNo MaterialGrade SectionSpec CutAnglesDeg WeldGrade CoatingSpec FastenerGrade "
                 "ToleranceSpec NormClauseIds RefOnly BOMExclude Ref_Only BOM".split())
    def inspect(properties,reference):
        assert required<=properties.keys() and all(properties[k] for k in required)
        assert properties["engineering_release"]=="false"
        assert properties["Ref_Only"]==properties["RefOnly"]==properties["BOMExclude"]==str(reference)
        assert properties["BOM"]==("Exclude" if reference else "Include")
        actual={}
        def write(k,t,v,mode):
            actual[k]=v
            return 0
        extension=SimpleNamespace(CustomPropertyManager=lambda config:SimpleNamespace(Add3=write))
        # No backend is constructed. Exercise just the document-property protocol.
        SolidWorks2018ComBackend._set_custom_properties(SimpleNamespace(Extension=extension),properties)
        assert actual==properties
    for node in nodes:
        inspect(builder.properties(bundle,node),node["name"]==hierarchy.REF)
    for part in bundle.parts.values():
        inspect(part.custom_properties_map(),part.ref_only)
    assert "10.9S / GB/T 1231—2024" in m.custom_properties_map()["FastenerGrade"]
    assert "GB/T 6728—2025" in m.custom_properties_map()["SectionSpec"]
    assert "GB/T 11263—2024" in ref.custom_properties_map()["SectionSpec"]
    assert "GB 50661—2011" in m.custom_properties_map()["WeldGrade"]
    assert "JT/T 722—2023" in m.custom_properties_map()["CoatingSpec"]


def test_v4_vehicle_only_preflight_restores_only_excluded_references(l3_fleet_fabricated):
    spec,layout,shop=next(iter(l3_fleet_fabricated.values()))
    rows=[p for p in shop["parts"] if not p.get("ref_only")]
    vehicle=compile_level3_graph_to_sw_ir(spec,layout=layout,parts=rows)
    details=vehicle.preflight_summary["source_details"]
    assert len(vehicle.instances)==len(rows)
    assert details["bridge_reference"]["track_solid_count"]==6*len(layout["rails"])
    assert details["safety_preflight"]["clearance_mm"]==shop["safety_preflight"]["clearance_mm"]
    assert details["reference_source"].startswith("reconstructed")
    with pytest.raises(PreflightError,match="rail reference set"):
        compile_level3_graph_to_sw_ir(spec,layout=layout,
            parts=[p for p in shop["parts"] if p["kind"]!="running strip"])


def _r12_entities(path):
    raw = path.read_bytes()
    assert raw.isascii()
    lines = raw.decode("ascii").splitlines()
    assert len(lines)%2==0
    pairs = [(int(a),b) for a,b in zip(lines[::2],lines[1::2])]
    assert (1,"AC1009") in pairs and pairs[-1]==(0,"EOF")
    start = pairs.index((2,"ENTITIES"))+1
    entities = []
    for code,value in pairs[start:]:
        if code==0:
            if value=="ENDSEC":
                break
            entities.append({})
        entities[-1][code]=value
    return entities


def test_v4_manufacturing_pack(v4_vehicle,tmp_path):
    import csv
    import hashlib
    from IntelligentDesignEngine.deep_span.m4_cad_sw import mfg_pack as pack
    from IntelligentDesignEngine.deep_span.m4_cad_sw import campaign
    from IntelligentDesignEngine.deep_span.mfg.catalogue import MODULES
    from IntelligentDesignEngine.deep_span.l4_delivery.schema import find_vendor_markers
    key,m=v4_vehicle
    d = campaign.export_manufacturing_pack(m,tmp_path)
    root = tmp_path/"manufacturing"
    assert pack.verify_manufacturing_pack(root, m)==d==pack.export_manufacturing_pack(m,root)
    audit = pack.audit_3d_2d_bom_consistency(m, root)
    assert audit == json.loads((root/"consistency_audit.json").read_text("utf8"))
    assert audit["passed"] and audit["engineering_release"] is False and not audit["errors"]
    assert audit["vehicle_instances"] == audit["cut_instances"]+audit["purchased_instances"] == len(m.instances)
    assert audit["cnc_text_entities"] == 0 and audit["dimension_entities"] >= 2*d["cut_rows"]
    assert audit["miter_instances"] > 0 and audit["miter_blank_minus_axis_mm"]["minimum"] > 6.
    assert audit["plate_instances"]+audit["member_instances"] == audit["cut_instances"]
    assert audit["plate_drawings"] < audit["plate_templates"] < audit["plate_instances"]
    assert audit["member_drawings"] < audit["member_templates"] < audit["member_instances"]
    assert not find_vendor_markers(m.to_json())
    for path in root.rglob("*"):
        if path.is_file():
            assert not find_vendor_markers(path.read_text("utf-8-sig")), path.name
    # The private worker starts with only the standard library. Verify that
    # an independent export from the serialized vehicle produces identical bytes.
    sealed=tmp_path/"vehicle_manifest.json"
    sealed.write_text(m.to_json(),encoding="utf8")
    plain=subprocess.run([sys.executable,"-I","-B","-S","-X","utf8",pack.__file__,
                          str(sealed),str(tmp_path/"isolated")],check=True,capture_output=True)
    assert plain.stdout.decode("ascii").strip()==d["pack_sha256"]
    assert pack.verify_manufacturing_pack(tmp_path/"isolated")==d
    assert d["schema"]=="V4-MFG-PACK-1" and d["engineering_release"] is False
    assert d["safety_weight"]["mass_kg"]==pytest.approx(sum(
        v["mass_kg"] for v in d["safety_modules_summary"].values()),abs=1.e-6)
    assert d["bridge_reference"]["reference_reference_mm3"]==0.
    doc = json.loads((root/pack.MANIFEST).read_text("utf8"))
    seal = doc.pop("pack_sha256")
    assert seal==canonical_sha256(doc)
    assert all(hashlib.sha256((root/f).read_bytes()).hexdigest()==v for f,v in d["file_sha256"].items())
    for module,(clause,kinds) in MODULES.items():
        row = d["safety_modules_summary"][module]
        assert row["clause"]==clause
        assert row["count"]==sum(p.kind==kinds[0] for p in m.instances)>0
        assert row["mass_kg"]==pytest.approx(sum(p.unit_mass_kg*p.instance_count
                                                for p in m.parts if p.kind in kinds))
    def rows(file,fields):
        path = root/file
        assert path.read_bytes().startswith(b"\xef\xbb\xbf")
        with path.open(encoding="utf-8-sig",newline="") as f:
            table = csv.DictReader(f)
            assert table.fieldnames==fields
            return list(table)
    cut=rows(d["cut_list_csv"],("part_key,part_no,zone,section_spec,standard_code,material_grade,length_mm,"
        "cut_angle_start_deg,cut_angle_end_deg,qty,unit_mass_kg,total_mass_kg,weld_grade,coating_spec,clause_ids,"
        "mfg_drawing_id,kind,quantity,instance_ids,part_keys,axis_length_mm,finished_overall_length_mm,"
        "miter_orientation,saw_blank_length_mm,stock_length_mm,trim_allowance_mm,corrosion_env,"
        "start_sx,start_sy,end_sx,end_sy").split(","))
    buy=rows(d["purchased_bom_csv"],("item_code,name,category,spec_model,standard_code,grade_or_rating,qty,"
        "unit,unit_mass_kg,total_mass_kg,clause_ids,notes,model_quantity,instance_ids").split(","))
    parts = {p.part_key:p for p in m.parts}
    assert len({r["part_key"] for r in cut})==len(cut)==d["cut_rows"]
    assert len({r["mfg_drawing_id"] for r in cut}) == len(cut) == audit["unique_drawings"]
    assert sorted(i for r in cut+buy for i in json.loads(r["instance_ids"])) == sorted(
        i.instance_id for i in m.instances)
    for r in cut:
        members = [parts[k] for k in json.loads(r["part_keys"])]
        assert not any(p.ref_only or p.bom_exclude for p in members)
        assert parts[r["part_key"]].part_no == r["part_no"]
        assert all(p.mfg_drawing_id == r["mfg_drawing_id"] for p in members)
        assert int(r["qty"]) == int(r["quantity"]) == sum(p.instance_count for p in members)
        assert json.loads(r["instance_ids"]) == sorted(i for p in members for i in p.instance_ids)
        assert float(r["stock_length_mm"]) == float(r["length_mm"]) == float(r["saw_blank_length_mm"]) >= (
            float(r["finished_overall_length_mm"])) >= float(r["axis_length_mm"]) > 0
    flanges = [r for r in cut if r["kind"] == "bolted splice flange"]
    assert len(flanges) == 4
    assert sum(int(r["quantity"]) for r in flanges) == (56 if key == "fish" else 48)
    index = json.loads((root/"drawing_index.json").read_text("utf8"))["drawings"]
    assert {r["mfg_drawing_id"] for r in index} == {r["mfg_drawing_id"] for r in cut}
    for record in index:
        ident = record["mfg_drawing_id"]
        cnc = _r12_entities(root/"plates_cnc"/(ident+".dxf"))
        assert all(e[0] in ("POLYLINE","VERTEX","SEQEND","CIRCLE") and
                   e[8] in ("OUTLINE","DRILL") for e in cnc)
        assert all(int(e[70]) & 1 for e in cnc if e[0] == "POLYLINE")
        fab = _r12_entities(root/"part_drawings"/(ident+".dxf"))
        assert sum(e[0] == "DIMENSION" for e in fab) == len(record["dimensions"]) >= 2
        if record["kind"] == "bolted splice flange":
            assert {d["role"] for d in record["dimensions"]} >= {"PITCH","GAUGE","END","EDGE"}
            assert "4-Φ22" in (root/record["part_drawing_svg"]).read_text("utf8")
            assert (root/record["part_drawing_pdf"]).read_bytes().startswith(b"%PDF-")
    assert sum(float(r["total_mass_kg"] or 0.) for r in cut+buy)==pytest.approx(m.expected_mass_kg,abs=1.e-6)
    assert sum(int(r["qty"]) for r in buy if "10.9S" in r["grade_or_rating"])==sum(
        i.kind in ("M20 shank","lock bolt shank") for i in m.instances)
    for word in ("IP54","IP65","风速仪","A4-70","轨端橡胶缓冲器","GB/T 1231—2024"):
        assert word in str(buy)
    assert "Ref_Bridge" not in str(cut+buy) and "HN200" not in str(cut+buy)
    assert len(d["plates_fab_dxf_files"])==len(d["plate_details"])>=6
    assert {v["family"] for v in d["plate_details"].values()}>={
        "splice_flange","node_gusset","anti_derail_hook","wind_lock_clamp","drive_motor_mount"}
    for name,meta in d["plate_details"].items():
        p=parts[meta["part_key"]]
        entities = _r12_entities(root/name)
        assert entities[0][0]=="POLYLINE" and int(entities[0][70])&1
        points=[(float(v[10]),float(v[20])) for v in entities if v[0]=="VERTEX"]
        holes=[(float(v[10]),float(v[20]),float(v[40])*2) for v in entities if v[0]=="CIRCLE"]
        assert points==list(p.contours_mm[0]) and holes==[h[:3] for h in p.holes_mm]
        assert len(holes)>=2 and {h[2] for h in holes}=={22.}
        notes=" ".join(v[1] for v in entities if v[0]=="TEXT")
        assert all(t in notes for t in ("BLANK ","QTY ","END ","EDGE ","PITCH ","GB 50017","DEBURR",p.part_no))
        x0,y0=map(min,zip(*points))
        for i,(x,y,d0) in enumerate(holes,1):
            assert f"H{i}   X {x-x0:.4f}   Y {y-y0:.4f}" in notes
        assert meta["end_mm"]>=44 and meta["edge_mm"]>=33 and meta["pitch_mm"]>=66
    print(key,d["cut_rows"],len(buy),len(d["plate_details"]),d["mass_balance_kg"],seal)
    path=root/d["plates_fab_dxf_files"][0]
    good=path.read_bytes()
    try:
        path.write_bytes(good.replace(b"AC1009",b"AC0000"))
        with pytest.raises(ValueError,match="digest"):
            pack.verify_manufacturing_pack(root)
        with pytest.raises(ValueError,match="digest"):
            pack.export_manufacturing_pack(m,root)
    finally:
        path.write_bytes(good)
    assert pack.verify_manufacturing_pack(root)==d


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
    # R1 stock is net. Reintegrate every journal, bolt hole and stepped bore once.
    from IntelligentDesignEngine.deep_span.m4_cad_sw.evidence import stock_evidence
    stock_evidence(manifest)
    assert manifest.expected_mass_kg == pytest.approx(ref_takeoff_kg, abs=1e-5)
    removed_kg = sum(p.instance_count*p.removed_volume_mm3*p.density_kg_m3*1e-9
                     for p in manifest.parts)
    assert removed_kg > 0.
    assert manifest.preflight_summary["gross_mass_kg"] == pytest.approx(
        ref_takeoff_kg+removed_kg, abs=1e-5)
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


def test_serialize_manifest_and_build_plan_determinism(l3_fleet_fabricated, tmp_path, monkeypatch):
    spec, layout, shop = l3_fleet_fabricated["M1_L3_F06_ZERO_CLASH"]
    manifest = compile_level3_graph_to_sw_ir(spec, layout=layout, parts=shop["parts"])

    from IntelligentDesignEngine.deep_span.m4_cad_sw import schema
    monkeypatch.setattr(schema, "DEFAULT_WORKSPACE_ROOT", str(tmp_path))
    scratch_dir = tmp_path / "serialize"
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
            part_path=r"E:\SolidWorks_CAD_Workspace\models\r2_flagships\PRT_bad_dim.SLDPRT",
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
            part_path=r"E:\SolidWorks_CAD_Workspace\models\r2_flagships\PRT_bad_rel.SLDPRT",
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


def test_live_failures_never_turn_into_zero(monkeypatch):
    from types import SimpleNamespace
    from IntelligentDesignEngine.deep_span.m4_cad_sw import com_driver as cd

    class Detection:
        done = False
        def GetInterferences(self):
            raise RuntimeError("native detection failed")
        def GetInterferenceCount(self):
            return 0
        def Done(self):
            self.done = True

    manager = Detection()
    doc = SimpleNamespace(InterferenceDetectionManager=manager)
    with pytest.raises(RuntimeError, match="native detection failed"):
        cd._interferences(doc)
    assert manager.done
    manager.done = False
    manager.GetInterferences = lambda: None
    manager.GetInterferenceCount = lambda: 1
    with pytest.raises(RuntimeError, match="Inconsistent interference"):
        cd._interferences(doc)
    assert manager.done
    manager.done = False
    manager.GetInterferences = lambda: (SimpleNamespace(
        Volume=2.75e-9, Components=(SimpleNamespace(Name2="two"), SimpleNamespace(Name2="one")),
        IsPossibleInterference=False, Ignore=False),)
    hit, = cd._interferences(doc)
    assert manager.done and hit["volume_mm3"] == pytest.approx(2.75)
    assert hit["pair"] == ["one", "two"]

    def broken(_):
        raise OSError("GetErrorCode2 failed")
    monkeypatch.setattr(cd, "ref", lambda *args: SimpleNamespace(value=False))
    bad = SimpleNamespace(FirstFeature=SimpleNamespace(GetErrorCode2=broken))
    with pytest.raises(OSError, match="GetErrorCode2 failed"):
        cd.SolidWorks2018ComBackend._audit_feature_tree(bad)
    with pytest.raises(RuntimeError, match="No features"):
        cd.SolidWorks2018ComBackend._audit_feature_tree(SimpleNamespace(FirstFeature=None))


def test_guarded_prompts_and_bulk_settings_restore_even_on_exceptions():
    from types import SimpleNamespace
    from IntelligentDesignEngine.deep_span.m4_cad_sw.features import suppressed_prompts
    from IntelligentDesignEngine.deep_span.m4_cad_sw.com_driver import _bulk_insert

    prefs = {7: True, 10: True}
    sw = SimpleNamespace(GetUserPreferenceToggle=prefs.__getitem__, SetUserPreferenceToggle=prefs.__setitem__)
    with pytest.raises(RuntimeError, match="sketch"):
        with suppressed_prompts(sw):
            assert prefs == {7: False, 10: False}
            raise RuntimeError("sketch")
    assert prefs == {7: True, 10: True}
    fm = SimpleNamespace(EnableFeatureTree=True, EnableFeatureTreeWindow=True)
    view = SimpleNamespace(EnableGraphicsUpdate=True)
    with pytest.raises(RuntimeError, match="insertion"):
        with _bulk_insert(SimpleNamespace(FeatureManager=fm, ActiveView=view)):
            assert not (fm.EnableFeatureTree or fm.EnableFeatureTreeWindow or view.EnableGraphicsUpdate)
            raise RuntimeError("insertion")
    assert fm.EnableFeatureTree and fm.EnableFeatureTreeWindow and view.EnableGraphicsUpdate


def test_smoke_contract_tamper_and_transform_roundtrip():
    from types import SimpleNamespace
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import smoke_manifest
    from IntelligentDesignEngine.deep_span.m4_cad_sw.com_driver import _pose, sw_transform

    m = smoke_manifest()
    assert SwAssemblyManifest.from_json(m.to_json()).to_json() == m.to_json()
    assert all(mate.mate_type in ("Fix", "Lock") for mate in m.mates)
    assert len(m.parts) == len(m.instances) == 3
    # The 204 mm flange adds 22 mm of stock. The four through drills are unchanged.
    assert m.expected_mass_kg == pytest.approx(26.432444991695 + 22*18*160*7.85e-6, abs=1e-6)
    assert len({k for k in m.custom_properties_map() if k.endswith("_sha256")}) == 4
    flange, = [p for p in m.parts if p.bore_count]
    assert len(flange.holes_mm) == 4
    assert all(h[2:] == (22., 18.) for h in flange.holes_mm)
    obj = m.to_dict()
    obj["instances"][0]["transform_4x4"][0][0] += .1
    with pytest.raises(ValueError, match="seal"):
        SwAssemblyManifest.from_json(json.dumps(obj))
    obj.pop("manifest_sha256")
    obj["manifest_sha256"] = canonical_sha256(obj)
    with pytest.raises(ValueError, match="SE"):
        SwAssemblyManifest.from_json(json.dumps(obj))
    for inst in m.instances:
        v = sw_transform(inst)
        target = SimpleNamespace(IsFixed=inst.grounded, Transform2=SimpleNamespace(ArrayData=v))
        assert _pose(target, inst)[1:] == (0., 0.)
        v[9] += .0005
        with pytest.raises(RuntimeError, match="Pose rejected"):
            _pose(target, inst)


def test_generated_grade_library_with_density_only_buffer_and_e_only_paths(tmp_path, monkeypatch):
    from xml.etree import ElementTree as et
    from IntelligentDesignEngine.deep_span.m4_cad_sw.features import material_database
    from IntelligentDesignEngine.deep_span.m4_cad_sw import features
    monkeypatch.setattr(features, "DEFAULT_MODELS_DIR", str(tmp_path))

    for bad in (r"D:\unrelated\file.STEP", r"E:\other", r"E:\SolidWorks_CAD_Workspace\..\other"):
        with pytest.raises(ValueError, match="inside"):
            require_non_c_drive_path(bad)
    from IntelligentDesignEngine.deep_span.m4_cad_sw import schema
    monkeypatch.setattr(schema, "DEFAULT_WORKSPACE_ROOT", str(tmp_path))
    folder = tmp_path / "grade_cards"
    try:
        path = material_database(folder)
        assert path.read_bytes().startswith(b"\xff\xfe")
        assert {item.get("name"): float(item.find("physicalproperties/DENS").get("value"))
                for item in et.parse(path).iter("material")} == {
                    "Q355B": 7850, "Q460C": 7850, "6082-T6": 2700,
                    "6061-T6": 2700, "304_SS": 7930, "G10": 1850, "reference": 2400, "EPDM": 1150}
        grades={"Q355B":(206,.28,470,355),"Q460C":(206,.28,550,460),
                "6082-T6":(70,.33,310,260),"6061-T6":(69,.33,260,240),
                "304_SS":(193,.30,515,205),"G10":(20,.20,276,200),
                "reference":(33,.20,2.9,2)}
        materials=list(et.parse(path).iter("material"))
        assert len(materials)==len(grades)+1
        for item in materials:
            name=item.attrib["name"]
            if name=="EPDM":
                assert tuple(float(item.find("physicalproperties").find(k).attrib["value"]) for k in ("EX","NUXY","DENS","SIGXT","SIGYLD"))==(6.1e6,.49,1150.,10e6,5e6)
                assert item.find("shaders/cgshader2").attrib["name"]=="Rubber"
                continue
            e,nu,xt,yld=grades[name]
            props=item.find("physicalproperties")
            assert tuple(float(props.find(k).attrib["value"]) for k in ("EX","NUXY","SIGXT","SIGYLD"))==(
                e*1e9,nu,xt*1e6,yld*1e6)
            shader=item.find("shaders/cgshader2").attrib["name"].lower()
            assert shader and "plastic" not in shader
            if name in ("6082-T6","6061-T6"):
                assert "aluminum" in shader
            if name in ("Q355B","Q460C","304_SS"):
                assert "steel" in shader
            optics=item.find("swatchcolor/{*}Optical").attrib
            assert float(optics["Transparency"])==(.65 if name=="reference" else 0.)
            if name not in ("G10","reference"):
                assert float(optics["Specularity"])>.4 and float(optics["Shininess"])>.3
        assert material_database(folder)==path
        from IntelligentDesignEngine.deep_span.m4_cad_sw.proof import material_cards
        cards=material_cards(path)
        assert cards["6082-T6"]["si"]["EX"]==70e9
        assert cards["reference"]["optical"]["Transparency"]==.65
        original=path.read_bytes()
        try:
            path.write_bytes(original.decode("utf-16").replace("SteelPlainCarbon","defaultplastic").encode("utf-16"))
            with pytest.raises(ValueError,match="native material"):
                material_cards(path)
            with pytest.raises(FileExistsError):
                material_database(folder)
        finally:
            path.write_bytes(original)
    finally:
        if folder.exists():
            (folder / "structural_grades.sldmat").unlink(missing_ok=True)
            folder.rmdir()



def test_section_projection_preserves_world_shape_and_cut_length():
    import numpy as np
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import Shop
    from IntelligentDesignEngine.deep_span.m4_cad_sw.compiler import _extract_part_geometry

    shop = Shop()
    forms = {}
    for kind, expected in [("RHS", "RHS"), ("BOX", "BOX"), ("I", "I_BEAM"), ("flat", "FLAT")]:
        row = shop.sweep(1, kind, (0,0,0), (420,0,0), (0,120,0), (0,0,70), kind, 6)
        forms[expected] = row
    forms["CONTOUR_PLATE"] = shop.sheet(2, "gusset", [(0,0), (50,0), (50,90), (15,110)], 0, 8)
    forms["ROUND"] = shop.rod(2, "pin", (7,8,9), (33,44,0), 10, 3)
    forms["PLATE"] = shop.plate(2, "deck", -1, -6, 3, 500, 12, 200)
    for expected, row in forms.items():
        rec = _extract_part_geometry(dict(row, rho_t_mm3=7.85e-9), {})
        assert rec["section_profile"] == expected
        t = np.array(rec["transform_4x4"])
        if expected == "ROUND":
            assert rec["wall_thickness_mm"] == 7 and rec["extrusion_mm"] == 55
        elif expected == "PLATE":
            assert rec["extrusion_mm"] == 12
            assert rec["world_origin_mm"] == (249., 0., 103.)
        else:
            _, a, d, inners = row["shape"]
            for loop, reference in zip(rec["contours_mm"], [a,*inners], strict=True):
                pts = np.array([(x, y, -rec["extrusion_mm"]/2, 1) for x,y in loop])
                assert np.allclose((pts @ t.T)[:, :3], reference)
    skew = shop.bar(2, "ramp", 10, 10, 410, 310, -70, 50, 30, 3)
    rec = _extract_part_geometry(dict(skew, rho_t_mm3=7.85e-9), {})
    assert rec["extrusion_mm"] == 500 and rec["miter_slopes"] == pytest.approx((.75,.75))
    for i in (0,1):
        points = np.array([(x,y,(i-.5)*500+rec["miter_slopes"][i]*x,1)
                           for x,y in rec["contours_mm"][0]])
        xyz = (points @ np.array(rec["transform_4x4"]).T)[:, :3]
        assert np.allclose(xyz, np.asarray(skew["shape"][1])+i*skew["shape"][2])


def test_transport_bolts_are_physical_and_non_destructive(l3_fleet_fabricated):
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import transport_inventory
    from collections import Counter
    spec, layout, shop = l3_fleet_fabricated["M1_L3_FISHBELLY_35_4M"]
    prior = canonical_sha256(shop["parts"])
    parts = shop["parts"]
    info = transport_inventory(parts, layout)
    assert canonical_sha256(shop["parts"]) == prior
    assert max(info["segment_lengths_mm"]) <= 12500
    assert info["M20_bolts"] == 112 and info["flanges"] == 56
    kinds = Counter(p["kind"] for p in parts)
    for kind in ("M20 shank", "hex nut", "bolt head"):
        assert kinds[kind] == 112
    from IntelligentDesignEngine.deep_span.m4_cad_sw.evidence import _transport_evidence
    ir = compile_level3_graph_to_sw_ir(spec, layout, parts, source_details={"transport": info})
    fit = _transport_evidence(ir)
    assert fit["coaxial_fasteners"] == 112 and fit["nominal_radial_clearance_mm"] == 1
    assert [len(c["removable_shanks"]) for c in fit["stations"]] == [16, 16, 16]
    assert fit["maximum_member_length_mm"] <= 12500
    # A shifted nut still has the right count, but does not share a fastener axis.
    nut = next(i for i in ir.instances if i.kind == "hex nut")
    t = [list(row) for row in nut.transform_4x4]
    t[1][3] += 3
    shifted = replace(nut, world_origin_mm=tuple(row[3] for row in t[:3]),
                      transform_4x4=tuple(tuple(row) for row in t))
    damaged = replace(ir, instances=tuple(shifted if i is nut else i for i in ir.instances))
    with pytest.raises(ValueError, match="fastener axes"):
        _transport_evidence(damaged)
    flanges = [p for p in ir.parts if p.kind == "bolted splice flange"]
    assert sum(p.instance_count for p in flanges) == 56
    assert all(len(p.holes_mm) == 4 and p.removed_volume_mm3 > 0 for p in flanges)
    assert any(p.miter_slopes[0] != p.miter_slopes[1] for p in ir.parts)
    with pytest.raises(PreflightError, match="transport split"):
        transport_inventory(shop["parts"], dict(layout,cuts=[-30000., 0., 16000.]))


def test_missing_readback_metrics_fail_closed():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import smoke_manifest

    class MissingMeasurement(MockSolidWorksBackend):
        def reopen_and_readback(self, assembly_path):
            values = super().reopen_and_readback(assembly_path)
            del values[self.omit]
            return values

    manifest = smoke_manifest()
    for key in ("interference_volume_mm3", "interference_pairs", "rebuild_error_count", "rebuild_warning_count"):
        backend = MissingMeasurement()
        backend.omit = key
        with pytest.raises(KeyError, match=key):
            build_and_audit_assembly(manifest, backend)
        assert not backend.open_documents
    fail = build_and_audit_assembly(manifest, MockSolidWorksBackend(
        MockFaultConfig(inject_assembly_rebuild_error=True)))
    assert not fail.passed and fail.interference_volume_mm3 is None


def test_fixture_hashes_are_tied_to_real_fixture_geometry():
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import (
        smoke_manifest, interference_control_manifest,
    )

    clean, overlap = smoke_manifest(), interference_control_manifest()
    for m in (clean, overlap):
        facts = m.preflight_summary["source_details"]
        assert m.structural_graph_sha256 == canonical_sha256(facts["fixture_graph"])
        assert m.cut_list_sha256 == canonical_sha256(facts["coupon"]["parts"])
        assert m.physics_sha256 == canonical_sha256(facts["coupon"])
        assert set(m.topology_tags["material_zones"]) == {i.instance_id for i in m.instances}
        assert m.topology_tags["framing_mode"] == "fixture"
        assert m.engineering_release is False
    assert clean.structural_graph_sha256 != overlap.structural_graph_sha256
    assert {p.section_profile for p in overlap.parts} == {"BOX", "I_BEAM", "PLATE"}
    assert {p.material_grade for p in overlap.parts} == {"6061-T6", "304_SS", "G10"}
    # The probe lies wholly within the lower flange footprint, with 2 mm penetration.
    beam, _, probe = overlap.instances
    bounds = [min(beam.world_bounds_mm[1][i], probe.world_bounds_mm[1][i])
              - max(beam.world_bounds_mm[0][i], probe.world_bounds_mm[0][i]) for i in range(3)]
    assert bounds == [80., 50., 2.]
    assert bounds[0]*bounds[1]*bounds[2] == overlap.preflight_summary["source_details"]["expected_volume_mm3"]


def test_transport_cut_rejects_missing_r1_flange(l3_fleet_fabricated):
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import transport_inventory
    _, layout, shop = l3_fleet_fabricated["M1_L3_FISHBELLY_35_4M"]
    parts = list(shop["parts"])
    index = next(i for i,p in enumerate(parts) if p["kind"]=="bolted splice flange")
    parts.pop(index)
    with pytest.raises(PreflightError, match="transport split or flange"):
        transport_inventory(parts,layout)


@pytest.mark.parametrize("failure", [None, "preload", "insert", "pose"])
def test_native_insertion_contract_with_dispatch_stubs(monkeypatch, failure):
    from types import SimpleNamespace as Obj
    from IntelligentDesignEngine.deep_span.m4_cad_sw import com_driver as cd
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import smoke_manifest

    m = smoke_manifest(run_id="offline_"+uuid.uuid4().hex)
    events, opened, closed = [], [], []
    tree = Obj(EnableFeatureTree=True, EnableFeatureTreeWindow=True)
    view = Obj(EnableGraphicsUpdate=True)
    doc = Obj(FeatureManager=tree, ActiveView=view, GetTitle="Assembly",
              ViewZoomtofit2=lambda: None, ClearSelection2=lambda *a: None)
    math_api = Obj(_FlagAsMethod=lambda key: events.append(key))
    math_api.CreateTransform = lambda val: Obj(ArrayData=val)
    sw = Obj(GetMathUtility=math_api, NewDocument=lambda *a: doc,
             DocumentVisible=lambda flag, kind: events.append((flag, kind)),
             CloseDoc=closed.append)
    monkeypatch.setitem(sys.modules, "pythoncom", Obj(VT_R8=5, VT_ARRAY=8192))

    def variant(kind, value):
        assert kind == 8197 and len(value) == 16
        if failure == "pose":
            value[9] += .005
        return value

    monkeypatch.setitem(sys.modules, "win32com.client", Obj(VARIANT=variant))
    monkeypatch.setattr(cd, "null_dispatch", lambda: None)
    monkeypatch.setattr(cd, "_units", lambda *a: None)
    monkeypatch.setattr(cd, "_activate", lambda *a: doc)
    monkeypatch.setattr(cd, "_rebuild", lambda *a: {"clean": True})
    monkeypatch.setattr(cd, "ref", lambda: Obj(value=0))

    def preload(name, kind, flags, config, errors, warnings):
        assert events[-1] == (False, cd.SW_DOC_PART)
        assert flags == cd.SW_OPEN_DOC_SILENT and kind == cd.SW_DOC_PART
        if failure == "preload" and opened:
            raise RuntimeError("preload")
        opened.append(name)
        return Obj(GetTitle=name, GetPathName=name)
    sw.OpenDoc6 = preload

    def insert(name, *args):
        assert len(set(opened)) == len(m.parts) == len(opened)
        assert name in opened and not closed
        assert not tree.EnableFeatureTree and not tree.EnableFeatureTreeWindow and not view.EnableGraphicsUpdate
        if failure == "insert":
            raise RuntimeError("insert")
        i = events.count("insert")
        events.append("insert")
        part = Obj(Name2=m.instances[i].component_name, IsFixed=(i == 0), Select4=lambda *a: True,
                   SelectByMark=lambda append, mark: mark==1)
        def unfix():
            assert i == 0 and not hasattr(part, "Transform2")
            events.append("unfixed")
            part.IsFixed = False
        def fix():
            assert not part.IsFixed and hasattr(part, "Transform2")
            part.IsFixed = True
            events.append("fixed")
        doc.UnfixComponent, doc.FixComponent = unfix, fix
        return part
    doc.AddComponent5 = insert
    from IntelligentDesignEngine.deep_span.m4_cad_sw import mates
    monkeypatch.setattr(mates,"ref",lambda:Obj(value=0))
    def mate(*args):
        assert args[0]==16 and not args[11]
        args[-1].value=1
        events.append("mate")
        return Obj(Type=16)
    doc.AddMate5=mate

    def save(*args):
        assert tree.EnableFeatureTree and tree.EnableFeatureTreeWindow and view.EnableGraphicsUpdate
        assert events.count("unfixed") == 1 and events.count("fixed") == 1
        assert events.count("mate")==len(m.instances)-1
        return {"ok": True}

    monkeypatch.setattr(cd, "_save", save)
    driver = SolidWorks2018ComBackend()
    driver.templates = {cd.SW_DOC_ASSEMBLY: "test.asmdot"}
    monkeypatch.setattr(driver._sta, "check", lambda: None)
    driver._sw_app = sw
    monkeypatch.setattr(driver, "_set_custom_properties", lambda *a: None)
    if failure:
        with pytest.raises(RuntimeError, match="Pose rejected" if failure == "pose" else failure):
            driver.create_assembly(m, Path(m.assembly_file))
    else:
        assert driver.create_assembly(m, Path(m.assembly_file))["ok"]
    assert opened and closed == opened[::-1]
    assert events[-1] == (True, cd.SW_DOC_PART)
    assert tree.EnableFeatureTree and tree.EnableFeatureTreeWindow and view.EnableGraphicsUpdate


def test_cpm_fallback_and_export_failures(monkeypatch):
    from types import SimpleNamespace as Obj
    from IntelligentDesignEngine.deep_span.m4_cad_sw import com_driver as cd
    from IntelligentDesignEngine.deep_span.m4_cad_sw.campaign import smoke_manifest

    monkeypatch.setitem(sys.modules, "pythoncom", Obj(com_error=OSError))
    monkeypatch.setattr(cd, "ref", lambda kind, value: Obj(value=value))
    events = []
    driver = SolidWorks2018ComBackend(log=lambda name, **kw: events.append((name, kw)))
    def fail(*a):
        raise OSError("unavailable property manager")
    doc = Obj(Extension=Obj(CustomPropertyManager=lambda c: Obj(Get5=fail)),
              GetCustomInfoValue=lambda config, key: "false")
    assert driver._read_custom_properties(doc, ["engineering_release"]) == {"engineering_release": "false"}
    assert events[0][0] == "property_fallback"
    doc.GetCustomInfoValue = fail
    with pytest.raises(OSError):
        driver._read_custom_properties(doc, ["engineering_release"])

    class ExportError(MockSolidWorksBackend):
        def export_step(self, *a):
            raise RuntimeError("failed to export")
    backend = ExportError()
    with pytest.raises(RuntimeError, match="failed to export"):
        build_and_audit_assembly(smoke_manifest(), backend)
    assert not backend.open_documents


@pytest.mark.parametrize(("timeouts", "expected_status"), [([True, True], 2), ([True, False], 0), ([False], 0)])
def test_smoke_timeout_is_bounded_and_uses_distinct_private_runs(monkeypatch, timeouts, expected_status):
    from contextlib import nullcontext
    from IntelligentDesignEngine.deep_span.m4_cad_sw import run_m4_cad_sw_verify as runner
    seen, reports = [], []
    def run(m, seconds):
        assert seconds == 180
        assert m.design_id == "SMOKE_3"
        seen.append(Path(m.assembly_file))
        stop = timeouts[len(seen)-1]
        return {"timed_out": stop, "audit": {"passed": not stop}}
    monkeypatch.setattr(runner, "lock_temp", lambda: None)
    monkeypatch.setattr(runner, "exclusive_session", nullcontext)
    monkeypatch.setattr(runner, "live_case", run)
    monkeypatch.setattr(runner, "_failure_report", reports.append)
    assert runner.main(["--smoke"]) == expected_status
    assert len(set(seen)) == len(seen) == len(timeouts)
    assert len(reports) == int(expected_status == 2)
    if reports:
        assert len(reports[0]) == 2


def test_inventory_integration_handles_nested_bores_and_mitered_caps():
    import math
    from types import SimpleNamespace as Part
    from IntelligentDesignEngine.deep_span.m4_cad_sw.evidence import integrate_stock
    # A 4 x 2 prism has centroid x=2 and mean thickness 11 under z1-z0 = 10 + x/2.
    prism = Part(section_profile="CONTOUR_PLATE", contours_mm=(((0,0), (4,0), (4,2), (0,2)),),
                 extrusion_mm=10, miter_slopes=(0., .5), holes_mm=())
    assert integrate_stock(prism) == (88., 0.)
    prism.miter_slopes = (0., 0.)
    prism.holes_mm = ((2., 1., 1., 10.), (2., 1., 1.6, 3.), (2., 1., 1.8, 1.))
    gross, removed = integrate_stock(prism)
    assert gross == 80
    assert removed == pytest.approx(math.pi * (.5**2*7 + .8**2*2 + .9**2))


def test_industrial_finish_contrast_and_role():
    from types import SimpleNamespace as NS
    from IntelligentDesignEngine.deep_span.m4_cad_sw import builder as b
    def render(kind,grade="Q355B",group="01_"):
        return b.appearance(NS(kind=kind,group=group),NS(material_grade=grade))
    steel=render("root chord")
    assert steel==render("vertical web")==render("tower post")
    deck=render("aluminum checker","6082-T6","04_")
    assert min(deck[:3])>max(steel[:3]) and deck[5]>steel[5]
    guard=render("waist rail")
    assert guard==render("ladder rung")==render("landing rail")==render("toe board")
    assert steel==render("sway X")==render("bottom X")==render("lower tie")
    for color in (steel,guard,render("bolted splice flange")):
        assert max(color[:3])-min(color[:3]) < .09 and color[5]>.5
    assert render("bolted splice flange")[0]<steel[0]<guard[0]
    assert render("P16 grate edge")==deck
    assert render("machined wheel")==render("hex nut")==render("guide pin")==render("M20 shank")
    assert render("machined wheel")[5]>deck[5]
    amber=render("insulating sleeve","G10")
    assert .5>amber[0]>amber[1]>amber[2] and amber!=guard
    assert .40<render("sound screen","reference","11_")[7]<.65
    assert render("concrete","reference","11_")[7]==.65
    assert render("HN200 rail")!=render("running strip")
    for kind in ("HN200 rail","running strip"):
        dark=render(kind)
        assert dark[0]<dark[1]<dark[2] and dark[7]==0
        assert max(dark[:3])+.25<min(b.CONCRETE[:3])


def test_part_cache_copy_replay_and_tamper_fail_closed(tmp_path,monkeypatch):
    from IntelligentDesignEngine.deep_span.m4_cad_sw import part_cache as pc, bundle, campaign, schema
    from IntelligentDesignEngine.deep_span.m4_cad_sw.schema import SwPartSpec
    models=tmp_path/"models"
    exports=tmp_path/"exports"
    monkeypatch.setattr(pc,"DEFAULT_MODELS_DIR",str(models))
    monkeypatch.setattr(pc,"DEFAULT_EXPORTS_DIR",str(exports))
    monkeypatch.setattr(bundle,"DEFAULT_EXPORTS_DIR",str(exports))
    base=campaign.smoke_manifest().parts[0]
    monkeypatch.setattr(schema,"DEFAULT_WORKSPACE_ROOT",str(tmp_path))
    monkeypatch.setattr(schema,"DEFAULT_MODELS_DIR",str(models))
    assert isinstance(base,SwPartSpec)
    def spec(name):
        return replace(base,part_path=str(models/name/base.file_name))
    db=tmp_path/"grades.sldmat"
    template=tmp_path/"template.prtdot"
    db.write_bytes(b"test-database")
    template.write_bytes(b"test-template")
    ctx=pc.cache_context(db,template)
    src,dst=spec("source"),spec("second")
    first,second=map(Path,(src.part_path,dst.part_path))
    first.parent.mkdir(parents=True)
    first.write_bytes(b"test-only native bytes")
    save=dict(ok=True,error_mask=0,warning_mask=0,path=str(first))
    props=dict(rebuild=dict(clean=True),save=save,grade=base.material_grade)
    assert pc.restore(dst,ctx,second) is None
    built=pc.store(src,ctx,first,props)
    assert not built["hit"] and built["key"]==pc.cache_key(dst,ctx)
    other=replace(dst,instance_ids=("one","two"),instance_count=2)
    assert pc.cache_key(other,ctx)==built["key"]
    assert pc.cache_key(replace(dst,part_sha256="0"*64),ctx)!=built["key"]
    db.write_bytes(b"changed grade data")
    assert pc.restore(dst,pc.cache_context(db,template),second) is None
    hit=pc.restore(dst,ctx,second)
    binary,index=pc._paths(hit["key"])
    assert hit["hit"] and first.read_bytes()==second.read_bytes()==binary.read_bytes()
    assert not first.samefile(second) and not second.samefile(binary)
    receipt=dict(evidence=dict(props,cache=hit,cache_open_mask=0,copy_verified=True),
                 sha256=bundle.digest(second))
    assert pc.validate_copy(dst,receipt,ctx["database"])==ctx
    with pytest.raises(ValueError,match="destination"):
        pc.restore(dst,ctx,second)
    dst=spec("third")
    binary.write_bytes(b"wrong")
    with pytest.raises(ValueError,match="invalid native template cache"):
        pc.restore(dst,ctx,Path(dst.part_path))
    assert not Path(dst.part_path).exists()
    binary.write_bytes(first.read_bytes())
    data=bundle.read(index)
    data["context"]["version"]="changed"
    bundle.write(index,data)
    with pytest.raises(ValueError,match="invalid native template cache"):
        pc.restore(dst,ctx,Path(dst.part_path))
