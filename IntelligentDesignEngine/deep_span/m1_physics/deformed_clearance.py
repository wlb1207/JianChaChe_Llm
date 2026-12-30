"""Finite 3-D obstacle prisms vs load-dependent material outer envelopes.
Convex distance uses a support mapping with a simplex certificate, no surface grid.
"""
from itertools import combinations,product
import numpy as np
from scipy.spatial import cKDTree
from ..ansys_compiler import require
from ..mfg.walkability_gate import bounds

from ..mfg.safety_modules import BY_KIND

TRUCK=set(BY_KIND)|{'side cheek cross plate','truck cheek','machined wheel','wheel flange','axle',
       'bearing block','guide roller','guide pin','guide clevis','retaining hook'}


def closest(A,B):
    """GJK with barycentric witnesses. Stop on upper minus separating-plane lower bound."""
    A,B=np.asarray(A,float),np.asarray(B,float)
    direction=A.mean(0)-B.mean(0)
    simplex=[]
    for _ in range(80):
        a,b=A[(A@direction).argmin()],B[(B@direction).argmax()]
        if simplex:
            length=np.linalg.norm(direction)
            if length<1e-8 or length-direction@(a-b)/length<1e-7:
                return length,P,Q
        simplex.append((a,b))
        p,q=np.asarray(simplex).transpose(1,0,2)
        v=p-q
        best=None
        for m in range(1,min(4,len(v))+1):
            for ids in combinations(range(len(v)),m):
                r=v[list(ids)]
                if m==1:
                    w=np.ones(1)
                else:
                    x=np.linalg.lstsq((r[1:]-r[0]).T,-r[0],rcond=1e-12)[0]
                    w=np.r_[1-x.sum(),x]
                    if w.min()<-1.e-11:
                        continue
                d=w@r
                if best is None or d@d<best[0]:
                    best=d@d,list(ids),w
        _,ii,w=best
        P,Q=w@p[ii],w@q[ii]
        direction=P-Q
        simplex=[simplex[j] for j in ii]
    raise ArithmeticError('convex distance failed to converge')


def prisms(xy,z0,z1):
    """Ear clipping preserves reentrant soffits. Reject nonsimple profiles."""
    xy=np.array(xy,float)
    def cross(a,b):
        return a[...,0]*b[...,1]-a[...,1]*b[...,0]
    if sum(cross(xy,np.roll(xy,-1,0)))<0:
        xy=xy[::-1]
    while len(xy)>=3:
        for i in range(len(xy)):
            tri=xy[[(i-1)%len(xy),i,(i+1)%len(xy)]]
            d=np.roll(tri,-1,0)-tri
            if cross(d[0],d[1])<=1e-7:
                continue
            inside=cross(d[None,:,:],xy[:,None,:]-tri[None,:,:])>=-1.e-7
            if inside.all(1).sum()>3:
                continue
            yield np.array([[x,y,z] for z in (z0,z1) for x,y in tri])
            xy=np.delete(xy,i,0)
            break
        else:
            raise ValueError('invalid bridge polygon')


def motions(rows,g,U):
    """Split the envelope at every FE station. Transfer rotations to the cut faces.
    Shop attachments move rigidly with the closest structural node to their centroid.
    """
    xyz=g['nodes']
    tree=cKDTree(xyz)
    seats=np.array(g['supports'])-1
    lines={}
    for b in g['beams']:
        lines.setdefault(b['part'],[]).append((b['i']-1,b['j']-1))
    def move(vertices,i):
        return U[:,i,None,:3]+np.cross(U[:,i,None,3:],vertices-xyz[i])
    for row in rows:
        typ,a,d,*extra=row['shape']
        a,d=np.array(a),np.array(d)
        if typ=='prism':
            first=a
            vertices=np.vstack([a,a+d])
        else:
            vertices=np.array(list(product(*np.array(bounds(row)).T)))
        if row.get("rail_fixed"):
            # The fixed stop contributes weight at the corresponding support
            # but stays in the rail frame during a vehicle displacement sweep.
            yield vertices,np.zeros((len(U),len(vertices),3))
        elif row['id'] in lines and typ=='prism' and row['kind'] not in ('knee','cheek doubler','flange doubler'):
            for i,j in lines[row['id']]:
                alpha=(xyz[[i,j]]-a.mean(0))@d/(d@d)
                p,q=first+alpha[0]*d,first+alpha[1]*d
                yield np.vstack([p,q]),np.concatenate([move(p,i),move(q,j)],1)
        else:
            center=vertices.mean(0)
            if row['kind'] in TRUCK:
                i=seats[np.linalg.norm(xyz[seats]-center,axis=1).argmin()]
            else:
                i=tree.query(center)[1]
            yield vertices,move(vertices,i)


def evaluate(rows,g,U,labels):
    refs=[p for p in rows if p['group'].startswith('11')]
    obstacles=[]
    for p in refs:
        _,a,d,_=p['shape']
        require(d[0]==d[1]==0 and d[2]>0,'obstacle extrusion axis')
        for shape in prisms(np.array(a)[:,:2],a[0][2],a[0][2]+d[2]):
            edges=np.roll(shape[:3],-1,0)-shape[:3]
            normals=np.cross(edges,[0,0,1])
            normals/=np.linalg.norm(normals,axis=1)[:,None]
            axes=np.vstack([np.eye(3),-np.eye(3),normals])
            obstacles.append((p['id'],shape,axes.T,(shape@axes.T).max(0)))
    require(obstacles,'bridge missing')
    envelope={}
    low,high=[],[]
    # Find good upper bounds early, then cull entire state groups with certified support planes.
    order=sorted(range(len(rows)),key=lambda i:rows[i]['kind'] not in ('truck cheek','compact header'))
    limits={}
    for k in order:
        row=rows[k]
        group=row['group'][:2]
        if group in ('10','11'):
            limits[k]=np.zeros((2,len(U),3))
            continue
        category='truck' if row['kind'] in TRUCK else 'structure'
        chunks=list(motions([row],g,U))
        shifts=np.concatenate([v for _,v in chunks],axis=1)
        limits[k]=np.stack([shifts.min(1),shifts.max(1)])
        for base,shift in chunks:
            V=base+shift
            for key,B,T,support in obstacles:
                lower=((V@T).min(1)-support).max(1)
                bound=envelope.get(category,{}).get('mm',np.inf)
                for j in np.argsort(lower):
                    if lower[j]>=bound-1.e-8:
                        break
                    dist,p,q=closest(V[j],B)
                    if dist<bound:
                        bound=dist
                        envelope[category]=dict(mm=dist,p_vehicle_mm=p,p_bridge_mm=q,case=labels[j],
                            kind=row['kind'],part=row['id'],obstacle=key)
    envelope['minimum']=min(envelope.values(),key=lambda v:v['mm'])
    envelope['clearance_pass']=bool(envelope['minimum']['mm']>0 and envelope['structure']['mm']>=150)
    envelope['cases']=len(labels)
    return envelope,np.stack([limits[i] for i in range(len(rows))])
