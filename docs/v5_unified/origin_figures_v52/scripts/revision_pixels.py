"""Stage 4B follow-up. Check ink actually present on the saved page and audit the exact source crops."""
from __future__ import annotations
import sys,math,hashlib,io,json,base64
from pathlib import Path
from xml.etree import ElementTree as ET
from itertools import combinations
from collections import Counter
import fitz
import numpy as np
from PIL import Image,PngImagePlugin,ImageColor
from evidence import OUT,AUDIT,FIG,views,sscheck,ssframe,load,sha,jwrite
import evidence as ev
from guard import layoutfile
from panels import GREEN,BLUE,BLACK,PURPLE,PAGES,OFFSETS,turn_rank,values
from vector_layout import palette,find_vendor_markers
from composite import locate
D=600/72
ZOOM=AUDIT/'zoom'
REPORT=AUDIT/'revision_pixels.json'
def rounded(x):return round(float(x),6)
def rgb(c):return np.array(ImageColor.getrgb(c),dtype=np.int16)
def mask(im,c):
    return np.all(im==rgb(c),axis=2)
def rect(box,margin=0):
    x,y,u,v=box
    return tuple(map(int,(math.floor(x*D-margin),math.floor(y*D-margin),math.ceil(u*D+margin),math.ceil(v*D+margin))))
def patch(im,box):
    x,y,u,v=box
    assert 0<=x<u<=im.shape[1] and 0<=y<v<=im.shape[0]
    return im[y:v,x:u]
def ink(im,box,c):
    y,x=np.where(mask(patch(im,box),c))
    assert len(x)>0,(box,c)
    return dict(pixels=len(x),center_x=rounded((x.min()+x.max()+1)/2+box[0]),
        box_inclusive=[int(x.min())+box[0],int(y.min())+box[1],int(x.max())+box[0],int(y.max())+box[1]])
def label(layout,text,panel):
    t,=[m for m in layout['labels'] if m['text']==text and m['group']==panel]
    return t['bbox']
def point(key,x,y):
    b=PAGES[key]
    ox,oy=OFFSETS[key]
    return (ox+b.fx(x))*D,(oy+b.fy(y))*D
def image_record(code,independent=False):
    path=OUT/(FIG[code]+'.png')
    with Image.open(path) as im:
        assert im.mode=='RGB' and all(abs(d-600)<.01 for d in im.info['dpi'])
        data=np.asarray(im)
    if independent:
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(path.with_suffix('.pdf')) as doc:
            page=doc[0]
            # PDFium ceils both buffer extents. Match the exact PNG dimensions
            # despite small floating point differences in MediaBox serialization.
            w,h=page.get_size()
            scale=min((data.shape[1]-.0001)/w,(data.shape[0]-.0001)/h)
            assert abs(scale*72-600)<.001
            bm=page.render(scale=scale)
            ref=np.asarray(bm.to_pil().convert('RGB'))
            bm.close();page.close()
        assert ref.shape==data.shape
        data=ref
    layout=load(layoutfile(FIG[code]))
    with fitz.open(path.with_suffix('.pdf')) as doc:
        paths=doc[0].get_drawings()
    return data,layout,paths
def raster_digest(data):
    return hashlib.sha256(np.ascontiguousarray(data).tobytes()).hexdigest()
class Proofs:
    def __init__(self,write,independent=False):
        self.independent=independent
        self.write=write
        self.out={}
        if write:ZOOM.mkdir(exist_ok=True)
    def save(self,name,source,im,box,mag=2):
        # Integer nearest-neighbor magnification. No drawn guides, arrows or retouched pixels.
        if self.independent:return
        box=[int(v) for v in box]
        src=patch(im,box)
        p=ZOOM/(name+'.png')
        if self.write:
            img=Image.fromarray(src)
            img=img.resize((img.width*mag,img.height*mag),Image.Resampling.NEAREST)
            tags=PngImagePlugin.PngInfo()
            tags.add_text('engineering_release','false')
            tags.add_text('Description','Inspection only. Integer nearest-neighbor crop.')
            for level in (7,9,6,5,8):
                buf=io.BytesIO()
                img.save(buf,format='PNG',compress_level=level,pnginfo=tags)
                if not find_vendor_markers(buf.getvalue().decode('utf8','ignore')):break
            else:raise ValueError(name)
            p.write_bytes(buf.getvalue())
        with Image.open(p) as saved:
            assert saved.size==(src.shape[1]*mag,src.shape[0]*mag)
            assert saved.info['engineering_release']=='false'
            arr=np.asarray(saved)
            for i in range(mag):
                for j in range(mag):assert np.array_equal(arr[i::mag,j::mag],src)
        self.out[name]=dict(file=p.relative_to(OUT).as_posix(),crop_xyxy_exclusive=box,magnification=mag,
            source=source,crop_rgb_sha256=raster_digest(src),sha256=sha(p),readback_pixel_identical=True)
