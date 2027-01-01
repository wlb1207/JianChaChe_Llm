"""Targeted checks on the released vector objects and their independent 600 dpi renders."""
from __future__ import annotations
import json, math
from itertools import combinations,product
from pathlib import Path
from xml.etree import ElementTree as ET
import fitz
import numpy as np
from PIL import Image,ImageColor
from evidence import OUT,WORK,FIG,witnesses,views,cad,vv,front,learning,rawtime
from panels import (PAGES,INKS,BLUE,GREEN,RED,PURPLE,ICE,WHITE,BLACK,B01_SHIFT,walk_x,walk_err,
                    walk_label,frequency)
from vector_layout import palette

DOT=600/72
RGB={c:np.array(ImageColor.getrgb(c),dtype=np.int16) for c in (*INKS,WHITE,BLACK)}
def digits(x):return round(float(x),6)
def fmt(rect):return [digits(x) for x in rect]
def read(k):
    file=OUT/FIG[k]
    with fitz.open(file.with_suffix('.pdf')) as doc:
        dr=doc[0].get_drawings()
    lay=json.loads((WORK/(file.stem+'.layout.json')).read_text(encoding='utf-8'))
    with Image.open(file.with_suffix('.png')) as im:
        rgb=np.asarray(im)
    return dr,lay,rgb

def swatches():
    approved={*INKS,WHITE,BLACK}
    assert set(INKS)=={'#0F4D92','#B64342','#2A8C82','#A9C8E2','#7C3AED'}
    def strict(c):
        if c is None:return None
        s=palette(c)
        assert s in approved and math.dist(c,RGB[s]/255)<.00008,(s,c)
        return s
    objects=text_runs=paths=0
    used=set()
    for pdf in OUT.rglob('*.pdf'):
        with fitz.open(pdf) as doc:
            for item in doc[0].get_drawings():
                line,fill=map(strict,(item.get('color'),item.get('fill')))
                assert fill!=BLACK
                if line==BLACK:
                    assert abs(item['width']-.91)<.001 or abs(item['width']-.72)<.001
                    assert item['rect'].width==0 or item['rect'].height==0
                used.update([line,fill])
                objects+=1
            for run in doc[0].get_texttrace():
                strict(run['color'])
                text_runs+=1
    assert set(INKS)<=used
    for svg in OUT.rglob('*.svg'):
        root=ET.parse(svg)
        for el in root.iter():
            assert all(el.get(a) in approved|{'none','white',None} for a in ('stroke','fill')),(svg.stem,el.tag)
        for group in root.findall('.//{*}g'):
            name=group.get('id','')
            if name.split('_')[0] in PAGES or name.startswith('dimension_') or svg.stem==FIG['50']:
                for el in group.findall('.//{*}path'):
                    assert BLACK not in (el.get('fill'),el.get('stroke')),(name,svg.stem)
                    paths+=1
    return dict(series_palette=INKS,pdf_paths=objects,pdf_text_runs=text_runs,svg_data_and_mechanism_paths=paths,
                scope='Vector paths and text, excluding photograph pixels and edge antialiasing. White is paper or knockout.',
                off_palette=0,black_data_paths=0)

def fr(lay,key):return fitz.Rect(lay['frames'][key]['rect_pt'])
def inside(dr,r):return [d for d in dr if d['rect'] in r]
def point(d,marker):
    r=d['rect']
    return ((r.x0+r.x1)/2,r.y0+r.height*{3:2/3,4:1/3}.get(marker,.5))
def channel(rgb,pt,ink,pad=0,tol=4):
    x,y=(int(v*DOT) for v in pt)
    patch=rgb[y-pad:y+pad+1,x-pad:x+pad+1]
    return bool(np.any(np.max(np.abs(patch-RGB[ink]),axis=2)<=tol))
def inkcount(rgb,region,ink):
    x,y,u,v=[int(a*DOT) for a in region]
    return int(np.count_nonzero(np.max(np.abs(rgb[y:v+1,x:u+1]-RGB[ink]),axis=2)<=4))
def outer(d):
    w=(d.get('width') or 0)/2
    return d['rect']+(-w,-w,w,w)
def gap(u,v):
    a,b=outer(u),outer(v)
    return math.hypot(max(0,a.x0-b.x1,b.x0-a.x1),max(0,a.y0-b.y1,b.y0-a.y1))
def space(dots):
    g=min(gap(a,b) for a,b in combinations(dots,2))
    assert g>0,g
    return digits(g)
