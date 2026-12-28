"""Deterministic reporting of the sealed trials. No inference or design here."""
from datetime import datetime
from statistics import mean
from . import RUN,DOC,protocol,ac,require
from ..m2_core.t3_artifacts import publish,table
from .statistics import paired,holm
from .t3_memory import MODES,ORDER,intervention
from . import t3_uq


def timing(t):
    """Include interruptions from the earliest immutable live request or trial start."""
    start=datetime.fromisoformat(t['received_utc'])
    end=datetime.fromisoformat(t['completed_utc'])
    receipts=[q['receipt'] for q in t['turns']]
    calls=[datetime.fromisoformat(x['timestamp_utc']) for x in receipts]
    earliest=min([start,*calls])
    span=(end-earliest).total_seconds()
    require(span>0 and all(earliest<=when<=end for when in calls),'unbound timing')
    resumed=earliest<start or t['recovered_from_checkpoints']
    if resumed:
        require(t['summary']['first_s'] is None,'interrupted first-success clock needs independent verification')
    return dict(wall_clock_s=span,trial_timer_s=t['elapsed_s'],
                earliest_evidence_utc=earliest.isoformat(),completed_utc=end.isoformat(),
                resumed=bool(resumed),live_latency_s=sum(q['latency_ms'] for q in receipts)/1000)


def trial_summary(t):
    s=t['summary']
    c=t['costs']
    return dict(trial_id=t['trial_id'],ledger=t['ledger'],bridge_id=t['bridge_id'],
                arm=t['arm'],seed=t['seed'],protocol_sha256=t['protocol_sha256'],
                trace_sha256=t['sha256'],solved=s['solved'],solved_rate=s['solved'],
                first25=s['first25'],first_s=s['first_s'],hv=s['hv'],eval_efficiency=s['rate'],
                verified_count=s['verified'],**timing(t),
                l1_evals=c['L1'],l2_evals=c['L2'],distinct_physics=len({r['physics_sha256'] for r in t['rows']}),
                pigp_screened=c['pigp_screened'],pigp_abstained=c['pigp_abstained'],
                prompt_tokens=c['prompt_tokens'],completion_tokens=c['completion_tokens'],total_tokens=c['total_tokens'],
                model=protocol.MODEL if t['turns'] else None,turns=len(t['turns']),
                direct_live_candidates=sum(r['source']=='LLM' for r in t['rows']),
                fragment_seeds=sum(r['source']=='seeded_live_mutation' and not r['parents'] and
                                  r['outcome']=='evaluated' for r in t['proposals']),
                derived_parents=sum(r['source']=='seeded_live_mutation' and bool(r['parents']) and
                                   t['rows'][r['parents'][0]]['source']=='seeded_live_mutation' and
                                   r['outcome']=='evaluated' for r in t['proposals']),
                receipt_ids=[turn['receipt']['call_id'] for turn in t['turns']],
                engineering_release=False)


def ledger_a(trials):
    rows=[]
    for t in trials:
        require(t['ledger']=='A' and not t['priors'],'Ledger A isolation')
        arm=protocol.ARMS[int(t['arm'][1:])-1]
        trial=trial_summary(t)
        for r in t['rows']:
            p=r.get('pigp')
            guard=r['l2']['clash_guard']
            rows.append(dict(trial,arm_name=arm,index=r['index'],source=r['source'],
                physics_sha256=r['physics_sha256'],structural_graph_sha256=r['structural_graph_sha256'],
                recipe=r['recipe'],turn=r['turn'],slot=r['slot'],topology_family=r['topology_family'],
                seconds=r['seconds'],verified=r['verified'],solver_converged=r['solver_converged'],
                l2_verdict=r['l2']['verdict'],interface_lock=r['interface_lock'],clash_guard=guard['zero_clash'],
                internal_mm3=guard['internal_mm3'],bridge_mm3=guard['bridge_mm3'],
                loaded_clearance=r['l2']['flags']['loaded_clearance'],deck_plate=r['l2']['flags']['deck_plate'],
                failures=r['failures'],surrogate_status=p['status'] if p else None,
                event_id=p.get('event_id') if p else None,**{k:r[k] for k in (
                    'mass_t','stress_mpa','live_arm_ratio','live_bay_ratio','f1_walk_hz','f2_hz',
                    'broadband_frf_z','broadband_frf_y','lambda_cr','wheel_kn','rail_kn','seat_kn','k_nom',
                    'k_105','k_park')}))
    require(len(rows)==2304,'Ledger A candidate row count')
    return rows


def independent_trials(trials):
    rows=[trial_summary(t) for t in trials]
    require(len(rows)==96,'Ledger A trial count')
    require(len({(r['bridge_id'],r['arm'],r['seed']) for r in rows})==96,'Ledger A unique trial count')
    return rows


def audit(trials):
    return [dict(trial_id=t['trial_id'],bridge_id=t['bridge_id'],arm=t['arm'],seed=t['seed'],
                 ledger=t['ledger'],**t['audit'],issues=t['hallucinations'],
                 invalid_proposals=t['audit']['invalid']) for t in trials]


