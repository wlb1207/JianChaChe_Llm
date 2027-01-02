"""Seal or verify the stage 4A bundle. Verification does not automate any engineering application."""
from __future__ import annotations
import sys
sys.dont_write_bytecode=True
if not __debug__:raise RuntimeError('Use standard Python without -O.')
import re,json,math,os,runpy,html
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from importlib.metadata import version
import fitz
from PIL import Image
from guard import OUT,AUDIT,ROOT,WORK,load,jwrite,sha,digest,origins
from rebuild import rel,sums,inventory,SUMS,verify_sums
import evidence as ev
from panels import PAGES,GROUPS
import records
from evidence import OPJU,XLSX,FIG,TITLE,tables
DOC=OUT/'README_ORIGIN_FIGURES_V52.md'
MAN=OUT/'origin_v52_manifest.json'
RECEIPT=AUDIT/'delivery.json'
SCHEMA=ROOT/'IntelligentDesignEngine/deep_span/l4_delivery/schema.py'
find_vendor_markers=runpy.run_path(str(SCHEMA))['find_vendor_markers']
DRIVE=re.compile(r'(?i)[a-z]:\\|(?<![a-z0-9])[a-z]:/')
VENDOR_BYTES=[ROOT.name.encode(e) for e in ['utf-8','utf-16le','utf-16be','gb18030']]
TEXT={'.md','.json','.py','.svg'}
def safety(files):
    parts=0
    staged=load(records.INDEX)['files']
    scripts=0
    pdf_pages=0
    links=0
    def check(s,p,paths=True):
        hits=find_vendor_markers(s,(ROOT.name,))
        if hits:raise ValueError(('corporate marker',rel(p),len(hits)))
        if paths and DRIVE.search(s):raise ValueError(('drive path',rel(p)))
    for p in files:
        raw=p.read_bytes()
        stored=p.is_relative_to(records.STORE)
        if stored:
            record=staged[p.relative_to(records.STORE).as_posix()]
            assert sha(p)==record['sha256'] and p.stat().st_size==record['size']
        check(rel(p),p)
        assert not any(b in raw for b in VENDOR_BYTES),rel(p)
        if p.suffix in TEXT or p==SUMS:
            assert not raw.startswith(b'\xef\xbb\xbf') and b'\r' not in raw,rel(p)
            s=raw.decode('utf8')
            check(s,p)
            if p.suffix=='.py':
                compile(s,rel(p),'exec')
                scripts+=1
            if p.suffix=='.json':
                assert json.loads(s)['engineering_release'] is False
                assert not re.search(r'"engineering_release"\s*:\s*true',s)
            if p.suffix=='.md':
                assert 'engineering_release: false' in s
                for x in re.findall(r'\[[^\]]+\]\(([^)\n]+)\)',s):
                    target=(p.parent/x).resolve()
                    assert target.is_relative_to(OUT) and (target.is_file() or target in [MAN,SUMS,RECEIPT])
                    links+=1
            if p.suffix=='.svg':
                root=ET.fromstring(s)
                assert root.findtext('{*}metadata')=='engineering_release: false'
                check(' '.join(root.itertext()),p)
                for node in root.iter():
                    for key,val in node.attrib.items():
                        if key.endswith('href'):assert val.startswith(('data:','#'))
        else:
            # Check the marker detector even on binary carriers. Drive letters are
            # checked in readable streams, not accidental triples inside deflate.
            check(raw.decode('utf8','ignore'),p,False)
            if p.suffix=='.opju' or p==records.PROJECT:
                assert raw.startswith(b'CPYUA')
                assert not re.search(rb'[a-zA-Z]:[\\/]',raw)
                assert not re.search(rb'[a-zA-Z]\x00:\x00[\\/]\x00',raw)
                for enc in ('utf-16le','utf-16be','gb18030'):check(raw.decode(enc,'ignore'),p,False)
            if p.suffix=='.xlsx' or p==records.BOOK:
                with ZipFile(p) as z:
                    assert z.testzip() is None
                    for name in z.namelist():
                        check(name,p)
                        t=z.read(name).decode('utf8')
                        check(t,p)
                        check(html.unescape(t),p)
                        assert 'TargetMode="External"' not in t and 'externalLinks/' not in name
                        parts+=1
                    assert b'engineering_release: false' in z.read('docProps/core.xml')
            if p.suffix=='.pdf':
                with fitz.open(p) as doc:
                    assert len(doc)==1 and not doc.is_encrypted and doc.embfile_count()==0
                    check(str(doc.metadata),p)
                    if stored:
                        assert p.parent==records.STORE/'native' and doc.metadata['subject'] in ('','engineering_release: false')
                    else:assert doc.metadata['subject']=='engineering_release: false'
                    for page in doc:
                        check(page.get_text(),p)
                        assert not page.get_links()
                        pdf_pages+=1
                    for ix in range(1,doc.xref_length()):
                        check(doc.xref_object(ix),p)
                        if doc.xref_is_stream(ix) and doc.xref_get_key(ix,'Subtype')[1]!='/Image':
                            buf=doc.xref_stream(ix)
                            for string in re.findall(rb'[\x20-\x7e]{6,}',buf):
                                if b':' in string:check(string.decode('ascii'),p)
            if p.suffix=='.png':
                with Image.open(p) as im:
                    check(str(im.info),p)
                    if stored:assert im.info.get('engineering_release','false')=='false'
                    else:assert im.info['engineering_release']=='false'
                    im.verify()
    assert sum(p.is_relative_to(records.STORE) for p in files)==len(staged)
    return dict(files_checked=len(files),staged_records=len(staged),vendor_hits=[],drive_path_hits=[],spreadsheet_parts=parts,pdfs=pdf_pages,
        python_utf8_no_bom=scripts,readme_links=links,marker_function='find_vendor_markers',
        module=SCHEMA.relative_to(ROOT).as_posix(),module_sha256=sha(SCHEMA),
        scope='Names, text, binary markers, OPJU byte paths, decoded workbook parts, SVG nodes, PNG metadata, PDF strings and metadata.')
