"""Prefix-only retrieval. Evaluate the failure hypothesis separately from intervention utility."""
from collections import defaultdict
from functools import lru_cache
import math

from . import require, ac
from .protocol import a,b,play,brief


def descriptor(s):
    d=play.describe(s)
    q=s.bridge
    return [d['span_gauge']/4, q.height/q.span*5, q.bottom/q.span,
            abs(q.offset)/q.bottom, max(q.barriers)/q.height, q.slope/3,
            q.work_pa/400, s.rated_capacity_kn/q.wheel_kn, d['rail_count']/4,
            int(d['material']=='hybrid')]


def lesson(t,base=None):
    if base is None:
        base=brief(t['family'])[0]
    rows=t['rows']
    parent=rows[0]
    def passed(r):
        return r.get('verified',r['feasible'])
    winner=min((r for r in rows if passed(r)),key=b.priority,default=None)
    observations=[dict(recipe=r['recipe'],success=bool(passed(r)),active=r['active'],
                       risk=r['objectives'][2],base=parent['objectives'][2],sha=r['physics_sha256'])
                  for r in rows if r['recipe']]
    return dict(family=t['family'],x=descriptor(base),active=parent['active'],
                champion=winner['recipe'] if winner else None,observations=observations)


@lru_cache(None)
def sources():
    out=[]
    for x in play.training():
        s=x['base']
        out.append(dict(family=x['family'],x=descriptor(s),active='FRF_Z',champion=x['recipe'],
                        observations=[],native=True))
    for idx,(s,cap) in enumerate(b.bridges()):
        records=[ac.read(play.RUN/'pilot'/f'{arm}_{idx}_{seed}.json')
                 for seed in b.SEEDS for arm in range(4)]
        unique={r['physics_sha256']:r for t in records for r in t['rows']}
        t=lesson(dict(family=s.name,rows=list(unique.values())),s)
        out.append(t)
    return out


def historical():
    return list(sources())


def compatible(d,x,group,problem):
    return ((d[8]>.5)==(x[8]>.5) and max(d[0]/x[0],x[0]/d[0])<=1.6 and
            group.split('_')[0]==problem.split('_')[0])


def retrieve(history,s,row,layer,live=False):
    require(len(set(t['family'] for t in history))==len(history) and
            all(t['family']!=s.name for t in history),'family leakage')
    x=descriptor(s)
    out=dict(prefix=[t['family'] for t in history],prefix_sha=ac.seal(history),
             recipes=[],rules=[],anti={},posterior={})
    if not layer:
        require(not history,'M0 contamination')
        return out
    def distance(t):
        return math.dist(t['x'],x)
    if layer==1:
        eligible=history[-3:][::-1]
    elif layer==2:
        eligible=sorted(history,key=distance)
    else:
        eligible=[t for t in history if compatible(t['x'],x,t['active'],row['active'])]
        outcomes=defaultdict(list)
        for t in eligible:
            for q in t['observations']:
                outcomes['|'.join(q['recipe'])].append(dict(q,source=t['family']))
            if t.get('native'):
                outcomes['|'.join(t['champion'])].append(dict(success=True,source=t['family']))
        for k,obs in sorted(outcomes.items()):
            alpha=1+sum(int(q['success']) for q in obs)
            beta=2+len(obs)-alpha
            out['posterior'][k]=[alpha,beta]
            if layer==4 and alpha==1:
                failing=[q for q in obs if q['risk']>=q['base'] and q['risk']>1]
                if failing:
                    out['anti'][k]=failing
        def utility(t):
            al,be=out['posterior'].get('|'.join(t['champion'] or []),[1,1])
            return al/(al+be)
        eligible=sorted(eligible,key=lambda t:(-utility(t),distance(t)))
        if live:
            out['rules']=play.recall(s,row['active'])
    for t in eligible:
        k=t['champion']
        if k and k not in [v['recipe'] for v in out['recipes']]:
            match=next((q for q in t['observations'] if q['recipe']==k),None)
            out['recipes'].append(dict(source=t['family'],recipe=k,from_active=t['active'],
                distance=distance(t),posterior=out['posterior'].get('|'.join(k)),
                intervention=match))
            if len(out['recipes'])==3:
                break
    return out

