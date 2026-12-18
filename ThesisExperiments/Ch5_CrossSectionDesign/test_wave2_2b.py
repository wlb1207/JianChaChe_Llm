"""Offline 2B regression. No COM server, MAPDL launch or archive submission."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

import apdl_geometry_kernel as kernel
import blindzone as bz
import bridge_design as bd
import build_parametric_apdl as ap
import design_space_contract as space
import dynamic_case_registry as reg
import wave2_geometry as proof
from adaptive_layout import component_schedule
from design_contract import normalize_design, design_hash
from design_status import MappingRequired
from fixed_span import fixed_delta, layout_spec
from test_design_space_and_status import extreme
from wave2_native import design_for
from native_station_audit import check_stations

DOCS = Path(__file__).resolve().parents[2]/"docs"


def example(**kwargs):
    d = design_for("A150")
    d.pop("arm_delta_mm")
    return normalize_design(dict(d,**kwargs))


def g04():
    b = example()["bridge"]
    b.pop("wind_q_pa")
    return dict(bridge=dict(b,name="G04_4200", bottom_width_mm=8100,web_top_width_mm=10900,
                            deck_total_width_mm=16800,girder_height_mm=2550,walkway_to_soffit_mm=2200,
                            rated_load_kn=15))


def solve_design(d):
    return ap.render_apdl_macro(reg._params(d,reg.OPTIONS,None))


class MemberMapping(unittest.TestCase):
    def test_full_189_station_sweep(self):
        scan = proof.grid()
        self.assertEqual(scan["before_counts"],{"PASS":151,"CHORD_GUARD_REQUIRED":36,
                                               "P12_STATION_REVIEW_REQUIRED":2})
        self.assertEqual(scan["after_passed"],189)
        self.assertEqual(len({r["evidence"]["ascii_lf_sha256"] for r in scan["rows"]}),189)
        contacts = {}
        for r in scan["rows"]:
            m = r["evidence"]
            self.assertGreater(m["chord_min_dx_mm"],0)
            self.assertEqual((m["steps"],m["chord_paths"],m["p12_reverse"]),(11,8,0))
            if r["code"]=="CHORD_GUARD_REQUIRED":
                self.assertEqual(m["root_order"],"web_P20")
                self.assertGreater(m["root_min_pitch_mm"],.6)
                seat = m["root_one_face"]
                self.assertGreater(seat["joint_mm"][0],seat["seat_mm"][0])
                self.assertEqual(seat["joint_mm"][0],seat["original_web_mm"][0])
            if m["contacts"]:
                contact, = m["contacts"]
                contacts[r["n2"],r["h"],r["arm"]] = contact["contact_offset_mm"]
                self.assertEqual(contact["source"],"frame_tie/P13_drop")
                self.assertEqual(contact["seat_mm"][0],contact["tread_mm"][0])
                self.assertEqual(len(set(contact["roles"])),4)
                self.assertGreater(contact["seat_mm"][1]-contact["tread_mm"][1],.6)
        self.assertEqual(set(contacts),{(6,70,40),(6,85,90)})
        self.assertAlmostEqual(contacts[6,70,40],.318619950366)
        self.assertAlmostEqual(contacts[6,85,90],.353910164980)

    def test_no_relaxation_for_close_nodes_or_inclined_tread_link(self):
        with self.assertRaisesRegex(ValueError,"0.6 mm"):
            solve_design(example(arm_delta_mm=-75.6))
        text,m=solve_design(example(n2=6,arm_delta_mm=40))
        points,edges=kernel.parse_beams(text)
        i,j,_,_=next(e for e in edges if e[2]==19 and points[e[0]][2]==points[e[1]][2]==50
                     and points[e[0]][0]==points[e[1]][0] and abs(points[e[1]][1]-points[e[0]][1])<12)
        high,low=sorted([i,j],key=lambda k:-points[k][1])
        x,y,z=points[low]
        for off,rise in ((.0501,10.),(0.,.599)):
            bad=dict(points)
            bad[high]=(x+off,y+rise,z)
            with self.assertRaises(ValueError):
                kernel.audit_beams(bad,edges,m["n_steps_per_side"]+1)

    def test_main_chord_and_step_reference_and_patch(self):
        d=design_for("A150")
        t,m=solve_design(d)
        plan=component_schedule(d)
        self.assertAlmostEqual(math.degrees(math.atan2(28,45)),31.890791801845708)
        self.assertAlmostEqual(plan["stair_pitch_mm"],524.5467)
        self.assertAlmostEqual(plan["stair_run_mm"],425+15*math.cos(math.radians(32)))
        self.assertAlmostEqual(plan["stair_rise_mm"],258+15*math.sin(math.radians(32)))
        self.assertIn("XFD_L = XF_L - 435.72072",t)
        x,y=m["stair_mapping"]["rung_xy_left_mm"][5]
        px,py,pz=m["load_plan"]["patches"]["P17"]
        self.assertAlmostEqual(px,round(x,2)+17.832-round(plan["stair_run_mm"]-2,5)/2)
        self.assertAlmostEqual(py,round(y,2)+27)
        self.assertEqual(pz,675.)

    def test_arm_registration_and_scope(self):
        for a,tier,passed in ((-300,300,False),(-201,300,False),(-200,200,True),
                              (-150,150,True),(100,100,True),(150,150,True),
                              (200,200,True),(300,300,True),(301,None,False)):
            m=space.mapping_review(example(arm_delta_mm=a))
            self.assertEqual(m["arm_tier_mm"],tier)
            self.assertEqual(m["apdl_geometry_passed"],passed)
            self.assertFalse(m["whole_vehicle_verified"])

    def test_transverse_guard_stubs_remain_orthogonal_at_splices(self):
        for n2 in (5,6,7):
            text,m=solve_design(example(n2=n2))
            points,edges=kernel.parse_beams(text)
            registered=m["guard_stub_registration"]
            self.assertEqual(len(registered),4*(n2-5))
            for s in registered:
                self.assertAlmostEqual(s["before_mm"][1]-s["after_mm"][1],.002)
                a,b=s["post"],s["rail"]
                self.assertEqual(points[a][:2],points[b][:2])
                self.assertIn((a,b,19,0),edges)
                bad=[(0,0,0),(0,.0051,40)]
                with self.assertRaisesRegex(ValueError,"guard stub"):
                    kernel.register_guard_stubs(bad,[(1,2,19,0),(1,3,13,0),(2,4,15,0),(2,5,15,0)],[(1,2)])

    def test_linear_solver_option_keeps_physics(self):
        d=example(n2=7)
        t,_=solve_design(d)
        settings=dict(reg.OPTIONS,linear_solver="pcg4")
        s,_=ap.render_apdl_macro(reg._params(d,settings,None))
        self.assertEqual(t,s.replace("EQSLV,PCG,1.0E-12\nPCGOPT,4\n",""))
        for settings in (dict(mesh_esize=0),dict(mesh_esize=1.001),dict(mesh_esize=True),
                         dict(linear_solver="unsafe")):
            with self.assertRaises(ValueError):
                reg._inputs(d,settings)


class RailAndFlat(unittest.TestCase):
    def test_continuous_gauge_and_ownership_of_halfway_points(self):
        b=example()["bridge"]
        for gauge in (4199,4199.2,4199.5,4199.999997,4200,4200.000003,4200.49,4200.5,
                      4200.51,4200.999,4201,4350,4450,4450.0001234,4725,4725.00001,4999.5001):
            with self.subTest(gauge=gauge):
                bridge=dict(b,rail_gauge_mm=gauge)
                matches=[]
                for n in range(3,8):
                    delta=fixed_delta(n,5,bridge)
                    if abs(1050*n+2*delta-gauge)<=space.APDL["nominal_tolerance_mm"]:
                        matches.append((n,delta))
                self.assertEqual(len(matches),1)
                n,delta=matches[0]
                self.assertAlmostEqual(delta,(gauge-1050*n)/2)
                self.assertAlmostEqual(sum(layout_spec(n,5,delta)["bays_mm"]),gauge)
                d=example(n1=n,bridge=bridge)
                m=proof.proposal(d)
                self.assertAlmostEqual(m["pins_mm"][1]-m["pins_mm"][0],gauge)
                self.assertAlmostEqual(component_schedule(d)["rail_generated_mm"],gauge)
                self.assertNotIn("GAUGE_CONFIRMATION",space.mapping_review(d)["reason_codes"])

    def test_shell_edges_lc7_and_pressure_preserve_the_same_gauge(self):
        b=example()["bridge"]
        for gauge in (4199.991,4200.01,4200.999,4450.0001234,4725.00001,5250.005):
            n=4 if gauge<=4725 else 5
            t,m=solve_design(example(n1=n,bridge=dict(b,rail_gauge_mm=gauge)))
            stations=[float(line.split("=")[1]) for line in t.splitlines() if line.startswith("P35X(")]
            length=stations[-1]-stations[0]
            self.assertAlmostEqual(length,3740+gauge,places=7)
            center=m["load_plan"]["patches"]["P35"][0]
            for edge in (center-100,center+100):
                self.assertLess(min(abs(x-edge) for x in stations),1.e-7)
            self.assertAlmostEqual(length*1270,m["load_plan"]["mid_area_mm2"],places=5)
            emitted=t.split("P_MID_UNIF = LIVE_MID_N/(")[1].split("*")[0]
            self.assertAlmostEqual(length,float(emitted),places=7)

    def test_outer_flat_moves_outboard_only(self):
        _,base=solve_design(example())
        for amount in (-300,-100,100,525,1150,6750,7350):
            with self.subTest(amount=amount):
                d=example(custom_outer_flat_mm=amount)
                tag=space.mapping_review(d)
                self.assertEqual(d["topology_tag"],"custom_outer_flat")
                self.assertEqual(tag["mapping_layer"],"APDL_CONCEPT")
                self.assertFalse(tag["cad_verified_domain"] or tag["apdl_geometry_passed"])
                self.assertNotEqual(design_hash(d),design_hash(example()))
                t,m=solve_design(d)
                self.assertTrue(t.isascii())
                self.assertIn("CUSTOM_OUTER_FLAT CONCEPT ONLY",t)
                proof=m["custom_outer_flat"]
                self.assertEqual(proof["pin_x_mm"],base["fixed_span"]["pin_x_mm"])
                self.assertLessEqual(proof["pitch_mm"],570.)
                self.assertEqual(proof["added_frames_each"],max(0,math.ceil(amount/570)))
                self.assertEqual(m["l_span_mm"],base["l_span_mm"])
                self.assertAlmostEqual(m["l_cant_mm"]-base["l_cant_mm"],amount)
                self.assertAlmostEqual(m["veh_len_mm"]-base["veh_len_mm"],2*amount)
                self.assertAlmostEqual(m["load_plan"]["patches"]["P17"][0],
                                       base["load_plan"]["patches"]["P17"][0]-amount)
                self.assertAlmostEqual(m["station_x_mm"]["LEFT"],base["station_x_mm"]["LEFT"]-amount)
                self.assertEqual(m["p12_backward_segments"],0)
                self.assertFalse(m["p16_support_verified"])
        for val in (-450,50,99.99):
            m=space.mapping_review(example(custom_outer_flat_mm=val))
            self.assertEqual(m["mapping_layer"],"SEARCH")
            self.assertIn("OUTER_FLAT_MAPPING_REQUIRED",m["apdl_blockers"])

    def test_no_custom_bearing_or_real_case(self):
        d=example(custom_outer_flat_mm=525)
        with patch.object(reg,"batch_path") as start:
            with self.assertRaises(MappingRequired):
                reg.register_case(d,"unused","unused",dry_run=False)
            with self.assertRaises(MappingRequired):
                reg.register_case(d,"unused","unused",p16_extremes_tsv=str(DOCS/"x.tsv"))
            with self.assertRaisesRegex(ValueError,"concept only"):
                ap.run_parametric_apdl(reg._params(d,reg.OPTIONS,None),Path("."))
            start.assert_not_called()
        with self.assertRaises(ValueError):
            example(custom_outer_flat_mm=525,topology_tag="single_fixed")
        with self.assertRaises(ValueError):
            example(custom_outer_flat_mm=float("nan"))


class NativeBoundaries(unittest.TestCase):
    def test_exact_sw_points_need_the_entire_evidence_chain(self):
        from wave2_evidence import ACCEPTED
        current = [r for r in space.CAD["verified"] if r["copy"].startswith("wave2_2b_20261218/")]
        self.assertEqual({r["copy"].split("/")[-1] for r in current},{a[0] for a in ACCEPTED.values()})
        for case, (tag, edit, _, _) in ACCEPTED.items():
            d = design_for(case)
            r, = [v for v in current if v["copy"].endswith("/"+tag)]
            self.assertEqual(r["design_sha256"], design_hash(d))
            self.assertEqual(r["edit_id"], edit)
            self.assertEqual(space.mapping_review(d)["mapping_layer"],"CAD_PARAMETER_WITNESS")
            self.assertFalse(space.mapping_review(d)["whole_vehicle_verified"])
            self.assertFalse(space.mapping_review(dict(d, web_mm=5.001))["cad_verified_domain"])
            for label in ("audit","design","level1","level2","saved","extremes","assembly","metrology"):
                with patch.dict(r,{label+"_sha256":""}):
                    self.assertFalse(space.mapping_review(d)["cad_verified_domain"])
        # At the 2B cut-off the exact negative-arm point had no witness.
        prior=[r for r in space.CAD["verified"] if not r["copy"].startswith("wave2_2c_20261218/")]
        with patch.dict(space.CAD,verified=prior):
            for delta,arm in ((.25001,0),(75.01,0),(125.01,0),(0,149.99),(0,-150)):
                self.assertIsNone(space.cad_record(4,5,delta,arm,(70,70,5,5,5)))
        for delta,arm in ((.25001,0),(75.01,0),(125.01,0),(0,149.99)):
            self.assertIsNone(space.cad_record(4,5,delta,arm,(70,70,5,5,5)))

    def test_missing_or_overlapping_station_blocks_an_otherwise_clean_assembly(self):
        def check(groups,plan):
            with patch("native_station_audit.extrema",return_value={k:[v] for k,v in groups.items()}):
                return check_stations(None,plan)["issues"]
        for case in ("N65","N47"):
            plan=component_schedule(design_for(case))
            coords={"桁架1/35-花":(0,0,0)}
            for i in range(plan["n1"]):
                z=(i-(plan["n1"]-1)/2)*1050
                coords[f"桁架1/7-方管a{i}"]=(1,0,z)
                coords[f"桁架1/7-方管b{i}"]=(-1,0,z)
                coords[f"桁架1/21-方管{i}"]=(0,0,z)
            for i in range(plan["n2"]-1):
                for sign in (-1,1):
                    for face in (-1,1):
                        coords[f"桁架2/7-方管{sign}/{face}/{i}"]=(face,28*1220*i/53,sign*(4100+45*1220*i/53))
            self.assertEqual(check(coords,plan),[])
            coords["桁架1/7-方管a2"]=coords["桁架1/7-方管a1"]
            self.assertEqual(check(coords,plan),["mid_front"])
            del coords["桁架2/7-方管-1/-1/1"]
            self.assertIn("left_back",check(coords,plan))


class BlindZone(unittest.TestCase):
    def test_gap_is_overall_width_not_gauge(self):
        self.assertAlmostEqual(bz.blind_width(100),1732.0754716981132)
        self.assertEqual(list(bz.TIERS),[100,150,200,300])
        for tier,end in zip(bz.TIERS,(900,800,700,550)):
            row=bz.width_coverage(tier,bz.FLATS)
            self.assertEqual(row["remaining_full_gap_mm"],0.)
            self.assertEqual(row["flat_sequence_each_mm"][-1],end)
            # Removing small offsets must reveal holes between disconnected intervals.
            self.assertGreater(bz.width_coverage(tier,[1000,1050])["remaining_full_gap_mm"],0)

    def test_g04_witness_replays_at_unchanged_rail(self):
        req=g04()
        result=bz.closure(req)
        self.assertEqual(result["first"],"flat")
        found=result["flat_only"]
        c=found["candidate"]
        self.assertEqual(found["layer"],"APDL_CONCEPT")
        self.assertFalse(found["boarding_path_verified"] or found["macro"]["solved"])
        self.assertEqual(c["custom_outer_flat_mm"],1150)
        options=dict(n1=c["n1"],n2=c["n2"],arm_delta_mm=c["arm_delta_mm"],spec=c["spec"])
        self.assertEqual(bd.solve(dict(req,options=options))["status"],"NO_LAYOUT")
        out=bd.solve(dict(req,options=dict(options,custom_outer_flat_mm=1150)))
        self.assertIn("定制外侧平段",out["message"])
        sel=out["selected"]
        self.assertEqual(sel["rail_mm"],4200)
        self.assertEqual(sel["design_sha256"],found["design_sha256"])
        self.assertAlmostEqual(sel["clearance_mm"],156.24245496)
        self.assertEqual(out["mapping"]["mapping_layer"],"APDL_CONCEPT")
        self.assertEqual(found["macro"]["ascii_lf_sha256"],proof.proposal(sel["design"])["ascii_lf_sha256"])

    def test_grid_prefilter_agrees_with_full_polygon_checks(self):
        req=bd.norm_request(g04())
        geom=bd.section_geometry(req["bridge"])
        grid=bz.base_rows(4,0.)
        grid=grid[(grid[:,2]==4)&(abs(grid[:,4])<=100)]
        flats=[0,525,1050,1150,1250]
        rows,f=bz.screen(grid,geom,flats)
        possible={(rows[i,3],rows[i,4],f[i]) for i in bz.eligible(rows,f,req,geom)}
        exact=set()
        for _,_,_,s,a,*rest in grid:
            for flat in flats:
                car=bd.car_for(dict(n1=4,n2=4,spec=bz.SECTIONS[int(s)],arm_mm=a,
                                    inner_delta_mm=0,custom_outer_flat_mm=flat))
                if not bd.score_geometry(req,geom,car)["errors"]:
                    exact.add((s,a,flat))
        self.assertTrue(exact)
        self.assertFalse(exact-possible)

    def test_mapping_and_landing_direction_screen_do_not_promote_candidates(self):
        req=g04()
        strict=bz.with_corner_and_mapping(req)
        selected=strict["selected"]
        self.assertTrue(selected["radius_screen"])
        self.assertIsNotNone(selected["macro"])
        self.assertFalse(selected["boarding_path_verified"])
        self.assertFalse(selected["whole_vehicle_verified"])
        c=selected["candidate"]
        opts=dict(n1=c["n1"],n2=c["n2"],spec=c["spec"],arm_delta_mm=c["arm_delta_mm"],
                  custom_outer_flat_mm=c.get("custom_outer_flat_mm",0),require_corner=True)
        r=bd.solve(dict(bridge=dict(req["bridge"],walkway_to_soffit_mm=selected["walkway_mm"]),options=opts))
        self.assertEqual(r["status"],"GEOMETRY_CANDIDATE")
        self.assertEqual(r["selected"]["design_sha256"],selected["design_sha256"])

    def test_walkway_change_has_separate_installation_and_radius(self):
        b=dict(g04()["bridge"],name="G02_new",bottom_width_mm=7000,web_top_width_mm=None,
               deck_total_width_mm=14800,is_streamlined_box=True,nose_tip_height_mm=1836,
               rail_mode="free",rail_gauge_mm=None,walkway_to_soffit_mm=1950)
        o=dict(n1=5,n2=4,spec="S0",arm_mm=0)
        self.assertEqual(bd.solve(dict(bridge=b,options=o))["status"],"NO_LAYOUT")
        r=bd.solve(dict(bridge=b,options=dict(o,walkway_range=[1950,2030])))
        self.assertEqual(r["status"],"LAYOUT_REVIEW")
        self.assertEqual(r["request"]["bridge"]["walkway_to_soffit_mm"],1950)
        self.assertEqual(r["selected"]["design"]["bridge"]["walkway_to_soffit_mm"],2030)
        self.assertLess(r["selected"]["radial_margin_mm"],0)
        self.assertFalse(r["whole_vehicle_verified"])
        r=bd.solve(dict(bridge=b,options=dict(o,walkway_range=[1800,1950],walkway_range_mm=[1800,1950])))
        self.assertEqual(r["status"],"INPUT_REQUIRED")

    def test_flat28_retains_quantified_rejection(self):
        req=dict(bridge=extreme())
        output=bd.solve(dict(req,options=dict(n1_range=[1,10],n2_range=[1,10])))
        self.assertEqual(output["status"],"NO_LAYOUT")
        gap={item["code"]:item["excess_mm"] for item in output["nearest"]["errors"]}
        self.assertEqual(gap["gap"],150)
        self.assertAlmostEqual(gap["tower"],1582.9057377)
        self.assertAlmostEqual(gap["height"],1597.05049,places=4)
        changed=bz.closure(req)["flat_only"]
        self.assertTrue(changed["hit"])
        self.assertEqual(changed["layer"],"APDL_CONCEPT")
        self.assertGreater(changed["candidate"]["custom_outer_flat_mm"],6000)
        self.assertFalse(changed["mapping"]["cad_verified_domain"])
        self.assertFalse(changed["whole_vehicle_verified"])
