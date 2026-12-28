"""Native ANSYS 18.0. Each load set has a corresponding prestress and buckling extraction."""
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from .. import ansys_compiler as ac
from ..unified import ansys_verifier as av
from .graph_dsl import RUN,h,cad,fabricate,fleet,seal,asdict,require,read,stock_record
from .dual_boundary import model,modes,fast_broadband_screen


def anchors(g):
    n=len(g['nodes'])+len(g['beams'])+1
    return list(range(n,n+len(g['supports']))) if g['spring'] else g['supports']


def states(g):
    d=g['settlement']
    return [(delta,key) for delta in ([0,d,-d] if d else [0]) for key in g['cases']]


def deck(g,spec):
    reg=spec.registry()
    rows=['/BATCH','/TITLE,A1 research engineering_release false','! '+seal(g),'/PREP7','/NOPR',
          'ET,1,BEAM188','KEYOPT,1,3,2','ET,2,MASS21','KEYOPT,2,3,2','TYPE,1']
    for mid,grade in enumerate(g['grades'],1):
        m=reg[grade]
        rows.extend([f'MP,EX,{mid},{m.E_mpa}',f'MP,PRXY,{mid},{m.nu}',f'MP,DENS,{mid},{m.rho_t_mm3:.13E}'])
    def node(i,x):
        rows.append(f'N,{i},'+','.join(f'{v:.9f}' for v in x))
    for i,p in enumerate(g['nodes'],1):
        node(i,p)
    sections={}
    for i,e in enumerate(g['beams'],1):
        key=tuple(e['section'])
        if key not in sections:
            sid=sections[key]=len(sections)+1
            rows.extend([f'SECTYPE,{sid},BEAM,{key[0]}','SECDATA,'+','.join(map(str,key[1:]))])
        n=len(g['nodes'])+i
        node(n,g['nodes'][e['i']-1]+1000*np.array(e['z']))
        rows.extend([f"MAT,{e['mat']}",f'SECNUM,{sections[key]}',f"EN,{i},{e['i']},{e['j']},{n}"])
    rows.append('TYPE,2')
    for i,mass in enumerate(g['masses'],1):
        if mass>0:
            rows.extend([f'R,{i},{mass/1000:.14E}',f'REAL,{i}',f'E,{i}'])
    rows.extend(f'CERIG,{a},{b},ALL' for b,a in g['rigid'])
    if g['spring']:
        rows.extend(['ET,3,COMBIN14','KEYOPT,3,2,2','TYPE,3',
                     f"R,9000,{g['spring']}",'REAL,9000'])
        pairs=list(zip(g['supports'],anchors(g)))
        anchor_coords={j:g['nodes'][i-1] for i,j in pairs}
        extra={}
        for _,j in pairs:
            node(j,anchor_coords[j])
    else:
        extra={}
    for support_index,(i,j) in enumerate(zip(g['supports'],anchors(g))):
        if i!=j:
            node(j,g['nodes'][i-1])
            chain=[i,*extra.get(j,()),j]
            for a,b in zip(chain,chain[1:]):
                rows.extend(['TYPE,3','REAL,9000',f'E,{a},{b}'])
        rows.extend([f'D,{i},UX,0',f'D,{j},UY,0'])
    rows.extend(['ALLSEL,ALL','/GOPR','FINISH'])
    def load(k,d,key,boundary=None):
        F=g['cases'][key]
        state=boundary or g['info'][key]['boundary']
        lines=['/NOPR','FDELE,ALL,ALL','DDELE,ALL,UZ',f'TIME,{k}']
        lines.extend(f'D,{i},UZ,0' for i in
                     (g['supports'][:1] if state=='walking' else g['supports']))
        if g['spring']:
            lines.extend(f'D,{i},UY,{d*(-1)**(j//2)}' for j,i in enumerate(anchors(g)))
        lines.extend(f"F,{i+1},{('FX','FY','FZ','MX','MY','MZ')[j]},{F[i,j]:.14E}"
                     for i,j in zip(*np.where(abs(F)>1.e-9)))
        return lines+['/GOPR','SOLVE']
    rows+=ac._static('OFF')
    for k,(d,key) in enumerate(states(g),1):
        rows+=load(k,d,key)
    rows+=['FINISH','/COPY,frame,rst,,static0,rst','/POST1','FILE,static0,rst','SET,FIRST',
           '*GET,totkg,ELEM,0,MTOT,X','*CFOPEN,mass,txt','*VWRITE,totkg','(E25.16)','*CFCLOS','FINISH']
    for state,count,stem in [('walking',36,'modal'),('braking',12,'modalpre')]:
        rows+=ac._static('ON')+load(1,0,'RATED',state)
        rows+=['FINISH','/SOLU','ANTYPE,MODAL,NEW','PSTRES,ON','LUMPM,OFF',f'MODOPT,LANB,{count}',
               f'MXPAND,{count},,,YES','SOLVE','FINISH',f'/COPY,frame,rst,,{stem},rst']
    for k,(d,key) in enumerate(states(g),1):
        rows+=ac._static('ON')+load(1,d,key)
        rows+=['FINISH','/SOLU','ANTYPE,BUCKLE,NEW','BUCOPT,LANB,2,0,1E5,RANGE','MXPAND,2,,,NO',
               'SOLVE','FINISH',f'/COPY,frame,rst,,static{k},rst']
    return ('\n'.join(rows+['/EXIT,NOSAVE',''])).encode('ascii')


