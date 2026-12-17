"""Analytic geometry and fail-closed probes for native section readback."""
import math,unittest
from section_body_audit import (bridge_cells,clearance_interval,bound,directions,parse_support,unit,diff,project)

class NativeProjectionTests(unittest.TestCase):
    bridge=[(0,1),(3,1),(4,3),(5,3.5),(5,4),(0,4)]
    def test_cells_and_normals(self):
        cells=bridge_cells(self.bridge)
        self.assertEqual(len(cells),6)
        self.assertEqual(len(bridge_cells([(0,1),(2,1),(4,2),(4,4),(0,4)])),4)
        axes=directions(self.bridge)
        self.assertLess(len(axes),256)
        self.assertTrue(all(abs(math.hypot(*v)-1)<1.e-8 for v in axes))
        for seq in (self.bridge[::-1],self.bridge[:4],[(0,0),(3,1),(2,2),(2,3),(0,3)]):
            with self.assertRaises(ValueError):bridge_cells(seq)

    def test_vertical_web_and_sharp_nose(self):
        # The mismatch between strict x strips and the accepted 2D contour
        # used to surface only after building the native assembly.
        vertical=[(0,1),(3,1),(3,3),(5,3.5),(5,4),(0,4)]
        triangular=[(0,1),(2,1),(5,4),(5,4),(0,4)]
        rectangular=[(0,1),(3,1),(3,3),(3,3),(3,4),(0,4)]
        for shape,expected,area,point,dist in (
            (vertical,4,21,(3.3,2),.3),
            (triangular,4,21,(4,2),1/math.sqrt(2)),
            (rectangular,2,18,(3.7,2),.7)):
            cells=bridge_cells(shape)
            self.assertEqual(len(cells),expected)
            got=sum(p[0]*q[1]-p[1]*q[0] for cell in cells for p,q in zip(cell,cell[1:]+cell[:1]))/2
            self.assertEqual(got,area)
            for sign in (1,-1):
                x,y=point
                r=bound({('part','0'):[(sign*x,y)]},shape,.1)
                self.assertAlmostEqual(r['lower_mm'],dist)
                self.assertAlmostEqual(r['upper_mm'],dist)
            self.assertTrue(directions(shape))
        with self.assertRaises(ValueError):
            bridge_cells([(0,1),(3,1),(3,3),(3,2),(3,4),(0,4)])

    def test_point_overlap_corner_and_sloping_edge(self):
        cell=bridge_cells(self.bridge)[4]
        for p,d in [((2,0),math.sqrt(2)),((3.3,2),0),((3.5,1),1/math.sqrt(5))]:
            lo,hi,x,y=clearance_interval([p],cell)
            self.assertAlmostEqual(lo,d)
            self.assertAlmostEqual(hi,d)
        for x in (4,-4):
            got=bound({('probe','0'):[(x,3)]},self.bridge,.1)
            self.assertEqual(got['status'],'POINT_BELOW_LIMIT')
            self.assertFalse(got['full_3d_verified'])

    def test_diagonal_box_is_not_impact(self):
        # The rectangle encloses part of the bridge. The actual line is
        # outside. Use a support point in the normal to the diagonal.
        p=[(2.,-5.),(7.,5.)]
        cell=((3.,1.),(4.,3.),(4.,4.),(3.,4.))
        lo,hi,_,_=clearance_interval(p,cell)
        self.assertEqual(lo,0)
        v=unit((-2,1))
        lo2,hi2,_,_=clearance_interval(p,cell,[(v,p[0])])
        self.assertAlmostEqual(lo2,4/math.sqrt(5))
        self.assertEqual(hi,hi2)
        with self.assertRaises(ValueError):
            clearance_interval(p,cell,[(v,(2.,-5.1))])
        self.assertEqual(bound({('demo','0'):p},self.bridge,1.)['status'],'BOUNDS_STRADDLE')
        self.assertEqual(bound({('demo','0'):p},self.bridge,1.,{('demo','0'):[(v,p[0])]})['status'],'LOWER_BOUND_AT_LEAST_LIMIT')

    def test_axis_change_or_wrong_copy_fails(self):
        key=('local','0')
        trace=['DOCUMENT\tcopy','POINT\tlocal\t0\t0\t5\t7','COMPLETE\t1']
        def check(x):
            return parse_support(x,'copy',[key],[(1.,0.)],{key:[(0.,0.),(5.,7.)]},(0,0))
        self.assertEqual(check(trace)[key][0][1],(5.,7.))
        for bad in [trace[:-1],trace[:1]+trace[-1:],['DOCUMENT\tother',*trace[1:]],
                    [trace[0],trace[1].replace('\t5\t','\t4\t'),trace[2]],trace[:2]+trace[1:]]:
            with self.assertRaises(ValueError):check(bad)

if __name__=='__main__':unittest.main()
