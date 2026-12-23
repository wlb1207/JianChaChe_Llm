# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "manifold3d==3.3.2"]
# ///
"""Isolated OCCT modeller. No import of this module from the solver environment."""
from __future__ import annotations

import gzip
import hashlib
from importlib.metadata import version
import json
import math
import re
from pathlib import Path
import sys

import cadquery as cq
import manifold3d as mf
import numpy as np
import OCP
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_Writer

V = cq.Vector
PALETTE = ('#C2CDD8',) * 10 + ('#E8EBEE',)
CATEGORIES = dict(upper_chord=1, lower_chord=2, vertical_web=3, diag_web=4, k_brace=5,
                  x_brace=5, portal_frame=6, tower=7, transverse_tie=8, guardrail=9,
                  plate=10, p17=10, bridge=11)


def check(ok, why):
    if not ok:
        raise ValueError(why)


def packed(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(',', ':')).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def bounds(points):
    a = np.asarray(points, dtype=float)
    return np.r_[a.min(axis=0), a.max(axis=0)].tolist()


def bbox(shape):
    b = shape.BoundingBox()
    return [b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax]


def prism(points, vec, holes=()):
    def wire(pts):
        return cq.Wire.makePolygon([V(*p) for p in pts], close=True)
    return cq.Solid.extrudeLinear(wire(points), [wire(p) for p in holes], V(*vec))


def stair_treads(sk, pts, body):
    """A separate 4 mm folded tread per pitch. Rising foot bears on the ramp."""
    t, width = 4., 760.
    totals = {}
    for side, sense in (('left',-1),('right',1)):
        deck = [pts[i] for p in sk['plates'] if p['zone']==side for i in p['corner_node_ids']]
        base = max((pt for pt in deck if abs(pt[1]-sk['layout']['walkway_y_mm'])<1.e-6),
                   key=lambda pt:sense*pt[0])
        tip = max(deck,key=lambda pt:pt[1])
        run = sense*(tip[0]-base[0])
        n = math.ceil(run/270.)
        pitch, rise = run/n, (tip[1]-base[1])/n
        check(240.<pitch<=270 and 140.<rise<200.,'ramp dimension outside preview range')
        totals[side] = dict(count=n, pitch_mm=pitch, rise_mm=rise, width_mm=width, t_mm=t)
        for j in range(n):
            x,y = base[0]+sense*pitch*j, base[1]+rise*j
            profile = [(0.,0.),(t,t*rise/pitch),(t,rise),(pitch,rise),(pitch,rise+t),(0.,rise+t)]
            face = np.array([[x+sense*u,y+v,-width/2] for u,v in profile])
            vec = np.array([0.,0.,width])
            shape = prism(face,vec)
            body.append((dict(name=f'P17_{side}_{j+1:02}',group='p17',zone=side,
                              material=sk['design']['materials']['plate'],support=False,
                              expected_bbox=bounds(np.vstack([face,face+vec])),
                              volume=width*t*(pitch+rise-.5*t*rise/pitch)),shape))
    return totals