def _cached_legacy(spec):
    """Return the sealed A1 native cache without regenerating its deck."""
    if hasattr(spec,'framing_mode'):
        return None
    for folder in sorted((RUN/'ansys').glob(spec.name+'_*')):
        graph=folder/'graph.json'
        inp=folder/'frame.inp'
        if not (graph.exists() and inp.exists() and (folder/'launch.json').exists()):
            continue
        metadata=read(graph)
        if metadata.get('spec',{}).get('name') != spec.name:
            continue
        g=dict(metadata)
        g['nodes']=np.asarray(g['nodes'],dtype=float)
        g['masses']=np.asarray(g['masses'],dtype=float)
        g['beams']=[dict(e,z=np.asarray(e['z'],dtype=float)) for e in g['beams']]
        g['cases']={k:np.asarray(v,dtype=float) for k,v in g['cases'].items()}
        audit=folder/'audit.json'
        if audit.exists():
            recorded=[row['case'].split('/',1)[1] for row in read(audit)['cases']]
            base=list(g['cases'])
            count=len(base)
            if len(recorded)>=count and set(recorded[:count])==set(base):
                g['cases']={key:g['cases'][key] for key in recorded[:count]}
        return folder,g,metadata,inp.read_bytes()
    return None


def prepare(spec,live=False):
    cached=_cached_legacy(spec)
    if cached is None:
        # T1-R2 requires the reduced Timoshenko screen to run before any
        # native solver or OCCT export.  This preflight graph uses the same
        # immutable fabricated member rows that the later CAD path consumes.
        pre_l,pre_m=fabricate(spec)
        pre_g=model(spec,pre_l,pre_m['parts'])
        fast=modes(pre_g,spec)
        fast['screen']=fast_broadband_screen(pre_g,fast)
        for state in ('walking','braking'):
            fast[state].pop('_phi',None)
        folder,l,items=cad(spec,live,preflight=False)
        g=model(spec,l,items)
        g.update(spec=stock_record(spec),cut=ac.sha(folder/'cut.json'),step=read(folder/'occt.json')['step_sha256'])
        metadata=g
        raw=deck(g,spec)
    else:
        folder,l,items=cad(spec,live)
        target,g,metadata,raw=cached
        g.update(spec=stock_record(spec),cut=ac.sha(folder/'cut.json'),step=read(folder/'occt.json')['step_sha256'])
        fast=modes(g,spec)
        fast['screen']=fast_broadband_screen(g,fast)
        for state in ('walking','braking'):
            fast[state].pop('_phi',None)
    root=RUN/'ansys'
    if cached is None:
        target=root/(spec.name+'_'+ac.hashlib.sha256(raw).hexdigest()[:12])
    prior=SimpleNamespace(**dict(vars(ac.prior),isolated_env=lambda p:dict(ac.prior.isolated_env(p),ANSYS_LOCK='ON')))
    api=SimpleNamespace(**dict(vars(ac),prior=prior))
    runner=h.bind(av.solve,ac=api,BASE=root,batch_folder=lambda name:target)
    print(spec.name,len(states(g)),len(g['beams']),target,flush=True)
    runner(g['job'],raw,metadata,live)
    ac.fem.check_log(target)
    return g,l,folder,target,fast


if __name__=='__main__':
    import sys
    for i in map(int,sys.argv[1:]):
        prepare(fleet()[i-1],True)
