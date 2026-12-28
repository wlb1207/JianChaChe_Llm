"""Continuation runner for the sealed R1 protocol. Its only extra path handles a no-valid-recipe edge."""
from concurrent.futures import ProcessPoolExecutor
from . import RUN,protocol,t3_search as search,t3_campaign as campaign
from ..m2_core import active_mf_agent as agent
from ..m1_physics import graph_dsl as dsl
from . import ac,require

def fill_from_live_edge(trial):
    parents=[r for r in trial.rows if r['source']=='LLM']
    if not parents:
        call=trial.turns[0]['receipt']['call_id']
        answer=search.t3_live.decode_answer(ac.read(RUN/'sse'/call/'record.json')['raw'])
        seeds=[]
        for recipe in answer.get('recipes',[]):
            legal=[k for k in recipe if isinstance(k,str) and k in search.ACTIONS]
            seeds.extend([[k] for k in legal])
            seeds.extend([legal[i:i+2] for i in range(max(0,len(legal)-1))])
        for seed in seeds:
            if len(trial.rows)>=protocol.N: break
            row=trial.propose(seed,'seeded_live_mutation',turn=len(trial.turns),slot=0)
            if row is not None: parents.append(row)
    require(parents,'live response contained no legal seed action')
    while len(trial.rows)<protocol.N:
        parent=trial.rng.choice(parents)
        row=trial.propose(search.mutate(parent['recipe'],trial.rng),'seeded_live_mutation',
                          parents=[parent['index']],turn=len(trial.turns))
        if row is not None: parents.append(row)

search.fill_from_live=fill_from_live_edge

def work(args):
    return search.run_trial(*args)

def main():
    digest=protocol.frozen()
    jobs=[(*job,'A',digest) for job in campaign.jobs_a()]
    with campaign.exclusive(),ProcessPoolExecutor(max_workers=2) as pool:
        for start in range(0,len(jobs),2):
            [f.result() for f in [pool.submit(work,job) for job in jobs[start:start+2]]]
    from .t3_reports import export_a
    export_a(campaign.load_a(digest))

if __name__=='__main__':
    main()
