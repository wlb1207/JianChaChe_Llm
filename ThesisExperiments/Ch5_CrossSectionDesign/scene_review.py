"""Create an offline, standalone display of a native car mesh and its bridge envelope.

Usage: python -B scene_review.py <mesh directory> <initial.json> <output.html>
No CAD software is opened. All source files are read only. The viewer is for inspection,
not for measuring clearances or validating the engineering model.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import numpy as np


def _read(path):
    return json.loads(Path(path).read_bytes())


def _selection(initial, mesh):
    data = _read(initial)
    tag = mesh["tag"]
    expected = mesh["design_sha256"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", tag) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("无效算例编号或设计摘要")
    if (data.get("selected") or {}).get("design_sha256") != expected:
        # Mechanical redesign may have changed the chord section, geometry,
        # rail gauge or installation elevation. Never mix trial 1 and trial 2.
        trial = initial.parent / (tag + ".json")
        if not trial.is_file():
            raise ValueError("初选方案与三维网格不匹配，缺少对应轮次的选型文件")
        data = _read(trial)
    selected = data["selected"]
    if selected["design_sha256"] != expected:
        raise ValueError("三维网格与选型文件的设计摘要不一致")
    design = selected.get("design")
    if design:
        encoded = json.dumps(design, sort_keys=True, ensure_ascii=False, indent=2,allow_nan=False).encode()
        if hashlib.sha256(encoded).hexdigest() != expected:
            raise ValueError("冻结设计的摘要不符")
    if not data["geometry"].get("cells"):
        raise ValueError("缺少断面轮廓")
    return data


def _prism(cells, half_depth):
    """Extrude convex strips. Remove duplicate internal side faces between adjacent strips."""
    triangles, boundary = [], Counter()
    for shape in cells:
        points = [tuple(float(x) for x in p) for p in shape]
        if len(points)<3 or any(len(p)!=2 for p in points) or not np.isfinite(points).all():
            raise ValueError("断面单元坐标无效")
        for x,y in zip(points,points[1:]+points[:1]):
            boundary[tuple(sorted((x,y)))]+=1
        for z in (-half_depth,half_depth):
            for i in range(1,len(points)-1):
                triangles.extend([(*points[j],z) for j in (0,i,i+1)])
    for (a,b),count in boundary.items():
        if count==1:
            p,q,r,s=(*a,-half_depth),(*b,-half_depth),(*b,half_depth),(*a,half_depth)
            triangles.extend((p,q,r,p,r,s))
    return np.asarray(triangles,dtype='<f4')


def _model(folder, initial):
    m = _read(folder/"mesh_meta.json")
    data = _selection(initial,m)
    selected, geom = data["selected"], data["geometry"]
    parts = []
    with np.load(folder/"mesh.npz", allow_pickle=False) as archive:
        xyz = np.ascontiguousarray(archive["points"], dtype="<f4")
    if xyz.shape != (m["triangles"]*3,3) or not len(xyz) or not np.isfinite(xyz).all():
        raise ValueError("图形网格坐标或数量异常")
    cursor=0
    for p in m["parts"]:
        if not (p["start"]==cursor and p["count"]>0 and p["count"]%3==0 and p["group"] in range(6)):
            raise ValueError("零件索引、分组或网格计数异常")
        parts.append([p["name"], p["group"], bool(p["flagged"]), cursor, p["count"]])
        cursor+=p["count"]
    if (cursor!=len(xyz) or len(parts)!=m['count'] or
            m['count']+len(m['missing'])!=m['expected']):
        raise ValueError("网格与零件表无法逐项对应")
    depth=max(1600.,float(np.max(np.abs(xyz[:,2])))+850.)
    n=len(geom.get('obstacles',[]))
    profiles=[("桥梁外轮廓",6,geom["cells"][:len(geom["cells"])-n])]
    for i,box in enumerate(geom.get("obstacles",[])):
        profiles.append(("障碍物 "+str(i+1),7,[box]))
    arrays=[xyz]
    for name,group,cells in profiles:
        if not cells:continue
        extra=_prism(cells,depth)
        arrays.append(extra)
        parts.append([name,group,False,cursor,len(extra)])
        cursor+=len(extra)
    points=np.concatenate(arrays)
    b=selected.get('design',{}).get('bridge') or data.get("request",{}).get("bridge",{})
    payload=dict(tag=m['tag'],design=m["design_sha256"],assembly=m.get("assembly_sha256",""),
                 expected=m["expected"],count=m['count'],missing=m['missing'],triangles=m["triangles"],
                 parts=parts,lo=points.min(axis=0).tolist(),hi=points.max(axis=0).tolist(),
                 n1=selected.get("n1"),n2=selected.get("n2"),arm=selected.get("arm_mm"),
                 gauge=selected.get("rail_mm"),load=b.get("rated_load_kn"),name=b.get("name",m["tag"]),
                 width=b.get('deck_total_width_mm'), height=geom.get('datum_mm'),
                 chord=selected.get('design',{}).get('chord_mm',[]),depth=depth*2,
                 bridge_kind={"box":"普通箱梁","nose":"流线型箱梁","polyline":"左右独立折线"}.get(geom.get('kind'),'自定义断面'))
    result=initial.parent/"result.json"
    if result.is_file():
        final=_read(result)
        last=(final.get('trials') or [{}])[-1]
        if (last.get("sha256")==m["design_sha256"] and last.get("tag")==m["tag"] and
                final.get("projection",{}).get("assembly_sha256")==m.get("assembly_sha256")):
            proj=final["projection"]
            payload["verified_bounds"]=[proj["lower_mm"],proj["upper_mm"],proj["limit_mm"],proj["status"]]
            payload["interferences"]=final.get("joint",{}).get("cad",{}).get("interference_count")
    return payload,points


def build(folder, initial, output):
    folder,initial,output=map(Path,(folder,initial,output))
    if output.suffix.lower()!='.html':
        raise ValueError("请指定 .html 输出文件")
    if output.resolve()==Path(__file__).with_suffix('.html').resolve():
        raise ValueError("请将输出放在模板之外")
    meta,xyz=_model(folder,initial)
    template=Path(__file__).with_suffix('.html').read_text(encoding='utf8')
    # Keep user-entered names as JSON literals and never insert them via innerHTML.
    safe=json.dumps(meta,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    text=template.replace('%%POINTS%%',base64.b64encode(xyz.astype('<f4',copy=False)).decode('ascii')).replace('%%MODEL%%',safe)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(text,encoding='utf8')
    return {'file':str(output),'mesh_components':meta['count'],'triangles':meta['triangles'],'missing':len(meta['missing'])}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mesh_folder',type=Path)
    parser.add_argument('initial',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    print(json.dumps(build(args.mesh_folder,args.initial,args.output),ensure_ascii=False))
