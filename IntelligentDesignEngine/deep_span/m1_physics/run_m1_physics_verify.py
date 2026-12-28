"""A1 evidence builder. --offline has no solver, uv, credentials or writes."""
import argparse
from pathlib import Path
import hashlib
import subprocess
from dataclasses import asdict
import numpy as np
from ansys.mapdl import reader
from . import DOC,ROOT,RUN
from .native import prepare,states,ac,seal,read,require
from .graph_dsl import fleet,level3_fleet,all_fleet,fabricate,h
from .results import extract,modal_results
from .dual_boundary import mass_mac
from .walkway_swept import geometry
from .mother_and_norms import references,canonical
from .publication import publish_cuts,tables,table,report
from .clash_guard import check as l2_check,f06_proof
from ..elevation_v1.materials_and_joints import deck_plate_gate
from ..elevation_v1.norm_compiler import NORM
from ..step2_intel import bridge_suite_22

EVIDENCE=DOC.parent/'deep_span_m1_physics_evidence.json'
REPORT=DOC.parent/'deep_span_m1_physics_report.md'


def sources():
    here=Path(__file__).resolve().parent
    files=[*here.glob('*.py'),here.parents[1]/'tests'/'test_m1_physics.py']
    files+=[here.parent/(k+'.py') for k in ('ansys_compiler','elevation_v1/headroom_reconfig',
          'elevation_v1/_occt','elevation_v1/materials_and_joints','elevation_v1/norm_compiler',
          'elevation_v1/mechanistic_diagnosis','unified/ansys_verifier','unified/fast_solver',
          'unified/loads_gb3811','mfg/mfg_assembly','mfg/auto_envelope','mfg/walkability_gate')]
    files += [here/'_fusion_occt.py']
    return {p.relative_to(ROOT).as_posix():ac.sha(p) for p in files}|{
        str(bridge_suite_22.__file__):ac.sha(Path(bridge_suite_22.__file__))}


def integrity(data):
    first={k:v for k,v in data.items() if k!='sha256'}
    require(data.get('sha256')==seal(first) and data.get('engineering_release') is False,'evidence seal')
    require(data.get('status')=='PASS','campaign status')
    require(list(sorted(data['jobs']))==sorted(s.name for s in all_fleet()),'job manifest')
    require(len(data['jobs'])==13 and len(data['tracking'])==4,'13 vehicle inventory')
    for key,value in data['tracking'].items():
        m=np.array(value['matrix'])
        ids=np.array(value['assigned_mode'])-1
        require(m.shape==(12,12) and sorted(ids)==list(range(12)) and m.min()>=0 and m.max()<=1+1e-8
                and np.allclose(m[np.arange(12),ids],value['assigned_mac']),'tracking '+key)
    l3_names={s.name for s in level3_fleet()}
    require(set(data['jobs']) >= l3_names,'Level-3 manifest')
    for name,v in data['jobs'].items():
        a=v['result']
        require(a['error_count']==a['warning_count']==v['archive']['pending']==0 and a['rated']['rated_load_exercised'],
                'incomplete acceptance')
        require(len(a['native']['walking']['hz'])==36 and len(a['native']['braking']['hz'])==12 and
                set(a['frf'])=={k+str(d) for k in 'YZ' for d in (1,2,3)},'truncation inventory')
        require(set(a['frf_broadband']) >= {k+str(d) for k in 'YZ' for d in (1,2,3)} and
                a['frf_broadband']['band_hz']==[1.35,3.3] and
                'mse' in a and 'walking_stiffness_floor' in a,
                'broadband inventory')
        # The nine A1 jobs remain historical negative controls.  Their
        # intentionally failing design gates are retained in the evidence.
        # T1-R2 acceptance applies the native geometry and dynamics gates to
        # the four reconstructed Level-3 vehicles only.
        if name in l3_names:
            require(v['checks']['broadband_2pct_study'] and
                    v['checks']['fast_broadband_2pct'] and
                    v['checks']['strength'] and
                    v['checks']['live'] and
                    v['checks']['total'] and
                    v['checks']['buckling'] and
                    v['checks']['rail'] and
                    v['checks']['overturn'] and
                    v['checks']['walking_floor'] and
                    v['checks']['loaded_sweep'] and
                    v['checks']['l2_clash_zero'] and
                    v['checks']['fusion_layer_a_one_solid'],
                    'Level-3 physics and assembly gates')
            require(a['summary']['peak_util']<=0.90 and
                    a['summary']['lambda_cr']>=2.2 and
                    max(a['summary']['live_arm']['ratio'],a['summary']['live_bay']['ratio'])<=1.0 and
                    max(a['summary']['total_arm']['ratio'],a['summary']['total_bay']['ratio'])<=1.0,
                    'Level-3 quantitative gates')
            require(v['occt']['internal_mm3']==v['occt']['bridge_mm3']==0 and
                    v['occt']['components']==1,'L3 OCCT binding')
        fa=v['fusion']['layer_a']
        require(fa['output_solids']==1 and fa['valid'] and fa['internal_mm3']==0 and
                fa['relative_volume_error']<=1e-6,'Layer A fusion')
        geo=v['geometry']
        p=geo['portal']
        w=geo['sweep']
        require(w['endpoint_reach_pass'] and w['solid_zero_clash_pass'] and w['continuous_loaded_walkability_pass']
                and not w['hits'] and min(x['mm'] for x in w['segments'])==w['governing']['mm']>0 and
                w['portal']['remaining_mm']>0 and p['tread_mm']<=2190 and p['standing_mm']>=1825
                and p['width_mm']>=880 and min(p['hook_mm'],p['guide_mm'])>0,'swept clearance')
        require(geo['deformed']['clearance_pass'] and geo['deformed']['cases']==len(a['cases']),'deformed clearance')
        for k in ('structure','truck'):
            t=geo['deformed'][k]
            require(abs(np.linalg.norm(np.subtract(t['p_vehicle_mm'],t['p_bridge_mm']))-t['mm'])<1.e-5,'witness')
        require(a['summary']['lambda_cr']==min(c['lambda_cr'] for c in a['cases'])>0,'buckling history')
    require(data['f06']['before']['clash_count']>0 and
            data['f06']['after']['clash_count']==0 and
            data['f06']['l3']['internal_mm3']==data['f06']['l3']['bridge_mm3']==0,
            'F06 proof')


