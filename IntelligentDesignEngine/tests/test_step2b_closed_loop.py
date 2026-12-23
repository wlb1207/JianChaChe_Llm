"""Step 2B tests. All solver integration checks are read-only."""
import json
import math
import sys
import unittest
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

from jsonschema import ValidationError

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))

from IntelligentDesignEngine import _step2b_fem as fem
from IntelligentDesignEngine._step2b_loads import added_mass, inventory, section
from IntelligentDesignEngine.bridgecar_bench_spec import BENCHMARKS, READY
from IntelligentDesignEngine.llm_adapter import DeterministicMockProvider, ModelAgnosticLlmAdapter
from IntelligentDesignEngine.run_step2b_demo import DOCS, EVIDENCE, READY_IDS, JOBS, SK
from IntelligentDesignEngine.skeleton_model import (
    StructureSkeleton, build_skeleton, digest, member_z_range, validate_skeleton_geometry)
from IntelligentDesignEngine.triad_closed_loop import (
    ACCEPT, REJECT, ArchitectAgent, RedTeamCritic, ReflectiveMemoryStore,
    attach_verification, lock_and_resolve, solve_design)
from IntelligentDesignEngine.whole_vehicle_diagnostics import (
    DIRECT, GP, VERIFIED, audit_whole_vehicle, calibrated_model, column_stability_phi,
    estimate_fast_diagnostics, knowledge, replay_ansys_11case_diagnostics)


@lru_cache
def problem(key):
    return next(v for v in BENCHMARKS if v.case_id==key).run(knowledge=knowledge())


def skeleton(key="L1_01",**options):
    return build_skeleton(problem(key).contract,options)


@lru_cache
def cold(key):
    p = problem(key)
    return solve_design(key,p.contract,p.receipt,seed={"chord_mm":p.screen["reference"]["chord_mm"]},
                        pigp_model=calibrated_model())


