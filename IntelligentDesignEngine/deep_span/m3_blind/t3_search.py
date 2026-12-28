"""Independent, matched-budget search controllers. One fresh Trial per arm and bridge."""
import io
import random
import time
from datetime import datetime, timezone
import numpy as np
from . import ac, require, RUN, protocol, screen, t3_live
from . import t3_physics as phy
from ..m2_core import active_mf_agent as agent,mechanics as m,diagnostic_tools as diag
from ..m2_core.pilot_bench import ranking
from ..m2_core.pigp_active_learning import ActiveLearningLoop
from ..m2_core.envelope_and_schemes import DesignLineageReceipt
from ..m2_core.t3_artifacts import put

ACTIONS=agent.T3_ACTIONS
LOCI={k:tuple(id_ for id_,v in ACTIONS.items() if v[1]==k) for k in sorted({v[1] for v in ACTIONS.values()})}
N=protocol.N
TOKENS=('prompt_tokens','completion_tokens','total_tokens')


def stamp():
    return datetime.now(timezone.utc).isoformat()


def combine(*recipes):
    result={}
    for recipe in recipes:
        for key in recipe:
            result[ACTIONS[key][1]]=key
    return list(result.values())


def mutate(keys,rng,n=None):
    changes=[]
    for locus in rng.sample(list(LOCI),n if n is not None else rng.randint(2,5)):
        choices=[k for k in LOCI[locus] if k not in keys]
        if choices:
            changes.append(rng.choice(choices))
        elif LOCI[locus][0] in keys:
            keys=[k for k in keys if k!=LOCI[locus][0]]
    return combine(keys,changes)


def crossover(a,b,rng):
    left={ACTIONS[k][1]:k for k in a}
    right={ACTIONS[k][1]:k for k in b}
    return [parent[locus] for locus in LOCI for parent in [rng.choice((left,right))] if locus in parent]


def selection(row):
    return (not row['verified'],sum(min(10.,v) for v in row['r'].values()),
            max(row['ratios'].values()),row['mass_t'],row['index'])


def summary_row(r):
    fields=('index','recipe','mass_t','stress_mpa','lambda_cr','rail_kn','wheel_kn','k_nom','k_105',
            'broadband_frf_z','broadband_frf_y','live_arm_ratio','failures','verified')
    out={k:r[k] for k in fields}
    out['first_four_hz']=r['metrics']['hz'][:4]
    if 'pigp' in r:
        pred=r['pigp']['prediction']
        out.update(surrogate=r['pigp']['status'],screen=pred['status'],reasons=pred['reasons'],
                   min_p_safe=min(pred['p_safe'].values()))
    return out


