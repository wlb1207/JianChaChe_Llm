"""Fast deterministic clash screening on the physical stock.

A sweep rejects separated stock bounds. Planar solids use the real end
half-spaces and hollow walls. An unresolved curved pair is conservatively
flagged for independent solid-model verification.
"""
from __future__ import annotations

from dataclasses import replace
import math
import numpy as np
from scipy.spatial import ConvexHull
from ..mfg.mfg_assembly import prism_caps


EPS = 1.0e-7


def _as_array(x):
    return np.asarray(x, dtype=float)


def _convex_separate(pa, pb, eps=EPS):
    """Conservative projection reject, including non-orthogonal miters."""
    if any(p["shape"][0] not in ("prism","block") for p in (pa,pb)):
        return False
    va,ha = _convex_data(pa)
    vb,hb = _convex_data(pb)
    axes = np.array([n for n,_ in ha+hb]).T
    a,b = va@axes,vb@axes
    return bool(np.any(a.max(0)<=b.min(0)+eps) or np.any(b.max(0)<=a.min(0)+eps))


def _aabb_overlap(pa, pb):
    alo, ahi = _aabb_bounds(pa)
    blo, bhi = _aabb_bounds(pb)
    overlap = np.minimum(ahi, bhi) - np.maximum(alo, blo)
    return np.maximum(overlap, 0.)


def _aabb_bounds(part):
    typ, first, direction, *extra = part["shape"]
    if typ == "block":
        lo = _as_array(first)
        hi = lo + _as_array(direction)
        return np.minimum(lo, hi), np.maximum(lo, hi)
    if typ == "round":
        a = _as_array(first)
        d = _as_array(direction)
        r = float(extra[0])*np.sqrt(np.maximum(0.,1.-(d/np.linalg.norm(d))**2))
        return np.minimum(a, a + d) - r, np.maximum(a, a + d) + r
    allp = np.vstack(prism_caps(part))
    return allp.min(axis=0), allp.max(axis=0)


def _candidate_pairs(rows, indices, eps=EPS):
    """Sweep in X and reject separated intervals before any 3-D operations."""
    if not indices:
        return
    low,high=np.array([_aabb_bounds(rows[i]) for i in indices]).transpose(1,0,2)
    order=np.argsort(low[:,0],kind="stable")
    for k,i in enumerate(order):
        j=order[k+1:np.searchsorted(low[order,0],high[i,0]-eps)]
        overlap=np.minimum(high[i],high[j])-np.maximum(low[i],low[j])
        for other in j[(overlap>eps).all(1)]:
            yield tuple(sorted((indices[i],indices[other])))