def _numerically_equal(left,right):
    """Compare JSON/native trees with explicit OpenBLAS-stable tolerances."""
    if isinstance(left,dict) or isinstance(right,dict):
        return (isinstance(left,dict) and isinstance(right,dict) and
                left.keys()==right.keys() and
                all(_numerically_equal(left[k],right[k]) for k in left))
    if isinstance(left,(str,bytes,bool)) or isinstance(right,(str,bytes,bool)):
        return type(left)==type(right) and left==right
    if isinstance(left,(list,tuple,np.ndarray)) and isinstance(right,(list,tuple,np.ndarray)):
        try:
            a=np.asarray(left)
            b=np.asarray(right)
            if a.dtype.kind in 'biufc' and b.dtype.kind in 'biufc':
                return a.shape==b.shape and np.allclose(a,b,rtol=1e-10,atol=1e-12,
                                                         equal_nan=False)
        except (TypeError,ValueError):
            pass
        return (len(left)==len(right) and
                all(_numerically_equal(a,b) for a,b in zip(left,right)))
    if isinstance(left,(int,float,np.number)) and isinstance(right,(int,float,np.number)):
        return bool(np.allclose(float(left),float(right),rtol=1e-10,atol=1e-12,
                                equal_nan=False))
    return left==right


def replay(spec,g,target,fast):
    data=read(target/'audit.json')
    require(data['graph_sha256']==seal(g) and ac.sha(ac.fem.EXE)==data['executable_sha256'],'native binding')
    require(len(data['cases'])==len(states(g)),'missing state')
    paths=data['files_sha256']
    require({p.name for p in target.glob('*.rst')}=={k for k in paths if k.endswith('.rst')},'RST inventory')
    ticket=ac.archive(target,data,False)
    archived={p['file']:p['sha256'] for p in ticket['files']}
    for name,digest in paths.items():
        require((archived[name] if name in archived else ac.sha(target/name))==digest,'result hash '+name)
    # The archive implementation also reopens each E path and hashes it against its WLB record.
    require(len(archived)>0 and all(x['readback'] for x in ticket['files']),'readback')
    history=states(g)
    rst=reader.read_binary(str(target/'static0.rst'))
    require(np.array_equal(rst.time_values,np.arange(1,len(history)+1)),'static sets')
    for k,((d,tag),row) in enumerate(zip(history,data['cases']),1):
        require(row['case']==f'{d}/{tag}' and row['set']==k,'reordered load set')
        buck=reader.read_binary(str(target/f'static{k}.rst'))
        require(np.array_equal(buck.time_values,row['roots']) and row['governing_member']['axial_n']<0,'root')
        require(g['beams'][row['governing_member']['element']-1]['part']==row['governing_member']['part'],'member ID')
    native,response,phi=modal_results(g,target,fast)
    require(_numerically_equal(native,data['native']) and
            _numerically_equal(response,data['frf']),
            'native mode or FRF drift')
    refreshed,_,_=extract(spec,g,target,fast)
    require(_numerically_equal(refreshed['native'],native) and
            _numerically_equal(refreshed['frf'],response),
            'refreshed native or FRF drift')
    return refreshed,ticket,phi


