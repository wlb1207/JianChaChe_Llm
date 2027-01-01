"""Geometry, provenance, collision, text, four-sided tick and RGB checks for the finished figures."""
from __future__ import annotations
import sys, os, hashlib, json, math, io, base64, re
from fontTools.ttLib import TTFont
from pathlib import Path
from collections import Counter
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import fitz
from PIL import Image
import numpy as np
from evidence import OUT, WORK, ROOT, FIG, SRC, OPJU, XLSX, tables, views, jwrite, sha, source_registry
from refinement_audit import audit_refinements
from panels import PAGES, GROUPS, BLACK, BLUE, WHITE, values
from vector_layout import NATIVE, CHECK, data_paths, palette, find_vendor_markers
SKILL=Path.home()/'.codex/skills/nature-figure/scripts'
sys.path.insert(0,str(SKILL))
import audit_figure_collisions as collision
import audit_panel_alignment as alignment
import audit_pdf_text as font_audit
import audit_svg_schematic as svg_audit

load=lambda p:json.loads(p.read_text('utf-8'))
rel=lambda s:s.relative_to(OUT).as_posix()
SIDES=['top','bottom','left','right']
UNIQUE=list(PAGES)
NATIVE_GEOM={}
SOURCE_HASH={q['sha256'] for q in views}

def line_pixels(a,r,ticks,px,py,raw=False):
    # Work directly on the saved raster, on all four borders. Each expected
    # interior major tick must have a continuous black run extending inwards.
    x,y,x1,y1=[int(round(u*s)) for u,s in zip(r,(px,py,px,py))]
    assert 0<x<x1<a.shape[1] and 0<y<y1<a.shape[0]
    def edge(m,side,start,end,i,scale,other,sign):
        pad=max(2,round(.73*scale)) if not raw else 6
        gap=max(2,round(.60*scale))
        slab=m[i-pad:i+pad+1,start+gap:end-gap+1]
        cov=slab.mean(axis=1)
        best=np.where(cov>=cov.max()-.000001)[0]
        actual=int(round(float(np.median(best))))+i-pad
        continuous=float(cov.max())
        assert continuous>=.998,('frame gap',side,i,actual,continuous)
        inner1=max(2,round(1.00*scale))
        inner2=max(inner1+1,round(1.99*scale))
        assert len(ticks[side])>0
        hits=0
        for p in ticks[side]:
            j=round(p*other)
            t=m[actual+sign*np.arange(inner1,inner2+1),j-pad:j+pad+1]
            assert t.all(axis=0).any(),('inward tick',side,p,j,actual,inner1,inner2)
            hits+=1
        return dict(continuous_fraction=round(continuous,6),inward_ticks=hits)
    return {s:edge(a if i<2 else a.T,s,x if i<2 else y,x1 if i<2 else y1,axis,
                   py if i<2 else px,px if i<2 else py,[1,-1,1,-1][i]) for i,(s,axis) in enumerate(zip(SIDES,[y,y1,x,x1]))}

def black_pixels(im):
    assert im.mode=='RGB',im.mode
    a=np.asarray(im)
    return (a[:,:,0]<56)&(a[:,:,1]<56)&(a[:,:,2]<56)

