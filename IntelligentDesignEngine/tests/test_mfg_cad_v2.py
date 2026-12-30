"""Geometry invariants and replay of actual AP214 receipts. No network or solver."""
import unittest
import copy
import numpy as np
from PIL import Image
from IntelligentDesignEngine.deep_span.mfg.run_mfg_v2_showcase import (
    BRIEFS, ROOT, EVIDENCE, DOCS, FIGS, paths, campaign, prepare, read, sha)
from IntelligentDesignEngine.deep_span.mfg.mfg_assembly import assembly, Shop
from IntelligentDesignEngine.deep_span.mfg.auto_envelope import section_layout, inferred_section
from IntelligentDesignEngine.deep_span.mfg.walkability_gate import walkability_gate, bounds, interfaces
from IntelligentDesignEngine.deep_span.mfg import norm_gates as ng


def sample(w):
    return dict(span_mm=w,bottom_mm=w*.56,height_mm=2200+w*.045,gauge_mm=w*.37,
                offset_mm=0,left_barrier_mm=0,right_barrier_mm=0,rails=2,deck="grating",
                wind_pa=150,storm_pa=800,payload_kn=15,wheel_kn=35)


class ManufacturingChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases=read(EVIDENCE)["cases"]
        cls.a=sample(19700)
        cls.l=section_layout(cls.a)
        cls.model=assembly(cls.a,cls.l)

    def test_continuous_widths(self):
        for w in (14200,19700,27900,36300,45800):
            with self.subTest(width=w):
                a=sample(w)
                l=section_layout(a)
                g=assembly(a,l)
                checks=walkability_gate(l,g)
                self.assertGreaterEqual(checks["clear_head_mm"],1800)
                self.assertGreaterEqual(checks["checked_width_mm"],850)
                self.assertGreaterEqual(checks["soffit_to_upper_chord_mm"],900)
                self.assertGreaterEqual(checks["min_bridge_clearance_mm"],180)
                self.assertEqual(checks["floor_depth_mm"],2180.)
                # Nearest tread-to-web distance includes horizontal reach at the risers.
                self.assertLessEqual(checks["max_inspection_reach_mm"],2250.001)
                self.assertTrue(all(s["height"]<=3300 for s in l["sides"].values()))

    def test_v4_explicit_walkway_and_floor_are_never_silent(self):
        from IntelligentDesignEngine.deep_span.elevation_v1.headroom_reconfig import bind
        bound=bind(section_layout)
        self.assertEqual(bound(self.a)["floor_mm"],-2180.)
        self.assertEqual(bound(self.a,floor_mm=-2250.)["normative_status"],"WAIVER_REQUIRED")
        self.assertEqual(self.l["floor_mm"],-2180.)
        self.assertEqual(self.model["normative_waivers"],[])
        for value in (1800,2180,2200):
            self.assertEqual(ng.headroom_gate(value)["normative_status"],"PASS")
        for value in (1799.999,False,float("nan"),float("inf")):
            with self.assertRaises(ValueError):
                ng.headroom_gate(value)
        for kw in (dict(floor_mm=-2250.),dict(walkway_to_soffit_mm=2250.)):
            layout=section_layout(self.a,**kw)
            self.assertEqual(layout["floor_mm"],-2250.)
            self.assertEqual(layout["normative_status"],"WAIVER_REQUIRED")
            w,=layout["normative_waivers"]
            self.assertEqual(w["clause"],"JT/T 1430—2022 4.3 表2")
            self.assertIs(w["requires_human_signoff"],True)
            self.assertEqual((w["actual_mm"],w["limit_mm"]),(2250.,2200.))
        model=assembly(self.a,layout)
        self.assertEqual(model["normative_waivers"],[w])
        self.assertIs(model["engineering_release"],False)
        with self.assertRaisesRegex(ValueError,"layout headroom"):
            assembly(dict(self.a,floor_mm=-2250),self.l)
        with self.assertRaisesRegex(ValueError,"waiver"):
            ng.audit_geometry(dict(layout,normative_waivers=[]),model["parts"])
        with self.assertRaisesRegex(ValueError,"conflicting"):
            section_layout(self.a,walkway_to_soffit_mm=2250.,floor_mm=-2180.)

    def test_v4_guardrail_closed_open_limits_and_actual_leaf(self):
        self.assertEqual(ng.guardrail_gate(1200,150,[549.99,350])["clause"],ng.GUARD)
        self.assertTrue(ng.guardrail_gate(1200,100,[400,500],entrance=True)["passed"])
        for height,toe,gaps,entrance in ((1199,150,[450,450],False),(1200,149,[400,400],False),
                (1200,99,[400,400],True),(1200,150,[400,550],False),(1200,150,[],False)):
            with self.assertRaisesRegex(ValueError,"6.2.2"):
                ng.guardrail_gate(height,toe,gaps,entrance=entrance)
        audit=self.model["norm_gates"]
        self.assertGreaterEqual(audit["min_guard_height_mm"],1200.)
        self.assertEqual(audit["min_kickplate_mm"],150.)
        self.assertEqual(audit["min_entrance_kickplate_mm"],100.)
        self.assertLess(audit["max_midrail_gap_mm"],550.)
        for kind in ("gate toe","hatch safety bar","hatch toe","ramp handrail"):
            bad=[p for p in self.model["parts"] if p["kind"]!=kind]
            with self.assertRaisesRegex(ValueError,"6.2.2"):
                ng.audit_geometry(self.l,bad)

    def test_v4_ladder_and_cage_boundaries(self):
        self.assertFalse(ng.ladder_gate(400,225,3000)["cage_required"])
        for start,diameter in ((2100,650),(3000,800)):
            row=ng.ladder_gate(600,300,3000.01,cage_start_mm=start,cage_diameter_mm=diameter)
            self.assertTrue(row["cage_required"])
            self.assertEqual(row["clause"],ng.LADDER)
        for w,p,h,s,d in ((399,250,3000,None,None),(601,250,3000,None,None),
                (550,224,3000,None,None),(550,301,3000,None,None),
                (550,255,3001,None,None),(550,255,3001,2100,None),
                (550,255,3100,2099,700),(550,255,3100,3001,700),
                (550,255,3100,2500,649),(550,255,3100,2500,801)):
            with self.assertRaisesRegex(ValueError,"4053.1"):
                ng.ladder_gate(w,p,h,cage_start_mm=s,cage_diameter_mm=d)
        for row in self.model["norm_gates"]["ladders"]:
            self.assertEqual(row["width_mm"],550.)
            self.assertTrue(225<=row["rung_pitch_mm"]<=300)
            if row["cage_required"]:
                self.assertEqual((row["cage_start_mm"],row["cage_diameter_mm"]),(2100.,744.))

    def test_v4_drill_geometry_and_inclusive_limits(self):
        self.assertEqual(ng.bolt_spacing_gate(44.,33.,66.)["clause"],ng.FLANGE)
        for args in ((43.99,33,66),(44,32.99,66),(44,33,65.99),(44,33,66,20)):
            with self.assertRaisesRegex(ValueError,"50017"):
                ng.bolt_spacing_gate(*args)
        plate=copy.deepcopy(next(p for p in self.model["parts"] if p["kind"]=="matched flange"))
        self.assertTrue(ng.flange_gate(plate)["passed"])
        x,y,z,h,r=plate["bores"][0]
        plate["bores"][0]=(x,plate["shape"][1][1]+43.99,z,h,r)
        with self.assertRaisesRegex(ValueError,"end_distance"):
            ng.flange_gate(plate)
        # The re-entrant notch violates the edge distance although the
        # bounding rectangle would be large enough for this bolt group.
        loop=[(0,0),(200,0),(200,180),(0,180),(0,60),(35,60),(35,35),(0,35)]
        with self.assertRaisesRegex(ValueError,"edge_distance"):
            ng.drilled_plate_gate("anti_derail_hook",loop,[(55,50,22,16),(55,120,22,16)],16,1)

    def test_v4_fixed_stops_need_a_real_rail_path(self):
        from IntelligentDesignEngine.deep_span.mfg.contacts import rail_paths
        names=["machined wheel","rail_end_seat","rail_end_seat","HN200 rail","running strip"]
        rows=[dict(id=str(i),kind=k,box=((-1,0,0),(1,1,1)),mate_parent_id="3",
                   rail_fixed="seat" in k) for i,k in enumerate(names)]
        joints={(1,3),(2,3),(3,4),(4,0)}
        cluster=np.array([0,1,2])
        paths=rail_paths(rows,cluster,lambda i,j:(i,j) in joints)
        self.assertEqual(paths,[["1","3","4","0"],["2","3","4","0"]])
        self.assertEqual(len(set(cluster)),1)
        for missing in joints:
            with self.assertRaises(ValueError):
                rail_paths(rows,np.array([0,1,2]),lambda i,j:(i,j) in joints-{missing})

    def test_obstacle_independence(self):
        a=sample(36300)
        original=section_layout(a)
        a.update(right_barrier_mm=2200)
        revised=section_layout(a)
        self.assertEqual(original["sides"]["left"],revised["sides"]["left"])
        self.assertEqual(revised["sides"]["right"]["barrier"],2200)
        a.update(left_barrier_mm=1100)
        mirrored=section_layout(a,inferred_section(a))
        self.assertEqual(mirrored["sides"]["right"],revised["sides"]["right"])
        self.assertEqual(mirrored["sides"]["left"]["barrier"],1100)

    def test_overhead_brace(self):
        with self.assertRaisesRegex(ValueError,"overhead"):
            walkability_gate(dict(self.l,brace="top_bottom_x"),self.model)
        added=Shop()
        added.plate(2,"unexpected overhead",-200,-950,-600,400,120,1200)
        with self.assertRaisesRegex(ValueError,"obstruction"):
            walkability_gate(self.l,dict(parts=self.model["parts"]+added.parts))

    def test_flat_or_unbacked_stay(self):
        for angle,mast,tie in ((8.5,True,True),(25,False,True),(25,True,False)):
            stay=dict(elevation_angle_deg=angle,mast=mast,inter_rail_tie=tie)
            with self.assertRaisesRegex(ValueError,"stay"):
                walkability_gate(dict(self.l,stays=[stay]),self.model)

    def test_profiles(self):
        l=dict(self.l,portal="a_frame",lower_depth_add_mm={"root":40})
        m=assembly(dict(self.a,chord_family={"mid":"I","root":"BOX","outer":"CHS"}),l)
        self.assertIn("internal diaphragm",[p["kind"] for p in m["parts"]])
        self.assertIn("pipe",[p["shape"][0] for p in m["parts"]])
        walkability_gate(l,m)

    def test_insulated_panel(self):
        m=assembly(dict(self.a,deck="aluminum_checkered"),self.l)
        seals=[r for r in m["parts"] if r["material"]=="G10"]
        self.assertTrue(seals and all(r["joint"]=="M12 insulated" for r in seals))
        self.assertTrue(all(r["vertical_bores"] for r in m["parts"] if r["kind"]=="alloy adapter"))

    def test_missing_floor(self):
        m=copy.deepcopy(self.model)
        m["parts"]=[p for p in m["parts"] if p["kind"]!="landing grate edge"]
        with self.assertRaisesRegex(ValueError,"floating tower"):
            walkability_gate(self.l,m)

    def test_bad_support(self):
        with self.assertRaises(ValueError):
            section_layout(dict(self.a,gauge_mm=self.a["span_mm"]*.9))

    def test_bogies_stairs_tower(self):
        for name in BRIEFS:
            r=self.cases[name]
            layout=r["layout"]
            self.assertEqual(r["physics"]["wheels"],8*len(layout["rails"]))
            kinds=[p["kind"] for p in read(paths(name)[1])["items"]]
            self.assertEqual(kinds.count("P17 folded tread"),sum(len(t) for *_,t in layout["paths"]))
            self.assertEqual(kinds.count("landing grate edge"),4)
            self.assertEqual(kinds.count("ladder stile"),4)
            self.assertEqual(kinds.count("matched flange"),8*(len(layout["cuts"])-2))
            self.assertEqual(kinds.count("M20 shank"),16*(len(layout["cuts"])-2))
            self.assertTrue(r["physics"]["wheel_screen"])

    def test_step_and_bom(self):
        for name in BRIEFS:
            r=self.cases[name]
            step,full,table=paths(name)
            rows=read(full)["items"]
            self.assertEqual(sha(step),r["cad"]["step_sha256"])
            refs=read(full)["references"]
            self.assertEqual(len(rows)+len(refs),r["cad"]["solids"])
            self.assertEqual(len(rows)+len(refs),len(table.read_text(encoding="utf-8-sig").splitlines())-1)
            self.assertTrue(all(0<p["length_mm"]<=12500 for p in rows))
            self.assertAlmostEqual(sum(p["total_mass_kg"] for p in rows),r["physics"]["dead_mass_kg"])
            self.assertEqual(r["cad"]["internal_mm3"],0)
            self.assertEqual(r["cad"]["bridge_mm3"],0)
            self.assertGreaterEqual(r["cad"]["clearance_mm"],180)
            self.assertEqual(r["components"],1)
            self.assertEqual(len(r["cad"]["groups"]),11)

    def test_historical_2250_waiver_catalog_and_through_truss(self):
        from IntelligentDesignEngine.deep_span.mfg.norm_gates import headroom_gate
        for k,r in self.cases.items():
            rows=read(paths(k)[1])["items"]
            self.assertEqual(r["gate"]["clear_head_mm"],1805)
            self.assertEqual(r["gate"]["floor_depth_mm"],2250)
            self.assertEqual(headroom_gate(r["gate"]["floor_depth_mm"])["normative_status"],"WAIVER_REQUIRED")
            self.assertLessEqual(r["gate"]["total_drop_mm"],2250+700+100)
            for p in rows:
                kind=p["kind"]
                self.assertNotRegex(kind,"inspection seat|seat (post|rail|baluster|cleat)")
                if p["section"].startswith(("RHS ","CHS ")):
                    self.assertRegex(p["section"],r"^(RHS \d+x\d+x\d+|CHS \d+x\d+)$")
                    if p["section"].startswith("RHS"):
                        _,a,d,holes=p["cut_geometry"]
                        self.assertEqual(len(holes),1)
                        w,h,t=map(int,p["section"][4:].split("x"))
                        self.assertIn((w,h,t),{(100,80,5),(100,80,4),(100,80,6),(50,80,4),
                            (60,50,4),(80,50,5),(50,60,4),(30,40,3),(40,30,3),(40,40,3),
                            (30,30,3),(100,80,8),(80,80,4),(60,60,4),(60,60,3),(40,60,3),(140,80,10),(180,80,12),(140,80,8),
                            (50,80,8),(80,80,6),(120,80,8),(80,120,8),(180,80,16),
                            (120,80,6),(120,80,5),(100,80,8),(80,60,5)})
                        n=np.asarray(d)/np.linalg.norm(d)
                        np.testing.assert_allclose(np.linalg.norm(np.cross(np.diff(a,axis=0)[:2],n),axis=1),
                                                   (w,h),atol=1e-7)
                if kind in ("P16 rail","P16 return","landing rail","landing return",
                            "waist rail","hatch safety bar","hatch rail"):
                    if kind=="landing rail" and p["section"]=="RHS 60x60x4":
                        # Lower frame under the grating shares the rail label.
                        z=p["centroid_mm"][0]
                        floor=r["layout"]["sides"]["left" if z<0 else "right"]["base_y"]
                        self.assertAlmostEqual(p["centroid_mm"][1],floor-70)
                    else:
                        self.assertIn(p["section"],("RHS 40x40x3","RHS 30x30x3"))
            for name in ("web","wing_soffit"):
                v=r["gate"]["standing_distances"][name]["vertical_mm"]
                self.assertGreaterEqual(min(v),1949.9999)
                self.assertLessEqual(max(v),2150.0001)

    def test_series(self):
        from IntelligentDesignEngine.deep_span.mfg.walkability_gate import hook_gap
        self.assertTrue(all(np.diff([self.cases[k]["physics"]["dead_mass_kg"] for k in BRIEFS])>0))
        for k in BRIEFS:
            b=read(paths(k)[1])
            parts=[dict(r,shape=r["cut_geometry"]) for r in b["items"]+b["references"]]
            self.assertGreaterEqual(hook_gap(parts,historical=True),6)
            self.assertAlmostEqual(hook_gap(parts,historical=True),self.cases[k]["gate"]["hook_clearance_mm"])

    def test_bearing_and_interfaces(self):
        for k,r in self.cases.items():
            rows=read(paths(k)[1])
            parts=[dict(p,shape=p["cut_geometry"]) for p in rows["items"]+rows["references"]]
            area,gap=interfaces(parts)
            self.assertGreaterEqual(area,2040)
            self.assertGreaterEqual(gap,12)
            self.assertEqual(sum(p["kind"]=="thrust collar" for p in parts),len(r["layout"]["rails"])*2)
            self.assertGreater(min(r["gate"]["gusset_min_area_mm2"].values()),1000)
            knee=next(p for p in parts if p["kind"]=="knee")
            knee["shape"][1][0][0]+=50
            with self.assertRaisesRegex(ValueError,"YZ knee"):
                interfaces(parts)

    def test_splice_planes(self):
        for name,r in self.cases.items():
            cuts=r["layout"]["cuts"]
            self.assertGreater(len(cuts),2)
            self.assertLessEqual(max(np.diff(cuts)),12500)
            for row in read(paths(name)[1])["items"]:
                if row["kind"] in ("M20 shank","coupler bolt"):
                    continue
                a,b=bounds(dict(shape=row["cut_geometry"]))
                self.assertFalse(any(a[0]+.0001<x<b[0]-.0001 for x in cuts[1:-1]),row["id"])

    def test_standoff_cage_and_landings(self):
        for name,r in self.cases.items():
            rows=read(paths(name)[1])["items"]
            kinds=[p["kind"] for p in rows]
            self.assertEqual(kinds.count("hatch safety bar"),2)
            self.assertEqual(kinds.count("landing toe"),6)
            self.assertEqual(kinds.count("P16 toe"),8)
            for side in r["layout"]["sides"].values():
                self.assertGreaterEqual(side["gap_mm"],350)
                self.assertLessEqual(side["gap_mm"],450)
                self.assertAlmostEqual(side["height"],3800 if side["barrier"] else 2000)
                if side["height"]>2200:
                    self.assertEqual(kinds.count("cage strap"),5)
                    self.assertGreaterEqual(kinds.count("cage hoop"),4)
                    self.assertTrue(all(p["section"]=="FB36x6" for p in rows if p["kind"]=="cage strap"))
                    self.assertAlmostEqual(r["cad"]["barrier_mm"],400)

    def test_supported_trim_and_reaction(self):
        from IntelligentDesignEngine.deep_span.mfg.walkability_gate import tray_audit
        for k,r in self.cases.items():
            p=r["physics"]
            self.assertGreaterEqual(p["min_reaction_kn"],6)
            self.assertGreaterEqual(p["k_ot_work"],1.5)
            self.assertGreaterEqual(p["k_ot_storm"],1.25)
            self.assertEqual(len(p["cases"]),15)
            for c in p["cases"].values():
                self.assertGreaterEqual(min(c["rail_kn"]),max(6,.08*np.mean(c["rail_kn"])))
                self.assertGreaterEqual(c["k_ot"],c["k_required"])
            rows=[dict(v,shape=v["cut_geometry"]) for v in read(paths(k)[1])["items"]]
            floor=-r["gate"]["floor_depth_mm"]
            self.assertEqual(tray_audit(rows,floor),r["gate"]["trays"])
            if p["untrimmed_min_kn"]<6:
                self.assertGreater(p["trim_mass_kg"],0)
                with self.assertRaises(ValueError):
                    tray_audit([x for x in rows if x["kind"]!="ballast tray"],floor)

    def test_natural_language_replay(self):
        from IntelligentDesignEngine.deep_span.mfg.nl_design_cli import design_from_brief
        k=next(iter(BRIEFS))
        archive=design_from_brief(BRIEFS[k],live=False,historical=True)
        self.assertTrue(archive["historical"])
        self.assertEqual(archive["cad"]["step_sha256"],self.cases[k]["cad"]["step_sha256"])
        self.assertTrue(archive["normative_waivers"][0]["requires_human_signoff"])

    def test_images(self):
        for name in FIGS:
            with Image.open(DOCS/(name+".png")) as im:
                self.assertEqual(im.size,(2580,1800))
                self.assertAlmostEqual(im.info["dpi"][0],300,places=1)

    def test_replay(self):
        archive=campaign(False,historical=True)
        self.assertEqual(archive["status"],"PASS")
        self.assertEqual(archive["assemblies"],4)
        self.assertFalse(archive["binding"]["matches_current_sources"])
        self.assertTrue(all(archive["normative_waivers"].values()))


if __name__=="__main__":
    unittest.main()

