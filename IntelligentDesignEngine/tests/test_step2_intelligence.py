"""Offline checks only. No network, CAD installation or solver launch."""
import itertools
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from IntelligentDesignEngine.deep_span.step2_intel.audit import *
from IntelligentDesignEngine.deep_span.step2_intel.statistics import two_sided
from IntelligentDesignEngine.deep_span.step2_intel import bayesian_memory as bm
from IntelligentDesignEngine.deep_span.step2_intel.immunity import immunity
from IntelligentDesignEngine.deep_span.step2_intel.native import clarify_failure
from IntelligentDesignEngine.deep_span.step2_intel.run_step2_verify import offline
from IntelligentDesignEngine.section_geometry_parser import BridgeSectionEnvelope

class Contracts(unittest.TestCase):
    def test_catalog(self):
        cases=CORE_16+BLIND_6
        self.assertEqual((len(CORE_16),len(BLIND_6),len(set(c.name for c in cases))),(16,6,22))
        self.assertEqual(sorted(c.fields['span_mm'] for c in CORE_16),[14500,16410,18800,21200,23500,24800,26400,27500,29000,31600,32800,34000,36200,38500,42600,48000])
        self.assertEqual(len(set(c.name for c in STREAM)),20)
        self.assertFalse({c.name for c in STREAM}&{c.name for c in BLIND_6})
        for c in ALL.values():
            e,f=c.envelope,c.fields
            self.assertIsInstance(e,BridgeSectionEnvelope)
            self.assertTrue(e.contours and e.bottom_segments_mm)
            self.assertEqual(c.layout['brace'],'bottom_x')
            self.assertEqual(len(c.layout['rails']),f['rails'])
            w,h,g=f['span_mm'],f['height_mm'],f['gauge_mm']
            arm=(w-g)/2+abs(f['offset_mm'])+400
            np.testing.assert_allclose(c.z,[w/h,arm/g,abs(f['offset_mm'])/w,f['wind_pa']/300,
                max(f['left_barrier_mm'],f['right_barrier_mm'])/h,f['payload_kn']/f['wheel_kn']])
        self.assertEqual(len(ALL['C12'].envelope.bottom_segments_mm),5)
        self.assertEqual(len(BLIND_6[0].envelope.bottom_segments_mm),2)

    def test_refuse_ood(self):
        c=BLIND_6[-1]
        with self.assertRaises(ValueError):graph(vehicle(c,(0,8,6,5,5,8)),c)
        reply,_=ask(c.name,INTAKE[c.name])
        for word in ('拒绝','单层','非伸缩'):self.assertIn(word,reply['reply'])

    def test_clarification(self):
        reply,_=ask('B07_INCOMPLETE_BRIEF',B07_INCOMPLETE_BRIEF)
        self.assertNotRegex(reply['reply'],r'\d')
        for word in ('梁高','轨距'):self.assertIn(word,reply['reply'])

    def test_steel_lock(self):
        with self.assertRaises(ValueError):vehicle(ALL['C02'],(6,6,6,6,6,6))

class Physics(unittest.TestCase):
    def test_trial_agreement(self):
        for name,i in [('C02',1),('C10',3),('C12',6),('C16',7)]:
            c=ALL[name]
            for t in (6,12):
                v=vehicle(c,(i,t,8,5,6,8))
                r=eval_design(v,c)
                low=fs.evaluate(trial(v))
                np.testing.assert_allclose([r['axes'][0],max(r['stress']),r['peak']*1000,r['arm'],r['bay'],*r['frequencies']],
                   [low['mass_kg'],low['stress_mpa'],low['wheel_n'],low['arm_ratio'],low['bay_ratio'],*low['frequencies_hz']],rtol=0,atol=1.e-6)
        topology.cache_clear()

    def test_nonphysical_variation(self):
        self.assertFalse(has_mid('C02'))
        self.assertIn((0,8,12,5,5,8),identities(ALL['C02'],(0,8,6,5,5,8)))
        self.assertTrue(has_mid('C10'))

    def test_native_and_wlb(self):
        rows=[verify_native(j,True) for j in JOBS]
        self.assertEqual([t['status'] for t in rows],['FAIL','PASS','PASS','PASS'])
        self.assertGreater(rows[0]['stress_mpa'],235)
        self.assertEqual(rows[-1]['rails'],4)
        for t in rows:
            self.assertEqual(t['pending']+t['errors']+t['warnings'],0)
            self.assertGreater(t['archived'],0)
        for t in rows[1:]:
            self.assertLessEqual(t['stress_mpa'],235)
            self.assertEqual(t['dominant_in_band'],0)
            self.assertGreaterEqual(t['lambda1'],6)
        for job in JOBS[2:]:
            p=read(RUN/(job+'_screen.json'))
            raw=read(BASE/job/'verification.json')
            self.assertEqual(p['choice']['id'],seal(raw['design']))
            self.assertEqual(p['source'],BLIND_6[1].name)
            self.assertEqual(len(list(BASE.glob(job+'*'))),1)
        self.assertEqual(av.ac.status()['pending'],0)

    def test_causal_readback(self):
        reply,_=clarify_failure()
        self.assertEqual((reply['element'],reply['node'],reply['member']),(208,218,'root chord'))
        mem=Memory(read(DATA/'blind_sandbox.json'))
        self.assertEqual(mem.rules[0].alpha,2.5)
        for c in BLIND_6[::2][:2]:self.assertTrue(mem.recall(c)[1])