def wilson(proofs):
    im,lay,paths=image_record('51',proofs.independent)
    key='P51A'
    b=PAGES[key]
    x,zero=point(key,len(ev.arm_stats),0)
    cx,cy=map(round,(x,zero));base=round(b.bottom*D)
    assert b.ylim[0]<0 and min(values(b.ylim))==0 and ev.arm_stats[-1][4]==ev.arm_stats[-1][5]==0
    assert 40<base-zero<50
    # Detect both cap ends independently of the centre line. Include antialias
    # for the white gap count, but require a wide fully saturated stroke.
    caprect=(cx-65,cy-8,cx+65,cy+9)
    cut=patch(im,caprect)
    widths=mask(cut,BLUE).sum(1)
    valid=np.flatnonzero(widths>90)+caprect[1]
    assert len(valid)>=4
    full=np.ptp(cut,axis=2)>0
    ys=np.flatnonzero(full.sum(1)>80)+caprect[1]
    assert len(ys)>=len(valid) and max(np.diff(ys))==1
    yend=int(ys[-1])
    assert abs((ys[0]+ys[-1]+1)/2-zero)<1.
    offset=base-12
    frame=np.where(np.min(im[offset:base+8,cx-60:cx+61,:],axis=2).max(axis=1)<255)[0]+offset
    tick_y=np.where(np.min(im[yend+1:base,cx-4:cx+5,:],axis=(1,2))<255)[0]+yend+1
    assert len(frame)>=6 and len(tick_y)>10
    fg=int(frame[0])-yend-1
    tg=int(tick_y[0])-yend-1
    assert 40<=fg<=50 and tg>=15,(fg,tg)
    assert np.all(im[yend+1:int(frame[0]),cx-43:cx-13]==255)
    assert np.all(im[yend+1:int(tick_y[0]),cx-45:cx+45]==255)
    bars=[q for q in paths if q['type']=='fs' and q['rect'] in fitz.Rect(lay['frames'][key]['rect_pt'])]
    assert len(bars)==len(ev.arm_stats)-1
    bases=[q['rect'].y1*D for q in bars]
    assert max(abs(y-zero) for y in bases)<1.
    assert max(abs(y-(ys[0]+ys[-1]+1)/2) for y in bases)<1.
    line=next(q for q in paths if q['type']=='s' and q.get('color') and palette(q['color'])==BLUE
              and q['rect'].width>10 and abs(q['rect'].y1*D-zero)<1 and q['rect'].x0*D<cx<q['rect'].x1*D)
    assert abs(line['rect'].y0*D-point(key,len(ev.arm_stats),ev.arm_stats[-1][6])[1])<1.
    t=label(lay,f'{ev.pi[3][4]:.2f}%','P51B')
    tag=ink(im,rect(t),GREEN)
    assert tag['pixels']>100 and not mask(patch(im,rect(t)),BLUE).any()
    proofs.save('01_Wilson_0',FIG['51'],im,(cx-223,int(line['rect'].y0*D)-130,cx+224,base+126),3)
    a,b1,c,d=rect(t,90)
    proofs.save('01b_PI_GP',FIG['51'],im,(a,b1-44,c,d+10),2)
    return dict(verdict='PASS',axis=list(b.ylim),tick_labels=values(b.ylim),ci_percent=ev.arm_stats[-1][5:7],
        zero_to_axis_center_px=rounded((frame[0]+frame[-1]-ys[0]-ys[-1])/2),zero_to_axis_layout_px=rounded(b.bottom*D-zero),
        cap_rows_inclusive=[int(ys[0]),yend],bottom_frame_first_ink_row=int(frame[0]),inward_tick_first_ink_row=int(tick_y[0]),
        clear_rows_frame=fg,clear_rows_tick=tg,solid_cap_width_px=int(widths.max()),
        nonzero_bars=len(bases),max_bar_base_error_px=rounded(max(abs(y-zero) for y in bases)),
        label_71_43_color=GREEN,label_71_43_exact_rgb_pixels=tag['pixels'])