def _convex_data(part):
    """Return vertices and outward half-spaces for a solid shop primitive."""
    typ, first, direction, *extra = part["shape"]
    if typ == "block":
        lo=_as_array(first); hi=lo+_as_array(direction)
        x0,y0,z0=lo; x1,y1,z1=hi
        vertices=np.array([(x,y,z) for x in (x0,x1) for y in (y0,y1)
                           for z in (z0,z1)],dtype=float)
        faces=((0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),
               (0,2,6,4),(1,5,7,3))
    elif typ == "prism":
        base=_as_array(first); d=_as_array(direction)
        vertices=np.vstack(prism_caps(part))
        n=len(base); faces=(tuple(range(n)),tuple(range(n,2*n)))+tuple(
            (i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
    else:
        return None
    centre=vertices.mean(axis=0); halfspaces=[]
    for index,face in enumerate(faces):
        if index<2 and "end_planes" in part:
            anchor,n=part["end_planes"][index]
            normal=_as_array(n)/np.linalg.norm(n)
            halfspaces.append((normal,float(normal@anchor)))
            continue
        p=vertices[list(face)]
        normal=np.cross(p[1]-p[0],p[2]-p[0]); length=np.linalg.norm(normal)
        if length<=EPS: continue
        normal=normal/length; bound=float(normal@p[0])
        if normal@centre>bound:
            normal=-normal; bound=-bound
        halfspaces.append((normal,bound))
    return vertices,halfspaces


def _inside(point, halfspaces, tol=1.e-7):
    return all(float(n@point)<=b+tol for n,b in halfspaces)


def _triangulate_polygon(points):
    """Ear-clip a planar shop sheet without taking its convex hull."""
    p=np.asarray(points,dtype=float)
    normal=np.cross(p[1]-p[0],p[2]-p[0]); normal/=np.linalg.norm(normal)
    u=p[1]-p[0]; u-=normal*(normal@u); u/=np.linalg.norm(u)
    v=np.cross(normal,u)
    q=np.column_stack(((p-p[0])@u,(p-p[0])@v))
    area=sum(q[i,0]*q[(i+1)%len(q),1]-q[(i+1)%len(q),0]*q[i,1]
             for i in range(len(q)))/2.
    orient=1. if area>=0. else -1.
    remaining=list(range(len(q))); triangles=[]
    def cross2(a,b,c):
        x=q[b]-q[a]; y=q[c]-q[b]
        return float(x[0]*y[1]-x[1]*y[0])
    def inside(a,b,c,x):
        def cr(u,w): return float(u[0]*w[1]-u[1]*w[0])
        z=[cr(q[b]-q[a],q[x]-q[a]),cr(q[c]-q[b],q[x]-q[b]),
           cr(q[a]-q[c],q[x]-q[c])]
        return all(orient*t>=-1.e-9 for t in z)
    while len(remaining)>3:
        found=False
        for pos,b in enumerate(remaining):
            a=remaining[pos-1]; c=remaining[(pos+1)%len(remaining)]
            if orient*cross2(a,b,c)<=1.e-10: continue
            if any(inside(a,b,c,x) for x in remaining if x not in (a,b,c)):
                continue
            triangles.append(p[[a,b,c]]); remaining.pop(pos); found=True; break
        if not found: return [p]
    triangles.append(p[remaining])
    return triangles


def _is_convex(base):
    edges=np.roll(base,-1,axis=0)-base
    cross=np.cross(edges,np.roll(edges,-1,axis=0))
    return (cross@cross.sum(0)>=-EPS).all()


def _convex_intersection_volume(pa, pb):
    # A shop sheet may have a concave outline.  Decompose each prism into
    # disjoint triangular prisms before intersecting, preserving zero-volume
    # face contact without the false positive produced by a convex hull.
    components_a=[pa]; components_b=[pb]
    for holder,part in ((components_a,pa),(components_b,pb)):
        if part['shape'][0]=='prism':
            base=_as_array(part['shape'][1])
            holes=part["shape"][3]
            if len(holes)==1 and len(base)==len(holes[0])==4:
                # Use the physical four walls, including the inside planes.
                inner=_as_array(holes[0])
                holder[:]=[dict(part,shape=["prism",[base[i-1],base[i],inner[i],inner[i-1]],
                                             part["shape"][2],[]]) for i in range(4)]
            elif len(base)>3 and (len(base)>4 or not _is_convex(base)):
                holder[:]=[dict(part,shape=['prism',tri.tolist(),part['shape'][2],[]])
                           for tri in _triangulate_polygon(base)]
    if len(components_a)>1 or len(components_b)>1:
        return float(sum(_convex_intersection_volume(a,b) or 0.0
                         for a in components_a for b in components_b))
    aa=_convex_data(pa); bb=_convex_data(pb)
    if aa is None or bb is None:
        return None
    va,ha=aa; vb,hb=bb
    points=[]
    points.extend(p for p in va if _inside(p,hb))
    points.extend(p for p in vb if _inside(p,ha))
    def boundary_edges(data):
        verts,_=data
        typ, first, direction, *_ = pa["shape"] if data is aa else pb["shape"]
        if typ=="block":
            faces=((0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3))
        else:
            n=len(_as_array(first)); faces=(tuple(range(n)),tuple(range(n,2*n)))+tuple((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
        result=set()
        for f in faces:
            for i,j in zip(f,f[1:]+f[:1]): result.add(tuple(sorted((i,j))))
        return [(verts[i],verts[j]) for i,j in result]
    def crossings(edges,hs,other_hs):
        for x,y in edges:
            d=y-x
            for n,b in other_hs:
                den=float(n@d)
                if abs(den)<=EPS: continue
                t=(b-float(n@x))/den
                if -1.e-8<=t<=1.+1.e-8:
                    p=x+np.clip(t,0.,1.)*d
                    if _inside(p,hs) and _inside(p,other_hs): points.append(p)
    crossings(boundary_edges(aa),ha,hb)
    crossings(boundary_edges(bb),hb,ha)
    if len(points)<4: return 0.0
    unique=np.unique(np.round(np.asarray(points),9),axis=0)
    if len(unique)<4: return 0.0
    # An edge or a coplanar patch has no common volume. A failure of the
    # hull computation on a true 3-D intersection must never count as clear.
    local = unique-unique[0]
    if np.linalg.matrix_rank(local,tol=1.e-8)<3:
        return 0.
    return float(ConvexHull(local).volume)


def _pair_volume(pa, pb, depth):
    overlap = _aabb_overlap(pa, pb)
    if np.any(overlap <= EPS):
        return 0.0
    # Concave profiles cannot be treated as a convex box around the rail.
    # None of the mounting holes projects into the running interface.
    for plate,track in ((pa,pb),(pb,pa)):
        if plate.get("kind") in ("anti_derail_hook","wind_lock_clamp") and \
                track.get("group","").startswith("10_") and track["shape"][0]=="block":
            from ..mfg.safety_modules import _boxes
            lo,hi=_aabb_bounds(track)
            return float(sum(np.prod(np.maximum(0.,np.minimum(b,hi)-np.maximum(a,lo)))
                             for a,b in _boxes(plate,_aabb_bounds(plate))))
    # Account for the explicit cylindrical voids carried by the shop rows.
    # This is required for insulated deck bearings and keeps a sleeve seated
    # in its bored hole from being reported as a solid intersection.
    def round_spec(part):
        if part['shape'][0]!='round': return None
        a=np.asarray(part['shape'][1],float); d=np.asarray(part['shape'][2],float)
        L=np.linalg.norm(d)
        return a,d/L,L,float(part['shape'][3]),float(part['shape'][4] if len(part['shape'])>4 else 0.)
    ra,rb=round_spec(pa),round_spec(pb)
    if ra and rb and np.linalg.norm(np.cross(ra[1],rb[1]))<1.e-8:
        axis=ra[1]
        qa,qb=[sorted((r[0]@axis,(r[0]+r[1]*r[2])@axis)) for r in (ra,rb)]
        lo=max(qa[0],qb[0]); hi=min(qa[1],qb[1])
        if hi<=lo: return 0.0
        centre_delta=(rb[0]-ra[0])-axis*((rb[0]-ra[0])@axis)
        if np.linalg.norm(centre_delta)<=1.e-7:
            inner=max(ra[4],rb[4]); outer=min(ra[3],rb[3])
            return max(0.0,(hi-lo)*math.pi*max(0.,outer*outer-inner*inner))
    for pipe,other in ((pa,pb),(pb,pa)):
        ro=round_spec(other)
        if not ro: continue
        axis=ro[1]
        if pipe['shape'][0] in ('block','prism'):
            vertices, faces = _convex_data(pipe)
            for normal,_ in faces:
                ext = ro[3]*math.sqrt(max(0.,1.-(axis@normal)**2))
                ends = sorted([ro[0]@normal,(ro[0]+ro[2]*axis)@normal])
                if ends[0]-ext >= max(vertices@normal)-EPS or ends[1]+ext <= min(vertices@normal)+EPS:
                    return 0.
            for axis_id,key in enumerate(("bores","vertical_bores","longitudinal_bores")):
                for bore in pipe.get(key,()):
                    centre=np.asarray(bore[:3],float)
                    bdir=np.eye(3)[axis_id]
                    if np.linalg.norm(np.cross(axis,bdir))>EPS:
                        continue
                    delta=ro[0]-centre
                    radial=np.linalg.norm(delta-axis*(delta@axis))
                    lo,hi=_aabb_bounds(pipe)
                    if (radial+ro[3]<=float(bore[4])+EPS and
                        centre[axis_id]<=lo[axis_id]+EPS and
                        centre[axis_id]+bore[3]>=hi[axis_id]-EPS):
                        return 0.0
    if _convex_separate(pa,pb):
        return 0.
    exact=_convex_intersection_volume(pa,pb)
    if exact is not None:
        return exact
    # Round primitives are retained as a conservative broad-phase result.
    return float(np.prod(overlap))


def check(parts, bridge=None, obstacles=(), eps=EPS):
    """Return a serialisable L2 report for vehicle and bridge envelopes."""
    rows = [p if "shape" in p else dict(p,shape=p["cut_geometry"])
            for p in (parts or ())]
    entries = []
    internal = 0.0
    active = [i for i, p in enumerate(rows)
              if not p.get("group", "").startswith(("10", "11"))]
    refs = list(obstacles or ()) + list(_bridge_parts(bridge) if bridge else ())
    if not refs:
        refs = [p for p in rows if p.get("group","").startswith("11")]
    tracks = [p for p in rows if p.get("group","").startswith("10_")]
    if tracks and any(p.get("rail_fixed") for p in rows):
        from ..mfg.bridge_reference import rail_blocks
        refs.extend(rail_blocks(tracks))
    candidates = [rows[i] for i in active]+refs
    for i,j in _candidate_pairs(candidates,list(range(len(candidates))),eps):
        if i>=len(active):
            continue
        a,b=candidates[i],candidates[j]
        volume = _pair_volume(a,b,0.)
        if volume <= eps:
            continue
        scope="internal" if j<len(active) else "bridge"
        if scope=="internal":
            internal += volume
        entries.append(dict(scope=scope,first=a.get("id"),second=b.get("id"),
                            first_kind=a.get("kind"),second_kind=b.get("kind"),
                            volume_mm3=volume,penetration_mm=float(min(_aabb_overlap(a,b)))))
    bridge_volume = float(sum(x["volume_mm3"] for x in entries if x["scope"] == "bridge"))
    return dict(engineering_release=False, algorithm="sweep+trimmed-halfspaces",
                internal_mm3=float(internal), bridge_mm3=bridge_volume,
                clash_count=len(entries), clashes=entries,
                intentional_contact_pairs=0,
                pass_=not entries, zero_clash=not entries)


def _bridge_parts(bridge):
    if isinstance(bridge, dict):
        return bridge.get("parts", ())
    return getattr(bridge, "parts", ())


def f06_proof(*, include_native=True):
    """Audit the actual fabricated F06 vehicle before and after the tower fix."""
    from .graph_dsl import level3_fleet, fabricate, cad
    import json
    spec=next(x for x in level3_fleet() if x.name=='M1_L3_F06_ZERO_CLASH')
    before_spec=replace(spec,clash_clear_tower=False)
    _,before_manifest=fabricate(before_spec)
    _,after_manifest=fabricate(spec)
    before=check(before_manifest['parts'])
    after=check(after_manifest['parts'])
    native=None
    if include_native:
        cad_folder,_,_=cad(spec,False)
        l3=json.loads((cad_folder/'occt.json').read_bytes())
        links=json.loads((cad_folder/'contacts.json').read_bytes())
        native=dict(internal_mm3=l3['internal_mm3'],bridge_mm3=l3['bridge_mm3'],
                    components=len(links['sizes']),solids=l3['solids'])
    def conflict_rows(report):
        return [x for x in report['clashes']
                if 'ring tie' in (x['first_kind'],x['second_kind']) and
                x['first_kind']!=x['second_kind']]
    before_rows=conflict_rows(before)
    before_parts=before_manifest['parts']
    after_parts=after_manifest['parts']
    required_kinds={'root chord','portal leg','portal stay','ring tie',
                    'landing return','P17 seat','P16 grate bearing'}
    observed_kinds={p.get('kind') for p in before_parts}
    if (not before_parts or not after_parts or len(before_parts)!=len(after_parts)
            or any(not isinstance(p,dict) or not p.get('shape') for p in before_parts)
            or not required_kinds <= observed_kinds):
        raise ValueError('F06 fabricated part inventory')
    if not before_rows:
        raise ValueError('F06 pre-fix tower clash missing')
    if after['clash_count'] or after['internal_mm3']!=0.0:
        raise ValueError('F06 post-fix L2 clash')
    return dict(family='F06',ring_tie=before_rows[0]['first']
                if before_rows[0]['first_kind']=='ring tie' else before_rows[0]['second'],
                before=before,after=after,clear_tower=True,
                parts_before=len(before_manifest['parts']),
                parts_after=len(after_manifest['parts']),
                source_rows=[x['volume_mm3'] for x in before_rows],
                l3=native,
                engineering_release=False)


def clash_guard(parts, bridge=None, obstacles=(), eps=EPS):
    return check(parts, bridge, obstacles, eps)


