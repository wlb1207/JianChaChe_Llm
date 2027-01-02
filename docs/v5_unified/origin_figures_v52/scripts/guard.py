"""Read-only guard for sealed records, repository locks and process activity."""
from __future__ import annotations
import os,sys,json,hashlib,subprocess,stat,csv,io,re
from pathlib import Path
from datetime import datetime
OUT=Path(__file__).resolve().parents[1]
PUB=OUT.parent if OUT.name=='_rev4b' else OUT
assert PUB.name=='origin_figures_v52'
SRC=PUB.parent
ROOT=PUB.parents[2]
AUDIT=OUT/'audit'
WORK=OUT/'_work'
def layoutfile(name,kind='layout'):
    leaf=name+'.'+kind+'.json'
    pending=WORK/leaf
    return pending if pending.exists() else AUDIT/'layouts'/leaf
def sha(p):
    with Path(p).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()
def digest(o):
    return hashlib.sha256(json.dumps(o,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))
def jwrite(p,o):
    p.resolve().relative_to(OUT)
    p.parent.mkdir(parents=True,exist_ok=True)
    if isinstance(o,dict):o={'engineering_release':False,**o}
    p.write_text(json.dumps(o,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
def origins():
    code=r"""
$ErrorActionPreference='Stop'
$rows=@(Get-CimInstance -ClassName Win32_Process -Filter "Name LIKE 'Origin%.exe'" |
ForEach-Object { [pscustomobject]@{name=$_.Name;pid=$_.ProcessId;parent=$_.ParentProcessId;threads=$_.ThreadCount;
    handles=$_.HandleCount;virtual_bytes=[uint64]$_.VirtualSize;created=$_.CreationDate.ToString('yyyy-MM-ddTHH:mm:ssK')} })
$ids=@(Get-Process -Name 'Origin*' -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$eng=@(Get-Process -Name 'ansys*','sldworks','mapdl*' -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
[pscustomobject]@{rows=$rows;ids=$ids;engineering_pids=$eng} | ConvertTo-Json -Depth 5 -Compress
exit 0
"""
    raw=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',code],
                       check=True,capture_output=True).stdout.decode('ascii')
    snap=json.loads(raw)
    out=subprocess.run(['tasklist.exe','/FI','IMAGENAME eq Origin*','/FO','CSV','/NH'],check=True,capture_output=True).stdout
    tasks=[int(row[1]) for row in csv.reader(io.StringIO(out.decode('ascii','ignore'))) if len(row)>1 and re.fullmatch('Origin.*[.]exe',row[0],re.I)]
    rows=snap['rows']
    ids=sorted(x['pid'] for x in rows)
    assert ids==sorted(snap['ids'])==sorted(tasks),'Process inventory changed during sampling'
    active=[r['pid'] for r in rows if r['threads'] or r['handles'] or r['virtual_bytes']]
    return dict(sampled_at=datetime.now().astimezone().isoformat(timespec='seconds'),sources=['Get-Process','Win32_Process','tasklist.exe'],
                total_entries=len(rows),active_entries=len(active),active_pids=active,processes=rows,engineering_pids=snap['engineering_pids'])
def git(*a):
    return subprocess.run(['git','--no-optional-locks',*a],cwd=ROOT,check=True,capture_output=True).stdout
def protect():
    assert Path(git('rev-parse','--show-toplevel').decode().strip()).resolve()==ROOT
    head=git('rev-parse','HEAD').decode().strip()
    assert head.startswith('f9c77b3')
    branch=git('branch','--show-current').decode().strip()
    dirty=git('status','--porcelain=v1','-uno','-z').split(b'\0')
    dirty={s[:2].decode()+s[3:].decode():sha(ROOT/s[3:].decode()) for s in dirty if s}
    def token(p):
        s=p.stat()
        return [s.st_size,s.st_mtime_ns,sha(p)]
    protected={}
    locks={}
    def fail(ex):raise ex
    for base,dirs,names in os.walk(ROOT,onerror=fail):
        here=Path(base)
        dirs[:]=[d for d in dirs if (here/d)!=PUB and not (here/d).lstat().st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT]
        in_scope=here.is_relative_to(SRC)
        for nm in names:
            islock=nm.lower().endswith(('.lock','.lck','.lockfile')) or nm.lower() in ('package-lock.json','packages.lock.json','pnpm-lock.yaml','pipfile.lock')
            if not in_scope and not islock:continue
            p=here/nm
            if p.is_symlink():
                rec=[p.lstat().st_size,p.lstat().st_mtime_ns,digest(str(p.readlink()))]
            else:rec=token(p)
            if islock:locks[p.relative_to(ROOT).as_posix()]=rec
            if in_scope:protected[p.relative_to(SRC).as_posix()]=rec
    def summarizes(rows):
        return dict(files=len(rows),byte_count=sum(r[0] for r in rows.values()),fingerprint=digest(rows))
    ledgers={k:v for k,v in protected.items() if k.endswith(('.lock','.jsonl','.head','/SHA256SUMS','/SHA256SUMS_LF'))}
    snapshots={}
    for name in ('origin_figures','v52_live','v52_native_cae','v52_native_cad','evolution15_v51'):
        records={k:v for k,v in protected.items() if k.split('/')[0]==name}
        assert records
        s=summarizes(records)
        check=SRC/name/'SHA256SUMS_LF'
        if check.is_file():
            count=0
            for line in check.read_text(encoding='utf-8-sig').splitlines():
                want,nm=line.split('  ',1)
                f=check.parent/nm
                f.resolve().relative_to(check.parent)
                if sha(f)!=want:
                    assert hashlib.sha256(f.read_bytes().replace(b'\r\n',b'\n')).hexdigest()==want,nm
                count+=1
            s['verified_source_digests']=count
        snapshots[name]=s
    return dict(branch=branch,head=head,modified_tracked_files=len(dirty),tracked_edits_fingerprint=digest(dirty),
                sealed=summarizes(protected),subsets=snapshots,repository_locks=summarizes(locks),ledgers=summarizes(ledgers))
def guard(begin=False,verify=False):
    p=AUDIT/'input_guard.json'
    if begin:
        if p.exists():raise RuntimeError('Existing baseline is protected. Use --verify.')
        before=origins()
        assert before['active_entries']==0
        record=dict(before=protect(),process_baseline=before,
            scope='docs/v5_unified except this output folder and all regular repository lock files without following directory reparse points',
            identity_fields=['relative path','bytes','last write time ns','sha256'])
    else:
        record=load(p)
        after=protect()
        assert record['before']==after,[k for k in after if record['before'][k]!=after[k]]
        record.update(after=after,unchanged=True,changed_locks=0)
    if not verify:jwrite(p,record)
    print('GUARD',record['before']['sealed'],'locks',record['before']['repository_locks'],'processes',record['process_baseline'])
if __name__=='__main__':guard('--begin' in sys.argv,'--verify' in sys.argv)