class Persistence(unittest.TestCase):
    def test_kernel(self):
        c=ALL['C01']
        rule=DesignRule('C02',c.z,{},1)
        self.assertEqual(rule.weight(c),.5)
        self.assertEqual(rule.weight(ALL['C02']),0)
        self.assertEqual(rule.weight(ALL['C16']),0)
        rule.update(True)
        self.assertEqual(rule.trust,.625)
        rule.update(False)
        self.assertEqual(rule.trust,.5)

    def test_immunity(self):
        record=immunity()
        self.assertEqual(seal(record),seal(read(DATA/'immunity.json')))
        self.assertEqual([r['trust'] for r in record['trace']],[.375,.3])
        self.assertTrue(record['trace'][-1]['archived'])

    def test_bad_prefix(self):
        self.assertFalse(Memory.load(TRACKS[2],1).rules)
        with TemporaryDirectory(dir=RUN) as name:
            with patch.object(bm,'DATA',Path(name)):
                m=Memory()
                m.history=[STREAM[0].name]
                m.rules.append(DesignRule(STREAM[1].name,STREAM[1].z,{},2))
                m.save(TRACKS[2],1)
                with self.assertRaises(ValueError):Memory.load(TRACKS[2],2)

    def test_calibration(self):
        bank=OnlineGPBank.load(DATA/'gp_9.json')
        self.assertEqual((len(bank.curve),len(bank.anchors)),(30,9))
        v=bank.anchors[-1]
        l,m,u=bank.predict(v['features'],v['python'])
        self.assertTrue(np.all((l<=m)&(m<=u)))
        with self.assertRaises(ValueError):bank.append(v)

class Campaign(unittest.TestCase):
    def test_all_budgets(self):
        self.assertEqual((len(arm_paths()),len(curve_paths())),(192,60))
        for p in arm_paths()+curve_paths():
            r=read(p)
            verify_budget(r)
            if 'k' in r:
                if r['arm']==TRACKS[0]:cold=r
                verify_prefix(r,cold)

    def test_exact_sign_flip(self):
        for x in ([0,0,0],[-1,1,3],[4,6,-7,0,-2],[1]*16):
            count=sum(abs(sum(a*b for a,b in zip(x,s)))>=abs(sum(x)) for s in itertools.product([-1,1],repeat=len(x)))
            self.assertEqual(two_sided(x),count/(2**len(x)))
        self.assertEqual(two_sided([1]*48),2/2**48)
        self.assertEqual(two_sided(list(range(1,49))),2/2**48)

    def test_locks(self):
        dialogs,_=dialogue()
        for d in dialogs:
            self.assertEqual(len(set(t['limit'] for t in d['options'])),3)
            self.assertEqual(d['initial'],0)
            self.assertLessEqual(d['hv_after'],d['hv_before'])
            self.assertGreaterEqual(len(d['after']),8)
            self.assertEqual(len(set(d['picks'].values())),4)
            for r in d['after']:
                v=vehicle(ALL[d['case']],r['code'])
                self.assertEqual(v.material_zoning,'all_steel')
                if d['unit']=='kg':self.assertEqual(v.portal_style,'vertical')

    def test_origin(self):
        tables=read(EVIDENCE)['tables']
        self.assertEqual(set(tables),set(FILES))
        for k in FILES:
            self.assertEqual(csv_bytes(tables[k]),(ORIGIN/(k+'.csv')).read_bytes())

    def test_seal(self):
        with patch.object(ll,'transmit',side_effect=AssertionError('network')):
            self.assertEqual(offline()['status'],'PASS')

if __name__=='__main__':
    unittest.main()