def check_dots(dr,lay,rgb,key,exclude=()):
    b=PAGES[key];box=fr(lay,key)
    dots=[d for d in inside(dr,box) if d['type']=='fs' and not any(d['rect'] in fr(lay,k) for k in exclude)]
    left=list(dots)
    anchors=[];errors=[]
    for p in b.plots:
        if p.kind not in ('scatter','series'):continue
        for x,y in zip(p.x,p.y,strict=True):
            expected=[box.x0-b.left+b.fx(x),box.y0-b.top+b.fy(y,p.right)]
            nearest=min(left,key=lambda d:math.dist(point(d,p.marker),expected))
            left.remove(nearest)
            a=point(nearest,p.marker)
            err=math.dist(a,expected)
            assert err<.15,(key,p.name,expected,a,err)
            errors.append(err)
            core=WHITE if p.role=='open' else p.color
            assert palette(nearest['fill'])==core and palette(nearest['color'])==(BLUE if p.color==ICE else p.color)
            assert channel(rgb,a,core,pad=1,tol=5),(key,p.name,a,core)
            anchors.append((p,x,y,a,nearest))
    assert not left and len(anchors)==len(dots)
    return dict(symbols=len(dots),minimum_outline_gap_pt=space(dots),max_position_error_pt=digits(max(errors)),
                verified_centres=len(anchors)),anchors

def hatch(dr,lay,rgb,key,indices,color,ink,slope):
    b=PAGES[key]
    frame=fr(lay,key)
    bars=[d for d in inside(dr,frame) if d['type']=='fs' and palette(d['fill'])==color and len(d['items'])==1]
    targets=[]
    for i in indices:
        cx=frame.x0-b.left+b.fx(b.plots[0].x[i])
        same=[sub for sub in bars if abs(point(sub,1)[0]-cx)<.12]
        assert len(same)==1
        targets.append(same[0]['rect'])
    marks=[d for d in inside(dr,frame) if d['type']=='s' and palette(d['color'])==ink and abs(d['width']-.51)<.001]
    expected=next(p for p in b.plots if p.role=='hatch' and p.bar_indices==indices)
    assert len(marks)==expected.x.count(None)
    counts=[];pixels=[]
    for r in targets:
        clip=fitz.Rect(r)+(.10,.10,-.10,-.10)
        strokes=[d for d in marks if outer(d) in clip]
        assert len(strokes)>=6,(key,i,r,len(strokes))
        for d in strokes:
            op,a,z=d['items'][0]
            assert op=='l' and len(d['items'])==1 and abs((z.y-a.y)/(z.x-a.x)-slope)<.10
        counts.append(len(strokes))
        pixels.append(inkcount(rgb,clip,ink))
    assert sum(counts)==len(marks) and min(pixels)>250,(key,counts,len(marks),pixels)
    def grey(c):return float(np.dot(RGB[c],[.299,.587,.114]))
    contrast=abs(grey(color)-grey(ink))
    assert contrast>60
    return dict(fill=color,stroke=ink,bar_slots=[i+1 for i in indices],strokes_per_bar=counts,
                slope_on_paper=slope,hatch_rgb_pixels=pixels,absolute_luma_difference=digits(contrast))

def requirements():
    dr,lay,rgb=read('41')
    h=hatch(dr,lay,rgb,'G41b',(1,4,7),RED,ICE,-1)
    legend=[d for d in dr if d['rect'].x0>260 and 22<d['rect'].y0<31 and palette(d['color'])==ICE]
    assert len(legend)>1
    return dict(single_model=h,legend_hatch_lines=len(legend))


def architecture():
    dr,lay,rgb=read('50')
    def require(rect,ink):
        match=[d for d in dr if math.dist(d['rect'],rect)<.001]
        assert len(match)==1 and palette(match[0]['color'])==ink
        return match[0]
    gate=require([13.8,111,482.2,173],BLUE)
    merge=require([124.25,281,371.75,295],GREEN)
    assert all(channel(rgb,p,c,1) for p,c in [((27,111),BLUE),((482.2,125),BLUE),((13.8,144),BLUE),
             ((220,173),BLUE),((223,295),GREEN),((124.25,303),GREEN),((371.75,291),GREEN)])
    assert len(merge['items'])==3
    assert all(palette(d['color'])!=BLACK and palette(d['fill'])!=BLACK for d in dr)
    title='入选方案原生复核'
    assert any(t['text']==title and t['bbox'][1]>310 for t in lay['labels'])
    return dict(gate_color=palette(gate['color']),merge_color=palette(merge['color']),verified_segments=7,verification_title=title)

