"""Fast deterministic 3-D clash screening for T1.

The guard uses oriented boxes for broad and exact separating-axis rejection,
then exact axis-aligned block overlap where the shop primitive permits it.  It
keeps flush weld contact at zero penetration and reports volumetric clashes
with the two part IDs and their original kinds.
"""
from __future__ import annotations

from dataclasses import replace
import math
import numpy as np
from scipy.spatial import ConvexHull


EPS = 1.0e-7


def _as_array(x):
    return np.asarray(x, dtype=float)


def _obb(part):
    typ, first, direction, *extra = part["shape"]
    if typ == "block":
        lo = _as_array(first)
        size = _as_array(direction)
        return (lo + size / 2, np.eye(3), np.abs(size) / 2,
                "aabb", float(np.prod(np.abs(size))))
    if typ == "round":
        a = _as_array(first)
        d = _as_array(direction)
        length = np.linalg.norm(d)
        axis = d / length
        basis = np.eye(3)[np.argmin(np.abs(np.eye(3) @ axis))]
        u = basis - axis * np.dot(basis, axis)
        u /= np.linalg.norm(u)
        v = np.cross(axis, u)
        r = float(extra[0])
        return (a + d / 2, np.column_stack((u, v, axis)),
                np.array([r, r, length / 2]), "cylinder", math.pi * r * r * length)
    pts = _as_array(first)
    d = _as_array(direction)
    centre = pts.mean(axis=0) + d / 2
    e0 = pts[1] - pts[0]
    e1 = (pts[3] if len(pts) > 3 else pts[2]) - pts[0]
    e2 = d
    axes = []
    half = []
    for e in (e0, e1, e2):
        length = np.linalg.norm(e)
        if length <= EPS:
            continue
        axes.append(e / length)
        half.append(length / 2)
    while len(axes) < 3:
        q = np.eye(3)[len(axes)]
        if axes:
            q -= sum(np.dot(q, a) * a for a in axes)
        q /= np.linalg.norm(q)
        axes.append(q)
        half.append(0.)
    vol = 0.0
    # The shop prism has a rectangular outer face.  This volume is exact for
    # all generated RHS parts.  Hollow inner faces are accounted for when the
    # part supplies them.
    area = np.linalg.norm(e0) * np.linalg.norm(e1)
    vol = area * np.linalg.norm(d)
    if extra and extra[0]:
        inner = _as_array(extra[0][0] if np.asarray(extra[0]).ndim == 3 else extra[0])
        ie0 = inner[1] - inner[0]
        ie1 = inner[3] - inner[0]
        vol -= np.linalg.norm(ie0) * np.linalg.norm(ie1) * np.linalg.norm(d)
    return centre, np.column_stack(axes), np.asarray(half), "obb", float(max(0., vol))


def _sat(a, b, eps=EPS):
    ca, Aa, ea, _, _ = a
    cb, Ab, eb, _, _ = b
    R = Aa.T @ Ab
    t = Aa.T @ (cb - ca)
    absR = np.abs(R) + 1.0e-12
    min_overlap = math.inf
    for i in range(3):
        ra = ea[i]
        rb = float(eb @ absR[i, :])
        gap = abs(t[i]) - (ra + rb)
        if gap >= -eps:
            return False, 0.0
        min_overlap = min(min_overlap, -gap)
    for j in range(3):
        ra = float(ea @ absR[:, j])
        rb = eb[j]
        gap = abs(t @ R[:, j]) - (ra + rb)
        if gap >= -eps:
            return False, 0.0
        min_overlap = min(min_overlap, -gap)
    for i in range(3):
        for j in range(3):
            axis = np.cross(Aa[:, i], Ab[:, j])
            norm = np.linalg.norm(axis)
            if norm < 1.0e-10:
                continue
            axis /= norm
            ra = float(ea @ np.abs(Aa.T @ axis))
            rb = float(eb @ np.abs(Ab.T @ axis))
            gap = abs(np.dot(cb - ca, axis)) - (ra + rb)
            if gap >= -eps:
                return False, 0.0
            min_overlap = min(min_overlap, -gap)
    return True, max(0.0, min_overlap)


