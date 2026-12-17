"""The standing floor and the two mirrored end seats require independent checks."""
import copy, unittest
from midspan_datum import midspan_seats

class MidspanSeatTests(unittest.TestCase):
    @staticmethod
    def fixture(shift=0.):
        # Construct a tube envelope in the measured 45:28 profile, beginning
        # at the top of the central deck. Units are mm, not CAD model units.
        parts={'桁架1/35-花纹板':[(0.,-4.,-3970.),(1270.,0.,3970.)]}
        def points(side,normal,axial,radial_half,length_half):
            return [(1300.,(45*(normal+i)+28*(axial+j))/53,
                           side*(-28*(normal+i)+45*(axial+j))/53)
                     for i in [-radial_half,radial_half] for j in [-length_half,length_half]]
        for sign,idx in [(-1,'10'),(1,'4')]:
            parts['桁架1/20-方管50×50×5×1280-'+idx]=points(sign,-2141.604+shift,3197.695,25.,25.)
            parts['桁架1/33-方管-'+idx]=points(sign,-2141.604,2936.,35.,419.)
            parts['桁架1/29-法兰板-'+idx]=points(sign,-2141.604,3366.195,115.,12.5)
        parts['桁架2/20-下-方管70×70×5-1280-2']=[(0,0,1)]
        return parts,dict(count=0,all_pairs_vol=[])

    def test_opposite_slide_is_not_a_pass(self):
        for shift in [0.,116.071,-116.071]:
            parts,report=self.fixture(shift)
            proof=midspan_seats(parts,report)
            for c in proof['end_members']:
                self.assertAlmostEqual(c['axial_projected_gap_mm'],131.)
                self.assertAlmostEqual(c['flange_offset_mm'],shift)
                self.assertAlmostEqual(c['normal_offset_mm'],shift)
            self.assertEqual("MIDSPAN_T20_DATUM"in proof['issues'],shift!=0.)
            self.assertEqual("MIDSPAN_T20_DECK"in proof['issues'],shift>0.)
            if shift==0:self.assertFalse(proof['issues'])

    def test_part_pair_receipt_and_mirrored_end_required(self):
        parts,report=self.fixture()
        first='桁架1/20-方管50×50×5×1280-4'
        clash=dict(pair=[first,'桁架1/16-方管-1'],vol_mm3=521.)
        report.update(count=2,all_pairs_vol=[clash,copy.deepcopy(clash)])
        r=midspan_seats(parts,report)
        self.assertIn("MIDSPAN_T20_INTERFERENCE",r["issues"])
        self.assertEqual(r["end_members"][1]["clash_rows"],2)
        self.assertEqual(r["end_members"][1]["clash_pairs"],1)
        report['count']=1
        with self.assertRaises(ValueError):midspan_seats(parts,report)
        del parts[first]
        report.update(count=0,all_pairs_vol=[])
        with self.assertRaises(ValueError):midspan_seats(parts,report)
if __name__=='__main__':unittest.main()