def publish(path,raw,live):
    require(path.parent in (DOC,DOC.parent) and (path.parent==DOC or path in (EVIDENCE,REPORT)),'output scope')
    if live:
        require(not path.is_symlink(),'publication symlink')
        if not path.exists() or path.read_bytes()!=raw:
            temporary=path.with_name(path.name+'.tmp')
            temporary.write_bytes(raw)
            temporary.replace(path)
    require(not path.is_symlink() and ac.sha(path)==hashlib.sha256(raw).hexdigest(),'publication drift '+path.name)


def enrich(data):
    """Challenge the 12-mode window and independently recover K from rail reactions."""
    from scipy.optimize import linear_sum_assignment
    from .graph_dsl import physics_guard
    data['extended_tracking']={}
    data['superseded']={}
    prior=None
    accepted=set()
    for i,spec in enumerate(fleet()):
        job=data['jobs'][spec.name]
        job['guard']=physics_guard(spec)
        t=Path(job['native_folder'])
        accepted.add(t)
        cad=Path(job['cad'])
        solid=read(cad/'occt.json')
        links=read(cad/'contacts.json')
        job['occt']=dict(solids=solid['solids'],internal_mm3=solid['internal_mm3'],
                         bridge_mm3=solid['bridge_mm3'],components=len(links['sizes']),
                         vehicle_parts=sum(links['sizes']),step_sha256=solid['step_sha256'])
        require(job['occt']['components']==1 and solid['internal_mm3']==solid['bridge_mm3']==0,
                'STEP topology')
        if spec.bridge.span==16410:
            cut=read(cad/'cut.json')['items']
            ballast=sum(p['total_mass_kg'] for p in cut if p['kind']=='trim ballast')
            gauge=spec.rails.positions[-1]-spec.rails.positions[0]
            job['ballast_plates_kg']=ballast
            for key in ('nominal','plus5'):
                row=job['result']['summary']['stability'][key]
                restoring,tipping=row['moments_nmm'][0]
                require(tipping>0 and abs(row['k']-restoring/tipping)<1e-8,'mother pivot')
                recovered=1+row['rail_kn'][1]*1000*gauge/tipping
                require(abs(recovered-row['k'])<1e-6,'native reaction K')
                row['k_from_native_reaction']=recovered
                row['k_without_trim_at_same_wind']=(restoring-ballast*9.80665*gauge/2)/tipping
        if i<5:
            graph=read(t/'graph.json')
            graph['nodes']=np.array(graph['nodes'])
            m=reader.read_binary(str(t/'modal.rst'))
            u=np.stack([ac._dof(m,k,len(graph['nodes'])) for k in range(36)],axis=2)
            if prior:
                pair=prior[0]['job']+' -> '+spec.name
                wide=mass_mac(*prior,graph,u,count=36)['matrix'][:12]
                require(np.allclose(wide[:,:12],data['tracking'][pair]['matrix'],atol=1e-10,rtol=0),
                        'mode correspondence drift')
                a,b=linear_sum_assignment(-wide)
                data['extended_tracking'][pair]=dict(matrix=wide,assigned_mode=b+1,
                    assigned_mac=wide[a,b],outside_12=(a[b>=12]+1))
            prior=graph,u
    for t in sorted((RUN/'ansys').iterdir()):
        if not t.is_dir() or t in accepted:
            continue
        require(t.name.startswith(('M1_G1_','M1_G2_')),'unexpected run')
        a=read(t/'audit.json')
        ticket=ac.archive(t,a,False)
        files={r['file']:r['sha256'] for r in ticket['files']}
        hashes={k:v for k,v in a['files_sha256'].items() if k.endswith('.rst')}
        require({f.name for f in t.glob('*.rst')}==set(hashes),'superseded inventory')
        for name,digest in hashes.items():
            require((files[name] if name in files else ac.sha(t/name))==digest,'superseded binary')
        data['superseded'][t.name]=dict(reason='uninsulated edges and underside',archive=ticket,
                                        rst_sha256=hashes,accepted=False)
    data['operating_examples']=[]
    for key in ('C01','X01'):
        q=bridge_suite_22.ALL[key].fields['payload_kn']
        data['operating_examples'].append(dict(case=key,operating_load_kn=q,rated_capacity_kn=max(15,q),
                                               operating_alone_sufficient=q>=15,certified=False))
    return data


