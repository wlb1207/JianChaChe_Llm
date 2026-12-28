"""Streaming, prefix-only interventions over a common bank of prior B control observations."""
import math
import random
from . import ac,protocol,require
from ..m2_core.soft_causal_memory import SoftCausalMemory

MODES=('M_None','M_Shuffled','M_TrueCausalSoft')
ORDER=protocol.ORDERS['Order_A']


def lessons(prefix,position):
    fid=ORDER[position]
    target=protocol.FAMILIES[fid]
    require([r['bridge_id'] for r in prefix]==ORDER[:position],'non-prefix memory')
    bank=SoftCausalMemory()
    for record in prefix:
        require(record['ledger']=='B' and record['arm']=='M_None' and record['seed']==313,
                'wrong memory experiment')
        origin=record['bridge_id']
        source=protocol.FAMILIES[origin]
        distance=sum(abs(math.log(source[k]/target[k])) for k in
                     ('span_mm','height_mm','gauge_mm','wind_pa','rated_kn','rails'))
        base=record['rows'][0]
        events={ev['verified_physics_sha256']:ev for ev in record['evolution_events']}
        distinct=set()
        for r in record['rows']:
            if not r['verified'] or not r['recipe'] or not r['pigp']['admitted']:
                continue
            event=events[r['physics_sha256']]
            require(event['zero_clash_verified'] and r['l2']['verdict']=='PASS','invalid prior')
            if tuple(sorted(r['recipe'])) in distinct:
                continue
            distinct.add(tuple(sorted(r['recipe'])))
            change={k:r[k]-base[k] for k in ('mass_t','stress_mpa','broadband_frf_z','broadband_frf_y',
                                               'lambda_cr','rail_kn','k_105')}
            worst=max(r['ratios'],key=r['ratios'].get)
            bank.add(dict(memory_id=event['new_causal_memory_id'],bridge_id=origin,
                topology_family=r['topology_family'],verified=True,
                rank_weight=1/(1+distance+max(r['ratios'].values())),
                diagnosis=dict(failure_mode=base['active'],baseline_failures=base['failures'],
                               source_physics=r['physics_sha256'],span_mm=source['span_mm'],
                               rails=source['rails'],baseline_to_candidate=change,
                               caution=worst,caution_utilization=r['ratios'][worst],
                               recipe=r['recipe'])))
    retrieved=bank.retrieve(bridge_id=fid,topology_family='uniform/none/pratt',limit=6)
    return retrieved['priors']


def intervention(prefix,position,mode):
    require(mode in MODES,'memory arm')
    if mode=='M_None':
        return []
    context=lessons(prefix,position)
    mapping=list(range(len(context)))
    if mode=='M_Shuffled' and len(context)>1:
        # Search derangements of the same recipe multiset. Prefer cross-bridge mismatches.
        from itertools import permutations
        possible=[p for p in permutations(mapping) if all(i!=j for i,j in enumerate(p))]
        random.Random(313+position).shuffle(possible)
        def score(p):
            return (sum(context[i]['diagnosis']['recipe']!=context[j]['diagnosis']['recipe']
                        for i,j in enumerate(p)),
                    sum(context[i]['bridge_id']!=context[j]['bridge_id'] for i,j in enumerate(p)))
        mapping=max(possible,key=score)
    out=[]
    for c,j in zip(context,mapping):
        remedy=context[j]
        d={k:v for k,v in c['diagnosis'].items() if k!='recipe'}
        out.append(dict(source_bridge=c['bridge_id'],memory_id=c['memory_id'],
                        recipe_source=remedy['bridge_id'],recipe_memory_id=remedy['memory_id'],
                        recipe=remedy['diagnosis']['recipe'],mechanism=d,
                        rank_weight=c['rank_weight'],advisory_only=True,engineering_release=False))
    require(all({l['source_bridge'],l['recipe_source']}<=set(ORDER[:position]) for l in out),
            'same or future bridge')
    return out