def evolution():
    dr,lay,rgb=read('51')
    b=PAGES['G51a'];assert b.plots[0].colors==[RED,ICE,PURPLE,ICE,BLUE,GREEN]
    h1=hatch(dr,lay,rgb,'G51a',(1,),ICE,BLUE,-1)
    h2=hatch(dr,lay,rgb,'G51a',(2,),PURPLE,ICE,1)
    counts,dots=check_dots(dr,lay,rgb,'G51b')
    first=[d for d in dots if d[1]<1.5]
    assert len(first)==4 and counts['symbols']==4*len(learning)
    assert [p.marker for p,x,y,a,d in first]==[2,1,3,4]
    for (p,x,y,a,d),col in zip(first,[2,3,8,10],strict=True):
        assert p.y==[row[col] for row in learning]
        assert p.x[1:]==[row[1] for row in learning[1:]] and x==1+B01_SHIFT[col] and abs(x-1)<=.2+1.e-8
    return dict(nsga=h1,no_memory=h2,learning=counts,
                b01=[dict(series=p.name,category_displacement=digits(x-1),sealed_y=y,anchor_px=fmt([v*DOT for v in a]))
                     for p,x,y,a,d in first],b01_min_outline_gap_pt=space([d[-1] for d in first]))

def pareto():
    dr,lay,rgb=read('52')
    windows=['G52zoom','G52cost']
    main,dots=check_dots(dr,lay,rgb,'G52a',windows)
    assert {(x,y) for p,x,y,a,d in dots}==set(frequency)=={(row[3],row[5]) for row in front}
    per_window={}
    for key in windows:
        b=PAGES[key]
        q,u=check_dots(dr,lay,rgb,key)
        selected={(x,y) for x,y in frequency if b.xlim[0]<=x<=b.xlim[1] and b.ylim[0]<=y<=b.ylim[1]}
        assert {(x,y) for p,x,y,a,d in u}==selected
        per_window[key]=q
    band=sorted([(x,y,d) for p,x,y,a,d in dots if (x,y) in selected])
    assert len(band)==3 and all(palette(d['fill'])==GREEN for x,y,d in band)
    a,b=[outer(d) for x,y,d in band[:2]]
    x0,x1=math.ceil(a.x1*DOT),math.floor(b.x0*DOT)
    y0,y1=math.floor(min(a.y0,b.y0)*DOT),math.ceil(max(a.y1,b.y1)*DOT)
    clear=int(np.all(rgb[y0:y1,x0:x1,:]==255,axis=(0,2)).sum())
    assert clear>=2
    cols=[palette(d['fill']) for d in inside(dr,fr(lay,'G52b')) if d['type']=='fs']
    assert cols==[BLUE,GREEN,PURPLE]
    return dict(front_records=len(front),distinct_xy=main,insets=per_window,band_xy=[(x,y) for x,y,d in band],
                band_min_outline_gap_pt=space([d for x,y,d in band]),white_separator_columns_600dpi=clear,fixed_nsga=cols[-1])

def deviation():
    dr,lay,rgb=read('54')
    b=PAGES['G54b'];r=fr(lay,b.id)
    measured=next(row for row in vv if row[0]=='V5-N05' and row[2]=='f1_walk_hz')
    signed=100*(measured[5]-measured[4])/measured[4]
    assert abs(signed-walk_err)<1.e-10 and walk_label==f'{signed:.3f}%'.replace('-','−')
    assert walk_label in [n['text'] for n in lay['labels']]
    x=r.x0-b.left+b.fx(walk_x)
    y=r.y0-b.top+b.fy(0)
    z=r.y0-b.top+b.fy(signed)
    d=inside(dr,r)
    tiny=[u for u in d if u['type']=='f' and palette(u['fill'])==GREEN and u['rect'].x0<x<u['rect'].x1]
    assert len(tiny)==1
    bar=tiny[0];bb=bar['rect']
    assert abs(bb.y0-y)<.07 and abs(bb.y1-z)<.07 and abs(bb.height-(z-y))<.0001 and bb.height>0
    leaders=[u for u in d if u['type']=='s' and palette(u['color'])==GREEN and len(u['items'])==5]
    assert len(leaders)==1
    tip=leaders[0]['items'][1][-1]
    assert abs(tip.x-x)<.08 and 0<bb.y0-tip.y<.4
    baseline=next(u for u in dr if u['type']=='s' and abs(u['rect'].y0-y)<.07 and
                  abs(u['rect'].x0-r.x0)<.07 and abs(u['rect'].width-b.pw)<.07 and palette(u['color'])==BLUE)
    assert baseline['seqno']<bar['seqno'] and abs(baseline['rect'].y0-bb.y0)<.001
    n=inkcount(rgb,bb, GREEN)
    assert n>80 and channel(rgb,(bb.x0+2,bb.y1-.10),GREEN,1)
    return dict(case=measured[0],quantity=measured[2],relative_error_pct=measured[-1],label=walk_label,
                bar_ink=GREEN,bar_rect_pt=fmt(bb),visible_green_pixels_600dpi=n,exact_height_pt=digits(z-y),
                final_bar_height_pt=digits(bb.height),leader_tip_pt=fmt(tip),baseline_below_bar=True)


