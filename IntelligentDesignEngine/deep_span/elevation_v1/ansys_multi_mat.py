"""Native v180. One load history per vehicle, with explicit suspended rail elevations."""
from .free_repair_agent import *
from ..unified import ansys_verifier as av
from .. import ansys_compiler as ac
from types import SimpleNamespace
from ansys.mapdl import reader

def anchors(m):
    start=len(m["nodes"])+len(m["beams"])+1
    return list(range(start,start+8)) if len(m['rails'])==4 else m['supports']

def steps(m):
    return [(d,lc) for d in ([0,.4,-.4] if len(m['rails'])==4 else [0])
             for lc in m['cases'] if not d or lc!='LC5_live']

def deck(m):
    rows=["/BATCH","/TITLE,Unified | engineering_release: false","! "+seal(m),"/PREP7","/NOPR",
          "ET,1,BEAM188","KEYOPT,1,3,2","ET,2,MASS21","KEYOPT,2,3,2",
          "TYPE,1"]
    for mid,name in enumerate(m['grades'],1):
        p=REG[name]
        if p.family=="nonstructural":
            require(all(e["mat"]!=mid for e in m["beams"]), "equipment may only use MASS21")
            continue
        rows.extend([f"MP,EX,{mid},{p.E_mpa}",f"MP,PRXY,{mid},{p.nu}",f"MP,DENS,{mid},{p.rho_t_mm3:.12E}"])
    def node(i,p):
        rows.append(f"N,{i},"+",".join(f"{x:.9f}" for x in p))
    for i,p in enumerate(m["nodes"],1):
        node(i,p)
    secs={}
    for e,b in enumerate(m["beams"],1):
        key=tuple(b["section"])
        if key not in secs:
            sid=secs[key]=len(secs)+1
            rows+= [f"SECTYPE,{sid},BEAM,{key[0]}","SECDATA,"+",".join(map(str,key[1:]))]
        n=len(m["nodes"])+e
        node(n,m["nodes"][b["i"]-1]+1000*np.asarray(b["z"]))
        rows+=[f"MAT,{b['mat']}",f"SECNUM,{secs[key]}",f'EN,{e},{b["i"]},{b["j"]},{n}']
    rows+=["TYPE,2"]
    for i,kg in enumerate(m["masses"],1):
        if kg:
            rows+=[f"R,{i},{kg/1000:.14E}",f"REAL,{i}",f"E,{i}"]
    rows += [f"CERIG,{a},{b},ALL" for b,a in m["rigid"]]
    spring=len(m["rails"])==4
    if spring:
        rows+=["ET,3,COMBIN14","KEYOPT,3,2,2","TYPE,3","R,9000,20000","REAL,9000"]
    for i,h in zip(m["supports"],anchors(m)):
        rows.append(f"D,{i},UX,0")
        if spring:
            node(h,m["nodes"][i-1])
            rows.append(f"E,{i},{h}")
        rows.append(f"D,{h},UY,0")
    rows+= [f'D,{m["supports"][0]},UZ,0',"ALLSEL,ALL","/GOPR","FINISH"]
    def load(f,n,d=0):
        lines=["/NOPR","FDELE,ALL,ALL",f"TIME,{n}"]
        if spring:
            for j,h in enumerate(anchors(m)):
                lines.append(f"D,{h},UY,{d*(-1)**(j//2)}")
        for i,j in zip(*np.where(abs(f)>1.e-9)):
            lines.append(f'F,{i+1},{("FX","FY","FZ","MX","MY","MZ")[j]},{f[i,j]:.14E}')
        return lines+["/GOPR","SOLVE"]
    rows+=ac._static("OFF")
    for i,(d,lc) in enumerate(steps(m),1):
        rows+=load(m["cases"][lc],i,d)
    rows+=["FINISH","/COPY,frame,rst,,static0,rst","/POST1","FILE,static0,rst","SET,FIRST",
           "*GET,totkg,ELEM,0,MTOT,X","*CFOPEN,mass,txt","*VWRITE,totkg","(E25.16)","*CFCLOS","FINISH"]
    rows+=ac._static("ON")+load(m["cases"]["LC3+"],1)
    rows+=["FINISH","/SOLU","ANTYPE,MODAL,NEW","PSTRES,ON","LUMPM,OFF","MODOPT,LANB,12",
           "MXPAND,12,,,YES","SOLVE","FINISH"]
    return ("\n".join(rows+["/EXIT,NOSAVE",""])).encode("ascii")



def vehicle(i):
    if i:return base(i),ZMAP[i]
    return patch(base(0),ZMAP[0],read(RUN/'resumed.json')['patch'])

def prepare(i,live):
    job,c=JOBS[i],BRIDGES[i]
    v,z=vehicle(i)
    folder,l,m,occt,items=cad(job,c,v,z,live)
    g=graph(c,v,z,(l,m,items))
    g.update(job=job,step=occt['step_sha256'],bom=occt['cut_sha256'],engineering_release=False)
    return g,folder,occt

def launch(g,live):
    prior=SimpleNamespace(**dict(vars(ac.prior),isolated_env=lambda p:dict(ac.prior.isolated_env(p),ANSYS_LOCK='ON')))
    api=SimpleNamespace(**dict(vars(ac),prior=prior))
    root=RUN/'ansys'
    raw=deck(g)
    folder=root/(g['job']+'_'+seal(g)[:10]+('_coincident' if len(g['rails'])==4 else ''))
    return bind(av.solve,ac=api,BASE=root,batch_folder=lambda name:folder)(g['job'],raw,g,live)

def ansys_verifier(g,Y):
    return NORM.measure(g,Y)