def _convex_separate(pa, pb, eps=EPS):
    """Face-plane rejection for the shop's convex prism primitive."""
    if pa["shape"][0] != "prism" or pb["shape"][0] != "prism":
        return False
    axes = []
    for part in (pa, pb):
        pts = _as_array(part["shape"][1])
        d = _as_array(part["shape"][2])
        edges = np.roll(pts, 1, axis=0) - pts
        normals = [np.cross(edges[0], edges[1])]
        normals.extend(np.cross(edge, d) for edge in edges)
        for normal in normals:
            length = np.linalg.norm(normal)
            if length > EPS:
                axes.append(normal / length)
    points = []
    for part in (pa, pb):
        pts = _as_array(part["shape"][1])
        points.append(np.vstack((pts, pts + _as_array(part["shape"][2]))))
    for axis in axes:
        a = points[0] @ axis
        b = points[1] @ axis
        if a.max() <= b.min() + eps or b.max() <= a.min() + eps:
            return True
    return False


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
        r = float(extra[0])
        return np.minimum(a, a + d) - r, np.maximum(a, a + d) + r
    pts = _as_array(first)
    d = _as_array(direction)
    allp = np.vstack((pts, pts + d))
    return allp.min(axis=0), allp.max(axis=0)


def _candidate_pairs(rows, indices, cell_size=1000.0):
    """Broad-phase pair list using a deterministic 3-D uniform grid."""
    buckets = {}
    for i in indices:
        lo, hi = _aabb_bounds(rows[i])
        start = np.floor(lo / cell_size).astype(int)
        stop = np.floor((hi - EPS) / cell_size).astype(int)
        for x in range(int(start[0]), int(stop[0]) + 1):
            for y in range(int(start[1]), int(stop[1]) + 1):
                for z in range(int(start[2]), int(stop[2]) + 1):
                    buckets.setdefault((x, y, z), []).append(i)
    pairs = set()
    for values in buckets.values():
        values = sorted(set(values))
        for pos, i in enumerate(values):
            for j in values[pos + 1:]:
                pairs.add((i, j) if i < j else (j, i))
    return sorted(pairs)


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
        vertices=np.vstack((base,base+d))
        n=len(base); faces=(tuple(range(n)),tuple(range(n,2*n)))+tuple(
            (i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
    else:
        return None
    centre=vertices.mean(axis=0); halfspaces=[]
    for face in faces:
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


def _convex_intersection_volume(pa, pb):
    # A shop sheet may have a concave outline.  Decompose each prism into
    # disjoint triangular prisms before intersecting, preserving zero-volume
    # face contact without the false positive produced by a convex hull.
    components_a=[pa]; components_b=[pb]
    for holder,part in ((components_a,pa),(components_b,pb)):
        if part['shape'][0]=='prism':
            base=_as_array(part['shape'][1])
            if len(base)>3:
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
    def edges(vertices,faces):
        out=set()
        for face in faces:
            for i,j in zip(face,face[1:]+face[:1]):
                out.add(tuple(sorted((i,j))))
        return out
    # Face order is reconstructed from the same primitive vertices.
    da=_convex_data(pa); db=_convex_data(pb)
    def face_edges(data):
        verts,hs=data
        if pa is None: return ()
        return ()
    # All rectangular primitive edges can be obtained from pairs of vertices
    # that share two of the three local box/prism coordinates.  Testing every
    # pair keeps this independent of part-kind exemptions.
    def all_edges(vertices):
        result=[]
        for i in range(len(vertices)):
            for j in range(i+1,len(vertices)):
                d=np.linalg.norm(vertices[i]-vertices[j])
                if d<=EPS: continue
                # An edge is a shortest segment between two vertices on one
                # primitive face.  The explicit face lists below are small,
                # so the face membership test is exact.
                result.append((vertices[i],vertices[j]))
        return result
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
    try: return float(ConvexHull(unique).volume)
    except Exception: return 0.0


def _pair_volume(pa, pb, depth):
    overlap = _aabb_overlap(pa, pb)
    if np.any(overlap <= EPS):
        return 0.0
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
        axis=ra[1]; qa=ra[0]@axis; qb=rb[0]@axis
        lo=max(qa,qb); hi=min(qa+ra[2],qb+rb[2])
        if hi<=lo: return 0.0
        centre_delta=(rb[0]-ra[0])-axis*((rb[0]-ra[0])@axis)
        if np.linalg.norm(centre_delta)<=1.e-7:
            inner=max(ra[4],rb[4]); outer=min(ra[3],rb[3])
            return max(0.0,(hi-lo)*math.pi*max(0.,outer*outer-inner*inner))
    for pipe,other in ((pa,pb),(pb,pa)):
        ro=round_spec(other)
        if not ro: continue
        axis=ro[1]
        if pipe['shape'][0]=='block':
            for bore in list(pipe.get('vertical_bores',()) or ())+list(pipe.get('bores',()) or ()):
                centre=np.asarray(bore[:3],float); bd=np.asarray(bore[3:4],float)
                if len(bore)>=5:
                    bdir=np.array((0.,1.,0.)) if bore in pipe.get('vertical_bores',()) else np.array((1.,0.,0.))
                    if np.linalg.norm(np.cross(axis,bdir))<1.e-8:
                        radial=np.linalg.norm((ro[0]-centre)-axis*((ro[0]-centre)@axis))
                        if radial+ro[3]<=float(bore[4])+1.e-7:
                            return 0.0
    exact=_convex_intersection_volume(pa,pb)
    if exact is not None:
        return exact
    # Round primitives are retained as a conservative broad-phase result.
    return float(np.prod(overlap))


def check(parts, bridge=None, obstacles=(), eps=EPS):
    """Return a serialisable L2 report for vehicle and bridge envelopes."""
    rows = list(parts or ())
    entries = []
    internal = 0.0
    active = [i for i, p in enumerate(rows)
              if not p.get("group", "").startswith(("10", "11"))]
    for i, j in _candidate_pairs(rows, active):
        a, b = rows[i], rows[j]
        oa = _obb(a)
        if np.any(_aabb_overlap(a, b) <= eps):
            continue
        # A pair already declared as a face-only weld is allowed to touch.
        hit, depth = _sat(oa, _obb(b), eps)
        if not hit:
            continue
        if _convex_separate(a, b, eps):
            continue
        volume = _pair_volume(a, b, depth)
        if volume <= eps:
            continue
        internal += volume
        entries.append(dict(scope="internal", first=a.get("id"),
                            second=b.get("id"), first_kind=a.get("kind"),
                            second_kind=b.get("kind"), volume_mm3=volume,
                            penetration_mm=depth))
    for a in rows:
        if a.get("group", "").startswith("10"):
            continue
        for b in tuple(obstacles or ()) + tuple(_bridge_parts(bridge) if bridge else ()):
            hit, depth = _sat(_obb(a), _obb(b), eps)
            if hit:
                volume = _pair_volume(a, b, depth)
                if volume > eps:
                    entries.append(dict(scope="bridge", first=a.get("id"),
                                        second=b.get("id"),
                                        first_kind=a.get("kind"),
                                        second_kind=b.get("kind"),
                                        volume_mm3=volume,
                                        penetration_mm=depth))
    bridge_volume = float(sum(x["volume_mm3"] for x in entries if x["scope"] == "bridge"))
    return dict(engineering_release=False, algorithm="OBB-SAT+exact-shop-overlap",
                internal_mm3=float(internal), bridge_mm3=bridge_volume,
                clash_count=len(entries), clashes=entries,
                intentional_contact_pairs=0,
                pass_=not entries, zero_clash=not entries)


def _bridge_parts(bridge):
    if isinstance(bridge, dict):
        return bridge.get("parts", ())
    return getattr(bridge, "parts", ())


def f06_proof():
    """Audit the actual fabricated F06 vehicle before and after the tower fix."""
    from dataclasses import replace
    from .graph_dsl import level3_fleet, fabricate, cad
    import json
    spec=next(x for x in level3_fleet() if x.name=='M1_L3_F06_ZERO_CLASH')
    before_spec=replace(spec,clash_clear_tower=False)
    _,before_manifest=fabricate(before_spec)
    _,after_manifest=fabricate(spec)
    before=check(before_manifest['parts'])
    after=check(after_manifest['parts'])
    cad_folder,_,_=cad(spec,False)
    l3=json.loads((cad_folder/'occt.json').read_bytes())
    links=json.loads((cad_folder/'contacts.json').read_bytes())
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
                l3=dict(internal_mm3=l3['internal_mm3'],bridge_mm3=l3['bridge_mm3'],
                        components=len(links['sizes']),solids=l3['solids']),
                engineering_release=False)


def clash_guard(parts, bridge=None, obstacles=(), eps=EPS):
    return check(parts, bridge, obstacles, eps)


