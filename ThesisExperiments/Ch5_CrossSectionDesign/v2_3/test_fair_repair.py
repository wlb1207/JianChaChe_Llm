from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from llm_closed_loop_engine import load_leak_free_catalog
from v2_3.common import (check_proposal,corrected_rule,decision,geometry_feedback,
                        observation,sanitize_task,system_prompt)
from envelope_solver_v2 import BridgeCrossSectionInput


class FairRepairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks=json.loads((ROOT/'step2_independent_eval_protocol_v2.json').read_text(encoding='utf-8'))['suite_b_tasks']
        cls.catalog=load_leak_free_catalog()

    def obs(self,index=1,current=None,visited=None):
        task=sanitize_task(self.tasks[index]);current=current or (task['initial_n1'],task['initial_n2'],'S0')
        g=geometry_feedback(BridgeCrossSectionInput(**task['bridge']),*current[:2],self.catalog[0])
        return observation(task,current,g,[],[],visited or {current},None,[],self.catalog)

    def test_answer_key_is_not_policy_input(self):
        task=sanitize_task(self.tasks[4])
        self.assertNotIn('expected_outcome',task)
        self.assertNotIn('v2_feasible_layouts',task)
        self.assertNotIn('expected_fault_layer',task)

    def test_catalog_does_not_leak_benchmark_mechanics(self):
        text=json.dumps(self.catalog)
        for forbidden in ['benchmark_4_6_25kN','lc2_uytip_mm','overall_pass','delta_mass_kg']:
            self.assertNotIn(forbidden,text)

    def test_free_web_coverage_shrinks_n1_before_n2(self):
        obs=self.obs(current=(5,6,'S0'))
        obs['current_v2_geometry_diagnostic']['violations']=[{'code':'INSPECTION_UNREACHABLE'}]
        obs['current_v2_geometry_diagnostic']['geometry_pass']=False
        d=corrected_rule(obs)
        self.assertEqual((d['n1'],d['n2']),(4,6))

    def test_deck_below_tower_interval_shortens_n2(self):
        obs=self.obs(index=9,current=(3,5,'S0'))
        g=obs['current_v2_geometry_diagnostic'];g['geometry_pass']=False
        g['violations']=[{'code':'TOWER_EDGE_MISALIGNED'}]
        g['tower_vertical_envelope_y_mm']=[5000,8000];g['deck_top_y_mm']=4700
        d=corrected_rule(obs)
        self.assertEqual((d['n1'],d['n2']),(3,4))

    def test_hard_mass_conflict_can_reopen_layout(self):
        obs=self.obs(index=9,current=(3,5,'S0'));obs['layout_locked_after_geometry']=None
        obs['evaluated_apdl_history']=[{'n1':3,'n2':5,'spec_id':'S0','feasible':False,'mass_kg':5044.}]
        d=corrected_rule(obs)
        self.assertEqual((d['action'],d['n1'],d['n2']),('PROPOSE_LAYOUT',3,4))

    def test_deck_above_tower_interval_extends_n2(self):
        obs=self.obs(index=0,current=(4,4,'S0'));g=obs['current_v2_geometry_diagnostic']
        g['violations']=[{'code':'TOWER_EDGE_MISALIGNED'}];g['geometry_pass']=False
        g['tower_vertical_envelope_y_mm']=[0,1000];g['deck_top_y_mm']=2000
        d=corrected_rule(obs);self.assertEqual((d['n1'],d['n2']),(4,5))

    def test_fixed_rail_cannot_be_changed_by_either_method(self):
        task=sanitize_task(self.tasks[0]);proposal=decision('PROPOSE_LAYOUT','LAYOUT_LAYER',3,5,'S0')
        self.assertEqual(check_proposal(task,(4,4,'S0'),proposal,set(),None,self.catalog),'FIXED_RAIL_MUTATED')

    def test_fallback_never_returns_a_visited_full_candidate(self):
        obs=self.obs(current=(5,6,'S0'));visited={(5,6,'S0'),(4,6,'S0'),(5,5,'S0'),(5,7,'S0')}
        obs['visited_full_candidates']=[list(v) for v in visited]
        d=corrected_rule(obs)
        self.assertNotIn((d['n1'],d['n2'],d['spec_id']),visited)

    def test_no_remaining_geometry_candidates_stops_instead_of_looping(self):
        obs=self.obs();obs['visited_full_candidates']=[[i,j,'S0'] for i in range(2,8) for j in range(3,8)]
        self.assertEqual(corrected_rule(obs)['action'],'STOP_SEARCH')

    def test_repeat_guard_does_not_confuse_section_change_with_repeat(self):
        task=sanitize_task(self.tasks[0]);visited={(4,5,'S0')}
        self.assertIsNone(check_proposal(task,(4,5,'S0'),decision('PROPOSE_SPEC','MEMBER_SECTION_LAYER',4,5,'S1'),visited,(4,5),self.catalog))
        self.assertEqual(check_proposal(task,(4,5,'S0'),decision('PROPOSE_SPEC','MEMBER_SECTION_LAYER',4,5,'S0'),visited,(4,5),self.catalog),'REPEATED_CANDIDATE')

    def test_layout_stays_locked_after_geometry(self):
        task=sanitize_task(self.tasks[4]);d=decision('PROPOSE_LAYOUT','LAYOUT_LAYER',4,7,'S0')
        self.assertEqual(check_proposal(task,(4,6,'S2'),d,{(4,6,'S2')},(4,6),self.catalog),'LAYOUT_LOCKED_AFTER_GEOMETRY')

    def test_no_false_hard_mass_waiver(self):
        task=sanitize_task(self.tasks[4]);d=decision('ACCEPT','NONE',4,6,'S4',waiver=True)
        self.assertEqual(check_proposal(task,(4,6,'S4'),d,set(),(4,6),self.catalog),'UNAUTHORIZED_HARD_MASS_WAIVER')

    def test_budget_exhaustion_does_not_declare_infeasible(self):
        obs=self.obs(index=4);obs['remaining_budget_apdl']=0
        self.assertEqual(corrected_rule(obs)['action'],'STOP_SEARCH')

    def test_measured_failure_cannot_be_accepted_using_nominal_pass(self):
        obs=self.obs(index=2,current=(4,6,'S1'));obs['layout_locked_after_geometry']=[4,6]
        obs['evaluated_apdl_history']=[{'n1':4,'n2':6,'spec_id':'S0','feasible':False,'nominal_pass':True,'measured_pass':False,'mass_kg':5800}]
        self.assertNotEqual(corrected_rule(obs)['action'],'ACCEPT')

    def test_shared_prompt_contains_both_direction_rules_and_gates(self):
        text=system_prompt(self.catalog)
        self.assertIn('应减小 N1',text)
        self.assertIn('桥面低于区间时减小N2',text)
        self.assertIn('不重复提议',text)

    def test_input_and_feedback_not_mutated(self):
        obs=self.obs();before=deepcopy(obs);corrected_rule(obs);self.assertEqual(obs,before)

    def test_tool_failure_preserves_completed_evaluations(self):
        from v2_3.runner import run_task
        class Physics:
            calls=0
            def evaluate(self,*args):
                self.calls+=1
                if self.calls>2:raise RuntimeError('test-only missing evidence')
                return {'mass_suspended_kg':5500.,'overall_pass':False,'lc2_uytip_mm':30.,'lim_cant_brep_mm':20.,
                        'violations':['test stiffness failure'],'evidence_provenance':{}}
        def policy(obs):
            if obs['current_state']['n2']==4:return decision('PROPOSE_LAYOUT','LAYOUT_LAYER',4,5,'S0')
            return decision('PROPOSE_SPEC','MEMBER_SECTION_LAYER',4,5,'S1')
        with tempfile.TemporaryDirectory() as temp:
            result=run_task('test',sanitize_task(self.tasks[0]),self.catalog,'test',Physics(),Path(temp)/'case','test',policy)
        self.assertEqual(result['status'],'TOOL_EXECUTION_ERROR')
        self.assertEqual(result['candidate_evaluations'],1)
        self.assertEqual(result['physical_candidate_attempts'],2)


if __name__=='__main__':unittest.main(verbosity=2)
