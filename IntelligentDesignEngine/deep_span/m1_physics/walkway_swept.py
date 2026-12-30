"""Continuous Minkowski sweeps. All OCCT operations live in an offline uv subprocess."""
import subprocess
import numpy as np
from pathlib import Path
from ansys.mapdl import reader
from .graph_dsl import RUN,h,read,seal,put,require,hook_gap,bounds
from .native import ac,states
from .deformed_clearance import evaluate


def portal(rows):
    def boxes(k):
        return [bounds(p) for p in rows if p['kind']==k]
    y=max(b[1] for k in ('checker','aluminum checker') for a,b in boxes(k) if a[0]<=0<=b[0])
    low=min(a[1] for a,b in boxes('compact header'))
    guide=min(a[1]-d[1] for a,b in boxes('guide clevis') for c,d in boxes('running strip')
              if min(b[0],d[0])>max(a[0],c[0]) and min(b[2],d[2])>max(a[2],c[2]))
    width=min(a[2] for a,b in boxes('knee') if a[2]>0)-max(b[2] for a,b in boxes('knee') if b[2]<0)
    return dict(tread_mm=-y,standing_mm=low-y,width_mm=width,hook_mm=hook_gap(rows),guide_mm=guide)


def path(l,spec):
    left,right=l['sides'].values()
    datum=l.get('floor_mm',h.FLOOR)
    a=spec.access
    x,y=left['base_x'],left['base_y']
    # Shoulders along Z for X travel. A full yaw disk covers both quarter turns.
    points=[]
    def add(label,u,v,w=0):
        end=np.array([u,v,w],float)
        if points:
            start=points[-1][1]
            d=end-start
            if np.linalg.norm(d)<1e-7:
                return
            require(sum(abs(d)>1e-6)==1,'unresolved diagonal sweep')
            for p in np.linspace(start,end,int(np.ceil(np.linalg.norm(d)/450))+1)[1:]:
                points.append((label,p))
        else:
            points.append((label,end))
    stations=h.ma.tower_stations(left["width"])
    add('P16 entry',x-stations["entry"],left['platform'])
    add('open hatch',x-stations["climb"],left['platform'])
    add('ladder',x-stations["climb"],y)
    add('landing',x-stations["turn"],y)
    add('turn Z',x-stations["turn"],y,120)
    add('turn X',x-320,y,120)
    add('turn Z',x-320,y)
    add('landing',x,y)
    add('bead rise',x,y+2)
    stair={int(np.sign(p)):s for p,_,_,_,s in l['paths'] if s}
    setback=a.body[0]/2+a.fabrication_mm+14
    for side in (-1,1):
        flight=stair[side]
        if side==1:
            add('flat approach',flight[0][0]-setback,datum)
        for j in (range(len(flight)-1,-1,-1) if side==-1 else range(len(flight))):
            u,v,top=flight[j]
            pos=u-side*setback
            bottom=flight[j-1][2]+2 if j else datum
            add('tread',pos,top+2 if side==-1 else bottom)
            add('riser',pos,bottom if side==-1 else top+2)
        if side==-1:
            for rail in l['rails']:
                add('portal',rail,datum)
    add('working deck',right['base_x']+485,right['base_y']+2)
    add('step down',right['base_x']+485,right['base_y'])
    out=[]
    station=0.
    for (_,p),(name,q) in zip(points,points[1:]):
        out.append(dict(start=p,end=q,zone=name,station=station,turn=name.startswith('turn')))
        station+=np.linalg.norm(q-p)
    return out


def support_field(g,U,route):
    # At each foot station interpolate the bearing line displacement between
    # neighbouring joist midpoints, using both ends and section rotations.
    xyz=g['nodes']
    by_x={}
    for e in g['beams']:
        if e['kind'] in ('floor joist','landing bearer','hatch trim','ring tie'):
            for side in ('i','j'):
                i=e[side]-1
                by_x.setdefault(xyz[i,0],set()).add(i)
    xs=np.array(sorted(by_x))
    def at(p):
        j=np.clip(np.searchsorted(xs,p[0]),1,len(xs)-1)
        d=np.clip((p[0]-xs[j-1])/(xs[j]-xs[j-1]),0,1)
        def sample(x):
            ids=sorted(by_x[x],key=lambda i:np.linalg.norm(xyz[i]-p))[:2]
            return (U[:,ids,:3]+np.cross(U[:,ids,3:],p-xyz[ids])).mean(1)
        return (1-d)*sample(xs[j-1])+d*sample(xs[j])
    return np.stack([[at(seg['start']),at(seg['end'])] for seg in route])


def geometry(spec,g,l,cad_dir,target,U,live):
    worker=Path(__file__).with_name('_sweep_occt.py')
    rows=read(cad_dir/'index.json')['rows']
    route=path(l,spec)
    labels=[f'{d}/{key}' for d,key in states(g)]
    payload=dict(cad=str(cad_dir),step=g['step'],static=ac.sha(target/'static0.rst'),
                 route=route,labels=labels,body=spec.access.body,tolerance=spec.access.fabrication_mm,
                 worker=ac.sha(worker),mapping=ac.sha(Path(__file__)),solid=read(cad_dir/'occt.json'),
                 deformation=ac.sha(Path(__file__).with_name('deformed_clearance.py')))
    folder=RUN/'walk'/(spec.name+'_'+seal(payload)[:12])
    if live and not (folder/'sweep.json').exists():
        folder.mkdir(parents=True,exist_ok=True)
        require(folder==folder.resolve(),'redirected sweep folder')
        put(folder/'input.json',payload)
        clearance,shifts=evaluate(rows,g,U,labels)
        put(folder/'deformed.json',clearance)
        np.savez(folder/'motion.npz',shifts=shifts,feet=support_field(g,U,route))
        tmp=folder/'tmp'
        tmp.mkdir(exist_ok=True)
        uv=h.show.UV
        cmd=[str(uv),'run','--offline','--no-project','--python',str(uv.parents[1]/'python.exe'),
             '--script',str(worker),str(folder)]
        with (folder/'worker.log').open('ab') as log:
            proc=subprocess.run(cmd,cwd=folder,env=h.show.environment(tmp),stdin=subprocess.DEVNULL,
                stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        require(proc.returncode==0,'OCCT sweep '+str(folder))
    result=read(folder/'sweep.json')
    require(ac.sha(folder/'input.json')==seal(payload)==result['input_sha256'] and
            result['motion_sha256']==ac.sha(folder/'motion.npz'),'sweep binding')
    return dict(folder=str(folder),sweep=result,deformed=read(folder/'deformed.json'),portal=portal(rows))


if __name__=='__main__':
    from .native import prepare,fleet
    from concurrent.futures import ThreadPoolExecutor
    import sys
    def audit(i):
        spec=fleet()[i-1]
        g,l,c,t,_=prepare(spec)
        rst=reader.read_binary(str(t/'static0.rst'))
        U=np.stack([ac._dof(rst,k,len(g['nodes'])) for k in range(rst.nsets)])
        a=geometry(spec,g,l,c,t,U,True)
        print(spec.name,a['sweep']['governing'],a['sweep']['hits'][:3],flush=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(audit,map(int,sys.argv[1:])))
