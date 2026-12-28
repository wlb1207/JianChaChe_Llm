"""C2-T3-R1 physical gates shared by search, the M2 ablation and UQ."""
from dataclasses import asdict
from functools import lru_cache
import itertools
import numpy as np
from scipy.stats import qmc
from . import protocol, screen, require, ac
from ..m2_core import mechanics as m, active_mf_agent as agent
from ..m2_core.envelope_and_schemes import graph_sha256, topology_family, InspectionEnvelope
from ..m2_core.objectives_v2 import utilization
from ..m1_physics import reconstruct, clash_guard as cg, deformed_clearance as dc
from ..m1_physics.walkway_swept import portal
from ..elevation_v1.materials_and_joints import deck_plate_gate


@lru_cache(None)
def envelope(fid):
    return InspectionEnvelope.from_fields(fid, {**protocol.case(fid).fields, **protocol.FAMILIES[fid]},
        section=protocol.case(fid).envelope if protocol.FAMILIES[fid]["kind"]!="box" else None)


def geometry(spec, data):
    _, shop, _, _, sha = data
    parts = shop['parts']
    p = portal(parts)
    base = protocol.brief(spec.name)[0] if spec.name in protocol.IDS else spec
    lock = reconstruct.interface_audit(base, spec)
    lock['access_unchanged'] = base.access == spec.access
    locked = all((lock['interface_lock'], lock['passed'], not lock['changed'],
                  not lock['reason'], lock['access_unchanged']))
    access = p['standing_mm'] >= 1825 and p['width_mm'] >= 880 and min(p['hook_mm'], p['guide_mm']) > 0
    plate = deck_plate_gate(dict(spec.zones)['deck_walkway'], shop['thickness'], registry=spec.registry())
    guard = cg.clash_guard(parts)
    flags = dict(interface_lock=locked, portal=bool(access), deck_plate=bool(plate['passed']),
                 clash_guard=guard['zero_clash'] and guard['internal_mm3'] == guard['bridge_mm3'] == 0)
    return dict(physics_sha256=sha, interface=lock, plate=plate, portal=p, clash_guard=guard,
                flags=flags, engineering_release=False)


def assessment(spec, data, cap, metrics, g, field, fixed, exact_gap=False):
    """Zero displacement is included independently of all signed settlement cases."""
    require(fixed['physics_sha256']==data[-1], 'foreign geometry')
    labels=['unloaded'] + [f'{d}/{k}' for d,k in m.states(g)]
    disp=np.concatenate((np.zeros_like(field[:1]),field))
    check=dc.evaluate if exact_gap else screen.clearance
    clearance,_=check(data[1]['parts'],g,disp,labels)
    ratios=utilization(spec,metrics,cap)
    span=spec.bridge.span
    floor=.28 if span>=40000 else .38 if span>=30000 else .55
    ratios.update(stress=metrics['stress_mpa']/250.,walking_floor=floor/metrics['hz'][0])
    flags=dict(fixed['flags'],loaded_clearance=bool(clearance['clearance_pass']))
    verified=bool(all(flags.values()) and max(ratios.values())<=1.)
    fail=[k for k,v in flags.items() if not v]+sorted(
        (k for k,v in ratios.items() if v>1.),key=ratios.get,reverse=True)
    l2=dict(fixed, clearance=clearance, flags=flags,verdict='PASS' if all(flags.values()) else 'FAIL')
    return verified,ratios,fail,l2


def scalars(metrics):
    frf=metrics['frf']
    return dict(mass_t=metrics['kg']/1000., stress_mpa=metrics['stress_mpa'],
                live_arm_ratio=metrics['live_arm'], live_bay_ratio=metrics['live_bay'],
                broadband_frf_z=frf['Z']['acc'], broadband_frf_y=frf['Y']['acc'],
                f1_walk_hz=metrics['hz'][0], f2_hz=metrics['hz'][1], lambda_cr=metrics['lambda_cr'],
                wheel_kn=metrics['wheel_kn'], rail_kn=metrics['rail_kn'], seat_kn=metrics['seat_kn'],
                k_nom=metrics['k_nom'], k_105=metrics['k_105'], k_park=metrics['k_park'])


