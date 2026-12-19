"""2D regression tests. All fixtures are repository files or synthetic arrays."""
import copy
import hashlib
import io
import csv
import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

import bridge_design as design
import design_status as level
import dynamic_case_registry as registry
import wave2d_cases as cases
from bridge_outline import section_geometry, outline_data
from clearance_traces import edges, signed_distance, trace_minimum
from design_contract import normalize_design, design_hash
from design_search import candidate_layouts, run_search
from envelope_solver import BridgeCrossSectionInput, solve_cross_section, _point_in_poly
from envelope_solver_v2 import solve_cross_section_v2
from fea_post_audit import contour_records, ORIGIN, loaded_clearance
from profile_cli import respond
from profile_confirmation import Incomplete, confirmed_request
from profile_exchange import HEADER, csv_rows
from profile_import import read_points, read_dxf
from profile_report import dxf_text, section_svg
from profile_solids import convex_cells, simple_ring, area2
from rotated_clearance import (BeamPaths, ShellPaths, OFFSETS, dimensions, local_axes,
                               rotate, quadratic, verify_curvatures)


def body(case):
    return cases.candidate(case)[0]["selected"]["design"]


def solve_only(req):
    return design.solve(req)["selected"]


class MultiProfileTests(unittest.TestCase):
    def test_double_box_does_not_fill_axis_or_join_inner_webs(self):
        d = body("double_box")
        g = section_geometry(d["bridge"], d["outline"])
        self.assertEqual(len(g["contours"]),2)
        self.assertFalse(any(_point_in_poly(0.,4000.,cell) for cell in g["cells"]))
        for side, name, height in (("left","boxL",2000),("right","boxR",2080)):
            support = g["sides"][side]["rail_support"]
            self.assertEqual((support["contour_id"],support["y_mm"]),(name,height))
        records = contour_records(dict(d["bridge"],outline=d["outline"]),483.)
        self.assertEqual([r["id"] for r in records],["boxL","boxR","tray_R"])
        self.assertEqual(records[1]["xy_mm"][0],[ORIGIN[0]+810,2563])
        self.assertTrue(all(r["xy_mm"][0]==r["xy_mm"][-1] for r in records))

    def test_both_search_entries_reproduce_the_locked_layout(self):
        for case in cases.CASES:
            with self.subTest(case=case):
                row = solve_only(cases.request(case))
                d = row["design"]
                bridge = BridgeCrossSectionInput(**d["bridge"])
                dims = dict(chord_h_mm=d["chord_mm"][1], portal7_offset_mm=d.get("portal7_offset_mm",0.))
                window = dict(n1=d["n1"],n2=d["n2"])
                direct = solve_cross_section_v2(bridge,outline=d["outline"],search_options=window,**dims)
                search = candidate_layouts(bridge,dict(dims,outline=d["outline"]),only=(d["n1"],d["n2"]))
                self.assertEqual(direct["recommended"]["sides"],row["sides"])
                self.assertEqual(search["recommended"]["sides"],row["sides"])
                self.assertEqual(search["evaluated_total"],1)
                legacy = solve_cross_section(bridge,outline=d["outline"],search_options=window)
                self.assertEqual(legacy["evaluated_total"],1)

    def test_rail_support_rejects_wrong_box_inverted_edge_and_vertical_web(self):
        data = cases.request("double_box")
        o = data["outline"]
        for name,i in (("boxR",0),("boxL",1),("boxL",3),("boxL",-1),("bad",0),("boxL",False)):
            x = copy.deepcopy(o)
            x["rail_supports"]["left"].update(contour_id=name,edge=i)
            with self.subTest(support=(name,i)),self.assertRaises(ValueError):
                outline_data(x,{})
        x = copy.deepcopy(o)
        x["contours"][0]["zones"][3] = "soffit"
        x["rail_supports"]["left"]["edge"] = 3
        with self.assertRaisesRegex(ValueError,"朝下"):
            outline_data(x,{})

    def test_tee_nonmonotone_lower_boundary_and_specified_rib(self):
        req = cases.request("t_girder")
        shape = section_geometry(req["bridge"], req["outline"])
        self.assertFalse(any(_point_in_poly(800,2300,c) for c in shape["cells"]))
        self.assertTrue(any(_point_in_poly(2010,2300,c) for c in shape["cells"]))
        req["outline"]["rail_supports"]["right"]["edge"]=8
        rejected = design.solve(req)
        self.assertEqual(rejected["level_c"]["status"],level.GEOMETRY_INFEASIBLE_WITHIN_SCOPE)
        self.assertIn("RAIL",rejected["reason_codes"])
        self.assertEqual(rejected["nearest"]["sides"]["right"]["rail_support"]["signed_margin_mm"],-1880)
        req["outline"]["contours"][0]["zones"][10]="soffit"
        req["outline"]["rail_supports"]["right"]["edge"]=10
        with self.assertRaisesRegex(ValueError,"肋底"):
            outline_data(req["outline"],{})

    def test_free_rails_need_actual_width_on_both_sides(self):
        req = cases.request("t_girder")
        req["bridge"].update(rail_mode="free",rail_gauge_mm=None)
        answer = design.solve(req)
        self.assertEqual(answer["status"],"NO_LAYOUT")
        self.assertEqual([s["rail_support"]["signed_margin_mm"] for s in
                          answer["nearest"]["sides"].values()],[-300.,-300.])

    def test_hanger_blockage_detected_even_above_lug(self):
        req = cases.request("double_box")
        req["outline"]["obstacles"].append([2050,-280,2150,-200])
        answer = design.solve(req)
        self.assertEqual(answer["status"],"NO_LAYOUT")
        self.assertEqual(answer["reason_codes"],["HANGER_PATH_BLOCKED"])
        issues = answer["nearest"]["sides"]["right"]["rail_support"]["blocked_by"]
        self.assertEqual(issues[0]["id"],"obstacle_1")
        d = body("double_box")
        d["outline"] = req["outline"]
        with patch.object(registry.ap,"run_parametric_apdl",side_effect=AssertionError("no solver")), \
             self.assertRaisesRegex(ValueError,"rail interface"):
            registry._check_supports(d)

    def test_side_requests_obstacles_and_global_sign(self):
        data = cases.request("double_box")
        row = solve_only(data)
        left, right = (row["sides"][name] for name in ("left","right"))
        self.assertNotEqual(left["worst_reach_mm"],right["worst_reach_mm"])
        self.assertEqual([left["contour_id"],right["contour_id"]],["boxL","tray_R"])
        self.assertFalse(any(z.startswith("wing_soffit") for z in left["zone_reach_mm"]))
        self.assertTrue(any(z.startswith("wing_soffit") for z in right["zone_reach_mm"]))
        data["outline"]["obstacles"].append([-1200,-900,-1000,0])
        miss=design.solve(data)
        point=miss["nearest_candidate"]
        self.assertEqual((point["critical_side"],point["contour_id"]),("left","obstacle_1"))
        self.assertLess(point["min_clearance_mm"],0.)
        self.assertLess(point["critical_bridge_xy_mm"][0],0.)
        self.assertAlmostEqual(point["errors"][0]["excess_mm"],150.-point["min_clearance_mm"])
        self.assertEqual(miss["nearest"]["sides"]["right"],right)

    def test_concave_signed_outline_and_topological_errors(self):
        ring = [[-5,0],[-2,0],[-2,4],[2,4],[2,0],[5,0],[5,7],[-5,7]]
        for points in (ring,ring[::-1]):
            triangles=convex_cells(simple_ring(points))
            self.assertAlmostEqual(sum(area2(t) for t in triangles),abs(area2(points)))
            self.assertFalse(any(_point_in_poly(0,2,t) for t in triangles))
        for invalid in ([[0,0],[2,0],[1,0],[0,4]], [[0,0],[1,1],[2,2]],
                        [[0,0],[4,4],[0,3],[5,0]],[[0,0],[math.nan,0],[1,1]]):
            with self.assertRaises(ValueError):
                simple_ring(invalid)
        req=cases.request("double_box")
        req["outline"]["contours"][1]["vertices_mm"][0][0]=-2000
        self.assertEqual(design.assess(req)["status"], level.INPUT_INCOMPLETE)

    def test_one_geometry_contract_does_not_claim_a_new_native_vehicle(self):
        from design_space_contract import fidelity, mapping_review
        row = cases.candidate("double_box")[0]
        self.assertFalse(row["engineering_release"] or row["cad_verified"])
        self.assertEqual(row["cad_backend"],"oem_native")
        d = body("streamlined")
        d.update(custom_outer_flat_mm=1150.,topology_tag="custom_outer_flat")
        route=fidelity(mapping_review(d))
        self.assertEqual((route["cad_backend"],route["fidelity_tier"]),("apdl_concept","APDL_CONCEPT"))
        self.assertFalse(route["cad_verified"])
        self.assertIn("桥梁与检查车",section_svg(row["geometry"],row["selected"]))

    def test_adaptive_and_locked_design_match_explicit_profiles(self):
        from adaptive_layout import adaptive_layout
        from run_section_design import analysis_spec
        for key in cases.CASES:
            d = body(key)
            raw = cases.request(key)
            seed = {k:v for k,v in d.items() if k not in ("bridge","outline","confirmation")}
            seed.update({k:v for k,v in raw.items() if k!="options"})
            with self.subTest(case=key):
                self.assertEqual(normalize_design(seed),d)
                response = adaptive_layout(dict(design=seed,section_type=d["outline"]["kind"],
                    hard_locks=["layout","chord_section"], n1_range=[4,4], n2_range=[d["n2"]]*2))
                self.assertEqual(response["design_sha256"],design_hash(d))
                self.assertEqual(response["selected"]["cad_backend"],"oem_native")
                self.assertEqual(response["fidelity_tier"],"CAD_PARAMETER_WITNESS")
                self.assertFalse(response["cad_verified"] or response["engineering_release"])
                self.assertEqual(analysis_spec(d).get("confirmation"),d.get("confirmation"))
        d=body("double_box")
        self.assertEqual(adaptive_layout(dict(design=d,section_type="t_girder"))["status"],"INPUT_INCOMPLETE")
        d["bridge"]["wing_root_thick_mm"]=400
        with self.assertRaisesRegex(ValueError,"单箱尺寸"):
            normalize_design(d)

    def test_unconfirmed_drawing_rejected_across_adaptive_and_locked_entries(self):
        from adaptive_layout import adaptive_layout
        from run_section_design import main
        d=body("streamlined")
        d["confirmation"]["confirmed"]=False
        decision=adaptive_layout(dict(design=d))["level_c"]
        self.assertEqual(decision["status"],"INPUT_INCOMPLETE")
        self.assertEqual(decision["searched_scope"]["evaluated"],0)
        self.assertIn("confirmed=True",decision["missing_fields"])
        for stage in ("validate","cad","apdl"):
            with self.subTest(stage=stage),patch("sys.argv",["run_section_design.py",stage,
                    "--spec","unused.json","--tag","offline"]),patch.object(Path,"read_bytes",
                    return_value=json.dumps(d).encode()),patch("builtins.print") as output, \
                    patch.object(Path,"mkdir",side_effect=AssertionError("case creation")), \
                    self.assertRaises(SystemExit) as ctx:
                main()
            self.assertEqual(ctx.exception.code,2)
            self.assertEqual(json.loads(output.call_args.args[0])["level_c"],decision)

    def test_joint_search_binds_and_checks_every_catalogue_entry(self):
        from joint_candidates import geometry_matrix,run_joint_search
        from llm_closed_loop_engine import load_leak_free_catalog
        d=body("streamlined")
        bridge=BridgeCrossSectionInput(**d["bridge"])
        catalog=load_leak_free_catalog()[:2]
        catalog[0]["confirmation"]=copy.deepcopy(d["confirmation"])
        for seed in (False,True):
            matrix=geometry_matrix(bridge,catalog,seed_only=seed,search_options=dict(n1=4,n2=5))
            layout,=matrix["candidates"]
            self.assertEqual(layout["compatible_specs"],["S0","S1"])
            for entry in layout["by_spec"].values():
                self.assertEqual(entry["sides"]["right"]["contour_id"],"noseA")
        self.assertNotIn("confirmation",catalog[1])
        catalog[1]["outline"]=body("t_girder")["outline"]
        self.assertEqual(geometry_matrix(bridge,catalog)["status"],"INPUT_INCOMPLETE")
        self.assertEqual(run_search(bridge,4,5,"S0",None,"blocked",candidate_catalog=catalog,
            evaluator=lambda *_: self.fail("FE request"))["status"],"INPUT_INCOMPLETE")
        catalog[0]["confirmation"]["confirmed"]=False
        failed=run_joint_search(bridge,4,5,"S0",None,"blocked",lambda *_: self.fail("model request"),
            candidate_catalog=catalog,evaluator=lambda *_: self.fail("FE request"))
        self.assertIn("confirmed=True",failed["level_c"]["missing_fields"])
        self.assertEqual((failed["model_calls"],failed["candidate_evaluations"]),(0,0))

    def test_search_cannot_switch_away_from_the_confirmed_section(self):
        req = cases.request("streamlined")
        invalid = dict(req["confirmation"], confirmed=False)
        answer = run_search(BridgeCrossSectionInput(**req["bridge"]),4,5,"S0",None,"offline",
                            confirmation=invalid,evaluator=lambda *_: self.fail("evaluation"))
        self.assertEqual(answer["status"],"INPUT_INCOMPLETE")
        self.assertEqual(answer["searched_scope"]["evaluated"],0)


