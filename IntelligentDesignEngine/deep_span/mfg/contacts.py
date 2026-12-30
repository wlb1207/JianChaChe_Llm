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


def rail_paths(rows,cluster,touches):
    """Prove the stationary stops attach via rail, strip and wheel.

    Keep reference nodes out of the vehicle contact edge list and item counts.
    Never allow a rail to join two disconnected parts of the moving vehicle.
    """
    n=len(cluster)
    seats=[i for i,r in enumerate(rows[:n]) if r["kind"]=="rail_end_seat"]
    if not seats:
        return []
    def center(i):
        a,b=rows[i]["box"]
        return (a[0]+b[0])/2
    def ids(kind):
        return [i for i,r in enumerate(rows) if r["kind"]==kind]
    indexes={r["id"]:i for i,r in enumerate(rows)}
    vehicle={cluster[i] for i,r in enumerate(rows[:n]) if not r.get("rail_fixed")}
    if len(vehicle)!=1 or len(seats)!=2*len(ids("HN200 rail")):
        raise ValueError("incomplete moving vehicle or rail stop inventory")
    paths=[]
    for seat in seats:
        rail=indexes[rows[seat]["mate_parent_id"]]
        if rows[rail]["kind"]!="HN200 rail" or abs(center(rail)-center(seat))>.001 or not touches(seat,rail):
            raise ValueError("unseated end stop")
        pair=next(((strip,wheel) for strip in ids("running strip")
                   if abs(center(rail)-center(strip))<50. and touches(rail,strip)
                   for wheel in ids("machined wheel")
                   if abs(center(strip)-center(wheel))<.001 and touches(strip,wheel)),None)
        if pair is None or cluster[seat] in vehicle:
            raise ValueError("missing running interface or stop touches vehicle")
        strip,wheel=pair
        paths.append([rows[i]["id"] for i in (seat,rail,strip,wheel)])
        cluster[cluster==cluster[seat]]=cluster[wheel]
    return paths

