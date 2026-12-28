"""C2-T3-R1 independent verification. Offline mode cannot launch a native solver or a model."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean
from . import RUN,DOC,EVIDENCE,REPORT,ac,require,protocol
from . import t3_campaign as campaign,t3_reports as reports,t3_integrity as proof,native_t3 as native
from .t3_memory import MODES
from . import t3_ancestry,native_accounting,native_recovery,native_units,nominee_uq
from ..m2_core.t3_artifacts import table,put,publish
from ..m2_core import EVIDENCE as M2_EVIDENCE


def fraction(n,d):
    return n/d if d else None


def group_summary(trials):
    values=[]
    for arm in ['A1','A2','A3','A4',*MODES]:
        group=[t for t in trials if t['arm']==arm]
        require(len(group)==(12 if arm in MODES else 24),'trial population')
        summaries=[t['summary'] for t in group]
        ok=[s for s in summaries if s['solved']]
        costs=[t['costs'] for t in group]
        total=lambda k:sum(c[k] for c in costs)
        events=[e for t in group for e in t['evolution_events']]
        invalid=sum(t['audit']['invalid'] for t in group)
        intercepted=sum(t['audit']['intercepted'] for t in group)
        eligible=sum(t['audit']['eligible_repairs'] for t in group)
        healed=sum(t['audit']['self_heals'] for t in group)
        values.append(dict(arm=arm,arm_name=arm if arm in MODES else protocol.ARMS[int(arm[1])-1],
            trials=len(group),solved=len(ok),solved_rate=len(ok)/len(group),
            solved_bridges=sorted({t['bridge_id'] for t in group if t['summary']['solved']}),
            verified=sum(s['verified'] for s in summaries),mean_first25=mean(s['first25'] for s in summaries),
            mean_first_s=mean(s['first_s'] for s in ok) if ok else None,mean_hv=mean(s['hv'] for s in summaries),
            eval_efficiency=mean(s['rate'] for s in summaries),elapsed_s=sum(reports.timing(t)['wall_clock_s'] for t in group),
            L0=total('L0'),L1=total('L1'),L2=total('L2'),L3=total('L3'),duplicates=total('duplicate_proposals'),
            diagnostic_uq_calls=total('diagnostic_uq_calls'),pigp_screened=total('pigp_screened'),
            pigp_abstained=total('pigp_abstained'),events=len(events),
            calibrating=sum(e['status']=='CALIBRATING' for e in events),
            evolved_in_domain=sum(e['status']=='EVOLVED_IN_DOMAIN' for e in events),
            prompt_tokens=total('prompt_tokens'),completion_tokens=total('completion_tokens'),
            total_tokens=total('total_tokens'),live_calls=sum(len(t['turns']) for t in group),
            live_proposals=sum(r['source']=='LLM' for t in group for r in t['rows']),
            invalid=invalid,intercepted=intercepted,interception_rate=fraction(intercepted,invalid),
            eligible_repairs=eligible,self_heals=healed,self_heal_rate=fraction(healed,eligible),engineering_release=False))
    return values


def tables(a,b,uq,native_records,rejected,post_lock):
    attempts=native_accounting.attempts(native_records,rejected)
    group=group_summary(a+b)
    lb=reports.ledger_b(b)
    result=dict(ledger_a_independent_4arm=reports.ledger_a(a),live_proposal_slots=reports.live_slots(a+b),
                ledger_a_trial_summary=reports.independent_trials(a),
                live_recipe_ancestry=[t3_ancestry.evidence(t) for t in a+b if t['turns']],
                ledger_a_hallucination_audit=reports.audit(a),
                ledger_a_paired_statistics=reports.comparisons_a(a),
                ledger_a_uq_robustness=[dict(q['summary'],trace_sha256=q['sha256']) for q in uq],
                ledger_b_streaming_memory=lb,ledger_b_statistics=reports.comparisons(lb),
                ledger_b_hallucination_audit=reports.audit(b),
                arm_summary=group,cost_fidelity_master_ledger=reports.master_rows(a+b,uq,native_records))
    result['native_nominee_uq']=post_lock
    result['native_solver_attempts']=attempts
    result['native_artifact_index']=native_accounting.evidence_index(native_records)
    result['l2_vs_l3_fidelity_table']=native.fidelity(native_records,a)
    native_accounting.master_costs(result['cost_fidelity_master_ledger'],native_records,attempts)
    for cost in result['cost_fidelity_master_ledger']:
        if cost['ledger']!='native':
            continue
        extra=next(item for item in post_lock if item['bridge_id']==cost['bridge_id'])
        cost.update(post_lock_uq_s=extra['elapsed_s'],post_lock_L0=extra['proposals'],
                    post_lock_L1=extra['nominal_solves'],post_lock_L2=extra['nominal_solves'],
                    post_lock_perturbed=extra['perturbed_solves'],native_rechecks=cost['L1'])
        cost['wall_clock_s']+=extra['elapsed_s']
        cost['L0']+=extra['proposals']
        cost['L1']+=extra['nominal_solves']
        cost['L2']+=extra['nominal_solves']
        cost['perturbed_solves']+=extra['perturbed_solves']
    for row in result['l2_vs_l3_fidelity_table']:
        audit=ac.read(Path(row['target'])/'audit.json')
        band=audit['frf_broadband']
        row['l3_mass_t']=audit['mass_kg']/1000
        for axis in ('Z','Y'):
            for damping in (1,3):
                row[f'l3_broadband_{axis.lower()}_{damping}pct']=band[axis+str(damping)]['m36']['acc']
        post=next(x for x in post_lock if x['bridge_id']==row['bridge_id'])
        require(post['nominal_physics_sha256']==row['physics_sha256'],'different native UQ subject')
        row['post_lock_l2_nominal_survival']=post['nominal_p_feasible']
        launches=[x for x in attempts if x['bridge_id']==row['bridge_id']]
        retained,=[x for x in launches if x['retained_for_fidelity']]
        row.update(launches=len(launches),rejected_launches=len(launches)-1,native_input_units=retained['units'],
                   native_input_sha256=retained['input_sha256'],original_input_sha256=retained['original_input_sha256'])
    if rejected:
        result['native_failure']=[dict(bridge_id=x['bridge_id'],trial_id=x['trial_id'],target=x['path'],
               acceptance=x['acceptance'],physics_sha256=x['physics_sha256'],reason='element coefficient ratio',
               warnings=x['log']['warnings'],errors=x['log']['errors'],mapdl_elapsed_s=x['log']['elapsed_s'],
               maximum_force_n=x['corrected_balance']['maximum_force_n'],
               maximum_moment_nmm=x['corrected_balance']['maximum_moment_nmm'],
               provenance=x['command_provenance'],engineering_release=False) for x in rejected]
    events=[dict(event,ledger=t['ledger'],trial_id=t['trial_id'],arm=t['arm'],seed=t['seed'])
            for t in a+b for event in t['evolution_events']]
    require(len({e['event_id'] for e in events})==len(events),'shared event ID')
    result['evolution_events']=events
    return result


def human(v,digits=5):
    return '—' if v is None else f'{v:.{digits}f}'



def postlock_report(data):
    tables=data['tables']
    rows=tables['l2_vs_l3_fidelity_table']
    tests=tables['native_nominee_uq']
    launches=tables['native_solver_attempts']
    rejected=[x for x in launches if not x['retained_for_fidelity']]
    n_diff=sum(not q['same_as_ledger_a_uq'] for q in tests)
    lines=['','### Limits of the comparison','',
        f"The L2 and L3 buckling factors differ by {min(r['lambda_cr_relative_error_pct'] for r in rows):.2f}% "
        f"to {max(r['lambda_cr_relative_error_pct'] for r in rows):.2f}% relative to L3. "
        'The reduced and native buckling factors should be reported separately. '
        'The 1% and 3% damping results below are sensitivity checks outside the 2% decision.', '',
        '| Nominee | L2 λcr | Native λcr | Z, 1% | Y, 1% | Z, 3% | Y, 3% |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        band=' | '.join(f"{r[f'l3_broadband_{axis}_{damping}pct']:.5f}" for damping in (1,3) for axis in ('z','y'))
        lines.append(f"| {r['bridge_id']} | {r['l2_lambda_cr']:.5f} | {r['l3_lambda_cr']:.5f} | {band} |")
    lines+=['','### Additional L1/L2 robustness checks on the locked designs','',
        f"The primary UQ selection and stratified native selection differ on {n_diff} of {len(tests)} bridges. "
        'The post-lock study uses the same 40 perturbations and hardening algorithm. '
        'Only the original locked designs have native evidence. Any alternative in this table is an '
        'exploratory L1/L2 measurement and has no effect on promotion, trial budgets or the Ledger B prefixes.',
        '', '| Bridge | Locked design | Alternative | Δ mass, t | 95% target after search |',
        '|---|---:|---:|---:|---|']
    for q in tests:
        lines.append(f"| {q['bridge_id']} | {q['nominal_p_feasible']:.1%} | {q['hardened_p_feasible']:.1%} | "
                     f"{q['mass_delta_t']:.6f} | {q['robust_target_met']} |")
    lines+=['','### Solver invocations and receipts','',
        f"The {len(rows)} distinct locked designs required {len(launches)} MAPDL invocations. "
        f"{len(rejected)} launches were rejected. Their elapsed MAPDL time was "
        f"{sum(x['elapsed_s'] for x in rejected):.0f} s. The four promoted designs are the denominator "
        'for fidelity. The launch log is native_solver_attempts.csv.',
        '', '| Target | Units | Elapsed, s | Warnings | Errors | Archived .esav | Disposition |',
        '|---|---|---:|---:|---:|---:|---|']
    for x in launches:
        lines.append(f"| {Path(x['target']).name} | {x['units']} | {x['elapsed_s']:.0f} | "
                     f"{x['warnings']} | {x['errors']} | {x['esav_archived']} | {x['disposition']} |")
    if rejected:
        baseline=rejected[0]
        final=next(x for x in launches if x['bridge_id']==baseline['bridge_id'] and x['retained_for_fidelity'])
        lines+=['',f"An element coefficient ratio of {baseline['ratio']:.7g} triggered the F11 warnings. "
            f"Expressing the same equations in cm, daN, tonnes and seconds reduced it to {final['ratio']:.7g}. "
            'The conditioning plan and comparison limits were sealed after diagnosis and before the last launch. '
            'All reported observables were converted back to the original units. The original warning-bearing '
            'results remain ineligible for acceptance. The earlier force imbalance diagnosis is withdrawn. '
            'It paired load sets in sorted JSON key order. The corrected load order reproduces the original deck '
            'byte for byte. See native_failure_F11.md for the rejected command records, the diagnostic '
            'log-check bypass and the numerical comparison. The original failed snapshot is preserved.',
            '',f"Conditioning plan SHA-256 — {data['conditioning']['plan_sha256']}."]
    costs=tables['cost_fidelity_master_ledger']
    lines+=['','## Cost reconciliation','',
        'The master table counts distinct native designs in L3 and all MAPDL invocations in L3_launches. '
        'The native wall interval ends after Boolean verification. It includes interruptions and begins at '
        'the recorded attempt start, or at the original CAD folder creation for the recovered run. '
        'The column wall_clock_s also includes the measured nomination recheck and the separately itemized '
        'post-lock UQ run. The perturbation count covers the Chief corner probes and both UQ cohorts. '
        'A nominal exposure is counted once in each of L1 and L2 when both checks are applied. '
        'These sums exclude offline replay, reporting, and the separate M2 study.',
        '', '| Stage | L0 | L1 | L2 | L3 | Launches | Perturbations | Prompt | Completion | Total tokens | Wall, s |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for label in ('A','B','A_UQ','native','All'):
        records=[x for x in costs if label=='All' or x['ledger']==label]
        totals=[str(sum(x[key] for x in records)) for key in ('L0','L1','L2','L3','L3_launches',
                 'perturbed_solves','prompt_tokens','completion_tokens','total_tokens')]
        lines.append(f"| {label} | {' | '.join(totals)} | {sum(x['wall_clock_s'] for x in records):.2f} |")
    return lines


def report(data):
    tables=data['tables']
    lines=['# C2-T3-R1 bridge inspection vehicle study','','engineering_release = false','',
           '## Scope and evidence','',
           f"The campaign status is {data['status']}. The preregistration SHA-256 is {data['protocol_sha256']}.",
           'All designs are single-layer non-telescopic rail vehicles. Every trial uses its own budget of 24 distinct '
           'compiled physics hashes. Boarding geometry remains locked. The 1.35–3.30 Hz acceleration gate applies '
           'to both Z and Y at 2% damping. The independent L2 gate checks internal clash, portal access, loaded '
           'clearance and deck plate. Static utilization, mass, deflection, buckling, wheel, rail and overturn checks also apply.',
           '', 'The term blind refers to the cold trial inputs. The original 41-design catalogue is disjoint under the '
           'registered similarity test. Earlier campaigns, the supplied design probes and the T1 F06 example preclude '
           'a claim that nobody had seen the geometry. The excluded pilot directory does not contribute observations.',
           '','## Ledger A and independent Order A controls','',
           '| Arm | Solved trials | Verified / L1 | Mean first25 | Mean HV | Efficiency | Calls | Tokens | Seconds |',
           '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in tables['arm_summary']:
        lines.append(f"| {r['arm_name']} | {r['solved']} / {r['trials']} | {r['verified']} / {r['L1']} | "
                     f"{r['mean_first25']:.3f} | {r['mean_hv']:.6f} | {r['eval_efficiency']:.3%} | {r['live_calls']} | "
                     f"{r['total_tokens']} | {r['elapsed_s']:.2f} |")
    lines+=['','The first verified evaluation has index 1 through 24. Failures receive 25. Elapsed time to the first '
            'success is blank for unresolved trials. The 3-D HV is the normalized union of minimization boxes for mass '
            'in tonnes, stress in MPa and larger Z/Y acceleration. The reference is (24, 300, 6.6). Unsolved trials '
            'have zero dominated volume. Efficiency counts verified candidates divided by the fixed budget. Seconds are '
            'summed trial wall times, so overlapping Python trials contribute independently. Each wall time runs '
            'from the earliest trial start or live request through the recorded completion, including interruptions. '
            'The original trial timer and separate model latency are also exported. '
            'The interrupted F04 single-shot and Chief trials for seed 313 were both unsolved.',
            '', '### Exploratory Ledger A contrasts', '',
            'Each bridge supplies one difference averaged over the two paired seeds. These additional tests '
            'were specified after the trial run. Their family of 24 comparisons is separate from the '
            'preregistered twelve Ledger B tests. The full results are in ledger_a_paired_statistics.csv.',
            '', '| Difference | Outcome | Mean | Bootstrap 95% CI | Sign-flip p | Holm p |',
            '|---|---|---:|---:|---:|---:|']
    for r in tables['ledger_a_paired_statistics']:
        if r['contrast'].startswith('A4'):
            lo,hi=r['bootstrap_ci_95']
            lines.append(f"| {r['contrast']} | {r['metric']} | {r['estimate']:.6g} | [{lo:.6g}, {hi:.6g}] | "
                         f"{r['p']:.6g} | {r['holm']:.6g} |")
    lines+=['','## Live controls, active learning and repair','',
            '| Arm | Screened | Abstained | Admitted | Calibrating | Evolved | Intercepted / invalid | Healed / eligible |',
            '|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in tables['arm_summary']:
        lines.append(f"| {r['arm']} | {r['pigp_screened']} | {r['pigp_abstained']} | {r['events']} | "
                     f"{r['calibrating']} | {r['evolved_in_domain']} | {r['intercepted']} / {r['invalid']} | "
                     f"{r['self_heals']} / {r['eligible_repairs']} |")
    slots=tables['live_proposal_slots']
    surplus=[s for s in slots if s['budget_exhausted']]
    lines+=['',f"Of {len(slots)} recipes in the original streamed responses, {len(surplus)} arrived in slots "
            'beyond the 24th evaluation. These slots are identified in live_proposal_slots.csv. They received '
            'no L1 or L2 acceptance and do not enter the measured interception rates. The table also '
            'identifies duplicate proposals and the fate of every charged recipe.']
    ancestry=tables['live_recipe_ancestry']
    fragments=[x['trial_id'] for x in ancestry if x['method']=='single_shot_fragments']
    amended=[x['trial_id'] for x in ancestry if x['method']=='expanded_mutation_parents']
    a3=[x for x in ancestry if x['arm']=='A3']
    require(all(not x['continuation_deviation'] or x['arm']=='A3' for x in ancestry),
            'unexpected non-A3 amendment')
    lines+=['','### Single-shot continuation and protocol deviation','',
            f"Of {len(a3)} A3 trials, {len(fragments)} used fragments because all full recipes were rejected. "
            f"The affected trials were {', '.join(fragments)}. Legal single actions and consecutive pairs were "
            'extracted in response order. Those evaluations are labelled seeded mutations. They are excluded '
            'from the count of direct Chief or blind suggestions.',
            '',f"In {len(amended)} further A3 trials, seeded mutations also drew from previous mutations. "
            'These trials deviate from the frozen direct-parent implementation. The continuation runner was added '
            'after preregistration. It used no additional live calls, tool outputs or feasibility ranking. '
            'The original protocol and wire receipts are preserved. The ancestry CSV identifies every parent, '
            'fragment, action ID and source hash and the verifier reproduces the seeded draws. '
            'The A3 comparison therefore describes the executed single-shot plus seeded-mutation policy. '
            'It cannot establish the performance of a uniform direct-parent-only policy.',
            '',f"Continuation source SHA-256 — {data['source_sha256']['r1_executor.py']}.",
            '','Each Chief trial includes a measured four-cell interaction and a separate perturbed diagnostic on '
            'each turn. In this fixed-budget comparison, every distinct candidate receives the real solve. The online '
            'bank accepts converged L2-clear cases, including mechanically infeasible cases. The latter are useful '
            'negative observations. Before and after errors are assimilation measurements at the new sample. Held-out '
            'errors appear in the M2 study. Failed grammar costs zero L1. A collision found in an analyzed graph costs '
            'one evaluation and cannot become verified or enter the bank. Repair means a valid, L2-clear candidate in '
            'the corresponding slot on the next turn. The rate is undefined when there was no next-turn opportunity.',
            '','## Prefix-only counterfactuals','',
            'Only Order_A with seed 313 ran in Ledger B. All three arms used independent live calls. The two memory '
            'treatments received the same eligible, ranked prior M_None contexts. The placebo permuted remedies '
            'among those contexts. Sources are restricted to completed earlier arrivals. A short or empty prefix '
            'can make the counterfactual identical. The population is twelve bridges, with no replication by trial turns.',
            '',f"Arrival order — {', '.join(protocol.ORDERS['Order_A'])}.",
            '', '| Difference | Outcome | Mean | Bootstrap 95% CI | Sign-flip p | Holm p |',
            '|---|---|---:|---:|---:|---:|']
    for r in tables['ledger_b_statistics']:
        lo,hi=r['bootstrap_ci_95']
        lines.append(f"| {r['contrast']} | {r['metric']} | {r['estimate']:.6g} | [{lo:.6g}, {hi:.6g}] | "
                     f"{r['p']:.6g} | {r['holm']:.6g} |")
    significant=sum(r['holm']<=.05 for r in tables['ledger_b_statistics'])
    placebo=[r for r in tables['ledger_b_streaming_memory'] if r['memory_mode']=='M_Shuffled']
    lines+=['',f'All 4,096 sign flips were enumerated for each contrast. Holm correction spans the twelve tests. '
            f'{significant} tests reached adjusted p ≤ 0.05. The confidence intervals use 30,000 paired bootstrap draws. '
            f'{sum(r["mismatched_lessons"]==0 for r in placebo)} arrivals received no mismatched remedy. '
            'A negative difference favors the first arm on first25, and a positive one favors it for the other outcomes. '
            'The shared prefixes and single arrival order limit causal interpretation of these exploratory estimates.',
            '', '## Simultaneous uncertainty','',
            'Each available nominal winner uses the registered 16 corners and 24 independently stratified LHS points. '
            'The same structure retains its modal basis and factorized stiffness, with loads, support displacements, '
            'Ritz buckling, clearance and damped responses evaluated at each point. A measured survival below 95% '
            'activates an additional search. The same 40 points select and assess the alternative, so the hardened '
            'rate is exploratory and may be optimistic.',
            '','| Bridge | Nominal | Alternative | Δ mass, t | Result |','|---|---:|---:|---:|---|']
    for r in tables['ledger_a_uq_robustness']:
        note='no verified nominal' if not r['M'] else ('target reached' if r['robust_target_met'] else 'below target')
        lines.append(f"| {r['bridge_id']} | {human(r.get('nominal_p_feasible'),3)} | "
                     f"{human(r.get('hardened_p_feasible'),3)} | {human(r.get('mass_delta_t'))} | {note} |")
    lines+=['','## Native confirmation','']
    if data['champions']:
        rows=tables['l2_vs_l3_fidelity_table']
        lines+=['All four nominees were locked before any native export. Stock STEP collision metrics, '
                'T1 Boolean unions and loaded sweeps are separate measurements. Relative differences are '
                '100 times the absolute L2 versus L3 difference divided by the absolute L3 measurement.',
                '','| Bridge | Stratum | Stress, MPa | Live arm | f1, Hz | Z | Y | λcr | Wheel, kN | A / B | Sweep, mm | Pass |',
                '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|']
        for r in rows:
            cells=' | '.join(human(r['l3_'+k]) for k in native.METRICS)
            lines.append(f"| {r['bridge_id']} | {r['stratum']} | {cells} | {r['layer_a_solids']} / "
                         f"{r['layer_b_solids']} | {human(r['loaded_sweep_margin_mm'],4)} | {r['native_ansys_pass']} |")
        lo,hi=rows[0]['l2_to_l3_false_pass_wilson_95']
        lines+=['',f"The observed L2 to L3 false-pass rate was {rows[0]['l2_to_l3_false_pass_rate']:.2%}. "
                 f"Wilson 95% interval [{lo:.3%}, {hi:.3%}]. This small, selected sample cannot support engineering release."]
        for r in rows:
            if r['failed_checks']:
                lines.append(f"- {r['bridge_id']} failed {', '.join(r['failed_checks'])}.")
    else:
        lines.append(data['blocker'])
    lines+=postlock_report(data)
    lines+=['','## Reproducibility','',f"Runtime root — {RUN}",f"Verified live receipts — {data['live_receipts']}",
            f"Pending WLB entries — {data['pending']}",'',
            'The current public evidence is docs/deep_span_m3_blind_evidence.json. Its identical read-only '
            'runtime copy is in verified_snapshots with the embedded SHA-256 as its filename. '
            'The earlier evidence.json at the runtime root records the superseded failed attempt.',
            '','Every CSV row carries the release lock. The JSON evidence '
            'includes the hashes of all exported tables and individual runtime traces. The native artifact index '
            'also binds the two upstream T1 walkway intermediates per design that have no release field '
            'to their non-release proof. Their original bytes are unchanged.']
    return ('\n'.join(lines)+'\n').encode('utf-8')



def inventory(digest):
    require({p.name for p in (RUN/'ledger_a').glob('*.json')}==
            {campaign.path_a(*j).name for j in campaign.jobs_a()},'unexpected Ledger A trial')
    require({p.name for p in (RUN/'ledger_b').glob('*.json')}==
            {campaign.path_b(fid,mode).name for fid in protocol.IDS for mode in MODES},'unexpected Ledger B trial')
    a,b=campaign.load_a(digest),campaign.load_b(digest)
    ids=proof.trials_integrity(a,b,digest)
    uq=reports.uq_records()
    for record in uq:
        proof.uq_integrity(record,a,digest)
    return a,b,uq,ids


def evidence_bundle():
    digest=protocol.frozen()
    a,b,uq,ids=inventory(digest)
    lock=native.load_lock(digest,a)
    native_records=native.native_records(lock)
    rejected=proof.native_integrity(native_records,lock,a)
    flagship=native.flagship(native_records,a)
    require(flagship['failure_regime']=='topological_switch_required' and
            max(flagship['baseline']['broadband_frf_z'],flagship['baseline']['broadband_frf_y'])>6.0
            and flagship['l2_final']['verdict']=='PASS','incomplete 6.3.1 trajectory')
    proof.release_lock(flagship)
    artifacts={'promotions.json':ac.encode(lock),
               'flagship_6_3_1_trajectory.json':ac.encode(flagship),
               'flagship_6_3_1_trajectory.md':native.flagship_md(flagship)}
    if rejected:
        correction,markdown=native_accounting.correction(native_records)
        proof.release_lock(correction)
        artifacts.update({'native_failure_F11.json':ac.encode(correction),
                          'native_failure_F11.md':markdown,
                          'native_conditioning_plan.json':native_recovery.PLAN.read_bytes(),
                          'native_unit_comparison.json':native_recovery.OBSERVED.read_bytes()})
    post_lock=nominee_uq.checked(lock,a)
    artifacts['native_nominee_uq_plan.json']=nominee_uq.PLAN.read_bytes()
    all_tables=tables(a,b,uq,native_records,rejected,post_lock)
    for name,rows in all_tables.items():
        artifacts[name+'.csv']=table(rows)
    proof.release_lock(all_tables)
    sources=[Path(module.__file__) for module in (native,proof,reports,native_accounting,
                                                native_recovery,native_units,t3_ancestry,nominee_uq)]
    sources.extend([Path(__file__),Path(__file__).with_name('r1_executor.py')])
    pending=ac.status()['pending']
    passes=sum(r['native_ansys_pass'] for r in native_records)
    passed=(len(native_records)==passes==4 and pending==0 and flagship['native_pass'])
    status='PASS' if passed else 'NATIVE_FAILURE'
    snapshot=dict(schema=protocol.SCHEMA,protocol_sha256=digest,status=status,engineering_release=False,
                  blocker=None if passed else 'One or more native acceptance checks failed',
                  champions=len(native_records),native_passes=passes,ledger_a_trials=len(a),ledger_b_trials=len(b),
                  ledger_a_rows=len(all_tables['ledger_a_independent_4arm']),live_receipts=len(ids),
                  fidelity_rows=len(native_records),uq_rows=len(uq),pending=pending,runtime=str(RUN),
                  native_launches=len(all_tables['native_solver_attempts']),rejected_launches=len(rejected),
                  archived_esav=sum(len(rec['esav_files']) for rec in native_records),
                  flagship_bridge=flagship['bridge_id'],lock_sha256=ac.sha(native.LOCK),
                  tables=all_tables,native_records=native_records,source_sha256={p.name:ac.sha(p) for p in sources},
                  m2_evidence_sha256=ac.sha(M2_EVIDENCE),trial_sha256={t['trial_id']:t['sha256'] for t in a+b},
                  artifacts_sha256={k:hashlib.sha256(v).hexdigest() for k,v in artifacts.items()})
    if rejected:
        snapshot['conditioning']=dict(earlier_snapshot=correction['historical_snapshot'],
             earlier_sha256=correction['historical_snapshot_sha256'],plan_sha256=correction['plan_sha256'],
             comparison_sha256=correction['comparison_sha256'],corrected_diagnosis=correction['sha256'],
             engineering_release=False)
    snapshot['continuation_deviations']=[r['trial_id'] for r in all_tables['live_recipe_ancestry']
                                        if r['continuation_deviation']]
    rendered=report(snapshot)
    snapshot['report_sha256']=hashlib.sha256(rendered).hexdigest()
    snapshot['sha256']=ac.seal(snapshot)
    return snapshot,artifacts,rendered


def verify(assemble=False):
    data,artifacts,rendered=evidence_bundle()
    path=RUN/'verified_snapshots'/(data['sha256']+'.json')
    if assemble:
        put(RUN,path,data)
        for name,raw in artifacts.items():
            publish(RUN,DOC/name,raw)
        publish(RUN,EVIDENCE,data)
        publish(RUN,REPORT,rendered)
    native.immutable(path)
    require(ac.sha(path)==ac.sha(EVIDENCE) and ac.read(path)==json.loads(ac.encode(data)),
            'evidence mismatch')
    require(ac.sha(REPORT)==data['report_sha256'],'report mismatch')
    for name,sha in data['artifacts_sha256'].items():
        require(ac.sha(DOC/name)==sha,'export mismatch '+name)
    return {k:data[k] for k in ('status','schema','champions','native_passes','ledger_a_trials','ledger_b_trials',
                              'ledger_a_rows','uq_rows','live_receipts','native_launches','rejected_launches',
                              'archived_esav','flagship_bridge','pending','blocker','sha256','engineering_release')}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--offline',action='store_true')
    mode.add_argument('--assemble',action='store_true')
    args=parser.parse_args()
    output=verify(args.assemble)
    print(json.dumps(output,ensure_ascii=False))
    raise SystemExit(0 if output['status']=='PASS' else 1)