class ProfileExchangeTests(unittest.TestCase):
    def test_full_ring_roundtrip(self):
        for case in cases.CASES:
            with self.subTest(case=case):
                record = cases.candidate(case)[0]
                geo = record["geometry"]
                out = io.StringIO()
                csv.writer(out).writerows([HEADER,*csv_rows(geo)])
                result = read_points(out.getvalue())
                dxf = read_dxf(dxf_text(geo,record["selected"]))
                self.assertEqual(dxf["outline"],result["outline"])
                self.assertEqual(dxf["rail_gauge_mm"],4200.)
                self.assertEqual(dxf["datum_xy_mm"],[0.,2000.])
                self.assertEqual(dxf["pending"],0)

    def test_chinese_layer_ascii_roundtrip_and_case_ambiguity(self):
        data=cases.request("double_box")
        shape=data["outline"]
        shape["contours"][0]["id"]=shape["rail_supports"]["left"]["contour_id"]="左箱_甲"
        shape["obstacles"][0]["id"]="右侧管线2"
        geom=section_geometry(data["bridge"],shape)
        text=dxf_text(geom)
        self.assertTrue(text.isascii())
        self.assertIn(r"\U+5DE6",text)
        self.assertEqual(read_dxf(text)["outline"],{k:v for k,v in shape.items() if k!="targets_by_side"})
        with self.assertRaises(ValueError):
            read_dxf(text.replace(r"\U+5DE6","\\U+FFXX"))
        with self.assertRaisesRegex(ValueError,"唯一编号"):
            read_dxf(text.replace("BRIDGE_boxR",r"BRIDGE_\U+5DE6\U+7BB1_\U+7532"))

    def test_legacy_csv_keeps_explicit_axis_and_rejects_invalid_segments(self):
        text="侧别,点号,向外距离_mm,相对梁底高度_mm,到达该点的段名,桥缘相对梁底高度_mm\n"
        part="左侧,0,0,0,起点,3400\n左侧,1,3700,0,梁底,3400\n左侧,2,5600,3000,腹板,3400\n"
        text+=part+part.replace("左侧","右侧")
        self.assertEqual(read_points(text)["outline"]["right"][1],[3700.,0.,"梁底"])
        for before,after in (("0,0,0,起点","0,1,0,起点"),("腹板","未知"),("3700,0","3700,10"),
                             ("5600","3500"),("3000","3600")):
            with self.subTest(invalid=after),self.assertRaises(ValueError):
                read_points(text.replace(before,after))

    def test_complex_text_alone_does_not_authorize_a_symmetric_box(self):
        from profile_requirements import extract
        for title in ("双箱梁","多肋 T 梁","非对称箱梁带风嘴"):
            parsed=extract(title+"，腹板顶宽 12 m，轨距 4.2 m")
            self.assertNotIn("is_streamlined_box",parsed["bridge"])
            self.assertTrue(any("逐边轮廓" in x for x in parsed["review"]))

    def test_declared_units_and_origin(self):
        text=(cases.EXAMPLES/"double_box.csv").read_text("utf8")
        rows=list(csv.reader(io.StringIO(text)))
        for row in rows[1:]:
            row[1:4]=["m","10","5"]
            row[7:9]=[float(row[7])/1000+10,float(row[8])/1000+5]
        out=io.StringIO()
        csv.writer(out).writerows(rows)
        self.assertEqual(read_points(text)["outline"],read_points(out.getvalue())["outline"])
        for changes in ((1,""),(1,"in"),(2,""),(3,"NaN"),(6,"2"),(7,"inf"),(9,"unknown"),(10,"centre")):
            table=copy.deepcopy(rows)
            table[1][changes[0]]=changes[1]
            out=io.StringIO()
            csv.writer(out).writerows(table)
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                read_points(out.getvalue())

    def test_dxf_refuses_unknown_geometry(self):
        text=(cases.EXAMPLES/"t_girder.dxf").read_text("utf8")
        for before,after in (("DATUM_T_GIRDER","0"),("$INSUNITS\n70\n4","$INSUNITS\n70\n0"),
            ("AcDbPolyline\n90","AcDbPolyline\n42\n0.01\n90"),("LWPOLYLINE","ARC"),
            ("RAIL_LEFT","SURF_SOFFIT"),("BRIDGE_T5","BRIDGE"),("OBSTACLE_tube_L","OBSTACLE"),
            ("AcDbPolyline\n90","AcDbPolyline\n230\n-1\n90"),("SURF_SOFFIT","OTHER"),
            ("70\n1\n10","70\n0\n10"),("20\n2000.00000000","20\nNaN")):
            self.assertIn(before,text)
            with self.subTest(replacement=after),self.assertRaises(ValueError):
                read_dxf(text.replace(before,after))
        record = cases.candidate("double_box")[0]
        drawing = dxf_text(record["geometry"],record["selected"])
        with self.assertRaisesRegex(ValueError,"中线冲突"):
            read_dxf(drawing.replace("AcDbPoint\n10\n0\n","AcDbPoint\n10\n100\n"))

    def test_confirmation_requires_real_boolean_and_complete_dimensions(self):
        initial=cases.request("streamlined")
        for key,value in (("confirmed",False),("confirmed",1),("scale",None),("scale",0),("unit","ft"),
                          ("unit",None),("source_kind",None),("kind",None),
                          ("obstacles",None),("contours",[]),("rail_centers",None),("soffit_y",None),
                          ("rail_gauge",410.),("rail_centers",[-710,910]),("source_kind","guess")):
            req=copy.deepcopy(initial)
            req["confirmation"][key]=value
            for op in ("confirm","validate","solve"):
                with self.subTest(op=op,field=key,val=value):
                    r=respond(dict(op=op, request=req))
                    self.assertEqual(r["level_c"]["status"],level.INPUT_INCOMPLETE)
                    self.assertFalse(r["engineering_release"])
                    self.assertTrue(r["missing_fields"] or r["conflicting_fields"])
                    self.assertTrue(set(r["missing_fields"]).isdisjoint(r["conflicting_fields"]))
                    self.assertEqual(r["searched_scope"]["evaluated"],0)

    def test_confirmation_is_idempotent_and_cannot_be_substituted(self):
        req = cases.request("streamlined")
        req["confirmation"].update(source_kind="image", unit="px")
        req["confirmation"].pop("rail_centers")
        req["confirmation"].update(rail_gauge=420.,rail_mid_x=100.)
        accepted=confirmed_request(req)
        self.assertEqual(accepted,confirmed_request(accepted))
        self.assertEqual(accepted["bridge"]["rail_gauge_mm"],4200)
        self.assertEqual(accepted["outline"], body("streamlined")["outline"])
        selected=solve_only(req)
        d=selected["design"]
        self.assertEqual(design_hash(normalize_design(d)),selected["design_sha256"])
        d["outline"]["contours"][0]["vertices_mm"][0][0]+=10.
        with self.assertRaises(Incomplete):
            normalize_design(d)
        with self.assertRaises(Incomplete):
            registry._inputs(d,{})

    def test_unconfirmed_imagery_never_enters_dry_or_real_registry(self):
        d=body("streamlined")
        d["confirmation"]["confirmed"]=False
        with patch.object(registry,"batch_path",side_effect=AssertionError("case creation")):
            for dry in (True,False):
                with self.assertRaises(Incomplete):
                    registry.register_case(d,"offline","absent",dry_run=dry)



