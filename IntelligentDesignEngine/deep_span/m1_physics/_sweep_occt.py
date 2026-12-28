# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "manifold3d==3.3.2"]
# ///
"""Separate interpreter. Exact translated boxes and a conservative full-yaw turn envelope."""
import sys
from pathlib import Path
import json
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'elevation_v1'))
from _occt import cq,box,sha,check,common,save,BRepExtrema_DistShapeShape


def audit(folder):
    raw=folder/'input.json'
    data=json.loads(raw.read_bytes())
    cad=Path(data['cad'])
    step=next(cad.glob('*.step'))
    rows=json.loads((cad/'index.json').read_bytes())['rows']
    shapes=cq.importers.importStep(str(step)).solids().vals()
    check(sha(step)==data['step'] and len(shapes)==len(rows),'STEP')
    lo,hi=np.array([box(s) for s in shapes]).transpose(1,0,2)
    check(np.allclose(np.stack([lo,hi],1),[r['box'] for r in rows],atol=.0001,rtol=0),'STEP order')
    inp=folder/'motion.npz'
    with np.load(inp) as motion:
        shifts,feet=motion['shifts'],motion['feet']
    depth,height,width=data['body']
    tol=data['tolerance']
    half=np.array([depth/2,0,width/2])
    # Sweeping a full rotation within the circumscribed square contains the entire yaw disk.
    yaw=np.array([1,0,1])*np.hypot(depth/2,width/2)
    hits=[]
    contacts=[]
    checked=0
    records=[]
    interfaces=[]
    for i,r in enumerate(rows):
        if r['group'][:2] in ('10','11'):
            continue
        for j in np.flatnonzero((np.minimum(hi[i],hi[:i])-np.maximum(lo[i],lo[:i])).min(1)>-1e-5):
            b=rows[j]
            if r['material']==b['material']:
                continue
            dist=BRepExtrema_DistShapeShape(shapes[i].wrapped,shapes[j].wrapped)
            check(dist.IsDone(),'interface')
            if dist.Value()<1.e-4:
                interfaces.append([r['id'],b['id'],r['material'],b['material']])
    headers=[]
    nodes=data['route']
    def block(a,b):
        return cq.Solid.makeBox(*(b-a),cq.Vector(*a))
    def endpoint(p,k):
        body=block(p-half,p+half+[0,height,0])
        mask=((lo<p+half+[0,height,0]-1.e-6)&(hi>p-half+1.e-6)).all(1)
        # Require real grating bars on both sides of the centre of pressure.
        bars=[(lo[j,0]+hi[j,0])/2 for j,r in enumerate(rows) if r['kind']==k+' cross'
              and abs(hi[j,1]-p[1])<1.e-5 and lo[j,2]<p[2]-100 and hi[j,2]>p[2]+100
              and abs((lo[j,0]+hi[j,0])/2-p[0])<depth/2]
        return bool(len(bars)>=2 and min(bars)<p[0]<max(bars) and
                    all(common(body,shapes[j])<1e-7 for j in np.flatnonzero(mask)))
    reach=[endpoint(np.array(nodes[0]['start']),'P16 grate'),endpoint(np.array(nodes[-1]['end']),'landing grate')]
    for index,seg in enumerate(nodes):
        p,q=np.array(seg['start']),np.array(seg['end'])
        check(index==0 or np.allclose(nodes[index-1]['end'],p),'broken path')
        radii=yaw if seg['turn'] else half
        # The vertical datum follows the loaded tread, including its local support motion.
        # Inflate all exposed faces for fabrication. No negative shoe penetration is allowed.
        a=np.minimum(p,q)-radii-[tol,0,tol]
        b=np.maximum(p,q)+radii+[tol,height+tol,tol]
        # Componentwise relative extrema are evaluated within each state first.
        # Avoid combining independent extreme motions of two rigidly co-moving parts.
        mn=(feet[index].min(0)-shifts[:,1]).min(1)
        mx=(feet[index].max(0)-shifts[:,0]).max(1)
        A=a+np.minimum(mn,0)
        B=b+np.maximum(mx,0)
        # Walkable top faces use a unilateral foot datum. A vertical riser in front
        # remains a blocking solid until the entire body clears its upper edge.
        bearing=np.array([r['kind'].startswith(('landing grate','P16 grate','P17 folded tread',
                            'traction bead','aluminum checker','checker','M12 socket head',
                            'transition isolation')) for r in rows])
        for j,r in enumerate(rows):
            if r['kind']=='compact header' and A[j,0]<=hi[j,0] and B[j,0]>=lo[j,0]:
                case=int(np.argmax(feet[index,:, :,1].max(0)-shifts[j,0,:,1]))
                headers.append(dict(part=r['id'],station=seg['station'],case=data['labels'][case],
                                    remaining_mm=float(lo[j,1]-B[j,1]),closure_mm=float(B[j,1]-b[1])))
        below=bearing&(hi[:,1]<=a[1]+1e-5)
        A[below,1]=a[1]
        delta=np.maximum(A-hi,lo-B)
        lower=np.linalg.norm(delta.clip(min=0),axis=1)
        best=None
        for j in np.argsort(lower):
            if best is not None and lower[j]>best['mm']+1e-5:
                break
            r=rows[j]
            if below[j] and delta[j,1]>=-1.e-5:
                if lower[j]<1.e-5:
                    contacts.append([index,r['id']])
                continue  # certified separating plane, not a deletion from the collision set
            body=block(A[j],B[j])
            checked+=1
            dist=BRepExtrema_DistShapeShape(body.wrapped,shapes[j].wrapped)
            check(dist.IsDone(),'sweep distance')
            if dist.Value()<1.e-6:
                vol=common(body,shapes[j])
                if vol>1e-7:
                    hits.append([index,r['id'],r['kind'],vol])
            if best is None or dist.Value()<best['mm']:
                witness=np.array(dist.PointOnShape1(1).Coord())
                t=np.clip(((witness-p)@(q-p))/((q-p)@(q-p)),0,1)
                best=dict(mm=float(dist.Value()),station_mm=float(seg['station']+t*np.linalg.norm(q-p)),
                          segment=index,zone=seg['zone'],part=r['id'],kind=r['kind'],
                          body_mm=witness.tolist(),surface_mm=list(dist.PointOnShape2(1).Coord()),
                          min_relative_mm=mn[j].tolist(),max_relative_mm=mx[j].tolist())
        check(best is not None,'no distance witness')
        records.append(best)
    solid=data['solid']
    clear=solid['internal_mm3']==solid['bridge_mm3']==0
    critical=min(records,key=lambda row:row['mm'])
    save(folder/'sweep.json',endpoint_reach_pass=all(reach),endpoint_checks=reach,solid_zero_clash_pass=clear,
         portal=min(headers,key=lambda r:r['remaining_mm']),interfaces=interfaces,
         continuous_loaded_walkability_pass=all(reach) and clear and not hits and critical['mm']>1e-6,
         governing=critical,segments=records,hits=hits,occt_distances=checked,
         contact_count=len(contacts),all_pairs=len(rows)*len(nodes),input_sha256=sha(raw),motion_sha256=sha(inp))
    print(critical,hits[:10],flush=True)


if __name__=='__main__':
    audit(Path(sys.argv[1]))
