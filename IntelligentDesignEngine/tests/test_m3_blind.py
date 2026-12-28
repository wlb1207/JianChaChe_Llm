"""C2-T3 protocol, anti-leakage and sealed artifact tests."""
import csv
import json
from pathlib import Path
import pytest
from IntelligentDesignEngine.deep_span.m3_blind import ac, DOC, EVIDENCE, RUN
from IntelligentDesignEngine.deep_span.m3_blind import protocol
from IntelligentDesignEngine.deep_span.m3_blind import run_m3_blind_verify as verifier
from IntelligentDesignEngine.deep_span.m3_blind.statistics import paired

def test_double_seal_and_preregistration():
    doc = ac.read(protocol.PLAN)
    digest = doc.pop("protocol_sha256")
    assert digest == protocol.frozen()
    assert protocol.PLAN.read_bytes() == (RUN / protocol.PLAN.name).read_bytes()
    assert doc["schema"] == "C2-T3-R1"
    assert doc["budget"] == 24
    assert doc["broadband"]["band_hz"] == [1.35, 3.3]
    assert doc["broadband"]["limit"] == 6.0
    assert doc["memory"]["hard_kill_vetoes"] is False

def test_strict_ledgers_and_no_leakage():
    rows = list(csv.DictReader((DOC/"ledger_a_independent_4arm.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 2304
    summary=list(csv.DictReader((DOC/"ledger_a_trial_summary.csv").open(encoding="utf-8-sig")))
    assert len(summary)==96 and len({x['trial_id'] for x in summary})==96
    for t in summary:
        subset=[x for x in rows if x['trial_id']==t['trial_id']]
        assert len(subset)==len({x['physics_sha256'] for x in subset})==24
        assert sum(x['verified']=='True' for x in subset)==int(t['verified_count'])
        assert all(x['engineering_release']=='False' and x['interface_lock']=='True' for x in subset)
        assert all(x['clash_guard']=='True' and x['loaded_clearance']=='True' and
                   x['deck_plate']=='True' and max(float(x['broadband_frf_z']),
                   float(x['broadband_frf_y']))<=6.0 for x in subset if x['verified']=='True')
    assert {row["arm"] for row in rows} == {"A1","A2","A3","A4"}
    b = list(csv.DictReader((DOC/"ledger_b_streaming_memory.csv").open(encoding="utf-8-sig")))
    assert len(b) == 36
    assert all(row["future_memory_visible"] == "False" for row in b)
    assert all(row["same_bridge_memory_visible"] == "False" for row in b)
    assert paired([1] * 12)["p"] == 2 / 4096

def test_native_promotion_is_four_locked_strata():
    promotions = json.loads((RUN/"promotions.json").read_text(encoding="utf-8"))
    assert promotions["locked_before_native"] is True
    assert len(promotions["champions"]) == 4
    assert len({row["stratum"] for row in promotions["champions"]}) == 4
    fidelity = list(csv.DictReader((DOC/"l2_vs_l3_fidelity_table.csv").open(
        encoding="utf-8-sig")))
    assert len(fidelity) == 4

def test_evidence_seal_and_release_flag():
    data = ac.read(EVIDENCE)
    seal = data.pop("sha256")
    assert seal == ac.seal(data)
    assert data["engineering_release"] is False

def test_offline_verifier_contract():
    result = verifier.verify()
    assert result["status"] == "PASS"
    assert result["champions"] == 4


def test_budget_hv_elapsed_and_live_prompt_integrity():
    from IntelligentDesignEngine.deep_span.m3_blind import t3_campaign,t3_integrity,t3_live
    from IntelligentDesignEngine.deep_span.m2_core.diagnostic_tools import TOOLS
    import numpy as np
    digest=protocol.frozen()
    a=t3_campaign.load_a(digest)
    assert len(a)==96 and len({t['trial_id'] for t in a})==96
    assert len({r['physics_sha256'] for t in a for r in t['rows']})>24
    assert any(t['summary']['hv']>0 for t in a)
    ids=set()
    for trial in a:
        assert trial['priors']==[] and len(trial['rows'])==24
        assert len({r['physics_sha256'] for r in trial['rows']})==24
        assert np.isclose(t3_integrity.hypervolume(trial['rows']),trial['summary']['hv'])
        verified=[r for r in trial['rows'] if r['verified']]
        if verified:
            assert trial['summary']['first_s']==verified[0]['seconds']>0 and trial['summary']['hv']>0
        else:
            assert trial['summary']['first_s'] is None and trial['summary']['hv']==0
        assert trial['costs']['L1']==trial['costs']['L2']==24
        for proposal in trial['proposals']:
            if proposal['outcome']=='duplicate':
                assert proposal['L1']==proposal['L2']==0
        if trial['arm'] in ('A1','A2'):
            assert not trial['turns'] and trial['costs']['total_tokens']==0
        if trial['arm']=='A3':
            assert len(trial['turns'])==1 and not trial['turns'][0]['diagnostics']
        if trial['arm']=='A4':
            assert 3<=len(trial['turns'])<=5
            assert trial['costs']['pigp_screened']==24
            assert sum(r['pigp']['admitted'] for r in trial['rows'])==len(trial['evolution_events'])
            assert all(r['l2']['verdict']=='PASS' for r in trial['rows'] if r['pigp']['admitted'])
            assert all(set(t['diagnostics'])==set(TOOLS) for t in trial['turns'])
        for turn in trial['turns']:
            call=turn['receipt']['call_id']
            assert call not in ids
            ids.add(call)
            record=ac.read(RUN/'sse'/call/'record.json')
            assert record['request']['stream'] is True and record['response_model']=='gpt-6.1-sol'
            body=json.loads(record['request']['messages'][1]['content'])
            if trial['arm']=='A3':
                assert set(body)=={'bridge_brief','action_vocabulary'}
            else:
                assert set(body['diagnostics'])==set(TOOLS)
                assert body['soft_causal_memory']==[]
                four=turn['diagnostics']['probe_coupled_interaction']
                assert len(set(four['physics_sha256']))==4
                assert four['adjoint']['node']>0
                assert any(abs(v)>1e-12 for v in four['delta_ab_minus_a_minus_b_plus_base'].values())
            assert t3_live.receipt(call,record['request'])['seal']==turn['receipt']['seal']


def test_physical_uq_matched_with_fresh_factors_and_actual_modal_response():
    import numpy as np
    from IntelligentDesignEngine.deep_span.m3_blind import t3_physics as p,t3_reports,screen
    from IntelligentDesignEngine.deep_span.m2_core import mechanics as m
    from IntelligentDesignEngine.deep_span.m2_core.active_mf_agent import apply_t3
    uq=t3_reports.uq_records()
    assert len(uq)==12
    candidates=[x for x in uq if 'nominal' in x]
    assert candidates
    for record in candidates:
        nominal=record['nominal']
        assert nominal['M']==40
        assert [s['point'] for s in nominal['samples']]==p.perturbations()
        assert nominal['p_feasible']==sum(s['passed'] for s in nominal['samples'])/40
        if nominal['p_feasible']<.95:
            assert record['alternatives']
            s=record['summary']
            q=next(x for x in record['alternatives'] if x['physics_sha256']==s['hardened_physics_sha256'])
            assert q['physics_sha256']!=nominal['physics_sha256']
            assert q['mass_t']-nominal['mass_t']==s['mass_delta_t']
            assert q['p_feasible']==s['hardened_p_feasible']==sum(pt['passed'] for pt in q['samples'])/40
            assert [z['point'] for z in q['samples']]==p.perturbations()
    case=candidates[0]
    base,cap=protocol.brief(case['bridge_id'])
    spec=apply_t3(base,case['nominal_recipe'])
    data=screen.prepare(spec)
    assert data[-1]==case['nominal']['physics_sha256']
    sample=case['nominal']['samples'][11]
    point=sample['point']
    changed,network=m.perturbed(spec,data,point['wind_factor'],point['live_factor'],point['rail_settlement_mm'])
    assert changed.rated_capacity_kn==spec.rated_capacity_kn*1.10
    assert changed.bridge.work_pa==spec.bridge.work_pa*1.15 and network['settlement']==.8
    fresh,U,modal=m.analyze(changed,network,damping_pct=point['damping_pct'],band_response=screen.widened)
    for k,v in p.scalars(fresh).items():
        assert np.isclose(v,sample[k],rtol=1.e-7,atol=1.e-9)
    assert U.shape[0]==sample['states']
    for axis,label in [(2,'Z'),(1,'Y')]:
        f=fresh['frf'][label]['drive']
        phi=modal['modes']
        freq=modal['freq']
        H=-f**2/(freq**2-f**2+2j*(point['damping_pct']/100)*f*freq)
        amps=[abs(H@(phi[ids,axis].mean(0)**2)) for ids in m.md.platform(network)]
        assert np.isclose(max(amps),sample['broadband_frf_'+label.lower()])


def test_independent_streaming_prefix_placebo_and_exact_statistics():
    from IntelligentDesignEngine.deep_span.m3_blind import t3_campaign,t3_memory,t3_reports
    import numpy as np
    digest=protocol.frozen()
    a=t3_campaign.load_a(digest)
    b=t3_campaign.load_b(digest)
    ids_a={q['receipt']['call_id'] for t in a for q in t['turns']}
    ids_b=[q['receipt']['call_id'] for t in b for q in t['turns']]
    assert len(b)==36 and len(ids_b)==len(set(ids_b)) and ids_a.isdisjoint(ids_b)
    assert set(protocol.ORDERS)=={'Order_A'}
    assert all(3<=len(t['turns'])<=5 and t['seed']==313 and t['costs']['L1']==24 and
               len({r['physics_sha256'] for r in t['rows']})==24 for t in b)
    rows=t3_reports.ledger_b(b)
    assert all(not q['future_memory_visible'] and not q['same_bridge_memory_visible'] for q in rows)
    assert any(q['mismatched_lessons'] for q in rows if q['memory_mode']=='M_Shuffled')
    for fid in protocol.IDS:
        group={t['arm']:t for t in b if t['bridge_id']==fid}
        assert set(group)==set(t3_memory.MODES) and not group['M_None']['priors']
        actual=group['M_TrueCausalSoft']['priors']
        placebo=group['M_Shuffled']['priors']
        assert [p['memory_id'] for p in actual]==[p['memory_id'] for p in placebo]
        assert sorted(p['recipe_memory_id'] for p in actual)==sorted(p['recipe_memory_id'] for p in placebo)
        if len(actual)>1:
            assert all(p['recipe_memory_id']!=p['memory_id'] for p in placebo)
    stats=t3_reports.comparisons(rows)
    assert len(stats)==12
    for q in stats:
        assert q['exact_sign_flip_n']==4096 and q['p']==q['extreme']/4096
        assert q['p']<=q['holm']<=1 and q['bootstrap_replicates']==30000
        assert np.isclose(np.mean(q['paired_delta_in_F01_to_F12_order']),q['estimate'])


def test_four_native_records_bind_immutable_promotions_actual_broadband_and_stock_booleans():
    import stat
    from IntelligentDesignEngine.deep_span.m3_blind import native_t3 as n,t3_campaign
    from IntelligentDesignEngine.deep_span.m3_blind.statistics import wilson
    digest=protocol.frozen()
    trials=t3_campaign.load_a(digest)
    locked=n.load_lock(digest,trials)
    assert not n.LOCK.stat().st_mode&stat.S_IWRITE
    records=n.native_records(locked)
    assert len(records)==4 and len({x['target'] for x in records})==4
    assert sum(len(x['esav_files']) for x in records)<=4
    failure=wilson(sum(not x['native_ansys_pass'] for x in records),4)
    for x,r in zip(records,n.fidelity(records,trials),strict=True):
        data=ac.read(Path(x['target'])/'audit.json')
        stock=ac.read(Path(x['cad'])/'occt.json')
        assert x['physics_sha256']==x['champion']['physics_sha256']
        assert x['pending']==0 and x['archive_readback']
        assert data['warning_count']==data['error_count']==0
        assert r['l3_live_arm_ratio']==data['summary']['live_arm']['ratio']
        assert r['l3_f1_walk_hz']==data['native']['walking']['hz'][0]
        for axis in 'ZY':
            assert r['l3_broadband_frf_'+axis.lower()]==data['frf_broadband'][axis+'2']['m36']['acc']
        assert stock['internal_mm3']==r['stock_occt_internal_mm3']
        assert stock['bridge_mm3']==r['stock_occt_bridge_mm3']
        assert x['native_ansys_pass']==all(x['native_checks'].values())
        assert r['l2_to_l3_false_pass_wilson_95']==failure['ci']
        if x['native_ansys_pass']:
            assert x['layer_a_solids']==1 and x['layer_b_solids']==4
            assert x['loaded_sweep_margin_mm']>0
            assert stock['internal_mm3']==stock['bridge_mm3']==0
    flag=ac.read(DOC/'flagship_6_3_1_trajectory.json')
    assert max(flag['baseline']['broadband_frf_z'],flag['baseline']['broadband_frf_y'])>6
    assert flag['failure_regime']=='topological_switch_required'
    assert flag['selected_candidate']['source']=='LLM'
    assert flag['l2_final']['verdict']=='PASS' and flag['native_pass'] is True
    assert flag['selected_update']['verified_physics_sha256']==flag['native']['physics_sha256']



def test_live_mutation_lineage_and_interruption_disclosure():
    from copy import deepcopy
    from IntelligentDesignEngine.deep_span.m3_blind import t3_ancestry,t3_reports,t3_campaign
    digest=protocol.frozen()
    dataset=ac.read(EVIDENCE)
    assert dataset['source_sha256']['r1_executor.py']==t3_ancestry.runner_digest()
    exported=dataset['tables']['live_recipe_ancestry']
    assert len(exported)==84
    affected={q['trial_id'] for q in exported if q['continuation_deviation']}
    assert affected==set(dataset['continuation_deviations'])
    assert all(q['arm']=='A3' for q in exported if q['continuation_deviation'])
    for audit in exported:
        t=t3_campaign.checked(RUN/('ledger_'+audit['ledger'].lower())/(audit['trial_id']+'.json'),digest)
        assert t3_ancestry.evidence(t)==audit
        timer=t3_reports.timing(t)
        assert timer['wall_clock_s']>=timer['live_latency_s']>0
        assert audit['direct_live']+len(audit['ancestry'])+(0 if t['arm']=='A3' else 4)==24
        if audit['method']=='single_shot_fragments':
            assert audit['direct_live']==0
            assert all(link['live_slot'] and 1<=len(link['action_ids'])<=2 for link in audit['ancestry'])
            damaged=deepcopy(t)
            damaged['proposals'][-1]['recipe']=[]
            with pytest.raises(ValueError):
                t3_ancestry.evidence(damaged)


def test_master_ledger_reconciles_to_sealed_trials():
    from IntelligentDesignEngine.deep_span.m3_blind import t3_campaign
    digest=protocol.frozen()
    table=list(csv.DictReader((DOC/'cost_fidelity_master_ledger.csv').open(encoding='utf-8-sig')))
    assert len(table)==96+36+12+4
    assert all(r['engineering_release']=='False' for r in table)
    assert sum(int(r['L3']) for r in table)==4
    for row in table:
        if row['ledger'] not in ('A','B'):
            continue
        path=RUN/('ledger_'+row['ledger'].lower())/(row['trial_id']+'.json')
        t=t3_campaign.checked(path,digest)
        for key in ('L0','L1','L2','L3','pigp_screened','pigp_abstained','total_tokens',
                    'prompt_tokens','completion_tokens','diagnostic_uq_calls'):
            assert int(row[key])==t['costs'][key]
        assert int(row['gp_admissions'])==len(t['evolution_events'])
        assert int(row['intercepted'])==t['audit']['invalid']==t['audit']['intercepted']
        assert float(row['wall_clock_s'])>0


def test_native_unit_map_is_dimensionally_reversible_and_rejects_unknown_commands():
    from collections import Counter
    from decimal import Decimal
    from IntelligentDesignEngine.deep_span.m3_blind import native_units as units
    counts=Counter()
    for line,expected in [
        ('N,14,109.8125,0,-231.4', ('10.98125','0','-23.14')),
        ('SECDATA,160,80,10,10,10,10', ('16','8','1','1','1','1')),
        ('MP,DENS,3,7.85E-9', ('7.85E-6',)),
        ('MP,EX,2,210000', ('2100000',)),
        ('F,15,FY,4823.3', ('482.33',)),
        ('F,16,MZ,-1.1E+5', ('-1100',)),
        ('D,18,UY,-0.8', ('-0.08',))]:
        out=units.convert_line(line,counts).split(',')
        assert out[:-len(expected)]==line.split(',')[:-len(expected)]
        assert list(map(Decimal,out[-len(expected):]))==list(map(Decimal,expected))
    for line in ('CERIG,1,2,ALL','R,3,5000','R,4,0.001','TIME,12','SOLVE'):
        assert units.convert_line(line,counts)==line
    for line in ('ACEL,0,9800,0','D,18,ROTX,0.8','SECTYPE,2,BEAM,CHAN','F,18,UNKNOWN,0.4'):
        with pytest.raises(ValueError):
            units.convert_line(line,counts)


def test_failed_launch_history_is_retained_and_excluded_from_the_four_native_decisions():
    from IntelligentDesignEngine.deep_span.m3_blind import native_recovery as recovery,native_t3 as nt
    data=ac.read(EVIDENCE)
    logged=data['tables']['native_solver_attempts']
    refused=[q for q in logged if q['disposition']=='REJECTED']
    actual=[q for q in logged if q['retained_for_fidelity']]
    assert len(logged)==data['native_launches']==7
    assert len(refused)==data['rejected_launches']==3
    assert len(actual)==data['native_passes']==data['champions']==4
    assert {Path(q['target']) for q in logged}==recovery.native_folders()
    assert {q['physics_sha256'] for q in logged}=={x['physics_sha256'] for x in ac.read(nt.LOCK)['champions']}
    assert {q['target'] for q in actual}=={q['target'] for q in data['tables']['l2_vs_l3_fidelity_table']}
    assert all(x['output_closed_utc']<y['input_created_utc'] for x,y in zip(logged,logged[1:]))
    assert all(x['warnings']==x['errors']==0 and x['disposition']=='ACCEPTED' for x in actual)
    assert all(x['warnings']>0 and not x['retained_for_fidelity'] and x['esav_archived']==0 for x in refused)
    assert sum(x['esav_archived'] for x in logged)==data['archived_esav']==4
    assert all(recovery.log_numbers(Path(q['target']))['elapsed_s']==q['elapsed_s'] for q in logged)
    assert any(x['command_threads']!=x['threads'] for x in refused)
    assert sum(x['L3_launches'] for x in data['tables']['cost_fidelity_master_ledger'])==len(logged)
    assert sum(x['L3_rejected'] for x in data['tables']['cost_fidelity_master_ledger'])==len(refused)
    assert sum(x['mapdl_elapsed_s'] for x in data['tables']['cost_fidelity_master_ledger'])==sum(
        q['elapsed_s'] for q in logged)
    snapshot=RUN/'verified_snapshots'/(data['sha256']+'.json')
    nt.immutable(snapshot)
    assert snapshot.read_bytes()==EVIDENCE.read_bytes()
    assert ac.sha(RUN/'evidence.json')==data['conditioning']['earlier_sha256']
    assert ac.read(RUN/'evidence.json')['status']=='NATIVE_FAILURE'


def test_same_design_recovery_plan_predates_clean_launch_and_matches_binaries():
    from IntelligentDesignEngine.deep_span.m3_blind import native_recovery as recovery,native_t3 as nt
    for internal,public in ((recovery.PLAN,'native_conditioning_plan.json'),
                            (recovery.OBSERVED,'native_unit_comparison.json')):
        nt.immutable(internal)
        assert ac.sha(internal)==ac.sha(DOC/public)
    plan=ac.read(recovery.PLAN)
    design=plan['design']
    observed=ac.read(recovery.OBSERVED)
    match=next(r for r in ac.read(EVIDENCE)['native_records'] if r['champion']==plan['champion'])
    assert plan['utc']<match['started_utc'] and all(x['end_utc']<plan['utc'] for x in design['rejected'])
    assert match['conditioning_plan_sha256']==ac.sha(recovery.PLAN)==observed['plan_sha256']
    assert design['conditioned_input_sha256']==ac.sha(Path(match['target'])/'frame.inp')
    assert design['original_input_sha256']!=design['conditioned_input_sha256']
    assert all(item['sources']['frame.inp']==design['original_input_sha256'] for item in design['rejected'])
    assert all(item['physics_sha256']==match['physics_sha256'] for item in design['rejected'])
    assert observed['comparable'] and observed['bounds']==plan['tolerances']
    assert observed['static_sets']==match['states'] and observed['buckling_roots']==2*match['states']
    assert observed['frequencies']==48 and observed['log']['warnings']==observed['log']['errors']==0
    assert all(0<=observed['maximum_absolute_differences'][k]<=v for k,v in plan['tolerances'].items())
    correction=ac.read(DOC/'native_failure_F11.json')
    assert correction['prior_residual_withdrawn'] and correction['corrected_force_max_n']<.1
    assert correction['corrected_moment_max_nmm']<50 and correction['final_proof_sha256']==match['sha256']


def test_postlock_uq_has_separate_hashes_and_no_native_substitution():
    from IntelligentDesignEngine.deep_span.m3_blind import nominee_uq,t3_campaign
    trials=t3_campaign.load_a(protocol.frozen())
    lock=ac.read(RUN/'promotions.json')
    additional=nominee_uq.checked(lock,trials)
    data=ac.read(EVIDENCE)
    assert len(additional)==4 and additional==data['tables']['native_nominee_uq']
    assert len(data['tables']['ledger_a_uq_robustness'])==12
    for row,c in zip(additional,lock['champions'],strict=True):
        assert row['nominal_physics_sha256']==c['physics_sha256'] and row['M']==40
        assert row['hardening_triggered']==(row['nominal_p_feasible']<.95)
        assert row['same_as_ledger_a_uq']==(row['ledger_a_uq_hash']==c['physics_sha256'])
        assert row['study']=='post_lock_exploratory'
        cost=next(x for x in data['tables']['cost_fidelity_master_ledger']
                  if x['ledger']=='native' and x['bridge_id']==c['bridge_id'])
        assert cost['post_lock_perturbed']==row['perturbed_solves'] and cost['L3']==1
        if row['hardening_triggered']:
            assert row['hardened_physics_sha256']!=c['physics_sha256']
    index=data['tables']['native_artifact_index']
    assert all(r['engineering_release'] is False and Path(r['path']).is_file() for r in index)
    assert {r['physics_sha256'] for r in index}=={c['physics_sha256'] for c in lock['champions']}



def test_wire_slot_coverage_and_no_claim_for_unbudgeted_proposals():
    tables=ac.read(EVIDENCE)['tables']
    slots=tables['live_proposal_slots']
    assert len({(q['call_id'],q['slot']) for q in slots})==len(slots)
    assert len({q['call_id'] for q in slots})==sum(q['live_calls'] for q in tables['arm_summary'])
    for group in tables['arm_summary']:
        rows=[s for s in slots if s['arm']==group['arm']]
        assert sum(s['charged_L1'] for s in rows)==group['live_proposals']
        assert sum(s['intercepted'] is True for s in rows)==group['invalid']
        assert sum(s['healed'] is True for s in rows)==group['self_heals']
        assert sum(s['next_turn_opportunity'] is True for s in rows)==group['eligible_repairs']
        for s in rows:
            assert s['charged_L1']==s['charged_L2']==int(s['proposal_outcome']=='evaluated')
            assert s['engineering_release'] is False
            if s['budget_exhausted']:
                assert s['verified'] is None and s['intercepted'] is None and s['charged_L1']==0
            if s['intercepted']:
                assert not s['verified'] and s['category']



def test_external_probe_does_not_override_stability_or_select_the_ledger_champion():
    from IntelligentDesignEngine.deep_span.m3_blind import native_t3 as n,t3_uq,t3_campaign
    data=ac.read(DOC/'reference_check.json')
    digest=data.pop('sha256')
    assert digest==ac.seal(data) and data['engineering_release'] is False
    assert data['protocol_sha256']==protocol.frozen() and data['locked_promotions_sha256']==ac.sha(n.LOCK)
    assert ac.sha(DOC/'reference_check.json')==ac.sha(RUN/'reference_check'/'reference_check.json')
    assert data['started_utc']>ac.read(n.LOCK)['locked_utc'] and data['costs']['new_L3']==0
    specimen=data['f03_user_supplied']
    retained=data['f03_same_sections_original_ballast']
    assert specimen['recipe']==['ballast_0',*retained['recipe']] and retained['geometry']['clash_guard']['clash_count']>0
    row=specimen['observation']
    assert all(row['l2']['flags'].values()) and max(row['broadband_frf_z'],row['broadband_frf_y'])<=6
    assert row['k_nom']<1.5 and row['k_105']<1.5
    assert set(row['failures'])=={'overturn','overload'} and not row['verified']
    outcome=ac.read(t3_uq.path(specimen['bridge_id']))
    assert outcome['nominal']['physics_sha256']!=row['physics_sha256']
    winner=ac.read(RUN/'ledger_a'/(outcome['nominal_trial_id']+'.json'))['rows'][outcome['nominal_index']]
    assert winner['verified'] and min(winner['k_nom'],winner['k_105'])>=1.5
    assert all(ac.read(t3_campaign.path_a(*job))['completed_utc']<data['started_utc']
               for job in t3_campaign.jobs_a())


def test_unbudgeted_slots_and_prospective_predictions_are_audited_separately():
    from IntelligentDesignEngine.deep_span.m3_blind import supplementary_audit as post,t3_campaign as tc
    digest=protocol.frozen()
    study=ac.read(EVIDENCE)
    document=ac.read(DOC/'supplementary_audit.json')
    seal=document.pop('sha256')
    assert ac.seal(document)==seal and document['protocol_sha256']==digest
    assert ac.sha(DOC/'supplementary_audit.json')==ac.sha(post.ROOT/'audit.json')
    groups=document['tables']
    unused=groups['surplus_static_geometry']
    assert {(r['call_id'],r['slot']) for r in unused}=={
        (s['call_id'],s['slot']) for s in study['tables']['live_proposal_slots'] if s['budget_exhausted']}
    assert all(not r['accepted'] and r['L1']==r['full_L2']==r['L3']==0 for r in unused)
    assert all(r['clash_count']>0 and r['internal_mm3']>0 for r in unused if r['status']=='clash')
    positives,counts=post.prospective(tc.load_a(digest)+tc.load_b(digest))
    assert positives==groups['pigp_prospective_positives']
    assert counts==groups['pigp_prospective_summary']
    assert all(x['solver_calls']==x['predictions']==x['abstained']+x['prescreen_positive'] for x in counts)
    assert any(x['six_channel_false_passes'] for x in counts)
    assert any(x['six_channel_pass'] and not x['full_gate_pass'] for x in positives)
    assert all(not x['admitted_after_solve'] for x in positives if 'clash_guard' in x['real_failures'])