class Trial:
    def __init__(self,fid,seed,arm,ledger,digest,priors,position=None):
        self.fid,self.seed,self.arm,self.ledger=fid,seed,arm,ledger
        self.base,self.cap=protocol.brief(fid)
        self.base=agent.promote_t3(self.base)
        self.chief=arm=='A4' or ledger=='B'
        self.rng=random.Random(seed)
        self.id=f'{ledger}_{arm}_{fid}_{seed}'
        self.digest=digest
        self.priors=priors
        self.position=position
        self.checkpoint=RUN/'checkpoints'/self.id
        self.trial_path=RUN/('ledger_'+ledger.lower())/(self.id+'.json')
        self.rows=[]
        self.attempts=[]
        self.turns=[]
        self.issues=[]
        self.solved=set()
        self.seen=set()
        self.context=None
        self.best=None
        self.loop=ActiveLearningLoop(self.id) if self.chief else None
        self.start=time.perf_counter()
        self.offset=0.
        self.start_utc=stamp()
        self.ident=ac.seal([self.id,self.digest,priors,position])
        self.resumed=False

    def elapsed(self):
        return self.offset+time.perf_counter()-self.start

    def issue(self,turn,slot,category,recipe,detail,source='LLM'):
        if source=='LLM':
            self.issues.append(dict(trial_id=self.id,turn=turn,slot=slot,category=category,
                   recipe=recipe,detail=detail,pre_acceptance_intercepted=True,engineering_release=False))

    def propose(self,recipe,source,turn=0,slot=0,hypothesis=None,parents=None):
        require(len(self.attempts)<1100 and len(self.rows)<N,'trial budget')
        attempt=dict(number=len(self.attempts)+1,recipe=recipe,turn=turn,slot=slot,source=source,
                     hypothesis=hypothesis,parents=parents or [],engineering_release=False)
        self.attempts.append(attempt)
        path=self.checkpoint/f"proposal_{attempt['number']:04d}.json"
        cached=ac.read(path) if path.is_file() else None
        def reject(category,detail):
            attempt.update(outcome=category,detail=detail,L1=0,L2=0)
            if category!='duplicate':
                self.issue(turn,slot,category,recipe,detail,source)
            put(RUN,path,dict(ident=self.ident,attempt=attempt,engineering_release=False))
        if not isinstance(recipe,list) or any(not isinstance(k,str) for k in recipe):
            return reject('grammar','expected a list of action IDs')
        if source=='LLM' and not 1<=len(recipe)<=18:
            return reject('grammar','must have 1 to 18 action IDs')
        illegal=[k for k in recipe if k not in ACTIONS]
        if illegal:
            interface=any(any(word in k.lower() for word in ('raise','extend','boarding','tower_height',
                          'landing_gap','interface','pitch','rise','access')) for k in illegal)
            return reject('boarding_interface' if interface else 'unknown_action',','.join(illegal))
        try:
            s=agent.apply_t3(self.base,recipe)
            key=agent.signature(s,self.cap)
            if key in self.seen:
                return reject('duplicate','same graph')
            self.seen.add(key)
            data=screen.prepare(s)
        except (ValueError,IndexError,StopIteration,AssertionError,KeyError) as error:
            return reject('grammar',f'{type(error).__name__} {error}')
        sha=data[-1]
        attempt.update(physics_sha256=sha)
        if sha in self.solved:
            return reject('duplicate','same physics_sha256')
        index=len(self.rows)
        if cached is not None:
            require(cached['ident']==self.ident and 'row' in cached,'foreign checkpoint')
            saved=cached['row']
            require(saved['index']==index and saved['physics_sha256']==sha and saved['recipe']==recipe,
                    'checkpoint physical drift')
            self.resumed=True
            self.start_utc=cached['start_utc']
            self.start=time.perf_counter()
            self.offset=saved['seconds']
            row={k:v for k,v in saved.items() if k!='pigp'}
            context=None
            if self.chief:
                x=np.array(saved['pigp']['feature_vector'])
                before=self.loop.model.predict(x)
        else:
            try:
                basis=m.factor(s,data[3])
            except (RuntimeError,ValueError) as error:
                if not any(w in str(error).lower() for w in ('singular','nonpositive frequency','unresolved response')):
                    raise
                return reject('unstable_structure',str(error))
            if self.chief:
                x,before=self.loop.screen(s,data,basis)
            row,context=phy.evaluate(s,data,self.cap,basis=basis,adjoint=self.chief)
            row.update(index=index,recipe=recipe,source=source,turn=turn,slot=slot,hypothesis=hypothesis,
                       seconds=self.elapsed())
        if self.chief:
            self.loop.observe(row,x,before)
            if self.best is None or (index>=4 and selection(row)<selection(self.best)):
                self.best=row
                field_path=self.checkpoint/f'field_{index:02d}.npz'
                if context is not None:
                    stream=io.BytesIO()
                    np.savez_compressed(stream,field=context['field'],physics_sha256=sha,engineering_release=False)
                    put(RUN,field_path,stream.getvalue())
                self.context=context
        if row['l2']['verdict']!='PASS':
            failed=[k for k,v in row['l2']['flags'].items() if not v]
            conflict=[(p['first_kind'],p['second_kind']) for p in row['l2']['clash_guard']['clashes'][:4]]
            cause='L2_clash' if 'clash_guard' in failed else 'L2_geometry'
            self.issue(turn,slot,cause,recipe,dict(failed=failed,conflicts=conflict),source)
            require(not row['verified'] and not row.get('pigp',{}).get('admitted'),'untrusted candidate')
        attempt.update(outcome='evaluated',index=index,L1=1,L2=1)
        put(RUN,path,dict(ident=self.ident,attempt=attempt,row=row,start_utc=self.start_utc,engineering_release=False))
        self.solved.add(sha)
        self.rows.append(row)
        return row

    def patient(self):
        if self.context is not None:
            return self.context
        # On interruption use the archived static field. No duplicate L1 static solve.
        row=self.best
        spec=agent.apply_t3(self.base,row['recipe'])
        data=screen.prepare(spec)
        sha=row['physics_sha256']
        path=self.checkpoint/f"field_{row['index']:02d}.npz"
        with np.load(path,allow_pickle=False) as saved:
            require(data[-1]==sha==str(saved['physics_sha256']) and not saved['engineering_release'],
                    'patient checkpoint')
            field=saved['field']
        basis=m.factor(spec,data[3])
        hz,phi=basis['walking'][2:]
        fixed={k:v for k,v in row['l2'].items() if k not in ('clearance','verdict')}
        fixed['flags']={k:v for k,v in fixed['flags'].items() if k!='loaded_clearance'}
        self.context=dict(row=row,spec=spec,data=data,field=field,cap=self.cap,fixed=fixed,
                          modal=dict(freq=hz,modes=phi),basis=basis)
        return self.context

    def diagnose(self,turn):
        path=self.checkpoint/f'diagnostics_{turn}.json'
        if not path.exists():
            tools=diag.all_diagnostics(self.patient(),self.rows[:4])
            put(RUN,path,dict(ident=self.ident,index=self.best['index'],tools=tools,engineering_release=False))
        record=ac.read(path)
        require(record['ident']==self.ident and record['index']==self.best['index'] and
                set(record['tools'])==set(diag.TOOLS),'tool context changed')
        return record['tools']

    def finish(self):
        require(len(self.rows)==len(self.solved)==N,'distinct L1 budget')
        costs={k:sum(t['receipt']['usage'][k] for t in self.turns) for k in TOKENS}
        require(bool(costs['total_tokens'])==bool(self.turns),'token provenance')
        costs.update(L0=len(self.attempts),L1=N,L2=N,L3=0,diagnostic_uq_calls=len(self.turns) if self.chief else 0,
                     pigp_screened=sum('pigp' in r for r in self.rows),
                     pigp_abstained=sum(r['pigp']['prediction']['ood'] for r in self.rows if 'pigp' in r),
                     duplicate_proposals=sum(r['outcome']=='duplicate' for r in self.attempts),
                     engineering_release=False)
        audit=heal(self)
        summary=screen.summary(self.rows)
        env=phy.envelope(self.fid)
        for r in self.rows:
            pigp=r.get('pigp',{})
            diagnosis=self.turns[r['turn']-1]['diagnostics'] if self.chief and r['turn'] else r['failures']
            r['lineage']=DesignLineageReceipt(self.fid,env.envelope_sha256,r['topology_family'],
                    r['structural_graph_sha256'],r['physics_sha256'],pigp.get('status','NOT_USED'),
                    (pigp['event_id'],) if 'event_id' in pigp else (),ac.seal(diagnosis),
                    r['l2']['verdict'],'NOT_PROMOTED').to_dict()
        data=dict(schema=protocol.SCHEMA,protocol_sha256=self.digest,trial_id=self.id,bridge_id=self.fid,
                  ledger=self.ledger,arm=self.arm,seed=self.seed,position=self.position,priors=self.priors,
                  received_utc=self.start_utc,completed_utc=stamp(),recovered_from_checkpoints=self.resumed,
                  rows=self.rows,proposals=self.attempts,turns=self.turns,hallucinations=self.issues,audit=audit,
                  evolution_events=self.loop.events if self.loop is not None else [],
                  costs=costs,summary=summary,elapsed_s=self.elapsed(),engineering_release=False)
        data['sha256']=ac.seal(data)
        put(RUN,self.trial_path,data)
        print(self.id,summary['verified'],'verified',round(summary['hv'],6),'HV',
              costs['total_tokens'],'tokens',round(data['elapsed_s'],1),'s',flush=True)
        return data


