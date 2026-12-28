"""Conserve all native launch logs, including rejected checks on the original graph."""
from datetime import datetime
from pathlib import Path

from . import RUN, ac, require, protocol
from . import native_recovery as recovery, native_t3 as nt


def validate_inventory(records, rejected):
    """Require a complete, disjoint partition by file path and a single bound design per stratum."""
    selected = {Path(r['target']) for r in records}
    refused = {Path(r['path']) for r in rejected}
    nominees = {r['champion']['bridge_id']: r for r in records}
    require(len(nominees) == len(selected) == len(records) == len(protocol.STRATA)
            and {r['champion']['stratum'] for r in records} == set(protocol.STRATA)
            and len({r['physics_sha256'] for r in records}) == len(records), 'duplicate or missing nominee')
    require(len(refused) == len(rejected) and not selected.intersection(refused)
            and selected | refused == recovery.native_folders(), 'unaccounted solver target')
    require({p.parent for p in RUN.rglob('frame.out')} == selected | refused
            and {p.parent for p in RUN.rglob('frame.inp')} == selected | refused,
            'unaccounted native input or output')
    for kind in ('cad', 'walk'):
        require({Path(r[kind]) for r in records} == {p for p in (RUN/kind).iterdir() if p.is_dir()},
                'unaccounted '+kind)
    conditioned = [r for r in records if 'conditioning_plan_sha256' in r]
    if recovery.PLAN.exists():
        require(len(conditioned) == 1 and rejected == ac.read(recovery.PLAN)['design']['rejected'],
                'incomplete numerical history')
    else:
        require(not conditioned and not rejected, 'unplanned retry')
    for item in rejected:
        winner = nominees[item['bridge_id']]
        require(winner in conditioned and winner['physics_sha256'] == item['physics_sha256']
                and winner['champion']['trial_id'] == item['trial_id']
                and item['acceptance'] == 'REJECTED' and item['log']['warnings'] > 0,
                'unbound warning run')
    require(sum(len(r['esav_files']) for r in records) <= len(nominees)
            and all(len(r['esav_files']) <= 1 for r in records), 'WLB slot use')


def attempts(records, rejected):
    """Use MAPDL elapsed seconds, independently of launch-wrapper wall times."""
    validate_inventory(records, rejected)
    rows = []
    for r in records:
        c = r['champion']
        cad = Path(r['cad'])
        earlier = [x for x in rejected if x['bridge_id'] == c['bridge_id']]
        for old in earlier + [None]:
            folder = Path(old['path'] if old else r['target'])
            launch = ac.read(folder/'launch.json')
            log = recovery.log_numbers(folder)
            command = launch['command']
            threads = int(command[command.index('-np')+1])
            require(log['processes'] == 1, 'non-serial solver count')
            if old:
                require(old['log'] == log and threads == old['command_threads'], 'warning record drift')
            else:
                require(threads == log['threads'] and Path(launch['workdir']) == folder
                        and launch['exit_code'] == 0 and log['warnings'] == log['errors'] == 0
                        and Path(command[command.index('-i')+1]) == folder/'frame.inp'
                        and Path(command[command.index('-o')+1]) == folder/'frame.out', 'invalid final launch')
            start = recovery.utc((folder/'frame.inp').stat().st_ctime)
            end = recovery.utc((folder/'frame.out').stat().st_mtime)
            require(ac.read(nt.LOCK)['locked_utc'] < start < end < r['finished_utc']
                    and recovery.utc((cad/'occt.json').stat().st_mtime) < start
                    and end < recovery.utc((cad/'fusion.json').stat().st_mtime),
                    'promotion, stock export, solve or fusion out of order')
            rows.append(dict(bridge_id=c['bridge_id'], stratum=c['stratum'], trial_id=c['trial_id'],
                physics_sha256=c['physics_sha256'], structural_graph_sha256=c['structural_graph_sha256'],
                original_input_sha256=(ac.read(recovery.PLAN)['design']['original_input_sha256']
                                       if earlier else ac.sha(folder/'frame.inp')),
                input_sha256=ac.sha(folder/'frame.inp'), frame_out_sha256=ac.sha(folder/'frame.out'),
                launch_sha256=ac.sha(folder/'launch.json'), target=str(folder),
                disposition=old['acceptance'] if old else ('ACCEPTED' if r['native_ansys_pass'] else 'FAILED'),
                retained_for_fidelity=old is None, input_created_utc=start, output_closed_utc=end,
                command_threads=threads, command_provenance=old['command_provenance'] if old else 'original receipt',
                units='cm daN tonne s' if earlier and not old else 'mm N tonne s',
                esav_archived=0 if old else len(r['esav_files']), **log))
    rows.sort(key=lambda x:x['input_created_utc'])
    require(all(x['output_closed_utc'] < y['input_created_utc'] for x,y in zip(rows, rows[1:])),
            'overlapping ANSYS logs')
    return rows


