"""Reversible single-part material diagnostics, in a fresh study folder."""
from pathlib import Path
import shutil
from native_edit_audit import _bind
from native_mass import database
from solver_execution_lock import solver_execution_lock
from wave2_native import owned, adapter, folder_for, save, digest
from wave2c_native import ROOT


def probe(tag):
    import pythoncom
    import win32com.client
    path=folder_for(tag,ROOT)
    with solver_execution_lock(ROOT):
        path.mkdir()
        src=ROOT/"Q460H85a/桁架3/1-20×190×210.SLDPRT"
        if src.resolve()!=src:
            raise RuntimeError("Redirected part")
        part=path/"probe.SLDPRT"
        shutil.copyfile(src,part)
        before=digest(part)
        db=database(path,["Q355B","Q460D","304","5052-H32"])
        g=adapter(ROOT)
        results=[]
        with owned(path,g) as sw:
            if sw.GetDocumentDependencies2(str(part),False,True,False):
                raise RuntimeError("Unexpected references")
            doc=_bind(sw,g,part)
            cfg=g._get(g._get(doc.ConfigurationManager,"ActiveConfiguration"),"Name")
            print("CONFIG",cfg,"Databases",g._get(sw,"GetMaterialDatabases"))
            earlier,=[Path(p) for p in g._get(sw,"GetMaterialDatabases") if Path(p).name.lower()=="sanliu_gb_materials.sldmat"]
            for file in (earlier,Path(earlier.name),Path(earlier.stem)):
                for code in ("Q460C","Q355B","6061-T6","5052-H32","304"):
                    for mode in ("",cfg):
                        doc.SetMaterialPropertyName2(mode,str(file),code)
                        doc.ForceRebuild3(False)
                        output=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BSTR,"")
                        curr=doc.GetMaterialPropertyName2(cfg,output)
                        raw=doc.GetMaterialPropertyName2("",output)
                        mp=g._get(doc.Extension,"CreateMassProperty")
                        rho=g._get(mp,"Mass")/g._get(mp,"Volume")
                        res=dict(file=str(file),code=code,cfg=mode,read=curr,raw=raw,db=output.value,rho=rho)
                        print("MATERIAL_RESULT",res,flush=True)
                        results.append(res)
            save(path/"diagnostic.json",results)
        if digest(part)!=before:
            raise RuntimeError("Unintended save")


if __name__=="__main__":
    import sys
    probe(*sys.argv[1:])
