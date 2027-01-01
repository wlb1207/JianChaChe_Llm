"""Seal the research figure folder. --verify only reads existing outputs and the live process inventory."""
from __future__ import annotations
import hashlib, json, re, subprocess, csv, io, os, sys, runpy, time
from pathlib import Path
from datetime import datetime
from zipfile import ZipFile
os.environ.update(TEMP=r'E:\AntigravityData\tmp_v5_origin',TMP=r'E:\AntigravityData\tmp_v5_origin',
                  UV_CACHE_DIR=r'E:\Cache\uv',UV_OFFLINE='1',UV_NO_PROJECT='1',UV_PYTHON_DOWNLOADS='never')
import fitz
OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parents[2]
AUDIT=OUT/'audit'
MANIFEST=OUT/'SHA256SUMS'
RECEIPT=AUDIT/'delivery.json'
DOC=OUT/'README_ORIGIN_FIGURES.md'
VENDOR_MODULE=ROOT/'IntelligentDesignEngine/deep_span/l4_delivery/schema.py'
find_vendor_markers=runpy.run_path(str(VENDOR_MODULE))['find_vendor_markers']
relative=lambda p:p.relative_to(OUT).as_posix()
def sha(p):
    with p.open('rb') as s:return hashlib.file_digest(s,'sha256').hexdigest()
def jsonfile(path):return json.loads(path.read_text(encoding='utf-8'))
def inventory():
    files=sorted((p for p in OUT.rglob('*') if p.is_file()),key=relative)
    assert all(p.resolve().is_relative_to(OUT) for p in files)
    assert all(not p.name.startswith('~') and p.stat().st_size and p.suffix.lower() not in ('.log','.pyc','.tmp','.lock') for p in files)
    assert not any((OUT/'_work').glob('*'))
    return files
def origins():
    code=r"""
$ErrorActionPreference = 'Stop'
$rows=@(Get-CimInstance -ClassName Win32_Process -Filter "Name LIKE 'Origin%.exe'" |
    ForEach-Object { [pscustomobject]@{name=$_.Name;pid=$_.ProcessId;parent=$_.ParentProcessId;threads=$_.ThreadCount;
        handles=$_.HandleCount;virtual_bytes=[uint64]$_.VirtualSize;cpu_100ns=([uint64]$_.KernelModeTime+[uint64]$_.UserModeTime);
        created=$_.CreationDate.ToString('yyyy-MM-ddTHH:mm:ssK')} })
$ids=@(Get-Process -Name 'Origin*' -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
[pscustomobject]@{rows=$rows;ids=$ids} | ConvertTo-Json -Depth 5 -Compress
exit 0
"""
    raw=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',code],
                       check=True,capture_output=True).stdout.decode('ascii')
    snapshot=json.loads(raw)
    out=subprocess.run(['tasklist.exe','/FI','IMAGENAME eq Origin*','/FO','CSV','/NH'],check=True,capture_output=True).stdout
    tasklist=[int(row[1]) for row in csv.reader(io.StringIO(out.decode('ascii','ignore'))) if len(row)>1 and re.fullmatch('Origin.*[.]exe',row[0],re.I)]
    rows=snapshot['rows']
    ids=sorted(x['pid'] for x in rows)
    assert ids==sorted(snapshot['ids'])==sorted(tasklist),'Process list changed while sampling'
    active=[r for r in rows if r['threads'] or r['handles'] or r['virtual_bytes']]
    return dict(sampled_at=datetime.now().astimezone().isoformat(timespec='seconds'),sources=['Get-Process','Win32_Process','tasklist.exe'],
                system_entries=len(rows),active_entries=len(active),strict_zero=(len(rows)==0),processes=rows)
def scan(files):
    containers=0
    pdf_count=0
    text_types={'.py','.ps1','.md','.json','.svg'}
    def check(s,key):
        hits=find_vendor_markers(s,(ROOT.name,))
        if hits:raise ValueError(('file marker',key,len(hits)))
    for path in files:
        rel=relative(path)
        check(rel,rel)
        data=path.read_bytes()
        if path.suffix in text_types or path==MANIFEST:
            assert not data.startswith(b'\xef\xbb\xbf'),rel
            s=data.decode('utf-8')
            if path.suffix=='.py':compile(s,rel,'exec')
            if path.suffix=='.json':assert json.loads(s)['engineering_release'] is False
        else:s=data.decode('utf-8','ignore')
        check(s,rel)
        for enc in ['utf-8','utf-16le','utf-16be','gb18030']:
            assert ROOT.name.encode(enc) not in data,(rel,enc)
        if path.suffix=='.xlsx':
            with ZipFile(path) as z:
                assert z.testzip() is None
                for name in z.namelist():
                    check(name,rel)
                    body=z.read(name).decode('utf8','ignore')
                    check(body,rel)
                    assert 'TargetMode="External"' not in body
                    containers+=1
        if path.suffix=='.pdf':
            with fitz.open(path) as doc:
                check(str(doc.metadata),rel)
                check(doc[0].get_text(),rel)
                assert doc.metadata['subject']=='engineering_release: false'
            pdf_count+=1
    return dict(files_checked=len(files),spreadsheet_parts=containers,pdfs=pdf_count,hits=[],module=VENDOR_MODULE.relative_to(ROOT).as_posix())
