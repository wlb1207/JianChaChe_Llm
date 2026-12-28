"""Numerical recovery for a locked, warning-rejected native promotion.

All unsuccessful runs remain on E:. Their binaries provide independent comparisons
only. The accepted solve must pass the original ANSYS and T1 checks on its own.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import json

import numpy as np

from . import RUN, DOC, ac, protocol, require, screen, t3_campaign
from . import native_t3 as nt, native_units as units
from ..m1_physics import native, results, walkway_swept as walk
from ..m2_core import high_fidelity as hf
from ..m2_core.t3_artifacts import put

PLAN = RUN/'native'/'conditioning_plan.json'
OBSERVED = RUN/'native'/'unit_comparison.json'
# Dimensioned tolerances for a cross-unit check, fixed before the conditioned solve.
BOUNDS = dict(translation_mm=0.001, rotation_rad=1e-6, reaction_n=0.05,
              corner_stress_mpa=0.005, mass_kg=0.001, frequency_hz=1e-4,
              root_relative=1e-4, modal_response=0.005)
HISTORY = {'F11_np2_warning': 'original folder retained under failed_native_runs after relocation',
           'F11_retry_np1': 'requested one thread, wrapper recorded two in the command',
           'F11_retry_np1_receipted': 'launch record reconstructed after writer exception, exit code unverified'}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def native_folders():
    return {p for group in ('ansys', 'failed_native_runs') for p in (RUN/group).glob('*') if p.is_dir()}


def log_numbers(folder):
    """Read the unedited MAPDL text, including warning counters and the actual thread count."""
    text = (folder/'frame.out').read_text('ascii', errors='replace')
    def value(pattern, cast=int):
        found = re.findall(pattern, text, re.I)
        require(len(found) == 1, 'missing or ambiguous native log field '+pattern)
        return cast(found[0])
    match = re.search(r'Range of element maximum matrix coefficients in global coordinates\s+'
                      r'Maximum =\s*([\d.E+\-]+) at element (\d+)\.\s+'
                      r'Minimum =\s*([\d.E+\-]+) at element (\d+)\.', text, re.I)
    require(match and 'ANSYS RUN COMPLETED' in text and 'Release: Release 18.0' in text, 'v180 status')
    hi, i, lo, j = match.groups()
    return dict(warnings=value(r'NUMBER OF WARNING\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)'),
                errors=value(r'NUMBER OF ERROR\s+MESSAGES ENCOUNTERED\s*=\s*(\d+)'),
                threads=value(r'Number of threads per process requested\s*:\s*(\d+)'),
                processes=value(r'Number of processes requested\s*:\s*(\d+)'),
                elapsed_s=value(r'Elapsed Time \(sec\)\s*=\s*([\d.]+)', float),
                maximum=float(hi), minimum=float(lo), ratio=float(hi)/float(lo),
                maximum_element=int(i), minimum_element=int(j),
                engineering_release=False)


def original_order(spec):
    folder, layout, parts = nt.audited_cad(spec, False, preflight=False)
    graph = nt.normalized_system(spec, layout, parts)
    graph.update(spec=nt.dsl.stock_record(spec), cut=ac.sha(folder/'cut.json'),
                 step=ac.read(folder/'occt.json')['step_sha256'])
    # JSON canonicalization sorts keys. Recompute insertion order from the load
    # book and require byte identity with the entire historical APDL sequence.
    return graph, hf.deck(graph, spec), folder


def force_balance(path, graph):
    rst = results.reader.read_binary(str(path/'static0.rst'))
    anchors = dict(zip(native.anchors(graph), graph['supports'], strict=True))
    history = native.states(graph)
    require(np.array_equal(rst.time_values, np.arange(1, len(history)+1)), 'missing result set')
    residuals = []
    for k, (_, label) in enumerate(history):
        net = graph['cases'][label].copy()
        reactions, ids, dofs = rst.nodal_reaction_forces(k)
        for i, j, force in zip(ids, dofs, reactions, strict=True):
            net[anchors.get(i,i)-1, j-1] += force
        residuals.append(np.r_[net[:,:3].sum(0),
                              (net[:,3:]+np.cross(graph['nodes'], net[:,:3])).sum(0)])
    maxima = np.abs(residuals).max(axis=0)
    return dict(sets=len(residuals), maximum_force_n=float(maxima[:3].max()),
                maximum_moment_nmm=float(maxima[3:].max()), component_abs_max=maxima.tolist(),
                engineering_release=False)


def rejected(path, graph, raw, champion):
    require(path.resolve() == path and path.name in HISTORY, 'unrecognized failed solve')
    require((path/'frame.inp').read_bytes() == raw and ac.seal(graph) == ac.seal(ac.read(path/'graph.json')),
            'failed solve differs from locked physics or load order')
    log = log_numbers(path)
    err = (path/'frame.err').read_text('ascii', errors='replace')
    require(log['warnings'] == err.count('Coefficient ratio exceeds 1.0e8') > 0 and
            log['errors'] == 0 and log['processes'] == 1 and log['ratio'] > 1.e8,
            'failure not isolated to native element coefficients')
    require(not (path/'archive.json').exists() and not (path/'frame.esav').is_symlink(),
            'a rejected run was archived')
    # Diagnostic read only. Do not call an acceptance extractor on a rejected run.
    checks = force_balance(path, graph)
    require(checks['maximum_force_n'] < .1 and checks['maximum_moment_nmm'] < 50, 'unresolved equilibrium')
    launch = ac.read(path/'launch.json')
    sources = {x.name:ac.sha(x) for x in path.iterdir() if x.is_file() and
               x.suffix.lower() in ('.rst', '.inp', '.out', '.err', '.json', '.esav', '.txt', '.log')}
    return dict(bridge_id=champion['bridge_id'], physics_sha256=champion['physics_sha256'],
                trial_id=champion['trial_id'], path=str(path), sources=sources,
                command_threads=int(launch['command'][launch['command'].index('-np')+1]),
                command_provenance=HISTORY[path.name], acceptance='REJECTED', log=log,
                start_utc=utc((path/'frame.inp').stat().st_ctime),
                end_utc=utc((path/'frame.out').stat().st_mtime), corrected_balance=checks,
                engineering_release=False)


def plan_data(champion, spec):
    graph, raw, cad = original_order(spec)
    normalized, commands = units.convert(raw)
    folders = sorted((x for x in native_folders() if x.name in HISTORY),
                     key=lambda p:(p/'frame.inp').stat().st_ctime)
    require({p.name for p in folders} == set(HISTORY), 'incomplete rejected run inventory')
    rejected_runs = [rejected(path, graph, raw, champion) for path in folders]
    require(all(a['end_utc'] < b['start_utc'] for a,b in zip(rejected_runs,rejected_runs[1:])),
            'overlapping rejected runs')
    return dict(schema=protocol.SCHEMA, promotion_sha256=ac.sha(nt.LOCK), champion=champion,
                original_input_sha256=digest(raw), conditioned_input_sha256=digest(normalized),
                conditioned_folder=str(RUN/'ansys'/(spec.name+'_'+digest(normalized)[:12])),
                original_graph_sha256=ac.seal(graph), step_sha256=graph['step'], cad=str(cad),
                case_order=list(graph['cases']), sets=len(native.states(graph)),
                command_counts=commands, units=units.UNITS, tolerances=BOUNDS, rejected=rejected_runs,
                original_failure_sha256=ac.sha(RUN/'native_failure_F11.json'),
                original_snapshot_sha256=ac.sha(RUN/'evidence.json'),
                implementation={p.name:ac.sha(p) for p in (Path(__file__), Path(units.__file__),
                                                          Path(native.__file__), Path(results.__file__))},
                engineering_release=False)


def check_plan(plan, champion, spec):
    nt.immutable(PLAN)
    require(plan['champion'] == champion and plan['promotion_sha256'] == ac.sha(nt.LOCK)
            and plan['units'] == units.UNITS and plan['tolerances'] == BOUNDS, 'unit conversion plan drift')
    require(ac.seal(plan_data(champion, spec)) == ac.seal(plan['design']), 'conditioning design drift')
    return plan['design']


def signed_comparison(path, reference, g, data, field):
    """Compare all 216 static sets, both roots per set, 48 frequencies and both damped responses."""
    old = results.reader.read_binary(str(reference/'static0.rst'))
    new = units.ResultsInMillimetres(str(path/'static0.rst'))
    errors = dict.fromkeys(BOUNDS, 0.)
    errors['mass_kg'] = abs(float(np.loadtxt(reference/'mass.txt'))*1000-data['mass_kg'])
    def update(k,delta):
        difference = float(np.max(np.abs(delta)))
        require(np.isfinite(difference), 'nonfinite '+k)
        errors[k] = max(errors[k], difference)
    n, ne = len(g['nodes']), len(g['beams'])
    require(len(field) == old.nsets == new.nsets == len(native.states(g)), 'cross-unit static sets')
    for k, u in enumerate(field):
        v = ac._dof(old, k, n)
        update('translation_mm', v[:,:3]-u[:,:3])
        update('rotation_rad', v[:,3:]-u[:,3:])
        rf,ids,dofs = old.nodal_reaction_forces(k)
        paired,ii,jj = new.nodal_reaction_forces(k)
        require(np.array_equal(ids,ii) and np.array_equal(dofs,jj), 'cross-unit support indices')
        update('reaction_n', rf-paired)
        def stress(rst):
            return np.stack([x[30:40] for x in ac.fem._read_elements(rst,k,'EMS',ne)])
        update('corner_stress_mpa', stress(old)-stress(new))
        roots = results.reader.read_binary(str(reference/f'static{k+1}.rst')).time_values
        update('root_relative', (roots-data['cases'][k]['roots'])/roots)
    for scope, stem in (('walking','modal'),('braking','modalpre')):
        archived = results.reader.read_binary(str(reference/(stem+'.rst')))
        update('frequency_hz', archived.time_values-data['native'][scope]['hz'])
        if scope == 'walking':
            phi = np.stack([ac._dof(archived,i,n) for i in range(archived.nsets)], axis=2)
            old_band = results.frf_broadband(g,phi,archived.time_values)
            for key in ('Y2','Z2'):
                update('modal_response', old_band[key]['m36']['acc']-data['frf_broadband'][key]['m36']['acc'])
    return dict(maximum_absolute_differences=errors, bounds=BOUNDS, static_sets=len(field),
                buckling_roots=2*len(field), frequencies=sum(len(data['native'][x]['hz']) for x in ('walking','braking')),
                comparison_source=str(reference), native=str(path), plan_sha256=ac.sha(PLAN),
                comparable=all(errors[k] <= BOUNDS[k] for k in BOUNDS), log=log_numbers(path),
                engineering_release=False)



def start_plan(c, spec, lock):
    proof_files = [nt.proof_path(other) for other in lock['champions'] if other != c]
    require(len(proof_files) == 3 and all(p.is_file() for p in proof_files), 'unfinished previous confirmations')
    for p in proof_files:
        nt.immutable(p)
    if not PLAN.exists():
        design = plan_data(c, spec)
        require(not Path(design['conditioned_folder']).exists() and not nt.proof_path(c).exists(),
                'conditioning plan must precede new launch')
        require(len(native_folders()) == len(proof_files)+len(design['rejected']), 'unexpected prior run')
        require(sum(len(ac.read(p)['esav_files']) for p in proof_files) == 3, 'archive slot accounting')
        require(ac.status()['reserve']['.esav'] >= 1, 'no available WLB slot')
        require(ac.sha(nt.LOCK) == ac.sha(DOC/'promotions.json'), 'public promotion substitution')
        put(RUN, PLAN, dict(utc=nt.timestamp(), design=design, champion=c,
                            promotion_sha256=ac.sha(nt.LOCK), units=units.UNITS, tolerances=BOUNDS,
                            max_workers=1, engineering_release=False))
        nt.immutable(PLAN)
        require(ac.seal(ac.read(PLAN)['design']) == ac.seal(design), 'plan readback')
        return design
    return check_plan(ac.read(PLAN), c, spec)


def prepare_from_plan(design):
    def checked_deck(g,s):
        require(ac.seal(g) == design['original_graph_sha256'] and
                list(g['cases']) == design['case_order'], 'changed load sequence')
        raw = hf.deck(g, s)
        encoded, counts = units.convert(raw)
        require(digest(raw) == design['original_input_sha256'] and
                digest(encoded) == design['conditioned_input_sha256'] and
                counts == design['command_counts'], 'native unit audit mismatch')
        return encoded
    def stock_cad(spec, live, preflight):
        # Use the original stock STEP. There is no new CAD fabrication in the retry.
        folder, layout, items = nt.audited_cad(spec, False, preflight=preflight)
        require(str(folder) == design['cad'] and ac.read(folder/'occt.json')['step_sha256'] == design['step_sha256'],
                'STEP drift before rescaled analysis')
        return folder,layout,items
    return screen.bind(native.prepare, RUN=RUN, cad=stock_cad, fabricate=screen.fabricate,
                       model=nt.normalized_system, deck=checked_deck)


def compare_before_archive(design, spec, g, target, fast):
    require(str(target) == design['conditioned_folder'] and ac.sha(target/'frame.inp') ==
            design['conditioned_input_sha256'], 'unrecognized native folder')
    data, shapes, field = units.extract(spec,g,target,fast)
    values = signed_comparison(target,Path(design['rejected'][0]['path']),g,data,field)
    print('independent unit comparison',values,flush=True)
    require(values['comparable'] and values['log']['errors'] == values['log']['warnings'] == 0
            and values['log']['ratio'] <= 1.e8, 'native units disagree, no archive or acceptance')
    put(RUN,OBSERVED,values)
    data['unit_comparison_sha256'] = ac.sha(OBSERVED)
    return data,shapes,field


def check_proof(c, spec, record, full=True):
    require(record['conditioning_plan_sha256'] == ac.sha(PLAN) and
            record['comparison_sha256'] == ac.sha(OBSERVED), 'numerical provenance')
    nt.immutable(OBSERVED)
    plan = ac.read(PLAN)
    design = check_plan(plan,c,spec)
    target = Path(record['target'])
    audit = ac.read(target/'audit.json')
    require(str(target) == design['conditioned_folder'] and str(record['cad']) == design['cad'] and
            audit['input_mm_sha256'] == design['original_input_sha256'] and
            audit['unit_comparison_sha256'] == ac.sha(OBSERVED) and
            audit['native_binary_units'] == units.UNITS and
            ac.sha(target/'frame.inp') == design['conditioned_input_sha256'] and
            ac.seal(ac.read(target/'graph.json')) == design['original_graph_sha256'],
            'unbound unit recovery')
    require(plan['utc'] < record['started_utc'] and
            plan['utc'] < utc((target/'frame.inp').stat().st_ctime) and
            all(item['end_utc'] < plan['utc'] for item in design['rejected']), 'late conditioning plan')
    numbers = log_numbers(target)
    comparison = ac.read(OBSERVED)
    require(comparison['log'] == numbers and numbers['warnings'] == numbers['errors'] == 0 and
            numbers['processes'] == 1 and numbers['ratio'] <= 1.e8 and comparison['comparable'],
            'strict native log or conversion mismatch')
    if full:
        # Replay all physical checks directly from WLB-linked and local RST data.
        g, _, _, fresh, fast = prepare_from_plan(design)(spec,False)
        require(fresh == target, 'unit replay target')
        data, _, field = units.extract(spec,g,target,fast)
        observed = signed_comparison(target, Path(design['rejected'][0]['path']), g, data, field)
        from ..m1_physics.run_m1_physics_verify import _numerically_equal
        require(_numerically_equal(comparison,observed) and observed['comparable'], 'unit parity replay')
        data['unit_comparison_sha256'] = ac.sha(OBSERVED)
        require(_numerically_equal(json.loads(ac.encode(data)),audit), 'native binary re-extraction')
        require(ac.archive(target,audit,False) == ac.read(target/'archive.json'), 'archive receipt drift')
    return design['rejected']


def execute(live):
    require(live and nt.MAX_WORKERS == 1, 'only sequential execution allowed')
    with t3_campaign.exclusive():
        digest_p = protocol.frozen()
        trials = t3_campaign.load_a(digest_p)
        lock = nt.load_lock(digest_p,trials)
        missing = [c for c in lock['champions'] if not nt.proof_path(c).exists()]
        require(len(missing) == 1, 'only one unresolved nominee may be recovered')
        c = missing[0]
        trial = next(t for t in trials if t['trial_id'] == c['trial_id'])
        spec,path = nt.native_input(c,trial)
        design = start_plan(c,spec,lock)
        print('locked recovery', c['bridge_id'], c['physics_sha256'], ac.sha(PLAN), flush=True)
        start_file = RUN/'native'/'conditioned_start.json'
        if not start_file.exists():
            require(not Path(design['conditioned_folder']).exists(), 'native job predates start')
            put(RUN,start_file,dict(started_utc=nt.timestamp(),plan_sha256=ac.sha(PLAN),
                                    engineering_release=False))
        start = ac.read(start_file)
        require(start['plan_sha256'] == ac.sha(PLAN) and ac.status()['pending'] == 0,
                'recovery start or WLB availability')
        prepare = prepare_from_plan(design)
        geometry = screen.bind(walk.geometry,RUN=RUN)
        def extract(s,g,target,fast):
            return compare_before_archive(design,s,g,target,fast)
        if not path.with_suffix('.result.json').exists():
            attempt = units.normalized_attempt(prepare,geometry,RUN,extract)
            attempt(spec,path,True)
        result = ac.read(path.with_suffix('.result.json'))
        require(result['target'] == design['conditioned_folder'], 'invalid unit result')
        measured = nt.fusion(Path(result['cad']), True)
        trace = ac.read(path)
        checked = nt.check_native(c,spec,trace,result,measured)
        end = nt.timestamp()
        checked.update(prelock_rechecks=1, started_utc=start['started_utc'], finished_utc=end,
                       promotion_sha256=ac.sha(nt.LOCK), input_sha256=ac.sha(path),
                       result_sha256=ac.sha(path.with_suffix('.result.json')), l3_s=result['L3_s'],
                       fusion_s=measured['elapsed_s'], conditioning_plan_sha256=ac.sha(PLAN),
                       comparison_sha256=ac.sha(OBSERVED), elapsed_s=trace['recheck_s']+
                       (datetime.fromisoformat(end)-datetime.fromisoformat(start['started_utc'])).total_seconds())
        check_proof(c,spec,checked,full=False)
        checked['sha256'] = ac.seal(checked)
        put(RUN,nt.proof_path(c),checked)
        print('combined checks', checked['native_ansys_pass'], checked['failed_checks'], checked['l3'],
              'pending', ac.status()['pending'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', required=True, action='store_true')
    execute(parser.parse_args().live)
