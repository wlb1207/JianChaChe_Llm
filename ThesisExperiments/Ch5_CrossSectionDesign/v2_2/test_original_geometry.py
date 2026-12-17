from copy import deepcopy
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from v2_2.original_geometry import (build_cases, convex_intersection, digest,
    load_original_bundle, signed_area, verify_case)


class PolygonChecks(unittest.TestCase):
    def test_overlapping_material_area(self):
        result=convex_intersection([[0,0],[2,0],[2,2],[0,2]],[[1,1],[3,1],[3,3],[1,3]])
        self.assertAlmostEqual(abs(signed_area(result)),1)

    def test_disjoint_material_does_not_collide(self):
        result=convex_intersection([[0,0],[1,0],[1,1],[0,1]],[[2,2],[3,2],[3,3],[2,3]])
        self.assertEqual(abs(signed_area(result)),0)

    def test_reversed_clip_order_is_equivalent(self):
        a=[[0,0],[2,0],[2,2],[0,2]];b=[[1,1],[3,1],[3,3],[1,3]]
        self.assertAlmostEqual(abs(signed_area(convex_intersection(a,b))),abs(signed_area(convex_intersection(a,list(reversed(b))))))


class OriginalDrawingChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle=load_original_bundle()
        cls.bridge=cls.bundle['bridge']
        cls.positive,cls.negative=build_cases(cls.bundle)

    def test_both_cases_use_identical_unmodified_bridge(self):
        before=digest(self.bridge)
        p=verify_case(self.bridge,self.positive);n=verify_case(self.bridge,self.negative)
        self.assertEqual(p['bridge_sha256'],n['bridge_sha256'])
        self.assertEqual(before,digest(self.bridge))

    def test_bridge_scale_changes_are_rejected(self):
        resized=deepcopy(self.bridge);resized['scale']=1.01
        with self.assertRaises(ValueError):verify_case(resized,self.negative)

    def test_car_is_not_scaled_to_fit(self):
        resized=deepcopy(self.negative);resized['scale']=4200/3150
        with self.assertRaises(ValueError):verify_case(self.bridge,resized)

    def test_missing_installation_points_cannot_pass(self):
        incomplete=deepcopy(self.negative);incomplete.pop('mount_points_mm')
        self.assertEqual(verify_case(self.bridge,incomplete)['status'],'INPUT_INCOMPLETE')

    def test_real_web_is_not_legacy_trapezoid(self):
        web=next(p for p in self.bridge['identified_material_regions'] if p['region']=='web' and p['side']==1)
        a,b=web['outer']['points_mm'];y=a[1]+(7300-a[0])*(b[1]-a[1])/(b[0]-a[0])
        self.assertAlmostEqual(y,4666.092248586,places=5)
        self.assertGreater(5027.2-y,360)

    def test_real_rail_shape_and_height(self):
        for t in self.bridge['tracks']:
            self.assertAlmostEqual(t['height_mm'],280,places=6)
            self.assertAlmostEqual(t['width_mm'],124,places=6)
            self.assertAlmostEqual(t['bounds_mm'][3],1847.203359613,places=6)

    def test_nominal_mount_dimension_is_distinct_from_overridden_projection(self):
        basis=self.bridge['mounting_height_basis']
        self.assertEqual(basis['nominal_hole_to_base_mm'],2026.)
        for projected in basis['source_dimension_projection_mm']:
            self.assertAlmostEqual(projected,2022.,places=5)

    def test_original_reference_does_not_claim_complete_pass(self):
        result=verify_case(self.bridge,self.positive)
        self.assertEqual(result['status'],'REFERENCE_RELATIONS_REPRODUCED_PENDING_3D_AND_ACCESS')
        self.assertIsNone(result['local_post_plate_overlap_count'])
        self.assertEqual(result['boarding_access'],'NOT_VERIFIED')
        self.assertEqual(result['three_dimensional_interference'],'NOT_RUN')

    def test_original_reference_keeps_small_drawing_offsets(self):
        result=verify_case(self.bridge,self.positive)
        values=[r['horizontal_residual_mm'] for r in result['installation_residuals']]
        self.assertGreater(max(abs(x) for x in values),.45)
        self.assertLess(max(abs(x) for x in values),.47)

    def test_compact_mismatch_is_measured_not_supplied_label(self):
        result=verify_case(self.bridge,self.negative)
        self.assertEqual(result['status'],'INCOMPATIBLE_UNDER_DECLARED_MAPPING')
        self.assertAlmostEqual(result['car_reference_distance_mm'],3150,places=6)
        for r in result['installation_residuals']:self.assertAlmostEqual(abs(r['horizontal_residual_mm']),525,places=6)

    def test_twenty_mm_height_difference_is_not_removed_by_tilting(self):
        result=verify_case(self.bridge,self.negative)
        self.assertAlmostEqual(result['installation_residuals'][1]['vertical_residual_mm'],20,places=6)
        self.assertFalse(self.negative['placement']['tilt_car_to_remove_residual'])

    def test_projection_groups_retain_all_native_instances(self):
        result=verify_case(self.bridge,self.negative)
        self.assertEqual(result['local_post_plate_overlap_count'],8)
        self.assertEqual(result['unique_projected_overlap_zone_count'],4)
        self.assertEqual(sum(len(g['component_instances']) for g in result['unique_projected_overlap_zones']),8)
        self.assertEqual({g['region'] for g in result['unique_projected_overlap_zones']},{'web','deck_plate'})

    def test_unknown_full_boundary_does_not_become_solid_fill(self):
        self.assertFalse(self.bridge['complete_material_boundary_verified'])
        self.assertEqual(len(self.bridge['segments']),19014)
        self.assertEqual(len(self.bridge['identified_material_regions']),6)

    def test_native_poses_use_rigid_translation_only(self):
        p=self.negative['placement']
        self.assertEqual(p['scale'],1)
        self.assertEqual(p['rotation_deg'],0)
        self.assertFalse(p['fit_bridge'])
        self.assertEqual(self.bundle['native_files_revalidated'],122)


if __name__=='__main__':unittest.main(verbosity=2)
