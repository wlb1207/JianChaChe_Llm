"""Run the unchanged unified compiler and binary auditor with local job paths."""
from types import FunctionType
from .bridge_suite_22 import BLIND_6
from .receipts import *
from ..unified import ansys_verifier as av,fast_solver as fs,validation
from ..unified.genome import VehicleDesign,JointDetails
from ..mfg import run_mfg_v2_showcase as mfg
from ..p3.semantic_contract import obj
from ..ansys_compiler import sha

BASE=RUN/'ansys'

def bind(fn,**overrides):
    # Private globals for dependency injection. No process-wide monkey patches.
    return FunctionType(fn.__code__,dict(fn.__globals__,**overrides),fn.__name__,fn.__defaults__)

def before():
    c=BLIND_6[1]
    return VehicleDesign(c.fields,2,truss_depth_mm=1900,root_chord=(100,80,4),
        lower_tie=(60,50,4),bottom_bays='landing',ballast_layers=5)

def manufacture(job,c,v,live):
    l=v.layout(c.envelope)
    m=mfg.assembly(v,l)
    walk=mfg.walkability_gate(l,m)
    folder=RUN/'cad'/job
    package=obj(case=job,**{k:x for k,x in m.items() if k!='engineering_release'})
    if live:
        folder.mkdir(exist_ok=True,parents=True)
        put(folder/'parts.json',package)
    require(sha(folder/'parts.json')==seal(package),'CAD identity')
    occt=mfg.cad(folder,live)
    require(occt['internal_mm3']==occt['bridge_mm3']==0,'clash')
    links=mfg.contact(folder,live)
    items=mfg.check_cut(job,folder,m,occt,links)
    g=av.build(av.mesh(items,l['rails'],False),v,l,items,job,False,
               occt['step_sha256'],occt['cut_sha256'])
    return g,walk,occt

def native(job,c,v,live=False):
    g,walk,occt=manufacture(job,c,v,live)
    from types import SimpleNamespace
    prior=SimpleNamespace(**dict(vars(av.ac.prior),isolated_env=lambda p:dict(av.ac.prior.isolated_env(p),ANSYS_LOCK='ON')))
    ac=SimpleNamespace(**dict(vars(av.ac),prior=prior))
    solve=bind(av.solve,ac=ac,BASE=BASE,batch_folder=lambda k:BASE/k)
    audit=bind(av.audit,solve=solve,compile_model=lambda k:g)
    batch=audit(job,live)
    r=batch['result']
    low=fs.evaluate(g)
    pair=validation.anchor(g,r,low)
    try:
        validation.validate(g,r)
        result='PASS'
    except ValueError as e:
        result=str(e)
    record=dict(job=job,case=c.name,design=v.record(),walk=walk,step=occt,anchor=pair,
                native=batch,low=low,status=result,engineering_release=False)
    if live:
        put(BASE/job/'verification.json',record)
    print(job,result,r['stress_mpa'],r['tip_ratio'],r['lambda_cr'][0],flush=True)
    return record

if __name__=='__main__':
    native('REPAIR_BEFORE',BLIND_6[1],before(),True)

def repair(live=False):
    c=BLIND_6[1]
    raw=read(BASE/'REPAIR_BEFORE'/'verification.json')
    r=raw['native']['result']
    peak=max(t['peak'] for t in r['cases'])
    prompt=dict(task='诊断原生ANSYS失效，明确构件英文名、单元号、工况和机理，提出根弦杆、配重托梁、下横联与节点加固，兼顾模态。仅给JSON，diagnosis中文，root_chord从目录选择，其他字段采用配套升级件。不可断言已通过。',
        baseline=before().record(),peak=peak,case=r['cases'][peak[-1]]['case'],allowable_MPa=235,
        arm_ratio=r['tip_ratio'],frequencies=r['frequencies_hz'],empf=r['empf_pct'],
        forbidden='1.5-3 Hz if f1 or EMPF>=10%',root_options=[[180,80,16],[180,80,14],[160,80,14]],
        schema=dict(diagnosis='...',root_chord=[],lower_tie=[100,80,8],ballast_bearer=[140,100,8],
                    joint_details=dict(portal_diaphragm_mm=12,portal_cheek_doubler_mm=12),ballast_layers=3))
    answer,ref=ask('causal',prompt,live)
    target={k:answer[k] for k in prompt['schema'] if k!='diagnosis'}
    require(target['root_chord'] in prompt['root_options'] and all(target[k]==prompt['schema'][k] for k in target if k!='root_chord'),'incompatible repair')
    v=__import__('dataclasses').replace(before(),**target)
    print(answer,ref,flush=True)
    return native('REPAIR_AFTER',c,v,live)


def clarify_failure(live=False):
    old=read(RUN/'receipts/causal_fb45e5c8ab7f8f545d1d.json')
    r=read(BASE/'REPAIR_BEFORE/verification.json')['native']['result']
    s,i,j,k,t=max(x['peak'] for x in r['cases'])
    return ask('diagnosis_review',dict(previous=json.loads(ll.strip_fence(old['raw'])),
        labeled=dict(stress_MPa=s,element=i,node=j,member=k,case_index=t,load_case=r['cases'][t]['case']),
        task='前次混淆节点号和单元号。请按字段更正并说明联合修复机理。仅输出JSON含element整数、node整数、member英文及diagnosis中文。'),live)