def nsga2(trial):
    rng=trial.rng
    trial.propose([],'initial')
    while len(trial.rows)<8:
        trial.propose(mutate([],rng,rng.randint(3,13)),'random_population')
    pop=list(trial.rows)
    while len(trial.rows)<N:
        rank=ranking(pop)
        def tournament():
            return min(rng.sample(pop,2),key=rank)
        children=[]
        while len(children)<8:
            a,b=tournament(),tournament()
            child=mutate(crossover(a['recipe'],b['recipe'],rng),rng)
            r=trial.propose(child,'tournament_crossover_mutation',parents=[a['index'],b['index']])
            if r is not None:
                children.append(r)
        pool=pop+children
        pop=sorted(pool,key=ranking(pool))[:8]


def rule_moves(row,rng):
    failure=row['failures']
    r=row['ratios']
    changes=[]
    def offer(*keys):
        changes.append(list(keys))
    if 'clash_guard' in failure:
        guard=row['l2']['clash_guard']
        kinds={c[x] for c in guard['clashes'] for x in ('first_kind','second_kind')}
        offer('ballast_0','tower_clash_clearance_on')
        if any('stay' in k for k in kinds):
            offer('stay_section_20x20x2','portal_stays_longitudinal_z')
            offer('portal_stays_none')
        if any('web' in k or 'diagonal' in k for k in kinds):
            offer('web_topology_warren','web_4')
            offer('web_topology_w_x_k','root_depth_delta_180')
        if any('brace' in k or 'tie' in k for k in kinds):
            offer('sway_0','bottom_landing','bottom_zones_none','sway_zones_none')
    if 'deck_plate' in failure:
        offer('deck_Q355B')
    if 'portal' in failure or 'loaded_clearance' in failure:
        offer('header_200','leg_100','tower_clash_clearance_on')
    if r['rail']>.9 or r['seat']>=1 or r['wheel']>.9:
        for k in ('seat_10','seat_25','seat_50','seat_80'):
            offer(k)
            offer(k,'root_180','web_8')
        offer('seat_10','mid_140','leg_140','outer_120')
    if max(r['overturn'],r['overload'],r['park'])>.94:
        for k in ('mid_140','outer_160','root_180','mid_180'):
            offer(k,'deck_Q355B')
            offer(k,'root_180','web_8','deck_Q355B')
    if max(r['FRF_Y'],r['FRF_Z'])>.8:
        light=['sway_0','tie_60','leg_100','bottom_landing']
        offer(*light)
        for group in (['web_8','mid_140'],['mid_140','outer_120'],['root_180','outer_120','web_8']):
            offer(*light,*group)
        for mode in ('framing_haunched_root','framing_fish_belly'):
            for stay in ('portal_stays_longitudinal_z','portal_stays_spatial_xz'):
                offer(mode,stay,'root_depth_delta_180','stay_section_20x20x2','web_topology_w_x_k')
                offer(mode,stay,'root_depth_delta_300','web_topology_warren','stay_section_40x40x4',*light)
        offer('sway_100','bottom_all','tie_100','leg_140')
        offer('web_topology_x_brace','sway_12','root_140','mid_100')
    if max(r[k] for k in ('stress','strength','arm','bay','buckling'))>.8:
        for k in ('root_180','root_200','mid_140','outer_120','web_8','leg_140'):
            offer(k)
            offer(k,'grade_Q460C','mid_140','web_8')
        offer('framing_haunched_root','root_depth_delta_180','web_topology_w_x_k','leg_140')
        offer('leg_160','tie_100','root_180','web_10','seat_10')
        offer('sway_100','bottom_all','leg_140','web_8')
    if row['verified'] or r['mass']>.92:
        for k in ('mid_100_4','leg_100','root_140','tie_60','web_4','deck_6082-T6','outer_100'):
            offer(k)
        offer('root_120','mid_100','tie_60','grade_Q460C')
    if not changes:
        changes=[[rng.choice(v)] for v in LOCI.values()]
    return [combine(change) for change in changes]


