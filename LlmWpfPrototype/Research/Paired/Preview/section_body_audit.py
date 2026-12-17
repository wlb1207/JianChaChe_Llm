"""Bound the projected clearance to the given constant bridge section.

Each observed point on a solid gives an upper bound. Each separating projection
of a convex bridge cell and a containing solid envelope gives a lower bound.
Neither the CAD nor the bridge dimensions are modified. No swept motion claim.
"""

from pathlib import Path

import math,hashlib

def require(test,text):
    if not test:raise ValueError(text)

def diff(a,b):return (a[0]-b[0],a[1]-b[1])

def dot(a,b):return a[0]*b[0]+a[1]*b[1]

def perp(a):return (-a[1],a[0])

def norm(a):return math.hypot(*a)

def edges(q):return zip(q,q[1:]+q[:1])

def unit(a):
    n=norm(a)
    require(n>1e-10,'Degenerate normal')
    return (a[0]/n,a[1]/n)

def project(q,u):
    values=[dot(x,u) for x in q]
    return min(values),max(values)

def nearest(p,a,b):
    d=diff(b,a)
    t=max(0.,min(1.,dot(diff(p,a),d)/dot(d,d)))
    return (a[0]+t*d[0],a[1]+t*d[1])

def bridge_cells(half):
    if isinstance(half,dict):
        require(half.get("axis")=="hanger_midpoint_P35_top_mm" and 0<len(half["cells"])<=160,"Invalid measured profile")
        for cell in half["cells"]:
            require(3<=len(cell)<=4 and all(len(pt)==2 and all(math.isfinite(x) for x in pt) for pt in cell),"Invalid cell")
            corners=[diff(b,a)for a,b in edges(cell)]
            require(all(a[0]*b[1]-a[1]*b[0]>0 for a,b in edges(corners)),"Invalid convex strip")
        return half["cells"]
    require(len(half) in (5,6) and all(len(p)==2 and all(math.isfinite(v) for v in p) for p in half),'Invalid bridge coordinates')
    require(half[0][0]==half[-1][0]==0 and half[-2][1]==half[-1][1] and half[-2][0]==half[-3][0],'Check bridge edges')
    top=half[-1][1]
    # A sharp outer tip can lie exactly on the deck. Its last strip is
    # triangular. An upright web is an edge shared by adjacent strips,
    # never a separate zero-width cell with an undefined normal.
    require(half[1][0]>0 and half[1][1]==half[0][1] and
            all(p[1]<top for p in half[:-3]) and half[-3][1]<=top,'Nonpositive depth')
    sections=[]
    for sign in (-1,1):
        for a,b in zip(half[:-3],half[1:-2]):
            require(b[0]>=a[0],'Nonmonotone bridge')
            if b[0]==a[0]:
                require(b[1]>=a[1],'Self-overlapping vertical edge')
                continue
            lo,hi=sorted([(sign*a[0],a[1]),(sign*b[0],b[1])])
            cell=[lo,hi]
            if hi[1]<top:cell.append((hi[0],top))
            if lo[1]<top:cell.append((lo[0],top))
            require(len(cell)>=3 and all(norm(diff(x,y))>1e-10 for x,y in edges(cell)),'Degenerate bridge cell')
            sections.append(tuple(cell))
    return sections