def midpoint(proofs):
    im,lay,paths=image_record('53',proofs.independent)
    b=PAGES['P53R']
    row=next(r for r in ev.regrets if r[0].endswith('N03'))
    a,c=b.plots[:2]
    assert a.y[2]==c.y[2]==row[1]==row[2]
    mark=[]
    for spec in (a,c):
        x,y=point(b.id,spec.x[2],spec.y[2])
        zone=(round(x)-32,round(y)-39,round(x)+32,round(y)+25)
        m=ink(im,zone,spec.color)
        assert abs(m['center_x']-x)<1
        mark.append(m)
    t=label(lay,f'{row[1]:.4f}',b.id)
    black=ink(im,rect(t,2),BLACK)
    target=sum(q['center_x'] for q in mark)/2
    err=abs(black['center_x']-target)
    assert err<=1.0
    dx=abs((t[0]+t[2])/2-(sum(point(b.id,s.x[2],s.y[2])[0] for s in (a,c))/2)/D)
    assert dx<.001
    vgap=min(m['box_inclusive'][1] for m in mark)-black['box_inclusive'][3]-1
    assert vgap>10
    proofs.save('04_N03_shared',FIG['53'],im,(int(target)-144,rect(t)[1]-38,int(target)+145,mark[0]['box_inclusive'][3]+39),4)
    return dict(verdict='PASS',value=row[1],marker_ink=mark,label_ink=black,target_midpoint_px=target,
                layout_midpoint_error_pt=rounded(dx),ink_midpoint_error_px=rounded(err),
                ink_midpoint_error_pt=rounded(err/D),clear_label_to_markers_px=vgap)
def endpoint(proofs):
    im,lay,paths=image_record('54',proofs.independent)
    key='P54R'
    box=fitz.Rect(lay['frames'][key]['rect_pt'])
    series=ev.ratios['V5-N05']
    last=len(series)
    assert last==132 and series[-1]==min(series)
    cx,cy=point(key,last,series[-1])
    dot,=[p for p in paths if p['type']=='fs' and p['rect'] in box and palette(p['fill'])==GREEN]
    r=dot['rect']
    vx,vy=(r.x0+r.x1)*D*.5,(r.y0+r.y1)*D*.5
    assert math.dist((vx,vy),(cx,cy))<1.0
    radius=(r.width+dot['width'])*D*.5
    assert 20<radius<33
    x,y=map(int,(cx,cy))
    yy,xx=np.mgrid[y-40:y+41,x-42:x+43]
    g=mask(im[y-40:y+41,x-42:x+43],GREEN)
    distance=np.hypot(xx+.5-vx,yy+.5-vy)
    assert np.all(g[distance<radius-1.25])
    fill_count=int(np.count_nonzero(g & (distance<=radius)))
    assert fill_count>1400
    # Check every terminal rank, plus the rendered segments between observations.
    def seen(pt):
        u,v=map(int,pt)
        return bool(mask(im[v-1:v+2,u-1:u+2],GREEN).any())
    samples=[point(key,i,series[i-1]) for i in range(turn_rank,last+1)]
    hits={str(i):seen(q) for i,q in enumerate(samples,turn_rank)}
    assert all(hits.values()) and turn_rank<=127
    dense=[q for a,b in zip(samples,samples[1:]) for q in np.linspace(a,b,1+math.ceil(math.dist(a,b)*2))]
    assert all(map(seen,dense))
    assert all(np.array_equal(im[int(q[1]),int(q[0])],rgb(GREEN)) for q in samples[-5:])
    lines=[d for d in paths if d['type']=='s' and d['rect'] in box and palette(d['color'])==GREEN]
    end=next(d for d in lines if abs(d['rect'].x1*D-vx)<1)
    assert abs(end['rect'].y1*D-vy)<1 and abs(end['rect'].x0*D-samples[0][0])<1
    # The factor is unchanged and its stroke is interrupted only near the actual minimum.
    _,ref_y=point(key,last,ev.fpoint)
    zone=(x-180,round(ref_y)-10,x+180,round(ref_y)+10)
    py,px=np.where(mask(patch(im,zone),PURPLE))
    px=px+zone[0]+.5;py=py+zone[1]+.5
    assert (px<vx).any() and (px>vx).any()
    clear=float(np.hypot(px-vx,py-vy).min())-radius-.71
    assert clear>=12 and abs(np.mean(py)-ref_y)<1.0
    green_text=ink(im,rect(label(lay,f'min = {series[-1]:.4f}',key),1),GREEN)
    purple_text=ink(im,rect(label(lay,f'逐点  {ev.fpoint:.3f}',key),1),PURPLE)
    upper=green_text['box_inclusive'];lower=purple_text['box_inclusive']
    assert upper[0]>vx+radius and upper[3]<min(py)-10 and lower[1]>max(py)+10
    assert min(upper[0],lower[0])>vx+radius+10
    raw=load(AUDIT/'origin_project.json')['revision_readback'][key]
    assert raw['ranks']==last and raw['rank_value_mismatches']==0
    assert raw['solid_tail_from']==turn_rank and raw['solid_tail_through']==last
    assert abs(raw['terminal_ratio']-series[-1])<1.e-12 and abs(raw['polyline_end']-series[-1])<1e-12
    proofs.save('02_N05_terminal',FIG['54'],im,(x-228,round(samples[0][1])-60,max(upper[2],lower[2])+65,lower[3]+20),2)
    return dict(verdict='PASS',ratio=series[-1],rank=last,series_count=len(series),rank_value_mismatches=0,
                theoretical_center_px=[rounded(cx),rounded(cy)],marker_center_px=[rounded(vx),rounded(vy)],
                actual_marker_error_px=rounded(math.dist((cx,cy),(vx,vy))),disk_exact_green_pixels=fill_count,
                fully_visible_terminal_ranks=hits,continuous_trace_samples=len(dense),inspection_radius_px=1,
                last_five_center_pixels_exact=True,conservative_factor=ev.fpoint,lower_bound_ink_gap_to_purple_px=rounded(clear),
                min_label_clear_of_reference=True,terminal_label=green_text,factor_label=purple_text)