def native_geometry(key):
    b=PAGES[key]
    path=NATIVE/(key+'.pdf')
    raster=path.with_suffix('.png')
    page=fitz.open(path)[0]
    fr,plots,borders,ticks=data_paths(path,b)
    sx,sy=b.pw/fr.width,b.ph/fr.height
    positions={k:[d['rect'].x0 if k in ('top','bottom') else d['rect'].y0 for d in items] for k,items in ticks.items()}
    with Image.open(raster) as im:
        assert all(abs(x-600.)<.02 for x in im.info['dpi'])
        px,py=im.width/page.rect.width,im.height/page.rect.height
        checks=line_pixels(black_pixels(im),fr,positions,px,py,True)
        size=im.size
    fonts=sorted({f[3] for f in page.get_fonts()})
    assert all('TimesNewRoman' in f or 'SimSun' in f for f in fonts),(key,fonts)
    # Origin places the anchor of a triangle at the centroid, not the centre
    # of the enclosing rectangle. Use the actual plotted vertex geometry.
    errors=[]
    points=0
    whiskers=0
    skipped_zeros=0
    for p,series in zip(sorted(b.plots,key=lambda s:s.right),plots,strict=True):
        if p.kind=='line':
            assert all(palette(d['color'])==p.color for d in series),(key,p.name)
            if p.role in ('hatch','leader'):
                cuts=[i for i,x in enumerate(p.x) if x is None]
                if not cuts:cuts=[len(p.x)]
                start=0
                for end,d in zip(cuts,series,strict=True):
                    t=d['items']
                    assert all(v[0]=='l' for v in t)
                    pts=[t[0][1]]+[u[2] for u in t]
                    for j,v in zip(range(start,end),pts,strict=True):
                        errors.extend([abs((v.x-fr.x0)*sx+b.left-b.fx(p.x[j])),abs((v.y-fr.y0)*sy+b.top-b.fy(p.y[j]))])
                    start=end+1
            elif p.role=='interval':
                a=[i for i,x in enumerate(p.x) if x is None]
                assert len(a)==len(series)
                for stop,d in zip(a,series):
                    assert palette(d['color'])==BLUE
                    t=d['items']
                    pts=[t[0][1]]+[u[2] for u in t]
                    for j,v in zip(range(stop-6,stop),pts,strict=True):
                        errors.extend([abs((v.x-fr.x0)*sx+b.left-b.fx(p.x[j])),abs((v.y-fr.y0)*sy+b.top-b.fy(p.y[j]))])
                    whiskers+=1
            elif len(set(p.y))==1:
                ref=b.fy(p.y[0])-b.top
                for d in series:
                    errors.extend(abs((v-fr.y0)*sy-ref) for v in [d['rect'].y0,d['rect'].y1])
            continue
        ix=[i for i,y in enumerate(p.y) if p.kind!='column' or y!=0]
        skipped_zeros+=len(p.y)-len(ix)
        objs=[s for s in series if p.kind=='column' or s['type']=='fs']
        assert len(ix)==len(objs),(key,p.name,len(ix),len(objs))
        for i,d in zip(ix,objs):
            rr=d['rect']
            if p.kind=='column':
                anchor=(rr.y0 if p.y[i]>0 else rr.y1)
                if d['type']=='s':
                    assert abs(p.y[i])<1e-6 and rr.height<.05
                else:assert palette(d['fill'])==p.colors[i]
            else:
                anchor=rr.y0+rr.height*{3:2/3,4:1/3}.get(p.marker,.5)
                assert palette(d['fill'])==(WHITE if p.role=='open' else p.color)
                assert palette(d['color'])==p.color
            errors.extend([abs(((rr.x0+rr.x1)*.5-fr.x0)*sx+b.left-b.fx(p.x[i])),
                           abs((anchor-fr.y0)*sy+b.top-b.fy(p.y[i],p.right))])
            points+=1
    assert max(errors)<.20,(key,max(errors))
    return dict(graph=key,pdf_sha256=sha(path),png_sha256=sha(raster),png_px=size,png_dpi=600,
                frame_native_pt=list(fr),scaled_line_widths_pt=[round(d['width']*sx,4) for d in borders],
                native_edges=checks,fonts=fonts,points_or_bars=points,zero_bars=skipped_zeros,asymmetric_intervals=whiskers,
                max_abs_anchor_or_limit_error_pt=round(max(errors),6))

