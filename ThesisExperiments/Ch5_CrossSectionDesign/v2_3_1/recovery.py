"""No policy tuning: correct physical storage and reuse only identical requests."""
from copy import deepcopy
import json
from pathlib import Path
import time
import threading

from llm_closed_loop_engine import _extract_json_obj
from v2_3.common import digest
from v2_3.physics_cache import PhysicsCache,RUNS_ROOT


class EDrivePhysicsCache(PhysicsCache):
    def __init__(self,experiment_output,allow_live=True):
        # Verification macros, solver files and temporary directories all stay E:.
        solver_output=RUNS_ROOT/'fair_repair_v2_3_1'/Path(experiment_output).name
        if not str(solver_output).upper().startswith('E:'):
            raise ValueError('Solver storage must be on E drive')
        solver_output.mkdir(parents=True,exist_ok=False)
        super().__init__(solver_output,allow_live)
        self.experiment_output=Path(experiment_output)


class ExactRequestMemo:
    """Reuse the first recorded draw only when the entire request is identical.

    Previous model errors are not discarded or retried to improve scores. A
    missing observation after a physical tool failure requires a fresh decision.
    Neither answer labels nor success status is used to choose a response.
    """
    def __init__(self,previous,live_callable):
        self.previous=Path(previous);self.live=live_callable;self.lock=threading.RLock()
        self.entries={};self.hits=0;self.fresh=0;self.failure_hits=0
        completed=self.previous/'fair_comparison_results_v2_3.json'
        if not completed.exists():raise ValueError('Previous trial must finish before exact-request recovery')
        metas={}
        for path in (self.previous/'arms').rglob('result.json'):
            result=json.loads(path.read_text(encoding='utf-8'))
            for dec in result.get('decisions',[]):
                if dec.get('meta',{}).get('request_sha256'):metas[dec['meta']['request_sha256']]=dec['meta']
        for request in sorted((self.previous/'arms').rglob('*.request.json')):
            body=json.loads(request.read_text(encoding='utf-8'));key=digest(body)
            response=request.with_name(request.name.replace('.request.json','.response.json'))
            self.entries.setdefault(key,{'request_path':request,'response_path':response if response.exists() else None,
                                         'body':body,'original_meta':metas.get(key,{})})

    @staticmethod
    def body(model,prompt,obs):
        return {'model':model,'messages':[{'role':'system','content':prompt},{'role':'user','content':json.dumps(obs,ensure_ascii=False)}],
                'temperature':0.,'max_tokens':1100,'response_format':{'type':'json_object'}}

    def __call__(self,model,prompt,obs,save_to):
        # resolve_provider preserves the actual configured alias without logging keys.
        from run_step2_independent_benchmark import resolve_provider
        _,resolved,_=resolve_provider(model)
        body=self.body(resolved,prompt,obs);key=digest(body)
        with self.lock:entry=self.entries.get(key)
        if entry is None:
            result,meta=self.live(model,prompt,obs,save_to)
            meta['decision_source']='fresh_model_request'
            with self.lock:self.fresh+=1
            return result,meta
        if entry['body']!=body:raise AssertionError('Hash/body mismatch in request memo')
        save_to.with_suffix('.request.json').write_text(json.dumps(body,ensure_ascii=False,indent=2),encoding='utf-8')
        if entry['response_path'] is None:
            with self.lock:self.failure_hits+=1
            raise RuntimeError('MODEL_PREVIOUS_REQUEST_FAILURE_REPLAYED')
        envelope=json.loads(entry['response_path'].read_text(encoding='utf-8'))
        save_to.with_suffix('.response.json').write_text(json.dumps(envelope,ensure_ascii=False,indent=2),encoding='utf-8')
        raw=(envelope['choices'][0]['message'].get('content') or '').strip()
        parsed=_extract_json_obj(raw)
        meta=deepcopy(entry['original_meta'])
        meta.update({'requested_model':model,'served_model':envelope.get('model'),'usage':envelope.get('usage',{}),
                     'raw_content':raw,'request_sha256':key,'observation_sha256':digest(obs),'system_prompt_sha256':digest(prompt),
                     'decision_source':'exact_request_replay','replayed_request_path':str(entry['request_path']),
                     'original_inference_latency_s':entry['original_meta'].get('latency_total_s'),'latency_total_s':0.,'new_inference_usage':{}})
        with self.lock:self.hits+=1
        return parsed,meta

    def ledger(self):
        with self.lock:return {'exact_replayed_decisions':self.hits,'fresh_successful_decisions':self.fresh,
                              'previous_request_failures_retained':self.failure_hits,'previous_request_count':len(self.entries),
                              'selection_rule':'entire request body hash and equality; no score-based selection'}