def build(sk):
    pts = {p['id']: np.array([p[k+'_mm'] for k in 'xyz']) for p in sk['nodes']}
    plane = {p["x_mm"] for p in sk["supports"]}
    pins = {p['node_id'] for p in sk['supports']}
    body, bridge = [], []
    for m in sk['members']:
        a, b = pts[m['ni']], pts[m['nj']]
        vec = b-a
        axis = vec / np.linalg.norm(vec)
        # BEAM188 default section y in global XY (Y for vertical-to-XY).
        ey = np.array([-axis[1], axis[0], 0.])
        ey = ey/np.linalg.norm(ey) if np.linalg.norm(ey) > 1.e-8 else np.array([0.,1.,0.])
        ez = np.cross(axis, ey)
        w, h, t = (m['section_'+x+'_mm'] for x in 'bht')
        def corners(offset):
            return np.array([a+i*(h/2-offset)*ey+j*(w/2-offset)*ez
                             for i,j in [(-1,-1),(1,-1),(1,1),(-1,1)]])
        outer, inner = corners(0), corners(t)
        shape = prism(outer, vec, [inner])
        volume = float((w*h-(w-2*t)*(h-2*t))*np.linalg.norm(vec))
        info = dict(name='M%04d_' % m['id']+m['group'], group=m['group'], zone=m['zone'],
                    interface=bool(m['group']=='portal_frame' and a[0]==b[0] and a[0] in plane
                                   and max(a[1],b[1])>=-110.),
                    material=m['material'], support=bool({m['ni'],m['nj']}&pins),
                    expected_bbox=bounds(np.vstack((outer,outer+vec))), volume=volume)
        body.append((info, shape))
    for p in sk['plates']:
        edges = np.asarray([pts[i] for i in p['corner_node_ids']])
        a,b,c,d = edges
        normal = np.cross(b-a,d-a)
        vec = normal / np.linalg.norm(normal) * p['thickness_mm']
        check(vec[1]>0, "deck top normal")
        start = edges-vec
        shape = prism(start,vec)
        body.append((dict(name='P%04d_' % p['id']+p['zone'], group='plate', zone=p['zone'],
                          material=p['material'], support=False,
                          expected_bbox=bounds(np.vstack([start,start+vec])),
                          volume=float(np.linalg.norm(normal)*p['thickness_mm'])),shape))
    stairs = stair_treads(sk,pts,body)
    section = sk['bridge_section_envelope']
    zmax = max(max(abs(i['expected_bbox'][k]) for k in (2,5)) for i,_ in body) + 500
    for j, c in enumerate(section['contours']+section['obstacles'],1):
        edges = np.array([[x,y,-zmax] for x,y in c['vertices']],float)
        vec = np.array([0.,0.,zmax*2])
        shape = prism(edges,vec)
        bridge.append((dict(name=f'B{j:02d}_bridge', group='bridge', zone=c['id'],
                            support=False, expected_bbox=bounds(np.vstack([edges,edges+vec])),
                            volume=shape.Volume()),shape))
    for info,_ in body+bridge:
        # The mother series has real X bracing on the shoulder bottom plane.
        info["component"] = (5 if info["zone"]=="plan_x" and sk["design"]["topology"]=="standard"
                             else CATEGORIES[info["group"]])
    return body, bridge, bounds(list(pts.values())), stairs


def export_step(folder, name, pieces, groups):
    assembly = cq.Assembly(name=Path(name).stem)
    ordered, manifest = [], []
    for idx, group in enumerate(groups,1):
        items = [(i,s) for i,s in pieces if i['component']==idx]
        check(items and all(isinstance(s,cq.Solid) for _,s in items),'empty or non-solid '+group)
        ordered.extend(items)
        compound = cq.Compound.makeCompound([solid for _,solid in items])
        rgb = bytes.fromhex(PALETTE[idx-1][1:])
        assembly.add(compound, name=group, color=cq.Color(*(c/255 for c in rgb)))
        manifest.append(dict(name=group, color=PALETTE[idx-1], solids=len(items)))
    check(len(ordered)==len(pieces),'missing STEP group')
    STEPControl_Writer()  # initialize the OCCT STEP parameter registry
    check(Interface_Static.SetCVal_s('write.step.schema','AP214IS'), 'AP214 selection')
    raw = folder.parent / ('raw_'+name)
    assembly.export(str(raw), 'STEP', mode='default', write_pcurves=False)
    original = raw.read_bytes()
    start = original.index(b'FILE_DESCRIPTION(')
    end = original.index(b'FILE_NAME(', start)
    data = (original[:start] + b"FILE_DESCRIPTION(('Step 2C | engineering_release: false'),'2;1');\n"
            + original[end:])
    # Give each B-Rep a searchable ASCII body name without introducing more
    # PRODUCTs or subassemblies. Import and compare all labelled solids below.
    labels = iter(i['name'].encode('ascii') for i,_ in ordered)
    data,changes = re.subn(rb"MANIFOLD_SOLID_BREP\(\s*''",
                           lambda _: b"MANIFOLD_SOLID_BREP('"+next(labels)+b"'",data)
    check(changes==len(ordered),'incomplete STEP body labelling')
    check(data.startswith(b'ISO-10303-21;') and b'AUTOMOTIVE_DESIGN' in data[:1024]
          and data.rstrip().endswith(b'END-ISO-10303-21;')
          and b'NEXT_ASSEMBLY_USAGE_OCCURRENCE' in data, 'AP214 assembly header')
    with (folder/name).open('xb') as f:
        f.write(data)
    check(len(groups)==data.count(b'NEXT_ASSEMBLY_USAGE_OCCURRENCE')<=11
          and data.count(b'MANIFOLD_SOLID_BREP')==data.count(b'CLOSED_SHELL')==len(ordered)
          and b'FACETED_BREP' not in data, 'AP214 group or solid count')
    # All independent hollow solids remain in the same per-function part.
    check(data.count(b'STYLED_ITEM(')==len(ordered) and data.count(b'COLOUR_RGB(')==len(set(PALETTE[:len(groups)]))
          and data.count(b'PRODUCT(')==len(groups)+1,'unexpected colour or product graph')
    return data, ordered, manifest