def xlsx_readback(w,metrics):
    # A second reader independent of the openpyxl authoring environment.
    def value(c):
        kind=c.get('t','n')
        if kind=='inlineStr':
            return ''.join(v.text or '' for v in c.iterfind('.//{*}t')) or None
        raw=c.findtext('{*}v')
        if not raw:return None
        if kind=='b':return raw=='1'
        assert kind=='n'
        return float(raw)
    total=0
    formula=0
    links=0
    cells=0
    with ZipFile(OUT/XLSX) as z:
        doc=ET.fromstring(z.read('xl/workbook.xml'))
        names=[q.get('name') for q in doc.iterfind('.//{*}sheet')]
        assert names==['索引','来源',*tables]==w['sheets']
        for ix,t in enumerate(names,1):
            sh=ET.fromstring(z.read(f'xl/worksheets/sheet{ix}.xml'))
            data={c.get('r'):value(c) for c in sh.iterfind('.//{*}c')}
            cells+=sum(q is not None for q in data.values())
            assert sh.find('{*}autoFilter') is not None
            for f in sh.iterfind('.//{*}f'):
                assert f.text and '#REF!' not in f.text
                formula+=1
            for l in sh.iterfind('.//{*}hyperlink'):
                assert l.get('location').split('!')[0].strip("'") in names
                links+=1
            if ix<=2:continue
            table=tables[t]
            assert len(table.headers)<=26
            for i,row in enumerate([table.headers,*table.rows],4):
                for j,x in enumerate(row):
                    ref=chr(65+j)+str(i)
                    y=data.get(ref)
                    if isinstance(x,(float,int)) and type(x)!=bool:
                        assert y is not None and math.isclose(x,y,abs_tol=1e-12,rel_tol=1e-12),(t,ref)
                    else:assert (None if x=='' else x)==y,(t,ref)
                    if i>=5:total+=1
    assert cells==metrics['cell_count'] and links==metrics['internal_links']
    assert total==w['source_cells'] and formula==w['formulas'] and w['independent_recalculation'] and w['changed_input_test']
    return dict(tabs=len(names),source_cells=total,formulas=formula,links=links,content_cells=cells,
                cached_values_match_source=True,formula_errors=w['formula_errors'],external_links=w['external_links'])