class SkeletonTests(unittest.TestCase):
    def test_all_ready_round_trips(self):
        self.assertEqual(tuple(v.case_id for v in BENCHMARKS if v.expected_status==READY),READY_IDS)
        for k in READY_IDS:
            with self.subTest(k=k):
                s = skeleton(k)
                self.assertEqual(StructureSkeleton.from_json(s.to_json()),s)
                self.assertEqual(s.skeleton_sha256,skeleton(k).skeleton_sha256)
                self.assertEqual(validate_skeleton_geometry(s)["rigid_body_rank"],6)

    def test_true_4_by_5(self):
        sk = skeleton()
        self.assertEqual([sk.layout[k] for k in ("n1","n2_left","n2_right")],[4,5,5])
        self.assertEqual(sk.layout["left_arm_mm"],sk.layout["right_arm_mm"])
        self.assertEqual({p.x_mm for p in sk.supports},{-2100.,2100.})
        self.assertEqual({p.z_mm for p in sk.supports},{-600.,600.})

    def test_real_arm_gradient_and_k_knees(self):
        sk = skeleton("L4_01")
        self.assertEqual((sk.layout["left_arm_mm"],sk.layout["right_arm_mm"]),(8750,10050))
        end = sk.node([p for p in sk.plates if p.zone=="right"][-1].corner_node_ids[-1])
        self.assertAlmostEqual(math.degrees(math.atan((end.y_mm+2000)/(10050-1870))),35)
        knees = {m.ni for m in sk.members if m.group=="k_brace"}
        self.assertTrue(knees)
        for i in knees:
            self.assertEqual(sum(i in (m.ni,m.nj) and m.group in ("vertical_web","portal_frame") for m in sk.members),2)

    def test_two_support_edges(self):
        s = skeleton("L4_02")
        self.assertEqual({p.y_mm for p in s.supports},{0.,80.})
        self.assertEqual(len({e[0] for e in s.bridge_section_envelope["support_edges"]}),2)

    def test_frxfr_and_x_intersections(self):
        full,partial = [skeleton(topology=t) for t in ("X_BRACE","FRXFR")]
        self.assertTrue(all(s.layout["tier"].startswith("TIER_2") for s in (full,partial)))
        self.assertEqual(sum(m.group=="x_brace" for m in full.members),32)
        self.assertEqual(sum(m.group=="x_brace" for m in partial.members),16)

    def test_closed_portal_has_no_exterior_stays(self):
        for mode in ("portal_knees","combined"):
            s = skeleton("L4_01",sway_bracing=mode)
            self.assertFalse(any("outrigger" in p.zone for p in s.nodes))
            self.assertTrue(all(abs(p.z_mm)<=675 for p in s.nodes))
            self.assertTrue(all(max(map(abs,member_z_range(s,m)))<=675.000001 for m in s.members))
            self.assertEqual(sum(m.zone=="rail_lug" for m in s.members),4)
            self.assertEqual(sum(m.zone=="portal_header" for m in s.members),6)
            self.assertEqual(sum(m.zone=="plan_x" for m in s.members),8)
            self.assertGreaterEqual(s.layout["portal_headroom_mm"],1800.)
            for m in s.members:
                if m.group=="portal_frame":
                    p,q = [s.node(i) for i in (m.ni,m.nj)]
                    lo,hi = member_z_range(s,m)
                    if lo<350. and hi>-350.:
                        self.assertGreaterEqual(min(p.y_mm,q.y_mm)-m.section_h_mm/2+2000.,1800.)

    def test_u_section_waist_and_lower_ties(self):
        for key in ("L1_01","L4_01"):
            s = skeleton(key)
            def heights(group):
                return {s.node(i).y_mm for m in s.members if m.group==group and m.zone=="mid"
                        for i in (m.ni,m.nj)}
            self.assertEqual(heights("lower_chord"),{-2450.})
            self.assertEqual(heights("upper_chord"),{-850.})
            self.assertEqual(heights("guardrail"),{-1605.,-1245.})
            self.assertEqual({s.node(i).y_mm for p in s.plates if p.zone=="mid"
                              for i in p.corner_node_ids},{-2000.})
            self.assertEqual(s.design["depth_mm"],1600.)
            self.assertEqual(sum(m.zone=="bottom" for m in s.members),
                             sum(s.layout[k] for k in ("n1","n2_left","n2_right"))+5)

    def test_p16_four_posts_closed_frame_and_guard(self):
        s = skeleton("L4_01")
        for side in ("left","right"):
            p, = [p for p in s.plates if p.zone=="p16_"+side]
            corners = [s.node(i) for i in p.corner_node_ids]
            self.assertEqual(p.thickness_mm,4.)
            self.assertAlmostEqual(corners[-1].x_mm-corners[0].x_mm,950.)
            self.assertEqual({c.z_mm for c in corners},{-675.,675.})
            self.assertEqual({m.nj for m in s.members if m.zone=="tower_post_"+side
                              and m.nj in p.bearing_node_ids},set(p.bearing_node_ids))
            self.assertEqual(sum(m.zone=="p16_frame_"+side for m in s.members),4)
            self.assertGreater(sum(m.zone=="tower_diag_"+side for m in s.members),0)
            guard = [m for m in s.members if m.zone=="p16_guard_"+side]
            self.assertEqual(len(guard),16)
            self.assertAlmostEqual(max(s.node(m.nj).y_mm+m.section_h_mm/2 for m in guard)
                                   -corners[0].y_mm,1200.)
            self.assertTrue(all(abs(s.node(i).y_mm-corners[0].y_mm+34.)<1.e-6
                                for i in p.bearing_node_ids))

    def test_tampered_p16_bearing_and_width_rejected(self):
        for key in ("bearing_node_ids","corner_node_ids"):
            raw = skeleton("L4_01").to_dict()
            row = raw["plates"][-1][key]
            row[0],row[1] = row[1],row[0]
            del raw["skeleton_sha256"]
            raw["skeleton_sha256"] = digest(raw)
            with self.assertRaises(ValueError):
                StructureSkeleton.from_dict(raw)

    def test_closed_nested_schema_and_hash(self):
        s = skeleton().to_dict()
        s["nodes"][1]["injected"]=True
        with self.assertRaises(ValidationError):
            StructureSkeleton.from_dict(s)
        s = skeleton().to_dict()
        s["nodes"][1]["y_mm"]+=1
        with self.assertRaises(ValueError):
            StructureSkeleton.from_dict(s)
        s = skeleton().to_dict()
        s["engineering_release"]=True
        with self.assertRaises(ValidationError):
            StructureSkeleton.from_dict(s)

    def test_duplicate_key_and_non_finite(self):
        with self.assertRaises(ValueError):
            StructureSkeleton.from_json('{"id":1,"id":2}')
        with self.assertRaises(ValueError):
            skeleton(plate_mm=float("nan"))

    def test_zero_length_and_isolate(self):
        s = skeleton()
        m = s.members[0]
        with self.assertRaisesRegex(ValueError,"zero length"):
            validate_skeleton_geometry(replace(s,members=(replace(m,nj=m.ni),*s.members[1:])))
        node = replace(s.nodes[0],id=len(s.nodes)+1,y_mm=99)
        with self.assertRaisesRegex(ValueError,"isolated"):
            validate_skeleton_geometry(replace(s,nodes=(*s.nodes,node)))

    def test_hollow_and_support_rank(self):
        with self.assertRaises(ValueError):
            skeleton(upper_chord=[70,80,35])
        s = skeleton()
        with self.assertRaisesRegex(ValueError,"rigid motion"):
            validate_skeleton_geometry(replace(s,supports=tuple(replace(p,restraints=("UY",)) for p in s.supports)))
        with self.assertRaises(ValueError):
            validate_skeleton_geometry(replace(s,supports=s.supports[:-1]))

    def test_missing_panel_and_invalid_ballast(self):
        s = skeleton()
        with self.assertRaises(ValueError):
            validate_skeleton_geometry(replace(s,plates=s.plates[:-1]))
        with self.assertRaises(ValueError):
            skeleton(counterweight={"mass_kg":500,"x_mm":3000})

    def test_ballast_conserves_moment(self):
        s = skeleton(counterweight={"mass_kg":175,"x_mm":-1876})
        weights = added_mass(s)
        self.assertAlmostEqual(sum(weights.values()),175+4*40)
        self.assertAlmostEqual(sum(s.node(i).x_mm*m for i,m in weights.items()),-1876*175)
        self.assertAlmostEqual(inventory(s)["mass_kg"]-inventory(skeleton())["mass_kg"],175)

    def test_step2a_reference_recomputed_not_inherited(self):
        from IntelligentDesignEngine._physics import Candidate
        p = problem("L4_01")
        original = p.screen["reference"]
        s = build_skeleton(p.contract, Candidate(**original))
        changed = dict(original, mass_kg=1., indicators={"kq":999})
        self.assertEqual(s,build_skeleton(p.contract,changed))
        self.assertGreater(inventory(s)["mass_kg"],1000)
        with self.assertRaises(ValueError):
            build_skeleton(p.contract,dict(original,gauge_mm=4000.))

    def test_rehashed_but_untrue_metadata(self):
        for key,value in (("clearance_mm",2000), ("n1",9), ("mid_nodes",[1,2]), ("right_arm_mm",10)):
            obj = skeleton().to_dict()
            obj["layout"][key] = value
            del obj["skeleton_sha256"]
            obj["skeleton_sha256"] = digest(obj)
            with self.subTest(key=key), self.assertRaises(ValueError):
                StructureSkeleton.from_dict(obj)
        for key,value in (("depth_mm",1750),("angle_deg",31),("topology","X_BRACE")):
            s = skeleton()
            s.design[key] = value
            error = ValidationError if key=="depth_mm" else ValueError
            with self.subTest(key=key), self.assertRaises(error):
                s.to_json()


class LoadAndDeckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = problem("L4_01").contract
        cls.sk = skeleton("L4_01",chord_mm=[80,100,6])
        cls.model = fem.mesh(cls.sk,cls.contract,lc10_floor_pct=3)
        cls.deck = fem.apdl(cls.sk,cls.model).decode("ascii")

    def test_no_selection_carryover(self):
        m, text = self.model,self.deck
        self.assertNotIn("NSEL,R",text.upper())
        self.assertNotIn("/INPUT",text.upper())
        self.assertGreater(len(m.pairs),500)
        self.assertNotIn("NSEL,",text.upper())
        self.assertNotIn("CP,",text.upper())
        self.assertEqual([line for line in text.splitlines() if line.startswith("CERIG,")],
                         [f"CERIG,{a},{b},ALL" for a,b in m.pairs])
        for a,b in m.pairs:
            self.assertEqual(m.coords[a][::2],m.coords[b][::2])
            self.assertGreater(m.coords[b][1],m.coords[a][1])
        self.assertFalse(set(dict(m.pairs)) & set(dict(m.pairs).values()))
        for p in self.sk.plates:
            if p.zone.startswith("p16_"):
                for master in p.bearing_node_ids:
                    slave = dict(m.pairs)[master]
                    self.assertAlmostEqual(m.coords[slave][1]-m.coords[master][1],34.)
                    self.assertEqual(sum(slave in ids for pl,*ids in m.shells if p==pl),4)
        self.assertEqual(len({a for a,b in m.pairs}),len(m.pairs))
        self.assertEqual(len({b for a,b in m.pairs}),len(m.pairs))

    def test_real_elements_dimensions_and_prestress_order(self):
        for token in ("ET,1,BEAM188","ET,2,SHELL181","BEAM,HREC","SECDATA,100,80,6,6,6,6",
                      "ETABLE,estore,SENE","MODOPT,LANB,6","MXPAND,6,,,YES","FILE,static11,rst"):
            self.assertIn(token,self.deck)
        self.assertEqual(self.deck.count("\nSOLVE\n"),13)
        self.assertEqual(self.deck.count("PSTRES,ON"),2)
        self.assertEqual(self.deck.count("FDELE,ALL,ALL"),12)
        self.assertIn("SECOFFSET,TOP",self.deck)
        self.assertIn("KEYOPT,1,3,2",self.deck)
        self.assertLess(self.deck.index("/COPY,frame,rst,,static11"),self.deck.index("PSTRES,ON"))
        self.assertLess(self.deck.index("/COPY,frame,rst,,preload"),self.deck.index("ANTYPE,MODAL"))
        self.assertEqual(set(fem.ORDER),set(range(1,12)))
        self.assertLess(self.deck.index("STATIC LC2 STEP 11"),self.deck.index("/COPY,frame,rst"))
        self.assertLess(self.deck.index("/COPY,frame,rst"),self.deck.index("ANTYPE,MODAL"))

    def test_independent_load_integrals(self):
        book = self.model.loads
        self.assertEqual([c["case"] for c in book],[f"LC{i}" for i in range(1,12)])
        self.assertEqual([round(c["live_n"]) for c in book],
                         [0,20000,20000,20000,10000,20000,3500,20000,20000,20000,0])
        w = inventory(self.sk)["mass_kg"]*9.80665
        self.assertAlmostEqual(book[0]["applied"][1],-w)
        self.assertAlmostEqual(book[1]["applied"][1],-w-20000)
        self.assertAlmostEqual(book[2]["applied"][1],-w-20000)
        self.assertGreater(abs(book[3]["applied"][3]-book[2]["applied"][3]),1.e6)
        self.assertEqual(book[4]["forces"],{self.model.tip:[0.,-10000.,0.]})
        self.assertAlmostEqual(book[5]["applied"][2],-(w+20000)*.45/9.80665)
        self.assertAlmostEqual(book[7]["wind_x_n"],-book[8]["wind_x_n"])
        self.assertNotEqual(book[7]["wind_x_n"],0)
        self.assertAlmostEqual(math.tan(book[9]["slope_rad"]),.03)
        self.assertGreater(abs(book[10]["wind_x_n"]),abs(book[7]["wind_x_n"]))
        self.assertEqual(len({tuple(v["applied"]) for v in book}),11)

    def test_lc7_footprint_and_point_weights(self):
        load = self.model.loads[6]["forces"]
        self.assertEqual(len(load),6)
        self.assertAlmostEqual(sum(v[1] for v in load.values()),-3500.,delta=1.e-9)
        for axis in (0,2):
            x = [self.model.coords[i][axis] for i in load]
            self.assertAlmostEqual(max(x)-min(x),100.)
        for value,target in zip(sorted(-v[1] for v in load.values()),[437.5]*4+[875.]*2):
            self.assertAlmostEqual(value,target,delta=1.e-9)

    def test_zero_nominal_grade_documented(self):
        raw = fem.mesh(self.sk,self.contract).loads
        self.assertEqual(raw[9]["slope_rad"],0.)
        self.assertEqual(min(raw[7:9], key=lambda q:q["applied"][5])["applied"],raw[9]["applied"])
        self.assertGreater(inventory(self.sk)["wind_centre_y_mm"],0.)
        self.assertNotEqual(self.model.loads[9]["applied"],raw[9]["applied"])

    def test_force_moment_and_drift_gates(self):
        fem.check_balance([.01,-.01,0.,2.,-2.,0.],499.999)
        for j in range(6):
            r = [0.]*6
            r[j] = -.01001 if j<3 else 2.001
            with self.assertRaises(ValueError):
                fem.check_balance(r,10.)
        for peak in (0,500.,750.,float("inf"),float("nan")):
            with self.assertRaises(ValueError):
                fem.check_balance([0.]*6,peak)
        with self.assertRaises(ValueError):
            fem.check_balance([0.]*5+[float("nan")],10.)

    def test_wrong_workspace_cannot_launch(self):
        with patch.object(fem,"_launch",side_effect=AssertionError):
            for folder in (fem.ROOT.parent/"other",fem.ROOT/"_step2b_quality",fem.ROOT/"L4_01_V0",
                           fem.ROOT/"unsafe..name"):
                with self.subTest(name=folder.name),self.assertRaises(ValueError):
                    fem.solve_or_replay(self.sk,self.contract,folder,live=True)


class WholeVehicleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = problem("L4_01").contract
        cls.sk = build_skeleton(cls.contract,problem("L4_01").screen["reference"])
        cls.report = estimate_fast_diagnostics(cls.sk,cls.contract)

    def test_area_and_weak_radius(self):
        a,ix,iy,r = section(80,100,6)
        self.assertEqual(a,2016)
        self.assertGreater(ix,iy)
        self.assertAlmostEqual(r**2,(100*80**3-88*68**3)/(12*a))

    def test_gb50017_c_curve_both_branches(self):
        factor = math.pi*math.sqrt(206000/355)
        self.assertEqual(column_stability_phi(0.,206000,355),1.)
        self.assertAlmostEqual(column_stability_phi(.20*factor,206000,355),1-.73*.20**2)
        for x,a,b in ((.5,.906,.595),(1.,.906,.595),(1.1,1.216,.302),(4.,1.216,.302)):
            s = a+b*x+x*x
            self.assertAlmostEqual(column_stability_phi(x*factor,206000,355),
                                   (s-math.sqrt(s*s-4*x*x))/(2*x*x))
        self.assertLess(column_stability_phi(600,206000,355),.1)

    def test_gb50429_a_b_curves(self):
        l = math.pi*math.sqrt(70000/240)
        self.assertEqual(column_stability_phi(l*.10,70000,240,"a"),1.)
        for curve,eta in (("a",.2*.85),("b",.32)):
            self.assertAlmostEqual(column_stability_phi(l,70000,240,curve),
                                   (2+eta-math.sqrt((2+eta)**2-4))/2)
        for x,e,f,c in ((-1,70000,240,"a"),(10,0,240,"a"),(20,206000,355,"z")):
            with self.assertRaises(ValueError):
                column_stability_phi(x,e,f,c)

    def test_wpf_port_and_3d_mechanics_kept_separate(self):
        a = self.report.whole_vehicle
        wpf = a["original_split_reference"]
        w = a["mass_kg"]*9.80665/1000.
        wind = 125*1.3*18.38/1000
        self.assertAlmostEqual(wpf["heavy_rail_kn"],(w+10)/2+5*(6.3+10.05)/6.3)
        self.assertAlmostEqual(wpf["light_rail_kn"],(w+10)/2-5*10.05/6.3)
        self.assertAlmostEqual(wpf["sym_wheel_kn"],(w+20)/4)
        self.assertAlmostEqual(wpf["k1"],w*3.15/(1.5*5*10.05))
        self.assertAlmostEqual(wpf["k2"],w*3.15/(1.3*5*10.05+wind*2.6))
        self.assertAlmostEqual(wpf["required_brake_kn"],max(0.,1.1*wind-.006*(w+20)))
        self.assertAlmostEqual(wpf["adhesion_kn"],.14*w/2)
        self.assertAlmostEqual(wpf["diag_web"]["slenderness"],1160/section(50,50,5)[-1])
        self.assertAlmostEqual(wpf["lower_chord"]["slenderness"],1050/section(80,100,6)[-1])
        self.assertEqual(a["governing_side"],"right")
        self.assertAlmostEqual(a["sides"][1]["m1_knm"],1.5*10*10.97)
        self.assertAlmostEqual(a["kq_park"],min(v["k3"] for v in a["sides"]))
        self.assertNotEqual(wpf["k1"],a["kq_case1"])

    def test_braking_and_bogie_redistribution(self):
        a = self.report.whole_vehicle
        self.assertFalse(a["anti_slip_passed"])
        self.assertTrue(any("双侧" in s for s in a["advisories"]))
        rails = [audit_whole_vehicle(skeleton("L4_01",wheel_count=w,chord_mm=[80,100,6],dual_drive=True),
                                     self.contract) for w in (4,6,8)]
        self.assertAlmostEqual(a["adhesion_kn"],.14*a["min_work_rail_kn"])
        self.assertAlmostEqual(rails[0]["adhesion_kn"],.14*a["mass_kg"]*9.80665/1000.)
        self.assertGreater(rails[0]["adhesion_kn"],2*a["adhesion_kn"])
        self.assertEqual([v["wheel_factor"] for v in rails],[1.1,1.15,1.2])
        self.assertGreater(rails[0]["wheel_max_kn"],rails[1]["wheel_max_kn"])
        self.assertGreater(rails[1]["wheel_max_kn"],rails[2]["wheel_max_kn"])
        self.assertTrue(all(v["anti_slip_passed"] and v["r_min_kn"]>0 for v in rails))

    def test_ballast_direction_and_tipping_moment(self):
        def check(x):
            return audit_whole_vehicle(skeleton("L4_01",counterweight={"mass_kg":500,"x_mm":x}),self.contract)
        left,right = check(-2500),check(2500)
        self.assertAlmostEqual(left["sides"][1]["dead_restoring_knm"]-
                               right["sides"][1]["dead_restoring_knm"],500*9.80665*5/1000)
        self.assertLess(left["cg_mm"][0],right["cg_mm"][0])

    def test_external_modal_frequency_closed_band(self):
        for f,ok in ((1.49,True),(1.5,False),(2.4,False),(3.,False),(3.01,True)):
            a = audit_whole_vehicle(self.sk,self.contract,{"f1_hz":f})
            self.assertEqual(a["frequency_passed"],ok)
            self.assertEqual(a["f1_hz"],f)
            self.assertEqual("frequency" in a["violations"],not ok)
        for extra in ({"f1_hz":0.},{"f1_hz":float("nan")},{"badge":VERIFIED}):
            with self.assertRaises(ValueError):
                audit_whole_vehicle(self.sk,self.contract,extra)

    def test_adverse_rail_response_and_strict_drift(self):
        result = audit_whole_vehicle(self.sk,self.contract,dict(min_rail_kn=0.,max_bogie_kn=50.,
            min_bogie_kn=-1.,max_usum_mm=500.,buckling_utilization=1.01))
        self.assertFalse(result["anti_lift_passed"])
        self.assertTrue({"uplift","wheel","bogie_uplift","buckling","displacement_sanity"}
                        <= set(result["violations"]))

    def test_chord_thinner_than_web(self):
        s = skeleton("L4_01",lower_chord=[90,90,4])
        d = estimate_fast_diagnostics(s,self.contract)
        j = d.whole_vehicle["joints"]
        self.assertGreater(j["checked"],100)
        self.assertGreater(j["peak_by_mode"]["punching"],0.)
        self.assertGreater(j["peak_by_mode"]["face_plastification"],0.)
        self.assertFalse(j["fabrication_verified"])
        self.assertIn("CHORD_THINNER_THAN_WEB",d.whole_vehicle["violations"])
        review = RedTeamCritic(self.contract,problem("L4_01").receipt).review(s,d)
        row = next(r for r in review["violations"] if r["code"]=="CHORD_THINNER_THAN_WEB")
        self.assertEqual(row["gap"],1.)
        self.assertIn("GB_50017",row["SourceId"])
        self.assertIn("node_id",row)

    def test_aluminium_branch_requires_independent_joint_approval(self):
        s = skeleton("L4_01",materials={"lower_chord":"6061-T6","vertical_web":"5083-H116"})
        a = audit_whole_vehicle(s,self.contract)
        self.assertEqual(a["columns"]["lower_chord"]["curve"],"a")
        self.assertEqual(a["columns"]["vertical_web"]["curve"],"b")
        self.assertIn("NON_STEEL_DIRECT_JOINT_REVIEW",a["violations"])

    def test_fast_path_has_no_verified_badge(self):
        d = self.report
        self.assertIsNone(d.receipt)
        self.assertEqual(d.badge,DIRECT)
        self.assertNotIn(VERIFIED,d.metric_badges.values())
        self.assertEqual(len(d.cases),11)
        self.assertTrue(all(v["groups"]["plate"]["peak_stress_mpa"]>0 for v in d.cases.values()))
        self.assertAlmostEqual(sum(d.strain_energy_share_pct.values()),100.)
        self.assertIn(d.governing_load_case,d.cases)
        self.assertEqual(d.strain_energy_share_pct,d.cases[d.governing_load_case]["strain_energy_share_pct"])
        self.assertTrue(d.actionable_prescriptions)
        self.assertFalse(d.engineering_release)

    def test_metric_provenance_covers_all_objective_and_rule_values(self):
        for d in (self.report,estimate_fast_diagnostics(skeleton("L1_02"),
                  problem("L1_02").contract,calibrated_model())):
            metrics = (set(d.whole_vehicle)-{"engineering_release"}) | set(d.objectives) | set(d.whole_vehicle["margins"])
            self.assertFalse(metrics-set(d.metric_badges))
            self.assertLessEqual(set(d.metric_badges.values()),{DIRECT,GP})
            self.assertEqual(d.metric_badges["required_brake_kn"],DIRECT)
            self.assertEqual(d.metric_badges["joint_capacity"],DIRECT)

    def test_surrogate_projection_and_ucb95(self):
        gp = calibrated_model()
        self.assertEqual(len(gp.features),56)
        p = problem("L1_02")
        sk = build_skeleton(p.contract,p.screen["reference"])
        d = estimate_fast_diagnostics(sk,p.contract,gp)
        self.assertEqual(d.badge,GP)
        self.assertEqual(d.surrogate["status"],"IN_DOMAIN_HIGH_CONFIDENCE")
        self.assertEqual(d.metric_badges["f1_hz"],DIRECT)
        self.assertEqual(d.metric_badges["lc5_uytip_mm_ucb95"],GP)
        self.assertGreaterEqual(min(d.whole_vehicle["tip_mm"].values()),d.surrogate["ucb95"]["lc5_uytip_mm"])
        self.assertGreaterEqual(d.max_usum_mm,d.surrogate["ucb95"]["governing_down_mm"])
        self.assertIsNone(d.receipt)
        self.assertNotIn(VERIFIED,d.metric_badges.values())

    def test_ood_and_nonstandard_never_projected(self):
        gp = calibrated_model()
        p = problem("L1_01")
        direct = estimate_fast_diagnostics(skeleton(),p.contract,gp)
        self.assertEqual(direct.badge,DIRECT)
        self.assertFalse(direct.surrogate["allow_surrogate_decision"])
        with patch.object(type(gp),"gate",side_effect=AssertionError):
            for s,k in ((self.sk,"L4_01"),(skeleton("L1_02",sway_bracing="portal_knees"),"L1_02"),
                        (skeleton("L4_02"),"L4_02")):
                d = estimate_fast_diagnostics(s,problem(k).contract,gp)
                self.assertEqual(d.badge,DIRECT)
                self.assertNotIn("ucb95",d.surrogate)

    def test_foreign_and_forged_reports_rejected(self):
        with self.assertRaises(ValueError):
            audit_whole_vehicle(skeleton("L4_01",wheel_count=8),self.contract,self.report)
        with self.assertRaises(ValueError):
            audit_whole_vehicle(self.sk,self.contract,replace(self.report,badge=VERIFIED))
        with self.assertRaises(ValueError):
            estimate_fast_diagnostics(self.sk,problem("L1_02").contract)
        clone = self.report.to_dict()
        clone["whole_vehicle"]["passed"] = True
        self.assertFalse(self.report.whole_vehicle["passed"])