def product_readback(path, expected):
    """Use the document reader as well as importStep, checking colour and hierarchy."""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.XCAFDoc import XCAFDoc_DocumentTool as XD, XCAFDoc_ShapeTool as XS, XCAFDoc_ColorType
    from OCP.TDF import TDF_LabelSequence, TDF_Label
    from OCP.TDataStd import TDataStd_Name
    from OCP.Quantity import Quantity_Color
    from OCP.IFSelect import IFSelect_RetDone
    doc = TDocStd_Document(TCollection_ExtendedString('BinXCAF'))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    check(reader.ReadFile(str(path))==IFSelect_RetDone and reader.Transfer(doc),'XCAF STEP read')
    tool = XD.ShapeTool_s(doc.Main())
    color = XD.ColorTool_s(doc.Main())
    free, children = TDF_LabelSequence(), TDF_LabelSequence()
    tool.GetFreeShapes(free)
    check(free.Length()==1,'multiple free products')
    root = free.Value(1)
    check(XS.IsAssembly_s(root) and color.IsVisible_s(root) and XS.GetComponents_s(root,children,False)
          and children.Length()==len(expected),'XCAF product root or count')
    def channel(x):
        return round(255*(12.92*x if x<=.0031308 else 1.055*x**(1/2.4)-.055))
    for i,item in enumerate(expected,1):
        occurrence, child, name = children.Value(i),TDF_Label(),TDataStd_Name()
        check(XS.GetReferredShape_s(occurrence,child) and not XS.IsAssembly_s(child)
              and color.IsVisible_s(occurrence) and color.IsVisible_s(child)
              and child.FindAttribute(TDataStd_Name.GetID_s(),name)
              and name.Get().ToExtString()==item['name'],'XCAF nested, missing or hidden part')
        solids = cq.Shape.cast(XS.GetShape_s(child)).Solids()
        check(len(solids)==item['solids'],'XCAF body count')
        for solid in solids:
            rgb = Quantity_Color()
            check(color.GetColor(solid.wrapped,XCAFDoc_ColorType.XCAFDoc_ColorSurf,rgb),
                  'missing surface colour')
            seen = '#'+bytes(channel(v) for v in (rgb.Red(),rgb.Green(),rgb.Blue())).hex().upper()
            check(seen==item['color'],'wrong STEP colour')
        item.update(xcaf_visible=True,xcaf_bodies=len(solids),xcaf_color=seen)
    return dict(free_roots=1,top_level=children.Length(),nested_assemblies=0,
                visible_components=len(expected),engineering_release=False)