def report(name):return load(AUDIT/(name+'.json'))
def validate():
    assert records.describe()==load(records.INDEX) and load(records.INDEX)['engineering_release'] is False
    g=report('input_guard')
    assert g['before']==g['after'] and g['unchanged'] and g['changed_locks']==0
    assert g['before']['head'].startswith('f9c77b3') and not g['process_baseline']['active_entries']
    s=report('sources')
    assert ev.source_report()==s and not s['domains']['per_state_distances_present']
    proj=report('origin_project')
    w=report('workbook')
    metrics=report('workbook_layout')
    assert metrics['verdict']=='PASS' and not metrics['overflow_flags']
    assert list(OUT.glob('*.opju'))==[OUT/OPJU] and sha(OUT/OPJU)==proj['sha256']
    assert list(OUT.glob('*.xlsx'))==[OUT/XLSX] and sha(OUT/XLSX)==w['sha256']==metrics['sha256']
    assert proj['raw_sheets_hash']==digest({k:t.rows for k,t in tables.items()})
    assert proj['xy_hash']==digest({k:[(p.x,p.y) for p in v.plots] for k,v in PAGES.items()})
    assert proj['books']==dict(Evidence=list(tables),PlotData=list(PAGES))
    assert [v['page'] for v in proj['graphs']]==list(PAGES)
    assert proj['layer_count']==len(PAGES) and proj['native_plot_count']==sum(len(b.plots) for b in PAGES.values())
    for graph in proj['graphs']:
        layer,=graph['layers']
        page=PAGES[graph['page']]
        assert graph['sheet']==graph['page'] and graph['data_table']==page.source
        assert len(layer['series'])==len(page.plots) and set(layer['ticks'].values())=={1}
    assert proj['reopened_readonly'] and proj['evidence_mismatches']==0
    revision=report('revision_pixels')
    assert revision['verdict']=='PASS' and revision['passed']==5 and not revision['failed'] and not revision['warnings']
    assert all(check['verdict']=='PASS' for key in ('cases','independent_pdfium_600dpi') for check in revision[key].values())
    assert all(sha(OUT/item['file'])==item['sha256'] for item in revision['zoom_proofs'].values())
    nr=proj['revision_readback']
    assert nr['P51A']['ylim']==list(PAGES['P51A'].ylim) and nr['P51A']['cap_low']==0
    assert nr['P54R']['rank_value_mismatches']==0 and nr['P54R']['exact_terminal_rank']==len(ev.ratios['V5-N05'])
    assert math.isclose(nr['P54R']['terminal_ratio'],min(ev.ratios['V5-N05']),abs_tol=1e-12)
    assert nr['B08_native_view_source_sha256']==ev.views[0]['sha256']
    e=report('origin_exit')
    assert e['saved_and_reopened'] and e['op_exit_returned'] and not e['before']['active_pids'] and not e['after']['active_pids']
    assert e['live_pid']==proj['live_pid'] and not e['new_active_pids'] and not e['build_pid_active']
    assert proj['during']['active_pids']==proj['end_of_readback']['active_pids']==[e['live_pid']]
    a=report('figure_checks')
    q=a['summary']
    assert q['verdict']=='PASS' and q['targeted_pass']==len(FIG)==len(a['figures'])
    assert not any(q[k] for k in ('collisions','clipping','warnings','wrong_fonts','broken_borders','wrong_tick_direction','palette_violations'))
    assert q['maximum_shared_edge_or_anchor_error_pt']<=1.5
    assert q['dpi']==600 and q['main_plot_frames']==len(PAGES)
    pr=report('print_review')
    assert pr['verdict']=='PASS'
    for code,item in zip(FIG,a['figures'],strict=True):
        gray=pr['figures'][code]
        assert item['verdict']==gray['verdict']=='PASS'
        assert item['pdf_sha256']==sha(OUT/item['pdf'])==gray['pdf_sha256']
        assert item['png_sha256']==sha(OUT/item['png'])==gray['companion_sha256']
        assert set(item['frames'])==set(GROUPS[code])
        assert item['pdf']==FIG[code]+'.pdf' and item['png']==FIG[code]+'.png'
    for svg in a['svg']:assert svg['verdict']=='PASS' and svg['sha256']==sha(OUT/svg['file'])
    return xlsx_readback(w,metrics)
