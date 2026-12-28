"""Post-trial robustness assessment with no feedback into the independent ledgers."""
from collections import Counter
import random
import time
from . import ac,protocol,screen,require,RUN
from . import t3_physics as phy
from .t3_search import selection,combine,mutate,rule_moves,agent
from ..m2_core.t3_artifacts import put


def path(fid):
    return RUN/'uq'/(fid+'.json')


def champions(trials):
    return sorted(((t,r) for t in trials for r in t['rows'] if r['verified']),
                  key=lambda item:(*selection(item[1]),item[0]['trial_id']))


def summarize(row):
    return {k:row[k] for k in ('bridge_id','physics_sha256','recipe','verified','mass_t','failures',
                               'ratios','broadband_frf_z','broadband_frf_y','stress_mpa','lambda_cr')}


def targeted(nominal,samples,rng):
    failures=Counter(k for s in samples for k in s['failures'])
    worst={k:max(s['ratios'][k] for s in samples) for k in nominal['ratios']}
    patient=dict(nominal,failures=list(failures),ratios=worst,verified=False)
    moves=rule_moves(patient,rng)
    # Prioritize remedies for observed simultaneous failures before broader perturbations.
    first=[]
    if failures['rail'] or failures['seat']:
        first.extend([['seat_10','mid_140'],['seat_25','root_180'],['seat_10','leg_140','web_8']])
    if failures['overload'] or failures['overturn'] or failures['park']:
        first.extend([['mid_140','deck_Q355B'],['root_180','outer_120'],['mid_180','web_8']])
    if failures['buckling'] or failures['strength'] or failures['stress']:
        first.extend([['root_180','grade_Q460C'],['mid_140','web_8'],['leg_140','tie_100']])
    if failures['FRF_Z'] or failures['FRF_Y']:
        first.extend([['tie_60','sway_0','leg_100'],['web_8','mid_140'],
                      ['framing_haunched_root','root_depth_delta_180','portal_stays_longitudinal_z',
                       'stay_section_20x20x2']])
    if failures['wheel'] or failures['mass']:
        first.extend([['deck_6082-T6','seat_10'],['tie_60','web_4']])
    for move in first+moves:
        yield combine(nominal['recipe'],move)
    for _ in range(64):
        yield mutate(combine(nominal['recipe'],rng.choice(first+moves)),rng,rng.randint(1,3))


def investigate(fid,trials,digest):
    require(len(trials)==8 and all(t['ledger']=='A' and t['bridge_id']==fid for t in trials),
            'UQ population')
    dest=path(fid)
    if dest.is_file():
        saved=ac.read(dest)
        require(saved['protocol_sha256']==digest,'UQ seal')
        return saved['summary']
    start=time.perf_counter()
    pool=champions(trials)
    alt=[]
    attempts=[]
    log=dict(protocol_sha256=digest,bridge_id=fid,alternatives=alt,search=attempts,engineering_release=False)
    info=dict(bridge_id=fid,engineering_release=False)
    if pool:
        trial,nominal=pool[0]
        base,cap=protocol.brief(fid)
        spec=agent.apply_t3(base,nominal['recipe'])
        data=screen.prepare(spec)
        baseline,context=phy.evaluate(spec,data,cap,adjoint=False)
        require(data[-1]==nominal['physics_sha256'] and baseline['verified'],'UQ baseline mismatch')
        raw=phy.ensemble(context)
        log.update(nominal=raw,nominal_trial_id=trial['trial_id'],nominal_index=nominal['index'],
                   nominal_recipe=nominal['recipe'])
        seen={nominal['physics_sha256']}
        trigger=raw['p_feasible']<.95
        info.update(status='MEASURED',M=raw['M'],nominal_trial=trial['trial_id'],
                    nominal_p_feasible=raw['p_feasible'],nominal_mass_t=raw['mass_t'],
                    nominal_physics_sha256=raw['physics_sha256'],hardening_triggered=trigger)
        if trigger:
            rng=random.Random(20261227)
            for recipe in targeted(nominal,raw['samples'],rng):
                if len(alt)>=3 or len(seen)>12:
                    break
                attempt=dict(recipe=recipe,engineering_release=False)
                attempts.append(attempt)
                try:
                    candidate=agent.apply_t3(base,recipe)
                    pack=screen.prepare(candidate)
                except (ValueError,IndexError,StopIteration,AssertionError) as error:
                    attempt.update(rejected=str(error))
                    continue
                if pack[-1] in seen:
                    attempt.update(rejected='duplicate')
                    continue
                seen.add(pack[-1])
                row,ctx=phy.evaluate(candidate,pack,cap,adjoint=False)
                row.update(recipe=recipe)
                attempt.update(result=summarize(row))
                # Evaluating an initially infeasible alternative is allowed for diagnosis only.
                if row['verified']:
                    alt.append(dict(phy.ensemble(ctx),recipe=recipe,nominal_verified=True))
            if not alt:
                # Still measure the least-violating distinct graph. Never label it nominally feasible.
                options=[v['result'] for v in attempts if 'result' in v]
                require(options,'no distinct hardening graph')
                item=min(options,key=lambda r:(len(r['failures']),max(r['ratios'].values())))
                new=agent.apply_t3(base,item['recipe'])
                row,ctx=phy.evaluate(new,screen.prepare(new),cap,adjoint=False)
                require(row['physics_sha256']==item['physics_sha256'],'failed hardening identity')
                alt.append(dict(phy.ensemble(ctx),recipe=item['recipe'],nominal_verified=row['verified']))
                log['failure_recheck']=1
        best=min(alt,key=lambda r:(-r['p_feasible'],r['mass_t'],r['physics_sha256'])) if alt else raw
        require([s['point'] for s in raw['samples']]==[s['point'] for s in best['samples']],'UQ matching')
        info.update(hardened_p_feasible=best['p_feasible'],hardened_mass_t=best['mass_t'],
                    hardened_physics_sha256=best['physics_sha256'],
                    hardened_nominal_verified=best.get('nominal_verified',baseline['verified']),
                    mass_delta_t=best['mass_t']-raw['mass_t'],
                    robust_target_met=best['p_feasible']>=.95 and best.get('nominal_verified',baseline['verified']),
                    nominal_failures=dict(Counter(k for s in raw['samples'] for k in s['failures'])),
                    hardened_failures=dict(Counter(k for s in best['samples'] for k in s['failures'])))
    else:
        info.update(status='NO_VERIFIED_NOMINAL',M=0,hardening_triggered=False)
    info.update(elapsed_s=time.perf_counter()-start,perturbed_solves=40*(int(bool(pool))+len(alt)),
                nominal_solves=int(bool(pool))+sum('result' in v for v in attempts)+log.get('failure_recheck',0),
                proposals=int(bool(pool))+len(attempts)+log.get('failure_recheck',0))
    log.update(summary=info)
    log['sha256']=ac.seal(log)
    put(RUN,dest,log)
    return info