def vector_borders(page,layout):
    strokes=[d for d in page.get_drawings() if d['type']=='s' and d['color']==(0.,0.,0.)]
    def match(geom,width):
        candidates=[d for d in strokes if abs(d['width']-width)<.005 and max(abs(x-y) for x,y in zip(d['rect'],geom))<.003]
        assert len(candidates)==1,(page.rect,geom,width,len(candidates))
    for key,r in layout['frames'].items():
        x,y,x1,y1=r['rect_pt']
        assert .8<=r['width_pt']<=1.5
        for segment in [(x,y,x1,y),(x,y1,x1,y1),(x,y,x,y1),(x1,y,x1,y1)]:match(segment,r['width_pt'])
        assert set(r['ticks'])==set(SIDES)
        for side in SIDES:
            for val in r['ticks'][side]:
                objs=[]
                for d in strokes:
                    if abs(d['width']-.72)>.005:continue
                    q=d['rect']
                    if side in ('top','bottom'):
                        if abs(q.x0-val)>.01 or abs(q.width)>.01:continue
                        if abs(q.height-r['tick_length_pt'])>.002:continue
                        if side=='top' and abs(q.y0-y)<.13 or side=='bottom' and abs(q.y1-y1)<.13:objs.append(d)
                    else:
                        if abs(q.y0-val)>.01 or abs(q.height)>.01:continue
                        if abs(q.width-r['tick_length_pt'])>.002:continue
                        if side=='left' and abs(q.x0-x)<.13 or side=='right' and abs(q.x1-x1)<.13:objs.append(d)
                assert len(objs)==1,(key,side,val,len(objs))
        orig=layout['origin'][key];expected=NATIVE_GEOM[key]
        assert orig['native_pdf_sha256']==expected['pdf_sha256'] and orig['native_png_sha256']==expected['png_sha256']
        assert orig['ticks_in']=={s:len(r['ticks'][s]) for s in SIDES}

def panel_alignment(layout):
    frames=layout['frames']
    prim=[k for k in frames if not k.endswith('zoom') and k!='G52cost']
    if len(prim)<2:return None
    w,h=layout['dimensions_pt']
    stack=prim[0]=='G55a'
    manifest=dict(schema_version=1,backend='Origin 2024 + PDF',figure={'width_pt':w,'height_pt':h},panels=[])
    for j,k in enumerate(prim):
        x,y,u,v=frames[k]['rect_pt']
        row,col=(j,0) if stack else (0,j)
        manifest['panels'].append(dict(id=k,bbox_pt=[x,h-v,u,h-y],grid_id='paired',row_start=row,row_stop=row+1,
                                       col_start=col,col_stop=col+1))
    sizes=[(r['bbox_pt'][2]-r['bbox_pt'][0],r['bbox_pt'][3]-r['bbox_pt'][1]) for r in manifest['panels']]
    assert all(math.dist(p,sizes[0])<.01 for p in sizes)
    result=alignment.audit_layout_manifest(manifest,tolerance_pt=.1)
    assert alignment.exit_code(result,strict=True)==0,(layout['filename'],result)
    return dict(verdict=result['verdict'],orientation='column' if stack else 'row',primary_panel_size_pt=sizes[0],
                panel_ids=prim,local_magnifications=[k for k in frames if k not in prim],tolerance_pt=.1)


def actual_text(doc,page,layout):
    fonts=page.get_fonts()
    for f in fonts:
        assert f[2]=='Type0' and ('SimSun' in f[3] or 'Times New Roman' in f[3])
        assert doc.extract_font(f[0])[3] and doc.xref_get_key(f[0],'ToUnicode')[0]=='xref'
    traces=page.get_texttrace()
    actual=[]
    room=[]
    sizes=set()
    for t in traces:
        for uni,gid,origin,box in t['chars']:
            x,y,r,b=box
            room.append(min(x,y,page.rect.width-r,page.rect.height-b))
            assert uni not in [0,65533] and gid>0 and t['size']>=5.9999,(uni,gid,t['font'])
            assert t['font']=='SimSun' if uni>=0x2e80 else t['font'].startswith('TimesNewRoman')
            actual.append(chr(uni))
            sizes.add(round(t['size'],3))
    assert min(room)>0
    assert Counter(actual)==Counter(''.join(m['text'] for m in layout['labels']))
    assert 'engineering_release' not in ''.join(actual)
    assert 'engineering_release: false' in doc.metadata['subject']
    assert not find_vendor_markers(''.join(actual)) and not find_vendor_markers(str(doc.metadata))
    for r in page.get_drawings():
        x,y,a,b=r['rect']
        assert min(x,y,page.rect.width-a,page.rect.height-b)>=-.02,(x,y,a,b)
    return dict(embedded_fonts=sorted(f[3] for f in fonts),font_pt_range=[min(sizes),max(sizes)],
                unicode_glyphs_checked=len(actual),minimum_text_inset_pt=round(min(room),4),labels=len(layout['labels']))

