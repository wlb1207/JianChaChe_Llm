"""Recover load-by-load demand from the returned physical fields.

The label of a maximum is unstable when several prescribed load cases are
numerically tied. Always report exact label comparisons as well as magnitudes.
"""
import numpy as np
from . import require
from ..m2_core import mechanics as mech

# Dimensionless liveness and utilization, kN or native Ritz load multiplier.
# Kept substantially tighter than the separate repeat-solve tolerances.
RELATIVE=1.e-10
ABSOLUTE=1.e-12


def extrema(g,basis,field,modal,requested):
    history=mech.states(g)
    names=['%s/%s'%p for p in history]
    require(len(names)==len(set(names))==len(field),'load sequence mismatch')
    out={}
    for kind in ('arm','bay'):
        if kind not in requested:
            continue
        by_name={}
        for i,(delta,case) in enumerate(history):
            baseline=g['info'][case]['baseline']
            if baseline:
                j=history.index((delta,baseline))
                diff=field[i,:,1]-field[j,:,1]
                by_name[names[i]]=float(mech.NORM.limits(diff,g)[kind+'_ratio'])
        out[kind]=by_name
    if 'strength' in requested:
        limit=np.array([b['limit'] for b in g['beams']])
        demand=(modal['nominal'].max(1)/limit[:,None]).max(0)
        out['strength']=dict(zip(names,map(float,demand),strict=True))
    if {'rail','buckling'}&set(requested):
        # Restore the reduced coordinates by taking each unconstrained master once.
        # The original T1 basis contains the reference-to-dependent-node rigid offsets.
        dependents=dict(g['rigid'])
        independent=[i for i in range(len(g['nodes'])) if i+1 not in dependents]
        u=field[:,independent,:].reshape(len(history),-1).T
        dofs=basis['dofs']
        require(np.array_equal(dofs[independent].reshape(-1),np.arange(len(u))), 'master ordering')
        if 'rail' in requested:
            all_cases=list(g['cases'])
            loads=np.stack(list(g['cases'].values()),axis=2)
            applied=np.zeros((len(u),len(all_cases)))
            np.add.at(applied,dofs,basis['R'].transpose(0,2,1)@loads)
            right=applied[:,[all_cases.index(tag) for _,tag in history]]
            reaction=(basis['K']@u-right)[basis['supp']]/1000
            rail=reaction.reshape(-1,2,len(history)).sum(1).min(0)
            out['rail']=dict(zip(names,map(float,rail),strict=True))
        if 'buckling' in requested:
            load=np.zeros(len(history))
            areas=np.asarray([mech.md.section(e['section'])[0] for e in g['beams']])
            for boundary in ('walking','braking'):
                indices=[k for k,(_,tag) in enumerate(history) if g['info'][tag]['boundary']==boundary]
                _,_,hz,phi=basis[boundary]
                axial=np.einsum('ej,ejc->ec',basis['S'][:,0,0,:],u[:,indices][basis['ix']],optimize=True)
                load[indices]=mech.buckling(g,phi,hz,np.maximum(0,areas[:,None]*axial))
            out['buckling']=dict(zip(names,map(float,load),strict=True))
    require(set(out)==set(requested),'unsupported governing channel')
    return out


def compare(g,basis,field,modal,reference,measured,channels=None):
    # Never replace a saved label. Both names, both values, and all ties are exported.
    old,new=reference['governing'],measured['governing']
    require(set(old)==set(new),'governing key mismatch')
    if channels is None:
        channels=[k for k in old if old[k]!=new[k]]
    values=extrema(g,basis,field,modal,channels)
    results=[]
    lookup=dict(arm='live_arm',bay='live_bay',buckling='lambda_cr',rail='rail_kn',strength='peak_util')
    for name in sorted(channels):
        v=values[name]
        a,b=old[name],new[name]
        top=(min if name in ('rail','buckling') else max)(v.values())
        radius=ABSOLUTE+RELATIVE*abs(top)
        require(a in v and b in v,'case key missing')
        tied=sorted(k for k,value in v.items() if abs(value-top)<=radius)
        channel=lookup[name]
        require(abs(measured[channel]-top)<=radius,'recovered physical envelope drift '+name)
        results.append(dict(channel=name,recorded_case=a,repeated_case=b,same_label=a==b,
            recorded_case_value=v[a],repeated_case_value=v[b],optimum=top,
            recorded_regret=abs(v[a]-top),repeated_regret=abs(v[b]-top),
            tie_radius=radius,equivalent=a in tied and b in tied,co_governing=tied,
            case_count=len(v),engineering_release=False))
    return results