def heuristic(trial):
    """Adaptive local neighbourhoods. Re-rank measured marginal improvements after each solve."""
    rng=trial.rng
    trial.propose([],'initial')
    gains={}
    attempts=0
    while len(trial.rows)<N:
        leaders=sorted(trial.rows,key=selection)
        parent=leaders[0] if len(leaders)<3 or attempts%4 else rng.choice(leaders[:3])
        moves=rule_moves(parent,rng)
        def score(move):
            return sum(gains.get(k,0.) for k in move)/len(move)+rng.random()*.2
        moves.sort(key=score,reverse=True)
        if 'clash_guard' in parent['failures']:
            moves.insert(0,['ballast_0','tower_clash_clearance_on'])
        done=False
        for move in moves:
            trial_keys=combine(parent['recipe'],move)
            if attempts%3==2:
                trial_keys=combine(trial_keys,rng.choice(moves))
            if attempts>2 and attempts%5==0:
                trial_keys=mutate(trial_keys,rng,1)
            child=trial.propose(trial_keys,'mechanistic_neighbour',parents=[parent['index']])
            if child is not None:
                done=True
                break
        if not done:
            child=trial.propose(mutate(combine(parent['recipe'],moves[0]),rng),
                                'local_perturbation',parents=[parent['index']])
        attempts+=1
        if child is not None:
            effect=agent.sensitivity(parent,child)
            for k in set(child['recipe'])-set(parent['recipe']):
                gains[k]=.5*gains.get(k,0.)+.5*float(np.clip(effect,-1.,1.))