def evaluate(spec,data,cap,*,basis=None,adjoint=True,exact_gap=False):
    """One exact Timoshenko L1 evaluation and the full independent geometric L2 gate."""
    _,_,_,g,sha=data
    basis=m.factor(spec,g) if basis is None else basis
    metrics,field,modal=m.analyze(spec,g,adjoint,basis,band_response=screen.widened)
    metrics['wide']=metrics['frf']
    metrics['strict_broadband']=screen.strict_broadband_gate(metrics['wide'])
    sc=scalars(metrics)
    require(np.isfinite(list(sc.values())).all() and np.isfinite(field).all(),'non-finite solve')
    fixed=geometry(spec,data)
    ok,ratios,fail,l2=assessment(spec,data,cap,metrics,g,field,fixed,exact_gap)
    require(not ok or metrics['strict_broadband']['passed'],'broadband constraint')
    obj=[sc['mass_t'],sc['stress_mpa'],max(sc['broadband_frf_z'],sc['broadband_frf_y'])]
    violation={k:max(0.,v-1) for k,v in ratios.items()}
    violation.update({k:float(not v) for k,v in l2['flags'].items()})
    row=dict(**sc,bridge_id=spec.name,physics_sha256=sha,structural_graph_sha256=graph_sha256(spec),
             topology_family=topology_family(spec),framing_mode=spec.framing_mode,
             web_topology=spec.web_topology,portal_stays=spec.portal_stays,
             interface_lock=spec.interface_lock,solver_converged=True,verified=ok,feasible=ok,
             metrics=metrics,ratios=ratios,r=violation,objectives=obj,failures=fail,
             active=fail[0] if fail else max(ratios,key=ratios.get),l2=l2,
             engineering_release=False)
    context=dict(spec=spec,data=data,basis=basis,field=field,modal=modal,cap=cap,fixed=fixed,row=row)
    return row,context


def perturbations():
    keys=['rail_settlement_mm','damping_pct','wind_factor','live_factor']
    lo=[0.,1.5,1.,1.]
    hi=[.8,2.5,1.15,1.10]
    lhs=qmc.scale(qmc.LatinHypercube(4,seed=20261227).random(24),lo,hi)
    return [dict(zip(keys,map(float,values))) for values in
            [*itertools.product(*zip(lo,hi)),*lhs]]


def perturbed_solve(context,point):
    """Same graph, signed loads reassembled, two actual LU solves and two Ritz pencils."""
    spec,data,basis=context['spec'],context['data'],context['basis']
    s,g=m.perturbed(spec,data,point['wind_factor'],point['live_factor'],point['rail_settlement_mm'])
    metrics,U,_=m.analyze(s,g,basis=basis,damping_pct=point['damping_pct'],band_response=screen.widened)
    sc=scalars(metrics)
    require(np.isfinite(list(sc.values())).all() and np.isfinite(U).all(),'UQ convergence')
    ok,ratios,fail,l2=assessment(s,data,context['cap'],metrics,g,U,context['fixed'])
    return dict(physics_sha256=data[-1],point=point,states=metrics['states'],**sc,
                governing=metrics['governing'],ratios=ratios,flags=l2['flags'],failures=fail,
                load_sha256=ac.seal([g['info'],g['settlement']]),response_sha256=ac.seal(metrics),
                passed=ok,engineering_release=False)


def ensemble(context):
    samples=[perturbed_solve(context,p) for p in perturbations()]
    count=sum(int(r['passed']) for r in samples)
    return dict(physics_sha256=context['data'][-1],mass_t=context['row']['mass_t'],M=len(samples),
                passed=count,p_feasible=count/len(samples),samples=samples,
                ensemble_sha256=ac.seal(samples),engineering_release=False)