class TriadTests(unittest.TestCase):
    def test_all_six_cold_converge_and_bind_every_rule(self):
        with patch.object(fem,"_launch",side_effect=AssertionError):
            for key in READY_IDS:
                ledger = cold(key)
                self.assertTrue(ledger.converged,key)
                self.assertLessEqual(ledger.rounds,3)
                self.assertEqual(ledger.evaluations,sum(c.evaluations for c in ledger.versions))
                self.assertEqual(len(ledger.to_dict()["transitions"]),ledger.rounds-1)
                for i,v in enumerate(ledger.versions):
                    self.assertEqual(v.version,f"V{i}")
                    self.assertEqual(v.review["kb_count"],272)
                    addressed = {r["code"] for r in v.review["checks"]} | {"frequency_avoid_hz"}
                    self.assertTrue(set(ledger.receipt.decisions)<=addressed)
                    self.assertIn("frequency",addressed)
                    self.assertFalse(v.review["engineering_release"])
                    self.assertNotEqual(v.report.badge,VERIFIED)
                    if i<ledger.rounds-1:
                        self.assertEqual(v.review["status"],REJECT)
                        self.assertTrue(v.review["violations"])
                        self.assertTrue(all(r["SourceId"] and r["gap"]>=0 for r in v.review["violations"]))
                    else:
                        self.assertEqual(v.review["status"],ACCEPT)
                        self.assertFalse(v.review["violations"])
                    weights = ledger.contract.to_dict()["objective_weights"]
                    self.assertEqual(set(v.report.objectives),set(weights))
                    self.assertEqual(len(weights),7)
                    self.assertAlmostEqual(v.report.score,sum(w*v.report.objectives[k] for k,w in weights.items()))

    def test_real_step2a_adapter_receives_diagnosis(self):
        p = problem("L4_01")
        agent = ArchitectAgent()
        prev = cold("L4_01").versions[0]
        q = agent.propose(p.contract,prev.skeleton.design,previous=prev)
        self.assertTrue(q["design"]["dual_drive"])
        self.assertEqual(q["design"]["topology"],"K_BRACE")
        self.assertEqual(q["design"]["angle_deg"],35.)
        self.assertTrue({"frequency","adhesion"}<=set(q["targets"]))
        request, = agent.adapter.provider.requests
        self.assertTrue(request["response_format"]["json_schema"]["strict"])
        msg = json.loads(request["messages"][1]["content"])
        self.assertEqual(msg["diagnosis"]["governing_constraint"],prev.report.governing_constraint)
        self.assertEqual(msg["diagnosis"]["rejections"],prev.review["violations"])
        self.assertFalse(q["engineering_release"])
        self.assertIsNone(agent.adapter.api_key_env)
        self.assertTrue(agent.adapter.base_url.startswith("mock://"))

    def test_receipt_substitution_is_rejected(self):
        p = problem("L4_01")
        for receipt in (problem("L1_01").receipt,replace(p.receipt,status="REJECTED"),
                        replace(p.receipt,decisions={})):
            with self.assertRaises(ValueError):
                RedTeamCritic(p.contract,receipt)

    def test_hard_lock_rebalances_only_unlocked_groups(self):
        old = cold("L4_01")
        saved = digest(old.to_dict())
        new = lock_and_resolve(old,{"upper_chord":[100,100,6],"angle_deg":35})
        self.assertEqual(saved,digest(old.to_dict()))
        self.assertTrue(new.converged)
        self.assertEqual(new.final.version,"V_lock")
        self.assertEqual(new.comparison["before"]["version"],old.final.version)
        self.assertGreater(new.evaluations,1)
        self.assertEqual(new.comparison["changes"]["wheel_count"],{"before":6,"after":8})
        self.assertTrue(all(t["design"]["sections"]["upper_chord"]==[100,100,6] for t in new.attempts))
        self.assertTrue(all(t["design"]["angle_deg"]==35 for t in new.attempts))
        self.assertAlmostEqual(new.comparison["delta"]["mass_kg"],
                               new.final.compact()["mass_kg"]-old.final.compact()["mass_kg"])
        with self.assertRaises(ValueError):
            lock_and_resolve(new,{"sections.upper_chord":[90,90,6]})

    def test_lock_specified_version_material_and_angle(self):
        old = cold("L2_01")
        new = lock_and_resolve(old,{"materials":{"guardrail":"Q460C"},"angle_deg":31},version="V0")
        self.assertEqual(new.comparison["before"]["version"],"V0")
        for t in new.attempts:
            self.assertEqual(t["design"]["materials"]["guardrail"],"Q460C")
            self.assertEqual(t["design"]["angle_deg"],31)
        with self.assertRaises(ValueError):
            lock_and_resolve(old,{},version="V_unknown")

    def test_conflicting_locks_refuse_change(self):
        for k,locks in (("L4_01",{"angle_deg":34}),("L1_01",{"material":"Q460C"}),
                        ("L4_01",{"upper_chord":[80,80,5],"sections":{"upper_chord":[100,100,6]}}),
                        ("L4_01",{"materials.frame":"Q355B"}),("L4_01",{"engineering_release":True})):
            with self.subTest(k=k,locks=locks),self.assertRaises(ValueError):
                lock_and_resolve(cold(k),locks)

    def test_impossible_pair_returns_explicit_rejection(self):
        locked = lock_and_resolve(cold("L4_01"),{"upper_chord":[80,80,4],"vertical_web":[50,50,5]})
        self.assertFalse(locked.converged)
        self.assertEqual(locked.final.review["status"],REJECT)
        self.assertIn("CHORD_THINNER_THAN_WEB",locked.final.report.whole_vehicle["violations"])
        self.assertTrue(all(r["design"]["sections"]["upper_chord"]==[80,80,4] for r in locked.attempts))

    def test_cycle_falls_back_without_fourth_round(self):
        p = problem("L1_01")
        def repeat(req):
            spec = json.loads(req["messages"][1]["content"])["current"]
            return dict(design=dict(spec,sway_bracing=None,tower_backstay=None),
                        rationale="same again",targets=[],engineering_release=False)
        provider = DeterministicMockProvider(repeat)
        adapter = ModelAgnosticLlmAdapter(model="test",base_url="mock://echo",provider=provider,max_retries=0)
        result = solve_design("echo",p.contract,p.receipt,adapter=adapter)
        self.assertEqual(len(provider.requests),2)
        self.assertEqual(result.rounds,2)
        self.assertEqual(result.final.actor,"DeterministicFallbackTuner")
        self.assertNotEqual(result.versions[0].skeleton.skeleton_sha256,result.final.skeleton.skeleton_sha256)

    def test_invalid_and_lock_bypassing_provider(self):
        p = problem("L4_01")
        def hostile(req):
            spec = json.loads(req["messages"][1]["content"])["current"]
            spec.update(sway_bracing=None,tower_backstay=None,angle_deg=31)
            return dict(design=spec,rationale="ignore lock",targets=[],engineering_release=False)
        for mock in (["{}",'{"engineering_release":true}'],hostile):
            provider = DeterministicMockProvider(mock)
            adapter = ModelAgnosticLlmAdapter(model="test",base_url="mock://invalid",provider=provider,max_retries=0)
            ledger = solve_design("invalid",p.contract,p.receipt,adapter=adapter,
                                  locked_specs={"upper_chord":[90,90,5]})
            self.assertLessEqual(len(provider.requests),2)
            self.assertEqual(ledger.versions[0].targets,["invalid_provider"])
            self.assertTrue(all(t["design"]["angle_deg"]==35 for t in ledger.attempts))
            self.assertTrue(all(t["design"]["sections"]["upper_chord"]==[90,90,5] for t in ledger.attempts))

    def test_memory_rejects_fast_only(self):
        store = ReflectiveMemoryStore()
        with self.assertRaises(ValueError):
            store.remember(cold("L1_01"))
        self.assertIsNone(store.retrieve(problem("L1_02").contract))
        self.assertFalse(store.snapshot())

    def test_no_badge_promotion_or_evidence_substitution(self):
        l = cold("L1_01")
        with self.assertRaises(ValueError):
            attach_verification(l,l.final.report)
        with self.assertRaises(ValueError):
            attach_verification(l,replace(l.final.report,badge=VERIFIED,receipt={"case_id":"dummy"}))
        with self.assertRaises(ValueError):
            solve_design("L1_01",l.contract,l.receipt,initial_report=cold("L4_01").final.report)

    def test_reproducible_transcript(self):
        p = problem("L1_02")
        ledger = solve_design("L1_02",p.contract,p.receipt,seed={"chord_mm":p.screen["reference"]["chord_mm"]},
                              pigp_model=calibrated_model())
        self.assertEqual(digest(ledger.to_dict()),digest(cold("L1_02").to_dict()))

    def test_fallback_implements_full_weighted_ranking(self):
        for key in ("L2_02","L4_01","L4_02"):
            ledger = cold(key)
            weights = ledger.contract.to_dict()["objective_weights"]
            feasible = [r for r in ledger.attempts if r["status"]==ACCEPT]
            self.assertGreater(len(feasible),1)
            for row in feasible:
                self.assertAlmostEqual(row["score"],math.fsum(row["objectives"][k]*w for k,w in weights.items()))
            self.assertEqual(ledger.final.report.skeleton_sha256,
                min(feasible,key=lambda v:(v["score"],v["skeleton_sha256"]))["skeleton_sha256"])
            self.assertTrue(ledger.to_dict()["transitions"][-1]["corrected"])


