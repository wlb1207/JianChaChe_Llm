"""Broad-phase separating planes. Never infer intersection solely from an AABB."""
import numpy as np

def planes(p):
    kind,a,d,*_=p["shape"]
    if kind!="prism":
        return []
    a=np.asarray(a)
    vec=np.roll(a,1,axis=0)-a
    norms=np.vstack((np.cross(vec[0],vec[1]),np.cross(vec,d)))
    size=np.linalg.norm(norms,axis=1)
    return norms[size>1.e-6]/size[size>1.e-6,None]

def spans(p,box):
    kind,a,d,*_=p["shape"]
    if kind=="prism":
        return np.vstack((a,np.array(a)+d))
    return np.array(np.meshgrid(*np.array(box).T)).reshape(3,-1).T

def separate(points,axes,i,j):
    for v in (axes[i],axes[j]):
        if len(v):
            a,b=points[i]@v.T,points[j]@v.T
            if (a.max(0)<=b.min(0)+1.e-6).any() or (b.max(0)<=a.min(0)+1.e-6).any():
                return True
    return False