def verify_photos(doc,page,lay):
    expected=lay['images']
    assert len(expected)==len(page.get_images())==(5 if lay['filename']==FIG['55'] else 0)
    report=[]
    for v,d in zip(views,expected):
        original=Path(v['file'])
        assert sha(original)==d['source_sha256']==v['sha256']
        with Image.open(original) as im:
            assert im.size==(3840,2160)
            cropped=im.convert('RGB').crop(d['crop_px'])
            assert hashlib.sha256(cropped.tobytes()).hexdigest()==d['rgb_sha256']
            assert d['effective_ppi']>=600
        matching=[r for r in page.get_image_info(xrefs=True)
                  if max(abs(x-y) for x,y in zip(r['bbox'],d['rect_pt']))<.01]
        assert len(matching)==1,d['name']
        pix=fitz.Pixmap(doc,matching[0]['xref'])
        assert hashlib.sha256(pix.samples).hexdigest()==d['rgb_sha256'],d['name']
        report.append({**d,'pdf_rgb_matches_source_crop':True})
    return report

def check_file(path):
    lay=load(WORK/(path.stem+'.layout.json'))
    assert lay['filename']==path.stem and lay['engineering_release'] is False
    png=path.with_suffix('.png')
    doc=fitz.open(path)
    assert doc.is_pdf and not doc.is_repaired and doc.page_count==1
    page=doc[0]
    assert math.dist([page.rect.width,page.rect.height],lay['dimensions_pt'])<.001
    vectors=actual_text(doc,page,lay)
    photos=verify_photos(doc,page,lay)
    vector_borders(page,lay)
    check=collision.audit_pdf(path)
    assert collision.exit_code(check,strict=True)==0,(path.stem,check['findings'])
    sizes=font_audit.audit_pdf(path.read_bytes(),6.)
    assert sizes['auditable'] and sizes['below_minimum_count']==sizes['spacing_issue_count']==0 and not sizes['warnings'],(path.stem,sizes)
    alignment_record=panel_alignment(lay)
    axes={}
    with Image.open(png) as im:
        width,height=im.size
        assert list(im.size)==lay['png']
        pts=lay['dimensions_pt']
        assert all(abs(a-b*600/72)<.01 for a,b in zip(im.size,pts))
        dpi=im.info['dpi']
        assert all(abs(d-600.)<.02 for d in dpi)
        # A full RGB comparison also detects substituted or stale companion files.
        # A fresh document avoids changing the image downsampling cache by
        # decoding full-resolution XObjects during the independent crop check.
        with fitz.open(path) as fresh:
            pix=fresh[0].get_pixmap(dpi=600,alpha=False)
        assert hashlib.sha256(im.tobytes()).digest()==hashlib.sha256(pix.samples).digest()
        del pix
        black=black_pixels(im)
        grey=np.asarray(im.convert('L'))
        ink=float(np.count_nonzero(grey<245))/grey.size
        assert .005<ink<.8 and grey.min()<35
        assert not any((q<245).any() for q in (grey[0],grey[-1],grey[:,0],grey[:,-1]))
        for name,f in lay['frames'].items():
            axes[name]=dict(rect_pt=f['rect_pt'],width_pt=f['width_pt'],tick_length_pt=f['tick_length_pt'],color='#000000',
                            raster=line_pixels(black,f['rect_pt'],f['ticks'],width/pts[0],height/pts[1]))
    doc.close()
    return dict(pdf=rel(path),png=rel(png),pixels=[width,height],png_metadata_dpi=list(dpi),
                physical_mm=[round(z*25.4/72,3) for z in pts],rgb_matches_render=True,nonwhite_fraction=round(ink,6),
                pdf_sha256=sha(path),png_sha256=sha(png),text=vectors,frames=axes,alignment=alignment_record,
                collision=check['summary'],font_spacing_issues=sizes['spacing_issue_count'],images=photos,verdict='PASS')

