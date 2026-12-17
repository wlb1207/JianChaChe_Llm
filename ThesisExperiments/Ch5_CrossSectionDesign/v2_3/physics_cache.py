"""Shared immutable FEA cache, verified by full params, macro bytes and metrics.

Cache inventories stay private to the tool. A hit still consumes one candidate
budget in the controller. Missing entries may be solved once, in a fresh folder;
no existing audit, macro or native model is overwritten.
"""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import tempfile
import threading

from build_parametric_apdl import (ApdlDesignParams,generate_apdl_macro,
                                  evaluate_apdl_metrics,run_parametric_apdl)
from llm_closed_loop_engine import summarize_apdl_audit

RUNS_ROOT=Path('E:/ANSYS_APDL_Workspace/runs')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def expected_params(n1,n2,spec,load_kn,measured):
    return ApdlDesignParams(n1=n1,n2=n2,upper_b=spec['chord_b_mm'],upper_h=spec['chord_h_mm'],upper_t=spec['chord_t_mm'],
        lower_b=spec['chord_b_mm'],lower_h=spec['chord_h_mm'],lower_t=spec['chord_t_mm'],
        web_t=spec['web_t_mm'],col70_t=spec['col70_t_mm'],live_total_n=load_kn*1000,
        do_modal=1,modal_prestress=1,do_fatigue=1,measured_web_override=measured).resolved()


def param_key(params):
    return json.dumps(asdict(params),sort_keys=True,separators=(',',':'))


class PhysicsCache:
    def __init__(self,output,allow_live=True):
        self.output=Path(output);self.allow_live=allow_live;self.lock=threading.RLock()
        self.index={};self.verified={};self.used={};self.failures=[]
        self.new_solves=0;self.cache_reads=0;self.indexed=0
        for path in sorted(RUNS_ROOT.rglob('apdl_audit.json')):
            try:
                data=json.loads(path.read_text(encoding='utf-8'))
                if not data.get('ok') or data.get('ansys_errors')!=0 or data.get('ansys_warnings')!=0:continue
                key=json.dumps(data['params'],sort_keys=True,separators=(',',':'))
                self.index.setdefault(key,[]).append(path);self.indexed+=1
            except (OSError,KeyError,ValueError):continue

    def _validate(self,path,params,macro_sha):
        data=json.loads(path.read_text(encoding='utf-8'))
        if data.get('params')!=asdict(params) or not data.get('ok') or data.get('ansys_errors')!=0 or data.get('ansys_warnings')!=0:return None
        macro=Path(data['meta']['mac_path'])
        if sha(macro)!=macro_sha:return None
        recomputed=evaluate_apdl_metrics(data['metrics'],params)
        if recomputed!=data['audit']:return None
        return data,{'audit_path':str(path),'audit_sha256':sha(path),'macro_path':str(macro),'macro_sha256':macro_sha,
                     'parameters_match':True,'metrics_recomputed_match':True}

    def evaluate(self,n1,n2,spec,load_kn,measured):
        params=expected_params(n1,n2,spec,load_kn,measured);key=param_key(params)
        with self.lock:
            if key in self.verified:
                data,provenance=self.verified[key];source='verified_shared_cache';self.cache_reads+=1
            else:
                scratch=self.output/'macro_verification';scratch.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=scratch) as temp:
                    expected=Path(temp)/'expected.mac';generate_apdl_macro(params,expected);expected_sha=sha(expected)
                hit=None
                for path in self.index.get(key,[]):
                    try:hit=self._validate(path,params,expected_sha)
                    except (OSError,KeyError,ValueError):hit=None
                    if hit:break
                if hit:
                    data,provenance=hit;source='verified_shared_cache';self.cache_reads+=1
                else:
                    if not self.allow_live:raise RuntimeError('CACHE_MISS:'+hashlib.sha256(key.encode()).hexdigest()[:16])
                    folder=self.output/'new_ansys_runs'/hashlib.sha256(key.encode()).hexdigest()[:20]
                    if folder.exists():raise RuntimeError('Refusing to overwrite a solver directory')
                    folder.mkdir(parents=True)
                    from solver_execution_lock import solver_execution_lock
                    print(f'[ANSYS CACHE MISS] ({n1},{n2}) {spec["spec_id"]} load={load_kn} measured={measured}',flush=True)
                    with solver_execution_lock(RUNS_ROOT):
                        run_parametric_apdl(params,folder,jobname='jfair')
                    hit=self._validate(folder/'apdl_audit.json',params,expected_sha)
                    if not hit:raise RuntimeError('New solver evidence failed verification: '+str(folder))
                    data,provenance=hit;source='live_ansys_18_0';self.new_solves+=1
                self.verified[key]=(data,provenance)
            self.used[provenance['audit_path']]=provenance
            result=summarize_apdl_audit(data,provenance['audit_path'],source,measured)
            result['evidence_provenance']=provenance
            return result

    def ledger(self):
        with self.lock:
            unchanged=all(sha(r['audit_path'])==r['audit_sha256'] and sha(r['macro_path'])==r['macro_sha256'] for r in self.used.values())
            return {'indexed_existing_audits':self.indexed,'new_solver_calls':self.new_solves,'cache_reads':self.cache_reads,
                    'unique_verified_physical_inputs':len(self.verified),'used_evidence_unchanged':unchanged,
                    'used_evidence':list(self.used.values())}
