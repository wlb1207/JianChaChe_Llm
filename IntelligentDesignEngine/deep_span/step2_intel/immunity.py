from .bayesian_memory import *
from .coop_chief_engine import vehicle,eval_design

def immunity():
    c=ALL['C11']
    code=(7,4,4,4,4,6)
    poison=DesignRule('C11',c.z,prescription(vehicle(c,code)),1,list(code))
    healthy=DesignRule('C11',c.z,prescription(vehicle(c,(3,16,6,5,5,8))),1,alpha=2,beta=1)
    m=Memory()
    m.rules=[healthy,poison]
    fingerprint=seal(asdict(healthy))
    trace=[]
    for name in ('C09','C10'):
        target=ALL[name]
        require(any(r is poison for w,r in m.recall(target)[0]),'poison not retrieved')
        row=eval_design(vehicle(target,code),target)
        require(not row['feasible'] and row['violations'],'corrupted recipe feasible')
        poison.update(row['feasible'])
        trace.append(dict(target=name,result=row,alpha=poison.alpha,beta=poison.beta,
                          trust=poison.trust,archived=poison.archived))
    require(poison.archived and poison.trust<.35 and fingerprint==seal(asdict(healthy))
            and [r for w,r in m.recall(ALL['C10'])[0]]==[healthy],'immunity')
    return dict(trace=trace,memory=m.snapshot(),healthy_sha256=fingerprint,engineering_release=False)

if __name__=='__main__':
    r=immunity()
    put(DATA/'immunity.json',r)
    print([(e['target'],e['result']['violations'],e['trust']) for e in r['trace']])
