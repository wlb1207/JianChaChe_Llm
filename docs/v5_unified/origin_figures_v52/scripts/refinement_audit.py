"""Targeted checks on the released vector objects and their independent 600 dpi renders."""
from __future__ import annotations
import json, math
from itertools import combinations,product
from pathlib import Path
from xml.etree import ElementTree as ET
import fitz
import numpy as np
from PIL import Image,ImageColor
import evidence as ev
from evidence import OUT,WORK,FIG,witnesses,views,cad
from panels import PAGES,INKS,BLUE,GREEN,RED,PURPLE,ICE,WHITE,BLACK,OFFSETS
from composite import locate
from guard import layoutfile
from vector_layout import palette

DOT=600/72
RGB={c:np.array(ImageColor.getrgb(c),dtype=np.int16) for c in (*INKS,WHITE,BLACK)}
def digits(x):return round(float(x),6)
def fmt(rect):return [digits(x) for x in rect]
def read(k):
    file=OUT/FIG[k]
    with fitz.open(file.with_suffix('.pdf')) as doc:
        dr=doc[0].get_drawings()
    lay=json.loads(layoutfile(file.stem).read_text(encoding='utf-8'))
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
    for pdf in OUT.glob('*.pdf'):
        with fitz.open(pdf) as doc:
            for item in doc[0].get_drawings():
                line,fill=map(strict,(item.get('color'),item.get('fill')))
                assert fill!=BLACK
                if line==BLACK:
                    assert abs(item['width']-.91)<.001 or abs(item['width']-.72)<.001
                    if item['rect'].width and item['rect'].height:
                        assert pdf.stem==FIG['55'] and item['items'][0][0]=='re'
                used.update([line,fill])
                objects+=1
            for run in doc[0].get_texttrace():
                strict(run['color'])
                text_runs+=1
    assert set(INKS)<=used
    for svg in [*OUT.glob('*.svg'),*(OUT/'layers').glob('*.svg'),*(OUT/'vectors').glob('*.svg')]:
        root=ET.parse(svg)
        for el in root.iter():
            assert all(el.get(a) in approved|{'none','white',None} for a in ('stroke','fill')),(svg.stem,el.tag)
        for group in root.findall('.//{*}g'):
            name=group.get('id','')
            if name.split('_')[0] in PAGES or name.startswith(('static_witness_dimension','locator_')):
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
    if len(dots)==1:return None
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
            assert max(abs(u-v) for u,v in zip(a,expected))<.2,(key,p.name,expected,a,err)
            errors.append(max(abs(u-v) for u,v in zip(a,expected)))
            core=WHITE if p.role=='open' else p.color
            assert palette(nearest['fill'])==core and palette(nearest['color'])==(BLUE if p.color==ICE else p.color)
            assert channel(rgb,a,core,pad=1,tol=5),(key,p.name,a,core)
            anchors.append((p,x,y,a,nearest))
    assert not left and len(anchors)==len(dots)
    return dict(symbols=len(dots),minimum_outline_gap_pt=space(dots),max_position_error_pt=digits(max(errors)),
                verified_centres=len(anchors)),anchors


def bars_and_zeros(dr,lay,rgb,key):
    b=PAGES[key]
    box=fr(lay,key)
    actual=[d for d in inside(dr,box) if d['type']=='fs']
    spec=b.plots[0]
    checks=[]
    zeros=[]
    gaps=[]
    for i,(x,y,co) in enumerate(zip(spec.x,spec.y,spec.colors,strict=True)):
        cx=box.x0-b.left+b.fx(x)
        cy=box.y0-b.top+b.fy(y)
        match=[d for d in actual if abs((d['rect'].x0+d['rect'].x1)/2-cx)<.20]
        if y==0:
            assert not match
            zeros.append(i+1)
            continue
        assert len(match)==1
        d=match[0]
        q=d['rect']
        zero=box.y0-b.top+b.fy(0.)
        assert abs(q.y0-cy)<.20 and abs(q.y1-zero)<.20,(key,q,zero)
        assert palette(d['fill'])==co
        assert channel(rgb,(cx+q.width*.24,(cy+zero)/2),co,1,4)
        checks.append([i+1,digits(y),digits(abs(q.y0-cy))])
    assert len(checks)==len(actual)
    for a,b1 in combinations(actual,2):gaps.append(gap(a,b1))
    assert min(gaps)>0
    return dict(columns=checks,zero_categories=zeros,minimum_column_gap_pt=digits(min(gaps)))