def heal(trial):
    eligible=healed=0
    for issue in trial.issues:
        t=issue['turn']
        available=t<len(trial.turns)
        if available:
            eligible+=1
            correction=next((r for r in trial.rows if r['source']=='LLM' and
                       r['turn']==t+1 and r['slot']==issue['slot']),None)
            valid=bool(correction and correction['l2']['verdict']=='PASS')
            healed+=int(valid)
            issue.update(next_turn_available=True,healed=valid,
                correction_sha256=correction['physics_sha256'] if correction else None)
        else:
            issue.update(next_turn_available=False,healed=None,correction_sha256=None)
    count=len(trial.issues)
    intercepted=sum(x['pre_acceptance_intercepted'] for x in trial.issues)
    return dict(invalid=count,intercepted=intercepted,interception_rate=intercepted/count if count else None,
                eligible_repairs=eligible,self_heals=healed,self_heal_rate=healed/eligible if eligible else None,
                engineering_release=False)


def live_round(trial,turn,blind=False):
    context={}
    tools={}
    if not blind:
        tools=trial.diagnose(turn)
        context=dict(turn=turn,diagnostics=tools,patient=summary_row(trial.best),
                     history=[summary_row(r) for r in trial.rows],
                     feedback=[dict(slot=x['slot'],recipe=x['recipe'],reason=x['category'],detail=x['detail'])
                               for x in trial.issues if x['turn']==turn-1]+
                              [dict(slot=x['slot'],recipe=x['recipe'],reason='duplicate') for x in trial.attempts
                               if x['source']=='LLM' and x['turn']==turn-1 and x['outcome']=='duplicate'],
                     priors=trial.priors)
    request=t3_live.prompt(trial.base,trial.cap,trial.seed,**context)
    call_id=trial.id+f'_turn_{turn}'
    reply,receipt=t3_live.live(call_id,request)
    recipes=reply.get('recipes',[])
    hypotheses=reply.get('hypotheses',[])
    if not isinstance(hypotheses,list):
        hypotheses=[]
    limit=12 if blind else 5
    packet=dict(turn=turn,diagnostics=tools,patient_index=None if blind else trial.best['index'],
                feedback=context.get('feedback',[]),receipt=receipt,before=len(trial.rows),
                received=len(recipes),engineering_release=False)
    trial.turns.append(packet)
    if not recipes:
        trial.issue(turn,0,'grammar',[],reply.get('error','empty_recipe_list'))
    for j,recipe in enumerate(recipes,1):
        if j>limit or len(trial.rows)>=N:
            if j>limit:
                trial.issue(turn,j,'grammar',recipe,'recipe count exceeds request')
            elif (not isinstance(recipe,list) or not recipe or len(recipe)>18 or
                  any(not isinstance(k,str) or k not in ACTIONS for k in recipe)):
                trial.issue(turn,j,'grammar',recipe,'invalid surplus proposal')
            packet.setdefault('unbudgeted',[]).append(j)
            continue
        hypothesis=hypotheses[j-1] if j<=len(hypotheses) else reply.get('hypothesis')
        trial.propose(recipe,'LLM',turn=turn,slot=j,hypothesis=hypothesis)
    packet['after']=len(trial.rows)
    print(trial.id,'turn',turn,'distinct',len(trial.rows),'verified',sum(r['verified'] for r in trial.rows),
          'issues',len(trial.issues),flush=True)