def descriptor(p):
    return dict(path=rel(p),bytes=p.stat().st_size,sha256=sha(p))
def manifest(receipt):
    proj=report('origin_project')
    w=report('workbook')
    g=report('input_guard')['before']
    s=report('sources')
    a=report('figure_checks')
    figs=[]
    for code,rec in zip(FIG,a['figures'],strict=True):
        outputs=[descriptor(OUT/rec[k]) for k in ('pdf','png')]
        outputs.extend(descriptor(OUT/item['file']) for item in a['svg'] if FIG[code] in item['file'])
        figs.append(dict(id='Fig'+code[0]+'_'+code[1],name=FIG[code],title=TITLE[code],files=outputs,
            graph_pages=GROUPS[code],tables=[k for k,v in tables.items() if v.code==code],input_ids=s['by_figure'][code].split(),
            pixels=rec['pixels'],print_size_mm=rec['physical_mm'],dpi=a['summary']['dpi'],images=rec['images'],
            verdict=rec['verdict']))
    artifacts=[descriptor(p) for p in inventory() if p not in (MAN,SUMS) and not p.is_relative_to(records.STORE)]
    return dict(engineering_release=False,stage='V5.2 / 4B revision',use='research_only',visual_review_4B='pending_independent_visual_recheck',
        revision_pixels=descriptor(AUDIT/'revision_pixels.json'),revision_qa=receipt['revision_qa'],
        change_scope=report('revision_pixels')['prior_bundle_comparison'],
        branch=g['branch'],head=g['head'],readme=rel(DOC),figures=figs,
        origin={**descriptor(OUT/OPJU),'version':proj['origin_version'],'books':proj['books'],'graphs':len(proj['graphs']),
                'layers':proj['layer_count'],'series':proj['native_plot_count'],'native_readback':rel(AUDIT/'origin_project.json')},
        workbook={**descriptor(OUT/XLSX),'sheets':w['sheets'],'rows':sum(w['table_rows'].values()),**receipt['workbook_xml']},
        files=artifacts,archived_build_inputs=rel(records.INDEX),source_registry=rel(AUDIT/'sources.json'),inputs=s['sources'],evidence_scope=s['domains'],
        visual_qa=a['summary'],palette=a['palette'],integrity=receipt['integrity'],processes=receipt['processes'],
        guard=receipt['guard'],vendor_markers=receipt['safety']['vendor_hits'],drive_paths=receipt['safety']['drive_path_hits'],
        static_preflight=rel(AUDIT/'source_preflight.json'),audit=rel(RECEIPT),verdict='PASS')
def guard_summary():
    g=report('input_guard')
    prev=g['before']
    return dict(sealed_files=prev['sealed']['files'],unchanged=g['unchanged'],lock_files=prev['repository_locks']['files'],
        lock_changes=g['changed_locks'],ledgers=prev['ledgers']['files'],
        verified_source_hashes=sum(v.get('verified_source_digests',0) for v in prev['subsets'].values()),
        tracked_edits_unchanged=prev['tracked_edits_fingerprint']==g['after']['tracked_edits_fingerprint'])
