import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from v2_3_1.recovery import EDrivePhysicsCache,ExactRequestMemo


class RecoveryTests(unittest.TestCase):
    def make(self,root,response=True):
        previous=root/'previous';case=previous/'arms'/'model'/'case';case.mkdir(parents=True)
        (previous/'fair_comparison_results_v2_3.json').write_text('{}',encoding='utf-8')
        body=ExactRequestMemo.body('model','prompt',{'current':1})
        (case/'turn_00.request.json').write_text(json.dumps(body),encoding='utf-8')
        if response:
            raw={'model':'model','choices':[{'message':{'content':'{"action":"STOP_SEARCH"}'}}],'usage':{'total_tokens':10}}
            (case/'turn_00.response.json').write_text(json.dumps(raw),encoding='utf-8')
        return previous

    @patch('run_step2_independent_benchmark.resolve_provider',return_value=('unused','model','hidden'))
    def test_only_identical_full_requests_are_replayed(self,provider):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);previous=self.make(root);calls=[]
            def live(*args):calls.append(args);return {'action':'ACCEPT'},{'usage':{}}
            memo=ExactRequestMemo(previous,live)
            parsed,meta=memo('model','prompt',{'current':1},root/'same')
            self.assertEqual(parsed['action'],'STOP_SEARCH')
            self.assertEqual(meta['decision_source'],'exact_request_replay')
            self.assertEqual(meta['new_inference_usage'],{})
            self.assertFalse(calls)
            memo('model','prompt',{'current':2},root/'changed')
            self.assertEqual(len(calls),1)

    @patch('run_step2_independent_benchmark.resolve_provider',return_value=('unused','model','hidden'))
    def test_previous_failure_is_not_retried_or_replaced_by_success(self,provider):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);previous=self.make(root,response=False);calls=[]
            memo=ExactRequestMemo(previous,lambda *args:calls.append(args))
            with self.assertRaisesRegex(RuntimeError,'FAILURE_REPLAYED'):
                memo('model','prompt',{'current':1},root/'failure')
            self.assertFalse(calls)

    def test_incomplete_trial_is_not_used_as_response_library(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):ExactRequestMemo(Path(temp),lambda *args:None)

    def test_all_macro_and_solver_storage_moves_to_e_drive(self):
        with patch('pathlib.Path.mkdir'),patch('v2_3.physics_cache.PhysicsCache.__init__',return_value=None) as parent:
            EDrivePhysicsCache(Path('C:/report_location/unique_experiment'))
            storage=parent.call_args.args[0]
            self.assertTrue(str(storage).upper().startswith('E:'))
            self.assertIn('fair_repair_v2_3_1',str(storage))


if __name__=='__main__':unittest.main(verbosity=2)
