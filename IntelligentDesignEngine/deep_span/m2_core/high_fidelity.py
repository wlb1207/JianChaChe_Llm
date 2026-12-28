"""Compose the A1 isolated CAD, v180 batch and WLB readback, using private function bindings."""
from pathlib import Path
import time
import numpy as np
from . import RUN,DOC
from .mechanics import dsl,system,ac,h,require,states
from ..m1_physics import native,walkway_swept as walk,results,publication
from ..m1_physics.run_m1_physics_verify import replay
from .objectives_v2 import utilization


def deck(g,spec):
    raw=native.deck(g,spec)
    if g['spring']:
        return raw
    # A1 only imposed support settlement on COMBIN14. For a hard seat prescribe
    # the vertical displacement itself, including zero reset in both modal preloads.
    ds=[d for d,k in states(g)]
    seq=iter(ds+[0,0]+ds)
    rows=[]
    for line in raw.decode('ascii').splitlines():
        rows.append(line)
        if line.startswith('TIME,'):
            d=next(seq)
            rows.extend(f'D,{i},UY,{d*(-1)**(j//2)}' for j,i in enumerate(g['supports']))
    require(next(seq,None) is None,'settlement schedule')
    return ('\n'.join(rows)+'\n').encode('ascii')


cad=h.bind(dsl.cad,RUN=RUN)
prepare=h.bind(native.prepare,RUN=RUN,cad=cad,model=system,deck=deck)
geometry=h.bind(walk.geometry,RUN=RUN)


def attempt(spec,path,live):
    trace=ac.read(path)
    start=time.monotonic()
    dest=path.with_suffix('.result.json')
    ac.status()
    print('OCCT + v180',spec.name,flush=True)
    try:
        g,l,c,target,fast=prepare(spec,live)
    except ValueError as err:
        if 'solid failure' not in str(err):
            raise
        folder=RUN/'cad'/(spec.name+'_'+ac.seal(dsl.fabricate(spec)[1])[:12])
        result=dict(engineering_release=False,passed=False,failed='OCCT',occt=ac.read(folder/'occt.json'),
                    components=ac.read(folder/'contacts.json')['sizes'],cad=str(folder))
        if live and not dest.exists():
            ac.put(dest,result)
        require(ac.read(dest)==result,'CAD rejection drift')
        return result
    if live and not (target/'archive.json').exists():
        data,phi,U=results.extract(spec,g,target,fast)
        if not g['spring']:
            for row,(d,key) in zip(data['cases'],states(g)):
                # Total strain energy includes work of moving rigid supports.
                row['sene_nmm']+=500*d*np.dot(row['rail_kn'],(-1.)**np.arange(len(g['rails'])))
        ticket=ac.archive(target,data,True)
    else:
        data,ticket,phi=replay(spec,g,target,fast)
        U=None
        if live and not dest.exists():
            rst=results.reader.read_binary(str(target/'static0.rst'))
            U=np.stack([ac._dof(rst,k,len(g['nodes'])) for k in range(rst.nsets)])
    require(ticket['files'] and ticket['pending']==0 and all(t['readback'] for t in ticket['files']),'WLB')
    geo=geometry(spec,g,l,c,target,U,live)
    w=geo['sweep']
    summary=data['summary']
    broad=data['frf_broadband']
    m=dict(kg=data['mass_kg'],**{k:summary[k] for k in ('rail_kn','seat_kn','wheel_kn','peak_util','lambda_cr','stress_mpa')},
           **{k:summary[k]['ratio'] for k in ('live_arm','live_bay')},
           frf={k:data['frf'][k+'2']['m36'] for k in 'ZY'},
           frf_broadband=broad,
           broadband_frf_z=float(broad['Z2']['m36']['acc']),
           broadband_frf_y=float(broad['Y2']['m36']['acc']))
    for proof,key in ((False,'k_nom'),(True,'k_105')):
        m[key]=min(r['k_ot'] for r in data['cases'] if r['proof']==proof and r['live_kn'] and r['k_ot'])
    m['k_park']=min(r['k_ot'] for r in data['cases'] if r['kind']=='LC5' and r['k_ot'])
    ratios=utilization(spec,dict(m,frf={k:broad[k+'2']['m36'] for k in 'ZY'}),trace.get('cap'))
    ratios['stress']=m['stress_mpa']/250
    floor=.28 if spec.bridge.span>=40000 else .38 if spec.bridge.span>=30000 else .55
    ratios['walking_floor']=floor/data['native']['walking']['hz'][0]
    require(broad['band_hz']==[1.35,3.30] and 2 in broad['damping_pct'],'native broadband contract')
    joints_ok=True
    try:
        publication.joints(spec,ac.read(c/'cut.json')['items'],w['interfaces'])
    except ValueError:
        joints_ok=False
    flags=dict(clean_log=data['error_count']==data['warning_count']==0,
               archive_readback=ticket['pending']==0 and all(t['readback'] for t in ticket['files']),
               rated=data['rated']['rated_load_exercised'],mechanics=max(ratios.values())<=1,
               joints=joints_ok,walk=w['continuous_loaded_walkability_pass'] and w['endpoint_reach_pass']
               and not w['hits'] and w['portal']['remaining_mm']>0,clearance=geo['deformed']['clearance_pass'],
               solid=w['solid_zero_clash_pass'],plate=trace['assessment']['plate']['passed'],
               broadband=bool(m['broadband_frf_z'] <= 6.0 and m['broadband_frf_y'] <= 6.0))
    mode={}
    for k,axis in [('Z',2),('Y',1)]:
        p=m['frf'][k]
        f=p['hz']
        hz=np.array(data['native']['walking']['hz'])
        ids=results.md.platform(g)[int(p['side']=='right')]
        amp=phi[ids,axis].mean(0)
        y=abs(-f*f*amp**2/(hz**2-f*f+.04j*f*hz))
        j=int(y.argmax())
        mode[k]=dict(index=j+1,hz=hz[j],contribution=y[j])
    result=dict(engineering_release=False,passed=all(flags.values()),metrics=m,ratios=ratios,mode=mode,checks=flags,
                target=str(target),cad=str(c),walk=geo['folder'],walk_mm=w['governing']['mm'],
                gap_mm=geo['deformed']['minimum']['mm'],sets=len(data['cases']),files=data['files_sha256'],
                trace=ac.sha(path),archive=ac.sha(target/'archive.json'),pending=ac.status()['pending'])
    if live and not dest.exists():
        ac.put(dest,dict(result,L3_s=time.monotonic()-start))
    saved=ac.read(dest)
    require(saved.pop('L3_s')>0 and ac.seal(saved)==ac.seal(result),'attempt mismatch')
    print(spec.name,flags,m,flush=True)
    return result
