"""Write-once experiment records. Keep any older public export under a separate digest."""
import csv
import io
from pathlib import Path
import subprocess
from .. import ansys_compiler as ac
from ..m1_governance.identities import require
from . import ROOT


def table(rows):
    rows=list(rows)
    require(rows and all(v.get('engineering_release') is False for v in rows),'CSV release lock')
    header=list(dict.fromkeys(k for row in rows for k in row))
    stream=io.StringIO(newline='')
    out=csv.DictWriter(stream,fieldnames=header,lineterminator='\n')
    out.writeheader()
    for row in rows:
        out.writerow({k:ac.encode(v).decode() if isinstance(v,(list,dict,tuple)) else v
                      for k,v in row.items()})
    return stream.getvalue().encode('utf-8-sig')


def put(root,path,value):
    path=Path(path)
    require(path.resolve()==path and path.is_relative_to(root.resolve()),'runtime redirection')
    if isinstance(value,dict):
        require(value.get('engineering_release') is False,'receipt release lock')
    path.parent.mkdir(exist_ok=True,parents=True)
    ac.put(path,value)
    path.chmod(0o444)
    return ac.sha(path)


def publish(root,path,value):
    from . import DOC,EVIDENCE,REPORT
    from ..m3_blind import DOC as blind,EVIDENCE as e3,REPORT as r3
    require(path.resolve()==path and (path.is_relative_to(DOC) or path.is_relative_to(blind)
            or path in (EVIDENCE,REPORT,e3,r3)),'public redirection')
    tracked=subprocess.run(['git','ls-files','--',str(path.relative_to(ROOT))],cwd=ROOT,
                           capture_output=True,check=True)
    require(not tracked.stdout,'tracked export')
    raw=ac.encode(value) if isinstance(value,dict) else value
    if isinstance(value,dict):
        require(value.get('engineering_release') is False,'export release lock')
    path.parent.mkdir(exist_ok=True,parents=True)
    if path.exists():
        if path.read_bytes()==raw:
            return ac.sha(path)
        require(path.name!='protocol_frozen.json','immutable protocol')
        old=root/'prior_public_exports'/ac.sha(path)/path.name
        put(root,old,path.read_bytes())
        path.chmod(0o666)
    path.write_bytes(raw)
    require(path.read_bytes()==raw,'public readback')
    return ac.sha(path)