def status(process):
    return dict(live_pid=report('origin_exit')['live_pid'],single_private_session=True,op_exit_returned=True,
        new_active_origin=len(report('origin_exit')['new_active_pids']),final_inventory=process)
def revised_checks():
    r=report('revision_pixels')
    cases=r['cases']
    return dict(items_passed=r['passed'],failed=r['failed'],warnings=r['warnings'],verdict=r['verdict'],
        new_origin_values=report('origin_project')['revision_readback'],
        independent_pdfium_600dpi_passed=sum(item['verdict']=='PASS' for item in r['independent_pdfium_600dpi'].values()),
        wilson_clear_px={k:cases['FAIL-01'][k] for k in ('clear_rows_frame','clear_rows_tick')},
        last_rank=cases['FAIL-02']['rank'],terminal_ink_pixels=cases['FAIL-02']['disk_exact_green_pixels'],
        white_gap_rows=cases['FAIL-03']['all_white_gap_rows'],shared_label_error_px=cases['WARN-01']['ink_midpoint_error_px'],
        web_marker_clearance_pt=cases['P2-02']['underlying_white_padding_at_least_pt'],
        zoom_overview='audit/build_records/intermediate_views/zoom_review.png',zoom_proofs=r['zoom_proofs'])
def check_receipt():
    verify_sums()
    xml=validate()
    receipt=load(RECEIPT)
    assert receipt['workbook_xml']==xml and receipt['guard']==guard_summary()
    assert receipt['revision_qa']==revised_checks()
    assert receipt['safety']==safety(inventory())
    assert receipt['processes']==status(receipt['processes']['final_inventory'])
    assert not receipt['processes']['final_inventory']['active_entries']
    assert not receipt['processes']['new_active_origin']
    assert receipt['integrity']['entries']==len(SUMS.read_bytes().splitlines())
    assert receipt['integrity']['coverage_pct']==100 and receipt['verdict']=='PASS'
    assert load(MAN)==manifest(receipt)
    live=origins()
    print('PASS: figures',len(FIG),'XML',xml,'guard',receipt['guard'])
    print('Vendor hits 0, drive paths 0, engineering_release false. Current Origin active',live['active_entries'],
          'initial PID still active',receipt['processes']['live_pid'] in live['active_pids'])
def seal():
    assert not WORK.exists() and not any(x.exists() for x in (MAN,RECEIPT,SUMS))
    assert DOC.is_file() and DOC.stat().st_size>1000
    xml=validate()
    controls=safety(inventory())
    n=controls['files_checked']+3
    controls['files_checked']=n
    live=origins()
    assert not live['active_entries']
    baseline=report('input_guard')['process_baseline']
    assert not set(live['engineering_pids'])-set(baseline['engineering_pids'])
    q=report('figure_checks')['summary']
    receipt=dict(engineering_release=False,verdict='PASS',phase='4B revision',next_phase='4B independent read-only recheck',revision_qa=revised_checks(),
        guard=guard_summary(),processes=status(live),safety=controls,workbook_xml=xml,visual_qa=q,
        python=sys.version.split()[0],packages={name:version(name) for name in
            ('numpy','pypdfium2','PyMuPDF','Pillow','fonttools','matplotlib')},
        origin_packages=report('origin_exit')['packages'],
        integrity=dict(file=rel(SUMS),algorithm='SHA-256',entries=n-1,coverage_pct=100,
            policy='Raw bytes, UTF-8 LF text, sorted relative paths. Only the checksum file itself is excluded.'))
    jwrite(RECEIPT,receipt)
    jwrite(MAN,manifest(receipt))
    SUMS.write_bytes(sums())
    check_receipt()
if __name__=='__main__':
    if sys.argv[1:]==['--verify']:check_receipt()
    elif sys.argv[1:]==['--preflight']:
        print('Preflight',validate(),safety(inventory(True)))
        assert DOC.is_file()
    elif sys.argv[1:]==['--seal']:seal()
    else:raise SystemExit('Choose --verify, --preflight or --seal.')
