"""One stratified lock, four native design decisions, serialized launches, no replacement."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
from pathlib import Path
import stat
import subprocess
import time
import numpy as np
from . import RUN,DOC,ac,require,protocol,screen
from . import t3_physics as phy,t3_campaign,t3_selection,t3_live
from .statistics import wilson
from ..m1_physics import graph_dsl as dsl,native,walkway_swept as walk
from ..m2_core import high_fidelity as hf,mechanics,active_mf_agent as agent
from ..m2_core.envelope_and_schemes import graph_sha256
from ..m2_core.t3_artifacts import put,publish,table

LOCK=RUN/'promotions.json'
MAX_WORKERS=1
METRICS=('stress_mpa','live_arm_ratio','f1_walk_hz','broadband_frf_z',
         'broadband_frf_y','lambda_cr','wheel_kn')


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def immutable(path):
    require(path.resolve()==path and path.is_file() and not path.stat().st_mode&stat.S_IWRITE,
            'missing or writable '+path.name)


def check_lock(value,digest,trials):
    digest_l=value.pop('sha256')
    require(ac.seal(value)==digest_l and value['protocol_sha256']==digest and
            value['locked_before_native'] is True and value['engineering_release'] is False,
            'native promotion seal')
    expected=t3_selection.nominate(trials)
    require(ac.seal(value['champions'])==ac.seal(expected),'selection drift')
    require(value['discovery']=={t['trial_id']:t['sha256'] for t in trials},'cohort drift')
    require(all(datetime.fromisoformat(t['completed_utc'])<=datetime.fromisoformat(value['locked_utc'])
                for t in trials),'native lock predates discovery')
    require(set(protocol.STRATA)=={c['stratum'] for c in expected} and len(expected)==4,'four strata')
    require(value['solver_sha256']==ac.sha(ac.fem.EXE) and ac.fem.EXE.name.lower()=='ansys180.exe',
            'ANSYS 18.0 executable')
    return dict(value,sha256=digest_l)


def load_lock(digest=None,trials=None):
    digest=digest or protocol.frozen()
    trials=t3_campaign.load_a(digest) if trials is None else trials
    immutable(LOCK)
    return check_lock(ac.read(LOCK),digest,trials)


def lock(digest,trials):
    if not LOCK.exists():
        require(not any((RUN/k).exists() for k in ('ansys','cad','walk','native')),'late promotion')
        winners=t3_selection.nominate(trials)
        require(len({c['physics_sha256'] for c in winners})==4,'non-distinct winners')
        value=dict(schema=protocol.SCHEMA,protocol_sha256=digest,max_workers=MAX_WORKERS,
                   locked_before_native=True,locked_utc=timestamp(),solver=str(ac.fem.EXE),
                   solver_sha256=ac.sha(ac.fem.EXE),champions=winners,
                   discovery={t['trial_id']:t['sha256'] for t in trials},engineering_release=False)
        value['sha256']=ac.seal(value)
        put(RUN,LOCK,value)
    frozen=load_lock(digest,trials)
    publish(RUN,DOC/'promotions.json',frozen)
    (DOC/'promotions.json').chmod(0o444)
    return frozen


def spec_for(c):
    base,cap=protocol.brief(c['bridge_id'])
    s=agent.apply_t3(base,c['recipe'])
    require(graph_sha256(s)==c['structural_graph_sha256'] and s.interface_lock,'changed graph')
    return s,cap


def native_input(c,trial):
    path=RUN/'native'/(c['bridge_id']+'.json')
    s,cap=spec_for(c)
    row=trial['rows'][c['index']]
    require(trial['sha256']==c['trace_digest'] and row['verified'] and row['recipe']==c['recipe'] and
            row['physics_sha256']==c['physics_sha256'],'substitution')
    if not path.exists():
        start=time.monotonic()
        pack=screen.prepare(s)
        require(pack[-1]==c['physics_sha256'],'physics identity drift')
        checked,_=phy.evaluate(s,pack,cap,exact_gap=True,adjoint=False)
        require(checked['verified'] and all(np.isclose(checked[k],row[k],rtol=1.e-7,atol=1.e-9)
                for k in METRICS),'exact promoted L2 replay')
        item=dict(schema=protocol.SCHEMA,engineering_release=False,champion=c,cap=cap,
                  assessment=checked['l2'],nominal_recheck=phy.scalars(checked['metrics']),
                  line_of_descent=dict(row['lineage'],l3_native_target=s.name),
                  promotion_sha256=ac.sha(LOCK),recheck_s=time.monotonic()-start)
        put(RUN,path,item)
    immutable(path)
    item=ac.read(path)
    require(item['champion']==c and item['promotion_sha256']==ac.sha(LOCK)
            and all(item['assessment']['flags'].values()),'native input identity')
    return s,path


def normalized_system(spec,layout,items):
    """The preflight supplies fabricated primitives, the STEP reader supplies a cut list."""
    if 'cut_geometry' not in items[0]:
        items=mechanics.md.takeoff(items)
    return hf.system(spec,layout,items)


def audited_cad(spec,live,preflight=True):
    """Run the stock exporter and preserve a failed collision verdict on the unchanged assembly."""
    cad=screen.bind(dsl.cad,RUN=RUN,fabricate=screen.fabricate)
    try:
        return cad(spec,live,preflight=preflight)
    except ValueError as exc:
        if str(exc)!='solid failure':
            raise
        layout,manifest=screen.fabricate(spec)
        folder=RUN/'cad'/(spec.name+'_'+ac.seal(manifest)[:12])
        cut=ac.read(folder/'cut.json')
        # A rejected STEP remains a failure. The paired native FE measurement is
        # still made on exactly its cuts, with no substitution or CAD correction.
        return folder,layout,cut['items']


def attempt(spec,path,live):
    prepare=screen.bind(native.prepare,RUN=RUN,cad=audited_cad,fabricate=screen.fabricate,
                        model=normalized_system,deck=hf.deck)
    geometry=screen.bind(walk.geometry,RUN=RUN)
    fn=screen.bind(hf.attempt,RUN=RUN,prepare=prepare,geometry=geometry)
    return fn(spec,path,live)


def fusion(cad_dir,live=False):
    worker=Path(__file__).with_name('_fusion_occt.py')
    target=cad_dir/'fusion.json'
    if live and not target.exists():
        api=dsl.h.show
        cmd=[str(api.UV),'run','--offline','--no-project','--python',str(api.UV.parents[1]/'python.exe'),
             '--script',str(worker),str(cad_dir)]
        tmp=cad_dir/'tmp'
        tmp.mkdir(exist_ok=True)
        with (cad_dir/'fusion.log').open('ab') as log:
            proc=subprocess.run(cmd,cwd=cad_dir,env=api.environment(tmp),stdin=subprocess.DEVNULL,
                                stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        require(proc.returncode==0,'OCCT Boolean diagnostic '+str(cad_dir))
    immutable(target)
    data=ac.read(target)
    require(data['engineering_release'] is False and data['worker']==ac.sha(worker) and
            data['t1_worker']==ac.sha(worker.parents[1]/'m1_physics'/'_fusion_occt.py') and
            data['source']==ac.sha(next(cad_dir.glob('*.step'))) and
            data['occt_sha256']==ac.sha(cad_dir/'occt.json'),'fusion input identity')
    A,B=data['layer_a'],data['layer_b']
    require(len(ac.read(cad_dir/'cut.json')['items'])==B['input_solids'] and
            B['input_solids']-A['input_solids']==data['diagnosis']['layer_a_exclusion_count'],
            'unattributed omissions from union')
    for layer in (A,B):
        if not layer['error']:
            require(layer['internal_mm3']==layer['pairwise_overlap_mm3']==layer['unclassified_overlap_mm3']
                    and layer['declared_contact_volume_mm3']==0 and
                    np.isclose(abs(layer['volume_in']-layer['volume_out'])/layer['volume_in'],
                               layer['relative_volume_error'],rtol=1.e-8,atol=1.e-12),
                    'Boolean volume accounting')
    return data


def native_metrics(audit):
    summary=audit['summary']
    broad=audit['frf_broadband']
    require(broad['band_hz']==[1.35,3.3] and 2 in broad['damping_pct'],'wrong native band')
    values=dict(stress_mpa=summary['stress_mpa'],live_arm_ratio=summary['live_arm']['ratio'],
                f1_walk_hz=audit['native']['walking']['hz'][0],lambda_cr=summary['lambda_cr'],
                wheel_kn=summary['wheel_kn'],broadband_frf_z=broad['Z2']['m36']['acc'],
                broadband_frf_y=broad['Y2']['m36']['acc'])
    require(all(np.isfinite(v) and v>0 for v in values.values()),'missing native observable')
    return values



def check_native(c,spec,trace,result,measured):
    """Independently recover the acceptance flags from logs, raw outputs and WLB tickets."""
    target=Path(result['target'])
    cad=Path(result['cad'])
    sweep_dir=Path(result['walk'])
    for folder,label in ((target,'ansys'),(cad,'cad'),(sweep_dir,'walk')):
        require(folder.resolve()==folder and folder.parent==RUN/label,'wrong native root')
    audit=ac.read(target/'audit.json')
    launch=ac.read(target/'launch.json')
    lock=ac.read(LOCK)
    require(Path(launch['command'][0])==ac.fem.EXE and launch['exit_code']==0 and
            launch['exe_sha256']==lock['solver_sha256']==audit['executable_sha256'] and
            launch['input_sha256']==ac.sha(target/'frame.inp') and
            datetime.fromtimestamp((target/'launch.json').stat().st_mtime,timezone.utc)>=
            datetime.fromisoformat(lock['locked_utc']),'native provenance')
    counts=ac.fem.check_log(target)
    require(audit['job']==spec.name and audit['graph_sha256']==ac.seal(ac.read(target/'graph.json'))
            and audit['files_sha256']['graph.json']==ac.sha(target/'graph.json') and
            audit['files_sha256']['modal.rst']==ac.sha(target/'modal.rst'),'native graph and modal binding')
    graph=ac.read(target/'graph.json')
    occt=ac.read(cad/'occt.json')
    contacts=ac.read(cad/'contacts.json')
    sweep=ac.read(sweep_dir/'sweep.json')
    deformed=ac.read(sweep_dir/'deformed.json')
    require(graph['step']==occt['step_sha256']==measured['source']==contacts['step'] and
            graph['cut']==ac.sha(cad/'cut.json')==occt['cut_sha256'] and
            ac.seal(graph['spec'])==ac.seal(dsl.stock_record(spec)) and
            sweep['input_sha256']==ac.sha(sweep_dir/'input.json') and
            sweep['motion_sha256']==ac.sha(sweep_dir/'motion.npz'),'CAD, FE and sweep identity')
    ticket=ac.read(target/'archive.json')
    require(ticket['audit_sha256']==ac.seal(audit) and result['archive']==ac.sha(target/'archive.json'),
            'archive binding')
    require(ticket['files'] and all(x['readback'] and (target/x['file']).is_symlink()
            and ac.sha(target/x['file'])==x['sha256'] for x in ticket['files']),'WLB path readback')
    esav=[x['file'] for x in ticket['files'] if x['file'].lower().endswith('.esav')]
    require(len(esav)<=1,'WLB slot budget')
    values=native_metrics(audit)
    summary=audit['summary']
    broad=audit['frf_broadband']
    q=result['metrics']
    require(q['live_arm']==values['live_arm_ratio'] and
            q['broadband_frf_z']==values['broadband_frf_z'] and q['broadband_frf_y']==values['broadband_frf_y'],
            'surrogate substitution')
    A=measured['layer_a']
    B=measured['layer_b']
    checks=dict(result['checks'])
    checks.update(
        ansys_log=counts['warning_count']==counts['error_count']==audit['warning_count']==audit['error_count']==0,
        broadband_2pct=max(values['broadband_frf_z'],values['broadband_frf_y'])<=6.,
        walking_floor=audit['walking_stiffness_floor']['floor_pass'],
        strength=summary['peak_util']<=1. and summary['stress_mpa']<=250.,
        live=max(summary['live_arm']['ratio'],summary['live_bay']['ratio'])<=1.,
        buckling=summary['lambda_cr']>=2.,
        rail=summary['rail_kn']>=6. and summary['seat_kn']>0 and 0<summary['wheel_kn']<=spec.bridge.wheel_kn,
        stability=q['k_nom']>=1.50 and q['k_105']>=1.50 and q['k_park']>=1.25,
        capped_mass=audit['mass_kg']<=trace['cap'],
        stock_occt=occt['internal_mm3']==occt['bridge_mm3']==0. and
                   contacts['sizes']==[len(ac.read(cad/'cut.json')['items'])],
        layer_a=bool(measured['layer_a_pass'] and A['valid'] and A['output_solids']==1 and
                     A['internal_mm3']==0 and A['relative_volume_error']<=1.e-6),
        layer_b=bool(measured['layer_b_four_valid_solids'] and B['output_solids']==4 and B['valid'] and
                     B['internal_mm3']==0 and B['relative_volume_error']<=1.e-6),
        loaded_sweep=sweep['continuous_loaded_walkability_pass'] and sweep['endpoint_reach_pass']
                    and not sweep['hits'] and sweep['governing']['mm']>0 and sweep['portal']['remaining_mm']>0,
        loaded_clearance=deformed['clearance_pass'] and deformed['structure']['mm']>=150.,
        pending_zero=ticket['pending']==result['pending']==ac.status()['pending']==0)
    # Additional T1-R2 study margins are recorded independently of the C2-T3-R1 gate.
    extra=dict(strength_90pct=summary['peak_util']<=.90,buckling_2_2=values['lambda_cr']>=2.2,
               total_deflection=max(summary['total_arm']['ratio'],summary['total_bay']['ratio'])<=1.,
               all_damping_extremes=max(broad[k]['m36']['acc'] for k in ('Y1','Y3','Z1','Z3'))<=6)
    evidence_files=[target/k for k in ('launch.json','graph.json','audit.json','archive.json','frame.inp','frame.out')]
    evidence_files+=[cad/k for k in ('occt.json','contacts.json','cut.json','fusion.json')]
    evidence_files+=[sweep_dir/k for k in ('input.json','sweep.json','motion.npz','deformed.json')]
    return dict(champion=c,physics_sha256=c['physics_sha256'],l3=values,
        target=str(target),cad=str(cad),walk=str(sweep_dir),native_ansys_pass=bool(result['passed'] and all(checks.values())),
        native_checks=checks,additional_t1_margins=extra,failed_checks=[k for k,v in checks.items() if not v],
        warning_count=audit['warning_count'],error_count=audit['error_count'],states=len(audit['cases']),
        stock_occt_internal_mm3=occt['internal_mm3'],stock_occt_bridge_mm3=occt['bridge_mm3'],
        layer_a_solids=A['output_solids'],layer_b_solids=B['output_solids'],layer_a_overlap_mm3=A['internal_mm3'],
        layer_b_overlap_mm3=B['internal_mm3'],loaded_sweep_margin_mm=sweep['governing']['mm'],
        portal_remaining_mm=sweep['portal']['remaining_mm'],structure_gap_mm=deformed['structure']['mm'],
        truck_gap_mm=deformed['truck']['mm'],wheel_seat_kn=summary['seat_kn'],rail_kn=summary['rail_kn'],
        k_nom=q['k_nom'],k_105=q['k_105'],k_park=q['k_park'],pending=ticket['pending'],
        archived_files=len(ticket['files']),esav_files=esav,archive_readback=all(x['readback'] for x in ticket['files']),
        sources={str(p):ac.sha(p) for p in evidence_files},engineering_release=False)


def proof_path(c):
    return RUN/'native'/(c['bridge_id']+'.proof.json')


def native_records(locked):
    results=[]
    for c in locked['champions']:
        path=proof_path(c)
        immutable(path)
        item=ac.read(path)
        sha=item.pop('sha256')
        require(ac.seal(item)==sha and c==item['champion'] and item['promotion_sha256']==ac.sha(LOCK),
                'native proof seal')
        results.append(dict(item,sha256=sha))
    return results


def fidelity(results,trials):
    byid={t['trial_id']:t for t in trials}
    rate=wilson(sum(not r['native_ansys_pass'] for r in results),len(results))
    out=[]
    for record in results:
        c=record['champion']
        r=byid[c['trial_id']]['rows'][c['index']]
        q=record['l3']
        item=dict(bridge_id=c['bridge_id'],stratum=c['stratum'],trial_id=c['trial_id'],arm=c['arm'],
                  seed=c['seed'],index=c['index'],physics_sha256=c['physics_sha256'],verified=r['verified'],
                  l2_to_l3_false_pass_rate=rate['rate'],l2_to_l3_false_pass_wilson_95=rate['ci'],
                  l2_to_l3_false_pass_wilson_low=rate['ci'][0],l2_to_l3_false_pass_wilson_high=rate['ci'][1],
                  native_proof_sha256=record['sha256'],engineering_release=False)
        for key in METRICS:
            item['l2_'+key]=r[key]
            item['l3_'+key]=q[key]
            item[key+'_relative_error_pct']=100*abs(r[key]-q[key])/abs(q[key])
        item.update(l2_live_deflection_ratio=r['live_arm_ratio'],l3_live_deflection_ratio=q['live_arm_ratio'])
        for key in ('native_ansys_pass','warning_count','error_count','failed_checks','states','stock_occt_internal_mm3',
                    'stock_occt_bridge_mm3','layer_a_solids','layer_b_solids','layer_a_overlap_mm3','layer_b_overlap_mm3',
                    'loaded_sweep_margin_mm','portal_remaining_mm','structure_gap_mm','truck_gap_mm','rail_kn',
                    'wheel_seat_kn','k_nom','k_105','k_park','pending','archived_files','esav_files','archive_readback',
                    'target','cad','walk','additional_t1_margins'):
            item[key]=record[key]
        out.append(item)
    return out



def flagship(results,trials):
    candidates=[r for r in results if r['champion']['flagship_eligible']]
    require(candidates,'no eligible trajectory')
    winner=min(candidates,key=lambda r:(not r['native_ansys_pass'],r['champion']['risk'],r['champion']['trial_id']))
    c=winner['champion']
    t=next(t for t in trials if t['trial_id']==c['trial_id'])
    initial=t['rows'][0]
    final=t['rows'][c['index']]
    require(t3_selection.switched(t,final) and final['l2']['verdict']=='PASS','missing direct topological intervention')
    diagnosis=t['turns'][0]['diagnostics']
    require(t['turns'][0]['patient_index']==0 and t['turns'][0]['before']==4,'baseline diagnostics mismatch')
    event=next(e for e in t['evolution_events'] if e['verified_physics_sha256']==c['physics_sha256'])
    require(event['event_id']==final['pigp']['event_id'] and event['zero_clash_verified'],'missing assimilation')
    reply=t['turns'][final['turn']-1]['receipt']
    request=ac.read(RUN/'sse'/reply['call_id']/'record.json')['request']
    answer=t3_live.decode_answer(t3_live.receipt(reply['call_id'],request)['raw'])
    require(answer['recipes'][final['slot']-1]==final['recipe']==c['recipe'],'recipe is not in live answer')
    turn_records=[]
    for turn in t['turns']:
        item=turn['receipt']
        data=ac.read(RUN/'sse'/item['call_id']/'record.json')
        turn_records.append(dict(turn,answer=t3_live.decode_answer(data['raw'])))
    actual=ac.read(RUN/'native'/(c['bridge_id']+'.json'))
    return dict(schema='6.3.1',protocol=protocol.SCHEMA,bridge_id=c['bridge_id'],trial_id=t['trial_id'],
                protocol_sha256=t['protocol_sha256'],trial_sha256=t['sha256'],locked_before_native=True,
                promotions_sha256=ac.sha(LOCK),baseline=initial,diagnostics=diagnosis,
                failure_regime=diagnosis['diagnose_modal_strain_energy']['failure_regime'],
                chief_turns=turn_records,chief_recipe=final['recipe'],hypothesis=final['hypothesis'],
                selected_turn=final['turn'],selected_slot=final['slot'],selected_candidate=final,
                trajectory=t['rows'],interceptions=t['hallucinations'],
                evolution_events=t['evolution_events'],selected_update=event,
                l2_final=actual['assessment'],lineage=actual['line_of_descent'],
                native=winner,native_pass=winner['native_ansys_pass'],engineering_release=False)


def flagship_md(value):
    t=value
    baseline,final=t['baseline'],t['selected_candidate']
    native=t['native']
    ev=t['selected_update']
    lines=['# 6.3.1  From a measured broadband failure to the locked native test','',
           'engineering_release = false','',
           f"Bridge {t['bridge_id']} used trial {t['trial_id']}. Baseline Z and Y were "
           f"{baseline['broadband_frf_z']:.6f} and {baseline['broadband_frf_y']:.6f} at 2% damping over 1.35–3.30 Hz. "
           f"The observed failure list was {', '.join(baseline['failures'])}.",
           '',f"The diagnostic regime was {t['failure_regime']}. The triage rule recommends a topology change "
           'when the uniform unstayed portal exceeds the band limit. It does not establish mathematical necessity.',
           '','## Baseline mechanisms','']
    tools=t['diagnostics']
    for mode in tools['diagnose_modal_strain_energy']['modes']:
        zones=', '.join(f"{z['zone']} {z['percent']:.2f}%" for z in mode['top_zones'])
        lines.append(f"- Mode {mode['mode']} at {mode['hz']:.5f} Hz was dominated by {zones}.")
    stress=tools['diagnose_stress_and_buckling_path']
    geometry=tools['diagnose_geometry_and_clash']
    probe=tools['probe_coupled_interaction']
    corner=tools['query_norm_dfm_and_uq']['uq_corner']
    lines+=['',f"The stress hotspot was {stress['hotspot']['part']} under {stress['hotspot']['case']}. "
        f"The critical compression-work share was {stress['compression_work']['work_share']:.3%}. "
        f"The minimum rail reaction was {baseline['rail_kn']:.4f} kN and the wheel maximum was {baseline['wheel_kn']:.4f} kN.",
        '',f"The exact soffit gap was {geometry['min_soffit_gap_mm']:.3f} mm. "
        f"The four-cell contrast was largest on {probe['largest_interaction']}. The combined UQ corner passed = {corner['passed']}.",
        '','## Live Chief turns','',
        '| Turn | Patient index | New analyses | Tokens | Wire SHA-256 |','|---:|---:|---:|---:|---|']
    for turn in t['chief_turns']:
        rec=turn['receipt']
        lines.append(f"| {turn['turn']} | {turn['patient_index']} | {turn['after']-turn['before']} | "
                     f"{rec['usage']['total_tokens']} | {rec['wire_sha256']} |")
    lines+=['',f"Turn {t['selected_turn']}, slot {t['selected_slot']} proposed {', '.join(t['chief_recipe'])}.",
            '',f"Model hypothesis — {t['hypothesis']}",'',
            f"Event {ev['event_id']} remained labelled {ev['status']}. Maximum limit-normalized σ changed "
            f"from {ev['sigma_before']:.6g} to {ev['sigma_after']:.6g}. The minimum predicted safety probability "
            f"changed from {ev['p_safe_before']:.6g} to {ev['p_safe_after']:.6g}. The pointwise MAE changed "
            f"from {ev['mae_before']:.6g} to {ev['mae_after']:.6g}. These are assimilation measurements.",
            '',f"L2 passed with mass {final['mass_t']:.5f} t. The immutable lock SHA-256 was {t['promotions_sha256']}.",
            '','## Native and stock STEP checks','','| Channel | L2 | L3 |','|---|---:|---:|']
    for k in METRICS:
        lines.append(f"| {k} | {final[k]:.7g} | {native['l3'][k]:.7g} |")
    lines+=['',f"Native combined result = {native['native_ansys_pass']}. ANSYS recorded {native['warning_count']} warnings and "
        f"{native['error_count']} errors. Stock OCCT measured {native['stock_occt_internal_mm3']} mm³ internal and "
        f"{native['stock_occt_bridge_mm3']} mm³ bridge overlap. The Boolean counts were {native['layer_a_solids']} and "
        f"{native['layer_b_solids']}. Loaded sweep margin was {native['loaded_sweep_margin_mm']:.4f} mm. "
        f"WLB pending = {native['pending']}.",f"Failed checks — {', '.join(native['failed_checks']) or 'none'}.",
        '',f"Native run folder — {native['target']}"]
    return ('\n'.join(lines)+'\n').encode('utf-8')


def run():
    digest=protocol.frozen()
    with t3_campaign.exclusive():
        trials=t3_campaign.load_a(digest)
        ac.status()
        locked=lock(digest,trials)
        byid={t['trial_id']:t for t in trials}
        # Replay every graph before any solid export or native job.
        cohort=[(c,*native_input(c,byid[c['trial_id']])) for c in locked['champions']]
        for c,spec,path in cohort:
            proof=proof_path(c)
            if proof.exists():
                immutable(proof)
                continue
            if (RUN/'native'/'conditioning_plan.json').is_file():
                raise ValueError('sealed recovery in progress, use the same conditioned launch entry point')
            require(ac.sha(LOCK)==ac.sha(DOC/'promotions.json'),'lock drift before solver')
            ac.status()
            started=timestamp()
            print('serial native',c['stratum'],spec.name,flush=True)
            result=attempt(spec,path,True)
            measured=fusion(Path(result['cad']),True)
            trace=ac.read(path)
            checked=check_native(c,spec,trace,result,measured)
            duration=ac.read(path.with_suffix('.result.json'))['L3_s']
            checked.update(prelock_rechecks=1,started_utc=started,finished_utc=timestamp(),
                           promotion_sha256=ac.sha(LOCK),input_sha256=ac.sha(path),
                           result_sha256=ac.sha(path.with_suffix('.result.json')),
                           l3_s=duration,fusion_s=measured['elapsed_s'],
                           elapsed_s=trace['recheck_s']+duration+measured['elapsed_s'])
            checked['sha256']=ac.seal(checked)
            put(RUN,proof,checked)
            print(spec.name,checked['native_ansys_pass'],checked['failed_checks'],checked['l3'],flush=True)
        records=native_records(locked)
        # Only the verifier publishes final tables. Re-running this entry point cannot
        # replace a conditioned design or overwrite the verified fidelity comparison.
        from . import native_recovery, native_accounting
        rejected=[]
        for rec in records:
            if 'conditioning_plan_sha256' in rec:
                c=rec['champion']
                rejected.extend(native_recovery.check_proof(c,spec_for(c)[0],rec,full=False))
        native_accounting.validate_inventory(records,rejected)
        print('native completed',len(records),'pending',ac.status()['pending'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',required=True,action='store_true')
    parser.parse_args()
    run()