def labels_and_markers(doc,lay,anchors):
    # Compute clearance using actual PDF character boxes, including sign glyphs.
    words=[]
    for run in doc[0].get_texttrace():
        for uni,gid,origin,box in run['chars']:
            if not chr(uni).isspace():words.append(fitz.Rect(box))
    close=[]
    for p,x,y,a,d in anchors:
        obj=outer(d)
        for box in words:
            dx=max(0.,box.x0-obj.x1,obj.x0-box.x1)
            dy=max(0.,box.y0-obj.y1,obj.y0-box.y1)
            close.append(math.hypot(dx,dy))
    if anchors:
        assert min(close)>0.,(lay['filename'],min(close))
    labels=lay['labels']
    outside=[]
    for txt in labels:
        box=fitz.Rect(txt['bbox'])
        if box not in doc[0].rect:outside.append(txt['text'])
    assert not outside,outside
    return dict(symbol_to_glyph_minimum_pt=digits(min(close)) if close else None,
                marker_label_conflicts=0,checked_ink_glyphs=len(words),off_canvas=outside)
def trace_lines(dr,lay,key):
    # Check actual drawn vertices against the source polyline. Dashed gaps are intentional.
    b=PAGES[key]
    ox,oy=OFFSETS[key]
    box=fr(lay,key)
    dist=[]
    curves={}
    for spec in b.plots:
        if spec.kind!='line' or spec.role!='observation':continue
        samples=list(zip(spec.x,spec.y,strict=True))
        if spec.color in curves:
            assert key=='P54R' and spec.color==GREEN and curves[spec.color][-1]==samples[0]
            curves[spec.color].extend(samples[1:])
        else:curves[spec.color]=samples
    for color,samples in curves.items():
        if key=='P54R' and color==GREEN:
            assert samples==list(enumerate(ev.ratios['V5-N05'],1))
        pts=np.array([[b.fx(x)+ox,b.fy(y)+oy] for x,y in samples],dtype=float)
        start=pts[:-1]
        steps=pts[1:]-start
        length=(steps*steps).sum(axis=1)
        assert np.all(length>0)
        lines=[d for d in inside(dr,box) if d['type']=='s' and palette(d['color'])==color]
        assert lines
        for d in lines:
            for item in d['items']:
                assert item[0]=='l'
                for q in item[1:]:
                    t=np.clip(((np.array(q)-start)*steps).sum(axis=1)/length,0,1)
                    project=start+steps*t[:,None]
                    dist.append(float(np.linalg.norm(project-np.array(q),axis=1).min()))
    assert dist and max(dist)<.20,(key,max(dist))
    return dict(vertices=len(dist),max_vertex_error_pt=digits(max(dist)))
def photos(lay,dr,rgb):
    overlays=[]
    for img,v in zip(lay['images'],ev.views,strict=True):
        x,y,u,z=img['rect_pt']
        ratio=img['effective_ppi']/72.
        sx,sy,_,_=img['crop_px']
        with Image.open(v['file']) as im:
            for label in lay['labels']:
                box=fitz.Rect(label['bbox'])
                if fitz.Rect(img['rect_pt']).intersects(box):
                    c=im.crop((math.floor(sx+(box.x0-x-1)*ratio),math.floor(sy+(box.y0-y-1)*ratio),
                               math.ceil(sx+(box.x1-x+1)*ratio),math.ceil(sy+(box.y1-y+1)*ratio))).convert('RGB')
                    assert np.asarray(c).min()==255,(img['name'],label['text'])
                    overlays.append(dict(label=label['text'],underlying_rgb=[255,255,255],padding_pt=1.))
    dim,=lay['dimensions']
    measured=[]
    for witness,tag in zip(witnesses,('member_pt','reference_pt')):
        point_px=ev.camera_projection(views[3],witness[1:4])
        mapped=locate(lay['images'][3],point_px)
        assert math.dist(mapped,dim[tag])<.001
        assert channel(rgb,mapped,GREEN,1)
        measured.append(dict(side=tag,mm=witness[1:4],projected_px=point_px,pt=mapped))
    assert math.isclose(math.dist(witnesses[0][1:4],witnesses[1][1:4]),ev.static)
    assert dim['measured_mm']==ev.static and dim['occlusion_possible']
    assert len(lay['highlights'])==2
    for loc,ix in zip(lay['highlights'],(0,2),strict=True):
        uv=ev.camera_projection(views[ix],loc['model_mm'])
        mapped=locate(lay['images'][ix],uv)
        assert math.dist(mapped,loc['center_pt'])<.001
        assert channel(rgb,[mapped[0]+loc['radius_pt'],mapped[1]],BLUE,3,6)
    alignment=[]
    for ix,key in [(1,'P55A'),(3,'P55B')]:
        photo=lay['images'][ix]['rect_pt']
        rect=lay['frames'][key]['rect_pt']
        alignment.extend(abs(rect[i]-photo[i]) for i in (1,3))
        assert len([d for d in dr if d['type']=='s' and palette(d['color'])==BLACK and max(abs(a-b) for a,b in zip(d['rect'],photo))<.002])==1
    for i in (0,1):
        p,q=[lay['images'][j]['rect_pt'] for j in [i,i+2]]
        alignment.extend([abs(p[0]-q[0]),abs(p[2]-q[2]),abs(p[3]-p[1]-q[3]+q[1])])
    assert max(alignment)<.01
    return dict(image_count=len(lay['images']),text_over_blank_source_pixels=overlays,projected_endpoints=measured,
        dimension_angle_deg=digits(dim['direction_degrees']),photo_plot_alignment_pt=digits(max(alignment)),
        minimum_effective_ppi=digits(min(img['effective_ppi'] for img in lay['images'])),elevation_coordinates=lay['highlights'])
