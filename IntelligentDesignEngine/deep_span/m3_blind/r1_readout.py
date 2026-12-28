"""Post-study readout from the locked ledgers, independent checks and acceptance receipts."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import json
import csv
from math import sqrt, isclose, isfinite
from ..m2_core.pigp_active_learning import CHANNELS
from statistics import mean
from datetime import datetime

from . import RUN,ROOT,DOC,EVIDENCE,REPORT,ac,require
from .review_page import sealed
from ..m2_core import EVIDENCE as M2
from ..m2_core.t3_artifacts import put, publish, table

FIELDS=('stress_mpa','live_arm_ratio','f1_walk_hz','broadband_frf_z','broadband_frf_y','lambda_cr','wheel_kn')



def held_out(bench):
    """Recover channel-specific scores independently from the individual predictions."""
    path=M2.parent/'m2_core'/'pigp_out_of_fold_predictions.json'
    data=ac.read(path)
    require(ac.sha(path)==bench['files'][path.name] and data['engineering_release'] is False,
            'held-out file')
    labels={x['physics_sha256']:x['bridge_id'] for x in bench['tables']['initial_topology_prescreen']}
    samples=bench['samples']
    ids=[labels[q['physics_sha256']] for q in samples]
    source=data['rows']
    results=[]
    for model in bench['tables']['surrogate_baseline_comparison']:
        batch=sorted([r for r in source if r['model']==model['model']],key=lambda r:r['row_index'])
        require(len(batch)==len(samples)==model['n'],'missing held-out sample')
        for index,(obs,sample) in enumerate(zip(batch,samples,strict=True)):
            permitted=[i for i,bridge in enumerate(ids) if bridge!=ids[index]]
            require(obs['row_index']==index and obs['bridge_id']==ids[index] and
                    obs['physics_sha256']==sample['physics_sha256'] and obs['target']==sample['y'] and
                    sorted(obs['train_indices'])==permitted and set(obs['train_bridge_ids'])==
                    set(ids)-{ids[index]},'held-out observation identity')
        by_model=[]
        for j,key in enumerate(CHANNELS):
            y=[q['target'][j] for q in batch]
            centre=mean(y)
            err=[q['prediction']['mean'][key]-v for q,v in zip(batch,y,strict=True)]
            sd=[q['prediction']['std'][key] for q in batch]
            require(all(s>0 and isfinite(s) for s in sd),'invalid predictive uncertainty')
            total=sum((v-centre)**2 for v in y)
            count=sum(abs(x)<=1.96*s for x,s in zip(err,sd,strict=True))
            by_model.append(dict(model=model['model'],channel=key,n=len(y),held_out_bridges=len(set(ids)),
                MAE=mean(map(abs,err)),RMSE=sqrt(mean(x*x for x in err)),bias=mean(err),
                R2=1-sum(x*x for x in err)/total if total else None,covered_95=count,PICP_95=count/len(y),
                mean_interval_width=3.92*mean(sd),maximum_abs_error=max(map(abs,err)),
                engineering_release=False))
        require(isclose(mean(x['MAE'] for x in by_model),model['MAE']) and
                isclose(sqrt(mean(x['RMSE']**2 for x in by_model)),model['RMSE']) and
                isclose(mean(x['PICP_95'] for x in by_model),model['PICP_95']),'pooled metrics mismatch')
        results.extend(by_model)
    require(len(results)==len(CHANNELS)*len({r['model'] for r in source}),'unaccounted model')
    return results


def direct_proposals(records):
    slots=records['live_proposal_slots']
    trials=records['ledger_a_trial_summary']+records['ledger_b_streaming_memory']
    groups=[]
    for arm in dict.fromkeys(q['arm'] for q in slots):
        block=[r for r in slots if r['arm']==arm]
        subset=[x for x in trials if x['arm']==arm]
        direct=[r for r in block if r['proposal_outcome']=='evaluated']
        counts=Counter(q['proposal_outcome'] for q in block)
        require(sum(t['direct_live_candidates'] for t in subset)==len(direct) and
                all(r['charged_L1'] and r['charged_L2'] for r in direct),'live slot charging')
        groups.append(dict(ledger=subset[0]['ledger'],arm=arm,trials=len(subset),turns=len({r['call_id'] for r in block}),
                returned_slots=len(block),surplus=counts['UNBUDGETED'],grammar=counts['grammar'],
                unknown_action=counts['unknown_action'],duplicates=counts['duplicate'],
                direct_solves=len(direct),direct_min=min(t['direct_live_candidates'] for t in subset),
                direct_max=max(t['direct_live_candidates'] for t in subset),
                direct_clashes=sum(q['category']=='L2_clash' for q in direct),
                direct_verified=sum(bool(q['verified']) for q in direct),
                trials_with_verified_direct=len({q['trial_id'] for q in direct if q['verified']}),
                verified_all_sources=sum(t['verified_count'] for t in subset),
                total_charged=sum(t['l1_evals'] for t in subset),engineering_release=False))
    for q in groups:
        require(q['returned_slots']==sum(q[k] for k in ('surplus','grammar','unknown_action','duplicates','direct_solves')),
                'undisclosed slots')
    return groups


def repeat_counts(repeats):
    path=DOC/'offline_recheck_rows.csv'
    require(ac.sha(path)==repeats['row_table_sha256'] and
            ac.sha(DOC/'offline_recheck_costs.csv')==repeats['cost_table_sha256'],'nominal recheck drift')
    counts=Counter()
    matches=Counter()
    source=[]
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            checks=json.loads(row['checks'])
            require(row['engineering_release']=='False' and all(checks.values())==(row['comparable']=='True'),
                    'comparison status')
            for k,v in checks.items():
                if k=='diagnostics' and not json.loads(row['tool_comparisons']):
                    continue
                counts[k]+=1
                matches[k]+=int(v)
            for turn in json.loads(row['tool_comparisons']):
                for k,v in turn['tools'].items():
                    counts[k]+=1
                    matches[k]+=int(v)
            if not all(checks.values()):
                source.append([row['trial_id'],int(row['index'])])
    require(source==repeats['mismatches'] and counts['status']==repeats['rows'],'comparison completeness')
    return [dict(check=k,examined=n,matching=matches[k],mismatched=n-matches[k],engineering_release=False)
            for k,n in counts.items()]


def channels(study):
    rows=[]
    for k in FIELDS:
        fidelity=study['tables']['l2_vs_l3_fidelity_table']
        errors=[r[k+'_relative_error_pct'] for r in fidelity]
        rows.append(dict(channel=k,n=len(errors),mean_error_pct=mean(errors),
            maximum_error_pct=max(errors),minimum_error_pct=min(errors),
            signed_mean_L2_minus_L3=mean(r['l2_'+k]-r['l3_'+k] for r in fidelity),
            engineering_release=False))
    return rows



def streaming_evidence(study):
    """Expose individual B candidates and paired lesson provenance, without adding any A inputs."""
    records=study['tables']['ledger_b_streaming_memory']
    by_key={}
    detail=[]
    for r in records:
        source=sealed(RUN/'ledger_b'/(r['trial_id']+'.json'))
        require(r['ledger']==source['ledger']=='B' and source['sha256']==r['trace_sha256']
                ==study['trial_sha256'][r['trial_id']] and r['arm']==source['arm']
                and r['protocol_sha256']==study['protocol_sha256']==source['protocol_sha256']
                and r['position']==source['position'] and r['bridge_id']==source['bridge_id']
                and r['lesson_count']==len(source['priors']) and r['seed']==source['seed']==313
                and not r['future_memory_visible'] and not r['same_bridge_memory_visible'],'B trial identity')
        key=(r['position'],r['arm'])
        require(key not in by_key and len(source['rows'])==len({q['physics_sha256'] for q in source['rows']})==24,
                'B trial budget')
        by_key[key]=source
        for q in source['rows']:
            checks=q['l2']
            detail.append(dict(ledger=source['ledger'],order=r['order'],arrival=r['arrival'],bridge_id=r['bridge_id'],
                arm=r['arm'],seed=r['seed'],trial_id=r['trial_id'],trace_sha256=r['trace_sha256'],
                intervention_sha256=r['intervention_sha256'],lessons=r['lesson_count'],
                l2_verdict=checks['verdict'],internal_mm3=checks['clash_guard']['internal_mm3'],
                bridge_mm3=checks['clash_guard']['bridge_mm3'],deck_plate=checks['flags']['deck_plate'],
                loaded_clearance=checks['flags']['loaded_clearance'],event_id=q['pigp'].get('event_id'),
                surrogate_status=q['pigp']['status'],engineering_release=False,
                **{k:q[k] for k in ('index','turn','slot','source','recipe','topology_family','physics_sha256',
                    'structural_graph_sha256','seconds','verified','failures','solver_converged','interface_lock',
                    'mass_t','stress_mpa','live_arm_ratio','live_bay_ratio','f1_walk_hz','f2_hz','broadband_frf_z',
                    'broadband_frf_y','lambda_cr','wheel_kn','rail_kn','seat_kn','k_nom','k_105','k_park')}))
    require(len(by_key)==36 and len(detail)==864,'B trial count')
    witnesses=[]
    arrivals=[]
    earlier={}
    previous=None
    for position in range(12):
        control,shuffled,causal=[by_key[position,mode] for mode in ('M_None','M_Shuffled','M_TrueCausalSoft')]
        cohort=[control,shuffled,causal]
        bridge=control['bridge_id']
        started=min(datetime.fromisoformat(t['received_utc']) for t in cohort)
        require(all(t['bridge_id']==bridge for t in cohort) and not control['priors'] and
                (previous is None or previous<=started),'B order barrier')
        one,two=[t['turns'][0]['receipt'] for t in (shuffled,causal)]
        require(one['call_id']!=two['call_id'] and one['wire_sha256']!=two['wire_sha256'],'B call identity')
        contexts=[q['memory_id'] for q in causal['priors']]
        permuted=[q['recipe_memory_id'] for q in shuffled['priors']]
        require(len(set(contexts))==len(contexts) and sorted(contexts)==sorted(permuted),'placebo multiset')
        before=len(witnesses)
        for rank,(q,v) in enumerate(zip(causal['priors'],shuffled['priors'],strict=True),1):
            held=('source_bridge','memory_id','mechanism','rank_weight','advisory_only')
            require(all(q[k]==v[k] for k in held) and q['advisory_only'] and q['memory_id']==q['recipe_memory_id']
                    and q['source_bridge']==q['recipe_source'],'B context drift')
            c,recipe=earlier[q['memory_id']],earlier[v['recipe_memory_id']]
            require(c['physics_sha256']==q['mechanism']['source_physics'] and c['recipe']==q['recipe']
                    and recipe['recipe']==v['recipe'] and c['bridge_id']==q['source_bridge']
                    and recipe['bridge_id']==v['recipe_source'] and
                    max(c['position'],recipe['position'])<position,'B source link')
            witnesses.append(dict(ledger='B',order='Order_A',arrival=position+1,bridge_id=bridge,rank=rank,
                causal_id=q['memory_id'],shuffled_id=v['recipe_memory_id'],causal_trial=c['trial_id'],
                shuffled_recipe_trial=recipe['trial_id'],causal_source_arrival=c['position']+1,
                shuffled_source_arrival=recipe['position']+1,causal_index=c['index'],shuffled_index=recipe['index'],
                causal_physics=c['physics_sha256'],shuffled_physics=recipe['physics_sha256'],
                causal_recipe=q['recipe'],shuffled_recipe=v['recipe'],mechanism_sha256=ac.seal(q['mechanism']),
                rank_weight=q['rank_weight'],different_recipe=q['recipe']!=v['recipe'],
                different_action_set=sorted(q['recipe'])!=sorted(v['recipe']),
                different_source_bridge=c['bridge_id']!=recipe['bridge_id'],engineering_release=False))
        batch=witnesses[before:]
        arrivals.append(dict(ledger='B',order='Order_A',arrival=position+1,bridge_id=bridge,
            eligible_prior_bridges=position,prior_batch_end_utc=previous.isoformat() if previous else None,
            earliest_start_utc=started.isoformat(),separation_s=(started-previous).total_seconds() if previous else None,
            lesson_count=len(batch),recipe_changes=sum(x['different_recipe'] for x in batch),
            changed_action_sets=sum(x['different_action_set'] for x in batch),
            across_source_bridge=sum(x['different_source_bridge'] for x in batch),
            shuffled_initial_prompt_tokens=one['usage']['prompt_tokens'],
            causal_initial_prompt_tokens=two['usage']['prompt_tokens'],
            initial_token_difference=one['usage']['prompt_tokens']-two['usage']['prompt_tokens'],
            shuffled_initial_wire=one['wire_sha256'],causal_initial_wire=two['wire_sha256'],
            engineering_release=False))
        previous=max(datetime.fromisoformat(t['completed_utc']) for t in cohort)
        events={e['verified_physics_sha256']:e for e in control['evolution_events']}
        for q in control['rows']:
            if q['verified'] and q['pigp']['admitted'] and q['recipe']:
                ev=events[q['physics_sha256']]
                key=ev['new_causal_memory_id']
                require(key not in earlier and ev['zero_clash_verified'] and q['l2']['verdict']=='PASS',
                        'B ambiguous verified donor')
                earlier[key]=dict(physics_sha256=q['physics_sha256'],bridge_id=bridge,position=position,
                                  recipe=q['recipe'],trial_id=control['trial_id'],index=q['index'])
    return detail,arrivals,witnesses


def groups(study):
    ledger=study['tables']['ledger_a_independent_4arm']
    trials=study['tables']['ledger_a_trial_summary']
    out=[]
    for fid in sorted({q['bridge_id'] for q in ledger}):
        rows=[x for x in ledger if x['bridge_id']==fid]
        valid=[x for x in rows if x['verified']]
        geometry=[x for x in rows if x['l2_verdict']=='PASS']
        t=[x for x in trials if x['bridge_id']==fid]
        require(len(t)==8 and len(rows)==192,'incomplete A')
        lightest=min(valid,key=lambda r:(r['mass_t'],r['trial_id'],r['index'])) if valid else None
        record=dict(bridge_id=fid,evaluations=len(rows),distinct_physics=len({x['physics_sha256'] for x in rows}),
                    l2_pass=len(geometry),verified=len(valid),solved_trials=sum(x['solved'] for x in t),
                    solved_by_arm={arm:sum(x['solved'] for x in t if x['arm']==arm) for arm in ('A1','A2','A3','A4')},
                    fail_counts=dict(Counter(k for q in rows for k in q['failures'])),
                    minimum_l2_clear_z=min((x['broadband_frf_z'] for x in geometry),default=None),
                    minimum_l2_clear_peak=min((max(x['broadband_frf_z'],x['broadband_frf_y']) for x in geometry),default=None),
                    engineering_release=False)
        record.update({'lightest_'+k:lightest[k] if lightest else None for k in (
            'mass_t','trial_id','index','recipe','physics_sha256','broadband_frf_z','broadband_frf_y','k_nom','k_105')})
        out.append(record)
    return out


def reference(lines,probe,by_bridge):
    q=probe['f03_user_supplied']['observation']
    g=probe['f03_same_sections_original_ballast']['geometry']
    a=probe['f03_frozen_brief_pair']['original']
    b=probe['f03_frozen_brief_pair']['ballast_removed_only']
    best=next(v for v in by_bridge if v['bridge_id']==q['bridge_id'])
    f06=probe['f06_t1_reference']
    lines+=['','## Compact mechanism and reference probes','',
        'The reference calculations occurred after the native lock. They entered neither search ledger, '
        'the training data, the nomination rule nor the native queue. The reference receipt is [reference_check.json](reference_check.json).',
        '',f"The original F03 brief had {a['l2']['clash_guard']['internal_mm3']:,.0f} mm³ of lower-tie and tray overlap. "
        f"Changing only ballast to zero removed that overlap and left Z at {b['broadband_frf_z']:.5f}. "
        f"The externally supplied sections with the original ballast had {g['clash_guard']['internal_mm3']:,.0f} mm³ "
        'of overlap. These two observations use different sections.',
        '',f"The supplied zero-ballast design weighs {q['mass_t']:.6f} t. Its first four modes were "
        f"{', '.join(format(v,'.6f') for v in q['metrics']['hz'][:4])} Hz. Its Z/Y peaks were "
        f"{q['broadband_frf_z']:.6f} and {q['broadband_frf_y']:.6f}, stress was {q['stress_mpa']:.5f} MPa "
        f"and the Ritz buckling factor was {q['lambda_cr']:.5f}. All geometric gates passed. The nominal and "
        f"105% stability factors of {q['k_nom']:.6f} and {q['k_105']:.6f} both missed the 1.50 limit.",
        '',f"The lightest independently verified F03 design in Ledger A was {best['lightest_mass_t']:.6f} t from "
        f"{best['lightest_trial_id']}, evaluation {best['lightest_index']+1}. Its nominal and 105% factors were "
        f"{best['lightest_k_nom']:.6f} and {best['lightest_k_105']:.6f}.",
        '',f"Original T1 F06 fast Z/Y were {f06['screen']['Z']['acc']:.6f} and {f06['screen']['Y']['acc']:.6f}. "
        f"The T1 native broadband peaks were {f06['native_2pct']['Z']:.6f} and {f06['native_2pct']['Y']:.6f}. "
        'The previous steel-deck reference has its own tower definition. The R1 F06 trial starts from the '
        'registered hybrid brief. Its native nominee was selected from the independent A trials.']



def model_tables(lines,predictions,recipes):
    lines+=['','### Held-out performance by channel','',
        'Each entry uses the same 36 observations. The 12 outer tests held out whole bridges. '
        'The following table keeps each target in its own units. It compares actual prediction error with '
        'the nominal 95% intervals. The underlying [individual predictions](../m2_core/pigp_out_of_fold_predictions.json) '
        'include the training bridge IDs and sample indices for each prediction.','',
        '| Channel | PI-GP MAE | PI-GP RMSE | PI-GP R² | Covered / 36 | Lowest RMSE | Model |',
        '|---|---:|---:|---:|---:|---:|---|']
    for name in CHANNELS:
        group=[r for r in predictions if r['channel']==name]
        best=min(group,key=lambda r:r['RMSE'])
        ours=next(q for q in group if q['model']=='PI-GP')
        lines.append(f"| {name} | {ours['MAE']:.6f} | {ours['RMSE']:.6f} | {ours['R2']:.6f} | "
                     f"{ours['covered_95']} | {best['RMSE']:.6f} | {best['model']} |")
    lines+=['', 'PI-GP improves on the direct GP in five RMSE channels. The direct GP has the lower Y error. '
        'The negative held-out Z R² limits reliance on the residual model near the acceleration threshold. '
        'The table of [all five models](held_out_by_channel.csv) includes bias and interval width.',
        '', '### Live proposals and credited evaluations','',
        '| Arm | Returned | Surplus | Grammar or ID | Duplicate | Direct L1 | Range per trial | Clashes | Direct verified | Verified, all sources |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in sorted(recipes,key=lambda r:r['arm']):
        lines.append(f"| {r['arm']} | {r['returned_slots']} | {r['surplus']} | {r['grammar']+r['unknown_action']} "
                     f"| {r['duplicates']} | {r['direct_solves']} | {r['direct_min']}–{r['direct_max']} | "
                     f"{r['direct_clashes']} | {r['direct_verified']} | {r['verified_all_sources']} |")
    lines+=['','Direct L1 counts are distinct proposals from live replies in each trial. '
        'A detected clash consumes a solved slot and prevents acceptance. The all-source totals also include '
        'factorial probes and seeded mutations. The [slot summary](live_proposal_breakdown.csv) separates '
        'returned slots, direct solves and verification. Direct counts can be lower than 16 when a Chief '
        'encounters repeated invalid actions. Two single-shot trials had no accepted full recipe. '
        'The primary report describes their protocol deviation and the additional mutation parents used in 19 other trials.']


def repeat_tables(lines,repeats,checks,ens,ties):
    lines+=['', '### Repeated measurements and exact labels', '',
        'The nominal comparison applies a relative tolerance of 10⁻⁷ and an absolute tolerance of 10⁻⁹ to '
        'floating-point fields. Identities, categorical values, geometry flags, and the final gate have exact comparisons. '
        'The diagnostics row counts the selected designs per trial. Tool rows count the turns for those designs.','',
        '| Check | Examined | Matched | Mismatches |','|---|---:|---:|---:|']
    for q in checks:
        lines.append(f"| {q['check']} | {q['examined']} | {q['matching']} | {q['mismatched']} |")
    lines+=['',f"The nominal repeat retained status **{repeats['status']}**. The largest stress deviation was "
        f"{repeats['max_difference']['stress_mpa']:.5g} MPa. The smallest verified structure and truck clearances were "
        f"{repeats['minimum_checked_structure_mm']:.6f} and {repeats['minimum_checked_truck_mm']:.6f} mm. "
        'See [checks by field](offline_recheck_counts.csv) and [individual repeated observations](offline_recheck_rows.csv).',
        '',f"The UQ repeat retained status **{ens['status']}**. Maximum stress drift was "
        f"{ens['largest_deltas']['stress_mpa']:.6g} MPa. Maximum Z and Y drift was "
        f"{ens['largest_deltas']['broadband_frf_z']:.6g} and {ens['largest_deltas']['broadband_frf_y']:.6g}. "
        f"The additional reconstruction reproduced {ties['same_as_first_hash']} of the {ties['total']} first-repeat "
        'response digests. The tie test combines 10⁻¹² absolute and 10⁻¹⁰ relative tolerance. '
        f"The largest absolute gap between an original case and the repeated extreme was {ties['largest_regret']:.6g}. "
        'The [label table](governing_load_labels.csv) retains both selected cases and the full set of tied cases.']



def context_table(lines,ens,nominal,ties):
    context=sealed(DOC/'uq_execution_context.json')
    require(context['rows_sha256']==ac.sha(DOC/'uq_execution_context.csv') and
            context['first_replay_sha256']==ac.sha(DOC/'offline_uq_recheck.json') and
            context['evidence_sha256']==ac.sha(EVIDENCE) and
            sum(r['cases'] for r in context['groups'])==ens['cases'],'context drift')
    further=sealed(DOC/'uq_context_labels.json')
    require(further['context_sha256']==ac.sha(DOC/'uq_execution_context.json') and
            further['csv_sha256']==ac.sha(DOC/'uq_context_labels.csv') and
            further['samples']==sum(g['spawn_discrepancies'] for g in context['groups']),
            'worker label-check identity')
    lines+=['','### Sensitivity to the replay process','',
        'The original Ledger A uncertainty campaign used worker processes. The later nominee checks ran '
        'in the main process. The first audit repeated both cohorts in the main process. A follow-up '
        'called the identical replay function in one spawned Python worker. Both replays used the '
        'same recorded recipes and coordinates. No numerical tolerances, loads or geometry were adjusted.',
        '', '| Cohort | Cases | Main hash matches original | Worker hash matches original | Worker hash matches main | Main discrepancies | Worker discrepancies | Identical decisions across all three |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for g in context['groups']:
        lines.append(f"| {g['cohort']} | {g['cases']} | {g['main_equals_original']} | "
            f"{g['spawn_equals_original']} | {g['spawn_equals_main']} | {g['main_discrepancies']} | "
            f"{g['spawn_discrepancies']} | {g['same_decision']} |")
    lines+=['', 'A byte-level difference can occur in a small floating-point term. A discrepancy here requires '
        'at least one changed field under the strict label and numerical tests. The sample-level responses and '
        'labels from the original study are left in place. The observed association with execution context '
        'does not isolate the arithmetic operation responsible. See the [comparison receipt](uq_execution_context.json) '
        'and the [three response digests per point](uq_execution_context.csv).',
        '', f"The spawned replay also had {further['samples']} strict label discrepancies. "
        f"Of these, {further['coincident_extremes']} had a tied extreme and "
        f"{further['original_extreme']} still had the original case at the extreme. "
        f"The reconstruction matched {further['hash_matches_worker']} worker response digests. "
        'The [worker tie analysis](uq_context_labels.csv) reports every load involved. '
        'Each cohort reproduced all original response digests when replayed in its original process context. '
        'The two different contexts produced identical loads and feasibility decisions at every point.',
        '', '### Additional verification costs','',
        'The trial cost ledger excludes the following independent computations. These repeats consumed '
        'no live tokens or native archive slots. Times sum measured task durations, including each active '
        'worker independently.','',
        '| Check | Nominal L1 | Nominal L2 | Perturbed solves | Seconds |',
        '|---|---:|---:|---:|---:|']
    measures=[
        ('Nominal and diagnostic repeats',nominal['rows'],nominal['rows'],nominal['diagnostic_patients'],nominal['summed_elapsed_s']),
        ('UQ repeat in main process',ens['designs'],ens['designs'],ens['cases'],ens['sum_seconds']),
        ('Load label reconstruction',0,0,ties['total'],sum(r['elapsed_s'] for r in ties['costs'])),
        ('UQ repeat in worker',sum(r['nominal_L1'] for r in context['costs']),sum(r['nominal_L2'] for r in context['costs']),
         sum(r['perturbations'] for r in context['costs']),sum(r['elapsed_s'] for r in context['costs'])),
        ('Worker load label reconstruction',0,0,further['samples'],sum(r['elapsed_s'] for r in further['costs']))]
    for title,l1,l2,n,seconds in measures:
        lines.append(f"| {title} | {l1} | {l2} | {n} | {seconds:.3f} |")
    lines+=['','Diagnostic repeats use one exact corner per selected design in each trial. A design '
        'can inform more than one turn. The separate label reconstruction recovers the envelope from '
        'load-specific fields and checks the extreme cases without adding a nominal trial.',
        '', '[Nominal costs](offline_recheck_costs.csv) · [First UQ costs](offline_uq_costs.csv) · '
        '[First UQ inputs and comparisons](offline_uq_rows.csv)']


def readout():
    study=sealed(EVIDENCE)
    bench=sealed(M2)
    acceptance=sealed(DOC/'acceptance.json')
    probe=sealed(DOC/'reference_check.json')
    extra=sealed(DOC/'supplementary_audit.json')
    ens=sealed(DOC/'offline_uq_recheck.json')
    ties=sealed(DOC/'governing_load_labels.json')
    repeats=sealed(DOC/'offline_recheck.json')
    require(study['status']==bench['status']==acceptance['status']=='PASS'
            and ac.sha(EVIDENCE)==acceptance['after']['evidence_raw'][EVIDENCE.name]
            ==ens['evidence_sha256']==repeats['evidence_sha256'],'publication cohort identity')
    records=study['tables']
    detail,arrivals,witnesses=streaming_evidence(study)
    predictions=held_out(bench)
    recipes=direct_proposals(records)
    checks=repeat_counts(repeats)
    require(all(ac.sha(DOC/k)==v for k,v in ens['exports'].items()) and ties['source_sha256']==ac.sha(DOC/'offline_uq_recheck.json') and
            ties['csv_sha256']==ac.sha(DOC/'governing_load_labels.csv'),'UQ replay outputs')
    tests=acceptance['runs'][-2]['observed']
    wlb=acceptance['runs'][-1]['observed']
    by_bridge=groups(study)
    pilot=[ac.read(p) for p in sorted((RUN/'excluded_pilot_ledger_a').glob('*.json'))]
    require(pilot and all(v['protocol_sha256']!=study['protocol_sha256'] and not v['receipts'] and
                          not v['counts']['L3'] and not v['counts']['tokens'] for v in pilot),'pilot separation')
    verified_copy=RUN/'verified_snapshots'/(study['sha256']+'.json')
    require(ac.sha(verified_copy)==ac.sha(EVIDENCE),'runtime snapshot mismatch')
    fidelity=channels(study)
    lines=['# T3-R1 measurement and reproduction notes','','engineering_release = false','',
        '[Interactive review](r1_review.html) · [Primary study](../deep_span_m3_blind_report.md) · '
        '[Initial schemes and LOBO](../deep_span_m2_core_report.md) · [Acceptance receipt](acceptance.json)','',
        '## Required acceptance checks','',
        '| Command group | Exit | Measured result | Seconds |','|---|---:|---|---:|']
    for r in acceptance['runs']:
        out=r['observed']
        result=out.get('status',out.get('summary','pending '+str(out.get('pending'))))
        lines.append(f"| {r['name']} | {r['exit_code']} | {result} | {r['elapsed_s']:.3f} |")
    lines+=['',f"The five suites supplied {tests['test_count']} passing tests, including double-seal preregistration. "
        f"WLB reported {wlb['pending']} pending files and {wlb['reserve']['.esav']} remaining .esav slots. "
        'Both tracked diffs were empty. All new study outputs carry a research-only release lock. '
        'Eight upstream stock walkway input and deformation files omit the field. They remain byte-identical '
        'and are covered by the [native artifact index](native_artifact_index.csv).',
        '', 'The frozen trial set excludes the pre-freeze pilot files in `excluded_pilot_ledger_a`. '
        f"Those {len(pilot)} A1/A2 records contain {sum(len(t['rows']) for t in pilot)} earlier rows "
        f"and {sum(t['elapsed_s'] for t in pilot):.3f} summed seconds under different protocol digests. "
        'Their recorded token and native counts were zero. They are outside the matched study and its cost ledger. '
        'Earlier probes and the T1 F06 reference limit claims of novelty. The blind condition refers to the inputs '
        'visible inside each trial.',
        '', '## Independent Ledger A bridge coverage','',
        '| Bridge | Solved / 8 | Verified / 192 | L2 geometry passes | Lowest clear Z | Lightest verified, t |',
        '|---|---:|---:|---:|---:|---:|']
    for r in by_bridge:
        mass=r['lightest_mass_t']
        value=f'{mass:.6f}' if mass is not None else '—'
        lines.append(f"| {r['bridge_id']} | {r['solved_trials']} | {r['verified']} | {r['l2_pass']} | "
                     f"{r['minimum_l2_clear_z']:.6f} | {value} |")
    lines+=['','Each bridge received four arms with two seeds each. The smallest response only concerns designs '
        'that passed L2 geometry. The lowest mass uses the full feasibility gate. Failure counts overlap. '
        'See [bridge outcomes](ledger_a_bridge_outcomes.csv) for the recipes and individual constraints.']
    for q in by_bridge:
        if not q['verified']:
            batch=[r for r in records['ledger_a_independent_4arm'] if r['bridge_id']==q['bridge_id']]
            stand_alone=Counter(r['failures'][0] for r in batch if len(r['failures'])==1)
            stats=' and '.join(f"{key} in {count}" for key,count in stand_alone.most_common())
            lines+=['',f"{q['bridge_id']} had no verified result in Ledger A. Z exceeded 6.0 in "
                    f"{q['fail_counts'].get('FRF_Z',0)} of {len(batch)} evaluations. Exactly one gate failed in "
                    f"{sum(stand_alone.values())} evaluations, with {stats}."]
    reference(lines,probe,by_bridge)
    p=extra['tables']['pigp_prospective_summary']
    add=lambda key:sum(r[key] for r in p)
    events=records['evolution_events']
    count=Counter(e['status'] for e in events)
    slots=records['live_proposal_slots']
    rejected=[x for x in slots if x['intercepted']]
    lines+=['','## What the surrogate and model actually did','',
        f"The online PI-GP screened {add('predictions')} observations and abstained on {add('abstained')}. "
        f"Of {add('prescreen_positive')} prospective positives, {add('six_channel_false_passes')} violated a "
        f"modeled target and {add('full_gate_false_passes')} failed the full gate. All received independent physics and L2 checks. "
        f"The bank admitted {len(events)} converged, geometry-clear observations. After updating at those points, "
        f"{count['CALIBRATING']} were still calibrating and {count['EVOLVED_IN_DOMAIN']} met the domain conditions.",
        '', 'These figures describe within-trial decisions. The grouped M2 benchmark had no conservative positives '
        'and the matched ablation saved zero real calls. The two denominators are different. '
        'See [prospective positives](pigp_prospective_positives.csv) for measured failures.',
        '',f"The {study['live_receipts']} live calls returned {len(slots)} slots. "
        f"Among proposals processed before budget exhaustion, {len(rejected)} invalid proposal slots were intercepted. "
        f"Of {sum(bool(q['next_turn_opportunity']) for q in rejected)} with a following turn, "
        f"{sum(bool(q['healed']) for q in rejected)} had an L2-clear correction in the corresponding slot. "
        f"The separate static check of {extra['additional_static_calls']} unused slots identified "
        f"{extra['tail_status'].get('clash',0)} clashes. There was no new trial evaluation, ranking or repair opportunity. "
        'See [all reply slots](live_proposal_slots.csv) and [surplus geometry](surplus_static_geometry.csv).',
        ]
    model_tables(lines,predictions,recipes)
    origin=records['live_recipe_ancestry']
    parent_pool=[q for q in origin if q['method']=='expanded_draw_direct_parents']
    unusual=[q for q in origin if q['method']=='expanded_mutation_parents']
    for q in parent_pool:
        lines+=['',f"The draw pool also expanded for {q['trial_id']}. Every one of its "
                f"{q['additional_evaluations']} mutation draws selected a direct live parent. "
                f"The trial {'solved' if q['solved'] else 'remained unsolved'}. The change in the sampling "
                'pool still affects reproducibility from the original frozen driver.']
    shuffled=[q for q in records['ledger_b_streaming_memory'] if q['arm']=='M_Shuffled']
    lines+=['',f"The {len(unusual)} single-shot trials with an expanded pool account for "
        f"{sum(q['solved'] for q in unusual)} solved trials. The sample cannot establish what would have happened "
        'under a direct-parent-only policy. The [ancestry table](live_recipe_ancestry.csv) retains each draw.',
        '',f"In Order_A, {sum(q['mismatched_lessons'] for q in shuffled)} of "
        f"{sum(q['lesson_count'] for q in shuffled)} prior lessons changed pairing in the placebo. "
        f"{sum(q['lesson_count']==0 for q in shuffled)} arrival had an empty prefix. The three treatments "
        'used independent model calls. A common source of eligible lessons controls the context across '
        'treatments. Sampling variation can affect the empty-prefix results too.',
        '',f"The placebo changed {sum(q['different_action_set'] for q in witnesses)} action sets. "
        f"Only {sum(q['different_source_bridge'] for q in witnesses)} of {len(witnesses)} pairings changed source bridge. "
        'Most changes reassigned a remedy from a different verified design of the same earlier bridge. '
        'This narrows the interpretation of the placebo. The first-turn token counts matched in '
        f"{sum(r['initial_token_difference']==0 for r in arrivals)} of {len(arrivals)} arrivals. "
        'Later histories, responses and turn counts can differ. See [donor pairs](ledger_b_lesson_pairs.csv), '
        '[arrival times and prompts](ledger_b_prefix_exposure.csv) and [B evaluations](ledger_b_evaluations.csv).',
        '', '## Native fidelity and rejected launches','',
        '| Channel | Mean absolute relative error | Minimum | Maximum |',
        '|---|---:|---:|---:|']
    for q in fidelity:
        lines.append(f"| {q['channel']} | {q['mean_error_pct']:.5f}% | {q['minimum_error_pct']:.5f}% | {q['maximum_error_pct']:.5f}% |")
    lock=DOC/'promotions.json'
    require(ac.sha(lock)==study['lock_sha256'],'promotion drift')
    nominees=sealed(lock)['champions']
    lines+=['','The preregistered selection first preferred a direct Chief topology change with a measured broadband '
        'failure and a GP update. It then ranked by mechanical risk. This selected demonstration cohort cannot '
        'estimate accuracy on a random bridge sample.','',
        '| Bridge | Original Z | Original Y | Original failed gates | Selected source | Turn | Eligible for 6.3.1 |',
        '|---|---:|---:|---|---|---:|---|']
    for q in nominees:
        trial=[r for r in records['ledger_a_independent_4arm'] if r['trial_id']==q['trial_id']]
        base=next(r for r in trial if r['index']==0)
        selected=next(r for r in trial if r['index']==q['index'])
        require(selected['physics_sha256']==q['physics_sha256'] and selected['verified'],'promotion identity')
        failures=', '.join(base['failures']) if base['failures'] else 'None'
        lines.append(f"| {q['bridge_id']} | {base['broadband_frf_z']:.6f} | {base['broadband_frf_y']:.6f} | "
                     f"{failures} | {selected['source']} | {selected['turn']} | {'Yes' if q['flagship_eligible'] else 'No'} |")
    lines+=[
        '', 'The [F02 trajectory](flagship_6_3_1_trajectory.md) includes the read-only diagnosis, the '
        'selected live Chief intervention, the PI-GP update and both physical fidelity levels. '
        'The [complete JSON](flagship_6_3_1_trajectory.json) binds the selection to the sealed trial.',
        '', 'Percentages use L3 as denominator. The low Ritz factors are conservative on these cases. '
        'Use the native results for comparisons of buckling strength. See the '
        '[launch inventory](native_solver_attempts.csv), [corrected F11 diagnosis](native_failure_F11.md) '
        'and [all native channels](l2_vs_l3_fidelity_table.csv).',
        '', '## Supplemental solver repeats','',
        'These checks repeat stored inputs outside the experiment. They use no new model calls or native jobs. '
        'They cannot alter any saved GP bank, promotion or trial result.',
        '',f"The separate nominal repeat covered {repeats['rows']} evaluations and "
        f"{repeats['distinct_compiled_hashes']} distinct compiled designs. It recalculated exact deformed clearances for "
        f"{repeats['exact_distance_count']} verified observations and recomputed diagnostic tools for "
        f"{repeats['diagnostic_patients']} patient designs covering {repeats['diagnostic_turns']} turns. "
        f"The comparison of the listed fields recorded {repeats['mismatch_count']} rows with discrepancies. "
        f"The full six-tool hash was identical in {repeats['bitwise_tool_match']} turns. "
        f"The uncertainty corner hash was identical in {repeats['bitwise_corner_match']} turns.",
        '',f"The UQ repeat covered {ens['cases']} samples on {ens['designs']} designs. "
        f"{ens['load_hash_matches']} load hashes matched. {ens['changed_decisions']} acceptance decisions changed. "
        f"The strict repeat retained {ens['mismatches']} mismatches and {ens['raw_response_hash_matches']} "
        'byte-identical response hashes. Reordered or tied labels matter for diagnosis even when the mechanical '
        'envelope is invariant.',
        '',f"An additional load-by-load reconstruction checked all {ties['total']} discrepant UQ samples. "
        f"In {ties['at_least_one_tie']}, multiple loads attained a common extreme within the recorded tolerance. "
        f"The originally identified cases were still co-extreme in {ties['original_extreme']} samples. "
        'The first repeat kept the name of the changed field and the response digest. The separate '
        'reconstruction recovers the actual alternative labels and allows a digest comparison.',
        '', '[Nominal recheck](offline_recheck.json) · [UQ recheck](offline_uq_recheck.json) · '
        '[Load-by-load checks](governing_load_labels.json)',
        ]
    repeat_tables(lines,repeats,checks,ens,ties)
    context_table(lines,ens,repeats,ties)
    lines+=['', '## Reproducibility','',
        'The [acceptance receipt](acceptance.json) lists the exact executable, arguments, test names, timings, '
        'exit codes and command-output digests. The nominal replay is an additional check performed after those tests. '
        'It uses the same T1 mechanical implementation, so agreement measures repeatability. The separate native '
        'ANSYS and stock OCCT checks address fidelity.','',
        f"Study SHA-256 — {study['sha256']}",f"Preregistration SHA-256 — {study['protocol_sha256']}",
        f"Full acceptance SHA-256 — {acceptance['sha256']}",f"Runtime — `{RUN}`",'',
        'The verified runtime copy is '+f"`verified_snapshots/{study['sha256']}.json`. "
        'The earlier runtime-root evidence file records a failed attempt. The verified copy and public '
        '[M3 evidence](../deep_span_m3_blind_evidence.json) are byte-identical. The research release flag remains false.']
    return {'r1_reproduction.md':('\n'.join(lines)+'\n').encode(),
            'ledger_a_bridge_outcomes.csv':table(by_bridge),'fidelity_channel_summary.csv':table(fidelity),
            'held_out_by_channel.csv':table(predictions),'live_proposal_breakdown.csv':table(recipes),
            'ledger_b_evaluations.csv':table(detail),'ledger_b_prefix_exposure.csv':table(arrivals),
            'ledger_b_lesson_pairs.csv':table(witnesses),'offline_recheck_counts.csv':table(checks)}


def main(build):
    for key,raw in readout().items():
        digest=ac.hashlib.sha256(raw).hexdigest()
        storage=RUN/'supplements'/digest/key
        if build:
            put(RUN,storage,raw)
            publish(RUN,DOC/key,raw)
        require(ac.sha(storage)==ac.sha(DOC/key)==digest,'supplement drift '+key)
        print(key,digest)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--build',action='store_true')
    group.add_argument('--offline',action='store_true')
    main(parser.parse_args().build)
