"""Predeclared stratified L3 selection from Ledger A only. No reference to B or native results."""
from . import protocol,require,ac
from ..m2_core.diagnostic_tools import TOOLS
from ..m2_core.active_mf_agent import apply_t3


def switched(trial,row):
    if trial['arm']!='A4' or row['source']!='LLM' or not row['hypothesis']:
        return False
    b=trial['rows'][0]
    if max(b['broadband_frf_z'],b['broadband_frf_y'])<=6 or b['verified']:
        return False
    diag=trial['turns'][0]['diagnostics']
    if set(diag)!=set(TOOLS) or diag[TOOLS[0]]['failure_regime']!='topological_switch_required':
        return False
    # An operator label by itself does not show a switch. Compare actual graph fields,
    # ignoring inactive depth / stay section aliases.
    base=protocol.brief(trial['bridge_id'])[0]
    s=apply_t3(base,row['recipe'])
    changed=(s.framing_mode!='uniform' and s.root_depth_delta_mm>0 or s.portal_stays!='none'
             or bool(s.web_topology) or bool(s.sway_zones) or bool(s.bottom_zones)
             or s.bottom!=base.bottom or s.sway_bays!=base.sway_bays)
    return bool(changed and row['physics_sha256']!=b['physics_sha256'] and
                row['pigp'].get('event_id') in {ev['event_id'] for ev in trial['evolution_events']})


def risk(row):
    # All ratios are normalized against preregistered constraints. Prioritize distance
    # from the least certain modal and reduced-buckling thresholds at native promotion.
    r=row['ratios']
    dynamics=max(r['FRF_Z'],r['FRF_Y'])
    return (max(dynamics,r['buckling'],r['strength'],r['rail'],r['wheel'],r['arm'],r['bay']),
            max(r.values()),sum(r.values()),row['mass_t'])


def nominate(trials):
    require(len(trials)==96 and len({(t['bridge_id'],t['seed'],t['arm']) for t in trials})==96 and
            all(t['ledger']=='A' for t in trials),'complete independent discovery cohort')
    selected=[]
    for name,fids in protocol.STRATA.items():
        pool=[]
        for t in trials:
            if t['bridge_id'] not in fids:
                continue
            for r in t['rows']:
                if not r['verified']:
                    continue
                require(all(r['l2']['flags'].values()) and r['l2']['verdict']=='PASS' and
                        r['solver_converged'] and r['interface_lock'] and max(r['ratios'].values())<=1.,
                        'promotion gate')
                flag=switched(t,r)
                pool.append((not flag,*risk(r),t['trial_id'],r['index'],t,r))
        require(pool,'no verified Ledger A champion in '+name)
        record=min(pool,key=lambda item:item[:-2])
        t,r=record[-2:]
        selected.append(dict(stratum=name,trial_id=t['trial_id'],bridge_id=t['bridge_id'],
                     arm=t['arm'],seed=t['seed'],index=r['index'],recipe=r['recipe'],
                     physics_sha256=r['physics_sha256'],structural_graph_sha256=r['structural_graph_sha256'],
                     objectives=r['objectives'],risk=risk(r),flagship_eligible=not record[0],
                     trace_digest=t['sha256'],engineering_release=False))
    require(any(c['flagship_eligible'] for c in selected),'no verified direct Chief topological switch')
    return selected