def tower(proofs,im,lay):
    frame=lay['images'][0]
    raw=views[0]['file']
    assert sha(raw)==ssframe['sha256']==frame['source_sha256']
    with Image.open(raw) as f:source=np.asarray(f.convert('RGB'))
    assert raster_digest(source)==ssframe['resolved_rgb_sha256']
    assert raster_digest(patch(source,frame['crop_px']))==frame['rgb_sha256']
    def project(x,y):
        return tuple(int(t*D) for t in locate(frame,(x+.5,y+.5)))
    axes={}
    for name,col in sscheck['continuous_columns'].items():
        u=col['x'];y0,y1=col['y_inclusive']
        assert y1-y0+1==col['connected_rows']==48
        test=source[y0:y1+1,u].min(axis=1)
        assert int(test.max())<234
        # The 4K crop is placed at its native aspect and printed at 600 dpi.
        # Map all 48 source pixel centres; several can share a destination row.
        mapped=[project(u,v) for v in range(y0,y1+1)]
        xs=set(t[0] for t in mapped);ys=sorted(set(t[1] for t in mapped))
        assert len(xs)==1 and np.all(np.diff(ys)==1)
        xx,=xs
        check=im[ys,xx,:].min(axis=1)
        assert int(check.max())<234
        axes[name]=dict(source_column=u,source_rows=len(test),white_rows_source=int(np.count_nonzero(test==255)),
            source_max_darkest_channel=int(test.max()),printed_column=xx,printed_rows_inclusive=[ys[0],ys[-1]],
            distinct_printed_rows=len(ys),printed_max_darkest_channel=int(check.max()),
            white_rows_printed=int(np.count_nonzero(check==255)),printed_samples_connected=len(mapped))
    spans={}
    for field in ('bar_full_contact_xyxy_inclusive','lower_rail_full_contact_xyxy_inclusive'):
        x,y,u,v=sscheck[field]
        assert source[y:v+1,x:u+1,:].min(axis=2).max()<234
        a,b=project(x,y);c,d=project(u,v)
        assert sorted(r['printed_column'] for r in axes.values())==[a,c]
        band=im[b:d+1,a:c+1,:].min(axis=2)
        assert int(band.max())<234
        spans[field]=dict(source=[x,y,u,v],printed=[a,b,c,d],all_columns_connected=True)
    x,y,u,v=sscheck['crop_xyxy_inclusive'];roi=(x,y,u+1,v+1)
    assert raster_digest(patch(source,roi))==sscheck['new_roi_rgb_sha256']
    # Confirm the crops in both publication carriers, independently of the layout file.
    with fitz.open(OUT/(FIG['55']+'.pdf')) as doc:
        item,=[d for d in doc[0].get_image_info(xrefs=True) if max(abs(f-g) for f,g in zip(d['bbox'],frame['rect_pt']))<.002]
        pixmap=fitz.Pixmap(doc,item['xref'])
        assert hashlib.sha256(pixmap.samples).hexdigest()==frame['rgb_sha256']
    tree=ET.parse(OUT/(FIG['55']+'.svg'))
    elem=tree.findall('.//{*}image')[0]
    payload=next(v for k,v in elem.attrib.items() if k.endswith('href')).split(',',1)[1]
    with Image.open(io.BytesIO(base64.b64decode(payload,validate=True))) as photo:
        assert hashlib.sha256(photo.convert('RGB').tobytes()).hexdigest()==frame['rgb_sha256']
    proofs.save('03a_B08_source',raw.name,source,roi,12)
    a,b=project(x,y);c,d=project(u,v)
    proofs.save('03b_B08_print',FIG['55'],im,(a-12,b-3,c+13,d+17),10)
    ss=views[0]['supersampling']
    return dict(verdict='PASS',sampling_grid=ss['grid_px'],scale_per_axis=ss['scale_per_axis'],tiles=ss['tile_count'],
                source_file=raw.name,source_sha256=sha(raw),resolved_rgb_sha256=raster_digest(source),
                photo_crop_rgb_sha256=frame['rgb_sha256'],pdf_and_svg_match=True,applied_pixel_edits=False,
                continuous_supports=axes,cross_member='P02201',four_connected_to_both_stiles=True,
                horizontal_spans=spans,all_white_gap_rows=0)