def composite():
    dr,lay,rgb=read('55')
    segments=[u for u in inside(dr,fr(lay,'G55b')) if u['type']=='s' and palette(u['color'])==BLUE]
    assert len(segments)>8 and all(abs(d['width']-.57)<.001 and len(d['items'])==1 for d in segments)
    assert all(math.dist(d['items'][0][1],d['items'][0][2])<3.5 for d in segments)
    labels={n['text'] for n in lay['labels']}
    assert '静态净空门槛 60 mm（非动态扫掠与工程放行）' in labels
    dims=[]
    for record,h in zip(witnesses,lay['dimensions'],strict=True):
        assert all(v==h[k] for k,v in record.items())
        view=views[h['view_index']]
        im=lay['images'][h['view_index']]
        assert im['name']==h['file'] and im['rect_pt']==h['image_rect_pt'] and im['crop_px']==h['crop_px']
        cam=view['camera']
        n=np.asarray(cam['eye'],float);n/=np.linalg.norm(n)
        side=np.cross([0.,1.,0.],n);side/=np.linalg.norm(side)
        basis=np.array([side,np.cross(side,n)])
        bounds=np.asarray(cam['output_px'],float)
        def project(q):
            return bounds/2+basis@(np.array(q)-cam['center_mm'])*bounds[1]/cam['height_mm']
        data=next(o for o in cad[h['case']]['occt']['obstacles'] if o['id']==h['obstacle'])
        f=data['witness']
        distances=math.dist(f['member_point_mm'],f['reference_point_mm'])
        assert abs(distances-data['occt_mm'])<1.e-7 and abs(distances-h['distance_mm'])<1.e-7
        assert data['required_mm']==h['limit_mm'] and f"{distances:.1f} mm" in labels
        # External check of the camera using all eight sealed obstacle corners.
        corners=product(*[(data['box'][a+'_min_mm'],data['box'][a+'_max_mm']) for a in 'xyz'])
        xy=np.array([project(p) for p in corners])
        bbox=np.r_[np.floor(xy.min(axis=0)),np.ceil(xy.max(axis=0))].astype(int).tolist()
        assert bbox==view['obstacle_projections'][h['obstacle']]['expected_xyxy_px']==h['box_px']
        rect=np.array(im['rect_pt']);crop=np.array(im['crop_px'])
        scale=(rect[2:]-rect[:2])/(crop[2:]-crop[:2])
        assert abs(scale[0]-scale[1])<1.e-9
        objects=inside(dr,fitz.Rect(rect.tolist()))
        ends=[point(d,2) for d in objects if palette(d['fill'])==GREEN and d['items'][0][0]=='c']
        shafts=[d['items'][0] for d in objects if palette(d['color'])==BLUE]
        heads=[d['items'] for d in objects if palette(d['fill'])==BLUE]
        assert len(ends)==2 and len(shafts)==1 and len(heads)==2
        error=[]
        for j,k in enumerate(('reference','member')):
            px=project(f[k+'_point_mm'])
            assert math.dist(px,h[k+'_px'])<1.e-6
            expected=rect[:2]+(px-crop[:2])*scale
            for actual in (ends[j],shafts[0][j+1],h[k+'_pt']):
                error.append(math.dist(actual,expected))
            assert channel(rgb,expected,GREEN,0)
            unit=(np.array(ends[1-j])-ends[j])/math.dist(*ends)
            assert len(heads[j])==3 and math.dist(heads[j][0][1],expected+unit)<.0001
            assert all(np.dot(np.array(list(p))-expected,unit)>1.5 for p in (heads[j][0][2],heads[j][1][2]))
        assert max(error)<.0001 and channel(rgb,np.mean(ends,axis=0),BLUE,0)
        ang=math.degrees(math.atan2(ends[1][1]-ends[0][1],ends[1][0]-ends[0][0]))
        assert abs(ang-h['direction_degrees'])<.001
        dims.append(dict(**h,endpoint_max_error_pt=digits(max(error)),angle_on_page_deg=digits(ang),
                         source_corner_bbox_px=bbox,heads_verified=len(heads),endpoint_cores_verified=2))
    wing=dims[-1]
    assert wing['file']=='v5_n05_05_left_wing_clearance.png' and wing['geometry']=='P16 toe'
    assert wing['delta_mm']==[130.,-50.,0.] and abs(math.hypot(130,50)-wing['distance_mm'])<1.e-8
    assert np.allclose(n,[0,0,1]) and abs(wing['angle_on_page_deg']-math.degrees(math.atan2(50,130)))<.001
    return dict(evaluation_dashes=len(segments),stroke=BLUE,stroke_pt=digits(segments[0]['width']),
                static_clearance_only=True,dimension_pairs=dims)

