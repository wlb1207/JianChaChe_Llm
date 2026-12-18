"""Measure both seats on all four P2 members. Local, isolated SW 2018 copies only."""
import math
from pathlib import Path

from native_edit_audit import _activate, _bind, _verify_dependencies, cad_files
from portal_interface import set_mm
from wave2_native import TOP, TRUSS2, adapter, owned, folder_for, save
from solver_execution_lock import solver_execution_lock

PART = Path("桁架2/2-方管70×70×5-1202.SLDPRT")
FEATURE = "拉伸-薄壁1"
DEPTH = "D1@"+FEATURE


def _range(g,c,axis):
    transform=list(g._get(g._get(c,"Transform2"),"ArrayData"))
    values=[]
    for body in c.GetBodies2(0) or ():
        for vertex in g._get(body,"GetVertices") or ():
            v=g._get(vertex,"GetPoint")
            q=[1000*(sum(v[i]*transform[3*i+j] for i in range(3))+transform[j+9]) for j in range(3)]
            values.append(sum(a*b for a,b in zip(axis,q)))
    if not values or not all(map(math.isfinite,values)):
        raise RuntimeError("No axial vertex projections")
    return [min(values),max(values)]


def seats(g,doc):
    parts={str(g._get(c,"Name2")):c for c in doc.GetComponents(False) or () if g._get(c,"GetSuppression")}
    result=[]
    for name,part in parts.items():
        if not name.endswith(("/2-方管70×70×5-1202-1","/2-方管70×70×5-1202-2")):
            continue
        axis=list(g._get(g._get(part,"Transform2"),"ArrayData"))[:3]
        post=_range(g,part,axis)
        for k in (int(name[-1]),int(name[-1])+3):
            flange=name.rsplit("/",1)[0]+"/19-法兰板-20×190×210-"+str(k)
            extent=_range(g,parts[flange],axis)
            result.append(dict(post=name,flange=flange,length_mm=post[1]-post[0],post_range_mm=post,
                               flange_range_mm=extent,margins_mm=[extent[0]-post[0],post[1]-extent[1]]))
    if len(result)!=8:
        raise RuntimeError(("Expected eight bearing regions",len(result)))
    return sorted(result,key=lambda x:x["flange"])


def _measure(sw,g,tube,truss,top,label):
    audits={}
    for doc,role in [(tube,"post"),(truss,"truss2"),(top,"top")]:
        _activate(sw,g,doc)
        good=doc.ForceRebuild3(False)
        audit=g.real_audit(doc,label+"_"+role)
        audits[role]=dict(rebuilt=bool(good),red=audit["red_errors"],yellow=audit["yellow_warnings"])
    readings=seats(g,top)
    print("ALL_ENDS",label,[(round(a["length_mm"],4),[round(u,4) for u in a["margins_mm"]])
                           for a in readings],flush=True)
    return dict(audits=audits,readings=readings)


def _reverse(g,doc,extension):
    """Set the second blind extent of the existing thin feature, leaving the first depth intact."""
    feature=doc.FeatureByName(FEATURE)
    data=g._get(feature,"GetDefinition")
    if not data.AccessSelections(doc,g.NULL_DISP):
        raise RuntimeError("No access to post definition")
    data.BothDirections=True
    data.SetEndCondition(False,0)
    data.SetDepth(False,extension/1000.)
    if not feature.ModifyDefinition(data,doc,g.NULL_DISP):
        raise RuntimeError("No second depth available")


def diagnose(tag,trial):
    """Reversible placement probe on the unaccepted 2C post. No native saves."""
    from wave2c_native import ROOT
    from interference_diff import DEFAULT_BASELINE,compare_files
    root=folder_for(tag,ROOT)
    ev=root/"placement_evidence"
    if not trial.isalnum() or not (ev/"portal7/motion.json").exists() or (ev/"level1.json").exists():
        raise ValueError("An isolated diagnostic copy with the linked portal is required")
    dest=ev/("post_probe_"+trial)
    if dest.resolve()!=dest:
        raise ValueError("Unsafe probe directory")
    with solver_execution_lock(ROOT):
        dest.mkdir()
        before=cad_files(root)
        g=adapter(ROOT)
        with owned(root,g) as sw:
            _verify_dependencies(sw,g,root,TOP)
            tube,truss,top=(_bind(sw,g,root/rel) for rel in (PART,TRUSS2,TOP))
            initial=_measure(sw,g,tube,truss,top,"before")
            save(dest/"before.json",initial)
            if not (root/"interference_diff.json").exists():
                raw=dest/"interference.json"
                save(raw,g.run_interference(top,tag+"/post_probe"))
                compare_files(DEFAULT_BASELINE,raw,root/"interference_diff.json")
            _activate(sw,g,tube)
            d=tube.Parameter(DEPTH)
            v=g._get(d,"SystemValue")*1000 if d else None
            print("POST_LENGTH",v,flush=True)
            if v and abs(v-1202.)<.01:
                set_mm(g,tube,DEPTH,1222.)
                forward=_measure(sw,g,tube,truss,top,"forward")
                save(dest/"forward.json",forward)
                _activate(sw,g,tube)
                set_mm(g,tube,DEPTH,v)
                if not tube.ForceRebuild3(False):
                    raise RuntimeError("Length restore")
            _reverse(g,tube,20.)
            reverse=_measure(sw,g,tube,truss,top,"reverse")
            save(dest/"reverse.json",reverse)
            sw.CloseAllDocuments(True)
        if before!=cad_files(root):
            raise RuntimeError("Probe changed files")
        save(dest/"unchanged.json",before)


if __name__=="__main__":
    import sys
    diagnose(*sys.argv[1:])
