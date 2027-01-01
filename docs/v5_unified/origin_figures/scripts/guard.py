"""Read-only inventory of protected inputs. Never follows destinations inside the output folder."""
from pathlib import Path
import json,hashlib,os,sys
OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parents[2]
CHECK=OUT/'audit'/'input_guard.json'
def collect():
    os.chdir(ROOT)
    files={}
    for top in ['docs/v4_norms','docs/v4_wave2_llm','docs/v5_unified','ThesisExperiments/Ch6_Associative2DDrawing','ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results','ThesisExperiments/Ch3_ExtendedVV/build_ch3_origin_opju.py','ThesisExperiments/Ch0_CalibAndRefs/plot_ch2_figs_minimal.py']:
     d=Path(top)
     for p in (d.rglob('*') if d.is_dir() else [d]):
      if 'origin_figures' in p.parts or not p.is_file():continue
      files[p.as_posix()]=[p.stat().st_size,p.stat().st_mtime_ns,hashlib.file_digest(p.open('rb'),'sha256').hexdigest()]
    h=lambda m:hashlib.sha256(json.dumps(m,sort_keys=True).encode()).hexdigest()
    locks={k:v for k,v in files.items() if k.endswith(('.lock','.jsonl','.head','/SHA256SUMS'))}
    return dict(file_count=len(files),bytes=sum(v[0] for v in files.values()),sealed_files_sha256=h(files),ledger_count=len(locks),ledgers_sha256=h(locks),lock_count=sum(k.endswith('.lock') for k in locks))
def run():
    snapshot=collect()
    if '--begin' in sys.argv:
        before=snapshot
    else:
        before=json.loads(CHECK.read_text('utf-8'))['before']
    if before!=snapshot:
        raise RuntimeError('Protected input comparison changed. Output is not sealed.')
    payload=dict(engineering_release=False,scope=['docs/v4_norms','docs/v4_wave2_llm','docs/v5_unified (excluding origin_figures)',
              'ThesisExperiments/Ch6_Associative2DDrawing','ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results',
              'ThesisExperiments/Ch3_ExtendedVV/build_ch3_origin_opju.py','ThesisExperiments/Ch0_CalibAndRefs/plot_ch2_figs_minimal.py'],
              comparison_fields=['relative_path','size','mtime_ns','sha256'],ledger_suffixes=['.lock','.head','.jsonl','/SHA256SUMS'],
              before=before,after=snapshot,unchanged=True)
    if '--verify' not in sys.argv:
        CHECK.parent.mkdir(exist_ok=True)
        CHECK.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print('Protected inputs',snapshot['file_count'],'unchanged; ledgers',snapshot['ledger_count'],'locks',snapshot['lock_count'])
if __name__=='__main__':run()
