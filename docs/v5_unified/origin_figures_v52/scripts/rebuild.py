"""Hash-only, read-only artifact review, or a fresh isolated Origin build. Verification never starts Origin."""
from __future__ import annotations
import sys,os,hashlib,subprocess,stat,argparse
from pathlib import Path
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
OUT=HERE.parent
WORK=OUT/'_work'
SUMS=OUT/'SHA256SUMS_LF'

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def rel(p):return p.relative_to(OUT).as_posix()
def inventory(skip_work=False):
    paths=[]
    for parent,sub,files in os.walk(OUT,onerror=lambda e:(_ for _ in ()).throw(e)):
        folder=Path(parent)
        for name in sub+files:
            p=folder/name
            assert not p.is_symlink() and not (getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT),name
            assert p.resolve().is_relative_to(OUT)
        if folder==OUT and WORK.name in sub:
            assert skip_work
            sub.remove(WORK.name)
        for n in files:
            p=folder/n
            assert not n.startswith('~') and p.stat().st_size>0
            assert p.suffix in ('.py','.md','.json','.svg','.pdf','.png','.xlsx','.opju') or p==SUMS or (p.suffix=='.bak' and p.parent==OUT/'audit'/'build_records'/'snapshots'),rel(p)
            paths.append(p)
    return sorted(paths,key=rel)
def sums(skip_work=False):
    paths=[p for p in inventory(skip_work) if p!=SUMS]
    return ''.join(sha(p)+'  '+rel(p)+'\n' for p in paths).encode('utf8')
def verify_sums():
    if not __debug__:raise RuntimeError('Do not use optimized Python for auditing.')
    expected=SUMS.read_bytes()
    actual=sums()
    if actual!=expected:
        a=set(actual.splitlines());b=set(expected.splitlines())
        raise RuntimeError(('Digest mismatch, additional or missing files',len(a-b),len(b-a)))
    print('SHA256SUMS_LF',len(actual.splitlines()),'of',len(expected.splitlines()),'PASS',sha(SUMS),flush=True)

def environment(build):
    pub=OUT.parent if OUT.name=='_rev4b' and not build else OUT
    assert pub.name=='origin_figures_v52' and pub.parent.name=='v5_unified'
    assert OUT.anchor[0].upper()=='E' and __debug__
    if build:
        assert set(OUT.iterdir())=={HERE},'A rebuild requires a fresh scripts-only destination. This archive is protected.'
        assert all(p.is_file() and p.suffix=='.py' for p in HERE.iterdir())
        (WORK/'tmp').mkdir(parents=True)
    temp=str(WORK/'tmp' if build else OUT)
    os.environ.update(TEMP=temp,TMP=temp,MPLCONFIGDIR=temp,UV_CACHE_DIR=str(Path(OUT.anchor)/'Cache'/'uv'),
        UV_NO_PROJECT='1',UV_OFFLINE='1',UV_PYTHON_DOWNLOADS='never',UV_NO_PROGRESS='1',
        PYTHONUTF8='1',PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',
        OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
def run(name,*args,uv=False):
    command=(['uv','run','--with','originpro','--with','openpyxl','--with','pandas','--with','numpy',
              '--no-project','--offline','python'] if uv else [sys.executable])
    command+=['-B','-X','utf8','-u',str(HERE/(name+'.py')),*args]
    subprocess.run(command,cwd=OUT,check=True)
def verify():
    verify_sums()
    environment(False)
    for check in ('guard','records','figure_audit','print_review','revision_pixels','documentation','delivery'):
        run(check,'--verify')
    verify_sums()
def build():
    environment(True)
    run('guard','--begin')
    run('evidence')
    run('workbook',uv=True)
    run('sheet_review','--extract',uv=True)
    run('sheet_review')
    # Only this call imports originpro. It exits before the PID receipt and the vector work.
    run('origin_session',uv=True)
    run('origin_session','--receipt')
    run('vector_layout')
    run('figure_audit')
    run('print_review')
    run('revision_pixels','--write')
    run('review_views')
    run('guard')
    os.environ.update(TEMP=str(OUT),TMP=str(OUT),MPLCONFIGDIR=str(OUT))
    run('records','--retain')
    run('records','--lossless')
    run('documentation','--write')
    run('delivery','--preflight')
    run('delivery','--seal')
    verify()
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Run with assertions enabled.')
    ag=argparse.ArgumentParser(description=__doc__)
    g=ag.add_mutually_exclusive_group(required=True)
    for flag in ('hash','verify','build'):g.add_argument('--'+flag,action='store_true')
    options=ag.parse_args()
    if options.hash:verify_sums()
    elif options.verify:verify()
    else:build()