def extract(g,folder,rejected=False):
    if rejected:
        # Storage-only diagnostic. Never accepted as a verification batch.
        import re
        log=(folder/'frame.out').read_text('ascii',errors='replace')
        err=(folder/'frame.err').read_text('ascii',errors='replace')
        require('ANSYS RUN COMPLETED' in log and read(folder/'launch.json')['exit_code']==0
            and re.search(r'NUMBER OF ERROR +MESSAGES ENCOUNTERED *= +0',log)
            and not re.search(r'[*]{3} *(ERROR|FATAL)',err+log)
            and err.count('*** WARNING ***')==err.count('( COMBIN14 ) are not coincident.')==24,
            'rejected spring diagnostic')
        counts=dict(error_count=0,warning_count=24)
    else:
        counts=ac.fem.check_log(folder)
    xyz=g['nodes']
    n=len(xyz)
    rst=reader.read_binary(str(folder/'static0.rst'))
    require(np.array_equal(rst.time_values,np.arange(1,len(steps(g))+1)) and
        np.allclose(rst.mesh.nodes[:n],xyz,atol=1e-6,rtol=0),'geometry/load history')
    beams=g['beams']
    require(np.array_equal(rst.mesh.material_type[rst.mesh.enum.argsort()][:len(beams)],[b['mat'] for b in beams]),'element material')
    mass=float(np.loadtxt(folder/'mass.txt'))*1000
    require(abs(mass/g['kg']-1)<1e-5,'mass')
    cases=[]
    labels=[]
    Y=[]
    stresses=[]
    reactions=[]
    for k,(d,lc) in enumerate(steps(g)):
        label=f'{d}/{lc}'
        labels.append(label)
        u=ac._dof(rst,k,n)
        Y.append(u[:,1])
        F=g['cases'][lc]
        rf,ids,dof=rst.nodal_reaction_forces(k)
        remap=dict(zip(anchors(g),g['supports']))
        net=F.copy()
        for i,j,r in zip(ids,dof,rf):
            net[remap.get(i,i)-1,j-1]+=r
        residual=np.r_[net[:,:3].sum(0),(net[:,3:]+np.cross(xyz,net[:,:3])).sum(0)]
        require(abs(residual[:3]).max()<.1 and abs(residual[3:]).max()<50,str(residual))
        contact=(net-F)[np.array(g['supports'])-1,1]
        if len(g['rails'])==4:
            height=d*np.repeat((-1.)**np.arange(4),2)
            require(np.allclose(contact,20000*(height-u[np.array(g['supports'])-1,1]),atol=.01),'spring')
        reactions.append(contact)
        ems=ac.fem._read_elements(rst,k,'EMS',len(beams))
        z=np.array([[av.ref.nominal(r[j:j+5]) for j in (30,35)] for r in ems])
        stresses.append(z)
        cases.append(dict(case=label,set=k+1,sene_nmm=(u*F).sum()/2,residual=residual,
            rail_kn=contact.reshape(-1,2).sum(1)/1000,min_contact=contact.min()/1000,stress=z.max()))
    modal=reader.read_binary(str(folder/'frame.rst'))
    freq=modal.time_values
    require(len(freq)==12 and min(freq)>0,'modal count')
    modes=np.stack([ac._dof(modal,k,n) for k in range(12)],axis=2)
    a=dict(nominal=np.stack(stresses,axis=2),reaction=np.array(reactions).T,labels=labels,
        y=np.array(Y).T,modes=modes,freq=freq)
    r=summary(g,a,ansys_verifier)
    result=metrics(g,r)
    envelope=a['nominal'].max(axis=(1,2))
    check=[(i,b['part'],b['grade'],peak,b['limit'],peak/b['limit']) for i,(b,peak) in enumerate(zip(beams,envelope),1)]
    for row,d in zip(cases,NORM.measure(g,dict(zip(labels,Y))).values(),strict=True):row.update(d)
    return obj(**{k:counts[k] for k in ('error_count','warning_count')},mass_kg=mass,cases=cases,
        beam_checks=check,summary=r,metrics=result,graph_sha256=seal(g),files_sha256=av.hashes(folder),
        step=g['step'],bom=g['bom'],job=g['job'])

def audit(i,live=False):
    g,cad_dir,occt=prepare(i,live)
    folder=launch(g,live)
    report=extract(g,folder)
    ticket=ac.archive(folder,report,live)
    return dict(metrics=report['metrics'],summary=report['summary'],total=report['summary']['total'],
        archive=ticket,report=report,folder=str(folder),cad=str(cad_dir),occt=occt)

def consistency():
    from .norm_compiler import NormativeHierarchy
    limit=NormativeHierarchy(KnowledgeBase.load(MAIN)).adjudicate().limit
    cases=[]
    for name in ('Q235B','Q355B','Q420B','Q460C','Q690D','5052-H32','6061-T6','6082-T6'):
        for arm in (True,False):
            y=np.array([15,0,0,0,0]) if arm else np.array([0,0,15,0,0])
            key='arm_ratio' if arm else 'bay_ratio'
            family=REG[name].family
            g=dict(nodes=np.column_stack(([-5000,0,2500,5000,10000],np.zeros((5,2)))),
                arms=[5000,5000],rails=[0,5000],families=[family])
            fields={'0/LC1':y*2,'0/LC6L+':y*3,'0/LC5_live':y}
            expected=15*limit(('al_' if family=='aluminum' else '')+
                ('cantilever' if arm else 'midspan')+'_divisor')/5000
            values=[NORM.limits(y,g)[key]]+[fn(g,fields)[case]['live'][key] for fn in
                (fast_solver,ansys_verifier) for case in ('0/LC6L+','0/LC5_live')]
            require(all(v==expected for v in values),'norm contradiction')
            cases.append(dict(material=name,measure=key,expected=expected,ratios=values))
    return cases