def ledger_b(ts):
    by={(t['bridge_id'],t['arm']):t for t in ts}
    require(len(by)==len(ts)==36,'B inventory')
    prefix=[]
    result=[]
    for position,fid in enumerate(ORDER):
        for mode in MODES:
            t=by[fid,mode]
            lessons=t['priors']
            expected=intervention(prefix,position,mode)
            require(ac.seal(lessons)==ac.seal(expected),'intervention drift')
            sources={m[k] for m in lessons for k in ('source_bridge','recipe_source')}
            result.append(dict(trial_summary(t),memory_mode=mode,order='Order_A',position=position,
                    arrival=position+1,prefix_bridge_count=position,lesson_count=len(lessons),
                    source_bridges=sorted(sources),future_memory_visible=bool(sources&set(ORDER[position+1:])),
                    same_bridge_memory_visible=fid in sources,
                    prefix_eligible_ids=ORDER[:position],prior_ids=[m['memory_id'] for m in lessons],
                    recipe_source_ids=[m['recipe_memory_id'] for m in lessons],
                    mismatched_lessons=sum(m['memory_id']!=m['recipe_memory_id'] for m in lessons),
                    intervention_sha256=ac.seal(lessons),hard_kill_vetoes=False))
        prefix.append(by[fid,'M_None'])
    return result


def comparisons(rows):
    by={(x['bridge_id'],x['memory_mode']):x for x in rows}
    out=[]
    for a,b in protocol.plan()['stats']['pairs']:
        for key in ('solved_rate','first25','hv','eval_efficiency'):
            d=[float(by[fid,a][key]-by[fid,b][key]) for fid in protocol.IDS]
            p=paired(d)
            out.append(dict(contrast=a+' - '+b,metric=key,estimate=p['estimate'],p=p['p'],
                 exact_sign_flip_n=4096,extreme=p['extreme'],bootstrap_replicates=30000,
                 bootstrap_ci_95=p['ci'],paired_delta_in_F01_to_F12_order=d,independent_bridges=p['n'],
                 direction='lower' if key=='first25' else 'higher',engineering_release=False))
    return holm(out)


def comparisons_a(trials):
    """Exploratory companion to the predeclared B tests. The unit is one bridge."""
    by={(t['bridge_id'],t['seed'],t['arm']):t['summary'] for t in trials}
    require(len(by)==96 and all(t['ledger']=='A' and not t['priors'] for t in trials),'A cohort')
    out=[]
    for a,b in [('A4','A1'),('A4','A2'),('A4','A3'),('A3','A1'),('A3','A2'),('A2','A1')]:
        for key,field in [('solved_rate','solved'),('first25','first25'),('hv','hv'),('eval_efficiency','rate')]:
            d=[float(mean(by[fid,seed,a][field]-by[fid,seed,b][field]
                          for seed in protocol.SEEDS)) for fid in protocol.IDS]
            p=paired(d)
            out.append(dict(contrast=a+' - '+b,metric=key,estimate=p['estimate'],p=p['p'],
                   bootstrap_ci_95=p['ci'],exact_sign_flip_n=4096,extreme=p['extreme'],
                   bootstrap_replicates=30000,paired_delta_in_F01_to_F12_order=d,independent_bridges=p['n'],
                   direction='lower' if key=='first25' else 'higher',seeds_averaged=protocol.SEEDS,
                   analysis='exploratory',holm_family_size=24,engineering_release=False))
    return holm(out)


def export_a(trials):
    names={'ledger_a_independent_4arm.csv':ledger_a(trials),
           'ledger_a_trial_summary.csv':independent_trials(trials),
           'ledger_a_paired_statistics.csv':comparisons_a(trials),
           'ledger_a_hallucination_audit.csv':audit(trials)}
    return {k:publish(RUN,DOC/k,table(v)) for k,v in names.items()}


def export_b(trials):
    b=ledger_b(trials)
    names={'ledger_b_streaming_memory.csv':b,'ledger_b_statistics.csv':comparisons(b),
           'ledger_b_hallucination_audit.csv':audit(trials)}
    return {k:publish(RUN,DOC/k,table(v)) for k,v in names.items()}


def uq_records():
    values=[]
    for fid in protocol.IDS:
        log=ac.read(t3_uq.path(fid))
        digest=log.pop('sha256')
        require(digest==ac.seal(log),'UQ seal')
        values.append(dict(log,sha256=digest))
    return values


def export_uq():
    rows=[dict(r['summary'],trace_sha256=r['sha256']) for r in uq_records()]
    return publish(RUN,DOC/'ledger_a_uq_robustness.csv',table(rows))


