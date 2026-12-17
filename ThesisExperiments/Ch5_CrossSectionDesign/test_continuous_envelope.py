"""Small regression cases for the 2-D screening and desktop information contract."""
import unittest
from dataclasses import replace
from continuous_envelope import check_inspection_reach, signed_clearance, boarding_review
from envelope_solver_v2 import BridgeCrossSectionInput, solve_cross_section
from joint_candidates import geometry_matrix, attach_desktop_geometry_reviews
from llm_closed_loop_engine import load_leak_free_catalog


def bridge():
    return BridgeCrossSectionInput(name="test", bottom_width_mm=7400, web_top_width_mm=11000,
        deck_total_width_mm=16417.22, girder_height_mm=3400, wing_root_thick_mm=450, wing_tip_thick_mm=250,
        rail_mode="fixed", rail_gauge_mm=4200, walkway_to_soffit_mm=2000, rated_load_kn=15,
        inspection_targets=["soffit","web","wing_soffit"])


class ContinuousEnvelopeTests(unittest.TestCase):
    def test_threshold_raw_not_display_rounding(self):
        for width, expected in [(16417.18, True), (16417.2, True), (16417.22, False)]:
            res=solve_cross_section(replace(bridge(), deck_total_width_mm=width))
            self.assertEqual(expected, any(c["n2"]==5 for c in res["candidates"]))

    def test_short_edge_crossing_detected(self):
        car=[(0,0),(10,0),(12,1),(100,45),(110,55),(110,200)]
        box=[(32,10),(32.05,10),(32.05,12),(32,12)]
        self.assertLessEqual(signed_clearance(car,box)[0],0)

    def test_reach_interior_switch(self):
        # Worst point switches from one standing surface to the other at x=31.
        reach,zone,pt,_=check_inspection_reach({"web":[(0,0),(62,0)]},["web"],
            [((0,0),(0,-1)),((62,0),(62,-1))])
        self.assertAlmostEqual(31.,reach,places=6)
        self.assertEqual(zone,"web")
        self.assertAlmostEqual(31.,pt[0],places=5)

    def test_bad_data_requires_clarification(self):
        for change in (dict(inspection_targets=["unsupported"]),dict(min_clearance_mm=None),
                       dict(web_top_width_mm=float("nan")),dict(wing_tip_thick_mm=None),
                       dict(max_reach_mm=-1),dict(rail_gauge_mm=None)):
            self.assertEqual("INPUT_INCOMPLETE",solve_cross_section(replace(bridge(),**change))["status"])

    def test_radial_margin_does_not_approve_boarding(self):
        for gap,rise,outside in [(150,1200,False),(1100,850,True)]:
            r=boarding_review(gap,rise)
            self.assertEqual(r["status"],"PENDING")
            self.assertFalse(r["whole_vehicle_verified"])
            self.assertEqual(r["radial_margin_mm"]<0,outside)

    def test_height_and_span_advisories_coexist(self):
        b=replace(bridge(),deck_total_width_mm=15600)
        r=next(c for c in solve_cross_section(b)["candidates"] if c["n2"]==6)
        self.assertTrue({"ACCESS_ELEVATION_REVIEW_REQUIRED","ENTRY_PLATE_SPAN_REVIEW_REQUIRED"}
                        <= {a["code"] for a in r["advisories"]})

    def test_new_layout_and_portal_reference_in_desktop_view(self):
        catalogue=load_leak_free_catalog()
        b=replace(bridge(),deck_total_width_mm=16440)
        g=geometry_matrix(b,catalogue)
        row=next(x for x in g["candidates"] if x["n2"]==5)
        self.assertEqual(row["compatible_specs"],["S5","S6"])
        v=dict(layout_information=[dict(n1=4,n2=5,gauge=4200,margins_by_height={"100.0":{}})],
               sections={s["spec_id"]:s for s in catalogue})
        attach_desktop_geometry_reviews(v,g["candidates"],[])
        self.assertEqual([x["spec"]for x in v["reference_assembly_conflicts"]],["S5"])
        self.assertEqual(-15,v["layout_information"][0]["margins_by_height"]["100.0"]["reference_portal_projection_mm"]["fixed"])
        self.assertFalse(v["boarding_review"]["whole_vehicle_verified"])

    def test_continuous_inner_bay_gauge_coverage(self):
        # Continuous inner-bay compensation covers arbitrary fixed gauges across N1=3..7 with zero gaps.
        for gauge, exp_n1 in ((4000, 4), (4400, 4), (4600, 4)):
            cands = solve_cross_section(replace(bridge(), rail_gauge_mm=gauge))["candidates"]
            self.assertTrue(cands, f"Expected feasible candidates at gauge={gauge}")
            self.assertEqual({c["n1"] for c in cands}, {exp_n1})
            self.assertTrue(all(abs(c["rail_gauge_mm"] - gauge) < 1e-6 for c in cands))
        # Out-of-range gauges remain strictly rejected.
        self.assertFalse(solve_cross_section(replace(bridge(), rail_gauge_mm=2200))["candidates"])
        self.assertFalse(solve_cross_section(replace(bridge(), rail_gauge_mm=9000))["candidates"])


if __name__ == "__main__":
    unittest.main()
