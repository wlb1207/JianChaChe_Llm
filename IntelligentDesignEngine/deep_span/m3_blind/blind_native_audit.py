"""Predeclared stratified promotion and isolated native verification with no substitution."""
from dataclasses import asdict,replace
from pathlib import Path
from datetime import datetime, timezone
import sys
import subprocess
import numpy as np

from . import RUN, ac, require, save
from .protocol import STRATA, brief, a, b, frozen, N
from .blind_bench_12 import jobs,path
from .screen import bind,prepare as quick
from .statistics import wilson
from ..m2_core import high_fidelity as hf,evidence as ev

LOCK=RUN/'promotions.json'


def nominate(trials):
    winners={}
    for name,ids in STRATA.items():
        candidates=[]
        for fid in ids:
            pool=[(t,r) for t in trials if t['family']==fid for r in t['rows'] if r['verified']]
            for j in a.frontier([r['objectives'] for t,r in pool]):
                t,r=pool[j]
                require(r['feasible'] and r['l2']['verdict']=='PASS','L2 eligibility')
                candidates.append(dict(stratum=name,family=fid,arm=t['arm'],seed=t['seed'],index=r['index'],
                    physics_sha256=r['physics_sha256'],recipe=r['recipe'],objectives=r['objectives'],
                    priority=b.priority(r)))
        winners[name]=min(candidates,key=lambda v:tuple(v[k] for k in
                                ('priority','family','arm','seed','index')),default=None)
    return winners


def promote(live):
    digest=frozen()
    trials=[]
    bindings={}
    for job in jobs():
        p=path(*job)
        t=ac.read(p)
        require((t['arm'],t['family'],t['seed'])==job and t['protocol_sha256']==digest and
                len(t['rows'])==len({r['physics_sha256'] for r in t['rows']})==N,'trial binding')
        trials.append(t)
        bindings[p.name]=ac.sha(p)
    record=dict(protocol_sha256=digest,winners=nominate(trials),trials=bindings)
    if live and not LOCK.exists():
        require(not (RUN/'ansys').exists() and not (RUN/'cad').exists(),'promotion after L3')
        save(LOCK,dict(record,utc=datetime.now(timezone.utc).isoformat()))
        LOCK.chmod(0o444)
    saved=ac.read(LOCK)
    stamp=datetime.fromisoformat(saved.pop('utc'))
    require(ac.seal(record)==ac.seal(saved) and all(stamp>=datetime.fromisoformat(t['utc']) for t in trials),
            'changed promotion')
    require(all(saved['winners'].values()),'unsolved stratum, no substitute')
    out=[]
    for label,v in saved['winners'].items():
        fid=v['family']
        t=ac.read(path(v['arm'],fid,v['seed']))
        s,cap=brief(fid)
        row=t['rows'][v['index']]
        spec=replace(a.apply(s,row['recipe']),name='C1_'+fid)
        p=RUN/'native'/(spec.name+'.json')
        trace=dict(t,index=v['index'],spec=asdict(spec),assessment=row['l2'],nomination=v,
                   promotion_sha256=ac.sha(LOCK))
        if live:
            save(p,trace)
        require(ac.sha(p)==ac.seal(trace) and quick(spec)[-1]==row['physics_sha256'],'changed physical design')
        out.append((spec,p))
    return sorted(out,key=lambda q:q[0].bridge.span)


cad=bind(hf.dsl.cad,RUN=RUN)


def audited_cad(spec,live):
    # Preserve a rejected assembly and still solve the identical cut list. Never repair it.
    try:
        return cad(spec,live)
    except ValueError as exc:
        if str(exc)!='solid failure':
            raise
        layout,shop=hf.dsl.fabricate(spec)
        folder=RUN/'cad'/(spec.name+'_'+ac.seal(shop)[:12])
        return folder,layout,ac.read(folder/'cut.json')['items']


prepare=bind(hf.native.prepare,RUN=RUN,cad=audited_cad,model=hf.system,deck=hf.deck)
geometry=bind(hf.walk.geometry,RUN=RUN)
attempt=bind(hf.attempt,RUN=RUN,prepare=prepare,geometry=geometry)


def confirm(pair,live):
    s,p=pair
    saved=attempt(s,p,live)
    require(saved['target'] and Path(saved['target']).parent==RUN/'ansys','missing native result')
    return saved


