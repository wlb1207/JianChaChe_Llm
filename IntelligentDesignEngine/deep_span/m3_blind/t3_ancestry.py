"""Reproduce live answer ancestry, including the disclosed A3 continuation deviation.

The sealed trial gives us the outcome of a proposal. It may determine whether a
parent exists, but neither its mechanical response nor its feasibility may be
used to choose a mutation. The independent replay below uses only indices,
action IDs, generation seed and whether an existing L1 row was produced.
"""
from pathlib import Path
from random import Random
from . import RUN,ac,require,t3_live,t3_search,protocol


def evidence(trial):
    turns=trial['turns']
    require(turns and (trial['arm'] in ('A3','A4') or trial['ledger']=='B'),'live arm required')
    last=turns[-1]['after']
    proposals=trial['proposals']
    rows=trial['rows']
    direct=[r for r in rows[:last] if r['source']=='LLM']
    pending=[a for a in proposals if a['source']=='seeded_live_mutation']
    require([a['index'] for a in pending if a['outcome']=='evaluated']==list(range(last,protocol.N))
            and all(a['turn']==len(turns) and a['slot']==0 for a in pending)
            and all(r['source']=='seeded_live_mutation' for r in rows[last:])
            and (not pending or proposals[-len(pending):]==pending),'seeded budget chronology')
    roots=[]
    if not direct:
        require(trial['arm']=='A3' and len(turns)==1 and last==0,'missing Chief live interventions')
        receipt=turns[0]['receipt']
        folder=RUN/'sse'/receipt['call_id']
        record=ac.read(folder/'record.json')
        require(ac.sha(folder/'record.json')==receipt['record_sha256'] and
                ac.sha(folder/'stream.sse')==receipt['wire_sha256'],'seed source changed')
        reply=t3_live.decode_answer(t3_live.receipt(receipt['call_id'],record['request'])['raw'])
        originals=reply['recipes']
        full=[p for p in proposals if p['source']=='LLM']
        require(len(originals)==len(full) and all(a['recipe']==b and a['outcome']!='evaluated'
                for a,b in zip(full,originals,strict=True)),'unreported single-shot recipe')
        for i,recipe in enumerate(originals,1):
            legal=[k for k in recipe if isinstance(k,str) and k in t3_search.ACTIONS]
            for width in (1,2):
                for j in range(len(legal)-width+1):
                    roots.append((i,j,legal[j:j+width]))
    # Reproduce both code paths. Changing the size of the parent pool can
    # change a seeded draw even if the chosen index is a direct live parent.
    def replay(expand):
        rng=Random(trial['seed'])
        parents=list(direct)
        links=[]
        for pos,a in enumerate(pending):
            if pos<len(roots):
                slot,offset,recipe=roots[pos]
                via=[]
            else:
                if not parents:
                    return None
                p=rng.choice(parents)
                slot,offset=None,None
                recipe=t3_search.mutate(p['recipe'],rng)
                via=[p['index']]
            if a['recipe']!=recipe or a['parents']!=via:
                return None
            if a['outcome']=='evaluated':
                child=rows[a['index']]
                require(child['recipe']==recipe and child['physics_sha256']==a['physics_sha256'],
                        'mutated recipe identity')
                if expand or not via:
                    parents.append(child)
                links.append(dict(index=child['index'],parents=via,live_slot=slot,
                                  offset_in_legal_actions=offset,action_ids=recipe,engineering_release=False))
        return links
    original=replay(False) if direct else None
    amended=replay(True)
    if original is not None:
        method='direct_live_parents'
        links=original
        deviation=False
    else:
        require(trial['ledger']=='A' and amended is not None,
                'unexplained seeded intervention '+trial['trial_id'])
        if trial['arm']=='A4':
            require(not roots and all(a['parents'] and rows[a['parents'][0]]['source']=='LLM'
                                     for a in pending),'Chief mutation without direct live parent')
            method='expanded_draw_direct_parents'
            deviation=False
        else:
            require(trial['arm']=='A3','unexpected continuation arm')
            method='single_shot_fragments' if roots else 'expanded_mutation_parents'
            deviation=True
        links=amended
    return dict(trial_id=trial['trial_id'],ledger=trial['ledger'],bridge_id=trial['bridge_id'],
                seed=trial['seed'],arm=trial['arm'],method=method,continuation_deviation=deviation,
                direct_live=len(direct),additional_evaluations=len(links),solved=trial['summary']['solved'],
                trial_sha256=trial['sha256'],receipt_hashes=[q['receipt']['wire_sha256'] for q in turns],
                ancestry=links,engineering_release=False)


def runner_digest():
    return ac.sha(Path(__file__).with_name('r1_executor.py'))