def master_costs(costs, records, logs):
    """L3 counts promoted design evaluations. L3_launches includes failed native invocations."""
    for row in costs:
        row.update(L3_launches=0, L3_rejected=0, mapdl_elapsed_s=0., archived_esav=0)
        if row['ledger'] != 'native':
            continue
        same = [entry for entry in logs if entry['bridge_id'] == row['bridge_id']]
        record = next(r for r in records if r['champion']['bridge_id'] == row['bridge_id'])
        rejected = [q for q in same if not q['retained_for_fidelity']]
        require(sum(q['retained_for_fidelity'] for q in same) == row['L3'] == 1, 'native cost identity')
        # The rejected run lacks a start timer. Count from the original CAD folder creation
        # including every intervening pause, rather than estimating a missing duration.
        start = (recovery.utc(Path(record['cad']).stat().st_ctime) if rejected else record['started_utc'])
        stop = record['finished_utc']
        elapsed = (datetime.fromisoformat(stop)-datetime.fromisoformat(start)).total_seconds()
        recheck_s = ac.read(RUN/'native'/(row['bridge_id']+'.json'))['recheck_s']
        require(start <= same[0]['input_created_utc'] and elapsed >= sum(q['elapsed_s'] for q in same),
                'native window shorter than solver time')
        row.update(L3_launches=len(same), L3_rejected=len(rejected),
                   mapdl_elapsed_s=sum(q['elapsed_s'] for q in same),
                   rejected_mapdl_s=sum(q['elapsed_s'] for q in rejected),
                   archived_esav=sum(q['esav_archived'] for q in same),
                   native_start_basis='original CAD creation' if rejected else 'recorded attempt start',
                   native_window_start_utc=start, native_window_stop_utc=stop,
                   native_window_s=elapsed, nominal_recheck_s=recheck_s,
                   recorded_proof_elapsed_s=record['elapsed_s'], wall_clock_s=elapsed+recheck_s)
    require(sum(row['L3_launches'] for row in costs) == len(logs), 'lost launch costs')
    return costs


