"""Experiment B isolates recipe transfer under a common sensitivity search."""
from .optimizer import *
from .bayesian_memory import DesignRule,FailureAntiPattern,prescription,STREAM,OnlineGPBank
from dataclasses import asdict

TRACKS=['Amnesic_Cold','Ungated_FlatRecipe','Bayesian_Evolving_Chief']

def rank_key(c,row):
    return (not row['feasible'],row['cv'],np.mean(np.asarray(row['axes'])/reference(c)))

def learn(c,k,m,result,cold,flat):
    rows=result['rows']
    success=front(rows)
    updates=[]
    if not flat:
        for t in result['transfer']:
            rule=next(r for r in m.rules if r.source==t['source'])
            probe=rows[t['index']]
            # Replace just this slot in the cold prefix, holding all others fixed.
            n=t['index']+1
            ref=cold['rows'][:n]
            delta=hv(c,ref[:-1]+[probe])-hv(c,ref)
            old=rule.trust
            if not probe['feasible'] or delta<0:rule.update(False)
            elif delta>0:rule.update(True)
            updates.append(dict(source=rule.source,before=old,after=rule.trust,delta=delta,feasible=probe['feasible']))
    if success:
        champion=min(success,key=lambda r:rank_key(c,r))
        recipe=prescription(vehicle(c,champion['code']))
        m.rules.append(DesignRule(c.name,list(c.z),recipe,k,list(champion['code'])))
        if not flat:
            fails=[r for r in rows if not r['feasible']]
            if fails:
                err=max(fails,key=lambda r:r['cv'])
                m.failures.append(FailureAntiPattern(c.name,list(c.z),k,
                    dict(code=err['code'],violations=err['violations'],critical=err['critical']),
                    dict(code=champion['code'],proof=champion['id'])))
    m.history.append(c.name)
    return updates

def sequential(k):
    import concurrent.futures as cf
    from contextlib import ExitStack
    c=STREAM[k-1]
    (RUN/'sequential').mkdir(exist_ok=True)
    memories={t:Memory.load(t,k) for t in TRACKS}
    with ExitStack() as stack:
        # Lanes share only a deterministic physical function within this bridge.
        lanes=[stack.enter_context(cf.ProcessPoolExecutor(1)) for _ in range(4)]
        sched=stack.enter_context(cf.ThreadPoolExecutor(3))
        def submit(fn,code):
            return lanes[code[0]%len(lanes)].submit(fn,c.name,code)
        results={t:sched.submit(optimize,c,t,19,memories[t],t==TRACKS[1],False,submit)
                 for t in TRACKS}
        for task in results.values():task.result()
    for track in TRACKS:
        path=RUN/'sequential'/f'SEQ_{k:02}_{track}.json'
        if path.exists():
            if track==TRACKS[0]:cold=read(path)
            continue
        m=memories[track]
        before=m.snapshot()
        flat=track==TRACKS[1]
        result=results[track].result()
        updates=[]
        if track==TRACKS[0]:cold=result
        else:
            updates=learn(c,k,m,result,cold,flat)
            m.save(track,k)
        delta=result['checkpoints'][2]['hv']-cold['checkpoints'][2]['hv']
        result.update(k=k,prefix=before['history'][:k-1],updates=updates,
            active=sum(not r.archived for r in m.rules),promoted=sum(r.trust>.5 for r in m.rules),
            archived=sum(r.archived for r in m.rules),failures=len(m.failures),
            positive=int(delta>1e-12),adverse=int(delta< -1e-12))
        put(path,result)
        print(k,c.name,track,result['checkpoints'][-1],flush=True)

if __name__=='__main__':
    import subprocess,sys
    if len(sys.argv)>1:
        assert sys.argv[1]=='--bridge'
        sequential(int(sys.argv[2]))
    else:
        for k in range(1,21):
            if all((RUN/'sequential'/f'SEQ_{k:02}_{t}.json').exists() for t in TRACKS):continue
            subprocess.run([sys.executable,'-B','-X','utf8','-m',__spec__.name,'--bridge',str(k)],check=True)