def web(proofs,im,lay,paths):
    tag=lay['web_locator']
    view=views[2]
    frame=lay['images'][2]
    expected=[locate(frame,ev.camera_projection(view,r['world_origin_mm'])) for r in ev.web_posts]
    assert tag['post_ids']==[r['instance_id'] for r in ev.web_posts]
    assert tag['labels']==['Warren','双 X','Warren']
    assert np.allclose(expected,tag['projected_posts_pt'],rtol=0,atol=1e-9)
    x0,x1,x2=[p[0] for p in expected]
    assert abs(x1-tag['anchor_pt'][0])<.001
    words=[r for r in lay['labels'] if r['group']=='P55B' and r['text'] in tag['labels']]
    assert [r['text'] for r in words]==tag['labels']
    assert abs((words[1]['bbox'][0]+words[1]['bbox'][2])/2-x1)<1.e-6
    ink_counts=[ink(im,rect(r['bbox']),col)['pixels'] for r,col in zip(words,[BLUE,GREEN,BLUE],strict=True)]
    boxes=[fitz.Rect(r['bbox']) for r in words]
    segments=tag['segments']
    hits=0
    for spec in segments:
        pts=spec['points_pt']
        rect1=fitz.Rect(min(p[0] for p in pts),min(p[1] for p in pts),max(p[0] for p in pts),max(p[1] for p in pts))
        actual,=[d for d in paths if d['type']=='s' and d.get('color') and palette(d['color'])==spec['ink']
                  and max(abs(q-e) for q,e in zip(d['rect'],rect1))<.001]
        assert abs(actual['width']-spec['width_pt'])<.001
        assert len(actual['items'])==len(pts)-1
        for item,p,q in zip(actual['items'],pts[:-1],pts[1:],strict=True):
            assert item[0]=='l' and math.dist(p,item[1])<.001 and math.dist(q,item[2])<.001
            for xx,yy in np.linspace(np.array(p)*D,np.array(q)*D,1+round(math.dist(p,q)*D)):
                u,v=int(xx),int(yy)
                assert mask(im[v-1:v+2,u-1:u+2],spec['ink']).any()
                hits+=1
        pad=spec['width_pt']/2
        boxes.append(rect1+(-pad,-pad,pad,pad))
    bracket=segments[-1]['points_pt']
    assert abs(bracket[0][0]-x0)<.001 and abs(bracket[-1][0]-x2)<.001
    assert all(not r.intersects(s) for r,s in combinations(boxes[:3],2))
    assert all(not r.intersects(s) for r in boxes[:3] for s in boxes[3:])
    for w in lay['labels']:
        if w not in words:assert not any(r.intersects(fitz.Rect(w['bbox'])) for r in boxes)
    # The one-point padded footprint of every added item must contain only
    # paper pixels on the uncropped CAD source. Measure extra air as well.
    with Image.open(view['file']) as im7:source=np.array(im7.convert('RGB'))
    X,Y,_,_=frame['rect_pt'];i0,j0,_,_=frame['crop_px']
    factor=frame['effective_ppi']/72
    def clean(r,pad):
        a=math.floor(i0+(r.x0-X-pad)*factor);b=math.floor(j0+(r.y0-Y-pad)*factor)
        c=math.ceil(i0+(r.x1-X+pad)*factor);d=math.ceil(j0+(r.y1-Y+pad)*factor)
        return bool(np.all(patch(source,[a,b,c,d])==255))
    assert all(clean(r,1.) for r in boxes)
    halo=[]
    for q in boxes:
        lo,hi=1.,15.
        for j in range(13):
            mid=.5*(lo+hi)
            if clean(q,mid):lo=mid
            else:hi=mid
        halo.append(math.floor(lo*100)/100)
    limits=[d['bbox'] for d in words]
    a,b,c,d=rect([limits[0][0]-5,limits[0][1]-2.1,limits[2][2]+5,expected[1][1]+14])
    proofs.save('05_B07_web',FIG['55'],im,(a,b,c,d),2)
    return dict(verdict='PASS',web=tag['web_topology'],post_ids=tag['post_ids'],sampled_leader_pixels=hits,
        text_ink_pixels=ink_counts,anchor_error_pt=rounded(abs(x1-tag['anchor_pt'][0])),
        projected_zone_limits_x_pt=[rounded(x0),rounded(x2)],underlying_white_padding_at_least_pt=min(halo),
        source_member_collisions=0,text_collisions=0,segments_match_pdf=True)