def facts(k,lay):
    txt=' '.join(m['text'] for m in lay['labels'])
    tokens={
        '51':[f'{q[2]}/{q[3]}' for q in ev.arm_stats]+[f'{q[4]:.2f}%' for q in ev.pi[:4]]+
          [f'{r[j]:.2f}%' for r in ev.attr for j in (8,9)]+[f'{ev.rise:.2f}',f'{ev.p_holm:.3f}','Wilson 95%'],
        '52':[r[0] for r in ev.balanced]+[f'{r[1]:,.0f} kg' for r in ev.axes]+[f'{r[6]:.2f}' for r in ev.gaps]+
          ['竖向频响','受载净距',f'{ev.nstates} 个静载工况',f'协同胜出 {ev.vb["balanced_wins"]} 桥'],
        '53':[f'{r[3]:,.1f}' for r in ev.turns]+[f'{m:.5f}' for m in ev.means]+
          [ev.stop8,ev.chosen[1],ev.n06['selection'],f'{ev.n06["mass_change_pct"]:.2f}%'.replace('-','−'),'均未选中','N07'],
        '54':[f'min = {min(ev.ratios["V5-N05"]):.4f}',f'{ev.fenv:.3f}',f'{ev.fpoint:.3f}',ev.cgroup[0],f'{ev.cgroup[4]:.4f}',ev.sensname,
              f'{ev.sens[1][9]:.2f}%'.replace('-','−'),f'{ev.sens[1][10]:+.2f}%','NLGEOM,'+ev.m1['NLGEOM'],'未证明收敛']+
              [f'{r[11]:.4f}' for r in ev.buck_rows]+[f'{r[10]:.3f}%'.replace('-','−') for r in ev.buck_rows],
        '55':['Warren','双 X',ev.mixrow[4],ev.mixrow[0],ev.fishrow[0],f'{ev.fishrow[3]:.2f} m',f'λ₁ = {ev.fishrow[5]:.3f}',
              ev.grade_hold,ev.fishrow[2],'门禁暂缓',f'{ev.static:.2f} mm',f'{ev.loaded:.2f} mm > {ev.limit:g} mm',
              f'{ev.mixrow[6]:.4f} Hz < {ev.mixrow[7]:.2f} Hz','仅作几何复核','未覆盖行走扫掠']}
    assert all(s in txt for s in tokens[k]),(k,[s for s in tokens[k] if s not in txt])
    return dict(label_assertions=len(tokens[k]),failed=0)
def audit_refinements():
    out={}
    for k in FIG:
        dr,lay,rgb=read(k)
        anchors=[]
        r=dict(points={},bars={},lines={},facts=facts(k,lay))
        for key in lay['frames']:
            b=PAGES[key]
            if any(p.kind in ('series','scatter') for p in b.plots):
                data,checks=check_dots(dr,lay,rgb,key)
                r['points'][key]=data
                anchors+=checks
            if any(p.kind=='column' for p in b.plots):r['bars'][key]=bars_and_zeros(dr,lay,rgb,key)
            if any(p.kind=='line' and p.role=='observation' for p in b.plots):r['lines'][key]=trace_lines(dr,lay,key)
        if k=='51':
            assert r['bars']['P51A']['zero_categories']==[len(ev.arms)]
            assert r['bars']['P51B']['zero_categories']==[2]
        if k=='52':assert r['points']['P52A']['symbols']==ev.vb['adaptive_pass']+ev.vb['rule_pass']
        if k=='53':assert r['points']['P53A']['symbols']==len(ev.n03)
        if k=='54':assert r['points']['P54B']['symbols']==2*len(ev.stations)
        if k=='55':r['composite']=photos(lay,dr,rgb)
        with fitz.open(OUT/(FIG[k]+'.pdf')) as doc:r['text']=labels_and_markers(doc,lay,anchors)
        r['verdict']='PASS'
        out[k]=r
        del rgb
    return swatches(),out
if __name__=='__main__':
    colors,out=audit_refinements()
    print(colors)
    print({k:r['text'] for k,r in out.items()})

