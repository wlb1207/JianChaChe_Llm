"""Reproduce v26 OpenDoc6 regeneration requests on isolated copies of the smoke fixture."""
from __future__ import annotations

from pathlib import Path
import shutil
import uuid

from .builder import close_all
from .bundle import write, digest
from .com_driver import _activate, _rebuild, SW_DOC_ASSEMBLY
from .features import get, ref, material_database
from .hierarchy import require
from .schema import cad_path, DEFAULT_MODELS_DIR


def investigate(driver, b):
    """Do not modify user preferences, the signed model or any child document."""
    name = b.model.design_id
    require(name=="SMOKE_3", "only the isolated smoke fixture supports this diagnostic")
    path = b.paths[name]
    rec = b.load(name,path)
    originals = {Path(p.part_path):digest(p.part_path) for p in b.model.parts}
    sw = driver.sw
    driver.register_material(material_database(b.root))
    session = uuid.uuid4().hex[:12]
    folder = cad_path(b.root/"regeneration_trials"/session,DEFAULT_MODELS_DIR)
    folder.mkdir(parents=True,exist_ok=False)
    report = dict(source=rec["sha256"], trials=[],rebuild_on_load=sw.GetUserPreferenceIntegerValue(81),
                  engineering_release=False)

    def inspect(target, flags, operation):
        require(get(sw,"GetDocumentCount")==0,"warm document cache")
        error,warning = ref(),ref()
        doc = sw.OpenDoc6(str(target),SW_DOC_ASSEMBLY,flags,"",error,warning)
        require(doc is not None and error.value==0 and Path(get(doc,"GetPathName"))==target,
                "smoke read fail")
        cfg = get(get(doc,"ConfigurationManager"),"ActiveConfiguration")
        def state():
            return dict(needs=get(get(doc,"Extension"),"NeedsRebuild2"),configuration=get(cfg,"NeedsRebuild"),
                        modified=bool(get(doc,"GetSaveFlag")),mark=bool(get(cfg,"AddRebuildSaveMark")))
        row=dict(path=str(target),operation=operation,flags=flags,mask=warning.value,before=state())
        _activate(sw,doc)
        require({Path(get(c,"GetPathName")) for c in doc.GetComponents(True)}==set(originals),
                "foreign smoke part")
        if operation=="save_with_mark":
            cfg.AddRebuildSaveMark=True
        row["rebuild"]=_rebuild(doc)
        row["after"]=state()
        if operation.startswith("save"):
            get(doc,"SetSaveFlag")
            ok=doc.Save3(1,error,warning)
            require(ok and error.value==warning.value==0,"smoke clone save rejected")
            row["saved"]=state()
        close_all(sw)
        report["trials"].append(row)
        driver.log("regen_test",mode=operation,flags=flags,mask=row["mask"],before=row["before"]["needs"],
                   after=row["after"]["needs"])

    sw.CommandInProgress=False
    try:
        inspect(path,65,"read_source")
        inspect(path,1,"read_default_mode")
        for method in ("save_plain","save_with_mark"):
            target = folder/(method+".SLDASM")
            shutil.copyfile(path,target)
            inspect(target,65,method)
            inspect(target,65,"reopen_"+method)
    finally:
        sw.CommandInProgress=True
    require(digest(path)==rec["sha256"] and all(digest(p)==sha for p,sha in originals.items()),
            "signed smoke file changed")
    write(b.folder/"diagnostics"/("regeneration_"+session+".json"),report,True)
    return report