def readback(folder, name, pieces):
    result = cq.importers.importStep(str(folder/name))
    solids = result.solids().vals()
    check(len(solids) == len(pieces), 'unexpected solid count')
    ordered, errors, vehicle = [], [], []
    for solid, (i, _) in zip(solids, pieces, strict=True):
        check(solid.isValid() and solid.ShapeType()=='Solid', 'invalid STEP solid '+i['name'])
        actual = bbox(solid)
        errors.append(max(abs(a-b) for a,b in zip(actual,i['expected_bbox'])))
        vol = solid.Volume()
        check(max(errors)<1e-4 and math.isclose(vol,i['volume'],rel_tol=2.e-8),
              f"topology or STEP order drift {i['name']} {actual} {i['expected_bbox']} {vol}")
        if i['group']!='bridge':
            vehicle.append(actual)
        ordered.append((i,solid))
    check(len(vehicle)>0,'empty vehicle')
    ve = bounds(np.r_[np.array(vehicle)[:,:3],np.array(vehicle)[:,3:]])
    return ordered, ve, max(errors)


def geometry(info, shape):
    # Every side face is planar. Preserve hollow caps and all inner faces.
    check(all(f.geomType()=='PLANE' for f in shape.Faces()), 'non-planar STEP face')
    xyz, tri = shape.tessellate(0.01, 0.1)
    point_map, nodes, idx = {}, [], []
    for pt in xyz:
        q = tuple(round(v,8) for v in pt.toTuple())
        if q not in point_map:
            point_map[q] = len(nodes)
            nodes.append(q)
        idx.append(point_map[q])
    triangles = [[idx[i] for i in t] for t in tri]
    return dict(component=info['component'],interface=info.get('interface',False),
                name=info['name'],group=info['group'],zone=info['zone'],support=info['support'],
                xyz=nodes,triangles=triangles,volume_mm3=shape.Volume())


def net_volume(pieces):
    # Auxiliary polyhedral union for the takeoff only. All collision/distance
    # measurements below are made on the re-imported analytic B-Reps in OCCT.
    bodies = []
    for p in pieces:
        obj = mf.Manifold(mf.Mesh64(np.asarray(p['xyz'],dtype=np.float64),
                                    np.asarray(p['triangles'],dtype=np.uint64)))
        check(obj.status()==mf.Error.NoError
              and math.isclose(obj.volume(),p['volume_mm3'],rel_tol=5.e-8), 'non-watertight mesh')
        bodies.append(obj)
    union = mf.Manifold.batch_boolean(bodies,mf.OpType.Add)
    check(union.status()==mf.Error.NoError and union.volume()>0, 'polyhedral union failed')
    return union.volume()


def audit_pair(shape, ref):
    ds = BRepExtrema_DistShapeShape(shape.wrapped,ref.wrapped)
    check(ds.IsDone() and ds.NbSolution()>0, 'OCCT clearance failure')
    op = BRepAlgoAPI_Common(shape.wrapped,ref.wrapped)
    check(op.IsDone(), 'OCCT common failed')
    common = cq.Shape.cast(op.Shape())
    volume = math.fsum(x.Volume() for x in common.Solids())
    def xyz(p):
        return [p.X(),p.Y(),p.Z()]
    return ds.Value(),volume,[xyz(ds.PointOnShape1(1)),xyz(ds.PointOnShape2(1))]


def closest(rows):
    row = min(rows,key=lambda r:r['distance_mm'])
    return dict(name=row['name'], distance_mm=row['distance_mm'],points_mm=row['points_mm'])