def master_rows(trials,uq,native):
    rows=[]
    for t in trials:
        c=t['costs']
        a=t['audit']
        rows.append(dict(ledger=t['ledger'],trial_id=t['trial_id'],bridge_id=t['bridge_id'],
            arm=t['arm'],seed=t['seed'],L0=c['L0'],L1=c['L1'],L2=c['L2'],L3=c['L3'],
            diagnostic_uq_calls=c['diagnostic_uq_calls'],perturbed_solves=c['diagnostic_uq_calls'],
            **timing(t),prompt_tokens=c['prompt_tokens'],
            completion_tokens=c['completion_tokens'],total_tokens=c['total_tokens'],
            pigp_screened=c['pigp_screened'],pigp_abstained=c['pigp_abstained'],
            live_recipes=sum(turn['received'] for turn in t['turns']),
            direct_live_candidates=sum(r['source']=='LLM' for r in t['rows']),
            gp_admissions=len(t['evolution_events']),calibrating=sum(e['status']=='CALIBRATING'
                for e in t['evolution_events']),duplicate_proposals=c['duplicate_proposals'],
            intercepted=a['intercepted'],hallucination_interception_rate=a['interception_rate'],
            eligible_repairs=a['eligible_repairs'],self_heals=a['self_heals'],self_heal_rate=a['self_heal_rate'],
            solved=t['summary']['solved'],hv=t['summary']['hv'],first_s=t['summary']['first_s'],
            engineering_release=False))
    common=dict(prompt_tokens=0,completion_tokens=0,total_tokens=0,pigp_screened=0,pigp_abstained=0,
                diagnostic_uq_calls=0,engineering_release=False)
    for rec in uq:
        s=rec['summary']
        rows.append(dict(common,ledger='A_UQ',trial_id='UQ_'+rec['bridge_id'],bridge_id=rec['bridge_id'],
                    arm='UQ_hardening',L0=s['proposals'],L1=s['nominal_solves'],L2=s['nominal_solves'],L3=0,
                    perturbed_solves=s['perturbed_solves'],wall_clock_s=s['elapsed_s']))
    for record in native:
        c=record['champion']
        rows.append(dict(common,ledger='native',trial_id='L3_'+c['bridge_id'],origin_trial=c['trial_id'],bridge_id=c['bridge_id'],
            arm=c['arm'],seed=c['seed'],L0=0,L1=record['prelock_rechecks'],L2=record['prelock_rechecks'],L3=1,
            perturbed_solves=0,wall_clock_s=record['elapsed_s'],native_pass=record['native_ansys_pass']))
    return rows


def live_slots(trials):
    """Reconcile all wire proposals without scoring surplus suggestions or treating them as repairs."""
    from . import t3_live
    rows=[]
    for t in trials:
        proposals={(p['turn'],p['slot']):p for p in t['proposals'] if p['source']=='LLM'}
        errors={(e['turn'],e['slot']):e for e in t['hallucinations']}
        require(len(errors)==t['audit']['invalid']==t['audit']['intercepted'], 'duplicate issue')
        for packet in t['turns']:
            turn=packet['turn']
            receipt=packet['receipt']
            folder=RUN/'sse'/receipt['call_id']
            parsed=t3_live.decode_answer(ac.read(folder/'record.json')['raw'])
            answers=parsed['recipes']
            require((10<=len(answers)<=12 if t['arm']=='A3' else 3<=len(answers)<=5)
                    and packet['received']==len(answers),'incomplete live packet')
            for slot,recipe in enumerate(answers,1):
                key=(turn,slot)
                proposal=proposals.pop(key,None)
                error=errors.pop(key,None)
                surplus=slot in packet.get('unbudgeted',[])
                require(surplus==(proposal is None),'missing action')
                if surplus:
                    require(packet['after']==protocol.N and not error, 'unexplained surplus action')
                else:
                    require(proposal['recipe']==recipe, 'action differs from wire')
                row=None
                if proposal and proposal['outcome']=='evaluated':
                    row=t['rows'][proposal['index']]
                    require(row['turn']==turn and row['slot']==slot
                            and bool(error)==(row['l2']['verdict']=='FAIL'), 'missed L2 interception')
                if error:
                    require(error['recipe']==recipe and error['pre_acceptance_intercepted']
                            and not (row and row['verified']), 'accepted invalid action')
                rows.append(dict(ledger=t['ledger'],trial_id=t['trial_id'],bridge_id=t['bridge_id'],
                    arm=t['arm'],seed=t['seed'],turn=turn,slot=slot,call_id=receipt['call_id'],
                    wire_sha256=receipt['wire_sha256'],recipe=recipe,
                    hypothesis=parsed['hypotheses'][slot-1] if len(parsed.get('hypotheses',[]))>=slot else None,
                    budget_exhausted=surplus,proposal_outcome=proposal['outcome'] if proposal else 'UNBUDGETED',
                    candidate_index=row['index'] if row else None,
                    charged_L1=int(row is not None),charged_L2=int(row is not None),
                    physics_sha256=row['physics_sha256'] if row else None,
                    verified=row['verified'] if row else None,l2_verdict=row['l2']['verdict'] if row else None,
                    intercepted=bool(error) if not surplus else None,
                    category=error['category'] if error else None,
                    next_turn_opportunity=error['next_turn_available'] if error else None,
                    healed=error['healed'] if error else None,engineering_release=False))
        require(not proposals and not errors,'unaccounted response slot')
    return rows