def fusion(cad_dir,live):
    worker=Path(__file__).with_name('_fusion_occt.py')
    path=cad_dir/'fusion.json'
    if live and not path.exists():
        api=hf.dsl.h.show
        cmd=[str(api.UV),'run','--offline','--no-project','--python',str(api.UV.parents[1]/'python.exe'),
             '--script',str(worker),str(cad_dir)]
        with (cad_dir/'fusion.log').open('ab') as log:
            job=subprocess.run(cmd,cwd=cad_dir,env=api.environment(cad_dir/'tmp'),
                       stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        require(job.returncode==0,'isolated OCCT topology diagnostic')
    result=ac.read(path)
    require(result['source']==ac.sha(next(cad_dir.glob('*.step'))) and result['worker']==ac.sha(worker)
            and result['input_solids']==len(ac.read(cad_dir/'cut.json')['items']),'fusion identity')
    if not result['error']:
        residual=abs(result['volume_out']/result['volume_in']-1)
        require(result['relative_error']==residual and result['one_solid']==(
                result['valid'] and result['output_solids']==1 and residual<=1e-6),'union check')
    return result


def verify_one(pair,emit):
    spec,p=pair
    trace=ac.read(p)
    saved=confirm(pair,False)
    row=trace['rows'][trace['index']]
    target,cad_dir,walk=[Path(saved[k]) for k in ('target','cad','walk')]
    require(all(x.resolve().is_relative_to(RUN) for x in (target,cad_dir,walk)),'job roots')
    data=ac.read(target/'audit.json')
    launch=ac.read(target/'launch.json')
    require(launch['exit_code']==0 and Path(launch['command'][0])==ac.fem.EXE and
            ac.fem.EXE.name=='ANSYS180.exe' and launch['exe_sha256']==ac.sha(ac.fem.EXE)
            and launch['input_sha256']==ac.sha(target/'frame.inp'),'v180 launch')
    require(data['warning_count']==data['error_count']==0 and data['files_sha256']==saved['files'],
            'unaccepted native batch')
    ticket=ac.read(target/'archive.json')
    require(ticket['pending']==0 and ticket['files'] and all(v['readback'] for v in ticket['files']),'WLB')
    for state,n in [('walking',36),('braking',12)]:
        require(len(data['native'][state]['hz'])==n,'modal inventory')
    cases=data['cases']
    require(len(cases)==saved['sets'] and len(cases) in (132,216) and
            all(0<c['roots'][0]<=c['roots'][1] and c['roots'][0]==c['lambda_cr'] for c in cases),'buckling')
    for delta in ('0','0.4','-0.4'):
        batch=[c for c in cases if c['case'].split('/')[0]==delta]
        require(len(batch)*3==len(cases),'settlement')
        for proof in (False,True):
            working=[c for c in batch if c['proof']==proof and c['live_kn']==spec.rated_capacity_kn*(1.05 if proof else 1)]
            directions={(int(np.sign(c['wind_n'])),int(np.sign(c['slope_rad']))) for c in working if c['wind_n']}
            require(directions=={(i,j) for i in (-1,1) for j in ((-1,1) if spec.bridge.slope else (0,))}
                    and any(c['brake_g'] for c in working) and any(c['drive_g'] for c in working),'load product')
    solid=ac.read(cad_dir/'occt.json')
    contacts=ac.read(cad_dir/'contacts.json')
    items=ac.read(cad_dir/'cut.json')['items']
    geo=ac.read(walk/'sweep.json')
    deformed=ac.read(walk/'deformed.json')
    require(deformed['cases']==len(cases) and geo['governing']['mm']==min(v['mm'] for v in geo['segments'])
            and len(geo['segments'])==len(ac.read(walk/'input.json')['route']),'sweep')
    grades={v['id']:v['material'] for v in items}
    pairs={tuple(sorted((x,y))):(x,y,u,v) for x,y,u,v in geo['interfaces']}
    for x,y in contacts['edges']:
        pairs.setdefault(tuple(sorted((x,y))),(x,y,grades[x],grades[y]))
    connected=contacts['sizes']==[len(items)]
    flags=dict(saved['checks'],connected=connected,
               zero_clash=solid['internal_mm3']==solid['bridge_mm3']==0,
               portal=geo['portal']['remaining_mm']>0)
    try:
        hf.publication.publish_cuts(spec,cad_dir,dict(sweep=dict(interfaces=list(pairs.values()))),emit)
    except ValueError:
        if flags['joints']:
            raise
        # Report dissimilar contacts even when no fabrication schedule can be certified.
        emit(spec.name+'.step',(cad_dir/(spec.name+'.step')).read_bytes())
        emit(spec.name+'.json',ac.encode(dict(stock=asdict(spec),cut=items,engineering_release=False,joints=False)))
        emit(spec.name+'_bom.csv',hf.publication.table([{k:v[k] for k in ('id','material','kind','total_mass_kg')} for v in items]))
        emit(spec.name+'_joints.csv',hf.publication.table([dict(first=x,second=y,grade1=u,grade2=v,verified=False)
                                                          for x,y,u,v in pairs.values()]))
    band=ev.band_check(target,data)
    return dict(**trace['nomination'],name=spec.name,L1=row['feasible'],L2=trace['assessment']['verdict'],
            L3=all(flags.values()),checks=flags,band=band,metrics=saved['metrics'],ratios=saved['ratios'],
            expanded_exceed=max(band[k]['expanded']['acc'] for k in 'ZY')>6,
            static_sets=len(cases),buckling_roots=2*len(cases),walking=36,braking=12,
            errors=data['error_count'],warnings=data['warning_count'],archived=len(ticket['files']),pending=0,
            components=len(contacts['sizes']),vehicle_solids=len(items),fusion=fusion(cad_dir,False),internal_mm3=solid['internal_mm3'],
            contacts_sha256=ac.sha(cad_dir/'contacts.json'),internal_pairs=solid['internal'],
            bridge_pairs=solid['external'],sweep_hits=geo['hits'],sweep_witness=geo['governing'],
            bridge_mm3=solid['bridge_mm3'],walk_mm=geo['governing']['mm'],hits=len(geo['hits']),
            portal_mm=geo['portal']['remaining_mm'],segments=len(geo['segments']),
            truck_mm=deformed['truck']['mm'],structure_mm=deformed['structure']['mm'],
            g10=sum('G10' in p[2:] for p in geo['interfaces']),target=str(target),
            rst_sha256={k:v for k,v in data['files_sha256'].items() if k.endswith('.rst')},
            l3_seconds=ac.read(p.with_suffix('.result.json'))['L3_s'])


def audit(emit):
    out=[verify_one(pair,emit) for pair in promote(False)]
    require({q['target'] for q in out}=={str(p) for p in (RUN/'ansys').iterdir() if p.is_dir()},
            'unreported native job')
    return out,wilson(sum(not q['L3'] for q in out),len(out))


def run():
    raise RuntimeError("Historical C1 audit is read-only. Use native_t3 for the locked R1 cohort.")
