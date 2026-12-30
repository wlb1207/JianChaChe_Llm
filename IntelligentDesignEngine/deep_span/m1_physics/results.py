"""Read the native binary sets, keep the design verdict independent of solver acceptance."""
import re
from ansys.mapdl import reader
import numpy as np
from .native import ac,av,states,anchors,seat_midpoints,require,seal,read
from .dual_boundary import mass_mac,md
from .loads_extended import governing_member
from .mother_and_norms import dual_norm,stability,rated_evidence


def _frf_band(g,phi,hz,lo,hi):
    """Unit resultant applied separately to each landing over one band."""
    require(len(hz)==36 and phi.shape[2]==36,'modal truncation')
    grid=np.unique(np.r_[np.linspace(lo,hi,6001),np.clip(hz,lo,hi)])
    w=grid[:,None]
    out={}
    for pct in (1,2,3):
        H=-w*w/(hz**2-w*w+2j*pct*.01*w*hz)
        for axis,name in ((2,'Z'),(1,'Y')):
            P=np.array([phi[ids,axis].mean(0) for ids in md.platform(g)]).T
            a,b=[H[:,:k]@(P[:k]**2) for k in (12,36)]
            def peak(x):
                i,j=np.unravel_index(np.argmax(abs(x)),x.shape)
                return dict(acc=abs(x[i,j]),side=['left','right'][j],hz=grid[i])
            low,high=peak(a),peak(b)
            out[name+str(pct)]=dict(m12=low,m36=high,relative_peak=abs(low['acc']/high['acc']-1),
                                    complex_linf=abs(a-b).max()/high['acc'],
                                    relative_l2=np.linalg.norm(a-b)/np.linalg.norm(b))
    return out


def frf(g,phi,hz):
    """Compatibility FRF over the locked 1.50--3.00 Hz study band."""
    return _frf_band(g,phi,hz,1.5,3.0)


def frf_broadband(g,phi,hz):
    """Diagnostic robustness band required by the T1 dynamic gate."""
    out=_frf_band(g,phi,hz,1.35,3.30)
    narrow=_frf_band(g,phi,hz,1.50,3.00)
    out['band_hz']=[1.35,3.30]
    out['narrowband_hz']=[1.50,3.00]
    out['narrowband']=narrow
    out['damping_pct']=[1,2,3]
    out['broadband_peak_acc']=max(out['Y2']['m36']['acc'],
                                  out['Z2']['m36']['acc'])
    out['narrowband_peak_acc']=max(narrow['Y2']['m36']['acc'],
                                   narrow['Z2']['m36']['acc'])
    out['band_edge_amplification']=out['broadband_peak_acc']/max(
        out['narrowband_peak_acc'],1.e-9)
    out['broadband_pass']=bool(out['broadband_peak_acc']<=6.0)
    out['governing']=max((dict(axis=axis,damping_pct=d,**out[axis+str(d)]['m36'])
                          for axis in 'YZ' for d in (1,2,3)),
                         key=lambda x:x['acc'])
    return out


def walking_stiffness_floor(native, broad, span_mm=None, baseline_f1=None):
    f1=float(np.asarray(native['walking']['hz'])[0])
    braking=native.get('braking')
    fbrake=float(np.asarray(braking['hz'])[0]) if braking is not None else f1
    broad_peak=float(broad.get('broadband_peak_acc',max(
        float(broad['Y2']['m36']['acc']),float(broad['Z2']['m36']['acc']))))
    narrow=broad.get('narrowband')
    narrow_peak=float(broad.get('narrowband_peak_acc',max(
        float(narrow['Y2']['m36']['acc']),float(narrow['Z2']['m36']['acc']))
        if narrow else broad_peak))
    span=float(span_mm if span_mm is not None else native.get('span_mm',40000.))
    span_floor=0.28 if span>=40000. else 0.38 if span>=30000. else 0.55
    if baseline_f1 is None:
        baseline=native.get('baseline_f1_hz')
        baseline_f1=None if baseline is None else float(baseline)
    minimum=max(span_floor,0.90*float(baseline_f1)) if baseline_f1 is not None else span_floor
    cheat=bool((narrow_peak<=6.0 and broad_peak>6.0) or f1<minimum)
    row=dict(f1_walk_hz=f1,f1_brake_hz=fbrake,
             broadband_margin=6.0-broad_peak,broadband_peak_acc=broad_peak,
             narrowband_peak_acc=narrow_peak,
             band_edge_amplification=broad_peak/max(narrow_peak,1.e-9),
             min_span_floor_hz=span_floor,minimum_hz=minimum,
             floor_pass=bool(not cheat),
             frequency_shift_softening_cheat=cheat,
             explicit_floor='f1_walk_hz >= max(span-calibrated floor, 0.90*baseline_f1 when available)')
    if baseline_f1 is not None:
        row['f1_walk_ratio_vs_baseline']=f1/float(baseline_f1)
    return row


