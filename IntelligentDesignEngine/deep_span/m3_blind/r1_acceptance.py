"""Run the requested acceptance commands sequentially and publish their measured receipts.

The process never calls a live model, starts a native job or writes a study
input. Each report binds the command, exit code, UTC interval, terminal
output digest, test inventory and source evidence read from disk.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from . import ROOT, RUN, DOC, EVIDENCE, ac, require
from ..m2_core.t3_artifacts import put, publish

PYTHON = Path(r'E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe')
UV = Path(r'E:\python3.12.0\Scripts\uv.exe')
MODULES = ('m1_physics','m2_core','m3_blind')
TESTS = ['IntelligentDesignEngine/tests/test_'+name+'.py' for name in
         ('m1_physics','m1_governance','m2_vision','m2_core','m3_blind')]
M1 = ROOT/'docs/deep_span_m1_physics_evidence.json'
M2 = ROOT/'docs/deep_span_m2_core_evidence.json'
M1_RAW = '7d045bf75761fffa38c9181ad4dcf30a3948d1b208f03d4d10bd21df0e9b24d4'
M1_DIGEST = '4b981800837572a960ea12020b167280fca825bccd0b37932b8ee7a72fb43a38'


def now():
    return datetime.now(timezone.utc).isoformat()



def read_git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT).decode('utf-8',errors='strict').strip()


def workspace():
    require(Path.cwd()==ROOT==Path(read_git('rev-parse','--show-toplevel')), 'wrong workspace')
    require(not read_git('diff','--stat') and not read_git('diff','--cached','--stat')
            and not read_git('status','--short','--untracked-files=no'), 'tracked changes')
    require(ac.sha(M1)==M1_RAW and ac.read(M1)['sha256']==M1_DIGEST, 'T1-R2 drift')
    return dict(root=str(ROOT),branch=read_git('branch','--show-current'),head=read_git('rev-parse','HEAD'),
                evidence_raw={p.name:ac.sha(p) for p in (M1,M2,EVIDENCE)},
                tests={path:ac.sha(ROOT/path) for path in TESTS},
                tracked_diff=read_git('diff','--stat'),cached_diff=read_git('diff','--cached','--stat'),
                engineering_release=False)


def commands():
    for key in MODULES:
        yield key,[str(PYTHON),'-B','-X','utf8','-m',
                   'IntelligentDesignEngine.deep_span.'+key+'.run_'+key+'_verify','--offline']
    yield 'pytest',[str(UV),'run','--python',str(PYTHON),'--with','pytest','--no-project',
                    'python','-m','pytest',*TESTS,'-v']
    yield 'WLB',[str(PYTHON),'-I','-B','-S','-X','utf8',r'.\LlmWpfPrototype\Research\Storage\archive_results.py','--status']


def execute(label,argv,env):
    """Log digests and test names only. Do not store environment variables or failure dumps."""
    started=now()
    t0=time.perf_counter()
    print('starting',label,started,flush=True)
    process=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,cwd=ROOT,env=env)
    digest=hashlib.sha256()
    suite=Counter()
    passed=[]
    result={}
    tail=[]
    for raw in process.stdout:
        digest.update(raw)
        line=raw.decode('utf-8',errors='replace').strip()
        if line.startswith('{'):
            try:
                result=json.loads(line)
            except json.JSONDecodeError:
                pass
        if label=='pytest':
            case=re.match(r'^.*?(test_[a-zA-Z_0-9]+\.py)::(.+?)\s+PASSED(?:\s|$)',line)
            if case:
                suite[case[1]]+=1
                passed.append(case[1]+'::'+case[2])
            if re.search(r'\d+ passed',line) and ' in ' in line:
                result=dict(summary=line.strip('= '),suite_counts=dict(suite),
                            passed_cases=passed,test_count=len(passed),engineering_release=False)
            if case and len(passed)%20==0:
                print('passed tests',len(passed),flush=True)
        if line.startswith(('Verified trials','Re-extracting stored native files','Binary and archive readback complete')):
            print(line,flush=True)
        if 'FAILED' in line or 'ERROR ' in line or line.startswith(('ValueError:','AssertionError:','TypeError:')):
            tail.append(line[:240])
    exit_code=process.wait()
    elapsed=time.perf_counter()-t0
    if exit_code!=0:
        for line in tail[-5:]:
            if not re.search(r'key|auth|token|bearer|secret|sk-',line,re.I):
                print(line,flush=True)
    print('finished',label,'exit',exit_code,'seconds',round(elapsed,2),
          result.get('status',result.get('summary',result.get('pending'))),flush=True)
    return dict(name=label,argv=argv,start_utc=started,end_utc=now(),elapsed_s=elapsed,
                exit_code=exit_code,output_sha256=digest.hexdigest(),observed=result,
                engineering_release=False)


def validate(receipt):
    for run,(name,command) in zip(receipt['runs'],commands(),strict=True):
        require(name==run['name'] and command==run['argv'] and run['exit_code']==0,'failed check '+name)
        measured=run['observed']
        if name in MODULES:
            require(measured['status']=='PASS' and measured['engineering_release'] is False,
                    'offline failure '+name)
            expected={k:v for k,v in zip(MODULES,(M1,M2,EVIDENCE))}[name]
            require(measured['sha256']==ac.read(expected)['sha256'],'verifier differs from evidence')
        elif name=='pytest':
            n=measured['test_count']
            require(re.fullmatch(str(n)+r' passed in [\d.]+s(?: \(.+\))?',measured['summary'])
                    and set(measured['suite_counts'])=={Path(p).name for p in TESTS}
                    and sum(measured['suite_counts'].values())==n==len(set(measured['passed_cases']))
                    and 'test_m3_blind.py::test_double_seal_and_preregistration' in measured['passed_cases'],
                    'incomplete pytest evidence')
        else:
            require(measured['pending']==0 and measured['wlb'] and Path(measured['runs'])==RUN.parent,'WLB pending')
    require(receipt['before']==receipt['after']==workspace() and receipt['runner_sha256']==ac.sha(Path(__file__)),
            'acceptance source or tracked changes')


def main():
    before=workspace()
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8',
             PYTEST_ADDOPTS='-p no:cacheprovider')
    started=now()
    root=RUN/'acceptance'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    require(root.resolve()==root and not root.exists(),'fresh acceptance target')
    tmp=root/'tmp'
    tmp.mkdir(parents=True)
    env.update(TEMP=str(tmp),TMP=str(tmp))
    runs=[]
    for name,argv in commands():
        row=execute(name,argv,env)
        put(RUN,root/(name+'.json'),row)
        runs.append(row)
    receipt=dict(engineering_release=False,before=before,after=workspace(),started_utc=started,
                 finished_utc=now(),runs=runs,root=str(root),runner_sha256=ac.sha(Path(__file__)),
                 blas_threads_overridden_by_runner=False)
    validate(receipt)
    receipt['status']='PASS'
    receipt['sha256']=ac.seal(receipt)
    put(RUN,root/'acceptance.json',receipt)
    publish(RUN,DOC/'acceptance.json',receipt)
    require(ac.sha(root/'acceptance.json')==ac.sha(DOC/'acceptance.json'),'acceptance readback')
    print(json.dumps(dict(status=receipt['status'],tests=runs[-2]['observed']['test_count'],
                          pending=runs[-1]['observed']['pending'],sha256=receipt['sha256'],
                          engineering_release=False)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--verify',required=True,action='store_true')
    parser.parse_args()
    main()