def check_svg(path):
    data=path.read_bytes()
    report=svg_audit.audit_svg(data,min_pt=6.,max_pt=13.,max_width_mm=183.)
    # A panel is an exact crop at print scale. The default journal column presets
    # apply only to complete figures. For parts use the stricter exact canvas size.
    panel=path.parent.name=='panels'
    target_mm=(PAGES[path.stem].w*25.4/72 if panel else 182.88)
    assert report['auditable'] and abs(report['width_mm']-target_mm)<.001,report
    for f in report['findings']:
        assert panel and f['kind']=='canvas.width' and f['severity']=='WARN' and '89 mm or 183 mm' in f['message'],report
    root=ET.fromstring(data)
    texts=root.findall('.//{*}text')
    assert all(x.get('font-family') in ['SimSun','Times New Roman'] for x in texts)
    assert root.find('{*}metadata').text=='engineering_release: false'
    css=root.find('.//{*}style').text
    fontmap={}
    for family,weight,style,buf in re.findall(r'font-family:"([^"]+)";font-weight:(\d+);font-style:(\w+);src:url\("data:font/woff;base64,([a-zA-Z0-9+/=]+)"\)',css):
        font=TTFont(io.BytesIO(base64.b64decode(buf,validate=True)))
        assert font.flavor=='woff' and font['OS/2'].fsType in (0,8)
        assert font['name'].getDebugName(1)==family
        fontmap[family,weight,style]=font.getBestCmap()
    assert css.count('url(')==len(fontmap)
    for t in texts:
        key=t.get('font-family'),('700' if t.get('font-weight')=='bold' else '400'),t.get('font-style','normal')
        assert all(ord(c) in fontmap[key] for c in t.text or '')
    images=root.findall('.//{*}image')
    parent=path.stem.removesuffix('_vector')
    layout=load(WORK/(parent+'.layout.json'))
    assert Counter(''.join(t.text or '' for t in texts))==Counter(''.join(a['text'] for a in layout['labels']))
    assert len(images)==(5 if path.stem==FIG['55'] else 0)
    for n,r in zip(images,layout['images']):
        encoded=n.get('{http://www.w3.org/1999/xlink}href')
        assert encoded.startswith('data:image/png;base64,')
        with Image.open(io.BytesIO(base64.b64decode(encoded.split(',',1)[1],validate=True))) as im:
            assert hashlib.sha256(im.convert('RGB').tobytes()).hexdigest()==r['rgb_sha256']
    refpdf=path.with_suffix('.pdf') if path.parent.name=='panels' else OUT/(parent+'.pdf')
    with fitz.open(path) as rendered,fitz.open(refpdf) as reference:
        g=rendered[0]
        assert max(abs(a-b) for a,b in zip(g.rect,reference[0].rect))<.002
        shapes=g.get_drawings()
        assert shapes[0]['fill']==(1.,1.,1.)
        actual=shapes[1:]
        master=reference[0].get_drawings()
        for item,ref in zip(actual,master,strict=True):
            assert max(abs(a-b) for a,b in zip(item['rect'],ref['rect']))<.002
            for attr in ('fill','color'):
                if ref.get(attr) is not None:
                    assert item.get(attr) and math.dist(item[attr],ref[attr])<.0002
        vector_borders(g,layout)
    return dict(file=rel(path),sha256=sha(path),verdict='PASS',text_count=len(texts),embedded_images=len(images),
                print_width_mm=round(target_mm,5),width_criterion='panel at original scale' if panel else 'full figure',
                journal_preset_notes=[f['message'] for f in report['findings']],pdf_matching_vector_objects=len(actual),embedded_font_subsets=len(fontmap),
                vector_only=not images,minimum_pt=round(report['minimum_found_pt'],3),maximum_pt=round(report['maximum_found_pt'],3))

