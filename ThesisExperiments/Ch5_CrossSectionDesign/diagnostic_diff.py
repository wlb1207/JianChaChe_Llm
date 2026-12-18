"""Read-only interference scan on a failed 2C assembly. Never promotes an evidence tier."""
from pathlib import Path

from interference_diff import compare_files, DEFAULT_BASELINE
from native_edit_audit import cad_files, _verify_dependencies
from solver_execution_lock import solver_execution_lock
from wave2_native import TOP, folder_for, adapter, owned, save
from wave2c_native import ROOT


def inspect(tag, attempt):
    root = folder_for(tag,ROOT)
    ev = root/"placement_evidence"
    target = ev/("scan_"+attempt)
    if (not attempt.isalnum() or target.resolve()!=target or tag in ("G13a","AminusA")
            or (ev/"level1.json").exists() or (root/"interference_diff.json").exists()):
        raise ValueError("Only failed 2C assemblies without a complete scan may be diagnosed")
    with solver_execution_lock(ROOT):
        before = cad_files(root)
        target.mkdir()
        g = adapter(ROOT)
        with owned(root,g) as sw:
            _verify_dependencies(sw,g,root,TOP)
            e,w = g.int_ref(),g.int_ref()
            doc = sw.OpenDoc6(str(root/TOP),2,67,"",e,w)
            if (not doc or e.value or Path(g._get(doc,"GetPathName")).resolve()!=root/TOP
                    or not g._get(doc,"IsOpenedReadOnly")):
                raise RuntimeError("Failed to reopen isolated read-only assembly")
            doc.Visible=True
            g.fully_resolve(doc)
            ok=doc.ForceRebuild3(False)
            audit=g.real_audit(doc,tag+"_failed_copy")
            raw=g.run_interference(doc,tag+"/diagnostic")
            save(target/"interference.json",raw)
            sw.CloseAllDocuments(True)
            if cad_files(root)!=before:
                raise RuntimeError("Interference inspection altered the copy")
            save(target/"status.json",dict(pid=g._get(sw,"GetProcessID"),revision=g._get(sw,"RevisionNumber"),
                 rebuild=bool(ok),feature_audit=audit,diagnostic_only=True,cad_verified=False,engineering_release=False,
                 cad_files_sha256=before,read_only=True))
            compare_files(DEFAULT_BASELINE,target/"interference.json",root/"interference_diff.json")


if __name__=="__main__":
    import sys
    inspect(*sys.argv[1:])