def modal_results(g,folder,fast):
    log=(folder/'frame.out').read_text('ascii',errors='replace')
    native={}
    U=[]
    for i,(state,n,stem) in enumerate([('walking',36,'modal'),('braking',12,'modalpre')]):
        rst=reader.read_binary(str(folder/(stem+'.rst')))
        freq=rst.time_values
        require(len(freq)==n and np.all(freq>0) and min(np.diff(freq))>=0,'modal inventory')
        phi=np.stack([ac._dof(rst,k,len(g['nodes'])) for k in range(n)],2)
        indices=np.array(g['supports'][:1] if i==0 else g['supports'])-1
        require(abs(phi[indices,2]).max()<1e-9,'UZ constraint')
        row=dict(hz=freq,fast_relative_hz=(freq[:12]-fast[state]['hz'])/freq[:12])
        for axis in 'YZ':
            blocks=re.split(r'PARTICIPATION FACTOR CALCULATION \*+\s+'+axis+r'\s+DIRECTION',log)
            require(len(blocks)==3,'modal boundary blocks')
            table=[line.split() for line in blocks[i+1].splitlines()[3:3+n]]
            require([int(r[0]) for r in table]==list(range(1,n+1)) and
                    np.allclose([float(r[1]) for r in table],freq,rtol=2e-5),'mass table')
            row[axis]=np.array([float(r[-1]) for r in table])
            require(0<=sum(row[axis])<=1.001,'effective mass')
        native[state]=row
        U.append(phi)
    native['MAC']=mass_mac(g,U[0],g,U[1])
    return native,frf(g,U[0],native['walking']['hz']),U[0]


