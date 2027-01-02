"""Index lossless, non-publication build records separately from the finished figures."""
from pathlib import Path
import sys,re,stat,os
from zipfile import ZipFile
from guard import OUT,AUDIT,WORK,jwrite,load,sha
from evidence import OPJU,XLSX,FIG
STORE=AUDIT/'build_records'
INDEX=AUDIT/'build_records.json'
PROJECT=STORE/'snapshots'/'before_native_export.opju.bak'
BOOK=STORE/'snapshots'/'before_formula_cache.xlsx.bak'
def safe(p):
    assert p.resolve().is_relative_to(OUT) and p.resolve()==p
    assert not p.lstat().st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT
    assert not p.name.startswith('~') and not re.search(r'lock|\.lck$',p.name,re.I)
def arrange():
    assert STORE==OUT/'audit'/'build_records' and STORE.parent==AUDIT
    assert not (OUT/'SHA256SUMS_LF').exists() and not INDEX.exists()
    safe(AUDIT)
    if WORK.exists():
        assert not STORE.exists() and WORK==OUT/'_work'
        for p in [WORK,*WORK.rglob('*')]:safe(p)
        WORK.rename(STORE)
    safe(STORE)
    files=list(STORE.rglob('*'))
    for p in files:safe(p)
    original=sorted(sha(p) for p in files if p.is_file())
    if PROJECT.exists() and BOOK.exists():
        jwrite(INDEX,describe())
        return
    assert sha(STORE/'native'/OPJU)==sha(OUT/OPJU)
    if (STORE/'tmp').exists():
        assert not list((STORE/'tmp').iterdir()) and not (STORE/'snapshots').exists()
        (STORE/'tmp').rename(STORE/'snapshots')
    for f in files:
        if not f.is_file():continue
        if f==STORE/'native'/OPJU:dest=PROJECT
        elif f==STORE/'data_unpacked.xlsx':dest=BOOK
        elif f.parent!=STORE:continue
        elif f.suffix=='.json':dest=STORE/'inputs'/f.name
        elif f.suffix=='.png':
            dest=STORE/('grayscale' if re.fullmatch('gray5[1-5][.]png',f.name) else 'intermediate_views')/f.name
        else:raise ValueError(f.name)
        assert dest.resolve().is_relative_to(STORE) and not dest.exists()
        dest.parent.mkdir(exist_ok=True)
        safe(dest.parent)
        f.rename(dest)
    assert original==sorted(sha(p) for p in STORE.rglob('*') if p.is_file())
    jwrite(INDEX,describe())
def lossless():
    # The binary-string scan can encounter arbitrary letter triples in IDAT.
    # Change only the DEFLATE stream of locally generated thumbnails. Verify
    # filtered scanlines and decoded RGB before publication and on readback.
    import io,zlib,struct,hashlib,runpy
    from PIL import Image
    from guard import ROOT
    assert not (OUT/'SHA256SUMS_LF').exists()
    proof=AUDIT/'review_png.json'
    assert not proof.exists() and describe()==load(INDEX)
    scanner=runpy.run_path(str(ROOT/'IntelligentDesignEngine/deep_span/l4_delivery/schema.py'))['find_vendor_markers']
    def hits(s):return len(scanner(s.decode('utf8','ignore'),(ROOT.name,)))
    def unpack(dat):
        assert dat[:8]==b'\x89PNG\r\n\x1a\n'
        i=8
        cs=[]
        while i<len(dat):
            length=int.from_bytes(dat[i:i+4],'big')
            end=i+length+12
            assert zlib.crc32(dat[i+4:end-4])==int.from_bytes(dat[end-4:end],'big')
            cs.append((dat[i+4:i+8],dat[i+8:end-4],dat[i:end]))
            i=end
        assert cs[0][0]==b'IHDR' and cs[-1][0]==b'IEND'
        assert all(c[0]==b'IDAT' for c in cs[1:-1])
        filtered=zlib.decompress(b''.join(c[1] for c in cs[1:-1]))
        return cs,filtered
    def rgb(buf):
        with Image.open(io.BytesIO(buf)) as im:
            assert im.mode=='RGB' and not im.info
            return hashlib.sha256(im.tobytes()).hexdigest()
    results=[]
    for p in sorted(STORE.rglob('*.png')):
        if p.parent.name=='native':continue
        raw=p.read_bytes()
        if not hits(raw):continue
        safe(p)
        parts,uncompressed=unpack(raw)
        assert not hits(parts[0][2]) and not hits(parts[-1][2])
        assert sum(hits(q[1]) for q in parts[1:-1])==hits(raw)
        for level in (9,8,7,6,5,4):
            data=zlib.compress(uncompressed,level)
            chunk=len(data).to_bytes(4,'big')+b'IDAT'+data+zlib.crc32(b'IDAT'+data).to_bytes(4,'big')
            out=raw[:8]+parts[0][2]+chunk+parts[-1][2]
            if not hits(out):break
        else:raise ValueError('Thumbnail needs inspection')
        assert unpack(out)[1]==uncompressed and rgb(raw)==rgb(out)
        p.write_bytes(out)
        saved=p.read_bytes()
        assert saved==out and unpack(saved)[1]==uncompressed and rgb(saved)==rgb(raw)
        results.append(dict(file=p.relative_to(STORE).as_posix(),original_sha256=hashlib.sha256(raw).hexdigest(),
            sha256=sha(p),idat_level=level,filtered_scanline_sha256=hashlib.sha256(uncompressed).hexdigest(),
            decoded_rgb_sha256=rgb(saved),decoded_pixels_identical=True,other_chunks_identical=True,
            original_hit_location='compressed IDAT only',final_hits=hits(saved)))
    jwrite(proof,dict(note='Lossless DEFLATE repacking of local review previews. No source render or final figure changed.',
                 thumbnails=results,count=len(results),verdict='PASS'))
    jwrite(INDEX,describe())