def correction(records):
    """Publish the superseding finding without rewriting the immutable earlier snapshot."""
    plan = ac.read(recovery.PLAN)
    design = plan['design']
    prior = RUN/'native_failure_F11.json'
    snapshot = RUN/'evidence.json'
    winner = next(r for r in records if r['champion'] == plan['champion'])
    observed = ac.read(recovery.OBSERVED)
    require(ac.sha(prior) == design['original_failure_sha256']
            and ac.sha(snapshot) == design['original_snapshot_sha256'], 'historical evidence drift')
    balance = [r['corrected_balance'] for r in design['rejected']]
    note = dict(schema=protocol.SCHEMA, engineering_release=False, bridge_id=winner['champion']['bridge_id'],
        subject='Correction to the earlier equilibrium diagnosis. All warning-bearing launches remain rejected.',
        historical_failure=str(prior), historical_failure_sha256=ac.sha(prior),
        historical_snapshot=str(snapshot), historical_snapshot_sha256=ac.sha(snapshot),
        protocol_sha256=ac.read(nt.LOCK)['protocol_sha256'], promotion_lock_sha256=ac.sha(nt.LOCK),
        physics_sha256=winner['physics_sha256'], case_order=design['case_order'],
        rejection_reason='ANSYS element coefficient ratio warning in the original mm and N system',
        prior_residual_withdrawn=True, equilibrium_check='T1 load order regenerated by byte-identical input',
        corrected_force_max_n=max(item['maximum_force_n'] for item in balance),
        corrected_moment_max_nmm=max(item['maximum_moment_nmm'] for item in balance),
        rejected=design['rejected'], plan_sha256=ac.sha(recovery.PLAN), comparison=observed,
        comparison_sha256=ac.sha(recovery.OBSERVED), final_proof_sha256=winner['sha256'],
        final_native_pass=winner['native_ansys_pass'])
    note['sha256'] = ac.seal(note)
    lines = ['# F11 diagnostic correction and launch history', '', 'engineering_release = false', '',
        'The earlier 21,000 N imbalance finding is withdrawn. Sorting the JSON case keys changed the order used '
        'to pair applied loads with RST records. The regenerated T1 load book reproduced the original APDL bytes. '
        f"Across {design['sets']} ordered sets, the largest residual force component was "
        f"{note['corrected_force_max_n']:.9g} N and the largest moment component was "
        f"{note['corrected_moment_max_nmm']:.9g} N mm.", '',
        'The original launches still fail the zero-warning gate. The rejected binaries are retained on E for '
        'comparison only. The initial diagnostic bypassed the log check in memory to inspect a rejected file. '
        'All results used for acceptance passed the unchanged T1 log reader.', '',
        '| Rejected folder | Errors | Warnings | Threads logged | Elapsed, s | Provenance |',
        '|---|---:|---:|---:|---:|---|']
    for x in design['rejected']:
        log = x['log']
        lines.append(f"| {Path(x['path']).name} | {log['errors']} | {log['warnings']} | "
                     f"{log['threads']} | {log['elapsed_s']:.1f} | {x['command_provenance']} |")
    lines += ['', '## Same design in centimetres and decanewtons','',
        'The input and result conversions were specified after diagnosis and before the final run. '
        'The base mass and time units stay tonnes and seconds. The cut list, connections, graph, STEP, '
        'load sequence, solver and physical tolerances are the same. The check uses all static '
        f"sets, {observed['buckling_roots']} buckling roots, {observed['frequencies']} frequencies "
        'and walking broadband responses at 2% damping.', '',
        '| Quantity | Maximum absolute difference | Preset limit |', '|---|---:|---:|']
    for key, value in observed['maximum_absolute_differences'].items():
        lines.append(f"| {key} | {value:.9g} | {observed['bounds'][key]:.9g} |")
    lines += ['', f"Physical graph hash — {winner['physics_sha256']}",
              f"Plan SHA-256 — {note['plan_sha256']}", f"Comparison SHA-256 — {note['comparison_sha256']}",
              f"Final combined native pass — {winner['native_ansys_pass']}",
              f"Prior snapshot retained at {snapshot}", f"Historical diagnosis retained at {prior}"]
    return note, ('\n'.join(lines)+'\n').encode('utf-8')



def evidence_index(records):
    """Attach a release lock to each unmodified upstream artifact by path and content hash."""
    rows=[]
    for r in records:
        c=r['champion']
        source={Path(name):digest for name,digest in r['sources'].items()}
        folder=Path(r['target'])
        cad=Path(r['cad'])
        for name,digest in ac.read(folder/'audit.json')['files_sha256'].items():
            source[folder/name]=digest
        for entry in ac.read(folder/'archive.json')['files']:
            source[folder/entry['file']]=entry['sha256']
        step,=cad.glob('*.step')
        source[step]=ac.read(cad/'occt.json')['step_sha256']
        control=RUN/'native'/(c['bridge_id']+'.json')
        for path in (control, control.with_suffix('.result.json'), nt.proof_path(c)):
            source[path]=ac.sha(path)
        for path,digest in sorted(source.items()):
            require(path.is_relative_to(RUN) and path.is_file() and ac.sha(path)==digest, 'native artifact drift')
            key='inherited from sealed native proof'
            if path.suffix.lower()=='.json':
                data=ac.read(path)
                if 'engineering_release' in data:
                    require(data['engineering_release'] is False, 'native release flag')
                    key='explicit in original'
                else:
                    require(path.parent==Path(r['walk']) and path.name in ('input.json','deformed.json'),
                            'unexpected omission in receipt '+str(path))
                    key='stock T1 walkway input or intermediate, covered by proof'
            rows.append(dict(bridge_id=c['bridge_id'],physics_sha256=r['physics_sha256'],
                             path=str(path),sha256=digest,proof_sha256=r['sha256'],scope=key,
                             archived_link=path.is_symlink(),engineering_release=False))
    return rows