class RotationTests(unittest.TestCase):
    @staticmethod
    def minimum(traces, loop):
        return trace_minimum(traces.samples,traces.speed,traces.curvature,traces.evaluate,loop)

    def test_negative_inside_including_a_narrow_reentrant_gap(self):
        ring=[[0,0],[5,0],[5,4],[7,4],[7,0],[12,0],[12,8],[0,8],[0,0]]
        xyz=np.array([[0,0,0],[1,3,-100],[6,2,8],[6,6,0],[12.5,0,90.]])
        for boundary in (ring,ring[::-1]):
            np.testing.assert_allclose(signed_distance(xyz,edges(boundary)),[0,-1,1,-2,.5])

    def test_global_and_oriented_local_axes(self):
        ends=np.zeros((4,2,3))
        ends[:,1,:]=[[1,0,0],[0,0,1],[0,0,-1],[1,0,0]]
        axes,vertical=local_axes(ends,np.array([False,False,False,True]),np.array([[2,1,0.]]))
        np.testing.assert_array_equal(vertical,[False,True,True,False])
        np.testing.assert_allclose(axes[0],np.eye(3))
        np.testing.assert_allclose(axes[1:3,1], [[0,1,0],[0,1,0]])
        np.testing.assert_allclose(axes[3],[[1,0,0],[0,0,-1],[0,1,0]])
        with self.assertRaisesRegex(ValueError,"Degenerate"):
            local_axes(ends[:1],np.array([True]),np.array([[3.,0,0]]))

    def test_rotation_signs_units_and_ij_smisc_cross_check(self):
        axes=np.eye(3)[None]
        turn=np.array([[[0.,0.,0.],[.04,-.02,.07],[.02,-.01,.035]]])
        stress=np.zeros((1,26))
        for columns in ([9,7,8],[22,20,21]):
            stress[0,columns]=[.0004,-.0002,.0007]
        verify_curvatures(axes,np.array([100.]),turn,stress)
        for wrong in (np.degrees(turn),-turn,turn[:,:,::-1]):
            with self.assertRaisesRegex(ValueError,"SMISC"):
                verify_curvatures(axes,np.array([100.]),wrong,stress)
        np.testing.assert_allclose(rotate(np.eye(3)*math.pi/2,np.eye(3)[[1,2,0]]),
                                   np.eye(3)[[2,0,1]],atol=1.e-12)
        np.testing.assert_allclose(rotate(np.zeros(3),np.array([1.,2.,3.])),[1,2,3])

    def test_hrec_and_rect_true_y_z_extents(self):
        section=np.zeros(14)
        section[[0,1,7,8]]=[1,12,50,40]
        np.testing.assert_allclose(dimensions(section),[50,40])
        section[[1,6,13,11]]=[1,8000,8000*50**2/3,8000*40**2/3]
        np.testing.assert_allclose(dimensions(section),[50,40])
        section[1]=13
        with self.assertRaises(ValueError):
            dimensions(section)

    def test_ijk_interpolation_rotation_changes_the_controlling_corner(self):
        points=np.array([[[0.,0.,0.],[0.,0.,100.],[0.,0.,50.]]])
        spin=np.zeros_like(points)
        spin[0,2,2]=math.pi/4
        offsets=np.column_stack([OFFSETS[:,0],OFFSETS[:,1]*2,np.zeros(8)])[None]
        loop=[[4,-10],[10,-10],[10,10],[4,10],[4,-10]]
        linear=BeamPaths(points,np.zeros_like(points),offsets)
        self.assertAlmostEqual(self.minimum(linear,loop)["clearance_mm"],3.)
        rotated=BeamPaths(points,spin,offsets)
        w=self.minimum(rotated,loop)
        self.assertEqual(w["path"],3)
        self.assertAlmostEqual(w["station"],.5)
        self.assertAlmostEqual(w["clearance_mm"],4-3/math.sqrt(2),places=7)
        np.testing.assert_allclose(quadratic(points[0],np.array([0.,1.,.5])),points[0])

    def test_internal_beam_station_beyond_uniform_grid_and_node_screen(self):
        # x=100*t, y=10*(t-.31)^2; a horizontal bridge edge lies below.
        points=np.array([[[0,.961,0],[100,4.761,0],[50,.361,0.]]])
        offsets=np.array([[[0,-1.,1.],[0,1.,1.]]])
        loop=[[-5,-20],[105,-20],[105,-4],[-5,-4],[-5,-20]]
        curve=BeamPaths(points,np.zeros_like(points),offsets)
        result=self.minimum(curve,loop)
        self.assertGreater(result["refinements"],0)
        self.assertAlmostEqual(result["station"],.31,places=4)
        self.assertAlmostEqual(result["clearance_mm"],3.,places=7)
        old=loaded_clearance(loop,[1,2],points[0,:2],[1.,1.],dict(LC1=np.zeros((2,3))))
        self.assertGreater(old["minimum"]["clearance_mm"],result["clearance_mm"])

    def test_shell_edge_controls_between_stations_and_both_faces_sampled(self):
        plate=np.array([[[0.,0,0],[100.,0,0],[100.,0,5],[0.,0,5]]])
        directors=np.broadcast_to([0.,2.,0.],plate.shape)
        paths=ShellPaths(plate,directors)
        loop=[[31.,3.],[31.2,4.],[30.8,4.],[31.,3.]]
        w=self.minimum(paths,loop)
        self.assertAlmostEqual(w["clearance_mm"],1.,places=7)
        self.assertAlmostEqual(w["loaded_xyz_mm"][0],31.,places=3)
        self.assertGreaterEqual(w["path"],6)
        # shell can govern even if every beam corner clears the same obstacle
        beams=np.array([[[0.,-10,0],[100.,-10,0],[50.,-10,0]]])
        q=BeamPaths(beams,np.zeros_like(beams),np.array([[[0.,1.,1.]]]))
        self.assertLess(w["clearance_mm"],self.minimum(q,loop)["clearance_mm"])
        rotated=rotate(np.broadcast_to([math.pi/2,0.,0.],plate.shape),directors)
        self.assertAlmostEqual(self.minimum(ShellPaths(plate,rotated),loop)["clearance_mm"],3.,places=7)

    def test_thin_obstacle_between_all_seed_samples_still_gives_negative_gap(self):
        points=np.array([[[0.,0,0],[100.,0,0],[50.,0,0]]])
        obj=BeamPaths(points,np.zeros_like(points),np.array([[[0.,0,3.]]]))
        loop=[[30.9,-2],[31.1,-2],[31.1,2],[30.9,2],[30.9,-2]]
        self.assertTrue((signed_distance(obj.samples,edges(loop))>0).all())
        self.assertAlmostEqual(self.minimum(obj,loop)["clearance_mm"],-.1,places=7)

    def test_invalid_or_open_boundary_refused(self):
        with self.assertRaises(ValueError):
            edges([[0.,0.],[1.,0.],[0.,1.],[1.,1.]])
        with self.assertRaises(ValueError):
            edges([[0.,0.],[math.nan,0.],[1.,1.],[0.,0.]])


class SealedEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import wave2d_evidence as ev
        cls.ev = ev
        cls.data=ev.read(ev.DOC)

    def test_locked_replay_and_all_input_hashes(self):
        self.ev.offline(self.data)

    def test_three_positive_and_a_loaded_false_positive(self):
        cases_2d=self.data["cases"]
        self.assertEqual(set(cases_2d),set(cases.CASES))
        for key,entry in cases_2d.items():
            p=entry["fea_post_audit"]
            self.assertTrue(p["clearance"]["ok"])
            self.assertEqual(p["clearance_3d"]["ok"],key!="lip_reject")
            self.assertEqual(len(p["steps"]),11)
            self.assertFalse(entry["engineering_release"])
            self.assertFalse(entry["registration"]["cad_verified"])
            self.assertFalse(p["mass"]["residual_applied_to_fea"])
        r=cases_2d["lip_reject"]["level_c"]
        self.assertEqual(r["status"],"GEOMETRY_INFEASIBLE_WITHIN_SCOPE")
        self.assertEqual((r["control"]["contour_id"],r["control"]["element"]),("lip_R",2162))
        self.assertAlmostEqual(r["deficit_mm"],.3747332,places=6)
        static=self.data["profile_checks"]["static_intrusion"]["level_c"]["nearest_candidate"]
        self.assertEqual(static["contour_id"],"clash_L")
        self.assertAlmostEqual(static["min_clearance_mm"],-191.8)

    def test_same_old_nodes_but_new_interior_corner(self):
        for key,legacy,new in (("c2",148.0886797247,148.0525157159),("c3",147.8498240178,147.8048146135)):
            p=self.data["historical_1c"][key]["fea_post_audit"]
            a,b=p["clearance"]["minimum"],p["clearance_3d"]["minimum"]
            self.assertEqual((a["node"],b["element"],b["corner"],b["step"],b["side"]),(2224,2163,2,"LC9","R"))
            self.assertAlmostEqual(a["clearance_mm"],legacy,places=7)
            self.assertAlmostEqual(b["clearance_mm"],new,places=7)
            self.assertTrue(0.<b["station"]<1.)

    def test_six_dof_evidence_and_fixed_station_rotation(self):
        self.assertEqual(self.data["comparison"],self.ev.comparison(self.data))
        self.assertEqual(self.data["archive"]["completed_receipt_ordinals"],[69,70,71,72])
        for case in [*self.data["historical_1c"].values(),*self.data["cases"].values()]:
            post=case["fea_post_audit"]
            fields=copy.deepcopy(case["beam_dofs"])
            self.ev.check_nodal_evidence(fields,post)
            self.assertEqual(len(fields["by_step_f64le_sha256"]),11)
            fields["nodes_ijm"][2]["rotation_rad"][0]+=.001
            with self.assertRaisesRegex(ValueError,"controlling station"):
                self.ev.check_nodal_evidence(fields,post)
        r=self.data["comparison"]["lip_reject"]
        self.assertAlmostEqual(r["at_control_without_rotation_mm"],149.6439281208784,places=7)
        self.assertAlmostEqual(r["at_control_rotation_delta_mm"],-.01866132107403473,places=7)

    def test_no_tampered_control_archive_or_vehicle(self):
        for section,key,bad in (("archive","pending",1),("case","engineering_release",True),
                                ("envelope","deficit_mm",999),("mass","unmapped_residual_kg",0)):
            data=copy.deepcopy(self.data)
            case=data["cases"]["streamlined"]
            post=case["fea_post_audit"]
            target={"archive":data["archive"],"case":case,"envelope":post["clearance_3d"],
                    "mass":post["mass"]}[section]
            target[key]=bad
            with self.subTest(section=section),self.assertRaises(ValueError):
                self.ev.check(data)


if __name__=="__main__":
    unittest.main()