def check_sources():
    project=load(CHECK/'origin_project.json')
    workbook=load(CHECK/'workbook.json')
    registry=load(CHECK/'sources.json')
    assert registry['sources']==source_registry()
    assert sha(OUT/OPJU)==project['sha256'] and sha(OUT/XLSX)==workbook['sha256']
    assert (OUT/OPJU).read_bytes().startswith(b'CPYUA') and project['reopened_readonly']
    assert project['books']=={'Evidence':list(tables),'PlotData':list(PAGES)}
    assert set(p['page'] for p in project['graphs'])==set(PAGES)
    assert project['evidence_mismatches']==0 and all(v==1 for p in project['graphs'] for l in p['layers'] for v in l['ticks'].values())
    assert len(workbook['sheets'])==len(tables)+2 and workbook['checked_all_data_cells']
    with ZipFile(OUT/XLSX) as x:
        assert x.testzip() is None and len([n for n in x.namelist() if n.startswith('xl/worksheets/sheet') and n.endswith('.xml')])==len(tables)+2

def main():
    check_sources()
    docs=[OUT/(s+'.pdf') for s in FIG.values()]+[OUT/'panels'/(k+'.pdf') for k in PAGES if k!='G53']
    assert set(OUT.rglob('*.pdf'))==set(docs)
    assert set(OUT.rglob('*.png'))=={t.with_suffix('.png') for t in docs}
    for key in PAGES:
        print('Checking Origin raster and PDF geometry',key)
        NATIVE_GEOM[key]=native_geometry(key)
    res=[]
    for path in docs:
        print('Checking',path.stem)
        res.append(check_file(path))
    svg=[check_svg(p) for p in sorted(OUT.rglob('*.svg'))]
    assert len(svg)==len(docs)+1 and {Path(v['file']).stem for v in svg}=={t.stem for t in docs}|{FIG['55']+'_vector'}
    n=len(FIG)
    main_docs=res[:n]
    single_frames=[frame for t in main_docs for frame in t['frames'].values()]
    assert len(single_frames)==len(PAGES)
    assert {k for t in main_docs for k in t['frames']}==set(PAGES)
    colors,targets=audit_refinements()
    verdicts=Counter(t['verdict'] for t in targets.values())
    assert verdicts=={'PASS':7}
    stat=dict(targeted_pass=verdicts['PASS'],targeted_fail=verdicts['FAIL'],targeted_warn=verdicts['WARN'],
              palette_violations=colors['off_palette'],standalone_widths_verified=sum(x['width_criterion']=='panel at original scale' for x in svg),
              main_figures=n,standalone_graphs=len(docs)-n,pdf_png_pairs=len(docs),svg=len(svg),
              main_plot_frames=len(single_frames),axes_sides=4*len(single_frames),
              interior_major_ticks=sum(q['inward_ticks'] for f in single_frames for q in f['raster'].values()),
              readback_geometry_points_or_bars=sum(q['points_or_bars'] for q in NATIVE_GEOM.values()),
              nonrendered_zero_height_bars=sum(q['zero_bars'] for q in NATIVE_GEOM.values()),
              exact_interval_shapes=sum(q['asymmetric_intervals'] for q in NATIVE_GEOM.values()),
              max_anchor_error_pt=max(q['max_abs_anchor_or_limit_error_pt'] for q in NATIVE_GEOM.values()),
              main_glyphs=sum(t['text']['unicode_glyphs_checked'] for t in main_docs),
              minimum_font_pt=min(t['text']['font_pt_range'][0] for t in res),
              main_minimum_edge_clearance_pt=min(t['text']['minimum_text_inset_pt'] for t in main_docs),
              aligned_groups=sum(t['alignment'] is not None for t in res),
              collisions=sum(t['collision']['fail'] for t in res),warnings=sum(t['collision']['warn'] for t in res),
              clipping=0,wrong_fonts=0,broken_borders=0,wrong_tick_direction=0,verdict='PASS')
    report=dict(engineering_release=False,summary=stat,methods=['PyMuPDF '+fitz.VersionBind,'Pillow','audit_figure_collisions.py',
                'audit_panel_alignment.py','audit_pdf_text.py','audit_svg_schematic.py','refinement_audit.py'],
                palette=colors,targeted_checks=targets,
                origin_geometry=NATIVE_GEOM,figures=res,svg=svg)
    jwrite(CHECK/'figure_checks.json',report)
    print(json.dumps(stat,ensure_ascii=False))

if __name__=='__main__':main()
