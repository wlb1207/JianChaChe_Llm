"""Blind evaluation sandbox. Never a training input to A or B."""
from .sequential_and_codesign import *
from .native import BASE,BLIND_6,native,clarify_failure

def writeback():
    a,b=[read(BASE/j/'verification.json') for j in ('REPAIR_BEFORE','REPAIR_AFTER')]
    require(a['status']=='nominal stress' and b['status']=='PASS','joint repair')
    c=BLIND_6[1]
    diagnosis,receipt=clarify_failure()
    r=a['native']['result']
    peak=max(t['peak'] for t in r['cases'])
    require([diagnosis[k] for k in ['element','node','member']]==peak[1:4],'member')
    rule=DesignRule(c.name,c.z,prescription(VehicleDesign(**b['design'])),1)
    rule.update(True)
    failure=FailureAntiPattern(c.name,c.z,1,dict(root_chord=a['design']['root_chord'],
        peak=peak,diagnosis=diagnosis,receipt=receipt),
        dict(reject_root_wall_at_most=4,repair=b['design']['root_chord'],proof=b['anchor']['audit_sha256']),radius=2.5)
    mem=Memory()
    mem.rules.append(rule)
    mem.failures.append(failure)
    put(DATA/'blind_sandbox.json',mem.snapshot())

def transfer(c):
    m=Memory(read(DATA/'blind_sandbox.json'))
    rules,patterns=m.recall(c)
    require(patterns,'outside failure domain')
    minimum=max(p.action['reject_root_wall_at_most'] for p in patterns)
    candidates=[]
    for k in ([5,1,0,4,2] if c.fields['rails']==2 else [0,3,5,4]):
        for t in [4,6,8,10,12,14,16]:
            if t<=minimum:continue
            code=(k,t,6,5,5,8)
            if k==5:code=(k,t,6,4,4,6)
            row=evaluate_code(c.name,code)
            candidates.append(row)
        stable=[x for x in candidates if x['feasible'] and x['margin']>.06 and max(x['stress'])<202 and x['arm']<.88]
        if stable:break
    choice=min(stable,key=lambda x:x['axes'][0])
    v=vehicle(c,choice['code'])
    put(RUN/(c.name+'_screen.json'),dict(candidates=candidates,choice=choice,
        source=patterns[0].source,minimum_exclusive=minimum,engineering_release=False))
    print(c.name,choice['code'],choice['margin'],choice['k_work'],flush=True)
    return native(c.name,c,v,True)

def bank():
    gp=OnlineGPBank()
    gp.save()
    for job in ('REPAIR_BEFORE','REPAIR_AFTER',BLIND_6[0].name,BLIND_6[2].name):
        p=BASE/job/'verification.json'
        if not p.exists():break
        gp.append(read(p)['anchor'])
        gp.save()

if __name__=='__main__':
    import sys
    if len(sys.argv)==1:writeback()
    else:transfer(BLIND_6[int(sys.argv[1])])
    bank()