def validate():
    snap=jsonfile(AUDIT/'input_guard.json')
    assert snap['before']==snap['after'] and snap['unchanged']
    for title,glob in [('workbook','*.xlsx'),('origin_project','*.opju')]:
        matches=list(OUT.glob(glob))
        assert len(matches)==1 and sha(matches[0])==jsonfile(AUDIT/(title+'.json'))['sha256']
    a=jsonfile(AUDIT/'figure_checks.json')
    assert a['summary']['verdict']=='PASS'
    assert len(a['targeted_checks'])==7 and all(t['verdict']=='PASS' for t in a['targeted_checks'].values())
    assert all(a['summary'][k]==0 for k in ('targeted_fail','targeted_warn','palette_violations','collisions',
                                           'clipping','wrong_fonts','broken_borders','wrong_tick_direction'))
    for row in a['figures']:
        assert row['verdict']=='PASS'
        for ext in ('png','pdf'):
            assert sha(OUT/row[ext])==row[ext+'_sha256'],row[ext]
    for row in a['svg']:
        assert sha(OUT/row['file'])==row['sha256']
    md=DOC.read_text(encoding='utf-8')
    assert 'engineering_release: false' in md
    links=re.findall(r'\[[^\]\n]*\]\(([^)\n]+)\)',md)
    for href in links:
        p=(OUT/href).resolve()
        assert p.is_relative_to(OUT) and p.is_file(),href
    widths=[]
    for line in md.splitlines():
        if line.startswith('| '):
            if not widths:widths.append(line.count('|'))
            assert line.count('|')==widths[0],line[:20]
        else:widths=[]
    return len(links)
def checksum_text():
    return ''.join(sha(f)+'  '+relative(f)+'\n' for f in inventory() if f!=MANIFEST)
def verify():
    assert MANIFEST.read_text('utf-8')==checksum_text()
    m=scan(inventory())
    assert m==jsonfile(RECEIPT)['marker_check']
    n=validate()
    print('Verified',m['files_checked']-1,'digest entries,',n,'links, no vendor hits')
def publish():
    s=origins()
    if s['active_entries']:raise RuntimeError('An Origin session is active. Nothing was closed.')
    session=jsonfile(AUDIT/'origin_project.json')
    s['origin_build_pid']=session['live_pid']
    s['origin_build_exited']=s['origin_build_pid'] not in {r['pid'] for r in s['processes']}
    assert s['origin_build_exited']
    before=set(dict(session['preexisting_pid_threads']))
    s['preexisting_entries_still_enumerated']=sorted(r['pid'] for r in s['processes'] if r['pid'] in before)
    s['new_entries_still_enumerated']=sorted(r['pid'] for r in s['processes'] if r['pid'] not in before)
    assert not s['new_entries_still_enumerated'],'Unexpected Origin entry appeared after op.exit()'
    payload=dict(engineering_release=False,origin=s,marker_check={},links_checked=0,
        scope='Offline research figures only',
        external_workflow=dict(online_requests_in_build=0,engineering_apps_started_in_build=0,version_control_commands=0,
                               basis='Offline command and script review, no host-wide traffic interception'),
        native_export_note='Origin graph data, symbols and axis paths retained. Final text typeset separately to remove export overbars.',
        live_process_note=('No Origin executable enumerated.' if s['strict_zero'] else
            'Windows still enumerates a zero-thread, zero-handle record. The strict zero-entry requirement is not certified.'),
        guarded_inputs=jsonfile(AUDIT/'input_guard.json')['after'],
        figures=jsonfile(AUDIT/'figure_checks.json')['summary'])
    def write():
        RECEIPT.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    write()
    MANIFEST.write_text(checksum_text(),encoding='utf-8',newline='\n')
    payload['marker_check']=scan(inventory())
    payload['links_checked']=validate()
    write()
    MANIFEST.write_text(checksum_text(),encoding='utf-8',newline='\n')
    verify()
    print('Origin inventory',json.dumps(s))
    print('SHA256SUMS',sha(MANIFEST))
if __name__=='__main__':
    if '--verify' in sys.argv:
        verify()
        print('Origin inventory now',json.dumps(origins()))
    else:publish()
