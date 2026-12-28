"""Frozen paired search. Workers only return independent traces, parent is sole trace writer."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import random
import sys
import time
import traceback

from . import RUN, save, require, ac
from .protocol import IDS, SEEDS, N, ORDERS, brief, a, b, frozen
from .screen import Search


def path(arm,fid,seed):
    return RUN/'blind'/f'A{arm}_{fid}_{seed}.json'


def jobs():
    return [(arm,fid,seed) for seed in SEEDS for fid in ORDERS['Order_A'] for arm in range(1,5)]


def trial(job,digest,history):
    arm,fid,seed=job
    s,cap=brief(fid)
    rng=random.Random(seed+int(fid[1:])*1000)
    policy=None
    if arm==4:
        from .memory import retrieve
        policy=lambda base,row:retrieve(history,base,row,4,True)
    meta={}
    utc=datetime.now(timezone.utc).isoformat()
    o=Search(s,cap,policy)
    try:
        if arm==1:
            b.nsga(o,rng)
        elif arm==2:
            original=o.propose
            def flat_step(recipe):
                if o.counts['L0']>=322:
                    recipe=b.mutate([],[],rng)
                return original(recipe)
            o.propose=flat_step
            meta['neighbor']=b.flat(o,rng)
        else:
            from .streams import guided
            meta=guided(o,arm,seed,rng)
        require(len(o.rows)==len(o.cache)==N,'L1 budget')
        return dict(o.snapshot(),family=fid,arm=arm,seed=seed,cap=cap,meta=meta,
                    protocol_sha256=digest,utc=utc)
    except Exception:
        return dict(incomplete=True,trace=o.snapshot(),error=traceback.format_exc(),job=job,utc=utc)


def commit(result,job):
    if 'incomplete' in result:
        save(RUN/'interruptions'/f'{time.time_ns()}.json',result)
        print('STOPPED',job,result['error'][-500:],flush=True)
        return False
    save(path(*job),result)
    print('saved',job,round(result['elapsed_s'],1),flush=True)
    return True


def run(workers,arms):
    digest=frozen()
    require(b.BUDGET==N,'control budget')
    tasks={}
    errors=[]
    with ProcessPoolExecutor(workers) as pool:
        def schedule(job,hist=()):
            tasks[pool.submit(trial,job,digest,hist)]=job
        def advance(seed):
            from .memory import historical,lesson
            hist=historical()
            for fid in ORDERS['Order_A']:
                job=4,fid,seed
                if not path(*job).exists():
                    schedule(job,hist)
                    return
                r=ac.read(path(*job))
                require(r['protocol_sha256']==digest,'prefix')
                hist.append(lesson(r))
        if 4 in arms:
            for seed in SEEDS:
                advance(seed)
        order=jobs()
        random.Random(20261225).shuffle(order)
        for job in order:
            if job[0] in arms and job[0]!=4 and not path(*job).exists():
                schedule(job)
        while tasks:
            f=next(as_completed(tasks))
            job=tasks.pop(f)
            if not commit(f.result(),job):
                errors.append(job)
            elif job[0]==4:
                advance(job[2])
    require(not errors,'incomplete trials '+str(errors))


if __name__=='__main__':
    run(int(sys.argv[1]),list(map(int,sys.argv[2:])))