def drawing():
    dr,lay,rgb=read('61')
    test,dots=check_dots(dr,lay,rgb,'G61b')
    box=fr(lay,'G61b')
    marks=inside(dr,box)
    means=[d for d in marks if palette(d['color'])==RED]
    rim=[d for d in marks if palette(d['color'])==ICE]
    assert len(means)==3 and all(abs(d['width']-.38)<.001 and d['rect'].height<.001 for d in means)
    assert max(d['seqno'] for d in means)<min(d['seqno'] for p,x,y,a,d in dots)
    assert [p.color for p in PAGES['G61b'].plots if p.role=='open']==PAGES['G61a'].plots[0].colors[:3]==[GREEN,ICE,BLUE]
    assert len(dots)==len(rawtime)
    counts=[]
    for i,(ink,sym,t) in enumerate([(GREEN,2,'c'),(ICE,1,'re'),(BLUE,4,'l')],1):
        group=[r for r in dots if r[0].color==ink]
        method=group[0][0].name
        ys=[v[-1] for v in rawtime if v[0]==method]
        assert [r[2] for r in group]==ys and all(r[0].marker==sym and r[-1]['items'][0][0]==t for r in group)
        mean=math.fsum(ys)/len(ys);b=PAGES['G61b']
        assert abs(b.fy(mean)-b.top+box.y0-means[i-1]['rect'].y0)<.11
        if sym==1:
            assert len(rim)==len(group)
            for d,g in zip(rim,group,strict=True):
                under=g[-1]
                assert d['rect']==under['rect'] and d['seqno']>under['seqno'] and d['width']<under['width']
                assert palette(under['color'])==BLUE and abs(d['width']-.204)<.001
        counts.append(dict(method=method,n=len(ys),ink=ink,open_marker=['circle','square','down_triangle'][i-1],
                           mean_s=mean))
    key=[d for d in dr if d['rect'].x0>box.x0-12 and d['rect'].y1<box.y0]
    assert [(d['items'][0][0],palette(d['color']),palette(d['fill'])) for d in key]==[
        ('c',GREEN,WHITE),('re',BLUE,WHITE),('re',ICE,None),('l',BLUE,WHITE),('l',RED,None)]
    return dict(measurements=test,groups=counts,step_blue_outlines=len(rim),mean_lines=len(means),
                mean_stroke_pt=digits(means[0]['width']),means_drawn_first=True,legend_shapes_verified=3)

def audit_refinements():
    paint=swatches()
    outcomes={}
    for k,method in [('41',requirements),('50',architecture),('51',evolution),('52',pareto),('54',deviation),('55',composite),('61',drawing)]:
        evidence=method()
        outcomes[FIG[k]]=dict(verdict='PASS',**evidence)
        print('Target',FIG[k],outcomes[FIG[k]]['verdict'])
    assert len(outcomes)==7
    return paint,outcomes

if __name__=='__main__':
    colors,checks=audit_refinements()
    print(json.dumps(colors,ensure_ascii=False))
    print('Targeted checks',len(checks))
