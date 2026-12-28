"""Live choice of graph edits and escalations. All attempts are append-only."""
import sys,time
from dataclasses import replace,asdict
from . import RUN,initialize
from .active_mf_agent import Chief,call,ac,dsl,apply,require,l2,ACTIONS,frontier
from ..m1_physics.run_m1_physics_verify import EVIDENCE as A1

NAMES={'16':'M2_16_41M_REPAIRED','G1':'M2_G1_REPAIRED','G2':'M2_G2_REPAIRED'}
SYS="""You lead a research graph repair, no certification. Return JSON only with keys mechanism
(short engineering justification), recipes (array of 6 distinct arrays of allowed action strings,
each applied in order to the ORIGINAL graph, no integers or other fields), promote (ranked array of
up to three already evaluated feasible indices, or empty if none). Keep geometry, operating inputs
and required access. Prefer strong native verification margins and avoid shortening the tower.
Minimize f=[procurement RMB, lifecycle labor hours, worst utilization]. Pass requires f[2]<=1
including 2% directional accelerance Z and Y <=6 over 1.5-3 Hz, net live deflection, strength, wheel,
seat, settlement, overturning and buckling. Seek Z<5 with margin against frequency drift. Modes may
enter from either end. Use signed sensitivities S (positive violation improvement), modal shifts and
4-cell interaction effects (negative risk interaction helps). Look for coupled topology changes that
move the controlling resonance well outside the band; changing steel yield alone barely moves modes.
Do not repeat tested recipes. If feasible points exist propose further trades and promote a robust one.
If a native failure was returned, adjust using the exact diagnostic and never promote that point again."""


def candidate(s,agent,label,round_no,failures,source):
    packet=dict(agent.packet(),failed=failures,initial_native=source)
    out,receipt=call(label+'_chief_'+str(round_no),SYS,packet)
    agent.counts['tokens']+=receipt['usage']['total_tokens']
    print(label,round_no,out,flush=True)
    nominations=[i for i in out.get('promote',[]) if type(i)==int and 0<=i<len(agent.rows)]
    for recipe in out.get('recipes',[])[:6]:
        if isinstance(recipe,list) and 0<len(recipe)<=8 and all(isinstance(k,str) and k in ACTIONS for k in recipe):
            row=agent.propose(recipe)
            if row and row['feasible']:
                nominations.append(row['index'])
    excluded={x['index'] for x in failures}
    # Retain the original dissimilar interface on A1 hybrid repairs for the required isolation test.
    mixed=dict(s.zones)['deck_walkway']=='6082-T6'
    ok=[r for r in agent.rows if r['feasible'] and r['index'] not in excluded
        and (not mixed or dict(apply(s,r['recipe']).zones)['deck_walkway']=='6082-T6')]
    front=[ok[i]['index'] for i in frontier([r['objectives'] for r in ok])]
    active=[agent.rows[i] for i in nominations if i in front]
    if not active and ok:
        active=[agent.rows[i] for i in front]
    if not active:
        return None
    return min(active,key=lambda r:(max(f['acc'] for f in r['metrics']['frf'].values()),r['objectives'][2]))


def repair(label):
    initialize()
    s=dict(zip(NAMES,dsl.fleet()[-3:]))[label]
    before=ac.read(A1)['jobs'][s.name]['result']
    source=dict(frf={a:before['frf'][a+'2']['m36'] for a in 'ZY'},
                hz=before['native']['walking']['hz'][:6],sha=before['files_sha256']['modal.rst'])
    agent=Chief(s)
    agent.probe(13,4)
    failures=[]
    for r in agent.rows:
        print(label,r['index'],r['recipe'],r['active'],round(r['objectives'][-1],3),flush=True)
    for j in range(10):
        row=candidate(s,agent,label,j,failures,source)
        if not row:
            continue
        spec=replace(apply(s,row['recipe']),name=NAMES[label])
        print('promoting',label,row['recipe'],flush=True)
        agent.counts['L2']+=1
        assessment=l2(spec,row,True)
        agent.counts['tokens']+=ac.read(next(p for p in (RUN/'sse').glob('vision_*/record.json')
             if ac.read(p)['seal']==assessment['visual']['receipt']))['usage']['total_tokens']
        trace=dict(agent.snapshot(),index=row['index'],assessment=assessment,failures=failures,round=j,
                   spec=asdict(spec),origin=s.name)
        path=RUN/'traces'/f'{label}_{j}.json'
        if not path.exists():
            ac.put(path,trace)
        else:
            require(ac.read(path)['spec']==__import__('json').loads(ac.encode(asdict(spec))),'trace drift')
        if assessment['verdict']!='PASS':
            failures.append(dict(index=row['index'],flags=assessment['flags']))
            continue
        from .high_fidelity import attempt
        agent.counts['L3']+=1
        result=attempt(spec,path,True)
        if result['passed']:
            return
        failures.append(dict(index=row['index'],diagnostic=result))
    raise RuntimeError('repair budget exhausted '+label)


if __name__=='__main__':
    repair(sys.argv[1])
