"""Five nested policies. Replayed physics is keyed independently of any proposal ranking."""
from concurrent.futures import ProcessPoolExecutor,as_completed
from datetime import datetime,timezone
import random
import sys
import numpy as np

from . import RUN, save, ac, require
from .protocol import a,b,ORDERS,SEEDS,LAYERS,N,frozen,brief
from .memory import retrieve,lesson
from .screen import bind, Search, solve, dc


def certified(rows,g,U,labels):
    """Tighter support-plane certificates for local replay. Fall back to A1 for any doubt."""
    shapes=[]
    for p in rows:
        if not p['group'].startswith('11'):
            continue
        _,v,d,_=p['shape']
        require(d[0]==d[1]==0 and d[2]>0,'bridge axis')
        for prism in dc.prisms(np.array(v)[:,:2],v[0][2],v[0][2]+d[2]):
            edges=np.roll(prism[:3],-1,0)-prism[:3]
            normals=np.cross(edges,[0,0,1])
            normals/=np.linalg.norm(normals,axis=1)[:,None]
            T=np.vstack([np.eye(3),-np.eye(3),normals,-normals]).T
            shapes.append((prism,T,(prism@T).max(0)))
    require(shapes,'missing bridge')
    out={}
    for category,threshold in [('truck',0.),('structure',150.)]:
        parts=[p for p in rows if p['group'][:2] not in ('10','11') and
               (p['kind'] in dc.TRUCK)==(category=='truck')]
        chunks=[]
        for base,shift in dc.motions(parts,g,U):
            chunks.append((base,shift.min((0,1)),shift.max((0,1))))
        vertices=np.vstack([q[0] for q in chunks])
        offsets=np.r_[0,np.cumsum([len(q[0]) for q in chunks])[:-1]]
        lo,hi=(np.array([q[i] for q in chunks]) for i in (1,2))
        bound=np.inf
        for poly,T,support in shapes:
            B=(np.minimum.reduceat(vertices@T,offsets,axis=0)+lo@np.maximum(T,0)+
               hi@np.minimum(T,0)-support).max(1)
            for j in np.flatnonzero(B<=threshold+1e-6):
                base,x,y=chunks[j]
                # Any direction, even one obtained from an approximate GJK solve, is valid.
                _,p,q=dc.closest(base,poly)
                axis=(p-q)/max(np.linalg.norm(p-q),1e-12)
                B[j]=max(B[j],(base@axis).min()-(poly@axis).max()+np.minimum(x*axis,y*axis).sum())
            bound=min(bound,B.min())
        if bound<=threshold+1e-6:
            return dc.evaluate(rows,g,U,labels)
        out[category]=bound
    return dict(certified_lower_mm=out,clearance_pass=True,cases=len(labels)),None


class Replay(Search):
    propose=bind(Search.propose,solve=bind(solve,clearance=certified))


def stream(s,seed):
    yield []
    for gene in a.probes(s):
        yield [gene]
    rng=random.Random(seed+1000*int(s.name[1:]))
    while True:
        initial=rng.sample(list(a.ACTIONS),rng.randint(1,4))
        yield b.mutate(initial,[],rng)


def replay(s,cap,seed,layer,history,memo):
    o=Replay(s,cap,lambda base,r:retrieve(history,base,r,layer),memo)
    proposals=stream(s,seed)
    o.propose(next(proposals))
    for example in o.recall['recipes']:
        o.propose(example['recipe'])
    while len(o.rows)<N:
        o.propose(next(proposals))
    require(len(o.cache)==N,'local budget')
    return o.snapshot()


def loc(order,layer,seed,fid):
    return RUN/'ablation'/f'{order}_M{layer}_{seed}_{fid}.json'


def paths():
    for order,ids in ORDERS.items():
        for layer in range(5):
            for seed in SEEDS:
                for fid in ids:
                    yield loc(order,layer,seed,fid)


def stage(order,seed,pos,digest):
    fid=ORDERS[order][pos]
    s,cap=brief(fid)
    memo={}
    # Only the signatures of individual designs are addressable by the search.
    for p in sorted((RUN/'local').glob(f'{fid}_{seed}_*.json')):
        memo.update(ac.read(p))
    original=set(memo)
    result=[]
    for layer in range(5):
        history=[]
        if layer:
            for previous in ORDERS[order][:pos]:
                t=ac.read(loc(order,layer,seed,previous))
                require(t['protocol_sha256']==digest and t['family']==previous and
                        (t['order'],t['seed'],t['layer'])==(order,seed,layer),'prefix binding')
                history.append(lesson(t))
        path=loc(order,layer,seed,fid)
        if path.exists():
            require(ac.read(path)['protocol_sha256']==digest,'existing ablation record')
            continue
        utc=datetime.now(timezone.utc).isoformat()
        t=replay(s,cap,seed,layer,history,memo)
        result.append((path,dict(t,order=order,layer=layer,family=fid,seed=seed,position=pos,
                                 utc=utc,protocol_sha256=digest,cap=cap)))
    return result,{k:v for k,v in memo.items() if k not in original}


def run(workers):
    digest=frozen()
    with ProcessPoolExecutor(workers) as pool:
        # Same-order histories are serialized. No next step until its complete prefix is durable.
        todo=[(order,seed) for order in ORDERS for seed in SEEDS]
        next_pos={x:0 for x in todo}
        tasks={}
        while todo or tasks:
            for x in list(todo):
                order,seed=x
                j=next_pos[x]
                if j==12:
                    todo.remove(x)
                    continue
                fid=ORDERS[order][j]
                if len(tasks)>=workers or any((fid,seed)==(f,y[1]) for y,f in tasks.values()):
                    continue
                todo.remove(x)
                tasks[pool.submit(stage,order,seed,j,digest)]=(x,fid)
            if not tasks:
                continue
            f=next(as_completed(tasks))
            x,fid=tasks.pop(f)
            order,seed=x
            group,delta=f.result()
            if delta:
                save(RUN/'local'/f'{fid}_{seed}_{order}.json',delta)
            for p,t in group:
                save(p,t)
            print(order,seed,fid,len(group),len(delta),flush=True)
            next_pos[x]+=1
            todo.append(x)


if __name__=='__main__':
    run(int(sys.argv[1]))