def checks_on(proofs):
    stats={}
    stats['FAIL-01']=wilson(proofs)
    stats['FAIL-02']=endpoint(proofs)
    im,lay,paths=image_record('55',proofs.independent)
    stats['FAIL-03']=tower(proofs,im,lay)
    stats['WARN-01']=midpoint(proofs)
    stats['P2-02']=web(proofs,im,lay,paths)
    assert len(stats)==5 and all(t['verdict']=='PASS' for t in stats.values())
    return stats
def delta_regions(code):
    # Fixed inspection windows in final 600 dpi page coordinates. Excludes
    # other panel labels, adjacent plots and unrelated geometry.
    return {'51':[(145,325,4222,1352),(1730,2345,1951,2420)],'52':[],
            '53':[(3072,843,3278,920)],
            '54':[(3400,1048,4196,1205),(3708,1220,4020,1297)],
            '55':[(310,170,4010,1085),(790,3080,1535,3170),(1065,3180,1254,3310)]}[code]
def stable_field(data,regions):
    clean=data.copy()
    for bounds in regions:
        patch(clean,bounds)[:]=0
    return raster_digest(clean)
def compare_initial():
    from guard import PUB
    old=load(AUDIT/'revision_baseline.json')
    assert OUT.parent==PUB and OUT.name=='_rev4b' and sha(PUB/'SHA256SUMS_LF')==old['previous_sha256sums']
    rec={}
    for code,n in FIG.items():
        p=PUB/(n+'.png')
        assert sha(p)==old['prior_figures'][p.name]
        with Image.open(p) as f:prior=np.asarray(f)
        with Image.open(OUT/p.name) as f:current=np.asarray(f)
        assert prior.shape==current.shape
        changed=np.any(prior!=current,axis=2)
        regions=delta_regions(code)
        per=[]
        for rect1 in regions:
            window=patch(changed,rect1)
            yy,xx=np.where(window)
            assert len(yy)
            per.append(dict(allowed_window_exclusive=list(rect1),pixels=len(xx),
                difference_bbox_inclusive=[int(xx.min())+rect1[0],int(yy.min())+rect1[1],int(xx.max())+rect1[0],int(yy.max())+rect1[1]]))
        outside=int(changed.sum())-sum(v['pixels'] for v in per)
        assert outside==0
        field=stable_field(prior,regions)
        assert field==stable_field(current,regions)
        rec[code]=dict(prior_png_sha256=sha(p),revised_png_sha256=sha(OUT/p.name),
            allowed_regions=per,total_different_pixels=int(changed.sum()),outside_changed_pixels=outside,
            rgb_digest_with_allowed_windows_zeroed=field)
        del prior,current,changed
    jwrite(AUDIT/'revision_delta.json',dict(verdict='PASS',figures=rec,
        units='600 dpi PNG. Zero-based pixels from upper left. Hash covers RGB outside the approved change regions.'))
