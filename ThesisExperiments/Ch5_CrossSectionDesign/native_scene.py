"""Read-only graphics meshes. Coordinates tested against the reopened analytical extrema.
Meshes are for display, never used to validate a clearance or structural condition.
"""
from pathlib import Path
import hashlib,sys,json,os,time,math,subprocess
from variant_native import MODELS,RUNS,load,valid_tag,require,save
from solver_execution_lock import solver_execution_lock

def _raw(d,attr):
    v=getattr(d,attr)
    if hasattr(v,'_oleobj_'):return v
    return v() if callable(v) else v

def unpack(tsv):
    import numpy as np
    rows={}
    for line in tsv.read_text(encoding='utf16').splitlines():
        a=line.split('\t')
        if a[0]=='EXTREME':
            rows.setdefault(a[1],[]).append(tuple(map(float,a[3:6])))
    return {k:np.array([np.min(v,axis=0),np.max(v,axis=0)])for k,v in rows.items()}

def sampled(comp,expected):
    import numpy as np
    transform=np.asarray(_raw(_raw(comp,'Transform2'),'ArrayData'),dtype=float)
    rot=transform[:9].reshape(3,3)
    shift=transform[9:12]
    sc=transform[12]
    best=None
    part=None
    for src in ['component','part']:
        for flag in (True,False):
            try:
                if src=='part':
                    if part is None:part=_raw(comp,'GetModelDoc2')
                    if part is None:continue
                values=(comp if src=='component' else part).GetTessTriangles(flag)
                if values is None:continue
                points=np.array(values,dtype=np.float64).reshape(-1,3)
                if not points.size or len(points)%3 or not np.isfinite(points).all(): continue
                for basis,xyz in (('local',(points@rot*sc+shift)*1000),('assembly',points*1000)):
                    err=float(np.abs(np.array([xyz.min(axis=0),xyz.max(axis=0)])-expected).max())
                    if best is None or err<best[0]:best=(err,xyz,src+'_'+basis)
                    if err<.25:return best
            except Exception:
                continue
    return best

def group(name):
    head,piece=name.split('/')[0],name.split('/')[-1]
    if '门架' in head:return 3
    if any(p in name for p in ['上下爬梯','翻盖','踏板上','踏板下']):return 5
    if '花纹' in name or '扁钢' in name:return 4
    if '桁架3' in head:return 2
    if '桁架2' in head:return 1
    return 0

def capture(sw,folder,record,output):
    import numpy as np
    sys.path.insert(0, r"E:\SolidWorks_CAD_Workspace\models")
    import generate_car as g
    assembly=folder/'总装配/总装配体.SLDASM'
    m=record['brep_metrology'];origin=m['assembly_origin']
    s0=origin['midplane_z']+sum(m['hanger_centers_mm'])/2
    y0=origin['midplate_y']
    tsv=folder/'placement_evidence/adaptive_body_extremes.tsv'
    require(m['static_projection']['assembly_sha256']==hashlib.sha256(assembly.read_bytes()).hexdigest(),'Assembly changed')
    require(m['static_projection']['tsv_sha256']==hashlib.sha256(tsv.read_bytes()).hexdigest(),'Extremes changed')
    bounds=unpack(tsv)
    x0=(min(v[0,0] for v in bounds.values())+max(v[1,0]for v in bounds.values()))*.5
    e,w=g.int_ref(),g.int_ref()
    doc=sw.OpenDoc6(str(assembly),2,67,"",e,w)
    require(doc is not None and not e.value and Path(_raw(doc,'GetPathName')).resolve()==assembly and _raw(doc,'IsOpenedReadOnly'),'Read-only reopen failed')
    try:
        doc.Visible=True
        doc.ResolveAllLightWeightComponents(False)
        doc.GraphicsRedraw2()
        all_items=doc.GetComponents(False) or []
        parts=[]; missing=[]; tri=[];end=0
        require(len(all_items)==m['all_instances'],'Component count changed')
        pairs=record['interference_top']['all_pairs_vol']
        flagged={p for row in pairs for p in row['pair']}
        for i,c in enumerate(all_items):
            file=Path(_raw(c,'GetPathName')).resolve()
            require(file.is_relative_to(folder),'External reference encountered')
            name=_raw(c,'Name2')
            if name not in bounds:continue
            entry=sampled(c,bounds[name])
            if not entry or entry[0]>3:
                missing.append([name,None if not entry else round(entry[0],4)])
                if len(missing)<4:print('unresolved',missing[-1],flush=True)
                continue
            err,xyz,src=entry
            world=np.column_stack((xyz[:,2]-s0,xyz[:,1]-y0,x0-xyz[:,0])).astype('float32')
            tri.append(world)
            parts.append(dict(name=name,group=group(name),flagged=name in flagged,start=end,count=len(world),
                       box_residual_mm=round(err,6),basis=src))
            end+=len(world)
            if len(parts)%150==0:print('parts',len(parts),end//3,flush=True)
        require(len(parts)+len(missing)==len(bounds) and len(parts)>0,'Assembly enumeration incomplete')
        meta=dict(expected=len(bounds),count=len(parts),missing=missing,parts=parts,
            triangles=end//3,origin=[x0,y0,s0],tag=folder.name,
            design_sha256=record['design_sha256'],assembly_sha256=m['static_projection']['assembly_sha256'])
        output.mkdir(exist_ok=False,parents=True)
        save(output/'mesh_meta.json',meta)
        np.savez_compressed(output/'mesh.npz',points=np.concatenate(tri,axis=0))
        print(folder.name,'captured',len(parts),'/',len(bounds),'triangles',end//3,'omitted',len(missing),flush=True)
    finally:
        sw.CloseDoc(_raw(doc,'GetTitle'))

def capture_many(tags,dest):
    import pythoncom,win32com.client,win32process
    paths=[(MODELS/valid_tag(t)).resolve() for t in tags]
    require(all(f.parent==MODELS.resolve() and f.is_dir() for f in paths),'Only completed research variants')
    pythoncom.CoInitialize()
    sw=None; owned=False
    try:
        previous=set(win32process.EnumProcesses())
        from owned_solidworks import new_application
        sw=new_application(previous)
        pid=_raw(sw,'GetProcessID')
        require(pid not in previous and _raw(sw,'GetDocumentCount')==0,'Could not obtain a separate empty process')
        owned=True
        sw.UserControl=False;sw.Visible=False;sw.CommandInProgress=True
        print('Independent SolidWorks graphics process',pid,flush=True)
        for folder in paths:
            require(_raw(sw,'GetDocumentCount')==0 and not _raw(sw,'UserControl'),'Unexpected open documents')
            rec=load(RUNS/folder.name/'native_joined.json')
            capture(sw,folder,rec,dest/folder.name)
    finally:
        try:
            if owned and _raw(sw,'GetProcessID')==pid and not _raw(sw,'UserControl'):
                docs=_raw(sw,'GetDocuments') or []
                if all(any(Path(_raw(d,'GetPathName')).resolve().is_relative_to(root)for root in paths)for d in docs):
                    sw.CloseAllDocuments(True)
                    sw.CommandInProgress=False
                    if not _raw(sw,'GetDocumentCount') and not _raw(sw,'UserControl') and not _raw(sw,'Visible'):sw.ExitApp()
        finally:pythoncom.CoUninitialize()

if __name__=='__main__':
    with solver_execution_lock(RUNS/'_bridge_native_serial'):
        capture_many(sys.argv[2:],Path(sys.argv[1]).resolve())
