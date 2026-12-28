"""Read-only T1 physical diagnostics. Missing analysis data is a hard error."""
from dataclasses import asdict
import numpy as np
from ..m1_physics import deformed_clearance as dc,dual_boundary as db,graph_dsl as dsl
from ..m1_physics.native import states
from ..elevation_v1.norm_compiler import NORM
from ..m1_governance.identities import require
from .active_mf_agent import four_cell,sensitivity

TOOLS=('diagnose_modal_strain_energy','diagnose_stress_and_buckling_path',
       'diagnose_wheel_and_overturn','diagnose_geometry_and_clash',
       'probe_coupled_interaction','query_norm_dfm_and_uq')


def diagnose_modal_strain_energy(context):
    g=context['data'][3]
    hz,phi=context['modal']['freq'],context['modal']['modes']
    peaks=context['row']['metrics']['frf']
    controlling={v['mode']-1 for v in peaks.values()}
    indices=sorted(set(np.flatnonzero((hz>=1.35)&(hz<=3.30)).tolist())|controlling)
    mse=db.mse_breakdown(g,phi,indices,hz)
    modes=[]
    for mode in mse['modes']:
        i=mode['mode']-1
        modes.append(dict(mode=i+1,hz=hz[i],controlling=i in controlling,
            top_zones=[dict(zone=k,percent=mode['strain_energy_pct'][k]) for k in mode['top_zones']],
            total_strain_energy_nmm=mode['total_strain_energy_nmm'],
            axial_fraction=mode['axial_fraction'],energy_error=mode['conservation_relative_error']))
    spec=context['spec']
    peak=max(z['acc'] for z in peaks.values())
    # A mechanism label for triage, not a proof that no section-only solution exists.
    switch=peak>6. and spec.framing_mode=='uniform' and spec.portal_stays=='none'
    return dict(band_hz=[1.35,3.30],damping_pct=2.,frequencies=hz[:6],peaks=peaks,
                failure_regime='topological_switch_required' if switch else 'parametric',
                trigger='uniform unsupported portal and broadband exceedance' if switch else 'local tuning',
                modes=modes,method='T1 dual_boundary.mse_breakdown, Timoshenko element stiffness',
                engineering_release=False)


def diagnose_stress_and_buckling_path(context):
    metrics=context['row']['metrics']
    return {k:metrics[k] for k in ('governing','hotspot','compression_work','stress_mpa',
            'lambda_cr','live_arm','live_bay','peak_util')}|dict(engineering_release=False)


def diagnose_wheel_and_overturn(context):
    row=context['row']
    return {k:row[k] for k in ('rail_kn','seat_kn','wheel_kn','k_nom','k_105','k_park')}|dict(
        wheel_limit_kn=context['spec'].bridge.wheel_kn,rail_uplift=row['rail_kn']<0,
        loss_of_seat=row['seat_kn']<=0,rail_case=row['metrics']['governing']['rail'],
        utilization={k:row['ratios'][k] for k in ('wheel','rail','seat','overturn','overload','park')},
        engineering_release=False)


def diagnose_geometry_and_clash(context):
    """Read the immutable T1 clash result and recompute exact GJK with all loaded vertices."""
    from ..ansys_compiler import seal
    spec=context['spec']
    _,shop,_,g,sha=context['data']
    field=context['field']
    labels=['unloaded']+[f'{d}/{k}' for d,k in states(g)]
    clearance,_=dc.evaluate(shop['parts'],g,np.concatenate([np.zeros_like(field[:1]),field]),labels)
    gate=context['row']['l2']
    require(gate['physics_sha256']==sha and gate['flags']['loaded_clearance']==clearance['clearance_pass'],
            'geometry certificate disagreement')
    guard=gate['clash_guard']
    return dict(interface=gate['interface'],access=asdict(spec.access),portal=gate['portal'],
                internal_mm3=guard['internal_mm3'],bridge_mm3=guard['bridge_mm3'],
                zero_clash=guard['zero_clash'],clash_guard_sha256=seal(guard),
                clash_count=guard['clash_count'],conflicts=guard['clashes'][:6],
                loaded_clearance=clearance['clearance_pass'],min_soffit_gap_mm=clearance['structure']['mm'],
                governing_case=clearance['structure']['case'],min_truck_gap_mm=clearance['truck']['mm'],
                engineering_release=False)


def probe_coupled_interaction(context,cells):
    """A measured within-trial 2x2 contrast plus the current patient's adjoint."""
    base,a,b,ab=cells
    require(len({r['physics_sha256'] for r in cells})==4 and
            not base['recipe'] and ab['recipe']==a['recipe']+b['recipe'],'factorial design')
    delta=four_cell(base,a,b,ab)
    require(np.isfinite(list(delta.values())).all(),'non-finite interaction')
    active=max(delta,key=lambda k:abs(delta[k]))
    return dict(recipes=[r['recipe'] for r in cells],physics_sha256=[r['physics_sha256'] for r in cells],
                observed=[dict(mass_t=r['mass_t'],frf_z=r['broadband_frf_z'],frf_y=r['broadband_frf_y'],
                               failures=r['failures']) for r in cells],
                sensitivity_a=sensitivity(base,a),sensitivity_b=sensitivity(base,b),
                delta_ab_minus_a_minus_b_plus_base=delta,largest_interaction=active,
                antagonistic_tension={k:v for k,v in delta.items() if v>0},
                adjoint=context['row']['metrics']['adjoint'],engineering_release=False)


def query_norm_dfm_and_uq(context):
    from ..m3_blind.t3_physics import perturbed_solve
    spec=context['spec']
    g=context['data'][3]
    grade=dict(spec.zones)['deck_walkway']
    corner=perturbed_solve(context,dict(rail_settlement_mm=.8,damping_pct=1.5,wind_factor=1.15,live_factor=1.1))
    schedule=dsl.schedule(spec)
    required=[(x,y,method) for x,y,method,*_ in schedule if 'G10' in method]
    require(schedule==spec.joints and any(k=='GB3811-07' for k,_ in NORM.sources),'norm or DFM input')
    plate=context['row']['l2']['plate']
    return dict(norm='GB/T 3811',sources=[k for k,_ in NORM.sources],
                live_arm_and_bay_divisors=NORM.divisors(g['families']),patch_kn=NORM.patch_kn,
                minimum_rail_kn=NORM.rail_kn,deck_grade=grade,deck_plate=plate,
                dissimilar_material_isolation=required,
                uq_corner={k:corner[k] for k in ('point','passed','failures','stress_mpa','live_arm_ratio',
                    'lambda_cr','rail_kn','wheel_kn','broadband_frf_z','broadband_frf_y','states',
                    'load_sha256','response_sha256')},engineering_release=False)


def all_diagnostics(context,cells):
    output={name:globals()[name](context,cells) if name=='probe_coupled_interaction'
            else globals()[name](context) for name in TOOLS}
    require(set(output)==set(TOOLS) and all(output.values()),'incomplete tool turn')
    return output