def extract(spec,g,folder,fast):
    counts=ac.fem.check_log(folder)
    n=len(g['nodes'])
    ne=len(g['beams'])
    rst=reader.read_binary(str(folder/'static0.rst'))
    history=states(g)
    require(np.array_equal(rst.time_values,np.arange(1,len(history)+1)) and
            np.allclose(rst.mesh.nodes[:n],g['nodes'],rtol=0,atol=1e-6),'geometry and history')
    require(np.array_equal(rst.mesh.material_type[rst.mesh.enum.argsort()][:ne],[e['mat'] for e in g['beams']]),'MAT')
    expected_et={1:188,2:21}
    if g.get('spring'):
        expected_et[3]=14
    if g.get("splices"):
        expected_et.update({4:14,5:14})
    require(dict(rst.mesh.ekey)==expected_et,'ET')
    mass=float(np.loadtxt(folder/'mass.txt'))*1000
    require(abs(mass/g['kg']-1)<1e-5,'mass discrepancy')
    fields={pair:ac._dof(rst,k,n) for k,pair in enumerate(history)}
    limits=np.array([e['limit'] for e in g['beams']])
    seats=np.array(g['supports'])-1
    remap=dict(zip(anchors(g),g['supports']))
    middle=seat_midpoints(g)
    seat_rows=[]
    rows=[]
    for k,(d,key) in enumerate(history):
        u=fields[d,key]
        for p in g.get("splices",()):
            require(np.max(abs(u[p["i"]-1,:4]-u[p["j"]-1,:4]))<1.e-7,
                    "native flange DOF coupling")
        meta=g['info'][key]
        rf,ids,dofs=rst.nodal_reaction_forces(k)
        expected={(i,1) for i in g['supports']}|{(i,2) for i in anchors(g)}
        expected.update((i,3) for i in (g['supports'] if meta['boundary']=='braking' else g['supports'][:1]))
        require(set(zip(ids,dofs))==expected,'constraint inventory')
        F=g['cases'][key]
        net=F.copy()
        for i,j,val in zip(ids,dofs,rf):
            net[remap.get(i,i)-1,j-1]+=val
        residual=np.r_[net[:,:3].sum(0),(net[:,3:]+np.cross(g['nodes'],net[:,:3])).sum(0)]
        require(abs(residual[:3]).max()<.1 and abs(residual[3:]).max()<50,str(residual))
        support=(net-F)[seats,1]
        if g['spring']:
            delta=d*np.repeat((-1.)**np.arange(len(g['rails'])),2)
            require(np.allclose(support,g['spring']*(delta-u[seats,1]),atol=.01),'seat equilibrium')
            if middle:
                node_ids,disp=rst.nodal_solution(k)
                lookup=dict(zip(node_ids,disp[:,1]))
                um=np.array([lookup[middle[a]] for a in anchors(g)])
                us=u[seats,1]
                um_err=float(max(abs(um-.5*(delta+us))))
                residual_n=float(np.max(abs(support-2*g['spring']*np.stack((delta-um,um-us)))))
                require(um_err<1.e-7 and residual_n<.01,'seat subdivision error')
                seat_rows.append(dict(case=f'{d}/{key}',max_motion_error_mm=um_err,
                                      max_force_error_n=residual_n))
        ems=np.asarray([row[:40] for row in ac.fem._read_elements(rst,k,'EMS',ne)])
        axial=ems[:,0]
        # BEAM188 SMISC 31-35,36-40. All four corner combinations.
        stress=np.zeros(ne)
        for j in (30,35):
            for a in (1,2):
                for b in (3,4):
                    stress=np.maximum(stress,abs(ems[:,j]+ems[:,j+a]+ems[:,j+b]))
        peak=int(stress.argmax())
        buck=reader.read_binary(str(folder/f'static{k+1}.rst'))
        roots=buck.time_values
        require(len(roots)==2 and 0<roots[0]<=roots[1] and np.isfinite(roots).all(),'positive buckling roots')
        member=governing_member(g,ac._dof(buck,0,n),axial)
        hdr=[i for i,e in enumerate(g['beams']) if e['kind']=='compact header']
        work=(u*F).sum()
        if g['spring']:
            work+=support@delta
        rows.append(dict(**meta,case=f'{d}/{key}',set=k+1,sene_nmm=work/2,residual=residual,
            rail_kn=support.reshape(-1,2).sum(1)/1000,seat_kn=support/1000,wheel_kn=support.max()*1.15/4000,
            stress_mpa=stress[peak],header_mpa=max(stress[hdr]),util=max(stress/limits),
            peak_element=peak+1,peak_member=g['beams'][peak]['part'],peak_kind=g['beams'][peak]['kind'],
            lambda_cr=roots[0],roots=roots,governing_member=member,**dual_norm(g,fields,d,key)))
    native,response,U=modal_results(g,folder,fast)
    broad=frf_broadband(g,U,native['walking']['hz'])
    from .dual_boundary import mse_breakdown
    mse=mse_breakdown(g,U,range(min(12,U.shape[2])),
                      native['walking']['hz'][:min(12,U.shape[2])])
    floor=walking_stiffness_floor(native,broad,spec.bridge.span,
                                  fast['walking']['hz'][0])
    def governing(norm,zone):
        candidates=[(x[norm][zone+'_ratio'],x[norm][zone+'_mm'],x['case']) for x in rows if norm in x]
        ratio,mm,case=max(candidates)
        return dict(ratio=ratio,mm=mm,case=case,max_mm=max(x[1] for x in candidates))
    worst=min(rows,key=lambda r:r['lambda_cr'])
    peak=max(rows,key=lambda r:r['stress_mpa'])
    summary=dict(stress_mpa=peak['stress_mpa'],stress_case=peak['case'],stress_kind=peak['peak_kind'],
        peak_util=max(x['util'] for x in rows),header_mpa=max(x['header_mpa'] for x in rows),
        rail_kn=min(min(x['rail_kn']) for x in rows),seat_kn=min(min(x['seat_kn']) for x in rows),
        wheel_kn=max(x['wheel_kn'] for x in rows),lambda_cr=worst['lambda_cr'],
        buckling_case=worst['case'],buckling_member=worst['governing_member'],
        f1_walk_hz=floor['f1_walk_hz'],f1_brake_hz=floor['f1_brake_hz'],
        broadband_margin=floor['broadband_margin'],
        narrowband_peak_acc=floor['narrowband_peak_acc'],
        broadband_peak_acc=floor['broadband_peak_acc'],
        band_edge_amplification=floor['band_edge_amplification'],
        broadband_pass=broad['broadband_pass'],
        **{k+'_'+z:governing(k,z) for k in ('live','total') for z in ('arm','bay')})
    if spec.bridge.span==16410:
        summary['stability']=stability(rows)
    files={p.name:ac.sha(p) for p in sorted(folder.iterdir()) if p.suffix=='.rst' or
           p.name in ('frame.out','frame.err','frame.inp','mass.txt','launch.json','graph.json')}
    require(files['frame.rst']==files[f'static{len(history)}.rst'],'last buckling set')
    data=dict(job=spec.name,engineering_release=False,cases=rows,files_sha256=files,graph_sha256=seal(g),
        **counts,mass_kg=mass,rated=rated_evidence(spec,rows),summary=summary,
        native=native,frf=response,frf_broadband=broad,mse=mse,
        walking_stiffness_floor=floor)
    if middle:
        data["seat_check"]=dict(segments=2,k_each_n_mm=2*g["spring"],n_seats=len(middle),
                                equivalent_n_mm=g["spring"],cases=seat_rows,
                                passed=True,engineering_release=False)
    return data,U,np.stack(list(fields.values()))


if __name__=='__main__':
    from .native import prepare,fleet
    import sys
    for i in map(int,sys.argv[1:]):
        spec=fleet()[i-1]
        g,l,folder,target,fast=prepare(spec)
        data,_,_=extract(spec,g,target,fast)
        print(data['summary'],flush=True)
        print('WLB',len(ac.archive(target,data,True)['files']),flush=True)