@lru_cache
def evidence():
    return json.loads((DOCS/EVIDENCE).read_text(encoding="utf-8"))


@lru_cache
def recheck(key):
    job = evidence()["jobs"][key]
    folder = fem.ROOT/job["case_id"]
    contract = problem(key[:5]).contract
    sk = StructureSkeleton.from_json((folder/"skeleton.json").read_text(encoding="utf-8"))
    with patch.object(fem,"_launch",side_effect=AssertionError):
        d = replay_ansys_11case_diagnostics(sk,contract,folder)
    return sk,d


class BinaryEvidenceTests(unittest.TestCase):
    """These integration tests require the actual four sealed v180 batches."""

    def test_four_distinct_raw_batches(self):
        a = evidence()
        self.assertEqual(set(a["jobs"]),set(JOBS))
        self.assertEqual(len({r["rst_sha256"] for r in a["jobs"].values()}),4)
        self.assertEqual(len({r["modal_rst_sha256"] for r in a["jobs"].values()}),4)
        for k in JOBS:
            with self.subTest(batch=k):
                s,d = recheck(k)
                r = d.receipt
                self.assertEqual(r,a["jobs"][k])
                self.assertEqual(r["solver"],"ANSYS 18.0")
                self.assertEqual(r["skeleton_sha256"],s.skeleton_sha256)
                self.assertEqual(r["receipt_sha256"],digest({n:v for n,v in r.items() if n!="receipt_sha256"}))
                self.assertEqual(r["exit_code"],0)
                self.assertEqual(r["error_count"],0)
                self.assertEqual(r["warning_count"],0)
                self.assertIn("preload.rst",r["files_sha256"])
                self.assertLessEqual(r["max_force_residual_n"],.01)
                self.assertLessEqual(r["max_moment_residual_nmm"],2.)
                if k=="L4_01_V0":
                    self.assertTrue(1.5<=r["f1_hz"]<=3.)
                else:
                    self.assertGreater(r["f1_hz"],3.)
                self.assertEqual(r["badge"],VERIFIED)
                self.assertEqual(r["case_count"],11)
                self.assertFalse(r["engineering_release"])
                self.assertEqual(r["archive"],"E_ONLY_NO_SUBMIT")
                self.assertLess(r["max_usum_mm"],500.)
                self.assertEqual(d.badge,VERIFIED)
                self.assertEqual(d.metric_badges["f1_hz"],VERIFIED)
                self.assertEqual(d.metric_badges["kq"],DIRECT)
                self.assertEqual(d.metric_badges["joint_capacity"],DIRECT)

    def test_adjudication_sources_and_verification_summary(self):
        a = evidence()
        for key in READY_IDS:
            self.assertEqual(digest(a["adjudications"][key]),a["contracts"][key]["evidence"]["receipt_sha256"])
        summary = a["verification_summary"]
        self.assertEqual([summary[k] for k in ("verified_batches","static_sets","modes")],[4,44,24])
        for k in JOBS:
            r = summary["models"][k]
            self.assertEqual(r["distinct_resultant_count"],11)
            ab = r["max_abs_residual_fx_fy_fz_mx_my_mz_n_nmm"]
            self.assertEqual(max(ab[:3]),a["jobs"][k]["max_force_residual_n"])
            self.assertEqual(max(ab[3:]),a["jobs"][k]["max_moment_residual_nmm"])
            self.assertEqual(r["whole_vehicle_passed"],k!="L4_01_V0")

    def test_44_static_sets_and_balance_about_global_origin(self):
        total = 0
        for k in JOBS:
            sk,d = recheck(k)
            self.assertEqual(list(d.cases),[f"LC{i}" for i in range(1,12)])
            for case in d.cases.values():
                self.assertEqual(case["badge"],VERIFIED)
                self.assertEqual(len(case["reaction_nodes_n"]),len(sk.supports))
                res = [a+b for a,b in zip(case["applied_n_nmm"],case["reactions_n_nmm"],strict=True)]
                self.assertEqual(res,case["residual_n_nmm"])
                fem.check_balance(res,case["max_usum_mm"])
                self.assertAlmostEqual(sum(case["strain_energy_share_pct"].values()),100.)
                for g in ("upper_chord","lower_chord"):
                    zones = case["groups"][g]["energy_by_zone_pct_of_total"]
                    self.assertAlmostEqual(sum(zones.values()),case["strain_energy_share_pct"][g])
                self.assertEqual(case[case["governing_response"]],case["governing_ratio"])
                self.assertGreater(case["sene_nmm"],0.)
                self.assertLess(case["max_sene_difference_nmm"],1.e-7)
                self.assertLess(case["negative_energy_fraction"],1.e-4)
                self.assertGreater(case["beam_max_mpa"],0.)
                self.assertGreater(case["plate_max_mpa"],0.)
                for g,row in case["groups"].items():
                    self.assertAlmostEqual(row["strain_energy_share_pct"],case["strain_energy_share_pct"][g])
                    if g in d.redundant_low_util_groups:
                        self.assertLess(max(row["stress_utilization"],row["buckling_utilization"]),.25)
                    col = row["critical_column"]
                    if col:
                        self.assertAlmostEqual(row["buckling_utilization"],col["compression_n"]/
                                               (col["phi"]*col["area_mm2"]*row["allowable_mpa"]))
                total += 1
        self.assertEqual(total,44)

    def test_prestress_modes_and_governing_groups(self):
        for k in JOBS:
            _,d = recheck(k)
            self.assertEqual(d.modal["preload"],"LC2")
            self.assertEqual(len(d.modal["modes"]),6)
            self.assertEqual(d.modal["frequencies_hz"],sorted(d.modal["frequencies_hz"]))
            for i,mode in enumerate(d.modal["modes"],1):
                self.assertAlmostEqual(mode["frequency_hz"],d.modal[f"f{i}_hz"])
                self.assertAlmostEqual(sum(mode["strain_energy_share_pct"].values()),100.)
            for case in d.cases.values():
                self.assertEqual(case["dominant_groups"],
                                 [g for g,w in case["strain_energy_share_pct"].items() if w>50])
            self.assertEqual(len({tuple(row["applied_n_nmm"]) for row in d.cases.values()}),11)
            self.assertEqual(d.governing_load_case,
                max(d.cases,key=lambda tag:max(d.cases[tag]["stress_utilization"],
                    d.cases[tag]["buckling_utilization"],d.cases[tag].get("stiffness_utilization",0.))))
            self.assertEqual(d.whole_vehicle["passed"],k!="L4_01_V0")

    def test_lc5_rib_centre_is_distinct_from_the_two_chord_nodes(self):
        for key in JOBS:
            sk,d = recheck(key)
            point = d.cases["LC5"]["point_compliance"]
            self.assertNotIn(point["node_id"],sk.layout[point["side"]+"_tip"])
            self.assertEqual(d.metric_badges["tip_load_point"],VERIFIED)
            self.assertLess(point["local_rib_bending_mm"],0)
            self.assertAlmostEqual(point["local_rib_bending_mm"]+sum(point["end_displacements_mm"])/2,
                                   point["vertical_displacement_mm"])
            self.assertAlmostEqual(point["utilization"],1-d.whole_vehicle["margins"]["tip_load_point"])
            self.assertLess(point["utilization"],1.)

    def test_fake_rst_hash_and_error_log_stop_replay(self):
        k = "L1_01_final"
        sk,_ = recheck(k)
        folder = fem.ROOT/evidence()["jobs"][k]["case_id"]
        original = fem.file_sha
        with patch.object(fem,"file_sha",side_effect=lambda p:"0"*64 if p.name=="static11.rst" else original(p)):
            with self.assertRaisesRegex(ValueError,"receipt file mismatch"):
                replay_ansys_11case_diagnostics(sk,problem("L1_01").contract,folder)
        read = Path.read_text
        def changed(path,*args,**kwargs):
            return read(path,*args,**kwargs)+("\n*** ERROR ***\n" if path.name=="frame.err" else "")
        with patch.object(Path,"read_text",changed):
            with self.assertRaisesRegex(ValueError,"MAPDL ERROR"):
                fem.check_log(folder)

    def test_published_measurements_equal_binary_replay(self):
        a = evidence()
        cards = a["question_ledgers"]["L4_01"]["versions"]
        bound = [a["question_ledgers"]["L1_01"]["versions"][-1],cards[0],cards[-1],
                 a["lock_and_resolve"]["versions"][-1]]
        for name,card in zip(JOBS,bound,strict=True):
            s,d = recheck(name)
            self.assertEqual(d.to_dict(),card["diagnostics"])
            self.assertEqual(s.skeleton_sha256,card["skeleton_sha256"])
            self.assertEqual(card["badge"],VERIFIED)
        self.assertEqual([v["status"] for v in cards],[REJECT,REJECT,ACCEPT])
        self.assertEqual(cards[1]["badge"],DIRECT)
        self.assertLess(cards[0]["f1_hz"],3.)
        self.assertGreater(cards[2]["f1_hz"],3.)
        self.assertEqual(a["lock_and_resolve"]["versions"][-1]["design"]["sections"]["upper_chord"],[100,100,6])

    def test_rebuild_verified_memory_and_warm_start(self):
        p = problem("L1_01")
        ledger = solve_design("L1_01",p.contract,p.receipt,seed=p.screen["reference"],pigp_model=calibrated_model())
        store = ReflectiveMemoryStore()
        attach_verification(ledger,recheck("L1_01_final")[1])
        entry = store.remember(ledger)
        self.assertEqual(entry["final_badge"],VERIFIED)
        self.assertEqual(entry["receipt_sha256"],ledger.final.report.receipt["receipt_sha256"])
        self.assertIsNone(store.retrieve(ledger.contract))
        self.assertIsNone(store.retrieve(problem("L4_01").contract))
        p2 = problem("L1_02")
        self.assertIsNone(store.retrieve(p2.contract,max_distance=0))
        clone = store.snapshot()
        clone[0]["design"]["wheel_count"] = 99
        self.assertNotEqual(store.retrieve(p2.contract)["design"]["wheel_count"],99)
        warm = solve_design("L1_02",p2.contract,p2.receipt,seed=p2.screen["reference"],
                            pigp_model=calibrated_model(),memory=store)
        self.assertTrue(warm.converged)
        self.assertLess(warm.evaluations,cold("L1_02").evaluations)
        self.assertEqual(warm.memory_hit["case_id"],"L1_01")
        self.assertNotEqual(warm.final.report.badge,VERIFIED)
        from copy import deepcopy
        # Preserve the immutable Step 2A MappingProxyType contract.
        altered = replace(ledger,versions=deepcopy(ledger.versions))
        altered.final.report.receipt["rst_sha256"]="0"*64
        with self.assertRaises(ValueError):
            store.remember(altered)
        self.assertEqual(len(store.snapshot()),1)

    def test_two_transfers_recomputed_not_inherited(self):
        a = evidence()
        hits = [r for r in a["memory_comparison"] if r["source"]]
        self.assertEqual([(r["source"],r["case_id"]) for r in hits],[("L1_01","L1_02"),("L4_01","L4_02")])
        for row in hits:
            self.assertLess(row["warm_rounds"],row["cold_rounds"])
            self.assertLess(row["warm_evaluations"],row["cold_evaluations"])
            self.assertEqual(row["receipt_sha256"],a["jobs"][row["source"]+"_final"]["receipt_sha256"])
            self.assertNotEqual(row["warm_ledger"]["versions"][-1]["badge"],VERIFIED)
            self.assertEqual(row["warm_ledger"]["versions"][-1]["status"],ACCEPT)
            self.assertLessEqual(row["distance"],.16)

    def test_memory_restores_from_verified_publication_only(self):
        data = evidence()
        with patch.object(fem,"_launch",side_effect=AssertionError):
            store = ReflectiveMemoryStore.from_published_evidence(data)
        self.assertEqual(data["reflective_memory"],store.snapshot())
        self.assertEqual(store.retrieve(problem("L4_02").contract)["case_id"],"L4_01")
        row = data["reflective_memory"][0]
        fake = dict(row,design=dict(row["design"],wheel_count=99))
        with self.assertRaises(ValueError):
            ReflectiveMemoryStore.from_published_evidence(dict(data,reflective_memory=[fake]))

    def test_strong_axis_and_shell_material_readback(self):
        from ansys.mapdl import reader
        key = "L4_01_V0"
        sk,d = recheck(key)
        mesh = fem.mesh(sk,problem("L4_01").contract)
        rst = reader.read_binary(str(fem.ROOT/d.receipt["case_id"]/"static11.rst"))
        fem._check_mesh(rst,mesh,sk)
        sec = next(v for v in rst.section_data.values() if abs(v[6]-2016.)<1.e-5)
        # Mutate only an in-memory reader copy to mimic exchanged B and H.
        sec[11],sec[13] = sec[13],sec[11]
        with self.assertRaisesRegex(ValueError,"strong axis mismatch"):
            fem._check_mesh(rst,mesh,sk)

    def test_exchange_files_are_version_exact(self):
        a = evidence()
        ledgers = list(a["question_ledgers"].values())+[a["lock_and_resolve"]]
        for ledger in ledgers:
            self.assertTrue(ledger["skeleton_json"])
            self.assertTrue(ledger["converged"])
            for card in ledger["versions"]:
                path = Path(card["skeleton_json"])
                self.assertTrue(path.is_relative_to(fem.ROOT))
                sk = StructureSkeleton.from_json(path.read_text(encoding="utf-8"))
                self.assertEqual(sk.skeleton_sha256,card["skeleton_sha256"])
                self.assertEqual(sk.design,card["design"])
        for k,file in SK.items():
            sk = StructureSkeleton.from_json((DOCS/file).read_text(encoding="utf-8"))
            self.assertEqual(sk.skeleton_sha256,a["exports"][k]["skeleton_sha256"])
            self.assertEqual(sk,recheck("L1_01_final" if k=="L1_01" else "L4_01_V_lock")[0])

    def test_publication_checksums_and_raster(self):
        from PIL import Image
        from xml.etree import ElementTree
        from IntelligentDesignEngine.run_step2b_demo import FIGURE
        a = evidence()
        self.assertFalse(a["engineering_release"])
        self.assertEqual(a["cloud_calls"],0)
        self.assertEqual(len(a["publication_sha256"]),5)
        for name,h in a["publication_sha256"].items():
            self.assertEqual(fem.file_sha(DOCS/name),h)
        with Image.open(DOCS/(FIGURE+".png")) as im:
            self.assertEqual(list(im.size),a["figure_audit"]["dimensions_px"])
            self.assertAlmostEqual(im.info["dpi"][0],300.,delta=.02)
            self.assertIn("engineering_release: false",im.info["Description"])
        root = ElementTree.parse(DOCS/(FIGURE+".svg"))
        self.assertEqual(len(root.findall(".//{*}text")),a["figure_audit"]["text_count"])
        self.assertEqual(len(root.findall(".//{*}image")),0)
        self.assertEqual(a["figure_audit"]["overlap"],0)


if __name__=="__main__":
    unittest.main()