def _isolated_fusion(cad_dir, live, required=True):
    worker=Path(__file__).with_name('_fusion_occt.py')
    output=cad_dir/'fusion_t1.json'
    stale=True
    if output.exists():
        try:
            stale=read(output).get('worker')!=ac.sha(worker)
        except Exception:
            stale=True
    # T1-R2 refreshes the four Level-3 assemblies.  The nine A1 fusion
    # records are immutable historical controls and are reused by their
    # sealed evidence folders.
    if live and (stale and required or not output.exists()):
        tmp=cad_dir/'fusion_tmp'
        tmp.mkdir(exist_ok=True)
        cmd=[str(h.show.UV),'run','--offline','--no-project',
             '--python',str(h.show.UV.parents[1]/'python.exe'),
             '--script',str(worker),str(cad_dir)]
        with (cad_dir/'fusion_worker.log').open('ab') as log:
            proc=subprocess.run(cmd,cwd=cad_dir,env=h.show.environment(tmp),
                                stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        require(proc.returncode==0,'fusion worker')
    require(output.is_file(),'missing fusion audit')
    return read(output)


def _static_fields(target, count):
    rst=reader.read_binary(str(target/'static0.rst'))
    return np.stack([ac._dof(rst,k,count) for k in range(rst.nsets)])


def campaign(live):
    if live:
        DOC.mkdir(exist_ok=True)
    require(DOC.resolve()==DOC and RUN.resolve()==RUN,'redirected workspace')
    initial=ac.status()
    if not live:
        expected=read(EVIDENCE)
        integrity(expected)
        require(expected['sources']==sources(),'source drift')
        return dict(status='PASS',jobs=len(expected['jobs']),
                    states=sum(len(v['result']['cases']) for v in expected['jobs'].values()),
                    pending=expected['pending'],sha256=expected['sha256'],
                    engineering_release=False)

    data=dict(schema='T1-R2',status='PASS',engineering_release=False,
              sources=sources(),jobs={},tracking={},manifest={},
              reference_bridges=references(),norm_sources=NORM.sources,
              wlb=initial['wlb'],t1={'vehicles':[]})
    def emit(name,raw):
        publish(DOC/name,raw,live)
        data['manifest'][name]=hashlib.sha256(raw).hexdigest()

    prior=None
    specs=all_fleet()
    for i,spec in enumerate(specs):
        level3=hasattr(spec,'framing_mode')
        native_live=bool(level3)
        g,l,cad_dir,target,fast=prepare(spec,native_live)
        if (target/'archive.json').exists():
            result,ticket,phi=replay(spec,g,target,fast)
            U=None
        else:
            require(level3,'legacy ANSYS cache missing')
            result,phi,U=extract(spec,g,target,fast)
            ticket=ac.archive(target,result,True)
        if U is None:
            U=_static_fields(target,len(g['nodes']))
        geo=geometry(spec,g,l,cad_dir,target,U,True)
        l2=l2_check(read(cad_dir/'parts.json')['parts'])
        occt=read(cad_dir/'occt.json')
        contacts=read(cad_dir/'contacts.json')
        fusion=_isolated_fusion(cad_dir,True,level3)
        folder=Path(geo['folder'])
        artifacts={}
        for directory,files in (
            (folder,('input.json','motion.npz','sweep.json','deformed.json')),
            (cad_dir,('occt.json','index.json','cut.json','parts.json','contacts.json',
                      'fusion_t1.json',spec.name+'.step')),
            (target,('archive.json','metrics.csv','apdl_audit.json','audit.json'))):
            for name in files:
                p=directory/name
                require(p.is_file(),'missing artifact '+str(p))
                artifacts[str(p)]=ac.sha(p)

        if i in range(1,5):
            key=prior[0]['job']+' -> '+spec.name
            data['tracking'][key]=mass_mac(*prior,g,phi)
        prior=(g,phi)

        s=result['summary']
        broad=result['frf_broadband']
        fa=fusion['layer_a']
        checks=dict(
            strength=s['peak_util']<=0.90,
            live=max(s['live_arm']['ratio'],s['live_bay']['ratio'])<=1,
            total=max(s['total_arm']['ratio'],s['total_bay']['ratio'])<=1,
            buckling=s['lambda_cr']>=2.2,
            rail=s['seat_kn']>0 and s['rail_kn']>=6 and s['wheel_kn']<=spec.bridge.wheel_kn,
            overturn=all(c['k_ot'] is None or c['k_ot']>=(1.25 if c['kind']=='LC5' else 1.50)
                         for c in result['cases']),
            broadband_2pct_study=max(broad[k]['m36']['acc']
                                     for k in ('Y1','Y2','Y3','Z1','Z2','Z3'))<=6,
            fast_broadband_2pct=fast.get('screen',{}).get('broadband_pass',False),
            walking_floor=result['walking_stiffness_floor']['floor_pass'],
            l2_clash_zero=l2['clash_count']==0 and l2['internal_mm3']==0.0 and
                           l2['bridge_mm3']==0.0,
            l3_occt_zero=occt['internal_mm3']==occt['bridge_mm3']==0.0 and
                         contacts['sizes']==[len(read(cad_dir/'cut.json')['items'])],
            fusion_layer_a_one_solid=fa['output_solids']==1 and fa['valid'] and
                                     fa['internal_mm3']==0.0 and
                                     fa['relative_volume_error']<=1e-6,
            loaded_sweep=geo['sweep']['continuous_loaded_walkability_pass'] and
                         not geo['sweep']['hits'],
        )
        v=dict(result=result,fast=fast,geometry=geo,archive=ticket,spec=asdict(spec),
               cad=str(cad_dir),native_folder=str(target),artifacts=artifacts,
               checks=checks,l2=l2,occt=dict(solids=occt['solids'],
                   internal_mm3=occt['internal_mm3'],bridge_mm3=occt['bridge_mm3'],
                   components=len(contacts['sizes']),step_sha256=occt['step_sha256']),
               fusion=fusion)
        deck=dict(spec.zones)['deck_walkway']
        v['panel']=deck_plate_gate(deck,16 if spec.registry()[deck].family=='aluminum' else 4,
                                   registry=spec.registry())
        v['contact_pairs']=publish_cuts(spec,cad_dir,geo,emit)
        data['jobs'][spec.name]=v
        if level3:
            data['t1']['vehicles'].append(dict(name=spec.name,mass_kg=result['mass_kg'],
                peak_util=s['peak_util'],stress_mpa=s['stress_mpa'],
                live_max=max(s['live_arm']['mm'],s['live_bay']['mm']),
                total_max=max(s['total_arm']['mm'],s['total_bay']['mm']),
                lambda_cr=s['lambda_cr'],narrowband_peak_acc=result['walking_stiffness_floor']['narrowband_peak_acc'],
                broadband_peak_acc=result['walking_stiffness_floor']['broadband_peak_acc'],
                f1_walk_hz=result['walking_stiffness_floor']['f1_walk_hz'],
                top_mse_zones=result['mse']['modes'][0]['top_zones'],
                l2_clash_count=l2['clash_count'],l3_internal_mm3=occt['internal_mm3'],
                layer_a_solids=fa['output_solids'],layer_b_solids=fusion['layer_b']['output_solids'],
                loaded_sweep_margin=geo['sweep']['governing']['mm'],checks=checks))
        print(spec.name,'verified',flush=True)

    data['f06']=f06_proof()
    data['t1']['f06']=data['f06']
    data['t1']['fusion_audit']={name:v['fusion'] for name,v in data['jobs'].items()
                                if name.startswith('M1_L3_')}
    for name,rows in tables(data).items():
        emit(name+'.csv',table(rows))
    rendered=report(data)
    data['report_sha256']=hashlib.sha256(rendered).hexdigest()
    data['pending']=ac.status()['pending']
    data['sha256']=seal(data)
    try:
        integrity(data)
    except ValueError as failure:
        data.pop('sha256',None)
        data['status']='FAIL'
        data['failure_reason']=str(failure)
        rendered=report(data)
        data['report_sha256']=hashlib.sha256(rendered).hexdigest()
        data['sha256']=seal({k:v for k,v in data.items() if k!='sha256'})
        publish(REPORT,rendered,live)
        publish(EVIDENCE,ac.encode(data),live)
        raise
    publish(REPORT,rendered,live)
    publish(EVIDENCE,ac.encode(data),live)
    return dict(status='PASS',jobs=len(data['jobs']),
                states=sum(len(v['result']['cases']) for v in data['jobs'].values()),
                pending=data['pending'],sha256=data['sha256'],
                engineering_release=False)
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--offline',action='store_true')
    mode.add_argument('--run',action='store_true')
    print(ac.encode(campaign(parser.parse_args().run)).decode())