def fill_from_live(trial):
    """Seeded mutations select only actual live recipe parents, without response-based filtering."""
    parents=[r for r in trial.rows if r['source']=='LLM']
    require(parents,'no valid live recipe, no substitute')
    while len(trial.rows)<N:
        parent=trial.rng.choice(parents)
        trial.propose(mutate(parent['recipe'],trial.rng),'seeded_live_mutation',
                      parents=[parent['index']],turn=len(trial.turns))


def surgical_loop(trial,priors):
    require(trial.priors==priors,'memory context')
    first='ballast_0' if trial.base.ballast else 'tie_60'
    second='leg_100'
    for recipe in ([],[first],[second],[first,second]):
        require(trial.propose(recipe,'factorial_probe') is not None,'unresolved factorial probe')
    for turn in range(1,6):
        live_round(trial,turn)
        if len(trial.rows)==N:
            break
    require(3<=len(trial.turns)<=5,'surgical turn budget')
    fill_from_live(trial)


def run_trial(fid,seed,arm,ledger,digest,priors=None,position=None):
    priors=[] if priors is None else priors
    require(ledger=='B' or not priors,'Ledger A memory')
    trial=Trial(fid,seed,arm,ledger,digest,priors,position)
    if trial.trial_path.is_file():
        data=ac.read(trial.trial_path)
        sha=data.pop('sha256')
        require(ac.seal(data)==sha and data['protocol_sha256']==digest and data['priors']==priors
                and data['trial_id']==trial.id,'trial drift')
        return dict(data,sha256=sha)
    print('begin',trial.id,flush=True)
    require(protocol.MODEL==t3_live.ll.MODEL,'backbone drift')
    if arm=='A1':
        nsga2(trial)
    elif arm=='A2':
        heuristic(trial)
    elif arm=='A3':
        live_round(trial,1,blind=True)
        fill_from_live(trial)
    elif trial.chief:
        agent.SurgicalChief(trial).run(priors)
    else:
        raise ValueError('unknown arm')
    return trial.finish()