def inspect(spec, folder, name, key, body, bridge, nodes, stairs, net):
    combined = 'with_bridge' in name
    pieces = body+bridge if combined else body
    groups = spec['groups'][:10+int(combined)]
    data, grouped, components = export_step(folder,name,pieces,groups)
    xcaf = product_readback(folder/name,components)
    reread, vehicle_box, max_err = readback(folder,name,grouped)
    by_name = {i['name']:(i,s) for i,s in reread}
    ordered = [by_name[i['name']] for i,_ in pieces]
    check(len(by_name)==len(pieces),'duplicate source body name')
    n = len(body)
    references = ordered[n:] if combined else bridge
    records = [geometry(i,s) for i,s in ordered]
    for (_,solid),record in zip(ordered[:n],records[:n],strict=True):
        comparisons = [audit_pair(solid,ref) for _,ref in references]
        dist, _, pts = min(comparisons,key=lambda r:r[0])
        record.update(distance_mm=dist, points_mm=pts, intersection_mm3=math.fsum(t[1] for t in comparisons))
    vehicle = records[:n]
    outside = [r for r in vehicle if not r['support']]
    free = [r for r in vehicle if not r['interface']]
    crossing = [r for r in vehicle if r['group']!='portal_frame']
    extra = math.fsum(r['volume_mm3']*spec['density'][i['material']]*1e-9
                      for r,(i,_) in zip(vehicle,body,strict=True) if r['group']=='p17')
    gross = math.fsum(r['volume_mm3'] for r in vehicle)
    mass = math.fsum(r['volume_mm3']*spec['density'][i['material']]*1e-9
                     for r,(i,_) in zip(vehicle,body,strict=True))
    check(len({i['material'] for i,_ in body})==1, 'mixed materials require joint attribution')
    if net is None:
        net = net_volume(vehicle)
    inv = spec['sources'][key]
    min_d = closest(vehicle)['distance_mm']
    group = {}
    for g in sorted({r['group'] for r in vehicle}):
        subset = [r for r in vehicle if r['group']==g]
        group[g] = dict(count=len(subset),closest=closest(subset),
                        intersection_mm3=math.fsum(r['intersection_mm3'] for r in subset))
    check(max(abs(a-b) for a,b in zip(vehicle_box[2::3],[-675,675]))<1.e-5,'vehicle width drift')
    check(closest(free)['distance_mm']>=150. and closest(crossing)['distance_mm']>=150.,
          f'non-interface clearance {closest(free)} {closest(crossing)}')
    check(abs(mass-extra-inv['structural_kg'])<1.e-5,'member, plate or stair mass drift')
    row = dict(xcaf=xcaf,components=components, component_count=len(components),p17=stairs,
               colour_rgb_count=data.count(b'COLOUR_RGB('),
               skeleton_gross_mass_kg=mass-extra,p17_increment_kg=extra,
               skeleton_mass_error_kg=mass-extra-inv['structural_kg'],
               non_interface_closest=closest(free), crossing_pass=True,
               solid_format='MANIFOLD_SOLID_BREP',faceted_count=0,write_pcurves=False,
               interface=[r['name'] for r in vehicle if r['interface']],
               bytes=len(data),sha256=sha(data),schema='ISO 10303-21 / AP214IS AUTOMOTIVE_DESIGN',
               skeleton_sha256=inv['skeleton_sha256'], valid_count=len(records),solid_count=len(records),
               group_audit=group, node_bbox_mm=nodes,vehicle_bbox_mm=vehicle_box,
               overall_bbox_mm=bounds([point for p in records for point in p['xyz']]),
               bbox_minus_node_mm=(np.array(vehicle_box)-nodes).tolist(),max_bbox_error_mm=max_err,
               gross_volume_mm3=gross,net_volume_mm3=net,overlap_mm3=gross-net,
               assembly_volume_mm3=math.fsum(p['volume_mm3'] for p in records),
               gross_mass_kg=mass,net_mass_kg=mass*net/gross,overlap_mass_kg=mass*(1-net/gross),
               gross_minus_centreline_kg=mass-inv['structural_kg'],reference_count=len(references),
               reference_z_mm=bbox(references[0][1])[2::3],
               reference_origin='STEP assembly' if combined else 'OCCT extruded from identical source',
               pairs_tested=len(bridge)*n,min_3d_clearance_mm=min_d, closest=closest(vehicle),
               contacts=[r['name'] for r in vehicle if r['distance_mm']<1.e-6],
               non_pin_closest=closest(outside),crossing_closest=closest(crossing),
               below_limit=[r['name'] for r in vehicle if r['distance_mm']<150.],
               intersection_mm3=math.fsum(r['intersection_mm3'] for r in vehicle),
               clearance_pass=min_d>=150.,engineering_release=False)
    tower = [r for r in vehicle if r['group']=='tower' or r['zone'].startswith('p16_')]
    row['end_towers'] = {side:closest([r for r in tower if r['zone'].endswith(side)])
                         for side in ('left','right')}
    # Confirm the free central band of the straight walking passage against
    # all imported portal solids, including the outer top and shoulder caps.
    y_deck = inv['layout']['walkway_y_mm']
    corridor = [r for r in vehicle if r['group']=='portal_frame'
                and min(v[2] for v in r['xyz'])<350 and max(v[2] for v in r['xyz'])>-350]
    row['portal_clear_width_checked_mm'] = 700.
    row['portal_headroom_mm'] = min(v[1] for r in corridor for v in r['xyz'])-y_deck
    check(row['portal_headroom_mm']>=1800. and
          abs(row['portal_headroom_mm']-inv['layout']['portal_headroom_mm'])<1.e-5,
          'passage obstructed')
    check(row["intersection_mm3"]==0., "bridge clash")
    print(name, len(records), 'valid | min, nonpin, crossing, common, overlap kg',
          min_d,row['non_pin_closest']['distance_mm'],row['crossing_closest']['distance_mm'],
          row['intersection_mm3'],row['overlap_mass_kg'],flush=True)
    return row,records