def check_delta():
    ref=load(AUDIT/'revision_baseline.json')
    d=load(AUDIT/'revision_delta.json')
    for code,n in FIG.items():
        t=d['figures'][code]
        assert t['outside_changed_pixels']==0 and t['prior_png_sha256']==ref['prior_figures'][n+'.png']
        assert t['revised_png_sha256']==sha(OUT/(n+'.png'))
        with Image.open(OUT/(n+'.png')) as image:im=np.asarray(image)
        assert t['rgb_digest_with_allowed_windows_zeroed']==stable_field(im,delta_regions(code))
        assert t['total_different_pixels']==sum(v['pixels'] for v in t['allowed_regions'])
        assert [q['allowed_window_exclusive'] for q in t['allowed_regions']]==[list(q) for q in delta_regions(code)]
        del im
    return d['verdict']=='PASS'
def audit(write=False):
    proofs=Proofs(write)
    stats=checks_on(proofs)
    independent=checks_on(Proofs(False,True))
    assert set(ZOOM.glob('*.png'))=={OUT/k['file'] for k in proofs.out.values()}
    checks=load(AUDIT/'figure_checks.json')
    assert all(o['png_sha256']==sha(OUT/o['png']) for o in checks['figures'])
    s=load(AUDIT/'sources.json')
    assert s==ev.source_report()
    baseline=AUDIT/'revision_baseline.json'
    unchanged=None
    if baseline.exists():
        old=load(baseline)
        if write and not (AUDIT/'revision_delta.json').exists():compare_initial()
        assert check_delta()
        assert all(sha(OUT/f)==d for f,d in old['fig52_preserved'].items())
        changed=[k for k,v in s['tables'].items() if v['content_digest']!=old['table_digests'][k]]
        assert changed==['Views'] and old['domains']==s['domains']
        assert set(old['table_digests'])==set(s['tables'])
        assert {k for k,v in old['input_digests'].items() if s['sources'][k]['sha256']!=v}=={'IMG1','I','C'}
        assert s['sources']['IMG1']['sha256']==ssframe['sha256'] and ssframe['original_png_sha256']==old['input_digests']['IMG1']
        unchanged=dict(previous_sha256sums=old['previous_sha256sums'],fig52_pdf_png_svg_byte_identical=True,
                change_audit='audit/revision_delta.json',unrelated_pixels_changed=0,
                changed_data_tables=changed,unchanged_data_tables=len(s['tables'])-len(changed),scientific_summary_unchanged=True)
    obj=dict(engineering_release=False,verdict='PASS',requested_items=5,passed=len(stats),failed=0,warnings=0,
             coordinate_system='Upper left. Pixel coordinates are zero based. Ink midpoints use pixel edges.',
             method='Saved 600 dpi figures, exact palette cores, white clearance incl. antialiasing, native geometry and original CAD RGB.',
             cases=stats,independent_pdfium_600dpi=independent,zoom_proofs=proofs.out,prior_bundle_comparison=unchanged)
    if write:jwrite(REPORT,obj)
    else:assert obj==load(REPORT)
    print('Revision PASS',len(stats),'items,',len(proofs.out),'unmodified integer magnifications')
    print('Wilson (px)',stats['FAIL-01']['clear_rows_frame'],stats['FAIL-01']['clear_rows_tick'],
          'terminal RGB pixels',stats['FAIL-02']['disk_exact_green_pixels'],'tower gaps',stats['FAIL-03']['all_white_gap_rows'],
          'midpoint error (px)',stats['WARN-01']['ink_midpoint_error_px'],'web padding (pt)',stats['P2-02']['underlying_white_padding_at_least_pt'])
if __name__=='__main__':
    if sys.argv[1:] not in (['--verify'],['--write']):raise SystemExit('Choose --verify or --write.')
    audit(sys.argv[1:]==['--write'])