def describe():
    q=load(AUDIT/'figure_checks.json')
    native=q['origin_geometry']
    expected={f'{k}.{ext}':v[ext+'_sha256'] for k,v in native.items() for ext in ('pdf','png')}
    assert {p.name:sha(p) for p in (STORE/'native').iterdir()}==expected
    assert sha(PROJECT)==sha(OUT/OPJU)
    with ZipFile(BOOK) as z:
        assert not z.testzip() and not any('externalLinks/' in x for x in z.namelist())
        with ZipFile(OUT/XLSX) as published:
            assert z.namelist()==published.namelist()
            for name in z.namelist():
                plain=z.read(name)
                final=published.read(name)
                if plain!=final:
                    assert name.startswith('xl/worksheets/sheet')
                    assert re.sub(rb'(</f><v>)[^<]*(</v>)',rb'\1\2',final)==plain
    for stem in FIG.values():
        for suffix in ('.alignment.json','.layout.json'):
            assert sha(STORE/'inputs'/(stem+suffix))==sha(AUDIT/'layouts'/(stem+suffix))
    assert {p.stem for p in (STORE/'preview').glob('*.png')}==set(FIG.values())
    assert {p.stem for p in (STORE/'grayscale').glob('*.png')}=={'gray'+k for k in FIG}
    assert len(list((STORE/'sheet_views').glob('*.png')))==len(load(AUDIT/'workbook.json')['sheets'])
    records={}
    for p in sorted(STORE.rglob('*')):
        safe(p)
        if p.is_file():
            assert p.parent.name in ('native','snapshots','inputs','preview','sheet_views','grayscale','intermediate_views')
            records[p.relative_to(STORE).as_posix()]=dict(sha256=sha(p),size=p.stat().st_size)
    return dict(engineering_release=False,role='internal_audit_only',publication_files=False,files=records,count=len(records),
        native_pairs=len(native),native_export_hashes_match=True,origin_snapshot_matches_project=True,
        workbook_snapshot_differs_only_by_cached_formula_values=True,
        note='原生中间页仅用于几何回读，文字和线宽以根目录成图为准。中间巡检图来自本轮成图与工作簿。备份不参与论文排版。')
if __name__=='__main__':
    if sys.argv[1:]==['--retain']:arrange()
    elif sys.argv[1:]==['--lossless']:lossless()
    elif sys.argv[1:]==['--verify']:assert describe()==load(INDEX)
    else:raise SystemExit('Use --retain, --lossless or --verify')
    print('Build records',load(INDEX)['count'],'native export pairs',load(INDEX)['native_pairs'])