def main(folder):
    spec = json.loads((folder.parent/'cad_input.json').read_text('utf8'))
    check(spec['engineering_release'] is False and not any(folder.iterdir()), 'unsafe CAD target')
    check(Path(sys.prefix).resolve()!=Path(r'E:\ANSYS_APDL_Workspace\.venv'), 'expected isolated uv')
    receipt = dict(engineering_release=False, cadquery=cq.__version__, ocp=OCP.__version__,
                   manifold3d=version('manifold3d'),sources=spec['sources'],files={})
    mesh = dict(engineering_release=False,units='mm', files={},
                projections=dict(front=[[1,0,0],[0,1,0]],top=[[1,0,0],[0,0,-1]],
                                 isometric=[[2/math.sqrt(6),-1/math.sqrt(6),-1/math.sqrt(6)],
                                            [0,1/math.sqrt(2),-1/math.sqrt(2)]]))
    for key,sk in spec['skeletons'].items():
        check(sha(packed({k:v for k,v in sk.items() if k!='skeleton_sha256'}))
              == sk['skeleton_sha256']==spec['sources'][key]['skeleton_sha256'],'foreign input')
        body,bridge,nodes,stairs = build(sk)
        prev = None
        for name, model in spec['steps'].items():
            if model!=key:
                continue
            row,parts = inspect(spec,folder,name,key,body,bridge,nodes,stairs,
                                None if prev is None else prev['net_volume_mm3'])
            fingerprint = sha(packed([{k:p[k] for k in ('name','xyz','triangles')} for p in parts[:len(body)]]))
            if prev:
                check(prev['geometry_sha256']==fingerprint,'bridge variant changes vehicle shape')
            row.update(geometry_sha256=fingerprint)
            prev = receipt['files'][name] = row
            for part in parts:
                part['projection_mm'] = {v:(np.array(part['xyz'])@np.asarray(m).T).round(8).tolist()
                                         for v,m in mesh['projections'].items()}
            mesh['files'][name] = parts
    blob = gzip.compress(packed(mesh),compresslevel=7,mtime=0)
    receipt['mesh_sha256'] = sha(blob)
    with (folder/spec['mesh']).open('xb') as f:
        f.write(blob)
    with (folder.parent/'occt_receipt.json').open('xb') as f:
        f.write(packed(receipt))


if __name__ == '__main__':
    main(Path(sys.argv[1]).absolute())
