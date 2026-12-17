import unittest
from mounting_axes import parse

class MountingTests(unittest.TestCase):
    def fixture(self):
        parts={};raw=['DOCUMENT\tcopy']
        for sign,label,y in ((1,"固定",1343),(-1,"活动",1323)):
            for i,x in enumerate([-25,-25,1875,1875]):
                name=label+"门架图总装配-1/1-吊板-"+str(i+1)
                z=sign*2100+(-45 if i%2==0 else 45)
                parts[name]=[(x-70,y-45,z-10),(x+70,y+55,z+10)]
                raw.append("CYL\t"+name+"\t0\t1\t26\t%d\t%d\t0\t0\t0\t-1"%(x,y))
        raw.append('COMPLETE\t8')
        return parts,raw
    @staticmethod
    def run_check(parts,raw):
        return parse(raw,'copy',parts,dict(midplane_z=0,midplate_y=0),[2100,-2100])
    def test_cylinders_are_not_a_gear_approval(self):
        parts,raw=self.fixture()
        result=self.run_check(parts,raw)
        self.assertEqual(result['fixed_minus_moving_mm'],20)
        self.assertEqual(result['hanger_group_separation_mm'],4200)
        self.assertEqual(len(result['pairs']),4)
        self.assertEqual(result['pair_level_residual_mm'],0)
        self.assertFalse(result['track_fit_verified'])
    def test_axis_errors_stop(self):
        parts,raw=self.fixture()
        for a,b in [("DOCUMENT\tcopy","DOCUMENT\tother"),("COMPLETE\t8","COMPLETE\t7"),
                    ("\t26\t","\t30\t"),("\t1343\t","\t1338\t"),("\t0\t-1","\t-1\t0")]:
            bad=('\n'.join(raw)).replace(a,b,1).splitlines()
            with self.assertRaises(ValueError):self.run_check(parts,bad)
        with self.assertRaises(ValueError):self.run_check(parts,[*raw[:-1],raw[1],raw[-1]])
